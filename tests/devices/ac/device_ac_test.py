# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Test AC Device."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from midealocal.base_classes.climate import (
    DEFAULT_MAX_TARGET_TEMPERATURE,
    DEFAULT_MIN_TARGET_TEMPERATURE,
    MideaHVACAction,
)
from midealocal.const import ProtocolVersion
from midealocal.const.climate_exceptions import AC_EXCEPTIONS, ClimateExceptions
from midealocal.devices.ac import DeviceAttributes, DeviceHVACMode, MideaACDevice
from midealocal.devices.ac.message import (
    MessageCapabilitiesAdditionalQuery,
    MessageCapabilitiesQuery,
    MessageFollowMeTemperature,
    MessageGroupOneQuery,
    MessageGroupSevenQuery,
    MessageGroupThreeQuery,
    MessageGroupTwoQuery,
    MessageGroupZeroQuery,
    MessageHumidityQuery,
    MessageNewProtocolQuery,
    MessageNewProtocolSelfCleanQuery,
    MessageNewProtocolSet,
    MessagePowerQuery,
    MessageQuery,
    MessageSubProtocolFreshAirSet,
    MessageSubProtocolQuery,
    MessageSubProtocolQuery10,
    MessageSubProtocolQuery11,
    MessageSubProtocolQuery30,
    MessageSubProtocolResetFilter,
    MessageToggleDisplay,
    NewProtocolTags,
    PowerFormats,
)
from midealocal.message import ListTypes, MessageBase, MessageChecksum
from tests.base_classes.climate_test import DummyFanMode, DummyHVACMode, DummySwingMode

# Captured from a 00000Q11 split unit (#997): C1 power reply, then its two B5
# capability replies (b5_electricity 4: energy stats, binary energy).
_Q11_POWER_REPLY = bytes.fromhex(
    "aa20ac00000000000803c121014400001e5600000000000000000000500001da63",
)
_Q11_B5_REPLIES = (
    bytes.fromhex(
        "aa3dac00000000000803b50a12020101430001011402010115020101160201041a0201"
        "01100201011f020103250207203c203c203c054000010001009f25",
    ),
    bytes.fromhex(
        "aa3fac00000000000803b50b1e02010113020101220201001902010039000101510001"
        "01090001010a000101480001012402010167000102e30001010000cf9b",
    ),
)
# Captured from a 00000Q18 split unit (subtype 44204): neither B5 reply carries
# b5_screen_display, but its B1 reply reports screen_display (0x17 = 100) and the
# unit accepts the 0x41 display toggle.
_Q18_B5_REPLIES = (
    bytes.fromhex(
        "aa3dac00000000000203b50a12020101180001001402010015020101160201001a0201"
        "01100201011f020100250207203c203c203c00400001000100bd46",
    ),
    bytes.fromhex(
        "aa2fac00000000000203b5081e0201011302010022020100190201003900010142000101"
        "090001010a00010100006de7",
    ),
)
_Q18_B1_REPLY = bytes.fromhex(
    "aa3aac00000000000203b10a420000010118000000150000001700000164330000004b0000"
    "000a000001000900000100cd0000002c000000007a67",
)

# Captured from a 00000Q1F split unit: C0 reply to a follow me report of 20 °C
# while running with follow me off; it reports the sent value as indoor
# temperature and turns follow me on.
_Q1F_FOLLOW_ME_REPLY = bytes.fromhex(
    "aa28ac00000000000803c00181667f7f003f8000005a4a0500400000000000000001000000001b7344",
)


# Captured B5 0x7e notifications from issue #1180.
_IECO_NOTIFY_ON = (
    "aa43ac00000000000805b5017e00326a1b40667f7f003f0000000000000000000000000000"
    "0020000000000000000066000000000000006810800000000000006401ee65"
)
_IECO_NOTIFY_OFF = (
    "aa43ac00000000000805b5017e00326b1b40667f7f003f0000000000000000000000000000"
    "0020000000000000000066000000000000006708000000000000006437ddc8"
)
_IECO_CAPS = bytearray([0xB5, 0x02, 0xE3, 0x00, 0x02, 0x08, 0x08]) + bytearray(
    [0x12, 0x02, 0x01, 0x00]
)
_C0_ECO_CLEAR = (
    "aa28ac00000000000803c00149667f7f003f00000067710d00790000000000000004000000000ae226"
)


class TestMideaACDevice:
    """Test Midea AC Device."""

    device: MideaACDevice

    @pytest.fixture(autouse=True)
    def _setup_device(self) -> None:
        """Midea AC Device setup."""
        self.device = MideaACDevice(
            name="Test Device",
            device_id=1,
            ip_address="192.168.1.1",
            port=12345,
            token="AA",
            key="BB",
            device_protocol=ProtocolVersion.V1,
            model="test_model",
            subtype=1,
        )

    def test_initial_attributes(self) -> None:
        """Test initial attributes."""
        assert self.device.attributes[DeviceAttributes.prompt_tone]
        assert not self.device.attributes[DeviceAttributes.power]
        assert self.device.attributes[DeviceAttributes.mode] == 0
        assert self.device.attributes[DeviceAttributes.target_temperature] == 24.0
        assert self.device.attributes[DeviceAttributes.fan_speed] == 102
        assert not self.device.attributes[DeviceAttributes.swing_vertical]
        assert not self.device.attributes[DeviceAttributes.swing_horizontal]
        assert not self.device.attributes[DeviceAttributes.power_saving]
        assert not self.device.attributes[DeviceAttributes.out_silent]
        assert not self.device.attributes[DeviceAttributes.follow_me]
        assert self.device.temperature_step == 1.0
        assert self.device.fresh_air_fan_speeds is not None
        assert DeviceAttributes.compressor_frequency in self.device.attributes
        assert not self.device.fresh_air_exhaust_fan_speeds
        assert self.device.current_humidity() is None
        assert self.device.current_temperature() is None
        assert self.device.target_temperature() == 24.0
        assert self.device.is_filter_reset_supported

    def test_turn_on_turn_off(self) -> None:
        """Test turn on and turn off."""
        with (
            patch.object(self.device, "build_send") as mock_build_send,
        ):
            self.device.turn_on()
            assert mock_build_send.call_count == 1
            assert mock_build_send.call_args[0][0].power is True
            mock_build_send.reset_mock()
            self.device.turn_off()
            assert mock_build_send.call_count == 1
            assert mock_build_send.call_args[0][0].power is False

    @staticmethod
    def _make_device(model: str, subtype: int) -> MideaACDevice:
        """Create a model-specific AC device."""
        return MideaACDevice(
            name="Model Device",
            device_id=2,
            ip_address="192.168.1.2",
            port=12345,
            token="AA",
            key="BB",
            device_protocol=ProtocolVersion.V1,
            model=model,
            subtype=subtype,
        )

    @staticmethod
    def _response(body: bytearray) -> bytes:
        """Wrap an AC response body in a complete query frame."""
        header = bytearray([0xAA, 0, 0xAC, 0, 0, 0, 0, 0, 1, 3])
        header[1] = len(header) + len(body)
        frame = header + body
        frame.extend(MessageBase.checksum(frame[1:], MessageChecksum.SUM))
        return bytes(frame)

    @pytest.mark.parametrize(
        ("model", "expected_step"),
        [
            pytest.param("test_model", 1.0, id="default"),
            pytest.param("00000Q18", 1.0, id="model_exception"),
        ],
    )
    def test_temperature_step_exceptions(
        self,
        model: str,
        expected_step: float,
    ) -> None:
        """Test per-model temperature step exceptions."""
        device = self._make_device(model, 1)

        assert device.temperature_step == expected_step

    @pytest.mark.parametrize(
        ("exceptions", "expected_power_analysis_method"),
        [
            pytest.param({}, PowerFormats.BCD, id="no_exceptions"),
            pytest.param(
                {("test_model", None): {"power_analysis_method": 12}},
                PowerFormats.BINARY1,
                id="no_subtype_exceptions",
            ),
            pytest.param(
                {("test_model", 1): {"power_analysis_method": 12}},
                PowerFormats.BINARY1,
                id="exact_subtype_exception",
            ),
            pytest.param(
                {("test_model", 2): {"power_analysis_method": 101}},
                PowerFormats.BCD,
                id="wrong_subtype_exception",
            ),
        ],
    )
    def test_power_analysis_method_exception(
        self,
        exceptions: dict[tuple[str, int | None], ClimateExceptions],
        expected_power_analysis_method: PowerFormats,
    ) -> None:
        """Test a model exception can select BCD energy with binary power."""
        with patch.dict(AC_EXCEPTIONS, exceptions):
            device = self._make_device("test_model", 1)

        assert device._power_analysis_method == expected_power_analysis_method

    @pytest.mark.parametrize(
        ("exceptions", "b5_electricity", "expected_energy", "expected_power"),
        [
            pytest.param({}, 1, 24.56, 5.0, id="no_energy_stats"),
            pytest.param(
                {("test_model", None): {"power_analysis_method": 12}},
                None,
                77.66,
                8.0,
                id="exception_without_b5",
            ),
            pytest.param(
                {("test_model", None): {"power_analysis_method": 12}},
                3,
                24.56,
                5.0,
                id="b5_bcd_over_binary_exception",
            ),
            pytest.param(
                {("test_model", None): {"power_analysis_method": 101}},
                2,
                24.56,
                8.0,
                id="bcd_exception_agrees_with_b5",
            ),
            pytest.param(
                {("test_model", None): {"power_analysis_method": 2}},
                4,
                776.6,
                8.0,
                id="binary_exception_agrees_with_b5",
            ),
        ],
    )
    def test_power_format_from_b5_energy_bcd(
        self,
        exceptions: dict[tuple[str, int | None], ClimateExceptions],
        b5_electricity: int | None,
        expected_energy: float,
        expected_power: float,
    ) -> None:
        """Test B5 energy_bcd picks the C1 format over a disagreeing exception."""
        with patch.dict(AC_EXCEPTIONS, exceptions):
            device = self._make_device("test_model", 1)
        if b5_electricity is not None:
            body = bytearray([0xB5, 0x01])  # Body type, params count
            body += bytearray([0x16, 0x02, 0x01, b5_electricity])  # b5_electricity
            device.process_message(self._response(body))

        device.process_message(_Q11_POWER_REPLY)

        assert device.attributes[DeviceAttributes.total_energy_consumption] == (
            expected_energy
        )
        assert device.attributes[DeviceAttributes.realtime_power] == expected_power

    def test_power_format_from_captured_b5(self) -> None:
        """Test a captured B5 reply switches a model without exception to binary."""
        device = self._make_device("test_model", 8)
        device.process_message(_Q11_POWER_REPLY)
        assert device.attributes[DeviceAttributes.realtime_power] == 5.0

        for frame in _Q11_B5_REPLIES:
            device.process_message(frame)
        device.process_message(_Q11_POWER_REPLY)

        assert device.attributes[DeviceAttributes.total_energy_consumption] == 77.66
        assert device.attributes[DeviceAttributes.realtime_power] == 8.0

    def test_set_follow_me_temperature(self) -> None:
        """Test set follow me temperature."""
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_attribute(DeviceAttributes.follow_me_temperature, 21.5)
            message = mock_build_send.call_args[0][0]
            assert isinstance(message, MessageFollowMeTemperature)
            assert message.temperature == 21.5
            assert message.prompt_tone is True
            assert (
                self.device.attributes[DeviceAttributes.follow_me_temperature] == 21.5
            )

            self.device.set_attribute(DeviceAttributes.prompt_tone.value, False)
            self.device.set_attribute(DeviceAttributes.follow_me_temperature, 21.5)
            assert mock_build_send.call_args[0][0].prompt_tone is False

    @pytest.mark.parametrize("power", [True, False])
    def test_set_follow_me_temperature_then_temperature(self, power: bool) -> None:
        """Test follow me is kept by a write right after the report."""
        self.device._attributes[DeviceAttributes.power] = power
        self.device._attributes[DeviceAttributes.follow_me] = False
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_attribute(DeviceAttributes.follow_me_temperature, 20)
            self.device.set_raw_target_temperature(21, None)
            assert mock_build_send.call_args[0][0].follow_me is power

    def test_follow_me_temperature_reply(self) -> None:
        """Test follow me temperature reply."""
        self.device.process_message(_Q1F_FOLLOW_ME_REPLY)
        assert self.device.attributes[DeviceAttributes.indoor_temperature] == 20.0
        assert self.device.attributes[DeviceAttributes.follow_me] is True

    @pytest.mark.parametrize("temperature", [-0.5, 37.5, float("nan"), float("inf")])
    def test_set_follow_me_temperature_out_of_range(self, temperature: float) -> None:
        """Test set follow me temperature out of range."""
        with (
            patch.object(self.device, "build_send") as mock_build_send,
            pytest.raises(ValueError, match="Unsupported follow me temperature"),
        ):
            self.device.set_attribute(
                DeviceAttributes.follow_me_temperature, temperature
            )
        mock_build_send.assert_not_called()
        assert self.device.attributes[DeviceAttributes.follow_me_temperature] is None

    def test_set_attribute(self) -> None:
        """Test set attribute."""
        with (
            patch.object(self.device, "build_send") as mock_build_send,
            patch(
                "midealocal.devices.ac.MessageACResponse",
            ) as mock_message_response,
        ):
            self.device.set_attribute(DeviceAttributes.power.value, True)
            mock_build_send.assert_called()
            mock_build_send.reset_mock()

            self.device.set_attribute(DeviceAttributes.follow_me, True)
            mock_build_send.assert_called()
            assert mock_build_send.call_args[0][0].follow_me is True
            mock_build_send.reset_mock()

            self.device.set_attribute(DeviceAttributes.power.value, False)
            mock_build_send.assert_called()

            self.device.set_attribute(DeviceAttributes.mode.value, 2)
            mock_build_send.assert_called()

            self.device.set_raw_target_temperature(26, "auto")
            mock_build_send.assert_called()

            self.device.set_attribute(DeviceAttributes.prompt_tone.value, False)
            mock_build_send.assert_called()

            self.device.set_attribute(DeviceAttributes.screen_display.value, False)
            mock_build_send.assert_called()

            self.device.set_attribute(DeviceAttributes.breezeless.value, False)
            mock_build_send.assert_called()

            self.device.set_attribute(DeviceAttributes.indirect_wind.value, False)
            mock_build_send.assert_called()

            self.device.set_attribute(
                DeviceAttributes.screen_display_alternate.value,
                False,
            )
            mock_build_send.assert_called()

            mock_message = mock_message_response.return_value
            mock_message.used_subprotocol = True
            mock_message.timer = 30
            mock_message.fresh_air_power = False
            mock_message.fresh_air_1 = 1

            self.device.process_message(b"")

            self.device.set_attribute(DeviceAttributes.fresh_air_power.value, True)
            mock_build_send.assert_called()

            mock_message.fresh_air_1 = None
            mock_message.fresh_air_2 = 1
            self.device.process_message(b"")

            self.device.set_attribute(DeviceAttributes.fresh_air_mode.value, "Medium")
            mock_build_send.assert_called()

            self.device.set_attribute(DeviceAttributes.fresh_air_fan_speed.value, 50)
            mock_build_send.assert_called()

            self.device.set_attribute(DeviceAttributes.comfort_mode.value, True)
            mock_build_send.assert_called()

            self.device.set_attribute(DeviceAttributes.power_saving.value, True)
            mock_build_send.assert_called()

            self.device.set_attribute(DeviceAttributes.fresh_air_mode.value, False)
            mock_build_send.assert_called()

            self.device.set_attribute(DeviceAttributes.out_silent.value, True)
            mock_build_send.assert_called()

            self.device.set_attribute(DeviceAttributes.out_silent.value, False)
            mock_build_send.assert_called()

    def test_set_attribute_angles_and_rate_select(self) -> None:
        """Test set attribute for wind angles and rate select."""
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_attribute(DeviceAttributes.wind_lr_angle.value, "left")
            message = mock_build_send.call_args[0][0]
            assert message.wind_lr_angle == 1

            self.device.set_attribute(DeviceAttributes.wind_ud_angle.value, "up")
            message = mock_build_send.call_args[0][0]
            assert message.wind_ud_angle == 1

            self.device.set_attribute(DeviceAttributes.rate_select.value, "40")
            message = mock_build_send.call_args[0][0]
            assert message.rate_select == 40

    def test_set_attribute_fresh_air_mode_named_speed(self) -> None:
        """Test set attribute for fresh air mode with a named fan speed."""
        self.device._fresh_air_version = DeviceAttributes.fresh_air_1
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_attribute(DeviceAttributes.fresh_air_mode.value, "medium")
            message = mock_build_send.call_args[0][0]
            assert message.fresh_air_1 == [True, 60]

            self.device.set_attribute(DeviceAttributes.fresh_air_mode.value, "off")
            message = mock_build_send.call_args[0][0]
            assert message.fresh_air_1 == [False, 0]

    def test_set_screen_display_is_idempotent(self) -> None:
        """screen_display toggles only when the requested state differs.

        The firmware exposes a toggle-only command, so setting the switch to
        its current state must send nothing; only a differing request emits a
        single MessageToggleDisplay.
        https://github.com/wuwentao/midea_ac_lan/issues/623
        """
        with patch.object(self.device, "build_send") as mock_build_send:
            # Currently off: turning off again is a no-op.
            self.device._attributes[DeviceAttributes.screen_display] = False
            self.device.set_attribute(DeviceAttributes.screen_display.value, False)
            mock_build_send.assert_not_called()

            # Currently off: turning on sends one toggle.
            self.device.set_attribute(DeviceAttributes.screen_display.value, True)
            mock_build_send.assert_called_once()
            assert isinstance(mock_build_send.call_args[0][0], MessageToggleDisplay)

            mock_build_send.reset_mock()

            # Currently on: turning on again is a no-op.
            self.device._attributes[DeviceAttributes.screen_display] = True
            self.device.set_attribute(DeviceAttributes.screen_display.value, True)
            mock_build_send.assert_not_called()

            # Currently on: turning off sends one toggle.
            self.device.set_attribute(DeviceAttributes.screen_display.value, False)
            mock_build_send.assert_called_once()
            assert isinstance(mock_build_send.call_args[0][0], MessageToggleDisplay)

    def test_set_attribute_eco_mode_resets_exclusive_modes(self) -> None:
        """Test eco mode set resets comfort and frost protect on general set."""
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_attribute(DeviceAttributes.eco_mode.value, True)
            message = mock_build_send.call_args[0][0]
            assert message.eco_mode is True
            assert message.boost_mode is False
            assert message.sleep_mode is False
            assert message.comfort_mode is False
            assert message.frost_protect is False

    def test_set_attribute_mode_change_from_dry(self) -> None:
        """Test mode change out of dry mode forces fan speed to auto."""
        self.device._attributes[DeviceAttributes.mode] = 3  # DRY_MODE
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_attribute(DeviceAttributes.mode.value, 1)
            message = mock_build_send.call_args[0][0]
            assert message.mode == 1
            assert message.power is True
            assert message.dry is False
            assert message.fan_speed == 102

    def test_set_mode_then_temperature_keeps_unit_on(self) -> None:
        """A mode change followed immediately by a temperature write stays on.

        set_attribute("mode") only forced power=True on the outgoing packet, so
        a rapid follow-up set_target_temperature (built from make_message_uniq_set)
        reused the stale last-confirmed power=False and turned the unit back off.
        The mode change now optimistically caches power=True + the new mode.
        https://github.com/midea-lan/midea-local/issues/495
        """
        # Start from the confirmed "off" state, as after a fresh query.
        self.device._attributes[DeviceAttributes.power] = False
        self.device._attributes[DeviceAttributes.mode] = 0
        with patch.object(self.device, "build_send") as mock_build_send:
            # 1. set HVAC mode to cool (value 2)
            self.device.set_attribute(DeviceAttributes.mode.value, 2)
            mode_message = mock_build_send.call_args[0][0]
            assert mode_message.power is True
            assert mode_message.mode == 2
            # Cache reflects the commanded state before the device responds.
            assert self.device.attributes[DeviceAttributes.power] is True
            assert self.device.attributes[DeviceAttributes.mode] == 2

            # 2. immediately set target temperature (mode=None, as the climate
            #    entity does) - must not resurrect the stale power=False.
            self.device.set_raw_target_temperature(21, None)
            temp_message = mock_build_send.call_args[0][0]
            assert temp_message.power is True
            assert temp_message.mode == 2
            assert temp_message.target_temperature == 21

    def test_set_temperature_with_mode_then_temperature_keeps_unit_on(self) -> None:
        """Test a temperature write right after a power-on with a mode stays on."""
        self.device._attributes[DeviceAttributes.power] = False
        self.device._attributes[DeviceAttributes.mode] = 0
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_raw_target_temperature(21, "cool")
            assert mock_build_send.call_args[0][0].power is True
            self.device.set_raw_target_temperature(22, None)
            message = mock_build_send.call_args[0][0]
            assert message.power is True
            assert message.mode == DeviceHVACMode.COOL
            assert message.target_temperature == 22

    def test_set_temperature_with_off_then_temperature_keeps_unit_off(self) -> None:
        """Test a temperature write right after a power-off with a mode stays off."""
        self.device._attributes[DeviceAttributes.power] = False
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_raw_target_temperature(21, "cool")
            self.device.set_raw_target_temperature(21, "off")
            self.device.set_raw_target_temperature(22, None)
            message = mock_build_send.call_args[0][0]
            assert message.power is False
            assert self.device.attributes[DeviceAttributes.mode] == DeviceHVACMode.COOL

    @pytest.mark.parametrize(
        ("exceptions", "initial_limits", "b5_limits"),
        [
            pytest.param({}, (None, None), (17.0, 30.0), id="b5"),
            pytest.param(
                {("test_model", None): {"min_temperature": 16, "max_temperature": 28}},
                (16, 28),
                (16, 28),
                id="model_exception",
            ),
        ],
    )
    def test_temperature_limits_exception(
        self,
        exceptions: dict[tuple[str, str | None], ClimateExceptions],
        initial_limits: tuple[float | None, float | None],
        b5_limits: tuple[float, float],
    ) -> None:
        """Test model exception min/max limits take priority over B5."""
        with patch.dict(AC_EXCEPTIONS, exceptions):
            device = self._make_device("test_model", 1)

            assert (
                device.attributes[DeviceAttributes.min_temperature],
                device.attributes[DeviceAttributes.max_temperature],
            ) == initial_limits

            body = bytearray([0xB5, 0x01])
            body += bytearray([0x25, 0x02, 0x07, 34, 60, 34, 60, 34, 60, 0])
            device.process_message(self._response(body))

        assert (
            device.attributes[DeviceAttributes.min_temperature],
            device.attributes[DeviceAttributes.max_temperature],
        ) == b5_limits

    def test_target_temperature_bounds(self) -> None:
        """Test min/max target temperature read the device attributes, with fallback."""
        assert self.device.min_temperature() == DEFAULT_MIN_TARGET_TEMPERATURE
        assert self.device.max_temperature() == DEFAULT_MAX_TARGET_TEMPERATURE

        self.device._attributes[DeviceAttributes.min_temperature] = 17
        self.device._attributes[DeviceAttributes.max_temperature] = 28
        assert self.device.min_temperature() == 17.0
        assert self.device.max_temperature() == 28.0

    def test_preset_modes(self) -> None:
        """Test the flag-style preset read/write for AC."""
        assert list(self.device.preset_modes) == [
            "none",
            "comfort",
            "eco",
            "boost",
            "sleep",
            "away",
        ]
        assert self.device.preset_mode == "none"

        self.device._attributes[DeviceAttributes.eco_mode] = True
        assert self.device.preset_mode == "eco"

        with patch.object(self.device, "set_attribute") as mock_set:
            self.device.set_preset_mode("comfort")
        mock_set.assert_called_once_with(
            attr=DeviceAttributes.comfort_mode,
            value=True,
        )

    def test_set_preset_mode_then_clear_immediately(self) -> None:
        """An immediate set-then-clear reads back the just-set preset.

        set_attribute() only builds/sends the wire command; it doesn't
        update self._attributes, so preset_mode must be updated by
        set_preset_mode() itself, or an immediate clear would see the
        stale (pre-command) flags and skip sending the disable command.
        """
        with patch.object(self.device, "build_send"):
            self.device.set_preset_mode("eco")
            assert self.device.preset_mode == "eco"
            assert self.device.get_attribute(DeviceAttributes.eco_mode) is True

            self.device.set_preset_mode("none")
            assert self.device.preset_mode == "none"
            assert self.device.get_attribute(DeviceAttributes.eco_mode) is False

    def test_preset_modes_bb_protocol_drops_comfort_and_away(self) -> None:
        """BB (sub-protocol) devices can't serialize comfort_mode/frost_protect."""
        self.device._used_subprotocol = True
        assert list(self.device.preset_modes) == ["none", "eco", "boost", "sleep"]

        with pytest.raises(ValueError, match="Unsupported preset mode: comfort"):
            self.device.set_preset_mode("comfort")
        with pytest.raises(ValueError, match="Unsupported preset mode: away"):
            self.device.set_preset_mode("away")

    def test_reset_filter(self) -> None:
        """Test reset filter."""
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.reset_filter()
            mock_build_send.assert_called()
            for i in range(mock_build_send.call_count):
                assert mock_build_send.call_args_list[i].args[0].reset_filter is True
        self.device._used_subprotocol = True
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.reset_filter()
            mock_build_send.assert_called_once()
            message = mock_build_send.call_args[0][0]
            assert isinstance(message, MessageSubProtocolResetFilter)
            assert message._subprotocol_body == bytearray([0x40 | 0x80, 0x01])

    def test_build_query(self) -> None:
        """Test build query."""
        self.device._used_subprotocol = True
        queries = self.device.build_query()
        assert len(queries) == 3
        assert isinstance(queries[0], MessageSubProtocolQuery)
        assert isinstance(queries[1], MessageSubProtocolQuery)
        assert isinstance(queries[2], MessageSubProtocolQuery)

        self.device._used_subprotocol = False
        queries = self.device.build_query()
        assert len(queries) == 12
        assert isinstance(queries[0], MessageQuery)
        assert isinstance(queries[1], MessageNewProtocolQuery)
        assert isinstance(queries[2], MessageNewProtocolSelfCleanQuery)
        assert isinstance(queries[3], MessageCapabilitiesQuery)
        assert isinstance(queries[4], MessageCapabilitiesAdditionalQuery)
        assert isinstance(queries[5], MessagePowerQuery)
        assert isinstance(queries[6], MessageHumidityQuery)
        assert isinstance(queries[7], MessageGroupZeroQuery)
        assert isinstance(queries[8], MessageGroupOneQuery)
        assert isinstance(queries[9], MessageGroupTwoQuery)
        assert isinstance(queries[10], MessageGroupThreeQuery)
        assert isinstance(queries[11], MessageGroupSevenQuery)

    def test_build_query_omits_rate_select_until_capability_confirmed(self) -> None:
        """Test rate_select stays out of the B1 query until b5_electricity confirms it.

        Before any B5 capabilities response is seen, `_capabilities` is empty, so
        the query built for the device must not ask for rate_select.
        """
        self.device._used_subprotocol = False
        assert self.device._capabilities == {}
        queries = self.device.build_query()
        new_protocol_query = next(
            q for q in queries if isinstance(q, MessageNewProtocolQuery)
        )
        assert NewProtocolTags.rate_select not in new_protocol_query._body

        self.device._capabilities["rate_select"] = True
        queries = self.device.build_query()
        new_protocol_query = next(
            q for q in queries if isinstance(q, MessageNewProtocolQuery)
        )
        assert NewProtocolTags.rate_select in new_protocol_query._body

    def test_bb_model_builds_distinct_queries_and_attributes(self) -> None:
        """Test verified BB model starts with independent BB queries."""
        device = self._make_device("23096633", 1)

        queries = device.build_query()

        assert [type(query) for query in queries] == [
            MessageSubProtocolQuery10,
            MessageSubProtocolQuery11,
            MessageSubProtocolQuery30,
        ]
        assert DeviceAttributes.compressor_frequency in device.attributes
        assert DeviceAttributes.target_compressor_frequency in device.attributes
        assert DeviceAttributes.fresh_air_exhaust_power in device.attributes
        assert device.fresh_air_fan_speeds == [
            "off",
            "low",
            "medium",
            "high",
            "full",
        ]
        assert device.fresh_air_exhaust_fan_speeds == [
            "off",
            "silent",
            "high",
            "full",
        ]

    @pytest.mark.parametrize(
        ("model", "subtype"),
        [("unknown", 1), ("23096633", 8), ("22390001", 1)],
    )
    def test_model_attribute_gating(self, model: str, subtype: int) -> None:
        """Test diagnostics and commands require an exact model/subtype pair."""
        device = self._make_device(model, subtype)

        assert DeviceAttributes.fresh_air_exhaust_power not in device.attributes
        queries = device.build_query()
        assert isinstance(queries[0], MessageQuery)
        assert not any(
            isinstance(
                query,
                MessageSubProtocolQuery10
                | MessageSubProtocolQuery11
                | MessageSubProtocolQuery30,
            )
            for query in queries
        )
        with patch.object(device, "build_send") as build_send:
            device.set_attribute(
                DeviceAttributes.fresh_air_exhaust_power,
                True,
            )
            build_send.assert_not_called()

    def test_actual_frequency_only_model_gating(self) -> None:
        """Test the naturally detected BB model exposes only actual frequency."""
        actual_only = self._make_device("23096725", 1)

        assert DeviceAttributes.compressor_frequency in actual_only.attributes
        assert DeviceAttributes.target_compressor_frequency in actual_only.attributes

    def test_process_bb_airflow_and_frequency(self) -> None:
        """Test verified BB model publishes airflow and compressor frequency."""
        device = self._make_device("23096633", 1)
        basic_body = bytearray(56)
        basic_body[:6] = bytearray([0xBB, 0, 0, 0, 0, 0x11])
        basic_body[51] = 0x01
        basic_body[52] = 60
        basic_body[53] = 100
        outdoor_body = bytearray(24)
        outdoor_body[:6] = bytearray([0xBB, 0, 0, 0, 0, 0x30])
        outdoor_body[16] = 49
        outdoor_body[17] = 47

        airflow = device.process_message(self._response(basic_body))
        frequency = device.process_message(self._response(outdoor_body))

        assert airflow[DeviceAttributes.fresh_air_power] is True
        assert airflow[DeviceAttributes.fresh_air_fan_speed] == 60
        assert airflow[DeviceAttributes.fresh_air_mode] == "medium"
        assert airflow[DeviceAttributes.fresh_air_exhaust_power] is False
        assert airflow[DeviceAttributes.fresh_air_exhaust_speed] == 100
        assert airflow[DeviceAttributes.fresh_air_exhaust_mode] == "off"
        assert frequency[DeviceAttributes.compressor_frequency] == 47
        assert frequency[DeviceAttributes.target_compressor_frequency] == 49

    def test_process_bb_fresh_air_full_speed(self) -> None:
        """Test a BB intake speed at the top preset maps to full."""
        device = self._make_device("23096633", 1)
        basic_body = bytearray(56)
        basic_body[:6] = bytearray([0xBB, 0, 0, 0, 0, 0x11])
        basic_body[51] = 0x01
        basic_body[52] = 100

        status = device.process_message(self._response(basic_body))

        assert status[DeviceAttributes.fresh_air_mode] == "full"

    def test_process_b1_fresh_air_full_speed(self) -> None:
        """Test a B1 fresh air speed at the top preset maps to full."""
        # fresh_air_2 (0x004B): power, fan speed, temperature
        body = bytearray([0xB1, 0x01, 0x4B, 0x00, 0x00, 0x03, 0x01, 100, 0xFF])

        status = self.device.process_message(self._response(body))

        assert status[DeviceAttributes.fresh_air_power.value] is True
        assert status[DeviceAttributes.fresh_air_fan_speed.value] == 100
        assert status[DeviceAttributes.fresh_air_mode.value] == "full"

    @pytest.mark.parametrize(
        ("attr", "value"),
        [
            pytest.param(DeviceAttributes.fresh_air_power, True, id="power"),
            pytest.param(DeviceAttributes.fresh_air_fan_speed, 60, id="fan_speed"),
        ],
    )
    def test_set_fresh_air_without_reported_version(
        self,
        attr: DeviceAttributes,
        value: bool | int,
    ) -> None:
        """Test fresh air settings send no fresh air param before one is reported."""
        with patch.object(self.device, "build_send") as build_send:
            self.device.set_attribute(attr, value)

        message = build_send.call_args.args[0]
        assert isinstance(message, MessageNewProtocolSet)
        assert message.fresh_air_1 is None
        assert message.fresh_air_2 is None

    def test_process_c1_frequency(self) -> None:
        """Test verified C1 model publishes compressor frequency."""
        device = self._make_device("22390001", 8)
        body = bytearray(15)
        body[0] = 0xC1
        body[3] = 0x41
        body[4] = 47
        body[5] = 49
        body[7] = 3
        body[8] = 229

        status = device.process_message(self._response(body))

        assert status[DeviceAttributes.compressor_frequency] == 47
        assert status[DeviceAttributes.target_compressor_frequency] == 49
        assert status[DeviceAttributes.compressor_current] == 3
        assert status[DeviceAttributes.compressor_voltage] == 229

    def test_bb_fresh_air_set_attribute(self) -> None:
        """Test BB model sends intake and exhaust single-control commands."""
        device = self._make_device("23096633", 1)
        with patch.object(device, "build_send") as build_send:
            device.set_attribute(DeviceAttributes.fresh_air_mode, "medium")
            intake = build_send.call_args.args[0]
            assert isinstance(intake, MessageSubProtocolFreshAirSet)
            assert intake.power is True
            assert intake.speed == 60
            assert intake.exhaust is False

            device.set_attribute(DeviceAttributes.fresh_air_exhaust_mode, "high")
            exhaust = build_send.call_args.args[0]
            assert isinstance(exhaust, MessageSubProtocolFreshAirSet)
            assert exhaust.power is True
            assert exhaust.speed == 80
            assert exhaust.exhaust is True

            device.set_attribute(DeviceAttributes.fresh_air_exhaust_power, False)
            exhaust_off = build_send.call_args.args[0]
            assert exhaust_off.power is False
            assert exhaust_off.exhaust is True

    def test_bb_fresh_air_unknown_mode_keeps_current_state(self) -> None:
        """Test an unknown BB mode name leaves power and speed unchanged."""
        device = self._make_device("23096633", 1)
        device._attributes[DeviceAttributes.fresh_air_power] = True
        device._attributes[DeviceAttributes.fresh_air_fan_speed] = 40

        with patch.object(device, "build_send") as build_send:
            device.set_attribute(DeviceAttributes.fresh_air_mode, "unknown")

        message = build_send.call_args.args[0]
        assert isinstance(message, MessageSubProtocolFreshAirSet)
        assert message.power is True
        assert message.speed == 40
        assert message.exhaust is False

    def test_bb_fresh_air_exhaust_power_defaults_to_advertised_speed(self) -> None:
        """Test exhaust power-on uses a speed exposed by the preset list."""
        device = self._make_device("23096633", 1)

        with patch.object(device, "build_send") as build_send:
            device.set_attribute(DeviceAttributes.fresh_air_exhaust_power, True)

        message = build_send.call_args.args[0]
        assert isinstance(message, MessageSubProtocolFreshAirSet)
        assert message.power is True
        assert message.speed == 80
        assert message.exhaust is True

    def test_bb_fresh_air_set_attribute_speed(self) -> None:
        """Test BB model sends intake and exhaust numeric speed commands."""
        device = self._make_device("23096633", 1)
        with patch.object(device, "build_send") as build_send:
            device.set_attribute(DeviceAttributes.fresh_air_fan_speed, 55)
            intake = build_send.call_args.args[0]
            assert isinstance(intake, MessageSubProtocolFreshAirSet)
            assert intake.power is True
            assert intake.speed == 55
            assert intake.exhaust is False

            device.set_attribute(DeviceAttributes.fresh_air_exhaust_speed, 30)
            exhaust = build_send.call_args.args[0]
            assert isinstance(exhaust, MessageSubProtocolFreshAirSet)
            assert exhaust.power is True
            assert exhaust.speed == 30
            assert exhaust.exhaust is True

            # Out-of-range values clamp to [0, 100]; 0 powers off and falls
            # back to the current speed. set_attribute does not itself
            # mutate _attributes, so the "current" exhaust speed used as a
            # fallback remains the model's advertised default.
            device.set_attribute(DeviceAttributes.fresh_air_exhaust_speed, 150)
            clamped = build_send.call_args.args[0]
            assert clamped.speed == 100

            device.set_attribute(DeviceAttributes.fresh_air_exhaust_speed, 0)
            zero_speed = build_send.call_args.args[0]
            assert zero_speed.power is False
            assert zero_speed.speed == 80

    def test_wind_angle_and_rate_select_properties(self) -> None:
        """Test wind angle and rate select option lists."""
        assert self.device.wind_lr_angles == [
            "off",
            "left",
            "left_mid",
            "middle",
            "right_mid",
            "right",
        ]
        assert self.device.wind_ud_angles == [
            "off",
            "up",
            "up_mid",
            "middle",
            "down_mid",
            "down",
        ]
        assert self.device.rate_selects == ["1", "20", "40", "60", "80", "100"]

    def test_rate_selects_2_level_gear_map(self) -> None:
        """Devices whose b5_electricity marks a 2-level gear count expose 50/75/100.

        Without this, a 2-gear-capable device would offer the full 5-gear
        table, which doesn't match what the device actually accepts.
        """
        self.device._capabilities["rate_select_2_level"] = True
        assert self.device.rate_selects == ["50", "75", "100"]

    def test_set_attribute_rate_select_2_level(self) -> None:
        """Test set attribute for rate_select on a 2-level-gear device."""
        self.device._capabilities["rate_select_2_level"] = True
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_attribute(DeviceAttributes.rate_select.value, "75")
            message = mock_build_send.call_args[0][0]
        assert message.rate_select == 75

    def test_capabilities_updates_from_b5_response(self) -> None:
        """Test B5 capability flags accumulate into _capabilities."""
        assert self.device._capabilities == {}
        body = bytearray([0xB5, 0x03])
        body += bytearray([0x14, 0x02, 0x01, 7])  # b5_mode
        body += bytearray([0x12, 0x02, 0x01, 1])  # b5_eco
        body += bytearray([0x1E, 0x02, 0x01, 1])  # b5_anion

        self.device.process_message(self._response(body))

        assert self.device._capabilities == {
            "fan_auto": True,
            "fan_high": True,
            "fan_low": True,
            "fan_medium": True,
            "heat_mode": True,
            "cool_mode": True,
            "dry_mode": False,
            "auto_mode": True,
            "eco": True,
            "anion": True,
        }

    def test_process_message_reports_capabilities_only_change(self) -> None:
        """A capability-only frame must still produce a non-empty status delta.

        `Device.parse_message` only calls `update_all` (and so notifies
        callback-driven consumers, e.g. entities deriving state from
        `capabilities`) when `process_message` returns a non-empty dict.
        """
        body = bytearray([0xB5, 0x01])
        body += bytearray([0x14, 0x02, 0x01, 7])  # b5_mode

        status = self.device.process_message(self._response(body))

        assert status.get("capabilities") == self.device._capabilities
        assert self.device._capabilities["heat_mode"] is True

    def test_process_message_capabilities_unchanged_is_a_no_op(self) -> None:
        """A repeated, identical capability frame reports no delta the second time."""
        body = bytearray([0xB5, 0x01])
        body += bytearray([0x14, 0x02, 0x01, 7])  # b5_mode

        self.device.process_message(self._response(body))
        status = self.device.process_message(self._response(body))

        assert "capabilities" not in status

    def test_removing_unsupported_capability_attribute_is_idempotent(self) -> None:
        """Repeated removal of unsupported capability attribute must not crash.

        Regression test: the first B5 frame pops the attribute for an
        unsupported capability (e.g. rate_select); a later frame that changes a
        *different* capability re-runs the removal loop and must not KeyError on
        the already-removed attribute.
        """
        first = bytearray([0xB5, 0x03])
        first += bytearray([0x14, 0x02, 0x01, 7])  # b5_mode, no rate_select

        self.device.process_message(self._response(first))
        assert DeviceAttributes.rate_select not in self.device.attributes

        second = bytearray([0xB5, 0x03])
        second += bytearray([0x14, 0x02, 0x01, 7])  # b5_mode
        second += bytearray([0x1E, 0x02, 0x01, 1])  # b5_anion -> caps change

        self.device.process_message(self._response(second))
        assert DeviceAttributes.anion in self.device.attributes
        assert DeviceAttributes.rate_select not in self.device.attributes

    def test_display_control_from_b1_when_b5_omits_it(self) -> None:
        """Test a B1 screen_display reply enables display control B5 left out."""
        for frame in _Q18_B5_REPLIES:
            self.device.process_message(frame)
        assert DeviceAttributes.screen_display not in self.device.attributes

        self.device.process_message(_Q18_B1_REPLY)

        assert DeviceAttributes.screen_display in self.device.attributes

    def test_display_control_not_inferred_from_b1_without_value(self) -> None:
        """Test a B1 reply listing screen_display with no value enables nothing."""
        body = bytearray([0xB1, 0x01])
        body += bytearray([0x17, 0x00, 0x00, 0x00])  # screen_display, length 0

        self.device.process_message(self._response(body))

        assert DeviceAttributes.screen_display not in self.device.attributes

    def test_display_control_not_inferred_from_b0_set_reply(self) -> None:
        """Test a B0 set reply carrying screen_display enables nothing."""
        # Captured 00000Q16 reply rejecting a screen_display set (status 0x10).
        frame = bytes.fromhex("aa18ac00000000000202b0021a00000100170010016400a43b")

        self.device.process_message(frame)

        assert DeviceAttributes.screen_display not in self.device.attributes

    @pytest.mark.parametrize("b5_first", [True, False])
    def test_b5_display_unsupported_wins_over_b1(self, b5_first: bool) -> None:
        """Test an explicit B5 'no display control' is kept whatever arrives first."""
        body = bytearray([0xB5, 0x01])
        body += bytearray([0x24, 0x02, 0x01, 0])  # b5_screen_display: unsupported
        frames = [self._response(body), _Q18_B1_REPLY]
        if not b5_first:
            frames.reverse()

        for frame in frames:
            self.device.process_message(frame)

        assert DeviceAttributes.screen_display not in self.device.attributes

    def test_process_message(self) -> None:
        """Test process message."""
        with patch("midealocal.devices.ac.MessageACResponse") as mock_message_response:
            mock_message = mock_message_response.return_value
            mock_message.used_subprotocol = False
            mock_message.prompt_tone = False
            mock_message.power = True
            mock_message.mode = 1
            mock_message.target_temperature = 25.0
            mock_message.fan_speed = 102
            mock_message.swing_vertical = True
            mock_message.swing_horizontal = True
            mock_message.smart_eye = True
            mock_message.dry = True
            mock_message.aux_heating = True
            mock_message.boost_mode = True
            mock_message.power_saving = True
            mock_message.sleep_mode = True
            mock_message.frost_protect = True
            mock_message.comfort_mode = True
            mock_message.eco_mode = True
            mock_message.natural_wind = True
            mock_message.temp_fahrenheit = True
            mock_message.screen_display = True
            mock_message.screen_display_alternate = True
            mock_message.full_dust = True
            mock_message.indoor_temperature = 25.0
            mock_message.outdoor_temperature = None
            mock_message.indoor_humidity = 60.0
            mock_message.breezeless = True
            mock_message.total_energy_consumption = None
            mock_message.current_energy_consumption = None
            mock_message.realtime_power = None
            mock_message.fresh_air_power = True
            mock_message.fresh_air_fan_speed = 0
            mock_message.fresh_air_1 = 1
            mock_message.fresh_air_2 = 1
            mock_message.out_silent = True

            result = self.device.process_message(b"")
            assert result[DeviceAttributes.power.value]
            assert not result[DeviceAttributes.prompt_tone.value]
            assert result[DeviceAttributes.mode.value] == 1
            assert result[DeviceAttributes.target_temperature.value] == 25.0
            assert result[DeviceAttributes.fan_speed.value] == 102
            assert result[DeviceAttributes.swing_vertical.value]
            assert result[DeviceAttributes.swing_horizontal.value]
            assert result[DeviceAttributes.smart_eye.value]
            assert result[DeviceAttributes.dry.value]
            assert result[DeviceAttributes.aux_heating.value]
            assert result[DeviceAttributes.boost_mode.value]
            assert result[DeviceAttributes.power_saving.value]
            assert result[DeviceAttributes.sleep_mode.value]
            assert result[DeviceAttributes.frost_protect.value]
            assert result[DeviceAttributes.comfort_mode.value]
            assert result[DeviceAttributes.eco_mode.value]
            assert result[DeviceAttributes.natural_wind.value]
            assert result[DeviceAttributes.temp_fahrenheit.value]
            assert result[DeviceAttributes.screen_display.value]
            assert result[DeviceAttributes.screen_display_alternate.value]
            assert result[DeviceAttributes.full_dust.value]
            assert result[DeviceAttributes.indoor_temperature.value] == 25.0
            assert result[DeviceAttributes.outdoor_temperature.value] is None
            assert result[DeviceAttributes.indoor_humidity.value] == 60.0
            assert result[DeviceAttributes.breezeless.value]
            assert result[DeviceAttributes.total_energy_consumption.value] is None
            assert result[DeviceAttributes.current_energy_consumption.value] is None
            assert result[DeviceAttributes.realtime_power.value] is None
            assert result[DeviceAttributes.fresh_air_power.value]
            assert result[DeviceAttributes.fresh_air_mode.value] == "off"
            assert result[DeviceAttributes.fresh_air_1.value] == 1
            assert result[DeviceAttributes.fresh_air_2.value] == 1
            assert result[DeviceAttributes.out_silent.value]

            mock_message.fresh_air_fan_speed = 55
            mock_message.fresh_air_1 = None
            result = self.device.process_message(b"")
            assert result[DeviceAttributes.fresh_air_mode.value] == "low"

            mock_message.fresh_air_power = False
            result = self.device.process_message(b"")
            assert result[DeviceAttributes.fresh_air_mode.value] == "off"

            mock_message.power = False
            self.device._capabilities["display_control"] = True
            result = self.device.process_message(b"")
            assert not result[DeviceAttributes.screen_display.value]
            assert not self.device.attributes[DeviceAttributes.screen_display]

            assert self.device.current_humidity() == 60.0
            assert self.device.current_temperature() == 25.0

    def test_process_message_group_data(self) -> None:
        """Test that group 1/2/7 data is stored in the device attributes."""
        with patch("midealocal.devices.ac.MessageACResponse") as mock_message_response:
            mock_message = mock_message_response.return_value
            mock_message.used_subprotocol = False
            mock_message.power = True
            mock_message.fresh_air_power = False
            mock_message.fresh_air_fan_speed = 0
            mock_message.fresh_air_1 = None
            mock_message.fresh_air_2 = None
            mock_message.swing_vertical = False
            # group 1
            mock_message.compressor_frequency = 28
            mock_message.target_compressor_frequency = 25
            mock_message.compressor_current = 1
            mock_message.compressor_voltage = 232
            mock_message.indoor_ambient_temperature = 20.5
            mock_message.indoor_coil_temperature = 4.0
            mock_message.outdoor_coil_temperature = 26.0
            mock_message.outdoor_ambient_temperature = 19.0
            mock_message.discharge_pipe_temperature = 36
            # group 2
            mock_message.indoor_fan_speed = 424
            mock_message.target_indoor_fan_speed = 416
            mock_message.water_pump_running = False
            # group 3
            mock_message.outdoor_fan_speed = 848
            # group 7
            mock_message.compressor_power = 269

            result = self.device.process_message(b"")

            assert result[DeviceAttributes.compressor_frequency.value] == 28
            assert result[DeviceAttributes.target_compressor_frequency.value] == 25
            assert result[DeviceAttributes.compressor_current.value] == 1
            assert result[DeviceAttributes.compressor_voltage.value] == 232
            assert result[DeviceAttributes.indoor_ambient_temperature.value] == 20.5
            assert result[DeviceAttributes.indoor_coil_temperature.value] == 4.0
            assert result[DeviceAttributes.outdoor_coil_temperature.value] == 26.0
            assert result[DeviceAttributes.outdoor_ambient_temperature.value] == 19.0
            assert result[DeviceAttributes.discharge_pipe_temperature.value] == 36
            assert result[DeviceAttributes.indoor_fan_speed.value] == 424
            assert result[DeviceAttributes.target_indoor_fan_speed.value] == 416
            assert result[DeviceAttributes.water_pump_running.value] is False
            assert result[DeviceAttributes.outdoor_fan_speed.value] == 848
            assert result[DeviceAttributes.compressor_power.value] == 269

    def test_set_attribute_group_data_is_read_only(self) -> None:
        """Test that group data attributes never send a set message."""
        with patch.object(self.device, "build_send") as mock_build_send:
            for attr in [
                DeviceAttributes.compressor_frequency,
                DeviceAttributes.target_compressor_frequency,
                DeviceAttributes.compressor_current,
                DeviceAttributes.compressor_voltage,
                DeviceAttributes.indoor_ambient_temperature,
                DeviceAttributes.indoor_coil_temperature,
                DeviceAttributes.outdoor_coil_temperature,
                DeviceAttributes.outdoor_ambient_temperature,
                DeviceAttributes.discharge_pipe_temperature,
                DeviceAttributes.indoor_fan_speed,
                DeviceAttributes.target_indoor_fan_speed,
                DeviceAttributes.water_pump_running,
                DeviceAttributes.outdoor_fan_speed,
                DeviceAttributes.compressor_power,
            ]:
                self.device.set_attribute(attr.value, 1)
            mock_build_send.assert_not_called()

    @pytest.mark.parametrize(
        ("power", "hvac_mode", "mode"),
        [
            (False, None, 0),
            (False, "", 0),
            (True, "auto", 1),
            (True, "dry", 3),
            (False, "off", 0),
            (False, "invalid", 0),
        ],
    )
    def test_set_target_temperature(
        self,
        power: bool,
        hvac_mode: str | None,
        mode: int,
    ) -> None:
        """Test set target temperature."""
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_raw_target_temperature(22.5, hvac_mode)
            mock_build_send.assert_called_once()
            message = mock_build_send.call_args[0][0]
            assert message.target_temperature == 22.0
            assert message.mode == mode
            assert message.power == power
            self.device._used_subprotocol = True
            self.device.set_raw_target_temperature(22.5, "auto")

    @pytest.mark.parametrize(
        ("temperature", "expected_step_whole", "expected_step_half"),
        [
            (20.2, 20.0, 20.0),
            (20.3, 20.0, 20.5),
            (20.5, 20.0, 20.5),
            (20.7, 21.0, 20.5),
            (20.8, 21.0, 21.0),
        ],
    )
    def test_set_target_temperature_rounded(
        self,
        temperature: float,
        expected_step_whole: float,
        expected_step_half: float,
    ) -> None:
        """Test set target temperature to be rounded."""
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_raw_target_temperature(temperature, "auto")
            mock_build_send.assert_called_once()
            message = mock_build_send.call_args[0][0]
            assert message.target_temperature == expected_step_whole

        self.device._capabilities["half_degree_steps"] = True

        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_raw_target_temperature(temperature, "auto")
            mock_build_send.assert_called_once()
            message = mock_build_send.call_args[0][0]
            assert message.target_temperature == expected_step_half

    @pytest.mark.parametrize(
        ("fahrenheit", "celsius"),
        [
            pytest.param(73, 23.0, id="73F"),
            pytest.param(74, 23.5, id="74F"),
            pytest.param(75, 24.0, id="75F"),
        ],
    )
    def test_set_target_temperature_fahrenheit_half_step(
        self,
        fahrenheit: int,
        celsius: float,
    ) -> None:
        """Fahrenheit targets keep the half-degree bit without half_degree_steps."""
        self.device._attributes[DeviceAttributes.temp_fahrenheit] = True
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_raw_target_temperature((fahrenheit - 32) / 1.8, "auto")
            message = mock_build_send.call_args[0][0]
            assert message.target_temperature == celsius

    def test_process_message_ignores_stale_c0_temperatures_after_new_protocol(
        self,
    ) -> None:
        """After 0x7e temperatures are seen, stale C0 temperatures are ignored."""
        new_protocol_msg = SimpleNamespace(
            body_type=ListTypes.B5,
            has_new_protocol_temperature=True,
            power=True,
            target_temperature=27.0,
            indoor_temperature=28.8,
            outdoor_temperature=None,
        )
        stale_c0_msg = SimpleNamespace(
            body_type=ListTypes.C0,
            power=True,
            target_temperature=16.0,
            indoor_temperature=4.2,
            outdoor_temperature=None,
        )

        with patch(
            "midealocal.devices.ac.MessageACResponse",
            side_effect=[new_protocol_msg, stale_c0_msg],
        ):
            first = self.device.process_message(b"")
            assert first[DeviceAttributes.target_temperature.value] == 27.0
            assert first[DeviceAttributes.indoor_temperature.value] == 28.8

            second = self.device.process_message(b"")
            assert DeviceAttributes.target_temperature.value not in second
            assert DeviceAttributes.indoor_temperature.value not in second
            assert self.device.attributes[DeviceAttributes.target_temperature] == 27.0
            assert self.device.attributes[DeviceAttributes.indoor_temperature] == 28.8

    @staticmethod
    def _new_protocol_temperature_response() -> bytes:
        """Build a B1 query frame carrying a valid 0x7e temperature payload."""
        body = bytearray(62)
        body[0] = 0xB1
        body[1] = 0x01  # one property
        body[2] = 0x7E  # tag 0x7e, low byte
        body[3] = 0x00  # tag 0x7e, high byte
        body[4] = 0x00  # fixed byte of the 5-byte pack
        body[5] = 0x38  # payload length: 56
        payload = bytearray(56)
        payload[1] = 0x1D  # 26.0 C setpoint
        payload[40] = 0x6A  # 28.8 C indoor temperature
        payload[41] = 0x08
        body[6 : 6 + len(payload)] = payload
        header = bytearray([0xAA, 0, 0xAC, 0, 0, 0, 0, 0, 1, 3])
        header[1] = len(header) + len(body)
        frame = header + body
        frame.extend(MessageBase.checksum(frame[1:], MessageChecksum.SUM))
        return bytes(frame)

    def test_process_message_0x7e_temperatures_are_gated_by_model(self) -> None:
        """Only model 22013279 takes temperatures from the 0x7e tag."""
        frame = self._new_protocol_temperature_response()

        # The gate is deliberately model-only, including subtype 1 which was
        # not among the prior subtype allowlist values.
        for subtype in (0, 1, 8):
            device = self._make_device("22013279", subtype)
            status = device.process_message(frame)
            assert status[DeviceAttributes.target_temperature.value] == 26.0
            assert status[DeviceAttributes.indoor_temperature.value] == 28.8
            assert device._prefer_new_protocol_temperature

        # The known 22251759 / 32773 device keeps its C0 temperatures, which
        # include an outdoor reading not available from the 0x7e response.
        other = self._make_device("22251759", 32773)
        status = other.process_message(frame)
        assert DeviceAttributes.target_temperature.value not in status
        assert DeviceAttributes.indoor_temperature.value not in status
        assert not other._prefer_new_protocol_temperature

    def test_process_message_ieco_state_from_b5_notification(self) -> None:
        """ECO is read from the 0x7e notification on iECO units (issue #1180)."""
        device = self._make_device("00000Q1B", 44204)
        caps = device.process_message(
            self._response(_IECO_CAPS),
        )
        assert device._capabilities["ieco"] is True
        assert caps["capabilities"]["ieco"] is True

        status = device.process_message(
            bytes.fromhex(_IECO_NOTIFY_ON),
        )
        assert status[DeviceAttributes.eco_mode.value] is True
        assert device.attributes[DeviceAttributes.eco_mode] is True

        # The unchanged C0 status (ECO bit always clear) must not reset it.
        device.process_message(bytes.fromhex(_C0_ECO_CLEAR))
        assert device.attributes[DeviceAttributes.eco_mode] is True

        status = device.process_message(bytes.fromhex(_IECO_NOTIFY_OFF))
        assert status[DeviceAttributes.eco_mode.value] is False

    def test_process_message_0x7e_ieco_ignored_without_capability(self) -> None:
        """Without the 0x00e3 capability the 0x7e byte does not change ECO."""
        device = self._make_device("00000Q1B", 44204)
        device.process_message(bytes.fromhex(_IECO_NOTIFY_ON))
        assert device.attributes[DeviceAttributes.eco_mode] is False

    def test_process_message_ieco_reading_before_capability_is_applied(self) -> None:
        """An ON 0x7e reading seen before capability 0x00e3 is kept and applied."""
        device = self._make_device("00000Q1B", 44204)
        device.process_message(bytes.fromhex(_IECO_NOTIFY_ON))
        assert device.attributes[DeviceAttributes.eco_mode] is False
        status = device.process_message(
            self._response(_IECO_CAPS),
        )
        assert status[DeviceAttributes.eco_mode.value] is True
        assert device.attributes[DeviceAttributes.eco_mode] is True
        # The C0 ECO bit (always clear on these units) must not override it.
        device.process_message(
            bytes.fromhex(_C0_ECO_CLEAR),
        )
        assert device.attributes[DeviceAttributes.eco_mode] is True

    def _ieco_device_with_reading(self, reading: str) -> MideaACDevice:
        device = self._make_device("00000Q1B", 44204)
        device.process_message(self._response(_IECO_CAPS))
        device.process_message(bytes.fromhex(reading))
        return device

    def test_ieco_eco_write_is_not_cached_until_0x7e_reading(self) -> None:
        """An ECO write ignored by an iECO unit must not stay reported."""
        device = self._ieco_device_with_reading(_IECO_NOTIFY_OFF)
        assert device.attributes[DeviceAttributes.eco_mode] is False
        with patch.object(device, "build_send") as mock_build_send:
            device.set_attribute(DeviceAttributes.eco_mode.value, True)
            assert mock_build_send.call_args[0][0].eco_mode is True
        assert device.attributes[DeviceAttributes.eco_mode] is False
        device.process_message(bytes.fromhex(_C0_ECO_CLEAR))
        assert device.attributes[DeviceAttributes.eco_mode] is False
        device.process_message(bytes.fromhex(_IECO_NOTIFY_ON))
        assert device.attributes[DeviceAttributes.eco_mode] is True

    def test_ieco_on_does_not_set_classic_eco_bit_in_other_commands(self) -> None:
        """With iECO on, unrelated commands keep the last C0 ECO bit (clear)."""
        device = self._ieco_device_with_reading(_IECO_NOTIFY_ON)
        device.process_message(bytes.fromhex(_C0_ECO_CLEAR))
        assert device.attributes[DeviceAttributes.eco_mode] is True
        assert device.make_message_set().eco_mode is False
        with patch.object(device, "build_send") as mock_build_send:
            device.set_attribute(DeviceAttributes.target_temperature.value, 24)
            assert mock_build_send.call_args[0][0].eco_mode is False

    def test_ieco_on_sends_classic_eco_bit_from_last_c0_reading(self) -> None:
        """With iECO on, general writes send the last C0 ECO bit (set)."""
        device = self._ieco_device_with_reading(_IECO_NOTIFY_ON)
        device._c0_eco_mode = True
        assert device.attributes[DeviceAttributes.eco_mode] is True
        assert device.make_message_set().eco_mode is True
        with patch.object(device, "build_send") as mock_build_send:
            device.set_attribute(DeviceAttributes.target_temperature.value, 24)
            assert mock_build_send.call_args[0][0].eco_mode is True

    def test_ieco_subprotocol_message_eco_follows_c0_bit(self) -> None:
        """Sub-protocol writes on iECO follow the C0 bit, not the 0x7e switch."""
        device = self._ieco_device_with_reading(_IECO_NOTIFY_OFF)
        device._used_subprotocol = True
        device._c0_eco_mode = True
        assert device._make_subprotocol_message_set().eco_mode is True
        device._c0_eco_mode = False
        assert device._make_subprotocol_message_set().eco_mode is False

    @pytest.mark.parametrize("preset", ["eco", "none", "boost"])
    @pytest.mark.parametrize("reading", ["ON", "OFF"])
    def test_ieco_set_preset_mode_keeps_confirmed_eco(
        self, preset: str, reading: str
    ) -> None:
        """Presets must not overwrite the 0x7e-confirmed ECO state on iECO."""
        device = self._ieco_device_with_reading(
            _IECO_NOTIFY_ON if reading == "ON" else _IECO_NOTIFY_OFF
        )
        confirmed = reading == "ON"
        with patch.object(device, "build_send"):
            device.set_preset_mode(preset)
        assert device.attributes[DeviceAttributes.eco_mode] is confirmed

    def test_ieco_set_preset_eco_then_none_sends_both_commands(self) -> None:
        """An immediate eco-then-none still sends ECO on then off on iECO."""
        device = self._ieco_device_with_reading(_IECO_NOTIFY_OFF)
        with patch.object(device, "build_send") as mock_build_send:
            device.set_preset_mode("eco")
            device.set_preset_mode("none")
        sent = [call.args[0].eco_mode for call in mock_build_send.call_args_list]
        assert sent == [True, False]
        assert device.attributes[DeviceAttributes.eco_mode] is False

    def test_ieco_eco_then_first_reading_then_none_sends_eco_off(self) -> None:
        """An ECO request made before the first 0x7e reading can still be cancelled."""
        device = self._make_device("00000Q1B", 44204)
        device.process_message(self._response(_IECO_CAPS))
        with patch.object(device, "build_send") as mock_build_send:
            device.set_preset_mode("eco")
            device.process_message(bytes.fromhex(_IECO_NOTIFY_OFF))
            device.set_preset_mode("none")
        sent = [call.args[0].eco_mode for call in mock_build_send.call_args_list]
        assert sent == [True, False]

    @pytest.mark.parametrize(
        ("preset", "expected"), [("eco", True), ("none", False), ("boost", False)]
    )
    def test_non_ieco_set_preset_mode_is_optimistic(
        self, preset: str, expected: bool
    ) -> None:
        """Without iECO the preset keeps its optimistic ECO caching."""
        device = self._make_device("00000Q1B", 44204)
        device._attributes[DeviceAttributes.eco_mode] = preset == "none"
        with patch.object(device, "build_send"):
            device.set_preset_mode(preset)
        assert device.attributes[DeviceAttributes.eco_mode] is expected

    def test_non_ieco_eco_write_is_cached(self) -> None:
        """Without iECO, an ECO write is cached as the eco_mode attribute."""
        device = self._make_device("00000Q1B", 44204)
        with patch.object(device, "build_send") as mock_build_send:
            device.set_attribute(DeviceAttributes.eco_mode.value, True)
            assert mock_build_send.call_args[0][0].eco_mode is True
        assert device.attributes[DeviceAttributes.eco_mode] is True

    def test_power_saving_control(self) -> None:
        """Test power saving control and preset exclusivity."""
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_attribute(DeviceAttributes.power_saving, True)
            message = mock_build_send.call_args[0][0]
            assert message.power_saving
            assert not message.boost_mode
            assert not message.sleep_mode
            assert not message.eco_mode
            assert not message.comfort_mode
            assert not message.frost_protect

            self.device._attributes[DeviceAttributes.power_saving] = True
            self.device.set_raw_target_temperature(22.5, None)
            message = mock_build_send.call_args[0][0]
            assert message.power_saving

            self.device.set_attribute(DeviceAttributes.boost_mode, True)
            message = mock_build_send.call_args[0][0]
            assert message.boost_mode
            assert not message.power_saving

    def test_power_saving_unsupported_for_subprotocol(self) -> None:
        """Test power saving is not sent with the unsupported subprotocol."""
        self.device._used_subprotocol = True
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_attribute(DeviceAttributes.power_saving, True)
            mock_build_send.assert_not_called()

    def test_set_swing(self) -> None:
        """Test set swing."""
        with patch.object(self.device, "send_message_v2") as mock_build_send:
            self.device._set_swing(True, False)
            mock_build_send.assert_called()

    def test_self_clean_syncs_from_self_clean_active(self) -> None:
        """Test that self_clean attribute tracks self_clean_active status reports."""
        with patch("midealocal.devices.ac.MessageACResponse") as mock_message_response:
            mock_message = mock_message_response.return_value
            mock_message.used_subprotocol = False
            mock_message.power = False
            mock_message.fresh_air_power = False
            mock_message.fresh_air_fan_speed = 0
            mock_message.fresh_air_1 = None
            mock_message.fresh_air_2 = None
            mock_message.swing_vertical = False
            mock_message.indoor_temperature = None
            mock_message.outdoor_temperature = None
            mock_message.indoor_humidity = None
            mock_message.total_energy_consumption = None
            mock_message.current_energy_consumption = None
            mock_message.realtime_power = None

            mock_message.self_clean_active = True
            result = self.device.process_message(b"")
            assert result[DeviceAttributes.self_clean.value] is True
            assert self.device.attributes[DeviceAttributes.self_clean] is True

            mock_message.self_clean_active = False
            result = self.device.process_message(b"")
            assert result[DeviceAttributes.self_clean.value] is False
            assert self.device.attributes[DeviceAttributes.self_clean] is False

    def test_self_clean_ignores_stale_status_after_set(self) -> None:
        """Test stale self-clean status does not undo a pending command."""
        with patch("midealocal.devices.ac.MessageACResponse") as mock_message_response:
            mock_message = mock_message_response.return_value
            mock_message.used_subprotocol = False
            mock_message.power = False
            mock_message.fresh_air_power = False
            mock_message.fresh_air_fan_speed = 0
            mock_message.fresh_air_1 = None
            mock_message.fresh_air_2 = None
            mock_message.swing_vertical = False
            mock_message.indoor_temperature = None
            mock_message.outdoor_temperature = None
            mock_message.indoor_humidity = None
            mock_message.total_energy_consumption = None
            mock_message.current_energy_consumption = None
            mock_message.realtime_power = None
            del mock_message.self_clean

            self.device._pending_self_clean = (True, 100.0)
            mock_message.self_clean_active = False
            with patch("midealocal.devices.ac.time.monotonic", return_value=101.0):
                result = self.device.process_message(b"")

            assert DeviceAttributes.self_clean.value not in result
            assert self.device.attributes[DeviceAttributes.self_clean] is False
            assert self.device._pending_self_clean == (True, 100.0)

            mock_message.self_clean_active = True
            with patch("midealocal.devices.ac.time.monotonic", return_value=102.0):
                result = self.device.process_message(b"")

            assert result[DeviceAttributes.self_clean.value] is True
            assert self.device.attributes[DeviceAttributes.self_clean] is True
            assert self.device._pending_self_clean is None

    def test_self_clean_accepts_status_after_refresh_interval(self) -> None:
        """Test stale-status guard expires after the configured refresh interval."""
        with patch("midealocal.devices.ac.MessageACResponse") as mock_message_response:
            mock_message = mock_message_response.return_value
            mock_message.used_subprotocol = False
            mock_message.power = False
            mock_message.fresh_air_power = False
            mock_message.fresh_air_fan_speed = 0
            mock_message.fresh_air_1 = None
            mock_message.fresh_air_2 = None
            mock_message.swing_vertical = False
            mock_message.indoor_temperature = None
            mock_message.outdoor_temperature = None
            mock_message.indoor_humidity = None
            mock_message.total_energy_consumption = None
            mock_message.current_energy_consumption = None
            mock_message.realtime_power = None
            del mock_message.self_clean

            self.device.set_refresh_interval(5)
            self.device._pending_self_clean = (True, 100.0)
            mock_message.self_clean_active = False
            with patch("midealocal.devices.ac.time.monotonic", return_value=106.0):
                result = self.device.process_message(b"")

            assert result[DeviceAttributes.self_clean.value] is False
            assert self.device.attributes[DeviceAttributes.self_clean] is False
            assert self.device._pending_self_clean is None

    def test_self_clean_accepts_status_at_refresh_interval_boundary(self) -> None:
        """Test stale-status guard expires exactly at the refresh interval."""
        with patch("midealocal.devices.ac.MessageACResponse") as mock_message_response:
            mock_message = mock_message_response.return_value
            mock_message.used_subprotocol = False
            mock_message.power = False
            mock_message.fresh_air_power = False
            mock_message.fresh_air_fan_speed = 0
            mock_message.fresh_air_1 = None
            mock_message.fresh_air_2 = None
            mock_message.swing_vertical = False
            mock_message.indoor_temperature = None
            mock_message.outdoor_temperature = None
            mock_message.indoor_humidity = None
            mock_message.total_energy_consumption = None
            mock_message.current_energy_consumption = None
            mock_message.realtime_power = None
            del mock_message.self_clean

            self.device.set_refresh_interval(5)
            self.device._pending_self_clean = (True, 100.0)
            mock_message.self_clean_active = False
            with patch("midealocal.devices.ac.time.monotonic", return_value=105.0):
                result = self.device.process_message(b"")

            assert result[DeviceAttributes.self_clean.value] is False
            assert self.device.attributes[DeviceAttributes.self_clean] is False
            assert self.device._pending_self_clean is None

    def test_set_self_clean_updates_status_after_send(self) -> None:
        """Test self-clean command publishes its requested state after sending."""
        updates: list[dict[str, bool]] = []
        self.device.register_update(updates.append)

        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_attribute(DeviceAttributes.self_clean, True)

        mock_build_send.assert_called_once()
        assert self.device.attributes[DeviceAttributes.self_clean] is True
        assert updates == [{DeviceAttributes.self_clean.value: True}]
        assert self.device._pending_self_clean is not None
        assert self.device._pending_self_clean[0] is True

    def test_set_self_clean_does_not_update_when_send_fails(self) -> None:
        """Test a failed self-clean command does not publish the requested state."""
        updates: list[dict[str, bool]] = []
        self.device.register_update(updates.append)

        with (
            patch.object(
                self.device,
                "build_send",
                side_effect=OSError("send failed"),
            ),
            pytest.raises(OSError, match="send failed"),
        ):
            self.device.set_attribute(DeviceAttributes.self_clean, True)

        assert self.device.attributes[DeviceAttributes.self_clean] is False
        assert updates == []
        assert self.device._pending_self_clean is None

    def test_hvac_modes(self) -> None:
        """Test hvac_modes lists every generic HVAC mode name by default."""
        assert self.device.raw_hvac_modes == [
            "off",
            "auto",
            "cool",
            "dry",
            "heat",
            "fan_only",
        ]

    def test_hvac_modes_filtered_by_capabilities(self) -> None:
        """Test hvac_modes excludes modes the B5 capabilities say are unsupported.

        off and fan_only have no capability key, so they're always kept.
        """
        self.device._capabilities.update(
            {"auto_mode": False, "cool_mode": True, "dry_mode": False},
        )
        assert self.device.raw_hvac_modes == ["off", "cool", "heat", "fan_only"]

    def test_set_hvac_mode_rejects_a_capability_filtered_mode(self) -> None:
        """Test set_hvac_mode raises for a mode hidden by the capabilities."""
        self.device._capabilities["auto_mode"] = False
        with (
            patch.object(self.device, "build_send") as mock_build_send,
            pytest.raises(ValueError, match="Unsupported hvac mode"),
        ):
            self.device.set_raw_hvac_mode("auto")
        mock_build_send.assert_not_called()

    def test_set_hvac_mode_index_unaffected_by_capability_filtering(self) -> None:
        """Test the wire mode index stays fixed even when a mode is filtered out.

        hvac_modes is filtered for display/validation, but hvac_mode()/
        set_hvac_mode() must still index against the full, fixed list, since
        the wire's mode int (e.g. 2 for "cool") never changes based on what
        the capability response says is supported.
        """
        self.device._capabilities["auto_mode"] = False
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_raw_hvac_mode("cool")
            message = mock_build_send.call_args[0][0]
            assert message.mode == 2

    @pytest.mark.parametrize(
        ("power", "mode", "expected"),
        [
            (True, 1, "auto"),
            (True, 3, "dry"),
            (False, 1, "off"),
            (True, 999, None),
            (True, 0, None),
            ("not_a_bool", 1, None),
            (True, "not_an_int", None),
        ],
    )
    def test_hvac_mode(
        self,
        power: bool | str,
        mode: int | str,
        expected: str | None,
    ) -> None:
        """Test hvac_mode across power/mode edge cases."""
        self.device._attributes[DeviceAttributes.power] = power
        self.device._attributes[DeviceAttributes.mode] = mode
        assert self.device.raw_hvac_mode() == expected

    def test_set_hvac_mode_unsupported(self) -> None:
        """Test unsupported MideaHVACMode."""
        with pytest.raises(ValueError, match="Unsupported hvac mode"):
            self.device.set_hvac_mode(DummyHVACMode.INVALID)

    def test_set_hvac_mode_off_powers_off(self) -> None:
        """Test set_hvac_mode with off powers the device off."""
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_raw_hvac_mode("off")
            message = mock_build_send.call_args[0][0]
            assert message.power is False

    def test_set_hvac_mode_sets_mode_index(self) -> None:
        """Test set_hvac_mode writes the matching protocol mode index."""
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_raw_hvac_mode("heat")
            message = mock_build_send.call_args[0][0]
            assert message.mode == 4

    def test_set_hvac_mode_unsupported_value_raises(self) -> None:
        """Test set_hvac_mode raises for a mode not in hvac_modes."""
        with (
            patch.object(self.device, "build_send") as mock_build_send,
            pytest.raises(ValueError, match="Unsupported hvac mode"),
        ):
            self.device.set_raw_hvac_mode("not_a_real_mode")
        mock_build_send.assert_not_called()

    @pytest.mark.parametrize(
        ("fan_speed", "expected_mode"),
        [
            (102, "auto"),
            (100, "full"),
            (80, "high"),
            (60, "medium"),
            (40, "low"),
            (20, "silent"),
            (0, "silent"),
        ],
    )
    def test_fan_mode(self, fan_speed: int, expected_mode: str) -> None:
        """Test fan_mode is derived from fan_speed via thresholds."""
        self.device._attributes[DeviceAttributes.fan_speed] = fan_speed
        assert self.device.raw_fan_mode == expected_mode

    def test_set_fun_mode_unsupported(self) -> None:
        """Test unsupported MideaFanMode."""
        with pytest.raises(ValueError, match="Unsupported fan mode"):
            self.device.set_fan_mode(DummyFanMode.INVALID)

    def test_fan_mode_invalid_type_returns_none(self) -> None:
        """Test fan_mode returns None for an unexpected attribute type."""
        self.device._attributes[DeviceAttributes.fan_speed] = "auto"
        assert self.device.raw_fan_mode is None

    def test_fan_modes(self) -> None:
        """Test fan_modes lists every named speed."""
        assert self.device.raw_fan_modes == [
            "silent",
            "low",
            "medium",
            "high",
            "full",
            "auto",
        ]

    def test_set_fan_mode(self) -> None:
        """Test set_fan_mode writes the matching fan_speed set-point."""
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_raw_fan_mode("high")
            message = mock_build_send.call_args[0][0]
            assert message.fan_speed == 80

    def test_set_fan_mode_unsupported_value_raises(self) -> None:
        """Test set_fan_mode raises for a mode not in ACFanSpeed."""
        with (
            patch.object(self.device, "build_send") as mock_build_send,
            pytest.raises(ValueError, match="Unsupported fan mode"),
        ):
            self.device.set_raw_fan_mode("not_a_real_mode")
        mock_build_send.assert_not_called()

    @pytest.mark.parametrize(
        ("swing_vertical", "swing_horizontal", "expected_mode"),
        [
            (False, False, "off"),
            (True, False, "vertical"),
            (False, True, "horizontal"),
            (True, True, "both"),
        ],
    )
    def test_swing_mode(
        self,
        swing_vertical: bool,
        swing_horizontal: bool,
        expected_mode: str,
    ) -> None:
        """Test swing_mode is derived from the vertical/horizontal flags."""
        self.device._attributes[DeviceAttributes.swing_vertical] = swing_vertical
        self.device._attributes[DeviceAttributes.swing_horizontal] = swing_horizontal
        assert self.device.raw_swing_mode == expected_mode

    def test_set_swing_mode_unsupported(self) -> None:
        """Test unsupported MideaSwingMode."""
        with pytest.raises(ValueError, match="Unsupported swing mode"):
            self.device.set_swing_mode(DummySwingMode.INVALID)

    def test_swing_modes(self) -> None:
        """Test swing_modes lists every combination."""
        assert self.device.raw_swing_modes == ["off", "vertical", "horizontal", "both"]

    def test_set_swing_mode(self) -> None:
        """Test set_swing_mode maps a mode name to the vertical/horizontal flags."""
        with patch.object(self.device, "build_send") as mock_build_send:
            self.device.set_raw_swing_mode("both")
            message = mock_build_send.call_args[0][0]
            assert message.swing_vertical is True
            assert message.swing_horizontal is True

    def test_set_swing_mode_unsupported_value_raises(self) -> None:
        """Test set_swing_mode raises for a mode not in _swing_modes."""
        with (
            patch.object(self.device, "build_send") as mock_build_send,
            pytest.raises(ValueError, match="Unsupported swing mode"),
        ):
            self.device.set_raw_swing_mode("not_a_real_mode")
        mock_build_send.assert_not_called()

    def test_swing_unsupported_on_bb_subprotocol(self) -> None:
        """Test swing is not advertised or settable on BB subprotocol devices.

        MessageSubProtocolSet has no swing fields at all, so set_swing would
        silently do nothing; swing must be withheld instead.
        """
        self.device._used_subprotocol = True
        assert self.device.raw_swing_modes is not None
        assert len(self.device.raw_swing_modes) == 0
        assert self.device.raw_swing_mode is None
        with (
            patch.object(self.device, "build_send") as mock_build_send,
            pytest.raises(ValueError, match="Unsupported swing mode"),
        ):
            self.device.set_raw_swing_mode("both")
        mock_build_send.assert_not_called()

    def test_make_message_set_with_missing_attrs(self) -> None:
        """Test make message set with attributes removed from the device."""
        message = self.device.make_message_set()
        assert not message.anion

        with patch("midealocal.devices.ac.MessageACResponse") as mock_message_response:
            mock_message = mock_message_response.return_value
            mock_message.anion = True
            mock_message.prompt_tone = False
            mock_message.power = True
            mock_message.mode = 1
            mock_message.target_temperature = 25.0
            mock_message.fan_speed = 102
            mock_message.swing_vertical = True
            mock_message.swing_horizontal = True
            mock_message.smart_eye = True
            mock_message.dry = True
            mock_message.aux_heating = True
            mock_message.boost_mode = True
            mock_message.power_saving = True
            mock_message.sleep_mode = True
            mock_message.frost_protect = True
            mock_message.comfort_mode = True
            mock_message.eco_mode = True
            mock_message.natural_wind = True
            mock_message.temp_fahrenheit = True
            mock_message.screen_display = True
            mock_message.screen_display_alternate = True
            mock_message.full_dust = True
            mock_message.indoor_temperature = None
            mock_message.outdoor_temperature = None
            mock_message.indoor_humidity = None
            mock_message.breezeless = True
            mock_message.total_energy_consumption = None
            mock_message.current_energy_consumption = None
            mock_message.realtime_power = None
            mock_message.fresh_air_power = True
            mock_message.fresh_air_fan_speed = 0
            mock_message.fresh_air_1 = 1
            mock_message.fresh_air_2 = 1
            mock_message.out_silent = True
            self.device.process_message(b"")

        message = self.device.make_message_set()
        assert message.anion
        self.device._attributes.pop(DeviceAttributes.anion)
        message = self.device.make_message_set()
        assert not message.anion

    @pytest.mark.parametrize(
        ("power", "mode", "frequency", "expected"),
        [
            pytest.param(True, 2, 52, MideaHVACAction.COOLING, id="cool_running"),
            pytest.param(True, 2, 0, MideaHVACAction.IDLE, id="cool_stopped"),
            pytest.param(True, 2, None, None, id="cool_frequency_unknown"),
            pytest.param(True, 4, 60, MideaHVACAction.HEATING, id="heat_running"),
            pytest.param(True, 4, 0, MideaHVACAction.IDLE, id="heat_stopped"),
            pytest.param(True, 4, None, None, id="heat_frequency_unknown"),
            pytest.param(True, 3, 30, MideaHVACAction.DRYING, id="dry_running"),
            pytest.param(True, 3, 0, MideaHVACAction.IDLE, id="dry_stopped"),
            pytest.param(True, 3, None, None, id="dry_frequency_unknown"),
            pytest.param(True, 1, 40, None, id="auto_running"),
            pytest.param(True, 1, 0, MideaHVACAction.IDLE, id="auto_stopped"),
            pytest.param(True, 5, 40, MideaHVACAction.FAN, id="fan_only"),
            pytest.param(False, 2, 52, MideaHVACAction.OFF, id="powered_off"),
            pytest.param(None, 2, 52, None, id="power_unknown"),
            pytest.param(None, 2, 0, None, id="power_unknown_compressor_stopped"),
            pytest.param(True, 0, 52, None, id="mode_zero_while_powered_on"),
            pytest.param(True, 9, 52, None, id="mode_unrecognised"),
            pytest.param(True, 9, 0, None, id="mode_unrecognised_compressor_stopped"),
            pytest.param(True, 2, "52", None, id="frequency_not_int"),
        ],
    )
    def test_hvac_action(
        self,
        power: bool | None,
        mode: int,
        frequency: int | str | None,
        expected: MideaHVACAction | None,
    ) -> None:
        """Test hvac_action from power, mode and compressor frequency."""
        self.device._attributes[DeviceAttributes.power] = power
        self.device._attributes[DeviceAttributes.mode] = mode
        self.device._attributes[DeviceAttributes.compressor_frequency] = frequency
        assert self.device.hvac_action() == expected
        assert self.device.raw_hvac_action() == expected

    def test_hvac_action_follows_c1_frequency(self) -> None:
        """Test hvac_action follows the compressor frequency in a C1 reply."""
        device = self._make_device("22390001", 8)
        device._attributes[DeviceAttributes.power] = True
        device._attributes[DeviceAttributes.mode] = 2
        body = bytearray(15)
        body[0] = 0xC1
        body[3] = 0x41
        body[4] = 47
        device.process_message(self._response(body))
        assert device.hvac_action() == MideaHVACAction.COOLING
        body[4] = 0
        device.process_message(self._response(body))
        assert device.hvac_action() == MideaHVACAction.IDLE

    def test_hvac_action_follows_bb_frequency(self) -> None:
        """Test hvac_action follows the compressor frequency in a BB 0x30 reply."""
        device = self._make_device("23096633", 1)
        device._attributes[DeviceAttributes.power] = True
        device._attributes[DeviceAttributes.mode] = 4
        outdoor_body = bytearray(24)
        outdoor_body[:6] = bytearray([0xBB, 0, 0, 0, 0, 0x30])
        outdoor_body[17] = 47
        device.process_message(self._response(outdoor_body))
        assert device.hvac_action() == MideaHVACAction.HEATING
        outdoor_body[17] = 0
        device.process_message(self._response(outdoor_body))
        assert device.hvac_action() == MideaHVACAction.IDLE

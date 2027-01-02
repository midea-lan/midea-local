# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Midea local AC device."""

import logging
import math
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Unpack, cast, override

from midealocal.base_classes.climate import (
    DEFAULT_MAX_TARGET_TEMPERATURE,
    DEFAULT_MIN_TARGET_TEMPERATURE,
    TEMPERATURE_STEP_HALF,
    TEMPERATURE_STEP_WHOLE,
    MideaClimateDevice,
    MideaFanMode,
    MideaHVACAction,
    MideaHVACMode,
    MideaPreset,
    MideaSwingMode,
)
from midealocal.const import DeviceType
from midealocal.const.climate_exceptions import AC_EXCEPTIONS
from midealocal.device import (
    SKIP_ATTRIBUTE,
    AttrValue,
    MideaDeviceInitKwargs,
    SkipAttribute,
)
from midealocal.message import ListTypes

from .message import (
    BCD_ENERGY_FORMATS,
    FOLLOW_ME_MAX_TEMPERATURE,
    FOLLOW_ME_MIN_TEMPERATURE,
    TOSHIBA_PROTOCOL_VERSION,
    ACFanSpeed,
    ACSwingMode,
    DeviceAttributes,
    MessageACResponse,
    MessageCapabilitiesAdditionalQuery,
    MessageCapabilitiesQuery,
    MessageFollowMeTemperature,
    MessageGeneralSet,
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
    MessageSubProtocolSet,
    MessageToggleDisplay,
    MessageToshibaSet,
    PowerFormats,
    ToshibaBreezelessDirection,
    ToshibaDehumidifyMode,
)

_LOGGER = logging.getLogger(__name__)

ACQuery = (
    MessageSubProtocolQuery
    | MessageQuery
    | MessageNewProtocolQuery
    | MessagePowerQuery
    | MessageHumidityQuery
    | MessageGroupZeroQuery
    | MessageGroupOneQuery
    | MessageGroupThreeQuery
    | MessageGroupTwoQuery
    | MessageGroupSevenQuery
    | MessageCapabilitiesQuery
    | MessageCapabilitiesAdditionalQuery
)

# AC mode constants
DRY_MODE = 3


class DeviceHVACMode(MideaHVACMode):
    """Midea AC HVAC modes."""

    OFF = 0
    AUTO = 1
    COOL = 2
    DRY = 3
    HEAT = 4
    FAN_ONLY = 5


BB_FRESH_AIR_DEFAULT_SPEED = 60
# The BB exhaust preset map has no "medium" (60) entry; use the first
# advertised non-silent exhaust mode when a power-on command has no prior speed.
BB_FRESH_AIR_EXHAUST_DEFAULT_SPEED = 80


@dataclass(frozen=True)
class ACModelCapabilities:
    """Capabilities verified for an exact AC model and subtype."""

    attributes: frozenset[DeviceAttributes] = frozenset()
    uses_bb_protocol: bool = False
    has_bb_fresh_air: bool = False


DEFAULT_AC_MODEL_CAPABILITIES = ACModelCapabilities()
# These BB fields use model-specific offsets and command payloads observed on
# exact model/subtype pairs. Keep unrelated devices hidden from attributes and
# commands whose bytes may have a different meaning on other firmware.
AC_MODEL_CAPABILITIES = {
    ("23096633", 1): ACModelCapabilities(
        attributes=frozenset(
            {
                DeviceAttributes.fresh_air_exhaust_power,
                DeviceAttributes.fresh_air_exhaust_speed,
                DeviceAttributes.fresh_air_exhaust_mode,
            },
        ),
        uses_bb_protocol=True,
        has_bb_fresh_air=True,
    ),
}

# The 0x7e new-protocol temperature payload layout is verified only for model
# 22013279, whose C0 temperature fields are stale. Model 22251759 / subtype
# 32773 has a useful C0 outdoor temperature; accepting its 0x7e response would
# replace that value with None and then suppress subsequent C0 temperatures.
# https://github.com/wuwentao/midea_ac_lan/issues/893
NEW_PROTOCOL_TEMPERATURE_MODELS = frozenset({"22013279"})

# Energy counters decoded from C1 group 0x44.
ENERGY_COUNTER_ATTRIBUTES = (
    DeviceAttributes.total_energy_consumption,
    DeviceAttributes.total_operating_consumption,
    DeviceAttributes.current_energy_consumption,
)

STALE_C0_TEMPERATURE_ATTRIBUTES = (
    DeviceAttributes.target_temperature,
    DeviceAttributes.indoor_temperature,
    DeviceAttributes.outdoor_temperature,
)

# Toshiba IoLife units (manufacturer code 0008) speak their own property
# protocol; see ToshibaPropertyTags.
# Setpoint range of the Toshiba IoLife target_temperature property, in degrees C.
TOSHIBA_MIN_TARGET_TEMPERATURE = 16.0
TOSHIBA_MAX_TARGET_TEMPERATURE = 32.0
# Upper bound the Toshiba IoLife firmware accepts for a deflector angle.
TOSHIBA_MAX_WIND_ANGLE = 100
# The app's keep-as-is marker for a deflector axis, which the firmware refuses.
TOSHIBA_WIND_ANGLE_UNCHANGED = 0xFF


def _toshiba_wind_angle(
    angles: Mapping[int, str],
    value: bool | float | str,
) -> int | None:
    """Resolve a deflector position name (or a raw 0-100 value) to its byte."""
    for raw, name in angles.items():
        if name == value:
            return raw
    try:
        raw_value = float(value)
    except (TypeError, ValueError):
        return None
    # Check before truncating, so 100.9 or -0.9 is refused rather than clamped;
    # NaN and infinities fail the comparison too.
    if not 0 <= raw_value <= TOSHIBA_MAX_WIND_ANGLE:
        return None
    return int(raw_value)


class MideaACDevice(MideaClimateDevice):
    """Midea AC device."""

    _capabilities_attr: ClassVar[dict[str, DeviceAttributes]] = {
        "anion": DeviceAttributes.anion,
        "rate_select": DeviceAttributes.rate_select,
        "sound": DeviceAttributes.sound,
        "display_control": DeviceAttributes.screen_display,
        "humidity": DeviceAttributes.indoor_humidity,
        "swing_horizontal_angle": DeviceAttributes.wind_lr_angle,
        "swing_vertical_angle": DeviceAttributes.wind_ud_angle,
    }

    _fresh_air_fan_speeds: ClassVar[dict[int, str]] = {
        0: "off",
        20: "silent",
        40: "low",
        60: "medium",
        80: "high",
        100: "full",
    }

    _bb_fresh_air_fan_speeds: ClassVar[dict[int, str]] = {
        0: "off",
        40: "low",
        60: "medium",
        80: "high",
        100: "full",
    }

    _bb_fresh_air_exhaust_speeds: ClassVar[dict[int, str]] = {
        0: "off",
        20: "silent",
        80: "high",
        100: "full",
    }

    _wind_lr_angles: ClassVar[dict[int, str]] = {
        0: "off",
        1: "left",
        25: "left_mid",
        50: "middle",
        75: "right_mid",
        100: "right",
    }

    _wind_ud_angles: ClassVar[dict[int, str]] = {
        0: "off",
        1: "up",
        25: "up_mid",
        50: "middle",
        75: "down_mid",
        100: "down",
    }

    _rate_selects: ClassVar[dict[int, str]] = {
        1: "1",
        20: "20",
        40: "40",
        60: "60",
        80: "80",
        100: "100",
    }

    # Devices whose B5 b5_electricity capability sets RATE_SELECT_2_LEVEL_BIT
    # only support two gears, not the full five-gear table above.
    _rate_selects_2_level: ClassVar[dict[int, str]] = {
        50: "50",
        75: "75",
        100: "100",
    }

    # Generic HVAC mode names, ordered to match the protocol's mode index.
    # Fixed and never filtered: hvac_mode()/set_hvac_mode() index into this
    # to convert to/from the wire's mode int, which is unaffected by which
    # modes the B5 capability response says this unit actually supports.
    _all_hvac_modes: ClassVar[list[DeviceHVACMode]] = [
        DeviceHVACMode.OFF,
        DeviceHVACMode.AUTO,
        DeviceHVACMode.COOL,
        DeviceHVACMode.DRY,
        DeviceHVACMode.HEAT,
        DeviceHVACMode.FAN_ONLY,
    ]

    # hvac_action while the compressor runs. AUTO is left out: the device
    # doesn't report whether it is heating or cooling.
    _running_hvac_actions: ClassVar[Mapping[MideaHVACMode, MideaHVACAction]] = {
        DeviceHVACMode.COOL: MideaHVACAction.COOLING,
        DeviceHVACMode.DRY: MideaHVACAction.DRYING,
        DeviceHVACMode.HEAT: MideaHVACAction.HEATING,
    }

    # Bucket boundaries for the get-side threshold scan: each pair is the
    # next-lower set-point's value paired with the bucket name above it.
    _fan_speed_thresholds: ClassVar[tuple[tuple[int, ACFanSpeed], ...]] = (
        (ACFanSpeed.FULL, ACFanSpeed.AUTO),
        (ACFanSpeed.HIGH, ACFanSpeed.FULL),
        (ACFanSpeed.MEDIUM, ACFanSpeed.HIGH),
        (ACFanSpeed.LOW, ACFanSpeed.MEDIUM),
        (ACFanSpeed.SILENT, ACFanSpeed.LOW),
    )

    # BB (sub-protocol) devices: MessageSubProtocolSet doesn't serialize
    # comfort_mode/frost_protect, so comfort/away are excluded for them below.
    _all_preset_attributes: ClassVar[dict[MideaPreset, str]] = {
        MideaPreset.COMFORT: DeviceAttributes.comfort_mode,
        MideaPreset.ECO: DeviceAttributes.eco_mode,
        MideaPreset.BOOST: DeviceAttributes.boost_mode,
        MideaPreset.SLEEP: DeviceAttributes.sleep_mode,
        MideaPreset.AWAY: DeviceAttributes.frost_protect,
    }
    _bb_unsupported_presets: ClassVar[frozenset[MideaPreset]] = frozenset(
        {MideaPreset.COMFORT, MideaPreset.AWAY},
    )
    # Toshiba IoLife comfort_mode (0x55) is inert on the units tested (model
    # 0000000F, device-tested in every mode), so only eco is offered.
    _toshiba_preset_attributes: ClassVar[dict[MideaPreset, str]] = {
        MideaPreset.ECO: DeviceAttributes.eco_mode,
    }

    _swing_modes: ClassVar[dict[ACSwingMode, tuple[bool, bool]]] = {
        ACSwingMode.OFF: (False, False),
        ACSwingMode.VERTICAL: (True, False),
        ACSwingMode.HORIZONTAL: (False, True),
        ACSwingMode.BOTH: (True, True),
    }

    def __init__(
        self,
        **kwargs: Unpack[MideaDeviceInitKwargs],
    ) -> None:
        """Initialize Midea AC device."""
        super().__init__(
            device_type=DeviceType.AC,
            **kwargs,
            attributes={
                DeviceAttributes.prompt_tone: True,
                DeviceAttributes.power: False,
                DeviceAttributes.mode: 0,
                DeviceAttributes.target_temperature: 24.0,
                DeviceAttributes.min_temperature: None,
                DeviceAttributes.max_temperature: None,
                DeviceAttributes.fan_speed: 102,
                DeviceAttributes.swing_vertical: False,
                DeviceAttributes.swing_horizontal: False,
                DeviceAttributes.smart_eye: False,
                DeviceAttributes.dry: False,
                DeviceAttributes.aux_heating: False,
                DeviceAttributes.boost_mode: False,
                DeviceAttributes.follow_me: False,
                DeviceAttributes.follow_me_temperature: None,
                DeviceAttributes.power_saving: False,
                DeviceAttributes.sleep_mode: False,
                DeviceAttributes.frost_protect: False,
                DeviceAttributes.comfort_mode: False,
                DeviceAttributes.eco_mode: False,
                DeviceAttributes.natural_wind: False,
                DeviceAttributes.temp_fahrenheit: False,
                DeviceAttributes.screen_display: False,
                DeviceAttributes.screen_display_alternate: False,
                DeviceAttributes.full_dust: False,
                DeviceAttributes.indoor_temperature: None,
                DeviceAttributes.outdoor_temperature: None,
                DeviceAttributes.indirect_wind: False,
                DeviceAttributes.indoor_humidity: None,
                DeviceAttributes.breezeless: False,
                DeviceAttributes.total_energy_consumption: None,
                DeviceAttributes.total_operating_consumption: None,
                DeviceAttributes.current_energy_consumption: None,
                DeviceAttributes.realtime_power: None,
                DeviceAttributes.electrify_time: None,
                DeviceAttributes.total_operating_time: None,
                DeviceAttributes.current_operating_time: None,
                DeviceAttributes.fresh_air_power: False,
                DeviceAttributes.fresh_air_fan_speed: 0,
                DeviceAttributes.fresh_air_mode: None,
                DeviceAttributes.fresh_air_1: None,
                DeviceAttributes.fresh_air_2: None,
                DeviceAttributes.wind_lr_angle: None,
                DeviceAttributes.wind_ud_angle: None,
                DeviceAttributes.rate_select: None,
                DeviceAttributes.out_silent: False,
                DeviceAttributes.anion: False,
                DeviceAttributes.sound: True,
                DeviceAttributes.self_clean: False,
                DeviceAttributes.pmv: None,
                DeviceAttributes.error_code: 0,
                DeviceAttributes.compressor_frequency: None,
                DeviceAttributes.target_compressor_frequency: None,
                DeviceAttributes.compressor_current: None,
                DeviceAttributes.compressor_voltage: None,
                DeviceAttributes.indoor_ambient_temperature: None,
                DeviceAttributes.indoor_coil_temperature: None,
                DeviceAttributes.outdoor_coil_temperature: None,
                DeviceAttributes.outdoor_ambient_temperature: None,
                DeviceAttributes.discharge_pipe_temperature: None,
                DeviceAttributes.indoor_fan_speed: None,
                DeviceAttributes.target_indoor_fan_speed: None,
                DeviceAttributes.water_pump_running: None,
                DeviceAttributes.outdoor_fan_speed: None,
                DeviceAttributes.compressor_power: None,
            },
        )
        self._is_filter_reset_supported = True
        self._model_key = (str(self.model), int(self.subtype))
        self._model_capabilities = AC_MODEL_CAPABILITIES.get(
            self._model_key,
            DEFAULT_AC_MODEL_CAPABILITIES,
        )
        self._attributes.update(
            dict.fromkeys(self._model_capabilities.attributes),
        )
        self._fresh_air_version: DeviceAttributes | None = None
        self._pending_self_clean: tuple[bool, float] | None = None
        self._exceptions = AC_EXCEPTIONS.get(
            (str(self.model), None),
            AC_EXCEPTIONS.get((str(self.model), self.subtype), {}),
        )
        self._temperature_step_exception: float = self._exceptions.get(
            "temperature_step", 0
        )
        self._used_subprotocol: bool = self._model_capabilities.uses_bb_protocol
        self._bb_sn8_flag: bool = False
        self._bb_timer: bool = False
        # per-mode setpoint limits from the B5 capability, keyed by mode value
        self._temperature_limits: dict[int, tuple[float, float]] | None = None
        # decoded B5 capability flags (accumulated across B5 frames)
        self._capabilities: dict[str, bool] = {}
        self._attributes[DeviceAttributes.min_temperature] = self._exceptions.get(
            "min_temperature",
        )
        self._attributes[DeviceAttributes.max_temperature] = self._exceptions.get(
            "max_temperature",
        )
        self._power_analysis_method: int = self._exceptions.get(
            "power_analysis_method", 1
        )
        if self._exceptions.get("energy_counters_unsupported", False):
            for attr in ENERGY_COUNTER_ATTRIBUTES:
                self._attributes.pop(attr, None)
        if self._exceptions.get("realtime_power_unsupported", False):
            self._attributes.pop(DeviceAttributes.realtime_power, None)
        # 0x7e temperature decoding is restricted to verified models.
        self._uses_new_protocol_temperature = (
            str(self.model) in NEW_PROTOCOL_TEMPERATURE_MODELS
        )
        # Once 0x7e-derived temperatures are seen, ignore stale C0 temperature
        # fields to avoid brief UI flicker caused by query ordering.
        self._prefer_new_protocol_temperature: bool = False
        # iECO units (B5 capability 0x00e3) report ECO only in the B5 0x7e
        # notification; their C0 ECO bit stays clear and must not override it.
        self._ieco_reported: bool = False
        # Latest 0x7e iECO switch seen, kept in case it precedes the capability.
        self._ieco_switch: bool | None = None
        # An ECO preset command sent but not yet confirmed by a 0x7e reading.
        self._ieco_eco_pending: bool = False
        # Last classic C0 ECO bit, still sent in commands on iECO units.
        self._c0_eco_mode: bool = False
        self._settable_attributes.extend(
            [
                DeviceAttributes.prompt_tone,
                DeviceAttributes.power,
                DeviceAttributes.mode,
                DeviceAttributes.target_temperature,
                DeviceAttributes.fan_speed,
                DeviceAttributes.swing_vertical,
                DeviceAttributes.swing_horizontal,
                DeviceAttributes.smart_eye,
                DeviceAttributes.dry,
                DeviceAttributes.aux_heating,
                DeviceAttributes.boost_mode,
                DeviceAttributes.follow_me,
                DeviceAttributes.follow_me_temperature,
                DeviceAttributes.power_saving,
                DeviceAttributes.sleep_mode,
                DeviceAttributes.frost_protect,
                DeviceAttributes.comfort_mode,
                DeviceAttributes.eco_mode,
                DeviceAttributes.natural_wind,
                DeviceAttributes.temp_fahrenheit,
                DeviceAttributes.screen_display,
                DeviceAttributes.screen_display_alternate,
                DeviceAttributes.indirect_wind,
                DeviceAttributes.breezeless,
                DeviceAttributes.total_operating_consumption,
                DeviceAttributes.electrify_time,
                DeviceAttributes.total_operating_time,
                DeviceAttributes.current_operating_time,
                DeviceAttributes.fresh_air_power,
                DeviceAttributes.fresh_air_fan_speed,
                DeviceAttributes.fresh_air_mode,
                DeviceAttributes.fresh_air_1,
                DeviceAttributes.fresh_air_2,
                DeviceAttributes.wind_lr_angle,
                DeviceAttributes.wind_ud_angle,
                DeviceAttributes.rate_select,
                DeviceAttributes.out_silent,
                DeviceAttributes.anion,
                DeviceAttributes.sound,
                DeviceAttributes.self_clean,
                DeviceAttributes.pmv,
                DeviceAttributes.error_code,
            ]
        )
        if self.is_toshiba:
            self._init_toshiba()

    def _init_toshiba(self) -> None:
        """Narrow the device to what a Toshiba IoLife unit supports."""
        # The Toshiba firmware never answers MessageQueryAppliance, so skip it
        # rather than spending a failed query on every connect (close_socket
        # keeps it off across reconnects).
        self._appliance_query = False
        self._is_filter_reset_supported = False
        self._attributes = {
            DeviceAttributes.prompt_tone: True,
            DeviceAttributes.power: False,
            DeviceAttributes.mode: 0,
            DeviceAttributes.target_temperature: 24.0,
            DeviceAttributes.min_temperature: self._exceptions.get(
                "min_temperature",
                TOSHIBA_MIN_TARGET_TEMPERATURE,
            ),
            DeviceAttributes.max_temperature: self._exceptions.get(
                "max_temperature",
                TOSHIBA_MAX_TARGET_TEMPERATURE,
            ),
            DeviceAttributes.fan_speed: 102,
            DeviceAttributes.swing_vertical: False,
            DeviceAttributes.swing_horizontal: False,
            DeviceAttributes.wind_ud_angle: None,
            DeviceAttributes.wind_lr_angle: None,
            DeviceAttributes.indoor_temperature: None,
            DeviceAttributes.outdoor_temperature: None,
            DeviceAttributes.indoor_humidity: None,
            DeviceAttributes.eco_mode: False,
            DeviceAttributes.anion: False,
            DeviceAttributes.dry: False,
            DeviceAttributes.screen_display: False,
            DeviceAttributes.breezeless: False,
            DeviceAttributes.breezeless_direction: None,
            DeviceAttributes.self_clean: False,
            DeviceAttributes.clean_manual: False,
            DeviceAttributes.cleaning: False,
            DeviceAttributes.dehumidify: None,
            DeviceAttributes.full_dust: False,
            DeviceAttributes.error_code: 0,
        }
        # Written values show at once. The mode, setpoint, deflector angles and
        # screen_display are left out: a write shows them as a status reports
        # them (a mode number, the setpoint in steps, a position name, an
        # on/off) instead of as the value written.
        self._settable_attributes = [
            DeviceAttributes.prompt_tone,
            DeviceAttributes.power,
            DeviceAttributes.fan_speed,
            DeviceAttributes.swing_vertical,
            DeviceAttributes.swing_horizontal,
            DeviceAttributes.eco_mode,
            DeviceAttributes.anion,
            DeviceAttributes.dry,
            DeviceAttributes.breezeless,
            DeviceAttributes.breezeless_direction,
            DeviceAttributes.self_clean,
            DeviceAttributes.clean_manual,
            DeviceAttributes.dehumidify,
        ]
        # The protocol has no capability query, so report what every IoLife unit
        # has; MideaACDevice.attributes hides capability-gated attributes not
        # listed here.
        self._capabilities = {
            "anion": True,
            "display_control": True,
            "half_degree_steps": True,
            "humidity": True,
            "swing_horizontal_angle": True,
            "swing_vertical_angle": True,
        }
        # Raw deflector angles as last reported or written. The attributes hold
        # names, which cannot represent auto (0xF0) or an angle between steps.
        self._toshiba_wind_angles: dict[DeviceAttributes, int] = {}

    @override
    async def close_socket(self) -> None:
        """Close socket, keeping the appliance query off for Toshiba IoLife units."""
        await super().close_socket()
        if self.is_toshiba:
            self._appliance_query = False

    @property
    @override
    def _preset_attributes(self) -> Mapping[MideaPreset, str]:
        """Presets supported by this unit.

        BB (sub-protocol) devices drop comfort/away: MessageSubProtocolSet
        doesn't serialize comfort_mode/frost_protect, so those commands
        would have no effect.
        """
        if self.is_toshiba:
            return MideaACDevice._toshiba_preset_attributes
        if self._used_subprotocol:
            return {
                preset: attr
                for preset, attr in MideaACDevice._all_preset_attributes.items()
                if preset not in MideaACDevice._bb_unsupported_presets
            }
        return MideaACDevice._all_preset_attributes

    @property
    @override
    def hvac_modes(self) -> set[MideaHVACMode]:
        """Midea AC device HVAC modes, filtered by the device's B5 capabilities.

        "off"/"fan_only" have no matching capability key (the B5 response
        never reports one named "off_mode"/"fan_only_mode"), so they fall
        through to the default and are always kept.
        """
        modes: set[MideaHVACMode] = set()
        for mode in MideaACDevice._all_hvac_modes:
            if self._capabilities.get(f"{mode.name.lower()}_mode", True):
                modes.add(mode)
        return modes

    @override
    def reset_filter(self) -> None:
        """Reset filter timer."""
        if self.is_toshiba:
            return
        messages: list[
            MessageGeneralSet | MessageSubProtocolResetFilter | MessageNewProtocolSet
        ] = []
        if self._used_subprotocol:
            messages.append(
                MessageSubProtocolResetFilter(self._message_protocol_version),
            )
        else:
            message: MessageGeneralSet | MessageNewProtocolSet = self.make_message_set()
            message.reset_filter = True
            messages.append(message)
            message = MessageNewProtocolSet(self._message_protocol_version)
            message.reset_filter = True
            messages.append(message)

        for m in messages:
            self.build_send(m)

    @override
    def hvac_mode(self, zone: int | None = None) -> MideaHVACMode | None:
        """Midea AC device HVAC mode."""
        power = self._attributes[DeviceAttributes.power]
        if not isinstance(power, bool):
            return None
        if not power:
            return DeviceHVACMode.OFF
        mode = self._attributes[DeviceAttributes.mode]
        try:
            return (
                DeviceHVACMode(mode)
                if DeviceHVACMode(mode) != DeviceHVACMode.OFF
                else None
            )
        except ValueError:
            return None

    @override
    def hvac_action(self, zone: int | None = None) -> MideaHVACAction | None:
        """Midea AC device HVAC action, from the compressor frequency.

        None when the power state or mode is unknown, when the device doesn't
        report the compressor frequency, and in auto mode while the compressor
        runs.
        """
        hvac_mode = self.hvac_mode(zone=zone)
        if hvac_mode is None:
            return None
        if hvac_mode == DeviceHVACMode.OFF:
            return MideaHVACAction.OFF
        if hvac_mode == DeviceHVACMode.FAN_ONLY:
            return MideaHVACAction.FAN
        # Toshiba IoLife units do not report the compressor frequency at all.
        frequency = self._attributes.get(DeviceAttributes.compressor_frequency)
        if not isinstance(frequency, int):
            return None
        if frequency == 0:
            return MideaHVACAction.IDLE
        return MideaACDevice._running_hvac_actions.get(hvac_mode)

    @override
    def set_hvac_mode(
        self,
        hvac_mode: MideaHVACMode,
        zone: int | None = None,
    ) -> None:
        """Midea AC device set HVAC mode."""
        if hvac_mode == DeviceHVACMode.OFF:
            self.set_attribute(attr=DeviceAttributes.power, value=False)
            return
        if hvac_mode not in self.hvac_modes:
            msg = f"[ac] Unsupported hvac mode: {hvac_mode}"
            raise ValueError(msg)
        self.set_attribute(
            attr=DeviceAttributes.mode,
            value=hvac_mode,
        )

    @property
    @override
    def fan_modes(self) -> list[MideaFanMode]:
        """Midea AC device fan modes."""
        return [*ACFanSpeed]

    @property
    @override
    def fan_mode(self) -> MideaFanMode | None:
        """Midea AC device fan mode."""
        fan_speed = self._attributes[DeviceAttributes.fan_speed]
        if not isinstance(fan_speed, int):
            return None
        for threshold, fan_mode in MideaACDevice._fan_speed_thresholds:
            if fan_speed > threshold:
                return fan_mode
        return ACFanSpeed.SILENT

    @override
    def set_fan_mode(self, fan_mode: MideaFanMode) -> None:
        """Midea AC device set fan mode."""
        try:
            value = ACFanSpeed[fan_mode.name.upper()]
        except KeyError as err:
            msg = f"[ac] Unsupported fan mode: {fan_mode}"
            raise ValueError(msg) from err
        self.set_attribute(attr=DeviceAttributes.fan_speed, value=int(value))

    @property
    @override
    def swing_modes(self) -> list[MideaSwingMode]:
        """Midea AC device swing modes.

        The BB subprotocol (MessageSubProtocolSet) has no swing fields at
        all, so swing is not advertised for devices using it.
        """
        if self._used_subprotocol:
            return []
        return list(MideaACDevice._swing_modes.keys())

    @property
    @override
    def swing_mode(self) -> MideaSwingMode | None:
        """Midea AC device swing mode."""
        if self._used_subprotocol:
            return None
        # bool() coercion guarantees a (bool, bool) pair, and _swing_modes
        # covers all four, so this always matches.
        vertical = bool(self._attributes[DeviceAttributes.swing_vertical])
        horizontal = bool(self._attributes[DeviceAttributes.swing_horizontal])
        return next(
            name
            for name, pair in MideaACDevice._swing_modes.items()
            if pair == (vertical, horizontal)
        )

    @override
    def set_swing_mode(self, swing_mode: MideaSwingMode) -> None:
        """Midea AC device set swing mode."""
        try:
            mode = ACSwingMode(swing_mode)
        except ValueError:
            mode = None
        if mode is None or self._used_subprotocol:
            msg = f"[ac] Unsupported swing mode: {swing_mode}"
            raise ValueError(msg)
        swing_vertical, swing_horizontal = MideaACDevice._swing_modes[mode]
        self._set_swing(
            swing_vertical=swing_vertical,
            swing_horizontal=swing_horizontal,
        )

    @property
    def temperature_step(self) -> float:
        """Midea AC device temperature step."""
        return self._temperature_step_exception or (
            TEMPERATURE_STEP_HALF
            if self._capabilities.get("half_degree_steps", False)
            else TEMPERATURE_STEP_WHOLE
        )

    @override
    def target_temperature(self, zone: int | None = None) -> float | None:
        """Midea AC device target temperature."""
        return cast(
            "float | None",
            self._attributes.get(DeviceAttributes.target_temperature, None),
        )

    @override
    def current_temperature(self) -> float | None:
        """Midea AC device current temperature."""
        return cast(
            "float | None",
            self._attributes.get(DeviceAttributes.indoor_temperature, None),
        )

    @override
    def current_humidity(self) -> float | None:
        """Midea AC device current humidity."""
        return cast(
            "float | None",
            self._attributes.get(DeviceAttributes.indoor_humidity, None),
        )

    @override
    def turn_on(self, zone: int | None = None) -> None:
        """Midea AC device turn on."""
        self.set_attribute(attr=DeviceAttributes.power, value=True)

    @override
    def turn_off(self, zone: int | None = None) -> None:
        """Midea AC device turn off."""
        self.set_attribute(attr=DeviceAttributes.power, value=False)

    @override
    def min_temperature(self, zone: int | None = None) -> float:
        """Midea AC device minimum target temperature."""
        value = self._attributes[DeviceAttributes.min_temperature]
        if isinstance(value, (int, float)):
            return float(value)
        return DEFAULT_MIN_TARGET_TEMPERATURE

    @override
    def max_temperature(self, zone: int | None = None) -> float:
        """Midea AC device maximum target temperature."""
        value = self._attributes[DeviceAttributes.max_temperature]
        if isinstance(value, (int, float)):
            return float(value)
        return DEFAULT_MAX_TARGET_TEMPERATURE

    @property
    def fresh_air_fan_speeds(self) -> list[str]:
        """Midea AC device fresh air fan speeds."""
        if self._model_capabilities.has_bb_fresh_air:
            return list(MideaACDevice._bb_fresh_air_fan_speeds.values())
        return list(MideaACDevice._fresh_air_fan_speeds.values())

    @property
    def fresh_air_exhaust_fan_speeds(self) -> list[str]:
        """Midea AC device fresh-air exhaust fan speeds."""
        if self._model_capabilities.has_bb_fresh_air:
            return list(MideaACDevice._bb_fresh_air_exhaust_speeds.values())
        return []

    @property
    def wind_lr_angles(self) -> list[str]:
        """Midea AC device wind_lr_angle."""
        return list(MideaACDevice._wind_lr_angles.values())

    @property
    def wind_ud_angles(self) -> list[str]:
        """Midea AC device wind_ud_angle."""
        return list(MideaACDevice._wind_ud_angles.values())

    @property
    def breezeless_directions(self) -> list[str]:
        """Selectable breezeless directions (Toshiba IoLife units only)."""
        if not self.is_toshiba:
            return []
        return [direction.name for direction in ToshibaBreezelessDirection]

    @property
    def dehumidify_modes(self) -> list[str]:
        """Selectable dry-mode dehumidify modes (Toshiba IoLife units only)."""
        if not self.is_toshiba:
            return []
        return [mode.name for mode in ToshibaDehumidifyMode]

    def _active_rate_selects(self) -> dict[int, str]:
        """Midea AC device rate_select gear map for the reported gear count.

        The b5_electricity byte sets ``rate_select_2_level``/
        ``rate_select_5_level`` as independent bits; a device can advertise
        both. The 2-gear map only applies when 2-level is advertised and
        5-level is not -- any 5-level support means the device accepts the
        full gear table.
        """
        if self._capabilities.get(
            "rate_select_2_level",
        ) and not self._capabilities.get("rate_select_5_level"):
            return MideaACDevice._rate_selects_2_level
        return MideaACDevice._rate_selects

    @property
    def rate_selects(self) -> list[str]:
        """Midea AC device rate_select options."""
        return list(self._active_rate_selects().values())

    def _active_power_analysis_method(self) -> int:
        """Midea AC device C1 power/energy format.

        One model code can cover units with different formats, so when the
        unit reports energy statistics, its B5 ``energy_bcd`` flag wins over a
        model exception that reads the energy counters the other way. Without
        that flag, the model exception (or BCD) applies.
        """
        if not self._capabilities.get("energy_stats"):
            return self._power_analysis_method
        energy_bcd = self._capabilities.get("energy_bcd", False)
        if energy_bcd == (self._power_analysis_method in BCD_ENERGY_FORMATS):
            return self._power_analysis_method
        return PowerFormats.BCD if energy_bcd else PowerFormats.BINARY1

    def build_query(self) -> list[ACQuery]:
        """Midea AC device build query."""
        if self.is_toshiba:
            return [MessageQuery(TOSHIBA_PROTOCOL_VERSION, header_type=ListTypes.X55)]
        if self._used_subprotocol:
            # BB responses are independent status groups. Query each group with
            # its own identity so an unsupported response for one group does not
            # suppress later status groups.
            return [
                MessageSubProtocolQuery10(self._message_protocol_version),
                MessageSubProtocolQuery11(self._message_protocol_version),
                MessageSubProtocolQuery30(self._message_protocol_version),
            ]
        queries: list[ACQuery] = [
            MessageQuery(self._message_protocol_version),
            MessageNewProtocolQuery(
                self._message_protocol_version,
                supports_rate_select=self._capabilities.get("rate_select", False),
            ),
            # Queried on its own so an empty response for the combined
            # new-protocol query does not suppress the self-clean state.
            MessageNewProtocolSelfCleanQuery(self._message_protocol_version),
            # Before the power query: B5 energy_bcd picks the C1 format, so it
            # must be known before the first C1 reply is parsed.
            MessageCapabilitiesQuery(self._message_protocol_version),
            MessageCapabilitiesAdditionalQuery(self._message_protocol_version),
            MessagePowerQuery(self._message_protocol_version),
            MessageHumidityQuery(self._message_protocol_version),
            MessageGroupZeroQuery(self._message_protocol_version),
            # Devices that do not answer a group query are detected during the
            # initial protocol check and the query is skipped from then on.
            MessageGroupOneQuery(self._message_protocol_version),
            MessageGroupTwoQuery(self._message_protocol_version),
            MessageGroupThreeQuery(self._message_protocol_version),
            MessageGroupSevenQuery(self._message_protocol_version),
        ]
        return queries

    def process_message(self, msg: bytes) -> dict[str, Any]:
        """Midea AC device process message."""
        message = MessageACResponse(
            bytearray(msg),
            self._active_power_analysis_method(),
            self._uses_new_protocol_temperature,
        )
        _LOGGER.debug("[%s] Received: %s", self.device_id, message)
        if self.is_toshiba:
            return self._process_toshiba_message(message)
        new_status: dict[str, Any] = {}
        has_fresh_air = False
        body_type = getattr(message, "body_type", None)

        if getattr(message, "has_new_protocol_temperature", False):
            self._prefer_new_protocol_temperature = True

        is_stale_c0_temperature = (
            self._prefer_new_protocol_temperature and body_type == ListTypes.C0
        )

        if hasattr(message, "used_subprotocol"):
            self._used_subprotocol = True
            if hasattr(message, "sn8_flag"):
                self._bb_sn8_flag = message.sn8_flag
            if hasattr(message, "timer"):
                self._bb_timer = message.timer
        if self._model_capabilities.has_bb_fresh_air and hasattr(
            message,
            "bb_fresh_air_power",
        ):
            response_attributes = vars(message)
            fresh_air_power = cast("bool", response_attributes["bb_fresh_air_power"])
            fresh_air_speed = cast(
                "int",
                response_attributes["bb_fresh_air_fan_speed"],
            )
            exhaust_power = cast(
                "bool",
                response_attributes["bb_fresh_air_exhaust_power"],
            )
            exhaust_speed = cast(
                "int",
                response_attributes["bb_fresh_air_exhaust_speed"],
            )
            fresh_air_status: dict[str, AttrValue] = {
                DeviceAttributes.fresh_air_power: fresh_air_power,
                DeviceAttributes.fresh_air_fan_speed: fresh_air_speed,
                DeviceAttributes.fresh_air_mode: self._fresh_air_mode(
                    fresh_air_power,
                    fresh_air_speed,
                    MideaACDevice._bb_fresh_air_fan_speeds,
                ),
                DeviceAttributes.fresh_air_exhaust_power: exhaust_power,
                DeviceAttributes.fresh_air_exhaust_speed: exhaust_speed,
                DeviceAttributes.fresh_air_exhaust_mode: self._fresh_air_mode(
                    exhaust_power,
                    exhaust_speed,
                    MideaACDevice._bb_fresh_air_exhaust_speeds,
                ),
            }
            self._attributes.update(fresh_air_status)
            new_status.update(
                {str(key): value for key, value in fresh_air_status.items()},
            )

        def _translate_fresh_air_power(value: bool) -> bool:
            nonlocal has_fresh_air
            has_fresh_air = True
            return value

        def _skip_classic_eco_if_ieco(value: AttrValue) -> AttrValue | SkipAttribute:
            # Classic ECO bit carried by C0 and A0 (notify2) frames.
            self._c0_eco_mode = bool(value)
            return SKIP_ATTRIBUTE if self._ieco_reported else value

        def _skip_if_stale_temperature(value: AttrValue) -> AttrValue | SkipAttribute:
            return SKIP_ATTRIBUTE if is_stale_c0_temperature else value

        new_status.update(
            self.update_attributes_from_message(
                message,
                {
                    **dict.fromkeys(
                        STALE_C0_TEMPERATURE_ATTRIBUTES,
                        _skip_if_stale_temperature,
                    ),
                    DeviceAttributes.eco_mode: _skip_classic_eco_if_ieco,
                    DeviceAttributes.fresh_air_power: _translate_fresh_air_power,
                    DeviceAttributes.wind_lr_angle: MideaACDevice._wind_lr_angles.get,
                    DeviceAttributes.wind_ud_angle: MideaACDevice._wind_ud_angles.get,
                    DeviceAttributes.rate_select: self._active_rate_selects().get,
                },
            ),
        )
        if has_fresh_air:
            if self._attributes[DeviceAttributes.fresh_air_power]:
                for k, v in MideaACDevice._fresh_air_fan_speeds.items():
                    if self._attributes[DeviceAttributes.fresh_air_fan_speed] < k:
                        break
                    self._attributes[DeviceAttributes.fresh_air_mode] = v
            else:
                self._attributes[DeviceAttributes.fresh_air_mode] = "off"
            new_status[DeviceAttributes.fresh_air_mode.value] = self._attributes[
                DeviceAttributes.fresh_air_mode
            ]
        if not self._attributes[DeviceAttributes.power] or (
            DeviceAttributes.swing_vertical in new_status
            and self._attributes[DeviceAttributes.swing_vertical]
        ):
            self._attributes[DeviceAttributes.indirect_wind] = False
            new_status[DeviceAttributes.indirect_wind.value] = False
        if not self._attributes[DeviceAttributes.power]:
            self._attributes[DeviceAttributes.screen_display] = False
            new_status[DeviceAttributes.screen_display.value] = False
        if self._attributes[DeviceAttributes.fresh_air_1] is not None:
            self._fresh_air_version = DeviceAttributes.fresh_air_1
        elif self._attributes[DeviceAttributes.fresh_air_2] is not None:
            self._fresh_air_version = DeviceAttributes.fresh_air_2
        new_status.update(self._refresh_self_clean_status(message))
        new_status.update(self._refresh_temperature_limits(message))
        new_status.update(self._update_capabilities(message))
        new_status.update(self._refresh_ieco_status(message))
        return new_status

    def _refresh_ieco_status(self, message: MessageACResponse) -> dict[str, Any]:
        """Apply the ECO state of an iECO unit from its B5 0x7e notification.

        Only units whose B5 capabilities advertise iECO (tag 0x00e3) are
        affected; other devices keep the classic C0 ECO bit.
        """
        # B1 0x00E3 is not polled at startup (deferred to the write-path
        # follow-up), so eco_mode stays False until a 0x7e notification.
        reading = getattr(message, "ieco_switch", None)
        has_reading = reading is not None
        if has_reading:
            self._ieco_switch = reading
        if not self._capabilities.get("ieco") or self._ieco_switch is None:
            return {}
        if self._ieco_reported and not has_reading:
            return {}
        self._ieco_reported = True
        self._attributes[DeviceAttributes.eco_mode] = self._ieco_switch
        return {DeviceAttributes.eco_mode.value: self._ieco_switch}

    def _process_toshiba_message(self, message: MessageACResponse) -> dict[str, Any]:
        """Apply a Toshiba IoLife status frame."""
        for attr in (DeviceAttributes.wind_ud_angle, DeviceAttributes.wind_lr_angle):
            angle = getattr(message, attr.value, None)
            # 0xFF cannot be resent with the other axis, so it counts as unknown.
            if angle == TOSHIBA_WIND_ANGLE_UNCHANGED:
                self._toshiba_wind_angles.pop(attr, None)
            elif angle is not None:
                self._toshiba_wind_angles[attr] = angle
        return self.update_attributes_from_message(
            message,
            {
                # .get leaves an unlisted raw value as None -- notably the auto
                # position, which is deliberately not a selectable option.
                DeviceAttributes.wind_lr_angle: MideaACDevice._wind_lr_angles.get,
                DeviceAttributes.wind_ud_angle: MideaACDevice._wind_ud_angles.get,
            },
        )

    @staticmethod
    def _fresh_air_mode(
        power: bool,
        speed: int,
        presets: dict[int, str],
    ) -> str:
        """Return the fresh-air preset represented by a reported speed."""
        if not power:
            return "off"
        mode = "off"
        for threshold, name in presets.items():
            if speed < threshold:
                break
            mode = name
        return mode

    @property
    @override
    def attributes(self) -> dict[str, Any]:
        """Attributes."""
        ret = super().attributes
        for cap in MideaACDevice._capabilities_attr:
            if not self._capabilities.get(cap, False):
                ret.pop(MideaACDevice._capabilities_attr[cap], None)
        return ret

    @property
    def _self_clean_pending_timeout(self) -> int:
        """Return the stale-status window for a pending self-clean command."""
        return (
            self._refresh_interval
            if self._refresh_interval > 0
            else self._default_refresh_interval
        )

    def _update_capabilities(self, message: MessageACResponse) -> dict[str, Any]:
        """Accumulate decoded capability flags from B5 and B1 responses.

        Returns a status delta so a capability-only frame (no DeviceAttributes
        changed) still reaches update_all(); callers that derive state from
        `capabilities` would otherwise never be notified of the change.
        """
        new_capabilities = dict(getattr(message, "capabilities", {}))
        if (
            message.body_type == ListTypes.B1
            and getattr(message, "screen_display_new", False)
            and "display_control" not in self._capabilities
        ):
            # 00000Q11/Q16/Q18 (subtype 44204) omit b5_screen_display but report
            # screen_display in B1 and accept the 0x41 toggle. Explicit B5 wins.
            new_capabilities["display_control"] = True
        if all(
            self._capabilities.get(key) == value
            for key, value in new_capabilities.items()
        ):
            return {}
        self._capabilities.update(new_capabilities)

        return {"capabilities": dict(self._capabilities)}

    def _refresh_self_clean_status(self, message: MessageACResponse) -> dict[str, Any]:
        """Apply a reported self-clean status, ignoring stale readings.

        A command that sets self-clean can take a moment to take effect. While
        `_pending_self_clean` is set, a status that still contradicts the
        command is presumed stale (a report queued before the command was
        processed) and is ignored until either a matching status arrives or
        the pending window elapses.
        """
        if not hasattr(message, "self_clean_active"):
            return {}
        active = message.self_clean_active
        if self._pending_self_clean is not None:
            expected, set_at = self._pending_self_clean
            elapsed = time.monotonic() - set_at
            if active == expected or elapsed >= self._self_clean_pending_timeout:
                self._pending_self_clean = None
            else:
                _LOGGER.debug(
                    "[%s] Ignoring stale self-clean status %s while awaiting %s",
                    self.device_id,
                    active,
                    expected,
                )
                return {}
        self._attributes[DeviceAttributes.self_clean] = active
        return {DeviceAttributes.self_clean.value: active}

    def _b5_temperature_limits(self) -> tuple[float, float] | None:
        """Return the B5 setpoint limits for the current mode, if any.

        An unknown mode (e.g. 0 when off) falls back to the cool range.
        """
        if self._temperature_limits is None:
            return None
        mode = self._attributes[DeviceAttributes.mode]
        return self._temperature_limits.get(mode, self._temperature_limits[2])

    def _refresh_temperature_limits(
        self,
        message: MessageACResponse | None = None,
    ) -> dict[str, Any]:
        """Resolve min/max setpoint limits.

        Priority: model exception > B5 capability > None (the consumer then
        falls back to its own default range).
        """
        if message is not None and hasattr(message, "temperature_limits"):
            self._temperature_limits = message.temperature_limits
        b5 = self._b5_temperature_limits()
        minimum = self._exceptions.get("min_temperature", b5[0] if b5 else None)
        maximum = self._exceptions.get("max_temperature", b5[1] if b5 else None)
        self._attributes[DeviceAttributes.min_temperature] = minimum
        self._attributes[DeviceAttributes.max_temperature] = maximum
        return {
            DeviceAttributes.min_temperature.value: minimum,
            DeviceAttributes.max_temperature.value: maximum,
        }

    def _classic_eco_bit(self) -> bool:
        """Return the ECO bit to send in general commands.

        On iECO units eco_mode holds the 0x7e switch, not the C0 ECO bit, so
        unrelated commands keep the last C0 bit instead of the iECO state.
        """
        if self._ieco_reported:
            return self._c0_eco_mode
        return bool(self._attributes.get(DeviceAttributes.eco_mode, False))

    def make_message_set(self) -> MessageGeneralSet:
        """Midea AC device make message set."""
        message = MessageGeneralSet(self._message_protocol_version)
        message.power = self._attributes.get(DeviceAttributes.power, False)
        message.prompt_tone = self._attributes.get(DeviceAttributes.prompt_tone, True)
        message.mode = self._attributes.get(DeviceAttributes.mode, 0)
        message.target_temperature = self._attributes.get(
            DeviceAttributes.target_temperature,
            20.0,
        )
        message.fan_speed = self._attributes.get(DeviceAttributes.fan_speed, 102)
        message.swing_vertical = self._attributes.get(
            DeviceAttributes.swing_vertical,
            False,
        )
        message.swing_horizontal = self._attributes.get(
            DeviceAttributes.swing_horizontal,
            False,
        )
        message.boost_mode = self._attributes.get(DeviceAttributes.boost_mode, False)
        message.follow_me = self._attributes.get(DeviceAttributes.follow_me, False)
        message.power_saving = self._attributes.get(
            DeviceAttributes.power_saving,
            False,
        )
        message.smart_eye = self._attributes.get(DeviceAttributes.smart_eye, False)
        message.dry = self._attributes.get(DeviceAttributes.dry, False)
        message.aux_heating = self._attributes.get(DeviceAttributes.aux_heating, False)
        message.eco_mode = self._classic_eco_bit()
        message.temp_fahrenheit = self._attributes.get(
            DeviceAttributes.temp_fahrenheit,
            False,
        )
        message.sleep_mode = self._attributes.get(DeviceAttributes.sleep_mode, False)
        message.natural_wind = self._attributes.get(
            DeviceAttributes.natural_wind,
            False,
        )
        message.frost_protect = self._attributes.get(
            DeviceAttributes.frost_protect,
            False,
        )
        message.comfort_mode = self._attributes.get(
            DeviceAttributes.comfort_mode,
            False,
        )
        message.anion = self._attributes.get(DeviceAttributes.anion, False)
        return message

    def _make_newprotocol_message_set(
        self,
        attr: str,
        value: bool | float | str,
    ) -> MessageNewProtocolSet:
        """Midea AC device make newprotocol message set."""
        message = MessageNewProtocolSet(self._message_protocol_version)

        # wind_lr_angle
        if attr == DeviceAttributes.wind_lr_angle:
            message.wind_lr_angle = MideaACDevice.get_dict_key_by_value(
                "_wind_lr_angles",
                str(value),
            )
        # wind_ud_angle
        elif attr == DeviceAttributes.wind_ud_angle:
            message.wind_ud_angle = MideaACDevice.get_dict_key_by_value(
                "_wind_ud_angles",
                str(value),
            )
        # fresh_air_power
        elif attr == DeviceAttributes.fresh_air_power:
            if self._fresh_air_version is not None:
                setattr(
                    message,
                    str(self._fresh_air_version),
                    [value, self._attributes[DeviceAttributes.fresh_air_fan_speed]],
                )
        # fresh_air_mode
        elif attr == DeviceAttributes.fresh_air_mode:
            if value in MideaACDevice._fresh_air_fan_speeds.values():
                speed = list(MideaACDevice._fresh_air_fan_speeds.keys())[
                    list(MideaACDevice._fresh_air_fan_speeds.values()).index(
                        str(value),
                    )
                ]
                fresh_air = (
                    [True, speed]
                    if speed > 0
                    else [
                        False,
                        self._attributes[DeviceAttributes.fresh_air_fan_speed],
                    ]
                )
                setattr(message, str(self._fresh_air_version), fresh_air)
            elif not value:
                setattr(
                    message,
                    str(self._fresh_air_version),
                    [False, self._attributes[DeviceAttributes.fresh_air_fan_speed]],
                )
        # fresh_air_fan_speed
        elif attr == DeviceAttributes.fresh_air_fan_speed:
            if self._fresh_air_version is not None:
                fresh_air = (
                    [True, int(value)]
                    if int(value) > 0
                    else [
                        False,
                        self._attributes[DeviceAttributes.fresh_air_fan_speed],
                    ]
                )
                setattr(message, str(self._fresh_air_version), fresh_air)
        # rate_select
        elif attr == DeviceAttributes.rate_select:
            message.rate_select = next(
                (
                    gear
                    for gear, name in self._active_rate_selects().items()
                    if name == str(value)
                ),
                None,
            )
        # indirect_wind, screen_display_alternate, breezeless
        else:
            setattr(message, str(attr), value)
        # read current prompt_tone for current set action
        message.prompt_tone = self._attributes[DeviceAttributes.prompt_tone]

        return message

    def _make_subprotocol_message_set(self) -> MessageSubProtocolSet:
        """Midea AC device make subprotocol message set."""
        message = MessageSubProtocolSet(self._message_protocol_version)
        message.power = self._attributes[DeviceAttributes.power]
        message.prompt_tone = self._attributes[DeviceAttributes.prompt_tone]
        message.aux_heating = self._attributes[DeviceAttributes.aux_heating]
        message.follow_me = self._attributes[DeviceAttributes.follow_me]
        message.mode = self._attributes[DeviceAttributes.mode]
        message.target_temperature = self._attributes[
            DeviceAttributes.target_temperature
        ]
        message.fan_speed = self._attributes[DeviceAttributes.fan_speed]
        message.boost_mode = self._attributes[DeviceAttributes.boost_mode]
        message.dry = self._attributes[DeviceAttributes.dry]
        message.eco_mode = self._classic_eco_bit()
        message.sleep_mode = self._attributes[DeviceAttributes.sleep_mode]
        message.sn8_flag = self._bb_sn8_flag
        message.timer = self._bb_timer
        return message

    def _make_subprotocol_fresh_air_set(
        self,
        attr: str,
        value: bool | float | str,
    ) -> MessageSubProtocolFreshAirSet:
        """Build a BB fresh-air intake or exhaust single-control command."""
        exhaust = attr in {
            DeviceAttributes.fresh_air_exhaust_power,
            DeviceAttributes.fresh_air_exhaust_speed,
            DeviceAttributes.fresh_air_exhaust_mode,
        }
        power_attribute = (
            DeviceAttributes.fresh_air_exhaust_power
            if exhaust
            else DeviceAttributes.fresh_air_power
        )
        speed_attribute = (
            DeviceAttributes.fresh_air_exhaust_speed
            if exhaust
            else DeviceAttributes.fresh_air_fan_speed
        )
        current_speed = int(
            self._attributes[speed_attribute]
            or (
                # Intake can safely fall back to "medium"; exhaust must use a
                # speed present in _bb_fresh_air_exhaust_speeds.
                BB_FRESH_AIR_EXHAUST_DEFAULT_SPEED
                if exhaust
                else BB_FRESH_AIR_DEFAULT_SPEED
            ),
        )
        power = bool(self._attributes[power_attribute])
        speed = current_speed
        if attr == power_attribute:
            power = bool(value)
        elif attr == speed_attribute:
            requested_speed = max(0, min(int(value), 100))
            power = requested_speed > 0
            speed = requested_speed or current_speed
        else:
            mode_speed = self.get_dict_key_by_value(
                "_bb_fresh_air_exhaust_speeds"
                if exhaust
                else "_bb_fresh_air_fan_speeds",
                str(value),
            )
            if mode_speed is not None:
                power = mode_speed > 0
                speed = mode_speed or current_speed
        return MessageSubProtocolFreshAirSet(
            self._message_protocol_version,
            power,
            speed,
            exhaust=exhaust,
        )

    def _make_message_uniq_set(self) -> MessageSubProtocolSet | MessageGeneralSet:
        """Midea AC device make message unique set."""
        message: MessageSubProtocolSet | MessageGeneralSet
        if self._used_subprotocol:
            message = self._make_subprotocol_message_set()
        else:
            message = self.make_message_set()
        return message

    def _make_follow_me_temperature_message(
        self,
        value: bool | float | str,
    ) -> MessageFollowMeTemperature:
        """Midea AC device make follow me temperature message."""
        temperature = float(value)
        if not (
            math.isfinite(temperature)
            and FOLLOW_ME_MIN_TEMPERATURE <= temperature <= FOLLOW_ME_MAX_TEMPERATURE
        ):
            msg = f"[ac] Unsupported follow me temperature: {value}"
            raise ValueError(msg)
        message = MessageFollowMeTemperature(
            self._message_protocol_version,
            temperature,
        )
        message.prompt_tone = self._attributes[DeviceAttributes.prompt_tone]
        # A running unit turns follow me on with the report; cache it so an
        # immediate follow-up write doesn't send follow_me=False and turn it off.
        if self._attributes[DeviceAttributes.power]:
            self._attributes[DeviceAttributes.follow_me] = True
        return message

    @override
    def _set_attribute(self, attr: str, value: bool | float | str) -> bool:  # noqa: C901
        """Midea AC device set attribute."""
        if self.is_toshiba:
            return self._set_toshiba_attribute(attr, value)
        # if nat a sensor
        message: (
            MessageToggleDisplay
            | MessageFollowMeTemperature
            | MessageNewProtocolSet
            | MessageSubProtocolFreshAirSet
            | MessageSubProtocolSet
            | MessageGeneralSet
            | None
        ) = None
        optimistic_self_clean: bool | None = None
        if attr not in [
            DeviceAttributes.indoor_temperature,
            DeviceAttributes.outdoor_temperature,
            DeviceAttributes.indoor_humidity,
            DeviceAttributes.full_dust,
            DeviceAttributes.total_energy_consumption,
            DeviceAttributes.current_energy_consumption,
            DeviceAttributes.realtime_power,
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
            if attr == DeviceAttributes.prompt_tone:
                self._attributes[DeviceAttributes.prompt_tone] = value
                self.update_all({DeviceAttributes.prompt_tone.value: value})
            elif attr == DeviceAttributes.screen_display:
                # The AC firmware only exposes a toggle command for the
                # display, so make the switch idempotent: toggle only when the
                # requested state differs from the last reported state.
                # Otherwise repeated turn_on/turn_off service calls alternate
                # the physical display instead of setting an absolute state.
                # https://github.com/wuwentao/midea_ac_lan/issues/623
                if bool(value) != bool(
                    self._attributes[DeviceAttributes.screen_display],
                ):
                    message = MessageToggleDisplay(self._message_protocol_version)
                    message.prompt_tone = self._attributes[DeviceAttributes.prompt_tone]
            elif attr == DeviceAttributes.follow_me_temperature:
                message = self._make_follow_me_temperature_message(value)
            elif self._model_capabilities.has_bb_fresh_air and attr in {
                DeviceAttributes.fresh_air_power,
                DeviceAttributes.fresh_air_fan_speed,
                DeviceAttributes.fresh_air_mode,
                DeviceAttributes.fresh_air_exhaust_power,
                DeviceAttributes.fresh_air_exhaust_speed,
                DeviceAttributes.fresh_air_exhaust_mode,
            }:
                message = self._make_subprotocol_fresh_air_set(attr, value)
            elif attr in [
                DeviceAttributes.indirect_wind,
                DeviceAttributes.breezeless,
                DeviceAttributes.screen_display_alternate,
                DeviceAttributes.fresh_air_power,
                DeviceAttributes.fresh_air_fan_speed,
                DeviceAttributes.fresh_air_mode,
                DeviceAttributes.wind_lr_angle,
                DeviceAttributes.wind_ud_angle,
                DeviceAttributes.rate_select,
                DeviceAttributes.out_silent,
                DeviceAttributes.sound,
                DeviceAttributes.self_clean,
            ]:
                message = self._make_newprotocol_message_set(attr=attr, value=value)
                if attr == DeviceAttributes.self_clean:
                    optimistic_self_clean = bool(value)
            elif attr == DeviceAttributes.power_saving and self._used_subprotocol:
                _LOGGER.debug(
                    "[%s] Power saving is unsupported by the AC subprotocol",
                    self.device_id,
                )
            elif attr in self._attributes:
                message = self._make_message_uniq_set()
                if attr in [
                    DeviceAttributes.boost_mode,
                    DeviceAttributes.power_saving,
                    DeviceAttributes.sleep_mode,
                    DeviceAttributes.frost_protect,
                    DeviceAttributes.comfort_mode,
                    DeviceAttributes.eco_mode,
                ]:
                    message.boost_mode = False
                    if isinstance(message, MessageGeneralSet):
                        message.power_saving = False
                    message.sleep_mode = False
                    message.eco_mode = False
                    if not isinstance(message, MessageSubProtocolSet):
                        message.comfort_mode = False
                        message.frost_protect = False
                setattr(message, str(attr), value)
                if attr == DeviceAttributes.mode:
                    setattr(message, str(DeviceAttributes.power.value), True)
                    # Reset dry flag when changing mode to avoid conflicts
                    # The dry flag (byte 9, bit 0x04) can block mode changes
                    # when transitioning from DRY mode to other modes
                    message.dry = False
                    # Force fan_speed to AUTO when leaving DRY mode
                    if self._attributes[DeviceAttributes.mode] == DRY_MODE:
                        message.fan_speed = 102
                    # Optimistically reflect the commanded state in the cache so
                    # an immediate follow-up write (e.g. set_target_temperature,
                    # which serializes a full packet from make_message_uniq_set)
                    # is built from power=True and the new mode. Without this the
                    # follow-up reuses the stale last-confirmed power=False and
                    # turns the unit back off before the mode response arrives.
                    # https://github.com/midea-lan/midea-local/issues/495
                    self._attributes[DeviceAttributes.power] = True
                    self._attributes[DeviceAttributes.mode] = value
        if message is not None:
            self.build_send(message)
            if optimistic_self_clean is not None:
                self._pending_self_clean = (optimistic_self_clean, time.monotonic())
                self._attributes[DeviceAttributes.self_clean] = optimistic_self_clean
                self.update_all(
                    {DeviceAttributes.self_clean.value: optimistic_self_clean},
                )
            # An iECO unit reports ECO only through its 0x7e notification, so
            # the requested value is not cached.
            return not (attr == DeviceAttributes.eco_mode and self._ieco_reported)
        return False

    @override
    def set_preset_mode(self, preset_mode: str) -> None:
        """Set a preset, keeping the 0x7e-confirmed ECO state on iECO units."""
        if not self._ieco_reported:
            super().set_preset_mode(preset_mode)
            # The first 0x7e reading may arrive before "none" cancels ECO.
            self._ieco_eco_pending = preset_mode == MideaPreset.ECO
            return
        # The base class caches the preset flags optimistically, but an iECO
        # unit only confirms ECO through its 0x7e notification.
        confirmed = self._attributes[DeviceAttributes.eco_mode]
        if preset_mode == MideaPreset.NONE and self._ieco_eco_pending:
            # Let "none" cancel the ECO command that was just sent.
            self._attributes[DeviceAttributes.eco_mode] = True
        try:
            super().set_preset_mode(preset_mode)
        finally:
            self._attributes[DeviceAttributes.eco_mode] = confirmed
        self._ieco_eco_pending = preset_mode == MideaPreset.ECO

    @override
    def set_target_temperature(
        self,
        target_temperature: float,
        hvac_mode: MideaHVACMode | None,
        zone: int | None = None,
    ) -> None:
        """Midea AC device set target temperature."""
        if self.is_toshiba:
            toshiba_message = self._make_toshiba_mode_set(hvac_mode)
            toshiba_message.target_temperature = self._toshiba_setpoint(
                target_temperature,
            )
            self.build_send(toshiba_message)
            self._apply_toshiba_mode_set(toshiba_message)
            return
        message: MessageSubProtocolSet | MessageGeneralSet = (
            self._make_message_uniq_set()
        )
        # Fahrenheit targets map to 0.5 °C steps regardless of half_degree_steps
        step = (
            TEMPERATURE_STEP_HALF
            if self._attributes[DeviceAttributes.temp_fahrenheit]
            else self.temperature_step
        )
        message.target_temperature = round(target_temperature / step) * step
        if hvac_mode is not None:
            message.power = hvac_mode != DeviceHVACMode.OFF
            message.mode = hvac_mode
        self.build_send(message)
        if hvac_mode is not None:
            # Cache the power state like a mode change does (#495), so an
            # immediate follow-up write doesn't send the stale one.
            self._attributes[DeviceAttributes.power] = message.power
            if message.power:
                self._attributes[DeviceAttributes.mode] = hvac_mode

    def _set_swing(self, swing_vertical: bool, swing_horizontal: bool) -> None:
        """Midea AC device set swing."""
        if self.is_toshiba:
            toshiba_message = self._make_toshiba_message_set()
            toshiba_message.swing_vertical = swing_vertical
            toshiba_message.swing_horizontal = swing_horizontal
            self.build_send(toshiba_message)
            return
        message = self.make_message_set()
        message.swing_vertical = swing_vertical
        message.swing_horizontal = swing_horizontal
        self.build_send(message)

    def _make_toshiba_message_set(self) -> MessageToshibaSet:
        """Return a Toshiba IoLife property set, muted unless prompt_tone is on."""
        message = MessageToshibaSet(TOSHIBA_PROTOCOL_VERSION)
        message.prompt_tone = bool(self._attributes[DeviceAttributes.prompt_tone])
        return message

    def _toshiba_setpoint(self, value: bool | float | str) -> float:
        """Round a Toshiba IoLife setpoint to the advertised temperature step."""
        return round(float(value) / self.temperature_step) * self.temperature_step

    def _make_toshiba_mode_set(
        self,
        hvac_mode: MideaHVACMode | int | None,
    ) -> MessageToshibaSet:
        """Return a Toshiba IoLife set for an HVAC mode, None for no mode change.

        Writing the mode on its own leaves a powered-off unit off, so selecting
        an HVAC mode would appear to do nothing; send the power flag with it.
        """
        message = self._make_toshiba_message_set()
        if hvac_mode == DeviceHVACMode.OFF:
            message.power = False
        elif hvac_mode is not None:
            message.power = True
            message.mode = int(hvac_mode)
            if (
                hvac_mode == DRY_MODE
                and self._attributes[DeviceAttributes.mode] != DRY_MODE
            ):
                # Entering dry resumes whichever sub-mode was last used, so
                # start from the recommended one rather than, say, clothes
                # drying. Only on the way in, so a sub-mode chosen while in dry
                # is left alone.
                message.dehumidify = ToshibaDehumidifyMode.recommended
        return message

    def _apply_toshiba_mode_set(self, message: MessageToshibaSet) -> None:
        """Reflect a sent mode change before the unit's next status confirms it.

        A follow-up write, such as a fan speed refused in dry mode, then sees
        the commanded mode rather than the last reported one.
        """
        if message.power is not None:
            self._attributes[DeviceAttributes.power] = message.power
        if message.mode is not None:
            self._attributes[DeviceAttributes.mode] = message.mode
        if message.dehumidify is not None:
            self._attributes[DeviceAttributes.dehumidify] = message.dehumidify.name

    def _set_toshiba_attribute(self, attr: str, value: bool | float | str) -> bool:
        """Toshiba IoLife set attribute, returning whether it was applied."""
        if attr in [DeviceAttributes.wind_ud_angle, DeviceAttributes.wind_lr_angle]:
            return self._set_toshiba_wind_angle(attr, value)
        if attr == DeviceAttributes.prompt_tone:
            # Local-only flag: the protocol has no prompt-tone state to read
            # back, so mirror it to consumers immediately.
            self._attributes[DeviceAttributes.prompt_tone] = bool(value)
            self.update_all({DeviceAttributes.prompt_tone.value: bool(value)})
        elif attr == DeviceAttributes.mode:
            message = self._make_toshiba_mode_set(int(value))
            self.build_send(message)
            self._apply_toshiba_mode_set(message)
        elif (
            attr == DeviceAttributes.fan_speed
            and self._attributes[DeviceAttributes.mode] == DRY_MODE
        ):
            # The unit drives the fan itself in dry mode and does not take a fan
            # speed there; the dehumidify mode is the setting to change instead.
            _LOGGER.warning(
                "[%s] set_attribute: fan speed cannot be set in dry mode",
                self.device_id,
            )
            return False
        elif (
            attr == DeviceAttributes.dehumidify
            and self._attributes[DeviceAttributes.mode] != DRY_MODE
        ):
            # The sub-mode belongs to dry mode, and what the unit does with one
            # written in another mode is untested, so only accept it in dry.
            _LOGGER.warning(
                "[%s] set_attribute: dehumidify can only be set in dry mode",
                self.device_id,
            )
            return False
        elif attr in [DeviceAttributes.self_clean, DeviceAttributes.clean_manual]:
            self._set_toshiba_clean(attr, bool(value))
        elif attr == DeviceAttributes.target_temperature:
            message = self._make_toshiba_message_set()
            message.target_temperature = self._toshiba_setpoint(value)
            self.build_send(message)
            self._attributes[DeviceAttributes.target_temperature] = (
                message.target_temperature
            )
        elif attr == DeviceAttributes.screen_display:
            # A brightness is written as is, but the status only reports on/off.
            message = self._make_toshiba_message_set()
            message.screen_display = (
                value if isinstance(value, bool) else int(float(value))
            )
            self.build_send(message)
            self._attributes[DeviceAttributes.screen_display] = bool(
                message.screen_display,
            )
        elif (
            attribute_set := self._make_toshiba_attribute_set(attr, value)
        ) is not None:
            self.build_send(attribute_set)
        else:
            return False
        return True

    def _make_toshiba_attribute_set(
        self,
        attr: str,
        value: bool | float | str,
    ) -> MessageToshibaSet | None:
        """Return the Toshiba IoLife set writing one attribute, None if none can."""
        message: MessageToshibaSet | None = self._make_toshiba_message_set()
        if attr in [
            DeviceAttributes.power,
            DeviceAttributes.fan_speed,
            DeviceAttributes.swing_vertical,
            DeviceAttributes.swing_horizontal,
            DeviceAttributes.eco_mode,
            DeviceAttributes.anion,
            DeviceAttributes.dry,
            DeviceAttributes.breezeless,
        ]:
            setattr(message, str(attr), value)
        elif (
            attr == DeviceAttributes.dehumidify
            and value in ToshibaDehumidifyMode.__members__
        ):
            setattr(message, str(attr), ToshibaDehumidifyMode[str(value)])
        elif (
            attr == DeviceAttributes.breezeless_direction
            and value in ToshibaBreezelessDirection.__members__
        ):
            setattr(message, str(attr), ToshibaBreezelessDirection[str(value)])
        else:
            # Read-only attributes are ignored rather than warned about, so a
            # consumer that writes every attribute back does not spam the log.
            if attr in self._settable_attributes or attr not in self._attributes:
                _LOGGER.warning(
                    "[%s] set_attribute: cannot set %s to %s",
                    self.device_id,
                    attr,
                    value,
                )
            message = None
        return message

    def _set_toshiba_wind_angle(self, attr: str, value: bool | float | str) -> bool:
        """Write the deflector property, which carries both axes at once."""
        vertical = attr == DeviceAttributes.wind_ud_angle
        angles = (
            MideaACDevice._wind_ud_angles if vertical else MideaACDevice._wind_lr_angles
        )
        angle = _toshiba_wind_angle(angles, value)
        other_attr = (
            DeviceAttributes.wind_lr_angle
            if vertical
            else DeviceAttributes.wind_ud_angle
        )
        # The app's script marks a kept axis with 0xFF, but the firmware ignores
        # the whole property when either axis is 0xFF (device-tested), so resend
        # the other axis at its last reported position instead.
        other = self._toshiba_wind_angles.get(other_attr)
        if angle is None or other is None:
            _LOGGER.warning(
                "[%s] set_attribute: cannot set %s to %s (other axis unknown: %s)",
                self.device_id,
                attr,
                value,
                other is None,
            )
            return False
        message = self._make_toshiba_message_set()
        message.wind_ud_angle = angle if vertical else other
        message.wind_lr_angle = other if vertical else angle
        self.build_send(message)
        # Remember the write so a second write before the next status resends
        # this axis at its new position rather than its old one, and show the
        # position by name, as a status would report it.
        self._toshiba_wind_angles[DeviceAttributes(attr)] = angle
        self._attributes[attr] = angles.get(angle)
        return True

    def _set_toshiba_clean(self, attr: str, value: bool) -> None:
        """Write the clean property, which carries both clean flags at once."""
        message = self._make_toshiba_message_set()
        message.clean_manual = bool(self._attributes[DeviceAttributes.clean_manual])
        message.self_clean = bool(self._attributes[DeviceAttributes.self_clean])
        setattr(message, attr, value)
        self.build_send(message)
        # The unit has no readback for this property, and the status bit only
        # reports a cycle in progress (cleaning). Mirror the write so the switch
        # does not spring back to off.
        self._attributes[attr] = value
        self.update_all({str(attr): value})


class MideaAppliance(MideaACDevice):
    """Midea AC appliance."""

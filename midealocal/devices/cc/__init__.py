"""Midea local CC device."""

import asyncio
import contextlib
import logging
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any, ClassVar, Unpack, override

from midealocal.base_classes.climate import (
    TEMPERATURE_STEP_WHOLE,
    MideaClimateDevice,
    MideaFanMode,
    MideaHVACMode,
    MideaPreset,
    MideaSwingMode,
)
from midealocal.const import DeviceType
from midealocal.device import SKIP_ATTRIBUTE, MideaDeviceInitKwargs, SkipAttribute
from midealocal.exceptions import SocketException

from .message import (
    FE_SWING_AUTO,
    FE_SWING_DEFAULT_ANGLE,
    INDEX_TO_FE_MODE,
    CCControlId,
    CCFanSpeed3Level,
    CCFanSpeed7Level,
    CCFanSpeedFE,
    MessageCCResponse,
    MessageFEControl,
    MessageQuery,
    MessageSet,
)

_LOGGER = logging.getLogger(__name__)


class DeviceAttributes(StrEnum):
    """Midea CC device attributes."""

    power = "power"
    mode = "mode"
    target_temperature = "target_temperature"
    fan_speed = "fan_speed"
    eco_mode = "eco_mode"
    sleep_mode = "sleep_mode"
    night_light = "night_light"
    aux_heating = "aux_heating"
    swing = "swing"
    ventilation = "ventilation"
    temperature_precision = "temperature_precision"
    fan_speed_level = "fan_speed_level"
    indoor_temperature = "indoor_temperature"
    aux_heat_status = "aux_heat_status"
    auto_aux_heat_running = "auto_aux_heat_running"
    temp_fahrenheit = "temp_fahrenheit"
    horizontal_swing_angle = "horizontal_swing_angle"
    vertical_swing_angle = "vertical_swing_angle"


class DeviceHVACMode(MideaHVACMode):
    """Midea CC device HVAC mode."""

    OFF = 0
    FAN_ONLY = 1
    DRY = 2
    HEAT = 3
    COOL = 4
    AUTO = 5


class DeviceSwingMode(MideaSwingMode):
    """Midea CC device swing mode."""

    OFF = "off"
    ON = "on"
    VERTICAL = "vertical"
    HORIZONTAL = "horizontal"
    BOTH = "both"


class MideaCCDevice(MideaClimateDevice):
    """Midea CC device."""

    # Generic HVAC mode names, ordered to match the protocol's mode index.
    _device_hvac_modes: ClassVar[set[MideaHVACMode]] = {
        DeviceHVACMode.OFF,
        DeviceHVACMode.FAN_ONLY,
        DeviceHVACMode.DRY,
        DeviceHVACMode.HEAT,
        DeviceHVACMode.COOL,
        DeviceHVACMode.AUTO,
    }

    # capability flag -> attribute that is only reported when the flag is set
    _capabilities_attr: ClassVar[dict[str, DeviceAttributes]] = {
        "swing_vertical_angle": DeviceAttributes.vertical_swing_angle,
        "swing_horizontal_angle": DeviceAttributes.horizontal_swing_angle,
    }

    # seconds between 0xFE control frames: the panel drops a frame that arrives
    # while it is still applying the previous one
    FE_FRAME_GAP: ClassVar[float] = 1.5
    _device_swing_modes: ClassVar[Sequence[DeviceSwingMode]] = [
        DeviceSwingMode.OFF,
        DeviceSwingMode.ON,
    ]

    def __init__(
        self,
        **kwargs: Unpack[MideaDeviceInitKwargs],
    ) -> None:
        """Initialize Midea CC device."""
        super().__init__(
            device_type=DeviceType.CC,
            **kwargs,
            attributes={
                DeviceAttributes.power: False,
                DeviceAttributes.mode: 1,
                DeviceAttributes.target_temperature: 26.0,
                DeviceAttributes.fan_speed: 0x80,
                DeviceAttributes.sleep_mode: False,
                DeviceAttributes.eco_mode: False,
                DeviceAttributes.night_light: False,
                DeviceAttributes.ventilation: False,
                DeviceAttributes.aux_heating: False,
                DeviceAttributes.aux_heat_status: 0,
                DeviceAttributes.auto_aux_heat_running: False,
                DeviceAttributes.swing: False,
                DeviceAttributes.fan_speed_level: None,
                DeviceAttributes.indoor_temperature: None,
                DeviceAttributes.temperature_precision: 1,
                DeviceAttributes.temp_fahrenheit: False,
                DeviceAttributes.horizontal_swing_angle: None,
                DeviceAttributes.vertical_swing_angle: None,
            },
        )
        self._fan_speeds: type[MideaFanMode] | None = None
        # set once a 0xFE-format response is seen; selects the VRF control path
        self._is_fe_format = False
        # capability flags decoded from 0xFE status responses
        self._capabilities: dict[str, bool] = {}
        # louver steps waiting for FE_FRAME_GAP, one 0xFE control frame each
        self._fe_queue: list[list[tuple[CCControlId, int]]] = []
        self._fe_timer: asyncio.TimerHandle | None = None
        # event-loop time of the last 0xFE control frame sent
        self._fe_last_sent: float | None = None
        # last fixed (non-swinging) louver angles seen, restored when swing stops
        self._fixed_vertical_angle = FE_SWING_DEFAULT_ANGLE
        self._fixed_horizontal_angle = FE_SWING_DEFAULT_ANGLE
        self._settable_attributes.extend(
            [
                DeviceAttributes.power,
                DeviceAttributes.mode,
                DeviceAttributes.target_temperature,
                DeviceAttributes.fan_speed,
                DeviceAttributes.sleep_mode,
                DeviceAttributes.eco_mode,
                DeviceAttributes.night_light,
                DeviceAttributes.ventilation,
                DeviceAttributes.aux_heating,
                DeviceAttributes.swing,
                DeviceAttributes.temp_fahrenheit,
            ]
        )

    @property
    @override
    def _preset_attributes(self) -> Mapping[MideaPreset, str]:
        """Midea CC device presets."""
        return {
            MideaPreset.SLEEP: DeviceAttributes.sleep_mode,
            MideaPreset.ECO: DeviceAttributes.eco_mode,
        }

    @property
    @override
    def hvac_modes(self) -> set[MideaHVACMode]:
        """Midea CC device HVAC modes."""
        return MideaCCDevice._device_hvac_modes

    @property
    @override
    def swing_modes(self) -> list[MideaSwingMode]:
        """Midea CC device swing modes."""
        if self._has_horizontal_swing:
            return [
                DeviceSwingMode.OFF,
                DeviceSwingMode.VERTICAL,
                DeviceSwingMode.HORIZONTAL,
                DeviceSwingMode.BOTH,
            ]
        return list(MideaCCDevice._device_swing_modes)

    @property
    def _has_horizontal_swing(self) -> bool:
        """Return True for a 0xFE panel that reports a horizontal louver."""
        return self._is_fe_format and self._capabilities.get(
            "swing_horizontal_angle",
            False,
        )

    @override
    def hvac_mode(self, zone: int | None = None) -> MideaHVACMode | None:
        """Midea CC device HVAC mode."""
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
    def set_hvac_mode(
        self,
        hvac_mode: MideaHVACMode,
        zone: int | None = None,
    ) -> None:
        """Midea CC device set HVAC mode."""
        if hvac_mode == DeviceHVACMode.OFF:
            self.set_attribute(attr=DeviceAttributes.power, value=False)
            return
        if hvac_mode not in self.hvac_modes:
            msg = f"[cc] Unsupported hvac mode: {hvac_mode}"
            raise ValueError(msg)
        self.set_attribute(
            attr=DeviceAttributes.mode,
            value=hvac_mode,
        )

    @property
    @override
    def fan_modes(self) -> list[MideaFanMode]:
        """Midea CC device fan modes."""
        if self._fan_speeds is None:
            return []
        return [*self._fan_speeds]

    @property
    @override
    def fan_mode(self) -> MideaFanMode | None:
        """Midea CC device fan mode."""
        value = self._attributes[DeviceAttributes.fan_speed]
        return (
            self._fan_speeds[value.upper()]
            if self._fan_speeds is not None and isinstance(value, str)
            else None
        )

    def _fan_speed_code(self, fan_mode: str) -> int | None:
        """Resolve a fan mode name to its raw protocol code, if valid."""
        if not self._fan_speeds or not isinstance(fan_mode, str):
            return None
        try:
            return int(self._fan_speeds[fan_mode.upper()])
        except KeyError:
            return None

    @override
    def set_fan_mode(self, fan_mode: MideaFanMode) -> None:
        """Midea CC device set fan mode."""
        if self._fan_speeds is None or fan_mode not in self._fan_speeds:
            msg = f"[cc] Unsupported fan mode: {fan_mode}"
            raise ValueError(msg)
        self.set_attribute(attr=DeviceAttributes.fan_speed, value=fan_mode)

    @property
    @override
    def swing_mode(self) -> MideaSwingMode | None:
        """Midea CC device swing mode."""
        swing = self._attributes[DeviceAttributes.swing]
        if not isinstance(swing, bool):
            return None
        if self._has_horizontal_swing:
            horizontal = (
                self._attributes[DeviceAttributes.horizontal_swing_angle]
                == FE_SWING_AUTO
            )
            if swing and horizontal:
                return DeviceSwingMode.BOTH
            if swing:
                return DeviceSwingMode.VERTICAL
            if horizontal:
                return DeviceSwingMode.HORIZONTAL
            return DeviceSwingMode.OFF
        return DeviceSwingMode.ON if swing else DeviceSwingMode.OFF

    @override
    def set_swing_mode(self, swing_mode: MideaSwingMode) -> None:
        """Midea CC device set swing mode."""
        if self._has_horizontal_swing and swing_mode == DeviceSwingMode.ON:
            # "on" has always meant vertical louver swing; keep accepting it
            swing_mode = DeviceSwingMode.VERTICAL
        if swing_mode not in self.swing_modes:
            msg = f"[cc] Unsupported swing mode: {swing_mode}"
            raise ValueError(msg)
        if self._has_horizontal_swing:
            self._set_swing_mode_fe(swing_mode)
            return
        self.set_attribute(
            attr=DeviceAttributes.swing,
            value=swing_mode == DeviceSwingMode.ON,
        )

    @override
    def _str_to_swing_mode(self, swing_mode: str) -> MideaSwingMode | None:
        """Resolve a swing mode name, accepting "on" on per-axis panels."""
        if self._has_horizontal_swing and swing_mode == DeviceSwingMode.ON:
            return DeviceSwingMode.ON
        return super()._str_to_swing_mode(swing_mode)

    def _send_fe_sequence(self, frames: list[list[tuple[CCControlId, int]]]) -> None:
        """Send a louver sequence, one frame at a time, FE_FRAME_GAP apart.

        The panel applies only the last control of a frame and drops a frame
        sent right after another one, so each step is a frame of its own. A
        newer sequence replaces the steps of an older one not yet sent. The
        first step goes out at once when the gap allows it, so a send error
        reaches the caller; the rest are sent later from the event loop.
        Without a running loop all steps are sent immediately.
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            for controls in frames:
                self.build_send(
                    MessageFEControl(self._message_protocol_version, controls),
                )
            return
        self._clear_fe_queue()
        if not self._writer or self._writer.is_closing():
            # nothing to queue on: fail now, as an immediate send would
            raise SocketException
        self._fe_queue = list(frames)
        try:
            self._fe_pump(loop)
        except SocketException:
            self._clear_fe_queue()
            raise

    def _fe_pump(self, loop: asyncio.AbstractEventLoop) -> None:
        """Send queued louver steps, keeping FE_FRAME_GAP after any frame."""
        self._fe_timer = None
        while self._fe_queue:
            if self._fe_last_sent is not None:
                wait = self._fe_last_sent + self.FE_FRAME_GAP - loop.time()
                if wait > 0:
                    self._fe_timer = loop.call_later(wait, self._fe_pump_later, loop)
                    return
            controls = self._fe_queue.pop(0)
            self.build_send(
                MessageFEControl(self._message_protocol_version, controls),
            )
            self._fe_last_sent = loop.time()

    def _fe_pump_later(self, loop: asyncio.AbstractEventLoop) -> None:
        """Send queued louver steps from a timer; the callers have returned."""
        try:
            self._fe_pump(loop)
        except SocketException:
            _LOGGER.debug("[%s] Queued louver steps dropped", self.device_id)
            self._clear_fe_queue()

    def _clear_fe_queue(self) -> None:
        """Drop queued 0xFE frames and cancel their timer."""
        self._fe_queue = []
        if self._fe_timer is not None:
            self._fe_timer.cancel()
            self._fe_timer = None

    @override
    async def close_socket(self) -> None:
        """Close socket, dropping 0xFE frames meant for this connection."""
        self._clear_fe_queue()
        self._fe_last_sent = None
        await super().close_socket()

    def _set_swing_mode_fe(self, swing_mode: MideaSwingMode) -> None:
        """Set louver swing on a 0xFE panel with vertical and horizontal louvers.

        Without swing_multiple a louver only starts swinging while the other one
        is fixed, so the other louver is fixed first and the swinging one is
        started in a later frame. Both-axis swing enables swing_multiple first.
        The panel applies only the last control of a frame, so each step is a
        frame of its own. The requested state is cached right away; the next
        status report corrects it if a frame was dropped.
        """
        vertical_fixed = (CCControlId.SWING, self._fixed_vertical_angle)
        horizontal_fixed = (CCControlId.HORZ_SWING, self._fixed_horizontal_angle)
        if swing_mode == DeviceSwingMode.BOTH:
            # swing_multiple only allows both louvers to swing together; each
            # louver is then started on its own
            frames = [
                [(CCControlId.SWING_MULTIPLE, 1)],
                [(CCControlId.HORZ_SWING, FE_SWING_AUTO)],
                [(CCControlId.SWING, FE_SWING_AUTO)],
            ]
            vertical, horizontal = FE_SWING_AUTO, FE_SWING_AUTO
        elif swing_mode == DeviceSwingMode.VERTICAL:
            frames = [[horizontal_fixed], [(CCControlId.SWING, FE_SWING_AUTO)]]
            vertical, horizontal = FE_SWING_AUTO, self._fixed_horizontal_angle
        elif swing_mode == DeviceSwingMode.HORIZONTAL:
            frames = [[vertical_fixed], [(CCControlId.HORZ_SWING, FE_SWING_AUTO)]]
            vertical, horizontal = self._fixed_vertical_angle, FE_SWING_AUTO
        else:
            frames = [[vertical_fixed], [horizontal_fixed]]
            vertical, horizontal = (
                self._fixed_vertical_angle,
                self._fixed_horizontal_angle,
            )
        self._send_fe_sequence(frames)
        self._attributes[DeviceAttributes.swing] = vertical == FE_SWING_AUTO
        self._attributes[DeviceAttributes.vertical_swing_angle] = vertical
        self._attributes[DeviceAttributes.horizontal_swing_angle] = horizontal

    @override
    def current_temperature(self) -> float | None:
        """Midea CC device current temperature."""
        value = self._attributes.get(DeviceAttributes.indoor_temperature, None)
        if not isinstance(value, (int, float)):
            return None
        return float(value)

    @override
    def current_humidity(self) -> float | None:
        """Midea CC device current humidity."""
        return None

    @override
    def target_temperature(self, zone: int | None = None) -> float | None:
        """Midea CC device target temperature."""
        value = self._attributes.get(DeviceAttributes.target_temperature, None)
        if not isinstance(value, (int, float)):
            return None
        return float(value)

    @override
    def turn_on(self, zone: int | None = None) -> None:
        """Midea CC device turn on."""
        self.set_attribute(attr=DeviceAttributes.power, value=True)

    @override
    def turn_off(self, zone: int | None = None) -> None:
        """Midea CC device turn off."""
        self.set_attribute(attr=DeviceAttributes.power, value=False)

    @property
    @override
    def temperature_step(self) -> float:
        """Midea CC device temperature step."""
        value = self._attributes[DeviceAttributes.temperature_precision]
        if not isinstance(value, (int, float, str)):
            return TEMPERATURE_STEP_WHOLE
        return float(value)

    def build_query(self) -> list[MessageQuery]:
        """Midea CC device build query."""
        return [MessageQuery(self._message_protocol_version)]

    def process_message(self, msg: bytes) -> dict[str, Any]:
        """Midea CC device process message."""
        message = MessageCCResponse(msg)
        _LOGGER.debug("[%s] Received: %s", self.device_id, message)
        if getattr(message, "is_fe_format", False):
            self._is_fe_format = True
            _LOGGER.debug("[%s] _is_fe_format option True", self.device_id)

        # fan_speed's translation depends on fan_speed_level, which may be
        # updated by this same message but is declared later in
        # DeviceAttributes -- capture the raw value and resolve it below,
        # once every other attribute (including fan_speed_level) is settled.
        fan_speed: int | None = None

        def _capture_fan_speed(value: int) -> SkipAttribute:
            nonlocal fan_speed
            fan_speed = value
            return SKIP_ATTRIBUTE

        new_status = self.update_attributes_from_message(
            message,
            {DeviceAttributes.fan_speed: _capture_fan_speed},
        )
        if (
            fan_speed is not None
            and self._attributes[DeviceAttributes.fan_speed_level] is not None
        ):
            if self._is_fe_format:
                self._fan_speeds = CCFanSpeedFE
            elif self._fan_speeds is None:
                self._fan_speeds = (
                    CCFanSpeed3Level
                    if self._attributes[DeviceAttributes.fan_speed_level]
                    else CCFanSpeed7Level
                )
            try:
                self._attributes[DeviceAttributes.fan_speed] = self._fan_speeds(
                    fan_speed,
                ).name.lower()
            except ValueError:
                self._attributes[DeviceAttributes.fan_speed] = None
            new_status[DeviceAttributes.fan_speed.value] = self._attributes[
                DeviceAttributes.fan_speed
            ]
        vertical_angle = self._attributes[DeviceAttributes.vertical_swing_angle]
        if isinstance(vertical_angle, int) and 1 <= vertical_angle < FE_SWING_AUTO:
            self._fixed_vertical_angle = vertical_angle
        horizontal_angle = self._attributes[DeviceAttributes.horizontal_swing_angle]
        if isinstance(horizontal_angle, int) and 1 <= horizontal_angle < FE_SWING_AUTO:
            self._fixed_horizontal_angle = horizontal_angle
        aux_heating = (
            self._attributes[DeviceAttributes.aux_heat_status] == 1
            or self._attributes[DeviceAttributes.auto_aux_heat_running]
        )
        if self._attributes[DeviceAttributes.aux_heating] != aux_heating:
            self._attributes[DeviceAttributes.aux_heating] = aux_heating
            new_status[DeviceAttributes.aux_heating.value] = self._attributes[
                DeviceAttributes.aux_heating
            ]
        new_status.update(self._update_capabilities(message))
        for cap, attr in MideaCCDevice._capabilities_attr.items():
            if not self._capabilities.get(cap, False):
                new_status.pop(attr.value, None)
        return new_status

    def _update_capabilities(self, message: MessageCCResponse) -> dict[str, Any]:
        """Accumulate capability flags decoded from 0xFE status responses.

        Returns a status delta only when a flag changed, so a capability change
        still reaches update_all() without repeating it on every status.
        """
        new_capabilities = dict(getattr(message, "capabilities", {}))
        if all(
            self._capabilities.get(key) == value
            for key, value in new_capabilities.items()
        ):
            return {}
        self._capabilities.update(new_capabilities)
        return {"capabilities": dict(self._capabilities)}

    @property
    @override
    def attributes(self) -> dict[str, Any]:
        """Attributes, without those for capabilities the device lacks."""
        ret = super().attributes
        for cap, attr in MideaCCDevice._capabilities_attr.items():
            if not self._capabilities.get(cap, False):
                ret.pop(attr, None)
        return ret

    def make_message_set(self) -> MessageSet:
        """Midea CC device make message set."""
        message = MessageSet(self._message_protocol_version)
        message.power = self._attributes[DeviceAttributes.power]
        message.mode = self._attributes[DeviceAttributes.mode]
        message.target_temperature = self._attributes[
            DeviceAttributes.target_temperature
        ]
        fan_speed = self._attributes[DeviceAttributes.fan_speed]
        if (code := self._fan_speed_code(fan_speed)) is not None:
            message.fan_speed = code
        message.eco_mode = self._attributes[DeviceAttributes.eco_mode]
        message.sleep_mode = self._attributes[DeviceAttributes.sleep_mode]
        message.night_light = self._attributes[DeviceAttributes.night_light]
        message.aux_heat_status = self._attributes[DeviceAttributes.aux_heat_status]
        message.swing = self._attributes[DeviceAttributes.swing]
        return message

    def _fe_temperature_value(self, target_temperature: float) -> int:
        """Encode a target temperature for the 0xFE control protocol."""
        return int(target_temperature * 2 + 80) & 0xFF

    def _send_fe_control(self, controls: list[tuple[CCControlId, int]]) -> None:
        """Send a 0xFE key-value control frame now.

        Pending louver steps then wait FE_FRAME_GAP from this frame.
        """
        self.build_send(MessageFEControl(self._message_protocol_version, controls))
        with contextlib.suppress(RuntimeError):
            self._fe_last_sent = asyncio.get_running_loop().time()

    @override
    def set_target_temperature(
        self,
        target_temperature: float,
        hvac_mode: MideaHVACMode | None,
        zone: int | None = None,
    ) -> None:
        """Midea CC device set target temperature."""
        if self._is_fe_format:
            controls: list[tuple[CCControlId, int]] = []
            if hvac_mode is not None and hvac_mode != 0:
                controls.append((CCControlId.POWER, 1))
                controls.append(
                    (CCControlId.MODE, INDEX_TO_FE_MODE.get(hvac_mode, 0x02)),
                )
            controls.append(
                (
                    CCControlId.TARGET_TEMPERATURE,
                    self._fe_temperature_value(target_temperature),
                ),
            )
            self._send_fe_control(controls)
            return
        message = self.make_message_set()
        message.target_temperature = (
            round(target_temperature / self.temperature_step) * self.temperature_step
        )
        if hvac_mode is not None:
            message.power = hvac_mode != 0
            message.mode = hvac_mode
        self.build_send(message)

    def _set_attribute_fe(self, attr: str, value: bool | float | str) -> bool:
        """Set an attribute on a 0xFE VRF panel via key-value control frames."""
        if attr == DeviceAttributes.power:
            self._send_fe_control([(CCControlId.POWER, 1 if value else 0)])
        elif attr == DeviceAttributes.mode:
            self._send_fe_control(
                [
                    (CCControlId.POWER, 1),
                    (CCControlId.MODE, INDEX_TO_FE_MODE.get(int(value), 0x02)),
                ],
            )
        elif attr == DeviceAttributes.fan_speed:
            if (speed := self._fan_speed_code(str(value))) is not None:
                self._send_fe_control([(CCControlId.FAN_SPEED, speed)])
        elif attr == DeviceAttributes.eco_mode:
            controls = [(CCControlId.ECO, 1 if value else 0)]
            if value:
                controls.append((CCControlId.SLEEP, 0))
            self._send_fe_control(controls)
        elif attr == DeviceAttributes.sleep_mode:
            controls = [(CCControlId.SLEEP, 1 if value else 0)]
            if value:
                controls.append((CCControlId.ECO, 0))
            self._send_fe_control(controls)
        elif attr == DeviceAttributes.swing:
            if self._has_horizontal_swing:
                # the boolean swing attribute means vertical swing; on a panel
                # with a horizontal louver "off" must stop both louvers
                self._set_swing_mode_fe(
                    DeviceSwingMode.VERTICAL if value else DeviceSwingMode.OFF,
                )
            else:
                # a single frame: drop any louver steps still pending and
                # write it at once, like the other controls
                self._clear_fe_queue()
                self._send_fe_control([(CCControlId.SWING, 0x06 if value else 0x00)])
        else:
            # other attributes are not supported by the 0xFE control protocol
            return False
        return True

    @override
    def _set_attribute(self, attr: str, value: bool | float | str) -> bool:
        """Midea CC device set attribute."""
        if self._is_fe_format:
            return self._set_attribute_fe(attr, value)
        # if nat a sensor
        if attr not in [
            DeviceAttributes.indoor_temperature,
            DeviceAttributes.temperature_precision,
            DeviceAttributes.fan_speed_level,
            DeviceAttributes.aux_heat_status,
            DeviceAttributes.auto_aux_heat_running,
        ]:
            message = self.make_message_set()
            if attr == DeviceAttributes.fan_speed:
                if (code := self._fan_speed_code(str(value))) is not None:
                    message.fan_speed = code
            else:
                setattr(message, str(attr), value)
                if attr == DeviceAttributes.mode:
                    setattr(message, str(DeviceAttributes.power.value), True)
                elif attr == DeviceAttributes.eco_mode and value:
                    setattr(message, str(DeviceAttributes.sleep_mode.value), False)
                elif attr == DeviceAttributes.sleep_mode and value:
                    setattr(message, str(DeviceAttributes.eco_mode.value), False)
                elif attr == DeviceAttributes.aux_heating:
                    if value:
                        setattr(message, DeviceAttributes.aux_heat_status, 1)
                    else:
                        setattr(message, DeviceAttributes.aux_heat_status, 2)
            self.build_send(message)
            return True
        return False


class MideaAppliance(MideaCCDevice):
    """Midea CC appliance."""

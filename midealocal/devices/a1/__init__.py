# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Midea local A1 device."""

import logging
from enum import StrEnum
from typing import Any, ClassVar, Unpack, override

from midealocal.const import DeviceType
from midealocal.const.humidifier_exceptions import A1_EXCEPTIONS
from midealocal.device import MideaDevice, MideaDeviceInitKwargs

from .message import MessageA1Response, MessageQuery, MessageSet

_LOGGER = logging.getLogger(__name__)


class DeviceAttributes(StrEnum):
    """Device A1 attributes."""

    power = "power"
    prompt_tone = "prompt_tone"
    child_lock = "child_lock"
    mode = "mode"
    fan_speed = "fan_speed"
    swing = "swing"
    target_humidity = "target_humidity"
    anion = "anion"
    pump = "pump"
    tank = "tank"
    water_level_set = "water_level_set"
    tank_full = "tank_full"
    current_humidity = "current_humidity"
    current_temperature = "current_temperature"
    filter_cleaning_reminder = "filter_cleaning_reminder"
    error_code = "error_code"


class MideaA1Device(MideaDevice):
    """Midea A1 Device."""

    _default_modes: ClassVar[dict[int, str]] = {
        1: "manual",
        2: "continuous",
        3: "auto",
        4: "clothes_dry",
        5: "shoes_dry",
        10: "silent",
        # Some units report auto as 11 but switch to it when sent 3, while
        # others keep 3; the first matching code (3) is the one sent.
        11: "auto",
    }
    _default_speeds: ClassVar[dict[int, str]] = {
        1: "lowest",
        40: "low",
        60: "medium",
        80: "high",
        102: "auto",
        127: "off",
    }
    _water_level_sets: ClassVar[list[str]] = ["25", "50", "75", "100"]

    def __init__(
        self,
        **kwargs: Unpack[MideaDeviceInitKwargs],
    ) -> None:
        """Initialize Midea A1 device."""
        super().__init__(
            device_type=DeviceType.A1,
            **kwargs,
            attributes={
                DeviceAttributes.power: False,
                DeviceAttributes.prompt_tone: True,
                DeviceAttributes.child_lock: False,
                DeviceAttributes.mode: None,
                DeviceAttributes.fan_speed: "medium",
                DeviceAttributes.swing: False,
                DeviceAttributes.target_humidity: 35,
                DeviceAttributes.anion: False,
                DeviceAttributes.pump: False,
                DeviceAttributes.tank: 0,
                DeviceAttributes.water_level_set: 50,
                DeviceAttributes.tank_full: None,
                DeviceAttributes.current_humidity: None,
                DeviceAttributes.current_temperature: None,
                DeviceAttributes.filter_cleaning_reminder: False,
                DeviceAttributes.error_code: 0,
            },
        )
        self._capabilities: dict[str, bool] = {}
        exceptions = A1_EXCEPTIONS.get(str(self.model), {})
        self._speeds = exceptions.get("speeds", self._default_speeds)
        self._modes = exceptions.get("modes", self._default_modes)
        self._tank: int | None = None
        if not exceptions.get("tank_level", True):
            del self._attributes[DeviceAttributes.tank]
        self._settable_attributes.extend(
            [
                DeviceAttributes.power,
                DeviceAttributes.prompt_tone,
                DeviceAttributes.mode,
                DeviceAttributes.fan_speed,
                DeviceAttributes.child_lock,
                DeviceAttributes.target_humidity,
                DeviceAttributes.swing,
                DeviceAttributes.anion,
                DeviceAttributes.pump,
                DeviceAttributes.water_level_set,
            ]
        )

    @property
    def modes(self) -> list[str]:
        """Midea A1 device modes."""
        return list(dict.fromkeys(self._modes.values()))

    @property
    def fan_speeds(self) -> list[str]:
        """Midea A1 device fan speeds."""
        return list(self._speeds.values())

    @property
    def water_level_sets(self) -> list[str]:
        """Midea A1 device water level options."""
        return MideaA1Device._water_level_sets

    @property
    def capabilities(self) -> dict[str, bool]:
        """Return the capabilities reported by the device."""
        return dict(self._capabilities)

    def _mode_code(self, mode: str) -> int:
        """Return the first code for a mode, as several codes can share a name."""
        return next(code for code, name in self._modes.items() if name == mode)

    def build_query(self) -> list[MessageQuery]:
        """Midea A1 device build query."""
        return [MessageQuery(self._message_protocol_version)]

    def process_message(self, msg: bytes) -> dict[str, Any]:
        """Midea A1 device process message."""
        message = MessageA1Response(bytearray(msg))
        self._message_protocol_version = message.protocol_version
        # Preserve the pump capability bit for future set packets and expose it
        # through the capability map.
        if hasattr(message, "pump_enable"):
            self._capabilities["pump"] = message.pump_enable
        _LOGGER.debug("[%s] Received: %s", self.device_id, message)
        self._tank = getattr(message, "tank", self._tank)
        new_status = self.update_attributes_from_message(
            message,
            {
                DeviceAttributes.mode: self._modes.get,
                DeviceAttributes.fan_speed: self._speeds.get,
                DeviceAttributes.water_level_set: str,
            },
        )
        # tank_full is derived from tank/water_level_set, not reported directly;
        # the tank byte is tracked apart since some models don't expose it.
        if self._tank is not None:
            water_level = int(self._attributes[DeviceAttributes.water_level_set])
            tank_full_calculated = (
                self._tank >= water_level if bool(self._tank) else False
            )
            if self._attributes[DeviceAttributes.tank_full] != tank_full_calculated:
                self._attributes[DeviceAttributes.tank_full] = tank_full_calculated
                new_status[DeviceAttributes.tank_full.value] = tank_full_calculated
        new_status["capabilities"] = dict(self._capabilities)
        return new_status

    def make_message_set(self) -> MessageSet:
        """Midea A1 device make message set."""
        message = MessageSet(self._message_protocol_version)
        message.power = self._attributes[DeviceAttributes.power]
        message.prompt_tone = self._attributes[DeviceAttributes.prompt_tone]
        message.child_lock = self._attributes[DeviceAttributes.child_lock]
        if self._attributes[DeviceAttributes.mode] in self._modes.values():
            message.mode = self._mode_code(self._attributes[DeviceAttributes.mode])
        else:
            message.mode = 1
        if self._attributes[DeviceAttributes.fan_speed] in self._speeds.values():
            message.fan_speed = {v: k for k, v in self._speeds.items()}[
                self._attributes[DeviceAttributes.fan_speed]
            ]
        else:
            message.fan_speed = 40
        message.target_humidity = self._attributes[DeviceAttributes.target_humidity]
        message.swing = self._attributes[DeviceAttributes.swing]
        message.anion = self._attributes[DeviceAttributes.anion]
        message.pump = self._attributes[DeviceAttributes.pump]
        message.pump_enable = self._capabilities.get("pump", False)
        message.water_level_set = int(
            self._attributes[DeviceAttributes.water_level_set],
        )
        return message

    @override
    def _set_attribute(self, attr: str, value: bool | float | str) -> bool:
        """Midea A1 device set attribute."""
        changed = False
        if attr == DeviceAttributes.prompt_tone:
            self._attributes[DeviceAttributes.prompt_tone] = value
            self.update_all({DeviceAttributes.prompt_tone.value: value})
            changed = True
        else:
            message = self.make_message_set()
            if attr == DeviceAttributes.mode and value in self._modes.values():
                message.mode = self._mode_code(str(value))
                changed = True
            elif attr == DeviceAttributes.fan_speed and value in self._speeds.values():
                message.fan_speed = {v: k for k, v in self._speeds.items()}[str(value)]
                changed = True
            elif (
                attr == DeviceAttributes.water_level_set
                and value in MideaA1Device._water_level_sets
            ):
                message.water_level_set = int(value)
                changed = True
            elif attr not in [
                DeviceAttributes.mode,
                DeviceAttributes.fan_speed,
                DeviceAttributes.water_level_set,
            ]:
                setattr(message, str(attr), value)
                changed = True
            if changed:
                self.build_send(message)
        return changed

    def reset_filter(self) -> None:
        """Send the filter cleaning reminder reset command."""
        message = self.make_message_set()
        message.filter_reset = True
        self.build_send(message)


class MideaAppliance(MideaA1Device):
    """Midea A1 Appliance."""

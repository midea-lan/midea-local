# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Midea local B6 device."""

import logging
from enum import StrEnum
from typing import Any, Unpack, override

from midealocal.const import DeviceType
from midealocal.const.fan_exceptions import B6_EXCEPTIONS
from midealocal.device import MideaDevice, MideaDeviceInitKwargs

from .message import MessageB6Response, MessageQuery, MessageSet

_LOGGER = logging.getLogger(__name__)


class DeviceAttributes(StrEnum):
    """Midea B6 device attributes."""

    power = "power"
    light = "light"
    mode = "mode"
    fan_level = "fan_level"
    fan_speed = "fan_speed"
    oilcup_full = "oilcup_full"
    cleaning_reminder = "cleaning_reminder"


class MideaB6Device(MideaDevice):
    """Midea B6 device."""

    def __init__(
        self,
        **kwargs: Unpack[MideaDeviceInitKwargs],
    ) -> None:
        """Initialize Midea B6 device."""
        super().__init__(
            device_type=DeviceType.B6,
            **kwargs,
            attributes={
                DeviceAttributes.power: False,
                DeviceAttributes.light: None,
                DeviceAttributes.mode: None,
                DeviceAttributes.fan_level: 0,
                DeviceAttributes.fan_speed: 0,
                DeviceAttributes.oilcup_full: False,
                DeviceAttributes.cleaning_reminder: False,
            },
        )
        exceptions = B6_EXCEPTIONS.get(str(self.model), {})
        self._power_speed: int = exceptions.get("default_speed", 2)
        self._speeds: dict[int, str] = exceptions.get(
            "speeds",
            {0: "off", 1: "low", 2: "high"},
        )
        self._settable_attributes.extend(
            [
                DeviceAttributes.power,
                DeviceAttributes.light,
                DeviceAttributes.mode,
                DeviceAttributes.fan_speed,
            ]
        )

    @property
    def speed_count(self) -> int:
        """Midea B6 device speed count."""
        return len(self._speeds) - 1

    @property
    def preset_modes(self) -> list[str]:
        """Midea B6 device preset modes."""
        return list(self._speeds.values())

    def build_query(self) -> list[MessageQuery]:
        """Midea B6 device build query."""
        return [MessageQuery(self._message_protocol_version)]

    def process_message(self, msg: bytes) -> dict[str, Any]:
        """Midea B6 device process message."""
        message = MessageB6Response(msg)
        self._message_protocol_version = message.protocol_version
        _LOGGER.debug("[%s] Received: %s", self.device_id, message)

        def _translate_fan_level(value: int) -> int:
            # A single fan_level field on the wire drives both the friendly
            # mode name and the fan_speed index shown to consumers.
            if value in self._speeds:
                self._attributes[DeviceAttributes.mode] = self._speeds.get(value)
                self._attributes[DeviceAttributes.fan_speed] = list(
                    self._speeds.keys(),
                ).index(value)
            else:
                self._attributes[DeviceAttributes.mode] = None
                self._attributes[DeviceAttributes.fan_speed] = 0
            return value

        new_status = self.update_attributes_from_message(
            message,
            {DeviceAttributes.fan_level: _translate_fan_level},
        )
        if DeviceAttributes.fan_level.value in new_status:
            new_status[DeviceAttributes.mode.value] = self._attributes[
                DeviceAttributes.mode
            ]
            new_status[DeviceAttributes.fan_speed.value] = self._attributes[
                DeviceAttributes.fan_speed
            ]
        return new_status

    @override
    def _set_attribute(self, attr: str, value: bool | float | str) -> bool:
        """Midea B6 device set attribute."""
        message = None
        if attr == DeviceAttributes.fan_speed:
            if int(value) < len(self._speeds):
                message = MessageSet(self._message_protocol_version)
                message.fan_level = list(self._speeds.keys())[int(value)]
        elif attr == DeviceAttributes.mode:
            if value in self._speeds.values():
                message = MessageSet(self._message_protocol_version)
                message.fan_level = list(self._speeds.keys())[
                    list(self._speeds.values()).index(str(value))
                ]
            elif not value:
                message = MessageSet(self._message_protocol_version)
                message.power = False
        elif attr == DeviceAttributes.power:
            message = MessageSet(self._message_protocol_version)
            message.power = bool(value)
            message.fan_level = self._power_speed
        elif attr == DeviceAttributes.light:
            message = MessageSet(self._message_protocol_version)
            message.light = int(value)
        if message is not None:
            self.build_send(message)
            return True
        return False

    def turn_on(self, fan_speed: int | None = None, mode: str | None = None) -> None:
        """Midea B6 device turn on."""
        message = MessageSet(self._message_protocol_version)
        message.power = True
        if fan_speed is not None and fan_speed < len(self._speeds):
            message.fan_level = list(self._speeds.keys())[fan_speed]
        else:
            message.fan_level = self._power_speed
        if mode is not None and mode in self._speeds.values():
            message.fan_level = list(self._speeds.keys())[
                list(self._speeds.values()).index(mode)
            ]
        self.build_send(message)


class MideaAppliance(MideaB6Device):
    """Midea B6 appliance."""

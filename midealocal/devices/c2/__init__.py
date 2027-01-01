# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Midea local C2 device."""

import logging
from enum import StrEnum
from typing import Any, Unpack, override

from midealocal.const import DeviceType
from midealocal.const.toilet_exceptions import C2_EXCEPTIONS
from midealocal.device import MideaDevice, MideaDeviceInitKwargs

from .message import MessageC2Response, MessagePower, MessageQuery, MessageSet

_LOGGER = logging.getLogger(__name__)


class DeviceAttributes(StrEnum):
    """Midea C2 device attributes."""

    power = "power"
    child_lock = "child_lock"
    sensor_light = "sensor_light"
    foam_shield = "foam_shield"
    seat_status = "seat_status"
    lid_status = "lid_status"
    light_status = "light_status"
    dry_level = "dry_level"
    water_temp_level = "water_temp_level"
    seat_temp_level = "seat_temp_level"
    water_temperature = "water_temperature"
    seat_temperature = "seat_temperature"
    filter_life = "filter_life"


class MideaC2Device(MideaDevice):
    """Midea C2 device."""

    def __init__(
        self,
        **kwargs: Unpack[MideaDeviceInitKwargs],
    ) -> None:
        """Initialize Midea C2 device."""
        super().__init__(
            device_type=DeviceType.C2,
            **kwargs,
            attributes={
                DeviceAttributes.power: False,
                DeviceAttributes.child_lock: False,
                DeviceAttributes.sensor_light: False,
                DeviceAttributes.foam_shield: False,
                DeviceAttributes.light_status: None,
                DeviceAttributes.seat_status: None,
                DeviceAttributes.lid_status: None,
                DeviceAttributes.dry_level: 0,
                DeviceAttributes.water_temp_level: 0,
                DeviceAttributes.seat_temp_level: 0,
                DeviceAttributes.water_temperature: None,
                DeviceAttributes.seat_temperature: None,
                DeviceAttributes.filter_life: None,
            },
        )
        self._settable_attributes.extend(
            [
                DeviceAttributes.power,
                DeviceAttributes.child_lock,
                DeviceAttributes.sensor_light,
                DeviceAttributes.foam_shield,
                DeviceAttributes.water_temp_level,
                DeviceAttributes.seat_temp_level,
                DeviceAttributes.dry_level,
            ]
        )
        exceptions = C2_EXCEPTIONS.get(str(self.model), {})
        self._max_dry_level: int = exceptions.get("max_dry_level", 3)
        self._max_water_temp_level: int = exceptions.get("max_water_temp_level", 5)
        self._max_seat_temp_level: int = exceptions.get("max_seat_temp_level", 5)

    @property
    def max_dry_level(self) -> int | None:
        """Midea C2 device max dry level."""
        return self._max_dry_level

    @property
    def max_water_temp_level(self) -> int | None:
        """Midea C2 device max water temperature level."""
        return self._max_water_temp_level

    @property
    def max_seat_temp_level(self) -> int | None:
        """Midea C2 device max seat temperature level."""
        return self._max_seat_temp_level

    def build_query(self) -> list[MessageQuery]:
        """Midea C2 device build query."""
        return [MessageQuery(self._message_protocol_version)]

    def process_message(self, msg: bytes) -> dict[str, Any]:
        """Midea C2 device process message."""
        message = MessageC2Response(msg)
        _LOGGER.debug("[%s] Received: %s", self.device_id, message)
        return self.update_attributes_from_message(message)

    @override
    def _set_attribute(self, attr: str, value: bool | float | str) -> bool:
        """Midea C2 device set attribute."""
        message: MessagePower | MessageSet | None = None
        if attr == DeviceAttributes.power:
            message = MessagePower(self._message_protocol_version)
            message.power = bool(value)
        elif attr in [
            DeviceAttributes.child_lock,
            DeviceAttributes.sensor_light,
            DeviceAttributes.foam_shield,
            DeviceAttributes.water_temp_level,
            DeviceAttributes.seat_temp_level,
            DeviceAttributes.dry_level,
        ]:
            message = MessageSet(self._message_protocol_version)
            setattr(message, attr, value)
        if message:
            self.build_send(message)
            return True
        return False


class MideaAppliance(MideaC2Device):
    """Midea C2 appliance."""

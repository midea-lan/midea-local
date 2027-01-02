# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Midea local DB device."""

import logging
from enum import StrEnum
from typing import Any, ClassVar, Unpack, override

from midealocal.const import DeviceType
from midealocal.device import MideaDevice, MideaDeviceInitKwargs, dict_translator
from midealocal.exceptions import ValueWrongType

from .message import MessageDBResponse, MessagePower, MessageQuery, MessageStart

_LOGGER = logging.getLogger(__name__)


WASHING_DATA_SIZE = 13
WASHING_DATA_FILL = 0xFF


class DeviceAttributes(StrEnum):
    """Midea DB device attributes."""

    power = "power"
    start = "start"
    status = "status"
    mode = "mode"
    program = "program"
    water_level = "water_level"
    temperature = "temperature"
    dehydration_speed = "dehydration_speed"
    wash_time = "wash_time"
    wash_time_value = "wash_time_value"
    dehydration_time = "dehydration_time"
    dehydration_time_value = "dehydration_time_value"
    detergent = "detergent"
    softener = "softener"
    progress = "progress"
    time_remaining = "time_remaining"
    stains = "stains"
    dirty_degree = "dirty_degree"


class MideaDBDevice(MideaDevice):
    """Midea DB device."""

    _status: ClassVar[dict[int, str]] = {
        0: "idle",
        1: "standby",
        2: "start",
        3: "pause",
        4: "end",
        5: "fault",
        6: "delay",
    }

    _mode: ClassVar[dict[int, str]] = {
        0: "normal",
        1: "factory_test",
        2: "service",
        3: "normal_continus",
    }

    _dehydration_speed: ClassVar[dict[int, str]] = {
        0x00: "0",
        0x01: "400",
        0x02: "600",
        0x03: "800",
        0x04: "1000",
        0x05: "1200",
        0x06: "1400",
        0x07: "1600",
        0x08: "1300",
        0xFF: "default",
    }

    _water_level: ClassVar[dict[int, str]] = {
        0x01: "low",
        0x02: "mid",
        0x03: "high",
        0x04: "4",
        0x05: "auto",
        0xFF: "default",
    }

    _program: ClassVar[dict[int, str]] = {
        0x00: "cotton",
        0x01: "eco",
        0x02: "fast_wash",
        0x03: "mixed_wash",
        0x04: "fiber",
        0x05: "wool",
        0x06: "enzyme",
        0x07: "ssp",
        0x08: "sport_clothes",
        0x09: "single_dehytration",
        0x0A: "rinsing_dehydration",
        0x0B: "big",
        0x0C: "baby_clothes",
        0x0D: "outdoor",
        0x0E: "air_wash",
        0x0F: "down_jacket",
        0x10: "color",
        0x11: "intelligent",
        0x12: "quick_wash",
        0x13: "kids",
        0x14: "water_cotton",
        0x15: "single_drying",
        0x16: "single_drying",
        0x17: "fast_wash_30",
        0x18: "fast_wash_60",
        0x19: "water_intelligent",
        0x1A: "water_steep",
        0x1B: "water_fast_wash_30",
        0x1C: "shirt",
        0x1D: "steep",
        0x1E: "new_water_cotton",
        0x1F: "water_mixed_wash",
        0x20: "water_fiber",
        0x21: "water_kids",
        0x22: "water_underwear",
        0x23: "specialist",
        0x24: "water_eco",
        0x25: "wash_drying_60",
        0x26: "self_wash_5",
        0x27: "fast_wash_min",
        0x28: "mixed_wash_min",
        0x29: "dehydration_min",
        0x2A: "self_wash_min",
        0x2B: "baby_clothes_min",
        0x2C: "prevent_allergy",
        0x2D: "cold_wash",
        0x2E: "soft_wash",
        0x2F: "remove_mite_wash",
        0x30: "water_intense_wash",
        0x31: "fast_dry",
        0x32: "water_outdoor",
        0x33: "spring_autumn_wash",
        0x34: "summer_wash",
        0x35: "winter_wash",
        0x36: "jean",
        0x37: "new_clothes_wash",
        0x38: "silk",
        0x39: "insight_wash",
        0x3A: "fitness_clothes",
        0x3B: "mink",
        0x3C: "fresh_air",
        0x3D: "bucket_dry",
        0x3E: "jacket",
        0x3F: "bath_towel",
        0x40: "night_fresh_wash",
        0x50: "water_fiber",
        0x51: "diy0",
        0x52: "diy2",
        0x60: "heart_wash",
        0x61: "water_cold_wash",
        0x62: "water_prevent_allergy",
        0x63: "water_remove_mite_wash",
        0x64: "water_ssp",
        0x65: "silk_wash",
        0x66: "standard",
        0x67: "green_wool",
        0x68: "cook_wash",
        0x69: "fresh_remove_wrinkle",
        0x6A: "steam_sterilize_wash",
        0x6B: "aromatherapy",
        0x6C: "eco_40_60",
        0x6D: "steam_care",
        0x6E: "allergy_care",
        0x70: "sterilize_wash",
        0x80: "wash_and_dry",
        0x82: "time_dry",
        0x73: "bulky",
        0xFE: "love",
        0xFF: "default",
    }

    _temperature: ClassVar[dict[int, str]] = {
        0x01: "0",
        0x02: "20",
        0x03: "30",
        0x04: "40",
        0x05: "60",
        0x06: "95",
        0x07: "70",
        0xFF: "default",
    }

    _progress: ClassVar[list[str]] = [
        "idle",
        "spin",
        "rinse",
        "wash",
        "pre_wash",
        "dry",
        "weight",
        "hi_speed_spin",
        "unknown",
    ]

    @classmethod
    def mode_options(cls) -> list[str]:
        """Return the distinct modes this device can report, in order."""
        return list(cls._mode.values())

    def __init__(
        self,
        **kwargs: Unpack[MideaDeviceInitKwargs],
    ) -> None:
        """Initialize Midea DB device."""
        super().__init__(
            device_type=DeviceType.DB,
            **kwargs,
            attributes={
                DeviceAttributes.power: False,
                DeviceAttributes.start: False,
                DeviceAttributes.status: "idle",
                DeviceAttributes.mode: "normal",
                DeviceAttributes.program: "default",
                DeviceAttributes.water_level: "default",
                DeviceAttributes.temperature: "default",
                DeviceAttributes.dehydration_speed: "default",
                DeviceAttributes.wash_time: None,
                DeviceAttributes.dehydration_time: None,
                DeviceAttributes.detergent: None,
                DeviceAttributes.softener: None,
                DeviceAttributes.progress: "unknown",
                DeviceAttributes.stains: None,
                DeviceAttributes.time_remaining: None,
                DeviceAttributes.wash_time_value: None,
                DeviceAttributes.dehydration_time_value: None,
                DeviceAttributes.dirty_degree: None,
            },
        )
        self._settable_attributes.extend(
            [
                DeviceAttributes.power,
                DeviceAttributes.start,
            ]
        )

    def build_query(self) -> list[MessageQuery]:
        """Midea DB device build query."""
        return [MessageQuery(self._message_protocol_version)]

    def process_message(self, msg: bytes) -> dict[str, Any]:
        """Midea DB device process message."""
        message = MessageDBResponse(msg)
        _LOGGER.debug("[%s] Received: %s", self.device_id, message)
        return self.update_attributes_from_message(
            message,
            {
                DeviceAttributes.mode: dict_translator(MideaDBDevice._mode),
                DeviceAttributes.status: dict_translator(MideaDBDevice._status),
                DeviceAttributes.dehydration_speed: dict_translator(
                    MideaDBDevice._dehydration_speed,
                ),
                DeviceAttributes.water_level: dict_translator(
                    MideaDBDevice._water_level,
                ),
                DeviceAttributes.program: dict_translator(MideaDBDevice._program),
                DeviceAttributes.temperature: dict_translator(
                    MideaDBDevice._temperature,
                ),
                DeviceAttributes.progress: MideaDBDevice._progress.__getitem__,
            },
        )

    @override
    def _set_attribute(self, attr: str, value: bool | float | str) -> bool:
        """Midea DB device set attribute."""
        if not isinstance(value, bool):
            raise ValueWrongType("[db] Expected bool")
        message: MessagePower | MessageStart | None = None
        if attr == DeviceAttributes.power:
            message = MessagePower(self._message_protocol_version)
            message.power = value
            self.build_send(message)
            return True
        if attr == DeviceAttributes.start:
            message = MessageStart(self._message_protocol_version)
            message.start = value
            message.washing_data = self._build_washing_data()
            self.build_send(message)
            return True
        return False

    def _get_key_from_value(
        self,
        value: str,
        mapping: dict[int, str],
        default: int = WASHING_DATA_FILL,
    ) -> int:
        """Get the key from the value in the mapping."""
        for key, val in mapping.items():
            if val == value:
                return key
        return default

    def _build_washing_data(self) -> bytearray:
        """Build washing data."""
        washing_data = bytearray(
            [WASHING_DATA_FILL] * WASHING_DATA_SIZE,
        )

        washing_data[0] = self._get_key_from_value(
            str(self.get_attribute(DeviceAttributes.mode)),
            self._mode,
        )

        washing_data[1] = self._get_key_from_value(
            str(self.get_attribute(DeviceAttributes.program)),
            self._program,
        )

        washing_data[2] = self._get_key_from_value(
            str(self.get_attribute(DeviceAttributes.water_level)),
            self._water_level,
        )

        washing_data[4] = self._get_key_from_value(
            str(self.get_attribute(DeviceAttributes.temperature)),
            self._temperature,
        )

        washing_data[5] = self._get_key_from_value(
            str(self.get_attribute(DeviceAttributes.dehydration_speed)),
            self._dehydration_speed,
        )

        if isinstance(wash_time := self.get_attribute(DeviceAttributes.wash_time), int):
            washing_data[6] = wash_time

        if isinstance(
            dehydration_time := self.get_attribute(DeviceAttributes.dehydration_time),
            int,
        ):
            washing_data[7] = dehydration_time

        if isinstance(detergent := self.get_attribute(DeviceAttributes.detergent), int):
            washing_data[8] = detergent

        if isinstance(softener := self.get_attribute(DeviceAttributes.softener), int):
            washing_data[9] = softener

        return washing_data


class MideaAppliance(MideaDBDevice):
    """Midea DB appliance."""

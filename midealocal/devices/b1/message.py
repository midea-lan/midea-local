# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Midea local B1 message."""

from typing import TypedDict, override

from midealocal.const import MAX_BYTE_VALUE, DeviceType
from midealocal.message import (
    BoolParser,
    FunctionParser,
    IntParser,
    ListTypes,
    MessageBody,
    MessageChecksum,
    MessageHeaderAA,
    MessageRequest,
    MessageResponse,
    MessageType,
    ValueParser,
)

X31_SUBTYPE = 5
X31_MODE_OFFSET = 9
X31_TEMPERATURE_HIGH_OFFSET = 10
X31_TEMPERATURE_LOW_OFFSET = 11
X31_TEMPERATURE_UNDERSIDE_OFFSET = 13
X31_TARGET_TEMPERATURE_HIGH_OFFSET = 18
X31_TARGET_TEMPERATURE_LOW_OFFSET = 19
X31_MIN_BODY_LENGTH = X31_TARGET_TEMPERATURE_LOW_OFFSET + 1

AA_LENGTH_INDEX = 1
AA_DEVICE_TYPE_INDEX = 2
AA_MESSAGE_TYPE_INDEX = 9
X00_MIN_BODY_LENGTH = 20
X01_STATUS_OFFSET = 31
X01_FLAGS_OFFSET = 32
X01_MIN_BODY_LENGTH = X01_FLAGS_OFFSET + 1
X01_LIGHT_MIN_BODY_LENGTH = 34
OVEN_LIGHT_SUBTYPE = 1
OVEN_FLAG_MIN_LENGTH = 35
OVEN_CONTROLLER_MIN_LENGTH = 50
OVEN_OTA_MIN_LENGTH = 57
OVEN_CLOCK_MIN_LENGTH = 5
OVEN_RESULT_MIN_LENGTH = 2
OVEN_HOT_WIND_MIN_LENGTH = 36
MAX_OVEN_DURATION = 9 * 3600
MIN_OVEN_DURATION = 60
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600
HOURS_PER_DAY = 24
UNSET_TEMPERATURE = 0xFFFF
PREHEAT_FINISHED = 0x40
PREHEATING = 0x20
X01_MODE_OFFSET = 7
X01_PROGRAM_VARIANT_OFFSET = 8
X01_TARGET_TEMPERATURE_OFFSET = 14
X01_TIME_REMAINING_HOURS_OFFSET = 22
X01_TIME_REMAINING_MINUTES_OFFSET = 23
X01_TEMPERATURE_HIGH_OFFSET = 25
X01_TEMPERATURE_LOW_OFFSET = 26
X01_TEMPERATURE_FALLBACK_HIGH_OFFSET = 27
X01_TEMPERATURE_FALLBACK_LOW_OFFSET = 28


def supports_oven_light(model: str, subtype: int) -> bool:
    """Identify the B1 model and subtype with a verified light flag."""
    return model == "711001F5" and subtype == OVEN_LIGHT_SUBTYPE


class MessageB1Base(MessageRequest):
    """B1 message base."""

    def __init__(
        self,
        protocol_version: int,
        message_type: MessageType,
        body_type: ListTypes,
    ) -> None:
        """Initialize B1 message base."""
        super().__init__(
            device_type=DeviceType.B1,
            protocol_version=protocol_version,
            message_type=message_type,
            body_type=body_type,
        )

    @property
    @override
    def _body(self) -> bytearray:
        raise NotImplementedError


class OvenProgramRule(TypedDict):
    """Manufacturer configuration for a manual cooking programme."""

    name: str
    ranges: tuple[tuple[int, int, int], ...]
    temperature_default: int | None
    duration_default: int
    temperature_editable: tuple[str, ...]
    duration_editable: tuple[str, ...]
    preheat: bool


OVEN_PROGRAM_RULES: dict[str, OvenProgramRule] = {
    "5301": {
        "name": "Conventional",
        "ranges": ((30, 99, 1), (100, 250, 5)),
        "temperature_default": 180,
        "duration_default": 3600,
        "temperature_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
            "workEnd",
        ),
        "duration_editable": ("standby", "working", "preheating", "pause"),
        "preheat": True,
    },
    "5401": {
        "name": "Convection",
        "ranges": ((50, 99, 1), (100, 300, 5)),
        "temperature_default": 160,
        "duration_default": 1800,
        "temperature_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
            "workEnd",
        ),
        "duration_editable": ("standby", "working", "pause"),
        "preheat": True,
    },
    "5F00": {
        "name": "Conventional+Fan",
        "ranges": ((50, 99, 1), (100, 250, 5)),
        "temperature_default": 160,
        "duration_default": 600,
        "temperature_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "duration_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "preheat": True,
    },
    "6600": {
        "name": "Radiant Heat",
        "ranges": ((150, 250, 5),),
        "temperature_default": 180,
        "duration_default": 1200,
        "temperature_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "duration_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "preheat": True,
    },
    "6300": {
        "name": "Double Grill + Fan",
        "ranges": ((50, 99, 1), (100, 250, 5)),
        "temperature_default": 180,
        "duration_default": 600,
        "temperature_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "duration_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "preheat": False,
    },
    "6700": {
        "name": "Double Grill",
        "ranges": ((150, 250, 5),),
        "temperature_default": 180,
        "duration_default": 1800,
        "temperature_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
            "workEnd",
        ),
        "duration_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "preheat": True,
    },
    "5700": {
        "name": "Pizza",
        "ranges": ((50, 99, 1), (100, 300, 5)),
        "temperature_default": 180,
        "duration_default": 900,
        "temperature_editable": ("standby", "working", "preheating", "pause"),
        "duration_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "preheat": True,
    },
    "5201": {
        "name": "Bottom Heat",
        "ranges": ((30, 99, 1), (100, 220, 5)),
        "temperature_default": 170,
        "duration_default": 3600,
        "temperature_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "duration_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "preheat": True,
    },
    "A200": {
        "name": "ECO",
        "ranges": ((140, 240, 20),),
        "temperature_default": 140,
        "duration_default": 3600,
        "temperature_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "duration_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "preheat": False,
    },
    "A400": {
        "name": "Defrost",
        "ranges": (),
        "temperature_default": None,
        "duration_default": 3600,
        "temperature_editable": (),
        "duration_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "preheat": False,
    },
    "5800": {
        "name": "Fermentation",
        "ranges": ((30, 45, 1),),
        "temperature_default": 40,
        "duration_default": 3600,
        "temperature_editable": ("standby", "working", "pause"),
        "duration_editable": ("standby", "working", "pause"),
        "preheat": False,
    },
    "5E00": {
        "name": "Keep Warm",
        "ranges": ((60, 100, 1),),
        "temperature_default": 75,
        "duration_default": 3600,
        "temperature_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "duration_editable": (
            "standby",
            "working",
            "preheating",
            "preheatEnd",
            "pause",
        ),
        "preheat": False,
    },
    "5F01": {
        "name": "Air baking",
        "ranges": ((150, 250, 5),),
        "temperature_default": 220,
        "duration_default": 1800,
        "temperature_editable": ("standby", "working", "pause"),
        "duration_editable": ("standby", "working", "pause"),
        "preheat": False,
    },
}
OVEN_RECIPE_NAMES = {
    1169: "Honey glazed pork hock",
    1170: "Panko-Breaded Pork Chops",
    1171: "Jugged Duck Legs",
    1172: "Pork marsala with sautéed spinach and mushroom",
    1173: "Roast chicken",
    1174: "St. louis BBQ rib",
    1175: "Baked Lobster",
    363: "Apple pie",
    1176: "Ciabatta bread",
    1177: "Mixed seafood",
    915: "Roasted lamb leg with mint sauce",
    921: "Roasted duck with orange sauce",
    916: "Roasted lamb leg with beans",
    920: "BBQ pork rib with guava sauce",
    1180: "Duck Terrine",
    1181: "Asparagus Roll",
    675: "Medium cooked roast beef",
    913: "Roasted Salmon with watercress salad and caviar",
    825: "Salt-crusted sea bass",
    538: "Soufflé",
    229: "Chocolate delight",
    919: "Pizza with Tomatoes, Mozzarella and Basil",
    1182: "Bread and Butter Pudding",
    1183: "Peanut butter cookies",
    1184: "Fruit cake",
    912: "Chocolate Lava Cake",
    1185: "Black and white cookies",
    721: "Baked potato with cheese",
    1186: "Tomato tart tartin",
    1187: "French beans with parmesan",
    1381: "Roast sea bass",
    1382: "Roasted chicken",
    1383: "Easy BBQ RIB",
    1384: "Country Bread",
    1385: "French Fries(350g)",
    1386: "French Fries(750g)",
    1387: "Chicken drumsticks(500g)",
    1388: "Chicken drumsticks(1000g)",
    1389: "Chicken Nuggets(200g)",
    1390: "Vegetable Nuggets(180g)",
    1391: "Mozzarella Fries(120g)",
    1392: "Onion Rings thick cut(160g)",
    1393: "Breaded Mushrooms(125g)",
    1394: "Breaded Mushrooms(250g)",
    1380: "Handmade pizza",
    15653: "Steak",
}


def oven_program_rule(code: str) -> OvenProgramRule:
    """Return the configuration for a supported manual programme."""
    if type(code) is not str or code not in OVEN_PROGRAM_RULES:
        raise ValueError("Unsupported oven cooking programme")
    return OVEN_PROGRAM_RULES[code]


def validate_oven_temperature(code: str, temperature: int | None) -> None:
    """Reject temperatures outside the manufacturer range or increment."""
    ranges = oven_program_rule(code)["ranges"]
    if not ranges:
        if temperature is not None:
            raise ValueError("Programme has no adjustable temperature")
        return
    if type(temperature) is not int or not any(
        lo <= temperature <= hi and (temperature - lo) % step == 0
        for lo, hi, step in ranges
    ):
        raise ValueError("Temperature outside manufacturer range or step")


def validate_oven_duration(seconds: int) -> None:
    """Reject durations outside the manufacturer range or increment."""
    if (
        type(seconds) is not int
        or not MIN_OVEN_DURATION <= seconds <= MAX_OVEN_DURATION
        or seconds % SECONDS_PER_MINUTE
    ):
        raise ValueError("Duration must be a whole minute between 1 minute and 9 hours")


def _oven_hms(seconds: int) -> tuple[int, int, int]:
    return seconds // 3600, seconds % 3600 // 60, seconds % 60


class MessageSetOvenPause(MessageB1Base):
    """Request a pause of an active cooking cycle."""

    def __init__(self) -> None:
        """Initialize the request."""
        super().__init__(0, MessageType.set, ListTypes.X02)

    @property
    @override
    def _body(self) -> bytearray:
        return bytearray([0x06] + [0xFF] * 11)


class MessageSetOvenAdjustment(MessageB1Base):
    """Adjust parameters of an active cooking cycle."""

    def __init__(
        self,
        code: str,
        state: str,
        *,
        temperature: int | None = None,
        seconds: int | None = None,
    ) -> None:
        """Initialize the request."""
        rule = oven_program_rule(code)
        if state not in ("working", "preheating", "preheatEnd", "pause"):
            raise ValueError("Not an active cooking state")
        params = []
        if seconds is not None:
            validate_oven_duration(seconds)
            if state not in rule["duration_editable"]:
                raise ValueError("Duration not editable in this state")
            params.append(bytes([1, *_oven_hms(seconds)]))
        if temperature is not None:
            validate_oven_temperature(code, temperature)
            if state not in rule["temperature_editable"]:
                raise ValueError("Temperature not editable in this state")
            params.append(bytes([3, 0]) + temperature.to_bytes(2, "big"))
        if not params:
            raise ValueError("No adjustment requested")
        super().__init__(0, MessageType.set, ListTypes.X03)
        self._data = bytes([1, len(params)]) + b"".join(params)

    @property
    @override
    def _body(self) -> bytearray:
        return bytearray(self._data)


class MessageSetOvenState(MessageB1Base):
    """Cancel a cooking cycle; resume is deliberately not exposed."""

    def __init__(self, action: str) -> None:
        """Initialize the request."""
        if action != "cancel":
            raise ValueError("Unsupported action")
        super().__init__(0, MessageType.set, ListTypes.X02)
        self._value = 2

    @property
    @override
    def _body(self) -> bytearray:
        return bytearray([self._value] + [0xFF] * 11)


class MessageSetOvenLight(MessageB1Base):
    """Set only the cavity light."""

    def __init__(self, value: bool) -> None:
        """Initialize the request."""
        if type(value) is not bool:
            raise TypeError("Oven light requires a boolean")
        super().__init__(
            protocol_version=0,
            message_type=MessageType.set,
            body_type=ListTypes.X02,
        )
        self._value = value

    @property
    @override
    def _body(self) -> bytearray:
        return bytearray([0xFF, 0xFF, int(self._value)] + [0xFF] * 9)


class MessageSetOvenChildLock(MessageB1Base):
    """Set only the child lock."""

    def __init__(self, value: bool) -> None:
        """Initialize the request."""
        if type(value) is not bool:
            raise TypeError("Child lock requires a boolean")
        super().__init__(0, MessageType.set, ListTypes.X02)
        self._value = value

    @property
    @override
    def _body(self) -> bytearray:
        return bytearray([0xFF, int(self._value)] + [0xFF] * 10)


class MessageQueryOvenClock(MessageB1Base):
    """Query the current oven clock."""

    def __init__(self) -> None:
        """Initialize the request."""
        super().__init__(0, MessageType.query, ListTypes.X04)

    @property
    @override
    def _body(self) -> bytearray:
        return bytearray()


OVEN_STATUS = {
    0x01: "standby",
    0x02: "idle",
    0x03: "working",
    0x04: "finished",
    0x05: "delay",
    0x06: "paused",
    0x07: "pause_c",
    0x08: "three",
    0x10: "wait_to_start",
    0x0A: "self_inspection",
    0x0B: "query_version",
    0x0C: "demo",
    0x0E: "after_checking",
}
OVEN_RESULT = {
    0: "ok",
    1: "status_unsupported",
    2: "function_unsupported",
    3: "parameter_out_of_range",
}


def _temperature(data: bytearray) -> int | None:
    raw = int.from_bytes(data, "big")
    return raw if raw not in (0, UNSET_TEMPERATURE) else None


def _seconds(data: bytearray) -> int | None:
    hour, minute, second = data
    if (
        hour == MAX_BYTE_VALUE
        or minute >= SECONDS_PER_MINUTE
        or second >= SECONDS_PER_MINUTE
    ):
        return None
    return hour * SECONDS_PER_HOUR + minute * SECONDS_PER_MINUTE + second


def _preheat(data: bytearray) -> str:
    if data[0] & PREHEAT_FINISHED:
        return "finished"
    return "preheating" if data[0] & PREHEATING else "off"


def _clock(data: bytearray) -> str | None:
    second, minute, hour = data
    if (
        hour >= HOURS_PER_DAY
        or minute >= SECONDS_PER_MINUTE
        or second >= SECONDS_PER_MINUTE
    ):
        return None
    return f"{hour:02d}:{minute:02d}:{second:02d}"


class B1OvenResultBody(MessageBody):
    """Decode an unsuccessful X01 response, without replacing status."""

    def __init__(self, body: bytearray) -> None:
        """Initialize result parser."""
        super().__init__(
            body,
            [
                FunctionParser(
                    "oven_execution_result",
                    1,
                    lambda data: OVEN_RESULT.get(data[0], "unknown"),
                    None,
                )
            ],
        )


class B1OvenClockBody(MessageBody):
    """Read the oven clock without setting it."""

    def __init__(self, body: bytearray) -> None:
        """Initialize clock parser."""
        parsers: list[ValueParser] = []
        if len(body) >= OVEN_CLOCK_MIN_LENGTH:
            parsers = [
                FunctionParser(
                    "oven_clock_source",
                    1,
                    lambda data: {0: "module", 1: "app", 2: "user_defined"}.get(
                        data[0]
                    ),
                    None,
                ),
                FunctionParser("oven_clock", 2, _clock, None, length_in_bytes=3),
            ]
        super().__init__(body, parsers)


class B1OvenStatusBody(MessageBody):
    """Decode 711001F5 subtype 1 X01 status.

    Offsets follow T_0000_B1_10009929_2025011301.lua and captured
    status frames from the MBO7NP30E4-BK oven.
    """

    oven_target_upper: int | None
    oven_target_lower: int | None
    oven_current_upper: int | None
    oven_current_lower: int | None
    oven_remaining_seconds: int | None
    oven_recipe_id: int | None
    oven_program_code: str

    def __init__(self, body: bytearray) -> None:
        """Initialize model-specific status parsers."""
        parsers: list[ValueParser] = []
        if len(body) >= X01_MIN_BODY_LENGTH:
            parsers = [
                BoolParser("door", 32, 1),
                IntParser("status", 31),
                IntParser("mode", 7),
                IntParser("program_variant", 8),
                BoolParser("tank_ejected", 32, 2),
                BoolParser("water_shortage", 32, 3),
                BoolParser("water_change_reminder", 32, 4),
                FunctionParser(
                    "oven_execution_result",
                    1,
                    lambda data: OVEN_RESULT.get(data[0], "unknown"),
                    None,
                ),
                FunctionParser(
                    "oven_work_status", 31, lambda data: OVEN_STATUS.get(data[0]), None
                ),
                FunctionParser(
                    "oven_program_code",
                    7,
                    lambda data: data.hex().upper(),
                    None,
                    length_in_bytes=2,
                ),
                FunctionParser(
                    "oven_recipe_id",
                    2,
                    lambda data: int.from_bytes(data, "big") or None,
                    None,
                    length_in_bytes=3,
                ),
                BoolParser("oven_probe_active", 6, 1),
                FunctionParser("oven_stage_count", 5, lambda data: data[0] >> 4, None),
                IntParser("oven_stage_number", 5, byte_mask=0x0F),
                FunctionParser(
                    "oven_cooking_duration", 9, _seconds, None, length_in_bytes=3
                ),
                FunctionParser(
                    "oven_remaining_seconds", 22, _seconds, None, length_in_bytes=3
                ),
                FunctionParser(
                    "oven_target_upper", 13, _temperature, None, length_in_bytes=2
                ),
                FunctionParser(
                    "oven_target_lower", 15, _temperature, None, length_in_bytes=2
                ),
                FunctionParser(
                    "oven_current_upper", 25, _temperature, None, length_in_bytes=2
                ),
                FunctionParser(
                    "oven_current_lower", 27, _temperature, None, length_in_bytes=2
                ),
                BoolParser("oven_child_lock", 32, 0),
                FunctionParser("oven_preheat", 32, _preheat, None),
                BoolParser("oven_fault", 32, 7),
            ]
        if len(body) >= X01_LIGHT_MIN_BODY_LENGTH:
            parsers.extend(
                [
                    BoolParser("oven_light", 33, 2),
                    BoolParser(
                        "oven_high_temperature_lock", 33, 3, true_value=0, false_value=1
                    ),
                    BoolParser("oven_high_temperature_work", 33, 4),
                    BoolParser("oven_high_temperature", 33, 5),
                    BoolParser("oven_probe_mode", 33, 6),
                ]
            )
        if len(body) >= OVEN_FLAG_MIN_LENGTH:
            parsers.extend(
                [BoolParser("oven_ramadan", 34, 5), BoolParser("oven_long_run", 34, 3)]
            )
        if len(body) >= OVEN_HOT_WIND_MIN_LENGTH:
            parsers.append(BoolParser("oven_hot_wind", 35, 5))
        if len(body) >= OVEN_CONTROLLER_MIN_LENGTH:
            parsers.append(
                FunctionParser(
                    "oven_controller_version",
                    47,
                    lambda data: ".".join(str(x) for x in data),
                    None,
                    length_in_bytes=3,
                )
            )
        if len(body) >= OVEN_OTA_MIN_LENGTH:
            parsers.append(BoolParser("oven_ota", 56, 7))
        super().__init__(body, parsers)
        if len(body) >= X01_MIN_BODY_LENGTH:
            self.target_temperature = (
                self.oven_target_upper
                or self.oven_target_lower
                or (0 if body[13:17] == bytes(4) else None)
            )
            self.current_temperature = (
                self.oven_current_upper or self.oven_current_lower
            )
            self.time_remaining = (
                self.oven_remaining_seconds // SECONDS_PER_MINUTE
                if self.oven_remaining_seconds is not None
                else None
            )
            self.oven_recipe_name = (
                OVEN_RECIPE_NAMES.get(self.oven_recipe_id or 0)
                if self.oven_program_code == "A100"
                else None
            )


class MessageQuery(MessageB1Base):
    """B1 message query."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize B1 message query."""
        super().__init__(
            protocol_version=protocol_version,
            message_type=MessageType.query,
            body_type=ListTypes.X00,
        )

    @property
    @override
    def _body(self) -> bytearray:
        return bytearray([])


class MessageQueryX01(MessageB1Base):
    """B1 message query, X01 body variant.

    Some B1 devices report ``MessageQuery`` (the X00 body) as an
    unsupported protocol and never respond to it at all, leaving the
    device with no working query (the B0 device has this same X00-query
    problem on some models, with X01/X31 fallbacks that work instead).
    This is the equivalent X01 fallback for B1, confirmed against a real
    subtype-zero electric oven to return a response decodable with the
    same byte layout as B0's X01 body (see ``B1Message01Body``).
    """

    def __init__(self, protocol_version: int) -> None:
        """Initialize B1 message query X01."""
        super().__init__(
            protocol_version=protocol_version,
            message_type=MessageType.query,
            body_type=ListTypes.X01,
        )

    @property
    @override
    def _body(self) -> bytearray:
        return bytearray([])


class MessageQueryOvenStatus(MessageQueryX01):
    """Match only the model-specific status query reply, not notifications."""

    @override
    def is_response(self, frame: bytes) -> bool:
        """Return whether the frame is an X01 query reply."""
        return (
            len(frame) > MessageHeaderAA.HEADER_LENGTH + 1
            and frame[0] == ListTypes.AA
            and frame[AA_LENGTH_INDEX] == len(frame) - 1
            and frame[AA_DEVICE_TYPE_INDEX] == DeviceType.B1
            and frame[AA_MESSAGE_TYPE_INDEX] == MessageType.query
            and frame[MessageHeaderAA.HEADER_LENGTH] == ListTypes.X01
            and frame[-1:] == self.checksum(frame[1:-1], MessageChecksum.SUM)
        )


class MessageQueryX31(MessageB1Base):
    """B1 status query for the Lua-defined X31 protocols."""

    def __init__(
        self,
        protocol_version: int,
        *,
        padded: bool = False,
    ) -> None:
        """Initialize an X31 query with the model's required body length."""
        super().__init__(
            protocol_version=protocol_version,
            message_type=MessageType.query,
            body_type=ListTypes.X31,
        )
        self._padded = padded

    @property
    @override
    def _body(self) -> bytearray:
        return bytearray([0x00]) if self._padded else bytearray()


class B1MessageBody(MessageBody):
    """B1 message body."""

    def __init__(self, body: bytearray) -> None:
        """Initialize B1 message body."""
        super().__init__(body)
        self.door = (body[16] & 0x02) > 0
        self.status = body[1]
        self.time_remaining = (0 if body[6] == MAX_BYTE_VALUE else body[6]) * 60 + (
            0 if body[7] == MAX_BYTE_VALUE else body[7]
        )
        self.current_temperature = body[19]
        self.tank_ejected = (body[16] & 0x04) > 0
        self.water_shortage = (body[16] & 0x08) > 0
        self.water_change_reminder = (body[16] & 0x10) > 0


class B1Message01Body(MessageBody):
    """B1 message 01 body.

    Layout confirmed against a real subtype-zero electric oven (model
    711001CJ): identical byte offsets to B0's ``B0Message01Body``, which
    makes sense given the shared appliance-family protocol. The door bit
    is confirmed correct: a physical test that opened the oven door for
    real showed ``door=True`` (open) with no inversion needed - everything
    else (status, time_remaining, temperature, tank/water flags) produced
    sane values matching the device's known idle state. ``mode`` (byte 7)
    and ``target_temperature`` (byte 14) were confirmed the same way: driving
    the appliance by hand with a pause after every action showed both change
    together on a programme switch and independently on a setpoint-only
    change.
    """

    def __init__(self, body: bytearray) -> None:
        """Initialize B1 message 01 body."""
        super().__init__(body)
        if len(body) >= X01_MIN_BODY_LENGTH:
            self.door = (body[X01_FLAGS_OFFSET] & 0x02) > 0
            self.status = body[X01_STATUS_OFFSET]
            self.mode = body[X01_MODE_OFFSET]
            self.program_variant = body[X01_PROGRAM_VARIANT_OFFSET]
            self.target_temperature = body[X01_TARGET_TEMPERATURE_OFFSET]
            self.time_remaining = (
                0
                if body[X01_TIME_REMAINING_HOURS_OFFSET] == MAX_BYTE_VALUE
                else body[X01_TIME_REMAINING_HOURS_OFFSET]
            ) * 60 + (
                0
                if body[X01_TIME_REMAINING_MINUTES_OFFSET] == MAX_BYTE_VALUE
                else body[X01_TIME_REMAINING_MINUTES_OFFSET]
            )
            self.current_temperature = (body[X01_TEMPERATURE_HIGH_OFFSET] << 8) + body[
                X01_TEMPERATURE_LOW_OFFSET
            ]
            if self.current_temperature == 0:
                self.current_temperature = (
                    body[X01_TEMPERATURE_FALLBACK_HIGH_OFFSET] << 8
                ) + body[X01_TEMPERATURE_FALLBACK_LOW_OFFSET]
            self.tank_ejected = (body[X01_FLAGS_OFFSET] & 0x04) > 0
            self.water_shortage = (body[X01_FLAGS_OFFSET] & 0x08) > 0
            self.water_change_reminder = (body[X01_FLAGS_OFFSET] & 0x10) > 0


class B1Message31Body(MessageBody):
    """Decode X31 layouts documented in the existing B1 Lua files."""

    def __init__(self, body: bytearray, *, subtype5: bool = False) -> None:
        """Decode the model-specific temperature layout and common mode."""
        super().__init__(body)
        if len(body) < X31_MIN_BODY_LENGTH:
            return
        self.status = body[1]
        self.mode = body[X31_MODE_OFFSET]
        self.door = (body[16] & 0x02) > 0
        self.time_remaining = (0 if body[6] == MAX_BYTE_VALUE else body[6]) * 60 + (
            0 if body[7] == MAX_BYTE_VALUE else body[7]
        )
        if subtype5:
            self.current_temperature: int | None = (
                body[X31_TEMPERATURE_HIGH_OFFSET] << 8
            ) + body[X31_TEMPERATURE_LOW_OFFSET]
            self.target_temperature = (
                body[X31_TARGET_TEMPERATURE_HIGH_OFFSET] << 8
            ) + body[X31_TARGET_TEMPERATURE_LOW_OFFSET]
        else:
            self.current_temperature = None
            for offset in (
                X31_TEMPERATURE_LOW_OFFSET,
                X31_TEMPERATURE_UNDERSIDE_OFFSET,
            ):
                if 0 < body[offset] < MAX_BYTE_VALUE:
                    self.current_temperature = body[offset]
            if body[X31_TARGET_TEMPERATURE_LOW_OFFSET] != MAX_BYTE_VALUE:
                self.target_temperature = body[X31_TARGET_TEMPERATURE_LOW_OFFSET]
            self.tank_ejected = (body[16] & 0x04) > 0
            self.water_shortage = (body[16] & 0x08) > 0
            self.water_change_reminder = (body[16] & 0x10) > 0


class MessageB1Response(MessageResponse):
    """B1 message response."""

    def __init__(
        self,
        message: bytes,
        *,
        model: str = "",
        subtype: int = 0,
    ) -> None:
        """Initialize B1 message response."""
        super().__init__(bytearray(message))
        if self.message_type in [MessageType.notify1, MessageType.query]:
            if self.body_type == ListTypes.X01:
                if (
                    supports_oven_light(model, subtype)
                    and len(super().body) >= OVEN_RESULT_MIN_LENGTH
                    and super().body[1] != 0
                ):
                    self.set_body(B1OvenResultBody(super().body))
                    self.set_attr()
                    return
                self.set_body(
                    B1OvenStatusBody(super().body)
                    if supports_oven_light(model, subtype)
                    else B1Message01Body(super().body),
                )
            elif self.body_type == ListTypes.X31 and (
                model == "0TVN50R6" or subtype == X31_SUBTYPE
            ):
                self.set_body(
                    B1Message31Body(
                        super().body,
                        subtype5=subtype == X31_SUBTYPE and model != "0TVN50R6",
                    ),
                )
            elif (
                supports_oven_light(model, subtype) and self.body_type == ListTypes.X04
            ):
                self.set_body(B1OvenClockBody(super().body))
            elif not supports_oven_light(model, subtype) or (
                self.body_type == ListTypes.X00
                and len(super().body) >= X00_MIN_BODY_LENGTH
            ):
                self.set_body(B1MessageBody(super().body))
        self.set_attr()

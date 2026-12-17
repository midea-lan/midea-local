"""Midea local CC message."""

from enum import IntEnum

from midealocal.base_classes.climate import MideaFanMode
from midealocal.const import DeviceType
from midealocal.crc8 import calculate
from midealocal.message import (
    BoolParser,
    FloatParser,
    FunctionParser,
    IntParser,
    ListTypes,
    MessageBody,
    MessageBodyError,
    MessageRequest,
    MessageResponse,
    MessageType,
)

# body[1] format byte that flags the newer VRF panel (171PNL01 / 171PANEL) layout
FE_FORMAT_BYTE = 0xFE
# plausibility upper bound (Celsius) for a decoded 0xFE indoor temperature
MAX_VALID_INDOOR_TEMP = 60
# vertical louver angle value meaning "auto / oscillating"
FE_SWING_AUTO = 0x06
# louver angle used when a louver stops swinging and no fixed angle is known
FE_SWING_DEFAULT_ANGLE = 0x03


class CCHeatStatus(IntEnum):
    """CC Heat Status."""

    X10 = 1
    X20 = 2


class CCFanSpeed7Level(MideaFanMode):
    """CC legacy 7-level fan speed bitmask."""

    LEVEL_1 = 0x01
    LEVEL_2 = 0x02
    LEVEL_3 = 0x04
    LEVEL_4 = 0x08
    LEVEL_5 = 0x10
    LEVEL_6 = 0x20
    LEVEL_7 = 0x40
    AUTO = 0x80


class CCFanSpeed3Level(MideaFanMode):
    """CC legacy 3-level fan speed bitmask."""

    LOW = 0x01
    MEDIUM = 0x08
    HIGH = 0x40
    AUTO = 0x80


class CCFanSpeedFE(MideaFanMode):
    """CC 0xFE VRF panel fan speed (1-7, not a bitmask)."""

    LEVEL_1 = 0x01
    LEVEL_2 = 0x02
    LEVEL_3 = 0x03
    LEVEL_4 = 0x04
    LEVEL_5 = 0x05
    LEVEL_6 = 0x06
    LEVEL_7 = 0x07
    AUTO = 0x08


class MessageCCBase(MessageRequest):
    """CC message base."""

    def __init__(
        self,
        protocol_version: int,
        message_type: MessageType,
        body_type: ListTypes,
    ) -> None:
        """Initialize CC message base."""
        super().__init__(
            device_type=DeviceType.CC,
            protocol_version=protocol_version,
            message_type=message_type,
            body_type=body_type,
        )

    @property
    def _body(self) -> bytearray:
        raise NotImplementedError


class MessageQuery(MessageCCBase):
    """CC message query."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize CC message query."""
        super().__init__(
            protocol_version=protocol_version,
            message_type=MessageType.query,
            body_type=ListTypes.X01,
        )

    @property
    def _body(self) -> bytearray:
        return bytearray([0x00] * 23)


class MessageSet(MessageCCBase):
    """CC message set."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize CC message set."""
        super().__init__(
            protocol_version=protocol_version,
            message_type=MessageType.set,
            body_type=ListTypes.C3,
        )
        self.power = False
        self.mode = 4
        self.fan_speed = 0x80
        self.target_temperature: float = 26
        self.eco_mode = False
        self.sleep_mode = False
        self.night_light = False
        self.ventilation = False
        self.aux_heat_status = 0
        self.auto_aux_heat_running = False
        self.swing = False

    @property
    def _body(self) -> bytearray:
        # Byte1, Power Mode
        power = 0x80 if self.power else 0
        mode = 1 << (self.mode - 1)
        # Byte2 fan_speed
        fan_speed = self.fan_speed
        # Byte3 Integer of target_temperature
        temperature_integer = int(self.target_temperature) & 0xFF
        # Byte6 eco_mode ventilation aux_heating
        eco_mode = 0x01 if self.eco_mode else 0
        if self.aux_heat_status == CCHeatStatus.X10:
            aux_heating = 0x10
        elif self.aux_heat_status == CCHeatStatus.X20:
            aux_heating = 0x20
        else:
            aux_heating = 0
        swing = 0x04 if self.swing else 0
        ventilation = 0x08 if self.ventilation else 0
        # Byte8 sleep_mode night_light
        sleep_mode = 0x10 if self.sleep_mode else 0
        night_light = 0x08 if self.night_light else 0
        # Byte11 Dot of target_temperature
        temperature_dot = (
            int((self.target_temperature - temperature_integer) * 10) & 0xFF
        )
        return bytearray(
            [
                power | mode,
                fan_speed,
                temperature_integer,
                # timer
                0x00,
                0x00,
                eco_mode | ventilation | swing | aux_heating,
                # non-stepless fan speed
                0xFF,
                sleep_mode | night_light,
                0x00,
                0x00,
                temperature_dot,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
            ],
        )


class CCControlId(IntEnum):
    """Control ids for the 0xFE VRF panel key-value control protocol."""

    POWER = 0x0000
    TARGET_TEMPERATURE = 0x0003
    MODE = 0x0012
    FAN_SPEED = 0x0015
    SWING = 0x001C
    HORZ_SWING = 0x001E
    ECO = 0x0028
    SLEEP = 0x002C


class MessageFEControl(MessageRequest):
    """CC control message for 0xFE VRF panel controllers.

    These devices ignore the legacy C3 ``MessageSet`` command and instead use a
    key-value (TLV) control frame: for every control a 2-byte big-endian id, a
    1-byte length, the value bytes and a 0xFF separator, followed by an
    incrementing message id and a CRC8. The frame layout was reverse-engineered
    by the msmart-ng project (https://github.com/mill1000/midea-ac-py, MIT).
    """

    _message_id = 0

    def __init__(
        self,
        protocol_version: int,
        controls: list[tuple[CCControlId, int]],
    ) -> None:
        """Initialize CC 0xFE control message."""
        super().__init__(
            device_type=DeviceType.CC,
            protocol_version=protocol_version,
            message_type=MessageType.set,
            body_type=ListTypes.X01,
        )
        self._controls = controls

    def _next_message_id(self) -> int:
        MessageFEControl._message_id = (MessageFEControl._message_id + 1) & 0xFF
        return MessageFEControl._message_id

    @property
    def body(self) -> bytearray:
        """Build the full control frame body (no body_type prefix)."""
        payload = bytearray()
        for control_id, value in self._controls:
            payload += int(control_id).to_bytes(2, "big")
            payload.append(1)
            payload.append(value & 0xFF)
            payload.append(0xFF)
        payload.append(self._next_message_id())
        payload.append(calculate(payload))
        return payload

    @property
    def _body(self) -> bytearray:
        return bytearray()


# 0xFE-format operational_mode (body[31]) -> internal mode index used by the
# legacy decoder / HA climate (1=fan_only, 2=dry, 3=heat, 4=cool, 5=auto).
FE_MODE_TO_INDEX = {0x01: 1, 0x06: 2, 0x03: 3, 0x02: 4, 0x05: 5}

# internal mode index -> 0xFE operational_mode value (inverse of FE_MODE_TO_INDEX)
INDEX_TO_FE_MODE = {1: 0x01, 2: 0x06, 3: 0x03, 4: 0x02, 5: 0x05}


def _nonzero(name: str, byte: int) -> FunctionParser[bool]:
    """Parse a flag byte where any nonzero value means True."""
    return FunctionParser(name, byte, lambda data: bool(data[0]), False)


def _fe_indoor_temperature(data: bytearray) -> float | None:
    """Decode the 16-bit big-endian 0.1 degree indoor temperature, if plausible."""
    indoor = (data[0] << 8 | data[1]) / 10
    return indoor if 0 < indoor < MAX_VALID_INDOOR_TEMP else None


# 0xFE louver fields (lua status idx 27-30): angles are 1-5 fixed, 0x06 auto
FE_LOUVER_ANGLE_PARSERS = (
    IntParser("vertical_swing_angle", 41),
    IntParser("horizontal_swing_angle", 43),
)
# 0xFE louver support flags: any nonzero byte means the louver is present
FE_LOUVER_CAPABILITY_PARSERS = (
    _nonzero("swing_vertical_angle", 40),
    _nonzero("swing_horizontal_angle", 42),
)


# shortest status bodies holding every field each layout decodes
LEGACY_BODY_MIN_LENGTH = 21
FE_BODY_MIN_LENGTH = 61


def _check_length(body: bytearray, min_length: int) -> None:
    """Reject a truncated status body instead of decoding parser defaults."""
    if len(body) < min_length:
        msg = f"CC status body too short: {len(body)} < {min_length} bytes"
        raise MessageBodyError(msg)


def is_fe_body(body: bytearray) -> bool:
    """Return True for a 0xFE VRF panel status payload."""
    # Newer VRF panel controllers (e.g. 171PNL01 / 171PANEL) answer the X01
    # query with a different payload layout, flagged by the 0xFE format byte
    # at body[1]. The legacy layout decodes those bytes incorrectly
    # (indoor_temperature becomes -20, mode is stuck on auto, power is always
    # on). The 0xFE byte positions were reverse-engineered by the msmart-ng
    # project (https://github.com/mill1000/midea-ac-py, MIT).
    return len(body) > 1 and body[1] == FE_FORMAT_BYTE


class _CCStatusFields:
    """Status fields set by both CC body layouts (declared for type checkers)."""

    is_fe_format: bool
    power: bool
    mode: int
    fan_speed: int
    target_temperature: float
    indoor_temperature: float | None
    eco_mode: bool
    sleep_mode: bool
    night_light: bool
    ventilation: bool
    aux_heat_status: int
    auto_aux_heat_running: bool
    fan_speed_level: bool
    temperature_precision: float
    swing: bool
    temp_fahrenheit: bool


class CCLegacyMessageBody(MessageBody, _CCStatusFields):
    """CC status body in the original (pre-0xFE) layout."""

    def __init__(self, body: bytearray) -> None:
        """Initialize CC legacy message body."""
        _check_length(body, LEGACY_BODY_MIN_LENGTH)
        super().__init__(
            body,
            parser_list=[
                BoolParser("power", 1, bit=7),
                # the mode is the position of the highest bit set in body[1] & 0x1F
                IntParser(
                    "mode",
                    1,
                    byte_mask=0x1F,
                    transform_func=lambda value: value.bit_length(),
                ),
                IntParser("fan_speed", 2),
                FunctionParser(
                    "target_temperature",
                    3,
                    lambda data: data[0] + data[16] / 10,
                    0.0,
                    length_in_bytes=17,
                ),
                FloatParser(
                    "indoor_temperature",
                    4,
                    transform_func=lambda value: (value - 40) / 2,
                ),
                BoolParser("eco_mode", 13, bit=0),
                BoolParser("auto_aux_heat_running", 13, bit=1),
                BoolParser("swing", 13, bit=2),
                BoolParser("ventilation", 13, bit=3),
                BoolParser("fan_speed_level", 13, bit=6),
                BoolParser("night_light", 14, bit=3),
                BoolParser("sleep_mode", 14, bit=4),
                IntParser(
                    "aux_heat_status",
                    14,
                    byte_mask=0x60,
                    transform_func=lambda value: value >> 5,
                ),
                FloatParser(
                    "temperature_precision",
                    14,
                    byte_mask=0x80,
                    transform_func=lambda value: 1 if value else 0.5,
                ),
                BoolParser("temp_fahrenheit", 20, bit=7),
            ],
        )
        self.is_fe_format = False


class CCFEMessageBody(MessageBody, _CCStatusFields):
    """CC status body in the 0xFE VRF panel layout (171PNL01 / 171PANEL)."""

    vertical_swing_angle: int
    horizontal_swing_angle: int
    capabilities: dict[str, bool]

    def __init__(self, body: bytearray) -> None:
        """Initialize CC 0xFE message body."""
        _check_length(body, FE_BODY_MIN_LENGTH)
        super().__init__(
            body,
            parser_list=[
                _nonzero("power", 8),
                FloatParser(
                    "target_temperature",
                    11,
                    transform_func=lambda value: value / 2 - 40,
                ),
                FunctionParser(
                    "indoor_temperature",
                    12,
                    _fe_indoor_temperature,
                    None,
                    length_in_bytes=2,
                ),
                _nonzero("temp_fahrenheit", 21),
                FunctionParser(
                    "mode",
                    31,
                    lambda data: FE_MODE_TO_INDEX.get(data[0], 5),
                    5,
                ),
                # fan speed is reported as 1-7 (+8=auto), mapped to names by the device
                IntParser("fan_speed", 34),
                # vertical louver angle: 0x06 == auto (oscillating)
                FunctionParser(
                    "swing",
                    41,
                    lambda data: data[0] == FE_SWING_AUTO,
                    False,
                ),
                *FE_LOUVER_ANGLE_PARSERS,
                _nonzero("eco_mode", 56),
                _nonzero("sleep_mode", 60),
            ],
        )
        self.is_fe_format = True
        self.capabilities = {
            flag_parser.name: flag_parser.get_value(body)
            for flag_parser in FE_LOUVER_CAPABILITY_PARSERS
        }
        # attributes not present in the 0xFE payload -> safe defaults
        self.night_light = False
        self.ventilation = False
        self.aux_heat_status = 0
        self.auto_aux_heat_running = False
        self.fan_speed_level = False
        self.temperature_precision = 0.5


class MessageCCResponse(MessageResponse):
    """CC message response."""

    def __init__(self, message: bytes) -> None:
        """Initialize CC message response."""
        super().__init__(bytearray(message))
        if (
            (self.message_type == MessageType.query and self.body_type == ListTypes.X01)
            or (
                self.message_type in [MessageType.notify1, MessageType.notify2]
                and self.body_type == ListTypes.X01
            )
            or (self.message_type == MessageType.set and self.body_type == ListTypes.C3)
        ):
            body = super().body
            self.set_body(
                CCFEMessageBody(body)
                if is_fe_body(body)
                else CCLegacyMessageBody(body),
            )
        self.set_attr()

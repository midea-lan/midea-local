"""Test cc message."""

import hashlib

import pytest

from midealocal.const import ProtocolVersion
from midealocal.crc8 import calculate
from midealocal.devices.cc.message import (
    FE_MODE_TO_INDEX,
    MAX_VALID_INDOOR_TEMP,
    CCControlId,
    CCFEMessageBody,
    CCLegacyMessageBody,
    MessageCCBase,
    MessageCCResponse,
    MessageFEControl,
    MessageQuery,
    MessageSet,
)
from midealocal.message import ListTypes, MessageBodyError, MessageType


class TestCCMessageBase:
    """Test CC message base."""

    def test_body_not_implemented(self) -> None:
        """Test body not implemented."""
        msg = MessageCCBase(
            protocol_version=ProtocolVersion.V1,
            message_type=MessageType.query,
            body_type=ListTypes.X01,
        )
        with pytest.raises(NotImplementedError):
            _ = msg.body


class TestCCMessageQuery:
    """Test CC message query."""

    def test_query_body(self) -> None:
        """Test query body (body_type byte followed by 23 zero bytes)."""
        msg = MessageQuery(protocol_version=ProtocolVersion.V3)
        assert msg.body == bytearray([0x01]) + bytearray([0x00] * 23)


def _sample_bodies(length: int, count: int = 500) -> list[bytearray]:
    """Deterministic pseudo-random bodies covering every byte value."""
    bodies = []
    for i in range(count):
        data = b"".join(
            hashlib.sha256(f"{i}-{block}".encode()).digest() for block in range(3)
        )
        bodies.append(bytearray(data[:length]))
    return bodies


def _legacy_reference(body: bytearray) -> dict[str, object]:
    """Legacy decoding as it was written before the BodyParser migration."""
    mode: float = body[1] & 0x1F
    mode_index = 0
    while mode >= 1:
        mode /= 2
        mode_index += 1
    return {
        "power": (body[1] & 0x80) > 0,
        "mode": mode_index,
        "fan_speed": body[2],
        "target_temperature": body[3] + body[19] / 10,
        "indoor_temperature": (body[4] - 40) / 2,
        "eco_mode": (body[13] & 0x01) > 0,
        "sleep_mode": (body[14] & 0x10) > 0,
        "night_light": (body[14] & 0x08) > 0,
        "ventilation": (body[13] & 0x08) > 0,
        "aux_heat_status": (body[14] & 0x60) >> 5,
        "auto_aux_heat_running": (body[13] & 0x02) > 0,
        "fan_speed_level": (body[13] & 0x40) > 0,
        "temperature_precision": 1 if (body[14] & 0x80) > 0 else 0.5,
        "swing": (body[13] & 0x04) > 0,
        "temp_fahrenheit": (body[20] & 0x80) > 0,
    }


def _fe_reference(body: bytearray) -> dict[str, object]:
    """0xFE decoding as it was written before the BodyParser migration."""
    indoor = (body[12] << 8 | body[13]) / 10
    return {
        "power": bool(body[8]),
        "target_temperature": (body[11] / 2) - 40,
        "indoor_temperature": indoor if 0 < indoor < MAX_VALID_INDOOR_TEMP else None,
        "mode": FE_MODE_TO_INDEX.get(body[31], 5),
        "fan_speed": body[34],
        "eco_mode": bool(body[56]),
        "sleep_mode": bool(body[60]),
        "swing": body[41] == 0x06,
        "vertical_swing_angle": body[41],
        "horizontal_swing_angle": body[43],
        "capabilities": {
            "swing_vertical_angle": bool(body[40]),
            "swing_horizontal_angle": bool(body[42]),
        },
        "temp_fahrenheit": bool(body[21]),
        "night_light": False,
        "ventilation": False,
        "aux_heat_status": 0,
        "auto_aux_heat_running": False,
        "fan_speed_level": False,
        "temperature_precision": 0.5,
    }


class TestCCLegacyMessageBody:
    """Test CC legacy status body."""

    def test_legacy_body(self) -> None:
        """Legacy (non-0xFE) payloads keep the original decoding."""
        body = bytearray(21)
        body[1] = 0x80 | 0x04  # power on, mode bit2
        body[3] = 24  # target temperature integer
        body[4] = 90  # indoor temperature -> (90 - 40) / 2 = 25
        message = CCLegacyMessageBody(body)
        assert message.is_fe_format is False
        assert message.power is True
        assert message.mode == 3
        assert message.indoor_temperature == 25.0

    def test_matches_previous_decoding(self) -> None:
        """Every field decodes as before for random payloads."""
        for body in _sample_bodies(21):
            # body[1] must not be the 0xFE format byte to be a legacy payload
            body[1] &= 0x9F
            message = CCLegacyMessageBody(body)
            for name, value in _legacy_reference(body).items():
                assert getattr(message, name) == value, (name, body.hex())


class TestCCFEMessageBody:
    """Test CC 0xFE VRF panel status body."""

    def test_fe_body(self) -> None:
        """0xFE VRF panel payloads use the new decoding."""
        body = bytearray(90)
        body[0] = 0x01
        body[1] = 0xFE  # format byte -> 0xFE path
        body[8] = 1  # power on
        body[11] = 128  # target temperature -> 128 / 2 - 40 = 24.0
        body[12] = 0
        body[13] = 235  # indoor temperature -> 235 / 10 = 23.5
        body[21] = 0  # celsius
        body[31] = 0x02  # operational mode COOL -> index 4
        body[34] = 5  # fan speed level 5
        body[41] = 0x06  # vertical louver auto -> swing on
        body[56] = 1  # eco on
        body[60] = 1  # sleep on
        message = CCFEMessageBody(body)
        assert message.is_fe_format is True
        assert message.power is True
        assert message.target_temperature == 24.0
        assert message.indoor_temperature == 23.5
        assert message.mode == 4
        assert message.fan_speed == 5
        assert message.swing is True
        assert message.eco_mode is True
        assert message.sleep_mode is True
        assert message.temp_fahrenheit is False

    def test_fe_body_invalid_indoor_temperature(self) -> None:
        """A zero (no-reading) indoor temperature is reported as None."""
        body = bytearray(90)
        body[1] = 0xFE
        body[12] = 0
        body[13] = 0  # no reading (device off) -> None rather than 0.0
        message = CCFEMessageBody(body)
        assert message.indoor_temperature is None

    def test_matches_previous_decoding(self) -> None:
        """Every field decodes as before for random payloads."""
        for index, body in enumerate(_sample_bodies(90)):
            body[1] = 0xFE
            # include plausible indoor temperatures, not only out-of-range ones
            body[12] = (0, 1, body[12])[index % 3]
            message = CCFEMessageBody(body)
            for name, value in _fe_reference(body).items():
                assert getattr(message, name) == value, (name, body.hex())


@pytest.mark.parametrize(
    ("body_class", "body"),
    [
        (CCLegacyMessageBody, bytearray([0x01, 0x84]) + bytearray(18)),
        (CCFEMessageBody, bytearray([0x01, 0xFE]) + bytearray(58)),
    ],
    ids=["legacy", "fe"],
)
def test_truncated_body_rejected(body_class: type, body: bytearray) -> None:
    """A status body too short for its layout is rejected, not defaulted."""
    with pytest.raises(MessageBodyError, match="too short"):
        body_class(body)


class TestCCMessageResponseBody:
    """Test the status body chosen by MessageCCResponse."""

    @pytest.mark.parametrize(
        ("format_byte", "body_class"),
        [(0xFE, CCFEMessageBody), (0x84, CCLegacyMessageBody)],
        ids=["fe", "legacy"],
    )
    def test_body_class(self, format_byte: int, body_class: type) -> None:
        """The 0xFE format byte selects the 0xFE body, anything else legacy."""
        body = bytearray(90)
        body[0] = ListTypes.X01
        body[1] = format_byte
        message = MessageCCResponse(_build_response(MessageType.query, body))
        assert isinstance(message._body, body_class)
        assert getattr(message, "is_fe_format") is (format_byte == 0xFE)  # noqa: B009


class TestCCMessageSet:
    """Test CC message set body."""

    def test_default_body(self) -> None:
        """Default set body encodes power off, mode 4 and 26 degrees."""
        msg = MessageSet(protocol_version=ProtocolVersion.V1)
        body = msg.body
        assert body[0] == 0xC3  # body_type
        assert body[1] == 0x08  # power off, mode 4 -> 1 << 3
        assert body[2] == 0x80  # fan speed auto
        assert body[3] == 26  # temperature integer
        assert body[6] == 0x00  # eco/ventilation/swing/aux all off
        assert body[7] == 0xFF  # non-stepless fan speed
        assert body[8] == 0x00  # sleep/night light off
        assert body[11] == 0  # temperature dot

    def test_full_body(self) -> None:
        """All flags set are encoded into the expected bytes."""
        msg = MessageSet(protocol_version=ProtocolVersion.V1)
        msg.power = True
        msg.mode = 1
        msg.fan_speed = 0x40
        msg.target_temperature = 24.5
        msg.eco_mode = True
        msg.ventilation = True
        msg.swing = True
        msg.aux_heat_status = 1
        msg.sleep_mode = True
        msg.night_light = True
        body = msg.body
        assert body[1] == 0x80 | 0x01  # power on, mode 1
        assert body[2] == 0x40
        assert body[3] == 24
        assert body[6] == 0x01 | 0x08 | 0x04 | 0x10  # eco|vent|swing|aux x10
        assert body[8] == 0x10 | 0x08  # sleep|night light
        assert body[11] == 5  # 0.5 degree dot

    def test_aux_heat_status_x20(self) -> None:
        """Aux heat status 2 is encoded as 0x20."""
        msg = MessageSet(protocol_version=ProtocolVersion.V1)
        msg.aux_heat_status = 2
        assert msg.body[6] == 0x20


class TestMessageFEControl:
    """Test CC 0xFE key-value control frame."""

    def test_power_control_body(self) -> None:
        """A single power control builds the expected TLV frame."""
        MessageFEControl._message_id = 0
        msg = MessageFEControl(
            protocol_version=ProtocolVersion.V3,
            controls=[(CCControlId.POWER, 1)],
        )
        payload = bytearray([0x00, 0x00, 0x01, 0x01, 0xFF, 0x01])
        payload.append(calculate(payload))
        assert msg.body == payload

    def test_multi_control_body(self) -> None:
        """Power + mode controls are concatenated in order."""
        MessageFEControl._message_id = 0
        msg = MessageFEControl(
            protocol_version=ProtocolVersion.V3,
            controls=[(CCControlId.POWER, 1), (CCControlId.MODE, 0x03)],
        )
        payload = bytearray(
            [0x00, 0x00, 0x01, 0x01, 0xFF, 0x00, 0x12, 0x01, 0x03, 0xFF, 0x01],
        )
        payload.append(calculate(payload))
        assert msg.body == payload

    def test_private_body_is_empty(self) -> None:
        """The unused _body property stays empty (body is fully overridden)."""
        msg = MessageFEControl(
            protocol_version=ProtocolVersion.V3,
            controls=[(CCControlId.POWER, 1)],
        )
        assert msg._body == bytearray()


def _build_response(message_type: MessageType, body: bytearray) -> bytes:
    """Build a full CC response message."""
    header = bytearray([0xAA, 0x00, 0xCC, 0x00, 0x00, 0x00, 0x00, 0x00])
    header += bytearray([ProtocolVersion.V1, message_type])
    return bytes(header + body + bytearray([0x00]))


class TestMessageCCResponse:
    """Test CC message response parsing."""

    def _legacy_body(self, body_type: int) -> bytearray:
        body = bytearray(22)
        body[0] = body_type
        body[1] = 0x81  # power on, mode 1
        body[4] = 90  # indoor temperature 25.0
        return body

    def test_query_x01_parsed(self) -> None:
        """Query responses with body type X01 are decoded."""
        response = MessageCCResponse(
            _build_response(MessageType.query, self._legacy_body(0x01)),
        )
        assert getattr(response, "power", None) is True
        assert getattr(response, "indoor_temperature", None) == 25.0

    def test_notify1_x01_parsed(self) -> None:
        """Notify1 responses with body type X01 are decoded."""
        response = MessageCCResponse(
            _build_response(MessageType.notify1, self._legacy_body(0x01)),
        )
        assert getattr(response, "power", None) is True

    def test_notify2_x01_parsed(self) -> None:
        """Notify2 responses with body type X01 are decoded."""
        response = MessageCCResponse(
            _build_response(MessageType.notify2, self._legacy_body(0x01)),
        )
        assert getattr(response, "power", None) is True

    def test_set_c3_parsed(self) -> None:
        """Set responses with body type C3 are decoded."""
        response = MessageCCResponse(
            _build_response(MessageType.set, self._legacy_body(0xC3)),
        )
        assert getattr(response, "power", None) is True

    def test_set_x01_not_parsed(self) -> None:
        """Set responses with body type X01 are left undecoded."""
        response = MessageCCResponse(
            _build_response(MessageType.set, self._legacy_body(0x01)),
        )
        assert getattr(response, "power", None) is None

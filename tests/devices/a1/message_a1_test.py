# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Test a1 message."""

import pytest

from midealocal.const import ProtocolVersion
from midealocal.devices.a1.message import (
    MessageA1Base,
    MessageA1Response,
    MessageNewProtocolQuery,
    MessageNewProtocolSet,
    MessageQuery,
    MessageSet,
    NewProtocolTags,
)
from midealocal.message import ListTypes, MessageType


class TestMessageA1Base:
    """Test A1 Message Base."""

    def test_message_id_increment(self) -> None:
        """Test message Id Increment."""
        msg = MessageA1Base(
            protocol_version=ProtocolVersion.V1,
            message_type=MessageType.query,
            body_type=ListTypes.X01,
        )
        msg2 = MessageA1Base(
            protocol_version=ProtocolVersion.V1,
            message_type=MessageType.query,
            body_type=ListTypes.X01,
        )
        assert msg2._message_id == msg._message_id + 1
        # test reset
        for _ in range(100 - msg2._message_id):
            msg = MessageA1Base(
                protocol_version=ProtocolVersion.V1,
                message_type=MessageType.query,
                body_type=ListTypes.X01,
            )
        assert msg._message_id == 1

    def test_body_not_implemented(self) -> None:
        """Test body not implemented."""
        msg = MessageA1Base(
            protocol_version=ProtocolVersion.V1,
            message_type=MessageType.query,
            body_type=ListTypes.X01,
        )
        with pytest.raises(NotImplementedError):
            _ = msg.body


class TestMessageQuery:
    """Test Message Query."""

    def test_query_body(self) -> None:
        """Test query body."""
        query = MessageQuery(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray(
            [
                0x41,
                0x81,
                0x00,
                0xFF,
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
                0x00,
                0x00,
                0x00,
                0x00,
            ],
        )
        assert query.body[:-2] == expected_body


class TestMessageNewProtocolQuery:
    """Test Message New Protocol Query."""

    def test_new_protocol_query_body(self) -> None:
        """Test new protocol query body."""
        query = MessageNewProtocolQuery(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray(
            [0xB1, 1, NewProtocolTags.light & 0xFF, NewProtocolTags.light >> 8],
        )
        assert query.body[:-2] == expected_body


class TestMessageSet:
    """Test Message Set."""

    def test_filter_reset_flag(self) -> None:
        """Test the filter reset bit is sent only when requested."""
        msg_set = MessageSet(protocol_version=ProtocolVersion.V1)
        msg_set.anion = True
        msg_set.pump = True
        msg_set.pump_enable = True

        normal_body = msg_set._body
        msg_set.filter_reset = True
        reset_body = msg_set._body

        assert normal_body[8] == 0x58
        assert reset_body[8] == 0xD8
        assert reset_body[:8] == normal_body[:8]
        assert reset_body[9:] == normal_body[9:]

    def test_set_body(self) -> None:
        """Test set body."""
        msg_set = MessageSet(protocol_version=ProtocolVersion.V1)
        msg_set.anion = True
        msg_set.pump = True
        msg_set.pump_enable = True

        expected_body = bytearray([msg_set.body_type]) + bytearray(
            [
                msg_set.power | msg_set.prompt_tone | 0x02,
                msg_set.mode,
                msg_set.fan_speed,
                0x00,
                0x00,
                0x00,
                msg_set.target_humidity,
                msg_set.child_lock,
                0x58,
                msg_set.swing,
                0x00,
                0x00,
                msg_set.water_level_set,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
            ],
        )
        assert msg_set.body[:-2] == expected_body


class TestMessageNewProtocolSet:
    """Test Message New Protocol Set."""

    def test_new_protocol_set_body(self) -> None:
        """Test new protocol set body."""
        msg_set = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        msg_set.light = True
        expected_body = bytearray(b"\xb0\x01[\x00\x01\x01")
        assert msg_set.body[:-2] == expected_body

    def test_new_protocol_set_body_without_light(self) -> None:
        """Test new protocol set body with no param to send."""
        msg_set = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        assert msg_set.body[:-2] == bytearray(b"\xb0\x00")


class TestMessageA1Response:
    """Test Message A1 Response."""

    def test_a1_general_response(self) -> None:
        """Test general response."""
        header = bytearray(
            [
                0xAA,
                0x00,
                0xA1,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x01,
                0x03,
            ],
        )
        body = bytearray(21)
        body[1] = 0b00000001  # Power on (1)
        body[2] = 0b00000010  # Mode (2)
        body[3] = 0b00000100  # Fan speed (4)
        body[7] = 40  # Target humidity (40)
        body[8] = 0b10000000  # Child lock on (128)
        body[9] = 0b01011000  # Anion on (64), pump enabled (16), pump on (8)
        body[10] = 0b00111111  # Tank (63)
        body[15] = 50  # Water level set (50)
        body[16] = 45  # Current humidity (45)
        body[17] = 100  # Current temperature (75 degrees C, since (100 - 50) / 2 = 25)
        body[19] = 0b00100000  # Swing on (32)
        response = MessageA1Response(header + body)
        assert hasattr(response, "power")
        assert hasattr(response, "mode")
        assert response.mode == 2
        assert hasattr(response, "fan_speed")
        assert response.fan_speed == 1
        assert hasattr(response, "target_humidity")
        assert response.target_humidity == 40
        assert hasattr(response, "child_lock")
        assert hasattr(response, "anion")
        assert hasattr(response, "pump")
        assert hasattr(response, "pump_enable")
        assert hasattr(response, "tank")
        assert response.tank == 63
        assert hasattr(response, "water_level_set")
        assert response.water_level_set == 50
        assert hasattr(response, "current_humidity")
        assert response.current_humidity == 45
        assert hasattr(response, "current_temperature")
        assert response.current_temperature == 25
        assert hasattr(response, "swing")

    def test_a1_new_protocol_message_query(self) -> None:
        """Test A1 new protocol message query."""
        header = bytearray(
            [
                0xAA,
                0x00,
                0xA1,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x01,
                0x03,
            ],
        )
        body = bytearray(8)
        body[0] = 0xB0  # Body type
        body[1] = 0x01  # param count
        body[2] = 0x5B  # light param low byte
        body[3] = 0x00  # light param high byte
        body[5] = 0x01  # light value length
        body[6] = 0x01  # light value
        response = MessageA1Response(header + body)
        assert hasattr(response, "light")
        assert response.light

    def test_a1_general_notify_response(self) -> None:
        """Test general notify response."""
        header = bytearray(
            [
                0xAA,
                0x00,
                0xA1,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x01,
                0x05,
            ],
        )
        body = bytearray(21)
        body[0] = 0xA0  # Body type
        body[1] = 0b00000001  # Power on (1)
        body[2] = 0b00000010  # Mode (2)
        body[3] = 0b00000110  # Fan speed (6)
        body[7] = 40  # Target humidity (40)
        body[8] = 0b10000000  # Child lock on (128)
        body[9] = 0b01010000  # Anion on (64), pump enabled (16), pump off (0)
        body[10] = 0b00111111  # Tank (63)
        body[15] = 50  # Water level set (50)
        body[16] = 45  # Current humidity (45)
        body[17] = 100  # Current temperature (75 degrees C, since (100 - 50) / 2 = 25)
        body[19] = 0b00100000  # Swing on (32)
        response = MessageA1Response(header + body)
        assert hasattr(response, "power")
        assert hasattr(response, "mode")
        assert response.mode == 2
        assert hasattr(response, "fan_speed")
        assert response.fan_speed == 6
        assert hasattr(response, "target_humidity")
        assert response.target_humidity == 40
        assert hasattr(response, "child_lock")
        assert hasattr(response, "anion")
        assert hasattr(response, "pump")
        assert hasattr(response, "pump_enable")
        assert hasattr(response, "tank")
        assert response.tank == 63
        assert hasattr(response, "water_level_set")
        assert response.water_level_set == 50
        assert hasattr(response, "current_humidity")
        assert response.current_humidity == 45
        assert hasattr(response, "current_temperature")
        assert response.current_temperature == 25
        assert hasattr(response, "swing")

    def test_a1_new_protocol_response_without_light(self) -> None:
        """Test a new protocol response that does not carry the light param."""
        header = bytearray([0xAA, 0x00, 0xA1, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x03])
        body = bytearray([0xB0, 0x01, 0x14, 0x00, 0x00, 0x01, 0x01, 0x00])
        response = MessageA1Response(header + body)
        assert not hasattr(response, "light")

    def test_a1_notify2_non_a0_body_is_not_parsed(self) -> None:
        """Test a notify2 message without the A0 body type keeps the raw body."""
        header = bytearray([0xAA, 0x00, 0xA1, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x05])
        body = bytearray(21)
        body[1] = 0x01
        response = MessageA1Response(header + body)
        assert not hasattr(response, "power")

    @pytest.mark.parametrize(
        ("frame", "error_code"),
        [
            pytest.param(
                "aa23a100000000000303c80102507f7f0032004000000000004b305400000000004f9df0",
                0,
                id="query_tank_in",
            ),
            pytest.param(
                "aa23a100000000000303c80102507f7f0032004000000000004b3054000000250050e087",
                0x25,
                id="query_tank_out",
            ),
            pytest.param(
                "aa23a100000000000305a00102507f7f0032004000000000004b305400000025004fd5b9",
                0x25,
                id="notify_tank_out",
            ),
        ],
    )
    def test_a1_general_response_error_code(self, frame: str, error_code: int) -> None:
        """Test the error code is read from body[21] (00000Q1C, tank removed)."""
        response = MessageA1Response(bytearray.fromhex(frame))
        assert hasattr(response, "error_code")
        assert response.error_code == error_code

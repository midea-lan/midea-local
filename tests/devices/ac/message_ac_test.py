# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Test ac message."""

import pytest

from midealocal.const import ProtocolVersion
from midealocal.crc8 import calculate
from midealocal.devices.ac.message import (
    A1_MIN_BODY_LENGTH,
    MessageA0LongQuery,
    MessageA0Query,
    MessageACBase,
    MessageACResponse,
    MessageCapabilitiesQuery,
    MessageFollowMeTemperature,
    MessageGeneralSet,
    MessageGroupDataQuery,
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
    MessageSubProtocol,
    MessageSubProtocolFreshAirSet,
    MessageSubProtocolQuery10,
    MessageSubProtocolQuery11,
    MessageSubProtocolQuery30,
    MessageSubProtocolSet,
    MessageToggleDisplay,
    NewProtocolTags,
    PowerFormats,
    parse_indoor_humidity,
)
from midealocal.message import ListTypes, MessageBase, MessageChecksum, MessageType


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (0, None),
        (0xFF, None),
        (1, 1),
        (55, 55),
        (100, 100),
    ],
)
def test_parse_indoor_humidity(raw: int, expected: int | None) -> None:
    """Test the 0x00/0xFF placeholders map to None and real readings pass through."""
    assert parse_indoor_humidity(raw) == expected


class TestMessageACBase:
    """Test AC Message Base."""

    def test_message_id_increment(self) -> None:
        """Test message Id Increment."""
        # The serial is shared by every AC message, so start from a known value
        # rather than wherever earlier tests left it.
        MessageACBase._message_serial = 0
        msg = MessageACBase(
            protocol_version=ProtocolVersion.V1,
            message_type=MessageType.query,
            body_type=ListTypes.X01,
        )
        msg2 = MessageACBase(
            protocol_version=ProtocolVersion.V1,
            message_type=MessageType.query,
            body_type=ListTypes.X01,
        )
        assert msg2._message_id == msg._message_id + 1
        # test reset
        for _ in range(254 - msg2._message_id):
            msg = MessageACBase(
                protocol_version=ProtocolVersion.V1,
                message_type=MessageType.query,
                body_type=ListTypes.X01,
            )
        assert msg._message_id == 1

    def test_body_not_implemented(self) -> None:
        """Test body not implemented."""
        msg = MessageACBase(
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
        msg = MessageQuery(protocol_version=ProtocolVersion.V1)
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
        assert msg.body[:-2] == expected_body


class TestMessageCapabilitiesQuery:
    """Test Message Capabilities Query."""

    def test_capabilities_query_body(self) -> None:
        """Test capabilities query body."""
        msg = MessageCapabilitiesQuery(ProtocolVersion.V1, False)
        expected_body = bytearray(
            [0xB5, 0x01, 0x00],
        )
        assert msg.body[:-2] == expected_body

    def test_capabilities_query_body_additional(self) -> None:
        """Test capabilities query body."""
        msg = MessageCapabilitiesQuery(ProtocolVersion.V1, True)
        expected_body = bytearray(
            [0xB5, 0x01, 0x01, 0x01],
        )
        assert msg.body[:-2] == expected_body


class TestMessageA0Query:
    """Test Message A0 Query."""

    def test_a0_query_body(self) -> None:
        """Test A0 query body."""
        msg = MessageA0Query(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray([0xA0, 0xA7])
        assert msg.body[:2] == expected_body
        assert len(msg.body) == 4  # body type + query + message id + crc

    def test_a0_long_query_body(self) -> None:
        """Test A0 long query body."""
        msg = MessageA0LongQuery(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray([0xA0] + [0x00] * 19)
        assert msg.body[:-2] == expected_body


class TestMessagePowerQuery:
    """Test Message Power Query."""

    def test_power_query_body(self) -> None:
        """Test power query body."""
        msg = MessagePowerQuery(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray([0x41, 0x21, 0x01, 0x44, 0x00, 0x01])
        assert msg.body[:-1] == expected_body


class TestMessageGroupDataQuery:
    """Test Message Group Data Query."""

    @pytest.mark.parametrize(
        ("message_class", "group"),
        [
            (MessageGroupZeroQuery, 0),
            (MessageGroupOneQuery, 1),
            (MessageGroupTwoQuery, 2),
            (MessageGroupThreeQuery, 3),
            (MessagePowerQuery, 4),
            (MessageHumidityQuery, 5),
            (MessageGroupSevenQuery, 7),
        ],
    )
    def test_group_query_body(
        self,
        message_class: type[MessageGroupDataQuery],
        group: int,
    ) -> None:
        """Test that every group query encodes its group number."""
        msg = message_class(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray([0x41, 0x21, 0x01, 0x40 | group, 0x00, 0x01])
        assert msg.body[:-1] == expected_body


def _ac_frame(message_type: MessageType, body: list[int]) -> bytes:
    """Build a decrypted AC frame: AA header followed by the body."""
    header = [0xAA, 10 + len(body), 0xAC, 0, 0, 0, 0, 0, 3, message_type]
    return bytes(header + body)


@pytest.mark.parametrize(
    ("query", "frame", "expected"),
    [
        pytest.param(
            MessageQuery(0),
            _ac_frame(MessageType.query, [0xC0, 0x01]),
            True,
            id="query_c0",
        ),
        pytest.param(
            MessageQuery(0),
            _ac_frame(MessageType.notify2, [0xA0, 0x01]),
            False,
            id="query_unsolicited_a0",
        ),
        pytest.param(
            MessageQuery(0),
            _ac_frame(MessageType.query, [0xC1, 0x21, 0x01, 0x41]),
            False,
            id="query_late_group_reply",
        ),
        pytest.param(
            MessageCapabilitiesQuery(0),
            _ac_frame(MessageType.query, [0xB5, 0x01]),
            True,
            id="capabilities_b5",
        ),
        pytest.param(
            MessageCapabilitiesQuery(0),
            _ac_frame(MessageType.notify2, [0xB5, 0x01]),
            False,
            id="capabilities_notify_b5",
        ),
        pytest.param(
            MessageNewProtocolSelfCleanQuery(0),
            _ac_frame(MessageType.query, [0xB1, 0x01]),
            True,
            id="new_protocol_b1",
        ),
        pytest.param(
            MessageGroupOneQuery(0),
            _ac_frame(MessageType.query, [0xC1, 0x21, 0x01, 0x41]),
            True,
            id="group_one",
        ),
        pytest.param(
            MessageGroupThreeQuery(0),
            _ac_frame(MessageType.query, [0xC1, 0x21, 0x01, 0x03]),
            True,
            id="group_three_without_0x40",
        ),
        pytest.param(
            MessageGroupOneQuery(0),
            _ac_frame(MessageType.query, [0xC1, 0x21, 0x01, 0x40]),
            False,
            id="group_one_other_group",
        ),
        pytest.param(
            MessageGroupOneQuery(0),
            _ac_frame(MessageType.query, [0xC1, 0x21]),
            False,
            id="group_one_short",
        ),
        pytest.param(
            MessageGroupOneQuery(0),
            _ac_frame(MessageType.query, []),
            False,
            id="no_body",
        ),
        pytest.param(
            MessageGroupOneQuery(0),
            bytes([0x55]) + _ac_frame(MessageType.query, [0xC1, 0x21, 0x01, 0x41])[1:],
            False,
            id="not_aa_header",
        ),
        pytest.param(
            MessageSubProtocolQuery10(0),
            _ac_frame(MessageType.notify2, [0xA0]),
            True,
            id="reply_not_known",
        ),
    ],
)
def test_is_response(query: MessageACBase, frame: bytes, expected: bool) -> None:
    """Test that a query only accepts its own reply."""
    assert query.is_response(frame) is expected


class TestMessageGroupZeroQuery:
    """Test Message Group Zero Query."""

    def test_group_zero_query_body(self) -> None:
        """Test group zero query body."""
        msg = MessageGroupZeroQuery(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray([0x41, 0x21, 0x01, 0x40, 0x00, 0x01])
        assert msg.body[:-1] == expected_body


class TestMessageHumidityQuery:
    """Test Message Humidity Query."""

    def test_humidity_query_body(self) -> None:
        """Test humidity query body."""
        msg = MessageHumidityQuery(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray([0x41, 0x21, 0x01, 0x45, 0x00, 0x01])
        assert msg.body[:-1] == expected_body


class TestMessageFollowMeTemperature:
    """Test Message Follow Me Temperature."""

    def test_follow_me_temperature_body(self) -> None:
        """Test follow me temperature body."""
        msg = MessageFollowMeTemperature(ProtocolVersion.V1, 23.5)
        assert msg.message_type == MessageType.query
        assert msg.body[:-2] == bytearray(
            [0x41, 0x23, 0x00, 0xFF, 0x01, 0x61, 0x00, 0x00, 0x00, 0x00, 0x00],
        )
        msg.prompt_tone = True
        assert msg.body[1] == 0x23 | 0x40

    @pytest.mark.parametrize(
        ("temperature", "encoded"),
        [(0, 50), (20.9, 92), (21.2, 92), (21.3, 93), (37, 124)],
    )
    def test_follow_me_temperature_rounding(
        self,
        temperature: float,
        encoded: int,
    ) -> None:
        """Test follow me temperature rounding."""
        msg = MessageFollowMeTemperature(ProtocolVersion.V1, temperature)
        assert msg.body[5] == encoded


class TestMessageToggleDisplay:
    """Test Message Toggle Display."""

    def test_toggle_disply_body(self) -> None:
        """Test toggle display body."""
        msg = MessageToggleDisplay(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray(
            [
                0x41,
                0x02,
                0x00,
                0xFF,
                0x02,
                0x00,
                0x02,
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
        assert msg.body[:-2] == expected_body
        msg.prompt_tone = True
        expected_body = bytearray(
            [
                0x41,
                0x02 | 0x40,
                0x00,
                0xFF,
                0x02,
                0x00,
                0x02,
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
        assert msg.body[:-2] == expected_body


class TestMessageNewProtocolQuery:
    """Test Message New Protocol Query."""

    def test_new_protocol_query_body(self) -> None:
        """Test new protocol query body excludes rate_select by default.

        rate_select is only queried once the device has advertised support
        via the B5 b5_electricity capability; devices that never advertise it
        don't answer the query.
        """
        msg = MessageNewProtocolQuery(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray(
            [
                0xB1,
                0x0A,
                NewProtocolTags.indirect_wind & 0xFF,
                NewProtocolTags.indirect_wind >> 8,
                NewProtocolTags.breezeless & 0xFF,
                NewProtocolTags.breezeless >> 8,
                NewProtocolTags.indoor_humidity & 0xFF,
                NewProtocolTags.indoor_humidity >> 8,
                NewProtocolTags.screen_display & 0xFF,
                NewProtocolTags.screen_display >> 8,
                NewProtocolTags.fresh_air_1 & 0xFF,
                NewProtocolTags.fresh_air_1 >> 8,
                NewProtocolTags.fresh_air_2 & 0xFF,
                NewProtocolTags.fresh_air_2 >> 8,
                NewProtocolTags.wind_lr_angle & 0xFF,
                NewProtocolTags.wind_lr_angle >> 8,
                NewProtocolTags.wind_ud_angle & 0xFF,
                NewProtocolTags.wind_ud_angle >> 8,
                NewProtocolTags.out_silent & 0xFF,
                NewProtocolTags.out_silent >> 8,
                NewProtocolTags.buzzer_all & 0xFF,
                NewProtocolTags.buzzer_all >> 8,
            ],
        )

        assert msg.body[:-2] == expected_body

    def test_new_protocol_query_body_includes_rate_select_when_supported(
        self,
    ) -> None:
        """Test rate_select is appended once the device has advertised support."""
        msg = MessageNewProtocolQuery(
            protocol_version=ProtocolVersion.V1,
            supports_rate_select=True,
        )
        expected_body = bytearray(
            [
                0xB1,
                0x0B,
                NewProtocolTags.indirect_wind & 0xFF,
                NewProtocolTags.indirect_wind >> 8,
                NewProtocolTags.breezeless & 0xFF,
                NewProtocolTags.breezeless >> 8,
                NewProtocolTags.indoor_humidity & 0xFF,
                NewProtocolTags.indoor_humidity >> 8,
                NewProtocolTags.screen_display & 0xFF,
                NewProtocolTags.screen_display >> 8,
                NewProtocolTags.fresh_air_1 & 0xFF,
                NewProtocolTags.fresh_air_1 >> 8,
                NewProtocolTags.fresh_air_2 & 0xFF,
                NewProtocolTags.fresh_air_2 >> 8,
                NewProtocolTags.wind_lr_angle & 0xFF,
                NewProtocolTags.wind_lr_angle >> 8,
                NewProtocolTags.wind_ud_angle & 0xFF,
                NewProtocolTags.wind_ud_angle >> 8,
                NewProtocolTags.out_silent & 0xFF,
                NewProtocolTags.out_silent >> 8,
                NewProtocolTags.buzzer_all & 0xFF,
                NewProtocolTags.buzzer_all >> 8,
                NewProtocolTags.rate_select & 0xFF,
                NewProtocolTags.rate_select >> 8,
            ],
        )

        assert msg.body[:-2] == expected_body

    def test_new_protocol_self_clean_query_body(self) -> None:
        """Test new protocol self-clean query body."""
        msg = MessageNewProtocolSelfCleanQuery(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray(
            [
                0xB1,
                0x01,
                NewProtocolTags.self_clean & 0xFF,
                NewProtocolTags.self_clean >> 8,
            ],
        )
        assert msg.body[:-2] == expected_body


class TestMessageNewProtocolSetOutSilent:
    """Test Message New Protocol Set for out_silent."""

    @pytest.mark.parametrize(
        ("value", "expected_byte"),
        [(True, 0x03), (False, 0x00)],
    )
    def test_out_silent_on_off(self, value: bool, expected_byte: int) -> None:
        """Test out_silent set to on/off sends correct byte."""
        msg = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        msg.out_silent = value
        body = msg.body
        assert body[0] == 0xB0
        assert body[1] == 0x01  # 1 param packed
        assert body[2] == NewProtocolTags.out_silent & 0xFF  # 0xCD
        assert body[3] == NewProtocolTags.out_silent >> 8  # 0x00
        assert body[4] == 0x01  # length byte
        assert body[5] == expected_byte

    def test_out_silent_none_not_packed(self) -> None:
        """Test out_silent None does not add to payload."""
        msg = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        # out_silent defaults to None, should not be packed
        body = msg.body
        assert body[0] == 0xB0
        assert body[1] == 0x00  # 0 params packed


class TestMessageNewProtocolSetAngles:
    """Test Message New Protocol Set for wind angles and rate select."""

    @pytest.mark.parametrize(
        ("value", "expected_byte"),
        [(25, 25), (0, 0x00)],
    )
    def test_wind_lr_angle(self, value: int, expected_byte: int) -> None:
        """Test wind_lr_angle set sends correct byte."""
        msg = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        # source annotates wind_lr_angle as bytes | None but the device sets ints
        setattr(msg, "wind_lr_angle", value)  # noqa: B010
        body = msg.body
        assert body[0] == 0xB0
        assert body[1] == 0x01  # 1 param packed
        assert body[2] == NewProtocolTags.wind_lr_angle & 0xFF  # 0x0A
        assert body[3] == NewProtocolTags.wind_lr_angle >> 8  # 0x00
        assert body[4] == 0x01  # length byte
        assert body[5] == expected_byte

    @pytest.mark.parametrize(
        ("value", "expected_byte"),
        [(75, 75), (0, 0x00)],
    )
    def test_wind_ud_angle(self, value: int, expected_byte: int) -> None:
        """Test wind_ud_angle set sends correct byte."""
        msg = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        # source annotates wind_ud_angle as bytes | None but the device sets ints
        setattr(msg, "wind_ud_angle", value)  # noqa: B010
        body = msg.body
        assert body[0] == 0xB0
        assert body[1] == 0x01  # 1 param packed
        assert body[2] == NewProtocolTags.wind_ud_angle & 0xFF  # 0x09
        assert body[3] == NewProtocolTags.wind_ud_angle >> 8  # 0x00
        assert body[4] == 0x01  # length byte
        assert body[5] == expected_byte

    def test_rate_select(self) -> None:
        """Test rate_select set sends correct byte."""
        msg = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        msg.rate_select = 60
        body = msg.body
        assert body[0] == 0xB0
        assert body[1] == 0x01  # 1 param packed
        assert body[2] == NewProtocolTags.rate_select & 0xFF  # 0x48
        assert body[3] == NewProtocolTags.rate_select >> 8  # 0x00
        assert body[4] == 0x01  # length byte
        assert body[5] == 60


class TestMessageSubProtocol:
    """Test Message Sub Protocol."""

    def test_sub_protocol_body(self) -> None:
        """Test sub protocol body."""
        msg = MessageSubProtocol(
            protocol_version=ProtocolVersion.V1,
            message_type=MessageType.query,
            subprotocol_query_type=0xCC,
        )
        expected_body = bytearray(
            [
                0xAA,
                0x08,
                0x00,
                0xFF,
                0xFF,
                0xCC,
            ],
        )
        assert msg.body[:-2] == expected_body

    def test_distinct_query_classes(self) -> None:
        """Test BB queries have independent protocol identities."""
        queries = [
            MessageSubProtocolQuery10(ProtocolVersion.V1),
            MessageSubProtocolQuery11(ProtocolVersion.V1),
            MessageSubProtocolQuery30(ProtocolVersion.V1),
        ]

        assert [query.body[5] for query in queries] == [0x10, 0x11, 0x30]
        assert len({query.__class__.__name__ for query in queries}) == 3


class TestMessageGroupOneQuery:
    """Test AC C1 group 0x41 query."""

    def test_query_body(self) -> None:
        """Test exact group 0x41 query body."""
        message = MessageGroupOneQuery(ProtocolVersion.V1)

        assert message.body.hex() == "4121014100013c"


class TestMessageSubProtocolFreshAirSet:
    """Test BB fresh-air single-control commands."""

    @pytest.mark.parametrize(
        ("power", "speed", "exhaust", "expected"),
        [
            (
                True,
                60,
                False,
                (
                    "aa6800ffffc0000101000000000000000001c002540000000000000404000000"
                    "0000000000000000000000000000000000000000000000000000000000000000"
                    "000000000000000000000000bc00000000000000000000000000000000000000"
                    "000000000026002d"
                ),
            ),
            (
                False,
                60,
                False,
                (
                    "aa6800ffffc0000101000000000000000001c002540000000000000400000000"
                    "0000000000000000000000000000000000000000000000000000000000000000"
                    "000000000000000000000000bc00000000000000000000000000000000000000"
                    "00000000002a1c11"
                ),
            ),
            (
                True,
                80,
                True,
                (
                    "aa6800ffffc0000101000000000000000001c002540000000000000808000000"
                    "0000000000000000000000000000000000000000000000000000000000000000"
                    "00000000000000000000000000d0000000000000000000000000000000000000"
                    "00000000000af23b"
                ),
            ),
            (
                False,
                80,
                True,
                (
                    "aa6800ffffc0000101000000000000000001c002540000000000000800000000"
                    "0000000000000000000000000000000000000000000000000000000000000000"
                    "00000000000000000000000000d0000000000000000000000000000000000000"
                    "000000000012ca63"
                ),
            ),
        ],
    )
    def test_command_body(
        self,
        power: bool,
        speed: int,
        exhaust: bool,
        expected: str,
    ) -> None:
        """Test exact intake and exhaust command bytes."""
        message = MessageSubProtocolFreshAirSet(
            ProtocolVersion.V1,
            power,
            speed,
            exhaust=exhaust,
        )

        assert message.body.hex() == expected


class TestMessageSubProtocolSet:
    """Test Message Sub Protocol Set."""

    def test_sub_protocol_set_body(self) -> None:
        """Test sub protocol set body."""
        msg = MessageSubProtocolSet(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray(
            [
                0xAA,
                45,
                0x00,
                0xFF,
                0xFF,
                0x20,
                0x02,
                0x80,
                0x00,
                0x00,
                0x00,
                0x00,
                20 * 2 + 30,
                102,
                0x32,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x01,
                0x01,
                0x00,
                0x01,
                19 * 2 + 50,
                0x00,
                20 * 2 + 30,
                0x32,
                0x66,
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
                0x08,
            ],
        )
        assert msg.body[:-2] == expected_body

        msg.power = True
        msg.mode = 6
        msg.target_temperature = 24.0
        msg.fan_speed = 90
        msg.boost_mode = True
        msg.aux_heating = True
        msg.follow_me = True
        msg.dry = True
        msg.eco_mode = True
        msg.sleep_mode = True
        msg.sn8_flag = True
        msg.timer = True
        msg.prompt_tone = True
        expected_body[6] = 0x02 | 0x20 | 0x01 | 0x10
        expected_body[7] = 0x40
        expected_body[8] = 0x80
        expected_body[10] = 0x40
        expected_body[11] = 0x02
        expected_body[12] = 24 * 2 + 30
        expected_body[13] = 90
        expected_body[25] = 23 * 2 + 50
        expected_body[26] = 0x01
        expected_body[27] = 24 * 2 + 30
        expected_body[31] = 0x40 | 0x04
        assert msg.body[:-2] == expected_body


class TestMessageGeneralSet:
    """Test Message General Set."""

    def test_general_set_body(self) -> None:
        """Test general set body."""
        msg = MessageGeneralSet(protocol_version=ProtocolVersion.V1)
        expected_body = bytearray(
            [
                0x40,
                0x40,
                0x00 | (20 & 0xF) | (0x10 if 20 % 2 != 0 else 0),
                102 & 0x7F,
                0x00,
                0x00,
                0x00,
                0x30,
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
        assert msg.body[:-2] == expected_body
        msg.power = True
        msg.prompt_tone = False
        msg.mode = 2
        msg.target_temperature = 24.0
        msg.fan_speed = 92
        msg.swing_vertical = True
        msg.swing_horizontal = True
        msg.boost_mode = True
        msg.power_saving = True
        msg.smart_eye = True
        msg.dry = True
        msg.aux_heating = True
        msg.eco_mode = True
        msg.temp_fahrenheit = True
        msg.sleep_mode = True
        msg.natural_wind = True
        msg.frost_protect = True
        msg.comfort_mode = True
        msg.reset_filter = True
        expected_body[1] = 0x01
        expected_body[2] = (
            (0x02 << 5) & 0xE0 | (24 & 0xF) | (0x10 if 24 % 2 != 0 else 0)
        )
        expected_body[3] = 92 & 0x7F
        expected_body[7] = 0x30 | 0x0C | 0x03
        expected_body[8] = 0x20 | 0x08
        expected_body[9] = 0x01 | 0x04 | 0x08 | 0x80
        expected_body[10] = 0x04 | 0x01 | 0x02 | 0x80
        expected_body[17] = 0x40
        expected_body[21] = 0x80
        expected_body[22] = 0x01 | 0x08
        assert msg.body[:-2] == expected_body


class TestMessageACResponse:
    """Test Message AC Response."""

    @pytest.fixture(autouse=True)
    def _setup_header(self) -> None:
        """Do setup header."""
        self.header = bytearray(
            [
                0xAA,
                0x00,
                0xAC,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x01,
                0x05,
            ],
        )

    def test_message_notify2_a0(self) -> None:
        """Test Message parse notify2 A0."""
        body = bytearray(18)
        body[0] = 0xA0  # Body type
        body[1] = 0b01011111  # Power on, target temperature with 0.5 increment
        body[2] = 0b11100000  # Mode
        body[3] = 0b01111111  # Fan speed
        body[7] = 0b00001111  # Swing vertical and horizontal
        body[8] = 0b00101000  # Boost mode, power saving
        body[9] = 0b00011101  # Smart eye, dry, aux heating, eco mode
        body[10] = 0b01000011  # Sleep mode, natural wind
        body[13] = 0b00100000  # Full dust
        body[14] = 0b00000001  # Comfort mode

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "power")
        assert hasattr(response, "target_temperature")
        assert response.target_temperature == 27.5  # ((31 >> 1) - 4 + 16 + 0.5) = 27.5
        assert hasattr(response, "mode")
        assert response.mode == 7
        assert hasattr(response, "fan_speed")
        assert response.fan_speed == 127
        assert hasattr(response, "swing_vertical")
        assert hasattr(response, "swing_horizontal")
        assert hasattr(response, "boost_mode")
        assert response.boost_mode is True
        assert hasattr(response, "power_saving")
        assert response.power_saving is True
        assert hasattr(response, "smart_eye")
        assert hasattr(response, "dry")
        assert hasattr(response, "aux_heating")
        assert hasattr(response, "eco_mode")
        assert hasattr(response, "sleep_mode")
        assert hasattr(response, "natural_wind")
        assert hasattr(response, "comfort_mode")

    def test_message_notify2_a0_fresh_filter(self) -> None:
        """Test Message parse notify2 A0 with fresh filter bytes."""
        body = bytearray(30)  # stripped body length 29 >= FRESH_AIR_C0_MIN_LENGTH
        body[0] = 0xA0  # Body type
        body[13] = 0x40  # Fresh filter timeout bit
        body[15] = 0x20  # Fresh filter time use low byte
        body[16] = 0x02  # Fresh filter time use high byte
        body[24] = 0x10  # Fresh filter time total low byte
        body[25] = 0x01  # Fresh filter time total high byte

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "fresh_filter_time_total")
        assert response.fresh_filter_time_total == 0x01 * 256 + 0x10
        assert hasattr(response, "fresh_filter_time_use")
        assert response.fresh_filter_time_use == 0x02 * 256 + 0x20
        assert hasattr(response, "fresh_filter_timeout")
        assert response.fresh_filter_timeout == 1

    def test_message_notify1_a1(self) -> None:
        """Test Message parse notify1 A1."""
        self.header[9] = 0x04
        body = bytearray(22)
        body[0] = 0xA1  # Body type
        body[9:13] = bytearray([0x00, 0x01, 0x02, 0x03])
        body[13] = 100  # Indoor temperature byte
        body[14] = 60  # Outdoor temperature byte
        body[17] = 50  # Indoor humidity byte
        body[18] = 0xF3  # Decimal part for temperature
        response = MessageACResponse(self.header + body)

        assert hasattr(response, "current_work_time")
        assert response.current_work_time == 1563
        assert hasattr(response, "indoor_temperature")
        assert response.indoor_temperature == 25.3  # ((100 - 50) / 2) + 0.3 = 25.3
        assert hasattr(response, "outdoor_temperature")
        assert response.outdoor_temperature == 6.5  # ((60 - 50) / 2) + 1.5 = 6.5
        assert hasattr(response, "indoor_humidity")
        assert response.indoor_humidity == 50

        body[14] = 0xFF  # Outdoor temperature byte
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "outdoor_temperature")
        assert response.outdoor_temperature is None

        body[13] = 48  # Indoor temperature byte
        body[14] = 40  # Outdoor temperature byte
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "indoor_temperature")
        assert response.indoor_temperature == -1.3  # ((49 - 50) / 2) - 0.3 = -1.3
        assert hasattr(response, "outdoor_temperature")
        assert response.outdoor_temperature == -6.5  # ((40 - 50) / 2) - 1.5 = -6.5

    def test_message_notify1_a1_short_body(self) -> None:
        """Test Message parse notify1 A1 with a body too short to parse."""
        self.header[9] = 0x04
        # Real frame from a 00000Q1B / subtype 44204 unit: 7-byte body.
        body = bytearray([0xA1, 0x00, 0x03, 0x8A, 0x95, 0xB6, 0xC1, 0x02])
        response = MessageACResponse(self.header + body)

        assert not hasattr(response, "indoor_temperature")
        assert not hasattr(response, "outdoor_temperature")
        assert not hasattr(response, "indoor_humidity")
        assert not hasattr(response, "current_work_time")

    def test_message_notify1_a1_body_length_boundary(self) -> None:
        """Test Message parse notify1 A1 boundary at A1_MIN_BODY_LENGTH."""
        self.header[9] = 0x04

        # +1 accounts for the trailing checksum byte stripped by MessageResponse.
        body = bytearray(A1_MIN_BODY_LENGTH - 1 + 1)
        body[0] = 0xA1
        response = MessageACResponse(self.header + body)
        assert not hasattr(response, "indoor_temperature")

        body = bytearray(A1_MIN_BODY_LENGTH + 1)
        body[0] = 0xA1
        body[13] = 100  # Indoor temperature byte
        body[14] = 60  # Outdoor temperature byte
        body[17] = 50  # Indoor humidity byte
        response = MessageACResponse(self.header + body)

        assert hasattr(response, "indoor_temperature")
        assert response.indoor_temperature == 25.0  # (100 - 50) / 2
        assert hasattr(response, "outdoor_temperature")
        assert response.outdoor_temperature == 5.0  # (60 - 50) / 2
        assert hasattr(response, "indoor_humidity")
        assert response.indoor_humidity == 50

    def test_message_query_b5(self) -> None:
        """Test message query b5."""
        body = bytearray(
            [
                0xB5,
                0x05,
                0x15,  # indoor_humidity
                0x00,
                0x01,  # length
                0x00,  # value
                0x17,  # screen_display_alternate
                0x00,
                0x01,  # length
                0x00,  # value
                0x18,  # breezeless
                0x00,
                0x01,  # length
                0x00,  # value
                0x09,  # wind_ud_angle
                0x00,
                0x01,  # length
                0x00,  # value
                0x0A,  # wind_lr_angle
                0x00,
                0x01,  # length
                0x00,  # value
                0x01,
                0xD6,
            ],
        )
        response = MessageACResponse(self.header + body)
        # query message
        assert hasattr(response, "indoor_humidity")
        assert hasattr(response, "screen_display_alternate")
        assert hasattr(response, "breezeless")
        assert hasattr(response, "wind_ud_angle")
        assert hasattr(response, "wind_lr_angle")
        assert not hasattr(response, "indirect_wind")

    def test_message_notify2_b0(self) -> None:
        """Test Message parse notify2 B0."""
        body = bytearray(29)
        body[0] = 0xB0  # Body type
        body[1] = 0x05  # Params count
        body[2] = NewProtocolTags.indirect_wind & 0xFF  # Low byte param
        body[3] = NewProtocolTags.indirect_wind >> 8  # High byte param
        body[5] = 0x01  # Value length
        body[6] = 0x02  # Value True
        body[7] = NewProtocolTags.indoor_humidity & 0xFF  # Low byte param
        body[8] = NewProtocolTags.indoor_humidity >> 8  # High byte param
        body[10] = 0x01  # Value length
        body[11] = 30  # Value 30
        body[12] = NewProtocolTags.breezeless & 0xFF  # Low byte param
        body[13] = NewProtocolTags.breezeless >> 8  # High byte param
        body[15] = 0x01  # Value length
        body[16] = 0x01  # Value True
        body[17] = NewProtocolTags.screen_display & 0xFF  # Low byte param
        body[18] = NewProtocolTags.screen_display >> 8  # High byte param
        body[20] = 0x01  # Value length
        body[21] = 0x01  # Value True
        body[22] = NewProtocolTags.fresh_air_1 & 0xFF  # Low byte param
        body[23] = NewProtocolTags.fresh_air_1 >> 8  # High byte param
        body[25] = 0x02  # Value length
        body[26] = 0x02  # Value Power True
        body[27] = 10  # Value Speed 10

        response = MessageACResponse(self.header + body)

        assert hasattr(response, "indirect_wind")
        assert hasattr(response, "indoor_humidity")
        assert response.indoor_humidity == 30
        assert hasattr(response, "breezeless")
        assert hasattr(response, "screen_display_alternate")
        assert hasattr(response, "screen_display_new")
        assert hasattr(response, "fresh_air_1")
        assert hasattr(response, "fresh_air_power")
        assert hasattr(response, "fresh_air_fan_speed")
        assert response.fresh_air_fan_speed == 10

        body[22] = NewProtocolTags.fresh_air_2 & 0xFF  # Low byte param
        body[23] = NewProtocolTags.fresh_air_2 >> 8  # High byte param
        body[25] = 0x02  # Value length
        body[26] = 0x01  # Value Power True
        body[27] = 20  # Value Speed 20

        response = MessageACResponse(self.header + body)
        assert not hasattr(response, "fresh_air_1")
        assert hasattr(response, "fresh_air_2")
        assert hasattr(response, "fresh_air_power")
        assert hasattr(response, "fresh_air_fan_speed")
        assert response.fresh_air_fan_speed == 20

    def test_message_notify2_b0_rate_select(self) -> None:
        """Test Message parse notify2 B0 with rate_select."""
        body = bytearray(10)
        body[0] = 0xB0  # Body type
        body[1] = 0x01  # Params count
        body[2] = NewProtocolTags.rate_select & 0xFF  # Low byte 0x48
        body[3] = NewProtocolTags.rate_select >> 8  # High byte 0x00
        body[4] = 0x00  # Padding
        body[5] = 0x01  # Value length
        body[6] = 40  # Value 40

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "rate_select")
        assert response.rate_select == 40

    def test_message_query_b5_capabilities(self) -> None:
        """Test Message parse query B5 capabilities."""
        self.header[9] = 0x03
        body = bytearray([0xB5, 0x0D])  # Body type, params count
        body += bytearray([0x14, 0x02, 0x01, 7])  # b5_mode
        body += bytearray([0x15, 0x02, 0x01, 1])  # b5_wind_swing
        body += bytearray([0x10, 0x02, 0x01, 5])  # b5_wind_speed
        body += bytearray([0x12, 0x02, 0x01, 1])  # b5_eco
        body += bytearray([0x1E, 0x02, 0x01, 1])  # b5_anion
        body += bytearray([0x17, 0x02, 0x01, 1])  # b5_filter_remind
        body += bytearray([0x1A, 0x02, 0x01, 1])  # b5_strong_wind
        body += bytearray([0x25, 0x02, 0x07, 34, 60, 34, 60, 34, 60, 0])  # temperature
        body += bytearray([0x24, 0x02, 0x01, 1])  # b5_screen_display
        body += bytearray([0x2C, 0x02, 0x01, 1])  # b5_sound
        body += bytearray([0x1F, 0x02, 0x01, 1])  # b5_humidity
        body += bytearray([0x0A, 0x00, 0x01, 1])  # wind_lr_angle
        body += bytearray([0x09, 0x00, 0x01, 1])  # wind_up_angle
        body += bytearray(1)  # trailing checksum byte (stripped by MessageResponse)

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "b5_mode")
        assert response.b5_mode == 7
        assert hasattr(response, "b5_anion")
        assert response.b5_anion == 1
        assert hasattr(response, "b5_filter_remind")
        assert response.b5_filter_remind == 1
        assert hasattr(response, "b5_strong_wind")
        assert response.b5_strong_wind == 1
        assert hasattr(response, "b5_wind_speed")
        assert response.b5_wind_speed == 5
        assert hasattr(response, "b5_screen_display")
        assert response.b5_screen_display == 1
        assert hasattr(response, "b5_sound")
        assert response.b5_sound == 1
        assert hasattr(response, "b5_humidity")
        assert response.b5_humidity == 1
        assert hasattr(response, "b5_temperature0")
        assert response.b5_temperature0 == 34
        assert hasattr(response, "b5_temperature6")
        assert response.b5_temperature6 == 0
        assert hasattr(response, "temperature_limits")
        assert response.temperature_limits == {
            1: (17.0, 30.0),
            2: (17.0, 30.0),
            3: (17.0, 30.0),
            4: (17.0, 30.0),
            5: (17.0, 30.0),
        }
        assert hasattr(response, "capabilities")
        assert response.capabilities == {
            "heat_mode": True,
            "cool_mode": True,
            "dry_mode": False,
            "auto_mode": True,
            "swing_horizontal": True,
            "swing_vertical": True,
            "fan_silent": False,
            "fan_low": True,
            "fan_medium": True,
            "fan_high": True,
            "fan_auto": True,
            "fan_custom": False,
            "eco": True,
            "anion": True,
            "turbo_cool": True,
            "turbo_heat": True,
            "display_control": True,
            "sound": True,
            "humidity": True,
            "swing_horizontal_angle": True,
            "swing_vertical_angle": True,
            "half_degree_steps": False,
        }

    @pytest.mark.parametrize(
        (
            "raw_value",
            "expected_rate_select",
            "expected_rate_select_2_level",
            "expected_rate_select_5_level",
        ),
        [
            (0, False, False, False),
            (1, True, True, False),
            (2, True, False, True),
            (3, True, True, True),
        ],
    )
    def test_message_query_b5_rate_select(
        self,
        raw_value: int,
        expected_rate_select: bool,
        expected_rate_select_2_level: bool,
        expected_rate_select_5_level: bool,
    ) -> None:
        """Test b5_rate_select capability gates the rate_select capability flag."""
        self.header[9] = 0x03
        body = bytearray([0xB5, 0x01])  # Body type, params count
        body += bytearray([0x48, 0x00, 0x01, raw_value])  # b5_rate_select
        body += bytearray(1)  # trailing checksum byte (stripped by MessageResponse)

        response = MessageACResponse(self.header + body)

        assert hasattr(response, "capabilities")

        assert response.capabilities == {
            "rate_select": expected_rate_select,
            "rate_select_2_level": expected_rate_select_2_level,
            "rate_select_5_level": expected_rate_select_5_level,
            "fan_auto": True,
            "fan_high": True,
            "fan_low": True,
            "fan_medium": True,
        }

    @pytest.mark.parametrize(
        (
            "raw_value",
            "expected_energy_stats",
            "expected_energy_setting",
            "expected_energy_bcd",
        ),
        [
            (1, False, False, False),
            (2, True, False, True),
            (3, True, True, True),
            (4, True, False, False),
            (5, True, True, False),
        ],
    )
    def test_message_query_b5_electricity_gates_rate_select(
        self,
        raw_value: int,
        expected_energy_stats: bool,
        expected_energy_setting: bool,
        expected_energy_bcd: bool,
    ) -> None:
        """Test b5_electricity capability gates the energy capability flag."""
        self.header[9] = 0x03
        body = bytearray([0xB5, 0x01])  # Body type, params count
        body += bytearray([0x16, 0x02, 0x01, raw_value])  # b5_electricity
        body += bytearray(1)  # trailing checksum byte (stripped by MessageResponse)

        response = MessageACResponse(self.header + body)

        assert hasattr(response, "capabilities")

        assert response.capabilities == {
            "energy_stats": expected_energy_stats,
            "energy_setting": expected_energy_setting,
            "energy_bcd": expected_energy_bcd,
            "fan_auto": True,
            "fan_high": True,
            "fan_low": True,
            "fan_medium": True,
        }

    def test_message_query_b5_custom_fan_supports_named_speeds(self) -> None:
        """Test B5 fan custom profile includes named fan speeds."""
        self.header[9] = 0x03
        body = bytearray([0xB5, 0x01])  # Body type, params count
        body += bytearray([0x10, 0x02, 0x01, 1])  # b5_wind_speed: fan_custom
        body += bytearray(1)  # trailing checksum byte (stripped by MessageResponse)

        response = MessageACResponse(self.header + body)

        assert hasattr(response, "capabilities")
        assert response.capabilities == {
            "fan_silent": True,
            "fan_low": True,
            "fan_medium": True,
            "fan_high": True,
            "fan_auto": True,
            "fan_custom": True,
        }

    def test_message_query_b5_value_9_fan_supports_silent_low_high_auto(
        self,
    ) -> None:
        """Test B5 fan profile 9 includes silent, low, high, and auto."""
        self.header[9] = 0x03
        body = bytearray([0xB5, 0x01])  # Body type, params count
        body += bytearray([0x10, 0x02, 0x01, 9])  # b5_wind_speed: profile 9
        body += bytearray(1)  # trailing checksum byte (stripped by MessageResponse)

        response = MessageACResponse(self.header + body)

        assert hasattr(response, "capabilities")
        assert response.capabilities == {
            "fan_silent": True,
            "fan_low": True,
            "fan_medium": False,
            "fan_high": True,
            "fan_auto": True,
            "fan_custom": False,
        }

    @pytest.mark.parametrize(
        ("raw_value", "expected"),
        [(0x03, True), (0x00, False)],
    )
    def test_message_notify2_b0_out_silent(
        self,
        raw_value: int,
        expected: bool,
    ) -> None:
        """Test Message parse notify2 B0 with out_silent."""
        body = bytearray(10)
        body[0] = 0xB0  # Body type
        body[1] = 0x01  # Params count
        body[2] = NewProtocolTags.out_silent & 0xFF  # Low byte 0xCD
        body[3] = NewProtocolTags.out_silent >> 8  # High byte 0x00
        body[4] = 0x00  # Padding
        body[5] = 0x01  # Value length
        body[6] = raw_value

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "out_silent")
        assert response.out_silent is expected

    @pytest.mark.parametrize(
        ("raw_value", "expected"),
        [(0x01, True), (0x00, False)],
    )
    def test_message_query_b1_self_clean_active(
        self,
        raw_value: int,
        expected: bool,
    ) -> None:
        """Test Message parse query B1 reports live self-clean state."""
        # B1 body: body_type(1) + count(1) + tag(2) + 0x00 + length(1) + value(1)
        self.header[9] = 0x03
        body = bytearray(
            [
                0xB1,  # Body type
                0x01,  # Params count
                NewProtocolTags.self_clean & 0xFF,
                NewProtocolTags.self_clean >> 8,
                0x00,
                0x01,  # Value length
                raw_value,
                0x00,  # trailing checksum byte (stripped by MessageResponse)
            ],
        )

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "self_clean_active")
        assert response.self_clean_active is expected

    def test_message_notify2_b5_self_clean_is_capability_only(self) -> None:
        """Test that tag 0x0039 in a B5 body is not read as live state."""
        # B5 advertises self-clean support with a constant 0x01, so it must not
        # be mistaken for the running state.
        body = bytearray(
            [
                0xB5,  # Body type
                0x01,  # Params count
                NewProtocolTags.self_clean & 0xFF,
                NewProtocolTags.self_clean >> 8,
                0x01,  # Value length
                0x01,  # Capability: supported
                0x00,  # trailing checksum byte (stripped by MessageResponse)
            ],
        )

        response = MessageACResponse(self.header + body)
        assert not hasattr(response, "self_clean_active")

    def test_message_query_c0(self) -> None:
        """Test Message parse query C0."""
        self.header[9] = 0x03
        body = bytearray(24)
        body[0] = 0xC0  # Body type
        body[1] = 0b00000001  # Power on
        body[2] = 0b10101110  # Mode (5), target temperature (14), 0.5 increment
        body[3] = 0b01111111  # Fan speed
        body[7] = 0b00001111  # Swing vertical and horizontal
        body[8] = 0b01101000  # Boost mode, smart eye, power saving
        body[9] = 0b00011110  # Natural wind, dry, eco mode, aux heating
        body[10] = 0b01000111  # Sleep mode, temp Fahrenheit, boost mode (alternative)
        body[11] = 0x64  # Indoor temperature byte
        body[12] = 0x64  # Outdoor temperature byte
        body[13] = 0b00100000  # Full dust
        body[14] = 0b01110000  # Screen display
        body[15] = 0b00110010  # Decimal parts for temperature
        body[21] = 0b10000000  # Frost protect
        body[22] = 0b00000001  # Comfort mode

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "power")
        assert hasattr(response, "mode")
        assert response.mode == 5
        assert hasattr(response, "target_temperature")
        assert response.target_temperature == 30  # 14 + 16
        assert hasattr(response, "fan_speed")
        assert response.fan_speed == 127
        assert hasattr(response, "swing_vertical")
        assert hasattr(response, "swing_horizontal")
        assert hasattr(response, "boost_mode")
        assert hasattr(response, "power_saving")
        assert response.power_saving is True
        assert hasattr(response, "smart_eye")
        assert hasattr(response, "natural_wind")
        assert hasattr(response, "dry")
        assert hasattr(response, "eco_mode")
        assert hasattr(response, "aux_heating")
        assert hasattr(response, "temp_fahrenheit")
        assert hasattr(response, "sleep_mode")
        assert hasattr(response, "indoor_temperature")
        assert response.indoor_temperature == 25.2  # ((100 - 50) / 2) + 0.2
        assert hasattr(response, "outdoor_temperature")
        assert response.outdoor_temperature == 25.3  # ((100 - 50) / 2) + 0.3
        assert hasattr(response, "full_dust")
        assert hasattr(response, "screen_display")
        assert response.screen_display is False
        assert hasattr(response, "frost_protect")
        assert hasattr(response, "comfort_mode")

        body[11] = 40  # Indoor temperature byte
        body[12] = 40  # Outdoor temperature byte
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "indoor_temperature")
        assert response.indoor_temperature == -5.2  # ((40 - 50) / 2) - 0.2
        assert hasattr(response, "outdoor_temperature")
        assert response.outdoor_temperature == -5.3  # ((40 - 50) / 2) - 0.3

        body[12] = 0xFF  # Outdoor temperature byte
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "outdoor_temperature")
        assert response.outdoor_temperature is None

    def test_message_query_c0_fresh_filter(self) -> None:
        """Test Message parse query C0 with fresh filter bytes."""
        self.header[9] = 0x03
        body = bytearray(30)  # stripped body length 29 >= FRESH_AIR_C0_MIN_LENGTH
        body[0] = 0xC0  # Body type
        body[13] = 0x40  # Fresh filter timeout bit
        body[24] = 0x10  # Fresh filter time total low byte
        body[25] = 0x01  # Fresh filter time total high byte
        body[26] = 0x20  # Fresh filter time use low byte
        body[27] = 0x02  # Fresh filter time use high byte

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "fresh_filter_time_total")
        assert response.fresh_filter_time_total == 0x01 * 256 + 0x10
        assert hasattr(response, "fresh_filter_time_use")
        assert response.fresh_filter_time_use == 0x02 * 256 + 0x20
        assert hasattr(response, "fresh_filter_timeout")
        assert response.fresh_filter_timeout == 1

    def test_message_query_c1_0x45(self) -> None:
        """Test Message parse query C1 0x45 indoor humidity."""
        self.header[9] = 0x03
        body = bytearray(20)
        body[0] = 0xC1  # Body type
        body[3] = 0x45  # Set the type to 0x45
        body[4] = 55  # Indoor humidity
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "indoor_humidity")
        assert response.indoor_humidity == 55

        body[4] = 0  # Indoor humidity unavailable
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "indoor_humidity")
        assert response.indoor_humidity is None

        body[4] = 0xFF  # Indoor humidity sensor absent/faulted
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "indoor_humidity")
        assert response.indoor_humidity is None

    def test_message_query_c1_unknown_method(self) -> None:
        """Test Message parse query C1 with an unknown analysis method."""
        self.header[9] = 0x03
        body = bytearray(20)
        body[0] = 0xC1  # Body type
        body[3] = 0x44  # Set the type to 0x44
        body[4] = 0x12  # Total energy consumption byte, ignored
        body[16] = 0x11  # Real-time power byte, ignored
        response = MessageACResponse(self.header + body, 5)
        assert hasattr(response, "total_energy_consumption")
        assert response.total_energy_consumption == 0.0
        assert hasattr(response, "current_energy_consumption")
        assert response.current_energy_consumption == 0.0
        assert hasattr(response, "realtime_power")
        assert response.realtime_power == 0.0

    def test_message_query_c1_method1(self) -> None:
        """Test Message parse query C1 method1."""
        self.header[9] = 0x03
        body = bytearray(20)
        body[0] = 0xC1  # Body type
        body[3] = 0x44  # Set the type to 0x44

        # Total energy consumption bytes
        body[4] = 0x12  # High nibble: 1, Low nibble: 2 (value: 12)
        body[5] = 0x34  # High nibble: 3, Low nibble: 4 (value: 34)
        body[6] = 0x56  # High nibble: 5, Low nibble: 6 (value: 56)
        body[7] = 0x78  # High nibble: 7, Low nibble: 8 (value: 78)
        expected_total_energy = float(12 * 1000000 + 34 * 10000 + 56 * 100 + 78) / 100

        # Current energy consumption bytes
        body[12] = 0x87  # High nibble: 8, Low nibble: 7 (value: 87)
        body[13] = 0x65  # High nibble: 6, Low nibble: 5 (value: 65)
        body[14] = 0x43  # High nibble: 4, Low nibble: 3 (value: 43)
        body[15] = 0x21  # High nibble: 2, Low nibble: 1 (value: 21)
        expected_current_energy = float(87 * 1000000 + 65 * 10000 + 43 * 100 + 21) / 100

        # Real-time power bytes
        body[16] = 0x11  # High nibble: 1, Low nibble: 1 (value: 11)
        body[17] = 0x22  # High nibble: 2, Low nibble: 2 (value: 22)
        body[18] = 0x33  # High nibble: 3, Low nibble: 3 (value: 33)
        expected_realtime_power = float(11 * 10000 + 22 * 100 + 33) / 10

        response = MessageACResponse(self.header + body, 1)

        assert hasattr(response, "total_energy_consumption")
        assert response.total_energy_consumption == expected_total_energy
        assert hasattr(response, "current_energy_consumption")
        assert response.current_energy_consumption == expected_current_energy
        assert hasattr(response, "realtime_power")
        assert response.realtime_power == expected_realtime_power

    def _assert_message_query_c1_method2(self, method: int) -> None:
        """Assert Message parse query C1 method2 (and 12)."""
        self.header[9] = 0x03
        body = bytearray(20)
        body[0] = 0xC1  # Body type
        body[3] = 0x44  # Set the type to 0x44

        # method 12 is like 2, but with 0.01kWh resolution instead of 0.1kWh
        energy_divisor = 10 if method == 2 else 100

        # Total energy consumption bytes
        body[4] = 0x01
        body[5] = 0x23
        body[6] = 0x45
        body[7] = 0x67
        expected_total_energy = (
            float((0x01 << 24) + (0x23 << 16) + (0x45 << 8) + 0x67) / energy_divisor
        )

        # Current energy consumption bytes
        body[12] = 0x89
        body[13] = 0xAB
        body[14] = 0xCD
        body[15] = 0xEF
        expected_current_energy = (
            float((0x89 << 24) + (0xAB << 16) + (0xCD << 8) + 0xEF) / energy_divisor
        )

        # Real-time power bytes
        body[16] = 0x12
        body[17] = 0x34
        body[18] = 0x56
        expected_realtime_power = float((0x12 << 16) + (0x34 << 8) + 0x56) / 10

        response = MessageACResponse(self.header + body, method)

        assert hasattr(response, "total_energy_consumption")
        assert response.total_energy_consumption == expected_total_energy
        assert hasattr(response, "current_energy_consumption")
        assert response.current_energy_consumption == expected_current_energy
        assert hasattr(response, "realtime_power")
        assert response.realtime_power == expected_realtime_power

    def test_message_query_c1_method2(self) -> None:
        """Test Message parse query C1 method2."""
        self._assert_message_query_c1_method2(2)

    def test_message_query_c1_method12(self) -> None:
        """Test Message parse query C1 method12."""
        self._assert_message_query_c1_method2(12)

    def test_message_query_c1_bcd_energy_binary_power(self) -> None:
        """Test C1 format with BCD energy counters and binary realtime watts."""
        self.header[9] = 0x03
        samples = [
            (
                "c12101440000005800000000000000160016b700000001a9",
                0.58,
                0.16,
                581.5,
            ),
            (
                "c12101440000005900000000000000170016a30000000105",
                0.59,
                0.17,
                579.5,
            ),
            (
                "c12101440000005a000000000000001800162b0000000187",
                0.60,
                0.18,
                567.5,
            ),
        ]

        for payload, total_kwh, current_kwh, watts in samples:
            response = MessageACResponse(
                self.header + bytearray.fromhex(payload),
                PowerFormats.BCD_ENERGY_BINARY_POWER,
            )

            assert hasattr(response, "total_energy_consumption")
            assert response.total_energy_consumption == total_kwh
            assert hasattr(response, "current_energy_consumption")
            assert response.current_energy_consumption == current_kwh
            assert hasattr(response, "realtime_power")
            assert response.realtime_power == watts

    def test_message_query_c1_method3(self) -> None:
        """Test Message parse query C1 method3."""
        self.header[9] = 0x03
        body = bytearray(20)
        body[0] = 0xC1  # Body type
        body[3] = 0x44  # Set the type to 0x44
        # Total energy consumption bytes
        body[4] = 0x12
        body[5] = 0x34
        body[6] = 0x56
        body[7] = 0x78
        expected_total_energy = (
            float(0x12 * 1000000 + 0x34 * 10000 + 0x56 * 100 + 0x78) / 100
        )

        # Current energy consumption bytes
        body[12] = 0x87
        body[13] = 0x65
        body[14] = 0x43
        body[15] = 0x21
        expected_current_energy = (
            float(0x87 * 1000000 + 0x65 * 10000 + 0x43 * 100 + 0x21) / 100
        )
        # Real-time power bytes
        body[16] = 0x11
        body[17] = 0x22
        body[18] = 0x33
        expected_realtime_power = float(0x11 * 10000 + 0x22 * 100 + 0x33) / 10
        response = MessageACResponse(self.header + body)

        assert hasattr(response, "total_energy_consumption")
        assert response.total_energy_consumption == expected_total_energy
        assert hasattr(response, "current_energy_consumption")
        assert response.current_energy_consumption == expected_current_energy
        assert hasattr(response, "realtime_power")
        assert response.realtime_power == expected_realtime_power

    def test_message_query_c1_0x40(self) -> None:
        """Test Message parse query C1 0x40."""
        self.header[9] = 0x03
        body = bytearray(20)
        body[0] = 0xC1  # Body type
        body[3] = 0x40
        response = MessageACResponse(self.header + body)
        assert not hasattr(response, "total_energy_consumption")
        assert not hasattr(response, "current_energy_consumption")
        assert not hasattr(response, "realtime_power")

    def test_message_query_c1_0x41(self) -> None:
        """Test Message parse query C1 0x41, compressor group data."""
        self.header[9] = 0x03
        body = bytearray(20)
        body[0] = 0xC1  # Body type
        body[3] = 0x41  # group 1
        body[4] = 28  # compressor frequency
        body[5] = 25  # target compressor frequency
        body[7] = 1  # compressor current
        body[8] = 232  # compressor voltage
        body[10] = 71  # T1: (71 - 30) / 2 = 20.5
        body[11] = 38  # T2: (38 - 30) / 2 = 4.0
        body[12] = 102  # T3: (102 - 50) / 2 = 26.0
        body[13] = 88  # T4: (88 - 50) / 2 = 19.0
        body[14] = 36  # TP: 36

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "compressor_frequency")
        assert response.compressor_frequency == 28
        assert hasattr(response, "target_compressor_frequency")
        assert response.target_compressor_frequency == 25
        assert hasattr(response, "compressor_current")
        assert response.compressor_current == 1
        assert hasattr(response, "compressor_voltage")
        assert response.compressor_voltage == 232
        assert hasattr(response, "indoor_ambient_temperature")
        assert response.indoor_ambient_temperature == 20.5
        assert hasattr(response, "indoor_coil_temperature")
        assert response.indoor_coil_temperature == 4.0
        assert hasattr(response, "outdoor_coil_temperature")
        assert response.outdoor_coil_temperature == 26.0
        assert hasattr(response, "outdoor_ambient_temperature")
        assert response.outdoor_ambient_temperature == 19.0
        assert hasattr(response, "discharge_pipe_temperature")
        assert response.discharge_pipe_temperature == 36

    def test_message_query_c1_0x41_short_body(self) -> None:
        """Test Message parse query C1 0x41 with a truncated body."""
        self.header[9] = 0x03
        body = bytearray(6)
        body[0] = 0xC1  # Body type
        body[3] = 0x41  # group 1
        body[4] = 40

        response = MessageACResponse(self.header + body)
        assert getattr(response, "compressor_frequency", None) == 40
        assert getattr(response, "discharge_pipe_temperature", None) == 0
        assert getattr(response, "indoor_ambient_temperature", None) == 0.0
        assert getattr(response, "indoor_coil_temperature", None) == 0.0
        assert getattr(response, "outdoor_coil_temperature", None) == 0.0
        assert getattr(response, "outdoor_ambient_temperature", None) == 0.0

    def test_message_query_c1_0x42(self) -> None:
        """Test Message parse query C1 0x42, indoor fan group data."""
        self.header[9] = 0x03
        body = bytearray(20)
        body[0] = 0xC1  # Body type
        body[3] = 0x42  # group 2
        body[4] = 52  # target indoor fan speed: 52 * 8 = 416
        body[5] = 53  # indoor fan speed: 53 * 8 = 424
        body[8] = 0x10  # water pump running

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "target_indoor_fan_speed")
        assert response.target_indoor_fan_speed == 416
        assert hasattr(response, "indoor_fan_speed")
        assert response.indoor_fan_speed == 424
        assert hasattr(response, "water_pump_running")
        assert response.water_pump_running is True

    def test_message_query_c1_0x42_idle(self) -> None:
        """Test Message parse query C1 0x42 with fan and pump stopped."""
        self.header[9] = 0x03
        body = bytearray(20)
        body[0] = 0xC1  # Body type
        body[3] = 0x42  # group 2

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "indoor_fan_speed")
        assert response.indoor_fan_speed == 0
        assert hasattr(response, "water_pump_running")
        assert response.water_pump_running is False

    def test_message_query_c1_0x42_short_body(self) -> None:
        """Test Message parse query C1 0x42 with a truncated body."""
        self.header[9] = 0x03
        body = bytearray(9)
        body[0] = 0xC1  # Body type
        body[3] = 0x42  # group 2

        response = MessageACResponse(self.header + body)
        assert getattr(response, "indoor_fan_speed", None) == 0
        assert not getattr(response, "water_pump_running", True)

    @pytest.mark.parametrize("group_discriminator", [0x03, 0x43])
    def test_message_query_c1_group_three(self, group_discriminator: int) -> None:
        """Test group 3 response with outdoor fan raw speed data."""
        self.header[9] = 0x03
        body = bytearray(20)
        body[0] = 0xC1  # Body type
        body[3] = group_discriminator
        body[10] = 106  # Current outdoor fan speed: 106 * 8 = 848 RPM.

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "outdoor_fan_speed")
        assert getattr(response, "outdoor_fan_speed", None) == 848

    def test_message_query_c1_0x03_short_body(self) -> None:
        """Test a truncated group 3 response defaults fan speed to zero."""
        self.header[9] = 0x03
        body = bytearray(10)
        body[0] = 0xC1  # Body type
        body[3] = 0x03  # group 3 response discriminator

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "outdoor_fan_speed")
        assert getattr(response, "outdoor_fan_speed", None) == 0

    def test_message_query_c1_0x47(self) -> None:
        """Test Message parse query C1 0x47, compressor power group data."""
        self.header[9] = 0x03
        body = bytearray(20)
        body[0] = 0xC1  # Body type
        body[3] = 0x47  # group 7
        body[10] = 13  # 13 + (1 << 8) = 269 W
        body[11] = 1

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "compressor_power")
        assert getattr(response, "compressor_power", None) == 269

    def test_message_query_c1_0x47_short_body(self) -> None:
        """Test Message parse query C1 0x47 with a truncated body."""
        self.header[9] = 0x03
        body = bytearray(10)
        body[0] = 0xC1  # Body type
        body[3] = 0x47  # group 7

        response = MessageACResponse(self.header + body)
        assert getattr(response, "compressor_power", None) == 0

    def test_captured_c1_0x41_response(self) -> None:
        """Test a complete response captured from model 22390001 subtype 8."""
        frame = bytearray.fromhex(
            "aa29ac00000000000803c12101412b2b0403d6005446736c2600000000000000"
            "00000000000000019e8b",
        )

        response = MessageACResponse(frame)

        assert hasattr(response, "compressor_frequency")
        assert response.compressor_frequency == 43
        assert hasattr(response, "target_compressor_frequency")
        assert response.target_compressor_frequency == 43
        assert hasattr(response, "compressor_current")
        assert response.compressor_current == 3
        assert hasattr(response, "compressor_voltage")
        assert response.compressor_voltage == 214

    def test_short_c1_response_does_not_raise(self) -> None:
        """Test short C1 response ignores a missing group type."""
        self.header[9] = 0x03

        MessageACResponse(self.header + bytearray([0xC1, 0, 0]))

    @pytest.mark.parametrize("group_type", [0x40, 0x41, 0x42, 0x44, 0x45, 0x47])
    def test_recognized_short_c1_response_does_not_raise(
        self,
        group_type: int,
    ) -> None:
        """Test recognized C1 groups ignore fields missing from a short frame."""
        self.header[9] = 0x03
        body = bytearray([0xC1, 0, 0, group_type])

        MessageACResponse(self.header + body + bytearray([0]))

    def test_message_query_bb_0x20(self) -> None:
        """Test Message parse query BB 0x20."""
        self.header[9] = 0x03
        body = bytearray(100)
        body[:6] = bytearray([0xBB, 0, 0, 0, 0, 0x20])  # Set the header and data type
        body[6] = 0b00110001  # Power, dry, boost_mode
        body[7] = 0b01000000  # aux_heating
        body[8] = 0b10000000  # sleep_mode
        body[10] = 0b01000000  # follow_me
        body[11] = 2  # Mode index for BB_AC_MODES
        body[12] = 0x3C  # Target temperature: ((60 - 30) / 2) = 15.0
        body[13] = 127  # Fan speed
        body[31] = 0b01000100  # Timer, eco_mode

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "power")
        assert hasattr(response, "dry")
        assert hasattr(response, "boost_mode")
        assert response.boost_mode is True
        assert hasattr(response, "follow_me")
        assert response.follow_me is True
        assert hasattr(response, "aux_heating")
        assert hasattr(response, "sleep_mode")
        assert hasattr(response, "mode")
        assert response.mode == 1
        assert hasattr(response, "target_temperature")
        assert response.target_temperature == 15.0
        assert hasattr(response, "fan_speed")
        assert response.fan_speed == 127
        assert hasattr(response, "timer")
        assert hasattr(response, "eco_mode")

        body[11] = 10  # Invalid mode index for BB_AC_MODES
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "mode")
        assert response.mode == 0

    def test_message_query_bb_0x11_fresh_air(self) -> None:
        """Test BB basic status parses independent intake and exhaust airflow."""
        self.header[9] = 0x03
        body = bytearray(56)
        body[:6] = bytearray([0xBB, 0, 0, 0, 0, 0x11])
        body[51] = 0x03
        body[52] = 60
        body[53] = 100

        response = MessageACResponse(self.header + body)

        assert hasattr(response, "bb_fresh_air_power")
        assert response.bb_fresh_air_power is True
        assert hasattr(response, "bb_fresh_air_fan_speed")
        assert response.bb_fresh_air_fan_speed == 60
        assert hasattr(response, "bb_fresh_air_exhaust_power")
        assert response.bb_fresh_air_exhaust_power is True
        assert hasattr(response, "bb_fresh_air_exhaust_speed")
        assert response.bb_fresh_air_exhaust_speed == 100

    def test_captured_bb_0x11_fresh_air_response(self) -> None:
        """Test a complete fresh-air response captured from model 23096633."""
        frame = bytearray.fromhex(
            "aa5aac00000000000803bb5000ffff1101800000000057663200000000320001"
            "2800007804523266000400000000000000000000000000000000000000413c64"
            "0000002f000001e00000400003002828003000000000000046b7ef",
        )

        response = MessageACResponse(frame)

        assert hasattr(response, "bb_fresh_air_power")
        assert response.bb_fresh_air_power is True
        assert hasattr(response, "bb_fresh_air_fan_speed")
        assert response.bb_fresh_air_fan_speed == 60
        assert hasattr(response, "bb_fresh_air_exhaust_power")
        assert response.bb_fresh_air_exhaust_power is False
        assert hasattr(response, "bb_fresh_air_exhaust_speed")
        assert response.bb_fresh_air_exhaust_speed == 100

    def test_message_query_bb_0x10(self) -> None:
        """Test Message parse query BB 0x20."""
        self.header[9] = 0x03
        body = bytearray(100)
        body[:6] = bytearray([0xBB, 0, 0, 0, 0, 0x10])  # Set the header and data type
        body[14] = 0x88  # Indoor temperature byte 2
        body[13] = 0x77  # Indoor temperature byte 1
        body[36] = 60  # Indoor humidity
        body[86] = 0x31  # sn8_flag

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "indoor_temperature")
        assert response.indoor_temperature == 349.35
        assert hasattr(response, "indoor_humidity")
        assert response.indoor_humidity == 60
        assert hasattr(response, "sn8_flag")

        body[14] = 0x78  # Indoor temperature byte 2
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "indoor_temperature")
        assert response.indoor_temperature == 308.39

    def test_message_query_bb_0x30(self) -> None:
        """Test Message parse query BB 0x30."""
        self.header[9] = 0x03
        body = bytearray(100)
        body[:6] = bytearray([0xBB, 0, 0, 0, 0, 0x30])  # Set the header and data type
        body[11] = 0x22  # Outdoor temperature byte 1
        body[12] = 0x80  # Outdoor temperature byte 2
        body[16] = 49  # Compressor target frequency
        body[17] = 47  # Compressor actual frequency

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "outdoor_temperature")
        assert response.outdoor_temperature == 328.02
        assert hasattr(response, "target_compressor_frequency")
        assert response.target_compressor_frequency == 49
        assert hasattr(response, "compressor_frequency")
        assert response.compressor_frequency == 47

        body[12] = 0x65  # Outdoor temperature byte 2

        response = MessageACResponse(self.header + body)
        assert hasattr(response, "outdoor_temperature")
        assert response.outdoor_temperature == 258.9

    def test_captured_bb_0x30_frequency_response(self) -> None:
        """Test a complete frequency response captured from model 23096633."""
        frame = bytearray.fromhex(
            "aa6aac00000000000803bb6000ffff3000ff000000a60e8e12433131c000079b"
            "0000000000000000000000630000000000000000000000000000000000000000"
            "0000000000000000000000000000000000000000000000000000000000000000"
            "002f000000000000e5e6df",
        )

        assert len(frame) == frame[1] + 1
        assert len(frame[10:-1]) == frame[11]
        assert calculate(frame[10:-2]) == 0
        assert MessageBase.checksum(frame[1:-1], MessageChecksum.SUM)[0] == frame[-1]

        response = MessageACResponse(frame)

        assert hasattr(response, "target_compressor_frequency")
        assert response.target_compressor_frequency == 49
        assert hasattr(response, "compressor_frequency")
        assert response.compressor_frequency == 49

    @pytest.mark.parametrize("data_type", [0x10, 0x30])
    def test_short_bb_response_does_not_raise(
        self,
        data_type: int,
    ) -> None:
        """Test short BB responses enter parsing without reading absent fields."""
        self.header[9] = 0x03
        body = bytearray(21)
        body[:6] = bytearray([0xBB, 0, 0, 0, 0, data_type])

        response = MessageACResponse(self.header + body + bytearray([0]))

        assert response.used_subprotocol is True
        if data_type == 0x10:
            assert getattr(response, "indoor_humidity", None) == 0
            assert not getattr(response, "sn8_flag", True)

    def test_message_query_bb_unimplemented(self) -> None:
        """Test Message parse query BB unimplemented."""
        self.header[9] = 0x03
        body = bytearray(100)
        body[:6] = bytearray([0xBB, 0, 0, 0, 0, 0x12])  # Set the header and data type
        response = MessageACResponse(self.header + body)
        assert not hasattr(response, "power")

        body[5] = 0x13
        response = MessageACResponse(self.header + body)
        assert not hasattr(response, "power")

    def test_message_query_bb_unknown_subprotocol(self) -> None:
        """Test a BB body with an unknown data type is not parsed further."""
        self.header[9] = 0x03
        body = bytearray(100)
        body[:6] = bytearray([0xBB, 0, 0, 0, 0, 0x99])
        response = MessageACResponse(self.header + body)
        assert response.used_subprotocol is True
        assert not hasattr(response, "power")

    def test_message_query_bb_too_short(self) -> None:
        """Test a BB body shorter than the minimum is not treated as subprotocol."""
        self.header[9] = 0x03
        body = bytearray(10)
        body[:6] = bytearray([0xBB, 0, 0, 0, 0, 0x11])
        response = MessageACResponse(self.header + body)
        assert not hasattr(response, "used_subprotocol")
        assert not hasattr(response, "power")

    def test_message_query_c0_anion(self) -> None:
        """Test anion parsed from C0 body (purifier bit 0x20 in byte 9)."""
        self.header[9] = 0x03
        body = bytearray(24)
        body[0] = 0xC0
        body[9] = 0x20  # purifier/anion bit set
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "anion")
        assert response.anion is True

        body[9] = 0x00
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "anion")
        assert response.anion is False

    def test_message_query_c0_pmv(self) -> None:
        """Test PMV parsed from C0 body (low nibble of byte 14)."""
        self.header[9] = 0x03
        body = bytearray(24)
        body[0] = 0xC0
        body[14] = 0x07  # PMV nibble = 7 → 7*0.5 - 3.5 = 0.0
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "pmv")
        assert response.pmv == 0.0

        body[14] = 0x00  # PMV nibble = 0 → 0*0.5 - 3.5 = -3.5
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "pmv")
        assert response.pmv == -3.5

    def test_message_query_c0_error_code(self) -> None:
        """Test error_code parsed from C0 body byte 16."""
        self.header[9] = 0x03
        body = bytearray(24)
        body[0] = 0xC0
        body[16] = 0x19
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "error_code")
        assert response.error_code == 0x19

        body[16] = 0x00
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "error_code")
        assert response.error_code == 0

    def c0_target_temperature(self, body: bytearray) -> float:
        """Return target_temperature parsed from a C0 response with this body."""
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "target_temperature")
        return float(response.target_temperature)

    def test_captured_c0_target_temperature_below_17(self) -> None:
        """Test a C0 response captured from model 00000Q11 at a 16.5 setpoint.

        Byte 13 (raw 4) carries only the integer part, so 16.0 is expected.
        """
        frame = bytearray.fromhex(
            "aa28ac00000000000803c00191667f7f003f000000583b040061000000000000"
            "000400000000f1d26d",
        )

        response = MessageACResponse(frame)

        assert hasattr(response, "mode")
        assert response.mode == 4
        assert hasattr(response, "target_temperature")
        # (4 & 0x1F) + 12; the byte 2 0.5 flag (0x91) is not used with byte 13
        assert response.target_temperature == 16.0

    def test_message_query_c0_target_temperature_low(self) -> None:
        """Test C0 target temperature below 17 degrees is read from byte 13."""
        self.header[9] = 0x03
        body = bytearray(24)
        body[0] = 0xC0
        body[2] = 0x81  # Mode 4, byte 2 reports 17 (wrong), no 0.5 increment
        body[13] = 0x04  # Target temperature 4 + 12
        assert self.c0_target_temperature(body) == 16.0

        body[2] = 0x91  # Byte 2 0.5 increment flag is not used with byte 13
        assert self.c0_target_temperature(body) == 16.0

        body[2] = 0x83  # Byte 2 reports 19
        body[13] = 0x25  # Full dust bit must not leak into the temperature
        assert self.c0_target_temperature(body) == 17.0

        body[2] = 0x81
        body[13] = 25  # Highest raw value using the +12 offset
        assert self.c0_target_temperature(body) == 37.0

    def test_message_query_c0_target_temperature_high_raw(self) -> None:
        """Test C0 byte 13 raw values above 25 are read as raw - 19 (Lua)."""
        self.header[9] = 0x03
        body = bytearray(24)
        body[0] = 0xC0
        body[2] = 0x81  # Mode 4, byte 2 reports 17, no 0.5 increment
        body[13] = 26
        assert self.c0_target_temperature(body) == 7.0

        body[13] = 31  # Highest value of the 5 bit field
        assert self.c0_target_temperature(body) == 12.0

        body[2] = 0x91  # Byte 2 0.5 increment flag is not used with byte 13
        assert self.c0_target_temperature(body) == 12.0

        body[13] = 0x40 | 26  # Fresh filter timeout bit must not leak
        assert self.c0_target_temperature(body) == 7.0

    def test_message_query_c0_target_temperature_byte_13_unused(self) -> None:
        """Test C0 target temperature stays in byte 2 when byte 13 has no value."""
        self.header[9] = 0x03
        body = bytearray(24)
        body[0] = 0xC0
        body[2] = 0b10011010  # Mode 4, target temperature (10) + 16, 0.5 increment
        body[13] = 0x20  # Only the full dust bit
        assert self.c0_target_temperature(body) == 26.5

    def test_message_b1_error_code(self) -> None:
        """Test error_code parsed from B1 response."""
        self.header[9] = 0x03
        body = bytearray(10)
        body[0] = 0xB1
        body[1] = 0x01  # 1 param
        body[2] = NewProtocolTags.error_code_query & 0xFF
        body[3] = NewProtocolTags.error_code_query >> 8
        body[4] = 0x00  # padding
        body[5] = 0x01  # length
        body[6] = 0x05  # error code 5
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "error_code")
        assert response.error_code == 5

    def test_message_b1_filter_status(self) -> None:
        """Test filter_status parsed from B1 response."""
        self.header[9] = 0x03
        body = bytearray(14)
        body[0] = 0xB1
        body[1] = 0x01  # 1 param
        body[2] = NewProtocolTags.filter_status & 0xFF
        body[3] = NewProtocolTags.filter_status >> 8
        body[4] = 0x00  # padding
        body[5] = 0x05  # length
        body[6] = 0x00  # filter status 1
        body[7] = 0x00  # filter status 2
        body[8] = 0x00  # filter status 3
        body[9] = 0x00  # filter status 4
        body[10] = 0x01  # filter full_dust
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "full_dust")
        assert response.full_dust

    def test_message_b1_sound(self) -> None:
        """Test sound parsed from B1 response (buzzer_all tag)."""
        self.header[9] = 0x03
        body = bytearray(10)
        body[0] = 0xB1
        body[1] = 0x01
        body[2] = NewProtocolTags.buzzer_all & 0xFF
        body[3] = NewProtocolTags.buzzer_all >> 8
        body[4] = 0x00
        body[5] = 0x01
        body[6] = 0x01  # sound on
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "sound")
        assert response.sound is True

        body[6] = 0x00
        response = MessageACResponse(self.header + body)
        assert hasattr(response, "sound")
        assert response.sound is False

    def test_message_b5_notify2_0x7e_temperature_parse(self) -> None:
        """Test 0x7e tag parsing for the model-22013279 temperature layout."""
        self.header[9] = 0x05
        body = bytearray(62)
        body[0] = 0xB5
        body[1] = 0x01
        body[2] = 0x7E
        body[3] = 0x00
        body[4] = 0x38

        # 0x7e payload (56 bytes)
        payload = bytearray(
            [
                0xA0,
                0x1D,  # (_t[1] & 0x3F)/2 + 11.5 -> 26.0
                0x41,
                0x66,
                0x7F,
                0x7F,
                0x00,
                0x00,
                0x00,
                0x04,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x78,
                0x00,
                0x4C,
                0x00,
                0xC0,
                0x00,
                0x00,
                0x00,
                0x00,
                0x64,
                0x00,
                0x64,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x6A,
                0x08,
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
                0x05,
                0x00,
            ],
        )
        body[5 : 5 + len(payload)] = payload

        response = MessageACResponse(self.header + body, new_protocol_temperature=True)
        assert hasattr(response, "has_new_protocol_temperature")
        assert response.has_new_protocol_temperature is True
        assert hasattr(response, "target_temperature")
        assert response.target_temperature == 26.0
        assert hasattr(response, "indoor_temperature")
        assert response.indoor_temperature == 28.8
        assert hasattr(response, "outdoor_temperature")
        assert response.outdoor_temperature is None

    # Captured B5 notifications (issue #1180, model 00000Q1B subtype 44204).
    IECO_NOTIFY_ON = (
        (
            "aa43ac00000000000805b5017e00326a1b40667f7f003f0000000000000000000000000000"
            "0020000000000000000066000000000000006810800000000000006401ee65"
        ),
        (
            "aa43ac00000000000805b5017e00326e1b40667f7f003f0000000000000000000000000000"
            "00200000000000000000660000000000000067178000000000000064de9ece"
        ),
        (
            "aa43ac00000000000805b5017e0032721b40667f7f003f0000000000000000000000000000"
            "00200000000000000000660000000000000067168000000000000064db521a"
        ),
    )
    IECO_NOTIFY_OFF = (
        (
            "aa43ac00000000000805b5017e00326b1b40667f7f003f0000000000000000000000000000"
            "0020000000000000000066000000000000006708000000000000006437ddc8"
        ),
        (
            "aa43ac00000000000805b5017e0032701b40667f7f003f0000000000000000000000000000"
            "002000000000000000006600000000000000670700000000000000647f5306"
        ),
        (
            "aa43ac00000000000805b5017e0032741b40667f7f003f0000000000000000000000000000"
            "002000000000000000006600000000000000670700000000000000645ef77f"
        ),
    )

    def test_message_b5_notify2_0x7e_ieco_state(self) -> None:
        """The iECO switch is bit 0x10 of 0x7e payload byte 41 (issue #1180)."""
        for frame in self.IECO_NOTIFY_ON:
            response = MessageACResponse(bytearray.fromhex(frame))
            assert getattr(response, "ieco_switch", None) is True
        for frame in self.IECO_NOTIFY_OFF:
            response = MessageACResponse(bytearray.fromhex(frame))
            assert getattr(response, "ieco_switch", None) is False

    def test_message_b5_notify2_0x7e_short_payload_has_no_ieco(self) -> None:
        """A 0x7e payload too short to hold the iECO byte reports nothing."""
        self.header[9] = 0x05
        body = bytearray([0xB5, 0x01, 0x7E, 0x00, 0x02, 0xA0, 0x00])
        body += bytearray([0x00])  # + CRC
        response = MessageACResponse(self.header + body)
        assert not hasattr(response, "ieco_switch")

    def test_message_b5_notify2_0x7e_ieco_payload_length_boundary(self) -> None:
        """41 payload bytes hold no iECO byte, 42 do (off-by-one guard)."""
        self.header[9] = 0x05
        for length, expected in ((41, False), (42, True)):
            payload = bytearray(length)
            if length > 41:
                payload[41] = 0x10
            body = bytearray([0xB5, 0x01, 0x7E, 0x00, length]) + payload
            body += bytearray([0x00])  # + CRC
            response = MessageACResponse(self.header + body)
            if expected:
                assert getattr(response, "ieco_switch", None) is True
            else:
                assert not hasattr(response, "ieco_switch")

    def test_message_b5_capabilities_ieco_zero_payload(self) -> None:
        """A 0x00e3 tag with zero value bytes does not advertise iECO."""
        self.header[9] = 0x03
        body = bytearray([0xB5, 0x01, 0xE3, 0x00, 0x02, 0x00, 0x00])
        body += bytearray([0x00])  # + CRC
        response = MessageACResponse(self.header + body)
        caps = getattr(response, "capabilities", {})
        assert caps["ieco"] is False

    def test_message_b5_capabilities_ieco(self) -> None:
        """Capability tag 0x00e3 advertises iECO support (issue #1180)."""
        self.header[9] = 0x03
        body = bytearray([0xB5, 0x02, 0x12, 0x02, 0x01, 0x00])
        body += bytearray([0xE3, 0x00, 0x02, 0x08, 0x08, 0x00, 0x00])  # + CRC
        response = MessageACResponse(self.header + body)
        caps = getattr(response, "capabilities", {})
        assert caps["ieco"] is True
        assert caps["eco"] is False

    def test_message_b5_notify2_0x7e_temperature_parse_fallback(self) -> None:
        """Fallback to legacy byte-3 mapping when byte-1 decoding is out of range."""
        self.header[9] = 0x05
        body = bytearray(62)
        body[0] = 0xB5
        body[1] = 0x01
        body[2] = 0x7E
        body[3] = 0x00
        body[4] = 0x38

        payload = bytearray(
            [
                0xA0,
                0x7F,  # byte-1 mapping would exceed sane range (>40)
                0x41,
                0x64,  # fallback byte-3 mapping -> (100 - 50) / 2 = 25.0
                0x7F,
                0x7F,
                0x00,
                0x00,
                0x00,
                0x04,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x78,
                0x00,
                0x4C,
                0x00,
                0xC0,
                0x00,
                0x00,
                0x00,
                0x00,
                0x64,
                0x00,
                0x64,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x6A,
                0x08,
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
                0x05,
                0x00,
            ],
        )
        body[5 : 5 + len(payload)] = payload

        response = MessageACResponse(self.header + body, new_protocol_temperature=True)
        assert hasattr(response, "target_temperature")
        assert response.target_temperature == 25.0

    def test_message_b5_notify2_0x7e_temperature_parse_fallback_invalid(self) -> None:
        """Fallback to legacy byte-3 mapping when byte-1 decoding is out of range."""
        self.header[9] = 0x05
        body = bytearray(62)
        body[0] = 0xB5
        body[1] = 0x01
        body[2] = 0x7E
        body[3] = 0x00
        body[4] = 0x38

        payload = bytearray(
            [
                0xA0,
                0x7F,  # byte-1 mapping would exceed sane range (>40)
                0x41,
                0x88,  # fallback byte-3 mapping -> (136 - 50) / 2 = 43.0 (>40)
                0x7F,
                0x7F,
                0x00,
                0x00,
                0x00,
                0x04,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x78,
                0x00,
                0x4C,
                0x00,
                0xC0,
                0x00,
                0x00,
                0x00,
                0x00,
                0x64,
                0x00,
                0x64,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x6A,
                0x08,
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
                0x05,
                0x00,
            ],
        )
        body[5 : 5 + len(payload)] = payload

        response = MessageACResponse(self.header + body, new_protocol_temperature=True)
        assert not hasattr(response, "target_temperature")

    def test_message_b5_notify2_0x7e_rejects_invalid_indoor_temperature(
        self,
    ) -> None:
        """Ignore a 0x7e payload whose decoded indoor temperature is invalid."""
        self.header[9] = 0x05
        body = bytearray(62)
        body[0] = 0xB5
        body[1] = 0x01
        body[2] = 0x7E
        body[3] = 0x00
        body[4] = 0x38
        payload = bytearray(56)
        payload[1] = 0x1D  # valid 26.0 C setpoint
        payload[40] = 0x00  # decodes to the reported invalid -25.0 C
        body[5 : 5 + len(payload)] = payload

        response = MessageACResponse(self.header + body, new_protocol_temperature=True)

        assert not hasattr(response, "has_new_protocol_temperature")
        assert not hasattr(response, "target_temperature")
        assert not hasattr(response, "indoor_temperature")
        assert not hasattr(response, "outdoor_temperature")

    def test_message_b5_notify2_0x7e_temperature_too_short(self) -> None:
        """Test the 0x7e tag is ignored when shorter than the expected payload."""
        self.header[9] = 0x05
        body = bytearray(16)
        body[0] = 0xB5
        body[1] = 0x01
        body[2] = 0x7E
        body[3] = 0x00
        body[4] = 0x0A  # length 10, at/below NEW_PROTOCOL_TEMPERATURE_MIN_LENGTH
        body[5 : 5 + 10] = bytearray(10)

        response = MessageACResponse(self.header + body, new_protocol_temperature=True)
        assert not hasattr(response, "has_new_protocol_temperature")
        assert not hasattr(response, "target_temperature")
        assert not hasattr(response, "indoor_temperature")
        assert not hasattr(response, "outdoor_temperature")

    def test_message_b5_notify2_0x7e_ignored_without_temperature_gate(self) -> None:
        """Test the 0x7e tag is ignored without the model-specific gate."""
        self.header[9] = 0x05
        body = bytearray(62)
        body[0] = 0xB5
        body[1] = 0x01
        body[2] = 0x7E
        body[3] = 0x00
        body[4] = 0x38
        payload = bytearray(56)
        payload[1] = 0x1D  # decodes to a plausible 26.0 C setpoint
        payload[40] = 0x6A  # decodes to a plausible 28.8 C indoor temperature
        payload[41] = 0x08
        body[5 : 5 + len(payload)] = payload

        response = MessageACResponse(self.header + body)

        # The payload decodes to in-range temperatures, so only the subtype
        # gate keeps another model's unrelated 0x7e content out.
        assert not hasattr(response, "has_new_protocol_temperature")
        assert not hasattr(response, "target_temperature")
        assert not hasattr(response, "indoor_temperature")
        assert not hasattr(response, "outdoor_temperature")


class TestMessageNewProtocolSetFilter:
    """Test MessageNewProtocolSet for reset filter."""

    @pytest.mark.parametrize(
        ("value", "expected_bytes"),
        [
            (
                True,
                bytearray(
                    [0xB0, 0x04, 0xB8, 0x00, 0x01, 0x01, 0x3D, 0x00, 0x05]
                    + [0x00] * 5
                    + [0x85, 0x00, 0x01, 0x01, 0xCC, 0x00, 0x01, 0x01],
                ),
            ),
            (False, bytearray([0xB0, 0x00])),
        ],
    )
    def test_reset_filter(self, value: bool, expected_bytes: bytearray) -> None:
        """Test reset filter status."""
        msg = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        msg.reset_filter = value
        body = msg.body[:-2]
        assert body == expected_bytes


class TestMessageNewProtocolSetNewFeatures:
    """Test MessageNewProtocolSet for sound and self_clean."""

    @pytest.mark.parametrize(
        ("value", "expected_byte"),
        [(True, 0x01), (False, 0x00)],
    )
    def test_sound_on_off(self, value: bool, expected_byte: int) -> None:
        """Test sound set to on/off sends correct byte."""
        msg = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        msg.sound = value
        body = msg.body
        assert body[0] == 0xB0
        assert body[1] == 0x01
        assert body[2] == NewProtocolTags.buzzer_all & 0xFF
        assert body[3] == NewProtocolTags.buzzer_all >> 8
        assert body[4] == 0x01
        assert body[5] == expected_byte

    @pytest.mark.parametrize(
        ("value", "expected_byte"),
        [(True, 0x01), (False, 0x00)],
    )
    def test_self_clean_on_off(self, value: bool, expected_byte: int) -> None:
        """Test self_clean set to on/off sends correct byte."""
        msg = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        msg.self_clean = value
        body = msg.body
        assert body[0] == 0xB0
        assert body[1] == 0x01
        assert body[2] == NewProtocolTags.self_clean & 0xFF
        assert body[3] == NewProtocolTags.self_clean >> 8
        assert body[4] == 0x01
        assert body[5] == expected_byte


class TestMessageNewProtocolSetPackedValues:
    """Test MessageNewProtocolSet packing of switches and fresh air."""

    @pytest.mark.parametrize(
        ("attribute", "value", "expected_pack"),
        [
            pytest.param(
                "breezeless", True, [0x18, 0x00, 0x01, 0x01], id="breezeless_on"
            ),
            pytest.param(
                "breezeless", False, [0x18, 0x00, 0x01, 0x00], id="breezeless_off"
            ),
            pytest.param(
                "indirect_wind",
                True,
                [0x42, 0x00, 0x01, 0x02],
                id="indirect_wind_on",
            ),
            pytest.param(
                "indirect_wind",
                False,
                [0x42, 0x00, 0x01, 0x01],
                id="indirect_wind_off",
            ),
            pytest.param(
                "prompt_tone", True, [0x1A, 0x00, 0x01, 0x01], id="prompt_tone_on"
            ),
            pytest.param(
                "prompt_tone", False, [0x1A, 0x00, 0x01, 0x00], id="prompt_tone_off"
            ),
            pytest.param(
                "screen_display_alternate",
                True,
                [0x17, 0x00, 0x01, 0x64],
                id="screen_display_alternate_on",
            ),
            pytest.param(
                "screen_display_alternate",
                False,
                [0x17, 0x00, 0x01, 0x00],
                id="screen_display_alternate_off",
            ),
            pytest.param(
                "fresh_air_1",
                bytes([1, 50]),
                [0x33, 0x02, 0x0A, 0x02, 50] + [0x00] * 8,
                id="fresh_air_1_on",
            ),
            pytest.param(
                "fresh_air_1",
                bytes([0, 50]),
                [0x33, 0x02, 0x0A, 0x01, 50] + [0x00] * 8,
                id="fresh_air_1_off",
            ),
            pytest.param(
                "fresh_air_2",
                bytes([1, 50]),
                [0x4B, 0x00, 0x03, 0x01, 50, 0xFF],
                id="fresh_air_2_on",
            ),
            pytest.param(
                "fresh_air_2",
                bytes([0, 50]),
                [0x4B, 0x00, 0x03, 0x00, 50, 0xFF],
                id="fresh_air_2_off",
            ),
        ],
    )
    def test_value_is_packed(
        self,
        attribute: str,
        value: bool | bytes,
        expected_pack: list[int],
    ) -> None:
        """Test a set value is packed as one new-protocol parameter."""
        msg = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        setattr(msg, attribute, value)
        assert msg.body[:-2] == bytearray([0xB0, 0x01, *expected_pack])

    @pytest.mark.parametrize("attribute", ["fresh_air_1", "fresh_air_2"])
    def test_fresh_air_with_wrong_length_is_not_packed(self, attribute: str) -> None:
        """Test fresh air is only packed with both power and fan speed."""
        msg = MessageNewProtocolSet(protocol_version=ProtocolVersion.V1)
        setattr(msg, attribute, bytes([1]))
        assert msg.body[:-2] == bytearray([0xB0, 0x00])


class TestMessageGeneralSetAnion:
    """Test MessageGeneralSet anion (purifier) bit."""

    @pytest.mark.parametrize(
        ("value", "expected_bit"),
        [(True, 0x20), (False, 0x00)],
    )
    def test_anion_bit_in_body(self, value: bool, expected_bit: int) -> None:
        """Test anion sets bit 0x20 in body byte index 8."""
        msg = MessageGeneralSet(protocol_version=ProtocolVersion.V1)
        msg.anion = value
        assert msg._body[8] & 0x20 == expected_bit


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "c000ab287f7f003c0000006b3d0000000000000000005531",
            False,
            id="captured_odd_trailer",
        ),
        pytest.param(
            "c000ab287f7f003c0000006b3d000000000000000000f93d",
            False,
            id="captured_odd_trailer_2",
        ),
        pytest.param(
            "c000a9667f7f00300000006a3d000000000000000000ca34",
            False,
            id="captured_even_trailer",
        ),
        pytest.param(
            "c000a9667f7f00300000006a3d000000000000000000010400",
            True,
            id="flag_on",
        ),
        pytest.param(
            "c000a9667f7f00300000006a3d000000000000000000000400",
            False,
            id="flag_off",
        ),
    ],
)
def test_c0_comfort_mode_ignores_trailer(body: str, expected: bool) -> None:
    """Test the trailer byte of short C0 bodies is not read as comfort mode."""
    data = bytearray.fromhex(body)
    header = bytearray([0xAA, 10 + len(data), 0xAC, 0, 0, 0, 0, 0, 3, 3])
    response = MessageACResponse(header + data + bytearray([0x00]))

    assert getattr(response, "comfort_mode") is expected  # noqa: B009

"""Regression tests for the 711001F5 subtype-one oven."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from midealocal.const import ProtocolVersion
from midealocal.device import MessageResult, MideaDevice, ResponseException
from midealocal.devices.b1 import DeviceAttributes, MideaB1Device
from midealocal.devices.b1.message import (
    OVEN_PROGRAM_RULES,
    MessageQuery,
    MessageQueryOvenStatus,
    MessageQueryX01,
    MessageSetOvenAdjustment,
    MessageSetOvenChildLock,
    MessageSetOvenLight,
    MessageSetOvenPause,
    MessageSetOvenState,
    validate_oven_duration,
    validate_oven_temperature,
)
from midealocal.exceptions import SocketException

CAPTURED_OFF = bytes.fromhex(
    "aa46b100000000000003010000000011000000000000000000ffff00000000000000"
    "000015ffff0000020008080000000000000000000000930200020000000000008000"
    "002199"
)
CAPTURED_ON = bytes.fromhex(
    "aa46b100000000000004010000000011000000000000000000ffff00000000000000"
    "000015ffff000002000c080000000000000000000000940200020000000000008000"
    "002193"
)


def make_device(model: str = "711001F5", subtype: int = 1) -> MideaB1Device:
    """Construct an offline device."""
    device = MideaB1Device(
        name="Oven",
        device_id=1,
        ip_address="192.0.2.1",
        port=6444,
        token="AA",
        key="BB",
        device_protocol=ProtocolVersion.V3,
        model=model,
        subtype=subtype,
    )
    device._available = True
    return device


def frame(
    changes: dict[int, int] | None = None,
    *,
    active: bool = False,
    length: int | None = None,
) -> bytes:
    """Build a synthetic status frame based on the captured idle frame."""
    data = bytearray(CAPTURED_OFF)
    if active:
        changes = {7: 0x53, 8: 1, 9: 1, 14: 110, 31: 3, 34: 0, **(changes or {})}
    for offset, value in (changes or {}).items():
        data[10 + offset] = value
    if length is not None:
        data = data[: 10 + length] + bytearray(1)
    data[1] = len(data) - 1
    data[-1] = (-sum(data[1:-1])) & 0xFF
    return bytes(data)


def confirmed_status(device: MideaB1Device, data: bytes) -> None:
    """Deliver a reply to the outstanding model-specific status query."""
    with patch.object(device, "_pending_query", MessageQueryOvenStatus(0)):
        device.process_message(data)


def test_captured_light() -> None:
    """Query and notification frames both report the cavity light."""
    device = make_device()
    assert device.get_attribute(DeviceAttributes.oven_light) is None
    for data, expected in (
        (CAPTURED_OFF, False),
        (CAPTURED_ON, True),
        (CAPTURED_OFF, False),
    ):
        assert device.process_message(data)[DeviceAttributes.oven_light] is expected
    device.process_message(CAPTURED_ON)
    assert DeviceAttributes.oven_light not in device.process_message(frame(length=33))
    assert device.get_attribute(DeviceAttributes.oven_light) is True


@pytest.mark.parametrize(
    ("model", "subtype"), [("711001F5", 0), ("711001F5", 5), ("711001CJ", 1)]
)
def test_other_variants(model: str, subtype: int) -> None:
    """Other ovens cannot receive these attributes or controls."""
    device = make_device(model, subtype)
    with patch.object(device, "build_send") as send:
        device.process_message(CAPTURED_ON)
        assert DeviceAttributes.oven_light not in device.attributes
        device.set_attribute(DeviceAttributes.oven_light, True)
        assert not device.can_stop_oven
        assert not bool(device.can_adjust_oven_temperature)
        send.assert_not_called()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (False, "aa17b10000000000000202ffff00ffffffffffffffffff3f"),
        (True, "aa17b10000000000000202ffff01ffffffffffffffffff3e"),
    ],
)
def test_light_command(value: bool, expected: str) -> None:
    """Check exact Lua-derived light frames and confirmed readback."""
    device = make_device()
    device.process_message(CAPTURED_OFF)
    with patch.object(device, "build_send") as send:
        device.set_attribute(DeviceAttributes.oven_light, value)
        assert send.call_args.args[0].serialize() == bytes.fromhex(expected)
        assert MessageSetOvenLight(value).serialize() == bytes.fromhex(expected)
        assert device.get_attribute(DeviceAttributes.oven_light) is False


def test_status_and_sentinel() -> None:
    """Decode 16-bit temperatures, durations, flags and missing values."""
    device = make_device()
    result = device.process_message(
        frame(
            {
                7: 0x53,
                8: 1,
                9: 1,
                10: 2,
                11: 3,
                13: 1,
                14: 4,
                15: 0,
                16: 190,
                22: 0,
                23: 4,
                24: 5,
                25: 1,
                26: 1,
                27: 0,
                28: 90,
                31: 3,
                32: 0x61,
                33: 0x3C,
                34: 0x28,
                35: 0x20,
            }
        )
    )
    assert result[DeviceAttributes.program] == "conventional"
    assert result[DeviceAttributes.target_temperature] == 260
    assert result[DeviceAttributes.current_temperature] == 257
    assert result[DeviceAttributes.oven_cooking_duration] == 3723
    assert result[DeviceAttributes.oven_remaining_seconds] == 245
    assert result[DeviceAttributes.oven_child_lock] is True
    assert result[DeviceAttributes.oven_preheat] == "finished"
    assert result[DeviceAttributes.oven_high_temperature_work] is True
    assert result[DeviceAttributes.oven_long_run] is True
    result = device.process_message(frame({13: 255, 14: 255, 15: 255, 16: 255, 9: 255}))
    assert result[DeviceAttributes.target_temperature] is None
    assert result[DeviceAttributes.oven_cooking_duration] is None


def test_child_lock() -> None:
    """The lock is changed only with fresh idle status and confirmed by readback."""
    device = make_device()
    device.process_message(CAPTURED_OFF)
    with patch.object(device, "build_send") as send:
        assert bool(device.can_set_oven_child_lock)
        device.set_attribute(DeviceAttributes.oven_child_lock, True)
        assert (
            send.call_args.args[0].serialize()
            == MessageSetOvenChildLock(True).serialize()
        )
        assert device.get_attribute(DeviceAttributes.oven_child_lock) is False
        assert not bool(device.can_set_oven_child_lock)
        device.process_message(frame({32: 1}))
        assert device.get_attribute(DeviceAttributes.oven_child_lock) is True
        device.process_message(frame({1: 2, 32: 0}))
        assert device.get_attribute(DeviceAttributes.oven_child_lock) is True
        assert not bool(device.can_set_oven_child_lock)
        send.assert_called_once()


@pytest.mark.parametrize(
    "changes",
    [
        {31: 2},
        {32: 1},
        {32: 2},
        {32: 128},
        {33: 0},
        {33: 24},
        {33: 40},
        {33: 72},
        {34: 32},
        {6: 2},
        {5: 33},
        {7: 124, 8: 0},
        {7: 83, 8: 9},
        {4: 1},
        {1: 1},
        {47: 3},
    ],
)
def test_active_interlocks(changes: dict[int, int]) -> None:
    """Do not adjust or stop when the expected safe active status is absent."""
    device = make_device()
    device.process_message(frame(changes, active=True))
    with patch.object(device, "build_send") as send:
        assert not bool(device.can_adjust_oven_temperature)
        assert not bool(device.can_adjust_oven_duration)
        assert not device.can_stop_oven
        assert not device.can_pause_oven
        send.assert_not_called()


def test_active_controls() -> None:
    """Adjust, pause and stop only an active recognised cycle."""
    device = make_device()
    device.process_message(frame(active=True))
    with patch.object(device, "build_send") as send:
        assert bool(device.can_adjust_oven_temperature)
        device.adjust_oven_temperature(120)
        assert (
            send.call_args.args[0].serialize()
            == MessageSetOvenAdjustment("5301", "working", temperature=120).serialize()
        )
        assert device.get_attribute(DeviceAttributes.target_temperature) == 110
        with pytest.raises(SocketException):
            device.adjust_oven_temperature(125)
        confirmed_status(device, frame({14: 120}, active=True))
        device.adjust_oven_duration(1800)
        assert (
            send.call_args.args[0].serialize()
            == MessageSetOvenAdjustment("5301", "working", seconds=1800).serialize()
        )
        confirmed_status(device, frame(active=True))
        device.pause_oven()
        assert send.call_args.args[0].serialize() == MessageSetOvenPause().serialize()
        confirmed_status(device, frame({31: 6}, active=True))
        device.stop_oven()
        assert (
            send.call_args.args[0].serialize()
            == MessageSetOvenState("cancel").serialize()
        )
        assert send.call_count == 4


def test_manufacturer_ranges() -> None:
    """Check range boundaries and mixed temperature increments."""
    for code, rule in OVEN_PROGRAM_RULES.items():
        validate_oven_temperature(code, rule["temperature_default"])
        validate_oven_duration(rule["duration_default"])
        for low, high, step in rule["ranges"]:
            validate_oven_temperature(code, low)
            validate_oven_temperature(code, high)
            if step > 1:
                with pytest.raises(ValueError, match="range or step"):
                    validate_oven_temperature(code, low + 1)
    with pytest.raises(ValueError, match="range or step"):
        validate_oven_temperature("5301", 101)
    with pytest.raises(ValueError, match="whole minute"):
        validate_oven_duration(61)
    with pytest.raises(ValueError, match="Unsupported"):
        MessageSetOvenState("resume")


def test_stale_status() -> None:
    """Reject active changes after timeout, short status or disconnect."""
    device = make_device()
    device.process_message(frame(active=True))
    with patch(
        "midealocal.devices.b1.monotonic",
        return_value=(device._oven_status_at or 0) + 31,
    ):
        assert not bool(device.can_adjust_oven_temperature)
        assert not device.can_stop_oven
    device.process_message(frame(active=True, length=36))
    assert not device.can_stop_oven
    device.process_message(frame(active=True))
    device.set_available(False)
    assert not device.can_stop_oven


def test_exact_control_frames() -> None:
    """Compare the active cooking commands against independent known frames."""
    assert MessageSetOvenAdjustment(
        "5301", "working", temperature=120
    ).body == bytes.fromhex("03 01 01 03 00 00 78")
    assert MessageSetOvenAdjustment(
        "5301", "working", seconds=1800
    ).body == bytes.fromhex("03 01 01 01 00 1e 00")
    assert MessageSetOvenAdjustment(
        "5401", "working", temperature=300, seconds=3720
    ).body == bytes.fromhex("03 01 02 01 01 02 00 03 00 01 2c")
    assert MessageSetOvenState("cancel").body == bytes.fromhex("02 02" + " ff" * 11)
    assert MessageSetOvenPause().body == bytes.fromhex("02 06" + " ff" * 11)
    assert MessageSetOvenChildLock(True).body == bytes.fromhex("02 ff 01" + " ff" * 10)


def test_no_start_or_resume() -> None:
    """Do not offer a command that can initiate cooking from idle or paused."""
    device = make_device()
    device.process_message(CAPTURED_OFF)
    with patch.object(device, "build_send") as send:
        for attr in (
            "power",
            "status",
            "program",
            "oven_preheat",
            "target_temperature",
        ):
            device.set_attribute(attr, True)
        assert not hasattr(device, "start_oven")
        assert not hasattr(device, "resume_oven")
        send.assert_not_called()


def test_clock_query() -> None:
    """Request the clock explicitly and decode the clock response."""
    device = make_device()
    with patch.object(device, "build_send") as send:
        device.request_oven_clock()
        assert send.call_args.args[0].serialize() == bytes.fromhex(
            "aa0bb100000000000003043d"
        )
    data = bytearray.fromhex("aa00b10000000000000304013b3a1700")
    data[1] = len(data) - 1
    data[-1] = (-sum(data[1:-1])) & 0xFF
    result = device.process_message(bytes(data))
    assert result[DeviceAttributes.oven_clock] == "23:58:59"
    assert result[DeviceAttributes.oven_clock_source] == "app"


def test_programme_specific_editing() -> None:
    """Respect different editing states and fixed temperature programmes."""
    device = make_device()
    device.process_message(frame({7: 84, 8: 1, 32: 32}, active=True))
    assert bool(device.can_adjust_oven_temperature)
    assert not bool(device.can_adjust_oven_duration)
    device.process_message(frame({7: 164, 8: 0}, active=True))
    assert not bool(device.can_adjust_oven_temperature)
    assert bool(device.can_adjust_oven_duration)
    device.process_message(frame({7: 162, 8: 0, 14: 140}, active=True))
    assert device.oven_temperature_options == (140, 160, 180, 200, 220, 240)


@pytest.mark.asyncio
@pytest.mark.parametrize("active", [False, True])
async def test_socket_teardown_invalidates_status(active: bool) -> None:
    """The supervisor can close a socket without disabling the device."""
    device = make_device()
    writer = MagicMock()
    writer.wait_closed = AsyncMock()
    device._writer = writer
    status = frame(active=active)
    device.process_message(status)
    assert bool(device.can_stop_oven if active else device.can_set_oven_child_lock)
    await device.close_socket()
    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()
    assert device.available
    assert not bool(device._writer)
    assert not device.can_set_oven_child_lock
    assert not device.can_stop_oven
    assert not device.can_pause_oven
    assert not device.can_adjust_oven_temperature
    assert not device.can_adjust_oven_duration
    with patch.object(device, "build_send") as send:
        device.set_attribute(DeviceAttributes.oven_child_lock, True)
        device.set_attribute(DeviceAttributes.oven_light, True)
        with pytest.raises(SocketException):
            device.stop_oven()
        send.assert_not_called()
    confirmed_status(device, status)
    assert bool(device.can_stop_oven if active else device.can_set_oven_child_lock)


@pytest.mark.asyncio
async def test_connect_invalidates_previous_status() -> None:
    """A new connection cannot inherit write readiness even without teardown."""
    device = make_device()
    device.process_message(frame(active=True))
    assert bool(device.can_stop_oven)
    with patch.object(MideaDevice, "connect", return_value=True) as connect:
        assert await device.connect(check_protocol=True)
        connect.assert_awaited_once_with(check_protocol=True)
    assert device.available
    assert not device.can_stop_oven
    confirmed_status(device, frame(active=True))
    assert bool(device.can_stop_oven)


@pytest.mark.parametrize("message_type", [3, 4])
@pytest.mark.parametrize("active", [False, True])
@pytest.mark.parametrize("door_open", [False, True])
def test_legacy_x00_is_telemetry_only(
    message_type: int, active: bool, door_open: bool
) -> None:
    """Legacy messages retain telemetry but cannot authorise guarded commands."""
    device = make_device()
    body = {0: 0, 1: 3, 6: 1, 7: 15, 16: 0x02 if door_open else 0, 19: 42}
    data = bytearray(frame(body, length=20))
    data[9] = message_type
    data[-1] = (-sum(data[1:-1])) & 0xFF
    for previous_status in (False, True):
        if previous_status:
            device.process_message(frame(active=active))
            assert bool(
                device.can_stop_oven if active else device.can_set_oven_child_lock
            )
        updates = device.process_message(bytes(data))
        assert updates[DeviceAttributes.door] is door_open
        assert updates[DeviceAttributes.status] == "working"
        assert updates[DeviceAttributes.time_remaining] == 75
        assert updates[DeviceAttributes.current_temperature] == 42
        assert DeviceAttributes.oven_light not in updates
        assert device._oven_status_at is None
        assert not device._oven_full_status
        if not previous_status:
            with patch.object(device, "build_send") as send:
                device.set_attribute(DeviceAttributes.oven_light, True)
                device.set_attribute(DeviceAttributes.oven_child_lock, True)
                send.assert_not_called()
        assert not device.can_set_oven_child_lock
        assert not device.can_stop_oven
        assert not device.can_pause_oven
        assert not device.can_adjust_oven_temperature
        assert not device.can_adjust_oven_duration
    device.process_message(frame(active=active))
    assert bool(device.can_stop_oven if active else device.can_set_oven_child_lock)


def test_truncated_legacy_status_invalidates_readiness() -> None:
    """Do not decode incomplete legacy telemetry or retain write readiness."""
    device = make_device()
    device.process_message(frame(active=True))
    assert bool(device.can_stop_oven)
    assert not device.process_message(frame({0: 0}, length=19))
    assert not device.can_stop_oven


@pytest.mark.asyncio
async def test_query_lock_blocks_writes() -> None:
    """Never interleave writes with a connection protocol query."""
    device = make_device()
    device.process_message(CAPTURED_OFF)
    with patch.object(device, "build_send") as send:
        async with device._query_lock:
            assert not device.can_set_oven_child_lock
            device.set_attribute(DeviceAttributes.oven_child_lock, True)
            device.set_attribute(DeviceAttributes.oven_light, True)
            device.process_message(frame(active=True))
            for action in (
                device.pause_oven,
                device.stop_oven,
                device.request_oven_clock,
                lambda: device.adjust_oven_temperature(120),
                lambda: device.adjust_oven_duration(1800),
            ):
                with pytest.raises(SocketException):
                    action()
            send.assert_not_called()
        device.process_message(CAPTURED_OFF)
        device.set_attribute(DeviceAttributes.oven_light, True)
        device.set_attribute(DeviceAttributes.oven_child_lock, True)
        assert send.call_count == 2


def test_unavailable_light_cannot_send() -> None:
    """Reject the light write even if an unavailable device retains a writer."""
    device = make_device()
    device._writer = MagicMock()
    device.process_message(CAPTURED_OFF)
    device.set_available(False)
    with patch.object(device, "build_send") as send:
        device.set_attribute(DeviceAttributes.oven_light, True)
        send.assert_not_called()
        device.set_available(True)
        device.set_attribute(DeviceAttributes.oven_light, True)
        send.assert_not_called()
        device.process_message(CAPTURED_OFF)
        device.set_attribute(DeviceAttributes.oven_light, True)
        send.assert_called_once()


@pytest.mark.parametrize("subtype", [0, 1, 2])
def test_query_matching_is_model_specific(subtype: int) -> None:
    """Do not alter legacy variants' polling or response matching."""
    query = make_device(subtype=subtype).build_query()[1]
    assert isinstance(query, MessageQueryX01)
    assert isinstance(query, MessageQueryOvenStatus) is (subtype == 1)
    if subtype == 1:
        assert query.is_response(CAPTURED_OFF)
        assert not query.is_response(CAPTURED_ON)
        assert not query.is_response(frame({0: 0}))
        assert not query.is_response(frame({0: 4}))
        assert not query.is_response(CAPTURED_OFF[:10])
        assert not query.is_response(CAPTURED_OFF[:-1])
        assert not query.is_response(CAPTURED_OFF[:-1] + bytes([CAPTURED_OFF[-1] ^ 1]))


@pytest.mark.asyncio
async def test_poll_and_write_ordering() -> None:
    """Serialize real refresh calls and demand solicited post-write readback."""
    device = make_device()
    device._appliance_query = False
    device._unsupported_protocol = ["MessageQuery"]
    reader = MagicMock()
    reader.cancelled.return_value = False
    reader.done.return_value = False
    device._reader_task = reader
    old_status = frame(active=True)
    device.process_message(old_status)
    with patch.object(device, "build_send") as send:
        poll = asyncio.create_task(device.refresh_status())
        await asyncio.sleep(0)
        assert not poll.done()
        assert isinstance(device._pending_query, MessageQueryOvenStatus)
        with pytest.raises(SocketException):
            device.adjust_oven_temperature(120)
        send.assert_called_once()
        device.process_message(old_status)
        device._resolve_waiter_or_raise(MessageResult.SUCCESS)
        await poll
        device.adjust_oven_temperature(120)
        assert send.call_count == 2
        assert not device.can_stop_oven
        device.process_message(old_status)
        assert not device.can_stop_oven
        assert not device.can_adjust_oven_temperature
        with pytest.raises(SocketException):
            device.adjust_oven_temperature(125)
        assert send.call_count == 2
        poll = asyncio.create_task(device.refresh_status())
        await asyncio.sleep(0)
        assert not poll.done()
        notification = bytearray(frame({14: 120}, active=True))
        notification[9] = 4
        notification[-1] = (-sum(notification[1:-1])) & 0xFF
        device.process_message(bytes(notification))
        assert not device.can_stop_oven
        assert not poll.done()
        device.process_message(frame({14: 120}, active=True))
        device._resolve_waiter_or_raise(MessageResult.SUCCESS)
        await poll
        assert bool(device.can_adjust_oven_temperature)
        device.adjust_oven_temperature(125)
        assert send.call_count == 4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error", [TimeoutError, ResponseException, asyncio.CancelledError]
)
async def test_ambiguous_poll_disables_writes_until_reconnect(
    error: type[BaseException],
) -> None:
    """Never retry a request without a response ID on the same connection."""
    device = make_device()
    device.process_message(frame(active=True))
    query = MessageQueryOvenStatus(0)
    with (
        patch.object(device, "build_send") as send,
        patch.object(device, "_wait_for_query_response", side_effect=error) as wait,
    ):
        if error is asyncio.CancelledError:
            with pytest.raises(asyncio.CancelledError):
                await device._refresh_query(query, False, [query])
        else:
            assert await device._refresh_query(query, True, [query]) == 1
        send.assert_called_once_with(query)
        wait.assert_awaited_once_with(query)
        device.process_message(frame(active=True))
        assert not device.can_stop_oven
        assert await device._refresh_query(query, False, [query]) == 1
        send.assert_called_once()
    await device.close_socket()
    assert "MessageQueryOvenStatus" not in device._unsupported_protocol
    confirmed_status(device, frame(active=True))
    assert bool(device.can_stop_oven)


def test_post_write_short_or_error_reply_cannot_authorise() -> None:
    """A solicited reply must also meet the existing complete-status checks."""
    device = make_device()
    device.process_message(frame(active=True))
    with patch.object(device, "build_send") as send:
        device.pause_oven()
        for data in (
            frame(active=True, length=36),
            frame({1: 2}, active=True),
        ):
            confirmed_status(device, data)
            assert not device.can_stop_oven
        device.process_message(frame(active=True))
        assert not device.can_stop_oven
        send.assert_called_once()
    confirmed_status(device, frame({31: 6}, active=True))
    assert bool(device.can_stop_oven)


@pytest.mark.asyncio
async def test_x00_telemetry_survives_ambiguous_x01() -> None:
    """Keep the legacy query available without rearming oven write permission."""
    device = make_device()
    device._appliance_query = False
    device.process_message(frame(active=True))
    with (
        patch.object(device, "build_send") as send,
        patch.object(device, "_wait_for_query_response", side_effect=TimeoutError),
    ):
        await device.refresh_status()
        assert send.call_count == 2
        assert isinstance(send.call_args_list[0].args[0], MessageQuery)
        assert isinstance(send.call_args_list[1].args[0], MessageQueryOvenStatus)
        await device.refresh_status()
        assert send.call_count == 3
        assert isinstance(send.call_args.args[0], MessageQuery)
    updates = device.process_message(frame({0: 0, 19: 42}, length=20))
    assert updates[DeviceAttributes.current_temperature] == 42
    device.process_message(frame(active=True))
    assert not device.can_stop_oven


def mock_writer() -> MagicMock:
    """Provide an offline stream writer with an awaitable close."""
    writer = MagicMock()
    writer.wait_closed = AsyncMock()
    return writer


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [TimeoutError, ResponseException])
@pytest.mark.parametrize("requested", [False, True])
async def test_supervisor_recovers_ambiguous_x01(
    error: type[Exception],
    requested: bool,
) -> None:
    """Reconnect automatically and require a fresh solicited status."""
    device = make_device()
    first, second = mock_writer(), mock_writer()
    connections = [
        (asyncio.StreamReader(), first),
        (asyncio.StreamReader(), second),
    ]
    recovered = asyncio.Event()
    queries: list[asyncio.StreamWriter | None] = []

    async def reply(cmd: MessageQuery) -> None:
        if isinstance(cmd, MessageQueryOvenStatus):
            queries.append(device._writer)
            if queries == [first, first]:
                raise error
            if device._writer is second:
                assert not device.can_stop_oven
                device.process_message(frame(active=True))
                assert not device.can_stop_oven
            confirmed_status(device, frame(active=True))

    async def refresh(_now: float) -> None:
        if device._writer is first:
            if requested:
                device._refresh_task = asyncio.create_task(
                    device._run_requested_refresh()
                )
            else:
                await device.refresh_status()
                assert not device.can_stop_oven
        else:
            assert device._writer is second
            recovered.set()

    with (
        patch("asyncio.open_connection", side_effect=connections) as connect,
        patch.object(device, "authenticate", new_callable=AsyncMock),
        patch.object(device, "build_send"),
        patch.object(device, "_wait_for_query_response", side_effect=reply),
        patch.object(device, "_check_refresh", side_effect=refresh),
    ):
        await device.open()
        try:
            await asyncio.wait_for(recovered.wait(), timeout=2)
            assert connect.await_count == 2
            assert queries == [first, first, second]
            first.close.assert_called_once()
            assert device.can_stop_oven
            assert device.can_pause_oven
            assert device.can_adjust_oven_temperature
            assert device.can_adjust_oven_duration
        finally:
            await device.close()


@pytest.mark.asyncio
async def test_failed_probe_preserves_x00_until_reconnect_is_due() -> None:
    """Rate-limit reconnects across sockets without retrying X01 on either."""
    device = make_device()
    device._appliance_query = False
    first, second = mock_writer(), mock_writer()
    device._writer = first

    async def reply(cmd: MessageQuery) -> None:
        if isinstance(cmd, MessageQueryOvenStatus):
            raise TimeoutError

    with (
        patch.object(device, "build_send") as send,
        patch.object(device, "_wait_for_query_response", side_effect=reply),
        patch("midealocal.devices.b1.monotonic", return_value=100) as clock,
    ):
        await device.refresh_status(check_protocol=True)
        first.close.assert_not_called()
        assert "MessageQueryOvenStatus" in device._unsupported_protocol
        await device.refresh_status()
        first.close.assert_called_once()
        assert not bool(device._writer)
        assert "MessageQueryOvenStatus" not in device._unsupported_protocol

        device._writer = second
        device._appliance_query = False
        await device.refresh_status(check_protocol=True)
        for now in (115, 130, 145):
            clock.return_value = now
            await device.refresh_status()
            second.close.assert_not_called()
            assert "MessageQueryOvenStatus" in device._unsupported_protocol
            updates = device.process_message(frame({0: 0, 19: 42}, length=20))
            assert updates[DeviceAttributes.current_temperature] == 42
            device.process_message(frame(active=True))
            assert not device.can_stop_oven

        clock.return_value = 160
        await device.refresh_status()
        second.close.assert_called_once()
        assert not bool(device._writer)
        assert (
            sum(
                isinstance(call.args[0], MessageQueryOvenStatus)
                for call in send.call_args_list
            )
            == 2
        )


@pytest.mark.asyncio
async def test_ambiguous_query_does_not_close_replacement_socket() -> None:
    """A waiter failing after its socket was replaced cannot close the new one."""
    device = make_device()
    first, second = mock_writer(), mock_writer()
    device._writer = first
    query = MessageQueryOvenStatus(0)

    async def reply(_cmd: MessageQuery) -> None:
        device._writer = second
        raise TimeoutError

    with (
        patch.object(device, "build_send"),
        patch.object(device, "_wait_for_query_response", side_effect=reply),
    ):
        assert await device._refresh_query(query, False, [query]) == 1
        assert device._writer is second
        second.close.assert_not_called()
        assert "MessageQueryOvenStatus" not in device._unsupported_protocol

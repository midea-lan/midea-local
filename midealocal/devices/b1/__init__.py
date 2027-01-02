# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Midea local B1 device."""

import asyncio
import logging
from collections.abc import Sequence
from enum import StrEnum
from time import monotonic
from typing import Any, ClassVar, Unpack, override

from midealocal.const import DeviceType
from midealocal.device import MideaDevice, MideaDeviceInitKwargs, ResponseException
from midealocal.exceptions import SocketException
from midealocal.message import ListTypes, MessageRequest, MessageType

from .message import (
    MAX_OVEN_DURATION,
    MIN_OVEN_DURATION,
    OVEN_PROGRAM_RULES,
    OVEN_RECIPE_NAMES,
    X31_SUBTYPE,
    MessageB1Response,
    MessageQuery,
    MessageQueryOvenClock,
    MessageQueryOvenStatus,
    MessageQueryX01,
    MessageQueryX31,
    MessageSetOvenAdjustment,
    MessageSetOvenChildLock,
    MessageSetOvenLight,
    MessageSetOvenPause,
    MessageSetOvenState,
    supports_oven_light,
    validate_oven_duration,
    validate_oven_temperature,
)

_LOGGER = logging.getLogger(__name__)


class DeviceAttributes(StrEnum):
    """Midea local B1 device attribute."""

    door = "door"
    status = "status"
    mode = "mode"
    program = "program"
    time_remaining = "time_remaining"
    current_temperature = "current_temperature"
    target_temperature = "target_temperature"
    tank_ejected = "tank_ejected"
    water_change_reminder = "water_change_reminder"
    water_shortage = "water_shortage"
    oven_light = "oven_light"
    oven_work_status = "oven_work_status"
    oven_program_code = "oven_program_code"
    oven_target_upper = "oven_target_upper"
    oven_target_lower = "oven_target_lower"
    oven_current_upper = "oven_current_upper"
    oven_current_lower = "oven_current_lower"
    oven_cooking_duration = "oven_cooking_duration"
    oven_remaining_seconds = "oven_remaining_seconds"
    oven_child_lock = "oven_child_lock"
    oven_preheat = "oven_preheat"
    oven_fault = "oven_fault"
    oven_high_temperature_lock = "oven_high_temperature_lock"
    oven_high_temperature_work = "oven_high_temperature_work"
    oven_high_temperature = "oven_high_temperature"
    oven_hot_wind = "oven_hot_wind"
    oven_ramadan = "oven_ramadan"
    oven_long_run = "oven_long_run"
    oven_recipe_id = "oven_recipe_id"
    oven_stage_count = "oven_stage_count"
    oven_stage_number = "oven_stage_number"
    oven_controller_version = "oven_controller_version"
    oven_ota = "oven_ota"
    oven_clock = "oven_clock"
    oven_clock_source = "oven_clock_source"
    oven_execution_result = "oven_execution_result"
    oven_probe_active = "oven_probe_active"
    oven_probe_mode = "oven_probe_mode"
    oven_recipe_name = "oven_recipe_name"


OVEN_ATTRIBUTES = (
    DeviceAttributes.oven_work_status,
    DeviceAttributes.oven_program_code,
    DeviceAttributes.oven_target_upper,
    DeviceAttributes.oven_target_lower,
    DeviceAttributes.oven_current_upper,
    DeviceAttributes.oven_current_lower,
    DeviceAttributes.oven_cooking_duration,
    DeviceAttributes.oven_remaining_seconds,
    DeviceAttributes.oven_child_lock,
    DeviceAttributes.oven_preheat,
    DeviceAttributes.oven_fault,
    DeviceAttributes.oven_high_temperature_lock,
    DeviceAttributes.oven_high_temperature_work,
    DeviceAttributes.oven_high_temperature,
    DeviceAttributes.oven_hot_wind,
    DeviceAttributes.oven_ramadan,
    DeviceAttributes.oven_long_run,
    DeviceAttributes.oven_recipe_id,
    DeviceAttributes.oven_stage_count,
    DeviceAttributes.oven_stage_number,
    DeviceAttributes.oven_controller_version,
    DeviceAttributes.oven_ota,
    DeviceAttributes.oven_clock,
    DeviceAttributes.oven_clock_source,
    DeviceAttributes.oven_execution_result,
    DeviceAttributes.oven_probe_active,
    DeviceAttributes.oven_probe_mode,
    DeviceAttributes.oven_recipe_name,
)
OVEN_FULL_FRAME_LENGTH = 61
OVEN_GUARD_FRAME_LENGTH = 46
OVEN_LOCK_FRESHNESS = 60
OVEN_CONTROL_FRESHNESS = 30
OVEN_RECONNECT_INTERVAL = 60


class MideaB1Device(MideaDevice):
    """Midea B1 device.

    The 0TVN50R6 programme names come from
    ``lua/b1/T_0000_B1_0TVN50R6_LATEST.lua``. Subtype 5 programme names
    come from ``lua/b1/T_0000_B1_4.lua``; its ``stero_baking`` spelling
    is normalised to ``stereo_baking``.
    """

    _status: ClassVar[dict[int, str]] = {
        0x01: "standby",
        0x02: "idle",
        0x03: "working",
        0x04: "finished",
        0x05: "delay",
        0x06: "paused",
    }

    _programs_711001f5: ClassVar[dict[tuple[int, int], str]] = {
        (83, 1): "conventional",
        (84, 1): "convection",
        (95, 0): "conventional_fan",
        (102, 0): "radiant_heat",
        (99, 0): "double_grill_fan",
        (103, 0): "double_grill",
        (87, 0): "pizza",
        (82, 1): "bottom_heat",
        (162, 0): "eco",
        (94, 0): "keep_warm",
        (164, 0): "defrost",
        (88, 0): "fermentation",
        (83, 9): "aqua_clean",
        (95, 1): "air_baking",
    }

    _programs_0tvn50r6: ClassVar[dict[int, str]] = {
        0x01: "microwave",
        0x02: "brittle",
        0x20: "pure_steam",
        0x21: "hot_steam",
        0x40: "above_tube",
        0x41: "hot_wind_bake",
        0x42: "underside_tube_hot_wind_bake",
        0x44: "cube_baking",
        0x46: "core_baking",
        0x47: "total_baking",
        0x49: "underside_tube",
        0x4C: "double_tube",
        0x4E: "revolve_bake",
        0x51: "double_upside_tube_fan",
        0x52: "double_tube_fan",
        0x70: "fast_baking",
        0x90: "fast_steam",
        0xA0: "unfreeze",
        0xA1: "unfreeze_t",
        0xB0: "zymosis",
        0xC0: "smart_clean",
        0xC1: "scale_clean",
        0xC2: "metal_sterilize",
        0xC3: "remove_odor",
        0xC4: "dry",
        0xD0: "warm",
        0xE0: "auto_menu",
    }

    _programs_subtype5: ClassVar[dict[int, str]] = {
        0xD0: "keep_warm",
        0x44: "stereo_baking",
        0x47: "whole_baking",
        0x4C: "up_down_baking",
        0xA1: "unfreeze",
        0x41: "hot_air_convection",
        0x4D: "power_saving",
        0x46: "center_baking",
        0x4E: "rotary_baking",
        0xB0: "fermentation",
        0xC4: "stoving",
        0x49: "down_baking",
        0xB1: "pizza",
        0x51: "up_infrared_fan",
    }

    def __init__(
        self,
        **kwargs: Unpack[MideaDeviceInitKwargs],
    ) -> None:
        """Initialize Midea B1 device."""
        super().__init__(
            device_type=DeviceType.B1,
            **kwargs,
            attributes={
                DeviceAttributes.door: False,
                DeviceAttributes.status: None,
                DeviceAttributes.mode: None,
                DeviceAttributes.program: None,
                DeviceAttributes.time_remaining: None,
                DeviceAttributes.current_temperature: None,
                DeviceAttributes.target_temperature: None,
                DeviceAttributes.tank_ejected: False,
                DeviceAttributes.water_change_reminder: False,
                DeviceAttributes.water_shortage: False,
            },
        )

        if supports_oven_light(self.model, self._subtype):
            self._attributes[DeviceAttributes.oven_light] = None
            self._attributes.update(dict.fromkeys(OVEN_ATTRIBUTES))
        if supports_oven_light(self.model, self._subtype):
            self.set_refresh_interval(15)
        self._oven_status_at: float | None = None
        self._oven_full_status = False
        self._oven_light_status_received = False
        self._oven_confirmation_required = False
        self._oven_reconnect_at = 0.0

    def build_query(self) -> list[MessageQuery | MessageQueryX01 | MessageQueryX31]:
        """Midea B1 device build query.

        Some B1 devices report the X00 ``MessageQuery`` as an unsupported
        protocol and never respond to it, leaving the device with no
        working query at all. X01 is included as a fallback - see
        ``MessageQueryX01``/``B1Message01Body``.

        Model 0TVN50R6 and subtype 5 use the X31 queries documented in
        their Lua files, with different request body lengths.
        """
        if self.model == "0TVN50R6" or self._subtype == X31_SUBTYPE:
            return [
                MessageQueryX31(
                    self._message_protocol_version,
                    padded=self.model == "0TVN50R6",
                ),
            ]
        status_query = (
            MessageQueryOvenStatus
            if supports_oven_light(self.model, self._subtype)
            else MessageQueryX01
        )
        return [
            MessageQuery(self._message_protocol_version),
            status_query(self._message_protocol_version),
        ]

    @override
    async def _refresh_query(
        self,
        cmd: MessageRequest,
        check_protocol: bool,
        real_cmds: Sequence[MessageRequest],
    ) -> int:
        """Serialize oven status queries and never retry an ambiguous reply."""
        if not isinstance(cmd, MessageQueryOvenStatus):
            return await super()._refresh_query(cmd, check_protocol, real_cmds)
        name = type(cmd).__name__
        writer = self._writer
        if name in self._unsupported_protocol:
            await self._recover_oven_status_query(writer, check_protocol)
            return int(cmd in real_cmds)
        try:
            self.build_send(cmd)
            await self._wait_for_query_response(cmd)
        except (TimeoutError, ResponseException):
            self._disable_oven_status_query(name, writer)
            await self._recover_oven_status_query(writer, check_protocol)
            return int(cmd in real_cmds)
        except (asyncio.CancelledError, Exception):
            self._disable_oven_status_query(name, writer)
            await self._recover_oven_status_query(writer, check_protocol)
            raise
        return 0

    def _disable_oven_status_query(
        self, name: str, writer: asyncio.StreamWriter | None
    ) -> None:
        if self._writer is writer:
            self._unsupported_protocol.append(name)
            self._require_oven_confirmation()

    async def _recover_oven_status_query(
        self, writer: asyncio.StreamWriter | None, check_protocol: bool
    ) -> None:
        """Recover through the supervisor without repeatedly failing its probe.

        A failed connection probe may still provide X00 telemetry. Defer
        recovery to a normal refresh and limit reconnects across connections.
        """
        if check_protocol or writer is None or self._writer is not writer:
            return
        now = monotonic()
        if now >= self._oven_reconnect_at:
            self._oven_reconnect_at = now + OVEN_RECONNECT_INTERVAL
            await self.close_socket()

    def process_message(self, msg: bytes) -> dict[str, Any]:
        """Midea B1 device process message."""
        message = MessageB1Response(msg, model=self.model, subtype=self._subtype)
        _LOGGER.debug("[%s] Received: %s", self.device_id, message)
        updates = self.update_attributes_from_message(
            message,
            {DeviceAttributes.status: MideaB1Device._status.get},
        )

        mode = getattr(message, "mode", None)
        variant = getattr(message, "program_variant", None)
        if isinstance(mode, int):
            program = None
            if (
                message.body_type == ListTypes.X01
                and self.model == "711001F5"
                and self._subtype in (0, 1)
                and isinstance(variant, int)
            ):
                program = self._programs_711001f5.get((mode, variant))
                if supports_oven_light(self.model, self._subtype):
                    program = {(0x7C, 0): "pyrolytic", (0xA1, 0): "auto_menu"}.get(
                        (mode, variant), program
                    )
            elif message.body_type == ListTypes.X31:
                if self.model == "0TVN50R6":
                    program = self._programs_0tvn50r6.get(mode)
                else:
                    # X31 is only decoded for 0TVN50R6 or X31_SUBTYPE devices.
                    program = self._programs_subtype5.get(mode)
            self._attributes[DeviceAttributes.program] = program
            updates[DeviceAttributes.program.value] = program

        if (
            supports_oven_light(self.model, self._subtype)
            and message.body_type == ListTypes.X01
            and message.message_type in (MessageType.query, MessageType.notify1)
        ):
            if type(updates.get(DeviceAttributes.oven_light)) is bool:
                self._oven_light_status_received = True
            self._oven_full_status = (
                len(msg) >= OVEN_FULL_FRAME_LENGTH
                and updates.get(DeviceAttributes.oven_controller_version) == "2.0.2"
            )
            valid_status = (
                len(msg) >= OVEN_GUARD_FRAME_LENGTH
                and updates.get(DeviceAttributes.oven_execution_result) == "ok"
            )
            if (
                valid_status
                and self._oven_full_status
                and isinstance(self._pending_query, MessageQueryOvenStatus)
                and self._pending_query.is_response(msg)
            ):
                self._oven_confirmation_required = False
            self._oven_status_at = (
                monotonic()
                if valid_status and not self._oven_confirmation_required
                else None
            )
        elif supports_oven_light(self.model, self._subtype) and (
            (
                message.body_type == ListTypes.X00
                and message.message_type in (MessageType.query, MessageType.notify1)
            )
            or updates.get(DeviceAttributes.oven_execution_result) not in (None, "ok")
        ):
            self._invalidate_oven_status()
        return updates

    @property
    def can_set_oven_child_lock(self) -> bool:
        """Return whether a fresh idle status permits changing the child lock."""
        return (
            supports_oven_light(self.model, self._subtype)
            and self._message_protocol_version == 0
            and self.available
            and not self._query_lock.locked()
            and self._oven_full_status
            and self._oven_status_at is not None
            and monotonic() - self._oven_status_at < OVEN_LOCK_FRESHNESS
            and self._attributes.get(DeviceAttributes.oven_work_status)
            in ("idle", "standby")
            and self._attributes.get(DeviceAttributes.door) is False
            and self._attributes.get(DeviceAttributes.oven_fault) is False
            and self._attributes.get(DeviceAttributes.oven_ramadan) is False
            and self._attributes.get(DeviceAttributes.oven_high_temperature_lock)
            is False
            and self._attributes.get(DeviceAttributes.oven_high_temperature_work)
            is False
            and self._attributes.get(DeviceAttributes.oven_high_temperature) is False
            and type(self._attributes.get(DeviceAttributes.oven_child_lock)) is bool
        )

    @property
    def can_pause_oven(self) -> bool:
        """Return whether active cooking can be paused."""
        return (
            (self._oven_manual_control_ready or self._oven_known_recipe_ready)
            and self._attributes.get(DeviceAttributes.oven_work_status) == "working"
            and not self._query_lock.locked()
        )

    def pause_oven(self) -> None:
        """Request a pause and wait for status confirmation."""
        if not self.can_pause_oven:
            raise SocketException("Oven pause unavailable")
        self._send_guarded_oven_command(MessageSetOvenPause())

    @property
    def _oven_safe_control_ready(self) -> bool:
        return (
            supports_oven_light(self.model, self._subtype)
            and self._message_protocol_version == 0
            and self.available
            and self._oven_full_status
            and self._oven_status_at is not None
            and monotonic() - self._oven_status_at < OVEN_CONTROL_FRESHNESS
            and self._attributes.get(DeviceAttributes.oven_execution_result) == "ok"
            and self._attributes.get(DeviceAttributes.oven_stage_count) == 1
            and self._attributes.get(DeviceAttributes.oven_stage_number) == 1
            and all(
                self._attributes.get(key) is False
                for key in (
                    DeviceAttributes.door,
                    DeviceAttributes.oven_fault,
                    DeviceAttributes.oven_child_lock,
                    DeviceAttributes.oven_ramadan,
                    DeviceAttributes.oven_high_temperature_lock,
                    DeviceAttributes.oven_high_temperature_work,
                    DeviceAttributes.oven_high_temperature,
                    DeviceAttributes.oven_probe_active,
                    DeviceAttributes.oven_probe_mode,
                )
            )
        )

    @property
    def _oven_manual_control_ready(self) -> bool:
        return (
            self._oven_safe_control_ready
            and self._attributes.get(DeviceAttributes.oven_program_code)
            in OVEN_PROGRAM_RULES
            and self._attributes.get(DeviceAttributes.oven_recipe_id) is None
        )

    def _invalidate_oven_status(self) -> None:
        self._oven_status_at = None
        self._oven_full_status = False

    def _require_oven_confirmation(self) -> None:
        self._invalidate_oven_status()
        self._oven_confirmation_required = True

    def _send_guarded_oven_command(self, command: MessageRequest) -> None:
        self._require_oven_confirmation()
        self.build_send(command)
        self.request_refresh()

    def _invalidate_oven_connection_status(self) -> None:
        self._require_oven_confirmation()
        self._oven_light_status_received = False

    @override
    async def connect(self, check_protocol: bool = False) -> bool:
        """Require fresh status when establishing a connection."""
        self._invalidate_oven_connection_status()
        return await super().connect(check_protocol=check_protocol)

    @override
    async def close_socket(self) -> None:
        """Discard oven write readiness before closing the connection."""
        self._invalidate_oven_connection_status()
        await super().close_socket()

    @override
    def set_available(self, available: bool = True) -> None:
        """Invalidate oven control status after a disconnect."""
        if not available:
            self._invalidate_oven_connection_status()
        super().set_available(available)

    @property
    def _oven_known_recipe_ready(self) -> bool:
        return (
            self._oven_safe_control_ready
            and self._attributes.get(DeviceAttributes.oven_program_code) == "A100"
            and self._attributes.get(DeviceAttributes.oven_recipe_id)
            in OVEN_RECIPE_NAMES
        )

    @property
    def oven_adjustment_state(self) -> str | None:
        """Return the manufacturer editing state for active cooking."""
        if (
            not self._oven_manual_control_ready
            or self._attributes.get(DeviceAttributes.oven_work_status) != "working"
        ):
            return None
        return {
            "off": "working",
            "preheating": "preheating",
            "finished": "preheatEnd",
        }.get(str(self._attributes.get(DeviceAttributes.oven_preheat)))

    @property
    def oven_temperature_options(self) -> tuple[int, ...]:
        """Return allowed setpoints for the current cooking programme."""
        state = self.oven_adjustment_state
        if state is None:
            return ()
        rule = OVEN_PROGRAM_RULES[self._attributes[DeviceAttributes.oven_program_code]]
        if state not in rule["temperature_editable"]:
            return ()
        return tuple(
            v for lo, hi, step in rule["ranges"] for v in range(lo, hi + 1, step)
        )

    @property
    def can_adjust_oven_temperature(self) -> bool:
        """Return whether the active temperature can be adjusted."""
        value = self._attributes.get(DeviceAttributes.target_temperature)
        return type(value) is int and value in self.oven_temperature_options

    @property
    def can_adjust_oven_duration(self) -> bool:
        """Return whether the active cooking duration can be adjusted."""
        state = self.oven_adjustment_state
        if (
            state is None
            or self._attributes.get(DeviceAttributes.oven_long_run) is not False
        ):
            return False
        rule = OVEN_PROGRAM_RULES[self._attributes[DeviceAttributes.oven_program_code]]
        value = self._attributes.get(DeviceAttributes.oven_cooking_duration)
        return (
            state in rule["duration_editable"]
            and type(value) is int
            and MIN_OVEN_DURATION <= value <= MAX_OVEN_DURATION
        )

    @property
    def can_stop_oven(self) -> bool:
        """Return whether a recognised cooking cycle can be stopped."""
        return (
            self._oven_manual_control_ready or self._oven_known_recipe_ready
        ) and self._attributes.get(DeviceAttributes.oven_work_status) in (
            "working",
            "paused",
        )

    def adjust_oven_temperature(self, temperature: int) -> None:
        """Change the active cooking temperature and await a status report."""
        if not self.can_adjust_oven_temperature or self._query_lock.locked():
            raise SocketException("Oven temperature adjustment unavailable")
        code = self._attributes[DeviceAttributes.oven_program_code]
        validate_oven_temperature(code, temperature)
        if temperature == self._attributes[DeviceAttributes.target_temperature]:
            return
        state = self.oven_adjustment_state
        if state is None:
            raise SocketException("Oven temperature adjustment unavailable")
        frame = MessageSetOvenAdjustment(code, state, temperature=temperature)
        self._send_guarded_oven_command(frame)

    def adjust_oven_duration(self, seconds: int) -> None:
        """Change the active cooking duration and await a status report."""
        if not self.can_adjust_oven_duration or self._query_lock.locked():
            raise SocketException("Oven duration adjustment unavailable")
        validate_oven_duration(seconds)
        if seconds == self._attributes[DeviceAttributes.oven_cooking_duration]:
            return
        state = self.oven_adjustment_state
        if state is None:
            raise SocketException("Oven duration adjustment unavailable")
        frame = MessageSetOvenAdjustment(
            self._attributes[DeviceAttributes.oven_program_code], state, seconds=seconds
        )
        self._send_guarded_oven_command(frame)

    def stop_oven(self) -> None:
        """Request cancellation without changing local status optimistically."""
        if not self.can_stop_oven or self._query_lock.locked():
            raise SocketException("Oven stop unavailable")
        self._send_guarded_oven_command(MessageSetOvenState("cancel"))

    def request_oven_clock(self) -> None:
        """Query the clock without modifying the appliance clock."""
        if (
            not supports_oven_light(self.model, self._subtype)
            or self._message_protocol_version != 0
            or not self.available
            or self._query_lock.locked()
        ):
            raise SocketException("Oven clock query unavailable")
        self.build_send(MessageQueryOvenClock())

    @override
    def _set_attribute(self, attr: str, value: bool | float | str) -> bool:
        """Midea B1 device set attribute."""
        if (
            attr == DeviceAttributes.oven_light
            and supports_oven_light(self.model, self._subtype)
            and self._message_protocol_version == 0
            and self.available
            and self._oven_light_status_received
            and not self._query_lock.locked()
            and type(value) is bool
        ):
            self.build_send(MessageSetOvenLight(value))
            return True
        if (
            attr == DeviceAttributes.oven_child_lock
            and type(value) is bool
            and self.can_set_oven_child_lock
        ):
            self._send_guarded_oven_command(MessageSetOvenChildLock(value))
            return True
        return False


class MideaAppliance(MideaB1Device):
    """Midea B1 appliance."""

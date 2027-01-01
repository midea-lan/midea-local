# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Midea local C3 message."""

from collections.abc import Mapping
from enum import IntEnum
from types import MappingProxyType

from midealocal.const import DeviceType
from midealocal.message import (
    FloatParser,
    IntParser,
    ListTypes,
    MessageBody,
    MessageRequest,
    MessageResponse,
    MessageType,
    WordParser,
)

TEMP_NEG_VALUE = 127
ECO_FUNCTION_STATE_MASK = 0x01
ECO_TIMER_STATE_MASK = 0x02
FAN_SPEED_FACTOR = 10

# Raw 0x10 (UNITPARA) power/energy scaling factors:
# 0.01 kW -> W (* 10) and 0.01 kWh -> kWh (/ 100).
POWER_UNIT_TO_WATTS = 10
ENERGY_UNIT_TO_KWH = 100


class C3SilentLevel(IntEnum):
    """C3 Silent Level."""

    OFF = 0x0
    SILENT = 0x1
    SUPER_SILENT = 0x3


class C3DeviceMode(IntEnum):
    """C3 Device Mode."""

    COOL = 2
    HEAT = 3


class PowerFormats(IntEnum):
    """C3 UNITPARA power/energy analysis formats."""

    # Raw wire values: power x1, energy /1 (legacy / unscaled positional Lua)
    RAW = 1
    # Power in 0.01 kW (x10 -> W), energy in 1 kWh (raw) — verified on 171H120F (#1142)
    POWER_X10 = 2
    # Power in 0.01 kW (x10 -> W), energy in 0.01 kWh (/100 -> kWh) — 120L Lua schema
    POWER_X10_ENERGY_DIV100 = 3


POWER_MULTIPLIER_BY_FORMAT: Mapping[int, int] = MappingProxyType(
    {
        PowerFormats.RAW: 1,
        PowerFormats.POWER_X10: POWER_UNIT_TO_WATTS,
        PowerFormats.POWER_X10_ENERGY_DIV100: POWER_UNIT_TO_WATTS,
    },
)
ENERGY_DIVISOR_BY_FORMAT: Mapping[int, int] = MappingProxyType(
    {
        PowerFormats.RAW: 1,
        PowerFormats.POWER_X10: 1,
        PowerFormats.POWER_X10_ENERGY_DIV100: ENERGY_UNIT_TO_KWH,
    },
)


class MessageC3Base(MessageRequest):
    """C3 message base."""

    def __init__(
        self,
        protocol_version: int,
        message_type: MessageType,
        body_type: ListTypes,
    ) -> None:
        """Initialize C3 message base."""
        super().__init__(
            device_type=DeviceType.C3,
            protocol_version=protocol_version,
            message_type=message_type,
            body_type=body_type,
        )

    @property
    def _body(self) -> bytearray:
        raise NotImplementedError


class MessageQuery(MessageC3Base):
    """C3 message query."""

    def __init__(self, protocol_version: int, body_type: ListTypes) -> None:
        """Initialize C3 message query."""
        super().__init__(
            protocol_version=protocol_version,
            message_type=MessageType.query,
            body_type=body_type,
        )

    @property
    def _body(self) -> bytearray:
        return bytearray([])


class MessageQueryBasic(MessageQuery):
    """C3 Message query basic."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize C3 message query basic."""
        super().__init__(protocol_version, ListTypes.X01)


class MessageQuerySilence(MessageQuery):
    """C3 Message query silence."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize C3 message query silence."""
        super().__init__(protocol_version, ListTypes.X05)


class MessageQueryECO(MessageQuery):
    """C3 Message query ECO."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize C3 message query silence."""
        super().__init__(protocol_version, ListTypes.X07)


class MessageQueryInstall(MessageQuery):
    """C3 Message query INSTALL."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize C3 message query silence."""
        super().__init__(protocol_version, ListTypes.X08)


class MessageQueryDisinfect(MessageQuery):
    """C3 Message query Disinfect."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize C3 message query silence."""
        super().__init__(protocol_version, ListTypes.X09)


class MessageQueryUnitPara(MessageQuery):
    """C3 Message query UNITPARA."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize C3 message query silence."""
        super().__init__(protocol_version, ListTypes.X10)


class MessageQueryHMIPara(MessageQuery):
    """C3 Message query HMIPARA."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize C3 message query silence."""
        super().__init__(protocol_version, ListTypes.X0A)


class MessageSet(MessageC3Base):
    """C3 message set."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize C3 message set."""
        super().__init__(
            protocol_version=protocol_version,
            message_type=MessageType.set,
            body_type=ListTypes.X01,
        )
        self.zone1_power = False
        self.zone2_power = False
        self.dhw_power = False
        self.mode = 0
        self.zone_target_temp = [25.0, 25.0]
        self.dhw_target_temp = 40.0
        self.room_target_temp = 25.0
        self.zone1_curve = False
        self.zone2_curve = False
        self.fast_dhw = False
        self.tbh = False

    @property
    def _body(self) -> bytearray:
        # Byte 1
        zone1_power = 0x01 if self.zone1_power else 0x00
        zone2_power = 0x02 if self.zone2_power else 0x00
        dhw_power = 0x04 if self.dhw_power else 0x00
        # Byte 7
        zone1_curve = 0x01 if self.zone1_curve else 0x00
        zone2_curve = 0x02 if self.zone2_curve else 0x00
        tbh = 0x04 if self.tbh else 0x00
        fast_dhw = 0x08 if self.fast_dhw else 0x00
        room_target_temp = int(self.room_target_temp * 2)
        zone1_target_temp = int(self.zone_target_temp[0])
        zone2_target_temp = int(self.zone_target_temp[1])
        dhw_target_temp = int(self.dhw_target_temp)
        return bytearray(
            [
                zone1_power | zone2_power | dhw_power,
                self.mode,
                zone1_target_temp,
                zone2_target_temp,
                dhw_target_temp,
                room_target_temp,
                zone1_curve | zone2_curve | tbh | fast_dhw,
            ],
        )


class MessageSetSilent(MessageC3Base):
    """C3 message set silent."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize C3 message set silent."""
        super().__init__(
            protocol_version=protocol_version,
            message_type=MessageType.set,
            body_type=ListTypes.X05,
        )
        self.silent_mode = False
        self.silent_level = C3SilentLevel.OFF

    @property
    def _body(self) -> bytearray:
        return bytearray(
            [
                self.silent_level if self.silent_mode else C3SilentLevel.OFF,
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


class MessageSetECO(MessageC3Base):
    """C3 message set eco."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize C3 message set eco."""
        super().__init__(
            protocol_version=protocol_version,
            message_type=MessageType.set,
            body_type=ListTypes.X07,
        )
        self.eco_mode = False

    @property
    def _body(self) -> bytearray:
        eco_mode = 0x01 if self.eco_mode else 0

        return bytearray([eco_mode, 0x00, 0x00, 0x00, 0x00, 0x00])


class MessageSetDisinfect(MessageC3Base):
    """C3 message set Disinfect."""

    def __init__(self, protocol_version: int) -> None:
        """Initialize C3 message set eco."""
        super().__init__(
            protocol_version=protocol_version,
            message_type=MessageType.set,
            body_type=ListTypes.X09,
        )
        self.disinfect = False

    @property
    def _body(self) -> bytearray:
        disinfect = 0x01 if self.disinfect else 0

        return bytearray([disinfect, 0x00, 0x00, 0x00])


class C3BasicBody(MessageBody):
    """C3 Basic message body."""

    def __init__(self, body: bytearray, data_offset: int = 0) -> None:
        """Initialize C3 message body."""
        super().__init__(body)
        # BodyBytes 1
        self.zone1_power = body[data_offset + 0] & 0x01 > 0
        self.zone2_power = body[data_offset + 0] & 0x02 > 0
        self.dhw_power = body[data_offset + 0] & 0x04 > 0
        self.zone1_curve = body[data_offset + 0] & 0x08 > 0
        self.zone2_curve = body[data_offset + 0] & 0x10 > 0
        self.tbh = body[data_offset + 0] & 0x20 > 0
        self.fast_dhw = body[data_offset + 0] & 0x40 > 0
        self.remote_onoff = body[data_offset + 0] & 0x80 > 0
        # BodyBytes 2
        self.heat = body[data_offset + 1] & 0x01 > 0
        self.cool = body[data_offset + 1] & 0x02 > 0
        self.dhw = body[data_offset + 1] & 0x04 > 0
        self.double_zone = body[data_offset + 1] & 0x08 > 0
        self.zone_temp_type = [
            body[data_offset + 1] & 0x10 > 0,
            body[data_offset + 1] & 0x20 > 0,
        ]
        self.room_thermal_support = body[data_offset + 1] & 0x40 > 0
        self.room_thermal_state = body[data_offset + 1] & 0x80 > 0
        # BodyBytes 3
        self.time_set = body[data_offset + 2] & 0x01 > 0
        self.silent_mode = body[data_offset + 2] & 0x02 > 0
        self.holiday_on = body[data_offset + 2] & 0x04 > 0
        self.eco_mode = body[data_offset + 2] & 0x08 > 0
        self.zone_terminal_type = body[data_offset + 2]
        # BodyBytes 4
        self.mode = body[data_offset + 3]
        self.mode_auto = body[data_offset + 4]
        # zone1, zone2
        self.zone_target_temp = [
            float(body[data_offset + 5]),
            float(body[data_offset + 6]),
        ]
        self.dhw_target_temp = float(body[data_offset + 7])
        self.room_target_temp = float(body[data_offset + 8] / 2)
        # zone1, zone2
        self.zone_heating_temp_max = [
            float(body[data_offset + 9]),
            float(body[data_offset + 13]),
        ]
        self.zone_heating_temp_min = [
            float(body[data_offset + 10]),
            float(body[data_offset + 14]),
        ]
        self.zone_cooling_temp_max = [
            float(body[data_offset + 11]),
            float(body[data_offset + 15]),
        ]
        self.zone_cooling_temp_min = [
            float(body[data_offset + 12]),
            float(body[data_offset + 16]),
        ]
        self.room_temp_max = float(body[data_offset + 17] / 2)
        self.room_temp_min = float(body[data_offset + 18] / 2)
        self.dhw_temp_max = float(body[data_offset + 19])
        self.dhw_temp_min = float(body[data_offset + 20])
        self.tank_actual_temperature = float(body[data_offset + 21])
        self.error_code = body[data_offset + 22]
        self.tbh_control = body[data_offset + 23] & 0x80 > 0
        self.SysEnergyAnaEN = body[data_offset + 23] & 0x20 > 0
        self.HMIEnergyAnaSetEN = body[data_offset + 23] & 0x40 > 0


class C3EnergyBody(MessageBody):
    """C3 Energy MSG_TYPE_UP_POWER4 message body."""

    def __init__(self, body: bytearray, data_offset: int = 0) -> None:
        """Initialize C3 notify1 message body."""
        super().__init__(body)
        status_byte = body[data_offset]
        # bit0
        self.status_heating = (status_byte & 0x01) > 0
        # bit1
        self.status_cool = (status_byte & 0x02) > 0
        # bit2
        self.status_dhw = (status_byte & 0x04) > 0
        # bit3
        self.status_tbh = (status_byte & 0x08) > 0
        # bit4
        self.status_ibh = (status_byte & 0x10) > 0
        # total_energy_consumption
        self.total_energy_consumption = (
            (body[data_offset + 1] << 24)
            + (body[data_offset + 2] << 16)
            + (body[data_offset + 3] << 8)
            + (body[data_offset + 4])
        )
        # total_produced_energy
        self.total_produced_energy = (
            (body[data_offset + 5] << 24)
            + (body[data_offset + 6] << 16)
            + (body[data_offset + 7] << 8)
            + (body[data_offset + 8])
        )
        base_value = body[data_offset + 9]
        self.outdoor_temperature = float(
            (base_value - 256) if base_value > TEMP_NEG_VALUE else base_value,
        )  # outdoor_temperature is t4
        self.zone1_temp_set = float(body[data_offset + 10])
        self.zone2_temp_set = float(body[data_offset + 11])
        self.t5s = body[data_offset + 12]
        self.tas = body[data_offset + 13]


class C3SilenceBody(MessageBody):
    """C3 Silence message body."""

    def __init__(self, body: bytearray, data_offset: int = 0) -> None:
        """Initialize C3 query silence message body."""
        super().__init__(body)
        self.silent_mode = body[data_offset] & 0x1 > 0
        self.silent_level = C3SilentLevel(
            (body[data_offset] & 0x1) + ((body[data_offset] & 0x8) >> 2)
            if self.silent_mode
            else C3SilentLevel.OFF.value,
        ).name
        # Message protocol information:
        # silence_function_state: Byte 1, BIT 0
        # silence_timer1_state: Byte 1, BIT 1
        # silence_timer2_state: Byte 1, BIT 2
        # silence_function_level: Byte 1, BIT 3
        # silence_timer1_starthour: Byte 2
        # silence_timer1_startmin: Byte 3
        # silence_timer1_endhour: Byte 4
        # silence_timer1_endmin: Byte 5
        # silence_timer2_starthour: Byte 6
        # silence_timer2_startmin: Byte 7
        # silence_timer2_endhour: Byte 8
        # silence_timer2_endmin: Byte 9


class C3ECOBody(MessageBody):
    """C3 ECO message body."""

    def __init__(self, body: bytearray, data_offset: int = 0) -> None:
        """Initialize C3 ECO message body."""
        super().__init__(body)
        self.eco_function_state = (
            len(body) > data_offset and body[data_offset] & ECO_FUNCTION_STATE_MASK > 0
        )
        self.eco_timer_state = (
            len(body) > data_offset and body[data_offset] & ECO_TIMER_STATE_MASK > 0
        )
        # same bit MessageSetECO writes; absent byte must not clear the Basic value
        if len(body) > data_offset:
            self.eco_mode = self.eco_function_state


class C3DisinfectBody(MessageBody):
    """C3 Disinfect message body."""

    def __init__(self, body: bytearray, data_offset: int = 0) -> None:
        """Initialize C3 Disinfect message body."""
        super().__init__(body)
        self.disinfect = body[data_offset] & 0x01 > 0
        self.disinfect_run = body[data_offset] & 0x02 > 0
        self.disinfect_set_weekday = body[data_offset + 1]
        self.disinfect_start_hour = body[data_offset + 2]
        self.disinfect_start_minutes = body[data_offset + 3]


class C3UnitParaBody(MessageBody):
    """C3 UnitPara message body."""

    def __init__(
        self,
        body: bytearray,
        analysis_method: int = PowerFormats.RAW,
    ) -> None:
        """Initialize C3 UnitPara message body."""
        power_multiplier = POWER_MULTIPLIER_BY_FORMAT.get(analysis_method, 1)
        energy_divisor = ENERGY_DIVISOR_BY_FORMAT.get(analysis_method, 1)
        super().__init__(
            body,
            [
                IntParser("comp_run_freq", 1),
                IntParser("unit_mode_run", 2),
                # Fan speed is byte 3 scaled by 10; byte 4 is the machine version.
                IntParser(
                    "fan_speed",
                    3,
                    transform_func=lambda x: x * FAN_SPEED_FACTOR,
                ),
                IntParser("fg_capacity_need", 6),
                IntParser("temp_t3", 7),
                IntParser("temp_t4", 8),
                # T4 is the outdoor ambient temperature (signed byte). The 0x04 message
                # carries it too, but that one is only pushed on compressor start/stop.
                FloatParser(
                    "outdoor_temperature",
                    8,
                    transform_func=lambda x: x - 256 if x > TEMP_NEG_VALUE else x,
                ),
                IntParser("temp_tp", 9),
                IntParser("temp_tw_in", 10),
                IntParser("temp_tw_out", 11),
                IntParser("temp_tsolar", 12),
                IntParser("hydbox_subtype", 13),
                IntParser("fg_usb_info_connect", 14),
                # self.usb_index_max  body[15]
                IntParser("odu_comp_current", 17),
                WordParser("odu_voltage", 18),
                WordParser("exv_current", 20),
                IntParser("odu_model", 22),
                # self.unit_online_num  body[23]
                # self.current_code  body[24]
                IntParser("temp_t1", 34),
                IntParser("temp_tw2", 35),
                IntParser("temp_t2", 36),
                IntParser("temp_t2b", 37),
                IntParser("temp_t5", 38),
                IntParser("temp_ta", 39),
                IntParser("temp_tb_t1", 40),
                IntParser("temp_tb_t2", 41),
                IntParser("hydrobox_capacity", 42),
                WordParser("pressure_high", 43),
                WordParser("pressure_low", 45),
                IntParser("temp_th", 47),
                IntParser("machine_type", 48),
                IntParser("odu_target_fre", 49),
                IntParser("dc_current", 50),
                IntParser("temp_tf", 52),
                IntParser("idu_t1s1", 53),
                IntParser("idu_t1s2", 54),
                WordParser("water_flower", 55),
                IntParser("odu_plan_vol_lmt", 57),
                IntParser(
                    "current_unit_capacity",
                    58,
                    length_in_bytes=2,
                    first_upper=True,
                    transform_func=lambda x: x * power_multiplier,
                ),
                IntParser("sphera_ahs_voltage", 60),
                IntParser("temp_t4a_ver", 61),
                WordParser("water_pressure", 62),
                IntParser("room_rel_hum", 64),
                IntParser("pwm_pump_out", 65),
                FloatParser(
                    "total_electricity0",
                    67,
                    length_in_bytes=4,
                    first_upper=True,
                    transform_func=lambda x: x / energy_divisor,
                ),
                # Same counter as the pushed 0x04 total_energy_consumption (the only
                # energy attribute HA maps to a sensor). Mirror it for devices that
                # never push 0x04. Only for unscaled formats: 0x04 applies no divisor.
                *(
                    [
                        FloatParser(
                            "total_energy_consumption",
                            67,
                            length_in_bytes=4,
                            first_upper=True,
                        ),
                    ]
                    if energy_divisor == 1
                    else []
                ),
                FloatParser(
                    "total_thermal0",
                    71,
                    length_in_bytes=4,
                    first_upper=True,
                    transform_func=lambda x: x / energy_divisor,
                ),
                FloatParser(
                    "heat_elec_total_consum0",
                    75,
                    length_in_bytes=4,
                    first_upper=True,
                    transform_func=lambda x: x / energy_divisor,
                ),
                FloatParser(
                    "heat_elec_total_capacity0",
                    79,
                    length_in_bytes=4,
                    first_upper=True,
                    transform_func=lambda x: x / energy_divisor,
                ),
                IntParser(
                    "instant_power0",
                    83,
                    length_in_bytes=2,
                    first_upper=True,
                    transform_func=lambda x: x * power_multiplier,
                ),
                IntParser(
                    "instant_renew_power0",
                    85,
                    length_in_bytes=2,
                    first_upper=True,
                    transform_func=lambda x: x * power_multiplier,
                ),
                FloatParser(
                    "total_renew_power0",
                    87,
                    length_in_bytes=4,
                    first_upper=True,
                    transform_func=lambda x: x / energy_divisor,
                ),
            ],
        )


class MessageC3Response(MessageResponse):
    """C3 message response."""

    def __init__(
        self,
        message: bytes,
        power_analysis_method: int = PowerFormats.RAW,
    ) -> None:
        """Initialize C3 message response."""
        super().__init__(bytearray(message))
        if (
            self.message_type
            in [MessageType.set, MessageType.notify1, MessageType.query]
            and self.body_type == ListTypes.X01
        ) or self.message_type == MessageType.notify2:
            self.set_body(C3BasicBody(super().body, data_offset=1))
        elif (
            self.message_type == MessageType.notify1 and self.body_type == ListTypes.X04
        ):
            self.set_body(C3EnergyBody(super().body, data_offset=1))
        elif self.message_type == MessageType.query and self.body_type == ListTypes.X05:
            self.set_body(C3SilenceBody(super().body, data_offset=1))
        elif self.body_type == ListTypes.X07:
            self.set_body(C3ECOBody(super().body, data_offset=1))
        elif self.body_type == ListTypes.X09:
            self.set_body(C3DisinfectBody(super().body, data_offset=1))
        elif self.body_type == ListTypes.X10:
            self.set_body(
                C3UnitParaBody(super().body, analysis_method=power_analysis_method),
            )
        self.set_attr()

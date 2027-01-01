# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Test per-model climate exceptions."""

import pytest

from midealocal.const import ProtocolVersion
from midealocal.devices.ac import DeviceAttributes, MideaACDevice
from midealocal.devices.c3 import DeviceAttributes as C3DeviceAttributes
from midealocal.devices.c3 import MideaC3Device
from midealocal.devices.c3.message import MessageC3Response
from midealocal.message import MessageBase, MessageChecksum

# C1 power data captured from a 00000Q11 split unit (#997).
_Q11_ENERGY_DATA = bytearray.fromhex("00001e56 00000000 00000000 000050 0001da")

_C3_171H120F_UNITPARA_BODY = bytearray.fromhex(
    "101b0334020900080b261e1f7f070000000300e800e01e010000000000008150"
    "20681f191f2419197f7f6407da006408032a073914ffff000000000000000000"
    "0000630000003500000000000000350000000000f20000000000000000001a18",
)


@pytest.fixture
def device(request: pytest.FixtureRequest) -> MideaACDevice:
    """AC device of the parametrized model."""
    return MideaACDevice(
        name="Test Device",
        device_id=1,
        ip_address="192.168.1.1",
        port=12345,
        token="AA",
        key="BB",
        device_protocol=ProtocolVersion.V3,
        model=request.param,
        subtype=1,
    )


def _c1_power_response(energy_data: bytearray) -> bytes:
    """Wrap C1 0x44 energy data in a complete query frame.

    The data holds three 4-byte energy counters, then 3 bytes of realtime power.
    """
    body = bytearray([0xC1, 0x21, 0x01, 0x44]) + energy_data
    header = bytearray([0xAA, 0, 0xAC, 0, 0, 0, 0, 0, 1, 3])
    header[1] = len(header) + len(body)
    frame = header + body
    frame.extend(MessageBase.checksum(frame[1:], MessageChecksum.SUM))
    return bytes(frame)


@pytest.mark.parametrize(
    ("device", "energy_data", "expected_energy", "expected_power"),
    [
        pytest.param(
            "00000Q16",
            bytearray.fromhex("0000012c 00000000 00000000 0005dc"),
            3.0,
            150.0,
            id="00000Q16",
        ),
        pytest.param(
            "00000Q1B",
            bytearray.fromhex("000033ca 00000000 00000000 000032"),
            132.58,
            5.0,
            id="00000Q1B",
        ),
        pytest.param(
            "00000Q1F",
            bytearray.fromhex("0000012c 00000000 00000000 002422"),
            1.32,
            242.2,
            id="00000Q1F",
        ),
        pytest.param("test_model", _Q11_ENERGY_DATA, 24.56, 5.0, id="default"),
    ],
    indirect=["device"],
)
def test_power_analysis_method_exception(
    device: MideaACDevice,
    energy_data: bytearray,
    expected_energy: float,
    expected_power: float,
) -> None:
    """Test the power format each model decodes with (BCD by default)."""
    device.process_message(_c1_power_response(energy_data))

    assert device.attributes[DeviceAttributes.total_energy_consumption] == (
        expected_energy
    )
    assert device.attributes[DeviceAttributes.realtime_power] == expected_power


@pytest.mark.parametrize("device", ["00000Q18"], indirect=True)
def test_energy_counters_unsupported_exception(device: MideaACDevice) -> None:
    """Test unusable C1 energy counters are not exposed (captured from a 00000Q18)."""
    device.process_message(
        _c1_power_response(bytearray.fromhex("01577920 00000000 00000000 000000")),
    )

    assert DeviceAttributes.total_energy_consumption not in device.attributes
    assert DeviceAttributes.total_operating_consumption not in device.attributes
    assert DeviceAttributes.current_energy_consumption not in device.attributes
    assert DeviceAttributes.realtime_power not in device.attributes


def _c3_unitpara_response(body: bytearray) -> bytes:
    """Wrap a C3 0x10 UNITPARA body in a complete query frame."""
    header = bytearray([0xAA, 0, 0xC3, 0, 0, 0, 0, 0, 0, 3])
    header[1] = len(header) + len(body)
    frame = header + body
    frame.extend(MessageBase.checksum(frame[1:], MessageChecksum.SUM))
    return bytes(frame)


@pytest.mark.parametrize(
    ("model", "subtype", "expected_power", "expected_energy"),
    [
        pytest.param("171H120F", 0, 2420, 53.0, id="171H120F"),
        pytest.param("17100003", 0, 2420, 0.53, id="17100003"),
        pytest.param("test_model", 0, 242, 53.0, id="default"),
    ],
)
def test_c3_power_analysis_method_exception(
    model: str,
    subtype: int,
    expected_power: int,
    expected_energy: float,
) -> None:
    """Test C3 UNITPARA power/energy scaling exceptions on captured payloads."""
    device = MideaC3Device(
        name="Test Device",
        device_id=1,
        ip_address="192.168.1.1",
        port=12345,
        token="AA",
        key="BB",
        device_protocol=ProtocolVersion.V3,
        model=model,
        subtype=subtype,
    )
    frame = _c3_unitpara_response(_C3_171H120F_UNITPARA_BODY)
    device.process_message(frame)
    response = MessageC3Response(frame, device._power_analysis_method)

    assert device.attributes[C3DeviceAttributes.instant_power0] == expected_power
    assert hasattr(response, "total_electricity0")
    assert response.total_electricity0 == expected_energy
    assert hasattr(response, "heat_elec_total_consum0")
    assert response.heat_elec_total_consum0 == expected_energy


@pytest.mark.parametrize("device", ["00000Q18"], indirect=True)
def test_realtime_power_unsupported_exception(device: MideaACDevice) -> None:
    """Test realtime power is not exposed (00000Q18 sends 0 W while cooling)."""
    device.process_message(
        _c1_power_response(bytearray.fromhex("0052090267000000000007c5000000")),
    )

    assert DeviceAttributes.realtime_power not in device.attributes


@pytest.mark.parametrize(
    ("energy_data", "expected_energy", "expected_power"),
    [
        pytest.param(
            bytearray.fromhex("000013dd 00000000 00000000 0003c0"),
            50.85,
            96.0,
            id="960",
        ),
        pytest.param(
            bytearray.fromhex("000013de 00000000 00000000 00041a"),
            50.86,
            105.0,
            id="1050",
        ),
    ],
)
def test_q1e_power_analysis_method_exception(
    energy_data: bytearray,
    expected_energy: float,
    expected_power: float,
) -> None:
    """Test 00000Q1E subtype 44204 decodes C1 power data as binary (#1185)."""
    device = MideaACDevice(
        name="Test Device",
        device_id=1,
        ip_address="192.168.1.1",
        port=12345,
        token="AA",
        key="BB",
        device_protocol=ProtocolVersion.V3,
        model="00000Q1E",
        subtype=44204,
    )
    device.process_message(_c1_power_response(energy_data))

    assert device.attributes[DeviceAttributes.total_energy_consumption] == (
        expected_energy
    )
    assert device.attributes[DeviceAttributes.realtime_power] == expected_power


def test_q1f_44204_bcd_energy() -> None:
    """Test 00000Q1F subtype 44204 units sending BCD energy decode as BCD."""
    device = MideaACDevice(
        name="Test Device",
        device_id=1,
        ip_address="192.168.1.1",
        port=12345,
        token="AA",
        key="BB",
        device_protocol=ProtocolVersion.V3,
        model="00000Q1F",
        subtype=44204,
    )
    # Captured B5 reply from 00000Q1F (subtype 44204) with b5_electricity = 1.
    device.process_message(
        bytes.fromhex(
            "aa29ac00000000000303b5071202010113020101140201011502010116020101170201001a020101dedb",
        ),
    )
    # Captured C1 0x44 BCD rollover: 99.91 kWh -> 100.05 kWh -> 117.94 kWh.
    device.process_message(
        _c1_power_response(bytearray.fromhex("00009991 00000000 00000000 000000")),
    )
    assert device.attributes[DeviceAttributes.total_energy_consumption] == 99.91
    assert device.attributes[DeviceAttributes.realtime_power] == 0.0

    device.process_message(
        _c1_power_response(bytearray.fromhex("00010005 00000000 00000000 000000")),
    )
    assert device.attributes[DeviceAttributes.total_energy_consumption] == 100.05

    device.process_message(
        _c1_power_response(bytearray.fromhex("00011794 00000000 00000000 000000")),
    )
    assert device.attributes[DeviceAttributes.total_energy_consumption] == 117.94


def test_q1f_44204_binary_decimal_only_first_frame() -> None:
    """Test 00000Q1F subtype 44204 decodes decimal-only binary frames on first reply."""
    device = MideaACDevice(
        name="Test Device",
        device_id=1,
        ip_address="192.168.1.1",
        port=12345,
        token="AA",
        key="BB",
        device_protocol=ProtocolVersion.V3,
        model="00000Q1F",
        subtype=44204,
    )
    # Without b5_electricity == 1, the binary exception applies immediately even
    # when the first frame contains only decimal nibbles (0-9).
    device.process_message(
        _c1_power_response(bytearray.fromhex("00000130 00000000 00000000 002422")),
    )
    assert device.attributes[DeviceAttributes.total_energy_consumption] == 3.04
    assert device.attributes[DeviceAttributes.realtime_power] == 925.0


def test_q1f_44204_binary_autodetect_and_latch() -> None:
    """Test 00000Q1F subtype 44204 with b5_electricity=1 latches binary on A-F."""
    device = MideaACDevice(
        name="Test Device",
        device_id=1,
        ip_address="192.168.1.1",
        port=12345,
        token="AA",
        key="BB",
        device_protocol=ProtocolVersion.V3,
        model="00000Q1F",
        subtype=44204,
    )
    device.process_message(
        bytes.fromhex(
            "aa29ac00000000000303b5071202010113020101140201011502010116020101170201001a020101dedb",
        ),
    )
    # Non-BCD hex nibble (0xC) in total_energy_consumption triggers binary mode.
    device.process_message(
        _c1_power_response(bytearray.fromhex("0000012c 00000000 00000000 002422")),
    )
    assert device.attributes[DeviceAttributes.total_energy_consumption] == 3.0
    assert device.attributes[DeviceAttributes.realtime_power] == 925.0

    # Subsequent all-decimal-nibble frame stays latched in binary mode.
    device.process_message(
        _c1_power_response(bytearray.fromhex("00000130 00000000 00000000 002422")),
    )
    assert device.attributes[DeviceAttributes.total_energy_consumption] == 3.04
    assert device.attributes[DeviceAttributes.realtime_power] == 925.0

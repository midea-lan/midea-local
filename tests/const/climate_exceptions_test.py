# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Test per-model climate exceptions."""

import pytest

from midealocal.const import ProtocolVersion
from midealocal.devices.ac import DeviceAttributes, MideaACDevice
from midealocal.message import MessageBase, MessageChecksum

# C1 power data captured from a 00000Q11 split unit (#997).
_Q11_ENERGY_DATA = bytearray.fromhex("00001e56 00000000 00000000 000050 0001da")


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

# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Test per-model humidifier exceptions."""

import pytest

from midealocal.const import ProtocolVersion
from midealocal.devices.a1 import DeviceAttributes, MideaA1Device

# 00000Q1C status reply with water in the tank, tank byte still 0.
Q1C_STATUS = bytes.fromhex(
    "aa23a100000000000303c80102507f7f0032004000000000004b305400000000004f9df0",
)
# Same reply with the tank full: the tank byte (body[10]) jumps to 100.
Q1C_STATUS_FULL = bytes.fromhex(
    "aa23a100000000000303c80102507f7f0032004064000000004b305400000000004f9df0",
)


@pytest.fixture
def device(request: pytest.FixtureRequest) -> MideaA1Device:
    """Dehumidifier device of the parametrized model."""
    return MideaA1Device(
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


@pytest.mark.parametrize(
    ("device", "has_tank_level"),
    [
        pytest.param("default", True, id="default"),
        pytest.param("00000Q1C", False, id="00000Q1C"),
    ],
    indirect=["device"],
)
def test_a1_tank_level(device: MideaA1Device, has_tank_level: bool) -> None:
    """Test the tank level is only exposed for models reporting one."""
    device.process_message(Q1C_STATUS)
    assert (DeviceAttributes.tank in device.attributes) is has_tank_level
    assert device.attributes[DeviceAttributes.tank_full] is False

    status = device.process_message(Q1C_STATUS_FULL)
    assert status[DeviceAttributes.tank_full.value] is True
    assert device.attributes[DeviceAttributes.tank_full] is True

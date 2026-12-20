"""Per-model humidifier exceptions."""

from typing import TypedDict


class HumidifierExceptions(TypedDict, total=False):
    """Humidifier defaults overridden for a specific model."""

    modes: dict[int, str]
    speeds: dict[int, str]
    tank_level: bool


# 00000Q1C always reports 0 in the tank level byte, even with water in the tank.
A1_EXCEPTIONS: dict[str, HumidifierExceptions] = {"00000Q1C": {"tank_level": False}}

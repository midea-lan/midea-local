# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Per-model humidifier exceptions."""

from typing import TypedDict


class HumidifierExceptions(TypedDict, total=False):
    """Humidifier defaults overridden for a specific model."""

    modes: dict[int, str]
    speeds: dict[int, str]
    tank_level: bool


# 00000Q1C tank byte is a full flag (0 or 100), not a level: keep only tank_full.
A1_EXCEPTIONS: dict[str, HumidifierExceptions] = {"00000Q1C": {"tank_level": False}}

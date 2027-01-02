# Copyright 2021 George Zhao and contributors
# SPDX-License-Identifier: MIT

"""Per-model climate exceptions."""

from typing import TypedDict


class ClimateExceptions(TypedDict, total=False):
    """Climate defaults overridden for a specific model."""

    temperature_step: float
    min_temperature: float
    max_temperature: float
    power_analysis_method: int
    power_analysis_auto: bool
    energy_counters_unsupported: bool
    realtime_power_unsupported: bool


AC_EXCEPTIONS: dict[tuple[str, int | None], ClimateExceptions] = {
    ("00000Q16", None): {"power_analysis_method": 12},
    ("00000Q18", None): {
        "energy_counters_unsupported": True,
        "realtime_power_unsupported": True,
    },
    ("00000Q1B", None): {"power_analysis_method": 12},
    ("00000Q1E", 44204): {"power_analysis_method": 12},
    # Binary unit in home-assistant/core#191074 (B5 reply not captured) vs. BCD
    # 00000Q1F (44204) units reporting B5 0x0216 = 1 (energy_basic).
    ("00000Q1F", 44204): {
        "power_analysis_method": 12,
        "power_analysis_auto": True,
    },
}

C3_EXCEPTIONS: dict[tuple[str, int | None], ClimateExceptions] = {
    ("171H120F", None): {"power_analysis_method": 2},
    ("17100003", None): {"power_analysis_method": 3},
}

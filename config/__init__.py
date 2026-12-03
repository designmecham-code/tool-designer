"""Configuration package for UNSM Tool Designer."""

from .materials import MATERIALS, get_material, bar_wave_speed
from .threads import THREADS, get_thread
from .benchmarks import BENCHMARKS
from .design_rules import (
    STANDARD_SPANNER_SIZES,
    calc_spanner_flat,
    calc_booster_flange,
)

__all__ = [
    "MATERIALS",
    "get_material",
    "bar_wave_speed",
    "THREADS",
    "get_thread",
    "BENCHMARKS",
    "STANDARD_SPANNER_SIZES",
    "calc_spanner_flat",
    "calc_booster_flange",
]

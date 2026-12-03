"""Standard thread fastening specifications for UNSM boosters, horns, and tips."""

from typing import Any

THREADS: dict[str, dict[str, Any]] = {
    "1/2-20 UNF": {
        "standard": "UNF",
        "major_dia": 12.7,
        "pitch": 1.27,
        "tpi": 20,
        "tap_drill_dia": 11.5,
        "tap_depth": 22.0,
        "drill_depth": 26.0,
        "countersink_dia": 13.7,
        "countersink_angle": 90.0,
        "countersink_depth": 1.0,
    },
    "3/8-24 UNF": {
        "standard": "UNF",
        "major_dia": 9.525,
        "pitch": 1.0583,
        "tpi": 24,
        "tap_drill_dia": 8.5,
        "tap_depth": 16.0,
        "drill_depth": 20.0,
        "countersink_dia": 10.5,
        "countersink_angle": 90.0,
        "countersink_depth": 1.0,
    },
    "M10x1.5": {
        "standard": "Metric",
        "major_dia": 10.0,
        "pitch": 1.5,
        "tpi": None,
        "tap_drill_dia": 8.5,
        "tap_depth": 18.0,
        "drill_depth": 22.0,
        "countersink_dia": 11.0,
        "countersink_angle": 90.0,
        "countersink_depth": 1.0,
    },
    "M12x1.75": {
        "standard": "Metric",
        "major_dia": 12.0,
        "pitch": 1.75,
        "tpi": None,
        "tap_drill_dia": 10.2,
        "tap_depth": 22.0,
        "drill_depth": 26.0,
        "countersink_dia": 13.0,
        "countersink_angle": 90.0,
        "countersink_depth": 1.0,
    },
}


def get_thread(spec: str) -> dict[str, Any]:
    """Return the thread specification dictionary for the given thread name."""
    if spec not in THREADS:
        available = ", ".join(THREADS.keys())
        raise KeyError(f"Unknown thread spec '{spec}'. Available: {available}")
    return THREADS[spec]

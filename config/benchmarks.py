"""Reference benchmark specifications for UNSM boosters, horns, and tip assemblies.

NOTE: Drawing total lengths include field frequency-tuning machining allowance
(도면 전장은 현장 주파수 튜닝용 교정 여유분이 포함된 치수임).
"""

from typing import Any

BENCHMARK_20KHZ_BOOSTER: dict[str, Any] = {
    "target_freq": 20000.0,
    "total_length": 120.4,
    "d_in": 52.0,
    "thread_in": "1/2-20 UNF",
    "d_out": 34.6,
    "thread_out": "3/8-24 UNF",
    "flange_od": 76.2,
    "material": "Ti-6Al-4V",
}

BENCHMARK_20KHZ_STRAIGHT_HORN: dict[str, Any] = {
    "target_freq": 20000.0,
    "horn_type": "straight",
    "total_length": 119.0,
    "d_in": 31.0,
    "d_out": 31.0,
    "thread_in": "3/8-24 UNF",
    "material": "Ti-6Al-4V",
}

BENCHMARK_20KHZ_STEP_HORN: dict[str, Any] = {
    "target_freq": 20000.0,
    "horn_type": "step",
    "total_length": 117.0,
    "d_in": 27.2,
    "d_out": 16.0,
    "fillet_r": 10.0,
    "thread_in": "3/8-24 UNF",
    "material": "Ti-6Al-4V",
}

BENCHMARK_27KHZ_BOOSTER: dict[str, Any] = {
    "target_freq": 27000.0,
    "total_length": 92.0,
    "tuning_allowance": 1.0,
    "theoretical_length": 91.0,
    "d_in": 40.0,
    "d_out": 28.0,
    "flange_od": 64.9,
    "thread_in": "3/8-24 UNF",
    "thread_out": "3/8-24 UNF",
    "material": "Ti-6Al-4V",
}

BENCHMARK_27KHZ_STRAIGHT_HORN: dict[str, Any] = {
    "target_freq": 27000.0,
    "horn_type": "straight",
    "total_length": 85.0,
    "theoretical_length": 83.9,
    "tuning_allowance": 1.1,
    "d_in": 30.0,
    "d_out": 30.0,
    "thread_in": "3/8-24 UNF",
    "material": "Ti-6Al-4V",
}

BENCHMARK_27KHZ_STEP_HORN: dict[str, Any] = {
    "target_freq": 27000.0,
    "horn_type": "step",
    "total_length": 85.0,
    "theoretical_length": 83.8,
    "tuning_allowance": 1.2,
    "d_in": 27.0,
    "d_out": 16.0,
    "fillet_r": 30.0,
    "thread_in": "3/8-24 UNF",
    "material": "Ti-6Al-4V",
}

BENCHMARK_TIP_ASSEMBLY: dict[str, Any] = {
    "tip_body": {
        "thread": "3/8-24 UNF",
        "material": "Ti-6Al-4V",
    },
    "carbide_tooltip": {
        "material": "WC",
        "shank_dia": 4.0,
        "shank_length": 7.4,
        "tip_dia": 2.4,
        "tip_radii": [1.2, 2.0],
        "total_length": 12.0,
    },
}

BENCHMARKS: dict[str, dict[str, Any]] = {
    "20kHz_booster": BENCHMARK_20KHZ_BOOSTER,
    "20kHz_straight_horn": BENCHMARK_20KHZ_STRAIGHT_HORN,
    "20kHz_step_horn": BENCHMARK_20KHZ_STEP_HORN,
    "27kHz_booster": BENCHMARK_27KHZ_BOOSTER,
    "27kHz_straight_horn": BENCHMARK_27KHZ_STRAIGHT_HORN,
    "27kHz_step_horn": BENCHMARK_27KHZ_STEP_HORN,
    "tip_assembly": BENCHMARK_TIP_ASSEMBLY,
}

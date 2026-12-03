"""Material properties dictionary for UNSM ultrasonic components."""

import math
from typing import Any

MATERIALS: dict[str, dict[str, Any]] = {
    "Ti-6Al-4V": {
        "E": 113.8e9,
        "E_gpa": 113.8,
        "E_mpa": 113800.0,
        "nu": 0.342,
        "rho": 4430.0,
        "rho_tonne_mm3": 4.43e-9,
        "display_name": "Titanium Gr.5 (Ti-6Al-4V)",
    },
    "Al7075": {
        "E": 71.7e9,
        "E_gpa": 71.7,
        "E_mpa": 71700.0,
        "nu": 0.33,
        "rho": 2810.0,
        "rho_tonne_mm3": 2.81e-9,
        "display_name": "Aluminum 7075-T6 (AL7075)",
    },
    "WC": {
        "E": 600.0e9,
        "E_gpa": 600.0,
        "E_mpa": 600000.0,
        "nu": 0.22,
        "rho": 15600.0,
        "rho_tonne_mm3": 1.56e-8,
        "display_name": "Tungsten Carbide",
    },
}


def get_material(name: str) -> dict[str, Any]:
    """Return the material property dictionary for the given material key."""
    if name not in MATERIALS:
        available = ", ".join(MATERIALS.keys())
        raise KeyError(f"Unknown material '{name}'. Available: {available}")
    return MATERIALS[name]


def bar_wave_speed(name: str) -> float:
    """Compute 1D longitudinal bar wave speed c = sqrt(E / rho) in m/s."""
    mat = get_material(name)
    return math.sqrt(mat["E"] / mat["rho"])

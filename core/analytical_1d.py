"""1D longitudinal wave-equation analytical sizing for UNSM ultrasonic tools."""

from __future__ import annotations

import math
from typing import Any

from scipy.optimize import brentq

from config.materials import bar_wave_speed, get_material


def calc_half_wavelength(target_freq: float, material: str) -> float:
    """Calculate the half-wavelength (lambda / 2) in mm for a uniform bar.

    Args:
        target_freq: Target longitudinal resonance frequency in Hz.
        material: Material key defined in config.materials.MATERIALS.

    Returns:
        Half-wavelength in mm.
    """
    if target_freq <= 0.0:
        raise ValueError(f"target_freq must be > 0 Hz, got {target_freq}")
    c_m_s = bar_wave_speed(material)
    return (c_m_s / (2.0 * target_freq)) * 1000.0


def calc_initial_design(
    target_freq: float,
    material: str,
    d_in: float,
    d_out: float | None = None,
    profile: str = "straight",
    step_ratio: float = 0.5,
) -> dict[str, Any]:
    """Calculate initial half-wavelength length and theoretical amplification gain.

    Uses the 1D longitudinal bar wave equation with free-free boundary conditions.
    For a stepped bar of cross-sectional areas A_in and A_out with segment
    lengths L1 = step_ratio * L and L2 = (1 - step_ratio) * L, the resonance
    condition is:
        A_in * tan(k * L1) + A_out * tan(k * L2) = 0

    Args:
        target_freq: Target resonance frequency (Hz).
        material: Material key (e.g. 'Ti-6Al-4V' or 'Al7075').
        d_in: Input end diameter (mm).
        d_out: Output end diameter (mm). Defaults to d_in when None.
        profile: Cross-section profile ('straight' or 'step').
        step_ratio: Fraction of total length belonging to the input section (0 < r < 1).

    Returns:
        Dictionary of analytical 1D design metrics.
    """
    if target_freq <= 0.0:
        raise ValueError(f"target_freq must be > 0 Hz, got {target_freq}")
    if d_in <= 0.0:
        raise ValueError(f"d_in must be > 0 mm, got {d_in}")
    if d_out is not None and d_out <= 0.0:
        raise ValueError(f"d_out must be > 0 mm, got {d_out}")
    if not (0.0 < step_ratio < 1.0):
        raise ValueError(f"step_ratio must satisfy 0 < step_ratio < 1, got {step_ratio}")

    profile_norm = profile.strip().lower()
    if profile_norm not in {"straight", "step"}:
        raise ValueError(f"Unsupported profile '{profile}'. Expected 'straight' or 'step'.")

    # Validate material existence
    get_material(material)
    c_m_s = bar_wave_speed(material)
    c_mm_s = c_m_s * 1000.0
    half_wave_mm = (c_mm_s / (2.0 * target_freq))

    effective_d_out = d_in if d_out is None else float(d_out)

    if profile_norm == "straight" or abs(d_in - effective_d_out) < 1e-6:
        initial_length_mm = half_wave_mm
        l_in_mm = initial_length_mm * 0.5
        l_out_mm = initial_length_mm * 0.5
        node_z_mm = initial_length_mm * 0.5
        area_ratio = 1.0
        theoretical_gain = 1.0
        effective_profile = "straight"
    else:
        effective_profile = "step"
        area_ratio = (d_in / effective_d_out) ** 2
        k = (2.0 * math.pi * target_freq) / c_mm_s  # rad/mm
        quarter_wave_mm = half_wave_mm * 0.5

        if abs(step_ratio - 0.5) < 1e-9:
            initial_length_mm = half_wave_mm
            l_in_mm = quarter_wave_mm
            l_out_mm = quarter_wave_mm
            node_z_mm = quarter_wave_mm
            theoretical_gain = area_ratio
        else:
            def _freq_eq(kl: float) -> float:
                kl1 = step_ratio * kl
                kl2 = (1.0 - step_ratio) * kl
                return area_ratio * math.sin(kl1) * math.cos(kl2) + math.cos(kl1) * math.sin(kl2)

            # Find the first positive root (fundamental half-wave longitudinal mode)
            grid_n = 1000
            kl_min, kl_max = 0.05, 2.0 * math.pi - 0.05
            step = (kl_max - kl_min) / grid_n
            a = kl_min
            fa = _freq_eq(a)
            kl_sol = None
            for idx in range(1, grid_n + 1):
                b = kl_min + idx * step
                fb = _freq_eq(b)
                if fa * fb <= 0.0:
                    kl_sol = brentq(_freq_eq, a, b, xtol=1e-11)
                    break
                a, fa = b, fb
            if kl_sol is None:
                raise RuntimeError("Failed to bracket 1D stepped-bar fundamental resonance root.")
            initial_length_mm = kl_sol / k
            l_in_mm = step_ratio * initial_length_mm
            l_out_mm = (1.0 - step_ratio) * initial_length_mm

            kl1 = k * l_in_mm
            kl2 = k * l_out_mm
            if kl1 >= (math.pi * 0.5):
                node_z_mm = quarter_wave_mm
            else:
                node_z_mm = initial_length_mm - quarter_wave_mm
            theoretical_gain = abs(math.cos(kl1) / math.cos(kl2))

    return {
        "target_freq": float(target_freq),
        "material": material,
        "profile": effective_profile,
        "d_in": float(d_in),
        "d_out": float(effective_d_out),
        "wave_speed_m_s": round(c_m_s, 3),
        "half_wavelength_mm": round(half_wave_mm, 4),
        "initial_length_mm": round(initial_length_mm, 4),
        "l_in_mm": round(l_in_mm, 4),
        "l_out_mm": round(l_out_mm, 4),
        "step_ratio": float(step_ratio),
        "node_z_mm": round(node_z_mm, 4),
        "theoretical_gain": round(theoretical_gain, 4),
        "area_ratio": round(area_ratio, 4),
    }

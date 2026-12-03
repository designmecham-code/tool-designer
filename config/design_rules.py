"""Diameter-linked automatic geometric design rules for UNSM tools."""

from typing import Any

STANDARD_SPANNER_SIZES: list[int] = [
    10, 12, 13, 14, 17, 19, 21, 22, 24, 25, 27, 28, 30, 32, 36, 37, 41, 46
]


def calc_spanner_flat(diameter: float, tap_major_dia: float) -> dict[str, Any]:
    """Calculate standard spanner flat dimensions and check remaining wall thickness.

    Args:
        diameter: Outer diameter of the cylindrical section (mm).
        tap_major_dia: Major diameter of the internal tap hole (mm).

    Returns:
        Dictionary containing width, length, warning flag, warning message,
        flat_depth, and min_wall_thickness.
    """
    candidates = [w for w in STANDARD_SPANNER_SIZES if diameter - w >= 2.5]
    if not candidates:
        raise ValueError(
            f"No standard spanner width satisfies diameter ({diameter} mm) - w >= 2.5 mm."
        )

    w = max(candidates)
    length = 15.0 if diameter <= 35.0 else 20.0
    warning = w < (tap_major_dia + 8.0)
    min_wall = round((w - tap_major_dia) / 2.0, 2)
    warning_msg = (
        f"잔여 살두께 부족 경고: 스패너 폭 {w}mm < 나사 외경({tap_major_dia}mm) + 8.0mm "
        f"(편측 최소 살두께 {min_wall}mm < 4.0mm)"
        if warning
        else ""
    )

    return {
        "width": w,
        "length": length,
        "warning": warning,
        "warning_msg": warning_msg,
        "flat_depth": round((diameter - w) / 2.0, 2),
        "min_wall_thickness": min_wall,
    }


def calc_booster_flange(
    d_in: float,
    d_out: float,
    flange_thickness: float,
    preset_od: float | None = None,
) -> dict[str, Any]:
    """Calculate booster mounting flange and relief neck geometry.

    Args:
        d_in: Input end diameter (mm).
        d_out: Output end diameter (mm).
        flange_thickness: Flange thickness (mm).
        preset_od: Optional preset flange outer diameter (e.g. 76.2 for 20kHz, 64.9 for 27kHz).

    Returns:
        Dictionary containing flange and relief neck dimensions.
    """
    d_max = max(d_in, d_out)
    is_preset = preset_od is not None
    flange_od = float(preset_od) if preset_od is not None else round(d_max + 24.5, 1)
    neck_od = round(d_max + 5.0, 1)

    return {
        "d_max": d_max,
        "flange_od": flange_od,
        "flange_thickness": flange_thickness,
        "neck_od": neck_od,
        "relief_width": 3.0,
        "fillet_r": 1.5,
        "chamfer_c": 0.5,
        "is_preset": is_preset,
    }

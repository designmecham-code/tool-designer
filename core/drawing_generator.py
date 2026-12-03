"""2D manufacturing drawing (.dxf, preview .png) and FEA report (.pdf) generator."""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf import units
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon as MplPolygon, Circle as MplCircle
from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas

from config.materials import get_material
from config.threads import get_thread

# Configure Korean font for Matplotlib (Windows Malgun Gothic -> Linux NanumGothic -> fallback)
plt.rcParams["font.family"] = ["Malgun Gothic", "NanumGothic", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

_FONT_REG = "KoreanGothic"
_FONT_BOLD = "KoreanGothicBold"
_FONTS_REGISTERED = False

GENERAL_TOLERANCES: list[tuple[str, str]] = [
    ("0.5 ~ 6", "±0.1"),
    ("6 ~ 30", "±0.2"),
    ("30 ~ 120", "±0.3"),
    ("120 ~ 400", "±0.5"),
    ("400 ~ 1000", "±0.8"),
    ("1000 ~ 2000", "±1.2"),
]


def _ensure_reportlab_fonts() -> tuple[str, str]:
    """Register Korean TrueType fonts (Windows Malgun Gothic or Linux NanumGothic) for ReportLab."""
    global _FONTS_REGISTERED
    if _FONTS_REGISTERED:
        return _FONT_REG, _FONT_BOLD

    candidates = [
        (Path(r"C:\Windows\Fonts\malgun.ttf"), Path(r"C:\Windows\Fonts\malgunbd.ttf")),
        (
            Path("/usr/share/fonts/truetype/nanum/NanumGothic.ttf"),
            Path("/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"),
        ),
    ]
    for reg_path, bold_path in candidates:
        if reg_path.exists():
            pdfmetrics.registerFont(TTFont(_FONT_REG, str(reg_path)))
            if bold_path.exists():
                pdfmetrics.registerFont(TTFont(_FONT_BOLD, str(bold_path)))
            else:
                pdfmetrics.registerFont(TTFont(_FONT_BOLD, str(reg_path)))
            _FONTS_REGISTERED = True
            return _FONT_REG, _FONT_BOLD
    return "Helvetica", "Helvetica-Bold"


def _build_drawing_spec(
    opt_result: dict[str, Any],
    design_params: dict[str, Any],
) -> dict[str, Any]:
    """Build normalized 2D drawing specification dict from optimizer & design inputs."""
    mode = opt_result.get("mode", "horn_tip_assembly")
    l_tuned = float(opt_result["L_tuned"])
    l_raw = float(opt_result["L_raw"])
    allowance = float(opt_result.get("tuning_allowance_mm", round(l_raw - l_tuned, 3)))
    target_freq = float(opt_result.get("target_freq", design_params.get("target_freq", 20000.0)))

    if mode == "booster":
        mat_key = design_params.get("material", "Ti-6Al-4V")
        mat_display = get_material(mat_key)["display_name"]
        d_in = float(design_params.get("d_in", 52.0))
        d_out = float(design_params.get("d_out", 34.6))
        thread_in = str(design_params.get("thread_in", "1/2-20 UNF"))
        thread_out = str(design_params.get("thread_out", "3/8-24 UNF"))
        flange_info = opt_result.get("flange_info") or {}
        flange_od = float(flange_info.get("flange_od", max(d_in, d_out) + 24.5))
        neck_od = float(flange_info.get("neck_od", max(d_in, d_out) + 5.0))
        flange_thick = float(flange_info.get("flange_thickness", design_params.get("flange_thickness", 14.0)))
        relief_w = float(flange_info.get("relief_width", 3.0))
        node_z_tuned = float(opt_result.get("flange_node_z_mm", l_tuned * 0.5))
        node_z_raw = round(node_z_tuned * (l_raw / l_tuned), 2) if l_tuned > 0 else l_raw * 0.5

        spanner_dict = opt_result.get("spanner_info") or {}
        spanner_side = str(design_params.get("spanner_side", "out"))
        spanner_offset = float(design_params.get("spanner_offset", 8.0))
        dwg_name = design_params.get("dwg_name") or f"UNSM_Booster_{int(round(target_freq / 1000))}kHz"

        return {
            "mode": "booster",
            "part_title": f"{int(round(target_freq / 1000))}kHz 부스터 (L={l_raw:.1f})",
            "dwg_name": dwg_name,
            "material_key": mat_key,
            "material_display": mat_display,
            "target_freq": target_freq,
            "L_tuned": l_tuned,
            "L_raw": l_raw,
            "allowance": allowance,
            "d_in": d_in,
            "d_out": d_out,
            "max_od": max(d_in, d_out, flange_od, neck_od),
            "thread_in": thread_in,
            "thread_out": thread_out,
            "flange_od": flange_od,
            "neck_od": neck_od,
            "flange_thickness": flange_thick,
            "relief_width": relief_w,
            "node_z_raw": node_z_raw,
            "spanner_side": spanner_side,
            "spanner_offset": spanner_offset,
            "spanner_in": spanner_dict.get("in"),
            "spanner_out": spanner_dict.get("out"),
        }

    # Mode B: Horn standalone manufacturing drawing
    horn_mat = (opt_result.get("materials") or {}).get(
        "Horn", design_params.get("horn_material", "Ti-6Al-4V")
    )
    mat_display = get_material(horn_mat)["display_name"]
    horn_type = str(opt_result.get("horn_type", design_params.get("horn_type", "step"))).lower()
    d_in = float(design_params.get("d_in", 27.2))
    d_out = float(design_params.get("d_out", d_in if horn_type == "straight" else 16.0))
    fillet_r = float(design_params.get("fillet_r", 10.0)) if horn_type == "step" else 0.0
    step_z_raw = opt_result.get("step_z_raw")
    if horn_type == "step" and step_z_raw is None:
        step_z_raw = l_raw * 0.5
    thread_in = str(design_params.get("thread_in", "3/8-24 UNF"))
    thread_out = str(design_params.get("thread_out", "3/8-24 UNF"))
    spanner_offset = float(design_params.get("spanner_offset", 15.0))
    sp_in = opt_result.get("spanner_info")
    dwg_name = design_params.get("dwg_name") or f"UNSM_{horn_type.capitalize()}Horn_{int(round(target_freq / 1000))}kHz"

    return {
        "mode": "horn",
        "horn_type": horn_type,
        "part_title": f"{int(round(target_freq / 1000))}kHz {'스텝혼' if horn_type == 'step' else '스트레이트혼'} (L={l_raw:.1f})",
        "dwg_name": dwg_name,
        "material_key": horn_mat,
        "material_display": mat_display,
        "target_freq": target_freq,
        "L_tuned": l_tuned,
        "L_raw": l_raw,
        "allowance": allowance,
        "d_in": d_in,
        "d_out": d_out,
        "max_od": max(d_in, d_out),
        "fillet_r": fillet_r,
        "step_z_raw": float(step_z_raw) if step_z_raw is not None else None,
        "thread_in": thread_in,
        "thread_out": thread_out,
        "spanner_side": "in",
        "spanner_offset": spanner_offset,
        "spanner_in": sp_in,
        "spanner_out": None,
    }


def _compute_outer_profile_zr(spec: dict[str, Any]) -> list[tuple[float, float]]:
    """Return upper half outer contour points (z, r) from Z=0 to Z=L_raw."""
    L = spec["L_raw"]
    r_in = spec["d_in"] / 2.0
    r_out = spec["d_out"] / 2.0

    if spec["mode"] == "booster":
        z_node = spec["node_z_raw"]
        f_t = spec["flange_thickness"]
        rel_w = spec["relief_width"]
        r_flange = spec["flange_od"] / 2.0
        r_neck = spec["neck_od"] / 2.0
        r_grv_in = max(r_in, r_neck - 2.5)
        r_grv_out = max(r_out, r_neck - 2.5)
        collar = 5.0

        z_f0 = z_node - f_t / 2.0
        z_f1 = z_node + f_t / 2.0
        z_g0 = z_f0 - rel_w
        z_g1 = z_f1 + rel_w
        z_c0 = z_g0 - collar
        z_c1 = z_g1 + collar
        c = 0.5

        return [
            (0.0, r_in - c),
            (c, r_in),
            (z_c0, r_in),
            (z_c0, r_neck),
            (z_g0, r_neck),
            (z_g0, r_grv_in),
            (z_f0, r_grv_in),
            (z_f0, r_flange - c),
            (z_f0 + c, r_flange),
            (z_f1 - c, r_flange),
            (z_f1, r_flange - c),
            (z_f1, r_grv_out),
            (z_g1, r_grv_out),
            (z_g1, r_neck),
            (z_c1, r_neck),
            (z_c1, r_out),
            (L - c, r_out),
            (L, r_out - c),
        ]

    c = 0.5
    if spec.get("horn_type") == "straight" or abs(r_in - r_out) < 1e-6:
        return [
            (0.0, r_in - c),
            (c, r_in),
            (L - c, r_in),
            (L, r_in - c),
        ]

    z_step = float(spec["step_z_raw"])
    R = float(spec["fillet_r"])
    delta_r = r_in - r_out
    pts: list[tuple[float, float]] = [(0.0, r_in - c), (c, r_in), (z_step, r_in)]

    if R > delta_r + 1e-4:
        dz = math.sqrt(R**2 - (R - delta_r) ** 2)
        z_arc_end = z_step + dz
        theta_start = math.acos((R - delta_r) / R)
        n_arc = 18
        for i in range(1, n_arc + 1):
            th = theta_start * (1.0 - i / n_arc)
            z_p = z_arc_end - R * math.sin(th)
            r_p = (r_out + R) - R * math.cos(th)
            pts.append((z_p, r_p))
    elif R > 0.1:
        z_arc_end = z_step + R
        pts.append((z_step, r_out + R))
        for i in range(1, 13):
            th = (math.pi / 2.0) * (1.0 - i / 12.0)
            pts.append((z_arc_end - R * math.sin(th), (r_out + R) - R * math.cos(th)))
    else:
        pts.append((z_step, r_out))

    pts.extend([(L - c, r_out), (L, r_out - c)])
    return pts


def _compute_tap_bore_zr(spec: dict[str, Any], end: str) -> list[tuple[float, float]]:
    """Return upper-half internal tap bore boundary points (z, r) at 'in' (Z=0) or 'out' (Z=L)."""
    L = spec["L_raw"]
    th = get_thread(spec["thread_in"] if end == "in" else spec["thread_out"])
    r_drill = th["tap_drill_dia"] / 2.0
    r_cs = th["countersink_dia"] / 2.0
    cs_depth = max(0.3, (r_cs - r_drill) / math.tan(math.radians(th["countersink_angle"] / 2.0)))
    d_depth = float(th["drill_depth"])
    cone_h = r_drill / math.tan(math.radians(59.0))

    if end == "in":
        return [
            (0.0, r_cs),
            (cs_depth, r_drill),
            (d_depth, r_drill),
            (d_depth + cone_h, 0.0),
        ]
    return [
        (L - (d_depth + cone_h), 0.0),
        (L - d_depth, r_drill),
        (L - cs_depth, r_drill),
        (L, r_cs),
    ]


def _compute_section_polygons(spec: dict[str, Any]) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Return (upper_wall_poly, lower_wall_poly) in (z, r) mm coordinates for section hatching."""
    outer = _compute_outer_profile_zr(spec)
    bore_in = _compute_tap_bore_zr(spec, "in")
    bore_out = _compute_tap_bore_zr(spec, "out")

    # Upper wall closed polygon: outer(0..L) -> bore_out(L..tip_out) -> centerline -> bore_in(tip_in..0)
    upper = list(outer)
    upper.extend(reversed(bore_out))
    upper.extend(reversed(bore_in))

    # Lower wall closed polygon: mirror r -> -r
    lower = [(z, -r) for (z, r) in upper]
    return upper, lower


def _format_tap_callout(spec_name: str) -> list[str]:
    th = get_thread(spec_name)
    return [
        f"Ø{th['tap_drill_dia']:.1f} ▽ {th['drill_depth']:.0f}",
        f"{spec_name} ▽ {th['tap_depth']:.0f}",
        f"∨ Ø{th['countersink_dia']:.1f} × 90°, 안쪽",
    ]


# ---------------------------------------------------------------------------
# Matplotlib Axial Displacement & 2D Drawing Preview
# ---------------------------------------------------------------------------

def render_axial_displacement_plot(
    opt_result: dict[str, Any],
    out_png_path: str | Path,
) -> Path:
    """Render axial Z-displacement distribution plot from FEA modal results."""
    out_path = Path(out_png_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    fea = opt_result.get("fea_result") or {}
    profile = fea.get("axial_profile") or {}
    z_mm = profile.get("z_mm") or []
    uz_norm = profile.get("uz_norm") or []

    fig, ax = plt.subplots(figsize=(8.2, 3.8), dpi=180)
    if z_mm and uz_norm:
        ax.plot(z_mm, uz_norm, color="#1f6feb", linewidth=2.2, label="정규화 Z축 변위 ($u_z / u_{in}$)")
        ax.fill_between(z_mm, uz_norm, 0.0, alpha=0.12, color="#1f6feb")
    else:
        l_tuned = float(opt_result.get("L_tuned", 100.0))
        import numpy as np
        zs = np.linspace(0, l_tuned, 100)
        us = np.cos(np.pi * zs / l_tuned)
        ax.plot(zs, us, color="#1f6feb", linewidth=2.2, label="정규화 Z축 변위 (이론 근사)")

    ax.axhline(0.0, color="#444444", linestyle="--", linewidth=0.9)
    node_z = float(opt_result.get("node_z_mm", fea.get("node_z_mm", 0.0)))
    ax.axvline(node_z, color="#d93025", linestyle=":", linewidth=1.6, label=f"마디면 Nodal Plane (Z = {node_z:.2f} mm)")
    ax.scatter([node_z], [0.0], color="#d93025", zorder=5, s=45)

    gain = float(opt_result.get("gain", fea.get("gain", 1.0)))
    freq_hz = float(opt_result.get("final_freq_hz", fea.get("freq_hz", 0.0)))
    ax.set_title(
        f"Z축 방향 변위 분포 (f = {freq_hz:,.2f} Hz, 증폭비 = {gain:.3f}x)",
        fontsize=11.5,
        fontweight="bold",
        pad=10,
    )
    ax.set_xlabel("축 방향 위치 Z (mm)  [0 = 입력단 → 끝단 = 출력단]", fontsize=9.5)
    ax.set_ylabel("정규화 변위 ($u_z / u_{in}$)", fontsize=9.5)
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(loc="best", fontsize=8.5, frameon=True)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def _draw_titleblock_and_border_mpl(ax: plt.Axes, spec: dict[str, Any], scale_str: str) -> None:
    """Draw A3 frame, Design Mecha title block, and tolerance table on Matplotlib canvas (420x297)."""
    # Outer and inner borders
    ax.plot([5, 415, 415, 5, 5], [5, 5, 292, 292, 5], "k-", lw=0.7)
    ax.plot([10, 410, 410, 10, 10], [10, 10, 287, 287, 10], "k-", lw=1.1)

    # Top-left revision table
    rx0, ry0 = 10, 260
    col_w = [14, 18, 42, 18]
    row_h = 9
    for r in range(4):
        y = ry0 + r * row_h
        ax.plot([rx0, rx0 + sum(col_w)], [y, y], "k-", lw=0.6)
    cx = rx0
    for w in col_w + [0]:
        ax.plot([cx, cx], [ry0, ry0 + 27], "k-", lw=0.6)
        cx += w
    headers = ["Sign", "Date", "Revision", "Check"]
    cx = rx0
    for h, w in zip(headers, col_w):
        ax.text(cx + w / 2, ry0 + 22.5, h, ha="center", va="center", fontsize=6.5)
        cx += w

    # Bottom-right title block (x=250..410, y=10..44)
    tx0, ty0, tx1, ty1 = 248, 10, 410, 44
    ax.plot([tx0, tx1, tx1, tx0, tx0], [ty0, ty0, ty1, ty1, ty0], "k-", lw=0.9)
    # Company logo/name column (248..278)
    ax.plot([278, 278], [ty0, ty1], "k-", lw=0.7)
    ax.text(263, 33, "dm", ha="center", va="center", fontsize=14, fontweight="bold", color="#b22222")
    ax.text(263, 21, "(주)디자인 메카", ha="center", va="center", fontsize=6.5, fontweight="bold")
    ax.text(263, 14, "Design Mecha", ha="center", va="center", fontsize=5.8)

    # Checked / Drawn / Approved / Designed block (278..326)
    ax.plot([302, 302], [ty0, ty1], "k-", lw=0.6)
    ax.plot([326, 326], [ty0, ty1], "k-", lw=0.6)
    ax.plot([278, 326], [27, 27], "k-", lw=0.6)
    ax.plot([278, 326], [38, 38], "k-", lw=0.6)
    ax.plot([278, 326], [21, 21], "k-", lw=0.6)
    ax.text(290, 41, "CHECKED", ha="center", va="center", fontsize=5.5)
    ax.text(314, 41, "APPROVED", ha="center", va="center", fontsize=5.5)
    ax.text(290, 24, "DRAWN", ha="center", va="center", fontsize=5.5)
    ax.text(314, 24, "DESIGNED", ha="center", va="center", fontsize=5.5)
    ax.text(290, 15.5, "UNSM Auto", ha="center", va="center", fontsize=5.5)

    # Info grid (326..410)
    ax.plot([352, 352], [ty0, ty1], "k-", lw=0.6)
    ax.plot([392, 392], [ty0, ty1], "k-", lw=0.6)
    for y in (16.8, 23.6, 30.4, 37.2):
        ax.plot([326, 410], [y, y], "k-", lw=0.6)
    today = dt.date.today().isoformat()
    rows = [
        (40.6, "CUSTOMER", "-", "SHEET NO."),
        (33.8, "DATE", today, "1"),
        (27.0, "MATERIAL", spec["material_display"], ""),
        (20.2, "DWG NAME", spec["dwg_name"], ""),
        (13.4, "PART No.", "-", "Rev.0"),
    ]
    for y, lbl, val, extra in rows:
        ax.text(339, y, lbl, ha="center", va="center", fontsize=5.2)
        ax.text(372, y, val, ha="center", va="center", fontsize=5.2)
        if extra:
            ax.text(401, y, extra, ha="center", va="center", fontsize=5.2)

    # Scale & General Tolerance block (152..248, y=10..36)
    gx0, gy0, gy1 = 152, 10, 36
    ax.plot([gx0, tx0, tx0, gx0, gx0], [gy0, gy0, gy1, gy1, gy0], "k-", lw=0.8)
    ax.plot([180, 180], [gy0, gy1], "k-", lw=0.6)
    ax.plot([196, 196], [gy0, gy1], "k-", lw=0.6)
    ax.plot([152, 196], [28, 28], "k-", lw=0.6)
    ax.plot([180, 196], [19, 19], "k-", lw=0.6)
    ax.text(166, 32, "3각법", ha="center", va="center", fontsize=6.5, fontweight="bold")
    ax.text(166, 19, scale_str, ha="center", va="center", fontsize=9, fontweight="bold")
    ax.text(188, 32, "SIZE", ha="center", va="center", fontsize=5.5)
    ax.text(188, 14.5, "A3", ha="center", va="center", fontsize=7, fontweight="bold")

    ax.plot([196, tx0], [30, 30], "k-", lw=0.6)
    ax.text(222, 33, "지정공차(±) UNLESS SPECIFIED", ha="center", va="center", fontsize=4.8)
    for idx, (rng, tol) in enumerate(GENERAL_TOLERANCES):
        yy = 27.5 - idx * 3.1
        ax.text(213, yy, rng, ha="center", va="center", fontsize=4.8)
        ax.text(237, yy, tol, ha="center", va="center", fontsize=4.8)


def render_drawing_preview(spec: dict[str, Any], out_png_path: str | Path) -> Path:
    """Render an A3 2D engineering drawing preview PNG via Matplotlib."""
    out_path = Path(out_png_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    L = spec["L_raw"]
    max_od = spec["max_od"]
    scale = min(145.0 / max(L, 1.0), 85.0 / max(max_od, 1.0))
    scale = round(min(2.0, max(0.8, scale)), 2)
    scale_str = f"{scale:.1f}:1" if scale >= 1.0 else f"1:{1.0 / scale:.1f}"

    fig, ax = plt.subplots(figsize=(11.7, 8.27), dpi=160)
    ax.set_xlim(0, 420)
    ax.set_ylim(0, 297)
    ax.set_aspect("equal")
    ax.axis("off")

    _draw_titleblock_and_border_mpl(ax, spec, scale_str)

    # Placement centers on A3 sheet
    front_x0 = 210.0 - (L * scale) / 2.0
    front_yc = 158.0
    left_xc = max(48.0, front_x0 - max_od * scale * 0.75 - 26.0)
    right_xc = min(372.0, front_x0 + L * scale + max_od * scale * 0.75 + 26.0)

    # Centerlines
    ax.plot([front_x0 - 8, front_x0 + L * scale + 8], [front_yc, front_yc], "r-.", lw=0.6)

    # Section polygons (upper and lower walls with 45-deg hatch)
    upper_zr, lower_zr = _compute_section_polygons(spec)
    for poly_zr in (upper_zr, lower_zr):
        pts = [(front_x0 + z * scale, front_yc + r * scale) for (z, r) in poly_zr]
        patch = MplPolygon(
            pts,
            closed=True,
            facecolor="none",
            edgecolor="black",
            linewidth=1.0,
            hatch="////",
        )
        ax.add_patch(patch)

    # Bore internal horizontal/vertical solid lines across centerline
    for end in ("in", "out"):
        bore = _compute_tap_bore_zr(spec, end)
        bz = [front_x0 + z * scale for (z, _) in bore]
        br = [r * scale for (_, r) in bore]
        ax.plot(bz, [front_yc + r for r in br], "k-", lw=0.9)
        ax.plot(bz, [front_yc - r for r in br], "k-", lw=0.9)
        # Vertical end of cylinder bore
        z_cyl = bz[2] if end == "in" else bz[1]
        r_cyl = br[2] if end == "in" else br[1]
        ax.plot([z_cyl, z_cyl], [front_yc - r_cyl, front_yc + r_cyl], "k-", lw=0.7)

    # Spanner flats on front view
    for side_key, sp in (("in", spec.get("spanner_in")), ("out", spec.get("spanner_out"))):
        if not sp:
            continue
        sp_len = float(sp["length"])
        sp_w = float(sp["width"])
        d_side = spec["d_in"] if side_key == "in" else spec["d_out"]
        z0 = spec["spanner_offset"] if side_key == "in" else (L - spec["spanner_offset"] - sp_len)
        x0 = front_x0 + z0 * scale
        x1 = x0 + sp_len * scale
        y_flat = (sp_w / 2.0) * scale
        y_od = (d_side / 2.0) * scale
        for sgn in (1.0, -1.0):
            ax.plot([x0, x1], [front_yc + sgn * y_flat, front_yc + sgn * y_flat], "k-", lw=0.8)
            ax.plot([x0, x0], [front_yc + sgn * y_flat, front_yc + sgn * y_od], "k-", lw=0.7)
            ax.plot([x1, x1], [front_yc + sgn * y_flat, front_yc + sgn * y_od], "k-", lw=0.7)
        ax.text(
            (x0 + x1) / 2,
            front_yc + y_od + 12,
            f"{sp_w} 스패너자리 (L={sp_len:.0f})",
            ha="center",
            va="bottom",
            fontsize=6.5,
            color="#0b5394",
        )

    # Total length dual dimension (top)
    y_dim_top = front_yc + (max_od / 2.0) * scale + 28.0
    ax.plot([front_x0, front_x0], [front_yc + (spec["d_in"] / 2.0) * scale + 2, y_dim_top + 3], "b-", lw=0.5)
    ax.plot([front_x0 + L * scale, front_x0 + L * scale], [front_yc + (spec["d_out"] / 2.0) * scale + 2, y_dim_top + 3], "b-", lw=0.5)
    ax.annotate(
        "",
        xy=(front_x0, y_dim_top),
        xytext=(front_x0 + L * scale, y_dim_top),
        arrowprops=dict(arrowstyle="<->", color="blue", lw=0.8),
    )
    len_label = f"{L:.2f} (이론 {spec['L_tuned']:.2f}, 교정여유 +{spec['allowance']:.2f} 포함)"
    ax.text(front_x0 + (L * scale) / 2, y_dim_top + 2.5, len_label, ha="center", va="bottom", fontsize=7.5, color="blue", fontweight="bold")

    # Major OD dimensions (left & right ends)
    for end, x_pos, dia in (("in", front_x0 - 12, spec["d_in"]), ("out", front_x0 + L * scale + 12, spec["d_out"])):
        r_s = (dia / 2.0) * scale
        ax.annotate(
            "",
            xy=(x_pos, front_yc - r_s),
            xytext=(x_pos, front_yc + r_s),
            arrowprops=dict(arrowstyle="<->", color="blue", lw=0.7),
        )
        ax.text(x_pos - 2 if end == "in" else x_pos + 2, front_yc, f"Ø{dia:.1f}", ha="right" if end == "in" else "left", va="center", fontsize=6.5, color="blue", rotation=90)

    # Step or Flange dimension
    if spec["mode"] == "booster":
        z_f = spec["node_z_raw"]
        xf = front_x0 + z_f * scale
        rf = (spec["flange_od"] / 2.0) * scale
        ax.text(xf, front_yc - rf - 8, f"플랜지 Ø{spec['flange_od']:.1f} (t={spec['flange_thickness']:.1f}, 마디 Z={z_f:.1f})", ha="center", va="top", fontsize=6.5, color="blue")
    elif spec.get("horn_type") == "step" and spec.get("step_z_raw"):
        zs = spec["step_z_raw"]
        y_step_dim = y_dim_top - 10.0
        ax.annotate(
            "",
            xy=(front_x0, y_step_dim),
            xytext=(front_x0 + zs * scale, y_step_dim),
            arrowprops=dict(arrowstyle="<->", color="blue", lw=0.7),
        )
        ax.text(front_x0 + (zs * scale) / 2, y_step_dim + 2, f"{zs:.2f} (R{spec['fillet_r']:.0f})", ha="center", va="bottom", fontsize=6.5, color="blue")

    # Left and Right side views
    for xc, side_end in ((left_xc, "in"), (right_xc, "out")):
        dia_end = spec["d_in"] if side_end == "in" else spec["d_out"]
        radii = [dia_end / 2.0]
        if spec["mode"] == "booster":
            radii.extend([spec["neck_od"] / 2.0, spec["flange_od"] / 2.0])
        for rr in sorted(set(radii)):
            ax.add_patch(MplCircle((xc, front_yc), rr * scale, fill=False, edgecolor="black", lw=0.9))
        th = get_thread(spec["thread_in"] if side_end == "in" else spec["thread_out"])
        ax.add_patch(MplCircle((xc, front_yc), (th["tap_drill_dia"] / 2.0) * scale, fill=False, edgecolor="black", lw=0.7))
        ax.add_patch(MplCircle((xc, front_yc), (th["countersink_dia"] / 2.0) * scale, fill=False, edgecolor="black", lw=0.5, linestyle="--"))
        max_r = max(radii) * scale
        ax.plot([xc - max_r - 4, xc + max_r + 4], [front_yc, front_yc], "r-.", lw=0.5)
        ax.plot([xc, xc], [front_yc - max_r - 4, front_yc + max_r + 4], "r-.", lw=0.5)

        # Callout text below side view
        lines = _format_tap_callout(spec["thread_in"] if side_end == "in" else spec["thread_out"])
        ax.text(xc, front_yc - max_r - 12, "\n".join(lines), ha="center", va="top", fontsize=6.0, color="#111111")

    ax.text(22, 245, f"품명: {spec['part_title']}   |   재질: {spec['material_display']}", fontsize=8.5, fontweight="bold")
    fig.subplots_adjust(left=0, right=1, top=1, bottom=0)
    fig.savefig(out_path, dpi=160)
    plt.close(fig)
    return out_path


# ---------------------------------------------------------------------------
# DXF Generator (ezdxf)
# ---------------------------------------------------------------------------

def generate_dxf_drawing(spec: dict[str, Any], out_dxf_path: str | Path) -> Path:
    """Generate an A3 manufacturing CAD drawing (.dxf) with layers, hatching, and title block."""
    out_path = Path(out_dxf_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.new("R2010")
    doc.units = units.MM
    msp = doc.modelspace()

    # Create standard CAD layers
    layers = [
        ("OUTLINE", 7),
        ("CENTER", 1),
        ("HIDDEN", 4),
        ("HATCH", 3),
        ("DIM", 5),
        ("TITLEBLOCK", 7),
        ("TEXT", 7),
    ]
    for lname, col in layers:
        if lname not in doc.layers:
            doc.layers.add(lname, color=col)

    L = spec["L_raw"]
    max_od = spec["max_od"]
    scale = min(145.0 / max(L, 1.0), 85.0 / max(max_od, 1.0))
    scale = round(min(2.0, max(0.8, scale)), 2)
    scale_str = f"{scale:.1f}:1" if scale >= 1.0 else f"1:{1.0 / scale:.1f}"

    # A3 Frame & Title Block
    msp.add_lwpolyline([(5, 5), (415, 5), (415, 292), (5, 292)], close=True, dxfattribs={"layer": "TITLEBLOCK"})
    msp.add_lwpolyline([(10, 10), (410, 10), (410, 287), (10, 287)], close=True, dxfattribs={"layer": "TITLEBLOCK"})

    # Revision table top-left
    rx0, ry0 = 10, 260
    col_w = [14, 18, 42, 18]
    for r in range(4):
        msp.add_line((rx0, ry0 + r * 9), (rx0 + sum(col_w), ry0 + r * 9), dxfattribs={"layer": "TITLEBLOCK"})
    cx = rx0
    for w in col_w + [0]:
        msp.add_line((cx, ry0), (cx, ry0 + 27), dxfattribs={"layer": "TITLEBLOCK"})
        cx += w
    cx = rx0
    for h, w in zip(["Sign", "Date", "Revision", "Check"], col_w):
        msp.add_text(h, height=2.5, dxfattribs={"layer": "TEXT", "insert": (cx + 2, ry0 + 21)})
        cx += w

    # Title Block bottom-right (248..410, 10..44)
    msp.add_lwpolyline([(248, 10), (410, 10), (410, 44), (248, 44)], close=True, dxfattribs={"layer": "TITLEBLOCK"})
    for x in (278, 302, 326, 352, 392):
        msp.add_line((x, 10), (x, 44), dxfattribs={"layer": "TITLEBLOCK"})
    for y in (16.8, 23.6, 30.4, 37.2):
        msp.add_line((326, y), (410, y), dxfattribs={"layer": "TITLEBLOCK"})
    for y in (21, 27, 38):
        msp.add_line((278, y), (326, y), dxfattribs={"layer": "TITLEBLOCK"})

    msp.add_text("(주)디자인 메카", height=2.6, dxfattribs={"layer": "TEXT", "insert": (250, 22)})
    msp.add_text("Design Mecha", height=2.2, dxfattribs={"layer": "TEXT", "insert": (250, 14)})
    msp.add_text("CHECKED", height=2.0, dxfattribs={"layer": "TEXT", "insert": (280, 40)})
    msp.add_text("APPROVED", height=2.0, dxfattribs={"layer": "TEXT", "insert": (304, 40)})
    msp.add_text("DRAWN", height=2.0, dxfattribs={"layer": "TEXT", "insert": (281, 23)})
    msp.add_text("DESIGNED", height=2.0, dxfattribs={"layer": "TEXT", "insert": (304, 23)})
    msp.add_text("UNSM Auto", height=2.0, dxfattribs={"layer": "TEXT", "insert": (280, 14)})

    today = dt.date.today().isoformat()
    tb_rows = [
        (39.5, "CUSTOMER", "-", "SHEET NO."),
        (32.5, "DATE", today, "1"),
        (25.5, "MATERIAL", spec["material_display"], ""),
        (18.8, "DWG NAME", spec["dwg_name"], ""),
        (12.0, "PART No.", "-", "Rev.0"),
    ]
    for y, lbl, val, extra in tb_rows:
        msp.add_text(lbl, height=2.1, dxfattribs={"layer": "TEXT", "insert": (328, y)})
        msp.add_text(val, height=2.1, dxfattribs={"layer": "TEXT", "insert": (354, y)})
        if extra:
            msp.add_text(extra, height=2.1, dxfattribs={"layer": "TEXT", "insert": (394, y)})

    # General tolerance table (152..248, 10..36)
    msp.add_lwpolyline([(152, 10), (248, 10), (248, 36), (152, 36)], close=True, dxfattribs={"layer": "TITLEBLOCK"})
    msp.add_line((180, 10), (180, 36), dxfattribs={"layer": "TITLEBLOCK"})
    msp.add_line((196, 10), (196, 36), dxfattribs={"layer": "TITLEBLOCK"})
    msp.add_line((152, 28), (196, 28), dxfattribs={"layer": "TITLEBLOCK"})
    msp.add_line((196, 30), (248, 30), dxfattribs={"layer": "TITLEBLOCK"})
    msp.add_text("3각법", height=2.6, dxfattribs={"layer": "TEXT", "insert": (158, 30.5)})
    msp.add_text(scale_str, height=3.5, dxfattribs={"layer": "TEXT", "insert": (157, 17)})
    msp.add_text("SIZE", height=2.0, dxfattribs={"layer": "TEXT", "insert": (183, 31)})
    msp.add_text("A3", height=2.8, dxfattribs={"layer": "TEXT", "insert": (184, 15)})
    msp.add_text("지정공차(±)", height=2.0, dxfattribs={"layer": "TEXT", "insert": (205, 32)})
    for idx, (rng, tol) in enumerate(GENERAL_TOLERANCES):
        yy = 26.5 - idx * 3.1
        msp.add_text(f"{rng:<10s} {tol}", height=1.8, dxfattribs={"layer": "TEXT", "insert": (200, yy)})

    # Front Section View & Side Views
    front_x0 = 210.0 - (L * scale) / 2.0
    front_yc = 158.0
    left_xc = max(48.0, front_x0 - max_od * scale * 0.75 - 26.0)
    right_xc = min(372.0, front_x0 + L * scale + max_od * scale * 0.75 + 26.0)

    msp.add_line((front_x0 - 8, front_yc), (front_x0 + L * scale + 8, front_yc), dxfattribs={"layer": "CENTER"})

    upper_zr, lower_zr = _compute_section_polygons(spec)
    for poly_zr in (upper_zr, lower_zr):
        pts = [(front_x0 + z * scale, front_yc + r * scale) for (z, r) in poly_zr]
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "OUTLINE"})
        hatch = msp.add_hatch(dxfattribs={"layer": "HATCH"})
        hatch.set_pattern_fill("ANSI31", scale=0.8, angle=0.0)
        hatch.paths.add_polyline_path(pts, is_closed=True)

    # Spanner flats on front view
    for side_key, sp in (("in", spec.get("spanner_in")), ("out", spec.get("spanner_out"))):
        if not sp:
            continue
        sp_len = float(sp["length"])
        sp_w = float(sp["width"])
        d_side = spec["d_in"] if side_key == "in" else spec["d_out"]
        z0 = spec["spanner_offset"] if side_key == "in" else (L - spec["spanner_offset"] - sp_len)
        x0 = front_x0 + z0 * scale
        x1 = x0 + sp_len * scale
        y_flat = (sp_w / 2.0) * scale
        y_od = (d_side / 2.0) * scale
        for sgn in (1.0, -1.0):
            msp.add_line((x0, front_yc + sgn * y_flat), (x1, front_yc + sgn * y_flat), dxfattribs={"layer": "OUTLINE"})
            msp.add_line((x0, front_yc + sgn * y_flat), (x0, front_yc + sgn * y_od), dxfattribs={"layer": "OUTLINE"})
            msp.add_line((x1, front_yc + sgn * y_flat), (x1, front_yc + sgn * y_od), dxfattribs={"layer": "OUTLINE"})
        msp.add_text(
            f"{sp_w} 스패너자리 (L={sp_len:.0f})",
            height=2.6,
            dxfattribs={"layer": "DIM", "insert": (x0, front_yc + y_od + 10)},
        )

    # Total length dimension text & line
    y_dim_top = front_yc + (max_od / 2.0) * scale + 28.0
    msp.add_line((front_x0, front_yc + (spec["d_in"] / 2.0) * scale + 2), (front_x0, y_dim_top + 3), dxfattribs={"layer": "DIM"})
    msp.add_line((front_x0 + L * scale, front_yc + (spec["d_out"] / 2.0) * scale + 2), (front_x0 + L * scale, y_dim_top + 3), dxfattribs={"layer": "DIM"})
    msp.add_line((front_x0, y_dim_top), (front_x0 + L * scale, y_dim_top), dxfattribs={"layer": "DIM"})
    len_label = f"{L:.2f} (이론 {spec['L_tuned']:.2f}, 교정여유 +{spec['allowance']:.2f} 포함)"
    msp.add_text(len_label, height=3.0, dxfattribs={"layer": "DIM", "insert": (front_x0 + 4, y_dim_top + 2.5)})

    # Left & right side views
    for xc, side_end in ((left_xc, "in"), (right_xc, "out")):
        dia_end = spec["d_in"] if side_end == "in" else spec["d_out"]
        radii = [dia_end / 2.0]
        if spec["mode"] == "booster":
            radii.extend([spec["neck_od"] / 2.0, spec["flange_od"] / 2.0])
        for rr in sorted(set(radii)):
            msp.add_circle((xc, front_yc), rr * scale, dxfattribs={"layer": "OUTLINE"})
        th = get_thread(spec["thread_in"] if side_end == "in" else spec["thread_out"])
        msp.add_circle((xc, front_yc), (th["tap_drill_dia"] / 2.0) * scale, dxfattribs={"layer": "OUTLINE"})
        msp.add_circle((xc, front_yc), (th["countersink_dia"] / 2.0) * scale, dxfattribs={"layer": "HIDDEN"})
        max_r = max(radii) * scale
        msp.add_line((xc - max_r - 4, front_yc), (xc + max_r + 4, front_yc), dxfattribs={"layer": "CENTER"})
        msp.add_line((xc, front_yc - max_r - 4), (xc, front_yc + max_r + 4), dxfattribs={"layer": "CENTER"})

        for idx, line in enumerate(_format_tap_callout(spec["thread_in"] if side_end == "in" else spec["thread_out"])):
            msp.add_text(line, height=2.4, dxfattribs={"layer": "TEXT", "insert": (xc - 22, front_yc - max_r - 12 - idx * 4.5)})

    msp.add_text(f"품명: {spec['part_title']} | 재질: {spec['material_display']}", height=3.5, dxfattribs={"layer": "TEXT", "insert": (18, 245)})
    doc.saveas(str(out_path))
    return out_path


# ---------------------------------------------------------------------------
# PDF Generator (ReportLab: Page 1 Vector Drawing + Page 2 FEA Report)
# ---------------------------------------------------------------------------

def _draw_hatch_clip_rl(
    c: rl_canvas.Canvas,
    pts: list[tuple[float, float]],
    step_mm: float = 2.6,
) -> None:
    """Draw 45-degree section hatching clipped inside a closed polygon in ReportLab."""
    if len(pts) < 3:
        return
    c.saveState()
    path = c.beginPath()
    path.moveTo(pts[0][0] * mm, pts[0][1] * mm)
    for x, y in pts[1:]:
        path.lineTo(x * mm, y * mm)
    path.close()
    c.clipPath(path, stroke=1, fill=0)

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    xmin, xmax = min(xs) - 5, max(xs) + 5
    ymin, ymax = min(ys) - 5, max(ys) + 5
    span = ymax - ymin
    c.setLineWidth(0.35)
    c.setStrokeColor(colors.HexColor("#444444"))
    cur = xmin - span
    while cur <= xmax + span:
        c.line(cur * mm, ymin * mm, (cur + span) * mm, ymax * mm)
        cur += step_mm
    c.restoreState()

    # Re-stroke clean black outline
    c.saveState()
    c.setLineWidth(0.9)
    c.setStrokeColor(colors.black)
    outline = c.beginPath()
    outline.moveTo(pts[0][0] * mm, pts[0][1] * mm)
    for x, y in pts[1:]:
        outline.lineTo(x * mm, y * mm)
    outline.close()
    c.drawPath(outline, stroke=1, fill=0)
    c.restoreState()


def generate_pdf_report(
    spec: dict[str, Any],
    opt_result: dict[str, Any],
    axial_png_path: str | Path,
    out_pdf_path: str | Path,
) -> Path:
    """Generate 2-page A3 Landscape PDF (Page 1: 2D Manufacturing Drawing, Page 2: FEA Report)."""
    out_path = Path(out_pdf_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    font_reg, font_bold = _ensure_reportlab_fonts()

    page_w, page_h = landscape(A3)  # 420mm x 297mm
    c = rl_canvas.Canvas(str(out_path), pagesize=(page_w, page_h))

    # ==================== PAGE 1: 2D MANUFACTURING DRAWING ====================
    L = spec["L_raw"]
    max_od = spec["max_od"]
    scale = min(145.0 / max(L, 1.0), 85.0 / max(max_od, 1.0))
    scale = round(min(2.0, max(0.8, scale)), 2)
    scale_str = f"{scale:.1f}:1" if scale >= 1.0 else f"1:{1.0 / scale:.1f}"

    # Borders
    c.setLineWidth(0.6)
    c.rect(5 * mm, 5 * mm, 410 * mm, 287 * mm)
    c.setLineWidth(1.0)
    c.rect(10 * mm, 10 * mm, 400 * mm, 277 * mm)

    # Top-left revision table
    c.setLineWidth(0.5)
    rx0, ry0 = 10, 260
    col_w = [14, 18, 42, 18]
    for r in range(4):
        c.line(rx0 * mm, (ry0 + r * 9) * mm, (rx0 + sum(col_w)) * mm, (ry0 + r * 9) * mm)
    cx = rx0
    for w in col_w + [0]:
        c.line(cx * mm, ry0 * mm, cx * mm, (ry0 + 27) * mm)
        cx += w
    c.setFont(font_reg, 7.5)
    cx = rx0
    for h, w in zip(["Sign", "Date", "Revision", "Check"], col_w):
        c.drawCentredString((cx + w / 2) * mm, (ry0 + 21.5) * mm, h)
        cx += w

    # Bottom-right Design Mecha Title Block
    c.setLineWidth(0.8)
    c.rect(248 * mm, 10 * mm, 162 * mm, 34 * mm)
    c.setLineWidth(0.5)
    for x in (278, 302, 326, 352, 392):
        c.line(x * mm, 10 * mm, x * mm, 44 * mm)
    for y in (16.8, 23.6, 30.4, 37.2):
        c.line(326 * mm, y * mm, 410 * mm, y * mm)
    for y in (21, 27, 38):
        c.line(278 * mm, y * mm, 326 * mm, y * mm)

    c.setFillColor(colors.HexColor("#b22222"))
    c.setFont(font_bold, 16)
    c.drawCentredString(263 * mm, 31 * mm, "dm")
    c.setFillColor(colors.black)
    c.setFont(font_bold, 7.5)
    c.drawCentredString(263 * mm, 20 * mm, "(주)디자인 메카")
    c.setFont(font_reg, 6.5)
    c.drawCentredString(263 * mm, 13.5 * mm, "Design Mecha")

    c.setFont(font_reg, 6.5)
    c.drawCentredString(290 * mm, 40 * mm, "CHECKED")
    c.drawCentredString(314 * mm, 40 * mm, "APPROVED")
    c.drawCentredString(290 * mm, 23 * mm, "DRAWN")
    c.drawCentredString(314 * mm, 23 * mm, "DESIGNED")
    c.drawCentredString(290 * mm, 14.5 * mm, "UNSM Auto")

    today = dt.date.today().isoformat()
    tb_rows = [
        (39.5, "CUSTOMER", "-", "SHEET NO."),
        (32.5, "DATE", today, "1"),
        (25.5, "MATERIAL", spec["material_display"], ""),
        (18.8, "DWG NAME", spec["dwg_name"], ""),
        (12.0, "PART No.", "-", "Rev.0"),
    ]
    for y, lbl, val, extra in tb_rows:
        c.drawCentredString(339 * mm, y * mm, lbl)
        c.drawCentredString(372 * mm, y * mm, val)
        if extra:
            c.drawCentredString(401 * mm, y * mm, extra)

    # Scale & Tolerance table
    c.rect(152 * mm, 10 * mm, 96 * mm, 26 * mm)
    c.line(180 * mm, 10 * mm, 180 * mm, 36 * mm)
    c.line(196 * mm, 10 * mm, 196 * mm, 36 * mm)
    c.line(152 * mm, 28 * mm, 196 * mm, 28 * mm)
    c.line(196 * mm, 30 * mm, 248 * mm, 30 * mm)
    c.setFont(font_bold, 7.5)
    c.drawCentredString(166 * mm, 31 * mm, "3각법")
    c.setFont(font_bold, 11)
    c.drawCentredString(166 * mm, 17 * mm, scale_str)
    c.setFont(font_reg, 6.5)
    c.drawCentredString(188 * mm, 31 * mm, "SIZE")
    c.setFont(font_bold, 8.5)
    c.drawCentredString(188 * mm, 16 * mm, "A3")
    c.setFont(font_reg, 5.8)
    c.drawCentredString(222 * mm, 32 * mm, "지정공차(±) UNLESS SPECIFIED")
    for idx, (rng, tol) in enumerate(GENERAL_TOLERANCES):
        yy = 26.8 - idx * 3.1
        c.drawCentredString(212 * mm, yy * mm, rng)
        c.drawCentredString(237 * mm, yy * mm, tol)

    # Front Section View & Side Views
    front_x0 = 210.0 - (L * scale) / 2.0
    front_yc = 158.0
    left_xc = max(48.0, front_x0 - max_od * scale * 0.75 - 26.0)
    right_xc = min(372.0, front_x0 + L * scale + max_od * scale * 0.75 + 26.0)

    c.saveState()
    c.setStrokeColor(colors.red)
    c.setDash([6, 2, 1, 2], 0)
    c.setLineWidth(0.5)
    c.line((front_x0 - 8) * mm, front_yc * mm, (front_x0 + L * scale + 8) * mm, front_yc * mm)
    c.restoreState()

    upper_zr, lower_zr = _compute_section_polygons(spec)
    for poly_zr in (upper_zr, lower_zr):
        pts = [(front_x0 + z * scale, front_yc + r * scale) for (z, r) in poly_zr]
        _draw_hatch_clip_rl(c, pts)

    # Internal bore edges
    c.setLineWidth(0.75)
    for end in ("in", "out"):
        bore = _compute_tap_bore_zr(spec, end)
        for i in range(len(bore) - 1):
            z0, r0 = bore[i]
            z1, r1 = bore[i + 1]
            c.line((front_x0 + z0 * scale) * mm, (front_yc + r0 * scale) * mm, (front_x0 + z1 * scale) * mm, (front_yc + r1 * scale) * mm)
            c.line((front_x0 + z0 * scale) * mm, (front_yc - r0 * scale) * mm, (front_x0 + z1 * scale) * mm, (front_yc - r1 * scale) * mm)

    # Spanner flats
    for side_key, sp in (("in", spec.get("spanner_in")), ("out", spec.get("spanner_out"))):
        if not sp:
            continue
        sp_len = float(sp["length"])
        sp_w = float(sp["width"])
        d_side = spec["d_in"] if side_key == "in" else spec["d_out"]
        z0 = spec["spanner_offset"] if side_key == "in" else (L - spec["spanner_offset"] - sp_len)
        x0 = front_x0 + z0 * scale
        x1 = x0 + sp_len * scale
        y_flat = (sp_w / 2.0) * scale
        y_od = (d_side / 2.0) * scale
        c.setStrokeColor(colors.black)
        for sgn in (1.0, -1.0):
            c.line(x0 * mm, (front_yc + sgn * y_flat) * mm, x1 * mm, (front_yc + sgn * y_flat) * mm)
            c.line(x0 * mm, (front_yc + sgn * y_flat) * mm, x0 * mm, (front_yc + sgn * y_od) * mm)
            c.line(x1 * mm, (front_yc + sgn * y_flat) * mm, x1 * mm, (front_yc + sgn * y_od) * mm)
        c.setFillColor(colors.HexColor("#0b5394"))
        c.setFont(font_bold, 7.5)
        c.drawCentredString(((x0 + x1) / 2) * mm, (front_yc + y_od + 9) * mm, f"{sp_w} 스패너자리 (L={sp_len:.0f})")

    # Dual Total Length Callout
    y_dim_top = front_yc + (max_od / 2.0) * scale + 28.0
    c.setStrokeColor(colors.blue)
    c.setLineWidth(0.55)
    c.line(front_x0 * mm, (front_yc + (spec["d_in"] / 2.0) * scale + 2) * mm, front_x0 * mm, (y_dim_top + 3) * mm)
    c.line((front_x0 + L * scale) * mm, (front_yc + (spec["d_out"] / 2.0) * scale + 2) * mm, (front_x0 + L * scale) * mm, (y_dim_top + 3) * mm)
    c.line(front_x0 * mm, y_dim_top * mm, (front_x0 + L * scale) * mm, y_dim_top * mm)
    c.setFillColor(colors.blue)
    c.setFont(font_bold, 8.5)
    len_label = f"{L:.2f} (이론 {spec['L_tuned']:.2f}, 교정여유 +{spec['allowance']:.2f} 포함)"
    c.drawCentredString((front_x0 + (L * scale) / 2) * mm, (y_dim_top + 3) * mm, len_label)

    # Diameter & step/flange dimensions
    c.setFont(font_reg, 7.5)
    c.drawRightString((front_x0 - 4) * mm, front_yc * mm, f"Ø{spec['d_in']:.1f}")
    c.drawString((front_x0 + L * scale + 4) * mm, front_yc * mm, f"Ø{spec['d_out']:.1f}")
    if spec["mode"] == "booster":
        z_f = spec["node_z_raw"]
        xf = front_x0 + z_f * scale
        rf = (spec["flange_od"] / 2.0) * scale
        c.drawCentredString(xf * mm, (front_yc - rf - 8) * mm, f"플랜지 Ø{spec['flange_od']:.1f} (t={spec['flange_thickness']:.1f}, 마디 Z={z_f:.1f})")
    elif spec.get("horn_type") == "step" and spec.get("step_z_raw"):
        zs = spec["step_z_raw"]
        c.drawCentredString((front_x0 + (zs * scale) / 2) * mm, (y_dim_top - 8) * mm, f"스텝 {zs:.2f} (R{spec['fillet_r']:.0f})")

    # Side views
    c.setStrokeColor(colors.black)
    c.setFillColor(colors.black)
    for xc, side_end in ((left_xc, "in"), (right_xc, "out")):
        dia_end = spec["d_in"] if side_end == "in" else spec["d_out"]
        radii = [dia_end / 2.0]
        if spec["mode"] == "booster":
            radii.extend([spec["neck_od"] / 2.0, spec["flange_od"] / 2.0])
        c.setLineWidth(0.85)
        for rr in sorted(set(radii)):
            c.circle(xc * mm, front_yc * mm, rr * scale * mm, stroke=1, fill=0)
        th = get_thread(spec["thread_in"] if side_end == "in" else spec["thread_out"])
        c.circle(xc * mm, front_yc * mm, (th["tap_drill_dia"] / 2.0) * scale * mm, stroke=1, fill=0)
        c.saveState()
        c.setDash(3, 2)
        c.circle(xc * mm, front_yc * mm, (th["countersink_dia"] / 2.0) * scale * mm, stroke=1, fill=0)
        c.restoreState()

        max_r = max(radii) * scale
        c.setFont(font_reg, 7.0)
        for idx, line in enumerate(_format_tap_callout(spec["thread_in"] if side_end == "in" else spec["thread_out"])):
            c.drawCentredString(xc * mm, (front_yc - max_r - 12 - idx * 4.5) * mm, line)

    c.setFont(font_bold, 10.5)
    c.drawString(18 * mm, 245 * mm, f"품명: {spec['part_title']}   |   재질: {spec['material_display']}")

    c.showPage()

    # ==================== PAGE 2: FEA & OPTIMIZATION REPORT ====================
    c.setFont(font_bold, 16)
    c.drawString(20 * mm, 274 * mm, "UNSM 초음파 공진기 자동 설계 · 3D FEA 해석 리포트")
    c.setLineWidth(1.0)
    c.line(20 * mm, 270 * mm, 400 * mm, 270 * mm)

    fea = opt_result.get("fea_result") or {}
    mode_label = "모드 A: 부스터 단품 (일체형 마디 플랜지)" if spec["mode"] == "booster" else "모드 B: 혼 + 팁 바디 + 초경 툴팁 조립품"
    mats = opt_result.get("materials") or {"Booster": spec["material_key"]}
    mat_str = " / ".join(f"{k}: {get_material(v)['display_name']}" for k, v in mats.items())

    c.setFont(font_bold, 10.5)
    c.drawString(20 * mm, 258 * mm, "1. 설계 사양 및 최적화 해석 요약")
    c.setFont(font_reg, 9.5)
    summary_rows = [
        ("설계 모드", mode_label),
        ("적용 재질", mat_str),
        ("목표 vs 해석 공진주파수", f"{spec['target_freq']:,.1f} Hz  →  {opt_result['final_freq_hz']:,.2f} Hz  (오차 {opt_result['freq_error_hz']:+.2f} Hz)"),
        ("이론 / 제작 전장 (교정여유)", f"이론 L_tuned = {opt_result['L_tuned']:.3f} mm   |   제작 L_raw = {opt_result['L_raw']:.3f} mm  (+{spec['allowance']:.2f} mm)"),
        ("진동 증폭비 (Gain)", f"{opt_result['gain']:.4f} x"),
        ("마디면 (Nodal Plane) Z좌표", f"Z = {opt_result['node_z_mm']:.3f} mm"),
        ("예상 튜닝 민감도 (df/dL)", f"{opt_result['df_dL_hz_per_mm']:+.2f} Hz/mm   (끝단 0.1 mm 절삭 시 +{opt_result['shift_per_0p1mm_cut_hz']:.2f} Hz 상승)"),
        ("최대 Von Mises 응력 위치", f"(X={opt_result['max_vm_pos_mm'][0]:.2f}, Y={opt_result['max_vm_pos_mm'][1]:.2f}, Z={opt_result['max_vm_pos_mm'][2]:.2f}) mm"),
        ("요소 / 절점 수 (C3D10)", f"{fea.get('num_elements', '-')} elements / {fea.get('num_nodes', '-')} nodes"),
    ]
    y_cur = 247.0
    for k, v in summary_rows:
        c.setFillColor(colors.HexColor("#f3f5f8"))
        c.rect(20 * mm, (y_cur - 2.5) * mm, 65 * mm, 7.2 * mm, stroke=1, fill=1)
        c.setFillColor(colors.white)
        c.rect(85 * mm, (y_cur - 2.5) * mm, 145 * mm, 7.2 * mm, stroke=1, fill=1)
        c.setFillColor(colors.black)
        c.setFont(font_bold, 8.8)
        c.drawString(23 * mm, y_cur * mm, k)
        c.setFont(font_reg, 8.8)
        c.drawString(88 * mm, y_cur * mm, v)
        y_cur -= 7.2

    # Convergence history table (right side top)
    c.setFont(font_bold, 10.5)
    c.drawString(240 * mm, 258 * mm, "2. 자동 길이 보정 (Secant) 수렴 이력")
    hist = opt_result.get("history") or []
    hy = 247.0
    c.setFont(font_bold, 8.2)
    c.drawString(240 * mm, hy * mm, "Iter     길이 L (mm)      공진주파수 (Hz)      오차 (Hz)       증폭비")
    c.line(240 * mm, (hy - 2) * mm, 400 * mm, (hy - 2) * mm)
    c.setFont(font_reg, 8.2)
    for row in hist[:10]:
        hy -= 6.5
        c.drawString(
            240 * mm,
            hy * mm,
            f" {row['iter']:>2d}       {row['length_mm']:>8.3f}          {row['freq_hz']:>9.2f}          {row['error_hz']:>+8.2f}       {row['gain']:>6.3f}",
        )

    # Embedded Axial Displacement Graph
    c.setFont(font_bold, 10.5)
    c.drawString(20 * mm, 165 * mm, "3. 축 방향(Z) 변위 분포 및 마디면 분석")
    if Path(axial_png_path).exists():
        c.drawImage(str(axial_png_path), 20 * mm, 25 * mm, width=250 * mm, height=132 * mm, preserveAspectRatio=True)

    c.setFont(font_reg, 8.0)
    c.drawString(20 * mm, 14 * mm, f"Generated by UNSM Tool Designer  |  Date: {today}  |  CalculiX C3D10 Modal FEA")
    c.showPage()
    c.save()
    return out_path


def generate_drawings_and_report(
    opt_result: dict[str, Any],
    design_params: dict[str, Any],
    output_dir: str | Path = "output",
    name_prefix: str = "unsm_tool",
) -> dict[str, str]:
    """Generate DXF, PDF report+drawing, 2D preview PNG, and axial displacement PNG."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = _build_drawing_spec(opt_result, design_params)

    axial_png = render_axial_displacement_plot(opt_result, out_dir / f"{name_prefix}_axial_disp.png")
    preview_png = render_drawing_preview(spec, out_dir / f"{name_prefix}_drawing_preview.png")
    dxf_path = generate_dxf_drawing(spec, out_dir / f"{name_prefix}_drawing.dxf")
    pdf_path = generate_pdf_report(spec, opt_result, axial_png, out_dir / f"{name_prefix}_report.pdf")

    return {
        "dxf_path": str(dxf_path),
        "pdf_path": str(pdf_path),
        "drawing_preview_png": str(preview_png),
        "axial_disp_png": str(axial_png),
    }

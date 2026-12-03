"""Parametric 3D CAD generator (CadQuery) for UNSM boosters, horns, and tip assemblies."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import cadquery as cq

from config.design_rules import calc_booster_flange, calc_spanner_flat
from config.materials import get_material
from config.threads import get_thread


def _ensure_parent_dir(path: str | Path) -> Path:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    return out_path


def _revolve_xz_profile(segments: list[tuple[str, Any]]) -> cq.Workplane:
    """Build a closed profile on the XZ plane (x=radius >= 0, y=z) and revolve 360 deg around Z.

    Args:
        segments: Sequence starting with ('move', (r, z)) followed by
            ('line', (r, z)) or ('arc3', (r_mid, z_mid), (r_end, z_end)).
    """
    wp = cq.Workplane("XZ")
    for seg in segments:
        kind = seg[0]
        if kind == "move":
            wp = wp.moveTo(*seg[1])
        elif kind == "line":
            wp = wp.lineTo(*seg[1])
        elif kind == "arc3":
            wp = wp.threePointArc(seg[1], seg[2])
        else:
            raise ValueError(f"Unknown segment type: {kind}")
    return wp.close().revolve(360.0, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0))


def _cut_tap_hole(
    solid: cq.Workplane,
    z_face: float,
    direction: int,
    thread_spec: str,
    tap_depth: float | None = None,
    drill_depth: float | None = None,
) -> cq.Workplane:
    """Cut a blind tapped pilot hole (with 118-deg drill cone) and 90-deg countersink.

    Note: The 3D CAD cuts the pilot/drill hole diameter (`tap_drill_dia`) and 90-deg
    countersink so STEP/FEA models remain watertight and clean.
    """
    if direction not in (1, -1):
        raise ValueError("direction must be +1 (into +Z) or -1 (into -Z)")

    th = get_thread(thread_spec)
    r_drill = th["tap_drill_dia"] / 2.0
    r_cs = th["countersink_dia"] / 2.0
    cs_depth = max(0.2, (r_cs - r_drill) / math.tan(math.radians(th["countersink_angle"] / 2.0)))

    d_depth = float(drill_depth if drill_depth is not None else th["drill_depth"])
    cone_h = r_drill / math.tan(math.radians(59.0))  # standard 118-deg drill point
    if d_depth <= cs_depth + 0.5:
        d_depth = cs_depth + 1.0

    z0 = z_face - direction * 0.05  # slight overhang outside face for clean boolean cut
    z_cs = z_face + direction * cs_depth
    z_cyl_end = z_face + direction * d_depth
    z_tip = z_cyl_end + direction * cone_h

    pts = [
        ("move", (0.0, z0)),
        ("line", (r_cs + 0.05 * (r_cs > r_drill), z0)),
        ("line", (r_cs, z_face)),
        ("line", (r_drill, z_cs)),
        ("line", (r_drill, z_cyl_end)),
        ("line", (0.0, z_tip)),
    ]
    # Ensure monotonic profile without self-intersection if z_tip < z0 (direction=-1)
    cutter = _revolve_xz_profile(pts)
    return solid.cut(cutter)


def _cut_spanner_flats(
    solid: cq.Workplane,
    outer_dia: float,
    z_start: float,
    length: float,
    flat_width: float,
) -> cq.Workplane:
    """Cut two symmetric parallel spanner flats spaced by `flat_width` along Y."""
    if flat_width >= outer_dia:
        return solid
    half_w = flat_width / 2.0
    cut_depth = (outer_dia / 2.0) - half_w + 2.0
    cut_x = outer_dia + 4.0
    z_center = z_start + length / 2.0

    for sign in (1.0, -1.0):
        y_center = sign * (half_w + cut_depth / 2.0)
        box = (
            cq.Workplane("XY")
            .workplane(offset=z_center)
            .center(0.0, y_center)
            .box(cut_x, cut_depth, length, centered=(True, True, True))
        )
        solid = solid.cut(box)
    return solid


def generate_booster(
    material: str = "Ti-6Al-4V",
    d_in: float = 52.0,
    d_out: float = 34.6,
    total_length: float = 120.4,
    node_z: float | None = None,
    flange_thickness: float = 14.0,
    flange_preset_od: float | None = None,
    flange_override: dict[str, float] | None = None,
    thread_in: str = "1/2-20 UNF",
    thread_out: str = "3/8-24 UNF",
    spanner_side: str = "out",
    spanner_offset: float = 8.0,
    spanner_override: dict[str, Any] | None = None,
    output_path: str | Path = "output/booster.step",
) -> dict[str, Any]:
    """Generate a single-piece UNSM booster with integral nodal flange and export STEP.

    Coordinate convention:
        Z = 0: Input end face (transducer side)
        Z = total_length: Output end face (horn side)
    """
    get_material(material)
    if d_in <= 0 or d_out <= 0 or total_length <= 0 or flange_thickness <= 0:
        raise ValueError("Diameters, total_length, and flange_thickness must be positive.")

    z_node = float(node_z) if node_z is not None else total_length / 2.0
    flange_info = calc_booster_flange(
        d_in=d_in,
        d_out=d_out,
        flange_thickness=flange_thickness,
        preset_od=flange_preset_od,
    )
    if flange_override:
        flange_info.update(flange_override)

    r_in = d_in / 2.0
    r_out = d_out / 2.0
    r_flange = flange_info["flange_od"] / 2.0
    r_neck = flange_info["neck_od"] / 2.0
    relief_w = float(flange_info["relief_width"])
    fillet_r = float(flange_info["fillet_r"])
    chamfer_c = float(flange_info["chamfer_c"])
    f_thick = float(flange_info["flange_thickness"])

    z_f0 = z_node - f_thick / 2.0
    z_f1 = z_node + f_thick / 2.0
    z_g0_in = z_f0 - relief_w
    z_g1_out = z_f1 + relief_w

    collar_len = 5.0
    z_c0_in = z_g0_in - collar_len
    z_c1_out = z_g1_out + collar_len

    th_in = get_thread(thread_in)
    th_out = get_thread(thread_out)
    if z_c0_in <= 2.0 or z_c1_out >= total_length - 2.0:
        raise ValueError(
            f"Flange assembly ({z_c0_in:.1f}..{z_c1_out:.1f} mm) does not fit inside "
            f"booster length {total_length:.1f} mm."
        )

    # Relief groove root radius (recessed below neck_od)
    r_groove_in = max(r_in, r_neck - 2.5)
    r_groove_out = max(r_out, r_neck - 2.5)

    chamfer_c = min(chamfer_c, f_thick * 0.25, (r_flange - max(r_groove_in, r_groove_out)) * 0.4)

    # Revolved profile from Z=0 to Z=total_length
    segments: list[tuple[str, Any]] = [
        ("move", (0.0, 0.0)),
        ("line", (r_in - chamfer_c, 0.0)),
        ("line", (r_in, chamfer_c)),
        ("line", (r_in, z_c0_in)),
        ("line", (r_neck, z_c0_in)),
        ("line", (r_neck, z_g0_in)),
        ("line", (r_groove_in, z_g0_in)),
        ("line", (r_groove_in, z_f0)),
        ("line", (r_flange - chamfer_c, z_f0)),
        ("line", (r_flange, z_f0 + chamfer_c)),
        ("line", (r_flange, z_f1 - chamfer_c)),
        ("line", (r_flange - chamfer_c, z_f1)),
        ("line", (r_groove_out, z_f1)),
        ("line", (r_groove_out, z_g1_out)),
        ("line", (r_neck, z_g1_out)),
        ("line", (r_neck, z_c1_out)),
        ("line", (r_out, z_c1_out)),
        ("line", (r_out, total_length - chamfer_c)),
        ("line", (r_out - chamfer_c, total_length)),
        ("line", (0.0, total_length)),
    ]
    booster = _revolve_xz_profile(segments)

    # Apply root fillet at step transitions if valid
    if fillet_r > 0.1:
        for z_target, r_target in [
            (z_c1_out, r_out),
            (z_c0_in, r_in),
        ]:
            try:
                booster = (
                    booster.edges(
                        cq.selectors.BoxSelector(
                            (-r_target - 0.5, -r_target - 0.5, z_target - 0.5),
                            (r_target + 0.5, r_target + 0.5, z_target + 0.5),
                        )
                    )
                    .fillet(min(fillet_r, abs(r_neck - r_target) * 0.45))
                )
            except Exception:
                pass

    # Cut tap holes on input and output faces
    booster = _cut_tap_hole(booster, z_face=0.0, direction=1, thread_spec=thread_in)
    booster = _cut_tap_hole(booster, z_face=total_length, direction=-1, thread_spec=thread_out)

    # Spanner flats
    spanner_results: dict[str, Any] = {}
    side_norm = spanner_side.strip().lower()
    if side_norm in ("in", "both"):
        sp_in = (
            dict(spanner_override)
            if spanner_override is not None
            else calc_spanner_flat(d_in, th_in["major_dia"])
        )
        booster = _cut_spanner_flats(
            booster,
            outer_dia=d_in,
            z_start=spanner_offset,
            length=sp_in["length"],
            flat_width=sp_in["width"],
        )
        spanner_results["in"] = sp_in

    if side_norm in ("out", "both"):
        sp_out = (
            dict(spanner_override)
            if spanner_override is not None
            else calc_spanner_flat(d_out, th_out["major_dia"])
        )
        z_out_start = total_length - spanner_offset - sp_out["length"]
        booster = _cut_spanner_flats(
            booster,
            outer_dia=d_out,
            z_start=z_out_start,
            length=sp_out["length"],
            flat_width=sp_out["width"],
        )
        spanner_results["out"] = sp_out

    out_file = _ensure_parent_dir(output_path)
    cq.exporters.export(booster, str(out_file), exportType="STEP")

    bb = booster.val().BoundingBox()
    return {
        "mode": "booster",
        "material": material,
        "step_path": str(out_file),
        "total_length": float(total_length),
        "d_in": float(d_in),
        "d_out": float(d_out),
        "node_z": z_node,
        "thread_in": thread_in,
        "thread_out": thread_out,
        "flange_info": flange_info,
        "spanner_info": spanner_results,
        "bounding_box": {
            "xmin": round(bb.xmin, 3),
            "xmax": round(bb.xmax, 3),
            "ymin": round(bb.ymin, 3),
            "ymax": round(bb.ymax, 3),
            "zmin": round(bb.zmin, 3),
            "zmax": round(bb.zmax, 3),
        },
        "solid": booster,
    }


def _build_horn_solid(
    horn_type: str,
    d_in: float,
    d_out: float,
    total_length: float,
    step_z: float | None,
    fillet_r: float,
    thread_in: str,
    thread_out: str,
    spanner_offset: float,
    spanner_override: dict[str, Any] | None,
) -> tuple[cq.Workplane, dict[str, Any]]:
    """Construct the Horn solid along Z=[0, total_length]."""
    htype = horn_type.strip().lower()
    if htype not in ("straight", "step"):
        raise ValueError(f"horn_type must be 'straight' or 'step', got '{horn_type}'")

    r_in = d_in / 2.0
    r_out = d_out / 2.0
    chamfer_c = 0.5

    if htype == "straight" or abs(d_in - d_out) < 1e-6:
        segments: list[tuple[str, Any]] = [
            ("move", (0.0, 0.0)),
            ("line", (r_in - chamfer_c, 0.0)),
            ("line", (r_in, chamfer_c)),
            ("line", (r_in, total_length - chamfer_c)),
            ("line", (r_in - chamfer_c, total_length)),
            ("line", (0.0, total_length)),
        ]
    else:
        z_step = float(step_z) if step_z is not None else total_length / 2.0
        delta_r = r_in - r_out
        if delta_r <= 0:
            raise ValueError(f"For step horn, d_in ({d_in}) must be > d_out ({d_out}).")

        segments = [
            ("move", (0.0, 0.0)),
            ("line", (r_in - chamfer_c, 0.0)),
            ("line", (r_in, chamfer_c)),
        ]

        if fillet_r > delta_r + 1e-4:
            # Single concave circular arc tangent to r_out and intersecting r_in at z_step
            r_arc = float(fillet_r)
            dz = math.sqrt(r_arc**2 - (r_arc - delta_r) ** 2)
            z_arc_end = z_step + dz
            if z_arc_end >= total_length - 5.0:
                raise ValueError("Step fillet extends beyond horn output section.")
            # Midpoint on the circular arc centered at (r_out + r_arc, z_arc_end)
            theta_start = math.acos((r_arc - delta_r) / r_arc)
            theta_mid = theta_start * 0.5
            r_mid = (r_out + r_arc) - r_arc * math.cos(theta_mid)
            z_mid = z_arc_end - r_arc * math.sin(theta_mid)
            segments.extend([
                ("line", (r_in, z_step)),
                ("arc3", (r_mid, z_mid), (r_out, z_arc_end)),
            ])
        elif fillet_r > 0.1:
            r_arc = float(fillet_r)
            z_arc_end = z_step + r_arc
            if z_arc_end >= total_length - 5.0:
                raise ValueError("Step fillet extends beyond horn output section.")
            r_mid = (r_out + r_arc) - r_arc * math.cos(math.pi / 4.0)
            z_mid = z_arc_end - r_arc * math.sin(math.pi / 4.0)
            segments.extend([
                ("line", (r_in, z_step)),
                ("line", (r_out + r_arc, z_step)),
                ("arc3", (r_mid, z_mid), (r_out, z_arc_end)),
            ])
        else:
            segments.extend([
                ("line", (r_in, z_step)),
                ("line", (r_out, z_step)),
            ])

        segments.extend([
            ("line", (r_out, total_length - chamfer_c)),
            ("line", (r_out - chamfer_c, total_length)),
            ("line", (0.0, total_length)),
        ])

    horn = _revolve_xz_profile(segments)

    th_in = get_thread(thread_in)
    horn = _cut_tap_hole(horn, z_face=0.0, direction=1, thread_spec=thread_in)
    horn = _cut_tap_hole(horn, z_face=total_length, direction=-1, thread_spec=thread_out)

    sp_info = (
        dict(spanner_override)
        if spanner_override is not None
        else calc_spanner_flat(d_in, th_in["major_dia"])
    )
    horn = _cut_spanner_flats(
        horn,
        outer_dia=d_in,
        z_start=spanner_offset,
        length=sp_info["length"],
        flat_width=sp_info["width"],
    )
    return horn, sp_info


def _build_tip_body_solid(
    z_horn_end: float,
    thread_spec: str,
    tip_od: float,
    tip_head_length: float,
    tip_stud_length: float,
    tip_flat_width: float,
    tip_chamfer: float,
    tip_bore_dia: float,
    tip_bore_depth: float,
) -> cq.Workplane:
    """Construct the Tip Body (threaded stud + chamfered spanner head + Ø4 shrink-fit bore)."""
    th = get_thread(thread_spec)
    r_stud = th["tap_drill_dia"] / 2.0
    r_head = tip_od / 2.0
    r_bore = tip_bore_dia / 2.0

    z_stud_start = z_horn_end - tip_stud_length
    z_head_end = z_horn_end + tip_head_length
    z_bore_bottom = z_head_end - tip_bore_depth

    c = min(tip_chamfer, r_head - r_bore - 0.5, tip_head_length * 0.5)
    segments: list[tuple[str, Any]] = [
        ("move", (0.0, z_stud_start)),
        ("line", (r_stud - 0.5, z_stud_start)),
        ("line", (r_stud, z_stud_start + 0.5)),
        ("line", (r_stud, z_horn_end)),
        ("line", (r_head, z_horn_end)),
        ("line", (r_head, z_head_end - c)),
        ("line", (r_head - c, z_head_end)),
        ("line", (r_bore, z_head_end)),
        ("line", (r_bore, z_bore_bottom)),
        ("line", (0.0, z_bore_bottom)),
    ]
    tip = _revolve_xz_profile(segments)
    tip = _cut_spanner_flats(
        tip,
        outer_dia=tip_od,
        z_start=z_horn_end,
        length=tip_head_length,
        flat_width=tip_flat_width,
    )
    return tip


def _build_carbide_tooltip_solid(
    z_wc_start: float,
    wc_shank_dia: float = 4.0,
    wc_shank_length: float = 7.4,
    wc_tip_dia: float = 2.4,
    wc_tip_radius: float = 1.2,
    wc_total_length: float = 12.0,
) -> cq.Workplane:
    """Construct the Tungsten Carbide (WC) UNSM tool tip solid."""
    r_shank = wc_shank_dia / 2.0
    r_tip = wc_tip_dia / 2.0
    if wc_tip_radius < r_tip - 1e-6:
        raise ValueError(f"wc_tip_radius ({wc_tip_radius}) must be >= wc_tip_dia/2 ({r_tip}).")

    rear_chamfer = 0.5
    taper_len = r_shank - r_tip  # 45-deg step taper: (4.0 - 2.4)/2 = 0.80 mm
    nose_h = wc_tip_radius - math.sqrt(max(0.0, wc_tip_radius**2 - r_tip**2))

    z0 = z_wc_start
    z_rear_ch = z0 + rear_chamfer
    z_taper_start = z0 + wc_shank_length - taper_len
    z_taper_end = z0 + wc_shank_length
    z_end = z0 + wc_total_length
    z_nose_start = z_end - nose_h

    if z_nose_start <= z_taper_end:
        raise ValueError("Carbide tool tip geometry invalid: nose overlaps shank taper.")

    # Midpoint of spherical nose arc centered at (0, z_end - wc_tip_radius)
    theta_edge = math.asin(min(1.0, r_tip / wc_tip_radius))
    theta_mid = theta_edge * 0.5
    r_mid = wc_tip_radius * math.sin(theta_mid)
    z_mid = (z_end - wc_tip_radius) + wc_tip_radius * math.cos(theta_mid)

    segments: list[tuple[str, Any]] = [
        ("move", (0.0, z0)),
        ("line", (r_shank - rear_chamfer, z0)),
        ("line", (r_shank, z_rear_ch)),
        ("line", (r_shank, z_taper_start)),
        ("line", (r_tip, z_taper_end)),
        ("line", (r_tip, z_nose_start)),
        ("arc3", (r_mid, z_mid), (0.0, z_end)),
    ]
    return _revolve_xz_profile(segments)


def generate_horn_tip_assembly(
    horn_type: str = "step",
    horn_material: str = "Ti-6Al-4V",
    d_in: float = 27.2,
    d_out: float = 16.0,
    total_length: float = 117.0,
    step_z: float | None = None,
    fillet_r: float = 10.0,
    thread_in: str = "3/8-24 UNF",
    thread_out: str = "3/8-24 UNF",
    spanner_offset: float = 15.0,
    spanner_override: dict[str, Any] | None = None,
    tip_material: str = "Ti-6Al-4V",
    tip_od: float = 16.0,
    tip_head_length: float = 8.0,
    tip_stud_length: float = 10.0,
    tip_flat_width: float = 14.0,
    tip_chamfer: float = 2.0,
    tip_bore_dia: float = 4.0,
    tip_bore_depth: float = 4.0,
    wc_shank_dia: float = 4.0,
    wc_shank_length: float = 7.4,
    wc_tip_dia: float = 2.4,
    wc_tip_radius: float = 1.2,
    wc_total_length: float = 12.0,
    assembly_step_path: str | Path = "output/horn_tip_assembly.step",
    horn_step_path: str | Path = "output/horn_only.step",
) -> dict[str, Any]:
    """Generate Horn + Tip + Carbide Tool Tip multi-body STEP and standalone Horn STEP."""
    get_material(horn_material)
    get_material(tip_material)
    get_material("WC")

    horn, spanner_info = _build_horn_solid(
        horn_type=horn_type,
        d_in=d_in,
        d_out=d_out,
        total_length=total_length,
        step_z=step_z,
        fillet_r=fillet_r,
        thread_in=thread_in,
        thread_out=thread_out,
        spanner_offset=spanner_offset,
        spanner_override=spanner_override,
    )

    horn_out = _ensure_parent_dir(horn_step_path)
    cq.exporters.export(horn, str(horn_out), exportType="STEP")

    tip = _build_tip_body_solid(
        z_horn_end=total_length,
        thread_spec=thread_out,
        tip_od=tip_od,
        tip_head_length=tip_head_length,
        tip_stud_length=tip_stud_length,
        tip_flat_width=tip_flat_width,
        tip_chamfer=tip_chamfer,
        tip_bore_dia=tip_bore_dia,
        tip_bore_depth=tip_bore_depth,
    )

    z_wc_start = total_length + tip_head_length - tip_bore_depth
    wc_tool = _build_carbide_tooltip_solid(
        z_wc_start=z_wc_start,
        wc_shank_dia=wc_shank_dia,
        wc_shank_length=wc_shank_length,
        wc_tip_dia=wc_tip_dia,
        wc_tip_radius=wc_tip_radius,
        wc_total_length=wc_total_length,
    )

    assy = cq.Assembly(name="UNSM_Horn_Tip_Assembly")
    assy.add(horn, name="Horn", color=cq.Color(0.65, 0.72, 0.80, 1.0))
    assy.add(tip, name="Tip", color=cq.Color(0.80, 0.75, 0.55, 1.0))
    assy.add(wc_tool, name="WC_Tool", color=cq.Color(0.25, 0.25, 0.28, 1.0))

    assy_out = _ensure_parent_dir(assembly_step_path)
    assy.export(str(assy_out), exportType="STEP")

    total_assy_length = z_wc_start + wc_total_length
    return {
        "mode": "horn_tip_assembly",
        "horn_type": horn_type,
        "materials": {
            "Horn": horn_material,
            "Tip": tip_material,
            "WC_Tool": "WC",
        },
        "assembly_step_path": str(assy_out),
        "horn_step_path": str(horn_out),
        "horn_length": float(total_length),
        "total_assembly_length": round(total_assy_length, 3),
        "spanner_info": spanner_info,
        "parts": {
            "Horn": horn,
            "Tip": tip,
            "WC_Tool": wc_tool,
        },
        "assembly": assy,
    }

"""Automatic frequency optimization (Secant Method) for UNSM boosters and horn-tip assemblies."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.analytical_1d import calc_initial_design
from core.cad_generator import generate_booster, generate_horn_tip_assembly
from core.fea_solver import run_modal_analysis


def _next_length_secant(
    history: list[dict[str, Any]],
    target_freq: float,
    max_step_mm: float = 15.0,
) -> float:
    """Compute the next length estimate using acoustic scaling (iter 1) or Secant method."""
    last = history[-1]
    l_curr = float(last["length_mm"])
    f_curr = float(last["freq_hz"])

    if len(history) >= 2:
        prev = history[-2]
        l_prev = float(prev["length_mm"])
        f_prev = float(prev["freq_hz"])
        if abs(f_curr - f_prev) > 1e-3 and abs(l_curr - l_prev) > 1e-5:
            slope = (f_curr - f_prev) / (l_curr - l_prev)
            if -600.0 <= slope <= -40.0:
                delta = (target_freq - f_curr) / slope
                delta = max(-max_step_mm, min(max_step_mm, delta))
                return round(l_curr + delta, 3)

    # Fallback / first step: inverse-length acoustic scaling (f * L ≈ const)
    l_next = l_curr * (f_curr / target_freq)
    delta = max(-max_step_mm, min(max_step_mm, l_next - l_curr))
    return round(l_curr + delta, 3)


def _compute_sensitivity(history: list[dict[str, Any]]) -> tuple[float, float]:
    """Compute tuning sensitivity df/dL (Hz/mm) and frequency rise per 0.1 mm cut (Hz)."""
    if len(history) < 2:
        last = history[-1]
        est_df_dl = -float(last["freq_hz"]) / float(last["length_mm"])
        return round(est_df_dl, 2), round(abs(est_df_dl) * 0.1, 2)

    p2 = history[-1]
    l2 = float(p2["length_mm"])
    f2 = float(p2["freq_hz"])

    # Prefer the most recent point with a physically valid negative longitudinal slope
    best_p1 = None
    for item in reversed(history[:-1]):
        l1 = float(item["length_mm"])
        f1 = float(item["freq_hz"])
        if abs(l2 - l1) <= 1e-4:
            continue
        slope = (f2 - f1) / (l2 - l1)
        if -1000.0 <= slope <= -10.0:
            best_p1 = item
            break

    if best_p1 is None:
        for item in reversed(history[:-1]):
            if abs(l2 - float(item["length_mm"])) > 1e-4:
                best_p1 = item
                break

    if best_p1 is None:
        est_df_dl = -f2 / l2
        return round(est_df_dl, 2), round(abs(est_df_dl) * 0.1, 2)

    df_dl = (f2 - float(best_p1["freq_hz"])) / (l2 - float(best_p1["length_mm"]))
    shift_0p1 = abs(df_dl) * 0.1
    return round(df_dl, 2), round(shift_0p1, 2)


def optimize_booster(
    target_freq: float = 20000.0,
    material: str = "Ti-6Al-4V",
    d_in: float = 52.0,
    d_out: float = 34.6,
    flange_thickness: float = 14.0,
    flange_preset_od: float | None = None,
    flange_override: dict[str, float] | None = None,
    thread_in: str = "1/2-20 UNF",
    thread_out: str = "3/8-24 UNF",
    spanner_side: str = "out",
    spanner_offset: float = 8.0,
    spanner_override: dict[str, Any] | None = None,
    initial_length: float | None = None,
    tol_hz: float = 50.0,
    max_iter: int = 10,
    tuning_allowance_mm: float = 1.0,
    output_dir: str | Path = "output",
    name_prefix: str = "booster",
    mesh_size_min: float = 2.0,
    mesh_size_max: float = 6.5,
) -> dict[str, Any]:
    """Optimize a single-piece UNSM booster length and nodal flange position via 3D FEA."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tuned_step = out_dir / f"{name_prefix}_tuned.step"
    raw_step = out_dir / f"{name_prefix}_raw.step"

    if initial_length is None:
        init_1d = calc_initial_design(
            target_freq=target_freq,
            material=material,
            d_in=d_in,
            d_out=d_out,
            profile="step" if abs(d_in - d_out) > 1e-6 else "straight",
        )
        curr_length = float(init_1d["initial_length_mm"])
        curr_node_z = float(init_1d["node_z_mm"])
    else:
        curr_length = float(initial_length)
        curr_node_z = curr_length * 0.5

    history: list[dict[str, Any]] = []
    converged = False
    last_fea: dict[str, Any] = {}
    last_cad: dict[str, Any] = {}

    # Phase 1 & Phase 2: Secant length tuning with fixed flange_ratio,
    # followed by 1st-convergence nodal flange relocation and Phase 2 tuning.
    relocated_once = False
    flange_ratio = curr_node_z / curr_length
    phase_history: list[dict[str, Any]] = []
    for it in range(1, max_iter + 1):
        curr_node_z = round(curr_length * flange_ratio, 3)
        last_cad = generate_booster(
            material=material,
            d_in=d_in,
            d_out=d_out,
            total_length=curr_length,
            node_z=curr_node_z,
            flange_thickness=flange_thickness,
            flange_preset_od=flange_preset_od,
            flange_override=flange_override,
            thread_in=thread_in,
            thread_out=thread_out,
            spanner_side=spanner_side,
            spanner_offset=spanner_offset,
            spanner_override=spanner_override,
            output_path=tuned_step,
        )
        last_fea = run_modal_analysis(
            step_path=tuned_step,
            part_materials={"Booster": material},
            target_freq=target_freq,
            mesh_size_min=mesh_size_min,
            mesh_size_max=mesh_size_max,
        )
        freq = float(last_fea["freq_hz"])
        err = freq - target_freq
        fea_node_z = float(last_fea["node_z_mm"])

        entry = {
            "iter": it,
            "phase": 2 if relocated_once else 1,
            "length_mm": round(curr_length, 3),
            "node_z_set_mm": round(curr_node_z, 3),
            "node_z_fea_mm": round(fea_node_z, 3),
            "freq_hz": round(freq, 2),
            "error_hz": round(err, 2),
            "gain": last_fea["gain"],
        }
        history.append(entry)
        phase_history.append(entry)

        if abs(err) <= tol_hz:
            if not relocated_once and abs(fea_node_z - curr_node_z) > 0.5:
                # Phase 2: relocate integral flange to FEA nodal plane and re-converge length
                new_node_z = 0.5 * (curr_node_z + fea_node_z)
                flange_ratio = new_node_z / curr_length
                relocated_once = True
                phase_history = []
                continue
            converged = True
            break

        curr_length = _next_length_secant(phase_history, target_freq)

    # Ensure at least 2 distinct lengths exist for accurate FEA sensitivity df/dL
    distinct_lengths = {round(h["length_mm"], 3) for h in history}
    if len(distinct_lengths) < 2 and tuning_allowance_mm > 0:
        # Raw STEP FEA check provides an exact sensitivity pair too (computed below)
        pass

    l_tuned = round(curr_length, 3)
    l_raw = round(l_tuned + float(tuning_allowance_mm), 3)

    # Generate manufacturing raw STEP (L_tuned + tuning_allowance_mm)
    raw_node_z = curr_node_z + float(tuning_allowance_mm) * (curr_node_z / l_tuned)
    generate_booster(
        material=material,
        d_in=d_in,
        d_out=d_out,
        total_length=l_raw,
        node_z=raw_node_z,
        flange_thickness=flange_thickness,
        flange_preset_od=flange_preset_od,
        flange_override=flange_override,
        thread_in=thread_in,
        thread_out=thread_out,
        spanner_side=spanner_side,
        spanner_offset=spanner_offset,
        spanner_override=spanner_override,
        output_path=raw_step,
    )

    # If Phase 2 (or Phase 1) converged on 1st point, run 1 quick FEA on raw_step for exact df/dL
    distinct_phase = {round(h["length_mm"], 3) for h in phase_history}
    if len(distinct_phase) < 2:
        raw_fea = run_modal_analysis(
            step_path=raw_step,
            part_materials={"Booster": material},
            target_freq=target_freq,
            mesh_size_min=mesh_size_min,
            mesh_size_max=mesh_size_max,
        )
        sens_history = phase_history + [{"length_mm": l_raw, "freq_hz": raw_fea["freq_hz"]}]
    else:
        sens_history = phase_history

    df_dl, shift_0p1 = _compute_sensitivity(sens_history)

    return {
        "mode": "booster",
        "converged": converged,
        "target_freq": float(target_freq),
        "final_freq_hz": last_fea["freq_hz"],
        "freq_error_hz": round(last_fea["freq_hz"] - target_freq, 2),
        "L_tuned": l_tuned,
        "L_raw": l_raw,
        "tuning_allowance_mm": float(tuning_allowance_mm),
        "node_z_mm": last_fea["node_z_mm"],
        "flange_node_z_mm": round(curr_node_z, 3),
        "gain": last_fea["gain"],
        "max_vm_pos_mm": last_fea["max_vm_pos_mm"],
        "df_dL_hz_per_mm": df_dl,
        "shift_per_0p1mm_cut_hz": shift_0p1,
        "tuned_step_path": str(tuned_step),
        "raw_step_path": str(raw_step),
        "flange_info": last_cad.get("flange_info"),
        "spanner_info": last_cad.get("spanner_info"),
        "history": history,
        "fea_result": last_fea,
    }


def optimize_horn_tip_assembly(
    target_freq: float = 20000.0,
    horn_type: str = "step",
    horn_material: str = "Ti-6Al-4V",
    d_in: float = 27.2,
    d_out: float = 16.0,
    fillet_r: float = 10.0,
    step_z: float | None = None,
    step_ratio: float | None = None,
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
    initial_length: float | None = None,
    tol_hz: float = 50.0,
    max_iter: int = 10,
    tuning_allowance_mm: float = 1.0,
    output_dir: str | Path = "output",
    name_prefix: str = "horn_tip",
    mesh_size_min: float = 0.8,
    mesh_size_max: float = 3.5,
) -> dict[str, Any]:
    """Optimize Horn length in a fixed Tip + WC Tool Tip assembly via Secant FEA loop."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    assy_tuned_step = out_dir / f"{name_prefix}_assembly_tuned.step"
    horn_tuned_step = out_dir / f"{name_prefix}_horn_tuned.step"
    assy_raw_step = out_dir / f"{name_prefix}_assembly_raw.step"
    horn_raw_step = out_dir / f"{name_prefix}_horn_raw.step"

    if initial_length is None:
        ratio = 0.5 if step_ratio is None else float(step_ratio)
        init_1d = calc_initial_design(
            target_freq=target_freq,
            material=horn_material,
            d_in=d_in,
            d_out=d_out,
            profile=horn_type,
            step_ratio=ratio,
        )
        # Subtract tip+WC effective overhang (~12mm) as a smart 1D starting guess
        curr_length = max(40.0, round(float(init_1d["initial_length_mm"]) - 10.0, 2))
    else:
        curr_length = float(initial_length)

    if step_ratio is not None:
        eff_step_ratio = float(step_ratio)
    elif step_z is not None:
        eff_step_ratio = float(step_z) / curr_length
    else:
        eff_step_ratio = 0.5

    part_materials = {
        "Horn": horn_material,
        "Tip": tip_material,
        "WC_Tool": "WC",
    }

    history: list[dict[str, Any]] = []
    converged = False
    last_fea: dict[str, Any] = {}
    last_cad: dict[str, Any] = {}

    for it in range(1, max_iter + 1):
        curr_step_z = round(curr_length * eff_step_ratio, 3) if horn_type == "step" else None
        last_cad = generate_horn_tip_assembly(
            horn_type=horn_type,
            horn_material=horn_material,
            d_in=d_in,
            d_out=d_out,
            total_length=curr_length,
            step_z=curr_step_z,
            fillet_r=fillet_r,
            thread_in=thread_in,
            thread_out=thread_out,
            spanner_offset=spanner_offset,
            spanner_override=spanner_override,
            tip_material=tip_material,
            tip_od=tip_od,
            tip_head_length=tip_head_length,
            tip_stud_length=tip_stud_length,
            tip_flat_width=tip_flat_width,
            tip_chamfer=tip_chamfer,
            tip_bore_dia=tip_bore_dia,
            tip_bore_depth=tip_bore_depth,
            wc_shank_dia=wc_shank_dia,
            wc_shank_length=wc_shank_length,
            wc_tip_dia=wc_tip_dia,
            wc_tip_radius=wc_tip_radius,
            wc_total_length=wc_total_length,
            assembly_step_path=assy_tuned_step,
            horn_step_path=horn_tuned_step,
        )
        last_fea = run_modal_analysis(
            step_path=assy_tuned_step,
            part_materials=part_materials,
            target_freq=target_freq,
            mesh_size_min=mesh_size_min,
            mesh_size_max=mesh_size_max,
        )
        freq = float(last_fea["freq_hz"])
        err = freq - target_freq

        history.append({
            "iter": it,
            "length_mm": round(curr_length, 3),
            "step_z_mm": curr_step_z,
            "freq_hz": round(freq, 2),
            "error_hz": round(err, 2),
            "gain": last_fea["gain"],
            "node_z_mm": last_fea["node_z_mm"],
        })

        if abs(err) <= tol_hz:
            converged = True
            break

        curr_length = _next_length_secant(history, target_freq)

    l_tuned = round(curr_length, 3)
    l_raw = round(l_tuned + float(tuning_allowance_mm), 3)
    raw_step_z = round(l_raw * eff_step_ratio, 3) if horn_type == "step" else None

    # Manufacturing raw STEP (L_tuned + tuning_allowance_mm)
    generate_horn_tip_assembly(
        horn_type=horn_type,
        horn_material=horn_material,
        d_in=d_in,
        d_out=d_out,
        total_length=l_raw,
        step_z=raw_step_z,
        fillet_r=fillet_r,
        thread_in=thread_in,
        thread_out=thread_out,
        spanner_offset=spanner_offset,
        spanner_override=spanner_override,
        tip_material=tip_material,
        tip_od=tip_od,
        tip_head_length=tip_head_length,
        tip_stud_length=tip_stud_length,
        tip_flat_width=tip_flat_width,
        tip_chamfer=tip_chamfer,
        tip_bore_dia=tip_bore_dia,
        tip_bore_depth=tip_bore_depth,
        wc_shank_dia=wc_shank_dia,
        wc_shank_length=wc_shank_length,
        wc_tip_dia=wc_tip_dia,
        wc_tip_radius=wc_tip_radius,
        wc_total_length=wc_total_length,
        assembly_step_path=assy_raw_step,
        horn_step_path=horn_raw_step,
    )

    distinct_lengths = {round(h["length_mm"], 3) for h in history}
    if len(distinct_lengths) < 2:
        raw_fea = run_modal_analysis(
            step_path=assy_raw_step,
            part_materials=part_materials,
            target_freq=target_freq,
            mesh_size_min=mesh_size_min,
            mesh_size_max=mesh_size_max,
        )
        sens_history = history + [{"length_mm": l_raw, "freq_hz": raw_fea["freq_hz"]}]
    else:
        sens_history = history

    df_dl, shift_0p1 = _compute_sensitivity(sens_history)

    return {
        "mode": "horn_tip_assembly",
        "converged": converged,
        "target_freq": float(target_freq),
        "horn_type": horn_type,
        "materials": part_materials,
        "final_freq_hz": last_fea["freq_hz"],
        "freq_error_hz": round(last_fea["freq_hz"] - target_freq, 2),
        "L_tuned": l_tuned,
        "L_raw": l_raw,
        "tuning_allowance_mm": float(tuning_allowance_mm),
        "step_z_tuned": round(l_tuned * eff_step_ratio, 3) if horn_type == "step" else None,
        "step_z_raw": raw_step_z,
        "node_z_mm": last_fea["node_z_mm"],
        "gain": last_fea["gain"],
        "max_vm_pos_mm": last_fea["max_vm_pos_mm"],
        "df_dL_hz_per_mm": df_dl,
        "shift_per_0p1mm_cut_hz": shift_0p1,
        "assembly_tuned_step_path": str(assy_tuned_step),
        "horn_tuned_step_path": str(horn_tuned_step),
        "assembly_raw_step_path": str(assy_raw_step),
        "horn_raw_step_path": str(horn_raw_step),
        "spanner_info": last_cad.get("spanner_info"),
        "history": history,
        "fea_result": last_fea,
    }

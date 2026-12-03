"""3D FEA modal analysis pipeline using Gmsh (C3D10) and CalculiX (ccx)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any

import gmsh
import numpy as np

from config.materials import get_material


def _find_ccx_executable() -> Path:
    """Locate CalculiX (ccx) executable."""
    for candidate in ("ccx", "ccx.exe", "ccx_static", "ccx_static.exe"):
        found = shutil.which(candidate)
        if found:
            return Path(found)

    fallback = Path(r"C:\CalculiX\calculix_2.23_4win\ccx.exe")
    if fallback.exists():
        return fallback

    raise FileNotFoundError(
        "CalculiX (ccx) executable not found. Run check_env.py to verify installation."
    )


def _create_ascii_workdir() -> Path:
    """Create a pure-ASCII scratch directory so CalculiX never sees Unicode paths."""
    if os.name == "nt":
        base = Path(r"C:\CalculiX\_work")
        try:
            base.mkdir(parents=True, exist_ok=True)
            workdir = base / f"run_{uuid.uuid4().hex[:10]}"
            workdir.mkdir(parents=True, exist_ok=True)
            return workdir
        except Exception:
            pass
    return Path(tempfile.mkdtemp(prefix="unsm_fea_"))


def _assign_volumes_to_parts(
    raw_volumes: list[tuple[int, int]],
    part_names: list[str],
) -> dict[str, tuple[int, int]]:
    """Map imported OCC volume dimTags deterministically to part names by Z bounds."""
    if len(raw_volumes) != len(part_names):
        raise RuntimeError(
            f"Expected {len(part_names)} STEP volumes ({part_names}), "
            f"but Gmsh imported {len(raw_volumes)}."
        )
    if len(part_names) == 1:
        return {part_names[0]: raw_volumes[0]}

    if set(part_names) == {"Horn", "Tip", "WC_Tool"}:
        # Sort by zmin then zmax: Horn starts at Z=0, Tip is middle, WC_Tool ends at Z_max
        info = []
        for dt in raw_volumes:
            xmin, ymin, zmin, xmax, ymax, zmax = gmsh.model.occ.getBoundingBox(dt[0], dt[1])
            info.append((zmin, zmax, dt))
        horn_dt = min(info, key=lambda x: x[0])[2]
        remaining = [item for item in info if item[2] != horn_dt]
        wc_dt = max(remaining, key=lambda x: x[1])[2]
        tip_dt = [item[2] for item in remaining if item[2] != wc_dt][0]
        return {"Horn": horn_dt, "Tip": tip_dt, "WC_Tool": wc_dt}

    # Generic fallback: sort by zmin
    sorted_vols = sorted(
        raw_volumes,
        key=lambda dt: gmsh.model.occ.getBoundingBox(dt[0], dt[1])[2],
    )
    return dict(zip(part_names, sorted_vols))


def mesh_step_to_c3d10(
    step_path: str | Path,
    part_materials: dict[str, str],
    mesh_size_min: float = 0.8,
    mesh_size_max: float = 3.5,
) -> dict[str, Any]:
    """Import a STEP file in Gmsh, conformally fragment multi-body interfaces, and mesh as C3D10."""
    step_file = Path(step_path)
    if not step_file.exists():
        raise FileNotFoundError(f"STEP file not found: {step_file}")

    part_names = list(part_materials.keys())
    for mat_name in part_materials.values():
        get_material(mat_name)

    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        gmsh.option.setNumber("Mesh.SecondOrderLinear", 1)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMin", float(mesh_size_min))
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", float(mesh_size_max))
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 6)
        gmsh.option.setNumber("Mesh.Optimize", 1)
        gmsh.option.setNumber("Mesh.OptimizeNetgen", 1)

        imported = gmsh.model.occ.importShapes(str(step_file))
        raw_vols = [(dim, tag) for dim, tag in imported if dim == 3]
        if not raw_vols:
            raw_vols = gmsh.model.occ.getEntities(3)

        part_to_raw = _assign_volumes_to_parts(raw_vols, part_names)

        if len(part_names) > 1:
            ordered_raw = [part_to_raw[name] for name in part_names]
            _, out_map = gmsh.model.occ.fragment(ordered_raw, [])
            part_to_vols: dict[str, list[int]] = {}
            claimed: set[int] = set()
            # Assign from tip->horn if any overlap existed; normal touching interfaces have disjoint volumes
            for idx in reversed(range(len(part_names))):
                name = part_names[idx]
                tags = [tag for dim, tag in out_map[idx] if dim == 3 and tag not in claimed]
                if not tags:
                    tags = [tag for dim, tag in out_map[idx] if dim == 3]
                part_to_vols[name] = tags
                claimed.update(tags)
        else:
            only_name = part_names[0]
            part_to_vols = {only_name: [part_to_raw[only_name][1]]}

        gmsh.model.occ.synchronize()

        for p_idx, name in enumerate(part_names, start=1):
            vol_tags = part_to_vols[name]
            if not vol_tags:
                raise RuntimeError(f"No post-fragment volume found for part '{name}'.")
            pg = gmsh.model.addPhysicalGroup(3, vol_tags, tag=p_idx)
            gmsh.model.setPhysicalName(3, pg, name)

        gmsh.model.mesh.generate(3)

        # Extract nodes
        node_tags, coords_flat, _ = gmsh.model.mesh.getNodes()
        node_tags_arr = np.asarray(node_tags, dtype=np.int64)
        coords_arr = np.asarray(coords_flat, dtype=np.float64).reshape(-1, 3)

        # Re-index nodes densely 1..N for CalculiX
        tag_to_idx = {int(t): i + 1 for i, t in enumerate(node_tags_arr)}
        node_coords = coords_arr

        # Extract 10-node tetrahedra (Gmsh element type 11) per part
        elements_by_part: dict[str, list[tuple[int, list[int]]]] = {}
        elem_counter = 1
        for name in part_names:
            part_elems: list[tuple[int, list[int]]] = []
            for vol_tag in part_to_vols[name]:
                elem_types, _, elem_nodes = gmsh.model.mesh.getElements(3, vol_tag)
                for etype, enodes in zip(elem_types, elem_nodes):
                    if int(etype) != 11:
                        continue
                    conn = np.asarray(enodes, dtype=np.int64).reshape(-1, 10)
                    for row in conn:
                        # Permute Gmsh 10-node tet (8, 9 swapped) -> CalculiX C3D10
                        reordered = [
                            tag_to_idx[int(row[0])],
                            tag_to_idx[int(row[1])],
                            tag_to_idx[int(row[2])],
                            tag_to_idx[int(row[3])],
                            tag_to_idx[int(row[4])],
                            tag_to_idx[int(row[5])],
                            tag_to_idx[int(row[6])],
                            tag_to_idx[int(row[7])],
                            tag_to_idx[int(row[9])],
                            tag_to_idx[int(row[8])],
                        ]
                        part_elems.append((elem_counter, reordered))
                        elem_counter += 1
            if not part_elems:
                raise RuntimeError(f"No C3D10 elements generated for part '{name}'.")
            elements_by_part[name] = part_elems

        return {
            "node_coords": node_coords,
            "num_nodes": int(len(node_coords)),
            "num_elements": elem_counter - 1,
            "elements_by_part": elements_by_part,
            "part_materials": dict(part_materials),
        }
    finally:
        if gmsh.isInitialized():
            gmsh.finalize()


def _write_calculix_inp(
    mesh_data: dict[str, Any],
    inp_path: Path,
    num_modes: int = 25,
) -> None:
    """Write a CalculiX free-free *FREQUENCY input deck (mm, tonne, s, N, MPa)."""
    lines: list[str] = [
        "*HEADING",
        "UNSM Tool Designer Modal Analysis (C3D10, mm-tonne-s)",
        "*NODE, NSET=NALL",
    ]

    coords = mesh_data["node_coords"]
    for idx, (x, y, z) in enumerate(coords, start=1):
        lines.append(f"{idx}, {x:.6f}, {y:.6f}, {z:.6f}")

    for part_name, elems in mesh_data["elements_by_part"].items():
        elset = f"EL_{part_name.upper()}"
        lines.append(f"*ELEMENT, TYPE=C3D10, ELSET={elset}")
        for eid, nids in elems:
            lines.append(f"{eid}, " + ", ".join(str(n) for n in nids))

    # Material definitions (grouped by unique material name)
    used_mats = sorted(set(mesh_data["part_materials"].values()))
    for mat_name in used_mats:
        mat = get_material(mat_name)
        mat_id = re.sub(r"[^A-Za-z0-9_]", "_", mat_name.upper())
        lines.extend([
            f"*MATERIAL, NAME=MAT_{mat_id}",
            "*ELASTIC",
            f"{mat['E_mpa']:.3f}, {mat['nu']:.6f}",
            "*DENSITY",
            f"{mat['rho_tonne_mm3']:.6e}",
        ])

    for part_name, mat_name in mesh_data["part_materials"].items():
        elset = f"EL_{part_name.upper()}"
        mat_id = re.sub(r"[^A-Za-z0-9_]", "_", mat_name.upper())
        lines.append(f"*SOLID SECTION, ELSET={elset}, MATERIAL=MAT_{mat_id}")

    lines.extend([
        "*STEP",
        "*FREQUENCY, SOLVER=SPOOLES",
        f"{int(num_modes)}",
        "*NODE FILE",
        "U",
        "*EL FILE",
        "S",
        "*END STEP",
    ])

    inp_path.write_text("\n".join(lines) + "\n", encoding="ascii")


def _parse_dat_frequencies(dat_path: Path) -> dict[int, float]:
    """Parse eigenfrequencies (Hz) per mode number from CalculiX .dat file."""
    freqs: dict[int, float] = {}
    in_table = False
    for line in dat_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "E I G E N V A L U E   O U T P U T" in line:
            in_table = True
            continue
        if in_table:
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("MODE NO"):
                continue
            parts = stripped.split()
            if len(parts) >= 4 and parts[0].isdigit():
                try:
                    mode_no = int(parts[0])
                    freq_hz = float(parts[3])
                    freqs[mode_no] = freq_hz
                except ValueError:
                    pass
            elif freqs and not parts[0].isdigit():
                break
    return freqs


def _parse_frd_modes(frd_path: Path, num_nodes: int) -> list[dict[str, Any]]:
    """Parse displacement and stress vectors per mode from CalculiX ASCII .frd."""
    modes_by_step: dict[int, dict[str, Any]] = {}
    cur_mode: dict[str, Any] | None = None
    cur_block: str | None = None

    with frd_path.open("r", encoding="ascii", errors="ignore") as f:
        for raw_line in f:
            if raw_line.startswith("  100CL") or raw_line.startswith(" 100CL"):
                # Format: "  100CL  101 0.00000E+00       14145                     2    1MODAL      1"
                parts = raw_line.split()
                try:
                    step_id = int(parts[1])
                except (IndexError, ValueError):
                    step_id = len(modes_by_step) + 1
                try:
                    freq_val = float(raw_line[13:25].strip())
                except ValueError:
                    freq_val = 0.0

                if step_id not in modes_by_step:
                    modes_by_step[step_id] = {
                        "step_id": step_id,
                        "freq_frd": freq_val,
                        "disp": np.zeros((num_nodes, 3), dtype=np.float64),
                        "stress": np.zeros((num_nodes, 6), dtype=np.float64),
                    }
                cur_mode = modes_by_step[step_id]
                cur_block = None
                continue

            if cur_mode is None:
                continue

            if raw_line.startswith(" -4"):
                header = raw_line[4:].strip()
                if header.startswith("DISP"):
                    cur_block = "DISP"
                elif header.startswith("STRESS"):
                    cur_block = "STRESS"
                else:
                    cur_block = None
                continue

            if raw_line.startswith(" -3"):
                cur_block = None
                continue

            if raw_line.startswith(" -1") and cur_block is not None:
                nid = int(raw_line[3:13])
                idx = nid - 1
                if not (0 <= idx < num_nodes):
                    continue
                if cur_block == "DISP":
                    ux = float(raw_line[13:25])
                    uy = float(raw_line[25:37])
                    uz = float(raw_line[37:49])
                    cur_mode["disp"][idx] = (ux, uy, uz)
                elif cur_block == "STRESS":
                    sxx = float(raw_line[13:25])
                    syy = float(raw_line[25:37])
                    szz = float(raw_line[37:49])
                    sxy = float(raw_line[49:61])
                    syz = float(raw_line[61:73])
                    szx = float(raw_line[73:85])
                    cur_mode["stress"][idx] = (sxx, syy, szz, sxy, syz, szx)

    return [modes_by_step[k] for k in sorted(modes_by_step.keys())]


def _compute_nodal_plane_z(
    z_coords: np.ndarray,
    uz: np.ndarray,
    bins: int = 60,
) -> tuple[float, list[float], list[float]]:
    """Estimate Z coordinate of the longitudinal displacement nodal plane (uz = 0) and Z profile."""
    z_min = float(np.min(z_coords))
    z_max = float(np.max(z_coords))
    edges = np.linspace(z_min, z_max, bins + 1)
    centers: list[float] = []
    mean_uz: list[float] = []
    for i in range(bins):
        if i < bins - 1:
            mask = (z_coords >= edges[i]) & (z_coords < edges[i + 1])
        else:
            mask = (z_coords >= edges[i]) & (z_coords <= edges[i + 1])
        if np.any(mask):
            centers.append(float(0.5 * (edges[i] + edges[i + 1])))
            mean_uz.append(float(np.mean(uz[mask])))

    if len(centers) < 2:
        return 0.5 * (z_min + z_max), centers, mean_uz

    # Search for sign change near the middle of the component
    z_mid = 0.5 * (z_min + z_max)
    crossings: list[float] = []
    for i in range(len(centers) - 1):
        u0, u1 = mean_uz[i], mean_uz[i + 1]
        if u0 == 0.0:
            crossings.append(centers[i])
        elif u0 * u1 < 0.0:
            frac = abs(u0) / (abs(u0) + abs(u1))
            z_cross = centers[i] + frac * (centers[i + 1] - centers[i])
            crossings.append(z_cross)

    if crossings:
        node_z = float(min(crossings, key=lambda zc: abs(zc - z_mid)))
    else:
        node_z = float(centers[int(np.argmin(np.abs(mean_uz)))])
    return node_z, centers, mean_uz


def run_modal_analysis(
    step_path: str | Path,
    part_materials: dict[str, str],
    target_freq: float | None = None,
    mesh_size_min: float = 0.8,
    mesh_size_max: float = 3.5,
    num_modes: int = 20,
    timeout_sec: int = 300,
    keep_workdir: bool = False,
) -> dict[str, Any]:
    """Run full 3D Free-Free modal FEA on a STEP model and extract longitudinal mode metrics."""
    ccx_exe = _find_ccx_executable()
    workdir = _create_ascii_workdir()
    src_step = Path(step_path).resolve()
    local_step = workdir / "model.step"
    shutil.copy2(src_step, local_step)

    try:
        mesh_data = mesh_step_to_c3d10(
            local_step,
            part_materials=part_materials,
            mesh_size_min=mesh_size_min,
            mesh_size_max=mesh_size_max,
        )
        inp_path = workdir / "job.inp"
        _write_calculix_inp(mesh_data, inp_path, num_modes=num_modes)

        env = os.environ.copy()
        env.setdefault("OMP_NUM_THREADS", str(min(4, os.cpu_count() or 2)))
        proc = subprocess.run(
            [str(ccx_exe), "-i", "job"],
            cwd=str(workdir),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            env=env,
        )
        dat_path = workdir / "job.dat"
        frd_path = workdir / "job.frd"
        if proc.returncode != 0 or not dat_path.exists() or not frd_path.exists():
            raise RuntimeError(
                f"CalculiX failed (exit={proc.returncode}):\n"
                f"STDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-1000:]}"
            )

        dat_freqs = _parse_dat_frequencies(dat_path)
        frd_modes = _parse_frd_modes(frd_path, mesh_data["num_nodes"])
        if not frd_modes:
            raise RuntimeError("No modal results found in CalculiX .frd output.")

        coords = mesh_data["node_coords"]
        z_coords = coords[:, 2]
        z_min = float(np.min(z_coords))
        z_max = float(np.max(z_coords))
        in_mask = z_coords <= (z_min + 0.35)
        out_mask = z_coords >= (z_max - 0.50)

        mode_summaries: list[dict[str, Any]] = []
        opp_modes: list[dict[str, Any]] = []
        all_elastic: list[dict[str, Any]] = []

        for idx, mdata in enumerate(frd_modes, start=1):
            freq = dat_freqs.get(idx, mdata["freq_frd"])
            if freq <= 1000.0:
                continue  # skip 6 rigid-body zero modes

            disp = mdata["disp"]
            total_energy = float(np.sum(disp**2))
            if total_energy <= 0.0:
                continue
            z_energy = float(np.sum(disp[:, 2] ** 2))
            z_ratio = z_energy / total_energy

            uz_in = float(np.mean(disp[in_mask, 2])) if np.any(in_mask) else 0.0
            uz_out = float(np.mean(disp[out_mask, 2])) if np.any(out_mask) else 0.0
            opposite_phase = (uz_in * uz_out) < 0.0

            summary = {
                "mode_number": idx,
                "freq_hz": round(freq, 2),
                "z_ratio": round(z_ratio, 4),
                "opposite_phase": bool(opposite_phase),
                "uz_in": uz_in,
                "uz_out": uz_out,
                "disp": disp,
                "stress": mdata["stress"],
            }
            mode_summaries.append({k: v for k, v in summary.items() if k not in ("disp", "stress")})
            all_elastic.append(summary)
            if opposite_phase:
                opp_modes.append(summary)

        if target_freq is not None:
            in_window = [
                c for c in opp_modes if 0.65 * target_freq <= c["freq_hz"] <= 1.35 * target_freq
            ]
            if in_window:
                selected = max(in_window, key=lambda c: c["z_ratio"])
            elif opp_modes:
                selected = max(opp_modes, key=lambda c: c["z_ratio"])
            elif all_elastic:
                in_wide = [
                    c for c in all_elastic if 0.50 * target_freq <= c["freq_hz"] <= 1.60 * target_freq
                ]
                selected = max(in_wide or all_elastic, key=lambda c: c["z_ratio"])
            else:
                raise RuntimeError(
                    f"Could not identify longitudinal mode. Parsed modes: {mode_summaries}"
                )
        else:
            strong_opp = [c for c in opp_modes if c["z_ratio"] >= 0.65]
            if strong_opp:
                selected = min(strong_opp, key=lambda c: c["freq_hz"])
            elif opp_modes:
                selected = max(opp_modes, key=lambda c: c["z_ratio"])
            elif all_elastic:
                selected = max(all_elastic, key=lambda c: c["z_ratio"])
            else:
                raise RuntimeError(
                    f"Could not identify longitudinal mode. Parsed modes: {mode_summaries}"
                )

        disp_sel = selected["disp"]
        stress_sel = selected["stress"]
        uz_sel = disp_sel[:, 2]

        # Amplification ratio (output end Z-disp / input end Z-disp)
        uz_in_abs = abs(selected["uz_in"])
        uz_out_abs = abs(selected["uz_out"])
        gain = (uz_out_abs / uz_in_abs) if uz_in_abs > 1e-12 else 0.0

        # Nodal plane Z coordinate and axial displacement profile
        node_z_mm, profile_z, profile_uz = _compute_nodal_plane_z(z_coords, uz_sel)
        ref_in = selected["uz_in"] if abs(selected["uz_in"]) > 1e-12 else 1.0
        profile_uz_norm = [round(float(u / ref_in), 4) for u in profile_uz]
        profile_z_round = [round(float(z), 3) for z in profile_z]

        # Von Mises stress at every node (normalized to modal displacement scale)
        sxx, syy, szz, sxy, syz, szx = (
            stress_sel[:, 0],
            stress_sel[:, 1],
            stress_sel[:, 2],
            stress_sel[:, 3],
            stress_sel[:, 4],
            stress_sel[:, 5],
        )
        vm = np.sqrt(
            0.5
            * (
                (sxx - syy) ** 2
                + (syy - szz) ** 2
                + (szz - sxx) ** 2
                + 6.0 * (sxy**2 + syz**2 + szx**2)
            )
        )
        max_vm_idx = int(np.argmax(vm))
        max_vm_pos = coords[max_vm_idx]

        return {
            "freq_hz": round(float(selected["freq_hz"]), 2),
            "mode_number": int(selected["mode_number"]),
            "z_ratio": round(float(selected["z_ratio"]), 4),
            "gain": round(float(gain), 4),
            "node_z_mm": round(float(node_z_mm), 3),
            "max_vm_stress_modal": round(float(vm[max_vm_idx]), 3),
            "max_vm_pos_mm": (
                round(float(max_vm_pos[0]), 3),
                round(float(max_vm_pos[1]), 3),
                round(float(max_vm_pos[2]), 3),
            ),
            "z_bounds_mm": (round(z_min, 3), round(z_max, 3)),
            "num_nodes": mesh_data["num_nodes"],
            "num_elements": mesh_data["num_elements"],
            "part_materials": mesh_data["part_materials"],
            "axial_profile": {
                "z_mm": profile_z_round,
                "uz_norm": profile_uz_norm,
            },
            "all_modes": mode_summaries,
        }
    finally:
        if not keep_workdir:
            shutil.rmtree(workdir, ignore_errors=True)

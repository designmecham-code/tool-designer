"""Streamlit Web UI for UNSM Tool Designer."""

from __future__ import annotations

import io
import os
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import streamlit as st

from config.benchmarks import BENCHMARKS
from config.design_rules import calc_booster_flange, calc_spanner_flat
from config.materials import MATERIALS
from config.threads import THREADS, get_thread
from core import (
    calc_initial_design,
    generate_drawings_and_report,
    optimize_booster,
    optimize_horn_tip_assembly,
)

st.set_page_config(
    page_title="UNSM Tool Designer | 초음파 공진기 자동 설계·해석",
    page_icon="⚙️",
    layout="wide",
)

MATERIAL_OPTIONS = ["Ti-6Al-4V", "Al7075"]
THREAD_OPTIONS = list(THREADS.keys())


def _get_output_dir() -> Path:
    """Return writable output directory (temp dir on serverless/Vercel, output/ui_runs locally)."""
    if os.environ.get("VERCEL"):
        out_dir = Path(tempfile.gettempdir()) / "unsm_tool_designer_outputs"
        out_dir.mkdir(parents=True, exist_ok=True)
        return out_dir
    local_dir = Path("output") / "ui_runs"
    try:
        local_dir.mkdir(parents=True, exist_ok=True)
        return local_dir
    except Exception:
        fallback = Path(tempfile.gettempdir()) / "unsm_tool_designer_outputs"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def _build_zip_bytes(file_paths: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p_str in file_paths:
            p = Path(p_str)
            if p.exists():
                zf.write(p, arcname=p.name)
    buf.seek(0)
    return buf.read()


def main() -> None:
    st.title("⚙️ UNSM Tool Designer — 초음파 공진기 자동 설계 · FEA 해석 · 도면 생성")
    st.caption(
        "CadQuery + Gmsh(C3D10) + CalculiX(SPOOLES) 기반 반파장 공진기 자동 튜닝 및 STEP/DXF/PDF 생성 시스템"
    )

    with st.sidebar:
        st.header("1. 설계 모드 및 기준 프리셋")
        design_mode = st.radio(
            "설계 모드 선택",
            options=["모드 A: 부스터 단품", "모드 B: 혼 + 팁 + 초경 툴팁 조립품"],
            index=1,
        )
        is_booster = design_mode.startswith("모드 A")

        if is_booster:
            preset_choice = st.selectbox(
                "기준 사양 프리셋",
                options=["20kHz 부스터 (Ø52→Ø34.6)", "27kHz 부스터 (Ø40→Ø28)", "직접 입력"],
                index=0,
            )
            if preset_choice.startswith("20kHz"):
                bm = BENCHMARKS["20kHz_booster"]
            elif preset_choice.startswith("27kHz"):
                bm = BENCHMARKS["27kHz_booster"]
            else:
                bm = BENCHMARKS["20kHz_booster"]
        else:
            preset_choice = st.selectbox(
                "기준 사양 프리셋",
                options=[
                    "20kHz 스텝혼 (Ø27.2→Ø16, R10)",
                    "20kHz 스트레이트혼 (Ø31)",
                    "27kHz 스텝혼 (Ø27→Ø16, R30)",
                    "27kHz 스트레이트혼 (Ø30)",
                    "직접 입력",
                ],
                index=0,
            )
            if preset_choice.startswith("20kHz 스텝"):
                bm = BENCHMARKS["20kHz_step_horn"]
            elif preset_choice.startswith("20kHz 스트레이트"):
                bm = BENCHMARKS["20kHz_straight_horn"]
            elif preset_choice.startswith("27kHz 스텝"):
                bm = BENCHMARKS["27kHz_step_horn"]
            else:
                bm = BENCHMARKS["27kHz_straight_horn"]

        st.header("2. 재질 선택")
        if is_booster:
            booster_mat = st.selectbox(
                "부스터 재질",
                options=MATERIAL_OPTIONS,
                format_func=lambda k: MATERIALS[k]["display_name"],
                index=0,
            )
        else:
            horn_mat = st.selectbox(
                "혼(Horn) 재질",
                options=MATERIAL_OPTIONS,
                format_func=lambda k: MATERIALS[k]["display_name"],
                index=0,
            )
            tip_mat = st.selectbox(
                "팁 바디(Tip) 재질",
                options=MATERIAL_OPTIONS,
                format_func=lambda k: MATERIALS[k]["display_name"],
                index=0,
            )
            st.text_input("초경 툴팁(WC_Tool) 재질 (고정)", value=MATERIALS["WC"]["display_name"], disabled=True)
            wc_tip_radius = st.radio("초경 툴팁 끝단 반경 (Ø2.4)", options=[1.2, 2.0], format_func=lambda r: f"R{r:.1f}", horizontal=True)

        st.header("3. 형상 및 공정 파라미터")
        freq_mode = st.radio("목표 주파수", options=["20 kHz", "27 kHz", "직접 입력"], index=0 if bm["target_freq"] == 20000.0 else 1, horizontal=True)
        if freq_mode == "20 kHz":
            target_freq = 20000.0
        elif freq_mode == "27 kHz":
            target_freq = 27000.0
        else:
            target_freq = float(st.number_input("목표 주파수 (Hz)", min_value=10000.0, max_value=60000.0, value=float(bm["target_freq"]), step=100.0))

        if is_booster:
            d_in = float(st.number_input("입력단 직경 Ø_in (mm)", min_value=12.0, max_value=100.0, value=float(bm["d_in"]), step=0.2))
            d_out = float(st.number_input("출력단 직경 Ø_out (mm)", min_value=10.0, max_value=100.0, value=float(bm["d_out"]), step=0.2))
            thread_in = st.selectbox("입력단 체결 나사", options=THREAD_OPTIONS, index=THREAD_OPTIONS.index(bm.get("thread_in", "1/2-20 UNF")))
            thread_out = st.selectbox("출력단 체결 나사", options=THREAD_OPTIONS, index=THREAD_OPTIONS.index(bm.get("thread_out", "3/8-24 UNF")))
            spanner_side = st.selectbox("스패너 자리 위치", options=["out", "in", "both"], format_func=lambda s: {"out": "출력단", "in": "입력단", "both": "양단"}[s])
            spanner_offset = float(st.number_input("끝단~스패너 옵셋 (mm)", min_value=3.0, max_value=30.0, value=8.0, step=0.5))
        else:
            horn_type = st.radio(
                "혼 타입",
                options=["step", "straight"],
                format_func=lambda t: "스텝혼 (Step)" if t == "step" else "스트레이트혼 (Straight)",
                index=0 if bm.get("horn_type", "step") == "step" else 1,
                horizontal=True,
            )
            d_in = float(st.number_input("입력단 직경 Ø_in (mm)", min_value=12.0, max_value=80.0, value=float(bm["d_in"]), step=0.2))
            if horn_type == "step":
                d_out = float(st.number_input("출력단 직경 Ø_out (mm)", min_value=8.0, max_value=float(d_in) - 0.5, value=min(float(bm.get("d_out", 16.0)), float(d_in) - 1.0), step=0.2))
                fillet_r = float(st.number_input("스텝 필렛 반경 R (mm)", min_value=2.0, max_value=60.0, value=float(bm.get("fillet_r", 10.0)), step=1.0))
                step_ratio = float(st.slider("스텝 위치 비율 (입력부 길이 / 전장)", min_value=0.35, max_value=0.65, value=0.486 if abs(bm["target_freq"] - 20000.0) < 1 else 0.55, step=0.005))
            else:
                d_out = d_in
                fillet_r = 0.0
                step_ratio = 0.5
            thread_in = st.selectbox("입력단 체결 나사", options=THREAD_OPTIONS, index=THREAD_OPTIONS.index(bm.get("thread_in", "3/8-24 UNF")))
            thread_out = st.selectbox("팁 체결 나사 (출력단)", options=THREAD_OPTIONS, index=THREAD_OPTIONS.index("3/8-24 UNF"))
            spanner_offset = float(st.number_input("입력단~스패너 옵셋 (mm)", min_value=5.0, max_value=40.0, value=15.0 if abs(target_freq - 20000.0) < 1000 else 11.0, step=0.5))

        tuning_allowance = float(st.number_input("주파수 교정 여유분 (mm)", min_value=0.0, max_value=5.0, value=1.0, step=0.1))
        tol_hz = float(st.number_input("수렴 허용 오차 (±Hz)", min_value=10.0, max_value=200.0, value=50.0, step=5.0))

        st.header("4. 자동 규칙 연동 및 수동 Override")
        if is_booster:
            ref_dia = d_out if spanner_side == "out" else d_in
            ref_thread = thread_out if spanner_side == "out" else thread_in
        else:
            ref_dia = d_in
            ref_thread = thread_in

        th_ref = get_thread(ref_thread)
        try:
            auto_sp = calc_spanner_flat(ref_dia, th_ref["major_dia"])
            sp_err = None
        except ValueError as exc:
            auto_sp = {"width": max(10, int(ref_dia - 4)), "length": 15.0, "warning": True, "warning_msg": str(exc)}
            sp_err = str(exc)

        st.caption(f"스패너 자동 계산 (Ø{ref_dia:.1f}, 나사 {ref_thread}): 폭 **{auto_sp['width']} mm** × 길이 **{auto_sp['length']:.0f} mm**")
        override_sp = st.checkbox("스패너 규격 수동 수정", value=False)
        if override_sp:
            sp_w = float(st.number_input("스패너 폭 (mm)", min_value=6.0, max_value=float(ref_dia) - 1.0, value=float(auto_sp["width"]), step=1.0))
            sp_l = float(st.number_input("스패너 길이 (mm)", min_value=8.0, max_value=40.0, value=float(auto_sp["length"]), step=1.0))
            sp_warn = sp_w < (th_ref["major_dia"] + 8.0)
            spanner_override: dict[str, Any] | None = {
                "width": sp_w,
                "length": sp_l,
                "warning": sp_warn,
                "warning_msg": f"잔여 살두께 부족: 스패너 폭 {sp_w:.1f}mm < 나사 외경({th_ref['major_dia']}mm) + 8.0mm" if sp_warn else "",
            }
            if sp_warn:
                st.warning(spanner_override["warning_msg"])
        else:
            spanner_override = None
            if sp_err or auto_sp.get("warning"):
                st.warning(auto_sp.get("warning_msg", sp_err))

        flange_override: dict[str, float] | None = None
        flange_preset_od: float | None = None
        flange_thickness = 14.0
        if is_booster:
            if abs(target_freq - 20000.0) < 500.0 and abs(d_in - 52.0) < 1.0:
                default_preset = 76.2
            elif abs(target_freq - 27000.0) < 500.0 and abs(d_in - 40.0) < 1.0:
                default_preset = 64.9
            else:
                default_preset = None

            use_preset = st.checkbox("기존 홀더 플랜지 프리셋 사용 (76.2 / 64.9)", value=(default_preset is not None))
            flange_preset_od = default_preset if use_preset else None
            auto_fl = calc_booster_flange(d_in, d_out, flange_thickness, preset_od=flange_preset_od)
            st.caption(f"플랜지 자동 계산: 외경 **Ø{auto_fl['flange_od']:.1f}**, 넥 **Ø{auto_fl['neck_od']:.1f}**, 릴리프 홈 **{auto_fl['relief_width']:.1f} mm**")
            override_fl = st.checkbox("플랜지 치수 수동 수정", value=False)
            if override_fl:
                fl_od = float(st.number_input("플랜지 외경 (mm)", min_value=max(d_in, d_out) + 5.0, max_value=120.0, value=float(auto_fl["flange_od"]), step=0.5))
                flange_thickness = float(st.number_input("플랜지 두께 (mm)", min_value=6.0, max_value=30.0, value=14.0, step=0.5))
                fl_neck = float(st.number_input("넥 외경 (mm)", min_value=max(d_in, d_out) + 1.0, max_value=fl_od - 2.0, value=float(auto_fl["neck_od"]), step=0.5))
                flange_override = {"flange_od": fl_od, "neck_od": fl_neck, "flange_thickness": flange_thickness}

    # Main Workspace: 1D Analytical Preview + Run Button
    mat_1d = booster_mat if is_booster else horn_mat
    prof_1d = ("step" if abs(d_in - d_out) > 1e-6 else "straight") if is_booster else horn_type
    init_1d = calc_initial_design(
        target_freq=target_freq,
        material=mat_1d,
        d_in=d_in,
        d_out=d_out,
        profile=prof_1d,
        step_ratio=0.5 if is_booster else step_ratio,
    )

    col_info1, col_info2, col_info3, col_info4 = st.columns(4)
    col_info1.metric("1D 초기 반파장 (λ/2)", f"{init_1d['half_wavelength_mm']:.2f} mm")
    col_info2.metric("1D 초기 설계 길이", f"{init_1d['initial_length_mm']:.2f} mm")
    col_info3.metric("1D 이론 증폭비", f"{init_1d['theoretical_gain']:.2f} x")
    col_info4.metric("1D 예상 마디 위치", f"{init_1d['node_z_mm']:.2f} mm")

    run_clicked = st.button("🚀 자동 설계 및 해석 실행", type="primary", use_container_width=True)

    if run_clicked:
        out_dir = _get_output_dir()
        with st.status("3D CAD 모델링 → Gmsh C3D10 메쉬 → CalculiX 공진주파수 최적화 실행 중...", expanded=True) as status:
            if is_booster:
                prefix = f"booster_{int(round(target_freq / 1000))}kHz"
                st.write(f"• 모드 A 부스터 최적화 시작 (목표: {target_freq:,.0f} Hz, 재질: {booster_mat})")
                opt_res = optimize_booster(
                    target_freq=target_freq,
                    material=booster_mat,
                    d_in=d_in,
                    d_out=d_out,
                    flange_thickness=flange_thickness,
                    flange_preset_od=flange_preset_od,
                    flange_override=flange_override,
                    thread_in=thread_in,
                    thread_out=thread_out,
                    spanner_side=spanner_side,
                    spanner_offset=spanner_offset,
                    spanner_override=spanner_override,
                    tol_hz=tol_hz,
                    tuning_allowance_mm=tuning_allowance,
                    output_dir=out_dir,
                    name_prefix=prefix,
                )
                design_params = {
                    "target_freq": target_freq,
                    "material": booster_mat,
                    "d_in": d_in,
                    "d_out": d_out,
                    "flange_thickness": flange_thickness,
                    "thread_in": thread_in,
                    "thread_out": thread_out,
                    "spanner_side": spanner_side,
                    "spanner_offset": spanner_offset,
                }
            else:
                prefix = f"horn_{horn_type}_{int(round(target_freq / 1000))}kHz"
                st.write(f"• 모드 B 혼+팁+초경 조립품 최적화 시작 (목표: {target_freq:,.0f} Hz, 혼: {horn_mat}, 팁: {tip_mat}, 초경: WC R{wc_tip_radius})")
                opt_res = optimize_horn_tip_assembly(
                    target_freq=target_freq,
                    horn_type=horn_type,
                    horn_material=horn_mat,
                    d_in=d_in,
                    d_out=d_out,
                    fillet_r=fillet_r,
                    step_ratio=step_ratio,
                    thread_in=thread_in,
                    thread_out=thread_out,
                    spanner_offset=spanner_offset,
                    spanner_override=spanner_override,
                    tip_material=tip_mat,
                    wc_tip_radius=wc_tip_radius,
                    tol_hz=tol_hz,
                    tuning_allowance_mm=tuning_allowance,
                    output_dir=out_dir,
                    name_prefix=prefix,
                )
                design_params = {
                    "target_freq": target_freq,
                    "horn_type": horn_type,
                    "horn_material": horn_mat,
                    "tip_material": tip_mat,
                    "d_in": d_in,
                    "d_out": d_out,
                    "fillet_r": fillet_r,
                    "thread_in": thread_in,
                    "thread_out": thread_out,
                    "spanner_offset": spanner_offset,
                }

            st.write("• 2D 제작 도면(.dxf), 도면 미리보기(.png), PDF 리포트 생성 중...")
            dwg_res = generate_drawings_and_report(
                opt_result=opt_res,
                design_params=design_params,
                output_dir=out_dir,
                name_prefix=prefix,
            )
            st.session_state["last_run"] = {
                "opt": opt_res,
                "dwg": dwg_res,
                "params": design_params,
                "is_booster": is_booster,
                "prefix": prefix,
            }
            status.update(label="자동 설계 · FEA 최적화 · 2D 도면/리포트 생성 완료!", state="complete", expanded=False)

    # Display persisted results
    if "last_run" in st.session_state:
        run_data = st.session_state["last_run"]
        opt = run_data["opt"]
        dwg = run_data["dwg"]

        st.divider()
        st.subheader("📊 해석 및 최적화 결과 요약")
        if opt["converged"]:
            st.success(f"목표 주파수 {opt['target_freq']:,.0f} Hz 대비 오차 {opt['freq_error_hz']:+.2f} Hz로 수렴 완료")
        else:
            st.warning(f"최대 반복 도달 (최종 주파수 {opt['final_freq_hz']:,.2f} Hz, 오차 {opt['freq_error_hz']:+.2f} Hz)")

        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("해석 공진주파수", f"{opt['final_freq_hz']:,.2f} Hz", f"{opt['freq_error_hz']:+.2f} Hz")
        k2.metric("증폭비 (Gain)", f"{opt['gain']:.3f} x")
        k3.metric("마디면 Z좌표", f"{opt['node_z_mm']:.2f} mm")
        k4.metric("이론 / 제작 전장", f"{opt['L_raw']:.2f} mm", f"이론 {opt['L_tuned']:.2f} mm (+{opt['tuning_allowance_mm']:.1f})")
        k5.metric("튜닝 민감도 (0.1mm 절삭)", f"+{opt['shift_per_0p1mm_cut_hz']:.2f} Hz", f"{opt['df_dL_hz_per_mm']:+.1f} Hz/mm")

        st.write(
            f"**최대 Von Mises 응력 위치:** `X={opt['max_vm_pos_mm'][0]:.2f}, Y={opt['max_vm_pos_mm'][1]:.2f}, Z={opt['max_vm_pos_mm'][2]:.2f} mm`"
        )

        # Charts & 2D Drawing Preview
        c_left, c_right = st.columns([1.0, 1.25])
        with c_left:
            st.markdown("#### 📈 Z축 방향 변위 분포")
            st.image(dwg["axial_disp_png"], use_container_width=True)
            st.markdown("#### 🔁 Secant 수렴 이력")
            st.dataframe(opt["history"], use_container_width=True, hide_index=True)

        with c_right:
            st.markdown("#### 📐 2D 제작 도면 미리보기 (A3)")
            st.image(dwg["drawing_preview_png"], use_container_width=True)

        # Downloads
        st.divider()
        st.subheader("📥 결과 파일 다운로드")
        if run_data["is_booster"]:
            file_items = [
                ("해석용 STEP (L_tuned)", opt["tuned_step_path"], "application/step"),
                ("제작용 STEP (L_raw)", opt["raw_step_path"], "application/step"),
                ("2D CAD 도면 (.dxf)", dwg["dxf_path"], "application/dxf"),
                ("도면 + 해석 리포트 (.pdf)", dwg["pdf_path"], "application/pdf"),
            ]
        else:
            file_items = [
                ("어셈블리 해석용 STEP", opt["assembly_tuned_step_path"], "application/step"),
                ("어셈블리 제작용 STEP", opt["assembly_raw_step_path"], "application/step"),
                ("혼 단품 해석용 STEP", opt["horn_tuned_step_path"], "application/step"),
                ("혼 단품 제작용 STEP", opt["horn_raw_step_path"], "application/step"),
                ("2D CAD 도면 (.dxf)", dwg["dxf_path"], "application/dxf"),
                ("도면 + 해석 리포트 (.pdf)", dwg["pdf_path"], "application/pdf"),
            ]

        cols = st.columns(len(file_items) + 1)
        all_paths: list[str] = []
        for idx, (label, path_str, mime) in enumerate(file_items):
            p = Path(path_str)
            all_paths.append(path_str)
            if p.exists():
                cols[idx].download_button(
                    label=label,
                    data=p.read_bytes(),
                    file_name=p.name,
                    mime=mime,
                    use_container_width=True,
                )

        zip_bytes = _build_zip_bytes(all_paths)
        cols[-1].download_button(
            label="📦 전체 일괄 다운로드 (.zip)",
            data=zip_bytes,
            file_name=f"{run_data['prefix']}_outputs.zip",
            mime="application/zip",
            type="primary",
            use_container_width=True,
        )


if __name__ == "__main__":
    main()

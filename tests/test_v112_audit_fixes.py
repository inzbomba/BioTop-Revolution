"""Fast, deterministic regression tests for v1.1.2 P2-P8 audit fixes."""

from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient
from PIL import Image
from skimage.measure import marching_cubes

import biotopo.web.app as app_mod
from biotopo.ai.auto_director import compute_spec_diff
from biotopo.ai.validator import validate_bionic_spec
from biotopo.engine.bionic_sdf import generate_bionic_mesh
from biotopo.engine.final_check import run_final_check
from biotopo.engine.formwork import _find_pour_and_vent_points
from biotopo.engine.topo_solver import (
    compute_tight_active_bounds,
    evaluate_strokes_sdf,
    get_grid_resolution,
    run_fem_analysis_and_optimization,
    solve_bionic_topology,
)
from biotopo.formwork_materials import (
    FILL_MATERIALS,
    compute_formwork_engineering_report,
    resolve_flow_safe_formwork_ports,
)
from biotopo.materials import MATERIALS
from biotopo.models import (
    PRESETS,
    BionicParameters,
    BionicSpec,
    FormworkSettings,
    FunctionalZone,
    LoadSettings,
    OptimizerSettings,
    OrganicStroke,
)
from biotopo.print3d.analyzer import analyze_3d_printability
from biotopo.print3d.splitter import split_mesh_for_bed


def test_formwork_concrete_column_final_check(tmp_path: Path) -> None:
    spec = PRESETS["formwork_concrete_column"].model_copy(deep=True)
    spec.bionic.mesh_quality = "draft"
    spec.bionic.hardware_profile = "local_fast"
    spec.bionic.simp_iterations = 8

    fem_res, dims = run_fem_analysis_and_optimization(spec)
    xphys_3d = fem_res.xphys.reshape(dims).astype(np.float32)
    bounds = compute_tight_active_bounds(spec, xphys_3d)
    (xmin, xmax), (ymin, ymax), (zmin, zmax) = bounds
    nx, ny, nz, voxel_mm = get_grid_resolution(spec, extents=(xmax - xmin, ymax - ymin, zmax - zmin))
    X, Y, Z = np.meshgrid(
        np.linspace(xmin, xmax, nx, dtype=np.float32),
        np.linspace(ymin, ymax, ny, dtype=np.float32),
        np.linspace(zmin, zmax, nz, dtype=np.float32),
        indexing="ij",
    )
    rho_fem, _env_sdf, _vm_hr, _fem_metrics = solve_bionic_topology(
        spec, X, Y, Z, voxel_mm, cached_fem=(fem_res, *dims), bounds=bounds
    )
    assert rho_fem.shape == (nx, ny, nz)

    mesh, meta = generate_bionic_mesh(spec, tmp_path / "fw_col", cached_fem=(fem_res, *dims))
    assert meta["formwork_report"]["mode"] == "removable_mold"

    fc = run_final_check(spec, mesh, max_elements=15000)
    assert fc.get("error") is None, fc
    assert fc.get("evaluated_target") == "cast_part"
    assert float(fc["sf_p98"]) >= 2.0
    assert int(fc["loose_parts"]) == 0


def test_bionic_chair_preset_identity_and_cleanliness() -> None:
    chair = PRESETS["bionic_chair"]
    assert chair.project_name == "Krzeslo_Bionik_Max"
    assert "Domino" not in json.dumps(chair.model_dump(), ensure_ascii=False)


def test_analyzer_orientation_and_conceptual_supports() -> None:
    outer = trimesh.creation.box(extents=(200.0, 133.0, 53.0))
    inner = trimesh.creation.box(extents=(194.0, 127.0, 50.0))
    inner.apply_translation((0.0, 0.0, -3.0))
    hall_mockup = trimesh.boolean.difference([outer, inner], engine="manifold")
    assert tuple(round(float(v), 1) for v in hall_mockup.extents) == (200.0, 133.0, 53.0)

    spec_3d = BionicSpec(
        project_name="HallMockup3D",
        bounding_box_mm=(200.0, 133.0, 53.0),
        bionic=BionicParameters(design_scope="print_3d"),
    )
    rep_3d = analyze_3d_printability(hall_mockup, spec_3d)
    assert rep_3d["best_orientation"] not in ("X (Na boku +X)", "X (Na boku -X)", "-X")

    spec_concept = spec_3d.model_copy(deep=True)
    spec_concept.bionic.design_scope = "conceptual"
    rep_concept = analyze_3d_printability(hall_mockup, spec_concept)
    assert rep_concept["supports_needed"] == "Tryb koncepcyjny — podpory nie są oceniane w trybie koncepcyjnym"


def test_splitter_custom_plane_with_dowels_and_auto_lay_flat(tmp_path: Path) -> None:
    base = trimesh.creation.box(extents=(80.0, 80.0, 44.0))
    cutter = trimesh.creation.box(extents=(160.0, 160.0, 80.0))
    cutter.apply_transform(trimesh.transformations.rotation_matrix(np.radians(18.0), [0, 1, 0]))
    cutter.apply_translation((0.0, 0.0, 48.0))
    sloped_roof_mesh = trimesh.boolean.difference([base, cutter], engine="manifold")
    sloped_roof_mesh.apply_translation(-sloped_roof_mesh.centroid)

    res = split_mesh_for_bed(
        sloped_roof_mesh,
        tmp_path,
        project_name="SlopedRoof",
        bed_mm=(220.0, 220.0, 250.0),
        custom_cut_axis="y",
        custom_cut_offset_mm=0.0,
        add_dowel_pins=True,
        auto_lay_flat=True,
    )
    assert res["parts_count"] == 2
    assert res["dowel_pins_added"] is True
    assert all(p["lay_flat_info"]["lay_flat_applied"] is True for p in res["parts"])


def test_flat_top_plate_with_underside_spine_has_zero_rib_bulge() -> None:
    plate = OrganicStroke(
        name="roof_plate",
        kind="plate",
        points=[(-30.0, 0.0, 10.0), (30.0, 0.0, 10.0)],
        radius_start=14.0,
        radius_end=14.0,
        flatten_y=1.0,
        flatten_z=0.25,
        flat_top=True,
    )
    rib = OrganicStroke(
        name="underside_rib",
        kind="spine",
        points=[(-24.0, 0.0, 6.0), (24.0, 0.0, 6.0)],
        radius_start=4.5,
        radius_end=4.5,
    )
    xs = np.linspace(-40.0, 40.0, 41, dtype=np.float32)
    ys = np.linspace(-25.0, 25.0, 26, dtype=np.float32)
    zs = np.linspace(-4.0, 18.0, 45, dtype=np.float32)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    spacing = (float(xs[1] - xs[0]), float(ys[1] - ys[0]), float(zs[1] - zs[0]))

    sdf_plate = evaluate_strokes_sdf(X, Y, Z, [plate], blend_k=4.0, voxel_mm=0.5, smoothing_iterations=2)
    sdf_combined = evaluate_strokes_sdf(X, Y, Z, [plate, rib], blend_k=4.0, voxel_mm=0.5, smoothing_iterations=2)

    verts_p, _, _, _ = marching_cubes(sdf_plate, level=0.0, spacing=spacing)
    verts_c, _, _, _ = marching_cubes(sdf_combined, level=0.0, spacing=spacing)
    zmax_plate = float(zs[0] + verts_p[:, 2].max())
    zmax_combined = float(zs[0] + verts_c[:, 2].max())
    assert abs(zmax_combined - zmax_plate) <= 0.05


def test_skeleton_json_and_preview_render_and_refine_and_tree_support(monkeypatch) -> None:
    monkeypatch.delenv("BIOTOPO_API_KEY", raising=False)
    with TestClient(app_mod.app) as client:
        # 1. Preset with strokes -> latest_skeleton.json & /api/download/skeleton_json
        stand_spec = PRESETS["bionic_headphone_stand"].model_copy(deep=True)
        stand_spec.bionic.mesh_quality = "draft"
        stand_spec.bionic.hardware_profile = "local_fast"
        stand_spec.bionic.simp_iterations = 6
        r_pre = client.post("/api/pipeline/run", json={"spec": stand_spec.model_dump(), "stop_at_stage": 3})
        assert r_pre.status_code == 200, r_pre.text

        latest_skel = app_mod.OUTPUT_DIR / "latest_skeleton.json"
        assert latest_skel.is_file()
        skel_disk = json.loads(latest_skel.read_text(encoding="utf-8"))
        assert skel_disk["schema"] == "biotopo.skeleton.v1"
        assert len(skel_disk["curves"]) >= 1

        r_skel = client.get("/api/download/skeleton_json")
        assert r_skel.status_code == 200
        skel_dl = r_skel.json()
        assert skel_dl["schema"] == "biotopo.skeleton.v1"
        assert skel_dl["project_name"] == skel_disk["project_name"]

        # 2. POST /api/preview_render with 1920x1080 RGBA transparent_bg + bogus_key warning
        r_prev = client.post(
            "/api/preview_render",
            json={
                "include_zones": False,
                "view": "iso",
                "width": 1920,
                "height": 1080,
                "transparent_bg": True,
                "show_axes": False,
                "show_stress": False,
                "bogus_key": 1,
            },
        )
        assert r_prev.status_code == 200, r_prev.text
        prev_data = r_prev.json()
        assert "warnings" in prev_data
        assert any("bogus_key" in str(w) for w in prev_data["warnings"])

        png_path = Path(prev_data["preview_path"])
        assert png_path.is_file()
        img = Image.open(png_path)
        assert img.size == (1920, 1080)
        assert img.mode == "RGBA"
        assert img.getpixel((0, 0))[3] == 0

        # 3. POST /api/ai/refine_model with nested manual_overrides & stop_at_stage=1
        r_ref = client.post(
            "/api/ai/refine_model",
            json={
                "refine_prompt": "zoptymalizuj stojak",
                "manual_overrides": {
                    "optimizer": {"penal": 4.0},
                    "bionic": {"volume_fraction": 0.14},
                },
                "stop_at_stage": 1,
            },
        )
        assert r_ref.status_code == 200, r_ref.text
        ref_data = r_ref.json()
        assert ref_data["spec"]["optimizer"]["penal"] == pytest.approx(4.0)
        assert ref_data["spec"]["bionic"]["volume_fraction"] == pytest.approx(0.14)
        assert ref_data["ignored_manual_overrides"] == []
        assert ref_data["spec"]["bionic"]["strategy_weights"] == {}

        # 4. POST /api/architectural/tree_support -> max_resultant_deviation_deg < 0.05 + loads spec
        r_tree = client.post(
            "/api/architectural/tree_support",
            json={
                "project_name": "TreeAuditTest",
                "apply_to_state": True,
                "stop_at_stage": 1,
            },
        )
        assert r_tree.status_code == 200, r_tree.text
        tree_data = r_tree.json()
        assert tree_data["audit"]["max_resultant_deviation_deg"] < 0.05
        assert tree_data["applied_to_state"] is True
        assert client.get("/api/spec").json()["project_name"] == "TreeAuditTest"


def test_compute_spec_diff_reports_stroke_and_zone_changes() -> None:
    old_spec = PRESETS["femur_cantilever"].model_copy(deep=True)
    new_spec = old_spec.model_copy(deep=True)
    new_spec.strokes.append(
        OrganicStroke(
            name="added_rib",
            kind="spine",
            points=[(-20.0, 0.0, 0.0), (20.0, 0.0, 0.0)],
            radius_start=3.0,
            radius_end=3.0,
        )
    )
    new_spec.zones[0].radius = old_spec.zones[0].radius + 2.0

    diff = compute_spec_diff(old_spec, new_spec)
    assert len(diff["stroke_changes"]) == 1
    assert diff["stroke_changes"][0]["name"] == "added_rib"
    assert diff["stroke_changes"][0]["change"] == "added"
    assert len(diff["zone_changes"]) == 1
    assert diff["zone_changes"][0]["name"] == old_spec.zones[0].name
    assert diff["zone_changes"][0]["change"] == "modified"


def test_tight_active_bounds_and_thin_stroke_voxel_warning() -> None:
    spec_flat = BionicSpec(
        project_name="WideFlatBounds",
        bounding_box_mm=(200.0, 120.0, 120.0),
        zones=[
            FunctionalZone(
                name="elongated_anchor",
                role="anchor",
                shape="box",
                center=(0.0, 0.0, 0.0),
                radius=70.0,
                hole_radius=12.0,
                height=6.0,
            ),
        ],
        strokes=[
            OrganicStroke(
                name="wide_plate",
                kind="plate",
                points=[(-80.0, 0.0, 0.0), (80.0, 0.0, 0.0)],
                radius_start=16.0,
                radius_end=16.0,
                flatten_y=1.0,
                flatten_z=0.15,
            ),
        ],
        bionic=BionicParameters(cortical_shell_mm=1.2, spatial_freedom=0.0),
    )
    (xmin, xmax), (_ymin, _ymax), (zmin, zmax) = compute_tight_active_bounds(spec_flat)
    assert (xmax - xmin) > 150.0
    assert (zmax - zmin) < 85.0

    # Stroke radius < 1.5 * voxel_mm triggers validation warning
    _, _, _, voxel_mm = get_grid_resolution(
        BionicSpec(project_name="VoxRef", bounding_box_mm=(160.0, 160.0, 160.0), bionic=BionicParameters(mesh_quality="draft"))
    )
    thin_spec = BionicSpec(
        project_name="ThinStrokeWarn",
        bounding_box_mm=(160.0, 160.0, 160.0),
        zones=[
            FunctionalZone(name="a", role="anchor", shape="cylinder", center=(-60.0, 0.0, 0.0), radius=8.0, hole_radius=2.0, height=10.0),
            FunctionalZone(name="l", role="load", shape="cylinder", center=(60.0, 0.0, 0.0), radius=8.0, hole_radius=2.0, height=10.0, force_vector=(0.0, 0.0, -50.0)),
        ],
        strokes=[
            OrganicStroke(
                name="hairline",
                kind="spine",
                points=[(-60.0, 0.0, 0.0), (60.0, 0.0, 0.0)],
                radius_start=min(0.8, voxel_mm * 0.5),
                radius_end=min(0.8, voxel_mm * 0.5),
            )
        ],
        bionic=BionicParameters(mesh_quality="draft"),
    )
    val = validate_bionic_spec(thin_spec)
    assert any("1.5 oczka siatki" in w for w in val["warnings"]), val["warnings"]


def test_smoothing_audit_flat_base_symmetry_and_self_weight_scaling(tmp_path: Path, monkeypatch) -> None:
    taubin_calls: list[int] = []
    orig_taubin = trimesh.smoothing.filter_taubin

    def spy_taubin(mesh_arg, lamb=0.5, nu=-0.52, iterations=10, **kwargs):
        taubin_calls.append(int(iterations))
        return orig_taubin(mesh_arg, lamb=lamb, nu=nu, iterations=iterations, **kwargs)

    monkeypatch.setattr(trimesh.smoothing, "filter_taubin", spy_taubin)

    spec = BionicSpec(
        project_name="AuditSolverMeta",
        bounding_box_mm=(80.0, 50.0, 44.0),
        material="concrete_3dp",
        zones=[
            FunctionalZone(name="fix", role="ground_contact", shape="cylinder", center=(-30.0, 0.0, -14.0), radius=8.0, hole_radius=0.0, height=10.0, axis="z"),
            FunctionalZone(name="tip", role="load", shape="cylinder", center=(30.0, 0.0, 12.0), radius=8.0, hole_radius=2.5, height=10.0, axis="z", force_vector=(0.0, 60.0, -120.0)),
        ],
        strokes=[
            OrganicStroke(name="arch_spine", kind="spine", points=[(-30.0, 0.0, -14.0), (0.0, 0.0, 6.0), (30.0, 0.0, 12.0)], radius_start=5.5, radius_end=5.0),
        ],
        bionic=BionicParameters(
            mesh_quality="draft",
            hardware_profile="local_fast",
            smoothing_iterations=2,
            flat_base_cut=True,
            simp_iterations=6,
        ),
        loads=LoadSettings(model_scale=50.0, include_self_weight=True),
        optimizer=OptimizerSettings(symmetry=["y"], simp_iterations=6),
    )

    fem_res, dims = run_fem_analysis_and_optimization(spec)
    xphys_3d = fem_res.xphys.reshape(dims)
    # Optimizer symmetry=["y"] mirrors active densities across axis 1 (Y)
    assert np.allclose(xphys_3d, np.flip(xphys_3d, axis=1), atol=1e-4)

    bounds = compute_tight_active_bounds(spec, xphys_3d.astype(np.float32))
    (xmin, xmax), (ymin, ymax), (zmin, zmax) = bounds
    nx, ny, nz, voxel_mm = get_grid_resolution(spec, extents=(xmax - xmin, ymax - ymin, zmax - zmin))
    X, Y, Z = np.meshgrid(
        np.linspace(xmin, xmax, nx, dtype=np.float32),
        np.linspace(ymin, ymax, ny, dtype=np.float32),
        np.linspace(zmin, zmax, nz, dtype=np.float32),
        indexing="ij",
    )
    _, _, _, fem_metrics = solve_bionic_topology(
        spec, X, Y, Z, voxel_mm, cached_fem=(fem_res, *dims), bounds=bounds
    )
    expected_sw_kg = fem_metrics["sdf_solid_volume_mm3"] * 1e-9 * (50.0 ** 3) * MATERIALS["concrete_3dp"].density_kg_m3
    assert fem_metrics["self_weight_mass_kg"] == pytest.approx(expected_sw_kg, rel=0.01)

    mesh, meta = generate_bionic_mesh(spec, tmp_path / "audit_meta", cached_fem=(fem_res, *dims))
    assert taubin_calls == [2], f"Expected smoothing_iterations=2, got {taubin_calls}"
    assert len(meta["stroke_radius_audit"]) == 1
    assert meta["stroke_radius_audit"][0]["name"] == "arch_spine"
    assert meta["flat_base_trimmed"] is True
    assert meta["flat_base_cut_offset_mm"] > 0.0
    assert float(mesh.bounds[0][2]) == pytest.approx(float(meta["flat_base_cut_z_mm"]), abs=0.02)


def test_formwork_multidome_vents_flowability_open_top_and_materials(tmp_path: Path) -> None:
    # 1. Multi-dome ceiling vents (>= 4)
    xs = np.linspace(-40.0, 40.0, 41, dtype=np.float64)
    ys = np.linspace(-40.0, 40.0, 41, dtype=np.float64)
    zs = np.linspace(-10.0, 20.0, 31, dtype=np.float64)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    cavity_sdf = np.full_like(X, 10.0)
    # Base slab + 5 distinct ceiling domes so pour port takes 1 peak and >= 4 ceiling pockets remain for vents
    slab = np.maximum(np.maximum(np.abs(X) - 36.0, np.abs(Y) - 36.0), np.maximum(-4.0 - Z, Z - 2.0))
    cavity_sdf = np.minimum(cavity_sdf, slab)
    for dx_c, dy_c, top_z in [(-24.0, -24.0, 15.0), (24.0, -24.0, 14.0), (-24.0, 24.0, 14.0), (24.0, 24.0, 14.0), (0.0, 0.0, 16.0)]:
        d_dome = np.sqrt((X - dx_c) ** 2 + (Y - dy_c) ** 2 + np.maximum(0.0, Z - 2.0) ** 2) - 8.0
        d_dome = np.maximum(d_dome, Z - top_z)
        cavity_sdf = np.minimum(cavity_sdf, d_dome)
    cav_mask = cavity_sdf < 0.0
    pour_pt, vent_pts = _find_pour_and_vent_points(cav_mask, np.maximum(0.0, -cavity_sdf), X, Y, Z, "+z", num_vents=2)
    assert pour_pt is not None
    assert len(vent_pts) >= 4

    # 2. flowability_ok auto-widening
    fw_narrow = FormworkSettings(
        enabled=True,
        mode="stay_in_place",
        fill_material="uhpc_concrete",
        reinforcement="basalt_fiber",
        reinforcement_pct=6.0,
        pour_port_mm=8.0,
        auto_adjust_ports_for_flow=True,
    )
    eff_pour, _eff_vent, flow_ok, note = resolve_flow_safe_formwork_ports(fw_narrow)
    assert flow_ok is True
    assert eff_pour >= FILL_MATERIALS["uhpc_concrete"].recommended_pour_mm
    assert note is not None

    sp_flow = PRESETS["formwork_cf_epoxy_beam"].model_copy(deep=True)
    sp_flow.bionic.formwork = fw_narrow
    rep_flow = compute_formwork_engineering_report(
        sp_flow,
        shell_volume_mm3=10_000.0,
        cavity_volume_mm3=35_000.0,
        part_height_mm=60.0,
        effective_wall_mm=2.4,
        pour_ports_count=1,
        vents_count=len(vent_pts),
        rebar_channels_count=0,
    )
    assert rep_flow["flowability_ok"] is True
    assert rep_flow["vents_count"] >= 4
    assert rep_flow["effective_pour_port_mm"] >= FILL_MATERIALS["uhpc_concrete"].recommended_pour_mm

    # 3. open_top mold + demolding_report (undercut_area_cm2)
    sp_open = BionicSpec(
        project_name="OpenTopMoldTest",
        bounding_box_mm=(70.0, 70.0, 50.0),
        material="petg",
        print_material="petg",
        zones=[
            FunctionalZone(name="base", role="ground_contact", shape="cylinder", center=(0.0, 0.0, -18.0), radius=18.0, hole_radius=0.0, height=10.0),
            FunctionalZone(name="top", role="load", shape="cylinder", center=(0.0, 0.0, 18.0), radius=14.0, hole_radius=0.0, height=10.0, force_vector=(0.0, 0.0, -250.0)),
        ],
        bionic=BionicParameters(
            design_scope="print_3d",
            print_structure_mode="formwork_fill",
            mesh_quality="draft",
            hardware_profile="local_fast",
            simp_iterations=6,
            formwork=FormworkSettings(
                enabled=True,
                mode="open_top",
                fill_material="gypsum_polymer",
                mold_wall_mm=6.0,
                pour_axis="+z",
            ),
        ),
    )
    _mold_mesh, mold_meta = generate_bionic_mesh(sp_open, tmp_path / "open_top")
    fwr_open = mold_meta["formwork_report"]
    assert fwr_open["mode"] == "open_top"
    assert "demolding_report" in fwr_open
    assert "undercut_area_cm2" in fwr_open["demolding_report"]

    # 4. gypsum material & concrete min_feature_mm == 15.0
    assert "gypsum" in MATERIALS
    assert MATERIALS["gypsum"].E_mpa == 8500
    assert MATERIALS["gypsum"].yield_mpa == 4.5
    assert MATERIALS["concrete"].min_feature_mm == 15.0

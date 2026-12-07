"""Tests for Conceptual vs 3D Print / Formwork manufacturing modes, printer profiles, and modular Studio UI."""

from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from biotopo.ai.validator import validate_bionic_spec
from biotopo.engine.bionic_sdf import generate_bionic_mesh
from biotopo.engine.topo_solver import run_fem_analysis_and_optimization
from biotopo.models import BionicParameters, BionicSpec, FunctionalZone, OptimizerSettings, PRESETS
from biotopo.print3d.analyzer import analyze_3d_printability
from biotopo.print3d.profiles import (
    PRINTER_PROFILES,
    compute_wall_from_perimeters,
    delete_custom_printer_profile,
    get_printer_profile,
    list_all_printer_profiles,
    save_custom_printer_profile,
)
from biotopo.web.app import app


def _make_bracket_spec(
    design_scope: str = "conceptual",
    print_structure_mode: str = "auto",
    **bionic_kwargs,
) -> BionicSpec:
    return BionicSpec(
        project_name="Test_Manufacturing_Bracket",
        bounding_box_mm=(64.0, 36.0, 36.0),
        material="petg",
        print_material="petg",
        zones=[
            FunctionalZone(
                name="fix_wall",
                role="anchor",
                shape="cylinder",
                center=(-24.0, 0.0, 0.0),
                radius=7.5,
                hole_radius=2.5,
                height=12.0,
                axis="x",
            ),
            FunctionalZone(
                name="tip_load",
                role="load",
                shape="cylinder",
                center=(24.0, 0.0, 0.0),
                radius=7.5,
                hole_radius=2.5,
                height=12.0,
                axis="y",
                force_vector=(0.0, 0.0, -180.0),
            ),
        ],
        bionic=BionicParameters(
            archetype="mechanical_bracket",
            design_scope=design_scope,
            print_structure_mode=print_structure_mode,
            volume_fraction=0.55,
            mesh_quality="draft",
            hardware_profile="local_fast",
            exact_cad_booleans=True,
            flat_base_cut=False,
            **bionic_kwargs,
        ),
        optimizer=OptimizerSettings(method="simp", max_iterations=10, target_safety_factor=1.5),
    )


def test_conceptual_mode_is_default_and_skips_printer_limits() -> None:
    spec = BionicSpec(
        project_name="Huge_Conceptual_Sculpt",
        bounding_box_mm=(950.0, 720.0, 610.0),
        zones=[
            FunctionalZone(name="a", role="anchor", shape="box", center=(-380.0, 0.0, 0.0), radius=45.0, hole_radius=80.0, height=120.0),
            FunctionalZone(name="l", role="load", shape="box", center=(380.0, 0.0, 0.0), radius=45.0, hole_radius=80.0, height=120.0, force_vector=(0.0, 0.0, -500.0)),
        ],
        bionic=BionicParameters(
            nozzle_mm=1.2,
            cortical_shell_mm=1.0,
            hollow_wall_mm=0.9,
        ),
    )
    assert spec.bionic.design_scope == "conceptual"
    val = validate_bionic_spec(spec)
    assert val["ok"] is True
    assert not any("exceeds printer bed" in w for w in val["warnings"])
    assert not any("DfAM nozzle check" in w for w in val["warnings"])
    assert not any("Hollow wall thickness" in w for w in val["warnings"])

    spec_print = spec.model_copy(deep=True)
    spec_print.bionic.design_scope = "print_3d"
    val_p = validate_bionic_spec(spec_print)
    assert any("exceeds printer bed" in w for w in val_p["warnings"])
    assert any("DfAM nozzle check" in w for w in val_p["warnings"])


def test_printer_profiles_universal_and_custom_crud(tmp_path: Path) -> None:
    for req_id in ("generic_fdm", "generic_fdm_large", "generic_msla_resin", "generic_sls_powder", "creality_k1"):
        assert req_id in PRINTER_PROFILES
        prof = get_printer_profile(req_id, workspace_dir=tmp_path)
        assert prof is not None
        assert len(prof["bed_mm"]) == 3

    assert compute_wall_from_perimeters(0.4, 2) == 0.83
    assert compute_wall_from_perimeters(0.4, 3) == 1.25
    assert compute_wall_from_perimeters(0.4, 4) == 1.66

    saved = save_custom_printer_profile(
        {"name": "Moja K1 Tuned", "bed_mm": [225.0, 225.0, 260.0], "default_nozzle_mm": 0.6},
        workspace_dir=tmp_path,
    )
    assert saved["id"].startswith("custom_")
    all_profs = list_all_printer_profiles(workspace_dir=tmp_path)
    assert saved["id"] in all_profs
    assert get_printer_profile(saved["id"], workspace_dir=tmp_path)["bed_mm"] == [225.0, 225.0, 260.0]

    assert delete_custom_printer_profile("creality_k1", workspace_dir=tmp_path) is False
    assert delete_custom_printer_profile(saved["id"], workspace_dir=tmp_path) is True
    assert get_printer_profile(saved["id"], workspace_dir=tmp_path) is None


def test_print_structure_modes_mesh_generation(tmp_path: Path) -> None:
    base = _make_bracket_spec(design_scope="print_3d", print_structure_mode="solid_slicer")
    fem_res, dims = run_fem_analysis_and_optimization(base)
    cached = (fem_res, *dims)

    # 1. Solid Slicer STL
    mesh_solid, meta_solid = generate_bionic_mesh(base, tmp_path / "solid", cached_fem=cached)
    assert mesh_solid.is_watertight
    assert meta_solid["design_scope"] == "print_3d"
    assert meta_solid["print_structure_mode"] == "solid_slicer"

    # 2. Hollow Shell on mechanical_bracket + drain holes
    sp_hollow = _make_bracket_spec(
        design_scope="print_3d",
        print_structure_mode="hollow_shell",
        hollow_wall_mm=2.4,
        drain_holes_enabled=True,
        drain_hole_diameter_mm=4.0,
        num_drain_holes=2,
    )
    mesh_hollow, meta_hollow = generate_bionic_mesh(sp_hollow, tmp_path / "hollow", cached_fem=cached)
    assert mesh_hollow.is_watertight
    assert abs(float(mesh_hollow.volume)) < abs(float(mesh_solid.volume)) * 0.92
    assert meta_hollow["drain_holes_cut"] >= 1

    # 3. Bionic Infill (enclosed skin + gyroid core)
    sp_infill = _make_bracket_spec(
        design_scope="print_3d",
        print_structure_mode="bionic_infill",
        bio_pattern="gyroid",
        trabecular_scale_mm=8.5,
        enclosed_infill_shell=True,
        wall_perimeters=3,
        nozzle_mm=0.4,
    )
    mesh_infill, _meta_infill = generate_bionic_mesh(sp_infill, tmp_path / "infill", cached_fem=cached)
    assert mesh_infill.is_watertight
    assert len(mesh_infill.faces) > 200

    # 3b. Bionic Infill (openwork)
    sp_open = _make_bracket_spec(
        design_scope="print_3d",
        print_structure_mode="bionic_infill",
        bio_pattern="voronoi_truss",
        trabecular_scale_mm=9.0,
        enclosed_infill_shell=False,
    )
    mesh_open, _meta_open = generate_bionic_mesh(sp_open, tmp_path / "open_infill", cached_fem=cached)
    assert mesh_open.is_watertight

    # 4. Formwork with PU mounting foam & gun applicator
    sp_fw = _make_bracket_spec(
        design_scope="print_3d",
        print_structure_mode="formwork_fill",
    )
    sp_fw.bionic.formwork.fill_material = "pu_foam_mounting_low_exp"
    sp_fw.bionic.formwork.applicator_preset = "pu_foam_gun"
    sp_fw.bionic.formwork.pour_port_mm = 9.0
    mesh_fw, meta_fw = generate_bionic_mesh(sp_fw, tmp_path / "formwork", cached_fem=cached)
    assert mesh_fw.is_watertight
    assert meta_fw["formwork_report"]["enabled"] is True
    assert meta_fw["formwork_report"]["fill_id"] == "pu_foam_mounting_low_exp"

    # Analyzer reflects conceptual vs print_3d
    rep_c = analyze_3d_printability(mesh_solid, _make_bracket_spec(design_scope="conceptual"), solver_meta=meta_solid)
    assert rep_c["dfam_enforced"] is False
    rep_p = analyze_3d_printability(mesh_solid, base, solver_meta=meta_solid)
    assert rep_p["dfam_enforced"] is True


def test_web_ui_modular_assets_catalog_and_projects_api() -> None:
    with TestClient(app) as client:
        for url in (
            "/",
            "/static/css/studio.css",
            "/static/js/studio_app.js",
            "/static/js/history.js",
            "/static/js/projects.js",
            "/static/js/manufacturing.js",
            "/static/vendor/three/three.module.js",
            "/static/vendor/three/examples/jsm/controls/OrbitControls.js",
        ):
            r = client.get(url)
            assert r.status_code == 200, f"GET {url} -> {r.status_code}"

        cat = client.get("/api/catalog")
        assert cat.status_code == 200
        cdata = cat.json()
        assert len(cdata["presets"]) == len(PRESETS)
        assert "generic_fdm" in cdata["printer_presets"]
        assert "creality_k1" in cdata["printer_presets"]
        assert "pu_foam_mounting_low_exp" in cdata["fill_materials"]
        assert "glue_epoxy_2k" in cdata["fill_materials"]

        # Save project with overwrite + thumbnail PNG
        png_1x1 = (
            "data:image/png;base64,"
            + base64.b64encode(
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
                b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc`\x00\x00\x00"
                b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
            ).decode("ascii")
        )
        r_save1 = client.post(
            "/api/projects/save",
            json={"name": "Test_AutoSave_Mode", "thumbnail_data_url": png_1x1},
        )
        assert r_save1.status_code == 200
        pid = r_save1.json()["saved"]

        # Overwrite same project_id
        r_save2 = client.post(
            "/api/projects/save",
            json={"name": "Test_AutoSave_Mode", "project_id": pid, "overwrite": True},
        )
        assert r_save2.status_code == 200
        assert r_save2.json()["saved"] == pid

        r_thumb = client.get(f"/api/projects/{pid}/thumbnail")
        assert r_thumb.status_code == 200
        assert r_thumb.headers["content-type"].startswith("image/png")

        r_zip = client.get("/api/project/export_bundle")
        assert r_zip.status_code == 200
        with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
            names = zf.namelist()
            assert any(n.endswith(".biotop.json") for n in names)
            assert "summary.json" in names

        # Cleanup created test project
        r_del = client.delete(f"/api/projects/{pid}")
        assert r_del.status_code == 200

import re
from pathlib import Path

import numpy as np

from biotopo.engine.bionic_sdf import generate_bionic_mesh
from biotopo.engine.final_check import run_final_check
from biotopo.engine.topo_solver import (
    compute_tight_active_bounds,
    get_grid_resolution,
    run_fem_analysis_and_optimization,
    solve_bionic_topology,
)
from biotopo.formwork_materials import (
    _compute_composite_skin_core_effective,
    _resolve_core_fill_material_props,
    describe_effective_fem_material,
    get_effective_structural_material,
)
from biotopo.models import PRESETS, BionicParameters, BionicSpec, FunctionalZone, OptimizerSettings
from biotopo.print3d.analyzer import analyze_3d_printability


REPO_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = REPO_ROOT / "biotopo" / "web" / "static"


def test_ui_cleanup_dom_and_js_invariants() -> None:
    index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    studio_js = (STATIC_DIR / "js" / "studio_app.js").read_text(encoding="utf-8")
    director_js = (STATIC_DIR / "js" / "prompt_director.js").read_text(encoding="utf-8")
    manufacturing_js = (STATIC_DIR / "js" / "manufacturing.js").read_text(encoding="utf-8")
    studio_css = (STATIC_DIR / "css" / "studio.css").read_text(encoding="utf-8")

    # Zero duplicate HTML IDs
    all_ids = re.findall(r'\sid="([^"]+)"', index_html)
    dupes = sorted({i for i in all_ids if all_ids.count(i) > 1})
    assert dupes == [], f"Duplicate DOM IDs found: {dupes}"

    # Required unified UI IDs + 1.1.0/1.1.1/1.1.2 controls/banners/downloads
    required_ids = [
        "btnCreateModeAuto",
        "btnCreateModeManual",
        "materialUnifiedCard",
        "activeFemMaterialBanner",
        "matStructureSwitcher",
        "coreFillMaterialSelect",
        "rightFemMaterialPill",
        "morfoPilotSpotlightCard",
        "copilotModelSelect",
        "btnFinalCheck",
        "chkFinalCheckAuto",
        "specValidationBanner",
        "safetyBadge",
        "aiWarningBanner",
    ]
    missing_ids = [i for i in required_ids if f'id="{i}"' not in index_html]
    assert missing_ids == [], f"Missing required DOM IDs: {missing_ids}"
    assert "/api/download/step_body" in index_html
    assert "/api/download/skeleton_json" in index_html
    assert "assistCard" not in index_html

    # Exactly 4 multi-select structure dropdown groups
    ms_groups = re.findall(r'data-ms-group="([^"]+)"', index_html)
    assert set(ms_groups) == {"opt", "mode", "bio", "core"}

    # Required JS wiring in studio_app.js, manufacturing.js, and prompt_director.js
    for symbol in (
        "window.setMaterialStructureMode",
        "window.toggleMultiSelectMenu",
        "window.runMorfoSpotlightCommand",
        "syncExternalCadToolsAvailability",
        "manufacturingCtrl",
        "forceComputeDespiteValidationErrors",
    ):
        assert symbol in studio_js, f"Missing {symbol} in studio_app.js"
    assert "getWallPerimeters" in studio_js
    assert "getWallPerimeters" in manufacturing_js
    assert "copyAntigravityTaskCommand" not in studio_js
    assert "rngWallPerimeters" not in studio_js
    assert "pinManualOverride" in director_js

    # CSS invariants
    assert "grid-template-rows: 54px auto auto minmax(0, 1fr);" in studio_css
    assert "var(--card)" not in studio_css


def test_composite_skin_core_fem_effective_material() -> None:
    mono_spec = BionicSpec(project_name="MonoTest", material="pla")
    mono_spec.bionic.core_fill_material = "same"
    mono_mat = get_effective_structural_material(mono_spec)
    mono_meta = describe_effective_fem_material(mono_spec)

    comp_spec = BionicSpec(project_name="CompTest", material="pla")
    comp_spec.bionic.core_fill_material = "pu_foam_structural"
    comp_mat = get_effective_structural_material(comp_spec)
    comp_meta = describe_effective_fem_material(comp_spec)

    assert mono_meta["mode"] == "mono"
    assert comp_meta["mode"] == "composite_skin_core"
    assert comp_mat.E_mpa != mono_mat.E_mpa
    assert comp_meta["E_mpa"] == comp_mat.E_mpa
    assert comp_meta["core_material_id"] == "pu_foam_structural"

    # Voigt upper bound check for both soft foam core and stiff metal core
    for core_id in ("pu_foam_structural", "ti64"):
        s = BionicSpec(project_name=f"Voigt_{core_id}", material="petg")
        s.bionic.core_fill_material = core_id
        base_m = get_effective_structural_material(BionicSpec(project_name="BasePetg", material="petg"))
        eff_m = _compute_composite_skin_core_effective(s, base_m)
        assert eff_m is not None
        core_props = _resolve_core_fill_material_props(core_id)
        assert core_props is not None
        w_skin = max(0.22, min(0.55, 0.32 + 0.02 * (s.bionic.cortical_shell_mm - 1.8) - 0.12 * s.bionic.internal_core_expansion))
        w_core = 1.0 - w_skin
        voigt_upper = w_skin * base_m.E_mpa + w_core * float(core_props["E_mpa"])
        assert eff_m.E_mpa <= voigt_upper + 1e-6
        assert get_effective_structural_material(s).E_mpa == eff_m.E_mpa

    # Same-material identity: core_fill_material == material -> exact E_mpa identity
    same_mat_spec = BionicSpec(project_name="SameMatId", material="pla")
    same_mat_spec.bionic.core_fill_material = "pla"
    same_comp = _compute_composite_skin_core_effective(same_mat_spec, mono_mat)
    assert same_comp is not None
    assert same_comp.E_mpa == mono_mat.E_mpa
    assert get_effective_structural_material(same_mat_spec).E_mpa == mono_mat.E_mpa

    # Monolithic solid disables composite core in FEM even when core_fill_material is set
    solid_spec = BionicSpec(project_name="MonolithOverride", material="pla")
    solid_spec.bionic.internal_core_mode = "monolithic_solid"
    solid_spec.bionic.core_fill_material = "pu_foam_structural"
    solid_meta = describe_effective_fem_material(solid_spec)
    assert solid_meta["mode"] == "mono"
    assert get_effective_structural_material(solid_spec).E_mpa == mono_mat.E_mpa
    assert solid_meta["E_mpa"] == mono_mat.E_mpa


def test_non_foam_core_fill_does_not_force_structural_foam_and_femur_composite(tmp_path: Path) -> None:
    # Non-foam core_fill_material ("ti64", "epoxy_resin") must NOT trigger structural_foam core mode
    base_bracket = BionicSpec(
        project_name="NonFoamCoreCheck",
        bounding_box_mm=(84.0, 42.0, 48.0),
        material="petg",
        print_material="petg",
        zones=[
            FunctionalZone(
                name="fix_wall", role="anchor", shape="cylinder",
                center=(-32.0, 0.0, 0.0), radius=9.5, hole_radius=3.0, height=14.0, axis="x",
            ),
            FunctionalZone(
                name="tip_load", role="load", shape="cylinder",
                center=(32.0, 0.0, 0.0), radius=9.5, hole_radius=3.0, height=14.0, axis="y",
                force_vector=(0.0, 0.0, -220.0),
            ),
        ],
        optimizer=OptimizerSettings(volume_fraction=0.52, simp_iterations=5),
        bionic=BionicParameters(
            archetype="mechanical_bracket",
            design_scope="print_3d",
            mesh_quality="draft",
            hardware_profile="local_fast",
        ),
    )
    fem_res, dims = run_fem_analysis_and_optimization(base_bracket)
    cached_bracket = (fem_res, *dims)
    for non_foam_id in ("ti64", "epoxy_resin"):
        sp = base_bracket.model_copy(deep=True)
        sp.bionic.core_fill_material = non_foam_id
        _mesh, meta = generate_bionic_mesh(sp, tmp_path / f"non_foam_{non_foam_id}", cached_fem=cached_bracket)
        assert meta["effective_core_mode"] != "structural_foam"
        assert meta["effective_core_mode"] != "fiber_reinforced_foam"

    # Numerical check on PRESETS["femur_cantilever"] with PETG skin + Ti64 core
    # Note: femur_cantilever preset defaults to conceptual/auto; switching to print_3d + auto
    # activates enclosed TPMS gyroid pockets inside the 1.6 mm cortical shell for Ti64 infill.
    femur = PRESETS["femur_cantilever"].model_copy(deep=True)
    assert femur.bionic.design_scope == "conceptual"
    assert femur.bionic.internal_core_mode == "auto"

    femur.material = "petg"
    femur.bionic.core_fill_material = "ti64"
    femur.bionic.design_scope = "print_3d"
    femur.bionic.mesh_quality = "draft"
    femur.bionic.hardware_profile = "local_fast"

    fem_res_f, dims_f = run_fem_analysis_and_optimization(femur)
    xphys_3d = fem_res_f.xphys.reshape(dims_f).astype(np.float32)
    bounds = compute_tight_active_bounds(femur, xphys_3d)
    (xmin, xmax), (ymin, ymax), (zmin, zmax) = bounds
    nx, ny, nz, voxel_mm = get_grid_resolution(femur, extents=(xmax - xmin, ymax - ymin, zmax - zmin))
    X, Y, Z = np.meshgrid(
        np.linspace(xmin, xmax, nx, dtype=np.float32),
        np.linspace(ymin, ymax, ny, dtype=np.float32),
        np.linspace(zmin, zmax, nz, dtype=np.float32),
        indexing="ij",
    )
    rho_fem, _env_sdf, _vm_hr, _fem_metrics = solve_bionic_topology(
        femur, X, Y, Z, voxel_mm, cached_fem=(fem_res_f, *dims_f), bounds=bounds
    )
    assert rho_fem.shape == (nx, ny, nz)

    mesh_f, meta_f = generate_bionic_mesh(femur, tmp_path / "femur_ti64", cached_fem=(fem_res_f, *dims_f))
    print_report = analyze_3d_printability(mesh_f, femur, solver_meta=meta_f)
    final_check = run_final_check(femur, mesh_f, max_elements=15000)

    assert meta_f["effective_core_mode"] != "structural_foam"
    assert print_report["selected_mass_g"] > 95.0, f"Expected > 95.0 g with Ti64 core, got {print_report['selected_mass_g']}"
    assert final_check.get("composite_fem_mode") == "two_material_skin_core"
    assert 8.0 <= float(final_check["sf_p98"]) <= 22.0, f"Unexpected sf_p98: {final_check.get('sf_p98')}"

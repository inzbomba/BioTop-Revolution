#!/usr/bin/env python3
"""Przykład: zbudowanie własnej geometrii BionicSpec od zera i jednoetapowe wykonanie potoku."""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from biotopo.client import BiotopoClient


def build_custom_bracket_spec() -> dict:
    # Środek układu (0, 0, 0) leży w centrum bounding_box_mm [150, 48, 84]
    return {
        "project_name": "API_Custom_Voronoi_Bracket",
        "description": "Wspornik PA12-CF wygenerowany z zewnętrznego skryptu Python przez REST API.",
        "bounding_box_mm": [150.0, 48.0, 84.0],
        "zones": [
            {
                "name": "kotwa_gorna_M6",
                "role": "anchor",
                "shape": "cylinder",
                "center": [-61.0, 0.0, 24.0],
                "radius": 10.0,
                "hole_radius": 3.2,
                "height": 48.0,
                "axis": "y",
            },
            {
                "name": "kotwa_dolna_M6",
                "role": "anchor",
                "shape": "cylinder",
                "center": [-61.0, 0.0, -24.0],
                "radius": 10.0,
                "hole_radius": 3.2,
                "height": 48.0,
                "axis": "y",
            },
            {
                "name": "otwor_odciazajacy",
                "role": "keep_out",
                "shape": "cylinder",
                "center": [-5.0, 0.0, -4.0],
                "radius": 14.0,
                "hole_radius": 0.0,
                "height": 54.0,
                "axis": "y",
            },
            {
                "name": "ucho_obciazenia",
                "role": "load",
                "shape": "cylinder",
                "center": [59.0, 0.0, -10.0],
                "radius": 11.0,
                "hole_radius": 4.2,
                "height": 48.0,
                "axis": "y",
                "force_vector": [0.0, 0.0, -420.0],
            },
        ],
        "strokes": [],
        "bionic": {
            "archetype": "mechanical_bracket",
            "construction_mode": "openwork_lattice",
            "bio_pattern": "voronoi_truss",
            "volume_fraction": 0.34,
            "cortical_shell_mm": 1.8,
            "trabecular_scale_mm": 11.0,
            "trabecular_porosity": 0.48,
            "organic_blend_radius": 5.5,
            "mesh_quality": "standard",
            "exact_cad_booleans": True,
        },
        "material": "pa_cf",
        "print_material": "pa_cf",
        "loads": {
            "gravity_g": 1.0,
            "dynamic_factor": 1.3,
            "load_combination": "simultaneous",
        },
        "optimizer": {
            "method": "stress_constrained",
            "target_safety_factor": 2.0,
            "max_iterations": 40,
        },
    }


def main() -> None:
    out_dir = REPO_ROOT / "workspace" / "outputs" / "api_demo"
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = build_custom_bracket_spec()

    with BiotopoClient(os.getenv("BIOTOPO_STUDIO_URL", "http://127.0.0.1:8080")) as client:
        # 1. Walidacja przed uruchomieniem solvera MES
        val = client.validate_spec(spec)
        print("Walidacja pre-flight:", val.get("formatted", f"is_valid={val.get('is_valid')}"))
        if not val.get("is_valid"):
            raise SystemExit("Specyfikacja nie przeszła walidacji!")

        # 2. Jedno wywołanie uruchamia Layout -> MES -> Siatkę HD -> DfAM + Render 4-rzutowy
        res = client.run_pipeline(
            spec=spec,
            stop_at_stage=4,
            render_preview=True,
            printer_profile="creality_k1",
        )
        sm = res["solver_meta"]
        pr = res["print_report"]
        print(
            f"Gotowe! Projekt={res['project_name']} | SF={sm.get('safety_factor')} | "
            f"Max VM={sm.get('max_von_mises_mpa')} MPa | Watertight={pr.get('is_watertight')} | "
            f"Masa={pr.get('selected_mass_g')} g"
        )

        stl_path = client.download_file("stl", out_dir / "custom_voronoi_bracket.stl")
        ply_path = client.download_file("ply", out_dir / "custom_voronoi_stress.ply")
        print(f"Zapisano pliki: {stl_path} oraz {ply_path}")


if __name__ == "__main__":
    main()

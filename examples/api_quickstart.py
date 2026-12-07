#!/usr/bin/env python3
"""Szybki start klienta Python API (BiotopoClient) — sterowanie BIOTOP z zewnętrznego programu."""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from biotopo.client import BiotopoClient


def main() -> None:
    out_dir = REPO_ROOT / "workspace" / "outputs" / "api_demo"
    out_dir.mkdir(parents=True, exist_ok=True)

    url = os.getenv("BIOTOPO_STUDIO_URL", "http://127.0.0.1:8080")
    with BiotopoClient(url) as client:
        health = client.health()
        print(f"[1/6] Połączono z BIOTOP {health['version']} (aktywny projekt: {health['project_name']})")

        # Etap 1: Załaduj preset i przeskaluj bez zmiany otworów pod śruby
        client.load_preset("femur_cantilever", stop_at_stage=1)
        st1 = client.run_layout(target_size_mm=(160.0, 50.0, 80.0), preserve_bolt_holes=True)
        print(f"[2/6] Etap 1 Layout: gabaryt={st1['spec']['bounding_box_mm']} mm")

        # Etap 2 -> 3 -> 4
        st2 = client.run_fem()
        sm2 = st2["solver_meta"]
        print(f"[3/6] Etap 2 MES 3D: SF={sm2.get('safety_factor')} | Max VM={sm2.get('max_von_mises_mpa')} MPa")

        st3 = client.run_mesh()
        print(f"[4/6] Etap 3 Siatka HD: trójkąty={st3['solver_meta'].get('faces')} | czas={st3['stage_timings'].get('mesh')}s")

        st4 = client.run_print_prep(split_for_bed=False)
        pr = st4["print_report"]
        print(
            f"[5/6] Etap 4 Druk 3D (DfAM): watertight={pr.get('is_watertight')} | "
            f"masa={pr.get('selected_mass_g')} g | koszt={pr.get('selected_cost_pln')} PLN"
        )

        # Podgląd 4-rzutowy PNG + pobranie STL
        preview_path = out_dir / "quickstart_preview.png"
        stl_path = out_dir / "quickstart_bracket.stl"
        client.render_preview(include_zones=True, save_to=preview_path)
        client.download_file("stl", stl_path)
        print(f"[6/6] Zapisano podgląd PNG ({preview_path}) oraz STL ({stl_path})")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Entrypoint for BioTopo Studio (Web UI & CLI)."""

from __future__ import annotations
import argparse
import os
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("BIOTOP_GA_WORKERS", "4")

import uvicorn

from biotopo.ai.router import AIRouter, NotWithoutAI
from biotopo.bridges.blender_bridge import BlenderBridge
from biotopo.bridges.freecad_bridge import FreeCADBridge
from biotopo.engine.bionic_sdf import generate_bionic_mesh
from biotopo.models import PRESETS
from biotopo.print3d.analyzer import analyze_3d_printability
from biotopo.release_info import bootstrap_runtime_env


def main() -> None:
    repo_dir = Path(__file__).resolve().parent
    bootstrap_runtime_env(repo_dir)
    parser = argparse.ArgumentParser(description="BioTopo Studio - AI & Biomimetic Topology Optimization")
    parser.add_argument("--host", default="127.0.0.1", help="Web UI host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Web UI port (default: 8080)")
    parser.add_argument("--prompt", type=str, default=None, help="Run headless AI generation from prompt and exit")
    parser.add_argument("--provider", type=str, default="heuristic_bionic", help="AI provider id (default: heuristic_bionic)")
    parser.add_argument("--preset", type=str, default=None, help="Generate a specific preset and exit")
    parser.add_argument("--export-cad", action="store_true", help="Also build FreeCAD .FCStd/.step and Blender .blend")
    args = parser.parse_args()

    env_ws = os.getenv("BIOTOPO_WORKSPACE_DIR", "").strip()
    workspace_dir = Path(env_ws).resolve() if env_ws else repo_dir
    out_dir = workspace_dir / "workspace" / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.prompt or args.preset:
        router = AIRouter(workspace_dir)
        if args.preset:
            if args.preset not in PRESETS:
                avail = ", ".join(sorted(PRESETS.keys()))
                parser.error(f"Nieznany preset '{args.preset}'. Dostępne presety: {avail}")
            spec = PRESETS[args.preset]
            used = f"preset:{args.preset}"
        else:
            try:
                spec, used, warn = router.generate_spec(args.prompt, provider=args.provider)
            except NotWithoutAI as exc:
                raise SystemExit(f"[BioTopo] {exc.pl}\n{exc.en}") from None
            if warn:
                print(f"[BioTopo UWAGA] {warn}")

        print(f"[BioTopo] Generowanie modelu '{spec.project_name}' (źródło: {used})...")
        mesh, meta = generate_bionic_mesh(spec, out_dir)
        report = analyze_3d_printability(mesh, spec)
        print(f"[BioTopo] Gotowe w {meta['compute_time_sec']} s -> {meta['stl_path']}")
        print(f"[BioTopo] Redukcja masy vs kostka: -{report['mass_reduction_vs_envelope_pct']}%, Masa PLA: {report['mass_estimates_g']['PLA (1.24 g/cm³)']} g")

        if args.export_cad:
            stl_raw = meta.get("stl_path")
            if not stl_raw or not Path(stl_raw).is_file():
                raise SystemExit("[BioTopo BŁĄD] Brak wygenerowanego pliku STL do eksportu CAD.")
            fc = FreeCADBridge(workspace_dir).build_cad_project(spec, Path(stl_raw), out_dir)
            bl = BlenderBridge(workspace_dir).build_blender_scene(spec, Path(stl_raw), out_dir)
            print(f"[BioTopo] FreeCAD: {fc.get('fcstd_path')} | STEP: {fc.get('step_path')}")
            print(f"[BioTopo] Blender: {bl.get('blend_path')}")
        return

    print(f"🚀 Uruchamianie BioTopo Studio Web UI na http://{args.host}:{args.port}")
    print(f"🤖 Instrukcja AI Agenta / AI Agent Guide: http://{args.host}:{args.port}/help?doc=ai | http://{args.host}:{args.port}/llms.txt")
    print(f"📄 Plik instrukcji / Guide file: {repo_dir / 'docs' / 'INSTRUKCJA_ASYSTENTOW_AI.md'} ({repo_dir / 'docs' / 'AI_ASSISTANTS_GUIDE_EN.md'})")
    uvicorn.run("biotopo.web.app:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Cross-platform launcher, setup helper, updater, and diagnostics for BioTopo Studio (Linux / macOS / Windows)."""

from __future__ import annotations

import argparse
import importlib.util
import locale
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent

MESSAGES: Dict[str, Dict[str, str]] = {
    "pl": {
        "py_too_old": "[BioTopo BŁĄD] Wymagany jest Python 3.10+, wykryto {ver}. Zalecany: Python 3.11 lub 3.12.",
        "py_314_note": "[BioTopo INFO] Wykryto Python {ver}. Jeśli na Windows/macOS któryś pakiet naukowy sprawi problem, zalecany jest Python 3.11 lub 3.12.",
        "rebuilding_venv": "[BioTopo] Odtwarzanie środowiska wirtualnego w {venv} ...",
        "creating_venv": "[BioTopo] Tworzenie środowiska wirtualnego w {venv} ...",
        "installing_deps": "[BioTopo] Instalacja zależności BioTopo Studio (pierwsze uruchomienie może potrwać minutę)...",
        "git_pulling": "[BioTopo] Aktualizacja repozytorium przez `git pull --ff-only` (workspace/ i .env pozostają nienaruszone)...",
        "git_pull_warn": "[BioTopo UWAGA] `git pull --ff-only` nie zakończył się czysto. Rozwiąż lokalne zmiany Git lub wykonaj kopię przed aktualizacją.",
        "no_git_dir": "[BioTopo INFO] Brak katalogu .git — pomijam git pull i aktualizuję wyłącznie zależności Pythona.",
        "refreshing_deps": "[BioTopo] Odświeżanie zależności Pythona...",
        "update_done": "[BioTopo] Aktualizacja zakończona.",
        "doc_title": "=== BioTopo Studio — Diagnostyka Środowiska ===",
        "doc_os": "System / Arch    ",
        "doc_py": "Python           ",
        "doc_cpu": "Wątki CPU        ",
        "doc_ram": "Pamięć RAM       ",
        "doc_ram_unknown": "nieznana",
        "doc_auto": "Profil Auto      ",
        "doc_venv": "Środowisko .venv ",
        "doc_venv_yes": "gotowe",
        "doc_venv_no": "brak (uruchom python start.py, aby zainstalować automatycznie)",
        "doc_ffmpeg": "Opcjonalny ffmpeg",
        "doc_freecad": "Opcjonalny FreeCAD",
        "doc_blender": "Opcjonalny Blender",
        "opt_missing_ffmpeg": "nie znaleziono (opcjonalny, do referencji wideo)",
        "opt_missing_freecad": "nie znaleziono (opcjonalny most CAD)",
        "opt_missing_blender": "nie znaleziono (opcjonalny most PBR)",
        "host_banner": "[BioTopo] Host: {os} {arch} | {cpu} CPU | {ram} -> profil auto: {prof} ({tier})",
        "ram_unknown": "RAM nieznany",
        "ai_hint_title": "[BioTopo] Integracja z własnym Agentem AI (Claude / Cursor / Antigravity / OpenClaw):",
        "ai_hint_urls": "  • Web UI & Pomoc : {url}/  |  {url}/help?doc=ai  |  {url}/llms.txt",
        "ai_hint_file": "  • Plik instrukcji: {path}",
        "ai_hint_mcp": "  • Serwer MCP     : {py} -m biotopo.mcp_server",
    },
    "en": {
        "py_too_old": "[BioTopo ERROR] Python 3.10+ is required, found {ver}. Recommended: Python 3.11 or 3.12.",
        "py_314_note": "[BioTopo NOTE] Detected Python {ver}. If any scientific wheel fails to build on Windows/macOS, Python 3.11 or 3.12 is recommended.",
        "rebuilding_venv": "[BioTopo] Rebuilding virtual environment in {venv} ...",
        "creating_venv": "[BioTopo] Creating virtual environment in {venv} ...",
        "installing_deps": "[BioTopo] Installing BioTopo Studio dependencies (first-time setup may take a minute)...",
        "git_pulling": "[BioTopo] Updating repository via `git pull --ff-only` (workspace/ and .env are preserved)...",
        "git_pull_warn": "[BioTopo WARN] `git pull --ff-only` did not complete cleanly. Resolve local git changes manually or back up before pulling.",
        "no_git_dir": "[BioTopo NOTE] No .git directory found — skipping git pull and upgrading dependencies only.",
        "refreshing_deps": "[BioTopo] Refreshing Python dependencies...",
        "update_done": "[BioTopo] Update complete.",
        "doc_title": "=== BioTopo Studio Environment Doctor ===",
        "doc_os": "OS / Arch        ",
        "doc_py": "Python           ",
        "doc_cpu": "CPU Threads      ",
        "doc_ram": "Total RAM        ",
        "doc_ram_unknown": "unknown",
        "doc_auto": "Auto Hardware    ",
        "doc_venv": ".venv Ready      ",
        "doc_venv_yes": "yes",
        "doc_venv_no": "no (run python start.py to auto-install)",
        "doc_ffmpeg": "Optional ffmpeg  ",
        "doc_freecad": "Optional FreeCAD ",
        "doc_blender": "Optional Blender ",
        "opt_missing_ffmpeg": "not found (optional, used for video refs)",
        "opt_missing_freecad": "not found (optional CAD bridge)",
        "opt_missing_blender": "not found (optional PBR bridge)",
        "host_banner": "[BioTopo] Host: {os} {arch} | {cpu} CPU | {ram} -> auto profile: {prof} ({tier})",
        "ram_unknown": "RAM unknown",
        "ai_hint_title": "[BioTopo] Connect Your AI Agent (Claude / Cursor / Antigravity / OpenClaw):",
        "ai_hint_urls": "  • Web UI & Docs  : {url}/  |  {url}/help?doc=ai  |  {url}/llms.txt",
        "ai_hint_file": "  • Guide file     : {path}",
        "ai_hint_mcp": "  • MCP Server     : {py} -m biotopo.mcp_server",
    },
}


def _detect_lang(requested: str = "auto") -> str:
    req = (requested or "auto").strip().lower()
    if req in ("pl", "en"):
        return req
    env_lang = os.getenv("BIOTOPO_LANG", "").strip().lower()
    if env_lang.startswith("pl"):
        return "pl"
    if env_lang.startswith("en"):
        return "en"
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.getenv(var, "").strip().lower()
        if val:
            return "pl" if val.startswith("pl") else "en"
    try:
        loc = (locale.getlocale()[0] or "").lower()
        if loc.startswith("pl"):
            return "pl"
    except Exception:
        pass
    return "en"


def _msg(lang: str, key: str, **kwargs: object) -> str:
    template = MESSAGES.get(lang, MESSAGES["en"]).get(key, MESSAGES["en"][key])
    return template.format(**kwargs) if kwargs else template


def _venv_python(venv_dir: Path) -> Path:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _check_python_version(lang: str) -> None:
    if sys.version_info < (3, 10):
        raise SystemExit(_msg(lang, "py_too_old", ver=platform.python_version()))
    if sys.version_info >= (3, 14):
        print(_msg(lang, "py_314_note", ver=platform.python_version()))


def _has_core_deps(py_bin: Path) -> bool:
    try:
        proc = subprocess.run(
            [
                str(py_bin),
                "-c",
                "import fastapi, uvicorn, numpy, scipy, trimesh, manifold3d, skimage, pydantic",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _ensure_venv(lang: str, reinstall: bool = False) -> Path:
    venv_dir = ROOT_DIR / ".venv"
    py_bin = _venv_python(venv_dir)

    if reinstall and venv_dir.exists():
        print(_msg(lang, "rebuilding_venv", venv=venv_dir))
        shutil.rmtree(venv_dir)

    if not py_bin.is_file():
        print(_msg(lang, "creating_venv", venv=venv_dir))
        subprocess.check_call([sys.executable, "-m", "venv", str(venv_dir)])

    if reinstall or not _has_core_deps(py_bin):
        req_file = ROOT_DIR / "requirements.txt"
        print(_msg(lang, "installing_deps"))
        subprocess.check_call([str(py_bin), "-m", "pip", "install", "--upgrade", "pip"])
        subprocess.check_call([str(py_bin), "-m", "pip", "install", "-r", str(req_file)])

    return py_bin


def _run_update(lang: str, py_bin: Path) -> None:
    git_dir = ROOT_DIR / ".git"
    if git_dir.exists() and shutil.which("git"):
        print(_msg(lang, "git_pulling"))
        proc = subprocess.run(["git", "-C", str(ROOT_DIR), "pull", "--ff-only"], check=False)
        if proc.returncode != 0:
            print(_msg(lang, "git_pull_warn"))
    else:
        print(_msg(lang, "no_git_dir"))

    req_file = ROOT_DIR / "requirements.txt"
    if req_file.is_file():
        print(_msg(lang, "refreshing_deps"))
        subprocess.check_call([str(py_bin), "-m", "pip", "install", "--upgrade", "-r", str(req_file)])
    print(_msg(lang, "update_done"))


def _load_hardware_module():
    """Load pure-stdlib biotopo/hardware.py directly without importing biotopo/__init__.py."""
    hw_path = ROOT_DIR / "biotopo" / "hardware.py"
    spec = importlib.util.spec_from_file_location("biotopo_hardware", hw_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {hw_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_doctor(lang: str) -> int:
    hw_mod = _load_hardware_module()
    hw = hw_mod.detect_host_hardware()
    venv_py = _venv_python(ROOT_DIR / ".venv")
    venv_ready = venv_py.is_file() and _has_core_deps(venv_py)

    ffmpeg_bin = shutil.which("ffmpeg") or (
        "/opt/homebrew/bin/ffmpeg" if Path("/opt/homebrew/bin/ffmpeg").is_file() else None
    )
    freecad_bin = shutil.which("freecadcmd") or shutil.which("freecad")
    blender_bin = shutil.which("blender")

    ram_text = f"{hw['ram_gb']} GiB" if hw["ram_gb"] is not None else _msg(lang, "doc_ram_unknown")

    print(_msg(lang, "doc_title"))
    print(f"{_msg(lang, 'doc_os')}: {hw['os']} ({hw['arch']})")
    print(f"{_msg(lang, 'doc_py')}: {hw['python_version']} ({sys.executable})")
    print(f"{_msg(lang, 'doc_cpu')}: {hw['cpu_count']}")
    print(f"{_msg(lang, 'doc_ram')}: {ram_text}")
    print(
        f"{_msg(lang, 'doc_auto')}: {hw['tier_label']} -> profile={hw['recommended_hardware_profile']}, "
        f"mesh_quality={hw['recommended_mesh_quality']}"
    )
    print(f"{_msg(lang, 'doc_venv')}: {_msg(lang, 'doc_venv_yes') if venv_ready else _msg(lang, 'doc_venv_no')}")
    print(f"{_msg(lang, 'doc_ffmpeg')}: {ffmpeg_bin or _msg(lang, 'opt_missing_ffmpeg')}")
    print(f"{_msg(lang, 'doc_freecad')}: {freecad_bin or _msg(lang, 'opt_missing_freecad')}")
    print(f"{_msg(lang, 'doc_blender')}: {blender_bin or _msg(lang, 'opt_missing_blender')}")
    return 0


def _open_browser_when_ready(host: str, port: int) -> None:
    browse_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    url = f"http://{browse_host}:{port}/"
    health_url = f"http://{browse_host}:{port}/api/health"
    deadline = time.monotonic() + 60.0
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.5) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.5)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="BioTopo Studio Cross-Platform Launcher (PL / EN)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Port (default: 8080)")
    parser.add_argument("--lang", choices=["auto", "pl", "en"], default="auto", help="CLI language (auto|pl|en)")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open browser")
    parser.add_argument("--reinstall", action="store_true", help="Recreate .venv and reinstall dependencies")
    parser.add_argument("--update", action="store_true", help="Pull latest release (git pull --ff-only) & update deps")
    parser.add_argument("--doctor", action="store_true", help="Print hardware & environment diagnostics and exit")
    args = parser.parse_args(argv)

    lang = _detect_lang(args.lang)
    _check_python_version(lang)

    if args.doctor:
        return _run_doctor(lang)

    py_bin = _ensure_venv(lang, reinstall=args.reinstall)

    if args.update:
        _run_update(lang, py_bin)
        return 0

    hw_mod = _load_hardware_module()
    hw = hw_mod.detect_host_hardware()
    ram_str = f"{hw['ram_gb']} GiB RAM" if hw["ram_gb"] is not None else _msg(lang, "ram_unknown")
    print(
        _msg(
            lang,
            "host_banner",
            os=hw["os"],
            arch=hw["arch"],
            cpu=hw["cpu_count"],
            ram=ram_str,
            prof=hw["recommended_hardware_profile"],
            tier=hw["tier_label"],
        )
    )

    env = os.environ.copy()
    env.setdefault("OPENBLAS_NUM_THREADS", "1")
    env.setdefault("OMP_NUM_THREADS", "1")
    env.setdefault("MKL_NUM_THREADS", "1")
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{ROOT_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(ROOT_DIR)

    if not args.no_browser:
        threading.Thread(target=_open_browser_when_ready, args=(args.host, args.port), daemon=True).start()

    browse_host = "127.0.0.1" if args.host in ("0.0.0.0", "::", "") else args.host
    studio_url = f"http://{browse_host}:{args.port}"
    guide_file = ROOT_DIR / "docs" / ("INSTRUKCJA_ASYSTENTOW_AI.md" if lang == "pl" else "AI_ASSISTANTS_GUIDE_EN.md")
    print(_msg(lang, "ai_hint_title"))
    print(_msg(lang, "ai_hint_urls", url=studio_url))
    print(_msg(lang, "ai_hint_file", path=guide_file))
    print(_msg(lang, "ai_hint_mcp", py=py_bin))

    cmd = [str(py_bin), str(ROOT_DIR / "main.py"), "--host", args.host, "--port", str(args.port)]
    proc = subprocess.run(cmd, cwd=str(ROOT_DIR), env=env, check=False)
    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())

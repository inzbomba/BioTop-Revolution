#!/usr/bin/env python3
"""Cross-platform launcher, setup helper, updater, and diagnostics for BioTopo Studio (Linux / macOS / Windows)."""

from __future__ import annotations

import argparse
import importlib.util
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
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent


def _venv_python(venv_dir: Path) -> Path:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _check_python_version() -> None:
    if sys.version_info < (3, 10):
        raise SystemExit(
            f"[BioTopo ERROR] Python 3.10+ is required, found {platform.python_version()}. "
            "Recommended: Python 3.11 or 3.12."
        )
    if sys.version_info >= (3, 14):
        print(
            f"[BioTopo NOTE] Detected Python {platform.python_version()}. "
            "If any scientific wheel fails to build on Windows/macOS, Python 3.11 or 3.12 is recommended."
        )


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


def _ensure_venv(reinstall: bool = False) -> Path:
    venv_dir = ROOT_DIR / ".venv"
    py_bin = _venv_python(venv_dir)

    if reinstall and venv_dir.exists():
        print(f"[BioTopo] Rebuilding virtual environment in {venv_dir} ...")
        shutil.rmtree(venv_dir)

    if not py_bin.is_file():
        print(f"[BioTopo] Creating virtual environment in {venv_dir} ...")
        subprocess.check_call([sys.executable, "-m", "venv", str(venv_dir)])

    if reinstall or not _has_core_deps(py_bin):
        req_file = ROOT_DIR / "requirements.txt"
        print("[BioTopo] Installing BioTopo Studio dependencies (first-time setup may take a minute)...")
        subprocess.check_call([str(py_bin), "-m", "pip", "install", "--upgrade", "pip"])
        subprocess.check_call([str(py_bin), "-m", "pip", "install", "-r", str(req_file)])

    return py_bin


def _run_update(py_bin: Path) -> None:
    git_dir = ROOT_DIR / ".git"
    if git_dir.exists() and shutil.which("git"):
        print("[BioTopo] Updating repository via `git pull --ff-only` (workspace/ and .env are preserved)...")
        proc = subprocess.run(["git", "-C", str(ROOT_DIR), "pull", "--ff-only"], check=False)
        if proc.returncode != 0:
            print(
                "[BioTopo WARN] `git pull --ff-only` did not complete cleanly. "
                "Resolve local git changes manually or back up before pulling."
            )
    else:
        print("[BioTopo NOTE] No .git directory found — skipping git pull and upgrading dependencies only.")

    req_file = ROOT_DIR / "requirements.txt"
    if req_file.is_file():
        print("[BioTopo] Refreshing Python dependencies...")
        subprocess.check_call([str(py_bin), "-m", "pip", "install", "--upgrade", "-r", str(req_file)])
    print("[BioTopo] Update complete.")


def _load_hardware_module():
    """Load pure-stdlib biotopo/hardware.py directly without importing biotopo/__init__.py."""
    hw_path = ROOT_DIR / "biotopo" / "hardware.py"
    spec = importlib.util.spec_from_file_location("biotopo_hardware", hw_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {hw_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_doctor() -> int:
    hw_mod = _load_hardware_module()
    hw = hw_mod.detect_host_hardware()
    venv_py = _venv_python(ROOT_DIR / ".venv")
    venv_ready = venv_py.is_file() and _has_core_deps(venv_py)

    # Check optional external tools without running anything invasive
    ffmpeg_bin = shutil.which("ffmpeg") or (
        "/opt/homebrew/bin/ffmpeg" if Path("/opt/homebrew/bin/ffmpeg").is_file() else None
    )
    freecad_bin = shutil.which("freecadcmd") or shutil.which("freecad")
    blender_bin = shutil.which("blender")

    print("=== BioTopo Studio Environment Doctor ===")
    print(f"OS / Arch        : {hw['os']} ({hw['arch']})")
    print(f"Python           : {hw['python_version']} ({sys.executable})")
    print(f"CPU Threads      : {hw['cpu_count']}")
    print(f"Total RAM        : {hw['ram_gb']} GiB" if hw["ram_gb"] is not None else "Total RAM        : unknown")
    print(
        f"Auto Hardware    : {hw['tier_label']} -> profile={hw['recommended_hardware_profile']}, "
        f"mesh_quality={hw['recommended_mesh_quality']}"
    )
    print(f".venv Ready      : {'yes' if venv_ready else 'no (run python start.py to auto-install)'}")
    print(f"Optional ffmpeg  : {ffmpeg_bin or 'not found (optional, used for video refs)'}")
    print(f"Optional FreeCAD : {freecad_bin or 'not found (optional CAD bridge)'}")
    print(f"Optional Blender : {blender_bin or 'not found (optional PBR bridge)'}")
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
    parser = argparse.ArgumentParser(description="BioTopo Studio Cross-Platform Launcher")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Port (default: 8080)")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open browser")
    parser.add_argument("--reinstall", action="store_true", help="Recreate .venv and reinstall dependencies")
    parser.add_argument("--update", action="store_true", help="Pull latest release (git pull --ff-only) & update deps")
    parser.add_argument("--doctor", action="store_true", help="Print hardware & environment diagnostics and exit")
    args = parser.parse_args(argv)

    _check_python_version()

    if args.doctor:
        return _run_doctor()

    py_bin = _ensure_venv(reinstall=args.reinstall)

    if args.update:
        _run_update(py_bin)
        return 0

    hw_mod = _load_hardware_module()
    hw = hw_mod.detect_host_hardware()
    ram_str = f"{hw['ram_gb']} GiB RAM" if hw["ram_gb"] is not None else "RAM unknown"
    print(
        f"[BioTopo] Host: {hw['os']} {hw['arch']} | {hw['cpu_count']} CPU | {ram_str} "
        f"-> auto profile: {hw['recommended_hardware_profile']} ({hw['tier_label']})"
    )

    env = os.environ.copy()
    env.setdefault("OPENBLAS_NUM_THREADS", "1")
    env.setdefault("OMP_NUM_THREADS", "1")
    env.setdefault("MKL_NUM_THREADS", "1")
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{ROOT_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(ROOT_DIR)

    if not args.no_browser:
        threading.Thread(target=_open_browser_when_ready, args=(args.host, args.port), daemon=True).start()

    cmd = [str(py_bin), str(ROOT_DIR / "main.py"), "--host", args.host, "--port", str(args.port)]
    proc = subprocess.run(cmd, cwd=str(ROOT_DIR), env=env, check=False)
    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())

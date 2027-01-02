"""Unit and integration tests for cross-platform hardware detection, packaging, and API schema."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import biotopo
import biotopo.hardware as hw_mod
import biotopo.web.app as web_app
from biotopo.engine.preview_renderer import _load_font
from biotopo.engine.topo_solver import get_fem_resolution, get_grid_resolution
from biotopo.models import PRESETS
from biotopo.web.app import app


def test_hardware_detection_tiers_and_override(monkeypatch: pytest.MonkeyPatch) -> None:
    hw_mod.detect_host_hardware.cache_clear()
    monkeypatch.delenv("BIOTOPO_HARDWARE_PROFILE", raising=False)

    # Low RAM -> local_fast + draft
    monkeypatch.setattr(hw_mod, "detect_total_ram_gb", lambda: 4.0)
    monkeypatch.setattr(hw_mod, "detect_cpu_count", lambda: 8)
    hw_mod.detect_host_hardware.cache_clear()
    info_low = hw_mod.detect_host_hardware()
    assert info_low["recommended_hardware_profile"] == "local_fast"
    assert info_low["recommended_mesh_quality"] == "draft"
    assert hw_mod.resolve_hardware_profile("auto") == "local_fast"

    # High RAM & CPU -> high_end_workstation + high
    monkeypatch.setattr(hw_mod, "detect_total_ram_gb", lambda: 32.0)
    monkeypatch.setattr(hw_mod, "detect_cpu_count", lambda: 16)
    hw_mod.detect_host_hardware.cache_clear()
    info_high = hw_mod.detect_host_hardware()
    assert info_high["recommended_hardware_profile"] == "high_end_workstation"
    assert info_high["recommended_mesh_quality"] == "high"
    assert hw_mod.resolve_hardware_profile("auto") == "high_end_workstation"

    # Explicit profile wins over auto, env override wins for auto
    assert hw_mod.resolve_hardware_profile("local_rtx3060") == "local_rtx3060"
    monkeypatch.setenv("BIOTOPO_HARDWARE_PROFILE", "local_fast")
    hw_mod.detect_host_hardware.cache_clear()
    assert hw_mod.resolve_hardware_profile("auto") == "local_fast"
    hw_mod.detect_host_hardware.cache_clear()


def test_solver_resolution_accepts_auto_profile() -> None:
    spec = PRESETS["femur_cantilever"].model_copy(deep=True)
    spec.bionic.hardware_profile = "auto"
    spec.bionic.mesh_quality = "standard"

    nx, ny, nz, vox = get_grid_resolution(spec)
    assert nx >= 32 and ny >= 32 and nz >= 32 and vox > 0.0

    fx, fy, fz, fem_mm = get_fem_resolution(spec)
    assert fx >= 8 and fy >= 8 and fz >= 8 and fem_mm > 0.0


def test_packaging_metadata_and_preview_font() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == biotopo.__version__
    assert len(biotopo.__version__.split(".")) == 3

    pkg_data = pyproject["tool"]["setuptools"]["package-data"]
    assert "biotopo.web" in pkg_data
    assert any("static" in pat for pat in pkg_data["biotopo.web"])

    font = _load_font(13)
    assert font is not None


def test_api_health_and_schema_expose_hardware_and_auto() -> None:
    with TestClient(app) as client:
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        h = r_health.json()
        assert isinstance(h.get("hardware"), dict)
        assert "recommended_hardware_profile" in h["hardware"]
        assert "cpu_count" in h["hardware"]

        r_schema = client.get("/api/schema")
        assert r_schema.status_code == 200
        enums = r_schema.json()["enums"]
        assert "auto" in enums["hardware_profiles"]

        r_int = client.get("/api/ai/integration-info")
        assert r_int.status_code == 200
        info = r_int.json()
        assert info["llms_txt_url"].endswith("/llms.txt")
        assert "INSTRUKCJA_ASYSTENTOW_AI.md" in info["ai_guide_path_pl"]
        assert "AI_ASSISTANTS_GUIDE_EN.md" in info["ai_guide_path_en"]
        assert "biotopo-studio" in info["mcp_config"]["mcpServers"]
        assert info["agent_prompt_pl"] and info["agent_prompt_en"]
        mcp_json = json.dumps(info["mcp_config"], indent=2, ensure_ascii=False)
        assert mcp_json in info["agent_prompt_pl"]
        assert mcp_json in info["agent_prompt_en"]


def test_mcp_config_starts_server_from_foreign_directory(tmp_path) -> None:
    """The copied MCP config must work when the agent starts it outside the app directory."""
    with TestClient(web_app.app) as client:
        server = client.get("/api/ai/integration-info").json()["mcp_config"]["mcpServers"]["biotopo-studio"]
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(server["env"])
    probe = subprocess.run(
        [server["command"], *server["args"], "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert probe.returncode == 0, probe.stderr


def test_mcp_config_uses_console_python_on_windows(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(web_app.sys, "executable", str(tmp_path / "pythonw.exe"))
    with TestClient(web_app.app) as client:
        server = client.get("/api/ai/integration-info").json()["mcp_config"]["mcpServers"]["biotopo-studio"]
    assert server["command"] == str(tmp_path / "python.exe")


def test_bilingual_start_doctor_webui_and_readme_en() -> None:
    p_pl = subprocess.run(
        [sys.executable, str(REPO_ROOT / "start.py"), "--doctor", "--lang", "pl"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Diagnostyka Środowiska" in p_pl.stdout

    p_en = subprocess.run(
        [sys.executable, str(REPO_ROOT / "start.py"), "--doctor", "--lang", "en"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Environment Doctor" in p_en.stdout

    studio_js = (REPO_ROOT / "biotopo" / "web" / "static" / "js" / "studio_app.js").read_text(encoding="utf-8")
    assert "navigator.language" in studio_js and "biotop_lang" in studio_js

    help_html = (REPO_ROOT / "biotopo" / "web" / "static" / "help.html").read_text(encoding="utf-8")
    assert "navigator.language" in help_html and "biotop_lang" in help_html

    readme_en = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "(README_PL.md)" in readme_en and "(docs/USER_GUIDE_EN.md)" in readme_en

    readme_pl = (REPO_ROOT / "README_PL.md").read_text(encoding="utf-8")
    assert "(README.md)" in readme_pl and "(docs/INSTRUKCJA_UZYTKOWNIKA.md)" in readme_pl

    index_html = (REPO_ROOT / "biotopo" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="aiIntegrationModal"' in index_html
    assert "openAiIntegrationModal()" in index_html


def test_windows_installer_and_launcher_scripts() -> None:
    install_bat = (REPO_ROOT / "install_windows.bat").read_text(encoding="utf-8")
    assert "ExecutionPolicy Bypass" in install_bat
    assert 'install_windows.ps1" %*' in install_bat
    assert "chcp 65001" in install_bat

    install_ps1 = (REPO_ROOT / "install_windows.ps1").read_text(encoding="utf-8")
    assert "3.12" in install_ps1 and "3.11" in install_ps1 and "3.13" in install_ps1 and "3.10" in install_ps1
    assert "--prefer-binary" in install_ps1
    assert "WindowsApps" in install_ps1
    assert "pythoncore-" in install_ps1
    assert "WScript.Shell" in install_ps1
    assert "BioTop Studio.lnk" in install_ps1
    assert "winget" in install_ps1 and "py install 3.12" in install_ps1

    start_bat = (REPO_ROOT / "start_windows.bat").read_text(encoding="utf-8")
    assert ".venv\\Scripts\\python.exe" in start_bat
    assert "(3.12 3.11 3.13 3.10)" in start_bat
    assert "install_windows.ps1" in start_bat
    assert "WindowsApps" in start_bat


def test_start_py_windows_python_guard_and_reexec(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import start as start_mod

    # 1. Windows + Python 3.15 without compatible Python -> clean exit code 1 with guidance
    monkeypatch.setattr(start_mod.sys, "platform", "win32")
    monkeypatch.setattr(start_mod.sys, "version_info", (3, 15, 3, "final", 0))
    monkeypatch.setattr(start_mod.platform, "python_version", lambda: "3.15.3")
    monkeypatch.setattr(start_mod, "_find_compatible_windows_python", lambda: None)
    assert start_mod.main(["--lang", "pl"]) == 1
    assert start_mod.main(["--lang", "en"]) == 1

    # 2. Windows + Python 3.15 with compatible Python 3.12 found -> re-execs with 3.12
    reexec_calls = []

    def fake_run(cmd, check=False):
        reexec_calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(start_mod, "_find_compatible_windows_python", lambda: "C:\\Python312\\python.exe")
    monkeypatch.setattr(start_mod.subprocess, "run", fake_run)
    assert start_mod.main(["--lang", "en", "--no-browser"]) == 0
    assert reexec_calls and reexec_calls[0][0] == "C:\\Python312\\python.exe"
    assert "--no-browser" in reexec_calls[0]

    # 3. _ensure_venv on Windows detects incompatible .venv (e.g. 3.15) and rebuilds it
    fake_root = tmp_path / "repo"
    fake_venv_py = fake_root / ".venv" / "Scripts" / "python.exe"
    fake_venv_py.parent.mkdir(parents=True)
    fake_venv_py.write_text("", encoding="utf-8")
    (fake_root / "requirements.txt").write_text("numpy\n", encoding="utf-8")

    monkeypatch.setattr(start_mod, "ROOT_DIR", fake_root)
    monkeypatch.setattr(start_mod, "_venv_python", lambda venv_dir: venv_dir / "Scripts" / "python.exe")
    monkeypatch.setattr(start_mod, "_venv_python_version", lambda py_bin: (3, 15, 3))
    monkeypatch.setattr(start_mod, "_has_core_deps", lambda py_bin: True)

    venv_cmds = []

    def fake_check_call(cmd):
        venv_cmds.append(cmd)
        if "-m" in cmd and "venv" in cmd:
            fake_venv_py.parent.mkdir(parents=True, exist_ok=True)
            fake_venv_py.write_text("", encoding="utf-8")
        return 0

    monkeypatch.setattr(start_mod.subprocess, "check_call", fake_check_call)
    py_res = start_mod._ensure_venv("en", reinstall=False)
    assert py_res == fake_venv_py
    assert any("venv" in c for c in venv_cmds)
    assert any("--prefer-binary" in c for c in venv_cmds)


def test_mac_linux_launcher_and_venv_failure_handling(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import start as start_mod

    mac_linux_sh = (REPO_ROOT / "start_mac_linux.sh").read_text(encoding="utf-8")
    assert "python3.12 python3.11 python3.13 python3.10" in mac_linux_sh
    assert "/opt/homebrew/bin" in mac_linux_sh
    assert "brew install python@3.12" in mac_linux_sh
    assert "python3-venv" in mac_linux_sh

    if sys.platform != "win32" and shutil.which("bash"):                 # on Windows `bash` may be only a door to WSL
        subprocess.run(["bash", "-n", str(REPO_ROOT / "start_mac_linux.sh")], check=True)

    # _ensure_venv handles venv creation failure cleanly with distro/OS hints
    fake_root = tmp_path / "repo_linux"
    fake_root.mkdir(parents=True)
    monkeypatch.setattr(start_mod, "ROOT_DIR", fake_root)
    monkeypatch.setattr(start_mod, "_venv_python", lambda venv_dir: venv_dir / "bin" / "python")

    def fail_venv(cmd):
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(start_mod.subprocess, "check_call", fail_venv)
    with pytest.raises(SystemExit) as exc_info:
        start_mod._ensure_venv("pl", reinstall=False)
    assert exc_info.value.code == 1
    out = capsys.readouterr().out
    assert "python3-venv" in out and "brew install python@3.12" in out


def test_app_icons_and_gui_installer_assets() -> None:
    icon_dir = REPO_ROOT / "assets" / "icons"
    for name in ("biotop.ico", "biotop.png", "biotop.icns", "biotop.svg"):
        p = icon_dir / name
        assert p.is_file() and p.stat().st_size > 100, f"Missing or empty icon: {p}"

    install_ps1 = (REPO_ROOT / "install_windows.ps1").read_text(encoding="utf-8")
    assert "System.Windows.Forms" in install_ps1
    assert "biotop.ico" in install_ps1
    assert "IconLocation" in install_ps1

    mac_linux_sh = (REPO_ROOT / "start_mac_linux.sh").read_text(encoding="utf-8")
    assert "--install-desktop" in mac_linux_sh
    assert "biotop.icns" in mac_linux_sh and "biotop.svg" in mac_linux_sh
    assert "BioTop Studio.app" in mac_linux_sh and "biotop-studio.desktop" in mac_linux_sh


def test_render_video_mp4_and_ai_backdrop_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    import biotopo.web.app as app_mod

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with TestClient(app) as client:
        h = client.get("/api/health").json()
        tools = h.get("tools", {})
        assert "ffmpeg_available" in tools
        assert isinstance(tools.get("ffmpeg_install_hint"), str) and "ffmpeg" in tools["ffmpeg_install_hint"].lower()
        assert tools.get("ai_backdrop_available") is False

        r_bg = client.post(
            "/api/render/generate-backdrop",
            json={"prompt": "świąteczna bombka choinkowa", "project_name": "Bombka"},
        )
        assert r_bg.status_code == 400
        assert "GEMINI_API_KEY" in r_bg.json()["detail"]

        monkeypatch.setattr(app_mod, "get_ffmpeg_binary", lambda: None)
        r_mp4 = client.post(
            "/api/render/convert-mp4",
            files={"file": ("test.webm", b"dummy", "video/webm")},
        )
        assert r_mp4.status_code == 503
        assert "ffmpeg" in r_mp4.json()["detail"].lower()

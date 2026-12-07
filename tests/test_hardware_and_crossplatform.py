"""Unit and integration tests for cross-platform hardware detection, packaging, and API schema."""

from __future__ import annotations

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
    assert pyproject["project"]["version"] == biotopo.__version__ == "1.0.0"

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

    readme_en = (REPO_ROOT / "README_EN.md").read_text(encoding="utf-8")
    assert "(README.md)" in readme_en and "(docs/USER_GUIDE_EN.md)" in readme_en

    index_html = (REPO_ROOT / "biotopo" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="aiIntegrationModal"' in index_html
    assert "openAiIntegrationModal()" in index_html

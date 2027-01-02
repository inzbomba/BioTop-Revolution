"""Tests for BIOTOP external REST API, API key auth, CORS, Python SDK (BiotopoClient), CLI & offline docs."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from biotopo import BiotopoAPIError, BiotopoClient
from biotopo.cli import main as cli_main
from biotopo.models import PRESETS
from biotopo.web.app import app


def test_rest_discovery_docs_cors_and_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BIOTOPO_API_KEY", raising=False)
    with TestClient(app) as client:
        # Discovery & schema endpoints
        r_health = client.get("/api/health", headers={"Origin": "http://example.com"})
        assert r_health.status_code == 200
        # Domyślnie bez CORS dla obcych stron (same-origin); zapis z obcej strony = 403.
        assert r_health.headers.get("access-control-allow-origin") is None
        r_evil = client.post("/api/spec?stop_at_stage=1", json={}, headers={"Origin": "http://example.com"})
        assert r_evil.status_code == 403
        r_evil_del = client.delete("/api/projects/nie_istnieje", headers={"Origin": "http://example.com"})
        assert r_evil_del.status_code == 403
        h = r_health.json()
        assert h["status"] == "ok"
        assert h["app"] == "BIOTOP"
        assert h["auth_enabled"] is False

        r_schema = client.get("/api/schema")
        assert r_schema.status_code == 200
        schema_data = r_schema.json()
        assert "json_schema" in schema_data
        assert "voronoi_truss" in schema_data["enums"]["bio_patterns"]
        assert "hyper_spatial" in schema_data["enums"]["construction_modes"]

        r_cat = client.get("/api/catalog")
        assert r_cat.status_code == 200
        cat_data = r_cat.json()
        assert "pla" in cat_data["materials"]
        assert "femur_cantilever" in cat_data["presets"]
        assert "creality_k1" in cat_data["printer_presets"]

        r_spec = client.get("/api/spec")
        assert r_spec.status_code == 200
        assert "bounding_box_mm" in r_spec.json()

        # POST /api/spec at stage 1
        draft_spec = PRESETS["femur_cantilever"].model_copy(deep=True)
        draft_spec.bionic.mesh_quality = "draft"
        r_set = client.post(
            "/api/spec?stop_at_stage=1", json=draft_spec.model_dump(), headers={"Origin": "http://testserver"}
        )
        assert r_set.status_code == 200
        assert r_set.json()["active_stage"] == 1
        assert r_set.json()["spec"]["project_name"] == "Wspornik_Kosc_Udowa"

        # OpenAPI & offline help docs
        assert client.get("/openapi.json").status_code == 200
        assert client.get("/docs").status_code == 200
        r_help = client.get("/help")
        assert r_help.status_code == 200
        assert "BIOTOP" in r_help.text
        assert "langPlBtn" in r_help.text
        assert "langEnBtn" in r_help.text
        assert "tabSoul" in r_help.text

        r_soul_doc = client.get("/api/docs/soul")
        assert r_soul_doc.status_code == 200
        assert "Preludium technologii przyszłości" in r_soul_doc.text

        r_soul_doc_en = client.get("/api/docs/soul?lang=en")
        assert r_soul_doc_en.status_code == 200
        assert "Prelude to future technologies" in r_soul_doc_en.text

        r_llms = client.get("/llms.txt")
        assert r_llms.status_code == 200
        assert "/api/docs/soul" in r_llms.text

        r_user_doc = client.get("/api/docs/user-manual")
        assert r_user_doc.status_code == 200
        assert "Instrukcja Użytkownika" in r_user_doc.text

        r_user_doc_en = client.get("/api/docs/user-manual?lang=en")
        assert r_user_doc_en.status_code == 200
        assert "User Guide" in r_user_doc_en.text

        r_api_doc = client.get("/api/docs/api-guide")
        assert r_api_doc.status_code == 200
        assert "Instrukcja Klienta API" in r_api_doc.text

        r_api_doc_en = client.get("/api/docs/api-guide?lang=en")
        assert r_api_doc_en.status_code == 200
        assert "API Client" in r_api_doc_en.text

        # API Key middleware checks (toggled dynamically via env var)
        monkeypatch.setenv("BIOTOPO_API_KEY", "secret-test-key")
        r_health_auth = client.get("/api/health")
        assert r_health_auth.status_code == 200
        assert r_health_auth.json()["auth_enabled"] is True

        assert client.get("/api/version").status_code == 401
        assert client.get("/api/version", headers={"X-API-Key": "wrong"}).status_code == 401
        assert client.get("/api/version", headers={"X-API-Key": "secret-test-key"}).status_code == 200
        assert client.get("/api/version", headers={"Authorization": "Bearer secret-test-key"}).status_code == 200
        in_address = client.get("/api/version?api_key=secret-test-key")                  # since 1.8.1: it would stay in the history and in logs
        assert in_address.status_code == 401 and "X-API-Key" in in_address.json()["detail"] and "secret-test-key" not in in_address.text


def test_pipeline_run_and_python_sdk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BIOTOPO_API_KEY", raising=False)
    with TestClient(app) as http_client:
        sdk = BiotopoClient(http_client=http_client)

        assert sdk.health()["status"] == "ok"
        assert sdk.get_version()["active_stage"] >= 1
        assert "json_schema" in sdk.get_schema()
        assert "femur_cantilever" in sdk.get_catalog()["presets"]
        assert "bounding_box_mm" in sdk.get_spec()

        # 1. Stage 1 pipeline run with preset + rescale + patch + blueprint render
        r1 = http_client.post(
            "/api/pipeline/run",
            json={
                "preset_id": "femur_cantilever",
                "target_size_mm": [140.0, 44.0, 80.0],
                "patch": {"bionic": {"mesh_quality": "draft"}},
                "stop_at_stage": 1,
                "render_preview": True,
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["status"] == "ok"
        assert d1["active_stage"] == 1
        assert d1["validation"]["is_valid"] is True
        assert d1["spec"]["bounding_box_mm"] == [140.0, 44.0, 80.0]
        assert d1["preview"] and d1["preview"]["preview_url"]
        assert d1["downloads"]["stl"] == "/api/download/stl"

        # 2. SDK preset, validation, patch, layout, pipeline Stage 1
        st_p = sdk.load_preset("femur_cantilever", stop_at_stage=1)
        assert st_p["active_stage"] == 1
        val = sdk.validate_spec()
        assert val["is_valid"] is True

        st_patch = sdk.patch_spec({"bionic": {"mesh_quality": "draft", "bio_pattern": "gyroid"}}, stop_at_stage=1)
        assert st_patch["spec"]["bionic"]["bio_pattern"] == "gyroid"

        st_lay = sdk.run_layout(uniform_scale=1.1, preserve_bolt_holes=True)
        assert st_lay["active_stage"] == 1

        st_pipe1 = sdk.run_pipeline(preset_id="femur_cantilever", patch={"bionic": {"mesh_quality": "draft"}}, stop_at_stage=1)
        assert st_pipe1["active_stage"] == 1

        # 3. Full Stage 4 run with compact draft spec -> verify watertight STL download + preview PNG
        compact_spec = PRESETS["femur_cantilever"].model_copy(deep=True)
        compact_spec.project_name = "API_Test_Draft_Bracket"
        compact_spec.bionic.mesh_quality = "draft"
        compact_spec.bionic.hardware_profile = "local_fast"
        compact_spec.optimizer.max_iterations = 15

        r4 = http_client.post(
            "/api/pipeline/run",
            json={
                "spec": compact_spec.model_dump(),
                "stop_at_stage": 4,
                "render_preview": True,
            },
        )
        assert r4.status_code == 200
        d4 = r4.json()
        assert d4["active_stage"] == 4
        assert d4["solver_meta"]["faces"] > 0
        assert d4["print_report"]["is_watertight"] is True

        stl_resp = http_client.get(d4["downloads"]["stl"])
        assert stl_resp.status_code == 200 and len(stl_resp.content) > 500

        stl_out = sdk.download_file("stl", tmp_path / "out.stl")
        assert stl_out.is_file() and stl_out.stat().st_size > 500

        prev_out = tmp_path / "preview.png"
        prev_res = sdk.render_preview(include_zones=True, save_to=prev_out)
        assert prev_res["project_name"] == "API_Test_Draft_Bracket"
        assert prev_out.is_file() and prev_out.read_bytes().startswith(b"\x89PNG")

        # 4. Project save / list / delete lifecycle (with cleanup)
        saved_id = None
        try:
            save_res = sdk.save_project(name="Temp_API_Test_Project")
            saved_id = save_res["saved"]
            assert any(p["id"] == saved_id for p in sdk.list_projects())
        finally:
            if saved_id:
                del_res = sdk.delete_project(saved_id)
                assert all(p["id"] != saved_id for p in del_res["projects"])

        # 5. Error mapping -> BiotopoAPIError on 404
        with pytest.raises(BiotopoAPIError) as exc_info:
            sdk.load_preset("nonexistent_preset_xyz", stop_at_stage=1)
        assert exc_info.value.status_code == 404


def test_remote_cli_json(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BIOTOPO_API_KEY", raising=False)
    with TestClient(app) as http_client:
        sdk = BiotopoClient(http_client=http_client)

        for argv, check_fn in [
            (["health", "--json"], lambda d: d["status"] == "ok"),
            (["presets", "--json"], lambda d: "femur_cantilever" in d),
            (["spec", "--json"], lambda d: "bounding_box_mm" in d),
            (["validate", "--json"], lambda d: "is_valid" in d),
            (
                ["run", "--preset", "femur_cantilever", "--stage", "1", "--json"],
                lambda d: d["status"] == "ok" and d["active_stage"] == 1,
            ),
        ]:
            rc = cli_main(argv, client=sdk)
            assert rc == 0
            out = capsys.readouterr().out
            parsed = json.loads(out)
            assert check_fn(parsed)

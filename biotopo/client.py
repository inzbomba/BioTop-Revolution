"""Official lightweight Python API Client SDK for BioTopo Studio (BIOTOP).

Requires only Python stdlib and `httpx` so external programs, Blender/FreeCAD scripts,
and automation pipelines can control a running BIOTOP server remotely or locally.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple, Union

import httpx

SpecInput = Union[Dict[str, Any], str, Path, Any]


class BiotopoError(RuntimeError):
    """Base exception for all BioTopo Studio client errors."""


class BiotopoConnectionError(BiotopoError):
    """Raised when the BioTopo Studio server cannot be reached."""


class BiotopoTimeoutError(BiotopoError):
    """Raised when a request or background job exceeds its timeout."""


class BiotopoAPIError(BiotopoError):
    """Raised when the BioTopo Studio HTTP API returns a 4xx/5xx error."""

    def __init__(self, status_code: int, detail: str, response_text: str = "") -> None:
        self.status_code = int(status_code)
        self.detail = str(detail)
        self.response_text = response_text
        super().__init__(f"BioTopo API HTTP {self.status_code}: {self.detail}")


class BiotopoClient:
    """Synchronous Python SDK wrapping BioTopo Studio's HTTP REST API."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        *,
        api_key: Optional[str] = None,
        timeout: float = 1500.0,  # covers server AI timeouts for strong models (see router.recommended_timeout_sec)
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        env_url = os.getenv("BIOTOPO_STUDIO_URL", "http://127.0.0.1:8080")
        self._explicit_base_url = base_url.rstrip("/") if base_url else None
        self.base_url = (base_url or env_url).rstrip("/")
        raw_key = api_key if api_key is not None else os.getenv("BIOTOPO_API_KEY", "")
        self.api_key = raw_key.strip() or None
        self.timeout = float(timeout)
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(base_url=self.base_url, timeout=self.timeout)

    def __enter__(self) -> "BiotopoClient":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying HTTP session if owned by this client instance."""
        if self._owns_client:
            self._client.close()

    def _build_url(self, path: str) -> str:
        rel = path if path.startswith("/") else f"/{path}"
        if self._explicit_base_url:
            return f"{self._explicit_base_url}{rel}"
        if self._owns_client:
            return f"{self.base_url}{rel}"
        return rel

    @staticmethod
    def _serialize_spec(spec: Optional[SpecInput]) -> Optional[Dict[str, Any]]:
        if spec is None:
            return None
        if isinstance(spec, Path):
            return json.loads(spec.read_text(encoding="utf-8"))
        if isinstance(spec, str):
            return json.loads(spec)
        if hasattr(spec, "model_dump"):
            return spec.model_dump()
        if isinstance(spec, dict):
            return dict(spec)
        raise TypeError(f"Nieobsługiwany typ specyfikacji BionicSpec: {type(spec).__name__}")

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        params: Optional[Dict[str, Any]] = None,
        files: Any = None,
        timeout: Optional[float] = None,
        expect_json: bool = True,
    ) -> Any:
        url = self._build_url(path)
        headers: Dict[str, str] = {}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        req_kwargs: Dict[str, Any] = {}
        if headers:
            req_kwargs["headers"] = headers
        if json_body is not None:
            req_kwargs["json"] = json_body
        if params is not None:
            req_kwargs["params"] = params
        if files is not None:
            req_kwargs["files"] = files
        if self._owns_client and timeout is not None:
            req_kwargs["timeout"] = float(timeout)

        try:
            resp = self._client.request(method.upper(), url, **req_kwargs)
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise BiotopoTimeoutError(
                f"Przekroczono limit czasu ({req_kwargs.get('timeout', self.timeout)}s) dla {method} {path}."
            ) from exc
        except (httpx.ConnectError, ConnectionError) as exc:
            raise BiotopoConnectionError(
                f"Nie można połączyć z BioTopo Studio pod {self.base_url}. "
                "Upewnij się, że serwer działa (np. python3 start.py lub ./run_studio.sh)."
            ) from exc

        if resp.status_code >= 400:
            detail = resp.text
            try:
                parsed = resp.json()
                if isinstance(parsed, dict) and "detail" in parsed:
                    detail = str(parsed["detail"])
            except Exception:
                pass
            raise BiotopoAPIError(resp.status_code, detail, resp.text)

        if expect_json:
            return resp.json()
        return resp

    # ------------------------------------------------------------------
    # Discovery & Health
    # ------------------------------------------------------------------
    def health(self, timeout: float = 5.0) -> Dict[str, Any]:
        """Return lightweight server health, version, and active stage status."""
        return self._request("GET", "/api/health", timeout=timeout)

    def wait_until_ready(self, timeout: float = 30.0, poll_interval: float = 0.5) -> Dict[str, Any]:
        """Poll `/api/health` until the server responds or timeout expires."""
        deadline = time.monotonic() + float(timeout)
        last_err: Optional[Exception] = None
        while time.monotonic() < deadline:
            try:
                return self.health(timeout=min(3.0, max(0.5, deadline - time.monotonic())))
            except BiotopoError as exc:
                last_err = exc
                time.sleep(poll_interval)
        raise BiotopoConnectionError(f"Serwer BIOTOP nie zgłosił gotowości w ciągu {timeout:.1f}s: {last_err}")

    def get_version(self) -> Dict[str, Any]:
        """Return lightweight state version and active project name."""
        return self._request("GET", "/api/version", timeout=15.0)

    def get_activity(self) -> Dict[str, Any]:
        """Return live backend activity log, active operation, and active inbox task."""
        return self._request("GET", "/api/activity", timeout=15.0)

    def get_state(self) -> Dict[str, Any]:
        """Return full live studio state (spec, solver_meta, print_report, catalogs, URLs)."""
        return self._request("GET", "/api/state", timeout=30.0)

    def get_spec(self) -> Dict[str, Any]:
        """Return only the active BionicSpec JSON object."""
        return self._request("GET", "/api/spec", timeout=15.0)

    def get_schema(self) -> Dict[str, Any]:
        """Return BionicSpec JSON Schema, coordinate-frame rules, and valid enum values."""
        return self._request("GET", "/api/schema", timeout=15.0)

    def get_catalog(self) -> Dict[str, Any]:
        """Return available materials, presets, printer profiles, gravity presets, and AI status."""
        return self._request("GET", "/api/catalog", timeout=15.0)

    # ------------------------------------------------------------------
    # Specs & Presets
    # ------------------------------------------------------------------
    def load_preset(self, preset_id: str, stop_at_stage: int = 4) -> Dict[str, Any]:
        """Load one of the built-in presets and run up to stage 1..4."""
        stage = max(1, min(4, int(stop_at_stage)))
        return self._request("POST", f"/api/preset/{preset_id}", params={"stop_at_stage": stage})

    def validate_spec(self, spec: Optional[SpecInput] = None) -> Dict[str, Any]:
        """Deterministically validate a BionicSpec (or the active server spec if omitted)."""
        payload = self._serialize_spec(spec)
        return self._request("POST", "/api/ai/validate_spec", json_body=payload, timeout=15.0)

    def apply_spec(
        self,
        spec: SpecInput,
        stop_at_stage: int = 4,
        provider_label: str = "BiotopoClient Python API",
    ) -> Dict[str, Any]:
        """Replace the active BionicSpec and execute stages 1..stop_at_stage."""
        payload = self._serialize_spec(spec)
        stage = max(1, min(4, int(stop_at_stage)))
        return self._request(
            "POST",
            "/api/spec",
            json_body=payload,
            params={"stop_at_stage": stage, "provider_label": provider_label},
        )

    def update_spec(self, spec: SpecInput) -> Dict[str, Any]:
        """Parametrically update the active spec while reusing valid FEM/Mesh caches."""
        payload = self._serialize_spec(spec)
        return self._request("POST", "/api/update_spec", json_body=payload)

    def patch_spec(
        self,
        patch: Dict[str, Any],
        stop_at_stage: int = 1,
        provider_label: str = "BiotopoClient Patch",
    ) -> Dict[str, Any]:
        """Incrementally patch the active BionicSpec (deep merge + upsert/remove zones & strokes)."""
        stage = max(1, min(4, int(stop_at_stage)))
        return self._request(
            "POST",
            "/api/ai/patch_spec",
            json_body={"patch": patch, "stop_at_stage": stage, "provider_label": provider_label},
        )

    # ------------------------------------------------------------------
    # 4-Stage Pipeline & Single-Call Batch Runner
    # ------------------------------------------------------------------
    def run_layout(
        self,
        spec: Optional[SpecInput] = None,
        *,
        target_size_mm: Optional[Sequence[float]] = None,
        uniform_scale: Optional[float] = None,
        preserve_bolt_holes: bool = True,
    ) -> Dict[str, Any]:
        """Stage 1: Update layout/blueprint and optionally rescale dimensions."""
        body: Dict[str, Any] = {"preserve_bolt_holes": bool(preserve_bolt_holes)}
        if spec is not None:
            body["spec"] = self._serialize_spec(spec)
        if target_size_mm is not None:
            if len(target_size_mm) != 3:
                raise ValueError("target_size_mm musi mieć dokładnie 3 liczby [X, Y, Z].")
            body["target_size_mm"] = [float(v) for v in target_size_mm]
        if uniform_scale is not None:
            body["uniform_scale"] = float(uniform_scale)
        return self._request("POST", "/api/stage/layout", json_body=body, timeout=30.0)

    def run_fem(self, spec: Optional[SpecInput] = None) -> Dict[str, Any]:
        """Stage 2: Execute 3D Hex8 FEM physics and topology optimization."""
        payload = self._serialize_spec(spec)
        return self._request("POST", "/api/stage/fem", json_body=payload)

    def run_mesh(self, spec: Optional[SpecInput] = None) -> Dict[str, Any]:
        """Stage 3: Synthesize high-resolution SDF mesh + manifold3d CAD Booleans."""
        payload = self._serialize_spec(spec)
        return self._request("POST", "/api/stage/mesh", json_body=payload)

    def final_check(self, h_mm: Optional[float] = None) -> Dict[str, Any]:
        """Final-body check: voxel FEM on the finished mesh (incl. internal core), BCs from spec zones."""
        body: Dict[str, Any] = {} if h_mm is None else {"h_mm": float(h_mm)}
        return self._request("POST", "/api/final_check", json_body=body)

    def run_print_prep(
        self,
        spec: Optional[SpecInput] = None,
        *,
        split_for_bed: bool = False,
        add_dowel_pins: bool = True,
        printer_profile: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Stage 4: Analyze 3D printability (DfAM), bed fit, and optionally split for printer bed."""
        body: Dict[str, Any] = {
            "split_for_bed": bool(split_for_bed),
            "add_dowel_pins": bool(add_dowel_pins),
        }
        if spec is not None:
            body["spec"] = self._serialize_spec(spec)
        if printer_profile is not None:
            body["printer_profile"] = printer_profile
        return self._request("POST", "/api/stage/print_prep", json_body=body)

    def run_stage(
        self,
        stage: int,
        *,
        spec: Optional[SpecInput] = None,
        split_for_bed: bool = False,
        add_dowel_pins: bool = True,
        printer_profile: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Dispatch to stage 1, 2, 3, or 4 cleanly."""
        s = int(stage)
        if s == 1:
            return self.run_layout(spec=spec)
        if s == 2:
            return self.run_fem(spec=spec)
        if s == 3:
            return self.run_mesh(spec=spec)
        if s == 4:
            return self.run_print_prep(
                spec=spec,
                split_for_bed=split_for_bed,
                add_dowel_pins=add_dowel_pins,
                printer_profile=printer_profile,
            )
        raise ValueError("Parametr stage musi wynosić 1, 2, 3 lub 4.")

    def run_pipeline(
        self,
        *,
        spec: Optional[SpecInput] = None,
        preset_id: Optional[str] = None,
        prompt: Optional[str] = None,
        provider: str = "heuristic_bionic",
        model_name: Optional[str] = None,
        effort: str = "high",
        refine: bool = False,
        reference_ids: Optional[Iterable[str]] = None,
        design_preferences: Optional[Dict[str, Any]] = None,
        patch: Optional[Dict[str, Any]] = None,
        target_size_mm: Optional[Sequence[float]] = None,
        uniform_scale: Optional[float] = None,
        preserve_bolt_holes: bool = True,
        stop_at_stage: int = 4,
        printer_profile: Optional[str] = None,
        split_for_bed: bool = False,
        add_dowel_pins: bool = True,
        provider_label: Optional[str] = None,
        render_preview: bool = False,
        include_zones: bool = True,
        export_freecad: bool = False,
        export_blender: bool = False,
        include_full_state: bool = False,
        strict: bool = True,
    ) -> Dict[str, Any]:
        """Single-call automation endpoint (`POST /api/pipeline/run`) for external applications."""
        body: Dict[str, Any] = {
            "provider": provider,
            "effort": effort,
            "refine": bool(refine),
            "reference_ids": list(reference_ids or []),
            "preserve_bolt_holes": bool(preserve_bolt_holes),
            "stop_at_stage": max(1, min(4, int(stop_at_stage))),
            "split_for_bed": bool(split_for_bed),
            "add_dowel_pins": bool(add_dowel_pins),
            "render_preview": bool(render_preview),
            "include_zones": bool(include_zones),
            "export_freecad": bool(export_freecad),
            "export_blender": bool(export_blender),
            "include_full_state": bool(include_full_state),
            "strict": bool(strict),
        }
        if spec is not None:
            body["spec"] = self._serialize_spec(spec)
        if preset_id is not None:
            body["preset_id"] = preset_id
        if prompt is not None:
            body["prompt"] = prompt
        if model_name is not None:
            body["model_name"] = model_name
        if design_preferences is not None:
            body["design_preferences"] = design_preferences
        if patch is not None:
            body["patch"] = patch
        if target_size_mm is not None:
            if len(target_size_mm) != 3:
                raise ValueError("target_size_mm musi mieć dokładnie 3 liczby [X, Y, Z].")
            body["target_size_mm"] = [float(v) for v in target_size_mm]
        if uniform_scale is not None:
            body["uniform_scale"] = float(uniform_scale)
        if printer_profile is not None:
            body["printer_profile"] = printer_profile
        if provider_label is not None:
            body["provider_label"] = provider_label
        return self._request("POST", "/api/pipeline/run", json_body=body)

    # ------------------------------------------------------------------
    # AI Design, Iterative Critic Loop & Reference Media
    # ------------------------------------------------------------------
    def generate_ai(
        self,
        prompt: str,
        *,
        provider: str = "heuristic_bionic",
        model_name: Optional[str] = None,
        effort: str = "high",
        refine: bool = False,
        stop_at_stage: int = 4,
        reference_ids: Optional[Iterable[str]] = None,
        design_preferences: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Generate or refine a design from text prompt (and optional uploaded references)."""
        body: Dict[str, Any] = {
            "prompt": prompt,
            "provider": provider,
            "effort": effort,
            "refine": bool(refine),
            "stop_at_stage": max(1, min(4, int(stop_at_stage))),
            "reference_ids": list(reference_ids or []),
        }
        if model_name is not None:
            body["model_name"] = model_name
        if design_preferences is not None:
            body["design_preferences"] = design_preferences
        return self._request("POST", "/api/ai/generate", json_body=body)

    def start_ai_job(
        self,
        prompt: str,
        *,
        provider: str = "claude_cli",
        model_name: Optional[str] = None,
        effort: str = "high",
        max_iterations: int = 3,
        force_full_iterations: bool = True,
        refine: bool = False,
        stop_at_stage: int = 4,
        reference_ids: Optional[Iterable[str]] = None,
        critic_provider: Optional[str] = None,
        critic_model: Optional[str] = None,
        critic_effort: Optional[str] = None,
        architect_provider: Optional[str] = None,
        architect_model: Optional[str] = None,
        design_preferences: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Start an asynchronous iterative Build -> Critique -> Refine AI loop."""
        body: Dict[str, Any] = {
            "prompt": prompt,
            "provider": provider,
            "effort": effort,
            "max_iterations": max(1, min(8, int(max_iterations))),
            "force_full_iterations": bool(force_full_iterations),
            "refine": bool(refine),
            "stop_at_stage": max(1, min(4, int(stop_at_stage))),
            "reference_ids": list(reference_ids or []),
        }
        if model_name is not None:
            body["model_name"] = model_name
        if critic_provider is not None:
            body["critic_provider"] = critic_provider
        if critic_model is not None:
            body["critic_model"] = critic_model
        if critic_effort is not None:
            body["critic_effort"] = critic_effort
        if architect_provider is not None:
            body["architect_provider"] = architect_provider
        if architect_model is not None:
            body["architect_model"] = architect_model
        if design_preferences is not None:
            body["design_preferences"] = design_preferences
        return self._request("POST", "/api/ai/start_job", json_body=body, timeout=30.0)

    def get_ai_job(self, job_id: str) -> Dict[str, Any]:
        """Fetch current status, step message, and iteration history of an AI job."""
        return self._request("GET", f"/api/ai/job/{job_id}", timeout=15.0)

    def cancel_ai_job(self, job_id: str) -> Dict[str, Any]:
        """Request cancellation of a running AI job."""
        return self._request("POST", f"/api/ai/job/{job_id}/cancel", timeout=15.0)

    def wait_for_ai_job(
        self,
        job_id: str,
        *,
        poll_interval: float = 2.0,
        timeout: float = 900.0,
        on_update: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        """Poll `get_ai_job` until the job stops running or timeout expires."""
        deadline = time.monotonic() + float(timeout)
        while True:
            cur = self.get_ai_job(job_id)
            if on_update is not None:
                on_update(cur)
            if cur.get("status") != "running":
                return cur
            if time.monotonic() >= deadline:
                raise BiotopoTimeoutError(f"Zadanie AI '{job_id}' nie zakończyło się w ciągu {timeout:.0f}s.")
            time.sleep(poll_interval)

    def upload_reference(self, file_path: Union[str, Path]) -> Dict[str, Any]:
        """Upload a reference photo or video for multimodal AI design/critique."""
        p = Path(file_path)
        if not p.is_file():
            raise FileNotFoundError(f"Brak pliku referencyjnego: {p}")
        data = p.read_bytes()
        return self._request(
            "POST",
            "/api/ai/upload_reference",
            files={"file": (p.name, data, "application/octet-stream")},
            timeout=60.0,
        )

    def list_references(self) -> List[Dict[str, Any]]:
        """List recently uploaded reference media items."""
        return list(self._request("GET", "/api/ai/references", timeout=15.0).get("references") or [])

    def critique_current_model(
        self,
        prompt: str,
        *,
        critic_provider: str = "claude_cli",
        critic_model: Optional[str] = None,
        effort: str = "high",
        reference_ids: Optional[Iterable[str]] = None,
        design_preferences: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Evaluate the current 3D model's 4-view render using an AI Critic."""
        body: Dict[str, Any] = {
            "prompt": prompt,
            "critic_provider": critic_provider,
            "effort": effort,
            "reference_ids": list(reference_ids or []),
        }
        if critic_model is not None:
            body["critic_model"] = critic_model
        if design_preferences is not None:
            body["design_preferences"] = design_preferences
        return self._request("POST", "/api/ai/critique", json_body=body, timeout=780.0)

    def dispatch_antigravity(
        self,
        prompt: str,
        *,
        model_name: str = "auto_hybrid",
        effort: str = "xhigh",
        max_iterations: int = 3,
        force_full_iterations: bool = True,
        refine: bool = False,
        reference_ids: Optional[Iterable[str]] = None,
        critic_provider: Optional[str] = None,
        critic_model: Optional[str] = None,
        design_preferences: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Enqueue a task into the Antigravity MCP inbox."""
        body: Dict[str, Any] = {
            "prompt": prompt,
            "model_name": model_name,
            "effort": effort,
            "max_iterations": max(1, min(8, int(max_iterations))),
            "force_full_iterations": bool(force_full_iterations),
            "refine": bool(refine),
            "reference_ids": list(reference_ids or []),
        }
        if critic_provider is not None:
            body["critic_provider"] = critic_provider
        if critic_model is not None:
            body["critic_model"] = critic_model
        if design_preferences is not None:
            body["design_preferences"] = design_preferences
        return self._request("POST", "/api/ai/dispatch_antigravity", json_body=body, timeout=30.0)

    def get_pending_task(self, claim: bool = False, assistant: Optional[str] = None) -> Dict[str, Any]:
        """Read (and optionally claim) the current shared AI inbox task."""
        params: Dict[str, Any] = {}
        if claim:
            params["claim"] = "true"
        if assistant:
            params["assistant"] = assistant
        return self._request("GET", "/api/ai/pending_task", params=params or None, timeout=15.0)

    def complete_pending_task(
        self,
        status: str = "completed",
        notes: str = "",
        critic_review: Optional[Dict[str, Any]] = None,
        assistant_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Mark the pending inbox task completed or attach a critic review."""
        body: Dict[str, Any] = {"status": status, "notes": notes}
        if critic_review is not None:
            body["critic_review"] = critic_review
        if assistant_name is not None:
            body["assistant_name"] = assistant_name
        return self._request("POST", "/api/ai/complete_pending_task", json_body=body, timeout=15.0)

    # ------------------------------------------------------------------
    # Universal AI Exchange (`biotopo.ai_exchange.v1` — OpenClaw / Agents)
    # ------------------------------------------------------------------
    def get_exchange_manifest(self) -> Dict[str, Any]:
        """Fetch machine-readable AI Exchange capabilities manifest."""
        return self._request("GET", "/api/ai/exchange/manifest", timeout=15.0)

    def export_exchange_bundle(
        self,
        *,
        include_spec: bool = True,
        render_preview: bool = False,
        include_preview_base64: bool = False,
        include_schema_summary: bool = False,
        include_references: bool = True,
        save_to: Optional[Union[str, Path]] = None,
    ) -> Dict[str, Any]:
        """Export a self-contained AI Exchange bundle (`biotopo.ai_exchange.v1`)."""
        params = {
            "include_spec": "true" if include_spec else "false",
            "render_preview": "true" if render_preview else "false",
            "include_preview_base64": "true" if include_preview_base64 else "false",
            "include_schema_summary": "true" if include_schema_summary else "false",
            "include_references": "true" if include_references else "false",
        }
        bundle = self._request("GET", "/api/ai/exchange/bundle", params=params, timeout=60.0)
        if save_to is not None:
            dest = Path(save_to)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
            bundle["saved_to"] = str(dest)
        return bundle

    def import_exchange_bundle(
        self,
        *,
        spec: Optional[SpecInput] = None,
        patch: Optional[Dict[str, Any]] = None,
        raw_text: Optional[str] = None,
        assistant_name: str = "external_ai",
        stop_at_stage: int = 4,
        validate_only: bool = False,
        render_preview: bool = True,
        include_preview_base64: bool = False,
        complete_pending_task: bool = False,
        task_status: str = "completed",
        notes: str = "",
        critic_review: Optional[Dict[str, Any]] = None,
        strict: bool = True,
    ) -> Dict[str, Any]:
        """Import a full BionicSpec, surgical patch, or raw Markdown/JSON reply from an external AI assistant."""
        body: Dict[str, Any] = {
            "assistant_name": assistant_name,
            "stop_at_stage": max(1, min(4, int(stop_at_stage))),
            "validate_only": bool(validate_only),
            "render_preview": bool(render_preview),
            "include_preview_base64": bool(include_preview_base64),
            "complete_pending_task": bool(complete_pending_task),
            "task_status": task_status,
            "notes": notes,
            "strict": bool(strict),
        }
        if spec is not None:
            body["spec"] = self._serialize_spec(spec)
        if patch is not None:
            body["patch"] = dict(patch)
        if raw_text is not None:
            body["raw_text"] = raw_text
        if critic_review is not None:
            body["critic_review"] = critic_review
        return self._request("POST", "/api/ai/exchange/import", json_body=body)

    def dispatch_exchange_task(
        self,
        prompt: str,
        *,
        target_assistant: str = "any",
        model_name: str = "auto_hybrid",
        effort: str = "xhigh",
        max_iterations: int = 3,
        force_full_iterations: bool = True,
        refine: bool = False,
        reference_ids: Optional[Iterable[str]] = None,
        critic_provider: Optional[str] = None,
        critic_model: Optional[str] = None,
        design_preferences: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Enqueue a design task in the shared AI inbox for OpenClaw, Antigravity, or any AI agent."""
        body: Dict[str, Any] = {
            "prompt": prompt,
            "target_assistant": target_assistant,
            "model_name": model_name,
            "effort": effort,
            "max_iterations": max(1, min(8, int(max_iterations))),
            "force_full_iterations": bool(force_full_iterations),
            "refine": bool(refine),
            "reference_ids": list(reference_ids or []),
        }
        if critic_provider is not None:
            body["critic_provider"] = critic_provider
        if critic_model is not None:
            body["critic_model"] = critic_model
        if design_preferences is not None:
            body["design_preferences"] = design_preferences
        return self._request("POST", "/api/ai/exchange/task", json_body=body, timeout=30.0)

    def get_exchange_task(self, *, claim: bool = False, assistant: Optional[str] = None) -> Dict[str, Any]:
        """Fetch (and optionally claim) the current task from `/api/ai/exchange/task`."""
        params: Dict[str, Any] = {}
        if claim:
            params["claim"] = "true"
        if assistant:
            params["assistant"] = assistant
        return self._request("GET", "/api/ai/exchange/task", params=params or None, timeout=15.0)

    def complete_exchange_task(
        self,
        *,
        status: str = "completed",
        notes: str = "",
        critic_review: Optional[Dict[str, Any]] = None,
        assistant_name: str = "external_ai",
    ) -> Dict[str, Any]:
        """Complete the active AI inbox task via `/api/ai/exchange/task/complete`."""
        body: Dict[str, Any] = {"status": status, "notes": notes, "assistant_name": assistant_name}
        if critic_review is not None:
            body["critic_review"] = critic_review
        return self._request("POST", "/api/ai/exchange/task/complete", json_body=body, timeout=15.0)

    # ------------------------------------------------------------------
    # Visual Preview & Saved Projects
    # ------------------------------------------------------------------
    def render_preview(
        self,
        *,
        include_zones: bool = True,
        save_to: Optional[Union[str, Path]] = None,
    ) -> Dict[str, Any]:
        """Render 4-view PNG (Iso, Front XZ, Side YZ, Top XY) and optionally save it locally."""
        res = self._request(
            "POST",
            "/api/preview_render",
            params={"include_zones": "true" if include_zones else "false"},
            timeout=60.0,
        )
        if save_to is not None and res.get("preview_url"):
            dest = Path(save_to)
            dest.parent.mkdir(parents=True, exist_ok=True)
            img_resp = self._request("GET", res["preview_url"], expect_json=False, timeout=30.0)
            dest.write_bytes(img_resp.content)
            res["saved_to"] = str(dest)
        return res

    def list_projects(self) -> List[Dict[str, Any]]:
        """List saved `.biotop.json` projects on the server."""
        return list(self._request("GET", "/api/projects", timeout=15.0).get("projects") or [])

    def save_project(self, name: Optional[str] = None, spec: Optional[SpecInput] = None) -> Dict[str, Any]:
        """Save the active (or provided) project to the server project library."""
        body: Dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if spec is not None:
            body["spec"] = self._serialize_spec(spec)
        return self._request("POST", "/api/projects/save", json_body=body or None, timeout=20.0)

    def open_project(self, project_id: str) -> Dict[str, Any]:
        """Open a previously saved project on the server."""
        return self._request("POST", f"/api/projects/{project_id}/open")

    def delete_project(self, project_id: str) -> Dict[str, Any]:
        """Delete a saved project from the server."""
        return self._request("DELETE", f"/api/projects/{project_id}", timeout=15.0)

    # ------------------------------------------------------------------
    # CAD Bridges, File Downloads & Server Control
    # ------------------------------------------------------------------
    def export_freecad(self, launch_gui: bool = False) -> Dict[str, Any]:
        """Build FreeCAD `.FCStd` + `.STEP` interfaces and optionally open FreeCAD GUI."""
        return self._request(
            "POST",
            "/api/open_freecad",
            params={"launch_gui": "true" if launch_gui else "false"},
        )

    def export_blender(self, launch_gui: bool = False) -> Dict[str, Any]:
        """Build Blender `.blend` studio scene and optionally open Blender GUI."""
        return self._request(
            "POST",
            "/api/open_blender",
            params={"launch_gui": "true" if launch_gui else "false"},
        )

    def download_bytes(self, fmt: str) -> bytes:
        """Download generated artifact bytes (`stl`, `obj`, `ply`, `step`, `blend`, `split_zip`)."""
        fmt_clean = fmt.strip().lower()
        resp = self._request("GET", f"/api/download/{fmt_clean}", expect_json=False)
        return resp.content

    def download_file(self, fmt: str, dest_path: Union[str, Path]) -> Path:
        """Download a generated artifact and save it to `dest_path`."""
        data = self.download_bytes(fmt)
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return dest

    def shutdown_server(self) -> Dict[str, Any]:
        """Request graceful server shutdown (`POST /api/server/shutdown`)."""
        return self._request("POST", "/api/server/shutdown", timeout=10.0)

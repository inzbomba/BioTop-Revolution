"""FastAPI backend for BioTop Studio with 4-Stage Engineering Pipeline & Bed Splitting."""

from __future__ import annotations
import asyncio
import base64
import contextvars
from datetime import datetime, timezone
import hashlib
import hmac
import html as html_lib
import io
import itertools
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import uuid
import zipfile
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from typing import Annotated, Any, Callable, Dict, Iterator, List, Literal, Optional, Tuple, Union
import httpx
import logging
import numpy as np
import trimesh
from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, BeforeValidator, Field, ValidationError, model_validator

from biotopo import __version__
from biotopo.hardware import detect_host_hardware, resolve_hardware_profile
from biotopo.ai.design_knowledge import CORE, get_cards, guess_lang, knowledge_block, knowledge_full, knowledge_index, look_block, process_text
from biotopo.ai.iterative_agent import DesignCancelledError, run_iterative_design, run_single_critic_evaluation
from biotopo.ai.media import (
    get_ffmpeg_binary,
    list_recent_references,
    process_uploaded_reference,
    resolve_reference_paths,
)
from biotopo.ai.param_assistant import (
    heuristic_turn,
    list_assistant_providers,
    load_designer_memory,
    parse_local_studio_command,
    poll_grok_turn,
    run_assistant_turn,
    sanitize_designer_memory,
    save_designer_memory,
    submit_grok_turn,
)
from biotopo.ai.auto_director import (
    _DIRECT_AUTO_KEYS,
    CHAT_IMAGE_STYLES,
    INSPIRATION_SEEDS,
    STRATEGY_CATALOG,
    analyze_prompt_auto_plan,
    apply_targeted_refinement,
    build_chat_image_prompt,
    compute_spec_diff,
    delete_recipe,
    list_recipes,
    save_recipe,
)
from biotopo.plan_forces import answer as forces_answer
from biotopo.plan_forces import asks_for_forces, counted, plan_forces, with_side_push
from biotopo.plan_forces import clean as clean_forces
from biotopo.plan_forces import wanted as wanted_forces
from biotopo.ai.router import PRIORITIES, SYSTEM_PROMPT, AIRouter, NotWithoutAI, apply_design_preferences, chosen_keys, clean_priorities, only_chosen, priorities_text
from biotopo.ai.validator import format_validation_feedback, validate_bionic_spec
from biotopo.bridges.blender_bridge import BlenderBridge
from biotopo.bridges.freecad_bridge import FreeCADBridge
from biotopo.engine.force_form import ForceFormError
from biotopo.engine.arch_statics import generate_arch_support_spec
from biotopo.engine.cancel import ComputationCancelled, cancel_scope, partial_scope, progress_scope
from biotopo.engine.bionic_advanced import (
    FenestrationPanel,
    beso_fenestration,
    render_plate_stress_map_local,
    render_plate_stress_map_top,
)
from biotopo.engine.bionic_sdf import generate_bionic_mesh
from biotopo.engine.formwork import export_organ_recipe_bundle
from biotopo.engine.genetic import breed_variants, run_genetic_topology_evolution
from biotopo.engine.geometry_audit import audit_geometry
from biotopo.formwork_materials import FILL_MATERIALS, REINFORCEMENTS, describe_effective_fem_material
from biotopo.engine.preview_renderer import render_multiview_sheet, render_single_highres_view, render_stage1_blueprint
from biotopo.engine.shell_formfinding import arch_opening, shell_spec, solve_shell_form
from biotopo.engine.tree_statics import (
    generate_equilibrium_tree_support_spec,
    generate_multilevel_tree_support_spec,
)
from biotopo.engine.topo_solver import (
    apply_effective_load_direction,
    build_fem_metrics,
    build_fem_preview_mesh,
    compute_fem_domain_bounds,
    run_fem_analysis_and_optimization,
)
from biotopo.engine.wolff_fields import (
    export_volumetric_field_npz,
    serialize_growth_frames_json,
    trace_wolff_streamlines,
)
from biotopo.engine.compute_backend import get_compute_profile
from biotopo.materials import COATING_BATHS, COATING_MATERIALS, GRAVITY_PRESETS, MATERIALS, get_material
from biotopo.models import BionicSpec, PRESETS, PRESET_CATEGORIES, rescale_spec_geometry
from biotopo import check_choice
from biotopo.force_amounts import fingerprint
from biotopo.engine.finish import left_alone
from biotopo.notices import attach, collect_notices, names as listed, notice, pl_num
from biotopo.own_settings import broken, flat, hold, off_size, stretched, size_of_model
from biotopo.print3d.analyzer import analyze_3d_printability
from biotopo.print3d.profiles import (
    PRINTER_PROFILES,
    calibrate_printer_profile,
    compute_wall_from_perimeters,
    delete_custom_printer_profile,
    get_printer_profile,
    list_all_printer_profiles,
    save_custom_printer_profile,
)
from biotopo.print3d.export_3mf import export_bionic_3mf
from biotopo.print3d.reality_bridge import (
    compute_reality_calibration,
    generate_calibration_coupons_mesh,
    resolve_active_reality_calibration,
)
from biotopo.print3d.site_split import JOINTS as SPLIT_JOINTS, SplitRefused
from biotopo.print3d.bone_core import Core
from biotopo.print3d.bone_parts import BoneJob
from biotopo.print3d.interlocking import load_field_data
from biotopo.print3d.splitter import analyze_bed_fit, check_external_split, hollow_whole, split_mesh_for_bed
from biotopo.release_info import (
    ALLOWED_UI_ENV_KEYS,
    bootstrap_runtime_env,
    get_env_file_path,
    get_runtime_version_info,
    mask_secret_value,
    save_env_keys,
)

logger = logging.getLogger(__name__)
REPO_ROOT = Path(__file__).resolve().parents[2]
bootstrap_runtime_env(REPO_ROOT)
_ENV_WORKSPACE = os.getenv("BIOTOPO_WORKSPACE_DIR", "").strip()
WORKSPACE_DIR = Path(_ENV_WORKSPACE).resolve() if _ENV_WORKSPACE else REPO_ROOT
OUTPUT_DIR = WORKSPACE_DIR / "workspace" / "outputs"
RENDERS_DIR = OUTPUT_DIR / "renders"
PROJECTS_DIR = OUTPUT_DIR / "projects"
VARIANTS_DIR = OUTPUT_DIR / "variants"
RECIPES_DIR = OUTPUT_DIR / "recipes"
REFERENCES_DIR = WORKSPACE_DIR / "workspace" / "ai_references"
STATIC_DIR = REPO_ROOT / "biotopo" / "web" / "static"
DOCS_DIR = REPO_ROOT / "docs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
RENDERS_DIR.mkdir(parents=True, exist_ok=True)
PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
VARIANTS_DIR.mkdir(parents=True, exist_ok=True)
RECIPES_DIR.mkdir(parents=True, exist_ok=True)
REFERENCES_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)

ai_router = AIRouter(WORKSPACE_DIR)
freecad_bridge = FreeCADBridge(WORKSPACE_DIR)
blender_bridge = BlenderBridge(WORKSPACE_DIR)
STATE_LOCK = threading.RLock()
PIPELINE_LOCK = threading.RLock()
PIPELINE_CANCEL_EVENT = threading.Event()
SKETCH_CANCEL_EVENT = threading.Event()                             # a sketch has its own: stopping a check does not touch it, and a check that starts does not forget it
PIPELINE_JOB_LOCK = threading.Lock()
PIPELINE_ACTIVE_JOB_ID: Optional[str] = None
JOBS_LOCK = threading.RLock()


class PipelineCancelledError(RuntimeError):
    """Raised when an active /api/pipeline/run job is cancelled via /api/pipeline/cancel."""


def _check_pipeline_cancel() -> None:
    if PIPELINE_CANCEL_EVENT.is_set():
        raise PipelineCancelledError("Przebieg /api/pipeline/run został anulowany.")


def _compute_result_flag(
    invalid_spec: bool,
    solver_meta: Optional[Dict[str, Any]],
    spec: Optional[BionicSpec],
) -> str:
    if invalid_spec:
        return "invalid_spec"
    sm = solver_meta or {}
    comps = sm.get("connected_components")
    allow_disc = bool(getattr(getattr(spec, "bionic", None), "allow_disconnected", False))
    fw = getattr(getattr(spec, "bionic", None), "formwork", None)
    if fw is not None and getattr(fw, "enabled", False) and getattr(fw, "mode", None) in ("removable_mold", "modular_mold"):
        allow_disc = True  # mould halves / segments are separate bodies by design
    if comps is not None and int(comps) > 1 and not allow_disc:
        return "disconnected"
    return "ok"
VARIANTS_LOCK = threading.RLock()
AI_JOBS: Dict[str, Dict[str, Any]] = {}
VARIANT_BATCHES: Dict[str, Dict[str, Any]] = {}
MAX_VARIANT_BATCHES_ON_DISK = 10


def _prune_old_variant_batches(
    max_keep: int = MAX_VARIANT_BATCHES_ON_DISK,
    keep_batch_id: Optional[str] = None,
) -> int:
    """Remove oldest `var_*` variant batch folders from VARIANTS_DIR beyond `max_keep`."""
    if not VARIANTS_DIR.is_dir():
        return 0
    keep_n = max(1, int(max_keep))
    dirs = [d for d in VARIANTS_DIR.iterdir() if d.is_dir() and d.name.startswith(("var_", "breed_"))]
    dirs.sort(key=lambda d: (d.stat().st_mtime_ns, d.name), reverse=True)
    kept_names = {d.name for d in dirs[:keep_n]}
    if keep_batch_id:
        kept_names.add(keep_batch_id)
    removed = 0
    for d in dirs:
        if d.name not in kept_names:
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    return removed
_REQUEST_CLIENT: contextvars.ContextVar[str] = contextvars.ContextVar("biotopo_request_client", default="")
_REQUEST_TOOL: contextvars.ContextVar[str] = contextvars.ContextVar("biotopo_request_tool", default="")

def _build_startup_spec() -> Tuple[BionicSpec, str, int]:
    """Build lightweight startup preset copy so cold boot works fast on laptops & 8 GB RAM hosts."""
    preset_id = os.getenv("BIOTOPO_STARTUP_PRESET", "femur_cantilever").strip()
    if preset_id not in PRESETS:
        preset_id = "femur_cantilever" if "femur_cantilever" in PRESETS else next(iter(PRESETS.keys()))
    spec = PRESETS[preset_id].model_copy(deep=True)
    startup_prof = os.getenv("BIOTOPO_STARTUP_PROFILE", "local_fast").strip()
    if startup_prof not in ("auto", "local_fast", "local_rtx3060", "high_end_workstation"):
        startup_prof = "local_fast"
    startup_qual = os.getenv("BIOTOPO_STARTUP_QUALITY", "draft").strip()
    if startup_qual not in ("draft", "standard", "high", "ultra"):
        startup_qual = "draft"
    spec.bionic.hardware_profile = startup_prof  # type: ignore[assignment]
    spec.bionic.mesh_quality = startup_qual  # type: ignore[assignment]
    spec.optimizer.max_iterations = min(int(spec.optimizer.max_iterations), 16)
    raw_stage = os.getenv("BIOTOPO_STARTUP_STAGE", "4").strip()
    try:
        target_stage = max(1, min(4, int(raw_stage)))
    except ValueError:
        target_stage = 4
    return spec, f"preset:{preset_id}", target_stage


_INITIAL_SPEC, _INITIAL_PROVIDER, _INITIAL_STAGE = _build_startup_spec()

# Active studio state in memory across all 4 stages
STATE: Dict[str, Any] = {
    "current_spec": _INITIAL_SPEC,
    "state_version": 0,
    "active_stage": _INITIAL_STAGE,
    "stage_status": {
        "layout": "pending",
        "fem": "pending",
        "mesh": "pending",
        "print_prep": "pending",
    },
    "stage_timings": {},
    "cached_fem": None,  # {"fem_res": FEMResult, "dims": (fnx, fny, fnz), "key": str}
    "mesh_key": None,
    "ai_loads": None,  # loads as an AI wrote them (`force_amounts.fingerprint`): only those the program may set to the list of forces by itself
    "latest_mesh": None,
    "solver_meta": {},
    "print_report": {},
    "bed_fit": None,
    "split_report": None,
    "last_provider": _INITIAL_PROVIDER,
    "active_project_id": None,
    "active_project_name": None,
    "ai_warning": None,
    "ai_fallback": False,
    "last_validation": None,
    "stl_url": None,
    "stress_ply_url": None,
    "fem_preview_url": None,
    "preview_render_url": None,
    "preview_render_path": None,
    "ai_last_history": [],
    "cad_files": {},
    "blender_files": {},
    "activity_version": 0,
    "active_operation": None,
    "activity_log": [],
    "mcp_last_seen_epoch": None,
    "mcp_last_seen_at": None,
    "mcp_last_tool": None,
    "mcp_call_count": 0,
    "version_history": [],
    "current_version_id": None,
    "last_auto_plan": None,
    "generation_stages": [],
}


def _source_from_provider_label(label: Optional[str]) -> str:
    low = (label or "").lower()
    if "antigravity" in low:
        return "antigravity_mcp"
    if "openclaw" in low:
        return "openclaw"
    if "exchange" in low:
        return "ai_exchange"
    if "preset:" in low:
        return "preset"
    return "studio"


def _record_activity(
    msg: str,
    state: str = "info",
    source: str = "studio",
    set_active: Optional[bool] = None,
    message_en: Optional[str] = None,
) -> None:
    """Thread-safe live activity logger exposed to UI via /api/version, /api/activity & /api/state."""
    req_client = _REQUEST_CLIENT.get()
    if req_client == "antigravity_mcp":
        source = "antigravity_mcp"
        if "antigravity" not in msg.lower():
            msg = f"🤖 Antigravity: {msg}"
        if message_en and "antigravity" not in message_en.lower():
            message_en = f"🤖 Antigravity: {message_en}"
    elif req_client and source == "studio":
        source = req_client
    ts = time.strftime("%H:%M:%S")
    with STATE_LOCK:
        next_ver = int(STATE.get("activity_version") or 0) + 1
        STATE["activity_version"] = next_ver
        log: List[Dict[str, Any]] = list(STATE.get("activity_log") or [])
        if log and log[0].get("msg") == msg and log[0].get("state") == state:
            updated = {**log[0], "ts": ts, "id": next_ver}
            if message_en:
                updated["message_en"] = message_en
            log[0] = updated
        else:
            entry: Dict[str, Any] = {"id": next_ver, "ts": ts, "msg": msg, "state": state, "source": source}
            if message_en:
                entry["message_en"] = message_en
            log.insert(0, entry)
            if len(log) > 40:
                log = log[:40]
        STATE["activity_log"] = log
        if set_active is True or (set_active is None and state == "running"):
            op_obj: Dict[str, Any] = {"source": source, "msg": msg, "started_at": ts}
            if message_en:
                op_obj["message_en"] = message_en
            STATE["active_operation"] = op_obj
        elif set_active is False or (set_active is None and state in ("ready", "error", "cancelled")):
            STATE["active_operation"] = None


def _pace() -> Dict[str, float]:
    """Seconds that the steps of a build took on this computer lately; {} when nothing has been built yet."""
    try:
        raw = json.loads((OUTPUT_DIR / "pace.json").read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in raw.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def _keep_pace(step: str, seconds: float) -> None:
    now = _pace()
    now[step] = round(0.5 * (now.get(step, seconds) + seconds), 1)
    try:
        (OUTPUT_DIR / "pace.json").write_text(json.dumps(now), encoding="utf-8")
    except OSError:                                                  # only the forecast is missing then
        logger.info("The pace of the steps was not stored")


@contextmanager
def _doing(step: str, pl: str, en: str) -> Iterator[None]:
    """What the program does right now (`step`: ai, forces, form), for a screen that asks; gone when it ends, also with an error."""
    op = {"source": "steps", "step": step, "msg": pl, "message_en": en, "started_at": time.strftime("%H:%M:%S")}

    def show(what: Optional[Dict[str, Any]]) -> None:
        STATE["active_operation"], STATE["activity_version"] = what, int(STATE.get("activity_version") or 0) + 1

    with STATE_LOCK:
        before = STATE.get("active_operation")
        show(op)
    t0 = time.monotonic()
    try:
        yield
        _keep_pace(step, time.monotonic() - t0)
    finally:
        with STATE_LOCK:
            if STATE.get("active_operation") is op:
                show(before)


def _is_antigravity_direct_launch_available() -> bool:
    return bool(os.getenv("ANTIGRAVITY_LS_ADDRESS", "").strip() and os.getenv("ANTIGRAVITY_CSRF_TOKEN", "").strip())


def _get_mcp_status_snapshot() -> Dict[str, Any]:
    with STATE_LOCK:
        last_ep = STATE.get("mcp_last_seen_epoch")
        last_at = STATE.get("mcp_last_seen_at")
        last_tool = STATE.get("mcp_last_tool")
        call_count = int(STATE.get("mcp_call_count") or 0)
    ago_s = int(max(0, time.time() - float(last_ep))) if last_ep is not None else None
    return {
        "connected": last_ep is not None,
        "recently_active": bool(ago_s is not None and ago_s <= 300),
        "last_seen_epoch": last_ep,
        "last_seen_at": last_at,
        "last_seen_ago_s": ago_s,
        "last_tool": last_tool,
        "call_count": call_count,
        "direct_launch_available": _is_antigravity_direct_launch_available(),
    }


def _summarize_inbox_tasks() -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    try:
        pt = ai_router.get_pending_task()
    except Exception:
        return None, None
    if not isinstance(pt, dict):
        return None, None
    raw_prompt = str(pt.get("prompt") or "").strip()
    short_prompt = (raw_prompt[:137] + "...") if len(raw_prompt) > 140 else raw_prompt
    st_val = pt.get("status")
    if st_val in ("pending", "in_progress"):
        return {
            "task_id": pt.get("task_id"),
            "status": st_val,
            "task_type": pt.get("task_type") or "design",
            "refine": bool(pt.get("refine")),
            "prompt": short_prompt,
            "target_model": pt.get("target_model"),
            "effort": pt.get("effort"),
            "max_iterations": pt.get("max_iterations"),
            "created_at": pt.get("created_at"),
            "created_epoch": pt.get("created_epoch"),
            "claimed_at": pt.get("claimed_at"),
            "claimed_epoch": pt.get("claimed_epoch"),
            "reference_count": int(
                pt.get("reference_count")
                if pt.get("reference_count") is not None
                else len(pt.get("reference_images") or [])
            ),
            "inbox_file": "workspace/ai_inbox/active_task.json",
        }, None
    if st_val in ("completed", "cancelled", "failed"):
        return None, {
            "task_id": pt.get("task_id"),
            "status": st_val,
            "refine": bool(pt.get("refine")),
            "prompt": short_prompt,
            "completed_at": pt.get("completed_at"),
            "completed_epoch": pt.get("completed_epoch"),
            "completion_notes": str(pt.get("completion_notes") or "").strip(),
            "completed_by": pt.get("completed_by") or pt.get("claimed_by") or "Antigravity",
        }
    return None, None


def _get_active_ai_job_snapshot() -> Optional[Dict[str, Any]]:
    with JOBS_LOCK:
        for job in reversed(list(AI_JOBS.values())):
            if job.get("status") in ("running", "awaiting_antigravity"):
                return _snapshot_job(job)
    return None


def _fem_cache_key(spec: BionicSpec) -> str:
    """Stable hash of parameters that affect Stage 2 two-scale 3D Hex8 FEM physics."""
    design_scope = str(getattr(spec.bionic, "design_scope", "conceptual") or "conceptual")
    payload = {
        "bbox": spec.bounding_box_mm,
        "bbox_min": spec.bounding_box_min_mm,
        "bbox_center": spec.bounding_box_center_mm,
        "zones": [z.model_dump() for z in spec.zones],
        "strokes": [st.model_dump() for st in spec.strokes],
        "material": spec.material,
        "loads": spec.loads.model_dump(exclude={"founded"}),
        # final-body check options and the word about a foundation do not change the optimisation itself (only the post-mesh check)
        "optimizer": spec.optimizer.model_dump(exclude={"final_check", "final_check_by_user", "sf_source"}),
        "engine": str(getattr(spec, "engine", "classic") or "classic"),
        "archetype": spec.bionic.archetype,
        "bio_pattern": spec.bionic.bio_pattern,
        "bio_patterns_mix": list(getattr(spec.bionic, "bio_patterns_mix", []) or []),
        "construction_mode": getattr(spec.bionic, "construction_mode", "solid_shell"),
        "construction_modes_mix": list(getattr(spec.bionic, "construction_modes_mix", []) or []),
        "spatial_freedom": round(float(getattr(spec.bionic, "spatial_freedom", 0.0)), 3),
        "porosity": round(float(spec.bionic.trabecular_porosity), 3),
        "hw": resolve_hardware_profile(spec.bionic.hardware_profile),
        "mesh_quality": str(getattr(spec.bionic, "mesh_quality", "high") or "high"),
        "internal_core_mode": str(getattr(spec.bionic, "internal_core_mode", "auto") or "auto"),
        "design_scope": design_scope,
        "vf": round(float(spec.bionic.volume_fraction), 3),
        "organic_blend_radius": round(float(spec.bionic.organic_blend_radius), 3),
        "hollow_wall_mm": round(float(getattr(spec.bionic, "hollow_wall_mm", 0.0)), 3),
        "cortical_shell_mm": round(float(spec.bionic.cortical_shell_mm), 3),
        "simp_iterations": int(spec.bionic.simp_iterations),
    }
    if getattr(spec.bionic, "material_purpose", None) is not None:
        payload["material_purpose"] = round(float(spec.bionic.material_purpose), 3)
    if design_scope == "print_3d":
        rc_cal = resolve_active_reality_calibration(spec, WORKSPACE_DIR / "workspace")
        payload["cal_strength"] = round(float(rc_cal.get("measured_strength_factor", 1.0)), 3)
    fw = getattr(spec.bionic, "formwork", None)
    if fw is not None and fw.enabled and fw.use_composite_in_fem:
        payload["formwork_fem"] = {
            "enabled": True,
            "mode": fw.mode,
            "fill_material": fw.fill_material,
            "reinforcement": fw.reinforcement,
            "reinforcement_pct": round(float(fw.reinforcement_pct), 2),
            "print_material": spec.print_material if fw.mode == "stay_in_place" else "",
        }
    else:
        core_fill = str(getattr(spec.bionic, "core_fill_material", "same") or "same").strip().lower()
        if core_fill not in ("", "same", "none"):
            payload["composite_core_fem"] = {
                "core_fill_material": core_fill,
                "foam_fiber_reinforcement": round(float(getattr(spec.bionic, "foam_fiber_reinforcement", 0.0) or 0.0), 3),
                "internal_core_expansion": round(float(getattr(spec.bionic, "internal_core_expansion", 0.0) or 0.0), 3),
                "internal_core_mode": str(getattr(spec.bionic, "internal_core_mode", "auto") or "auto"),
            }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()


# what the check of an imported body depends on: (group, words PL, words EN). Printer, scope and generator settings do not touch it
_CHECK_GROUPS = (
    ("body", "bryła", "the body"),
    ("supports", "podpory", "the supports"),
    ("loads", "obciążenia", "the loads"),
    ("material", "materiał", "the material"),
    ("options", "wymagany zapas albo ustawienia kontroli", "the required reserve or the settings of the check"),
)


def _body_check_inputs(spec: BionicSpec) -> Dict[str, Any]:
    """Everything `run_final_check` reads for an imported body, by the groups of `_CHECK_GROUPS`."""
    b, o = spec.bionic, spec.optimizer
    fw = getattr(b, "formwork", None)
    zones = [z.model_dump() for z in spec.zones]
    return {
        "body": spec.external_body.body_id if spec.external_body is not None else None,
        "supports": [z for z in zones if z.get("role") != "load"],
        "loads": [[z for z in zones if z.get("role") == "load"], spec.loads.model_dump()],
        "material": [spec.material, fw.model_dump() if fw is not None and fw.enabled else None]
        + [getattr(b, k, None) for k in ("core_fill_material", "foam_fiber_reinforcement", "internal_core_mode")],
        "options": [str(getattr(spec, "engine", "classic") or "classic"), float(o.target_safety_factor), getattr(o, "final_check_solver", "auto"), [st.model_dump() for st in spec.strokes]],
    }


def _has_verdict(sm: Optional[Dict[str, Any]]) -> bool:
    verdict = (((sm or {}).get("final_check") or {}).get("verdict") or {})
    return bool(verdict) and verdict.get("status") != "error"


_CHECK_RESULTS = ("final_check", "verdict", "strength_target_met", "stress_view", "safety_factor", "safety_factor_coarse", "sf_source", "sf_source_requested")


def _drop_check_locked() -> None:
    """The result of the check belongs to one body under one set of loads; when either changes, it must not stay (caller holds STATE_LOCK)."""
    STATE["stress_ply_url"] = STATE["check_lines"] = None
    STATE["solver_meta"] = {k: v for k, v in (STATE.get("solver_meta") or {}).items() if k not in _CHECK_RESULTS}


def _say_check_is_old(changed: Tuple[str, str]) -> None:
    """The log keeps the last verdict; when the program drops it, the log has to say so."""
    _record_activity(
        f"⚠️ Poprzedni wynik kontroli już nie obowiązuje ({changed[0]}). Sprawdź bryłę od nowa.", state="ready", source="ui",
        message_en=f"⚠️ The previous result of the check no longer applies ({changed[1]}). Check the body again.")


def _mesh_cache_key(spec: BionicSpec) -> str:
    """Stable hash of parameters that affect Stage 3 mesh (excludes printer bed/profile)."""
    bionic_data = spec.bionic.model_dump()
    bionic_data["hardware_profile"] = resolve_hardware_profile(spec.bionic.hardware_profile)
    bionic_data.pop("printer_profile", None)
    bionic_data.pop("printer_bed_mm", None)
    payload = {
        "fem_key": _fem_cache_key(spec),
        "bionic": bionic_data,
        "print_material": spec.print_material,
        "final_check": [getattr(spec.optimizer, "final_check", "off"), getattr(spec.optimizer, "sf_source", "coarse")],
    }
    if spec.external_body is not None:
        payload["external_body"] = spec.external_body.body_id
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()


def _is_dfam_enforced(spec: BionicSpec) -> bool:
    design_scope = str(getattr(spec.bionic, "design_scope", "conceptual") or "conceptual")
    fw_enabled = bool(getattr(getattr(spec.bionic, "formwork", None), "enabled", False))
    return (design_scope == "print_3d") or fw_enabled


def _apply_conceptual_bed_fit(spec: BionicSpec, bed_fit: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(bed_fit)
    enforced = _is_dfam_enforced(spec)
    out["conceptual_unconstrained"] = not enforced
    out["bed_limit_enforced"] = enforced
    return out


def _is_removable_mold_active(spec: BionicSpec) -> bool:
    fw = getattr(spec.bionic, "formwork", None)
    return bool(fw and getattr(fw, "enabled", False) and getattr(fw, "mode", None) == "removable_mold")


def _has_formwork_zip(spec: BionicSpec) -> bool:
    fw = getattr(spec.bionic, "formwork", None)
    return bool(fw and getattr(fw, "enabled", False) and getattr(fw, "mode", None) in ("removable_mold", "open_top"))


def _is_modular_mold_active(spec: BionicSpec) -> bool:
    fw = getattr(spec.bionic, "formwork", None)
    return bool(fw and getattr(fw, "enabled", False) and getattr(fw, "mode", None) == "modular_mold")


def _cleanup_stale_modular_mold_zip() -> None:
    mm_zip = OUTPUT_DIR / "modular_mold_bundle.zip"
    mm_dir = OUTPUT_DIR / "modular_mold_parts"
    try:
        if mm_zip.is_file():
            mm_zip.unlink()
    except OSError:
        pass
    try:
        if mm_dir.is_dir():
            shutil.rmtree(mm_dir, ignore_errors=True)
    except OSError:
        pass


def _cleanup_stale_formwork_zip() -> None:
    fw_zip = OUTPUT_DIR / "formwork_mold.zip"
    try:
        if fw_zip.is_file():
            fw_zip.unlink()
    except OSError:
        pass
    _cleanup_stale_modular_mold_zip()


def _cleanup_stale_tensegrity_zip() -> None:
    t_zip = OUTPUT_DIR / "tensegrity_dual_material.zip"
    try:
        if t_zip.is_file():
            t_zip.unlink()
    except OSError:
        pass


def _formwork_zip_download_url(spec: BionicSpec, solver_meta: Optional[Dict[str, Any]] = None) -> Optional[str]:
    fwr = (solver_meta or {}).get("formwork_report")
    if _is_modular_mold_active(spec):
        zip_ready = bool(isinstance(fwr, dict) and fwr.get("mold_zip_available")) or (
            OUTPUT_DIR / "modular_mold_bundle.zip"
        ).is_file()
        return "/api/download/modular_mold_zip" if zip_ready else None
    if not _has_formwork_zip(spec):
        return None
    zip_ready = bool(isinstance(fwr, dict) and fwr.get("mold_zip_available")) or (OUTPUT_DIR / "formwork_mold.zip").is_file()
    return "/api/download/formwork_zip" if zip_ready else None


def _encode_numpy_b64(obj: Any) -> Any:
    """Recursively encode NumPy arrays as JSON-safe {dtype, shape, b64} objects (D10 contract)."""
    if isinstance(obj, np.ndarray):
        arr = np.ascontiguousarray(obj)
        return {
            "dtype": str(arr.dtype),
            "shape": list(arr.shape),
            "b64": base64.b64encode(arr.tobytes()).decode("ascii"),
        }
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, dict):
        return {str(k): _encode_numpy_b64(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_encode_numpy_b64(v) for v in obj]
    if hasattr(obj, "vertices") and hasattr(obj, "faces"):
        return {"type": "mesh", "vertices": int(len(obj.vertices)), "faces": int(len(obj.faces))}
    return obj


def _resolve_membrane_zones(spec: BionicSpec, names: Optional[List[str]]) -> Optional[List[Any]]:
    zones = list(getattr(spec, "zones", []) or [])
    if names:
        wanted = {str(n).strip().lower() for n in names if str(n).strip()}
        matched = [z for z in zones if str(getattr(z, "name", "")).strip().lower() in wanted]
        return matched or None
    mem = [z for z in zones if getattr(z, "role", None) == "membrane"]
    return mem or None


def _quick_bbox_bed_fit(spec: BionicSpec) -> Dict[str, Any]:
    import math

    bx, by, bz = [float(v) for v in spec.bounding_box_mm]
    bed_x, bed_y, bed_z = [float(b) for b in spec.bionic.printer_bed_mm]
    if bx <= bed_x and by <= bed_y and bz <= bed_z:
        return _apply_conceptual_bed_fit(
            spec,
            {
                "fits_on_bed": True,
                "recommended_rotation_z_deg": 0.0,
                "rotated_extents_mm": [round(bx, 1), round(by, 1), round(bz, 1)],
                "part_extents_mm": [round(bx, 1), round(by, 1), round(bz, 1)],
                "bed_mm": [round(bed_x, 1), round(bed_y, 1), round(bed_z, 1)],
                "overflow_axes": [],
                "estimated_from_bbox": True,
            },
        )

    z_ok = bz <= bed_z + 1e-6
    best_xy_ok = False
    best_angle = 0.0
    best_ext = [round(bx, 1), round(by, 1), round(bz, 1)]
    if z_ok:
        for deg in list(range(0, 90)) + [90]:
            rad = math.radians(deg)
            c, s = abs(math.cos(rad)), abs(math.sin(rad))
            rx = bx * c + by * s
            ry = bx * s + by * c
            if rx <= bed_x - 1.0 and ry <= bed_y - 1.0:
                best_xy_ok = True
                best_angle = float(deg)
                best_ext = [round(rx, 1), round(ry, 1), round(bz, 1)]
                break

    overflow: List[str] = []
    if not best_xy_ok:
        if bx > bed_x:
            overflow.append("X")
        if by > bed_y:
            overflow.append("Y")
    if not z_ok:
        overflow.append("Z")
    return _apply_conceptual_bed_fit(
        spec,
        {
            "fits_on_bed": best_xy_ok and z_ok,
            "recommended_rotation_z_deg": best_angle,
            "rotated_extents_mm": best_ext,
            "part_extents_mm": [round(bx, 1), round(by, 1), round(bz, 1)],
            "bed_mm": [round(bed_x, 1), round(bed_y, 1), round(bed_z, 1)],
            "overflow_axes": overflow,
            "estimated_from_bbox": True,
        },
    )


def _invalidate_for_spec(spec: BionicSpec) -> None:
    """Update current_spec and precisely mark downstream stages stale based on FEM & Mesh hashes."""
    _own_body_facts(spec)
    val = validate_bionic_spec(spec)
    val["formatted"] = format_validation_feedback(val)
    with STATE_LOCK:
        prev_spec = STATE.get("current_spec")
        STATE["current_spec"] = spec
        STATE["last_validation"] = val
        STATE["stage_status"]["layout"] = "ready"
        if spec.external_body is not None:
            # the shape is given: new zones, loads or material never rebuild it, they only make the last check outdated
            here = STATE.get("latest_mesh") is not None and STATE.get("external_body_id") == spec.external_body.body_id
            STATE["cached_fem"] = None
            if not here:                                             # another body: nothing of the previous one may stay, even if this one fails to open
                STATE["split_report"] = STATE["latest_mesh"] = STATE["external_body_id"] = STATE["stl_url"] = STATE["bed_fit"] = None
                STATE["stress_ply_url"] = STATE["check_lines"] = None
                STATE["solver_meta"] = {}
            STATE["stage_status"]["fem"] = "ready"
            STATE["stage_status"]["mesh"] = "ready" if here else "pending"
            STATE["stage_status"]["print_prep"] = "stale" if STATE["print_report"] else "pending"
            was, now = (None if prev_spec is None else _body_check_inputs(prev_spec)), _body_check_inputs(spec)
            if here and was != now:
                if _has_verdict(STATE.get("solver_meta")):
                    differ = [g for g in _CHECK_GROUPS if was is None or was[g[0]] != now[g[0]]]
                    _say_check_is_old(("zmiana: " + ", ".join(g[1] for g in differ), "changed: " + ", ".join(g[2] for g in differ)))
                _drop_check_locked()
                for row in (STATE.get("split_report") or {}).get("parts") or []:
                    row.pop("stress_url", None)
            if here:                                                 # material and printer may have changed, the shape did not
                mat, sm = MATERIALS.get(spec.material), STATE.get("solver_meta") or {}
                if mat and sm.get("volume_cm3") is not None:
                    sm["mass_kg"] = round(float(sm["volume_cm3"]) * 1e-6 * mat.density_kg_m3, 4)
                STATE["bed_fit"] = _apply_conceptual_bed_fit(spec, analyze_bed_fit(STATE["latest_mesh"], spec.bionic.printer_bed_mm))
            return
        STATE["external_body_id"] = None
        new_fem_key = _fem_cache_key(spec)
        new_mesh_key = _mesh_cache_key(spec)
        cached = STATE.get("cached_fem")
        fem_valid = cached is not None and cached.get("key") == new_fem_key
        mesh_valid = (
            fem_valid
            and STATE.get("latest_mesh") is not None
            and STATE.get("mesh_key") == new_mesh_key
        )
        if not mesh_valid and _has_verdict(STATE.get("solver_meta")):        # the body on the screen is of the project before the change, and so is its result
            if not _final_check_wanted(spec):
                _say_check_is_old(("projekt się zmienił", "the project has changed"))
            _drop_check_locked()
        if not fem_valid:
            STATE["cached_fem"] = None
            STATE["mesh_key"] = None
            STATE["split_report"] = None
            STATE["stage_status"]["fem"] = "pending" if cached is None else "stale"
            STATE["stage_status"]["mesh"] = "pending" if STATE["latest_mesh"] is None else "stale"
            STATE["stage_status"]["print_prep"] = "pending" if not STATE["print_report"] else "stale"
        elif not mesh_valid:
            STATE["split_report"] = None
            STATE["stage_status"]["fem"] = "ready"
            STATE["stage_status"]["mesh"] = "stale" if STATE["latest_mesh"] is not None else "pending"
            STATE["stage_status"]["print_prep"] = "stale" if STATE["print_report"] else "pending"
        else:
            # Only printer bed / profile changed -> keep Stage 2 & Stage 3 valid
            STATE["split_report"] = None
            STATE["stage_status"]["fem"] = "ready"
            STATE["stage_status"]["mesh"] = "ready"
            STATE["stage_status"]["print_prep"] = "stale" if STATE["print_report"] else "pending"


def _run_stage1_layout(
    spec: BionicSpec,
    provider_label: Optional[str] = None,
    ai_warning: Optional[str] = None,
    force_reset: bool = False,
    same_project: bool = False,
) -> Dict[str, Any]:
    """Etap 1: Instant layout, dimensions & boundary conditions blueprint."""
    with PIPELINE_LOCK:
        _own_body_facts(spec)
        t0 = time.perf_counter()
        val = validate_bionic_spec(spec)
        val["formatted"] = format_validation_feedback(val)
        with STATE_LOCK:
            if not same_project and (force_reset or STATE["current_spec"].project_name != spec.project_name):
                STATE["project_epoch"] = STATE.get("project_epoch", 0) + 1
                STATE["active_project_id"] = STATE["active_project_name"] = None      # a new thing is not the saved project that was open: “save” would write it over that one
            STATE["current_spec"] = spec
            STATE["last_validation"] = val
            if provider_label is not None:
                STATE["last_provider"] = provider_label
            STATE["ai_warning"] = ai_warning
            STATE["ai_fallback"] = bool(provider_label and "-> Syntezator" in str(provider_label))

            if force_reset:
                STATE["cached_fem"] = None
                STATE["mesh_key"] = None
                STATE["latest_mesh"] = None
                STATE["external_body_id"] = None
                STATE["solver_meta"] = {}
                STATE["print_report"] = {}
                STATE["split_report"] = None
                STATE["stl_url"] = None
                STATE["stress_ply_url"] = None
                STATE["fem_preview_url"] = None
                STATE["stage_timings"] = {}
                STATE["preview_render_url"] = None
                STATE["preview_render_path"] = None
                STATE["ai_last_history"] = []
                STATE["cad_files"] = {}
                STATE["blender_files"] = {}
                STATE["stage_status"] = {"layout": "ready", "fem": "pending", "mesh": "pending", "print_prep": "pending"}
                _cleanup_stale_formwork_zip()
                _cleanup_stale_tensegrity_zip()
            else:
                _invalidate_for_spec(spec)
                if STATE["stage_status"]["fem"] != "ready":
                    STATE["split_report"] = None

            STATE["bed_fit"] = _quick_bbox_bed_fit(spec)
            STATE["active_stage"] = 1
            STATE["stage_timings"]["layout"] = round(time.perf_counter() - t0, 3)
            STATE["state_version"] += 1
        return _state_response()


def _run_stage2_fem(spec: Optional[BionicSpec] = None) -> Dict[str, Any]:
    """Etap 2: 3D Hex8 FEM physics & topology density optimization + stress voxel preview."""
    with PIPELINE_LOCK:
        if spec is not None:
            _invalidate_for_spec(spec)
        with STATE_LOCK:
            active_spec: BionicSpec = STATE["current_spec"]
            prev_cached = STATE.get("cached_fem")
        if active_spec.external_body is not None:                    # nothing to optimise: the notice `external_body` says so
            with STATE_LOCK:
                STATE["stage_status"]["fem"] = "ready"
                STATE["state_version"] += 1
            return _state_response()
        warm_x3d = None
        if isinstance(prev_cached, dict) and prev_cached.get("bbox") == tuple(active_spec.bounding_box_mm):
            prev_fr = prev_cached.get("fem_res")
            prev_df = getattr(prev_fr, "density_field", None)
            if isinstance(prev_df, np.ndarray) and prev_df.ndim == 3 and prev_df.size > 0:
                warm_x3d = prev_df
        t0 = time.perf_counter()

        with PIPELINE_JOB_LOCK:
            standalone_fem = PIPELINE_ACTIVE_JOB_ID is None
        if standalone_fem:
            PIPELINE_CANCEL_EVENT.clear()
        try:
            fem_res, dims = run_fem_analysis_and_optimization(
                active_spec, _initial_x_3d=warm_x3d, cancel_event=PIPELINE_CANCEL_EVENT
            )
        except Exception as exc:
            if warm_x3d is not None and not PIPELINE_CANCEL_EVENT.is_set() and "anulowane" not in str(exc).lower():
                fem_res, dims = run_fem_analysis_and_optimization(
                    active_spec, cancel_event=PIPELINE_CANCEL_EVENT
                )
            elif PIPELINE_CANCEL_EVENT.is_set() and "anulowane" in str(exc).lower():
                raise PipelineCancelledError(str(exc)) from exc
            else:
                raise
        finally:
            if standalone_fem:
                PIPELINE_CANCEL_EVENT.clear()
        fem_metrics = build_fem_metrics(active_spec, fem_res, *dims)

        preview_mesh = build_fem_preview_mesh(fem_res, *dims, active_spec)
        fem_ply_path = OUTPUT_DIR / "latest_fem_preview.ply"
        preview_mesh.export(str(fem_ply_path))
        ts = f"{time.monotonic():.2f}_{id(fem_res)}"

        with STATE_LOCK:
            STATE["cached_fem"] = {
                "fem_res": fem_res,
                "dims": dims,
                "bbox": tuple(active_spec.bounding_box_mm),
                "key": _fem_cache_key(active_spec),
            }
            STATE["mesh_key"] = None
            STATE["latest_mesh"] = None
            STATE["stl_url"] = None
            STATE["stress_ply_url"] = None
            STATE["print_report"] = {}
            STATE["split_report"] = None
            STATE["cad_files"] = {}
            STATE["blender_files"] = {}
            _cleanup_stale_formwork_zip()
            STATE["fem_preview_url"] = f"/outputs/latest_fem_preview.ply?t={ts}"
            if _has_verdict(STATE.get("solver_meta")) and not _final_check_wanted(active_spec):
                _say_check_is_old(("kształt policzono na nowo", "the shape was computed again"))
            STATE["solver_meta"] = dict(fem_metrics)
            STATE["stage_status"]["layout"] = "ready"
            STATE["stage_status"]["fem"] = "ready"
            STATE["stage_status"]["mesh"] = "pending"
            STATE["stage_status"]["print_prep"] = "pending"
            STATE["active_stage"] = 2
            STATE["stage_timings"]["fem"] = round(time.perf_counter() - t0, 2)
            STATE["state_version"] += 1
        return _state_response()


def _run_stage3_mesh(spec: Optional[BionicSpec] = None, check: bool = True) -> Dict[str, Any]:
    """Etap 3: High-Resolution Tight-AABB SDF + Taubin Fairing + manifold3d B-Rep CAD Booleans. `check=False`: the caller runs the check itself."""
    with PIPELINE_LOCK:
        if spec is not None:
            _invalidate_for_spec(spec)
        with STATE_LOCK:
            active_spec: BionicSpec = STATE["current_spec"]
            cache_key = _fem_cache_key(active_spec)
            cached = STATE.get("cached_fem")
        if active_spec.external_body is not None:
            return _show_external_body(active_spec)

        if cached is None or cached.get("key") != cache_key:
            _run_stage2_fem(active_spec)
            with STATE_LOCK:
                cached = STATE["cached_fem"]

        t0 = time.perf_counter()
        if not _has_formwork_zip(active_spec) and not _is_modular_mold_active(active_spec):
            _cleanup_stale_formwork_zip()
        elif not _is_modular_mold_active(active_spec):
            _cleanup_stale_modular_mold_zip()
        elif not _has_formwork_zip(active_spec):
            fw_zip = OUTPUT_DIR / "formwork_mold.zip"
            try:
                if fw_zip.is_file():
                    fw_zip.unlink()
            except OSError:
                pass
        fem_tuple = (cached["fem_res"], *cached["dims"])
        with PIPELINE_JOB_LOCK:
            standalone_mesh = PIPELINE_ACTIVE_JOB_ID is None
        if standalone_mesh:
            PIPELINE_CANCEL_EVENT.clear()
        try:
            with cancel_scope(PIPELINE_CANCEL_EVENT):
                mesh, solver_meta = generate_bionic_mesh(active_spec, OUTPUT_DIR, cached_fem=fem_tuple)
        except ComputationCancelled as exc:
            raise PipelineCancelledError(str(exc)) from exc
        finally:
            if standalone_mesh:
                PIPELINE_CANCEL_EVENT.clear()

        ts = f"{time.monotonic():.2f}_{id(mesh)}"
        bed_fit = _apply_conceptual_bed_fit(active_spec, analyze_bed_fit(mesh, active_spec.bionic.printer_bed_mm))
        with STATE_LOCK:
            STATE["latest_mesh"] = mesh
            STATE["external_body_id"] = None
            STATE["mesh_key"] = _mesh_cache_key(active_spec)
            STATE["precast_notices"] = None
            if _has_verdict(STATE.get("solver_meta")) and not _final_check_wanted(active_spec):
                _say_check_is_old(("bryłę zbudowano na nowo", "the body was built again"))
            STATE["solver_meta"] = solver_meta
            STATE["stl_url"] = f"/outputs/latest_bionic.stl?t={ts}"
            STATE["stress_ply_url"] = f"/outputs/latest_stress.ply?t={ts}"
            STATE["bed_fit"] = bed_fit
            STATE["split_report"] = None
            STATE["stage_status"]["layout"] = "ready"
            STATE["stage_status"]["fem"] = "ready"
            STATE["stage_status"]["mesh"] = "ready"
            STATE["stage_status"]["print_prep"] = "stale" if STATE["print_report"] else "pending"
            STATE["active_stage"] = 3
            STATE["stage_timings"]["mesh"] = round(time.perf_counter() - t0, 2)
            STATE["state_version"] += 1
        if check and _final_check_wanted(active_spec):
            _check_built_body(active_spec, mesh)
        return _state_response()


def _check_built_body(spec: BionicSpec, mesh: Any) -> None:
    """The check right after a body is built (caller holds PIPELINE_LOCK); a failed check never takes the body away."""
    t0 = time.monotonic()
    try:
        _run_final_check_locked(spec, mesh, as_listed=STATE.get("ai_loads") == fingerprint(spec))
        _keep_pace("check", time.monotonic() - t0)
    except PipelineCancelledError:
        raise
    except Exception as exc:
        from biotopo.engine.final_check import apply_final_verdict

        with STATE_LOCK:
            apply_final_verdict(STATE["solver_meta"], {"error": f"{type(exc).__name__}: {exc}"})


def _bodies_dir() -> Path:
    return OUTPUT_DIR / "bodies"


_BODY_FACTS = ("units", "scale", "up_axis", "faces", "pieces", "volume_mm3", "operations", "problems", "notices")


def _own_body_facts(spec: BionicSpec) -> None:
    """What the program found out about an imported body comes from its own record, whatever the received spec says."""
    ext = spec.external_body
    if ext is None:
        return
    record = _bodies_dir() / f"{ext.body_id}.info.json"
    try:
        got = json.loads(record.read_text(encoding="utf-8"))
        facts = {k: got[k] for k in _BODY_FACTS}
        facts["notices"] = facts["notices"] + [n for n in ext.notices if n.get("code") == "elements_differ"]     # about the elements of this project, not about the body
    except (OSError, ValueError, KeyError, TypeError):
        facts = {"operations": [], "notices": [], "problems": [{"code": "unknown_body", "pl": "Program nie ma zapisu wczytania tej bryły. Wczytaj ją jeszcze raz.",
                                                                "en": "The program has no record of importing this body. Import it again."}]}
    spec.external_body = type(ext).model_validate({**ext.model_dump(), **facts})


def _need_body(spec: BionicSpec) -> None:
    """Before anything on the screen changes: a project with a body from a file can be shown only when that body is on this computer."""
    from biotopo.engine.external_body import BodyError, open_body

    ext = spec.external_body
    if ext is None:
        return
    with STATE_LOCK:
        if STATE.get("latest_mesh") is not None and STATE.get("external_body_id") == ext.body_id:
            return
    try:
        open_body(ext.body_id, _bodies_dir())
    except BodyError as exc:
        name = f" „{ext.file_name}”" if ext.file_name else "", f" “{ext.file_name}”" if ext.file_name else ""
        raise HTTPException(status_code=409, detail={
            "code": "body_missing",
            "pl": f"Ten projekt pokazuje bryłę z pliku{name[0]}, a na tym komputerze jej nie ma albo jest uszkodzona. Otwórz paczkę .biotop.zip z tamtego komputera (bryła jest w środku) albo wczytaj plik bryły jeszcze raz. Obecny projekt został bez zmian.",
            "en": f"This project shows a body from a file{name[1]}, and that body is not on this computer or is damaged. Open the .biotop.zip package from the other computer (the body is inside) or import the file of the body again. The present project has not changed."}) from exc


def _show_external_body(spec: BionicSpec, mesh: Optional[Any] = None, auto_check: bool = True) -> Dict[str, Any]:
    """Stage 3 of a project with an imported body: take the stored geometry as it is (caller holds PIPELINE_LOCK).
    `auto_check=False`: the caller decides about the check itself."""
    from biotopo.engine.external_body import BodyError, display_mesh, open_body

    ext = spec.external_body
    t0 = time.perf_counter()
    if mesh is None:
        with STATE_LOCK:
            mesh = STATE.get("latest_mesh") if STATE.get("external_body_id") == ext.body_id else None
    if mesh is None:
        try:
            mesh = open_body(ext.body_id, _bodies_dir())
        except BodyError as exc:
            raise HTTPException(status_code=409, detail={"pl": exc.pl, "en": exc.en}) from exc
    stl_path = OUTPUT_DIR / "latest_bionic.stl"
    mesh.export(str(stl_path))
    for stale in ("latest_stress.ply", "latest_bionic.obj", "latest_field.biotop.field.npz", "latest_skeleton.json"):
        (OUTPUT_DIR / stale).unlink(missing_ok=True)                 # they describe the previous, generated body
    mesh.export(str(OUTPUT_DIR / "latest_bionic.obj"))
    shown, simplified = display_mesh(mesh)
    shown.export(str(OUTPUT_DIR / "latest_view.stl"))
    mat = MATERIALS.get(spec.material)
    volume_cm3 = float(ext.volume_mm3) / 1000.0
    bed_fit = _apply_conceptual_bed_fit(spec, analyze_bed_fit(mesh, spec.bionic.printer_bed_mm))
    parts = _external_parts(ext)
    with STATE_LOCK:
        STATE["latest_mesh"] = mesh
        STATE["external_body_id"] = ext.body_id
        STATE["mesh_key"] = _mesh_cache_key(spec)
        STATE["cached_fem"] = None
        STATE["precast_notices"] = None
        STATE["solver_meta"] = {
            "external_body": True, "faces": int(len(mesh.faces)), "connected_components": int(ext.pieces), "is_watertight": not any(p["code"] in ("not_closed", "turned_triangles", "no_thickness", "unknown_body") for p in ext.problems),
            "volume_cm3": round(volume_cm3, 3), "mass_kg": round(volume_cm3 * 1e-6 * mat.density_kg_m3, 4) if mat else None,
            "stl_path": str(stl_path), "obj_path": str(OUTPUT_DIR / "latest_bionic.obj"), "notices": [simplified] if simplified else [],
        }
        STATE["stl_url"] = f"/outputs/latest_view.stl?t={time.monotonic():.2f}_{id(mesh)}"
        STATE["stress_ply_url"] = STATE["check_lines"] = None
        STATE["fem_preview_url"] = None
        STATE["bed_fit"] = bed_fit
        STATE["split_report"] = parts
        STATE["print_report"] = {}
        STATE["stage_status"] = {"layout": "ready", "fem": "ready", "mesh": "ready", "print_prep": "pending"}
        STATE["active_stage"] = 3
        STATE["stage_timings"]["mesh"] = round(time.perf_counter() - t0, 2)
        STATE["state_version"] += 1
    if auto_check and _final_check_wanted(spec):
        _run_final_check_locked(spec, mesh)
    elif auto_check:
        _recall_check(spec, mesh)
    return _state_response()


def _check_file(spec: BionicSpec) -> Path:
    """Where the last check of this very body with these very loads, supports and material is kept."""
    seen = json.dumps(_body_check_inputs(spec), sort_keys=True, ensure_ascii=False, default=str)
    key = hashlib.sha256(f"{__version__}|{seen}".encode()).hexdigest()[:20]
    return _bodies_dir() / f"{spec.external_body.body_id}.{key}.check.npz"


def _points_mark(points: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(points, dtype=np.float32).tobytes()).hexdigest()


def _keep_check(spec: BionicSpec, fc: Dict[str, Any], view: Dict[str, Any], points: np.ndarray, shown_count: int) -> None:
    ln = view["lines"]
    path = _check_file(spec)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{uuid.uuid4().hex[:8]}.tmp.npz")
    np.savez_compressed(tmp, vm=view["vm_mpa"], solid=ln["solid"].astype(np.uint8), dirs=ln["dirs"].astype(np.float16), sigmas=ln["sigmas"].astype(np.float32),
                        info=np.array(json.dumps({"fc": fc, "bounds": ln["bounds_mm"], "case": ln["case"], "cases": view["cases"], "points": _points_mark(points), "body_points": [int(shown_count), _points_mark(points[:shown_count])]}, ensure_ascii=False, default=str)))
    os.replace(tmp, path)
    for old in sorted(path.parent.glob(f"{spec.external_body.body_id}.*.check.npz"), key=lambda p: p.stat().st_mtime, reverse=True)[12:]:
        old.unlink(missing_ok=True)


def _recall_check(spec: BionicSpec, mesh: Any) -> None:
    """Reopened project: show its last check again instead of counting for minutes. Same body, loads and program version only."""
    from biotopo.engine.final_check import apply_final_verdict

    path = _check_file(spec)
    if not path.is_file():                                           # saved under the older key, which also changed with the printer and the generator
        path = _bodies_dir() / f"{spec.external_body.body_id}.{hashlib.sha256(f'{__version__}|{_fem_cache_key(spec)}'.encode()).hexdigest()[:20]}.check.npz"
    if not path.is_file():
        return
    try:
        with np.load(path, allow_pickle=False) as d:
            info = json.loads(str(d["info"]))
            view = {"vm_mpa": d["vm"], "cases": info["cases"], "lines": {"solid": d["solid"].astype(np.float32), "dirs": d["dirs"].astype(np.float32), "sigmas": d["sigmas"],
                                                                         "bounds_mm": [tuple(b) for b in info["bounds"]], "case": info["case"]}}
        shown, points, slices = _view_points(spec, mesh)
        if info.get("points") != _points_mark(points):                # the same number of points is not yet the same places
            n, mark = info.get("body_points") or (0, "")
            if n != len(shown.vertices) or mark != _points_mark(points[:n]):
                return
            slices = {}                                              # the body is the same, only its separate elements are cut otherwise: they stay without stresses
        fc = {**info["fc"], "view": {**view, "part_slices": slices}}
        with STATE_LOCK:
            _publish_check_view(spec, mesh, shown, fc)
            apply_final_verdict(STATE["solver_meta"], fc)
            STATE["state_version"] += 1
    except Exception as exc:                                         # a convenience copy: without it the check is simply run again
        logger.warning("Stored check was not used: %s", exc)


def _view_points(spec: BionicSpec, mesh: Any) -> Tuple[Any, np.ndarray, Dict[int, Any]]:
    """(mesh that carries the colours, all points where the check samples stress, {element: (its mesh, first, last)})."""
    from biotopo.engine.external_body import colour_mesh, display_mesh

    shown = colour_mesh(display_mesh(mesh)[0])
    points, slices, at = [np.asarray(shown.vertices)], {}, len(shown.vertices)
    if spec.external_body is not None:                               # its separate elements get colours from the same check
        for row in (STATE.get("split_report") or {}).get("parts") or []:
            stl = OUTPUT_DIR / "body_parts" / f"part_{row['index']}.stl"
            if stl.is_file():
                piece = trimesh.load(str(stl), force="mesh")
                points.append(np.asarray(piece.vertices))
                slices[row["index"]] = (piece, at, at + len(piece.vertices))
                at += len(piece.vertices)
    return shown, np.concatenate(points), slices


MAX_ELEMENTS = 60


def _external_parts(ext: Any) -> Optional[Dict[str, Any]]:
    """Separate elements of an imported body for the exploded view, in the format of `split_report`; None when there is one piece."""
    from biotopo.engine.external_body import BodyError, display_mesh, explode_moves, open_body, split_solids

    if ext.parts_id is None and ext.pieces < 2:
        return None
    try:
        src = open_body(ext.parts_id or ext.body_id, _bodies_dir())
    except BodyError:
        return None
    if ext.parts_id is None and ext.pieces > MAX_ELEMENTS:
        return None
    pieces = [p for p in split_solids(src) if len(p.faces) >= 4 and abs(float(p.volume)) > 1e-6 * abs(float(src.volume))]
    box = [np.asarray(p.bounds) for p in pieces]                      # the wall of a cavity is a surface of its own, not an element
    solid, inner = [i for i in range(len(pieces)) if float(pieces[i].volume) > 0.0], {}
    for i in set(range(len(pieces))) - set(solid):
        around = [j for j in solid if (box[j][0] <= box[i][0]).all() and (box[j][1] >= box[i][1]).all()]
        if around:                                                   # it goes with the smallest element around it
            inner.setdefault(min(around, key=lambda j: float(np.prod(np.ptp(box[j], axis=0)))), []).append(pieces[i])
        else:
            solid.append(i)
    pieces = [trimesh.util.concatenate([pieces[i], *inner[i]]) if i in inner else pieces[i] for i in sorted(solid)]
    if not 2 <= len(pieces) <= MAX_ELEMENTS:
        return None
    folder = OUTPUT_DIR / "body_parts"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.stl"):
        old.unlink(missing_ok=True)
    tag, rows = f"{time.monotonic():.2f}", []
    pieces.sort(key=lambda q: [round(float(v), 1) for v in q.bounds.mean(0)])
    boxes = np.array([p.bounds for p in pieces], dtype=float)
    moves, names_ = explode_moves(boxes), [""] * len(pieces)
    free = list(range(len(pieces)))
    for el in ext.elements:                                          # each named element takes the nearest piece that is still free
        if not free:
            break
        k = min(free, key=lambda j: float(np.linalg.norm(boxes[j].mean(0) - np.asarray(el["at_mm"], float))))
        free.remove(k)
        names_[k] = str(el.get("name") or "")
        if el.get("move_mm") is not None:
            moves[k] = el["move_mm"]
    for i, p in enumerate(pieces, start=1):
        light, _n = display_mesh(p)
        light.export(str(folder / f"part_{i}.stl"))
        rows.append({"index": i, "name": names_[i - 1] or f"element {i}", "explode_mm": [round(float(v), 2) for v in moves[i - 1]], "url": f"/outputs/body_parts/part_{i}.stl?t={tag}", "center_mm": [round(float(v), 2) for v in p.bounds.mean(0)],
                     "extents_mm": [round(float(v), 1) for v in p.extents], "volume_cm3": round(abs(float(p.volume)) / 1000.0, 2), "is_watertight": bool(p.is_watertight),
                     "color_hex": ["#d8cbb8", "#b9c6c2", "#cdb79f", "#a9b8bf"][i % 4]})
    return {"was_split": False, "from_external_body": True, "parts_count": len(rows), "parts": rows}


def _check_surface(view: Dict[str, Any], shown: Any, mesh: Any, fc: Dict[str, Any]) -> Dict[str, Any]:
    """Stresses, movements and force lines of a check on the body of the screen."""
    n, u_all = len(shown.vertices), view.get("u_mm")
    return {
        **view["lines"],
        "mesh_id": id(mesh),
        "surface": (np.asarray(shown.vertices), np.asarray(shown.faces), np.asarray(view["vm_mpa"][:n], np.float32)),
        "disp": np.asarray(u_all[:n], np.float32) if u_all is not None else None,
        "disp_reported_mm": float((fc.get("deflection") or {}).get("max_mm") or fc.get("max_displacement_mm") or 0.0),
        "hotspot_mm": fc.get("hotspot_mm"),
    }


def _stress_view(view: Dict[str, Any], shown: Any) -> Dict[str, Any]:
    n = len(view["cases"])
    return {
        "source": "final_check", "red_mpa": round(float(np.percentile(view["vm_mpa"][: len(shown.vertices)], 97.5)), 3), "cases": n,
        "pl": "z kontroli gotowej bryły" + (f", najgorszy z {n} przypadków" if n > 1 else ""),
        "en": "from the finished-body check" + (f", worst of {n} cases" if n > 1 else ""),
    }


def _publish_check_view(spec: BionicSpec, mesh: Any, shown: Any, fc: Dict[str, Any]) -> None:
    """Stress colours and force lines on the screen come from this check of this body (caller holds PIPELINE_LOCK)."""
    view = fc.pop("view", None)
    if view is None or fc.get("error") or fc.get("evaluated_target"):
        return
    from biotopo.engine.topo_solver import stress_to_colormap_rgba

    vm_all = view["vm_mpa"]
    vm = vm_all[: len(shown.vertices)]
    path = OUTPUT_DIR / "latest_checked_stress.ply"
    coloured = shown.copy()
    coloured.visual.vertex_colors = stress_to_colormap_rgba(vm)
    coloured.export(str(path))
    parts = (STATE.get("split_report") or {}) if spec.external_body is not None else {}
    if parts.get("from_external_body"):                                      # elements carry the colours of the same check
        ref = stress_to_colormap_rgba
        for row in parts["parts"]:
            if row["index"] not in view["part_slices"]:
                continue
            m, a, b = view["part_slices"][row["index"]]
            m.visual.vertex_colors = ref(vm_all[a:b], ref_values=vm)
            m.export(str(OUTPUT_DIR / "body_parts" / f"part_{row['index']}_stress.ply"))
            row["stress_url"] = f"/outputs/body_parts/part_{row['index']}_stress.ply?t={time.monotonic():.2f}"
    with STATE_LOCK:
        STATE["stress_ply_url"] = f"/outputs/{path.name}?t={time.monotonic():.2f}_{id(fc)}"
        STATE["check_lines"] = _check_surface(view, shown, mesh, fc)
        STATE["solver_meta"]["stress_view"] = _stress_view(view, shown)


def _drop_check_view(spec: BionicSpec) -> None:
    """A check that failed must not leave the colours and force lines of an earlier one on the screen."""
    with STATE_LOCK:
        if not (STATE.get("solver_meta") or {}).pop("stress_view", None):
            return
        own = OUTPUT_DIR / "latest_stress.ply"
        STATE["stress_ply_url"] = f"/outputs/{own.name}?t={time.monotonic():.2f}" if spec.external_body is None and own.is_file() else None
        STATE["check_lines"] = None
        for row in (STATE.get("split_report") or {}).get("parts") or []:
            row.pop("stress_url", None)


def _stress_ply_file() -> Path:
    """The map that is on the screen now: from the finished-body check when there is one, else from the optimiser (never for an imported body)."""
    checked = OUTPUT_DIR / "latest_checked_stress.ply"
    return checked if (STATE.get("solver_meta") or {}).get("stress_view") or STATE.get("external_body_id") else OUTPUT_DIR / "latest_stress.ply"


def _unavailable_tools(spec: BionicSpec, sm: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    """View and generator tools that have nothing true to show for this body: {tool: one sentence why, PL and EN}."""
    out: Dict[str, Dict[str, str]] = {}
    if spec.external_body is None:
        return out
    if not sm.get("stress_view"):
        out["stress"] = out["wolff"] = {"pl": "Naprężenia i linie sił pojawią się po kontroli tej bryły („Sprawdź gotową bryłę”).",
                                        "en": "Stresses and force lines appear after this body is checked (“Check finished body”)."}
    if not (STATE.get("split_report") or {}).get("parts"):
        out["explode"] = {"pl": f"Nie ma elementów do pokazania osobno: bryła jest w jednym kawałku albo elementów jest ponad {MAX_ELEMENTS}. Można je dodać osobnym plikiem przy wczytaniu.",
                          "en": f"There are no elements to show apart: the body is one piece or there are more than {MAX_ELEMENTS} of them. They can be added as a separate file on import."}
    out["growth"] = {"pl": "Oś wzrostu pokazuje kroki optymalizacji, a tej bryły program nie optymalizował.",
                     "en": "The growth timeline shows optimiser steps, and the program did not optimise this body."}
    out["generator"] = {"pl": "Kształt pochodzi z pliku, więc generator, warianty i zmiana wymiarów go nie dotyczą.",
                        "en": "The shape comes from a file, so the generator, variants and resizing do not apply to it."}
    return out


def _body_source(spec: BionicSpec, checked: bool) -> Dict[str, Any]:
    """Who made the shown body: one label for the screen, API, MCP and the concept card."""
    ext = spec.external_body
    if ext is None:
        return {"kind": "biotop", "pl": "bryła zbudowana w BioTopie", "en": "body built in BioTop"}
    pl, en = ("bryła od agenta", "body from an agent") if ext.origin == "agent" else ("bryła z pliku", "body from a file")
    return {"kind": ext.origin, "body_id": ext.body_id, "made_by": ext.made_by, "file_name": ext.file_name, "checked": checked,
            "pl": f"{pl}, sprawdzona w BioTopie" if checked else f"{pl}, jeszcze niesprawdzona", "en": f"{en}, checked in BioTop" if checked else f"{en}, not checked yet"}


def _settle_check(spec: BionicSpec, *, by_ai: bool = False, own_choice: bool = False) -> BionicSpec:
    """Every project that comes in goes through here: the user decides about the check, not the AI (`check_choice`)."""
    with STATE_LOCK:
        out = check_choice.settle(spec, STATE["current_spec"], by_ai=by_ai, own_choice=own_choice)
        if by_ai and (loads := fingerprint(out)) != fingerprint(STATE["current_spec"]):      # an AI that only changes the shape leaves the loads of the user his
            STATE["ai_loads"] = loads
        return out


def _final_check_wanted(spec: BionicSpec) -> bool:
    opt = spec.optimizer
    env = os.getenv("BIOTOPO_FINAL_CHECK", "").strip().lower()
    return env == "auto" or getattr(opt, "final_check", "off") == "auto" or getattr(opt, "sf_source", "coarse") == "final_body"


def _apply_sf_source(spec: BionicSpec, solver_meta: Dict[str, Any], fc: Dict[str, Any]) -> None:
    """Option C: let the final-body SF drive the reported safety factor (coarse value kept for comparison)."""
    solver_meta.setdefault("safety_factor_coarse", solver_meta.get("safety_factor"))
    wants_final = getattr(spec.optimizer, "sf_source", "coarse") == "final_body"
    solver_meta["sf_source_requested"] = "final_body" if wants_final else "coarse"
    if wants_final and fc.get("sf_p98") is not None and not fc.get("error"):
        solver_meta["safety_factor"] = fc["sf_p98"]
        solver_meta["sf_source"] = "final_body"
    elif wants_final:
        # requested final-body SF is unavailable: do not silently fall back to the optimistic coarse SF
        solver_meta["sf_source"] = "coarse"
        solver_meta["strength_target_met"] = False


CHECK_LOCK = threading.Lock()
CHECK_DROPPED: set = set()
CHECK_PROGRESS: Dict[str, Any] = {"state": "idle"}
CHECK_QUIET_S = 8.0                                                  # a longer silence is filled with the elapsed time
CHECK_NUMBERS = itertools.count(1)
CHECK_ENDED: Dict[int, Dict[str, Any]] = {}                          # the last few finished checks by their number, so that nobody reads the result of another body
_CHECK_NUMBER: contextvars.ContextVar[Optional[int]] = contextvars.ContextVar("biotopo_check_number", default=None)


def _check_say(pl: str, en: str, **extra: Any) -> None:
    now = time.monotonic()
    with CHECK_LOCK:
        CHECK_PROGRESS.update(pl=pl, en=en, said=now, **extra)
        steps = CHECK_PROGRESS.setdefault("steps", [])
        steps.append({"at_s": round(now - CHECK_PROGRESS.get("t0", now), 1), "pl": pl, "en": en})
        del steps[:-12]


def _url_of(mesh: Any) -> Optional[str]:
    """The address under which this very body stands on the screen; None for any other."""
    with STATE_LOCK:
        return STATE.get("stl_url") if mesh is not None and STATE.get("latest_mesh") is mesh else None


def first_colours(number: int) -> Optional[Dict[str, Any]]:
    """Stresses of a check that is not over yet, in the shape of STATE["check_lines"], with `stress_view`. They live only in the record of that check: no file and no state holds them."""
    with CHECK_LOCK:
        return CHECK_PROGRESS.get("colours") if CHECK_PROGRESS.get("id") == number and CHECK_PROGRESS.get("state") == "running" else None


def _check_begin(name: str, mesh: Any, waiting: bool = False) -> int:
    """Open the record behind `GET /api/check/progress`; returns its number. A check that waited keeps its number when it starts."""
    now = time.monotonic()
    with CHECK_LOCK:
        n = (None if waiting else _CHECK_NUMBER.get()) or next(CHECK_NUMBERS)
        dropped = n in CHECK_DROPPED
        CHECK_DROPPED.discard(n)
        if CHECK_PROGRESS.get("state") == "waiting" and CHECK_PROGRESS.get("id") != n:
            CHECK_ENDED[CHECK_PROGRESS["id"]] = {**CHECK_PROGRESS, "state": "waiting"}
        CHECK_PROGRESS.clear()
        CHECK_PROGRESS.update(id=n, state="waiting" if waiting else "running", project=name, t0=now, said=now, pl="Zaczynam kontrolę…", en="Starting the check…", steps=[], partial=None, colours=None, mesh_id=id(mesh), body=None if waiting else _url_of(mesh))
    if dropped:
        PIPELINE_CANCEL_EVENT.set()                                  # cancelled while it was waiting
    return n


def _check_end(state: str, fc: Optional[Dict[str, Any]] = None, pl: str = "", en: str = "", number: Optional[int] = None) -> None:
    with CHECK_LOCK:
        if number is not None and CHECK_PROGRESS.get("id") != number:  # another check stands in the record already
            CHECK_ENDED[number] = {**CHECK_ENDED.get(number, {"t0": time.monotonic(), "said": time.monotonic()}), "id": number, "state": state, "ended": time.monotonic(), "pl": pl, "en": en, "result": fc, "partial": None}
            return
        CHECK_PROGRESS.update(state=state, ended=time.monotonic(), pl=pl, en=en, result=fc, partial=None, colours=None)
        CHECK_ENDED[CHECK_PROGRESS.get("id", 0)] = dict(CHECK_PROGRESS)
        for old in sorted(CHECK_ENDED)[:-8]:
            del CHECK_ENDED[old]


PENDING_WORDS = {"buckling": ("wyboczenie", "buckling"), "modal": ("drgania", "vibration"), "weakest_place": ("dokładniejsze spojrzenie na najsłabsze miejsce", "a closer look at the weakest place")}


def _first_look(part: Dict[str, Any], may_change: bool) -> Dict[str, Any]:
    """What a check knows before its end, for the screen and for agents. It never says "holds": the missing questions cannot say "no" yet, so the verdict of the engine for a report
    without them would sound like a pass. "Does not hold" stays only when nothing that is still computed can take it back (`may_change`: another criterion of strength was asked for)."""
    judged = part.get("verdict") or {}
    out = {**part, "preliminary": True}
    out.pop("meets_target", None)
    if judged.get("status") == "fail" and not may_change:
        return out
    pending = [*(part.get("pending") or []), "weakest_place"]
    left = [", ".join(PENDING_WORDS[p][i] for p in pending if p in PENDING_WORDS) for i in (0, 1)]
    out.update(pending=pending, verdict={"status": "preliminary", "icon": "⏳", "label_pl": "Wstępnie, jeszcze sprawdzam", "label_en": "Preliminary, still checking",
                                         "pl": f"Wstępnie, jeszcze sprawdzam. Zostało: {left[0]}.", "en": f"Preliminary, still checking. Left: {left[1]}."})
    return out


def _brief_check(fc: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The numbers of a check without the arrays for the screen."""
    return None if fc is None else {k: v for k, v in fc.items() if k not in ("view", "deformation_field", "stress_field", "mesh_id")}


def _check_clock(stop: threading.Event, number: int) -> None:
    """Says that the program is still working when a long step has nothing to say itself."""
    while not stop.wait(2.0):
        with CHECK_LOCK:
            if CHECK_PROGRESS.get("id") != number or CHECK_PROGRESS.get("state") != "running":
                return
            now = time.monotonic()
            quiet, total = now - CHECK_PROGRESS["said"], now - CHECK_PROGRESS["t0"]
            last = (CHECK_PROGRESS["steps"] or [{"pl": CHECK_PROGRESS["pl"], "en": CHECK_PROGRESS["en"]}])[-1]
            if quiet < CHECK_QUIET_S:
                continue
            pl, en = (f"{last[k].rstrip('…. ')}… ({w} {total:.0f} s)" for k, w in (("pl", "od startu"), ("en", "since the start:")))
            CHECK_PROGRESS.update(pl=pl, en=en, said=now)
            name = CHECK_PROGRESS.get("project")
        _record_activity(f"🧪 „{name}”: {pl}", state="running", source="fem", message_en=f"🧪 “{name}”: {en}")


def _first_sentence(text: str) -> str:
    """The verdict in one sentence, for the activity card and the log. "ok. 1,6 mm" and "np. gumowe" do not end a sentence."""
    return re.split(r"(?<=[.!?])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ])", str(text or "").strip(), maxsplit=1)[0]


def _run_final_check_locked(
    spec: BionicSpec,
    mesh: Any,
    h_mm: Optional[float] = None,
    *,
    temperature_uniform_k: Optional[float] = None,
    alpha_per_k: Optional[float] = None,
    load_cases: Optional[List[Any]] = None,
    modal: Optional[Any] = None,
    real_scale: Optional[bool] = None,
    self_weight: Optional[bool] = None,
    e_mode: str = "short",
    climate_loads: Optional[bool] = None,
    coating: Optional[Dict[str, Any]] = None,
    export_deformation_field: bool = False,
    orthotropic_print_axis: Optional[Any] = None,
    buckling_modes: int = 0,
    fatigue_cycles: Optional[Any] = None,
    buckling_target_factor: Optional[float] = None,
    fatigue_target_factor: Optional[float] = None,
    engine: Optional[str] = None,
    final_check_solver: Optional[str] = None,
    final_check_threads: Optional[Any] = None,
    precast_joints: Optional[Dict[str, Any]] = None,
    buckling_level: Optional[str] = None,
    step_limit_s: Optional[float] = None,
    as_listed: bool = False,
) -> Dict[str, Any]:
    """Run the final-body FEM check on `mesh` and store it in STATE (caller holds PIPELINE_LOCK).

    `as_listed`: a force in its right place that came out smaller than on the list is first set to the list (`force_amounts.as_listed`), in the project too."""
    from biotopo.engine.final_check import apply_final_verdict, run_final_check

    with PIPELINE_JOB_LOCK:
        if PIPELINE_ACTIVE_JOB_ID is None:                           # inside /api/pipeline/run the event may already hold a request
            PIPELINE_CANCEL_EVENT.clear()
    PIPELINE_CANCEL_EVENT.abandoned = False                          # type: ignore[attr-defined]
    ext = spec.external_body
    if buckling_level is None:                                       # a rough look at every body, with a time limit; the exact one only when asked for by name
        buckling_level = "concept"
    number = _check_begin(spec.project_name, mesh)
    clock_stop = threading.Event()
    clock = contextvars.copy_context()                               # the activity log names the caller of this request
    threading.Thread(target=lambda: clock.run(_check_clock, clock_stop, number), name="check-clock", daemon=True).start()
    try:
        shown, points, slices = _view_points(spec, mesh)
    except Exception as exc:                                         # no colours then, but the numbers do not depend on them
        logger.warning("Points for stress colours were not prepared: %s", exc)
        shown, points, slices = mesh, None, {}
    _record_activity(
        "🧪 Sprawdzanie gotowej bryły (MES na wokselach)...",
        state="running",
        source="fem",
        message_en="🧪 Checking finished solid body (voxel FEM)...",
    )

    def tell(pl: str, en: str) -> None:
        _check_say(pl, en)
        _record_activity(f"🧪 „{spec.project_name}”: {pl}", state="running", source="fem", message_en=f"🧪 “{spec.project_name}”: {en}")

    may_change = orthotropic_print_axis is not None or coating is not None or precast_joints is not None

    def ready(part: Any) -> None:
        view, told = part.get("view"), _first_look({k: v for k, v in part.items() if k != "view"}, may_change)
        colours = None
        if isinstance(view, dict) and ext is None:
            colours = {**_check_surface(view, shown, mesh, told), "stress_view": {**_stress_view(view, shown), "source": "preliminary", "pl": "wstępnie, kontrola jeszcze trwa", "en": "preliminary, the check is still running"}}
        with CHECK_LOCK:
            if CHECK_PROGRESS.get("id") == number:
                CHECK_PROGRESS.update(partial=told, colours=colours or CHECK_PROGRESS.get("colours"))

    def check(project: BionicSpec, body: Any, **how: Any) -> Dict[str, Any]:
        nonlocal spec
        got = run_final_check(project, body, **how)
        if "as_listed" not in got:
            return got
        larger, pl, en = got["as_listed"]
        how["as_listed"] = False
        with STATE_LOCK:
            mine = fingerprint(STATE["current_spec"]) == fingerprint(project)
            if mine:
                spec = STATE["current_spec"] = larger
                STATE["mesh_key"] = _mesh_cache_key(larger)          # the body stays; the next one is built for the new force
                STATE["ai_loads"] = fingerprint(larger)
                STATE["state_version"] += 1
        if not mine:
            return run_final_check(project, body, **how)
        _record_activity(f"⚖️ „{larger.project_name}”: {pl}", state="ready", source="fem", message_en=f"⚖️ “{larger.project_name}”: {en}")
        got = run_final_check(larger, body, **how)
        attach(got, [notice("listed_force_set", pl, en, level="info")])
        return got

    try:
        with cancel_scope(PIPELINE_CANCEL_EVENT), progress_scope(tell), partial_scope(ready):
          fc = {"error": " ".join(p["pl"] for p in ext.problems), "error_en": " ".join(p["en"] for p in ext.problems)} if ext is not None and ext.problems else check(
            spec,
            mesh,
            as_listed=as_listed,
            h_mm=h_mm,
            temperature_uniform_k=temperature_uniform_k,
            alpha_per_k=alpha_per_k,
            load_cases=load_cases,
            modal=modal,
            real_scale=real_scale,
            self_weight=self_weight,
            e_mode=e_mode,
            climate_loads=climate_loads,
            coating=coating,
            export_deformation_field=bool(export_deformation_field),
            orthotropic_print_axis=orthotropic_print_axis,
            buckling_modes=int(buckling_modes or 0),
            fatigue_cycles=fatigue_cycles,
            buckling_target_factor=buckling_target_factor,
            fatigue_target_factor=fatigue_target_factor,
            engine=engine,
            final_check_solver=final_check_solver,
            final_check_threads=final_check_threads,
            precast_joints=precast_joints,
            view_points=points,
            buckling_level=buckling_level,
            step_limit_s=step_limit_s,
        )
        if coating is not None or export_deformation_field:
            view = fc.pop("view", None)                              # arrays for the screen stay arrays
            fc = _encode_numpy_b64(fc)
            if view is not None:
                fc["view"] = view
    except ComputationCancelled as exc:
        clock_stop.set()
        _check_end("cancelled", None, "Kontrola przerwana, wyniku nie ma.", "The check was cancelled, there is no result.")
        _record_activity(f"⛔ „{spec.project_name}”: kontrola przerwana, wyniku nie ma.", state="cancelled", source="fem", message_en=f"⛔ “{spec.project_name}”: check cancelled, there is no result.")
        raise PipelineCancelledError(str(exc)) from exc
    except MemoryError:
        fc = {"error": "Za mało pamięci na sprawdzenie gotowej bryły — podaj większe h_mm.", "error_en": "Not enough memory to check the finished body: use a larger h_mm."}
    except Exception as exc:  # report, never leave the activity panel in 'running'
        fc = {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        clock_stop.set()
    if any("przerwan" in str((fc.get(k) or {}).get("error") or "") for k in ("modal",)) or (fc.get("buckling") or {}).get("stopped_by_user"):
        fc["stopped"] = True                                         # what was ready before the user stopped it is not the result of the check
    if ext is not None:
        from biotopo.engine.body_setup import places_in_file

        fc["body_source"] = _body_source(spec, checked=not fc.get("error"))
        if not fc.get("error"):
            fc["in_file"] = places_in_file(ext, fc)
    _drop_check_view(spec)
    if ext is not None and not fc.get("error") and isinstance(fc.get("view"), dict):
        try:
            _keep_check(spec, {k: v for k, v in fc.items() if k not in ("view", "deformation_field")}, fc["view"], points, len(shown.vertices))
        except Exception as exc:                                     # only the copy for reopening is missing then
            logger.warning("The check was not stored: %s", exc)
    with STATE_LOCK:
        sm = STATE.get("solver_meta") or {}
        fc["safety_factor_coarse"] = sm.get("safety_factor_coarse", sm.get("safety_factor"))
        _apply_sf_source(spec, sm, fc)
        STATE["solver_meta"] = sm
    try:                                                             # files are written outside the state lock: the screen may ask for the state meanwhile
        if isinstance(fc.get("view"), dict):
            fc["view"]["part_slices"] = slices
        _publish_check_view(spec, mesh, shown, fc)
    except Exception as exc:                                         # colours are an extra: the numbers stand without them
        fc.pop("view", None)
        logger.warning("Stress colours of the check were not written: %s", exc)
    _colour_split_parts(spec, mesh, STATE.get("split_report"))          # a divided model takes the colours of the newest calculation
    with STATE_LOCK:
        verdict = apply_final_verdict(sm, fc)
        STATE["state_version"] += 1
    _check_end("error" if fc.get("error") else "done", _brief_check(fc), verdict["pl"], verdict["en"])
    # log, result box, badge and API all show this one verdict
    took = f" ({fc['time_s']} s)" if fc.get("time_s") is not None else ""
    msg = f"{verdict['icon']} Gotowa bryła „{spec.project_name}”. {_first_sentence(verdict['pl'])}{took}"               # the whole verdict stands in the strength card
    msg_en = f"{verdict['icon']} Finished body “{spec.project_name}”. {_first_sentence(verdict['en'])}{took}"
    _record_activity(
        msg,
        state="ready" if not fc.get("error") else "error",
        source="fem",
        message_en=msg_en,
    )
    return fc


def _split_stress_field(spec: BionicSpec, mesh: Any) -> Optional[Dict[str, Any]]:
    """Stress tensor for the splitter: from the check of this finished body when there is one, else from the optimiser (Stage 2)."""
    with STATE_LOCK:
        lines, cached = STATE.get("check_lines"), STATE.get("cached_fem")
    if isinstance(lines, dict) and lines.get("mesh_id") == id(mesh) and lines.get("dirs") is not None:
        return {"principal_dirs_3d": lines["dirs"], "principal_sigmas_3d": lines["sigmas"], "bounds_mm": lines["bounds_mm"], "solid": lines.get("solid")}
    if spec.external_body is not None or not cached or cached.get("key") != _fem_cache_key(spec):
        return None
    fem, dims = cached.get("fem_res"), tuple(int(d) for d in cached.get("dims") or ())
    if len(dims) != 3 or getattr(fem, "principal_dirs", None) is None or getattr(fem, "principal_sigmas", None) is None:
        return None
    bounds = (getattr(fem, "solver_stats", None) or {}).get("fem_bounds") or compute_fem_domain_bounds(spec)
    return {"principal_dirs_3d": np.asarray(fem.principal_dirs, dtype=np.float32).reshape(*dims, 3), "principal_sigmas_3d": np.asarray(fem.principal_sigmas, dtype=np.float32).reshape(*dims, 3),
            "vm_3d": np.asarray(fem.vm_stress, dtype=np.float32).reshape(dims), "bounds_mm": bounds,
            "solid": (np.asarray(fem.xphys, dtype=np.float32).reshape(dims) >= 0.3).astype(np.float32) if getattr(fem, "xphys", None) is not None else None}


def _tell_print(pl: str, en: str) -> None:
    _split_say(pl, en)
    _record_activity(f"🖨️ {pl}", state="running", source="pipeline", message_en=f"🖨️ {en}")


def _bone_job(spec: BionicSpec, mesh: Any, chosen: Dict[str, Any]) -> BoneJob:
    """What the program knows about this body and its printer, for the spongy middle of the parts."""
    field = _split_stress_field(spec, mesh)
    with STATE_LOCK:
        lines = STATE.get("check_lines")
    profile = get_printer_profile(str(getattr(spec.bionic, "printer_profile", None) or ""), WORKSPACE_DIR / "workspace") or {}
    stuff = get_material(getattr(spec, "print_material", None) or spec.material)
    axes = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
    holes = [{"center": z.center, "axis": axes[z.axis], "radius": z.hole_radius, "height": z.height} for z in spec.zones if z.shape == "cylinder" and z.hole_radius > 0.0]
    technology = str(profile.get("technology") or "fdm").lower()
    return BoneJob(core=Core(**chosen), stress=load_field_data(field) if field else None, checked=isinstance(lines, dict) and lines.get("mesh_id") == id(mesh) and lines.get("dirs") is not None,
                   holes=tuple(holes), technology=technology if technology in ("sla", "sls") else "fdm", density_g_cm3=float(stuff.density_kg_m3) / 1000.0, material=str(getattr(stuff, "name", None) or "PLA"))


def _colour_split_parts(spec: BionicSpec, mesh: Any, report: Optional[Dict[str, Any]]) -> None:
    """Stress view of a divided model: the field of the whole body on every part (caller holds PIPELINE_LOCK). Without a field the parts have no `stress_url`."""
    from biotopo.engine.topo_solver import stress_to_colormap_rgba
    from biotopo.print3d.split_stress import colour_parts

    rows = (report or {}).get("parts") or []
    if len(rows) < 2 or (report or {}).get("from_external_body"):        # elements of an imported body are coloured by its check
        return
    field = _split_stress_field(spec, mesh)
    if field is None:
        with STATE_LOCK:
            for row in rows:
                row.pop("stress_url", None)
        return
    folder = OUTPUT_DIR / "split_parts"
    try:
        solids = [(r["index"], trimesh.load(str(folder / (f"in_place_{r['index']:02d}.stl" if r.get("in_place_url") else r["filename"])), force="mesh")) for r in rows]
        written = dict(colour_parts(solids, mesh, field, folder, stress_to_colormap_rgba))
    except (OSError, ValueError, KeyError) as exc:
        logger.warning("Stress colours of the parts were not made: %s", exc)
        written = {}
    with STATE_LOCK:                                                     # the screen sees either all old colours or all new ones
        for row in rows:
            row.pop("stress_url", None)
            if row["index"] in written:
                row["stress_url"] = f"/outputs/split_parts/{written[row['index']].name}?t={time.monotonic():.2f}"


def _skeleton_forks(path: Path) -> Optional[List[List[float]]]:
    """Places where three or more branches meet (`biotopo.skeleton.v1`), so that seams keep away from them."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        forks = [[float(v) for v in n["position_mm"]] for n in doc.get("nodes") or [] if int(n.get("degree") or 0) >= 3 and len(n.get("position_mm") or ()) == 3]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
    return forks or None


def _bed_is_settled(print_report: Optional[Dict[str, Any]], split_report: Optional[Dict[str, Any]]) -> None:
    """The model is divided and every part fits: the report must not ask for a split any more."""
    parts = (split_report or {}).get("parts") or []
    places = ((split_report or {}).get("assembly_manifest") or {}).get("print_positions") or {}
    warning, layout = (print_report or {}).get("bed_orientation_warning"), (split_report or {}).get("bed_layout")
    fits = layout["ok"] if layout else all(p.get("print_position") or places.get(str(p.get("index"))) for p in parts)
    if len(parts) > 1 and warning and fits:
        print_report["bed_orientation_warning"] = None                   # type: ignore[index]
        print_report["printer_compatibility"] = str(print_report.get("printer_compatibility") or "").replace(f" | {warning}", "")      # type: ignore[index,union-attr]


def _run_stage4_print_prep(
    spec: Optional[BionicSpec] = None,
    split_for_bed: bool = False,
    add_dowel_pins: bool = True,
    split_style: str = "bio_wave_2d",
    seam_clearance_mm: Optional[float] = None,
    stress_guided: bool = True,
    custom_cut_axis: Optional[str] = None,
    custom_cut_offset_mm: Optional[float] = None,
    custom_cut_points: Optional[List[Tuple[float, float, float]]] = None,
    auto_lay_flat: bool = True,
    split_trigger: str = "bed_overflow",
    target_modules: Optional[int] = None,
    grid_divisions: Optional[Tuple[int, int]] = None,
    joinery_target: Optional[str] = None,
    wedge_angle_deg: Optional[float] = None,
    tendon_diameter_mm: float = 4.5,
    engrave_part_numbers: bool = True,
    verify_assembly: bool = True,
    skeleton: Optional[Any] = None,
    split_mode: Optional[str] = None,
    mix_styles: Optional[List[str]] = None,
    allow_substitute: bool = False,
    allow_deviations: bool = False,
    swell_seams: bool = False,
    cut_places: Optional[List[Dict[str, Any]]] = None,
    seam_look: str = "visible",
    bone_core: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Etap 4: DfAM Analysis, Printer Bed Fit Check & Optional Multi-Part Splitting."""
    with PIPELINE_LOCK, progress_scope(_tell_print):
        if spec is not None:
            _invalidate_for_spec(spec)
        with STATE_LOCK:
            active_spec: BionicSpec = STATE["current_spec"]
            need_mesh = STATE["latest_mesh"] is None or STATE["stage_status"]["mesh"] != "ready"

        if need_mesh:
            _run_stage3_mesh(active_spec)

        t0 = time.perf_counter()
        with STATE_LOCK:
            mesh = STATE["latest_mesh"]
            solver_meta = STATE.get("solver_meta")
        print_report = analyze_3d_printability(
            mesh,
            active_spec,
            solver_meta=solver_meta,
            workspace_dir=WORKSPACE_DIR / "workspace",
        )
        bed_fit = _apply_conceptual_bed_fit(active_spec, analyze_bed_fit(mesh, active_spec.bionic.printer_bed_mm))
        print_report["bed_fit"] = bed_fit

        split_report = None
        bone = _bone_job(active_spec, mesh, bone_core) if bone_core is not None else None
        nozzle = float(getattr(active_spec.bionic, "nozzle_mm", 0.4) or 0.4)
        if (
            split_for_bed
            or split_trigger == "intentional_modular"
            or custom_cut_axis is not None
            or custom_cut_points is not None
        ):
            rc_cal_s4 = resolve_active_reality_calibration(active_spec, WORKSPACE_DIR / "workspace")
            eff_seam_clr = None if seam_clearance_mm is None else float(seam_clearance_mm)      # None: the printer's own calibration, else the gap that suits each joint
            seam_cal_applied = False
            if eff_seam_clr is None and rc_cal_s4.get("active") and rc_cal_s4.get("calibrated_seam_clearance_mm") is not None:
                eff_seam_clr = float(rc_cal_s4["calibrated_seam_clearance_mm"])
                seam_cal_applied = True
            field_path = OUTPUT_DIR / "latest_field.biotop.field.npz"
            resolved_field = field_path if field_path.is_file() else None
            place_by_place = split_mode is not None or split_style == "locking_suture"
            forks = None
            if place_by_place:
                resolved_field = _split_stress_field(active_spec, mesh)      # never a file: it could describe another body
                forks = _skeleton_forks(OUTPUT_DIR / "latest_skeleton.json")

            split_report = split_mesh_for_bed(
                mesh,
                OUTPUT_DIR,
                project_name=active_spec.project_name,
                bed_mm=active_spec.bionic.printer_bed_mm,
                add_dowel_pins=add_dowel_pins,
                split_style=split_style,
                seam_clearance_mm=eff_seam_clr,
                stress_guided=stress_guided,
                stress_mesh_path=(OUTPUT_DIR / "latest_stress.ply"),
                custom_cut_axis=custom_cut_axis,
                custom_cut_offset_mm=custom_cut_offset_mm,
                custom_cut_points=custom_cut_points,
                auto_lay_flat=auto_lay_flat,
                split_trigger=split_trigger,
                target_modules=target_modules,
                grid_divisions=grid_divisions,
                field_data=resolved_field,
                joinery_target=joinery_target,
                nozzle_mm=nozzle,
                material=str(getattr(active_spec, "print_material", None) or active_spec.material or "pla"),
                bone=bone,
                wedge_angle_deg=wedge_angle_deg,
                tendon_diameter_mm=tendon_diameter_mm,
                engrave_part_numbers=engrave_part_numbers,
                verify_assembly=verify_assembly,
                skeleton=skeleton,
                split_mode=split_mode,
                mix_styles=mix_styles,
                allow_substitute=allow_substitute,
                allow_deviations=allow_deviations,
                skeleton_nodes=forks,
                swell_seams=swell_seams,
                cut_places=cut_places,
                seam_look=seam_look,
            )
            settings = {"split_mode": split_mode or ("auto" if cut_places else None), "joinery_target": joinery_target, "split_style": split_style, "mix_styles": mix_styles, "seam_clearance_mm": seam_clearance_mm, "add_dowel_pins": add_dowel_pins, "stress_guided": stress_guided,
                        "split_trigger": split_trigger, "target_modules": target_modules, "custom_cut_axis": custom_cut_axis, "custom_cut_offset_mm": custom_cut_offset_mm, "allow_substitute": allow_substitute,
                        "swell_seams": swell_seams, "cut_places": cut_places, "seam_look": seam_look if seam_look != "visible" else None, "bone_core": bone_core}
            with STATE_LOCK:                                             # what a saved project remembers: the settings, never the parts
                STATE["split_settings"] = {"project": active_spec.project_name, "shape": _shape_key(active_spec), **{k: v for k, v in settings.items() if v is not None}}
            if isinstance(split_report, dict) and seam_cal_applied:
                split_report["calibrated_seam_clearance_applied"] = True
                split_report["calibrated_seam_clearance_mm"] = min(eff_seam_clr, 0.6)      # what was really used
                if isinstance(split_report.get("seam_gaps"), dict):
                    split_report["seam_gaps"]["chosen_by"] = "printer" if split_report["seam_gaps"]["chosen_by"] == "you" and not any(q.get("clearance_mm") for q in cut_places or []) else "mixed"

            if isinstance(split_report, dict) and eff_seam_clr is None and rc_cal_s4.get("seam_clearance_unconfirmed"):
                _say_gap_not_trusted(split_report)
        elif bone is not None:                                           # nobody asked for a split: the body stays in one piece
            split_report = hollow_whole(mesh, OUTPUT_DIR, active_spec.project_name, active_spec.bionic.printer_bed_mm, bone, nozzle)
            with STATE_LOCK:
                STATE["split_settings"] = {"project": active_spec.project_name, "shape": _shape_key(active_spec), "split_mode": split_mode or "auto", "bone_core": bone_core}

        _bed_is_settled(print_report, split_report)
        _colour_split_parts(active_spec, mesh, split_report)
        with STATE_LOCK:
            STATE["print_report"] = print_report
            STATE["bed_fit"] = bed_fit
            if split_report is not None or not (STATE.get("split_report") or {}).get("from_external_body"):      # elements of an imported body are not a split
                STATE["split_report"] = split_report
            if isinstance(split_report, dict) and split_report.get("status") == "too_many_parts":
                STATE["ai_warning"] = split_report.get("error")
            STATE["stage_status"]["print_prep"] = "ready"
            STATE["active_stage"] = 4
            STATE["stage_timings"]["print_prep"] = round(time.perf_counter() - t0, 2)
            STATE["state_version"] += 1
        return _state_response()


def _say_gap_not_trusted(report: Dict[str, Any]) -> None:
    """1.5.1 wrote 0.20 mm into the calibration by itself: the split did not use it, and the user has to know."""
    said = {"code": "old_gap_not_used",
            "pl": "W kalibracji tej drukarki jest luz 0,20 mm, ale starsza wersja programu wpisywała tę liczbę sama, gdy luzu nie zmierzono. Dlatego nie została użyta i luz dobrał program. Jeśli 0,20 mm to Twój pomiar, zapisz kalibrację jeszcze raz z tą liczbą.",
            "en": "The calibration of this printer has a gap of 0.20 mm, but an older version of the program wrote that number by itself when the gap had not been measured. That is why it was not used and the program chose the gap. If 0.20 mm is your own measurement, save the calibration once more with that number."}
    report["notices"] = [*(report.get("notices") or []), said]


def _split_settings(spec: BionicSpec) -> Optional[Dict[str, Any]]:
    """Settings of the last split, only when they belong to this project."""
    s = STATE.get("split_settings")
    if not isinstance(s, dict):
        return None
    same = s.get("shape") == _shape_key(spec)                            # saving under another name renames the project, not the shape
    if not same and s.get("project") != spec.project_name:
        return None
    tied = () if same else ("cut_places", "custom_cut_axis", "custom_cut_offset_mm")      # places belong to a shape: on another one they would point at nothing
    return {k: v for k, v in s.items() if k not in tied and k != "shape"}


def _shape_key(spec: BionicSpec) -> str:
    return hashlib.sha256(json.dumps(spec.model_dump(mode="json", exclude={"project_name", "description"}), sort_keys=True).encode()).hexdigest()[:16]


def _dropped(since: float) -> bool:
    """The user stopped the work (`/api/pipeline/cancel`) after this moment."""
    return float(STATE.get("ai_dropped_at") or 0.0) >= since


def _stop_if_dropped(since: float) -> None:
    """Between two steps nobody listens to the event, and the next step would forget it: the time of the wish is remembered."""
    if _dropped(since):
        raise PipelineCancelledError("Przerwane. Projekt został bez zmian. / Stopped. The project stays as it was.")


def _my_turn(since: float, stop: Callable[[float], None] = _stop_if_dropped) -> None:
    """The lock has come (caller holds PIPELINE_LOCK). Work given up while it waited ends here, and the sign "stop" goes with it: it was not meant for the next work."""
    if _dropped(since):
        PIPELINE_CANCEL_EVENT.clear()
    stop(since)


def _project_mark(spec: BionicSpec) -> str:
    """The version of a project, read from what stands in it: two projects with the same mark are the same. Whether the body is checked is a choice beside the form."""
    text = spec.model_dump_json(exclude={"optimizer": {"final_check", "final_check_by_user", "sf_source"}})
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _project_now() -> Dict[str, Any]:
    """{spec, mark, epoch}: the project on the screen. `epoch` changes when another one is opened, not when this one is changed."""
    with STATE_LOCK:
        spec = STATE["current_spec"].model_copy(deep=True)
        return {"spec": spec, "mark": _project_mark(spec), "epoch": STATE.get("project_epoch", 0)}


def _same_project(start: Dict[str, Any]) -> None:
    """A command given to one project must not run on another that was opened while it waited (caller holds PIPELINE_LOCK)."""
    with STATE_LOCK:
        if STATE.get("project_epoch", 0) == start["epoch"]:
            return
    raise HTTPException(status_code=409, detail={"code": "other_project", "pl": "W tym czasie otwarto inny projekt, więc ta zmiana nie weszła.", "en": "Another project was opened meanwhile, so this change was not made."})


def _on_newest(make: Callable[[BionicSpec], BionicSpec], run: Callable[[BionicSpec], Any], start: Optional[Dict[str, Any]] = None) -> Any:
    """A change of the project: `make(project)` gives the changed one and `run` builds it. What was built while the change waited for the lock stays: the change is then made again, on the newest project."""
    asked, start = time.monotonic(), start or _project_now()
    new = make(start["spec"])
    with PIPELINE_LOCK:
        _my_turn(asked)
        _same_project(start)
        now = _project_now()
        return run(new if now["mark"] == start["mark"] else make(now["spec"]))


def _unless_changed(start: Dict[str, Any], **drawn: Any) -> None:
    """The answer of an AI that took minutes does not replace a project changed meanwhile: the change of the user stays and the answer waits among the versions (caller holds PIPELINE_LOCK)."""
    now = _project_now()
    if now["mark"] == start["mark"]:
        return
    with STATE_LOCK:
        STATE["generation_stages"] = _default_generation_stages()
        STATE["state_version"] += 1
    if now["epoch"] != start["epoch"]:
        raise HTTPException(status_code=409, detail={"code": "other_project", "pl": "Otwarto inny projekt, gdy AI pracowało, więc jej propozycja nie weszła.", "en": "Another project was opened while the AI was working, so its proposal was not used."})
    _record_version_snapshot(aside=True, **drawn)
    raise HTTPException(status_code=409, detail={"code": "project_changed", "pl": "Zmieniłeś projekt, gdy AI pracowało, więc została Twoja wersja. Propozycja AI czeka w „Wersje”.",
                                                 "en": "You changed the project while the AI was working, so your version stayed. The proposal of the AI waits in “Versions”."})


@contextmanager
def _former_body_back(parts: bool = False) -> Iterator[None]:
    """Work stopped by the user leaves the project, the body and its files as they were before (caller holds PIPELINE_LOCK). `parts`: the files of a division too."""
    more = ("last_provider", "ai_warning", "ai_fallback", "ai_last_history", "split_settings", "version_history", "current_version_id", "active_project_id", "active_project_name", "last_auto_plan", "project_epoch")
    with STATE_LOCK:
        also = {k: STATE.get(k) for k in more}
    shot = _rounds_snapshot()
    folder = OUTPUT_DIR / "split_parts"
    if parts and folder.is_dir():
        shutil.copytree(folder, shot["folder"].with_name(shot["folder"].name + "-parts"))
    kept = shot["folder"].with_name(shot["folder"].name + "-parts")
    try:
        yield
    except (PipelineCancelledError, ComputationCancelled) as exc:
        with STATE_LOCK:
            ready = STATE.get("latest_mesh") is not None and STATE["latest_mesh"] is not shot["state"]["latest_mesh"] and STATE["stage_status"].get("mesh") == "ready"
        if ready:                                                    # the new body is finished, only its check was given up: it stays
            raise
        _rounds_restore(shot)
        if parts:
            shutil.rmtree(folder, ignore_errors=True)
            if kept.is_dir():
                shutil.copytree(kept, folder)
        with STATE_LOCK:
            STATE.update(also)
            STATE["generation_stages"] = _default_generation_stages()
        PIPELINE_CANCEL_EVENT.clear()
        raise PipelineCancelledError(str(exc)) from exc
    finally:
        shutil.rmtree(shot["folder"], ignore_errors=True)
        shutil.rmtree(kept, ignore_errors=True)


def _run_to_stage(
    spec: BionicSpec,
    target_stage: int,
    provider_label: Optional[str] = None,
    ai_warning: Optional[str] = None,
    force_reset: bool = True,
    fit_to: Optional[str] = None,
    same_project: bool = False,
    light: Optional[str] = None,
) -> Dict[str, Any]:
    """`light`: the request behind a new design; when it asks for a light thing, parts with much to spare get thinner, also with full imagination. `same_project`: a change of the project on the screen, whatever it is called now. `fit_to`: the request behind a new design from an AI; its first body is then fitted to the forces (`_fit_first_body`).
    Stopped by the user before the body is ready, it brings back what was on the screen before."""
    asked = time.monotonic()                                         # before the wait for the lock: a request dropped while it waited does not start
    with PIPELINE_LOCK, _former_body_back():
        _stop_if_dropped(asked)
        _need_body(spec)
        _run_stage1_layout(spec, provider_label=provider_label, ai_warning=ai_warning, force_reset=force_reset, same_project=same_project)
        if target_stage >= 2:
            with _doing("forces", "Liczę, którędy idą siły", "Finding the way of the forces"):
                _run_stage2_fem()
            _stop_if_dropped(asked)
        if target_stage >= 3:
            with _doing("form", "Wzdłuż sił narasta bryła", "The body grows along the forces"):
                _run_stage3_mesh()
            if fit_to is not None and not _dropped(asked) and float(STATE.get("check_dropped_at") or 0.0) < asked:           # only the check was given up: the body stays as it is
                _fit_first_body(fit_to, provider_label, ai_warning)
            if light is not None and not _dropped(asked):
                _make_light(light, provider_label, ai_warning)
        if target_stage >= 4:
            _run_stage4_print_prep(split_for_bed=False)
        return _state_response()


def to_own_size(spec: BionicSpec, overrides: Optional[Dict[str, Any]], since: float) -> BionicSpec:
    """The form of an AI in the size the user set: built quickly, measured, and stretched when there is air round it in the box."""
    if "bounding_box_mm" not in flat(overrides) or spec.external_body is not None:
        return spec
    folder = Path(tempfile.mkdtemp(prefix="biotop-size-"))
    try:
        with PIPELINE_LOCK, _doing("forces", "Dopasowuję wymiary do Twoich", "Fitting the size to yours"):
            _stop_if_dropped(since)
            PIPELINE_CANCEL_EVENT.clear()
            wish, best = flat(overrides)["bounding_box_mm"], (math.inf, spec)
            for _ in range(3):                                       # rounded ends do not grow evenly: the nearest of three looks stays
                quick = spec.model_copy(deep=True)
                quick.bionic.mesh_quality = "draft"
                with cancel_scope(PIPELINE_CANCEL_EVENT):
                    fem_res, dims = run_fem_analysis_and_optimization(quick, cancel_event=PIPELINE_CANCEL_EVENT)
                    mesh, _meta = generate_bionic_mesh(quick, folder, cached_fem=(fem_res, *dims))
                best = min(best, (max(abs(float(e) / float(w) - 1.0) for e, w in zip(mesh.extents, wish)), spec), key=lambda q: q[0])
                if off_size(mesh.extents, overrides, 0.015) is None:
                    break
                spec = stretched(spec, mesh.bounds, overrides)
        return best[1]
    except PipelineCancelledError:
        raise
    except Exception as exc:                                         # the size stays as drawn then, and `say_settings` says so
        _stop_if_dropped(since)
        logger.info("The size was not fitted: %s", exc)
        return spec
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def say_settings(overrides: Optional[Dict[str, Any]], answer: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """After a build with the settings of the user: a notice names every one that could not stay, and why."""
    with STATE_LOCK:
        lost = broken(STATE["current_spec"], overrides)
        mesh = STATE.get("latest_mesh")
        if mesh is not None and (wish := off_size(mesh.extents, overrides)) is not None:
            real = max(1.0, float(STATE["current_spec"].loads.model_scale or 1.0))      # people think of the building, not of its model
            a, b = (" × ".join(f"{v * real / 10:.4g}" for v in row) for row in (wish, mesh.extents))
            lost.append({"key": "size_of_the_body", "pl": f"wymiary: {pl_num(a)} → {pl_num(b)} cm, bo tyle zajmuje ta forma", "en": f"size: {a} → {b} cm, because that is what this form takes"})
        if lost and STATE.get("solver_meta") is not None:
            attach(STATE["solver_meta"], [notice("setting_changed", f"Zmienione z Twoich ustawień: {'; '.join(q['pl'] for q in lost)}.", f"Changed from your settings: {'; '.join(q['en'] for q in lost)}.")])
            STATE["state_version"] += 1
    return {**(answer or {}), **_state_response(), "changed_settings": lost}


def _say_left_alone() -> None:
    """Full imagination: the form stays as the AI drew it; when it does not hold, the user hears it and decides (`/api/rounds`)."""
    from biotopo.engine import first_fit

    with STATE_LOCK:
        meta = STATE.get("solver_meta") or {}
        fc = meta.get("final_check") or {}
        if not fc or fc.get("error") or first_fit.status(fc) == "pass":
            return
        got, need = first_fit.factor(fc) * float(fc.get("target_safety_factor") or 2.0), float(fc.get("target_safety_factor") or 2.0)
        attach(STATE["solver_meta"], [notice("form_left_alone", f"Pełna fantazja: program nie zmienił tej formy, choć jeszcze nie wytrzymuje (zapas {pl_num(f'{got:.2g}')}, wymagany {pl_num(f'{need:g}')}). „Wzmocnij najsłabsze miejsca” pogrubi tylko to, co trzeba.",
                                             f"Full imagination: the program has not changed this form, though it does not hold yet (factor {got:.2g}, {need:g} is required). “Strengthen the weakest places” makes thicker only what has to be.")])
        STATE["state_version"] += 1


def _fit_first_body(words: str, provider_label: Optional[str], ai_warning: Optional[str]) -> None:
    """The first body of a design from an AI does not hold, or is many times too strong: change it once more (`first_fit`) and keep
    the change only when the same check of the finished body likes it more (caller holds PIPELINE_LOCK)."""
    from biotopo.engine import first_fit
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    def now() -> Tuple[BionicSpec, Dict[str, Any], float, int]:
        with STATE_LOCK:
            meta, mesh = STATE.get("solver_meta") or {}, STATE.get("latest_mesh")
            return STATE["current_spec"].model_copy(deep=True), dict(meta.get("final_check") or {}), abs(float(getattr(mesh, "volume", 0.0) or 0.0)), sum(n.get("code") == "islands_removed" for n in meta.get("notices") or [])

    def build(spec: BionicSpec) -> None:
        _run_stage1_layout(spec, provider_label=provider_label, ai_warning=ai_warning, force_reset=False)
        _run_stage2_fem()
        _run_stage3_mesh()

    done: List[Dict[str, Any]] = []
    first = now()
    for _ in range(first_fit.ROUNDS):
        spec, fc, volume, loose = now()
        change = first_fit.step(spec, fc, estimate_solver_voxel_mm(spec), words) if fc and _final_check_wanted(spec) else None
        if change is None or (done and change["kind"] == "slimmer"):
            break
        what = ("Program pogrubia za słabe części", "The program makes the weak parts thicker") if change["kind"] == "thicker" else ("Program odchudza bryłę do potrzebnych sił", "The program slims the body to the forces")
        with _doing("form", *what):
            build(_apply_spec_patch_dict(spec.model_dump(), change["patch"]))
            _s, fc2, volume2, loose2 = now()
            if not first_fit.better(change["kind"], (fc, volume), (fc2, volume2), loose2 > loose):
                build(spec)
                break
        done.append(change)
        if change["kind"] == "slimmer":
            break
    if done:
        last = now()
        with STATE_LOCK:
            attach(STATE["solver_meta"], [first_fit.said(done[0]["kind"], list(dict.fromkeys(n for c in done for n in c["names"])), (first[1], first[2]), (last[1], last[2]))])
            STATE["state_version"] += 1


def _make_light(words: str, provider_label: Optional[str], ai_warning: Optional[str]) -> None:
    """Somebody asked for a light thing and its first body has much to spare: its parts get thinner in a few rounds, axes and outline stay
    (`engine/lightness.py`). Every body is built and checked as always; the last one that holds stays (caller holds PIPELINE_LOCK)."""
    from biotopo.engine import lightness
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    if not lightness.asked(words):
        return

    def now() -> Tuple[BionicSpec, Dict[str, Any], float, int, Any, float]:
        with STATE_LOCK:
            meta, mesh = STATE.get("solver_meta") or {}, STATE.get("latest_mesh")
            volume = abs(float(getattr(mesh, "volume", 0.0) or 0.0))
            scale = float(STATE["current_spec"].loads.model_scale or 1.0)
            kg = volume * 1e-9 * scale ** 3 * float(meta.get("density_kg_m3") or 0.0)
            return STATE["current_spec"].model_copy(deep=True), dict(meta.get("final_check") or {}), volume, sum(n.get("code") == "islands_removed" for n in meta.get("notices") or []), None if mesh is None else mesh.bounds.copy(), kg

    first, changed, ease = now(), False, 1.0
    for _ in range(lightness.ROUNDS):
        spec, fc, volume, loose, bounds, _kg = now()
        if bounds is None or not fc or not _final_check_wanted(spec):
            return
        dense = lightness.finest(spec)
        finer = _apply_spec_patch_dict(spec.model_dump(), dense) if dense else spec
        change = lightness.plan(finer, fc, estimate_solver_voxel_mm(finer), bounds, words, ease, first[0])
        if change is None:
            break
        shot = _rounds_snapshot()
        try:
            with _doing("form", "Rzecz ma być lekka: program odchudza to, co ma duży zapas", "The thing is to be light: the program slims what has much to spare"):
                _run_stage1_layout(_apply_spec_patch_dict(finer.model_dump(), change["patch"]), provider_label=provider_label, ai_warning=ai_warning, force_reset=False)
                _run_stage2_fem()
                _run_stage3_mesh()
        except (PipelineCancelledError, ComputationCancelled):       # "Stop" ends the slimming, the body that was there stays
            _rounds_restore(shot)
            shutil.rmtree(shot["folder"], ignore_errors=True)
            PIPELINE_CANCEL_EVENT.clear()
            break
        _s, fc2, volume2, loose2, _b, _k = now()
        if not lightness.better((fc, volume), (fc2, volume2), loose2 > loose):
            _rounds_restore(shot)
            shutil.rmtree(shot["folder"], ignore_errors=True)
            if ease < 1.0:
                break
            ease = 0.45                                              # too much at once: a shorter step the same way, then enough
            continue
        shutil.rmtree(shot["folder"], ignore_errors=True)
        changed = True
        if volume2 > lightness.KEEP * volume:
            break
    if changed:
        last = now()
        with STATE_LOCK:
            attach(STATE["solver_meta"], [lightness.said((first[1], first[2]), (last[1], last[2]), first[5], last[5], lightness.at_the_grid(last[0], last[1], estimate_solver_voxel_mm(last[0])))])
            STATE["state_version"] += 1


def _ref_frame_url(fp: str) -> Optional[str]:
    try:
        rel = Path(fp).resolve().relative_to(REFERENCES_DIR.resolve())
        return f"/ai_references/{rel.as_posix()}"
    except Exception:
        return None


def _decorate_reference(item: Dict[str, Any]) -> Dict[str, Any]:
    copy = dict(item)
    copy["frame_urls"] = [u for u in (_ref_frame_url(p) for p in copy.get("frame_paths", [])) if u]
    return copy


def _deep_merge_dict(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge_dict(merged[k], v)
        else:
            merged[k] = v
    return merged


def _apply_named_list_patch(
    items: List[Dict[str, Any]],
    upsert_items: Optional[List[Dict[str, Any]]],
    remove_names: Optional[List[str]],
) -> List[Dict[str, Any]]:
    """Incrementally remove/replace/append dict items keyed by 'name' while preserving order."""
    out = [dict(it) for it in items if isinstance(it, dict)]
    if remove_names:
        rm_set = {str(n) for n in remove_names}
        out = [it for it in out if str(it.get("name", "")) not in rm_set]
    if upsert_items:
        index_by_name = {str(it.get("name", "")): idx for idx, it in enumerate(out) if it.get("name")}
        for new_it in upsert_items:
            if not isinstance(new_it, dict):
                continue
            nm = str(new_it.get("name", ""))
            if nm and nm in index_by_name:
                out[index_by_name[nm]] = _deep_merge_dict(out[index_by_name[nm]], new_it)
            else:
                if nm:
                    index_by_name[nm] = len(out)
                out.append(dict(new_it))
    return out


def _apply_spec_patch_dict(cur_dict: Dict[str, Any], patch: Dict[str, Any]) -> BionicSpec:
    """Apply deep-merge + named list upserts/removals onto a BionicSpec dict and validate."""
    patch_clean = dict(patch)
    upsert_strokes = patch_clean.pop("upsert_strokes", None)
    remove_strokes = patch_clean.pop("remove_strokes", None)
    upsert_zones = patch_clean.pop("upsert_zones", None)
    remove_zones = patch_clean.pop("remove_zones", None)

    merged = _deep_merge_dict(cur_dict, patch_clean)
    if upsert_strokes or remove_strokes:
        merged["strokes"] = _apply_named_list_patch(merged.get("strokes") or [], upsert_strokes, remove_strokes)
    if upsert_zones or remove_zones:
        merged["zones"] = _apply_named_list_patch(merged.get("zones") or [], upsert_zones, remove_zones)
    try:
        out = BionicSpec.model_validate(merged)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Niepoprawny patch BionicSpec: {exc}") from exc
    said = patch.get("bionic") or {}
    if "material_purpose" not in said:
        return out
    moved = _follow_purpose(BionicSpec.model_validate(cur_dict), out)
    if said.get("joint_blend_mm") is not None:                       # both sliders in one change: the number the user gave stays
        moved.bionic.joint_blend_mm = out.bionic.joint_blend_mm
    return moved


def _follow_purpose(before: BionicSpec, after: BionicSpec) -> BionicSpec:
    """The slider „what the material is for" on a finished project: the thicknesses follow it, sizes given by the user in words stay."""
    from biotopo.engine import purpose, rounds

    return purpose.follow(before, after, rounds.given_sizes(before, _rounds_words()))


_PREVIEW_VIEWS = ("sheet", "iso", "top", "front", "side", "bottom", "custom")


def _ensure_preview_render(
    include_zones: bool = True,
    tag: str = "latest",
    *,
    view: str = "sheet",
    width: Optional[int] = None,
    height: Optional[int] = None,
    azimuth_deg: Optional[float] = None,
    elevation_deg: Optional[float] = None,
    show_stress: bool = True,
    transparent_bg: bool = False,
    show_axes: bool = True,
    show_title: bool = False,
    annotate_engineering_grid: bool = False,
    lang: str = "pl",
) -> Dict[str, Any]:
    view_norm = str(view or "sheet").strip().lower()
    if view_norm not in _PREVIEW_VIEWS:
        raise HTTPException(
            status_code=400,
            detail=f"Nieznany tryb widoku preview_render={view!r}; dozwolone: {', '.join(_PREVIEW_VIEWS)}.",
        )
    with PIPELINE_LOCK:
        with STATE_LOCK:
            spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
            mesh = STATE.get("latest_mesh")
            mesh_ready = STATE.get("stage_status", {}).get("mesh") == "ready"
            solver_meta = dict(STATE.get("solver_meta") or {})
            print_report = dict(STATE.get("print_report") or {})
            stage = int(STATE.get("active_stage") or 1)
            state_ver = int(STATE.get("state_version") or 0)
            out_name = f"preview_{tag}.png" if view_norm == "sheet" else f"preview_{tag}_{view_norm}.png"
            out_path = RENDERS_DIR / out_name
            is_blueprint = False

        spec_eff = apply_effective_load_direction(spec)
        has_mesh = stage >= 3 and mesh_ready and mesh is not None and len(getattr(mesh, "faces", [])) > 0
        eff_w: Optional[int] = None
        eff_h: Optional[int] = None
        if view_norm != "sheet":
            eff_w = max(320, min(4096, int(width if width is not None else 1920)))
            eff_h = max(320, min(4096, int(height if height is not None else 1080)))
            is_blueprint = not has_mesh
            render_single_highres_view(
                mesh if has_mesh else None,
                out_path,
                view=view_norm,
                width=eff_w,
                height=eff_h,
                azimuth_deg=azimuth_deg,
                elevation_deg=elevation_deg,
                show_stress=show_stress,
                transparent_bg=transparent_bg,
                show_axes=show_axes,
                show_title=show_title,
                spec=spec,
                include_zones=include_zones,
            )
        elif has_mesh:
            render_multiview_sheet(
                mesh,
                out_path,
                project_name=spec.project_name,
                meta={**solver_meta, **print_report},
                zones=spec_eff.zones if include_zones else None,
                strokes=spec_eff.strokes if include_zones else None,
                annotate_engineering_grid=bool(annotate_engineering_grid),
                lang=lang,
            )
        else:
            is_blueprint = True
            render_stage1_blueprint(spec, out_path, lang=lang)

        url = f"/outputs/renders/{out_name}?v={state_ver}_{int(time.time() * 100)}"
        resolved_path = str(out_path.resolve())
        with STATE_LOCK:
            STATE["preview_render_path"] = resolved_path
            STATE["preview_render_url"] = url
        result: Dict[str, Any] = {
            "preview_path": resolved_path,
            "preview_url": url,
            "is_blueprint": is_blueprint,
            "active_stage": stage,
            "project_name": spec.project_name,
            "view": view_norm,
        }
        if view_norm != "sheet":
            result["width"] = eff_w
            result["height"] = eff_h
            try:
                result["preview_png_base64"] = base64.b64encode(out_path.read_bytes()).decode("ascii")
            except Exception:
                pass
        return result


def _ffmpeg_install_hint() -> str:
    if sys.platform == "win32":
        return "winget install Gyan.FFmpeg"
    if sys.platform == "darwin":
        return "brew install ffmpeg"
    return "sudo apt install ffmpeg"


def _tools_status_dict() -> Dict[str, Any]:
    return {
        "freecad_available": freecad_bridge.is_available(),
        "blender_available": blender_bridge.is_available(),
        "ffmpeg_available": bool(get_ffmpeg_binary()),
        "ffmpeg_install_hint": _ffmpeg_install_hint(),
        "ai_backdrop_available": bool(
            os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip()
        ),
    }


def _active_notices(validation: Any, solver_meta: Dict[str, Any]) -> List[Dict[str, str]]:
    """Notices about the current project (caller holds STATE_LOCK): spec, body, finished-body check, precast split."""
    split = STATE.get("precast_notices")
    if not (isinstance(split, dict) and split.get("mesh_id") == id(STATE.get("latest_mesh"))):
        split = None                                                  # the split belongs to an older body
    fc = solver_meta.get("final_check")
    unknown = {"notices": [check_choice.not_checked_notice()]} if STATE.get("latest_mesh") is not None and fc is None and CHECK_PROGRESS.get("state") not in ("running", "waiting") else None
    return collect_notices(unknown, validation, solver_meta, fc, split)


def _state_response() -> Dict[str, Any]:
    with STATE_LOCK:
        spec: BionicSpec = STATE["current_spec"]
        last_val = STATE.get("last_validation")
        invalid_spec = isinstance(last_val, dict) and not bool(last_val.get("ok", True))
        sm_out = check_choice.told(STATE["solver_meta"] or {}, STATE.get("latest_mesh") is not None)
        res_flag = _compute_result_flag(invalid_spec, sm_out, spec)
        if res_flag == "disconnected":
            sm_out["strength_target_met"] = False
        return {
            "spec": spec.model_dump(),
            "project_mark": _project_mark(spec),                      # version of the project itself; `state_version` also counts progress and results
            "state_version": STATE["state_version"],
            "startup_version": STATE.get("startup_version"),          # as long as both are the same, the body is the example the program built for itself
            "active_stage": STATE["active_stage"],
            "stage_status": dict(STATE["stage_status"]),
            "stage_timings": dict(STATE["stage_timings"]),
            "pace": _pace(),
            "validation": last_val,
            "result_flag": res_flag,
            "notices": _active_notices(last_val, sm_out),
            "forces": counted(spec, sm_out.get("final_check")),
            "body_source": _body_source(spec, checked=bool(sm_out.get("final_check")) and not (sm_out.get("final_check") or {}).get("error")),
            "sketch": _sketch_on_screen(spec),
            "solver_meta": sm_out,
            "print_report": STATE["print_report"],
            "bed_fit": STATE["bed_fit"],
            "split_report": STATE["split_report"],
            "split_settings": _split_settings(spec),
            "formwork_report": sm_out.get("formwork_report") if isinstance(sm_out, dict) else None,
            "last_provider": STATE["last_provider"],
            "active_project_id": STATE.get("active_project_id"),
            "active_project_name": STATE.get("active_project_name"),
            "ai_warning": STATE["ai_warning"],
            "ai_fallback": bool(STATE.get("ai_fallback")),
            "unavailable_tools": _unavailable_tools(spec, sm_out),
            "view_request": STATE.get("view_request"),
            "concept_card": STATE.get("concept_card"),
            "presets": {k: v.project_name for k, v in PRESETS.items()},
            "preset_meta": PRESET_CATEGORIES,
            "printer_presets": list_all_printer_profiles(WORKSPACE_DIR / "workspace"),
            "materials": {k: v.model_dump() for k, v in MATERIALS.items()},
            "coating_materials": {k: v.model_dump() for k, v in COATING_MATERIALS.items()},
            "coating_baths": {k: v.model_dump() for k, v in COATING_BATHS.items()},
            "fill_materials": {k: v.model_dump() for k, v in FILL_MATERIALS.items()},
            "reinforcements": {k: v.model_dump() for k, v in REINFORCEMENTS.items()},
            "gravity_presets": GRAVITY_PRESETS,
            "ai_status": ai_router.get_status(),
            "tools": _tools_status_dict(),
            "stl_url": STATE["stl_url"],
            "stress_ply_url": STATE["stress_ply_url"],
            "fem_preview_url": STATE["fem_preview_url"],
            "preview_render_url": STATE.get("preview_render_url"),
            "preview_render_path": STATE.get("preview_render_path"),
            "ai_last_history": list(STATE.get("ai_last_history") or []),
            "references": [_decorate_reference(r) for r in list_recent_references(REFERENCES_DIR, limit=12)],
            "activity_version": int(STATE.get("activity_version") or 0),
            "active_operation": dict(STATE["active_operation"]) if isinstance(STATE.get("active_operation"), dict) else None,
            "activity_log": list(STATE.get("activity_log") or [])[:25],
            "active_ai_job": _get_active_ai_job_snapshot(),
            "mcp_status": _get_mcp_status_snapshot(),
            "hardware": detect_host_hardware(),
            "versions": [
                {
                    "version_id": v["version_id"],
                    "parent_version_id": v.get("parent_version_id"),
                    "created_at": v.get("created_at"),
                    "kind": v.get("kind"),
                    "prompt": v.get("prompt"),
                    "diff_from_parent": v.get("diff_from_parent"),
                    "metrics": v.get("metrics"),
                }
                for v in list(STATE.get("version_history") or [])
            ],
            "current_version_id": STATE.get("current_version_id"),
            "last_auto_plan": STATE.get("last_auto_plan"),
            "effective_fem_material": describe_effective_fem_material(STATE["current_spec"]),
            "generation_stages": list(STATE.get("generation_stages") or []),
        }


OPENAPI_TAGS = [
    {"name": "System & Schematy", "description": "Diagnostyka serwera, schemat BionicSpec, katalog materiałów, drukarek i presetów."},
    {"name": "Specyfikacja & Presety", "description": "Pobieranie, podmiana, walidacja i częściowa aktualizacja aktywnego modelu BionicSpec."},
    {"name": "Rurociąg 4-Etapowy", "description": "Sterowanie krokowe: Etap 1 Layout -> Etap 2 MES 3D -> Etap 3 Siatka HD -> Etap 4 Druk 3D."},
    {"name": "Automatyzacja & Batch", "description": "Jednoetapowy punkt wejścia `/api/pipeline/run` do automatycznej obsługi przez zewnętrzne programy."},
    {"name": "AI & Media", "description": "Generacja projektów AI, wieloiteracyjna pętla Krytyka, referencje foto/wideo oraz skrzynka Antigravity MCP."},
    {"name": "Wymiana AI (OpenClaw / Agenty)", "description": "Uniwersalny protokół wymiany danych `biotopo.ai_exchange.v1` dla OpenClaw, Antigravity, botów i asystentów AI."},
    {"name": "Koncepcja", "description": "Procedura projektowa z bramkami (dowód zamiast deklaracji) i karta koncepcji w jednym pliku HTML, PL i EN."},
    {"name": "Projekty", "description": "Zapis, lista, otwieranie i usuwanie projektów `.biotop.json` na serwerze."},
    {"name": "Eksport & CAD", "description": "Pobieranie siatek STL/OBJ/PLY/ZIP oraz mosty FreeCAD (.FCStd/.STEP) i Blender (.blend)."},
    {"name": "Atlas", "description": "Dane dla ekranu Atlas: bryła, części, linie sił i pochodzenie kształtu."},
    {"name": "Dokumentacja", "description": "Wbudowana instrukcja użytkownika i dokumentacja klienta API offline."},
]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    startup_spec, startup_provider, startup_stage = _build_startup_spec()
    _run_to_stage(startup_spec, target_stage=startup_stage, provider_label=startup_provider, force_reset=True)
    STATE["startup_version"] = STATE["state_version"]
    yield


app = FastAPI(
    title="BIOTOP - Stwarzanie Organiczne (REST API & 4-Stage CAD/FEM Engine)",
    version=__version__,
    description=(
        "Interfejs HTTP REST / OpenAPI dla **BioTop Studio (BIOTOP)**.\n\n"
        "Pozwala zewnętrznym programom, skryptom Python/Node/Bash oraz systemom CAD/CAM sterować "
        "4-etapowym potokiem bionicznego projektowania (Layout -> Hex8 MES 3D -> Siatka HD & B-Rep -> DfAM/Podział 3D), "
        "uruchamiać pętle AI oraz pobierać pliki STL, OBJ, PLY, STEP, .blend i paczki ZIP.\n\n"
        "- Instrukcja offline w aplikacji: `/help`\n"
        "- Dokumentacja OpenAPI: `/docs` oraz `/redoc`\n"
        "- Opcjonalne uwierzytelnianie: ustaw zmienną `BIOTOPO_API_KEY` i przekazuj nagłówek `X-API-Key` lub `Authorization: Bearer <klucz>`."
    ),
    openapi_tags=OPENAPI_TAGS,
    lifespan=lifespan,
)


from biotopo.alive import follow_flair
from biotopo.web.atlas import router as atlas_router
from biotopo.web.atlas_touch import router as atlas_touch_router
from biotopo.web.garden_api import router as garden_router
from biotopo.web.mending_api import router as mending_router
from biotopo.web.atlas_live import begin_rounds, keep_round, note_rounds, router as atlas_live_router
from biotopo.web.chat_road import router as chat_router
from biotopo.web.host_guard import is_host_allowed, refusal
from biotopo.web.public_sandbox import (
    CURRENT_BYOK,
    CURRENT_SESSION_ID,
    SESSION_COOKIE_NAME,
    SESSION_HEADER_NAME,
    DemoSessionRegistry,
    extract_byok_context,
    get_compute_semaphore,
    is_blocked_in_demo,
    is_public_demo_enabled,
    sanitize_public_payload,
    uses_compute_queue,
)

app.include_router(atlas_router)
app.include_router(atlas_live_router)
app.include_router(mending_router)
app.include_router(atlas_touch_router)
app.include_router(garden_router)
app.include_router(chat_router)
DEMO_SESSIONS = DemoSessionRegistry(REPO_ROOT / "workspace" / "sessions")


@app.middleware("http")
async def _api_key_auth_middleware(request: Request, call_next):
    path = request.url.path
    demo_mode = is_public_demo_enabled()
    if demo_mode and is_blocked_in_demo(path, request.method):
        return JSONResponse(
            status_code=403,
            content={
                "detail": "Endpoint wyłączony w trybie publicznego demo (BIOTOP_PUBLIC_DEMO=1).",
                "path": path,
            },
        )

    expected = os.getenv("BIOTOPO_API_KEY", "").strip()
    is_protected = (
        (path.startswith("/api/") and path != "/api/health")
        or path == "/outputs"
        or path.startswith("/outputs/")
        or path == "/ai_references"
        or path.startswith("/ai_references/")
        or path in ("/docs", "/redoc", "/openapi.json")
        or path.startswith("/docs/")
        or path.startswith("/redoc/")
    )
    if expected and is_protected and request.method != "OPTIONS":
        provided = (request.headers.get("X-API-Key") or "").strip()
        if not provided:
            auth_hdr = (request.headers.get("Authorization") or "").strip()
            if auth_hdr.lower().startswith("bearer "):
                provided = auth_hdr[7:].strip()
        if not provided or not hmac.compare_digest(provided, expected):
            return JSONResponse(
                status_code=401,
                content={
                    "detail": (
                        "Nieprawidłowy lub brakujący klucz API "
                        "(użyj nagłówka X-API-Key albo Authorization: Bearer <klucz>; klucz w adresie strony nie działa, bo zostaje w historii i w logach). "
                        "/ Missing or invalid API key (use the header X-API-Key or Authorization: Bearer <key>; a key in the address is not accepted, because it stays in the history and in logs)."
                    )
                },
            )
    client_hdr = (request.headers.get("X-Biotopo-Client") or "").strip().lower()
    tool_hdr = (request.headers.get("X-Biotopo-Tool") or "").strip()
    if client_hdr == "antigravity_mcp":
        now_ep = time.time()
        with STATE_LOCK:
            STATE["mcp_last_seen_epoch"] = now_ep
            STATE["mcp_last_seen_at"] = time.strftime("%H:%M:%S")
            STATE["mcp_last_tool"] = tool_hdr or request.url.path
            STATE["mcp_call_count"] = int(STATE.get("mcp_call_count") or 0) + 1
    tok_client = _REQUEST_CLIENT.set(client_hdr)
    tok_tool = _REQUEST_TOOL.set(tool_hdr)
    tok_byok = CURRENT_BYOK.set(extract_byok_context(request.headers))
    tok_sess = None
    demo_sess = None
    acquired_sem = None
    if demo_mode:
        DEMO_SESSIONS.cleanup_expired()
        raw_sid = request.headers.get(SESSION_HEADER_NAME) or request.cookies.get(SESSION_COOKIE_NAME)
        demo_sess = DEMO_SESSIONS.get_or_create(raw_sid)
        tok_sess = CURRENT_SESSION_ID.set(demo_sess.session_id)
        if uses_compute_queue(path, request.method):
            sem = get_compute_semaphore()
            if not sem.acquire(blocking=False):
                CURRENT_BYOK.reset(tok_byok)
                CURRENT_SESSION_ID.reset(tok_sess)
                _REQUEST_TOOL.reset(tok_tool)
                _REQUEST_CLIENT.reset(tok_client)
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Kolejka obliczeń demo jest pełna — spróbuj ponownie za kilka sekund."},
                )
            acquired_sem = sem
    try:
        response = await call_next(request)
        if demo_mode:
            if demo_sess is not None:
                response.headers[SESSION_HEADER_NAME] = demo_sess.session_id
                response.set_cookie(
                    SESSION_COOKIE_NAME,
                    demo_sess.session_id,
                    httponly=True,
                    samesite="lax",
                    max_age=7200,
                )
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
            response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response
    finally:
        if acquired_sem is not None:
            acquired_sem.release()
        if tok_sess is not None:
            CURRENT_SESSION_ID.reset(tok_sess)
        CURRENT_BYOK.reset(tok_byok)
        _REQUEST_TOOL.reset(tok_tool)
        _REQUEST_CLIENT.reset(tok_client)


# Domyślnie tylko własny adres (same-origin): UI Studio działa bez CORS, a obca strona otwarta
# w przeglądarce nie może wołać API na localhost (kasowanie projektów, zlecenia AI na limitach).
# Dodatkowe frontendy: BIOTOPO_CORS_ORIGINS="http://localhost:3000,..."; dawne zachowanie: BIOTOPO_CORS_ORIGINS="*".
_cors_raw = os.getenv("BIOTOPO_CORS_ORIGINS", "").strip()
_cors_origins = [o.strip().rstrip("/") for o in _cors_raw.split(",") if o.strip()]
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _get_that_changes(request: Request) -> bool:
    """Two addresses change the program although they are GET (kept for programs that use them): taking a task and cutting windows by the stress map."""
    path = request.url.path.rstrip("/")
    return path in ("/api/ai/pending_task", "/api/ai/exchange/task") and "claim" in request.query_params or path == "/api/plate_stress_map" and bool(request.query_params)


@app.middleware("http")
async def _cross_origin_write_guard(request: Request, call_next):
    """Blokuje zapisy z obcych stron (CSRF): CORS nie zatrzymuje „prostych” POST-ów (formularz, multipart). Najpierw sprawdza, czy sam adres serwera jest znany (`host_guard`)."""
    host = request.headers.get("host") or ""
    if not is_host_allowed(host) and not os.getenv("BIOTOPO_API_KEY", "").strip() and not is_public_demo_enabled():
        said = refusal(host)
        if "text/html" in (request.headers.get("accept") or "") and not request.url.path.startswith("/api/"):
            return HTMLResponse(f'<!doctype html><meta charset="utf-8"><title>BioTop Studio</title><p>{html_lib.escape(said["pl"])}</p><p lang="en">{html_lib.escape(said["en"])}</p>', status_code=403)
        return JSONResponse(status_code=403, content={"detail": said})
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if "*" not in _cors_origins and (request.method not in _SAFE_METHODS or _get_that_changes(request)):
        own = f"{request.url.scheme}://{request.headers.get('host', '')}"
        if not origin:                                               # a browser may leave out Origin; programs send none of these headers
            page = urlsplit((request.headers.get("referer") or "").strip())
            origin = f"{page.scheme}://{page.netloc}" if page.netloc else ""
            if not origin and (request.headers.get("sec-fetch-site") or "").strip().lower() == "cross-site":
                origin = "?"
        if origin and origin != own and origin not in _cors_origins:
            return JSONResponse(
                status_code=403,
                content={"detail": f"Żądanie z obcej strony ({origin}) zablokowane. Dopisz ją do BIOTOPO_CORS_ORIGINS."},
            )
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

_outputs_static = StaticFiles(directory=str(OUTPUT_DIR))


class _ScreenFiles(StaticFiles):
    """Files of the page. The browser asks every time whether they changed (ETag), so an update never mixes old and new modules."""

    async def get_response(self, path: str, scope: Any) -> Any:
        res = await super().get_response(path, scope)
        res.headers.setdefault("Cache-Control", "no-cache")
        return res


_static_files = _ScreenFiles(directory=str(STATIC_DIR))
_refs_static = StaticFiles(directory=str(REFERENCES_DIR))
app.mount("/outputs", _outputs_static, name="outputs")
app.mount("/static", _static_files, name="static")
app.mount("/ai_references", _refs_static, name="ai_references")


def _refresh_static_mount(sf: StaticFiles, new_dir: Path) -> None:
    sf.directory = str(new_dir)
    sf.all_directories = sf.get_directories(sf.directory, sf.packages)
    sf.config_checked = False


def reset_state(run_pipeline: bool = False) -> None:
    """Przywraca czysty stan początkowy w pamięci oraz opróżnia kolejkę zadań AI."""
    with JOBS_LOCK:
        for job in AI_JOBS.values():
            if job.get("status") in ("running", "awaiting_antigravity"):
                job["cancel_requested"] = True
        AI_JOBS.clear()
    with VARIANTS_LOCK:
        VARIANT_BATCHES.clear()
    with PIPELINE_LOCK:
        startup_spec, startup_provider, startup_stage = _build_startup_spec()
        with STATE_LOCK:
            STATE.update(
                {
                    "current_spec": startup_spec,
                    "state_version": 0,
                    "active_stage": startup_stage,
                    "stage_status": {
                        "layout": "pending",
                        "fem": "pending",
                        "mesh": "pending",
                        "print_prep": "pending",
                    },
                    "stage_timings": {},
                    "cached_fem": None,
                    "mesh_key": None,
                    "latest_mesh": None,
                    "solver_meta": {},
                    "print_report": {},
                    "bed_fit": None,
                    "split_report": None,
                    "last_provider": startup_provider,
                    "ai_warning": None,
                    "ai_fallback": False,
                    "last_validation": None,
                    "stl_url": None,
                    "stress_ply_url": None,
                    "fem_preview_url": None,
                    "preview_render_url": None,
                    "preview_render_path": None,
                    "ai_last_history": [],
                    "cad_files": {},
                    "blender_files": {},
                    "activity_version": 0,
                    "active_operation": None,
                    "activity_log": [],
                    "mcp_last_seen_epoch": None,
                    "mcp_last_seen_at": None,
                    "mcp_last_tool": None,
                    "mcp_call_count": 0,
                    "version_history": [],
                    "current_version_id": None,
                    "last_auto_plan": None,
                    "generation_stages": [],
                    "external_body_id": None,
                    "check_lines": None,
                    "view_request": None,
                    "view_snapshot": None,
                    "concept_card": None,
                }
            )
            _cleanup_stale_formwork_zip()
            _cleanup_stale_tensegrity_zip()
        if run_pipeline:
            _run_to_stage(
                startup_spec,
                target_stage=startup_stage,
                provider_label=startup_provider,
                force_reset=True,
            )


def configure_workspace(workspace_dir: Path, *, reset_ai_inbox: bool = False) -> Path:
    """Przekierowuje wszystkie ścieżki robocze aplikacji (workspace/outputs/references) i montowania StaticFiles."""
    global WORKSPACE_DIR, OUTPUT_DIR, RENDERS_DIR, PROJECTS_DIR, VARIANTS_DIR, RECIPES_DIR, REFERENCES_DIR
    global ai_router, freecad_bridge, blender_bridge

    ws = Path(workspace_dir).resolve()
    out_dir = ws / "workspace" / "outputs"
    renders_dir = out_dir / "renders"
    projects_dir = out_dir / "projects"
    variants_dir = out_dir / "variants"
    recipes_dir = out_dir / "recipes"
    refs_dir = ws / "workspace" / "ai_references"
    for d in (out_dir, renders_dir, projects_dir, variants_dir, recipes_dir, refs_dir):
        d.mkdir(parents=True, exist_ok=True)

    with PIPELINE_LOCK:
        WORKSPACE_DIR = ws
        OUTPUT_DIR = out_dir
        RENDERS_DIR = renders_dir
        PROJECTS_DIR = projects_dir
        VARIANTS_DIR = variants_dir
        RECIPES_DIR = recipes_dir
        REFERENCES_DIR = refs_dir
        ai_router = AIRouter(ws)
        if reset_ai_inbox and ai_router.active_task_path.exists():
            ai_router.active_task_path.unlink()
        freecad_bridge = FreeCADBridge(ws)
        blender_bridge = BlenderBridge(ws)
        _refresh_static_mount(_outputs_static, OUTPUT_DIR)
        _refresh_static_mount(_refs_static, REFERENCES_DIR)
        reset_state(run_pipeline=False)
    return ws


def _resolve_refs_http(reference_ids: Optional[List[str]]) -> List[Path]:
    """Waliduje i rozwiązuje identyfikatory referencji w obrebie REFERENCES_DIR (HTTP 400 przy błędzie)."""
    try:
        return resolve_reference_paths(list(reference_ids or []), REFERENCES_DIR)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Nieprawidłowy identyfikator referencji: {exc}") from exc


class PromptRequest(BaseModel):
    prompt: str
    provider: str = "heuristic_bionic"
    model_name: Optional[str] = None
    effort: str = "high"
    refine: bool = False
    stop_at_stage: int = 4
    reference_ids: List[str] = Field(default_factory=list)
    design_preferences: Optional[Dict[str, Any]] = None
    allow_invalid_spec: bool = False


class StartAIJobRequest(BaseModel):
    prompt: str
    provider: str = "claude_cli"
    model_name: Optional[str] = None
    effort: str = "high"
    max_iterations: int = 3
    force_full_iterations: bool = True
    refine: bool = False
    stop_at_stage: int = 4
    reference_ids: List[str] = Field(default_factory=list)
    critic_provider: Optional[str] = None
    critic_model: Optional[str] = None
    critic_effort: Optional[str] = Field(default=None, description="How long the critic thinks: low, medium, high, xhigh, max; None: as long as the one who builds")
    architect_provider: Optional[str] = None
    architect_model: Optional[str] = None
    design_preferences: Optional[Dict[str, Any]] = None


class AntigravityDispatchRequest(BaseModel):
    prompt: str
    model_name: str = "auto_hybrid"
    effort: str = "xhigh"
    max_iterations: int = 3
    force_full_iterations: bool = True
    refine: bool = False
    reference_ids: List[str] = Field(default_factory=list)
    critic_provider: Optional[str] = None
    critic_model: Optional[str] = None
    design_preferences: Optional[Dict[str, Any]] = None
    target_assistant: str = "antigravity"


class CompleteTaskRequest(BaseModel):
    status: str = "completed"
    notes: str = ""
    critic_review: Optional[Dict[str, Any]] = None
    strict: bool = Field(
        default=True,
        description="True: odrzuć specyfikację niespełniającą walidacji kodem HTTP 422 zamiast liczyć dalej.",
    )
    assistant_name: Optional[str] = None


class AIExchangeImportRequest(BaseModel):
    spec: Optional[Dict[str, Any]] = None
    patch: Optional[Dict[str, Any]] = None
    raw_text: Optional[str] = None
    assistant_name: str = "external_ai"
    stop_at_stage: int = Field(default=4, ge=1, le=4)
    validate_only: bool = False
    render_preview: bool = True
    include_preview_base64: bool = False
    complete_pending_task: bool = False
    task_status: str = "completed"
    notes: str = ""
    critic_review: Optional[Dict[str, Any]] = None
    strict: bool = Field(
        default=True,
        description="True: odrzuć specyfikację niespełniającą walidacji kodem HTTP 422 zamiast liczyć dalej.",
    )


class AIExchangeTaskRequest(BaseModel):
    prompt: str
    target_assistant: str = "any"
    model_name: str = "auto_hybrid"
    effort: str = "xhigh"
    max_iterations: int = Field(default=3, ge=1, le=8)
    force_full_iterations: bool = True
    refine: bool = False
    reference_ids: List[str] = Field(default_factory=list)
    critic_provider: Optional[str] = None
    critic_model: Optional[str] = None
    design_preferences: Optional[Dict[str, Any]] = None


class CritiqueRequest(BaseModel):
    prompt: str
    critic_provider: str = "claude_cli"
    critic_model: Optional[str] = None
    effort: str = "high"
    reference_ids: List[str] = Field(default_factory=list)
    design_preferences: Optional[Dict[str, Any]] = None


class PatchSpecRequest(BaseModel):
    patch: Dict[str, Any]
    stop_at_stage: int = 1
    provider_label: str = "Antigravity MCP (Patch)"


class LayoutStageRequest(BaseModel):
    spec: Optional[BionicSpec] = None
    target_size_mm: Optional[Tuple[float, float, float]] = None
    uniform_scale: Optional[float] = None
    preserve_bolt_holes: bool = True


SplitStyleLiteral = Literal[
    "grown_bud",
    "grown_liana",
    "grown_calyx",
    "grown_smooth",
    "grown_suture",
    "flat",
    "bio_wave_2d",
    "cranial_suture",
    "organic_dovetail",
    "scarf_wave",
    "voussoir_wedge",
    "osteomorphic_tia",
    "condyle_tendon",
    "tapered_dovetail",
    "branch_bayonet",
    "locking_suture",
]
SplitModeLiteral = Literal["auto", "manual", "mix"]


class CutPlace(BaseModel):
    model_config = {"extra": "forbid"}
    point_mm: Tuple[float, float, float] = Field(description="Punkt na gałęzi, w osiach modelu; cięcie idzie w poprzek tej gałęzi")
    joint: Literal["auto", "grown_bud", "grown_liana", "grown_calyx", "grown_smooth", "grown_suture", "bio_wave_2d", "flat"] = "auto"
    cut: Optional[int] = Field(default=None, ge=0, le=99, description="Numer cięcia z propozycji programu: miejsca o tym samym numerze leżą na jednej płaszczyźnie, a cięcia idą po kolei, każde przez swój kawałek")
    normal: Optional[Tuple[float, float, float]] = Field(default=None, description="Kierunek gałęzi w tym miejscu (z propozycji programu); bez tego program znajduje go sam")
    clearance_mm: Optional[float] = Field(default=None, ge=0.05, le=0.6, description="Luz tylko w tym miejscu; bez tego: seam_clearance_mm")
    look: Optional[Literal["visible", "hidden"]] = Field(default=None, description="Wygląd szwu tylko w tym miejscu; bez tego: seam_look")
    slide_direction: Optional[Tuple[float, float, float]] = Field(default=None, description="Kierunek, w którym część wsuwa się do gniazda (szew pancerza)")


class BoneCore(BaseModel):
    model_config = {"extra": "forbid"}
    strength: float = Field(default=0.5, ge=0.0, le=1.0, description="0 = lżej, 1 = mocniej: gęstość środka i grubość skóry")
    cortical_shell_mm: Optional[float] = Field(default=None, ge=0.8, le=20.0, description="Grubość skóry [mm]; bez tego dobiera program")
    trabecular_porosity: Optional[float] = Field(default=None, ge=0.1, le=0.8, description="Udział pustego w najmniej obciążonych miejscach; bez tego wynika ze strength")
    trabecular_scale_mm: Optional[float] = Field(default=None, ge=2.0, le=60.0, description="Wielkość oczek [mm]; bez tego dobiera program do grubości części")


def _bone_choice(raw: Any) -> Any:
    """`true` means the middle with the settings of the program, `false` means none."""
    return {} if raw is True else None if raw is False else raw


BoneCoreField = Annotated[Optional[BoneCore], BeforeValidator(_bone_choice)]
BONE_CORE_ABOUT = "Środek jak w kości w częściach do druku: pusto tam, gdzie siły są małe, pełno przy łączeniach, śrubach i w cienkich szyjkach. true albo {strength 0..1, ...}. Drukować ze 100% wypełnienia. Bez split_for_bed: cała bryła w jednej części"


class PrintPrepRequest(BaseModel):
    spec: Optional[BionicSpec] = None
    split_for_bed: bool = False
    add_dowel_pins: bool = True
    printer_profile: Optional[str] = None
    split_style: SplitStyleLiteral = "bio_wave_2d"
    seam_clearance_mm: Optional[float] = Field(default=None, ge=0.0, le=0.6, description="Jeden luz dla wszystkich szwów, mm. Bez tego: kalibracja drukarki, a gdy jej nie ma, 0,10 w łączeniach wyrastających z formy i 0,20 w falach, płaskich cięciach i podziale jednym stylem")
    stress_guided: bool = True
    custom_cut_axis: Optional[Literal["x", "y", "z"]] = None
    custom_cut_offset_mm: Optional[float] = None
    custom_cut_points: Optional[List[Tuple[float, float, float]]] = None
    auto_lay_flat: bool = True
    split_trigger: Literal["bed_overflow", "intentional_modular"] = "bed_overflow"
    target_modules: Optional[int] = Field(default=None, ge=2, le=15)
    grid_divisions: Optional[Tuple[int, int]] = None
    joinery_target: Optional[Literal["direct_print", "segmented_formwork"]] = None
    wedge_angle_deg: Optional[float] = Field(default=None, ge=3.0, le=12.0)
    tendon_diameter_mm: float = Field(default=4.5, ge=1.0, le=20.0)
    engrave_part_numbers: bool = True
    verify_assembly: bool = True
    skeleton: Optional[Any] = None
    split_mode: Optional[SplitModeLiteral] = Field(
        default=None, description="Cięcie i łączenie każdej gałęzi osobno: auto = program dobiera łączenie do miejsca i mówi dlaczego, manual = split_style, mix = mix_styles. Bez tego pola: jeden styl na całą bryłę, jak w 1.5."
    )
    mix_styles: Optional[List[SplitStyleLiteral]] = None
    allow_substitute: bool = Field(default=False, description="manual / mix: tam, gdzie wybrane łączenie nie pasuje, daj łączenie na klej dobrane przez program zamiast odmowy")
    swell_seams: bool = Field(default=False, description="Zgrubienie gałęzi przy szwach, jak nasada kości. Dodaje materiał; objętość jest w notices")
    seam_look: Literal["visible", "hidden"] = Field(default="visible", description="visible = płatki widać na skórze; hidden = płatki pąka, liany i kielicha zostają w środku, na zewnątrz jedna spokojna linia. Gdzie się nie da, szew zostaje widoczny, a powód jest w seams[].visible_because")
    cut_places: Optional[List[CutPlace]] = Field(default=None, max_length=60, description="Cięcia w poprzek wskazanych gałęzi zamiast cięć programu; gałąź trzymana z dwóch stron potrzebuje dwóch punktów")
    bone_core: BoneCoreField = Field(default=None, description=BONE_CORE_ABOUT)
    background: bool = Field(default=False, description="Odpowiedz od razu numerem i licz w tle; postęp i koniec: GET /api/split/progress?id=…. To samo zlecenie wysłane drugi raz dostaje ten sam numer, nic nie liczy się od nowa")
    allow_deviations: bool = Field(default=False, description="Styl na całą bryłę: oddaj też części z odchyleniami (za duże na stół, dodany materiał, kolizja), nazwanymi w ostrzeżeniach")


class VariantsGenerateRequest(BaseModel):
    spec: Optional[BionicSpec] = None
    variants: Optional[List[Dict[str, Any]]] = None
    mesh_quality: Literal["draft", "standard"] = "draft"
    resolution_preset: Literal["local_fast", "local_rtx3060"] = "local_fast"
    use_genetic: bool = False
    prompt: Optional[str] = None
    from_prompt: bool = False
    provider: Optional[str] = None
    model_name: Optional[str] = None
    effort: Optional[str] = None
    reference_ids: List[str] = Field(default_factory=list)


class GeneticEvolveRequest(BaseModel):
    spec: Optional[BionicSpec] = None
    population_size: Optional[int] = Field(None, ge=4, le=16)
    generations: Optional[int] = Field(None, ge=1, le=10)
    mutation_rate: Optional[float] = Field(None, ge=0.05, le=0.8)
    stop_at_stage: int = Field(3, ge=2, le=4)


class VariantSelectRequest(BaseModel):
    batch_id: str
    variant_id: str
    run_hd: bool = True
    target_quality: Literal["draft", "standard", "high", "ultra"] = "high"


class VariantsBreedRequest(BaseModel):
    batch_id: Optional[str] = None
    variant_id_a: Optional[str] = None
    variant_a: Optional[str] = None
    variant_id_b: Optional[str] = None
    variant_b: Optional[str] = None
    weight_a: float = 0.5
    spec_a: Optional[Dict[str, Any]] = None
    spec_b: Optional[Dict[str, Any]] = None
    mesh_quality: Literal["draft", "standard"] = "draft"
    resolution_preset: Literal["local_fast", "local_rtx3060"] = "local_fast"


class SubscriptionPacketRequest(BaseModel):
    prompt: str
    refine: bool = False
    model_name: Optional[str] = None
    effort: str = "high"
    max_iterations: int = 3
    reference_ids: List[str] = Field(default_factory=list)
    design_preferences: Optional[Dict[str, Any]] = None


class ImportJsonRequest(BaseModel):
    json_text: str
    stop_at_stage: int = 4
    provider_label: str = "Most Subskrypcyjny (Antigravity / Web JSON)"
    as_refinement: bool = False
    prompt_note: str = ""
    strict: bool = False
    own_settings: Optional[Dict[str, Any]] = Field(default=None, description="All the settings on the user's screen: they win with what the chat wrote")
    from_file: bool = Field(default=False, description="A project file opened by the user, not an answer of an AI: the choice saved in it (`optimizer.final_check`) counts")


class PipelineRunRequest(BaseModel):
    spec: Optional[BionicSpec] = None
    preset_id: Optional[str] = None
    prompt: Optional[str] = None
    provider: str = "heuristic_bionic"
    model_name: Optional[str] = None
    effort: str = "high"
    refine: bool = False
    reference_ids: List[str] = Field(default_factory=list)
    design_preferences: Optional[Dict[str, Any]] = None
    patch: Optional[Dict[str, Any]] = None
    target_size_mm: Optional[Tuple[float, float, float]] = None
    uniform_scale: Optional[float] = None
    preserve_bolt_holes: bool = True
    stop_at_stage: int = 4
    printer_profile: Optional[str] = None
    split_for_bed: bool = False
    add_dowel_pins: bool = True
    split_style: SplitStyleLiteral = "bio_wave_2d"
    split_mode: Optional[SplitModeLiteral] = None
    mix_styles: Optional[List[SplitStyleLiteral]] = None
    allow_substitute: bool = False
    seam_look: Literal["visible", "hidden"] = "visible"
    bone_core: BoneCoreField = Field(default=None, description=BONE_CORE_ABOUT)
    seam_clearance_mm: Optional[float] = Field(default=None, ge=0.0, le=0.6, description="Jeden luz dla wszystkich szwów, mm. Bez tego: kalibracja drukarki, a gdy jej nie ma, 0,10 w łączeniach wyrastających z formy i 0,20 w falach, płaskich cięciach i podziale jednym stylem")
    stress_guided: bool = True
    provider_label: Optional[str] = None
    render_preview: bool = False
    include_zones: bool = True
    export_freecad: bool = False
    export_blender: bool = False
    include_full_state: bool = False
    strict: bool = Field(
        default=True,
        description="True: stop with HTTP 422 when the spec fails validation (validation.ok=false) instead of computing it anyway.",
    )
    force_rebuild: bool = Field(
        default=False,
        description="Force full Stage 2 FEM & Stage 3 Mesh recomputation even when cache keys match.",
    )


@app.get("/studio", response_class=HTMLResponse, include_in_schema=False)
def index() -> HTMLResponse:
    """The full screen with every setting. The program opens with the Atlas (`atlas.py`); both show the same project."""
    index_file = STATIC_DIR / "index.html"
    if not index_file.is_file():
        raise HTTPException(status_code=404, detail="Brak strony startowej (index.html).")
    return HTMLResponse(index_file.read_text(encoding="utf-8"))


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    icon_file = STATIC_DIR / "biotop-icon.svg"
    if not icon_file.is_file():
        raise HTTPException(status_code=404, detail="Brak ikony favicon.")
    return FileResponse(icon_file, media_type="image/svg+xml")


@app.get("/help", response_class=HTMLResponse, tags=["Dokumentacja"])
def help_page() -> HTMLResponse:
    help_file = STATIC_DIR / "help.html"
    if not help_file.is_file():
        raise HTTPException(status_code=404, detail="Brak strony pomocy (help.html).")
    return HTMLResponse(help_file.read_text(encoding="utf-8"))


def _resolve_doc_path(pl_name: str, en_name: str, lang: str = "pl") -> Path:
    use_en = str(lang or "pl").strip().lower().startswith("en")
    primary = DOCS_DIR / (en_name if use_en else pl_name)
    if primary.is_file():
        return primary
    fallback = DOCS_DIR / pl_name
    if fallback.is_file():
        return fallback
    raise HTTPException(status_code=404, detail=f"Nie znaleziono dokumentu {primary.name}.")


def _doc_response(pl_name: str, en_name: str, lang: str = "pl", download: bool = False) -> PlainTextResponse:
    doc_path = _resolve_doc_path(pl_name, en_name, lang)
    headers: Dict[str, str] = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{doc_path.name}"'
    return PlainTextResponse(
        doc_path.read_text(encoding="utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers=headers,
    )


@app.get("/api/docs/user-manual", response_class=PlainTextResponse, tags=["Dokumentacja"])
def api_docs_user_manual(lang: str = "pl", download: bool = False) -> PlainTextResponse:
    return _doc_response("INSTRUKCJA_UZYTKOWNIKA.md", "USER_GUIDE_EN.md", lang, download=download)


@app.get("/api/docs/api-guide", response_class=PlainTextResponse, tags=["Dokumentacja"])
def api_docs_api_guide(lang: str = "pl", download: bool = False) -> PlainTextResponse:
    return _doc_response("INSTRUKCJA_KLIENTA_API.md", "API_CLIENT_GUIDE_EN.md", lang, download=download)


@app.get("/api/docs/ai-assistants", response_class=PlainTextResponse, tags=["Dokumentacja"])
def api_docs_ai_assistants(lang: str = "pl", download: bool = False) -> PlainTextResponse:
    return _doc_response("INSTRUKCJA_ASYSTENTOW_AI.md", "AI_ASSISTANTS_GUIDE_EN.md", lang, download=download)


@app.get("/api/docs/soul", response_class=PlainTextResponse, tags=["Dokumentacja"])
def api_docs_soul(lang: str = "pl", download: bool = False) -> PlainTextResponse:
    return _doc_response("DUSZA_PROJEKTU.md", "PROJECT_SOUL_EN.md", lang, download=download)


@app.get("/llms.txt", response_class=PlainTextResponse, tags=["Dokumentacja"])
def llms_txt() -> PlainTextResponse:
    """Zwięzły przewodnik odkrywania API i protokołu wymiany dla asystentów AI (OpenClaw, Antigravity, Claude)."""
    auth_enabled = bool(os.getenv("BIOTOPO_API_KEY", "").strip())
    lines = [
        "# BIOTOP — BioTop Studio (AI Assistant & OpenClaw Integration)",
        "",
        "> 4-stage bionic 3D CAD, Hex8 FEM topology optimization, DfAM 3D-print preparation, and multi-view PNG preview engine.",
        f"> Version: {__version__}",
        f"> Auth required for /api/* (except /api/health): {'YES (set X-API-Key or Authorization: Bearer <BIOTOPO_API_KEY>)' if auth_enabled else 'NO (open on localhost by default)'}",
        "",
        "## Quick Discovery Endpoints",
        "- GET /api/health — server readiness, active stage, auth status",
        "- GET /api/ai/exchange/manifest — machine-readable AI exchange capabilities (`biotopo.ai_exchange.v1`)",
        "- GET /api/ai/exchange/bundle?include_spec=true&render_preview=true&include_preview_base64=false — export full project state, FEM/DfAM metrics, validation, downloads, and optional 4-view PNG",
        "- POST /api/ai/exchange/import — apply full `BionicSpec`, surgical `patch`, or `raw_text` (including Markdown ```json``` blocks), with optional `validate_only=true` and `complete_pending_task=true`",
        "- GET /api/ai/exchange/task?claim=true&assistant=openclaw — fetch & claim active task from shared AI inbox",
        "- POST /api/ai/exchange/task — enqueue task for external AI assistants",
        "- POST /api/ai/exchange/task/complete — mark active task completed / attach critic_review",
        "- GET /api/ai/assistant/providers — list providers & billing tiers for conversational parameter assistant",
        "- POST /api/ai/assistant/chat — run conversational parameter-tuning turn (sync or async Grok bridge)",
        "- GET /api/ai/assistant/poll/{request_id} — poll asynchronous Grok Bot parameter assistant result",
        "- GET /api/schema — full BionicSpec JSON Schema & valid enums",
        "",
        "## BioTop-Bench, Preview & Advanced FEM (D13–D15)",
        "- GET /api/bench/tasks?category=... & GET /api/bench/tasks/{task_id} — BioTop-Bench 3D physics benchmark catalog (D13)",
        "- POST /api/bench/evaluate & POST /api/bench/leaderboard — evaluate specs against BioTop-Bench tasks & build JSON/Markdown leaderboards (D13)",
        "- POST /api/preview_render?annotate_engineering_grid=true — optional mm grid, zone badges (A1/L1/K1) and hotspot overlay (D14)",
        "- POST /api/final_check — optional `orthotropic_print_axis` (Tsai-Wu FDM), `buckling_modes`, `fatigue_cycles` (Goodman) (D15)",
        "",
        "## Project Soul & Design Scope",
        "- `conceptual` (default): Prelude to future technologies (zero manufacturing constraints — internal bone/TPMS/hollow/FGM structures or free solid monolith without formwork limits).",
        "- `print_3d`: The only mode obeying current 3D printing / formwork manufacturing constraints (bed fit, nozzle, overhangs, drain holes).",
        "- Project Soul (PL / EN): `/api/docs/soul?lang=en` (or `/help?doc=soul&lang=en`)",
        "",
        "## Start here: you design the whole form, the generator makes the body",
        "- 1. GET /api/ai/knowledge?task=<user request>&prompt=1 — the design prompt that the AI on the screen gets and the method. Goals of the user are optional: `design_preferences.priorities` in POST /api/ai/generate and /api/ai/start_job, `priorities` in POST /api/ai/auto_generate; any of daylight, water_snow_runoff, easy_cleaning, simple_smooth, low_material. None is assumed.",
        "- 2. Think how the forces reach the ground and derive the whole form from it and write the project (`BionicSpec`); its character follows from the words of the user. POST /api/ai/exchange/import {spec, stop_at_stage: 3, render_preview: true} — the generator returns the body (GET /api/download/stl) and a picture.",
        "- 3. Look, name 1-3 concrete flaws, correct only those with `patch` (upsert_strokes, remove_strokes, bionic), at least once. 4. POST /api/final_check. 5. Hand over the STL of the generator as it is: the user can go on changing the project.",
        "- Useful things too: `flat_top`, a screw hole (`anchor` zone with `hole_radius`), `flat_base_cut`, `keep_out`, `cutout`, exact sizes in mm. They are no reason for a body of your own.",
        "- MCP: `biotopo_get_design_knowledge(task)`, `biotopo_build_form(project=...)`, corrections `biotopo_build_form(changes=...)`, `biotopo_final_check`.",
        "",
        "## Helper: preview of the force paths",
        "- POST /api/sketch {task: {name, material, surfaces: [{name, x: [from, to], y: [from, to], z, kpa | total_n}], supports: [{box | at + radius, kind: fixed|stands, on: floor|wall_x-|..., screws: [{at, d}]}], loads: [{at, force_n, either_way}], keep_out: [{box}]}} — in seconds: a picture of how the forces run, as bars and flat plates. A hint where ribs and stems should go, not a design and not a skeleton: it knows no shells, arches or ribs.",
        "- POST /api/sketch/{id}/edit changes it, POST /api/sketch/{id}/use {variant, how: body | grow} checks it or grows it when the user wants the sketch itself. GET /api/sketch/schema — schema and the simplest example. MCP: `biotopo_force_sketch`, `biotopo_edit_sketch`, `biotopo_use_sketch`.",
        "",
        "## How to design here (read before drawing any shape)",
        *CORE["en"].splitlines(),
        *look_block("en").splitlines(),
        *process_text("en").splitlines(),
        "For a simple thing (a hook, a holder) use scope `simple`: forces, check, card.",
        "",
        "## Work with gates, from a task to a concept card",
        "- POST /api/concept/start {title, scope: full|simple, author} — returns the procedure and `next`: what to do now and the JSON schema of the proof",
        "- POST /api/concept/{id}/step (multipart: step, data = JSON, files = pictures, skip = reason) — passes one gate or says what is missing",
        "- GET /api/concept/{id}/card?format=html|json — one HTML file for the client (PL and EN) and the same data as JSON",
        "- Give texts as {\"pl\": ..., \"en\": ...}. Numbers need a source: `agent` (you computed it) or `estimate`; the program adds its own.",
        "",
        "## Checking a body made elsewhere (a file the user already has; a new design goes through the generator)",
        "- POST /api/body/import (multipart: file = STL|OBJ|GLB|3MF, request = JSON, check = JSON options or `off`, parts = separate elements for the exploded view)",
        "- request: {units: mm|cm|m|in, material, supports: [{box: [[x0,x1],[y0,y1],[z0,z1]], fix: xyz}], loads: [{box | center+radius, force_n}], surface_loads: [{kpa | total_n, x, y, permanent}], load_cases, story}. Places in file units. Full schema: GET /api/body/schema",
        "- The body is never changed silently: it must be closed, repairs only on request (`repair`), each one reported. Same check and verdict as for bodies made here.",
        "- POST /api/sketch/beside — a force sketch for the same supports and loads beside the body in the window, with the differences",
        "- GET /api/check/progress — what the check is computing, stresses as soon as they are ready; POST /api/pipeline/cancel stops it and keeps them. Buckling: `buckling`: concept (default, a range) | exact | off; `step_limit_s`; `estimate_only`",
        "- POST /api/view {mode, camera | direction, section, split, scale_figure, force_lines, exploded, capture} — sets the open window; GET /api/view/snapshot?id= returns its picture",
        "",
        "Topic cards (get the matching ones with GET /api/ai/knowledge?task=<user request>&lang=en|pl, or by ?cards=id,id):",
        *[f"- {c['id']}: {c['title']}. Use for: {c['when']}" for c in knowledge_index("en")],
        "",
        "## Split into parts and join them with a Calyx",
        "- For `the model is larger than my printer, let the parts click together`: POST /api/stage/print_prep {split_for_bed: true, split_mode: manual, split_style: grown_calyx, allow_substitute: true, printer_profile}. `grown_smooth` = the same wedge without a step on the skin. MCP: `biotopo_run_stage(4, split_for_bed=True, split_mode='manual', split_style='grown_calyx', allow_substitute=True)`. The program finds the places for the cuts itself.",
        "- The split may take minutes: send `background: true`, then GET /api/split/progress?id=…&wait_s=20 until `state` is `done`, then GET /api/state (`split_report`). The same request sent again joins the running one. MCP: `biotopo_split_progress(split_id)`.",
        "- Works in any solid section from 9 mm thick (a round rod from 14 mm, smooth 4 mm more): branches, legs, beams, several places in one cut. Thin boards and plates usually end up glued: do not promise a click there. Round branches of 19-27 mm were printed (`grown.printed`), other shapes are calculated: say so. First show where: POST /api/split/proposals, MCP `biotopo_propose_cuts`, then pass `places` as `cut_places`. In tubes and openwork `seams[].grown.clicks` is false and `clicks_not_because` says why; that joint needs glue over its whole face.",
        "- Check: `split_report.assembly_verification.ok`, every `seams[].grown` (`clicks`, `press_limit_n`), `notices`. Print from `plates/*.3mf` in the ZIP: the joints stand upright there, on stands that are snapped off; the notice `joint_leans` names a joint that comes out worse. Show: the steps of `assembly_plan`, the dots of the pairs (`seams[].dots`), the ZIP with the guide in PL and EN.",
        "- Tell the user: push straight until the second click; after the first one it can still be taken apart, after the second one it holds for good; no force has been measured; do not stand on a branch joined like this (`press_limit_n` is a rough calculation). Principle: force passes through a large face and many layers, never through a thin tooth in one layer.",
        "",
        "## Coordinate System Rule (Critical)",
        "- Units: millimeters (mm). Origin (0, 0, 0) is ALWAYS at the center of bounding_box_mm = [bx, by, bz].",
        "- All zone centers and stroke points must lie within [-bx/2..bx/2, -by/2..by/2, -bz/2..bz/2].",
        "",
        "## CLI, MCP & OpenClaw Skill",
        "- Remote CLI: `./biotop_cli.sh exchange export --preview --out bundle.json`",
        "- Remote CLI import: `./biotop_cli.sh exchange import model.json --assistant openclaw --stage 4`",
        "- MCP 2.0 Server (`stdio`): `.venv/bin/python -m biotopo.mcp_server` (39 tools, 8 resources, 3 prompts, MCP App 3D Viewer `ui://biotopo/viewer.html`)",
        "- MCP 2.0 Server (`streamable-http`): `.venv/bin/python -m biotopo.mcp_server --transport streamable-http --port 8082 --path /mcp` (optional `BIOTOPO_MCP_TOKEN` Bearer auth)",
        "- OpenClaw Skill: `integrations/openclaw/biotopo-studio/SKILL.md` (installer: `./integrations/openclaw/install_openclaw_skill.sh`)",
        "- Full AI Assistants Guide (PL / EN): `/api/docs/ai-assistants?lang=en` (or `/help?doc=ai&lang=en`)",
    ]
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; charset=utf-8")


@app.get("/api/ai/knowledge", response_class=PlainTextResponse, tags=["AI & Media"])
def api_ai_knowledge(task: str = "", cards: str = "", lang: Optional[str] = None, prompt: bool = False, priorities: str = "") -> PlainTextResponse:
    """Wiedza projektowa dla AI: metoda i karty pasujące do `task` (najwyżej 3), wybrane `cards` albo `cards=all`; `prompt=1` daje polecenie projektowe z ekranu i metodę, `priorities` to cele zaznaczone przez użytkownika."""
    lg = "en" if str(lang or guess_lang(task)).lower().startswith("en") else "pl"
    ids = [c.strip() for c in cards.split(",") if c.strip()]
    if ids == ["all"]:
        text = knowledge_full(lg)
    elif ids:
        try:
            text = "\n\n".join([CORE[lg]] + [c.text(lg, own_code=True) for c in get_cards(ids)]) + "\n"
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc.args[0])) from exc
    else:
        text = CORE[lg] + "\n" if prompt else knowledge_block(task[:4000], lang=lg, own_code=True)            # a card picked by a word would favour one form
    if prompt:
        text = f"{SYSTEM_PROMPT}{priorities_text(priorities.split(','), lg)}\n{text}"
    return PlainTextResponse(text, media_type="text/plain; charset=utf-8")


@app.get("/api/ai/integration-info", tags=["AI & Media"])
def get_ai_integration_info(request: Request) -> Dict[str, Any]:
    """Return local file paths, URLs, ready-to-paste agent prompt, and MCP config for connecting external AI agents."""
    base_url = str(request.base_url).rstrip("/")
    if is_public_demo_enabled():
        return sanitize_public_payload({
            "studio_url": base_url,
            "llms_txt_url": f"{base_url}/llms.txt",
            "ai_guide_url_pl": f"{base_url}/help?doc=ai&lang=pl",
            "ai_guide_url_en": f"{base_url}/help?doc=ai&lang=en",
            "public_demo": True,
            "byok_supported": True,
        })
    guide_pl = str(DOCS_DIR / "INSTRUKCJA_ASYSTENTOW_AI.md")
    guide_en = str(DOCS_DIR / "AI_ASSISTANTS_GUIDE_EN.md")
    llms_url = f"{base_url}/llms.txt"
    skill_path = str(REPO_ROOT / "integrations" / "openclaw" / "biotopo-studio" / "SKILL.md")

    # stdio MCP clients start the server from their own directory, and the package is not pip-installed,
    # so the config must carry PYTHONPATH. pythonw.exe has no stdio, so point at python.exe next to it.
    mcp_python = sys.executable
    if Path(mcp_python).name.lower() == "pythonw.exe":
        mcp_python = str(Path(mcp_python).with_name("python.exe"))
    mcp_config = {
        "mcpServers": {
            "biotopo-studio": {
                "command": mcp_python,
                "args": ["-m", "biotopo.mcp_server"],
                "env": {
                    "PYTHONPATH": str(REPO_ROOT),
                    "BIOTOPO_STUDIO_URL": base_url,
                },
            }
        }
    }
    mcp_json = json.dumps(mcp_config, indent=2, ensure_ascii=False)

    agent_prompt_pl = (
        f"Połącz się z programem BioTop Studio, który działa na tym komputerze ({base_url}).\n"
        "1. Sprawdź, czy masz serwer MCP 'biotopo-studio'. Jeśli nie, dopisz go do swojej konfiguracji MCP "
        "i nie usuwaj innych serwerów. W Antigravity to plik ~/.gemini/config/mcp_config.json "
        "(Windows: %USERPROFILE%\\.gemini\\config\\mcp_config.json):\n"
        f"{mcp_json}\n"
        "Potem powiedz mi, gdzie kliknąć, żeby odświeżyć listę serwerów MCP.\n"
        f"2. Przeczytaj instrukcję: '{guide_pl}' (lub {llms_url}).\n"
        "3. Sprawdź połączenie narzędziem biotopo_get_state i napisz, co jest teraz otwarte w programie. "
        "Bez MCP użyj endpointów /api/ai/exchange/* (np. /api/ai/exchange/bundle i /api/ai/exchange/import)."
    )
    agent_prompt_en = (
        f"Connect to BioTop Studio running on this computer ({base_url}).\n"
        "1. Check whether you have the 'biotopo-studio' MCP server. If not, add it to your MCP configuration "
        "without removing other servers. In Antigravity the file is ~/.gemini/config/mcp_config.json "
        "(Windows: %USERPROFILE%\\.gemini\\config\\mcp_config.json):\n"
        f"{mcp_json}\n"
        "Then tell me where to click to refresh the MCP server list.\n"
        f"2. Read the guide: '{guide_en}' (or {llms_url}).\n"
        "3. Check the connection with the biotopo_get_state tool and tell me what is open in the program. "
        "Without MCP use the /api/ai/exchange/* endpoints (e.g. /api/ai/exchange/bundle and /api/ai/exchange/import)."
    )

    return {
        "studio_url": base_url,
        "llms_txt_url": llms_url,
        "ai_guide_url_pl": f"{base_url}/help?doc=ai&lang=pl",
        "ai_guide_url_en": f"{base_url}/help?doc=ai&lang=en",
        "ai_guide_path_pl": guide_pl,
        "ai_guide_path_en": guide_en,
        "openclaw_skill_path": skill_path,
        "python_executable": sys.executable,
        "repo_root": str(REPO_ROOT),
        "workspace_dir": str(WORKSPACE_DIR),
        "mcp_command": f"{mcp_python} -m biotopo.mcp_server",
        "mcp_config": mcp_config,
        "agent_prompt_pl": agent_prompt_pl,
        "agent_prompt_en": agent_prompt_en,
    }


class BackdropGenRequest(BaseModel):
    prompt: str = Field(default="", max_length=2000)
    project_name: str = Field(default="", max_length=256)
    context_hint: str = Field(default="", max_length=512)
    lang: str = Field(default="pl", max_length=8)


@app.post("/api/render/convert-mp4", tags=["Eksport & CAD"])
def api_convert_webm_to_mp4(file: UploadFile = File(...)) -> Response:
    """Convert recorded HD WebM showcase video into universal H.264 MP4 via ffmpeg."""
    ffmpeg_bin = get_ffmpeg_binary()
    if not ffmpeg_bin:
        raise HTTPException(
            status_code=503,
            detail=f"Brak ffmpeg (wymagany do eksportu MP4). Zainstaluj: {_ffmpeg_install_hint()}",
        )

    raw_bytes = file.file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Przesłany plik wideo jest pusty.")
    if len(raw_bytes) > 120 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Plik wideo przekracza limit 120 MB.")

    with tempfile.TemporaryDirectory(prefix="biotopo_mp4_") as tmpdir:
        tmp_path = Path(tmpdir)
        in_path = tmp_path / "input.webm"
        out_path = tmp_path / "biotop_showcase.mp4"
        in_path.write_bytes(raw_bytes)

        cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            str(in_path),
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-an",
            str(out_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90, check=False)
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="Przekroczono limit czasu konwersji MP4 (90 s).") from exc

        if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
            err_tail = (proc.stderr or proc.stdout or "").strip()[-400:]
            raise HTTPException(status_code=500, detail=f"Błąd konwersji ffmpeg do MP4: {err_tail}")

        mp4_bytes = out_path.read_bytes()

    return Response(
        content=mp4_bytes,
        media_type="video/mp4",
        headers={"Content-Disposition": 'attachment; filename="biotop_showcase.mp4"'},
    )


@app.post("/api/render/generate-backdrop", tags=["AI & Media"])
def api_generate_render_backdrop(req: BackdropGenRequest) -> Dict[str, Any]:
    """Generate an optional photorealistic backdrop image via Gemini Imagen or OpenAI Image API."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not gemini_key and not openai_key:
        raise HTTPException(
            status_code=400,
            detail="Brak klucza GEMINI_API_KEY lub OPENAI_API_KEY w .env. Proceduralne tła 360° działają w pełni offline.",
        )

    parts = [p.strip() for p in (req.prompt, req.project_name, req.context_hint) if str(p or "").strip()]
    subject_desc = " — ".join(parts) if parts else "futuristic industrial design prototype"
    bg_prompt = (
        f"Photorealistic scenic background environment suitable for displaying a 3D CAD object ({subject_desc}). "
        "Softly blurred depth of field (shallow bokeh), clean empty center framing with natural ambient studio or interior/outdoor lighting, "
        "no foreground object or product in the center, no text, no watermark, wide 16:9 composition."
    )

    b64_img: Optional[str] = None
    used_provider = ""
    errors: List[str] = []

    if gemini_key:
        try:
            url = "https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict"
            payload = {
                "instances": [{"prompt": bg_prompt}],
                "parameters": {"sampleCount": 1, "aspectRatio": "16:9"},
            }
            with httpx.Client(timeout=45.0) as client:
                resp = client.post(url, headers={"x-goog-api-key": gemini_key}, json=payload)
                resp.raise_for_status()
                data = resp.json()
            preds = data.get("predictions") or []
            if preds and isinstance(preds[0], dict) and preds[0].get("bytesBase64Encoded"):
                b64_img = str(preds[0]["bytesBase64Encoded"])
                used_provider = "gemini_imagen"
        except Exception as exc:
            errors.append(f"Gemini Imagen: {exc}")

    if not b64_img and openai_key:
        try:
            url = "https://api.openai.com/v1/images/generations"
            payload = {
                "model": "gpt-image-1",
                "prompt": bg_prompt,
                "size": "1536x1024",
                "quality": "medium",
            }
            with httpx.Client(timeout=60.0) as client:
                resp = client.post(
                    url,
                    headers={"Authorization": f"Bearer {openai_key}"},
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
            items = data.get("data") or []
            if items and isinstance(items[0], dict) and items[0].get("b64_json"):
                b64_img = str(items[0]["b64_json"])
                used_provider = "openai_image"
        except Exception as exc:
            errors.append(f"OpenAI Image: {exc}")

    if not b64_img:
        detail = "; ".join(errors) if errors else "Nie udało się wygenerować tła AI."
        raise HTTPException(status_code=502, detail=detail)

    return {
        "ok": True,
        "provider": used_provider,
        "mime": "image/png",
        "data_url": f"data:image/png;base64,{b64_img}",
        "prompt_used": bg_prompt,
    }


@app.get("/api/health", tags=["System & Schematy"])
def get_health() -> Dict[str, Any]:
    """Lekki endpoint kontrolny (zawsze otwarty, nawet przy włączonym BIOTOPO_API_KEY)."""
    with STATE_LOCK:
        return {
            "status": "ok",
            "app": "BIOTOP",
            "version": __version__,
            "version_info": get_runtime_version_info(REPO_ROOT),
            "state_version": STATE["state_version"],
            "active_stage": STATE["active_stage"],
            "stage_status": dict(STATE["stage_status"]),
            "project_name": STATE["current_spec"].project_name,
            "auth_enabled": bool(os.getenv("BIOTOPO_API_KEY", "").strip()),
            "tools": _tools_status_dict(),
            "hardware": detect_host_hardware(),
            "compute": get_compute_profile().health_summary(),
        }


@app.get("/api/system/compute", tags=["System & Schematy"])
def get_system_compute() -> Dict[str, Any]:
    """Zwraca profil obliczeniowy CPU/GPU/iGPU/VPS oraz aktywne limity zasobów."""
    return get_compute_profile().to_dict()


@app.get("/api/version", tags=["System & Schematy"])
def get_version() -> Dict[str, Any]:
    pending_summary, last_summary = _summarize_inbox_tasks()
    mcp_snap = _get_mcp_status_snapshot()
    with STATE_LOCK:
        return {
            "state_version": STATE["state_version"],
            "active_stage": STATE["active_stage"],
            "project_name": STATE["current_spec"].project_name,
            "activity_version": int(STATE.get("activity_version") or 0),
            "active_operation": dict(STATE["active_operation"]) if isinstance(STATE.get("active_operation"), dict) else None,
            "pending_antigravity_task": pending_summary,
            "last_antigravity_task": last_summary,
            "active_ai_job": _get_active_ai_job_snapshot(),
            "mcp_status": mcp_snap,
        }


@app.get("/api/activity", tags=["System & Schematy"])
def get_activity() -> Dict[str, Any]:
    """Zwraca dziennik aktywności backendu/MCP, trwającą operację i aktywne zadanie Antigravity."""
    ai_st = ai_router.get_status()
    mcp_snap = _get_mcp_status_snapshot()
    with STATE_LOCK:
        return {
            "state_version": STATE["state_version"],
            "activity_version": int(STATE.get("activity_version") or 0),
            "active_operation": dict(STATE["active_operation"]) if isinstance(STATE.get("active_operation"), dict) else None,
            "activity_log": list(STATE.get("activity_log") or [])[:25],
            "active_ai_job": _get_active_ai_job_snapshot(),
            "pending_antigravity_task": ai_st.get("pending_antigravity_task"),
            "last_antigravity_task": ai_st.get("last_antigravity_task"),
            "mcp_status": mcp_snap,
        }


@app.get("/api/schema", tags=["System & Schematy"])
def get_schema() -> Dict[str, Any]:
    """Zwraca schemat JSON BionicSpec oraz wszystkie dopuszczalne enumeracje dla klientów zewnętrznych."""
    return {
        "version": __version__,
        "coordinate_frame": "Środek (0, 0, 0) znajduje się w centrum bounding_box_mm = [bx, by, bz] w milimetrach.",
        "json_schema": BionicSpec.model_json_schema(),
        "enums": {
            "archetypes": ["mechanical_bracket", "bionic_architecture", "botanical_column", "organic_sculpt"],
            "zone_roles": ["anchor", "ground_contact", "load", "keep_out", "solid_body", "room_cavity", "opening"],
            "zone_shapes": ["cylinder", "sphere", "box", "dome", "ellipsoid", "polygon"],
            "stroke_kinds": ["spine", "plate", "ring", "cutout"],
            "bio_patterns": [
                "solid",
                "plant_venation",
                "arboreal_canopy",
                "trabecular_bone",
                "voronoi_truss",
                "gyroid",
                "schwarz_p",
                "schwarz_d",
                "spinodoid",
                "auxetic",
                "bamboo_nodes",
                "honeycomb_diatom",
                "nautilus_spiral",
                "euplectella_glass",
                "bouligand_helicoid",
                "auto_supreme",
                "hybrid_mix",
            ],
            "construction_modes": [
                "solid_shell",
                "openwork_lattice",
                "skeletal_truss",
                "exoskeleton_ribs",
                "double_skin",
                "hyper_spatial",
                "graded_cellular",
                "geodesic_diagrid",
                "ribbed_monocoque",
                "tension_membrane",
                "auto_supreme",
                "hybrid_mix",
            ],
            "spatial_freedom_range": [0.0, 1.0],
            "bionic_flair_range": [0.0, 1.0],
            "material_purpose_range": [0.0, 1.0],
            "nozzle_mm_options": [0.25, 0.4, 0.6, 0.8],
            "split_styles": [
                "grown_bud",
                "grown_liana",
                "grown_calyx",
                "grown_smooth",
                "grown_suture",
                "bio_wave_2d",
                "organic_dovetail",
                "cranial_suture",
                "scarf_wave",
                "flat",
                "voussoir_wedge",
                "osteomorphic_tia",
                "condyle_tendon",
                "tapered_dovetail",
                "branch_bayonet",
                "locking_suture",
            ],
            "split_modes": ["auto", "manual", "mix"],
            "split_joints": {k: {"pl": v["pl"], "en": v["en"], "holds_when_pulled": v["holds"], "classic": bool(v.get("classic"))} for k, v in SPLIT_JOINTS.items()},
            "optimizer_methods": [
                "simp",
                "stress_constrained",
                "bone_remodeling",
                "sko_tree",
                "auto_supreme",
                "hybrid_mix",
                "force_form",
            ],
            "primary_load_modes": ["auto", "custom"],
            "mesh_qualities": ["draft", "standard", "high", "ultra"],
            "hardware_profiles": ["auto", "local_fast", "local_rtx3060", "high_end_workstation"],
            "design_scopes": ["conceptual", "print_3d"],
            "print_structure_modes": ["auto", "solid_slicer", "bionic_infill", "hollow_shell", "formwork_fill"],
            "formwork_modes": ["stay_in_place", "peel_away", "removable_mold", "open_top", "modular_mold"],
            "download_formats": ["stl", "obj", "ply", "3mf", "step", "step_body", "blend", "split_zip", "formwork_zip", "modular_mold_zip", "tensegrity_zip"],
            "stage_numbers": [1, 2, 3, 4],
        },
    }


@app.get("/api/catalog", tags=["System & Schematy"])
def get_catalog() -> Dict[str, Any]:
    """Zwraca katalog materiałów, presetów, profili drukarek, grawitacji i status dostawców AI."""
    return {
        "materials": {k: v.model_dump() for k, v in MATERIALS.items()},
        "coating_materials": {k: v.model_dump() for k, v in COATING_MATERIALS.items()},
        "coating_baths": {k: v.model_dump() for k, v in COATING_BATHS.items()},
        "fill_materials": {k: v.model_dump() for k, v in FILL_MATERIALS.items()},
        "reinforcements": {k: v.model_dump() for k, v in REINFORCEMENTS.items()},
        "presets": {
            k: {
                "id": k,
                "project_name": v.project_name,
                "description": v.description,
                "bounding_box_mm": list(v.bounding_box_mm),
                "archetype": v.bionic.archetype,
                "bio_pattern": v.bionic.bio_pattern,
                "construction_mode": v.bionic.construction_mode,
                "design_scope": v.bionic.design_scope,
                "print_structure_mode": v.bionic.print_structure_mode,
                "material": v.material,
                "optimizer_method": v.optimizer.method,
                **PRESET_CATEGORIES.get(k, {}),
            }
            for k, v in PRESETS.items()
        },
        "printer_presets": list_all_printer_profiles(WORKSPACE_DIR / "workspace"),
        "gravity_presets": GRAVITY_PRESETS,
        "ai_status": ai_router.get_status(),
        "tools": {
            "freecad_available": freecad_bridge.is_available(),
            "blender_available": blender_bridge.is_available(),
        },
    }


@app.get("/api/state", tags=["Specyfikacja & Presety"])
def get_state() -> Dict[str, Any]:
    if _REQUEST_CLIENT.get() == "antigravity_mcp":
        _record_activity(
            "🤖 Antigravity odczytał aktualny stan projektu",
            state="info",
            source="antigravity_mcp",
            set_active=False,
        )
    return _state_response()


@app.get("/api/spec", tags=["Specyfikacja & Presety"])
def get_spec() -> Dict[str, Any]:
    """Zwraca wyłącznie aktywny obiekt BionicSpec jako czysty JSON."""
    with STATE_LOCK:
        return STATE["current_spec"].model_dump()


@app.post("/api/spec", tags=["Specyfikacja & Presety"])
def set_spec(
    spec: BionicSpec,
    stop_at_stage: int = 4,
    provider_label: str = "External API",
) -> Dict[str, Any]:
    """Zastępuje aktywny BionicSpec i uruchamia rurociąg do wskazanego etapu (1..4)."""
    stage = max(1, min(4, int(stop_at_stage)))
    return _run_to_stage(_settle_check(spec, by_ai=True), target_stage=stage, provider_label=provider_label, force_reset=True, same_project=_named_alike(spec))


def _named_alike(spec: BionicSpec) -> bool:
    with STATE_LOCK:
        return STATE["current_spec"].project_name == spec.project_name


def _forget_versions() -> None:
    """Another project is in the window (call under STATE_LOCK): v1, v2... of the previous one must not stand next to it."""
    STATE["version_history"] = []
    STATE["current_version_id"] = None


@app.post("/api/project/clear", tags=["Projekty"])
def clear_project_model() -> Dict[str, Any]:
    """Reset the active model, viewport mesh, FEM cache, and variant batches for a clean new project."""
    blank_spec = BionicSpec(
        project_name="Nowy projekt",
        description="",
        bounding_box_mm=(160.0, 120.0, 80.0),
    )
    with PIPELINE_LOCK:
        with STATE_LOCK:
            _settle_check(blank_spec, own_choice=True)
            STATE["project_epoch"] = STATE.get("project_epoch", 0) + 1
            STATE["current_spec"] = blank_spec
            STATE["state_version"] = int(STATE.get("state_version") or 0) + 1
            STATE["active_stage"] = 1
            STATE["stage_status"] = {
                "layout": "pending",
                "fem": "pending",
                "mesh": "pending",
                "print_prep": "pending",
            }
            STATE["stage_timings"] = {}
            STATE["cached_fem"] = None
            STATE["mesh_key"] = None
            STATE["latest_mesh"] = None
            STATE["solver_meta"] = {}
            STATE["print_report"] = {}
            STATE["bed_fit"] = None
            STATE["split_report"] = None
            STATE["last_provider"] = "clean"
            STATE["active_project_id"] = None
            STATE["active_project_name"] = None
            STATE["ai_warning"] = None
            STATE["ai_fallback"] = False
            STATE["last_validation"] = None
            STATE["stl_url"] = None
            STATE["stress_ply_url"] = None
            STATE["fem_preview_url"] = None
            STATE["preview_render_url"] = None
            STATE["preview_render_path"] = None
            STATE["ai_last_history"] = []
            STATE["cad_files"] = {}
            STATE["blender_files"] = {}
            STATE["version_history"] = []
            STATE["current_version_id"] = None
            STATE["last_auto_plan"] = None
            STATE["generation_stages"] = []
            _cleanup_stale_formwork_zip()
            _cleanup_stale_tensegrity_zip()
        with VARIANTS_LOCK:
            VARIANT_BATCHES.clear()
    _record_activity(
        "🧹 Wyczyszczono pole modelu — gotowe pod nowy projekt / szybki draft",
        state="ready",
        source="ui",
        message_en="🧹 Cleared model workspace — ready for a new project / quick draft",
    )
    return _state_response()


@app.post("/api/preset/{preset_id}", tags=["Specyfikacja & Presety"])
def load_preset(preset_id: str, stop_at_stage: int = 4) -> Dict[str, Any]:
    if preset_id not in PRESETS:
        raise HTTPException(status_code=404, detail="Nieznany preset")
    spec = _settle_check(PRESETS[preset_id].model_copy(deep=True), own_choice=True)
    stage = max(1, min(4, stop_at_stage))
    label = PRESET_CATEGORIES.get(preset_id, {})
    _record_activity(
        f"📦 Buduję przykład „{label.get('label_pl', preset_id)}” (do Etapu {stage})...",
        state="running",
        source="preset",
        message_en=f"📦 Building the example “{label.get('label_en', preset_id)}” (to Stage {stage})...",
    )
    try:
        with PIPELINE_LOCK, _former_body_back():
            with STATE_LOCK:
                _forget_versions()
                STATE["active_project_id"] = None
                STATE["active_project_name"] = None
                STATE["last_auto_plan"] = None
            res = _run_to_stage(spec, target_stage=stage, provider_label=f"preset:{preset_id}", force_reset=True)
        _record_activity(
            f"✅ Przykład jest gotowy: „{label.get('label_pl', spec.project_name)}” (Etap {stage})",
            state="ready",
            source="preset",
            message_en=f"✅ The example is ready: “{label.get('label_en', spec.project_name)}” (Stage {stage})",
        )
        return res
    except Exception as exc:
        _record_activity(
            f"❌ Błąd ładowania wzorca '{preset_id}': {exc}",
            state="error",
            source="preset",
            message_en=f"❌ Preset loading error '{preset_id}': {exc}",
        )
        raise


@app.post("/api/ai/generate", tags=["AI & Media"])
@app.post("/api/generate_ai", tags=["AI & Media"])
def generate_ai(req: PromptRequest) -> Dict[str, Any]:
    start = _project_now()
    cur = start["spec"] if req.refine else None
    ref_paths = _resolve_refs_http(req.reference_ids)
    began, prefs = time.monotonic(), req.design_preferences or {}
    own = prefs.get("own_settings")
    with _doing("ai", "AI projektuje formę do tych sił", "The AI designs a form for these forces"):
        spec, used_provider, warn = ai_router.generate_spec(
            req.prompt,
            provider=req.provider,
            current_spec=cur,
            model_name=req.model_name,
            refine=req.refine,
            effort=req.effort,
            image_paths=ref_paths,
            design_preferences=req.design_preferences,
        )
    _unless_dropped(began)
    if own:
        spec = apply_design_preferences(spec, prefs)
    alone = not req.refine and left_alone(prefs)
    _settle_check(spec, by_ai=True)
    target = max(1, min(4, req.stop_at_stage))
    val = validate_bionic_spec(spec)
    val["formatted"] = format_validation_feedback(val)
    if not bool(val.get("ok", True)) and not req.allow_invalid_spec:
        target = 1
        first_err = "; ".join(str(e) for e in (val.get("errors") or [])[:2])
        val_warn = (
            f"⚠️ Specyfikacja zawiera błędy walidacji (zatrzymano na Etapie 1 — popraw lub kliknij 'Licz mimo błędów'). {first_err}"
        )
        warn = f"{val_warn} | {warn}" if warn else val_warn
    with PIPELINE_LOCK:
        _my_turn(began, _unless_dropped)
        _unless_changed(start, kind="refinement" if req.refine else "auto_generate", prompt=req.prompt, spec=spec)
        with STATE_LOCK:
            STATE["ai_last_history"] = []
            STATE["last_auto_plan"] = None
        if own and target >= 3 and not req.refine:
            spec = to_own_size(spec, own, began)
        out = _run_to_stage(spec, target_stage=target, provider_label=used_provider, ai_warning=warn, force_reset=not req.refine, fit_to=None if req.refine or alone else req.prompt, same_project=bool(req.refine), light=None if req.refine else req.prompt)
        if alone:
            _say_left_alone()
            out = _state_response()
    return say_settings(own, out) if own else out


@app.post("/api/update_spec", tags=["Specyfikacja & Presety"])
def update_spec(spec: BionicSpec, seen: Optional[str] = None) -> Dict[str, Any]:
    """Smart parametric update: reuses Stage 2 FEM & Stage 3 Mesh caches whenever unchanged.

    `seen`: `project_mark` of the state this project was made from. When the program has a newer project, the answer is 409 and nothing changes.
    """
    with PIPELINE_LOCK:
        with STATE_LOCK:
            before = STATE["current_spec"]
        if seen and seen != _project_mark(before):
            raise HTTPException(status_code=409, detail={"code": "project_changed", "pl": "Projekt zmienił się w międzyczasie. Pokazuję najnowszy, powtórz swoją zmianę.", "en": "The project has changed meanwhile. The newest one is shown, make your change again."})
        spec = _follow_purpose(before, spec)
        _invalidate_for_spec(_settle_check(spec))
        with STATE_LOCK:
            STATE["last_auto_plan"] = None
            fem_ready = STATE["stage_status"]["fem"] == "ready"
            mesh_ready = STATE["stage_status"]["mesh"] == "ready"
            split_active = STATE.get("split_report") is not None
        if spec.external_body is not None:                           # only loads or supports changed: nothing to rebuild
            return _show_external_body(spec) if not mesh_ready else _state_response()
        if not fem_ready:
            _run_stage2_fem()
        if not mesh_ready:
            _run_stage3_mesh()
        return _run_stage4_print_prep(split_for_bed=split_active)


def _validate_scale_and_printer(
    target_size_mm: Optional[Tuple[float, float, float]],
    uniform_scale: Optional[float],
    printer_profile: Optional[str],
) -> None:
    if target_size_mm is not None:
        if len(target_size_mm) != 3 or any(
            not math.isfinite(float(v)) or float(v) <= 0.0 for v in target_size_mm
        ):
            raise HTTPException(
                status_code=400,
                detail="Parametr target_size_mm musi zawierać 3 dodatnie, skończone wymiary w mm.",
            )
    if uniform_scale is not None:
        if not math.isfinite(float(uniform_scale)) or float(uniform_scale) <= 0.05:
            raise HTTPException(
                status_code=400,
                detail="Parametr uniform_scale musi być skończoną liczbą większą od 0.05.",
            )
    if printer_profile is not None and str(printer_profile).strip():
        prof_id = str(printer_profile).strip()
        if prof_id != "custom" and get_printer_profile(prof_id, WORKSPACE_DIR / "workspace") is None:
            raise HTTPException(status_code=400, detail=f"Nieznany profil drukarki: {prof_id}")


def _mesh_needs_rebuild_locked() -> Tuple[bool, Optional[Path]]:
    stl_raw = STATE.get("solver_meta", {}).get("stl_path")
    stl_path = Path(stl_raw) if stl_raw else None
    need_mesh = (
        STATE["stage_status"].get("mesh") != "ready"
        or STATE.get("latest_mesh") is None
        or stl_path is None
        or not stl_path.is_file()
    )
    return need_mesh, stl_path


def _safe_download_stem(name: str) -> str:
    plain = unicodedata.normalize("NFKD", str(name or "biotopo_model").translate(str.maketrans("łŁ", "lL"))).encode("ascii", "ignore").decode()      # "Półka" is Polka, not P_ka
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", plain).strip("._")
    return cleaned or "biotopo_model"


@app.post("/api/stage/layout", tags=["Rurociąg 4-Etapowy"])
def api_stage_layout(req: LayoutStageRequest) -> Dict[str, Any]:
    _validate_scale_and_printer(req.target_size_mm, req.uniform_scale, None)
    start = _project_now()
    spec = _settle_check((req.spec or start["spec"]).model_copy(deep=True))
    if spec.external_body is not None and (req.uniform_scale is not None or req.target_size_mm is not None):
        raise HTTPException(status_code=409, detail="Bryły od agenta nie skaluje się w projekcie: wczytaj ją z właściwym units i scale. / An agent's body is not scaled in the project: import it with the right units and scale.")

    def sized(project: BionicSpec) -> BionicSpec:
        project = _settle_check((req.spec or project).model_copy(deep=True))
        if req.uniform_scale is None and req.target_size_mm is None:
            return project
        return rescale_spec_geometry(project, target_size_mm=req.target_size_mm, uniform_factor=req.uniform_scale, preserve_bolt_holes=req.preserve_bolt_holes)

    _record_activity(
        "📐 Etap 1: aktualizacja układu i wymiarów...",
        state="running",
        source="pipeline",
        message_en="📐 Stage 1: updating layout and dimensions...",
    )
    try:
        res = _on_newest(sized, lambda project: _run_stage1_layout(project, force_reset=False, same_project=req.spec is None), start) if req.spec is None else _run_stage1_layout(sized(spec), force_reset=False)
        _record_activity(
            f"✅ Etap 1 ukończony — {spec.project_name}",
            state="ready",
            source="pipeline",
            message_en=f"✅ Stage 1 completed — {spec.project_name}",
        )
        return res
    except Exception as exc:
        _record_activity(
            f"❌ Błąd Etapu 1: {exc}",
            state="error",
            source="pipeline",
            message_en=f"❌ Stage 1 error: {exc}",
        )
        raise


@app.post("/api/stage/fem", tags=["Rurociąg 4-Etapowy"])
def api_stage_fem(spec: Optional[BionicSpec] = None) -> Dict[str, Any]:
    _record_activity(
        "🔬 Etap 2: obliczenia MES 3D i topologii...",
        state="running",
        source="pipeline",
        message_en="🔬 Stage 2: 3D FEM and topology optimization...",
    )
    try:
        res = _run_stage2_fem(None if spec is None else _settle_check(spec))
        _record_activity(
            "✅ Etap 2 (MES 3D) ukończony",
            state="ready",
            source="pipeline",
            message_en="✅ Stage 2 (3D FEM) completed",
        )
        return res
    except Exception as exc:
        _record_activity(
            f"❌ Błąd Etapu 2 (MES): {exc}",
            state="error",
            source="pipeline",
            message_en=f"❌ Stage 2 (FEM) error: {exc}",
        )
        raise


@app.post("/api/evolve", tags=["Rurociąg 4-Etapowy"])
def api_evolve(req: GeneticEvolveRequest) -> Dict[str, Any]:
    """Run Memetic Genetic Algorithm + SGLD exploration and apply the champion topology to STATE."""
    asked = time.monotonic()

    def told(msg: str) -> None:
        _stop_if_dropped(asked)
        _record_activity(msg, state="running", source="genetic")

    with PIPELINE_LOCK, _former_body_back():
        with STATE_LOCK:
            base_spec = _settle_check((req.spec or STATE["current_spec"]).model_copy(deep=True))
        if not base_spec.zones and not base_spec.strokes:
            raise HTTPException(
                status_code=400,
                detail="Model jest pusty — najpierw wygeneruj lub wczytaj model przed ewolucją genetyczną.",
            )
        opt_data = base_spec.optimizer.model_dump()
        opt_data["genetic_enabled"] = True
        if req.population_size is not None:
            opt_data["ga_population_size"] = int(req.population_size)
        if req.generations is not None:
            opt_data["ga_generations"] = int(req.generations)
        if req.mutation_rate is not None:
            opt_data["ga_mutation_rate"] = float(req.mutation_rate)
        spec_dict = base_spec.model_dump()
        spec_dict["optimizer"] = opt_data
        evolve_spec = BionicSpec.model_validate(spec_dict)

        _record_activity(
            f"🧬 Ewolucja genetyczna ({evolve_spec.optimizer.ga_population_size} os. × {evolve_spec.optimizer.ga_generations} pok.)...",
            state="running",
            source="genetic",
        )
        try:
            ga_out = run_genetic_topology_evolution(
                evolve_spec,
                return_top_k=3,
                progress_cb=told,
            )
            _stop_if_dropped(asked)
            champ_spec: BionicSpec = ga_out["champion_spec"]
            champ_x3d = ga_out.get("champion_xphys_3d")
            ga_report = ga_out["genetic_report"]

            _run_stage1_layout(champ_spec, force_reset=True, same_project=True)
            t0 = time.perf_counter()
            fem_res, dims = run_fem_analysis_and_optimization(champ_spec, _initial_x_3d=champ_x3d)
            fem_metrics = build_fem_metrics(champ_spec, fem_res, *dims, genetic_report=ga_report)
            preview_mesh = build_fem_preview_mesh(fem_res, *dims, champ_spec)
            fem_ply_path = OUTPUT_DIR / "latest_fem_preview.ply"
            preview_mesh.export(str(fem_ply_path))
            ts = f"{time.monotonic():.2f}_{id(fem_res)}"
            with STATE_LOCK:
                STATE["cached_fem"] = {
                    "fem_res": fem_res,
                    "dims": dims,
                    "key": _fem_cache_key(champ_spec),
                }
                STATE["mesh_key"] = None
                STATE["latest_mesh"] = None
                STATE["stl_url"] = None
                STATE["stress_ply_url"] = None
                STATE["print_report"] = {}
                STATE["split_report"] = None
                STATE["cad_files"] = {}
                STATE["blender_files"] = {}
                STATE["fem_preview_url"] = f"/outputs/latest_fem_preview.ply?t={ts}"
                STATE["solver_meta"] = dict(fem_metrics)
                STATE["stage_status"]["layout"] = "ready"
                STATE["stage_status"]["fem"] = "ready"
                STATE["stage_status"]["mesh"] = "pending"
                STATE["stage_status"]["print_prep"] = "pending"
                STATE["active_stage"] = 2
                STATE["stage_timings"]["fem"] = round(time.perf_counter() - t0, 2)
                STATE["state_version"] += 1
            _stop_if_dropped(asked)
            if req.stop_at_stage >= 3:
                _run_stage3_mesh()
            if req.stop_at_stage >= 4:
                _run_stage4_print_prep(split_for_bed=False)
            with STATE_LOCK:
                if isinstance(STATE.get("solver_meta"), dict):
                    STATE["solver_meta"]["genetic_report"] = ga_report
                STATE["state_version"] += 1
            _record_activity(
                f"✅ Ewolucja genetyczna ukończona (fitness={ga_report['best_fitness']:.2f}, SF={fem_metrics.get('safety_factor', 0):.2f})",
                state="ready",
                source="genetic",
            )
            return _state_response()
        except Exception as exc:
            _record_activity(f"❌ Błąd ewolucji genetycznej: {exc}", state="error", source="genetic")
            raise


@app.post("/api/stage/mesh", tags=["Rurociąg 4-Etapowy"])
def api_stage_mesh(spec: Optional[BionicSpec] = None) -> Dict[str, Any]:
    _record_activity(
        "🕸️ Etap 3: generowanie siatki HD bionicznej...",
        state="running",
        source="pipeline",
        message_en="🕸️ Stage 3: generating HD bionic mesh...",
    )
    try:
        res = _run_stage3_mesh(None if spec is None else _settle_check(spec))
        _record_activity(
            "✅ Etap 3 (Siatka HD) ukończony",
            state="ready",
            source="pipeline",
            message_en="✅ Stage 3 (HD Mesh) completed",
        )
        return res
    except Exception as exc:
        _record_activity(
            f"❌ Błąd Etapu 3 (Siatka): {exc}",
            state="error",
            source="pipeline",
            message_en=f"❌ Stage 3 (Mesh) error: {exc}",
        )
        raise


SPLIT_LOCK = threading.Lock()
SPLIT_NUMBERS = itertools.count(1)
SPLIT_JOBS: Dict[int, Dict[str, Any]] = {}                           # the last few divisions started in the background, by their number
_SPLIT_NUMBER: contextvars.ContextVar[Optional[int]] = contextvars.ContextVar("biotopo_split_number", default=None)


def _split_say(pl: str, en: str) -> None:
    """What the division of this thread is doing now, for whoever asks with `GET /api/split/progress`."""
    with SPLIT_LOCK:
        job = SPLIT_JOBS.get(_SPLIT_NUMBER.get() or 0)
        if job is not None:
            job.update(pl=pl, en=en)
            job["steps"] = [*job["steps"], {"at_s": round(time.monotonic() - job["t0"], 1), "pl": pl, "en": en}][-12:]


def _split_mark(req: PrintPrepRequest) -> str:
    """The same body divided in the same way has the same mark. One body: its project and the very mesh, so a rebuilt one counts as new."""
    with STATE_LOCK:
        spec, body = req.spec or STATE["current_spec"], STATE.get("stl_url")
        text = json.dumps([_project_mark(spec), body, STATE.get("project_epoch", 0), req.model_dump(mode="json", exclude={"spec", "background"})], sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _split_in_background(req: PrintPrepRequest) -> Dict[str, Any]:
    """Start the division on its own thread. Asked again for the same one, while it runs or when its parts are still in the program, it gives the number of that one and computes nothing twice."""
    mark = _split_mark(req)
    with STATE_LOCK:
        report = STATE.get("split_report")
    with SPLIT_LOCK:
        for n in sorted(SPLIT_JOBS, reverse=True):
            job = SPLIT_JOBS[n]
            if mark in (job["mark"], job.get("mark_after")) and (job["state"] == "running" or job["state"] == "done" and report is not None and job.get("report") is report):
                return {"status": "started", "id": n, "already": True, "state": job["state"], "progress": f"GET /api/split/progress?id={n}"}
        number = next(SPLIT_NUMBERS)
        SPLIT_JOBS[number] = {"id": number, "mark": mark, "state": "running", "t0": time.monotonic(), "pl": "Czekam na swoją kolej…", "en": "Waiting for its turn…", "steps": [], "asked": time.monotonic()}
        for old in [n for n in sorted(SPLIT_JOBS) if SPLIT_JOBS[n]["state"] != "running"][:-8]:
            del SPLIT_JOBS[old]
    ctx = contextvars.copy_context()

    def end(state: str, **more: Any) -> None:
        with SPLIT_LOCK:
            SPLIT_JOBS[number].update(state=state, ended=time.monotonic(), **more)

    def work() -> None:
        _SPLIT_NUMBER.set(number)
        try:
            api_stage_print_prep(req.model_copy(update={"background": False}))
            with STATE_LOCK:
                report = STATE.get("split_report")
            end("done", report=report, mark_after=_split_mark(req), pl="Gotowe.", en="Done.")
        except (PipelineCancelledError, ComputationCancelled):
            end("cancelled", pl="Podział przerwano. Bryła została bez zmian.", en="The division was stopped. The body stays as it was.")
        except HTTPException as exc:
            told = exc.detail if isinstance(exc.detail, dict) else {"pl": str(exc.detail), "en": str(exc.detail)}
            end("cancelled" if exc.status_code == 499 else "error", error=exc.detail, http_status=exc.status_code, pl=str(told.get("pl", "")), en=str(told.get("en", "")))
        except Exception as exc:
            logger.exception("Background split failed")
            end("error", error=f"{type(exc).__name__}: {exc}", http_status=500, pl=f"Podział nie powiódł się: {exc}", en=f"The division failed: {exc}")

    threading.Thread(target=lambda: ctx.run(work), name="split", daemon=True).start()
    return {"status": "started", "id": number, "already": False, "state": "running", "progress": f"GET /api/split/progress?id={number}"}


@app.get("/api/split/progress", tags=["Rurociąg 4-Etapowy"])
def api_split_progress(wait_s: float = 0.0, id: int = 0) -> Dict[str, Any]:
    """Co robi teraz podział na części zaczęty z `background: true`. state: idle | running | done | error | cancelled | gone (podziału o tym numerze już nie pamiętam).

    `wait_s` (do 25): czekaj na koniec. `id`: numer z odpowiedzi, która go zaczęła; bez niego: ostatni. Gotowe części: `GET /api/state` (`split_report`), chyba że `replaced` mówi, że zastąpił je inny podział.
    """
    end = time.monotonic() + max(0.0, min(25.0, wait_s))
    while True:
        with SPLIT_LOCK:
            number = id or max(SPLIT_JOBS, default=0)
            job = dict(SPLIT_JOBS.get(number) or {"state": "gone" if id else "idle", "id": number})
        if job["state"] != "running" or time.monotonic() >= end:
            break
        time.sleep(0.25)
    out: Dict[str, Any] = {k: job[k] for k in ("state", "id", "pl", "en", "steps", "error", "http_status") if k in job}
    if "t0" in job:
        out["elapsed_s"] = round(float(job.get("ended") or time.monotonic()) - job["t0"], 1)
    if job["state"] == "done":
        with STATE_LOCK:
            out["replaced"] = STATE.get("split_report") is not job.get("report")
    if job["state"] == "running":
        out["cancel"] = f"POST /api/split/cancel?id={number}"
    return out


@app.post("/api/split/cancel", tags=["Rurociąg 4-Etapowy"])
def api_split_cancel(id: int = 0) -> Dict[str, Any]:
    """Przerywa podział o tym numerze (bez numeru: ostatni). Bryła i części poprzedniego podziału zostają."""
    with SPLIT_LOCK:
        number = id or max(SPLIT_JOBS, default=0)
        job = SPLIT_JOBS.get(number)
        if job is None or job["state"] != "running":
            return {"status": "not_running", "id": number}
        job["stop"] = True
        started = job.get("started", False)
    if started:                                                      # one that still waits for the lock must not stop the work of others
        PIPELINE_CANCEL_EVENT.set()
    return {"status": "cancel_requested", "id": number}


def _split_begins() -> None:
    """The lock is ours: a division stopped while it waited ends here."""
    with SPLIT_LOCK:
        job = SPLIT_JOBS.get(_SPLIT_NUMBER.get() or 0)
        if job is None:
            return
        job["started"] = True
        stop = job.get("stop", False)
    if stop:
        raise PipelineCancelledError("Przerwane. Projekt został bez zmian. / Stopped. The project stays as it was.")


class SplitProposalsRequest(BaseModel):
    model_config = {"extra": "forbid"}
    printer_profile: Optional[str] = Field(default=None, description="Drukarka; bez tego ta z projektu")
    split_style: SplitStyleLiteral = Field(default="grown_calyx", description="Łączenie, które ma się zmieścić w tych miejscach")


PROPOSALS_LOCK = threading.Lock()
PROPOSALS_LAST: Dict[str, Any] = {}                                  # the answer for the body on the screen: the window and an agent ask for the same one


@app.post("/api/split/proposals", tags=["Rurociąg 4-Etapowy"])
def api_split_proposals(req: Optional[SplitProposalsRequest] = None) -> Dict[str, Any]:
    """Gdzie program podzieliłby bryłę: 1–3 układy miejsc cięcia z krótkim powodem. Niczego nie dzieli i nie zmienia projektu.

    `layouts[].places` podaj bez zmian (albo po poprawkach) jako `cut_places` do `POST /api/stage/print_prep`. `fits: true`: bryła mieści się na stole w całości. Obraz: `layouts[].picture_url`.
    """
    from biotopo.print3d.split_proposals import picture, propose
    from biotopo.print3d.splitter import trimesh_to_manifold

    req = req or SplitProposalsRequest()
    _validate_scale_and_printer(None, None, req.printer_profile)
    with STATE_LOCK:
        mesh, spec, body = STATE.get("latest_mesh"), STATE["current_spec"], STATE.get("stl_url")
        stale, _why = _mesh_needs_rebuild_locked()
    if mesh is None or stale:
        raise HTTPException(status_code=409, detail={"pl": "Nie ma jeszcze gotowej bryły tego projektu. Najpierw ją zbuduj.", "en": "There is no finished body of this project yet. Build it first."})
    prof = get_printer_profile(req.printer_profile, WORKSPACE_DIR / "workspace") if req.printer_profile else None
    bed = [float(v) for v in (prof["bed_mm"] if prof else spec.bionic.printer_bed_mm)]
    mark = (body, _project_mark(spec), tuple(bed), req.split_style)
    with PROPOSALS_LOCK:                                             # one at a time: the second asker waits for the same answer
        if PROPOSALS_LAST.get("mark") == mark:
            return PROPOSALS_LAST["answer"]
        man = trimesh_to_manifold(mesh)
        if man is None:
            raise HTTPException(status_code=422, detail={"pl": "Siatka modelu nie jest zamknięta, więc nie da się jej podzielić.", "en": "The mesh of the model is not closed, so it cannot be divided."})
        with _doing("split", "Szukam dobrych miejsc podziału", "Looking for good places to divide"):
            field = load_field_data(raw) if (raw := _split_stress_field(spec, mesh)) else None
            got = propose(man, bed, req.split_style, field, _skeleton_forks(OUTPUT_DIR / "latest_skeleton.json"), float(getattr(spec.bionic, "nozzle_mm", 0.4) or 0.4))
        parts = got.pop("_parts")
        fresh = uuid.uuid4().hex[:8]
        for q in got["layouts"]:
            path = OUTPUT_DIR / f"latest_proposal_{q['key']}.png"
            path.write_bytes(picture(parts[q["key"]]))
            q["picture_url"] = f"/outputs/{path.name}?v={fresh}"
        answer = {**got, "bed_mm": bed, "split_style": req.split_style}
        PROPOSALS_LAST.update(mark=mark, answer=answer)
        return answer


def _divide_or_back(asked: float, **how: Any) -> Dict[str, Any]:
    """Stage 4 that the user can stop: the body stays, and so do the parts of the former division."""
    with PIPELINE_LOCK, _former_body_back(parts=True):
        _stop_if_dropped(asked)
        PIPELINE_CANCEL_EVENT.clear()
        _split_begins()
        with _doing("split", "Dzielę bryłę i sprawdzam składanie", "Dividing the body and checking the assembly"), cancel_scope(PIPELINE_CANCEL_EVENT):
            answer = _run_stage4_print_prep(**how)
        _stop_if_dropped(asked)
        return answer


@app.post("/api/stage/print_prep", tags=["Rurociąg 4-Etapowy"])
def api_stage_print_prep(req: PrintPrepRequest) -> Dict[str, Any]:
    _validate_scale_and_printer(None, None, req.printer_profile)
    if req.custom_cut_points is not None and len(req.custom_cut_points) != 3:
        raise HTTPException(
            status_code=400,
            detail="Parametr custom_cut_points musi zawierać dokładnie 3 punkty 3D (x, y, z).",
        )
    if req.background:
        return _split_in_background(req)
    spec = req.spec
    if req.printer_profile:
        prof = get_printer_profile(req.printer_profile, WORKSPACE_DIR / "workspace")
        with STATE_LOCK:
            target_spec = (spec or STATE["current_spec"]).model_copy(deep=True)
        target_spec.bionic.printer_profile = req.printer_profile
        if prof is not None:
            target_spec.bionic.printer_bed_mm = tuple(prof["bed_mm"])  # type: ignore[assignment]
        spec = target_spec
    _record_activity(
        "🖨️ Etap 4: analiza druku 3D (DfAM)...",
        state="running",
        source="pipeline",
        message_en="🖨️ Stage 4: 3D printing analysis (DfAM)...",
    )
    asked = time.monotonic()
    try:
        res = _divide_or_back(
            asked,
            spec=spec,
            split_for_bed=req.split_for_bed,
            add_dowel_pins=req.add_dowel_pins,
            split_style=req.split_style,
            seam_clearance_mm=req.seam_clearance_mm,
            stress_guided=req.stress_guided,
            custom_cut_axis=req.custom_cut_axis,
            custom_cut_offset_mm=req.custom_cut_offset_mm,
            custom_cut_points=req.custom_cut_points,
            auto_lay_flat=req.auto_lay_flat,
            split_trigger=req.split_trigger,
            target_modules=req.target_modules,
            grid_divisions=req.grid_divisions,
            joinery_target=req.joinery_target,
            wedge_angle_deg=req.wedge_angle_deg,
            tendon_diameter_mm=req.tendon_diameter_mm,
            engrave_part_numbers=req.engrave_part_numbers,
            verify_assembly=req.verify_assembly,
            skeleton=req.skeleton,
            split_mode=req.split_mode,
            mix_styles=req.mix_styles,
            allow_substitute=req.allow_substitute,
            allow_deviations=req.allow_deviations,
            swell_seams=req.swell_seams,
            seam_look=req.seam_look,
            bone_core=req.bone_core.model_dump(exclude_none=True) if req.bone_core else None,
            cut_places=[p.model_dump(exclude_none=True) for p in req.cut_places] if req.cut_places else None,
        )
        _record_activity(
            "✅ Etap 4 (Druk 3D / DfAM) ukończony",
            state="ready",
            source="pipeline",
            message_en="✅ Stage 4 (3D Print / DfAM) completed",
        )
        return res
    except SplitRefused as exc:
        _record_activity(f"✂️ Podział wstrzymany: {exc.pl}", state="error", source="pipeline", message_en=f"✂️ Split stopped: {exc.en}")
        raise HTTPException(status_code=422, detail=exc.detail()) from exc
    except ValueError as exc:
        _record_activity(
            f"❌ Błąd Etapu 4 (DfAM): {exc}",
            state="error",
            source="pipeline",
            message_en=f"❌ Stage 4 (DfAM) error: {exc}",
        )
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except NotImplementedError as exc:
        _record_activity(
            f"⚠️ Nieobsługiwana kombinacja Etapu 4: {exc}",
            state="error",
            source="pipeline",
            message_en=f"⚠️ Unsupported Stage 4 combination: {exc}",
        )
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except Exception as exc:
        _record_activity(
            f"❌ Błąd Etapu 4 (DfAM): {exc}",
            state="error",
            source="pipeline",
            message_en=f"❌ Stage 4 (DfAM) error: {exc}",
        )
        raise


class FinalCheckRequest(BaseModel):
    h_mm: Optional[float] = Field(
        default=None, ge=0.05, le=2000.0, description="Voxel size [mm]; omit for automatic (thinnest member / 3, 0.5-3 mm; larger for bodies of several metres)."
    )
    temperature_uniform_k: Optional[float] = Field(
        default=None, description="Optional uniform ΔT [K] for thermal pre-strain (overrides spec.loads.temperature_uniform_k)."
    )
    alpha_per_k: Optional[float] = Field(
        default=None, ge=0.0, description="Optional thermal expansion coefficient [1/K] overriding material default."
    )
    load_cases: Optional[List[Any]] = Field(
        default=None, description="Optional list of load cases ('full', 'half_x-', 'half_x+', 'side_y+', 'point', 'thermal' or dicts)."
    )
    modal: Optional[Any] = Field(
        default=None,
        description="Optional modal analysis request: integer n modes or dict {n, e_factor, method, load_mass_factor}.",
    )
    real_scale: Optional[bool] = Field(
        default=None,
        description="Optional override for real-scale object FEM when model_scale > 1 (None = auto, False = scale model).",
    )
    self_weight: Optional[bool] = Field(
        default=None,
        description="Optional override for gravity self-weight in final_check (None = auto with real_scale + include_self_weight).",
    )
    e_mode: Literal["short", "dyn", "long"] = Field(
        default="short",
        description="Elastic modulus mode for static analysis: 'short' (E_mpa), 'dyn' (E_dyn_mpa), or 'long' (E_long_mpa).",
    )
    climate_loads: Optional[bool] = Field(
        default=None,
        description="Enable/disable snow and wind surface loads (None = auto when > 0, False = legacy skip).",
    )
    coating: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional D10 coating spec for composite membrane FEM in final_check.",
    )
    export_deformation_field: bool = Field(
        default=False,
        description="Optional D10 flag to export sampled u_static_mm and mode1_disp_norm arrays (base64 float32).",
    )
    orthotropic_print_axis: Optional[Any] = Field(
        default=None,
        description="Optional D15 FDM print axis ('x'|'y'|'z'|vec3|dict) for orthotropic Tsai-Wu FEM.",
    )
    buckling_modes: int = Field(
        default=0,
        ge=0,
        le=12,
        description="Optional D15 number of linear buckling modes (0 = disabled).",
    )
    fatigue_cycles: Optional[Any] = Field(
        default=None,
        description="Optional D15 Goodman fatigue cycles (int/float or dict; None/0 = disabled).",
    )
    buckling_target_factor: Optional[float] = Field(
        default=None,
        gt=0.0,
        description="Optional D15 override for buckling lambda target factor.",
    )
    fatigue_target_factor: Optional[float] = Field(
        default=None,
        gt=0.0,
        description="Optional D15 override for fatigue safety factor target.",
    )
    engine: Optional[Literal["classic", "v2"]] = Field(
        default=None,
        description="Optional solver engine override ('classic' | 'v2').",
    )
    final_check_solver: Optional[Literal["auto", "mg", "amg", "direct"]] = Field(
        default=None,
        description="Optional final_check linear solver override ('auto' | 'mg' | 'amg' | 'direct'), independent of engine.",
    )
    final_check_threads: Optional[Union[int, Literal["auto"]]] = Field(
        default=None,
        description="Optional thread count for Voxel-MG in final_check ('auto' or positive int).",
    )
    buckling: Optional[Literal["off", "concept", "exact"]] = Field(
        default=None,
        description="Buckling level: 'concept' = rough, on coarse grids, with a range and a time limit (default for an imported body and whenever buckling_modes > 0); 'exact' = grid of the stress check, only on request; 'off'.",
    )
    step_limit_s: Optional[float] = Field(
        default=None, gt=0.0, le=14400.0,
        description="Time limit of buckling and of vibration, each on its own [s]. Default: 60 (concept), 900 (exact), 600 (vibration). Stresses and deflections have none; models below 45 000 unknowns are solved directly in seconds and do not look at it.",
    )
    background: bool = Field(default=False, description="Return at once and compute in the background; follow it with GET /api/check/progress.")
    estimate_only: bool = Field(default=False, description="Only say how long the check would take and how much memory it needs.")
    precast_joints: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional bionic_precast joint verification config (seams_x_m, pad_thickness_mm, pad_E_mpa, friction_mu, f_cd_mpa, prestress).",
    )


class FinalCheckConfigRequest(BaseModel):
    final_check: Literal["off", "auto"] = "off"


def _with_check(spec: BionicSpec, wish: str) -> BionicSpec:
    spec = spec.model_copy(deep=True)
    spec.optimizer.final_check, spec.optimizer.final_check_by_user = wish, True
    if wish == "off":
        spec.optimizer.sf_source = "coarse"
    return spec


@app.post("/api/final_check/config", tags=["Rurociąg 4-Etapowy"])
def api_final_check_config(req: FinalCheckConfigRequest) -> Dict[str, Any]:
    """Przełącza `optimizer.final_check` ('off' | 'auto') w aktywnej specyfikacji bez utraty gotowej siatki."""
    with STATE_LOCK:
        STATE["current_spec"] = _with_check(STATE["current_spec"], req.final_check)
        STATE["check_chosen"] = (time.monotonic(), req.final_check)
        STATE["state_version"] += 1
        ver = STATE["state_version"]
    return {"status": "ok", "final_check": req.final_check, "state_version": ver}


@app.post("/api/final_check", tags=["Rurociąg 4-Etapowy"])
def api_final_check(req: Optional[FinalCheckRequest] = None) -> Dict[str, Any]:
    """Sprawdź gotową bryłę: MES na wokselach gotowej siatki (z wnętrzem), warunki brzegowe ze stref spec.

    Nie zmienia `safety_factor`, chyba że spec ma `optimizer.sf_source = "final_body"`. Wynik w
    `solver_meta.final_check` (sf_p98, sf_p999, sf_max_excl, hotspot_mm, load_path_ok, loose_parts, h_mm, time_s).
    """
    req = req or FinalCheckRequest()
    if req.estimate_only:
        with STATE_LOCK:
            spec, mesh = STATE["current_spec"], STATE.get("latest_mesh")
            stale, _why = _mesh_needs_rebuild_locked()
        if mesh is None or stale:
            raise HTTPException(status_code=409, detail="Brak gotowej siatki tego projektu — uruchom Etap 3.")
        return {"status": "estimate", "estimate": _estimate_check(spec, mesh, req)}
    with PIPELINE_LOCK:
        with STATE_LOCK:
            need_mesh, _ = _mesh_needs_rebuild_locked()
        if need_mesh:
            _run_stage3_mesh()
        if req.background and not (req.export_deformation_field or req.coating):      # fields travel only with the answer itself
            with STATE_LOCK:
                spec, mesh = STATE["current_spec"], STATE.get("latest_mesh")
            plan = _estimate_check(spec, mesh, req)
            return {"status": "started", "id": _check_in_background(req), "estimate": plan, "progress": "GET /api/check/progress"}
        with STATE_LOCK:
            spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
            mesh = STATE.get("latest_mesh")
            cached_coating_for_fem = STATE.get("latest_coating_for_fem")
        if mesh is None:
            raise HTTPException(status_code=409, detail="Brak gotowej siatki — uruchom Etap 3.")
        with STATE_LOCK:
            STATE["check_request"] = req                             # the rounds check every body the same way
        eff_coating = req.coating
        if eff_coating is None:
            coat_cfg = getattr(spec.bionic, "coating", None)
            if coat_cfg is not None and bool(getattr(coat_cfg, "enabled", False)) and bool(getattr(coat_cfg, "use_in_final_check", True)):
                eff_coating = {
                    "material_id": coat_cfg.material,
                    "process": coat_cfg.process,
                    "t_nom_mm": float(coat_cfg.t_nom_mm),
                }
                if coat_cfg.adhesion_mpa is not None:
                    eff_coating["adhesion_mpa"] = float(coat_cfg.adhesion_mpa)
                if coat_cfg.residual_stress_mpa is not None:
                    eff_coating["residual_stress_mpa"] = float(coat_cfg.residual_stress_mpa)
                if isinstance(cached_coating_for_fem, dict):
                    same_proc = cached_coating_for_fem.get("process") == coat_cfg.process
                    same_mat = cached_coating_for_fem.get("material_id") == coat_cfg.material
                    ratio = cached_coating_for_fem.get("thickness_ratio_vertex")
                    if same_proc and same_mat and ratio is not None and len(ratio) == len(getattr(mesh, "vertices", ())):
                        eff_coating["thickness_ratio_vertex"] = ratio
        with STATE_LOCK:
            fresh = (STATE.get("solver_meta") or {}).get("final_check") if need_mesh else None
        has_extra_opts = (
            req.temperature_uniform_k is not None
            or req.alpha_per_k is not None
            or req.load_cases is not None
            or req.modal is not None
            or req.real_scale is not None
            or req.self_weight is not None
            or req.e_mode != "short"
            or req.climate_loads is not None
            or eff_coating is not None
            or bool(req.export_deformation_field)
            or req.orthotropic_print_axis is not None
            or int(req.buckling_modes or 0) > 0
            or req.fatigue_cycles is not None
            or req.buckling_target_factor is not None
            or req.fatigue_target_factor is not None
            or req.engine is not None
            or req.final_check_solver is not None
            or req.final_check_threads is not None
            or req.precast_joints is not None
            or req.buckling is not None
        )
        if fresh and req.h_mm is None and not has_extra_opts and not fresh.get("error"):
            fc = fresh  # Stage 3 just ran the check (option B/C) — do not compute it twice
        else:
            fc = _run_final_check_locked(
                spec,
                mesh,
                h_mm=req.h_mm,
                temperature_uniform_k=req.temperature_uniform_k,
                alpha_per_k=req.alpha_per_k,
                load_cases=req.load_cases,
                modal=req.modal,
                real_scale=req.real_scale,
                self_weight=req.self_weight,
                e_mode=req.e_mode,
                climate_loads=req.climate_loads,
                coating=eff_coating,
                export_deformation_field=bool(req.export_deformation_field),
                orthotropic_print_axis=req.orthotropic_print_axis,
                buckling_modes=int(req.buckling_modes or 0),
                fatigue_cycles=req.fatigue_cycles,
                buckling_target_factor=req.buckling_target_factor,
                fatigue_target_factor=req.fatigue_target_factor,
                engine=req.engine,
                final_check_solver=req.final_check_solver,
                final_check_threads=req.final_check_threads,
                precast_joints=req.precast_joints,
                buckling_level=req.buckling,
                step_limit_s=req.step_limit_s,
            )
    return {"status": "ok" if not fc.get("error") else "error", "final_check": fc, "state": _state_response()}


def _estimate_check(spec: BionicSpec, mesh: Any, req: FinalCheckRequest) -> Dict[str, Any]:
    """Time and memory of a check of this body, from its volume and surface: nothing is divided or solved."""
    from biotopo.engine.buckling_levels import CONCEPT_MAX_DOF
    from biotopo.engine.check_plan import estimate, free_memory_gb
    from biotopo.engine.final_check import DEFAULT_MAX_ELEMENTS, _parse_modal, auto_voxel_size

    h = float(req.h_mm) if req.h_mm is not None else float(auto_voxel_size(mesh)["h_mm"])
    vol, area = abs(float(mesh.volume)), float(mesh.area)
    inner, skin = vol / h ** 3, area / h ** 2
    elements = inner + 0.55 * skin
    if req.h_mm is None and elements > 1.15 * DEFAULT_MAX_ELEMENTS:        # the check makes its grid coarser until it fits
        h *= (elements / DEFAULT_MAX_ELEMENTS) ** (1.0 / 3.0)
        inner, skin = vol / h ** 3, area / h ** 2
        elements = float(DEFAULT_MAX_ELEMENTS)
    dof = 3.0 * (elements + 0.5 * skin)
    level = req.buckling or ("concept" if spec.external_body is not None or req.buckling_modes else "off")
    cases = len(req.load_cases or getattr(spec.loads, "load_cases", None) or []) or 1
    out = estimate(int(elements), int(dof), cases, buckling=None if level == "off" else level, buckling_dof=int(min(dof, CONCEPT_MAX_DOF) if level == "concept" else dof), modes=max(1, int(req.buckling_modes or 1)), modal=_parse_modal(req.modal)["n"])
    out.update(h_mm=round(h, 3), free_memory_gb=round(free_memory_gb(), 1), too_many_elements=bool(elements > 1.6 * DEFAULT_MAX_ELEMENTS))
    return out


def _check_in_background(req: FinalCheckRequest) -> int:
    """Start the check of the current body on its own thread (caller holds PIPELINE_LOCK, so the body cannot change before)."""
    with STATE_LOCK:
        name, mesh = STATE["current_spec"].project_name, STATE.get("latest_mesh")
    number = _check_begin(name, mesh, waiting=True)
    ctx = contextvars.copy_context()

    def work() -> None:
        try:
            with PIPELINE_LOCK:
                with STATE_LOCK:
                    same = STATE.get("latest_mesh") is mesh
                if not same:
                    _check_end("cancelled", None, "Kontroli nie zaczęto: w programie jest już inna bryła.", "The check was not started: the program holds another body now.", number)
                    return
                _CHECK_NUMBER.set(number)
                fc = api_final_check(req.model_copy(update={"background": False}))["final_check"]
                with CHECK_LOCK:
                    waiting = CHECK_PROGRESS.get("state") == "waiting" and CHECK_PROGRESS.get("id") == number          # the result was already there and nothing was computed again
                if waiting:
                    _check_end("done", _brief_check(fc), (fc.get("verdict") or {}).get("pl", ""), (fc.get("verdict") or {}).get("en", ""))
        except PipelineCancelledError:
            pass                                                     # already recorded
        except Exception as exc:
            logger.exception("Background check failed")
            _check_end("error", {"error": f"{type(exc).__name__}: {exc}"}, f"Kontrola nie powiodła się: {exc}", f"The check failed: {exc}", number)

    threading.Thread(target=lambda: ctx.run(work), name="final-check", daemon=True).start()
    return number


# ------------------------------------------------------------------------------------------- rounds: the program corrects the weakest places itself
ROUNDS_LOCK = threading.Lock()
ROUNDS_CANCEL = threading.Event()
ROUNDS_NOW: Dict[str, Any] = {"state": "idle"}
_ROUNDS_KEEP = ("current_spec", "cached_fem", "mesh_key", "latest_mesh", "external_body_id", "stl_url", "stress_ply_url", "fem_preview_url", "solver_meta", "print_report", "split_report", "bed_fit", "cad_files",
                "blender_files", "stage_status", "stage_timings", "active_stage", "last_validation", "preview_render_url", "preview_render_path", "precast_notices", "check_lines")


class RoundsRequest(BaseModel):
    model_config = {"extra": "forbid"}
    max_rounds: int = Field(default=5, ge=1, le=8, description="At most this many rounds; each one builds and checks a whole body")
    keep: List[str] = Field(default_factory=list, max_length=200, description="Names of parts (strokes) that must stay as they are")
    words: str = Field(default="", max_length=20000, description="Request of the user; sizes of sections given in it stay. The requests of this project are read anyway")
    background: bool = Field(default=False, description="Answer at once; follow with GET /api/rounds/progress")


def _rounds_snapshot() -> Dict[str, Any]:
    """The body on the screen with its check and files, so that it can come back exactly as it was (caller holds PIPELINE_LOCK)."""
    folder = Path(tempfile.mkdtemp(prefix="biotop-rounds-"))
    for f in OUTPUT_DIR.glob("latest_*"):
        if f.is_file():
            shutil.copy2(f, folder / f.name)
    with STATE_LOCK:
        kept = {k: STATE.get(k) for k in _ROUNDS_KEEP}
        kept.update(current_spec=kept["current_spec"].model_copy(deep=True), solver_meta=dict(kept["solver_meta"] or {}), stage_status=dict(kept["stage_status"]), stage_timings=dict(kept["stage_timings"]))
    return {"state": kept, "folder": folder, "at": time.monotonic()}


def _rounds_restore(shot: Dict[str, Any]) -> None:
    for f in OUTPUT_DIR.glob("latest_*"):
        if f.is_file() and not (shot["folder"] / f.name).exists():
            f.unlink(missing_ok=True)
    for f in shot["folder"].iterdir():
        shutil.copy2(f, OUTPUT_DIR / f.name)
    mark = f"{time.monotonic():.2f}"
    with STATE_LOCK:
        STATE.update({k: v for k, v in shot["state"].items()})
        chosen = STATE.get("check_chosen")
        if chosen and chosen[0] > shot["at"]:                        # switched while the work went on: the body goes back, the choice stays
            STATE["current_spec"] = _with_check(STATE["current_spec"], chosen[1])
        for key in ("stl_url", "stress_ply_url", "fem_preview_url"):
            if STATE.get(key):
                STATE[key] = f"{str(STATE[key]).split('?')[0]}?t={mark}_back"
        STATE["state_version"] += 1


def _rounds_words() -> str:
    """What the user asked for in this project, in his own words."""
    with STATE_LOCK:
        said = [str(v.get("prompt") or "") for v in STATE.get("version_history") or []]
    return "\n".join(q for q in said if q)


def _rounds_say(**more: Any) -> None:
    with ROUNDS_LOCK:
        ROUNDS_NOW.update(more)


def _rounds_check(spec: BionicSpec, mesh: Any, **more: Any) -> Dict[str, Any]:
    """The usual check with the options of the last one by the user, always with every load case of the project."""
    with STATE_LOCK:
        last = STATE.get("check_request")
    base = (last or FinalCheckRequest()).model_copy(update={"background": False, "estimate_only": False, "load_cases": None, "export_deformation_field": False, **more})
    fc = api_final_check(base)["final_check"]
    if last is not None or more:
        with STATE_LOCK:
            STATE["check_request"] = last                            # a finer grid for one body is not a wish for the next one
    return fc


def _rounds_locked(req: RoundsRequest) -> Dict[str, Any]:
    """Thicken the weakest, slim what has much to spare, build, check; the best body stays (caller holds PIPELINE_LOCK)."""
    from biotopo.engine import rounds as R
    from biotopo.engine.geometry_audit import closed_opening
    from biotopo.engine.purpose import before_sparing, effort
    from biotopo.engine.thin_rounds import NoLook
    from biotopo.engine.thin_skin import thin_sheets
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm, joint_blend

    def stop_if_asked() -> None:
        if ROUNDS_CANCEL.is_set():
            raise PipelineCancelledError("Rundy przerwane. / The rounds were stopped.")

    def here() -> Dict[str, Any]:
        with STATE_LOCK:
            meta, mesh = STATE.get("solver_meta") or {}, STATE.get("latest_mesh")
            return {"spec": STATE["current_spec"].model_copy(deep=True), "mesh": mesh, "volume": abs(float(getattr(mesh, "volume", 0.0) or 0.0)),
                    "openings": 0 if mesh is None else 1 - int(mesh.euler_number) // 2, "holes": sum(n.get("code") == "hole_not_in_design" for n in (meta.get("final_check") or {}).get("notices") or []), "loose": sum(n.get("code") == "islands_removed" for n in meta.get("notices") or []), "fc": dict(meta.get("final_check") or {})}

    def checked(**more: Any) -> Dict[str, Any]:
        with STATE_LOCK:
            spec, mesh = STATE["current_spec"], STATE.get("latest_mesh")
        _rounds_check(spec, mesh, **more)
        return here()

    with STATE_LOCK:
        spec0, printed = STATE["current_spec"], STATE["stage_status"].get("print_prep") == "ready"
        need_mesh, _why = _mesh_needs_rebuild_locked()
    if spec0.optimizer.method == "force_form":
        raise HTTPException(status_code=422, detail={"code": "no_parts", "pl": "Ta bryła rośnie wprost z sił, a nie z prętów i płyt, więc „Wzmocnij” nie ma czego pogrubić. Żeby była mocniejsza, zwiększ ilość materiału (udział objętości, `volume_fraction`) i zbuduj ją jeszcze raz.",
                                                     "en": "This body grows straight from the forces, not from rods and plates, so “Strengthen” has nothing to thicken. To make it stronger, raise the amount of material (`volume_fraction`) and build it again."})
    if spec0.external_body is not None or not R.changeable(spec0):
        raise HTTPException(status_code=422, detail={"code": "no_parts", "pl": "Rundy zmieniają grubość prętów i płyt z projektu, a ta bryła ich nie ma.", "en": "The rounds change the thickness of rods and plates of the project, and this body has none."})
    density = float(MATERIALS[spec0.material].density_kg_m3)
    density *= max(1.0, float(spec0.loads.model_scale or 1.0)) ** 3    # tonnes of the building, not grams of its 1:50 model
    keep = set(req.keep) | R.given_sizes(spec0, f"{_rounds_words()}\n{req.words}")
    unknown = set(req.keep) - {st.name for st in spec0.strokes}
    if unknown:
        raise HTTPException(status_code=422, detail={"code": "unknown_parts", "pl": f"Nie ma takich części: {listed(sorted(unknown))}.", "en": f"There are no such parts: {listed(sorted(unknown))}."})
    stop_if_asked()
    if need_mesh:
        _run_stage3_mesh(check=False)
    stop_if_asked()
    now = here()
    if not now["fc"] or now["fc"].get("error") or "parts" not in now["fc"] or now["fc"].get("cases_left_out"):
        now = checked()
        stop_if_asked()
    if now["fc"].get("error"):
        raise HTTPException(status_code=422, detail={"code": "no_check", "pl": f"Rundy potrzebują kontroli, a ta się nie udała: {now['fc'].get('error')}", "en": f"The rounds need the check, and it failed: {now['fc'].get('error_en') or now['fc'].get('error')}"})
    row = lambda q: R.numbers(q["fc"], q["volume"], density)  # noqa: E731
    first, best, shot = now, now, _rounds_snapshot()
    table: List[Dict[str, Any]] = [{"round": 0, "kept": True, "said": {"pl": "Bryła na początku.", "en": "The body at the start."}, **row(now)}]
    _rounds_say(rows=table)
    kept, slim, push, misses, settled, stopped = 0, True, 1.0, 0, set(), False
    use = effort(spec0)
    thrift = not use.spare                                           # sparing rounds go the usual way first and take the rest afterwards, so they never end heavier than the usual ones
    ease = 1.0                                                       # shorter steps of slimming, when the user wants to spare material and a step went too far
    blend0 = joint_blend(spec0, estimate_solver_voxel_mm(spec0))
    options: Dict[str, Any] = {}                                     # a closer check of one body holds for the next ones too: bodies are compared on the same terms
    in_sight = True                                                  # the best body is the one on the screen
    thrown: Optional[Dict[str, Any]] = None                          # the check of the round that was thrown away just before
    why = ("Zrobiono wszystkie rundy.", "All rounds are done.")
    shown = None                                                     # the body the user sees, while the rounds go on from a fuller one
    failed = True
    try:
        fuller = before_sparing(best["spec"]) if use.spare and R.status(best["fc"]) == "pass" else None
        if fuller is not None:
            in_sight = False
            _rounds_say(now=("Zaczynam od pełniejszej bryły sprzed suwaka", "Starting from the fuller body before the slider"))
            with STATE_LOCK:
                STATE["cached_fem"] = None
            _run_stage1_layout(_settle_check(fuller), provider_label=STATE.get("last_provider"), force_reset=False)
            stop_if_asked()
            _run_stage2_fem()
            stop_if_asked()
            _run_stage3_mesh(check=False)
            stop_if_asked()
            start = checked(**options)
            stop_if_asked()
            if R.status(start["fc"]) == "pass":
                shown, best = (best, shot), start
                shot, in_sight = _rounds_snapshot(), True
                table.append({"round": 0, "kept": False, "said": {"pl": "Pełniejsza bryła sprzed suwaka: od niej program odchudza.", "en": "The fuller body before the slider: the program slims from it."}, **row(start)})
                _rounds_say(rows=table)
            else:
                _rounds_restore(shot)
                in_sight = True
        n = 0
        while n < req.max_rounds:
            stop_if_asked()
            fc = best["fc"]
            holds = R.status(fc) == "pass"
            change = R.plan(best["spec"], fc, estimate_solver_voxel_mm(best["spec"]), best["mesh"].bounds, keep, slim=slim, push=push, volume_mm3=best["volume"], blend_of_project=blend0, ease=ease, use=None if thrift else effort(spec0, usual=True), failed=thrown)
            if holds and change is not None and not change["slimmer"] and R.factor(fc) >= use.grow_from:
                change = None
            if change is None and holds and not thrift:
                thrift = True
                continue
            ask = ((fc.get("verdict") or {}).get("call") or {}).get("options") or {}
            if change is None and holds and id(best["mesh"]) not in settled and (fine := R.finer_grid(fc, best["volume"])):
                ask = {"h_mm": fine}                                                                 # it holds, but on a grid that hardly sees the thinnest parts: only the finer one may end the rounds
            if change is None and ask and id(best["mesh"]) not in settled:                           # nothing is too thin, the check only cannot tell yet: ask it closer
                settled.add(id(best["mesh"]))
                _rounds_say(now=("Sprawdzam dokładniej", "Checking more closely"))
                options.update({"buckling": "exact"} if ask.get("buckling") == "exact" else {"h_mm": float(ask["h_mm"])} if ask.get("h_mm") else {})
                if not in_sight:                                                                     # the round before was dropped: its body is still on the screen, and that one would be computed and kept
                    _rounds_restore(shot)
                in_sight = False
                closer = checked(**options)
                stop_if_asked()
                if closer["fc"].get("error"):
                    why = ("Dokładniejsza kontrola się nie udała, więc zostaje poprzedni wynik.", "The closer check failed, so the previous result stays.")
                    break
                best = closer
                shutil.rmtree(shot["folder"], ignore_errors=True)
                shot, in_sight = _rounds_snapshot(), True
                table.append({"round": n, "kept": True, "closer": True, "said": {"pl": "Ta sama bryła policzona dokładniej.", "en": "The same body computed more closely."}, **row(best)})
                _rounds_say(rows=table)
                continue
            if change is None and R.unconfirmed(fc):                                                 # no grid settles it: what the verdict advises, the button does
                change = R.plan(best["spec"], fc, estimate_solver_voxel_mm(best["spec"]), best["mesh"].bounds, keep, slim=False, push=push, volume_mm3=best["volume"], blend_of_project=blend0, failed=thrown, doubt=True)
            if change is None:
                locked = bool(keep) and R.plan(best["spec"], fc, estimate_solver_voxel_mm(best["spec"]), best["mesh"].bounds) is not None
                why = (("", "") if holds else
                       ("Słabe miejsce ma wymiar podany przez Ciebie, więc go nie ruszam.", "The weak place has a size given by you, so it stays.") if locked else
                       ("Zapas prętów i płyt już wystarcza. Reszty, o której mówi kontrola (np. wyboczenie, stanie na podłodze, zbyt rzadka siatka), rundy nie umieją poprawić.", "The rods and plates are strong enough now. What the check still says (buckling, standing on the floor, a grid that is too coarse) is beyond the rounds.") if R.factor(fc) >= 1.0 else
                       ("Tego miejsca rundy nie umieją poprawić grubością prętów i płyt.", "The rounds cannot mend this place by the thickness of rods and plates."))
                break
            n += 1
            told = R._change_words(change)
            _rounds_say(now=(f"Runda {n}: {told[0]}", f"Round {n}: {told[1]}"), round=n)
            in_sight = False
            with _doing("form", f"Runda {n} z {req.max_rounds}: {told[0]}", f"Round {n} of {req.max_rounds}: {told[1]}"):
                with STATE_LOCK:
                    STATE["cached_fem"] = None                                                       # every body starts from the same point, whatever round came before
                _run_stage1_layout(_settle_check(_apply_spec_patch_dict(best["spec"].model_dump(), change["patch"])), provider_label=STATE.get("last_provider"), force_reset=False)
                stop_if_asked()
                _run_stage2_fem()
                stop_if_asked()
                _run_stage3_mesh(check=False)
            stop_if_asked()
            new = checked(**options)
            stop_if_asked()                                                                          # a check that was cut short is no result
            closed = change["rounder"] and new["openings"] < best["openings"] and closed_opening(best["mesh"], new["mesh"], estimate_solver_voxel_mm(best["spec"]))      # the triangles only raise the question
            broken = "pieces" if new["loose"] > best["loose"] else "hole" if new["holes"] > best["holes"] else "opening" if closed else ""
            refused = R.refusal((best["fc"], best["volume"]), (new["fc"], new["volume"]), broken, use.grow_from)
            stays = not refused
            said = R.say(n, change, row(best), row(new), refused) if not new["fc"].get("error") else {"pl": f"Runda {n}: kontrola się nie udała, zostaje poprzednia bryła.", "en": f"Round {n}: the check failed, the previous body stays."}
            table.append({"round": n, "kept": stays, **({"refused": refused} if refused else {}), "said": said, "thicker": change["thicker"], "slimmer": change["slimmer"], **({"doubts": sorted(R._doubts(new["fc"]))} if thin_sheets(new["spec"]) else {}), **row(new)})
            _rounds_say(rows=table)
            _record_activity(f"🔁 {said['pl']}", state="running", source="fem", message_en=f"🔁 {said['en']}")
            if stays:
                best, kept, misses, push, thrown = new, kept + 1, 0, 1.0, None
                shutil.rmtree(shot["folder"], ignore_errors=True)
                shot, in_sight = _rounds_snapshot(), True
                continue
            misses, thrown = misses + 1, None if new["fc"].get("error") or change["slimmer"] else new["fc"]       # a body that was slimmed is weak because of that
            if thin_sheets(best["spec"]) and misses < 2:                                             # a building is sized as a whole: once more with a larger reserve
                push = 1.8
                continue
            if holds and use.spare and misses < 4 and change["slimmer"]:
                thrift, ease = True, ease * (0.5 if thrift else 1.0)
                continue
            if misses >= 2 or holds:
                why = ("Dalsze rundy nic nie dają.", "Further rounds bring nothing.")
                break
            slim, push = False, 1.5                                                                  # once more: only thicken, and more boldly
    except PipelineCancelledError:
        stopped, why = True, ("Przerwano na Twoje życzenie.", "Stopped at your wish.")
    except NoLook as exc:
        why = (f"Nie udało się dobrać grubości: {exc.pl}", f"The thicknesses could not be chosen: {exc.en}")
    else:
        failed = False
    finally:
        if shown is not None:
            if (failed and not kept) or best["volume"] >= shown[0]["volume"]:        # the way from the fuller body brought nothing lighter than the one on the screen
                shutil.rmtree(shot["folder"], ignore_errors=True)
                (best, shot), kept, in_sight = shown, 0, False
            else:
                shutil.rmtree(shown[1]["folder"], ignore_errors=True)
        if not in_sight:
            _rounds_restore(shot)
        shutil.rmtree(shot["folder"], ignore_errors=True)
        PIPELINE_CANCEL_EVENT.clear()
    if kept and printed and not stopped:
        _run_stage4_print_prep(split_for_bed=False)
    last = row(best)
    said = R.summary(table[0], last, best["fc"], kept, why)
    with STATE_LOCK:
        report = {"rounds": table, "said": said, "kept": kept, "stopped": stopped, "kept_as_given": sorted(keep)}
        STATE["solver_meta"] = {**(STATE.get("solver_meta") or {}), "rounds": report}
        STATE["state_version"] += 1
    _record_activity(f"🔁 {said['pl']}", state="ready", source="fem", message_en=f"🔁 {said['en']}")
    return report


def _rounds_run(req: RoundsRequest, start: Dict[str, Any]) -> Dict[str, Any]:
    with PIPELINE_LOCK:
        try:
            _same_project(start)
            report = _rounds_locked(req)
            _rounds_say(state="cancelled" if report["stopped"] else "done", result=report)
            return report
        except HTTPException as exc:
            _rounds_say(state="error", error=exc.detail)
            raise
        except PipelineCancelledError:                               # before the first round: nothing has changed
            _rounds_say(state="cancelled")
            raise
        except Exception as exc:
            _rounds_say(state="error", error={"pl": f"Rundy się nie udały: {exc}", "en": f"The rounds failed: {exc}"})
            raise


@app.post("/api/rounds", tags=["Rurociąg 4-Etapowy"])
def api_rounds(req: Optional[RoundsRequest] = None) -> Dict[str, Any]:
    """Program sam poprawia najsłabsze miejsca: pogrubia je, odchudza części z dużym nadmiarem i liczy znowu (najwyżej `max_rounds` rund).

    Siły, układy obciążeń i wymagany zapas zostają bez zmian; o wyniku mówi zwykła kontrola gotowej bryły. Zostaje najlepsza bryła, nigdy gorsza od początkowej.
    Wymiary przekrojów podane przez człowieka i części z `keep` zostają. Przerwanie: POST /api/rounds/cancel (zostaje najlepsza dotąd bryła).
    """
    req, start = req or RoundsRequest(), _project_now()
    with ROUNDS_LOCK:
        if ROUNDS_NOW.get("state") == "running":
            raise HTTPException(status_code=409, detail={"code": "busy", "pl": "Rundy już trwają.", "en": "The rounds are running already."})
        ROUNDS_NOW.clear()
        ROUNDS_CANCEL.clear()
        ROUNDS_NOW.update(state="running", round=0, max_rounds=req.max_rounds, t0=time.monotonic(), rows=[], now=("Zaczynam od kontroli bryły", "Starting with the check of the body"))
    if req.background:
        ctx = contextvars.copy_context()

        def work() -> None:
            try:
                _rounds_run(req, start)
            except (HTTPException, PipelineCancelledError):
                pass                                                 # told by the progress
            except Exception:
                logger.exception("Rounds failed")

        threading.Thread(target=lambda: ctx.run(work), name="rounds", daemon=True).start()
        return {"status": "started", "progress": "GET /api/rounds/progress"}
    report = _rounds_run(req, start)
    return {"status": "cancelled" if report["stopped"] else "ok", **report, "state": _state_response()}


@app.get("/api/rounds/progress", tags=["Rurociąg 4-Etapowy"])
def api_rounds_progress(wait_s: float = 0.0) -> Dict[str, Any]:
    """Która runda trwa i co dały poprzednie. state: idle | running | done | cancelled | error. `wait_s` (do 25): czekaj na koniec."""
    end = time.monotonic() + max(0.0, min(25.0, wait_s))
    while True:
        with ROUNDS_LOCK:
            c = dict(ROUNDS_NOW)
        if c.get("state") != "running" or time.monotonic() >= end:
            break
        time.sleep(0.25)
    out = {k: c[k] for k in ("state", "round", "max_rounds", "error") if k in c}
    if c.get("state") == "running":
        out.update(pl=c["now"][0], en=c["now"][1], elapsed_s=round(time.monotonic() - c["t0"], 1), rounds=list(c.get("rows") or []))
    return {**out, **(c.get("result") or {})}


@app.post("/api/rounds/cancel", tags=["Rurociąg 4-Etapowy"])
def api_rounds_cancel() -> Dict[str, Any]:
    """Przerywa rundy. Zostaje najlepsza dotąd bryła z wynikiem jej kontroli."""
    with ROUNDS_LOCK:
        if ROUNDS_NOW.get("state") != "running":
            return {"status": "not_running"}
    ROUNDS_CANCEL.set()
    PIPELINE_CANCEL_EVENT.set()
    return {"status": "cancel_requested"}


@app.get("/api/check/progress", tags=["Rurociąg 4-Etapowy"])
def api_check_progress(wait_s: float = 0.0, id: int = 0) -> Dict[str, Any]:
    """Co robi teraz kontrola gotowej bryły. `partial`: naprężenia i ugięcia, gdy wyboczenie albo drgania jeszcze się liczą.

    state: idle | waiting | running | done | error | cancelled | gone (kontroli o tym numerze już nie pamiętam). `wait_s` (do 25): czekaj na koniec.
    `id`: numer kontroli z odpowiedzi, która ją zaczęła; bez niego: ostatnia. Przerwanie: POST /api/check/cancel?id=…; gotowe naprężenia zostają.
    """
    end = time.monotonic() + max(0.0, min(25.0, wait_s))
    while True:
        with CHECK_LOCK:
            c = dict(CHECK_PROGRESS if not id or CHECK_PROGRESS.get("id") == id else CHECK_ENDED.get(id) or {"state": "gone", "id": id})
            steps = [dict(q) for q in c.get("steps") or []]
        if c.get("state") not in ("running", "waiting") or time.monotonic() >= end:
            break
        time.sleep(0.25)
    now = time.monotonic()
    out: Dict[str, Any] = {"state": c.get("state", "idle"), "id": c.get("id", 0)}
    if out["state"] in ("idle", "gone"):
        return out
    out.update(project=c.get("project"), body=c.get("body"), pl=c.get("pl"), en=c.get("en"), elapsed_s=round(float(c.get("ended") or now) - c["t0"], 1), silent_s=round(now - c["said"], 1) if out["state"] in ("running", "waiting") else 0.0, steps=steps)
    part = c.get("partial")
    if isinstance(part, dict):
        out.update(partial=_brief_check(part), pending=part.get("pending") or [], colours=c.get("colours") is not None)
    if out["state"] in ("running", "waiting"):
        out["cancel"] = f"POST /api/check/cancel?id={out['id']}"
    elif c.get("result") is not None:
        out["final_check"] = _brief_check(c["result"])
    return out


@app.post("/api/check/cancel", tags=["Rurociąg 4-Etapowy"])
def api_check_cancel(id: int = 0, abandon: bool = False) -> Dict[str, Any]:
    """Przerywa tylko kontrolę o tym numerze (bez numeru: bieżącą). Innych obliczeń nie rusza; gotowe naprężenia zostają.

    `abandon`: bryła zaraz się zmieni, więc nie kończ nawet oceny tego, co policzone; kontrola nie zostawia wtedy żadnego wyniku.
    """
    with CHECK_LOCK:
        now = CHECK_PROGRESS.get("id"), CHECK_PROGRESS.get("state")
        number = id or now[0]
        if number is not None and (now == (number, "waiting") or CHECK_ENDED.get(number, {}).get("state") == "waiting"):
            CHECK_DROPPED.add(number)
            return {"status": "cancel_requested", "id": number}
        if now != (number, "running"):
            return {"status": "not_running", "id": number}
        PIPELINE_CANCEL_EVENT.abandoned = abandon                    # type: ignore[attr-defined]
        PIPELINE_CANCEL_EVENT.set()
    STATE["check_dropped_at"] = time.monotonic()
    pl, en = "Przerywam. Kończę ocenę tego, co już policzone…", "Stopping. Finishing the judgement of what is already computed…"
    _check_say(pl, en)
    _record_activity(f"🧪 {pl}", state="running", source="fem", message_en=f"🧪 {en}")
    return {"status": "cancel_requested", "id": number}


@app.post("/api/body/import", tags=["Rurociąg 4-Etapowy"])
def api_body_import(
    request: str = Form(..., description="JSON BodySetup: units, material, supports, loads, surface_loads, load_cases, repair ... (schemat: GET /api/body/schema)"),
    file: Optional[UploadFile] = File(default=None, description="STL, OBJ, GLB albo 3MF"),
    path: str = Form(default="", description="Zamiast pliku: ścieżka w folderze roboczym programu albo w BIOTOPO_FILE_ROOTS"),
    parts: Optional[UploadFile] = File(default=None, description="Opcjonalnie: te same elementy osobno (te same jednostki i osie), tylko do widoku rozstrzelonego"),
    check: str = Form(default="{}", description="JSON FinalCheckRequest (h_mm, modal, e_mode, buckling_modes ...) albo 'off'"),
) -> Dict[str, Any]:
    """Bryła zbudowana poza programem: odczyt, kontrola szczelności, jednostek i liczby kawałków, a potem ta sama kontrola gotowej bryły.

    Bryła nie jest zmieniana. Naprawy (`repair`) dzieją się tylko na polecenie i każda jest opisana w `body.operations`.
    """
    from biotopo.engine.body_setup import BodySetup
    from biotopo.engine.external_body import MAX_BYTES, BodyError, file_roots, resolve_allowed

    try:
        setup = BodySetup.model_validate_json(request)
        want = None if check.strip().lower() in ("off", "false", "none") else FinalCheckRequest.model_validate_json(check or "{}")
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=[{"field": ".".join(map(str, e["loc"])), "problem": e["msg"]} for e in exc.errors(include_url=False)]) from exc
    try:
        if (file is None) == (not path.strip()):
            raise BodyError("Podaj dokładnie jedno: plik albo path.", "Give exactly one: a file or a path.")
        if file is not None:
            name, data = file.filename or "body", file.file.read(MAX_BYTES + 1)
        else:
            if is_public_demo_enabled():
                raise BodyError("Ścieżki na serwerze są wyłączone w publicznym demo.", "Server paths are disabled in the public demo.")
            src = resolve_allowed(path.strip(), file_roots(WORKSPACE_DIR / "workspace"))
            if src.stat().st_size > MAX_BYTES:
                raise BodyError("Plik jest za duży (limit 150 MB).", "The file is too large (150 MB limit).")
            name, data = src.name, src.read_bytes()
        more = None if parts is None else (parts.filename or "parts", parts.file.read(MAX_BYTES + 1))
    except BodyError as exc:
        raise HTTPException(status_code=422, detail={"pl": exc.pl, "en": exc.en}) from exc
    return _import_body(name, data, setup, want, more)


def _import_body(name: str, data: bytes, setup: Any, want: Optional["FinalCheckRequest"], parts: Optional[Tuple[str, bytes]] = None, story: Optional[Tuple[str, str]] = None,
                 sketch: Optional[Tuple[str, int]] = None) -> Dict[str, Any]:
    """Body from bytes into the window, and its check. `story`: what to write in the activity log instead of 'imported a body'."""
    from biotopo.engine.body_setup import build_spec
    from biotopo.engine.external_body import BodyError, load_body, save_body

    asked = time.monotonic()
    try:
        mesh, info = load_body(data, name, setup.units, setup.scale, setup.up_axis, setup.repair, setup.expected_size)
        spec = build_spec(setup, info)
        if sketch is not None:
            spec.external_body.sketch_id, spec.external_body.sketch_variant = sketch
        parts_mesh = None
        if parts is not None:
            parts_mesh, parts_info = load_body(parts[1], parts[0], setup.units, setup.scale, setup.up_axis)
            off = np.abs(np.asarray(parts_info["bounds_mm"], dtype=float) - np.asarray(info["bounds_mm"], dtype=float)).reshape(2, 3).max(0)
            size = np.asarray(info["size_mm"], dtype=float)          # each axis on its own: 3% of the length would hide a shift larger than the thickness
            if (off > 0.03 * size + 0.1).any():
                raise BodyError("Elementy z drugiego pliku nie leżą w tym samym miejscu co bryła. Zapisz oba pliki w jednym układzie współrzędnych.",
                                "The elements in the second file do not lie where the body is. Save both files in one coordinate system.")
            spec.external_body.parts_id = parts_info["body_id"]
            vol, whole = float(parts_info["volume_mm3"]), float(info["volume_mm3"])
            if abs(vol - whole) > 0.25 * whole:
                spec.external_body.notices.append({"code": "elements_differ", "level": "warning",
                                                   "pl": f"Elementy z drugiego pliku mają razem {pl_num(f'{100.0 * vol / whole:.0f}')}% objętości bryły. Kolory naprężeń na elementach pokazują miejsce w bryle, a nie wytrzymałość elementu.",
                                                   "en": f"The elements in the second file have {100.0 * vol / whole:.0f}% of the volume of the body. Stress colours on them show the place in the body, not the strength of the element."})
    except BodyError as exc:
        raise HTTPException(status_code=422, detail={"pl": exc.pl, "en": exc.en}) from exc
    except MemoryError as exc:
        raise HTTPException(status_code=413, detail={"pl": "Za mało pamięci na tę siatkę. Uprość ją.", "en": "Not enough memory for this mesh. Simplify it."}) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=[{"field": ".".join(map(str, e["loc"])), "problem": e["msg"]} for e in exc.errors(include_url=False)]) from exc
    with PIPELINE_LOCK, _former_body_back():
        _stop_if_dropped(asked)
        save_body(mesh, _bodies_dir())
        record = spec.external_body.model_dump(include=set(_BODY_FACTS))
        record["notices"] = [n for n in record["notices"] if n["code"] != "elements_differ"]
        (_bodies_dir() / f"{info['body_id']}.info.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        if parts_mesh is not None:
            save_body(parts_mesh, _bodies_dir())
        _prune_bodies(keep=info["body_id"])
        parts_mesh = data = None                                     # hundreds of megabytes that the check can use
        mesh._cache.clear()
        with STATE_LOCK:
            _forget_versions()
            STATE["active_project_id"] = STATE["active_project_name"] = None
        _run_stage1_layout(spec, provider_label=setup.made_by or "agent", force_reset=True)
        _show_external_body(spec, mesh, auto_check=False)
        if story is not None:
            _record_activity(story[0], state="ready", source="ui", message_en=story[1])
        who = ("bryłę od agenta", "a body from an agent") if spec.external_body.origin == "agent" else ("bryłę z pliku", "a body from a file")
        if story is None:
            _record_activity(f"📥 Wczytano {who[0]}: {info['file_name']} ({info['faces']} trójkątów, {info['pieces']} kaw.)", state="ready", source="ui",
                             message_en=f"📥 Imported {who[1]}: {info['file_name']} ({info['faces']} triangles, {info['pieces']} pcs)")
        fc = started = None
        if want is not None and info["checkable"] and (want.background or want.estimate_only):
            started = api_final_check(want)
            if "final_check" in started:
                started, fc = None, started["final_check"]
        elif want is not None and want.estimate_only:
            fc = None
        elif want is not None:
            fc = api_final_check(want)["final_check"]
        elif info["problems"]:
            fc = _run_final_check_locked(spec, mesh)
        state = _state_response()
    if started is not None:
        return {"status": "ok", "check_status": "estimated" if started["status"] == "estimate" else "running", "body": info, "final_check": None, "verdict": None, "estimate": started["estimate"], "check_id": started.get("id"),
                "progress": "GET /api/check/progress", "body_source": state["body_source"], "notices": state["notices"], "state": state}
    done = "not_requested" if want is None else ("failed" if not fc or fc.get("error") else "completed")
    return {"status": "ok" if info["checkable"] else "not_checkable", "check_status": done, "body": info, "final_check": fc, "verdict": (fc or {}).get("verdict"),
            "body_source": state["body_source"], "notices": state["notices"], "state": state}


# ------------------------------------------------------------------------------------------- force sketch: from forces to a form
SKETCH_LOCK = threading.Lock()
_SKETCH_NAME = re.compile(r"[0-9a-f]{12}")


def _sketch_dir(ident: str) -> Path:
    folder = WORKSPACE_DIR / "workspace" / "sketches" / ident
    if not _SKETCH_NAME.fullmatch(ident) or not (folder / "sketch.json").is_file():
        raise HTTPException(status_code=404, detail={"pl": "Nie ma takiego szkicu. Zrób nowy: POST /api/sketch.", "en": "There is no such sketch. Make a new one: POST /api/sketch."})
    return folder


def _sketches_in_use() -> set:
    """Sketches that the project in the window or a saved project still needs for its next step."""
    with STATE_LOCK:
        body = STATE["current_spec"].external_body
    used = {body.sketch_id} if body is not None else set()
    for f in PROJECTS_DIR.glob("*.biotop.json"):
        try:
            used |= set(re.findall(r'"sketch_id"\s*:\s*"([0-9a-f]{12})"', f.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError):
            continue
    return used


def _sketch_on_screen(spec: BionicSpec) -> Optional[Dict[str, Any]]:
    """{id, variant} when the body in the window is a force sketch; id is None when its files are gone. Projects from before the number was kept are found by their name."""
    body = spec.external_body
    if body is None or not re.fullmatch(r"szkic-[a-z]+\.stl", body.file_name or ""):
        return None
    root = WORKSPACE_DIR / "workspace" / "sketches"
    if body.sketch_id:
        return {"id": body.sketch_id if (root / body.sketch_id / "sketch.json").is_file() else None, "variant": body.sketch_variant or 1}
    principle, found = body.file_name[6:-4], []
    for f in root.glob("*/sketch.json"):
        try:
            for i, v in enumerate(json.loads(f.read_text(encoding="utf-8"))["variants"], 1):
                if v["principle"] == principle and v["check_setup"].get("name") == spec.project_name:
                    found.append((f.stat().st_mtime, f.parent.name, i))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if not found:
        return {"id": None, "variant": 1}
    _at, ident, variant = max(found)
    return {"id": ident, "variant": variant}


def _look_at_corner(folder: Path, task: Dict[str, Any], v: Dict[str, Any]) -> None:
    from biotopo.engine.force_layout import SUPPORT
    from biotopo.engine.force_sketch import UNITS_MM, SketchTask, corner_notice, seat_corner

    v["corner"] = None
    try:
        lay = json.loads((folder / Path(v["files"]["project"]).name.replace(".project.json", ".layout.json")).read_text(encoding="utf-8"))
        feet = np.array([x for x, kind in zip(lay["X"], lay["kind"]) if kind == SUPPORT], float).reshape(-1, 3)
        if len(feet) and all(s for s, kind in zip(lay["stands"], lay["kind"]) if kind == SUPPORT):
            given = SketchTask.model_validate(task)
            v["corner"] = seat_corner(given, UNITS_MM[given.units], feet, np.array([*feet[:, :2].mean(0), 0.0]), float(v["mass_kg"]) * 9.81)
            if v["corner"] is not None and v["corner"] < 1.0:
                v["notices"] = [*v.get("notices", []), corner_notice(len(feet))]
    except (OSError, ValueError, KeyError) as exc:
        logger.info("The corner of the seat was not looked at: %s", type(exc).__name__)


def _sketch_brief(sketch: Dict[str, Any], variant: int, folder: Path) -> str:
    """The sketch in words and numbers for the AI that draws a form on it: what has to stay where it is, and the ways of the forces as a skeleton, not as a finished shape."""
    v = sketch["variants"][variant - 1]
    raw, setup = json.loads((folder / Path(v["files"]["project"]).name).read_text(encoding="utf-8")), v["check_setup"]
    mid = np.asarray(raw["bounding_box_center_mm"], float)

    def at(p: Any) -> str:
        return "(" + ", ".join(f"{q:.0f}" for q in np.asarray(p, float) - mid) + ")"

    def box(b: Any) -> str:
        return " × ".join(f"{'xyz'[c]} {b[c][0] - mid[c]:.0f}…{b[c][1] - mid[c]:.0f}" for c in range(3))

    lines = [f"SZKIC Z SIŁ, na którym masz narysować formę: „{v['name']['pl']}” ({v['idea']['pl']}).",
             "Podpory, powierzchnie użytkowe, siły i miejsca wolne zostają dokładnie tam, gdzie są niżej. Drogi sił to szkielet: pokazują, którędy ciężar idzie do ziemi. Narysuj na nich własną, skończoną formę z jednym zamysłem; nie kopiuj szkicu pręt po pręcie, ramiona wolno łączyć, wyginać i rozgałęziać.",
             f"Milimetry, środek układu w środku pudełka, pudełko {' × '.join(f'{q:.0f}' for q in raw['bounding_box_mm'])}."]
    lines += [f"- podpora „{s['name']}” ({'tylko stoi' if s.get('kind') == 'stands' else 'przykręcona'}): {box(s['box'])}" for s in setup.get("supports", [])]
    lines += [f"- powierzchnia „{s['name']}”: x {s['x'][0] - mid[0]:.0f}…{s['x'][1] - mid[0]:.0f}, y {s['y'][0] - mid[1]:.0f}…{s['y'][1] - mid[1]:.0f}, góra na z {s['z'][1] - mid[2]:.0f}, razem {s['total_n']:.0f} N" for s in setup.get("surface_loads", [])]
    lines += [f"- siła „{q['name']}” w {at(q['center'])}: [{', '.join(f'{c:.0f}' for c in q['force_n'])}] N" for q in setup.get("loads", [])]
    lines += [f"- wolne miejsce „{z['name']}”: środek {at(z['center'])}, wymiary {2 * z['radius']:.0f} × {2 * (z.get('hole_radius') or z['radius']):.0f} × {z['height']:.0f}" for z in raw.get("zones", []) if z["role"] == "keep_out" and z.get("shape") == "box"]
    for s in raw.get("strokes", [])[:60]:
        if s.get("points"):
            p = s["points"]
            lines.append(f"- droga sił {s['name']}: " + " → ".join(at(p[i]) for i in sorted({0, len(p) // 2, len(p) - 1})) + f", promień {s['radius_start']:.0f}…{s['radius_end']:.0f}")
    if any(n.get("code") == "tips_from_corner" for n in v.get("notices", [])):
        lines.append("Ten szkic przewraca się, gdy ktoś usiądzie na rogu siedziska: rozstaw nogi szerzej, tak żeby obrys stóp obejmował całe siedzisko.")
    return "\n\n" + "\n".join(lines) + "\n"


def _make_sketch(task: Any, quick: bool = False, edited: Optional[Tuple[Dict[str, Any], List[Any], Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Sketch saved in the workspace; `quick`: one variant, only for comparing; `edited`: layout, corrections and what to note about their origin."""
    from biotopo.engine.force_sketch import SketchError, make_sketch

    ident = uuid.uuid4().hex[:12]
    root = WORKSPACE_DIR / "workspace" / "sketches"
    folder = root / ident

    def tell(pl: str, en: str) -> None:
        _record_activity(f"🌱 „{task.name}”: {pl}", state="running", source="fem", message_en=f"🌱 “{task.name}”: {en}")

    with SKETCH_LOCK:
        SKETCH_CANCEL_EVENT.clear()                                  # only one sketch at a time: what is set now belongs to an earlier one
        try:
            with cancel_scope(SKETCH_CANCEL_EVENT), progress_scope(tell):
                if edited is None:
                    out = make_sketch(task, folder)
                else:
                    from biotopo.engine.force_edit import edit_sketch

                    out = {**edit_sketch(task, edited[0], edited[1], folder), **edited[2]}
        except SketchError as exc:
            _record_activity(f"🌱 „{task.name}”: {exc.pl}", state="error", source="fem", message_en=f"🌱 “{task.name}”: {exc.en}")
            raise HTTPException(status_code=422, detail={"pl": exc.pl, "en": exc.en}) from exc
        except ComputationCancelled as exc:
            shutil.rmtree(folder, ignore_errors=True)
            _record_activity("⛔ Szkic przerwany", state="cancelled", source="fem", message_en="⛔ Sketch cancelled")
            raise PipelineCancelledError(str(exc)) from exc
    out.pop("_made", None)
    out["id"] = ident
    out["picture_url"] = f"/api/sketch/{ident}/szkic.png"
    out["picture_path"] = out.pop("picture")
    for v in out["variants"]:
        v["urls"] = {k: f"/api/sketch/{ident}/{Path(p).name}" for k, p in v["files"].items()}
    (folder / "sketch.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    old = sorted((q for q in root.iterdir() if q.is_dir() and _SKETCH_NAME.fullmatch(q.name)), key=lambda q: q.stat().st_mtime)
    if len(old) > 24:
        needed = _sketches_in_use()
        for q in old[:-24]:
            if q.name not in needed:
                shutil.rmtree(q, ignore_errors=True)
    if not quick:
        names = ", ".join(v["name"]["pl"] for v in out["variants"])
        _record_activity(f"🌱 Szkic z sił „{task.name}”: {names} ({pl_num(str(out['time_s']))} s)", state="ready", source="fem",
                         message_en=f"🌱 Force sketch “{task.name}”: {', '.join(v['name']['en'] for v in out['variants'])} ({out['time_s']} s)")
    return out


class SketchRequest(BaseModel):
    model_config = {"extra": "forbid"}
    task: Dict[str, Any] = Field(description="What has to be held: supports, surfaces, loads, keep_out ... (schema: GET /api/sketch/schema)")
    show: int = Field(default=1, ge=0, le=4, description="Variant to show in the window as a working body right away; 0 = none")


@app.get("/api/sketch/schema", tags=["Szkic z sił"])
def api_sketch_schema() -> Dict[str, Any]:
    """Schemat zadania dla `POST /api/sketch` i przykład najprostszego wejścia."""
    from biotopo.engine.force_sketch import EXAMPLE, SketchTask

    return {"schema": SketchTask.model_json_schema(), "example": EXAMPLE}


@app.post("/api/sketch", tags=["Szkic z sił"])
def api_sketch(req: SketchRequest) -> Dict[str, Any]:
    """Podgląd dróg sił: którędy siły płyną od obciążeń do podpór, jako pręty i płaskie płyty. Trwa kilkanaście sekund. Projekt formy robi AI albo użytkownik w generatorze.

    To szkic: równowaga, zginanie ramy i wzór Eulera dla pojedynczych prętów. Bez werdyktu o wytrzymałości.
    """
    from biotopo.engine.force_sketch import SketchTask

    try:
        task = SketchTask.model_validate(req.task)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=[{"field": ".".join(map(str, e["loc"])), "problem": e["msg"]} for e in exc.errors(include_url=False)]) from exc
    began = time.monotonic()
    out = _make_sketch(task)
    _stop_if_dropped(began)
    if req.show:
        out["shown"] = _show_sketch(out["id"], min(req.show, len(out["variants"])), None)["shown"]
    return out


class SketchFromText(BaseModel):
    model_config = {"extra": "forbid"}
    prompt: str = Field(min_length=3, max_length=8000)
    provider: str = "claude_cli"
    model_name: Optional[str] = None


@app.post("/api/sketch/from_text", tags=["Szkic z sił"])
def api_sketch_from_text(req: SketchFromText) -> Dict[str, Any]:
    """Zdanie zamiast liczb: wybrany model wypisuje siły i miejsca, a kształt liczy program. Zwraca to samo co `POST /api/sketch`, razem z odczytanym zadaniem."""
    began = time.monotonic()
    try:
        task = ai_router.force_task(req.prompt, ai_router._normalize_provider(req.provider), req.model_name)
    except ValidationError as exc:
        first = exc.errors(include_url=False)[0]
        raise HTTPException(status_code=422, detail={"pl": f"Model źle opisał zadanie ({first['msg']}). Spróbuj jeszcze raz albo dopisz wymiary.", "en": f"The model described the task wrongly ({first['msg']}). Try again or add dimensions."}) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"pl": f"Model nie odpowiedział: {exc}", "en": f"The model did not answer: {exc}"}) from exc
    _unless_dropped(began)
    if task is None:
        raise HTTPException(status_code=422, detail={"pl": "W tym poleceniu nie ma sił ani powierzchni do utrzymania. Użyj zwykłego „Stwórz z AI”.", "en": "This request names no forces or surfaces to hold. Use the ordinary “Create with AI”."})
    out = _make_sketch(task)
    _stop_if_dropped(began)
    out["words"] = req.prompt.strip()                                # what the form that comes next is to be, in the words of the user
    (_sketch_dir(out["id"]) / "sketch.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    out["shown"] = _show_sketch(out["id"], 1, None)["shown"]
    return out


def _fine_sketch(folder: Path, sketch: Dict[str, Any], v: Dict[str, Any]) -> Optional[Path]:
    """Body on a fine grid, made once; None for sketches of an older version."""
    from biotopo.engine.force_edit import fine_body
    from biotopo.engine.force_sketch import SketchError, SketchTask

    stem = Path(v["files"]["project"]).name.replace(".project.json", "")
    layout, path = folder / f"{stem}.layout.json", folder / f"{stem}.fine.stl"
    if path.is_file():
        return path
    if not layout.is_file():
        return None
    _record_activity(f"🌱 „{v['name']['pl']}”: gładka bryła na gęstej siatce…", state="running", source="fem", message_en=f"🌱 “{v['name']['en']}”: smooth body on a fine grid…")
    with SKETCH_LOCK:
        SKETCH_CANCEL_EVENT.clear()
        try:
            with cancel_scope(SKETCH_CANCEL_EVENT):
                fine_body(SketchTask.model_validate(sketch["task"]), json.loads(layout.read_text(encoding="utf-8")), path)
        except (SketchError, MemoryError) as exc:
            logger.warning("Fine body of the sketch was not made: %s", exc)
            return None
        except ComputationCancelled as exc:
            raise PipelineCancelledError(str(exc)) from exc
    return path


def _show_sketch(ident: str, variant: int, want: Optional["FinalCheckRequest"]) -> Dict[str, Any]:
    from biotopo.engine.body_setup import BodySetup

    folder = _sketch_dir(ident)
    sketch = json.loads((folder / "sketch.json").read_text(encoding="utf-8"))
    if not 1 <= variant <= len(sketch["variants"]):
        raise HTTPException(status_code=422, detail={"pl": f"Szkic ma warianty 1–{len(sketch['variants'])}.", "en": f"The sketch has variants 1–{len(sketch['variants'])}."})
    v = sketch["variants"][variant - 1]
    setup = BodySetup.model_validate({**v["check_setup"], "story": {"principle": v["idea"]["pl"], "load_path": v["line"]["pl"], "strategy": sketch["says"]["pl"]}})
    fine = _fine_sketch(folder, sketch, v) if want is not None and not want.estimate_only else None                 # what goes to the check is what is handed over
    body_file = fine or folder / Path(v["files"]["body"]).name
    data = body_file.read_bytes()
    res = _import_body(f"szkic-{v['principle']}.stl", data, setup, want,
                       story=(f"🌱 W oknie jest szkic „{v['name']['pl']}”: bryła robocza bez werdyktu", f"🌱 The window shows the sketch “{v['name']['en']}”: a working body without a verdict"),
                       sketch=(ident, variant))
    with STATE_LOCK:
        STATE["shown_sketch"] = {"id": ident, "variant": variant, "body_id": res["body"]["body_id"], "task": sketch["task"]}
    more = {"check_leaves_out": sketch["check_leaves_out"]} if sketch.get("check_leaves_out") else {}          # sketches saved before the check knew these loads
    return {"shown": {"variant": variant, "name": v["name"], "body": str(body_file), "body_url": f"/api/sketch/{ident}/{body_file.name}", "fine": fine is not None, **more}, "body": res}


class SketchUse(BaseModel):
    model_config = {"extra": "forbid"}
    variant: int = Field(default=1, ge=1, le=4)
    how: Literal["body", "grow"] = Field(default="grow", description="'body' = the finished body of the sketch on a fine grid, with its check; 'grow' = the generator dresses the skeleton (stages 1-3)")
    check: Optional[FinalCheckRequest] = None
    changes: Dict[str, Any] = Field(default_factory=dict, description="Changes of the project before growing, deep merge into BionicSpec")


@app.post("/api/sketch/{ident}/use", tags=["Szkic z sił"])
def api_sketch_use(ident: str, req: SketchUse) -> Dict[str, Any]:
    """Wariant szkicu na życzenie użytkownika: bryła robocza z kontrolą (`body`) albo rozwinięta generatorem (`grow`)."""
    if req.how == "body":
        out = _show_sketch(ident, req.variant, req.check or FinalCheckRequest())
        return {**out["body"], "shown": out["shown"]}
    folder = _sketch_dir(ident)
    sketch = json.loads((folder / "sketch.json").read_text(encoding="utf-8"))
    if req.variant > len(sketch["variants"]):
        raise HTTPException(status_code=422, detail={"pl": f"Szkic ma warianty 1–{len(sketch['variants'])}.", "en": f"The sketch has variants 1–{len(sketch['variants'])}."})
    raw = json.loads((folder / Path(sketch["variants"][req.variant - 1]["files"]["project"]).name).read_text(encoding="utf-8"))
    try:
        spec = BionicSpec.model_validate(_deep_merge_dict(raw, req.changes) if req.changes else raw)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=[{"field": ".".join(map(str, e["loc"])), "problem": e["msg"]} for e in exc.errors(include_url=False)]) from exc
    return api_pipeline_run(PipelineRunRequest(spec=spec, stop_at_stage=3, strict=False, provider_label="Szkic z sił"))


class SketchEditRequest(BaseModel):
    model_config = {"extra": "forbid"}
    variant: int = Field(default=1, ge=1, le=4)
    edits: List[Dict[str, Any]] = Field(min_length=1, max_length=200, description="Corrections, one after another; limb numbers from the picture")
    show: bool = Field(default=True, description="Show the corrected body in the window")


@app.post("/api/sketch/{ident}/edit", tags=["Szkic z sił"])
def api_sketch_edit(ident: str, req: SketchEditRequest) -> Dict[str, Any]:
    """Celowana poprawka szkicu: usuń, pogrub, wyprostuj albo przesuń ramię, dodaj ramię, poręcz lub uchwyt. Siły liczą się od nowa, wynik to nowy szkic z jednym wariantem.

    `edits`: [{op: remove, limbs}, {op: thickness, limbs, times}, {op: straight, limbs}, {op: move, limb, point: from|middle|to, by | to}, {op: add, points}, {op: extra, points, diameter, name}].
    """
    from biotopo.engine.force_edit import SketchEdit
    from biotopo.engine.force_sketch import SketchTask

    folder = _sketch_dir(ident)
    sketch = json.loads((folder / "sketch.json").read_text(encoding="utf-8"))
    if req.variant > len(sketch["variants"]):
        raise HTTPException(status_code=422, detail={"pl": f"Szkic ma warianty 1–{len(sketch['variants'])}.", "en": f"The sketch has variants 1–{len(sketch['variants'])}."})
    layout = folder / Path(sketch["variants"][req.variant - 1]["files"]["project"]).name.replace(".project.json", ".layout.json")
    if not layout.is_file():
        raise HTTPException(status_code=409, detail={"pl": "Ten szkic zrobiła starsza wersja i nie da się go poprawiać. Zrób go jeszcze raz.", "en": "This sketch was made by an older version and cannot be corrected. Make it again."})
    try:
        edits = [SketchEdit.model_validate(e) for e in req.edits]
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=[{"field": ".".join(map(str, e["loc"])), "problem": e["msg"]} for e in exc.errors(include_url=False)]) from exc
    origin = {"edited_from": {"id": ident, "variant": req.variant}, "edits": [e.model_dump(mode="json", exclude_defaults=True) for e in edits]}
    out = _make_sketch(SketchTask.model_validate(sketch["task"]), edited=(json.loads(layout.read_text(encoding="utf-8")), edits, origin))
    if req.show:
        out["shown"] = _show_sketch(out["id"], 1, None)["shown"]
    return out


@app.post("/api/sketch/beside", tags=["Szkic z sił"])
def api_sketch_beside() -> Dict[str, Any]:
    """Szkic z sił dla tych samych podpór i obciążeń co bryła w oknie, i różnice. Dla brył zrobionych bez szkicu."""
    from biotopo.engine.force_sketch import SketchTask, differences, task_from_spec

    with STATE_LOCK:
        spec, mesh = STATE["current_spec"].model_copy(deep=True), STATE.get("latest_mesh")
        known = STATE.get("shown_sketch")
        fc = (STATE.get("solver_meta") or {}).get("final_check")
    if mesh is None or spec.external_body is None:
        raise HTTPException(status_code=409, detail={"pl": "W oknie nie ma bryły z zewnątrz.", "en": "The window holds no body from outside."})
    if isinstance(known, dict) and known.get("body_id") == spec.external_body.body_id:
        return {"status": "is_a_sketch", "sketch_id": known["id"], "variant": known["variant"]}
    try:
        raw = task_from_spec(spec, mesh)
        if raw is None:
            return {"status": "not_possible", "pl": "Z tych podpór i obciążeń nie da się ułożyć zadania dla szkicu.", "en": "No sketch task can be made from these supports and loads."}
        out = _make_sketch(SketchTask.model_validate({**raw, "variants": 2}), quick=True)
    except HTTPException as exc:
        return {"status": "not_possible", **(exc.detail if isinstance(exc.detail, dict) else {"pl": str(exc.detail), "en": str(exc.detail)})}
    except ValidationError as exc:
        return {"status": "not_possible", "pl": f"Szkic odrzucił to zadanie: {exc.errors(include_url=False)[0]['msg']}", "en": f"The sketch refused this task: {exc.errors(include_url=False)[0]['msg']}"}
    return {"status": "ok", "sketch_id": out["id"], "picture_url": out["picture_url"], "picture_path": out["picture_path"], "variants": [{k: v[k] for k in ("name", "idea", "line", "mass_kg", "volume_mm3")} for v in out["variants"]],
            **differences(mesh, spec, out, fc)}


@app.get("/api/sketch/{ident}", tags=["Szkic z sił"])
def api_sketch_get(ident: str) -> Dict[str, Any]:
    folder = _sketch_dir(ident)
    sketch = json.loads((folder / "sketch.json").read_text(encoding="utf-8"))
    for v in sketch["variants"]:
        if "corner" not in v:                                        # made before the program looked at a person on the corner of a seat
            _look_at_corner(folder, sketch["task"], v)
    return sketch


@app.get("/api/sketch/{ident}/{name}", tags=["Szkic z sił"])
def api_sketch_file(ident: str, name: str) -> FileResponse:
    """Obraz (`szkic.png`), bryła (`1-tree.stl`), projekt albo opis kontroli wariantu."""
    path = _sketch_dir(ident) / Path(name).name
    if path.suffix not in (".png", ".stl", ".json") or not path.is_file():
        raise HTTPException(status_code=404, detail={"pl": "Nie ma takiego pliku.", "en": "There is no such file."})
    return FileResponse(path)


class SplitCheckStep(BaseModel):
    model_config = {"extra": "forbid"}
    part: Optional[Union[int, str]] = None
    parts: Optional[List[Union[int, str]]] = None
    onto: Optional[List[Union[int, str]]] = Field(default=None, description="Do czego dokładamy; bez tego: do wszystkiego, co już stoi")
    direction: Tuple[float, float, float] = Field(description="Kierunek ostatniego, prostego ruchu części, w osiach modelu")
    twist: Optional[Dict[str, Any]] = Field(default=None, description="Obrót po wsunięciu: axis, axis_point_mm, angle_deg (reguła prawej ręki)")
    motion: Optional[Dict[str, Any]] = Field(default=None, description="Ruch po śrubie albo po łuku: kind (screw | arc), axis (oś, wzdłuż której część WYCHODZI), axis_point_mm, lead_mm (śruba) albo radius_mm (łuk), travel_mm, reach_mm, seat_mm")

    @model_validator(mode="after")
    def _one(self) -> "SplitCheckStep":
        if (self.part is None) == (not self.parts):
            raise ValueError("Podaj part albo parts. / Give part or parts.")
        return self


class SplitCheckSeam(BaseModel):
    model_config = {"extra": "forbid"}
    parts: Tuple[Union[int, str], Union[int, str]]
    joint: str = Field(default="", max_length=80)
    why: str = Field(default="", max_length=300)


class SplitCheckSetup(BaseModel):
    """Parts divided outside the program. They must lie where they belong in the model."""

    model_config = {"extra": "forbid"}
    units: Literal["mm", "cm", "m", "in"] = "mm"
    up_axis: Literal["z", "y"] = "z"
    clearance_mm: float = Field(default=0.2, ge=0.0, le=2.0, description="Luz, z jakim zrobiono szwy; program zmierzy prawdziwy")
    bed_mm: Optional[Tuple[float, float, float]] = Field(default=None, description="Stół; domyślnie z projektu")
    names: Optional[List[str]] = Field(default=None, description="Nazwy części w kolejności plików")
    assembly: Optional[List[SplitCheckStep]] = Field(default=None, description="Kolejność i kierunki składania; bez tego program szuka ich sam")
    seams: Optional[List[SplitCheckSeam]] = Field(default=None, max_length=400, description="Opis szwów do pokazania: [{parts: [a, b], joint, why}]")
    made_by: str = Field(default="agent", max_length=80)


@app.post("/api/split/check", tags=["Rurociąg 4-Etapowy"])
def api_split_check(
    request: str = Form(default="{}", description="JSON SplitCheckSetup"),
    files: List[UploadFile] = File(..., description="Części: po jednym pliku STL, OBJ, GLB lub 3MF na część albo jeden plik ze wszystkimi częściami"),
) -> Dict[str, Any]:
    """Podział zrobiony poza programem (własny kod agenta, inny program) sprawdzony tą samą kontrolą, co podziały BioTopu, i pokazany w oknie.

    Porównanie z modelem otwartym w programie: szczelność, nachodzenie, luz, objętość, stół i składanie. Program niczego nie poprawia.
    """
    from biotopo.engine.external_body import MAX_BYTES, BodyError, load_body, split_solids

    try:
        setup = SplitCheckSetup.model_validate_json(request or "{}")
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=[{"field": ".".join(map(str, e["loc"])), "problem": e["msg"]} for e in exc.errors(include_url=False)]) from exc
    if len(files) > 120:
        raise HTTPException(status_code=422, detail={"pl": "Najwyżej 120 części naraz.", "en": "At most 120 parts at a time."})
    meshes, names, total = [], [], 0
    try:
        for f in files:
            data = f.file.read(MAX_BYTES + 1)
            total += len(data)
            if total > MAX_BYTES:
                raise BodyError("Pliki są za duże (razem ponad 150 MB).", "The files are too large (over 150 MB together).")
            meshes.append(load_body(data, f.filename or "part.stl", setup.units, 1.0, setup.up_axis)[0])
            names.append(Path(f.filename or "part").stem)
        if len(meshes) == 1:                                          # one file with everything: its separate closed bodies are the parts
            meshes = [m for m in split_solids(meshes[0]) if float(m.volume) > 0.0]
            names = [str(i) for i in range(1, len(meshes) + 1)]
        if setup.names is not None:
            if len(setup.names) != len(meshes) or len(set(setup.names)) != len(meshes):
                raise BodyError(f"Podano {len(setup.names)} nazw na {len(meshes)} części; nazwy nie mogą się powtarzać.", f"{len(setup.names)} names for {len(meshes)} parts were given; names must not repeat.")
            names = list(setup.names)
        if len(set(names)) != len(names):
            names = [str(i) for i in range(1, len(meshes) + 1)]
    except BodyError as exc:
        raise HTTPException(status_code=422, detail={"pl": exc.pl, "en": exc.en}) from exc
    with PIPELINE_LOCK:
        with STATE_LOCK:
            spec: BionicSpec = STATE["current_spec"]
            mesh = STATE["latest_mesh"] if STATE["stage_status"].get("mesh") == "ready" else None
        if mesh is None:
            raise HTTPException(status_code=409, detail={"pl": "W programie nie ma gotowej bryły, z którą można porównać części. Wczytaj ją albo zbuduj (etap 3).", "en": "There is no finished body in the program to compare the parts with. Import or build one (stage 3)."})
        try:
            report = check_external_split(mesh, meshes, OUTPUT_DIR, spec.project_name, setup.bed_mm or spec.bionic.printer_bed_mm, setup.clearance_mm, float(getattr(spec.bionic, "nozzle_mm", 0.4) or 0.4), names,
                                          [st.model_dump(exclude_none=True) for st in setup.assembly] if setup.assembly else None, [q.model_dump() for q in setup.seams] if setup.seams else None, setup.made_by)
        except SplitRefused as exc:
            raise HTTPException(status_code=422, detail=exc.detail()) from exc
        _colour_split_parts(spec, mesh, report)
        with STATE_LOCK:
            STATE["split_report"] = report
            _bed_is_settled(STATE.get("print_report"), report)
            STATE["state_version"] += 1
        ok = report["ok"]
        _record_activity(f"🧩 Sprawdzono podział spoza programu: {report['parts_count']} części, {'bez zastrzeżeń' if ok else 'są problemy'}", state="ready" if ok else "error", source="ui",
                         message_en=f"🧩 Checked a split made outside: {report['parts_count']} parts, {'no objections' if ok else 'there are problems'}")
        state = _state_response()
    return {"status": "ok" if ok else "problems", "problems": report["problems"], "remarks": report["remarks"], "assembly_plan": report["assembly_plan"], "parts": report["parts"],
            "verification": report["assembly_verification"], "state": state}


class ViewRequest(BaseModel):
    """What the open window should show. Omitted fields stay as the user left them."""

    model_config = {"extra": "forbid"}
    mode: Optional[Literal["stress", "active_mat", "bone", "wireframe", "xray"]] = Field(default=None, description="stress = colours from the finished-body check, active_mat = material")
    camera: Optional[Literal["iso", "front", "side", "top"]] = None
    direction: Optional[Tuple[float, float, float]] = Field(default=None, description="Instead of camera: from the body towards the viewer, Z up, e.g. [0.6, -1, 0.35]")
    zoom: float = Field(default=1.0, ge=0.3, le=6.0, description="1 = whole body with margin, 2 = twice as close")
    section: Optional[Literal["off", "x", "y", "z"]] = Field(default=None, description="Cut away half of the body across this axis")
    section_at: float = Field(default=0.5, ge=0.0, le=1.0, description="Place of the cut along that axis, 0..1 of the body size")
    split: Optional[bool] = Field(default=None, description="Curtain: shape on the left, stresses on the right")
    scale_figure: Optional[Literal["auto", "off", "human", "hand", "bolt_m6", "ruler"]] = None
    force_lines: Optional[bool] = None
    exploded: Optional[bool] = None
    zones: Optional[bool] = Field(default=None, description="Show markers of supports and loads")
    capture: bool = Field(default=False, description="Ask the open window for a picture of this view: GET /api/view/snapshot?id=...")

    @model_validator(mode="after")
    def _one_direction(self) -> "ViewRequest":
        if self.direction is not None and (self.camera is not None or not 1e-9 < sum(v * v for v in self.direction) < 1e18):
            raise ValueError("Podaj camera albo niezerowy direction, nie oba. / Give camera or a non-zero direction, not both.")
        return self


@app.post("/api/view", tags=["Eksport & CAD"])
def api_set_view(req: ViewRequest) -> Dict[str, Any]:
    """Ustawia widok w otwartym oknie programu: tryb, kamera, przekrój, kurtyna, sylwetka skali, linie sił, rozstrzelenie."""
    want = req.model_dump(exclude_none=True, exclude_unset=True)
    with STATE_LOCK:
        blocked = _unavailable_tools(STATE["current_spec"], STATE.get("solver_meta") or {})
        skipped = [{"field": f, **blocked[t]} for f, t, on in (("mode", "stress", want.get("mode") == "stress"), ("split", "stress", want.get("split")),
                                                               ("force_lines", "wolff", want.get("force_lines")), ("exploded", "explode", want.get("exploded")))
                   if on and t in blocked]
        for s in skipped:
            want.pop(s["field"], None)
        prev = STATE.get("view_request") or {}
        STATE["view_request"] = {"id": int(prev.get("id") or 0) + 1, **want}
        STATE["view_request_body"] = _body_mark() if want.get("capture") else None
        STATE["state_version"] += 1
        return {"status": "ok", "view": STATE["view_request"], "skipped": skipped}


class ViewSnapshot(BaseModel):
    id: int
    image: str = Field(max_length=24_000_000)


@app.post("/api/view/snapshot", tags=["Eksport & CAD"])
def api_store_snapshot(req: ViewSnapshot) -> Dict[str, Any]:
    """Okno programu odsyła tu obraz widoku, o który poprosił agent (`capture`)."""
    from PIL import Image

    prefix = "data:image/png;base64,"
    with STATE_LOCK:
        asked, body = STATE.get("view_request") or {}, _body_mark()
        same = asked.get("capture") and req.id == asked.get("id") and STATE.get("view_request_body") == body
    if not req.image.startswith(prefix) or not same:
        raise HTTPException(status_code=409, detail="Ten obraz nie odpowiada na ostatnią prośbę o widok tej bryły. / This picture does not answer the last request for a view of this body.")
    try:
        raw = base64.b64decode(req.image[len(prefix):], validate=True)
        with Image.open(io.BytesIO(raw), formats=("PNG",)) as im:
            im.verify()
    except Exception as exc:
        raise HTTPException(status_code=422, detail="To nie jest obraz PNG. / This is not a PNG picture.") from exc
    path = RENDERS_DIR / f"screen_view_{req.id}_{uuid.uuid4().hex[:6]}.png"
    path.write_bytes(raw)
    with STATE_LOCK:
        if (STATE.get("view_request") or {}).get("id") != req.id or _body_mark() != body:      # a newer request or another body came meanwhile
            path.unlink(missing_ok=True)
            raise HTTPException(status_code=409, detail="Ten obraz nie odpowiada na ostatnią prośbę o widok tej bryły. / This picture does not answer the last request for a view of this body.")
        STATE["view_snapshot"] = {"id": req.id, "path": str(path), "body": body}
        for old in RENDERS_DIR.glob("screen_view_*.png"):
            if old != path:
                old.unlink(missing_ok=True)
    return {"status": "ok"}


@app.get("/api/view/snapshot", tags=["Eksport & CAD"])
def api_get_snapshot(id: Optional[int] = None) -> FileResponse:
    """Obraz z ekranu programu po `POST /api/view` z `capture = true`; 404, dopóki żadne otwarte okno go nie przysłało."""
    snap = STATE.get("view_snapshot") or {}
    if not snap or (id is not None and snap.get("id") != id) or not Path(snap["path"]).is_file():
        raise HTTPException(status_code=404, detail="Nie ma obrazu tego widoku: czy okno programu jest otwarte? / No picture of this view: is the program window open?")
    return FileResponse(snap["path"], media_type="image/png")


def _body_mark() -> Optional[str]:
    """Fingerprint of the shown body, to bind a check result or a picture to it."""
    from biotopo.engine.external_body import body_id

    mesh = STATE.get("latest_mesh")
    if mesh is None:
        return None
    ext = STATE["current_spec"].external_body
    return ext.body_id if ext is not None else body_id(mesh)


# ---- v1.6: design procedure with gates and the concept card
def _concepts_dir() -> Path:
    return OUTPUT_DIR / "concepts"


def _concept_state() -> Dict[str, Any]:
    """Facts about the shown body that only the program may put into a dossier."""
    with STATE_LOCK:
        spec: BionicSpec = STATE["current_spec"]
        sm, mesh = STATE.get("solver_meta") or {}, STATE.get("latest_mesh")
        if mesh is None or STATE["stage_status"].get("mesh") != "ready":
            return {}
        k = max(1.0, float(spec.loads.model_scale))
        mat = MATERIALS.get(spec.material)
        return {
            "final_check": sm.get("final_check"), "body_mark": _body_mark(), "body_source": _body_source(spec, checked=bool(sm.get("final_check")) and not sm["final_check"].get("error")), "material": spec.material,
            "material_name": mat.name if mat else spec.material, "size_mm": [round(float(v) * k, 1) for v in mesh.extents], "volume_m3": abs(float(mesh.volume)) * k ** 3 * 1e-9,
            "notices": _active_notices(STATE.get("last_validation"), sm), "program_version": __version__,
        }


_CONCEPT_LOCK = threading.Lock()                                    # a step reads, changes and writes one dossier


def _concept_call(fn: Any) -> Any:
    from biotopo.ai.concept_process import ConceptError

    try:
        with _CONCEPT_LOCK:
            return fn()
    except ConceptError as exc:
        raise HTTPException(status_code=404 if exc.missing else 422, detail={"pl": exc.pl, "en": exc.en}) from exc


class ConceptStart(BaseModel):
    model_config = {"extra": "forbid"}
    title: Union[str, Dict[str, str]]
    scope: Literal["full", "simple"] = Field(default="full", description="'simple' = a hook, a holder, a small shelf: three steps")
    author: str = Field(default="", max_length=80)


@app.post("/api/concept/start", tags=["Koncepcja"])
def api_concept_start(req: ConceptStart) -> Dict[str, Any]:
    """Zaczyna procedurę: siły → formy → wybór → rozwinięcie → kontrola → karta. Dla prostych rzeczy trzy kroki."""
    from biotopo.ai import concept_process as cp

    d = _concept_call(lambda: cp.start(_concepts_dir(), req.title, req.scope, req.author))
    return {"procedure": {"pl": process_text("pl", req.scope), "en": process_text("en", req.scope)}, **cp.status(d)}


@app.get("/api/concept/{concept_id}", tags=["Koncepcja"])
def api_concept_status(concept_id: str) -> Dict[str, Any]:
    from biotopo.ai import concept_process as cp

    d = _concept_call(lambda: cp.load(_concepts_dir(), concept_id))
    return {**cp.status(d), "dossier": {k: v for k, v in d.items() if k != "files"}, "files": sorted(d["files"])}


@app.post("/api/concept/{concept_id}/step", tags=["Koncepcja"])
def api_concept_step(
    concept_id: str,
    step: str = Form(..., description="forces | variants | choice | development | check | card"),
    data: str = Form(default="{}", description="JSON kroku; schemat w polu next.send poprzedniej odpowiedzi"),
    skip: str = Form(default="", description="Powód jawnego pominięcia kroku (tekst albo JSON {pl, en}); trafia na kartę"),
    files: List[UploadFile] = File(default=[], description="Obrazy, do których odwołują się dane kroku (po nazwie pliku)"),
) -> Dict[str, Any]:
    """Przechodzi jedną bramkę. Odpowiedź mówi, czego brakuje, albo co dalej. Po kroku `card` powstaje karta koncepcji."""
    from biotopo.ai import concept_process as cp

    def run() -> Dict[str, Any]:
        d = cp.load(_concepts_dir(), concept_id)
        try:
            body = json.loads(data or "{}")
            why = None if not skip.strip() else (json.loads(skip) if skip.lstrip().startswith("{") else skip)
        except json.JSONDecodeError as exc:
            raise cp.ConceptError(f"Niepoprawny JSON: {exc}", f"Invalid JSON: {exc}") from exc
        if len(files) > 12:
            raise cp.ConceptError("Najwyżej 12 obrazów naraz.", "At most 12 pictures at a time.")
        for f in files:
            cp.add_image(_concepts_dir(), d, Path(f.filename or "obraz").name, f.file.read(cp.MAX_IMAGE_BYTES + 1))
        if files:
            cp.save(_concepts_dir(), d)
        problems = cp.submit(_concepts_dir(), d, step, body, _concept_state(), why)
        if not problems and step == "check" and not why:
            try:                                                     # the card shows what was checked, whatever pictures the agent sends
                shot = _ensure_preview_render(include_zones=False, tag="concept", view="iso", width=1200, height=800, show_axes=False)
                d["steps"]["check"]["proof"]["picture"] = cp.add_image(_concepts_dir(), d, "sprawdzona-bryla.png", Path(shot["preview_path"]).read_bytes(), origin="render")["file"]
                cp.save(_concepts_dir(), d)
            except Exception as exc:
                logger.warning("The checked body was not drawn for the concept card: %s", exc)
        res = {"passed": not problems, "problems": problems, **cp.status(d)}
        if step in ("check", "card") and (seen := cp.checked(d)):
            res["checked"] = seen
        if not problems and step == "card":
            res["card"] = _write_concept_card(d)
        return res

    return _concept_call(run)


def _write_concept_card(d: Dict[str, Any]) -> Dict[str, Any]:
    """Picture order: the one named by the agent, the last view from the BioTop screen, a render made here."""
    from biotopo.ai import concept_card, concept_process as cp

    name = d["steps"]["card"]["data"]["image"]
    image = d["files"].get(name) if name else None
    checked = (d["steps"].get("check") or {}).get("proof", {}).get("body")
    snap = STATE.get("view_snapshot") or {}
    if image is None and checked and snap.get("body") == checked and Path(snap["path"]).is_file():
        image = cp.add_image(_concepts_dir(), d, "widok-z-ekranu.png", Path(snap["path"]).read_bytes(), origin="screen")
    if image is None and checked and checked == _body_mark():
        shot = _ensure_preview_render(include_zones=False, tag="concept", view="iso", width=1600, height=900, show_axes=False)
        image = cp.add_image(_concepts_dir(), d, "render.png", Path(shot["preview_path"]).read_bytes(), origin="render")
    cp.save(_concepts_dir(), d)
    page, js, data = concept_card.write_card(_concepts_dir(), d, image)
    _record_activity(f"📄 Karta koncepcji gotowa: {data['title'].get('pl') or data['title'].get('en')}", state="ready", source="ui",
                     message_en=f"📄 Concept card ready: {data['title'].get('en') or data['title'].get('pl')}")
    base = f"/api/concept/{d['id']}/card"
    with STATE_LOCK:
        STATE["concept_card"] = {"concept_id": d["id"], "title": data["title"], "url": base, "body": checked}
        STATE["state_version"] += 1
    return {"url": base, "json_url": f"{base}?format=json", "html_path": str(page), "json_path": str(js), "missing_translations": data["missing_translations"],
            "remarks": data["remarks"], "skipped_steps": data["skipped_steps"]}


@app.get("/api/concept/{concept_id}/card", tags=["Koncepcja"])
def api_concept_card(concept_id: str, format: Literal["html", "json"] = "html", download: bool = False) -> FileResponse:
    """Karta koncepcji: jeden plik HTML (PL i EN) albo te same dane w JSON."""
    from biotopo.ai import concept_process as cp

    folder = _concept_call(lambda: cp.concept_dir(_concepts_dir(), concept_id))
    f = folder / f"karta-koncepcji.{format}"
    if not f.is_file():
        raise HTTPException(status_code=404, detail="Karta jeszcze nie powstała: przejdź kroki procedury. / There is no card yet: go through the steps of the procedure.")
    kw = {"filename": f"{concept_id}.{format}"} if download else {}
    return FileResponse(f, media_type="text/html; charset=utf-8" if format == "html" else "application/json", **kw)


@app.get("/api/body/schema", tags=["Rurociąg 4-Etapowy"])
def api_body_schema() -> Dict[str, Any]:
    """Schemat pola `request` dla `POST /api/body/import` i lista materiałów."""
    from biotopo.engine.body_setup import BodySetup
    from biotopo.engine.external_body import FORMATS, MAX_BYTES, MAX_FACES

    return {"formats": list(FORMATS), "max_bytes": MAX_BYTES, "max_faces": MAX_FACES, "schema": BodySetup.model_json_schema(),
            "materials": {k: m.name for k, m in MATERIALS.items()}}


def _prune_bodies(keep: str, max_keep: int = 20) -> None:
    """Delete the oldest stored bodies that no saved project uses."""
    files = sorted((p for p in _bodies_dir().glob("*.npz") if not p.name.endswith(".check.npz")), key=lambda p: p.stat().st_mtime, reverse=True)
    if len(files) <= max_keep:
        return
    used = set()
    for q in PROJECTS_DIR.glob("*.biotop.json"):
        used.update(re.findall(r'"(?:body_id|parts_id)"\s*:\s*"([0-9a-f]{64})"', q.read_text(encoding="utf-8", errors="ignore")))
    for p in files[max_keep:]:
        if p.stem != keep and p.stem not in used and p.stem not in str(STATE["current_spec"].external_body):
            p.unlink(missing_ok=True)
            p.with_suffix(".info.json").unlink(missing_ok=True)
            for c in _bodies_dir().glob(f"{p.stem}.*.check.npz"):
                c.unlink(missing_ok=True)


class PrecastSplitRequest(BaseModel):
    config: Optional[Dict[str, Any]] = None
    seam_positions_m: Optional[List[float]] = None
    export_mockup: bool = False
    mockup_scale: float = Field(default=75.0, ge=5.0, le=500.0)


@app.post("/api/precast/split", tags=["Rurociąg 4-Etapowy"])
def api_precast_split(req: Optional[PrecastSplitRequest] = None) -> Dict[str, Any]:
    """Run architectural bionic precast segmentation (`bionic_precast`) on the current mesh."""
    if os.environ.get("BIOTOPO_EXPERIMENTAL_PRECAST", "").strip().lower() not in ("1", "true", "yes", "on"):
        raise HTTPException(
            status_code=403,
            detail="Funkcja eksperymentalna precast jest wyłączona. Ustaw BIOTOPO_EXPERIMENTAL_PRECAST=1, aby włączyć /api/precast/split.",
        )
    from biotopo.engine.precast_splitter import (
        PrecastSplitConfig,
        export_precast_k1_mockup,
        propose_precast_variants,
        split_bionic_precast,
    )

    req = req or PrecastSplitRequest()
    with PIPELINE_LOCK:
        with STATE_LOCK:
            mesh = STATE.get("latest_mesh")
            spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
        if mesh is None:
            raise HTTPException(status_code=409, detail="Brak gotowej siatki — uruchom Etap 3.")
        raw_cfg = req.config if req.config is not None else (spec.precast.model_dump(exclude_defaults=True) if spec.precast else None)
        try:
            cfg = PrecastSplitConfig.from_any(raw_cfg)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        scale_val = float(getattr(spec.loads, "model_scale", 1.0) or 1.0)
        mesh_real = mesh
        if scale_val > 1.0:
            mesh_real = mesh.copy()
            mesh_real.apply_scale(scale_val)
        out_dir = OUTPUT_DIR / "bionic_precast"
        try:
            variants = propose_precast_variants(mesh_real, cfg)
            res = split_bionic_precast(
                mesh_real,
                config=cfg,
                seam_positions_m=req.seam_positions_m,
                output_dir=out_dir,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        with STATE_LOCK:
            STATE["precast_notices"] = {"notices": res["notices"], "mesh_id": id(mesh)}
            STATE["state_version"] += 1
        mockup = None
        if req.export_mockup:
            mockup = export_precast_k1_mockup(res, out_dir / "mockup_k1", scale=req.mockup_scale)
    return {
        "status": "ok",
        "experimental": True,
        "experimental_flag_env": "BIOTOPO_EXPERIMENTAL_PRECAST",
        "forms_needed": res["forms_needed"],
        "concrete_monolith_m3": res["concrete_monolith_m3"],
        "concrete_total_m3": res["concrete_total_m3"],
        "variants": variants,
        "manifest": res["manifest"],
        "warnings": res["warnings"],
        "notices": res["notices"],
        "mockup": mockup,
    }


class CoatingAuditRequest(BaseModel):
    process: Literal["electroplating", "dip_coating", "spray_skin"] = "electroplating"
    params: Optional[Dict[str, Any]] = None
    use_state_mesh: bool = True


class CoatingApplyRequest(BaseModel):
    modifier: Literal["round_sharp_nodes", "add_cathode_ear", "geodesic_backing"]
    params: Optional[Dict[str, Any]] = None


@app.post("/api/coating/audit", tags=["Powłoki & Coated-Skeleton (D10)"])
def api_coating_audit(req: CoatingAuditRequest) -> Dict[str, Any]:
    """Uruchamia audyt powłokowy D10 (`electroplating`, `dip_coating`, `spray_skin`) na bieżącej siatce."""
    from biotopo.engine.coated_skeleton import run_coating_audit

    with PIPELINE_LOCK:
        with STATE_LOCK:
            spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
            mesh = STATE.get("latest_mesh")
        if mesh is None:
            raise HTTPException(status_code=409, detail="Brak gotowej siatki — uruchom Etap 3.")

        merged: Dict[str, Any] = {}
        coat_cfg = getattr(spec.bionic, "coating", None)
        if coat_cfg is not None:
            merged["material"] = coat_cfg.material
            merged["t_nom_mm"] = float(coat_cfg.t_nom_mm)
            merged["hang_dir"] = list(coat_cfg.hang_dir)
            if req.process == "electroplating":
                merged.update(coat_cfg.electroplating.model_dump())
            elif req.process == "dip_coating":
                merged.update(coat_cfg.dip.model_dump())
            elif req.process == "spray_skin":
                sp = coat_cfg.spray.model_dump()
                merged.update(sp)
        if req.params:
            merged.update(req.params)

        if req.process == "dip_coating":
            raw_zones = merged.get("membrane_zones")
            if raw_zones is None or (isinstance(raw_zones, list) and all(isinstance(x, str) for x in raw_zones)):
                resolved = _resolve_membrane_zones(spec, raw_zones if isinstance(raw_zones, list) else None)
                if resolved is not None:
                    merged["membrane_zones"] = resolved
                else:
                    merged.pop("membrane_zones", None)

        cap_cells = get_compute_profile().max_coating_cells
        if cap_cells is not None:
            req_cells = merged.get("max_cells")
            merged["max_cells"] = int(min(int(req_cells), cap_cells)) if req_cells else int(cap_cells)

        try:
            result = run_coating_audit(mesh, req.process, params=merged, spec=spec)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        meshes_urls: Dict[str, str] = {}
        raw_meshes = result.get("meshes") or {}
        if isinstance(raw_meshes, dict):
            ts = f"{time.monotonic():.2f}"
            for mname in ("combined_mesh", "membrane_mesh", "backing_mesh", "part"):
                mobj = raw_meshes.get(mname)
                if mobj is not None and hasattr(mobj, "export") and len(getattr(mobj, "faces", ())) > 0:
                    out_file = OUTPUT_DIR / f"coating_{mname}.stl"
                    try:
                        mobj.export(str(out_file))
                        meshes_urls[mname] = f"/outputs/coating_{mname}.stl?t={ts}"
                    except Exception:
                        pass

        with STATE_LOCK:
            STATE["latest_coating_for_fem"] = result.get("coating_for_final_check")
            sm = dict(STATE.get("solver_meta") or {})
            sm["coating_audit"] = {
                "process": result.get("process"),
                "ok": result.get("ok"),
                "resolution_ok": result.get("resolution_ok"),
                "warnings": list(result.get("warnings") or []),
                "grid": result.get("grid"),
                "meshes_urls": meshes_urls,
                "windows_reliability": (result.get("checks") or {}).get("windows_reliability"),
                "time_s": result.get("time_s"),
            }
            STATE["solver_meta"] = sm
            STATE["state_version"] += 1

        return {
            "status": "ok",
            "process": result.get("process"),
            "ok": result.get("ok"),
            "resolution_ok": result.get("resolution_ok"),
            "checks": _encode_numpy_b64(result.get("checks") or {}),
            "warnings": list(result.get("warnings") or []),
            "not_modelled": list(result.get("not_modelled") or []),
            "grid": _encode_numpy_b64(result.get("grid") or {}),
            "maps": _encode_numpy_b64(result.get("maps") or {"vertex": {}, "face": {}}),
            "meshes_urls": meshes_urls,
            "time_s": result.get("time_s"),
        }


@app.post("/api/coating/apply", tags=["Powłoki & Coated-Skeleton (D10)"])
def api_coating_apply(req: CoatingApplyRequest) -> Dict[str, Any]:
    """Stosuje modyfikator geometrii D10 (`round_sharp_nodes`, `add_cathode_ear`, `geodesic_backing`) i podmienia siatkę stanu."""
    from biotopo.engine.coated_skeleton import add_cathode_ear, geodesic_backing, round_sharp_nodes

    params = dict(req.params or {})
    with PIPELINE_LOCK:
        with STATE_LOCK:
            spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
            mesh = STATE.get("latest_mesh")
        if mesh is None:
            raise HTTPException(status_code=409, detail="Brak gotowej siatki — uruchom Etap 3.")
        if spec.external_body is not None:
            raise HTTPException(status_code=409, detail="Program nie zmienia bryły od agenta. Zmień ją u źródła i wczytaj ponownie. / The program does not change an agent's body. Change it at the source and import it again.")

        try:
            if req.modifier == "round_sharp_nodes":
                res = round_sharp_nodes(
                    mesh,
                    r_min_mm=float(params.get("r_min_mm", 1.5)),
                    h_mm=float(params["h_mm"]) if params.get("h_mm") is not None else None,
                    protect_thin=bool(params.get("protect_thin", True)),
                )
                new_mesh = res.get("mesh")
            elif req.modifier == "add_cathode_ear":
                res = add_cathode_ear(
                    mesh,
                    hang_dir=params.get("hang_dir", (0.0, 0.0, 1.0)),
                    ring_r_mm=float(params.get("ring_r_mm", 6.0)),
                    wire_r_mm=float(params.get("wire_r_mm", 1.5)),
                )
                new_mesh = res.get("mesh")
            else:
                res = geodesic_backing(
                    mesh,
                    ribs=params.get("ribs"),
                    envelope_r_mm=float(params.get("envelope_r_mm", 10.0)),
                    pitch_mm=float(params.get("pitch_mm", 15.0)),
                    strut_r_mm=float(params.get("strut_r_mm", 1.2)),
                    spec=spec,
                )
                new_mesh = res.get("combined_mesh") or res.get("backing_mesh")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        if new_mesh is None or len(getattr(new_mesh, "faces", ())) == 0:
            raise HTTPException(status_code=422, detail="Modyfikator powłoki nie zwrócił poprawnej siatki.")

        stl_path = OUTPUT_DIR / "latest_bionic.stl"
        stl_path.parent.mkdir(parents=True, exist_ok=True)
        new_mesh.export(str(stl_path))
        ts = f"{time.monotonic():.2f}_{id(new_mesh)}"
        with STATE_LOCK:
            STATE["latest_mesh"] = new_mesh
            STATE["latest_coating_for_fem"] = None
            if _has_verdict(STATE.get("solver_meta")):
                _say_check_is_old(("zmieniono kształt bryły", "the shape of the body has changed"))
                _drop_check_locked()
            STATE["split_report"] = None                                     # cut from the body before the change
            STATE["stl_url"] = f"/outputs/latest_bionic.stl?t={ts}"
            STATE["state_version"] += 1
            ver = STATE["state_version"]

        payload = {k: _encode_numpy_b64(v) for k, v in res.items() if k != "mesh"}
        payload["status"] = "ok"
        payload["modifier"] = req.modifier
        payload["stl_url"] = f"/outputs/latest_bionic.stl?t={ts}"
        payload["state_version"] = ver
        return payload


@app.exception_handler(PipelineCancelledError)
async def _on_pipeline_cancelled(_request: Request, exc: PipelineCancelledError) -> JSONResponse:
    """A stage started on its own (not by /api/pipeline/run) and cancelled by the user: not a server error."""
    _record_activity("⛔ Przerwano obliczenia", state="cancelled", source="pipeline", message_en="⛔ Computation cancelled")
    return JSONResponse(status_code=499, content={"status": "cancelled", "detail": str(exc)})


@app.exception_handler(NotWithoutAI)
async def _not_without_ai_handler(request: Request, exc: NotWithoutAI) -> JSONResponse:
    """Nobody designed anything: the body and the project stay, and the answer says what to do."""
    with STATE_LOCK:
        STATE["generation_stages"] = _default_generation_stages()
    return JSONResponse(status_code=422, content={"detail": {"code": "needs_ai", "pl": exc.pl, "en": exc.en}})


@app.exception_handler(ForceFormError)
async def _on_form_without_basis(_request: Request, exc: ForceFormError) -> JSONResponse:
    """The project has no supports, forces or room for a form from forces: say what is missing."""
    return JSONResponse(status_code=422, content={"status": "error", "detail": str(exc)})


@app.post("/api/pipeline/cancel", tags=["Automatyzacja & Batch"])
def api_pipeline_cancel() -> Dict[str, Any]:
    """Przerywa trwające obliczenia: etapy, `/api/pipeline/run`, szkic z sił i kontrolę gotowej bryły (gotowe naprężenia i ugięcia zostają)."""
    with CHECK_LOCK:                                                 # first the mark, then the event: a check that starts just now sees one of them
        if CHECK_PROGRESS.get("state") == "waiting":
            CHECK_DROPPED.add(CHECK_PROGRESS["id"])
    STATE["ai_dropped_at"] = time.monotonic()
    PIPELINE_CANCEL_EVENT.set()
    with ROUNDS_LOCK:
        if ROUNDS_NOW.get("state") == "running":
            ROUNDS_CANCEL.set()
    SKETCH_CANCEL_EVENT.set()
    with PIPELINE_JOB_LOCK:
        active_id = PIPELINE_ACTIVE_JOB_ID
    _record_activity("⛔ Zgłoszono przerwanie obliczeń", state="cancelled", source="pipeline", message_en="⛔ Cancellation requested")
    return {"status": "cancel_requested", "job_id": active_id}


@app.post("/api/pipeline/run", tags=["Automatyzacja & Batch"])
def api_pipeline_run(req: PipelineRunRequest) -> Any:
    """Jednoetapowe uruchomienie pełnego lub częściowego potoku BIOTOP dla programów zewnętrznych."""
    global PIPELINE_ACTIVE_JOB_ID
    _validate_scale_and_printer(req.target_size_mm, req.uniform_scale, req.printer_profile)
    job_id = uuid.uuid4().hex[:12]
    with PIPELINE_LOCK:
        PIPELINE_CANCEL_EVENT.clear()
        with PIPELINE_JOB_LOCK:
            PIPELINE_ACTIVE_JOB_ID = job_id
        back = _former_body_back()
        back.__enter__()
        stopped: Optional[BaseException] = None
        try:
            ai_warn: Optional[str] = None
            if req.spec is not None:
                base_spec = req.spec.model_copy(deep=True)
                resolved_label = req.provider_label or "External API (BionicSpec)"
                reset_needed = bool(req.force_rebuild)
            elif req.preset_id is not None:
                if req.preset_id not in PRESETS:
                    raise HTTPException(status_code=404, detail=f"Nieznany preset: {req.preset_id}")
                base_spec = PRESETS[req.preset_id].model_copy(deep=True)
                resolved_label = req.provider_label or f"preset:{req.preset_id}"
                reset_needed = bool(req.force_rebuild)
            elif req.prompt is not None and req.prompt.strip():
                with STATE_LOCK:
                    cur_spec = STATE["current_spec"] if req.refine else None
                ref_paths = _resolve_refs_http(req.reference_ids)
                base_spec, used_provider, ai_warn = ai_router.generate_spec(
                    req.prompt,
                    provider=req.provider,
                    current_spec=cur_spec,
                    model_name=req.model_name,
                    refine=req.refine,
                    effort=req.effort,
                    image_paths=ref_paths,
                    design_preferences=req.design_preferences,
                )
                resolved_label = req.provider_label or used_provider
                reset_needed = not req.refine
            else:
                with STATE_LOCK:
                    base_spec = STATE["current_spec"].model_copy(deep=True)
                resolved_label = req.provider_label
                reset_needed = False

            _check_pipeline_cancel()
            if req.patch is not None:
                base_spec = _apply_spec_patch_dict(base_spec.model_dump(), req.patch)
            if req.preset_id is not None and req.spec is None:
                _settle_check(base_spec, own_choice=True)
            elif req.spec is not None or req.patch is not None or (req.prompt or "").strip():
                _settle_check(base_spec, by_ai=True)

            if req.target_size_mm is not None or req.uniform_scale is not None:
                base_spec = rescale_spec_geometry(
                    base_spec,
                    target_size_mm=req.target_size_mm,
                    uniform_factor=req.uniform_scale,
                    preserve_bolt_holes=req.preserve_bolt_holes,
                )

            if req.printer_profile:
                prof = get_printer_profile(req.printer_profile, WORKSPACE_DIR / "workspace")
                base_spec.bionic.printer_profile = req.printer_profile
                if prof is not None:
                    base_spec.bionic.printer_bed_mm = tuple(prof["bed_mm"])  # type: ignore[assignment]

            val = validate_bionic_spec(base_spec)
            val["formatted"] = format_validation_feedback(val)
            invalid_spec = not bool(val.get("ok", True))
            if invalid_spec and req.strict:
                raise HTTPException(status_code=422, detail={"message": "Specyfikacja nie przeszła walidacji (strict).", "validation": val})
            if invalid_spec:
                first_err = "; ".join(str(e) for e in (val.get("errors") or [])[:2])
                ai_warn = (
                    f"⚠️ Wynik ze specyfikacji z błędami walidacji — nie traktuj liczb jako wiarygodnych. {first_err}"
                    + (f" | {ai_warn}" if ai_warn else "")
                )

            _check_pipeline_cancel()
            stage = max(1, min(4, int(req.stop_at_stage)))
            _run_stage1_layout(base_spec, provider_label=resolved_label, ai_warning=ai_warn, force_reset=reset_needed,
                               same_project=bool(req.refine or req.patch is not None and req.spec is None and req.preset_id is None) or (not (req.prompt or "").strip() and req.preset_id is None and _named_alike(base_spec)))
            _check_pipeline_cancel()
            if stage >= 2:
                with STATE_LOCK:
                    need_fem = (
                        bool(req.force_rebuild)
                        or STATE["stage_status"].get("fem") != "ready"
                        or STATE.get("cached_fem") is None
                    )
                if need_fem:
                    with _doing("forces", "Liczę, którędy idą siły", "Finding the way of the forces"):
                        _run_stage2_fem()
                _check_pipeline_cancel()
            if stage >= 3:
                with STATE_LOCK:
                    need_mesh_s3, _ = _mesh_needs_rebuild_locked()
                if need_mesh_s3 or bool(req.force_rebuild):
                    with _doing("form", "Wzdłuż sił narasta bryła", "The body grows along the forces"):
                        _run_stage3_mesh()
                _check_pipeline_cancel()
            if stage >= 4:
                _run_stage4_print_prep(
                    split_for_bed=req.split_for_bed,
                    add_dowel_pins=req.add_dowel_pins,
                    split_style=req.split_style,
                    seam_clearance_mm=req.seam_clearance_mm,
                    stress_guided=req.stress_guided,
                    split_mode=req.split_mode,
                    mix_styles=req.mix_styles,
                    allow_substitute=req.allow_substitute,
                    seam_look=req.seam_look,
                    bone_core=req.bone_core.model_dump(exclude_none=True) if req.bone_core else None,
                )
                _check_pipeline_cancel()

            preview_info: Optional[Dict[str, Any]] = None
            if req.render_preview:
                preview_info = _ensure_preview_render(include_zones=req.include_zones, tag="latest")
                _check_pipeline_cancel()

            exports: Dict[str, Any] = {}
            if req.export_freecad or req.export_blender:
                with STATE_LOCK:
                    need_mesh, stl_path = _mesh_needs_rebuild_locked()
                if need_mesh:
                    _run_stage3_mesh()
                    _check_pipeline_cancel()
                with STATE_LOCK:
                    cur_spec_for_cad = STATE["current_spec"].model_copy(deep=True)
                    stl_path = Path(STATE["solver_meta"]["stl_path"])
                if req.export_freecad:
                    exports["freecad"] = freecad_bridge.build_cad_project(cur_spec_for_cad, stl_path, OUTPUT_DIR)
                if req.export_blender:
                    exports["blender"] = blender_bridge.build_blender_scene(cur_spec_for_cad, stl_path, OUTPUT_DIR)
                _check_pipeline_cancel()

            with STATE_LOCK:
                cur_spec_dl: BionicSpec = STATE["current_spec"].model_copy(deep=True)
            state = _state_response()
            res_flag = _compute_result_flag(invalid_spec, state.get("solver_meta"), cur_spec_dl)
            out: Dict[str, Any] = {
                "status": "ok",
                "job_id": job_id,
                "project_name": state["spec"]["project_name"],
                "state_version": state["state_version"],
                "active_stage": state["active_stage"],
                "stage_status": state["stage_status"],
                "stage_timings": state["stage_timings"],
                "validation": val,
                "result_flag": res_flag,
                "notices": state["notices"],
                "solver_meta": state["solver_meta"],
                "print_report": state["print_report"],
                "bed_fit": state["bed_fit"],
                "split_report": state["split_report"],
                "preview": preview_info,
                "exports": exports,
                "downloads": {
                    "stl": "/api/download/stl",
                    "obj": "/api/download/obj",
                    "ply": "/api/download/ply",
                    "step": "/api/download/step",
                    "step_body": "/api/download/step_body",
                    "blend": "/api/download/blend",
                    "field_npz": "/api/download/field_npz",
                    "wolff_json": "/api/download/wolff_json",
                    "organ_recipe_zip": "/api/download/organ_recipe_zip",
                    "calibration_coupons_stl": "/api/download/calibration_coupons_stl",
                    "split_zip": "/api/download/split_zip" if state["split_report"] else None,
                    "formwork_zip": _formwork_zip_download_url(cur_spec_dl, state["solver_meta"]),
                },
                "spec": state["spec"],
            }
            if req.include_full_state:
                out["state"] = state
            return out
        except PipelineCancelledError as exc:
            stopped = exc
            _record_activity("⛔ Przerwano przebieg pipeline/run", state="cancelled", source="pipeline")
            return JSONResponse(status_code=499, content={"status": "cancelled", "job_id": job_id})
        finally:
            try:
                back.__exit__(type(stopped) if stopped else None, stopped, None)
            except PipelineCancelledError:                           # said by the answer
                pass
            with PIPELINE_JOB_LOCK:
                if PIPELINE_ACTIVE_JOB_ID == job_id:
                    PIPELINE_ACTIVE_JOB_ID = None
            PIPELINE_CANCEL_EVENT.clear()


@app.post("/api/subscription_packet", tags=["AI & Media"])
def api_subscription_packet(req: SubscriptionPacketRequest) -> Dict[str, Any]:
    ref_paths = _resolve_refs_http(req.reference_ids)
    with STATE_LOCK:
        cur_spec = STATE["current_spec"] if req.refine else None
        cur_prev = STATE.get("preview_render_path")
    packet = ai_router.build_subscription_prompt_packet(
        req.prompt,
        current_spec=cur_spec,
        refine=req.refine,
        target_model=req.model_name,
        effort=req.effort,
        max_iterations=req.max_iterations,
        reference_images=ref_paths,
        current_render_path=cur_prev,
        design_preferences=req.design_preferences,
    )
    return {"prompt_packet": packet}


@app.post("/api/ai/upload_reference", tags=["AI & Media"])
async def api_upload_reference(file: UploadFile = File(...)) -> Dict[str, Any]:
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Pusty plik referencyjny.")
    if len(raw_bytes) > 80 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Plik przekracza limit 80 MB.")
    try:
        item = process_uploaded_reference(file.filename or "reference.png", raw_bytes, REFERENCES_DIR)
        return _decorate_reference(item)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Błąd przetwarzania pliku referencyjnego: {exc}") from exc


@app.get("/api/ai/references", tags=["AI & Media"])
def api_list_references() -> Dict[str, Any]:
    if _REQUEST_CLIENT.get() == "antigravity_mcp":
        _record_activity(
            "🖼️ Antigravity sprawdził referencje foto/wideo",
            state="info",
            source="antigravity_mcp",
            set_active=False,
        )
    items = [_decorate_reference(r) for r in list_recent_references(REFERENCES_DIR, limit=20)]
    return {"references": items}


_ALLOWED_ASSISTANT_PROVIDERS = {
    "claude_cli",
    "codex_cli",
    "grok_bridge",
    "ollama_local",
    "grok_api",
    "gemini_api",
    "claude_api",
    "openai_api",
    "antigravity_mcp",
    "gemini_cli",
    "heuristic_assistant",
}


class AssistantMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class AssistantChatRequest(BaseModel):
    messages: List[AssistantMessage] = Field(min_length=1, max_length=40)
    lang: str = Field(default="pl")
    provider: str = Field(default="claude_cli")
    model: Optional[str] = Field(default=None)
    effort: Optional[str] = Field(default="low")
    current_params: Dict[str, Any] = Field(default_factory=dict)
    reference_ids: List[str] = Field(default_factory=list)
    current_diagnostics: Dict[str, Any] = Field(default_factory=dict)
    viewport_snapshot_base64: Optional[str] = None
    user_preferences: Dict[str, Any] = Field(default_factory=dict)
    description: str = Field(default="", max_length=8000, description="The main description on the screen: what the question about forces is about")


class AssistantCommandRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    lang: str = Field(default="pl")
    provider: str = Field(default="heuristic_assistant")
    model: Optional[str] = Field(default=None)
    current_params: Dict[str, Any] = Field(default_factory=dict)
    current_diagnostics: Dict[str, Any] = Field(default_factory=dict)
    viewport_snapshot_base64: Optional[str] = None
    allow_llm_fallback: bool = True
    description: str = Field(default="", max_length=8000, description="The main description on the screen: what the question about forces is about")
    forces: Optional[Dict[str, Any]] = Field(default=None, description="The list of forces on the \"AI decisions\" card, with the changes of the user")


_COPILOT_SNAPSHOT_MAX_BYTES = int(2.5 * 1024 * 1024)
_COPILOT_SNAPSHOT_NAME = "_copilot_viewport_snap.jpg"
_DATA_URL_IMAGE_RE = re.compile(r"^data:image/(?:png|jpe?g|webp);base64,", re.IGNORECASE)


def _assistant_memory_dir() -> Path:
    return WORKSPACE_DIR / "workspace"


def _save_copilot_viewport_snapshot(data_url: Optional[str]) -> Optional[str]:
    """Decode a (<= 2.5 MB) image data URL into REFERENCES_DIR/_copilot_viewport_snap.jpg; None when invalid."""
    if not data_url or not isinstance(data_url, str):
        return None
    raw = data_url.strip()
    m = _DATA_URL_IMAGE_RE.match(raw)
    if not m:
        return None
    b64 = raw[m.end():]
    if not b64 or len(b64) > int(_COPILOT_SNAPSHOT_MAX_BYTES * 4 / 3) + 16:
        return None
    try:
        blob = base64.b64decode(b64, validate=False)
    except Exception:
        return None
    if not blob or len(blob) > _COPILOT_SNAPSHOT_MAX_BYTES:
        return None
    try:
        from PIL import Image

        with Image.open(io.BytesIO(blob)) as im:
            im.load()
            rgb = im.convert("RGB")
            if max(rgb.size) > 1600:
                rgb.thumbnail((1600, 1600))
            REFERENCES_DIR.mkdir(parents=True, exist_ok=True)
            out_path = REFERENCES_DIR / _COPILOT_SNAPSHOT_NAME
            rgb.save(out_path, format="JPEG", quality=85)
            return str(out_path)
    except Exception:
        return None


def _assistant_context_diagnostics(
    diagnostics: Dict[str, Any],
    user_preferences: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return diagnostics (copy) + merged designer memory/user preferences under `designer_memory` (only when non-empty)."""
    out: Dict[str, Any] = dict(diagnostics or {})
    mem = load_designer_memory(_assistant_memory_dir())
    if isinstance(user_preferences, dict) and user_preferences:
        mem.update(sanitize_designer_memory(user_preferences))
    if mem:
        out["designer_memory"] = mem
    return out


@app.get("/api/ai/assistant/providers", tags=["AI & Media"])
def api_assistant_providers() -> Dict[str, Any]:
    return list_assistant_providers(ai_router)


def _assistant_forces(text: str, description: str, provider: str, model: Optional[str], lang: str, shown: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """"Which forces?" asked in MorfoPilot: the list of the "AI decisions" card, the same one when it is already there for this description."""
    with STATE_LOCK:
        seen = {**shown, "items": [q.model_dump(mode="json") for q in clean_forces(shown.get("items"))]} if shown else (STATE.get("last_auto_plan") or {}).get("forces") or {}
        spec = STATE["current_spec"]
        about = description.strip() or (f"{spec.project_name}. {spec.description or ''}".strip() if STATE.get("version_history") else "") or text
    planned = seen if seen.get("items") and seen.get("prompt") == about else plan_forces(about, ai_router, provider, model)
    return {"ok": True, "pending": False, "params": {}, "dropped": [], "questions": [], "ready": bool(planned["items"]), "design_prompt": "", "used": f"forces:{planned.get('by', 'card')}", "warning": None, "actions": [],
            "instant_local": False, **forces_answer(planned, lang)}


@app.post("/api/ai/assistant/chat", tags=["AI & Media"])
def api_assistant_chat(req: AssistantChatRequest) -> Dict[str, Any]:
    prov = (req.provider or "claude_cli").strip()
    if prov not in _ALLOWED_ASSISTANT_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Nieznany dostawca asystenta: {prov}")
    norm_lang = "en" if str(req.lang).lower().startswith("en") else "pl"
    if req.messages[-1].role == "user" and asks_for_forces(req.messages[-1].content):
        return _assistant_forces(req.messages[-1].content, req.description, prov, req.model, norm_lang)
    msgs = [{"role": m.role, "content": m.content} for m in req.messages]

    if prov == "grok_bridge":
        try:
            request_id = submit_grok_turn(msgs, lang=norm_lang, current_params=req.current_params)
            return {"ok": True, "pending": True, "request_id": request_id}
        except Exception as exc:
            return heuristic_turn(
                msgs,
                lang=norm_lang,
                current_params=req.current_params,
                warning=f"Grok Bot niedostępny ({exc}) — użyto trybu offline.",
            )

    try:
        resolved_refs = resolve_reference_paths(list(req.reference_ids or []), REFERENCES_DIR)
    except ValueError:
        resolved_refs = []
    image_paths = [str(p) for p in resolved_refs]
    snap_path = _save_copilot_viewport_snapshot(req.viewport_snapshot_base64)
    if snap_path:
        image_paths = [snap_path] + image_paths

    ctx_diag = _assistant_context_diagnostics(req.current_diagnostics, req.user_preferences)

    try:
        return run_assistant_turn(
            ai_router,
            msgs,
            lang=norm_lang,
            provider=prov,
            model=req.model,
            effort=req.effort,
            current_params=req.current_params,
            image_paths=image_paths,
            current_diagnostics=ctx_diag,
        )
    except Exception as exc:
        return heuristic_turn(
            msgs,
            lang=norm_lang,
            current_params=req.current_params,
            warning=f"Błąd asystenta ({exc}) — użyto trybu offline.",
            current_diagnostics=req.current_diagnostics,
        )


@app.post("/api/ai/assistant/command", tags=["AI & Media"])
def api_assistant_command(req: AssistantCommandRequest) -> Dict[str, Any]:
    """Studio Copilot: instant deterministic local parser first, optional LLM escalation for open-ended requests."""
    prov = (req.provider or "heuristic_assistant").strip()
    if prov not in _ALLOWED_ASSISTANT_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Nieznany dostawca asystenta: {prov}")
    norm_lang = "en" if str(req.lang).lower().startswith("en") else "pl"
    text = req.text.strip()
    if asks_for_forces(text):
        return _assistant_forces(text, req.description, prov if req.allow_llm_fallback else "heuristic_assistant", req.model, norm_lang, req.forces)

    local = parse_local_studio_command(
        text,
        lang=norm_lang,
        current_params=req.current_params,
        current_diagnostics=req.current_diagnostics,
    )
    if local is not None:
        local["instant_local"] = True
        return local

    if not req.allow_llm_fallback:
        return {
            "ok": True,
            "pending": False,
            "reply": (
                "I did not recognise a Studio command. Rephrase it or enable AI fallback."
                if norm_lang == "en"
                else "Nie rozpoznałem polecenia Studio. Sformułuj je inaczej lub włącz fallback AI."
            ),
            "params": {},
            "dropped": [],
            "questions": [],
            "ready": False,
            "design_prompt": "",
            "used": "local_studio_parser:no_match",
            "warning": None,
            "actions": [],
            "instant_local": False,
        }

    chat_req = AssistantChatRequest(
        messages=[AssistantMessage(role="user", content=text)],
        lang=norm_lang,
        provider=prov,
        model=req.model,
        current_params=req.current_params,
        current_diagnostics=req.current_diagnostics,
        viewport_snapshot_base64=req.viewport_snapshot_base64,
    )
    out = api_assistant_chat(chat_req)
    if isinstance(out, dict):
        out.setdefault("actions", [])
        out["instant_local"] = False
    return out


@app.get("/api/ai/assistant/memory", tags=["AI & Media"])
def api_assistant_memory_get() -> Dict[str, Any]:
    return {"ok": True, "memory": load_designer_memory(_assistant_memory_dir())}


@app.post("/api/ai/assistant/memory", tags=["AI & Media"])
def api_assistant_memory_save(payload: Dict[str, Any] = Body(default_factory=dict)) -> Dict[str, Any]:
    data = payload.get("memory") if isinstance(payload.get("memory"), dict) else payload
    try:
        saved = save_designer_memory(_assistant_memory_dir(), data if isinstance(data, dict) else {})
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Nie udało się zapisać pamięci asystenta: {exc}") from exc
    return {"ok": True, "memory": saved}


@app.get("/api/ai/assistant/poll/{request_id}", tags=["AI & Media"])
def api_assistant_poll(request_id: str, lang: str = "pl") -> Dict[str, Any]:
    norm_lang = "en" if str(lang).lower().startswith("en") else "pl"
    try:
        return poll_grok_turn(request_id, lang=norm_lang)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _build_ai_settings_payload(fresh: bool = False) -> Dict[str, Any]:
    """Build sanitized snapshot of subscription CLIs, bridges, and masked .env API keys."""
    ai_router.refresh_binaries()
    status = ai_router.get_status()
    by_id = {p["id"]: p for p in status.get("providers", []) if isinstance(p, dict) and p.get("id")}

    sub_defs = [
        (
            "antigravity_mcp",
            "Antigravity",
            "",
            "Agent Antigravity steruje BioTopem przez MCP, bez opłat za tokeny API. Połączenie widać tu, gdy agent pierwszy raz użyje BioTopu.",
            "The Antigravity agent controls BioTop over MCP, with no per-token API fees. The connection shows here once the agent uses BioTop for the first time.",
        ),
        (
            "claude_cli",
            "Claude Code",
            "claude login",
            "Logowanie kontem Claude Pro/Max przez CLI (`claude -p`).",
            "Uses your Claude Pro/Max subscription via CLI (`claude -p`).",
        ),
        (
            "codex_cli",
            "OpenAI Codex (ChatGPT)",
            "npm i -g @openai/codex && codex login",
            "Logowanie kontem ChatGPT Plus/Pro przez `codex exec` bez klucza API.",
            "Uses your ChatGPT Plus/Pro subscription via `codex exec` without an API key.",
        ),
        (
            "grok_bridge",
            "Grok Bot (SuperGrok)",
            "",
            "Zadania dla SuperGroka przez folder wymiany plików.",
            "Tasks for SuperGrok through a file exchange folder.",
        ),
        (
            "ollama_local",
            "Ollama (offline)",
            "ollama serve",
            "Lokalne modele GPU/CPU bez internetu i bez kosztów.",
            "Local GPU/CPU models offline with zero cost.",
        ),
    ]

    mcp = _get_mcp_status_snapshot()
    badges_en = {
        "CLI aktywne": "CLI ready", "Brak CLI": "Not installed", "Most aktywny": "Bridge active", "Brak mostu": "No bridge",
        "Lokalny GPU": "Local models ready", "Brak modeli": "No models",
    }
    badges_pl = {"Brak CLI": "Nie zainstalowano", "Lokalny GPU": "Modele gotowe"}
    subscription_engines = []
    for pid, title, login_cmd, hint_pl, hint_en in sub_defs:
        p = by_id.get(pid) or {}
        if pid == "grok_bridge" and not p:
            continue
        ready = bool(p.get("available"))
        raw_badge = str(p.get("execution_badge") or ("Aktywne" if ready else "Niedostępne"))
        badge_pl, badge_en = badges_pl.get(raw_badge, raw_badge), badges_en.get(raw_badge, "Ready" if ready else "Unavailable")
        if pid == "antigravity_mcp":  # the inbox always works; "ready" here means that an agent really got through
            ready = bool(mcp["connected"])
            badge_pl, badge_en = ("Połączono", "Connected") if ready else ("Czeka na połączenie", "Waiting for connection")
        subscription_engines.append({
            "id": pid,
            "title": title,
            "available": ready,
            "badge": badge_pl,
            "badge_en": badge_en,
            "binary": p.get("binary") or "",
            "signed_in": ai_router.signed_in(pid, fresh) if ready and pid in ("claude_cli", "codex_cli") and not is_public_demo_enabled() else None,
            "installed": bool(ai_router.agy_bin if pid == "antigravity_mcp" else ai_router.ollama_bin if pid == "ollama_local" else p.get("binary")),
            "login_cmd": "" if ready else login_cmd,
            "action": "connect_agent" if pid == "antigravity_mcp" else "",
            "optional_hidden": pid == "grok_bridge" and not ready,
            "hint_pl": hint_pl,
            "hint_en": hint_en,
        })

    api_keys: Dict[str, Dict[str, Any]] = {}
    for key in ALLOWED_UI_ENV_KEYS:
        raw_val = os.getenv(key, "").strip()
        is_secret = key.endswith("_KEY")
        api_keys[key] = {
            "configured": bool(raw_val),
            "masked": mask_secret_value(raw_val) if is_secret else raw_val,
            "secret": is_secret,
        }

    return {
        "ok": True,
        "subscription_engines": subscription_engines,
        "api_keys": api_keys,
        "env_file_path": str(get_env_file_path(REPO_ROOT)),
        "api_integration": {
            "docs_url": "/docs",
            "llms_txt_url": "/llms.txt",
            "auth_enabled": bool(os.getenv("BIOTOPO_API_KEY", "").strip()),
        },
        "ai_status": status,
        "assistant_providers": list_assistant_providers(ai_router),
    }


@app.get("/api/ai/settings", tags=["AI & Media"])
def api_get_ai_settings(fresh: bool = False) -> Dict[str, Any]:
    """Return status of subscription CLIs, file bridges, API keys (only whether they are there), and REST API endpoints. `fresh`: ask the programs anew whether they are signed in."""
    payload = _build_ai_settings_payload(fresh)
    if is_public_demo_enabled():
        return sanitize_public_payload({**payload, "public_demo": True, "byok_supported": True})
    return payload


@app.post("/api/ai/test_connection", tags=["AI & Media"])
async def api_test_ai_connection(request: Request) -> Dict[str, Any]:
    """Quick connectivity & Vision capability check for a configured AI provider."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    prov = str((body or {}).get("provider") or "claude_cli").strip()
    status = ai_router.get_status()
    info = status.get(prov)
    if not isinstance(info, dict):
        return {
            "ok": False,
            "provider": prov,
            "available": False,
            "supports_vision": False,
            "message": f"Nieznany dostawca AI: {prov}",
        }
    available = bool(info.get("available"))
    supports_vision = bool(info.get("supports_vision", False))
    models = info.get("models") or []
    detail = str(info.get("detail") or info.get("binary") or info.get("endpoint") or "").strip()
    if available:
        msg = f"✅ {prov}: gotowy do pracy"
        if not supports_vision:
            msg += " (⚠️ brak obsługi Vision / obrazów)"
        if models:
            msg += f" · {len(models)} modeli"
    else:
        msg = f"⚠️ {prov}: niedostępny — sprawdź klucz API, instalację CLI lub serwer Ollama."
    return {
        "ok": available,
        "provider": prov,
        "available": available,
        "supports_vision": supports_vision,
        "models_count": len(models),
        "default_model": info.get("default_model"),
        "detail": detail,
        "message": msg,
    }


@app.post("/api/ai/settings", tags=["AI & Media"])
def api_save_ai_settings(payload: Dict[str, Any] = Body(default_factory=dict)) -> Dict[str, Any]:
    """Save whitelisted API keys / bridge dirs to .env and refresh detected engines live."""
    raw_keys = payload.get("keys")
    if not isinstance(raw_keys, dict):
        raise HTTPException(status_code=400, detail="Oczekiwano obiektu `keys` w treści żądania.")

    updates: Dict[str, Optional[str]] = {}
    for k, v in raw_keys.items():
        if k not in ALLOWED_UI_ENV_KEYS:
            raise HTTPException(status_code=400, detail=f"Niedozwolony klucz konfiguracji: {k}")
        if v is None:
            continue
        updates[k] = str(v)

    try:
        env_path = save_env_keys(updates, REPO_ROOT)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Nie udało się zapisać pliku .env: {exc}") from exc

    res = _build_ai_settings_payload()
    res["env_file_path"] = str(env_path)
    return res


# Lists of models: the only questions to these services that cost nothing and still need a good key. The key goes in a header, never in the address.
_KEY_CHECKS: Dict[str, Tuple[str, Callable[[str], Dict[str, str]]]] = {
    "ANTHROPIC_API_KEY": ("https://api.anthropic.com/v1/models", lambda k: {"x-api-key": k, "anthropic-version": "2023-06-01"}),
    "OPENAI_API_KEY": ("https://api.openai.com/v1/models", lambda k: {"Authorization": f"Bearer {k}"}),
    "GEMINI_API_KEY": ("https://generativelanguage.googleapis.com/v1beta/models", lambda k: {"x-goog-api-key": k}),
    "XAI_API_KEY": ("https://api.x.ai/v1/models", lambda k: {"Authorization": f"Bearer {k}"}),
}


def _key_reason(name: str, key: str) -> str:
    """"good", "refused" or "unreachable". Nothing about the key is logged: an error of the network could carry it."""
    url, headers = _KEY_CHECKS[name]
    try:
        code = httpx.get(url, headers=headers(key), timeout=20.0).status_code
    except Exception as exc:
        logger.warning("A key for %s was not checked: %s", name, type(exc).__name__)
        return "unreachable"
    if code in (200, 402, 429):                                      # known, though out of money or asked too often
        return "good"
    return "refused" if code in (400, 401, 403) else "unreachable"


@app.post("/api/ai/connect_key", tags=["AI & Media"])
def api_connect_key(payload: Any = Body(default=None)) -> Dict[str, Any]:
    """Checks a key with its service and keeps it only when it is good. `{name, value, unchecked}`; `unchecked`: keep it although the service could not be reached. The answer never contains the key."""
    data = payload if isinstance(payload, dict) else {}
    name, key = data.get("name"), data.get("value")
    if name not in _KEY_CHECKS:
        raise HTTPException(status_code=400, detail={"pl": "Nie znam takiej usługi.", "en": "This service is not known."})
    key = key.strip() if isinstance(key, str) else ""
    if not re.fullmatch(r"[\x21-\x7e]{8,500}", key):
        return {"ok": False, "reason": "not_a_key"}
    reason = _key_reason(name, key)
    if reason == "refused" or (reason == "unreachable" and data.get("unchecked") is not True):
        return {"ok": False, "reason": reason}
    try:
        save_env_keys({name: key}, REPO_ROOT)
    except OSError as exc:
        logger.warning("A key for %s was not saved: %s", name, type(exc).__name__)
        raise HTTPException(status_code=500, detail={"pl": "Klucz jest dobry, ale nie udało się go zapisać na dysku.", "en": "The key is good, but it could not be saved on the disk."}) from None
    return {"ok": True, "reason": reason, "settings": _build_ai_settings_payload()}


def _coerce_preview_bool(val: Any, field_name: str) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)) and val in (0, 1):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
    raise HTTPException(status_code=400, detail=f"Niepoprawna wartość logiczna dla pola {field_name}: {val!r}")


_PREVIEW_ALLOWED_BODY_KEYS = frozenset(
    {
        "include_zones",
        "view",
        "width",
        "height",
        "azimuth_deg",
        "elevation_deg",
        "show_stress",
        "transparent_bg",
        "show_axes",
        "show_title",
        "annotate_engineering_grid",
        "lang",
    }
)


@app.get("/api/preview_render", tags=["Eksport & CAD"])
@app.post("/api/preview_render", tags=["Eksport & CAD"])
async def api_preview_render(
    request: Request,
    include_zones: bool = True,
    view: str = "sheet",
    width: Optional[int] = None,
    height: Optional[int] = None,
    azimuth_deg: Optional[float] = None,
    elevation_deg: Optional[float] = None,
    show_stress: bool = True,
    transparent_bg: bool = False,
    show_axes: bool = True,
    show_title: bool = False,
    annotate_engineering_grid: bool = False,
    lang: str = "pl",
) -> Dict[str, Any]:
    """`lang`: words on the four-view sheet, "pl" or "en"."""
    unknown_keys: List[str] = []
    if request.method == "POST":
        raw_bytes = await request.body()
        if raw_bytes and raw_bytes.strip():
            try:
                body_data = json.loads(raw_bytes)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Niepoprawny JSON w body /api/preview_render: {exc}") from exc
            if not isinstance(body_data, dict):
                raise HTTPException(status_code=400, detail="Body /api/preview_render musi być obiektem JSON.")
            unknown_keys = [str(k) for k in body_data.keys() if k not in _PREVIEW_ALLOWED_BODY_KEYS]
            try:
                if "include_zones" in body_data and body_data["include_zones"] is not None:
                    include_zones = _coerce_preview_bool(body_data["include_zones"], "include_zones")
                if "view" in body_data and body_data["view"] is not None:
                    view = str(body_data["view"])
                if body_data.get("lang") is not None:
                    lang = str(body_data["lang"])
                if "width" in body_data and body_data["width"] is not None:
                    width = int(body_data["width"])
                if "height" in body_data and body_data["height"] is not None:
                    height = int(body_data["height"])
                if "azimuth_deg" in body_data and body_data["azimuth_deg"] is not None:
                    azimuth_deg = float(body_data["azimuth_deg"])
                if "elevation_deg" in body_data and body_data["elevation_deg"] is not None:
                    elevation_deg = float(body_data["elevation_deg"])
                if "show_stress" in body_data and body_data["show_stress"] is not None:
                    show_stress = _coerce_preview_bool(body_data["show_stress"], "show_stress")
                if "transparent_bg" in body_data and body_data["transparent_bg"] is not None:
                    transparent_bg = _coerce_preview_bool(body_data["transparent_bg"], "transparent_bg")
                if "show_axes" in body_data and body_data["show_axes"] is not None:
                    show_axes = _coerce_preview_bool(body_data["show_axes"], "show_axes")
                if "show_title" in body_data and body_data["show_title"] is not None:
                    show_title = _coerce_preview_bool(body_data["show_title"], "show_title")
                if "annotate_engineering_grid" in body_data and body_data["annotate_engineering_grid"] is not None:
                    annotate_engineering_grid = _coerce_preview_bool(
                        body_data["annotate_engineering_grid"], "annotate_engineering_grid"
                    )
            except HTTPException:
                raise
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=f"Niepoprawne parametry /api/preview_render: {exc}") from exc

    view_norm = str(view or "sheet").strip().lower()
    if view_norm not in _PREVIEW_VIEWS:
        raise HTTPException(
            status_code=400,
            detail=f"Nieznany tryb widoku preview_render={view!r}; dozwolone: {', '.join(_PREVIEW_VIEWS)}.",
        )

    msg_pl = "📸 Renderowanie podglądu 4 rzutów..." if view_norm == "sheet" else f"📸 Renderowanie podglądu HD ({view_norm})..."
    msg_en = "📸 Rendering 4-view preview sheet..." if view_norm == "sheet" else f"📸 Rendering HD preview ({view_norm})..."
    _record_activity(msg_pl, state="running", source="render", message_en=msg_en)
    try:
        res = await asyncio.to_thread(
            _ensure_preview_render,
            include_zones=include_zones,
            tag="latest",
            view=view_norm,
            width=width,
            height=height,
            azimuth_deg=azimuth_deg,
            elevation_deg=elevation_deg,
            show_stress=show_stress,
            transparent_bg=transparent_bg,
            show_axes=show_axes,
            show_title=show_title,
            annotate_engineering_grid=bool(annotate_engineering_grid),
            lang=lang,
        )
        with STATE_LOCK:
            STATE["state_version"] += 1
        if unknown_keys:
            res["warnings"] = [f"Nieznane pola w body /api/preview_render: {', '.join(unknown_keys)}"]
        done_pl = "📸 Wyrenderowano podgląd 4 rzutów" if view_norm == "sheet" else f"📸 Wyrenderowano podgląd HD ({view_norm})"
        done_en = "📸 Rendered 4-view preview sheet" if view_norm == "sheet" else f"📸 Rendered HD preview ({view_norm})"
        _record_activity(done_pl, state="ready", source="render", message_en=done_en)
        return res
    except HTTPException:
        raise
    except Exception as exc:
        _record_activity(
            f"❌ Błąd renderu podglądu: {exc}",
            state="error",
            source="render",
            message_en=f"❌ Preview render error: {exc}",
        )
        raise HTTPException(status_code=500, detail=f"Błąd renderu podglądu: {exc}") from exc


def _format_spec_validation_error(exc: Exception) -> Tuple[str, str]:
    """Return a concise (PL, EN) user-facing summary for BionicSpec validation errors."""
    if isinstance(exc, ValidationError):
        errs = exc.errors()
        for err in errs:
            loc = tuple(str(x) for x in (err.get("loc") or ()))
            if "engine" in loc:
                return (
                    "Nieznany silnik: dozwolone Classic albo v2",
                    "Unknown engine: allowed values are Classic or v2",
                )
        parts: List[str] = []
        for err in errs[:2]:
            loc_str = ".".join(str(x) for x in (err.get("loc") or ()))
            msg = str(err.get("msg") or "invalid value")
            parts.append(f"{loc_str}: {msg}" if loc_str else msg)
        summary = "; ".join(parts) or str(exc)
        return (f"Błąd specyfikacji: {summary}", f"Invalid spec: {summary}")
    raw = str(exc)
    return (f"Błąd specyfikacji: {raw}", f"Invalid spec: {raw}")


@app.post("/api/ai/validate_spec", tags=["Specyfikacja & Presety"])
def api_validate_spec(payload: Optional[Dict[str, Any]] = Body(default=None)) -> Dict[str, Any]:
    try:
        if payload is None:
            with STATE_LOCK:
                target: Any = STATE["current_spec"].model_copy(deep=True)
        elif isinstance(payload, dict) and isinstance(payload.get("spec"), dict) and "bounding_box_mm" not in payload:
            target = BionicSpec.model_validate(payload["spec"])
        else:
            target = BionicSpec.model_validate(payload)
    except Exception as exc:
        msg_pl, msg_en = _format_spec_validation_error(exc)
        _record_activity(f"❌ {msg_pl}", state="error", source="validator", message_en=f"❌ {msg_en}")
        raise HTTPException(status_code=400, detail=f"Niepoprawny BionicSpec: {msg_pl}") from exc
    val = validate_bionic_spec(target)
    val["formatted"] = format_validation_feedback(val)
    _record_activity(
        f"🔍 Walidacja BionicSpec: {'OK' if val.get('is_valid') else 'wykryto uwagi'}",
        state="ready",
        source="validator",
    )
    return val


def _enforce_active_inbox_preferences(
    spec: BionicSpec,
    *,
    is_patch: bool = False,
    provider_label: str = "",
) -> BionicSpec:
    """Enforce active UI inbox task design_preferences so MCP/exchange specs never reset user sliders."""
    if str(provider_label or "").strip().startswith("Plik:"):
        return spec
    pending = ai_router.get_pending_task()
    if not isinstance(pending, dict) or pending.get("status") not in ("pending", "in_progress"):
        return spec
    prefs = pending.get("design_preferences")
    if not isinstance(prefs, dict) or not prefs:
        return spec
    if is_patch:
        lock_keys = [
            "primary_load_mode",
            "primary_load_dir",
            "nozzle_mm",
        ]
        if prefs.get("apply_material", True):
            lock_keys.extend(["material", "apply_material"])
        if prefs.get("preserve_character", True):
            lock_keys.extend([
                "preserve_character",
                "bio_pattern",
                "bio_patterns_mix",
                "construction_mode",
                "construction_modes_mix",
                "spatial_freedom",
                "bionic_flair",
                "material_purpose",
                "target_safety_factor",
            ])
        locked = {k: prefs[k] for k in lock_keys if k in prefs}
        if not prefs.get("apply_material", True):
            locked["apply_material"] = False
        locked["apply_dimensions"] = False
        out = apply_design_preferences(spec, locked) if locked else spec
    else:
        out = apply_design_preferences(spec, prefs)
    if isinstance(prefs.get("printer_profile"), str):
        out.bionic.printer_profile = prefs["printer_profile"]
    return out


@app.post("/api/ai/patch_spec", tags=["Specyfikacja & Presety"])
def api_patch_spec(req: PatchSpecRequest) -> Dict[str, Any]:
    return _patch_spec(req)


def _patch_spec(req: PatchSpecRequest, by_user: bool = False) -> Dict[str, Any]:
    """`by_user`: the user pressed the button at a notice; then also the foundation, which an AI may not assume, goes in."""
    start = _project_now()
    said = (req.patch.get("loads") or {}).get("founded") if by_user else None

    def make(project: BionicSpec) -> BionicSpec:
        out = _settle_check(_enforce_active_inbox_preferences(_apply_spec_patch_dict(project.model_dump(), req.patch), is_patch=True, provider_label=req.provider_label), by_ai=True)
        if said is not None:
            out.loads.founded = bool(said)
        return out

    new_spec = make(start["spec"])
    stage = max(1, min(4, int(req.stop_at_stage)))
    src = _source_from_provider_label(req.provider_label)
    _record_activity(
        f"🔧 {req.provider_label}: korekta modelu (Etap {stage})...",
        state="running",
        source=src,
        message_en=f"🔧 {req.provider_label}: patching model (Stage {stage})...",
    )
    try:
        res = _on_newest(make, lambda project: _run_to_stage(project, target_stage=stage, provider_label=req.provider_label, force_reset=False, same_project=True), start)
        _record_activity(
            f"✅ Zaktualizowano model '{new_spec.project_name}' (Etap {stage})",
            state="ready",
            source=src,
            message_en=f"✅ Updated model '{new_spec.project_name}' (Stage {stage})",
        )
        return res
    except Exception as exc:
        _record_activity(
            f"❌ Błąd korekty modelu: {exc}",
            state="error",
            source=src,
            message_en=f"❌ Model patch error: {exc}",
        )
        raise


class NoticeFixRequest(BaseModel):
    code: str = Field(description="Code of a notice that carries a `fix`")
    state_version: Optional[int] = Field(default=None, description="Version of the state in which the notice was read; a newer state gives HTTP 409")
    skip: bool = Field(default=False, description="Take the other way out (`skip` instead of `fix`), when the notice has one: leave the force out")
    value: Optional[float] = Field(default=None, description="Your number instead of the proposed one, when the fix has `ask` (e.g. the push from the side in newtons)")


@app.post("/api/notices/fix", tags=["Specyfikacja & Presety"])
def api_notice_fix(req: NoticeFixRequest) -> Dict[str, Any]:
    """Wykonuje poprawkę, którą program podpowiada przy uwadze (`fix.patch`), i buduje bryłę od nowa."""
    with PIPELINE_LOCK:
        return _notice_fix_locked(req)


def _notice_fix_locked(req: NoticeFixRequest) -> Dict[str, Any]:
    with STATE_LOCK:
        if req.state_version is not None and req.state_version != STATE["state_version"]:
            raise HTTPException(status_code=409, detail={"pl": "Projekt zmienił się w międzyczasie. Przeczytaj uwagi jeszcze raz.", "en": "The project has changed meanwhile. Read the notices again."})
        found = next((n for n in _active_notices(STATE.get("last_validation"), STATE.get("solver_meta") or {}) if n.get("code") == req.code and isinstance(n.get("skip" if req.skip else "fix"), dict)), None)
    if found is None:
        raise HTTPException(status_code=404, detail={"pl": "Ta uwaga nie ma gotowej poprawki albo już jej nie ma.", "en": "This notice has no ready correction, or it is gone."})
    from biotopo.engine.load_habits import answered

    if req.skip:
        found = {**found, "fix": found["skip"]}
    try:
        patch = answered(found["fix"], req.value)
    except ValueError as exc:
        pl, en = str(exc).split(" / ")
        raise HTTPException(status_code=422, detail={"pl": pl, "en": en}) from exc
    ask = found["fix"].get("ask") or {}
    if ask.get("key") == "push_n":                                       # the list of forces shows the push that is now computed
        with STATE_LOCK:
            forces = list(STATE["current_spec"].loads.forces)
        push = ask["value"] if req.value is None else req.value
        patch = {**patch, "loads": {**patch["loads"], "forces": with_side_push(forces, push, push != ask["value"])}}
    asked = PatchSpecRequest(patch=patch, provider_label=found["fix"]["pl"], stop_at_stage=3)
    if "founded" not in (patch.get("loads") or {}):
        return api_patch_spec(asked)
    return _say_founded(bool(patch["loads"]["founded"])) or _patch_spec(asked, by_user=True)


def _say_founded(yes: bool) -> Optional[Dict[str, Any]]:
    """The user says how the building stands: its body stays the very same, only the check runs again (caller holds PIPELINE_LOCK). None: there is no body yet.
    A body built anew would start from another point and come out with other numbers."""
    with STATE_LOCK:
        need, _path = _mesh_needs_rebuild_locked()
        before, mesh, meta = STATE["current_spec"], STATE.get("latest_mesh"), STATE.get("solver_meta")
        if need or not _final_check_wanted(before):
            return None
        spec = before.model_copy(deep=True)
        spec.loads.founded = yes
        STATE["current_spec"], STATE["solver_meta"] = spec, dict(meta or {})
        STATE["state_version"] += 1
    try:
        _rounds_check(spec, mesh)
    except BaseException:                                            # stopped or failed: the word goes back together with the former check
        with STATE_LOCK:
            STATE["current_spec"], STATE["solver_meta"] = before, meta
            STATE["state_version"] += 1
        raise
    return _state_response()


def _dispatch_inbox_task_internal(
    *,
    prompt: str,
    model_name: str,
    effort: str,
    max_iterations: int,
    force_full_iterations: bool,
    refine: bool,
    reference_ids: List[str],
    critic_provider: Optional[str],
    critic_model: Optional[str],
    design_preferences: Optional[Dict[str, Any]],
    target_assistant: str = "antigravity",
) -> Dict[str, Any]:
    render_info: Optional[Dict[str, Any]] = None
    if refine:
        try:
            render_info = _ensure_preview_render(include_zones=True, tag="antigravity_ctx")
        except Exception:
            render_info = None
    ref_paths = _resolve_refs_http(reference_ids)
    with STATE_LOCK:
        cur_spec = STATE["current_spec"].model_copy(deep=True) if refine else None
    task = ai_router.dispatch_antigravity_task(
        user_prompt=prompt,
        model_name=model_name,
        effort=effort,
        max_iterations=max_iterations,
        force_full_iterations=force_full_iterations,
        refine=refine,
        current_spec=cur_spec,
        reference_images=ref_paths,
        current_render_path=render_info["preview_path"] if (refine and render_info) else None,
        critic_model=critic_model,
        critic_provider=critic_provider,
        design_preferences=design_preferences,
        target_assistant=target_assistant,
    )
    with PIPELINE_LOCK, STATE_LOCK:                                  # not in the middle of a build that would put the former project back
        if isinstance(design_preferences, dict) and design_preferences:
            STATE["current_spec"] = apply_design_preferences(
                STATE["current_spec"],
                {**design_preferences, "apply_dimensions": False},
            )
        STATE["state_version"] += 1
        cur_ver = STATE["state_version"]
    assistant_label = "Antigravity MCP" if target_assistant == "antigravity" else target_assistant
    src = "antigravity_mcp" if target_assistant == "antigravity" else _source_from_provider_label(target_assistant)
    _record_activity(
        f"🤖 Wysłano zadanie do {assistant_label} ({task['task_id']})",
        state="info",
        source=src,
        set_active=False,
    )
    return {
        "task": task,
        "ai_status": ai_router.get_status(),
        "preview": render_info,
        "mcp_status": _get_mcp_status_snapshot(),
        "state_version": cur_ver,
    }


def _claim_inbox_task_internal(*, claim: bool = False, assistant: Optional[str] = None) -> Dict[str, Any]:
    task = ai_router.get_pending_task()
    if claim and task and task.get("status") == "pending":
        task = ai_router.claim_pending_task(assistant_name=assistant)
        if task:
            task_id = task.get("task_id")
            actor = (assistant or "").strip() or "Antigravity"
            with JOBS_LOCK:
                for job_obj in AI_JOBS.values():
                    if job_obj.get("status") == "awaiting_antigravity" and (job_obj.get("task") or {}).get("task_id") == task_id:
                        job_obj["step"] = f"{actor} pobrał zadanie ({task_id}) i pracuje..."
                        job_obj["task"] = task
            with STATE_LOCK:
                STATE["state_version"] += 1
            src = "antigravity_mcp" if actor.lower() in ("antigravity", "antigravity_mcp") else _source_from_provider_label(actor)
            _record_activity(
                f"🤖 {actor} pobrał zadanie {task_id} i tworzy model...",
                state="running",
                source=src,
            )
    has_pending = bool(task and task.get("status") in ("pending", "in_progress"))
    return {"task": task, "has_pending": has_pending}


def _complete_inbox_task_internal(
    *,
    status: str,
    notes: str = "",
    critic_review: Optional[Dict[str, Any]] = None,
    assistant_name: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    task = ai_router.complete_pending_task(
        status=status,
        notes=notes,
        critic_review=critic_review,
        assistant_name=assistant_name,
    )
    if not task:
        return None
    task_id = task.get("task_id")
    actor = (assistant_name or task.get("completed_by") or task.get("claimed_by") or "Antigravity").strip()
    with JOBS_LOCK:
        for job_obj in AI_JOBS.values():
            if job_obj.get("status") == "awaiting_antigravity" and (job_obj.get("task") or {}).get("task_id") == task_id:
                job_obj["status"] = status
                job_obj["step"] = notes or f"Zakończono w {actor} ({status})"
                job_obj["task"] = task
    with STATE_LOCK:
        STATE["ai_warning"] = None
        STATE["state_version"] += 1
    note_suffix = f" — {notes}" if notes else ""
    done_state = "cancelled" if status == "cancelled" else "ready"
    src = "antigravity_mcp" if actor.lower() in ("antigravity", "antigravity_mcp") else _source_from_provider_label(actor)
    _record_activity(
        f"{'⛔' if done_state == 'cancelled' else '✅'} {actor} zakończył zadanie {task_id} ({status}){note_suffix}",
        state=done_state,
        source=src,
    )
    return task


@app.post("/api/ai/dispatch_antigravity", tags=["AI & Media"])
def api_dispatch_antigravity(req: AntigravityDispatchRequest) -> Dict[str, Any]:
    return _dispatch_inbox_task_internal(
        prompt=req.prompt,
        model_name=req.model_name,
        effort=req.effort,
        max_iterations=req.max_iterations,
        force_full_iterations=req.force_full_iterations,
        refine=req.refine,
        reference_ids=req.reference_ids,
        critic_provider=req.critic_provider,
        critic_model=req.critic_model,
        design_preferences=req.design_preferences,
        target_assistant=req.target_assistant,
    )


@app.post("/api/ai/antigravity/launch", tags=["AI & Media"])
def api_antigravity_launch() -> Dict[str, Any]:
    """Opcjonalne bezpośrednie uruchomienie czatu Antigravity przez ConversationService (gdy ustawione są zmienne LS)."""
    ls_addr = os.getenv("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf_tok = os.getenv("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not ls_addr or not csrf_tok:
        raise HTTPException(
            status_code=503,
            detail="Bezpośrednie uruchamianie Antigravity wymaga zmiennych ANTIGRAVITY_LS_ADDRESS i ANTIGRAVITY_CSRF_TOKEN w środowisku serwera.",
        )

    pending = ai_router.get_pending_task() or {}
    raw_prompt = str(pending.get("prompt") or "").strip()
    short_prompt = (raw_prompt[:57] + "...") if len(raw_prompt) > 60 else raw_prompt
    title = f"BioTop Studio: {short_prompt}" if short_prompt else "BioTop Studio Task"

    payload: Dict[str, Any] = {
        "title": title,
        "tags": ["biotopo-studio"],
        "prompt": [{"text": "Wykonaj pending task w biotopo-studio"}],
    }
    project_id = os.getenv("ANTIGRAVITY_PROJECT_ID", "").strip()
    if project_id:
        payload["projectId"] = project_id

    import httpx

    url = f"http://{ls_addr}/product.v1.ConversationService/CreateConversation"
    headers = {
        "Content-Type": "application/json",
        "Connect-Protocol-Version": "1",
        "x-antigravity-csrf-token": csrf_tok,
    }
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json() if resp.content else {}
    except httpx.ConnectError as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                f"Nie udało się połączyć z Antigravity ({ls_addr}) — sesja Antigravity, z której uruchomiono serwer BioTop, "
                "prawdopodobnie została zamknięta lub zmieniła port. Zrestartuj serwer BioTop z bieżącej sesji Antigravity "
                "albo wklej skopiowane polecenie w czacie (Ctrl+V → Enter)."
            ),
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Nie udało się uruchomić czatu Antigravity: {exc}") from exc

    _record_activity(
        f"🚀 Uruchomiono czat Antigravity dla zadania ({pending.get('task_id') or 'inbox'})",
        state="info",
        source="studio",
        set_active=False,
    )
    return {"ok": True, "conversation": data.get("conversation")}


@app.get("/api/ai/pending_task", tags=["AI & Media"])
def api_get_pending_task(claim: bool = False, assistant: Optional[str] = None) -> Dict[str, Any]:
    return _claim_inbox_task_internal(claim=claim, assistant=assistant)


@app.post("/api/ai/complete_pending_task", tags=["AI & Media"])
def api_complete_pending_task(req: CompleteTaskRequest) -> Dict[str, Any]:
    task = _complete_inbox_task_internal(
        status=req.status,
        notes=req.notes,
        critic_review=req.critic_review,
        assistant_name=req.assistant_name,
    )
    if not task:
        raise HTTPException(status_code=404, detail="Brak aktywnego zadania Antigravity w skrzynce.")
    return {"task": task}


def _extract_exchange_payload(raw_text: str) -> Dict[str, Any]:
    """Extract a JSON dictionary from raw text or Markdown code fences."""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Pusty tekst JSON w żądaniu wymiany AI.")
    candidates = [
        blk.strip()
        for blk in re.findall(r"```(?:json)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
        if blk.strip()
    ]
    if not candidates:
        candidates = [cleaned]

    decoder = json.JSONDecoder()
    for cand in reversed(candidates):
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pos = 0
            found: List[Dict[str, Any]] = []
            while True:
                idx = cand.find("{", pos)
                if idx == -1:
                    break
                try:
                    decoded, end_idx = decoder.raw_decode(cand, idx)
                    if isinstance(decoded, dict):
                        found.append(decoded)
                    pos = max(idx + 1, end_idx)
                except Exception:
                    pos = idx + 1
            if found:
                return found[-1]
    raise HTTPException(status_code=400, detail="Nie udało się wyodrębnić poprawnego obiektu JSON z raw_text.")


def _build_exchange_bundle(
    *,
    include_spec: bool = True,
    render_preview: bool = False,
    include_preview_base64: bool = False,
    include_schema_summary: bool = False,
    include_references: bool = True,
) -> Dict[str, Any]:
    """Assemble a self-contained AI Exchange bundle (`biotopo.ai_exchange.v1`)."""
    with STATE_LOCK:
        existing_preview = STATE.get("preview_render_path")
    need_render = bool(render_preview or (include_preview_base64 and (not existing_preview or not Path(str(existing_preview)).is_file())))
    rendered_info: Optional[Dict[str, Any]] = None
    if need_render:
        try:
            rendered_info = _ensure_preview_render(include_zones=True, tag="exchange")
        except Exception:
            rendered_info = None

    with STATE_LOCK:
        cur_spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
        state_ver = int(STATE.get("state_version") or 0)
        active_stage = int(STATE.get("active_stage") or 1)
        stage_status = dict(STATE.get("stage_status") or {})
        stage_timings = dict(STATE.get("stage_timings") or {})
        last_provider = STATE.get("last_provider")
        solver_meta = check_choice.told(STATE.get("solver_meta") or {}, STATE.get("latest_mesh") is not None)
        remarks = _active_notices(None, solver_meta)
        print_report = dict(STATE.get("print_report") or {})
        bed_fit = dict(STATE["bed_fit"]) if isinstance(STATE.get("bed_fit"), dict) else None
        split_report = dict(STATE["split_report"]) if isinstance(STATE.get("split_report"), dict) else None
        preview_path = (rendered_info or {}).get("preview_path") or STATE.get("preview_render_path")
        preview_url = (rendered_info or {}).get("preview_url") or STATE.get("preview_render_url")

    val = validate_bionic_spec(cur_spec)
    val["formatted"] = format_validation_feedback(val)

    preview_payload: Dict[str, Any] = {
        "preview_path": preview_path,
        "preview_url": preview_url,
        "is_blueprint": bool((rendered_info or {}).get("is_blueprint", active_stage < 3)),
    }
    if include_preview_base64 and preview_path and Path(str(preview_path)).is_file():
        png_bytes = Path(str(preview_path)).read_bytes()
        preview_payload["preview_png_base64"] = base64.b64encode(png_bytes).decode("ascii")
        preview_payload["preview_png_bytes"] = len(png_bytes)

    pending = ai_router.get_pending_task()
    active_task = pending if isinstance(pending, dict) and pending.get("status") in ("pending", "in_progress") else None

    bundle: Dict[str, Any] = {
        "protocol": "biotopo.ai_exchange.v1",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "app_version": __version__,
        "state_version": state_ver,
        "project": {
            "project_name": cur_spec.project_name,
            "description": cur_spec.description,
            "bounding_box_mm": list(cur_spec.bounding_box_mm),
            "material": cur_spec.material,
            "print_material": cur_spec.print_material,
            "archetype": cur_spec.bionic.archetype,
            "bio_pattern": cur_spec.bionic.bio_pattern,
            "bio_patterns_mix": list(getattr(cur_spec.bionic, "bio_patterns_mix", []) or []),
            "construction_mode": cur_spec.bionic.construction_mode,
            "construction_modes_mix": list(getattr(cur_spec.bionic, "construction_modes_mix", []) or []),
            "spatial_freedom": cur_spec.bionic.spatial_freedom,
            "bionic_flair": float(getattr(cur_spec.bionic, "bionic_flair", 0.55)),
            "design_scope": cur_spec.bionic.design_scope,
            "print_structure_mode": cur_spec.bionic.print_structure_mode,
            "mesh_quality": cur_spec.bionic.mesh_quality,
            "active_stage": active_stage,
            "stage_status": stage_status,
            "stage_timings": stage_timings,
            "last_provider": last_provider,
        },
        "metrics": {
            "solver_meta": solver_meta,
            "print_report": print_report,
            "bed_fit": bed_fit,
            "split_report": split_report,
        },
        "validation": val,
        "notices": collect_notices(val, {"notices": remarks}),
        "preview": preview_payload,
        "downloads": {
            "stl": "/api/download/stl",
            "obj": "/api/download/obj",
            "ply": "/api/download/ply",
            "step": "/api/download/step",
            "blend": "/api/download/blend",
            "field_npz": "/api/download/field_npz",
            "wolff_json": "/api/download/wolff_json",
            "organ_recipe_zip": "/api/download/organ_recipe_zip",
            "calibration_coupons_stl": "/api/download/calibration_coupons_stl",
            "split_zip": "/api/download/split_zip" if split_report else None,
            "formwork_zip": _formwork_zip_download_url(cur_spec, solver_meta),
        },
        "pending_task": active_task,
    }
    if include_spec:
        bundle["spec"] = cur_spec.model_dump()
    if include_references:
        bundle["references"] = [_decorate_reference(r) for r in list_recent_references(REFERENCES_DIR, limit=12)]
    if include_schema_summary:
        schema_data = get_schema()
        bundle["schema_summary"] = {
            "coordinate_frame": schema_data["coordinate_frame"],
            "enums": schema_data["enums"],
            "materials": list(MATERIALS.keys()),
            "presets": list(PRESETS.keys()),
            "printer_presets": list(list_all_printer_profiles(WORKSPACE_DIR / "workspace").keys()),
        }
    return bundle


@app.get("/api/ai/exchange/manifest", tags=["Wymiana AI (OpenClaw / Agenty)"])
def api_ai_exchange_manifest() -> Dict[str, Any]:
    """Zwraca maszynowy manifest integracji AI Exchange (`biotopo.ai_exchange.v1`) dla OpenClaw i innych agentów."""
    auth_enabled = bool(os.getenv("BIOTOPO_API_KEY", "").strip())
    return {
        "protocol": "biotopo.ai_exchange.v1",
        "app": "BIOTOP",
        "app_version": __version__,
        "auth_enabled": auth_enabled,
        "auth_headers": ["X-API-Key", "Authorization: Bearer <token>"],
        "tracking_headers": ["X-Biotopo-Client", "X-Biotopo-Tool"],
        "coordinate_system_rule": "Środek (0, 0, 0) znajduje się zawsze w centrum bounding_box_mm = [bx, by, bz] w mm.",
        "supported_import_modes": ["spec", "patch", "raw_text"],
        "endpoints": {
            "discovery": "/llms.txt",
            "manifest": "/api/ai/exchange/manifest",
            "export_bundle": "/api/ai/exchange/bundle",
            "import_bundle": "/api/ai/exchange/import",
            "task_inbox": "/api/ai/exchange/task",
            "task_complete": "/api/ai/exchange/task/complete",
            "schema": "/api/schema",
            "catalog": "/api/catalog",
            "pipeline_run": "/api/pipeline/run",
            "preview_render": "/api/preview_render",
            "ai_guide": "/api/docs/ai-assistants",
        },
        "cli_examples": {
            "export": "./biotop_cli.sh exchange export --preview --out model.biotop-exchange.json",
            "import": "./biotop_cli.sh exchange import model.json --assistant openclaw --stage 4",
            "task_get": "./biotop_cli.sh exchange task-get --claim --assistant openclaw",
            "task_complete": "./biotop_cli.sh exchange task-complete --assistant openclaw --notes 'Gotowe'",
        },
        "mcp_server": {
            "name": "biotopo-studio",
            "transport": "stdio",
            "command": ".venv/bin/python -m biotopo.mcp_server",
        },
        "openclaw_skill": {
            "skill_dir": "integrations/openclaw/biotopo-studio",
            "skill_file": "integrations/openclaw/biotopo-studio/SKILL.md",
            "installer": "integrations/openclaw/install_openclaw_skill.sh",
            "mcp_example": "integrations/openclaw/mcp-config.example.json",
        },
    }


@app.get("/api/ai/exchange/bundle", tags=["Wymiana AI (OpenClaw / Agenty)"])
def api_ai_exchange_bundle(
    include_spec: bool = True,
    render_preview: bool = False,
    include_preview_base64: bool = False,
    include_schema_summary: bool = False,
    include_references: bool = True,
) -> Dict[str, Any]:
    """Eksportuje kompletny pakiet wymiany AI (`biotopo.ai_exchange.v1`) ze stanem, metrykami MES/DfAM, walidacją i opcjonalnym rzutem PNG."""
    return _build_exchange_bundle(
        include_spec=include_spec,
        render_preview=render_preview,
        include_preview_base64=include_preview_base64,
        include_schema_summary=include_schema_summary,
        include_references=include_references,
    )


@app.post("/api/ai/exchange/import", tags=["Wymiana AI (OpenClaw / Agenty)"])
def api_ai_exchange_import(req: AIExchangeImportRequest) -> Dict[str, Any]:
    """Importuje pełny `BionicSpec`, chirurgiczny `patch` lub surowy tekst JSON/Markdown od zewnętrznego asystenta AI."""
    assistant = (req.assistant_name or "external_ai").strip() or "external_ai"
    applied_mode: str
    candidate: BionicSpec
    start, patch_used = _project_now(), req.patch

    if req.spec is not None:
        raw_spec = req.spec.get("spec") if isinstance(req.spec.get("spec"), dict) and "bounding_box_mm" not in req.spec else req.spec
        try:
            candidate = BionicSpec.model_validate(raw_spec)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Niepoprawny obiekt BionicSpec: {exc}") from exc
        applied_mode = "spec"
    elif req.patch is not None:
        candidate = _apply_spec_patch_dict(start["spec"].model_dump(), req.patch)
        applied_mode = "patch"
    elif req.raw_text is not None and req.raw_text.strip():
        extracted = _extract_exchange_payload(req.raw_text)
        if isinstance(extracted.get("spec"), dict) and "bounding_box_mm" in extracted["spec"]:
            extracted = extracted["spec"]
        if "bounding_box_mm" in extracted and "zones" in extracted:
            try:
                candidate = BionicSpec.model_validate(extracted)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Niepoprawny BionicSpec z raw_text: {exc}") from exc
            applied_mode = "spec"
        else:
            patch_dict = extracted.get("patch") if isinstance(extracted.get("patch"), dict) else extracted
            candidate = _apply_spec_patch_dict(start["spec"].model_dump(), patch_dict)
            patch_used = patch_dict
            applied_mode = "patch"
    else:
        raise HTTPException(status_code=400, detail="Podaj co najmniej jedno z pól: `spec`, `patch` lub `raw_text`.")

    if not req.validate_only:
        candidate = _enforce_active_inbox_preferences(
            candidate,
            is_patch=(applied_mode == "patch"),
            provider_label=assistant,
        )
        _settle_check(candidate, by_ai=True)
    val = validate_bionic_spec(candidate)
    val["formatted"] = format_validation_feedback(val)
    if req.validate_only:
        return {
            "protocol": "biotopo.ai_exchange.v1",
            "status": "ok",
            "applied_mode": "validate_only",
            "assistant_name": assistant,
            "candidate_project_name": candidate.project_name,
            "validation": val,
        }

    invalid_spec = not bool(val.get("ok", True))
    if invalid_spec and req.strict:
        raise HTTPException(
            status_code=422,
            detail={"message": "Specyfikacja nie przeszła walidacji (strict).", "validation": val},
        )
    ai_warn: Optional[str] = None
    if invalid_spec:
        first_err = "; ".join(str(e) for e in (val.get("errors") or [])[:2])
        ai_warn = f"⚠️ Wynik ze specyfikacji z błędami walidacji — nie traktuj liczb jako wiarygodnych. {first_err}"

    stage = max(1, min(4, int(req.stop_at_stage)))
    provider_label = f"AI Exchange ({assistant})"
    src = _source_from_provider_label(assistant)
    _record_activity(
        f"🤖 {assistant}: import {applied_mode} dla '{candidate.project_name}' (Etap {stage})...",
        state="running",
        source=src,
    )
    try:
        if applied_mode == "patch":
            again = lambda project: _settle_check(_enforce_active_inbox_preferences(_apply_spec_patch_dict(project.model_dump(), patch_used), is_patch=True, provider_label=assistant), by_ai=True)  # noqa: E731
            _on_newest(again, lambda project: _run_to_stage(project, target_stage=stage, provider_label=provider_label, ai_warning=ai_warn, force_reset=False, same_project=True), start)
        else:
            _run_to_stage(candidate, target_stage=stage, provider_label=provider_label, ai_warning=ai_warn, force_reset=True)
    except Exception as exc:
        _record_activity(f"❌ {assistant}: błąd importu ({exc})", state="error", source=src)
        raise

    task_completed = False
    if req.complete_pending_task:
        done_task = _complete_inbox_task_internal(
            status=req.task_status,
            notes=req.notes or f"Zastosowano model od {assistant} ({applied_mode}, Etap {stage})",
            critic_review=req.critic_review,
            assistant_name=assistant,
        )
        task_completed = done_task is not None
    else:
        _record_activity(
            f"✅ {assistant}: zastosowano '{candidate.project_name}' (Etap {stage})",
            state="ready",
            source=src,
        )

    out = _build_exchange_bundle(
        include_spec=False,
        render_preview=req.render_preview,
        include_preview_base64=req.include_preview_base64,
        include_schema_summary=False,
        include_references=False,
    )
    ex_solver_meta = out.get("solver_meta")
    ex_res_flag = _compute_result_flag(invalid_spec, ex_solver_meta, candidate)
    if ex_res_flag == "disconnected" and isinstance(ex_solver_meta, dict):
        ex_solver_meta["strength_target_met"] = False
    out.update(
        {
            "status": "ok",
            "applied_mode": applied_mode,
            "assistant_name": assistant,
            "task_completed": task_completed,
            "validation": val,
            "result_flag": ex_res_flag,
        }
    )
    return out


@app.post("/api/ai/exchange/task", tags=["Wymiana AI (OpenClaw / Agenty)"])
def api_ai_exchange_dispatch_task(req: AIExchangeTaskRequest) -> Dict[str, Any]:
    """Zleca zadanie projektowe do współdzielonej skrzynki AI (dla OpenClaw, Antigravity lub dowolnego agenta)."""
    return _dispatch_inbox_task_internal(
        prompt=req.prompt,
        model_name=req.model_name,
        effort=req.effort,
        max_iterations=req.max_iterations,
        force_full_iterations=req.force_full_iterations,
        refine=req.refine,
        reference_ids=req.reference_ids,
        critic_provider=req.critic_provider,
        critic_model=req.critic_model,
        design_preferences=req.design_preferences,
        target_assistant=req.target_assistant,
    )


@app.get("/api/ai/exchange/task", tags=["Wymiana AI (OpenClaw / Agenty)"])
def api_ai_exchange_get_task(claim: bool = False, assistant: Optional[str] = None) -> Dict[str, Any]:
    """Pobiera (i opcjonalnie przejmuje przez `claim=true`) aktywne zadanie ze skrzynki AI."""
    return _claim_inbox_task_internal(claim=claim, assistant=assistant)


@app.post("/api/ai/exchange/task/complete", tags=["Wymiana AI (OpenClaw / Agenty)"])
def api_ai_exchange_complete_task(req: CompleteTaskRequest) -> Dict[str, Any]:
    """Zamyka aktywne zadanie w skrzynce AI z opcjonalną recenzją Krytyka."""
    task = _complete_inbox_task_internal(
        status=req.status,
        notes=req.notes,
        critic_review=req.critic_review,
        assistant_name=req.assistant_name or "external_ai",
    )
    if not task:
        raise HTTPException(status_code=404, detail="Brak aktywnego zadania w skrzynce AI.")
    return {"task": task}


@app.post("/api/ai/critique", tags=["AI & Media"])
def api_critique_current_model(req: CritiqueRequest) -> Dict[str, Any]:
    _record_activity(f"🧐 Krytyk ({req.critic_provider}) ocenia model...", state="running", source="critic")
    try:
        render_info = _ensure_preview_render(include_zones=False, tag="critic")
        ref_paths = _resolve_refs_http(req.reference_ids)
        preview_path = Path(render_info["preview_path"]) if render_info.get("preview_path") else None
        with STATE_LOCK:
            cur_spec = STATE["current_spec"].model_copy(deep=True)
            cur_sm = dict(STATE.get("solver_meta") or {})
            cur_pr = dict(STATE.get("print_report") or {})
            cur_bf = dict(STATE.get("bed_fit") or {})
            volume = abs(float(getattr(STATE.get("latest_mesh"), "volume", 0.0) or 0.0))
        res = run_single_critic_evaluation(
            router=ai_router,
            user_prompt=req.prompt,
            spec=cur_spec,
            solver_meta=cur_sm,
            print_report=cur_pr,
            bed_fit=cur_bf,
            rendered_path=preview_path,
            reference_image_paths=ref_paths,
            critic_provider=req.critic_provider,
            critic_model=req.critic_model,
            effort=req.effort,
            design_preferences=req.design_preferences,
            volume_mm3=volume,
        )
        score = res.get("score_0_10")
        score_txt = f" ({score}/10)" if score is not None else ""
        _record_activity(f"🧐 Ocena Krytyka ukończona{score_txt}", state="ready", source="critic")
        return res
    except Exception as exc:
        _record_activity(f"❌ Błąd oceny Krytyka: {exc}", state="error", source="critic")
        raise


def _apply_iter_result_to_state(
    spec: BionicSpec,
    mesh: Any,
    solver_meta: Dict[str, Any],
    print_report: Dict[str, Any],
    bed_fit: Dict[str, Any],
    fem_tuple: Optional[Tuple[Any, Any]],
    provider_label: str,
    preview_path: Optional[str],
    preview_url: Optional[str],
    history: List[Dict[str, Any]],
    warning_msg: Optional[str],
    copy_stl_from_tmp: bool = False,
) -> None:
    meta_copy = dict(solver_meta or {})
    with PIPELINE_LOCK:
        with STATE_LOCK:
            STATE["current_spec"] = _settle_check(spec, by_ai=True)      # the user may have switched the check while the loop was running
            STATE["last_provider"] = provider_label
            STATE["ai_warning"] = warning_msg
            STATE["ai_fallback"] = bool(provider_label and "-> Syntezator" in str(provider_label))
            STATE["ai_last_history"] = list(history)
            STATE["bed_fit"] = _apply_conceptual_bed_fit(spec, bed_fit) if isinstance(bed_fit, dict) else bed_fit
            STATE["split_report"] = None
            STATE["cad_files"] = {}
            STATE["blender_files"] = {}
            if not _has_formwork_zip(spec) and not _is_modular_mold_active(spec):
                _cleanup_stale_formwork_zip()
            if not bool(getattr(spec.bionic, "tensegrity_dual_material", False)):
                _cleanup_stale_tensegrity_zip()
            if preview_path:
                STATE["preview_render_path"] = preview_path
            if preview_url:
                STATE["preview_render_url"] = preview_url

            if mesh is not None and meta_copy.get("faces", 0) > 0:
                if copy_stl_from_tmp:
                    orig_stl = meta_copy.get("stl_path")
                    # Ensure OUTPUT_DIR/latest_bionic.* & latest_stress.ply reflect the live mesh without mutating caller dicts
                    for fname_key, dst_name in (("stl_path", "latest_bionic.stl"), ("obj_path", "latest_bionic.obj")):
                        src = meta_copy.get(fname_key)
                        if src and Path(src).is_file() and Path(src).parent != OUTPUT_DIR:
                            dst = OUTPUT_DIR / dst_name
                            dst.write_bytes(Path(src).read_bytes())
                            meta_copy[fname_key] = str(dst)
                    if orig_stl:
                        tmp_ply = Path(orig_stl).parent / "latest_stress.ply"
                        if tmp_ply.is_file() and tmp_ply.parent != OUTPUT_DIR:
                            (OUTPUT_DIR / "latest_stress.ply").write_bytes(tmp_ply.read_bytes())

                STATE["latest_mesh"] = mesh
                STATE["mesh_key"] = _mesh_cache_key(spec)
                STATE["solver_meta"] = meta_copy
                STATE["print_report"] = dict(print_report or {})
                ts = f"{time.monotonic():.2f}_{id(mesh)}"
                STATE["stl_url"] = f"/outputs/latest_bionic.stl?t={ts}"
                STATE["stress_ply_url"] = f"/outputs/latest_stress.ply?t={ts}"
                if fem_tuple is not None:
                    fem_res, dims = fem_tuple
                    STATE["cached_fem"] = {"fem_res": fem_res, "dims": dims, "key": _fem_cache_key(spec)}
                    STATE["fem_preview_url"] = f"/outputs/latest_fem_preview.ply?t={ts}"
                STATE["active_stage"] = 4
                STATE["stage_status"] = {"layout": "ready", "fem": "ready", "mesh": "ready", "print_prep": "ready"}
            else:
                STATE["latest_mesh"] = None
                STATE["mesh_key"] = None
                STATE["solver_meta"] = meta_copy
                STATE["print_report"] = dict(print_report or {})
                STATE["stl_url"] = None
                STATE["stress_ply_url"] = None
                STATE["active_stage"] = 1
                STATE["stage_status"] = {"layout": "ready", "fem": "pending", "mesh": "pending", "print_prep": "pending"}
            STATE["state_version"] += 1


def _move_results(folder: Path, meta: Dict[str, Any]) -> None:
    """The files of a finished loop become those of the project: only now, when it is sure that the loop has the last word (caller holds PIPELINE_LOCK)."""
    if not folder.is_dir():
        return
    for f in folder.iterdir():
        if f.is_file():
            shutil.copy2(f, OUTPUT_DIR / f.name)

    def moved(v: Any) -> Any:
        if isinstance(v, str) and v.startswith(str(folder)):
            return str(OUTPUT_DIR) + v[len(str(folder)):]
        return {k: moved(q) for k, q in v.items()} if type(v) is dict else [moved(q) for q in v] if type(v) is list else v

    meta.update({k: moved(v) for k, v in meta.items()})


def _prune_ai_jobs_locked(max_keep: int = 50) -> None:
    if len(AI_JOBS) <= max_keep:
        return
    terminal = [jid for jid, job in AI_JOBS.items() if job.get("status") in ("completed", "failed", "cancelled")]
    excess = len(AI_JOBS) - max_keep
    for jid in terminal[:excess]:
        AI_JOBS.pop(jid, None)


def _snapshot_job(job: Dict[str, Any]) -> Dict[str, Any]:
    snap = dict(job)
    snap["history"] = list(job.get("history") or [])
    snap["warnings"] = list(job.get("warnings") or [])
    if isinstance(job.get("task"), dict):
        snap["task"] = dict(job["task"])
    return snap


def _is_job_cancelled(job_id: str) -> bool:
    with JOBS_LOCK:
        job = AI_JOBS.get(job_id)
        return bool(job and job.get("cancel_requested"))


def _own_words(wish: str) -> str:
    """What the user wanted from the first word on, for a loop that goes on with a finished design: without it the AI gets "develop this form" and a list of curves."""
    with STATE_LOCK:
        rows, at = {v.get("version_id"): v for v in STATE.get("version_history") or []}, STATE.get("current_version_id")
    said: List[str] = []
    while at in rows and len(said) < 12:
        v = rows.pop(at)
        if v.get("kind") != "branch" and str(v.get("prompt") or "").strip():
            said.append(str(v["prompt"]).strip())
        at = v.get("parent_version_id")
    if not said:
        return wish
    first, later = said[-1], said[-2::-1]
    if guess_lang(first) == "en":
        return f"THE IDEA OF THE USER FROM THE BEGINNING: “{first}”." + (f" Then the user asked: {'; '.join(later)}." if later else "") + f" NOW: {wish}"
    return f"POMYSŁ UŻYTKOWNIKA OD POCZĄTKU: „{first}”." + (f" Potem prosił: {'; '.join(later)}." if later else "") + f" TERAZ: {wish}"


@app.post("/api/ai/start_job", tags=["AI & Media"])
def api_start_ai_job(req: StartAIJobRequest) -> Dict[str, Any]:
    job_id = f"job_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    ref_paths = _resolve_refs_http(req.reference_ids)

    status_info = ai_router.get_status()
    norm_prov = ai_router._normalize_provider(req.provider)
    ag_info = next(
        (p for p in (status_info.get("providers") or []) if isinstance(p, dict) and p.get("id") == "antigravity_mcp"),
        {},
    )
    if norm_prov == "antigravity_mcp" and not ag_info.get("direct_cli_available"):
        render_info = None
        if req.refine:
            try:
                render_info = _ensure_preview_render(include_zones=True, tag="antigravity_ctx")
            except Exception:
                render_info = None
        with STATE_LOCK:
            cur_spec_ag = STATE["current_spec"].model_copy(deep=True) if req.refine else None
        task = ai_router.dispatch_antigravity_task(
            user_prompt=req.prompt,
            model_name=req.model_name or "auto_hybrid",
            effort=req.effort,
            max_iterations=req.max_iterations,
            force_full_iterations=req.force_full_iterations,
            refine=req.refine,
            current_spec=cur_spec_ag,
            reference_images=ref_paths,
            current_render_path=render_info["preview_path"] if render_info else None,
            critic_provider=req.critic_provider,
            critic_model=req.critic_model,
            design_preferences=req.design_preferences,
        )
        job_obj = {
            "job_id": job_id,
            "status": "awaiting_antigravity",
            "step": f"Zadanie wysłane do skrzynki Antigravity MCP ({task['task_id']})",
            "current_iter": 0,
            "max_iterations": req.max_iterations,
            "history": [],
            "task": task,
            "warnings": [
                f"Zadanie '{task['task_id']}' czeka w skrzynce Antigravity MCP (`biotopo_get_pending_task`). "
                "Powiedz w czacie Antigravity: 'Wykonaj pending task w biotopo-studio'."
            ],
        }
        with JOBS_LOCK:
            AI_JOBS[job_id] = job_obj
            _prune_ai_jobs_locked()
            snap = _snapshot_job(job_obj)
        with STATE_LOCK:
            STATE["ai_warning"] = snap["warnings"][0]
            STATE["state_version"] += 1
        _record_activity(
            f"🤖 Wysłano zadanie pętli do Antigravity MCP ({task['task_id']})",
            state="info",
            source="antigravity_mcp",
            set_active=False,
        )
        return snap

    start = _project_now()
    init_spec = start["spec"] if req.refine else None
    last_mark = {"mark": start["mark"]}                              # the project as the loop left it; anything else on the screen is the work of the user
    job_obj: Dict[str, Any] = {
        "job_id": job_id,
        "status": "running",
        "step": "Inicjalizacja pętli projektowej...",
        "current_iter": 0,
        "max_iterations": max(1, min(8, int(req.max_iterations))),
        "history": [],
        "latest_preview_url": None,
        "best_iteration": None,
        "best_so_far_spec": None,
        "paused": False,
        "steer_queue": [],
        "error": None,
        "warnings": [],
        "kept_yours": False,
    }
    final_dir = OUTPUT_DIR / f"_loop_{job_id}"

    def _yours() -> bool:
        """Has the user changed the project since the loop last touched it? From then on the loop only keeps its rounds."""
        if not job_obj["kept_yours"] and _project_now()["mark"] != last_mark["mark"]:
            with JOBS_LOCK:
                job_obj["kept_yours"] = True
            _record_activity("✋ Zmieniłeś projekt w trakcie, więc została Twoja wersja. Rundy czekają na liście.", state="running", source=norm_prov, message_en="✋ You changed the project meanwhile, so your version stayed. The rounds wait in the list.")
        return bool(job_obj["kept_yours"])

    with JOBS_LOCK:
        AI_JOBS[job_id] = job_obj
        _prune_ai_jobs_locked()
        initial_snap = _snapshot_job(job_obj)
    with STATE_LOCK:
        named = STATE["current_spec"].project_name if req.refine else ""
    begin_rounds(job_id, {"prompt": req.prompt, "project_name": named, "max_iterations": job_obj["max_iterations"], "provider": norm_prov, "model_name": req.model_name})

    def _worker() -> None:
        try:
            _record_activity(f"🤖 {norm_prov}: start pętli projektowej...", state="running", source=norm_prov)

            def on_prog(p: Dict[str, Any]) -> None:
                step_txt = p.get("step", job_obj["step"])
                with JOBS_LOCK:
                    if job_obj.get("cancel_requested"):
                        raise DesignCancelledError("Anulowano przez użytkownika")
                    job_obj["step"] = step_txt
                    job_obj["current_iter"] = int(p.get("current_iter", job_obj["current_iter"]))
                _record_activity(f"🤖 {norm_prov}: {step_txt}", state="running", source=norm_prov)

            def on_iter_done(rec, best_spec, best_mesh, best_sm, best_pr, best_bf, best_fem_tuple=None) -> None:
                _yours()                                             # before the round is told to the screen
                with JOBS_LOCK:
                    if job_obj.get("cancel_requested"):
                        raise DesignCancelledError("Anulowano przez użytkownika")
                    job_obj["history"].append(rec)
                    job_obj["latest_preview_url"] = rec.get("preview_url")
                    best_no = rec.get("best_so_far_iteration") or rec.get("iteration")
                    job_obj["best_iteration"] = best_no
                    try:
                        job_obj["best_so_far_spec"] = best_spec.model_dump()
                    except Exception:
                        pass
                    hist_copy = list(job_obj["history"])
                note_rounds(job_id, history=hist_copy, best_iteration=best_no, kept_yours=job_obj["kept_yours"])       # before the next round: the program may not live to see its end
                shown = next((h for h in hist_copy if h.get("iteration") == best_no), rec)       # the body on the screen is the best one, so its number and picture too
                with PIPELINE_LOCK:
                    if _is_job_cancelled(job_id):
                        raise DesignCancelledError("Anulowano przez użytkownika")
                    if _yours():
                        return
                    _apply_iter_result_to_state(
                        spec=best_spec,
                        mesh=best_mesh,
                        solver_meta=best_sm,
                        print_report=best_pr,
                        bed_fit=best_bf,
                        fem_tuple=best_fem_tuple,
                        provider_label=f"{norm_prov}:{req.model_name or 'default'} (iter {shown['iteration']}/{job_obj['max_iterations']})",
                        preview_path=shown.get("preview_path"),
                        preview_url=shown.get("preview_url"),
                        history=hist_copy,
                        warning_msg=None,
                        copy_stl_from_tmp=True,
                    )
                    last_mark["mark"] = _project_now()["mark"]

            def _is_job_paused() -> bool:
                with JOBS_LOCK:
                    cur = AI_JOBS.get(job_id)
                    return bool(cur and cur.get("paused") and not cur.get("cancel_requested"))

            def _consume_steer_note() -> str:
                with JOBS_LOCK:
                    cur = AI_JOBS.get(job_id)
                    if not cur:
                        return ""
                    q = cur.get("steer_queue") or []
                    if not q:
                        return ""
                    cur["steer_queue"] = []
                    return "\n".join(str(x).strip() for x in q if str(x).strip())

            res = run_iterative_design(
                router=ai_router,
                user_prompt=_own_words(req.prompt) if req.refine else req.prompt,
                output_dir=OUTPUT_DIR,
                job_id=job_id,
                provider=norm_prov,
                model_name=req.model_name,
                effort=req.effort,
                max_iterations=req.max_iterations,
                force_full_iterations=req.force_full_iterations,
                refine_existing=req.refine,
                initial_spec=init_spec,
                reference_image_paths=ref_paths,
                critic_provider=req.critic_provider,
                critic_model=req.critic_model,
                critic_effort=req.critic_effort,
                architect_provider=req.architect_provider,
                architect_model=req.architect_model,
                stop_at_stage=req.stop_at_stage,
                design_preferences=req.design_preferences,
                on_progress=on_prog,
                on_iteration_complete=on_iter_done,
                on_iteration_body=lambda rec, made: keep_round(job_id, rec, made),
                cancel_check=lambda: _is_job_cancelled(job_id),
                pause_check=_is_job_paused,
                steer_consumer=_consume_steer_note,
                output_lock=PIPELINE_LOCK,
                settle_spec=lambda s: _settle_check(s, by_ai=True),
                check_later=lambda s: int(req.stop_at_stage) >= 3 and _final_check_wanted(s),
                final_dir=final_dir,
                still_wanted=lambda: not _yours(),
            )
            warn_str = " | ".join(res.get("warnings") or []) or None
            with PIPELINE_LOCK:
                if _is_job_cancelled(job_id):
                    raise DesignCancelledError("Anulowano przez użytkownika")
                if not _yours():
                    _move_results(final_dir, res["solver_meta"])
                    _apply_iter_result_to_state(
                        spec=res["best_spec"],
                        mesh=res["mesh"],
                        solver_meta=res["solver_meta"],
                        print_report=res["print_report"],
                        bed_fit=res["bed_fit"],
                        fem_tuple=res.get("fem_tuple"),
                        provider_label=res["provider_summary"],
                        preview_path=res.get("final_preview_path"),
                        preview_url=res.get("final_preview_url"),
                        history=res["history"],
                        warning_msg=warn_str,
                        copy_stl_from_tmp=False,
                    )
                    if int(req.stop_at_stage) >= 3 and res["mesh"] is not None and STATE.get("latest_mesh") is res["mesh"] and _final_check_wanted(res["best_spec"]):
                        with JOBS_LOCK:
                            job_obj["step"] = "Sprawdzam wytrzymałość gotowej bryły..."
                        _check_built_body(res["best_spec"], res["mesh"])      # the same check as for every other body: the loop judged coarser ones, without buckling
                    if (req.design_preferences or {}).get("own_settings"):
                        say_settings(req.design_preferences["own_settings"])
            with JOBS_LOCK:
                if job_obj.get("cancel_requested"):
                    job_obj["status"] = "cancelled"
                    job_obj["step"] = "Anulowano przez użytkownika"
                else:
                    job_obj["best_iteration"] = res["best_iteration"]
                    job_obj["final_preview_url"] = res.get("final_preview_url")
                    job_obj["architect_plan"] = res.get("architect_plan")
                    job_obj["warnings"] = res.get("warnings") or []
                    job_obj["step"] = f"Zakończono (wybrano iterację #{res['best_iteration']}/{len(res['history'])})"
                    job_obj["status"] = "completed"
                done = job_obj["status"] == "completed"
            _record_activity(f"✅ {norm_prov}: {job_obj['step']}" if done else f"⛔ {norm_prov}: anulowano przez użytkownika", state="ready" if done else "cancelled", source=norm_prov)      # never under JOBS_LOCK: the state asks for the jobs, so both would wait for ever
        except DesignCancelledError:
            with JOBS_LOCK:
                job_obj["status"] = "cancelled"
                job_obj["step"] = "Anulowano przez użytkownika"
            _record_activity(f"⛔ {norm_prov}: anulowano przez użytkownika", state="cancelled", source=norm_prov)
        except Exception as exc:
            with JOBS_LOCK:
                if job_obj.get("cancel_requested"):
                    job_obj["status"] = "cancelled"
                    job_obj["step"] = "Anulowano przez użytkownika"
                else:
                    job_obj["status"] = "failed"
                    job_obj["error"] = str(exc)
                    job_obj["step"] = f"Błąd pętli AI: {exc}"
                gone = job_obj["status"] == "cancelled"
            _record_activity(f"⛔ {norm_prov}: anulowano przez użytkownika" if gone else f"❌ {norm_prov}: błąd pętli AI — {exc}", state="cancelled" if gone else "error", source=norm_prov)

    def _run() -> None:
        try:
            _worker()
        finally:
            shutil.rmtree(final_dir, ignore_errors=True)
            with JOBS_LOCK:
                end = {k: job_obj.get(k) for k in ("status", "best_iteration", "error", "kept_yours")}
                end["history"] = list(job_obj["history"])
            note_rounds(job_id, **end)

    t = threading.Thread(target=_run, name=f"biotopo-{job_id}", daemon=True)
    t.start()
    return initial_snap


@app.get("/api/ai/job/{job_id}", tags=["AI & Media"])
def api_get_ai_job(job_id: str) -> Dict[str, Any]:
    with JOBS_LOCK:
        job = AI_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Nieznane zadanie AI")
        return _snapshot_job(job)


@app.post("/api/ai/job/{job_id}/cancel", tags=["AI & Media"])
def api_cancel_ai_job(job_id: str) -> Dict[str, Any]:
    task_id_to_cancel: Optional[str] = None
    with JOBS_LOCK:
        job = AI_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Nieznane zadanie AI")
        was_ag = job.get("status") == "awaiting_antigravity"
        if was_ag and isinstance(job.get("task"), dict):
            task_id_to_cancel = job["task"].get("task_id")
        job["cancel_requested"] = True
        if job.get("status") in ("running", "awaiting_antigravity"):
            job["status"] = "cancelled"
            job["step"] = "Anulowano przez użytkownika"
        res = {"status": job["status"], "job_id": job_id, "step": job["step"]}
    if task_id_to_cancel:
        pt = ai_router.get_pending_task()
        if isinstance(pt, dict) and pt.get("task_id") == task_id_to_cancel and pt.get("status") in ("pending", "in_progress"):
            ai_router.complete_pending_task(status="cancelled", notes="Anulowano przez użytkownika")
        with STATE_LOCK:
            STATE["ai_warning"] = None
            STATE["state_version"] += 1
    _record_activity("⛔ Anulowano zadanie AI", state="cancelled", source="studio")
    return res


@app.post("/api/ai/job/{job_id}/pause", tags=["AI & Media"])
def api_pause_ai_job(job_id: str) -> Dict[str, Any]:
    with JOBS_LOCK:
        job = AI_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Nieznane zadanie AI")
        if job.get("status") == "running":
            job["paused"] = True
            job["step"] = "Wstrzymano (Pause & Steer)..."
        return {"ok": True, "job_id": job_id, "paused": bool(job.get("paused")), "status": job.get("status")}


@app.post("/api/ai/job/{job_id}/resume", tags=["AI & Media"])
def api_resume_ai_job(job_id: str) -> Dict[str, Any]:
    with JOBS_LOCK:
        job = AI_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Nieznane zadanie AI")
        job["paused"] = False
        if job.get("status") == "running":
            job["step"] = "Wznawianie pętli projektowej..."
        return {"ok": True, "job_id": job_id, "paused": False, "status": job.get("status")}


@app.post("/api/ai/job/{job_id}/steer", tags=["AI & Media"])
async def api_steer_ai_job(job_id: str, request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        body = {}
    instruction = str((body or {}).get("instruction") or "").strip()
    if not instruction:
        raise HTTPException(status_code=400, detail="Brak treści wskazówki (instruction).")
    resume = bool((body or {}).get("resume", True))
    with JOBS_LOCK:
        job = AI_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Nieznane zadanie AI")
        q = job.setdefault("steer_queue", [])
        q.append(instruction)
        if resume:
            job["paused"] = False
        return {"ok": True, "job_id": job_id, "queued": len(q), "paused": bool(job.get("paused"))}


@app.post("/api/ai/job/{job_id}/restore_best", tags=["AI & Media"])
def api_restore_best_ai_job(job_id: str) -> Dict[str, Any]:
    with JOBS_LOCK:
        job = AI_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Nieznane zadanie AI")
        best_raw = job.get("best_so_far_spec")
        best_iter = job.get("best_iteration")
    if not isinstance(best_raw, dict):
        raise HTTPException(status_code=404, detail="Brak zapisanej iteracji Best-So-Far dla tego zadania.")
    spec = BionicSpec.model_validate(best_raw)
    with PIPELINE_LOCK, STATE_LOCK:
        _settle_check(spec, by_ai=True)
        _invalidate_for_spec(spec)
        STATE["state_version"] += 1
        sv = STATE["state_version"]
    return {"ok": True, "job_id": job_id, "best_iteration": best_iter, "state_version": sv, "spec": spec.model_dump()}


def _project_file_path(project_id: str) -> Path:
    safe = "".join(ch for ch in str(project_id) if ch.isalnum() or ch in ("-", "_")).strip()
    if not safe:
        raise HTTPException(status_code=400, detail="Nieprawidłowy identyfikator projektu")
    return PROJECTS_DIR / f"{safe}.biotop.json"


def _project_thumb_path(project_id: str) -> Path:
    safe = "".join(ch for ch in str(project_id) if ch.isalnum() or ch in ("-", "_")).strip()
    if not safe:
        raise HTTPException(status_code=400, detail="Nieprawidłowy identyfikator projektu")
    return PROJECTS_DIR / f"{safe}.thumb.png"


def _list_saved_projects() -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for p in sorted(PROJECTS_DIR.glob("*.biotop.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            spec = data.get("spec") or {}
            bionic = spec.get("bionic") or {}
            meta = data.get("solver_meta") or {}
            pid = str(data.get("id") or p.name.replace(".biotop.json", ""))
            has_thumb = _project_thumb_path(pid).is_file()
            items.append({
                "id": pid,
                "name": data.get("name") or spec.get("project_name") or p.stem,
                "saved_at": data.get("saved_at") or "",
                "active_stage": int(data.get("active_stage") or 4),
                "design_scope": bionic.get("design_scope", "conceptual"),
                "print_structure_mode": bionic.get("print_structure_mode", "auto"),
                "bio_pattern": bionic.get("bio_pattern", "trabecular_bone"),
                "construction_mode": bionic.get("construction_mode", "solid_shell"),
                "construction_modes_mix": bionic.get("construction_modes_mix", []),
                "material": spec.get("material", "pa12_cf"),
                "bounds_mm": spec.get("bounding_box_mm") or spec.get("domain_bounds_mm", [0, 0, 0]),
                "faces": meta.get("faces", 0),
                "provider_label": data.get("provider_label", ""),
                "has_thumbnail": has_thumb,
                "thumbnail_url": f"/api/projects/{pid}/thumbnail" if has_thumb else None,
            })
        except Exception:
            continue
    return items


def _clean_split(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Settings of a split from a project file: only known fields with sensible values, the rest is left out."""
    out: Dict[str, Any] = {}
    for k, v in raw.items():
        if k not in PrintPrepRequest.model_fields or k in ("spec", "skeleton"):
            continue
        try:
            got = getattr(PrintPrepRequest.model_validate({k: v}), k)
        except ValidationError:
            continue
        out[k] = [q.model_dump(exclude_none=True) if isinstance(q, BaseModel) else q for q in got] if isinstance(got, list) else got.model_dump(exclude_none=True) if isinstance(got, BaseModel) else got
        if k == "bone_core" and got is None:
            del out[k]
    return out


class SaveProjectRequest(BaseModel):
    name: Optional[str] = None
    spec: Optional[Dict[str, Any]] = None
    project_id: Optional[str] = None
    overwrite: bool = False
    thumbnail_data_url: Optional[str] = None
    split: Optional[Dict[str, Any]] = Field(default=None, description="Ustawienia podziału z pliku projektu, gdy podziału jeszcze nie policzono")


@app.get("/api/printer_profiles", tags=["Druk 3D & Profile"])
def api_list_printer_profiles() -> Dict[str, Any]:
    return {
        "printer_presets": list_all_printer_profiles(WORKSPACE_DIR / "workspace"),
    }


@app.get("/api/printer_profiles/{profile_id}", tags=["Druk 3D & Profile"])
def api_get_printer_profile(profile_id: str) -> Dict[str, Any]:
    prof = get_printer_profile(profile_id, WORKSPACE_DIR / "workspace")
    if prof is None:
        raise HTTPException(status_code=404, detail=f"Nieznany profil drukarki: {profile_id}")
    return {"profile": prof}


@app.post("/api/printer_profiles", tags=["Druk 3D & Profile"])
def api_save_printer_profile(profile: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        saved = save_custom_printer_profile(profile, WORKSPACE_DIR / "workspace")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "profile": saved,
        "printer_presets": list_all_printer_profiles(WORKSPACE_DIR / "workspace"),
    }


@app.post("/api/printer_profiles/{profile_id}/calibrate", tags=["Druk 3D & Profile"])
def api_calibrate_printer_profile(
    profile_id: str,
    measurements: Dict[str, Any] = Body(default={}),
) -> Dict[str, Any]:
    ws_dir = WORKSPACE_DIR / "workspace"
    if not profile_id or profile_id == "custom":
        raise HTTPException(
            status_code=400,
            detail="Najpierw zapisz własny profil drukarki przed zapisaniem kalibracji Reality Bridge.",
        )
    existing = get_printer_profile(profile_id, ws_dir)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Nieznany profil drukarki: {profile_id}")

    with STATE_LOCK:
        cur_spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
    default_wall = float(
        getattr(cur_spec.bionic, "cortical_shell_mm", 0.0)
        or compute_wall_from_perimeters(float(existing.get("default_nozzle_mm", 0.4)), 4)
    )
    nom_wall = float(measurements.get("nominal_wall_mm") or default_wall)
    nom_span = float(measurements.get("nominal_span_mm") or 60.0)

    calibration_report = compute_reality_calibration(
        measurements or {},
        nominal_wall_mm=nom_wall,
        nominal_span_mm=nom_span,
    )
    try:
        updated_profile = calibrate_printer_profile(profile_id, calibration_report, workspace_dir=ws_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "status": "ok",
        "profile_id": profile_id,
        "profile": updated_profile,
        "calibration": updated_profile.get("reality_calibration", calibration_report),
        "calibration_report": calibration_report,
        "reality_calibration": updated_profile.get("reality_calibration", calibration_report),
        "printer_presets": list_all_printer_profiles(ws_dir),
    }


@app.delete("/api/printer_profiles/{profile_id}", tags=["Druk 3D & Profile"])
def api_delete_printer_profile(profile_id: str) -> Dict[str, Any]:
    ok = delete_custom_printer_profile(profile_id, WORKSPACE_DIR / "workspace")
    if not ok:
        raise HTTPException(status_code=404, detail="Nie znaleziono własnego profilu lub jest to profil wbudowany")
    return {
        "deleted": profile_id,
        "printer_presets": list_all_printer_profiles(WORKSPACE_DIR / "workspace"),
    }


@app.get("/api/projects", tags=["Projekty"])
def api_list_projects() -> Dict[str, Any]:
    return {"projects": _list_saved_projects()}


@app.post("/api/projects/save", tags=["Projekty"])
def api_save_project(req: Optional[SaveProjectRequest] = Body(default=None)) -> Dict[str, Any]:
    with STATE_LOCK:
        if req and req.spec:
            try:
                spec_obj: BionicSpec = BionicSpec.model_validate(req.spec)
            except ValidationError as exc:
                msg_pl, msg_en = _format_spec_validation_error(exc)
                _record_activity(f"❌ {msg_pl}", state="error", source="validator", message_en=f"❌ {msg_en}")
                raise HTTPException(status_code=422, detail=msg_pl) from exc
        else:
            spec_obj = STATE["current_spec"]
        raw_name = (req.name.strip() if req and req.name else "") or spec_obj.project_name or "Projekt_BIOTOP"
        slug = "".join(ch if (ch.isalnum() or ch in ("-", "_")) else "_" for ch in raw_name).strip("_")[:48] or "projekt"
        req_pid = (req.project_id.strip() if req and req.project_id else "")
        overwrite = bool(getattr(req, "overwrite", False)) if req else False
        if req_pid and overwrite:
            pid = "".join(ch for ch in req_pid if ch.isalnum() or ch in ("-", "_")).strip() or slug
        elif overwrite:
            existing_pid: Optional[str] = None
            for item in _list_saved_projects():
                if item.get("name") == raw_name or item.get("id") == slug:
                    existing_pid = str(item["id"])
                    break
            pid = existing_pid or slug
        else:
            ts = int(time.time())
            pid = f"{slug}_{ts}"
            seq = 2
            while _project_file_path(pid).exists():
                pid = f"{slug}_{ts}_{seq}"
                seq += 1
        spec_dump = spec_obj.model_dump()
        payload = {
            "id": pid,
            "name": raw_name,
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "active_stage": int(STATE.get("active_stage", 4)),
            "provider_label": STATE.get("last_provider", "saved"),
            "spec": spec_dump,
            **({"split": {k: v for k, v in kept.items() if k != "project"}} if (kept := _split_settings(spec_obj) or (_clean_split(req.split) if req and req.split else None)) else {}),
            "solver_meta": {
                "faces": STATE.get("solver_meta", {}).get("faces", 0),
                "structural_label": STATE.get("solver_meta", {}).get("structural_label", ""),
            },
        }
        # Atomic write: a crash or a full disk must not leave a truncated project behind
        dst = _project_file_path(pid)
        tmp = dst.with_name(f".{dst.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, dst)
        finally:
            tmp.unlink(missing_ok=True)
        if req and req.thumbnail_data_url and req.thumbnail_data_url.startswith("data:image/png;base64,"):
            try:
                b64 = req.thumbnail_data_url.split(",", 1)[1]
                raw_png = base64.b64decode(b64, validate=True)
                if 32 <= len(raw_png) <= 2_500_000:
                    _project_thumb_path(pid).write_bytes(raw_png)
            except Exception:
                pass
        STATE["active_project_id"] = pid
        STATE["active_project_name"] = raw_name
    return {"saved": pid, "name": raw_name, "projects": _list_saved_projects()}


@app.get("/api/projects/{project_id}/thumbnail", tags=["Projekty"])
def api_get_project_thumbnail(project_id: str) -> FileResponse:
    tp = _project_thumb_path(project_id)
    if not tp.is_file():
        raise HTTPException(status_code=404, detail="Brak miniatury projektu")
    return FileResponse(tp, media_type="image/png")


@app.post("/api/projects/{project_id}/open", tags=["Projekty"])
def api_open_project(project_id: str) -> Dict[str, Any]:
    p = _project_file_path(project_id)
    if not p.is_file():
        raise HTTPException(status_code=404, detail="Nie znaleziono zapisanego projektu")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "spec" not in data:
            raise ValueError("Brak sekcji spec w pliku projektu")
        spec = BionicSpec.model_validate(data["spec"])
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Uszkodzony lub niepoprawny plik projektu: {exc}") from exc
    stage = data.get("active_stage")
    target_stage = max(1, min(4, stage if isinstance(stage, int) else 4))
    spec = _settle_check(spec, own_choice=True)
    with PIPELINE_LOCK, _former_body_back():
        _need_body(spec)                                             # refused here: nothing has changed, the former project keeps its name
        with STATE_LOCK:                                             # until it is open: a failure on the way must not leave this design under the name of the former project, where a save would overwrite it
            STATE["active_project_id"] = STATE["active_project_name"] = None
        res = _run_to_stage(spec, target_stage=target_stage, provider_label=f"Projekt: {data.get('name', spec.project_name)}", force_reset=True)
        with STATE_LOCK:
            _forget_versions()
            STATE["active_project_id"] = str(data.get("id") or project_id)
            STATE["active_project_name"] = str(data.get("name") or spec.project_name)
            kept = data.get("split")
            STATE["split_settings"] = {**_clean_split(kept), "project": spec.project_name, "shape": _shape_key(spec)} if isinstance(kept, dict) else None
            verdict = (STATE.get("solver_meta") or {}).get("verdict") or {}
    name = str(data.get("name") or spec.project_name)                # the headline speaks about the project on the screen, not about the last one
    _record_activity(f"📂 Otwarto projekt „{name}”. " + (verdict.get("pl") or "Gotowej bryły jeszcze nie sprawdzono."), state="ready", source="ui",
                     message_en=f"📂 Opened the project “{name}”. " + (verdict.get("en") or "The finished body has not been checked yet."))
    res.update({k: v for k, v in _state_response().items() if k in ("activity_log", "activity_version", "active_operation", "state_version")})
    res["active_project_id"] = STATE["active_project_id"]
    res["active_project_name"] = STATE["active_project_name"]
    with STATE_LOCK:
        res["split_settings"] = _split_settings(spec)
    return res


@app.delete("/api/projects/{project_id}", tags=["Projekty"])
def api_delete_project(project_id: str) -> Dict[str, Any]:
    p = _project_file_path(project_id)
    if not p.is_file():
        raise HTTPException(status_code=404, detail="Nie znaleziono projektu")
    p.unlink()
    tp = _project_thumb_path(project_id)
    if tp.is_file():
        tp.unlink()
    with STATE_LOCK:
        if STATE.get("active_project_id") == project_id:
            STATE["active_project_id"] = None
            STATE["active_project_name"] = None
    return {"deleted": project_id, "projects": _list_saved_projects()}


@app.get("/api/project/export_bundle", tags=["Projekty"])
def api_export_project_bundle() -> StreamingResponse:
    """Paczka projektu: `.biotop.json`, pliki STL i reszta. Bryła z pliku jedzie w środku (`bodies/`), więc paczkę otworzy inny komputer: POST /api/project/import_bundle."""
    from biotopo.engine.external_body import save_body
    from biotopo.engine.project_package import add_bodies

    with STATE_LOCK:
        spec_obj: BionicSpec = STATE["current_spec"].model_copy(deep=True)
        shown_body = STATE.get("latest_mesh") if spec_obj.external_body is not None and STATE.get("external_body_id") == spec_obj.external_body.body_id else None
        safe_stem = _safe_download_stem(spec_obj.project_name)
        safe_cad = re.sub(r"[^A-Za-z0-9_.-]+", "_", spec_obj.project_name).strip("_") or "Bionic_Part"
        solver_meta = dict(STATE.get("solver_meta") or {})
        stl_raw = solver_meta.get("stl_path")
        obj_raw = solver_meta.get("obj_path")
        preview_raw = STATE.get("preview_render_path")
        split_report = dict(STATE["split_report"]) if isinstance(STATE.get("split_report"), dict) else None
        cad_files = dict(STATE.get("cad_files") or {})
        blender_files = dict(STATE.get("blender_files") or {})
        summary = {
            "project_name": spec_obj.project_name,
            "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "active_stage": int(STATE.get("active_stage", 1)),
            "solver_meta": solver_meta,
            "print_report": STATE.get("print_report", {}),
            "bed_fit": STATE.get("bed_fit"),
        }
        old = STATE["stage_status"].get("mesh") == "stale"                   # the files on the disk are of the project before the change
        if old:
            summary.update(solver_meta={}, print_report={}, bed_fit=None, body="stale")
        spec_json = json.dumps(spec_obj.model_dump(), ensure_ascii=False, indent=2)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{safe_stem}.biotop.json", spec_json)
        if spec_obj.external_body is not None:                       # the project itself has only the fingerprint of the body
            if shown_body is not None:
                save_body(shown_body, _bodies_dir())
            if add_bodies(zf, spec_obj.external_body, _bodies_dir()):
                zf.writestr("BRAK_BRYLY_NO_BODY.txt", "W tej paczce nie ma bryły z pliku, bo program nie ma już jej zapisu. Na innym komputerze trzeba ją wczytać jeszcze raz.\n"
                                                      "This package has no body from a file, because the program does not have it stored any more. It has to be imported again on another computer.\n")
        zf.writestr("summary.json", json.dumps(summary, ensure_ascii=False, indent=2, default=str))
        if old:
            zf.writestr("BRYLA_DO_ZBUDOWANIA_BUILD_AGAIN.txt", "Projekt zmienił się po zbudowaniu bryły, więc starej bryły tu nie ma. Otwórz projekt i zbuduj go od nowa.\n"
                                                               "The project has changed since the body was built, so the old body is not here. Open the project and build it again.\n")
        else:
            stl_path = Path(stl_raw) if stl_raw else (OUTPUT_DIR / "latest_bionic.stl")
            if stl_path.is_file():
                zf.write(stl_path, arcname=f"{safe_stem}.stl")
            obj_path = Path(obj_raw) if obj_raw else (OUTPUT_DIR / "latest_bionic.obj")
            if obj_path.is_file():
                zf.write(obj_path, arcname=f"{safe_stem}.obj")
            ply_path = _stress_ply_file()
            if ply_path.is_file():
                zf.write(ply_path, arcname=f"{safe_stem}_stress.ply")
            if preview_raw and Path(preview_raw).is_file():
                zf.write(Path(preview_raw), arcname=f"{safe_stem}_multiview.png")
            fw_zip = OUTPUT_DIR / "formwork_mold.zip"
            if _has_formwork_zip(spec_obj) and fw_zip.is_file():
                zf.write(fw_zip, arcname=f"{safe_stem}_formwork_mold.zip")
            mm_zip = OUTPUT_DIR / "modular_mold_bundle.zip"
            if _is_modular_mold_active(spec_obj) and mm_zip.is_file():
                zf.write(mm_zip, arcname=f"{safe_stem}_modular_mold_bundle.zip")
            if split_report:
                sz_raw = split_report.get("zip_path")
                sz_path = Path(sz_raw) if sz_raw else (OUTPUT_DIR / "latest_split_parts.zip")
                if sz_path.is_file():
                    zf.write(sz_path, arcname=f"{safe_stem}_split_parts.zip")
            fcstd_raw = cad_files.get("fcstd_path")
            fcstd_path = Path(fcstd_raw) if fcstd_raw else (OUTPUT_DIR / f"{safe_cad}.FCStd")
            if fcstd_path.is_file():
                zf.write(fcstd_path, arcname=f"{safe_stem}.FCStd")
            step_raw = cad_files.get("step_path")
            step_path = Path(step_raw) if step_raw else (OUTPUT_DIR / f"{safe_cad}_interfaces.step")
            if step_path.is_file():
                zf.write(step_path, arcname=f"{safe_stem}_interfaces.step")
            blend_raw = blender_files.get("blend_path")
            blend_path = Path(blend_raw) if blend_raw else (OUTPUT_DIR / f"{safe_cad}.blend")
            if blend_path.is_file():
                zf.write(blend_path, arcname=f"{safe_stem}.blend")
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{safe_stem}.biotop.zip"'},
    )


@app.post("/api/project/import_bundle", tags=["Projekty"])
def api_import_project_bundle(file: UploadFile = File(..., description="Paczka .biotop.zip")) -> Dict[str, Any]:
    """Otwiera paczkę `.biotop.zip` z `GET /api/project/export_bundle`, także z bryłą z pliku. Gdy się nie uda, obecny projekt zostaje bez zmian.

    Odcisk bryły musi się zgadzać, a jej szczelność i kawałki program sprawdza od nowa.
    """
    from biotopo.engine.external_body import BodyError, save_body
    from biotopo.engine.project_package import MAX_PACKAGE_BYTES, read_package, record_of

    name = Path(str(file.filename or "paczka.biotop.zip")).name
    size = file.file.seek(0, os.SEEK_END)
    file.file.seek(0)
    if size > MAX_PACKAGE_BYTES:
        raise HTTPException(status_code=413, detail={"pl": f"Paczka jest za duża (ponad {MAX_PACKAGE_BYTES // 1048576} MB). Obecny projekt został bez zmian.", "en": f"The package is too large (over {MAX_PACKAGE_BYTES // 1048576} MB). The present project has not changed."})
    with PIPELINE_LOCK:
        try:
            spec, stage, bodies = read_package(file.file, _bodies_dir())
            records = {}
            if spec.external_body is not None and spec.external_body.body_id in bodies:
                records[spec.external_body.body_id] = record_of(bodies[spec.external_body.body_id], spec.external_body)
        except BodyError as exc:
            raise HTTPException(status_code=422, detail={"pl": exc.pl, "en": exc.en}) from exc
        except MemoryError as exc:
            raise HTTPException(status_code=413, detail={"pl": "Za mało pamięci na bryłę z tej paczki. Obecny projekt został bez zmian.", "en": "Not enough memory for the body in this package. The present project has not changed."}) from exc
        for mesh in bodies.values():
            save_body(mesh, _bodies_dir())
        for ident, facts in records.items():
            path = _bodies_dir() / f"{ident}.info.json"
            if not path.is_file():                                   # imported here before: its own record knows more
                path.write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
        if spec.external_body is not None:
            _prune_bodies(keep=spec.external_body.body_id)
        with STATE_LOCK:                                             # before the build: see api_open_project
            STATE["active_project_id"] = STATE["active_project_name"] = None
        res = _run_to_stage(_settle_check(spec, own_choice=True), target_stage=stage, provider_label=f"Plik: {name[:80]}", force_reset=True)
        with STATE_LOCK:
            _forget_versions()
    _record_activity(f"📂 Otwarto paczkę projektu „{spec.project_name}”", state="ready", source="ui", message_en=f"📂 Opened the project package “{spec.project_name}”")
    res.update({k: v for k, v in _state_response().items() if k in ("activity_log", "activity_version", "active_operation", "state_version", "active_project_id", "active_project_name")})
    return res


def _default_variant_strategies(base_spec: BionicSpec) -> List[Dict[str, Any]]:
    cur_mode = getattr(base_spec.bionic, "construction_mode", "solid_shell")
    mode_b = "skeletal_truss" if cur_mode == "geodesic_diagrid" else "geodesic_diagrid"
    return [
        {
            "id": "A",
            "label": "A: Monokok Żebrowany",
            "construction_mode": "ribbed_monocoque",
            "construction_modes_mix": [],
            "bio_pattern": "plant_venation",
            "bionic_flair": 0.65,
        },
        {
            "id": "B",
            "label": "B: Geodezyjny Diagrid / Kratownica" if mode_b == "geodesic_diagrid" else "B: Szkieletowa Kratownica 3D",
            "construction_mode": mode_b,
            "construction_modes_mix": [],
            "bio_pattern": "voronoi_truss",
            "bionic_flair": 0.80,
        },
        {
            "id": "C",
            "label": "C: Auto-Supreme Hybryda 3D",
            "construction_mode": "auto_supreme",
            "construction_modes_mix": ["ribbed_monocoque", "tension_membrane", "skeletal_truss"],
            "bio_pattern": "auto_supreme",
            "bionic_flair": 0.90,
        },
    ]


def _render_variant_cards_batch(
    batch_id: str,
    strategies: List[Dict[str, Any]],
    base_spec: BionicSpec,
    mesh_quality: str,
    resolution_preset: str,
    t_batch: float,
    ga_report: Optional[Dict[str, Any]] = None,
    breeding_report: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Render fast draft cards + multiview PNGs for a list of variant strategies and persist in VARIANT_BATCHES."""
    batch_dir = VARIANTS_DIR / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    cards: List[Dict[str, Any]] = []
    stored_specs: Dict[str, Dict[str, Any]] = {}
    seen_vids: set[str] = set()

    for idx, strat in enumerate(strategies):
        vid = re.sub(r"[^A-Za-z0-9_-]+", "", str(strat.get("id") or chr(65 + idx))) or chr(65 + idx)
        if vid in seen_vids:
            vid = f"{vid}_{idx + 1}"
        seen_vids.add(vid)
        v_label = str(strat.get("label") or f"Wariant {vid}")
        pre_spec = strat.get("_pre_spec")
        src_spec = pre_spec if isinstance(pre_spec, BionicSpec) else base_spec
        restore_src = base_spec if ga_report is not None else src_spec
        orig_quality = restore_src.bionic.mesh_quality
        orig_hw = restore_src.bionic.hardware_profile
        orig_cad = restore_src.bionic.exact_cad_booleans

        v_spec = src_spec.model_copy(deep=True)
        b_dict = v_spec.model_dump()
        if strat.get("construction_mode"):
            b_dict["bionic"]["construction_mode"] = strat["construction_mode"]
        if "construction_modes_mix" in strat:
            b_dict["bionic"]["construction_modes_mix"] = list(strat.get("construction_modes_mix") or [])
        if strat.get("bio_pattern"):
            b_dict["bionic"]["bio_pattern"] = strat["bio_pattern"]
        if strat.get("bionic_flair") is not None:
            b_dict["bionic"]["bionic_flair"] = float(strat["bionic_flair"])
        if strat.get("spatial_freedom") is not None:
            b_dict["bionic"]["spatial_freedom"] = float(strat["spatial_freedom"])
        b_dict["bionic"]["mesh_quality"] = mesh_quality
        b_dict["bionic"]["hardware_profile"] = resolution_preset
        b_dict["bionic"]["exact_cad_booleans"] = False
        try:
            v_spec = BionicSpec.model_validate(b_dict)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Niepoprawna konfiguracja wariantu '{vid}': {exc}") from exc

        v_dir = batch_dir / f"variant_{vid}"
        v_dir.mkdir(parents=True, exist_ok=True)
        v_fem_res, v_dims = run_fem_analysis_and_optimization(v_spec, _initial_x_3d=strat.get("_seed_x3d"))
        v_fem_metrics = build_fem_metrics(v_spec, v_fem_res, *v_dims, genetic_report=ga_report)
        v_mesh, v_meta = generate_bionic_mesh(v_spec, v_dir, cached_fem=(v_fem_res, *v_dims))
        v_meta_merged = {**v_fem_metrics, **v_meta}
        v_print = analyze_3d_printability(
            v_mesh,
            v_spec,
            solver_meta=v_meta_merged,
            workspace_dir=WORKSPACE_DIR / "workspace",
        )
        v_bed = _apply_conceptual_bed_fit(v_spec, analyze_bed_fit(v_mesh, v_spec.bionic.printer_bed_mm))

        spec_eff = apply_effective_load_direction(v_spec)
        prev_path = v_dir / "preview.png"
        render_multiview_sheet(
            v_mesh,
            prev_path,
            project_name=f"{v_spec.project_name} ({vid})",
            meta={**v_meta_merged, **v_print},
            zones=spec_eff.zones,
            strokes=spec_eff.strokes,
        )

        sel_spec_dict = v_spec.model_dump()
        sel_spec_dict["bionic"]["mesh_quality"] = orig_quality
        sel_spec_dict["bionic"]["hardware_profile"] = orig_hw
        sel_spec_dict["bionic"]["exact_cad_booleans"] = orig_cad
        (v_dir / "spec.json").write_text(json.dumps(sel_spec_dict, ensure_ascii=False, indent=2), encoding="utf-8")

        card = {
            "id": vid,
            "label": v_label,
            "construction_mode": v_spec.bionic.construction_mode,
            "construction_modes_mix": list(v_spec.bionic.construction_modes_mix),
            "bio_pattern": v_spec.bionic.bio_pattern,
            "bionic_flair": round(float(v_spec.bionic.bionic_flair), 2),
            "preview_url": f"/outputs/variants/{batch_id}/variant_{vid}/preview.png",
            "stl_url": f"/outputs/variants/{batch_id}/variant_{vid}/latest_bionic.stl",
            "metrics": {
                "mass_g": v_print.get("selected_mass_g"),
                "mass_reduction_pct": v_print.get("mass_reduction_vs_envelope_pct"),
                "safety_factor": v_meta_merged.get("safety_factor"),
                "max_vm_mpa": v_meta_merged.get("max_von_mises_mpa"),
                "first_eigenfreq_hz": v_meta_merged.get("first_eigenfreq_hz"),
                "buckling_load_factor": v_meta_merged.get("buckling_load_factor"),
                "stability_ok": v_meta_merged.get("stability_ok"),
                "overhang_pct": v_print.get("best_orientation_overhang_pct"),
                "print_time_min": v_print.get("estimated_print_time_min"),
                "cost_pln": v_print.get("selected_cost_pln"),
                "thin_wall_pct": v_print.get("thin_wall_pct"),
                "wall_thickness_ok": v_print.get("wall_thickness_ok"),
                "connected_components": v_meta_merged.get("connected_components"),
                "is_watertight": v_print.get("is_watertight"),
                "fits_bed": v_bed.get("fits_on_bed"),
            },
            "spec": sel_spec_dict,
        }
        cards.append(card)
        stored_specs[vid] = sel_spec_dict

    batch_payload: Dict[str, Any] = {
        "batch_id": batch_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_s": round(time.perf_counter() - t_batch, 2),
        "variants": cards,
        "specs": stored_specs,
        "genetic_report": ga_report,
        "breeding_report": breeding_report,
    }
    with VARIANTS_LOCK:
        VARIANT_BATCHES[batch_id] = batch_payload
        if len(VARIANT_BATCHES) > MAX_VARIANT_BATCHES_ON_DISK:
            oldest_key = next(iter(VARIANT_BATCHES))
            if oldest_key != batch_id:
                VARIANT_BATCHES.pop(oldest_key, None)
        _prune_old_variant_batches(max_keep=MAX_VARIANT_BATCHES_ON_DISK, keep_batch_id=batch_id)

    return batch_payload


def _resolve_variant_spec_for_breed(
    batch_id: Optional[str],
    variant_id: Optional[str],
    explicit_spec: Optional[Dict[str, Any]],
) -> BionicSpec:
    """Resolve a parent BionicSpec from explicit payload, VARIANT_BATCHES, or disk variant folder."""
    if explicit_spec is not None:
        return BionicSpec.model_validate(explicit_spec)
    if not variant_id:
        raise HTTPException(status_code=400, detail="Podaj `variant_id_a` i `variant_id_b` (lub jawne `spec_a` i `spec_b`).")
    clean_vid = re.sub(r"[^A-Za-z0-9_-]+", "", str(variant_id))
    clean_batch = re.sub(r"[^A-Za-z0-9_-]+", "", str(batch_id)) if batch_id else None

    spec_dict: Optional[Dict[str, Any]] = None
    with VARIANTS_LOCK:
        if clean_batch and clean_batch in VARIANT_BATCHES:
            spec_dict = VARIANT_BATCHES[clean_batch].get("specs", {}).get(clean_vid)
        elif not clean_batch and VARIANT_BATCHES:
            last_batch = list(VARIANT_BATCHES.values())[-1]
            clean_batch = str(last_batch.get("batch_id") or "")
            spec_dict = last_batch.get("specs", {}).get(clean_vid)
    if spec_dict is None and clean_batch:
        disk_spec = VARIANTS_DIR / clean_batch / f"variant_{clean_vid}" / "spec.json"
        if disk_spec.is_file():
            spec_dict = json.loads(disk_spec.read_text(encoding="utf-8"))
    if spec_dict is None:
        raise HTTPException(
            status_code=404,
            detail=f"Nie znaleziono wariantu '{variant_id}' w paczce '{batch_id or 'latest'}'.",
        )
    return BionicSpec.model_validate(spec_dict)


@app.post("/api/variants/generate", tags=["Galeria Wariantów"])
def api_variants_generate(req: VariantsGenerateRequest) -> Dict[str, Any]:
    """Generate 3 isolated A/B/C structural variants in fast draft mode without overwriting STATE."""
    t_batch = time.perf_counter()
    with PIPELINE_LOCK:
        prompt_txt = (req.prompt or "").strip()
        with STATE_LOCK:
            base_spec = (req.spec or STATE["current_spec"]).model_copy(deep=True)
        if req.from_prompt or (not base_spec.zones and not base_spec.strokes and prompt_txt):
            if not prompt_txt:
                raise HTTPException(
                    status_code=400,
                    detail="Wpisz opis nowego projektu w polu promptu, aby wygenerować warianty.",
                )
            ref_paths = _resolve_refs_http(req.reference_ids)
            base_spec, _used_prov, _warn = ai_router.generate_spec(
                prompt_txt,
                provider=req.provider or "heuristic",
                current_spec=None,
                model_name=req.model_name,
                refine=False,
                effort=req.effort,
                image_paths=ref_paths,
            )
        elif not base_spec.zones and not base_spec.strokes:
            raise HTTPException(
                status_code=400,
                detail="Model jest pusty — wpisz opis projektu w prompt lub wczytaj wzorzec, aby wygenerować warianty.",
            )

        ga_report: Optional[Dict[str, Any]] = None
        if req.use_genetic:
            ga_out = run_genetic_topology_evolution(base_spec, return_top_k=3)
            ga_report = ga_out.get("genetic_report")
            strategies = [
                {
                    "id": f"GA{idx + 1}",
                    "label": f"GA #{idx + 1}: {entry['bio_pattern']} ({entry['optimizer_method']}, fit={entry['fitness']:.1f})",
                    "_pre_spec": entry["spec"],
                    "_seed_x3d": entry.get("xphys_3d"),
                    "_ga_fitness": entry.get("fitness"),
                }
                for idx, entry in enumerate(ga_out.get("top_specs", [])[:3])
            ]
        else:
            strategies = list(req.variants or _default_variant_strategies(base_spec))[:3]
        if not strategies:
            raise HTTPException(status_code=400, detail="Brak definicji wariantów do wygenerowania.")

        batch_id = f"var_{uuid.uuid4().hex[:8]}"
        batch_payload = _render_variant_cards_batch(
            batch_id=batch_id,
            strategies=strategies,
            base_spec=base_spec,
            mesh_quality=req.mesh_quality,
            resolution_preset=req.resolution_preset,
            t_batch=t_batch,
            ga_report=ga_report,
        )
        return {
            "batch_id": batch_id,
            "elapsed_s": batch_payload["elapsed_s"],
            "variants": batch_payload["variants"],
            "genetic_report": ga_report,
        }


@app.post("/api/variants/breed", tags=["Galeria Wariantów"])
def api_variants_breed(req: VariantsBreedRequest) -> Dict[str, Any]:
    """Crossbreed two variants from VARIANT_BATCHES (or explicit specs) into 3 hybrid offspring cards."""
    t_batch = time.perf_counter()
    with PIPELINE_LOCK:
        spec_a = _resolve_variant_spec_for_breed(
            req.batch_id, req.variant_id_a or req.variant_a, req.spec_a
        )
        spec_b = _resolve_variant_spec_for_breed(
            req.batch_id, req.variant_id_b or req.variant_b, req.spec_b
        )
        breed_out = breed_variants(spec_a, spec_b, weight_a=float(req.weight_a))
        offspring = breed_out.get("offspring") or []
        breeding_report = breed_out.get("breeding_report") or {}

        strategies = [
            {
                "id": str(entry.get("id") or f"child_{idx + 1}"),
                "label": str(entry.get("label") or f"Potomek {idx + 1}"),
                "_pre_spec": entry["spec"],
                "_seed_x3d": entry.get("xphys_3d"),
            }
            for idx, entry in enumerate(offspring)
        ]
        batch_id = f"breed_{uuid.uuid4().hex[:8]}"
        batch_payload = _render_variant_cards_batch(
            batch_id=batch_id,
            strategies=strategies,
            base_spec=spec_a,
            mesh_quality=req.mesh_quality,
            resolution_preset=req.resolution_preset,
            t_batch=t_batch,
            breeding_report=breeding_report,
        )
        return {
            "batch_id": batch_id,
            "elapsed_s": batch_payload["elapsed_s"],
            "variants": batch_payload["variants"],
            "breeding_report": breeding_report,
        }


@app.get("/api/variants/latest", tags=["Galeria Wariantów"])
def api_variants_latest() -> Dict[str, Any]:
    with VARIANTS_LOCK:
        if not VARIANT_BATCHES:
            return {"batch_id": None, "variants": []}
        last_batch = list(VARIANT_BATCHES.values())[-1]
        return {
            "batch_id": last_batch["batch_id"],
            "elapsed_s": last_batch["elapsed_s"],
            "variants": last_batch["variants"],
        }


@app.post("/api/variants/select", tags=["Galeria Wariantów"])
def api_variants_select(req: VariantSelectRequest) -> Dict[str, Any]:
    """Apply a generated variant to STATE and optionally rebuild in HD Stage 4."""
    clean_batch = re.sub(r"[^A-Za-z0-9_-]+", "", req.batch_id)
    clean_vid = re.sub(r"[^A-Za-z0-9_-]+", "", req.variant_id)
    spec_dict: Optional[Dict[str, Any]] = None
    with VARIANTS_LOCK:
        batch = VARIANT_BATCHES.get(clean_batch)
        if batch:
            spec_dict = batch.get("specs", {}).get(clean_vid)
    if spec_dict is None:
        disk_spec = VARIANTS_DIR / clean_batch / f"variant_{clean_vid}" / "spec.json"
        if disk_spec.is_file():
            try:
                spec_dict = json.loads(disk_spec.read_text(encoding="utf-8"))
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Uszkodzony plik spec.json wariantu {clean_vid}: {exc}") from exc
    if spec_dict is None:
        raise HTTPException(status_code=404, detail=f"Nie znaleziono wariantu {req.variant_id} w paczce {req.batch_id}")

    chosen = _settle_check(BionicSpec.model_validate(spec_dict), by_ai=True)
    if req.run_hd:
        chosen.bionic.mesh_quality = req.target_quality
        chosen.bionic.exact_cad_booleans = True

    return _run_to_stage(
        chosen,
        target_stage=4 if req.run_hd else 1,
        provider_label=f"Galeria Wariantów ({clean_vid})",
        force_reset=True,
        same_project=True,
    )


@app.post("/api/server/shutdown", tags=["System & Schematy"])
def api_server_shutdown() -> Dict[str, Any]:
    """Gracefully shut down the BIOTOP server after sending the HTTP response."""
    def _delayed_exit() -> None:
        time.sleep(0.35)
        if sys.platform == "win32":
            try:
                signal.raise_signal(signal.SIGINT)
            except Exception:
                os._exit(0)
        else:
            os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(5.0)
        os._exit(0)  # an open connection or a running calculation must not keep a "closed" program alive

    threading.Thread(target=_delayed_exit, daemon=True).start()
    return {"status": "shutting_down", "message": "Serwer BIOTOP zostanie zamknięty."}


@app.post("/api/import_subscription_json", tags=["Specyfikacja & Presety"])
def api_import_subscription_json(req: ImportJsonRequest) -> Dict[str, Any]:
    spec, parse_err = ai_router.extract_json_spec_with_error(req.json_text)
    if spec is None:
        raise HTTPException(
            status_code=400,
            detail=f"Nie udało się odczytać poprawnego JSON BionicSpec: {parse_err or 'brak obiektu JSON'}",
        )
    _need_body(spec)
    with STATE_LOCK:
        prev_vid = STATE.get("current_version_id")
        prev_spec = STATE["current_spec"].model_copy(deep=True) if (req.as_refinement and prev_vid) else None
        prev_meta = dict(STATE.get("solver_meta") or {}) if (req.as_refinement and prev_vid) else None

    spec = _enforce_active_inbox_preferences(spec, is_patch=bool(req.as_refinement), provider_label=req.provider_label)
    if req.own_settings:
        spec = hold(spec, req.own_settings)
        if req.stop_at_stage >= 3 and not req.as_refinement:
            spec = to_own_size(spec, req.own_settings, time.monotonic())
        spec.design_choices = chosen_keys(flat(req.own_settings), overrides=True)
    _settle_check(spec, by_ai=not req.from_file, own_choice=req.from_file)
    val = validate_bionic_spec(spec)
    val["formatted"] = format_validation_feedback(val)
    invalid_spec = not bool(val.get("ok", True))
    if invalid_spec and req.strict:
        raise HTTPException(
            status_code=422,
            detail={"message": "Specyfikacja nie przeszła walidacji (strict).", "validation": val},
        )
    ai_warn: Optional[str] = None
    if invalid_spec:
        first_err = "; ".join(str(e) for e in (val.get("errors") or [])[:2])
        ai_warn = f"⚠️ Wynik ze specyfikacji z błędami walidacji — nie traktuj liczb jako wiarygodnych. {first_err}"

    stage = max(1, min(4, req.stop_at_stage))
    src = _source_from_provider_label(req.provider_label)
    _record_activity(
        f"🤖 {req.provider_label}: budowanie modelu '{spec.project_name}' (do Etapu {stage})...",
        state="running",
        source=src,
    )
    try:
        with PIPELINE_LOCK:
            _run_to_stage(
                spec,
                target_stage=stage,
                provider_label=req.provider_label,
                ai_warning=ai_warn,
                force_reset=not req.as_refinement,
            )
            if req.own_settings:
                say_settings(req.own_settings)
            with STATE_LOCK:
                final_spec = STATE["current_spec"].model_copy(deep=True)
            ver_entry = _record_version_snapshot(
                kind="webchat_refine" if req.as_refinement else "webchat_generate",
                prompt=(req.prompt_note or spec.description or spec.project_name).strip(),
                spec=final_spec,
                parent_version_id=prev_vid if req.as_refinement else None,
                prev_spec=prev_spec,
                prev_meta=prev_meta,
            )
        _record_activity(
            f"✅ Zastosowano model '{spec.project_name}' ({req.provider_label}, Etap {stage})",
            state="ready",
            source=src,
        )
        res = _state_response()
        res["version_entry"] = ver_entry
        if ver_entry.get("diff_from_parent") is not None:
            res["diff"] = ver_entry.get("diff_from_parent")
        return res
    except Exception as exc:
        _record_activity(f"❌ Błąd ładowania modelu ({req.provider_label}): {exc}", state="error", source=src)
        raise


@app.post("/api/open_blender", tags=["Eksport & CAD"])
def api_open_blender(launch_gui: bool = True) -> Dict[str, Any]:
    _record_activity("🎨 Eksport projektu do Blendera (.blend)...", state="running", source="cad")
    try:
        with PIPELINE_LOCK:
            with STATE_LOCK:
                need_mesh, _ = _mesh_needs_rebuild_locked()
            if need_mesh:
                _run_stage3_mesh()
            with STATE_LOCK:
                spec = STATE["current_spec"].model_copy(deep=True)
                stl_path = Path(STATE["solver_meta"]["stl_path"])
            res = blender_bridge.build_blender_scene(spec, stl_path, OUTPUT_DIR, install_user_integration=True)
            with STATE_LOCK:
                STATE["blender_files"] = dict(res)
                STATE["state_version"] += 1
        if launch_gui and res.get("blend_path"):
            launch_res = blender_bridge.launch_gui(Path(res["blend_path"]))
            res["gui"] = launch_res
        _record_activity("✅ Wyeksportowano scenę Blendera (.blend)", state="ready", source="cad")
        return res
    except Exception as exc:
        _record_activity(f"❌ Błąd eksportu do Blendera: {exc}", state="error", source="cad")
        raise


@app.post("/api/open_freecad", tags=["Eksport & CAD"])
def api_open_freecad(launch_gui: bool = True) -> Dict[str, Any]:
    _record_activity("📐 Eksport projektu do FreeCAD (.FCStd/.STEP)...", state="running", source="cad")
    try:
        with PIPELINE_LOCK:
            with STATE_LOCK:
                need_mesh, _ = _mesh_needs_rebuild_locked()
            if need_mesh:
                _run_stage3_mesh()
            with STATE_LOCK:
                spec = STATE["current_spec"].model_copy(deep=True)
                stl_path = Path(STATE["solver_meta"]["stl_path"])
            res = freecad_bridge.build_cad_project(spec, stl_path, OUTPUT_DIR, install_user_integration=True)
            with STATE_LOCK:
                STATE["cad_files"] = dict(res)
                STATE["state_version"] += 1
        if launch_gui and res.get("fcstd_path"):
            launch_res = freecad_bridge.launch_gui(Path(res["fcstd_path"]))
            res["gui"] = launch_res
        _record_activity("✅ Wyeksportowano projekt FreeCAD (.FCStd/.STEP)", state="ready", source="cad")
        return res
    except Exception as exc:
        _record_activity(f"❌ Błąd eksportu do FreeCAD: {exc}", state="error", source="cad")
        raise


def _ensure_cached_fem_data() -> Tuple[BionicSpec, Any, Tuple[int, int, int], Any]:
    """Return active spec, solved FEMResult, grid dims, and world FEM bounds (running Stage 2 if needed)."""
    with PIPELINE_LOCK:
        with STATE_LOCK:
            spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
            cached = STATE.get("cached_fem")
            cache_key = _fem_cache_key(spec)
        if spec.external_body is not None:
            raise HTTPException(status_code=409, detail="Wczytana bryła nie ma pól z optymalizacji. Linie sił pojawią się po kontroli gotowej bryły. / A body from a file has no optimiser fields. Force lines appear after the finished-body check.")
        if cached is None or cached.get("key") != cache_key:
            _run_stage2_fem(spec)
            with STATE_LOCK:
                spec = STATE["current_spec"].model_copy(deep=True)
                cached = STATE.get("cached_fem")
        if not cached or not cached.get("fem_res") or not cached.get("dims"):
            raise HTTPException(status_code=500, detail="Brak wyników MES 3D do analizy pól Wolffa.")
        fem_res = cached["fem_res"]
        dims = tuple(int(d) for d in cached["dims"])
        bounds_mm = (getattr(fem_res, "solver_stats", None) or {}).get("fem_bounds") or compute_fem_domain_bounds(spec)
        return spec, fem_res, (dims[0], dims[1], dims[2]), bounds_mm


def _compute_wolff_lines_payload() -> Dict[str, Any]:
    """Force lines: from the finished-body check of the shown body when there is one, else from the Stage 2 optimiser field."""
    with STATE_LOCK:
        lines, here = STATE.get("check_lines"), STATE.get("latest_mesh")
    if isinstance(lines, dict) and here is not None and lines.get("mesh_id") == id(here):
        res = trace_wolff_streamlines(lines["solid"], lines["dirs"], lines["sigmas"], lines["bounds_mm"], max_lines=64)
        return {**res, "dims": list(lines["solid"].shape), "bounds_mm": [list(b) for b in lines["bounds_mm"]], "source": "final_check", "case": lines["case"]}
    spec, fem_res, dims, bounds_mm = _ensure_cached_fem_data()
    pdirs = getattr(fem_res, "principal_dirs", None)
    psigmas = getattr(fem_res, "principal_sigmas", None)
    if pdirs is None or psigmas is None:
        return {
            "lines": [],
            "tension_lines": 0,
            "compression_lines": 0,
            "mean_alignment_score": 0.0,
            "dims": list(dims),
            "bounds_mm": [list(b) for b in bounds_mm],
        }
    res = trace_wolff_streamlines(
        fem_res.xphys.reshape(dims),
        np.asarray(pdirs, dtype=np.float32).reshape(*dims, 3),
        np.asarray(psigmas, dtype=np.float32).reshape(*dims, 3),
        bounds_mm,
    )
    res["dims"] = list(dims)
    res["bounds_mm"] = [[round(float(b[0]), 3), round(float(b[1]), 3)] for b in bounds_mm]
    return res


def _ensure_latest_mesh_for_export() -> Tuple[BionicSpec, Any, Dict[str, Any]]:
    """Ensure Stage 3 mesh exists for the active spec and return (spec, mesh, solver_meta)."""
    with PIPELINE_LOCK:
        with STATE_LOCK:
            need_mesh, _ = _mesh_needs_rebuild_locked()
        if need_mesh:
            _run_stage3_mesh()
        with STATE_LOCK:
            spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
            mesh = STATE.get("latest_mesh")
            solver_meta = dict(STATE.get("solver_meta") or {})
        if mesh is None:
            raise HTTPException(status_code=404, detail="Brak wygenerowanej siatki 3D.")
        return spec, mesh, solver_meta


class PlateStressMapRequest(BaseModel):
    cut_skylights: bool = False
    stress_threshold_mpa: Optional[float] = Field(default=None, ge=0.0)
    max_area_pct: float = Field(default=25.0, ge=0.0, le=75.0)
    recalculate: bool = False
    local_frame: bool = False
    strokes: Optional[List[str]] = None
    z_range_mm: Optional[Tuple[float, float]] = None
    box_mm: Optional[Tuple[Tuple[float, float, float], Tuple[float, float, float]]] = None
    cell_m: Optional[float] = Field(default=None, gt=0.0)
    name: str = "plate"


class TreeSupportRequest(BaseModel):
    project_name: str = "Hala_Podpora_Drzewiasta"
    roof_size_xy_mm: Tuple[float, float] = (200.0, 133.0)
    roof_thickness_mm: float = 1.6
    roof_z_mm: float = 53.0
    trunk_bases_xy: Optional[List[Tuple[float, float]]] = None
    branch_targets_per_tree: Optional[List[List[Tuple[float, float]]]] = None
    branch_split_ratio_z: float = 0.56
    surface_pressure_kpa: float = 4.5
    material_id: str = "reinforced_concrete"
    model_scale: float = 150.0
    target_safety_factor: float = 2.0
    flat_top_roof: bool = True
    scale_model_mode: bool = False
    levels: Optional[List[Dict[str, Any]]] = None
    trunk_shaft_radius_mm: float = 0.0
    trunk_min_wall_mm: float = 0.0
    clearance_zones: Optional[List[Dict[str, Any]]] = None
    node_search_steps: int = Field(default=24, ge=4, le=100)
    apply_to_state: bool = True
    stop_at_stage: int = Field(default=1, ge=1, le=4)


class ArchSupportRequest(BaseModel):
    project_name: str = "Kladka_Luk_Funikularny"
    params: Optional[Dict[str, Any]] = None
    load_patterns: List[str] = Field(default_factory=lambda: ["full", "half_left", "half_right"])
    material_id: str = "reinforced_concrete"
    model_scale: float = Field(default=100.0, ge=1.0, le=500.0)
    target_safety_factor: float = Field(default=2.0, ge=1.0, le=10.0)
    trab_radius_m: float = Field(default=0.13, gt=0.0)
    spacing: float = Field(default=1.45, gt=0.0)
    d_min: float = Field(default=0.45, gt=0.0)
    segments_per_half: int = Field(default=6, ge=2, le=32)
    apply_to_state: bool = True
    stop_at_stage: int = Field(default=1, ge=1, le=4)


class ShellFormfindRequest(BaseModel):
    outline: Optional[List[Tuple[float, float]]] = None
    ellipse: Optional[Tuple[float, float]] = None
    holes: List[Dict[str, Any]] = Field(default_factory=list)
    eyes: List[Dict[str, Any]] = Field(default_factory=list)
    spring_z: Any = 0.0
    crown_z: Optional[float] = None
    n0: Optional[float] = Field(default=None, gt=0.0)
    grid_h: Optional[float] = Field(default=None, gt=0.0)
    thickness: float = Field(default=0.20, gt=0.0)
    gamma_concrete: float = Field(default=25.0, ge=0.0)
    q_uniform: float = 0.0
    soil: Optional[Dict[str, float]] = None
    model_scale: float = Field(default=50.0, ge=1.0, le=500.0)
    apply_to_state: bool = Field(default=False, description="Make the found form the current project: the shell with a rim, arches along openings, supports and loads (whole and halves)")
    project_name: str = "Powloka_Z_Rownowagi"
    material_id: str = "reinforced_concrete"
    live_kpa: float = Field(default=1.0, ge=0.0, le=50.0, description="Snow or another load on the surface for the check [kPa]")
    stop_at_stage: int = Field(default=1, ge=1, le=4)


class BesoFenestrationRequest(BaseModel):
    Lu: float = Field(gt=0.0)
    Lv: float = Field(gt=0.0)
    h: float = Field(gt=0.0)
    thickness: float = Field(gt=0.0)
    E_mpa: float = Field(default=11000.0, gt=0.0)
    nu: float = Field(default=0.2, ge=0.0, lt=0.49)
    gamma: float = Field(default=25.0, ge=0.0)
    physics: Literal["membrane", "plate"] = "membrane"
    supports: List[Dict[str, Any]] = Field(default_factory=list)
    keep_solid: List[Tuple[float, ...]] = Field(default_factory=list)
    force_void: List[Tuple[float, ...]] = Field(default_factory=list)
    load_cases: List[Dict[str, Any]] = Field(default_factory=list)
    void_ratio: float = Field(default=0.35, gt=0.0, lt=0.95)
    rmin: float = Field(default=0.28, gt=0.0)
    er: float = Field(default=0.015, gt=0.0, le=0.2)
    ar_max: float = Field(default=0.02, ge=0.0, le=0.5)
    max_iter: int = Field(default=140, ge=1, le=500)
    symmetric: bool = True
    min_pane_m2: float = Field(default=0.12, ge=0.0)
    min_pane_width: float = Field(default=0.35, ge=0.0)
    penal: float = Field(default=3.0, ge=1.0, le=6.0)


def _vertex_stress_for_mesh(spec: BionicSpec, mesh: Any, cached_fem: Optional[Dict[str, Any]]) -> np.ndarray:
    n_verts = len(getattr(mesh, "vertices", []))
    if n_verts == 0:
        return np.zeros(0, dtype=np.float32)
    if cached_fem and cached_fem.get("fem_res") is not None and cached_fem.get("dims"):
        from scipy.ndimage import map_coordinates

        fem_res = cached_fem["fem_res"]
        dims = tuple(int(d) for d in cached_fem["dims"])
        vm_3d = np.asarray(fem_res.vm_stress, dtype=np.float32).reshape(dims)
        bounds_mm = (getattr(fem_res, "solver_stats", None) or {}).get("fem_bounds") or compute_fem_domain_bounds(spec)
        verts = np.asarray(mesh.vertices, dtype=np.float32)
        (x0, x1), (y0, y1), (z0, z1) = bounds_mm
        nx, ny, nz = dims
        dx = max((float(x1) - float(x0)) / max(nx - 1, 1), 1e-5)
        dy = max((float(y1) - float(y0)) / max(ny - 1, 1), 1e-5)
        dz = max((float(z1) - float(z0)) / max(nz - 1, 1), 1e-5)
        vx = np.clip((verts[:, 0] - float(x0)) / dx, 0.0, max(nx - 1, 0))
        vy = np.clip((verts[:, 1] - float(y0)) / dy, 0.0, max(ny - 1, 0))
        vz = np.clip((verts[:, 2] - float(z0)) / dz, 0.0, max(nz - 1, 0))
        return map_coordinates(vm_3d, np.array([vx, vy, vz]), order=1, mode="nearest").astype(np.float32)
    return np.ones(n_verts, dtype=np.float32)


def _handle_plate_stress_map(
    *,
    cut_skylights: bool = False,
    stress_threshold_mpa: Optional[float] = None,
    max_area_pct: float = 25.0,
    recalculate: bool = False,
    update_max_area: bool = False,
    local_frame: bool = False,
    strokes: Optional[List[str]] = None,
    z_range_mm: Optional[Tuple[float, float]] = None,
    box_mm: Optional[Tuple[Tuple[float, float, float], Tuple[float, float, float]]] = None,
    cell_m: Optional[float] = None,
    name: str = "plate",
) -> Dict[str, Any]:
    with PIPELINE_LOCK:
        if local_frame:
            with STATE_LOCK:
                spec = STATE["current_spec"].model_copy(deep=True)
                mesh = STATE.get("latest_mesh")
                cached_fem = STATE.get("cached_fem")
                state_ver = int(STATE.get("state_version") or 0)
            if mesh is None:
                raise HTTPException(
                    status_code=404,
                    detail="Brak gotowej siatki 3D — uruchom Etap 3, aby wygenerować lokalną mapę naprężeń.",
                )
            eff_thresh = (
                float(stress_threshold_mpa)
                if stress_threshold_mpa is not None
                else getattr(spec.bionic, "fenestration_stress_threshold_mpa", None)
            )
            v_stress = _vertex_stress_for_mesh(spec, mesh, cached_fem)
            try:
                local_res = render_plate_stress_map_local(
                    spec,
                    mesh,
                    v_stress,
                    OUTPUT_DIR,
                    strokes=strokes,
                    z_range_mm=z_range_mm,
                    box_mm=box_mm,
                    cell_m=cell_m,
                    stress_threshold_mpa=eff_thresh,
                    name=name,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            if local_res is None:
                raise HTTPException(
                    status_code=404,
                    detail="Nie udało się wygenerować lokalnej mapy naprężeń dla wybranego filtra.",
                )
            ts = int(time.time() * 100)
            png_p = Path(local_res["png_path"]) if local_res.get("png_path") else None
            json_p = Path(local_res["grid_json_path"]) if local_res.get("grid_json_path") else None
            return {
                **local_res,
                "available": True,
                "local_frame": True,
                "png_url": f"/outputs/{png_p.name}?v={state_ver}_{ts}" if png_p and png_p.is_file() else None,
                "grid_json_url": f"/outputs/{json_p.name}?v={state_ver}_{ts}" if json_p and json_p.is_file() else None,
                "png_base64": base64.b64encode(png_p.read_bytes()).decode("ascii") if png_p and png_p.is_file() else None,
            }
        if cut_skylights or stress_threshold_mpa is not None or recalculate or update_max_area:
            with STATE_LOCK:
                spec = STATE["current_spec"].model_copy(deep=True)
                cur_stage = int(STATE.get("active_stage") or 3)
            if cut_skylights:
                cur_fen = float(getattr(spec.bionic, "bionic_fenestration", 0.0) or 0.0)
                spec.bionic.bionic_fenestration = max(cur_fen, 0.6)
            if stress_threshold_mpa is not None:
                spec.bionic.fenestration_stress_threshold_mpa = float(stress_threshold_mpa)
            if cut_skylights or recalculate or update_max_area:
                spec.bionic.fenestration_max_area_pct = float(max(0.0, min(75.0, float(max_area_pct))))
            if recalculate:
                target_stage = 4 if cur_stage >= 4 else 3
                _run_to_stage(spec, target_stage=target_stage, force_reset=False)
            else:
                with STATE_LOCK:
                    _invalidate_for_spec(spec)
                    STATE["state_version"] += 1

        with STATE_LOCK:
            spec = STATE["current_spec"].model_copy(deep=True)
            mesh = STATE.get("latest_mesh")
            cached_fem = STATE.get("cached_fem")
            state_ver = int(STATE.get("state_version") or 0)

        png_path = OUTPUT_DIR / "latest_plate_stress_top.png"
        json_path = OUTPUT_DIR / "latest_plate_stress_grid.json"
        has_plate = any(st.kind == "plate" and len(st.points) >= 1 for st in spec.strokes)
        if not has_plate:
            raise HTTPException(
                status_code=404,
                detail="Model nie zawiera płyt (stroke kind='plate') — mapa naprężeń płyty niedostępna.",
            )

        eff_thresh = (
            float(stress_threshold_mpa)
            if stress_threshold_mpa is not None
            else getattr(spec.bionic, "fenestration_stress_threshold_mpa", None)
        )
        if mesh is None:
            if not (png_path.is_file() and json_path.is_file()):
                raise HTTPException(
                    status_code=404,
                    detail="Brak gotowej siatki 3D — uruchom Etap 3, aby wygenerować mapę naprężeń płyty.",
                )
        elif not png_path.is_file() or not json_path.is_file() or stress_threshold_mpa is not None or recalculate:
            v_stress = _vertex_stress_for_mesh(spec, mesh, cached_fem)
            rendered = render_plate_stress_map_top(
                spec,
                mesh,
                v_stress,
                OUTPUT_DIR,
                stress_threshold_mpa=eff_thresh,
            )
            if rendered is None:
                raise HTTPException(
                    status_code=404,
                    detail="Nie udało się wygenerować mapy naprężeń płyty dla aktywnego modelu.",
                )

        if not png_path.is_file() or not json_path.is_file():
            raise HTTPException(status_code=404, detail="Brak plików mapy naprężeń płyty.")

        grid_data = json.loads(json_path.read_text(encoding="utf-8"))
        ts = int(time.time() * 100)
        return {
            "available": True,
            "png_path": str(png_path.resolve()),
            "png_url": f"/outputs/latest_plate_stress_top.png?v={state_ver}_{ts}",
            "grid_json_path": str(json_path.resolve()),
            "grid_json_url": f"/outputs/latest_plate_stress_grid.json?v={state_ver}_{ts}",
            "png_base64": base64.b64encode(png_path.read_bytes()).decode("ascii"),
            "grid": grid_data,
            "low_stress_area_pct": grid_data.get("low_stress_area_pct"),
            "threshold_mpa": grid_data.get("stress_threshold_mpa"),
            "bounds_mm": grid_data.get("bounds_mm"),
            "recalculated": bool(recalculate),
            "cut_skylights": bool(cut_skylights),
            "bionic_fenestration": float(getattr(spec.bionic, "bionic_fenestration", 0.0) or 0.0),
            "fenestration_stress_threshold_mpa": getattr(spec.bionic, "fenestration_stress_threshold_mpa", None),
            "fenestration_max_area_pct": float(getattr(spec.bionic, "fenestration_max_area_pct", 25.0) or 25.0),
        }


@app.get("/api/plate_stress_map", tags=["Morfogeneza & Pola"])
def api_get_plate_stress_map(
    cut_skylights: bool = False,
    stress_threshold_mpa: Optional[float] = None,
    max_area_pct: float = 25.0,
    recalculate: bool = False,
) -> Dict[str, Any]:
    """Return top-down plate Von Mises stress PNG & JSON grid (and optionally cut skylights / recalculate)."""
    return _handle_plate_stress_map(
        cut_skylights=cut_skylights,
        stress_threshold_mpa=stress_threshold_mpa,
        max_area_pct=max_area_pct,
        recalculate=recalculate,
        update_max_area=(max_area_pct != 25.0),
    )


@app.post("/api/plate_stress_map", tags=["Morfogeneza & Pola"])
def api_post_plate_stress_map(req: Optional[PlateStressMapRequest] = Body(default=None)) -> Dict[str, Any]:
    """Generate/return top-down or local-frame plate/wall stress map, optionally enabling skylights & recalculating."""
    body = req or PlateStressMapRequest()
    return _handle_plate_stress_map(
        cut_skylights=body.cut_skylights,
        stress_threshold_mpa=body.stress_threshold_mpa,
        max_area_pct=body.max_area_pct,
        recalculate=body.recalculate,
        update_max_area=True,
        local_frame=body.local_frame,
        strokes=body.strokes,
        z_range_mm=body.z_range_mm,
        box_mm=body.box_mm,
        cell_m=body.cell_m,
        name=body.name,
    )


class AuditGeometryRequest(BaseModel):
    voxel_mm: Optional[float] = Field(default=None, gt=0.0)


@app.post("/api/audit/geometry", tags=["Morfogeneza & Pola"])
def api_audit_geometry(req: Optional[AuditGeometryRequest] = Body(default=None)) -> Dict[str, Any]:
    """Run D4 plate continuity and merged stroke pair geometry audit on the active studio mesh."""
    with STATE_LOCK:
        mesh = STATE.get("latest_mesh")
        spec = STATE["current_spec"].model_copy(deep=True)
    if mesh is None or len(getattr(mesh, "faces", [])) == 0:
        raise HTTPException(
            status_code=404,
            detail="Brak gotowej siatki 3D do audytu geometrii (uruchom najpierw Etap 3 lub 4).",
        )
    voxel_mm = req.voxel_mm if req is not None else None
    return audit_geometry(mesh, spec, voxel_mm=voxel_mm)


@app.post("/api/architectural/tree_support", tags=["Specyfikacja & Presety"])
def api_architectural_tree_support(req: Optional[TreeSupportRequest] = Body(default=None)) -> Dict[str, Any]:
    """Generate a 3D graphic-statics equilibrium arboreal support BionicSpec + statics audit."""
    body = req or TreeSupportRequest()
    _record_activity(
        f"🌳 Generowanie drzewiastej podpory równowagi sił '{body.project_name}'...",
        state="running",
        source="studio",
        message_en=f"🌳 Generating force-equilibrium tree support '{body.project_name}'...",
    )
    try:
        if body.levels:
            spec, audit = generate_multilevel_tree_support_spec(
                levels=body.levels,
                trunk_bases_xy=body.trunk_bases_xy,
                project_name=body.project_name,
                trunk_shaft_radius_mm=body.trunk_shaft_radius_mm,
                trunk_min_wall_mm=body.trunk_min_wall_mm,
                clearance_zones=body.clearance_zones,
                material_id=body.material_id,
                model_scale=body.model_scale,
                target_safety_factor=body.target_safety_factor,
                node_search_steps=body.node_search_steps,
                scale_model_mode=body.scale_model_mode,
            )
        else:
            spec, audit = generate_equilibrium_tree_support_spec(
                project_name=body.project_name,
                roof_size_xy_mm=body.roof_size_xy_mm,
                roof_thickness_mm=body.roof_thickness_mm,
                roof_z_mm=body.roof_z_mm,
                trunk_bases_xy=body.trunk_bases_xy,
                branch_targets_per_tree=body.branch_targets_per_tree,
                branch_split_ratio_z=body.branch_split_ratio_z,
                surface_pressure_kpa=body.surface_pressure_kpa,
                material_id=body.material_id,
                model_scale=body.model_scale,
                target_safety_factor=body.target_safety_factor,
                flat_top_roof=body.flat_top_roof,
                scale_model_mode=body.scale_model_mode,
            )
    except (ValueError, KeyError) as exc:
        _record_activity(
            f"❌ Błąd generatora podpory drzewiastej: {exc}",
            state="error",
            source="studio",
            message_en=f"❌ Tree support generator error: {exc}",
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if body.apply_to_state:
        stage = max(1, min(4, int(body.stop_at_stage)))
        _run_to_stage(
            spec,
            target_stage=stage,
            provider_label="tree_statics:graphic_statics_3d",
            force_reset=True,
        )
    _record_activity(
        f"✅ Wygenerowano podporę drzewiastą '{spec.project_name}'",
        state="ready",
        source="studio",
        message_en=f"✅ Generated equilibrium tree support '{spec.project_name}'",
    )
    resp: Dict[str, Any] = {
        "spec": spec.model_dump(),
        "audit": audit,
        "applied_to_state": bool(body.apply_to_state),
    }
    if body.apply_to_state:
        with STATE_LOCK:
            resp["state_version"] = STATE["state_version"]
            resp["active_stage"] = STATE["active_stage"]
    return resp


@app.post("/api/architectural/arch_support", tags=["Specyfikacja & Presety"])
def api_architectural_arch_support(req: Optional[ArchSupportRequest] = Body(default=None)) -> Dict[str, Any]:
    """Generate a funicular arch & deck bridge BionicSpec from shape-dependent self-weight + half-span envelopes."""
    body = req or ArchSupportRequest()
    _record_activity(
        f"🌉 Generowanie łuku funikularnego '{body.project_name}'...",
        state="running",
        source="studio",
        message_en=f"🌉 Generating funicular arch '{body.project_name}'...",
    )
    try:
        spec, audit = generate_arch_support_spec(
            params=body.params,
            load_patterns=tuple(body.load_patterns),
            project_name=body.project_name,
            material_id=body.material_id,
            model_scale=body.model_scale,
            target_safety_factor=body.target_safety_factor,
            trab_radius_m=body.trab_radius_m,
            spacing=body.spacing,
            d_min=body.d_min,
            segments_per_half=body.segments_per_half,
        )
    except (ValueError, KeyError) as exc:
        _record_activity(
            f"❌ Błąd generatora łuku: {exc}",
            state="error",
            source="studio",
            message_en=f"❌ Arch support generator error: {exc}",
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if body.apply_to_state:
        stage = max(1, min(4, int(body.stop_at_stage)))
        _run_to_stage(
            spec,
            target_stage=stage,
            provider_label="arch_statics:funicular_2d",
            force_reset=True,
        )
    _record_activity(
        f"✅ Wygenerowano łuk funikularny '{spec.project_name}'",
        state="ready",
        source="studio",
        message_en=f"✅ Generated funicular arch '{spec.project_name}'",
    )
    resp: Dict[str, Any] = {
        "spec": spec.model_dump(),
        "audit": audit,
        "applied_to_state": bool(body.apply_to_state),
    }
    if body.apply_to_state:
        with STATE_LOCK:
            resp["state_version"] = STATE["state_version"]
            resp["active_stage"] = STATE["active_stage"]
    return resp


@app.post("/api/architectural/shell_formfind", tags=["Specyfikacja & Presety"])
def api_architectural_shell_formfind(req: ShellFormfindRequest) -> Dict[str, Any]:
    """Solve FDM equilibrium shell form with prescribed boundary/opening edge heights."""
    plan_geom: Any = {"ellipse": list(req.ellipse)} if req.ellipse is not None else req.outline
    if plan_geom is None:
        raise HTTPException(status_code=400, detail="Podaj obrys 'outline' (wielokąt w m) albo 'ellipse': [a, b].")
    holes_list: List[Dict[str, Any]] = list(req.holes or [])
    try:
        for eye in req.eyes or []:
            holes_list.append(
                arch_opening(
                    name=str(eye.get("name", "Eye")),
                    center_xy=tuple(eye["center_xy"]),
                    facing_deg=float(eye["facing_deg"]),
                    width=float(eye["width"]),
                    rise=float(eye["rise"]),
                    depth=float(eye["depth"]),
                    spring_z=float(eye.get("spring_z", 0.0)),
                )
            )
        form = solve_shell_form(
            outline=plan_geom,
            holes=holes_list,
            spring_z=req.spring_z,
            crown_z=req.crown_z,
            n0=req.n0,
            grid_h=req.grid_h,
            thickness=req.thickness,
            gamma_concrete=req.gamma_concrete,
            q_uniform=req.q_uniform,
            soil=req.soil,
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    resp: Dict[str, Any] = {
        "summary": form.summary(),
        "primitive": form.primitive(model_scale=req.model_scale),
        "applied_to_state": bool(req.apply_to_state),
    }
    if req.apply_to_state:
        try:
            spec = shell_spec(form, req.project_name, req.material_id, req.model_scale, req.live_kpa)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _run_to_stage(spec, target_stage=req.stop_at_stage, provider_label="shell_formfinding:equilibrium", force_reset=True)
        resp["spec"] = spec.model_dump()
        with STATE_LOCK:
            resp["state_version"], resp["active_stage"] = STATE["state_version"], STATE["active_stage"]
    return resp


@app.post("/api/fenestration/beso", tags=["Morfogeneza & Pola"])
def api_fenestration_beso(req: BesoFenestrationRequest) -> Dict[str, Any]:
    """Run iterative BESO fenestration for a membrane wall or Mindlin bending slab panel."""
    try:
        panel = FenestrationPanel(
            Lu=req.Lu,
            Lv=req.Lv,
            h=req.h,
            thickness=req.thickness,
            E_mpa=req.E_mpa,
            nu=req.nu,
            gamma=req.gamma,
            physics=req.physics,
            supports=req.supports,
            keep_solid=req.keep_solid,
            force_void=req.force_void,
            load_cases=req.load_cases,
        )
        res = beso_fenestration(
            panel,
            void_ratio=req.void_ratio,
            rmin=req.rmin,
            er=req.er,
            ar_max=req.ar_max,
            max_iter=req.max_iter,
            symmetric=req.symmetric,
            min_pane_m2=req.min_pane_m2,
            min_pane_width=req.min_pane_width,
            penal=req.penal,
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    mask_arr = res["mask"]
    return {
        "mask": [[int(v) for v in row] for row in mask_arr.tolist()],
        "shape": res["shape"],
        "h_m": res["h_m"],
        "physics": res["physics"],
        "openings": res["openings"],
        "n_openings": res["n_openings"],
        "void_ratio": res["void_ratio"],
        "void_ratio_target": res["void_ratio_target"],
        "compliance_full": res["compliance_full"],
        "compliance_final": res["compliance_final"],
        "compliance_ratio": res["compliance_ratio"],
        "vm_max_mpa": res["vm_max_mpa"],
        "vm_p99_mpa": res["vm_p99_mpa"],
        "iterations": res["iterations"],
        "warnings": res["warnings"],
    }


@app.get("/api/wolff_lines", tags=["Morfogeneza & Pola"])
def api_wolff_lines() -> Dict[str, Any]:
    """Return 3D RK2 Wolff principal stress streamlines (tension vs compression) for viewport visualization."""
    return _compute_wolff_lines_payload()


@app.get("/api/morpho/growth_frames", tags=["Morfogeneza & Pola"])
def api_morpho_growth_frames() -> Dict[str, Any]:
    """Return quantized FEM morphogenesis optimization keyframes for 3D timeline scrub & playback."""
    _spec, fem_res, dims, bounds_mm = _ensure_cached_fem_data()
    frames = list(getattr(fem_res, "growth_frames", None) or [])
    return serialize_growth_frames_json(frames, dims, bounds_mm)


@app.get("/api/morpho/growth_phase", tags=["Morfogeneza & Pola"])
def api_morpho_growth_phase() -> Dict[str, Any]:
    """Return per-vertex normalized organic growth phase [0..1] (D7 compute_organic_growth_phase) for Living Morphogenesis shader."""
    from biotopo.engine.wolff_fields import compute_organic_growth_phase

    with STATE_LOCK:
        spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
        mesh = STATE.get("latest_mesh")
    if mesh is None or len(getattr(mesh, "vertices", ())) == 0:
        raise HTTPException(status_code=409, detail="Brak gotowej siatki — uruchom Etap 3.")
    verts = np.asarray(mesh.vertices, dtype=np.float32)
    anchors = [z for z in spec.zones if getattr(z, "role", None) in ("anchor", "ground_contact")]
    loads = [z for z in spec.zones if getattr(z, "role", None) == "load"]
    phase = compute_organic_growth_phase(verts, anchors, loads)
    return {
        "status": "ok",
        "vertices": int(len(phase)),
        "growth_phase": _encode_numpy_b64(np.asarray(phase, dtype=np.float32)),
    }


@app.get("/api/specimen_report", response_class=HTMLResponse, tags=["Morfogeneza & Pola"])
def api_specimen_report() -> HTMLResponse:
    """Render a standalone bilingual Living Specimen Report (Karta Okazu) HTML page."""
    with STATE_LOCK:
        spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
        sm = check_choice.told(STATE.get("solver_meta") or {}, STATE.get("latest_mesh") is not None)
        pr = dict(STATE.get("print_report") or {})
        state_ver = int(STATE.get("state_version") or 0)
        preview_raw = STATE.get("preview_render_path")
        latest_mesh = STATE.get("latest_mesh")
    with VARIANTS_LOCK:
        last_batch = list(VARIANT_BATCHES.values())[-1] if VARIANT_BATCHES else None

    preview_b64 = ""
    prev_path = Path(preview_raw) if preview_raw else None
    if (prev_path is None or not prev_path.is_file()) and latest_mesh is not None:
        try:
            fallback_prev = RENDERS_DIR / "specimen_report_preview.png"
            spec_eff = apply_effective_load_direction(spec)
            render_multiview_sheet(
                latest_mesh,
                fallback_prev,
                project_name=spec.project_name,
                meta={**sm, **pr},
                zones=spec_eff.zones,
                strokes=spec_eff.strokes,
            )
            prev_path = fallback_prev
        except Exception:
            prev_path = None
    if prev_path is not None and prev_path.is_file():
        try:
            preview_b64 = base64.b64encode(prev_path.read_bytes()).decode("ascii")
        except Exception:
            preview_b64 = ""

    def _fmt(val: Any, suffix: str = "", default: str = "—") -> str:
        if val is None or val == "":
            return default
        return f"{html_lib.escape(str(val))}{suffix}"

    esc = html_lib.escape
    sf = sm.get("safety_factor")
    target_sf = sm.get("target_safety_factor", spec.optimizer.target_safety_factor)
    max_vm = sm.get("max_von_mises_mpa")
    kt = sm.get("stress_concentration_kt")
    eigen_hz = sm.get("first_eigenfreq_hz")
    buckling = sm.get("buckling_load_factor")
    stability_ok = sm.get("stability_ok")
    mass_g = pr.get("selected_mass_g") or sm.get("mass_g")
    vol_cm3 = pr.get("volume_cm3") or sm.get("volume_cm3")
    mass_red = pr.get("mass_reduction_vs_envelope_pct")
    overhang = pr.get("best_orientation_overhang_pct")
    watertight = pr.get("is_watertight")
    comps = sm.get("connected_components")
    mat_obj = MATERIALS.get(spec.material)
    mat_label = mat_obj.name if mat_obj else spec.material

    vasc = sm.get("vascular_report") if isinstance(sm.get("vascular_report"), dict) else None
    ga_rep = sm.get("genetic_report") if isinstance(sm.get("genetic_report"), dict) else (
        last_batch.get("genetic_report") if isinstance(last_batch, dict) else None
    )
    breed_rep = last_batch.get("breeding_report") if isinstance(last_batch, dict) else None

    if vasc:
        vasc_html = (
            f"<p><strong>Murray's Law Vascular Tree:</strong> Active • "
            f"r<sub>0</sub>={_fmt(vasc.get('trunk_radius_mm'), ' mm')}, "
            f"r<sub>1</sub>={_fmt(vasc.get('branch_radius_mm'), ' mm')}, "
            f"ratio={_fmt(vasc.get('murray_ratio'))} (n={_fmt(vasc.get('murray_exponent'))}), "
            f"branches={_fmt(vasc.get('branch_count'))}, "
            f"channel vol={_fmt(vasc.get('channel_volume_cm3'), ' cm³')}, "
            f"wall guard={_fmt(vasc.get('wall_guard_mm'), ' mm')}</p>"
        )
    else:
        vasc_html = "<p class='muted'>Kanały naczyniowe Murraya nieaktywne / Murray vascular channels inactive.</p>"

    lineage_parts: List[str] = []
    if ga_rep:
        pf = ga_rep.get("pareto_front") or []
        lineage_parts.append(
            f"<p><strong>GA / NSGA-II / MAP-Elites:</strong> evals={_fmt(ga_rep.get('evaluations_count'))}, "
            f"winner={_fmt(ga_rep.get('winner_bio_pattern'))} ({_fmt(ga_rep.get('winner_method'))}), "
            f"fitness={_fmt(ga_rep.get('best_fitness'))}, "
            f"Pareto front={len(pf)} pts, niches={_fmt(ga_rep.get('map_elites_niches_filled'))}</p>"
        )
    if breed_rep:
        lineage_parts.append(
            f"<p><strong>Variant Breeding Lineage:</strong> "
            f"{_fmt((breed_rep.get('parent_a') or {}).get('bio_pattern'))} × "
            f"{_fmt((breed_rep.get('parent_b') or {}).get('bio_pattern'))} "
            f"(w<sub>A</sub>={_fmt(breed_rep.get('weight_a'))}) → winner {_fmt(breed_rep.get('winner_id'))}</p>"
        )
    lineage_html = "".join(lineage_parts) if lineage_parts else "<p class='muted'>Pojedynczy bieg deterministyczny / Single deterministic run.</p>"

    img_block = (
        f"<div class='preview-box'><img src='data:image/png;base64,{preview_b64}' alt='4-view specimen preview'/></div>"
        if preview_b64
        else "<div class='preview-box muted'>Podgląd 4-rzutowy PNG nie został jeszcze wygenerowany / Preview PNG not rendered yet.</div>"
    )
    stab_badge = (
        "<span class='badge ok'>STABLE / STATECZNY</span>"
        if stability_ok is True
        else ("<span class='badge warn'>BUCKLING RISK / RYZYKO WYBOCZENIA</span>" if stability_ok is False else "<span class='badge'>N/A</span>")
    )
    generated_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    html_doc = f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Karta Okazu / Living Specimen Report — {esc(spec.project_name)}</title>
<style>
  :root {{ --bg:#0b1120; --card:#111827; --border:#1f2937; --fg:#f3f4f6; --muted:#9ca3af; --acc:#10b981; --amber:#f59e0b; --cyan:#06b6d4; }}
  body {{ margin:0; padding:28px; background:var(--bg); color:var(--fg); font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; line-height:1.5; }}
  .wrap {{ max-width:1040px; margin:0 auto; }}
  header {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:flex-end; gap:12px; border-bottom:1px solid var(--border); padding-bottom:14px; margin-bottom:20px; }}
  h1 {{ margin:0; font-size:1.55rem; color:#fff; }}
  .sub {{ color:var(--cyan); font-size:0.88rem; margin-top:4px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(175px,1fr)); gap:12px; margin-bottom:18px; }}
  .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:12px 14px; }}
  .kpi .lbl {{ font-size:0.75rem; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }}
  .kpi .val {{ font-size:1.25rem; font-weight:700; margin-top:4px; color:#fff; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:16px 18px; margin-bottom:16px; }}
  .card h2 {{ margin:0 0 10px 0; font-size:1.05rem; color:var(--acc); }}
  .badge {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:0.75rem; font-weight:600; background:#1f2937; color:var(--muted); }}
  .badge.ok {{ background:rgba(16,185,129,.18); color:#34d399; border:1px solid rgba(16,185,129,.4); }}
  .badge.warn {{ background:rgba(245,158,11,.18); color:#fbbf24; border:1px solid rgba(245,158,11,.4); }}
  .preview-box {{ background:#060a14; border:1px solid var(--border); border-radius:10px; padding:10px; text-align:center; margin-bottom:16px; }}
  .preview-box img {{ max-width:100%; height:auto; border-radius:6px; }}
  .muted {{ color:var(--muted); font-size:0.9rem; }}
  footer {{ margin-top:24px; padding-top:14px; border-top:1px solid var(--border); display:flex; flex-wrap:wrap; justify-content:space-between; gap:10px; font-size:0.85rem; color:var(--muted); }}
  a {{ color:var(--cyan); text-decoration:none; }} a:hover {{ text-decoration:underline; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Karta Okazu / Living Specimen Report: {esc(spec.project_name)}</h1>
      <div class="sub">BIOTOP v{esc(__version__)} • {esc(spec.bionic.archetype)} • {esc(spec.bionic.bio_pattern)} / {esc(spec.bionic.construction_mode)} • {esc(mat_label)}</div>
    </div>
    <div>{stab_badge} <span class="badge">v{state_ver} • {esc(generated_utc)}</span></div>
  </header>
  {img_block}
  <div class="grid">
    <div class="kpi"><div class="lbl">Współczynnik bezp. / Safety Factor</div><div class="val">{_fmt(sf)} <span class="muted">(cel {_fmt(target_sf)})</span></div></div>
    <div class="kpi"><div class="lbl">Max Von Mises / Kt</div><div class="val">{_fmt(max_vm, ' MPa')} <span class="muted">/ Kt={_fmt(kt)}</span></div></div>
    <div class="kpi"><div class="lbl">1. Częstotliwość własna / Eigenfreq</div><div class="val">{_fmt(eigen_hz, ' Hz')}</div></div>
    <div class="kpi"><div class="lbl">Wyboczenie / Buckling Factor</div><div class="val">{_fmt(buckling, '×')}</div></div>
    <div class="kpi"><div class="lbl">Masa / Objętość (Mass / Vol)</div><div class="val">{_fmt(mass_g, ' g')} <span class="muted">/ {_fmt(vol_cm3, ' cm³')}</span></div></div>
    <div class="kpi"><div class="lbl">Redukcja masy / Mass Reduction</div><div class="val">{_fmt(mass_red, '%')}</div></div>
    <div class="kpi"><div class="lbl">Zwis / Szczelność (Overhang / WT)</div><div class="val">{_fmt(overhang, '%')} <span class="muted">• WT={_fmt(watertight)} • C={_fmt(comps)}</span></div></div>
  </div>
  <div class="card">
    <h2>Morfologia Naczyniowa &amp; Linia Ewolucyjna / Vascular &amp; Evolutionary Lineage</h2>
    {vasc_html}
    {lineage_html}
    <p class="muted">Zakres / Scope: {esc(str(getattr(spec.bionic, 'design_scope', 'conceptual')))} • Tryb druku / Print mode: {esc(str(getattr(spec.bionic, 'print_structure_mode', 'auto')))} • Profil / Profile: {esc(str(getattr(spec.bionic, 'printer_profile', 'custom')))}</p>
  </div>
  <footer>
    <span>BIOTOP — Stwarzanie Organiczne (CAD &amp; Hex8 FEM 3D)</span>
    <span><a href="https://quantumidea.pl" target="_blank" rel="noopener">QuantumIdea.pl</a> • <a href="https://quantumidea.tech" target="_blank" rel="noopener">QuantumIdea.tech</a></span>
  </footer>
</div>
</body>
</html>"""
    return HTMLResponse(content=html_doc, status_code=200)


@app.get("/api/download/field_npz", tags=["Eksport & CAD"])
def api_download_field_npz() -> FileResponse:
    """Export 3D FEM density, Von Mises stress, and principal stress tensor fields as .biotop.field.npz."""
    spec, fem_res, dims, bounds_mm = _ensure_cached_fem_data()
    with STATE_LOCK:
        solver_meta = dict(STATE.get("solver_meta") or {})
    safe_stem = _safe_download_stem(spec.project_name)
    xphys_3d = fem_res.xphys.reshape(dims)
    vm_3d = fem_res.vm_stress.reshape(dims)
    pdirs_3d = (
        np.asarray(fem_res.principal_dirs, dtype=np.float32).reshape(*dims, 3)
        if getattr(fem_res, "principal_dirs", None) is not None
        else np.zeros((*dims, 3), dtype=np.float32)
    )
    psigmas_3d = (
        np.asarray(fem_res.principal_sigmas, dtype=np.float32).reshape(*dims, 3)
        if getattr(fem_res, "principal_sigmas", None) is not None
        else np.zeros((*dims, 3), dtype=np.float32)
    )
    meta = {
        "project_name": spec.project_name,
        "material": spec.material,
        "dims": list(dims),
        "safety_factor": solver_meta.get("safety_factor"),
        "first_eigenfreq_hz": solver_meta.get("first_eigenfreq_hz"),
        "buckling_load_factor": solver_meta.get("buckling_load_factor"),
        "stability_ok": solver_meta.get("stability_ok"),
    }
    out_path = export_volumetric_field_npz(
        OUTPUT_DIR / "latest_field.biotop.field.npz",
        xphys_3d,
        vm_3d,
        pdirs_3d,
        psigmas_3d,
        bounds_mm,
        meta,
    )
    return FileResponse(out_path, media_type="application/octet-stream", filename=f"{safe_stem}.biotop.field.npz")


@app.get("/api/download/wolff_json", tags=["Eksport & CAD"])
def api_download_wolff_json() -> FileResponse:
    """Export traced 3D Wolff principal stress streamlines as JSON (`biotop_wolff_paths.json`)."""
    payload = _compute_wolff_lines_payload()
    out_path = OUTPUT_DIR / "biotop_wolff_paths.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return FileResponse(out_path, media_type="application/json", filename="biotop_wolff_paths.json")


@app.get("/api/download/skeleton_json", tags=["Eksport & CAD"])
def api_download_skeleton_json() -> FileResponse:
    """Export `biotopo.skeleton.v1` JSON (`latest_skeleton.json`) with sampled curves and clustered nodes."""
    with STATE_LOCK:
        spec = STATE.get("current_spec")
        mesh = STATE.get("latest_mesh")
        solver_meta = dict(STATE.get("solver_meta") or {})
        safe_stem = _safe_download_stem(spec.project_name) if spec is not None else "biotopo"

        old = STATE["stage_status"].get("mesh") == "stale"

    if spec is not None and mesh is not None and old:
        raise HTTPException(status_code=409, detail="Projekt zmienił się po zbudowaniu bryły. Zbuduj ją od nowa (Etap 3). / The project has changed since the body was built. Build it again (Stage 3).")
    if spec is None or mesh is None:
        raise HTTPException(
            status_code=404,
            detail="Brak gotowej siatki 3D lub specyfikacji do wygenerowania skeleton.json (uruchom Etap 3).",
        )

    skel_path = OUTPUT_DIR / "latest_skeleton.json"
    if not skel_path.is_file():
        from biotopo.engine.bionic_sdf import _build_skeleton_payload, _measure_stroke_radius_audit

        work_spec = apply_effective_load_direction(spec)
        audit_mesh = (
            mesh.metadata.get("cast_part_mesh")
            if isinstance(getattr(mesh, "metadata", None), dict) and mesh.metadata.get("cast_part_mesh") is not None
            else mesh
        )
        voxel_mm = float(solver_meta.get("voxel_size_mm") or 2.0)
        stroke_radius_audit = _measure_stroke_radius_audit(audit_mesh, work_spec)
        payload = _build_skeleton_payload(work_spec, voxel_mm, stroke_radius_audit)
        skel_path.parent.mkdir(parents=True, exist_ok=True)
        skel_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    return FileResponse(skel_path, media_type="application/json", filename=f"{safe_stem}_skeleton.json")


@app.get("/api/download/organ_recipe_zip", tags=["Eksport & CAD"])
def api_download_organ_recipe_zip() -> FileResponse:
    """Export multi-material Organ-Fabrication bundle ZIP (cortical_skin.stl, core_body.stl, wolff_fiber_paths.json, organ_recipe.json)."""
    spec, mesh, solver_meta = _ensure_latest_mesh_for_export()
    wolff_data = _compute_wolff_lines_payload()
    zip_path = export_organ_recipe_bundle(spec, mesh, OUTPUT_DIR, solver_meta, wolff_data)
    safe_stem = _safe_download_stem(spec.project_name)
    return FileResponse(zip_path, media_type="application/zip", filename=f"{safe_stem}_organ_recipe_bundle.zip")


@app.get("/api/download/calibration_coupons_stl", tags=["Eksport & CAD"])
def api_download_calibration_coupons_stl(profile_id: Optional[str] = None) -> FileResponse:
    """Generate and download the 65x28x8 mm 3-in-1 Reality Bridge physical calibration coupons STL."""
    with STATE_LOCK:
        spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
    eff_profile_id = profile_id or getattr(spec.bionic, "printer_profile", None)
    profile = get_printer_profile(eff_profile_id, WORKSPACE_DIR / "workspace")
    coupon_mesh, _coupon_report = generate_calibration_coupons_mesh(spec, profile)
    out_path = OUTPUT_DIR / "biotop_calibration_coupons.stl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    coupon_mesh.export(str(out_path))
    return FileResponse(out_path, media_type="model/stl", filename="biotop_calibration_coupons.stl")


@app.get("/api/download/modular_mold_zip", tags=["Eksport & CAD"])
def api_download_modular_mold_zip() -> FileResponse:
    """Pobiera paczkę formy wieloczęściowej modular_mold_bundle.zip (D9)."""
    with STATE_LOCK:
        spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
        safe_stem = _safe_download_stem(spec.project_name)
    if not _is_modular_mold_active(spec):
        raise HTTPException(
            status_code=409,
            detail="Tryb 'Forma wieloczęściowa (modular_mold)' nie jest aktywny dla bieżącego projektu.",
        )
    with PIPELINE_LOCK:
        with STATE_LOCK:
            need_mesh, _ = _mesh_needs_rebuild_locked()
        if need_mesh:
            _run_stage3_mesh()
        mm_zip = OUTPUT_DIR / "modular_mold_bundle.zip"
        if not mm_zip.is_file():
            raise HTTPException(
                status_code=404,
                detail="Brak paczki modular_mold_bundle.zip. Włącz tryb 'modular_mold' i uruchom Etap 3.",
            )
        return FileResponse(mm_zip, media_type="application/zip", filename=f"{safe_stem}_modular_mold_bundle.zip")


@app.get("/api/events", tags=["System & Schematy"])
async def api_events(max_events: Optional[int] = None, interval_s: float = 0.5) -> StreamingResponse:
    """Strumień SSE (Server-Sent Events) z wersją stanu i aktywną operacją (lekki następca pollingu)."""
    eff_interval = max(0.1, min(5.0, float(interval_s)))

    async def _event_gen():
        last_sig: Optional[Tuple[int, int, str]] = None
        sent = 0
        idle_ticks = 0
        while True:
            with STATE_LOCK:
                sv = int(STATE.get("state_version") or 0)
                av = int(STATE.get("activity_version") or 0)
                st = str(STATE.get("active_stage") or "")
                op = dict(STATE["active_operation"]) if isinstance(STATE.get("active_operation"), dict) else None
            sig = (sv, av, st)
            if sig != last_sig:
                last_sig = sig
                idle_ticks = 0
                payload = json.dumps(
                    {
                        "state_version": sv,
                        "activity_version": av,
                        "active_stage": st,
                        "active_operation": op,
                    },
                    ensure_ascii=False,
                )
                yield f"event: version\ndata: {payload}\n\n"
                sent += 1
                if max_events is not None and sent >= int(max_events):
                    break
            else:
                idle_ticks += 1
                if idle_ticks * eff_interval >= 15.0:
                    idle_ticks = 0
                    yield ": keepalive\n\n"
            await asyncio.sleep(eff_interval)

    return StreamingResponse(
        _event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/download/3mf", tags=["Eksport & CAD"])
def api_download_3mf() -> FileResponse:
    """Eksportuje gotową bryłę do formatu .3mf z modyfikatorami FGM (gęstość) i opcjonalnymi częściami wielomateriałowymi (D11)."""
    with PIPELINE_LOCK:
        with STATE_LOCK:
            spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
            safe_stem = _safe_download_stem(spec.project_name)
            mesh = STATE.get("latest_mesh")
            preview_raw = STATE.get("preview_render_path")
            old = STATE["stage_status"].get("mesh") == "stale"               # the body of the project before the change
        if mesh is None or old:
            with STATE_LOCK:
                need_mesh, _ = _mesh_needs_rebuild_locked()
            if need_mesh:
                _run_stage3_mesh()
            with STATE_LOCK:
                mesh = STATE.get("latest_mesh")
        if mesh is None or len(getattr(mesh, "faces", ())) == 0:
            raise HTTPException(status_code=404, detail="Brak gotowej siatki — uruchom Etap 3 przed eksportem .3mf.")

        field_path = OUTPUT_DIR / "latest_field.biotop.field.npz"
        extra_parts: List[Tuple[str, Any, int]] = []
        mem_path = OUTPUT_DIR / "coating_membrane_mesh.stl"
        if mem_path.is_file():
            try:
                import trimesh as _tm

                mem_m = _tm.load_mesh(str(mem_path))
                if len(getattr(mem_m, "faces", ())) > 0:
                    extra_parts.append(("Coating_Membrane", mem_m, 2))
            except Exception:
                pass
        prev_path = Path(preview_raw) if preview_raw and Path(preview_raw).is_file() else None
        out_3mf = OUTPUT_DIR / "latest_bionic_fgm.3mf"
        try:
            export_bionic_3mf(
                mesh,
                spec,
                out_3mf,
                field_npz_path=field_path if field_path.is_file() else None,
                extra_parts=extra_parts or None,
                preview_png_path=prev_path,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return FileResponse(out_3mf, media_type="model/3mf", filename=f"{safe_stem}_fgm.3mf")


@app.get("/api/download/{fmt}", tags=["Eksport & CAD"])
def api_download(fmt: str, step_mode: Optional[str] = None) -> FileResponse:
    if fmt == "field_npz":
        return api_download_field_npz()
    if fmt == "wolff_json":
        return api_download_wolff_json()
    if fmt == "skeleton_json":
        return api_download_skeleton_json()
    if fmt == "organ_recipe_zip":
        return api_download_organ_recipe_zip()
    if fmt == "calibration_coupons_stl":
        return api_download_calibration_coupons_stl()
    if fmt == "modular_mold_zip":
        return api_download_modular_mold_zip()
    if fmt == "3mf":
        return api_download_3mf()
    if fmt not in ("stl", "obj", "ply", "step", "step_body", "blend", "split_zip", "formwork_zip", "tensegrity_zip"):
        raise HTTPException(status_code=400, detail="Nieznany format pliku")

    with STATE_LOCK:
        spec: BionicSpec = STATE["current_spec"].model_copy(deep=True)
        safe_stem = _safe_download_stem(spec.project_name)
        split_report = STATE.get("split_report")
        print_ready = STATE["stage_status"].get("print_prep") == "ready"

    if fmt == "split_zip":
        zip_raw = split_report.get("zip_path") if isinstance(split_report, dict) else None
        zip_path = Path(zip_raw) if zip_raw else (OUTPUT_DIR / "latest_split_parts.zip")
        if not split_report or not print_ready or not zip_path.is_file():
            raise HTTPException(status_code=404, detail="Brak paczki podzielonych części. Wykonaj podział w Etapie 4.")
        return FileResponse(zip_path, filename=f"{safe_stem}_split_parts.zip")

    if fmt == "formwork_zip":
        if not _has_formwork_zip(spec):
            raise HTTPException(
                status_code=404,
                detail="Tryb formy z paczką ZIP (removable_mold / open_top) nie jest aktywny dla bieżącego projektu.",
            )
        with PIPELINE_LOCK:
            with STATE_LOCK:
                need_mesh, _ = _mesh_needs_rebuild_locked()
            if need_mesh:
                _run_stage3_mesh()
            fw_zip = OUTPUT_DIR / "formwork_mold.zip"
            if not fw_zip.is_file():
                raise HTTPException(
                    status_code=404,
                    detail="Brak paczki formy 2-częściowej. Włącz tryb 'Forma rozbieralna (removable_mold)' i uruchom Etap 3.",
                )
            return FileResponse(fw_zip, media_type="application/zip", filename=f"{safe_stem}_formwork_mold.zip")

    if fmt == "tensegrity_zip":
        if not bool(getattr(spec.bionic, "tensegrity_dual_material", False)):
            raise HTTPException(
                status_code=404,
                detail="Tryb dwumateriałowy 'Mięsień+Kość' (tensegrity_dual_material) nie jest aktywny dla bieżącego projektu.",
            )
        with PIPELINE_LOCK:
            with STATE_LOCK:
                need_mesh, _ = _mesh_needs_rebuild_locked()
            if need_mesh:
                _run_stage3_mesh()
            t_zip = OUTPUT_DIR / "tensegrity_dual_material.zip"
            if not t_zip.is_file():
                raise HTTPException(
                    status_code=404,
                    detail="Brak paczki dwumateriałowej Mięsień+Kość. Włącz tryb Tensegrity i uruchom Etap 3.",
                )
            return FileResponse(t_zip, media_type="application/zip", filename=f"{safe_stem}_tensegrity_dual_stl.zip")

    with PIPELINE_LOCK:
        with STATE_LOCK:
            need_mesh, _ = _mesh_needs_rebuild_locked()
        if need_mesh:
            _run_stage3_mesh()
        with STATE_LOCK:
            spec = STATE["current_spec"].model_copy(deep=True)
            safe_stem = _safe_download_stem(spec.project_name)
            stl_raw = STATE["solver_meta"].get("stl_path")
            obj_raw = STATE["solver_meta"].get("obj_path")
        stl_path = Path(stl_raw) if stl_raw else (OUTPUT_DIR / "latest_bionic.stl")

        if fmt == "stl":
            if not stl_path.is_file():
                raise HTTPException(status_code=404, detail="Plik STL nie został jeszcze wygenerowany.")
            return FileResponse(stl_path, filename=f"{safe_stem}.stl")
        if fmt == "obj":
            obj_path = Path(obj_raw) if obj_raw else (OUTPUT_DIR / "latest_bionic.obj")
            if not obj_path.is_file():
                raise HTTPException(status_code=404, detail="Plik OBJ nie został jeszcze wygenerowany.")
            return FileResponse(obj_path, filename=f"{safe_stem}.obj")
        if fmt == "ply" and spec.external_body is not None:
            ply_path = OUTPUT_DIR / "latest_checked_stress.ply"
            if not STATE.get("stress_ply_url") or not ply_path.is_file():
                raise HTTPException(status_code=409, detail="Mapa naprężeń powstanie po kontroli tej bryły. / The stress map appears after this body is checked.")
            return FileResponse(ply_path, filename=f"{safe_stem}_stress.ply")
        if fmt == "ply":
            ply_path = _stress_ply_file()
            if not ply_path.is_file():
                _run_stage3_mesh()
            if not ply_path.is_file():
                raise HTTPException(status_code=404, detail="Plik mapy naprężeń PLY nie został jeszcze wygenerowany.")
            return FileResponse(ply_path, filename=f"{safe_stem}_stress.ply")
        if fmt == "step":
            res = freecad_bridge.build_cad_project(spec, stl_path, OUTPUT_DIR)
            step_raw = res.get("step_path")
            if res.get("status") == "ok" and (not step_raw or not Path(step_raw).is_file()):
                raise HTTPException(
                    status_code=400,
                    detail="Brak stref interfejsów mechanicznych (anchor/ground_contact/load) lub geometrii do eksportu STEP.",
                )
            if res.get("status") != "ok" or not step_raw or not Path(step_raw).is_file():
                status_code = 503 if res.get("status") == "unavailable" else 500
                raise HTTPException(
                    status_code=status_code,
                    detail=res.get("error") or res.get("message") or "Eksport STEP (FreeCAD) nie powiódł się.",
                )
            return FileResponse(Path(step_raw), filename=f"{safe_stem}_interfaces.step")
        if fmt == "step_body":
            # Whole printed body as a faceted STEP solid ("step" = mechanical interface zones only).
            res = freecad_bridge.build_body_step(
                stl_path,
                OUTPUT_DIR,
                project_name=spec.project_name,
            )
            body_raw = res.get("step_path")
            if res.get("status") != "ok" or not body_raw or not Path(body_raw).is_file():
                status_code = 503 if res.get("status") == "unavailable" else 500
                raise HTTPException(
                    status_code=status_code,
                    detail=res.get("error") or res.get("message") or "Eksport STEP bryły (FreeCAD) nie powiódł się.",
                )
            resp_headers: Dict[str, str] = {}
            warnings: list[str] = []
            if str(step_mode or "").strip().lower() == "smooth_nurbs":
                warnings.append("smooth_nurbs removed in 1.4.1")
            if res.get("warning"):
                _record_activity(f"⚠️ STEP bryła: {res['warning']}", state="ready", source="cad")
                warnings.append(str(res["warning"]))
            if warnings:
                ascii_warn = "; ".join(warnings).encode("ascii", errors="replace").decode("ascii")
                resp_headers["X-Biotopo-Warning"] = ascii_warn
            return FileResponse(Path(body_raw), filename=f"{safe_stem}_body.step", headers=resp_headers)
        if fmt == "blend":
            res = blender_bridge.build_blender_scene(spec, stl_path, OUTPUT_DIR)
            blend_raw = res.get("blend_path")
            if res.get("status") != "ok" or not blend_raw or not Path(blend_raw).is_file():
                status_code = 503 if res.get("status") == "unavailable" else 500
                raise HTTPException(
                    status_code=status_code,
                    detail=res.get("error") or res.get("message") or "Eksport Blend (Blender) nie powiódł się.",
                )
            return FileResponse(Path(blend_raw), filename=f"{safe_stem}.blend")
    raise HTTPException(status_code=400, detail="Nieznany format pliku")


KEEP_PROJECT = "True: when the AI does not answer, stop with HTTP 503 and leave the project as it is, instead of building a template of the program"


def _why_silent(why: Any) -> Dict[str, str]:
    """The reason in one plain sentence; only what the error itself says, never a guess."""
    said = str(why or "")
    cause = said.rpartition("Szczegóły:")[2].lower()
    if "dostawca ai przerwał odpowiedź" in cause:
        return {"pl": "Dostawca AI przerwał odpowiedź. Zatrzymał ją jego filtr bezpieczeństwa; przy zwykłych projektach bywa to fałszywy alarm.",
                "en": "The provider of the AI cut its answer off. Its safety filter stopped it; with ordinary designs this can be a false alarm."}
    if "przekroczony czas" in cause or "przekroczono limit czasu" in cause or "timed out" in cause:
        return {"pl": "Nie zdążyło odpowiedzieć w wyznaczonym czasie.", "en": "It did not answer in the time it had."}
    if re.search(r"usage limit|rate limit|limit reached|hit your limit|quota|\b429\b", cause):
        return {"pl": "Skończył się limit tego AI.", "en": "The limit of this AI is used up."}
    if re.search(r"\b401\b|\b403\b|not logged in|/login|unauthorized|authentication", cause):
        return {"pl": "To AI nie jest zalogowane na tym komputerze.", "en": "This AI is not signed in on this computer."}
    if "nie dała się wczytać" in said:
        return {"pl": "Odpowiedź przyszła, ale nie dało się z niej zbudować bryły.", "en": "An answer came, but no body could be built from it."}
    if "pusta odpowiedź" in said:
        return {"pl": "Odpowiedź była pusta.", "en": "The answer was empty."}
    return {"pl": "Program nie zna przyczyny. Szczegóły są w jego dzienniku.", "en": "The program does not know the reason. The details are in its log."}


def _ai_silent(provider: str, why: Any, *, model: Optional[str] = None, effort: Optional[str] = None, began: Optional[float] = None) -> HTTPException:
    name = str(next((p.get("name") for p in ai_router.get_status()["providers"] if p.get("id") == ai_router._normalize_provider(provider)), provider)).split(" (")[0]
    pl, en = f"„{name}” nie dało projektu. Nic się nie zmieniło.", f"“{name}” gave no design. Nothing has changed."
    logger.warning("AI gave no design: provider=%s model=%s effort=%s after %.0f s: %s", provider, model or "-", effort or "-", time.monotonic() - began if began else 0.0, str(why or "no reason given")[:600].replace("\n", " "))
    _record_activity(f"⛔ {pl}", state="error", source="ai", message_en=f"⛔ {en}")
    with STATE_LOCK:
        STATE["generation_stages"] = _default_generation_stages()
    return HTTPException(status_code=503, detail={"code": "ai_silent", "pl": pl, "en": en, "why": _why_silent(why), "details": str(why or ""), **({"cut_off": True} if "Dostawca AI przerwał odpowiedź" in str(why) else {})})


def _unless_dropped(since: float) -> None:
    """An answer of the AI that came after the user had stopped the work must not replace the project."""
    if _dropped(since):
        with STATE_LOCK:
            STATE["generation_stages"] = _default_generation_stages()
        raise HTTPException(status_code=409, detail={"code": "cancelled", "pl": "Przerwane. Projekt został bez zmian.", "en": "Stopped. The project stays as it was."})


class AutoPlanRequest(BaseModel):
    prompt: str
    provider: str = "heuristic_bionic"
    model_name: Optional[str] = None
    manual_overrides: Optional[Dict[str, Any]] = None
    refine: bool = False
    lang: str = "pl"


class AutoGenerateRequest(BaseModel):
    prompt: str
    provider: str = "heuristic_bionic"
    model_name: Optional[str] = None
    effort: str = "high"
    manual_overrides: Optional[Dict[str, Any]] = None
    auto_plan: Optional[Dict[str, Any]] = None
    reference_ids: List[str] = Field(default_factory=list)
    stop_at_stage: int = 4
    mesh_quality: Optional[str] = None
    lang: str = "pl"
    own_settings: bool = Field(default=False, description="`manual_overrides` are all the settings on the user's screen: they win with the AI, also after its answer; what could not stay comes back in `changed_settings`")
    priorities: List[str] = Field(default_factory=list, description=f"Goals ticked by the user, none by default: {', '.join(PRIORITIES)}")
    keep_project: bool = Field(default=False, description=KEEP_PROJECT)
    alive: bool = Field(default=False, description="Ribs, windows, freedom beyond the outline, two scales and soft roots follow the imagination (biotopo/alive.py); those in `manual_overrides` stay")
    real_size: bool = Field(default=False, description="A size in `manual_overrides` is that of the real thing: when the design is a 1:50 model of a building, the model gets a fiftieth of it")
    sketch_id: Optional[str] = Field(default=None, description="Draw the form on this force sketch (POST /api/sketch): its supports, surfaces, loads and free places stay, its limbs are the skeleton")
    sketch_variant: int = Field(default=1, ge=1, le=4)


class RefineModelRequest(BaseModel):
    refine_prompt: str
    provider: str = "heuristic_bionic"
    model_name: Optional[str] = None
    effort: str = "high"
    base_version_id: Optional[str] = None
    manual_overrides: Optional[Dict[str, Any]] = None
    strict: bool = False
    stop_at_stage: int = 4
    mesh_quality: Optional[str] = None
    lang: str = "pl"
    own_settings: bool = Field(default=False, description="`manual_overrides` are all the settings on the user's screen: they win with the AI, also after its answer; what could not stay comes back in `changed_settings`")
    priorities: Optional[List[str]] = Field(default=None, description="Goals ticked by the user; left out = those saved in the project")
    keep_project: bool = Field(default=False, description=KEEP_PROJECT)


class SaveRecipeRequest(BaseModel):
    name: str
    prompt: str = ""
    strategy_weights: Optional[Dict[str, float]] = None
    params: Optional[Dict[str, Any]] = None


def _default_generation_stages(active_idx: int = -1, completed_up_to: int = -1) -> List[Dict[str, Any]]:
    stages = [
        {"id": "analyze_word", "label_pl": "Analiza słowa", "label_en": "Analyzing prompt"},
        {"id": "autofusion_strategies", "label_pl": "Dobór i autofuzja strategii natury", "label_en": "Nature strategy autofusion"},
        {"id": "compute_params", "label_pl": "Obliczenie parametrów", "label_en": "Computing parameters"},
        {"id": "build_geometry", "label_pl": "Budowa geometrii", "label_en": "Building 3D geometry"},
    ]
    out: List[Dict[str, Any]] = []
    for idx, st in enumerate(stages):
        status = "pending"
        if idx <= completed_up_to:
            status = "done"
        elif idx == active_idx:
            status = "active"
        out.append({**st, "status": status})
    return out


def _compact_version_metrics(solver_meta: Dict[str, Any], print_report: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "mass_g": solver_meta.get("mass_g"),
        "safety_factor": solver_meta.get("safety_factor"),
        "max_von_mises_mpa": solver_meta.get("max_von_mises_mpa"),
        "faces": solver_meta.get("faces"),
        "core_efficiency_index": solver_meta.get("core_efficiency_index"),
        "structural_label": solver_meta.get("structural_label"),
        "printable_ok": (print_report or {}).get("printable_ok"),
    }


def _record_version_snapshot(
    kind: str,
    prompt: str,
    spec: BionicSpec,
    *,
    auto_plan: Optional[Dict[str, Any]] = None,
    parent_version_id: Optional[str] = None,
    prev_spec: Optional[BionicSpec] = None,
    prev_meta: Optional[Dict[str, Any]] = None,
    aside: bool = False,
) -> Dict[str, Any]:
    """`aside`: a proposal that was not built, because the project had been changed meanwhile; it can be chosen like every version."""
    with STATE_LOCK:
        hist: List[Dict[str, Any]] = list(STATE.get("version_history") or [])
        next_num = len(hist) + 1
        vid = f"v{next_num}"
        cur_meta = {} if aside else check_choice.told(STATE.get("solver_meta") or {}, STATE.get("latest_mesh") is not None)
        cur_rep = {} if aside else dict(STATE.get("print_report") or {})
        diff = (
            compute_spec_diff(prev_spec, spec, old_meta=prev_meta, new_meta=cur_meta)
            if prev_spec is not None
            else None
        )
        entry = {
            "version_id": vid,
            "parent_version_id": parent_version_id,
            "created_at": datetime.now(timezone.utc).strftime("%H:%M:%S"),
            "kind": kind,
            "prompt": prompt,
            "spec": spec.model_dump(),
            "auto_plan": auto_plan,
            "diff_from_parent": diff,
            "metrics": _compact_version_metrics(cur_meta, cur_rep),
        }
        hist.append(entry)
        STATE["version_history"] = hist
        if aside:
            entry["aside"] = True
            return entry
        STATE["current_version_id"] = vid
        if auto_plan is not None:
            STATE["last_auto_plan"] = auto_plan
        return entry


def _find_version_locked(version_id: str) -> Optional[Dict[str, Any]]:
    for v in list(STATE.get("version_history") or []):
        if v.get("version_id") == version_id:
            return v
    return None


@app.post("/api/ai/auto_plan", tags=["AI & Media"])
def api_ai_auto_plan(req: AutoPlanRequest) -> Dict[str, Any]:
    """Analyze the main prompt and return all auto-selected parameters + nature strategy autofusion weights."""
    began = time.monotonic()
    with STATE_LOCK:
        cur_spec = STATE["current_spec"] if req.refine else None
    plan, used_provider, warning = analyze_prompt_auto_plan(
        req.prompt,
        router=ai_router,
        provider=req.provider,
        model_name=req.model_name,
        manual_overrides=req.manual_overrides,
        current_spec=cur_spec,
        refine=req.refine,
        lang=req.lang,
    )
    _unless_dropped(began)
    with STATE_LOCK:
        STATE["last_auto_plan"] = plan
    return {
        "ok": True,
        "provider": used_provider,
        "warning": warning,
        "auto_plan": plan,
        "strategy_catalog": STRATEGY_CATALOG,
        "generation_stages": _default_generation_stages(completed_up_to=2),
    }


def _forces_of(req: AutoGenerateRequest) -> Optional[Dict[str, Any]]:
    """The list of forces the user saw and may have changed; None when there is none or it belongs to another description."""
    from biotopo.plan_forces import set_by_hand

    plan = req.auto_plan or {}
    given = plan.get("forces")
    if not isinstance(given, dict) or not isinstance(given.get("items"), list) or str(given.get("prompt") or plan.get("prompt") or req.prompt).strip() != req.prompt.strip():
        return None
    return {**given, "items": [q.model_dump(mode="json") for q in set_by_hand(clean_forces(given["items"]), req.manual_overrides)]}


@app.post("/api/ai/auto_generate", tags=["AI & Media"])
def api_ai_auto_generate(req: AutoGenerateRequest) -> Dict[str, Any]:
    """Prompt-First 1-click generation: analyze word -> autofuse strategies -> compute params -> build 3D geometry -> record vN."""
    start = _project_now()
    brief, sketch_picture = "", []
    if req.sketch_id:
        from biotopo.engine.force_sketch import SketchTask
        from biotopo.plan_forces import from_task

        folder = _sketch_dir(req.sketch_id)
        sketch = api_sketch_get(req.sketch_id)
        variant = min(req.sketch_variant, len(sketch["variants"]))
        brief, sketch_picture = _sketch_brief(sketch, variant, folder), [str(p) for p in (folder / "szkic.png",) if p.is_file()]
        if not (req.auto_plan or {}).get("forces"):                  # the forces are those of the sketch: nobody has to guess them again
            items = [q.model_dump(mode="json") for q in from_task(SketchTask.model_validate(sketch["task"]), req.prompt)]
            req.auto_plan = {"params": {"bionic_flair": float((req.manual_overrides or {}).get("bionic_flair", 0.55))}, "prompt": req.prompt, "forces": {"items": items, "prompt": req.prompt, "by": "sketch", "say": None}}
    with STATE_LOCK:
        STATE["generation_stages"] = _default_generation_stages(active_idx=0)
        prev_vid = STATE.get("current_version_id")
        prev_spec = STATE["current_spec"].model_copy(deep=True) if prev_vid else None
        prev_meta = dict(STATE.get("solver_meta") or {}) if prev_vid else None

    forces = _forces_of(req)
    if req.auto_plan and req.auto_plan.get("params"):
        from biotopo.ai.auto_director import sanitize_auto_plan

        plan = sanitize_auto_plan(
            req.auto_plan,
            prompt=req.prompt,
            manual_overrides=req.manual_overrides,
            lang=req.lang,
        )
        used_provider = req.provider or "heuristic_bionic"
        warn = "; ".join(plan.get("sanity_warnings") or []) or None
        plan["forces"] = forces or plan_forces(req.prompt, ai_router, req.provider, req.model_name, req.manual_overrides)
    else:
        plan, used_provider, warn = analyze_prompt_auto_plan(
            req.prompt,
            router=ai_router,
            provider=req.provider,
            model_name=req.model_name,
            manual_overrides=req.manual_overrides,
            lang=req.lang,
        )
        plan["forces"] = forces or plan["forces"]

    with STATE_LOCK:
        STATE["generation_stages"] = _default_generation_stages(active_idx=2, completed_up_to=1)
        STATE["last_auto_plan"] = plan

    prefs = dict(plan.get("design_preferences") or {})
    if req.mesh_quality in ("draft", "standard", "high", "ultra"):
        prefs["mesh_quality"] = req.mesh_quality
    prefs["priorities"] = clean_priorities(req.priorities)
    if ai_router._normalize_provider(req.provider) not in ("heuristic_bionic", "antigravity_mcp"):
        prefs = {**only_chosen(prefs, req.manual_overrides), **({"mesh_quality": prefs["mesh_quality"]} if req.mesh_quality in ("draft", "standard", "high", "ultra") else {})}       # guesses of the program must not lock the form the AI designs
    if req.own_settings:
        mine = flat(req.manual_overrides)
        prefs = {**mine, "priorities": prefs["priorities"], "apply_material": "material" in mine, "apply_dimensions": "bounding_box_mm" in mine, "own_settings": mine}
    prefs["forces"] = wanted_forces(plan["forces"])

    ref_paths = _resolve_refs_http(req.reference_ids)
    began = time.monotonic()
    with _doing("ai", "AI projektuje formę do tych sił", "The AI designs a form for these forces"):
        spec, gen_provider, gen_warn = ai_router.generate_spec(
            req.prompt + brief,
            provider=req.provider,
            model_name=req.model_name,
            effort=req.effort,
            refine=False,
            image_paths=[*ref_paths, *sketch_picture],
            design_preferences=prefs,
        )
    _unless_dropped(began)
    if req.keep_project and "-> Syntezator" in str(gen_provider):
        raise _ai_silent(req.provider, gen_warn, model=req.model_name, effort=req.effort, began=began)
    if req.real_size:
        spec, req.manual_overrides = size_of_model(spec, req.manual_overrides)
        mine = flat(req.manual_overrides)
        prefs.update({**({"own_settings": mine} if req.own_settings else {}), **({"bounding_box_mm": mine["bounding_box_mm"]} if "bounding_box_mm" in mine and "bounding_box_mm" in prefs else {})})
    spec = _settle_check(apply_design_preferences(spec, prefs), by_ai=True)
    if req.alive:
        spec = follow_flair(spec, flat(req.manual_overrides))
    spec.design_choices = chosen_keys(flat(req.manual_overrides), overrides=True)
    alone = left_alone(prefs)
    val_res = validate_bionic_spec(spec)
    val_warn = "; ".join(val_res.get("errors") or []) if not val_res.get("ok", True) else None

    final_warn = "; ".join([w for w in (warn, gen_warn, val_warn) if w]) or None
    with STATE_LOCK:
        STATE["generation_stages"] = _default_generation_stages(active_idx=3, completed_up_to=2)
        STATE["ai_last_history"] = []

    target = max(1, min(4, int(req.stop_at_stage)))
    with PIPELINE_LOCK:
        _my_turn(began, _unless_dropped)
        _unless_changed(start, kind="auto_generate", prompt=req.prompt, spec=spec)
        if req.own_settings and target >= 3:
            spec = to_own_size(spec, req.manual_overrides, began)
        _run_to_stage(spec, target_stage=target, provider_label=gen_provider or used_provider, ai_warning=final_warn, force_reset=True, fit_to=None if alone else req.prompt, light=req.prompt)
        if alone:
            _say_left_alone()
        lost = say_settings(req.manual_overrides)["changed_settings"] if req.own_settings else []

        with STATE_LOCK:
            STATE["generation_stages"] = _default_generation_stages(completed_up_to=3)
            final_spec = STATE["current_spec"].model_copy(deep=True)
            if ai_router._normalize_provider(req.provider) not in ("heuristic_bionic", "antigravity_mcp"):
                from biotopo.ai.auto_director import plan_as_built

                plan = plan_as_built(plan, final_spec)
            STATE["last_auto_plan"] = plan

        ver_entry = _record_version_snapshot(
            kind="auto_generate",
            prompt=req.prompt,
            spec=final_spec,
            auto_plan=plan,
            parent_version_id=None,
            prev_spec=prev_spec,
            prev_meta=prev_meta,
        )
    resp = _state_response()
    resp["version_entry"] = ver_entry
    resp["auto_plan"] = plan
    resp["strategy_catalog"] = STRATEGY_CATALOG
    resp["changed_settings"] = lost
    return resp


@app.post("/api/ai/refine_model", tags=["AI & Media"])
def api_ai_refine_model(req: RefineModelRequest) -> Dict[str, Any]:
    """Apply a targeted refinement prompt preserving current model, params & strategy context, and record v(N+1) + diff."""
    start = _project_now()
    with STATE_LOCK:
        base_ver = _find_version_locked(req.base_version_id) if req.base_version_id else None
        if base_ver is not None:
            base_spec = BionicSpec.model_validate(base_ver["spec"])
            parent_vid = base_ver["version_id"]
            old_meta = dict(base_ver.get("metrics") or {})
        else:
            base_spec = STATE["current_spec"].model_copy(deep=True)
            parent_vid = STATE.get("current_version_id")
            old_meta = dict(STATE.get("solver_meta") or {})
        if not base_spec.zones and not base_spec.strokes:
            raise HTTPException(
                status_code=400,
                detail="Brak aktywnego obiektu do poprawy — najpierw wygeneruj lub wczytaj model.",
            )
        if base_ver is None and not STATE.get("version_history"):
            cur_rep = dict(STATE.get("print_report") or {})
            baseline_entry = {
                "version_id": "v1",
                "parent_version_id": None,
                "created_at": datetime.now(timezone.utc).strftime("%H:%M:%S"),
                "kind": "baseline",
                "prompt": base_spec.project_name or "Model bazowy",
                "spec": base_spec.model_dump(),
                "auto_plan": STATE.get("last_auto_plan"),
                "diff_from_parent": None,
                "metrics": _compact_version_metrics(old_meta, cur_rep),
            }
            STATE["version_history"] = [baseline_entry]
            STATE["current_version_id"] = "v1"
            parent_vid = "v1"
        STATE["generation_stages"] = _default_generation_stages(active_idx=1, completed_up_to=0)

    if req.priorities is not None:
        base_spec.design_priorities = clean_priorities(req.priorities)
    began = time.monotonic()
    with _doing("ai", "AI wprowadza poprawkę", "The AI works on the change"):
        ref_res = apply_targeted_refinement(
            base_spec,
            req.refine_prompt,
            router=ai_router,
            provider=req.provider,
            model_name=req.model_name,
            manual_overrides=None if req.own_settings else req.manual_overrides,
            lang=req.lang,
            return_details=True,
            effort=req.effort,
        )
    if isinstance(ref_res, dict):
        refined_spec = ref_res["spec"]
        used_provider = ref_res["provider"]
        warn = ref_res.get("warning") or ""
        applied_manual_overrides = dict(ref_res.get("applied_manual_overrides") or {})
        ignored_manual_overrides = list(ref_res.get("ignored_manual_overrides") or [])
    elif isinstance(ref_res, tuple) and len(ref_res) >= 4:
        refined_spec, used_provider, warn = ref_res[0], ref_res[1], ref_res[2]
        extra_meta = ref_res[3] if isinstance(ref_res[3], dict) else {}
        applied_manual_overrides = dict(extra_meta.get("applied_manual_overrides") or {})
        ignored_manual_overrides = list(extra_meta.get("ignored_manual_overrides") or [])
    else:
        refined_spec, used_provider, warn = ref_res[0], ref_res[1], ref_res[2]
        raw_overrides = dict(req.manual_overrides or {})
        applied_manual_overrides = {str(k): v for k, v in raw_overrides.items() if k in _DIRECT_AUTO_KEYS and v is not None}
        ignored_manual_overrides = [str(k) for k, v in raw_overrides.items() if k not in _DIRECT_AUTO_KEYS or v is None]

    _unless_dropped(began)
    nobody = "-> Syntezator" in str(used_provider) or ai_router._normalize_provider(used_provider) == "heuristic_bionic"
    if req.keep_project and nobody and ai_router._normalize_provider(req.provider) != "heuristic_bionic":
        raise _ai_silent(req.provider, warn, model=req.model_name, effort=req.effort, began=began)

    if ignored_manual_overrides:
        ign_msg = (
            f"Zignorowano nieobsługiwane klucze manual_overrides: {', '.join(ignored_manual_overrides)}"
            if req.lang == "pl"
            else f"Ignored unsupported manual_overrides keys: {', '.join(ignored_manual_overrides)}"
        )
        if "manual_overrides" not in (warn or ""):
            warn = f"{warn}; {ign_msg}" if warn else ign_msg
        if req.strict:
            with STATE_LOCK:
                STATE["generation_stages"] = _default_generation_stages()
            raise HTTPException(
                status_code=422,
                detail={
                    "message": ign_msg,
                    "applied_manual_overrides": applied_manual_overrides,
                    "ignored_manual_overrides": ignored_manual_overrides,
                },
            )

    if req.mesh_quality in ("draft", "standard", "high", "ultra"):
        refined_spec.bionic.mesh_quality = req.mesh_quality  # type: ignore[assignment]
    if req.own_settings:
        refined_spec = hold(refined_spec, req.manual_overrides, req.lang)
        refined_spec.design_choices = chosen_keys(flat(req.manual_overrides), overrides=True)
    _settle_check(refined_spec, by_ai=True)

    with STATE_LOCK:
        STATE["generation_stages"] = _default_generation_stages(active_idx=3, completed_up_to=2)

    target = max(1, min(4, int(req.stop_at_stage)))
    with PIPELINE_LOCK:
        _my_turn(began, _unless_dropped)
        _unless_changed(start, kind="refinement", prompt=req.refine_prompt, spec=refined_spec, parent_version_id=parent_vid, prev_spec=base_spec, prev_meta=old_meta)
        _run_to_stage(refined_spec, target_stage=target, provider_label=used_provider, ai_warning=warn, force_reset=False, same_project=True)
        if req.own_settings:
            say_settings(req.manual_overrides)

        with STATE_LOCK:
            STATE["generation_stages"] = _default_generation_stages(completed_up_to=3)
            final_spec = STATE["current_spec"].model_copy(deep=True)

        ver_entry = _record_version_snapshot(
            kind="refinement",
            prompt=req.refine_prompt,
            spec=final_spec,
            auto_plan=None,
            parent_version_id=parent_vid,
            prev_spec=base_spec,
            prev_meta=old_meta,
        )
    resp = _state_response()
    resp["version_entry"] = ver_entry
    resp["diff"] = ver_entry.get("diff_from_parent")
    resp["strategy_catalog"] = STRATEGY_CATALOG
    resp["applied_manual_overrides"] = applied_manual_overrides
    resp["ignored_manual_overrides"] = ignored_manual_overrides
    if warn:
        resp["warning"] = warn
    return resp


@app.get("/api/versions", tags=["AI & Media"])
def api_list_versions() -> Dict[str, Any]:
    with STATE_LOCK:
        return {
            "current_version_id": STATE.get("current_version_id"),
            "versions": list(STATE.get("version_history") or []),
        }


@app.post("/api/versions/{version_id}/select", tags=["AI & Media"])
def api_select_version(version_id: str, stop_at_stage: int = 4) -> Dict[str, Any]:
    with STATE_LOCK:
        target_ver = _find_version_locked(version_id)
        if target_ver is None:
            raise HTTPException(status_code=404, detail=f"Nieznana wersja: {version_id}")
        spec = _settle_check(BionicSpec.model_validate(target_ver["spec"]))
        _need_body(spec)
    start, asked = _project_now(), time.monotonic()
    stage = max(1, min(4, int(stop_at_stage)))
    with PIPELINE_LOCK:
        _my_turn(asked)
        _same_project(start)                                         # v1, v2… of another project are not of this one
        _run_to_stage(spec, target_stage=stage, provider_label=f"version:{version_id}", force_reset=False, same_project=True)
        with STATE_LOCK:                                             # after it is built: a stopped one leaves the former version marked
            STATE["current_version_id"] = version_id
            STATE["last_auto_plan"] = target_ver.get("auto_plan")
    return _state_response()


@app.post("/api/versions/{version_id}/branch", tags=["AI & Media"])
def api_branch_version(version_id: str, stop_at_stage: int = 4) -> Dict[str, Any]:
    with STATE_LOCK:
        src_ver = _find_version_locked(version_id)
        if src_ver is None:
            raise HTTPException(status_code=404, detail=f"Nieznana wersja: {version_id}")
        src_spec = _settle_check(BionicSpec.model_validate(src_ver["spec"]))
        src_meta = dict(src_ver.get("metrics") or {})
    start, asked = _project_now(), time.monotonic()
    stage = max(1, min(4, int(stop_at_stage)))
    with PIPELINE_LOCK:
        _my_turn(asked)
        _same_project(start)
        _run_to_stage(src_spec, target_stage=stage, provider_label=f"branch:{version_id}", force_reset=False, same_project=True)
        with STATE_LOCK:
            final_spec = STATE["current_spec"].model_copy(deep=True)
        entry = _record_version_snapshot(
            kind="branch",
            prompt=f"Rozgałęzienie z {version_id}: {src_ver.get('prompt', '')}",
            spec=final_spec,
            auto_plan=src_ver.get("auto_plan"),
            parent_version_id=version_id,
            prev_spec=src_spec,
            prev_meta=src_meta,
        )
    resp = _state_response()
    resp["version_entry"] = entry
    return resp


@app.get("/api/versions/compare", tags=["AI & Media"])
def api_compare_versions(from_version: str, to_version: str) -> Dict[str, Any]:
    with STATE_LOCK:
        v_from = _find_version_locked(from_version)
        v_to = _find_version_locked(to_version)
        if v_from is None or v_to is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono wskazanych wersji do porównania.")
        s_from = BionicSpec.model_validate(v_from["spec"])
        s_to = BionicSpec.model_validate(v_to["spec"])
        diff = compute_spec_diff(s_from, s_to, old_meta=v_from.get("metrics"), new_meta=v_to.get("metrics"))
    return {
        "from_version": from_version,
        "to_version": to_version,
        "diff": diff,
    }


@app.get("/api/recipes", tags=["AI & Media"])
def api_list_recipes() -> Dict[str, Any]:
    return {
        "seeds": INSPIRATION_SEEDS,
        "recipes": list_recipes(RECIPES_DIR),
        "strategy_catalog": STRATEGY_CATALOG,
    }


@app.post("/api/recipes", tags=["AI & Media"])
def api_save_recipe(req: SaveRecipeRequest) -> Dict[str, Any]:
    with STATE_LOCK:
        cur = STATE["current_spec"]
        weights = req.strategy_weights or dict(cur.bionic.strategy_weights or {})
        params = req.params or {
            "material": cur.material,
            "design_scope": cur.bionic.design_scope,
            "construction_mode": cur.bionic.construction_mode,
            "bio_pattern": cur.bionic.bio_pattern,
            "bio_patterns_mix": list(cur.bionic.bio_patterns_mix),
            "bionic_flair": cur.bionic.bionic_flair,
            "spatial_freedom": cur.bionic.spatial_freedom,
            "target_safety_factor": cur.optimizer.target_safety_factor,
        }
    rec = save_recipe(
        RECIPES_DIR,
        {
            "name": req.name,
            "prompt": req.prompt,
            "strategy_weights": weights,
            "params": params,
        },
    )
    return {"ok": True, "recipe": rec, "recipes": list_recipes(RECIPES_DIR)}


@app.delete("/api/recipes/{recipe_id}", tags=["AI & Media"])
def api_delete_recipe(recipe_id: str) -> Dict[str, Any]:
    deleted = delete_recipe(RECIPES_DIR, recipe_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Nie znaleziono receptury.")
    return {"ok": True, "recipes": list_recipes(RECIPES_DIR)}


class ChatImagePromptRequest(BaseModel):
    prompt: str = ""
    mode: str = "concept"
    style: str = "studio_pbr"
    aspect_ratio: str = "16:9"
    include_current_spec: bool = True
    lang: str = "pl"


@app.post("/api/ai/chat_image_prompt", tags=["AI & Media"])
def api_chat_image_prompt(req: ChatImagePromptRequest) -> Dict[str, Any]:
    """Generate a ready-to-paste image prompt for regular AI chat windows (ChatGPT / Gemini / Grok)."""
    with STATE_LOCK:
        cur_spec = STATE["current_spec"].model_copy(deep=True) if req.include_current_spec else None
        auto_plan = STATE.get("last_auto_plan")
        if auto_plan and str(auto_plan.get("prompt") or req.prompt).strip() != req.prompt.strip() and not req.include_current_spec:
            auto_plan = None                                                  # the plan of another thing knows nothing about this one
        preview_url = STATE.get("preview_render_url")
    payload = build_chat_image_prompt(
        req.prompt,
        mode=req.mode,
        style=req.style,
        spec=cur_spec,
        auto_plan=auto_plan,
        aspect_ratio=req.aspect_ratio,
        lang=req.lang,
    )
    payload["styles"] = CHAT_IMAGE_STYLES
    payload["preview_render_url"] = preview_url
    return payload


class BenchEvaluateRequest(BaseModel):
    task_id: str
    spec: Union[Dict[str, Any], List[Dict[str, Any]]]
    run_final_body: bool = True
    mesh_quality: str = "draft"
    variant_seed: Optional[int] = None


class BenchLeaderboardRequest(BaseModel):
    results: Union[List[Dict[str, Any]], Dict[str, Any]]
    format: Literal["json", "markdown"] = "json"
    lang: Literal["pl", "en"] = "pl"
    per_task: bool = False
    require_signature: bool = False
    require_same_provenance: bool = False


@app.get("/api/bench/tasks", tags=["BioTop-Bench"])
def api_bench_tasks(category: Optional[str] = None) -> Dict[str, Any]:
    """List BioTop-Bench tasks (optionally filtered by category) without reference solutions."""
    from biotopo.benchmarks.tasks_catalog import CATEGORIES, list_tasks

    try:
        tasks = list_tasks(category=category)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    compact = [
        {
            "id": t.id,
            "category": t.category,
            "difficulty": t.difficulty,
            "title_pl": t.title_pl,
            "title_en": t.title_en,
            "bounding_box_mm": list(t.bounding_box_mm),
            "material": t.material,
            "min_sf": t.min_sf,
            "max_mass_g": t.max_mass_g,
            "must_watertight": t.must_watertight,
            "design_scope": t.design_scope,
        }
        for t in tasks
    ]
    return {"tasks": compact, "count": len(compact), "categories": list(CATEGORIES)}


@app.get("/api/bench/tasks/{task_id}", tags=["BioTop-Bench"])
def api_bench_task_detail(task_id: str) -> Dict[str, Any]:
    """Return full BioTop-Bench task definition (zones, thresholds, prompts; no reference solution)."""
    from biotopo.benchmarks.tasks_catalog import get_task

    try:
        task = get_task(task_id)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return task.to_dict()


@app.post("/api/bench/evaluate", tags=["BioTop-Bench"])
def api_bench_evaluate(req: BenchEvaluateRequest) -> Dict[str, Any]:
    """Evaluate a BionicSpec submission against a BioTop-Bench task."""
    from biotopo.benchmarks.evaluator import evaluate_benchmark_submission

    try:
        score = evaluate_benchmark_submission(
            req.task_id,
            req.spec,
            run_final_body=bool(req.run_final_body),
            mesh_quality=req.mesh_quality,
            variant_seed=req.variant_seed,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    result = score.to_dict()
    secret = os.getenv("BIOTOP_BENCH_HMAC_SECRET", "").strip()
    if secret:
        from biotopo.benchmarks.signing import sign_score_record

        return sign_score_record(result, secret=secret)
    return result


@app.post("/api/bench/leaderboard", tags=["BioTop-Bench"])
def api_bench_leaderboard(req: BenchLeaderboardRequest) -> Dict[str, Any]:
    """Build deterministic JSON or Markdown BioTop-Bench leaderboard from evaluation results."""
    from biotopo.benchmarks.leaderboard import build_leaderboard, build_leaderboard_markdown

    eff_req_sig = bool(req.require_signature) or (
        os.getenv("BIOTOP_BENCH_REQUIRE_SIGNATURE", "").strip().lower() in ("1", "true", "yes")
    )
    eff_same_prov = bool(req.require_same_provenance)
    try:
        if req.format == "markdown":
            return {
                "format": "markdown",
                "markdown": build_leaderboard_markdown(
                    req.results,
                    lang=req.lang,
                    per_task=req.per_task,
                    require_signature=eff_req_sig,
                    require_same_provenance=eff_same_prov,
                ),
            }
        return build_leaderboard(
            req.results,
            require_signature=eff_req_sig,
            require_same_provenance=eff_same_prov,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

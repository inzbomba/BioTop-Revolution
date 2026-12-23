"""Official MCP Server exposing BioTop Studio 4-Stage CAD/FEM/3D-Print & Iterative Agent Pipeline."""

from __future__ import annotations
import argparse
import base64
import hmac
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote
import httpx
from mcp.server.mcpserver import Image, MCPServer
from mcp.types import ToolAnnotations

from biotopo.ai.router import ANTIGRAVITY_MODELS, EFFORT_LEVELS, SYSTEM_PROMPT
from biotopo.ai.validator import format_validation_feedback, validate_bionic_spec
from biotopo.materials import MATERIALS
from biotopo.models import BionicSpec, INTERNAL_CORE_MODES, PRESETS
from biotopo.print3d.splitter import PRINTER_PROFILES

STUDIO_URL = os.getenv("BIOTOPO_STUDIO_URL", "http://127.0.0.1:8080").rstrip("/")

# ToolAnnotations presets for MCP 2.0 clients (Google Antigravity / Anthropic Claude / etc.)
_ANN_READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
_ANN_ANALYZE = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
_ANN_MUTATE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
_ANN_MUTATE_IDEM = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
_ANN_LLM = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True)
_ANN_EXPORT = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

mcp = MCPServer(
    name="biotopo-studio",
    title="BIOTOP - Stwarzanie Organiczne (CAD & FEM 3D)",
    description=(
        "Sterowanie 4-etapowym studiem projektowania bionicznego, walidacją BionicSpec, "
        "podglądem 4-rzutowym PNG, pętlą iteracyjną i eksportem CAD z poziomu Antigravity."
    ),
    instructions=(
        "Aby projektować złożone modele 3D wysokiej jakości w BioTop Studio (http://127.0.0.1:8080):\n"
        "1. Sprawdź `biotopo_get_pending_task` (jeśli użytkownik kliknął zlecenie w UI) oraz `biotopo_get_spec_schema` / `biotopo_list_references`.\n"
        "2. Uwzględnij nadrzędny tryb `bionic.design_scope`: `'conceptual'` to Preludium technologii przyszłości (ZERO ograniczeń produkcji/szalunku — preferuj struktury wewnętrzne jak kość, TPMS lub pustą powłokę, a przy litym materiale jak beton/żelbet/metal ignoruj kwestię szalunku) vs `'print_3d'` (JEDYNY tryb realiów dzisiejszego druku 3D z audytem `printer_profile`, `printer_bed_mm`, `nozzle_mm` i wyborem `bionic.print_structure_mode`: `'auto'` | `'solid_slicer'` | `'bionic_infill'` | `'hollow_shell'` | `'formwork_fill'`).\n"
        "3. Podziel pracę między role/podagenty: Architekt + Krytyk Wizualny (`pro`) planują geometrię w układzie (0,0,0)=środek i oceniają rzuty, a Budowniczy (`flash`) buduje i waliduje BionicSpec.\n"
        "4. Zawsze najpierw uruchom `biotopo_validate_spec`, następnie `biotopo_apply_spec(stop_at_stage=1)` lub `biotopo_patch_spec`, i obejrzyj model przez `biotopo_render_preview`.\n"
        "5. Przejdź przez etapy `biotopo_run_stage(2/3/4)`, ponownie wywołaj `biotopo_render_preview` i iteruj (`Wytwórz -> Oceń -> Popraw`), aż connected_components==1, is_watertight==true oraz sylwetka w 4 rzutach pasuje do celu."
    ),
)


def _api(
    method: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: float = 360.0,
    tool_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Call the live BioTop Studio FastAPI backend cleanly."""
    url = f"{STUDIO_URL}{path}"
    api_key = os.getenv("BIOTOPO_API_KEY", "").strip()
    headers: Dict[str, str] = {"X-Biotopo-Client": "antigravity_mcp"}
    if tool_name:
        headers["X-Biotopo-Tool"] = tool_name
    if api_key:
        headers["X-API-Key"] = api_key
    try:
        with httpx.Client(timeout=timeout, headers=headers) as client:
            if method == "GET":
                resp = client.get(url)
            else:
                resp = client.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()
    except httpx.TimeoutException as exc:
        raise RuntimeError(
            f"Przekroczono limit czasu ({int(timeout)}s) żądania {method} {path} do BioTop Studio — "
            "dla dużych prototypów wykonuj etapy krok po kroku (`biotopo_run_stage(2)` -> `biotopo_run_stage(3)` -> `biotopo_run_stage(4)`)."
        ) from exc
    except httpx.ConnectError as exc:
        start_py_path = str(Path(__file__).resolve().parents[1] / "start.py")
        raise RuntimeError(
            f"BioTop Studio nie odpowiada pod {STUDIO_URL}. "
            f"Uruchom serwer poleceniem 'python {start_py_path} --host 127.0.0.1 --port 8080'."
        ) from exc
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(f"Błąd BioTop Studio HTTP {exc.response.status_code}: {exc.response.text}") from exc


def _compact_state(data: Dict[str, Any], include_spec: bool = False) -> Dict[str, Any]:
    """Summarize studio state cleanly without dumping huge catalogs."""
    spec = data.get("spec", {})
    sm = data.get("solver_meta", {})
    pr = data.get("print_report", {})
    sr = data.get("split_report")
    summary: Dict[str, Any] = {
        "studio_url": STUDIO_URL,
        "state_version": data.get("state_version"),
        "project_name": spec.get("project_name"),
        "active_stage": data.get("active_stage"),
        "stage_status": data.get("stage_status"),
        "stage_timings_sec": data.get("stage_timings"),
        "last_provider": data.get("last_provider"),
        "bounding_box_mm": spec.get("bounding_box_mm"),
        "material": spec.get("material"),
        "engine": spec.get("engine", "classic"),
        "archetype": (spec.get("bionic") or {}).get("archetype"),
        "design_scope": (spec.get("bionic") or {}).get("design_scope"),
        "print_structure_mode": (spec.get("bionic") or {}).get("print_structure_mode"),
        "construction_mode": (spec.get("bionic") or {}).get("construction_mode"),
        "construction_modes_mix": (spec.get("bionic") or {}).get("construction_modes_mix") or [],
        "spatial_freedom": (spec.get("bionic") or {}).get("spatial_freedom"),
        "bionic_flair": (spec.get("bionic") or {}).get("bionic_flair"),
        "bio_pattern": (spec.get("bionic") or {}).get("bio_pattern"),
        "mesh_quality": (spec.get("bionic") or {}).get("mesh_quality"),
        "hollow_wall_mm": (spec.get("bionic") or {}).get("hollow_wall_mm"),
        "bed_fit": data.get("bed_fit"),
        "preview_render_path": data.get("preview_render_path"),
        "solver_meta": {
            k: sm.get(k)
            for k in (
                "grid_resolution",
                "voxel_size_mm",
                "faces",
                "connected_components",
                "compute_time_sec",
                "max_von_mises_mpa",
                "allowable_stress_mpa",
                "design_allowable_mpa",
                "safety_factor",
                "target_safety_factor",
                "strength_target_met",
                "stress_utilization_pct",
                "stress_concentration_kt",
                "first_eigenfreq_hz",
                "buckling_load_factor",
                "stability_ok",
                "vascular_report",
                "stress_hotspots_mm",
                "low_stress_zones_mm",
                "genetic_report",
                "design_scope",
                "print_structure_mode",
                "adaptive_volfrac",
                "primary_load_mode",
                "primary_load_dir",
                "max_displacement_mm",
                "cad_precision_applied",
                "holes_cut",
                "portals_cut",
                "flat_base_trimmed",
                "hollow_shelled",
                "ground_contact_count",
                "ground_contact_area_mm2",
                "ground_contact_area_cm2",
                "ground_total_force_n",
                "ground_total_shear_n",
                "ground_max_pressure_mpa",
                "ground_load_balance_pct",
                "ground_max_coplanar_gap_mm",
                "ground_uplift_detected",
                "ground_contacts",
                "stroke_mode_hints_used",
                "nozzle_mm",
                "min_wall_target_mm",
                "measured_min_wall_mm",
                "thin_wall_pct",
                "wall_thickness_ok",
                "sdf_accel_backend",
                "engine_requested",
                "engine_used",
                "engine_fem_used",
                "engine_sdf_used",
                "engine_sdf_path",
                "engine_fallback_used",
                "engine_fallback_reason",
                "sf_source",
                "formwork_report",
                "stl_path",
                "obj_path",
            )
            if k in sm
        },
        "print_report": {
            k: pr.get(k)
            for k in (
                "is_watertight",
                "volume_cm3",
                "selected_mass_g",
                "selected_cost_pln",
                "best_orientation",
                "best_orientation_overhang_pct",
                "supports_needed",
                "estimated_print_time_min",
                "selected_printer",
                "nozzle_mm",
                "min_wall_target_mm",
                "measured_min_wall_mm",
                "thin_wall_pct",
                "wall_thickness_ok",
                "design_scope",
                "print_structure_mode",
                "dfam_enforced",
            )
            if k in pr
        },
    }
    if sr:
        summary["split_report"] = {
            "was_split": sr.get("was_split"),
            "parts_count": sr.get("parts_count", sr.get("part_count")),
            "split_style": sr.get("split_style"),
            "seam_clearance_mm": sr.get("seam_clearance_mm"),
            "stress_guided_used": sr.get("stress_guided_used"),
            "zip_path": sr.get("zip_path"),
            **({"assembly_manifest": sr.get("assembly_manifest")} if sr.get("assembly_manifest") else {}),
            "parts": [
                {
                    "name": p.get("name", p.get("part_name")),
                    "extents_mm": p.get("extents_mm", p.get("size_mm")),
                    "volume_cm3": p.get("volume_cm3"),
                    "is_watertight": p.get("is_watertight"),
                    **({"role": p.get("role")} if p.get("role") else {}),
                    **({"assembly_step": p.get("assembly_step")} if p.get("assembly_step") is not None else {}),
                }
                for p in sr.get("parts", [])
            ],
        }
    if include_spec:
        summary["spec"] = spec
    return summary


def _api_bytes(
    path: str,
    timeout: float = 60.0,
    tool_name: Optional[str] = None,
) -> bytes:
    """Fetch binary artifacts (e.g. STL/PLY) from the live BioTop Studio server."""
    url = path if str(path).startswith(("http://", "https://")) else f"{STUDIO_URL}{path}"
    api_key = os.getenv("BIOTOPO_API_KEY", "").strip()
    headers: Dict[str, str] = {"X-Biotopo-Client": "antigravity_mcp"}
    if tool_name:
        headers["X-Biotopo-Tool"] = tool_name
    if api_key:
        headers["X-API-Key"] = api_key
    try:
        with httpx.Client(timeout=timeout, headers=headers) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return resp.content
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(f"Błąd BioTop Studio HTTP {exc.response.status_code} dla {path}: {exc.response.text}") from exc
    except httpx.ConnectError as exc:
        raise RuntimeError(f"BioTop Studio nie odpowiada pod {STUDIO_URL}.") from exc


@mcp.tool(annotations=_ANN_READ)
def biotopo_get_spec_schema() -> Dict[str, Any]:
    """Zwraca schemat BionicSpec (w tym bionic.design_scope i bionic.print_structure_mode), reguły projektowe, kształty, listę materiałów i stan skrzynki zadań."""
    pending = None
    try:
        pending = _api("GET", "/api/ai/pending_task", timeout=10.0, tool_name="biotopo_get_spec_schema")
    except Exception:
        pending = None
    return {
        "design_guidelines": SYSTEM_PROMPT,
        "schema": BionicSpec.model_json_schema(),
        "materials": {
            k: {
                "name": m.name,
                "process": m.process,
                "E_mpa": m.E_mpa,
                "yield_mpa": m.yield_mpa,
                "density_kg_m3": m.density_kg_m3,
            }
            for k, m in MATERIALS.items()
        },
        "presets": {k: v.project_name for k, v in PRESETS.items()},
        "printer_presets": PRINTER_PROFILES,
        "zone_roles": ["anchor", "ground_contact", "load", "keep_out", "solid_body", "room_cavity", "opening"],
        "zone_shapes": ["cylinder", "sphere", "box", "dome", "ellipsoid"],
        "stroke_kinds": ["spine", "plate", "ring", "cutout"],
        "construction_mode_options": [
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
        "bio_pattern_options": [
            "solid",
            "plant_venation",
            "arboreal_canopy",
            "bamboo_nodes",
            "trabecular_bone",
            "voronoi_truss",
            "gyroid",
            "schwarz_p",
            "schwarz_d",
            "spinodoid",
            "auxetic",
            "honeycomb_diatom",
            "nautilus_spiral",
            "euplectella_glass",
            "bouligand_helicoid",
            "auto_supreme",
            "hybrid_mix",
        ],
        "optimizer_method_options": ["simp", "stress_constrained", "bone_remodeling", "sko_tree", "auto_supreme", "hybrid_mix"],
        "primary_load_mode_options": ["auto", "custom"],
        "design_scope_options": ["conceptual", "print_3d"],
        "print_structure_mode_options": ["auto", "solid_slicer", "bionic_infill", "hollow_shell", "formwork_fill"],
        "internal_core_mode_options": list(INTERNAL_CORE_MODES),
        "design_scope_guide": {
            "conceptual": "Preludium technologii przyszłości (ZERO ograniczeń technologii produkcji): czysta fizyka MES i morfogeneza, struktury wewnętrzne (kość/TPMS/pusta powłoka/FGM) lub lity monolit na życzenie bez ograniczeń szalunku.",
            "print_3d": "Jedyny tryb realiów dzisiejszego wytwarzania (respektuje printer_profile, printer_bed_mm, nozzle_mm, zwisy oraz print_structure_mode).",
            "internal_core_mode": "Architektura wnętrza obiektu (dla trybu koncepcyjnego bez limitów produkcji oraz dla druku 3D przy bionic_infill): trabecular_bone, tpms_minimal, cellular_spinodoid, avian_pneumatic, hollow_shell, micro_truss, fgm_field, fractal_vascular, monolithic_solid.",
            "print_structure_mode": {
                "auto": "Dobór automatyczny z parametrów BionicSpec (formwork -> formwork_fill, hollow_wall_mm -> hollow_shell, itd.).",
                "solid_slicer": "Lity STL zewnętrzny przygotowany pod wypełnienie slicera.",
                "bionic_infill": "Ażur bioniczny w STL (opcjonalnie z zewnętrzną skórką przy enclosed_infill_shell=True).",
                "hollow_shell": "Pusta skorupa o zadanej grubości ścianki (z opcjonalnymi otworami drenażowymi).",
                "formwork_fill": "Drukowany szalunek/forma z otworem wlewowym i odpowietrznikami do zalewu kompozytem/pianką/betonem.",
            },
        },
        "mesh_quality_options": ["draft", "standard", "high", "ultra"],
        "antigravity_models": ANTIGRAVITY_MODELS,
        "effort_levels": EFFORT_LEVELS,
        "character_first_pipeline": (
            "Przepływ Character -> Two-Scale FEM -> 3D Mesh -> Print 3D: najpierw ustal `bionic.bio_pattern`, "
            "`bionic.construction_mode`, `bionic.spatial_freedom`, `optimizer.method`, `optimizer.target_safety_factor` i `loads.primary_load_mode`, "
            "a solver Hex8 MES użyje homogenizowanej sztywności i koncentracji naprężeń zanim wygeneruje gęstość i detal SDF."
        ),
        "antigravity_pending_task": pending,
    }


@mcp.tool(annotations=_ANN_READ)
def biotopo_get_state(include_full_spec: bool = True) -> Dict[str, Any]:
    """Pobiera aktualny stan projektu z działającego BioTop Studio (wymiary, etap, MES, komponenty spójne, druk 3D)."""
    data = _api("GET", "/api/state", timeout=30.0, tool_name="biotopo_get_state")
    return _compact_state(data, include_spec=include_full_spec)


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_get_pending_task(claim: bool = True) -> Dict[str, Any]:
    """Pobiera zadanie wysłane z UI BioTop Studio dla Antigravity (prompt, design_preferences, model, effort, max_iterations, ścieżki zdjęć/klatek)."""
    res = _api("GET", f"/api/ai/pending_task?claim={'true' if claim else 'false'}", timeout=15.0, tool_name="biotopo_get_pending_task")
    task = res.get("task")
    if not task or not res.get("has_pending", False):
        return {
            "has_pending": False,
            "last_task_id": task.get("task_id") if isinstance(task, dict) else None,
            "last_status": task.get("status") if isinstance(task, dict) else None,
            "message": "Brak oczekujących zadań w skrzynce Antigravity.",
        }
    task_type = str(task.get("task_type") or "design")
    critic_prov = str(task.get("critic_provider") or "antigravity_mcp")
    if task_type == "critic_review":
        hint = (
            "TRYB KRYTYKA (`task_type == 'critic_review'`): Pętla zewnętrznego Budowniczego (np. Claude) czeka na Twoją ocenę! "
            "1) Otwórz `task.current_render_path` oraz `task.reference_images` przez `read_file`. "
            "2) Przeanalizuj geometrię, proporcje, metryki z `task.critic_context` (SF, components, watertight, overhang). "
            "3) Wywołaj `biotopo_submit_critic_review(score_0_10=..., approved=..., defects=[...], strengths=[...], concrete_fix_instructions=[...], notes=...)`, "
            "aby natychmiast odblokować kolejną iterację Budowniczego."
        )
    elif critic_prov != "antigravity_mcp":
        hint = (
            f"TRYB MIESZANY (Budowniczy: Antigravity, Krytyk: {critic_prov}/{task.get('critic_model') or 'default'}): "
            "1) Respektuj `task.design_preferences` i obejrzyj `reference_images` przez `read_file`. "
            "2) Zbuduj/popraw model (`biotopo_apply_spec` / `biotopo_patch_spec` + `biotopo_run_stage(4)`). "
            f"3) Po każdej iteracji wywołaj `biotopo_critique_current_model(prompt=task.prompt, critic_provider='{critic_prov}', critic_model=task.critic_model)` "
            "i zastosuj zwrócone `concrete_fix_instructions`. "
            "4) Na końcu oznacz zadanie jako wykonane (`biotopo_complete_pending_task`)."
        )
    else:
        hint = (
            "1) Najpierw respektuj `task.design_preferences` (w tym `design_scope`, `print_structure_mode`, charakter `bio_pattern`, `construction_mode`, `spatial_freedom`, `optimizer_method`, `target_safety_factor`, kierunek obciążenia, wymiary) "
            "oraz obejrzyj `reference_images` przez read_file. "
            "2) W przypadku złożonej konstrukcji rozdziel pracę: podagent `pro` = Architekt + Krytyk Wizualny, `flash` = Budowniczy/Walidator. "
            "3) Zrealizuj co najmniej `max_iterations` cykli Wytwórz -> Render 4 rzutów (`biotopo_render_preview`) -> Oceń -> Popraw (`biotopo_patch_spec`/`biotopo_apply_spec`). "
            "4) Na końcu uruchom Etap 4 (`biotopo_run_stage(4)`) i oznacz zadanie jako wykonane (`biotopo_complete_pending_task`)."
        )
    return {
        "has_pending": res.get("has_pending", False),
        "task": task,
        "agent_workflow_hint": hint,
    }


@mcp.tool(annotations=_ANN_MUTATE_IDEM)
def biotopo_complete_pending_task(status: str = "completed", notes: str = "") -> Dict[str, Any]:
    """Oznacza oczekujące zadanie w skrzynce Antigravity jako ukończone (lub z uwagami)."""
    return _api(
        "POST",
        "/api/ai/complete_pending_task",
        payload={"status": status, "notes": notes},
        timeout=15.0,
        tool_name="biotopo_complete_pending_task",
    )


@mcp.tool(annotations=_ANN_MUTATE_IDEM)
def biotopo_submit_critic_review(
    score_0_10: float,
    approved: bool = False,
    defects: Optional[List[str]] = None,
    strengths: Optional[List[str]] = None,
    concrete_fix_instructions: Optional[List[str] | str] = None,
    notes: str = "",
) -> Dict[str, Any]:
    """Zapisuje ustrukturyzowaną ocenę Krytyka Antigravity i odblokowuje oczekującą iterację Budowniczego (np. Claude)."""
    if isinstance(concrete_fix_instructions, list):
        fixes_str = "\n".join(str(x).strip() for x in concrete_fix_instructions if str(x).strip())
    else:
        fixes_str = str(concrete_fix_instructions or "").strip()
    review = {
        "score_0_10": float(max(0.0, min(10.0, score_0_10))),
        "approved": bool(approved),
        "defects": list(defects or []),
        "strengths": list(strengths or []),
        "concrete_fix_instructions": fixes_str,
    }
    return _api(
        "POST",
        "/api/ai/complete_pending_task",
        payload={"status": "completed", "notes": notes, "critic_review": review},
        timeout=15.0,
        tool_name="biotopo_submit_critic_review",
    )


@mcp.tool(annotations=_ANN_LLM)
def biotopo_critique_current_model(
    prompt: str,
    critic_provider: str = "claude_cli",
    critic_model: Optional[str] = None,
    effort: str = "high",
    reference_ids: Optional[List[str]] = None,
    design_preferences: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Ocenia aktualny model w BioTop Studio za pomocą zewnętrznego Krytyka (np. claude_cli/opus, gemini_api, ollama_local)."""
    payload: Dict[str, Any] = {
        "prompt": prompt,
        "critic_provider": critic_provider,
        "critic_model": critic_model,
        "effort": effort,
        "reference_ids": list(reference_ids or []),
    }
    if design_preferences is not None:
        payload["design_preferences"] = design_preferences
    # server-side AI timeout is model/effort dependent (up to ~8-12 min for Opus/Fable high), see recommended_timeout_sec
    return _api("POST", "/api/ai/critique", payload=payload, timeout=780.0, tool_name="biotopo_critique_current_model")


@mcp.tool(annotations=_ANN_ANALYZE)
def biotopo_final_check(
    h_mm: Optional[float] = None,
    real_scale: Optional[bool] = None,
    self_weight: Optional[bool] = None,
    e_mode: Optional[str] = None,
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
) -> Dict[str, Any]:
    """Sprawdź gotową bryłę: MES na wokselach gotowej siatki (z wnętrzem), warunki brzegowe ze stref spec.

    Zwraca `final_check` (sf_p98 — ta sama miara co SF z optymalizacji, sf_max_excl — najsłabsze miejsce poza strefami
    podpór i sił, hotspot_mm, load_path_ok, loose_parts). Używaj przed oddaniem projektu: SF z optymalizacji bywa
    zawyżony na cienkich prętach i nie uwzględnia struktury wewnętrznej.
    """
    payload: Dict[str, Any] = {}
    if h_mm is not None:
        payload["h_mm"] = float(h_mm)
    if real_scale is not None:
        payload["real_scale"] = bool(real_scale)
    if self_weight is not None:
        payload["self_weight"] = bool(self_weight)
    if e_mode is not None:
        payload["e_mode"] = str(e_mode)
    if climate_loads is not None:
        payload["climate_loads"] = bool(climate_loads)
    if coating is not None:
        payload["coating"] = dict(coating)
    if export_deformation_field:
        payload["export_deformation_field"] = True
    if orthotropic_print_axis is not None:
        payload["orthotropic_print_axis"] = orthotropic_print_axis
    if buckling_modes is not None and int(buckling_modes) > 0:
        payload["buckling_modes"] = int(buckling_modes)
    if fatigue_cycles is not None:
        payload["fatigue_cycles"] = fatigue_cycles
    if buckling_target_factor is not None:
        payload["buckling_target_factor"] = float(buckling_target_factor)
    if fatigue_target_factor is not None:
        payload["fatigue_target_factor"] = float(fatigue_target_factor)
    if engine is not None:
        payload["engine"] = str(engine)
    if final_check_solver is not None:
        payload["final_check_solver"] = str(final_check_solver)
    if final_check_threads is not None:
        payload["final_check_threads"] = final_check_threads
    if precast_joints is not None:
        payload["precast_joints"] = dict(precast_joints)
    return _api("POST", "/api/final_check", payload=payload, timeout=600.0, tool_name="biotopo_final_check")


@mcp.tool(annotations=_ANN_ANALYZE)
def biotopo_coating_audit(
    process: str = "electroplating",
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Uruchamia audyt powłokowy D10 (`electroplating`, `dip_coating`, `spray_skin`) na bieżącej siatce w BioTop Studio."""
    payload: Dict[str, Any] = {"process": str(process)}
    if params is not None:
        payload["params"] = dict(params)
    return _api("POST", "/api/coating/audit", payload=payload, timeout=300.0, tool_name="biotopo_coating_audit")


@mcp.tool(annotations=_ANN_READ)
def biotopo_list_references() -> Dict[str, Any]:
    """Zwraca listę wgranych zdjęć i wyekstrahowanych klatek wideo referencyjnych w BioTop Studio."""
    return _api("GET", "/api/ai/references", timeout=15.0, tool_name="biotopo_list_references")


@mcp.tool(annotations=_ANN_READ)
def biotopo_export_exchange_bundle(
    include_spec: bool = True,
    include_schema_summary: bool = False,
    render_preview: bool = False,
) -> Dict[str, Any]:
    """Eksportuje ustandaryzowany pakiet wymiany AI (`biotopo.ai_exchange.v1`) ze stanem, metrykami MES/DfAM, walidacją i referencjami."""
    qs = (
        f"include_spec={'true' if include_spec else 'false'}"
        f"&include_schema_summary={'true' if include_schema_summary else 'false'}"
        f"&render_preview={'true' if render_preview else 'false'}"
    )
    return _api("GET", f"/api/ai/exchange/bundle?{qs}", timeout=60.0, tool_name="biotopo_export_exchange_bundle")


@mcp.tool(annotations=_ANN_READ)
def biotopo_validate_spec(spec_json: Optional[Dict[str, Any] | str] = None) -> Dict[str, Any]:
    """Waliduje deterministycznie podany JSON BionicSpec (lub aktualny projekt w Studio, jeśli brak argumentu) przed uruchomieniem MES."""
    if spec_json is None:
        return _api("POST", "/api/ai/validate_spec", timeout=15.0, tool_name="biotopo_validate_spec")
    try:
        raw_obj = json.loads(spec_json) if isinstance(spec_json, str) else spec_json
    except json.JSONDecodeError as exc:
        msg = f"Niepoprawny JSON BionicSpec: {exc}"
        return {"is_valid": False, "errors": [msg], "warnings": [], "formatted": msg}
    try:
        return _api("POST", "/api/ai/validate_spec", payload={"spec": raw_obj}, timeout=15.0, tool_name="biotopo_validate_spec")
    except Exception:
        val = validate_bionic_spec(raw_obj)
        val["formatted"] = format_validation_feedback(val)
        return val


def _normalize_mcp_engine(engine: Optional[str]) -> Optional[str]:
    if engine is None:
        return None
    norm = str(engine).strip().lower()
    if norm not in ("classic", "v2"):
        raise ValueError("Nieznany silnik: dozwolone 'classic' albo 'v2'.")
    return norm


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_apply_spec(
    spec_json: Dict[str, Any] | str,
    stop_at_stage: int = 1,
    provider_label: str = "Antigravity MCP (Natywny Agent)",
    strict: bool = True,
    engine: Optional[str] = None,
) -> Dict[str, Any]:
    """Waliduje i wysyła pełny obiekt BionicSpec JSON do BioTop Studio, odświeżając podgląd 3D.

    Args:
        spec_json: Słownik lub tekst JSON zgodny ze schematem BionicSpec.
        stop_at_stage: 1 = szybki szkic koncepcyjny (zalecane najpierw dla kontroli wymiarów),
            2 = fizyka MES 3D, 3 = siatka HD + CAD, 4 = pełny rurociąg z analizą druku 3D.
        provider_label: Etykieta źródła wyświetlana w UI BioTop Studio.
        engine: Opcjonalne nadpisanie silnika obliczeniowego: `"classic"` lub `"v2"`.
    """
    try:
        raw_obj = json.loads(spec_json) if isinstance(spec_json, str) else spec_json
    except json.JSONDecodeError as exc:
        raise ValueError(f"Niepoprawny JSON BionicSpec: {exc}") from exc
    norm_eng = _normalize_mcp_engine(engine)
    if norm_eng is not None and isinstance(raw_obj, dict):
        raw_obj = dict(raw_obj)
        raw_obj["engine"] = norm_eng
    validated = BionicSpec.model_validate(raw_obj)
    pre_val = validate_bionic_spec(validated)
    stage = max(1, min(4, int(stop_at_stage)))
    data = _api(
        "POST",
        "/api/import_subscription_json",
        payload={
            "json_text": validated.model_dump_json(),
            "stop_at_stage": stage,
            "provider_label": provider_label,
            "strict": bool(strict),
        },
        tool_name="biotopo_apply_spec",
    )
    compact = _compact_state(data, include_spec=False)
    compact["preflight_validation"] = {
        "is_valid": pre_val.get("is_valid"),
        "errors": pre_val.get("errors"),
        "warnings": pre_val.get("warnings"),
    }
    return compact


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_patch_spec(
    patch_json: Dict[str, Any] | str,
    stop_at_stage: int = 1,
    provider_label: str = "Antigravity MCP (Korekta iteracyjna)",
    engine: Optional[str] = None,
) -> Dict[str, Any]:
    """Częściowa (chirurgiczna) aktualizacja aktywnego BionicSpec bez przepisywania całości.

    Obsługuje scalanie słowników oraz przyrostowe operacje na listach po nazwie (`name`):
    - `upsert_strokes`: lista krzywych `OrganicStroke` do dodania lub podmiany wg `name`,
    - `remove_strokes`: lista nazw krzywych do usunięcia,
    - `upsert_zones`: lista stref `FunctionalZone` do dodania lub podmiany wg `name`,
    - `remove_zones`: lista nazw stref do usunięcia.
    - `engine`: opcjonalne nadpisanie silnika obliczeniowego (`"classic"` lub `"v2"`).
    """
    try:
        patch_obj = json.loads(patch_json) if isinstance(patch_json, str) else patch_json
    except json.JSONDecodeError as exc:
        raise ValueError(f"Niepoprawny JSON patch_json: {exc}") from exc
    if not isinstance(patch_obj, dict):
        raise ValueError("patch_json musi być słownikiem / obiektem JSON.")
    norm_eng = _normalize_mcp_engine(engine)
    if norm_eng is not None:
        patch_obj = dict(patch_obj)
        patch_obj["engine"] = norm_eng
    stage = max(1, min(4, int(stop_at_stage)))
    data = _api(
        "POST",
        "/api/ai/patch_spec",
        payload={
            "patch": patch_obj,
            "stop_at_stage": stage,
            "provider_label": provider_label,
        },
        tool_name="biotopo_patch_spec",
    )
    compact = _compact_state(data, include_spec=False)
    if isinstance(data.get("spec"), dict):
        try:
            pre_val = validate_bionic_spec(BionicSpec.model_validate(data["spec"]))
            compact["preflight_validation"] = {
                "is_valid": pre_val.get("is_valid"),
                "errors": pre_val.get("errors"),
                "warnings": pre_val.get("warnings"),
            }
        except Exception:
            pass
    return compact


@mcp.tool(annotations=_ANN_MUTATE_IDEM, structured_output=False)
def biotopo_render_preview(
    include_zones: bool = True,
    annotate_engineering_grid: bool = True,
) -> List[Any]:
    """Renderuje aktualny model 3D (lub szkic Etapu 1) w 4 rzutach: Iso 3D, Przód XZ, Bok YZ, Góra XY wraz z wymiarami i metrykami.

    Zwraca bezpośrednio obraz PNG do oceny wzrokowej oraz dokładną ścieżkę pliku `preview_path` i statystyki.
    """
    res = _api(
        "POST",
        f"/api/preview_render?include_zones={'true' if include_zones else 'false'}"
        f"&annotate_engineering_grid={'true' if annotate_engineering_grid else 'false'}",
        timeout=60.0,
        tool_name="biotopo_render_preview",
    )
    preview_raw = res.get("preview_path")
    preview_path = Path(preview_raw) if preview_raw else None
    meta_json = json.dumps(res, ensure_ascii=False, indent=2)
    if preview_path and preview_path.is_file():
        return [Image(path=preview_path, format="png"), meta_json]
    preview_url = res.get("preview_url")
    if preview_url:
        full_url = preview_url if str(preview_url).startswith(("http://", "https://")) else f"{STUDIO_URL}{preview_url}"
        api_key = os.getenv("BIOTOPO_API_KEY", "").strip()
        headers = {"X-API-Key": api_key} if api_key else None
        try:
            with httpx.Client(timeout=30.0, headers=headers) as client:
                img_resp = client.get(full_url)
                img_resp.raise_for_status()
                return [Image(data=img_resp.content, format="png"), meta_json]
        except Exception as exc:
            res = {**res, "preview_download_error": str(exc)}
            meta_json = json.dumps(res, ensure_ascii=False, indent=2)
    return [meta_json]


@mcp.tool(annotations=_ANN_LLM)
def biotopo_run_iterative_job(
    prompt: str,
    provider: str = "claude_cli",
    model_name: Optional[str] = None,
    effort: str = "high",
    max_iterations: int = 3,
    force_full_iterations: bool = True,
    refine: bool = False,
    wait_for_completion: bool = True,
    wait: bool = True,
    critic_provider: Optional[str] = None,
    critic_model: Optional[str] = None,
    architect_provider: Optional[str] = None,
    architect_model: Optional[str] = None,
    stop_at_stage: int = 4,
    design_preferences: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Uruchamia pętlę AI (Charakter -> Architekt -> Konstruktor -> Walidator -> MES -> Krytyk 4 rzutów) na wskazanym dostawcy w Studio."""
    job = _api(
        "POST",
        "/api/ai/start_job",
        payload={
            "prompt": prompt,
            "provider": provider,
            "model_name": model_name,
            "effort": effort,
            "max_iterations": max(1, min(8, int(max_iterations))),
            "force_full_iterations": bool(force_full_iterations),
            "refine": bool(refine),
            "stop_at_stage": max(1, min(4, int(stop_at_stage))),
            "critic_provider": critic_provider,
            "critic_model": critic_model,
            "architect_provider": architect_provider,
            "architect_model": architect_model,
            "design_preferences": design_preferences,
        },
        timeout=30.0,
        tool_name="biotopo_run_iterative_job",
    )
    should_wait = bool(wait_for_completion and wait)
    if not should_wait or job.get("status") != "running":
        return job
    job_id = job["job_id"]
    deadline = time.time() + 900.0
    while time.time() < deadline:
        time.sleep(2.0)
        cur = _api("GET", f"/api/ai/job/{job_id}", timeout=15.0, tool_name="biotopo_run_iterative_job")
        if cur.get("status") != "running":
            return cur
    final_cur = _api("GET", f"/api/ai/job/{job_id}", timeout=15.0, tool_name="biotopo_run_iterative_job")
    if final_cur.get("status") == "running":
        final_cur["timed_out"] = True
        final_cur["timeout_message"] = (
            f"Przekroczono limit oczekiwania 900s dla zadania {job_id} — nadal działa w tle."
        )
    return final_cur


@mcp.tool(annotations=_ANN_READ)
def biotopo_get_job_status(job_id: str) -> Dict[str, Any]:
    """Pobiera aktualny status, postęp i historię iteracji zadania AI (`job_id`) uruchomionego w tle."""
    cleaned_id = str(job_id or "").strip()
    if not cleaned_id or "/" in cleaned_id or "\\" in cleaned_id or ".." in cleaned_id:
        raise ValueError("Niepoprawny identyfikator job_id.")
    return _api("GET", f"/api/ai/job/{cleaned_id}", timeout=15.0, tool_name="biotopo_get_job_status")


@mcp.tool(annotations=_ANN_MUTATE_IDEM)
def biotopo_load_preset(preset_id: str, stop_at_stage: int = 1) -> Dict[str, Any]:
    """Ładuje jeden z wbudowanych wzorców startowych i zatrzymuje na wybranym etapie (1..4)."""
    if preset_id not in PRESETS:
        raise ValueError(f"Nieznany preset '{preset_id}'. Dostępne: {list(PRESETS.keys())}")
    stage = max(1, min(4, int(stop_at_stage)))
    data = _api("POST", f"/api/preset/{preset_id}?stop_at_stage={stage}", tool_name="biotopo_load_preset")
    return _compact_state(data, include_spec=True)


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_scale_layout(
    target_size_mm: Optional[List[float]] = None,
    uniform_scale: Optional[float] = None,
    preserve_bolt_holes: bool = True,
) -> Dict[str, Any]:
    """Etap 1: Skaluje aktywny model (proporcjonalnie lub do wymiarów [X, Y, Z] mm) bez zmiany średnic śrub."""
    payload: Dict[str, Any] = {"preserve_bolt_holes": bool(preserve_bolt_holes)}
    if target_size_mm is not None:
        if len(target_size_mm) != 3:
            raise ValueError("target_size_mm musi mieć dokładnie 3 liczby: [X, Y, Z] w mm.")
        payload["target_size_mm"] = [float(v) for v in target_size_mm]
    if uniform_scale is not None:
        payload["uniform_scale"] = float(uniform_scale)
    data = _api("POST", "/api/stage/layout", payload=payload, timeout=30.0, tool_name="biotopo_scale_layout")
    return _compact_state(data, include_spec=False)


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_run_stage(
    stage: int,
    split_for_bed: bool = False,
    add_dowel_pins: bool = True,
    printer_profile: Optional[str] = None,
    split_style: str = "bio_wave_2d",
    seam_clearance_mm: float = 0.20,
    stress_guided: bool = True,
    split_trigger: str = "bed_overflow",
    target_modules: Optional[int] = None,
    grid_divisions: Optional[List[int]] = None,
    joinery_target: Optional[str] = None,
    wedge_angle_deg: Optional[float] = None,
    tendon_diameter_mm: float = 4.5,
    engine: Optional[str] = None,
) -> Dict[str, Any]:
    """Uruchamia wybrany etap rurociągu (1=Layout, 2=MES 3D, 3=Siatka HD + CAD, 4=DfAM/Podział pod stół).

    Args:
        engine: Opcjonalne przełączenie silnika obliczeniowego (`"classic"` lub `"v2"`) przed uruchomieniem etapu.
    """
    s = int(stage)
    if s not in (1, 2, 3, 4):
        raise ValueError("Parametr stage musi wynosić 1, 2, 3 lub 4.")
    norm_eng = _normalize_mcp_engine(engine)
    if norm_eng is not None:
        data = _api(
            "POST",
            "/api/ai/patch_spec",
            payload={
                "patch": {"engine": norm_eng},
                "stop_at_stage": s,
                "provider_label": "Antigravity MCP (engine switch)",
            },
            tool_name="biotopo_run_stage",
        )
        if s < 4:
            return _compact_state(data, include_spec=False)
    if s == 1:
        data = _api("POST", "/api/stage/layout", payload={}, tool_name="biotopo_run_stage")
    elif s == 2:
        data = _api("POST", "/api/stage/fem", tool_name="biotopo_run_stage")
    elif s == 3:
        data = _api("POST", "/api/stage/mesh", tool_name="biotopo_run_stage")
    elif s == 4:
        payload: Dict[str, Any] = {
            "split_for_bed": bool(split_for_bed),
            "add_dowel_pins": bool(add_dowel_pins),
            "split_style": split_style,
            "seam_clearance_mm": float(seam_clearance_mm),
            "stress_guided": bool(stress_guided),
            "split_trigger": split_trigger,
            "tendon_diameter_mm": float(tendon_diameter_mm),
        }
        if printer_profile is not None:
            payload["printer_profile"] = printer_profile
        if target_modules is not None:
            payload["target_modules"] = int(target_modules)
        if grid_divisions is not None:
            payload["grid_divisions"] = [int(v) for v in grid_divisions]
        if joinery_target is not None:
            payload["joinery_target"] = joinery_target
        if wedge_angle_deg is not None:
            payload["wedge_angle_deg"] = float(wedge_angle_deg)
        data = _api("POST", "/api/stage/print_prep", payload=payload, tool_name="biotopo_run_stage")
    else:
        raise ValueError("Parametr stage musi wynosić 1, 2, 3 lub 4.")
    return _compact_state(data, include_spec=False)


@mcp.tool(annotations=_ANN_EXPORT)
def biotopo_export_cad(
    target: str = "freecad",
    launch_gui: bool = False,
    step_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Eksportuje aktualny model do FreeCAD (.FCStd/.STEP), pełnej bryły STEP (`step_body`) lub Blendera (.blend) i opcjonalnie otwiera GUI."""
    t = target.strip().lower()
    if t == "freecad":
        return _api("POST", f"/api/open_freecad?launch_gui={'true' if launch_gui else 'false'}", tool_name="biotopo_export_cad")
    if t == "blender":
        return _api("POST", f"/api/open_blender?launch_gui={'true' if launch_gui else 'false'}", tool_name="biotopo_export_cad")
    if t == "step_body":
        url_path = "/api/download/step_body"
        raw_bytes = _api_bytes(url_path, timeout=240.0, tool_name="biotopo_export_cad")
        res: Dict[str, Any] = {
            "status": "ok",
            "url": f"{STUDIO_URL}{url_path}",
            "bytes": len(raw_bytes),
            "message": f"Wygenerowano plik STEP bryły (faceted, {len(raw_bytes)} B) pod {url_path}.",
        }
        if str(step_mode or "").strip().lower() == "smooth_nurbs":
            res["warning"] = "smooth_nurbs removed in 1.4.1"
        return res
    raise ValueError("Parametr target musi być 'freecad', 'blender' lub 'step_body'.")


@mcp.tool(annotations=_ANN_READ)
def biotopo_bench_list_tasks(category: Optional[str] = None) -> Dict[str, Any]:
    """Pobiera listę zadań benchmarkowych BioTop-Bench (D13), opcjonalnie przefiltrowaną po kategorii."""
    path = "/api/bench/tasks"
    if category is not None and str(category).strip():
        path = f"{path}?category={quote(str(category).strip())}"
    return _api("GET", path, timeout=15.0, tool_name="biotopo_bench_list_tasks")


@mcp.tool(annotations=_ANN_READ)
def biotopo_bench_get_task(task_id: str) -> Dict[str, Any]:
    """Pobiera definicję i kryteria oceny pojedynczego zadania BioTop-Bench (D13) o podanym `task_id`."""
    cleaned_id = str(task_id or "").strip()
    if not cleaned_id or "/" in cleaned_id or "\\" in cleaned_id or ".." in cleaned_id:
        raise ValueError("Niepoprawny identyfikator task_id.")
    return _api("GET", f"/api/bench/tasks/{quote(cleaned_id)}", timeout=15.0, tool_name="biotopo_bench_get_task")


@mcp.tool(annotations=_ANN_ANALYZE)
def biotopo_bench_evaluate(
    task_id: str,
    spec: Dict[str, Any],
    mesh_quality: str = "draft",
    run_final_body: bool = True,
) -> Dict[str, Any]:
    """Ocenia specyfikację BionicSpec dla zadania BioTop-Bench (D13) i zwraca wynik punktowy oraz bramki fizyczne."""
    cleaned_id = str(task_id or "").strip()
    if not cleaned_id or "/" in cleaned_id or "\\" in cleaned_id or ".." in cleaned_id:
        raise ValueError("Niepoprawny identyfikator task_id.")
    payload: Dict[str, Any] = {
        "task_id": cleaned_id,
        "spec": spec,
        "mesh_quality": str(mesh_quality or "draft"),
        "run_final_body": bool(run_final_body),
    }
    return _api("POST", "/api/bench/evaluate", payload=payload, timeout=180.0, tool_name="biotopo_bench_evaluate")


# ---------------------------------------------------------------------------
# MCP 2.0 Resources
# ---------------------------------------------------------------------------


@mcp.resource(
    "biotopo://state",
    name="biotopo_state",
    title="Aktualny stan BioTop Studio",
    description="Kompaktowy stan projektu: wymiary, etap, MES, komponenty spójne, druk 3D i split_report.",
    mime_type="application/json",
)
def resource_state() -> str:
    data = _api("GET", "/api/state", timeout=20.0, tool_name="resource:biotopo://state")
    return json.dumps(_compact_state(data, include_spec=False), ensure_ascii=False, indent=2)


@mcp.resource(
    "biotopo://metrics",
    name="biotopo_metrics",
    title="Metryki fizyczne i DfAM",
    description="Skoncentrowane metryki weryfikacji RLVR: SF, final_check, masa, szczelność, grubość ścianki, kanały Murraya.",
    mime_type="application/json",
)
def resource_metrics() -> str:
    data = _api("GET", "/api/state", timeout=20.0, tool_name="resource:biotopo://metrics")
    sm = data.get("solver_meta") or {}
    pr = data.get("print_report") or {}
    fc = data.get("final_check") or sm.get("final_check")
    payload = {
        "state_version": data.get("state_version"),
        "active_stage": data.get("active_stage"),
        "safety_factor": sm.get("safety_factor"),
        "target_safety_factor": sm.get("target_safety_factor"),
        "sf_source": sm.get("sf_source"),
        "max_von_mises_mpa": sm.get("max_von_mises_mpa"),
        "max_displacement_mm": sm.get("max_displacement_mm"),
        "first_eigenfreq_hz": sm.get("first_eigenfreq_hz"),
        "buckling_load_factor": sm.get("buckling_load_factor"),
        "connected_components": sm.get("connected_components"),
        "faces": sm.get("faces"),
        "sdf_accel_backend": sm.get("sdf_accel_backend"),
        "is_watertight": pr.get("is_watertight"),
        "selected_mass_g": pr.get("selected_mass_g"),
        "measured_min_wall_mm": pr.get("measured_min_wall_mm"),
        "wall_thickness_ok": pr.get("wall_thickness_ok"),
        "supports_needed": pr.get("supports_needed"),
        "best_orientation_overhang_pct": pr.get("best_orientation_overhang_pct"),
        "final_check": fc,
        "formwork_report": data.get("formwork_report") or sm.get("formwork_report"),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.resource(
    "biotopo://spec",
    name="biotopo_spec",
    title="Aktywny BionicSpec JSON",
    description="Pełna aktualna specyfikacja BionicSpec aktywnego projektu w BioTop Studio.",
    mime_type="application/json",
)
def resource_spec() -> str:
    data = _api("GET", "/api/state", timeout=20.0, tool_name="resource:biotopo://spec")
    return json.dumps(data.get("spec") or {}, ensure_ascii=False, indent=2)


@mcp.resource(
    "biotopo://materials",
    name="biotopo_materials",
    title="Katalog materiałów fizycznych",
    description="Lista materiałów inżynierskich i druku 3D dostępnych w BIOTOP (E, granica plastyczności, gęstość).",
    mime_type="application/json",
)
def resource_materials() -> str:
    payload = {
        k: {
            "name": m.name,
            "process": m.process,
            "E_mpa": m.E_mpa,
            "yield_mpa": m.yield_mpa,
            "density_kg_m3": m.density_kg_m3,
        }
        for k, m in MATERIALS.items()
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.resource(
    "biotopo://presets",
    name="biotopo_presets",
    title="Katalog wzorców startowych",
    description="Wbudowane presety bioniczne gotowe do załadowania przez biotopo_load_preset.",
    mime_type="application/json",
)
def resource_presets() -> str:
    payload = {k: v.project_name for k, v in PRESETS.items()}
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.resource(
    "biotopo://stl",
    name="biotopo_stl",
    title="Aktualna siatka STL",
    description="Binarna siatka 3D ostatniego wygenerowanego modelu (latest_bionic.stl).",
    mime_type="model/stl",
)
def resource_stl() -> bytes:
    data = _api("GET", "/api/state", timeout=20.0, tool_name="resource:biotopo://stl")
    stl_url = data.get("stl_url")
    if stl_url:
        return _api_bytes(str(stl_url), timeout=60.0, tool_name="resource:biotopo://stl")
    stl_raw = (data.get("solver_meta") or {}).get("stl_path")
    if stl_raw and Path(stl_raw).is_file():
        return Path(stl_raw).read_bytes()
    raise RuntimeError("Brak wygenerowanej siatki STL — uruchom najpierw biotopo_run_stage(3).")


# ---------------------------------------------------------------------------
# MCP 2.0 Prompts
# ---------------------------------------------------------------------------


@mcp.prompt(
    name="zero_bias_architect",
    title="Zero-Bias Organic Architect",
    description="Szablon projektowania bionicznego z pierwszych zasad fizyki (Generate -> 4-View -> Vision Critic -> Refine).",
)
def prompt_zero_bias_architect(
    goal: str,
    scope: str = "conceptual",
    dimensions_mm: str = "180x120x100",
) -> str:
    return (
        f"Zaprojektuj bioniczny obiekt w BioTop Studio dla celu: **{goal}**.\n"
        f"- Tryb `bionic.design_scope`: `{scope}` (`conceptual` = czysta fizyka bez limitów produkcji; `print_3d` = audyt DfAM).\n"
        f"- Orientacyjne wymiary gabarytowe: `{dimensions_mm}` mm (układ ze środkiem w `(0,0,0)`).\n"
        "Przepływ obowiązkowy:\n"
        "1. Odczytaj zasób `biotopo://materials` oraz wywołaj `biotopo_get_spec_schema`.\n"
        "2. Zwaliduj JSON przez `biotopo_validate_spec` i wgraj szkic `biotopo_apply_spec(stop_at_stage=1)`.\n"
        "3. Obejrzyj `biotopo_render_preview`, popraw proporcje przez `biotopo_patch_spec`.\n"
        "4. Uruchom kolejno `biotopo_run_stage(2)`, `biotopo_run_stage(3)`, `biotopo_run_stage(4)`.\n"
        "5. Sprawdź `biotopo_final_check()` i upewnij się, że `connected_components == 1`, `is_watertight == true`, a `sf_p98 >= target`.\n"
        "6. Wywołaj `biotopo_open_3d_viewer()` aby otworzyć interaktywny podgląd 3D z CT Scan i liniami Wolffa."
    )


@mcp.prompt(
    name="dfam_critic",
    title="DfAM & Structural Critic",
    description="Audyt gotowego modelu pod kątem druku 3D, `final_check`, grubości ścianek, zwisów i złączy.",
)
def prompt_dfam_critic(
    target_printer: str = "bambu_p1s",
    min_sf: float = 1.8,
) -> str:
    return (
        f"Przeprowadź rygorystyczny audyt DfAM i wytrzymałościowy bieżącego modelu pod drukarkę `{target_printer}` (min SF = `{min_sf}`).\n"
        "1. Odczytaj `biotopo://metrics` oraz uruchom `biotopo_final_check()`.\n"
        "2. Wyrenderuj 4 rzuty przez `biotopo_render_preview(include_zones=True)` i sprawdź hotspoty naprężeń.\n"
        "3. Oceń: `is_watertight`, `connected_components`, `measured_min_wall_mm`, `best_orientation_overhang_pct`, `supports_needed`.\n"
        "4. Jeśli model przekracza stół roboczy, zaproponuj podział `biotopo_run_stage(4, split_for_bed=True, split_style='voussoir_wedge')`.\n"
        "5. Zwróć listę konkretnych zaleceń `concrete_fix_instructions` do poprawy w `biotopo_patch_spec`."
    )


@mcp.prompt(
    name="keystone_bridge",
    title="Keystone Voussoir Arch Bridge",
    description="Szybki start dla 7-elementowego mostu łukowego bez kleju ze zwornikiem Keystone.",
)
def prompt_keystone_bridge(
    span_mm: float = 360.0,
    load_n: float = 500.0,
) -> str:
    return (
        f"Stwórz modułowy bioniczny most łukowy o rozpiętości `{span_mm}` mm przenoszący obciążenie `{load_n}` N "
        "w trybie `print_3d` z podziałem samoklinującym `voussoir_wedge` (ze zwornikiem *Keystone*, bez kleju).\n"
        "1. Przygotuj specyfikację z dwiema strefami `ground_contact` na końcach i strefą `load` w szczycie łuku.\n"
        "2. Ustaw `material: 'petg'` lub `'pla_plus'`, `optimizer.target_safety_factor: 2.2`, `bionic.design_scope: 'print_3d'`.\n"
        "3. Zbuduj model do Etapu 3, następnie uruchom `biotopo_run_stage(4, split_for_bed=True, split_style='voussoir_wedge', target_modules=7)`.\n"
        "4. Obejrzyj wynik w `biotopo_render_preview` i `biotopo_open_3d_viewer()`."
    )


VIEWER_APP_URI = "ui://biotopo/viewer.html"
VIEWER_HTML_PATH = Path(__file__).resolve().parent / "mcp_apps" / "viewer.html"
_VIEWER_MAX_STL_BYTES = 2_500_000

_VIEWER_TOOL_META: Dict[str, Any] = {
    "ui": {"resourceUri": VIEWER_APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "BIOTOP 3D", "hideFloatingComposer": True},
            {"type": "global", "title": "BIOTOP 3D Viewer"},
        ]
    },
}
_APP_ONLY_META: Dict[str, Any] = {"ui": {"visibility": ["app"]}}


def _viewer_payload_from_state(
    data: Dict[str, Any],
    *,
    view_mode: str = "solid",
    ct_axis: str = "z",
    ct_slice: float = 1.0,
    show_wolff: bool = True,
) -> Dict[str, Any]:
    spec = data.get("spec") or {}
    compact = _compact_state(data, include_spec=False)
    zones = [
        {
            "name": z.get("name"),
            "role": z.get("role"),
            "center_mm": z.get("center_mm"),
        }
        for z in (spec.get("zones") or [])[:24]
        if isinstance(z, dict)
    ]
    strokes = [
        {
            "name": s.get("name"),
            "kind": s.get("kind"),
            "points_mm": s.get("points_mm"),
        }
        for s in (spec.get("strokes") or [])[:16]
        if isinstance(s, dict)
    ]
    return {
        "project_name": compact.get("project_name") or "BIOTOP 3D Viewer",
        "state_version": compact.get("state_version"),
        "active_stage": compact.get("active_stage"),
        "view_mode": view_mode if view_mode in ("solid", "xray", "wire") else "solid",
        "ct_axis": ct_axis.lower() if ct_axis.lower() in ("x", "y", "z") else "z",
        "ct_slice": float(max(0.05, min(1.0, ct_slice))),
        "show_wolff": bool(show_wolff),
        "solver_meta": compact.get("solver_meta") or {},
        "print_report": compact.get("print_report") or {},
        "zones": zones,
        "strokes": strokes,
    }


@mcp.resource(
    VIEWER_APP_URI,
    name="biotopo_3d_viewer_app",
    title="BIOTOP 3D Viewer (MCP App)",
    description="Interaktywny widżet 3D WebGL (CT Scan, RTG Fresnela, linie Wolffa i strefy) w czacie MCP.",
    mime_type="text/html;profile=mcp-app",
    meta={
        "ui": {"prefersBorder": False},
        "com.google.antigravity/ui": {"scrollable": False},
    },
)
def resource_viewer_app() -> str:
    override = os.getenv("BIOTOPO_MCP_APP_HTML", "").strip()
    html_path = Path(override) if override else VIEWER_HTML_PATH
    if not html_path.is_file():
        raise FileNotFoundError(f"Brak pliku MCP App HTML: {html_path}")
    return html_path.read_text(encoding="utf-8")


@mcp.tool(
    title="BIOTOP 3D Viewer",
    annotations=_ANN_READ,
    meta=_VIEWER_TOOL_META,
)
def biotopo_open_3d_viewer(
    view_mode: str = "solid",
    ct_axis: str = "z",
    ct_slice: float = 1.0,
    show_wolff: bool = True,
) -> Dict[str, Any]:
    """Otwiera interaktywny podgląd 3D MCP App (CT Scan, RTG Fresnela, linie Wolffa i metryki MES) w czacie lub panelu bocznym."""
    try:
        data = _api("GET", "/api/state", timeout=15.0, tool_name="biotopo_open_3d_viewer")
        return _viewer_payload_from_state(
            data,
            view_mode=view_mode,
            ct_axis=ct_axis,
            ct_slice=ct_slice,
            show_wolff=show_wolff,
        )
    except Exception as exc:
        return {
            "project_name": "BIOTOP 3D Viewer",
            "view_mode": view_mode if view_mode in ("solid", "xray", "wire") else "solid",
            "ct_axis": ct_axis.lower() if ct_axis.lower() in ("x", "y", "z") else "z",
            "ct_slice": float(max(0.05, min(1.0, ct_slice))),
            "show_wolff": bool(show_wolff),
            "offline": True,
            "message": str(exc),
        }


@mcp.tool(
    title="Viewer: Fetch Live STL Mesh",
    annotations=_ANN_READ,
    meta=_APP_ONLY_META,
)
def biotopo_viewer_get_mesh() -> Dict[str, Any]:
    """Narzędzie wewnętrzne (tylko dla MCP App): pobiera aktywną siatkę STL (base64) i metryki bez obciążania kontekstu modelu."""
    data = _api("GET", "/api/state", timeout=20.0, tool_name="biotopo_viewer_get_mesh")
    payload = _viewer_payload_from_state(data)
    raw_bytes: Optional[bytes] = None
    stl_url = data.get("stl_url")
    if stl_url:
        try:
            raw_bytes = _api_bytes(str(stl_url), timeout=30.0, tool_name="biotopo_viewer_get_mesh")
        except Exception:
            raw_bytes = None
    if raw_bytes is None:
        stl_raw = (data.get("solver_meta") or {}).get("stl_path")
        if stl_raw and Path(stl_raw).is_file():
            raw_bytes = Path(stl_raw).read_bytes()
    if raw_bytes:
        if len(raw_bytes) <= _VIEWER_MAX_STL_BYTES:
            payload["stl_base64"] = base64.b64encode(raw_bytes).decode("ascii")
            payload["stl_bytes"] = len(raw_bytes)
            payload["is_truncated"] = False
        else:
            payload["stl_base64"] = None
            payload["stl_bytes"] = len(raw_bytes)
            payload["is_truncated"] = True
            payload["message"] = (
                f"Siatka STL ({len(raw_bytes) / 1_048_576:.1f} MB) przekracza limit podglądu inline "
                f"({_VIEWER_MAX_STL_BYTES / 1_048_576:.1f} MB)."
            )
    else:
        payload["stl_base64"] = None
        payload["message"] = "Brak wygenerowanej siatki STL — uruchom biotopo_run_stage(3)."
    return payload


# ---------------------------------------------------------------------------
# Streamable HTTP / Bearer Auth helpers
# ---------------------------------------------------------------------------


@mcp.custom_route("/health", methods=["GET"])
async def _health_route(request: Any) -> Any:
    from starlette.responses import JSONResponse

    return JSONResponse(
        {
            "status": "ok",
            "server": "biotopo-studio",
            "protocol": "mcp-2.0",
            "studio_url": STUDIO_URL,
            "auth_required": bool(os.getenv("BIOTOPO_MCP_TOKEN", "").strip()),
        }
    )


class _BearerAuthMiddleware:
    """Optional Bearer token guard for remote Streamable HTTP MCP deployments."""

    def __init__(self, app: Any, token: str, exempt_paths: tuple[str, ...] = ("/health",)) -> None:
        self.app = app
        self.token = token
        self.exempt_paths = exempt_paths

    async def __call__(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http":
            path = str(scope.get("path") or "")
            if path not in self.exempt_paths:
                headers = dict(scope.get("headers") or [])
                raw_auth = headers.get(b"authorization", b"").decode("latin1").strip()
                provided = raw_auth[7:].strip() if raw_auth.lower().startswith("bearer ") else ""
                if not provided or not hmac.compare_digest(provided, self.token):
                    body = json.dumps({"error": "unauthorized", "message": "Missing or invalid Bearer token."}).encode("utf-8")
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 401,
                            "headers": [
                                (b"content-type", b"application/json"),
                                (b"www-authenticate", b'Bearer realm="biotopo-mcp"'),
                            ],
                        }
                    )
                    await send({"type": "http.response.body", "body": body})
                    return
        await self.app(scope, receive, send)


def build_http_app(
    *,
    streamable_http_path: str = "/mcp",
    stateless_http: bool = False,
    host: str = "127.0.0.1",
    bearer_token: Optional[str] = None,
) -> Any:
    """Build the Starlette ASGI app for Streamable HTTP MCP (/mcp) with optional Bearer auth."""
    app = mcp.streamable_http_app(
        streamable_http_path=streamable_http_path,
        stateless_http=stateless_http,
        host=host,
    )
    tok = (bearer_token if bearer_token is not None else os.getenv("BIOTOPO_MCP_TOKEN", "")).strip()
    if tok:
        return _BearerAuthMiddleware(app, token=tok)
    return app


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="BioTop Studio MCP 2.0 Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http", "sse"],
        default=os.getenv("BIOTOPO_MCP_TRANSPORT", "stdio"),
        help="Transport MCP (domyślnie: stdio; zdalnie: streamable-http).",
    )
    parser.add_argument("--host", default=os.getenv("BIOTOPO_MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("BIOTOPO_MCP_PORT", "8082")))
    parser.add_argument("--path", default=os.getenv("BIOTOPO_MCP_PATH", "/mcp"))
    parser.add_argument("--stateless", action="store_true", help="Tryb bezstanowy HTTP MCP.")
    args = parser.parse_args(argv)

    if args.transport == "streamable-http":
        import uvicorn

        asgi_app = build_http_app(
            streamable_http_path=args.path,
            stateless_http=args.stateless,
            host=args.host,
        )
        uvicorn.run(asgi_app, host=args.host, port=args.port, log_level="info")
    elif args.transport == "sse":
        mcp.run(transport="sse", host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

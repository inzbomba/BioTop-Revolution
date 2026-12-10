"""Prompt-First Auto-Director, Nature Strategy Autofusion, Targeted Refinement, Diff & Recipes."""

from __future__ import annotations

import json
import math
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from biotopo.ai.router import (
    AIRouter,
    _VALID_MODES,
    _VALID_OPT_METHODS,
    _VALID_PATTERNS,
    apply_design_preferences,
    recommend_optimizer_for_character,
)
from biotopo.ai.validator import validate_bionic_spec
from biotopo.materials import MATERIALS
from biotopo.models import (
    BASE_CONSTRUCTION_MODES,
    BionicSpec,
    INTERNAL_CORE_MODES,
    PRESETS,
    _CONSTRUCTION_MODE_ALIASES,
    _INTERNAL_CORE_MODE_ALIASES,
    _PATTERN_ALIASES,
    rescale_spec_geometry,
)

BASE_STRATEGIES: Tuple[str, ...] = (
    "trabecular_bone",
    "plant_venation",
    "arboreal_canopy",
    "bamboo_nodes",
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
    "solid",
)

STRATEGY_CATALOG: Dict[str, Dict[str, str]] = {
    "trabecular_bone": {
        "label_pl": "Kość gąbczasta (Wolff)",
        "label_en": "Trabecular Bone (Wolff)",
        "axis": "organic",
        "color": "#10b981",
    },
    "plant_venation": {
        "label_pl": "Unerwienie roślinne",
        "label_en": "Plant Venation",
        "axis": "organic",
        "color": "#22c55e",
    },
    "arboreal_canopy": {
        "label_pl": "Korona drzewa (SKO)",
        "label_en": "Arboreal Canopy (SKO)",
        "axis": "organic",
        "color": "#84cc16",
    },
    "bamboo_nodes": {
        "label_pl": "Węzły bambusa",
        "label_en": "Bamboo Nodes",
        "axis": "organic",
        "color": "#14b8a6",
    },
    "voronoi_truss": {
        "label_pl": "Kratownica Woronoja",
        "label_en": "Voronoi Lattice",
        "axis": "mathematical",
        "color": "#0ea5e9",
    },
    "gyroid": {
        "label_pl": "Gyroid (TPMS)",
        "label_en": "Gyroid (TPMS)",
        "axis": "mathematical",
        "color": "#38bdf8",
    },
    "schwarz_p": {
        "label_pl": "Schwarz P (TPMS)",
        "label_en": "Schwarz P (TPMS)",
        "axis": "mathematical",
        "color": "#6366f1",
    },
    "schwarz_d": {
        "label_pl": "Schwarz D Diament",
        "label_en": "Schwarz D Diamond",
        "axis": "mathematical",
        "color": "#8b5cf6",
    },
    "spinodoid": {
        "label_pl": "Spinodoida Gaussa",
        "label_en": "Gaussian Spinodoid",
        "axis": "mathematical",
        "color": "#a855f7",
    },
    "auxetic": {
        "label_pl": "Auksetyk (u=-Poisson)",
        "label_en": "Auxetic Meta-Lattice",
        "axis": "mathematical",
        "color": "#ec4899",
    },
    "honeycomb_diatom": {
        "label_pl": "Plaster miodu / Okrzemka",
        "label_en": "Honeycomb / Diatom",
        "axis": "structural",
        "color": "#f59e0b",
    },
    "nautilus_spiral": {
        "label_pl": "Spirala Nautilusa (φ)",
        "label_en": "Nautilus Spiral (φ)",
        "axis": "organic",
        "color": "#06b6d4",
    },
    "euplectella_glass": {
        "label_pl": "Szkielet Euplectella",
        "label_en": "Euplectella Lattice",
        "axis": "structural",
        "color": "#2dd4bf",
    },
    "bouligand_helicoid": {
        "label_pl": "Helikoida Bouliganda",
        "label_en": "Bouligand Helicoid",
        "axis": "structural",
        "color": "#f97316",
    },
    "solid": {
        "label_pl": "Monolit lity",
        "label_en": "Monolithic Solid",
        "axis": "structural",
        "color": "#64748b",
    },
}

INSPIRATION_SEEDS: List[Dict[str, Any]] = [
    {
        "id": "seed_bionic_vase",
        "title_pl": "🏺 Wazon / kielich bioniczny",
        "title_en": "🏺 Bionic Chalice Vase",
        "tags": ["organic", "spiral", "tpms"],
        "prompt_pl": "Rzeźbiarski bioniczny wazon kielichowy o falującej geometrii spirali Nautilusa, unerwieniu roślinnym i lekkim rdzeniu Gyroid, drukowalny z PLA",
        "prompt_en": "Sculptural bionic chalice vase blending Nautilus spiral ribs, plant venation, and lightweight Gyroid core, 3D printable in PLA",
    },
    {
        "id": "seed_geo_stand",
        "title_pl": "📐 Geometryczna podstawka / uchwyt",
        "title_en": "📐 Geometric Stand / Cradle",
        "tags": ["mathematical", "dfam", "voronoi"],
        "prompt_pl": "Geometryczna podstawka i uchwyt na biurko z ażurową kratownicą Voronoi, plastrem miodu i płaską podstawą do druku 3D z PETG",
        "prompt_en": "Geometric desk stand and cradle with openwork Voronoi lattice, honeycomb ribs, and flat base for 3D printing in PETG",
    },
    {
        "id": "seed_coral_lamp",
        "title_pl": "🏮 Organiczna osłona / lampka",
        "title_en": "🏮 Organic Lamp / Diffuser",
        "tags": ["organic", "light", "voronoi"],
        "prompt_pl": "Prosta organiczna osłona i lampka stołowa inspirowana koralowcem, ażurową siecią Voronoi i powierzchnią minimalną Gyroid",
        "prompt_en": "Organic table lamp shade and diffuser inspired by coral Voronoi pores and Gyroid minimal surface",
    },
    {
        "id": "seed_aero_bracket",
        "title_pl": "🦴 Wspornik Wolffa + TPMS",
        "title_en": "🦴 Wolff + TPMS Bracket",
        "tags": ["structural", "wolff", "ti64"],
        "prompt_pl": "Ultralekki wspornik z tytanu Ti64 łączący trajektorie kości gąbczastej Wolffa, Gyroid TPMS i żebra egzoszkieletu pod obciążenie 600 N",
        "prompt_en": "Ultralight Ti64 bracket fusing Wolff trabecular bone trajectories, Gyroid TPMS, and exoskeleton ribs for 600 N load",
    },
    {
        "id": "seed_gaudi_pavilion",
        "title_pl": "🌿 Pawilon Gaudí–Otto",
        "title_en": "🌿 Gaudí–Otto Pavilion",
        "tags": ["architecture", "catenary", "canopy"],
        "prompt_pl": "Organiczny pawilon bioniczny w duchu Gaudíego i Frei Otto: korona drzewa, łuki kateneralne, nerwy liścia Wiktorii i kopuła siatkowa",
        "prompt_en": "Organic pavilion inspired by Gaudí and Frei Otto: arboreal canopy, catenary arches, Victoria leaf venation, and diagrid shell",
    },
    {
        "id": "seed_bamboo_tower",
        "title_pl": "🎋 Smukły maszt bambusowo-diamentowy",
        "title_en": "🎋 Bamboo-Diamond Mast",
        "tags": ["mathematical", "bamboo", "schwarz_d"],
        "prompt_pl": "Smukła kolumna kratownicowa z węzłami bambusa, strukturą Euplectella i rdzeniem Schwarz D o wysokim stosunku sztywności do masy",
        "prompt_en": "Slender lattice column fusing bamboo nodes, Euplectella glass-sponge ribs, and Schwarz D core for peak stiffness-to-mass",
    },
]

_DEFAULT_FUSION_TRIAD: Dict[str, float] = {
    "trabecular_bone": 0.40,
    "gyroid": 0.35,
    "plant_venation": 0.25,
}

_DIRECT_AUTO_KEYS: Tuple[str, ...] = (
    "bounding_box_mm",
    "material",
    "design_scope",
    "print_structure_mode",
    "internal_core_mode",
    "construction_mode",
    "construction_modes_mix",
    "bio_pattern",
    "bio_patterns_mix",
    "strategy_weights",
    "optimizer_method",
    "target_safety_factor",
    "bionic_flair",
    "spatial_freedom",
    "volume_fraction",
    "cortical_shell_mm",
    "trabecular_porosity",
    "trabecular_scale_mm",
    "organic_blend_radius",
    "smoothing_iterations",
    "flat_base_cut",
    "mesh_quality",
    "wolff_field_align",
    "murray_vascular_channels",
)


def _norm_pattern_key(raw_key: Any) -> Optional[str]:
    if not isinstance(raw_key, str):
        return None
    k = raw_key.lower().strip()
    mapped = _PATTERN_ALIASES.get(k, k)
    if mapped in BASE_STRATEGIES:
        return mapped
    return None


def normalize_strategy_weights(
    raw_weights: Any,
    fallback_patterns: Optional[Iterable[str]] = None,
    require_fusion: bool = True,
) -> Dict[str, float]:
    """Normalize strategy weights to sum strictly to 1.0, filtering invalid/non-finite entries."""
    cleaned: Dict[str, float] = {}

    if isinstance(raw_weights, dict):
        items = list(raw_weights.items())
    elif isinstance(raw_weights, (list, tuple)):
        items = []
        for entry in raw_weights:
            if isinstance(entry, dict):
                name = entry.get("strategy") or entry.get("name") or entry.get("pattern") or entry.get("id")
                w = entry.get("weight", entry.get("ratio", entry.get("share", 1.0)))
                items.append((name, w))
            elif isinstance(entry, str):
                items.append((entry, 1.0))
    else:
        items = []

    for raw_k, raw_v in items:
        pat = _norm_pattern_key(str(raw_k)) if raw_k is not None else None
        if not pat or pat == "solid":
            # Allow explicit solid only when non-fusion requested
            if pat != "solid" or require_fusion:
                continue
        try:
            w = float(raw_v)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(w) or w <= 0.0:
            continue
        cleaned[pat] = cleaned.get(pat, 0.0) + w

    if fallback_patterns:
        for fb in fallback_patterns:
            p = _norm_pattern_key(str(fb))
            if p and p != "solid" and p not in cleaned:
                if len(cleaned) < 2 and require_fusion:
                    cleaned[p] = 0.35

    if require_fusion and len(cleaned) < 2:
        for p, w in _DEFAULT_FUSION_TRIAD.items():
            if p not in cleaned:
                cleaned[p] = w
            if len(cleaned) >= 3:
                break

    if not cleaned:
        cleaned = dict(_DEFAULT_FUSION_TRIAD)

    # Cap to top 4 strategies for clean UI & solver clarity
    if len(cleaned) > 4:
        top_items = sorted(cleaned.items(), key=lambda kv: kv[1], reverse=True)[:4]
        cleaned = dict(top_items)

    total = sum(cleaned.values())
    if total <= 0.0:
        n = len(cleaned)
        cleaned = {k: 1.0 / n for k in cleaned}
        total = 1.0

    normed = {k: round(v / total, 4) for k, v in cleaned.items()}
    diff = round(1.0 - sum(normed.values()), 4)
    if abs(diff) > 0.0:
        max_k = max(normed, key=lambda item: normed[item])
        normed[max_k] = round(max(0.0001, normed[max_k] + diff), 4)
    return normed


def parse_auto_plan_json(raw_text_or_dict: Any) -> Tuple[Dict[str, Any], List[str]]:
    """Safely parse raw LLM text or dict into an auto-plan dict without raising."""
    warnings: List[str] = []
    if isinstance(raw_text_or_dict, dict):
        return dict(raw_text_or_dict), warnings
    if not isinstance(raw_text_or_dict, str):
        warnings.append("Invalid non-text auto-plan response; using safe heuristic fallback.")
        return {}, warnings

    txt = raw_text_or_dict.strip()
    if not txt:
        warnings.append("Empty auto-plan response; using safe heuristic fallback.")
        return {}, warnings

    candidates: List[str] = [txt]
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.DOTALL | re.IGNORECASE)
    candidates.extend(fenced)
    brace_start = txt.find("{")
    brace_end = txt.rfind("}")
    if brace_start != -1 and brace_end > brace_start:
        candidates.append(txt[brace_start : brace_end + 1])

    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj, warnings
        except Exception:
            continue

    warnings.append("Malformed JSON in AI auto-plan; applied safe defaults.")
    return {}, warnings


def _clamp_float(val: Any, lo: float, hi: float, default: float, key: str, warns: List[str]) -> float:
    if val is None:
        return default
    try:
        f = float(val)
    except (TypeError, ValueError):
        warns.append(f"Invalid float for {key}={val!r}; reverted to {default}.")
        return default
    if not math.isfinite(f):
        warns.append(f"Non-finite value for {key}; reverted to {default}.")
        return default
    if f < lo or f > hi:
        clamped = max(lo, min(hi, f))
        warns.append(f"Clamped {key} from {f} to [{lo}, {hi}] -> {clamped}.")
        return clamped
    return f


def _clamp_int(val: Any, lo: int, hi: int, default: int, key: str, warns: List[str]) -> int:
    if val is None:
        return default
    try:
        iv = int(round(float(val)))
    except (TypeError, ValueError):
        warns.append(f"Invalid integer for {key}={val!r}; reverted to {default}.")
        return default
    if iv < lo or iv > hi:
        clamped = max(lo, min(hi, iv))
        warns.append(f"Clamped {key} from {iv} to [{lo}, {hi}] -> {clamped}.")
        return clamped
    return iv


def sanitize_auto_plan(
    raw_plan: Optional[Dict[str, Any]],
    prompt: str = "",
    manual_overrides: Optional[Dict[str, Any]] = None,
    base_spec: Optional[BionicSpec] = None,
    lang: str = "pl",
) -> Dict[str, Any]:
    """Validate, clamp, and normalize auto-plan parameters while preserving manual overrides cleanly."""
    raw = dict(raw_plan or {})
    overrides = dict(manual_overrides or {})
    warns: List[str] = list(raw.get("sanity_warnings") or [])

    defaults_spec = base_spec or BionicSpec()
    manual_keys: List[str] = []
    auto_keys: List[str] = []

    merged: Dict[str, Any] = {}
    for k in _DIRECT_AUTO_KEYS:
        if k in overrides and overrides[k] is not None:
            merged[k] = overrides[k]
            manual_keys.append(k)
        else:
            merged[k] = raw.get(k)
            auto_keys.append(k)

    # Bounding box
    raw_bbox = merged.get("bounding_box_mm")
    def_bbox = tuple(float(x) for x in defaults_spec.bounding_box_mm)
    if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 3:
        bbox = (
            round(_clamp_float(raw_bbox[0], 20.0, 20000.0, def_bbox[0], "bounding_box_mm[0]", warns), 1),
            round(_clamp_float(raw_bbox[1], 20.0, 20000.0, def_bbox[1], "bounding_box_mm[1]", warns), 1),
            round(_clamp_float(raw_bbox[2], 20.0, 20000.0, def_bbox[2], "bounding_box_mm[2]", warns), 1),
        )
    else:
        if raw_bbox is not None:
            warns.append("Invalid bounding_box_mm; using inferred dimensions.")
        bbox = def_bbox

    # Material
    raw_mat = str(merged.get("material") or defaults_spec.material or "pla").lower().strip()
    if raw_mat not in MATERIALS:
        warns.append(f"Unknown material '{raw_mat}'; falling back to 'pla'.")
        material = "pla"
    else:
        material = raw_mat

    # Design scope & print structure mode
    raw_scope = str(merged.get("design_scope") or defaults_spec.bionic.design_scope or "conceptual").lower().strip()
    design_scope = raw_scope if raw_scope in ("conceptual", "print_3d") else "conceptual"

    raw_psm = str(merged.get("print_structure_mode") or defaults_spec.bionic.print_structure_mode or "auto").lower().strip()
    if raw_psm not in ("auto", "solid_slicer", "bionic_infill", "hollow_shell", "formwork_fill"):
        raw_psm = "auto"
    if raw_psm != "auto":
        design_scope = "print_3d"

    # Internal core mode
    raw_icm = str(merged.get("internal_core_mode") or defaults_spec.bionic.internal_core_mode or "auto").lower().strip()
    icm = _INTERNAL_CORE_MODE_ALIASES.get(raw_icm, raw_icm)
    if icm not in INTERNAL_CORE_MODES:
        icm = "auto"

    # Construction mode + mix
    raw_cm = str(merged.get("construction_mode") or defaults_spec.bionic.construction_mode or "openwork_lattice").lower().strip()
    cm = _CONSTRUCTION_MODE_ALIASES.get(raw_cm, raw_cm)
    if cm not in _VALID_MODES:
        cm = "openwork_lattice"
    raw_cm_mix = merged.get("construction_modes_mix")
    cm_mix: List[str] = []
    if isinstance(raw_cm_mix, (list, tuple)):
        for item in raw_cm_mix:
            mapped = _CONSTRUCTION_MODE_ALIASES.get(str(item).lower().strip(), str(item).lower().strip())
            if mapped in BASE_CONSTRUCTION_MODES and mapped not in cm_mix:
                cm_mix.append(mapped)
    if not cm_mix and cm in BASE_CONSTRUCTION_MODES:
        cm_mix = [cm]
    if len(cm_mix) >= 2 and cm != "auto_supreme":
        cm = "hybrid_mix"

    # Strategy autofusion & weights
    raw_pat = str(merged.get("bio_pattern") or "hybrid_mix").lower().strip()
    pat = _PATTERN_ALIASES.get(raw_pat, raw_pat)
    if pat not in _VALID_PATTERNS:
        pat = "hybrid_mix"

    raw_mix = merged.get("bio_patterns_mix")
    fallback_pats: List[str] = []
    if isinstance(raw_mix, (list, tuple)):
        for item in raw_mix:
            nk = _norm_pattern_key(str(item))
            if nk and nk != "solid" and nk not in fallback_pats:
                fallback_pats.append(nk)
    if pat in BASE_STRATEGIES and pat != "solid" and pat not in fallback_pats:
        fallback_pats.insert(0, pat)

    require_fusion = bool(raw.get("autofusion_enabled", True)) and pat != "solid"
    strategy_weights = normalize_strategy_weights(
        merged.get("strategy_weights"),
        fallback_patterns=fallback_pats,
        require_fusion=require_fusion,
    )
    bio_patterns_mix = list(strategy_weights.keys())
    if len(bio_patterns_mix) >= 2 and pat != "auto_supreme":
        pat = "hybrid_mix"

    # Scalar bionic & optimizer params
    target_sf = round(_clamp_float(merged.get("target_safety_factor"), 1.0, 5.0, float(defaults_spec.optimizer.target_safety_factor), "target_safety_factor", warns), 2)
    bionic_flair = round(_clamp_float(merged.get("bionic_flair"), 0.0, 1.0, float(defaults_spec.bionic.bionic_flair), "bionic_flair", warns), 2)
    spatial_freedom = round(_clamp_float(merged.get("spatial_freedom"), 0.0, 1.0, float(defaults_spec.bionic.spatial_freedom), "spatial_freedom", warns), 2)
    volume_fraction = round(_clamp_float(merged.get("volume_fraction"), 0.08, 0.85, float(defaults_spec.bionic.volume_fraction), "volume_fraction", warns), 2)
    cortical_shell_mm = round(_clamp_float(merged.get("cortical_shell_mm"), 0.6, 50.0, float(defaults_spec.bionic.cortical_shell_mm), "cortical_shell_mm", warns), 2)
    trabecular_porosity = round(_clamp_float(merged.get("trabecular_porosity"), 0.0, 0.85, float(defaults_spec.bionic.trabecular_porosity), "trabecular_porosity", warns), 2)
    trabecular_scale_mm = round(_clamp_float(merged.get("trabecular_scale_mm"), 3.0, 80.0, float(defaults_spec.bionic.trabecular_scale_mm), "trabecular_scale_mm", warns), 1)
    organic_blend_radius = round(_clamp_float(merged.get("organic_blend_radius"), 2.0, 60.0, float(defaults_spec.bionic.organic_blend_radius), "organic_blend_radius", warns), 1)
    smoothing_iterations = _clamp_int(merged.get("smoothing_iterations"), 0, 25, int(defaults_spec.bionic.smoothing_iterations), "smoothing_iterations", warns)

    flat_base_cut = bool(merged.get("flat_base_cut") if merged.get("flat_base_cut") is not None else defaults_spec.bionic.flat_base_cut)
    wolff_field_align = bool(merged.get("wolff_field_align") if merged.get("wolff_field_align") is not None else True)
    murray_vascular_channels = bool(merged.get("murray_vascular_channels") if merged.get("murray_vascular_channels") is not None else False)

    raw_mq = str(merged.get("mesh_quality") or defaults_spec.bionic.mesh_quality or "standard").lower().strip()
    mesh_quality = raw_mq if raw_mq in ("draft", "standard", "high", "ultra") else "standard"

    raw_opt = str(merged.get("optimizer_method") or "auto").lower().strip()
    if raw_opt == "auto":
        optimizer_method = recommend_optimizer_for_character(pat, cm, target_sf)
    elif raw_opt in _VALID_OPT_METHODS:
        optimizer_method = raw_opt
    else:
        optimizer_method = recommend_optimizer_for_character(pat, cm, target_sf)

    # Compute organic vs mathematical balance for UI display
    organic_share = 0.0
    math_share = 0.0
    structural_share = 0.0
    for k, w in strategy_weights.items():
        axis = STRATEGY_CATALOG.get(k, {}).get("axis", "structural")
        if axis == "organic":
            organic_share += w
        elif axis == "mathematical":
            math_share += w
        else:
            structural_share += w

    dominant_label_pl = ", ".join(
        f"{STRATEGY_CATALOG.get(k, {}).get('label_pl', k)} ({round(w * 100)}%)"
        for k, w in strategy_weights.items()
    )
    dominant_label_en = ", ".join(
        f"{STRATEGY_CATALOG.get(k, {}).get('label_en', k)} ({round(w * 100)}%)"
        for k, w in strategy_weights.items()
    )

    rationale_pl = str(raw.get("rationale_pl") or "").strip() or (
        f"Autofuzja strategii: {dominant_label_pl}. "
        f"Forma: {cm}, materiał: {material.upper()}, polot bioniczny {bionic_flair:.2f}, SF {target_sf:.1f}."
    )
    rationale_en = str(raw.get("rationale_en") or "").strip() or (
        f"Strategy autofusion: {dominant_label_en}. "
        f"Form: {cm}, material: {material.upper()}, bionic flair {bionic_flair:.2f}, SF {target_sf:.1f}."
    )

    params: Dict[str, Any] = {
        "bounding_box_mm": list(bbox),
        "material": material,
        "design_scope": design_scope,
        "print_structure_mode": raw_psm,
        "internal_core_mode": icm,
        "construction_mode": cm,
        "construction_modes_mix": cm_mix,
        "bio_pattern": pat,
        "bio_patterns_mix": bio_patterns_mix,
        "strategy_weights": strategy_weights,
        "optimizer_method": optimizer_method,
        "target_safety_factor": target_sf,
        "bionic_flair": bionic_flair,
        "spatial_freedom": spatial_freedom,
        "volume_fraction": volume_fraction,
        "cortical_shell_mm": cortical_shell_mm,
        "trabecular_porosity": trabecular_porosity,
        "trabecular_scale_mm": trabecular_scale_mm,
        "organic_blend_radius": organic_blend_radius,
        "smoothing_iterations": smoothing_iterations,
        "flat_base_cut": flat_base_cut,
        "mesh_quality": mesh_quality,
        "wolff_field_align": wolff_field_align,
        "murray_vascular_channels": murray_vascular_channels,
    }

    design_preferences: Dict[str, Any] = {
        "preserve_character": True,
        "apply_material": True,
        "apply_dimensions": True,
        **params,
    }

    return {
        "prompt": prompt,
        "autofusion_enabled": require_fusion,
        "params": params,
        "strategy_weights": strategy_weights,
        "bio_patterns_mix": bio_patterns_mix,
        "balance": {
            "organic": round(organic_share, 3),
            "mathematical": round(math_share, 3),
            "structural": round(structural_share, 3),
        },
        "manual_keys": manual_keys,
        "auto_keys": auto_keys,
        "sanity_warnings": warns,
        "rationale_pl": rationale_pl,
        "rationale_en": rationale_en,
        "rationale": rationale_pl if lang == "pl" else rationale_en,
        "design_preferences": design_preferences,
    }


def _heuristic_auto_plan(
    prompt: str,
    current_spec: Optional[BionicSpec] = None,
    manual_overrides: Optional[Dict[str, Any]] = None,
    lang: str = "pl",
    router: Optional[AIRouter] = None,
) -> Dict[str, Any]:
    """Infer all project parameters and weighted nature strategy autofusion from the main prompt."""
    active_router = router if isinstance(router, AIRouter) else AIRouter(Path("."))
    base = active_router._synthesize_bionic_spec(prompt or "Bioniczny wspornik", current_spec=current_spec)
    p_low = (prompt or "").lower()

    # Select rich 2-3 strategy autofusion tailored to object & bionic-math intention
    weights: Dict[str, float] = {}
    if any(k in p_low for k in ["wazon", "kielich", "vase", "chalice", "vessel", "flakon"]):
        weights = {"nautilus_spiral": 0.45, "plant_venation": 0.30, "gyroid": 0.25}
        base.bionic.construction_modes_mix = ["exoskeleton_ribs", "double_skin"]
        base.bionic.internal_core_mode = "tpms_minimal"
        base.bionic.flat_base_cut = True
    elif any(k in p_low for k in ["podstawk", "uchwyt", "telefon", "holder", "cradle", "coaster"]):
        weights = {"voronoi_truss": 0.45, "honeycomb_diatom": 0.30, "trabecular_bone": 0.25}
        base.bionic.construction_modes_mix = ["openwork_lattice", "ribbed_monocoque"]
        base.bionic.design_scope = "print_3d"
        base.bionic.print_structure_mode = "bionic_infill"
        base.bionic.flat_base_cut = True
    elif any(k in p_low for k in ["lamp", "osłon", "oslon", "klosz", "abażur", "abazur", "shade", "diffuser", "koral"]):
        weights = {"voronoi_truss": 0.40, "gyroid": 0.35, "plant_venation": 0.25}
        base.bionic.construction_modes_mix = ["openwork_lattice", "double_skin"]
        base.bionic.internal_core_mode = "tpms_minimal"
        base.bionic.flat_base_cut = True
    elif any(k in p_low for k in ["pawilon", "altan", "dom", "kopuł", "kopul", "gaudi", "frei otto", "pavilion"]):
        weights = {"arboreal_canopy": 0.40, "plant_venation": 0.35, "euplectella_glass": 0.25}
        base.bionic.construction_modes_mix = ["tension_membrane", "geodesic_diagrid"]
        base.bionic.internal_core_mode = "avian_pneumatic"
    elif any(k in p_low for k in ["bambus", "bamboo", "maszt", "kolumn", "wieża", "wieza", "tower"]):
        weights = {"bamboo_nodes": 0.42, "euplectella_glass": 0.33, "schwarz_d": 0.25}
        base.bionic.construction_modes_mix = ["skeletal_truss", "geodesic_diagrid"]
        base.bionic.internal_core_mode = "avian_pneumatic"
    else:
        weights = {"trabecular_bone": 0.42, "gyroid": 0.33, "voronoi_truss": 0.25}
        if base.bionic.bio_pattern in BASE_STRATEGIES and base.bionic.bio_pattern != "solid":
            weights = {base.bionic.bio_pattern: 0.46, "gyroid": 0.30, "plant_venation": 0.24}

    # Adjust organic vs mathematical emphasis if user asks explicitly
    if any(k in p_low for k in ["matematyczn", "geometryczn", "tpms", "fraktal", "minimaln", "schwarz", "voronoi"]):
        weights["gyroid"] = weights.get("gyroid", 0.2) + 0.20
        weights["voronoi_truss"] = weights.get("voronoi_truss", 0.15) + 0.15
    if any(k in p_low for k in ["organiczn", "roślin", "roslin", "natura", "bioniczn", "koral", "liść", "lisc"]):
        weights["plant_venation"] = weights.get("plant_venation", 0.15) + 0.18
        weights["trabecular_bone"] = weights.get("trabecular_bone", 0.15) + 0.10

    if any(k in p_low for k in ["druk", "3d", "pla", "petg", "asa", "dysza", "stół", "stol", "printable", "fdm"]):
        base.bionic.design_scope = "print_3d"
        if base.bionic.print_structure_mode == "auto":
            base.bionic.print_structure_mode = "bionic_infill"
        base.bionic.flat_base_cut = True

    raw_plan = {
        "autofusion_enabled": True,
        "bounding_box_mm": list(base.bounding_box_mm),
        "material": base.material,
        "design_scope": base.bionic.design_scope,
        "print_structure_mode": base.bionic.print_structure_mode,
        "internal_core_mode": base.bionic.internal_core_mode,
        "construction_mode": "hybrid_mix" if len(base.bionic.construction_modes_mix) >= 2 else base.bionic.construction_mode,
        "construction_modes_mix": list(base.bionic.construction_modes_mix) or [base.bionic.construction_mode],
        "bio_pattern": "hybrid_mix",
        "bio_patterns_mix": list(weights.keys()),
        "strategy_weights": weights,
        "optimizer_method": "auto_supreme" if len(weights) >= 3 else base.optimizer.method,
        "target_safety_factor": base.optimizer.target_safety_factor,
        "bionic_flair": base.bionic.bionic_flair,
        "spatial_freedom": base.bionic.spatial_freedom,
        "volume_fraction": base.bionic.volume_fraction,
        "cortical_shell_mm": base.bionic.cortical_shell_mm,
        "trabecular_porosity": base.bionic.trabecular_porosity,
        "trabecular_scale_mm": base.bionic.trabecular_scale_mm,
        "organic_blend_radius": base.bionic.organic_blend_radius,
        "smoothing_iterations": base.bionic.smoothing_iterations,
        "flat_base_cut": base.bionic.flat_base_cut,
        "mesh_quality": base.bionic.mesh_quality,
        "wolff_field_align": True,
        "murray_vascular_channels": base.bionic.murray_vascular_channels,
    }
    return sanitize_auto_plan(raw_plan, prompt=prompt, manual_overrides=manual_overrides, base_spec=base, lang=lang)


def _short_exc_msg(exc: Exception) -> str:
    """Summarize exception without leaking huge subprocess command lines containing SYSTEM_PROMPT."""
    import subprocess as _sp

    if isinstance(exc, _sp.CalledProcessError):
        err_out = (getattr(exc, "stderr", None) or getattr(exc, "output", None) or "").strip()
        tail = f" ({err_out[:140]})" if err_out else ""
        return f"CLI exited with code {exc.returncode}{tail}"
    msg = str(exc or "").strip()
    if len(msg) > 180:
        return msg[:177] + "..."
    return msg or type(exc).__name__


def analyze_prompt_auto_plan(
    prompt: str,
    router: Optional[AIRouter] = None,
    provider: str = "heuristic_bionic",
    model_name: Optional[str] = None,
    manual_overrides: Optional[Dict[str, Any]] = None,
    current_spec: Optional[BionicSpec] = None,
    refine: bool = False,
    lang: str = "pl",
) -> Tuple[Dict[str, Any], str, Optional[str]]:
    """Analyze the main prompt and produce a full, validated auto-parameter plan + strategy autofusion."""
    base_plan = _heuristic_auto_plan(
        prompt,
        current_spec=current_spec if refine else None,
        manual_overrides=manual_overrides,
        lang=lang,
        router=router,
    )
    used_provider = provider or "heuristic_bionic"
    warning: Optional[str] = None

    if router is not None and used_provider not in ("heuristic_bionic", "antigravity_mcp"):
        sys_msg = (
            "You are BioTop Studio Auto-Director. Given one user prompt, return ONLY a JSON object with: "
            "bounding_box_mm [x,y,z], material, design_scope ('conceptual'|'print_3d'), "
            "print_structure_mode, internal_core_mode, construction_mode, construction_modes_mix, "
            "bio_pattern ('hybrid_mix'), bio_patterns_mix (2-3 strategies), "
            "strategy_weights (dict summing to 1.0), optimizer_method, target_safety_factor, "
            "bionic_flair (0..1), spatial_freedom (0..1), volume_fraction (0.1..0.8), "
            "cortical_shell_mm, trabecular_porosity (0..0.85), trabecular_scale_mm, "
            "organic_blend_radius, smoothing_iterations, flat_base_cut (bool), "
            "rationale_pl, rationale_en."
        )
        usr_msg = f"Prompt: {prompt}\nValid materials: {', '.join(sorted(MATERIALS.keys()))}\nValid strategies: {', '.join(BASE_STRATEGIES)}"
        try:
            raw_text = router.call_model(
                usr_msg,
                provider=used_provider,
                model_name=model_name,
                system_prompt=sys_msg,
                json_mode=True,
                effort="medium",
            )
            parsed, parse_warns = parse_auto_plan_json(raw_text)
            if parsed:
                sanitized = sanitize_auto_plan(
                    parsed,
                    prompt=prompt,
                    manual_overrides=manual_overrides,
                    base_spec=current_spec if refine else None,
                    lang=lang,
                )
                sanitized["sanity_warnings"].extend(parse_warns)
                return sanitized, used_provider, ("; ".join(sanitized["sanity_warnings"]) if sanitized["sanity_warnings"] else None)
            warning = "; ".join(parse_warns) if parse_warns else "LLM returned empty JSON; used local Auto-Director."
        except Exception as exc:
            warning = f"{used_provider} fallback -> local Auto-Director ({_short_exc_msg(exc)})"
            used_provider = "heuristic_bionic"

    return base_plan, used_provider, warning


def _apply_offline_refinement_rules(spec: BionicSpec, refine_prompt: str) -> Tuple[BionicSpec, List[str]]:
    """Apply deterministic targeted refinement preserving full context of current_spec."""
    out = spec.model_copy(deep=True)
    p = (refine_prompt or "").lower()
    notes: List[str] = []

    weights = normalize_strategy_weights(
        out.bionic.strategy_weights or None,
        fallback_patterns=out.bionic.bio_patterns_mix or [out.bionic.bio_pattern],
        require_fusion=True,
    )

    # 1. Boost organic / bionic nature
    if any(k in p for k in ["organiczn", "roślin", "roslin", "bionic", "natural", "organic", "venation", "koron", "płynniejsz"]):
        weights["plant_venation"] = weights.get("plant_venation", 0.0) + 0.25
        weights["trabecular_bone"] = weights.get("trabecular_bone", 0.0) + 0.15
        out.bionic.bionic_flair = round(min(1.0, float(out.bionic.bionic_flair) + 0.16), 2)
        out.bionic.organic_blend_radius = round(min(60.0, float(out.bionic.organic_blend_radius) + 2.5), 1)
        out.bionic.smoothing_iterations = min(25, int(out.bionic.smoothing_iterations) + 2)
        notes.append("wzmocniono charakter organiczny i sploty biologiczne")

    # 2. Boost mathematical / geometric character
    if any(k in p for k in ["matematyczn", "geometryczn", "gyroid", "tpms", "voronoi", "schwarz", "fraktal", "math", "geometric"]):
        weights["gyroid"] = weights.get("gyroid", 0.0) + 0.26
        weights["voronoi_truss"] = weights.get("voronoi_truss", 0.0) + 0.18
        if "schwarz" in p:
            weights["schwarz_d"] = weights.get("schwarz_d", 0.0) + 0.25
        out.bionic.internal_core_mode = "tpms_minimal"
        if out.bionic.construction_mode == "solid_shell":
            out.bionic.construction_mode = "openwork_lattice"
        notes.append("zwiększono udział struktur matematycznych (TPMS / Voronoi)")

    # 3. Smooth transitions
    if any(k in p for k in ["wygład", "wyglad", "płyn", "plyn", "smooth", "zaokrągl", "zaokragl", "soft"]):
        out.bionic.smoothing_iterations = min(25, int(out.bionic.smoothing_iterations) + 4)
        out.bionic.organic_blend_radius = round(min(60.0, float(out.bionic.organic_blend_radius) + 3.5), 1)
        notes.append("wygładzono przejścia i promienie łączeń SDF")

    # 4. Proportions & finer details
    if any(k in p for k in ["detal", "szczegół", "szczegol", "fine", "detail", "delikatn"]):
        out.bionic.trabecular_scale_mm = round(max(3.5, float(out.bionic.trabecular_scale_mm) * 0.82), 1)
        out.bionic.cortical_shell_mm = round(max(1.0, float(out.bionic.cortical_shell_mm) * 0.88), 2)
        notes.append("zagęszczono mikrodetal struktury wewnętrznej")
    if any(k in p for k in ["wyższ", "wyzsz", "smukl", "tall", "slender"]):
        bx, by, bz = out.bounding_box_mm
        out = rescale_spec_geometry(out, target_size_mm=(round(bx * 0.92, 1), round(by * 0.92, 1), round(bz * 1.18, 1)), preserve_bolt_holes=True)
        notes.append("wysmuklono proporcje w osi Z")
    elif any(k in p for k in ["szersz", "stabiln", "wider", "proporcj", "proportion"]):
        bx, by, bz = out.bounding_box_mm
        out = rescale_spec_geometry(out, target_size_mm=(round(bx * 1.12, 1), round(by * 1.12, 1), round(bz, 1)), preserve_bolt_holes=True)
        notes.append("poszerzono podstawę i proporcje X/Y")

    # 5. Printability / DfAM
    if any(k in p for k in ["druk", "dfam", "print", "ściank", "sciank", "podstaw", "flat", "stół", "stol"]):
        out.bionic.design_scope = "print_3d"
        if out.bionic.print_structure_mode == "auto":
            out.bionic.print_structure_mode = "bionic_infill"
        out.bionic.flat_base_cut = True
        out.bionic.cortical_shell_mm = round(max(1.8, float(out.bionic.cortical_shell_mm)), 2)
        out.bionic.min_wall_mm = max(1.2, float(out.bionic.min_wall_mm or 1.2))
        notes.append("dostosowano do druku 3D (DfAM + płaska podstawa)")

    # 6. Lighter / openwork
    if any(k in p for k in ["lżej", "lzej", "ażur", "azur", "otwart", "light", "openwork", "porous"]):
        out.bionic.volume_fraction = round(max(0.14, float(out.bionic.volume_fraction) - 0.06), 2)
        out.bionic.trabecular_porosity = round(min(0.78, float(out.bionic.trabecular_porosity) + 0.10), 2)
        out.bionic.construction_mode = "openwork_lattice"
        notes.append("odciążono masę i zwiększono ażurowość")

    # 7. Stronger / stiffer
    if any(k in p for k in ["mocniej", "wytrzym", "sztywn", "masywn", "strong", "stiff", "sf "]):
        out.optimizer.target_safety_factor = round(min(5.0, float(out.optimizer.target_safety_factor) + 0.5), 2)
        out.bionic.volume_fraction = round(min(0.75, float(out.bionic.volume_fraction) + 0.07), 2)
        out.bionic.cortical_shell_mm = round(min(25.0, float(out.bionic.cortical_shell_mm) + 0.6), 2)
        notes.append("wzmocniono sztywność i współczynnik bezpieczeństwa")

    normed = normalize_strategy_weights(weights, require_fusion=True)
    out.bionic.strategy_weights = normed
    out.bionic.bio_patterns_mix = list(normed.keys())
    if len(out.bionic.bio_patterns_mix) >= 2 and out.bionic.bio_pattern != "auto_supreme":
        out.bionic.bio_pattern = "hybrid_mix"

    # Generic safe adjustment if prompt used custom wording without known keywords
    if not notes:
        out.bionic.bionic_flair = round(min(1.0, float(out.bionic.bionic_flair) + 0.08), 2)
        out.bionic.smoothing_iterations = min(25, int(out.bionic.smoothing_iterations) + 1)
        notes.append(f"zastosowano ukierunkowaną poprawkę: {refine_prompt.strip()[:80]}")

    return out, notes


def apply_targeted_refinement(
    current_spec: BionicSpec,
    refine_prompt: str,
    router: Optional[AIRouter] = None,
    provider: str = "heuristic_bionic",
    model_name: Optional[str] = None,
    manual_overrides: Optional[Dict[str, Any]] = None,
    lang: str = "pl",
) -> Tuple[BionicSpec, str, Optional[str]]:
    """Refine an existing BionicSpec while preserving full context, strategies, and constraints."""
    used_provider = provider or "heuristic_bionic"
    warning: Optional[str] = None
    refined: Optional[BionicSpec] = None
    notes: List[str] = []

    if router is not None and used_provider not in ("heuristic_bionic", "antigravity_mcp"):
        try:
            cand_spec, used_provider, warning = router.generate_spec(
                refine_prompt,
                provider=used_provider,
                current_spec=current_spec,
                model_name=model_name,
                refine=True,
                effort="high",
            )
            prov_low = (used_provider or "").strip().lower()
            fell_back_to_synth = "syntezator" in prov_low or prov_low == "heuristic_bionic"
            is_antigravity_inbox = "antigravity inbox" in prov_low
            if fell_back_to_synth:
                # Provider failed and fell back to local synthesizer; run targeted offline rules instead.
                refined = None
            elif is_antigravity_inbox:
                refined = cand_spec
            else:
                preset_names = {p.project_name.strip().lower() for p in PRESETS.values() if p.project_name}
                cur_name = (current_spec.project_name or "").strip().lower()
                cand_name = (cand_spec.project_name or "").strip().lower()
                if (not cand_spec.zones and not cand_spec.strokes) or (
                    cand_name in preset_names
                    and cand_name != cur_name
                    and cand_name not in (refine_prompt or "").lower()
                ):
                    hijack_warn = (
                        f"Dostawca '{used_provider}' zwrócił niepowiązany preset/pusty model ({cand_spec.project_name}) — zastosowano bezpieczną poprawkę lokalną."
                        if lang == "pl"
                        else f"Provider '{used_provider}' returned an unrelated preset/empty model ({cand_spec.project_name}) — applied safe local refinement instead."
                    )
                    warning = f"{warning}; {hijack_warn}" if warning else hijack_warn
                    refined = None
                else:
                    refined = cand_spec
        except Exception as exc:
            warning = f"{used_provider} refine fallback ({exc})"
            used_provider = "heuristic_bionic"

    if refined is None:
        refined, notes = _apply_offline_refinement_rules(current_spec, refine_prompt)
    else:
        # Ensure strategy weights stay normalized on LLM refinement too
        if not refined.bionic.strategy_weights:
            refined.bionic.strategy_weights = normalize_strategy_weights(
                current_spec.bionic.strategy_weights,
                fallback_patterns=refined.bionic.bio_patterns_mix or [refined.bionic.bio_pattern],
                require_fusion=True,
            )

    if manual_overrides:
        sanitized = sanitize_auto_plan(
            {},
            prompt=refine_prompt,
            manual_overrides=manual_overrides,
            base_spec=refined,
            lang=lang,
        )
        # Apply ONLY explicitly overridden keys so we don't clobber refined spec fields
        only_manual = {k: sanitized["params"][k] for k in sanitized["manual_keys"] if k in sanitized["params"]}
        if only_manual:
            only_manual["preserve_character"] = True
            only_manual["apply_material"] = "material" in only_manual
            only_manual["apply_dimensions"] = "bounding_box_mm" in only_manual
            refined = apply_design_preferences(refined, only_manual)

    # Validate & record warnings if any
    val_res = validate_bionic_spec(refined)
    if not val_res.get("ok", val_res.get("is_valid", True)):
        errs = "; ".join(val_res.get("errors") or [])
        if errs:
            warning = f"{warning}; {errs}" if warning else errs

    summary_note = "; ".join(notes) if notes else refine_prompt.strip()
    refined.ai_reasoning = f"Poprawka: {summary_note}" if lang == "pl" else f"Refinement: {summary_note}"
    return refined, used_provider, warning


def compute_spec_diff(
    old_spec: BionicSpec,
    new_spec: BionicSpec,
    old_meta: Optional[Dict[str, Any]] = None,
    new_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute clear human-readable parameter, strategy-weight, and metric diffs between two versions."""
    param_changes: List[Dict[str, Any]] = []

    tracked_fields: List[Tuple[str, Any, Any]] = [
        ("material", old_spec.material, new_spec.material),
        ("bounding_box_mm", list(old_spec.bounding_box_mm), list(new_spec.bounding_box_mm)),
        ("design_scope", old_spec.bionic.design_scope, new_spec.bionic.design_scope),
        ("print_structure_mode", old_spec.bionic.print_structure_mode, new_spec.bionic.print_structure_mode),
        ("internal_core_mode", old_spec.bionic.internal_core_mode, new_spec.bionic.internal_core_mode),
        ("construction_mode", old_spec.bionic.construction_mode, new_spec.bionic.construction_mode),
        ("construction_modes_mix", list(old_spec.bionic.construction_modes_mix), list(new_spec.bionic.construction_modes_mix)),
        ("bio_pattern", old_spec.bionic.bio_pattern, new_spec.bionic.bio_pattern),
        ("bio_patterns_mix", list(old_spec.bionic.bio_patterns_mix), list(new_spec.bionic.bio_patterns_mix)),
        ("optimizer_method", old_spec.optimizer.method, new_spec.optimizer.method),
        ("target_safety_factor", round(float(old_spec.optimizer.target_safety_factor), 2), round(float(new_spec.optimizer.target_safety_factor), 2)),
        ("bionic_flair", round(float(old_spec.bionic.bionic_flair), 2), round(float(new_spec.bionic.bionic_flair), 2)),
        ("spatial_freedom", round(float(old_spec.bionic.spatial_freedom), 2), round(float(new_spec.bionic.spatial_freedom), 2)),
        ("volume_fraction", round(float(old_spec.bionic.volume_fraction), 2), round(float(new_spec.bionic.volume_fraction), 2)),
        ("cortical_shell_mm", round(float(old_spec.bionic.cortical_shell_mm), 2), round(float(new_spec.bionic.cortical_shell_mm), 2)),
        ("trabecular_porosity", round(float(old_spec.bionic.trabecular_porosity), 2), round(float(new_spec.bionic.trabecular_porosity), 2)),
        ("trabecular_scale_mm", round(float(old_spec.bionic.trabecular_scale_mm), 1), round(float(new_spec.bionic.trabecular_scale_mm), 1)),
        ("organic_blend_radius", round(float(old_spec.bionic.organic_blend_radius), 1), round(float(new_spec.bionic.organic_blend_radius), 1)),
        ("smoothing_iterations", int(old_spec.bionic.smoothing_iterations), int(new_spec.bionic.smoothing_iterations)),
        ("flat_base_cut", bool(old_spec.bionic.flat_base_cut), bool(new_spec.bionic.flat_base_cut)),
    ]

    for field_name, old_val, new_val in tracked_fields:
        if old_val != new_val:
            param_changes.append({"field": field_name, "old": old_val, "new": new_val})

    # Strategy weights diff
    old_w = dict(old_spec.bionic.strategy_weights or {})
    new_w = dict(new_spec.bionic.strategy_weights or {})
    all_strats = list(dict.fromkeys(list(old_w.keys()) + list(new_w.keys())))
    strategy_weight_changes: List[Dict[str, Any]] = []
    for s in all_strats:
        ov = round(float(old_w.get(s, 0.0)), 4)
        nv = round(float(new_w.get(s, 0.0)), 4)
        if abs(nv - ov) >= 0.005:
            strategy_weight_changes.append(
                {
                    "strategy": s,
                    "old": ov,
                    "new": nv,
                    "delta": round(nv - ov, 4),
                }
            )

    # Metrics diff
    metric_changes: List[Dict[str, Any]] = []
    if old_meta and new_meta:
        for mk in ("mass_g", "safety_factor", "max_von_mises_mpa", "faces", "core_efficiency_index"):
            ov = old_meta.get(mk)
            nv = new_meta.get(mk)
            if isinstance(ov, (int, float)) and isinstance(nv, (int, float)):
                if abs(float(nv) - float(ov)) > 1e-4:
                    metric_changes.append(
                        {
                            "metric": mk,
                            "old": round(float(ov), 2),
                            "new": round(float(nv), 2),
                            "delta": round(float(nv) - float(ov), 2),
                        }
                    )

    total_changes = len(param_changes) + len(strategy_weight_changes)
    summary_pl = (
        f"Zmieniono {len(param_changes)} param. i {len(strategy_weight_changes)} wag strategii"
        if total_changes
        else "Brak zmian parametrów"
    )
    summary_en = (
        f"Changed {len(param_changes)} params and {len(strategy_weight_changes)} strategy weights"
        if total_changes
        else "No parameter changes"
    )

    return {
        "param_changes": param_changes,
        "strategy_weight_changes": strategy_weight_changes,
        "metric_changes": metric_changes,
        "total_changes": total_changes,
        "summary_pl": summary_pl,
        "summary_en": summary_en,
    }


def list_recipes(recipes_dir: Path) -> List[Dict[str, Any]]:
    recipes_dir.mkdir(parents=True, exist_ok=True)
    out: List[Dict[str, Any]] = []
    for p in sorted(recipes_dir.glob("*.recipe.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("id"):
                out.append(data)
        except Exception:
            continue
    return out


def save_recipe(recipes_dir: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    recipes_dir.mkdir(parents=True, exist_ok=True)
    rid = str(payload.get("id") or f"rec_{uuid.uuid4().hex[:10]}")
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", rid)
    name = str(payload.get("name") or "Moja receptura").strip() or "Moja receptura"
    prompt = str(payload.get("prompt") or "").strip()
    weights = normalize_strategy_weights(payload.get("strategy_weights") or {}, require_fusion=True)
    params = dict(payload.get("params") or {})
    params["strategy_weights"] = weights
    params["bio_patterns_mix"] = list(weights.keys())

    record = {
        "id": safe_id,
        "name": name,
        "prompt": prompt,
        "strategy_weights": weights,
        "params": params,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    (recipes_dir / f"{safe_id}.recipe.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return record


def delete_recipe(recipes_dir: Path, recipe_id: str) -> bool:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", recipe_id)
    target = recipes_dir / f"{safe_id}.recipe.json"
    if target.is_file():
        target.unlink()
        return True
    return False


CHAT_IMAGE_STYLES: Dict[str, Dict[str, str]] = {
    "studio_pbr": {
        "label_pl": "📸 Render Studio PBR",
        "label_en": "📸 Studio PBR Render",
        "directive": (
            "photorealistic industrial-design studio product render, physically based material micro-textures, "
            "soft key-and-rim lighting on a clean dark slate studio backdrop, subtle contact shadows, crisp 8K detail"
        ),
    },
    "orthographic_3view": {
        "label_pl": "📐 Rzut inżynierski 3-widokowy",
        "label_en": "📐 3-View Engineering Sheet",
        "directive": (
            "clean technical concept sheet showing front, side, and 3/4 isometric views on a subtle dark blueprint grid, "
            "sharp edge highlights, clear structural proportions and internal lattice visibility"
        ),
    },
    "lifestyle_photo": {
        "label_pl": "🌿 Fotografia w otoczeniu",
        "label_en": "🌿 Lifestyle Environment",
        "directive": (
            "editorial architectural & product photography in natural warm daylight, authentic workshop/interior context, "
            "shallow depth of field, tactile surface reflections"
        ),
    },
    "bionic_cutaway": {
        "label_pl": "🦴 Przekrój RTG / struktura wnętrza",
        "label_en": "🦴 Bionic Cutaway / X-Ray",
        "directive": (
            "semi-translucent scientific cutaway visualization revealing internal trabecular/TPMS/vascular load paths, "
            "bioluminescent emerald-and-cyan stress flow accents against matte outer cortical shell"
        ),
    },
}

CHAT_IMAGE_TARGETS: Dict[str, Dict[str, str]] = {
    "chatgpt": {"label": "ChatGPT", "url": "https://chatgpt.com/"},
    "gemini": {"label": "Gemini", "url": "https://gemini.google.com/app"},
    "grok": {"label": "Grok", "url": "https://grok.com/"},
}


def build_chat_image_prompt(
    prompt: str,
    *,
    mode: str = "concept",
    style: str = "studio_pbr",
    spec: Optional[BionicSpec] = None,
    auto_plan: Optional[Dict[str, Any]] = None,
    aspect_ratio: str = "16:9",
    lang: str = "pl",
) -> Dict[str, Any]:
    """Generate a ready-to-paste image prompt for regular AI chat windows (ChatGPT / Gemini / Grok)."""
    clean_mode = "render_3d" if str(mode).strip().lower() == "render_3d" else "concept"
    clean_style = style if style in CHAT_IMAGE_STYLES else "studio_pbr"
    clean_ar = aspect_ratio if aspect_ratio in ("1:1", "16:9", "4:3", "3:4") else "16:9"
    style_meta = CHAT_IMAGE_STYLES[clean_style]

    raw_weights = {}
    if auto_plan and isinstance(auto_plan.get("strategy_weights"), dict):
        raw_weights = dict(auto_plan["strategy_weights"])
    elif spec is not None and spec.bionic.strategy_weights:
        raw_weights = dict(spec.bionic.strategy_weights)
    elif spec is not None and spec.bionic.bio_patterns_mix:
        raw_weights = {k: 1.0 for k in spec.bionic.bio_patterns_mix}
    elif spec is not None and spec.bionic.bio_pattern not in ("hybrid_mix", "auto_supreme", "solid"):
        raw_weights = {spec.bionic.bio_pattern: 1.0}
    weights = normalize_strategy_weights(raw_weights, require_fusion=True)

    strat_desc = ", ".join(
        f"{STRATEGY_CATALOG.get(k, {}).get('label_en', k)} ({round(v * 100)}%)"
        for k, v in weights.items()
    )

    mat_id = (auto_plan or {}).get("params", {}).get("material") or (spec.material if spec else "pla")
    mat_obj = MATERIALS.get(str(mat_id))
    mat_name = mat_obj.name if mat_obj else str(mat_id).upper()
    bbox = (auto_plan or {}).get("params", {}).get("bounding_box_mm") or (
        list(spec.bounding_box_mm) if spec else [120, 80, 120]
    )
    dims_str = f"{round(float(bbox[0]))}x{round(float(bbox[1]))}x{round(float(bbox[2]))} mm"
    cm_mode = (auto_plan or {}).get("params", {}).get("construction_mode") or (
        spec.bionic.construction_mode if spec else "openwork_lattice"
    )
    subject = (prompt or "").strip() or (spec.project_name if spec else "Bionic 3D object")

    if clean_mode == "render_3d":
        prompt_text = (
            f"Use the attached 3D CAD screenshot from BioTop Studio as the exact geometric and silhouette reference. "
            f"Generate a high-resolution image (aspect ratio {clean_ar}) that strictly preserves the object's shape, "
            f"proportions ({dims_str}), openings, and topology ({cm_mode}), while upgrading it to {style_meta['directive']}.\n"
            f"Subject: {subject}\n"
            f"Material finish: {mat_name}\n"
            f"Bionic-mathematical morphology fusion: {strat_desc}\n"
            f"Do NOT invent extra floating parts or alter the structural geometry; focus on realistic surface shading, "
            f"subtle 3D-printed/machined/organic surface micro-texture, and clean studio presentation."
        )
        instr_pl = (
            "1. Kliknij „Kopiuj obraz 3D” (lub pobierz PNG modelu 3D).\n"
            "2. Otwórz ChatGPT / Gemini / Grok — prompt zostanie automatycznie skopiowany.\n"
            "3. Wklej obraz 3D + prompt w oknie czatu, aby uzyskać fotorealistyczną wizualizację tego konkretnego modelu."
        )
        instr_en = (
            "1. Click 'Copy 3D Image' (or download the 3D PNG snapshot).\n"
            "2. Open ChatGPT / Gemini / Grok — the prompt is copied automatically.\n"
            "3. Paste both the 3D image and prompt into the chat window to render this exact 3D model."
        )
    else:
        prompt_text = (
            f"Generate an original concept design image (aspect ratio {clean_ar}) for a bionic-mathematical 3D object.\n"
            f"Subject: {subject}\n"
            f"Morphology & Nature Strategy Autofusion: {strat_desc}\n"
            f"Construction character: {cm_mode} | Approximate scale: {dims_str} | Material: {mat_name}\n"
            f"Visual style: {style_meta['directive']}.\n"
            f"Show a coherent, manufacturable single object with clear silhouette against a clean background so it can be "
            f"used as a visual reference for 3D bionic topology synthesis."
        )
        instr_pl = (
            "1. Wybierz ChatGPT / Gemini / Grok — prompt zostanie skopiowany automatycznie.\n"
            "2. Wklej prompt w zwykłym oknie czatu i wygeneruj obraz.\n"
            "3. Skopiuj lub zapisz wygenerowany obraz i wklej go poniżej (Ctrl+V), aby użyć go jako referencji do budowy modelu 3D!"
        )
        instr_en = (
            "1. Click ChatGPT / Gemini / Grok — the prompt is copied automatically.\n"
            "2. Paste the prompt into your regular AI chat window to generate the image.\n"
            "3. Copy or save the resulting image and paste it below (Ctrl+V) to drive 3D generation!"
        )

    return {
        "ok": True,
        "mode": clean_mode,
        "style": clean_style,
        "aspect_ratio": clean_ar,
        "prompt_text": prompt_text,
        "instructions_pl": instr_pl,
        "instructions_en": instr_en,
        "instructions": instr_pl if lang == "pl" else instr_en,
        "strategy_weights": weights,
        "chat_targets": CHAT_IMAGE_TARGETS,
    }

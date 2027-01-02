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
    CHOICES,
    apply_design_preferences,
    chosen_keys,
    recommend_optimizer_for_character,
)
from biotopo.ai.validator import validate_bionic_spec
from biotopo.materials import MATERIALS
from biotopo.models import (
    BASE_CONSTRUCTION_MODES,
    BionicParameters,
    BionicSpec,
    FormworkSettings,
    INTERNAL_CORE_MODES,
    LoadSettings,
    OptimizerSettings,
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


_FUSION_EXPLICIT_KEYWORDS: Tuple[str, ...] = (
    "hybrid",
    "hybryd",
    "fuzj",
    "autofuzj",
    "autofusion",
    "hybrid_mix",
    "bio_patterns_mix",
    "strategy_weights",
    "miks",
    "połącz",
    "polacz",
    "łącząc",
    "laczac",
    "kombinac",
    "multi-pattern",
    "multipattern",
    "wielowzor",
    "fusion",
)

_STRATEGY_PROMPT_GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("trabecular_bone", ("trabecular", "kość", "kosc", "wolff")),
    ("plant_venation", ("venation", "unerwien", "liść", "lisc", "roślin", "roslin")),
    ("arboreal_canopy", ("canopy", "koron", "drzew")),
    ("bamboo_nodes", ("bamboo", "bambus")),
    ("voronoi_truss", ("voronoi", "woronoj")),
    ("gyroid", ("gyroid",)),
    ("schwarz_p", ("schwarz p", "schwarz_p")),
    ("schwarz_d", ("schwarz d", "schwarz_d", "diament", "diamond")),
    ("spinodoid", ("spinodoid", "spinodal")),
    ("auxetic", ("auxetic", "aukset")),
    ("honeycomb_diatom", ("honeycomb", "diatom", "plaster miodu", "okrzemk")),
    ("nautilus_spiral", ("nautilus", "spirala")),
    ("euplectella_glass", ("euplectella",)),
    ("bouligand_helicoid", ("bouligand", "helicoid", "helikoid")),
)


def _prompt_requests_strategy_fusion(prompt: str) -> bool:
    """Return True only when the user prompt explicitly requests hybrid or multi-pattern fusion."""
    p = (prompt or "").lower().strip()
    if not p:
        return False
    if any(k in p for k in _FUSION_EXPLICIT_KEYWORDS) or re.search(r"\bmix\b", p):
        return True
    matched_groups = sum(1 for _name, kws in _STRATEGY_PROMPT_GROUPS if any(kw in p for kw in kws))
    return matched_groups >= 2


def _overrides_request_strategy_fusion(manual_overrides: Optional[Dict[str, Any]]) -> bool:
    """Return True when manual_overrides explicitly ask for multi-pattern fusion or strategy weights."""
    if not isinstance(manual_overrides, dict) or not manual_overrides:
        return False
    bionic_sec = manual_overrides.get("bionic") if isinstance(manual_overrides.get("bionic"), dict) else {}
    sw = manual_overrides.get("strategy_weights") or manual_overrides.get("bionic.strategy_weights") or bionic_sec.get("strategy_weights")
    if isinstance(sw, dict) and len(sw) >= 2:
        return True
    mix = manual_overrides.get("bio_patterns_mix") or manual_overrides.get("bionic.bio_patterns_mix") or bionic_sec.get("bio_patterns_mix")
    if isinstance(mix, (list, tuple)) and len(mix) >= 2:
        return True
    pat = manual_overrides.get("bio_pattern") or manual_overrides.get("bionic.bio_pattern") or bionic_sec.get("bio_pattern")
    if isinstance(pat, str):
        pat_norm = _PATTERN_ALIASES.get(pat.lower().strip(), pat.lower().strip())
        if pat_norm in ("hybrid_mix", "auto_supreme"):
            return True
    return False


def _is_nullable_field(model_cls: Any, field_name: str) -> bool:
    info = model_cls.model_fields.get(field_name)
    if info is None:
        return False
    ann = info.annotation
    # Works for Optional[T] / Union[T, None]
    args = getattr(ann, "__args__", ())
    return type(None) in args


def _validate_and_assign_model_field(
    model_obj: Any,
    model_cls: Any,
    field_name: str,
    raw_val: Any,
) -> Tuple[bool, Any, Optional[str]]:
    """Validate a single field update against a Pydantic model without touching sibling fields."""
    if field_name not in model_cls.model_fields:
        return False, model_obj, f"Unknown field '{field_name}'"

    if raw_val is None and not _is_nullable_field(model_cls, field_name):
        return False, model_obj, f"Field '{field_name}' cannot be null"

    # Prevent Python bool leaking into numeric int/float fields
    info = model_cls.model_fields[field_name]
    ann_str = str(info.annotation)
    if isinstance(raw_val, bool) and ("bool" not in ann_str.lower()):
        return False, model_obj, f"Invalid boolean for non-boolean field '{field_name}'"
    if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool) and not math.isfinite(float(raw_val)):
        return False, model_obj, f"Non-finite numeric value for '{field_name}'"

    # Guard fields whose Pydantic validators silently strip invalid entries instead of raising
    if field_name == "strategy_weights":
        if not isinstance(raw_val, dict) or not raw_val:
            return False, model_obj, "strategy_weights must be a non-empty dict"
        cleaned_sw: Dict[str, float] = {}
        for sk, sv in raw_val.items():
            pat = _norm_pattern_key(str(sk))
            if not pat or pat == "solid":
                return False, model_obj, f"Invalid strategy weight key '{sk}'"
            if isinstance(sv, bool):
                return False, model_obj, f"Invalid weight for '{sk}'"
            try:
                wf = float(sv)
            except (TypeError, ValueError):
                return False, model_obj, f"Non-numeric weight for '{sk}'"
            if not math.isfinite(wf) or wf <= 0.0:
                return False, model_obj, f"Non-positive weight for '{sk}'"
            cleaned_sw[pat] = cleaned_sw.get(pat, 0.0) + wf
        raw_val = normalize_strategy_weights(cleaned_sw, require_fusion=False)
    elif field_name in ("bio_patterns_mix", "construction_modes_mix", "internal_core_modes_mix", "methods_mix"):
        if not isinstance(raw_val, (list, tuple)):
            return False, model_obj, f"'{field_name}' must be a list"
        if field_name == "bio_patterns_mix":
            valid_items = {
                s for s in BASE_STRATEGIES if s != "solid"
            }
            alias_map = _PATTERN_ALIASES
        elif field_name == "construction_modes_mix":
            valid_items = set(BASE_CONSTRUCTION_MODES)
            alias_map = _CONSTRUCTION_MODE_ALIASES
        elif field_name == "internal_core_modes_mix":
            valid_items = {m for m in INTERNAL_CORE_MODES if m != "auto"}
            alias_map = _INTERNAL_CORE_MODE_ALIASES
        else:
            valid_items = {"simp", "stress_constrained", "bone_remodeling", "sko_tree"}
            alias_map = {}
        cleaned_list: List[str] = []
        for item in raw_val:
            key = str(item).lower().strip()
            if field_name == "internal_core_modes_mix":
                key = key.replace("-", "_").replace(" ", "_")
            mapped = alias_map.get(key, key)
            if mapped not in valid_items:
                return False, model_obj, f"Invalid entry '{item}' in '{field_name}'"
            if mapped not in cleaned_list:
                cleaned_list.append(mapped)
        raw_val = cleaned_list

    try:
        data = model_obj.model_dump()
        data[field_name] = raw_val
        validated = model_cls.model_validate(data)
        return True, validated, None
    except Exception as exc:
        return False, model_obj, _short_exc_msg(exc)


def _apply_manual_overrides_to_spec(
    spec: BionicSpec,
    manual_overrides: Optional[Dict[str, Any]],
    lang: str = "pl",
) -> Tuple[BionicSpec, Dict[str, Any], List[str], List[str]]:
    """Validate and apply flat and nested manual_overrides onto BionicSpec and its sub-models.

    Returns (updated_spec, applied_manual_overrides, ignored_manual_overrides, warnings).
    """
    out = spec.model_copy(deep=True)
    if not manual_overrides or not isinstance(manual_overrides, dict):
        return out, {}, [], []

    applied: Dict[str, Any] = {}
    ignored: List[str] = []
    warns: List[str] = []

    spec_scalar_fields = set(BionicSpec.model_fields) - {"bionic", "optimizer", "loads"}
    bionic_fields = set(BionicParameters.model_fields) - {"formwork"}
    optimizer_fields = set(OptimizerSettings.model_fields)
    load_fields = set(LoadSettings.model_fields)
    formwork_fields = set(FormworkSettings.model_fields)

    flat_aliases: Dict[str, Tuple[str, str]] = {
        "optimizer_method": ("optimizer", "method"),
        "optimizer_methods_mix": ("optimizer", "methods_mix"),
        "safety_factor": ("optimizer", "target_safety_factor"),
    }

    # Build ordered list of (report_key, section, field, value)
    entries: List[Tuple[str, str, str, Any]] = []
    for raw_k, raw_v in manual_overrides.items():
        if not isinstance(raw_k, str) or not raw_k.strip():
            ignored.append(str(raw_k))
            warns.append(f"Ignored invalid override key {raw_k!r}.")
            continue
        k = raw_k.strip()

        if k in ("bionic", "optimizer", "loads", "formwork"):
            if not isinstance(raw_v, dict):
                ignored.append(k)
                warns.append(f"Section override '{k}' must be a dict; ignored.")
                continue
            for sub_k, sub_v in raw_v.items():
                sk = str(sub_k).strip()
                if k == "bionic" and sk == "formwork":
                    if not isinstance(sub_v, dict):
                        ignored.append("bionic.formwork")
                        warns.append("Section override 'bionic.formwork' must be a dict; ignored.")
                        continue
                    for fw_k, fw_v in sub_v.items():
                        entries.append((f"bionic.formwork.{fw_k}", "formwork", str(fw_k).strip(), fw_v))
                elif k == "optimizer" and sk in flat_aliases and flat_aliases[sk][0] == "optimizer":
                    entries.append((f"optimizer.{sk}", "optimizer", flat_aliases[sk][1], sub_v))
                else:
                    entries.append((f"{k}.{sk}", k, sk, sub_v))
            continue

        if "." in k:
            parts = k.split(".")
            if len(parts) == 2 and parts[0] in ("bionic", "optimizer", "loads", "formwork", "spec"):
                sec = parts[0]
                fld = parts[1]
                if sec == "optimizer" and fld in flat_aliases and flat_aliases[fld][0] == "optimizer":
                    fld = flat_aliases[fld][1]
                entries.append((k, sec, fld, raw_v))
            elif len(parts) == 3 and parts[0] == "bionic" and parts[1] == "formwork":
                entries.append((k, "formwork", parts[2], raw_v))
            else:
                ignored.append(k)
                warns.append(f"Unknown nested override key '{k}'; ignored.")
            continue

        if k in flat_aliases:
            sec, fld = flat_aliases[k]
            entries.append((k, sec, fld, raw_v))
        elif k in spec_scalar_fields:
            entries.append((k, "spec", k, raw_v))
        elif k in bionic_fields:
            entries.append((k, "bionic", k, raw_v))
        elif k in optimizer_fields:
            entries.append((k, "optimizer", k, raw_v))
        elif k in load_fields:
            entries.append((k, "loads", k, raw_v))
        elif k in formwork_fields:
            entries.append((k, "formwork", k, raw_v))
        else:
            ignored.append(k)
            warns.append(f"Unknown manual override key '{k}'; ignored.")

    explicit_bio_pattern = False
    explicit_strategy_weights = False
    explicit_bio_patterns_mix = False
    explicit_print_material = False
    explicit_design_scope = False
    explicit_construction_mode = False
    explicit_internal_core_mode = False
    explicit_opt_method = False

    for report_key, section, field, val in entries:
        if section == "spec":
            if field in ("material", "print_material"):
                if not isinstance(val, str) or val.lower().strip() not in MATERIALS:
                    ignored.append(report_key)
                    warns.append(f"Unknown material '{val}' for '{report_key}'; ignored.")
                    continue
                mat_id = val.lower().strip()
                if field == "material":
                    out.material = mat_id
                    if not explicit_print_material:
                        out.print_material = mat_id
                else:
                    explicit_print_material = True
                    out.print_material = mat_id
                applied[report_key] = mat_id
                continue

            if field == "bounding_box_mm":
                if not isinstance(val, (list, tuple)) or len(val) != 3 or any(isinstance(x, bool) for x in val):
                    ignored.append(report_key)
                    warns.append(f"Invalid bounding_box_mm '{val}'; ignored.")
                    continue
                try:
                    tb = (round(float(val[0]), 1), round(float(val[1]), 1), round(float(val[2]), 1))
                except (TypeError, ValueError):
                    ignored.append(report_key)
                    warns.append(f"Non-numeric bounding_box_mm '{val}'; ignored.")
                    continue
                if not all(math.isfinite(x) and 1.0 <= x <= 50000.0 for x in tb):
                    ignored.append(report_key)
                    warns.append(f"Out-of-range bounding_box_mm '{val}'; ignored.")
                    continue
                if any(abs(tb[i] - out.bounding_box_mm[i]) > 0.5 for i in range(3)):
                    out = rescale_spec_geometry(out, target_size_mm=tb, preserve_bolt_holes=True)
                else:
                    out.bounding_box_mm = tb
                applied[report_key] = list(out.bounding_box_mm)
                continue

            ok, validated_spec, err = _validate_and_assign_model_field(out, BionicSpec, field, val)
            if not ok:
                ignored.append(report_key)
                warns.append(f"Invalid override '{report_key}': {err}")
                continue
            out = validated_spec
            applied[report_key] = getattr(out, field)

        elif section == "bionic":
            ok, validated_bionic, err = _validate_and_assign_model_field(out.bionic, BionicParameters, field, val)
            if not ok:
                ignored.append(report_key)
                warns.append(f"Invalid override '{report_key}': {err}")
                continue
            out.bionic = validated_bionic
            applied[report_key] = getattr(out.bionic, field)
            if field == "bio_pattern":
                explicit_bio_pattern = True
            elif field == "strategy_weights":
                explicit_strategy_weights = True
            elif field == "bio_patterns_mix":
                explicit_bio_patterns_mix = True
            elif field == "design_scope":
                explicit_design_scope = True
            elif field == "construction_mode":
                explicit_construction_mode = True
            elif field == "internal_core_mode":
                explicit_internal_core_mode = True

        elif section == "optimizer":
            ok, validated_opt, err = _validate_and_assign_model_field(out.optimizer, OptimizerSettings, field, val)
            if not ok:
                ignored.append(report_key)
                warns.append(f"Invalid override '{report_key}': {err}")
                continue
            out.optimizer = validated_opt
            applied[report_key] = getattr(out.optimizer, field)
            if field == "method":
                explicit_opt_method = True

        elif section == "loads":
            ok, validated_loads, err = _validate_and_assign_model_field(out.loads, LoadSettings, field, val)
            if not ok:
                ignored.append(report_key)
                warns.append(f"Invalid override '{report_key}': {err}")
                continue
            out.loads = validated_loads
            applied[report_key] = getattr(out.loads, field)

        elif section == "formwork":
            ok, validated_fw, err = _validate_and_assign_model_field(out.bionic.formwork, FormworkSettings, field, val)
            if not ok:
                ignored.append(report_key)
                warns.append(f"Invalid override '{report_key}': {err}")
                continue
            out.bionic.formwork = validated_fw
            if out.bionic.formwork.enabled and out.bionic.print_structure_mode == "auto":
                out.bionic.print_structure_mode = "formwork_fill"
                if not explicit_design_scope:
                    out.bionic.design_scope = "print_3d"
            applied[report_key] = getattr(out.bionic.formwork, field)

        else:
            ignored.append(report_key)
            warns.append(f"Unknown override section '{section}' for '{report_key}'; ignored.")

    # Coherent cross-field syncing without ever clobbering explicit user choices
    if explicit_bio_pattern and not explicit_strategy_weights and not explicit_bio_patterns_mix:
        if out.bionic.bio_pattern not in ("hybrid_mix", "auto_supreme"):
            out.bionic.strategy_weights = {}
            out.bionic.bio_patterns_mix = []
    else:
        if explicit_strategy_weights and out.bionic.strategy_weights:
            if not explicit_bio_patterns_mix:
                out.bionic.bio_patterns_mix = list(out.bionic.strategy_weights.keys())
            if not explicit_bio_pattern and len(out.bionic.strategy_weights) >= 2 and out.bionic.bio_pattern != "auto_supreme":
                out.bionic.bio_pattern = "hybrid_mix"
        elif explicit_bio_patterns_mix and len(out.bionic.bio_patterns_mix) >= 2:
            if not explicit_bio_pattern and out.bionic.bio_pattern != "auto_supreme":
                out.bionic.bio_pattern = "hybrid_mix"

    if not explicit_construction_mode and len(out.bionic.construction_modes_mix) >= 2 and out.bionic.construction_mode != "auto_supreme":
        if any(k.endswith("construction_modes_mix") for k in applied):
            out.bionic.construction_mode = "hybrid_mix"

    if not explicit_internal_core_mode and len(out.bionic.internal_core_modes_mix) >= 2 and out.bionic.internal_core_mode in ("auto", "hybrid_mix"):
        if any(k.endswith("internal_core_modes_mix") for k in applied):
            out.bionic.internal_core_mode = "hybrid_mix"

    if not explicit_opt_method and len(out.optimizer.methods_mix) >= 2 and out.optimizer.method != "auto_supreme":
        if any(k.endswith("methods_mix") for k in applied):
            out.optimizer.method = "hybrid_mix"

    if not explicit_design_scope and out.bionic.print_structure_mode != "auto":
        if any(k.endswith("print_structure_mode") for k in applied):
            out.bionic.design_scope = "print_3d"

    if ignored:
        summary_msg = (
            f"Pominięto nieznane lub niepoprawne parametry manual_overrides: {', '.join(ignored)}"
            if lang == "pl"
            else f"Ignored unknown or invalid manual_overrides: {', '.join(ignored)}"
        )
        if summary_msg not in warns:
            warns.append(summary_msg)

    return out, applied, ignored, warns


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

    explicit_autofusion = overrides.pop("autofusion_enabled", None) if "autofusion_enabled" in overrides else None
    validated_spec, applied_manual_overrides, ignored_manual_overrides, ov_warns = _apply_manual_overrides_to_spec(
        defaults_spec,
        overrides,
        lang=lang,
    )
    warns.extend(ov_warns)

    # Extract applied overrides mapped onto _DIRECT_AUTO_KEYS (supports flat, nested, and dotted keys)
    direct_overrides: Dict[str, Any] = {}
    for k in _DIRECT_AUTO_KEYS:
        if k in applied_manual_overrides:
            direct_overrides[k] = applied_manual_overrides[k]
        elif f"bionic.{k}" in applied_manual_overrides:
            direct_overrides[k] = applied_manual_overrides[f"bionic.{k}"]
        elif k == "optimizer_method" and ("optimizer.method" in applied_manual_overrides or "method" in applied_manual_overrides):
            direct_overrides[k] = validated_spec.optimizer.method
        elif k == "target_safety_factor" and (
            "optimizer.target_safety_factor" in applied_manual_overrides or "safety_factor" in applied_manual_overrides
        ):
            direct_overrides[k] = validated_spec.optimizer.target_safety_factor

    merged: Dict[str, Any] = {}
    for k in _DIRECT_AUTO_KEYS:
        if k in direct_overrides and direct_overrides[k] is not None:
            merged[k] = direct_overrides[k]
            manual_keys.append(k)
        else:
            merged[k] = raw.get(k)
            auto_keys.append(k)

    for ak in applied_manual_overrides:
        if ak not in manual_keys:
            manual_keys.append(ak)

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
    default_pat = defaults_spec.bionic.bio_pattern if base_spec is not None else "hybrid_mix"
    raw_pat = str(merged.get("bio_pattern") or default_pat or "hybrid_mix").lower().strip()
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

    explicit_bio_pattern = "bio_pattern" in direct_overrides
    explicit_fusion_override = ("strategy_weights" in direct_overrides) or ("bio_patterns_mix" in direct_overrides)
    default_autofusion = (
        bool(defaults_spec.bionic.strategy_weights) or _prompt_requests_strategy_fusion(prompt)
        if (base_spec is not None and not raw)
        else True
    )
    autofusion_raw = explicit_autofusion if explicit_autofusion is not None else raw.get("autofusion_enabled", default_autofusion)

    if explicit_bio_pattern and not explicit_fusion_override and pat not in ("hybrid_mix", "auto_supreme"):
        # Never let autofusion_enabled overwrite an explicit single bio_pattern in manual_overrides
        require_fusion = False
        if pat == "solid":
            strategy_weights: Dict[str, float] = {}
        elif merged.get("strategy_weights"):
            strategy_weights = normalize_strategy_weights(
                merged.get("strategy_weights"),
                fallback_patterns=[],
                require_fusion=False,
            )
        else:
            strategy_weights = {}
        bio_patterns_mix = list(strategy_weights.keys())
    else:
        require_fusion = bool(autofusion_raw) and pat != "solid"
        if require_fusion or merged.get("strategy_weights"):
            strategy_weights = normalize_strategy_weights(
                merged.get("strategy_weights"),
                fallback_patterns=fallback_pats,
                require_fusion=require_fusion,
            )
            bio_patterns_mix = list(strategy_weights.keys())
            if len(bio_patterns_mix) >= 2 and pat != "auto_supreme" and not explicit_bio_pattern:
                pat = "hybrid_mix"
        else:
            strategy_weights = {}
            bio_patterns_mix = list(defaults_spec.bionic.bio_patterns_mix) if base_spec is not None else []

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
    ) or STRATEGY_CATALOG.get(pat, {}).get("label_pl", pat)
    dominant_label_en = ", ".join(
        f"{STRATEGY_CATALOG.get(k, {}).get('label_en', k)} ({round(w * 100)}%)"
        for k, w in strategy_weights.items()
    ) or STRATEGY_CATALOG.get(pat, {}).get("label_en", pat)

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
        "applied_manual_overrides": applied_manual_overrides,
        "ignored_manual_overrides": ignored_manual_overrides,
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
    base = active_router._synthesize_bionic_spec(prompt or "Bioniczny wspornik", current_spec=current_spec, any_thing=True)       # only the settings are taken from it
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


def plan_as_built(plan: Dict[str, Any], spec: BionicSpec) -> Dict[str, Any]:
    """The plan with the settings of the finished project: an AI designs from the words, so the first guesses of the program may differ from what was built."""
    made = {**{k: getattr(spec.bionic, k) for k in plan.get("params") or {} if hasattr(spec.bionic, k)},
            "bounding_box_mm": list(spec.bounding_box_mm), "material": spec.material, "optimizer_method": spec.optimizer.method, "target_safety_factor": spec.optimizer.target_safety_factor}
    params = {k: made.get(k, v) for k, v in (plan.get("params") or {}).items()}
    names = {"pl": "Projekt AI według Twojego opisu", "en": "Designed by the AI from your description"}
    said = {k: f"{names[k]}: {params.get('construction_mode')}, {params.get('bio_pattern')}, {str(spec.material).upper()}, SF {spec.optimizer.target_safety_factor:.1f}." for k in names}
    forces = {**(plan.get("forces") or {}), "items": [q.model_dump(mode="json") for q in spec.loads.forces]}
    return {**plan, "forces": forces, "params": params, "strategy_weights": dict(spec.bionic.strategy_weights), "bio_patterns_mix": list(spec.bionic.bio_patterns_mix), "autofusion_enabled": len(spec.bionic.strategy_weights) >= 2,
            "rationale_pl": said["pl"], "rationale_en": said["en"], "rationale": said["en"] if plan.get("rationale") == plan.get("rationale_en") else said["pl"]}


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
    """Analyze the main prompt and produce a full, validated auto-parameter plan + strategy autofusion, and the list of forces (`plan["forces"]`)."""
    from concurrent.futures import ThreadPoolExecutor

    from biotopo.plan_forces import plan_forces

    with ThreadPoolExecutor(1) as beside:                             # two questions to the model at the same time: the user waits for the longer one only
        forces = beside.submit(plan_forces, prompt, router, provider or "heuristic_bionic", model_name, manual_overrides)
        plan, used_provider, warning = _plan_settings(prompt, router, provider, model_name, manual_overrides, current_spec, refine, lang)
        return {**plan, "forces": forces.result()}, used_provider, warning


def _plan_settings(
    prompt: str,
    router: Optional[AIRouter],
    provider: str,
    model_name: Optional[str],
    manual_overrides: Optional[Dict[str, Any]],
    current_spec: Optional[BionicSpec],
    refine: bool,
    lang: str,
) -> Tuple[Dict[str, Any], str, Optional[str]]:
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


_THICKER = ("pogrub", "grubsz", "grubiej", "thicker", "thicken")
_THINNER = ("pocieni", "cieńsz", "ciensz", "cieniej", "odchudz", "odchudź", "thinner", "slim down")
NOT_UNDERSTOOD = {
    "pl": "Kształt się nie zmienił. Bez AI program rozumie tylko proste polecenia: grubiej, cieniej, lżej, mocniej, gładziej, wyżej, szerzej, bardziej organicznie, pod druk 3D. Do innych poprawek wybierz AI z listy i powtórz polecenie.",
    "en": "The shape has not changed. Without AI the program understands only simple requests: thicker, thinner, lighter, stronger, smoother, taller, wider, more organic, for 3D printing. For other refinements choose an AI from the list and repeat the request.",
}


def _apply_offline_refinement_rules(spec: BionicSpec, refine_prompt: str) -> Tuple[BionicSpec, List[str]]:
    """Apply deterministic targeted refinement preserving full context of current_spec."""
    out = spec.model_copy(deep=True)
    p = (refine_prompt or "").lower()
    notes: List[str] = []

    has_existing_weights = bool(out.bionic.strategy_weights)
    prompt_wants_fusion = _prompt_requests_strategy_fusion(refine_prompt)
    allow_fusion_update = has_existing_weights or prompt_wants_fusion

    weights: Dict[str, float] = {}
    if allow_fusion_update:
        weights = normalize_strategy_weights(
            out.bionic.strategy_weights or None,
            fallback_patterns=out.bionic.bio_patterns_mix or [out.bionic.bio_pattern],
            require_fusion=prompt_wants_fusion or (len(out.bionic.strategy_weights or {}) >= 2),
        )
    weights_modified = False

    # 1. Boost organic / bionic nature
    if any(k in p for k in ["organiczn", "roślin", "roslin", "bionic", "natural", "organic", "venation", "koron", "płynniejsz"]):
        if allow_fusion_update:
            weights["plant_venation"] = weights.get("plant_venation", 0.0) + 0.25
            weights["trabecular_bone"] = weights.get("trabecular_bone", 0.0) + 0.15
            weights_modified = True
        out.bionic.bionic_flair = round(min(1.0, float(out.bionic.bionic_flair) + 0.16), 2)
        out.bionic.organic_blend_radius = round(min(60.0, float(out.bionic.organic_blend_radius) + 2.5), 1)
        out.bionic.smoothing_iterations = min(25, int(out.bionic.smoothing_iterations) + 2)
        notes.append("wzmocniono charakter organiczny i sploty biologiczne")

    # 2. Boost mathematical / geometric character
    if any(k in p for k in ["matematyczn", "geometryczn", "gyroid", "tpms", "voronoi", "schwarz", "fraktal", "math", "geometric"]):
        if allow_fusion_update:
            weights["gyroid"] = weights.get("gyroid", 0.0) + 0.26
            weights["voronoi_truss"] = weights.get("voronoi_truss", 0.0) + 0.18
            if "schwarz" in p:
                weights["schwarz_d"] = weights.get("schwarz_d", 0.0) + 0.25
            weights_modified = True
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

    # 8. Thicker / thinner: every limb the design has; a body grown by the optimiser gets more or less material instead
    thicker, thinner = any(k in p for k in _THICKER), any(k in p for k in _THINNER)
    if thicker != thinner:
        said = re.search(r"(\d+(?:[.,]\d+)?)\s*(%|proc|percent|mm)", p)
        amount = float(said.group(1).replace(",", ".")) if said else 20.0
        in_mm = bool(said) and said.group(2) == "mm"
        sign = 1.0 if thicker else -1.0
        share = 1.0 + sign * min(amount, 100.0 if thicker else 60.0) / 100.0
        grow = (lambda v: max(0.8, v + sign * amount)) if in_mm else (lambda v: max(0.8, v * share))             # a thickness in mm
        for st in out.strokes:
            if float(st.flatten_z) < 0.6:                          # a blade or a panel: thicker, not wider
                wide = max(float(st.radius_start), float(st.radius_end))
                st.flatten_z = round(min(5.0, max(0.04, grow(2.0 * wide * float(st.flatten_z)) / (2.0 * wide))), 4)
            else:
                st.radius_start, st.radius_end = (round(max(0.5, grow(2.0 * float(r)) / 2.0), 3) for r in (st.radius_start, st.radius_end))
        if not out.strokes:
            out.bionic.volume_fraction = round(min(0.75, max(0.08, float(out.bionic.volume_fraction) * (1.0 + sign * 0.2 if in_mm else share))), 3)
        how = "" if in_mm and not out.strokes else f" o {amount:g}{' mm' if in_mm else '%'}".replace(".", ",")
        notes.append(("pogrubiono" if thicker else "pocieniono") + how)

    if allow_fusion_update and (weights_modified or prompt_wants_fusion):
        normed = normalize_strategy_weights(
            weights,
            require_fusion=prompt_wants_fusion or (len(weights) >= 2),
        )
        out.bionic.strategy_weights = normed
        out.bionic.bio_patterns_mix = list(normed.keys())
        if len(out.bionic.bio_patterns_mix) >= 2 and out.bionic.bio_pattern != "auto_supreme":
            out.bionic.bio_pattern = "hybrid_mix"

    return out, notes                                         # no notes: nothing was understood, so nothing was changed and the caller says it


def apply_targeted_refinement(
    current_spec: BionicSpec,
    refine_prompt: str,
    router: Optional[AIRouter] = None,
    provider: str = "heuristic_bionic",
    model_name: Optional[str] = None,
    manual_overrides: Optional[Dict[str, Any]] = None,
    lang: str = "pl",
    return_details: bool = False,
    effort: str = "high",
) -> Any:
    """Refine an existing BionicSpec while preserving full context, strategies, and constraints."""
    used_provider = provider or "heuristic_bionic"
    warning: Optional[str] = None
    refined: Optional[BionicSpec] = None
    notes: List[str] = []
    applied_manual_overrides: Dict[str, Any] = {}
    ignored_manual_overrides: List[str] = []

    if router is not None and used_provider not in ("heuristic_bionic", "antigravity_mcp"):
        try:
            cand_spec, used_provider, warning = router.generate_spec(
                refine_prompt,
                provider=used_provider,
                current_spec=current_spec,
                model_name=model_name,
                refine=True,
                effort=effort or "high",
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
        if not notes:
            said = NOT_UNDERSTOOD["en" if lang == "en" else "pl"]
            warning = f"{said} ({warning})" if warning else said
    else:
        # Preserve existing strategy_weights if LLM dropped them, or fuse only when explicitly requested
        prompt_wants_fusion = _prompt_requests_strategy_fusion(refine_prompt)
        overrides_want_fusion = _overrides_request_strategy_fusion(manual_overrides)
        if not refined.bionic.strategy_weights:
            if current_spec.bionic.strategy_weights:
                refined.bionic.strategy_weights = normalize_strategy_weights(
                    current_spec.bionic.strategy_weights,
                    fallback_patterns=refined.bionic.bio_patterns_mix or [refined.bionic.bio_pattern],
                    require_fusion=len(current_spec.bionic.strategy_weights) >= 2,
                )
            elif prompt_wants_fusion or overrides_want_fusion:
                refined.bionic.strategy_weights = normalize_strategy_weights(
                    None,
                    fallback_patterns=refined.bionic.bio_patterns_mix or [refined.bionic.bio_pattern],
                    require_fusion=True,
                )
                refined.bionic.bio_patterns_mix = list(refined.bionic.strategy_weights.keys())
                if len(refined.bionic.bio_patterns_mix) >= 2 and refined.bionic.bio_pattern != "auto_supreme":
                    refined.bionic.bio_pattern = "hybrid_mix"

    if manual_overrides:
        refined, applied_manual_overrides, ignored_manual_overrides, ov_warns = _apply_manual_overrides_to_spec(
            refined,
            manual_overrides,
            lang=lang,
        )
        refined.design_choices = [k for k in CHOICES if k in {*current_spec.design_choices, *chosen_keys(manual_overrides, overrides=True)}]
        if ov_warns:
            ov_msg = "; ".join(ov_warns)
            warning = f"{warning}; {ov_msg}" if warning else ov_msg

    # Validate & record warnings if any
    val_res = validate_bionic_spec(refined)
    if not val_res.get("ok", val_res.get("is_valid", True)):
        errs = "; ".join(val_res.get("errors") or [])
        if errs:
            warning = f"{warning}; {errs}" if warning else errs

    summary_note = "; ".join(notes) if notes else refine_prompt.strip()
    if notes or refined is not None and refined.model_dump(exclude={"ai_reasoning"}) != current_spec.model_dump(exclude={"ai_reasoning"}):
        refined.ai_reasoning = f"Poprawka: {summary_note}" if lang == "pl" else f"Refinement: {summary_note}"
    if return_details:
        return {
            "spec": refined,
            "provider": used_provider,
            "warning": warning,
            "applied_manual_overrides": applied_manual_overrides,
            "ignored_manual_overrides": ignored_manual_overrides,
        }
    return refined, used_provider, warning


_STROKE_DIFF_FIELDS: Tuple[str, ...] = (
    "kind",
    "points",
    "radius_start",
    "radius_end",
    "flatten_y",
    "flatten_z",
    "flat_top",
    "surface_pressure_kpa",
    "mode_hint",
)

_ZONE_DIFF_FIELDS: Tuple[str, ...] = (
    "role",
    "shape",
    "center",
    "radius",
    "hole_radius",
    "height",
    "axis",
    "force_vector",
)


def _norm_diff_value(val: Any, field_name: str) -> Any:
    if field_name == "points":
        return [[round(float(c), 4) for c in pt] for pt in (val or [])]
    if field_name in ("center", "force_vector"):
        return [round(float(c), 4) for c in (val or (0.0, 0.0, 0.0))]
    if field_name in (
        "radius_start",
        "radius_end",
        "flatten_y",
        "flatten_z",
        "surface_pressure_kpa",
        "radius",
        "hole_radius",
        "height",
    ):
        return round(float(val), 4)
    if field_name == "flat_top":
        return bool(val)
    return val


def _index_named_items(items: Iterable[Any]) -> Dict[str, Any]:
    indexed: Dict[str, Any] = {}
    counts: Dict[str, int] = {}
    for item in items:
        base = str(getattr(item, "name", "") or "unnamed")
        idx = counts.get(base, 0)
        counts[base] = idx + 1
        key = base if idx == 0 else f"{base}#{idx + 1}"
        indexed[key] = item
    return indexed


def _is_field_requested(field_name: str, req_set: Optional[set]) -> bool:
    if req_set is None:
        return True
    if field_name in req_set:
        return True
    if "." in field_name:
        sec, fld = field_name.split(".", 1)
        if fld in req_set or sec in req_set:
            return True
        if field_name == "optimizer.method" and "optimizer_method" in req_set:
            return True
        if field_name == "optimizer.target_safety_factor" and (
            "target_safety_factor" in req_set or "safety_factor" in req_set
        ):
            return True
        if field_name.startswith("formwork.") and (f"bionic.{field_name}" in req_set or "bionic.formwork" in req_set):
            return True
    else:
        if f"bionic.{field_name}" in req_set:
            return True
        if field_name == "optimizer_method" and ("optimizer.method" in req_set or "method" in req_set):
            return True
        if field_name == "target_safety_factor" and (
            "optimizer.target_safety_factor" in req_set or "safety_factor" in req_set
        ):
            return True
    return False


def compute_spec_diff(
    old_spec: BionicSpec,
    new_spec: BionicSpec,
    old_meta: Optional[Dict[str, Any]] = None,
    new_meta: Optional[Dict[str, Any]] = None,
    requested_keys: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """Compute clear human-readable parameter, stroke, zone, strategy-weight, and metric diffs between two versions."""
    param_changes: List[Dict[str, Any]] = []
    req_set: Optional[set] = (
        {str(k).strip() for k in requested_keys if str(k).strip()}
        if requested_keys is not None
        else None
    )

    tracked_fields: List[Tuple[str, Any, Any]] = [
        ("material", old_spec.material, new_spec.material),
        ("print_material", old_spec.print_material, new_spec.print_material),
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

    # Additional BionicParameters / OptimizerSettings / LoadSettings / FormworkSettings fields
    already_tracked_bionic = {
        "design_scope",
        "print_structure_mode",
        "internal_core_mode",
        "construction_mode",
        "construction_modes_mix",
        "bio_pattern",
        "bio_patterns_mix",
        "bionic_flair",
        "spatial_freedom",
        "volume_fraction",
        "cortical_shell_mm",
        "trabecular_porosity",
        "trabecular_scale_mm",
        "organic_blend_radius",
        "smoothing_iterations",
        "flat_base_cut",
        "strategy_weights",
        "formwork",
    }
    for bf in BionicParameters.model_fields:
        if bf not in already_tracked_bionic:
            tracked_fields.append((bf, getattr(old_spec.bionic, bf), getattr(new_spec.bionic, bf)))
    for of in OptimizerSettings.model_fields:
        if of not in ("method", "target_safety_factor"):
            tracked_fields.append((f"optimizer.{of}", getattr(old_spec.optimizer, of), getattr(new_spec.optimizer, of)))
    for lf in LoadSettings.model_fields:
        tracked_fields.append((f"loads.{lf}", getattr(old_spec.loads, lf), getattr(new_spec.loads, lf)))
    for ff in FormworkSettings.model_fields:
        tracked_fields.append((f"formwork.{ff}", getattr(old_spec.bionic.formwork, ff), getattr(new_spec.bionic.formwork, ff)))

    for field_name, old_val, new_val in tracked_fields:
        if old_val != new_val:
            entry: Dict[str, Any] = {"field": field_name, "old": old_val, "new": new_val}
            if not _is_field_requested(field_name, req_set):
                entry["unrequested"] = True
            param_changes.append(entry)

    n_scalar_param_changes = len(param_changes)

    # Strokes diff by name
    old_strokes = _index_named_items(old_spec.strokes)
    new_strokes = _index_named_items(new_spec.strokes)
    stroke_changes: List[Dict[str, Any]] = []
    for s_key in list(dict.fromkeys(list(old_strokes.keys()) + list(new_strokes.keys()))):
        os_obj = old_strokes.get(s_key)
        ns_obj = new_strokes.get(s_key)
        s_name = getattr(ns_obj or os_obj, "name", s_key)
        s_req = True if req_set is None else (
            "strokes" in req_set or f"strokes.{s_name}" in req_set or f"stroke:{s_name}" in req_set
        )
        if os_obj is None and ns_obj is not None:
            sc_entry: Dict[str, Any] = {
                "name": s_name,
                "change": "added",
                "fields": {f: _norm_diff_value(getattr(ns_obj, f), f) for f in _STROKE_DIFF_FIELDS},
            }
            if not s_req:
                sc_entry["unrequested"] = True
            stroke_changes.append(sc_entry)
            pc = {"field": f"stroke:{s_name}", "old": None, "new": f"added ({ns_obj.kind})"}
            if not s_req:
                pc["unrequested"] = True
            param_changes.append(pc)
        elif ns_obj is None and os_obj is not None:
            sc_entry = {
                "name": s_name,
                "change": "removed",
                "fields": {f: _norm_diff_value(getattr(os_obj, f), f) for f in _STROKE_DIFF_FIELDS},
            }
            if not s_req:
                sc_entry["unrequested"] = True
            stroke_changes.append(sc_entry)
            pc = {"field": f"stroke:{s_name}", "old": f"present ({os_obj.kind})", "new": "removed"}
            if not s_req:
                pc["unrequested"] = True
            param_changes.append(pc)
        elif os_obj is not None and ns_obj is not None:
            changed_fields: Dict[str, Dict[str, Any]] = {}
            for f in _STROKE_DIFF_FIELDS:
                ov = _norm_diff_value(getattr(os_obj, f), f)
                nv = _norm_diff_value(getattr(ns_obj, f), f)
                if ov != nv:
                    changed_fields[f] = {"old": ov, "new": nv}
            if changed_fields:
                sc_entry = {
                    "name": s_name,
                    "change": "modified",
                    "changed_fields": changed_fields,
                }
                if not s_req:
                    sc_entry["unrequested"] = True
                stroke_changes.append(sc_entry)
                pc = {
                    "field": f"stroke:{s_name}",
                    "old": ", ".join(f"{k}={v['old']}" for k, v in changed_fields.items()),
                    "new": ", ".join(f"{k}={v['new']}" for k, v in changed_fields.items()),
                }
                if not s_req:
                    pc["unrequested"] = True
                param_changes.append(pc)

    # Zones diff by name
    old_zones = _index_named_items(old_spec.zones)
    new_zones = _index_named_items(new_spec.zones)
    zone_changes: List[Dict[str, Any]] = []
    for z_key in list(dict.fromkeys(list(old_zones.keys()) + list(new_zones.keys()))):
        oz_obj = old_zones.get(z_key)
        nz_obj = new_zones.get(z_key)
        z_name = getattr(nz_obj or oz_obj, "name", z_key)
        z_req = True if req_set is None else (
            "zones" in req_set or f"zones.{z_name}" in req_set or f"zone:{z_name}" in req_set
        )
        if oz_obj is None and nz_obj is not None:
            zc_entry: Dict[str, Any] = {
                "name": z_name,
                "change": "added",
                "fields": {f: _norm_diff_value(getattr(nz_obj, f), f) for f in _ZONE_DIFF_FIELDS},
            }
            if not z_req:
                zc_entry["unrequested"] = True
            zone_changes.append(zc_entry)
            pc = {"field": f"zone:{z_name}", "old": None, "new": f"added ({nz_obj.role})"}
            if not z_req:
                pc["unrequested"] = True
            param_changes.append(pc)
        elif nz_obj is None and oz_obj is not None:
            zc_entry = {
                "name": z_name,
                "change": "removed",
                "fields": {f: _norm_diff_value(getattr(oz_obj, f), f) for f in _ZONE_DIFF_FIELDS},
            }
            if not z_req:
                zc_entry["unrequested"] = True
            zone_changes.append(zc_entry)
            pc = {"field": f"zone:{z_name}", "old": f"present ({oz_obj.role})", "new": "removed"}
            if not z_req:
                pc["unrequested"] = True
            param_changes.append(pc)
        elif oz_obj is not None and nz_obj is not None:
            changed_fields = {}
            for f in _ZONE_DIFF_FIELDS:
                ov = _norm_diff_value(getattr(oz_obj, f), f)
                nv = _norm_diff_value(getattr(nz_obj, f), f)
                if ov != nv:
                    changed_fields[f] = {"old": ov, "new": nv}
            if changed_fields:
                zc_entry = {
                    "name": z_name,
                    "change": "modified",
                    "changed_fields": changed_fields,
                }
                if not z_req:
                    zc_entry["unrequested"] = True
                zone_changes.append(zc_entry)
                pc = {
                    "field": f"zone:{z_name}",
                    "old": ", ".join(f"{k}={v['old']}" for k, v in changed_fields.items()),
                    "new": ", ".join(f"{k}={v['new']}" for k, v in changed_fields.items()),
                }
                if not z_req:
                    pc["unrequested"] = True
                param_changes.append(pc)

    # Strategy weights diff
    old_w = dict(old_spec.bionic.strategy_weights or {})
    new_w = dict(new_spec.bionic.strategy_weights or {})
    all_strats = list(dict.fromkeys(list(old_w.keys()) + list(new_w.keys())))
    strategy_weight_changes: List[Dict[str, Any]] = []
    for s in all_strats:
        ov = round(float(old_w.get(s, 0.0)), 4)
        nv = round(float(new_w.get(s, 0.0)), 4)
        if abs(nv - ov) >= 0.005:
            sw_entry: Dict[str, Any] = {
                "strategy": s,
                "old": ov,
                "new": nv,
                "delta": round(nv - ov, 4),
            }
            if req_set is not None and not (
                "strategy_weights" in req_set
                or "bionic.strategy_weights" in req_set
                or "bio_patterns_mix" in req_set
                or "bionic.bio_patterns_mix" in req_set
                or f"strategy_weights.{s}" in req_set
            ):
                sw_entry["unrequested"] = True
            strategy_weight_changes.append(sw_entry)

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
    if total_changes:
        parts_pl: List[str] = []
        parts_en: List[str] = []
        if n_scalar_param_changes:
            parts_pl.append(f"{n_scalar_param_changes} param.")
            parts_en.append(f"{n_scalar_param_changes} params")
        if strategy_weight_changes:
            parts_pl.append(f"{len(strategy_weight_changes)} wag strategii")
            parts_en.append(f"{len(strategy_weight_changes)} strategy weights")
        if stroke_changes:
            parts_pl.append(f"{len(stroke_changes)} krzywych")
            parts_en.append(f"{len(stroke_changes)} strokes")
        if zone_changes:
            parts_pl.append(f"{len(zone_changes)} stref")
            parts_en.append(f"{len(zone_changes)} zones")
        summary_pl = "Zmieniono " + ", ".join(parts_pl)
        summary_en = "Changed " + ", ".join(parts_en)
    else:
        summary_pl = "Brak zmian parametrów"
        summary_en = "No parameter changes"

    return {
        "param_changes": param_changes,
        "stroke_changes": stroke_changes,
        "zone_changes": zone_changes,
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


_LENGTH = re.compile(r"\d+(?:[.,]\d+)?(?:\s*(?:x|×|na|by)\s*\d+(?:[.,]\d+)?)*\s*(?:mm|cm|m|metr\w*|metre\w*|meter\w*|in|inch\w*|cal\w*|ft)(?![\w²³/])", re.I)


def named_sizes(prompt: str) -> str:
    """Lengths as the user wrote them: "60 cm", "20 × 40 m"; '' when there is none."""
    return ", ".join(dict.fromkeys(m.group(0).strip() for m in _LENGTH.finditer(prompt or "")))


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

    # Without a project nobody knows the size or the material: what the user said is quoted, the rest is left to the picture.
    mat_id = (auto_plan or {}).get("params", {}).get("material") or (spec.material if spec else None)
    mat_obj = MATERIALS.get(str(mat_id))
    mat_name = mat_obj.name if mat_obj else str(mat_id).upper() if mat_id else "as in the subject"
    bbox = (auto_plan or {}).get("params", {}).get("bounding_box_mm") or (list(spec.bounding_box_mm) if spec else None)
    dims_str = f"{round(float(bbox[0]))}x{round(float(bbox[1]))}x{round(float(bbox[2]))} mm" if bbox else named_sizes(prompt)
    known = "".join([f" | Approximate scale: {dims_str}" if dims_str else "", f" | Material: {mat_name}" if mat_id else ""])
    cm_mode = (auto_plan or {}).get("params", {}).get("construction_mode") or (
        spec.bionic.construction_mode if spec else "openwork_lattice"
    )
    subject = (prompt or "").strip() or (spec.project_name if spec else "Bionic 3D object")

    if clean_mode == "render_3d":
        prompt_text = (
            f"Use the attached 3D CAD screenshot from BioTop Studio as the exact geometric and silhouette reference. "
            f"Generate a high-resolution image (aspect ratio {clean_ar}) that strictly preserves the object's shape, "
            f"proportions{f' ({dims_str})' if dims_str else ''}, openings, and topology ({cm_mode}), while upgrading it to {style_meta['directive']}.\n"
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
            f"Construction character: {cm_mode}{known}\n"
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

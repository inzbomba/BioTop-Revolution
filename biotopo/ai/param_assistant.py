"""Conversational Parameter Assistant for BioTop Studio (PL/EN, multi-provider + Grok bridge)."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from biotopo.ai.router import CLAUDE_CLI_MODELS, CODEX_CLI_MODELS
from biotopo.materials import MATERIALS
from biotopo.models import INTERNAL_CORE_MODES, _INTERNAL_CORE_MODE_ALIASES, _PATTERN_ALIASES

_DEFAULT_BRIDGE_DIR = Path(os.environ.get("BIOTOPO_BRIDGE_DIR", str(Path.home() / "bridge")))
BRIDGE_DIR = Path(os.getenv("GROK_BRIDGE_DIR", str(_DEFAULT_BRIDGE_DIR)))
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")

_MATERIAL_ENUM = list(MATERIALS.keys())

_BIO_PATTERN_ENUM = [
    "auto_supreme",
    "hybrid_mix",
    "trabecular_bone",
    "plant_venation",
    "arboreal_canopy",
    "bamboo_nodes",
    "honeycomb_diatom",
    "nautilus_spiral",
    "euplectella_glass",
    "bouligand_helicoid",
    "voronoi_truss",
    "gyroid",
    "schwarz_p",
    "schwarz_d",
    "spinodoid",
    "auxetic",
    "solid",
]

_CONSTRUCTION_MODE_ENUM = [
    "auto_supreme",
    "hybrid_mix",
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
]

_OPTIMIZER_METHOD_ENUM = [
    "auto_supreme",
    "hybrid_mix",
    "simp",
    "stress_constrained",
    "bone_remodeling",
    "sko_tree",
    "force_form",
]

_PRIMARY_LOAD_DIR_ENUM = [
    "auto",
    "0,0,-1",
    "0,0,1",
    "1,0,0",
    "-1,0,0",
    "0,1,0",
    "0,-1,0",
    "0.707,0,-0.707",
    "custom",
]

_MESH_QUALITY_ENUM = ["draft", "standard", "high", "ultra"]
_DESIGN_SCOPE_ENUM = ["conceptual", "print_3d"]
_PRINT_STRUCTURE_MODE_ENUM = ["auto", "solid_slicer", "bionic_infill", "hollow_shell", "formwork_fill"]
_INTERNAL_CORE_MODE_ENUM = [*INTERNAL_CORE_MODES, "hybrid_mix"]

PARAM_SCHEMA: Dict[str, Dict[str, Any]] = {
    "bounding_box_mm": {
        "type": "vec3",
        "min": 20.0,
        "max": 20000.0,
        "precision": 1,
        "description": "Model envelope [X, Y, Z] in mm",
    },
    "material": {
        "type": "enum",
        "values": _MATERIAL_ENUM,
        "description": "Material ID",
    },
    "bio_pattern": {
        "type": "enum",
        "values": _BIO_PATTERN_ENUM,
        "description": "Biomimetic nature pattern",
    },
    "construction_mode": {
        "type": "enum",
        "values": _CONSTRUCTION_MODE_ENUM,
        "description": "Structural form",
    },
    "spatial_freedom": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "Out-of-envelope 3D spatial expansion (0..1)",
    },
    "bionic_flair": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "Bionic sculptural expressiveness & AI imagination (0=CAD, 0.55=bionic, 1=avant-garde)",
    },
    "material_purpose": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "What the material is for (0=spare it, slim to the required factor, 0.5=as always, 1=generous for comfort and looks)",
    },
    "optimizer_method": {
        "type": "enum",
        "values": _OPTIMIZER_METHOD_ENUM,
        "description": "FEM topology optimization method",
    },
    "target_safety_factor": {
        "type": "float",
        "min": 1.0,
        "max": 6.0,
        "precision": 2,
        "description": "Target safety factor SF",
    },
    "gravity_g": {
        "type": "float",
        "min": 0.0,
        "max": 5.0,
        "precision": 2,
        "description": "Gravity in g (Earth=1.0, Mars=0.38, Moon=0.165)",
    },
    "dynamic_factor": {
        "type": "float",
        "min": 0.5,
        "max": 10.0,
        "precision": 1,
        "description": "Dynamic / impact overload multiplier",
    },
    "force_n": {
        "type": "float",
        "min": 0.0,
        "max": 500000.0,
        "precision": 0,
        "description": "Primary working force [N]",
    },
    "live_load_mass_kg": {
        "type": "float",
        "min": 0.0,
        "max": 5000.0,
        "precision": 1,
        "description": "Payload / live load mass [kg]",
    },
    "snow_kpa": {
        "type": "float",
        "min": 0.0,
        "max": 5.0,
        "precision": 1,
        "description": "Snow roof load [kPa]",
    },
    "wind_kpa": {
        "type": "float",
        "min": 0.0,
        "max": 3.0,
        "precision": 1,
        "description": "Wind pressure [kPa]",
    },
    "wind_dir_deg": {
        "type": "float",
        "min": 0.0,
        "max": 360.0,
        "precision": 0,
        "description": "Wind azimuth [deg]",
    },
    "primary_load_dir": {
        "type": "enum",
        "values": _PRIMARY_LOAD_DIR_ENUM,
        "description": "Primary load direction preset",
    },
    "volume_fraction": {
        "type": "float",
        "min": 0.14,
        "max": 0.75,
        "precision": 2,
        "description": "Target material volume fraction",
    },
    "cortical_shell_mm": {
        "type": "float",
        "min": 0.4,
        "max": 200.0,
        "precision": 1,
        "description": "Outer shell / strut wall thickness [mm]",
    },
    "trabecular_porosity": {
        "type": "float",
        "min": 0.0,
        "max": 0.75,
        "precision": 2,
        "description": "Infill porosity / relief depth (0..0.75)",
    },
    "trabecular_scale_mm": {
        "type": "float",
        "min": 2.0,
        "max": 500.0,
        "precision": 1,
        "description": "Cell / rib spacing [mm]",
    },
    "mesh_quality": {
        "type": "enum",
        "values": _MESH_QUALITY_ENUM,
        "description": "Voxel/mesh detail tier",
    },
    "nozzle_mm": {
        "type": "float",
        "min": 0.15,
        "max": 2.0,
        "precision": 2,
        "description": "FDM extruder nozzle diameter [mm] for DfAM wall audit",
    },
    "design_scope": {
        "type": "enum",
        "values": _DESIGN_SCOPE_ENUM,
        "description": "Design scope: conceptual (free FEM physics) vs print_3d (3D printing & DfAM constraints)",
    },
    "print_structure_mode": {
        "type": "enum",
        "values": _PRINT_STRUCTURE_MODE_ENUM,
        "description": "3D print structure mode: auto, solid_slicer, bionic_infill, hollow_shell, formwork_fill",
    },
    "internal_core_mode": {
        "type": "enum",
        "values": _INTERNAL_CORE_MODE_ENUM,
        "description": "Internal core architecture (Conceptual & 3D Print bionic infill): auto, trabecular_bone, tpms_minimal, cellular_spinodoid, avian_pneumatic, hollow_shell, micro_truss, fgm_field, fractal_vascular, monolithic_solid",
    },
    "internal_core_expansion": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "Internal core spatial expansion & sponginess (0=standard cross-section, 1=maximum aerated/spongy outward cross-section thickening)",
    },
    "core_expansion_mode": {
        "type": "enum",
        "values": ["stress_adaptive", "uniform", "iso_mass"],
        "description": "Internal core expansion mode: stress_adaptive (thicken high-stress/buckling zones), uniform (uniform pneumatic inflation), iso_mass (constant-mass max bending inertia)",
    },
    "avian_core_reinforcement": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "Avian pneumatic septa reinforcement strength inside the internal core (0=off, 1=strong bird-bone anti-buckling septa & air chambers)",
    },
    "epiphysis_diaphysis_gradient": {
        "type": "bool",
        "description": "Long-bone epiphysis-diaphysis density gradient: denser cancellous trabeculae near joints/anchors transitioning to an airy pneumatic shaft mid-span",
    },
    "anisotropic_bending_expansion": {
        "type": "bool",
        "description": "Directional cross-section expansion aligned to primary bending load plane (oval / I-beam cross-section for max bending inertia)",
    },
    "mattheck_bio_fillet": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "Mattheck Bio-Fillet / Root Flare adaptive stress-driven smooth blending at joints (0..1)",
    },
    "multiscale_hierarchy": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "2-level multiscale hierarchy (Macro arches + Meso secondary ribs) (0..1)",
    },
    "stress_streamline_ribs": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "Continuous organic ribs/tendons traced along FEM principal stress streamlines (0..1)",
    },
    "organic_warp_strength": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "Low-frequency 3D organic domain warping & growth tropism (0..1)",
    },
    "bionic_fenestration": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "Bionic windows/fenestrations carved in low-stress zones with reinforced rims (0..1)",
    },
    "tensegrity_dual_material": {
        "type": "bool",
        "description": "Dual-material Muscle+Bone (Tensegrity) mode exporting rigid skeleton STL + flexible tendon STL",
    },
    "foam_fiber_reinforcement": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "Directional fiber reinforcement density inside structural foam cores (0..1)",
    },
    "flat_base_cut": {
        "type": "bool",
        "description": "Flat bottom cut for 3D printing build plate",
    },
    "perturbation_strength": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "precision": 2,
        "description": "Exploratory SGLD perturbation strength in early FEM iterations (0..1)",
    },
    "spatial_dropout_rate": {
        "type": "float",
        "min": 0.0,
        "max": 0.45,
        "precision": 2,
        "description": "Early-iteration spatial dropout rate forcing alternative load paths (0..0.45)",
    },
    "random_seed": {
        "type": "int",
        "min": 0,
        "max": 999999,
        "description": "Deterministic random seed for SGLD exploration and Genetic Algorithm",
    },
    "genetic_enabled": {
        "type": "bool",
        "description": "Enable multi-generation Memetic Genetic Algorithm",
    },
    "ga_population_size": {
        "type": "int",
        "min": 4,
        "max": 16,
        "description": "Genetic Algorithm population size per generation (4..16)",
    },
    "ga_generations": {
        "type": "int",
        "min": 1,
        "max": 10,
        "description": "Number of Genetic Algorithm generations (1..10)",
    },
    "ga_mutation_rate": {
        "type": "float",
        "min": 0.05,
        "max": 0.80,
        "precision": 2,
        "description": "Genetic Algorithm gene & density mutation rate (0.05..0.80)",
    },
    "wolff_field_align": {
        "type": "bool",
        "description": "Align lattice / ribs with Wolff principal-stress trajectories",
    },
    "murray_vascular_channels": {
        "type": "bool",
        "description": "Carve Murray-law branching vascular channels (cooling / drainage / perfusion)",
    },
    "vascular_root_mm": {
        "type": "float",
        "min": 1.2,
        "max": 30.0,
        "precision": 1,
        "description": "Murray vascular root channel diameter [mm] (1.2..30)",
    },
    "printer_profile": {
        "type": "str",
        "description": "3D printer profile ID (e.g. generic_fdm, creality_k1, bambu_x1c, prusa_mk4, generic_sls_powder, generic_msla_resin)",
    },
}

_KNOWN_PRINTER_PROFILE_IDS = (
    "generic_fdm",
    "generic_fdm_large",
    "generic_msla_resin",
    "generic_sls_powder",
    "creality_k1",
    "creality_k1_max",
    "bambu_x1c",
    "bambu_a1_mini",
    "prusa_mk4",
    "voron_300",
    "prusa_xl",
)
_SAFE_PROFILE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_PRINTER_PROFILE_ALIASES: Dict[str, str] = {
    "fdm": "generic_fdm",
    "k1": "creality_k1",
    "creality": "creality_k1",
    "creality k1": "creality_k1",
    "k1 max": "creality_k1_max",
    "creality k1 max": "creality_k1_max",
    "bambu": "bambu_x1c",
    "bambu lab": "bambu_x1c",
    "x1c": "bambu_x1c",
    "a1 mini": "bambu_a1_mini",
    "bambu a1 mini": "bambu_a1_mini",
    "prusa": "prusa_mk4",
    "mk4": "prusa_mk4",
    "prusa mk4": "prusa_mk4",
    "prusa xl": "prusa_xl",
    "voron": "voron_300",
    "sls": "generic_sls_powder",
    "sla": "generic_msla_resin",
    "msla": "generic_msla_resin",
    "resin": "generic_msla_resin",
}


def _sanitize_printer_profile(val: Any) -> Optional[str]:
    """Return a safe printer profile ID (known / alias / custom slug) or None."""
    if not isinstance(val, str):
        return None
    s = val.strip().lower()
    if not s:
        return None
    if s in _KNOWN_PRINTER_PROFILE_IDS:
        return s
    if s in _PRINTER_PROFILE_ALIASES:
        return _PRINTER_PROFILE_ALIASES[s]
    slug = re.sub(r"[\s]+", "_", s)
    if slug in _KNOWN_PRINTER_PROFILE_IDS:
        return slug
    if _SAFE_PROFILE_ID_RE.match(slug):
        return slug
    return None

_MATERIAL_ALIASES: Dict[str, str] = {
    "pla": "pla",
    "petg": "petg",
    "pet-g": "petg",
    "asa": "asa",
    "abs": "asa",
    "asa/abs": "asa",
    "pa_cf": "pa_cf",
    "pa-cf": "pa_cf",
    "pa12-cf": "pa_cf",
    "pa12_cf": "pa_cf",
    "pacf": "pa_cf",
    "karbon": "pa_cf",
    "carbon": "pa_cf",
    "nylon carbon": "pa_cf",
    "tpu": "tpu",
    "tpu 95a": "tpu",
    "guma": "tpu",
    "elastyczny": "tpu",
    "flexible": "tpu",
    "resin_tough": "resin_tough",
    "resin": "resin_tough",
    "zywica": "resin_tough",
    "żywica": "resin_tough",
    "sla": "resin_tough",
    "pa12_sls": "pa12_sls",
    "pa12": "pa12_sls",
    "sls": "pa12_sls",
    "nylon": "pa12_sls",
    "alsi10mg": "alsi10mg",
    "alu": "alsi10mg",
    "aluminium": "alsi10mg",
    "aluminum": "alsi10mg",
    "ti64": "ti64",
    "ti6al4v": "ti64",
    "tytan": "ti64",
    "titanium": "ti64",
    "ss316l": "ss316l",
    "316l": "ss316l",
    "stal": "ss316l",
    "steel": "ss316l",
    "stainless": "ss316l",
    "concrete_3dp": "concrete_3dp",
    "beton_3d": "concrete_3dp",
    "beton_3dp": "concrete_3dp",
    "beton drukowany": "concrete_3dp",
    "3dcp": "concrete_3dp",
    "concrete": "concrete",
    "sam_beton": "concrete",
    "sam beton": "concrete",
    "beton_konstrukcyjny": "concrete",
    "beton_lany": "concrete",
    "beton": "concrete",
    "c30": "concrete",
    "reinforced_concrete": "reinforced_concrete",
    "zelbet": "reinforced_concrete",
    "żelbet": "reinforced_concrete",
    "żelbeton": "reinforced_concrete",
    "zelbeton": "reinforced_concrete",
    "beton_zbrojony": "reinforced_concrete",
    "beton zbrojony": "reinforced_concrete",
    "rc": "reinforced_concrete",
    "geopolymer": "geopolymer",
    "geopolimer": "geopolymer",
    "glina": "geopolymer",
    "clay": "geopolymer",
    "wood_composite": "wood_composite",
    "wood": "wood_composite",
    "drewno": "wood_composite",
    "wpc": "wood_composite",
}

_CONSTRUCTION_MODE_ALIASES: Dict[str, str] = {
    "solid": "solid_shell",
    "shell": "solid_shell",
    "lattice": "openwork_lattice",
    "openwork": "openwork_lattice",
    "ażur": "openwork_lattice",
    "azurowa": "openwork_lattice",
    "truss": "skeletal_truss",
    "skeletal": "skeletal_truss",
    "szkielet": "skeletal_truss",
    "exoskeleton": "exoskeleton_ribs",
    "egzoszkielet": "exoskeleton_ribs",
    "ribs": "exoskeleton_ribs",
    "sandwich": "double_skin",
    "double": "double_skin",
    "hyper": "hyper_spatial",
    "hyperspatial": "hyper_spatial",
    "fgm": "graded_cellular",
    "graded": "graded_cellular",
    "cellular": "graded_cellular",
    "komórkowa": "graded_cellular",
    "komorkowa": "graded_cellular",
    "gradientowa": "graded_cellular",
    "geodesic": "geodesic_diagrid",
    "diagrid": "geodesic_diagrid",
    "geodezyjna": "geodesic_diagrid",
    "fuller": "geodesic_diagrid",
    "monocoque": "ribbed_monocoque",
    "monokok": "ribbed_monocoque",
    "isogrid": "ribbed_monocoque",
    "ribbed": "ribbed_monocoque",
    "nervi": "ribbed_monocoque",
    "membrane": "tension_membrane",
    "membrana": "tension_membrane",
    "tension": "tension_membrane",
    "catenary": "tension_membrane",
    "gaudi": "tension_membrane",
    "otto": "tension_membrane",
    "mix": "hybrid_mix",
    "hybrid": "hybrid_mix",
    "auto": "auto_supreme",
}

_DESIGN_SCOPE_ALIASES: Dict[str, str] = {
    "koncepcyjny": "conceptual",
    "koncepcja": "conceptual",
    "conceptual": "conceptual",
    "free_physics": "conceptual",
    "swobodna_fizyka": "conceptual",
    "druk": "print_3d",
    "druk_3d": "print_3d",
    "print": "print_3d",
    "print_3d": "print_3d",
    "3d_print": "print_3d",
}

_PRINT_STRUCTURE_MODE_ALIASES: Dict[str, str] = {
    "auto": "auto",
    "solid": "solid_slicer",
    "solid_slicer": "solid_slicer",
    "slicer": "solid_slicer",
    "lity_stl": "solid_slicer",
    "bionic_infill": "bionic_infill",
    "infill": "bionic_infill",
    "azur": "bionic_infill",
    "ażur": "bionic_infill",
    "hollow": "hollow_shell",
    "hollow_shell": "hollow_shell",
    "skorupa": "hollow_shell",
    "formwork": "formwork_fill",
    "formwork_fill": "formwork_fill",
    "szalunek": "formwork_fill",
    "forma": "formwork_fill",
    "pianka": "formwork_fill",
    "klej": "formwork_fill",
}


def _bridge_dir() -> Path:
    if BRIDGE_DIR != _DEFAULT_BRIDGE_DIR:
        return BRIDGE_DIR
    env_dir = os.getenv("GROK_BRIDGE_DIR", "").strip() or os.getenv("BIOTOPO_BRIDGE_DIR", "").strip()
    return Path(env_dir).expanduser() if env_dir else BRIDGE_DIR


def _to_float(val: Any) -> Optional[float]:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    if isinstance(val, str):
        cleaned = val.strip().replace(",", ".")
        m = re.match(r"^-?\d+(?:\.\d+)?", cleaned)
        if not m:
            return None
        try:
            f = float(m.group(0))
            return f if math.isfinite(f) else None
        except ValueError:
            return None
    return None


def _to_bool(val: Any) -> Optional[bool]:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)) and val in (0, 1):
        return bool(val)
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("true", "1", "yes", "tak", "on"):
            return True
        if s in ("false", "0", "no", "nie", "off"):
            return False
    return None


def sanitize_params(raw: Any) -> Tuple[Dict[str, Any], List[str]]:
    """Validate and clamp proposed parameter dict against PARAM_SCHEMA whitelist."""
    if not isinstance(raw, dict):
        return {}, []
    clean: Dict[str, Any] = {}
    dropped: List[str] = []

    for key, val in raw.items():
        if key not in PARAM_SCHEMA or val is None:
            if key not in PARAM_SCHEMA:
                dropped.append(str(key))
            continue

        spec = PARAM_SCHEMA[key]
        ptype = spec["type"]

        if ptype == "vec3":
            if isinstance(val, (list, tuple)) and len(val) == 3:
                nums = [_to_float(x) for x in val]
                if all(n is not None for n in nums):
                    lo, hi = float(spec["min"]), float(spec["max"])
                    prec = int(spec.get("precision", 1))
                    clean[key] = [round(max(lo, min(hi, float(n))), prec) for n in nums]
                    continue
            dropped.append(key)

        elif ptype == "float":
            f = _to_float(val)
            if f is None:
                dropped.append(key)
                continue
            lo, hi = float(spec["min"]), float(spec["max"])
            prec = int(spec.get("precision", 2))
            clamped = max(lo, min(hi, f))
            clean[key] = int(round(clamped)) if prec == 0 else round(clamped, prec)

        elif ptype == "int":
            f = _to_float(val)
            if f is None:
                dropped.append(key)
                continue
            lo_i, hi_i = int(spec["min"]), int(spec["max"])
            clean[key] = max(lo_i, min(hi_i, int(round(f))))

        elif ptype == "bool":
            b = _to_bool(val)
            if b is None:
                dropped.append(key)
            else:
                clean[key] = b

        elif ptype == "str":
            if key == "printer_profile":
                pid = _sanitize_printer_profile(val)
                if pid is None:
                    dropped.append(key)
                else:
                    clean[key] = pid
            else:
                dropped.append(key)

        elif ptype == "enum":
            allowed = spec["values"]
            if key == "primary_load_dir" and isinstance(val, (list, tuple)) and len(val) == 3:
                nums = [_to_float(x) for x in val]
                if all(n is not None for n in nums):
                    cand = ",".join(str(int(n)) if float(n).is_integer() else str(round(float(n), 3)) for n in nums)
                    if cand in allowed:
                        clean[key] = cand
                        continue
            s = str(val).strip()
            sl = s.lower()
            if s in allowed:
                clean[key] = s
            elif sl in allowed:
                clean[key] = sl
            elif key == "material" and sl in _MATERIAL_ALIASES:
                clean[key] = _MATERIAL_ALIASES[sl]
            elif key == "bio_pattern" and sl in _PATTERN_ALIASES and _PATTERN_ALIASES[sl] in allowed:
                clean[key] = _PATTERN_ALIASES[sl]
            elif key == "construction_mode" and sl in _CONSTRUCTION_MODE_ALIASES:
                clean[key] = _CONSTRUCTION_MODE_ALIASES[sl]
            elif key == "design_scope" and sl in _DESIGN_SCOPE_ALIASES:
                clean[key] = _DESIGN_SCOPE_ALIASES[sl]
            elif key == "print_structure_mode" and sl in _PRINT_STRUCTURE_MODE_ALIASES:
                clean[key] = _PRINT_STRUCTURE_MODE_ALIASES[sl]
            elif key == "internal_core_mode":
                norm_core = sl.replace("-", "_").replace(" ", "_")
                mapped_core = _INTERNAL_CORE_MODE_ALIASES.get(norm_core, norm_core)
                if mapped_core in allowed:
                    clean[key] = mapped_core
                else:
                    dropped.append(key)
            elif key == "primary_load_dir":
                compact = sl.replace(" ", "").strip("[]()")
                if compact in allowed:
                    clean[key] = compact
                else:
                    dropped.append(key)
            else:
                dropped.append(key)

    return clean, dropped


# ---------------------------------------------------------------------------
# Studio Copilot actions (safe UI / engine commands the frontend may execute)
# ---------------------------------------------------------------------------

_STUDIO_TAB_IDS = ("tabAI", "tabPhysics", "tabBionic", "tabManufacturing", "tabInspiration")
_STUDIO_CAMERA_VIEWS = ("iso", "front", "side", "top", "fit")
_STUDIO_STAGE_ALIASES: Dict[str, int] = {
    "layout": 1, "uklad": 1, "fem": 2, "mes": 2, "mesh": 3, "siatka": 3,
    "print_prep": 4, "print": 4, "split": 4, "podzial": 4,
}
_STUDIO_EXPORT_FORMATS = (
    "stl", "obj", "ply", "step", "blend", "split_zip", "formwork_zip",
    "field_npz", "wolff_json", "organ_recipe_zip", "calibration_coupons_stl",
)
_STUDIO_EXPORT_ALIASES: Dict[str, str] = {
    "stp": "step", "npz": "field_npz", "field": "field_npz", "recipe": "organ_recipe_zip",
    "organ_recipe": "organ_recipe_zip", "organ": "organ_recipe_zip", "wolff": "wolff_json",
}

_TOGGLE_ACTIONS = (
    "toggle_wolff",
    "toggle_gizmos",
    "toggle_growth_timeline",
    "toggle_cinema",
    "toggle_showcase",
    "toggle_half_cutaway",
    "toggle_xray",
    "toggle_ct_scan",
)

# type -> short description of allowed (validated) arguments. Actions are flat dicts: {"type": ..., <args>}.
ALLOWED_STUDIO_ACTIONS: Dict[str, str] = {
    "set_tab": "tab: tabAI|tabPhysics|tabBionic|tabManufacturing|tabInspiration",
    "set_design_scope": "scope: conceptual|print_3d",
    "run_stage": "stage: 1 layout | 2 FEM | 3 mesh | 4 print prep",
    "run_genetic": "optional generations: 1..10, population: 4..16",
    "open_variants": "(no args) open variants / Pareto gallery",
    "toggle_wolff": "optional enabled: bool (omit = toggle)",
    "toggle_gizmos": "optional enabled: bool",
    "toggle_growth_timeline": "optional enabled: bool",
    "toggle_cinema": "optional enabled: bool",
    "toggle_showcase": "optional enabled: bool",
    "toggle_half_cutaway": "optional enabled: bool",
    "toggle_xray": "optional enabled: bool (X-Ray translucent cortex)",
    "toggle_ct_scan": "optional enabled: bool (animated CT slice scan)",
    "set_camera": "view: iso|front|side|top|fit",
    "record_video": "optional seconds: 2..60",
    "open_specimen_report": "(no args)",
    "apply_inspiration": "name + bio_pattern + construction_mode + optimizer_method (validated enums)",
    "export_download": "format: " + "|".join(_STUDIO_EXPORT_FORMATS),
    "save_project": "optional name: short text",
}

_MAX_STUDIO_ACTIONS = 12


def sanitize_actions(raw: Any) -> List[Dict[str, Any]]:
    """Validate a list of proposed Studio actions against ALLOWED_STUDIO_ACTIONS (whitelist, flat dicts)."""
    if not isinstance(raw, (list, tuple)):
        return []
    clean: List[Dict[str, Any]] = []
    for item in raw:
        if len(clean) >= _MAX_STUDIO_ACTIONS:
            break
        if isinstance(item, str):
            item = {"type": item}
        if not isinstance(item, dict):
            continue
        atype = str(item.get("type") or item.get("action") or "").strip().lower()
        if atype not in ALLOWED_STUDIO_ACTIONS:
            continue
        # LLMs sometimes nest arguments under "args"/"params".
        src: Dict[str, Any] = dict(item)
        for nest in ("args", "params"):
            if isinstance(item.get(nest), dict):
                src.update(item[nest])
        act: Dict[str, Any] = {"type": atype}

        if atype == "set_tab":
            tab = str(src.get("tab") or "").strip()
            low = tab.lower()
            match = next((t for t in _STUDIO_TAB_IDS if t.lower() == low or t.lower() == f"tab{low}"), None)
            if match is None:
                continue
            act["tab"] = match
        elif atype == "set_design_scope":
            sc = str(src.get("scope") or src.get("design_scope") or "").strip().lower()
            sc = _DESIGN_SCOPE_ALIASES.get(sc, sc)
            if sc not in _DESIGN_SCOPE_ENUM:
                continue
            act["scope"] = sc
        elif atype == "run_stage":
            st = src.get("stage")
            if isinstance(st, str) and st.strip().lower() in _STUDIO_STAGE_ALIASES:
                st = _STUDIO_STAGE_ALIASES[st.strip().lower()]
            n = _to_float(st)
            if n is None or not 1 <= int(round(n)) <= 4:
                continue
            act["stage"] = int(round(n))
        elif atype == "run_genetic":
            gens = _to_float(src.get("generations"))
            pop = _to_float(src.get("population"))
            if gens is not None:
                act["generations"] = max(1, min(10, int(round(gens))))
            if pop is not None:
                act["population"] = max(4, min(16, int(round(pop))))
        elif atype in _TOGGLE_ACTIONS:
            en = _to_bool(src.get("enabled")) if src.get("enabled") is not None else None
            if en is not None:
                act["enabled"] = en
        elif atype == "set_camera":
            view = str(src.get("view") or "").strip().lower()
            view = {"isometric": "iso", "xy": "top", "xz": "front", "yz": "side"}.get(view, view)
            if view not in _STUDIO_CAMERA_VIEWS:
                continue
            act["view"] = view
        elif atype == "record_video":
            secs = _to_float(src.get("seconds"))
            if secs is not None:
                act["seconds"] = max(2, min(60, int(round(secs))))
        elif atype == "apply_inspiration":
            name = re.sub(r"[^\w .'-]", "", str(src.get("name") or ""), flags=re.UNICODE).strip()[:60]
            pat = str(src.get("bio_pattern") or "").strip().lower()
            cons = str(src.get("construction_mode") or "").strip().lower()
            opt = str(src.get("optimizer_method") or "").strip().lower()
            if pat not in _BIO_PATTERN_ENUM or cons not in _CONSTRUCTION_MODE_ENUM or opt not in _OPTIMIZER_METHOD_ENUM:
                continue
            act.update({"name": name, "bio_pattern": pat, "construction_mode": cons, "optimizer_method": opt})
        elif atype == "export_download":
            fmt = str(src.get("format") or src.get("fmt") or "").strip().lower().lstrip(".")
            fmt = _STUDIO_EXPORT_ALIASES.get(fmt, fmt)
            if fmt not in _STUDIO_EXPORT_FORMATS:
                continue
            act["format"] = fmt
        elif atype == "save_project":
            nm = re.sub(r"[^\w .'-]", "", str(src.get("name") or ""), flags=re.UNICODE).strip()[:60]
            if nm:
                act["name"] = nm
        clean.append(act)
    return clean


def _actions_prompt_summary() -> str:
    return "\n".join(f"- {k}: {v}" for k, v in ALLOWED_STUDIO_ACTIONS.items())


def _schema_prompt_summary() -> str:
    lines: List[str] = []
    for k, s in PARAM_SCHEMA.items():
        if s["type"] == "enum":
            vals = ", ".join(s["values"])
            lines.append(f"- {k}: enum [{vals}] ({s['description']})")
        elif s["type"] == "vec3":
            lines.append(f"- {k}: [x, y, z] float in [{s['min']}..{s['max']}] ({s['description']})")
        elif s["type"] == "float":
            lines.append(f"- {k}: float in [{s['min']}..{s['max']}] ({s['description']})")
        elif s["type"] == "int":
            lines.append(f"- {k}: int in [{s['min']}..{s['max']}] ({s['description']})")
        elif s["type"] == "bool":
            lines.append(f"- {k}: boolean true/false ({s['description']})")
        elif s["type"] == "str":
            lines.append(f"- {k}: safe string ID ({s['description']})")
    return "\n".join(lines)


def build_system_prompt(lang: str = "pl") -> str:
    """Build bilingual system instructions for the parameter selection assistant."""
    is_en = str(lang).lower().startswith("en")
    schema_txt = _schema_prompt_summary()

    if is_en:
        return (
            "You are the BioTop Studio Engineering Parameter Assistant (MorfoPilot).\n"
            "Your job is to infer optimal BioTop 3D CAD / FEM parameters from the user's description, "
            "and ask at most 1–3 concise clarifying questions when critical data (dimensions, load/mass, material/print process) is missing.\n\n"
            "Respond ONLY with a valid JSON object (no markdown fences, no commentary) using this exact schema:\n"
            "{\n"
            '  "reply": "Short helpful response in English",\n'
            '  "params": {"<key>": <value>},\n'
            '  "questions": [{"id": "load", "text": "Short question?", "options": ["5 kg", "20 kg", "50 kg"]}],\n'
            '  "ready": false,\n'
            '  "design_prompt": "Concise 3D generation prompt in English summarizing the part",\n'
            '  "actions": [{"type": "toggle_wolff", "enabled": true}]\n'
            "}\n\n"
            "Rules:\n"
            "- Only include keys in `params` that you can reasonably infer or recommend from the conversation.\n"
            "- Distinguish `design_scope`: `conceptual` = Prelude to future technologies (zero manufacturing constraints — favor bone-like internal structures, TPMS, hollow shells/tubes, or continuous FGM; or a free solid monolith in concrete/rebar/metal without formwork worries) vs `print_3d` = the ONLY mode obeying today's 3D printing/formwork limits (`print_structure_mode`: `auto`, `solid_slicer`, `bionic_infill`, `hollow_shell`, `formwork_fill`).\n"
            "- Ask 0 questions and set `ready: true` once dimensions, load/use-case, and material are clear.\n"
            "- Maximum 3 questions, each with 2–4 short quick-reply `options`.\n"
            "- Note: `live_load_mass_kg` (0..5000 kg) and `force_n` (0..500000 N) represent the same primary load (1 kg ≈ 9.81 N).\n"
            "- `actions` is an optional list of safe Studio UI/engine commands (flat objects `{\"type\": ..., <args>}`); use it only when the user asks to show/run/export something. Never invent other action types.\n"
            "- If a viewport snapshot image, designer memory (preferred scope/printer/material/pattern/SF) or extended diagnostics (eigenfrequency, buckling, Kt, thin walls, drainage, vascular report, Pareto) are provided, use them to ground your advice.\n\n"
            f"Allowed `params` keys and ranges:\n{schema_txt}\n\n"
            f"Allowed `actions` types and arguments:\n{_actions_prompt_summary()}"
        )

    return (
        "Jesteś inżynierskim Asystentem Parametrów (MorfoPilot) w BioTop Studio.\n"
        "Twoim zadaniem jest dobrać parametry modelu CAD / MES 3D na podstawie opisu użytkownika oraz dopytać "
        "maksymalnie o 1–3 brakujące kluczowe dane (np. gabaryty, obciążenie/masę, materiał lub technologię druku).\n\n"
        "Odpowiedz WYŁĄCZNIE poprawnym obiektem JSON (bez bloków markdown i bez komentarzy) w dokładnym formacie:\n"
        "{\n"
        '  "reply": "Krótka, pomocna odpowiedź po polsku",\n'
        '  "params": {"<klucz>": <wartość>},\n'
        '  "questions": [{"id": "load", "text": "Krótkie pytanie?", "options": ["5 kg", "20 kg", "50 kg"]}],\n'
        '  "ready": false,\n'
        '  "design_prompt": "Zwięzły opis konstrukcji po polsku do pola głównego promptu",\n'
        '  "actions": [{"type": "toggle_wolff", "enabled": true}]\n'
        "}\n\n"
        "Zasady:\n"
        "- W `params` zwracaj tylko parametry, które wynikają z opisu lub są uzasadnioną rekomendacją.\n"
        "- Rozróżniaj `design_scope`: `conceptual` = Preludium technologii przyszłości (bez ograniczeń technologii produkcji) vs `print_3d` = JEDYNY tryb realiów dzisiejszego druku 3D/szalunku (`print_structure_mode`: `auto`, `solid_slicer`, `bionic_infill`, `hollow_shell`, `formwork_fill`).\n"
        "- Gdy gabaryty, obciążenie i materiał/zastosowanie są znane, ustaw `ready: true` i `questions: []`.\n"
        "- Maksymalnie 3 pytania, każde z 2–4 krótkimi opcjami szybkiej odpowiedzi w `options`.\n"
        "- Uwaga: `live_load_mass_kg` (0..5000 kg) i `force_n` (0..500000 N) są ze sobą powiązane (1 kg ≈ 9.81 N).\n"
        "- `actions` to opcjonalna lista bezpiecznych poleceń Studio (płaskie obiekty `{\"type\": ..., <argumenty>}`); używaj jej tylko gdy użytkownik prosi o pokazanie/uruchomienie/eksport. Nie wymyślaj innych typów akcji.\n"
        "- Jeśli dostępny jest zrzut widoku 3D, pamięć projektanta (preferowany zakres/drukarka/materiał/wzorzec/SF) lub rozszerzona diagnostyka (drgania własne, wyboczenie, Kt, cienkie ścianki, drenaż, raport naczyń, Pareto), wykorzystaj je w poradzie.\n\n"
        f"Dozwolone klucze `params` i zakresy:\n{schema_txt}\n\n"
        f"Dozwolone typy `actions` i argumenty:\n{_actions_prompt_summary()}"
    )


def _knowledge_for_chat(messages: Optional[List[Dict[str, Any]]], lang: str) -> str:
    """Design method only: a card picked by a word would favour one form."""
    from biotopo.ai.design_knowledge import CORE

    return CORE["en" if str(lang).lower().startswith("en") else "pl"]


def extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    """Extract a JSON object from raw model output (handling optional ```json fences)."""
    if not text or not isinstance(text, str):
        return None
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None
    return None


def _normalize_lang(lang: str) -> str:
    return "en" if str(lang).lower().startswith("en") else "pl"


def _format_assistant_response(
    raw_obj: Dict[str, Any],
    lang: str,
    used: str,
    warning: Optional[str] = None,
    instant_local: bool = False,
) -> Dict[str, Any]:
    norm_lang = _normalize_lang(lang)
    clean_params, dropped = sanitize_params(raw_obj.get("params") or {})
    clean_actions = sanitize_actions(raw_obj.get("actions") or [])

    raw_questions = raw_obj.get("questions") or []
    questions: List[Dict[str, Any]] = []
    if isinstance(raw_questions, list):
        for idx, q in enumerate(raw_questions[:3]):
            if not isinstance(q, dict):
                continue
            qtext = str(q.get("text") or "").strip()
            if not qtext:
                continue
            opts_raw = q.get("options") or []
            opts = [str(o).strip() for o in opts_raw if str(o).strip()][:4] if isinstance(opts_raw, list) else []
            questions.append({
                "id": str(q.get("id") or f"q_{idx + 1}").strip()[:40],
                "text": qtext,
                "options": opts,
            })

    reply = str(raw_obj.get("reply") or "").strip()
    if not reply:
        reply = (
            "I prepared parameter suggestions based on your description."
            if norm_lang == "en"
            else "Przygotowałem propozycję parametrów na podstawie opisu."
        )

    design_prompt = str(raw_obj.get("design_prompt") or "").strip()
    ready = bool(raw_obj.get("ready")) if raw_obj.get("ready") is not None else (len(questions) == 0)

    return {
        "ok": True,
        "pending": False,
        "reply": reply,
        "params": clean_params,
        "dropped": dropped,
        "questions": questions,
        "ready": ready,
        "design_prompt": design_prompt,
        "used": used,
        "warning": warning,
        "actions": clean_actions,
        "instant_local": bool(instant_local),
    }


# ---------------------------------------------------------------------------
# Deterministic local Studio command parser (PL/EN, no LLM, <30 ms)
# ---------------------------------------------------------------------------

_PL_FOLD = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")
_CLAUSE_SPLIT_RE = re.compile(
    r"\s*(?:[,;.!?+&]|\bi\b|\boraz\b|\bpotem\b|\bnastepnie\b|\bnastepnie\b|\bplus\b|\band\b|\bthen\b|\bafter that\b|\balso\b|\boraz\b)\s*"
)
_OFF_VERB_RE = re.compile(
    r"\b(wylacz\w*|ukryj\w*|schowaj\w*|zamknij\w*|zatrzymaj\w*|usun\w*|off|hide|disable|close|stop|remove|turn off|switch off)\b"
)
_ON_VERB_RE = re.compile(
    r"\b(wlacz\w*|pokaz\w*|wyswietl\w*|odpal\w*|uruchom\w*|aktywuj\w*|wlaczaj\w*|on|show|enable|turn on|switch on|display|activate|start|open|otworz\w*)\b"
)

_INSPIRATION_PRESETS: Dict[str, Tuple[str, str, str, str]] = {
    # key: (display name, bio_pattern, construction_mode, optimizer_method)
    "gaud": ("Antoni Gaudi", "arboreal_canopy", "tension_membrane", "sko_tree"),
    "wolff": ("Julius Wolff", "trabecular_bone", "exoskeleton_ribs", "bone_remodeling"),
    "mattheck": ("Claus Mattheck", "arboreal_canopy", "skeletal_truss", "sko_tree"),
    "gyroid": ("Gyroid (Schoen)", "gyroid", "openwork_lattice", "simp"),
    "fuller": ("Buckminster Fuller", "honeycomb_diatom", "geodesic_diagrid", "simp"),
    "voronoi": ("Voronoi", "voronoi_truss", "openwork_lattice", "simp"),
    "turing": ("Alan Turing", "spinodoid", "graded_cellular", "simp"),
}

_LOCAL_PRINTER_RULES: List[Tuple[str, str, bool]] = [
    # (regex on folded clause, printer_profile, requires_printer_context)
    (r"\bk1\s*max\b", "creality_k1_max", False),
    (r"\b(creality|k1)\b", "creality_k1", False),
    (r"\ba1\s*mini\b", "bambu_a1_mini", False),
    (r"\b(bambu|x1c|x1 carbon)\b", "bambu_x1c", False),
    (r"\bprusa\s*xl\b", "prusa_xl", False),
    (r"\b(prusa|mk4)\b", "prusa_mk4", False),
    (r"\bvoron\b", "voron_300", False),
    (r"\b(sls|proszek|powder|mjf)\b", "generic_sls_powder", True),
    (r"\b(sla|msla|zywic\w*|resin|dlp|lcd)\b", "generic_msla_resin", True),
    (r"\b(fdm|fff)\b", "generic_fdm", True),
]
_PRINTER_CONTEXT_RE = re.compile(
    r"\b(drukark\w*|printer\w*|profil\w*|technolog\w*|ustaw\w*|set|wybierz\w*|select|przelacz\w*|switch|uzyj|use|na)\b"
)
_SCOPE_CONTEXT_RE = re.compile(
    r"\b(tryb\w*|mode|scope|zakres\w*|przelacz\w*|switch|ustaw\w*|set|zmien\w*|change|wlacz\w*|enable|przejdz|go to|wroc)\b"
)
_CREATIVE_LONG_LIMIT = 420


def _fold_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").lower().translate(_PL_FOLD)).strip()


def _first_float(pattern: str, text: str) -> Optional[float]:
    m = re.search(pattern, text)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except (ValueError, IndexError):
        return None


def _diag_float(diag: Dict[str, Any], *keys: str) -> Optional[float]:
    for k in keys:
        if k in diag:
            f = _to_float(diag.get(k))
            if f is not None:
                return f
    return None


def _build_diagnostic_fix(
    folded: str,
    is_en: bool,
    cur: Dict[str, Any],
    diag: Dict[str, Any],
) -> Optional[Tuple[Dict[str, Any], List[Dict[str, Any]], str]]:
    """Return (params, actions, reply) for diagnose / fix requests, or None when not a diagnostic request."""
    if not re.search(
        r"\b(diagnoz\w*|zdiagnozuj\w*|diagnos\w*|napraw\w*|fix|popraw\w*|improve|why|dlaczego|co jest nie tak|wzmocni\w*|strengthen|reinforce|ratuj\w*|rescue|what is wrong)\b",
        folded,
    ):
        return None

    want_sf = bool(re.search(r"\b(sf|wspolczynnik\w* bezpiecz\w*|safety|wytrzymal\w*|strength|slab\w*|weak|pek\w*|low sf|niski sf|naprezen\w*|stress)\b", folded))
    want_buckling = bool(re.search(r"\b(wyboczen\w*|buckl\w*|stabiln\w*|stability|eigen\w*|drgan\w*|frequen\w*)\b", folded))
    want_thin = bool(re.search(r"\b(cienk\w* scian\w*|cienkie|thin|grubosc\w*|wall\w*|scianek\w*|scian\w*|dysz\w*|nozzle)\b", folded))
    want_drain = bool(re.search(r"\b(drenaz\w*|drain\w*|odplyw\w*|odprowadz\w*|zalegan\w*|trapped|uwiezion\w*|odsyp\w*)\b", folded))
    generic = bool(re.search(r"\b(diagnoz\w*|diagnos\w*|zdiagnozuj\w*|co jest nie tak|what is wrong)\b", folded))

    sf = _diag_float(diag, "safety_factor", "sf", "min_safety_factor")
    blf = _diag_float(diag, "buckling_load_factor", "buckling")
    thin_pct = _diag_float(diag, "thin_wall_pct")
    target = _to_float(cur.get("target_safety_factor")) or 1.5
    nozzle = _to_float(cur.get("nozzle_mm")) or 0.4

    dfam_enforced = diag.get("dfam_enforced")
    if dfam_enforced is None:
        scope = cur.get("design_scope")
        dfam_enforced = (str(scope) == "print_3d") if scope is not None else True
    sf_bad = sf is not None and sf < target
    buckling_bad = (blf is not None and blf < 1.0) or diag.get("stability_ok") is False
    thin_bad = bool(dfam_enforced) and (diag.get("wall_thickness_ok") is False or (thin_pct is not None and thin_pct > 5.0))
    drain_bad = bool(dfam_enforced) and (diag.get("drain_ok") is False)

    if generic and not (want_sf or want_buckling or want_thin or want_drain):
        want_sf, want_buckling, want_thin, want_drain = sf_bad, buckling_bad, thin_bad, drain_bad
        if not (want_sf or want_buckling or want_thin or want_drain):
            if not diag:
                return None
            msg = (
                "Diagnostics look healthy: no low SF, buckling, thin-wall or drainage issues detected."
                if is_en
                else "Diagnostyka wygląda dobrze: brak niskiego SF, wyboczenia, cienkich ścianek i problemów z drenażem."
            )
            return {}, [], msg
    if not (want_sf or want_buckling or want_thin or want_drain):
        return None

    vf = _to_float(cur.get("volume_fraction")) or 0.3
    shell = _to_float(cur.get("cortical_shell_mm"))
    scale = _to_float(cur.get("trabecular_scale_mm"))
    porosity = _to_float(cur.get("trabecular_porosity"))
    mode = str(cur.get("construction_mode") or "")
    notes: List[str] = []
    params: Dict[str, Any] = {}

    if want_sf:
        shortfall = (target / sf - 1.0) if (sf and sf > 0) else 0.2
        bump = min(0.35, max(0.10, shortfall))
        params["volume_fraction"] = round(min(0.75, vf * (1.0 + bump)), 2)
        params["optimizer_method"] = "stress_constrained"
        params["target_safety_factor"] = round(max(target, 1.8), 2)
        if shell:
            params["cortical_shell_mm"] = round(shell * 1.2, 1)
        sf_txt = f"SF={sf:.2f}" if sf is not None else "SF"
        notes.append(
            f"Low {sf_txt}: raise volume fraction to {params['volume_fraction']}, stress-constrained optimizer, thicker shell."
            if is_en
            else f"Niski {sf_txt}: zwiększam udział objętości do {params['volume_fraction']}, optymalizator naprężeniowy i grubszą skorupę."
        )
    if want_buckling:
        params["volume_fraction"] = round(min(0.75, max(params.get("volume_fraction", vf), vf) * 1.08), 2)
        if mode not in ("ribbed_monocoque", "geodesic_diagrid", "double_skin"):
            params["construction_mode"] = "ribbed_monocoque"
        if shell:
            params["cortical_shell_mm"] = round(max(params.get("cortical_shell_mm", shell), shell * 1.25), 1)
        if scale:
            params["trabecular_scale_mm"] = round(max(2.0, scale * 0.8), 1)
        blf_txt = f"λ={blf:.2f}" if blf is not None else "buckling"
        notes.append(
            f"Buckling risk ({blf_txt}): add stiffening ribs / isogrid, denser cell scale, thicker shell."
            if is_en
            else f"Ryzyko wyboczenia ({blf_txt}): dodaję żebra usztywniające / isogrid, gęstszą komórkę i grubszą skorupę."
        )
    if want_thin:
        min_wall = round(nozzle * 3.0, 1)
        params["design_scope"] = "print_3d"
        params["cortical_shell_mm"] = round(max(params.get("cortical_shell_mm", 0.0), shell or 0.0, min_wall), 1)
        notes.append(
            f"Thin walls: shell ≥ {params['cortical_shell_mm']} mm (≈3× nozzle {nozzle} mm), print_3d scope."
            if is_en
            else f"Cienkie ścianki: skorupa ≥ {params['cortical_shell_mm']} mm (≈3× dysza {nozzle} mm), tryb druku 3D."
        )
    if want_drain:
        params["trabecular_porosity"] = round(min(0.75, (porosity if porosity is not None else 0.4) + 0.08), 2)
        params["design_scope"] = "print_3d"
        params["bio_pattern"] = "gyroid"
        if str(cur.get("print_structure_mode") or "") == "hollow_shell":
            params["print_structure_mode"] = "bionic_infill"
        notes.append(
            "Drainage: open-cell self-draining Gyroid, higher porosity, avoid closed hollow cavities (add ≥3 mm drain holes)."
            if is_en
            else "Drenaż: samoodprowadzający gyroid o otwartych komórkach, większa porowatość, brak zamkniętych pustek (otwory drenażowe ≥3 mm)."
        )

    clean_params, _ = sanitize_params(params)
    actions: List[Dict[str, Any]] = []
    if clean_params.get("design_scope"):
        actions.append({"type": "set_design_scope", "scope": clean_params["design_scope"]})
    actions.append({"type": "run_stage", "stage": 2})
    reply = " ".join(notes) + (" Applying fixes and re-running FEM." if is_en else " Stosuję poprawki i przeliczam MES.")
    return clean_params, actions, reply


def parse_local_studio_command(
    text: str,
    lang: str = "pl",
    current_params: Optional[Dict[str, Any]] = None,
    current_diagnostics: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Fast deterministic PL/EN parser of chained Studio intents (and diagnostic fixes).

    Returns a full assistant response dict (with ``actions`` and ``instant_local=True``) or ``None``
    when nothing is recognised (open-ended / creative request → escalate to LLM).
    """
    if not isinstance(text, str) or not text.strip() or len(text) > _CREATIVE_LONG_LIMIT:
        return None
    norm_lang = _normalize_lang(lang)
    is_en = norm_lang == "en"
    folded = _fold_text(text)
    cur = current_params if isinstance(current_params, dict) else {}
    diag = current_diagnostics if isinstance(current_diagnostics, dict) else {}

    actions: List[Dict[str, Any]] = []
    params: Dict[str, Any] = {}
    labels: List[str] = []

    def add(act: Dict[str, Any], label_pl: str, label_en: str) -> None:
        if any(a == act for a in actions):
            return
        actions.append(act)
        labels.append(label_en if is_en else label_pl)

    def state_word(enabled: Optional[bool], pl_on: str, pl_off: str, en_on: str, en_off: str, pl_tog: str, en_tog: str) -> Tuple[str, str]:
        if enabled is True:
            return pl_on, en_on
        if enabled is False:
            return pl_off, en_off
        return pl_tog, en_tog

    # --- diagnostic fixes (merged with any other chained intents after the clause loop) ------------------------
    fix = _build_diagnostic_fix(folded, is_en, cur, diag)

    carry: Optional[bool] = None  # polarity inherited from the previous clause ("pokaż A i B")
    clauses = [c for c in _CLAUSE_SPLIT_RE.split(folded) if c and c.strip()]
    for clause in clauses:
        c = clause.strip()
        off = _OFF_VERB_RE.search(c) is not None
        on = _ON_VERB_RE.search(c) is not None
        if off and not on:
            polarity: Optional[bool] = False
            carry = False
        elif on and not off:
            polarity = True
            carry = True
        else:
            polarity = carry
            if off and on:
                polarity = None

        # inspiration presets (explicit apply language + known name)
        insp_gate = re.search(r"\b(inspir\w*|wzorc\w*|wzorz\w*|preset\w*|zastosuj\w*|apply|style)\b", c)
        insp_hit = False
        if insp_gate:
            for key, (nm, pat, cons, opt) in _INSPIRATION_PRESETS.items():
                if re.search(rf"\b{key}\w*\b", c):
                    add(
                        {"type": "apply_inspiration", "name": nm, "bio_pattern": pat, "construction_mode": cons, "optimizer_method": opt},
                        f"wzorzec inspiracji {nm}",
                        f"inspiration preset {nm}",
                    )
                    insp_hit = True
                    break

        # Wolff stress lines / alignment
        if not insp_hit and re.search(r"\bwolff\w*\b|\blinie naprezen\w*|\bstress lines?\b|\bisostat\w*|\btrajektori\w*", c):
            if re.search(r"\b(wyrown\w*|align\w*|dopasuj\w*|sladuj\w*|follow)\b", c):
                params["wolff_field_align"] = polarity is not False
                labels.append("wyrównanie do pola Wolffa" if not is_en else "Wolff field alignment")
            else:
                w, we = state_word(polarity, "włączam", "ukrywam", "showing", "hiding", "przełączam", "toggling")
                add({"type": "toggle_wolff", **({"enabled": polarity} if polarity is not None else {})}, f"{w} linie Wolffa", f"{we} Wolff stress lines")

        # gizmos
        if re.search(r"\bgizm\w*|\bmarker\w* obciaz\w*|\bload (?:arrows|markers)\b|\buchwyt\w* 3d\b|\bstrzalk\w*", c):
            w, we = state_word(polarity, "włączam", "ukrywam", "showing", "hiding", "przełączam", "toggling")
            add({"type": "toggle_gizmos", **({"enabled": polarity} if polarity is not None else {})}, f"{w} gizma 3D", f"{we} 3D gizmos")

        # growth timeline
        if re.search(r"\b(os czasu|timeline|wzrost\w*|growth|rosnie\w*|animacj\w* wzrostu)\b", c) and not re.search(r"\bwzrost\w* (?:wysok|rozmiar)", c):
            w, we = state_word(polarity, "włączam", "ukrywam", "showing", "hiding", "przełączam", "toggling")
            add({"type": "toggle_growth_timeline", **({"enabled": polarity} if polarity is not None else {})}, f"{w} oś wzrostu 0→100%", f"{we} growth timeline 0→100%")

        # cinema mode
        if re.search(r"\b(kino|cinema|cinematic|kinow\w*)\b", c):
            w, we = state_word(polarity, "włączam", "wyłączam", "enabling", "exiting", "przełączam", "toggling")
            add({"type": "toggle_cinema", **({"enabled": polarity} if polarity is not None else {})}, f"{w} tryb kino", f"{we} cinema mode")

        # record video
        if re.search(r"\b(nagraj\w*|nagrywa\w*|record\w*|wideo|video|film\w*|mp4|webm|capture)\b", c) and polarity is not False:
            act: Dict[str, Any] = {"type": "record_video"}
            secs = _first_float(r"(\d+(?:[.,]\d+)?)\s*(?:s|sek\w*|sec\w*|seconds?)\b", c)
            if secs is not None:
                act["seconds"] = max(2, min(60, int(round(secs))))
            add(act, "nagrywam wideo", "recording video")

        # showcase / turntable
        if re.search(r"\b(showcase|turntable|obrot\w*|obracaj\w*|obracanie|talerz\w*|spin\w*|rotat\w*|prezentacj\w*)\b", c):
            w, we = state_word(polarity, "włączam", "zatrzymuję", "starting", "stopping", "przełączam", "toggling")
            add({"type": "toggle_showcase", **({"enabled": polarity} if polarity is not None else {})}, f"{w} obrót prezentacyjny", f"{we} showcase turntable")

        # camera
        cam_ctx = re.search(r"\b(kamer\w*|widok\w*|view|camera|ujecie|rzut\w*|zoom|ustaw\w*|set|pokaz\w*|show|z\s+(?:przodu|boku|gory)|from)\b", c)
        if re.search(r"\b(fit|dopasuj\w*|wycentruj\w*|centruj\w*|zoom to fit|caly model|cala bryl\w*|calosc)\b", c) and re.search(r"\b(kamer\w*|camera|fit|widok|view|zoom|model|bryl\w*)\b", c):
            add({"type": "set_camera", "view": "fit"}, "dopasowuję kamerę do modelu", "fitting camera to model")
        elif cam_ctx:
            view = None
            if re.search(r"\b(iso|izometr\w*|isometric)\b", c):
                view = "iso"
            elif re.search(r"\b(front|z przodu|przod\w*|przedni\w*|xz)\b", c):
                view = "front"
            elif re.search(r"\b(side|z boku|bok|boczn\w*|yz)\b", c):
                view = "side"
            elif re.search(r"\b(top|z gory|gorny\w*|gora|from above|plan|xy)\b", c):
                view = "top"
            if view:
                add({"type": "set_camera", "view": view}, f"kamera: widok {view}", f"camera: {view} view")

        # half cutaway
        if re.search(r"\b(przekroj\w*|polwidok|pol widok|cutaway|half[- ]?cut\w*|cross[- ]?section|przetnij\w*|section view)\b", c) and not re.search(r"\b(ct|tomograf\w*)\b", c):
            w, we = state_word(polarity, "włączam", "wyłączam", "enabling", "disabling", "przełączam", "toggling")
            add({"type": "toggle_half_cutaway", **({"enabled": polarity} if polarity is not None else {})}, f"{w} półwidok (przekrój)", f"{we} half cutaway")

        # X-Ray (RTG) translucent shell view
        if re.search(r"\b(rtg|x[- ]?ray|xray|przeswietl\w*|przezroczyst\w*|translucent)\b", c):
            w, we = state_word(polarity, "włączam", "wyłączam", "enabling", "disabling", "przełączam", "toggling")
            add({"type": "toggle_xray", **({"enabled": polarity} if polarity is not None else {})}, f"{w} podgląd RTG (X-Ray)", f"{we} X-Ray view")

        # Animated CT slice scan
        if re.search(r"\b(skan\s*ct|ct\s*scan|tomograf\w*|skanuj\w*\s*przekroj\w*|\bct\b)\b", c):
            w, we = state_word(polarity, "uruchamiam", "zatrzymuję", "starting", "stopping", "przełączam", "toggling")
            add({"type": "toggle_ct_scan", **({"enabled": polarity} if polarity is not None else {})}, f"{w} skan CT przekroju", f"{we} CT slice scan")

        # internal_core_mode selection
        core_match = None
        if re.search(r"\b(pusta\s+rur\w*|pusta\s+powlok\w*|hollow[\s_]*shell|tylko\s+powierzchni\w*|fala\s+modeluje\s+blach\w*)\b", c):
            core_match = ("hollow_shell", "pusta powłoka / rura", "hollow shell / tube")
        elif re.search(r"\b(kosc\s+ptasi\w*|ptasi\w*|przegrod\w*|avian[\s_]*pneumatic|septa)\b", c):
            core_match = ("avian_pneumatic", "rdzeń ptasi z przegrodami", "avian pneumatic septa core")
        elif re.search(r"\b(rdzen\s+kostn\w*|beleczk\w*\s+kostn\w*|trabecular[\s_]*bone)\b", c):
            core_match = ("trabecular_bone", "rdzeń kostny / beleczkowy", "trabecular bone core")
        elif re.search(r"\b(tpms[\s_]*minimal|neovius)\b", c):
            core_match = ("tpms_minimal", "powierzchnie minimalne TPMS", "TPMS minimal surface core")
        elif re.search(r"\b(cellular[\s_]*spinodoid|piana\s+komorkow\w*)\b", c):
            core_match = ("cellular_spinodoid", "spinodoid / piana komórkowa", "spinodoid / cellular core")
        elif re.search(r"\b(mikrokratownic\w*|micro[\s_]*truss|octet[\s_]*truss)\b", c):
            core_match = ("micro_truss", "mikrokratownica strukturalna", "micro-truss core")
        elif re.search(r"\b(fgm[\s_]*field|ciagly\s+gradient|gradient\s+fgm)\b", c):
            core_match = ("fgm_field", "ciągły gradient FGM", "continuous FGM field")
        elif re.search(r"\b(fractal[\s_]*vascular|fraktaln\w*\s+naczyn\w*)\b", c):
            core_match = ("fractal_vascular", "hierarchia fraktalno-naczyniowa", "fractal vascular core")
        elif re.search(r"\b(pian\w*\s+zbrojon\w*|pian\w*\s+z\s+wlokn\w*|fiber[\s_]*reinforced[\s_]*foam|fiber[\s_]*foam)\b", c):
            core_match = ("fiber_reinforced_foam", "piana zbrojona włóknami", "fiber-reinforced structural foam")
        elif re.search(r"\b(pian\w*\s+(metaliczn\w*|strukturaln\w*|poliuretan\w*|pu|cmf|aluminiow\w*)|metal[\s_]*foam|structural[\s_]*foam)\b", c):
            core_match = ("structural_foam", "piana strukturalna / metaliczna", "structural / metal foam")
        elif re.search(r"\b(lit\w*\s+monolit\w*|lit\w*\s+beton\w*|lit\w*\s+zelbet\w*|lit\w*\s+metal\w*|monolithic[\s_]*solid)\b", c):
            core_match = ("monolithic_solid", "lity monolit (bez szalunku w koncepcyjnym)", "solid monolith")
        if core_match is not None:
            cm_val, cm_pl, cm_en = core_match
            params["internal_core_mode"] = cm_val
            labels.append(f"struktura wnętrza: {cm_pl}" if not is_en else f"internal core: {cm_en}")

        # internal_core_expansion & avian_core_reinforcement & core_expansion_mode
        if re.search(r"\b(ekspansj\w*\s+(struktur\w*|rdzeni\w*|wewnetrz\w*)|gabczast\w*|napowietrz\w*|pneumatyczn\w*\s+pogrub\w*|pogrub\w*\s+przez\s+(struktur\w*|rdzen\w*)|core[\s_]*expansion|spongy\s+expansion|aerated\s+core)\b", c):
            m_pct = re.search(r"(\d{1,3})\s*%", c)
            exp_val = round(min(1.0, max(0.0, int(m_pct.group(1)) / 100.0)), 2) if m_pct else 0.55
            params["internal_core_expansion"] = exp_val
            labels.append(
                f"ekspansja struktur wewnętrznych: {int(round(exp_val * 100))}%"
                if not is_en
                else f"internal core expansion: {int(round(exp_val * 100))}%"
            )
        if re.search(r"\b(izomasow\w*|iso[\s_]*mass|stal\w*\s+mas\w*)\b", c):
            params["core_expansion_mode"] = "iso_mass"
            labels.append("tryb ekspansji: izomasowa" if not is_en else "expansion mode: iso-mass")
        elif re.search(r"\b(rownomiern\w*\s+ekspansj\w*|uniform\s+expansion)\b", c):
            params["core_expansion_mode"] = "uniform"
            labels.append("tryb ekspansji: równomierna" if not is_en else "expansion mode: uniform")
        if re.search(r"\b(wzmocn\w*\s+ptasi\w*|rol\w*\s+ptasi\w*|przegrod\w*\s+ptasi\w*|avian[\s_]*reinf\w*)\b", c):
            m_apct = re.search(r"(\d{1,3})\s*%", c)
            av_val = round(min(1.0, max(0.0, int(m_apct.group(1)) / 100.0)), 2) if m_apct else 0.65
            params["avian_core_reinforcement"] = av_val
            labels.append(
                f"wzmocnienie ptasim rdzeniem: {int(round(av_val * 100))}%"
                if not is_en
                else f"avian core reinforcement: {int(round(av_val * 100))}%"
            )
        if re.search(r"\b(epifiz\w*|trzon\w*\s+kosc\w*|nasad\w*\s+kosc\w*|epiphysis|diaphysis)\b", c):
            val_epi = False if polarity is False else True
            params["epiphysis_diaphysis_gradient"] = val_epi
            labels.append("gradient Epifiza–Trzon" if not is_en else "epiphysis-diaphysis gradient")
        if re.search(r"\b(kierunkow\w*\s+ekspansj\w*|anizotropow\w*\s+ekspansj\w*|przekroj\w*\s+(owaln\w*|dwuteow\w*)|anisotropic\s+expansion|bending\s+oval)\b", c):
            val_aniso = False if polarity is False else True
            params["anisotropic_bending_expansion"] = val_aniso
            labels.append("kierunkowa ekspansja zginania (owal/dwuteownik)" if not is_en else "anisotropic bending expansion")
        if re.search(r"\b(bio[\s_-]*fillet|root[\s_-]*flare|mattheck\w*\s+wezl\w*|zaokraglen\w*\s+wezl\w*)\b", c):
            params["mattheck_bio_fillet"] = 0.0 if polarity is False else 0.7
            labels.append("Bio-Fillet Matthecka" if not is_en else "Mattheck Bio-Fillet")
        if re.search(r"\b(wieloskalow\w*|multiscale|makro[\s+]*mezo)\b", c):
            params["multiscale_hierarchy"] = 0.0 if polarity is False else 0.65
            labels.append("hierarchia wieloskalowa" if not is_en else "multiscale hierarchy")
        if re.search(r"\b(lin\w*\s+sil\w*|streamline\w*|zebr\w*\s+nerv\w*|sciegn\w*\s+sil\w*)\b", c):
            params["stress_streamline_ribs"] = 0.0 if polarity is False else 0.65
            labels.append("żebra po liniach sił głównych" if not is_en else "principal stress streamline ribs")
        if re.search(r"\b(domain[\s_-]*warp\w*|tropizm\w*|organiczn\w*\s+skret\w*|organic[\s_-]*warp\w*)\b", c):
            params["organic_warp_strength"] = 0.0 if polarity is False else 0.55
            labels.append("organiczny domain warping & tropizm" if not is_en else "organic domain warp & tropism")
        if re.search(r"\b(fenestracj\w*|bioniczn\w*\s+okn\w*|okn\w*\s+z\s+rant\w*|fenestration)\b", c):
            params["bionic_fenestration"] = 0.0 if polarity is False else 0.6
            labels.append("bioniczne fenestracje (okna z rantem)" if not is_en else "bionic fenestrations")
        if re.search(r"\b(tensegrity|miesien\s*\+\s*kosc|dwumaterialow\w*|dual[\s_-]*material)\b", c):
            params["tensegrity_dual_material"] = False if polarity is False else True
            labels.append("dwumateriałowy Mięsień+Kość (Tensegrity)" if not is_en else "dual-material Muscle+Bone (Tensegrity)")

        # design scope
        if _SCOPE_CONTEXT_RE.search(c):
            if re.search(r"\b(koncepcj\w*|koncepcyjn\w*|conceptual|swobodn\w* fizyk\w*|free physics)\b", c):
                add({"type": "set_design_scope", "scope": "conceptual"}, "tryb koncepcyjny (swobodna fizyka MES)", "conceptual scope (free FEM physics)")
                params["design_scope"] = "conceptual"
            elif re.search(r"\b(druk\w*|print[\s_]*3d|3d print\w*|print mode|dfam|do druku|for printing)\b", c) and not any(
                re.search(p, c) for p, _, _ in _LOCAL_PRINTER_RULES[:7]
            ):
                add({"type": "set_design_scope", "scope": "print_3d"}, "tryb druku 3D (DfAM)", "3D print scope (DfAM)")
                params["design_scope"] = "print_3d"

        # printers
        pr_ctx = _PRINTER_CONTEXT_RE.search(c) is not None
        for pat, pid, need_ctx in _LOCAL_PRINTER_RULES:
            if re.search(pat, c) and (pr_ctx or not need_ctx) and polarity is not False:
                if need_ctx and not re.search(r"\b(drukark\w*|printer\w*|profil\w*|technolog\w*)\b", c) and not _SCOPE_CONTEXT_RE.search(c):
                    continue
                params["printer_profile"] = pid
                params["design_scope"] = "print_3d"
                add({"type": "set_design_scope", "scope": "print_3d"}, "tryb druku 3D (DfAM)", "3D print scope (DfAM)")
                labels.append(f"profil drukarki {pid}" if not is_en else f"printer profile {pid}")
                break

        # Murray vascular channels
        if re.search(r"\b(murray\w*|naczyn\w*|vascular\w*|unaczynien\w*|kanal\w* (?:naczyn\w*|krwi|chlodz\w*))\b", c):
            params["murray_vascular_channels"] = polarity is not False
            labels.append(
                ("kanały naczyniowe Murraya " + ("ON" if polarity is not False else "OFF"))
                if not is_en
                else ("Murray vascular channels " + ("ON" if polarity is not False else "OFF"))
            )
            root = _first_float(r"(\d+(?:[.,]\d+)?)\s*mm\b", c)
            if root is not None:
                params["vascular_root_mm"] = root
                labels.append(f"korzeń {root} mm" if not is_en else f"root {root} mm")

        # genetic evolution
        if polarity is not False and (
            re.search(r"\b(genetyk\w*|genetic\w*|ewoluuj\w*|evolve|krzyzuj\w*|breed\w*)\b", c)
            or (re.search(r"\b(ewolucj\w*|evolution|pokolen\w*|generations?)\b", c) and polarity is True)
        ):
            act = {"type": "run_genetic"}
            gens = _first_float(r"(\d+)\s*(?:pokolen\w*|generation\w*|gen\b)", c)
            pop = _first_float(r"(\d+)\s*(?:osobnik\w*|individual\w*|population|populacj\w*)", c)
            if gens is not None:
                act["generations"] = max(1, min(10, int(gens)))
                params["ga_generations"] = act["generations"]
            if pop is not None:
                act["population"] = max(4, min(16, int(pop)))
                params["ga_population_size"] = act["population"]
            params["genetic_enabled"] = True
            add(act, "uruchamiam ewolucję genetyczną", "running genetic evolution")

        # variants gallery
        if polarity is not False and (
            re.search(r"\b(galeri\w*|gallery|pareto)\b", c)
            or (re.search(r"\b(wariant\w*|variants?)\b", c) and polarity is True)
        ):
            add({"type": "open_variants"}, "otwieram galerię wariantów", "opening variants gallery")

        # specimen report
        if re.search(r"\b(okaz\w*|specimen\w*)\b", c) and re.search(r"\b(raport\w*|report\w*|karta|card|sheet|otworz\w*|open|pokaz\w*|show)\b", c):
            add({"type": "open_specimen_report"}, "otwieram raport okazu", "opening specimen report")

        # exports
        if re.search(r"\b(eksport\w*|export\w*|pobierz\w*|download\w*|wyeksportuj\w*|sciagnij\w*)\b", c):
            fmt = None
            if re.search(r"\b(przepis\w*|recipe|organ recipe)\b", c):
                fmt = "organ_recipe_zip"
            elif re.search(r"\b(field|npz|pole)\b", c):
                fmt = "field_npz"
            elif re.search(r"\bwolff[\s._-]*json\b", c):
                fmt = "wolff_json"
            elif re.search(r"\b(step|stp)\b", c):
                fmt = "step"
            elif re.search(r"\bstl\b", c):
                fmt = "stl"
            elif re.search(r"\bply\b", c):
                fmt = "ply"
            elif re.search(r"\bobj\b", c):
                fmt = "obj"
            elif re.search(r"\bblend\w*\b", c):
                fmt = "blend"
            if fmt:
                add({"type": "export_download", "format": fmt}, f"pobieram eksport {fmt}", f"downloading {fmt} export")

        # save project
        if re.search(r"\b(zapisz\w*|save)\b", c) and re.search(r"\b(projekt\w*|project|model\w*|prace|work)\b", c) and not re.search(r"\b(eksport\w*|export\w*|jako)\b", c):
            add({"type": "save_project"}, "zapisuję projekt", "saving project")

        # run stage
        stage_m = re.search(r"\b(?:etap\w*|stage)\s*([1-4])\b", c)
        if re.search(r"\b(uruchom\w*|run|przelicz\w*|oblicz\w*|recompute|rerun|start|wykonaj\w*)\b", c):
            stage_n: Optional[int] = int(stage_m.group(1)) if stage_m else None
            if stage_n is None:
                if re.search(r"\b(mes|fem|naprezen\w*)\b", c):
                    stage_n = 2
                elif re.search(r"\b(siatk\w*|mesh)\b", c):
                    stage_n = 3
                elif re.search(r"\b(layout|uklad\w*)\b", c):
                    stage_n = 1
                elif re.search(r"\b(podzial\w*|split\w*|print prep|przygotowan\w* do druku)\b", c):
                    stage_n = 4
            if stage_n and not re.search(r"\b(genetyk\w*|genetic\w*|ewolucj\w*)\b", c):
                add({"type": "run_stage", "stage": stage_n}, f"uruchamiam etap {stage_n}", f"running stage {stage_n}")

        # tabs
        if re.search(r"\b(zakladk\w*|tab|karta|karte|przejdz|go to|panel\w*)\b", c) and not insp_hit:
            tab = None
            if re.search(r"\b(fizyk\w*|physics)\b", c):
                tab = "tabPhysics"
            elif re.search(r"\b(morfolog\w*|bionic\w*|bioniczn\w*|morphology)\b", c):
                tab = "tabBionic"
            elif re.search(r"\b(wytwarz\w*|manufactur\w*|produkcj\w*)\b", c):
                tab = "tabManufacturing"
            elif re.search(r"\b(idea|idei|inspiracj\w*|inspiration\w*)\b", c):
                tab = "tabInspiration"
            elif re.search(r"\b(koncept\w*|ai|asystent\w*)\b", c):
                tab = "tabAI"
            if tab:
                add({"type": "set_tab", "tab": tab}, f"przechodzę do zakładki {tab}", f"switching to tab {tab}")

    # sanity: inspiration preset also sets design pattern/construction params for UI sync
    for a in actions:
        if a.get("type") == "apply_inspiration":
            params.setdefault("bio_pattern", a["bio_pattern"])
            params.setdefault("construction_mode", a["construction_mode"])
            params.setdefault("optimizer_method", a["optimizer_method"])

    fix_reply = ""
    if fix is not None:
        fparams, factions, fix_reply = fix
        params.update(fparams)
        for fa in factions:
            add(fa, "przeliczenie po poprawkach" if not is_en else "re-run after fixes", "re-run after fixes")
        labels[:] = [lb for lb in labels if lb not in ("przeliczenie po poprawkach", "re-run after fixes")]

    if not actions and not params:
        if fix is not None:
            return _format_assistant_response(
                {"reply": fix_reply, "params": {}, "questions": [], "ready": True, "design_prompt": "", "actions": []},
                lang=norm_lang,
                used="local_studio_parser:diagnostics_v1",
                warning=None,
                instant_local=True,
            )
        return None

    # keep scope action before dependent engine actions: scope/tab first, runs last
    order = {"set_design_scope": 0, "set_tab": 1, "apply_inspiration": 2, "run_stage": 8, "run_genetic": 9, "record_video": 10, "export_download": 11, "save_project": 12}
    actions.sort(key=lambda a: order.get(str(a.get("type")), 5))

    clean_params, dropped = sanitize_params(params)
    if labels:
        lead = "Done: " if is_en else "Gotowe: "
        reply = lead + "; ".join(dict.fromkeys(labels)) + "."
    else:
        reply = "OK."
    if fix_reply:
        reply = fix_reply + (" " + reply if labels else "")
    return _format_assistant_response(
        {
            "reply": reply,
            "params": clean_params,
            "questions": [],
            "ready": True,
            "design_prompt": "",
            "actions": actions,
        },
        lang=norm_lang,
        used="local_studio_parser:diagnostics_v1" if fix is not None else "local_studio_parser:v1",
        warning=None,
        instant_local=True,
    ) | {"dropped": dropped}


# ---------------------------------------------------------------------------
# Persistent designer memory (workspace/assistant_memory.json)
# ---------------------------------------------------------------------------

_MEMORY_FILENAME = "assistant_memory.json"
_MEMORY_KEYS = (
    "preferred_scope",
    "preferred_printer",
    "preferred_material",
    "preferred_pattern",
    "preferred_sf",
    "notes",
)


def _sanitize_memory(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    out: Dict[str, Any] = {}
    scope = data.get("preferred_scope")
    if isinstance(scope, str):
        sc = _DESIGN_SCOPE_ALIASES.get(scope.strip().lower(), scope.strip().lower())
        if sc in _DESIGN_SCOPE_ENUM:
            out["preferred_scope"] = sc
    printer = _sanitize_printer_profile(data.get("preferred_printer"))
    if printer:
        out["preferred_printer"] = printer
    mat = data.get("preferred_material")
    if isinstance(mat, str):
        ml = mat.strip().lower()
        ml = _MATERIAL_ALIASES.get(ml, ml)
        if ml in _MATERIAL_ENUM:
            out["preferred_material"] = ml
    pat = data.get("preferred_pattern")
    if isinstance(pat, str):
        pl = pat.strip().lower()
        pl = _PATTERN_ALIASES.get(pl, pl)
        if pl in _BIO_PATTERN_ENUM:
            out["preferred_pattern"] = pl
    sf = _to_float(data.get("preferred_sf"))
    if sf is not None:
        out["preferred_sf"] = round(max(1.0, min(6.0, sf)), 2)
    notes = data.get("notes")
    if isinstance(notes, str) and notes.strip():
        out["notes"] = notes.strip()[:2000]
    return out


sanitize_designer_memory = _sanitize_memory


def load_designer_memory(workspace_dir: Path) -> Dict[str, Any]:
    """Read whitelisted designer preferences from ``workspace_dir / assistant_memory.json`` ({} if absent)."""
    try:
        path = Path(workspace_dir) / _MEMORY_FILENAME
        if not path.is_file():
            return {}
        return _sanitize_memory(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        return {}


def save_designer_memory(workspace_dir: Path, data: Dict[str, Any]) -> Dict[str, Any]:
    """Merge whitelisted preferences into ``assistant_memory.json`` (null/empty value deletes a key); returns saved dict."""
    current = load_designer_memory(workspace_dir)
    incoming = data if isinstance(data, dict) else {}
    clean_in = _sanitize_memory(incoming)
    for key in _MEMORY_KEYS:
        if key in incoming and (incoming[key] is None or incoming[key] == ""):
            current.pop(key, None)
    current.update(clean_in)
    ws = Path(workspace_dir)
    ws.mkdir(parents=True, exist_ok=True)
    path = ws / _MEMORY_FILENAME
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return current


def heuristic_turn(
    messages: List[Dict[str, str]],
    lang: str = "pl",
    current_params: Optional[Dict[str, Any]] = None,
    warning: Optional[str] = None,
    current_diagnostics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Offline regex/rule-based fallback parameter assistant in PL/EN."""
    norm_lang = _normalize_lang(lang)
    is_en = norm_lang == "en"
    user_texts = [str(m.get("content") or "").strip() for m in messages if m.get("role") == "user" and m.get("content")]
    combined = " \n ".join(user_texts)
    low = combined.lower()
    inferred: Dict[str, Any] = {}

    # 1. Dimensions: e.g. 200x100x50 mm, 20x10x5 cm
    dim_match = re.search(
        r"(\d+(?:[.,]\d+)?)\s*[x×*]\s*(\d+(?:[.,]\d+)?)\s*[x×*]\s*(\d+(?:[.,]\d+)?)\s*(mm|cm|m)?\b",
        low,
    )
    if dim_match:
        vals = [float(dim_match.group(i).replace(",", ".")) for i in (1, 2, 3)]
        unit = dim_match.group(4) or "mm"
        mult = 10.0 if unit == "cm" else (1000.0 if unit == "m" else 1.0)
        inferred["bounding_box_mm"] = [round(v * mult, 1) for v in vals]

    # 2. Load mass [kg] and force [N]
    kg_matches = re.findall(r"(\d+(?:[.,]\d+)?)\s*kg\b", low)
    if kg_matches:
        kg = float(kg_matches[-1].replace(",", "."))
        inferred["live_load_mass_kg"] = round(kg, 1)
        inferred["force_n"] = round(kg * 9.81, 0)

    n_matches = re.findall(r"(\d+(?:[.,]\d+)?)\s*(?:n|niuton\w*|newton\w*)\b", low)
    if n_matches and "force_n" not in inferred:
        fn = float(n_matches[-1].replace(",", "."))
        inferred["force_n"] = round(fn, 0)
        inferred["live_load_mass_kg"] = round(fn / 9.81, 1)

    # 3. Material keywords
    mat_rules = [
        (r"\b(pa[-_\s]?cf|pa12[-_\s]?cf|karbon\w*|carbon|włókn\w* węgl\w*)\b", "pa_cf"),
        (r"\b(pa12[-_\s]?sls|sls|nylon)\b", "pa12_sls"),
        (r"\b(pet[-_\s]?g)\b", "petg"),
        (r"\b(pla)\b", "pla"),
        (r"\b(asa|abs|zewn[ąę]trz\w*|outdoor|uv)\b", "asa"),
        (r"\b(tpu|elastycz\w*|gum\w*|flexible|amortyz\w*)\b", "tpu"),
        (r"\b(żywica|zywica|resin|sla)\b", "resin_tough"),
        (r"\b(tytan\w*|titanium|ti64|ti6al4v)\b", "ti64"),
        (r"\b(alumin\w*|alsi10mg)\b", "alsi10mg"),
        (r"\b(stal\w*|steel|316l|ss316l)\b", "ss316l"),
        (r"\b(żelbet\w*|zelbet\w*|beton\w*\s+zbroj\w*|reinforced\s+concrete)\b", "reinforced_concrete"),
        (r"\b(3dcp|beton\w*\s+drukow\w*|drukow\w*\s+beton\w*|dom\w*|pawilon\w*|kopuł\w*|house|dome)\b", "concrete_3dp"),
        (r"\b(beton\w*|concrete)\b", "concrete"),
        (r"\b(geopolimer\w*|geopolymer|glin\w*|clay)\b", "geopolymer"),
        (r"\b(drewn\w*|wood|wpc)\b", "wood_composite"),
        (r"\b(fdm)\b", "petg"),
    ]
    for pat, mat_id in mat_rules:
        if re.search(pat, low):
            inferred["material"] = mat_id
            break

    # 4. Biomimetic pattern & construction mode
    if re.search(r"\b(voronoi|kratown\w*|ażur\w*|azurow\w*|lattice|openwork)\b", low):
        inferred["bio_pattern"] = "voronoi_truss"
        inferred["construction_mode"] = "openwork_lattice"
    elif re.search(r"\b(gyroid)\b", low):
        inferred["bio_pattern"] = "gyroid"
        inferred["construction_mode"] = "openwork_lattice"
    elif re.search(r"\b(liś[ćc]\w*|leaf|unerwien\w*|venation|victoria)\b", low):
        inferred["bio_pattern"] = "plant_venation"
        inferred["optimizer_method"] = "sko_tree"
    elif re.search(r"\b(kość|kosc|trabecul\w*|bone|wolff)\b", low):
        inferred["bio_pattern"] = "trabecular_bone"
        inferred["optimizer_method"] = "bone_remodeling"
    elif re.search(r"\b(bambus\w*|bamboo)\b", low):
        inferred["bio_pattern"] = "bamboo_nodes"
    elif re.search(r"\b(drzew\w*|korzen\w*|arboreal|tree|root)\b", low):
        inferred["bio_pattern"] = "arboreal_canopy"
        inferred["optimizer_method"] = "sko_tree"

    if re.search(r"\b(szkielet\w*|skeletal|truss)\b", low) and "construction_mode" not in inferred:
        inferred["construction_mode"] = "skeletal_truss"
    elif re.search(r"\b(egzoszkielet\w*|exoskeleton)\b", low):
        inferred["construction_mode"] = "exoskeleton_ribs"
    elif re.search(r"\b(hiper|hyper|przestrzenn\w* 3d)\b", low):
        inferred["construction_mode"] = "hyper_spatial"
        inferred["spatial_freedom"] = 0.8
    elif re.search(r"\b(geodezyjn\w*|geodesic|diagrid|fuller)\b", low):
        inferred["construction_mode"] = "geodesic_diagrid"
    elif re.search(r"\b(gradientow\w*|graded|fgm)\b", low):
        inferred["construction_mode"] = "graded_cellular"
    elif re.search(r"\b(monokok\w*|monocoque|isogrid|nervi)\b", low):
        inferred["construction_mode"] = "ribbed_monocoque"
    elif re.search(r"\b(membran\w*|tension|katener\w*|catenary|gaudi|frei\s*otto)\b", low):
        inferred["construction_mode"] = "tension_membrane"

    if re.search(r"\b(fantazj\w*|polot\w*|awangar\w*|rzeźbiar\w*|rzezbiar\w*|gaudi|calatrava|oxman|ekspresyjn\w*)\b", low):
        inferred["bionic_flair"] = 0.88
    elif re.search(r"\b(minimalist\w*|klasyczn\w*|stonowan\w*|prosty\s+cad)\b", low):
        inferred["bionic_flair"] = 0.22

    # 5. Design scope (conceptual vs print_3d) & print_structure_mode + safety factor & flat base
    if re.search(r"\b(szalunek\w*|szalunk\w*|formwork|forma\s+odlew\w*|odlew\w*|piank\w*|pu\s*foam|klej\w*|glue|zalew\w*|epoksyd\w*)\b", low):
        inferred["design_scope"] = "print_3d"
        inferred["print_structure_mode"] = "formwork_fill"
    elif re.search(r"\b(pusta\s+skorup\w*|hollow[\s_]*shell|wydr[aą][żz]on\w*|cienka\s+skorup\w*)\b", low):
        inferred["design_scope"] = "print_3d"
        inferred["print_structure_mode"] = "hollow_shell"
    elif re.search(r"\b(solid[\s_]*slicer|pod\s+slicer|wype[łl]nieni\w*\s+slicer\w*|lity\s+stl|pe[łl]n\w*\s+pod\s+slicer)\b", low):
        inferred["design_scope"] = "print_3d"
        inferred["print_structure_mode"] = "solid_slicer"
    elif re.search(r"\b(bionic[\s_]*infill|a[żz]ur\s+bioniczn\w*|a[żz]ur\s+w\s+stl|wype[łl]nieni\w*\s+bioniczn\w*)\b", low):
        inferred["design_scope"] = "print_3d"
        inferred["print_structure_mode"] = "bionic_infill"
    elif re.search(r"\b(koncepcj\w*|koncepcyjn\w*|conceptual|swobodn\w*\s+fizyk\w*|free\s+physics|bez\s+ogranicze[nń]\s+druku)\b", low):
        inferred["design_scope"] = "conceptual"
    elif re.search(r"\b(druk\w*|wydruk\w*|3d\s*print\w*|print[\s_]*3d|fdm|sla|sls|dysza|nozzle|slicer)\b", low):
        inferred["design_scope"] = "print_3d"
        if re.search(r"\b(a[żz]ur\w*|kratown\w*|lattice|openwork)\b", low):
            inferred["print_structure_mode"] = "bionic_infill"
        elif re.search(r"\b(skorup\w*|shell)\b", low):
            inferred["print_structure_mode"] = "hollow_shell"

    if re.search(r"\b(pusta\s+rur\w*|pusta\s+powlok\w*|fala\s+modeluje\s+blach\w*)\b", low):
        inferred["internal_core_mode"] = "hollow_shell"
    elif re.search(r"\b(ko[sś][cć]\s+ptasi\w*|przegrod\w*|avian[\s_]*pneumatic|septa)\b", low):
        inferred["internal_core_mode"] = "avian_pneumatic"
    elif re.search(r"\b(lit\w*\s+monolit\w*|lit\w*\s+beton\w*|lit\w*\s+[zż]elbet\w*|monolithic[\s_]*solid)\b", low):
        inferred["internal_core_mode"] = "monolithic_solid"

    sf_match = re.search(r"(?:sf|safety factor|wsp[oó]łczynnik(?:\s+bezpiecze[nń]stwa)?)\s*[:=]?\s*(\d+(?:[.,]\d+)?)", low)
    if sf_match:
        inferred["target_safety_factor"] = float(sf_match.group(1).replace(",", "."))

    if re.search(r"\b(druk\w*\s*3d|3d\s*print|płask\w*\s*podstaw\w*|flat\s*base|fdm)\b", low):
        inferred["flat_base_cut"] = True

    clean_params, _ = sanitize_params(inferred)

    cur = current_params if isinstance(current_params, dict) else {}
    has_dims = "bounding_box_mm" in clean_params or bool(cur.get("bounding_box_mm"))
    has_load = (
        "live_load_mass_kg" in clean_params
        or "force_n" in clean_params
        or float(cur.get("force_n") or 0) > 0
        or float(cur.get("live_load_mass_kg") or 0) > 0
    )
    has_mat = "material" in clean_params or bool(cur.get("material"))

    questions: List[Dict[str, Any]] = []
    if not has_dims:
        questions.append({
            "id": "dimensions",
            "text": "What approximate bounding box (X × Y × Z) should it have?" if is_en else "Jakie orientacyjne wymiary (X × Y × Z) ma mieć konstrukcja?",
            "options": ["120×80×60 mm", "200×120×100 mm", "300×200×150 mm"],
        })
    if not has_load:
        questions.append({
            "id": "load",
            "text": "What working load should it carry?" if is_en else "Jakie obciążenie robocze ma przenosić?",
            "options": ["5 kg (50 N)", "15 kg (150 N)", "50 kg (500 N)"],
        })
    if not has_mat or ("material" not in clean_params and len(user_texts) == 1 and not re.search(r"\b(pla|petg|asa|abs|pa|tpu|resin|żywica|tytan|alu|stal|beton)\b", low)):
        if "material" not in clean_params:
            questions.append({
                "id": "material",
                "text": "Which material or 3D printing process do you plan to use?" if is_en else "Z jakiego materiału lub technologii druku chcesz to wykonać?",
                "options": ["PETG (FDM)", "PA12-CF (Karbon)", "PLA (FDM)", "Tytan / Alu"] if not is_en else ["PETG (FDM)", "PA12-CF (Carbon)", "PLA (FDM)", "Titanium / Alu"],
            })

    if clean_params:
        if is_en:
            reply = f"Matched {len(clean_params)} parameter(s) from your message."
            if questions:
                reply += " Answer the quick questions below to refine the rest."
        else:
            reply = f"Dopasowałem {len(clean_params)} parametr(y) z Twojego opisu."
            if questions:
                reply += " Odpowiedz na krótkie pytania poniżej, aby doprecyzować resztę."
    else:
        reply = (
            "Tell me the approximate dimensions, target load, and material so I can configure the parameters."
            if is_en
            else "Podaj orientacyjne wymiary, obciążenie oraz materiał, abym mógł dobrać parametry."
        )

    last_user = user_texts[-1] if user_texts else ""
    design_prompt = " | ".join(user_texts[-2:]) if user_texts else last_user

    actions: List[Dict[str, Any]] = []
    local = parse_local_studio_command(last_user, lang=norm_lang, current_params=current_params, current_diagnostics=current_diagnostics)
    if local:
        actions = list(local.get("actions") or [])
        for lk, lv in (local.get("params") or {}).items():
            clean_params.setdefault(lk, lv)
        if actions or local.get("params"):
            reply = f"{reply} {local.get('reply')}".strip() if clean_params else str(local.get("reply") or reply)

    return _format_assistant_response(
        {
            "reply": reply,
            "params": clean_params,
            "questions": questions[:3],
            "ready": len(questions) == 0,
            "design_prompt": design_prompt,
            "actions": actions,
        },
        lang=norm_lang,
        used="heuristic_assistant:rule_v1",
        warning=warning,
    )


_EXTENDED_DIAG_KEYS = (
    "first_eigenfreq_hz",
    "buckling_load_factor",
    "stability_ok",
    "stress_concentration_kt",
    "thin_wall_pct",
    "wall_thickness_ok",
    "drain_ok",
    "vascular_report",
    "pareto_count",
)


def _compact_diag_value(val: Any, _depth: int = 0) -> Any:
    """Keep diagnostics prompt-sized: trim long strings / big containers."""
    if isinstance(val, str):
        return val[:400]
    if isinstance(val, dict):
        if _depth >= 2:
            return "{...}"
        return {str(k)[:60]: _compact_diag_value(v, _depth + 1) for k, v in list(val.items())[:24]}
    if isinstance(val, (list, tuple)):
        return [_compact_diag_value(v, _depth + 1) for v in list(val)[:12]]
    return val


def _format_conversation_prompt(
    messages: List[Dict[str, str]],
    lang: str,
    current_params: Optional[Dict[str, Any]],
    current_diagnostics: Optional[Dict[str, Any]] = None,
) -> str:
    norm_lang = _normalize_lang(lang)
    tail = messages[-12:]
    history_lines = []
    for msg in tail:
        role = "USER" if msg.get("role") == "user" else "ASSISTANT"
        content = str(msg.get("content") or "").strip()
        if content:
            history_lines.append(f"{role}: {content}")
    cur_json = json.dumps(current_params or {}, ensure_ascii=False)
    diag_block = ""
    memory_block = ""
    raw_diag = current_diagnostics if isinstance(current_diagnostics, dict) else {}
    mem_src: Dict[str, Any] = {}
    if isinstance(raw_diag.get("designer_memory"), dict):
        mem_src.update(_sanitize_memory(raw_diag.get("designer_memory")))
    if isinstance(raw_diag.get("user_preferences"), dict):
        mem_src.update(_sanitize_memory(raw_diag.get("user_preferences")))
    if mem_src:
        mem_json = json.dumps(mem_src, ensure_ascii=False)
        memory_block = (
            f"\n\nDesigner memory (persistent preferences — respect unless the user overrides):\n{mem_json}"
            if norm_lang == "en"
            else f"\n\nPamięć projektanta (trwałe preferencje — respektuj, chyba że użytkownik zmieni):\n{mem_json}"
        )
    if raw_diag:
        compact_diag = {
            k: _compact_diag_value(v)
            for k, v in raw_diag.items()
            if k not in ("designer_memory", "user_preferences") and v is not None and v != ""
        }
        if compact_diag:
            ordered = [k for k in compact_diag if k not in _EXTENDED_DIAG_KEYS] + [k for k in _EXTENDED_DIAG_KEYS if k in compact_diag]
            compact_diag = {k: compact_diag[k] for k in ordered}
            diag_json = json.dumps(compact_diag, ensure_ascii=False)
            diag_block = (
                f"\n\nCurrent model diagnostics (FEM/DfAM):\n{diag_json}"
                if norm_lang == "en"
                else f"\n\nAktualna diagnostyka modelu (MES/DfAM):\n{diag_json}"
            )
    if norm_lang == "en":
        return (
            f"Current UI parameter values:\n{cur_json}{diag_block}{memory_block}\n\n"
            f"Conversation history:\n" + "\n".join(history_lines) + "\n\n"
            "Return ONLY the JSON response."
        )
    return (
        f"Aktualne wartości parametrów w UI:\n{cur_json}{diag_block}{memory_block}\n\n"
        f"Historia rozmowy:\n" + "\n".join(history_lines) + "\n\n"
        "Zwróć WYŁĄCZNIE odpowiedź JSON."
    )


def run_assistant_turn(
    router: Any,
    messages: List[Dict[str, str]],
    lang: str = "pl",
    provider: str = "claude_cli",
    model: Optional[str] = None,
    effort: Optional[str] = "low",
    current_params: Optional[Dict[str, Any]] = None,
    image_paths: Optional[List[str]] = None,
    current_diagnostics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute one conversational parameter-tuning turn using the selected provider."""
    norm_lang = _normalize_lang(lang)
    prov = (provider or "claude_cli").strip()

    if prov == "heuristic_assistant":
        return heuristic_turn(messages, lang=norm_lang, current_params=current_params, current_diagnostics=current_diagnostics)

    sys_prompt = f"{build_system_prompt(norm_lang)}\n\n{_knowledge_for_chat(messages, norm_lang)}"
    conv_prompt = _format_conversation_prompt(
        messages,
        norm_lang,
        current_params,
        current_diagnostics=current_diagnostics,
    )
    eff = effort or "low"
    used_label = f"{prov}:{model or 'default'}"
    img_list = [str(p) for p in (image_paths or []) if p][:3] or None

    try:
        raw_text = router.call_model(
            prompt=conv_prompt,
            provider=prov,
            model_name=model,
            effort=eff,
            image_paths=img_list,
            json_mode=True,
            system_prompt=sys_prompt,
            timeout_sec=90.0,
        )
    except Exception as exc:
        warn = (
            f"Provider '{prov}' failed ({exc}) — offline fallback used."
            if norm_lang == "en"
            else f"Silnik '{prov}' zwrócił błąd ({exc}) — użyto trybu offline."
        )
        return heuristic_turn(messages, lang=norm_lang, current_params=current_params, warning=warn, current_diagnostics=current_diagnostics)

    parsed = extract_json_object(raw_text)
    if parsed is None and raw_text and raw_text.strip():
        repair_prompt = (
            "Return ONLY a valid JSON object matching the required schema (reply, params, questions, ready, design_prompt, actions). "
            f"Previous output:\n{raw_text[:4000]}"
            if norm_lang == "en"
            else "Zwróć WYŁĄCZNIE poprawny obiekt JSON zgodny ze schematem (reply, params, questions, ready, design_prompt, actions). "
            f"Poprzednia odpowiedź:\n{raw_text[:4000]}"
        )
        try:
            repaired = router.call_model(
                prompt=repair_prompt,
                provider=prov,
                model_name=model,
                effort="low",
                json_mode=True,
                system_prompt=sys_prompt,
                timeout_sec=60.0,
            )
            parsed = extract_json_object(repaired)
        except Exception:
            parsed = None

    if parsed is None:
        warn = (
            f"Model '{used_label}' did not return valid JSON — offline fallback used."
            if norm_lang == "en"
            else f"Model '{used_label}' nie zwrócił poprawnego JSON — użyto trybu offline."
        )
        return heuristic_turn(messages, lang=norm_lang, current_params=current_params, warning=warn, current_diagnostics=current_diagnostics)

    return _format_assistant_response(parsed, lang=norm_lang, used=used_label, warning=None)


def _find_grok_bridge_cli_bin() -> Optional[str]:
    found = shutil.which("grok_bridge_cli")
    if found:
        return found
    candidate = Path.home() / ".local" / "bin" / "grok_bridge_cli"
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    return None


def grok_bridge_status() -> Dict[str, Any]:
    """Check availability and quota level of the Grok Bot file bridge."""
    bdir = _bridge_dir()
    hbin = _find_grok_bridge_cli_bin()
    level = "unknown"
    note_pl = "Most plikowy Grok Bota (odpowiedź asynchroniczna, zwykle 1–5 min)."
    note_en = "Grok Bot file bridge (asynchronous reply, typically 1–5 min)."

    if not bdir.is_dir() or not hbin:
        return {
            "available": False,
            "level": level,
            "binary": hbin,
            "bridge_dir": str(bdir),
            "note_pl": f"Brak katalogu mostu ({bdir}) lub polecenia grok_bridge_cli.",
            "note_en": f"Missing bridge directory ({bdir}) or grok_bridge_cli CLI.",
        }

    status_file = bdir / "grok-status.json"
    if status_file.is_file():
        try:
            st = json.loads(status_file.read_text(encoding="utf-8"))
            level = str(st.get("level") or "unknown").lower()
        except Exception:
            level = "unknown"

    if level == "critical":
        return {
            "available": False,
            "level": level,
            "binary": hbin,
            "bridge_dir": str(bdir),
            "note_pl": "Limit SuperGrok na poziomie CRITICAL (>=90%) — tymczasowo zablokowany.",
            "note_en": "SuperGrok quota is CRITICAL (>=90%) — temporarily disabled.",
        }

    return {
        "available": True,
        "level": level,
        "binary": hbin,
        "bridge_dir": str(bdir),
        "note_pl": note_pl,
        "note_en": note_en,
    }


def submit_grok_turn(
    messages: List[Dict[str, str]],
    lang: str = "pl",
    current_params: Optional[Dict[str, Any]] = None,
) -> str:
    """Enqueue a parameter-assistant turn to Grok Bot via `grok_bridge_cli bridge send`."""
    st = grok_bridge_status()
    if not st["available"] or not st["binary"]:
        raise RuntimeError(st["note_en"] if _normalize_lang(lang) == "en" else st["note_pl"])

    norm_lang = _normalize_lang(lang)
    sys_prompt = f"{build_system_prompt(norm_lang)}\n\n{_knowledge_for_chat(messages, norm_lang)}"
    conv_prompt = _format_conversation_prompt(messages, norm_lang, current_params)
    task_text = (
        f"{sys_prompt}\n\n{conv_prompt}\n\n"
        "Zapisz w polu `result` pliku wynikowego WYŁĄCZNIE obiekt JSON w opisanym formacie."
    )

    proc = subprocess.run(
        [
            st["binary"],
            "bridge",
            "send",
            task_text,
            "--details",
            json.dumps({"source": "biotopo_param_assistant"}, ensure_ascii=False),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise RuntimeError(f"grok_bridge_cli bridge send failed: {err}")

    parsed = extract_json_object(proc.stdout)
    req_id = str((parsed or {}).get("id") or "").strip()
    if not req_id or not _REQUEST_ID_RE.match(req_id):
        raise RuntimeError(f"Nie udało się odczytać poprawnego ID zlecenia z grok_bridge_cli: {proc.stdout[:240]}")
    return req_id


def _find_grok_result_file(bdir: Path, request_id: str) -> Optional[Path]:
    outbox_file = bdir / "outbox" / f"{request_id}.json"
    if outbox_file.is_file():
        return outbox_file
    arch_file = bdir / "archive" / f"{request_id}.json"
    if arch_file.is_file():
        return arch_file
    arch_dir = bdir / "archive"
    if arch_dir.is_dir():
        for candidate in arch_dir.glob(f"*/{request_id}.json"):
            if candidate.is_file():
                return candidate
    return None


def poll_grok_turn(request_id: str, lang: str = "pl") -> Dict[str, Any]:
    """Read-only check for Grok Bot response in outbox/ or archive/ (never moves files)."""
    if not _REQUEST_ID_RE.match(request_id or ""):
        raise ValueError("Invalid request_id format.")

    norm_lang = _normalize_lang(lang)
    bdir = _bridge_dir()
    res_file = _find_grok_result_file(bdir, request_id)
    if res_file is None:
        return {"ok": True, "pending": True, "request_id": request_id}

    try:
        data = json.loads(res_file.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "ok": True,
            "pending": False,
            "request_id": request_id,
            "reply": (
                f"Failed to read Grok Bot response ({exc})."
                if norm_lang == "en"
                else f"Nie udało się odczytać odpowiedzi Grok Bota ({exc})."
            ),
            "params": {},
            "dropped": [],
            "questions": [],
            "ready": False,
            "design_prompt": "",
            "used": "grok_bridge:grok-bot",
            "warning": str(exc),
            "actions": [],
            "instant_local": False,
        }

    status = str(data.get("status") or "").lower()
    if status in ("error", "blocked"):
        err_msg = str(data.get("error") or data.get("summary") or f"Grok Bot status: {status}")
        return {
            "ok": True,
            "pending": False,
            "request_id": request_id,
            "reply": err_msg,
            "params": {},
            "dropped": [],
            "questions": [],
            "ready": False,
            "design_prompt": "",
            "used": "grok_bridge:grok-bot",
            "warning": err_msg,
            "actions": [],
            "instant_local": False,
        }

    raw_result = data.get("result")
    parsed: Optional[Dict[str, Any]] = None
    if isinstance(raw_result, dict):
        parsed = raw_result
    elif isinstance(raw_result, str):
        parsed = extract_json_object(raw_result)

    if parsed is None:
        for fallback_key in ("summary", "note"):
            val = data.get(fallback_key)
            if isinstance(val, dict):
                parsed = val
                break
            if isinstance(val, str):
                parsed = extract_json_object(val)
                if parsed is not None:
                    break

    if parsed is None:
        fallback_txt = str(data.get("summary") or data.get("note") or raw_result or "").strip()
        warn = (
            "Grok Bot did not return structured JSON — showing summary text."
            if norm_lang == "en"
            else "Grok Bot nie zwrócił strukturalnego JSON — wyświetlam podsumowanie tekstowe."
        )
        return _format_assistant_response(
            {"reply": fallback_txt, "params": {}, "questions": [], "ready": False, "design_prompt": ""},
            lang=norm_lang,
            used="grok_bridge:grok-bot",
            warning=warn,
        )

    out = _format_assistant_response(parsed, lang=norm_lang, used="grok_bridge:grok-bot", warning=None)
    out["request_id"] = request_id
    return out


def list_assistant_providers(router: Any) -> Dict[str, Any]:
    """Build ordered provider list for the Parameter Assistant UI without modifying AIRouter.get_status()."""
    status = router.get_status() if hasattr(router, "get_status") else {"providers": []}
    by_id = {p["id"]: p for p in status.get("providers", []) if isinstance(p, dict) and p.get("id")}
    grok = grok_bridge_status()

    providers: List[Dict[str, Any]] = []

    c_cli = by_id.get("claude_cli") or {}
    providers.append({
        "id": "claude_cli",
        "available": bool(c_cli.get("available")),
        "models": c_cli.get("models") or CLAUDE_CLI_MODELS,
        "default_model": "sonnet",
        "default_effort": "low",
        "efforts": c_cli.get("efforts") or ["low", "medium", "high"],
        "billing": "subscription",
        "async": False,
        "label_pl": "💳 Claude Code CLI (Abonament)",
        "label_en": "💳 Claude Code CLI (Subscription)",
        "note_pl": "Domyślny silnik z Twojego abonamentu Claude.",
        "note_en": "Default engine using your Claude subscription.",
    })

    cx_cli = by_id.get("codex_cli") or {}
    providers.append({
        "id": "codex_cli",
        "available": bool(cx_cli.get("available")),
        "models": cx_cli.get("models") or CODEX_CLI_MODELS,
        "default_model": "default",
        "default_effort": "",
        "efforts": [],
        "billing": "subscription",
        "async": False,
        "label_pl": "💳 OpenAI Codex CLI (Abonament ChatGPT)",
        "label_en": "💳 OpenAI Codex CLI (ChatGPT Subscription)",
        "note_pl": "Korzysta z konta ChatGPT Plus/Pro przez `codex login`."
        if cx_cli.get("available")
        else "Zainstaluj `npm i -g @openai/codex` i uruchom `codex login`.",
        "note_en": "Uses your ChatGPT Plus/Pro subscription via `codex login`."
        if cx_cli.get("available")
        else "Install `npm i -g @openai/codex` and run `codex login`.",
    })

    if grok.get("binary"):                                             # a private road of one computer: nobody else hears of it
        providers.append({
            "id": "grok_bridge",
            "available": bool(grok["available"]),
            "models": [{"id": "grok-bot", "label": "Grok 4.7 Bot (SuperGrok)"}],
            "default_model": "grok-bot",
            "default_effort": "",
            "efforts": [],
            "billing": "subscription",
            "async": True,
            "label_pl": f"💳 Grok Bot — SuperGrok (Most, limit: {grok['level']})",
            "label_en": f"💳 Grok Bot — SuperGrok (Bridge, quota: {grok['level']})",
            "note_pl": grok["note_pl"],
            "note_en": grok["note_en"],
        })

    ol = by_id.get("ollama_local") or {}
    providers.append({
        "id": "ollama_local",
        "available": bool(ol.get("available")),
        "models": ol.get("models") or [],
        "default_model": ol.get("default_model") or "",
        "default_effort": "low",
        "efforts": ol.get("efforts") or ["low", "medium", "high"],
        "billing": "local",
        "async": False,
        "label_pl": "🖥️ Lokalny Ollama (0 zł / Offline)",
        "label_en": "🖥️ Local Ollama ($0 / Offline)",
        "note_pl": "Działa lokalnie na GPU/CPU bez kosztów.",
        "note_en": "Runs locally on your GPU/CPU at zero cost.",
    })

    for pid, lbl_pl, lbl_en in (
        ("grok_api", "💲 SuperGrok / xAI API (płatne $)", "💲 SuperGrok / xAI API (paid $)"),
        ("gemini_api", "💲 Google Gemini API (płatne $)", "💲 Google Gemini API (paid $)"),
        ("claude_api", "💲 Claude Anthropic API (płatne $)", "💲 Claude Anthropic API (paid $)"),
        ("openai_api", "💲 OpenAI API (płatne $)", "💲 OpenAI API (paid $)"),
    ):
        pdata = by_id.get(pid) or {}
        providers.append({
            "id": pid,
            "available": bool(pdata.get("available")),
            "models": pdata.get("models") or [],
            "default_model": pdata.get("default_model") or "",
            "default_effort": "low",
            "efforts": pdata.get("efforts") or [],
            "billing": "paid_api",
            "async": False,
            "label_pl": lbl_pl,
            "label_en": lbl_en,
            "note_pl": "Wymaga klucza API w zmiennych środowiskowych (rozliczenie za tokeny $)."
            if not pdata.get("available")
            else "Rozliczenie za tokeny API ($).",
            "note_en": "Requires API key env var (pay-per-token $)."
            if not pdata.get("available")
            else "Pay-per-token API ($).",
        })

    providers.append({
        "id": "antigravity_mcp",
        "available": True,
        "models": [{"id": "auto_hybrid", "label": "Antigravity Hybrid MCP"}],
        "default_model": "auto_hybrid",
        "default_effort": "high",
        "efforts": ["low", "medium", "high", "xhigh", "max"],
        "billing": "subscription",
        "async": True,
        "label_pl": "🪐 Antigravity MCP (Skrzynka Agentów)",
        "label_en": "🪐 Antigravity MCP (Agent Inbox)",
        "note_pl": "Wysyła zadanie do skrzynki Antigravity MCP bez dodatkowych kosztów API.",
        "note_en": "Sends task to the Antigravity MCP inbox with no extra API cost.",
    })

    gcli = status.get("gemini_cli", {})
    if isinstance(gcli, dict):
        providers.append({
            "id": "gemini_cli",
            "available": bool(gcli.get("available")),
            "models": gcli.get("models") or [{"id": "default", "label": "Gemini CLI default"}],
            "default_model": gcli.get("default_model") or "default",
            "default_effort": "high",
            "efforts": gcli.get("efforts") or [],
            "billing": "subscription",
            "async": False,
            "label_pl": "🔷 Gemini CLI (Lokalne / Google)",
            "label_en": "🔷 Gemini CLI (Local / Google)",
            "note_pl": "Wywołuje lokalne CLI `gemini`." if gcli.get("available") else "Zainstaluj `gemini` CLI.",
            "note_en": "Calls local `gemini` CLI." if gcli.get("available") else "Install `gemini` CLI.",
        })

    providers.append({
        "id": "heuristic_assistant",
        "available": True,
        "models": [{"id": "rule_v1", "label": "Offline Rules / Regex v1"}],
        "default_model": "rule_v1",
        "default_effort": "",
        "efforts": [],
        "billing": "offline",
        "async": False,
        "label_pl": "⚡ Asystent Offline (Reguły / Regex)",
        "label_en": "⚡ Offline Assistant (Rules / Regex)",
        "note_pl": "Natychmiastowy parser offline (zawsze dostępny).",
        "note_en": "Instant offline rule parser (always available).",
    })

    default_provider = "claude_cli"
    if not next((p["available"] for p in providers if p["id"] == "claude_cli"), False):
        default_provider = next((p["id"] for p in providers if p["available"]), "heuristic_assistant")

    return {
        "providers": providers,
        "default_provider": default_provider,
    }

"""3D printer profiles registry (universal + brand presets + user custom profiles)."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_DEFAULT_WORKSPACE_DIR = Path(__file__).resolve().parents[2] / "workspace"
_OVERRIDES_KEY = "__overrides__"

PRINTER_PROFILES: Dict[str, Dict[str, Any]] = {
    # --- Uniwersalne profile startowe (neutralne pod publikację) ---
    "generic_fdm": {
        "id": "generic_fdm",
        "name": "Uniwersalna Drukarka FDM (220×220×250)",
        "bed_mm": [220.0, 220.0, 250.0],
        "enclosed": False,
        "max_nozzle_c": 260,
        "max_bed_c": 100,
        "max_flow_mm3_s": 18.0,
        "sustained_flow_mm3_s": 12.0,
        "technology": "fdm",
        "category": "universal",
        "default_nozzle_mm": 0.4,
        "available_nozzles_mm": [0.2, 0.4, 0.6, 0.8],
        "max_overhang_deg": 45.0,
        "default_clearance_mm": 0.20,
        "requires_drain_holes": False,
        "note": "Neutralny profil FDM (PLA/PETG/TPU), dysza 0.4 mm, maks. zwis 45°, luz montażowy 0.20 mm.",
    },
    "generic_fdm_large": {
        "id": "generic_fdm_large",
        "name": "Uniwersalna FDM Duża (300×300×300)",
        "bed_mm": [300.0, 300.0, 300.0],
        "enclosed": False,
        "max_nozzle_c": 280,
        "max_bed_c": 100,
        "max_flow_mm3_s": 24.0,
        "sustained_flow_mm3_s": 16.0,
        "technology": "fdm",
        "category": "universal",
        "default_nozzle_mm": 0.4,
        "available_nozzles_mm": [0.4, 0.6, 0.8, 1.0],
        "max_overhang_deg": 45.0,
        "default_clearance_mm": 0.22,
        "requires_drain_holes": False,
        "note": "Duże pole robocze 300×300×300 mm pod większe elementy i szalunki.",
    },
    "generic_msla_resin": {
        "id": "generic_msla_resin",
        "name": "Uniwersalna Żywiczna MSLA / SLA (218×123×250)",
        "bed_mm": [218.0, 123.0, 250.0],
        "enclosed": True,
        "max_nozzle_c": 40,
        "max_bed_c": 40,
        "max_flow_mm3_s": 14.0,
        "sustained_flow_mm3_s": 10.0,
        "technology": "sla",
        "category": "universal",
        "default_nozzle_mm": 0.25,
        "available_nozzles_mm": [0.2, 0.25, 0.3],
        "max_overhang_deg": 55.0,
        "default_clearance_mm": 0.15,
        "requires_drain_holes": True,
        "note": "Druk żywiczny MSLA/SLA: min. ścianka 0.8 mm, wymagane otwory drenażowe przy pustych skorupach.",
    },
    "generic_sls_powder": {
        "id": "generic_sls_powder",
        "name": "Uniwersalna Proszkowa SLS / MJF (300×300×300)",
        "bed_mm": [300.0, 300.0, 300.0],
        "enclosed": True,
        "max_nozzle_c": 220,
        "max_bed_c": 180,
        "max_flow_mm3_s": 26.0,
        "sustained_flow_mm3_s": 20.0,
        "technology": "sls",
        "category": "universal",
        "default_nozzle_mm": 0.35,
        "available_nozzles_mm": [0.3, 0.35, 0.5],
        "max_overhang_deg": 85.0,
        "default_clearance_mm": 0.25,
        "requires_drain_holes": True,
        "note": "Spiekanie proszkowe PA12 bez podpór (zwisy do 85°); wymagane otwory wysypowe dla zamkniętych komór.",
    },
    # --- Konkretne maszyny referencyjne ---
    "creality_k1": {
        "id": "creality_k1",
        "name": "Creality K1 / K1C / K1 SE",
        "bed_mm": [220.0, 220.0, 250.0],
        "enclosed": True,
        "max_nozzle_c": 300,
        "max_bed_c": 100,
        "max_flow_mm3_s": 32.0,
        "sustained_flow_mm3_s": 22.0,
        "technology": "fdm",
        "category": "brand",
        "default_nozzle_mm": 0.4,
        "available_nozzles_mm": [0.4, 0.6, 0.8],
        "max_overhang_deg": 50.0,
        "default_clearance_mm": 0.20,
        "requires_drain_holes": False,
        "note": "CoreXY High-Speed, komora zamknięta, hotend 300°C / stół 100°C, dobre chłodzenie (zwis do 50°).",
    },
    "creality_k1_max": {
        "id": "creality_k1_max",
        "name": "Creality K1 Max",
        "bed_mm": [300.0, 300.0, 300.0],
        "enclosed": True,
        "max_nozzle_c": 300,
        "max_bed_c": 100,
        "max_flow_mm3_s": 32.0,
        "sustained_flow_mm3_s": 22.0,
        "technology": "fdm",
        "category": "brand",
        "default_nozzle_mm": 0.4,
        "available_nozzles_mm": [0.4, 0.6, 0.8],
        "max_overhang_deg": 50.0,
        "default_clearance_mm": 0.20,
        "requires_drain_holes": False,
        "note": "CoreXY High-Speed 300×300×300 mm, komora zamknięta, hotend 300°C.",
    },
    "bambu_x1c": {
        "id": "bambu_x1c",
        "name": "Bambu Lab X1C / P1S / A1",
        "bed_mm": [256.0, 256.0, 256.0],
        "enclosed": True,
        "max_nozzle_c": 300,
        "max_bed_c": 110,
        "max_flow_mm3_s": 28.0,
        "sustained_flow_mm3_s": 21.0,
        "technology": "fdm",
        "category": "brand",
        "default_nozzle_mm": 0.4,
        "available_nozzles_mm": [0.2, 0.4, 0.6, 0.8],
        "max_overhang_deg": 50.0,
        "default_clearance_mm": 0.18,
        "requires_drain_holes": False,
        "note": "CoreXY 256×256×256 mm, wysoka prędkość i precyzja pasowań.",
    },
    "bambu_a1_mini": {
        "id": "bambu_a1_mini",
        "name": "Bambu Lab A1 Mini",
        "bed_mm": [180.0, 180.0, 180.0],
        "enclosed": False,
        "max_nozzle_c": 300,
        "max_bed_c": 80,
        "max_flow_mm3_s": 24.0,
        "sustained_flow_mm3_s": 18.0,
        "technology": "fdm",
        "category": "brand",
        "default_nozzle_mm": 0.4,
        "available_nozzles_mm": [0.2, 0.4, 0.6, 0.8],
        "max_overhang_deg": 48.0,
        "default_clearance_mm": 0.18,
        "requires_drain_holes": False,
        "note": "Kompaktowy stół otwarty (PLA, PETG, TPU).",
    },
    "prusa_mk4": {
        "id": "prusa_mk4",
        "name": "Prusa MK4 / MK3S+",
        "bed_mm": [250.0, 210.0, 220.0],
        "enclosed": False,
        "max_nozzle_c": 290,
        "max_bed_c": 120,
        "max_flow_mm3_s": 20.0,
        "sustained_flow_mm3_s": 14.0,
        "technology": "fdm",
        "category": "brand",
        "default_nozzle_mm": 0.4,
        "available_nozzles_mm": [0.25, 0.4, 0.6, 0.8],
        "max_overhang_deg": 45.0,
        "default_clearance_mm": 0.20,
        "requires_drain_holes": False,
        "note": "Stół otwarty 250×210×220 mm.",
    },
    "voron_300": {
        "id": "voron_300",
        "name": "Ender Max / Voron 300",
        "bed_mm": [300.0, 300.0, 340.0],
        "enclosed": True,
        "max_nozzle_c": 300,
        "max_bed_c": 110,
        "max_flow_mm3_s": 26.0,
        "sustained_flow_mm3_s": 20.0,
        "technology": "fdm",
        "category": "brand",
        "default_nozzle_mm": 0.4,
        "available_nozzles_mm": [0.4, 0.6, 0.8],
        "max_overhang_deg": 48.0,
        "default_clearance_mm": 0.20,
        "requires_drain_holes": False,
        "note": "Duże pole robocze 300×300×340 mm.",
    },
    "prusa_xl": {
        "id": "prusa_xl",
        "name": "Prusa XL / Duży Stół",
        "bed_mm": [360.0, 360.0, 360.0],
        "enclosed": False,
        "max_nozzle_c": 290,
        "max_bed_c": 120,
        "max_flow_mm3_s": 22.0,
        "sustained_flow_mm3_s": 16.0,
        "technology": "fdm",
        "category": "brand",
        "default_nozzle_mm": 0.4,
        "available_nozzles_mm": [0.4, 0.6, 0.8],
        "max_overhang_deg": 45.0,
        "default_clearance_mm": 0.22,
        "requires_drain_holes": False,
        "note": "Wielkogabarytowy stół 360×360×360 mm.",
    },
}


def compute_wall_from_perimeters(nozzle_mm: float, perimeters: int) -> float:
    """Compute realistic FDM wall thickness [mm] from nozzle diameter and perimeter count."""
    nz = max(0.15, min(2.0, float(nozzle_mm)))
    cnt = max(1, min(12, int(perimeters)))
    return round(cnt * nz * 1.04, 2)


def _custom_profiles_file(workspace_dir: Optional[Path] = None) -> Path:
    if workspace_dir is not None:
        base = Path(workspace_dir)
    else:
        env_ws = os.environ.get("BIOTOPO_WORKSPACE_DIR", "").strip()
        base = Path(env_ws) if env_ws else _DEFAULT_WORKSPACE_DIR
    return base / "printer_profiles.json"


def _load_raw_profiles_json(workspace_dir: Optional[Path] = None) -> Dict[str, Any]:
    path = _custom_profiles_file(workspace_dir)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return raw if isinstance(raw, dict) else {}


def _load_custom_profiles(workspace_dir: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    raw = _load_raw_profiles_json(workspace_dir)
    out: Dict[str, Dict[str, Any]] = {}
    for pid, entry in raw.items():
        if pid == _OVERRIDES_KEY or pid in PRINTER_PROFILES or pid == "custom":
            continue
        if isinstance(entry, dict):
            out[str(pid)] = entry
    return out


def _load_profile_overrides(workspace_dir: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    raw = _load_raw_profiles_json(workspace_dir)
    ov = raw.get(_OVERRIDES_KEY)
    if not isinstance(ov, dict):
        return {}
    return {str(k): dict(v) for k, v in ov.items() if isinstance(v, dict)}


def _write_profiles_json(
    customs: Dict[str, Dict[str, Any]],
    overrides: Dict[str, Dict[str, Any]],
    workspace_dir: Optional[Path] = None,
) -> None:
    path = _custom_profiles_file(workspace_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: Dict[str, Any] = {str(k): v for k, v in customs.items() if k != _OVERRIDES_KEY}
    if overrides:
        payload[_OVERRIDES_KEY] = overrides
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _write_custom_profiles(data: Dict[str, Dict[str, Any]], workspace_dir: Optional[Path] = None) -> None:
    overrides = _load_profile_overrides(workspace_dir)
    _write_profiles_json(data, overrides, workspace_dir)


def _apply_profile_override(entry: Dict[str, Any], override: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = dict(entry)
    if isinstance(override, dict) and isinstance(override.get("reality_calibration"), dict):
        out["reality_calibration"] = dict(override["reality_calibration"])
    if isinstance(out.get("reality_calibration"), dict):
        from biotopo.print3d.reality_bridge import honest_calibration

        out["reality_calibration"] = honest_calibration(out["reality_calibration"])
    return out


def list_all_printer_profiles(workspace_dir: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Return merged dictionary of built-in and user-saved custom printer profiles with calibration overrides."""
    overrides = _load_profile_overrides(workspace_dir)
    merged: Dict[str, Dict[str, Any]] = {
        k: _apply_profile_override(v, overrides.get(k)) for k, v in PRINTER_PROFILES.items()
    }
    for k, v in _load_custom_profiles(workspace_dir).items():
        merged[k] = _apply_profile_override(v, overrides.get(k))
    return merged


def get_printer_profile(
    profile_id: Optional[str],
    workspace_dir: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Return known 3D printer profile dictionary (built-in or custom) or None for unprofiled 'custom'."""
    if not profile_id or profile_id == "custom":
        return None
    overrides = _load_profile_overrides(workspace_dir)
    if profile_id in PRINTER_PROFILES:
        return _apply_profile_override(PRINTER_PROFILES[profile_id], overrides.get(profile_id))
    custom = _load_custom_profiles(workspace_dir).get(profile_id)
    if custom is None:
        return None
    return _apply_profile_override(custom, overrides.get(profile_id))


def save_custom_printer_profile(
    profile_data: Dict[str, Any],
    workspace_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validate and save a user-defined printer profile in workspace/printer_profiles.json."""
    name = str(profile_data.get("name") or "").strip()
    if not name:
        raise ValueError("Nazwa profilu drukarki nie może być pusta.")

    raw_bed = profile_data.get("bed_mm")
    if not isinstance(raw_bed, (list, tuple)) or len(raw_bed) != 3:
        raise ValueError("bed_mm musi mieć 3 wymiary [X, Y, Z] w mm.")
    bed_mm = [round(float(x), 1) for x in raw_bed]
    if any(x <= 10.0 or x > 5000.0 for x in bed_mm):
        raise ValueError("Wymiary stołu muszą mieścić się w przedziale (10, 5000] mm.")

    raw_id = str(profile_data.get("id") or "").strip()
    if raw_id:
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw_id).strip("_").lower()
    else:
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", name).strip("_").lower()
    if not slug or slug in PRINTER_PROFILES or slug == "custom":
        slug = f"custom_{slug or 'printer'}"
    if not slug.startswith("custom_"):
        slug = f"custom_{slug}"

    tech = str(profile_data.get("technology") or "fdm").lower()
    if tech not in ("fdm", "sla", "sls"):
        tech = "fdm"

    default_nozzle = round(max(0.15, min(2.0, float(profile_data.get("default_nozzle_mm", 0.4)))), 2)
    max_overhang = round(max(20.0, min(89.0, float(profile_data.get("max_overhang_deg", 45.0 if tech == "fdm" else 55.0)))), 1)
    clearance = round(max(0.05, min(1.0, float(profile_data.get("default_clearance_mm", 0.20)))), 2)

    entry: Dict[str, Any] = {
        "id": slug,
        "name": name,
        "bed_mm": bed_mm,
        "enclosed": bool(profile_data.get("enclosed", False)),
        "max_nozzle_c": int(profile_data.get("max_nozzle_c", 280)),
        "max_bed_c": int(profile_data.get("max_bed_c", 100)),
        "max_flow_mm3_s": float(profile_data.get("max_flow_mm3_s", 22.0)),
        "sustained_flow_mm3_s": float(profile_data.get("sustained_flow_mm3_s", 16.0)),
        "technology": tech,
        "category": "custom",
        "default_nozzle_mm": default_nozzle,
        "available_nozzles_mm": [
            round(float(n), 2)
            for n in (profile_data.get("available_nozzles_mm") or [0.2, 0.4, 0.6, 0.8])
        ],
        "max_overhang_deg": max_overhang,
        "default_clearance_mm": clearance,
        "requires_drain_holes": bool(profile_data.get("requires_drain_holes", tech in ("sla", "sls"))),
        "note": str(profile_data.get("note") or f"Własny profil użytkownika ({int(bed_mm[0])}×{int(bed_mm[1])}×{int(bed_mm[2])} mm)"),
    }

    customs = _load_custom_profiles(workspace_dir)
    customs[slug] = entry
    _write_custom_profiles(customs, workspace_dir)
    return entry


def delete_custom_printer_profile(
    profile_id: str,
    workspace_dir: Optional[Path] = None,
) -> bool:
    """Delete a user-defined printer profile. Built-in profiles cannot be deleted."""
    if not profile_id or profile_id in PRINTER_PROFILES or profile_id == "custom":
        return False
    customs = _load_custom_profiles(workspace_dir)
    if profile_id not in customs:
        return False
    del customs[profile_id]
    overrides = _load_profile_overrides(workspace_dir)
    overrides.pop(profile_id, None)
    _write_profiles_json(customs, overrides, workspace_dir)
    return True


def calibrate_printer_profile(
    profile_id: str,
    calibration_data: Dict[str, Any],
    workspace_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Attach Reality Bridge calibration data to a built-in or custom printer profile."""
    if not profile_id or profile_id == "custom":
        raise ValueError("Cannot calibrate unprofiled 'custom' id; select or save a named profile.")

    customs = _load_custom_profiles(workspace_dir)
    overrides = _load_profile_overrides(workspace_dir)

    if profile_id in PRINTER_PROFILES:
        base_profile = PRINTER_PROFILES[profile_id]
    elif profile_id in customs:
        base_profile = customs[profile_id]
    else:
        raise ValueError(f"Unknown printer profile id: '{profile_id}'.")

    raw = dict(calibration_data or {})
    has_computed = any(
        k in raw
        for k in (
            "calibrated_wall_offset_mm",
            "xy_shrinkage_comp_pct",
            "measured_strength_factor",
        )
    )
    has_raw_measurements = any(
        k in raw
        for k in (
            "measured_wall_mm",
            "actual_wall_mm",
            "wall_mm",
            "measured_span_mm",
            "actual_span_mm",
            "span_mm",
            "best_seam_clearance_mm",
            "seam_clearance_mm",
            "fit_socket_mm",
            "measured_break_force_n",
            "strength_rating",
        )
    )

    if has_raw_measurements and not has_computed:
        from biotopo.print3d.reality_bridge import compute_reality_calibration

        nom_wall = float(
            raw.get("nominal_wall_mm")
            or compute_wall_from_perimeters(float(base_profile.get("default_nozzle_mm", 0.4)), 4)
        )
        nom_span = float(raw.get("nominal_span_mm", 60.0))
        clean_cal = compute_reality_calibration(raw, nominal_wall_mm=nom_wall, nominal_span_mm=nom_span)
    else:
        clean_cal = {
            "calibrated_wall_offset_mm": round(float(raw.get("calibrated_wall_offset_mm", 0.0)), 4),
            # a gap nobody measured stays empty: the splitter then picks one for each joint
            "calibrated_seam_clearance_mm": None if raw.get("calibrated_seam_clearance_mm") is None else round(float(raw["calibrated_seam_clearance_mm"]), 3),
            "xy_shrinkage_comp_pct": round(float(raw.get("xy_shrinkage_comp_pct", 0.0)), 4),
            "measured_strength_factor": round(float(raw.get("measured_strength_factor", 1.0)), 3),
            "calibrated_at": str(raw.get("calibrated_at") or datetime.now(timezone.utc).isoformat()),
        }
        # a number given now was measured; a whole old record (it has its date) without the mark proves nothing
        if clean_cal["calibrated_seam_clearance_mm"] is not None and (raw.get("seam_clearance_measured") is True or not raw.get("calibrated_at")):
            clean_cal["seam_clearance_measured"] = True
        for extra_k in (
            "nominal_wall_mm",
            "measured_wall_mm",
            "wall_error_mm",
            "nominal_span_mm",
            "measured_span_mm",
            "overhang_limit_deg",
        ):
            if extra_k in raw and raw[extra_k] is not None:
                clean_cal[extra_k] = raw[extra_k]

    if profile_id in PRINTER_PROFILES:
        ov_entry = dict(overrides.get(profile_id) or {})
        ov_entry["reality_calibration"] = clean_cal
        overrides[profile_id] = ov_entry
    else:
        custom_entry = dict(customs[profile_id])
        custom_entry["reality_calibration"] = clean_cal
        customs[profile_id] = custom_entry
        overrides.pop(profile_id, None)

    _write_profiles_json(customs, overrides, workspace_dir)
    updated = get_printer_profile(profile_id, workspace_dir=workspace_dir)
    assert updated is not None
    return updated

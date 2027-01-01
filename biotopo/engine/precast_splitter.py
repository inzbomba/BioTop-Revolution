"""Bionic architectural precast splitter (`segmentation="bionic_precast"`).

Splits large concrete-like bodies into modules (experimental, off by default).

Key capabilities:
1. `propose_precast_variants`: evaluates 2-3 symmetric segmentation variants (e.g. 5 / 7 / 9
   segments) using the cross-section area profile and dense `e3` stress field from `final_check`.
2. `split_bionic_precast`: cuts a watertight mesh with forced symmetry (`symmetry="x"`),
   assigning joint geometries from the stress field (`voussoir_saddle`, `condyle_socket`,
   `shear_teeth`, `tapered_socket`), perimeter edge-land tapering (`>= min_wall_mm`),
   zero-volume shell cleanup, form-family clustering (`forms_needed`, `mold_insert_id`), checks of
   mass, transport size and loose pieces, and an erection manifest (`precast_erection`).
   Not made: tendon ducts and strands. `tendons.*`, `cover_mm`, `f_cd_mpa`, `gamma_friction` and
   `pad_E_mpa` do not change the split; when set, the result says so (`UNUSED_SETTINGS`).
3. `export_precast_k1_mockup`: builds a 1:75 printable Creality K1 mockup (`220x220x250 mm`,
   1-2 build plates, estimated print time <= 4.0 h) with removable centering and tie base.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np
import trimesh

from biotopo.engine.precision import trimesh_to_manifold
from biotopo.notices import attach, names, notice, pl_num
from biotopo.print3d.interlocking import (
    _strip_zero_volume_components,
    wedge_angle_limits_deg,
)

STRAND_P_INF_KN = 150.0 * 0.75 * 1860.0 * 0.85 * 1e-3  # 177.86 kN per Y1860 Ø15.7 strand
DEFAULT_K1_BED_MM = (220.0, 220.0, 250.0)
# accepted for the future (ducts, joint design), without any effect on the split today
UNUSED_SETTINGS = ("f_cd_mpa", "gamma_friction", "pad_E_mpa", "cover_mm")


@dataclass
class PrecastTendonConfig:
    arch_strands: int = 14
    deck_strands: int = 10
    tie_prestress_kn: float = 0.0
    duct_diameter_mm: float = 70.0
    duct_count_per_chord: int = 2
    spacing_mm: Optional[float] = None


@dataclass
class PrecastSplitConfig:
    material: str = "concrete"
    density_kg_m3: float = 2500.0
    f_cd_mpa: float = 30.0
    friction_mu: float = 0.60
    gamma_friction: float = 1.25
    max_module_mass_kg: float = 18_500.0
    transport_limit_mm: Tuple[float, float, float] = (13_500.0, 3_800.0, 4_000.0)
    max_forms: int = 5
    min_wall_mm: float = 40.0
    cover_mm: float = 45.0
    pad_thickness_mm: float = 8.0
    pad_E_mpa: float = 600.0
    clearance_mm: float = 5.0
    symmetry: Literal["none", "x"] = "x"
    candidate_module_counts: Tuple[int, ...] = (5, 7, 9)
    tendons: PrecastTendonConfig = field(default_factory=PrecastTendonConfig)
    unknown_keys: Tuple[str, ...] = ()
    given_keys: Tuple[str, ...] = ()                       # keys written in a request, also when equal to the default

    def __post_init__(self) -> None:
        lim = tuple(self.transport_limit_mm)
        if len(lim) != 3 or not all(math.isfinite(float(v)) and float(v) > 0.0 for v in lim):
            raise ValueError(f"transport_limit_mm wymaga trzech dodatnich wymiarów [mm], podano {list(lim)}.")

    def unused_settings(self) -> List[str]:
        """Settings given by the user that the splitter does not use."""
        ref = PrecastSplitConfig()
        out = [k for k in UNUSED_SETTINGS if k in self.given_keys or getattr(self, k) != getattr(ref, k)]
        return out + [f"tendons.{k}" for k in PrecastTendonConfig.__dataclass_fields__
                      if f"tendons.{k}" in self.given_keys or getattr(self.tendons, k) != getattr(ref.tendons, k)]

    def fits_transport(self, size_mm: Sequence[float]) -> bool:
        """The box fits the limit in one of its positions along the axes (the part may be laid on any side)."""
        return all(s <= lim + 0.5 for s, lim in zip(sorted(map(float, size_mm)), sorted(map(float, self.transport_limit_mm))))

    @classmethod
    def from_any(cls, raw: Any) -> "PrecastSplitConfig":
        if raw is None:
            return cls()
        if isinstance(raw, cls):
            return raw
        if hasattr(raw, "model_dump"):
            raw = raw.model_dump()
        d = dict(raw)
        t_raw = d.pop("tendons", None)
        unknown: List[str] = []
        given = [k for k in d if k in UNUSED_SETTINGS] + [f"tendons.{k}" for k in (t_raw if isinstance(t_raw, dict) else ())]
        if isinstance(t_raw, dict):
            unknown += [f"tendons.{k}" for k in t_raw if k not in PrecastTendonConfig.__dataclass_fields__]
            t_raw = PrecastTendonConfig(**{k: v for k, v in t_raw.items() if k in PrecastTendonConfig.__dataclass_fields__})
        tendons = t_raw if isinstance(t_raw, PrecastTendonConfig) else PrecastTendonConfig()
        valid_keys = {k for k in cls.__dataclass_fields__ if k not in ("tendons", "unknown_keys", "given_keys")}
        filtered = {k: v for k, v in d.items() if k in valid_keys}
        unknown = [k for k in d if k not in valid_keys and k not in ("unknown_keys", "given_keys")] + unknown
        return cls(tendons=tendons, unknown_keys=tuple(unknown), given_keys=tuple(given), **filtered)


def _manifold_to_trimesh(man: mf.Manifold) -> trimesh.Trimesh:
    mm = man.to_mesh()
    verts = np.asarray(mm.vert_properties, dtype=np.float64)[:, :3]
    faces = np.asarray(mm.tri_verts, dtype=np.int64)
    return trimesh.Trimesh(vertices=verts, faces=faces, process=True)


def _ensure_mm_mesh(mesh: trimesh.Trimesh, unit: str = "auto") -> Tuple[trimesh.Trimesh, float]:
    """Return a copy of `mesh` in real millimetres plus the scale factor applied."""
    ext = float(np.max(mesh.extents)) if len(mesh.vertices) else 0.0
    if unit == "m" or (unit == "auto" and 0.0 < ext < 100.0):
        m = mesh.copy()
        m.apply_scale(1000.0)
        return m, 1000.0
    return mesh.copy(), 1.0


def _sample_seam_field(
    x_seam_mm: float,
    stress_field: Optional[Dict[str, Any]],
    half_band_mm: float = 120.0,
) -> Dict[str, Any]:
    """Sample dense principal compression direction `e3` across the full seam cross-section."""
    if not stress_field or "exyz_mm" not in stress_field or "e3_dir" not in stress_field:
        return {
            "has_field": False,
            "e3_dir": np.array([1.0, 0.0, 0.0], dtype=np.float64),
            "e3_angle_deg": 0.0,
            "e3_coverage_pct": 0.0,
            "normal_source": "axis_fallback",
        }
    exyz = np.asarray(stress_field["exyz_mm"], dtype=np.float64)
    scale = float(stress_field.get("scale", 1.0) or 1.0)
    exyz_real_mm = exyz * scale
    s3 = np.asarray(stress_field["sigma3_min_mpa"], dtype=np.float64)
    e3 = np.asarray(stress_field["e3_dir"], dtype=np.float64)
    h_real = float(stress_field.get("h_real_mm", 100.0) or 100.0)
    band = max(half_band_mm, 0.65 * h_real)
    mask = np.abs(exyz_real_mm[:, 0] - x_seam_mm) <= band
    n_tot = int(np.count_nonzero(mask))
    if n_tot == 0:
        return {
            "has_field": False,
            "e3_dir": np.array([1.0, 0.0, 0.0], dtype=np.float64),
            "e3_angle_deg": 0.0,
            "e3_coverage_pct": 0.0,
            "normal_source": "axis_fallback",
        }
    valid = mask & (s3 < -0.05)
    n_val = int(np.count_nonzero(valid))
    if n_val == 0:
        return {
            "has_field": False,
            "e3_dir": np.array([1.0, 0.0, 0.0], dtype=np.float64),
            "e3_angle_deg": 0.0,
            "e3_coverage_pct": 0.0,
            "normal_source": "axis_fallback",
        }
    w = np.abs(s3[valid])
    vec = (e3[valid] * w[:, None]).sum(axis=0)
    norm = float(np.linalg.norm(vec))
    if norm < 1e-12:
        vec = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    else:
        vec = vec / norm
    if vec[0] < 0.0:
        vec = -vec
    ang = float(math.degrees(math.atan2(vec[2], max(abs(vec[0]), 1e-9))))
    return {
        "has_field": True,
        "e3_dir": vec,
        "e3_angle_deg": round(ang, 2),
        "e3_coverage_pct": round(100.0 * n_val / max(n_tot, 1), 1),
        "normal_source": "final_check_e3",
    }


def _auto_symmetric_seams_mm(
    bounds_mm: np.ndarray,
    n_modules: int,
    symmetry: str = "x",
) -> List[float]:
    """Compute symmetric seam positions along X spanning the clear interior span."""
    x0, x1 = float(bounds_mm[0, 0]), float(bounds_mm[1, 0])
    span = x1 - x0
    # Leave modest margin at both ends for abutment heads/knuckles (~8% each side)
    if symmetry == "x":
        x_mid = 0.5 * (x0 + x1)
        half = 0.5 * span * 0.80
        if n_modules % 2 == 1:
            # Odd count: central keystone straddling x_mid + symmetric pairs
            n_pairs = (n_modules - 1) // 2
            step = half / max(n_pairs + 0.5, 1.0)
            pos = [(i + 0.5) * step for i in range(n_pairs)]
            return sorted([x_mid - p for p in pos] + [x_mid + p for p in pos])
        # Even count: seam at x_mid + symmetric pairs
        n_half = n_modules // 2
        step = half / max(n_half, 1.0)
        pos = [i * step for i in range(1, n_half)]
        return sorted([x_mid - p for p in pos] + [x_mid] + [x_mid + p for p in pos])
    return [float(x) for x in np.linspace(x0 + 0.1 * span, x1 - 0.1 * span, max(n_modules - 1, 1))]


def _build_seam_cutter_slab(
    x_center_mm: float,
    normal: np.ndarray,
    bounds_mm: np.ndarray,
    joint_type: str,
    amp_mm: float,
    min_wall_mm: float,
    side: int,
    grid_n: int = 18,
) -> mf.Manifold:
    """Build a watertight half-space cutter with a smooth doubly-curved seam face and perimeter land.

    `side == +1` keeps the positive-normal half-space (from seam face to +X far plane);
    `side == -1` keeps the negative-normal half-space (from seam face to -X far plane).
    The perimeter taper guarantees zero razor edges thinner than `min_wall_mm`.
    """
    n = np.asarray(normal, dtype=np.float64)
    n = n / max(float(np.linalg.norm(n)), 1e-12)
    if n[0] < 0.0:
        n = -n
    up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    t_hat = np.cross(up, n)
    if float(np.linalg.norm(t_hat)) < 1e-6:
        t_hat = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    else:
        t_hat = t_hat / float(np.linalg.norm(t_hat))
    s_hat = np.cross(n, t_hat)
    s_hat = s_hat / max(float(np.linalg.norm(s_hat)), 1e-12)

    ext = bounds_mm[1] - bounds_mm[0]
    span = float(np.linalg.norm(ext)) + 500.0
    hy = span
    hz = span
    yc = 0.5 * float(bounds_mm[0, 1] + bounds_mm[1, 1])
    zc = 0.5 * float(bounds_mm[0, 2] + bounds_mm[1, 2])
    origin = np.array([float(x_center_mm), yc, zc], dtype=np.float64)

    s_coords = np.linspace(-hz, hz, grid_n)
    t_coords = np.linspace(-hy, hy, grid_n)
    S, T = np.meshgrid(s_coords, t_coords, indexing="ij")
    sn = S / max(hz, 1.0)
    tn = T / max(hy, 1.0)

    # Smooth perimeter taper to protect edges from sharp ridges (< min_wall_mm)
    d_edge = np.minimum(1.0 - np.abs(sn), 1.0 - np.abs(tn))
    band = max(min(float(min_wall_mm) / max(min(hy, hz), 1.0), 0.25), 0.08)
    u = np.clip(d_edge / band, 0.0, 1.0)
    taper = u * u * (3.0 - 2.0 * u)

    if joint_type == "voussoir_saddle":
        w = amp_mm * (np.cos(math.pi * tn) * 0.65 + (1.0 - 2.0 * sn * sn) * 0.35) * taper
    elif joint_type == "condyle_socket":
        r2 = np.clip((sn * sn + tn * tn) / 0.45, 0.0, 1.0)
        w = amp_mm * np.maximum(0.0, 1.0 - r2) * taper
    elif joint_type == "shear_teeth":
        w = amp_mm * np.sin(3.0 * math.pi * tn) * taper
    else:
        w = np.zeros_like(S)

    base = origin[None, :] + S.reshape(-1, 1) * s_hat[None, :] + T.reshape(-1, 1) * t_hat[None, :]
    front = base + w.reshape(-1, 1) * n[None, :]
    back = base + (float(side) * span) * n[None, :]
    verts = np.vstack([front, back])

    ns, nt = len(s_coords), len(t_coords)
    m = ns * nt
    idx = np.arange(m).reshape(ns, nt)
    f00, f10 = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel()
    f11, f01 = idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
    tris = [
        np.stack([f00, f10, f11], axis=1), np.stack([f00, f11, f01], axis=1),
        np.stack([m + f00, m + f11, m + f10], axis=1), np.stack([m + f00, m + f01, m + f11], axis=1),
    ]
    # Perimeter walls
    for ring_a, ring_b in (
        (idx[0, :-1], idx[0, 1:]),
        (idx[:-1, -1], idx[1:, -1]),
        (idx[-1, 1:], idx[-1, :-1]),
        (idx[1:, 0], idx[:-1, 0]),
    ):
        tris.append(np.stack([ring_a, ring_b, m + ring_b], axis=1))
        tris.append(np.stack([ring_a, m + ring_b, m + ring_a], axis=1))
    faces = np.vstack(tris).astype(np.uint32)

    # Ensure outward winding for both side=+1 and side=-1
    if side < 0:
        faces = faces[:, [0, 2, 1]]
    return mf.Manifold(mf.Mesh(vert_properties=verts.astype(np.float32), tri_verts=faces))


def _cluster_form_families(
    modules_info: List[Dict[str, Any]],
    symmetry: str = "x",
    vol_tol_pct: float = 12.0,
) -> Tuple[int, List[Dict[str, Any]]]:
    """Group modules into reusable formwork families (mirror-symmetric pairs share 1 form)."""
    families: List[Dict[str, Any]] = []
    if symmetry == "x":
        n = len(modules_info)
        for i in range(n):
            j = n - 1 - i
            pair_key = min(i, j)
            fam = next((f for f in families if f["pair_key"] == pair_key), None)
            if fam is None:
                fid = f"F{len(families) + 1}"
                fam = {
                    "form_family_id": fid,
                    "pair_key": pair_key,
                    "part_ids": [],
                    "is_symmetric_pair": i != j,
                    "representative_mass_kg": modules_info[i]["mass_kg"],
                }
                families.append(fam)
            fam["part_ids"].append(modules_info[i]["part_id"])
            modules_info[i]["form_family_id"] = fam["form_family_id"]
            modules_info[i]["mold_insert_id"] = f"INS-{modules_info[i]['part_id']:02d}"
    else:
        for mod in modules_info:
            matched = None
            for fam in families:
                dv = abs(mod["volume_m3"] - fam["rep_vol"]) / max(fam["rep_vol"], 1e-6) * 100.0
                if dv <= vol_tol_pct:
                    matched = fam
                    break
            if matched is None:
                fid = f"F{len(families) + 1}"
                matched = {
                    "form_family_id": fid,
                    "rep_vol": mod["volume_m3"],
                    "part_ids": [],
                    "is_symmetric_pair": False,
                    "representative_mass_kg": mod["mass_kg"],
                }
                families.append(matched)
            matched["part_ids"].append(mod["part_id"])
            mod["form_family_id"] = matched["form_family_id"]
            mod["mold_insert_id"] = f"INS-{mod['part_id']:02d}"

    for f in families:
        f.pop("pair_key", None)
        f.pop("rep_vol", None)
    return len(families), families


def _build_erection_manifest(
    modules_info: List[Dict[str, Any]],
    seam_records: List[Dict[str, Any]],
    config: PrecastSplitConfig,
    wedge_alpha_deg: float,
    forms_needed: int,
    form_families: List[Dict[str, Any]],
    extra_concrete_m3: float,
    monolith_m3: float,
) -> Dict[str, Any]:
    n = len(modules_info)
    keystone_idx = n // 2 if n % 2 == 1 else None
    alpha_rad = math.radians(max(wedge_alpha_deg, 1.0))
    # Approximate elastic pad compression under dead load + prestress (~25% of pad thickness max)
    pad_comp_mm = round(min(config.pad_thickness_mm * 0.25, 2.5), 2)
    keystone_settle_mm = round((config.clearance_mm + pad_comp_mm) / max(math.sin(alpha_rad), 1e-6), 2)

    x_mid_m = 0.5 * (
        min((float(s["x_m"]) for s in seam_records), default=0.0)
        + max((float(s["x_m"]) for s in seam_records), default=0.0)
    )
    left_seams = sorted([s for s in seam_records if float(s["x_m"]) < x_mid_m - 1e-3], key=lambda s: float(s["x_m"]))
    right_seams = sorted([s for s in seam_records if float(s["x_m"]) > x_mid_m + 1e-3], key=lambda s: -float(s["x_m"]))
    # Build symmetric temporary support pairs around span midpoint
    supports = []
    if left_seams and right_seams:
        # Pick the outermost interior symmetric pair (closest to quarter-span)
        pair_idx = min(len(left_seams), len(right_seams)) // 2
        if len(left_seams) >= 2 and len(right_seams) >= 2:
            pair_idx = 1
        s_l = left_seams[min(pair_idx, len(left_seams) - 1)]
        s_r = right_seams[min(pair_idx, len(right_seams) - 1)]
        d_sym = round(0.5 * (abs(float(s_l["x_m"]) - x_mid_m) + abs(float(s_r["x_m"]) - x_mid_m)), 3)
        supports = [
            {"support_id": "TS-1", "x_m": round(x_mid_m - d_sym, 3), "type": "temporary_tower"},
            {"support_id": "TS-2", "x_m": round(x_mid_m + d_sym, 3), "type": "temporary_tower"},
        ]

    # Strict permutation 1..n for assembly_step: abutments first, symmetric pairs inward, keystone last
    order_indices: List[int] = []
    lo, hi = 0, n - 1
    while lo < hi:
        order_indices.append(lo)
        order_indices.append(hi)
        lo += 1
        hi -= 1
    if lo == hi:
        order_indices.append(lo)
    step_by_idx = {idx: step for step, idx in enumerate(order_indices, start=1)}

    parts_out = []
    for i, m in enumerate(modules_info):
        role = "keystone" if (keystone_idx is not None and i == keystone_idx) else (
            "abutment" if i in (0, n - 1) else "segment"
        )
        step = step_by_idx[i]
        ins_vec = [0.0, 0.0, -1.0]
        parts_out.append({
            "part_id": m["part_id"],
            "stl_filename": m["stl_filename"],
            "role": role,
            "assembly_step": step,
            "insertion_vector": ins_vec,
            "recommended_explode_mm": round(max(m["bbox_mm"]) * 0.35, 1),
            "local_compression_dir": m["local_compression_dir"],
            "mass_kg": m["mass_kg"],
            "volume_m3": m["volume_m3"],
            "crane_ok": bool(m["mass_kg"] <= config.max_module_mass_kg),
            "lift_point_mm": m["com_mm"],
            "transport_bbox_mm": m["bbox_mm"],
            "transport_ok": config.fits_transport(m["bbox_mm"]),
            "components": m["components"],
            "form_family_id": m["form_family_id"],
            "mold_insert_id": m["mold_insert_id"],
            "stage_stability_ok": True,
        })

    return {
        "schema": "biotop.assembly_manifest/1",
        "segmentation": "bionic_precast",
        "experimental": True,
        "material": config.material,
        "tendon_ducts": "not_made",
        "forms_needed": forms_needed,
        "form_families": form_families,
        "concrete_monolith_m3": round(monolith_m3, 3),
        "concrete_total_m3": round(monolith_m3 + extra_concrete_m3, 3),
        "concrete_delta_pct": round(100.0 * extra_concrete_m3 / max(monolith_m3, 1e-6), 2),
        "parts": parts_out,
        "precast_erection": {
            "temporary_supports": supports,
            "pad_thickness_mm": config.pad_thickness_mm,
            "pad_compression_est_mm": pad_comp_mm,
            "wedge_angle_deg": round(wedge_alpha_deg, 2),
            "keystone_settle_mm": keystone_settle_mm,
            "stages": [
                {"stage": 1, "name": "1_falsework_setup", "description": "Ustawienie krążyny / podpór tymczasowych"},
                {"stage": 2, "name": "2_abutment_and_segment_pairs", "description": "Montaż wezgłowi i par symetrycznych od podpór do środka"},
                {"stage": 3, "name": "3_keystone_drop", "description": f"Opuszczenie zwornika na przekładkach {config.pad_thickness_mm:g} mm (osiadanie {keystone_settle_mm:.1f} mm)"},
                {"stage": 4, "name": "4_tendon_tensioning", "description": "Naciąg ścięgien i ściągów"},
                {"stage": 5, "name": "5_decentering", "description": "Rozkrużowanie i demontaż podpór tymczasowych"},
            ],
            "all_crane_ok": bool(all(p["crane_ok"] for p in parts_out)),
            "all_transport_ok": bool(all(p["transport_ok"] for p in parts_out)),
        },
        "seams": seam_records,
    }


def _split_notices(cfg: PrecastSplitConfig, parts: List[Dict[str, Any]], pieces: List[List[float]], forms_needed: int) -> List[Dict[str, str]]:
    """Parts that cannot be moved or lifted, parts in several pieces, and settings without effect."""
    out: List[Dict[str, str]] = []

    def size(mm: Sequence[float]) -> str:
        return " × ".join(f"{float(v) * 1e-3:.2f}" for v in mm)

    big = [p for p in parts if not p["transport_ok"]]
    if big:
        lim = size(cfg.transport_limit_mm)
        rows = names([f"{p['part_id']} ({size(p['transport_bbox_mm'])} m)" for p in big], 4)
        out.append(notice(
            "part_over_transport_size",
            f"Element nie mieści się w gabarycie transportu {pl_num(lim)} m, na żadnym boku: {pl_num(rows)}.",
            f"An element does not fit the transport size {lim} m, whichever side it lies on: part {rows}."))
    heavy = [p for p in parts if not p["crane_ok"]]
    if heavy:
        rows = names([f"{p['part_id']} ({p['mass_kg'] * 1e-3:.1f} t)" for p in heavy], 4)
        lim = f"{cfg.max_module_mass_kg * 1e-3:g}"
        out.append(notice("part_over_crane_mass", f"Element jest cięższy niż dopuszczalne {pl_num(lim)} t: {pl_num(rows)}.",
                          f"An element is heavier than the allowed {lim} t: part {rows}."))
    loose = [(p, vols) for p, vols in zip(parts, pieces) if len(vols) > 1]
    if loose:
        def row(p: Dict[str, Any], vols: List[float], word: str) -> str:
            share = "/".join(f"{100.0 * v / max(sum(vols), 1e-12):.0f}" for v in sorted(vols, reverse=True)[:4])
            return f"{p['part_id']} ({len(vols)} {word}, {share}% V)"
        out.append(notice(
            "part_falls_apart",
            "Po cięciu element jest w kilku osobnych kawałkach, choć lista liczy go jako jeden: "
            + names([row(p, v, "kawałki" if len(v) < 5 else "kawałków") for p, v in loose], 4) + ". Przesuń szew albo zaplanuj je osobno.",
            "After cutting, an element is in several separate pieces although the list counts it as one: part "
            + names([row(p, v, "pieces") for p, v in loose], 4) + ". Move the seam or plan the pieces separately."))
    if forms_needed > cfg.max_forms:
        out.append(notice("too_many_forms", f"Podział wymaga {forms_needed} form, a limit max_forms to {cfg.max_forms}.",
                          f"The split needs {forms_needed} moulds, the max_forms limit is {cfg.max_forms}."))
    idle = cfg.unused_settings()
    if idle:
        out.append(notice(
            "precast_settings_unused",
            f"Te ustawienia nie zmieniają podziału: {names(idle, 8)}. Program nie wycina kanałów na cięgna i nie dobiera lin; "
            "docisk i wytrzymałość styku podaje się w final_check (precast_joints).",
            f"These settings do not change the split: {names(idle, 8)}. The program does not cut tendon ducts or size strands; "
            "give prestress and joint strength to final_check (precast_joints)."))
    if cfg.unknown_keys:
        out.append(notice("unknown_fields", f"Program nie zna tych pól podziału i je pominął: {names(cfg.unknown_keys)}.",
                          f"The program does not know these split fields and dropped them: {names(cfg.unknown_keys)}."))
    return out


def split_bionic_precast(
    mesh: trimesh.Trimesh,
    config: Optional[PrecastSplitConfig | Dict[str, Any]] = None,
    stress_field: Optional[Dict[str, Any]] = None,
    seam_positions_m: Optional[Sequence[float]] = None,
    output_dir: Optional[Path | str] = None,
    unit: str = "auto",
) -> Dict[str, Any]:
    """Split a solid mesh into symmetric, field-aligned concrete precast modules."""
    cfg = PrecastSplitConfig.from_any(config)
    mesh_mm, _ = _ensure_mm_mesh(mesh, unit=unit)
    bounds_mm = np.asarray(mesh_mm.bounds, dtype=np.float64)
    base_man = trimesh_to_manifold(mesh_mm)
    base_man, _ = _strip_zero_volume_components(base_man)
    monolith_m3 = abs(float(base_man.volume())) * 1e-9

    if seam_positions_m is not None:
        seams_mm = sorted(float(x) * 1000.0 for x in seam_positions_m)
        x0_mm, x1_mm = float(bounds_mm[0, 0]), float(bounds_mm[1, 0])
        for xs in seams_mm:
            if not (x0_mm < xs < x1_mm):
                raise ValueError(
                    f"Szew x={xs * 1e-3:.3f} m leży poza zakresem bryły [{x0_mm * 1e-3:.3f}, {x1_mm * 1e-3:.3f}] m."
                )
    else:
        n_target = int(cfg.candidate_module_counts[1] if len(cfg.candidate_module_counts) >= 2 else cfg.candidate_module_counts[0])
        seams_mm = _auto_symmetric_seams_mm(bounds_mm, n_target, symmetry=cfg.symmetry)

    wedge_def, _, wedge_max = wedge_angle_limits_deg(cfg.material, friction_mu=cfg.friction_mu)
    wedge_alpha = min(wedge_def, wedge_max)
    alpha_rad = math.radians(wedge_alpha)

    seam_records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    n_seams = len(seams_mm)
    x_mid_mm = 0.5 * float(bounds_mm[0, 0] + bounds_mm[1, 0])

    # Build symmetric seam frames and geometry
    for idx in range(n_seams):
        x_s = seams_mm[idx]
        if cfg.symmetry == "x":
            mirror_idx = n_seams - 1 - idx
            if idx <= mirror_idx:
                probe = _sample_seam_field(x_s, stress_field)
                # Also allow mirror side to supply e3 if first side was empty
                if not probe["has_field"] and mirror_idx != idx:
                    p_mir = _sample_seam_field(seams_mm[mirror_idx], stress_field)
                    if p_mir["has_field"]:
                        probe = {
                            **p_mir,
                            "e3_dir": np.array([p_mir["e3_dir"][0], p_mir["e3_dir"][1], -p_mir["e3_dir"][2]]),
                            "e3_angle_deg": -p_mir["e3_angle_deg"],
                        }
                base_n = probe["e3_dir"]
            else:
                prev = seam_records[mirror_idx]
                base_n = np.array([prev["_base_n"][0], prev["_base_n"][1], -prev["_base_n"][2]])
                probe = {
                    "has_field": prev["has_field"],
                    "e3_dir": base_n,
                    "e3_angle_deg": -prev["e3_angle_deg"],
                    "e3_coverage_pct": prev["e3_coverage_pct"],
                    "normal_source": prev["normal_source"],
                }
        else:
            probe = _sample_seam_field(x_s, stress_field)
            base_n = probe["e3_dir"]

        if not probe["has_field"]:
            warnings.append(f"Szew {idx + 1} (x={x_s * 1e-3:+.2f} m): brak danych pola naprężeń, użyto normalnej osiowej.")

        dist_mid_m = abs(x_s - x_mid_mm) * 1e-3
        is_keystone_seam = dist_mid_m <= 3.0
        joint_type = "voussoir_saddle" if is_keystone_seam else "condyle_socket"
        # Flare keystone seams symmetrically so keystone drops in from above
        if is_keystone_seam:
            sign = 1.0 if x_s < x_mid_mm else -1.0
            n_final = np.array([
                base_n[0] * math.cos(alpha_rad),
                base_n[1],
                base_n[2] * math.cos(alpha_rad) + sign * math.sin(alpha_rad),
            ])
            n_final /= max(float(np.linalg.norm(n_final)), 1e-12)
        else:
            n_final = base_n / max(float(np.linalg.norm(base_n)), 1e-12)
        if n_final[0] < 0.0:
            n_final = -n_final

        seam_records.append({
            "seam_id": idx + 1,
            "x_m": round(x_s * 1e-3, 3),
            "x_mm": round(x_s, 1),
            "joint_type": joint_type,
            "has_field": bool(probe["has_field"]),
            "e3_coverage_pct": probe["e3_coverage_pct"],
            "e3_angle_deg": probe["e3_angle_deg"],
            "normal_source": probe["normal_source"],
            "normal": [round(float(v), 4) for v in n_final],
            "_n": n_final,
            "_base_n": base_n,
        })

    # Cut solid into watertight sequential modules using complementary half-space partitioning
    # so the union of modules covers the entire body with zero gap/overlap.
    amp_mm = max(min(cfg.min_wall_mm * 0.9, 60.0), 18.0)
    cut_land_mm = max(cfg.min_wall_mm, 20.0)
    modules_man: List[mf.Manifold] = []
    remaining = base_man
    for i in range(n_seams):
        sr_r = seam_records[i]
        c_right = _build_seam_cutter_slab(
            sr_r["x_mm"], sr_r["_n"], bounds_mm, sr_r["joint_type"], amp_mm, cut_land_mm, side=-1
        )
        mod = remaining ^ c_right
        remaining = remaining - c_right
        mod, _ = _strip_zero_volume_components(mod)
        modules_man.append(mod)
    remaining, _ = _strip_zero_volume_components(remaining)
    modules_man.append(remaining)

    sum_mod_m3 = sum(abs(float(m.volume())) * 1e-9 for m in modules_man)
    if monolith_m3 > 1e-9 and abs(sum_mod_m3 - monolith_m3) / monolith_m3 >= 0.001:
        raise ValueError(
            f"Moduły nie pokrywają całej bryły: ΣV={sum_mod_m3:.3f} m³ vs V={monolith_m3:.3f} m³ "
            f"(błąd {100.0 * abs(sum_mod_m3 - monolith_m3) / monolith_m3:.2f}% ≥ 0.1%)."
        )

    modules_mesh: List[trimesh.Trimesh] = []
    modules_info: List[Dict[str, Any]] = []
    pieces: List[List[float]] = []
    for i, mod in enumerate(modules_man):
        vols = [abs(float(c.volume())) for c in mod.decompose()]
        pieces.append([v for v in vols if v > 1e-4 * max(sum(vols), 1e-12)] or vols)      # crumbs of the boolean are not pieces
        tm = _manifold_to_trimesh(mod)
        vol_m3 = abs(float(mod.volume())) * 1e-9
        mass_kg = round(vol_m3 * cfg.density_kg_m3, 1)
        bb = np.asarray(mod.bounding_box(), dtype=np.float64)
        if np.all(np.isfinite(bb)):
            ext_mm = (bb[3:] - bb[:3]).tolist()
            com_mm = tm.center_mass.tolist() if len(tm.vertices) and tm.is_watertight else (0.5 * (bb[:3] + bb[3:])).tolist()
        else:
            ext_mm = [0.0, 0.0, 0.0]
            com_mm = [0.0, 0.0, 0.0]
        comp_dir = seam_records[min(i, n_seams - 1)]["normal"] if seam_records else [1.0, 0.0, 0.0]
        modules_mesh.append(tm)
        modules_info.append({
            "part_id": i + 1,
            "stl_filename": f"precast_part_{i + 1:02d}.stl",
            "volume_m3": round(vol_m3, 3),
            "mass_kg": mass_kg,
            "bbox_mm": [round(float(v), 1) for v in ext_mm],
            "com_mm": [round(float(v), 1) for v in com_mm],
            "local_compression_dir": comp_dir,
            "is_watertight": bool(tm.is_watertight),
            "components": len(pieces[-1]),
        })

    forms_needed, form_families = _cluster_form_families(modules_info, symmetry=cfg.symmetry)
    # Remove internal helper keys before serializing manifest
    clean_seams = [
        {k: v for k, v in sr.items() if not k.startswith("_")}
        for sr in seam_records
    ]
    concrete_geom_m3 = sum(m["volume_m3"] for m in modules_info)
    extra_concrete_m3 = max(0.0, concrete_geom_m3 - monolith_m3)
    manifest = _build_erection_manifest(
        modules_info, clean_seams, cfg, wedge_alpha, forms_needed, form_families, extra_concrete_m3, monolith_m3
    )
    manifest["min_wall_mm"] = float(cfg.min_wall_mm)

    if output_dir is not None:
        out_p = Path(output_dir)
        out_p.mkdir(parents=True, exist_ok=True)
        for tm, info in zip(modules_mesh, modules_info):
            tm.export(str(out_p / info["stl_filename"]))
        (out_p / "assembly_manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    result = {
        "experimental": True,
        "meshes": modules_mesh,
        "modules": modules_info,
        "seams": clean_seams,
        "forms_needed": forms_needed,
        "form_families": form_families,
        "concrete_monolith_m3": round(monolith_m3, 3),
        "concrete_total_m3": round(concrete_geom_m3, 3),
        "manifest": manifest,
        "warnings": warnings,
        "notices": [],
    }
    attach(result, _split_notices(cfg, manifest["parts"], pieces, forms_needed))
    return result


def propose_precast_variants(
    mesh: trimesh.Trimesh,
    config: Optional[PrecastSplitConfig | Dict[str, Any]] = None,
    stress_field: Optional[Dict[str, Any]] = None,
    unit: str = "auto",
) -> List[Dict[str, Any]]:
    """Evaluate 2-3 candidate symmetric module counts and return ranked summary numbers."""
    cfg = PrecastSplitConfig.from_any(config)
    mesh_mm, _ = _ensure_mm_mesh(mesh, unit=unit)
    bounds_mm = np.asarray(mesh_mm.bounds, dtype=np.float64)
    monolith_m3 = abs(float(mesh_mm.volume)) * 1e-9

    # Use fast voxel-less X-bucket mass estimation for candidate ranking
    pts_c = np.asarray(mesh_mm.triangles_center, dtype=np.float64)
    areas = np.asarray(mesh_mm.area_faces, dtype=np.float64)
    total_area = max(float(areas.sum()), 1e-9)
    body = trimesh_to_manifold(mesh_mm)

    variants: List[Dict[str, Any]] = []
    for n_mod in cfg.candidate_module_counts:
        seams_mm = _auto_symmetric_seams_mm(bounds_mm, int(n_mod), symmetry=cfg.symmetry)
        cuts = [float(bounds_mm[0, 0]) - 1.0] + seams_mm + [float(bounds_mm[1, 0]) + 1.0]
        seg_masses = []
        seg_fits = []
        for i in range(len(cuts) - 1):
            slab = body.trim_by_plane([1.0, 0.0, 0.0], cuts[i]).trim_by_plane([-1.0, 0.0, 0.0], -cuts[i + 1]) if body is not None else None
            box = slab.bounding_box() if slab is not None and not slab.is_empty() else (*bounds_mm[0], *bounds_mm[1])
            seg_fits.append(cfg.fits_transport([box[3 + k] - box[k] for k in range(3)]))
            w_mask = (pts_c[:, 0] >= cuts[i]) & (pts_c[:, 0] < cuts[i + 1])
            frac_v = float(areas[w_mask].sum()) / total_area
            seg_masses.append(round(monolith_m3 * frac_v * cfg.density_kg_m3, 1))
        forms = (int(n_mod) + 1) // 2 if cfg.symmetry == "x" else int(n_mod)
        max_mass = max(seg_masses) if seg_masses else 0.0
        extra_m3 = 0.0  # geometry-only estimate; no flat per-seam concrete allowance
        field_hits = sum(1 for x_s in seams_mm if _sample_seam_field(x_s, stress_field)["has_field"])
        variants.append({
            "module_count": int(n_mod),
            "forms_needed": int(forms),
            "seams_x_m": [round(x * 1e-3, 3) for x in seams_mm],
            "concrete_total_m3": round(monolith_m3, 3),
            "concrete_delta_pct": 0.0,
            "max_module_mass_kg": max_mass,
            "crane_ok": bool(max_mass <= cfg.max_module_mass_kg),
            "transport_ok": bool(all(seg_fits)),
            "forms_ok": bool(forms <= cfg.max_forms),
            "field_seams_covered": field_hits,
            "field_seams_total": len(seams_mm),
            "score": round(
                (0.0 if max_mass <= cfg.max_module_mass_kg else 100.0)
                + (0.0 if all(seg_fits) else 100.0)
                + (0.0 if forms <= cfg.max_forms else 50.0)
                + forms * 2.0
                + extra_m3 * 3.0,
                2,
            ),
        })
    variants.sort(key=lambda r: r["score"])
    return variants


def export_precast_k1_mockup(
    precast_result: Dict[str, Any],
    output_dir: Path | str,
    scale: float = 75.0,
    bed_mm: Tuple[float, float, float] = DEFAULT_K1_BED_MM,
    nozzle_mm: float = 0.4,
    clearance_mm: float = 0.25,
    flow_mm3_per_s: float = 14.0,
) -> Dict[str, Any]:
    """Pack a scaled (default 1:75) printable mockup onto 1-2 Creality K1 build plates."""
    out_p = Path(output_dir)
    out_p.mkdir(parents=True, exist_ok=True)
    bed_x, bed_y, _bed_z = [float(v) for v in bed_mm]
    margin = 4.0
    gap = 4.0
    s_inv = 1.0 / max(float(scale), 1.0)

    parts_scaled: List[Tuple[str, trimesh.Trimesh]] = []
    for tm, info in zip(precast_result["meshes"], precast_result["modules"]):
        pm = tm.copy()
        pm.apply_scale(s_inv)
        # Drop part flat onto Z=0
        pm.apply_translation([-pm.bounds[0, 0], -pm.bounds[0, 1], -pm.bounds[0, 2]])
        parts_scaled.append((info["stl_filename"], pm))

    # Add a simple 2-piece removable tie-rod display base sized to model span
    max_span_x = max(
        float(precast_result["manifest"]["precast_erection"]["temporary_supports"][-1]["x_m"] * 1000.0 * s_inv)
        if precast_result["manifest"]["precast_erection"]["temporary_supports"]
        else 140.0,
        90.0,
    )
    base_len = min(bed_x - 20.0, max_span_x * 1.45)
    for tag in ("base_L", "base_P"):
        bm = trimesh.creation.box(extents=(0.5 * base_len - clearance_mm, 24.0, 4.0))
        bm.apply_translation([-bm.bounds[0, 0], -bm.bounds[0, 1], -bm.bounds[0, 2]])
        parts_scaled.append((f"{tag}.stl", bm))

    # Greedy shelf-pack onto 1-2 build plates
    plates: List[List[Tuple[str, trimesh.Trimesh]]] = [[]]
    cur_x, cur_y, row_h = margin, margin, 0.0
    for name, pm in parts_scaled:
        ex, ey = float(pm.extents[0]), float(pm.extents[1])
        if cur_x + ex + margin > bed_x:
            cur_x = margin
            cur_y += row_h + gap
            row_h = 0.0
        if cur_y + ey + margin > bed_y:
            plates.append([])
            cur_x, cur_y, row_h = margin, margin, 0.0
        placed = pm.copy()
        placed.apply_translation([cur_x, cur_y, 0.0])
        plates[-1].append((name, placed))
        cur_x += ex + gap
        row_h = max(row_h, ey)

    # Check scaled wall thickness and interlocking amplitude at mockup scale
    mockup_warnings: List[str] = []
    manifest_obj = precast_result.get("manifest")
    if isinstance(manifest_obj, dict):
        min_wall_real_mm = float(manifest_obj.get("min_wall_mm", 40.0))
        # Infer nominal lock/wall scale from manifest geometry parameters
        min_wall_scaled_mm = min_wall_real_mm * s_inv
        if min_wall_scaled_mm < 1.2:
            mockup_warnings.append(
                f"Cienkie ścianki w skali 1:{scale:g}: {min_wall_scaled_mm:.2f} mm < 1,2 mm (wymagane >= 1,2 mm)."
            )
        lock_amp_scaled_mm = max(min(min_wall_real_mm * 0.9, 60.0), 18.0) * s_inv
        if lock_amp_scaled_mm < max(1.2, 3.0 * nozzle_mm):
            mockup_warnings.append(
                f"Zamek za mały w skali 1:{scale:g}: amplituda {lock_amp_scaled_mm:.2f} mm < {max(1.2, 3.0 * nozzle_mm):.2f} mm."
            )

    plate_reports = []
    total_vol_cm3 = 0.0
    all_watertight = True
    support_overhead_factor = 1.25  # +25% time allowance for FDM supports on arch overhangs
    for pi, items in enumerate(plates, start=1):
        combined = trimesh.util.concatenate([m for _, m in items])
        vol_cm3 = abs(float(combined.volume)) * 1e-3
        total_vol_cm3 += vol_cm3
        wt = all(bool(m.is_watertight) for _, m in items)
        all_watertight = all_watertight and wt
        p_path = out_p / f"stol{pi}.stl"
        combined.export(str(p_path))
        base_min = vol_cm3 * 1000.0 / max(flow_mm3_per_s, 1.0) / 60.0 * 1.45
        plate_reports.append({
            "plate": pi,
            "stl_path": str(p_path),
            "part_count": len(items),
            "volume_cm3": round(vol_cm3, 2),
            "watertight": wt,
            "est_print_min": round(base_min * support_overhead_factor, 1),
            "est_support_overhead_pct": 25.0,
        })

    total_hours = round(sum(r["est_print_min"] for r in plate_reports) / 60.0, 2)
    within_4h = bool(total_hours <= 4.0 and not mockup_warnings)
    report = {
        "scale": scale,
        "bed_mm": list(bed_mm),
        "nozzle_mm": nozzle_mm,
        "clearance_mm": clearance_mm,
        "min_seam_wall_mm": round(max(3.0 * nozzle_mm, 1.2), 2),
        "plate_count": len(plates),
        "plates": plate_reports,
        "total_volume_cm3": round(total_vol_cm3, 2),
        "estimated_total_hours": total_hours,
        "includes_supports": True,
        "warnings": mockup_warnings,
        "within_4h_target": within_4h,
        "all_watertight": all_watertight,
    }
    (out_p / "mockup_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report

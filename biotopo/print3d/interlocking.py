"""D8 "Splitter 2.0": self-wedging / topologically interlocking joints for `print_3d`.

Round 1: `voussoir_wedge` (+ keystone), `osteomorphic_tia`, `condyle_tendon`,
`split_trigger="intentional_modular"`, FEM tensor field sampling (`.biotop.field.npz`),
`joinery_target` (`direct_print` / `segmented_formwork`), kinematic assembly verification
and the `assembly_manifest.json` contract ("Keystone Drop & Tendon Lock").
Round 2: `tapered_dovetail` (undercut sliding lock, Morse taper, snap detent) and `branch_bayonet`
(cuts across the local axis of a branch / `skeleton`, conical stud with a 60 deg twist lock).

Conventions (all lengths in mm):
- `insertion_vector` is the unit direction of the LAST TRANSLATION of a module, i.e. it points
  from the exploded pose towards the seated pose. Exploded pose = seated pose - explode * insertion_vector.
- `twist_lock` (branch_bayonet): after that translation the module is turned by `angle_deg` about `axis`
  (right-hand rule, through `axis_point_mm`) into its seated pose; the exploded pose is therefore the
  seated pose turned back by `-angle_deg` and then moved by `-explode * insertion_vector`.
- `local_compression_dir` is an (unsigned, sign-continuous) unit axis of the local compression flow e3.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np

from biotopo.engine.precision import trimesh_to_manifold

SPLIT_TRIGGERS: Tuple[str, ...] = ("bed_overflow", "intentional_modular")
JOINERY_TARGETS: Tuple[str, ...] = ("direct_print", "segmented_formwork")
INTERLOCKING_STYLES: Tuple[str, ...] = (
    "voussoir_wedge", "osteomorphic_tia", "condyle_tendon", "tapered_dovetail", "branch_bayonet",
)
ROUND2_STYLES: Tuple[str, ...] = ("tapered_dovetail", "branch_bayonet")
MODULE_ROLES: Tuple[str, ...] = ("abutment", "segment", "keystone")
MANIFEST_SCHEMA = "biotop.assembly_manifest/1"
MANIFEST_FILENAME = "assembly_manifest.json"
MIN_TARGET_MODULES = 2
MAX_TARGET_MODULES = 15
DEFAULT_TENDON_DIAMETER_MM = 4.5

_INTERLOCKING_ALIASES = {
    "voussoir": "voussoir_wedge",
    "wedge": "voussoir_wedge",
    "keystone": "voussoir_wedge",
    "osteomorphic": "osteomorphic_tia",
    "tia": "osteomorphic_tia",
    "condyle": "condyle_tendon",
    "tendon": "condyle_tendon",
    # NOTE: plain "dovetail" stays the legacy `organic_dovetail` seam (splitter aliases).
    "tapered": "tapered_dovetail",
    "sliding_dovetail": "tapered_dovetail",
    "morse": "tapered_dovetail",
    "bayonet": "branch_bayonet",
    "twist_lock": "branch_bayonet",
}

_REQUIRED_PART_FIELDS: Tuple[str, ...] = (
    "part_id",
    "stl_filename",
    "role",
    "assembly_step",
    "insertion_vector",
    "recommended_explode_mm",
    "local_compression_dir",
)


# --------------------------------------------------------------------------------------
# Option normalisation (never a silent fallback for D8 options)
# --------------------------------------------------------------------------------------


class SeamNotPossible(ValueError, RuntimeError):
    """The body cannot be cut there: an answer for the user (HTTP 422), not a program failure."""

    def __init__(self, seam: int, missed: bool = False) -> None:
        pl = "nie trafia w materiał" if missed else "nie rozdziela jej na dwie części: po jednej stronie nie zostaje materiał"
        en = "misses the material" if missed else "does not separate it into two parts: no material is left on one side"
        super().__init__(
            f"Tego podziału nie da się zrobić na tej bryle: szew {seam} {pl}. Wybierz inny styl, np. falę bioniczną, tryb Auto albo inną liczbę modułów. "
            f"/ This body cannot be split this way: seam {seam} {en}. Choose another style, e.g. the bionic wave, Auto, or another number of modules.")


def resolve_interlocking_style(style: Optional[str]) -> Optional[str]:
    """Return the D8 style name, or None when `style` is not a D8 style (legacy styles are resolved elsewhere)."""
    s = str(style or "").strip().lower()
    s = _INTERLOCKING_ALIASES.get(s, s)
    return s if s in INTERLOCKING_STYLES else None


def normalize_split_trigger(trigger: Optional[str]) -> str:
    s = str(trigger or "bed_overflow").strip().lower()
    if s not in SPLIT_TRIGGERS:
        raise ValueError(f"Nieznany split_trigger={trigger!r}; dozwolone: {', '.join(SPLIT_TRIGGERS)}.")
    return s


def normalize_joinery_target(target: Optional[str]) -> Optional[str]:
    if target is None:
        return None
    s = str(target).strip().lower()
    if s not in JOINERY_TARGETS:
        raise ValueError(f"Nieznany joinery_target={target!r}; dozwolone: {', '.join(JOINERY_TARGETS)}.")
    return s


def plan_modular_cuts(
    extents_mm: Sequence[float],
    target_modules: Optional[int] = None,
    grid_divisions: Optional[Sequence[int]] = None,
    min_modules: int = MIN_TARGET_MODULES,
    max_parts: int = 36,
) -> List[int]:
    """Translate `target_modules` / `grid_divisions` into per-axis slab counts [nx, ny, nz].

    `target_modules` (2..15) divides the longest axis; `grid_divisions=(a, b)` divides the two longest
    axes (in X<Y<Z order). Validation happens before any geometry is built.
    """
    ext = [float(v) for v in extents_mm]
    if len(ext) != 3 or not all(math.isfinite(v) and v > 0.0 for v in ext):
        raise ValueError(f"Nieprawidłowe wymiary modelu extents_mm={extents_mm!r}.")
    if target_modules is not None and grid_divisions is not None:
        raise ValueError("Podaj target_modules albo grid_divisions, nie oba naraz.")
    cuts = [1, 1, 1]
    if grid_divisions is not None:
        try:
            a, b = (int(grid_divisions[0]), int(grid_divisions[1]))
            exact = len(grid_divisions) == 2 and float(grid_divisions[0]) == a and float(grid_divisions[1]) == b
        except (TypeError, ValueError, IndexError):
            exact = False
            a = b = 0
        if not exact or a < 1 or b < 1 or a > MAX_TARGET_MODULES or b > MAX_TARGET_MODULES:
            raise ValueError(
                f"grid_divisions={grid_divisions!r} musi być parą liczb całkowitych (a, b) z zakresu 1..{MAX_TARGET_MODULES}."
            )
        if a * b < 2 or a * b > int(max_parts):
            raise ValueError(f"grid_divisions={grid_divisions!r} daje {a * b} modułów; dozwolone 2..{int(max_parts)}.")
        plane_axes = sorted(sorted(range(3), key=lambda i: -ext[i])[:2])
        cuts[plane_axes[0]] = a
        cuts[plane_axes[1]] = b
        return cuts
    if target_modules is None:
        raise ValueError("split_trigger='intentional_modular' wymaga target_modules (int) albo grid_divisions (a, b).")
    try:
        whole = (not isinstance(target_modules, bool)) and math.isfinite(float(target_modules)) \
            and float(target_modules) == int(target_modules)
    except (TypeError, ValueError, OverflowError):
        whole = False
    if not whole:
        raise ValueError(f"target_modules={target_modules!r} musi być liczbą całkowitą.")
    n = int(target_modules)
    if n < int(min_modules) or n > MAX_TARGET_MODULES:
        raise ValueError(f"target_modules={n} poza zakresem {int(min_modules)}..{MAX_TARGET_MODULES}.")
    cuts[int(np.argmax(ext))] = n
    return cuts


def adapt_bed_cuts(style: str, cuts: Sequence[int], extents_mm: Sequence[float]) -> Tuple[List[int], Optional[str]]:
    """Reshape bed-overflow slab counts to what a D8 joint family supports (chain or 2D grid).

    Chain styles keep the axis with the most slabs (voussoir_wedge needs >= 3 modules); osteomorphic_tia
    keeps at most two axes. Returns (cuts, note); the note says which bed cuts had to be dropped.
    """
    counts = [max(1, int(c)) for c in cuts]
    ext = [float(v) for v in extents_mm]
    order = sorted(range(3), key=lambda a: (-counts[a], -ext[a]))
    keep = 2 if style == "osteomorphic_tia" else 1
    out = [1, 1, 1]
    for a in order[:keep]:
        out[a] = counts[a]
    main = order[0]
    floor = 3 if style == "voussoir_wedge" else MIN_TARGET_MODULES
    if max(out) < floor:
        out[main] = floor
    out[main] = min(out[main], MAX_TARGET_MODULES)
    dropped = ["XYZ"[a] for a in range(3) if counts[a] > 1 and out[a] == 1]
    note = None
    if dropped:
        note = (
            f"split_style={style!r} dzieli model tylko w {keep} osi/osiach; pominięto cięcia stołu w osi "
            f"{', '.join(dropped)} — moduły mogą nie mieścić się na stole."
        )
    return out, note


# --------------------------------------------------------------------------------------
# Small vector helpers
# --------------------------------------------------------------------------------------

def _unit(v: Any, fallback: Optional[Sequence[float]] = None) -> np.ndarray:
    a = np.asarray(v, dtype=np.float64).reshape(-1)
    if a.shape[0] == 3 and np.all(np.isfinite(a)):
        n = float(np.linalg.norm(a))
        if n > 1e-9:
            return a / n
    if fallback is None:
        raise ValueError(f"Wektor {v!r} nie jest skończonym, niezerowym wektorem 3D.")
    return _unit(fallback)


def _vec3(v: Any) -> List[float]:
    return [round(float(x), 6) + 0.0 for x in np.asarray(v, dtype=np.float64).reshape(3)]


def recommended_explode_mm(gabarit_mm: float, feature_amplitude_mm: float = 0.0) -> float:
    """Explode distance for the "Rozstrzelone 3D" view: clamp(0.07*G, max(10, 2.5*A + 4), 50) [mm]."""
    g = float(gabarit_mm) if math.isfinite(float(gabarit_mm)) else 0.0
    a = max(0.0, float(feature_amplitude_mm)) if math.isfinite(float(feature_amplitude_mm)) else 0.0
    floor = max(10.0, 2.5 * a + 4.0)
    return round(float(min(50.0, max(0.07 * max(g, 0.0), floor))), 2)


# --------------------------------------------------------------------------------------
# assembly_manifest.json
# --------------------------------------------------------------------------------------

def build_assembly_manifest(
    parts: Sequence[Dict[str, Any]],
    *,
    project: str,
    split_style: str,
    split_trigger: str,
    joinery_target: Optional[str],
    clearance_mm: float,
    nozzle_mm: float,
    tendon_paths_mm: Optional[Sequence[Sequence[Sequence[float]]]] = None,
    tendon_radius_mm: Optional[float] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assemble the JSON-ready manifest (choreography for "Keystone Drop & Tendon Lock") and validate it."""
    out_parts: List[Dict[str, Any]] = []
    for p in parts:
        missing = [k for k in _REQUIRED_PART_FIELDS if k not in p]
        if missing:
            raise ValueError(f"assembly_manifest: część bez wymaganego pola: {', '.join(missing)}.")
        role = str(p["role"])
        entry: Dict[str, Any] = {
            "part_id": int(p["part_id"]),
            "label": str(p.get("label") or ("K" if role == "keystone" else int(p["part_id"]))),
            "stl_filename": str(p["stl_filename"]),
            "role": role,
            "assembly_step": int(p["assembly_step"]),
            "insertion_vector": _vec3(_unit(p["insertion_vector"])),
            "recommended_explode_mm": round(float(p["recommended_explode_mm"]), 2),
            "local_compression_dir": _vec3(_unit(p["local_compression_dir"])),
        }
        for opt in ("center_mm", "grid_index", "joint_kind", "feature_amplitude_mm", "number_mark", "tendon_anchor",
                    "seam_normal", "twist_lock", "parent_part_id", "snap_allowance_mm3", "snap_detent",
                    "min_seam_wall_mm"):
            if p.get(opt) is not None:
                entry[opt] = p[opt]
        out_parts.append(entry)
    out_parts.sort(key=lambda e: e["assembly_step"])

    manifest: Dict[str, Any] = {
        "schema": MANIFEST_SCHEMA,
        "units": "mm",
        "project": str(project),
        "split_style": str(split_style),
        "split_trigger": str(split_trigger),
        "joinery_target": joinery_target,
        "clearance_mm": round(float(clearance_mm), 3),
        "nozzle_mm": round(float(nozzle_mm), 3),
        "parts_count": len(out_parts),
        "assembly_order": [e["part_id"] for e in out_parts],
        "keystone_part_id": next((e["part_id"] for e in out_parts if e["role"] == "keystone"), None),
        "parts": out_parts,
    }
    if tendon_paths_mm:
        manifest["tendon_paths_mm"] = [
            [[round(float(c), 3) for c in pt] for pt in path] for path in tendon_paths_mm
        ]
        manifest["tendon_radius_mm"] = round(float(tendon_radius_mm or 0.0), 3)
    if extra:
        for k, v in extra.items():
            manifest.setdefault(k, v)
    validate_assembly_manifest(manifest)
    return manifest


def validate_assembly_manifest(manifest: Dict[str, Any]) -> Dict[str, Any]:
    """Check manifest invariants; raises ValueError naming the offending field. Returns the manifest."""
    if not isinstance(manifest, dict):
        raise ValueError("assembly_manifest: oczekiwano słownika.")
    if manifest.get("units") != "mm":
        raise ValueError(f"assembly_manifest.units={manifest.get('units')!r}; obsługiwane wyłącznie 'mm'.")
    parts = manifest.get("parts")
    if not isinstance(parts, list) or not parts:
        raise ValueError("assembly_manifest.parts: wymagana niepusta lista części.")
    n = len(parts)
    if "parts_count" in manifest and int(manifest["parts_count"]) != n:
        raise ValueError(f"assembly_manifest.parts_count={manifest['parts_count']} != liczba części {n}.")
    clearance = float(manifest.get("clearance_mm", 0.0) or 0.0)

    ids, steps, names = [], [], []
    for p in parts:
        if not isinstance(p, dict):
            raise ValueError("assembly_manifest.parts: każda część musi być słownikiem.")
        for key in _REQUIRED_PART_FIELDS:
            if key not in p:
                raise ValueError(f"assembly_manifest: część {p.get('part_id')!r} nie ma wymaganego pola '{key}'.")
        if p["role"] not in MODULE_ROLES:
            raise ValueError(f"assembly_manifest: role={p['role']!r} (część {p['part_id']!r}); dozwolone: {MODULE_ROLES}.")
        fname = str(p["stl_filename"])
        if not fname or os.path.basename(fname) != fname or fname in (".", "..") or "\\" in fname:
            raise ValueError(f"assembly_manifest: stl_filename={fname!r} musi być samą nazwą pliku.")
        step = p["assembly_step"]
        if isinstance(step, bool) or not isinstance(step, (int, np.integer)):
            raise ValueError(f"assembly_manifest: assembly_step={step!r} musi być liczbą całkowitą.")
        for key in ("insertion_vector", "local_compression_dir"):
            vec = np.asarray(p[key], dtype=np.float64).reshape(-1)
            if vec.shape[0] != 3 or not np.all(np.isfinite(vec)):
                raise ValueError(f"assembly_manifest: {key}={p[key]!r} (część {p['part_id']!r}) nie jest skończonym wektorem 3D.")
            norm = float(np.linalg.norm(vec))
            if norm < 1e-9:
                raise ValueError(f"assembly_manifest: {key} (część {p['part_id']!r}) jest wektorem zerowym.")
            if abs(norm - 1.0) > 1e-3:
                raise ValueError(f"assembly_manifest: {key} (część {p['part_id']!r}) nie jest jednostkowy (|v|={norm:.4f}).")
        explode = float(p["recommended_explode_mm"])
        if not math.isfinite(explode) or explode <= max(0.0, clearance):
            raise ValueError(
                f"assembly_manifest: recommended_explode_mm={p['recommended_explode_mm']!r} (część {p['part_id']!r}) "
                "musi być skończone i większe od luzu."
            )
        ins = np.asarray(p["insertion_vector"], dtype=np.float64).reshape(3)
        if p.get("seam_normal") is not None:
            sn = np.asarray(p["seam_normal"], dtype=np.float64).reshape(-1)
            if sn.shape[0] != 3 or not np.all(np.isfinite(sn)) or abs(float(np.linalg.norm(sn)) - 1.0) > 1e-3:
                raise ValueError(f"assembly_manifest: seam_normal (część {p['part_id']!r}) musi być wektorem jednostkowym.")
            if p.get("joint_kind") == "tapered_dovetail" and p["role"] != "abutment" and abs(float(np.dot(ins, sn))) > 2e-3:
                raise ValueError(
                    f"assembly_manifest: insertion_vector części {p['part_id']!r} musi być prostopadły do seam_normal "
                    "(zamek przesuwny wsuwa się w płaszczyźnie szwu)."
                )
        if p.get("twist_lock") is not None:
            tw = p["twist_lock"]
            try:
                t_axis = np.asarray(tw["axis"], dtype=np.float64).reshape(-1)
                t_pt = np.asarray(tw["axis_point_mm"], dtype=np.float64).reshape(-1)
                t_ang = float(tw["angle_deg"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(
                    f"assembly_manifest: twist_lock części {p['part_id']!r} wymaga axis, axis_point_mm i angle_deg."
                ) from exc
            if (t_axis.shape[0] != 3 or t_pt.shape[0] != 3 or not np.all(np.isfinite(t_axis)) or not np.all(np.isfinite(t_pt))
                    or abs(float(np.linalg.norm(t_axis)) - 1.0) > 1e-3):
                raise ValueError(f"assembly_manifest: twist_lock.axis / axis_point_mm (część {p['part_id']!r}) są nieprawidłowe.")
            if not math.isfinite(t_ang) or not (0.0 < abs(t_ang) <= 180.0):
                raise ValueError(f"assembly_manifest: twist_lock.angle_deg={tw.get('angle_deg')!r} poza zakresem (0, 180].")
            if abs(float(np.dot(t_axis, ins))) < 0.999:
                raise ValueError(
                    f"assembly_manifest: twist_lock.axis części {p['part_id']!r} musi być równoległa do insertion_vector."
                )
        snap = 0.0
        if p.get("snap_allowance_mm3") is not None:
            snap = float(p["snap_allowance_mm3"])
            if not math.isfinite(snap) or snap < 0.0:
                raise ValueError(f"assembly_manifest: snap_allowance_mm3 (część {p['part_id']!r}) musi być >= 0.")
            if snap > 0.0 and not isinstance(p.get("snap_detent"), dict):
                raise ValueError(
                    f"assembly_manifest: snap_allowance_mm3 > 0 (część {p['part_id']!r}) wymaga snap_detent "
                    "(położenie i wymiary garbu, któremu przysługuje ulga)."
                )
        if p.get("snap_detent") is not None:
            _validate_snap_detent(p["snap_detent"], snap, p["part_id"])
        ids.append(p["part_id"])
        steps.append(int(step))
        names.append(fname)

    if len(set(ids)) != n:
        raise ValueError("assembly_manifest: part_id nie są unikalne.")
    if len(set(names)) != n:
        raise ValueError("assembly_manifest: stl_filename nie są unikalne.")
    if sorted(steps) != list(range(1, n + 1)):
        raise ValueError(f"assembly_manifest: assembly_step musi być permutacją 1..{n}, jest {sorted(steps)}.")

    by_role: Dict[str, List[int]] = {r: [] for r in MODULE_ROLES}
    for p in parts:
        by_role[p["role"]].append(int(p["assembly_step"]))
    if len(by_role["keystone"]) > 1:
        raise ValueError("assembly_manifest: więcej niż jeden keystone.")
    if by_role["keystone"] and by_role["keystone"][0] != n:
        raise ValueError("assembly_manifest: keystone musi mieć ostatni assembly_step (krok zamykający).")
    if by_role["abutment"] and by_role["segment"] and max(by_role["abutment"]) > min(by_role["segment"]):
        raise ValueError("assembly_manifest: każdy abutment musi być montowany przed każdym segmentem (assembly_step).")
    step_of = {p["part_id"]: int(p["assembly_step"]) for p in parts}
    for p in parts:
        parent = p.get("parent_part_id")
        if parent is not None and (parent not in step_of or step_of[parent] >= int(p["assembly_step"])):
            raise ValueError(
                f"assembly_manifest: parent_part_id={parent!r} części {p['part_id']!r} musi wskazywać część "
                "montowaną wcześniej."
            )
    if "assembly_order" in manifest:
        expected = [p["part_id"] for p in sorted(parts, key=lambda q: int(q["assembly_step"]))]
        if list(manifest["assembly_order"]) != expected:
            raise ValueError("assembly_manifest.assembly_order nie zgadza się z assembly_step części.")

    paths = manifest.get("tendon_paths_mm") or []
    radius = float(manifest.get("tendon_radius_mm", 0.0) or 0.0)
    if (radius > 0.0) != bool(paths):
        raise ValueError("assembly_manifest: tendon_radius_mm > 0 wymaga niepustego tendon_paths_mm (i odwrotnie).")
    if manifest.get("split_style") == "condyle_tendon" and n > 1 and not paths:
        raise ValueError("assembly_manifest: split_style='condyle_tendon' wymaga tendon_paths_mm i tendon_radius_mm.")
    for path in paths:
        arr = np.asarray(path, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[0] < 2 or arr.shape[1] != 3 or not np.all(np.isfinite(arr)):
            raise ValueError("assembly_manifest.tendon_paths_mm: każda polilinia to >= 2 skończone punkty [x, y, z].")
    return manifest


SNAP_RIDGE_MAX_RADIUS_MM = 3.0
SNAP_RIDGE_MAX_HALF_LENGTH_MM = 60.0
SNAP_ZONE_PAD_MM = 0.5


def _validate_snap_detent(det: Any, allowance_mm3: float, part_id: Any) -> None:
    """`snap_detent` = {center_mm, axis, radius_mm, half_length_mm, ride_mm}: the ridge (a rod in the seated
    pose) that alone may interfere on the way in, over the first `ride_mm` of the path back from the seat."""
    try:
        c = np.asarray(det["center_mm"], dtype=np.float64).reshape(-1)
        a = np.asarray(det["axis"], dtype=np.float64).reshape(-1)
        r, h, ride = float(det["radius_mm"]), float(det["half_length_mm"]), float(det["ride_mm"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            f"assembly_manifest: snap_detent części {part_id!r} wymaga center_mm, axis, radius_mm, half_length_mm i ride_mm."
        ) from exc
    if (c.shape[0] != 3 or a.shape[0] != 3 or not np.all(np.isfinite(c)) or not np.all(np.isfinite(a))
            or abs(float(np.linalg.norm(a)) - 1.0) > 1e-3):
        raise ValueError(f"assembly_manifest: snap_detent.center_mm / axis (część {part_id!r}) są nieprawidłowe.")
    if not (0.0 < r <= SNAP_RIDGE_MAX_RADIUS_MM and 0.0 < h <= SNAP_RIDGE_MAX_HALF_LENGTH_MM and 0.0 < ride <= 100.0):
        raise ValueError(
            f"assembly_manifest: snap_detent części {part_id!r}: radius_mm w (0, {SNAP_RIDGE_MAX_RADIUS_MM}], "
            f"half_length_mm w (0, {SNAP_RIDGE_MAX_HALF_LENGTH_MM}], ride_mm w (0, 100]."
        )
    ridge = math.pi * r * r * 2.0 * h
    if allowance_mm3 > ridge * 1.02 + 0.05:
        raise ValueError(
            f"assembly_manifest: snap_allowance_mm3={allowance_mm3:.3f} (część {part_id!r}) przekracza objętość "
            f"garbu snap_detent ({ridge:.3f} mm³)."
        )


def write_assembly_manifest(manifest: Dict[str, Any], directory: Path) -> Path:
    path = Path(directory) / MANIFEST_FILENAME
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# --------------------------------------------------------------------------------------
# Module descriptions for axis-aligned (legacy-style) intentional modularisation
# --------------------------------------------------------------------------------------

def describe_axis_aligned_modules(
    centers_mm: Sequence[Sequence[float]],
    extents_mm: Sequence[Sequence[float]],
    bounds_min: Sequence[float],
    bounds_max: Sequence[float],
    cuts: Sequence[int],
    feature_amplitude_mm: float = 0.0,
    compression_dirs: Optional[Sequence[Any]] = None,
) -> List[Dict[str, Any]]:
    """Role / order / insertion vector for slabs produced by axis-aligned cuts (legacy seam styles).

    The module at grid index (0, 0, 0) is the base ("abutment", step 1); every other module is a
    "segment" that slides against its already placed neighbours along the (negative) cut normals.
    Legacy seams are height-fields over the cut plane with slope < 45 deg, so this motion is collision free.
    """
    b0 = np.asarray(bounds_min, dtype=np.float64)
    b1 = np.asarray(bounds_max, dtype=np.float64)
    n_cuts = [max(1, int(c)) for c in cuts]
    span = np.maximum(b1 - b0, 1e-6)
    split_axes = [a for a in range(3) if n_cuts[a] > 1]
    main_axis = max(split_axes, key=lambda a: span[a]) if split_axes else int(np.argmax(span))
    rows: List[Dict[str, Any]] = []
    for i, ctr in enumerate(centers_mm):
        c = np.asarray(ctr, dtype=np.float64)
        idx = [
            int(min(n_cuts[a] - 1, max(0, math.floor((c[a] - b0[a]) / span[a] * n_cuts[a])))) for a in range(3)
        ]
        ins = np.zeros(3)
        for a in split_axes:
            if idx[a] > 0:
                ins[a] = -1.0
        is_base = not np.any(ins)
        comp = None
        if compression_dirs is not None and i < len(compression_dirs):
            comp = compression_dirs[i]
        axis_vec = np.zeros(3)
        axis_vec[main_axis] = 1.0
        rows.append({
            "role": "abutment" if is_base else "segment",
            "grid_index": idx,
            "insertion_vector": _unit(ins, fallback=(0.0, 0.0, -1.0)),
            "local_compression_dir": _unit(comp if comp is not None else axis_vec, fallback=axis_vec),
            "recommended_explode_mm": recommended_explode_mm(
                float(np.max(np.asarray(extents_mm[i], dtype=np.float64))), feature_amplitude_mm
            ),
            "feature_amplitude_mm": round(float(feature_amplitude_mm), 3),
            "_sort": (0 if is_base else 1, idx[2], idx[1], idx[0]),
        })
    order = sorted(range(len(rows)), key=lambda k: rows[k]["_sort"])
    # More than one module may share index (0,0,0) after island decomposition: keep a single base.
    seen_base = False
    for step, k in enumerate(order, start=1):
        rows[k]["assembly_step"] = step
        if rows[k]["role"] == "abutment":
            if seen_base:
                rows[k]["role"] = "segment"
            seen_base = True
        rows[k].pop("_sort", None)
    if rows and not seen_base:
        rows[order[0]]["role"] = "abutment"
    return rows


# --------------------------------------------------------------------------------------
# FEM tensor field (.biotop.field.npz): local compression e3 / tension e1
# --------------------------------------------------------------------------------------

_FIELD_REQUIRED_KEYS: Tuple[str, ...] = ("principal_dirs_3d", "principal_sigmas_3d", "bounds_mm")


def _normalize_field_bounds(bounds_mm: Any) -> np.ndarray:
    arr = np.asarray(bounds_mm, dtype=np.float64)
    if arr.shape == (3,):
        arr = np.stack([-0.5 * arr, 0.5 * arr], axis=1)
    if arr.shape != (3, 2) or not np.all(np.isfinite(arr)) or np.any(arr[:, 1] - arr[:, 0] <= 0.0):
        raise ValueError(f"field_data.bounds_mm={bounds_mm!r}: oczekiwano 3 skończonych par (min, max) w mm.")
    return arr


def load_field_data(field_data: Any) -> Optional[Dict[str, Any]]:
    """Normalise a FEM field given as dict or as a path to `.biotop.field.npz`.

    Returns None when a path does not exist (caller falls back to `latest_stress.ply`). A present but
    malformed field raises ValueError naming the missing/invalid key. NaN/Inf samples are zeroed
    (zero stress = "no information" and is ignored by `sample_principal_axes`).
    """
    if field_data is None:
        return None
    source = "dict"
    if isinstance(field_data, (str, os.PathLike)):
        path = Path(field_data)
        if not path.is_file():
            return None
        source = str(path)
        try:
            with np.load(str(path), allow_pickle=False) as npz:
                raw = {k: np.asarray(npz[k]) for k in npz.files if k != "metadata_json"}
        except Exception as exc:
            raise ValueError(f"field_data: nie można wczytać {path.name} ({type(exc).__name__}: {exc}).") from exc
    elif isinstance(field_data, dict):
        if field_data.get("_normalized") is True:
            return field_data
        raw = dict(field_data)
    else:
        raise ValueError(f"field_data: oczekiwano dict albo ścieżki .biotop.field.npz, jest {type(field_data).__name__}.")

    for key in _FIELD_REQUIRED_KEYS:
        if key not in raw or raw[key] is None:
            raise ValueError(f"field_data: brak wymaganego pola '{key}'.")
    dirs = np.asarray(raw["principal_dirs_3d"], dtype=np.float64)
    sig = np.asarray(raw["principal_sigmas_3d"], dtype=np.float64)
    frames = dirs.ndim == 5 and dirs.shape[-2:] == (3, 3)
    if not frames and not (dirs.ndim == 4 and dirs.shape[-1] == 3):
        raise ValueError(f"field_data.principal_dirs_3d: oczekiwano (nx, ny, nz, 3) lub (nx, ny, nz, 3, 3), jest {dirs.shape}.")
    grid = tuple(int(v) for v in dirs.shape[:3])
    if min(grid) < 1:
        raise ValueError(f"field_data.principal_dirs_3d: pusta siatka {grid}.")
    if not ((sig.ndim == 4 and sig.shape[:3] == grid and sig.shape[-1] >= 3) or sig.shape == grid):
        raise ValueError(f"field_data.principal_sigmas_3d: kształt {sig.shape} nie pasuje do siatki {grid}.")
    if frames and sig.ndim != 4:
        raise ValueError("field_data.principal_sigmas_3d: pełne ramy (…, 3, 3) wymagają naprężeń (…, 3).")
    bounds = _normalize_field_bounds(raw["bounds_mm"])
    dirs = np.nan_to_num(dirs, nan=0.0, posinf=0.0, neginf=0.0)
    sig = np.nan_to_num(sig, nan=0.0, posinf=0.0, neginf=0.0)
    if sig.ndim == 4:
        s1, s2, s3 = sig[..., 0], sig[..., 1], sig[..., 2]
    else:
        s1, s3 = np.maximum(sig, 0.0), np.minimum(sig, 0.0)
        s2 = np.zeros_like(s1)
    vm = raw.get("vm_3d")
    if vm is not None:
        vm = np.asarray(vm, dtype=np.float64)
        if vm.shape != grid:
            raise ValueError(f"field_data.vm_3d: kształt {vm.shape} nie pasuje do siatki {grid}.")
        vm = np.abs(np.nan_to_num(vm, nan=0.0, posinf=0.0, neginf=0.0))
    else:
        vm = np.maximum(np.abs(s1), np.abs(s3))
    return {
        "_normalized": True,
        "source": source,
        "grid": grid,
        "frames": bool(frames),
        "dirs": dirs,
        "s1": s1,
        "s2": s2,
        "s3": s3,
        "vm": vm,
        "bounds": bounds,
    }


def _dominant_axis(vectors: np.ndarray, weights: np.ndarray) -> Optional[np.ndarray]:
    """Weighted structure-tensor average of unsigned directions (robust to +-v flips, NaN and zeros)."""
    v = np.asarray(vectors, dtype=np.float64).reshape(-1, 3)
    w = np.asarray(weights, dtype=np.float64).reshape(-1)
    norms = np.linalg.norm(v, axis=1)
    ok = np.isfinite(w) & (w > 0.0) & np.isfinite(norms) & (norms > 1e-9)
    if not np.any(ok):
        return None
    vn = v[ok] / norms[ok, None]
    tensor = np.einsum("n,ni,nj->ij", w[ok], vn, vn)
    if not np.all(np.isfinite(tensor)) or float(np.trace(tensor)) <= 0.0:
        return None
    evals, evecs = np.linalg.eigh(tensor)
    axis = evecs[:, int(np.argmax(evals))]
    # Deterministic sign: largest component positive.
    if axis[int(np.argmax(np.abs(axis)))] < 0.0:
        axis = -axis
    return axis / max(float(np.linalg.norm(axis)), 1e-12)


def sample_principal_axes(field: Optional[Dict[str, Any]], point_mm: Sequence[float], window: int = 1) -> Dict[str, Any]:
    """Local compression axis e3 and tension axis e1 around `point_mm` (None when the field is silent there)."""
    out: Dict[str, Any] = {"e3": None, "e1": None, "sigma3": 0.0, "sigma2": 0.0, "sigma1": 0.0, "valid": False,
                           "in_field": False}
    if not field:
        return out
    p = np.asarray(point_mm, dtype=np.float64).reshape(-1)
    if p.shape[0] != 3 or not np.all(np.isfinite(p)):
        return out
    grid = np.asarray(field["grid"], dtype=np.int64)
    b = field["bounds"]
    rel = (p - b[:, 0]) / (b[:, 1] - b[:, 0])
    # More than one voxel outside `bounds_mm`: the field knows nothing there (no border-voxel extrapolation).
    if np.any(rel < -1.0 / grid) or np.any(rel > 1.0 + 1.0 / grid):
        return out
    out["in_field"] = True
    idx = np.clip(np.floor(rel * grid).astype(np.int64), 0, grid - 1)
    w = max(0, int(window))
    sl = tuple(slice(int(max(0, idx[a] - w)), int(min(grid[a], idx[a] + w + 1))) for a in range(3))
    s1 = field["s1"][sl].reshape(-1)
    s3 = field["s3"][sl].reshape(-1)
    dirs = field["dirs"][sl]
    if field["frames"]:
        d1 = dirs[..., 0, :].reshape(-1, 3)
        d3 = dirs[..., 2, :].reshape(-1, 3)
        w1 = np.where(s1 > 0.0, s1, 0.0)
        w3 = np.where(s3 < 0.0, -s3, 0.0)
    else:
        # A single dominant direction per voxel: it is e3 where compression dominates, e1 where tension does.
        d1 = d3 = dirs.reshape(-1, 3)
        comp = (np.abs(s3) > np.abs(s1)) & (s3 < 0.0)
        w3 = np.where(comp, -s3, 0.0)
        w1 = np.where(~comp & (s1 > 0.0), s1, 0.0)
    e3 = _dominant_axis(d3, w3)
    e1 = _dominant_axis(d1, w1)
    out.update({
        "e3": e3,
        "e1": e1,
        "sigma3": float(np.min(s3)) if s3.size else 0.0,
        "sigma2": float(np.mean(field["s2"][sl])) if s3.size else 0.0,
        "sigma1": float(np.max(s1)) if s1.size else 0.0,
        "valid": bool(e3 is not None or e1 is not None),
    })
    return out


def field_coverage_note(field: Optional[Dict[str, Any]], bounds_min: Sequence[float], bounds_max: Sequence[float]) -> Optional[str]:
    """Warning text when the body sticks out of the field domain by more than one voxel (else None)."""
    if not field:
        return None
    b = field["bounds"]
    lo, hi = np.asarray(bounds_min, dtype=np.float64), np.asarray(bounds_max, dtype=np.float64)
    voxel = (b[:, 1] - b[:, 0]) / np.asarray(field["grid"], dtype=np.float64)
    over = np.maximum(b[:, 0] - lo, hi - b[:, 1]) - voxel
    if not np.any(over > 1e-6):
        return None
    axes = ", ".join(f"{'XYZ'[a]}: {over[a] + voxel[a]:.1f} mm" for a in range(3) if over[a] > 1e-6)
    return (
        f"field_data: bryła wystaje poza zasięg pola MES (bounds_mm) — {axes}. Poza zasięgiem pole nie jest "
        "ekstrapolowane: szwy i osie ściskania wracają tam do osi bryły."
    )


def field_vertex_stress(field: Optional[Dict[str, Any]], max_points: int = 25000) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """Voxel-centre cloud + normalised von Mises [0..1] for stress-guided cut placement (replaces RGB PLY)."""
    if not field:
        return None
    vm = np.asarray(field["vm"], dtype=np.float64)
    vmax = float(np.max(vm)) if vm.size else 0.0
    if not math.isfinite(vmax) or vmax <= 0.0:
        return None
    grid = field["grid"]
    b = field["bounds"]
    axes = [b[a, 0] + (np.arange(grid[a]) + 0.5) * (b[a, 1] - b[a, 0]) / grid[a] for a in range(3)]
    gx, gy, gz = np.meshgrid(*axes, indexing="ij")
    pts = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], axis=1)
    val = vm.ravel() / vmax
    keep = val > 1e-6
    pts, val = pts[keep], val[keep]
    if len(pts) == 0:
        return None
    stride = max(1, len(pts) // int(max_points))
    return pts[::stride], val[::stride]


# --------------------------------------------------------------------------------------
# Kinematic verification (CSG sweep along insertion_vector in assembly_order)
# --------------------------------------------------------------------------------------

def collision_volume_tolerance(clearance_mm: float, nozzle_mm: float) -> float:
    """V_tol [mm^3] = max(0.05, 0.5 * clearance * nozzle^2): below real penetration, above boolean noise."""
    return float(max(0.05, 0.5 * max(0.0, float(clearance_mm)) * float(nozzle_mm) ** 2))


def _as_manifold(obj: Any) -> Optional[mf.Manifold]:
    if isinstance(obj, mf.Manifold):
        return obj
    try:
        if not bool(getattr(obj, "is_watertight", False)):
            return None
        return trimesh_to_manifold(obj)
    except Exception:
        return None


def _bbox_overlap(a: Sequence[float], b: Sequence[float], pad: float = 0.0) -> bool:
    return all(a[i] - pad <= b[i + 3] and b[i] - pad <= a[i + 3] for i in range(3))


def _sweep_offsets(travel_mm: float, clearance_mm: float, max_steps: int = 240, coarse_mm: float = 1.0) -> List[float]:
    """Offsets (distance still to travel) from far to seated: coarse along the path, fine near the seat.

    The coarse step is `coarse_mm` (1 mm: thinner than a printable wall of 3 x nozzle or a 1.6 mm tongue, so
    such an obstacle cannot be stepped over); only a very long path (> max_steps mm) gets a longer step.
    """
    c = max(float(clearance_mm), 0.05)
    fine = [k * max(c / 4.0, 0.05) for k in range(1, 9)]
    fine = [d for d in fine if d < travel_mm]
    start = fine[-1] if fine else 0.0
    n_coarse = int(min(max_steps, max(8, math.ceil((travel_mm - start) / max(float(coarse_mm), 1e-3)))))
    coarse = [start + (travel_mm - start) * k / n_coarse for k in range(1, n_coarse + 1)]
    return sorted(set(round(d, 4) for d in fine + coarse), reverse=True)


def _free_space_travel(bb: np.ndarray, vec: np.ndarray, others: Sequence[Sequence[float]], pad: float) -> float:
    """Distance to back a module off (against `vec`) until its box has left the box of everything mounted.

    0 when nothing is mounted. The sweep must start there: a start pose still inside the assembly proves
    nothing about the way in from free space.
    """
    if not others:
        return 0.0
    arr = np.asarray(others, dtype=np.float64)
    lo, hi = arr[:, :3].min(axis=0), arr[:, 3:].max(axis=0)
    best = float("inf")
    for a in range(3):
        if vec[a] > 1e-9:       # backing off moves the box towards -a: leave below the assembly
            best = min(best, max(0.0, (bb[a + 3] - lo[a] + pad) / vec[a]))
        elif vec[a] < -1e-9:    # leave above the assembly
            best = min(best, max(0.0, (hi[a] + pad - bb[a]) / -vec[a]))
    return 0.0 if not math.isfinite(best) else best


def _rotation_about(point: Sequence[float], axis: Sequence[float], angle_deg: float) -> List[List[float]]:
    """3x4 matrix of the rotation by `angle_deg` (right-hand rule) about the line through `point` along `axis`."""
    k = _unit(axis)
    c = np.asarray(point, dtype=np.float64).reshape(3)
    a = math.radians(float(angle_deg))
    kx = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
    rot = np.eye(3) + math.sin(a) * kx + (1.0 - math.cos(a)) * (kx @ kx)
    return np.column_stack([rot, c - rot @ c]).tolist()


def _snap_barrier(rides: Sequence[Tuple[float, mf.Manifold, np.ndarray]], overlap: Any, vec: np.ndarray,
                  seam_normal: Optional[Sequence[float]], v_tol: float) -> Tuple[bool, int]:
    """Does any riding pose of a snap need an elastic deflection? (True, index of the holding pose) or (False, -1).

    A pose holds when no rigid shift perpendicular to the insertion (along +-seam normal, +-the lateral
    direction and the four diagonals, 0.05 mm steps up to 1.5 mm) brings the overlap down to V_tol: then the
    joint play cannot take up the interference and the ridge has to bend to pass. A direction is abandoned
    once the shift runs into a wall (overlap grows well above the start). Strongest poses are tried first.
    """
    n = _perp_component(np.asarray(seam_normal, dtype=np.float64), vec) if seam_normal is not None else np.zeros(3)
    if float(np.linalg.norm(n)) < 0.3:
        helper = np.array([0.0, 0.0, 1.0]) if abs(vec[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        n = _perp_component(helper, vec)
    n = _unit(n)
    t = _unit(np.cross(vec, n))
    dirs = [n, -n, t, -t] + [_unit(a * n + b * t) for a in (1.0, -1.0) for b in (1.0, -1.0)]
    steps = [0.05 * k for k in range(1, 31)]
    ranked = sorted(range(len(rides)), key=lambda k: -float(rides[k][0]))
    for k in ranked:
        start, moved, moved_bb = rides[k]
        free = False
        for d in dirs:
            for m in steps:
                sh = m * d
                vol = overlap(moved.translate(sh.tolist()), moved_bb + np.concatenate([sh, sh]))
                if vol <= v_tol:
                    free = True
                    break
                if vol > max(4.0 * float(start), float(start) + 10.0 * v_tol):
                    break                              # ran into a wall: this direction does not relieve the ridge
            if free:
                break
        if not free:
            return True, k
    return False, -1


def verify_interlocking_assembly(
    modules: Sequence[Any],
    manifest: Dict[str, Any],
    clearance_mm: Optional[float] = None,
    nozzle_mm: Optional[float] = None,
    respect_assembly_order: bool = True,
) -> Dict[str, Any]:
    """Watertightness + collision-free insertion of every module along its `insertion_vector`.

    `modules[i]` (manifold3d.Manifold or watertight trimesh, seated pose) belongs to `part_id == i + 1`.
    Modules are mounted in `assembly_step` order (abutments -> segments -> keystone). Module k starts in
    FREE SPACE: it is backed off against its `insertion_vector` until its bounding box has left the box of
    everything mounted before it (at least `recommended_explode_mm`, which alone is only the distance of the
    exploded view), and is swept from there to its pose in steps of <= 1 mm (finer at the seat). A collision
    is an intersection volume above `V_tol`. The manifest is validated first (ValueError on broken
    invariants). `respect_assembly_order=False` is a white-box switch for tests.

    Round 2 motions:
    - `twist_lock` (bayonet): the translation is swept in the pre-lock orientation (pose turned back by
      `angle_deg`), then the turn into the pose is swept in steps of <= 3 deg (`first_collision_at_deg`).
    - `snap_allowance_mm3` (snap detent): a declared elastic interference. Collisions on the way that stay
      within it are reported as `snap_interference_mm3`, not as a blocked path; the seated pose itself must
      still be free of overlap. `snap_engaged` tells whether the ridge really has to deflect: False (code
      `snap_not_engaged`) when every riding pose can be relieved by a rigid shift within the joint play
      (see `_snap_barrier`), i.e. the snap would pass without a click and hold nothing. The allowance is
      local: it applies only within `ride_mm` of the seat and only to the overlap inside the declared ridge
      (`snap_detent`, padded by SNAP_ZONE_PAD_MM); any overlap elsewhere is judged against V_tol alone, and
      the twist of a bayonet never gets an allowance.
    """
    validate_assembly_manifest(manifest)
    clearance = float(manifest.get("clearance_mm", 0.2) if clearance_mm is None else clearance_mm)
    nozzle = float(manifest.get("nozzle_mm", 0.4) if nozzle_mm is None else nozzle_mm)
    v_tol = collision_volume_tolerance(clearance, nozzle)
    parts = list(manifest["parts"])
    if len(modules) != len(parts):
        raise ValueError(f"verify_interlocking_assembly: {len(modules)} brył, a manifest opisuje {len(parts)} części.")
    if respect_assembly_order:
        parts = sorted(parts, key=lambda q: int(q["assembly_step"]))

    mans: Dict[int, Optional[mf.Manifold]] = {}
    for p in manifest["parts"]:
        pid = int(p["part_id"])
        if not 1 <= pid <= len(modules):
            raise ValueError(f"verify_interlocking_assembly: part_id={pid} poza zakresem 1..{len(modules)}.")
        mans[pid] = _as_manifold(modules[pid - 1])

    codes: List[str] = []
    rows: List[Dict[str, Any]] = []
    mounted: List[int] = []
    max_pose_overlap = 0.0
    # Loose dowel pins are not part of any module solid (only their holes are): a module that meets pinned
    # seams can only travel along the pin axis, and pins on two axes exclude each other.
    dowels = manifest.get("dowel_pins") if isinstance(manifest.get("dowel_pins"), dict) else {}
    pin_dirs = [np.eye(3)["XYZ".index(str(a).upper())] for a in (dowels.get("axes") or []) if str(a).upper() in "XYZ"]
    for p in parts:
        pid = int(p["part_id"])
        man = mans[pid]
        row: Dict[str, Any] = {
            "part_id": pid,
            "role": p["role"],
            "assembly_step": int(p["assembly_step"]),
            "watertight": False,
            "status": "blocked",
            "max_collision_mm3": 0.0,
            "first_collision_at_mm": None,
        }
        rows.append(row)
        if man is None or man.is_empty() or man.status() != mf.Error.NoError or float(man.volume()) <= 0.0:
            codes.append("not_watertight")
            continue
        row["watertight"] = True
        if p["role"] == "keystone" and len(mounted) < 2:
            row["code"] = "keystone_bez_podpor"
            codes.append("keystone_bez_podpor")
            mounted.append(pid)
            continue
        vec = _unit(p["insertion_vector"])
        if pin_dirs and mounted and (len(pin_dirs) > 1 or abs(float(np.dot(vec, pin_dirs[0]))) < 0.999):
            row["code"] = "dowel_axis_conflict"
            codes.append("dowel_axis_conflict")
            mounted.append(pid)
            continue
        boxes = {q: np.asarray(mans[q].bounding_box(), dtype=np.float64) for q in mounted if mans[q] is not None}
        twist = p.get("twist_lock")
        snap = max(0.0, float(p.get("snap_allowance_mm3") or 0.0))
        det = p.get("snap_detent") if snap > 0.0 else None
        zone, ride_lim = None, 0.0
        if det:
            c_r, a_r = np.asarray(det["center_mm"], dtype=np.float64), _unit(det["axis"])
            reach = float(det["half_length_mm"]) + SNAP_ZONE_PAD_MM
            zone = _rod(c_r - reach * a_r, c_r + reach * a_r, float(det["radius_mm"]) + SNAP_ZONE_PAD_MM, 24)
            ride_lim = float(det["ride_mm"])
        # Orientation during the translation: the pose itself, or the pre-lock pose of a twist lock.
        carried = man.transform(_rotation_about(twist["axis_point_mm"], twist["axis"], -float(twist["angle_deg"]))) if twist else man
        bb = np.asarray(carried.bounding_box(), dtype=np.float64)
        travel = max(float(p["recommended_explode_mm"]),
                     _free_space_travel(bb, vec, list(boxes.values()), pad=clearance + 0.5))
        offsets = _sweep_offsets(travel, clearance) + [0.0]
        worst, first, first_deg, snap_seen = 0.0, None, None, 0.0
        snap_rides: List[Tuple[float, mf.Manifold, np.ndarray]] = []

        def overlap(moved: mf.Manifold, moved_bb: np.ndarray) -> float:
            near = [q for q, qb in boxes.items() if _bbox_overlap(moved_bb, qb, pad=0.01)]
            return sum(float((moved ^ mans[q]).volume()) for q in near)

        def overlap_outside(moved: mf.Manifold, moved_bb: np.ndarray, zone_m: mf.Manifold) -> float:
            near = [q for q, qb in boxes.items() if _bbox_overlap(moved_bb, qb, pad=0.01)]
            return sum(float(((moved ^ mans[q]) - zone_m).volume()) for q in near)

        for dist in offsets:
            moved_bb = bb - dist * np.concatenate([vec, vec])
            if not any(_bbox_overlap(moved_bb, qb, pad=0.01) for qb in boxes.values()):
                continue
            moved = carried.translate((-dist * vec).tolist()) if dist > 0.0 else carried
            vol = overlap(moved, moved_bb)
            if dist == 0.0 and not twist:
                max_pose_overlap = max(max_pose_overlap, vol)
                if vol > v_tol:
                    worst, first = max(worst, vol), (dist if first is None else first)
            else:
                allow = snap if (zone is not None and dist <= ride_lim + 1e-9) else 0.0
                stray = vol
                if allow > 0.0 and vol > v_tol:
                    stray = overlap_outside(moved, moved_bb, zone.translate((-dist * vec).tolist()))
                if vol > v_tol + allow or stray > v_tol:
                    worst, first = max(worst, vol), (dist if first is None else first)
                elif vol > v_tol:
                    snap_seen = max(snap_seen, vol)
                    snap_rides.append((vol, moved, moved_bb))
        if twist:
            angle = float(twist["angle_deg"])
            # Steps of <= 3 deg AND <= 1 mm of arc at the vertex farthest from the axis (a long, bent branch
            # must not jump over a thin neighbour in one step).
            k_ax = _unit(twist["axis"])
            rel = np.asarray(man.to_mesh().vert_properties, dtype=np.float64)[:, :3] - np.asarray(twist["axis_point_mm"], dtype=np.float64)
            r_max = float(np.max(np.linalg.norm(rel - np.outer(rel @ k_ax, k_ax), axis=1))) if len(rel) else 0.0
            arc = math.radians(abs(angle)) * r_max
            n_rot = int(max(4, math.ceil(abs(angle) / 3.0), math.ceil(arc / 1.0)))
            for k in range(1, n_rot + 1):
                back = -angle * (1.0 - k / n_rot)                 # remaining turn, 0 = seated pose
                turned = man if k == n_rot else man.transform(_rotation_about(twist["axis_point_mm"], twist["axis"], back))
                vol = overlap(turned, np.asarray(turned.bounding_box(), dtype=np.float64))
                if k == n_rot:
                    max_pose_overlap = max(max_pose_overlap, vol)
                if vol > v_tol:
                    worst = max(worst, vol)
                    if first_deg is None:
                        first_deg = round(abs(back), 2)
            row["twist_deg"] = round(angle, 3)
            row["twist_step_mm"] = round(arc / n_rot, 3)
            row["first_collision_at_deg"] = first_deg
        if snap > 0.0:
            row["snap_allowance_mm3"] = round(snap, 4)
            row["snap_interference_mm3"] = round(snap_seen, 4)
            engaged = False
            if snap_rides and first is None:
                engaged, _k = _snap_barrier(snap_rides, overlap, vec, p.get("seam_normal"), v_tol)
            row["snap_engaged"] = bool(engaged)
            if not engaged and first is None:
                codes.append("snap_not_engaged")
        row["max_collision_mm3"] = round(worst, 4)
        row["first_collision_at_mm"] = first
        row["sweep_travel_mm"] = round(travel, 2)
        row["sweep_step_mm"] = round(float(max(np.diff(sorted(offsets)).max(), 0.0)), 3) if len(offsets) > 1 else 0.0
        if first is None and first_deg is not None:
            first = 0.0  # blocked during the turn (translation was free)
        row["status"] = "clear" if first is None else "blocked"
        if first is not None:
            codes.append("twist_blocked" if (first_deg is not None and row["first_collision_at_mm"] is None) else "insertion_blocked")
        mounted.append(pid)

    marks = [p.get("number_mark") for p in manifest["parts"]]
    if all(m is None for m in marks):
        numbers_ok: Optional[bool] = None
    else:
        labels = [str(m.get("label")) for m in marks if m]
        numbers_ok = bool(
            all(m is not None and m.get("safe_zone_ok") is True for m in marks) and len(set(labels)) == len(marks)
        )
        if not numbers_ok:
            codes.append("part_numbers_incomplete")
    all_watertight = all(r["watertight"] for r in rows)
    insertion_ok = all(r["status"] == "clear" for r in rows)
    pose_ok = max_pose_overlap <= v_tol
    if not pose_ok:
        codes.append("pose_overlap")
    snap_ok: Optional[bool] = None
    if any("snap_engaged" in r for r in rows):
        snap_ok = all(r.get("snap_engaged", True) for r in rows)
    # Predicates on declared / measured joinery dimensions: separate verdicts, never mixed into the CSG statuses.
    joinery = manifest.get("joinery") if isinstance(manifest.get("joinery"), dict) else {}
    walls = [joinery.get("min_seam_wall_mm")] + [p.get("min_seam_wall_mm") for p in manifest["parts"]]
    walls = [float(w) for w in walls if w is not None]
    print_wall_ok: Optional[bool] = None
    if walls:
        print_wall_ok = bool(min(walls) >= 3.0 * nozzle - 1e-6)
        if not print_wall_ok:
            codes.append("print_wall_fail")
    lumen_ok: Optional[bool] = None
    if joinery.get("target") == "segmented_formwork" or "lumen_min_width_mm" in joinery:
        lumen_ok = joinery.get("lumen_clear_ok") is not False
        if not lumen_ok:
            codes.append("lumen_zamkniety")
        head, width = joinery.get("joint_head_width_mm"), joinery.get("lumen_min_width_mm")
        if head is not None and width is not None and float(head) + 2.0 * clearance > float(width):
            lumen_ok = False
            codes.append("lumen_za_waski")
    return {
        "ok": bool(all_watertight and insertion_ok and pose_ok and numbers_ok is not False
                   and print_wall_ok is not False and lumen_ok is not False and snap_ok is not False),
        "print_wall_ok": print_wall_ok,
        "snap_ok": snap_ok,
        "lumen_ok": lumen_ok,
        "v_tol_mm3": round(v_tol, 4),
        "all_watertight": bool(all_watertight),
        "insertion_ok": bool(insertion_ok),
        "pose_overlap_ok": bool(pose_ok),
        "max_pose_overlap_mm3": round(max_pose_overlap, 4),
        "part_numbers_ok": numbers_ok,
        "assembly_order": [r["part_id"] for r in rows],
        "codes": sorted(set(codes)),
        "parts": rows,
    }


# --------------------------------------------------------------------------------------
# CSG infrastructure: height-field knife, centreline, local joint frames
# --------------------------------------------------------------------------------------

_FRICTION_DESIGN = {
    "pla": 0.35,
    "petg": 0.28,
    "concrete": 0.60,
    "reinforced_concrete": 0.60,
    "concrete_dry": 0.45,
    "concrete_mortar": 0.70,
}
_WEDGE_DEFAULT_DEG = {
    "pla": 6.0,
    "petg": 5.0,
    "concrete": 8.0,
    "reinforced_concrete": 8.0,
    "concrete_dry": 6.5,
    "concrete_mortar": 9.5,
}
_WEDGE_CEILING_DEG = {
    "pla": 12.0,
    "petg": 9.0,
    "concrete": 18.0,
    "reinforced_concrete": 18.0,
    "concrete_dry": 14.0,
    "concrete_mortar": 20.0,
}
WEDGE_MIN_DEG = 3.0
WEDGE_MAX_DEG = 12.0
_SEAM_EPS_MM = 0.02


def wedge_angle_limits_deg(
    material: str = "pla", friction_mu: Optional[float] = None
) -> Tuple[float, float, float]:
    """(default, minimum, maximum) wedge angle: self-locking needs alpha < arctan(mu_design / 1.5)."""
    key = str(material or "pla").strip().lower()
    mu = float(friction_mu) if friction_mu is not None else _FRICTION_DESIGN.get(key, _FRICTION_DESIGN["pla"])
    rho = math.degrees(math.atan(mu / 1.5))
    ceiling = _WEDGE_CEILING_DEG.get(key, 12.0 if friction_mu is None else WEDGE_MAX_DEG)
    amax = min(ceiling, rho - 0.5)
    default_a = _WEDGE_DEFAULT_DEG.get(key, 6.0 if friction_mu is None else min(amax, rho * 0.45))
    return (min(default_a, amax), WEDGE_MIN_DEG, amax)


def _strip_zero_volume_components(man: mf.Manifold, min_vol_mm3: float = 1e-3) -> Tuple[mf.Manifold, int]:
    """Remove degenerate zero-volume shells left behind by CSG booleans."""
    try:
        parts = man.decompose()
    except Exception:
        return man, 0
    if len(parts) <= 1:
        return man, 0
    # Preserve both positive outer bodies and negative interior cavities (abs volume > threshold).
    real = [p for p in parts if abs(float(p.volume())) > float(min_vol_mm3)]
    dropped = len(parts) - len(real)
    if dropped == 0 or not real:
        return man, 0
    rebuilt = real[0] if len(real) == 1 else mf.Manifold.compose(real)
    if abs(float(rebuilt.volume()) - float(man.volume())) > max(1e-2, 1e-4 * abs(float(man.volume()))):
        return man, 0
    return rebuilt, dropped


def _knife(
    origin: np.ndarray,
    normal: np.ndarray,
    s_hat: np.ndarray,
    t_hat: np.ndarray,
    s_coords: np.ndarray,
    t_coords: np.ndarray,
    w: np.ndarray,
    depth: float,
) -> mf.Manifold:
    """Watertight solid {origin + s*s_hat + t*t_hat + h*normal : -depth <= h <= w(s, t)} over the (s, t) grid.

    A height-field over the cut plane cannot self-intersect; both sides of a joint are built from the very
    same nodes (only `w` is offset by the clearance), so male and female surfaces match exactly.
    """
    ns, nt = len(s_coords), len(t_coords)
    S, T = np.meshgrid(np.asarray(s_coords, dtype=np.float64), np.asarray(t_coords, dtype=np.float64), indexing="ij")
    base = origin[None, :] + S.reshape(-1, 1) * s_hat[None, :] + T.reshape(-1, 1) * t_hat[None, :]
    front = base + np.asarray(w, dtype=np.float64).reshape(-1, 1) * normal[None, :]
    back = base - float(depth) * normal[None, :]
    verts = np.vstack([front, back])
    m = ns * nt
    idx = np.arange(m).reshape(ns, nt)
    f00, f10 = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel()
    f11, f01 = idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
    tris = [
        np.stack([f00, f10, f11], axis=1), np.stack([f00, f11, f01], axis=1),
        np.stack([m + f00, m + f11, m + f10], axis=1), np.stack([m + f00, m + f01, m + f11], axis=1),
    ]
    a, b = idx[:-1, 0], idx[1:, 0]          # t = first edge
    tris += [np.stack([a, a + m, b + m], axis=1), np.stack([a, b + m, b], axis=1)]
    a, b = idx[:-1, -1], idx[1:, -1]        # t = last edge
    tris += [np.stack([a, b, b + m], axis=1), np.stack([a, b + m, a + m], axis=1)]
    a, b = idx[0, :-1], idx[0, 1:]          # s = first edge
    tris += [np.stack([a, b, b + m], axis=1), np.stack([a, b + m, a + m], axis=1)]
    a, b = idx[-1, :-1], idx[-1, 1:]        # s = last edge
    tris += [np.stack([a, a + m, b + m], axis=1), np.stack([a, b + m, b], axis=1)]
    faces = np.vstack(tris)
    if float(np.dot(np.cross(s_hat, t_hat), normal)) < 0.0:
        faces = faces[:, ::-1]
    man = mf.Manifold(mf.Mesh(
        vert_properties=np.ascontiguousarray(verts, dtype=np.float32),
        tri_verts=np.ascontiguousarray(faces, dtype=np.uint32),
    ))
    if man.status() != mf.Error.NoError or man.is_empty() or float(man.volume()) <= 0.0:
        raise RuntimeError(f"Nie udało się zbudować noża cięcia (status {man.status()}).")
    return man


def _grid_coords(lo: float, hi: float, cells: int, far: float, extra: Sequence[float] = ()) -> np.ndarray:
    """Fine grid on [lo, hi] plus explicit breakpoints and one far cell on both sides (bounded half-space).

    The fine grid overshoots [lo, hi] by an uneven sub-millimetre margin: knife grid lines must not lie on
    the faces of the body (coincident geometry leaves zero-area triangles after float32 STL export).
    """
    lo_g, hi_g = lo - 0.613, hi + 0.787
    pts = list(np.linspace(lo_g, hi_g, max(2, int(cells)) + 1)) + [float(e) for e in extra] + [lo_g - far, hi_g + far]
    pts = np.asarray(sorted(pts), dtype=np.float64)
    keep = np.concatenate([[True], np.diff(pts) > 1e-4])
    return pts[keep]


def _volume_centroid(man: mf.Manifold) -> Tuple[float, np.ndarray]:
    mesh = man.to_mesh()
    v = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    f = np.asarray(mesh.tri_verts, dtype=np.int64)
    if len(f) == 0:
        return 0.0, np.zeros(3)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    vol6 = np.einsum("ij,ij->i", a, np.cross(b, c))
    total = float(vol6.sum())
    if abs(total) < 1e-12:
        return 0.0, v.mean(axis=0)
    centroid = ((a + b + c) * vol6[:, None]).sum(axis=0) / (4.0 * total)
    return total / 6.0, centroid


def _verts(man: mf.Manifold) -> np.ndarray:
    return np.asarray(man.to_mesh().vert_properties, dtype=np.float64)[:, :3]


def _perp_component(v: np.ndarray, axis: np.ndarray) -> np.ndarray:
    return v - float(np.dot(v, axis)) * axis


def _chain_axis(cuts: Sequence[int], style: str) -> Tuple[int, int]:
    split_axes = [a for a in range(3) if int(cuts[a]) > 1]
    if len(split_axes) != 1:
        raise ValueError(
            f"split_style={style!r} tworzy łańcuch modułów wzdłuż jednej osi: podaj target_modules "
            f"(siatka grid_divisions / cięcia w {len(split_axes)} osiach nie są obsługiwane dla tego stylu)."
        )
    return split_axes[0], int(cuts[split_axes[0]])


def _refine_axis(man: mf.Manifold, pts: np.ndarray, near: float, passes: int = 2) -> Tuple[np.ndarray, np.ndarray]:
    """Move axis samples to the centroid of the 1 mm section perpendicular to the local tangent."""
    pts = np.asarray(pts, dtype=np.float64).copy()
    vols = np.zeros(len(pts))
    for _ in range(max(1, int(passes))):
        new = pts.copy()
        for k in range(len(pts)):
            tangent = pts[min(k + 1, len(pts) - 1)] - pts[max(k - 1, 0)]
            norm = float(np.linalg.norm(tangent))
            if norm < 1e-9:
                continue
            tangent = tangent / norm
            d = float(np.dot(tangent, pts[k]))
            slab = man.trim_by_plane(tangent.tolist(), d - 0.5).trim_by_plane((-tangent).tolist(), -(d + 0.5))
            slab = slab ^ mf.Manifold.cube([2.0 * near] * 3, True).translate([float(c) for c in pts[k]])
            if slab.is_empty():
                continue
            vol, ctr = _volume_centroid(slab)
            if vol > 1e-6:
                new[k], vols[k] = ctr, vol
        pts = new
    return pts, vols


def _centerline(man: mf.Manifold, axis: int, slabs: int = 24) -> Dict[str, Any]:
    """Medial polyline of the body along `axis` (slab centroids) with an optional circular-arc fit (arches)."""
    bb = np.asarray(man.bounding_box(), dtype=np.float64)
    lo, hi = float(bb[axis]), float(bb[axis + 3])
    nvec = np.zeros(3)
    nvec[axis] = 1.0
    edges = np.linspace(lo, hi, slabs + 1)
    pts: List[np.ndarray] = []
    vols: List[float] = []
    for a, b in zip(edges[:-1], edges[1:]):
        slab = man.trim_by_plane(nvec.tolist(), float(a)).trim_by_plane((-nvec).tolist(), -float(b))
        if slab.is_empty():
            continue
        vol, ctr = _volume_centroid(slab)
        if vol > 1e-6:
            pts.append(ctr)
            vols.append(vol)
    # Partial end slabs (a slanted or rounded end face) have their centroid off the axis: drop them.
    if len(pts) > 6:
        median = float(np.median(vols))
        while len(pts) > 4 and vols[0] < 0.6 * median:
            pts.pop(0)
            vols.pop(0)
        while len(pts) > 4 and vols[-1] < 0.6 * median:
            pts.pop()
            vols.pop()
    if len(pts) < 2:
        mid = 0.5 * (bb[:3] + bb[3:])
        p0, p1 = mid.copy(), mid.copy()
        p0[axis], p1[axis] = lo, hi
        pts = [p0, p1]
    poly = np.asarray(pts, dtype=np.float64)
    # Extend both ends along the end tangent up to the end face of the body (first exit of a ray).
    mesh = man.to_mesh()
    tris = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3][np.asarray(mesh.tri_verts, dtype=np.int64)]
    back = min(2, len(poly) - 1)

    def to_face(p_end: np.ndarray, p_in: np.ndarray, limit: float) -> np.ndarray:
        direction = p_end - p_in
        norm = float(np.linalg.norm(direction))
        if norm < 1e-9:
            return p_end.copy()
        direction = direction / norm
        t_hit, _f = _ray_hits(tris, p_end, direction)
        if len(t_hit) and float(t_hit[0]) <= limit:
            return p_end + float(t_hit[0]) * direction
        return p_end.copy()

    reach = 3.0 * (hi - lo) / slabs + 1.0
    first = to_face(poly[0], poly[back], reach)
    last = to_face(poly[-1], poly[-1 - back], reach)
    poly = np.vstack([first, poly, last])
    seg = np.linalg.norm(np.diff(poly, axis=0), axis=1)
    arc = np.concatenate([[0.0], np.cumsum(seg)])
    up_axis = 2 if axis != 2 else (0 if (bb[3] - bb[0]) >= (bb[4] - bb[1]) else 1)
    out: Dict[str, Any] = {"poly": poly, "arc": arc, "length": float(arc[-1]), "axis": axis, "up_axis": up_axis, "circle": None}

    # Circular-arc fit in the (axis, up) plane: exact radial joints for classic arches.
    # Only the central half of the samples is used: slab centroids near steep legs leave the true axis.
    inner = poly[1:-1]
    q = len(inner) // 4
    x, z = inner[q: len(inner) - q, axis], inner[q: len(inner) - q, up_axis]
    span = hi - lo
    curved = len(x) >= 5 and (float(z.max() - z.min()) > 0.03 * span)
    if curved:
        amat = np.stack([x, z, np.ones_like(x)], axis=1)
        sol, *_ = np.linalg.lstsq(amat, -(x * x + z * z), rcond=None)
        cx, cz = -0.5 * sol[0], -0.5 * sol[1]
        r2 = cx * cx + cz * cz - sol[2]
        if r2 > 0.0:
            radius = math.sqrt(r2)
            resid = np.sqrt((x - cx) ** 2 + (z - cz) ** 2) - radius
            if float(np.sqrt(np.mean(resid ** 2))) < 0.02 * radius and radius < 5.0 * span:
                verts = _verts(man)
                # Slab centroids are biased towards the intrados; refine on the true mid-line between the
                # inner and outer silhouette of the body (per angular bin), two passes.
                fit_error = float("inf")
                for _ in range(2):
                    va = np.arctan2(verts[:, up_axis] - cz, verts[:, axis] - cx)
                    vr = np.hypot(verts[:, axis] - cx, verts[:, up_axis] - cz)
                    a_mid = math.atan2(float(np.mean(z)) - cz, float(np.mean(x)) - cx)
                    va = (va - a_mid + math.pi) % (2.0 * math.pi) - math.pi
                    bins = np.clip(((va - va.min()) / max(float(np.ptp(va)), 1e-9) * 24).astype(np.int64), 0, 23)
                    mx, mz = [], []
                    for bi in range(24):
                        sel = bins == bi
                        if np.count_nonzero(sel) >= 2:
                            r_mid = 0.5 * (float(vr[sel].min()) + float(vr[sel].max()))
                            a_bin = a_mid + float(np.mean(va[sel]))
                            mx.append(cx + r_mid * math.cos(a_bin))
                            mz.append(cz + r_mid * math.sin(a_bin))
                    if len(mx) < 5:
                        break
                    mx_a, mz_a = np.asarray(mx), np.asarray(mz)
                    sol2, *_ = np.linalg.lstsq(np.stack([mx_a, mz_a, np.ones_like(mx_a)], axis=1),
                                               -(mx_a * mx_a + mz_a * mz_a), rcond=None)
                    r2b = 0.25 * (sol2[0] ** 2 + sol2[1] ** 2) - sol2[2]
                    if r2b <= 0.0:
                        break
                    cx, cz, radius = -0.5 * sol2[0], -0.5 * sol2[1], math.sqrt(r2b)
                    fit_error = float(np.max(np.abs(np.hypot(mx_a - cx, mz_a - cz) - radius)))
                if fit_error <= 0.005 * radius + 0.2:  # else: curved but not circular (parabola, catenary)
                    ang_mid = math.atan2(float(np.mean(z)) - cz, float(np.mean(x)) - cx)
                    ang = np.arctan2(verts[:, up_axis] - cz, verts[:, axis] - cx) - ang_mid
                    ang = (ang + math.pi) % (2.0 * math.pi) - math.pi
                    # The parameter grows with the chain axis coordinate.
                    a_lo, a_hi = float(ang.min()), float(ang.max())
                    probe = cx + radius * math.cos(ang_mid + a_lo)
                    start, end = (a_lo, a_hi) if probe <= cx + radius * math.cos(ang_mid + a_hi) else (a_hi, a_lo)
                    third = [a for a in range(3) if a not in (axis, up_axis)][0]
                    out["circle"] = {
                        "center": (cx, cz), "radius": radius, "start": ang_mid + start, "end": ang_mid + end,
                        "third": third, "third_mid": float(np.mean(poly[:, third])),
                    }
                    out["length"] = radius * abs(end - start)
    if out["circle"] is None and curved and len(poly) > 6:
        # Non-circular arch: slab centroids are only a first guess. Re-section the body perpendicular to the
        # local tangent (two passes), drop partial end sections and run both ends out to the end faces.
        cross = [a for a in range(3) if a != axis]
        near = 0.75 * float(np.hypot(bb[cross[0] + 3] - bb[cross[0]], bb[cross[1] + 3] - bb[cross[1]])) + 10.0
        pts_r, vols_r = _refine_axis(man, poly[1:-1], near)
        median = float(np.median(vols_r))
        keep = [k for k in range(len(pts_r)) if vols_r[k] >= 0.9 * median]
        if len(keep) >= 4:
            pts_r = pts_r[keep[0]: keep[-1] + 1]
            back = min(2, len(pts_r) - 1)
            reach = 6.0 * (hi - lo) / slabs + 1.0
            poly = np.vstack([to_face(pts_r[0], pts_r[back], reach), pts_r, to_face(pts_r[-1], pts_r[-1 - back], reach)])
            seg = np.linalg.norm(np.diff(poly, axis=0), axis=1)
            arc = np.concatenate([[0.0], np.cumsum(seg)])
            out.update({"poly": poly, "arc": arc, "length": float(arc[-1])})
    return out


def _centerline_point(cl: Dict[str, Any], u: float) -> Tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]:
    """Point, unit tangent and (for arcs) the outward radial direction at chain parameter u in [0, 1]."""
    u = float(min(1.0, max(0.0, u)))
    circ = cl["circle"]
    if circ is not None:
        ang = circ["start"] + (circ["end"] - circ["start"]) * u
        sgn = 1.0 if circ["end"] >= circ["start"] else -1.0
        p = np.zeros(3)
        t = np.zeros(3)
        r = np.zeros(3)
        p[cl["axis"]] = circ["center"][0] + circ["radius"] * math.cos(ang)
        p[cl["up_axis"]] = circ["center"][1] + circ["radius"] * math.sin(ang)
        p[circ["third"]] = circ["third_mid"]
        t[cl["axis"]], t[cl["up_axis"]] = -math.sin(ang) * sgn, math.cos(ang) * sgn
        r[cl["axis"]], r[cl["up_axis"]] = math.cos(ang), math.sin(ang)
        return p, t, r
    poly, arc = cl["poly"], cl["arc"]
    total = float(arc[-1])

    def at(sv: float) -> np.ndarray:
        sv = min(total, max(0.0, sv))
        return np.array([np.interp(sv, arc, poly[:, k]) for k in range(3)])

    sv = u * total
    h = max(0.02 * total, 1e-3)
    tangent = at(sv + h) - at(sv - h)
    fallback = np.zeros(3)
    fallback[cl["axis"]] = 1.0
    return at(sv), _unit(tangent, fallback=fallback), None


def _extrados_dir(base_normal: np.ndarray, radial: Optional[np.ndarray], bbox_ext: np.ndarray) -> np.ndarray:
    """Outward ("extrados") direction perpendicular to the joint normal: radial for arcs, else anti-gravity."""
    if radial is not None:
        cand = _perp_component(radial, base_normal)
        if float(np.linalg.norm(cand)) > 0.2:
            return _unit(cand)
    cand = _perp_component(np.array([0.0, 0.0, 1.0]), base_normal)
    if float(np.linalg.norm(cand)) > 0.2:
        return _unit(cand)
    # Vertical chain (column): take the horizontal axis with the smaller body extent.
    horiz = np.zeros(3)
    horiz[0 if bbox_ext[0] <= bbox_ext[1] else 1] = 1.0
    return _unit(_perp_component(horiz, base_normal), fallback=horiz)


def _local_section(man: mf.Manifold, origin: np.ndarray, normal: np.ndarray, s_hat: np.ndarray, t_hat: np.ndarray,
                   radius: float, half_thickness: float = 0.5) -> Optional[Dict[str, float]]:
    """Extents of the body cross-section around a joint in the (s, t) frame of the cut plane."""
    d = float(np.dot(normal, origin))
    slab = man.trim_by_plane(normal.tolist(), d - half_thickness).trim_by_plane((-normal).tolist(), -(d + half_thickness))
    if slab.is_empty():
        return None
    rel = _verts(slab) - origin[None, :]
    sv, tv = rel @ s_hat, rel @ t_hat
    keep = (np.abs(sv) <= radius) & (np.abs(tv) <= radius)
    if not np.any(keep):
        return None
    sv, tv = sv[keep], tv[keep]
    return {
        "s_min": float(sv.min()), "s_max": float(sv.max()), "t_min": float(tv.min()), "t_max": float(tv.max()),
        "hs": max(float(sv.max() - sv.min()), 1e-3), "ht": max(float(tv.max() - tv.min()), 1e-3),
    }


def _clamp(x: float, lo: float, hi: float) -> float:
    return float(max(lo, min(x, hi)))


def _saddle_amplitude(b_mm: float, nozzle_mm: float) -> float:
    """Saddle seat amplitude A = clamp(0.08 b, max(0.04 b, 4 d_n, 1.2), 0.15 b), never above 0.2 b."""
    a = _clamp(0.08 * b_mm, max(0.04 * b_mm, 4.0 * nozzle_mm, 1.2), 0.15 * b_mm)
    return float(min(a, 0.2 * b_mm))


def _float32_clean(man: mf.Manifold, weld_mm: float = 1e-4) -> Tuple[mf.Manifold, int]:
    """Weld vertices closer than ~`weld_mm` and drop the zero-area triangles they cause.

    Booleans leave vertex pairs that differ by 1e-8 mm; STL readers merge them and the collapsed triangles
    make the part look non-watertight. Two shifted rounding grids catch pairs straddling a cell border.
    Returns (manifold, removed_triangles); the input is returned unchanged when it is already clean or when
    welding would not give a valid manifold of the same volume.
    """
    mesh = man.to_mesh()
    verts = np.ascontiguousarray(np.asarray(mesh.vert_properties)[:, :3], dtype=np.float32)
    faces = np.asarray(mesh.tri_verts, dtype=np.int64)
    label = np.arange(len(verts))
    for shift in (0.0, 0.5):
        keys = np.floor(verts[label].astype(np.float64) / weld_mm + shift).astype(np.int64)
        _, first, inverse = np.unique(keys, axis=0, return_index=True, return_inverse=True)
        label = label[first[inverse.reshape(-1)]]
    welded = label[faces]
    keep = (welded[:, 0] != welded[:, 1]) & (welded[:, 1] != welded[:, 2]) & (welded[:, 0] != welded[:, 2])
    removed = int(np.count_nonzero(~keep))
    if removed == 0 and np.array_equal(label, np.arange(len(verts))):
        return man, 0
    used, compact = np.unique(welded[keep], return_inverse=True)
    try:
        rebuilt = mf.Manifold(mf.Mesh(
            vert_properties=np.ascontiguousarray(verts[used], dtype=np.float32),
            tri_verts=np.ascontiguousarray(compact.reshape(-1, 3), dtype=np.uint32),
        ))
    except Exception:
        return man, 0
    vol = float(man.volume())
    if rebuilt.status() != mf.Error.NoError or rebuilt.is_empty() or abs(float(rebuilt.volume()) - vol) > 1e-3 * max(vol, 1.0):
        return man, 0
    return rebuilt, removed


def _island_near_anchor(piece: mf.Manifold, anchor: Optional[np.ndarray], min_volume: float) -> Tuple[mf.Manifold, List[mf.Manifold]]:
    """Keep the solid island that belongs to the module (nearest to `anchor`, NOT the largest); return the others.

    `decompose()` also returns closed internal cavities as separate (negative-volume) shells; those must
    stay with their solid, so islands are separated by boolean difference, never by dropping shells.
    Without an anchor the largest island is kept.
    """
    solids = [isl for isl in piece.decompose() if not isl.is_empty() and float(isl.volume()) > min_volume]
    if len(solids) <= 1:
        return piece, []
    if anchor is None:
        solids.sort(key=lambda isl: -float(isl.volume()))
    else:
        solids.sort(key=lambda isl: float(np.linalg.norm(_volume_centroid(isl)[1] - anchor)))
    strays = [piece ^ other for other in solids[1:]]
    return piece ^ solids[0], strays


def _report_dropped(ledger: Optional[Dict[str, Any]], strays: Sequence[mf.Manifold], dust_mm3: float, where: str) -> None:
    """Book every piece of material that ends up in no module (never a silent loss)."""
    if ledger is None:
        return
    for stray in strays:
        vol, ctr = _volume_centroid(stray)
        ledger["dropped_mm3"] = ledger.get("dropped_mm3", 0.0) + float(vol)
        ledger.setdefault("warnings", []).append(
            f"{where}: oderwany kawałek bryły ({vol:.0f} mm³, środek [{ctr[0]:.1f}, {ctr[1]:.1f}, {ctr[2]:.1f}] mm) "
            "nie należy do żadnego modułu i został pominięty — połącz go z bryłą albo podziel osobno."
        )
    if dust_mm3 > 0.5:
        ledger["dropped_mm3"] = ledger.get("dropped_mm3", 0.0) + float(dust_mm3)
        ledger.setdefault("warnings", []).append(
            f"{where}: pominięto drobne oderwane okruchy materiału o łącznej objętości {dust_mm3:.1f} mm³."
        )


def _cut_chain(body: mf.Manifold, joints: List[Dict[str, Any]], anchors: List[np.ndarray], clearance_mm: float,
               depth: float, ledger: Optional[Dict[str, Any]] = None) -> List[mf.Manifold]:
    """Sequentially slice `body` at the joints (each knife acts on what is left) into len(joints)+1 modules.

    `ledger` (optional) collects the volume balance: `cut_mm3` (material handed to the knives), `kerf_mm3`
    (removed by the seam clearance) and `dropped_mm3` + `warnings` for detached islands that end up in no module.
    """
    min_vol = max(1.0, 1e-4 * float(body.volume()))
    modules: List[mf.Manifold] = []
    rest = body
    if ledger is not None:
        ledger["cut_mm3"] = ledger.get("cut_mm3", 0.0) + float(body.volume())
    for j, jt in enumerate(joints):
        lo = _knife(jt["origin"], jt["normal"], jt["s_hat"], jt["t_hat"], jt["s_coords"], jt["t_coords"],
                    jt["w"] - 0.5 * clearance_mm - _SEAM_EPS_MM, depth)
        hi = _knife(jt["origin"], jt["normal"], jt["s_hat"], jt["t_hat"], jt["s_coords"], jt["t_coords"],
                    jt["w"] + 0.5 * clearance_mm - _SEAM_EPS_MM, depth)
        before = float(rest.volume())
        piece = rest ^ lo
        rest = rest - hi
        if piece.is_empty() or rest.is_empty():
            raise SeamNotPossible(j + 1)
        if ledger is not None:
            ledger["kerf_mm3"] = ledger.get("kerf_mm3", 0.0) + before - float(piece.volume()) - float(rest.volume())
        whole = float(piece.volume())
        piece, strays = _island_near_anchor(piece, anchors[j], min_vol)
        dust = whole - float(piece.volume()) - sum(float(st.volume()) for st in strays)
        for stray in strays:  # e.g. the far leg of a tight arch caught by an unbounded half-space
            rest = rest + stray
        _report_dropped(ledger, [], dust, f"Moduł {j + 1}")
        modules.append(piece)
    whole = float(rest.volume())
    rest, strays = _island_near_anchor(rest, anchors[len(joints)], min_vol)
    dust = whole - float(rest.volume()) - sum(float(st.volume()) for st in strays)
    _report_dropped(ledger, strays, dust, f"Moduł {len(joints) + 1}")
    modules.append(rest)
    return modules


def _chain_roles(n: int, keystone: Optional[int]) -> Tuple[List[str], List[int]]:
    """Roles and assembly steps along a chain: abutments first, then segments towards the keystone, keystone last."""
    roles = ["segment"] * n
    roles[0] = roles[-1] = "abutment"
    order = [0, n - 1]
    if keystone is None:
        order = [0] + list(range(1, n))
        roles[-1] = "segment"
    else:
        roles[keystone] = "keystone"
        left, right = list(range(1, keystone)), list(range(n - 2, keystone, -1))
        while left or right:
            if left:
                order.append(left.pop(0))
            if right:
                order.append(right.pop(0))
        order.append(keystone)
    steps = [0] * n
    for step, mod in enumerate(order, start=1):
        steps[mod] = step
    return roles, steps


def _sign_continuous(vectors: List[np.ndarray]) -> List[np.ndarray]:
    out: List[np.ndarray] = []
    for v in vectors:
        if out and float(np.dot(v, out[-1])) < 0.0:
            v = -v
        out.append(v)
    return out


def _chain_mark_frames(setup: Dict[str, Any], n: int) -> List[Dict[str, Any]]:
    """Where a chain module may carry its number: side faces first, then extrados / intrados."""
    frames = []
    for i in range(n):
        mid = setup["mids"][i]
        ex = _extrados_dir(mid["tangent"], mid["radial"], setup["extents"])
        lateral = _unit(np.cross(mid["tangent"], ex))
        near = [setup["joints"][k] for k in (i - 1, i) if 0 <= k < len(setup["joints"])]
        frames.append({
            "dirs": [(lateral, ex), (-lateral, ex), (ex, mid["tangent"]), (-ex, mid["tangent"])],
            "seams": [(jt["origin"], jt["normal"], float(jt.get("mark_amp", np.max(np.abs(jt.get("w", 0.0)))))) for jt in near],
        })
    return frames


# --------------------------------------------------------------------------------------
# voussoir_wedge
# --------------------------------------------------------------------------------------

def _chain_setup(man: mf.Manifold, axis: int, n_modules: int, field: Optional[Dict[str, Any]],
                 cut_diagnostics: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Centreline, per-joint base frames (normal ~ e3 or the tangent) and per-module mid frames."""
    bb = np.asarray(man.bounding_box(), dtype=np.float64)
    ext = bb[3:] - bb[:3]
    cl = _centerline(man, axis, slabs=max(24, 4 * n_modules))
    cross = [a for a in range(3) if a != axis]
    radius = 0.75 * float(np.hypot(ext[cross[0]], ext[cross[1]])) + 10.0
    joints: List[Dict[str, Any]] = []
    for j in range(1, n_modules):
        origin, tangent, radial = _centerline_point(cl, j / n_modules)
        base, source = tangent, "centerline"
        e3 = sample_principal_axes(field, origin)["e3"] if field else None
        if e3 is not None:
            if float(np.dot(e3, tangent)) < 0.0:
                e3 = -e3
            if float(np.dot(e3, tangent)) >= math.cos(math.radians(35.0)):
                base, source = e3, "field_e3"
        joints.append({"origin": origin, "base": base, "tangent": tangent, "radial": radial, "source": source,
                       "ex": _extrados_dir(base, radial, ext)})
        cut_diagnostics.append({
            "axis": "CHAIN_" + "XYZ"[axis], "joint": j, "origin_mm": [round(float(v), 2) for v in origin],
            "normal_source": source, "stress_guided_applied": source == "field_e3",
        })
    mids = []
    for i in range(n_modules):
        p, t, r = _centerline_point(cl, (i + 0.5) / n_modules)
        e3 = sample_principal_axes(field, p)["e3"] if field else None
        mids.append({"point": p, "tangent": t, "radial": r, "e3": e3, "sigma3": sample_principal_axes(field, p)["sigma3"] if field else 0.0})
    comp = _sign_continuous([
        (m["e3"] if m["e3"] is not None else m["tangent"]) for m in mids
    ])
    for m, c in zip(mids, comp):
        if float(np.dot(c, m["tangent"])) < 0.0 and m["e3"] is None:
            c = -c
        m["compression"] = c
    return {"centerline": cl, "joints": joints, "mids": mids, "radius": radius, "extents": ext, "bbox": bb,
            "depth": 2.5 * float(np.linalg.norm(ext)) + 50.0}


def _chain_sag_mm(cl: Dict[str, Any]) -> float:
    """How far the middle of the chain axis hangs below the chord of its ends (> 0: inverted / hanging arch).

    Measured along gravity (-Z); a vertical chain (column) has no sag.
    """
    if cl["axis"] == 2:
        return 0.0
    ends = 0.5 * (_centerline_point(cl, 0.0)[0][2] + _centerline_point(cl, 1.0)[0][2])
    lowest = min(float(_centerline_point(cl, u)[0][2]) for u in np.linspace(0.25, 0.75, 9))
    return float(ends - lowest)


def _pick_keystone(setup: Dict[str, Any], n: int) -> int:
    """Rule 1: strongest compression in the upper third; rule 2: the crown; rule 3: the middle module."""
    cl, mids = setup["centerline"], setup["mids"]
    up = cl["up_axis"]
    heights = np.array([m["point"][up] for m in mids])
    rise = float(heights.max() - heights.min())
    k = (n - 1) // 2
    if rise > 0.05 * max(cl["length"], 1e-6):
        k = int(np.argmax(heights))
        sig = np.array([abs(m["sigma3"]) for m in mids])
        if float(sig.max()) > 0.0:
            cand = int(np.argmax(sig))
            if heights[cand] >= heights.min() + (2.0 / 3.0) * rise:
                k = cand
    return int(min(max(k, 1), n - 2))


def _split_voussoir(man: mf.Manifold, cuts: Sequence[int], clearance_mm: float, nozzle_mm: float, material: str,
                    field: Optional[Dict[str, Any]], wedge_angle_deg: Optional[float], ctx: Dict[str, Any],
                    friction_mu: Optional[float] = None, min_wall_mm: Optional[float] = None,
                    edge_land_mm: Optional[float] = None) -> Dict[str, Any]:
    axis, n = _chain_axis(cuts, "voussoir_wedge")
    if n < 3:
        raise ValueError("split_style='voussoir_wedge' wymaga co najmniej 3 modułów (2 podpory + zwornik).")
    a_def, a_min, a_max = wedge_angle_limits_deg(material, friction_mu=friction_mu)
    alpha = a_def
    if wedge_angle_deg is not None:
        alpha = float(wedge_angle_deg)
        max_allowed = max(WEDGE_MAX_DEG, a_max)
        if not math.isfinite(alpha) or not (WEDGE_MIN_DEG <= alpha <= max_allowed):
            raise ValueError(f"wedge_angle_deg={wedge_angle_deg!r} poza zakresem {WEDGE_MIN_DEG:g}..{max_allowed:g}°.")
        if alpha > a_max:
            ctx["warnings"].append(
                f"Kąt klina {alpha:g}° przekracza granicę samohamowności materiału {material!r} ({a_max:.1f}°); przycięto."
            )
            alpha = a_max
    eff_land = float(edge_land_mm) if edge_land_mm is not None else (float(min_wall_mm) if min_wall_mm is not None else 0.0)
    eff_wall = float(min_wall_mm) if min_wall_mm is not None else max(3.0 * float(nozzle_mm), 1.2)
    alpha_rad = math.radians(alpha)
    setup = _chain_setup(man, axis, n, field, ctx["cut_diagnostics"])
    sag = _chain_sag_mm(setup["centerline"])
    if sag > 0.05 * max(setup["centerline"]["length"], 1e-6):
        # The wedge must open against gravity (keystone dropped in from above). In a hanging / inverted arch
        # the extrados points down: the keystone would enter from below and the joints would be in tension.
        raise ValueError(
            f"voussoir_wedge: łuk odwrócony / zwisający (korona {sag:.1f} mm poniżej podpór) pracuje na rozciąganie — "
            "klin musiałby otwierać się w dół, wbrew kierunkowi obciążenia grawitacyjnego. Odwróć model "
            "(korona u góry) albo użyj split_style='condyle_tendon' (cięgno przenosi rozciąganie)."
        )
    keystone = _pick_keystone(setup, n)
    body = man

    amp_max = 0.0
    for j, jt in enumerate(setup["joints"], start=1):
        sign = 1.0 if j <= keystone else -1.0  # joints flare away from the keystone towards the extrados
        normal = _unit(math.cos(alpha_rad) * jt["base"] + sign * math.sin(alpha_rad) * jt["ex"])
        s_hat = _unit(_perp_component(jt["ex"], normal))
        t_hat = _unit(np.cross(normal, s_hat))
        sec = _local_section(body, jt["origin"], normal, s_hat, t_hat, setup["radius"])
        if sec is None:
            raise SeamNotPossible(j, missed=True)
        amp_t = _saddle_amplitude(min(sec["hs"], sec["ht"]), nozzle_mm)
        # Lateral ridge(s): enough cycles for a real shear/twist lock, slope kept printable (<= ~35 deg).
        cycles = int(_clamp(math.ceil(0.4 * sec["ht"] / (2.0 * math.pi * amp_t)), 1, 4))
        amp_t = min(amp_t, 0.7 * sec["ht"] / (2.0 * math.pi * cycles))
        # Along the insertion direction the saddle slope must stay below the wedge taper (collision-free drop-in).
        amp_s = min(amp_t, 0.2 * sec["hs"] * math.tan(alpha_rad))
        amp_max = max(amp_max, amp_t + amp_s)
        extra_s, extra_t = ctx["joint_breaks"](sec, "rails") if ctx.get("joint_breaks") else ([], [])
        far = setup["depth"]
        s_coords = _grid_coords(sec["s_min"], sec["s_max"], 20, far, extra=extra_s)
        t_coords = _grid_coords(sec["t_min"], sec["t_max"], 20, far, extra=extra_t)
        S, T = np.meshgrid(s_coords, t_coords, indexing="ij")
        s_n = np.clip((S - 0.5 * (sec["s_min"] + sec["s_max"])) / sec["hs"], -0.5, 0.5)
        t_n = np.clip((T - 0.5 * (sec["t_min"] + sec["t_max"])) / sec["ht"], -0.5, 0.5)
        # Doubly curved seat: a ridge across the width (crest at the centre) on a hollow along the height.
        w = amp_t * np.cos(2.0 * math.pi * cycles * t_n) + amp_s * (4.0 * s_n ** 2 - 1.0 / 3.0)
        if eff_land > 0.0:
            # Smooth perimeter taper so the saddle meets the outer skin without razor edges < min_wall_mm.
            b_lim = max(eff_land, 0.0)
            s_edge = np.minimum(S - sec["s_min"], sec["s_max"] - S)
            t_edge = np.minimum(T - sec["t_min"], sec["t_max"] - T)
            band_s = max(min(b_lim, 0.22 * sec["hs"]), 1e-6)
            band_t = max(min(b_lim, 0.22 * sec["ht"]), 1e-6)
            fs = np.clip(s_edge / band_s, 0.0, 1.0)
            ft = np.clip(t_edge / band_t, 0.0, 1.0)
            taper = (fs * fs * (3.0 - 2.0 * fs)) * (ft * ft * (3.0 - 2.0 * ft))
            w = w * taper
        if ctx.get("joint_w"):
            w = w + ctx["joint_w"](sec, S, T, "rails")
        jt.update({"normal": normal, "s_hat": s_hat, "t_hat": t_hat, "s_coords": s_coords, "t_coords": t_coords,
                   "w": w, "section": sec, "amp": amp_t + amp_s, "kind": "saddle_wedge", "tongue": "rails"})

    anchors = [m["point"] for m in setup["mids"]]
    if ctx.get("pre_cut"):
        body = ctx["pre_cut"](body, setup["joints"], setup)
    modules = _cut_chain(body, setup["joints"], anchors, clearance_mm, setup["depth"], ctx.get("ledger"))
    roles, steps = _chain_roles(n, keystone)
    rows: List[Dict[str, Any]] = []
    for i, mod in enumerate(modules):
        jts = setup["joints"]
        if i == 0 or i == n - 1:
            ins = np.array([0.0, 0.0, -1.0])  # abutments are simply put down
        elif i < keystone:
            ins = -jts[i - 1]["ex"]            # seat on the start-side neighbour
        elif i > keystone:
            ins = -jts[i]["ex"]                # seat on the end-side neighbour
        else:
            ins = -_unit(jts[i - 1]["ex"] + jts[i]["ex"], fallback=jts[i - 1]["ex"])
        bbm = np.asarray(mod.bounding_box(), dtype=np.float64)
        rows.append({
            "role": roles[i], "assembly_step": steps[i], "insertion_vector": _unit(ins),
            "local_compression_dir": _unit(setup["mids"][i]["compression"]),
            "recommended_explode_mm": recommended_explode_mm(float(np.max(bbm[3:] - bbm[:3])), amp_max),
            "feature_amplitude_mm": round(amp_max, 3), "joint_kind": "saddle_wedge",
            "min_seam_wall_mm": round(eff_land if eff_land > 0.0 else eff_wall, 3),
            "print_wall_ok": bool(eff_land >= eff_wall - 1e-6) if eff_land > 0.0 else None,
            # The engraved label is the PART number (file name / UI), not the assembly step.
            "label": "K" if roles[i] == "keystone" else str(i + 1),
        })
    frames = _chain_mark_frames(setup, n)
    cl = setup["centerline"]
    axis_pts = [_centerline_point(cl, u)[0] for u in np.linspace(0.0, 1.0, 49)]
    thrust = arch_pressure_line([(p[cl["axis"]], p[cl["up_axis"]]) for p in axis_pts],
                                min(jt["section"]["hs"] for jt in setup["joints"]))
    if thrust["applicable"] and thrust["code"] == "poza_rdzeniem":
        ctx["warnings"].append(
            "voussoir_wedge: linia ciśnień od ciężaru własnego wychodzi poza rdzeń przekroju, ale zostaje w przekroju "
            f"(|e| = {thrust['max_eccentricity_mm']} mm, rdzeń h/6 = {thrust['kern_limit_mm']} mm, "
            f"współczynnik geometryczny {thrust['geometric_safety_factor']}) — łuk stoi, styki częściowo rozwarte."
        )
    elif thrust["applicable"] and not thrust["ok"]:
        limit = thrust.get("section_limit_mm")
        detail = (f"|e| = {thrust['max_eccentricity_mm']} mm > h/2 = {limit} mm, " if limit is not None
                  and thrust["max_eccentricity_mm"] is not None else "")
        ctx["warnings"].append(
            "voussoir_wedge: żadna linia ciśnień od ciężaru własnego nie mieści się w przekroju "
            f"({detail}kod {thrust['code']}) — łuk nie stoi na samym ściskaniu: "
            "wymaga docisku (cięgno, ściąg) albo grubszego przekroju."
        )
    if thrust["code"] == "luk_plaski":
        ctx["warnings"].append(
            "voussoir_wedge: łańcuch prosty (belka klinowa, „flat arch”) — kliny działają tylko wtedy, gdy podpory "
            "przeniosą poziomy rozpór; bez oporu bocznego albo ściągu belka się rozsunie."
        )
    extra = {"pressure_line": thrust, "wedge_angle_deg": round(alpha, 3), "wedge_angle_max_deg": round(a_max, 3),
             # A wedge turns joint clearance into a drop of the keystone: g / sin(alpha).
             "keystone_settle_mm": round(clearance_mm / max(math.sin(alpha_rad), 1e-6), 2),
             "keystone_index": keystone + 1, "chain_axis": "XYZ"[axis],
             "centerline_kind": "arc" if setup["centerline"]["circle"] else "polyline"}
    return {"manifolds": modules, "modules": rows, "extra": extra, "mark_frames": frames}


# --------------------------------------------------------------------------------------
# Line of thrust ("does it stand without glue"): three-hinged arch under self-weight
# --------------------------------------------------------------------------------------

def _admissible_thrust_line(pts: np.ndarray, weight: np.ndarray, xm: np.ndarray, h0: float,
                            passes: int = 4) -> Optional[Dict[str, Any]]:
    """Admissible line of thrust with the smallest largest eccentricity (lower-bound theorem).

    Every funicular line of the vertical loads is z_t(x) = a + b x + M0(x) / H (M0: simply supported beam
    moment). The eccentricity is measured along the joint (normal to the axis): to first order
    e_k = (z_t(x_k) - z_k) / (n_z - n_x z_t'(x_k)), linear in (a, b, 1/H) once the slope z_t' is frozen, so
    min max|e_k| is a small linear program; the slope is refreshed in a few fixed-point passes.
    """
    from scipy.optimize import linprog

    x, z = pts[:, 0], pts[:, 1]
    if np.any(np.diff(x) < -1e-9):
        return None  # horseshoe: x is not a valid load abscissa
    xa, xb = float(x[0]), float(x[-1])
    span = xb - xa
    r_a = float(np.sum(weight * (xb - xm))) / span
    m0 = np.array([r_a * (xi - xa) - float(np.sum(weight[xm < xi] * (xi - xm[xm < xi]))) for xi in x])
    v0 = np.array([r_a - float(np.sum(weight[xm < xi])) for xi in x])
    tangent = np.gradient(pts, axis=0)
    tangent /= np.maximum(np.linalg.norm(tangent, axis=1, keepdims=True), 1e-12)
    n_x, n_z = -tangent[:, 1], tangent[:, 0]
    flip = n_z < 0.0
    n_x, n_z = np.where(flip, -n_x, n_x), np.where(flip, -n_z, n_z)
    b, c = float((z[-1] - z[0]) / span), 1.0 / max(float(h0), 1e-12)
    best: Optional[Dict[str, Any]] = None
    for _ in range(max(1, int(passes))):
        den = n_z - n_x * (b + c * v0)
        den = np.where(np.abs(den) < 0.05, np.where(den < 0.0, -0.05, 0.05), den)
        rows = np.stack([1.0 / den, x / den, m0 / den], axis=1)
        a_ub = np.vstack([np.column_stack([rows, -np.ones(len(x))]), np.column_stack([-rows, -np.ones(len(x))])])
        b_ub = np.concatenate([z / den, -z / den])
        res = linprog([0.0, 0.0, 0.0, 1.0], A_ub=a_ub, b_ub=b_ub,
                      bounds=[(None, None), (None, None), (1e-12, None), (0.0, None)], method="highs")
        if not res.success:
            break
        a, b, c, _t = (float(v) for v in res.x)
        ecc = (a + b * x + c * m0 - z) / den
        best = {"ecc": ecc, "thrust": 1.0 / c}
    return best


def arch_pressure_line(points_xz: Sequence[Sequence[float]], section_height_mm: float) -> Dict[str, Any]:
    """Line of thrust of an arch under self-weight: does it stand on compression alone?

    `points_xz`: arch axis in its plane (x horizontal, z up), ordered from one springing to the other;
    self-weight is proportional to the axis length (uniform section).

    Verdict (lower-bound theorem of limit analysis): the arch stands when SOME funicular line of its loads
    stays inside the section, so the admissible line with the smallest largest eccentricity is searched
    (`max_eccentricity_mm`). Two levels:
    - `in_kern` (|e| <= h/6): every joint is fully compressed;
    - `inside_section` (|e| <= h/2, `ok`): the arch stands, joints open partially (code `poza_rdzeniem`);
      beyond that it does not stand without a tie / tendon (code `poza_przekrojem`).
    `three_hinge` keeps the classic statically determinate line (hinges: both springings + crown) for
    reference; it is only one of the admissible lines and must not be used as the verdict. An arch whose
    crown is not above its springings carries tension instead of thrust (`odwrocony_luk`).
    """
    pts = np.asarray(points_xz, dtype=np.float64)
    h = float(section_height_mm)
    out: Dict[str, Any] = {"ok": False, "applicable": False, "code": "brak_osi", "max_eccentricity_mm": None,
                           "kern_limit_mm": round(h / 6.0, 3) if math.isfinite(h) and h > 0.0 else None}
    if pts.ndim != 2 or pts.shape[0] < 5 or pts.shape[1] != 2 or not np.all(np.isfinite(pts)) or not (h > 0.0):
        return out
    if pts[0, 0] > pts[-1, 0]:
        pts = pts[::-1]
    xa, za = pts[0]
    xb, zb = pts[-1]
    span = float(xb - xa)
    crown = int(np.argmax(pts[:, 1]))
    chord_z = za + (zb - za) * (pts[:, 0] - xa) / max(span, 1e-9)
    rise = float(pts[crown, 1] - chord_z[crown])
    sag = float(np.min(pts[:, 1] - chord_z))
    if span <= 1e-6:
        return out
    if rise < 0.02 * span:
        out.update({"code": "odwrocony_luk" if sag < -0.02 * span else "luk_plaski", "applicable": sag < -0.02 * span})
        return out
    out["applicable"] = True
    if crown in (0, len(pts) - 1):
        out["code"] = "brak_klucza"
        return out
    seg = pts[1:] - pts[:-1]
    weight = np.linalg.norm(seg, axis=1)                 # self-weight per segment, unit density
    xm = 0.5 * (pts[1:, 0] + pts[:-1, 0])
    total = float(weight.sum())
    left = xm < pts[crown, 0]
    xc, zc = pts[crown]
    # Three hinges. Unknowns V_A, H: (1) moments about B of the whole arch, (2) about the crown of the left part.
    a_mat = np.array([[span, -(zb - za)], [xc - xa, -(zc - za)]])
    b_vec = np.array([float(np.sum(weight * (xb - xm))), float(np.sum(weight[left] * (xc - xm[left])))])
    try:
        v_a, thrust = np.linalg.solve(a_mat, b_vec)
    except np.linalg.LinAlgError:
        out["code"] = "uklad_osobliwy"
        return out
    if not (thrust > 0.0):
        out["code"] = "odwrocony_luk"
        return out
    ecc = np.zeros(len(pts))
    for k, (x, z) in enumerate(pts):
        done = xm < x
        moment = v_a * (x - xa) - float(np.sum(weight[done] * (x - xm[done])))
        z_thrust = za + moment / thrust
        lo, hi = max(k - 1, 0), min(k + 1, len(pts) - 1)
        tangent = pts[hi] - pts[lo]
        cos_slope = abs(float(tangent[0])) / max(float(np.linalg.norm(tangent)), 1e-12)
        ecc[k] = (z_thrust - z) * cos_slope
    worst3 = int(np.argmax(np.abs(ecc)))
    three = {"max_eccentricity_mm": round(float(abs(ecc[worst3])), 3), "at_x_mm": round(float(pts[worst3, 0]), 2),
             "thrust_per_weight": round(float(thrust / max(total, 1e-12)), 4)}
    best = _admissible_thrust_line(pts, weight, xm, float(thrust))
    method = "minimax_admissible"
    if best is None or float(np.max(np.abs(best["ecc"]))) > abs(ecc[worst3]):
        best, method = {"ecc": ecc, "thrust": float(thrust)}, "three_hinge"
    worst = int(np.argmax(np.abs(best["ecc"])))
    e_max = float(abs(best["ecc"][worst]))
    in_kern = bool(e_max <= h / 6.0 + 1e-9)
    inside = bool(e_max <= 0.5 * h + 1e-9)
    out.update({
        "ok": inside, "code": "ok" if in_kern else ("poza_rdzeniem" if inside else "poza_przekrojem"),
        "in_kern": in_kern, "inside_section": inside, "method": method,
        "max_eccentricity_mm": round(e_max, 3), "at_x_mm": round(float(pts[worst, 0]), 2),
        "thrust_per_weight": round(float(best["thrust"] / max(total, 1e-12)), 4),
        "section_limit_mm": round(0.5 * h, 3),
        "geometric_safety_factor": None if e_max < 1e-9 else round(0.5 * h / e_max, 2),
        "three_hinge": three,
    })
    return out


# --------------------------------------------------------------------------------------
# osteomorphic_tia
# --------------------------------------------------------------------------------------

def osteomorphic_amplitude(edge_mm: float, thickness_mm: float, nozzle_mm: float, tile_mm: Optional[float] = None) -> float:
    """A = min(0.10 edge, 0.22 h, h/2 - max(3 d_n, 1.6), 0.18 edge[, 0.2 tile]); ValueError when the plate is too thin."""
    neck = 0.5 * thickness_mm - max(3.0 * nozzle_mm, 1.6)
    if neck <= 0.2:
        raise ValueError(
            f"osteomorphic_tia: płyta o grubości {thickness_mm:.1f} mm jest za cienka na zamek osteomorficzny "
            f"(szyjka h/2 - A musi mieć >= {max(3.0 * nozzle_mm, 1.6):.1f} mm)."
        )
    caps = [0.10 * edge_mm, 0.22 * thickness_mm, neck, 0.18 * edge_mm]
    if tile_mm is not None:
        caps.append(0.2 * tile_mm)
    return float(min(caps))


def _split_osteomorphic(man: mf.Manifold, cuts: Sequence[int], clearance_mm: float, nozzle_mm: float,
                        field: Optional[Dict[str, Any]], ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Tessellate a plate / beam into osteomorphic tiles: side faces w(s, t) = +-A sin(pi s) sin(pi t).

    The sign of every seam segment follows the assembly order (the later tile lies "over" the earlier one),
    which keeps the over/under relation acyclic: all tiles drop in along the plate normal, the keystone last,
    and can only be removed in reverse order. A plain checkerboard phase is cyclic and cannot be assembled.
    """
    split_axes = [a for a in range(3) if int(cuts[a]) > 1]
    if not 1 <= len(split_axes) <= 2:
        raise ValueError("split_style='osteomorphic_tia' obsługuje łańcuch (target_modules) albo siatkę 2D (grid_divisions).")
    bb = np.asarray(man.bounding_box(), dtype=np.float64)
    ext = bb[3:] - bb[:3]
    if len(split_axes) == 2:
        p_ax, q_ax = split_axes
        m_ax = [a for a in range(3) if a not in split_axes][0]
    else:
        p_ax = split_axes[0]
        rest_axes = [a for a in range(3) if a != p_ax]
        m_ax = 2 if 2 in rest_axes else min(rest_axes, key=lambda a: ext[a])
        q_ax = [a for a in rest_axes if a != m_ax][0]
    na, nb = int(cuts[p_ax]), int(cuts[q_ax])
    unit_vec = np.eye(3)
    p_hat, q_hat, m_hat = unit_vec[p_ax], unit_vec[q_ax], unit_vec[m_ax]
    thickness = float(ext[m_ax])
    lp, lq = float(ext[p_ax]) / na, float(ext[q_ax]) / nb
    amp_p = osteomorphic_amplitude(lq, thickness, nozzle_mm, tile_mm=lp)   # seams with normal p (edge along q)
    amp_q = osteomorphic_amplitude(lp, thickness, nozzle_mm, tile_mm=lq) if nb > 1 else 0.0
    for amp, edge in ((amp_p, lq), (amp_q, lp)):
        if amp > 0.0 and amp < 0.06 * edge:
            ctx["warnings"].append(
                f"osteomorphic_tia: A/bok = {amp / edge:.3f} < 0.06 (płyta cienka względem kafla {edge:.0f} mm) — zazębienie płytkie."
            )
        if amp > 0.0 and clearance_mm > 0.25 * amp:
            ctx["warnings"].append(f"osteomorphic_tia: luz {clearance_mm:.2f} mm zjada ponad 25% amplitudy {amp:.2f} mm.")

    tiles = [(i, j) for j in range(nb) for i in range(na)]

    def center_of(i: int, j: int) -> np.ndarray:
        c = 0.5 * (bb[:3] + bb[3:])
        c[p_ax] = bb[p_ax] + (i + 0.5) * lp
        c[q_ax] = bb[q_ax] + (j + 0.5) * lq
        return c

    def interior(i: int, j: int) -> bool:
        return (0 < i < na - 1) and (nb == 1 or 0 < j < nb - 1)

    inner = [t for t in tiles if interior(*t)]
    keystone: Optional[Tuple[int, int]] = None
    if inner:
        mid = ((na - 1) // 2, (nb - 1) // 2)
        keystone = min(inner, key=lambda t: (max(abs(t[0] - mid[0]), abs(t[1] - mid[1])), t[1], t[0]))
        if field:
            sig = {t: abs(sample_principal_axes(field, center_of(*t))["sigma3"]) for t in inner}
            best = max(inner, key=lambda t: sig[t])
            if sig[best] > 1.05 * sig[keystone]:
                keystone = best

    def dist(t: Tuple[int, int]) -> int:
        # Manhattan distance: every tile has a neighbour one step closer to the keystone, i.e. a LATER
        # neighbour lying over it, so no tile but the keystone can be lifted out of the finished plate.
        return (abs(t[0] - keystone[0]) + abs(t[1] - keystone[1])) if keystone else 0

    ordered = sorted((t for t in tiles if t != keystone), key=lambda t: (interior(*t), -dist(t), t[1], t[0]))
    if keystone:
        ordered.append(keystone)
    step = {t: k for k, t in enumerate(ordered, start=1)}

    far = 2.5 * float(np.linalg.norm(ext)) + 50.0
    m_mid = 0.5 * (bb[m_ax] + bb[m_ax + 3])

    def seam(normal_ax: int, along_ax: int, index: int, n_seg: int, seg_len: float, amp: float, pair) -> Dict[str, Any]:
        origin = np.zeros(3)
        origin[normal_ax] = bb[normal_ax] + index * (ext[normal_ax] / (na if normal_ax == p_ax else nb))
        origin[along_ax] = bb[along_ax]
        origin[m_ax] = m_mid
        breaks = [k * seg_len for k in range(n_seg + 1)]
        s_coords = _grid_coords(0.0, n_seg * seg_len, 12 * n_seg, far, extra=breaks)
        t_coords = _grid_coords(-0.5 * thickness, 0.5 * thickness, 10, far)
        S, T = np.meshgrid(s_coords, t_coords, indexing="ij")
        seg = np.clip(np.floor(S / seg_len), 0, n_seg - 1).astype(np.int64)
        s_loc = np.clip(S / seg_len - seg, 0.0, 1.0)
        sign = np.array([1.0 if step[pair(k)[1]] > step[pair(k)[0]] else -1.0 for k in range(n_seg)])
        z_n = np.clip(T / thickness, -0.5, 0.5)
        w = -amp * sign[seg] * np.sin(math.pi * s_loc) * np.sin(math.pi * z_n)
        return {"origin": origin, "normal": unit_vec[normal_ax], "s_hat": unit_vec[along_ax], "t_hat": m_hat,
                "s_coords": s_coords, "t_coords": t_coords, "w": w, "amp": amp, "kind": "osteomorphic",
                "section": {"s_min": 0.0, "s_max": n_seg * seg_len, "t_min": -0.5 * thickness, "t_max": 0.5 * thickness,
                            "hs": n_seg * seg_len, "ht": thickness}}

    p_seams = [seam(p_ax, q_ax, i, nb, lq, amp_p, lambda k, i=i: ((i - 1, k), (i, k))) for i in range(1, na)]
    q_seams = [seam(q_ax, p_ax, j, na, lp, amp_q, lambda k, j=j: ((k, j - 1), (k, j))) for j in range(1, nb)]
    for idx, sm in enumerate(p_seams + q_seams, start=1):
        ctx["cut_diagnostics"].append({
            "axis": "TIA_" + "XYZ"[int(np.argmax(np.abs(sm["normal"])))], "joint": idx,
            "origin_mm": [round(float(v), 2) for v in sm["origin"]], "amplitude_mm": round(sm["amp"], 3),
            "stress_guided_applied": False,
        })
    body = ctx["pre_cut"](man, p_seams + q_seams, None) if ctx.get("pre_cut") else man

    strip_anchors = [center_of(i, (nb - 1) // 2) for i in range(na)]
    ledger = ctx.get("ledger")
    strips = _cut_chain(body, p_seams, strip_anchors, clearance_mm, far, ledger) if p_seams else [body]
    grid: Dict[Tuple[int, int], mf.Manifold] = {}
    for i, strip in enumerate(strips):
        if q_seams and ledger is not None:
            ledger["cut_mm3"] = ledger.get("cut_mm3", 0.0) - float(strip.volume())  # a strip is not new material
        cells = (_cut_chain(strip, q_seams, [center_of(i, j) for j in range(nb)], clearance_mm, far, ledger)
                 if q_seams else [strip])
        for j, cell in enumerate(cells):
            grid[(i, j)] = cell

    amp_max = max(amp_p, amp_q)
    key_center = center_of(*keystone) if keystone else 0.5 * (bb[:3] + bb[3:])
    modules, rows = [], []
    for t in tiles:
        mod = grid[t]
        ctr = center_of(*t)
        comp = sample_principal_axes(field, ctr)["e3"] if field else None
        if comp is None:
            comp = _unit(_perp_component(key_center - ctr, m_hat), fallback=p_hat)
        role = "keystone" if t == keystone else ("segment" if interior(*t) else "abutment")
        if keystone is None:
            role = "abutment" if step[t] == 1 else "segment"
        bbm = np.asarray(mod.bounding_box(), dtype=np.float64)
        modules.append(mod)
        rows.append({
            "role": role, "assembly_step": step[t], "insertion_vector": -m_hat,
            "local_compression_dir": _unit(comp, fallback=p_hat),
            "recommended_explode_mm": recommended_explode_mm(float(np.max(bbm[3:] - bbm[:3])), amp_max),
            "feature_amplitude_mm": round(amp_max, 3), "joint_kind": "osteomorphic",
            "grid_index": [int(t[0]), int(t[1])], "label": "K" if role == "keystone" else str(len(modules)),
        })
    extra = {"grid_divisions": [na, nb], "plate_normal": _vec3(m_hat),
             "osteomorphic_amplitude_mm": [round(amp_p, 3), round(amp_q, 3)],
             "keystone_index": (tiles.index(keystone) + 1) if keystone else None}
    frames = []
    for (i, j) in tiles:
        near = [p_seams[k] for k in (i - 1, i) if 0 <= k < len(p_seams)] + [q_seams[k] for k in (j - 1, j) if 0 <= k < len(q_seams)]
        frames.append({"dirs": [(m_hat, q_hat), (-m_hat, q_hat), (q_hat, m_hat), (-q_hat, m_hat),
                                (p_hat, m_hat), (-p_hat, m_hat)],
                       "seams": [(sm["origin"], sm["normal"], sm["amp"]) for sm in near]})
    return {"manifolds": modules, "modules": rows, "extra": extra, "mark_frames": frames}


# --------------------------------------------------------------------------------------
# condyle_tendon
# --------------------------------------------------------------------------------------

def _rod(p0: np.ndarray, p1: np.ndarray, radius: float, segments: int = 20) -> Optional[mf.Manifold]:
    """Cylinder of `radius` from p0 to p1."""
    axis = np.asarray(p1, dtype=np.float64) - np.asarray(p0, dtype=np.float64)
    length = float(np.linalg.norm(axis))
    if length < 1e-6:
        return None
    z = axis / length
    helper = np.array([1.0, 0.0, 0.0]) if abs(z[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    x = _unit(np.cross(helper, z))
    y = np.cross(z, x)
    mat = np.column_stack([x, y, z, np.asarray(p0, dtype=np.float64)])
    return mf.Manifold.cylinder(length, float(radius), float(radius), int(segments), False).transform(mat.tolist())


def _tube(path: np.ndarray, radius: float, segments: int = 20) -> mf.Manifold:
    """Swept channel: cylinders along the polyline, spheres on the inner vertices (no gaps at bends)."""
    solids: List[mf.Manifold] = []
    for a, b in zip(path[:-1], path[1:]):
        rod = _rod(a, b, radius, segments)
        if rod is not None:
            solids.append(rod)
    for v in path[1:-1]:
        solids.append(mf.Manifold.sphere(float(radius), int(segments)).translate([float(c) for c in v]))
    if not solids:
        raise RuntimeError("Ścieżka kanału cięgna jest zdegenerowana.")
    return mf.Manifold.batch_boolean(solids, mf.OpType.Add) if len(solids) > 1 else solids[0]


def _min_bend_radius(path: np.ndarray) -> float:
    """Smallest circumscribed-circle radius over consecutive point triples (inf for a straight path)."""
    best = float("inf")
    for a, b, c in zip(path[:-2], path[1:-1], path[2:]):
        ab, bc, ac = np.linalg.norm(b - a), np.linalg.norm(c - b), np.linalg.norm(c - a)
        area2 = float(np.linalg.norm(np.cross(b - a, c - a)))
        if area2 > 1e-9 * max(ab * bc, 1e-12):
            best = min(best, float(ab * bc * ac / (2.0 * area2)))
    return best


def _split_condyle(man: mf.Manifold, cuts: Sequence[int], clearance_mm: float, nozzle_mm: float,
                   field: Optional[Dict[str, Any]], tendon_diameter_mm: float, ctx: Dict[str, Any],
                   cover_mm: Optional[float] = None, min_wall_mm: Optional[float] = None,
                   tendon_count: int = 1, tendon_spacing_mm: Optional[float] = None) -> Dict[str, Any]:
    """Ball-and-socket / saddle condyle joints threaded on one or more continuous post-tensioning ducts."""
    axis, n = _chain_axis(cuts, "condyle_tendon")
    dia = float(tendon_diameter_mm)
    if not math.isfinite(dia) or not (1.0 <= dia <= 100.0):
        raise ValueError(f"tendon_diameter_mm={tendon_diameter_mm!r} poza zakresem 1..100 mm.")
    t_count = max(1, int(tendon_count or 1))
    radius = 0.5 * dia
    if cover_mm is not None:
        cover = float(cover_mm)
    else:
        cover = max(float(min_wall_mm or 0.0), 3.0 * nozzle_mm, 1.8)
    setup = _chain_setup(man, axis, n, field, ctx["cut_diagnostics"])
    cl = setup["centerline"]

    # 1) Joint frames (no wedge: the tendon, not friction, closes the chain).
    for j, jt in enumerate(setup["joints"], start=1):
        normal = _unit(jt["base"])
        s_hat = _unit(_perp_component(jt["ex"], normal))
        t_hat = _unit(np.cross(normal, s_hat))
        sec = _local_section(man, jt["origin"], normal, s_hat, t_hat, setup["radius"])
        if sec is None:
            raise SeamNotPossible(j, missed=True)
        jt.update({"normal": normal, "s_hat": s_hat, "t_hat": t_hat, "section": sec})
    b_min = min(min(jt["section"]["hs"], jt["section"]["ht"]) for jt in setup["joints"])
    if radius + cover > 0.5 * b_min - 0.5:
        raise ValueError(
            f"condyle_tendon: przekrój {b_min:.1f} mm jest za mały na kanał Ø{dia:g} mm z otuliną {cover:.1f} mm."
        )

    # 2) Tendon axis: medial line, pushed towards the tension side (e1 zone) when the FEM field shows one.
    samples = max(12, 4 * n)
    us = np.linspace(0.0, 1.0, samples + 1)
    frames = [_centerline_point(cl, float(u)) for u in us]
    ex_dirs = [_extrados_dir(t, r, setup["extents"]) for (_p, t, r) in frames]
    shift, zone = 0.0, "medial_axis"
    if field:
        probe = 0.25 * b_min
        balance = 0.0
        for (p, _t, _r), ex in zip(frames, ex_dirs):
            balance += sample_principal_axes(field, p + probe * ex, window=0)["sigma1"]
            balance -= sample_principal_axes(field, p - probe * ex, window=0)["sigma1"]
        hs_min = min(jt["section"]["hs"] for jt in setup["joints"])
        room = 0.5 * hs_min - radius - cover - 1.0
        if abs(balance) > 1e-9 and room > 0.5:
            shift = math.copysign(min(0.2 * hs_min, room), balance)
            zone = "tension_e1"
    path = np.asarray([p + shift * ex for (p, _t, _r), ex in zip(frames, ex_dirs)], dtype=np.float64)
    if cl["circle"] is None and len(path) > 3:
        for _ in range(2):  # Chaikin corner cutting, end points kept
            q = 0.75 * path[:-1] + 0.25 * path[1:]
            r = 0.25 * path[:-1] + 0.75 * path[1:]
            path = np.vstack([path[:1], np.column_stack([q, r]).reshape(-1, 3), path[-1:]])
    bend = _min_bend_radius(path)
    bend_min = max(3.0 * dia, 15.0)
    if bend < bend_min:
        ctx["warnings"].append(
            f"condyle_tendon: promień gięcia kanału {bend:.0f} mm < {bend_min:.0f} mm — cięgno giętkie, nie sztywny pręt."
        )
    t_start, t_end = _unit(path[1] - path[0]), _unit(path[-1] - path[-2])
    drill = np.vstack([path[:1] - 6.0 * t_start, path, path[-1:] + 6.0 * t_end])
    cb_radius, cb_depth = radius + max(2.0, 0.08 * dia), max(3.0, 0.15 * dia)
    all_tendon_paths: List[np.ndarray] = []
    if t_count == 1:
        all_tendon_paths.append(path)
    else:
        # Parallel transverse duct offsets (for multi-tendon concrete ribs)
        ht_min = min(jt["section"]["ht"] for jt in setup["joints"])
        lat_axis = np.array([0.0, 1.0, 0.0], dtype=np.float64) if axis != 1 else np.array([1.0, 0.0, 0.0], dtype=np.float64)
        max_span = max(0.0, ht_min - 2.0 * (radius + cover))
        if tendon_spacing_mm is not None:
            spacing = float(tendon_spacing_mm)
        else:
            spacing = max_span / max(t_count - 1, 1) if max_span > 0 else 0.0
        offsets = (np.arange(t_count, dtype=np.float64) - 0.5 * (t_count - 1)) * spacing
        for off in offsets:
            all_tendon_paths.append(path + off * lat_axis[None, :])
    drill_solids: List[mf.Manifold] = []
    for p_cur in all_tendon_paths:
        drill = np.vstack([p_cur[:1] - 6.0 * t_start, p_cur, p_cur[-1:] + 6.0 * t_end])
        drill_solids.append(_tube(drill, radius))
        drill_solids.append(_rod(p_cur[0] - 6.0 * t_start, p_cur[0] + cb_depth * t_start, cb_radius))
        drill_solids.append(_rod(p_cur[-1] + 6.0 * t_end, p_cur[-1] - cb_depth * t_end, cb_radius))
    channel = mf.Manifold.batch_boolean(drill_solids, mf.OpType.Add)
    bores: List[Optional[mf.Manifold]] = []
    # 3) Condyle height-fields centred on the duct.
    amp_max, kinds = 0.0, []
    for j, jt in enumerate(setup["joints"], start=1):
        sec = jt["section"]
        idx = int(np.argmin(np.linalg.norm(path - jt["origin"][None, :], axis=1)))
        rel = path[idx] - jt["origin"]
        s_p, t_p = float(rel @ jt["s_hat"]), float(rel @ jt["t_hat"])
        b = min(sec["hs"], sec["ht"])
        edge = min(s_p - sec["s_min"], sec["s_max"] - s_p, t_p - sec["t_min"], sec["t_max"] - t_p)
        ball_r = _clamp(0.35 * b, 6.0, 0.45 * b)
        cap_r = min(0.8 * ball_r, edge - max(3.0 * nozzle_mm, 1.2))
        if cap_r < radius + cover:
            raise ValueError(
                f"condyle_tendon: przekrój przy szwie {j} ({b:.1f} mm) nie mieści główki kłykcia wokół kanału Ø{dia:g} mm."
            )
        probe = sample_principal_axes(field, jt["origin"]) if field else None
        kind = "ball"
        if probe and probe["valid"]:
            lead = max(abs(probe["sigma1"]), abs(probe["sigma3"]))
            if lead > 0.0 and abs(probe["sigma2"]) < 0.6 * lead and probe["e1"] is not None:
                kind = "saddle"  # bending in one plane: keep flexion, lock the transverse shift
        extra_s, extra_t = ctx["joint_breaks"](sec, "ring") if ctx.get("joint_breaks") else ([], [])
        s_coords = _grid_coords(s_p - cap_r, s_p + cap_r, 20, setup["depth"], extra=extra_s)
        t_coords = _grid_coords(t_p - cap_r, t_p + cap_r, 20, setup["depth"], extra=extra_t)
        S, T = np.meshgrid(s_coords, t_coords, indexing="ij")
        ds, dt = S - s_p, T - t_p
        rho2 = np.clip((ds * ds + dt * dt) / (cap_r * cap_r), 0.0, 1.0)
        height = ball_r - math.sqrt(ball_r * ball_r - cap_r * cap_r)
        if kind == "ball":
            w = np.sqrt(np.maximum(ball_r * ball_r - rho2 * cap_r * cap_r, 0.0)) - (ball_r - height)
            w = np.where(rho2 < 1.0, w, 0.0)
        else:
            w = 2.6 * height * (ds * ds - dt * dt) / (cap_r * cap_r) * (1.0 - rho2) ** 2
        amp = float(np.max(np.abs(w)))
        if ctx.get("joint_w"):
            w = w + ctx["joint_w"](sec, S, T, "ring")
        amp_max = max(amp_max, amp)
        kinds.append(kind)
        jt.update({"s_coords": s_coords, "t_coords": t_coords, "w": w, "amp": amp, "kind": "condyle_" + kind, "tongue": "ring",
                   "condyle_radius_mm": round(ball_r, 3), "condyle_cap_radius_mm": round(cap_r, 3)})

    # 4) Seam joinery first (bossing must not plug the duct), then drill the duct, then cut.
    body = man
    if ctx.get("pre_cut"):
        body = ctx["pre_cut"](body, setup["joints"], setup)
    body = body - mf.Manifold.batch_boolean([channel] + [b for b in bores if b is not None], mf.OpType.Add)
    anchors = [m["point"] for m in setup["mids"]]
    modules = _cut_chain(body, setup["joints"], anchors, clearance_mm, setup["depth"], ctx.get("ledger"))
    roles, steps = _chain_roles(n, None)
    rows: List[Dict[str, Any]] = []
    for i, mod in enumerate(modules):
        ins = np.array([0.0, 0.0, -1.0]) if i == 0 else -setup["joints"][i - 1]["normal"]
        bbm = np.asarray(mod.bounding_box(), dtype=np.float64)
        row = {
            "role": roles[i], "assembly_step": steps[i], "insertion_vector": _unit(ins),
            "local_compression_dir": _unit(setup["mids"][i]["compression"]),
            "recommended_explode_mm": recommended_explode_mm(float(np.max(bbm[3:] - bbm[:3])), amp_max),
            "feature_amplitude_mm": round(amp_max, 3),
            "joint_kind": setup["joints"][min(i, n - 2)]["kind"], "label": str(i + 1),
        }
        if i in (0, n - 1):
            row["tendon_anchor"] = True
        rows.append(row)
    extra = {
        "tendon_paths_mm": [[[float(c) for c in pt] for pt in p_cur] for p_cur in all_tendon_paths],
        "tendon_count": t_count,
        "tendon_radius_mm": radius,
        "tendon_diameter_mm": dia,
        "tendon_zone": zone,
        "tendon_cover_mm": round(cover, 2),
        "tendon_min_bend_radius_mm": None if not math.isfinite(bend) else round(bend, 1),
        "tendon_counterbore": {
            "diameter_mm": round(2.0 * cb_radius, 2), "depth_mm": cb_depth,
            "centers_mm": [_vec3(path[0]), _vec3(path[-1])], "axes": [_vec3(t_start), _vec3(-t_end)],
        },
        "condyle_kinds": kinds, "chain_axis": "XYZ"[axis],
        "centerline_kind": "arc" if cl["circle"] else "polyline",
        "condyle_head_width_mm": round(2.0 * max(jt["condyle_cap_radius_mm"] for jt in setup["joints"]), 3),
    }
    return {"manifolds": modules, "modules": rows, "extra": extra, "mark_frames": _chain_mark_frames(setup, n)}


# --------------------------------------------------------------------------------------
# joinery_target: Epiphysis Seam Bossing (direct_print) / external flange (segmented_formwork)
# --------------------------------------------------------------------------------------

def formwork_flange_dims(nozzle_mm: float) -> Dict[str, float]:
    """Tongue-and-groove flange dimensions [mm] derived from the nozzle (see D8.md, section 3)."""
    d = float(nozzle_mm)
    tongue_w = max(2.5 * d, 1.6)
    tongue_h = max(2.0, 1.5 * d)
    inner_meat = max(3.0 * d, 1.2)
    hole_d = 4.5  # M4 clearance
    hole_offset = inner_meat + tongue_w + 2.0 * tongue_h + 1.0 + 0.5 * hole_d
    return {
        "tongue_width_mm": tongue_w, "tongue_height_mm": tongue_h, "inner_meat_mm": inner_meat,
        "bolt_hole_diameter_mm": hole_d, "bolt_hole_offset_mm": hole_offset,
        "wing_width_mm": hole_offset + 0.5 * hole_d + max(4.0 * d, 1.6),
        "collar_width_mm": max(3.0, 6.0 * d), "half_length_mm": max(6.0, 3.0 * tongue_h),
    }


def _seam_shell(seam: Dict[str, Any], half: float, depth: float) -> mf.Manifold:
    """Thin solid layer |h - w(s, t)| <= half that follows the (wavy) seam surface."""
    args = (seam["origin"], seam["normal"], seam["s_hat"], seam["t_hat"], seam["s_coords"], seam["t_coords"])
    return _knife(*args, seam["w"] + half, depth) - _knife(*args, seam["w"] - half, depth)


def _shrunk_hull(local: mf.Manifold, seam: Dict[str, Any]) -> mf.Manifold:
    """Convex hull of the thin seam layer, pulled 0.02 mm inside the outer skin (in the seam plane only).

    Faces of added material must overlap the wall instead of coinciding with it, otherwise the boolean
    union keeps zero-thickness seams that break the STL.
    """
    hull = local.hull()
    bb = np.asarray(hull.bounding_box(), dtype=np.float64)
    center = 0.5 * (bb[:3] + bb[3:])
    k = 0.02 / max(0.5 * float(np.linalg.norm(bb[3:] - bb[:3])), 1.0)
    in_plane = np.outer(seam["s_hat"], seam["s_hat"]) + np.outer(seam["t_hat"], seam["t_hat"])
    mat = np.eye(3) - k * in_plane
    return hull.transform(np.column_stack([mat, center - mat @ center]).tolist())


def _envelope_prism(body: mf.Manifold, local: mf.Manifold, seam: Dict[str, Any], half: float, depth: float,
                    box: Optional[mf.Manifold]) -> mf.Manifold:
    """Local convex envelope of the part around a seam, tall enough to contain every seam feature.

    = (hull of the thin seam layer, extruded along the seam normal) AND (hull of a thicker layer of the
    body). The first keeps curved parts (arches) from bulging into the intrados, the second keeps tilted
    wedge seams inside the real outer faces. Intersected with the seam shell it yields a layer that follows
    condyle heads and tongues across a cavity.
    """
    reach = float(np.max(np.abs(seam["w"]))) + half + 1.0
    hull = _shrunk_hull(local, seam)
    prism = mf.Manifold.batch_hull([hull.translate((sgn * reach * seam["normal"]).tolist()) for sgn in (-1.0, 1.0)])
    thick = _seam_shell(seam, reach, depth)
    if box is not None:
        thick = thick ^ box
    thick_local = body ^ thick
    return prism if thick_local.is_empty() else (prism ^ thick_local.hull())


def _layer_is_porous(local: mf.Manifold, seam: Dict[str, Any], min_area_mm2: float = 0.2) -> bool:
    """True when the seam layer, seen along the seam normal, has holes or falls apart into islands.

    This separates real pores / cavities (bionic_infill, lattices, hollow_shell) from the harmless outer
    concavity of a curved solid part, which must not be "filled".
    """
    rot = np.vstack([seam["s_hat"], seam["t_hat"], seam["normal"]])
    flat = local.transform(np.column_stack([rot, np.zeros(3)]).tolist()).project()
    outers = holes = 0
    for poly in flat.to_polygons():
        pts = np.asarray(poly, dtype=np.float64)
        x, y = pts[:, 0], pts[:, 1]
        area = 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
        if area > min_area_mm2:
            outers += 1
        elif area < -min_area_mm2:
            holes += 1
    return holes > 0 or outers > 1


def _near_box(seam: Dict[str, Any], half: Optional[float]) -> Optional[mf.Manifold]:
    if half is None:
        return None
    return mf.Manifold.cube([2.0 * half] * 3, True).translate([float(c) for c in seam["origin"]])


def _epiphysis_boss(body: mf.Manifold, seams: List[Dict[str, Any]], nozzle_mm: float, clearance_mm: float,
                    depth: float, near: Optional[float], stats: Dict[str, Any]) -> mf.Manifold:
    """Close pores / cavities around every seam inside the local convex envelope of the part.

    After the cut each side of the joint lands in >= 3 x nozzle of solid material (also in bionic_infill,
    lattices and hollow_shell). A solid body is left untouched.
    """
    half_min = 3.0 * nozzle_mm + 0.5 * clearance_mm + 2.0 * _SEAM_EPS_MM
    added_total, bossed = 0.0, 0
    for seam in seams:
        # Keyed joints (dovetail, bayonet) reach deep into the part: the solid zone must cover the whole lock.
        half = max(half_min, float(seam.get("boss_half_mm", 0.0)))
        shell = _seam_shell(seam, half, depth)
        box = _near_box(seam, near)
        if box is not None:
            shell = shell ^ box
        local = body ^ shell
        if local.is_empty():
            continue
        fill = _shrunk_hull(local, seam) ^ shell
        gap = float(fill.volume()) - float(local.volume())
        if gap <= 0.5 or not (_layer_is_porous(local, seam) or gap > 0.08 * float(fill.volume())):
            continue  # the seam already lands in solid material: leave the part untouched
        if str(seam.get("kind", "")).startswith("condyle"):
            # A condyle head rises above the thin layer: build it across the cavity as well.
            fill = fill + (_envelope_prism(body, local, seam, half, depth, box) ^ shell)
        before = float(body.volume())
        body = body + fill
        added_total += float(body.volume()) - before
        bossed += 1
    stats.update({
        "epiphysis_boss_mm": round(3.0 * nozzle_mm, 3), "min_seam_material_mm": round(3.0 * nozzle_mm, 3),
        "seams_bossed": bossed, "added_volume_mm3": round(added_total, 1),
    })
    return body


def _formwork_collars(body: mf.Manifold, seams: List[Dict[str, Any]], nozzle_mm: float, depth: float,
                      near: Optional[float], stats: Dict[str, Any]) -> mf.Manifold:
    """External flange around every seam (tongue-and-groove lives in the seam height-field) + M4 ears.

    The collar is built outside the local convex envelope. Whether the pour lumen really stays open is
    measured later on the finished modules (`_lumen_intrusion_mm3`): the void found here inside the envelope
    of every seam is kept in `stats["_lumen_regions"]` together with its narrowest width.
    """
    dims = formwork_flange_dims(nozzle_mm)
    half = dims["half_length_mm"]
    holes: List[Dict[str, Any]] = []
    collars = 0
    regions: List[mf.Manifold] = []
    widths: List[float] = []
    for seam in seams:
        shell = _seam_shell(seam, half, depth)
        box = _near_box(seam, None if near is None else near + dims["wing_width_mm"] + 5.0)
        if box is not None:
            shell = shell ^ box
        local = body ^ shell
        if local.is_empty():
            continue
        hull = _envelope_prism(body, local, seam, half, depth, box)
        lumen = (hull ^ shell) - body
        if not lumen.is_empty() and float(lumen.volume()) > 0.5:
            regions.append(lumen)
            width = _lumen_min_width(lumen, seam)
            if width is not None:
                widths.append(width)
        ws, wt = dims["collar_width_mm"], dims["wing_width_mm"]
        shifted = [hull.translate((a * ws * seam["s_hat"] + b * wt * seam["t_hat"]).tolist())
                   for a in (-1.0, 1.0) for b in (-1.0, 1.0)]
        collar = (mf.Manifold.batch_hull(shifted) ^ shell) - hull
        sec = seam["section"]
        s_mid = 0.5 * (sec["s_min"] + sec["s_max"])
        drills = []
        for t_pos in (sec["t_max"] + dims["bolt_hole_offset_mm"], sec["t_min"] - dims["bolt_hole_offset_mm"]):
            center = seam["origin"] + s_mid * seam["s_hat"] + t_pos * seam["t_hat"]
            rod = _rod(center - (half + 4.0) * seam["normal"], center + (half + 4.0) * seam["normal"],
                       0.5 * dims["bolt_hole_diameter_mm"])
            if rod is not None:
                drills.append(rod)
                holes.append({"center_mm": _vec3(center), "axis": _vec3(seam["normal"]),
                              "diameter_mm": dims["bolt_hole_diameter_mm"]})
        if drills:
            collar = collar - mf.Manifold.batch_boolean(drills, mf.OpType.Add)
        body = body + collar
        collars += 1
    stats.update({
        "collars_added": collars, "flange": {k: round(v, 3) for k, v in dims.items()}, "m4_holes": holes,
        "lumen_min_width_mm": round(min(widths), 2) if widths else None,
        "_lumen_regions": regions,
    })
    return body


def _lumen_min_width(lumen: mf.Manifold, seam: Dict[str, Any], min_area_mm2: float = 1.0) -> Optional[float]:
    """Narrowest pour channel at a seam: smallest in-plane extent over the voids seen along the seam normal."""
    rot = np.vstack([seam["s_hat"], seam["t_hat"], seam["normal"]])
    flat = lumen.transform(np.column_stack([rot, np.zeros(3)]).tolist()).project()
    best: Optional[float] = None
    for comp in flat.decompose():
        if float(comp.area()) < min_area_mm2:
            continue
        x0, y0, x1, y1 = (float(v) for v in comp.bounds())
        width = min(x1 - x0, y1 - y0)
        best = width if best is None else min(best, width)
    return best


def _lumen_intrusion_mm3(regions: Sequence[mf.Manifold], modules: Sequence[mf.Manifold]) -> float:
    """Material of the finished modules found inside the pour lumen recorded before the joinery was added."""
    total = 0.0
    for region in regions:
        rb = region.bounding_box()
        for mod in modules:
            if _bbox_overlap(rb, mod.bounding_box()):
                total += float((region ^ mod).volume())
    return total


def finish_formwork_joinery(stats: Dict[str, Any], modules: Sequence[mf.Manifold], clearance_mm: float,
                            head_width_mm: Optional[float] = None) -> List[str]:
    """Measure `lumen_clear_ok` on the finished modules and flag a lumen narrower than the joint head.

    Returns warning texts; `stats` gets `lumen_clear_ok`, `lumen_intrusion_mm3`, `lumen_checked_mm3`,
    `joint_head_width_mm` and `codes` (`lumen_zamkniety`, `lumen_za_waski`).
    """
    regions = stats.pop("_lumen_regions", [])
    checked = sum(float(r.volume()) for r in regions)
    intrusion = _lumen_intrusion_mm3(regions, modules)
    clear = bool(intrusion <= max(0.5, 1e-4 * checked))
    codes: List[str] = []
    notes: List[str] = []
    if not clear:
        codes.append("lumen_zamkniety")
        notes.append(
            f"segmented_formwork: {intrusion:.1f} mm³ materiału modułów leży w świetle jamy zalewowej przy szwach "
            "(lumen_clear_ok = false) — szalunek zwęża lub zamyka kanał zalewowy."
        )
    width = stats.get("lumen_min_width_mm")
    if head_width_mm is not None and width is not None and head_width_mm + 2.0 * clearance_mm > width:
        codes.append("lumen_za_waski")
        notes.append(
            f"segmented_formwork: główka złącza Ø{head_width_mm:.1f} mm + 2×luz nie mieści się w świetle "
            f"{width:.1f} mm — wchodzi w ściankę szalunku przy szwie (kod lumen_za_waski); zwiększ światło "
            "albo użyj split_style='voussoir_wedge'."
        )
    stats.update({
        "lumen_clear_ok": clear, "lumen_intrusion_mm3": round(intrusion, 3), "lumen_checked_mm3": round(checked, 1),
        "joint_head_width_mm": None if head_width_mm is None else round(float(head_width_mm), 3),
        "codes": codes,
    })
    return notes


def _tongue_height(x: np.ndarray, dims: Dict[str, float]) -> np.ndarray:
    """Trapezoid tongue (45 deg flanks) versus the outward distance x from the section edge."""
    h, w0, start = dims["tongue_height_mm"], dims["tongue_width_mm"], dims["inner_meat_mm"]
    rise = (x - start) / h
    fall = (start + 2.0 * h + w0 - x) / h
    return h * np.clip(np.minimum(np.minimum(rise, fall), 1.0), 0.0, 1.0)


def _tongue_hooks(nozzle_mm: float):
    dims = formwork_flange_dims(nozzle_mm)
    h, w0, start = dims["tongue_height_mm"], dims["tongue_width_mm"], dims["inner_meat_mm"]
    offsets = [start, start + h, start + h + w0, start + 2.0 * h + w0, dims["wing_width_mm"] + 2.0]

    def breaks(sec: Dict[str, float], mode: str) -> Tuple[List[float], List[float]]:
        extra_t = [sec["t_max"] + o for o in offsets] + [sec["t_min"] - o for o in offsets]
        extra_s = ([sec["s_max"] + o for o in offsets] + [sec["s_min"] - o for o in offsets]) if mode == "ring" else []
        return extra_s, extra_t

    def height(sec: Dict[str, float], S: np.ndarray, T: np.ndarray, mode: str) -> np.ndarray:
        x_t = np.maximum(T - sec["t_max"], sec["t_min"] - T)
        if mode == "ring":  # closed labyrinth ring, modules meet along the seam normal
            return _tongue_height(np.maximum(x_t, np.maximum(S - sec["s_max"], sec["s_min"] - S)), dims)
        return _tongue_height(x_t, dims)  # two rails parallel to the in-plane insertion direction

    return breaks, height


# --------------------------------------------------------------------------------------
# Part numbers (1..N, K) engraved in a safe zone
# --------------------------------------------------------------------------------------

_GLYPHS: Dict[str, Tuple[str, ...]] = {
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
}


def _label_runs(label: str) -> Tuple[List[Tuple[float, float, float]], float, float]:
    """Pixel runs (x_center, y_center, length) of a label in pixel units, plus its width and height."""
    runs: List[Tuple[float, float, float]] = []
    chars = [c for c in str(label).upper() if c in _GLYPHS]
    width = 6.0 * len(chars) - 1.0
    for k, ch in enumerate(chars):
        for row, bits in enumerate(_GLYPHS[ch]):
            col = 0
            while col < 5:
                if bits[col] == "1":
                    start = col
                    while col < 5 and bits[col] == "1":
                        col += 1
                    runs.append((6.0 * k + 0.5 * (start + col) - 0.5 * width, 3.0 - row, float(col - start)))
                else:
                    col += 1
    return runs, width, 7.0


def _ray_hits(tris: np.ndarray, origin: np.ndarray, direction: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Moeller-Trumbore against all triangles: sorted hit distances (t > 1e-6) and their face indices."""
    e1, e2 = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    pvec = np.cross(direction[None, :], e2)
    det = np.einsum("ij,ij->i", e1, pvec)
    ok = np.abs(det) > 1e-12
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    tvec = origin[None, :] - tris[:, 0]
    u = np.einsum("ij,ij->i", tvec, pvec) * inv
    qvec = np.cross(tvec, e1)
    v = np.einsum("j,ij->i", direction, qvec) * inv
    t = np.einsum("ij,ij->i", e2, qvec) * inv
    hit = ok & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1.0 + 1e-9) & (t > 1e-6)
    idx = np.nonzero(hit)[0]
    order = np.argsort(t[idx])
    return t[idx][order], idx[order]


def _engrave_label(mod: mf.Manifold, label: str, frame: Dict[str, Any], nozzle_mm: float,
                   clearance_mm: float) -> Tuple[mf.Manifold, Dict[str, Any]]:
    """Engrave `label` (5x7 pixel font) on an outer face of the module, away from every seam.

    Safe zone: a flat patch (+-0.3 mm) whose corners keep >= 1.5 mm to all seam surfaces of the module and
    whose wall is thicker than the engraving depth + 2 x nozzle. Returns the module unchanged with
    `safe_zone_ok: False` when no such patch exists.
    """
    mesh = mod.to_mesh()
    verts = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    tris = verts[np.asarray(mesh.tri_verts, dtype=np.int64)]
    normals = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-18)
    _vol, centroid = _volume_centroid(mod)
    depth = max(0.4, 1.5 * nozzle_mm)
    runs, width_px, height_px = _label_runs(label)
    margin = 1.5
    reason = "brak płaskiej ściany zewnętrznej poza strefą szwów"
    for pixel in (1.6, 1.2, 0.9, 0.7):
        half_w, half_h = 0.5 * width_px * pixel + 0.5, 0.5 * height_px * pixel + 0.5
        for direction, up in frame["dirs"]:
            t_hit, f_hit = _ray_hits(tris, centroid, direction)
            if len(t_hit) == 0:
                continue
            nf = normals[f_hit[-1]]
            if float(np.dot(nf, direction)) < 0.94:
                continue
            point = centroid + t_hit[-1] * direction
            v_dir = _perp_component(up, nf)
            if float(np.linalg.norm(v_dir)) < 0.3:
                continue
            v_dir = _unit(v_dir)
            u_dir = _unit(np.cross(v_dir, nf))
            corners = [point + a * half_w * u_dir + b * half_h * v_dir for a, b in ((0, 0), (-1, -1), (-1, 1), (1, -1), (1, 1))]
            flat = True
            for q in corners:
                t_in, _f = _ray_hits(tris, q + 2.0 * nf, -nf)
                if len(t_in) == 0 or abs(float(t_in[0]) - 2.0) > 0.3:
                    flat = False  # the footprint leaves the face or the face is curved
                    break
                deeper = t_in[t_in > t_in[0] + 1e-4]   # the same surface hit twice (edge / fan centre) is no wall
                wall = float(deeper[0] - t_in[0]) if len(deeper) else float("inf")
                if wall < depth + 2.0 * nozzle_mm:
                    flat = False
                    break
            if not flat:
                continue
            seam_gap = float("inf")
            for seam_item in frame["seams"]:
                origin, normal, amp = seam_item[:3]
                reach = seam_item[3] if len(seam_item) > 3 else None   # local seam: only within this radius of its axis
                amp_back = seam_item[4] if len(seam_item) > 4 else amp  # zone behind the seam (e.g. a stud), if deeper
                for q in corners[1:]:
                    along = float(np.dot(q - origin, normal))
                    if reach is not None and float(np.linalg.norm((q - origin) - along * normal)) > reach + margin:
                        continue
                    seam_gap = min(seam_gap, (along - amp if along >= 0.0 else -along - amp_back) - clearance_mm)
            if seam_gap < margin:
                reason = "etykieta nie mieści się między szwami"
                continue
            boxes = []
            mat = np.column_stack([u_dir, v_dir, nf, point])
            for x_c, y_c, length in runs:
                box = mf.Manifold.cube([length * pixel + 0.02, pixel + 0.02, depth + 1.0], True)
                boxes.append(box.translate([x_c * pixel, y_c * pixel, 0.5 * (1.0 - depth)]))
            glyph = mf.Manifold.batch_boolean(boxes, mf.OpType.Add).transform(mat.tolist())
            carved = mod - glyph
            lost = float(mod.volume()) - float(carved.volume())
            solids = [isl for isl in carved.decompose() if float(isl.volume()) > 1.0]
            if carved.status() != mf.Error.NoError or lost <= 0.0 or len(solids) != 1:
                reason = "grawer naruszyłby bryłę modułu"
                continue
            return carved, {
                "label": str(label), "safe_zone_ok": True, "position_mm": _vec3(point), "normal": _vec3(nf),
                "up": _vec3(v_dir), "height_mm": round(height_px * pixel, 2), "width_mm": round(width_px * pixel, 2),
                "depth_mm": round(depth, 2),
                "seam_distance_mm": None if not math.isfinite(seam_gap) else round(seam_gap, 2),
            }
    return mod, {"label": str(label), "safe_zone_ok": False, "reason": reason}


def _engrave_on_facet(mod: mf.Manifold, label: str, frame: Dict[str, Any], nozzle_mm: float,
                      clearance_mm: float) -> Tuple[mf.Manifold, Dict[str, Any]]:
    """Round limb without a flat outer wall: mill a shallow plane facet, then engrave the label on it.

    `frame["facets"]` = [(direction, up, radius_mm)]: the facet is a plane perpendicular to `direction`
    (perpendicular to the limb axis `up`), deep enough for its chord to carry the label on a circle of
    `radius_mm` (the inscribed radius of the section), at most 0.2 x radius. The usual safe-zone rules
    (seams, wall under the engraving) apply on the facet. Returns `safe_zone_ok: False` when nothing fits.
    """
    mesh = mod.to_mesh()
    verts = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    tris = verts[np.asarray(mesh.tri_verts, dtype=np.int64)]
    _vol, centroid = _volume_centroid(mod)
    runs, width_px, height_px = _label_runs(label)
    for direction, up, radius in frame.get("facets") or []:
        direction = _unit(direction)
        t_hit, _f = _ray_hits(tris, centroid, direction)
        v_dir = _perp_component(np.asarray(up, dtype=np.float64), direction)
        if len(t_hit) == 0 or float(np.linalg.norm(v_dir)) < 0.3 or radius <= 0.0:
            continue
        v_dir = _unit(v_dir)
        u_dir = _unit(np.cross(v_dir, direction))
        point = centroid + float(t_hit[-1]) * direction
        mat = np.column_stack([u_dir, v_dir, direction, point]).tolist()
        for pixel in (0.9, 0.7):
            half_w, half_h = 0.5 * width_px * pixel + 0.5, 0.5 * height_px * pixel + 0.5
            depth_f = (half_w + 0.6) ** 2 / (2.0 * float(radius)) + 0.1
            if depth_f > 0.2 * float(radius):
                continue
            span = 2.0 * float(radius) + 4.0
            cutter = mf.Manifold.cube([span, 2.0 * half_h + 1.0, span], True).translate([0.0, 0.0, 0.5 * span - depth_f])
            flat = mod - cutter.transform(mat)
            if flat.status() != mf.Error.NoError or flat.is_empty():
                continue
            carved, mark = _engrave_label(flat, label, {"dirs": [(direction, v_dir)], "seams": frame["seams"]},
                                          nozzle_mm, clearance_mm)
            if mark["safe_zone_ok"]:
                mark["facet_depth_mm"] = round(depth_f, 3)
                return carved, mark
    return mod, {"label": str(label), "safe_zone_ok": False, "reason": "brak płaskiej ściany i miejsca na fasetkę"}


# --------------------------------------------------------------------------------------
# Round 2 shared helpers: explicit prismatoids, keyed (male / female) chain cut
# --------------------------------------------------------------------------------------

DOVETAIL_FLANK_DEG = 25.0      # undercut angle of the tail flanks, measured from the seam normal
DOVETAIL_TAPER_DEG = 2.5       # Morse-type self-locking taper along the slide (spec: 2..3 deg)
SNAP_INTERFERENCE_MM = 0.15    # elastic interference of the snap detent while it rides on the socket wall
DOVETAIL_SEAT_RESERVE_MM = 1.0  # travel kept free beyond the taper contact (socket floor and snap recess)
DOVETAIL_FLANK_FIT_MM = 0.03    # design gap on the dovetail flanks (the taper absorbs the print tolerance)
BAYONET_TWIST_DEG = 60.0
BAYONET_CONE_HALF_ANGLE_DEG = 4.0
BAYONET_SLOT_EXTRA_MM = 0.15     # the entry slot is this much wider (radially) than the lock channel
_BAYONET_MIN_SEGMENTS = 48       # faceting of the lug circle (see `_bayonet_joint`): circumscribed cutters


def _prismatoid(ring_a: np.ndarray, ring_b: np.ndarray, cap_tris: Sequence[Sequence[int]]) -> mf.Manifold:
    """Solid between two matching vertex rings (k points each) with planar side quads and triangulated caps."""
    a = np.asarray(ring_a, dtype=np.float64)
    b = np.asarray(ring_b, dtype=np.float64)
    k = len(a)
    tris: List[Tuple[int, int, int]] = []
    for i in range(k):
        j = (i + 1) % k
        tris += [(i, j, k + j), (i, k + j, k + i)]
    for t0, t1, t2 in cap_tris:
        tris += [(t0, t2, t1), (k + t0, k + t1, k + t2)]
    verts = np.vstack([a, b])
    faces = np.asarray(tris, dtype=np.int64)
    va, vb, vc = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    if float(np.einsum("ij,ij->i", va, np.cross(vb, vc)).sum()) < 0.0:
        faces = faces[:, ::-1]
    man = mf.Manifold(mf.Mesh(vert_properties=np.ascontiguousarray(verts, dtype=np.float32),
                              tri_verts=np.ascontiguousarray(faces, dtype=np.uint32)))
    if man.status() != mf.Error.NoError or man.is_empty() or float(man.volume()) <= 0.0:
        raise RuntimeError(f"Nie udało się zbudować bryły zamka (status {man.status()}).")
    return man


def _has_material(man: mf.Manifold, point: np.ndarray, radius: float = 0.3) -> bool:
    """True when most of a small probe ball around `point` lies inside `man`."""
    ball = mf.Manifold.sphere(float(radius), 12).translate([float(c) for c in point])
    return float((man ^ ball).volume()) > 0.5 * float(ball.volume())


def _missing_fraction(body: mf.Manifold, envelope: mf.Manifold) -> float:
    """Share of `envelope` that is NOT backed by material of `body`."""
    total = float(envelope.volume())
    return 0.0 if total <= 1e-9 else float((envelope - body).volume()) / total


def _flat_seam(origin: np.ndarray, normal: np.ndarray, s_hat: np.ndarray, t_hat: np.ndarray, sec: Dict[str, float],
               far: float, boss_half: float) -> Dict[str, Any]:
    """Plane seam description understood by the joinery (epiphysis bossing) helpers."""
    s_coords = _grid_coords(sec["s_min"], sec["s_max"], 4, far)
    t_coords = _grid_coords(sec["t_min"], sec["t_max"], 4, far)
    return {"origin": origin, "normal": normal, "s_hat": s_hat, "t_hat": t_hat, "s_coords": s_coords,
            "t_coords": t_coords, "w": np.zeros((len(s_coords), len(t_coords))), "section": sec,
            "boss_half_mm": float(boss_half), "kind": "keyed"}


def _cut_keyed_chain(body: mf.Manifold, joints: List[Dict[str, Any]], anchors: List[np.ndarray], clearance_mm: float,
                     ledger: Optional[Dict[str, Any]] = None) -> List[mf.Manifold]:
    """Chain cut with explicit lock solids: plane seam + `male` (joined to the far module) + `female` cutter.

    Joint j separates module j (near side, gets the socket = `female` removed) from module j + 1 (far side,
    gets the tail = `male`, clipped to real material). Same island / volume bookkeeping as `_cut_chain`.
    """
    min_vol = max(1.0, 1e-4 * float(body.volume()))
    half = 0.5 * max(float(clearance_mm), 2.0 * _SEAM_EPS_MM)
    modules: List[mf.Manifold] = []
    rest = body
    if ledger is not None:
        ledger["cut_mm3"] = ledger.get("cut_mm3", 0.0) + float(body.volume())
    for j, jt in enumerate(joints):
        normal = jt["normal"]
        d = float(np.dot(normal, jt["origin"]))
        before = float(rest.volume())
        male = jt["male"] ^ rest
        piece = rest.trim_by_plane((-normal).tolist(), -(d - half)) - jt["female"]
        rest = rest.trim_by_plane(normal.tolist(), d + half) + male
        if piece.is_empty() or rest.is_empty():
            raise SeamNotPossible(j + 1)
        if ledger is not None:
            ledger["kerf_mm3"] = ledger.get("kerf_mm3", 0.0) + before - float(piece.volume()) - float(rest.volume())
        whole = float(piece.volume())
        piece, strays = _island_near_anchor(piece, anchors[j], min_vol)
        dust = whole - float(piece.volume()) - sum(float(st.volume()) for st in strays)
        for stray in strays:
            rest = rest + stray
        _report_dropped(ledger, [], dust, f"Moduł {j + 1}")
        modules.append(piece)
    whole = float(rest.volume())
    rest, strays = _island_near_anchor(rest, anchors[len(joints)], min_vol)
    dust = whole - float(rest.volume()) - sum(float(st.volume()) for st in strays)
    _report_dropped(ledger, strays, dust, f"Moduł {len(joints) + 1}")
    modules.append(rest)
    return modules


# --------------------------------------------------------------------------------------
# tapered_dovetail: undercut sliding lock, Morse taper, snap detent
# --------------------------------------------------------------------------------------

def dovetail_dims(section_s_mm: float, section_t_mm: float, module_length_mm: float, clearance_mm: float,
                  nozzle_mm: float, flank_fit_mm: Optional[float] = None) -> Dict[str, float]:
    """Dimensions [mm] of the tapered sliding dovetail for a section `section_s` (slide) x `section_t` (width).

    `flank_fit_mm=None`: the flanks almost touch (0.03 mm) and the taper seats the tail (concrete elements).
    `flank_fit_mm=clearance`: a printed joint. The flanks get the gap the user asked for and the tail stops on the
    floor of the socket, one clearance beyond the pose in the STL.

    Raises ValueError when the section or the module is too small for an undercut tail with printable walls.
    """
    hs, ht, g = float(section_s_mm), float(section_t_mm), max(float(clearance_mm), 0.0)
    wall = max(3.0 * nozzle_mm, 1.6)
    tan_f, tan_t = math.tan(math.radians(DOVETAIL_FLANK_DEG)), math.tan(math.radians(DOVETAIL_TAPER_DEG))
    depth = min(_clamp(0.28 * min(hs, ht), 3.0, 14.0), 0.30 * float(module_length_mm))
    floor = max(wall, 0.15 * hs)
    slide_room = hs - floor
    cos_f = math.cos(math.radians(DOVETAIL_FLANK_DEG))
    # Flank fit, not the seam clearance: the taper itself gives the assembly clearance on the way in
    # (tan(taper) per mm of slide) and turns any print deviation into a seating depth, so the flanks are
    # designed to touch (up to a CSG-safe fit gap) in the STL pose. The STL / animated pose is the seated pose.
    g_flank = max(_SEAM_EPS_MM, min(g, DOVETAIL_FLANK_FIT_MM if flank_fit_mm is None else float(flank_fit_mm)))
    # The socket is wider by g / cos(flank) per side (parallel offset of a 25 deg flank), and the taper closes
    # that width at tan(taper) per mm of travel: the flanks touch after g / (cos(flank) * tan(taper)).
    settle = g_flank / (cos_f * tan_t)
    stop_gap = settle + DOVETAIL_SEAT_RESERVE_MM
    if flank_fit_mm is not None:
        settle = stop_gap = min(settle, max(g, 2.0 * _SEAM_EPS_MM))
    slide = slide_room - stop_gap
    undercut = depth * tan_f
    lost = slide * tan_t                                   # the taper narrows the leading end by this much per side
    neck_min = max(2.0 * nozzle_mm, 1.0) + lost
    wide = _clamp(0.22 * ht, undercut + neck_min, 0.5 * ht - wall - g_flank / math.cos(math.radians(DOVETAIL_FLANK_DEG)))
    neck = wide - undercut
    if depth < 2.5 or slide < (6.0 if flank_fit_mm is None else 7.5) or neck < neck_min - 1e-9 or undercut < 0.8:
        raise ValueError(
            f"tapered_dovetail: przekrój {hs:.1f}×{ht:.1f} mm przy module {module_length_mm:.1f} mm jest za mały na "
            f"podcięty zamek przesuwny (ogon {depth:.1f} mm, szyjka {2.0 * neck:.1f} mm, droga wsuwania {slide:.1f} mm, "
            f"ścianka gniazda >= {wall:.1f} mm) — zmniejsz liczbę modułów albo powiększ przekrój."
        )
    return {
        "depth_mm": depth, "undercut_mm": undercut, "neck_half_mm": neck, "wide_half_mm": wide, "floor_mm": floor,
        "slide_length_mm": slide, "flank_clearance_mm": g_flank, "taper_settle_mm": settle, "stop_gap_mm": stop_gap,
        "taper_loss_mm": lost, "wall_mm": wall, "seat_reserve_mm": DOVETAIL_SEAT_RESERVE_MM,
        "seat_shift_per_0_1_mm": 0.1 / (cos_f * tan_t),
        "side_wall_mm": 0.5 * ht - wide - g_flank / math.cos(math.radians(DOVETAIL_FLANK_DEG)),
    }


def _snap_interference_mm(dims: Dict[str, float], ride_mm: float) -> float:
    """Interference [mm] of the snap ridge with the socket floor, measured beyond the back clearance.

    Pressed against the floor, the tail can only give way along +seam normal, and the 25 deg flanks allow
    (flank gap / cos(flank) + travel * tan(taper)) / tan(flank) of it at a travel `ride_mm` from the seat
    (the taper opens the flanks on the way out). The ridge stands out SNAP_INTERFERENCE_MM beyond that play
    over its whole ride, so it has to deflect to pass: a real click, not an allowance of the rigid sweep.
    """
    tan_f = math.tan(math.radians(DOVETAIL_FLANK_DEG))
    tan_t = math.tan(math.radians(DOVETAIL_TAPER_DEG))
    gap_h = dims["flank_clearance_mm"] / math.cos(math.radians(DOVETAIL_FLANK_DEG))
    return (gap_h + float(ride_mm) * tan_t) / tan_f + SNAP_INTERFERENCE_MM


def _dovetail_solid(jt: Dict[str, Any], dims: Dict[str, float], s_lo: float, s_hi: float, grow: float, back: float,
                    top_h: float) -> mf.Manifold:
    """Tail (grow = back = 0) or socket cutter (grow = flank clearance, back = clearance) of one joint.

    Profile in (t, h): neck |t| <= w_n for h in [0, top_h], flanks out to |t| <= w_w at h = -depth - back.
    Along the slide s both half-widths shrink linearly towards the leading end (Morse taper, parallel offset).
    """
    sec = jt["section"]
    t_c = 0.5 * (sec["t_min"] + sec["t_max"])
    tan_t = math.tan(math.radians(DOVETAIL_TAPER_DEG))
    tan_f = math.tan(math.radians(DOVETAIL_FLANK_DEG))
    widen = grow / math.cos(math.radians(DOVETAIL_FLANK_DEG))
    depth = dims["depth_mm"] + back

    def ring(s_val: float) -> np.ndarray:
        shrink = (sec["s_max"] - s_val) * tan_t
        w_n = dims["neck_half_mm"] + widen - shrink
        w_w = w_n + depth * tan_f
        prof = [(-w_n, top_h), (w_n, top_h), (w_n, 0.0), (w_w, -depth), (-w_w, -depth), (-w_n, 0.0)]
        return np.asarray([jt["origin"] + s_val * jt["s_hat"] + (t_c + t) * jt["t_hat"] + h * jt["normal"] for t, h in prof])

    return _prismatoid(ring(s_lo), ring(s_hi), [(0, 1, 2), (0, 2, 5), (5, 2, 3), (5, 3, 4)])


def _split_dovetail(man: mf.Manifold, cuts: Sequence[int], clearance_mm: float, nozzle_mm: float,
                    field: Optional[Dict[str, Any]], ctx: Dict[str, Any],
                    snap_detent: bool = True) -> Dict[str, Any]:
    """Chain of modules joined by undercut sliding dovetails.

    Module i + 1 carries the tail and slides onto module i IN the seam plane (insertion_vector perpendicular
    to the seam normal), from the extrados side towards a blind socket floor. The undercut blocks tension
    along the chain and lateral shear; the 2.5 deg taper takes up the flank clearance at the end of the slide
    (`taper_settle_mm`); a snap ridge on the back of the tail drops into a recess of the socket.
    """
    axis, n = _chain_axis(cuts, "tapered_dovetail")
    setup = _chain_setup(man, axis, n, field, ctx["cut_diagnostics"])
    cl = setup["centerline"]
    g = max(float(clearance_mm), 0.0)
    g_eff = max(g, 2.0 * _SEAM_EPS_MM)
    module_len = float(cl["length"]) / n
    joints = setup["joints"]
    for j, jt in enumerate(joints, start=1):
        normal = _unit(jt["base"])
        s_hat = _unit(_perp_component(jt["ex"], normal))
        t_hat = _unit(np.cross(normal, s_hat))
        sec = _local_section(man, jt["origin"], normal, s_hat, t_hat, setup["radius"])
        if sec is None:
            raise SeamNotPossible(j, missed=True)
        jt.update({"normal": normal, "s_hat": s_hat, "t_hat": t_hat, "section": sec})
    # One set of dimensions for the whole chain (from the smallest section): interchangeable, testable.
    hs = min(jt["section"]["hs"] for jt in joints)
    ht = min(jt["section"]["ht"] for jt in joints)
    dims = dovetail_dims(hs, ht, module_len, g, nozzle_mm, flank_fit_mm=ctx.get("flank_fit_mm"))
    depth, stop_gap, settle = dims["depth_mm"], dims["stop_gap_mm"], dims["taper_settle_mm"]
    if settle > 1.0:
        ctx["warnings"].append(
            f"tapered_dovetail: stożek osiada {settle:.1f} mm głębiej niż poza z STL (luz boków "
            f"{dims['flank_clearance_mm']:.2f} mm) — lico modułu będzie miało uskok w kierunku wsuwania."
        )
    # Snap ridge across the back face of the tail, close to the trailing (entry) end: a lip of floor material
    # (>= 3 x nozzle) between its recess and the entry face is the barrier; the short ride keeps the play small.
    lip = max(1.2, 3.0 * nozzle_mm)
    ride_len = 1.2 + g_eff + lip                              # ridge centre -> entry face, seated pose
    interference = _snap_interference_mm(dims, ride_len)
    ridge_out = g_eff + interference                          # how far the ridge stands proud of the tail back
    ridge_r = max(1.2, ridge_out + 0.4)
    seams = []
    for jt in joints:
        sec = jt["section"]
        t_c = 0.5 * (sec["t_min"] + sec["t_max"])
        s_bot = sec["s_min"] + dims["floor_mm"] + stop_gap
        jt["slide_from"], jt["s_bot"] = sec["s_max"], s_bot
        tail = _dovetail_solid(jt, dims, s_bot, sec["s_max"] + 2.0, 0.0, 0.0, 0.5 * g_eff + 1.0)
        socket = _dovetail_solid(jt, dims, s_bot - stop_gap, sec["s_max"] + 40.0, max(dims["flank_clearance_mm"], _SEAM_EPS_MM),
                                 g_eff, 1.0)
        if snap_detent:
            s_det = sec["s_max"] - (ride_len + ridge_r - 1.2)
            half_len = max(1.5, min(dims["neck_half_mm"], dims["wide_half_mm"] - 1.5, SNAP_RIDGE_MAX_HALF_LENGTH_MM))
            centre = jt["origin"] + s_det * jt["s_hat"] + t_c * jt["t_hat"] + (-depth + ridge_r - ridge_out) * jt["normal"]
            ridge = _rod(centre - half_len * jt["t_hat"], centre + half_len * jt["t_hat"], ridge_r, 24)
            rec_a = _rod(centre - (half_len + g_eff + 0.3) * jt["t_hat"], centre + (half_len + g_eff + 0.3) * jt["t_hat"],
                         ridge_r + g_eff, 24)
            # The recess reaches as far as the socket floor (+0.3 mm): the taper contact, not a stop, seats the tail.
            recess = mf.Manifold.batch_hull([rec_a, rec_a.translate((-max(stop_gap + 0.3, 0.8) * jt["s_hat"]).tolist())])
            jt.update({"male": tail + ridge, "female": socket + recess, "ridge": ridge, "mark_amp": depth + g_eff + 1.0,
                       "kind": "tapered_dovetail", "s_det": s_det, "ridge_centre": centre, "ridge_half": half_len})
        else:
            jt.update({"male": tail, "female": socket, "ridge": None, "mark_amp": depth + g_eff + 1.0,
                       "kind": "tapered_dovetail", "s_det": None, "ridge_centre": None, "ridge_half": 0.0})
        seams.append(_flat_seam(jt["origin"], jt["normal"], jt["s_hat"], jt["t_hat"], sec, setup["depth"],
                                depth + g_eff + 3.0 * nozzle_mm))
    body = ctx["pre_cut"](man, seams, setup) if ctx.get("pre_cut") else man
    # The socket needs solid walls: side walls and the blind floor are checked on the lower part of the slide.
    for j, jt in enumerate(joints, start=1):
        sec = jt["section"]
        env = _dovetail_solid(jt, dims, sec["s_min"] + 0.3, 0.5 * (sec["s_min"] + sec["s_max"]),
                              dims["flank_clearance_mm"] + 0.9 * dims["wall_mm"], g_eff + 0.9 * dims["wall_mm"], 0.0)
        missing = _missing_fraction(body, env)
        if missing > 0.03:
            raise ValueError(
                f"tapered_dovetail: przy szwie {j} gniazdo zamka z otuliną {dims['wall_mm']:.1f} mm nie mieści się w "
                f"materiale (brakuje {100.0 * missing:.0f}% obwiedni) — przekrój za wąski, ażurowy albo wklęsły."
            )
    anchors = [m["point"] for m in setup["mids"]]
    modules = _cut_keyed_chain(body, joints, anchors, g, ctx.get("ledger"))
    # Elastic interference of every snap ridge, measured on the finished socket module (never a free allowance).
    allowances = [0.0]
    for j, jt in enumerate(joints):
        if snap_detent and jt.get("ridge") is not None:
            ride = 0.0
            for x in np.linspace(0.4, jt["slide_from"] - jt["s_det"] + ridge_r, 8):
                ride = max(ride, float((jt["ridge"].translate((float(x) * jt["s_hat"]).tolist()) ^ modules[j]).volume()))
            allowances.append(round(1.2 * ride + 0.02, 4))
        else:
            allowances.append(0.0)
    roles, steps = _chain_roles(n, None)
    rows: List[Dict[str, Any]] = []
    for i, mod in enumerate(modules):
        ins = np.array([0.0, 0.0, -1.0]) if i == 0 else -joints[i - 1]["s_hat"]
        bbm = np.asarray(mod.bounding_box(), dtype=np.float64)
        row: Dict[str, Any] = {
            "role": roles[i], "assembly_step": steps[i], "insertion_vector": _unit(ins),
            "local_compression_dir": _unit(setup["mids"][i]["compression"]),
            "recommended_explode_mm": recommended_explode_mm(float(np.max(bbm[3:] - bbm[:3])), dims["slide_length_mm"]),
            "feature_amplitude_mm": round(depth, 3), "joint_kind": "tapered_dovetail", "label": str(i + 1),
            "min_seam_wall_mm": round(min(dims["side_wall_mm"], dims["floor_mm"]), 3),
        }
        if i > 0:
            jt = joints[i - 1]
            row["seam_normal"] = _vec3(jt["normal"])
            row["snap_allowance_mm3"] = allowances[i]
            if snap_detent and jt.get("ridge_centre") is not None:
                row["snap_detent"] = {"center_mm": _vec3(jt["ridge_centre"]), "axis": _vec3(jt["t_hat"]),
                                      "radius_mm": round(ridge_r, 3), "half_length_mm": round(jt["ridge_half"], 3),
                                      "ride_mm": round(ride_len + 2.0 * ridge_r - 1.2, 3)}
        rows.append(row)
    extra = {
        "dovetail": {
            "flank_angle_deg": DOVETAIL_FLANK_DEG, "taper_deg": DOVETAIL_TAPER_DEG,
            "depth_mm": round(depth, 3), "undercut_mm": round(dims["undercut_mm"], 3),
            "neck_width_mm": round(2.0 * dims["neck_half_mm"], 3), "wide_width_mm": round(2.0 * dims["wide_half_mm"], 3),
            "slide_length_mm": round(dims["slide_length_mm"], 3), "flank_clearance_mm": round(dims["flank_clearance_mm"], 3),
            "taper_settle_mm": round(settle, 3), "flush_offset_mm": round(settle, 3),
            "seat_shift_mm_per_0_1_mm": round(dims["seat_shift_per_0_1_mm"], 3), "stop_gap_mm": round(stop_gap, 3),
            "seat_reserve_mm": round(dims["seat_reserve_mm"], 3), "socket_floor_mm": round(dims["floor_mm"], 3),
            "socket_side_wall_mm": round(dims["side_wall_mm"], 3),
            "snap_detent": (
                {
                    "ridge_radius_mm": ridge_r, "height_mm": round(ridge_out, 3),
                    "interference_mm": round(interference, 3), "margin_over_play_mm": SNAP_INTERFERENCE_MM,
                    "ride_mm": round(ride_len + 2.0 * ridge_r - 1.2, 3),
                    "allowance_mm3": [a for a in allowances[1:]],
                    "positions_mm": [_vec3(jt["origin"] + jt["s_det"] * jt["s_hat"]
                                           + 0.5 * (jt["section"]["t_min"] + jt["section"]["t_max"]) * jt["t_hat"]
                                           - depth * jt["normal"]) for jt in joints],
                }
                if snap_detent
                else None
            ),
        },
        "chain_axis": "XYZ"[axis], "centerline_kind": "arc" if cl["circle"] else "polyline",
    }
    return {"manifolds": modules, "modules": rows, "extra": extra, "mark_frames": _chain_mark_frames(setup, n)}


# --------------------------------------------------------------------------------------
# branch_bayonet: cut across the local axis of a branch, conical stud with a 60 deg twist lock
# --------------------------------------------------------------------------------------

def normalize_skeleton(skeleton: Any, max_branches: int = 35) -> Optional[List[Dict[str, Any]]]:
    """Validate `skeleton`: a list of branch polylines (>= 2 points [x, y, z] in mm, from the trunk outwards).

    An entry may also be a dict `{"points": [...], "cut_at_mm": float}` with the arc length (from the first
    point) at which the branch is cut; without it the first valid position along the branch is searched.
    Returns None for None; raises ValueError before any geometry is built.
    """
    if skeleton is None:
        return None
    if isinstance(skeleton, list) and skeleton and all(isinstance(e, dict) and "length" in e for e in skeleton):
        return skeleton  # already normalised
    if isinstance(skeleton, (str, bytes)) or not hasattr(skeleton, "__len__") or len(skeleton) == 0:
        raise ValueError("skeleton: oczekiwano niepustej listy polilinii gałęzi [[x, y, z], ...].")
    if len(skeleton) > int(max_branches):
        raise ValueError(f"skeleton: {len(skeleton)} gałęzi przekracza limit {int(max_branches)}.")
    out: List[Dict[str, Any]] = []
    for k, entry in enumerate(skeleton, start=1):
        cut_at = None
        pts = entry
        if isinstance(entry, dict):
            pts, cut_at = entry.get("points"), entry.get("cut_at_mm")
        try:
            arr = np.asarray(pts, dtype=np.float64)
        except (TypeError, ValueError):
            arr = np.zeros((0, 3))
        if arr.ndim != 2 or arr.shape[0] < 2 or arr.shape[1] != 3 or not np.all(np.isfinite(arr)):
            raise ValueError(f"skeleton: gałąź {k} musi być polilinią >= 2 skończonych punktów [x, y, z] (mm).")
        seg = np.linalg.norm(np.diff(arr, axis=0), axis=1)
        if float(seg.sum()) < 1.0 or np.any(seg < 1e-9):
            raise ValueError(f"skeleton: gałąź {k} jest zdegenerowana (długość {float(seg.sum()):.2f} mm, powtórzone punkty).")
        if cut_at is not None:
            cut_at = float(cut_at)
            if not math.isfinite(cut_at) or not (0.0 <= cut_at < float(seg.sum())):
                raise ValueError(f"skeleton: cut_at_mm={cut_at!r} gałęzi {k} poza długością polilinii {float(seg.sum()):.1f} mm.")
        out.append({"points": arr, "cut_at_mm": cut_at, "length": float(seg.sum())})
    return out


def _polyline_at(points: np.ndarray, dist: float) -> Tuple[np.ndarray, np.ndarray]:
    """Point and unit tangent of a polyline at arc length `dist` from its first point."""
    seg = np.diff(points, axis=0)
    lens = np.linalg.norm(seg, axis=1)
    acc = 0.0
    for k, length in enumerate(lens):
        if dist <= acc + length or k == len(lens) - 1:
            f = min(1.0, max(0.0, (dist - acc) / length))
            return points[k] + f * seg[k], seg[k] / length
        acc += length
    return points[-1], seg[-1] / lens[-1]


def _pie(radius: float, a0_deg: float, a1_deg: float, z0: float, z1: float, step_deg: float = 4.0,
         circumscribed: bool = False) -> mf.Manifold:
    """Pie sector (apex on the axis) between two polar angles, extruded from z0 to z1 (local joint frame).

    The arc is a polygon: inscribed by default (male parts), `circumscribed` for cutters, so that a turning
    male polygon never catches on the chords of its socket whatever the faceting.
    """
    steps = int(max(3, math.ceil(abs(a1_deg - a0_deg) / max(step_deg, 0.5))))
    ang = np.radians(np.linspace(a0_deg, a1_deg, steps + 1))
    if circumscribed:
        radius = radius / math.cos(0.5 * abs(float(ang[1] - ang[0])))
    pts = [(0.0, 0.0)] + [(radius * math.cos(a), radius * math.sin(a)) for a in ang]
    return mf.Manifold.extrude(mf.CrossSection([pts]), float(z1 - z0)).translate([0.0, 0.0, float(z0)])


def bayonet_dims(section_radius_mm: float, clearance_mm: float, nozzle_mm: float,
                 max_depth_mm: Optional[float] = None) -> Dict[str, float]:
    """Dimensions [mm / deg] of the conical bayonet stud for a branch with inscribed section radius R."""
    r_sec, g = float(section_radius_mm), max(float(clearance_mm), 0.0)
    g_eff = max(g, 2.0 * _SEAM_EPS_MM)
    wall = max(3.0 * nozzle_mm, 1.2)
    # The thinnest wall of the socket is behind the entry slot (radius r_lug + g_eff + slot extra, cut as a
    # circumscribed polygon with >= _BAYONET_MIN_SEGMENTS facets): that wall, not the lock channel, gets `wall`.
    k_poly = 1.0 / math.cos(math.pi / _BAYONET_MIN_SEGMENTS)
    r_lug = (r_sec - wall) / k_poly - g_eff - BAYONET_SLOT_EXTRA_MM
    lug_h = _clamp(0.22 * r_lug, 1.0, 3.0)
    r_base = r_lug - lug_h
    depth = _clamp(1.3 * r_lug, 5.0, 24.0)
    if max_depth_mm is not None:
        depth = min(depth, float(max_depth_mm))
    r_tip = r_base - depth * math.tan(math.radians(BAYONET_CONE_HALF_ANGLE_DEG))
    if r_lug < 3.2 or r_tip < 1.5 or depth < 4.0:
        raise ValueError(
            f"branch_bayonet: gałąź o promieniu wpisanym {r_sec:.1f} mm jest za cienka (albo moduł za krótki) na czop "
            f"bagnetowy (czop Ø{2.0 * max(r_base, 0.0):.1f} mm, głębokość {depth:.1f} mm, ścianka gniazda {wall:.1f} mm; "
            f"potrzeba promienia >= {k_poly * (3.2 + g_eff + BAYONET_SLOT_EXTRA_MM) + wall:.1f} mm i głębokości >= 4 mm)."
        )
    lugs = 3 if r_lug >= 4.0 else 2
    lug_t = _clamp(0.3 * depth, 1.6, 6.0)
    return {
        "section_radius_mm": r_sec, "wall_mm": wall, "lug_radius_mm": r_lug, "lug_height_mm": lug_h,
        "stud_base_radius_mm": r_base, "stud_tip_radius_mm": r_tip, "stud_depth_mm": depth,
        "lug_count": float(lugs), "lug_width_deg": 28.0 if lugs == 3 else 40.0, "lug_thickness_mm": lug_t,
        "lug_z0_mm": depth - 0.4 - lug_t, "lug_z1_mm": depth - 0.4, "floor_gap_mm": g + 0.4,
        "angular_clearance_deg": math.degrees(max(g, 0.05) / r_lug) + 0.5,
        "socket_wall_mm": r_sec - k_poly * (r_lug + g_eff + BAYONET_SLOT_EXTRA_MM),
    }


def _axis_section(body: mf.Manifold, origin: np.ndarray, axis_out: np.ndarray) -> Dict[str, Any]:
    """Cross-section of the body through `origin`, perpendicular to the local branch axis.

    Returns the local frame (z = into the trunk = -axis), re-centred on the centroid of the outer contour of
    the section component that contains `origin`, its inscribed / circumscribed radius and the contour.
    """
    w = -_unit(axis_out)
    helper = np.array([0.0, 0.0, 1.0]) if abs(w[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = _unit(_perp_component(helper, w))
    v = np.cross(w, u)
    rot = np.vstack([u, v, w])
    local = body.transform(np.column_stack([rot, -rot @ origin]).tolist())
    best = None
    for comp in local.slice(0.0).decompose():
        polys = [np.asarray(pl, dtype=np.float64) for pl in comp.to_polygons()]
        areas = [0.5 * float(np.dot(pl[:, 0], np.roll(pl[:, 1], -1)) - np.dot(pl[:, 1], np.roll(pl[:, 0], -1))) for pl in polys]
        if not polys or max(areas) <= 0.5:
            continue
        outer = polys[int(np.argmax(areas))]
        x, y = outer[:, 0], outer[:, 1]
        xn, yn = np.roll(x, -1), np.roll(y, -1)
        crosses = ((y > 0.0) != (yn > 0.0)) & (x + (0.0 - y) * (xn - x) / np.where(yn != y, yn - y, 1.0) > 0.0)
        if np.count_nonzero(crosses) % 2 == 1:          # origin inside this outer contour
            best = (outer, max(areas))
            break
    if best is None:
        raise ValueError(
            f"branch_bayonet: punkt cięcia [{origin[0]:.1f}, {origin[1]:.1f}, {origin[2]:.1f}] mm nie leży w materiale bryły."
        )
    outer, area = best
    x, y = outer[:, 0], outer[:, 1]
    cr = x * np.roll(y, -1) - np.roll(x, -1) * y
    cx = float(np.sum((x + np.roll(x, -1)) * cr) / (6.0 * area))
    cy = float(np.sum((y + np.roll(y, -1)) * cr) / (6.0 * area))
    rel = outer - np.array([cx, cy])
    nxt = np.roll(rel, -1, axis=0)
    edge = nxt - rel
    tpar = np.clip(-np.einsum("ij,ij->i", rel, edge) / np.maximum(np.einsum("ij,ij->i", edge, edge), 1e-18), 0.0, 1.0)
    r_in = float(np.min(np.linalg.norm(rel + tpar[:, None] * edge, axis=1)))
    center = origin + cx * u + cy * v
    return {"origin": center, "u": u, "v": v, "w": w, "contour": rel, "r_in": r_in,
            "r_out": float(np.max(np.linalg.norm(rel, axis=1))), "area": float(area),
            "to_world": np.column_stack([u, v, w, center]).tolist()}


def _bayonet_joint(body: mf.Manifold, origin: np.ndarray, axis_out: np.ndarray, clearance_mm: float, nozzle_mm: float,
                   max_depth_mm: Optional[float] = None) -> Dict[str, Any]:
    """Section analysis + stud / socket solids of one bayonet joint (world coordinates)."""
    sec = _axis_section(body, np.asarray(origin, dtype=np.float64), axis_out)
    shift = float(np.linalg.norm(sec["origin"] - np.asarray(origin, dtype=np.float64)))
    if shift > 0.6 * sec["r_in"] or sec["r_out"] > 3.0 * sec["r_in"]:
        # The plane also slices the trunk or a neighbouring limb: this is not the section of one branch.
        raise ValueError(
            f"branch_bayonet: przekrój w punkcie cięcia [{origin[0]:.1f}, {origin[1]:.1f}, {origin[2]:.1f}] mm nie jest "
            f"zwartym przekrojem pojedynczej gałęzi (środek przekroju {shift:.1f} mm od osi, promień wpisany "
            f"{sec['r_in']:.1f} mm, opisany {sec['r_out']:.1f} mm) — cięcie obejmuje pień / rozgałęzienie albo przekrój "
            "jest zbyt płaski na okrągły czop; tnij dalej od rozgałęzienia albo użyj innego stylu."
        )
    g = max(float(clearance_mm), 0.0)
    g_eff = max(g, 2.0 * _SEAM_EPS_MM)
    dims = bayonet_dims(sec["r_in"], g, nozzle_mm, max_depth_mm)
    depth, r_base, r_tip, r_lug = dims["stud_depth_mm"], dims["stud_base_radius_mm"], dims["stud_tip_radius_mm"], dims["lug_radius_mm"]
    tan_c = math.tan(math.radians(BAYONET_CONE_HALF_ANGLE_DEG))
    lugs, beta, delta = int(dims["lug_count"]), dims["lug_width_deg"], dims["angular_clearance_deg"]
    z0, z1 = dims["lug_z0_mm"], dims["lug_z1_mm"]
    over = 0.5 * g_eff + 1.0
    # Faceting: chord sag <= 0.05 mm on the lug circle; the socket polygons are circumscribed (see `_pie`).
    segs = int(_clamp(math.ceil(math.pi / math.sqrt(2.0 * 0.05 / r_lug)), _BAYONET_MIN_SEGMENTS, 240))
    step = 360.0 / segs
    outside = 1.0 / math.cos(math.pi / segs)
    stud = mf.Manifold.cylinder(depth + over, r_base + over * tan_c, r_tip, segs).translate([0.0, 0.0, -over])
    hole = mf.Manifold.cylinder(depth + dims["floor_gap_mm"] + 1.0, (r_base + g_eff + 1.0 * tan_c) * outside,
                                (r_tip + g_eff - dims["floor_gap_mm"] * tan_c) * outside, segs).translate([0.0, 0.0, -1.0])
    male, female = [stud], [hole]
    period = 360.0 / lugs
    for k in range(lugs):
        lock = k * period                                   # locked (seated) angle of lug k, local frame
        entry = lock - BAYONET_TWIST_DEG                    # angle at which the lug travels down its entry slot
        male.append(_pie(r_lug, lock - 0.5 * beta, lock + 0.5 * beta, z0, z1, step))
        female.append(_pie(r_lug + g_eff + BAYONET_SLOT_EXTRA_MM, entry - 0.5 * beta - delta, entry + 0.5 * beta + delta, -1.0,
                           z1 + g_eff - 0.3, step, circumscribed=True))
        female.append(_pie(r_lug + g_eff, entry - 0.5 * beta - delta - 0.7, lock + 0.5 * beta + delta, z0 - g_eff,
                           z1 + g_eff, step, circumscribed=True))
    to_world = sec["to_world"]
    kerf_t = g_eff
    kerf = mf.Manifold.extrude(mf.CrossSection([[(float(a), float(b)) for a, b in sec["contour"]]]).offset(0.6), kerf_t)
    kerf = kerf.translate([0.0, 0.0, -0.5 * kerf_t]).transform(to_world)
    envelope = mf.Manifold.cylinder(depth + dims["floor_gap_mm"] + 0.9 * dims["wall_mm"] - 0.6, r_lug + g_eff + 0.9 * dims["wall_mm"],
                                    r_lug + g_eff + 0.9 * dims["wall_mm"], segs).translate([0.0, 0.0, 0.6]).transform(to_world)
    n_out = -sec["w"]
    # 1 mm probe slabs of the section on both sides of the kerf: "which piece has material here" also for a
    # hollow branch, where a point on the axis would sit in the cavity.
    inner_ring = mf.CrossSection([[(float(a), float(b)) for a, b in sec["contour"]]]).offset(-0.05)
    slab = mf.Manifold.extrude(inner_ring, 1.0)
    return {
        "origin": sec["origin"], "normal": n_out, "u": sec["u"], "v": sec["v"], "dims": dims, "section": sec,
        "male": mf.Manifold.batch_boolean(male, mf.OpType.Add).transform(to_world),
        "female": mf.Manifold.batch_boolean(female, mf.OpType.Add).transform(to_world),
        "kerf": kerf, "envelope": envelope, "kind": "bayonet_cone",
        "slab_out": slab.translate([0.0, 0.0, -(0.5 * kerf_t + 1.05)]).transform(to_world),
        "slab_in": slab.translate([0.0, 0.0, 0.5 * kerf_t + 0.05]).transform(to_world),
        "probe_stud": sec["origin"] - 0.5 * depth * n_out,
        "probe_floor": sec["origin"] - (depth + dims["floor_gap_mm"] + 0.45 * dims["wall_mm"]) * n_out,
    }


def _side_volumes(man: mf.Manifold, jt: Dict[str, Any]) -> Tuple[float, float]:
    """Material of `man` in the probe slabs on the outer (branch) and inner (trunk) side of a joint."""
    return float((man ^ jt["slab_out"]).volume()), float((man ^ jt["slab_in"]).volume())


def _split_at_joint(piece: mf.Manifold, jt: Dict[str, Any]) -> Optional[Tuple[mf.Manifold, mf.Manifold]]:
    """Cut `piece` with the local kerf of a joint: (outer = the branch, inner = everything else).

    None when the branch does not come free (a loop, or no material at the seam). Islands are taken by
    intersection with their own shell, which keeps closed cavities and leaves no zero-thickness films.
    """
    cut = piece - jt["kerf"]
    ref_out, ref_in = _side_volumes(cut, jt)
    if min(ref_out, ref_in) <= 1e-3:
        return None
    shells = [isl for isl in cut.decompose() if float(isl.volume()) > 0.0]
    outer_shell = None
    for isl in shells:
        on_out, on_in = _side_volumes(isl, jt)
        if on_out > 0.5 * ref_out:
            if on_in > 0.05 * ref_in:
                return None                       # the same island on both sides of the seam: not a free branch
            outer_shell = isl
            break
    others = [cut ^ isl for isl in shells if isl is not outer_shell]
    if outer_shell is None or not others:
        return None
    inner = mf.Manifold.batch_boolean(others, mf.OpType.Add) if len(others) > 1 else others[0]
    return cut ^ outer_shell, inner


def _split_bayonet(man: mf.Manifold, cuts: Sequence[int], clearance_mm: float, nozzle_mm: float,
                   field: Optional[Dict[str, Any]], skeleton: Optional[List[Dict[str, Any]]], ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Cut branches across their local axis and join them with conical bayonet studs (60 deg twist lock).

    With `skeleton` every polyline is one branch (trunk -> tip) and gets one cut; the trunk is part 1 and
    nested branches are mounted after their parent. Without it the body is a chain cut across the local
    tangent of its centre line (`target_modules`). Each cut is local (only the section around the axis), so
    other limbs crossing the same plane stay untouched; a branch that does not come free (a loop) is refused.
    """
    g = max(float(clearance_mm), 0.0)
    g_eff = max(g, 2.0 * _SEAM_EPS_MM)
    bb = np.asarray(man.bounding_box(), dtype=np.float64)
    far = 2.5 * float(np.linalg.norm(bb[3:] - bb[:3])) + 50.0
    joints: List[Dict[str, Any]] = []
    chain_axis = None
    if skeleton:
        if sum(1 for c in cuts if int(c) > 1) > 0:
            raise ValueError("branch_bayonet: skeleton wyznacza cięcia gałęzi — nie łącz go z target_modules / grid_divisions.")
        for k, branch in enumerate(skeleton, start=1):
            jt, last_error = None, None
            if branch["cut_at_mm"] is not None:
                candidates, searched = [float(branch["cut_at_mm"])], False
            else:
                # Walk from the trunk outwards and take the first position whose section is already the
                # branch's own (not wider than the limb further out): the fork and the trunk are skipped.
                searched = True
                radii: Dict[float, float] = {}
                for f in (0.15, 0.25, 0.35, 0.5, 0.65, 0.8):
                    try:
                        radii[f] = _axis_section(man, *_polyline_at(branch["points"], f * branch["length"]))["r_in"]
                    except ValueError as exc:
                        last_error = exc
                limb = [r for f, r in radii.items() if f >= 0.5]
                candidates = [f * branch["length"] for f, r in radii.items() if f < 0.8 and limb and r <= 1.25 * min(limb)]
                if not candidates and last_error is None:
                    last_error = ValueError(
                        f"branch_bayonet: na gałęzi {k} nie ma przekroju pojedynczej gałęzi (polilinia nie biegnie osią odnogi)."
                    )
            for dist in candidates:
                point, tangent = _polyline_at(branch["points"], dist)
                try:
                    cand = _bayonet_joint(man, point, tangent, g, nozzle_mm, max_depth_mm=None)
                except ValueError as exc:
                    last_error = exc
                    continue
                if _split_at_joint(man, cand) is None:
                    last_error = ValueError(
                        f"branch_bayonet: gałąź {k} nie oddziela się od bryły przy cięciu w {dist:.1f} mm od początku "
                        "polilinii (pętla albo zrośnięcie z inną gałęzią) — cięcie bagnetowe wymaga odnogi z wolnym końcem."
                    )
                    continue
                jt = cand
                jt["cut_at_mm"] = round(dist, 2)
                break
            if jt is None:
                hint = " (sprawdzono kilka pozycji wzdłuż gałęzi)" if searched else ""
                raise ValueError(f"{last_error}{hint}") from last_error
            jt["branch"] = k
            joints.append(jt)
    else:
        axis, n = _chain_axis(cuts, "branch_bayonet")
        chain_axis = axis
        cl = _centerline(man, axis, slabs=max(24, 4 * n))
        module_len = float(cl["length"]) / n
        for j in range(1, n):
            point, tangent, _radial = _centerline_point(cl, j / n)
            jt = _bayonet_joint(man, point, tangent, g, nozzle_mm, max_depth_mm=0.42 * module_len - 2.0)
            if _split_at_joint(man, jt) is None:
                raise ValueError(f"branch_bayonet: szew {j} nie rozdziela bryły na dwie części (kształt zamknięty / pętla).")
            jt["branch"] = j
            joints.append(jt)
            ctx["cut_diagnostics"].append({"axis": "CHAIN_" + "XYZ"[axis], "joint": j,
                                           "origin_mm": [round(float(c), 2) for c in jt["origin"]],
                                           "normal_source": "centerline", "stress_guided_applied": False})
    for jt in joints:
        d = jt["dims"]
        jt["mark_amp"] = d["stud_depth_mm"] + d["floor_gap_mm"] + 1.0
        ratio = jt["section"]["r_out"] / max(jt["section"]["r_in"], 1e-9)
        if ratio > 1.8:
            ctx["warnings"].append(
                f"branch_bayonet: przekrój przy cięciu {jt['branch']} jest owalny (promień opisany / wpisany = {ratio:.1f}); "
                f"czop Ø{2.0 * d['stud_base_radius_mm']:.1f} mm jest wymiarowany z promienia wpisanego "
                f"{jt['section']['r_in']:.1f} mm, więc złącze jest słabsze niż przekrój — rozważ inny styl."
            )
        if skeleton:
            ctx["cut_diagnostics"].append({"axis": "BRANCH", "joint": jt["branch"],
                                           "origin_mm": [round(float(c), 2) for c in jt["origin"]],
                                           "normal": [round(float(c), 4) for c in jt["normal"]],
                                           "cut_at_mm": jt.get("cut_at_mm"), "normal_source": "skeleton",
                                           "stress_guided_applied": False})
    # Epiphysis bossing for a local branch seam: the section contour, extruded over the depth of the lock, is
    # made solid (pores, hollow branch). A convex hull of the neighbourhood would bridge the branch to its trunk.
    body = man
    stats = ctx.get("joinery_stats")
    if stats is not None:
        boss = 3.0 * float(nozzle_mm)
        added_total, bossed = 0.0, 0
        for jt in joints:
            d = jt["dims"]
            ring = mf.CrossSection([[(float(a), float(b)) for a, b in jt["section"]["contour"]]]).offset(-0.05)
            reach = d["stud_depth_mm"] + d["floor_gap_mm"] + d["wall_mm"]
            prism = mf.Manifold.extrude(ring, reach + boss + g_eff).translate([0.0, 0.0, -(boss + 0.5 * g_eff)])
            prism = prism.transform(jt["section"]["to_world"])
            inside = body ^ prism
            if inside.is_empty():
                continue
            fill = prism ^ inside.hull()                      # never beyond the outer skin of a tapering branch
            before = float(body.volume())
            grown = body + fill
            gain = float(grown.volume()) - before
            if gain > 0.5:
                body, added_total, bossed = grown, added_total + gain, bossed + 1
        stats.update({"epiphysis_boss_mm": round(boss, 3), "min_seam_material_mm": round(boss, 3),
                      "seams_bossed": bossed, "added_volume_mm3": round(added_total, 1)})
    for jt in joints:
        missing = _missing_fraction(body, jt["envelope"])
        if missing > 0.03:
            raise ValueError(
                f"branch_bayonet: gniazdo czopa przy cięciu {jt['branch']} (głębokość {jt['dims']['stud_depth_mm']:.1f} mm, "
                f"otulina {jt['dims']['wall_mm']:.1f} mm) nie mieści się w materiale po stronie pnia "
                f"(brakuje {100.0 * missing:.0f}% obwiedni) — przesuń cięcie (cut_at_mm) dalej od rozgałęzienia."
            )
    # Local cuts: every joint splits the one piece that has material on both sides of its seam.
    ledger = ctx.get("ledger")
    if ledger is not None:
        ledger["cut_mm3"] = ledger.get("cut_mm3", 0.0) + float(body.volume())
    pieces: List[mf.Manifold] = [body]
    for jt in joints:
        scores = [min(_side_volumes(pc, jt)) for pc in pieces]
        idx = int(np.argmax(scores))
        if scores[idx] <= 1e-3:
            raise ValueError(f"branch_bayonet: cięcie {jt['branch']} trafia w już istniejący szew albo poza materiał.")
        piece = pieces[idx]
        before = float(piece.volume())
        male = jt["male"] ^ piece
        halves = _split_at_joint(piece, jt)
        if halves is None:
            raise ValueError(f"branch_bayonet: gałąź {jt['branch']} nie oddziela się od pnia (pętla).")
        outer = halves[0] + male
        inner = halves[1] - jt["female"]
        if ledger is not None:
            ledger["kerf_mm3"] = ledger.get("kerf_mm3", 0.0) + before - float(outer.volume()) - float(inner.volume())
        pieces[idx] = inner
        pieces.append(outer)
    # Who plugs into whom is read back from the finished geometry (robust to nested / reordered branches).
    child_of: Dict[int, int] = {}
    parent_of: Dict[int, int] = {}
    for k, jt in enumerate(joints):
        child = next((i for i, pc in enumerate(pieces) if _has_material(pc, jt["probe_stud"])), None)
        parent = next((i for i, pc in enumerate(pieces) if i != child and _has_material(pc, jt["probe_floor"])), None)
        if child is None or parent is None or child in parent_of:
            raise ValueError(
                f"branch_bayonet: cięcie {jt['branch']} nie daje jednoznacznej pary pień–gałąź (cięcia zbyt blisko siebie "
                "albo gniazdo przebija sąsiednią gałąź)."
            )
        parent_of[child], child_of[k] = parent, child
        jt["child"], jt["parent"] = child, parent
    roots = [i for i in range(len(pieces)) if i not in parent_of]
    if len(roots) != 1:
        raise ValueError("branch_bayonet: cięcia nie tworzą drzewa z jednym pniem (sprawdź kolejność i kierunki gałęzi).")
    order, queue = [], [roots[0]]
    while queue:
        cur = queue.pop(0)
        order.append(cur)
        queue.extend(jt["child"] for jt in joints if jt["parent"] == cur)
    if len(order) != len(pieces):
        raise ValueError("branch_bayonet: cięcia nie tworzą spójnego drzewa montażu.")
    new_id = {old: k for k, old in enumerate(order)}
    by_child = {jt["child"]: jt for jt in joints}
    modules = [pieces[old] for old in order]
    world_up = [(np.array([0.0, 0.0, 1.0]), np.array([1.0, 0.0, 0.0])), (np.array([0.0, 0.0, -1.0]), np.array([1.0, 0.0, 0.0])),
                (np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0])), (np.array([-1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0])),
                (np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0])), (np.array([0.0, -1.0, 0.0]), np.array([0.0, 0.0, 1.0]))]
    rows: List[Dict[str, Any]] = []
    frames: List[Dict[str, Any]] = []
    joint_rows: List[Dict[str, Any]] = []
    for k, old in enumerate(order):
        mod = modules[k]
        bbm = np.asarray(mod.bounding_box(), dtype=np.float64)
        jt = by_child.get(old)
        touching = [q for q in joints if q["child"] == old or q["parent"] == old]
        wall = min((q["dims"]["socket_wall_mm"] for q in touching), default=None)
        _vol, ctr = _volume_centroid(mod)
        comp = sample_principal_axes(field, ctr)["e3"] if field else None
        row: Dict[str, Any] = {
            "role": "abutment" if jt is None else "segment", "assembly_step": k + 1, "label": str(k + 1),
            "joint_kind": "bayonet_cone",
        }
        if jt is None:
            row.update({"insertion_vector": np.array([0.0, 0.0, -1.0]), "feature_amplitude_mm": 0.0,
                        "recommended_explode_mm": recommended_explode_mm(float(np.max(bbm[3:] - bbm[:3])), 0.0)})
            axis_dir = np.eye(3)[int(np.argmax(bbm[3:] - bbm[:3]))]
            dirs = world_up
        else:
            d = jt["dims"]
            ins = -jt["normal"]
            row.update({
                "insertion_vector": _unit(ins), "feature_amplitude_mm": round(d["stud_depth_mm"], 3),
                "recommended_explode_mm": recommended_explode_mm(float(np.max(bbm[3:] - bbm[:3])), d["stud_depth_mm"]),
                "seam_normal": _vec3(jt["normal"]), "parent_part_id": new_id[jt["parent"]] + 1,
                "twist_lock": {"axis": _vec3(_unit(ins)), "axis_point_mm": _vec3(jt["origin"]), "angle_deg": BAYONET_TWIST_DEG,
                               "retention": "friction"},
            })
            axis_dir = jt["normal"]
            dirs = [(jt["u"], jt["normal"]), (-jt["u"], jt["normal"]), (jt["v"], jt["normal"]), (-jt["v"], jt["normal"])] + world_up
            joint_rows.append({
                "part_id": k + 1, "parent_part_id": new_id[jt["parent"]] + 1, "origin_mm": _vec3(jt["origin"]),
                "axis": _vec3(jt["normal"]), "cut_at_mm": jt.get("cut_at_mm"),
                "section_radius_mm": round(d["section_radius_mm"], 3), "stud_depth_mm": round(d["stud_depth_mm"], 3),
                "stud_base_radius_mm": round(d["stud_base_radius_mm"], 3), "stud_tip_radius_mm": round(d["stud_tip_radius_mm"], 3),
                "lug_radius_mm": round(d["lug_radius_mm"], 3), "lug_count": int(d["lug_count"]),
                "lug_width_deg": d["lug_width_deg"], "socket_wall_mm": round(d["socket_wall_mm"], 3),
            })
        if wall is not None:
            row["min_seam_wall_mm"] = round(float(wall), 3)
        row["local_compression_dir"] = _unit(comp if comp is not None else axis_dir, fallback=(1.0, 0.0, 0.0))
        rows.append(row)
        # The socket (deep) is in the parent; on the child's own side only the seam face has to be kept clear,
        # but its stud reaches behind the seam (5th item: zone behind the seam), so no number on the stud tip.
        own = jt if jt is not None else (touching[0] if touching else None)
        facets = [] if own is None else [(d_, own["normal"], own["section"]["r_in"])
                                         for d_ in (own["u"], -own["u"], own["v"], -own["v"])]
        frames.append({"dirs": dirs, "facets": facets,
                       "seams": [(q["origin"], q["normal"], q["mark_amp"] if q["parent"] == old else 1.0,
                                  q["section"]["r_out"] + 2.0, q["mark_amp"]) for q in touching]})
    extra = {
        "bayonet": {"twist_deg": BAYONET_TWIST_DEG, "cone_half_angle_deg": BAYONET_CONE_HALF_ANGLE_DEG,
                    "mode": "skeleton" if skeleton else "chain", "joints": joint_rows},
        "centerline_kind": "skeleton" if skeleton else "polyline",
    }
    if chain_axis is not None:
        extra["chain_axis"] = "XYZ"[chain_axis]
    return {"manifolds": modules, "modules": rows, "extra": extra, "mark_frames": frames}


# --------------------------------------------------------------------------------------
# Dispatcher
# --------------------------------------------------------------------------------------

def split_interlocking(
    man: mf.Manifold,
    style: str,
    cuts: Sequence[int],
    clearance_mm: float = 0.2,
    nozzle_mm: float = 0.4,
    material: str = "pla",
    joinery_target: Optional[str] = None,
    field: Optional[Dict[str, Any]] = None,
    wedge_angle_deg: Optional[float] = None,
    tendon_diameter_mm: float = DEFAULT_TENDON_DIAMETER_MM,
    engrave_part_numbers: bool = True,
    warnings_out: Optional[List[str]] = None,
    skeleton: Optional[Any] = None,
    friction_mu: Optional[float] = None,
    min_wall_mm: Optional[float] = None,
    cover_mm: Optional[float] = None,
    tendon_count: int = 1,
    tendon_spacing_mm: Optional[float] = None,
    snap_detent: bool = True,
    edge_land_mm: Optional[float] = None,
    lip_thickening_mm: float = 0.0,
    flank_fit_mm: Optional[float] = None,
) -> Dict[str, Any]:
    """Cut `man` into self-locking modules. Returns {"manifolds", "modules", "extra", "cut_diagnostics"}.

    `manifolds[i]` and `modules[i]` describe part_id i + 1 (seated pose, model coordinates, mm).
    `skeleton` (branch polylines, see `normalize_skeleton`) is used by `branch_bayonet` only.
    """
    resolved = resolve_interlocking_style(style)
    if resolved is None:
        raise ValueError(f"Nieznany styl samoklinujący {style!r}; dozwolone: {', '.join(INTERLOCKING_STYLES)}.")
    joinery = normalize_joinery_target(joinery_target) or "direct_print"
    if joinery == "segmented_formwork" and resolved == "osteomorphic_tia":
        raise NotImplementedError(
            "joinery_target='segmented_formwork' dla split_style='osteomorphic_tia' jest zaplanowany na rundę 2 "
            "(kołnierz na licu płyty wymaga wskazania strony zalewowej); użyj voussoir_wedge albo condyle_tendon."
        )
    if joinery == "segmented_formwork" and resolved in ROUND2_STYLES:
        raise NotImplementedError(
            f"joinery_target='segmented_formwork' nie jest wspierany dla split_style={resolved!r}: zamek leży w litym "
            "przekroju modułu (ogon / czop z gniazdem), którego cienka ścianka szalunku nie ma, a obrót bagnetu "
            "wyklucza pierścień pióro-wpust. Do szalunków użyj voussoir_wedge albo condyle_tendon."
        )
    branches = normalize_skeleton(skeleton)
    if branches is not None and resolved != "branch_bayonet":
        raise ValueError(f"skeleton jest obsługiwany tylko przez split_style='branch_bayonet', nie przez {resolved!r}.")
    warnings = warnings_out if warnings_out is not None else []
    ledger: Dict[str, Any] = {"warnings": warnings}
    joinery_stats: Dict[str, Any] = {"target": joinery}
    ctx: Dict[str, Any] = {"warnings": warnings, "cut_diagnostics": [], "ledger": ledger, "joinery_stats": joinery_stats, "flank_fit_mm": flank_fit_mm}
    ext0 = np.asarray(man.bounding_box(), dtype=np.float64)
    depth0 = 2.5 * float(np.linalg.norm(ext0[3:] - ext0[:3])) + 80.0

    def pre_cut(body: mf.Manifold, seams: List[Dict[str, Any]], setup: Optional[Dict[str, Any]]) -> mf.Manifold:
        near = float(setup["radius"]) if setup else None
        if joinery == "segmented_formwork":
            return _formwork_collars(body, seams, nozzle_mm, depth0, near, joinery_stats)
        return _epiphysis_boss(body, seams, nozzle_mm, clearance_mm, depth0, near, joinery_stats)

    ctx["pre_cut"] = pre_cut
    if joinery == "segmented_formwork":
        ctx["joint_breaks"], ctx["joint_w"] = _tongue_hooks(nozzle_mm)
    if resolved == "voussoir_wedge":
        plan = _split_voussoir(
            man, cuts, clearance_mm, nozzle_mm, material, field, wedge_angle_deg, ctx,
            friction_mu=friction_mu, min_wall_mm=min_wall_mm, edge_land_mm=edge_land_mm,
        )
    elif resolved == "osteomorphic_tia":
        if lip_thickening_mm > 0.0:
            ctx["warnings"].append(
                f"osteomorphic_tia: aktywne pogrubienie brzegów lip_thickening_mm={lip_thickening_mm:g} mm."
            )
        plan = _split_osteomorphic(man, cuts, clearance_mm, nozzle_mm, field, ctx)
    elif resolved == "condyle_tendon":
        plan = _split_condyle(
            man, cuts, clearance_mm, nozzle_mm, field, tendon_diameter_mm, ctx,
            cover_mm=cover_mm, min_wall_mm=min_wall_mm,
            tendon_count=tendon_count, tendon_spacing_mm=tendon_spacing_mm,
        )
    elif resolved == "tapered_dovetail":
        plan = _split_dovetail(man, cuts, clearance_mm, nozzle_mm, field, ctx, snap_detent=snap_detent)
    else:
        plan = _split_bayonet(man, cuts, clearance_mm, nozzle_mm, field, branches, ctx)

    if joinery == "segmented_formwork":
        warnings.extend(finish_formwork_joinery(
            joinery_stats, plan["manifolds"], clearance_mm, plan.get("extra", {}).get("condyle_head_width_mm")
        ))
    # Volume balance right after the cut: modules + seam kerf + reported strays must give back the body.
    ledger.setdefault("cut_mm3", float(man.volume()))
    expected = float(ledger["cut_mm3"]) - float(ledger.get("kerf_mm3", 0.0))
    got = sum(float(m.volume()) for m in plan["manifolds"])
    if got < 0.99 * expected:
        warnings.append(
            f"Moduły zawierają {100.0 * got / max(expected, 1e-9):.1f}% materiału bryły po odjęciu szczelin szwów "
            f"(brakuje {expected - got:.0f} mm³) — sprawdź kształt i liczbę modułów."
        )
    if engrave_part_numbers:
        for i, (mod, row) in enumerate(zip(list(plan["manifolds"]), plan["modules"])):
            carved, mark = _engrave_label(mod, row["label"], plan["mark_frames"][i], nozzle_mm, clearance_mm)
            if not mark["safe_zone_ok"] and plan["mark_frames"][i].get("facets"):
                carved, mark = _engrave_on_facet(mod, row["label"], plan["mark_frames"][i], nozzle_mm, clearance_mm)
            plan["manifolds"][i] = carved
            row["number_mark"] = mark
            if not mark["safe_zone_ok"]:
                warnings.append(f"Moduł {i + 1}: nie wygrawerowano numeru '{row['label']}' ({mark['reason']}).")
    cleaned = []
    dropped_shells_total = 0
    for m in plan["manifolds"]:
        mc, _ = _float32_clean(m)
        mc, n_drop = _strip_zero_volume_components(mc)
        dropped_shells_total += n_drop
        cleaned.append(mc)
    plan["manifolds"] = cleaned
    got = sum(float(m.volume()) for m in plan["manifolds"])
    mean = got / max(len(plan["manifolds"]), 1)
    for i, m in enumerate(plan["manifolds"], start=1):
        v = float(m.volume())
        if not (0.15 * mean <= v <= 4.0 * mean):
            warnings.append(f"Moduł {i} ma nietypową objętość ({v:.0f} mm³ przy średniej {mean:.0f} mm³).")
    extra = dict(plan.get("extra", {}))
    extra["joinery"] = joinery_stats
    extra["volume_balance"] = {
        "cut_mm3": round(float(ledger["cut_mm3"]), 1), "kerf_mm3": round(float(ledger.get("kerf_mm3", 0.0)), 1),
        "dropped_mm3": round(float(ledger.get("dropped_mm3", 0.0)), 1),
    }
    return {"manifolds": plan["manifolds"], "modules": plan["modules"], "extra": extra,
            "cut_diagnostics": ctx["cut_diagnostics"]}

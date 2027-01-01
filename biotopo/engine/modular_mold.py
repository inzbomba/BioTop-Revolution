"""Modular self-locking casting mold (`modular_mold`, pakiet D9).

Multi-piece rigid mold for bionic casts with undercuts (branches, arches, through-windows)
and for molds larger than the printer bed. Design (spec `D9-spec-opus.md`):

* pull directions ``d_k`` from a greedy cover of the Gauss sphere with a hard draft,
  refined by a smooth minimax of the per-face best draft;
* sectors are cells of a *max-affine diagram* ``cell_k = {p : p.d_k - w_k >= p.d_j - w_j}``.
  Because the cell normal equals the pull vector, a sector translated along its own
  ``d_k`` never leaves its cell, so sectors never collide with each other (any ``w``);
  the offsets ``w_k`` are fitted to the cast faces (non-star-shaped bodies, e.g. torus);
* removable core plugs only for *through* holes (holes in the exact projected silhouette);
* conical pins + tongue-and-groove between neighbouring sectors, extruded along the pull
  vector of the piece removed earlier (relative motion), so they never jam;
* a self-locking keystone collar (tapered bands on a drum envelope), sized from the
  hydrostatic / expansion pressure (rho*g*h) and from the sector deflection between bands;
* export ``modular_mold_bundle.zip`` with ``demolding_sequence.json`` (choreography for
  the 3D viewer) and a Polish instruction file.

The module never touches the legacy builders: `formwork.build_casting_mold` dispatches
here lazily only when the mode is ``"modular_mold"``.
"""

from __future__ import annotations

import json
import math
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np
import trimesh

from biotopo.both_words import Both, en_of, english_name
from biotopo.engine.precision import manifold_to_trimesh, trimesh_to_manifold
from biotopo.formwork_materials import (
    SHELL_HDT_C,
    compute_composite_fill_properties,
    get_fill_material,
    get_reinforcement,
)

G = 9.81
K_MIN = 3
K_MAX = 16
DRAFT_MAX_DEG = 15.0
UNDERCUT_TOL_DEG = 0.5
SWEEP_COLLISION_TOL_MM3 = 1.0
# auto-K accepts a layout only when the estimated undercut area is ~0 (validation rejects
# any undercut triangle > 0.5 deg, so the estimate must not tolerate 0.1 % of the area)
AUTO_K_UNDERCUT_FRAC = 1e-6
RETRY_LAYOUTS = 3  # extra layouts tried when the real validation fails (spec §3.3)
# samples closer than (clr/2 - tol) to a cell plane lie in the parting gap (no piece);
# the tolerance keeps the estimate conservative w.r.t. the 0.01 mm rim inset
MARGIN_TOL_MM = 0.02
# refined directions closer than this to a preferred/axis direction snap onto it (exact
# vertical / horizontal pulls for prismatic casts; a 0.06 deg tilt of -z jams a 300 mm wall)
SNAP_DIRECTION_DEG = 2.0

ROLE_COLLAR = "keystone_collar"
ROLE_PLUG = "core_plug"
ROLE_SECTOR = "mold_sector"
ROLE_REFERENCE = "cast_part_reference"
ROLES = (ROLE_COLLAR, ROLE_PLUG, ROLE_SECTOR, ROLE_REFERENCE)

BUNDLE_NAME = "modular_mold_bundle.zip"
SEQUENCE_NAME = "demolding_sequence.json"
INSTRUCTION_NAME = "instrukcja_formy_modulowej.txt"
INSTRUCTION_NAME_EN = "multi_part_mould_instructions.txt"
COLLAR_STL = "mold_collar_keystone.stl"
REFERENCE_STL = "cast_part_reference.stl"
SCHEMA_ID = "biotopo.demolding_sequence/v1"

# Allowable long-term band stress of printed FDM parts [MPa] (spec §2.1); others from material.
BAND_ALLOW_MPA: Dict[str, float] = {"pla": 20.0, "petg": 18.0, "asa": 18.0, "pa_cf": 30.0}
# Allowed sector deflection between collar bands [mm] (~half of the tongue clearance).
DEFLECTION_ALLOW_MM: Dict[str, float] = {"resin": 0.05, "concrete": 0.10, "foam": 0.15}


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ModularMoldOptions:
    """Tuning knobs of `modular_mold` (all optional; defaults = safe v1 behaviour)."""

    target_pieces: Optional[int] = None  # K sectors 3..16; None = auto (start 4)
    target_pieces_requested: Optional[int] = None  # raw request before clamping (for K_CLAMPED)
    draft_deg: float = 1.5
    draft_deg_requested: Optional[float] = None  # raw request before clamping to 0..15 (DRAFT_CLAMPED)
    clearance_mm: Optional[float] = None  # None -> fw.parting_clearance_mm
    wall_mm: Optional[float] = None  # None -> max(fw.mold_wall_mm, 4.5, pressure wall)
    envelope: str = "drum"  # v1: only "drum"; "contoured" = v2
    core_plugs: str = "auto"  # "auto" | "off"
    min_plug_diameter_mm: Optional[float] = None  # None -> max(10, 2*fill.min_channel_mm)
    max_plugs: int = 4
    locks: bool = True
    tongue: bool = True
    collar: bool = True
    collar_taper_deg: float = 6.0
    friction_mu: float = 0.30
    fit_offsets: bool = True
    bed_mm: Optional[Tuple[float, float, float]] = None
    split_over_bed: bool = True
    max_pieces_total: int = 24
    decimate_faces: int = 20000
    drum_segments: int = 64
    seed: int = 0


_OPTION_FIELDS = set(ModularMoldOptions.__dataclass_fields__.keys())

# FormworkSettings field name (contract for models.py) -> option name
_FW_FIELD_MAP: Dict[str, str] = {
    "target_mold_pieces": "target_pieces",
    "mold_draft_deg": "draft_deg",
    "modular_core_plugs": "core_plugs",
    "modular_collar": "collar",
    "modular_collar_taper_deg": "collar_taper_deg",
    "modular_split_over_bed": "split_over_bed",
    "modular_locks": "locks",
    "modular_tongue": "tongue",
}


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """Duck-typed getter for pydantic models, SimpleNamespace and plain dicts."""
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _clamp_k(k: Optional[int]) -> Optional[int]:
    if k is None:
        return None
    return int(min(K_MAX, max(K_MIN, int(k))))


def resolve_modular_options(
    fw: Any,
    spec: Any = None,
    overrides: Optional[Mapping[str, Any]] = None,
) -> ModularMoldOptions:
    """Build `ModularMoldOptions` from FormworkSettings-like object (duck typing) + overrides.

    Fields not yet present in `models.FormworkSettings` are read with `getattr`, so once
    they are added there they start working here
    without changes. `overrides` (dict, option names or FormworkSettings names) win.
    """
    vals: Dict[str, Any] = {}
    clr = _get(fw, "parting_clearance_mm")
    if clr is not None:
        vals["clearance_mm"] = max(0.0, float(clr))
    for fw_key, opt_key in _FW_FIELD_MAP.items():
        v = _get(fw, fw_key)
        if v is not None:
            vals[opt_key] = v
    bed = _get(_get(spec, "bionic"), "printer_bed_mm") if spec is not None else None
    if bed is not None:
        vals["bed_mm"] = tuple(float(b) for b in bed)
    for k, v in dict(overrides or {}).items():
        key = _FW_FIELD_MAP.get(k, k)
        if key in _OPTION_FIELDS:
            vals[key] = v

    if "core_plugs" in vals and isinstance(vals["core_plugs"], bool):
        vals["core_plugs"] = "auto" if vals["core_plugs"] else "off"
    if "bed_mm" in vals and vals["bed_mm"] is not None:
        vals["bed_mm"] = tuple(float(b) for b in vals["bed_mm"])
    if vals.get("target_pieces") is not None:
        req = int(vals["target_pieces"])
        vals.setdefault("target_pieces_requested", req)
        vals["target_pieces"] = _clamp_k(req)
    if "draft_deg" in vals:
        raw = float(vals["draft_deg"])
        vals["draft_deg"] = float(min(DRAFT_MAX_DEG, max(0.0, raw)))
        if vals["draft_deg"] != raw:
            vals.setdefault("draft_deg_requested", raw)
    return ModularMoldOptions(**{k: v for k, v in vals.items() if k in _OPTION_FIELDS})


def merge_modular_options(opts: ModularMoldOptions, overrides: Optional[Mapping[str, Any]]) -> ModularMoldOptions:
    """Explicit merge: `overrides` (option or FormworkSettings names) win over `opts`.

    Used by `formwork.build_casting_mold` when a mode dict carries option keys and a
    `ModularMoldOptions` is passed as well (review: the dict keys were silently ignored).
    Clamping (K, draft) follows `resolve_modular_options`.
    """
    if not overrides:
        return opts
    base = {k: getattr(opts, k) for k in _OPTION_FIELDS}
    # re-resolve only the overridden keys, then lay them over the given options
    res = resolve_modular_options(None, None, overrides)
    for k, v in dict(overrides).items():
        key = _FW_FIELD_MAP.get(k, k)
        if key in _OPTION_FIELDS:
            base[key] = getattr(res, key)
            if key == "target_pieces":
                base["target_pieces_requested"] = res.target_pieces_requested
            if key == "draft_deg":
                base["draft_deg_requested"] = res.draft_deg_requested
    return ModularMoldOptions(**base)


# ---------------------------------------------------------------------------
# Small geometry helpers
# ---------------------------------------------------------------------------


def _unit(v: Any) -> np.ndarray:
    a = np.asarray(v, dtype=np.float64).reshape(3)
    n = float(np.linalg.norm(a))
    return a / n if n > 1e-12 else np.array([0.0, 0.0, 1.0])


def _axis_vec(pour_axis: Any) -> np.ndarray:
    if isinstance(pour_axis, str):
        mapping = {
            "+z": (0, 0, 1),
            "-z": (0, 0, -1),
            "+x": (1, 0, 0),
            "-x": (-1, 0, 0),
            "+y": (0, 1, 0),
            "-y": (0, -1, 0),
        }
        return np.asarray(mapping.get(pour_axis, (0, 0, 1)), dtype=np.float64)
    return _unit(pour_axis)


def _rotation_to_z(a: np.ndarray) -> np.ndarray:
    """Rotation matrix R with R @ a = +z (Rodrigues)."""
    a = _unit(a)
    z = np.array([0.0, 0.0, 1.0])
    dot = float(np.clip(a @ z, -1.0, 1.0))
    if dot > 1.0 - 1e-12:
        return np.eye(3)
    if dot < -1.0 + 1e-12:
        return np.diag([1.0, -1.0, -1.0])
    v = np.cross(a, z)
    s = float(np.linalg.norm(v))
    vx = np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])
    return np.eye(3) + vx + (vx @ vx) * ((1.0 - dot) / (s * s))


def _frame_to_plane(m: np.ndarray) -> np.ndarray:
    """Orthonormal rows (u, v, m): maps world vectors into a frame whose z = m."""
    m = _unit(m)
    helper = np.array([1.0, 0.0, 0.0]) if abs(m[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = _unit(np.cross(helper, m))
    v = np.cross(m, u)
    return np.vstack([u, v, m])


def _affine(rot: np.ndarray, t: np.ndarray) -> List[List[float]]:
    return [[float(rot[i, 0]), float(rot[i, 1]), float(rot[i, 2]), float(t[i])] for i in range(3)]


def fibonacci_sphere(n: int) -> np.ndarray:
    i = np.arange(n, dtype=np.float64) + 0.5
    phi = np.arccos(1.0 - 2.0 * i / n)
    theta = math.pi * (1.0 + 5.0**0.5) * i
    return np.column_stack([np.cos(theta) * np.sin(phi), np.sin(theta) * np.sin(phi), np.cos(phi)])


# ---------------------------------------------------------------------------
# Pull directions (spec §3.1)
# ---------------------------------------------------------------------------


def _coverage(normals: np.ndarray, areas: np.ndarray, D: np.ndarray, s: float) -> Tuple[np.ndarray, float]:
    dots = normals @ D.T
    ok = dots >= s - 1e-12
    best = np.where(ok, dots, -np.inf)
    labels = np.where(ok.any(axis=1), np.argmax(best, axis=1), -1)
    tot = max(1e-12, float(areas.sum()))
    return labels.astype(np.int64), float(areas[labels < 0].sum()) / tot


def _minimax_refine(
    normals: np.ndarray,
    areas: np.ndarray,
    D0: np.ndarray,
    pinned: int,
    iters: int = 400,
    beta: float = 40.0,
    gamma: float = 60.0,
) -> np.ndarray:
    """Smooth maximisation of min_i max_k n_i.d_k (projected gradient on unit vectors)."""
    D = D0.copy()
    w = areas / max(1e-12, float(areas.sum()))
    step = 0.05
    for _ in range(iters):
        m = normals @ D.T  # (F, K)
        mm = m.max(axis=1, keepdims=True)
        e = np.exp(beta * (m - mm))
        p = e / e.sum(axis=1, keepdims=True)
        smax = mm[:, 0] + np.log(e.sum(axis=1)) / beta
        z = -gamma * smax
        z = z - z.max()
        q = w * np.exp(z)
        q = q / max(1e-300, float(q.sum()))
        grad = (p * q[:, None]).T @ normals  # (K, 3)
        grad -= np.sum(grad * D, axis=1, keepdims=True) * D  # tangent projection
        if pinned > 0:
            grad[:pinned] = 0.0
        D = D + step * grad / max(1e-12, float(np.abs(grad).max()))
        D /= np.linalg.norm(D, axis=1, keepdims=True)
        step *= 0.993
    return D


def choose_pull_directions(
    normals: np.ndarray,
    areas: np.ndarray,
    K: int,
    draft_deg: float,
    preferred: Sequence[np.ndarray] = (),
    beta_min_deg: float = 25.0,
    seed: int = 0,
    pin_first: bool = True,
    refine: bool = True,
) -> Tuple[np.ndarray, np.ndarray, float]:
    """Choose K unit pull vectors covering the cast normals with a hard draft.

    Returns (D (K,3), labels (F,) with -1 for faces without any direction satisfying the
    draft, uncovered area fraction). Greedy cover (spec §3.1) followed, when coverage is
    incomplete, by a smooth minimax refinement (first preferred direction stays pinned).
    """
    N = np.asarray(normals, dtype=np.float64).reshape(-1, 3)
    A = np.asarray(areas, dtype=np.float64).reshape(-1)
    K = int(max(1, K))
    s = math.sin(math.radians(max(0.0, float(draft_deg))))
    pref = [_unit(p) for p in preferred]
    axes = [np.array(v, dtype=np.float64) for v in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))]
    cand = np.vstack(pref + axes + [fibonacci_sphere(512)]) if pref else np.vstack(axes + [fibonacci_sphere(512)])
    cos_beta = math.cos(math.radians(beta_min_deg))

    dots_all = N @ cand.T  # (F, C)
    meets = dots_all >= s
    bonus = 1.0 + 0.25 * np.minimum(np.maximum(dots_all, 0.0), 0.7)
    covered = np.zeros(len(N), dtype=bool)
    chosen: List[int] = []
    if pin_first and pref:
        chosen.append(0)  # pour axis (+a): lid sector carries the sprue and the vents
        covered |= meets[:, 0]
    for _k in range(K - len(chosen)):
        gain = ((A * (~covered))[:, None] * meets * bonus).sum(axis=0)
        # tiny preference for listed preferred directions (deterministic tie-break)
        gain[: len(pref)] *= 1.0 + 1e-6
        for j in chosen:
            gain[cand @ cand[j] > cos_beta] = -1e18
        j = int(np.argmax(gain))
        chosen.append(j)
        covered |= meets[:, j]
    D = cand[chosen].copy()
    labels, unc = _coverage(N, A, D, s)

    if K >= 2 and refine:
        pinned = 1 if (pin_first and pref) else 0
        best_D, best_key = D, (unc, -float((N @ D.T).max(axis=1).min()))
        rng = np.random.default_rng(int(seed))
        inits = [D]
        for _ in range(3):
            R = rng.normal(size=(K, 3))
            R /= np.linalg.norm(R, axis=1, keepdims=True)
            if pinned:
                R[0] = D[0]
            inits.append(R)
        for D0 in inits:
            Dr = _minimax_refine(N, A, D0, pinned)
            sep = Dr @ Dr.T - np.eye(K) * 2.0
            if float(sep.max()) > cos_beta + 1e-9:
                continue
            _lab, u = _coverage(N, A, Dr, s)
            key = (u, -float((N @ Dr.T).max(axis=1).min()))
            if key < best_key:
                best_D, best_key = Dr, key
        D = best_D
        labels, unc = _coverage(N, A, D, s)

    # snap nearly-axial directions onto the axis (minimax leaves ~0.1 deg tilts that make
    # exactly vertical/horizontal walls slightly negative); keep a snap only if it does not
    # lose coverage nor more than 0.05 deg of the worst draft and keeps the separation
    snap_cos = math.cos(math.radians(SNAP_DIRECTION_DEG))
    snap_sin = math.sin(math.radians(SNAP_DIRECTION_DEG))
    targets = np.vstack(pref + axes) if pref else np.vstack(axes)
    for k in range(len(D)):
        dots_t = targets @ D[k]
        j = int(np.argmax(dots_t))
        if dots_t[j] >= snap_cos:
            target = targets[j]
        elif 1e-15 < abs(float(D[k][2])) < snap_sin:
            target = _unit(np.array([D[k][0], D[k][1], 0.0]))  # horizontal pull (walls // axis)
        else:
            continue
        if float(target @ D[k]) > 1.0 - 1e-15:
            continue
        trial = D.copy()
        trial[k] = target
        sep = trial @ trial.T - np.eye(len(trial)) * 2.0
        if float(sep.max()) > cos_beta + 1e-9:
            continue
        lab_t, unc_t = _coverage(N, A, trial, s)
        worst_old = float((N @ D.T).max(axis=1).min()) if len(N) else 1.0
        worst_new = float((N @ trial.T).max(axis=1).min()) if len(N) else 1.0
        if unc_t <= unc + 1e-12 and worst_new >= worst_old - math.sin(math.radians(0.05)):
            D, labels, unc = trial, lab_t, unc_t
    return D, labels, unc


# ---------------------------------------------------------------------------
# Max-affine cells and offsets (spec §3.2-3.3)
# ---------------------------------------------------------------------------


def _pair_norms(D: np.ndarray) -> np.ndarray:
    """|d_k - d_j| with +inf on the diagonal (K, K)."""
    nn = np.linalg.norm(D[:, None, :] - D[None, :, :], axis=2)
    nn[nn < 1e-9] = np.inf
    return nn


def cell_and_margin(f: np.ndarray, nn: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Cell (argmax f) and the distance of each point from its cell boundary planes.

    `f` (P, K) = p.d_k - w_k. The real sector k is the cell trimmed by `clr/2` on every
    plane, so a point belongs to a piece only when its margin >= clr/2 (points in the
    parting gap touch no piece).
    """
    cells = np.argmax(f, axis=1)
    fk = f[np.arange(len(cells)), cells]
    nr = nn[cells]
    marg = np.where(np.isinf(nr), np.inf, (fk[:, None] - f) / np.where(np.isinf(nr), 1.0, nr))
    return cells, marg.min(axis=1) if f.shape[1] > 1 else np.full(len(cells), np.inf)


def cell_index(points: np.ndarray, D: np.ndarray, w: np.ndarray, ref: Optional[np.ndarray] = None) -> np.ndarray:
    """argmax_k ((p - ref).d_k - w_k) for each point."""
    P = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    if ref is not None:
        P = P - np.asarray(ref, dtype=np.float64).reshape(1, 3)
    return np.argmax(P @ D.T - np.asarray(w, dtype=np.float64)[None, :], axis=1)


def _offset_cost(
    cells: np.ndarray,
    dots: np.ndarray,
    areas: np.ndarray,
    labels: np.ndarray,
    s: float,
    s_uc: float,
    undercut: Optional[np.ndarray] = None,
) -> float:
    d = dots[np.arange(len(cells)), cells]
    if undercut is None:
        undercut = d < -s_uc
    low = (d < s) & ~undercut
    mism = (labels >= 0) & (cells != labels)
    return float(30.0 * areas[undercut].sum() + 10.0 * areas[low].sum() + 1.0 * areas[mism].sum())


def fit_cell_offsets(
    centers: np.ndarray,
    normals: np.ndarray,
    areas: np.ndarray,
    D: np.ndarray,
    labels: np.ndarray,
    draft_deg: float,
    ref: np.ndarray,
    sweeps: int = 3,
    clearance_mm: float = 0.0,
    rim: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Coordinate search of the cell offsets `w_k` minimising draft violations (spec §3.3).

    Undercuts are counted only for samples inside a real piece (margin >= clr/2 - tol):
    the strip of the cast surface in the parting gap is not touched by any sector.
    Rim samples (`rim`) only flag undercuts; they carry no weight in the draft/label cost,
    so a star-shaped cast keeps w = 0.
    """
    C = np.asarray(centers, dtype=np.float64) - np.asarray(ref, dtype=np.float64).reshape(1, 3)
    N = np.asarray(normals, dtype=np.float64)
    A = np.asarray(areas, dtype=np.float64)
    K = len(D)
    s = math.sin(math.radians(max(0.0, draft_deg)))
    s_uc = math.sin(math.radians(UNDERCUT_TOL_DEG))
    proj = C @ D.T
    dots = N @ D.T
    diag = float(np.linalg.norm(C.max(axis=0) - C.min(axis=0))) if len(C) else 1.0
    w = np.zeros(K)

    nnD = _pair_norms(D)
    m_in = 0.5 * float(clearance_mm) - MARGIN_TOL_MM

    rows = np.arange(len(C))
    A_cost = A if rim is None else np.where(np.asarray(rim, dtype=bool), 0.0, A)

    def cost_of(wv: np.ndarray) -> Tuple[float, float]:
        f = proj - wv[None, :]
        cells = np.argmax(f, axis=1)
        d = dots[rows, cells]
        uc = d < -s_uc
        if np.any(uc):  # margins only where the normal is against the cell (few samples)
            iu = np.nonzero(uc)[0]
            _c, marg = cell_and_margin(f[iu], nnD)
            uc[iu] = marg >= m_in
        return float(A[uc].sum()), _offset_cost(cells, dots, A_cost, labels, s, s_uc, uc)

    eps = 1e-4 * float(A_cost.sum())  # ignore numerically tiny gains (keeps w=0 for star-shaped casts)

    def search(w0: np.ndarray) -> Tuple[float, float, np.ndarray]:
        w = w0.copy()
        best_uc, best = cost_of(w)
        for frac in (0.6, 0.3, 0.15)[: max(1, sweeps)]:
            span = frac * diag
            for k in range(K):
                grid = w[k] + np.linspace(-span, span, 41)
                for v in grid:
                    trial = w.copy()
                    trial[k] = v
                    uc, c = cost_of(trial)
                    # any reduction of the undercut area wins (rim samples carry tiny weights);
                    # otherwise only a clear gain of the draft/label cost moves w
                    if uc < best_uc - 1e-12 or (uc <= best_uc + 1e-12 and c < best - eps):
                        best_uc, best, w = uc, c, trial
        return best_uc, best, w

    best_uc, best, w = search(np.zeros(K))
    if best_uc > 0.0:
        # second start: w_k = mean support p.d_k of the samples labelled k (a cell sits
        # where its faces are); the w=0 start can stall when the surface next to a core
        # plug is masked out (torus with plug, K=5)
        lab = np.asarray(labels).reshape(-1)
        w1 = np.zeros(K)
        for k in range(K):
            sel = lab == k
            if np.any(sel):
                w1[k] = float(np.average(proj[sel, k], weights=A[sel]))
        w1 -= w1.mean()
        uc1, c1, w1 = search(w1)
        if uc1 < best_uc - 1e-12 or (uc1 <= best_uc + 1e-12 and c1 < best - eps):
            best_uc, best, w = uc1, c1, w1
    return w - w.mean()


def _barycentric_grid(m: int) -> Tuple[np.ndarray, np.ndarray]:
    """Barycentric (u, v) of the centroids of the m*m congruent sub-triangles of a triangle."""
    us: List[float] = []
    vs: List[float] = []
    for i in range(m):
        for j in range(m - i):
            us.append((i + 1.0 / 3.0) / m)
            vs.append((j + 1.0 / 3.0) / m)
            if i + j <= m - 2:
                us.append((i + 2.0 / 3.0) / m)
                vs.append((j + 2.0 / 3.0) / m)
    return np.asarray(us), np.asarray(vs)


def surface_samples(
    part_tm: trimesh.Trimesh,
    budget: int = 20000,
    seed: int = 0,
    max_split: int = 128,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Area-stratified analysis samples of the cast surface (B1 fix).

    A coarse CAD/primitive triangle spans several max-affine cells; its centre alone does
    not see the part of the face that lands in a wrong cell. Every face is split into m*m
    congruent sub-triangles (m ~ sqrt(area / target)) and each sub-centre becomes a sample
    with the face normal and the sub-area as weight. Very fine meshes are subsampled
    (probability ~ area, equal weights: unbiased area estimate). Deterministic for a seed.
    """
    V = np.asarray(part_tm.vertices, dtype=np.float64)
    F = np.asarray(part_tm.faces, dtype=np.int64)
    if len(F) == 0:
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0), np.zeros(0, dtype=bool)
    tri = V[F]
    nrm = np.asarray(part_tm.face_normals, dtype=np.float64)
    area = np.asarray(part_tm.area_faces, dtype=np.float64)
    tot = max(1e-12, float(area.sum()))
    budget = max(500, int(budget))
    a_t = tot / budget
    m = np.clip(np.ceil(np.sqrt(area / a_t)), 1, max_split).astype(np.int64)
    Cs: List[np.ndarray] = []
    Ns: List[np.ndarray] = []
    As: List[np.ndarray] = []
    for mv in np.unique(m):
        sel = np.nonzero(m == mv)[0]
        u, v = _barycentric_grid(int(mv))
        t = tri[sel]
        pts = (
            t[:, 0][:, None, :] * (1.0 - u - v)[None, :, None]
            + t[:, 1][:, None, :] * u[None, :, None]
            + t[:, 2][:, None, :] * v[None, :, None]
        )
        Cs.append(pts.reshape(-1, 3))
        Ns.append(np.repeat(nrm[sel], len(u), axis=0))
        As.append(np.repeat(area[sel] / float(mv * mv), len(u)))
    C, N, A = np.vstack(Cs), np.vstack(Ns), np.concatenate(As)
    if len(A) > int(1.25 * budget):
        rng = np.random.default_rng(int(seed))
        idx = np.sort(rng.choice(len(A), budget, replace=False, p=A / A.sum()))
        C, N = C[idx], N[idx]
        A = np.full(len(idx), tot / len(idx))
    # Boundary samples of coarse faces: cells are convex, so a wrong cell that clips a face
    # almost always clips its rim (corner or edge). Congruent sub-triangles keep the aspect
    # ratio of slivers (cylinder sides: 300 x 9 mm), so the rim is sampled explicitly: points
    # along every edge longer than the sample spacing (and the corners), inset 0.01 mm into
    # the face, with a small weight (they only flag cells, the area estimate stays the grid).
    h = math.sqrt(4.0 * a_t / math.sqrt(3.0))
    rim = np.zeros(len(A), dtype=bool)
    coarse = np.nonzero(m > 1)[0]
    if len(coarse):
        t = tri[coarse]
        ctr = t.mean(axis=1)
        Eb: List[np.ndarray] = []
        En: List[np.ndarray] = []
        for e0, e1 in ((0, 1), (1, 2), (2, 0)):
            a0, a1 = t[:, e0], t[:, e1]
            L = np.linalg.norm(a1 - a0, axis=1)
            ne = np.clip(np.ceil(L / h), 1, 4 * max_split).astype(np.int64)
            for nv in np.unique(ne):
                sel = np.nonzero(ne == nv)[0]
                s = np.arange(int(nv), dtype=np.float64) / float(nv)  # includes the corner e0
                pts = a0[sel][:, None, :] + (a1[sel] - a0[sel])[:, None, :] * s[None, :, None]
                to_c = ctr[sel][:, None, :] - pts
                dist = np.linalg.norm(to_c, axis=2, keepdims=True)
                pts = pts + to_c * (np.minimum(0.01, 0.5 * dist) / np.maximum(dist, 1e-12))
                Eb.append(pts.reshape(-1, 3))
                En.append(np.repeat(nrm[coarse][sel], len(s), axis=0))
        if Eb:
            Cb, Nb = np.vstack(Eb), np.vstack(En)
            if len(Cb) > 2 * budget:
                rng = np.random.default_rng(int(seed) + 1)
                idx = np.sort(rng.choice(len(Cb), 2 * budget, replace=False))
                Cb, Nb = Cb[idx], Nb[idx]
            C = np.vstack([C, Cb])
            N = np.vstack([N, Nb])
            A = np.concatenate([A, np.full(len(Cb), 0.05 * a_t)])
            rim = np.concatenate([rim, np.ones(len(Cb), dtype=bool)])
    return C, N, A, rim


def _unique_normals(N: np.ndarray, A: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Merge samples with identical normals (coarse meshes): direction choice is per normal."""
    key = np.round(N, 9)
    uq, inv = np.unique(key, axis=0, return_inverse=True)
    inv = np.asarray(inv).reshape(-1)
    if len(uq) > 0.5 * len(N):
        # fine mesh: merging saves little, and the minimax is order-sensitive at the 0.01 deg
        # level -> keep the original face order (same directions as before B1)
        return np.asarray(N, dtype=np.float64), np.asarray(A, dtype=np.float64), np.arange(len(N))
    w = np.bincount(inv, weights=A, minlength=len(uq))
    nu = uq / np.maximum(np.linalg.norm(uq, axis=1, keepdims=True), 1e-300)
    return nu, w, inv


def _clip_polygon(poly: np.ndarray, vals: np.ndarray) -> np.ndarray:
    """Keep the part of a planar polygon where the linear function `vals` >= 0."""
    out: List[np.ndarray] = []
    n = len(poly)
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        a, b = float(vals[i]), float(vals[(i + 1) % n])
        if a >= 0.0:
            out.append(p)
        if (a >= 0.0) != (b >= 0.0):
            t = a / (a - b)
            out.append(p + t * (q - p))
    return np.asarray(out) if out else np.zeros((0, 3))


def exact_undercut_area(
    tri: np.ndarray,
    normals: np.ndarray,
    D: np.ndarray,
    w: np.ndarray,
    draft_tol_deg: float = UNDERCUT_TOL_DEG,
    clearance_mm: float = 0.0,
) -> float:
    """Exact area of cast triangles that land in a piece pulled against their normal.

    For every (triangle, cell k) with n.d_k < -sin(tol), the triangle is clipped by the K-1
    half-planes of the real sector k (cell trimmed by clr/2). A vectorised vertex test
    pre-filters the pairs (a triangle can meet the trimmed cell only if, for every j, some
    vertex is on the k side of the plane kj), so only boundary triangles are clipped.
    Sample estimates miss the thin wedges where a cell plane crosses a coarse face next to
    its edge (B1: box 120x80x60, 0.3 mm² at 45 deg); this does not.
    """
    T = np.asarray(tri, dtype=np.float64).reshape(-1, 3, 3)
    if len(T) == 0:
        return 0.0
    D = np.asarray(D, dtype=np.float64)
    w = np.asarray(w, dtype=np.float64)
    K = len(D)
    nn = _pair_norms(D)
    s_uc = math.sin(math.radians(draft_tol_deg))
    m_in = 0.5 * float(clearance_mm)
    f = T @ D.T - w[None, None, :]  # (F, 3, K)
    dots = np.asarray(normals, dtype=np.float64) @ D.T
    total = 0.0
    for k in range(K):
        bad = dots[:, k] < -s_uc
        if not np.any(bad):
            continue
        idx = np.nonzero(bad)[0]
        g = (f[idx, :, k : k + 1] - f[idx]) / np.where(np.isinf(nn[k]), 1.0, nn[k])[None, None, :] - m_in
        g[:, :, k] = np.inf
        cand = idx[np.all(g.max(axis=1) >= 0.0, axis=1)]
        for i in cand:
            poly = T[i]
            for j in range(K):
                if j == k or not np.isfinite(nn[k, j]):
                    continue
                vals = (poly @ (D[k] - D[j]) - (w[k] - w[j])) / nn[k, j] - m_in
                poly = _clip_polygon(poly, vals)
                if len(poly) < 3:
                    break
            if len(poly) >= 3:
                cr = np.cross(poly, np.roll(poly, -1, axis=0)).sum(axis=0)
                total += 0.5 * float(np.linalg.norm(cr))
    return total


def approx_face_report(
    centers: np.ndarray,
    normals: np.ndarray,
    areas: np.ndarray,
    D: np.ndarray,
    w: np.ndarray,
    ref: np.ndarray,
    draft_deg: float,
    mask: Optional[np.ndarray] = None,
    clearance_mm: float = 0.0,
) -> Dict[str, float]:
    """Sample estimate of undercut / zero-draft area for a given cell layout.

    Samples in the parting gap (margin < clr/2 - tol) belong to no piece and are skipped.
    """
    N = np.asarray(normals, dtype=np.float64)
    A = np.asarray(areas, dtype=np.float64)
    if mask is not None:
        N, A, centers = N[mask], A[mask], np.asarray(centers)[mask]
    if len(A) == 0:
        return {"undercut_frac": 0.0, "low_draft_frac": 0.0, "min_draft_deg": 90.0}
    P = np.asarray(centers, dtype=np.float64) - np.asarray(ref, dtype=np.float64).reshape(1, 3)
    cells, marg = cell_and_margin(P @ D.T - np.asarray(w, dtype=np.float64)[None, :], _pair_norms(D))
    inside = marg >= 0.5 * float(clearance_mm) - MARGIN_TOL_MM
    d = np.einsum("ij,ij->i", N, D[cells])
    tot = max(1e-12, float(A.sum()))
    s = math.sin(math.radians(draft_deg))
    s_uc = math.sin(math.radians(UNDERCUT_TOL_DEG))
    di = d[inside] if np.any(inside) else d
    return {
        "undercut_frac": float(A[(d < -s_uc) & inside].sum()) / tot,
        "low_draft_frac": float(A[(d < s) & inside].sum()) / tot,
        "min_draft_deg": float(np.degrees(np.arcsin(np.clip(di.min(), -1.0, 1.0)))),
    }


# ---------------------------------------------------------------------------
# Keystone collar physics (spec §2)
# ---------------------------------------------------------------------------


# FDM materials the modular mold is printed from (advice for THERMAL)
FDM_MOLD_MATERIALS: Tuple[str, ...] = ("pla", "petg", "asa", "pa_cf")
_MAT_LABEL = {"pla": "PLA", "petg": "PETG", "asa": "ASA", "pa_cf": "PA-CF"}


def _thermal_advice(print_material: str, exotherm_c: float) -> Dict[str, Any]:
    """P5: advice for THERMAL that names only materials that really withstand the exotherm.

    Same rule as the repo (`exotherm <= HDT + 5`). Never suggests the current material;
    when no FDM material fits, falls back to process advice (layers, cooling, slower fill).
    """
    cur = str(print_material).lower()
    ok = [m for m in FDM_MOLD_MATERIALS if m != cur and float(SHELL_HDT_C.get(m, 0.0)) + 5.0 >= float(exotherm_c)]
    process_en = "pour in thin layers (small portions) with breaks for cooling, cool the mould, or use a filling with a lower exotherm"
    process = "zalewaj cienkimi warstwami (małymi porcjami) z przerwami na ostygnięcie, chłodź formę albo użyj zalewu o niższej egzotermii"
    if ok:
        names = "/".join(_MAT_LABEL.get(m, m.upper()) for m in ok)
        text = f"drukuj formę z {names} (HDT ≥ egzotermia − 5 °C) albo {process}."
        text_en = f"print the mould in {names} (HDT ≥ exotherm − 5 °C) or {process_en}."
    else:
        text = f"żaden filament FDM nie wytrzyma tej temperatury — {process}."
        text_en = f"no FDM filament stands this temperature: {process_en}."
    return {"suggest_materials": ok, "text": text, "text_en": text_en}


def _fill_family(fill_id: str) -> str:
    f = get_fill_material(fill_id)
    fam = str(getattr(f, "family", "")).lower()
    fid = str(fill_id).lower()
    if float(getattr(f, "expansion_pressure_kpa", 0.0)) > 0.0 or "foam" in fam or "foam" in fid:
        return "foam"
    if float(getattr(f, "vibration_factor", 1.0)) > 1.05 or "concrete" in fam or "cement" in fam:
        return "concrete"
    return "resin"


def collar_design(
    part_height_mm: float,
    inner_radius_mm: float,
    fill_material: str,
    reinforcement: str,
    reinforcement_pct: float,
    print_material: str,
    sector_wall_mm: float,
    n_sectors: int,
    taper_deg: float = 6.0,
    mu: float = 0.30,
    drum_height_mm: Optional[float] = None,
    funnel_head_mm: float = 30.0,
    max_bands: int = 6,
) -> Dict[str, Any]:
    """Pure physics of the keystone collar (hoop tension, band sizing, spacing, wedge).

    p(z) = rho g f_v z + p_exp ; F_burst = D * int p dz ; N_total = F_burst / 2 (both
    sections of the ring). Band spacing from sector deflection between bands
    (plate strip, triangular load: delta = 0.00652 q L^4 / (E I)), not from strength.
    """
    from biotopo.materials import get_material

    fill = get_fill_material(fill_material)
    comp = compute_composite_fill_properties(fill_material, reinforcement, reinforcement_pct)
    rho = float(comp["density_kg_m3"])
    fv = float(getattr(fill, "vibration_factor", 1.0))
    p_exp_kpa = float(getattr(fill, "expansion_pressure_kpa", 0.0))
    h = max(1.0, float(part_height_mm))
    r = max(1.0, float(inner_radius_mm))
    D = 2.0 * r
    H = float(drum_height_mm) if drum_height_mm else h + 2.0 * float(sector_wall_mm)

    hydro_kpa = rho * G * fv * (h / 1000.0) / 1000.0
    p_max_kpa = hydro_kpa + p_exp_kpa
    p_max_mpa = p_max_kpa / 1000.0
    # F_burst [N] = D [mm] * int p dz [MPa*mm]
    F_burst = D * (0.5 * hydro_kpa / 1000.0 * h + p_exp_kpa / 1000.0 * h)
    N_total = 0.5 * F_burst

    mat = get_material(print_material)
    E = float(getattr(mat, "E_mpa", 3000.0))
    sigma_all = BAND_ALLOW_MPA.get(
        str(print_material).lower(),
        max(8.0, 0.4 * float(getattr(mat, "yield_mpa", 40.0)) * float(getattr(mat, "z_strength_factor", 1.0))),
    )
    fam = _fill_family(fill_material)
    delta_allow = DEFLECTION_ALLOW_MM[fam]
    t = max(1.0, float(sector_wall_mm))
    # L_max = (delta E t^3 / (12 * 0.00652 * p))^(1/4)   (q/I = 12 p / t^3, width cancels)
    L_max = (delta_allow * E * t**3 / (12.0 * 0.00652 * max(1e-9, p_max_mpa))) ** 0.25
    n_needed = int(math.ceil(H / max(1e-6, L_max))) + 1
    n_bands = int(min(max_bands, max(2, n_needed)))
    spacing = H / max(1, n_bands - 1)
    deflection = 0.00652 * 12.0 * p_max_mpa * spacing**4 / (E * t**3)

    b = max(12.0, 0.08 * D)
    # band axial positions (fraction of height from the pour-free bottom = deepest head)
    if n_bands == 1:
        fracs = [0.5]
    else:
        fracs = [i / (n_bands - 1) for i in range(n_bands)]
    # tributary hoop force per band: slices of the pressure diagram to the nearest band
    zs = np.linspace(0.0, h, 400)  # z measured from the bottom of the cavity
    dz = h / 399.0
    p_z = (rho * G * fv * (h - zs) / 1e9) + p_exp_kpa / 1000.0  # MPa (head grows to the bottom)
    band_z = np.asarray(fracs) * h
    nearest = np.argmin(np.abs(zs[:, None] - band_z[None, :]), axis=1)
    N_band = np.array([0.5 * D * float(np.sum(p_z[nearest == i]) * dz) for i in range(n_bands)])
    bands = []
    for i in range(n_bands):
        t_c = max(3.0, float(N_band[i]) / (sigma_all * b))
        bands.append(
            {
                "index": i,
                "axial_frac": round(float(fracs[i]), 4),
                "b_mm": round(b, 2),
                "t_mm": round(t_c, 2),
                "hoop_tension_n": round(float(N_band[i]), 2),
                "sigma_mpa": round(float(N_band[i]) / (b * t_c), 3),
            }
        )
    sigma_max = max(bb["sigma_mpa"] for bb in bands) if bands else 0.0
    phi = math.atan(mu)
    psi = math.radians(taper_deg)
    lid_area = math.pi * r * r
    uplift = (rho * G * fv * funnel_head_mm / 1e9 + p_exp_kpa / 1000.0) * lid_area
    hdt = float(SHELL_HDT_C.get(str(print_material).lower(), 65.0))
    thermal_ok = float(getattr(fill, "exotherm_c", 20.0)) <= hdt + 5.0
    return {
        "fill_family": fam,
        "density_kg_m3": rho,
        "vibration_factor": fv,
        "head_mm": round(h, 2),
        "p_max_kpa": round(p_max_kpa, 4),
        "hydro_kpa": round(hydro_kpa, 4),
        "expansion_pressure_kpa": p_exp_kpa,
        "F_burst_n": round(F_burst, 3),
        "N_total_n": round(N_total, 3),
        "sigma_allow_mpa": sigma_all,
        "sigma_mpa": sigma_max,
        "E_mpa": E,
        "L_max_mm": round(L_max, 2),
        "n_bands_needed": n_needed,
        "n_bands": n_bands,
        "band_spacing_mm": round(spacing, 2),
        "deflection_mm": round(deflection, 5),
        "deflection_allow_mm": delta_allow,
        "deflection_ok": bool(deflection <= delta_allow * 1.0001),
        "bands": bands,
        "taper_deg": float(taper_deg),
        "self_locking_limit_deg": round(math.degrees(phi), 3),
        "self_locking": bool(psi <= phi),
        "insert_factor": round(math.tan(phi + psi), 4),
        "remove_factor": round(math.tan(phi - psi), 4),
        "uplift_n": round(uplift, 2),
        "shell_hdt_c": hdt,
        "exotherm_c": float(getattr(fill, "exotherm_c", 20.0)),
        "thermal_ok": bool(thermal_ok),
        "n_sectors": int(n_sectors),
        "sector_wall_mm": t,
        "inner_radius_mm": r,
        "drum_height_mm": H,
    }


def collar_fit_report(design: Dict[str, Any], geo: Dict[str, Any]) -> Dict[str, Any]:
    """Collar numbers for the bands actually placed on the drum (P4).

    `_layout_collar` may drop bands and narrow them to fit a short drum; spacing,
    sector deflection, per-band hoop force and band stress are recomputed here from the
    real band centres, widths and ring thicknesses (the pressure column ends at the top
    of the drum, like in `collar_design`).
    """
    bands_in = list(geo.get("bands") or [])
    n = len(bands_in)
    H = float(geo.get("height_mm", design.get("drum_height_mm", 0.0)))
    h = float(design["head_mm"])
    t = float(design.get("sector_wall_mm", 4.0))
    E = float(design["E_mpa"])
    p_max_mpa = float(design["p_max_kpa"]) / 1000.0
    if n == 0:
        return {"n_bands": 0, "bands": [], "band_spacing_mm": 0.0, "deflection_mm": 0.0, "deflection_ok": False, "sigma_mpa": 0.0, "stress_ok": False}
    centers = np.array([float(b["axial_mm"]) + 0.5 * float(b["b_mm"]) for b in bands_in])
    if n >= 2:
        spacing = float(np.max(np.diff(np.sort(centers))))
    else:  # one band: the sector spans to both drum ends (mirror of the longer overhang)
        spacing = 2.0 * max(float(centers[0]), H - float(centers[0]))
    deflection = 0.00652 * 12.0 * p_max_mpa * spacing**4 / (E * t**3)
    allow = float(design["deflection_allow_mm"])
    # tributary hoop force of each placed band (pressure column of height h below the top)
    D = 2.0 * float(design.get("inner_radius_mm", 0.0))
    rho, fv = float(design["density_kg_m3"]), float(design["vibration_factor"])
    p_exp = float(design["expansion_pressure_kpa"]) / 1000.0
    zs = np.linspace(0.0, h, 400)
    dz = h / 399.0
    p_z = rho * G * fv * (h - zs) / 1e9 + p_exp
    band_zs = centers - (H - h)
    nearest = np.argmin(np.abs(zs[:, None] - band_zs[None, :]), axis=1)
    bands: List[Dict[str, Any]] = []
    for i, b in enumerate(bands_in):
        N_i = 0.5 * D * float(np.sum(p_z[nearest == i]) * dz)
        bt = max(1e-6, float(b["b_mm"]) * float(b["t_mm"]))
        nb = dict(b)
        nb["hoop_tension_n"] = round(N_i, 2)
        nb["sigma_mpa"] = round(N_i / bt, 3)
        bands.append(nb)
    sigma = max(bb["sigma_mpa"] for bb in bands)
    return {
        "n_bands": n,
        "bands": bands,
        "band_spacing_mm": round(spacing, 2),
        "deflection_mm": round(deflection, 5),
        "deflection_allow_mm": allow,
        "deflection_ok": bool(deflection <= allow * 1.0001),
        "sigma_mpa": sigma,
        "stress_ok": bool(sigma <= float(design["sigma_allow_mpa"]) * 1.0001),
    }


# ---------------------------------------------------------------------------
# Plan data structures
# ---------------------------------------------------------------------------


@dataclass
class MoldPiece:
    piece_id: str
    role: str
    stl_filename: str
    manifold: Optional[mf.Manifold]
    pull_vector: Optional[np.ndarray]
    pull_distance_mm: float = 0.0
    demold_step: Optional[int] = None
    min_draft_deg: Optional[float] = None
    max_undercut_deg: float = 0.0
    undercut_area_mm2: float = 0.0
    collision_mm3: float = 0.0
    contact_area_mm2: float = 0.0
    volume_mm3: float = 0.0
    fits_bed: bool = True
    demoldable: bool = True
    watertight: bool = True
    cell: Optional[int] = None  # index of the max-affine cell (sectors)
    parent: Optional[int] = None  # index of the parent cell piece after bed split
    locks: int = 0
    tongues: int = 0
    # local-frame manifold used internally (frame: pour axis = +z, cast centroid = origin)
    local: Optional[mf.Manifold] = None
    local_pull: Optional[np.ndarray] = None


@dataclass
class ModularMoldPlan:
    pieces: List[MoldPiece]
    directions: np.ndarray
    offsets: np.ndarray
    center: np.ndarray
    axis: np.ndarray
    rotation: np.ndarray
    collar: Dict[str, Any]
    hydrostatics: Dict[str, Any]
    warnings: List[Dict[str, Any]]
    body_volume_mm3: float
    part_volume_mm3: float
    draft_deg: float
    wall_mm: float
    clearance_mm: float
    drum: Dict[str, float]
    ports: Dict[str, Any]
    part_manifold: Optional[mf.Manifold] = None
    analysis: Dict[str, Any] = field(default_factory=dict)

    @property
    def mold_pieces(self) -> List[MoldPiece]:
        return [p for p in self.pieces if p.role != ROLE_REFERENCE]


def _warn(warnings: List[Dict[str, Any]], code: str, message_pl: str, message_en: str, piece_id: Optional[str] = None, **extra: Any) -> None:
    w: Dict[str, Any] = {"code": code, "message_pl": message_pl, "message_en": message_en}
    if piece_id is not None:
        w["piece_id"] = piece_id
    w.update(extra)
    warnings.append(w)


def _weld_for_stl(tm: trimesh.Trimesh) -> trimesh.Trimesh:
    """Merge vertices that coincide in STL (float32) and drop the triangles that collapse with them.

    A manifold may contain zero-length edges: closed in memory, but reported as open once an STL reader merges the
    points. The solid does not change. Returns the input when welding does not give a closed body of the same volume.
    """
    out = trimesh.Trimesh(np.asarray(tm.vertices, dtype=np.float32).astype(np.float64), tm.faces, process=False)
    out.merge_vertices()
    f = out.faces
    keep = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])
    if not keep.all():
        out = trimesh.Trimesh(out.vertices, f[keep], process=False)
    v0 = float(tm.volume)
    return out if out.is_watertight and abs(float(out.volume) - v0) <= 1e-6 * max(1.0, abs(v0)) else tm


def _watertight(man: Optional[mf.Manifold]) -> bool:
    """Export check of spec §3.4: the STL mesh of the piece is closed and has volume."""
    if man is None or man.is_empty():
        return False
    try:
        return bool(manifold_to_trimesh(man).is_watertight and float(man.volume()) > 0.0)
    except Exception:
        return False


def _axis_angle_matrix(axis: np.ndarray, ang: float) -> np.ndarray:
    a = _unit(axis)
    K_ = np.array([[0.0, -a[2], a[1]], [a[2], 0.0, -a[0]], [-a[1], a[0], 0.0]])
    return np.eye(3) + math.sin(ang) * K_ + (1.0 - math.cos(ang)) * (K_ @ K_)


def _ok(man: Optional[mf.Manifold]) -> bool:
    return man is not None and man.status() == mf.Error.NoError and not man.is_empty()


def _mesh_arrays(man: mf.Manifold) -> Tuple[np.ndarray, np.ndarray, Any]:
    mesh = man.to_mesh()
    V = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    T = np.asarray(mesh.tri_verts, dtype=np.int64)
    return V, T, mesh


def _contact_triangles(man: mf.Manifold, cast_id: int) -> Tuple[np.ndarray, np.ndarray]:
    """Unit normals (pointing out of the piece) and areas of piece triangles lying on the cast."""
    V, T, mesh = _mesh_arrays(man)
    if len(T) == 0:
        return np.zeros((0, 3)), np.zeros(0)
    run_index = np.asarray(mesh.run_index, dtype=np.int64)
    run_ids = np.asarray(mesh.run_original_id, dtype=np.int64)
    sel = np.zeros(len(T), dtype=bool)
    for r, oid in enumerate(run_ids):
        if int(oid) == int(cast_id):
            sel[run_index[r] // 3 : run_index[r + 1] // 3] = True
    if not np.any(sel):
        return np.zeros((0, 3)), np.zeros(0)
    tri = V[T[sel]]
    cr = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ar = 0.5 * np.linalg.norm(cr, axis=1)
    nrm = cr / np.maximum(2.0 * ar[:, None], 1e-300)
    return nrm, ar


def validate_piece(
    piece: mf.Manifold,
    pull: np.ndarray,
    cast: mf.Manifold,
    cast_id: int,
    pull_distance_mm: float,
    draft_deg: float,
) -> Dict[str, Any]:
    """Draft / undercut on the real contact faces + sweep collision against the cast (spec §3.5)."""
    d = _unit(pull)
    n_piece, ar = _contact_triangles(piece, cast_id)
    contact = float(ar.sum())
    out: Dict[str, Any] = {
        "contact_area_mm2": contact,
        "min_draft_deg": None,
        "max_undercut_deg": 0.0,
        "undercut_area_mm2": 0.0,
        "low_draft_area_mm2": 0.0,
    }
    if contact > 0.0:
        keep = ar > 1e-6 * contact
        n_cast = -n_piece[keep]
        proj = n_cast @ d
        mn = float(np.clip(proj.min(), -1.0, 1.0))
        md = float(np.degrees(np.arcsin(mn)))
        out["min_draft_deg"] = md
        out["max_undercut_deg"] = max(0.0, -md)
        s_uc = math.sin(math.radians(UNDERCUT_TOL_DEG))
        out["undercut_area_mm2"] = float(ar[keep][proj < -s_uc].sum())
        out["low_draft_area_mm2"] = float(ar[keep][proj < math.sin(math.radians(draft_deg))].sum())
    # continuous sweep (review 2 / 1): volume of (piece swept over [0, pull_distance]) ∩ cast,
    # not 5 sampled positions - a 0.8 mm plate on the path cannot be stepped over
    coll = swept_intersection_volume(piece, d, max(0.5, float(pull_distance_mm)), cast)
    out["collision_mm3"] = coll
    return out


SWEEP_FORWARD_EPS = 1e-6  # triangles with n·d below this (relative) sweep a flat, zero-volume prism


def swept_solid(man: mf.Manifold, d: np.ndarray, dist: float) -> mf.Manifold:
    """Exact solid swept by `man` translated by s*d, s in [0, dist] (continuous, not sampled).

    S = M ∪ ⋃ prism(t) over the triangles t facing forward (n·d > 0), prism(t) = hull(t, t + d*dist):
    every point y + s d leaves M through a forward-facing triangle, and the prism of that triangle
    covers it. No skin: faces parallel to `d` and faces moving away add no volume.
    """
    d = _unit(d)
    V, T, _m = _mesh_arrays(man)
    if len(T) == 0:
        return man
    tri = V[T]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    nn = np.linalg.norm(n, axis=1)
    fwd = (n @ d) > SWEEP_FORWARD_EPS * np.maximum(nn, 1e-300)
    D = d * float(dist)
    parts: List[mf.Manifold] = [man]
    for t in tri[fwd]:
        try:
            h = mf.Manifold.hull_points(np.vstack([t, t + D]))
        except Exception:
            continue
        if _ok(h):
            parts.append(h)
    if len(parts) == 1:
        return man
    return mf.Manifold.batch_boolean(parts, mf.OpType.Add)


def swept_intersection_volume(man: mf.Manifold, d: np.ndarray, dist: float, other: mf.Manifold, sweep: Optional[mf.Manifold] = None) -> float:
    """Volume of (`man` swept along d over [0, dist]) ∩ `other` (0.0 when the boolean fails)."""
    try:
        sw = sweep if sweep is not None else swept_solid(man, d, dist)
        return float((sw ^ other).volume())
    except Exception:
        return 0.0


def pairwise_sweep_collisions(pieces: Sequence["MoldPiece"], margin_mm: float = 0.5) -> Dict[str, Dict[str, Any]]:
    """Sweep every piece along its pull vector against all pieces removed LATER (B2).

    `pieces` must be in demolding order. For each piece i: vol(swept(p_i, [0, pull_distance]) ∩ p_j),
    j > i, with a bbox filter on the swept box. The sweep is the exact swept solid
    (`swept_solid`, review 2 / 1), so a thin plate on the path cannot be skipped. Covers what the
    cell theorem does not: plug-plug order, collar vs sectors, pins/tongues vs pieces still
    standing. Local frame (`local`, `local_pull`).
    """
    boxes = [p.local.bounding_box() if p.local is not None else None for p in pieces]
    out: Dict[str, Dict[str, Any]] = {}
    for i, p in enumerate(pieces):
        res = {"collision_mm3": 0.0, "blocked_by": []}
        out[p.piece_id] = res
        if p.local is None or p.local_pull is None or boxes[i] is None:
            continue
        d = _unit(p.local_pull)
        dist = max(0.5, float(p.pull_distance_mm))
        b0 = np.asarray(boxes[i], dtype=np.float64)
        lo = np.minimum(b0[:3], b0[:3] + d * dist) - margin_mm
        hi = np.maximum(b0[3:], b0[3:] + d * dist) + margin_mm
        sweep: Optional[mf.Manifold] = None
        for j in range(i + 1, len(pieces)):
            q = pieces[j]
            if q.local is None or boxes[j] is None:
                continue
            bq = np.asarray(boxes[j], dtype=np.float64)
            if np.any(bq[:3] > hi) or np.any(bq[3:] < lo):
                continue
            if sweep is None:
                sweep = swept_solid(p.local, d, dist)
            worst = swept_intersection_volume(p.local, d, dist, q.local, sweep)
            if worst > SWEEP_COLLISION_TOL_MM3:
                res["blocked_by"].append(q.piece_id)
            res["collision_mm3"] = max(res["collision_mm3"], worst)
    return out


def _proj_extent(man: mf.Manifold, d: np.ndarray) -> Tuple[float, float]:
    V, _T, _m = _mesh_arrays(man)
    if len(V) == 0:
        return 0.0, 0.0
    p = V @ d
    return float(p.min()), float(p.max())


# ---------------------------------------------------------------------------
# Envelope (drum + collar seats) and collar solid
# ---------------------------------------------------------------------------


def _frustum(z0: float, h: float, r_bottom: float, r_top: float, segs: int) -> mf.Manifold:
    return mf.Manifold.cylinder(float(h), float(r_bottom), float(r_top), int(segs), center=False).translate([0.0, 0.0, float(z0)])


def _layout_collar(
    design: Dict[str, Any],
    R0: float,
    z0: float,
    z1: float,
    segs: int,
) -> Dict[str, Any]:
    """Place tapered seats on the drum and build the collar cage (local frame, axis +z)."""
    H = z1 - z0
    psi = math.radians(float(design["taper_deg"]))
    tp = math.tan(psi)
    n = int(design["n_bands"])
    b = float(design["bands"][0]["b_mm"]) if design["bands"] else 12.0
    # fit the bands into the drum height (seat = band + 3 mm of tightening travel)
    while n >= 1:
        b_fit = min(b, (H - 2.0 - 2.0 * (n - 1)) / n - 3.0)
        if b_fit >= 6.0 or n == 1:
            b = max(4.0, b_fit)
            break
        n -= 1
    seat_h = b + 3.0
    if n == 1:
        zb = [z0 + 0.5 * (H - seat_h)]
    else:
        zb = [z0 + 1.0 + i * (H - 2.0 - seat_h) / (n - 1) for i in range(n)]
    # radii: top seat smallest (collar slides off along +z), lower seats strictly wider
    R_top = [0.0] * n
    R_top[n - 1] = R0 + 1.0
    for i in range(n - 2, -1, -1):
        R_top[i] = R_top[i + 1] + seat_h * tp + 1.0
    R_bot = [R_top[i] + seat_h * tp for i in range(n)]
    t_req = []
    for i in range(n):
        src = design["bands"][min(i, len(design["bands"]) - 1)] if design["bands"] else {"t_mm": 3.0}
        t_req.append(float(src["t_mm"]))
    rod_t = 3.0
    R_out = max(max(R_bot[i] + t_req[i] for i in range(n)), R_bot[0] + 0.5 + rod_t)
    seats = []
    bands = []
    band_info = []
    for i in range(n):
        seats.append(_frustum(zb[i], seat_h, R_bot[i], R_top[i], segs))
        z_hi = zb[i] + seat_h - 1.0
        z_lo = z_hi - b
        # seat radius r_s(z) = R_top + (seat_top - z) tan psi ; hole slightly larger (0.05 mm)
        seat_top = zb[i] + seat_h

        def rs(z: float) -> float:
            return R_top[i] + (seat_top - z) * tp + 0.05

        ring = _frustum(z_lo, b, R_out, R_out, segs)
        hole = _frustum(z_lo - 0.5, b + 1.0, rs(z_lo - 0.5), rs(z_hi + 0.5), segs)
        bands.append(ring - hole)
        band_info.append(
            {
                "index": i,
                "axial_mm": round(z_lo - z0, 3),
                "b_mm": round(b, 3),
                "t_mm": round(R_out - (R_top[i] + seat_h * tp), 3),
                "t_required_mm": round(t_req[i], 3),
                "r_seat_mm": round(R_top[i], 3),
                "r_seat_bottom_mm": round(R_bot[i], 3),
                "hoop_tension_n": design["bands"][min(i, len(design["bands"]) - 1)]["hoop_tension_n"] if design["bands"] else 0.0,
            }
        )
    rods = []
    z_lo_all = zb[0] + 2.0
    z_hi_all = zb[-1] + seat_h - 1.0
    r_in = R_bot[0] + 0.5
    width = 8.0
    for ang in (45.0, 135.0, 225.0, 315.0):
        box = mf.Manifold.cube([R_out - r_in, width, z_hi_all - z_lo_all], center=False).translate(
            [r_in, -0.5 * width, z_lo_all]
        )
        rods.append(box.rotate([0.0, 0.0, ang]))
    cage = mf.Manifold.batch_boolean(bands + rods, mf.OpType.Add)
    return {
        "seats": seats,
        "cage": cage,
        "bands": band_info,
        "R_out_mm": R_out,
        "n_bands": n,
        "seat_h_mm": seat_h,
        "height_mm": H,
        "z_range": (z_lo_all, z_hi_all),
    }


# ---------------------------------------------------------------------------
# Ports (local frame, pour axis = +z)
# ---------------------------------------------------------------------------


def _auto_port_points(part_tm: trimesh.Trimesh, num_vents: int) -> Tuple[Optional[np.ndarray], List[np.ndarray]]:
    from scipy.ndimage import distance_transform_edt

    from biotopo.engine.formwork import _find_pour_and_vent_points

    ext = float(np.max(part_tm.extents))
    pitch = max(1.0, ext / 60.0)
    try:
        vox = part_tm.voxelized(pitch).fill()
    except Exception:
        return None, []
    mat = np.asarray(vox.matrix, dtype=bool)
    if not mat.any():
        return None, []
    T = np.asarray(vox.transform, dtype=np.float64)
    ii, jj, kk = np.meshgrid(
        np.arange(mat.shape[0]), np.arange(mat.shape[1]), np.arange(mat.shape[2]), indexing="ij"
    )
    X = T[0, 0] * ii + T[0, 3]
    Y = T[1, 1] * jj + T[1, 3]
    Z = T[2, 2] * kk + T[2, 3]
    depth = distance_transform_edt(mat) * pitch
    pour, vents = _find_pour_and_vent_points(mat, depth, X, Y, Z, "+z", int(num_vents))
    return (np.asarray(pour, dtype=np.float64) if pour is not None else None), [np.asarray(v, dtype=np.float64) for v in vents]


def _port_cutters(
    pour_pt: np.ndarray,
    vents: Sequence[np.ndarray],
    z_top: float,
    pour_r: float,
    vent_r: float,
    wall: float,
    funnel: bool,
) -> List[mf.Manifold]:
    cuts = []
    z_start = float(pour_pt[2]) - 4.0
    cuts.append(
        mf.Manifold.cylinder(z_top + 10.0 - z_start, pour_r, pour_r, 48).translate([float(pour_pt[0]), float(pour_pt[1]), z_start])
    )
    if funnel:
        cup_h = min(14.0, wall + 4.0)
        cuts.append(
            mf.Manifold.cylinder(cup_h, pour_r, pour_r * 1.65, 48).translate(
                [float(pour_pt[0]), float(pour_pt[1]), z_top - 0.75 * cup_h]
            )
        )
    for v in vents:
        zs = float(v[2]) - 3.0
        cuts.append(mf.Manifold.cylinder(z_top + 10.0 - zs, vent_r, vent_r, 24).translate([float(v[0]), float(v[1]), zs]))
    return cuts


# ---------------------------------------------------------------------------
# Core plugs (corrected: exact projected silhouette instead of raster)
# ---------------------------------------------------------------------------


def _polygon_signed_area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _inscribed_radius(cs: mf.CrossSection, r_hi: float) -> float:
    lo, hi = 0.0, max(0.1, r_hi)
    for _ in range(14):
        mid = 0.5 * (lo + hi)
        if cs.offset(-mid, mf.JoinType.Round).is_empty():
            hi = mid
        else:
            lo = mid
    return lo


def find_core_plug_prisms(
    part_local: mf.Manifold,
    axes: Sequence[np.ndarray],
    span_mm: float,
    min_diameter_mm: float,
    max_plugs: int,
) -> List[Dict[str, Any]]:
    """Prisms of through-holes of the cast along candidate axes (local frame).

    A through-hole along `d` is a hole in the exact silhouette (``Manifold.project``) of the
    cast seen along `d`; a blind pocket does not make a hole there, so it never gets a plug.
    The prism (hole polygon extruded along `d`) contains no cast material by construction.
    """
    out: List[Dict[str, Any]] = []
    cast_vol = max(1e-9, float(part_local.volume()))
    for ax in axes:
        a = _unit(ax)
        Rm = _rotation_to_z(a)
        to_ax = part_local.transform(_affine(Rm, np.zeros(3)))
        try:
            shadow = to_ax.project()
        except Exception:
            continue
        for poly in shadow.to_polygons():
            P = np.asarray(poly, dtype=np.float64)
            if len(P) < 3 or _polygon_signed_area(P) >= 0.0:
                continue  # outer contour (CCW); holes are CW
            hole = mf.CrossSection([P[::-1].copy()])
            if hole.is_empty():
                continue
            area = float(hole.area())
            r_in = _inscribed_radius(hole, math.sqrt(area / math.pi) + 1.0)
            if 2.0 * r_in < float(min_diameter_mm):
                continue
            prism = None
            for shrink in (0.0, 0.05, 0.25, 0.5, 1.0):
                cs = hole.offset(-shrink, mf.JoinType.Round) if shrink > 0 else hole
                if cs.is_empty():
                    break
                pr = mf.Manifold.extrude(cs, 4.0 * span_mm).translate([0.0, 0.0, -2.0 * span_mm])
                pr = pr.transform(_affine(Rm.T, np.zeros(3)))
                if float((pr ^ part_local).volume()) <= 1e-6 * cast_vol + 1e-3:
                    prism = (pr, cs)
                    break
            if prism is None:
                out.append({"axis": a, "manifold": None, "diameter_mm": 2.0 * r_in, "area_mm2": area, "skipped": True})
                continue
            out.append(
                {
                    "axis": a,
                    "manifold": prism[0],
                    "section": prism[1],
                    "rotation": Rm,
                    "diameter_mm": 2.0 * r_in,
                    "area_mm2": area,
                    "skipped": False,
                }
            )
    # largest first, mutually disjoint (later prism minus earlier ones)
    good = sorted([o for o in out if not o["skipped"]], key=lambda o: -o["area_mm2"])
    skipped = [o for o in out if o["skipped"]]
    kept: List[Dict[str, Any]] = []
    for o in good:
        if len(kept) >= int(max_plugs):
            o["skipped"] = True
            skipped.append(o)
            continue
        dup = False
        for k in kept:
            if abs(float(k["axis"] @ o["axis"])) > 0.999:
                inter = float((k["manifold"] ^ o["manifold"]).volume())
                if inter > 0.5 * float(o["manifold"].volume()):
                    dup = True
                    break
        if dup:
            continue
        for k in kept:
            o["manifold"] = o["manifold"] - k["manifold"]
        # a plug trimmed by the prisms of earlier plugs can leave only after them (B2):
        # `rank` is the mandatory removal order
        o["rank"] = len(kept)
        kept.append(o)
    return kept + skipped


# ---------------------------------------------------------------------------
# Planner
# ---------------------------------------------------------------------------


def _pressure_wall_mm(fill_material: str, reinforcement: str, reinforcement_pct: float, print_material: str, h_mm: float) -> float:
    from biotopo.materials import get_material

    fill = get_fill_material(fill_material)
    comp = compute_composite_fill_properties(fill_material, reinforcement, reinforcement_pct)
    peak = float(comp["density_kg_m3"]) * G * max(0.02, h_mm / 1000.0) * float(fill.vibration_factor) / 1000.0
    peak += float(fill.expansion_pressure_kpa)
    mat = get_material(print_material)
    try:
        allow = max(4.0, float(mat.allowable_mpa))
    except Exception:
        allow = 10.0
    return 1.2 + math.sqrt(max(0.0, peak) / allow) * 1.15


def _piece_fits_bed(man: mf.Manifold, bed: Optional[Tuple[float, float, float]]) -> Tuple[bool, np.ndarray]:
    V, _T, _m = _mesh_arrays(man)
    if bed is None or len(V) < 4:
        return True, np.zeros(3)
    try:
        to_origin, ext = trimesh.bounds.oriented_bounds(V)
        ext = np.asarray(ext, dtype=np.float64)
        axes = np.asarray(to_origin, dtype=np.float64)[:3, :3]
    except Exception:
        ext = V.max(axis=0) - V.min(axis=0)
        axes = np.eye(3)
    ok = bool(np.all(np.sort(ext) <= np.sort(np.asarray(bed, dtype=np.float64)) + 1e-6))
    longest = axes[int(np.argmax(ext))]
    return ok, longest


def _split_over_bed(
    man: mf.Manifold,
    d: np.ndarray,
    bed: Tuple[float, float, float],
    clr: float,
    budget: int,
) -> List[mf.Manifold]:
    """Recursively halve a piece with planes containing its pull vector until it fits the bed."""
    ok, longest = _piece_fits_bed(man, bed)
    if ok or budget <= 1:
        return [man]
    n = longest - (longest @ d) * d
    if float(np.linalg.norm(n)) < 1e-6:
        helper = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        n = np.cross(d, helper)
    n = _unit(n)
    V, _T, _m = _mesh_arrays(man)
    pr = V @ n
    mid = 0.5 * (float(pr.min()) + float(pr.max()))
    a = man.trim_by_plane(n.tolist(), mid + 0.5 * clr)
    b = man.trim_by_plane((-n).tolist(), -(mid - 0.5 * clr))
    parts = [p for p in (a, b) if _ok(p)]
    if len(parts) < 2:
        return [man]
    out: List[mf.Manifold] = []
    rem = budget
    for p in parts:
        sub = _split_over_bed(p, d, bed, clr, max(1, rem // 2))
        out.extend(sub)
    return out


def _cut_sectors(
    rest: mf.Manifold,
    D: np.ndarray,
    w: np.ndarray,
    clr: float,
    cast_id: int,
    min_keep: float,
) -> List["MoldPiece"]:
    """Cut `rest` into max-affine cells (gap `clr`), drop free chips, keep components."""
    out: List[MoldPiece] = []
    K = len(D)
    for k in range(K):
        cell = rest
        for j in range(K):
            if j == k:
                continue
            g = D[k] - D[j]
            nn = float(np.linalg.norm(g))
            if nn < 1e-9:
                continue
            m = g / nn
            cell = cell.trim_by_plane(m.tolist(), float((w[k] - w[j]) / nn + 0.5 * clr))
            if cell.is_empty():
                break
        if not _ok(cell):
            continue
        kept_comps = []
        for comp in cell.decompose():
            if not _ok(comp):
                continue
            vol = float(comp.volume())
            _n, ar = _contact_triangles(comp, cast_id)
            has_contact = float(ar.sum()) > 1e-6
            if not has_contact and vol < min_keep:
                continue  # free chip in the drum, not needed for tightness
            kept_comps.append((comp, vol))
        for comp, vol in kept_comps:
            pc = MoldPiece(piece_id="", role=ROLE_SECTOR, stl_filename="", manifold=None, pull_vector=None, local=comp, local_pull=D[k].copy(), cell=k)
            pc.parent = k
            if len(kept_comps) > 1:
                pc.__dict__["_split_component"] = True
                pc.__dict__["_small"] = vol < min_keep
            out.append(pc)
    return out


def _sector_order_key(d: np.ndarray, centroid: np.ndarray) -> Tuple[float, float, float]:
    az = math.atan2(float(d[1]), float(d[0]))
    return (-round(float(d[2]), 9), round(az, 9), float(centroid @ np.array([0.3, 0.5, 0.7])))


def plan_modular_mold(
    part_mesh: trimesh.Trimesh,
    *,
    pour_axis: Any = "+z",
    options: Optional[ModularMoldOptions] = None,
    fill_material: str = "epoxy_resin",
    reinforcement: str = "none",
    reinforcement_pct: float = 0.0,
    print_material: str = "petg",
    mold_wall_mm: float = 8.0,
    pour_point: Optional[np.ndarray] = None,
    vent_points: Sequence[np.ndarray] = (),
    pour_port_mm: float = 14.0,
    vent_hole_mm: float = 4.0,
    num_vents: int = 2,
    add_pour_funnel: bool = True,
) -> ModularMoldPlan:
    """Plan + build all pieces of the modular mold (no spec, no I/O; testable on primitives)."""
    opts = options or ModularMoldOptions()
    warnings: List[Dict[str, Any]] = []
    draft = float(opts.draft_deg)
    clr = float(opts.clearance_mm) if opts.clearance_mm is not None else 0.25
    segs = int(max(24, opts.drum_segments))

    part_world = trimesh_to_manifold(part_mesh)
    if part_world is None or part_world.is_empty():
        raise ValueError("modular_mold: konwersja odlewu do B-Rep nie powiodła się")

    a = _axis_vec(pour_axis)
    Rm = _rotation_to_z(a)
    c = np.asarray(part_mesh.center_mass if part_mesh.is_watertight else part_mesh.bounds.mean(axis=0), dtype=np.float64)
    to_local = _affine(Rm, -Rm @ c)
    to_world = _affine(Rm.T, c)
    part_loc = part_world.transform(to_local).as_original()
    cast_id = int(part_loc.original_id())
    part_vol = float(part_loc.volume())
    part_tm = manifold_to_trimesh(part_loc)
    Vp = np.asarray(part_tm.vertices, dtype=np.float64)
    zmin, zmax = float(Vp[:, 2].min()), float(Vp[:, 2].max())
    rad = float(np.sqrt(Vp[:, 0] ** 2 + Vp[:, 1] ** 2).max())

    # 1. wall and drum
    h_part = zmax - zmin
    t_press = 1.6 * _pressure_wall_mm(fill_material, reinforcement, reinforcement_pct, print_material, h_part)
    t = float(opts.wall_mm) if opts.wall_mm is not None else max(4.5, float(mold_wall_mm), t_press)
    R0 = rad + t
    z0, z1 = zmin - t, zmax + t
    drum = mf.Manifold.cylinder(z1 - z0, R0, R0, segs).translate([0.0, 0.0, z0])

    if opts.draft_deg_requested is not None and float(opts.draft_deg_requested) != draft:
        _warn(
            warnings,
            "DRAFT_CLAMPED",
            f"Pochylenie {float(opts.draft_deg_requested):.1f}° poza zakresem 0..{DRAFT_MAX_DEG:.0f}° — użyto {draft:.1f}°.",
            f"The slope of {float(opts.draft_deg_requested):.1f}° is outside 0..{DRAFT_MAX_DEG:.0f}°, so {draft:.1f}° was used.",
        )
    if opts.envelope != "drum":
        _warn(warnings, "ENVELOPE_V2", f"Obwiednia '{opts.envelope}' jest planowana w v2 — użyto bębna.", f"The outer shape “{opts.envelope}” is planned for v2, so the drum was used.")

    # 2. collar physics + seats
    if opts.target_pieces_requested is not None and opts.target_pieces is not None and int(opts.target_pieces_requested) != int(opts.target_pieces):
        _warn(
            warnings,
            "K_CLAMPED",
            f"Liczba sektorów {opts.target_pieces_requested} poza zakresem {K_MIN}..{K_MAX} — użyto {opts.target_pieces}.",
            f"The number of sectors {opts.target_pieces_requested} is outside {K_MIN}..{K_MAX}, so {opts.target_pieces} was used.",
        )
    K_guess = int(opts.target_pieces or 4)
    design = collar_design(
        h_part + t,  # head: deepest cavity point to the top of the drum (sprue column)
        rad,
        fill_material,
        reinforcement,
        reinforcement_pct,
        print_material,
        t,
        K_guess,
        taper_deg=float(opts.collar_taper_deg),
        mu=float(opts.friction_mu),
        drum_height_mm=z1 - z0,
    )
    if not design["thermal_ok"]:
        adv = _thermal_advice(print_material, float(design["exotherm_c"]))
        _warn(
            warnings,
            "THERMAL",
            f"Egzotermia zalewu {design['exotherm_c']:.0f} °C przekracza HDT materiału formy "
            f"{print_material.upper()} ({design['shell_hdt_c']:.0f} °C) — {adv['text']}",
            f"The exotherm of the filling, {design['exotherm_c']:.0f} °C, is above the HDT of the mould material "
            f"{print_material.upper()} ({design['shell_hdt_c']:.0f} °C): {adv['text_en']}",
            suggest_materials=adv["suggest_materials"],
        )
    if design["n_bands_needed"] > 6:
        _warn(
            warnings,
            "DEFLECTION",
            f"Ugięcie sektora wymaga {design['n_bands_needed']} pasów obejmy (max 6) — zwiększ grubość ścianki formy (mold_wall_mm).",
            f"The bending of a sector needs {design['n_bands_needed']} bands of the collar (at most 6): make the wall of the mould thicker (mold_wall_mm).",
        )
    if not design["self_locking"]:
        _warn(warnings, "COLLAR_NOT_SELF_LOCKING", "Stożek obejmy większy niż kąt tarcia — obejma nie będzie samohamowna.", "The taper of the collar is larger than the friction angle: the collar will not lock by itself.")
    collar_geo: Optional[Dict[str, Any]] = None
    envelope = drum
    if opts.collar:
        collar_geo = _layout_collar(design, R0, z0, z1, segs)
        envelope = mf.Manifold.batch_boolean([drum] + collar_geo["seats"], mf.OpType.Add)
    else:
        _warn(warnings, "COLLAR_DISABLED", "Obejma wyłączona — formę trzeba spiąć opaskami/taśmą (kontrakt D9 zakłada obejmę).", "The collar is off: the mould has to be held together with bands or tape (it was designed for a collar).")

    body = envelope - part_loc
    if not _ok(body):
        raise ValueError(f"modular_mold: odejmowanie gniazda nie powiodło się ({body.status()})")

    # 3. ports
    if pour_point is not None:
        pour_loc = Rm @ (np.asarray(pour_point, dtype=np.float64) - c)
        vents_loc = [Rm @ (np.asarray(v, dtype=np.float64) - c) for v in vent_points]
    else:
        pour_loc, vents_loc = _auto_port_points(part_tm, int(num_vents))
        if pour_loc is None:
            top = Vp[np.argmax(Vp[:, 2])]
            pour_loc = np.array([top[0], top[1], top[2] - 2.0])
    pour_r = max(2.5, 0.5 * float(pour_port_mm))
    vent_r = max(0.8, 0.5 * float(vent_hole_mm))
    cuts = _port_cutters(pour_loc, vents_loc, z1, pour_r, vent_r, t, add_pour_funnel)
    cand = body - mf.Manifold.batch_boolean(cuts, mf.OpType.Add)
    if _ok(cand):
        body = cand
    else:
        _warn(warnings, "PORTS_FAILED", "Wycięcie wlewu/odpowietrzników nie powiodło się — forma bez portów.", "Cutting the pouring hole and the vents failed: the mould has no ports.")
    body_vol = float(body.volume())

    # 4. core plugs (prisms of through-holes)
    plug_prisms: List[Dict[str, Any]] = []
    if opts.core_plugs != "off":
        min_d = opts.min_plug_diameter_mm
        if min_d is None:
            min_d = max(10.0, 2.0 * float(getattr(get_fill_material(fill_material), "min_channel_mm", 4.0)))
        span = 2.0 * math.hypot(2.0 * R0, z1 - z0)
        found = find_core_plug_prisms(part_loc, [np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, 1.0])], span, float(min_d), int(opts.max_plugs))
        for f in found:
            if f["skipped"]:
                _warn(warnings, "PLUG_SKIPPED", f"Otwór przelotowy Ø{f['diameter_mm']:.1f} mm bez wkładki (kolizja pryzmatu z odlewem albo limit wkładek).", f"The through hole Ø{f['diameter_mm']:.1f} mm has no core plug (the plug would hit the casting, or there are too many plugs).")
            else:
                plug_prisms.append(f)

    # 5. analysis samples (area-stratified, B1), excluding the surface owned by plugs
    centers, normals, areas, rims = surface_samples(part_tm, int(opts.decimate_faces), int(opts.seed))
    def _sector_owned(pts: np.ndarray) -> np.ndarray:
        keep = np.ones(len(pts), dtype=bool)
        for pp in plug_prisms:
            q = pts @ pp["rotation"].T
            try:
                from skimage.measure import points_in_poly

                inside = np.zeros(len(q), dtype=bool)
                for poly in pp["section"].offset(0.6, mf.JoinType.Round).to_polygons():
                    P = np.asarray(poly, dtype=np.float64)
                    if _polygon_signed_area(P) > 0:
                        inside |= points_in_poly(q[:, :2], P)
                keep &= ~inside
            except Exception:
                pass
        return keep

    sector_mask = _sector_owned(centers)
    sN, sA, sC, sR = normals[sector_mask], areas[sector_mask], centers[sector_mask], rims[sector_mask]
    tri_all = np.asarray(part_tm.triangles, dtype=np.float64)
    # exact check only on triangles wholly owned by sectors (a plug-owned part of a
    # boundary triangle would count as a false undercut; samples cover those triangles)
    tmask = _sector_owned(tri_all[:, 0]) & _sector_owned(tri_all[:, 1]) & _sector_owned(tri_all[:, 2])
    s_tri, s_nrm = tri_all[tmask], np.asarray(part_tm.face_normals, dtype=np.float64)[tmask]
    s_tot = max(1e-12, float(np.asarray(part_tm.area_faces)[tmask].sum()))

    # 6. directions + offsets (auto K). Directions are chosen per distinct normal (coarse
    # meshes have few), cells/offsets on the stratified samples.
    pref = [np.array([0.0, 0.0, 1.0]), np.array([0.0, 0.0, -1.0])]
    # directions: per distinct face normal of the sector-owned surface (face areas, like the
    # pre-B1 planner; rim samples must not bias the minimax), labels of samples by coverage
    fmask = _sector_owned(np.asarray(part_tm.triangles_center, dtype=np.float64))
    uN, uA, _uinv = _unique_normals(
        np.asarray(part_tm.face_normals, dtype=np.float64)[fmask], np.asarray(part_tm.area_faces, dtype=np.float64)[fmask]
    )
    s_draft = math.sin(math.radians(max(0.0, draft)))
    bbox_ref = 0.5 * (Vp.min(axis=0) + Vp.max(axis=0))

    def _exact_rep(rep_: Dict[str, Any], D_: np.ndarray, w_: np.ndarray) -> None:
        ex = exact_undercut_area(s_tri, s_nrm, D_, w_, UNDERCUT_TOL_DEG, clr)
        rep_["undercut_exact_mm2"] = round(ex, 6)
        # the validation tolerance is relative to the contact area of ONE piece (~total/K);
        # scale with a 2x margin so an accepted layout cannot fail on a single sliver
        rep_["undercut_frac"] = max(float(rep_["undercut_frac"]), ex * 2.0 * len(D_) / s_tot)

    def _layout_dirs(K: int, ref: np.ndarray, refine: bool) -> Dict[str, Any]:
        D_, _ulab, unc_ = choose_pull_directions(uN, uA, K, draft, preferred=pref, seed=int(opts.seed), refine=refine)
        lab, _u = _coverage(sN, sA, D_, s_draft)
        if opts.fit_offsets:
            w_ = fit_cell_offsets(sC, sN, sA, D_, lab, draft, ref, clearance_mm=clr, rim=sR)
        else:
            w_ = np.zeros(K)
        w_eff = np.asarray(w_, dtype=np.float64) + D_ @ np.asarray(ref, dtype=np.float64)  # ref folded into w
        rep_ = approx_face_report(sC, sN, sA, D_, w_eff, np.zeros(3), draft, clearance_mm=clr)
        _exact_rep(rep_, D_, w_eff)
        return {"K": K, "D": D_, "w": w_eff, "unc": unc_, "rep": rep_, "ref": np.asarray(ref, dtype=np.float64), "refined": refine}

    def _layout(K: int, ref: np.ndarray) -> Dict[str, Any]:
        lay_ = _layout_dirs(K, ref, True)
        if lay_["rep"]["undercut_frac"] > AUTO_K_UNDERCUT_FRAC and K >= 2:
            # the minimax optimises angles only; for some casts (torus with its hole owned
            # by a plug) the plain greedy cover gives cells that fit the surface better
            alt = _layout_dirs(K, ref, False)
            if (alt["rep"]["undercut_frac"], alt["unc"]) < (lay_["rep"]["undercut_frac"], lay_["unc"]):
                lay_ = alt
        return lay_

    if opts.target_pieces is not None:
        K_list = [int(opts.target_pieces)]
    else:
        K_list = list(range(4, K_MAX + 1))
    best = None
    tried_K: List[int] = []
    for K in K_list:
        lay = _layout(K, np.zeros(3))
        tried_K.append(K)
        rep = lay["rep"]
        # accept only an (estimated) undercut-free layout: the validation rejects any
        # undercut triangle, so a 0.1 % tolerance here ends in a non-demoldable mold (B1)
        key = (rep["undercut_frac"] > AUTO_K_UNDERCUT_FRAC, lay["unc"] > 0.02, rep["undercut_frac"], lay["unc"], K)
        if best is None or key < best[0]:
            best = (key, lay)
        if rep["undercut_frac"] <= AUTO_K_UNDERCUT_FRAC and lay["unc"] <= 0.02:
            break
        if not opts.fit_offsets and lay["unc"] <= 0.02:
            break
    assert best is not None
    chosen = best[1]

    # 7. cut: plugs first, then max-affine cells
    rest = body
    pieces: List[MoldPiece] = []
    for pp in plug_prisms:
        grow = pp["section"].offset(0.5 * clr, mf.JoinType.Round) if clr > 0 else pp["section"]
        span = 2.0 * math.hypot(2.0 * R0, z1 - z0)
        cutter = mf.Manifold.extrude(grow, 4.0 * span).translate([0.0, 0.0, -2.0 * span]).transform(_affine(pp["rotation"].T, np.zeros(3)))
        # no gap between plug and cast (the fluid would fill it); the parting clearance is
        # taken from the sectors side only (grown cutter)
        plug = rest ^ pp["manifold"]
        if not _ok(plug):
            continue
        rest = rest - cutter
        ax = pp["axis"]
        pull = ax if float(ax[2]) > 1e-9 or (abs(float(ax[2])) <= 1e-9 and float(ax.sum()) >= 0) else -ax
        pg = MoldPiece(piece_id="", role=ROLE_PLUG, stl_filename="", manifold=None, pull_vector=None, local=plug, local_pull=_unit(pull))
        pg.__dict__["_rank"] = int(pp.get("rank", 0))
        pieces.append(pg)

    min_keep = max(200.0, 0.005 * body_vol)

    # 7b. validation feedback (spec §3.3, B1): the face-sample estimate may still miss thin
    # strips of a coarse face in a wrong cell. Validate the real sectors against the cast
    # and, when anything undercuts/collides, try the next K, w=0 and the bbox-centre
    # reference; keep the layout with the smallest *real* undercut area (tie: smaller K).
    part_hi_cache: Dict[Tuple[float, ...], float] = {}

    def _real_score(lay: Dict[str, Any]) -> Tuple[Any, ...]:
        secs_ = _cut_sectors(rest, lay["D"], lay["w"], clr, cast_id, min_keep)
        uc_area, coll, max_uc = 0.0, 0.0, 0.0
        for pc in secs_:
            d = pc.local_pull
            kk = tuple(np.round(d, 9).tolist())
            if kk not in part_hi_cache:
                part_hi_cache[kk] = float((Vp @ d).max())
            lo, _hi = _proj_extent(pc.local, d)
            dist = max(5.0, part_hi_cache[kk] - lo + 5.0)
            val = validate_piece(pc.local, d, part_loc, cast_id, dist, draft)
            uc_area += float(val["undercut_area_mm2"])
            coll += float(val["collision_mm3"])
            max_uc = max(max_uc, float(val["max_undercut_deg"]))
        bad = max_uc > UNDERCUT_TOL_DEG or coll > SWEEP_COLLISION_TOL_MM3
        lay["real"] = {"undercut_area_mm2": round(uc_area, 4), "collision_mm3": round(coll, 4), "max_undercut_deg": round(max_uc, 4), "n_pieces": len(secs_)}
        lay["sectors"] = secs_
        return (bad, round(uc_area, 6), round(coll, 6), lay["K"])

    attempts: List[Dict[str, Any]] = []
    chosen["label"] = "auto"
    chosen["score"] = _real_score(chosen)
    attempts.append(chosen)
    if chosen["score"][0]:
        alts: List[Tuple[str, Any]] = []
        if opts.target_pieces is None:
            nxt = [k for k in range(chosen["K"] + 1, K_MAX + 1)]
            if nxt:
                alts.append(("K+1", lambda K=nxt[0]: _layout(K, np.zeros(3))))
        if opts.fit_offsets and float(np.abs(chosen["w"]).max()) > 1e-9:
            def _w0() -> Dict[str, Any]:
                r0 = approx_face_report(sC, sN, sA, chosen["D"], np.zeros(chosen["K"]), np.zeros(3), draft, clearance_mm=clr)
                _exact_rep(r0, chosen["D"], np.zeros(chosen["K"]))
                return {**chosen, "w": np.zeros(chosen["K"]), "rep": r0}

            alts.append(("w0", _w0))
        if float(np.linalg.norm(bbox_ref)) > 1e-6:
            alts.append(("bbox_ref", lambda: _layout(chosen["K"], bbox_ref)))
        for label, make in alts[:RETRY_LAYOUTS]:
            lay = dict(make())
            lay["label"] = label
            lay["score"] = _real_score(lay)
            attempts.append(lay)
            if not lay["score"][0]:
                break
        chosen = min(attempts, key=lambda L_: L_["score"])
    D, w, unc, rep, K = chosen["D"], chosen["w"], chosen["unc"], chosen["rep"], chosen["K"]
    sec_pieces = chosen["sectors"]
    # spec §3.4 step 1: a cell plane hitting a mesh vertex exactly can leave a degenerate
    # export; re-cut once with all d_k turned by 0.01 deg about a fixed random axis
    wt_repair: List[str] = []
    n_bad = sum(1 for pc in sec_pieces if not _watertight(pc.local))
    if n_bad:
        rng_r = np.random.default_rng(int(opts.seed) + 7)
        Rr = _axis_angle_matrix(_unit(rng_r.normal(size=3)), math.radians(0.01))
        D_rot = D @ Rr.T
        secs_rot = _cut_sectors(rest, D_rot, w, clr, cast_id, min_keep)
        n_bad_rot = sum(1 for pc in secs_rot if not _watertight(pc.local))
        if n_bad_rot < n_bad:
            D, sec_pieces = D_rot, secs_rot
            wt_repair.append(f"rotate_0.01deg:{n_bad}->{n_bad_rot}")
        else:
            wt_repair.append(f"rotate_0.01deg_failed:{n_bad}")
    pieces.extend(sec_pieces)

    # 8. bed split (planes containing the pull vector keep the cell theorem valid)
    bed = tuple(opts.bed_mm) if opts.bed_mm is not None else None
    if bed is not None and opts.split_over_bed:
        budget = max(1, int(opts.max_pieces_total) - len(pieces))
        new_pieces: List[MoldPiece] = []
        for pc in pieces:
            fits, _l = _piece_fits_bed(pc.local, bed)
            if fits or budget <= 0:
                new_pieces.append(pc)
                continue
            subs = _split_over_bed(pc.local, pc.local_pull, bed, clr, budget + 1)
            budget -= len(subs) - 1
            for sm in subs:
                npc = replace(pc)
                npc.local = sm
                npc.__dict__["_bed_split"] = len(subs) > 1
                new_pieces.append(npc)
        pieces = new_pieces

    # 9. order: plugs, then sectors from lid (+z) to base (-z); collar is step 1
    plugs = [p for p in pieces if p.role == ROLE_PLUG]
    secs = [p for p in pieces if p.role == ROLE_SECTOR]

    def _centroid(man: mf.Manifold) -> np.ndarray:
        V, _T, _m = _mesh_arrays(man)
        return V.mean(axis=0) if len(V) else np.zeros(3)

    # plugs: the order of `find_core_plug_prisms` (largest first, later ones trimmed by the
    # earlier prisms) is mandatory; the azimuth key would pull a trimmed plug first (B2)
    plugs.sort(key=lambda p: (int(p.__dict__.get("_rank", 0)),) + _sector_order_key(p.local_pull, _centroid(p.local)))
    secs.sort(key=lambda p: _sector_order_key(p.local_pull, _centroid(p.local)))
    ordered = plugs + secs
    step0 = 2 if collar_geo is not None else 1
    for i, p in enumerate(ordered):
        p.demold_step = step0 + i
        p.piece_id = f"piece_{i + 1:02d}"
        p.stl_filename = f"mold_piece_{i + 1:02d}.stl"
        if p.__dict__.get("_split_component"):
            if p.__dict__.get("_small"):
                _warn(warnings, "SMALL_PIECE", "Mały odłamek formy z kontaktem z odlewem — wydrukuj ostrożnie.", "A small piece of the mould touches the casting: print it with care.", p.piece_id)
            else:
                _warn(warnings, "SPLIT_PIECE", "Sektor rozpadł się na kilka brył — każda ma ten sam kierunek wyjmowania.", "The sector fell apart into several bodies: each comes off in the same direction.", p.piece_id)

    analysis = {
        "K": K,
        "uncovered_area_frac": round(float(unc), 6),
        "approx": rep,
        "plugs_found": len(plug_prisms),
        "analysis_samples": int(len(areas)),
        "auto_k_tried": tried_K,
        "layout": chosen["label"],
        "watertight_repair": wt_repair,
        "layout_attempts": [{"label": L_["label"], "K": L_["K"], **L_["real"]} for L_ in attempts],
    }
    plan = ModularMoldPlan(
        pieces=ordered,
        directions=np.asarray([Rm.T @ d for d in D]),
        offsets=np.asarray(w),
        center=c,
        axis=a,
        rotation=Rm,
        collar={"design": design, "geometry": None},
        hydrostatics={},
        warnings=warnings,
        body_volume_mm3=body_vol,
        part_volume_mm3=part_vol,
        draft_deg=draft,
        wall_mm=t,
        clearance_mm=clr,
        drum={"R0_mm": R0, "z0_mm": z0, "z1_mm": z1, "height_mm": z1 - z0, "segments": segs},
        ports={"pour_local": pour_loc, "vents_local": vents_loc, "pour_r_mm": pour_r, "vent_r_mm": vent_r},
        part_manifold=part_world,
        analysis=analysis,
    )
    plan.__dict__["_local"] = {"part": part_loc, "cast_id": cast_id, "D": D, "w": w, "to_world": to_world, "collar_geo": collar_geo, "bed": bed}

    # 10. locks between neighbouring sectors (needs the order)
    if opts.locks or opts.tongue:
        add_locks_and_tongues(plan, fill_material, use_pins=bool(opts.locks), use_tongue=bool(opts.tongue))

    _finalize_plan(plan, fill_material, print_material)
    return plan


LOCK_WALL_MIN_MM = 1.2  # 3 perimeters of a 0.4 mm nozzle between a socket/groove and the cavity
LOCK_WALL_TOL_MM = 0.005  # numerical tolerance of the measured wall
LOCK_WALL_DESIGN_MARGIN_MM = 0.05  # in-plane design margin (3D wall < in-plane distance on slanted faces)
LOCK_WALL_RETRY_MM: Tuple[float, ...] = (0.0, 0.3, 0.8)  # tongue moved outwards when too thin
LOCK_CLEARANCE_MM: Dict[str, float] = {"resin": 0.15, "concrete": 0.25, "foam": 0.20}
TONGUE_CLEARANCE_MM: Dict[str, float] = {"resin": 0.10, "concrete": 0.10, "foam": 0.15}


def _sheared_prism(
    cs: mf.CrossSection,
    z_from: float,
    z_to: float,
    t_plane: np.ndarray,
    scale_top: float = 1.0,
    center: Tuple[float, float] = (0.0, 0.0),
) -> mf.Manifold:
    """Extrude `cs` between z planes so that the prism axis is the direction `t_plane`.

    Every z-slice is a translate of the base section (scaled linearly when `scale_top`!=1),
    so sliding the piece that owns the matching socket along `t_plane` never hits it.
    """
    h = float(z_to - z_from)
    pr = mf.Manifold.extrude(cs, h, 0, 0.0, (float(scale_top), float(scale_top)))
    pr = pr.translate([float(center[0]), float(center[1]), float(z_from)])
    sx = float(t_plane[0] / t_plane[2])
    sy = float(t_plane[1] / t_plane[2])
    return pr.transform([[1.0, 0.0, sx, 0.0], [0.0, 1.0, sy, 0.0], [0.0, 0.0, 1.0, 0.0]])


def _grid_points_in(cs: mf.CrossSection, step: float) -> np.ndarray:
    from skimage.measure import points_in_poly

    if cs.is_empty():
        return np.zeros((0, 2))
    x0, y0, x1, y1 = [float(v) for v in cs.bounds()]
    xs = np.arange(x0 + 0.5 * step, x1, step)
    ys = np.arange(y0 + 0.5 * step, y1, step)
    if len(xs) == 0 or len(ys) == 0:
        return np.zeros((0, 2))
    G2 = np.array([[x, y] for x in xs for y in ys], dtype=np.float64)
    inside = np.zeros(len(G2), dtype=bool)
    holes = np.zeros(len(G2), dtype=bool)
    for poly in cs.to_polygons():
        P = np.asarray(poly, dtype=np.float64)
        if len(P) < 3:
            continue
        if _polygon_signed_area(P) > 0:
            inside |= points_in_poly(G2, P)
        else:
            holes |= points_in_poly(G2, P)
    return G2[inside & ~holes]


def _points_triangles_distance(P: np.ndarray, T: np.ndarray, chunk: int = 2_000_000) -> np.ndarray:
    """Exact distance of each point in `P` (n,3) to the nearest triangle of `T` (m,3,3)."""
    P = np.asarray(P, dtype=np.float64).reshape(-1, 3)
    T = np.asarray(T, dtype=np.float64).reshape(-1, 3, 3)
    out = np.full(len(P), np.inf)
    if len(P) == 0 or len(T) == 0:
        return out
    step = max(1, int(chunk // max(1, len(T))))
    A, B, C = T[:, 0][None], T[:, 1][None], T[:, 2][None]
    ab, ac = B - A, C - A

    def dot(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        return np.einsum("...k,...k->...", x, y)

    for i0 in range(0, len(P), step):
        p = P[i0 : i0 + step][:, None, :]
        ap, bp, cp = p - A, p - B, p - C
        d1, d2 = dot(ab, ap), dot(ac, ap)
        d3, d4 = dot(ab, bp), dot(ac, bp)
        d5, d6 = dot(ab, cp), dot(ac, cp)
        va = d3 * d6 - d5 * d4
        vb = d5 * d2 - d1 * d6
        vc = d1 * d4 - d3 * d2
        den = va + vb + vc
        den = np.where(np.abs(den) < 1e-300, 1e-300, den)
        q = A + ab * (vb / den)[..., None] + ac * (vc / den)[..., None]  # interior
        e_bc = (d4 - d3) + (d5 - d6)
        wbc = (d4 - d3) / np.where(np.abs(e_bc) < 1e-300, 1e-300, e_bc)
        q = np.where(((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0))[..., None], B + (C - B) * wbc[..., None], q)
        wac = d2 / np.where(np.abs(d2 - d6) < 1e-300, 1e-300, d2 - d6)
        q = np.where(((vb <= 0) & (d2 >= 0) & (d6 <= 0))[..., None], A + ac * wac[..., None], q)
        q = np.where(((d6 >= 0) & (d5 <= d6))[..., None], np.broadcast_to(C, q.shape), q)
        vab = d1 / np.where(np.abs(d1 - d3) < 1e-300, 1e-300, d1 - d3)
        q = np.where(((vc <= 0) & (d1 >= 0) & (d3 <= 0))[..., None], A + ab * vab[..., None], q)
        q = np.where(((d3 >= 0) & (d4 <= d3))[..., None], np.broadcast_to(B, q.shape), q)
        q = np.where(((d1 <= 0) & (d2 <= 0))[..., None], np.broadcast_to(A, q.shape), q)
        out[i0 : i0 + step] = np.sqrt(((p - q) ** 2).sum(axis=2)).min(axis=1)
    return out


def _edge_points(V: np.ndarray, T: np.ndarray, step: float) -> np.ndarray:
    """Vertices + points every `step` along the unique edges of a triangle mesh."""
    if len(T) == 0:
        return V
    E = np.sort(np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
    E = np.unique(E, axis=0)
    a, b = V[E[:, 0]], V[E[:, 1]]
    L = np.linalg.norm(b - a, axis=1)
    n = np.clip(np.ceil(L / step), 1, 200).astype(np.int64)
    pts = [V]
    for nv in np.unique(n):
        if nv <= 1:
            continue
        sel = n == nv
        s = np.arange(1, int(nv), dtype=np.float64) / float(nv)
        pts.append((a[sel][:, None, :] + (b[sel] - a[sel])[:, None, :] * s[None, :, None]).reshape(-1, 3))
    return np.vstack(pts)


def feature_wall_mm(feature: mf.Manifold, cast_tris: np.ndarray, cast_verts: np.ndarray, reach: float) -> float:
    """Smallest distance between a cut feature (socket/groove) and the cast surface (P1).

    Points of the feature (vertices + edge samples every 0.25 mm) against cast triangles
    and cast vertices against feature triangles, restricted to the feature bbox + `reach`.
    Returns +inf when nothing of the cast lies within `reach`.
    """
    V, T, _m = _mesh_arrays(feature)
    if len(V) == 0:
        return float("inf")
    lo, hi = V.min(axis=0) - reach, V.max(axis=0) + reach
    tri_lo, tri_hi = cast_tris.min(axis=1), cast_tris.max(axis=1)
    near = np.all(tri_hi >= lo, axis=1) & np.all(tri_lo <= hi, axis=1)
    if not np.any(near):
        return float("inf")
    d = float(_points_triangles_distance(_edge_points(V, T, 0.25), cast_tris[near]).min())
    cv = cast_verts[np.all(cast_verts >= lo, axis=1) & np.all(cast_verts <= hi, axis=1)]
    if len(cv):
        d = min(d, float(_points_triangles_distance(cv, V[T]).min()))
    return d


def _bbox_overlap(a: mf.Manifold, b: mf.Manifold, margin: float) -> bool:
    ba = a.bounding_box()
    bb = b.bounding_box()
    return all(ba[i] - margin <= bb[i + 3] and bb[i] - margin <= ba[i + 3] for i in range(3))


def add_locks_and_tongues(plan: ModularMoldPlan, fill_material: str, use_pins: bool = True, use_tongue: bool = True) -> None:
    """Conical pins + tongue-and-groove on faces shared by sectors of different cells.

    For a pair (E removed earlier, L later) the features sit on L and enter E; they are
    sheared prisms along d_E (relative motion), with taper 3 deg on the pins (spec G10/G11).
    """
    loc = plan.__dict__["_local"]
    part: mf.Manifold = loc["part"]
    D, w = loc["D"], loc["w"]
    clr = float(plan.clearance_mm)
    t = float(plan.wall_mm)
    fam = _fill_family(fill_material)
    d_lock = LOCK_CLEARANCE_MM[fam]
    d_tg = TONGUE_CLEARANCE_MM[fam]
    r_pin = float(np.clip(0.28 * t, 1.8, 4.0))
    h_pin = float(np.clip(0.65 * t, 3.5, 8.0))
    gamma = math.radians(3.0)
    w_tg = float(np.clip(0.30 * t, 1.2, 3.5))
    h_tg = float(np.clip(0.25 * t, 1.2, 3.0))
    wall_min = LOCK_WALL_MIN_MM
    cV, cT, _cm = _mesh_arrays(part)
    cast_tris = cV[cT]
    walls: List[float] = []
    wall_rejected = 0
    tongue_shifted = 0

    def wall_of(socket_world: mf.Manifold) -> float:
        return feature_wall_mm(socket_world, cast_tris, cV, wall_min + 1.0)

    secs = [p for p in plan.pieces if p.role == ROLE_SECTOR]
    skipped = 0
    placed_pairs = 0
    for iE, E in enumerate(secs):
        for L in secs[iE + 1 :]:
            if E.cell is None or L.cell is None or E.cell == L.cell:
                continue
            if not _bbox_overlap(E.local, L.local, clr + 1.0):
                continue
            kE, kL = int(E.cell), int(L.cell)
            g = D[kE] - D[kL]
            nn = float(np.linalg.norm(g))
            if nn < 1e-9:
                continue
            m = g / nn
            o = float((w[kE] - w[kL]) / nn)
            F = _frame_to_plane(m)
            to_p = _affine(F, np.array([0.0, 0.0, -o]))
            from_p = _affine(F.T, m * o)
            Lp = L.local.transform(to_p)
            Ep = E.local.transform(to_p)
            face = Lp.slice(-0.5 * clr - 0.05) ^ Ep.slice(0.5 * clr + 0.05)
            if face.is_empty() or float(face.area()) < 100.0:
                continue
            dE = F @ E.local_pull
            if float(dE[2]) < 0.26:
                skipped += 1
                _warn(plan.warnings, "LOCKS_SKIPPED", f"Styk {E.piece_id}/{L.piece_id} zbyt skośny względem kierunku wyjmowania — bez zamków.", f"The joint {E.piece_id}/{L.piece_id} is too slanted to the direction of removal: no locks there.", E.piece_id)
                continue
            tz = float(dE[2])
            partp = part.transform(to_p)
            # P1: the groove/socket in E is a prism sheared along d_E over z in [0, z_hi];
            # the wall to the cavity must hold over that whole band, not only at the parting
            # plane. `cav` = union of the cast slices in the band, each moved back along the
            # shear (groove(z) = strip + s z  vs  cast(z)  <=>  strip vs cast(z) - s z).
            z_hi = 0.5 * clr + max(h_tg + d_tg, h_pin + d_lock) * tz + wall_min
            shear = np.array([dE[0] / tz, dE[1] / tz])
            cav = partp.slice(0.0)
            for zz in np.linspace(-wall_min, z_hi, 9):
                sl = partp.slice(float(zz))
                if not sl.is_empty():
                    k_s = max(0.0, float(zz))
                    cav = cav + sl.translate((-shear * k_s).tolist())
            others = [o_.local for o_ in plan.pieces if o_ is not E and o_ is not L]

            def clean(feature_world: mf.Manifold, socket_world: Optional[mf.Manifold]) -> bool:
                if float((feature_world ^ part).volume()) > 1e-6:
                    return False
                if socket_world is not None and float((socket_world ^ part).volume()) > 1e-6:
                    return False
                for ot in others:
                    if _bbox_overlap(ot, feature_world, 0.5) and float((ot ^ feature_world).volume()) > 1e-3:
                        return False
                    if socket_world is not None and _bbox_overlap(ot, socket_world, 0.5) and float((ot ^ socket_world).volume()) > 1e-3:
                        return False
                return True

            add_L: List[mf.Manifold] = []
            cut_E: List[mf.Manifold] = []
            n_pins = 0
            n_tg = 0
            pin_face = face
            pair_wall_note: List[str] = []  # something was really dropped (LOCK_WALL)
            pair_shift_note: List[str] = []  # tongue only moved away from the cast (info)
            if use_tongue and not cav.is_empty():
                tongue_done = False
                tongue_thin = False
                for extra in LOCK_WALL_RETRY_MM:
                    d1 = wall_min + LOCK_WALL_DESIGN_MARGIN_MM + d_tg + extra
                    strip = (cav.offset(d1 + w_tg, mf.JoinType.Round) - cav.offset(d1, mf.JoinType.Round)) ^ face.offset(-wall_min, mf.JoinType.Round)
                    if strip.is_empty() or float(strip.area()) <= 10.0:
                        break
                    z_top = 0.5 * clr + h_tg * tz
                    tongue = _sheared_prism(strip, -0.5 * clr - 1.0, z_top, dE).transform(from_p)
                    groove_p = _sheared_prism(strip.offset(d_tg, mf.JoinType.Round), 0.0, z_top + d_tg, dE)
                    groove = groove_p.transform(from_p)
                    upper = groove_p.trim_by_plane([0.0, 0.0, 1.0], 0.5 * clr + 0.01).transform(from_p)
                    lower = _sheared_prism(strip, -0.5 * clr - 1.0, -0.5 * clr - 0.01, dE).transform(from_p)
                    if not (
                        clean(tongue, groove)
                        and float((upper - E.local).volume()) <= 0.5
                        and float((lower - L.local).volume()) <= 0.5
                    ):
                        tongue_thin = False  # given up for a fit reason, not because of the wall (review 2 / 3)
                        break
                    wl = wall_of(groove)
                    if wl < wall_min - LOCK_WALL_TOL_MM:
                        tongue_thin = True  # measured wall too thin: move the strip outwards
                        continue
                    add_L.append(tongue)
                    cut_E.append(groove)
                    walls.append(wl)
                    n_tg = 1
                    pin_face = face - strip.offset(d_tg + wall_min, mf.JoinType.Round)
                    tongue_done = True
                    if extra > 0.0:
                        pair_shift_note.append(Both(f"pióro odsunięte o {extra:.1f} mm od odlewu", f"tongue moved {extra:.1f} mm away from the casting"))
                    break
                if tongue_thin and not tongue_done:
                    wall_rejected += 1
                    pair_wall_note.append(Both("pióro pominięte", "tongue left out"))
            if use_pins:
                r_s = r_pin + d_lock
                region = pin_face.offset(-(r_s + wall_min), mf.JoinType.Round)
                if not cav.is_empty():
                    region = region - cav.offset(r_s + wall_min + LOCK_WALL_DESIGN_MARGIN_MM + d_tg, mf.JoinType.Round)
                cand = _grid_points_in(region, 2.0)
                chosen: List[np.ndarray] = []
                spacing = max(25.0, 4.0 * r_pin)
                if len(cand):
                    ctr = cand.mean(axis=0)
                    order = list(np.argsort(-np.linalg.norm(cand - ctr, axis=1), kind="stable"))
                    # farthest-point sampling
                    while order and len(chosen) < 4:
                        if not chosen:
                            idx = order.pop(0)
                        else:
                            dist = np.min(np.linalg.norm(cand[order][:, None, :] - np.asarray(chosen)[None, :, :], axis=2), axis=1)
                            j = int(np.argmax(dist))
                            if float(dist[j]) < spacing:
                                break
                            idx = order.pop(j)
                        pt = cand[idx]
                        z_b = -0.5 * clr - 1.5
                        z_t = 0.5 * clr + h_pin * tz
                        ax_len = (z_t - z_b) / tz
                        r_b = r_pin + ((0.5 * clr + 1.5) / tz) * math.tan(gamma)
                        r_t = max(0.6, r_pin - h_pin * math.tan(gamma))
                        circ = mf.CrossSection.circle(r_b, 32)
                        pin_p = _sheared_prism(circ, z_b, z_t, dE, r_t / r_b, (float(pt[0]), float(pt[1])))
                        sock_r_b = r_b + d_lock + (0.5 * clr + 1.5) / tz * math.tan(gamma)
                        sock_t = z_t + d_lock
                        sock_r_t = max(0.6, r_t + d_lock - d_lock * math.tan(gamma))
                        # socket from the gap mid-plane (radius at z=0 follows the pin taper + clearance)
                        r_at0 = r_pin + (0.5 * clr / tz) * math.tan(gamma) + d_lock
                        sock_p = _sheared_prism(mf.CrossSection.circle(r_at0, 32), 0.0, sock_t, dE, sock_r_t / r_at0, (float(pt[0]), float(pt[1])))
                        _ = (ax_len, sock_r_b)
                        pin = pin_p.transform(from_p)
                        sock = sock_p.transform(from_p)
                        upper = sock_p.trim_by_plane([0.0, 0.0, 1.0], 0.5 * clr + 0.01).transform(from_p)
                        lower = pin_p.trim_by_plane([0.0, 0.0, -1.0], 0.5 * clr + 0.01).transform(from_p)
                        if (
                            clean(pin, sock)
                            and float((upper - E.local).volume()) <= 0.5
                            and float((lower - L.local).volume()) <= 0.5
                        ):
                            wl = wall_of(sock)
                            if wl < wall_min - LOCK_WALL_TOL_MM:
                                wall_rejected += 1
                                if "czop pominięty" not in pair_wall_note:
                                    pair_wall_note.append(Both("czop pominięty", "pin left out"))
                                continue
                            add_L.append(pin)
                            cut_E.append(sock)
                            walls.append(wl)
                            chosen.append(pt)
                            n_pins += 1
                        elif not chosen:
                            continue
            if pair_shift_note:
                tongue_shifted += 1
                _warn(
                    plan.warnings,
                    "LOCK_TONGUE_SHIFTED",
                    f"Zamki {E.piece_id}/{L.piece_id}: " + ", ".join(pair_shift_note)
                    + f" (ścianka ≥ {wall_min:.1f} mm) — zamek zachowany, informacja.",
                    f"Locks {E.piece_id}/{L.piece_id}: " + ", ".join(map(en_of, pair_shift_note))
                    + f" (wall ≥ {wall_min:.1f} mm); the lock stays, for information.",
                    E.piece_id,
                    severity="info",
                )
            if pair_wall_note:
                _warn(
                    plan.warnings,
                    "LOCK_WALL",
                    f"Zamki {E.piece_id}/{L.piece_id}: ścianka między gniazdem a wnęką byłaby < {wall_min:.1f} mm — "
                    + ", ".join(pair_wall_note) + ".",
                    f"Locks {E.piece_id}/{L.piece_id}: the wall between the socket and the cavity would be < {wall_min:.1f} mm: "
                    + ", ".join(map(en_of, pair_wall_note)) + ".",
                    E.piece_id,
                )
            if not add_L:
                continue
            newL = L.local + mf.Manifold.batch_boolean(add_L, mf.OpType.Add)
            newE = E.local - mf.Manifold.batch_boolean(cut_E, mf.OpType.Add)
            okL = _ok(newL) and len(newL.decompose()) == len(L.local.decompose())
            okE = _ok(newE) and len(newE.decompose()) == len(E.local.decompose())
            # spec §3.4 step 3: a pair whose features break the tightness keeps no locks
            if okL and okE and _watertight(newL) and _watertight(newE):
                L.local = newL
                E.local = newE
                L.locks += n_pins
                L.tongues += n_tg
                placed_pairs += 1
            else:
                skipped += 1
                _warn(plan.warnings, "LOCKS_SKIPPED", f"Zamki {E.piece_id}/{L.piece_id} cofnięte (nieszczelna bryła po dodaniu).", f"The locks {E.piece_id}/{L.piece_id} were taken back (the body was not watertight with them).", E.piece_id)
    plan.analysis["lock_pairs"] = placed_pairs
    plan.analysis["lock_pairs_skipped"] = skipped
    plan.analysis["lock_wall_min_mm"] = round(min(walls), 4) if walls else None
    plan.analysis["lock_wall_rejected"] = wall_rejected
    plan.analysis["lock_tongue_shifted"] = tongue_shifted
    plan.analysis["lock_params"] = {
        "pin_radius_mm": round(r_pin, 3),
        "pin_height_mm": round(h_pin, 3),
        "pin_taper_deg": 3.0,
        "lock_clearance_mm": d_lock,
        "tongue_width_mm": round(w_tg, 3),
        "tongue_height_mm": round(h_tg, 3),
        "tongue_clearance_mm": d_tg,
    }


def _finalize_plan(plan: ModularMoldPlan, fill_material: str, print_material: str) -> None:
    """Validation, pull distances, port check, collar solid and transform back to world."""
    loc = plan.__dict__["_local"]
    part_loc: mf.Manifold = loc["part"]
    cast_id: int = loc["cast_id"]
    D, w = loc["D"], loc["w"]
    to_world = loc["to_world"]
    Rm = plan.rotation
    bed = loc["bed"]
    warnings = plan.warnings
    collar_geo = loc["collar_geo"]

    Vpart, _t, _m = _mesh_arrays(part_loc)
    extents = []
    for p in plan.pieces:
        V, _T, _mm = _mesh_arrays(p.local)
        extents.append(V)

    # pull distances: clear the cast and every piece still in place (later steps)
    for i, p in enumerate(plan.pieces):
        d = p.local_pull
        obst = [Vpart] + [extents[j] for j in range(i + 1, len(plan.pieces))]
        hi = max(float((V @ d).max()) for V in obst if len(V))
        lo = float((extents[i] @ d).min()) if len(extents[i]) else 0.0
        p.pull_distance_mm = round(max(5.0, hi - lo + 5.0), 3)
        val = validate_piece(p.local, d, part_loc, cast_id, p.pull_distance_mm, plan.draft_deg)
        p.contact_area_mm2 = round(val["contact_area_mm2"], 4)
        p.min_draft_deg = None if val["min_draft_deg"] is None else round(val["min_draft_deg"], 4)
        p.max_undercut_deg = round(val["max_undercut_deg"], 4)
        p.undercut_area_mm2 = round(val["undercut_area_mm2"], 4)
        p.collision_mm3 = round(val["collision_mm3"], 4)
        p.volume_mm3 = round(float(p.local.volume()), 3)
        p.demoldable = bool(p.max_undercut_deg <= UNDERCUT_TOL_DEG and p.collision_mm3 <= SWEEP_COLLISION_TOL_MM3)
        if p.max_undercut_deg > UNDERCUT_TOL_DEG:
            _warn(
                warnings,
                "UNDERCUT",
                f"{p.piece_id}: podcięcie {p.max_undercut_deg:.1f}° na {p.undercut_area_mm2:.0f} mm² — kawałek się zakleszczy.",
                f"{p.piece_id}: an undercut of {p.max_undercut_deg:.1f}° on {p.undercut_area_mm2:.0f} mm²: the piece will jam.",
                p.piece_id,
                max_undercut_deg=p.max_undercut_deg,
            )
        elif p.min_draft_deg is not None and p.min_draft_deg < plan.draft_deg - 1e-6:
            _warn(
                warnings,
                "ZERO_DRAFT",
                f"{p.piece_id}: minimalne pochylenie {p.min_draft_deg:.1f}° < {plan.draft_deg:.1f}° — użyj separatora/wosku.",
                f"{p.piece_id}: the smallest draft is {p.min_draft_deg:.1f}° < {plan.draft_deg:.1f}°: use a release agent or wax.",
                p.piece_id,
            )
        p.__dict__["_blocked_by"] = []
        if p.collision_mm3 > SWEEP_COLLISION_TOL_MM3:
            # the cast is in blocked_by too (review 2 / 2): the JSON agrees with the warning
            p.__dict__["_blocked_by"] = [ROLE_REFERENCE]
            _warn(
                warnings,
                "SWEEP_COLLISION",
                f"{p.piece_id}: kolizja z odlewem przy wysuwaniu ({p.collision_mm3:.1f} mm³).",
                f"{p.piece_id}: hits the casting when it is pulled out ({p.collision_mm3:.1f} mm³).",
                p.piece_id,
                blocked_by=[ROLE_REFERENCE],
            )
        p.watertight = _watertight(p.local)
        if not p.watertight:
            # spec §3.4 step 2: repair path of precision.py (validation above already ran on
            # the exact solid; the repaired mesh only replaces the exported geometry)
            try:
                rep_m = trimesh_to_manifold(manifold_to_trimesh(p.local))
            except Exception:
                rep_m = None
            v0 = float(p.local.volume())
            if _ok(rep_m) and _watertight(rep_m) and abs(float(rep_m.volume()) - v0) <= 0.01 * max(1e-9, v0):
                p.local = rep_m
                p.watertight = True
                plan.analysis.setdefault("watertight_repair", []).append(f"remesh:{p.piece_id}")
        if not p.watertight:
            _warn(
                warnings,
                "NON_WATERTIGHT",
                f"{p.piece_id}: bryła nieszczelna mimo naprawy — pominięta w ZIP i w demolding_sequence.json; forma niekompletna.",
                f"{p.piece_id}: not watertight even after repair: left out of the ZIP and of demolding_sequence.json; the mould is incomplete.",
                p.piece_id,
            )

    # ports must lie in pieces pulled along +z (riser stubs slide out of their holes)
    pts = [plan.ports["pour_local"]] + list(plan.ports["vents_local"])
    z1 = plan.drum["z1_mm"]
    bad_ports: List[str] = []
    for pi, pt in enumerate(pts):
        col = np.array([[pt[0], pt[1], z] for z in np.linspace(float(pt[2]) + 0.5, z1 - 0.5, 12)])
        cells = cell_index(col, D, w)
        bad = [int(k) for k in set(cells.tolist()) if float(D[int(k)][2]) < 0.999]
        if bad:
            bad_ports.append(Both("wlew", "pouring hole") if pi == 0 else Both(f"odpowietrznik {pi}", f"vent {pi}"))
    if bad_ports:
        _warn(
            warnings,
            "PORT_SECTOR",
            "Porty przez sektor wyjmowany ukośnie (" + ", ".join(bad_ports) + ") — przed rozformowaniem "
            "obetnij nadlew równo z odlewem i wyciśnij czop z otworu.",
            "Ports go through a sector that is pulled out at an angle (" + ", ".join(map(en_of, bad_ports)) + "): before taking the mould off "
            "cut the sprue flush with the casting and push the plug out of the hole.",
            ports=bad_ports,
        )

    # fits bed
    for p in plan.pieces:
        fits, _l = _piece_fits_bed(p.local, bed)
        p.fits_bed = bool(fits)
        if not fits:
            _warn(warnings, "OVER_BED", f"{p.piece_id}: nie mieści się na stole {bed}.", f"{p.piece_id}: does not fit the bed {bed}.", p.piece_id)

    # collar piece
    out: List[MoldPiece] = []
    if collar_geo is not None:
        cage = collar_geo["cage"]
        z_lo, z_hi = collar_geo["z_range"]
        dz = plan.drum["z1_mm"] - z_lo + 5.0
        fits, _l = _piece_fits_bed(cage, bed)
        cp = MoldPiece(
            piece_id="collar_keystone",
            role=ROLE_COLLAR,
            stl_filename=COLLAR_STL,
            manifold=None,
            pull_vector=None,
            pull_distance_mm=round(dz, 3),
            demold_step=1,
            min_draft_deg=float(plan.collar["design"]["taper_deg"]),
            max_undercut_deg=0.0,
            volume_mm3=round(float(cage.volume()), 3),
            fits_bed=bool(fits),
            local=cage,
            local_pull=np.array([0.0, 0.0, 1.0]),
        )
        cp.watertight = _watertight(cage)
        if not fits:
            _warn(warnings, "OVER_BED", "Obejma nie mieści się na stole — wydrukuj pasy osobno albo użyj taśmy/opasek (v2: pierścień dzielony).", "The collar does not fit the bed: print the bands separately or use tape or straps (v2: a split ring).", cp.piece_id)
        out.append(cp)
        design = plan.collar["design"]
        fit = collar_fit_report(design, collar_geo)  # P4: numbers of the bands really placed
        plan.collar = {
            "axis": plan.axis.tolist(),
            "taper_deg": design["taper_deg"],
            "self_locking": design["self_locking"],
            "self_locking_limit_deg": design["self_locking_limit_deg"],
            "insert_factor": design["insert_factor"],
            "remove_factor": design["remove_factor"],
            "hoop_tension_n": design["N_total_n"],
            "sigma_mpa": fit["sigma_mpa"],
            "sigma_allow_mpa": design["sigma_allow_mpa"],
            "stress_ok": fit["stress_ok"],
            "band_spacing_max_mm": design["L_max_mm"],
            "band_spacing_mm": fit["band_spacing_mm"],
            "deflection_mm": fit["deflection_mm"],
            "deflection_allow_mm": fit["deflection_allow_mm"],
            "deflection_ok": fit["deflection_ok"],
            "bands": fit["bands"],
            "n_bands": fit["n_bands"],
            "n_bands_design": design["n_bands"],
            "outer_radius_mm": round(collar_geo["R_out_mm"], 3),
            "design": design,
        }
        if not fit["deflection_ok"] and not any(w_["code"] == "DEFLECTION" for w_ in warnings):
            _warn(
                warnings,
                "DEFLECTION",
                f"Po dopasowaniu do bębna rozstaw pasów {fit['band_spacing_mm']:.0f} mm > {design['L_max_mm']:.0f} mm "
                f"(ugięcie {fit['deflection_mm']:.3f} mm) — zwiększ grubość ścianki formy albo dołóż opaskę.",
                f"Fitted to the drum, the bands are {fit['band_spacing_mm']:.0f} mm apart > {design['L_max_mm']:.0f} mm "
                f"(bending {fit['deflection_mm']:.3f} mm): make the wall of the mould thicker or add a strap.",
            )
        if not fit["stress_ok"]:
            _warn(
                warnings,
                "COLLAR_STRESS",
                f"Naprężenie w pasie obejmy {fit['sigma_mpa']:.1f} MPa > {design['sigma_allow_mpa']:.0f} MPa po dopasowaniu do bębna — grubsza obejma albo mocniejszy materiał.",
                f"The stress in a band of the collar is {fit['sigma_mpa']:.1f} MPa > {design['sigma_allow_mpa']:.0f} MPa once fitted to the drum: a thicker collar or a stronger material.",
            )
    else:
        plan.collar = {"design": plan.collar.get("design"), "bands": [], "n_bands": 0}
    out.extend(plan.pieces)

    # piece-piece sweep (B2): every piece against all pieces removed later, collar included
    pair = pairwise_sweep_collisions(out)
    for p in out:
        r = pair.get(p.piece_id, {"collision_mm3": 0.0, "blocked_by": []})
        p.__dict__["_blocked_by"] = list(p.__dict__.get("_blocked_by", [])) + [b for b in r["blocked_by"] if b not in p.__dict__.get("_blocked_by", [])]
        if float(r["collision_mm3"]) > p.collision_mm3:
            p.collision_mm3 = round(float(r["collision_mm3"]), 4)
        if r["blocked_by"]:
            p.demoldable = False
            _warn(
                warnings,
                "SWEEP_COLLISION",
                f"{p.piece_id}: przy wysuwaniu zahacza o " + ", ".join(r["blocked_by"]) + f" ({float(r['collision_mm3']):.1f} mm³) — kolejność albo zamki do poprawy.",
                f"{p.piece_id}: catches on " + ", ".join(r["blocked_by"]) + f" when it is pulled out ({float(r['collision_mm3']):.1f} mm³): the order or the locks need a correction.",
                p.piece_id,
                blocked_by=list(r["blocked_by"]),
            )
    plan.analysis["pairwise_sweep"] = {pid: {"collision_mm3": round(float(v["collision_mm3"]), 4), "blocked_by": v["blocked_by"]} for pid, v in pair.items()}

    design = plan.collar["design"] or {}
    # the uplift is computed over the cast radius (collar_design `inner_radius_mm`), not R0
    r_lid = float(design.get("inner_radius_mm", plan.drum["R0_mm"]))
    plan.hydrostatics = {
        "density_kg_m3": design.get("density_kg_m3"),
        "vibration_factor": design.get("vibration_factor"),
        "head_mm": design.get("head_mm"),
        "p_max_kpa": design.get("p_max_kpa"),
        "expansion_pressure_kpa": design.get("expansion_pressure_kpa"),
        "burst_force_n": design.get("F_burst_n"),
        "uplift_n": design.get("uplift_n"),
        "lid_radius_mm": round(r_lid, 3),
    }

    # to world
    for p in out:
        p.manifold = p.local.transform(to_world)
        p.pull_vector = _unit(Rm.T @ p.local_pull)
    # P2: a piece that stays non-watertight is not exported; drop it from the plan so the
    # ZIP, demolding_sequence.json, the instruction and mold_parts_count stay consistent
    # (steps renumbered 1..S, the omission is listed in `omitted_pieces` + NON_WATERTIGHT)
    omitted = [p for p in out if p.role != ROLE_REFERENCE and not p.watertight]
    if omitted:
        plan.analysis["omitted_pieces"] = [
            {"piece_id": p.piece_id, "stl_filename": p.stl_filename, "role": p.role, "demold_step": p.demold_step, "reason": "NON_WATERTIGHT"}
            for p in omitted
        ]
        out = [p for p in out if p.watertight or p.role == ROLE_REFERENCE]
        for i, p in enumerate(sorted(out, key=lambda q: int(q.demold_step or 0))):
            p.demold_step = i + 1
    ref = MoldPiece(
        piece_id="cast_part_reference",
        role=ROLE_REFERENCE,
        stl_filename=REFERENCE_STL,
        manifold=plan.part_manifold,
        pull_vector=None,
        pull_distance_mm=0.0,
        demold_step=None,
        min_draft_deg=None,
        max_undercut_deg=0.0,
        volume_mm3=round(plan.part_volume_mm3, 3),
    )
    out.append(ref)
    plan.pieces = out


# ---------------------------------------------------------------------------
# Telemetry, instruction, ZIP and the spec-level builder (spec §4.5-4.7)
# ---------------------------------------------------------------------------


def _r(x: Any, nd: int = 4) -> Any:
    if x is None:
        return None
    if isinstance(x, (np.floating, float)):
        v = float(x)
        return round(v, nd) if math.isfinite(v) else None
    if isinstance(x, (np.integer, int)) and not isinstance(x, bool):
        return int(x)
    if isinstance(x, np.ndarray):
        return [_r(v, nd) for v in x.tolist()]
    if isinstance(x, (list, tuple)):
        return [_r(v, nd) for v in x]
    if isinstance(x, dict):
        return {str(k): _r(v, nd) for k, v in x.items()}
    return x


def _piece_entry(p: MoldPiece) -> Dict[str, Any]:
    if p.manifold is not None and not p.manifold.is_empty():
        V, _T, _m = _mesh_arrays(p.manifold)
        centroid = V.mean(axis=0) if len(V) else np.zeros(3)
        bbox = [V.min(axis=0), V.max(axis=0)] if len(V) else [np.zeros(3), np.zeros(3)]
    else:
        centroid, bbox = np.zeros(3), [np.zeros(3), np.zeros(3)]
    entry = _r(
        {
            "piece_id": p.piece_id,
            "stl_filename": p.stl_filename,
            "role": p.role,
            "demold_step": p.demold_step,
            "pull_vector": None if p.pull_vector is None else [float(v) for v in p.pull_vector],
            "pull_distance_mm": float(p.pull_distance_mm),
            "max_undercut_deg": float(p.max_undercut_deg),
            "min_draft_deg": p.min_draft_deg,
            "undercut_area_mm2": float(p.undercut_area_mm2),
            "contact_area_mm2": float(p.contact_area_mm2),
            "collision_mm3": float(p.collision_mm3),
            "blocked_by": list(p.__dict__.get("_blocked_by", [])),
            "demoldable": bool(p.demoldable),
            "fits_bed": bool(p.fits_bed),
            "watertight": bool(p.watertight),
            "volume_mm3": float(p.volume_mm3),
            "locks": int(p.locks),
            "tongues": int(p.tongues),
            "centroid_mm": [float(v) for v in centroid],
            "bbox_mm": [[float(v) for v in bbox[0]], [float(v) for v in bbox[1]]],
        }
    )
    entry["pull_vector"] = _unit_json(p.pull_vector)
    return entry


def _unit_json(v: Optional[np.ndarray], nd: int = 9) -> Optional[List[float]]:
    """Unit vector for JSON with |v| = 1 +- 1e-8 (P6: 4 decimals gave |v| - 1 ~ 1e-4)."""
    if v is None:
        return None
    u = _unit(v)
    r = np.round(u, nd)
    n = float(np.linalg.norm(r))
    if n > 0.0:
        r = np.round(r / n, nd)
    return [float(x) + 0.0 for x in r]


def demolding_sequence_dict(plan: ModularMoldPlan, *, fill_material: str, draft_deg: Optional[float] = None) -> Dict[str, Any]:
    """Choreography of demolding for the 3D viewer (schema biotopo.demolding_sequence/v1)."""
    pieces = [_piece_entry(p) for p in plan.pieces]
    pieces_ok = all(p.demoldable for p in plan.pieces if p.role != ROLE_REFERENCE)
    complete = not plan.analysis.get("omitted_pieces")
    steps = sorted([p for p in plan.pieces if p.demold_step is not None], key=lambda p: int(p.demold_step))
    collar = {k: v for k, v in plan.collar.items() if k != "design"}
    return {
        "schema": SCHEMA_ID,
        "mode": "modular_mold",
        "units": {"length": "mm", "angle": "deg"},
        "frame": "cast_part_reference",
        "pour_axis": _unit_json(plan.axis),
        "draft_deg": _r(plan.draft_deg if draft_deg is None else draft_deg),
        "fill_material": str(fill_material),
        "n_sectors": sum(1 for p in plan.pieces if p.role == ROLE_SECTOR),
        "n_core_plugs": sum(1 for p in plan.pieces if p.role == ROLE_PLUG),
        "steps_total": len(steps),
        "pieces": pieces,
        "assembly_order": [p.piece_id for p in reversed(steps)],
        "collar": _r(collar),
        "hydrostatics": _r(plan.hydrostatics),
        # `demoldable` = the WHOLE mold can be taken off: every included piece demoldable AND
        # no piece omitted (review 2 / 4); `demoldable_pieces` = the included pieces only
        "demoldable": bool(pieces_ok and complete),
        "demoldable_pieces": bool(pieces_ok),
        "complete": bool(complete),
        "omitted_pieces": _r(plan.analysis.get("omitted_pieces", [])),
        "warnings": _r(plan.warnings),
    }


def _direction_pl(v: Optional[np.ndarray]) -> str:
    if v is None:
        return "—"
    names = [("+X", (1, 0, 0)), ("−X", (-1, 0, 0)), ("+Y", (0, 1, 0)), ("−Y", (0, -1, 0)), ("w górę (+Z)", (0, 0, 1)), ("w dół (−Z)", (0, 0, -1))]
    best = max(names, key=lambda n: float(np.dot(v, n[1])))
    ang = math.degrees(math.acos(float(np.clip(np.dot(v, best[1]), -1.0, 1.0))))
    vec = "[" + ", ".join(f"{x:+.2f}" for x in v) + "]"
    return f"{best[0]}" + (f" (odchylone o {ang:.0f}°, wektor {vec})" if ang > 3.0 else "")


def _plural_pl(n: int, one: str, few: str, many: str) -> str:
    n = abs(int(n))
    if n == 1:
        return one
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return few
    return many


def build_instruction_text(plan: ModularMoldPlan, *, project_name: str, fill_material: str, reinforcement: str, reinforcement_pct: float, print_material: str, cure_hours: Optional[float] = None) -> str:
    fill = get_fill_material(fill_material)
    reinf = get_reinforcement(reinforcement)
    hyd = plan.hydrostatics
    col = plan.collar
    steps = sorted([p for p in plan.pieces if p.demold_step is not None], key=lambda p: int(p.demold_step))
    cure = float(cure_hours if cure_hours is not None else getattr(fill, "cure_hours", 24.0))
    L: List[str] = []
    L.append(f"BioTop Studio — Instrukcja formy modułowej samoklinującej ({project_name})")
    L.append("=" * 72)
    L.append(f"Materiał zalewowy: {fill.name}")
    L.append(f"Zbrojenie: {reinf.name} ({float(reinforcement_pct):.1f}% obj.)")
    L.append(f"Objętość gniazda odlewu: {plan.part_volume_mm3 / 1000.0:.1f} ml")
    L.append(f"Sektory: {sum(1 for p in plan.pieces if p.role == ROLE_SECTOR)}, wkładki rdzeniowe: {sum(1 for p in plan.pieces if p.role == ROLE_PLUG)}, obejma: {'tak' if any(p.role == ROLE_COLLAR for p in plan.pieces) else 'nie'}")
    L.append("")
    L.append("1. PLIKI")
    for p in plan.pieces:
        role = {ROLE_COLLAR: "obejma-zwornik (pasy stożkowe + listwy)", ROLE_PLUG: "wkładka rdzeniowa (otwór przelotowy)", ROLE_SECTOR: "sektor formy", ROLE_REFERENCE: "docelowy odlew (podgląd, nie drukować)"}[p.role]
        L.append(f"   - {p.stl_filename}: {role}")
    for om in plan.analysis.get("omitted_pieces", []):
        L.append(f"   ! BRAK {om['stl_filename']}: bryła nieszczelna mimo naprawy — forma niekompletna, przelicz z inną liczbą sektorów.")
    L.append("")
    L.append("2. DRUK")
    L.append(f"   Materiał formy: {print_material.upper()}. Pasy obejmy drukuj płasko (oś bębna pionowo), 100% obrysów w pasach.")
    if any(w["code"] == "THERMAL" for w in plan.warnings):
        adv = _thermal_advice(print_material, float(getattr(fill, "exotherm_c", 20.0)))
        L.append(f"   UWAGA TERMICZNA: egzotermia zalewu przekracza odporność cieplną materiału formy — {adv['text']}")
    L.append("")
    L.append("3. SKŁADANIE (kolejność odwrotna do rozformowania)")
    for p in reversed(steps):
        if p.role == ROLE_COLLAR:
            L.append(f"   - {p.stl_filename}: nasuń obejmę od góry wzdłuż osi zalewania i dociśnij do oporu (stożek {col.get('taper_deg', 0):.0f}°, samohamowny).")
        else:
            extra = f", {p.locks} {_plural_pl(p.locks, 'czop stożkowy', 'czopy stożkowe', 'czopów stożkowych')}" if p.locks else ""
            extra += ", próg pióro-wpust" if p.tongues else ""
            L.append(f"   - {p.stl_filename}: dosuń do sąsiadów{extra}.")
    L.append("   Powierzchnie gniazda pokryj separatorem (wosk/PVA). Styki sektorów możesz uszczelnić cienką warstwą wazeliny.")
    if any(p.role == ROLE_PLUG for p in plan.pieces):
        L.append("   Wkładki rdzeniowe pokryj separatorem szczególnie starannie (2 warstwy): mają pochylenie 0°, a odlew kurczy się NA rdzeń.")
    if any(p.__dict__.get("_bed_split") for p in plan.pieces):
        L.append("   Połówki sektora podzielonego pod stół nie mają zamków między sobą — sklej je albo spnij przed złożeniem.")
    L.append("")
    L.append("4. OBEJMA")
    if col.get("n_bands"):
        L.append(f"   Pasy: {col.get('n_bands')} szt., rozstaw {col.get('band_spacing_mm', 0):.0f} mm (dopuszczalny ≤ {col.get('band_spacing_max_mm', 0):.0f} mm, ugięcie {col.get('deflection_mm', 0):.3f} mm), naciąg obwodowy całkowity {col.get('hoop_tension_n', 0):.0f} N, naprężenie w pasie {col.get('sigma_mpa', 0):.2f} MPa.")
        L.append(f"   Siła wciskania ≈ {col.get('insert_factor', 0):.2f}×siła promieniowa, zdejmowania ≈ {col.get('remove_factor', 0):.2f}×. Nie zostawiaj formy w słońcu ani w cieple (pełzanie PLA/PETG).")
    else:
        L.append("   Obejma wyłączona — spnij formę opaskami zaciskowymi lub taśmą.")
    L.append("")
    L.append("5. ZALEWANIE")
    L.append(f"   Wysokość słupa ≈ {hyd.get('head_mm') or 0:.0f} mm, ciśnienie maks. ≈ {hyd.get('p_max_kpa') or 0:.2f} kPa (ρ·g·h·f_wibr + ciśnienie ekspansji). Wypór na pokrywę ≈ {hyd.get('uplift_n') or 0:.0f} N — górny pas obejmy trzyma pokrywę.")
    L.append("   Zalewaj wolno przez lejek, aż materiał pojawi się w odpowietrznikach.")
    L.append("")
    L.append("6. WIĄZANIE")
    L.append(f"   Minimum {cure:.0f} h przed rozformowaniem. Obetnij nadlew z wlewu i odpowietrzników równo z formą.")
    L.append("")
    L.append("7. ROZFORMOWANIE (krok po kroku)")
    for p in steps:
        L.append(f"   Krok {p.demold_step}: {p.stl_filename} — wysuń {_direction_pl(p.pull_vector)} na ok. {p.pull_distance_mm:.0f} mm" + ("" if p.demoldable else " [UWAGA: ryzyko zakleszczenia]"))
    L.append("")
    L.append("8. OSTRZEŻENIA")
    if plan.warnings:
        for w in plan.warnings:
            L.append(f"   [{w['code']}] {w['message_pl']}")
    else:
        L.append("   Brak.")
    return "\n".join(L) + "\n"


def _direction_en(v: Optional[np.ndarray]) -> str:
    said = _direction_pl(v)
    for pl, en in (("w górę", "up"), ("w dół", "down"), ("odchylone o", "tilted by"), ("wektor", "vector")):
        said = said.replace(pl, en)
    return said


def build_instruction_text_en(plan: ModularMoldPlan, *, project_name: str, fill_material: str, reinforcement: str, reinforcement_pct: float, print_material: str, cure_hours: Optional[float] = None) -> str:
    """The same instruction as `build_instruction_text`, line by line, in English."""
    fill, reinf = get_fill_material(fill_material), get_reinforcement(reinforcement)
    hyd, col = plan.hydrostatics, plan.collar
    steps = sorted([p for p in plan.pieces if p.demold_step is not None], key=lambda p: int(p.demold_step))
    cure = float(cure_hours if cure_hours is not None else getattr(fill, "cure_hours", 24.0))
    roles = {ROLE_COLLAR: "wedge collar (tapered bands + strips)", ROLE_PLUG: "core plug (through hole)", ROLE_SECTOR: "mould sector", ROLE_REFERENCE: "the finished casting (to look at, do not print)"}
    count = {role: sum(1 for p in plan.pieces if p.role == role) for role in roles}
    L: List[str] = [f"BioTop Studio — Instructions for the self-locking multi-part mould ({project_name})", "=" * 72]
    L.append(f"Filling: {english_name(fill.name)}")
    L.append(f"Reinforcement: {english_name(reinf.name)} ({float(reinforcement_pct):.1f}% by vol.)")
    L.append(f"Volume of the casting cavity: {plan.part_volume_mm3 / 1000.0:.1f} ml")
    L.append(f"Sectors: {count[ROLE_SECTOR]}, core plugs: {count[ROLE_PLUG]}, collar: {'yes' if count[ROLE_COLLAR] else 'no'}")
    L += ["", "1. FILES"]
    L += [f"   - {p.stl_filename}: {roles[p.role]}" for p in plan.pieces]
    L += [f"   ! MISSING {om['stl_filename']}: not watertight even after repair; the mould is incomplete, calculate it again with another number of sectors." for om in plan.analysis.get("omitted_pieces", [])]
    L += ["", "2. PRINTING", f"   Material of the mould: {print_material.upper()}. Print the bands of the collar flat (axis of the drum upright), 100% perimeters in the bands."]
    if any(w["code"] == "THERMAL" for w in plan.warnings):
        L.append(f"   HEAT WARNING: the exotherm of the filling is above what the mould material stands: {_thermal_advice(print_material, float(getattr(fill, 'exotherm_c', 20.0)))['text_en']}")
    L += ["", "3. PUTTING IT TOGETHER (the reverse of taking it apart)"]
    for p in reversed(steps):
        if p.role == ROLE_COLLAR:
            L.append(f"   - {p.stl_filename}: slide the collar on from the top along the pouring axis and press it home (taper {col.get('taper_deg', 0):.0f}°, self-locking).")
        else:
            extra = f", {p.locks} tapered pin{'' if p.locks == 1 else 's'}" if p.locks else ""
            extra += ", tongue-and-groove ridge" if p.tongues else ""
            L.append(f"   - {p.stl_filename}: push it against its neighbours{extra}.")
    L.append("   Cover the faces of the cavity with a release agent (wax/PVA). The joints of the sectors can be sealed with a thin layer of petroleum jelly.")
    if count[ROLE_PLUG]:
        L.append("   Cover the core plugs with release agent with special care (2 layers): their draft is 0°, and the casting shrinks ONTO the core.")
    if any(p.__dict__.get("_bed_split") for p in plan.pieces):
        L.append("   The halves of a sector divided to fit the bed have no locks between them: glue them or clamp them before putting the mould together.")
    L += ["", "4. COLLAR"]
    if col.get("n_bands"):
        L.append(f"   Bands: {col.get('n_bands')}, spacing {col.get('band_spacing_mm', 0):.0f} mm (allowed ≤ {col.get('band_spacing_max_mm', 0):.0f} mm, bending {col.get('deflection_mm', 0):.3f} mm), total hoop tension {col.get('hoop_tension_n', 0):.0f} N, stress in a band {col.get('sigma_mpa', 0):.2f} MPa.")
        L.append(f"   Force to press it on ≈ {col.get('insert_factor', 0):.2f}× the radial force, to take it off ≈ {col.get('remove_factor', 0):.2f}×. Do not leave the mould in the sun or in the heat (PLA/PETG creep).")
    else:
        L.append("   The collar is off: hold the mould together with straps or tape.")
    L += ["", "5. POURING"]
    L.append(f"   Height of the column ≈ {hyd.get('head_mm') or 0:.0f} mm, highest pressure ≈ {hyd.get('p_max_kpa') or 0:.2f} kPa (ρ·g·h·f_vibr + expansion pressure). Uplift on the lid ≈ {hyd.get('uplift_n') or 0:.0f} N; the top band of the collar holds the lid.")
    L.append("   Pour slowly through the funnel until the material shows in the vents.")
    L += ["", "6. SETTING", f"   At least {cure:.0f} h before taking the mould off. Cut the sprues of the pouring hole and of the vents flush with the mould."]
    L += ["", "7. TAKING IT APART (step by step)"]
    L += [f"   Step {p.demold_step}: {p.stl_filename} — pull it {_direction_en(p.pull_vector)} by about {p.pull_distance_mm:.0f} mm" + ("" if p.demoldable else " [WARNING: it may jam]") for p in steps]
    L += ["", "8. WARNINGS"]
    L += [f"   [{w['code']}] {w['message_en']}" for w in plan.warnings] or ["   None."]
    return "\n".join(L) + "\n"


def export_modular_mold_bundle(
    plan: ModularMoldPlan,
    part_mesh: trimesh.Trimesh,
    output_dir: Path,
    instruction_text: str,
    sequence: Dict[str, Any],
    instruction_text_en: Optional[str] = None,
) -> Tuple[Path, bool]:
    """Write STL pieces + JSON + TXT into output_dir/modular_mold_parts and zip them.

    Returns (zip_path, complete). Non-watertight pieces are left out of the ZIP and make
    `complete` False (never raises for that).
    """
    output_dir = Path(output_dir)
    parts_dir = output_dir / "modular_mold_parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    # stale outputs of an earlier run (other K -> other file names); only our own files
    for pat in ("mold_piece_*.stl", COLLAR_STL, REFERENCE_STL, SEQUENCE_NAME, INSTRUCTION_NAME, INSTRUCTION_NAME_EN):
        for old in parts_dir.glob(pat):
            try:
                old.unlink()
            except OSError:
                pass
    complete = not plan.analysis.get("omitted_pieces")
    files: List[Tuple[Path, str]] = []
    for p in plan.pieces:
        path = parts_dir / p.stl_filename
        if p.role == ROLE_REFERENCE:
            part_mesh.export(str(path))
        else:
            if not p.watertight or p.manifold is None:
                complete = False
                continue
            _weld_for_stl(manifold_to_trimesh(p.manifold)).export(str(path))
        files.append((path, p.stl_filename))
    seq_path = parts_dir / SEQUENCE_NAME
    seq_path.write_text(json.dumps(sequence, ensure_ascii=False, indent=2), encoding="utf-8")
    txt_path = parts_dir / INSTRUCTION_NAME
    txt_path.write_text(instruction_text, encoding="utf-8")
    files += [(seq_path, SEQUENCE_NAME), (txt_path, INSTRUCTION_NAME)]
    if instruction_text_en:
        en_path = parts_dir / INSTRUCTION_NAME_EN
        en_path.write_text(instruction_text_en, encoding="utf-8")
        files.append((en_path, INSTRUCTION_NAME_EN))
    zip_path = output_dir / BUNDLE_NAME
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, arc in files:
            zf.write(path, arcname=arc)
    return zip_path, complete


def _ports_from_sdf(exact_sdf: Optional[np.ndarray], xs: Any, ys: Any, zs: Any, pour_axis: str, num_vents: int) -> Tuple[Optional[np.ndarray], List[np.ndarray]]:
    if exact_sdf is None or xs is None or ys is None or zs is None:
        return None, []
    from biotopo.engine.formwork import _find_pour_and_vent_points

    X, Y, Z = np.meshgrid(np.asarray(xs), np.asarray(ys), np.asarray(zs), indexing="ij")
    mask = np.asarray(exact_sdf) < 0.0
    if not mask.any():
        return None, []
    pour, vents = _find_pour_and_vent_points(mask, -np.asarray(exact_sdf), X, Y, Z, pour_axis, int(num_vents))
    return (None if pour is None else np.asarray(pour, dtype=np.float64)), [np.asarray(v, dtype=np.float64) for v in vents]


def build_modular_mold(
    part_mesh: trimesh.Trimesh,
    exact_sdf: Optional[np.ndarray],
    xs: Optional[np.ndarray],
    ys: Optional[np.ndarray],
    zs: Optional[np.ndarray],
    spec: Any,
    output_dir: Path,
    options: Optional[ModularMoldOptions] = None,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """Drop-in builder (same signature as `build_removable_mold`) for mode ``modular_mold``.

    Returns (exploded preview mesh, stats). `exact_sdf`/grids may be None (ports are then
    found from a voxelised cast). Never raises for geometry failures: returns the cast
    mesh and `brep_warnings`, like the legacy builders.
    """
    from biotopo.engine.formwork import (
        _fallback_resolve_flow_safe_formwork_ports,
        compute_demolding_undercut_report,
    )

    fw = spec.bionic.formwork
    opts = options or resolve_modular_options(fw, spec)
    fw_obj = SimpleNamespace(**fw) if isinstance(fw, Mapping) else fw
    try:
        from biotopo.formwork_materials import resolve_flow_safe_formwork_ports

        eff_pour, eff_vent, flow_ok, adj_note = resolve_flow_safe_formwork_ports(fw_obj)
    except ImportError:
        eff_pour, eff_vent, flow_ok, adj_note = _fallback_resolve_flow_safe_formwork_ports(fw_obj)
    except Exception:
        eff_pour = float(_get(fw, "pour_port_mm", 14.0))
        eff_vent = float(_get(fw, "vent_hole_mm", 4.0))
        flow_ok, adj_note = True, None

    stats: Dict[str, Any] = {
        "pour_ports_count": 0,
        "vents_count": 0,
        "rebar_channels_count": 0,
        "mold_parts_count": 0,
        "mold_zip_available": False,
        "mold_zip_name": BUNDLE_NAME,
        "part_volume_mm3": 0.0,
        "mold_volume_mm3": 0.0,
        "effective_pour_port_mm": round(float(eff_pour), 2),
        "effective_vent_hole_mm": round(float(eff_vent), 2),
        "flow_safe_ports_ok": bool(flow_ok),
        "brep_warnings": [],
    }
    if adj_note:
        stats["brep_warnings"].append(adj_note)

    pour_axis = str(_get(fw, "pour_axis", "+z"))
    pour_pt, vents = _ports_from_sdf(exact_sdf, xs, ys, zs, pour_axis, int(_get(fw, "num_vents", 2)))
    try:
        plan = plan_modular_mold(
            part_mesh,
            pour_axis=pour_axis,
            options=opts,
            fill_material=str(_get(fw, "fill_material", "epoxy_resin")),
            reinforcement=str(_get(fw, "reinforcement", "none")),
            reinforcement_pct=float(_get(fw, "reinforcement_pct", 0.0)),
            print_material=str(getattr(spec, "print_material", "petg")),
            mold_wall_mm=float(_get(fw, "mold_wall_mm", 8.0)),
            pour_point=pour_pt,
            vent_points=vents,
            pour_port_mm=float(eff_pour),
            vent_hole_mm=float(eff_vent),
            num_vents=int(_get(fw, "num_vents", 2)),
            add_pour_funnel=bool(_get(fw, "add_pour_funnel", True)),
        )
    except Exception as exc:  # geometry failure -> legacy-style fallback
        stats["brep_warnings"].append(Both(f"Forma modułowa nie powiodła się: {exc} — zwrócono model referencyjny.",
                                           f"The multi-part mould failed: {exc}. The reference model was returned."))
        return part_mesh, stats

    seq = demolding_sequence_dict(plan, fill_material=str(_get(fw, "fill_material", "epoxy_resin")))
    about = dict(
        project_name=str(getattr(spec, "project_name", "BioTop")),
        fill_material=str(_get(fw, "fill_material", "epoxy_resin")),
        reinforcement=str(_get(fw, "reinforcement", "none")),
        reinforcement_pct=float(_get(fw, "reinforcement_pct", 0.0)),
        print_material=str(getattr(spec, "print_material", "petg")),
    )
    zip_path, complete = export_modular_mold_bundle(plan, part_mesh, Path(output_dir), build_instruction_text(plan, **about), seq, build_instruction_text_en(plan, **about))

    mold = plan.mold_pieces
    base = compute_demolding_undercut_report(part_mesh, pour_axis)
    tot_cm2 = max(1e-6, float(base.get("total_area_cm2", 0.0)))
    uc_cm2 = round(sum(p.undercut_area_mm2 for p in mold) / 100.0, 2)
    max_uc = round(max([p.max_undercut_deg for p in mold] + [0.0]), 2)
    removable = all(p.demoldable for p in mold) and bool(complete)
    report = dict(base)
    report.update(
        {
            "pull_axis": "modular",
            "undercut_area_cm2": uc_cm2,
            "undercut_pct": round(min(100.0, 100.0 * uc_cm2 / tot_cm2), 2),
            "max_undercut_angle_deg": max_uc,
            "required_draft_deg": round(max_uc + 1.0, 1) if uc_cm2 > 0 else 0.0,
            "removable": bool(removable),
            "verdict_pl": (
                f"forma modułowa wyjmowalna ({len(mold)} elementów)"
                if removable
                else (
                    f"forma modułowa niekompletna (pominięto {len(plan.analysis.get('omitted_pieces', []))} niewodoszczelnych elementów) — sprawdź ostrzeżenia"
                    if not complete
                    else f"forma modułowa z podcięciami ({uc_cm2:.1f} cm²) — sprawdź ostrzeżenia"
                )
            ),
            "verdict_en": (
                f"the multi-part mould comes off ({len(mold)} pieces)"
                if removable
                else (
                    f"the multi-part mould is incomplete (left out: {len(plan.analysis.get('omitted_pieces', []))} pieces that are not watertight): see the warnings"
                    if not complete
                    else f"the multi-part mould has undercuts ({uc_cm2:.1f} cm²): see the warnings"
                )
            ),
        }
    )
    stats.update(
        {
            "pour_ports_count": 1,
            "vents_count": len(plan.ports["vents_local"]),
            "mold_parts_count": len(mold),
            "mold_zip_available": bool(complete),
            "mold_zip_path": str(zip_path),
            "part_volume_mm3": round(plan.part_volume_mm3, 3),
            "mold_volume_mm3": round(sum(p.volume_mm3 for p in mold), 3),
            "demolding_report": report,
            "demolding_sequence": seq,
            "modular_mold": {
                "n_sectors": seq["n_sectors"],
                "n_core_plugs": seq["n_core_plugs"],
                "collar": seq["collar"],
                "hydrostatics": seq["hydrostatics"],
                "wall_mm": round(plan.wall_mm, 3),
                "drum": _r(plan.drum),
                "analysis": _r(plan.analysis),
            },
        }
    )
    stats["brep_warnings"].extend(Both(w["message_pl"], w["message_en"]) for w in plan.warnings)

    # exploded preview: pieces along their pull vectors, collar lifted along the pour axis
    R0 = float(plan.drum["R0_mm"])
    H = float(plan.drum["height_mm"])
    moved = []
    for p in mold:
        if p.manifold is None:
            continue
        dist = 0.1 * H if p.role == ROLE_COLLAR else 0.15 * R0
        moved.append(p.manifold.translate((p.pull_vector * dist).tolist()))
    preview = manifold_to_trimesh(mf.Manifold.compose(moved)) if moved else part_mesh.copy()
    preview.metadata["cast_part_mesh"] = part_mesh
    return preview, stats

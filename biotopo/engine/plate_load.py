"""Surface pressure of `plate` strokes: which part of a body's surface a plate loads, and with what area.

One rule for the coarse optimiser and for the final-body check: force = pressure x area of the plate's own upper
surface, every piece of surface counted once.
- A point of the surface belongs to a plate when the plate (its exact SDF) lies directly under it. Ribs, flanges or
  an arch below the plate, and material beside it, are not loaded, however close they are to the plate axis.
- Where plates overlap, the surface carries the larger of the two pressures, not their sum.
Areas are integrated on `sub x sub` points per element face, so strips narrower than an element keep their area.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np

MAX_SUB = 12


def plate_half_dims(stroke: Any) -> Tuple[float, float, float, float]:
    """(min half width, max half width, min half thickness, max half thickness) of a plate stroke [mm]."""
    radii = [float(stroke.radius_start), float(stroke.radius_end)]

    def pair(a: Any, b: Any, flatten: float) -> Tuple[float, float]:
        vals = [0.5 * float(v) for v in (a, b) if v is not None] or [r * max(0.04, float(flatten)) for r in radii]
        return min(vals), max(vals)

    w0, w1 = pair(getattr(stroke, "width_start", None), getattr(stroke, "width_end", None), stroke.flatten_y)
    t0, t1 = pair(getattr(stroke, "thickness_start", None), getattr(stroke, "thickness_end", None), stroke.flatten_z)
    return w0, w1, t0, t1


def plan_area(stroke: Any, cuts: Sequence[Any] = ()) -> float:
    """Area [mm2] of a plate in its own plane as it is drawn: without its round corners and without the openings `cuts` in it."""
    from biotopo.engine.flowing import Sheet
    from biotopo.engine.topo_solver import _eval_stroke_direct, _stroke_samples

    sh, n = Sheet(stroke), 200
    s = -sh.ht + (np.arange(n) + 0.5) / n * (sh.long + 2.0 * sh.ht)
    half = sh.half(s)
    x = (np.arange(n) + 0.5) / n * 2.0 - 1.0
    q = sh.space(np.stack([np.repeat(s, n), np.outer(half, x).ravel(), np.zeros(n * n)], 1)).astype(np.float32)
    whole = np.ones(n * n, dtype=bool)
    for c in cuts:
        whole &= _eval_stroke_direct(q[:, 0], q[:, 1], q[:, 2], c, _stroke_samples(c)) > 0.0
    return float((2.0 * half * whole.reshape(n, n).mean(1)).sum() * (sh.long + 2.0 * sh.ht) / n)


def subsamples(strokes: Sequence[Any], size_mm: float) -> int:
    """Points per element edge needed to integrate the narrowest plate (about 3 points per half width)."""
    narrow = min((plate_half_dims(st)[0] for st in strokes), default=size_mm)
    return int(np.clip(math.ceil(3.0 * size_mm / max(narrow, 1e-6)), 2, MAX_SUB))


def sub_offsets(size_mm: float, sub: int) -> np.ndarray:
    return ((np.arange(sub) + 0.5) / sub - 0.5) * size_mm


def plate_under_points(stroke: Any, pts: np.ndarray, direction: Sequence[float], depth_mm: float) -> np.ndarray:
    """True where the segment from `pts` (N, 3) along the unit `direction`, `depth_mm` long, meets the plate."""
    from biotopo.engine.topo_solver import _eval_stroke_direct, _stroke_samples

    pts = np.asarray(pts, dtype=np.float64)
    d = np.asarray(direction, dtype=np.float64)
    hit = np.zeros(len(pts), dtype=bool)
    samples = _stroke_samples(stroke)
    if len(pts) == 0 or not samples:
        return hit
    _w0, w1, t0, t1 = plate_half_dims(stroke)
    axis_pts = np.asarray([s[0] for s in samples], dtype=np.float64)
    pad = w1 + t1 + 1.0
    lo, hi = axis_pts.min(0) - pad, axis_pts.max(0) + pad
    end = pts + d * depth_mm
    near = np.flatnonzero(np.all((np.maximum(pts, end) >= lo) & (np.minimum(pts, end) <= hi), axis=1))
    if len(near) == 0:
        return hit
    # The side faces of a plate are vertical over 38% of its thickness (the rest is bevel): sample at least that densely.
    step = max(0.7 * max(t0, 0.25), depth_mm / 400.0)
    for s in np.linspace(0.0, depth_mm, max(2, int(math.ceil(depth_mm / step)) + 1)):
        todo = near[~hit[near]]
        if len(todo) == 0:
            break
        q = (pts[todo] + d * s).astype(np.float32)
        hit[todo] = _eval_stroke_direct(q[:, 0], q[:, 1], q[:, 2], stroke, samples, allow_dish=False) <= 0.0
    return hit


def assign_top_faces(strokes: Sequence[Any], face_centers: np.ndarray, h: float) -> List[Tuple[np.ndarray, np.ndarray, bool]]:
    """Share the exposed top faces (centres (N, 3), square h x h) among plates.

    Returns per stroke (face indices, loaded fraction of each face in 0..1, plate touches the body). A plate that lies
    wholly under plates with a larger pressure touches the body but gets no faces.
    """
    n = len(face_centers)
    empty = (np.zeros(0, np.int64), np.zeros(0), False)
    if n == 0 or not strokes:
        return [empty for _ in strokes]
    sub = subsamples(strokes, h)
    off = sub_offsets(h, sub)
    ox, oy = (a.ravel() for a in np.meshgrid(off, off, indexing="ij"))
    k = len(ox)
    ij = np.floor((face_centers[:, :2] - face_centers[:, :2].min(0)) / max(h, 1e-9) + 0.5).astype(np.int64)
    column = ij[:, 0] * (int(ij[:, 1].max()) + 1) + ij[:, 1]
    free = np.ones(n * k, dtype=bool)
    out: List[Tuple[np.ndarray, np.ndarray, bool]] = [empty for _ in strokes]
    for i in sorted(range(len(strokes)), key=lambda j: -float(strokes[j].surface_pressure_kpa)):
        st = strokes[i]
        _w0, w1, _t0, t1 = plate_half_dims(st)
        depth = max(2.0 * h, 2.0 * t1)           # the body may rise above the drawn plate by a blend or one voxel
        ax = np.asarray(st.points, dtype=np.float64)
        pad = w1 + t1 + 2.0 * h + 1.0
        lo, hi = ax.min(0) - pad, ax.max(0) + pad + np.array([0.0, 0.0, depth])
        if len(ax) > 2:                          # Catmull-Rom may overshoot the control points
            lo, hi = lo - 0.25 * (hi - lo), hi + 0.25 * (hi - lo)
        cand = np.flatnonzero(np.all((face_centers >= lo) & (face_centers <= hi), axis=1))
        if len(cand) == 0:
            continue
        pts = np.repeat(face_centers[cand], k, axis=0)
        pts[:, 0] += np.tile(ox, len(cand))
        pts[:, 1] += np.tile(oy, len(cand))
        ids = (cand[:, None] * k + np.arange(k)).ravel()
        hit = plate_under_points(st, pts, (0.0, 0.0, -1.0), depth)
        touches = bool(hit.any())
        # two exposed faces above one another can both see the plate: only the lower one is its own surface
        at = np.flatnonzero(hit)
        if len(at):
            spot = column[np.repeat(cand, k)[at]] * k + at % k
            order = np.lexsort((pts[at, 2], spot))
            upper = np.r_[False, spot[order][1:] == spot[order][:-1]]
            hit[at[order[upper]]] = False
        hit &= free[ids]
        free[ids[hit]] = False
        frac = hit.reshape(len(cand), k).mean(axis=1)
        keep = frac > 0.0
        out[i] = (cand[keep], frac[keep], touches)
    return out

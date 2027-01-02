"""Thin sheets of a building or a footbridge: a 6 cm roof over 20 m is thinner than any grid cell of the body, so it is made and checked as a sheet.

`thin_sheets(spec)` says which shells, walls and plates that concerns (only scaled objects, model_scale > 1; small things keep the
old way), whatever the archetype: with sheets drawn, the strokes alone make the body (`topo_solver.has_explicit_stroke_skeleton`). `body` gives the building its real thickness, `check` replaces the grid of `final_check` by a model of
sheets and bars on their middle lines (shell_fem.py) with the same loads, load cases and verdict.

What the model cannot see is said and never passes: loads or options it does not know, a body that differs from the project,
a grid that has not settled, and buckling between the ideal value and the one that real, imperfect shells reach.
"""

from __future__ import annotations

import contextvars
import functools
import gc
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from types import SimpleNamespace
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

import numpy as np
from scipy.spatial import cKDTree

from biotopo.engine.bending_view import for_the_picture
from biotopo.engine.cancel import check_cancelled, report_progress
from biotopo.engine.cores import check_threads
from biotopo.engine.memory_room import check_notice, free_gb, give_back
from biotopo.engine.shell_fem import Model
from biotopo.notices import attach, notice, pl_num

THIN_CELLS = 1.5            # a sheet with fewer grid cells of the body across cannot be drawn by that grid
MAX_NODES = 26000           # nodes of the sheets in the check; memory about 1.5 GB
COARSER = 1.5               # the second, coarser grid that shows whether the stresses have settled
CURVED = 10.0               # span^2 / (radius x thickness) from which a sheet is a shell and fears small errors of its shape
SCATTER = 1.25              # the weakest place of one and the same hall on five grids (5.9 to 8.4 mm) had 1.62 to 2.16, the general stress stayed within 2%: two grids that agree do not prove more than this
JOINT = 1.5                 # stress concentration where bars meet (the beams do not see the notch)
SEAM = 1.25                 # the same along the line where a sheet meets a bar or another sheet
FOR_MEMORY = 1.44           # more than needed on a grid made coarser by short memory, as for solid bodies (`spot_zoom`: EDGES squared)
SAME_VOLUME = (0.80, 1.20)  # volume of the body / volume of the model: outside this range the project does not describe the body
SHEETS = ("shell", "wall", "plate")


class Unsupported(ValueError):
    """The project has something these elements do not describe."""

    def __init__(self, pl: str, en: str):
        super().__init__(pl)
        self.en = en


# ------------------------------------------------------------------ which sheets
def thickness_of(st: Any) -> float:
    d = (st.shell_data if st.kind == "shell" else st.wall_data if st.kind == "wall" else None) or {}
    given = d.get("thickness_mm")
    if given is None and st.kind == "plate" and st.thickness_end is not None and st.thickness_start is not None:
        given = 0.5 * (float(st.thickness_start) + float(st.thickness_end))
    if given is None:
        given = st.thickness_start or 2.0 * float(st.radius_start) * max(0.04, float(st.flatten_z))
    return max(float(given), 0.2)


def thin_sheets(spec: Any) -> List[Any]:
    """Sheets of a scaled object that are thinner than THIN_CELLS cells of its body grid."""
    if not float(getattr(spec.loads, "model_scale", 1.0) or 1.0) > 1.0 + 1e-9 or getattr(spec, "external_body", None) is not None:
        return []
    b = spec.bionic
    fw = getattr(b, "formwork", None)
    if str(b.archetype) == "bionic_architecture" or any(z.role in ("room_cavity", "solid_body") for z in spec.zones):      # bodies that the strokes alone do not describe
        return []
    if str(b.construction_mode) != "solid_shell" or getattr(b, "construction_modes_mix", None) or str(b.bio_pattern) != "solid" or (fw is not None and fw.enabled) \
            or str(getattr(b, "internal_core_mode", "auto")) not in ("auto", "monolithic_solid") or float(b.hollow_wall_mm) > 0.05 or spec.optimizer.method == "force_form" \
            or bool(getattr(b, "scale_model_mode", False)):                      # a printed model is thickened on purpose
        return []
    sheets = [st for st in spec.strokes if st.kind in SHEETS]
    if not sheets or not any(st.kind == "spine" for st in spec.strokes) or not all(_round(st) for st in spec.strokes if st.kind not in ("cutout", *SHEETS)):
        return []                                                                # other sections are not described by these elements
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    limit = THIN_CELLS * estimate_solver_voxel_mm(spec)
    return [st for st in sheets if thickness_of(st) < limit - 1e-6 and not getattr(st, "flat_top", False) and not float(getattr(st, "corner_mm", None) or 0.0)]


# ------------------------------------------------------------------ middle surfaces
def _smooth_heights(z: np.ndarray) -> np.ndarray:
    """Empty places of a grid of heights continued as smoothly as possible, so that a spline through it does not ring at the edge."""
    import scipy.sparse as sp
    from scipy.sparse.linalg import spsolve

    gone = ~np.isfinite(z)
    if not gone.any():
        return z
    n = z.size
    at = np.arange(n).reshape(z.shape)
    rows = []
    for a in (at, at.T):
        i, j, k = a[:-2].ravel(), a[1:-1].ravel(), a[2:].ravel()
        m, r = len(i), np.arange(len(i))
        rows.append(sp.csr_matrix((np.r_[np.ones(m), -2 * np.ones(m), np.ones(m)], (np.r_[r, r, r], np.r_[i, j, k])), shape=(m, n)))
    L = sp.vstack(rows).tocsc()
    free, known = np.flatnonzero(gone.ravel()), np.flatnonzero(~gone.ravel())
    A = (L[:, free].T @ L[:, free] + 1e-9 * sp.eye(len(free))).tocsc()
    out = z.ravel().copy()
    out[free] = spsolve(A, -L[:, free].T @ (L[:, known] @ out[known]))
    return out.reshape(z.shape)


def _cuts(spec: Any, st: Any) -> List[Any]:
    group = (getattr(st, "group", None) or "").strip()
    return [c for c in spec.strokes if c.kind == "cutout" and (not c.applies_to or st.name in c.applies_to or (group and group in c.applies_to))]


def _lines(lo: float, hi: float, h: float, stretch: Any = None) -> np.ndarray:
    """Grid lines from lo to hi about `h` apart on the surface; `stretch(x)`: length on the surface per length in the plan."""
    x = np.linspace(lo, hi, 400)
    s = np.ones_like(x) if stretch is None else np.maximum(stretch(x), 1.0)
    arc = np.r_[0.0, np.cumsum(0.5 * (s[1:] + s[:-1]) * np.diff(x))]
    n = max(2, int(math.ceil(arc[-1] / h)))
    return np.interp(np.linspace(0.0, arc[-1], n + 1), arc, x)


_SURFACES: contextvars.ContextVar[Optional[Dict[Any, Any]]] = contextvars.ContextVar("biotopo_middle_surfaces", default=None)      # only while one check runs


def middle_surface(spec: Any, st: Any, h: float) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """`_middle_surface`; one check asks for the same sheet many times, so it keeps the answers. The key is everything the surface is made from."""
    kept = _SURFACES.get()
    if kept is None:
        return _middle_surface(spec, st, h)
    key = (float(h), st.model_dump_json(), *(c.model_dump_json() for c in _cuts(spec, st)), *(q.model_dump_json() for q in spec.zones if q.role in ("keep_out", "opening")))
    if key not in kept:
        kept[key] = _middle_surface(spec, st, h)
    p, tri, facts = kept[key]
    return p.copy(), tri.copy(), dict(facts)


def _middle_surface(spec: Any, st: Any, h: float) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """(points, triangles, facts) of the middle surface of a sheet, triangles about `h` mm (model) large, openings cut out."""
    from scipy.ndimage import map_coordinates

    from biotopo.engine import topo_solver as ts

    facts: Dict[str, Any] = {"radius_mm": None}
    if st.kind == "shell":
        d = st.shell_data
        g, step = d.get("grid") or {}, float((d.get("grid") or {}).get("h_mm", 1.0))
        z = np.array([[np.nan if v is None else float(v) for v in row] for row in d.get("z_mid_mm") or []], float)
        if z.ndim != 2 or min(z.shape) < 3:
            raise Unsupported(f"powłoka „{st.name}” bez siatki wysokości", f"the shell “{st.name}” without a grid of heights")
        x0, y0, valid = float(g.get("x0_mm", 0.0)), float(g.get("y0_mm", 0.0)), np.isfinite(z)
        zf = _smooth_heights(z)
        gx, gy = np.gradient(zf, step)
        sx, sy = np.sqrt(1 + gx ** 2), np.sqrt(1 + gy ** 2)
        mean = lambda s, ax: np.nan_to_num(np.nanmean(np.where(valid, s, np.nan), axis=ax), nan=1.0)                                                # noqa: E731
        ex, ey = x0 + step * np.arange(z.shape[0]), y0 + step * np.arange(z.shape[1])
        a = _lines(ex[0], ex[-1], h, lambda q: np.interp(q, ex, mean(sx, 1)))
        b = _lines(ey[0], ey[-1], h, lambda q: np.interp(q, ey, mean(sy, 0)))
        fine, edge = (1, None) if valid.all() else ts._shell_edge_distance(valid.tobytes(), valid.shape)

        def place(u: np.ndarray, v: np.ndarray) -> np.ndarray:
            return np.c_[u, v, map_coordinates(zf, np.array([(u - x0) / step, (v - y0) / step]), order=3, mode="nearest")]

        def inside(u: np.ndarray, v: np.ndarray) -> np.ndarray:
            if edge is None:
                return np.full(len(u), -1e3)
            return step * map_coordinates(edge, np.array([(u - x0) / step, (v - y0) / step]) * fine, order=1, mode="nearest")

        xx, xy_, yy = np.gradient(gx, step, axis=0), np.gradient(gx, step, axis=1), np.gradient(gy, step, axis=1)
        w = 1 + gx ** 2 + gy ** 2
        mean_k, gauss = ((1 + gy ** 2) * xx - 2 * gx * gy * xy_ + (1 + gx ** 2) * yy) / (2 * w ** 1.5), (xx * yy - xy_ ** 2) / w ** 2
        k = np.abs(mean_k) + np.sqrt(np.maximum(mean_k ** 2 - gauss, 0.0))
        span = step * float(min(np.ptp(np.flatnonzero(valid.any(1))), np.ptp(np.flatnonzero(valid.any(0)))))
        curved = valid & (k > CURVED * thickness_of(st) / max(span, 1e-9) ** 2)          # flatter than that it buckles as a plate
        facts["radius_mm"] = 1.0 / float(np.median(k[curved])) if curved.sum() > 0.02 * valid.sum() else None      # of the curved part alone: a flat field beside it hides nothing
    elif st.kind == "wall":
        d = st.wall_data
        if d.get("mask") is not None or len(d.get("outline_uv_mm") or []) < 3:
            raise Unsupported(f"ściana „{st.name}” bez obrysu", f"the wall “{st.name}” without an outline")
        o, eu, ev = (np.asarray(d.get(q, f), float) for q, f in (("origin_mm", (0, 0, 0)), ("u", (1, 0, 0)), ("v", (0, 0, 1))))
        eu = eu / np.linalg.norm(eu)
        ev = ev - (ev @ eu) * eu
        ev = ev / np.linalg.norm(ev)
        outline = [(float(p[0]), float(p[1])) for p in d["outline_uv_mm"]]
        holes = [[(float(p[0]), float(p[1])) for p in q] for q in d.get("openings_uv_mm") or () if len(q) >= 3]
        lo, hi = np.min(outline, 0), np.max(outline, 0)
        a, b = _lines(lo[0], hi[0], h), _lines(lo[1], hi[1], h)
        place = lambda u, v: o + u[:, None] * eu + v[:, None] * ev                                                                                 # noqa: E731

        def inside(u: np.ndarray, v: np.ndarray) -> np.ndarray:
            far = ts._polygon_2d_sdf(u, v, outline).astype(float)
            for q in holes:
                far = np.maximum(far, -ts._polygon_2d_sdf(u, v, q).astype(float))
            return far
    else:
        smp = ts._stroke_samples(st)
        pts = np.array([q[0] for q in smp], float)
        keep = np.r_[True, np.linalg.norm(np.diff(pts, axis=0), axis=1) > 1e-6]
        pts = pts[keep]
        if st.plane_normal is None or st.width_start is None or len(pts) < 2:
            raise Unsupported(f"płyta „{st.name}” bez podanej szerokości i kierunku grubości", f"the plate “{st.name}” without a given width and thickness direction")
        s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
        t = np.gradient(pts, s, axis=0)
        t /= np.linalg.norm(t, axis=1, keepdims=True)
        n = np.asarray(st.plane_normal, float)[None] - (t @ np.asarray(st.plane_normal, float))[:, None] * t
        side = np.cross(n, t)
        side /= np.maximum(np.linalg.norm(side, axis=1, keepdims=True), 1e-9)
        half = 0.5 * float(st.width_start) + (0.5 * float(st.width_end or st.width_start) - 0.5 * float(st.width_start)) * s / s[-1]
        ext = 0.5 * thickness_of(st)                                             # the ends lie half the thickness beyond the points
        a, b = _lines(-ext, s[-1] + ext, h), _lines(-1.0, 1.0, h / half.max())

        def place(u: np.ndarray, v: np.ndarray) -> np.ndarray:
            q = np.clip(u, 0.0, s[-1])
            at = lambda arr: np.stack([np.interp(q, s, arr[:, c]) for c in range(3)], 1)                                                          # noqa: E731
            return at(pts) + (u - q)[:, None] * at(t) + (v * np.interp(q, s, half))[:, None] * at(side)

        inside = lambda u, v: np.full(len(u), -1e3)                                                                                                # noqa: E731
        turn = np.linalg.norm(np.diff(t, axis=0), axis=1).sum()
        facts["radius_mm"] = float(s[-1] / turn) if turn > 0.1 else None
    cut = [(c, ts._stroke_samples(c)) for c in _cuts(spec, st)]
    zones = [z for z in spec.zones if z.role in ("keep_out", "opening")]

    def level(u: np.ndarray, v: np.ndarray) -> np.ndarray:
        far = np.asarray(inside(u, v), float)
        if cut or zones:
            q = place(u, v)
            x, y, z_ = (q[:, i].astype(np.float32) for i in range(3))
            for c, smp_ in cut:
                far = np.maximum(far, -ts._eval_stroke_direct(x, y, z_, c, smp_).astype(float))
            for zn in zones:
                far = np.maximum(far, -np.asarray(ts.zone_sdf(x, y, z_, zn, use_hole=False), float))
        return far

    uv, tri = _cut_grid(a, b, level)
    if not len(tri):
        raise Unsupported(f"„{st.name}” bez materiału", f"“{st.name}” without material")
    return place(uv[:, 0], uv[:, 1]), tri, facts


def _section(spec: Any, st: Any) -> Optional[Tuple[Any, np.ndarray, np.ndarray, np.ndarray]]:
    """(outline with its openings, origin, u, v) of a flat wall that nothing else cuts: exact, whatever the grid. None for all other sheets."""
    from manifold3d import CrossSection, FillRule

    d = st.wall_data if st.kind == "wall" else None
    if not d or d.get("mask") is not None or len(d.get("outline_uv_mm") or []) < 3 or _cuts(spec, st) or any(z.role in ("keep_out", "opening") for z in spec.zones):
        return None
    o, eu, ev = (np.asarray(d.get(q, f), float) for q, f in (("origin_mm", (0, 0, 0)), ("u", (1, 0, 0)), ("v", (0, 0, 1))))
    eu = eu / np.linalg.norm(eu)
    ev = ev - (ev @ eu) * eu
    ev = ev / np.linalg.norm(ev)
    ring = lambda q: CrossSection([np.asarray([(float(p[0]), float(p[1])) for p in q], float)], FillRule.NonZero)                                  # noqa: E731
    out = ring(d["outline_uv_mm"])
    for q in d.get("openings_uv_mm") or ():
        if len(q) >= 3:
            out = out - ring(q)
    return (out, o, eu, ev) if out.area() > 0.0 else None


def _filled_openings(section: Tuple[Any, np.ndarray, np.ndarray, np.ndarray], surface: Tuple[np.ndarray, np.ndarray, Dict[str, Any]], h: float) -> bool:
    """Does the grid of a flat wall have material where its outline has a slit or a small opening? Edges that are off by a part of a cell do not count."""
    from manifold3d import CrossSection, FillRule

    out, o, u, v = section
    p, tri, _ = surface
    q = np.c_[(p - o) @ u, (p - o) @ v]
    t = q[tri]
    one, two = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    turn = one[:, 0] * two[:, 1] - one[:, 1] * two[:, 0] < 0.0
    t[turn] = t[turn][:, ::-1]
    made = CrossSection([np.asarray(r, float) for r in t], FillRule.NonZero)
    return any((gap ^ made).area() > 0.3 * gap.area() for gap in (out.hull() - out).decompose() if gap.area() > 1e-6 * h * h)      # openings, slits and notches from the edge


def _finest_cut(spec: Any, st: Any, p: np.ndarray, h: float) -> float:
    """Cell that sees the narrowest cutout, opening or hole of this sheet; `h` when they are all larger."""
    from biotopo.engine import topo_solver as ts

    least, tree = h, cKDTree(p)
    for c in _cuts(spec, st):
        smp = np.array([[*q[0], q[1]] for q in ts._stroke_samples(c)], float)
        r = float(smp[:, 3].min()) * min(1.0, float(c.flatten_y), float(c.flatten_z))
        sizes = [v for v in (c.width_start, c.width_end, c.thickness_start, c.thickness_end) if v]
        r = min([r, *(0.5 * v for v in sizes)])
        if tree.query(smp[:, :3])[0].min() <= r + 1.5 * h:
            least = min(least, r)
    for z in spec.zones:
        if z.role in ("keep_out", "opening") and tree.query(np.asarray(z.center, float))[0] <= max(z.radius, z.hole_radius, z.height) + h:
            least = min(least, min(v for v in (z.radius, 0.5 * z.height, z.hole_radius if z.shape == "box" else 0.0) if v > 0.0))
    if st.kind == "shell":
        from scipy.ndimage import binary_fill_holes, label

        ok = np.array([[v is not None for v in row] for row in st.shell_data.get("z_mid_mm") or []])
        gaps, n = label(binary_fill_holes(ok) & ~ok)
        if n:
            least = min(least, 0.5 * float(st.shell_data["grid"].get("h_mm", 1.0)) * math.sqrt(float(np.bincount(gaps.ravel())[1:].min())))
    return max(least, 1e-3)


def settled_surface(spec: Any, st: Any, h: float) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """`middle_surface`, finer than `h` where the sheet has bars narrower than the grid (a railing): they would vanish without a word."""
    from trimesh.graph import connected_component_labels

    def seen(q: Tuple[np.ndarray, np.ndarray, Dict[str, Any]]) -> Tuple[float, int]:
        p, t, _f = q
        e = np.vstack([t[:, [0, 1]], t[:, [1, 2]]])
        return 0.5 * float(np.linalg.norm(np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]]), axis=1).sum()), int(connected_component_labels(e, len(p)).max()) + 1

    now = middle_surface(spec, st, h)
    exact = _section(spec, st)
    if exact is not None:                                                         # the outline tells how it has to come out; two coarse grids may agree on the same broken bars
        area, count = float(exact[0].area()), len(exact[0].decompose())
        for _ in range(6):
            a, c = seen(now)
            lost = _filled_openings(exact, now, h)
            if abs(a - area) <= 0.02 * area and c == count and not lost or len(now[0]) > MAX_NODES:
                break
            h /= 1.4
            now = middle_surface(spec, st, h)
        now[2]["unseen"] = bool(_filled_openings(exact, now, h))
        return now
    fine = _finest_cut(spec, st, now[0], h)
    if fine < h:                                                                  # a hole narrower than the grid lies between its points and would not be seen at all
        h = max(fine, h * math.sqrt(len(now[0]) / MAX_NODES))
        now = middle_surface(spec, st, h)
    now[2]["unseen"] = fine < 0.99 * h
    for _ in range(5):
        h /= 1.6
        finer = middle_surface(spec, st, h)
        finer[2]["unseen"] = fine < 0.99 * h
        (a0, c0), (a1, c1) = seen(now), seen(finer)
        if abs(a1 - a0) <= 0.02 * a1 and c0 == c1 or len(finer[0]) > MAX_NODES:
            return now
        now = finer
    return now


def _cut_grid(a: np.ndarray, b: np.ndarray, level: Any) -> Tuple[np.ndarray, np.ndarray]:
    """Triangles on the grid lines a x b where `level` < 0. Points near the edge are moved onto it, the rest is cut, so the edge is clean."""
    A, B = np.meshgrid(a, b, indexing="ij")
    uv = np.c_[A.ravel(), B.ravel()]
    f = level(uv[:, 0], uv[:, 1])
    n, m = len(a), len(b)
    at = np.arange(n * m).reshape(n, m)
    q = np.stack([at[:-1, :-1], at[1:, :-1], at[1:, 1:], at[:-1, 1:]], -1).reshape(-1, 4)
    flip = (np.add.outer(np.arange(n - 1), np.arange(m - 1)) % 2).ravel().astype(bool)
    tri = np.vstack([q[~flip][:, [0, 1, 2]], q[~flip][:, [0, 2, 3]], q[flip][:, [0, 1, 3]], q[flip][:, [1, 2, 3]]])
    edges = np.unique(np.sort(np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), 1), axis=0)
    cross = edges[(f[edges[:, 0]] < 0) != (f[edges[:, 1]] < 0)]

    def zero(e: np.ndarray) -> np.ndarray:                                       # where the level is zero on every edge
        lo, hi = np.zeros(len(e)), np.ones(len(e))
        p, d = uv0[e[:, 0]], uv0[e[:, 1]] - uv0[e[:, 0]]
        neg = f[e[:, 0]] < 0
        for _ in range(14):
            mid = 0.5 * (lo + hi)
            g = level(*(p + mid[:, None] * d).T) < 0
            lo, hi = np.where(g == neg, mid, lo), np.where(g == neg, hi, mid)
        return 0.5 * (lo + hi)

    uv0 = uv.copy()
    if len(cross):
        s = zero(cross)
        best = np.full(len(uv), 0.34)                                            # snap: the nearer point goes to the edge
        for col, r in ((0, s), (1, 1.0 - s)):
            order = np.argsort(-r)
            i, r_, p = cross[order, col], r[order], (uv0[cross[:, 0]] + s[:, None] * (uv0[cross[:, 1]] - uv0[cross[:, 0]]))[order]
            ok = r_ < best[i]
            i, r_, p = i[ok], r_[ok], p[ok]
            uv[i], f[i], best[i] = p, 0.0, r_                                    # sorted from far to near: the nearest one stays
    neg, pos = f < 0, f > 0
    keep = tri[(neg[tri].any(1)) & ~(pos[tri].any(1))]
    mixed = tri[neg[tri].any(1) & pos[tri].any(1)]
    if not len(mixed):
        return _packed(uv, keep)
    uv0 = uv.copy()
    e = np.sort(np.vstack([mixed[:, [0, 1]], mixed[:, [1, 2]], mixed[:, [2, 0]]]), 1)
    e = np.unique(e[(neg[e[:, 0]] & pos[e[:, 1]]) | (pos[e[:, 0]] & neg[e[:, 1]])], axis=0)
    s = zero(e)
    new = {(int(i), int(j)): len(uv) + k for k, (i, j) in enumerate(e)}
    uv = np.vstack([uv, uv0[e[:, 0]] + s[:, None] * (uv0[e[:, 1]] - uv0[e[:, 0]])])
    more = []
    for t in mixed.tolist():
        ring: List[int] = []
        for i, j in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            if not pos[i]:
                ring.append(i)
            c = new.get((min(i, j), max(i, j)))
            if c is not None:
                ring.append(c)
        more += [[ring[0], ring[k], ring[k + 1]] for k in range(1, len(ring) - 1)]
    return _packed(uv, np.vstack([keep, np.array(more, np.int64).reshape(-1, 3)]))


def _packed(uv: np.ndarray, tri: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    p = uv[tri]
    size = np.abs((p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1]) - (p[:, 1, 1] - p[:, 0, 1]) * (p[:, 2, 0] - p[:, 0, 0]))
    tri = tri[size > 1e-9 * max(float(size.max()), 1e-300)] if len(tri) else tri
    used, back = np.unique(tri, return_inverse=True)
    return uv[used], back.reshape(-1, 3)


# ------------------------------------------------------------------ the body
def stand_in(spec: Any) -> Any:
    """Copy of the project for the usual body grid: bars alone, thick enough for that grid. `body` replaces what comes out of it."""
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    voxel_mm = estimate_solver_voxel_mm(spec)
    out = spec.model_copy(deep=True)
    out.strokes = [st.model_copy(deep=True, update={"radius_start": max(st.radius_start, 1.3 * voxel_mm), "radius_end": max(st.radius_end, 1.3 * voxel_mm)}) for st in spec.strokes if st.kind in ("spine", "ring")]
    return out


def _layer(spec: Any, st: Any, h: float, lo: float, hi: float) -> Any:
    """The space between two offsets from the middle surface of a sheet, as a closed body (manifold3d). A roof is offset upwards."""
    import trimesh

    from biotopo.engine.precision import trimesh_to_manifold

    flat = _section(spec, st)
    if flat is not None:                                                          # a railing keeps every post down to the stairs, however coarse the grid is
        out, o, u, v = flat
        n = np.cross(u, v)
        return out.extrude(hi - lo).transform(np.c_[u, v, n, o + lo * n])
    p, tri, _ = settled_surface(spec, st, h)
    m = trimesh.Trimesh(p, tri, process=False)
    trimesh.repair.fix_winding(m)
    normal = np.zeros_like(p)
    for c in range(3):
        np.add.at(normal, m.faces[:, c], np.cross(m.triangles[:, 1] - m.triangles[:, 0], m.triangles[:, 2] - m.triangles[:, 0]))
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-300)
    f = m.faces
    if st.kind == "shell" and float(normal[:, 2].mean()) < 0.0:
        normal, f = -normal, f[:, ::-1]
    n = len(p)
    e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    _, first, count = np.unique(np.sort(e, 1), axis=0, return_index=True, return_counts=True)
    rim = e[first[count == 1]]
    faces = np.vstack([f, f[:, ::-1] + n, np.c_[rim[:, 1], rim[:, 0], rim[:, 0] + n], np.c_[rim[:, 1], rim[:, 0] + n, rim[:, 1] + n]])
    man = trimesh_to_manifold(trimesh.Trimesh(np.vstack([p + hi * normal, p + lo * normal]), faces, process=False))
    if man is None:
        raise Unsupported(f"nie udało się zamknąć bryły części „{st.name}”", f"the body of “{st.name}” could not be closed")
    return man


def solid_of(spec: Any, st: Any, h: float) -> Any:
    """The sheet as a closed body (manifold3d) of its real thickness."""
    half = 0.5 * thickness_of(st)
    return _layer(spec, st, h, -half, half)


def _over_roofs(spec: Any, reach: float, h: float) -> List[Tuple[Any, Any]]:
    """The space over every roof up to `reach`, and its top layer."""
    return [(_layer(spec, roof, h, 0.0, reach), _layer(spec, roof, h, 0.98 * reach, reach)) for roof in spec.strokes if roof.kind == "shell"]


def _under_roofs(spec: Any, part: Any, reach: float, h: float, spaces: Optional[List[Tuple[Any, Any]]] = None) -> Any:
    """`part` (a wall, the bars) without the corners that stand out above a roof: the square top of a wall under a sloping roof, the head
    of a column. Whatever goes on further than `reach` above the roof is meant to (a mast, the next storey) and stays."""
    for space, top in _over_roofs(spec, reach, h) if spaces is None else spaces:
        over = part ^ space
        if over.is_empty():
            continue
        for piece in over.decompose():
            if (piece ^ top).is_empty():
                part = part - piece
    return part


CRUMB_L = 1.0               # litres of the real building: a smaller loose piece is a leftover of cutting, not a part
# How much of its thickness every part of the finished body has, whole and everywhere: the largest of these shares that fits in it. The first one is
# "all of it" (rounding of numbers); below the last one the project does not describe the body.
LEVELS = (0.998, 0.99, 0.98, 0.97, 0.96, 0.94, 0.92, 0.90, 0.875, 0.85)
HAIR = 5e-4                 # of the cell of a sheet: 0.1 mm of the real thing in a hall of 40 m
SIDES = 32                  # of the round section of a bar


def _tube(points: np.ndarray, radii: np.ndarray) -> Any:
    """A bar as a closed body whose every section holds the whole circle of its radius (manifold3d); no grid takes anything from it."""
    import trimesh

    from biotopo.engine.precision import trimesh_to_manifold

    keep = [0]
    for i in range(1, len(points)):
        if np.linalg.norm(points[i] - points[keep[-1]]) > 0.5 * radii[i]:
            keep.append(i)
    keep = [*keep[:-1], len(points) - 1] if len(keep) > 1 else [0, len(points) - 1]
    p, r = points[keep], radii[keep] / math.cos(math.pi / SIDES)
    t = np.gradient(p, axis=0)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-300)
    u, turn = np.cross(t[0], [0.0, 0.0, 1.0] if abs(t[0][2]) < 0.9 else [1.0, 0.0, 0.0]), 2.0 * np.pi * np.arange(SIDES) / SIDES
    rings = []
    for q, along, size in zip(p, t, r):
        u = u - (u @ along) * along
        u /= np.linalg.norm(u)
        rings.append(q + size * (np.cos(turn)[:, None] * u + np.sin(turn)[:, None] * np.cross(along, u)))
    n, m = SIDES, len(p)
    a, b, o = np.arange(n), (np.arange(n) + 1) % n, np.zeros(n, int)
    faces = [np.c_[o + m * n, b, a], np.c_[o + m * n + 1, (m - 1) * n + a, (m - 1) * n + b]]
    for k in range(m - 1):
        faces += [np.c_[k * n + a, k * n + b, (k + 1) * n + b], np.c_[k * n + a, (k + 1) * n + b, (k + 1) * n + a]]
    man = trimesh_to_manifold(trimesh.Trimesh(np.vstack([*rings, p[:1], p[-1:]]), np.vstack(faces), process=False))
    if man is None:
        raise Unsupported("nie udało się zamknąć bryły pręta", "the body of a bar could not be closed")
    return man


def _bars(spec: Any) -> List[Any]:
    return [st for st in spec.strokes if st.kind not in ("cutout", *SHEETS)]


def _bar_core(spec: Any, st: Any, share: float) -> Any:
    p, r = bar_axis(spec, st)
    return _tube(p, share * r) if len(p) > 1 and float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) > 1e-3 else None


def _lacks(part: Any, whole: Any, size: float, least: float, rim: Optional[cKDTree] = None, enough: float = math.inf) -> List[Tuple[float, np.ndarray, Any]]:
    """(length, box, piece) of every place where `part` is not in the body, the longest first. A slit counts by the length it cuts, however narrow;
    `size`: thickness of the part, `least`: mean width from which it is a cut; the twisted faces round a window leave films of a thousandth of a
    millimetre. With more than `enough` of length found the rest is not looked at."""
    found, out, total = [], [], 0.0
    for p, f, b, volume in _pieces(part - whole):
        long = float((b[1] - b[0]).max())
        if volume > least * size * long:
            found.append((long, b, (p, f)))
    for q in sorted(found, key=lambda q: -q[0]):
        if rim is not None and _at_rim(q[2], rim, size):
            continue
        out.append(q)
        total += q[0]
        if total > enough:
            break
    return out


def _pieces(man: Any) -> List[Tuple[np.ndarray, np.ndarray, np.ndarray, float]]:
    """(points, triangles, box, volume) of every separate piece. `decompose` of manifold3d takes minutes for thousands of films along the bars of an old body."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    if man.is_empty():
        return []
    m = man.to_mesh()
    p, f = np.asarray(m.vert_properties, float)[:, :3], np.asarray(m.tri_verts, int)
    if len(m.merge_from_vert):
        same = np.arange(len(p))
        same[np.asarray(m.merge_from_vert, int)] = np.asarray(m.merge_to_vert, int)
        f = same[f]
    who = connected_components(coo_matrix((np.ones(2 * len(f), np.int8), (np.r_[f[:, 0], f[:, 1]], np.r_[f[:, 1], f[:, 2]])), shape=(len(p), len(p))), directed=False)[1][f[:, 0]]
    order = np.argsort(who, kind="stable")
    out = []
    for some in np.split(f[order], np.flatnonzero(np.diff(who[order])) + 1):
        used, at = np.unique(some, return_inverse=True)
        x, t = p[used], at.reshape(-1, 3)
        q = (x - x[0])[t]
        out.append((x, t, np.array([x.min(0), x.max(0)]), float(np.einsum("ij,ij->i", q[:, 0], np.cross(q[:, 1], q[:, 2])).sum()) / 6.0))
    return out


def _rim(spec: Any, st: Any, h: float) -> Optional[cKDTree]:
    """Points along the free edges of a sheet, round its windows too; a flat railing has the same edges on every grid and needs none."""
    if _section(spec, st) is not None:
        return None
    p, f, _ = settled_surface(spec, st, h)
    e = np.sort(np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), 1)
    one, count = np.unique(e, axis=0, return_counts=True)
    return cKDTree(_along(p, one[count == 1], 0.2 * thickness_of(st)))


def _along(p: np.ndarray, edges: np.ndarray, step: float) -> np.ndarray:
    """Points on these edges, no further apart than `step`."""
    a, d = p[edges[:, 0]], p[edges[:, 1]] - p[edges[:, 0]]
    n = np.ceil(np.linalg.norm(d, axis=1) / step).astype(int) + 1
    k = np.repeat(np.arange(len(n)), n)
    t = (np.arange(len(k)) - np.repeat(np.cumsum(n) - n, n)) / np.maximum(n[k] - 1, 1)
    return a[k] + t[:, None] * d[k]


def _at_rim(piece: Any, rim: cKDTree, t: float) -> bool:
    """Does the whole of this place lie at a free edge, nearer than half the thickness? The edge face leans a little otherwise on every grid. A cut
    from one edge to another is further away in its middle."""
    p, f = piece
    near = math.hypot(0.5, 0.5) * t
    if (rim.query(p)[0] > near).any():                                             # its corners alone tell it for almost all
        return False
    return bool((rim.query(_along(p, np.unique(np.sort(np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), 1), axis=0), 0.2 * t))[0] <= near).all())


def _largest(lost: Any) -> Tuple[float, List[Tuple[float, np.ndarray, Any]]]:
    """(the largest of LEVELS at which `lost` finds nothing, []), or (the last of them, what is lost even there)."""
    if not lost(LEVELS[0]):
        return LEVELS[0], []
    left = lost(LEVELS[-1])
    if left:
        return LEVELS[-1], left
    a, b = 0, len(LEVELS) - 1                                                      # lost at a, nothing lost at b
    while b - a > 1:
        m = (a + b) // 2
        a, b = (m, b) if lost(LEVELS[m]) else (a, m)
    return LEVELS[b], []


def _exact_solid(mesh: Any) -> Any:
    """The body for measuring, in double precision. Read in single precision the library tidies tiny edges and takes slivers off a thin roof,
    which were then told as cuts that the body does not have."""
    import manifold3d as mf

    try:
        man = mf.Manifold(mf.Mesh64(np.asarray(mesh.vertices, np.float64), np.asarray(mesh.faces, np.uint64)))
    except Exception:  # noqa: BLE001                                              # the usual way repairs what this one refuses
        return None
    return man if man.status() == mf.Error.NoError and not man.is_empty() else None


def as_built(spec: Any, mesh: Any, h: Optional[float] = None, bars: bool = True) -> Dict[str, Any]:
    """What the finished body really has of every part of the project, since the check counts with the sections of the project.

    `share`: {name: part of the radius or thickness that the body has everywhere}, only where it is not all of it; `gaps`: sheets cut through or
    thinner than the last of LEVELS; `necks`: the same for bars. Holes of a sheet that are together shorter than its thickness are left out."""
    from biotopo.engine.precision import trimesh_to_manifold
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    whole, out = _exact_solid(mesh) or trimesh_to_manifold(mesh), {"share": {}, "gaps": [], "necks": []}
    if whole is None:
        return out                                                               # an open body is told on its own
    voxel, scale = estimate_solver_voxel_mm(spec), float(spec.loads.model_scale)
    h, floor = h or float(mesh.metadata.get("sheet_step_mm") or 1.2 * voxel), float(mesh.bounds[0][2])
    cut = lambda q: q.trim_by_plane([0.0, 0.0, 1.0], floor) if spec.bionic.flat_base_cut else q                                                    # noqa: E731
    for st in (q for q in spec.strokes if q.kind in SHEETS):
        check_cancelled()
        t = thickness_of(st)
        above, rim = _over_roofs(spec, 2.0 * t, h) if st.kind == "wall" else [], _rim(spec, st, h)

        def lost(share: float) -> List[Tuple[float, np.ndarray, Any]]:
            part = _layer(spec, st, h, -0.5 * share * t, 0.5 * share * t)
            gone = _lacks(cut(_under_roofs(spec, part, 2.0 * t, h, above)), whole, t, HAIR * h, rim, math.inf if share == LEVELS[-1] else t)      # the same corners as in the body
            return gone if sum(q[0] for q in gone) > t else []

        share, left = _largest(lost)
        if share < LEVELS[0]:
            out["share"][st.name] = share
        for long, b, _x in left:
            size = sorted((float(v) for v in b[1] - b[0]), reverse=True)[:2]
            area = float(np.prod(size))
            cells = max(1, int(round(area / h ** 2)))
            out["gaps"].append({"stroke": st.name, "surface": st.name, "type": "otoczona", "area_mm2": round(area, 2), "area_m2": round(area * scale ** 2 * 1e-6, 4), "center_mm": [round(float(v), 1) for v in b.mean(0)],
                                "extent_mm": [round(v, 2) for v in size], "enclosed": True, "cells": cells, "wide_cells": cells})
    out["gaps"].sort(key=lambda q: -q["extent_mm"][0])
    if not bars:
        return out
    rods = _bars(spec)
    reach = 2.0 * max(max(float(st.radius_start), float(st.radius_end)) for st in rods)
    spaces = _over_roofs(spec, reach, h)

    def cores(some: Sequence[Any], share: float) -> Any:
        from manifold3d import Manifold, OpType

        parts = [q for q in (_bar_core(spec, st, share) for st in some) if q is not None]
        return cut(_under_roofs(spec, Manifold.batch_boolean(parts, OpType.Add) if len(parts) > 1 else parts[0], reach, h, spaces)) if parts else None

    def pits(some: Sequence[Any], share: float) -> List[Tuple[float, np.ndarray, Any]]:
        part, thin = cores(some, share), min(min(float(st.radius_start), float(st.radius_end)) for st in some)
        return [] if part is None else [q for q in _lacks(part, whole, thin, HAIR * h) if q[0] > 0.15 * thin]                # smaller pits change no section

    axes = {}
    for st in rods:
        p, r = bar_axis(spec, st)
        if len(p) > 1:
            axes[st.name] = (cKDTree(p), r, p.min(0) - r.max(), p.max(0) + r.max(), float(np.linalg.norm(np.diff(p, axis=0), axis=1).max()))

    def of(some: Sequence[Any], box: np.ndarray, piece: Any, share: float, known: Any = ()) -> List[str]:
        """Bars that this place belongs to: at a joint to each of them. Nobody's place is everybody's. Nothing is measured where all that can be told is `known`."""
        about = [st.name for st in some if st.name in axes and (axes[st.name][2] <= box[1]).all() and (axes[st.name][3] >= box[0]).all()]
        if about and all(q in known for q in about):
            return []
        x, found = piece[0], []
        for name in about:
            tree, r, _lo, _hi, step = axes[name]
            d, k = tree.query(x)
            if (d <= np.hypot(1.05 * share * r[k], 0.5 * step)).any():
                found.append(name)
        return found or [st.name for st in some]

    open_ = list(rods)                                                   # one cut for all bars at every level, as a rule only the first: a body that the program has just made has all of them
    for level, share in enumerate(LEVELS):
        check_cancelled()
        left = pits(open_, share)
        bad: set = set()
        for _long, b, piece in left:
            bad.update(of(open_, b, piece, share, bad))
        for st in open_:
            if st.name not in bad and level:
                out["share"][st.name] = share
        open_ = [st for st in open_ if st.name in bad]
        if not open_:
            return out
    out["share"].update({st.name: LEVELS[-1] for st in open_})
    out["necks"] = [{"stroke": of(open_, b, piece, LEVELS[-1])[0], "center_mm": [round(float(v), 1) for v in b.mean(0)]} for _long, b, piece in left]
    return out


def holes(spec: Any, mesh: Any, h: Optional[float] = None) -> List[Dict[str, Any]]:
    """Places where a sheet of the project is missing in the body, the longest first. The grid of `geometry_audit` has cells thicker than
    these sheets and told holes in a whole roof, so the body itself is cut out of every sheet."""
    return as_built(spec, mesh, h, bars=False)["gaps"]


def _with_shares(spec: Any, share: Dict[str, float]) -> Any:
    """The project with the sections that the body really has."""
    if not share:
        return spec
    from biotopo.engine.thin_rounds import _with

    size = {}
    for st in spec.strokes:
        if st.name in share:
            size[st.name] = tuple(share[st.name] * v for v in ((float(st.radius_start), float(st.radius_end)) if st.kind == "spine" else (thickness_of(st),) * 2))
    return _with(spec, size)


def _bars_solid(spec: Any, voxel_mm: float) -> Any:
    """The round bars as one smooth body, on a grid that follows their own thickness and exists only around them, and in it every bar whole."""
    import trimesh

    from biotopo.engine import topo_solver as ts
    from biotopo.engine.precision import trimesh_to_manifold
    from biotopo.engine.sparse_block_sdf import extract_sdf_mesh

    from biotopo.engine.purpose import fillet

    round_ = 0.8 * fillet(spec)
    if getattr(spec.bionic, "joint_blend_mm", None) is not None and float(spec.bionic.joint_blend_mm) > 4.2:
        from biotopo.engine.rounds import MOST_ROUND

        round_ *= min(MOST_ROUND, max(1.0, float(spec.bionic.joint_blend_mm) / 4.2))
    a, b, ra, rb, who = [], [], [], [], []
    for k, st in enumerate(q for q in spec.strokes if q.kind not in ("cutout", *SHEETS)):
        if not _round(st):
            raise Unsupported(f"„{st.name}”: tylko okrągłe pręty", f"“{st.name}”: only round bars")
        p, r = bar_axis(spec, st)
        keep = np.r_[True, np.linalg.norm(np.diff(p, axis=0), axis=1) > 1e-6]
        p, r = p[keep], r[keep]
        if len(p) < 2:
            continue
        a.append(p[:-1]), b.append(p[1:]), ra.append(r[:-1]), rb.append(r[1:]), who.append(np.full(len(p) - 1, k))
    A, B, RA, RB, W = np.vstack(a), np.vstack(b), np.concatenate(ra), np.concatenate(rb), np.concatenate(who)
    AB, L2 = B - A, np.einsum("ij,ij->i", B - A, B - A)
    size = np.floor(np.log2(np.maximum(RA, RB) / float(np.maximum(RA, RB).min())) + 1e-9).astype(int)
    trees = [(ids, cKDTree(0.5 * (A[ids] + B[ids])), min(12, len(ids))) for ids in (np.flatnonzero(size == c) for c in np.unique(size))]      # thick and thin bars apart: many thin roots near a point must not hide the trunk it lies in
    near = sum(n for _i, _t, n in trees)

    def far(q: np.ndarray) -> np.ndarray:
        out = np.empty(len(q), np.float32)
        for i0 in range(0, len(q), 100_000):
            x = np.asarray(q[i0:i0 + 100_000], float)
            i = np.hstack([ids[t.query(x, k=n, workers=4)[1].reshape(len(x), n)] for ids, t, n in trees])
            t = np.clip(np.einsum("ijk,ijk->ij", x[:, None] - A[i], AB[i]) / L2[i], 0.0, 1.0)
            r = RA[i] + t * (RB[i] - RA[i])
            d = np.linalg.norm(x[:, None] - A[i] - t[..., None] * AB[i], axis=2) - r
            rows, first = np.arange(len(x)), d.argmin(1)
            d1, r1 = d[rows, first], r[rows, first]
            d[W[i] == W[i[rows, first]][:, None]] = 1e6                          # the nearest place of another bar: a small fillet between the two
            other = d.argmin(1)
            k = round_ * np.minimum(r1, r[rows, other])
            out[i0:i0 + 100_000] = d1 - np.maximum(k - np.abs(d[rows, other] - d1), 0.0) ** 2 / (4.0 * k)
        return out

    thin = float(min(RA.min(), RB.min()))
    lo, hi = np.minimum(A - RA[:, None], B - RB[:, None]).min(0), np.maximum(A + RA[:, None], B + RB[:, None]).max(0)
    step = float(np.clip(thin / 1.6, float((hi - lo).max()) / 1400.0, voxel_mm))
    axes = [np.arange(l - 2.5 * step, u + 3.5 * step, step) for l, u in zip(lo, hi)]
    v, f, _ = extract_sdf_mesh(far, *axes, use_sparse=True, guard=False)
    m = trimesh.Trimesh(v, f, process=True)
    if m.volume < 0:
        m.invert()
    man = trimesh_to_manifold(m)
    if man is None:
        raise Unsupported("bryła prętów nie jest szczelna", "the body of the bars is not closed")
    from manifold3d import Manifold, OpType

    whole = [q for q in (_bar_core(spec, st, 1.0) for st in _bars(spec)) if q is not None]
    return Manifold.batch_boolean([man, *whole], OpType.Add)                       # flat triangles of the grid lie inside a round bar and took some of its section


def bar_axis(spec: Any, st: Any) -> Tuple[np.ndarray, np.ndarray]:
    """(points, radii) of the axis of a round bar, for the body and for the check alike.

    A rib drawn along a roof is lowered until its back is level with the outer face, so nothing stands out above the roof. It then still shares
    with the sheet its whole thickness. A bar further off than twice its radius (for thin bars: seven thicknesses of the roof) stays where the project has it; between, it is led over smoothly."""
    from scipy.ndimage import map_coordinates

    from biotopo.engine import topo_solver as ts

    smp = ts._stroke_samples(st)
    p, r = np.array([q[0] for q in smp], float), np.array([q[1] for q in smp], float)
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    if len(p) < 2 or s[-1] < 1e-3:
        return p, r
    u = np.linspace(0.0, s[-1], max(2, int(math.ceil(s[-1] / 4.0)) + 1))
    p, r = np.stack([np.interp(u, s, p[:, c]) for c in range(3)], 1), np.interp(u, s, r)
    for roof in (q for q in spec.strokes if q.kind == "shell"):
        g, raw = roof.shell_data.get("grid") or {}, roof.shell_data.get("z_mid_mm") or []
        z = np.array([[np.nan if v is None else float(v) for v in row] for row in raw], float)
        if z.ndim != 2 or min(z.shape) < 3:
            continue
        step, x0, y0, half = float(g.get("h_mm", 1.0)), float(g.get("x0_mm", 0.0)), float(g.get("y0_mm", 0.0)), 0.5 * thickness_of(roof)
        zf = _smooth_heights(z)
        gx, gy = np.gradient(zf, step)
        top = np.array(z.shape, float)[:, None] - 1.0
        for _ in range(3):                                                        # the surface is curved: measured again from the moved place
            at = np.array([(p[:, 0] - x0) / step, (p[:, 1] - y0) / step])
            inside = np.clip(at, 0.0, top)
            beyond = np.linalg.norm(at - inside, axis=0) * step
            a, b = (map_coordinates(q, inside, order=1, mode="nearest") for q in (gx, gy))
            n = np.c_[-a, -b, np.ones(len(p))] / np.sqrt(1.0 + a * a + b * b)[:, None]
            d = (p[:, 2] - map_coordinates(zf, inside, order=3, mode="nearest")) * n[:, 2]                 # height of the axis over the middle surface
            sink = np.maximum(r - half, 0.0)
            wide = np.maximum(r, 7.0 * half)                                       # a rib that got slimmer still belongs to its roof, also at the edge
            near = np.clip(2.0 - np.abs(d) / wide, 0.0, 1.0) * np.clip(1.0 - beyond / wide, 0.0, 1.0)
            p = p - np.where(d > -sink, near * (d + sink), 0.0)[:, None] * n                               # only downwards
    return p, r


def _round(st: Any) -> bool:
    from biotopo.engine.topo_solver import has_explicit_section

    return st.kind == "spine" and not has_explicit_section(st) and abs(float(st.flatten_y) - 1.0) <= 0.02 and abs(float(st.flatten_z) - 1.0) <= 0.02


def body(spec: Any, voxel_mm: float) -> Any:
    """The whole building at its real thicknesses: bars and sheets of the project, one closed body."""
    from biotopo.engine.precision import manifold_to_trimesh, zone_to_manifold

    h = 1.2 * voxel_mm
    thick = max(2.0 * max(float(st.radius_start), float(st.radius_end)) for st in spec.strokes if st.kind not in ("cutout", *SHEETS))
    man = _under_roofs(spec, _bars_solid(spec, voxel_mm), thick, h)
    for st in spec.strokes:
        if st.kind in SHEETS:
            check_cancelled()
            part = solid_of(spec, st, h)
            man = man + (_under_roofs(spec, part, 2.0 * thickness_of(st), h) if st.kind == "wall" else part)
    for z in spec.zones:
        if z.role == "load" and bool(getattr(z, "add_solid_boss", True)):
            man = man + zone_to_manifold(z, use_hole=False)
    if bool(getattr(spec.bionic, "flat_base_cut", False)):
        feet = [float(z.center[2]) - (0.5 * float(z.height) if z.shape != "sphere" else float(z.radius)) for z in spec.zones if z.role in ("anchor", "ground_contact")]
        if feet:
            man = man.trim_by_plane([0.0, 0.0, 1.0], min(feet))
    pieces = man.decompose()
    if len(pieces) > 1:                                                           # cutting surfaces that nearly touch leaves dust; a real loose part stays and is told (`pieces_notice`)
        least = CRUMB_L * 1e6 / float(spec.loads.model_scale) ** 3
        man = type(man).compose([p for p in pieces if p.volume() > least] or [max(pieces, key=lambda p: p.volume())])
    out = manifold_to_trimesh(man)
    out.metadata["sheet_step_mm"] = h                                             # `as_built` measures the sheets on the triangles they were made of
    return out


def loose_pieces(spec: Any, mesh: Any) -> List[Tuple[float, np.ndarray, np.ndarray]]:
    """(volume in litres of the real building, middle) of every piece of the body beside the largest one, the largest first."""
    parts = [q for q in mesh.split(only_watertight=False) if float(q.volume) > 0.0]
    parts.sort(key=lambda q: -float(q.volume))
    k = float(spec.loads.model_scale) ** 3 * 1e-6
    return [(float(q.volume) * k, q.bounds.mean(0)) for q in parts[1:] if float(q.volume) * k > CRUMB_L]


def pieces_notice(spec: Any, mesh: Any) -> Optional[Dict[str, Any]]:
    loose = loose_pieces(spec, mesh)
    if not loose:
        return None
    size = lambda v: f"{v / 1000.0:.2g} m³" if v >= 100.0 else f"{v:.2g} l"                                                                        # noqa: E731
    at = ", ".join(str(int(round(v))) for v in loose[0][1])
    return notice("loose_pieces", f"Budynek nie jest w jednym kawałku. Oderwanych części: {len(loose)}, największa ma {pl_num(size(loose[0][0]))} w prawdziwym obiekcie i leży koło [{at}] mm. Przysuń ją do sąsiedniej tak, żeby na siebie zachodziły.",
                  f"The building is not in one piece. Detached parts: {len(loose)}, the largest has {size(loose[0][0])} in the real object and lies near [{at}] mm. Move it so that it overlaps its neighbour.")


# ------------------------------------------------------------------ the model of the check
def _own_shares(bars: Sequence[Dict[str, Any]]) -> List[np.ndarray]:
    """What part of the section of every beam no thicker bar beside it already has (of two equal ones the first keeps all). Bars that cross at a
    larger angle share only their joint, which is stiff in the real thing too, so nothing is taken from them."""
    out = []
    boxes = [(b["pts"].min(0) - b["r"].max(), b["pts"].max(0) + b["r"].max()) for b in bars]
    for j, b in enumerate(bars):
        p, r = 0.5 * (b["pts"][1:] + b["pts"][:-1]), 0.5 * (b["r"][1:] + b["r"][:-1])
        way = np.diff(b["pts"], axis=0)
        way /= np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-300)
        own, size = np.ones(len(p)), (-round(float(b["r"].mean()), 6), j)
        for i, a in enumerate(bars):
            if i == j or (-round(float(a["r"].mean()), 6), i) > size or (boxes[i][0] > boxes[j][1]).any() or (boxes[j][0] > boxes[i][1]).any():
                continue
            e = np.diff(a["pts"], axis=0)
            _, k = cKDTree(0.5 * (a["pts"][1:] + a["pts"][:-1])).query(p, k=min(3, len(e)))
            k = k.reshape(len(p), -1)
            t = np.clip(np.einsum("nkj,nkj->nk", p[:, None] - a["pts"][k], e[k]) / np.maximum(np.einsum("nkj,nkj->nk", e[k], e[k]), 1e-300), 0.0, 1.0)
            off = np.linalg.norm(p[:, None] - a["pts"][k] - t[..., None] * e[k], axis=2)
            best = off.argmin(1)
            row = np.arange(len(p))
            k, d = k[row, best], off[row, best]
            R = 0.5 * (a["r"][k] + a["r"][k + 1])
            along = np.abs(np.einsum("ij,ij->i", way, e[k])) / np.maximum(np.linalg.norm(e[k], axis=1), 1e-300) > 0.7
            own *= np.where(along, 1.0 - _covered(d, r, R), 1.0)
        out.append(own)
    return out


def _covered(d: np.ndarray, r: np.ndarray, R: np.ndarray) -> np.ndarray:
    """Part of a circle of radius r that lies in a circle of radius R at the distance d."""
    safe = np.clip(d, 1e-9, None)
    a = np.clip((safe ** 2 + r ** 2 - R ** 2) / (2.0 * safe * r), -1.0, 1.0)
    b = np.clip((safe ** 2 + R ** 2 - r ** 2) / (2.0 * safe * R), -1.0, 1.0)
    lens = r ** 2 * np.arccos(a) + R ** 2 * np.arccos(b) - 0.5 * np.sqrt(np.maximum((-d + r + R) * (d + r - R) * (d - r + R) * (d + r + R), 0.0))
    return np.where(d >= r + R, 0.0, np.where(d <= np.abs(R - r), np.minimum(1.0, (R / r) ** 2), np.clip(lens / (np.pi * r ** 2), 0.0, 1.0)))


class _Skin:
    """Sheets and bars of the project as finite elements. Positions `at` in model mm, `model` in real mm."""

    def __init__(self, spec: Any, h: float, scale: float, E: float, nu: float, floor: float):
        from biotopo.engine import topo_solver as ts

        self.h, self.scale = h, scale
        self.model = M = Model(E, nu)
        self.sheets: List[Dict[str, Any]] = []
        self.bars: List[Dict[str, Any]] = []
        self.unseen: List[str] = []
        order = sorted((st for st in spec.strokes if st.kind in SHEETS), key=lambda st: ("shell", "wall", "plate").index(st.kind))
        for st in order:
            p, tri, facts = settled_surface(spec, st, h)
            self.unseen += [st.name] if facts.get("unseen") else []
            tri = tri[p[tri][:, :, 2].mean(1) >= floor - 1e-6] if spec.bionic.flat_base_cut else tri
            used, back = np.unique(tri, return_inverse=True)
            p, tri = p[used], back.reshape(-1, 3)
            n0 = len(M.tri)
            ids = M.add_sheet(p * scale, tri, thickness_of(st) * scale)
            self.sheets.append({"st": st, "ids": ids, "tri": np.arange(n0, len(M.tri)), "t": thickness_of(st), "radius": facts["radius_mm"], "pts": p, "faces": tri})
        reach = float(max(spec.bounding_box_mm))
        for st in spec.strokes:
            if st.kind in ("cutout", *SHEETS):
                continue
            if not _round(st):
                raise Unsupported(f"„{st.name}”: tylko okrągłe pręty", f"“{st.name}”: only round bars")
            q, r = bar_axis(spec, st)
            if len(q) < 2:
                continue
            if spec.bionic.flat_base_cut and (q[:, 2] >= floor - 0.5 * r).sum() >= 2:
                keep = q[:, 2] >= floor - 0.5 * r
                q, r = q[keep], r[keep]
            s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
            if s[-1] < 1e-3:
                continue
            step = max(0.9 * float(r.min()), reach / 450.0)                       # by the bar alone: with a step that follows the sheets the points at a joint fell differently on every grid, and so did its stress
            u = np.linspace(0.0, s[-1], max(3, int(math.ceil(s[-1] / step)) + 1))
            q = np.stack([np.interp(u, s, q[:, c]) for c in range(3)], 1)
            r = np.interp(u, s, r)
            self.bars.append({"st": st, "r": r, "pts": q})
        for b, own in zip(self.bars, _own_shares(self.bars)):
            n0 = len(M.bar)
            b["ids"] = M.add_bar(b["pts"] * scale, b["r"] * scale, own)
            b["bar"] = np.arange(n0, len(M.bar))
        self.at = M.xyz / scale
        self.held = np.zeros(len(self.at), bool)

    def support(self, zones: Sequence[Any], margin: float) -> List[Tuple[Any, np.ndarray]]:
        from biotopo.engine.topo_solver import zone_sdf

        self.fixed: List[int] = []
        out = []
        for z in zones:
            near = zone_sdf(self.at[:, 0], self.at[:, 1], self.at[:, 2], z)
            n = np.flatnonzero(near <= margin)
            axes = str(getattr(z, "fixed_dofs", None) or "xyz")
            stiff, take = np.zeros(len(self.at), bool), np.zeros(len(self.at), bool)
            for part in [*self.sheets, *self.bars]:
                ids = np.intersect1d(part["ids"], n)
                if not len(ids):
                    continue
                ids = ids[near[ids] <= max(0.75, float(near[ids].min()) + 0.1)]    # what lies in the zone, not a cell further: that would make the post shorter and hide its foot
                if set(axes) == set("xyz") and self._whole_section(part, z):       # held over its whole section, a part does not turn either
                    stiff[ids] = take[ids] = True
                elif "r" in part:                                                  # a bar held inside its section only: a hinge at one point, two of them would clamp it again
                    take[ids[int(np.argmin(near[ids]))]] = True
                else:
                    take[ids] = True
            n = np.flatnonzero(take)
            self.fixed += [6 * i + "xyz".index(a) for i in n.tolist() for a in axes]
            self.fixed += [6 * i + 3 + k for i in np.flatnonzero(stiff).tolist() for k in range(3)]
            self.held[n] = True
            out.append((z, n))
        return out

    def _whole_section(self, part: Dict[str, Any], z: Any) -> bool:
        """Does the held zone reach over the section of the part where the part is nearest to it? A pin in the middle of a post holds its place, not its direction."""
        import trimesh

        from biotopo.engine.topo_solver import zone_sdf

        c, slack = np.asarray(z.center, float), 0.5
        if "r" in part:
            p, e = part["pts"][:-1], np.diff(part["pts"], axis=0)
            t = np.clip(np.einsum("ij,ij->i", c - p, e) / np.maximum(np.einsum("ij,ij->i", e, e), 1e-300), 0.0, 1.0)
            q = p + t[:, None] * e
            k = int(np.argmin(np.linalg.norm(q - c, axis=1)))
            axis, half, x = e[k] / np.linalg.norm(e[k]), 0.7 * float(part["r"][k] + t[k] * (part["r"][k + 1] - part["r"][k])), q[k]
            one = np.cross(axis, [0.0, 0.0, 1.0] if abs(axis[2]) < 0.9 else [1.0, 0.0, 0.0])
            one /= np.linalg.norm(one)
            two = np.cross(axis, one)
            probe = x + half * np.array([one, -one, two, -two])
        else:
            tri = part["pts"][part["faces"]]
            near = np.argsort(np.linalg.norm(tri.mean(1) - c, axis=1))[:200]
            on = zone_sdf(*tri[near].mean(1).T, z)
            t = tri[near[int(np.argmin(on))]]
            m = np.cross(t[1] - t[0], t[2] - t[0])
            x = trimesh.triangles.closest_point(t[None], c[None])[0]
            probe = x + 0.4 * part["t"] * np.array([1.0, -1.0])[:, None] * m / np.linalg.norm(m)
        away = max(float(zone_sdf(*np.atleast_2d(x).T, z)[0]), 0.0)                # the zone may lie just below the end of the part
        return bool((zone_sdf(*probe.T, z) <= slack + away).all())

    def tie(self) -> None:
        """Sheets to sheets, bars to sheets, bars to bars: wherever one lies in the other."""
        import trimesh

        M, at = self.model, self.at
        root = {}                                                                # tied node -> node it follows; -1 = a sheet or a support
        find = lambda i: i if root.get(i) is None else (-1 if root[i] == -1 else find(root[i]))                                                      # noqa: E731
        self.joint = np.zeros(len(at), bool)

        def onto(points: np.ndarray, sheet: Dict[str, Any], reach: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
            """(rows of `points` within reach, triangle, weights of its corners)."""
            tri = sheet["pts"][sheet["faces"]]
            k = min(12, len(tri))
            _, near = sheet.setdefault("tree", cKDTree(tri.mean(1))).query(points, k=k, distance_upper_bound=float(np.max(reach)) + 2.5 * self.h)
            near = near.reshape(len(points), k)
            i, j = np.nonzero(near < len(tri))
            if not len(i):
                return i, i, np.zeros((0, 3))
            t = near[i, j]
            q = trimesh.triangles.closest_point(tri[t], points[i])
            d = np.linalg.norm(q - points[i], axis=1)
            o = np.lexsort((d, i))
            o = o[np.r_[True, i[o][1:] != i[o][:-1]]]
            o = o[d[o] <= reach[i[o]]]
            w = np.clip(trimesh.triangles.points_to_barycentric(tri[t[o]], q[o]), 0.0, 1.0)
            return i[o], t[o], w / w.sum(1, keepdims=True)

        def bind(ids: np.ndarray, sheet: Dict[str, Any], t: np.ndarray, w: np.ndarray) -> None:
            for s, tr, wt in zip(ids.tolist(), t, w):
                if self.held[s] or s in root:
                    continue
                m = sheet["ids"][sheet["faces"][tr]]
                on = wt > 1e-6
                M.ties.append((s, m[on], wt[on] / wt[on].sum()))
                root[s] = -1

        for j, sj in enumerate(self.sheets):
            check_cancelled()
            for i in range(j):
                si = self.sheets[i]
                half = 0.5 * (si["t"] + sj["t"])
                rows, t, w = onto(sj["pts"], si, np.full(len(sj["pts"]), half))
                bind(sj["ids"][rows], si, t, w)
                self._crossing(sj, si, half, onto, bind)
        # Bars to bars first: a joint is one solid piece, and only its leading point is then joined to the sheet. The other way round the moment of a rib
        # went into its column through the thin roof, or not, as the points of the grid happened to fall.
        for i, a in enumerate(self.bars):
            tree = cKDTree(a["pts"])
            for b in self.bars[i + 1:]:
                d, k = tree.query(b["pts"], distance_upper_bound=float(max(a["r"].max(), b["r"].max())))
                hit = np.flatnonzero(np.isfinite(d))
                hit = hit[d[hit] <= np.maximum(a["r"][k[hit]], b["r"][hit])]
                for q in hit.tolist():
                    n1, n2 = int(b["ids"][q]), int(a["ids"][k[q]])
                    self.joint[[n1, n2]] = True
                    r1, r2 = find(n1), find(n2)
                    if r1 == r2:
                        continue
                    for lead, follow in ((r2, r1), (r1, r2)) if a["r"][k[q]] >= b["r"][q] else ((r1, r2), (r2, r1)):      # the thicker one leads
                        if not self.held[follow]:
                            M.ties.append((follow, np.array([lead]), np.ones(1)))
                            root[follow] = lead
                            break
        for b in self.bars:
            for s in self.sheets:
                r, half = b["r"], 0.5 * s["t"]                                   # joined where the two bodies share a strip at least as wide as the sheet is thick
                rows, t, w = onto(b["pts"], s, np.where(r > half, half + np.sqrt(np.maximum(r * r - half * half, 0.0)), r))
                bind(b["ids"][rows], s, t, w)
                normal = np.cross(s["pts"][s["faces"][t, 1]] - s["pts"][s["faces"][t, 0]], s["pts"][s["faces"][t, 2]] - s["pts"][s["faces"][t, 0]])
                on = {int(r): k for k, r in enumerate(rows)}
                for e, bar in enumerate(b["bar"]):
                    if e in on and e + 1 in on and M.strip[bar] == 0.0:          # this piece of the bar has the sheet inside
                        n, m = normal[on[e]], normal[on[e + 1]]
                        M.bar_up[bar] = n / np.linalg.norm(n) + np.sign(n @ m or 1.0) * m / np.linalg.norm(m)
                        M.strip[bar] = s["t"] * self.scale

    def _crossing(self, s: Dict[str, Any], other: Dict[str, Any], half: float, onto: Any, bind: Any) -> None:
        """Sheets that go through each other between their points: the nearer point is tied across the gap."""
        e = np.unique(np.sort(np.vstack([s["faces"][:, [0, 1]], s["faces"][:, [1, 2]], s["faces"][:, [2, 0]]]), 1), axis=0)
        p, q = s["pts"][e[:, 0]], s["pts"][e[:, 1]]
        box_lo, box_hi = other["pts"].min(0) - self.h, other["pts"].max(0) + self.h
        near = np.all((np.maximum(p, q) >= box_lo) & (np.minimum(p, q) <= box_hi), axis=1)
        e, p, q = e[near], p[near], q[near]
        if not len(e):
            return
        reach = np.full(len(e), 1.5 * self.h)
        rows, t, _w = onto(0.5 * (p + q), other, reach)
        tri = other["pts"][other["faces"][t]]
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
        d0, d1 = np.einsum("ij,ij->i", p[rows] - tri[:, 0], n), np.einsum("ij,ij->i", q[rows] - tri[:, 0], n)
        go = np.flatnonzero(d0 * d1 < 0)
        if not len(go):
            return
        x = p[rows[go]] + (d0[go] / (d0[go] - d1[go]))[:, None] * (q[rows[go]] - p[rows[go]])
        r2, t2, w2 = onto(x, other, np.full(len(x), half))
        side = np.where(np.abs(d0[go[r2]]) < np.abs(d1[go[r2]]), 0, 1)
        bind(s["ids"][e[rows[go[r2]], side]], other, t2, w2)

    def loose(self) -> List[str]:
        """Names of the parts that nothing joins to a support."""
        import scipy.sparse as sp
        from scipy.sparse.csgraph import connected_components

        M, n = self.model, len(self.at)
        links = np.vstack([M.tri[:, [0, 1]], M.tri[:, [1, 2]], M.bar] + [np.c_[np.full(len(m), i), m] for i, m, _w in M.ties])
        _, part = connected_components(sp.coo_matrix((np.ones(len(links)), (links[:, 0], links[:, 1])), shape=(n, n)), directed=False)
        used = np.unique(np.r_[M.tri.ravel(), M.bar.ravel()])
        off = np.zeros(n, bool)
        off[used] = ~np.isin(part[used], part[self.held])
        return [q["st"].name for q in [*self.sheets, *self.bars] if off[q["ids"]].any()]

    # ------------------------------------------------------------------ loads
    def prepare(self) -> None:
        M = self.model
        c = M.xyz[M.tri]
        self.tri_vol = 0.5 * np.linalg.norm(np.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0]), axis=1) * M.t
        self.bar_vol = np.linalg.norm(M.xyz[M.bar[:, 1]] - M.xyz[M.bar[:, 0]], axis=1) * (np.pi * M.r ** 2 - np.minimum(2 * M.r * M.strip, 0.5 * np.pi * M.r ** 2)) * M.share if len(M.bar) else np.zeros(0)
        vol = np.zeros(len(self.at))
        for k in range(3):
            np.add.at(vol, M.tri[:, k], self.tri_vol / 3)
        for k in range(2):
            np.add.at(vol, M.bar[:, k], self.bar_vol / 2)
        self.volume = vol                                                        # real mm3 that belongs to a node
        self.centre = np.vstack([self.at[M.tri].mean(1), self.at[M.bar].mean(1)])
        self.size = np.r_[np.zeros(len(M.tri)), M.r / self.scale]
        self.tree_tri, self.tree_bar = cKDTree(self.centre[:len(M.tri)]), (cKDTree(self.centre[len(M.tri):]) if len(M.bar) else None)

    def nearest(self, p: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """(element whose surface is nearest to the points, distance to it)."""
        d, i = self.tree_tri.query(p)
        if self.tree_bar is not None:
            k = min(4, self.tree_bar.n)
            db, ib = self.tree_bar.query(p, k=k)
            db, ib = db.reshape(-1, k), ib.reshape(-1, k) + len(self.model.tri)
            db = np.abs(db - self.size[ib])
            best = db.argmin(1)
            r = np.arange(len(p))
            closer = db[r, best] < d
            d, i = np.where(closer, db[r, best], d), np.where(closer, ib[r, best], i)
        return i, d

    def spread(self, p: np.ndarray, f: np.ndarray) -> np.ndarray:
        """Forces `f` at the points `p` as forces and moments on the nodes (n, 6), real N and Nmm: by the lever inside the element, and the arm from its middle surface or axis as a moment."""
        import trimesh

        out, M = np.zeros((len(self.at), 6)), self.model
        i, _ = self.nearest(p)
        on = i < len(M.tri)
        for sheet in (True, False):
            rows = np.flatnonzero(on == sheet)
            if not len(rows):
                continue
            nodes = M.tri[i[rows]] if sheet else M.bar[i[rows] - len(M.tri)]
            c = self.at[nodes]
            if sheet:
                x = trimesh.triangles.closest_point(c, p[rows])
                w = np.clip(trimesh.triangles.points_to_barycentric(c, x), 0.0, 1.0)
                w /= w.sum(1, keepdims=True)
            else:
                e = c[:, 1] - c[:, 0]
                t = np.clip(np.einsum("ij,ij->i", p[rows] - c[:, 0], e) / np.maximum(np.einsum("ij,ij->i", e, e), 1e-300), 0.0, 1.0)
                w = np.c_[1.0 - t, t]
            turn = np.cross((p[rows] - np.einsum("ij,ijk->ik", w, c)) * self.scale, f[rows])
            for k in range(nodes.shape[1]):
                np.add.at(out, nodes[:, k], w[:, k:k + 1] * np.c_[f[rows], turn])
        return out


def _seen(mesh: Any, wind: np.ndarray, px: float) -> np.ndarray:
    """Points of the body that something moving along `wind` meets first, one for every px x px across it."""
    from PIL import Image, ImageDraw

    w = np.asarray(wind, float) / np.linalg.norm(wind)
    a = np.cross(w, [0.0, 0.0, 1.0] if abs(w[2]) < 0.9 else [1.0, 0.0, 0.0])
    a /= np.linalg.norm(a)
    b = np.cross(w, a)
    face = np.flatnonzero(np.asarray(mesh.face_normals) @ w < -1e-3)
    tri = np.asarray(mesh.triangles, float)[face]
    dep = (tri @ w)
    order = np.argsort(-dep.min(1), kind="stable")                                # the first met is painted last
    tri, dep = tri[order], dep[order]
    flat = np.stack([tri @ a, tri @ b], -1)
    lo, hi = flat.reshape(-1, 2).min(0), flat.reshape(-1, 2).max(0)
    size = np.maximum(np.ceil((hi - lo) / px).astype(int), 1)
    image = Image.new("I", (int(size[0]), int(size[1])), 0)
    draw = ImageDraw.Draw(image)
    for i, q in enumerate(((flat - lo) / px - 0.5).reshape(-1, 6).tolist(), 1):
        draw.polygon(q, fill=i)
    top = np.asarray(image)
    row, col = np.nonzero(top)
    i = top[row, col] - 1
    s, t = lo[0] + (col + 0.5) * px, lo[1] + (row + 0.5) * px
    n = np.cross(tri[i, 1] - tri[i, 0], tri[i, 2] - tri[i, 0])
    p = s[:, None] * a + t[:, None] * b
    depth = np.einsum("ij,ij->i", tri[i, 0] - p, n) / np.where(np.abs(n @ w) < 1e-12, -1e-12, n @ w)
    return p + np.clip(depth, dep[i].min(1), dep[i].max(1))[:, None] * w


def knockdown(radius: float, t: float) -> float:
    """Part of the ideal buckling load that a real curved shell reaches (EN 1993-1-6, quality class C; meant for steel, used here as the careful guess)."""
    return 0.62 / (1.0 + 1.91 * (math.sqrt(max(radius / t, 1.0)) / 16.0) ** 1.44)


def buckling_need(base: float, margin: float, left: float) -> float:
    """Multiplier the ideal shape has to reach: `base` anyway, and `margin` after a real shell has lost all but `left` of it."""
    return max(base, max(margin, 2.0) / left)


def _side_by_side(work: Callable[[Any], Any], items: Sequence[Any], room: float) -> Iterator[Callable[[], Any]]:
    """`work(item)` for all items on the free cores, at most `room` of them at a time (memory); one function per item, in order, that waits for the answer or raises its error."""
    n = max(1, min(4, (check_threads() + 1) // 2, len(items), int(room)))            # reading the memory is what takes the time: more threads would only need more room
    if n == 1:
        yield from (functools.partial(work, q) for q in items)
        return
    with ThreadPoolExecutor(n) as pool:
        jobs = [pool.submit(contextvars.copy_context().run, work, q) for q in items]      # cancelling reaches the threads through the context

        def answer(i: int) -> Any:
            try:
                return jobs[i].result()
            except MemoryError:                                      # there was no room for several at a time: once more, alone
                wait(jobs)
                return work(items[i])

        try:
            yield from (functools.partial(answer, i) for i in range(len(jobs)))
        finally:
            for j in jobs:
                j.cancel()


def _analyse(spec: Any, mesh: Any, h: float, scale: float, E: float, nu: float, floor: float, supports: Sequence[Any], margin: float) -> Tuple[_Skin, List[Tuple[Any, np.ndarray]]]:
    s = _Skin(spec, h, scale, E, nu, floor)
    held = s.support(supports, margin)
    s.tie()
    s.prepare()
    s.gone = s.loose()
    from biotopo.engine.check_plan import free_memory_gb

    if 3.0 * (len(s.at) / 40000.0) ** 1.3 > 0.7 * free_memory_gb():                      # measured: 40 thousand nodes need about 3 GB
        raise MemoryError
    if s.gone or not s.fixed:
        return s, held
    s.model.factor(np.unique(np.array(s.fixed, np.int64)))
    return s, held


class _Stress:
    """Envelope of the stresses of every element over the load cases, and the same numbers per case."""

    def __init__(self, s: _Skin, supports: Sequence[Tuple[Any, np.ndarray]], scale: float):
        M, at = s.model, s.at
        mid, bars = s.centre[:len(M.tri)], s.centre[len(M.tri):]
        inside, r = np.zeros(len(mid), bool), np.zeros(len(bars))
        for b in s.bars:                                                          # where a bar runs through a sheet the bar is the material
            d, i = cKDTree(b["pts"]).query(mid, distance_upper_bound=float(b["r"].max()))
            ok = np.isfinite(d)
            inside[ok] |= d[ok] <= b["r"][i[ok]]
            r[b["bar"]] = 0.5 * (b["r"][1:] + b["r"][:-1])
        own = np.zeros(len(bars), int)
        for k, b in enumerate(s.bars):
            own[b["bar"]] = k
        swallowed = np.zeros(len(bars), bool)
        for k, b in enumerate(s.bars):                                            # a thinner bar inside a thicker one
            d, i = cKDTree(b["pts"]).query(bars, distance_upper_bound=float(b["r"].max()))
            ok = np.flatnonzero(np.isfinite(d) & (own != k))
            ok = ok[(r[ok] < 0.999 * b["r"][i[ok]]) | (own[ok] > k)]              # of two equal ones the first stays in the check
            swallowed[ok] |= d[ok] + 0.5 * r[ok] <= b["r"][i[ok]]
        swallowed |= M.share < 0.1
        self.notch = np.where(s.joint[M.bar].any(1), JOINT, 1.0) if len(bars) else np.zeros(0)
        self.pool = ~np.r_[inside, swallowed]
        tied = np.zeros(len(at), bool)
        for i, m, _w in M.ties:
            tied[i] = tied[m] = True
        self.seam = np.where(tied[M.tri].any(1), SEAM, 1.0)
        feet = np.concatenate([n for _z, n in supports]) if supports else np.zeros(0, int)
        self.near = np.full(len(mid), -1)                                         # triangles at a foot, by sheet: there a point support makes a peak that no finer grid ends
        if len(feet):
            held = np.zeros(len(at), bool)
            held[feet] = True
            self.pool &= ~np.r_[held[M.tri].all(1), held[M.bar].all(1)]           # inside the support nothing moves
            close = np.zeros(len(mid), bool)
            for z, nodes in supports:                                             # as wide as the foot tells, not as the grid does: a peak beside a held edge would grow without end on finer grids
                if len(nodes):
                    foot = min(v for v in (float(z.radius), float(z.hole_radius) if z.shape == "box" and z.hole_radius else math.inf))
                    close |= cKDTree(at[nodes]).query(mid)[0] <= max(1.0 * s.h, 3.0 / scale, 0.5 * foot)
            for k, q in enumerate(s.sheets):
                self.near[q["tri"][close[q["tri"]]]] = k
            self.near[~self.pool[:len(mid)]] = -1
        if not self.pool.any():
            self.pool[:] = True
        self.vol = np.r_[s.tri_vol, s.bar_vol]
        self.model, self.centre, self.worst = M, s.centre, np.zeros(len(s.centre))
        self.part = np.full(len(s.centre), len(s.sheets))                         # every sheet on its own, all bars together
        for k, q in enumerate(s.sheets):
            self.part[q["tri"]] = k
        self.case, self.cases = np.zeros(len(s.centre), int), 0
        self.top = np.zeros(len(s.sheets) + 1)                                    # largest stress of every part over the cases

    def of(self, u: np.ndarray) -> Dict[str, Any]:
        from biotopo.engine.final_check import _share_below

        sheet = self.model.sheet_stress(u)
        at_foot = self.near >= 0
        if at_foot.any():                                                         # the section there still has to carry its load: its mean stress counts, the peak of the point does not
            g, area = self.near[at_foot], self.vol[:len(sheet)][at_foot]
            mean = np.bincount(g, sheet[at_foot] * area) / np.maximum(np.bincount(g, area), 1e-300)
            sheet[at_foot] = np.minimum(sheet[at_foot], mean[g])
        plain = np.r_[sheet, self.model.bar_stress(u)]
        v = plain * np.r_[self.seam, self.notch]                                  # the notch belongs to the weakest place, not to the general stress
        more = np.where(self.pool, v, 0.0) > self.worst
        self.worst[more], self.case[more] = v[more], self.cases
        self.cases += 1
        on = np.flatnonzero(self.pool)
        i = int(on[int(np.argmax(v[on]))])
        np.maximum.at(self.top, self.part[on], v[on])
        return {"p98": _share_below(plain[on], self.vol[on], 98), "p999": _share_below(plain[on], self.vol[on], 99.9), "max": float(v[i]), "at": i, "umax": float(np.abs(u[:, :3]).max())}


def _keeps_surfaces(work: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(work)
    def run(*args: Any, **kwargs: Any) -> Any:
        before = _SURFACES.set({})
        try:
            return work(*args, **kwargs)
        finally:
            _SURFACES.reset(before)

    return run


def _doubt_for_memory(out: Dict[str, Any]) -> None:
    """The memory was short, so the sheets were divided more coarsely than usual: "holds" stays only with plenty in hand.

    A coarser division makes a sheet too stiff and buckling comes out too late: 47.0 instead of 42.5 times the load on the timber hall with
    a grid twice as coarse, while its weakest place fell from 1.77 to 1.41. Neither can be confirmed here, so both need FOR_MEMORY times more.
    """
    from biotopo.engine.final_check import build_verdict

    if (out.get("verdict") or {}).get("status") != "pass":
        return
    exact, bk = out.get("exact") or {}, out.get("buckling") or {}
    have = [float(exact.get(k) or 0.0) / float(out["target_safety_factor"]) for k in ("sf_p98", "sf_max_excl")]
    if bk.get("lambda_crit") is not None:
        have.append(float(bk["lambda_crit"]) / max(float(bk.get("target_real") or bk.get("target") or 0.0), 1e-9))
    if min(have) >= FOR_MEMORY:
        return
    out["grid"] = {"ok": False, "about": "memory", "factor": round(min(have) * float(out["target_safety_factor"]), 3), "needed": float(out["target_safety_factor"]),
                   "words": ("zabrakło wolnej pamięci na zwykły podział dachu i ścian i nie udało się tego potwierdzić: zamknij inne programy i policz jeszcze raz",
                             "there was not enough free memory for the usual division of the roof and walls and it could not be confirmed: close other programs and calculate again")}
    out["meets_target"] = False
    out["verdict"] = build_verdict(out)


@_keeps_surfaces
def check(spec: Any, mesh: Any, asked: Dict[str, Any]) -> Dict[str, Any]:
    """The report of `final_check.run_final_check` for a building with thin sheets. `asked`: the options of that call.

    `quick` (only from `thin_rounds`): one grid, the loads of `mesh` though the thicknesses of `spec` differ from it, no verdict; its value is
    {"body_to_model": volume of the body / volume of the model, "buckling": bool}."""
    t0 = time.perf_counter()
    out: Dict[str, Any] = {"method": "thin_shell_and_bars", "stl_watertight": bool(getattr(mesh, "is_watertight", False))}
    try:
        for step in range(4):                                                     # a coarser grid before giving up, unless somebody asked for this one
            try:
                got = _check(spec, mesh, {**asked, "coarser": 1.3 ** step}, out, t0)
                if step and not got.get("error"):
                    attach(got, [check_notice(float(got["h_mm"]) / 1.3 ** step, float(got["h_mm"]))])
                    if not asked.get("quick"):
                        _doubt_for_memory(got)
                return got
            except MemoryError:
                if step == 3 or asked.get("h_mm"):
                    raise
                out = {k: out[k] for k in ("method", "stl_watertight")}
                give_back()
        raise MemoryError
    except MemoryError:
        from biotopo.engine.final_check import build_verdict

        out.update(error="Za mało pamięci na policzenie cienkich płyt. Podaj większe h_mm albo zamknij inne programy.", error_en="Not enough memory to compute the thin sheets. Use a larger h_mm or close other programs.",
                   time_s=round(time.perf_counter() - t0, 2))
        out["verdict"] = build_verdict(out)
        return out
    except Unsupported as exc:
        from biotopo.engine.final_check import build_verdict

        out.update(error=f"Cienkiej blachy lub płyty nie da się tu policzyć: {exc}", error_en=f"This thin sheet cannot be computed here: {exc.en}", time_s=round(time.perf_counter() - t0, 2))
        out["verdict"] = build_verdict(out)
        return out


_WIND_WAY = {"+": "wzdłuż+", "-": "wzdłuż-", "side+": "w poprzek+", "side-": "w poprzek-"}
_WIND = re.compile(r"wiatr|wiat(?:ru|rem|rowi|ry)|podmuch|wichur|\bwinds?\b|\bgusts?\b", re.I)


def _wind_gap(spec: Any, mesh: Any, scale: float) -> Tuple[bool, Dict[str, Any]]:
    """(does the project itself speak of wind, notice) for a building with `wind_kpa` 0. A push of the whole building, which the list of
    forces makes of a wind, neither presses on the walls nor sucks at the roof, and thin sheets fear just that."""
    told = [q for q in spec.loads.forces if q.on and q.value > 0.0 and _WIND.search(f"{q.label.pl} {q.label.en}")]
    size = np.ptp(np.asarray(mesh.bounds, float), axis=0) * scale / 1000.0
    side = float(max(size[0], size[1]) * size[2])
    push = max((q.value * q.times for q in told if q.unit == "N"), default=0.0)
    kpa = max((q.value for q in told if q.unit == "kPa"), default=0.0) or (math.ceil(20.0 * push / side / 1000.0) / 20.0 if push > 0.0 else 0.6)
    kpa = float(min(max(kpa, 0.4), 5.0))
    named = bool(told) or bool(_WIND.search(str(spec.description or "")))
    pl, en = pl_num(f"{kpa:g}"), f"{kpa:g}"
    has = ((f"Projekt mówi o wietrze, ale liczy go najwyżej jako pchnięcie całości ({pl_num(f'{push / 1000.0:.3g}')} kN)" if push > 0.0 else "Projekt mówi o wietrze, ale go nie liczy",
            f"The project speaks of wind but computes it at most as a push of the whole thing ({push / 1000.0:.3g} kN)" if push > 0.0 else "The project speaks of wind but does not compute it") if named
           else ("Nie sprawdzono tego na wiatr", "This has not been checked for wind"))
    note = notice("wind_not_as_pressure", f"{has[0]}. Parcia z boku i ssania od góry tu nie ma, a cienkie płyty boją się właśnie tego. Ustaw ciśnienie wiatru, np. {pl} kPa.",
                  f"{has[1]}. The pressure from the side and the suction from above are missing, and thin sheets fear just that. Set a wind pressure, e.g. {en} kPa.")
    return named, {**note, "fix": {"pl": f"Policz wiatr {pl} kPa", "en": f"Compute a wind of {en} kPa", "patch": {"loads": {"wind_kpa": kpa}}}}


def _check(spec: Any, mesh: Any, asked: Dict[str, Any], out: Dict[str, Any], t0: float) -> Dict[str, Any]:
    from biotopo import force_amounts
    from biotopo.engine import final_check as fc
    from biotopo.engine import load_habits
    from biotopo.engine.orthotropic_mechanics import resolve_buckling_target
    from biotopo.engine.topo_solver import _resolve_effective_loads, zone_sdf
    from biotopo.formwork_materials import get_effective_structural_material
    from biotopo.notices import attach

    ld, mat = spec.loads, get_effective_structural_material(spec)
    scale, dyn = float(ld.model_scale), float(getattr(ld, "dynamic_factor", 1.0) or 1.0)
    allow, target = max(0.5, float(mat.allowable_mpa)), float(getattr(spec.optimizer, "target_safety_factor", 2.0) or 2.0)
    nu, E = float(getattr(mat, "nu", 0.35)), float(mat.E_mpa)
    lost: List[str] = []                                                          # what this check leaves out; with anything here it never says "holds"
    mode = str(asked.get("e_mode") or "short")
    if mode != "short":
        other = getattr(mat, "E_dyn_mpa" if mode == "dyn" else "E_long_mpa", None)
        E = float(other) if other else E
    for key, pl in (("coating", "cienka warstwa na powierzchni"), ("orthotropic_print_axis", "kierunek warstw druku"), ("fatigue_cycles", "zmęczenie"), ("precast_joints", "styki segmentów"), ("modal", "drgania")):
        if asked.get(key) is not None and asked.get(key) is not False:
            lost.append(pl)
    if asked.get("temperature_uniform_k") or getattr(ld, "temperature_uniform_k", None):
        lost.append("temperatura")
    if asked.get("real_scale") is False:
        lost.append("polecenie, żeby pominąć skalę")
    if not bool(getattr(mesh, "is_watertight", False)):
        lost.append("bryła inna niż opis projektu")
    if asked.get("quick") is None and (apart := pieces_notice(spec, mesh)):
        lost.append("oderwane części bryły")
        attach(out, [apart])
    climate_on = asked.get("climate_loads") is not False
    if str(getattr(spec.bionic, "core_fill_material", "same") or "same") not in ("same", "none", ""):
        lost.append("inny materiał rdzenia")
    turned, live_g = _resolve_effective_loads(spec)
    load_spec, zone_g = (turned, 1.0) if getattr(ld, "primary_load_mode", "auto") == "custom" else (spec, float(live_g))
    cases = fc._parse_load_cases(asked.get("load_cases") if asked.get("load_cases") is not None else ld.load_cases) or []

    # ---- grid: as fine as the memory allows
    sheets = [st for st in spec.strokes if st.kind in SHEETS]
    floor = float(mesh.bounds[0][2])
    area = 0.0
    rough = max(float(np.max(mesh.extents)) / 60.0, 1e-3)
    for st in sheets:
        p, tri, _ = middle_surface(spec, st, rough)
        area += 0.5 * float(np.linalg.norm(np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]]), axis=1).sum())
    h = float(asked.get("h_mm") or max(math.sqrt(area / MAX_NODES), 0.004 * float(np.max(mesh.extents))) * float(asked.get("coarser") or 1.0))
    supports = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
    margin = max(h, 0.75)
    report_progress("Liczę cienkie płyty i pręty…", "Computing the thin sheets and bars…")
    quick = asked.get("quick")
    built: Dict[str, Any] = {"share": {}, "gaps": [], "necks": []} if quick is not None else as_built(spec, mesh)
    real = _with_shares(spec, built["share"])                                      # computed with what is there
    s, held = _analyse(real, mesh, h, scale, E, nu, floor, supports, margin)
    M = s.model
    missed_supports = [z.name for z, n in held if not len(n)]
    model_volume = float(s.volume.sum()) / scale ** 3
    own_kg = (float(abs(mesh.volume)) if quick is None else model_volume * float(quick["body_to_model"])) * scale ** 3 * 1e-9 * float(mat.density_kg_m3)
    out.update(material_id=getattr(mat, "id", None), allowable_mpa=round(allow, 3), E_mpa=E, h_mm=round(h, 3), elements=len(M.tri) + len(M.bar), dynamic_factor=dyn,
               scale={"model_scale": scale, "real_scale": True, "h_real_mm": round(h * scale, 2), "units": "siły N, ciśnienia kPa, naprężenia MPa i ugięcia mm prawdziwego obiektu; współrzędne w skali modelu"},
               thin_skin={"sheets": [{"name": q["st"].name, "thickness_mm": round(q["t"], 3), "real_mm": round(q["t"] * scale, 1), "radius_real_m": None if q["radius"] is None else round(q["radius"] * scale / 1000, 2)} for q in s.sheets],
                          "nodes": len(s.at), "ties": len(M.ties), "volume_body_to_model": round(float(abs(mesh.volume)) / model_volume, 3), "real_mass_kg": round(own_kg, 1)})
    if missed_supports:
        out["supports_missed"] = missed_supports
    if not s.fixed:
        out.update(error="Brak podpór albo żadna strefa obciążenia nie dotyka głównej bryły.", time_s=round(time.perf_counter() - t0, 2))
        out["verdict"] = fc.build_verdict(out)
        return out
    if all(q % 6 < 3 for q in s.fixed):                                            # no foot is held whole: do the held directions stop every motion of the building?
        free = fc._rigid_body_check(s.at, np.unique([3 * (q // 6) + q % 6 for q in s.fixed]))[0]
        if free:
            out.update(error=f"Podpory: {free}.", load_path_ok=False, time_s=round(time.perf_counter() - t0, 2))
            out["verdict"] = fc.build_verdict(out)
            return out
    if s.gone or M.weak < 1e-13:
        who = ", ".join(f"„{q}”" for q in s.gone[:6]) or "część budynku"
        out.update(error=f"Nic nie łączy z podporami: {who}. Przysuń tę część do sąsiedniej tak, żeby na siebie zachodziły (pręt ma mieć oś w płycie albo bliżej niż jego promień)",
                   error_en=f"Nothing joins this to the supports: {who.replace('część budynku', 'a part of the building')}. Move it so that it overlaps its neighbour (a bar has its axis in the sheet or closer than its radius)", time_s=round(time.perf_counter() - t0, 2))
        out["thin_skin"]["loose"] = s.gone
        out["verdict"] = fc.build_verdict(out)
        return out
    ratio = float(abs(mesh.volume)) / model_volume
    far = s.nearest(np.asarray(mesh.triangles_center)[:: max(1, len(mesh.faces) // 60000)])[1]
    t_max = max(q["t"] for q in s.sheets)
    strange = float((far > 0.5 * t_max + 1.5 * h).mean())
    out["thin_skin"]["body_away_pct"] = round(100 * strange, 2)
    if not SAME_VOLUME[0] <= ratio <= SAME_VOLUME[1] or strange > 0.05:
        lost.append("bryła inna niż opis projektu")
    gaps = built["gaps"]
    if gaps or built["necks"]:
        lost.append("bryła inna niż opis projektu")
    if built["necks"]:
        first = built["necks"][0]
        where = ", ".join(f"{v:.0f}" for v in first["center_mm"])
        attach(out, [notice("bar_thinner_than_project", f"Pręt „{first['stroke']}” gotowej bryły jest koło [{where}] mm przecięty albo dużo cieńszy niż w projekcie (takich miejsc: {len(built['necks'])}). Kontrola niczego tu nie potwierdza. Zbuduj bryłę jeszcze raz.",
                            f"The bar “{first['stroke']}” of the finished body is cut or much thinner than in the project near [{where}] mm (such places: {len(built['necks'])}). The check confirms nothing here. Build the body again.")])
    if built["share"]:
        out["thin_skin"]["share_as_built"] = dict(built["share"])
        name, least = min(built["share"].items(), key=lambda q: q[1])
        if least < 0.975:
            pct = f"{100.0 * (1.0 - least):.0f}"
            attach(out, [notice("thinner_than_project", f"Gotowa bryła jest miejscami cieńsza niż projekt, najbardziej „{name}”: o {pct}%. Policzono ją taką, jaka jest.",
                                f"The finished body is thinner than the project in places, most of all “{name}”: by {pct}%. It was computed as it is.", level="info")])
    if s.unseen:
        lost.append("drobny otwór albo szczelina: " + ", ".join(f"„{q}”" for q in dict.fromkeys(s.unseen)))

    # ---- loads as forces on the nodes
    n = len(s.at)
    tri_mesh = mesh.copy()
    limit = 6.0 * h
    if float(np.linalg.norm(np.diff(tri_mesh.triangles[:, [0, 1, 2, 0]], axis=1), axis=2).max()) > limit:      # flat walls come in a few huge triangles
        tri_mesh = tri_mesh.subdivide_to_size(limit, max_iter=14)
    px = max(h / 3.0, float(np.max(mesh.extents)) / 1500.0)
    unit = (px * scale) ** 2 * 1e-3 * dyn                                         # N per point and kPa
    from_above = _seen(tri_mesh, np.array([0.0, 0.0, -1.0]), px)
    loads, missed, by_name = [], [], {}
    areas: Dict[str, float] = {}

    def add(name: str, f: np.ndarray, **more: Any) -> None:
        by_name[name] = by_name[name] + f if name in by_name else f
        loads.append({"name": name, "nodes": int(np.any(f, 1).sum()), "force_n": [round(float(v), 2) for v in f[:, :3].sum(0)], **more})

    for z in (z for z in load_spec.zones if z.role == "load"):
        F = np.asarray(z.force_vector, float) * dyn * zone_g
        if np.linalg.norm(F) < 1e-9:
            continue
        on = np.flatnonzero(zone_sdf(s.at[:, 0], s.at[:, 1], s.at[:, 2], z) <= margin)
        if not len(on):
            missed.append(z.name)
            continue
        f = np.zeros((n, 6))
        f[on, :3] = F * (s.volume[on] / s.volume[on].sum())[:, None]
        add(z.name, f)
        areas[z.name] = force_amounts.outline_area(z, F) * scale ** 2 * 1e-6
    dead = np.zeros((n, 6))
    fixed_loads: Dict[str, float] = {}
    for item in getattr(ld, "surface_loads", None) or ():
        keep = np.ones(len(from_above), bool)
        for c, rng in enumerate((item.x_mm, item.y_mm, item.z_mm)):
            if rng is not None:
                keep &= (from_above[:, c] >= rng[0]) & (from_above[:, c] <= rng[1])
        if not keep.any():
            missed.append(item.name)
            continue
        total = float(item.kpa) * unit * keep.sum() if item.kpa is not None else float(item.total_n) * dyn
        p = from_above[keep]
        f = s.spread(p, np.tile([0.0, 0.0, -total / len(p)], (len(p), 1)))
        if item.permanent:
            dead += f
            fixed_loads[item.name] = total
        else:
            add(item.name, f, area_m2=round(len(p) * (px * scale) ** 2 * 1e-6, 4))
    if any(float(getattr(st, "surface_pressure_kpa", 0.0) or 0.0) > 0 for st in spec.strokes):
        lost.append("nacisk zadany na płycie")
    snow, wind_kpa = float(ld.snow_kpa or 0.0), float(ld.wind_kpa or 0.0)
    if not climate_on:                                                            # as in the usual check: asked not to, so it is said and never passes
        lost += [name for name, v in (("śnieg", snow), ("wiatr", wind_kpa)) if v > 1e-3]
        snow = wind_kpa = 0.0
    if not wind_kpa > 1e-3 and climate_on:
        gap = _wind_gap(spec, mesh, scale)
        attach(out, [gap[1]])
        lost += ["wiatr jako parcie z boku i ssanie od góry"] if gap[0] else []
    f_snow = f_wind = None
    if snow > 1e-3:
        f_snow = s.spread(from_above, np.tile([0.0, 0.0, -snow * unit], (len(from_above), 1)))
        add("snieg", f_snow)
        areas["snow_kpa"] = len(from_above) * (px * scale) ** 2 * 1e-6
        out["climate"] = {"snow": {"kpa": snow, "area_m2": round(areas["snow_kpa"], 2), "force_n": float(f"{-f_snow[:, 2].sum():.6g}")}}
    lift = None
    if wind_kpa > 1e-3:
        f_wind = {}
        a0 = float(getattr(ld, "wind_dir_deg", 0.0) or 0.0)
        for tag, a in (("+", a0), ("-", a0 + 180), ("side+", a0 + 90), ("side-", a0 + 270)):
            w = np.array([math.cos(math.radians(a)), math.sin(math.radians(a)), 0.0])
            p = _seen(tri_mesh, w, px)
            f_wind[tag] = s.spread(p, np.tile(wind_kpa * unit * w, (len(p), 1)))
        lift = s.spread(from_above, np.tile([0.0, 0.0, wind_kpa * unit], (len(from_above), 1)))
        out.setdefault("climate", {})["wind"] = {"kpa": wind_kpa, "force_n": [float(f"{np.linalg.norm(v[:, :3].sum(0)):.6g}") for v in f_wind.values()], "lift_n": float(f"{lift[:, 2].sum():.6g}")}
    if getattr(ld, "live_load_mass_kg", None) and not any(z.role == "load" for z in spec.zones):
        lost.append("obciążenie użytkowe (live_load_mass_kg)")
    own = np.zeros((n, 6))
    g_dir = np.asarray(getattr(load_spec.loads, "gravity_dir", (0, 0, -1)) or (0, 0, -1), float)
    g_mult, swf = float(getattr(ld, "gravity_g", 1.0) or 0.0), float(1.0 if getattr(ld, "self_weight_factor", None) is None else ld.self_weight_factor)
    asked_own = asked.get("self_weight")
    own_on = bool(getattr(ld, "include_self_weight", True) if asked_own is None else asked_own) and g_mult > 0.0 and swf > 0.0
    if own_on:
        own[:, :3] = (s.volume / s.volume.sum() * own_kg * 9.81 * g_mult * swf * dyn)[:, None] * g_dir / max(np.linalg.norm(g_dir), 1e-9)
        out["self_weight"] = {"included": True, "mass_kg": round(own_kg, 1), "force_n": [round(float(v), 1) for v in own[:, :3].sum(0)]}

    # ---- load cases
    auto = lambda name, kind, **k: {"name": name, "kind": kind, "pattern": kind, "factor": 1.0, "temperature_factor": None, "split_mm": None, "radius_mm": 0.0, "self_weight": None, "wind_factor": 1.0,        # noqa: E731
                                    "push_n": 0.0, "reverse": None, "zones": [], "auto": True, **k}
    given = bool(cases)
    if not cases and getattr(ld, "load_combination", "simultaneous") == "separate" and len(by_name) > 1:
        cases = [auto(k, "full", zones=[k]) for k in by_name]
    elif not cases and by_name:
        cases = [auto("all", "full")]
    if f_wind is not None:
        if not any(str(c["kind"]).startswith("wind") for c in cases):
            cases += [auto(f"wiatr{t}", f"wind{t}") for t in "+-"]
        fc._add_wind_across(cases)
    if not cases:
        cases = [auto("self_weight", "full")]
        out["own_weight_only"] = bool(getattr(ld, "carries_nothing", False))
    middle = (np.asarray(mesh.bounds[0], float) + np.asarray(mesh.bounds[1], float)) / 2.0
    rhs, infos, halves = [], [], []
    for c in cases:
        kind, keep, vec = str(c["kind"]), np.ones(n, bool), np.zeros((n, 6))
        info: Dict[str, Any] = {"name": c["name"], "pattern": c["pattern"], "factor": c["factor"], **({"auto": True} if c.get("auto") else {})}
        if kind == "point":
            on = np.flatnonzero(np.hypot(s.at[:, 0] - c["x"], s.at[:, 1] - c["y"]) <= max(1.5 * h, c["radius_mm"]))
            on = on[s.at[on, 2] >= s.at[on, 2].max() - 1.5 * h] if len(on) else on
            info["nodes"] = int(len(on))
            if len(on):
                vec[on, 2] = -c["P"] / len(on)
            else:
                missed.append(c["name"])
        elif kind == "thermal":
            lost.append("temperatura")
        else:
            if kind[:5] in ("half_", "side_"):
                ax = "xy".index(kind[5])
                cut = c["split_mm"] if c["split_mm"] is not None else middle[ax]
                keep = s.at[:, ax] < cut if kind[-1] == "-" else s.at[:, ax] >= cut
            for name in [*(c.get("zones") or []), *([c["reverse"]] if c.get("reverse") else [])]:
                if name not in by_name and name not in missed:
                    out.update(error=f"load_cases „{c['name']}”: nie ma obciążenia „{name}”.", error_en=f"load_cases “{c['name']}”: there is no load “{name}”.", time_s=round(time.perf_counter() - t0, 2))
                    out["verdict"] = fc.build_verdict(out)
                    return out
            table = load_habits.acts_in(c, by_name)
            vec = sum((table[k] * v for k, v in by_name.items() if k in table), np.zeros((n, 6))) * keep[:, None]
            if kind.startswith("push_"):
                share = np.linalg.norm(vec[:, :3], axis=1)
                if share.sum() > 0:
                    vec[:, "xy".index(kind[5])] += (1.0 if kind[-1] == "+" else -1.0) * c["push_n"] * dyn * share / share.sum()
            if kind.startswith("wind") and f_wind is not None:
                vec = vec + c["wind_factor"] * f_wind[kind[4:].lstrip("_")]
        gf = 1.0 if c["self_weight"] is None else float(c["self_weight"])
        info["self_weight_factor"] = gf
        info["applied_force_n"] = [round(float(v), 2) for v in (vec[:, :3] * c["factor"]).sum(0)]
        rhs.append(vec * c["factor"] + gf * (own + dead))
        infos.append(info)
        halves.append(keep)
    names = [c["name"] for c in cases]
    flat3 = lambda d: {k: v[:, :3].ravel() for k, v in d.items()}                 # the forces alone, for what counts and names them                    # noqa: E731
    seen = force_amounts.from_check(load_spec, cases, infos, halves, flat3(by_name), None if f_wind is None else flat3(f_wind), areas, dyn, float(live_g))
    amounts = force_amounts.measure(load_spec, seen)
    out.update(forces_computed={i: {"value": float(f"{r['value']:.6g}"), **({"only": r["only"]} if "only" in r else {}), **({"one_way": True} if r["one_way"] else {})} for i, r in amounts.items() if r["value"] is not None})
    has_own = swf * max((float(i["self_weight_factor"]) for i in infos), default=0.0) if own_on else 0.0
    live_n = sum(float(np.linalg.norm(v[:, :3].sum(0))) for v in by_name.values()) + (max(float(np.linalg.norm(v[:, :3].sum(0))) for v in f_wind.values()) if f_wind is not None else 0.0)
    out.update(fc._own_weight_gap(own_kg, has_own, live_n, g_mult, dyn, None if own_on else True))
    load_zones = [z for z in load_spec.zones if z.role == "load"]
    fc._not_seen_together(out, spec, load_zones, flat3(by_name), len(by_name), cases if given else [], asked.get("load_cases") is not None)
    standing = [(c["name"], (r - float(i["self_weight_factor"]) * own)[:, :3], float(np.abs(r[:, :3]).max()), min(1.0, float(i["self_weight_factor"]) * swf)) for c, r, i in zip(cases, rhs, infos)]
    left, listed, small = fc._not_computed(load_spec, cases if given else [], infos, halves, flat3(by_name), None if f_wind is None else flat3(f_wind), fixed_loads, missed, dyn, amounts)
    for key, val in (("forces_too_small", small), ("loads_left_out", left), ("forces_left_out", listed)):
        if val:
            out[key] = val
    if small and asked.get("as_listed") and asked.get("load_cases") is None and load_spec is spec and (larger := force_amounts.as_listed(load_spec, seen, small)) is not None:
        return {"as_listed": larger}
    if f_snow is not None:                                                        # a thin roof fears one-sided snow more than the full one, asked for or not
        have = {c["kind"] for c in cases}
        rest = sum((v for k, v in by_name.items() if k != "snieg"), np.zeros((n, 6)))
        for ax, a in enumerate("xy"):
            for sign in "-+":
                if f"half_{a}{sign}" in have or (sign == "+" and a == "y" and "side_y+" in have):
                    continue
                keep = s.at[:, ax] < middle[ax] if sign == "-" else s.at[:, ax] >= middle[ax]
                rhs.append(f_snow * keep[:, None] + rest + own + dead)
                names.append(f"śnieg na połowie {a}{sign}")
                standing.append((names[-1], (rhs[-1] - own)[:, :3], float(np.abs(rhs[-1][:, :3]).max()), min(1.0, swf)))
                infos.append({"name": names[-1], "pattern": f"half_{a}{sign}", "auto": True, "self_weight_factor": 1.0, "applied_force_n": [round(float(v), 2) for v in (rhs[-1] - own - dead)[:, :3].sum(0)]})
    if lift is not None:                                                          # wind also sucks a light roof up
        rhs.append(lift + own + dead)
        names.append("wiatr ssie dach")
        infos.append({"name": names[-1], "pattern": "lift", "auto": True, "self_weight_factor": 1.0, "applied_force_n": [round(float(v), 2) for v in lift[:, :3].sum(0)]})
        for tag, f in f_wind.items():                                             # one wind does both at a time, and in a light roof both may bend the same joint
            rhs.append(f + lift + own + dead)
            names.append(f"wiatr {_WIND_WAY[tag]} i ssanie")
            infos.append({"name": names[-1], "pattern": f"lift_{tag}", "auto": True, "self_weight_factor": 1.0, "applied_force_n": [round(float(v), 2) for v in (f + lift)[:, :3].sum(0)]})
        up = float((lift + own + dead)[:, 2].sum())
        out["thin_skin"]["needs_anchors_n"] = round(max(up, 0.0))
    out.update(loads=loads, supports_nodes=int(s.held.sum()), load_path_ok=not missed, load_zones_missed=missed, not_modelled=list(dict.fromkeys(lost)))

    # ---- stresses on two grids
    stress, us, rows, push = _Stress(s, held, scale), [], [], []
    crack = getattr(mat, "tensile_crack_mpa", None)
    tension, pulled = np.full(len(s.centre), -np.inf), np.zeros(len(s.centre), int)
    for i, f in enumerate(rhs):
        report_progress(f"Układ {i + 1} z {len(rhs)}: „{names[i]}”…", f"Case {i + 1} of {len(rhs)}: “{names[i]}”…")
        us.append(M.solve(f))
        rows.append(stress.of(us[-1]))
        rows[-1]["residual"] = M.residual
        push.append(M.reactions(us[-1], f))
        if crack:
            pull = np.r_[M.sheet_tension(us[-1]), M.bar_tension(us[-1])]
            pulled[pull > tension] = i
            tension = np.maximum(tension, pull)
    g98, gmax = max(range(len(rows)), key=lambda i: rows[i]["p98"]), max(range(len(rows)), key=lambda i: rows[i]["max"])
    p98, vmax, at = rows[g98]["p98"], rows[gmax]["max"], stress.centre[rows[gmax]["at"]]
    try:
        if quick is not None:
            raise ValueError("one grid")
        M.release()                                                               # one set of factors at a time
        gc.collect()
        second, held2 = _analyse(real, mesh, COARSER * h, scale, E, nu, floor, supports, margin)
        tree = cKDTree(second.at)
        rough_s = _Stress(second, held2, scale)
        _, k = tree.query(s.at)
        c98, bent2 = 0.0, []
        for f in rhs:                                                             # all cases, so that every part is compared at its own worst
            f2 = np.zeros((len(second.at), 6))
            np.add.at(f2, k, np.c_[f[:, :3], f[:, 3:] + np.cross((s.at - second.at[k]) * scale, f[:, :3])])
            u2 = second.model.solve(f2)
            c98 = max(c98, rough_s.of(u2)["p98"])
            bent2.append(float(np.linalg.norm(u2[:, :3], axis=1).max()))
        grow = 1.0 / (COARSER - 1.0)                                              # what is left when the error shrinks in proportion to the grid
        more98 = 1.0 + grow * max(p98 - c98, 0.0) / max(p98, 1e-12)
        likely = stress.top + grow * np.maximum(stress.top - rough_s.top, 0.0)
        more_max = float(likely.max()) / max(vmax, 1e-12)                         # a part that is second now may be the first on a finer grid
        del second, rough_s
    except (Unsupported, RuntimeError, ValueError, MemoryError) as exc:
        more98 = more_max = 2.0
        bent2 = []
        if quick is None:                                                         # a guess of the error is no comparison
            lost.append("porównanie z rzadszą siatką" + (", bo zabrakło pamięci" if isinstance(exc, MemoryError) else ""))
            out["not_modelled"] = list(dict.fromkeys(lost))
    more_max = max(more_max, SCATTER)
    sf, sf_max = min(99.0, allow / max(p98, 1e-9)), min(99.0, allow / max(vmax, 1e-9))
    fem = SimpleNamespace(nxyz=s.at, scale=scale)
    flat = [u[:, :3].ravel() for u in us]
    out["load_cases"] = [dict(info, sf_p98=round(min(99.0, allow / max(r["p98"], 1e-9)), 2), sf_max_excl=round(min(99.0, allow / max(r["max"], 1e-9)), 2), vm_p98_mpa=round(r["p98"], 3), vm_max_excl_mpa=round(r["max"], 3),
                              max_displacement_mm=round(r["umax"], 3), hotspot_mm=[round(float(v), 1) for v in stress.centre[r["at"]]]) for info, r in zip(infos, rows)]
    part = next((q["st"].name for q in [*s.sheets, *s.bars] if rows[gmax]["at"] in (q["tri"] if "tri" in q else q["bar"] + len(M.tri))), None)
    out.update(governing_case=names[gmax], vm_p98_mpa=round(p98, 3), vm_p999_mpa=round(max(r["p999"] for r in rows), 3), vm_max_excl_mpa=round(vmax, 3), sf_p98=round(sf, 2), sf_p999=round(min(99.0, allow / max(max(r["p999"] for r in rows), 1e-9)), 2),
               sf_max_excl=round(sf_max, 2), exact={"sf_p98": sf, "sf_max_excl": sf_max, "voxel_mass_g": own_kg * 1e3 / scale ** 3, "volume_cm3": float(abs(mesh.volume)) * 1e-3}, hotspot_mm=[round(float(v), 1) for v in at],
               hotspot_part=part, max_displacement_mm=round(max(r["umax"] for r in rows), 3), deflection=fc._deflection_report(fem, held, flat, names), voxel_mass_g=round(own_kg * 1e3 / scale ** 3, 1), solver="direct",
               rel_residual=float(f"{max(r['residual'] for r in rows):.2e}"), strength_criterion="von_mises", target_safety_factor=target, loose_parts=0, loose_volume_pct=0.0)
    bent = out["deflection"]
    if bent2 and bent["max_mm"] > 0.0:                                            # the same for the deflection
        more_d = 1.0 + 2.0 * max(1.0 - bent2[names.index(bent["case"])] / float(bent["max_mm"]), 0.0)
        if more_d >= 1.1:
            bent["may_reach_mm"] = float(f"{bent['max_mm'] * more_d:.3g}")
    if crack:                                                                     # brittle material: where it is pulled the most
        ids = np.flatnonzero(stress.pool)
        top, vol = int(ids[int(np.argmax(tension[ids]))]), stress.vol[ids]
        out["tension"] = {"limit_mpa": float(crack), "max_mpa": round(float(tension[top]), 3), "p99_mpa": round(fc._share_below(tension[ids], vol, 99), 3), "at_mm": [round(float(v), 1) for v in stress.centre[top]], "case": names[int(pulled[top])],
                          "over_limit": bool(tension[top] > float(crack)), "share_over_limit_pct": round(100.0 * float(vol[tension[ids] > float(crack)].sum() / vol.sum()), 2)}
    parts = []
    for q in [*s.sheets, *s.bars]:                                                # as in final_check: the smallest factor of every part, for the rounds
        ids = q["tri"] if "tri" in q else q["bar"] + len(M.tri)
        ids = ids[stress.pool[ids]]
        if len(ids):
            top = int(ids[int(np.argmax(stress.worst[ids]))])
            parts.append({"part": q["st"].name, "factor": round(min(99.0, allow / max(float(stress.worst[top]), 1e-9)), 3), "share": 0.5 if "tri" in q else round((top - len(M.tri) - int(q["bar"][0]) + 0.5) / len(q["bar"]), 2),
                          "at_mm": [round(float(v), 1) for v in stress.centre[top]], "case": names[int(stress.case[top])]})
            if "bar" in q:                                                        # a bar may rest at one end and work at the other
                along = (ids - len(M.tri) - int(q["bar"][0]) + 0.5) / len(q["bar"])
                parts[-1]["ends"] = [round(min(99.0, allow / max(float((stress.worst[ids] * w).max()), 1e-9)), 3) for w in (np.minimum(1.0, 2.0 - 2.0 * along), np.minimum(1.0, 2.0 * along))]
    out["parts"] = sorted(parts, key=lambda r: r["factor"])
    if quick is not None and not quick.get("buckling"):
        return out
    if max(r["residual"] for r in rows) > 1e-5:
        lost.append("dokładność rozwiązania")
        out["not_modelled"] = list(dict.fromkeys(lost))
    need98, need_max = target * more98, target * more_max
    out["thin_skin"].update(stress_may_be_higher_pct=[round(100 * (more98 - 1)), round(100 * (more_max - 1))])
    if (sf >= target > sf / more98) or (sf_max >= target > sf_max / more_max):
        pct = round(100 * (max(more98 if sf < need98 else 1.0, more_max if sf_max < need_max else 1.0) - 1))
        out["grid"] = {"ok": False, "about": "strength", "factor": round(min(sf, sf_max), 3), "needed": target, "stress_may_be_higher_pct": pct,
                       "words": ((f"na stykach żeber, ścian i dachu wynik zależy od podziału na elementy o ok. {pct}%, więc w najsłabszym miejscu potrzeba co najmniej {pl_num(f'{target * SCATTER:.3g}')}: pogrub to miejsce",
                                  f"where ribs, walls and the roof meet the result depends on the division into elements by about {pct}%, so the weakest place needs at least {target * SCATTER:.3g}: make this place thicker")
                                 if pct <= round(100 * (SCATTER - 1)) and sf_max < need_max else
                                 (f"podział płyt jest za rzadki, żeby to potwierdzić (prawdziwe naprężenie może być o {pct}% większe): pogrub to miejsce albo sprawdź z mniejszym h_mm",
                                  f"the sheets are divided too coarsely to confirm it (the real stress may be {pct}% higher): make this place thicker or check with a smaller h_mm"))}

    # ---- buckling: always, a thin sheet is never judged without it
    base = float(resolve_buckling_target(spec, target, asked.get("buckling_target_factor"))[0])
    margin_ = max(2.0, target, float(asked.get("buckling_target_factor") or 0.0))
    gc.collect()
    M.hold()
    curved = [(q, knockdown(q["radius"], q["t"])) for q in s.sheets if q["radius"] is not None]
    worst_part = min((k for _q, k in curved), default=1.0)
    node_part = np.full(n, 1.0)
    for q, k in curved:
        node_part[q["ids"]] = k
    t1, table_b = time.perf_counter(), []
    for i, answer in enumerate(_side_by_side(M.buckling, us, 0.5 * free_gb() / (0.05 + 1.5e-5 * (len(M.tri) + len(M.bar))))):       # measured: 0.5 GB for every case at a time with 38 thousand elements
        report_progress(f"Wyboczenie cienkich płyt: układ {i + 1} z {len(us)}…", f"Buckling of the thin sheets: case {i + 1} of {len(us)}…")
        try:
            lam, shapes = answer()
        except Exception as exc:                                                  # no answer is an answer that does not pass
            if type(exc).__name__ == "ComputationCancelled":
                raise
            table_b.append({"name": names[i], "ok": None, "lambda_crit": None, "error": str(exc)[:200]})
            continue
        if not len(lam):
            table_b.append({"name": names[i], "ok": True, "lambda_crit": None})
            continue
        peak = [int(np.argmax(np.linalg.norm(v[:, :3], axis=1))) for v in shapes]
        need = [buckling_need(base, margin_, float(node_part[k])) for k in peak]
        use = min(float(a) / b for a, b in zip(lam, need))
        if curved and float(lam[-1]) < margin_ / worst_part:                      # modes that were not computed may sit in the curved sheet
            use = min(use, float(lam[-1]) * worst_part / margin_)
        ok = False if float(lam[0]) < base else (True if use >= 1.0 else None)
        table_b.append({"name": names[i], "ok": ok, "lambda_crit": round(float(lam[0]), 3), "lambdas": [round(float(v), 3) for v in lam], "use": use, "at_mm": [round(float(v), 1) for v in s.at[peak[0]]],
                        "part": next((q["st"].name for q in [*s.sheets, *s.bars] if peak[0] in q["ids"]), None)})
    oks = [r["ok"] for r in table_b]
    live = [r for r in table_b if r["lambda_crit"] is not None]
    ok = False if False in oks else (None if None in oks else True)
    bk: Dict[str, Any] = {"ok": ok, "status": {True: "ok", False: "fails", None: "inconclusive"}[ok], "level": "exact", "complete": True, "requested": True, "target": base, "cases": [{k: v for k, v in r.items() if k != "use"} for r in table_b],
                          "cases_analysed": len(table_b), "time_s": round(time.perf_counter() - t1, 2), "note": "λ: idealny kształt; dla zakrzywionych płyt wymagane więcej (EN 1993-1-6, klasa C), bo prawdziwa powłoka wybacza się wcześniej"}
    if live:
        g = min(live, key=lambda r: r["use"])
        lam0, goal = float(g["lambda_crit"]), float(g["lambda_crit"]) / max(float(g["use"]), 1e-12)
        bk.update(case=g["name"], lambda_crit=lam0, lambdas=g["lambdas"], target_real=round(goal, 2), at_mm=g["at_mm"], part=g["part"],
                  pl=f"Wyboczenie: idealny kształt przy {pl_num(f'{lam0:.3g}')}-krotnym obciążeniu, układ „{g['name']}”.", en=f"Buckling: the ideal shape at {lam0:.3g} times the load, case “{g['name']}”.")
        if ok is None:
            bk["imperfect"] = {"factor": lam0, "needed": goal}
    out["buckling"] = bk
    if quick is not None:
        return out
    out["meets_target"] = bool(sf >= target and sf_max >= target and ok is True and not out["not_modelled"] and out["load_path_ok"] and not out.get("grid") and not (small or left or listed) and not missed_supports and not out.get("own_weight_missing"))

    # ---- standing, words, view
    if supports and all(z.role == "ground_contact" for z in supports):
        from biotopo.engine.stability import foot_grip

        real, friction = s.at * scale, float(getattr(ld, "floor_friction", 0.3) or 0.3)
        feet, centre, own_n = real[s.held], (real * s.volume[:, None]).sum(0) / s.volume.sum(), own_kg * 9.81 * g_mult
        tip = fc._tipping_report(feet, real, centre, own_n, standing, friction)
        founded = bool(getattr(ld, "founded", False))
        if founded:
            from biotopo.engine.stability import on_foundation

            out["foundation"] = on_foundation(feet, real, rhs, names)
        elif tip:
            out["tipping"], out["may_be_founded"] = tip, True
        if lift is not None:                                                      # the usual check knows no suction: here it is computed on anchored feet, and the anchors are said
            up_ = fc._tipping_report(feet, real, centre, own_n, [("wiatr ssie dach", (lift + dead)[:, :3], float(np.abs((lift + own + dead)[:, :3]).max()), min(1.0, swf)),
                                                                                 *((names[-1], (f + lift + dead)[:, :3], float(np.abs((f + lift + own + dead)[:, :3]).max()), min(1.0, swf)) for f in f_wind.values())], friction)
            out["thin_skin"]["tipping_without_anchors"] = round(float(up_["factor"]), 2)
        patches = fc._contact_patches(SimpleNamespace(nxyz=s.at, h_geo=h), held)
        grip = foot_grip([(zs, s.at[nd], [p[nd] for p in push]) for zs, nd in patches], names, friction)
        if grip is not None and not founded:
            out["feet"] = grip
    notes = [notice("thin_sheets", "Cienkie płyty policzono jako powłoki na prawdziwą grubość, a żyły jako pręty. Założenie: stopy są zakotwione w fundamencie, także na odrywanie przez wiatr. Węzły prętów mają dodany zapas 1,5, a styki płyt 1,25, "
                    "ale ich kształtu ta kontrola nie widzi.",
                    "The thin sheets were computed as shells of their real thickness and the ribs as bars. Assumption: the feet are anchored in the foundation, also against wind lifting them. Joints of bars carry an extra "
                    "factor of 1.5 and seams of sheets 1.25, but this check does not see their shape.", level="info")]
    out["notices"] = [*notes, *(out.get("notices") or []), *fc._check_notices(out, h, float(abs(mesh.volume)), 1, live_g if by_name else 1.0)]
    from biotopo.engine import geometry_audit
    from biotopo.engine.small_patch import small_patch_notice
    from biotopo.plan_forces import listed_notice

    listed_cases, in_project = [c.model_dump(mode="json", exclude_none=True) for c in ld.load_cases], asked.get("load_cases") is None
    down_all = {k: max(-float(v[:, 2].sum()), 0.0) / dyn for k, v in by_name.items()}
    weights = [np.flatnonzero(np.any(by_name[z.name] != 0.0, 1)) for z in load_zones if z.name in by_name and by_name[z.name][:, 2].sum() < -0.5 * np.linalg.norm(by_name[z.name][:, :3].sum(0))]
    lying = [np.flatnonzero(by_name[i.name][:, 2]) for i in getattr(ld, "surface_loads", None) or () if i.name in by_name] + (weights if len(weights) >= 3 else [])          # snow on a half is always computed here
    on = np.unique(np.concatenate(lying)) if lying else np.zeros(0, int)
    half = load_habits.partial_cases(s.at[on], np.ptp(np.asarray(mesh.bounds, float), axis=0), cases if given else [], getattr(ld, "load_combination", "simultaneous") == "separate" and len(by_name) > 1)
    down = -sum(float(np.minimum(r[:, 2], 0.0).sum()) for r in rhs) / max(sum(float(np.abs(r[:, :3]).sum()) for r in rhs), 1e-300)
    stays = None if mode != "short" else load_habits.long_load(mat, sf, target, down, fc._least_ratio(bent) if bent.get("ratio") is not None else None, fc.DEFLECTION_LIMIT, float(mat.E_mpa), getattr(mat, "E_long_mpa", None))
    attach(out, [notice("hole_not_in_design", *geometry_audit.hole_words(gaps)) if gaps else None, small_patch_notice(spec, mesh), load_habits.left_out_notice(left, listed_cases, down_all, in_project), listed_notice(spec, listed), force_amounts.small_notice(spec, seen, small, in_project),
                 fc._own_weight_notice(spec, out.get("own_weight_missing"), asked_own is None and in_project, listed_cases), load_habits.half_load_notice(half, listed_cases),
                 fc._push_notice(listed_cases, flat3(by_name), own[:, :3].ravel(), f_wind is not None, getattr(ld, "load_combination", "simultaneous") == "separate", s.at, held, dyn), load_habits.long_load_notice(stays, sf, target)])
    points = asked.get("view_points")
    if points is not None:
        i, _ = s.nearest(np.asarray(points, float))
        lo, hi = np.asarray(mesh.bounds, float)
        out["view"] = {"vm_mpa": stress.worst[i].astype(np.float32), "cases": names,                                        # no force lines here: two small empty cells
                       "lines": {"solid": np.zeros((2, 2, 2), np.float32), "dirs": np.zeros((2, 2, 2, 3), np.float32), "sigmas": np.zeros((2, 2, 2, 3), np.float32), "bounds_mm": [(float(a), float(b)) for a, b in zip(lo, hi)], "case": names[g98]},
                       **for_the_picture(s, np.asarray(points, float), i, us, names, (bent or {}).get("case"))}
    out["verdict"] = fc.build_verdict(out)
    out["meets_target"] = bool(out["meets_target"] and out["verdict"]["status"] == "pass")
    out["time_s"] = round(time.perf_counter() - t0, 2)
    return out

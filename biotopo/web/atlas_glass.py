"""Panes in the windows of a building, for the picture only: without them a closed hall looks like an open one.

The body, its files and every calculation stay without glass. A pane lies in the middle of the wall that the window goes through, so its edge
hides in the material. Windows are found where the project says so: openings of a wall that do not reach its foot (those are doors), and
cutouts or `opening` zones whose name says window or skylight. What is not clearly a window stays empty.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, List, Optional, Tuple

import numpy as np

BUILDING_MM = 2500.0                                                 # smaller things have openings, not windows
WINDOW = re.compile(r"okn|swietlik|szyb|przeszkl|window|skylight|glaz|glass")
WALL = re.compile(r"scian|szczyt|elewac|fasad|wall|gable|facade")
RAIL = re.compile(r"balustr|barier|porecz|rail|schod|stair")
OPEN = re.compile(r"\bkladk|\bmost(ek|ku|kiem|u|em)?\b.*(piesz|rower|nad |przez |lukow|wiszac)|^mostek|footbridge|\bbridge\b|balustrad|\bpomost|\bmolo\b")      # things in the open air: a gap in a railing holds no glass
DOOR_SILL = 0.05                                                     # an opening that starts this close to the foot of its wall is a door
STEPS = 40                                                           # squares of a curved pane along the longest side of the body
HIDDEN = 0.004                                                       # share of that side by which a curved pane reaches into the material
FLAT = 0.5                                                           # a sheet whose normal has at least this much of the vertical covers what is under it
Piece = Tuple[np.ndarray, np.ndarray]


def _name(o: Any) -> str:
    return unicodedata.normalize("NFKD", str(o.name).lower().replace("ł", "l")).encode("ascii", "ignore").decode()


def is_building(spec: Any) -> bool:
    if spec.external_body is not None:
        return False
    return any(z.role == "room_cavity" for z in spec.zones) or max(spec.bounding_box_mm) * max(1.0, float(spec.loads.model_scale or 1.0)) >= BUILDING_MM


def _tops(spec: Any) -> List[float]:
    """Heights of everything that can be a roof; walls and bars cover nothing."""
    out = [float(z.center[2]) + max(float(z.radius), float(z.height)) for z in spec.zones if z.role in ("room_cavity", "solid_body")]
    for s in spec.strokes:
        if s.kind == "shell":
            out += [float(v) for row in (s.shell_data or {}).get("z_mid_mm") or [] for v in row if v is not None]
        elif s.kind == "plate" and abs(np.asarray(s.plane_normal or (0, 0, 1), float)[2]) >= FLAT * np.linalg.norm(s.plane_normal or (0, 0, 1)):
            out += [float(q[2]) for q in s.points]
        elif s.kind == "wall":
            w = s.wall_data or {}
            u, v = (np.asarray(w.get(k, d), float) for k, d in (("u", (1, 0, 0)), ("v", (0, 0, 1))))
            n = np.cross(u, v)
            if len(w.get("outline_uv_mm") or []) and abs(n[2]) >= FLAT * np.linalg.norm(n):
                out += [float(w.get("origin_mm", (0, 0, 0))[2] + q[0] * u[2] + q[1] * v[2]) for q in w["outline_uv_mm"]]
    return out


def in_the_open(spec: Any) -> bool:
    """A footbridge, a railing, a fence: walls with gaps and nothing over them. Glass there would close what is meant to be open."""
    title = unicodedata.normalize("NFKD", str(spec.project_name).lower().replace("ł", "l").replace("_", " ")).encode("ascii", "ignore").decode()
    if OPEN.search(title):
        return True
    walls = [s for s in spec.strokes if s.kind == "wall" and len((s.wall_data or {}).get("outline_uv_mm") or []) and s.wall_data.get("openings_uv_mm")]
    if not walls:
        return False
    feet, heads = [], []
    for s in walls:
        w = s.wall_data
        z = [float(w.get("origin_mm", (0, 0, 0))[2] + q[0] * w.get("u", (1, 0, 0))[2] + q[1] * w.get("v", (0, 0, 1))[2]) for q in w["outline_uv_mm"]]
        feet.append(min(z)), heads.append(max(z))
    return max(_tops(spec), default=-np.inf) < min(feet) + 0.75 * (max(heads) - min(feet))      # the highest sheet is the deck between the walls, not a roof


def _in_wall(st: Any) -> List[Piece]:
    """Openings of a flat, standing wall."""
    from manifold3d import triangulate

    w = st.wall_data or {}
    u, v = (np.asarray(w.get(k, d), float) for k, d in (("u", (1, 0, 0)), ("v", (0, 0, 1))))
    outline = np.asarray(w.get("outline_uv_mm") or [], float)
    if len(outline) < 3 or RAIL.search(_name(st)) or not (WALL.search(_name(st)) or WINDOW.search(_name(st))):
        return []
    u, v = u / np.linalg.norm(u), v / np.linalg.norm(v)
    if abs(np.cross(u, v)[2]) > 0.5:                                 # a floor
        return []
    place = lambda uv: np.asarray(w.get("origin_mm", (0, 0, 0)), float) + uv[:, :1] * u + uv[:, 1:] * v          # noqa: E731
    foot, top = place(outline)[:, 2].min(), place(outline)[:, 2].max()
    out = []
    for poly in w.get("openings_uv_mm") or []:
        uv = np.asarray(poly, float)
        if len(uv) < 3 or place(uv)[:, 2].min() < foot + DOOR_SILL * (top - foot):
            continue
        if np.sum(uv[:, 0] * np.roll(uv[:, 1], -1) - np.roll(uv[:, 0], -1) * uv[:, 1]) < 0:
            uv = uv[::-1]
        faces = np.asarray(triangulate([uv]))
        if len(faces):
            out.append((place(uv), faces))
    return out


def _sheet(st: Any, step: float) -> Optional[np.ndarray]:
    """The middle of a shell or of a standing plate as a grid of points [i, j, xyz]."""
    if st.kind == "shell":
        from scipy.ndimage import map_coordinates

        d = st.shell_data or {}
        g, raw = d.get("grid") or {}, d.get("z_mid_mm")
        if not raw:
            return None
        z = np.array([[np.nan if q is None else float(q) for q in row] for row in raw])
        h, (nx, ny) = float(g["h_mm"]), z.shape
        i, j = (np.linspace(0, n - 1, max(2, int(np.ceil((n - 1) * h / step)) + 1)) for n in (nx, ny))
        gi, gj = np.meshgrid(i, j, indexing="ij")
        lost = map_coordinates((~np.isfinite(z)).astype(float), [gi, gj], order=1) > 0
        zz = map_coordinates(np.nan_to_num(z), [gi, gj], order=1)
        return np.stack([float(g["x0_mm"]) + gi * h, float(g["y0_mm"]) + gj * h, np.where(lost, np.nan, zz)], axis=-1)
    p = np.asarray(st.points, float)
    if st.kind != "plate" or len(p) < 2 or not st.width_start:
        return None
    along = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    s = np.linspace(0, along[-1], max(2, int(np.ceil(along[-1] / step)) + 1))
    line = np.stack([np.interp(s, along, p[:, k]) for k in range(3)], axis=-1)
    if np.ptp(p[:, 2]) > 0.2 * along[-1] or abs(np.asarray(st.plane_normal or (0, 0, 1), float)[2]) > 0.3:
        return None                                                  # only a plate that stands along a level line has windows
    half = 0.5 * float(st.width_start)
    t = np.linspace(-half, half, max(2, int(np.ceil(2 * half / step)) + 1))
    return line[:, None, :] + t[None, :, None] * np.array([0.0, 0.0, 1.0])


def _within(sheet: np.ndarray, depth: np.ndarray) -> Optional[Piece]:
    """The part of a sheet where `depth` is below zero, cut cleanly at zero."""
    ni, nj = sheet.shape[:2]
    p, d = sheet.reshape(-1, 3), np.where(np.isfinite(sheet[..., 2]), depth, 1e6).reshape(-1)
    n = np.arange(ni * nj).reshape(ni, nj)
    a, b, c, e = (q.reshape(-1) for q in (n[:-1, :-1], n[1:, :-1], n[1:, 1:], n[:-1, 1:]))
    points: List[np.ndarray] = []
    faces: List[Tuple[int, int, int]] = []
    for tri in np.concatenate([np.c_[a, b, c], np.c_[a, c, e]]):
        if not (d[tri] < 0).any() or (d[tri] > 1e5).any():
            continue
        ring = []
        for q, r in zip(tri, np.roll(tri, -1)):
            if d[q] < 0:
                ring.append(p[q])
            if (d[q] < 0) != (d[r] < 0):
                ring.append(p[q] + (p[r] - p[q]) * d[q] / (d[q] - d[r]))
        first = len(points)
        points += ring
        faces += [(first, first + k, first + k + 1) for k in range(1, len(ring) - 1)]
    return (np.array(points), np.array(faces)) if faces else None


def _cut(st: Any, targets: List[Any], step: float) -> List[Piece]:
    """A window cut through a curved wall or a roof."""
    from biotopo.engine.topo_solver import _eval_stroke_direct, _stroke_samples

    out = []
    for t in targets:
        sheet = _sheet(t, step)
        if sheet is None or st.applies_to and t.name not in st.applies_to:
            continue
        x, y, z = (np.nan_to_num(sheet[..., k]) for k in range(3))
        piece = _within(sheet, np.asarray(_eval_stroke_direct(x, y, z, st, _stroke_samples(st)), float) - HIDDEN * STEPS * step)
        if piece:
            out.append(piece)
    return out


def _round(z: Any, body: np.ndarray) -> List[Piece]:
    """A round window: its rim is measured on the finished body, because nobody wrote down where a grown wall runs."""
    if z.shape not in ("cylinder", "ellipsoid", "sphere", "box"):
        return []
    k = "xyz".index(z.axis)
    a, b = [q for q in range(3) if q != k]
    off, r = body - np.asarray(z.center, float), float(z.radius)
    away = np.hypot(off[:, a], off[:, b])
    near = (np.abs(away - r) < 0.12 * r) & (np.abs(off[:, k]) < 0.5 * float(z.height) + 0.5 * r)
    if near.sum() < 24:
        return []
    turn, deep, n = np.arctan2(off[near, b], off[near, a]), off[near, k], 24
    at = np.floor((turn + np.pi) / (2 * np.pi) * n).astype(int) % n
    rim = np.array([0.5 * (deep[at == i].min() + deep[at == i].max()) if (at == i).any() else np.nan for i in range(n)])
    known = np.flatnonzero(np.isfinite(rim))
    if len(known) < 0.6 * n:                                          # open on one side: there is nothing to hold a pane
        return []
    rim = np.interp(np.arange(n), known, rim[known], period=n)
    angle = (np.arange(n) + 0.5) / n * 2 * np.pi - np.pi
    p = np.zeros((n + 1, 3))
    p[1:, a], p[1:, b], p[1:, k], p[0, k] = 1.04 * r * np.cos(angle), 1.04 * r * np.sin(angle), rim, rim.mean()
    return [(p + np.asarray(z.center, float), np.array([(0, 1 + i, 1 + (i + 1) % n) for i in range(n)]))]


def panes(spec: Any, body: np.ndarray) -> Optional[Piece]:
    """(points in mm, triangles) of all the glass; None when the thing has no windows. `body`: vertices of the finished body."""
    if not is_building(spec) or in_the_open(spec):
        return None
    step = max(spec.bounding_box_mm) / STEPS
    sheets = [s for s in spec.strokes if s.kind in ("shell", "plate")]
    pieces: List[Piece] = []
    for s in spec.strokes:
        if s.kind == "wall":
            pieces += _in_wall(s)
        elif s.kind == "cutout" and s.points and WINDOW.search(_name(s)):
            pieces += _cut(s, sheets, step)
    for z in spec.zones:
        if z.role == "opening" and WINDOW.search(_name(z)):
            pieces += _round(z, body)
    if not pieces:
        return None
    starts = np.cumsum([0, *(len(p) for p, _ in pieces)])
    points, same = np.unique(np.round(np.concatenate([p for p, _ in pieces]), 3), axis=0, return_inverse=True)
    return points, same.reshape(-1)[np.concatenate([f + s for (_, f), s in zip(pieces, starts)])]

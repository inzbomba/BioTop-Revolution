"""Workmanship of a drawn form: limbs end in the thing and not beside it, openings leave the edge of a plate whole, the edge for a person is soft.

Why (30 December 2026, three forms from a real AI, imagination 92%): the idea was good and the body was ragged. Measured from the real outline of the
plates, the AI had drawn rims and the ends of limbs along the full width of a plate, but the corners of that plate are round, so they ended up to 60 mm
beside it, as horns and stubs. Openings left a strip thinner than two cells of the grid, or cut the edge.

`refine` moves only what is near an edge, by as little as it takes, and never straightens a line: the silhouette, the forces, the supports and the
thicknesses stay. Everything is measured in the flat plan of the plate (`Sheet`), with the same frames, corners and ends as `topo_solver` draws it.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from biotopo.models import BionicSpec, OrganicStroke
from biotopo.notices import names, notice

RIM_SHARE, RIM_THICK, RIM_CELLS = 0.065, 1.7, 3.0                    # what an opening leaves of a plate at its edge: share of its width, of its thickness, cells of the grid
SMALLEST = 0.55                                                      # an opening is not made smaller than this share of itself
FREE_REACH = 5.0                                                     # a loose end this many own radii from the next part was meant to reach it
CURL = 0.036                                                         # rise of the turned edge as a share of the smaller side
_BODY = re.compile(r"siedzi|siad|oparci|zag[łl][óo]w|le[żz]|seat|backrest|back_?rest|headrest|lounge", re.I)     # what a person sits on or leans against
KNEE = 25.0                                                          # a rod turns at most this much [degrees] from one stretch as long as it is thick to the next: a bend of about 4.5 radii
FORK = (35.0, 80.0)                                                  # a branch that leaves a limb between these angles gets a root along the limb
TIP = 0.10                                                           # how far from a tip between an opening and the edge its rounding begins, as a share of the width of the plate
ASK_REACH = 0.22                                                     # ...and up to this share of the size of the thing the program asks


def _ease(x: np.ndarray, a: float, b: float) -> np.ndarray:
    """0 below `a`, 1 above `b`, soft between."""
    t = np.clip((np.asarray(x, float) - a) / np.maximum(np.asarray(b, float) - a, 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


class Sheet:
    """A plate as people see it: s along it, u across it [mm], v out of it, and its real outline with round corners."""

    def __init__(self, st: OrganicStroke) -> None:
        from biotopo.engine.topo_solver import _stroke_samples

        self.st, self.name = st, st.name
        p = np.array([q[0] for q in _stroke_samples(st)], float)
        r = np.array([q[1] for q in _stroke_samples(st)], float)
        keep = np.r_[True, np.linalg.norm(np.diff(p, axis=0), axis=1) > 1e-4]
        self.p, r = p[keep], r[keep]
        d = np.diff(self.p, axis=0)
        self.len = np.linalg.norm(d, axis=1)
        self.t = d / self.len[:, None]
        self.cum = np.r_[0.0, np.cumsum(self.len)]
        self.long = float(self.cum[-1])
        self._frames()
        f = self.cum / self.long
        pair = lambda a, b, other: other if a is None and b is None else 0.5 * ((a if a is not None else b) + ((b if b is not None else a) - (a if a is not None else b)) * f)  # noqa: E731
        self.hw = np.maximum(pair(st.width_start, st.width_end, r * max(0.04, float(st.flatten_y))), 1.0)
        self.ht = float(np.mean(pair(st.thickness_start, st.thickness_end, r * max(0.04, float(st.flatten_z)))))
        self.wide = 2.0 * float(self.hw.max())
        self.soft = bool(st.edge_curl_mm)                              # a soft edge: the round corners reach to the very end
        e = self.ht if self.soft else 0.0
        s = np.unique(np.r_[np.linspace(-e, self.long + e, 121), -e + (self.long + 2 * e) * 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, 81)))])
        w = self.half(s)
        if not self.soft:
            s, w = np.r_[-self.ht, s, self.long + self.ht], np.r_[w[0], w, w[-1]]
        self.edge = np.r_[np.c_[s, w], np.c_[s[::-1], -w[::-1]]]

    def _frames(self) -> None:
        n, up = self.st.plane_normal, np.array([0.0, 0.0, 1.0])
        us, vs, last = [], [], None
        for t in self.t:
            if n is not None:
                v = np.asarray(n, float) / max(float(np.linalg.norm(n)), 1e-9)
                v = v - (v @ t) * t
                if np.linalg.norm(v) > 1e-4:
                    v /= np.linalg.norm(v)
                    u = np.cross(v, t)
                else:
                    u = np.cross([1.0, 0.0, 0.0] if abs(t[2]) > 0.94 else up, t)
                    u /= np.linalg.norm(u)
                    v = np.cross(t, u)
            else:
                if last is None:
                    u = np.array([1.0, 0.0, 0.0]) if abs(t[2]) > 0.94 else np.cross(up, t)
                    u = u / np.linalg.norm(u)
                    if abs(t[2]) <= 0.94 and abs(u[0]) > 0.1 and u[0] < 0.0:
                        u = -u
                else:
                    u = last - (last @ t) * t
                    u = u / max(float(np.linalg.norm(u)), 1e-6)
                v = np.cross(t, u)
            last = u
            us.append(u)
            vs.append(v)
        self.u, self.v = np.array(us), np.array(vs)

    def half(self, s: np.ndarray) -> np.ndarray:
        """Half of the width at `s`, with the round corners of both ends."""
        w = np.interp(s, self.cum, self.hw)
        c = float(self.st.corner_mm or 0.0)
        if c <= 0.0:
            return w
        rc = np.minimum(np.minimum(c, w), 0.5 * self.long)
        end = np.clip(np.minimum(s, self.long - s) + (self.ht if self.soft else 0.0), 0.0, None)
        return w - rc + np.sqrt(np.maximum(rc ** 2 - np.maximum(rc - end, 0.0) ** 2, 0.0))

    def away(self, a: np.ndarray) -> np.ndarray:
        """+1 or -1: the side of v that looks away from the person; 0 when nobody touches this plate."""
        if not self.soft and not self.st.flat_top:
            return np.zeros(len(a))
        i = np.clip(np.searchsorted(self.cum, a[:, 0], side="right") - 1, 0, len(self.t) - 1)
        if self.st.flat_top:
            return np.where(self.v[i][:, 2] >= 0.0, -1.0, 1.0)
        up = np.where(self.v[i] @ np.asarray(self.st.plane_normal if self.st.plane_normal is not None else (0.0, 0.0, 1.0), float) >= 0.0, 1.0, -1.0)
        return up * math.copysign(1.0, float(self.st.edge_curl_mm))

    def under_skin(self, a: np.ndarray, height: np.ndarray, r: np.ndarray, sink: bool = False) -> np.ndarray:
        """The height at which a rod of radius `r` does not stick out on the side of the person (`sink`: nor much on the other one)."""
        side, least = self.away(a), np.maximum(r - 0.9 * self.ht, 0.0)
        side = np.where(side != 0.0, side, np.where(height >= 0.0, 1.0, -1.0))
        h = height * side
        return side * np.clip(h, np.where(self.away(a) != 0.0, least, 0.0 if sink else -np.inf), np.maximum(self.ht - 0.35 * r, least) if sink else np.inf)

    def bow(self, a: np.ndarray) -> np.ndarray:
        """How far the middle of the plate lies out of its plane at (s, u), where its edge is turned."""
        from biotopo.engine.topo_solver import edge_curl

        a = np.atleast_2d(np.asarray(a, float))
        if not self.st.edge_curl_mm or self.st.flat_top:
            return np.zeros(len(a))
        i = np.clip(np.searchsorted(self.cum, a[:, 0], side="right") - 1, 0, len(self.t) - 1)
        up = np.where(self.v[i] @ np.asarray(self.st.plane_normal if self.st.plane_normal is not None else (0.0, 0.0, 1.0), float) >= 0.0, 1.0, -1.0)
        w = np.interp(a[:, 0], self.cum, self.hw)
        return up * edge_curl(np.abs(a[:, 1]), np.minimum(a[:, 0], self.long - a[:, 0]) + self.ht, w, np.minimum(np.minimum(max(float(self.st.corner_mm or 0.0), 1.0), w), 0.5 * self.long), float(self.st.edge_curl_mm))[0]

    def flat(self, q: np.ndarray) -> np.ndarray:
        """(s, u, v) of points in space."""
        q = np.atleast_2d(np.asarray(q, float))
        best, out = np.full(len(q), np.inf), np.zeros((len(q), 3))
        for i in range(len(self.t)):
            off = q - self.p[i]
            a = off @ self.t[i]
            c = np.clip(a, -np.inf if i == 0 else 0.0, np.inf if i == len(self.t) - 1 else self.len[i])
            d = np.abs(a - np.clip(a, 0.0, self.len[i])) + 1e-3 * np.linalg.norm(off - np.outer(a, self.t[i]), axis=1)
            hit = d < best
            best[hit] = d[hit]
            out[hit] = np.stack([self.cum[i] + c, off @ self.u[i], off @ self.v[i]], 1)[hit]
        return out

    def space(self, a: np.ndarray) -> np.ndarray:
        a = np.atleast_2d(np.asarray(a, float))
        i = np.clip(np.searchsorted(self.cum, a[:, 0], side="right") - 1, 0, len(self.t) - 1)
        return self.p[i] + (a[:, 0] - self.cum[i])[:, None] * self.t[i] + a[:, 1:2] * self.u[i] + a[:, 2:3] * self.v[i]

    def inside(self, a: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """(distance to the edge in the plan, positive inside; unit direction towards the inside)."""
        x = np.atleast_2d(np.asarray(a, float))[:, :2]
        b = np.roll(self.edge, -1, axis=0)
        e = b - self.edge
        t = np.clip(((x[:, None] - self.edge) * e).sum(2) / np.maximum((e * e).sum(1), 1e-12), 0.0, 1.0)
        off = x[:, None] - (self.edge + t[..., None] * e)
        d = np.linalg.norm(off, axis=2)
        k = d.argmin(1)
        near, way = d[np.arange(len(x)), k], off[np.arange(len(x)), k]
        within = (np.abs(x[:, 1]) < self.half(x[:, 0])) & (x[:, 0] > -self.ht) & (x[:, 0] < self.long + self.ht)
        sign = np.where(within, 1.0, -1.0)
        away = e[k][:, ::-1] * np.array([1.0, -1.0])                 # on the edge itself: across it
        way = np.where(near[:, None] > 1e-6, sign[:, None] * way, away)
        mid = np.array([0.5 * self.long, 0.0]) - x
        way = np.where((near[:, None] <= 1e-6) & ((way * mid).sum(1)[:, None] < 0.0), -way, way)
        return sign * near, way / np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-12)

    def pulled_in(self, a: np.ndarray, depth: np.ndarray) -> np.ndarray:
        """The nearest points of the plan at least `depth` from the edge."""
        x = np.atleast_2d(np.asarray(a, float))[:, :2].copy()
        for _ in range(12):
            d, way = self.inside(x)
            lack = np.maximum(depth - d, 0.0)
            if float(lack.max()) < 0.05:
                break
            x += lack[:, None] * way
        return x


# ------------------------------------------------------------------------------------------------ rods as they are drawn
def _curve(points: Sequence[Sequence[float]], per: int) -> np.ndarray:
    """Points on the drawn curve, `per` for every part between two control points: the thickness follows their number, so it stays."""
    p = np.asarray(points, float)
    if len(p) == 2:
        return p[0] + np.linspace(0.0, 1.0, per + 1)[:, None] * (p[1] - p[0])
    out = []
    for i in range(len(p) - 1):
        a, b, c, d = p[max(0, i - 1)], p[i], p[i + 1], p[min(len(p) - 1, i + 2)]
        t = np.arange(per)[:, None] / per
        out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 + (3 * b - a - 3 * c + d) * t ** 3))
    return np.vstack([*out, p[-1:]])


def _along(p: np.ndarray) -> np.ndarray:
    return np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]


def _radii(st: OrganicStroke, n: int) -> np.ndarray:
    return np.linspace(float(st.radius_start), float(st.radius_end), n)


def _bar(st: OrganicStroke) -> bool:
    return st.kind == "spine" and len(st.points) > 1


def _gap(st: OrganicStroke, q: np.ndarray) -> float:
    """Distance of a point from the skin of a part."""
    from biotopo.engine.topo_solver import _eval_stroke_direct, _stroke_samples

    g = np.asarray(q, np.float32).reshape(3, 1, 1, 1)
    return float(_eval_stroke_direct(g[0], g[1], g[2], st, _stroke_samples(st))[0, 0, 0])


def _held(spec: BionicSpec, q: np.ndarray, r: float) -> bool:
    """Does this end stand on a support or carry a force?"""
    for z in spec.zones:
        if z.role in ("anchor", "ground_contact", "load") and float(np.linalg.norm(q - np.asarray(z.center, float))) <= max(1.3 * float(z.radius), 0.6 * float(z.height)) + r:
            return True
    return False


def _drawn_by_hand(spec: BionicSpec) -> bool:
    """A form of rods and plates drawn on the grid, in its own size or to scale. Buildings with a skin have rules of their own (`thin_skin`, `force_sketch`)."""
    from biotopo.engine.thin_skin import thin_sheets
    from biotopo.engine.topo_solver import is_architectural_or_room_spec

    return not (spec.external_body is not None or any(st.kind in ("shell", "wall") for st in spec.strokes) or thin_sheets(spec) or is_architectural_or_room_spec(spec))


def sheets(spec: BionicSpec) -> List[Sheet]:
    """The plates whose edge the program knows exactly."""
    if not _drawn_by_hand(spec):
        return []
    return [Sheet(st) for st in spec.strokes if st.kind == "plate" and len(st.points) > 1 and st.mode_hint in (None, "solid_shell")]


def loose_ends(spec: BionicSpec) -> List[Dict[str, Any]]:
    """Ends of rods that touch nothing: {name, end, gap_mm to the skin of the next part, part, towards: does the end point at it}. A petal that opens into the
    air points at nothing. The part from which the rod itself grows does not count near its root."""
    solid = [st for st in spec.strokes if st.kind in ("spine", "plate", "ring") and st.points]
    out, size = [], float(max(spec.bounding_box_mm))
    for st in (q for q in solid if _bar(q)):
        p = _curve(st.points, 8)
        s = _along(p)
        for end in (0, -1):
            r = float(st.radius_start if end == 0 else st.radius_end)
            if _held(spec, p[end], r):
                continue
            way = (p[end] - p[2 if end == 0 else -3])
            way = way / max(float(np.linalg.norm(way)), 1e-9)
            joined, near = False, []
            for other in solid:
                if other is st:
                    continue
                gap = _gap(other, p[end]) - r
                if gap <= -0.3 * r:
                    joined = True
                    break
                if gap > ASK_REACH * size:
                    continue
                if gap > 0.0:                                        # a twig stands near the limb from which it grew: that is no miss
                    away = np.abs(s - s[end])
                    if any(_gap(other, p[i]) <= 0.3 * r for i in np.flatnonzero(away < 4.0 * (gap + 2.0 * r))[::3]):
                        continue
                on = min(_gap(other, p[end] + k * (max(gap, 0.0) + r) * way) - r for k in (0.5, 1.0, 1.5))
                near.append((not (gap <= 1.5 * r or on <= 0.5 * gap), gap, other.name))
            if not joined and near:
                aside, gap, part = min(near)
                out.append({"name": st.name, "end": end, "gap_mm": gap, "r": r, "part": part, "towards": not aside})
    return out


def report(spec: BionicSpec, voxel_mm: float = 0.0) -> Dict[str, List[Dict[str, Any]]]:
    """What is wrong with the workmanship, in numbers: `beside` (rods beside a plate), `openings` (strip left at the edge), `loose` (ends in the air)."""
    beside, holes = [], []
    plates = sheets(spec)
    for sh in plates:
        for st in spec.strokes:
            if _bar(st):
                p = _curve(st.points, 8)
                r = _radii(st, len(p))
                hit = _in_runs(_beside(sh, sh, p, r)[0] & ~_on_another(plates, sh, p, r), p, r)
                if hit.any():
                    beside.append({"name": st.name, "plate": sh.name, "axis_out_mm": float(-sh.inside(sh.flat(p))[0][hit].min()), "long_mm": float(_along(p)[hit].max() - _along(p)[hit].min())})
        for st in _openings(spec, sh):
            a = sh.flat(_curve(st.points, 6))
            holes.append({"name": st.name, "plate": sh.name, "strip_mm": float((sh.inside(a)[0] - _radii(st, len(a))).min()), "need_mm": _rim(sh, voxel_mm)})
    return {"beside": beside, "openings": holes, "loose": loose_ends(spec)}


# ------------------------------------------------------------------------------------------------ openings
def _rim(sh: Sheet, voxel_mm: float) -> float:
    return max(RIM_SHARE * sh.wide, RIM_THICK * 2.0 * sh.ht, RIM_CELLS * voxel_mm)


def _openings(spec: BionicSpec, sh: Sheet) -> List[OrganicStroke]:
    """Openings that lie in this plate. One whose axis runs out through the edge is a slot that somebody wanted; one round a screw or a force stays where it is."""
    out = []
    for st in spec.strokes:
        if st.kind != "cutout" or not st.points or (st.applies_to and sh.name not in st.applies_to and (sh.st.group or "") not in st.applies_to):
            continue
        a = sh.flat(np.asarray(st.points, float) if len(st.points) < 2 else _curve(st.points, 6))
        r = max(float(st.radius_start), float(st.radius_end))
        if np.abs(a[:, 2]).min() > sh.ht + r or sh.inside(a)[0].min() <= 0.0 or r > 0.3 * sh.wide:
            continue
        if any(z.role in ("anchor", "ground_contact") and _touches(z, _curve(st.points, 6) if len(st.points) > 1 else np.asarray(st.points, float), r) for z in spec.zones):
            continue
        out.append(st)
    return out


def _touches(z: Any, p: np.ndarray, r: float) -> bool:
    return float(np.linalg.norm(p - np.asarray(z.center, float), axis=1).min()) < float(z.radius) + r


def _settle_openings(spec: BionicSpec, sh: Sheet, voxel_mm: float) -> Dict[str, OrganicStroke]:
    """The openings moved away from the edge and from each other, and made smaller only where moving is not enough."""
    mine = _openings(spec, sh)
    if not mine:
        return {}
    rim, was = _rim(sh, voxel_mm), [sh.flat(np.asarray(st.points, float)) for st in mine]
    fine = [np.linspace(0.0, len(a) - 1.0, max(2, 5 * (len(a) - 1) + 1)) for a in was]
    thick = [np.interp(f, [0.0, max(len(a) - 1.0, 1e-9)], [st.radius_start, st.radius_end]) for f, a, st in zip(fine, was, mine)]
    at = lambda i, a: np.stack([np.interp(fine[i], np.arange(len(a)), a[:, c]) for c in (0, 1)], 1)  # noqa: E731
    now, k = [a[:, :2].copy() for a in was], np.ones(len(mine))

    def lacks() -> np.ndarray:
        x = [at(i, a) for i, a in enumerate(now)]
        out = np.zeros(len(mine))
        for i in range(len(mine)):
            out[i] = float((rim + k[i] * thick[i] - sh.inside(x[i])[0]).max())
            for j in range(len(mine)):
                if j != i:
                    d = np.linalg.norm(x[i][:, None] - x[j][None], axis=2) - k[i] * thick[i][:, None] - k[j] * thick[j][None]
                    out[i] = max(out[i], rim - float(d.min()))
        return out

    before = lacks()
    for turn in range(240):
        push = [np.zeros_like(a) for a in now]
        x = [at(i, a) for i, a in enumerate(now)]
        for i in range(len(mine)):
            share = np.maximum(1.0 - np.abs(fine[i][:, None] - np.arange(len(now[i]))[None]), 0.0)     # how much a point of the axis belongs to each control point
            d, way = sh.inside(x[i])
            lack = np.maximum(rim + k[i] * thick[i] - d, 0.0)
            move = lack[:, None] * way
            for j in range(len(mine)):
                if j != i:
                    off = x[i][:, None] - x[j][None]
                    far = np.linalg.norm(off, axis=2)
                    short = rim + k[i] * thick[i][:, None] + k[j] * thick[j][None] - far
                    b = short.argmax(1)
                    m = np.arange(len(b))
                    move += 0.5 * np.maximum(short[m, b], 0.0)[:, None] * off[m, b] / np.maximum(far[m, b], 1e-6)[:, None]
            whole = move[np.linalg.norm(move, axis=1).argmax()]
            push[i] = 0.5 * np.repeat(whole[None], len(now[i]), 0) + 0.5 * (share.T @ move) / np.maximum(share.sum(0)[:, None], 1e-9)
        now = [a + 0.5 * q for a, q in zip(now, push)]
        short = lacks()
        if short.max() < 0.3:
            break
        if turn >= 40:
            k = np.where(short > 0.3, np.maximum(k * 0.985, SMALLEST), k)
    out = {}
    for st, a, b, kk, old in zip(mine, was, now, k, before):
        if old < 0.5:
            continue
        new = st.model_copy(deep=True)
        q = np.asarray(st.points, float) + sh.space(np.c_[b, a[:, 2]]) - sh.space(a)
        new.points = [tuple(round(float(v), 2) for v in p) for p in q]
        new.radius_start, new.radius_end = round(float(st.radius_start) * float(kk), 2), round(float(st.radius_end) * float(kk), 2)
        out[st.name] = new
    return out


# ------------------------------------------------------------------------------------------------ rods beside a plate
def _beside(sh: Sheet, new: Sheet, p: np.ndarray, r: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """(which points of a rod run beside the plate along its edge, how far each would have to move to run on the edge). `new`: the plate with its edge turned.
    A rod that crosses the edge or leaves it at an angle is on its way somewhere, so it stays."""
    a = sh.flat(p)
    height = a[:, 2] - sh.bow(a)
    d, way = sh.inside(a)
    depth = np.maximum(0.4 * sh.ht, r - sh.ht)
    t = np.gradient(p, axis=0)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
    i = np.clip(np.searchsorted(sh.cum, a[:, 0], side="right") - 1, 0, len(sh.t) - 1)
    along_edge = np.abs((t * sh.t[i]).sum(1) * way[:, 1] - (t * sh.u[i]).sum(1) * way[:, 0])
    hit = (d < -0.3 * r) & (d > -0.24 * sh.wide) & (np.abs(height) < sh.ht + 0.05 * sh.wide + r) & (along_edge > 0.88)
    x = sh.pulled_in(a, depth)
    lies = _ease(np.linalg.norm(np.cross(t, sh.v[i]), axis=1), 0.6, 0.9)
    rides = (1.0 - _ease(np.abs(height), sh.ht + r, 2.0 * (sh.ht + r))) * _ease(d, -0.05 * sh.wide, 0.0)      # what already lies in the plate follows its turned edge
    low = np.clip(new.under_skin(a, height, r) - height, -1.2 * r, 1.2 * r) * lies * (1.0 - _ease(np.abs(height), sh.ht + 0.3 * r, sh.ht + r))      # and makes no bump where people sit
    ride = (rides * (new.bow(a) - sh.bow(a) + low))[:, None] * new.v[i]
    move = sh.space(np.c_[x, new.under_skin(a, np.clip(height, -0.6 * sh.ht, 0.6 * sh.ht), r) + new.bow(x)]) - sh.space(a)
    return hit, np.where(hit[:, None], move, ride)


def _on_another(plates: Sequence[Sheet], sh: Sheet, p: np.ndarray, r: np.ndarray) -> np.ndarray:
    """Beside this plate, but in or on another one: nothing hangs there."""
    held = np.zeros(len(p), bool)
    for other in plates:
        if other is not sh:
            a = other.flat(p)
            held |= (other.inside(a)[0] > 0.0) & (np.abs(a[:, 2]) < other.ht + r)
    return held


def _in_runs(hit: np.ndarray, p: np.ndarray, r: np.ndarray) -> np.ndarray:
    """Without the places where a rod only touches the line of the edge in passing."""
    s, out = _along(p), hit.copy()
    turns = np.flatnonzero(np.diff(np.r_[0, hit.astype(int), 0]))
    for m, n in zip(turns[::2], turns[1::2]):
        if s[n - 1] - s[m] < 2.0 * float(r[m:n].max()):
            out[m:n] = False
    return out


def _calm(s: np.ndarray, move: np.ndarray, reach: float) -> np.ndarray:
    """The same moves without sudden changes along the rod, so that a limb under a seat stays one line and gets no waves."""
    w = np.exp(-0.5 * ((s[:, None] - s[None]) / max(reach, 1e-9)) ** 2) * np.gradient(s)[None]
    return w @ move / np.maximum(w.sum(1, keepdims=True), 1e-12)


def _spread(p: np.ndarray, hit: np.ndarray, move: np.ndarray, stay: Tuple[bool, bool]) -> np.ndarray:
    """The moves of the parts beside a plate, carried on softly along the rod, so that its line stays one line."""
    if not hit.any():
        return move
    s, runs, out = _along(p), [], np.zeros_like(p)
    edges = np.flatnonzero(np.diff(np.r_[0, hit.astype(int), 0]))
    for a, b in zip(edges[::2], edges[1::2]):
        size = float(np.linalg.norm(move[a:b], axis=1).max())
        far = np.maximum(np.maximum(s[a] - s, s - s[b - 1]), 0.0)
        room = [s[a] if stay[0] else np.inf, s[-1] - s[b - 1] if stay[1] else np.inf]
        reach = np.where(s < s[a], min(7.0 * size, room[0]), min(7.0 * size, room[1]))
        w = 1.0 - _ease(far / np.maximum(reach, 1e-9), 0.0, 1.0)
        runs.append((w, move[np.clip(np.arange(len(p)), a, b - 1)]))
    own = []
    for i, (w, _m) in enumerate(runs):                               # beside one plate only that plate counts; between two of them the nearer one counts more
        for j, (other, _m2) in enumerate(runs):
            w = w if i == j else w * (1.0 - other) + 1e-9 * (other < 1.0)
        own.append(w)
    total, most = np.maximum(sum(own), 1e-12), np.max([w for w, _m in runs], axis=0)
    for w, (_w, m) in zip(own, runs):
        out += (w / total * most)[:, None] * m
    return out + (1.0 - most)[:, None] * np.where(hit[:, None], 0.0, move)


def _ends_in(sh: Sheet, p: np.ndarray, r: np.ndarray, end: int) -> np.ndarray:
    """A rod that ends at a plate ends in it: the round tip stays under the skin, and the way there is one soft line."""
    a = sh.flat(p[end][None])
    rr, height = float(r[end]), float(a[0, 2] - sh.bow(a)[0])
    d = float(sh.inside(a)[0][0])
    want = float(sh.under_skin(a, np.array([height]), np.array([rr]), sink=True)[0])
    if abs(height) > sh.ht + 1.6 * rr or d < -0.24 * sh.wide or (d > rr + 0.3 * sh.ht and abs(height - want) < 0.5):
        return np.zeros_like(p)
    x = sh.pulled_in(a, np.array([1.3 * rr + 0.5 * sh.ht]))
    move = (sh.space(np.c_[x, [want + float(sh.bow(x)[0])]]) - sh.space(a))[0]
    return _fading(_along(p), end, move)


def _fading(s: np.ndarray, end: int, move: np.ndarray) -> np.ndarray:
    """A move of one end that dies away along the rod: far enough to stay one soft line, no further."""
    reach = min(0.45 * float(s[-1]), 7.0 * float(np.linalg.norm(move)))
    return (1.0 - _ease(np.abs(s - s[end]) / max(reach, 1e-9), 0.0, 1.0))[:, None] * move


def _turn(p: np.ndarray, r: np.ndarray) -> np.ndarray:
    """The angle [degrees] at each point of a rod between the stretch before it and the one after it, both as long as the rod is thick there."""
    s = _along(p)
    if s[-1] < 1e-6:
        return np.zeros(len(p))
    at = lambda x: np.stack([np.interp(x, s, p[:, c]) for c in range(3)], 1)  # noqa: E731
    w = np.minimum(2.0 * r, np.minimum(s, s[-1] - s))
    one, two = p - at(s - w), at(s + w) - p
    size = np.linalg.norm(one, axis=1) * np.linalg.norm(two, axis=1)
    return np.where(w > 0.8 * r, np.degrees(np.arccos(np.clip((one * two).sum(1) / np.maximum(size, 1e-9), -1.0, 1.0))), 0.0)


def _in_a_plate(plates: Sequence[Sheet], p: np.ndarray, r: np.ndarray) -> np.ndarray:
    """Where a rod lies in or against a plate."""
    out = np.zeros(len(p), bool)
    for sh in plates:
        a = sh.flat(p)
        out |= (np.abs(a[:, 2] - sh.bow(a)) < sh.ht + 1.2 * r) & (sh.inside(a)[0] > -0.8 * r)
    return out


def _unkneed(spec: BionicSpec, p: np.ndarray, r: np.ndarray, plates: Sequence[Sheet] = ()) -> np.ndarray:
    """How far the points of a rod move so that its knees become bends: the line that bends least and still runs where the rod was drawn.
    Its ends stay, it still stands on every foot on its way, and what lies in a plate stays there: a leg that turns into the edge of a seat is no knee."""
    free = ~_in_a_plate(plates, p, r)
    if float((_turn(p, r) * free).max()) <= KNEE:
        return np.zeros_like(p)
    s = _along(p)
    n = int(np.clip(math.ceil(s[-1] / (0.4 * float(r.min()))), 24, 220))
    x = np.linspace(0.0, s[-1], n)
    first = np.stack([np.interp(x, s, p[:, c]) for c in range(3)], 1)
    rr = np.interp(x, s, r)
    hold = np.zeros(n)
    hold[[0, 1, -2, -1]] = 1e4
    floor = -np.inf
    for z in spec.zones:
        if z.role in ("anchor", "ground_contact", "load"):
            d = np.linalg.norm(first - np.asarray(z.center, float), axis=1)
            i = int(d.argmin())
            if d[i] <= float(z.radius) + rr[i]:
                hold[i] = max(hold[i], 0.02 if z.role == "load" else 1.0)
                if z.role == "ground_contact":
                    floor = max(floor, float(first[:, 2].min()))
    bend = np.diff(np.eye(n), 2, axis=0) * 6.0                       # the steps between the points are as good as equal
    bend = bend.T @ bend
    lying = _in_a_plate(plates, first, rr)
    hold[lying] = np.maximum(hold[lying], 3.0)
    turns = _turn(first, rr) * ~lying
    best, least = first, float(turns.max())
    hot = turns >= min(KNEE, least - 1.0)
    for wide in (2.0, 3.0, 4.5, 6.5, 9.0, 12.0):                     # as little of the rod as it takes
        near = np.exp(-0.5 * ((x[:, None] - x[None, hot]) / (wide * rr[None, hot])) ** 2).max(1)
        keep = np.diag(hold + 3e-1 * (1.0 - near) ** 2 + 2e-5)
        q = np.linalg.solve(bend + keep, keep @ first)
        q[:, 2] = np.maximum(q[:, 2], floor)
        turn = float((_turn(q, rr) * ~lying).max())
        if turn < least - 0.5:
            best, least = q, turn
        if turn <= 0.95 * KNEE:
            break
    if least > max(1.1 * KNEE, 0.75 * float(turns.max())):           # held between a plate and a foot it can only creep: then it stays as drawn
        return np.zeros_like(p)
    off = best - first
    return np.stack([np.interp(s, x, off[:, c]) for c in range(3)], 1)


def knees(spec: BionicSpec) -> List[Tuple[str, float]]:
    """(rod, its sharpest turn in degrees between two stretches as long as it is thick), the sharpest first. What lies in a plate does not count, nobody sees a knee there."""
    out, plates = [], sheets(spec)
    for st in spec.strokes:
        if _bar(st):
            p = _curve(st.points, 12)
            r = _radii(st, len(p))
            out.append((st.name, float((_turn(p, r) * ~_in_a_plate(plates, p, r)).max())))
    return sorted(out, key=lambda q: -q[1])


def round_tips(st: OrganicStroke, cutter: OrganicStroke, X: np.ndarray, Y: np.ndarray, Z: np.ndarray, axes: Any) -> Tuple[Any, Optional[np.ndarray]]:
    """(part of the grid, distance field [mm] that takes away the sharp tips between the edge of a plate and an opening that runs out through this edge); (None, None) without tips."""
    from biotopo.engine.topo_solver import stroke_sdf_slice

    if len(cutter.points) < 2:
        return None, None
    sh = Sheet(st)
    d = _plan(sh, sh.flat(_curve(cutter.points, 8)))
    if d.min() > 0.0 or d.max() < 0.0:                               # inside the plate or beside it: there are no tips
        return None, None
    reach = TIP * sh.wide
    sl, d_cut = stroke_sdf_slice(X, Y, Z, cutter, margin_mm=1.2 * reach, axes=axes)
    if sl is None or d_cut is None or not (near := np.abs(d_cut) < reach).any():
        return None, None
    X, Y, Z = X[sl], Y[sl], Z[sl]
    out = np.full(X.shape, -1e6, np.float32)
    a = sh.flat(np.stack([X[near], Y[near], Z[near]], 1))
    side, cut = -_plan(sh, a), -d_cut[near]
    h = np.maximum(reach - np.abs(side - cut), 0.0) / reach
    here = (h > 0.0) & (np.abs(a[:, 2]) < 3.0 * sh.ht + 0.05 * sh.wide)
    out[near] = np.where(here, np.maximum(side, cut) + 0.25 * reach * h * h - 1.2 * sh.ht * (1.0 - h), -1e6)      # a rim may stand out a little beside the tip
    return sl, out


def _plan(sh: Sheet, a: np.ndarray) -> np.ndarray:
    """Distance to the edge in the plan, positive inside; quick, for many points."""
    from biotopo.engine.topo_solver import round_plan

    w = np.interp(a[:, 0], sh.cum, sh.hw)
    corner = np.minimum(np.minimum(max(float(sh.st.corner_mm or 0.0), 1.0), w), 0.5 * sh.long)
    return -round_plan(np.abs(a[:, 1]), np.minimum(a[:, 0], sh.long - a[:, 0]) + sh.ht, w, corner)


def _reach_out(spec: BionicSpec, st: OrganicStroke, miss: Dict[str, Any], plates: Dict[str, Sheet]) -> Optional[OrganicStroke]:
    """The rod led on, along its own direction, into the part that it missed."""
    host = next(q for q in spec.strokes if q.name == miss["part"])
    p, r = _curve(st.points, 8), miss["r"]
    if miss["end"] == 0:
        p = p[::-1]
    way = p[-1] - p[-3]
    way /= max(float(np.linalg.norm(way)), 1e-9)
    gap = max(miss["gap_mm"], 0.0)
    ahead = p[-1] + way * (gap + 2.0 * r)
    if host.name in plates:
        sh = plates[host.name]
        a = sh.flat(ahead[None])
        x = sh.pulled_in(a, np.array([3.0 * r + sh.ht]))
        aim = sh.space(np.c_[x, sh.bow(x)])[0]
        on = aim - sh.space(np.c_[sh.pulled_in(sh.flat(p[-1:]), np.array([0.0])), [0.0]])[0]
    else:
        q = _curve(host.points, 12) if _bar(host) else np.asarray(host.points[:1], float)
        i = int(np.linalg.norm(q - ahead, axis=1).argmin())
        aim = q[i]
        on = (q[min(i + 1, len(q) - 1)] - q[max(i - 1, 0)]) if len(q) > 1 else aim - p[-1]
        on = on if on @ way >= 0.0 else -on
    far = float(np.linalg.norm(aim - p[-1]))
    if far < 1e-6:
        return None
    on = on / max(float(np.linalg.norm(on)), 1e-9) if np.linalg.norm(on) > 1e-6 else (aim - p[-1]) / far
    t = np.linspace(0.0, 1.0, 9)[1:, None]
    more = (2 * t ** 3 - 3 * t ** 2 + 1) * p[-1] + (t ** 3 - 2 * t ** 2 + t) * far * way + (3 * t ** 2 - 2 * t ** 3) * aim + (t ** 3 - t ** 2) * far * 0.8 * on
    whole = np.vstack([p, more])
    s, n = _along(whole), max(len(st.points) + 2, 6)
    q = np.stack([np.interp(np.linspace(0.0, s[-1], n), s, whole[:, c]) for c in range(3)], 1)
    new = st.model_copy(deep=True)
    if miss["end"] == 0:
        q = q[::-1]
    new.points = [tuple(round(float(v), 2) for v in x) for x in q]
    return new


FINE = 12                                                            # points between two control points while the program works


def _written(st: OrganicStroke, p: np.ndarray, r: np.ndarray) -> List[Tuple[float, float, float]]:
    """As few control points as show this line: their number is even along the design, because the thickness follows it."""
    parts = len(st.points) - 1
    for k in (1, 2, 3, 4):
        q = p[:: FINE // k]
        if k * parts < 8 and k < 4:
            continue
        drawn = _curve(q, FINE // k)
        if k == 4 or (k + 1) * parts > 44 or (float(np.linalg.norm(drawn - p, axis=1).max()) < 0.12 * float(r.min()) and float(_turn(drawn, r).max()) < max(KNEE + 2.0, float(_turn(p, r).max()) + 2.0)):
            break
    return [tuple(round(float(v), 2) for v in x) for x in q]


def _settle_rods(spec: BionicSpec, plates: List[Sheet], turned: List[Sheet]) -> Dict[str, OrganicStroke]:
    rods = [st for st in spec.strokes if _bar(st)]
    was, r = {}, {}
    for st in rods:
        was[st.name] = _curve(st.points, FINE)                       # finer than it will be written: a bend between two points of the design counts too
        r[st.name] = _radii(st, len(was[st.name]))
    move = {}
    for st in rods:
        p, rr = was[st.name], r[st.name]
        hit, m = np.zeros(len(p), bool), np.zeros_like(p)
        for sh, new in zip(plates, turned):
            h, q = _beside(sh, new, p, rr)
            beside = _in_runs(h & ~_on_another(plates, sh, p, rr), p, rr)
            q[h & ~beside] = 0.0
            h = beside
            m += np.where((hit & ~h)[:, None], 0.0, q)
            hit |= h
        if plates:
            m = np.where(hit[:, None], m, _calm(_along(p), m, 0.12 * max(sh.wide for sh in plates)))
        m = _spread(p, hit, m, (_held(spec, p[0], rr[0]), _held(spec, p[-1], rr[-1])))
        move[st.name] = m + _unkneed(spec, p + m, rr, turned)
    order = sorted(rods, key=lambda st: -(st.radius_start + st.radius_end))
    for rank, st in enumerate(order):                                # what met still meets: the thinner end follows the thicker limb
        p, s = was[st.name], _along(was[st.name])
        for end in (0, -1):
            host, best = None, 1.0
            for other in order:
                if other is st:
                    continue
                q = was[other.name]
                d = np.linalg.norm(q - p[end], axis=1)
                i = int(d.argmin())
                f = d[i] / max(float(r[other.name][i]), 1e-9)
                tip = i in (0, len(q) - 1)
                if f < best and not (tip and order.index(other) > rank):
                    host, best = (other, i, tip), f
            if host is not None:
                m = move[host[0].name]
                move[st.name] = move[st.name] + _fading(s, end, m[host[1]] - move[st.name][end])
                if not host[2]:
                    move[st.name] = move[st.name] + _rooted(p + move[st.name], r[st.name], end, was[host[0].name] + m, host[1], plates)
            elif not _held(spec, p[end], float(r[st.name][end])):
                for sh in turned:
                    q = p + move[st.name]
                    if not _on_another(turned, sh, q[[end]], r[st.name][[end]])[0]:      # a vein that ends in one plate of a leaf is not drawn to the next one
                        move[st.name] = move[st.name] + _ends_in(sh, q, r[st.name], end)
    out = {}
    for st in rods:
        if float(np.linalg.norm(move[st.name], axis=1).max()) < max(2.0, 0.2 * float(min(st.radius_start, st.radius_end))):
            continue
        new = st.model_copy(deep=True)
        new.points = _written(st, was[st.name] + move[st.name], r[st.name])
        out[st.name] = new
    return out


def _rooted(p: np.ndarray, r: np.ndarray, end: int, host: np.ndarray, at: int, plates: Sequence[Sheet]) -> np.ndarray:
    """A branch that leaves a limb at an angle starts further back in it and turns away softly, like a bough from a trunk."""
    still = np.zeros_like(p)
    for sh in plates:
        a = sh.flat(p[end][None])
        if abs(a[0, 2]) < sh.ht + 3.0 * float(r[end]) + 0.04 * sh.wide and sh.inside(a)[0][0] > 0.0:
            return still                                             # a vein close under a plate: nobody sees its root
    s, rr = _along(p), float(r[end])
    if s[-1] < 8.0 * rr:
        return still
    far = np.abs(s - s[end])
    out = p[int(np.abs(far - 1.0 * rr).argmin())] - p[end]          # near its root: one that has been led along the limb already is seen there
    way = host[min(at + 2, len(host) - 1)] - host[max(at - 2, 0)]
    out, way = (v / max(float(np.linalg.norm(v)), 1e-9) for v in (out, way))
    side = 1.0 if float(out @ way) >= 0.0 else -1.0
    angle = math.degrees(math.acos(min(abs(float(out @ way)), 1.0)))
    if not FORK[0] < angle < FORK[1]:
        return still
    back, reach = min(3.0 * rr, 0.15 * float(s[-1])), min(6.0 * rr, 0.4 * float(s[-1]))
    t = _along(host)
    x = float(np.clip(t[at] - side * back, 0.0, t[-1]))
    root = np.array([np.interp(x, t, host[:, c]) for c in range(3)])
    j = int(np.abs(far - reach).argmin())
    k = min(max(j + (3 if end == 0 else -3), 0), len(p) - 1)
    on = (p[k] - p[j]) / max(float(np.linalg.norm(p[k] - p[j])), 1e-9)
    long = float(np.linalg.norm(p[j] - root))
    u = np.clip(far / max(float(far[j]), 1e-9), 0.0, 1.0)[:, None]
    line = (2 * u ** 3 - 3 * u ** 2 + 1) * root + (u ** 3 - 2 * u ** 2 + u) * long * side * way + (3 * u ** 2 - 2 * u ** 3) * p[j] + (u ** 3 - u ** 2) * long * on
    return np.where(u < 1.0, line - p, 0.0)


# ------------------------------------------------------------------------------------------------ an edge for a person
def _turned(spec: BionicSpec, sh: Sheet) -> Optional[OrganicStroke]:
    """A seat or a back with its edge turned softly away from the person."""
    from biotopo.engine.purpose import touched

    st = sh.st
    if st.edge_curl_mm is not None or not st.corner_mm or not st.width_start or not st.thickness_start:
        return None
    if st.flat_top:                                                  # a table: flat to its edge, only the outline is drawn smoothly and turns under
        new = st.model_copy(deep=True)
        new.edge_curl_mm = -round(sh.ht, 1)
        return new
    if not _BODY.search(st.name) or not touched(spec, st):
        return None
    n = np.asarray(st.plane_normal if st.plane_normal is not None else (0.0, 0.0, 1.0), float)
    if st.plane_normal is None and float(np.abs(sh.t[:, 2]).max()) > 0.7:
        n = sh.v.mean(0) / max(float(np.linalg.norm(sh.v.mean(0))), 1e-9)      # a standing plate that does not say which way it looks: the way it is drawn
        named = st.model_copy(update={"plane_normal": tuple(round(float(v), 4) for v in n)}, deep=True)
        if float((Sheet(named).u * sh.u).sum(1).min()) < 0.995:
            return None
        st = named
    push = np.zeros(3)
    for z in spec.zones:
        if z.role == "load":
            a = sh.flat(np.asarray(z.center, float)[None])
            if abs(a[0, 2]) < sh.ht + float(z.radius) and sh.inside(a)[0][0] > 0.0:
                push += np.asarray(z.force_vector, float)
    side = float(push @ n)
    if st.surface_pressure_kpa and abs(n[2]) > 0.7:
        side = -float(n[2])
    if abs(side) < 1e-6:
        return None
    rise = CURL * min(sh.wide, sh.long)
    if rise < 0.8 * 2.0 * sh.ht * 0.5:
        return None
    new = st.model_copy(deep=True)
    new.edge_curl_mm = round(math.copysign(rise, side), 1)
    return new


def refine(spec: BionicSpec, straight: bool = False) -> Tuple[BionicSpec, List[Dict[str, Any]]]:
    """The same form with better workmanship, and one plain sentence for each kind of correction. `straight`: the user wants straight plates at the wall."""
    from biotopo.engine import wall_plates

    held: List[str] = []
    if not straight and _drawn_by_hand(spec):
        spec, held = wall_plates.soften(spec)
    plates = sheets(spec)
    if not any(_bar(st) for st in spec.strokes) or not _drawn_by_hand(spec):
        return spec, []
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    cell = float(estimate_solver_voxel_mm(spec))
    out, notes = spec.model_copy(deep=True), []
    if held:
        notes.append(notice("soft_wall_plates", f"Program zaokrąglił płyty przy ścianie i rozszerzył ku nim konary; płaska została powierzchnia styku: {names(held)}.",
                            f"The program rounded the plates at the wall and widened the limbs towards them; the face that touches stays flat: {names(held)}.", level="info"))
    from biotopo.engine import leaf_seams

    out, sewn = leaf_seams.close(out, plates)
    if sewn:
        notes.append(notice("leaf_seam_closed", f"Program zamknął dziurę między płytami, które tworzą jeden liść: {names(sewn)}.",
                            f"The program closed a hole between plates that make one leaf: {names(sewn)}.", level="info"))
    holes: Dict[str, OrganicStroke] = {}
    for sh in plates:
        holes.update(_settle_openings(out, sh, cell))
    soft = {sh.name: st for sh in plates if (st := _turned(spec, sh)) is not None}
    turned = [Sheet(soft[sh.name]) if sh.name in soft else sh for sh in plates]
    sharp = {n for n, turn in knees(out) if turn > KNEE}
    led = _settle_rods(out, plates, turned)
    out.strokes = [{**holes, **led, **soft}.get(st.name, st) for st in out.strokes]
    plates = turned
    for _ in range(3 if led else 0):                                 # what was led over leaves at another angle: look again until it rests, so that the next correction of the form finds it settled
        more = _settle_rods(out, plates, plates)
        if not more:
            break
        led.update(more)
        out.strokes = [more.get(st.name, st) for st in out.strokes]
    joined: List[str] = []
    for miss in loose_ends(out):
        if miss["towards"] and miss["gap_mm"] <= FREE_REACH * miss["r"]:
            st = next(q for q in out.strokes if q.name == miss["name"])
            new = _reach_out(out, st, miss, {sh.name: sh for sh in plates})
            if new is not None:
                out.strokes = [new if q.name == new.name else q for q in out.strokes]
                joined.append(new.name)
    if held:
        out = wall_plates.with_roots(out, held)
    bent = [n for n in led if n in sharp]
    if bent:
        notes.append(notice("knees_rounded", f"Program zamienił ostre kolana w łagodne łuki: {names(bent)}.", f"The program turned sharp knees into soft bends: {names(bent)}.", level="info"))
    if led and not plates and len(bent) < len(led):
        notes.append(notice("branches_rooted", f"Program poprowadził nasady gałęzi wzdłuż konarów: {names(n for n in led if n not in bent)}.", f"The program led the roots of branches along the limbs: {names(n for n in led if n not in bent)}.", level="info"))
    if led and plates:
        notes.append(notice("rods_led_to_the_edge", f"Program poprowadził po prawdziwym brzegu płyty części, które wystawały obok niej: {names(led)}.",
                            f"The program led along the real edge of the plate the parts that stuck out beside it: {names(led)}.", level="info"))
    if joined:
        notes.append(notice("loose_ends_joined", f"Program dociągnął do najbliższej części końce, które urywały się tuż przed nią: {names(joined)}.",
                            f"The program led to the next part the ends that stopped just before it: {names(joined)}.", level="info"))
    if holes:
        notes.append(notice("openings_off_the_edge", f"Program odsunął od brzegu otwory, które go przecinały albo zostawiały cienki pasek: {names(holes)}.",
                            f"The program moved from the edge the openings that cut it or left a thin strip: {names(holes)}.", level="info"))
    if soft:
        notes.append(notice("edge_for_a_person", f"Program lekko wywinął brzeg, żeby nie uwierał: {names(soft)}.", f"The program turned the edge softly, so that it does not press: {names(soft)}.", level="info"))
    if out.bionic.construction_mode == "solid_shell" and out.bionic.bio_pattern == "solid" and not out.bionic.even_smoothing:
        out.bionic.even_smoothing = True                             # smooth limbs without waves of the grid
        return out, notes
    return (out, notes) if notes else (spec, [])


def in_one_sentence(notes: Sequence[Dict[str, Any]]) -> Optional[Tuple[str, str]]:
    """What was mended, for the person who asked for the form."""
    if not notes:
        return None
    pl, en = zip(*(_SHORT[n["code"]] for n in notes))
    return f"Program poprawił wykonanie, a pomysł zostawił: {', '.join(pl)}.", f"The program mended the workmanship and left the idea as it was: {', '.join(en)}."


_SHORT = {"leaf_seam_closed": ("połowy liścia schodzą się bez dziury", "the halves of the leaf meet without a hole"),
          "soft_wall_plates": ("płyty przy ścianie wyrastają miękko z konarów", "the plates at the wall grow softly out of the limbs"),
          "knees_rounded": ("kolana są łukami", "knees are bends"),
          "branches_rooted": ("gałęzie wyrastają z konarów łagodnie", "branches grow softly out of the limbs"),
          "rods_led_to_the_edge": ("części przy płycie idą po jej prawdziwym brzegu", "the parts at a plate follow its real edge"),
          "loose_ends_joined": ("urwane końce dochodzą do najbliższej części", "loose ends reach the next part"),
          "openings_off_the_edge": ("otwory nie przecinają brzegu", "openings no longer cut the edge"),
          "edge_for_a_person": ("brzeg dla człowieka jest miękki", "the edge for a person is soft")}


def in_the_air(spec: BionicSpec) -> List[Dict[str, Any]]:
    """Ends that point at a part and stop too far before it for the program to lead them on by itself."""
    return [] if spec.external_body is not None or not sheets(spec) else [m for m in loose_ends(spec) if m["towards"] and m["gap_mm"] > FREE_REACH * m["r"]]


def words_for_the_ai(spec: BionicSpec, lang: str = "pl") -> str:
    """A question to the designer before anything is built; empty when every end is where it should be."""
    found = in_the_air(spec)
    if not found:
        return ""
    one = lambda m: f"- `{m['name']}` ({'points[0]' if m['end'] == 0 else 'points[-1]'}): {m['gap_mm']:.0f} mm, `{m['part']}`"  # noqa: E731
    head = ("KOŃCE W POWIETRZU (odległość od powierzchni najbliższej części, w którą celują). Jeśli miały tam dojść, doprowadź je stycznie do środka tej części. "
            "Jeśli mają być wolne jak płatek, odchyl je wyraźnie. Reszty nie zmieniaj:" if lang != "en" else
            "ENDS IN THE AIR (distance from the surface of the next part, at which they point). If they were to reach it, lead them along the tangent into the middle of that part. "
            "If they are to be free like a petal, turn them clearly aside. Change nothing else:")
    return "\n".join([head, *map(one, found)])

"""Seams that grow out of the form: the twisted bud, the calyx and the shell suture.

A seam is one field I(x) in the frame of the branch (z along the branch, the seam at z = 0): I > 0 is the upper part, I < 0 the
lower one. **The seam is a height measured along the way the parts go together**: the upper part leaves the lower one by a single
rigid motion, straight, along an arc or along a screw. When I does not fall along that motion, the upper region moved by it lies
inside itself, so the parts cannot catch; moving the walls apart by the gap does not spoil it, because the motion is an isometry.
A seam hooks when pulled because its way out does not run along the pull. Nothing is glued on: both parts come from one field.

Patterns: petals that overlap in a bud and strands of a liana (screw), the mammillary processes of a growth plate in bone (calyx,
straight), the interlocked wing covers of the ironclad beetle (suture, from the side).

All lengths in mm. Nothing here knows about cuts, printers or users; `site_split` chooses the seam, `split_check` tries the motion.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np
from biotopo.engine.cancel import check_cancelled

from biotopo.print3d.split_check import box, pose, to_trimesh

LIP = 0.3                    # radius of the rounded edge of a seam at the skin: a groove of about 0.55 mm with a gap of 0.1 (0.7 gave 1.0), still wider than a squashed first layer bulges out
BLUNT = 0.7                  # the same where the seam runs in almost along the skin: there a thin flake would be left, so the edge goes back further
LEAD = 3.2                   # lead of a bud in diameters: about 44 degrees from the vertical at the skin, printable without supports
ARC = 3.2                    # radius of the way in of a suture, in diameters
FINE = 0.01                  # a seam is simplified by this much at once, less with a tight gap
PAD = 6.0                    # free room round the section inside the tool
MOST_LOBES = 3               # more lobes in a row, all alike, look like a jigsaw: a wide place gets a few large ones instead, sized by the wall and the pull
HIDDEN = {                   # petals that stay inside: how many, half height in diameters, softness, radius where they are highest, what is left of them at the skin
    "grown_bud": (3, 0.56, 0.9, 0.62, 0.2), "grown_liana": (2, 0.66, 0.8, 0.62, 0.2), "grown_calyx": (3, 0.44, 0.8, 0.50, 0.1)}
HIDDEN_DOME = 0.06           # the middle of a hidden seam bulges a little, like the head of a bone
HIDDEN_WALL = 0.085          # its thinnest wall in diameters of the branch (1.8 mm at 20): decides from which size it can be printed
COMMON_LEAN = 0.62           # tangent: how much petals of several branches lean when all of them are turned in together


class CannotGrow(ValueError):
    """The seam cannot be built in this place."""


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------

def smooth(x: Any, a: float, b: float) -> Any:
    """0 -> 1 between a and b, flat at both ends up to the second derivative."""
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * t * (t * (6.0 * t - 15.0) + 10.0)


def soft_max(a: Any, b: Any, k: float) -> Any:
    return 0.5 * (a + b + np.sqrt((a - b) ** 2 + k * k))


def soft_min(a: Any, b: Any, k: float) -> Any:
    return -soft_max(-a, -b, k)


def frame(point: Sequence[float], z: Sequence[float], x: Optional[Sequence[float]] = None) -> np.ndarray:
    """3 x 4 matrix world -> seam: `point` goes to the origin, the direction `z` to +Z, `x` (as far as possible) to +X."""
    n = np.asarray(z, dtype=np.float64)
    n = n / np.linalg.norm(n)
    e = np.asarray(x if x is not None else ([1.0, 0.0, 0.0] if abs(n[0]) < 0.8 else [0.0, 1.0, 0.0]), dtype=np.float64)
    e = e - float(e @ n) * n
    e /= np.linalg.norm(e)
    r = np.vstack([e, np.cross(n, e), n])
    return np.column_stack([r, -r @ np.asarray(point, dtype=np.float64)])


def inverse(m: np.ndarray) -> np.ndarray:
    r = m[:, :3]
    return np.column_stack([r.T, -r.T @ m[:, 3]])


def pad_of(sec: "Section") -> float:
    """Free room round the section inside the tool: more for a thick branch, which may widen more along the same seam."""
    return PAD + 0.2 * max(0.0, sec.d - 20.0) + float(getattr(sec, "inside", 0.0)) + float(getattr(sec, "more", 0.0))      # `inside`: the section is a core that lies this deep under the skin; `more`: a wall may widen more than a branch


def _axes(lo: np.ndarray, hi: np.ndarray, h: float) -> List[np.ndarray]:
    return [np.arange(a, b + h, h) for a, b in zip(lo, hi)]


def _net(axes: Sequence[np.ndarray]) -> List[np.ndarray]:
    """Coordinates of the grid as three thin arrays that broadcast to its shape: a full grid of a wide seam would take gigabytes."""
    return [a.astype(np.float32) for a in np.meshgrid(*axes, indexing="ij", sparse=True)]


def _solid(field: np.ndarray, axes: Sequence[np.ndarray], h: float) -> mf.Manifold:
    """{field > 0} as a body, closed at the borders of the grid."""
    from skimage.measure import marching_cubes

    v, t, _n, _val = marching_cubes(np.pad(-field.astype(np.float32), 1, constant_values=5.0), 0.0, spacing=(h,) * 3)
    v = (v + np.array([o[0] - h for o in axes])).astype(np.float32)
    a, b, c = (v[t[:, k]].astype(np.float64) for k in range(3))
    out = float(np.einsum("ij,ij->", a, np.cross(b, c))) > 0.0              # which way the triangles look, known before the costly body is built
    m = mf.Manifold(mf.Mesh(v, np.ascontiguousarray(t if out else t[:, ::-1], np.uint32)))
    if m.status() != mf.Error.NoError or m.is_empty():
        raise CannotGrow("field did not close")
    return m


# --------------------------------------------------------------------------------------
# Section and motion
# --------------------------------------------------------------------------------------

class Section:
    """Cross-section of the branch at the seam: depth under the skin, and an angle measured along the outline, so that petals are equally wide on an oval too."""

    def __init__(self, cs: mf.CrossSection, step: float = 0.25, pad: float = 14.0) -> None:
        from PIL import Image, ImageDraw
        from scipy.ndimage import distance_transform_edt, gaussian_filter

        loops = [np.asarray(p, dtype=np.float64) for p in cs.to_polygons() if len(p) > 2]
        size = lambda p: 0.5 * float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1)))      # noqa: E731
        if not loops:
            raise CannotGrow("no section")
        self.outline = max(loops, key=size)
        self.holes = [p for p in loops if size(p) < -2.0]
        self.area = float(cs.area())
        span = float(np.ptp(self.outline, axis=0).max())
        self.step = step = max(step, span / 700.0)
        lo, hi = self.outline.min(0) - pad, self.outline.max(0) + pad
        self.lo = lo
        n, k = np.ceil((hi - lo) / step).astype(int) + 1, 4
        img = Image.new("L", (int(n[0] * k), int(n[1] * k)), 0)
        ImageDraw.Draw(img).polygon([tuple(q) for q in (self.outline - lo) / step * k + (k - 1) / 2], fill=255)
        inside = np.asarray(img.resize((int(n[0]), int(n[1])), Image.BOX), dtype=np.float64).T / 255.0 > 0.5
        depth = distance_transform_edt(inside) - distance_transform_edt(~inside)
        depth = np.where(inside, depth - 0.5, depth + 0.5) * step                      # signed: outside the skin it goes below zero
        self._depth = gaussian_filter(depth, 0.8 / step)
        self.d = 2.0 * float(depth.max())                                             # the largest circle that fits in
        at = np.unravel_index(int(np.argmax(gaussian_filter(depth, 1.0 / step))), depth.shape)
        self.centre = lo + np.array(at) * step
        _w, v = np.linalg.eigh(np.cov((self.outline - self.outline.mean(0)).T))
        self.along = v[:, 1]
        self.long, self.short = float(np.ptp(self.outline @ v[:, 1])), float(np.ptp(self.outline @ v[:, 0]))
        ring = np.vstack([self.outline, self.outline[:1]])
        way = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(ring, axis=0), axis=1))])
        self.perimeter = float(way[-1])
        # Equal angles = equal lengths of skin.
        fi = np.unwrap(np.arctan2(ring[:, 1] - self.centre[1], ring[:, 0] - self.centre[0]))
        f = np.linspace(fi[0], fi[0] + 2.0 * math.pi, 721)
        g = np.interp(f, fi, way) / way[-1] * 2.0 * math.pi if np.all(np.diff(fi) > 0) else f - fi[0]
        r = np.exp(1j * (g + fi[0] - f))
        win = np.hanning(41) / np.hanning(41).sum()
        r = np.convolve(np.concatenate([r[-41:-1], r[:-1], r[:41]]), win, "same")[40:-40]
        self._f0 = fi[0]
        self._f = np.linspace(0.0, 2.0 * math.pi, len(r))
        self._shift = np.unwrap(np.angle(r))

    def depth(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        from scipy.ndimage import map_coordinates

        a, b = np.broadcast_arrays((x - self.lo[0]) / self.step, (y - self.lo[1]) / self.step)
        return map_coordinates(self._depth, [a, b], order=1, mode="nearest", output=np.float32)

    def angle(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        f = np.arctan2(y - self.centre[1], x - self.centre[0])
        return f + np.interp((f - self._f0) % (2.0 * math.pi), self._f, self._shift)


def section_at(man: mf.Manifold, z: float = 0.0, near: Sequence[float] = (0.0, 0.0), step: float = 0.25) -> Section:
    """Section of the piece whose middle lies nearest to `near`."""
    comps = [q for q in man.slice(float(z)).decompose() if float(q.area()) > 3.0]
    if not comps:
        raise CannotGrow("no section")
    p = np.asarray(near, dtype=np.float64)
    if len(comps) > 1:                                                  # a rod inside a tube: the piece that really holds the point
        dot = mf.CrossSection.circle(0.4, 12).translate([float(v) for v in p])
        comps = [q for q in comps if float((q ^ dot).area()) > 0.2 * float(dot.area())] or comps
    if len(comps) > 1:                                                  # by the middle of the box and the size: rasters are dear
        far = []
        for q in comps:
            b = np.asarray(q.bounds(), dtype=np.float64).reshape(2, 2)
            far.append(float(np.linalg.norm(np.maximum(np.maximum(b[0] - p, p - b[1]), 0.0))) + 0.25 * float(np.linalg.norm(b.mean(0) - p)))
        comps = [comps[int(np.argmin(far))]]
    return Section(comps[0], step)


@dataclass
class Motion:
    """The way the upper part LEAVES the lower one, in the frame of the seam. `lead`: mm along the axis per turn, `radius`: of the arc."""

    kind: str                                    # straight | arc | screw
    axis: np.ndarray                             # straight: the direction itself; arc and screw: the axis of the turn
    point: np.ndarray
    lead: float = 0.0
    radius: float = 0.0
    travel: float = 0.0                          # how far until the field lets go
    seat: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    reach: float = 0.0                           # radius on which the step of the check is measured

    def matrix(self, s: float) -> np.ndarray:
        """Pose after leaving by `s` mm along the way (a screw: along its axis)."""
        return pose({"kind": self.kind, "axis": self.axis, "axis_point_mm": self.point, "lead_mm": self.lead, "radius_mm": self.radius, "travel_mm": math.inf, "seat_mm": self.seat, "direction": -self.axis}, s)

    def velocity(self, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> Tuple[np.ndarray, ...]:
        k = self.axis
        if self.kind == "straight":
            return tuple(np.full_like(x, c) for c in k)
        a, b, c = x - self.point[0], y - self.point[1], z - self.point[2]
        v = (k[1] * c - k[2] * b, k[2] * a - k[0] * c, k[0] * b - k[1] * a)
        if self.kind == "arc":
            return tuple(q / self.radius for q in v)
        w = 2.0 * math.pi / self.lead
        return tuple(w * q + kk for q, kk in zip(v, k))

    def described(self, m: np.ndarray, upper_moves: bool = True) -> Dict[str, Any]:
        """The same way as a plain dict in the world of `m` (world -> seam), for the check, the screen and the package.

        `direction` is where the moving part travels in its last millimetre before the seat. When the lower part moves, everything turns round.
        """
        back = inverse(m)
        turn, sign = back[:, :3], 1.0 if upper_moves else -1.0
        axis = sign * (turn @ self.axis)
        seat = turn @ np.asarray(self.seat, dtype=np.float64) + back[:, 3]
        point = turn @ self.point + back[:, 3]
        if self.kind == "straight":
            out: Dict[str, Any] = {"kind": "straight", "direction": (-axis).tolist(), "travel_mm": round(self.travel, 2), "seat_mm": seat.tolist(), "reach_mm": round(self.reach, 2)}
        elif self.kind == "screw":
            out = {"kind": "screw", "direction": (-axis).tolist(), "axis": axis.tolist(), "axis_point_mm": point.tolist(), "lead_mm": self.lead, "travel_mm": round(self.travel, 2),
                   "seat_mm": seat.tolist(), "reach_mm": round(self.reach, 2), "turn_deg": round(360.0 * self.travel / self.lead, 0)}
        else:
            leave = np.cross(axis, seat - point)
            out = {"kind": "arc", "direction": (-leave / np.linalg.norm(leave)).tolist(), "axis": axis.tolist(), "axis_point_mm": point.tolist(), "radius_mm": self.radius, "travel_mm": round(self.travel, 2),
                   "seat_mm": seat.tolist(), "reach_mm": round(self.reach, 2), "turn_deg": round(math.degrees(self.travel / self.radius), 0)}
        return out


# --------------------------------------------------------------------------------------
# The seams
# --------------------------------------------------------------------------------------

class Petals:
    """Petals that overlap like the leaves of a calyx, `n` of them on each part, height +-`height`.

    With a `lead` they are twisted like in a bud and the part goes in along a screw; without it, straight. `through`: petals go through
    the whole wall (a tube: a crown); otherwise they fade towards the middle of the branch. `about`: the axis of the turn lies beside the branch,
    because several branches are turned in together, like one large bud: every one of them has petals that lean the way it travels.
    `hidden`: (radius where the petals are highest, share of them left at the skin); they die down gently towards the skin and outside one calm wave shows.
    """

    def __init__(self, sec: Section, n: int = 3, height: Optional[float] = None, lead: Optional[float] = None, phase: float = 0.0, sharp: float = 1.15,
                 fade: Tuple[float, float] = (0.10, 0.62), through: bool = False, about: Optional[Sequence[float]] = None,
                 hidden: Optional[Tuple[float, float]] = None) -> None:
        self.sec, self.n, self.lead, self.phase, self.sharp, self.fade, self.through = sec, int(n), lead, float(phase), float(sharp), fade, through
        self.height = float(height) if height is not None else 0.45 * sec.d
        self.name = "bud" if lead else ("crown" if through else "calyx")
        self.hidden, dome = hidden, HIDDEN_DOME * sec.d if hidden else 0.0
        self.dome = dome
        self.span = (-self.height - 1.5, self.height + dome + 1.5)
        travel, reach = self.span[1] - self.span[0], 0.55 * max(sec.d, 0.5 * (sec.long + sec.short))
        c = np.array([*sec.centre, 0.0])
        up = np.array([0.0, 0.0, 1.0])
        self.about = np.asarray(about if about is not None else sec.centre, dtype=np.float64)
        a = np.array([*self.about, 0.0])
        self.motion = Motion("screw", up, a, lead=float(lead), travel=travel, seat=tuple(a), reach=reach + float(np.linalg.norm(c - a))) if lead else Motion("straight", up, c, travel=travel, seat=tuple(c), reach=reach)

    def field(self, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        cx, cy = self.sec.centre
        if self.lead:                                                  # coordinates that do not change along the screw: the section turns together with the lead
            w = 2.0 * math.pi / self.lead
            c, s = np.cos(w * z), np.sin(w * z)
            a, b = x - self.about[0], y - self.about[1]
            a, b = c * a + s * b - (cx - self.about[0]), -s * a + c * b - (cy - self.about[1])
            rho, f = np.hypot(a, b) / (0.5 * self.sec.d), np.arctan2(b, a)      # a part that turns needs a round core
        else:
            rho, f = 1.0 - np.clip(self.sec.depth(x, y), -6.0, None) / (0.5 * self.sec.d), self.sec.angle(x, y)
        lobes = np.tanh(self.sharp * np.cos(self.n * (f - self.phase))) / math.tanh(self.sharp)
        if self.hidden:                                                  # none of it changes along the way in, so this seam cannot catch either
            top, rest = self.hidden
            bell = smooth(rho, 0.02, top) * (1.0 - (1.0 - rest) * smooth(rho, top - 0.04, 0.90))
            return z + self.height * bell * lobes - self.dome * (1.0 - np.clip(rho, 0.0, 1.0) ** 2) ** 2
        return z + self.height * (1.0 if self.through else smooth(rho, *self.fade)) * lobes


TALL = 0.25                  # a calm line: lobes of a wide place reach at most this share of its width along the branch, else there is one more of them
CALM = 56.0                  # degrees: how far the curve of a suture swings where the parts are pressed together; it hooks beyond 90


def few_lobes(width: float, d: float) -> int:
    """How many lobes a wide place gets: as few as possible, but none wider than about three walls."""
    return max(MOST_LOBES, int(math.ceil(width / (6.2 * max(d, 1e-6)))))


def _leaning(px: np.ndarray, py: np.ndarray, slant: float) -> Tuple[np.ndarray, np.ndarray]:
    """The curve set round zero, its lobes leaning a little to one side: a mirror-straight lobe looks drawn, not grown."""
    amp = float(np.ptp(py))
    py = py - 0.5 * (py.max() + py.min())
    deep = np.clip((0.5 * amp - py) / max(amp, 1e-9), 0.0, 1.0)
    return px + slant * amp * (deep ** 1.5 - 0.45), py


def _narrowest(px: np.ndarray, py: np.ndarray) -> float:
    """Smallest distance between two flanks of the curve: the neck of its narrowest lobe."""
    from scipy.spatial import cKDTree

    few = slice(None, None, max(1, len(px) // 1200))
    p = np.column_stack([px[few], py[few]])
    way = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
    best = float(np.ptp(px))
    tree = cKDTree(p)
    for a, near in enumerate(tree.query_ball_point(p, 0.25 * best)):
        near = np.asarray(near)
        far = np.linalg.norm(p[near] - p[a], axis=1)
        apart = np.abs(way[near] - way[a]) > 2.2 * far + 0.02 * float(np.ptp(px))      # close in space, far along the curve
        if apart.any():
            best = min(best, float(far[apart].min()))
    return best


class Suture:
    """Seam of a shell: a meander curve (angle = w sin s) which turns back on itself beyond 90 degrees, so it hooks. The part slides in from the side
    along `towards`, on an arc (a single branch) or straight (`flat`), until it rests on a floor. Slightly converging: it tightens by itself.

    A wide place gets a few large lobes instead of a row of small ones, and they are not alike: a lobe is as large as the wall is thick there, it hooks
    where the parts are pulled apart (`pull`: 0..1 at points of the section) and calms down to a wave where they are pressed together."""

    def __init__(self, sec: Section, lobes: Optional[int] = None, towards: Optional[Sequence[float]] = None, head: Optional[float] = None, flat: bool = False,
                 swing: float = 108.0, taper: float = 0.022, slant: Optional[float] = None, pull: Optional[Callable[[np.ndarray], np.ndarray]] = None, least: int = 0) -> None:
        from scipy.spatial import cKDTree

        self.sec, self.name, self.taper = sec, "suture", taper
        self.radius = 0.0 if flat else ARC * sec.d
        t = np.asarray(towards if towards is not None else np.array([-sec.along[1], sec.along[0]]), dtype=np.float64)
        t = t / np.linalg.norm(t)
        self.t, self.u = t, np.array([t[1], -t[0]])
        o = sec.outline - sec.centre
        self.u0 = 0.5 * float((o @ self.u).max() + (o @ self.u).min())
        self.width = float(np.ptp(o @ self.u))
        self.t0, self.t1 = float((o @ t).min()), float((o @ t).max())
        head = head or min(0.38 * self.width, max(9.0, 1.1 * min(sec.d, 14.0)))
        self.lobes = n = int(lobes or max(1, int(round((self.width - 0.30 * head) / (2.05 * head)))))
        self.most = n                                                    # `least`: at least that many, where large ones reach too far along the branch
        self.uneven = lobes is None and n > MOST_LOBES and least >= 0      # `least` below zero: a row of small, equal lobes after all, where nothing larger passes the check
        if self.uneven:
            self.most = n + 2
            for n in range(min(self.most, max(least, few_lobes(self.width, sec.d))), self.most + 1):
                px, py = self._uneven(n, swing, 0.16 if slant is None else slant, pull)
                if float(np.ptp(py)) <= TALL * self.width:
                    break
            self.lobes = n
        else:
            px, py = self._even(n, float(head), swing, (0.12 if n == 1 else 0.28) if slant is None else slant)
        self.amp = float(np.ptp(py))
        e = np.linspace(0.0, 1.0, 1500)[1:]
        far = max(200.0, 0.5 * self.width + 60.0) - px[-1]
        shoulder = lambda x: -0.10 * self.amp * smooth(x, 0.0, 0.35 * sec.d)      # noqa: E731  shoulders sink gently towards the skin: seen from the side the seam is not a ruler line
        px, py = np.concatenate([px[0] - e[::-1] ** 2 * far, px, px[-1] + e ** 2 * far]), np.concatenate([py[0] + shoulder(e[::-1] ** 2 * far), py, py[-1] + shoulder(e ** 2 * far)])
        nrm = np.column_stack([-np.gradient(py), np.gradient(px)])
        nrm /= np.linalg.norm(nrm, axis=1)[:, None]
        # Signed distance to the curve, once on a fine net: every point of the volume then only looks it up.
        self._h = 0.12 if sec.d < 20.0 else 0.18
        gu, gq = np.arange(-0.5 * self.width - 9.0, 0.5 * self.width + 9.0, self._h), np.arange(-0.5 * self.amp - 14.0, 0.5 * self.amp + 14.0, self._h)
        pts = np.column_stack([np.repeat(gu, len(gq)), np.tile(gq, len(gu))])
        few = slice(None, None, max(1, len(px) // 2500))
        px, py, nrm = px[few], py[few], nrm[few]
        curve = np.column_stack([px, py])
        dist, i = cKDTree(curve).query(pts, workers=2)
        side = np.einsum("ij,ij->i", pts - curve[i], nrm[i])
        self._dist = np.where(np.abs(side) < 0.98 * dist, np.sign(side) * dist, side).reshape(len(gu), len(gq)).astype(np.float32)
        self._o = (float(gu[0]), float(gq[0]))
        # On the side of the floor one sees where the upper part stops: a calm wave over the lobes, never a straight ledge.
        self._along = np.linspace(-0.5 * self.width - 6.0, 0.5 * self.width + 6.0, 361)
        cell = float(self._along[1] - self._along[0])
        tops = np.full(len(self._along), -1e9)
        inside = np.abs(px) < 0.5 * self.width + 6.0
        np.maximum.at(tops, np.round((px[inside] - self._along[0]) / cell).astype(int), py[inside])
        tops = np.interp(self._along, self._along[tops > -1e8], tops[tops > -1e8])
        spread = 0.11 * self.width / n / cell
        w = np.exp(-0.5 * (np.arange(-int(3.0 * spread) - 1, int(3.0 * spread) + 2) / spread) ** 2)
        self._calm = np.convolve(np.pad(np.maximum(tops, 0.0), len(w) // 2, mode="edge"), w / w.sum(), "valid") + 0.02 * self.amp
        self._steep = np.sqrt(1.0 + np.gradient(self._calm, cell) ** 2)
        # Skin on the side of the floor, separately for every place along the seam.
        ring = np.vstack([o, o[:1]])
        way = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(ring, axis=0), axis=1))])
        g = np.linspace(0.0, way[-1], 2000)
        eu, et = np.interp(g, way, ring @ self.u) - self.u0, np.interp(g, way, ring @ t)
        self._uu = np.linspace(-0.5 * self.width, 0.5 * self.width, 81)
        raw = np.array([et[np.abs(eu - x) < max(self.width / 40.0, 0.3)].max(initial=-1e9) for x in self._uu])
        raw = np.where(raw < -1e8, self.t0, raw)
        calm = np.convolve(np.pad(np.minimum(raw, np.minimum(np.roll(raw, 2), np.roll(raw, -2))), 4, mode="edge"), np.ones(9) / 9.0, "valid")
        self._skin = np.maximum(calm, self.t1 - 0.6 * (self.t1 - self.t0))
        c0 = np.array([*sec.centre, 0.0])
        if self.radius:                                                # the middle of the arc lies above the seam; the upper part leaves towards -t
            kk = np.array([*self.u, 0.0])
            if float(np.cross(kk, [0.0, 0.0, -self.radius]) @ np.array([*-t, 0.0])) < 0.0:
                kk = -kk
            self.motion = Motion("arc", kk, c0 + [0.0, 0.0, self.radius], radius=self.radius, travel=1.15 * (self.t1 - self.t0) + 6.0, seat=tuple(c0), reach=0.55 * sec.d)
        else:
            self.motion = Motion("straight", np.array([*-t, 0.0]), c0, travel=1.15 * (self.t1 - self.t0) + 6.0, seat=tuple(c0), reach=0.55 * sec.d)
        even = np.column_stack([np.interp(np.linspace(0.0, way[-1], 240, endpoint=False), way, ring[:, k]) for k in (0, 1)])      # corners alone would miss the lobes in the middle of a box
        rings = np.vstack([sec.centre + even * k for k in (1.0, 0.75, 0.5, 0.25, 0.02)])
        z = np.arange(-40.0, 40.1, 0.5)
        if self.radius:
            z = z[z < self.radius - 3.0]
        val = self.field(*(a.astype(float) for a in np.broadcast_arrays(rings[:, :1], rings[:, 1:], z[None])))
        below, above = z[(val < 0).all(0)], z[(val > 0).all(0)]
        if not len(below) or not len(above):
            raise CannotGrow("suture without an end")
        self.span = (float(below.max()) - 0.5, float(above.min()) + 0.5)

    def _even(self, n: int, head: float, swing: float, slant: float) -> Tuple[np.ndarray, np.ndarray]:
        """The curve with `n` equal lobes. Beyond 90 degrees it turns back by itself. The scale follows from the width of a head, not from the number of waves."""
        q = np.linspace(-n * math.pi, n * math.pi, 4000 * n + 1)
        k = math.radians(swing) * np.sin(q) * (1 if n % 2 else -1)
        px, py = np.cumsum(np.cos(k)), np.cumsum(np.sin(k))
        px -= 0.5 * (px[0] + px[-1])
        py = -(py - py[0])
        py = py if py.min() < -abs(py.max()) else -py
        middle = q[np.argmin(np.where(np.abs(px) < np.ptp(px) / n * 0.75, py, 9e9))]
        one = np.abs(q - middle) < math.pi
        lob, high = px[one], py[one]
        low = high.min()
        girth = [float(np.ptp(lob[np.abs(high - low * f) < abs(low) * 0.01])) for f in np.linspace(0.12, 0.95, 60)]
        scale = head / max(girth[25:])
        self.neck, self.head = float(min(girth[2:45]) * scale), float(head)
        px, py = px * scale, py * scale * 0.72
        return _leaning(px, py, slant)

    def _uneven(self, n: int, swing: float, slant: float, pull: Optional[Callable[[np.ndarray], np.ndarray]]) -> Tuple[np.ndarray, np.ndarray]:
        """The curve across the whole width with lobes that follow the place: larger where the wall is thicker and pulled, calm where it is pressed."""
        sec, step = self.sec, 1500
        i, j = np.nonzero(sec._depth > 0.0)                              # thickness along the seam, from the picture of the section
        at = (sec.lo + np.column_stack([i, j]) * sec.step - sec.centre) @ self.u - self.u0
        edges = np.linspace(-0.5 * self.width, 0.5 * self.width, 25)
        mids = 0.5 * (edges[1:] + edges[:-1])
        wall = np.convolve(np.pad(np.histogram(at, edges)[0].astype(np.float64), 3, mode="edge"), np.hanning(9)[1:-1] / np.hanning(9)[1:-1].sum(), "valid")
        wall = np.clip(np.sqrt(wall / max(float(wall.mean()), 1e-9)), 0.8, 1.25)
        load = np.ones(len(mids))
        if pull is not None:
            load = np.clip(np.asarray(pull(sec.centre + (mids[:, None] + self.u0) * self.u), dtype=np.float64), 0.0, 1.0)
            top = float(load[2:-2].max())
            load = np.clip(load / top, 0.0, 1.0) if top > 1e-3 else np.ones(len(mids))      # the seam hooks somewhere, whatever the load
        q = np.linspace(-n * math.pi, n * math.pi, 2 * step * n + 1)
        span = self.width - 0.06 * self.width
        turns = np.arange(0, len(q), 2 * step)
        for most in np.arange(swing, 60.0, -8.0):                        # less of a turn until no neck is too narrow
            u = q / (2.0 * n * math.pi) * span
            for _k in range(14):                                         # the load depends on where a lobe lies, and the lobes lie where the load puts them
                w = np.interp(u, mids, load)
                k = np.radians(CALM + (most - CALM) * w) * np.sin(q) * (1 if n % 2 else -1)
                size = np.interp(u, mids, wall) * (0.72 + 0.56 * w)
                px, py = np.cumsum(np.cos(k) * size), np.cumsum(np.sin(k) * size)
                px -= 0.5 * (px[0] + px[-1])
                scale = span / float(px[-1] - px[0])
                u = 0.5 * u + 0.5 * px * scale
            py = (py - np.interp(np.arange(len(q)), turns, py[turns])) * scale * 0.72      # every lobe starts from the same line
            px, py = _leaning(px * scale, py if abs(py.min()) > abs(py.max()) else -py, slant)
            self.neck, self.head = min(_narrowest(px, py), 0.5 * span / n), float(span / (2.05 * n))
            if self.neck > max(3.0, 0.30 * self.head):
                return px, py
        raise CannotGrow("necks too narrow")

    def field(self, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        from scipy.ndimage import map_coordinates

        a, b = x - self.sec.centre[0], y - self.sec.centre[1]
        u, t = a * self.u[0] + b * self.u[1] - self.u0, a * self.t[0] + b * self.t[1]
        if self.radius:
            q, way = self.radius - np.hypot(t, self.radius - z), np.arctan2(t, self.radius - z) * self.radius
        else:
            q, way = z, t
        a, b = np.broadcast_arrays((u - self._o[0]) / self._h, (q - self._o[1]) / self._h)
        out = map_coordinates(self._dist, [a, b], order=1, mode="nearest", output=np.float32) - self.taper * (way - self.t0)
        # The floor: on the far side the upper part draws back on a gentle slope. It stops the motion, and from behind one sees a calm wave.
        deep = self.t1 - self.t0
        g = min(max(0.25 * deep, 4.4), 0.40 * deep)
        k = min(2.0, 0.13 * deep)
        wall = 0.998 * ((np.interp(u, self._uu, self._skin) - g) - way) + 0.06 * (q + 0.5 * self.amp)      # almost upright: a leaning wall got as thin as 0.02 mm
        over = 0.999 * (q - np.interp(u, self._along, self._calm)) / np.interp(u, self._along, self._steep)
        return soft_min(out, soft_max(wall, over - 0.04 * (way - self.t1), k), k)


# --------------------------------------------------------------------------------------
# The size of a seam in a given place (numbers from the comparison of shapes: PLAN-WEJSCIA, points 2 and 3)
# --------------------------------------------------------------------------------------

def bud(sec: Section, pull: Optional[float] = None) -> Petals:
    """`pull`: angle at which the branch is stretched most; the middle of a petal of the lower part lies there."""
    n = int(np.clip(round(sec.perimeter / 23.0), 2, 5))
    return Petals(sec, n, (0.70 if n == 2 else 0.56 if n == 3 else 0.50) * sec.d, lead=LEAD * sec.d, phase=(pull or 0.0) + math.pi / n)


def calyx(sec: Section, pull: Optional[float] = None) -> Petals:
    if sec.d < 10.0:                                                    # a thin branch: two long petals
        return Petals(sec, 2, 0.56 * sec.d, phase=(pull or 0.0) + 0.5 * math.pi, sharp=0.6, fade=(0.12, 0.85))
    n = int(np.clip(round(sec.perimeter / 23.0), 3, 5))
    return Petals(sec, n, 0.50 * sec.d, phase=(pull or 0.0) + math.pi / n)


def crown(sec: Section) -> Petals:
    n = max(3, int(round(sec.perimeter / 34.0)))
    return Petals(sec, n, min(0.20 * sec.d, 0.34 * sec.perimeter / n), sharp=0.9, through=True)


def suture(sec: Section, towards: Optional[Sequence[float]] = None, together: bool = False, plate: bool = False, pull: Optional[Callable[[np.ndarray], np.ndarray]] = None, least: int = 0) -> Suture:
    """`together`: several seams with one straight way in. `pull`: how strongly points of the section are pulled apart, 0..1."""
    return Suture(sec, towards=towards, flat=together or plate, head=float(np.clip(1.6 * sec.d, 7.0, 16.0)) if plate else None, pull=pull, least=least)


def hidden(sec: Section, style: str, pull: Optional[float] = None, lead: Optional[float] = None, about: Optional[Sequence[float]] = None) -> Petals:
    """A bud, a liana or a calyx whose petals stay inside the branch (chosen by the operator from printed-size models, 2026-12-24)."""
    n, height, sharp, top, rest = HIDDEN[style]
    turned = style != "grown_calyx"
    return Petals(sec, n, height * sec.d, lead=(lead or LEAD * sec.d) if turned else None, phase=(pull or 0.0) + math.pi / n, sharp=sharp, about=about, hidden=(top, rest))


def together_bud(sec: Section, about: Sequence[float], lead: float) -> Petals:
    """One of several branches that are turned in at the same time round a common axis at `about`: petals set evenly round that axis, as in one large bud."""
    n = int(np.clip(round(sec.perimeter / 23.0), 3, 5))
    out = sec.centre - np.asarray(about, dtype=np.float64)
    return Petals(sec, n, (0.56 if n == 3 else 0.50) * sec.d, lead=lead, phase=math.atan2(float(out[1]), float(out[0])) + math.pi / n, about=about)


def grid_step(d: float) -> float:
    return 0.22 if d < 16.0 else 0.35 if d < 32.0 else 0.5


# --------------------------------------------------------------------------------------
# Cutting
# --------------------------------------------------------------------------------------

@dataclass
class Tools:
    """What to take from the body so that the upper (`not_up`) or the lower part (`not_low`) stays; `probe_*`: slices of the branch just beyond the seam."""

    not_up: mf.Manifold
    not_low: mf.Manifold
    probe_up: mf.Manifold
    probe_low: mf.Manifold
    lo: np.ndarray
    hi: np.ndarray
    room: mf.Manifold                            # the box without the neighbours: the tools work only here
    alone: bool                                  # no other branch passes through the box


def _branch_in(man: mf.Manifold, lo: np.ndarray, hi: np.ndarray, sec: Section) -> Tuple[mf.Manifold, mf.Manifold]:
    """(everything in the box, the piece the seam goes through): the one whose section at the seam is the section the seam was made for."""
    whole = man ^ mf.Manifold.cube((hi - lo).tolist()).translate(lo.tolist())
    comps = [p for p in whole.decompose() if float(p.volume()) > 0.5]
    if not comps:
        raise CannotGrow("no branch")
    if len(comps) == 1:
        return whole, comps[0]
    own = mf.CrossSection([sec.outline, *sec.holes])
    return whole, max(comps, key=lambda p: float((p.slice(0.0) ^ own).area()))


def _skin(man: mf.Manifold, lo: np.ndarray, hi: np.ndarray, dense: float = 0.45, seed: int = 9) -> Tuple[np.ndarray, np.ndarray]:
    """Points spread over the skin in the box, about two and a half on every `dense` x `dense` mm, with outward normals. Distances are then measured to the
    plane of the nearest point, so the gaps between points do not matter on a smooth skin."""
    man = man ^ mf.Manifold.cube((hi - lo).tolist()).translate(lo.tolist())
    t = to_trimesh(man)
    if not len(t.faces):
        raise CannotGrow("no skin")
    area = t.area_faces
    count = int(np.clip(2.5 * float(area.sum()) / dense ** 2, 2000, 400_000))
    rng = np.random.default_rng(seed)
    f = rng.choice(len(area), size=count, p=area / area.sum())
    r = rng.random((count, 2))
    over = r.sum(1) > 1.0
    r[over] = 1.0 - r[over]
    tri = t.triangles[f]
    c = tri[:, 0] + r[:, :1] * (tri[:, 1] - tri[:, 0]) + r[:, 1:] * (tri[:, 2] - tri[:, 0])
    ok = (c > lo + 0.01).all(1) & (c < hi - 0.01).all(1)                  # the walls of the box are not skin
    return c[ok], t.face_normals[f][ok]


def _square_on(field: np.ndarray, h: float) -> np.ndarray:
    """Field divided by its slope: near the seam it is a distance."""
    slope = np.zeros_like(field)
    for axis in range(3):
        g = np.gradient(field, h, axis=axis)
        slope += g * g
    return field / np.clip(np.sqrt(slope), 0.25, 40.0)


def _without_neighbours(branch: mf.Manifold, whole: mf.Manifold) -> mf.Manifold:
    """The box without the other branches that pass through it. The skin shared with the body must not lie on the border of the tool."""
    b = box(whole) + np.array([-1.0, -1.0, -1.0, 1.0, 1.0, 1.0])
    out = mf.Manifold.cube((b[3:] - b[:3]).tolist()).translate(b[:3].tolist())
    mine, volume = box(branch), float(branch.volume())
    for p in whole.decompose():
        if float(p.volume()) > 0.5 and not (np.abs(box(p) - mine).max() < 0.05 and abs(float(p.volume()) - volume) < 0.02 * volume):
            hull = p.hull()
            out = out - (hull if float((hull ^ branch).volume()) < 0.01 else p)
    return out


def tools(man: mf.Manifold, seam: Any, clearance: float, h: Optional[float] = None, lip: Optional[float] = None, reach: Optional[Tuple[float, float]] = None) -> Tools:
    """Tools of one seam; `man` is the body in the frame of the seam. `reach`: how far down and up the box has to go, when further than the seam itself."""
    check_cancelled()
    from scipy.spatial import cKDTree

    sec = seam.sec
    size = min(sec.d, 2.0 * sec.short)
    h = h or min(grid_step(size), max((2.4 if size < 16.0 else 2.7 if size < 24.0 else 3.5) * clearance, 0.2))      # a narrow gap needs a finer grid; at a gap of 0.1 nineteen places in twenty keep 0.092
    o, (z0, z1) = sec.outline, seam.span
    lo, hi = np.array([*(o.min(0) - pad_of(sec)), z0 - 2.0]), np.array([*(o.max(0) + pad_of(sec)), z1 + 2.0])
    if reach is not None:
        lo[2], hi[2] = min(lo[2], reach[0]), max(hi[2], reach[1])
    net_lo, net_hi = np.array([lo[0], lo[1], z0 - 2.0]) - 0.6, np.array([hi[0], hi[1], z1 + 2.0]) + 0.6      # the grid only as long as the seam; the rest of the box is plain
    volume = float(np.prod(net_hi - net_lo))
    h = max(h, (volume / 6.0e6) ** (1.0 / 3.0))
    lip = max(LIP if lip is None else lip, 0.05)
    whole, branch = _branch_in(man, lo, hi, sec)
    if hasattr(seam, "regions"):                                          # a wedge for a section of any shape makes its two places itself, on a grid that is fine only across
        return _tools(man, sec, whole, branch, *seam.regions(net_lo, net_hi), lo, hi, z0, z1)
    dense = 0.45 if sec.d < 20.0 else 0.6
    c, n = _skin(branch, np.array([lo[0], lo[1], max(lo[2], z0 - 2.0)]), np.array([hi[0], hi[1], min(hi[2], z1 + 2.0)]), dense)
    ax = _axes(net_lo, net_hi, h)
    x, y, z = _net(ax)
    if hasattr(seam, "walls"):                                            # a wedge has two walls of its own, not one gap everywhere
        wall_up, wall_low = seam.walls(x, y, z, h)
        light = min(FINE, 0.08 * clearance)
        return _tools(man, sec, whole, branch, _solid(wall_up, ax, h).simplify(light), _solid(wall_low, ax, h).simplify(light), lo, hi, z0, z1)
    j = _square_on(np.asarray(seam.field(x, y, z), dtype=np.float32), h)
    # Distance from the skin with a sign: no edge on the skin itself, so the rim comes out smooth. Needed only close to the seam.
    blunt = lip * BLUNT / LIP
    near = np.abs(j) < 0.5 * clearance + 1.6 * blunt + 2.5 * h
    tree, idx = cKDTree(c), np.nonzero(near)
    size = np.array([q // 4 + 1 for q in j.shape])                        # first in blocks of four: deep inside the branch there is no skin to ask about
    block = np.ravel_multi_index([q // 4 for q in idx], size)
    some, back = np.unique(block, return_inverse=True)
    middles = np.column_stack([a[0] + (4 * q + 1.5) * h for a, q in zip(ax, np.unravel_index(some, size))])
    close = np.isfinite(tree.query(middles, distance_upper_bound=2.0 * blunt + dense + 2.7 * h, workers=4)[0])[back]
    idx = tuple(q[close] for q in idx)
    pts = np.column_stack([a[i] for a, i in zip(ax, idx)])
    dist, i = tree.query(pts, distance_upper_bound=2.0 * blunt + dense, workers=4)
    found = np.isfinite(dist)
    under = np.full(len(dist), 2.0 * blunt)                               # depth under the skin, negative outside
    to_plane = -np.einsum("ij,ij->i", pts[found] - c[i[found]], n[i[found]])
    aside = np.sqrt(np.maximum(dist[found] ** 2 - to_plane ** 2, 0.0))
    under[found] = np.where(aside < 1.8 * dense, to_plane, np.sign(to_plane) * dist[found])      # far aside: a crease of the skin
    rim = np.zeros_like(j)
    level = np.zeros(len(dist))                                           # 0: the seam meets the skin squarely, 1: it runs along it
    where = [np.clip(q[found], 1, m - 2) for q, m in zip(idx, j.shape)]
    slope = [j[tuple(w + (k == q) for k, w in enumerate(where))] - j[tuple(w - (k == q) for k, w in enumerate(where))] for q in range(3)]
    level[found] = np.abs(sum(g * n[i[found], q] for q, g in enumerate(slope))) / np.maximum(np.sqrt(sum(g * g for g in slope)), 1e-6)
    edge = lip + (blunt - lip) * smooth(level, 0.45, 0.80)
    rim[idx] = 0.62 * edge * np.clip(1.0 - under / edge, 0.0, 1.6) ** 2
    # Flat stretches of the seam do not need the triangles of the grid; every later cut would drag them along.
    light = min(FINE, 0.08 * clearance)
    up, low = _solid(j - 0.5 * clearance - rim, ax, h).simplify(light), _solid(-j - 0.5 * clearance - rim, ax, h).simplify(light)
    return _tools(man, sec, whole, branch, up, low, lo, hi, z0, z1)


def _tools(man: mf.Manifold, sec: Section, whole: mf.Manifold, branch: mf.Manifold, up: mf.Manifold, low: mf.Manifold, lo: np.ndarray, hi: np.ndarray, z0: float, z1: float) -> Tools:
    """From the regions of both parts to what has to be taken away."""
    crate = mf.Manifold.cube((hi - lo).tolist()).translate(lo.tolist())
    wide = [float(hi[0] - lo[0]) + 0.8, float(hi[1] - lo[1]) + 0.8]
    if hi[2] > z1 + 2.1:                                                  # above the seam everything belongs to the upper part, below it to the lower one
        up = up + mf.Manifold.cube([*wide, float(hi[2] - z1)]).translate([float(lo[0]) - 0.4, float(lo[1]) - 0.4, z1 + 1.0])
    if lo[2] < z0 - 2.1:
        low = low + mf.Manifold.cube([*wide, float(z0 - lo[2])]).translate([float(lo[0]) - 0.4, float(lo[1]) - 0.4, float(lo[2]) - 1.0])
    not_up, not_low = crate - up, crate - low
    room, alone = crate, float(whole.volume()) - float(branch.volume()) <= 0.5
    if not alone:
        room = _without_neighbours(branch.simplify(0.005), whole)
        not_up, not_low = not_up ^ room, not_low ^ room

    def probe(sign: int) -> mf.Manifold:                               # a slice of the real branch: a ball in the middle would fall into the hollow of a tube
        at = hi[2] + 0.05 if sign > 0 else lo[2] - 1.05
        comps = man.slice(at + 0.5).decompose()
        if not comps:
            raise CannotGrow("branch ends")
        near = mf.CrossSection([sec.outline, *sec.holes]).offset(2.0)
        own = max(comps, key=lambda q: float((q ^ near).area()))
        if float((own ^ near).area()) < 0.1 * float(own.area()):
            raise CannotGrow("branch ends")                              # only a neighbour is left there
        return mf.Manifold.extrude(own, 1.0).translate([0.0, 0.0, at])

    return Tools(not_up, not_low, probe(1), probe(-1), lo, hi, room, alone)


def cut(man: mf.Manifold, seam: Any, clearance: float, h: Optional[float] = None, lip: Optional[float] = None) -> Tuple[mf.Manifold, mf.Manifold]:
    """(upper part, lower part) of a body given in the frame of the seam."""
    t = tools(man, seam, clearance, h, lip)
    out = []
    for take, mark in ((t.not_up, t.probe_up), (t.not_low, t.probe_low)):
        pieces = [p for p in (man - take).decompose() if float(p.volume()) > 0.5]
        if not pieces:
            raise CannotGrow("nothing left")
        out.append(max(pieces, key=lambda p: float((p ^ mark).volume())).simplify(0.003))
    if float((out[0] ^ out[1]).volume()) > 0.5:
        raise CannotGrow("the body still holds together elsewhere")
    return out[0], out[1]


def flare(man: mf.Manifold, seam: Any, extra: float, h: float = 0.6) -> mf.Manifold:
    """A swelling of the branch round the seam, from the same field: it rises over the middle of the petals, disappears in the furrow of the seam, and fades along the
    branch and to the sides. Returns the thicker stretch of the branch, to be joined with the body."""
    check_cancelled()
    from scipy.ndimage import gaussian_filter
    from scipy.spatial import cKDTree

    sec = seam.sec
    z0, z1 = seam.span
    length = 0.85 * sec.d
    o = sec.outline
    lo = np.array([*(o.min(0) - 5.0 - extra), z0 - 1.6 * length])
    hi = np.array([*(o.max(0) + 5.0 + extra), z1 + 1.6 * length])
    h = max(h, (float(np.prod(hi - lo)) / 1.5e6) ** (1.0 / 3.0))
    _whole, branch = _branch_in(man, lo, hi, sec)
    c, n = _skin(branch, lo, hi, 0.6)
    ax = _axes(lo, hi, h)
    x, y, z = np.meshgrid(*ax, indexing="ij")
    p = np.column_stack([x.ravel(), y.ravel(), z.ravel()])
    r, i = cKDTree(c).query(p, k=4, workers=2)
    side = np.einsum("ijk,ijk->ij", p[:, None] - c[i], n[i])
    w = 1.0 / (r + 0.05)
    s = (side * w).sum(1) / w.sum(1)
    away = np.where((np.abs(s) > 0.6 * r[:, 0]) & (r[:, 0] >= 1.2), np.sign(s) * r[:, 0], s).reshape(x.shape)
    zz = np.where(z > z1, (z - z1) / length, np.where(z < z0, (z0 - z) / length, 0.0))
    fade = (1.0 - smooth(zz, 0.0, 1.25)) * (1.0 - smooth(-sec.depth(x, y), 1.2 + extra, 4.2 + extra))
    furrow = 1.0 - 0.75 * np.exp(-(_square_on(seam.field(x, y, z), h) / (0.16 * sec.d)) ** 2)
    if seam.name == "suture":
        furrow = gaussian_filter(furrow, 1.5 / h)                       # the distance from the curve has a crease along the middle of a lobe
    body = _solid(extra * fade * furrow - 0.06 * (1.0 - fade) - 0.02 - away, ax, h)
    body = body.trim_by_plane([0.0, 0.0, 1.0], float(lo[2] + 1.0)).trim_by_plane([0.0, 0.0, -1.0], float(-(hi[2] - 1.0)))
    comps = body.decompose()
    if not comps:
        raise CannotGrow("no swelling")
    return max(comps, key=lambda q: float(q.volume())).simplify(0.01)


# --------------------------------------------------------------------------------------
# Checks made before and after the cut
# --------------------------------------------------------------------------------------

def rises(seam: Any, h: float = 0.7) -> float:
    """Smallest slope of the field along the way out, on the seam itself. At or above zero the parts cannot catch. Cheap: done before anything is cut."""
    sec = seam.sec
    h = max(h, sec.long / 160.0)
    lo, hi = np.array([*sec.outline.min(0), seam.span[0]]), np.array([*sec.outline.max(0), seam.span[1]])
    ax = _axes(lo, hi, h)
    x, y, z = np.meshgrid(*ax, indexing="ij")
    val = seam.field(x, y, z)
    g = np.gradient(val, h)
    n = np.maximum(np.sqrt(sum(a * a for a in g)), 1e-9)
    v = seam.motion.velocity(x, y, z)
    use = (np.abs(val / n) < h) & (sec.depth(x, y) > 0.0)
    use[[0, -1]] = use[:, [0, -1]] = use[:, :, [0, -1]] = False
    if seam.motion.kind == "arc":
        use &= z < seam.motion.radius
    if not use.any():
        raise CannotGrow("seam outside of the branch")
    return float(np.percentile((sum(a * b for a, b in zip(g, v)) / n)[use], 0.5))


def way_out(seam: Any, up: mf.Manifold, low: mf.Manifold, step: float = 0.3) -> Dict[str, float]:
    """Largest collision (mm3) on the way out, looked at every `step` mm measured at the skin. Parts in the frame of the seam."""
    m = seam.motion
    ds = step / math.hypot(1.0, 2.0 * math.pi * m.reach / m.lead) if m.kind == "screw" else step
    worst, at = 0.0, 0.0
    for s in np.linspace(0.0, m.travel, int(np.clip(math.ceil(m.travel / max(ds, 1e-3)), 1, 2000)) + 1):
        v = float((up.transform(m.matrix(float(s)).tolist()) ^ low).volume())
        if v > worst:
            worst, at = v, float(s)
    return {"collision_mm3": round(worst, 4), "at_mm": round(at, 2), "travel_mm": round(m.travel, 1)}


def gap(up: mf.Manifold, low: mf.Manifold, seam: Any, count: int = 6000, seed: int = 3) -> Tuple[Dict[str, float], np.ndarray]:
    """Gap measured from the walls of the lower part straight to the upper one: median, smallest; and the places it was measured at."""
    t = to_trimesh(low)
    rng = np.random.default_rng(seed)
    z = t.triangles_center[:, 2]
    f = np.nonzero((z > seam.span[0] - 2.0) & (z < seam.span[1] + 2.0))[0]
    w = t.area_faces[f]
    f = f[rng.choice(len(f), count, p=w / w.sum())]
    a = rng.random((count, 2))
    a[a.sum(1) > 1.0] = 1.0 - a[a.sum(1) > 1.0]
    tri = t.triangles[f]
    p = tri[:, 0] + a[:, :1] * (tri[:, 1] - tri[:, 0]) + a[:, 1:] * (tri[:, 2] - tri[:, 0])
    n = t.face_normals[f]
    got, at = [], []
    for q, v in zip(p, n):
        hit = up.ray_cast((q - 0.01 * v).tolist(), (q + 2.2 * v).tolist())
        if hit and float(np.dot(hit[0].normal, v)) < -0.8:
            got.append(float(np.dot(np.asarray(hit[0].position) - q, v)))
            at.append(q)
    if len(got) < 20:
        raise CannotGrow("no contact")
    val, pts = np.array(got), np.array(at)
    inner = val < np.median(val) + 0.12                                  # without the rounded rim
    return {"median_mm": round(float(np.median(val[inner])), 3), "min_mm": round(float(val.min()), 3)}, pts[inner]


def edge_waviness(points: np.ndarray, width: float) -> float:
    """How far the seam leaves the best plane, as a share of the width of the place. A flat cut has 0."""
    p = points - points.mean(0)
    _u, _s, vt = np.linalg.svd(p[:: max(1, len(p) // 4000)], full_matrices=False)
    return float(np.ptp(np.percentile(p @ vt[2], [2.0, 98.0]))) / max(float(width), 1e-6)

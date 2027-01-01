"""Smooth body of a force sketch: limbs that leave a joint the way a branch leaves a trunk, plates that swell over them.

`limb_curves` bends the straight bars of a layout gently at the joints; `sketch_mesh` joins limbs and plates into one closed
surface (smooth union of distance fields); `plate_top` is the exact upper face of a plate, so shelves and roofs stay even.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import trimesh

from biotopo.engine.cancel import check_cancelled
from biotopo.engine.force_layout import DECK, FREE, SUPPORT, Layout


@dataclass
class Plate:
    """A surface that people use: shelf, seat, roof, deck. Flat or gently domed (`rise`), rounded outline, thinner at the edge."""

    name: str
    x: Tuple[float, float]
    y: Tuple[float, float]
    z: float                                         # upper face, at the edge middle when domed
    thickness: float
    rise: float = 0.0                                # height of the crown above the edge
    edge: float = 0.6                                # thickness at the edge / in the middle
    square: float = 4.0                              # exponent of the outline: 2 = ellipse, large = rectangle
    taper: float = 1.0                               # of a long plate: 1 = narrows all along, 0 = straight sides and round ends

    @property
    def caps(self) -> Tuple[float, float]:
        """Lengths of the rounded ends along x and y; between them the sides are straight."""
        a, b = 0.5 * (self.x[1] - self.x[0]), 0.5 * (self.y[1] - self.y[0])
        short = min(a, b)
        return short + (a - short) * self.taper, short + (b - short) * self.taper

    def outline(self, scale: float = 1.0, count: int = 96) -> np.ndarray:
        """(count, 2) points on the outline, counter-clockwise."""
        a, b = 0.5 * (self.x[1] - self.x[0]), 0.5 * (self.y[1] - self.y[0])
        ca, cb = self.caps
        t = np.linspace(0.0, 2.0 * np.pi, count, endpoint=False) + np.pi / count
        cs, sn = np.cos(t), np.sin(t)
        x = np.sign(cs) * (a - ca + ca * np.abs(cs) ** (2.0 / self.square))
        y = np.sign(sn) * (b - cb + cb * np.abs(sn) ** (2.0 / self.square))
        return np.stack([0.5 * sum(self.x) + scale * x, 0.5 * sum(self.y) + scale * y], 1)

    @property
    def share(self) -> float:
        """Area of the outline / area of its rectangle."""
        p = self.outline(count=720)
        p = p - p.mean(0)
        q = np.roll(p, -1, 0)
        return float(0.5 * abs((p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]).sum()) / ((self.x[1] - self.x[0]) * (self.y[1] - self.y[0])))

    def rho(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """0 in the middle, 1 on the outline."""
        a, b = 0.5 * (self.x[1] - self.x[0]), 0.5 * (self.y[1] - self.y[0])
        ca, cb = self.caps
        u, v = np.maximum(np.abs(x - 0.5 * sum(self.x)) - (a - ca), 0.0) / ca, np.maximum(np.abs(y - 0.5 * sum(self.y)) - (b - cb), 0.0) / cb
        return (u ** self.square + v ** self.square) ** (1.0 / self.square)

    def top(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        return self.z + (self.rise * (1.0 - np.minimum(self.rho(x, y), 1.2) ** 2) if self.rise else 0.0 * (x + y))

    def depth(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        r = np.minimum(self.rho(x, y), 1.0)
        return self.thickness * (1.0 - (1.0 - self.edge) * r ** 3)

    def distance(self, x: np.ndarray, y: np.ndarray, z: np.ndarray, least: float = 0.0) -> np.ndarray:
        """`least`: no thinner than this, so that a coarse grid still sees the rim."""
        t = np.maximum(self.depth(x, y), least)
        a = 0.5 * min(self.x[1] - self.x[0], self.y[1] - self.y[0])
        side = (self.rho(x, y) - 1.0) * a
        up = np.abs(z - self.top(x, y) + 0.5 * t) - 0.5 * t
        r = 0.5 * max(self.thickness * self.edge, least)                          # rounded rim
        p, q = side + r, up + r
        return np.minimum(np.maximum(p, q), 0.0) + np.hypot(np.maximum(p, 0.0), np.maximum(q, 0.0)) - r


def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v


def limb_curves(lay: Layout, area: np.ndarray, normals: Dict[int, np.ndarray], samples: int = 17, bend: float = 1.0) -> Tuple[np.ndarray, np.ndarray]:
    """(m, samples, 3) points along every bar, and how far each curve leaves its straight line [mm]."""
    m = len(lay.I)
    d, L = lay.d, lay.L
    tangent = np.zeros((m, 2, 3))                                                   # direction away from the node at both ends
    for node in range(len(lay.X)):
        ends = [(e, 0, d[e]) for e in np.flatnonzero((lay.I == node) & ~lay.deck)] + [(e, 1, -d[e]) for e in np.flatnonzero((lay.J == node) & ~lay.deck)]
        if not ends:
            continue
        if len(ends) == 2 and normals.get(node) is None:                              # only passing through: one line without a knee
            on = _unit(ends[0][2] - ends[1][2])
            tangent[ends[0][0], ends[0][1]], tangent[ends[1][0], ends[1][1]] = on, -on
            continue
        weight = np.array([area[e] for e, _s, _v in ends])
        lead = int(np.argmax(weight))
        trunk = ends[lead][2]
        normal = normals.get(node)
        for q, (e, side, v) in enumerate(ends):
            t = v
            if normal is not None:                                                   # rooted in the floor or wall, or fanning out under a plate
                pull = 0.55 if lay.kind[node] == SUPPORT else 0.35
                t = v + bend * pull * normal * max(float(v @ normal), 0.25)
            elif q != lead:
                along = float(-(v @ trunk))
                if along > 0.05:                                                     # goes on from the trunk: leaves it almost along it
                    t = v + bend * 0.9 * along * (-trunk)
            else:
                rest = [k for k in range(len(ends)) if k != lead and float(-(ends[k][2] @ trunk)) > 0.05]
                if rest:
                    on = _unit(sum(weight[k] * ends[k][2] for k in rest))
                    t = v - bend * 0.7 * on
            tangent[e, side] = v if lay.kind[lay.I[e]] == SUPPORT and lay.kind[lay.J[e]] == SUPPORT else _unit(t)          # a strap along the wall stays on it
    s = np.linspace(0.0, 1.0, samples)
    h00, h10, h01, h11 = 2 * s ** 3 - 3 * s ** 2 + 1, s ** 3 - 2 * s ** 2 + s, -2 * s ** 3 + 3 * s ** 2, s ** 3 - s ** 2
    P, Q = lay.X[lay.I], lay.X[lay.J]
    k = 0.75 * L[:, None]
    curve = P[:, None] * h00[None, :, None] + (k * tangent[:, 0])[:, None] * h10[None, :, None] + Q[:, None] * h01[None, :, None] - (k * tangent[:, 1])[:, None] * h11[None, :, None]
    line = P[:, None] + (Q - P)[:, None] * s[None, :, None]
    off = curve - line
    away = np.linalg.norm(off - np.einsum("msi,mi->ms", off, d)[:, :, None] * d[:, None], axis=2).max(1)          # across the limb: points sliding along it bend nothing
    cap = 0.13 * L
    f = np.minimum(1.0, cap / np.maximum(away, 1e-9))
    straight = P[:, None] * h00[None, :, None] + Q[:, None] * h01[None, :, None]        # shorter handles keep the direction at both ends, so neighbours still meet without a knee
    curve = straight + (curve - straight) * f[:, None, None]
    return curve, np.where(lay.deck, 0.0, away * f)


def arms(lay: Layout) -> List[List[Tuple[int, bool]]]:
    """Bars that go on through a free joint without a branch are one limb to the eye: (bar, turned round) from end to end."""
    bars = np.flatnonzero(~lay.deck)
    at: Dict[int, List[int]] = {}
    for e in bars:
        for q in (int(lay.I[e]), int(lay.J[e])):
            at.setdefault(q, []).append(int(e))
    through = {q for q, es in at.items() if len(es) == 2 and lay.kind[q] == FREE}
    out, seen = [], set()
    for first in sorted(int(e) for e in bars):
        if first in seen:
            continue
        run = [(first, False)]
        seen.add(first)
        for forward in (True, False):
            while True:
                e, turned = run[-1] if forward else run[0]
                q = int(lay.I[e] if turned == forward else lay.J[e])
                if q not in through:
                    break
                nxt = next((k for k in at[q] if k not in seen), None)
                if nxt is None:
                    break
                seen.add(nxt)
                if forward:
                    run.append((nxt, int(lay.J[nxt]) == q))
                else:
                    run.insert(0, (nxt, int(lay.I[nxt]) == q))
        out.append(run)
    return out


def ends_of(lay: Layout, arm: Sequence[Tuple[int, bool]]) -> Tuple[int, int]:
    (a, ta), (b, tb) = arm[0], arm[-1]
    return int(lay.J[a] if ta else lay.I[a]), int(lay.I[b] if tb else lay.J[b])


def end_to_end(values: np.ndarray, arm: Sequence[Tuple[int, bool]]) -> np.ndarray:
    """Samples of the bars of an arm one after another, every joint once."""
    parts = [values[e][::-1] if turned else values[e] for e, turned in arm]
    return np.concatenate([parts[0]] + [q[1:] for q in parts[1:]])


def limb_radii(lay: Layout, r: np.ndarray, plates: Sequence[Plate] = (), samples: int = 17) -> np.ndarray:
    """(m, samples): slimmer in the middle, swelling towards the joints like a long bone; broader where it is rooted."""
    s = np.linspace(0.0, 1.0, samples)
    near0, near1 = np.clip(1.0 - s / 0.35, 0.0, 1.0) ** 2, np.clip(1.0 - (1.0 - s) / 0.35, 0.0, 1.0) ** 2
    big = np.zeros(len(lay.X))
    bars = np.flatnonzero(~lay.deck)
    many = np.bincount(np.concatenate([lay.I[bars], lay.J[bars]]), minlength=len(lay.X))
    mean = np.bincount(np.concatenate([lay.I[bars], lay.J[bars]]), np.concatenate([r[bars], r[bars]]), minlength=len(lay.X)) / np.maximum(many, 1)
    np.maximum.at(big, lay.I[bars], r[bars])
    np.maximum.at(big, lay.J[bars], r[bars])
    out = np.zeros((len(lay.I), samples))
    for e in bars:
        ends = []
        for node in (lay.I[e], lay.J[e]):
            if lay.kind[node] == SUPPORT:
                ends.append(0.30 * r[e])
            elif lay.kind[node] == DECK:
                ends.append(0.35 * r[e] * float(abs(lay.d[e][2])))                   # a capital under the plate; a limb that runs along it needs none
            elif many[node] == 2:                                                    # passing through: the same size on both sides, never thinner than needed by more than a little
                ends.append(max(float(mean[node] - r[e]), -0.08 * r[e]))
            else:
                ends.append(min(0.45 * (big[node] - r[e]), 0.6 * r[e]))
        out[e] = r[e] + ends[0] * near0 + ends[1] * near1
        for node, near in ((lay.I[e], np.clip(1.0 - s / 0.5, 0.0, 1.0)), (lay.J[e], np.clip(1.0 - (1.0 - s) / 0.5, 0.0, 1.0))):
            if lay.kind[node] == DECK and plates:                                    # never wider than the strip it holds
                p = plates[int(np.argmin([abs(float(q.top(lay.X[node][0], lay.X[node][1])) - 0.5 * q.thickness - lay.X[node][2]) + 1e3 * max(0.0, float(q.rho(lay.X[node][0], lay.X[node][1])) - 1.0) for q in plates]))]
                cap = max(0.42 * min(p.x[1] - p.x[0], p.y[1] - p.y[0]), 0.5 * p.thickness, float(r[e]))              # only the swelling is limited, never the section that the forces need
                out[e] = np.minimum(out[e], cap + (np.maximum(out[e], cap) - cap) * (1.0 - near) + 0.0)
    return out


def veins(lay: Layout, frame: Any, plates: Sequence[Plate]) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Ribs under a plate along its most bent strips, like the veins of a leaf: centre lines and radii."""
    out = []
    M = frame.M.max(0)
    for q, p in enumerate(plates):
        ids = np.flatnonzero(lay.deck & (lay.plate == q))
        if not len(ids) or min(p.x[1] - p.x[0], p.y[1] - p.y[0]) < 6.0 * p.thickness:                # a narrow strip is a rib already
            continue
        per = M[ids] / np.maximum(lay.width[ids], 1e-9)
        slim = lay.width[ids] < 0.9 * np.median(lay.width[ids])                       # diagonals only stiffen the calculation
        top = float(per[~slim].max(initial=0.0))
        for e, m, s in zip(ids, per, slim):
            if s or m < 0.30 * top:
                continue
            a, b = lay.X[lay.I[e]], lay.X[lay.J[e]]
            t = np.linspace(-0.12, 1.12, 13)
            c = a + (b - a) * t[:, None]
            x, y = c[:, 0], c[:, 1]
            depth = p.depth(x, y)
            rho = p.rho(x, y)
            r = 0.52 * depth * (0.45 + 0.55 * math.sqrt(m / max(top, 1e-9))) * np.where(rho > 0.9, 0.4, 1.0) * (1.0 - 0.35 * np.clip(np.abs(2.0 * t - 1.0) - 1.0, 0.0, 0.24) / 0.24)
            c[:, 2] = p.top(x, y) - 0.80 * depth
            out.append((c, r))
    return out


@dataclass(frozen=True)
class Foot:
    """Where the body meets one support: a flat face, one rounded plate for all its screws, and the limbs that spread into it."""

    name: str
    axis: int
    side: float                                      # +1: the body lies on the positive side of the face
    flat: float                                      # position of the face on the axis
    outline: np.ndarray                              # (k, 2) convex, counter-clockwise, in the two other axes (ascending)
    depth: float                                     # thickness of the plate; 0 = no plate, the limb itself ends flat
    nodes: Tuple[int, ...]                           # support nodes that belong to it
    spread: float                                    # radius to which a limb widens at the face
    stands: bool = False

    @property
    def across(self) -> List[int]:
        return [c for c in range(3) if c != self.axis]

    def outside(self, q: Sequence[np.ndarray]) -> np.ndarray:
        """Distance to the outline in the plane of the face, negative inside."""
        a, b = (q[c] for c in self.across)
        p, n = self.outline, np.roll(self.outline, -1, 0) - self.outline
        n = np.stack([n[:, 1], -n[:, 0]], 1) / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
        d = n[0, 0] * (a - p[0, 0]) + n[0, 1] * (b - p[0, 1])
        for i in range(1, len(p)):
            d = np.maximum(d, n[i, 0] * (a - p[i, 0]) + n[i, 1] * (b - p[i, 1]))
        return d


def rounded_hull(discs: Sequence[Tuple[np.ndarray, float]], lo: Optional[np.ndarray] = None, hi: Optional[np.ndarray] = None) -> np.ndarray:
    """Convex outline around discs in a plane, kept between `lo` and `hi`."""
    from scipy.spatial import ConvexHull

    t = np.linspace(0.0, 2.0 * np.pi, 48, endpoint=False)
    pts = np.concatenate([np.asarray(c)[None] + r * np.stack([np.cos(t), np.sin(t)], 1) for c, r in discs])
    if lo is not None and hi is not None:
        pts = np.clip(pts, lo, hi)
    return pts[ConvexHull(pts).vertices]


def rooted(curve: np.ndarray, radii: np.ndarray, end: int, normal: np.ndarray, spread: float) -> Tuple[np.ndarray, np.ndarray]:
    """The limb goes on behind the face, a little wider: cut flat there it spreads into the support like a root."""
    toward = _unit(curve[end] - (curve[3] if end == 0 else curve[-4]))                # it runs on in its own direction, so a slanted leg gets no ball at its end
    toward = _unit(toward - 0.35 * normal)
    r = 1.12 * spread
    deep = curve[end] + toward * 1.3 * spread
    radii = radii.copy()
    radii[end] = min(max(float(radii[end]), 0.92 * spread), spread)
    return (np.vstack([deep[None], curve]), np.concatenate([[r], radii])) if end == 0 else (np.vstack([curve, deep[None]]), np.concatenate([radii, [r]]))


def tucked(line: np.ndarray, rad: np.ndarray, plates: Sequence[Plate], stood: Any = (), blend: float = 0.0) -> np.ndarray:
    """The limb stays under the used faces, all the way, also beside their edge; `stood`: faces that it stands on."""
    line = line.copy()
    for i, p in enumerate(plates):
        if i in stood:
            continue
        top = p.top(line[:, 0], line[:, 1])
        beside = rad / (0.5 * min(p.x[1] - p.x[0], p.y[1] - p.y[0]))
        on = (p.rho(line[:, 0], line[:, 1]) < 1.03 + beside) & (line[:, 2] > top - p.thickness - 3.0 * rad) & (line[:, 2] < top + 0.6 * p.thickness)
        line[:, 2] = np.where(on, np.minimum(line[:, 2], top - np.maximum(rad + min(0.25 * blend, 0.4 * p.thickness), 0.5 * p.thickness)), line[:, 2])
    return line


def flowing(line: np.ndarray, rad: np.ndarray, plates: Sequence[Plate], stood: Any = (), blend: float = 0.0) -> Tuple[np.ndarray, np.ndarray]:
    """As `tucked`, for a body with soft joints: a steep limb runs into the plate and melts into it, so no ball hangs under it; only a flat one is lowered."""
    way = np.gradient(line, axis=0)
    steep = np.clip((np.abs(way[:, 2]) / np.maximum(np.linalg.norm(way, axis=1), 1e-9) - 0.35) / 0.3, 0.0, 1.0)
    low = tucked(line, rad, plates, stood, blend)
    out = low + (line - low) * steep[:, None]
    rad = rad.copy()
    for i, p in enumerate(plates):
        if i in stood:
            continue
        top = p.top(out[:, 0], out[:, 1])
        on = (p.rho(out[:, 0], out[:, 1]) < 1.03 + rad / (0.5 * min(p.x[1] - p.x[0], p.y[1] - p.y[0]))) & (out[:, 2] > top - p.thickness - 3.0 * rad) & (out[:, 2] < top + 0.6 * p.thickness)
        rad = np.where(on, np.minimum(rad, np.maximum(top - out[:, 2], 0.45 * p.thickness)), rad)
    return out, rad


def rising_limbs(lay: Layout, curves: np.ndarray, plates: Sequence[Plate]) -> Dict[int, set]:
    """Limbs that go up from the used face of some plate, with those plates."""
    out: Dict[int, set] = {}
    for e in np.flatnonzero(~lay.deck):
        c = curves[e]
        for i, p in enumerate(plates):
            on = p.rho(c[:, 0], c[:, 1]) < 1.0
            if (on & (c[:, 2] > p.top(c[:, 0], c[:, 1]) + 0.5 * p.thickness)).any() and any(
                    lay.kind[q] == DECK and abs(float(p.top(lay.X[q][0], lay.X[q][1])) - 0.5 * p.thickness - lay.X[q][2]) < 1e-3 * p.thickness + 1e-6 for q in (lay.I[e], lay.J[e])):
                out.setdefault(int(e), set()).add(i)
    return out


def _blend(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    """Smooth minimum: a fillet of size k."""
    h = np.maximum(k - np.abs(a - b), 0.0) / k
    return np.minimum(a, b) - h * h * h * k / 6.0


def sketch_mesh(lay: Layout, curves: np.ndarray, radii: np.ndarray, plates: Sequence[Plate], *, cells: float = 5.0e6, cut: Optional[Callable[[np.ndarray, np.ndarray, np.ndarray], Tuple[np.ndarray, np.ndarray]]] = None,
                fillet: float = 2.3, veins: Sequence[Tuple[np.ndarray, np.ndarray]] = (),
                seats: Sequence[Dict[str, Any]] = (), feet: Sequence[Foot] = (), extras: Sequence[Tuple[np.ndarray, float]] = (), exact: bool = False) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """Closed mesh. `cut(x, y, z)` returns two fields, > 0 where material is not allowed: behind the floor or wall, inside a keep-out."""
    from scipy.ndimage import label
    from skimage.measure import marching_cubes

    bars = np.flatnonzero(~lay.deck)
    pts = ([curves[bars].reshape(-1, 3)] if len(bars) else []) + [c for c, _r in extras]
    for ft in feet:                                                                    # a wide foot may reach further than its limb
        edge = np.zeros((len(ft.outline), 3))
        edge[:, ft.across], edge[:, ft.axis] = ft.outline, ft.flat + ft.side * ft.depth
        pts.append(edge)
    rmax = max([float(radii[bars].max()) if len(bars) else 0.0] + [q["rim"] for q in seats] + [1.1 * q.spread for q in feet] + [q for _c, q in extras])
    lo = np.min([p.min(0) for p in pts] + [np.array([p.x[0], p.y[0], p.z - 1.2 * p.thickness]) for p in plates], axis=0)
    hi = np.max([p.max(0) for p in pts] + [np.array([p.x[1], p.y[1], p.z + p.rise]) for p in plates], axis=0)
    ext = hi - lo + 2.0 * rmax
    h = float((np.prod(ext) / cells) ** (1.0 / 3.0))
    thin = min([float(radii[bars].min())] if len(bars) else [1e9])
    thin = min([thin] + [0.5 * p.thickness * p.edge for p in plates])
    if not exact:                                                                     # a quick body: as fine as its thinnest part asks for, within limits; `exact`: the whole budget
        h = max(min(h, 0.62 * thin), float((np.prod(ext) / (3.2 * cells)) ** (1.0 / 3.0)))
    most = 1.5 * cells * (1.0 if exact else 3.2)                                       # the margins count too: around a slender thing they are most of the grid
    while float(np.prod(np.floor((ext + 8.0 * h) / h) + 2.0)) > most:
        h *= 1.04
    pad = rmax + 4.0 * h
    lo, hi = lo - pad, hi + pad
    axes = [np.arange(lo[c], hi[c] + h, h, dtype=np.float32) for c in range(3)]
    f = np.full([len(q) for q in axes], np.float32(4.0 * h + 4.0 * rmax), np.float32)
    limbs, over = f.copy(), f.copy()                                                  # `over`: limbs that stand on a used face and rise from it
    rising = rising_limbs(lay, curves, plates)

    def window(a: np.ndarray, b: np.ndarray) -> Tuple[slice, ...]:
        return tuple(slice(max(0, int((a[c] - lo[c]) / h)), min(len(axes[c]), int((b[c] - lo[c]) / h) + 2)) for c in range(3))

    for p in plates:
        margin = 2.0 * p.thickness + 3.0 * h
        w = window(np.array([p.x[0], p.y[0], p.z - p.thickness]) - margin, np.array([p.x[1], p.y[1], p.z + p.rise]) + margin)
        x, y, z = np.meshgrid(axes[0][w[0]], axes[1][w[1]], axes[2][w[2]], indexing="ij", sparse=True)
        f[w] = np.minimum(f[w], p.distance(x, y, z, 1.5 * h).astype(np.float32))
    root = {q: ft for ft in feet for q in ft.nodes}
    order = []
    for arm in sorted(arms(lay), key=lambda q: -float(max(radii[e].max() for e, _t in q))):                 # thick limbs first
        stood = frozenset().union(*(rising.get(e, ()) for e, _t in arm))
        c, r = flowing(end_to_end(curves, arm), end_to_end(radii, arm), plates, stood, fillet * float(np.median(radii[bars].min(1))))
        for end, node in zip((0, -1), ends_of(lay, arm)):
            if node in root:
                c, r = rooted(c, r, end, root[node].side * np.eye(3)[root[node].axis], root[node].spread)
        order.append((c, r, False, stood))
    order += [(c, np.full(len(c), max(q, 1.3 * h)), False, frozenset(range(len(plates)))) for c, q in extras]            # rails, handles: they may stand on any used face
    for c, r, vein, stood in [(p, q, True, frozenset()) for p, q in veins] + order:              # `stood`: used faces that this limb stands on
        check_cancelled()
        c, r = c.astype(np.float32), r.astype(np.float32)
        k = (3.0 if vein else 0.55) * float(r.min())
        reach = float(r.max()) * 2.2 + 3.0 * float(r.min()) + 2.0 * h
        w = window(c.min(0) - reach, c.max(0) + reach)
        x, y, z = np.meshgrid(axes[0][w[0]], axes[1][w[1]], axes[2][w[2]], indexing="ij")
        g = np.full(x.shape, np.float32(1e9))
        for a, b, ra, rb in zip(c[:-1], c[1:], r[:-1], r[1:]):
            v = b - a
            low = [int(max(0, (min(a[q], b[q]) - reach - axes[q][w[q]][0]) / h)) for q in range(3)]
            top = [int((max(a[q], b[q]) + reach - axes[q][w[q]][0]) / h) + 2 for q in range(3)]
            s = tuple(slice(low[q], top[q]) for q in range(3))
            px, py, pz = x[s] - a[0], y[s] - a[1], z[s] - a[2]
            t = np.clip((px * v[0] + py * v[1] + pz * v[2]) / max(float(v @ v), 1e-12), 0.0, 1.0)
            g[s] = np.minimum(g[s], np.sqrt((px - t * v[0]) ** 2 + (py - t * v[1]) ** 2 + (pz - t * v[2]) ** 2) - (ra + t * (rb - ra)))
        if vein:
            f[w] = _blend(f[w], g, k)
        elif stood:
            for i, p in enumerate(plates):                                            # it may stand on one face, but not poke through the next one
                if i not in stood:
                    roof = z - p.top(x, y)
                    g = np.where((p.rho(x, y) < 1.0) & (roof > -0.8 * p.thickness) & (roof < 3.0 * rmax + p.thickness), np.maximum(g, roof), g).astype(np.float32)
            over[w] = _blend(over[w], g, k)
        else:
            limbs[w] = _blend(limbs[w], g, k)
    f = _blend(f, limbs, fillet * float(np.median(radii[bars].min(1)))) if len(bars) and plates else np.minimum(f, limbs)    # a wide capital under a plate
    x, y, z = np.meshgrid(*axes, indexing="ij", sparse=True)
    for ft in feet:                                                                    # one plate for all screws of a foot; the limbs flow into it
        if ft.depth > 0.0:
            across, along = ft.outside((x, y, z)), np.abs((x, y, z)[ft.axis] - ft.flat) - ft.depth
            f = _blend(f, np.broadcast_to(np.maximum(across, along), f.shape).astype(np.float32), 0.8 * ft.spread + 1.5 * h)
    for p in plates:                                                                   # the used face stays exactly as given
        inside = p.rho(x, y) < 1.0
        roof = z - p.top(x, y)
        near = inside & (roof > -0.8 * p.thickness) & (roof < 3.0 * rmax + p.thickness)
        f = np.where(np.broadcast_to(near, f.shape), np.maximum(f, np.broadcast_to(roof, f.shape).astype(np.float32)), f)
    for ft in feet:                                                                    # a shelf at the wall does not cut the plate that holds it
        if ft.depth > 0.0:
            f = np.minimum(f, np.broadcast_to(np.maximum(ft.outside((x, y, z)), np.abs((x, y, z)[ft.axis] - ft.flat) - ft.depth), f.shape).astype(np.float32))
    if rising or extras:                                                               # joined after the faces were cut flat, with a small fillet
        f = _blend(f, over, 0.5 * float(np.median(radii[bars].min(1))))
    shaved = 0.0
    if cut is not None:
        ground, taken = (np.broadcast_to(q, f.shape).astype(np.float32) for q in cut(x, y, z))
        f = np.maximum(f, ground)
        for ft in feet:                                                              # nothing reaches behind the face
            f = np.maximum(f, np.broadcast_to(np.minimum(np.minimum(ft.side * (ft.flat - (x, y, z)[ft.axis]), 3.0 * ft.spread + 2.0 * h - ft.side * (ft.flat - (x, y, z)[ft.axis])), 2.0 * ft.spread - ft.outside((x, y, z))), f.shape).astype(np.float32))
        if seats:                                                                    # slivers left beside the way of a screwdriver
            from scipy.ndimage import binary_dilation, binary_opening

            solid_, core = f < 0.0, binary_opening(f < 0.0, iterations=2)
            thin_ = solid_ & ~binary_dilation(core, iterations=2)
            for ft in feet:                                                          # the plate around a screw is thin on purpose
                if ft.depth > 0.0:
                    thin_ &= ~np.broadcast_to((ft.outside((x, y, z)) < 1.5 * h) & (np.abs((x, y, z)[ft.axis] - ft.flat) < ft.depth + 1.5 * h), f.shape)
            for q in seats:                                                          # only right beside the way: a slim limb elsewhere is no sliver
                o = [c for c in range(3) if c != q["axis"]]
                gap = np.sqrt(((x, y, z)[o[0]] - q["centre"][o[0]]) ** 2 + ((x, y, z)[o[1]] - q["centre"][o[1]]) ** 2) - q["head"]
                by = np.abs((x, y, z)[q["axis"]] - q["flat"]) < 4.0 * q["head"] + 6.0 * h       # and only near the screw, not in the roof above it
                f = np.where(thin_ & np.broadcast_to((gap < 3.0 * h) & by, f.shape), np.float32(0.5 * h), f)
        solid = float((f < 0.0).sum())
        f = np.maximum(f, taken)
        shaved = 1.0 - float((f < 0.0).sum()) / max(solid, 1.0)
    f = f + np.float32(1e-3 * h)                                                       # no surface exactly on the grid points: it would leave degenerate triangles
    lab, count = label(f < 0.0)
    if count > 1:
        sizes = np.bincount(lab.ravel())[1:]
        from scipy.ndimage import find_objects

        gone = [h * max(q.stop - q.start for q in box) for n, box in enumerate(find_objects(lab)) if n != int(np.argmax(sizes))]
        f = np.where((lab > 0) & (lab != 1 + int(np.argmax(sizes))), np.float32(h), f)
        loose = 100.0 * (1.0 - float(sizes.max()) / float(sizes.sum()))
    else:
        loose, gone = 0.0, []
    f = np.pad(f, 1, constant_values=np.float32(h))
    from scipy.ndimage import gaussian_filter

    for blur in (0.0, 0.3, 0.45, 0.6):                                                # a rare cell where the surface touches itself: the smallest blur opens or closes it
        v, t, _n, _q = marching_cubes(f if blur == 0.0 else gaussian_filter(f, blur), 0.0, spacing=(h, h, h))
        mesh = trimesh.Trimesh(vertices=v + lo - h, faces=t[:, ::-1], process=True)
        if mesh.is_watertight:
            break
    if mesh.body_count > 1:                                                           # the material is one piece already: other surfaces are cavities and stay, crumbs go
        parts = mesh.split(only_watertight=False)
        sign = 1.0 if mesh.volume >= 0.0 else -1.0
        big_ = max(parts, key=lambda q: abs(float(q.volume)))
        kept = [q for q in parts if q is big_ or (float(q.volume) * sign < 0.0 and q.is_watertight)]
        gone += [float(q.extents.max()) for q in parts if not any(q is k for k in kept)]
        mesh = trimesh.util.concatenate(kept)
    faces = np.asarray(mesh.faces)
    corner = np.asarray(mesh.vertices, float) - np.asarray(mesh.vertices, float).mean(0)
    if float(np.einsum("ij,ij->", corner[faces[:, 0]], np.cross(corner[faces[:, 1]], corner[faces[:, 2]]))) < 0.0:             # counted here and not taken from a stored value
        faces = faces[:, ::-1]
    mesh = trimesh.Trimesh(np.asarray(mesh.vertices), faces, process=False)
    return mesh, {"cell_mm": round(h, 3), "cut_away_pct": round(100.0 * max(shaved, 0.0), 2), "loose_pct": round(loose, 3), "removed_mm": sorted((round(float(q), 2) for q in gone), reverse=True), "volume_mm3": float(mesh.volume), "watertight": bool(mesh.is_watertight)}


def plate_thickness(cell: float, kpa: float, allowable: float, e_mpa: float) -> float:
    """Strip between limbs `cell` apart: bending q l^2 / 10, and a deflection of l / 300."""
    q = max(kpa, 0.05) * 1e-3
    by_stress = math.sqrt(0.6 * q / allowable) * cell
    by_sag = (5.0 / 384.0 * 12.0 * q * 300.0 / e_mpa) ** (1.0 / 3.0) * cell
    return max(by_stress, by_sag)


def apart(a: np.ndarray, b: np.ndarray, size: float) -> float:
    """How far the limbs of two forms run from each other: mean distance between their centre lines / size of the thing."""
    from scipy.spatial import cKDTree

    p, q = a.reshape(-1, 3), b.reshape(-1, 3)
    return 0.5 * float(cKDTree(q).query(p)[0].mean() + cKDTree(p).query(q)[0].mean()) / size


def sample_points(curve: np.ndarray, count: int) -> List[Tuple[float, float, float]]:
    idx = np.linspace(0, len(curve) - 1, count).round().astype(int)
    return [tuple(round(float(v), 3) for v in curve[i]) for i in idx]

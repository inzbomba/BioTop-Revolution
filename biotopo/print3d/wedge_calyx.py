"""The Calyx and the Smooth joint that click: a wedge of 4 degrees inside, three sepals outside.

Inside the branch three petals of each part interlock. The flanks of the petals fall everywhere at the same slope, 4 degrees from the way
the parts go together, so all of them seat at the same moment and jam: pushed in by hand the pair clicks and holds dry. Outside, the upper
part holds the lower one with three sepals, like a calyx holds a bud, and hides the free room under the tips of the petals. In the Calyx the
sepals lie on the branch, which gets thicker there. In the Smooth joint they lie in a shallow recess of the lower part, level with the skin.

The rule behind it: the force has to pass through a large face and many layers of the print. Springy teeth of a snap stood on one layer each and broke off
along it (print of 2026-12-31); no such teeth here.

What is known from prints (Creality K1, PLA, solid, one pair of each kind, 2026-12-30 and 31): pairs of 14 and 22 mm clicked and could not be
pulled apart straight by hand; the thick one came off when bent sideways. A smooth pair (26 mm outside, 20% infill, 4 walls) clicked twice and
held against pliers until it was bent to and fro. Four pairs cut by this very code (19 to 27 mm, both kinds, 20% infill, 4 walls, 2026-12-31) clicked
twice: after the first click they still came apart, after the second one not in the hands. No force has been measured. What is only calculated: under pressure
along the branch the wedge carries the load by itself and drives the petals apart, so `PRESS_MPA` limits where this joint is used.

The parts are kept in the place they take **after pushing in**: the flanks almost touch (`SEAT` mm), the tips have `RESERVE` mm of free way.
A printer that leaves more room lets the pair go that much deeper: 0.07 mm of room on the flanks is 1 mm along the branch.
The added sepals belong to the body before it is cut (`added`), so both parts still come from one body by taking away. All lengths in mm.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

import manifold3d as mf
import numpy as np
from biotopo.engine.cancel import check_cancelled

from biotopo.print3d import grown_seams as gs

ANGLE = 4.0                  # degrees between a flank and the way in; 8 held a little, 12 hardly (print of 2026-12-25)
SEAT = 0.03                  # gap left on the flanks of the seated pair, so that the solids do not overlap
RESERVE = 1.5                # free way from the seat to the floor: the wedge still closes when the printer leaves 0.10 mm more room
RESERVE_SMOOTH = 1.35        # the same in the smooth joint, as printed; this is also the widest its line on the skin can stay open
THICK_SMOOTH = 1.35          # of its sepals
SMALLEST, LARGEST = 13.8, 32.0      # diameter of the branch; printed: 14 and 22
ROUNDEST = 1.35              # longest side of the section against the shortest
PRESS_MPA = 0.25             # mean pressure in the branch up to which the wedge is used: at 500 N on a 22 mm branch the weakest point was at 0.44 of what PLA carries, so 110 N leave a factor of two
SLEEVE = 0.30                # between a sepal and the skin it slides on
WIDTHS = np.radians((62.0, 60.0, 54.0, 64.0, 64.0, 56.0))      # upper petal, lower petal, ...: unequal, so the pair goes together in one position only
HEIGHTS = np.array((1.09, 0.95, 0.90, 1.06, 1.0, 0.89))
TWIST, CORE = 0.45, (0.10, 0.62)
INSET = SLEEVE + THICK_SMOOTH  # how much narrower the core of a smooth joint is than the branch, all round
CLICKS = ("grown_calyx", "grown_smooth")


def press_limit_n(area_mm2: float) -> float:
    """Pressure along the branch, in newtons, up to which the wedge has a factor of two in the calculation."""
    return PRESS_MPA * float(area_mm2)


def _soft_corner(a: np.ndarray, b: np.ndarray, r: float) -> np.ndarray:
    """Common part of two fields with an edge rounded by `r`."""
    return np.where((a < r) & (b < r), r - np.hypot(r - a, r - b), np.minimum(a, b))


class WedgeCalyx:
    """Same duties as the other seams (`sec`, `name`, `span`, `motion`, `field`), and two walls of its own instead of one gap (`walls`)."""

    name, n = "wedge", 3

    def __init__(self, sec: gs.Section, phase: float = 0.4, room: float = 0.0, smooth: bool = False) -> None:
        """`room`: mm of extra room on the flanks asked for by the user, beyond the usual. `smooth`: `sec` is the core inside the branch and the sepals lie level with the skin."""
        from scipy.spatial import cKDTree

        self.sec, self.phase, self.smooth = sec, float(phase), bool(smooth)
        self.reserve = RESERVE_SMOOTH if smooth else RESERVE
        t = float(np.clip((sec.d - 14.5) / 7.1, 0.0, 1.6))                # between the two printed sizes in a straight line, a little beyond
        self.high = 6.4 + 0.8 * t                                         # half height of a petal
        self.thick, self.edge = 1.20 + 0.15 * t, 1.10 + 0.05 * t          # of a sepal; at its edge
        self.over, self.under, self.full = 3.8 + 0.2 * t, 3.6 + 0.3 * t, 1.8 + 0.1 * t      # how far sepals reach beyond the floors and tips; how full they are
        self.al = math.radians(ANGLE)
        self.shift = (SEAT + max(0.0, float(room))) / math.sin(self.al)
        self.most = self.shift + self.reserve
        self.r = 0.5 * sec.d
        self.start = self.phase + np.concatenate([[0.0], np.cumsum(WIDTHS)[:-1]]) - 0.5 * WIDTHS[0]
        r = np.linspace(0.0, 1.9 * self.r, 4000)
        self._tree = cKDTree(np.vstack([np.column_stack([r * np.cos(b + self._turn(r)), r * np.sin(b + self._turn(r))]) for b in self.start]))
        self._rt = np.linspace(0.0, 1.8 * self.r, 200)
        self._half = []
        for k in range(6):
            f = self.start[k] + 0.5 * WIDTHS[k] + self._turn(self._rt)
            self._half.append(self._tree.query(np.column_stack([self._rt * np.cos(f), self._rt * np.sin(f)]))[0])
        self.tips = np.array([float(self._petal(k, np.array([self.r]))[1][0]) for k in range(6)])
        self.middles = self.start + 0.5 * WIDTHS + self._turn(np.array([self.r]))[0]
        a = np.linspace(0.0, 2.0 * math.pi, 361)
        low = float(self.wave(a)[0].min())
        top = float(self.tips.max()) + 0.5 * self.most
        self.fade = (top + 0.5, top + 0.5 + sec.d)                       # the sepals flow into the branch between these heights: over one diameter, or the eye sees a collar
        self.span = (low - self.most - 1.5, top + 2.0)
        self.reach = (self.span[0] - 0.55 * sec.d, self.fade[1] + 1.0)      # stretch of the branch that changes its skin
        c = np.array([*sec.centre, 0.0])
        self.motion = gs.Motion("straight", np.array([0.0, 0.0, 1.0]), c, travel=self.span[1] - low + 2.0, seat=tuple(c), reach=0.6 * sec.d)

    # -- shape of the petals
    def _turn(self, r: np.ndarray) -> np.ndarray:
        return TWIST * (np.minimum(r, 1.35 * self.r) / self.r) ** 1.5

    def _petal(self, k: int, r: np.ndarray) -> Tuple[np.ndarray, ...]:
        """Half width, height, radius of the round tip, and where the straight flank ends (across and along), at the distance `r` from the axis."""
        s, c = math.sin(self.al), math.cos(self.al)
        wide = np.maximum(np.interp(r, self._rt, self._half[k]), 1e-6)
        a = self.high * HEIGHTS[k] * gs.smooth(r / self.r, *CORE)
        lim = wide * (c - 0.35 * (1.0 - s)) / s + 1e-9
        tall = a / (1.0 + (a / lim) ** 4) ** 0.25
        straight = tall * c >= wide * (1.0 - s)
        rho = np.where(straight, (wide * c - tall * s) / (1.0 - s), (wide * wide + tall * tall) / (2.0 * np.maximum(tall, 1e-6)))
        end = np.where(straight, np.clip(wide - rho * c, 0.0, None), 0.0)
        return wide, tall, rho, end, end / math.tan(self.al)

    def _plan(self, x: np.ndarray, y: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(height of the middle surface, free way along the axis, is it a flank), over the plan."""
        a, b = np.broadcast_arrays(np.asarray(x, dtype=np.float64) - self.sec.centre[0], np.asarray(y, dtype=np.float64) - self.sec.centre[1])
        r = np.hypot(a, b)
        f = (np.arctan2(b, a) - self._turn(r) - self.start[0]) % (2.0 * math.pi)
        which = np.clip(np.searchsorted(np.cumsum(WIDTHS), f, side="right"), 0, 5)
        off = self._tree.query(np.column_stack([a.ravel(), b.ravel()]), workers=2)[0].reshape(a.shape)
        h, free = np.zeros(a.shape), np.ones(a.shape)
        for k in range(6):
            i = which == k
            if not i.any():
                continue
            wide, tall, rho, end, zt = self._petal(k, r[i])
            d = off[i]
            t = wide - d
            up = np.where(d <= end, d / math.tan(self.al), tall - t * t / (rho + np.sqrt(np.clip(rho * rho - t * t, 0.0, None))))
            h[i] = up * (-1.0 if k % 2 == 0 else 1.0)
            free[i] = 1.0 - (1.0 - gs.smooth(up / np.maximum(zt, 0.3), 0.80, 1.25)) * gs.smooth(r[i] / self.r, 0.15, 0.35) * gs.smooth(zt, 0.3, 1.0)
        return h, self.shift + self.reserve * free, free < 0.02

    def field(self, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        return z - self._plan(x, y)[0]

    def wave(self, angle: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Lower edge of the sepals over the angle round the branch, and its slope per radian. The tips lean a little, each its own way."""
        t = self.middles + 0.06 * np.array([-0.9, 0.3, 0.5, 0.8, -1.2, -0.6])
        z = np.array([-self.tips[k] - self.over if k % 2 == 0 else self.tips[k] - self.under for k in range(6)]) - 0.5 * self.most + self.shift
        knots, ends = np.concatenate([t - t[0], [2.0 * math.pi]]), np.append(z, z[0])

        def at(f: np.ndarray) -> np.ndarray:
            u = (np.asarray(f) - t[0]) % (2.0 * math.pi)
            k = np.clip(np.searchsorted(knots, u, side="right") - 1, 0, 5)
            v = (u - knots[k]) / (knots[k + 1] - knots[k])
            down = k % 2 == 0
            v = np.where(down, v, 1.0 - v)
            a, b = np.where(down, ends[k], ends[k + 1]), np.where(down, ends[k + 1], ends[k])
            return a + (b - a) * ((1.0 - np.cos(math.pi * v)) / 2.0) ** self.full
        return at(angle), (at(np.asarray(angle) + 0.01) - at(np.asarray(angle) - 0.01)) / 0.02

    def _edge(self, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        """Distance above the edge of the sepals."""
        a, b = np.broadcast_arrays(x - self.sec.centre[0], y - self.sec.centre[1])
        w, slope = self.wave(np.arctan2(b, a))
        return (z - w) / np.sqrt(1.0 + (slope / np.maximum(np.hypot(a, b), 0.6 * self.r)) ** 2)

    # -- what `grown_seams.tools` asks for
    def walls(self, x: np.ndarray, y: np.ndarray, z: np.ndarray, h: float) -> Tuple[np.ndarray, np.ndarray]:
        """Fields of the regions of the upper and of the lower part (> 0 inside). The upper one also keeps the sepals, everything beyond the skin the lower part slides along."""
        mid, free, flank = (q[..., None] if q.ndim == 2 else q for q in self._plan(x, y))
        under = self.sec.depth(x, y)                                     # under the straight skin of the joint; negative outside
        edge = self._edge(x, y, z)
        up, low = z - mid - 0.5 * free, mid - 0.5 * free - z
        s = math.sin(self.al)
        up, low = (np.where(flank, q * s, gs._square_on(np.broadcast_to(q, np.broadcast_shapes(q.shape, z.shape)).astype(np.float32), h)) for q in (up, low))
        if self.smooth:                                                  # the lower part comes back to the skin below the sepals and meets their edge when the pair is all the way in
            up = np.maximum(up, _soft_corner(np.broadcast_to(-SLEEVE - under, edge.shape), edge, 0.3))
            low = np.minimum(low, np.maximum(under, self._edge(x, y, z + self.most) * -1.0))
        else:
            up = np.maximum(up, np.minimum(-SLEEVE - under, edge + 0.3))
            low = np.minimum(low, np.maximum(under - 0.02, -edge - 0.2))
        return up.astype(np.float32), low.astype(np.float32)


def _skin_near(man: mf.Manifold, seam: WedgeCalyx, h: float) -> Tuple[Any, np.ndarray]:
    """(grid, distance under the skin of the branch on it) round the joint."""
    from scipy.ndimage import gaussian_filter
    from scipy.spatial import cKDTree

    sec, (z0, z1) = seam.sec, seam.reach
    pad = 4.0
    lo, hi = np.array([*(sec.outline.min(0) - pad), z0 - 1.0]), np.array([*(sec.outline.max(0) + pad), z1 + 1.0])
    _whole, branch = gs._branch_in(man, lo - 1.5, hi + 1.5, sec)
    c, n = gs._skin(branch, lo - 1.4, hi + 1.4, 0.5)
    ax = gs._axes(lo, hi, h)
    grid = np.meshgrid(*ax, indexing="ij")
    p = np.column_stack([q.ravel() for q in grid])
    r, i = cKDTree(c).query(p, k=4, workers=2)
    side = np.einsum("ijk,ijk->ij", p[:, None] - c[i], n[i])
    w = 1.0 / (r + 0.05)
    s = (side * w).sum(1) / w.sum(1)
    away = np.where(r[:, 0] < 3.0, s, np.sign(s) * np.maximum(np.abs(s), 0.9 * r[:, 0])).reshape(grid[0].shape)
    return ax, -gaussian_filter(away, 0.5 / h).astype(np.float32)


def _prism(under: np.ndarray, ax: Any, h: float, level: float) -> gs.Section:
    """Section of the straight core from the picture `under` of the plan."""
    from skimage.measure import find_contours

    ring = find_contours(np.pad(under, 1, constant_values=-5.0), level)
    if not ring:
        raise gs.CannotGrow("no section")
    ring = max(ring, key=len) - 1.0
    cs = mf.CrossSection([np.column_stack([ax[0][0] + ring[:, 0] * h, ax[1][0] + ring[:, 1] * h])], mf.FillRule.EvenOdd).simplify(0.01)
    return gs.Section(cs)


def build(man: mf.Manifold, sec: gs.Section, room: float = 0.0, phase: float = 0.4, h: float = 0.3, smooth: bool = False) -> Tuple[WedgeCalyx, Optional[mf.Manifold]]:
    """The seam on this branch and what it adds to the skin (a straight stretch and the sepals), in the frame of the seam. Sepals slide straight, so along their
    way the core has one section: of a Calyx the largest of the stretch, of a smooth joint the smallest, less the sepals; a smooth joint adds nothing."""
    from scipy.ndimage import map_coordinates

    check_cancelled()
    rough = WedgeCalyx(sec, phase, room, smooth)
    coarse = 0.5
    ax, under = _skin_near(man, rough, coarse)
    z = ax[2]
    a, b = rough.span[0] - 0.5, float(rough.tips.max()) + 0.5
    inside = (z >= a) & (z <= b)
    if smooth:
        core = _prism(under[:, :, inside].min(2), ax, coarse, INSET)
        if core.d < SMALLEST - 0.2 or core.area < 0.80 * _prism(under[:, :, int(np.argmin(np.abs(z)))], ax, coarse, INSET).area:
            raise gs.CannotGrow("bent")
        core.inside = INSET
        return WedgeCalyx(core, phase, room, True), None
    straight = _prism(under[:, :, inside].max(2), ax, coarse, 0.0)
    if straight.area > 1.30 * sec.area:
        raise gs.CannotGrow("bent")                                      # a bent branch would need a lump round the joint
    seam = WedgeCalyx(straight, phase, room)
    # The skin with the straight stretch and the sepals, on a finer grid.
    lo, hi = np.array([q[0] + 0.6 for q in ax]), np.array([q[-1] - 0.6 for q in ax])
    lo[2], hi[2] = max(lo[2], seam.reach[0]), min(hi[2], seam.reach[1])
    h = max(h, (float(np.prod(hi - lo)) / 4.0e6) ** (1.0 / 3.0))
    fine = gs._axes(lo, hi, h)
    x, y, zz = gs._net(fine)
    at = np.meshgrid(*[(q - p[0]) / coarse for q, p in zip(fine, ax)], indexing="ij")
    skin = map_coordinates(under, at, order=3, mode="nearest").astype(np.float32)
    core = straight.depth(x, y)
    keep = gs.smooth(zz, seam.reach[0] + 1.5, seam.span[0]) * (1.0 - gs.smooth(zz, b, seam.reach[1] - 1.5))      # 1 along the joint, 0 at both ends
    body = skin + keep * (np.maximum(core, skin) - skin)
    edge = seam._edge(x, y, zz)
    rib = sum(np.exp(5.0 * (np.cos(np.arctan2(y - straight.centre[1], x - straight.centre[0]) - seam.middles[k] - 0.1) - 1.0)) * v for k, v in ((0, 1.0), (2, 0.75), (4, 0.9)))
    thick = seam.edge + (seam.thick - seam.edge) * gs.smooth(edge, 0.0, 4.5) + 0.25 * seam.thick * rib * gs.smooth(edge, 1.0, 7.0)
    gone = 1.0 - gs.smooth(zz, seam.fade[0], seam.fade[1])
    sepals = _soft_corner(body + (SLEEVE + thick) * gone - 0.08 * (1.0 - gone), edge, 0.5)      # on `body`, which fades too: on the bare core they ended in a ledge where the grid ends (print of 2027-01-01)
    more = gs._solid(np.maximum(body - 0.03 * (1.0 - keep), sepals), fine, h)
    more = more.trim_by_plane([0.0, 0.0, 1.0], float(lo[2]) + 0.4).trim_by_plane([0.0, 0.0, -1.0], -float(hi[2]) + 0.4)
    comps = more.decompose()
    if not comps:
        raise gs.CannotGrow("no sepals")
    return seam, max(comps, key=lambda q: float(q.volume())).simplify(0.004)

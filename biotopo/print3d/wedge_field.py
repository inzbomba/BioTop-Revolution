"""The joint that clicks, for a section of any shape: an oval branch, a long wall, the spread foot of a leg, a letter C.

The rules are those of `wedge_calyx`, which stays in charge of round branches: flanks 4 degrees from the way in, all seating at the same moment, free room
under the tips, sepals of the upper part over the seam. What is new is the plan. A field g(x, y) divides the section: where g > 0 the lower part rises,
where g < 0 the upper one comes down. From every border the flank climbs at the same angle, and the top of a petal is domed like a stretched skin (Poisson's
equation on the petal), so wide petals grow tall and narrow ones stay low, and nothing ends in a flat cut or a sharp corner.

The field comes from the section itself (`_layout`): along a long section petals stand on both sides of its middle line by turns, as in the seam of a skull;
in a compact one they run out from the middle and fork towards the skin, as roots do. Widths are uneven on purpose: the pair goes together in one
position only, which `stands_off` measures on the plan.

Calculated and checked as solids; not yet printed (2027-01-01). Engine of the flanks, domes and sepals: `laczenia-duze/kod/szew.py`. All lengths in mm.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np

from biotopo.engine.cancel import check_cancelled
from biotopo.print3d import grown_seams as gs
from biotopo.print3d import wedge_calyx as wc

AL = math.radians(wc.ANGLE)
SIN, TAN = math.sin(AL), math.tan(AL)
THIN = 9.0                   # thinnest section; the smooth joint needs its inset more
COMPACT = 1.75               # area against the largest circle inside: above it the section is long
MORE = 5.0                   # mm beside the section that a wall may take within the joint, on top of what a branch may
# Proportions of the round calyx, the only ones known from prints. Nothing here is fitted to a section: widths, heights and bows follow from them and from the size of the place.
PETAL = (7.3, 14.1)          # width of a petal at the skin: of the smallest round branch printed (14 mm) and of the largest (27 mm)
PETAL_SHARE = 0.52           # the same against the thickness of the branch
TALL = 0.62                  # height of a petal against its width: 8.4 mm at 27 mm
SPIRAL = 0.45                # how far a border bends on its way from the middle to the skin, in radians: a wall that bends nowhere is flat
TRIES = 4                    # layouts kept, best first: the next one is taken when the finished joint of the one before measured badly
DENSE = (1.0, 0.84, 1.2, 0.7, 0.58)      # petals narrower or wider than that: the program tries them and measures
LIFT = (1.0, 1.4)            # the same for taller petals
NARROW = 0.30                # no petal and no pit ends narrower than a circle of this share of the smallest petal printed
COVER, BESIDE = 3.3, 2.6     # mm: how far a sepal reaches beyond the seam along the branch, and to its sides; so much of it stands free, no more
LIKE_ROUND = 0.62            # flanks against the plain cut in the pair of 27 mm, which goes in by hand and holds
LEAST_OFF = 5.0              # in any other position the pair has to stand off by this much
LEAST_FLANK = 0.28           # flanks against the plain cut: with less there is nothing to jam
MOST_FLANK = 0.85            # with more the push that seats the pair would split the socket. Round pairs of 21 and 27 mm, pushed in by hand and whole afterwards, have 0.6 to 0.85
SOFT = 1.0                   # mm over which borders and tops are smoothed; grown when the measure asks for it
ROUND = 0.80                 # radius of the edge of a petal at the skin of the lower part, against half its width: a bud, not a loaf cut off
GRID, TALL_GRID = 0.2, 0.4   # across the joint a coarser grid would eat the steep flanks
CELLS = 2.2e7
CHOOSE = 1.5e5               # cells of the plan on which layouts of petals are compared; the chosen one is drawn on a finer plan
WIDTHS = np.array([1.0, 1.07, 0.77, 1.33, 0.87, 1.17, 0.79, 1.35, 0.90, 1.13, 0.82, 1.24])      # of neighbouring petals, in a row that never repeats itself the other way round
HEIGHTS = np.array([0.95, 0.80, 1.12, 0.88, 1.10, 0.82, 1.08, 0.86, 1.0, 0.92, 1.06])


def _soft(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    h = np.clip(k - np.abs(a - b), 0.0, None) / k
    return np.minimum(a, b) - h * h * k / 4.0


class _Skin:
    """The outline as a closed curve: depth under it, and the place along it that is nearest."""

    def __init__(self, sec: gs.Section) -> None:
        from scipy.ndimage import gaussian_filter1d
        from scipy.spatial import cKDTree

        outline = sec.outline
        x, y = outline.T
        if float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) < 0.0:
            outline = outline[::-1]
        ring = np.vstack([outline, outline[:1]])
        way = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(ring, axis=0), axis=1))]
        self.length = float(way[-1])
        self.s = np.linspace(0.0, self.length, max(200, int(self.length / 0.05)), endpoint=False)
        self.p = np.column_stack([np.interp(self.s, way, ring[:, k]) for k in (0, 1)])
        self.area = 0.5 * float(np.dot(self.p[:, 0], np.roll(self.p[:, 1], -1)) - np.dot(self.p[:, 1], np.roll(self.p[:, 0], -1)))
        side = np.column_stack([gaussian_filter1d(np.roll(self.p[:, k], -1) - np.roll(self.p[:, k], 1), 2.0, mode="wrap") for k in (0, 1)])
        self._left = np.column_stack([-side[:, 1], side[:, 0]])          # into the section
        self._tree, self._rough = cKDTree(self.p), sec.depth

    def __call__(self, x: np.ndarray, y: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        q = np.column_stack([x.ravel(), y.ravel()])
        d, i = self._tree.query(q, workers=2)
        inside = np.where(d < 0.7, np.einsum("ij,ij->i", q - self.p[i], self._left[i]), self._rough(q[:, 0], q[:, 1])) > 0.0
        return np.where(inside, d, -d).reshape(x.shape), self.s[i].reshape(x.shape)


# --------------------------------------------------------------------------------------
# Where the petals stand
# --------------------------------------------------------------------------------------

def middle_lines(sec: gs.Section) -> List[Dict[str, Any]]:
    """The ways through the middle of a section, the longest first, then the side arms: [{"line", "d", "joined"}]. Petals of a long section are set along them. `joined`: the line starts on another one."""
    from scipy.ndimage import gaussian_filter1d
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    from skimage.morphology import skeletonize

    step = max(0.5, sec.long / 400.0)
    lo, hi = sec.outline.min(0) - 2.0, sec.outline.max(0) + 2.0
    x, y = np.meshgrid(*[np.arange(a, b, step) for a, b in zip(lo, hi)], indexing="ij")
    bone = skeletonize(sec.depth(x, y) > 0.0)
    at = np.argwhere(bone)
    straight = [{"line": np.array([sec.centre - 0.4 * sec.long * sec.along, sec.centre + 0.4 * sec.long * sec.along]), "d": sec.d, "joined": False}]
    if len(at) < 6:
        return straight
    index = -np.ones(bone.shape, dtype=int)
    index[tuple(at.T)] = np.arange(len(at))
    rows, cols, far = [], [], []
    for dx, dy in ((0, 1), (1, 0), (1, 1), (1, -1)):
        q = at + [dx, dy]
        ok = np.all(q >= 0, 1) & np.all(q < bone.shape, 1)
        j = np.where(ok, index[tuple(np.clip(q, 0, np.array(bone.shape) - 1).T)], -1)
        k = j >= 0
        rows.append(np.flatnonzero(k))
        cols.append(j[k])
        far.append(np.full(int(k.sum()), math.hypot(dx, dy)))
    g = coo_matrix((np.concatenate(far), (np.concatenate(rows), np.concatenate(cols))), shape=(len(at),) * 2).tocsr()
    depth = sec.depth(x[bone], y[bone])
    finite = lambda q: np.where(np.isfinite(q), q, -1.0)      # noqa: E731
    out: List[Dict[str, Any]] = []
    used = np.array([int(np.argmax(finite(dijkstra(g, directed=False, indices=0))))])
    for _arm in range(6):
        dist, back, _from = dijkstra(g, directed=False, indices=used, return_predecessors=True, min_only=True)
        b = int(np.argmax(finite(dist)))
        way = [b]
        while back[way[-1]] >= 0:
            way.append(int(back[way[-1]]))
        way = way[::-1]
        if out and float(dist[b]) * step < 1.15 * float(depth[way[0]]) + 0.35 * sec.d:      # the spur that every corner has
            break
        line, deep = lo + at[way] * step, depth[way]
        whole = float(np.median(deep[len(deep) // 5:] if out else deep))
        keep = np.flatnonzero(deep > 0.55 * whole)                       # towards a corner the skeleton runs off to the side
        line = line[: keep[-1] + 1] if out else line[keep[0]: keep[-1] + 1]
        soft = 0.35 * sec.d / step
        ends = line[0].copy()
        line = np.column_stack([gaussian_filter1d(line[:, k], soft, mode="nearest") for k in (0, 1)])
        if out:
            line = line[int(np.argmin(np.linalg.norm(line - ends, axis=1))):]
        if len(line) > 3:
            out.append({"line": line, "d": 2.0 * whole, "joined": bool(out)})
        used = np.unique(np.r_[used, way]) if out else np.array(way)
    return out or straight


def _along(line: np.ndarray, x: np.ndarray, y: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(way along the middle line, distance to its left, how far beyond its first point the place lies); beyond its ends the line goes on straight."""
    from scipy.spatial import cKDTree

    n = max(3, len(line) // 12)
    ends = []
    for p, q in ((line[0], line[min(n, len(line) - 1)]), (line[-1], line[-1 - min(n, len(line) - 1)])):
        u = (p - q) / max(float(np.linalg.norm(p - q)), 1e-9)
        ends.append(p + u * np.arange(0.5, 80.0, 0.5)[:, None])
    full = np.vstack([ends[0][::-1], line, ends[1]])
    way = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(full, axis=0), axis=1))]
    t = np.arange(0.0, way[-1], 0.1)
    p = np.column_stack([np.interp(t, way, full[:, k]) for k in (0, 1)])
    side = np.gradient(p, 0.1, axis=0)
    side /= np.maximum(np.linalg.norm(side, axis=1, keepdims=True), 1e-9)
    away, i = cKDTree(p).query(np.column_stack([x.ravel(), y.ravel()]), workers=2)
    off = np.column_stack([x.ravel(), y.ravel()]) - p[i]
    v = side[i, 0] * off[:, 1] - side[i, 1] * off[:, 0]
    start = float(way[len(ends[0])])
    return (t[i] - start).reshape(x.shape), v.reshape(x.shape), away.reshape(x.shape)


def petal_width(d: float) -> float:
    """Of a petal at the skin of a section `d` thick."""
    return float(np.clip(PETAL_SHARE * d, *PETAL))


def tallest(d: float) -> float:
    """Height of the petals in a section `d` thick, before some of them come out taller and others lower. A long seam may have them up to half as tall again as the round one: there is room along the branch."""
    return 1.5 * TALL * petal_width(d) + 2.0


def _layout(sec: gs.Section, turn: int = 0, dense: float = 1.0, pull: Optional[float] = None, lift: float = 1.0) -> Dict[str, Any]:
    """{"g", "tall", "petals", "kind"}: the field whose zero lines are the borders of the petals and how tall they may grow. `turn`: another row of widths, when the first one fits in two positions.
    `dense`: petals narrower (above 1) or wider. `pull`: the side on which the force tears the branch open; petals grow taller there, like grain along a strain."""
    d = sec.d
    wide, top = max(PETAL[0], petal_width(d) / dense), lift * tallest(d)
    c = sec.centre
    far = max(0.5 * sec.long, 1.0)

    def strain(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        return 1.0 if pull is None else 1.0 + 0.16 * np.clip(((x - c[0]) * math.cos(pull) + (y - c[1]) * math.sin(pull)) / far, -1.0, 1.0)

    if sec.area < COMPACT * math.pi * d * d / 4.0:                       # from the middle outwards, forking where a petal has grown too wide
        r0 = math.sqrt(sec.area / math.pi)
        rings = [(0.0, 3)]
        while r0 > (edge := 1.45 * wide * rings[-1][1] / math.pi) + 0.25 * wide:
            rings.append((edge, 2 * rings[-1][1] + 1))

        def g(x: np.ndarray, y: np.ndarray) -> np.ndarray:
            a, b = x - c[0], y - c[1]
            r = np.hypot(a, b)
            f = np.arctan2(b, a) + SPIRAL * (np.minimum(r, 4.0 * wide) / r0) ** 1.5 + 0.7 * turn
            out = np.sin(3.0 * f + 0.5 + 0.42 * np.sin(f + turn))
            for edge, n in rings[1:]:
                w = gs.smooth(r, edge - 0.45 * wide, edge + 0.35 * wide)
                out = (1.0 - w) * out + w * np.sin(n * f + 1.2 + 0.6 * np.sin(f + 0.4 + turn) + 0.45 * np.sin(2.0 * f + 0.4))
            return out + 0.03 + 1.5 * np.exp(-(r / (0.4 * wide)) ** 2)

        def tall(x: np.ndarray, y: np.ndarray) -> np.ndarray:
            a, b = x - c[0], y - c[1]
            r, f = np.hypot(a, b), np.arctan2(b, a)
            return top * (0.74 + 0.26 * gs.smooth(r, 0.3 * wide, 0.86 * r0)) * (1.0 + gs.smooth(r, 0.2 * wide, 1.4 * wide) * (0.13 * np.sin(2.0 * f + 1.0) + 0.06 * np.sin(5.0 * f))) * strain(x, y)
        return {"g": g, "tall": tall, "kind": "compact", "petals": 2 * rings[-1][1]}
    arms = [_row(q["line"], q["d"], q["joined"], top, turn + 3 * k, k, dense) for k, q in enumerate(middle_lines(sec))]

    def mixed(which: str) -> Callable[[np.ndarray, np.ndarray], np.ndarray]:
        def value(x: np.ndarray, y: np.ndarray) -> np.ndarray:
            if len(arms) == 1:
                return arms[0][which](*arms[0]["along"](x, y)[:2])
            places = [a["along"](x, y) for a in arms]
            beyond = [q[2] + (np.maximum(-q[0], 0.0) if a["joined"] else 0.0) for a, q in zip(arms, places)]      # an arm begins where it leaves the other one
            least = np.minimum.reduce(beyond)
            share = [np.exp(-(q - least) / 2.5) for q in beyond]
            return sum(w * a[which](*q[:2]) for w, a, q in zip(share, arms, places)) / sum(share)
        return value
    high = mixed("tall")
    return {"g": mixed("g"), "tall": lambda x, y: high(x, y) * strain(x, y), "kind": "long", "petals": sum(a["petals"] for a in arms)}


def _row(line: np.ndarray, d: float, joined: bool, top: float, turn: int, number: int, dense: float = 1.0) -> Dict[str, Any]:
    """Petals along one middle line: a single winding border that swings from skin to skin, so that they come from both sides by turns and no two borders ever cross."""
    from scipy.interpolate import PchipInterpolator

    length = float(np.linalg.norm(np.diff(line, axis=0), axis=1).sum())
    pitch = max(PETAL[0], petal_width(d) / dense)                         # never narrower than the narrowest one printed
    start = 0.0 if joined else -0.45 * d
    total = length + 0.45 * d - start
    n = max(3, int(round(total / pitch)))
    wide = np.roll(np.tile(WIDTHS, n // len(WIDTHS) + 2), -3 * turn)[:n]
    borders = start + np.r_[0.0, np.cumsum(wide)] / wide.sum() * total
    inner = borders[1:-1]
    first, last = inner[0] - 1.7 * pitch - 6.0, inner[-1] + 1.7 * pitch + 6.0      # beyond them nothing changes: one petal closes each end
    count = len(inner)
    nodes = np.arange(count) + (number % 2)
    step = PchipInterpolator(np.r_[first, inner, last], np.r_[nodes[0] - 0.5, nodes, nodes[-1] + 0.5])
    lean = np.random.default_rng(11 + turn).uniform(-0.22, 0.22, count)
    high = np.roll(np.tile(HEIGHTS, count // len(HEIGHTS) + 2), -2 * turn)[:count]
    over = PchipInterpolator(np.r_[first, inner, last], np.r_[high[0], high, high[-1]])
    swing = 0.5 * d + 0.5 * pitch                                         # past both skins, so that no petal ends inside
    bow = SPIRAL * 0.5 * d                                          # all borders bend one way, like the veins of a leaf; the same turn as in the round calyx, spread from skin to skin

    def g(u: np.ndarray, v: np.ndarray) -> np.ndarray:
        q = step(np.clip(u - np.interp(u, inner, lean) * v + bow * np.minimum((2.0 * v / d) ** 2, 1.7), first, last))
        wave = np.tanh(1.5 * np.sin(math.pi * q)) / math.tanh(1.5) * (1.0 + 0.10 * np.sin(u / 11.0 + turn))      # fingers with round ends rather than spikes
        return (swing * wave - v + 0.07 * d * np.sin(u / 17.0 + 0.5)) / swing

    def tall(u: np.ndarray, v: np.ndarray) -> np.ndarray:
        return top * over(np.clip(u + 0.3 * v, first, last))
    return {"g": g, "tall": tall, "along": lambda x, y: _along(line, x, y), "joined": joined, "petals": 2 * n}


def stands_off(mid: np.ndarray, under: np.ndarray, step: float) -> Dict[int, float]:
    """{turn in degrees: how far the upper part would stand off} for every turn in which its outline would still pass for the right one."""
    from scipy.ndimage import rotate

    size = int(math.ceil(math.hypot(*mid.shape))) + 4
    place = [(size - n) // 2 for n in mid.shape]
    img, skin = np.zeros((size, size)), np.full((size, size), -99.0)
    where = tuple(slice(a, a + n) for a, n in zip(place, mid.shape))
    img[where], skin[where] = mid, under
    at = np.argwhere(skin > 0.0)
    shift = (0.5 * (size - 1) - 0.5 * (at.min(0) + at.max(0))).round().astype(int)
    img, skin = (np.roll(q, tuple(shift), (0, 1)) for q in (img, skin))
    inside = skin > 0.0
    out: Dict[int, float] = {}
    for deg in range(10, 360, 10):
        other = rotate(skin, deg, reshape=False, order=1, cval=-99.0) > 0.0
        both = inside & other
        if float(both.sum()) < 0.86 * float((inside | other).sum()):
            continue
        out[deg] = float(np.percentile((rotate(img, deg, reshape=False, order=1) - img)[both], 99.5))
    return out


# --------------------------------------------------------------------------------------
# The joint
# --------------------------------------------------------------------------------------

class WedgeField:
    """Same duties as `WedgeCalyx` (`sec`, `name`, `n`, `span`, `motion`, `field`), and two walls of its own, made by `regions`."""

    name = "wedge"

    def __init__(self, sec: gs.Section, room: float = 0.0, smooth: bool = False, scale: float = 1.0, soften: float = 1.0, pull: Optional[float] = None, known: Optional[Tuple[int, float, float]] = None, coarse: bool = False) -> None:
        """`room`, `smooth`: as in `WedgeCalyx`. `scale`: lower petals for a short straight stretch. `soften`: rounder than usual, when the finished joint measured too sharp. `pull`: see `_layout`. `known`: the row and density already chosen for this place."""
        check_cancelled()
        if sec.d < THIN:
            raise gs.CannotGrow("thin")
        self.sec, self.smooth, self.scale, self.soften = sec, bool(smooth), float(scale), SOFT * float(soften)
        self.reserve = wc.RESERVE_SMOOTH if smooth else wc.RESERVE
        self.shift = (wc.SEAT + max(0.0, float(room))) / SIN
        self.most = self.shift + self.reserve
        self.thick, self.edge = (wc.THICK_SMOOTH, wc.THICK_SMOOTH) if smooth else (1.60, 1.25)      # three lines of a 0.4 mm nozzle at the edge
        self.skin = _Skin(sec)
        pad = gs.pad_of(sec) + 3.0
        lo, hi = sec.outline.min(0) - pad, sec.outline.max(0) + pad
        self.h = h = max(GRID if coarse else 0.6 * GRID, math.sqrt(float(np.prod(hi - lo)) / (CHOOSE if coarse else 6.0e5)))      # the one that is cut, on a finer grid
        self.ax = [np.arange(a, b + h, h) for a, b in zip(lo, hi)]
        x, y = np.meshgrid(*self.ax, indexing="ij")
        self.under, self.place = self.skin(x, y)
        # The program tries a few densities of petals, measures each on the plan and keeps the one closest to the round calyx: as much flank, no sharper, no flatter.
        if known is None:
            ranked = []
            for turn in range(6):
                for dense, lift in [(a, b) for b in LIFT for a in DENSE]:
                    if lift > LIFT[0] and sum(q[0] < 0.25 for q in ranked) >= TRIES:      # taller only where there is too little flank otherwise
                        break
                    try:
                        self._fit(_layout(sec, turn, dense, pull, lift), x, y)
                    except gs.CannotGrow:
                        continue
                    off = min(stands_off(self.mid[::3, ::3], self.under[::3, ::3], 3.0 * h).values(), default=99.0)
                    soft, share = self._softness(), self.areas["flanks"] / self.areas["cut"]
                    cost = abs(share - LIKE_ROUND) + 3.0 * soft["sharp"] + 1.5 * soft["flat"] + (0.0 if off >= LEAST_OFF else 1.0 + LEAST_OFF - off) + (1.0 if share < LEAST_FLANK else 0.0)
                    ranked.append((cost, (turn, dense, lift)))
                if sum(q[0] < 0.45 for q in ranked) >= TRIES:
                    break
            if not ranked:
                raise gs.CannotGrow("no petals")
            self.ranked = [q[1] for q in sorted(ranked)[:TRIES]]
            known = self.ranked[0]
        self.chosen = known
        lay = _layout(sec, known[0], known[1], pull, known[2])
        self._fit(lay, x, y)
        off = min(stands_off(self.mid[::3, ::3], self.under[::3, ::3], 3.0 * h).values(), default=99.0)
        if off < 0.6 * LEAST_OFF:
            raise gs.CannotGrow("two positions")
        self.kind, self.n, self.off = lay["kind"], int(lay["petals"]), float(off)
        self._sepals(lay["g"])
        self.areas = self._areas()
        if self.areas["flanks"] < LEAST_FLANK * self.areas["cut"]:
            raise gs.CannotGrow("little flank")
        c = np.array([*sec.centre, 0.0])
        self.motion = gs.Motion("straight", np.array([0.0, 0.0, 1.0]), c, travel=self.top - self.low + self.most + 4.0, seat=tuple(c), reach=0.5 * max(sec.long, sec.d))

    # -- plan
    def _fit(self, lay: Dict[str, Any], x: np.ndarray, y: np.ndarray) -> None:
        """`_plan` with no more flank than can be pushed in without splitting the socket: both the push and what the socket bears grow with an area, the first with the flanks, the second with the section."""
        whole = self.scale
        try:
            for _try in range(6):
                self._plan(lay, x, y)
                self.areas = self._areas()
                flanks = self.areas["flanks"]
                if flanks <= MOST_FLANK * self.sec.area / 100.0:
                    return
                self.scale *= max(0.72, (MOST_FLANK * self.sec.area / 100.0 / flanks) ** 0.6)
        finally:
            self.scale = whole

    def _plan(self, lay: Dict[str, Any], x: np.ndarray, y: np.ndarray) -> None:
        """The middle surface. Across a petal it has the profile of the round calyx: a flank of 4 degrees that runs into an arc without an edge, the arc as round as the petal is wide."""
        from scipy.ndimage import gaussian_filter, gaussian_filter1d
        from scipy.spatial import cKDTree
        from skimage.measure import find_contours

        h = self.h
        g = gaussian_filter(lay["g"](x, y), self.soften / h)
        g = self._square_to_skin(g)
        for _pass in range(3):                                           # corners of the borders are worn down, like a pebble: none with a radius below some 2 mm
            g = gaussian_filter(np.tanh(6.0 * g), 1.1 * self.soften / h)
        g = self._no_narrow(self._square_to_skin(g))
        lines = []
        for q in find_contours(g, 0.0):
            if len(q) < 12:
                continue
            p = np.column_stack([self.ax[k][0] + q[:, k] * h for k in (0, 1)])
            w = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
            t = np.arange(0.0, w[-1], 0.05)
            shut = float(np.linalg.norm(p[0] - p[-1])) < 0.5
            lines.append(np.column_stack([gaussian_filter1d(np.interp(t, w, p[:, k]), 9.0, mode="wrap" if shut else "nearest") for k in (0, 1)]))
        if not lines:
            raise gs.CannotGrow("no petals")
        fine = []
        for p in lines:                                                  # dense points: the distance to them has no steps that would show on the flanks as scratches
            w = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
            t = np.arange(0.0, w[-1], 0.02)
            fine.append(np.column_stack([np.interp(t, w, p[:, k]) for k in (0, 1)]))
        d = cKDTree(np.vstack(fine)).query(np.column_stack([x.ravel(), y.ravel()]), workers=2)[0].reshape(x.shape)
        self.sign = np.where(g > 0.0, 1.0, -1.0)
        wide = np.maximum(self._wide(d), d)
        most = self.scale * lay["tall"](x, y)
        most = most * np.clip((3.0 * TALL * wide + 2.0) / tallest(self.sec.d), 0.30, 1.0)      # the height of a petal follows its width, as in the round calyx: where it narrows to a tip it comes down, and no thorn is left
        most = gaussian_filter(most, 1.5 / h)
        s, c = SIN, math.cos(AL)
        half = np.minimum(wide, 0.72 * most)                              # of the arc: a broad petal has a broad, gently rising top instead of a huge arc without any flank
        lim = half * (c - 0.35 * (1.0 - s)) / s
        tall = most / (1.0 + (most / np.maximum(lim, 1e-6)) ** 4) ** 0.25
        rho = np.maximum((half * c - tall * s) / (1.0 - s), 0.05)
        end = np.clip(half - rho * c, 0.0, None)
        zt = end / TAN

        def raised(d: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
            """(height, slope of the field, is it flank) at the distance `d` from the border."""
            t = np.clip(half - d, 0.0, None)
            arc = np.sqrt(np.clip(rho * rho - t * t, 1e-9, None))
            on = d <= end
            up = np.where(on, d / TAN, tall - t * t / (rho + arc))
            up = np.maximum(up, 0.0) + 0.9 * (1.0 - np.exp(-((np.clip(d - half, 0.0, None) / 6.0) ** 2)))
            # Tops and the bends above the flanks are smoothed once more, so that a narrow petal has no ridge; the flanks keep their angle to the last bit.
            near = self.under > -4.0
            weight = gaussian_filter(near.astype(float), 1.3 * self.soften / h)
            rounder = gaussian_filter(np.where(near, up, 0.0), 1.3 * self.soften / h) / np.maximum(weight, 1e-3)
            keep = 1.0 - gs.smooth(up / np.maximum(zt, 0.3), 0.90, 1.9) * gs.smooth(d, 0.8, 2.6)
            up = keep * up + (1.0 - keep) * np.minimum(rounder + 0.15 * (up - rounder), up + 0.4)
            gx, gy = np.gradient(up, h)
            slope = np.sqrt(1.0 + np.minimum(gaussian_filter(gx * gx + gy * gy, 0.6), 1.0 / TAN ** 2))
            exact = np.sqrt(1.0 + np.minimum(t / arc, 1.0 / TAN) ** 2)
            return up, np.where(on, 1.0 / SIN, keep * exact + (1.0 - keep) * slope), on

        up, self.slope, on = raised(d)
        self.mid = self.sign * up
        # Towards the skin a petal falls like the end of a bud, by an arc as wide as itself. Both parts follow it, so nothing hollow is left that a sepal would have to bridge.
        # Only its upper half: lower down the flank is whole, and no ledge is left where the two would meet.
        rim = ROUND * self.soften * half
        near = np.clip(1.0 - (np.maximum(self.under, 0.0) + 0.06 * rim) / np.maximum(rim, 0.3), 0.0, 1.0)
        fall = rim * (1.0 - np.sqrt(1.0 - near ** 2))
        up = np.where(self.sign > 0.0, up - np.minimum(fall, 0.45 * tall) * gs.smooth(up / np.maximum(tall, 1e-6), 0.10, 0.95), up)
        self.mid = self.sign * up
        loose = np.where(zt > 0.3, gs.smooth(up / np.maximum(zt, 0.3), 0.82, 1.45), 1.0)
        loose = gaussian_filter(loose, 0.25 / h)
        gx, gy = np.gradient(self.mid, h)
        self.loose, self.flank = loose, on & (loose < 0.05) & (np.hypot(gx, gy) > 0.80 / TAN)      # where the bud leans away from the wedge it carries nothing
        self.free = self.shift + self.reserve * loose
        self.half = half

    def _no_narrow(self, g: np.ndarray) -> np.ndarray:
        """Tips of petals and ends of pits narrower than a circle of `NARROW` are filled or taken away: a slot that runs out into a wedge neither prints nor bends, and dirt stays in it."""
        from scipy.ndimage import distance_transform_edt, gaussian_filter

        r, h = NARROW * PETAL[0] * min(self.soften / SOFT, 1.5), self.h

        def opened(inside: np.ndarray) -> np.ndarray:
            deep = distance_transform_edt(inside) * h >= r
            return distance_transform_edt(~deep) * h <= r - 0.4 * h if deep.any() else deep

        up = opened(g > 0.0)
        up = ~opened(~up)
        return gaussian_filter(np.where(up, 1.0, -1.0), 0.9 / h)

    def _square_to_skin(self, g: np.ndarray) -> np.ndarray:
        """Close to the skin the field goes on as it is a little deeper. Borders then meet the skin squarely: one that only grazed it, or a petal that ended just under it, would leave a flake."""
        from scipy.ndimage import gaussian_filter, map_coordinates

        h, deep = self.h, 0.28 * petal_width(self.sec.d)
        gx, gy = np.gradient(gaussian_filter(self.under, 1.0 / h), h)
        size = np.maximum(np.hypot(gx, gy), 1e-6)
        move = np.clip(deep - self.under, 0.0, None) / h
        i, j = np.meshgrid(*[np.arange(n, dtype=float) for n in g.shape], indexing="ij")
        out = map_coordinates(g, [i + move * gx / size, j + move * gy / size], order=1, mode="nearest")
        return np.where(self.under < deep, out, g)

    def _wide(self, d: np.ndarray) -> np.ndarray:
        """Half the width of the petal at every place: the largest circle inside it that covers the place, smoothed."""
        from scipy.ndimage import gaussian_filter, map_coordinates, maximum_filter

        jump = max(1, int(round(0.4 / self.h)))
        h = jump * self.h
        sign, far = self.sign[::jump, ::jump], d[::jump, ::jump]
        out = far.copy()
        n = out.shape
        ridge = np.argwhere((far >= maximum_filter(far, 3) - 0.35 * h) & (far > 0.8))
        ridge = ridge[np.argsort(far[tuple(ridge.T)])][::-1]
        for i, j in ridge:                                               # from the largest to the smallest
            r = float(far[i, j])
            if out[i, j] > r + 0.15:                                     # a larger circle already says more here
                continue
            k = int((r + (r - 0.8) / 1.5) / h) + 1                        # beyond its circle the width goes down by degrees: a jump in width is a jump in height, and leaves a thorn
            a, b = slice(max(0, i - k), min(n[0], i + k + 1)), slice(max(0, j - k), min(n[1], j + k + 1))
            u, v = np.ogrid[a.start - i: a.stop - i, b.start - j: b.stop - j]
            here = r - 1.5 * np.maximum(np.sqrt(u * u + v * v) * h - r, 0.0)
            out[a, b] = np.where(sign[a, b] == sign[i, j], np.maximum(out[a, b], here), out[a, b])
        soft = np.zeros(n)
        for z in (1.0, -1.0):                                            # smoothed within its own petals only
            w = gaussian_filter((sign == z).astype(float), 1.0 / h)
            soft = np.where(sign == z, gaussian_filter(np.where(sign == z, out, 0.0), 1.0 / h) / np.maximum(w, 1e-6), soft)
        at = np.meshgrid(*[np.arange(m) / jump for m in d.shape], indexing="ij")
        return map_coordinates(soft, at, order=1, mode="nearest")

    def _softness(self) -> Dict[str, float]:
        """`seam_softness` on the plan: quick, before anything is built."""
        from biotopo.print3d import seam_softness

        gx, gy = np.gradient(self.mid, self.h)
        skew = np.sqrt(1.0 + np.minimum(gx * gx + gy * gy, 1.0 / TAN ** 2))
        at = np.flatnonzero((self.under > 0.5).ravel())
        rng = np.random.default_rng(3)
        k = rng.choice(at, size=36_000, p=skew.ravel()[at] / skew.ravel()[at].sum())
        i, j = np.unravel_index(k, self.mid.shape)
        di, dj = rng.uniform(-0.5, 0.5, (2, len(k)))
        p = np.column_stack([self.ax[0][i] + di * self.h, self.ax[1][j] + dj * self.h, self.mid[i, j] + (gx[i, j] * di + gy[i, j] * dj) * self.h])
        n = np.column_stack([-gx[i, j], -gy[i, j], np.ones(len(k))])
        return seam_softness.of_points(p, n / np.linalg.norm(n, axis=1, keepdims=True), count=900)

    def _areas(self) -> Dict[str, float]:
        """cm2 on the plan: the plain cut, the whole joint, the flanks that carry the wedge."""
        inside, cell = self.under > 0.0, self.h ** 2 / 100.0
        gx, gy = np.gradient(self.mid, self.h)
        skew = np.sqrt(1.0 + np.minimum(gx * gx + gy * gy, 1.0 / TAN ** 2))
        return {"cut": self.sec.area / 100.0, "joint": float(skew[inside].sum()) * cell, "flanks": float((inside & self.flank).sum()) * cell / SIN}

    # -- sepals
    def _sepals(self, g: Callable[[np.ndarray, np.ndarray], np.ndarray]) -> None:
        """Lower edge of the sepals along the skin (`edge_at`): it follows the seam, deep over the petals that come down, high over those that rise."""
        from scipy.ndimage import gaussian_filter1d, map_coordinates

        skin, h = self.skin, self.h
        p = skin.p
        wave = map_coordinates(self.mid, [(p[:, k] - self.ax[k][0]) / h for k in (0, 1)], order=1)
        up = g(p[:, 0], p[:, 1]) > 0.0
        turns = np.flatnonzero(up != np.roll(up, 1))
        if len(turns) < 4:
            raise gs.CannotGrow("no petals at the skin")
        ds = skin.length / len(p)
        rows: List[Tuple[float, float, float, float]] = []
        for a, b in zip(turns, np.r_[turns[1:], turns[0] + len(p)]):
            i = np.arange(a, b) % len(p)
            if (b - a) * ds < 4.0:
                continue
            side = 1.0 if up[i[len(i) // 2]] else -1.0
            if rows and rows[-1][1] == side:
                continue
            rows.append(((0.5 * (a + b) * ds) % skin.length, side, float(np.abs(wave[i]).max()), (b - a) * ds))
        rows.sort()
        if len(rows) > 2 and rows[0][1] == rows[-1][1]:
            rows.pop()
        if len(rows) < 4:
            raise gs.CannotGrow("no petals at the skin")
        mid, side, tip, wide = (np.array(q) for q in zip(*rows))
        # The edge follows the seam at the skin at an even distance, below it and beside it: no sepal stands further from the ridge it grows from than that, and its valleys are round.
        t = np.arange(0.0, skin.length, 0.1)
        seam = np.interp(t, skin.s, wave - 0.5 * map_coordinates(self.free, [(p[:, k] - self.ax[k][0]) / h for k in (0, 1)], order=1), period=skin.length)
        more = math.sqrt(SOFT / self.soften)                             # shorter when a try came out with sepals standing too free
        cover, beside = max(COVER * more, self.most + 0.7), BESIDE * more
        line = np.full(len(t), np.inf)
        for k in range(-int(beside / 0.1), int(beside / 0.1) + 1):
            line = np.minimum(line, np.roll(seam, k) - cover * math.sqrt(max(0.0, 1.0 - (0.1 * k / beside) ** 2)))
        line = gaussian_filter1d(line, 6.0, mode="wrap")                 # lowers the peaks between two valleys; beside a steep border it moves by a fraction of a millimetre only
        self.skin_seam, self.skin_line = seam, line
        rib = np.zeros_like(t)
        for m, z, w in zip(mid, side, wide):
            if z < 0.0:
                rib += np.exp(-(((t - m + 0.5 * skin.length) % skin.length - 0.5 * skin.length) / (0.27 * w)) ** 2) * min(1.2, w / 11.0)
        ring = np.r_[t, skin.length]
        close = lambda q: np.interp(self.place, ring, np.r_[q, q[0]])      # noqa: E731
        self.line, self.line_slope, self.rib, self.calm = close(line), close(np.gradient(line, 0.1)), close(rib), close(gaussian_filter1d(line, 28.0, mode="wrap"))
        inside = self.under > -0.5
        self.low, self.top = min(float(line.min()), -float(tip.max())), float(self.mid[inside].max()) + 0.5 * self.most
        fade = float(np.clip(self.sec.d, 12.0, 32.0))                    # over one thickness of the branch, or the eye sees a collar
        self.fade = (self.top + 0.5, self.top + fade)
        self.span = (min(self.low, float(self.mid[inside].min())) - self.most - 1.5, self.top + 2.0)
        self.reach = (self.span[0] - fade, self.fade[1] + 1.0)
        self.tips = np.array([self.top - 0.5 * self.most])

    # -- what the other modules ask for
    def at(self, name: str, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """A map of the plan at other points."""
        from scipy.ndimage import map_coordinates

        a, b = np.broadcast_arrays((np.asarray(x, dtype=np.float64) - self.ax[0][0]) / self.h, (np.asarray(y, dtype=np.float64) - self.ax[1][0]) / self.h)
        return map_coordinates(getattr(self, name), [a, b], order=1, mode="nearest", output=np.float32)

    def field(self, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        flat = np.ndim(x) == 3 and x.shape[2] > 1
        return z - (self.at("mid", x[:, :, :1], y[:, :, :1]) if flat else self.at("mid", x, y))

    def _edge(self, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        """Distance above the edge of the sepals; `x`, `y` of one layer."""
        return (z - self.at("line", x, y)) / np.sqrt(1.0 + self.at("line_slope", x, y) ** 2)

    def regions(self, lo: np.ndarray, hi: np.ndarray) -> Tuple[mf.Manifold, mf.Manifold]:
        """The places of the upper and of the lower part in the box. Every face is made by itself, smooth, as a height over the plan, and the faces are then cut with one another exactly:
        a single field on a grid left teeth wherever two of them met."""
        z0, z1 = float(lo[2]), float(hi[2])
        lean = np.sqrt(1.0 + self.line_slope ** 2)
        over = lambda height: self._above(height, z0, z1)      # noqa: E731
        under = lambda height: self._above(height, z0, z1, below=True)      # noqa: E731
        ring = mf.CrossSection([self.sec.outline])
        beside = mf.Manifold.cube([float(a[-1] - a[0]) for a in self.ax] + [z1 - z0]).translate([float(self.ax[0][0]), float(self.ax[1][0]), z0]) - mf.Manifold.extrude(ring.offset(wc.SLEEVE, mf.JoinType.Round, 2.0, 96), z1 - z0 + 2.0).translate([0.0, 0.0, z0 - 1.0])
        check_cancelled()
        edge = self.line + (0.0 if self.smooth else -0.3 * lean)
        up = over(self.mid + 0.5 * self.free) + (beside ^ over(edge))
        check_cancelled()
        core = mf.Manifold.extrude(ring.offset(0.0 if self.smooth else 0.01, mf.JoinType.Round, 2.0, 96), z1 - z0).translate([0.0, 0.0, z0])
        skin = self.line - (self.most if self.smooth else 0.2 * lean)
        low = under(self.mid - 0.5 * self.free) ^ (core + under(skin))
        return up, low

    def _above(self, height: np.ndarray, z0: float, z1: float, below: bool = False) -> mf.Manifold:
        """The body above (or below) a height given over the plan, between two levels."""
        z = np.clip(height, z0 + 0.05, z1 - 0.05)
        nx, ny = z.shape
        x, y = np.meshgrid(*self.ax, indexing="ij")
        flat = z0 if below else z1
        i = np.arange(nx * ny).reshape(nx, ny)
        a, b, c, d = (q.ravel() for q in (i[:-1, :-1], i[1:, :-1], i[1:, 1:], i[:-1, 1:]))
        zz = z.ravel()
        long = np.abs(zz[a] - zz[c]) > np.abs(zz[b] - zz[d])                  # the diagonal that runs along the slope, not across it
        face = np.vstack([np.column_stack([a, b, np.where(long, d, c)]), np.column_stack([np.where(long, b, a), c, d])])
        n = nx * ny
        rim = np.concatenate([i[:, 0], i[-1, 1:], i[-2::-1, -1], i[0, -2:0:-1]])
        nxt, k = np.roll(rim, -1), n + np.arange(len(rim))               # the flat end needs no grid, only its rim and its middle: half the triangles, half the memory
        nxk = np.roll(k, -1)
        xs, ys = x.ravel(), y.ravel()
        v = np.vstack([np.column_stack([xs, ys, zz]), np.column_stack([xs[rim], ys[rim], np.full(len(rim), flat)]), [[xs.mean(), ys.mean(), flat]]]).astype(np.float32)
        floor = np.column_stack([k, np.full(len(k), n + len(k)), nxk])
        wall = np.vstack([np.column_stack([rim, k, nxk]), np.column_stack([rim, nxk, nxt])])
        t = np.vstack([face, floor, wall]) if below else np.vstack([face, floor, wall])[:, ::-1]
        m = mf.Manifold(mf.Mesh(v, np.ascontiguousarray(t, np.uint32)))
        if m.status() != mf.Error.NoError or m.is_empty():
            raise gs.CannotGrow("field did not close")
        return m.simplify(0.002)


def closed(f: np.ndarray, ax: Sequence[np.ndarray]) -> mf.Manifold:
    """{f > 0} as a body; the steps of the grid may differ. Values that are almost zero on a node spoil the mesh, so they are moved a little, more when that is not enough."""
    from skimage.measure import marching_cubes

    step = tuple(float(a[1] - a[0]) for a in ax)
    f = np.pad(-f, 1, constant_values=5.0)
    for least in (1e-3, 4e-3, 1.2e-2):
        f[np.abs(f) < least] = least
        v, t, _n, _w = marching_cubes(f, 0.0, spacing=step)
        v = (v + np.array([a[0] - q for a, q in zip(ax, step)])).astype(np.float32)
        a, b, c = (v[t[:, k]].astype(np.float64) for k in range(3))
        out = float(np.einsum("ij,ij->", a, np.cross(b, c))) > 0.0
        m = mf.Manifold(mf.Mesh(v, np.ascontiguousarray(t if out else t[:, ::-1], np.uint32)))
        if m.status() == mf.Error.NoError and not m.is_empty():
            return m
    raise gs.CannotGrow("field did not close")


def build(man: mf.Manifold, sec: gs.Section, room: float = 0.0, smooth: bool = False, scale: float = 1.0, soften: float = 1.0, pull: Optional[float] = None, known: Optional[Tuple[int, float, float]] = None) -> Tuple[WedgeField, Optional[mf.Manifold]]:
    """The seam on this branch and what it adds to the skin, in the frame of the seam; the same bargain as `wedge_calyx.build`: along the way of the sepals the core has one section."""
    from scipy.ndimage import map_coordinates

    check_cancelled()
    rough = WedgeField(_inner(sec) if smooth else sec, room, smooth, scale, soften, pull, known, coarse=True)
    box = np.prod(np.ptp(sec.outline, axis=0) + 8.0) * (rough.reach[1] - rough.reach[0] + 2.0)
    coarse = max(0.5, float(box / 2.5e6) ** (1.0 / 3.0))
    ax, under = _skin_near(man, sec, rough.reach, coarse)
    z = ax[2]
    a, b = rough.span[0] - 0.5, rough.top + 0.5
    inside = (z >= a) & (z <= b)
    middle = float(wc._prism(under[:, :, int(np.argmin(np.abs(z)))], ax, coarse, wc.INSET if smooth else 0.0).area)
    if smooth:
        core = wc._prism(under[:, :, inside].min(2), ax, coarse, wc.INSET)
        if core.area < 0.72 * middle:
            raise gs.CannotGrow("bent")
        core.inside, core.more = wc.INSET, MORE
        seam = WedgeField(core, room, True, scale, soften, pull, rough.chosen)
        seam.ranked = getattr(rough, "ranked", [])
        return seam, None
    straight = wc._prism(under[:, :, inside].max(2), ax, coarse, 0.0)
    if straight.area > 1.40 * middle:
        raise gs.CannotGrow("bent")
    straight.more = MORE
    seam = WedgeField(straight, room, False, scale, soften, pull, rough.chosen)
    seam.ranked = getattr(rough, "ranked", [])
    lo, hi = np.array([q[0] + 0.6 for q in ax]), np.array([q[-1] - 0.6 for q in ax])
    lo[2], hi[2] = max(lo[2], seam.reach[0]), min(hi[2], seam.reach[1])
    h = max(0.25, math.sqrt(float(np.prod(hi - lo)) / 0.3 / 1.4e7))
    fine = [np.arange(a, b + q, q) for a, b, q in zip(lo, hi, (h, h, 0.3))]
    x, y = np.meshgrid(fine[0], fine[1], indexing="ij")
    core, rib, calm = (seam.at(k, x, y) for k in ("under", "rib", "calm"))
    f = np.empty([len(q) for q in fine], dtype=np.float32)
    grid = [(x - ax[0][0]) / coarse, (y - ax[1][0]) / coarse]
    for k, level in enumerate(fine[2]):
        skin = map_coordinates(under, [*grid, np.full(x.shape, (level - ax[2][0]) / coarse)], order=1, mode="nearest")
        keep = float(gs.smooth(level, seam.reach[0] + 1.5, seam.span[0]) * (1.0 - gs.smooth(level, b, seam.reach[1] - 1.5)))
        body = skin + keep * (np.maximum(core, skin) - skin)
        edge = seam._edge(x, y, level)
        deep = level - calm                                              # no folds under the valleys of the edge
        thick = seam.edge + (seam.thick - seam.edge) * gs.smooth(deep, 0.0, 4.5) + 0.25 * seam.thick * rib * gs.smooth(deep, 1.0, 7.0)
        gone = 1.0 - float(gs.smooth(level, seam.fade[0], seam.fade[1]))
        f[:, :, k] = np.maximum(body - 0.03 * (1.0 - keep), wc._soft_corner(body + (wc.SLEEVE + thick) * gone - 0.08 * (1.0 - gone), edge, 0.9))      # the edge is round
    check_cancelled()
    more = closed(f, fine).trim_by_plane([0.0, 0.0, 1.0], float(lo[2]) + 0.4).trim_by_plane([0.0, 0.0, -1.0], -float(hi[2]) + 0.4)
    comps = more.decompose()
    if not comps:
        raise gs.CannotGrow("no sepals")
    return seam, max(comps, key=lambda q: float(q.volume())).simplify(0.006)


def _inner(sec: gs.Section) -> gs.Section:
    """The core of a smooth joint: the section less its sepals."""
    comps = mf.CrossSection([sec.outline]).offset(-wc.INSET, mf.JoinType.Round).decompose()
    if not comps:
        raise gs.CannotGrow("thin")
    core = gs.Section(max(comps, key=lambda q: float(q.area())))
    if core.area < 0.45 * sec.area:
        raise gs.CannotGrow("thin")
    core.inside = wc.INSET
    return core


def _skin_near(man: mf.Manifold, sec: gs.Section, reach: Tuple[float, float], h: float, far: float = 4.0, pad: float = 4.0 + MORE) -> Tuple[Any, np.ndarray]:
    """`wedge_calyx._skin_near` for thick sections: the distance under the skin up to `far`, beyond it only the side. To ask for the nearest skin from deep inside took minutes."""
    from scipy.ndimage import distance_transform_edt, gaussian_filter
    from scipy.spatial import cKDTree

    lo, hi = np.array([*(sec.outline.min(0) - pad), reach[0] - 1.0]), np.array([*(sec.outline.max(0) + pad), reach[1] + 1.0])
    _whole, branch = gs._branch_in(man, lo - 1.5, hi + 1.5, sec)
    c, n = gs._skin(branch, lo - 1.4, hi + 1.4, 0.5)
    ax = gs._axes(lo, hi, h)
    shape = [len(q) for q in ax]
    tree = cKDTree(c)
    blocks = [np.arange(0, n, 4) for n in shape]                         # blocks of four first: most of a thick section has no skin near
    middles = np.column_stack([q.ravel() for q in np.meshgrid(*[a[0] + (k + 1.5) * h for a, k in zip(ax, blocks)], indexing="ij")])
    close = np.isfinite(tree.query(middles, workers=2, distance_upper_bound=far + 2.7 * h)[0]).reshape([len(k) for k in blocks])
    ask = close.repeat(4, 0).repeat(4, 1).repeat(4, 2)[: shape[0], : shape[1], : shape[2]]
    where = np.nonzero(ask)
    p = np.column_stack([a[k] for a, k in zip(ax, where)])
    r, i = tree.query(p, k=4, workers=2, distance_upper_bound=far)
    near = np.isfinite(r[:, 0])
    i = np.where(np.isfinite(r), i, i[:, :1])[near]
    r = np.where(np.isfinite(r), r, 1e3)[near]
    side = np.einsum("ijk,ijk->ij", p[near][:, None] - c[i], n[i])
    w = 1.0 / (r + 0.05)
    s = (side * w).sum(1) / w.sum(1)
    away, found = np.zeros(shape), np.zeros(shape, dtype=bool)
    where = tuple(q[near] for q in where)
    away[where], found[where] = np.where(r[:, 0] < 3.0, s, np.sign(s) * np.maximum(np.abs(s), 0.9 * r[:, 0])), True
    at = distance_transform_edt(~found, return_distances=False, return_indices=True)
    away = np.where(found, away, np.sign(away[tuple(at)]) * far)
    return ax, -gaussian_filter(away, 0.5 / h).astype(np.float32)


def areas_of(seam: Any) -> Dict[str, float]:
    """cm2 of a joint that clicks: the plain cut, the whole joint (where glue would go), the flanks that carry the wedge."""
    if hasattr(seam, "areas"):
        return seam.areas
    h = max(0.1, seam.sec.long / 400.0)
    lo, hi = seam.sec.outline.min(0), seam.sec.outline.max(0)
    x, y = np.meshgrid(*[np.arange(a, b, h) for a, b in zip(lo, hi)], indexing="ij")
    mid, _free, flank = seam._plan(x, y)
    inside = seam.sec.depth(x, y) > 0.0
    gx, gy = np.gradient(mid, h)
    skew = np.sqrt(1.0 + np.minimum(gx * gx + gy * gy, 1.0 / TAN ** 2))
    return {"cut": seam.sec.area / 100.0, "joint": float(skew[inside].sum()) * h * h / 100.0, "flanks": float((inside & flank).sum()) * h * h / SIN / 100.0}


def push_n(flanks_cm2: float) -> float:
    """Rough force to push the pair in, newtons. Nobody has measured it. What is known: round pairs of 14 to 27 mm went in by hand and no socket split, so for none of them may this come
    out above what the socket bears (`wedge_calyx.press_limit_n`); 18 N for every cm2 of flank is the most that agrees with all of them."""
    return 18.0 * float(flanks_cm2)

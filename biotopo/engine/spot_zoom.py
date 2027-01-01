"""Is the weakest place of a body too thin, or does the stress only gather at one point of it?

The stress at a sharp inner corner has no value of its own: it grows without end when the grid gets finer. In a thin neck or
in a rounded corner it settles. One grid cannot tell them apart, and neither can the growth between two grids (measured:
6 to 28% for a round of 3 mm, 11 to 25% for a sharp corner). So the program cuts a window out of the body around the place,
keeps the displacements of the whole body on its cut faces (submodelling), computes the inside again on a finer grid from the
real surface, and takes the stresses averaged over a cube about a quarter of the local thickness wide (an eighth deep) instead of
the value at a single point. This mean depends much less on the grid: 10 to 19% apart between six grids and positions of one notch in
tension, where the point itself ran from 1.2 to 2.0; in bending it is up to 45% too small below three elements across. On a round of half the thickness it agrees with the textbook factor (1.29 to 1.42
for 1.40); on a small round it is lower than the real peak (1.33 to 1.56 for 1.8), which is why the peak is always told.

The verdict itself reads the point: below the required factor it is never "holds" (decision of the operator, 2026-12-25). The
mean only chooses what to say and what to do about it:

  point below, mean below too             -> "weak": the place is too thin, thicken it
  point below, mean enough                -> "peak": the stress gathers at a sharp corner or joint; round it, thicken it or compute it finer
  point enough, mean of the window below  -> "weak": the first grid hid it
  point enough, but by less than a finer grid may take away -> the point is read again in windows on a clearly finer grid (`confirm`).
      still enough there                  -> "ok"
      below                               -> "weak" or "peak" as above, with the factor of the finer grid
      still enough, but by less than the edges of the window may hide (EDGES, bending), or not computed
                                          -> "unclear": compute it on a finer grid

Why the last step (2026-12-30): two small bodies got "holds" with 2.10 of 2 and 2.51 of 2.5 at an inner corner; whole grids about twice
as fine gave 1.36 and 1.60. The point passed by a hair on the coarse grid and the window was asked only for its mean, which a corner
does not lower. Halving the grid at a sharp corner of 90 degrees raises the stress 1.37 times (h^-0.455, Williams), at a slit 1.41 times,
and bending across few elements hides `grid_trust.reserve` on top (`doubt`). A point with more in hand than both needs no second look.

A sharp corner has no true value, so "holds" needs an agreed size of reading: about a tenth of the local thickness. Where the first grid is that fine
(FINE) the point itself decides, elsewhere the window gets such cells (ACROSS). So the answer hangs much less on the grid the check
started from. It does not say that the point would have the factor on every grid.

A gap narrower than one or two cells of the first grid is not seen by it, and the window cannot bring it back.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from biotopo.engine import grid_trust

ACROSS = 12.0                  # cells of the window across the wall or bar
MEAN_OVER = 0.1                # of the local thickness on each side of a cell: with ACROSS cells the cube is about 1/4 of it wide
NEAR = 2.5                     # the peak is looked for this close to the place, in elements of the whole-body grid
MAX_ELEMENTS = 260_000         # of one window
MAX_PLACES = 6
FINE = 10.0                    # elements across the wall or bar from which on the grid is clearly fine: the point is read there
AGAIN = 4                      # elements of the first grid read around every place by `confirm`; its window reaches 2 further
EDGES = 1.2                    # a window that hangs on the first grid reads the point too low: whole grids of the same cells showed 0.94 to 1.22 times as much, mostly 1.1 (23 places of 4 bodies)
WINDOW_ELEMENTS_PER_GB = 180_000  # 1.6 GB for a million unknowns (`check_plan.estimate`), about 3.5 unknowns to an element
EVEN = 45                      # elements within 3 that carry at least 0.8 of the place: an even, smooth surface has 49 and more, the places that fell in a window had 6 to 32
SETTLED = 1.05                 # the point grew by less than this in the window
MAX_WINDOWS = 40               # of `confirm`
LOOK_ERROR = 3.5               # the same for the mean in bending: the real one is up to 1 + LOOK_ERROR / n^2 times larger (tests/test_v16_weakest_place.py)


def look(mesh: Any, fem: Any, nu: float, u: np.ndarray, f: np.ndarray, at: int, k: int, fixed_nodes: np.ndarray, reach: int,
         collar: Optional[Callable[[np.ndarray], np.ndarray]] = None, read: Optional[int] = None, most: int = MAX_ELEMENTS) -> Optional[Dict[str, Any]]:
    """The window of `reach` elements around element `at` on a grid `k` times finer: {mean, point, thickness, at, ...} or None.

    `mean`: the largest mean over a cube, `point`: the largest stress of one element of the window, read as on the first grid.
    `read`: look at everything up to this many elements of the first grid away, not only right beside the place (NEAR).

    `u`, `f`: displacements and loads of the case at the nodes of `fem`; `collar(points) -> bool`: places beside supports and
    loads that the check leaves out everywhere.
    """
    from scipy.ndimage import label

    from biotopo.engine.distance import distance
    from biotopo.engine.fem import von_mises
    from biotopo.engine.final_check import CORNERS, _voxel_fraction, _VoxelFEM

    h = fem.h_geo
    origin = fem.exyz[0] - (fem.el[0] + 0.5) * h
    a = np.maximum(fem.el[at] - reach, 0)
    b = np.minimum(fem.el[at] + reach + 1, fem.el.max(0) + 1)
    inside = np.flatnonzero(np.all((fem.el >= a) & (fem.el < b), axis=1))
    if len(inside) * k ** 3 > 2 * most:
        return None
    parent = np.full(b - a, -1, np.int64)
    parent[tuple((fem.el[inside] - a).T)] = inside
    lo, hf = origin + a * h, h / k
    frac, _odd = _voxel_fraction(_near_faces(mesh, lo, lo + (b - a) * h), hf, lo, tuple(int(v) for v in (b - a) * k))
    wide = parent.repeat(k, 0).repeat(k, 1).repeat(k, 2)
    solid = (frac >= 0.125) & (wide >= 0)
    lab, n = label(solid)
    if n == 0:
        return None
    if n > 1:                                                                  # only the piece that holds the place
        c = (fem.el[at] - a) * k
        here = lab[c[0]:c[0] + k, c[1]:c[1] + k, c[2]:c[2] + k]
        size = np.bincount(here[here > 0].ravel(), minlength=n + 1)
        if size.sum() == 0:
            return None
        solid = lab == int(size.argmax())
    if not 8 <= solid.sum() <= most:
        return None
    sub = _VoxelFEM(solid, hf, lo, fem.E, nu, frac, scale=fem.scale)
    # displacements and loads of the whole body at the nodes of the window: trilinear inside the element that holds them
    own = wide[tuple(sub.el.T)]
    corners = np.asarray(CORNERS)
    first = np.unique(sub.enodes.ravel(), return_index=True)[1]
    el_of, corner_of = first // 8, first % 8
    x = ((sub.el[el_of] % k) + corners[corner_of]) / float(k)
    w = np.where(corners[None] == 1, x[:, None, :], 1.0 - x[:, None, :]).prod(2)                       # (nodes, 8)
    big = fem.enodes[own[el_of]]
    u0 = np.einsum("nc,nck->nk", w, u.reshape(-1, 3)[big])
    total = np.bincount(big.ravel(), w.ravel(), fem.nn)
    ff = np.einsum("nc,nck->nk", w / np.maximum(total[big], 1e-300), f.reshape(-1, 3)[big])
    held = np.zeros(fem.nn, bool)
    held[fixed_nodes] = True
    p = np.round((sub.nxyz - lo) / hf).astype(int)
    cut = np.any((p == 0) & (a > 0), axis=1) | np.any((p == (b - a) * k) & (b < fem.el.max(0) + 1), axis=1)
    given = cut | ((w * held[big]).sum(1) > 0.999)
    if given.sum() < 3 or given.all():
        return None
    dofs = (3 * np.flatnonzero(given)[:, None] + np.arange(3)).ravel()
    du, _how, _res = sub.solve_many([-sub.reactions(u0.ravel(), ff.ravel()).ravel()], dofs, solver="mg" if read is not None and sub.ndof > 12_000 else "auto")
    uf = u0.ravel() + du[0]
    # the first grid is too stiff, so its displacements carry too little force into the window: make the forces equal again
    middle = sub.stresses(uf)
    mean = middle * sub.frac[:, None]
    fill = np.maximum(np.bincount(own, sub.frac, fem.nel), 1e-12)
    fine = np.stack([np.bincount(own, mean[:, c], fem.nel) for c in range(6)], 1) / fill[:, None]
    away = np.abs(fem.el[inside] - fem.el[at]).max(1)
    ring = inside[(away >= 2) & (away <= reach - 1)]
    q = float((fine[ring] ** 2 * fem.frac[ring, None]).sum())
    gain = float(np.clip((fem.stresses(u, ring) * fine[ring] * fem.frac[ring, None]).sum() / q, 1.0, 2.0)) if len(ring) and q > 0.0 else 1.0
    away_mm = sub.exyz - fem.exyz[at]
    near = np.linalg.norm(away_mm, axis=1) <= NEAR * h if read is None else np.abs(away_mm).max(1) <= (read + 0.5) * h
    if collar is not None:
        near &= ~collar(sub.exyz)
    if not near.any():
        return None
    thick = _thickness(distance(np.pad(solid, 1))[1:-1, 1:-1, 1:-1], (fem.el[at] - a + 0.5) * k, slack=0.75 * k) * hf
    size = max(3, 2 * int(round(MEAN_OVER * thick / hf)) + 1)
    vm = gain * von_mises(np.stack([_local_mean(middle[:, c], sub, solid.shape, size) for c in range(6)], 1))      # the mean of the stresses, not of their largest values
    i = np.flatnonzero(near)[int(np.argmax(vm[near]))]
    table, rows = sub.node_stresses(uf)
    top = np.where(near, von_mises(table)[rows].max(1), 0.0)
    return {"mean": float(vm[i]), "point": gain * float(top.max()), "point_at": sub.exyz[int(np.argmax(top))], "at": sub.exyz[i], "thickness": thick, "h": hf, "elements": sub.nel}


def _thickness(depth: np.ndarray, at: np.ndarray, slack: float = 0.0) -> float:
    """Thickness of the wall or bar at `at` (all in cells): from the place inwards, straight away from the surface, up to its middle.

    Inside a wall the distance to the surface grows by a whole cell with every cell; along the middle of a neck it grows only as
    fast as the neck widens. There the walk stops, so a thick part next to the neck does not count. `slack`: the walk starts from
    the deepest cell this close, so that it does not end in a sliver on the surface.
    """
    size = np.array(depth.shape)
    c = np.clip(np.floor(at).astype(int), 0, size - 1)
    if depth[tuple(c)] <= 0:
        q = np.argwhere(depth > 0)
        if len(q) == 0:
            return 1.0
        c = q[int(np.argmin(((q + 0.5 - at) ** 2).sum(1)))]
    if slack > 0.0:
        a = np.maximum(c - int(slack), 0)
        box = depth[tuple(slice(int(i), int(j) + int(slack) + 1) for i, j in zip(a, c))]
        q = np.argwhere(box > 0)
        q = q[np.linalg.norm(q + a - c, axis=1) <= slack]
        c = a + q[int(np.argmax(box[tuple(q.T)]))]
    near = range(-2, 3)                                                        # two cells: on a round bar made of cells the way in is not straight
    steps = np.array([(x, y, z) for x in near for y in near for z in near if (x, y, z) != (0, 0, 0)])
    long = np.linalg.norm(steps, axis=1)
    for _ in range(int(size.max())):
        q = c + steps
        ok = np.all((q >= 0) & (q < size), axis=1)
        rise = np.full(len(steps), -np.inf)
        rise[ok] = (depth[tuple(q[ok].T)] - depth[tuple(c)]) / long[ok]
        k = int(np.argmax(rise))
        if rise[k] < 0.5:                                                        # 1 across a wall, 0.71 from an edge of a square bar
            break
        c = q[k]
    return float(max(2.0 * depth[tuple(c)] - 0.5, 1.0))


def _local_mean(v: np.ndarray, sub: Any, shape: Any, size: int) -> np.ndarray:
    """Mean over the material of a cube of `size` cells around every cell."""
    from scipy.ndimage import uniform_filter

    at = tuple(sub.el.T)
    a, b = np.zeros(shape), np.zeros(shape)
    a[at], b[at] = v * sub.frac, sub.frac
    return (uniform_filter(a, size, mode="constant") / np.maximum(uniform_filter(b, size, mode="constant"), 1e-12))[at]


def _near_faces(mesh: Any, lo: np.ndarray, hi: np.ndarray) -> Any:
    """Only the faces over the window: the rays run along z, so everything above and below it stays."""
    import trimesh

    t = np.asarray(mesh.vertices)[np.asarray(mesh.faces)][:, :, :2]
    keep = np.all((t.max(1) >= lo[:2] - 1e-6) & (t.min(1) <= hi[:2] + 1e-6), axis=1)
    return trimesh.Trimesh(mesh.vertices, np.asarray(mesh.faces)[keep], process=False)


def judge(mesh: Any, fem: Any, nu: float, use: np.ndarray, case_of: np.ndarray, pool: np.ndarray, need: float, us: List[np.ndarray], fs: List[np.ndarray],
          fixed_nodes: np.ndarray, collar: Callable[[np.ndarray], np.ndarray], can_look: bool = True, coarser: float = 1.0, surface: Optional[Callable[[int], np.ndarray]] = None) -> Dict[str, Any]:
    """Every place whose factor on the grid stays below `need` (and the weakest one when the grid may hide that it does).

    `use`: 1 / factor of every element, the largest over the load cases, `case_of`: the case it comes from.
    `coarser`: how many times larger the elements are than those the program chose, because the memory was short. `surface(case)`: the largest
    von Mises stress on the surface of every element, when the check has it already.
    {status: ok | weak | peak | unclear, grid_factor (the point), factor (the mean), at_mm, thickness_mm, needed, places, bad_spots: the weakest first}
    """
    from scipy.ndimage import label

    from biotopo.engine.distance import distance
    from biotopo.engine.fem import von_mises

    def mises(c: int) -> np.ndarray:
        if surface is not None:
            return surface(c)
        table, rows = fem.node_stresses(us[c])
        return von_mises(table)[rows].max(1)

    lo = fem.el.min(0) - 1
    cells = tuple((fem.el - lo).T)
    solid = np.zeros(fem.el.max(0) - lo + 2, bool)
    solid[cells] = True
    depth = distance(solid)
    ids = np.flatnonzero(pool)
    top = int(ids[int(np.argmax(use[ids]))])

    def across(i: int) -> float:
        r = 12
        a = np.maximum(fem.el[i] - lo - r, 0)
        box = depth[tuple(slice(int(s), int(s) + 2 * r + 1) for s in a)]
        return _thickness(box, fem.el[i] - lo - a + 0.5)

    def row(status: str, i: int, seen: Optional[Dict[str, Any]] = None, factor: Optional[float] = None) -> Dict[str, Any]:
        at = seen["at"] if seen else fem.exyz[i]
        return {"status": status, "grid_factor": float(min(99.0, 1.0 / max(use[i], 1e-9))), "factor": None if factor is None else float(min(99.0, factor)), "needed": need,
                "at_mm": [round(float(v), 1) for v in at], "thickness_mm": round(seen["thickness"], 2) if seen else round(across(i) * fem.h_geo, 2), "h_mm": round(seen["h"], 3) if seen else None}

    over = pool & (use * need > 1.0)
    if not over.any():
        return confirm(mesh, fem, nu, use, case_of, pool, need, us, fs, fixed_nodes, collar, can_look, across, row, mises, coarser)
    grid = np.zeros(solid.shape, bool)
    grid[tuple(q[over] for q in cells)] = True
    lab, _n = label(grid, structure=np.ones((3, 3, 3), bool))                    # what touches is one place, e.g. the whole edge of a corner
    part = lab[tuple(q[over] for q in cells)]
    hard = np.flatnonzero(over)
    order = np.argsort(-use[hard])
    _p, first = np.unique(part[order], return_index=True)
    every = hard[order[np.sort(first)]]
    places, more = [int(i) for i in every[:MAX_PLACES]], max(0, len(every) - MAX_PLACES)
    if not can_look:
        return {**row("unclear", top), "places": len(places) + more}
    found: List[Dict[str, Any]] = []
    vms: Dict[int, np.ndarray] = {}
    for i in places:
        c, n = int(case_of[i]), across(i)
        if c not in vms:
            vms[c] = mises(c)
        k = int(np.clip(math.ceil(ACROSS / n), 2, 6))
        seen = None
        for reach in (max(4, int(math.ceil(n))), 4):
            seen = look(mesh, fem, nu, us[c], fs[c], i, k, fixed_nodes, min(reach, 14), collar)
            if seen is not None:
                break
        if seen is None:
            found.append(row("unclear", i))
            continue
        factor = vms[c][i] / max(use[i], 1e-300) / max(seen["mean"], 1e-300)
        found.append(row("weak" if factor < need else "peak", i, seen, float(factor)))
        if n < FINE:                                                                                      # the thicker body will be read on a finer grid: the advice has to be enough for that
            found[-1]["finer_point"] = float(min(99.0, vms[c][i] / max(use[i], 1e-300) / max(seen["point"], 1e-300)))
    bad = sorted(found, key=lambda r: (r["status"] != "weak", worst_of(r)))
    return {**bad[0], "bad_spots": [dict(r) for r in bad], "places": len(places) + more, "elements_across": round(across(places[0]), 1)}


def doubt(n: float, coarser: float = 1.0) -> float:
    """How many times larger the stress at a place with `n` elements across may be at the agreed size of reading.

    At a slit, the sharpest corner there is, it grows with the root of the cells: at least one halving is asked for, more when the first grid is very
    coarse. Bending adds what few elements hide. `coarser`: of `judge`; then the grid the program chose has to agree, however fine this one is.
    """
    goal = max(FINE, n * coarser)
    return (max(math.sqrt(2.0), math.sqrt(goal / n)) if n < goal else 1.0) * grid_trust.reserve(n)


def confirm(mesh: Any, fem: Any, nu: float, use: np.ndarray, case_of: np.ndarray, pool: np.ndarray, need: float, us: List[np.ndarray], fs: List[np.ndarray], fixed_nodes: np.ndarray,
            collar: Callable[[np.ndarray], np.ndarray], can_look: bool, across: Callable[[int], float], row: Callable[..., Dict[str, Any]],
            mises: Callable[[int], np.ndarray], coarser: float = 1.0) -> Dict[str, Any]:
    """Every point has the factor on the first grid. Does it also have it on a clearly finer one? `across`, `row`, `mises`: of `judge`.

    Asked are all places where the finer grid may take the reserve away. {..., factor: the lowest point (the mean when that is lower), confirmed_h_mm}
    """
    from biotopo.engine.check_plan import free_memory_gb
    from biotopo.engine.final_check import MIN_H_MM
    from biotopo.engine.memory_room import SHARE

    most = int(np.clip(SHARE * free_memory_gb() * WINDOW_ELEMENTS_PER_GB, 8_000, MAX_ELEMENTS))
    top = int(np.flatnonzero(pool)[int(np.argmax(use[pool]))])
    todo = np.flatnonzero(pool & (use * need * max(doubt(2.0), doubt(2.0, coarser)) > 1.0))
    todo = todo[np.argsort(-use[todo])]
    places: List[int] = []
    left = np.ones(len(todo), bool)
    while left.any():
        i = int(todo[int(np.argmax(left))])
        n = across(i)
        # beside a place that is fine enough or has enough only its close surroundings are settled with it: the thickness read one element further is not another place
        close = use[i] * need * doubt(n, coarser) > 1.0
        if close:
            places.append(i)
        left &= (np.abs(fem.el[todo] - fem.el[i]).max(1) > (AGAIN if close else 3 if n >= FINE else 2)) | (case_of[todo] != case_of[i])
        left[todo == i] = False
    if not places:
        return row("ok", top)
    if not can_look:
        return {**row("unclear", top), "places": len(places), "elements_across": round(across(top), 1)}
    found: List[Dict[str, Any]] = []
    vms: Dict[int, np.ndarray] = {}
    asked, grew = 0, 1.0
    for i in places:                                                                                      # the weakest first
        if asked >= MAX_PLACES and grew <= SETTLED:                                                         # nothing grows: more of the same even surface tells nothing new
            around = np.abs(fem.el - fem.el[i]).max(1) <= 3
            if int((around & pool & (use >= 0.8 * use[i])).sum()) >= EVEN:
                continue
        if asked >= MAX_PLACES and any(r["status"] != "ok" for r in found):                                 # it does not hold: enough is known to say where and why
            break
        if asked >= MAX_WINDOWS:                                                                            # too many to ask them all; when the weakest 40 have settled, the rest has more in hand
            if grew > SETTLED:
                found.append(row("unclear", i))
            break
        asked += 1
        c = int(case_of[i])
        if c not in vms:
            vms[c] = mises(c)
        n, limit = across(i), vms[c][i] / max(use[i], 1e-300)
        wish, seen = int(np.clip(math.ceil(max(min(ACROSS / n, fem.h_geo / MIN_H_MM), coarser - 0.02)), 2, 6)), None
        for k in range(wish, 1, -1) if wish >= coarser - 0.02 else ():
            try:
                seen = look(mesh, fem, nu, us[c], fs[c], i, k, fixed_nodes, AGAIN + 2, collar, read=AGAIN, most=most)
            except MemoryError:
                seen = None
            if seen is not None or (k - 1) * n < min(FINE, wish * n) or k - 1 < coarser - 0.02:                            # a coarser window than this confirms nothing
                break
        if seen is None:
            found.append(row("unclear", i))
            continue
        point, mean = limit / max(seen["point"], 1e-300), limit / max(seen["mean"], 1e-300)
        least = float(min(point, mean))
        here = pool & (case_of == c) & (np.abs(fem.el - fem.el[i]).max(1) <= AGAIN)                         # the window reads this far, so it is compared with the weakest element of the first grid there
        fell = max(1.0, 1.0 / max(float(use[here].max()) * point, 1e-300))                                  # a place that got weaker in the window may be weaker still
        grew = max(grew, fell)
        status = "weak" if mean < need else ("peak" if point < need else "ok")
        if status == "ok":                                                                                 # close: what may still be hidden?
            edges = math.inf if coarser > 1.02 else min(EDGES, fell)                                        # the edges from a grid made coarser by the memory are too rough: 1.27 and 1.6 times were measured on a chair, so its window may only find a fault
            hidden = grid_trust.reserve(n)
            if least < need * max(edges, hidden / fell):                                                    # bending that the first grid hid and the window has not shown yet
                hidden = grid_trust.reserve(n, grid_trust.bending_share(fem, fem.stresses(us[c]), np.array([i]), vms[c], n))
            status = "ok" if least >= need * max(edges, hidden / fell) else "unclear"
        found.append({**row(status, i, {**seen, "at": seen["point_at"]}, least), "mean": float(min(99.0, mean)), "confirmed_h_mm": round(seen["h"], 3)})
    order = {"weak": 0, "peak": 0, "unclear": 1, "ok": 2}
    found.sort(key=lambda r: (order[r["status"]], worst_of(r)))
    bad = [dict(r) for r in found if r["status"] != "ok"]
    return {**found[0], **({"bad_spots": bad} if bad else {}), "places": len(places) if not bad else max(len(bad), 1), "elements_across": round(across(places[0]), 1)}


# ------------------------------------------------------------------------------------------------ which part, and how much thicker
def _sizes(st: Any, s: float) -> Tuple[float, float]:
    """(thickness, width) of a stroke at the share `s` of its length."""
    mix = lambda a, b: (1.0 - s) * float(a) + s * float(b)  # noqa: E731
    r = mix(st.radius_start, st.radius_end)
    if st.kind == "ring":
        r = float(st.radius_end)
    y, z = 2.0 * r * st.flatten_y, 2.0 * r * st.flatten_z
    t = mix(st.thickness_start or st.thickness_end, st.thickness_end or st.thickness_start) if st.thickness_start or st.thickness_end else (z if st.kind == "plate" else min(y, z))
    b = mix(st.width_start or st.width_end, st.width_end or st.width_start) if st.width_start or st.width_end else (y if st.kind == "plate" else max(y, z))
    return t, b


def part_at(spec: Any, at_mm: Any, thickness: float) -> Optional[Tuple[Any, bool]]:
    """(stroke that makes the body at this point, is its own thickness the one that was measured there)."""
    p, best = np.asarray(at_mm, float), None
    for st in getattr(spec, "strokes", None) or []:
        if st.kind not in ("spine", "plate", "ring") or not st.points:
            continue
        q = np.asarray(st.points, float)
        if st.kind == "ring":
            n = q[1] if len(q) > 1 and np.linalg.norm(q[1]) > 0 else np.array([0.0, 0.0, 1.0])
            n = n / np.linalg.norm(n)
            v = p - q[0]
            up = float(v @ n)
            d, s = math.hypot(float(np.linalg.norm(v - up * n)) - float(st.radius_start), up), 0.5
        elif len(q) < 2:
            continue
        else:
            run = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])
            d, s = math.inf, 0.0
            for i in range(len(q) - 1):
                e = q[i + 1] - q[i]
                t = float(np.clip((p - q[i]) @ e / max(float(e @ e), 1e-12), 0.0, 1.0))
                di = float(np.linalg.norm(p - q[i] - t * e))
                if di < d:
                    d, s = di, float((run[i] + t * (run[i + 1] - run[i])) / max(run[-1], 1e-12))
        thin, wide = _sizes(st, s)
        if d > 0.6 * wide + 0.6 * thin:
            continue
        score = abs(math.log(max(thin, 1e-6) / max(thickness, 1e-6))) + d / wide
        if best is None or score < best[0]:
            best = (score, st, 0.6 <= thin / max(thickness, 1e-6) <= 1.6)
    return None if best is None else (best[1], best[2])


def worst_of(spot: Dict[str, Any]) -> float:
    """The factor of the point or of the mean around it, whichever is smaller."""
    return min(float(v) for v in (spot["grid_factor"], spot["factor"]) if v is not None)


def thicker_by(spots: List[Dict[str, Any]]) -> int:
    """How much thicker, in %, so that the points have the factor too: in steps of 5. Stress falls with the square of the thickness
    of a bar in tension and of a plate in bending."""
    def aim(q: Dict[str, Any]) -> float:
        low = worst_of(q)
        fine = low if q.get("confirmed_h_mm") else q.get("finer_point")
        return q["needed"] / max(low if fine is None else min(low, fine / EDGES), 1e-6)

    return max(max(5, 5 * math.ceil((math.sqrt(aim(q)) * 1.03 - 1.0) * 20.0)) for q in spots)


def thickened(st: Any, pct: int) -> Dict[str, Any]:
    d, k = st.model_dump(mode="json", exclude_none=True), 1.0 + pct / 100.0
    if st.kind == "plate" and st.thickness_start is None and st.thickness_end is None:
        d["thickness_start"], d["thickness_end"] = (round(2.0 * r * st.flatten_z * k, 3) for r in (st.radius_start, st.radius_end))
        for key, r in (("width_start", st.radius_start), ("width_end", st.radius_end)):
            d.setdefault(key, round(2.0 * r * st.flatten_y, 3))
        return d
    keys = ("thickness_start", "thickness_end") if st.kind == "plate" else (("radius_end",) if st.kind == "ring" else ("radius_start", "radius_end", "thickness_start", "thickness_end", "width_start", "width_end"))
    for key in keys:
        if d.get(key) is not None:
            d[key] = round(d[key] * k, 3)
    return d


def place_words(spot: Dict[str, Any], bounds: Any) -> Tuple[str, str]:
    """Where it is, for people: the part when it is known, the height in the body, and the point."""
    z, lo, hi = float(spot["at_mm"][2]), float(bounds[0][2]), float(bounds[1][2])
    s = (z - lo) / max(hi - lo, 1e-9)
    pl, en = next(w for top, w in ((0.12, ("przy samym dole", "at the very bottom")), (0.4, ("w dolnej części", "in the lower part")), (0.6, ("w połowie wysokości", "at half height")),
                                   (0.88, ("w górnej części", "in the upper part")), (math.inf, ("przy samej górze", "at the very top"))) if s <= top)
    at = ", ".join(f"{float(v):.0f}" for v in spot["at_mm"])
    name = spot.get("part")
    return (f"{f'część „{name}”, ' if name else ''}{pl}, koło [{at}] mm", f"{f'the part “{name}”, ' if name else ''}{en}, near [{at}] mm")

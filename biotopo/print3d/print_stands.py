"""A stand that is printed together with a part and snapped off afterwards, for parts that have to stand on a rounded tip or on petals.

A joint that clicks comes out right only when it is printed upright. A branch then stands on its rounded tip, and a tip does not hold it. The stand is grown
round the part, on the bed: a plate that reaches under the weight, a soft cup round the tip (a gap of `GAP` mm all round, a few thin bridges across it, open on two sides) and,
for a slender part, two props higher up. No sharp corners, so it peels off the bed with the part and breaks where it should. All lengths in mm, z = 0 is the bed.

How slender is too slender: the free height above the cup against the thickness of the part there. Up to `SLENDER` a printed column stands by itself; above
it the nozzle makes the top sway, so it gets props at about 60% of the height, under the joint. A rule of thumb, not yet proved on a print.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np
from biotopo.engine.cancel import check_cancelled

from biotopo.print3d import grown_seams as gs
from biotopo.print3d import wedge_field

LIFT = 1.2                   # the part hangs this much above the bed: one plate, one layer of air
GAP = 0.45                   # between the stand and the skin; at 0.25 the cups fused with the branch and had to be torn off (print of 2027-01-02)
PLATE, WALL, CUP = 0.8, 1.3, 11.0      # thickness of the plate, wall of the cup, how high the cup reaches above the lowest point
BRIDGE = 0.7                 # diameter of a bridge that is snapped
SLOT = 1.8                   # the cup is open on two sides, so its halves bend away by hand
SLENDER = 6.0
PROP_AT = 0.6
JOINT_ZONE = 34.0            # no prop this close to the top, where the joint is


def _blend(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    h = np.clip(k - np.abs(a - b), 0.0, None) / k
    return np.maximum(a, b) + h * h * h * k / 6.0


def _branch_at(man: mf.Manifold, z: float) -> Optional[Tuple[np.ndarray, float]]:
    """(middle, thickness) of the section at this height."""
    comps = man.slice(float(z)).decompose()
    if not comps:
        return None
    c = max(comps, key=lambda q: float(q.area()))
    b = np.asarray(c.bounds(), dtype=np.float64)
    return 0.5 * (b[:2] + b[2:]), math.sqrt(4.0 * float(c.area()) / math.pi)


def _tube(points: Sequence[Sequence[float]], radii: Sequence[float]) -> mf.Manifold:
    """A soft limb through the points: hulls of balls."""
    balls = [mf.Manifold.sphere(float(r), 20).translate([float(v) for v in p]) for p, r in zip(points, radii)]
    return mf.Manifold.batch_boolean([mf.Manifold.batch_hull([a, b]) for a, b in zip(balls[:-1], balls[1:])], mf.OpType.Add)


def _is_tip(man: mf.Manifold, u: float, v: float, tall: float) -> bool:
    """Is this place the lowest end of a petal or a sepal, seen from the bed: nothing around it comes lower by more than a little, and it is not the vault of a pit."""
    low, seen = tall, 0
    for r in (2.0, 4.0):
        for k in range(8):
            a = math.pi * k / 4.0
            hit = man.ray_cast([u + r * math.cos(a), v + r * math.sin(a), -0.5], [u + r * math.cos(a), v + r * math.sin(a), tall + 6.0])
            if hit:
                low, seen = min(low, float(hit[0].position[2])), seen + 1
    return tall - low < 1.3


def slenderness(man: mf.Manifold) -> Tuple[float, float]:
    """(free height above the cup / thickness there, thickness)."""
    b = np.asarray(man.bounding_box(), dtype=np.float64)
    got = _branch_at(man, b[2] + min(CUP, 0.4 * (b[5] - b[2])))
    d = got[1] if got else 1.0
    return float((b[5] - b[2] - CUP) / max(d, 1e-6)), float(d)


def _cup(tip: mf.Manifold, top: float) -> mf.Manifold:
    """The soft cup round one tip with the plate under it: a field on a small grid."""
    from scipy.spatial import cKDTree

    check_cancelled()
    fb = np.asarray(tip.bounding_box(), dtype=np.float64)
    lo, hi = np.array([fb[0] - 9.0, fb[1] - 9.0, -0.8]), np.array([fb[3] + 9.0, fb[4] + 9.0, top + 1.0])
    h = max(0.35, (float(np.prod(hi - lo)) / 1.6e6) ** (1.0 / 3.0))
    ax = gs._axes(lo, hi, h)
    x, y, z3 = np.meshgrid(*ax, indexing="ij")
    c, n = gs._skin(tip, np.array([*(fb[:2] - 1.0), 0.0]), np.array([*(fb[3:5] + 1.0), top + 2.5]), 0.45)
    p = np.column_stack([x.ravel(), y.ravel(), z3.ravel()])
    far = 12.0                                                           # beyond it there is no cup, and looking for the nearest skin from deep inside a wide tip took minutes
    r, i = cKDTree(c).query(p, workers=2, distance_upper_bound=far)
    near, away = np.isfinite(r), np.full(len(p), far)
    side = np.einsum("ij,ij->i", p[near] - c[i[near]], n[i[near]])
    away[near] = np.where(np.abs(side) > 0.5 * r[near], np.sign(side) * r[near], side)
    away = away.reshape(x.shape).astype(np.float32)                      # outside > 0
    cup = np.minimum(WALL + GAP - away, 0.9 * (top - z3))
    soft = _blend(cup, np.minimum(np.minimum(z3, PLATE - z3) + 0.6, WALL + 5.0 - away), 5.0)
    field = np.minimum(np.minimum(soft, np.minimum(away - GAP, 9.0)), z3)
    return wedge_field.closed(field.astype(np.float32), ax).simplify(0.02) if float(field.max()) > 0.0 else mf.Manifold()      # a tip that only just dips into the height of the cups needs none


def _slot(tip: mf.Manifold, top: float) -> mf.Manifold:
    """Two openings in the wall of the cup, opposite each other, half way between the bridges; round at the bottom."""
    low, high = _branch_at(tip, LIFT + 2.5), _branch_at(tip, top)
    c = (high or low or (np.asarray(tip.bounding_box(), dtype=np.float64).reshape(2, 3).mean(0)[:2], 0.0))[0]
    a = 1.87                                                             # the bridges stand at 0.3, 1.35 and 2.40 radians, counted modulo half a turn
    far = 40.0 * np.array([math.cos(a), math.sin(a)])
    balls = [mf.Manifold.sphere(0.5 * SLOT, 20).translate([*(c + q * far), z]) for q in (-1.0, 1.0) for z in (LIFT + 2.5, top + 3.0)]
    return mf.Manifold.batch_hull(balls)


def build(man: mf.Manifold, petals: bool = False) -> Tuple[mf.Manifold, Dict[str, Any]]:
    """The stand of a part that is already turned the way it goes to print, its lowest point at z = LIFT. `petals`: it stands on the petals of a joint; they are
    held from below only and nothing goes between them. Bridges run into the skin by a quarter of a millimetre, so part and stand are one body in the file."""
    check_cancelled()
    b = np.asarray(man.bounding_box(), dtype=np.float64)
    assert abs(b[2] - LIFT) < 0.02
    weight = np.asarray(gs.to_trimesh(man).center_mass, dtype=np.float64)[:2]
    top = LIFT + (CUP if not petals else 15.0)
    near = man.trim_by_plane([0.0, 0.0, -1.0], -(top + 3.0))
    foot = near.trim_by_plane([0.0, 0.0, -1.0], -(LIFT + 3.0)).project()
    lean, d = slenderness(man)
    # Props first: the plate has to reach under them.
    props: List[mf.Manifold] = []
    feet: List[np.ndarray] = []
    if lean > SLENDER and not petals:
        z = min(LIFT + PROP_AT * (b[5] - LIFT), b[5] - JOINT_ZONE)
        here, above = _branch_at(man, z), _branch_at(man, min(z + 8.0, b[5] - 1.0))
        if here is not None and z > top + 15.0:
            away = here[0] - np.asarray(foot.bounds(), dtype=np.float64).reshape(2, 2).mean(0)      # the way the branch leans: the props stand on that side
            if float(np.linalg.norm(away)) < 1.0:
                away = (above[0] - here[0]) if above is not None and float(np.linalg.norm(above[0] - here[0])) > 0.3 else np.array([1.0, 0.0])
            base = math.atan2(away[1], away[0])
            for turn in (-55.0, 55.0):
                a = base + math.radians(turn)
                out = np.array([math.cos(a), math.sin(a)])
                hit = man.ray_cast([*(here[0] + 60.0 * out), z], [*here[0], z])
                if not hit:
                    continue
                skin = np.asarray(hit[0].position, dtype=np.float64)
                stands = skin[:2] + out * (6.0 + 0.16 * z)
                end = skin + np.array([*(out * (GAP + 1.9)), -1.0])
                middle = np.array([*(0.45 * stands + 0.55 * end[:2] + 1.5 * out), 0.55 * z])
                limb = _tube([[*stands, 1.2], [*stands, 5.0], middle, end], [3.2, 2.8, 2.1, 1.5])
                props += [limb, _tube([end, skin - np.array([*(0.25 * out), 0.0])], [0.5 * BRIDGE, 0.5 * BRIDGE])]
                feet.append(stands)
    discs = [mf.CrossSection.circle(12.0, 48).translate(weight.tolist()), foot.hull().offset(5.0, mf.JoinType.Round, 2.0, 48), *(mf.CrossSection.circle(8.0, 40).translate(f.tolist()) for f in feet)]
    plate = mf.CrossSection.batch_hull(discs)
    fb = np.asarray(foot.bounds() if petals else near.project().bounds(), dtype=np.float64)
    bodies: List[mf.Manifold] = []
    bridges: List[mf.Manifold] = []
    for tip in [] if petals else near.decompose():                       # every tip that comes down here has a cup of its own: one grid over all of them would be slow and coarse
        if float(tip.volume()) < 1.0:
            continue
        bodies.append(_cup(tip, top) - _slot(tip, top))
        for level, start in ((LIFT + 2.2, 0.3), (LIFT + 5.5, 1.35), (LIFT + CUP - 2.0, 0.3)):
            mid = _branch_at(tip, level)
            for k in range(3):
                a = start + 2.0 * math.pi * k / 3.0
                out = np.array([math.cos(a), math.sin(a)])
                hit = tip.ray_cast([*(mid[0] + 40.0 * out), level], [*mid[0], level]) if mid else None
                if hit:
                    q = np.asarray(hit[0].position, dtype=np.float64)
                    bridges.append(_tube([q + [*(0.9 * out), 0.0], q - [*(0.3 * out), 0.0]], [0.5 * BRIDGE] * 2))
    # Pins under everything that starts in the air close to the bed: the tip itself, or the tips of the petals.
    # Never in the socket: a dot left on a wall of the wedge spoils the click (print of 2027-01-01). Of a joint that looks down only the very tips are held, from below; the
    # vaults between the petals carry themselves.
    step, reach = 2.3, (1.6 if not petals else 14.0)
    held: List[Tuple[float, float, float]] = []
    for gx, u in enumerate(np.arange(fb[0], fb[2] + step, step)):
        for v in np.arange(fb[1], fb[3] + step, step) + (0.5 * step if gx % 2 else 0.0):
            hit = man.ray_cast([u, v, -0.5], [u, v, LIFT + reach])
            if hit and hit[0].normal[2] < -0.78:
                tall = float(hit[0].position[2])
                if petals and not _is_tip(man, u, v, tall):
                    continue
                held.append((float(u), float(v), tall))
                thick = 0.5 * BRIDGE if tall < 3.0 else 0.5 * BRIDGE + 0.45
                bridges.append(mf.Manifold.cylinder(tall - 0.8, thick, thick, 12).translate([u, v, 0.1]) + mf.Manifold.cylinder(1.4, thick, 0.45 * BRIDGE, 12).translate([u, v, tall - 1.15]))
    flat = mf.Manifold.extrude(plate, 0.4) + mf.Manifold.extrude(plate.offset(-0.4, mf.JoinType.Round, 2.0, 40), PLATE)      # its edge is stepped back a little: easy to lift
    pieces = [flat, *props, *bridges, *(q for q in bodies if not q.is_empty())]
    stand = mf.Manifold.batch_boolean(pieces, mf.OpType.Add).trim_by_plane([0.0, 0.0, 1.0], 0.0)
    stand = max(stand.decompose(), key=lambda q: float(q.volume()))        # crumbs of the cup where the tip leans
    return stand, {"slender": round(lean, 1), "props": len(feet), "bridges": len(bridges), **({"held": len(held)} if petals else {}), "plate_cm2": round(float(plate.area()) / 100.0, 1), "added_g": round(float((stand - man).volume()) * 1.24e-3, 1)}

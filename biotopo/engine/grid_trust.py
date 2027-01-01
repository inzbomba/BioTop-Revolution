"""How far a safety factor from a coarse grid can be trusted.

Elements that the surface cuts carry their stiffness spread over the whole element. A wall in bending then acts stiffer than
it is: its second moment of area t^3/12 grows on average by t h^2/6, so with n elements across the stress reads too low by
about 2/n^2; the shear locking of the elements adds a little. Measured on cantilevers turned by 0, 20 and 45 degrees and
shifted against the grid (tests/test_v16_surface_stress.py), the hand calculation is never further above the program than

    1 + ERROR / n^2        (n = 2: 1.56, n = 3: 1.25, n = 4: 1.14, n = 6: 1.06)

Plain tension and compression have no such error, so only the bending part of the stress is enlarged. "Holds" is said only
when the factor covers this; otherwise the answer is "undecided" with the grid that would decide it.

The deflection of such cantilevers (four sections, 1.5 to 8 elements across) is too small by more: by hand it is never above

    1 + DEFLECTION_ERROR / n^2   (measured, n = 2: 1.93, n = 3: 1.42, n = 4: 1.23, n = 5: 1.17)   times the computed one.

From FINE elements across on that is 11% at most and nothing is said about it.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Tuple

import numpy as np

from biotopo.notices import pl_num

ERROR = 2.25
DEFLECTION_ERROR = 4.5
FINE = 6.0
STEPS = (0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 2.75, 3.0, 3.5, 4.0, 4.5, 5.0, 6.0, 8.0, 10.0)            # answers of `wall_elements_at`


def reserve(per_wall: float, bending: float = 1.0, error: float = ERROR) -> float:
    """How many times larger the real stress (with DEFLECTION_ERROR: the real deflection) may be than the computed one."""
    return 1.0 + max(0.0, min(1.0, bending)) * error / max(per_wall, 0.75) ** 2


def deflection_reserve(mesh: Any, h: float, max_elements: int, fem: Any, stress: np.ndarray, surface: np.ndarray) -> Tuple[float, float]:
    """(how many times larger the real deflection may be, elements across the parts that bend); 1.0 on a fine grid.

    The deflection comes from the places that hold the strain energy, so the elements with the larger half of it are asked.
    `stress`, `surface`: as in `bending_share`, for the load case with the largest deflection.
    """
    density = np.square(surface) / np.maximum(fem.E_elem, 1e-12)
    order = np.argsort(-density)
    energy = np.cumsum(density[order] * fem.frac[order])
    if not energy[-1] > 0.0:
        return 1.0, FINE
    at = order[:int(np.searchsorted(energy, 0.5 * energy[-1])) + 1]
    across = wall_elements_at(mesh, h, max_elements, fem.exyz[at], enough=FINE)
    if across >= FINE:
        return 1.0, across
    more = reserve(across, bending_share(fem, stress, at, surface, across), DEFLECTION_ERROR)
    return (more if more >= 1.1 else 1.0), across


def bending_share(fem: Any, stress: np.ndarray, at: np.ndarray, surface: np.ndarray, per_wall: float) -> float:
    """Part of the surface stress at the elements `at` that comes from bending (0 = plain tension or compression, 1 = pure bending).

    `stress`: mean stresses of the elements, `surface`: von Mises stress on the surface, both of every element. The stress
    averaged over the thickness of the wall is what tension leaves; bending cancels out in it.
    """
    from scipy.ndimage import uniform_filter

    from biotopo.engine.fem import von_mises

    if per_wall >= 6.0:                                                        # the grid hides 6% at most: not worth the work
        return 1.0
    lo = fem.el.min(0)
    ijk = tuple((fem.el - lo).T)
    size = 2 * int(math.ceil(per_wall)) + 1                                    # from the outer element through the whole wall
    g = np.zeros(fem.el.max(0) - lo + 1, np.float32)
    pick = tuple(q[at] for q in ijk)

    def mean(values: np.ndarray) -> np.ndarray:
        g[ijk] = values
        return uniform_filter(g, size, mode="constant")[pick].astype(np.float64)

    fill = np.maximum(mean(fem.frac), 1e-9)
    plain = von_mises(np.stack([mean(stress[:, c] * fem.frac) / fill for c in range(6)], 1))
    return float(np.clip(1.0 - np.median(plain / np.maximum(surface[at], 1e-300)), 0.0, 1.0))


def wall_elements_at(mesh: Any, h: float, max_elements: int, points: np.ndarray, enough: float = STEPS[-1]) -> float:
    """Elements of size h across the wall or bar at `points` (the stressed places): the median, at most `enough` (one of STEPS).

    A place is d thick when a ball of diameter d that fits into the body reaches it (corners beside the ball count with it).
    """
    from biotopo.engine.distance import distance

    from biotopo.engine.final_check import _grid_for, _voxelize

    box = float(np.prod(np.maximum(np.asarray(mesh.extents, float), h)))
    h0 = float(np.clip(h / 4.0, (box / (60.0 * max_elements)) ** (1.0 / 3.0), h))
    lo, shape = _grid_for(mesh.bounds, h0)
    solid, _odd = _voxelize(mesh, h0, lo, shape)
    if not solid.any():
        return STEPS[0]
    depth = distance(solid) * h0 - (0.25 * h0 if h0 > h / 3.0 else 0.0)
    at = tuple(np.clip(np.floor((np.asarray(points, float) - lo) / h0).astype(np.int64), 0, np.asarray(shape) - 1).T)

    def thick(d: float) -> bool:
        core = depth >= 0.5 * d
        return bool(core.any() and np.median(distance(~core)[at]) * h0 <= 0.75 * d + 0.5 * h0 + 0.5 * h)

    if enough < STEPS[-1] and thick(enough * h):
        return enough
    low, high = 0, STEPS.index(enough) + (enough == STEPS[-1])               # STEPS[low] holds (or is the least answer), STEPS[high] does not
    while high - low > 1:
        mid = (low + high) // 2
        low, high = (mid, high) if thick(STEPS[mid] * h) else (low, mid)
    return STEPS[low]


def judge(factor: float, need: float, per_wall: float, bend: float) -> Dict[str, Any]:
    """Does `factor` stay above `need` when the grid hides as much stress as it may?"""
    more = reserve(per_wall, bend)
    return {"factor": round(factor, 3), "needed": need, "elements_per_wall": per_wall, "bending_share": round(bend, 2),
            "stress_may_be_higher_pct": round(100.0 * (more - 1.0)), "ok": bool(factor >= need * more)}


def finer(row: Dict[str, Any], h: float) -> float:
    """Grid size [mm] that should decide it. On it the factor will come out lower: most of the hidden stress shows up then."""
    likely = float(row["factor"]) / (1.0 + 0.007 * float(row["stress_may_be_higher_pct"]))
    room = max(likely / float(row["needed"]) - 1.0, 0.04)
    across = min(8.0, 1.05 * math.sqrt(max(float(row["bending_share"]), 0.3) * ERROR / room))
    return h * min(0.8, float(row["elements_per_wall"]) / across)


def words(row: Dict[str, Any], h: float, smallest: float) -> Tuple[str, str]:
    """Reason and cure for the sentence of the verdict. `smallest`: the finest grid that the element limit allows [mm]."""
    n, pct, wish = f"{row['elements_per_wall']:g}", f"{row['stress_may_be_higher_pct']}", finer(row, h)
    whole = float(row["elements_per_wall"])
    cells = "oczko" if whole == 1.0 else ("oczek" if whole >= 5.0 else "oczka")
    if wish >= smallest:
        hh = f"{math.floor(wish * 100.0) / 100.0:.2f}"
        cure = (f"sprawdź jeszcze raz z h_mm = {pl_num(hh)}", f"check again with h_mm = {hh}")
    else:
        more = max(5, math.ceil(100.0 * (math.sqrt(float(row["needed"]) * (1.0 + row["stress_may_be_higher_pct"] / 100.0) / float(row["factor"])) - 1.0) / 5.0) * 5)
        cure = (f"pogrub to miejsce o ok. {more}% albo zmniejsz obciążenie", f"make this place about {more}% thicker or reduce the load")
    return (f"siatka jest za rzadka, żeby to potwierdzić (na grubość wypada ok. {pl_num(n)} {cells}, prawdziwe naprężenie może być o {pct}% większe): {cure[0]}",
            f"the grid is too coarse to confirm it (about {n} cells across, the real stress may be {pct}% higher): {cure[1]}")

"""Edges of the seams that lie on the bed of the printer: a small chamfer, so that the squeezed first layer and what is left of a brim do not keep the parts apart.

Only edges that face the neighbouring part are touched, on the side on which `bed_layout` lays the part. The bevel is made of steps of 0.1 mm,
finer than a layer of the print. All lengths in mm.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple

import manifold3d as mf
import numpy as np

from biotopo.print3d import split_check as sc

BEVEL = 0.4                  # height and width: one or two first layers, and about as much as a squashed first layer bulges out
STEP = 0.1
MOST = 0.35                  # share of what stands on the bed near the seam that a bevel may take; beyond it the part would lose its footing


def ease(parts: Sequence[mf.Manifold], layout: Dict[str, Any], pairs: Sequence[Sequence[int]], gap: float, bevel: float = BEVEL) -> Tuple[List[mf.Manifold], float, List[int]]:
    """(parts with eased edges, material taken in mm3, numbers of the parts touched). `pairs`: parts that share a seam, numbered from 1."""
    out = list(parts)
    turn = {p["part_id"]: np.asarray(p["matrix"], dtype=np.float64) for q in layout["plates"] for p in q["parts"]}
    beside: Dict[int, set] = {}
    for a, b in pairs:
        beside.setdefault(int(a), set()).add(int(b))
        beside.setdefault(int(b), set()).add(int(a))
    taken, touched = 0.0, []
    for i, m in turn.items():
        if i not in beside:
            continue
        cutter = _cutter(parts[i - 1], [parts[j - 1] for j in sorted(beside[i])], m, gap, bevel)
        if cutter is None:
            continue
        got = parts[i - 1] - cutter
        lost = float(parts[i - 1].volume()) - float(got.volume())
        whole = sc.solids(got)
        if len(whole) > 1 and len(sc.solids(parts[i - 1])) == 1 and sum(float(w.volume()) for w in whole) - max(float(w.volume()) for w in whole) < 0.5:
            got = max(whole, key=lambda w: float(w.volume())) if len(got.decompose()) == len(whole) else got      # a crumb cut loose from a ragged edge
            lost = float(parts[i - 1].volume()) - float(got.volume())
        if got.status() != mf.Error.NoError or len(sc.solids(got)) != len(sc.solids(parts[i - 1])) or lost <= 0.0:
            continue
        out[i - 1] = got
        taken += lost
        touched.append(i)
    return out, taken, sorted(touched)


def _cutter(part: mf.Manifold, others: Sequence[mf.Manifold], m: np.ndarray, gap: float, bevel: float) -> Any:
    """What to take from the part, in the world, or None when no seam of it lies on the bed. `m`: world -> bed, the bed at z = 0."""
    a = part.transform(m.tolist())
    b = sc.box(a)
    # Only a thin slice above and below the bed matters.
    slab = mf.Manifold.cube([float(b[3] - b[0]) + 4.0, float(b[4] - b[1]) + 4.0, 3.0]).translate([float(b[0]) - 2.0, float(b[1]) - 2.0, -1.5])
    near = [q for q in (o.transform(m.tolist()) ^ slab for o in others) if not q.is_empty()]
    if not near:
        return None
    low = a ^ slab
    under = [q.slice(-gap - 0.15) for q in near]                         # a neighbour below the bed: the cut itself lies on it
    steps, whole, away = [], 0.0, 0.0
    for k in range(int(round(bevel / STEP))):
        z = (k + 0.5) * STEP
        deep = bevel - z
        here = low.slice(z)
        if float(here.area()) < 0.5:
            if k == 0:                                                    # it stands on an edge: nothing to spare there
                return None
            continue
        facing = mf.CrossSection.batch_boolean([q.slice(z) for q in near] + under, mf.OpType.Add).offset(1.5 * gap + 0.45 + deep, mf.JoinType.Round, 2.0, 16)
        rim = here - here.offset(-deep, mf.JoinType.Round, 2.0, 16)
        if float((rim ^ facing).area()) < 0.02:
            continue
        strip = ((here.offset(0.06, mf.JoinType.Round, 2.0, 16) - here.offset(-deep, mf.JoinType.Round, 2.0, 16)) ^ facing).simplify(0.01)      # its outer side stays clear of the skin
        if k == 0:
            whole, away = float((here ^ facing.offset(3.0)).area()), float((rim ^ facing).area())
        steps.append(strip.extrude(0.2 + (k + 1) * STEP).translate([0.0, 0.0, -0.2]))      # all of them start below the bed: no two faces in one plane
    if not steps or away > MOST * max(whole, 1e-9):
        return None
    r = m[:, :3]
    back = np.column_stack([r.T, -r.T @ m[:, 3]])
    return mf.Manifold.batch_boolean(steps, mf.OpType.Add).transform(back.tolist())

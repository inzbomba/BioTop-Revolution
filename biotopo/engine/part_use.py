"""The smallest factor of every part of the body, from the check of the finished body: which part is too weak, and which has much to spare.

Every element of the grid belongs to the one part (rod, plate, ring) whose section covers it best, so at a joint only the part that makes
the joint is told. Elements that no part covers (panels made of zones) are left to the general verdict. This changes no number of the check.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence

import numpy as np

COVERS = 1.5                   # of the half section: rods are smooth curves between their points and joints are rounded


def _reach(st: Any, p: np.ndarray, slack: float) -> tuple:
    """(how far from the axis in half sections, share of the length) of the points `p`."""
    from biotopo.engine.spot_zoom import _sizes

    q = np.asarray(st.points, float)
    best, share = np.full(len(p), math.inf), np.zeros(len(p))
    if st.kind == "ring":
        n = q[1] if len(q) > 1 and np.linalg.norm(q[1]) > 0 else np.array([0.0, 0.0, 1.0])
        n = n / np.linalg.norm(n)
        v = p - q[0]
        up = v @ n
        d = np.hypot(np.linalg.norm(v - up[:, None] * n, axis=1) - float(st.radius_start), up)
        return d / (float(st.radius_end) + slack), np.full(len(p), 0.5)
    run = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])
    for i in range(len(q) - 1):
        e, ln = q[i + 1] - q[i], run[i + 1] - run[i]
        if ln < 1e-9:
            continue
        v = p - q[i]
        t = np.clip(v @ e / ln ** 2, 0.0, 1.0)
        s = (run[i] + t * ln) / run[-1]
        thin, wide = (a + s * (b - a) for a, b in zip(_sizes(st, 0.0), _sizes(st, 1.0)))
        off = v - t[:, None] * e
        if st.kind == "plate":
            along = e / ln
            n = np.asarray(st.plane_normal if st.plane_normal is not None else (0.0, 0.0, 1.0), float)
            n = n - (n @ along) * along
            n = n / max(float(np.linalg.norm(n)), 1e-9)
            up, side = np.abs(off @ n), np.linalg.norm(off - (off @ n)[:, None] * n, axis=1)
            d = np.maximum(up / (0.5 * thin + slack), side / (0.5 * wide + slack))
        else:
            d = np.linalg.norm(off, axis=1) / (0.5 * np.sqrt(thin * wide) + slack)
        near = d < best
        best[near], share[near] = d[near], s[near]
    return best, share


def part_use(spec: Any, at: np.ndarray, use: np.ndarray, pool: np.ndarray, h: float, case_of: np.ndarray, names: Sequence[str]) -> List[Dict[str, Any]]:
    """[{part, factor, share, at_mm, case}] with the weakest first. `use`: 1 / factor of every element, the largest over the load cases; `pool`: the elements the verdict reads."""
    strokes = [st for st in getattr(spec, "strokes", None) or [] if st.kind in ("spine", "plate", "ring") and (st.kind == "ring" and st.points or len(st.points) > 1)]
    best, owner, share = np.full(len(at), COVERS), np.full(len(at), -1, np.int32), np.zeros(len(at), np.float32)
    for i, st in enumerate(strokes):
        q = np.asarray(st.points, float)
        big = max(float(v or 0.0) for v in (2.0 * st.radius_start, 2.0 * st.radius_end, st.width_start, st.width_end, st.thickness_start, st.thickness_end)) + 2.0 * h
        if st.kind == "ring":
            lo, hi = q[0] - big, q[0] + big
        else:
            lo, hi = q.min(0) - big, q.max(0) + big
        ids = np.flatnonzero(((at >= lo) & (at <= hi)).all(1) & pool)
        if not len(ids):
            continue
        d, s = _reach(st, at[ids], 0.5 * h)
        won = d < best[ids]
        best[ids[won]], owner[ids[won]], share[ids[won]] = d[won], i, s[won]
    rows = []
    for i, st in enumerate(strokes):
        ids = np.flatnonzero(owner == i)
        if len(ids) < 3:
            continue
        top = int(ids[np.argmax(use[ids])])
        rows.append({"part": st.name, "factor": round(float(min(99.0, 1.0 / max(use[top], 1e-9))), 3), "share": round(float(share[top]), 2),
                     "at_mm": [round(float(v), 1) for v in at[top]], "case": str(names[int(case_of[top])]) if len(names) else ""})
    return sorted(rows, key=lambda r: r["factor"])

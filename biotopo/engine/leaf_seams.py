"""Two plates that make one leaf: they meet along a seam, and the round corners at its end leave a notch between them.

Why (30 December 2026, a carport from a real AI at 1:20): both halves of the leaf had `corner_mm` 60, so where the leaf sits on its stalk there was a hole
of about 1 × 0.7 m that nobody drew. An open notch, as in a heart-shaped leaf, is a form and stays, only its sharp
slit is filled, so that water and cracks do not start there. One over which a limb passes is a hole and gets closed.
"""

from __future__ import annotations

from typing import Any, List, Sequence, Tuple

import numpy as np

from biotopo.models import BionicSpec, OrganicStroke

NAME = "zakladka_"
LEFT, OPEN = 0.18, 0.5                                               # how deep the dent stays, as a share of the corner: where a limb closes it, and where it is an open notch


def _side(a: Any, b: Any) -> float:
    """+1 or -1: the long side of plate `a` along which plate `b` lies; 0 when they do not meet."""
    s = np.linspace(0.3, 0.7, 7) * a.long
    wide = np.interp(s, a.cum, a.hw)
    for side in (1.0, -1.0):
        q = b.flat(a.space(np.c_[s, side * wide, np.zeros(7)]))
        across = np.interp(q[:, 0], b.cum, b.hw) - np.abs(q[:, 1])       # how far the edge of `a` reaches into `b`, its round corners left out
        if (np.abs(q[:, 2]) < 2.5 * (a.ht + b.ht)).all() and (across > -1.5 * (a.ht + b.ht)).all() and (across < 0.5 * np.interp(q[:, 0], b.cum, b.hw)).all():
            return side
    return 0.0


def _crossed(spec: BionicSpec, a: Any, b: Any, corner: np.ndarray, size: float) -> bool:
    """Does a limb pass over or under the notch, near enough to close it for the eye and for the rain?"""
    from biotopo.engine.flowing import _bar, _curve, _radii

    for st in spec.strokes:
        if _bar(st):
            p = _curve(st.points, 8)
            q, r = a.flat(p), _radii(st, len(p))
            near = np.abs(q[:, 2]) < 0.6 * size + r
            open_ = (a.inside(q)[0] < 0.3 * r) & (b.inside(b.flat(p))[0] < 0.3 * r)
            if (near & open_ & (np.hypot(*(q[:, :2] - corner).T) < size)).any():
                return True
    return False


def _corner(sh: Any) -> float:
    return min(float(sh.st.corner_mm or 0.0), float(sh.hw.min()), 0.5 * sh.long)


def close(spec: BionicSpec, plates: Sequence[Any]) -> Tuple[BionicSpec, List[str]]:
    """(the project with such holes closed, names of the plates). A patch lies in the plane of its own plate, so the seam keeps its ridge."""
    there, more, named = {st.name for st in spec.strokes}, [], []
    plates = [sh for sh in plates if not sh.name.startswith(NAME)]
    for i, a in enumerate(plates):
        for b in plates[i + 1:]:
            pair = (_side(a, b), _side(b, a))
            if not all(pair) or a.st.flat_top or b.st.flat_top:
                continue
            for end in (0, 1):
                crossed = False
                for sh, other, side in ((a, b, pair[0]), (b, a, pair[1])):
                    at = np.array([end * sh.long, side * float(sh.hw[-1 if end else 0])])
                    crossed |= _crossed(spec, sh, other, at, 1.1 * _corner(sh))
                for sh, side in ((a, pair[0]), (b, pair[1])):
                    round_ = _corner(sh)
                    name = f"{NAME}{sh.name}_{end + 1}"
                    if round_ <= 2.0 * sh.ht or name in there:
                        continue
                    s = np.linspace((LEFT if crossed else OPEN) * round_, 1.25 * round_, 4)
                    s = sh.long - s if end else s
                    wide = 1.05 * round_
                    u = side * (np.interp(s, sh.cum, sh.hw) - 0.5 * wide)
                    t = float((sh.st.thickness_end if end else sh.st.thickness_start) or 2.0 * sh.ht)
                    n = sh.v.mean(0) / np.linalg.norm(sh.v.mean(0))
                    more.append(OrganicStroke(name=name, kind="plate", points=[tuple(round(float(v), 3) for v in p) for p in sh.space(np.c_[s, u, np.zeros(4)])], width_start=round(wide, 2), width_end=round(wide, 2),
                                              thickness_start=round(t, 3), thickness_end=round(t, 3), plane_normal=tuple(round(float(v), 4) for v in n), group=sh.st.group))
                    named.append(sh.name)
    if not more:
        return spec, []
    out = spec.model_copy(deep=True)
    out.strokes = [*out.strokes, *more]
    return out, list(dict.fromkeys(named))

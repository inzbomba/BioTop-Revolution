"""Plates on a wall and other places held by screws: they grow like the rest of the form, flat only where they touch.

Why (30 December 2026, a shelf from a real AI, imagination 70%): the limbs were good, and each of them ended on a rectangular board with two screws.
Here such a plate gets the outline of a leaf, the limb widens towards it like a root, and the wall itself is told to the program, so that the face
that touches stays exactly flat. The screws keep their places. Whoever asks for straight plates gets them.
"""

from __future__ import annotations

import re
from typing import Any, List, Optional, Sequence, Tuple

import numpy as np

from biotopo.models import BionicSpec, FunctionalZone, OrganicStroke

ROOT, WALL = "nasada_", "za licem: "                                 # the names that sketches from forces use for the same things (`force_sketch`)
SOFT = 0.2                                                           # an edge turned by this little is only drawn smoothly
WIDER = 1.8                                                          # a limb at its plate, in its own radii
DISH = 0.5                                                           # plates are drawn a little hollow, by up to 0.42 of half their thickness: so much of them goes into the wall and is cut off flat
STRAIGHT = re.compile(r"prostok[aą]t|k[aą]t\w*\s+prost|prost\w*\s+(?:k[aą]t|p[lł]yt|kraw[eę]d|brzeg|desk)|kanciast|kwadratow|rectang|\bsquare|straight\s+(?:edge|plate|corner|side)|right[\s-]angle", re.I)


def straight_asked(words: Optional[str]) -> bool:
    return bool(STRAIGHT.search(words or ""))


def _screws(spec: BionicSpec, sh: Any) -> List[Tuple[FunctionalZone, np.ndarray]]:
    """(anchor, its place in the plan of the plate) for those that hold this plate."""
    out = []
    for z in spec.zones:
        if z.role == "anchor":
            a = sh.flat(np.asarray(z.center, float)[None])[0]
            if abs(a[2]) <= sh.ht + 0.6 * float(z.height) and float(sh.inside(a[None])[0][0]) > 0.0:
                out.append((z, a))
    return out


def _front(spec: BionicSpec, sh: Any) -> float:
    """+1 or -1: the side of the plate on which the thing lies; the other one touches the wall."""
    v = np.concatenate([sh.flat(np.asarray(s.points, float))[:, 2] for s in spec.strokes if s is not sh.st and s.kind in ("spine", "plate") and len(s.points) > 1] or [np.ones(1)])
    return 1.0 if float(np.mean(v)) >= 0.0 else -1.0


def _leaf(sh: Any, screws: Sequence[Tuple[FunctionalZone, np.ndarray]], front: float) -> Optional[OrganicStroke]:
    """The plate with round ends, as round as the screws allow."""
    from biotopo.engine.flowing import Sheet

    st, narrow = sh.st, float(min(sh.st.width_start, sh.st.width_end or sh.st.width_start))
    if float(st.corner_mm or 0.0) >= 0.4 * narrow and st.edge_curl_mm:
        return None
    n = np.asarray(st.plane_normal if st.plane_normal is not None else (0.0, 0.0, 1.0), float)
    way = 1.0 if float(front * sh.v.mean(0) @ n) >= 0.0 else -1.0
    for share in (0.5, 0.42, 0.34, 0.26, 0.18):
        new = st.model_copy(update={"corner_mm": round(max(share * float(max(sh.st.width_start, sh.st.width_end or 0.0)), float(st.corner_mm or 0.0)), 2), "edge_curl_mm": st.edge_curl_mm or SOFT * way}, deep=True)
        plan = Sheet(new)
        if all(float(plan.inside(a[None])[0][0]) >= 1.05 * float(z.radius) for z, a in screws):
            return new
    return None


def _root(st: OrganicStroke, end: int, sh: Any, screws: Sequence[Tuple[FunctionalZone, np.ndarray]], front: float, wall: bool) -> List[OrganicStroke]:
    """The limb widened towards its plate: a long soft cone, and under it a low swelling of the plate itself, like the collar of a bough."""
    from biotopo.engine.flowing import _along, _curve

    p = _curve(st.points, 12)
    r = np.linspace(float(st.radius_start), float(st.radius_end), len(p))
    if end:
        p, r = p[::-1], r[::-1]
    a, own = sh.flat(p[0][None])[0], float(r[0])
    off = front * float(a[2])
    d = float(sh.inside(a[None])[0][0])
    if not -sh.ht <= off <= sh.ht + 2.5 * own or d < 0.3 * own:
        return []
    free = min([1e9, *(float(np.hypot(*(a[:2] - b[:2]))) - 1.2 * float(z.radius) for z, b in screws)])      # the head of a screw needs its flat place
    wide = min(WIDER * own, 0.95 * d + 0.3 * own, free, 1e9 if wall else off + sh.ht)
    s, name = _along(p), f"{ROOT}{st.name}{'_k' if end else ''}"
    out = []
    if wide > 1.2 * own and s[-1] > 3.0 * wide:
        long = min(5.0 * wide, 0.5 * float(s[-1]))
        t = np.linspace(0.0, long, 5)
        q = np.stack([np.interp(t, s, p[:, c]) for c in range(3)], 1)
        out.append(OrganicStroke(name=f"{name}_1", kind="spine", points=[tuple(round(float(v), 2) for v in x) for x in q], radius_start=round(wide, 2), radius_end=round(float(np.interp(long, s, r)), 2), group=st.group))
    reach, across = min(2.2 * own + 0.4 * d, free, 0.4 * sh.long), 2.0 * min(0.9 * d + 0.2 * own, 2.4 * own, free)
    if wall and reach > 1.5 * own and across > 2.0 * own:
        way = 1.0 if a[0] < 0.5 * sh.long else -1.0                  # towards the middle of the plate; the other way it ends before the edge
        x = np.array([a[0] - way * min(0.5 * reach, max(d - own, 0.0)), a[0], a[0] + way * reach])
        q = sh.space(np.c_[x, np.full(3, a[1]), np.zeros(3)])
        high = 2.0 * (sh.ht + 0.75 * own)
        n = sh.v.mean(0)
        out.append(OrganicStroke(name=f"{name}_2", kind="spine", points=[tuple(round(float(v), 2) for v in y) for y in q], radius_start=round(0.5 * across, 2), radius_end=round(0.4 * across, 2),
                                 width_start=round(across, 2), width_end=round(0.7 * across, 2), thickness_start=round(high, 2), thickness_end=round(2.0 * sh.ht, 2), plane_normal=tuple(round(float(v), 4) for v in n / np.linalg.norm(n)), group=st.group))
    return out


def _behind(spec: BionicSpec, plates: Sequence[Tuple[Any, float]]) -> List[FunctionalZone]:
    """The walls themselves as places where nothing may be, one for every face on which plates lie."""
    faces: dict = {}
    for sh, front in plates:
        v = front * sh.v.mean(0)
        k = int(np.argmax(np.abs(v)))
        if abs(float(v[k])) < 0.999 or float(np.ptp(sh.p[:, k])) > 0.5:
            continue                                                 # a slanting face: the roots are kept in front of it instead
        side = float(np.sign(v[k]))
        faces.setdefault((k, side, round(float(sh.p[:, k].mean()) - side * sh.ht, 1)), []).append(sh)
    out = []
    size = float(max(spec.bounding_box_mm))
    for (k, side, at), some in faces.items():
        beyond = [st.name for st in spec.strokes if st.kind != "cutout" and st.points and st not in [q.st for q in some] and (side * (np.asarray(st.points, float)[:, k] - at) < -0.01 * size).any()]
        if beyond or any(z.role == "keep_out" and abs(float(z.center[k]) - at) < 0.2 * size and z.name.startswith(WALL.strip()[:8]) for z in spec.zones):
            continue                                                 # it is no wall when the thing goes on behind it; or the wall is told already
        box = np.array([np.r_[q.space(np.c_[q.edge, np.zeros(len(q.edge))]).min(0), q.space(np.c_[q.edge, np.zeros(len(q.edge))]).max(0)] for q in some])
        lo, hi = box[:, :3].min(0), box[:, 3:].max(0)
        deep = max(0.6 * max(q.wide for q in some), 6.0 * some[0].ht)
        mid, half = 0.5 * (lo + hi), 0.5 * (hi - lo) + 0.6 * max(q.wide for q in some)
        mid[k], half[k] = at - side * 0.5 * deep, 0.5 * deep
        out.append(FunctionalZone(name=f"{WALL}{some[0].name}", role="keep_out", shape="box", center=tuple(round(float(v), 3) for v in mid), radius=round(float(half[0]), 3), hole_radius=round(float(half[1]), 3), height=round(float(2.0 * half[2]), 3)))
    return out


def soften(spec: BionicSpec) -> Tuple[BionicSpec, List[str]]:
    """(the project with soft plates at the wall, their names). The limbs get their wide roots at the end, when they lie where they should (`with_roots`)."""
    from biotopo.engine.flowing import Sheet, sheets

    mine = []
    for sh in sheets(spec):
        st = sh.st
        if st.flat_top or not st.width_start or not (st.thickness_start or st.thickness_end) or st.surface_pressure_kpa or sh.long < 2.0 * sh.ht:
            continue
        screws = _screws(spec, sh)
        if screws:
            front = _front(spec, sh)
            new = _leaf(sh, screws, front)
            if new is not None:
                mine.append((Sheet(new), front))
    if not mine:
        return spec, []
    out = spec.model_copy(deep=True)
    fresh = {sh.name: sh.st for sh, _f in mine}
    out.strokes = [fresh.get(st.name, st) for st in out.strokes]
    walls = _behind(out, mine)
    out.zones = [*out.zones, *walls]
    for sh, front in mine:
        if _wall_of(walls, sh):                                      # its hollow back goes into the wall, which cuts it exactly flat
            deep, plate = 2.0 * DISH * sh.ht, fresh[sh.name]
            v = front * sh.v.mean(0) / np.linalg.norm(sh.v.mean(0))
            plate.points = [tuple(round(float(c), 3) for c in np.asarray(q, float) - 0.5 * deep * v) for q in plate.points]
            plate.thickness_start, plate.thickness_end = (round(float(t) + deep, 3) for t in (plate.thickness_start or plate.thickness_end, plate.thickness_end or plate.thickness_start))
    return out, list(fresh)


def _wall_of(walls: Sequence[FunctionalZone], sh: Any) -> bool:
    k = int(np.argmax(np.abs(sh.v.mean(0))))
    return any(abs(float(z.center[k]) - float(sh.p[:, k].mean())) < 1.5 * (float(z.radius), float(z.hole_radius), 0.5 * float(z.height))[k] + 2.0 * sh.ht for z in walls if z.name.startswith(WALL))


def on_the_wall(spec: BionicSpec, points: np.ndarray, near: float) -> np.ndarray:
    """Which points lie on the face of a wall that is told in the project."""
    out = np.zeros(len(points), bool)
    for z in spec.zones:
        if z.role == "keep_out" and z.shape == "box" and z.name.startswith(WALL):
            half = np.array([z.radius, z.hole_radius or z.radius, 0.5 * z.height], float)
            off = np.abs(points - np.asarray(z.center, float)) - half
            out |= (off <= near).all(1) & (np.abs(off).min(1) <= near)
    return out


def against_the_wall(spec: BionicSpec, st: OrganicStroke) -> bool:
    """A plate whose hollow back goes into the wall: its body is thinner than its drawing on purpose."""
    for z in spec.zones:
        if z.role == "keep_out" and z.shape == "box" and z.name.startswith(WALL):
            half = np.array([z.radius, z.hole_radius or z.radius, 0.5 * z.height], float) + 0.5 * max(float(st.thickness_start or 0.0), float(st.thickness_end or 0.0)) + 0.01
            if (np.abs(np.asarray(st.points, float) - np.asarray(z.center, float)) <= half).all():
                return True
    return False


def with_roots(spec: BionicSpec, plates: Sequence[str]) -> BionicSpec:
    from biotopo.engine.flowing import _bar, sheets

    there, more = {st.name for st in spec.strokes}, []
    for sh in sheets(spec):
        if sh.name not in plates:
            continue
        screws, front, wall = _screws(spec, sh), _front(spec, sh), _wall_of(spec.zones, sh)
        for st in spec.strokes:
            if _bar(st) and not st.name.startswith(ROOT):
                for end in (0, 1):
                    more += [q for q in _root(st, end, sh, screws, front, wall) if q.name not in there]
    if not more:
        return spec
    out = spec.model_copy(deep=True)
    out.strokes = [*out.strokes, *more]
    return out

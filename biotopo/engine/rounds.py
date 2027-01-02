"""Rounds: the program itself makes the weakest parts thicker, slims the parts with much to spare, and computes again.

This module only plans the change of one round and compares two finished checks (`first_fit` does the same for the first body of an AI).
It never judges strength: the forces, the load cases and the required factor stay as they are, and every body goes through the usual check.

The look stays: a part grows as a whole with a soft taper, never by a lump at one place; parts that meet it follow by half, so a joint has no
step; twins (left and right, all four legs) change together. Faces that touch the outer size of the thing move inwards, so the size stays.
Sizes given by the user and parts he names stay. Nothing gets thinner than the grid can show or than `min_wall_mm`.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np

from biotopo.engine.finish import thickness_of
from biotopo.engine.first_fit import GRID_RESERVE, _ORDER, _SIZES_GIVEN, factor, status
from biotopo.engine.purpose import effort
from biotopo.engine.thin_rounds import parts_of
from biotopo.engine.thin_skin import thin_sheets
from biotopo.models import BionicSpec, OrganicStroke
from biotopo.notices import below, pl_num

ROUNDS = 5
MOST_THICK = 1.35              # of a part in one round
POWER = 2.3                    # stress falls with the 2nd (tension, a plate in bending) to the 3rd power (a rod in bending) of the thickness
LEAST_SLIM = 0.85              # of a part in one round; this, what a part is slimmed from and to, and the aim over the need follow `purpose.effort`
ROUNDER, MOST_ROUND = 1.5, 2.25  # the joints get softer transitions when the stress gathers at a sharp fork; at most this many times those of the project
LAST_STEP = 0.9                # from this share of the need on only the place that the verdict names is mended, a little over the need
WORTH_IT = 0.97                # a body that holds and saves less mass than this is not worth another round
_NUMBER = re.compile(r"(\d+(?:[.,]\d+)?)\s*(mm|cm)\b", re.I)
_SIDE = re.compile(r"[_ ](l|p|r|[lpr][a-d]|lewy|lewa|lewe|prawy|prawa|prawe|left|right|\d+|\d*[a-d])$", re.I)


def changeable(spec: BionicSpec) -> List[OrganicStroke]:
    if thin_sheets(spec):                                                                # a building: also its roofs and walls
        return parts_of(spec)
    return [st for st in spec.strokes if st.kind in ("spine", "plate") and len(st.points) > 1 and thickness_of(st)]


# ------------------------------------------------------------------------------------------------ what stays as the user gave it
def given_sizes(spec: BionicSpec, words: str) -> Set[str]:
    """Parts whose section the user gave in words: those of the thickness he wrote; all of them when no part has it."""
    if not _SIZES_GIVEN.search(words or ""):
        return set()
    asked = []
    for m in _SIZES_GIVEN.finditer(words):                                             # the number beside the word, not every size in the request
        near = words[max(0, m.start() - 25): m.end() + 25]
        asked += [float(v.replace(",", ".")) * (10.0 if u.lower() == "cm" else 1.0) for v, u in _NUMBER.findall(near)]
    if not asked:
        return set()                                                                    # "make it thicker" gives no size
    parts = changeable(spec)
    scale = float(spec.loads.model_scale) if thin_sheets(spec) else 1.0                  # people give the sizes of the building, not of its model
    same = {st.name for st in parts if any(abs(thickness_of(st)[0] * k - v) <= 0.04 * v for v in asked for k in (1.0, scale))}
    return same or {st.name for st in parts}


def _shape_key(st: OrganicStroke) -> Tuple[Tuple, bool]:
    """The same for parts that are mirrored or turned about the vertical axis; the flag: read from its other end."""
    p = np.asarray(st.points, float)
    rows = [(round(float(math.hypot(x, y))), round(float(z))) for x, y, z in p]
    step = [round(float(np.linalg.norm(b - a))) for a, b in zip(p[:-1], p[1:])]
    ends = [tuple(round(float(v or 0.0), 1) for v in (r, t, w)) for r, t, w in ((st.radius_start, st.thickness_start, st.width_start), (st.radius_end, st.thickness_end, st.width_end))]
    a, b = (st.kind, tuple(rows), tuple(step), *ends), (st.kind, tuple(rows[::-1]), tuple(step[::-1]), *ends[::-1])
    return (a, False) if a <= b else (b, True)


def twins(parts: Sequence[OrganicStroke]) -> List[List[Tuple[OrganicStroke, bool]]]:
    groups: Dict[Tuple, List[Tuple[OrganicStroke, bool]]] = {}
    for st in parts:
        key, turned = _shape_key(st)
        groups.setdefault(key, []).append((st, turned))
    return list(groups.values())


# ------------------------------------------------------------------------------------------------ the change of one round
def _taper(k: float, share: float) -> Tuple[float, float]:
    """Growth at the two ends: `k` at the weak place and, further off, no more than needed; always one straight, soft taper."""
    far = 1.0 + 0.4 * (k - 1.0)
    if 0.3 < share < 0.7:
        return k, k
    s = share if share <= 0.3 else 1.0 - share
    near = far + (k - far) / (1.0 - s)
    return (near, far) if share <= 0.3 else (far, near)


def _faces(spec: BionicSpec) -> List[Tuple[np.ndarray, np.ndarray, float, float]]:
    """Plates and flat panels as (points of the axis, normal, thickness, half width)."""
    out = []
    for st in spec.strokes:
        if st.kind == "plate" and len(st.points) > 1:
            n = np.asarray(st.plane_normal if st.plane_normal is not None else (0.0, 0.0, 1.0), float)
            out.append((np.asarray(st.points, float), n / max(float(np.linalg.norm(n)), 1e-9), float(thickness_of(st)[0]), 0.5 * max(float(st.width_start or 0.0), float(st.width_end or 0.0), 2.0 * st.radius_start * st.flatten_y)))
    for z in spec.zones:
        size = np.array([z.radius, z.hole_radius or z.radius, 0.5 * z.height])
        k = int(np.argmin(size))
        if z.role == "solid_body" and z.shape == "box" and 6.0 * size[k] < float(np.sort(size)[1]):
            a = int(np.argmax(size))
            e = np.eye(3)[a] * size[a]
            out.append((np.asarray(z.center, float) + np.array([-e, e]), np.eye(3)[k], 2.0 * float(size[k]), float(np.sort(size)[1])))
    return out


def _under(p: np.ndarray, t: np.ndarray, half: np.ndarray, grown: np.ndarray, faces: Sequence[Tuple[np.ndarray, np.ndarray, float, float]]) -> np.ndarray:
    """A rod that lies on one side of a plate grows away from it, so that it does not come out as a bump on the other face."""
    for axis, n, thick, wide in faces:
        s, near = np.zeros(len(p)), np.full(len(p), math.inf)
        for a, b in zip(axis[:-1], axis[1:]):
            e = b - a
            u = np.clip((p - a) @ e / max(float(e @ e), 1e-9), 0.0, 1.0)
            off = p - a - u[:, None] * e
            up = off @ n
            side = np.linalg.norm(off - up[:, None] * n, axis=1)
            won = side < near
            s[won], near[won] = up[won], side[won]
        way = -1.0 if float(np.mean(s)) < 0.0 else 1.0                                    # the side on which the rod lies
        if (way * s < -0.25 * thick).any():                                               # it runs through the plate, e.g. a post of a back
            continue
        out = half * np.sqrt(np.maximum(0.0, 1.0 - (t @ n) ** 2))
        out[[0, -1]] = half[[0, -1]]                                                      # the ends are round
        deep = out - way * s                                                              # how far its skin goes into the plate, from the middle on
        over = deep + out * grown - np.maximum(deep, 0.15 * thick)
        p = p + n * way * np.where(near <= wide + half, np.maximum(over, 0.0), 0.0)[:, None]
    return p


def _changed(st: OrganicStroke, ends: Tuple[float, float], lo: np.ndarray, hi: np.ndarray, push: Optional[np.ndarray], faces: Sequence[Tuple] = ()) -> Dict[str, Any]:
    """The part with new sections. `lo`, `hi`: outer size of the finished body. `push`: the force on the face that carries things."""
    d = st.model_dump(mode="json", exclude_none=True)
    a, b = ends
    p = np.asarray(st.points, float)
    before = thickness_of(st)[0]
    if st.kind == "plate":
        a = b = max(ends) if max(ends) > 1.0 else min(ends)
        have = (st.thickness_start or st.thickness_end or 2.0 * st.radius_start * st.flatten_z, st.thickness_end or st.thickness_start or 2.0 * st.radius_end * st.flatten_z)
        if st.width_start is None and st.width_end is None:
            d["width_start"], d["width_end"] = (round(2.0 * r * st.flatten_y, 3) for r in (st.radius_start, st.radius_end))
        d["thickness_start"], d["thickness_end"] = round(have[0] * a, 3), round(have[1] * b, 3)
        n = np.asarray(st.plane_normal if st.plane_normal is not None else (0.0, 0.0, 1.0), float)
        n = n / max(float(np.linalg.norm(n)), 1e-9)
        more = 0.5 * (a - 1.0) * float(np.mean(have))
        level = abs(float(n[2])) > 0.9
        way = float(np.sign(push @ n)) if push is not None and abs(float(push @ n)) > 0.3 * float(np.linalg.norm(push)) else (-float(np.sign(n[2])) if level else 0.0)
        p = p + n * way * more                                                           # the face that people use stays, the other one moves
    else:
        for key, k in (("radius_start", a), ("radius_end", b), ("thickness_start", a), ("thickness_end", b), ("width_start", a), ("width_end", b)):
            if d.get(key) is not None:
                d[key] = round(d[key] * k, 3)
        t = np.gradient(p, axis=0)
        t = t / np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
        s = np.linspace(0.0, 1.0, len(p))[:, None]
        grown = (1.0 - s) * (a - 1.0) + s * (b - 1.0)
        half = 0.5 * np.maximum(before, 2.0 * ((1.0 - s) * st.radius_start + s * st.radius_end))
        out = half * np.sqrt(np.maximum(0.0, 1.0 - t ** 2))                               # how far the skin lies from the axis along x, y, z
        out[[0, -1]] = half[[0, -1]]                                                      # the ends are round, so a foot does not grow into the floor
        for face, sign in ((hi, 1.0), (lo, -1.0)):
            touches = (sign * (face - p) - out) <= 1.5
            p = p - sign * np.where(touches, np.maximum(out * grown, 0.0), 0.0)
        if max(ends) > 1.0:
            p = _under(p, t, half[:, 0], grown[:, 0], faces)
    d["points"] = [tuple(round(float(v), 3) for v in q) for q in p]
    return d


def _push_on(spec: BionicSpec, st: OrganicStroke) -> Optional[np.ndarray]:
    """The force of the zones that lie on this plate."""
    p = np.asarray(st.points, float)
    size = 0.5 * max(float(st.width_start or 0.0), float(st.width_end or 0.0), 2.0 * st.radius_start)
    lo, hi = p.min(0) - size, p.max(0) + size
    n = np.asarray(st.plane_normal if st.plane_normal is not None else (0.0, 0.0, 1.0), float)
    total = np.zeros(3)
    for z in spec.zones:
        c = np.asarray(z.center, float)
        if z.role == "load" and z.force_vector is not None and ((c >= lo) & (c <= hi)).all() and float(np.abs((p - c) @ n).min()) < 40.0:
            total += np.asarray(z.force_vector, float)
    return total if float(np.linalg.norm(total)) > 0 else None


def _volume(st: OrganicStroke) -> float:
    """About, in mm3."""
    from biotopo.engine.spot_zoom import _sizes

    p = np.asarray(st.points, float)
    thin, wide = _sizes(st, 0.5)
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) * thin * wide * (1.0 if st.kind == "plate" else 0.785)


def _ends(st: OrganicStroke) -> Tuple[np.ndarray, np.ndarray]:
    return np.asarray(st.points[0], float), np.asarray(st.points[-1], float)


def unconfirmed(fc: Dict[str, Any]) -> bool:
    """The weakest place has the need, only the closer look could not confirm it; short memory is no reason to add material."""
    spot = fc.get("spot") or {}
    return status(fc) == "incomplete" and spot.get("status") == "unclear" and factor(fc) >= 1.0 and not fc.get("coarser_for_memory")


def plan(spec: BionicSpec, fc: Dict[str, Any], voxel_mm: float, bounds: Any, keep: Iterable[str] = (), slim: bool = True, push: float = 1.0,
         volume_mm3: float = 0.0, blend_of_project: Optional[float] = None, ease: float = 1.0, use: Any = None, failed: Optional[Dict[str, Any]] = None, doubt: bool = False) -> Optional[Dict[str, Any]]:
    """{'patch', 'thicker': {name: %}, 'slimmer': {name: %}} for the checked body, None when a change of thickness has nothing to offer.

    `keep`: parts that stay. `slim=False`: only thicken. `push`: more than 1 after a round that was too timid.
    `use`: how to use the material (`purpose.effort`), when not as the project says.
    `ease`: below 1 after a round that slimmed too much: the same way, a shorter step.
    `failed`: the check of the round that was thrown away just before. What it showed as too weak grows now too, or the same round would come again.
    `doubt`: the weakest place has the need, but no grid could confirm it, and the verdict says "make it thicker": do it, by what the check may still hide.
    `volume_mm3`: of the body, to leave out slimming that saves next to nothing. `blend_of_project`: `joint_blend` before the first round.
    """
    if not isinstance(fc, dict) or fc.get("error") or spec.external_body is not None:
        return None
    if thin_sheets(spec):
        from biotopo.engine import thin_rounds

        return thin_rounds.plan(spec, fc, keep, slim and effort(spec).slim, push)
    use = use or effort(spec)
    slim = slim and use.slim
    need, keep = float(fc.get("target_safety_factor") or 2.0), set(keep)
    parts = changeable(spec)
    by_name = {st.name: st for st in parts}
    rows = {r["part"]: dict(r) for r in fc.get("parts") or [] if r["part"] in by_name}
    spot = fc.get("spot") or {}
    if spot.get("part") in rows and spot.get("factor") is not None and (spot.get("status") in ("weak", "peak") or spot.get("confirmed_h_mm")):       # the closer look found less than the grid
        rows[spot["part"]]["factor"] = min(rows[spot["part"]]["factor"], float(spot["factor"]))
    if doubt and unconfirmed(fc) and spot.get("part") in rows:
        from biotopo.engine.spot_zoom import EDGES

        rows[spot["part"]]["factor"], slim = min(rows[spot["part"]]["factor"], float(spot.get("factor") or need) / EDGES), False
    last_step = LAST_STEP <= factor(fc) < 1.0
    if last_step:                                                                        # only the place of the verdict: the part it names and the one the grid found there, by the smaller number of the two looks
        near = [r["part"] for r in rows.values() if spot.get("at_mm") and r.get("at_mm") and math.dist(r["at_mm"], spot["at_mm"]) <= max(3.0 * float(fc.get("h_mm") or voxel_mm), float(spot.get("thickness_mm") or 0.0)) and r["factor"] < 1.15 * need]
        named = {n for n in (spot.get("part"), *near, min(rows, key=lambda n: rows[n]["factor"], default=None)) if n in by_name}
        slim, use = False, use.__class__(**{**vars(use), "aim": max(use.aim, 1.12)})
        for n in named:
            rows[n] = {"part": n, "share": 0.5, **rows.get(n, {}), "factor": min(rows.get(n, {}).get("factor", need), factor(fc) * need)}
        rows = {n: r if n in named else {**r, "factor": max(r["factor"], use.grow_from * need)} for n, r in rows.items()}
    for r in (failed or {}).get("parts") or []:
        if r["part"] in by_name and float(r["factor"]) < need and (r["part"] not in rows or float(r["factor"]) < rows[r["part"]]["factor"]):
            rows[r["part"]] = dict(r)
    slender = (fc.get("slender_compression") or (fc.get("buckling") or {}).get("slender") or {}) if status(fc) != "pass" else {}
    if slender.get("at_mm"):
        from biotopo.engine.spot_zoom import part_at

        found = part_at(spec, slender["at_mm"], float(slender.get("thickness_mm") or fc.get("thinnest_member_mm") or 10.0))
        if found and found[0].name in rows:
            rows[found[0].name].update(factor=min(rows[found[0].name]["factor"], need / 1.3), share=0.5)

    grow: Dict[str, Tuple[float, float]] = {}
    thin: Dict[str, Tuple[float, float]] = {}
    for group in twins(parts):
        if any(st.name in keep for st, _t in group):
            continue
        told = [(rows[st.name], turned) for st, turned in group if st.name in rows]
        if not told:
            continue
        worst, turned = min(told, key=lambda q: q[0]["factor"])
        f, share = max(float(worst["factor"]), 1e-3), float(worst["share"])
        share = 1.0 - share if turned else share
        if f < use.grow_from * need:
            k = min(MOST_THICK, 1.0 + push * ((need * use.aim / f) ** (1.0 / POWER) - 1.0))
            k = max(k, 1.04, 1.0 + 0.01 * float(spot.get("thicker_pct") or 0.0)) if last_step else max(k, 1.04)
            a, b = (k, k) if last_step else _taper(k, share)
            for st, back in group:
                grow[st.name] = (b, a) if back else (a, b)
        elif slim and f >= use.slim_from * need and len(told) == len(group):
            k = max(use.least_slim, (use.slim_to * need / f) ** (1.0 / 3.0)) ** ease
            t, cells = thickness_of(group[0][0])
            k = max(k, max(GRID_RESERVE * cells * voxel_mm, float(spec.bionic.min_wall_mm or 0.0)) / t)
            if k <= 0.97:
                thin.update({st.name: (k, k) for st, _back in group})
    if thin and not grow and volume_mm3 > 0.0 and sum(_volume(by_name[n]) * (1.0 - k[0] ** (1.0 if by_name[n].kind == "plate" else 2.0)) for n, k in thin.items()) < (1.0 - WORTH_IT) * volume_mm3:
        thin = {}
    if not grow and not thin:
        return None
    from biotopo.engine.topo_solver import joint_blend

    blend = joint_blend(spec, voxel_mm)
    first = float(blend_of_project or blend)
    rounder = min(blend * ROUNDER, first * MOST_ROUND) if grow and spot.get("status") == "peak" else blend
    follow: Dict[str, Tuple[float, float]] = {}
    for name, ks in grow.items():                                                        # what meets a thicker part follows by half, so that the joint has no step
        me = by_name[name]
        if me.kind == "plate":
            continue
        for end, k in zip(_ends(me), ks):
            for st in parts:
                if st.name in grow or st.name in keep or st.kind == "plate":
                    continue
                for i, q in enumerate(_ends(st)):
                    if float(np.linalg.norm(q - end)) <= max(3.0, 0.6 * float(me.radius_start)):
                        was = list(follow.get(st.name, (1.0, 1.0)))
                        was[i] = max(was[i], 1.0 + 0.5 * (k - 1.0))
                        follow[st.name] = (was[0], was[1])
    for name in follow:
        thin.pop(name, None)
    lo, hi = np.asarray(bounds, float)
    faces = _faces(spec)
    todo = {**thin, **follow, **grow}
    pct = lambda group: {n: round(100.0 * (max(group[n], key=lambda v: abs(v - 1.0)) - 1.0)) for n in group}  # noqa: E731
    softer = {"bionic": {"joint_blend_mm": round(rounder, 2)}} if rounder > 1.02 * blend else {}
    return {"rounder": bool(softer), "patch": {**softer, "upsert_strokes": [_changed(by_name[n], todo[n], lo, hi, _push_on(spec, by_name[n]) if by_name[n].kind == "plate" else None, faces) for n in todo]},
            "thicker": pct(grow), "slimmer": pct(thin), "followers": sorted(follow)}


# ------------------------------------------------------------------------------------------------ which of two bodies stays
def finer_grid(fc: Dict[str, Any], volume_mm3: float) -> Optional[float]:
    """Grid that sees the thinnest parts, when the check held without seeing them and the grid still fits; None otherwise."""
    from biotopo.engine.final_check import DEFAULT_MAX_ELEMENTS, MIN_ELEMENTS_PER_WALL, MIN_H_MM

    n, h = fc.get("elements_per_wall"), fc.get("h_mm")
    if n is None or h is None or float(n) >= MIN_ELEMENTS_PER_WALL:
        return None
    need = math.floor(float(n) * float(h) / MIN_ELEMENTS_PER_WALL * 98.0) / 100.0
    return need if need >= MIN_H_MM and volume_mm3 / need ** 3 <= 1.5 * DEFAULT_MAX_ELEMENTS else None


def _bend(fc: Dict[str, Any]) -> Optional[float]:
    v = (fc.get("deflection") or {}).get("max_mm")
    return None if v is None else float(v)


def _doubts(fc: Dict[str, Any]) -> Set[str]:
    """What keeps the check of a building from saying that it holds."""
    out = {str(v) for v in fc.get("not_modelled") or []}
    out |= {k for k in ("grid", "loads_left_out", "forces_left_out", "forces_too_small", "cases_left_out", "own_weight_missing", "supports_missed") if fc.get(k)}
    return out | ({"buckling"} if (fc.get("buckling") or {}).get("ok") is not True else set())


def _bends_too_much(old: Dict[str, Any], new: Dict[str, Any], more: float) -> bool:
    """It bends clearly more, and more than is usual for its span. Within the usual limit a larger deflection is no harm."""
    a, b, d = _bend(old), _bend(new), new.get("deflection") or {}
    return bool(a and b and b > more * a and (d.get("ratio") is None or float(d["ratio"]) < float(d.get("limit_ratio") or 250.0)))


def refusal(old: Tuple[Dict[str, Any], float], new: Tuple[Dict[str, Any], float], broken: str = "", enough: float = 1.0) -> str:
    """Why the new body may not take the place of the old one ("" when it may). `old`, `new`: (its check, its volume).
    `broken`: what the build itself broke: pieces | hole | opening. `enough`: how many times the need the weakest place should have
    (more than 1 when the user is generous with material).

    A round that lifts the weakest place stays, unless it really breaks something else, and then the reason has a name (`_REFUSED`):
    check, memory, worse, soft, soft_light (a lighter one of two that hold), small (saves too little), heavy, heavier, weaker, same.
    """
    a, b = status(old[0]), status(new[0])
    if b == "error":
        return "check"
    if broken:
        return broken
    if _ORDER[b] < _ORDER.get(a, 0):
        return "memory" if new[0].get("coarser_for_memory") and not old[0].get("coarser_for_memory") else "worse"
    fa, fb, up = factor(old[0]), factor(new[0]), _ORDER[b] > _ORDER.get(a, 0)
    if a == b == "pass" and fa < enough and new[1] >= old[1]:                             # it holds, but the user wants more in hand at the weakest place
        return "same" if fb <= 1.03 * fa else "heavy" if new[1] > 1.3 * old[1] else ""
    if a == "pass":                                                                      # it holds: only less mass counts, and it may not get soft
        if new[1] >= old[1]:
            return "heavier"
        return "small" if new[1] >= WORTH_IT * old[1] else "soft_light" if _bends_too_much(old[0], new[0], 1.05) else ""
    if a != "fail" or not up:                                                             # a body that broke and does not break any more may bend
        if _bends_too_much(old[0], new[0], 1.1):
            return "soft"
    if up or (fa < 1.0 and fb > 1.02 * fa) or fb >= 1.0 > fa:
        return ""
    if new[0].get("method") == old[0].get("method") == "thin_shell_and_bars":              # a building may get lighter while something else is still open
        if fb >= 1.0 and new[1] < WORTH_IT * old[1] and _doubts(new[0]) <= _doubts(old[0]):
            return ""
        if _doubts(new[0]) < _doubts(old[0]):
            return "" if new[1] <= 1.1 * old[1] else "heavy"
    elif fb > 1.02 * fa:
        return ""
    return "weaker" if fb < 0.98 * fa else "same"


def better(old: Tuple[Dict[str, Any], float], new: Tuple[Dict[str, Any], float], lost_pieces: bool = False, enough: float = 1.0) -> bool:
    """Does the new body take the place of the old one? See `refusal`."""
    return not refusal(old, new, "pieces" if lost_pieces else "", enough)


# ------------------------------------------------------------------------------------------------ words for people
def _people(names: Iterable[str]) -> str:
    """Twins under one name, without the marks of a file: `noga_tylna_lewa`, `noga_tylna_prawa` -> „noga tylna”."""
    short = list(dict.fromkeys(_SIDE.sub("", n).replace("_", " ").strip() or n for n in names))
    return ", ".join(short[:3]) + (f" (+{len(short) - 3})" if len(short) > 3 else "")


def _change_words(change: Dict[str, Any]) -> Tuple[str, str]:
    pl, en = [], []
    for key, w_pl, w_en in (("thicker", "pogrubiono", "made thicker"), ("slimmer", "odchudzono", "made slimmer")):
        rows = change.get(key) or {}
        if rows:
            who = _people(sorted(rows, key=lambda n: -abs(rows[n])))
            pct = max(abs(v) for v in rows.values())
            pl.append(f"{w_pl}: {who} (do {pct}%)")
            en.append(f"{w_en}: {who} (up to {pct}%)")
    if change.get("rounder"):
        pl.append("złagodzono przejścia między częściami")
        en.append("made the transitions between parts softer")
    return ", ".join(pl), ", ".join(en)


def numbers(fc: Dict[str, Any], volume_mm3: float, density_kg_m3: float) -> Dict[str, Any]:
    """The row of the table for one body."""
    exact, spot, d = fc.get("exact") or {}, fc.get("spot") or {}, fc.get("deflection") or {}
    layers = (fc.get("orthotropic") or {}) if fc.get("strength_criterion") == "tsai_wu" else {}
    whole = layers.get("sf_tsai_wu_p98", exact.get("sf_p98", fc.get("sf_p98")))
    need = float(fc.get("target_safety_factor") or 2.0)
    return {"mass_kg": round(volume_mm3 * 1e-9 * density_kg_m3, 4), "factor": None if whole is None else round(float(whole), 3), "weakest": round(factor(fc) * need, 3), "needed": need,
            "weakest_part": spot.get("part") or next((r["part"] for r in fc.get("parts") or []), None), "deflection_mm": d.get("max_mm"), "deflection_ratio": d.get("ratio"),
            "h_mm": fc.get("h_mm"), "cases": len(fc.get("load_cases") or []) or None, "verdict": status(fc)}


def _kg(v: float) -> str:
    if v >= 1000.0:
        return f"{v / 1000.0:.3g} t"
    return f"{v * 1000.0:.0f} g" if v < 1.0 else f"{v:.2f} kg"


_REFUSED = {
    "check": ("kontrola się nie udała", "the check failed"),
    "memory": ("zabrakło wolnej pamięci, żeby sprawdzić ją tak dokładnie jak poprzednią", "there was not enough free memory to check it as closely as the previous one"),
    "pieces": ("część bryły się oderwała", "a piece of the body came off"),
    "hole": ("powstała dziura, której nie ma w projekcie", "it got a hole that is not in the design"),
    "opening": ("zamknął się otwór z projektu", "an opening of the design closed"),
    "worse": ("werdykt wyszedł gorszy", "its verdict is worse"),
    "soft": ("ugina się za bardzo", "it bends too much"),
    "soft_light": ("lżejsza uginałaby się za bardzo", "the lighter one would bend too much"),
    "small": ("oszczędność jest za mała", "the saving is too small"),
    "heavy": ("dokłada za dużo materiału jak na to, co zyskuje", "it adds too much material for what it gains"),
    "heavier": ("poprzednia już wytrzymuje, a ta jest cięższa", "the previous one holds already and this one is heavier"),
    "weaker": ("najsłabsze miejsce wyszło słabsze", "the weakest place came out weaker"),
    "same": ("ta zmiana nie pomogła", "this change did not help"),
}


def why_not(reason: str) -> Tuple[str, str]:
    pl, en = _REFUSED[reason]
    return f" Zostaje poprzednia bryła: {pl}.", f" The previous body stays: {en}."


def say(n: int, change: Dict[str, Any], old: Dict[str, Any], new: Dict[str, Any], refused: str = "") -> Dict[str, str]:
    """One sentence about one round: what was changed, factor and mass before and after, and why it was thrown away (`refusal`)."""
    c = _change_words(change)
    need = f"{new['needed']:g}"
    f0, f1 = below(old["weakest"], old["needed"], 3), below(new["weakest"], new["needed"], 3)
    pl = f"Runda {n}: {c[0]}; najsłabsze miejsce {pl_num(f0)} → {pl_num(f1)} (trzeba {pl_num(need)}), masa {pl_num(_kg(old['mass_kg']))} → {pl_num(_kg(new['mass_kg']))}."
    en = f"Round {n}: {c[1]}; weakest place {f0} → {f1} ({need} needed), mass {_kg(old['mass_kg'])} → {_kg(new['mass_kg'])}."
    why = why_not(refused) if refused else ("", "")
    return {"pl": pl + why[0], "en": en + why[1]}


def summary(first: Dict[str, Any], last: Dict[str, Any], fc: Dict[str, Any], kept: int, why: Tuple[str, str]) -> Dict[str, str]:
    """What came out of all rounds; the verdict of the check goes in unchanged, and a large deflection is told."""
    v = fc.get("verdict") or {}
    if kept:
        pl = f"Najsłabsze miejsce: {pl_num(below(first['weakest'], first['needed'], 3))} → {pl_num(below(last['weakest'], last['needed'], 3))} (trzeba {pl_num(format(last['needed'], 'g'))}), masa: {pl_num(_kg(first['mass_kg']))} → {pl_num(_kg(last['mass_kg']))}."
        en = f"Weakest place: {below(first['weakest'], first['needed'], 3)} → {below(last['weakest'], last['needed'], 3)} ({last['needed']:g} needed), mass: {_kg(first['mass_kg'])} → {_kg(last['mass_kg'])}."
    else:
        pl, en = "Bryła została taka, jaka była.", "The body stays as it was."
    pl, en = f"{pl} {v.get('label_pl', '')}. {why[0]}", f"{en} {v.get('label_en', '')}. {why[1]}"
    d = fc.get("deflection") or {}
    if d.get("max_mm") is not None and d.get("ratio") is not None and float(d["ratio"]) < float(d.get("limit_ratio") or 0.0):
        mm = f"{float(d['max_mm']):.3g}"
        pl += f" Ugięcie nadal jest duże: {pl_num(mm)} mm. Rundy pilnują wytrzymałości, nie sztywności."
        en += f" The deflection is still large: {mm} mm. The rounds look after strength, not stiffness."
    return {"pl": pl.strip(), "en": en.strip()}

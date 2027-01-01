"""Rounds for buildings with thin sheets: how thick every roof, wall and bar has to be for the forces of the project.

The usual round makes one careful step, because every step costs a new body and a new check. A building of sheets and bars is
computed straight from its project (thin_skin.py), so here one round tries many thicknesses on that quick model: what rests gets thinner, what is
weak gets thicker, every part on its own, twins together. It only proposes: the body is then built and goes through the usual check with two
grids and buckling, and `rounds.better` decides. Forces, load cases and the required factor are never touched.
"""

from __future__ import annotations

import ctypes
import gc
import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from biotopo.engine.cancel import check_cancelled
from biotopo.engine.purpose import effort
from biotopo.engine.thin_skin import COARSER, SCATTER, SHEETS, Unsupported, body, check, thickness_of, thin_sheets

SEEK, MEND, TRIM = 7, 8, 8  # quick models in one round: first everything moves towards its force, then only what is still too weak grows, at the end what still rests is taken down
# (the reserve over the need, 1.32 as a rule because the check itself asks for `thin_skin.SCATTER`, is in `purpose.effort`)
STEP = (0.68, 1.35)         # change of a thickness in one try
SHEET_POWER, BAR_POWER = 1.7, 2.4      # stress falls with about this power of the thickness; between tension with the own weight and bending
SLENDER = 0.42              # the thin end of a bar is at least this part of its thick end
SURER = 9                   # tries to settle what two grids do not agree on
LIMIT_BEND = 1.15           # over the usual limit of deflection
WORTH_IT = 0.97

# Least real sizes in mm (roof or floor, wall, rib, column): what can still be built, whatever the stresses say. These are ours, put together from:
#   reinforced concrete: EN 1992-1-2, 30 minutes of fire: slab 60 (tab. 5.8), wall 100 (tab. 5.4), column 200 (tab. 5.2a); rib 120 = two covers of 25, stirrups and bars
#   concrete and clay without steel: wall 120 (EN 1992-1-1, 12.9.1, cast in place); a printed roof 100 = two beads of about 50
#   timber: cross-laminated panel of three 20 mm layers; round member 80 and a column of 120, so that a connection fits
#   steel: EN 1993-1-1 is meant for 3 mm and more
_LEAST = {"reinforced": (60.0, 100.0, 120.0, 200.0), "mineral": (100.0, 120.0, 150.0, 250.0), "timber": (60.0, 60.0, 80.0, 120.0), "metal": (3.0, 3.0, 30.0, 60.0), "other": (40.0, 40.0, 60.0, 100.0)}
_KIND = {"reinforced_concrete": "reinforced", "concrete": "mineral", "concrete_3dp": "mineral", "geopolymer": "mineral", "gypsum": "mineral", "mycelium_bio_concrete_living": "mineral", "gl24h": "timber",
         "ss316l": "metal", "alsi10mg": "metal", "ti64": "metal"}


class NoLook(RuntimeError):
    """The quick model could not be computed (memory), so nothing is known about the thicknesses; never read as "nothing to change"."""

    def __init__(self, pl: str, en: str):
        super().__init__(pl)
        self.pl, self.en = pl, en


def least_mm(spec: Any, st: Any) -> float:
    """Least thickness or diameter of this part in mm of the real building."""
    roof, wall, rib, column = _LEAST[_KIND.get(str(spec.material), "other")]
    if st.kind in SHEETS:
        return wall if st.kind == "wall" and abs(float(np.cross(*(np.asarray(st.wall_data.get(k, d), float) for k, d in (("u", (1, 0, 0)), ("v", (0, 0, 1)))))[2])) < 0.7 else roof
    way = np.asarray(st.points[-1], float) - np.asarray(st.points[0], float)
    return column if abs(float(way[2])) > 0.8 * float(np.linalg.norm(way)) else rib


def parts_of(spec: Any) -> List[Any]:
    return [st for st in spec.strokes if st.kind in SHEETS or st.kind == "spine" and len(st.points) > 1]


def _twins(spec: Any, parts: Sequence[Any]) -> List[List[Tuple[Any, bool]]]:
    """Parts that are mirrored or turned about the vertical axis; the flag: a bar read from its other end."""
    from biotopo.engine.rounds import twins

    out = twins([st for st in parts if st.kind == "spine"])
    walls: Dict[Tuple, List[Tuple[Any, bool]]] = {}
    for st in parts:
        if st.kind == "spine":
            continue
        key: Tuple = (st.name,)
        if st.kind == "wall" and st.wall_data.get("outline_uv_mm"):
            d = st.wall_data
            o, u, v = (np.asarray(d.get(k, f), float) for k, f in (("origin_mm", (0, 0, 0)), ("u", (1, 0, 0)), ("v", (0, 0, 1))))
            uv = np.asarray(d["outline_uv_mm"], float)
            p = o + uv[:, :1] * u + uv[:, 1:2] * v
            holes = sorted(round(float(np.ptp(np.asarray(q, float), axis=0).prod()), -1) for q in d.get("openings_uv_mm") or [])
            mid = 0.5 * (p.min(0) + p.max(0))
            key = (round(float(np.ptp(uv[:, 0]))), round(float(np.ptp(p[:, 2]))), round(float(p[:, 2].min())), round(float(np.hypot(mid[0], mid[1]))), round(thickness_of(st), 2), *holes)
        walls.setdefault(key, []).append((st, False))
    return [*out, *walls.values()]


def _beside(spec: Any, bars: Sequence[Any]) -> Dict[str, List[str]]:
    """Sheets that every bar runs along or into: a rib is never thinner than its sheet."""
    from scipy.spatial import cKDTree

    from biotopo.engine.thin_skin import middle_surface

    rough = max(float(v) for v in spec.bounding_box_mm) / 60.0
    trees = [(st, cKDTree(middle_surface(spec, st, rough)[0])) for st in spec.strokes if st.kind in SHEETS]
    out: Dict[str, List[str]] = {}
    for b in bars:
        p = np.asarray(b.points, float)
        s = np.linspace(0.0, 1.0, 9)
        q = np.stack([np.interp(s, np.linspace(0.0, 1.0, len(p)), p[:, c]) for c in range(3)], 1)
        out[b.name] = [st.name for st, tree in trees if (tree.query(q)[0] <= rough + max(b.radius_start, b.radius_end) + thickness_of(st)).sum() >= 3]
    return out


def _touching(bars: Sequence[Any]) -> Dict[str, List[str]]:
    """Bars that every bar meets or comes close to."""
    from scipy.spatial import cKDTree

    s, line = np.linspace(0.0, 1.0, 41), {}
    for b in bars:
        p = np.asarray(b.points, float)
        line[b.name] = np.stack([np.interp(s, np.linspace(0.0, 1.0, len(p)), p[:, c]) for c in range(3)], 1)
    trees, thick = {n: cKDTree(q) for n, q in line.items()}, {b.name: max(float(b.radius_start), float(b.radius_end)) for b in bars}
    long = {n: float(np.linalg.norm(np.diff(q, axis=0), axis=1).max()) for n, q in line.items()}
    return {a: [b for b in line if b != a and float(trees[b].query(line[a])[0].min()) <= 1.2 * max(thick[a], thick[b]) + 0.5 * max(long[a], long[b])] for a in line}


def _let_go() -> None:
    """The factors of the model before are the largest thing in memory, and the check asks how much is free."""
    gc.collect()
    try:
        ctypes.CDLL(None).malloc_trim(0)                                            # glibc keeps freed memory; elsewhere there is nothing to do
    except (AttributeError, OSError, TypeError):
        pass


def _with(spec: Any, size: Dict[str, Tuple[float, float]]) -> Any:
    """Copy of the project with these thicknesses (a sheet) or radii (the two ends of a bar)."""
    out = spec.model_copy(deep=True)
    for st in out.strokes:
        if st.name not in size:
            continue
        a, b = (round(float(v), 3) for v in size[st.name])
        if st.kind == "spine":
            st.radius_start, st.radius_end = a, b
            continue
        if st.kind == "shell":
            st.shell_data = {**st.shell_data, "thickness_mm": a}
        elif st.kind == "wall":
            st.wall_data = {**st.wall_data, "thickness_mm": a}
        if st.kind == "plate":
            if st.width_start is None:
                st.width_start, st.width_end = 2.0 * st.radius_start * st.flatten_y, 2.0 * st.radius_end * st.flatten_y
            st.thickness_start = st.thickness_end = a
        elif st.thickness_start is not None:
            st.thickness_start = a
    return out


def plan(spec: Any, fc: Dict[str, Any], keep: Iterable[str] = (), slim: bool = True, push: float = 1.0) -> Optional[Dict[str, Any]]:
    """As `rounds.plan`: {'patch', 'thicker', 'slimmer', 'followers', 'rounder'} for a checked building, None when thicknesses have nothing to offer."""
    if not isinstance(fc, dict) or fc.get("error") or not fc.get("parts") or not thin_sheets(spec):
        return None
    keep, scale, need = set(keep), float(spec.loads.model_scale), float(fc.get("target_safety_factor") or 2.0)
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    try:
        mesh = body(spec, estimate_solver_voxel_mm(spec))
    except Unsupported:
        return None
    parts = parts_of(spec)
    by_name = {st.name: st for st in parts}
    first = {st.name: (float(st.radius_start), float(st.radius_end)) if st.kind == "spine" else (thickness_of(st),) * 2 for st in parts}
    groups = [g for g in _twins(spec, parts) if not any(st.name in keep for st, _t in g)]
    if not groups:
        return None
    touching = _touching([st for st in parts if st.kind == "spine"])
    beside = _beside(spec, [st for st in parts if st.kind == "spine"])
    least = {st.name: min(least_mm(spec, st) / scale, min(first[st.name]) * (2.0 if st.kind == "spine" else 1.0)) for st in parts}
    skin = fc.get("thin_skin") or {}
    ratio = float(skin.get("volume_body_to_model") or 1.0)
    h = float(fc.get("h_mm") or 0.0)                                                # the same grid as the check: on a coarser one the peaks sit elsewhere and mislead
    limit = float((fc.get("deflection") or {}).get("limit_ratio") or 250.0)

    def look(size: Dict[str, Tuple[float, float]], buckling: bool = False, coarse: float = 1.0) -> Dict[str, Any]:
        check_cancelled()
        _let_go()
        return check(_with(spec, size), mesh, {"quick": {"body_to_model": ratio, "buckling": buckling}, "h_mm": h * coarse or None})

    told = {r["part"]: r for r in fc["parts"]}
    now = look(first)
    if now.get("error"):
        raise NoLook(str(now["error"]), str(now.get("error_en") or now["error"]))
    if not now.get("parts"):
        return None
    # the quick model has no second grid and no real body: every part is measured against the full check of the same building
    trim = {r["part"]: min(1.1, max(0.6, float(told[r["part"]]["factor"]) / max(float(r["factor"]), 1e-9))) for r in now["parts"] if r["part"] in told}
    use = effort(spec)
    slim = slim and use.slim
    aim = need * use.thin_reserve * (1.0 + 0.25 * (push - 1.0))
    if push <= 1.0 and not use.generous:                                                                 # a building that already holds with less in hand is a fair start too
        aim = max(need * SCATTER * 1.02, min(aim, min(float(r["factor"]) for r in fc["parts"])))
    size, best, seen = dict(first), None, []
    stiff, short = 1.0, {}                                                          # short: how many tries in a row an end of a bar was too weak
    past: Dict[Tuple[str, int], Tuple[float, float]] = {}                           # (thickness, factor) of the try before
    rest: Dict[Tuple[str, int], int] = {}                                           # growth that brought nothing: tries for which this place may not grow

    def fits(rep: Dict[str, Any]) -> Tuple[float, float]:
        """(smallest factor over the aim, deflection over its limit), 1 = just enough."""
        f = min(float(r["factor"]) * trim.get(r["part"], 1.0) for r in rep["parts"]) / aim
        bend = (rep.get("deflection") or {}).get("ratio")
        return f, 99.0 if bend is None else float(bend) / (LIMIT_BEND * limit)

    def mass(rep: Dict[str, Any]) -> float:
        return float(rep["thin_skin"]["real_mass_kg"])

    pinned: set = set()                                                            # bars that would lose their hold when they get thinner

    def settled(new: Dict[str, Tuple[float, float]], **more: Any) -> Tuple[Dict[str, Tuple[float, float]], Dict[str, Any]]:
        """(sizes, report). Bars meet where one reaches the other: where slimming parts them, they and what they touch keep their first size."""
        for _ in range(6):
            rep = look(new, **more)
            loose = set((rep.get("thin_skin") or {}).get("loose") or []) if rep.get("error") else set()
            fresh = {q for name in loose for q in {name, *touching.get(name, ())}} - pinned
            if not fresh:
                return new, rep
            pinned.update(q for g in groups if any(st.name in fresh for st, _t in g) for st, _t in g)
            pinned.update(fresh)
            new = bounded(new)
        return new, rep

    def bounded(new: Dict[str, Tuple[float, float]]) -> Dict[str, Tuple[float, float]]:
        out = dict(new)
        for name, (a, b) in new.items():
            st = by_name[name]
            if name in keep:
                out[name] = first[name]
                continue
            if st.kind != "spine":
                v = max(a, least[name])
                out[name] = (v if slim else max(v, first[name][0]),) * 2
        for name, (a, b) in new.items():
            if by_name[name].kind != "spine" or name in keep:
                continue
            floor = max([least[name]] + [min(out[q][0], 2.0 * min(first[name])) for q in beside[name]]) / 2.0
            a, b = max(a, floor), max(b, floor)
            a, b = max(a, SLENDER * b), max(b, SLENDER * a)
            if name in pinned:
                a, b = max(a, first[name][0]), max(b, first[name][1])
            out[name] = (a, b) if slim else (max(a, first[name][0]), max(b, first[name][1]))
        return out

    def ends_of(group: List[Tuple[Any, bool]], rows: Dict[str, Any]) -> Optional[List[float]]:
        """The smallest factors of the twins at both ends, None when nothing is known (swallowed by the neighbours): then nothing changes."""
        out = [np.inf, np.inf]
        for st, turned in group:
            r = rows.get(st.name)
            if r is not None:
                pair = [float(v) * trim.get(st.name, 1.0) for v in (r.get("ends") or [r["factor"]] * 2)]
                out = [min(p, q) for p, q in zip(out, pair[::-1] if turned else pair)]
        return out if np.isfinite(out).all() else None

    start_mass = mass(now)
    near: List[Tuple[float, Dict[str, Tuple[float, float]], Dict[str, Any]]] = []
    for n in range(SEEK + MEND):
        f, bend = fits(now)
        seen.append(mass(now))
        holds = f >= 0.995 and bend >= 1.0
        if holds and (best is None or mass(now) < mass(best[1])):
            best = (dict(size), now)
        near.append((mass(now) * max(1.0, 1.0 / max(f, 1e-6)) ** 1.5 * max(1.0, 1.0 / max(bend, 1e-6)), dict(size), now))
        calm = len(seen) > 3 and max(seen[-3:]) < 1.015 * min(seen[-3:])
        if n == SEEK + MEND - 1 or (holds and (n >= SEEK or calm)):
            break
        mend = n >= SEEK - 1
        if n == SEEK - 1:                                                           # joints jump between two states while everything moves: from the most promising try on, nothing gets thinner any more
            _score, size, now = min(near, key=lambda q: q[0])
            past, rest = {}, {}
            if fits(now)[0] >= 0.995 and fits(now)[1] >= 1.0:
                break
            stiff = max(1.0, (1.0 / max(fits(now)[1], 1e-6)) ** (1.0 / 3.0))
        rows = {r["part"]: r for r in now["parts"]}
        if not mend:
            stiff = min(1.6, max(1.0, stiff * min(1.15, max(0.93, (1.0 / max(bend, 1e-9)) ** (1.0 / 3.0)))))
        new = dict(size)
        for group in groups:
            ends = ends_of(group, rows)
            if ends is None:
                continue
            power = BAR_POWER if group[0][0].kind == "spine" else SHEET_POWER
            k = []
            for i, v in enumerate(ends):
                key = (group[0][0].name, i)
                me = size[group[0][0].name][1 - i if group[0][1] else i]
                short[key] = short.get(key, 0) + 1 if v < aim else 0                # a stiffer end draws more force to itself, so growth has to outrun that
                gain = (1.0 + 0.5 * min(short[key] - 1, 3) if group[0][0].kind == "spine" else 1.0) if short[key] else 1.0
                wish = (1.04 * aim / max(v, 1e-6)) ** (gain / power)
                step = 1.0 if mend and not short[key] else min(STEP[1], max(STEP[0], wish if mend else wish * stiff))
                t0, v0 = past.get(key, (me, v))
                past[key] = (me, v)
                if rest.get(key, 0) > 0:
                    rest[key] -= 1
                    step = min(step, 1.0)
                elif (not mend or group[0][0].kind != "spine") and step > 1.0 and me > 1.03 * t0 and v < v0 * (me / t0) ** 0.3:   # thicker and hardly stronger: the stiffness draws the force here, so back, and the neighbours carry it
                    rest[key] = 3
                    step = max(STEP[0], t0 / me)
                k.append(max(step, 1.0, stiff if n == SEEK - 1 else 1.0) if mend and key not in rest else step)
            for st, turned in group:
                a, b = k[::-1] if turned else k
                new[st.name] = (size[st.name][0] * a, size[st.name][1] * b)
        size, now = settled(bounded(new))
        if now.get("error") or not now.get("parts"):
            break
    if best is None:                                                                # nothing held in the quick model: the strongest try is still worth a real check when the body is weak now
        if now.get("error") or not now.get("parts") or fits(now)[0] <= fits(look(first))[0]:
            return None
        best = (dict(size), now)
    bold = 0.8
    for _ in range(TRIM if slim else 0):
        size, held = best
        if fits(held)[0] < 0.995 or fits(held)[1] < 1.0:
            break
        rows, new = {r["part"]: r for r in held["parts"]}, dict(size)
        for group in groups:
            ends = ends_of(group, rows)
            if ends is None:
                continue
            power = BAR_POWER if group[0][0].kind == "spine" else SHEET_POWER
            k = [max(0.8, (1.04 * aim / v) ** (bold / power)) if v > 1.08 * aim else 1.0 for v in ends]
            for st, turned in group:
                a, b = k[::-1] if turned else k
                new[st.name] = (size[st.name][0] * a, size[st.name][1] * b)
        size, now = settled(bounded(new))
        f, bend = (0.0, 0.0) if now.get("error") or not now.get("parts") else fits(now)
        if f >= 0.995 and bend >= 1.0 and mass(now) < mass(best[1]):
            small, best = mass(now) > 0.985 * mass(best[1]), (dict(size), now)
            if small:
                break
        else:
            bold *= 0.5
    size = _until_it_does_not_buckle(best[0], settled, bounded, by_name, groups) if best else None
    if size is None:
        return None
    more = size
    for _ in range(SURER):                                                          # the check compares two grids and believes the worse forecast: all bars, or the one sheet it doubts, get a little more
        more, fine = settled(bounded(more))
        rough = look(more, coarse=COARSER)
        if fine.get("error") or rough.get("error") or not rough.get("parts"):
            break
        doubt = _grid_doubt(fine, rough, by_name, need)
        if not doubt and fits(fine)[0] >= 0.97 and fits(fine)[1] >= 1.0:
            size, best = more, (more, fine)
            break
        twin = {st.name for g in groups if any(st.name in doubt for st, _t in g) for st, _t in g}
        more = {q: tuple(v * (1.05 if by_name[q].kind == "spine" and ("" in doubt or not doubt) else 1.1 if q in twin else 1.0) for v in ab) for q, ab in more.items()}
    pct = {q: round(100.0 * (max((a / max(c, 1e-9) for a, c in zip(size[q], first[q])), key=lambda v: abs(v - 1.0)) - 1.0)) for q in size}
    thicker, slimmer = {q: v for q, v in pct.items() if v >= 2}, {q: v for q, v in pct.items() if v <= -2}
    weak = float(fc.get("sf_max_excl") or 0.0) < need * max(use.grow_from, SCATTER) or float(fc.get("sf_p98") or 0.0) < need or (fc.get("buckling") or {}).get("ok") is not True or bool(fc.get("grid"))
    if not (thicker or slimmer) or (not weak and mass(best[1]) > WORTH_IT * start_mass):
        return None
    changed = _with(spec, size)
    todo = [st.model_dump(mode="json", exclude_none=True) for st in changed.strokes if st.name in thicker or st.name in slimmer]
    return {"rounder": False, "patch": {"upsert_strokes": todo}, "thicker": thicker, "slimmer": slimmer, "followers": [], "lighter": mass(best[1]) < start_mass}


def _grid_doubt(fine: Dict[str, Any], rough: Dict[str, Any], by_name: Dict[str, Any], need: float) -> set:
    """Sheets for which the forecast of the check for a still finer grid leaves less than the needed factor; "" = the bars, which it takes together."""
    def tops(rep: Dict[str, Any]) -> Dict[str, float]:
        out: Dict[str, float] = {}
        for r in rep["parts"]:
            key = "" if by_name.get(r["part"]) is None or by_name[r["part"]].kind == "spine" else r["part"]
            out[key] = max(out.get(key, 0.0), 1.0 / max(float(r["factor"]), 1e-9))
        return out

    b = tops(rough)
    return {key for key, top in tops(fine).items() if max(top * SCATTER, top + max(top - b.get(key, top), 0.0) / (COARSER - 1.0)) > 0.99 / need}


def _until_it_does_not_buckle(size: Dict[str, Tuple[float, float]], look: Any, bounded: Any, by_name: Dict[str, Any], groups: Any) -> Optional[Dict[str, Tuple[float, float]]]:
    """Slimming may end in buckling, which no stress shows: the sheets (or the bars, when they are what bows) get thicker until none is left."""
    for _ in range(6):
        size, rep = look(size, buckling=True)
        bk = rep.get("buckling") or {}
        if rep.get("error"):
            return None
        if bk.get("ok") is True and (bk.get("lambda_crit") is None or float(bk["lambda_crit"]) >= 1.1 * float(bk.get("target_real") or bk["target"])):
            return size
        lam, goal = float(bk.get("lambda_crit") or 0.0), float(bk.get("target_real") or bk.get("target") or 3.0)
        k = min(1.3, max(1.05, (1.15 * goal / lam) ** 0.45)) if lam > 0.0 else 1.2
        hit = bk.get("part")
        names = {st.name for g in groups if any(st.name == hit for st, _t in g) for st, _t in g} or {q for q in size if by_name[q].kind != "spine"}
        size = bounded({q: (a * k, b * k) if q in names else (a, b) for q, (a, b) in size.items()})
    return size

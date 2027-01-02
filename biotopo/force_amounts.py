"""Is a force of the list computed with its size, and not only with its name?

The list says "Person: 500 kg", the load zone of the project has 20 N. Something carries the force, so nothing is missing, but the
verdict is about 2 kg. This module compares every listed force with what the check really applied: the largest amount that acts at one
time, in the direction of the list, in the unit of the list. Clearly less stops "Holds"; more does not, the card shows both numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import json

import numpy as np

from biotopo.engine.load_habits import acts_in, direction
from biotopo.models import BionicSpec, LoadCase, PlannedForce
from biotopo.notices import check_call, notice, pl_num
from biotopo.plan_forces import G, SNOW, _find_carriers, _newtons, _plate_area_mm2, _top_area_mm2, _total, per_area, placed, pressure_pa, unit_word

ENOUGH = 0.9                                                         # rounding, a grid that covers a plate a little short; a tenth less of a load is far below every safety factor
SIDES = {"x+": (1.0, 0.0), "x-": (-1.0, 0.0), "y+": (0.0, 1.0), "y-": (0.0, -1.0)}
WIND = "wind_kpa"


@dataclass
class Computed:
    """What a check applied. A dynamic factor above 1 is taken out, because the list gives values without it; one below 1 makes the loads smaller and stays."""

    whole: Dict[str, np.ndarray] = field(default_factory=dict)       # load -> newtons (x, y, z), as given
    cases: List[Dict[str, np.ndarray]] = field(default_factory=list)  # per load case: the part of every load that acts in it, with its factor
    density: Dict[str, float] = field(default_factory=dict)          # load -> pascals of the whole load, where its area is known
    push: Dict[str, float] = field(default_factory=dict)             # side -> newtons of a push from that side
    wind_pa: float = 0.0
    wind_n: float = 0.0
    point_n: float = 0.0                                             # the largest single force of a `point` case
    zones: Set[str] = field(default_factory=set)                     # loads that are zones: these follow the gravity of the project
    live_g: float = 1.0


def _own(name: str) -> str:
    return "snow_kpa" if name == SNOW else name


def _part(v: np.ndarray, way: str) -> float:
    """How much of a force counts as one down, up or sideways: all of it when that is its direction, else its share there."""
    if way == direction(v) and np.linalg.norm(v) > 0.0:
        return float(np.linalg.norm(v))
    return max(-float(v[2]), 0.0) if way == "down" else max(float(v[2]), 0.0) if way == "up" else float(np.hypot(v[0], v[1]))


OPPOSITE = {"down": "up", "up": "down", "x+": "x-", "x-": "x+", "y+": "y-", "y-": "y+"}


def _back(cases: Iterable[Dict[str, np.ndarray]], whole: Dict[str, np.ndarray], names: Sequence[str], way: str, weight: Dict[str, float]) -> float:
    """The same for the opposite way: what the carriers give at one time against their own direction, or another load against it."""
    if way in OPPOSITE:
        return _at_once(cases, names, OPPOSITE[way], weight)
    lead = max((whole[n] for n in names), key=lambda v: float(np.hypot(v[0], v[1])), default=np.zeros(3))
    u = np.array([lead[0], lead[1], 0.0]) / max(float(np.hypot(lead[0], lead[1])), 1e-300)
    turned = lambda n, v: _part(v, way) if float(np.dot(v, whole[n])) < 0.0 else max(-float(np.dot(v, u)), 0.0)  # noqa: E731
    return max((sum(turned(n, c[n]) * weight.get(n, 1.0) for n in names if n in c) for c in cases), default=0.0)


def _at_once(cases: Iterable[Dict[str, np.ndarray]], names: Sequence[str], way: str, weight: Dict[str, float]) -> float:
    return max((sum(_part(c[n], way) * weight.get(n, 1.0) for n in names if n in c) for c in cases), default=0.0)


def nominal(spec: BionicSpec) -> Computed:
    """The same from the project alone, before anything was computed."""
    from biotopo.engine.topo_solver import _resolve_effective_loads

    turned, live_g = _resolve_effective_loads(spec)
    custom = spec.loads.primary_load_mode == "custom"
    k = min(float(spec.loads.dynamic_factor), 1.0)
    out = Computed(live_g=live_g)

    def add(name: str, force: Any, pascals: float = 0.0) -> None:
        v = np.asarray(force, float) * k
        if np.linalg.norm(v) > 1e-9:
            out.whole[name] = out.whole.get(name, np.zeros(3)) + v
            if pascals > 0.0:
                out.density[name] = pascals * k

    for z in turned.zones:
        if z.role == "load":
            out.zones.add(z.name)
            add(z.name, np.asarray(z.force_vector, float) * (1.0 if custom else live_g))
    scale2 = float(spec.loads.model_scale) ** 2
    for s in spec.strokes:
        if s.kind == "plate" and float(s.surface_pressure_kpa or 0.0) > 0.0:
            area = _plate_area_mm2(s, spec) * scale2
            add(s.name, (0.0, 0.0, -float(s.surface_pressure_kpa) * 1e-3 * area), float(s.surface_pressure_kpa) * 1e3)
    for s in spec.loads.surface_loads:
        if not s.permanent:
            area = max(_top_area_mm2(spec, s) * scale2, 1e-9)
            total = float(s.total_n if s.total_n is not None else s.kpa * 1e-3 * area)
            add(s.name, (0.0, 0.0, -total), total / area * 1e6)
    if spec.loads.snow_kpa > 0.0:
        add("snow_kpa", (0.0, 0.0, -1e3 * float(spec.loads.snow_kpa)), 1e3 * float(spec.loads.snow_kpa))
    winds = []
    for c in spec.loads.load_cases:
        d, kind = c.model_dump(mode="json", exclude_none=True), c.pattern.lower()
        half = 0.5 if kind.startswith(("half_", "side_")) else 1.0
        out.cases.append({_own(n): out.whole[_own(n)] * s * float(c.factor) * half for n, s in acts_in(d, [SNOW if n == "snow_kpa" else n for n in out.whole]).items() if _own(n) in out.whole})
        _pushed(out, kind, float(c.push_n or 0.0) * k, float(c.factor), bool(out.cases[-1]))
        if kind.startswith("point"):
            out.point_n = max(out.point_n, float(c.P or 0.0) * float(c.factor))
        if kind.startswith(("wind", "wiatr")):
            winds.append(float(c.wind_factor) * float(c.factor))
    if not spec.loads.load_cases:
        out.cases = alone_or_together(out.whole, spec.loads.load_combination == "separate")
    elif spec.loads.wind_kpa > 0.0 and not winds:                             # the check adds both directions with all the loads
        out.cases.append(dict(out.whole))
    out.wind_pa = 1e3 * float(spec.loads.wind_kpa) * k * max(winds, default=1.0)
    out.wind_n = float("inf") if out.wind_pa > 0.0 else 0.0                  # its area is known only after the build
    return out


def alone_or_together(whole: Dict[str, np.ndarray], separate: bool) -> List[Dict[str, np.ndarray]]:
    return [{n: v} for n, v in whole.items()] if separate else [dict(whole)]


def _pushed(out: Computed, kind: str, newtons: float, factor: float, anything: bool) -> None:
    """A push acts where the loads of its case are; without any it does not act at all."""
    if kind.startswith("push_") and anything:
        side = kind[5:] if factor >= 0.0 else kind[5] + {"+": "-", "-": "+"}[kind[6]]
        out.push[side] = max(out.push.get(side, 0.0), newtons * abs(factor))


def from_check(spec: BionicSpec, cases: Sequence[Dict[str, Any]], infos: Sequence[Dict[str, Any]], halves: Sequence[np.ndarray], forces: Dict[str, np.ndarray],
               wind: Optional[Dict[str, np.ndarray]], areas_m2: Dict[str, float], dyn: float, live_g: float) -> Computed:
    """From the vectors the check solves. `cases` empty: all the loads together, or one by one."""
    k, out = 1.0 / max(dyn, 1.0), Computed(live_g=live_g, zones={z.name for z in spec.zones if z.role == "load"})
    nodal = {_own(n): v.reshape(-1, 3) * k for n, v in forces.items()}
    out.whole = {n: v.sum(0) for n, v in nodal.items()}
    out.density = {n: float(np.linalg.norm(v)) / areas_m2[n] for n, v in out.whole.items() if areas_m2.get(n, 0.0) > 0.0}
    winds = []
    for c, info, keep in zip(cases, infos, halves):
        table = {_own(n): s for n, s in acts_in(c, forces).items()}
        out.cases.append({n: (out.whole[n] if keep.all() else nodal[n][keep].sum(0)) * s * float(c["factor"]) for n, s in table.items() if n in nodal})
        _pushed(out, str(c["kind"]), float(c.get("push_n") or 0.0) * min(dyn, 1.0), float(c["factor"]), any(n in nodal for n in table))
        if c["kind"] == "point" and info.get("nodes"):
            out.point_n = max(out.point_n, float(c["P"]) * float(c["factor"]))
        if str(c["kind"]).startswith("wind"):
            winds.append(float(c["wind_factor"]) * float(c["factor"]))
    if not cases:
        out.cases = alone_or_together(out.whole, spec.loads.load_combination == "separate")
    if wind is not None:
        most = max(winds, default=0.0 if cases else 1.0)
        out.wind_pa = 1e3 * float(spec.loads.wind_kpa) * min(dyn, 1.0) * most
        out.wind_n = min(float(np.linalg.norm(v.reshape(-1, 3).sum(0))) for v in (wind["+"], wind["-"])) * k * most
    return out


def outline_area(zone: Any, force: np.ndarray) -> float:
    """Area of a zone in model mm2, seen along its force; endless for a shape without a simple outline."""
    way, long = int(np.argmax(np.abs(force))), "xyz".index(zone.axis)
    if zone.shape == "box":
        size = (2.0 * zone.radius, 2.0 * (zone.hole_radius or zone.radius), float(zone.height))
        return float(np.prod([v for i, v in enumerate(size) if i != way]))
    if zone.shape == "cylinder":
        return float(np.pi * zone.radius ** 2 if way == long else 2.0 * zone.radius * zone.height)
    return float("inf")


def covered_area(cells: np.ndarray, force: np.ndarray) -> float:
    """How many squares of the grid lie under the nodes of a zone, seen along its force. `cells`: whole numbers (N, 3)."""
    a, b = [i for i in range(3) if i != int(np.argmax(np.abs(force)))]
    at = {(int(p), int(q)) for p, q in cells[:, (a, b)]}
    return float(sum((p + 1, q) in at and (p, q + 1) in at and (p + 1, q + 1) in at for p, q in at) or len(at))


# ------------------------------------------------------------------------------------------------ the list beside it
def _number(value: float, unit: str) -> Tuple[str, str]:
    t = f"{float(f'{value:.3g}'):g}"
    return f"{pl_num(t)} {unit_word(unit)}", f"{t} {unit_word(unit)}"


def measure(spec: BionicSpec, seen: Computed) -> Dict[str, Dict[str, Any]]:
    """Every listed force that something carries: {id: {names, want, got, value, ...}}. `want` and `got` in newtons or pascals, `value` in the
    unit of the list and for one piece, `ok` False when clearly less was computed. A force that nothing carries is not here."""
    on = [q for q in spec.loads.forces if q.on and q.value > 0.0]
    found, out = _find_carriers(spec, on), {}
    have = set(seen.whole) | ({WIND} if seen.wind_pa > 0.0 else set())
    names = {q.id: [n for n in dict.fromkeys([*q.carried_by, *found[q.id]]) if n in have] for q in on}
    fits = {n: (1.0 / seen.live_g if n in seen.zones and seen.live_g > 0.0 else 1.0) for n in seen.whole}          # 500 kg is 500 kg on the Moon too, only its weight is smaller

    for q in on:
        mine, way = names[q.id], q.direction
        loads = [n for n in mine if n != WIND]
        if way == "side" and not per_area(q.unit) and _at_once(seen.cases, loads, way, {}) <= 1e-3 * _newtons(q):
            loads = [] if seen.push else loads                                  # a weight is no push; the push of the load cases is one
        row: Dict[str, Any] = {"names": loads, "ids": [q.id], "way": way}
        if way == "any_side" or (way == "side" and not loads):
            if per_area(q.unit):
                if seen.wind_pa <= 0.0:
                    if not loads:
                        continue
                    row.update(want=pressure_pa(q), got=max((seen.density.get(n, 0.0) * _best(seen, n, "side") for n in loads), default=0.0))
                else:
                    row.update(want=pressure_pa(q), got=seen.wind_pa)
            elif WIND in mine:                                                  # an estimate in newtons beside a wind given as pressure: the pressure on the real area is the better number
                row.update(want=_newtons(q), got=seen.wind_n, guess=q.source == "assumed")
            else:
                size = {s: max(seen.push.get(s, 0.0), max((sum(max(float(np.dot(c[n][:2], u)), 0.0) for n in loads if n in c) for c in seen.cases), default=0.0)) for s, u in SIDES.items()}
                if not any(size.values()) and not loads:
                    continue
                row.update(want=_newtons(q), got=max(size.values()))
                if way == "side" and q.both:                                     # pushed and pulled
                    row["back"] = max(min(size[s], size[OPPOSITE[s]]) for s in SIDES)
                missing = [s for s, n in size.items() if n < ENOUGH * _newtons(q)]
                if way == "any_side" and missing and len(missing) < 4:
                    row["only"] = [s for s in SIDES if s not in missing]
        elif not loads:
            continue
        elif per_area(q.unit):
            known = [n for n in loads if n in seen.density]
            if not known:
                continue
            row.update(want=pressure_pa(q), got=min(seen.density[n] * _best(seen, n, way) for n in known))
            if q.both:
                row["back"] = min(seen.density[n] * _back(seen.cases, seen.whole, [n], way, {}) / max(float(np.linalg.norm(seen.whole[n])), 1e-300) for n in known)
        else:
            weight = fits if q.unit == "kg" else {}
            mates = [p for p in on if p.direction == way and not per_area(p.unit) and set(names[p.id]) & set(loads)]
            got = _at_once(seen.cases, loads, way, weight)
            row.update(want=_newtons(q), got=max(got, seen.point_n) if q.instead and way == "down" else got)
            if q.both:
                row["back"] = _back(seen.cases, seen.whole, loads, way, weight)
            if len(mates) > 1:                                                  # one carrier, several forces: each has its share
                row["share"] = got * _newtons(q) / _total(mates)
        shown = row.get("share", row["got"])
        row["value"] = None if not np.isfinite(shown) else shown / (1.0 if q.unit == "N" else 1e3 if q.unit == "kPa" else G) / (1 if per_area(q.unit) else q.times)
        row["one_way"] = row["got"] >= ENOUGH * row["want"] > row.get("back", np.inf)
        row["ok"] = bool(row.get("guess") or (row["got"] >= ENOUGH * row["want"] and "only" not in row and not row["one_way"]))
        out[q.id] = row
    for group in _sharing([q for q in on if q.id in out and q.direction != "any_side" and out[q.id]["names"]], out):
        weights = [q for q in group if not per_area(q.unit)]
        if len(group) < 2 or not weights or not all(out[q.id]["ok"] for q in group):
            continue
        all_names = list(dict.fromkeys(n for q in group for n in out[q.id]["names"]))
        spread = sum(pressure_pa(q) * float(np.linalg.norm(seen.whole[n])) / seen.density[n] for q in group if per_area(q.unit) for n in out[q.id]["names"] if n in seen.density)
        want, got = _total(weights) + spread, _at_once(seen.cases, all_names, group[0].direction, fits if all(q.unit != "N" for q in group) else {})
        if got < ENOUGH * want:                                                 # each of them fits, all of them together do not
            for q in group:
                out[q.id].update(ok=False, ids=[p.id for p in group], names=all_names, want=want, got=got, together=True)
    return out


def _best(seen: Computed, name: str, way: str) -> float:
    """The largest part of a load that acts at once in this direction, 0-1 and more with a factor."""
    return max((_part(c[name], way) for c in seen.cases if name in c), default=0.0) / max(float(np.linalg.norm(seen.whole[name])), 1e-300)


def _sharing(items: Sequence[PlannedForce], rows: Dict[str, Dict[str, Any]]) -> List[List[PlannedForce]]:
    out: List[List[PlannedForce]] = []
    for q in items:
        near = [g for g in out if g[0].direction == q.direction and any(set(rows[p.id]["names"]) & set(rows[q.id]["names"]) for p in g)]
        out = [g for g in out if g not in near] + [[p for g in near for p in g] + [q]]
    return out


def too_small(spec: BionicSpec, rows: Dict[str, Dict[str, Any]], named: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """The listed forces that were computed with clearly less, for the verdict and the notice. `named`: loads the verdict names anyway."""
    named, said, out = set(named), set(), []
    for q in spec.loads.forces:
        r = rows.get(q.id)
        if r is None or r["ok"] or q.id in said or set(r["names"]) & named:
            continue
        said.update(r["ids"])
        group = [p for p in spec.loads.forces if p.id in r["ids"]]
        unit = q.unit if per_area(q.unit) or all(p.unit == q.unit for p in group) else "N"
        div = 1.0 if unit == "N" else 1e3 if unit == "kPa" else G
        listed, computed = _number(r["want"] / div, unit), _number(r["got"] / div, unit)
        labels = [" + ".join(getattr(p.label, lang) or p.id for p in group) for lang in ("pl", "en")]
        out.append({"name": q.id, "ids": list(r["ids"]), "label": dict(zip(("pl", "en"), labels)), "direction": q.direction, "listed": dict(zip(("pl", "en"), listed)), "computed": dict(zip(("pl", "en"), computed)),
                    "share": round(r["got"] / r["want"], 3), **({"only": r["only"]} if "only" in r else {}), **({"back": dict(zip(("pl", "en"), _number(r["back"] / div, unit))) if r["back"] > 1e-3 * r["want"] else None} if r["one_way"] else {})})
    return out


_WAY = {"down": ("w dół", "down"), "up": ("w górę", "upwards"), "side": ("w bok", "sideways"), "any_side": ("z boku", "from the side")}


def words(rows: Sequence[Dict[str, Any]], limit: int = 4) -> Tuple[str, str]:
    """„Osoba”: na liście 500 kg, policzono 2,04 kg"""
    out = []
    for i, lang in enumerate(("pl", "en")):
        said = []
        for r in rows[:limit]:
            size, way = r["listed"][lang], _WAY[r["direction"]][i]
            if "only" in r:
                sides = ", ".join(s.replace("-", "−") for s in r["only"])
                what = (f"na liście {size} z każdej strony, policzono tylko w kierunku {sides}", f"{size} from every side on the list, computed only towards {sides}")[i]
            elif "back" in r:
                less = (f"policzono {r['back']['pl']}" if r["back"] else "nie policzono nic", r["back"]["en"] if r["back"] else "nothing")[i]
                what = (f"na liście {size} {way} i odwrotnie, a w drugą stronę {less}", f"{size} {way} and the opposite way on the list, {less} computed the opposite way")[i]
            elif r["share"] < 0.001:
                what = (f"na liście {size} {way}, a w tym kierunku nie policzono nic", f"{size} {way} on the list, nothing computed in that direction")[i]
            else:
                what = (f"na liście {size}, policzono {r['computed']['pl']}", f"{size} on the list, {r['computed']['en']} computed")[i]
            said.append(f"{('„', '“')[i]}{r['label'][lang]}”: {what}")
        out.append("; ".join(said) + (f" (+{len(rows) - limit})" if len(rows) > limit else ""))
    return out[0], out[1]


# ------------------------------------------------------------------------------------------------ the button
def _scale_one(spec: BionicSpec, name: str, k: float) -> None:
    for z in spec.zones:
        if z.role == "load" and z.name == name:
            z.force_vector = tuple(round(float(v) * k, 3) for v in z.force_vector)
    for s in spec.strokes:
        if s.name == name and float(s.surface_pressure_kpa or 0.0) > 0.0:
            s.surface_pressure_kpa = round(float(s.surface_pressure_kpa) * k, 6)
    for s in spec.loads.surface_loads:
        if s.name == name and not s.permanent:
            s.total_n, s.kpa = (None, round(float(s.kpa) * k, 6)) if s.total_n is None else (round(float(s.total_n) * k, 3), None)
    if name == "snow_kpa":
        spec.loads.snow_kpa = round(float(spec.loads.snow_kpa) * k, 6)


def _whole_case(spec: BionicSpec, seen: Computed, names: Sequence[str], way: str, label: str) -> None:
    """The project has the whole force, but no load case does (half of it, a small factor, one by one): one more case with all of it."""
    cased = lambda ns: [SNOW if n == "snow_kpa" else n for n in ns]  # noqa: E731
    cases = list(spec.loads.load_cases) or [LoadCase(name=n, zones=[n]) for n in cased(seen.whole)]
    beside = max(seen.cases[: len(cases)], key=lambda c: sum(_part(c[n], way) for n in names if n in c), default={})
    zones = cased(dict.fromkeys([*names, *(n for n, v in beside.items() if float(np.dot(v, seen.whole[n])) > 0.0)]))
    taken, name, i = {c.name for c in cases}, label, 2
    while name in taken:
        name, i = f"{label} {i}", i + 1
    spec.loads.load_cases = [*cases, LoadCase(name=name, zones=zones)]


def _push_again(spec: BionicSpec, q: PlannedForce, newtons: float) -> bool:
    """The project already pushes, with less or not from every side: its own push cases get the size of the list, and the missing sides are
    copies of them. So the push stays with the loads the designer put it with."""
    own = [c for c in spec.loads.load_cases if c.pattern.startswith("push_") and float(c.factor) > 0.0]
    if not own:
        return False
    for c in own:
        c.push_n = max(float(c.push_n or 0.0), round(newtons / float(c.factor), 3))
    there = {c.pattern[5:] for c in own}
    for side in SIDES if q.direction == "any_side" else [OPPOSITE[s] for s in sorted(there)] if q.both else ():
        if side not in there:
            like = next((c for c in own if c.pattern[5] == side[0]), own[0])
            spec.loads.load_cases.append(like.model_copy(deep=True, update={"name": f"push_{side}", "pattern": f"push_{side}"}))
    q.carried_by = [n for n in q.carried_by if n == WIND]
    return True


def _other_way(spec: BionicSpec, seen: Computed, q: PlannedForce, names: Sequence[str], factor: float) -> None:
    """Load cases in which the force acts the opposite way: alone, because a weight would hide it, and a sideways one also with the heaviest
    weights. The present cases stay."""
    cased = lambda ns: [SNOW if n == "snow_kpa" else n for n in ns]  # noqa: E731
    cases = list(spec.loads.load_cases) or ([LoadCase(name=n, zones=[n]) for n in cased(seen.whole)] if spec.loads.load_combination == "separate" and len(seen.whole) > 1 else [LoadCase(name="full")])
    label, taken = q.label.pl or q.id, {c.name for c in cases}
    name = next(n for n in (f"{label}, odwrotnie", *(f"{label}, odwrotnie {i}" for i in range(2, 99))) if n not in taken)
    one = {"reverse": cased(names)[0], "factor": round(factor, 4)} if len(names) == 1 else {"factor": -round(factor, 4)}
    more = [LoadCase(name=name, zones=cased(names), **one)]
    heavy = max(seen.cases, key=lambda c: sum(max(-float(v[2]), 0.0) for n, v in c.items() if n not in names), default={})
    weights = [n for n, v in heavy.items() if n not in names and v[2] < 0.0]
    if q.direction == "side" and len(names) == 1 and weights:
        more.append(LoadCase(name=f"{name} + full", zones=cased([*names, *weights]), reverse=one["reverse"], factor=max(one["factor"], 1.0)))
    spec.loads.load_cases = [*cases, *more]


def raised(spec: BionicSpec, seen: Computed) -> BionicSpec:
    """The project with every listed force at least as large as on the list. The form, the places and the load cases stay; what has no
    share in the direction of the list is turned there (a zone), put on top of the thing (a weight) or added as a push."""
    out = spec.model_copy(deep=True)
    if out.loads.primary_load_mode == "custom" and any(not r["ok"] for r in measure(out, seen).values()):
        out.loads.primary_load_mode = "auto"                                   # one direction for all the forces hides those of the list
        seen = nominal(out)
    done: Set[str] = set()
    least = max(min(float(out.loads.dynamic_factor), 1.0), 1e-9)
    for qid, r in measure(out, seen).items():
        if r["ok"] or qid in done:
            continue
        done.update(r["ids"])
        q = next(p for p in out.loads.forces if p.id == qid)
        way, names, want, got = q.direction, r["names"], r["want"], r["got"]
        if r["one_way"] and names and "only" not in r:
            _other_way(out, seen, q, names, 1.0)
            continue
        if way == "any_side" or not names:
            if per_area(q.unit):
                out.loads.wind_kpa = round(max(float(out.loads.wind_kpa), 1e-9) * want / got if got > 0.0 else want / 1e3 / least, 6)
            elif not _push_again(out, q, want / least):
                out = placed(out, [qid], push_n=want / least)
            continue
        if per_area(q.unit) and not r.get("together"):
            for n in names:
                mine = seen.density.get(n, 0.0) * _best(seen, n, way)
                if 0.0 < mine < want:
                    _scale_one(out, n, want / mine)
            continue
        zones = [z for z in out.zones if z.role == "load" and z.name in names]
        if way == "side" and got < 1e-3 * want:
            out = placed(out, [qid], push_n=want / least)
            continue
        cases = seen.cases
        if way in ("down", "up") and any(direction(z.force_vector) != way for z in zones) and all(z.name in names for z in zones):
            up = np.array([0.0, 0.0, 1.0 if way == "up" else -1.0])
            turned = {z.name for z in zones if direction(z.force_vector) != way}
            whole = {n: up * float(np.linalg.norm(seen.whole[n])) if n in turned else seen.whole[n] for n in names}
            size = {n: float(np.dot(seen.whole[n], seen.whole[n])) or 1.0 for n in names}
            cases = [{n: whole[n] * float(np.dot(c[n], seen.whole[n])) / size[n] for n in names if n in c} for c in cases]
            for z in zones:
                if z.name in turned:
                    z.force_vector = tuple(float(v) for v in up * round(float(np.linalg.norm(z.force_vector)), 3))
        fits = {n: 1.0 / seen.live_g for n in names if n in seen.zones and seen.live_g > 0.0} if q.unit == "kg" else {}
        got, full = _at_once(cases, names, way, fits), _at_once([seen.whole], names, way, fits)
        if got <= 1e-3 * want:
            if way == "down":
                out = placed(out, [qid])
            continue
        met = len(names) == 1 or q.times > 1 or any(sum(n in c for n in names) > 1 for c in cases)      # else the same person in two places, never at both
        if cases is seen.cases and met and full >= ENOUGH * want:
            _whole_case(out, seen, names, way, q.label.pl or q.id)
        else:
            for n in names:
                _scale_one(out, n, want / got)
    return BionicSpec.model_validate(out.model_dump())


MOST_RAISED = 3.0                                                    # times: a force missing by more is no matter of the built shape, somebody has to look at it


def _only_larger(old: BionicSpec, new: BionicSpec) -> bool:
    """Do the two projects differ only in the size of forces that are there already, none of them smaller and none in another direction?"""
    a, b = old.model_dump(mode="json"), new.model_dump(mode="json")

    def grew(p: Any, q: Any) -> bool:
        p, q = (np.atleast_1d(np.asarray([0.0 if v is None else v for v in np.atleast_1d(np.asarray(x, dtype=object))], float)) for x in (p, q))
        n0, n1 = float(np.linalg.norm(p)), float(np.linalg.norm(q))
        return n0 > 0.0 and n0 * (1.0 - 1e-6) <= n1 <= 1.05 * MOST_RAISED * n0 and float(np.dot(p, q)) >= (1.0 - 1e-5) * n0 * n1

    def same(p: Any, q: Any) -> bool:
        return p == q or grew(p, q)

    for x, y in zip(a["zones"], b["zones"]):
        if x["role"] == "load":
            if not same(x.pop("force_vector"), y.pop("force_vector")):
                return False
    for x, y in zip(a["strokes"], b["strokes"]):
        if not same(x.pop("surface_pressure_kpa", 0.0), y.pop("surface_pressure_kpa", 0.0)):
            return False
    for x, y in zip(a["loads"]["surface_loads"], b["loads"]["surface_loads"]):
        if any(not same(x.pop(k, None), y.pop(k, None)) for k in ("kpa", "total_n")):
            return False
    return same(a["loads"].pop("snow_kpa"), b["loads"].pop("snow_kpa")) and a == b


def as_listed(spec: BionicSpec, seen: Computed, rows: Sequence[Dict[str, Any]]) -> Optional[Tuple[BionicSpec, str, str]]:
    """After a body is built: the forces of the list that are in their right place and only too small, set to the list; with one sentence about it.

    A pressure drawn for a whole bench presses on less when the built bench is narrower. None when anything else would have to change (another place,
    direction or load case), when more than `MOST_RAISED` times is missing, or when the designer did not say himself what carries the force: then the
    button of the notice asks."""
    if not rows:
        return None
    found, by_id = measure(spec, seen), {q.id: q for q in spec.loads.forces}
    for r in rows:
        q, m = by_id.get(r["name"]), found.get(r["name"])
        if q is None or m is None or "only" in r or "back" in r or m.get("together") or q.direction == "any_side" or float(r["share"]) * MOST_RAISED < 1.0 or not m["names"] or not set(m["names"]) <= set(q.carried_by):
            return None
    try:
        done = raised(spec, seen)
    except ValueError:                                                          # beyond the limits of the project
        return None
    if done == spec or not _only_larger(spec, done):
        return None
    pl, en = ("; ".join(f"{a}{r['label'][k]}{b}: {r['computed'][k]} → {r['listed'][k]}" for r in rows) for k, a, b in (("pl", "„", "”"), ("en", "“", "”")))
    return done, f"Po zbudowaniu bryły siła wypadła mniejsza niż na liście, więc program ustawił ją według listy ({pl}).", f"On the built body the force came out smaller than on the list, so the program set it as listed ({en})."


def fingerprint(spec: BionicSpec) -> str:
    """The loads of a project: has anybody changed them since the designer wrote them?"""
    d = spec.model_dump(mode="json", include={"zones", "strokes", "loads"})
    return json.dumps([[z for z in d["zones"] if z["role"] == "load"], [[x["name"], x.get("surface_pressure_kpa")] for x in d["strokes"]], d["loads"]], sort_keys=True)


def match_list(spec: BionicSpec) -> BionicSpec:
    """A new design of an AI presses at least as hard as the list says; the person who read the list expects that number."""
    seen = nominal(spec)
    if all(r["ok"] for r in measure(spec, seen).values()):
        return spec
    try:
        return raised(spec, seen)
    except ValueError:                                                          # a value beyond the limits of the project: the check names it
        return spec


def small_notice(spec: BionicSpec, seen: Computed, rows: Sequence[Dict[str, Any]], in_project: bool = True) -> Optional[Dict[str, Any]]:
    """`fix` sets the forces as on the list, `skip` puts the computed numbers on the list."""
    if not rows:
        return None
    pl, en = words(rows)
    out = notice(
        "listed_force_smaller",
        f"Policzono mniej, niż jest na liście sił. {pl}. Werdykt obejmuje tylko to, co policzono. Ustaw siłę według listy (przycisk) albo popraw listę, jeśli to ona się myli.",
        f"Less was computed than the list of forces says. {en}. The verdict covers only what was computed. Set the force as on the list (button), or correct the list if it is the one that is wrong.")
    if not in_project:
        return {**out, "call": check_call()}
    try:
        done = raised(spec, seen)
    except ValueError:                                                          # beyond the limits of the project, e.g. more snow than it can hold
        done = spec
    if done != spec:
        before, new = spec.model_dump(mode="json"), done.model_dump(mode="json")
        patch: Dict[str, Any] = {k: new[k] for k in ("zones", "strokes") if new[k] != before[k]}
        patch["loads"] = {k: v for k, v in new["loads"].items() if v != before["loads"][k]}
        out["fix"] = {"pl": "Ustaw siłę według listy i policz", "en": "Set the force as on the list and check", "patch": {k: v for k, v in patch.items() if v}}
    values = measure(spec, seen)
    small = {i for r in rows for i in r["ids"]}

    def corrected(q: PlannedForce) -> Dict[str, Any]:
        r = values.get(q.id) or {}
        v = float(r.get("value") or 0.0)
        change = {} if q.id not in small else {"both": False} if r.get("one_way") else {"on": False} if "only" in r or v < 1e-3 * q.value else {"value": float(f"{min(v, q.value):.3g}"), "source": "user"}
        return q.model_copy(update=change).model_dump(mode="json")

    out["skip"] = {"pl": "Popraw listę według policzonego", "en": "Correct the list to what was computed", "patch": {"loads": {"forces": [corrected(q) for q in spec.loads.forces]}}}
    return out


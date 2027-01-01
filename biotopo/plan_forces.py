"""The forces of a design in plain words: proposed from the description, changed by the user, put into the project, and read back from the check.

The list has one source, the task of the force sketch (`AIRouter.force_task`). A number of the user is kept exactly. A guess of
the AI is a hint: the designer may answer it in its own way and the form stays free. After the build the list says what was
really computed, also when it differs from the proposal.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from biotopo.engine.load_habits import acts_in, direction, joined, left_out, left_out_words, push_matters, push_size, with_push
from biotopo.models import BionicSpec, FunctionalZone, LoadCase, PlannedForce, SurfaceLoad, Words
from biotopo.notices import notice, pl_num

G = 9.81
SNOW = "snieg"                                                       # the snow of `snow_kpa` in the load cases of the check
SIDE = "side"                                                        # id of the push that follows from the weight by a rule
ASK = Words(pl="Co ma to utrzymać? Wpisz ciężar albo dodaj siłę poniżej.", en="What should it hold? Enter a weight or add a force below.")
NOTHING = Words(pl="Ta rzecz nie dźwiga nic poza sobą, więc nie ma tu sił do policzenia.", en="This thing carries nothing but itself, so there are no forces to compute here.")
SILENT = Words(pl="AI nie podało sił. Co ma to utrzymać?", en="The AI named no forces. What should it hold?")
RULE = Words(pl="10% ciężaru, który rzecz niesie: przybliżenie, nie norma.", en="10% of the weight the thing carries: a rule of thumb, not a standard.")
BY_HAND = Words(pl="Ustawione ręcznie w zakładce Fizyka.", en="Set by hand in the Physics tab.")

_ASKED = re.compile(r"\b(jakie|jaka|zaproponuj\w*|podpowiedz\w*|dobierz\w*|wypisz|podaj)\b.{0,40}\b(sily|sile|sil|obciazeni\w+|obciazen)\b|\bco\b.{0,30}\b(wytrzymac|utrzymac|udzwignac|uniesc)\b"
                    r"|\b(what|which|suggest|propose|list|choose|pick)\b.{0,40}\b(forces?|loads?)\b|\bwhat\b.{0,30}\b(hold|carry|withstand|support)\b")


def asks_for_forces(text: str) -> bool:
    """Does this message to the assistant ask which forces the thing has to stand?"""
    plain = unicodedata.normalize("NFKD", text.lower().replace("ł", "l")).encode("ascii", "ignore").decode()
    return bool(_ASKED.search(plain))


# ------------------------------------------------------------------------------------------------ from the description
_LOAD = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*(kn/m2|kn/m²|kpa|kg/m2|kg/m²|kn|kg|kilo(?:gram\w*)?|n|niuton\w*|newtons?|ton(?:y|a|nes?|s)?|t|lbs?|pounds?)(?![\w/])", re.I)
_OWN = re.compile(r"(wa[żz][yąe]\w*|masa\s+w[łl]asna|lżejsz\w+|weigh\w*|lighter|own\s+(?:weight|mass))\W+(?:\w+\W+){0,3}$", re.I)

_PUSH = re.compile(r"(wiatr\w*|wind|pchni[ęe]\w*|push\w*|z\s+boku|sideways)\W+(?:\w+\W+){0,3}$", re.I)


def said_loads(prompt: str) -> List[Tuple[float, str]]:
    """Loads given as numbers in the description, as (value, unit): kg and kg/m2 press down, N is a push from the side. The weight of the thing itself is no load."""
    out: List[Tuple[float, str]] = []
    for m in _LOAD.finditer(prompt or ""):
        if _OWN.search(prompt[: m.start()]):
            continue
        v, u = float(m.group(1).replace(",", ".")), m.group(2).lower().replace("²", "2")
        if u in ("kn/m2", "kpa", "kg/m2"):
            row = (v if u == "kg/m2" else v * 1000.0 / G, "kg/m2")
        elif u == "kn" or u.startswith(("niuton", "newton")) or u == "n":
            newtons = v * (1000.0 if u == "kn" else 1.0)
            row = (newtons, "N") if _PUSH.search(prompt[: m.start()]) else (newtons / G, "kg")
        else:
            row = (v * (1000.0 if u[0] == "t" else 0.45359 if u[0] in "lp" else 1.0), "kg")
        row = (_round(row[0], True), row[1])
        if row[0] > 0.0 and row not in out:
            out.append(row)
    return out[:4]


def _round(v: float, exact: bool = False) -> float:
    """Three digits; a guess gets fewer when they say the same (101.9 kg is 100 kg)."""
    return next((float(f"{v:.{n}g}") for n in (1, 2) if not exact and abs(float(f"{v:.{n}g}") - v) <= 0.025 * v), float(f"{v:.3g}"))


def from_words(prompt: str) -> List[PlannedForce]:
    """Without an AI: only the numbers of the description."""
    why = Words(pl="Liczba z Twojego opisu.", en="The number from your description.")
    label = {"kg": Words(pl="Ciężar", en="Weight"), "kg/m2": Words(pl="Obciążenie powierzchni", en="Load on the surface"), "N": Words(pl="Pchnięcie z boku", en="Push from the side")}
    return [PlannedForce(id=f"F{i}", label=label[u], value=v, unit=u, direction="any_side" if u == "N" else "down", why=why, source="described") for i, (v, u) in enumerate(said_loads(prompt), 1)]


def _words(given: Optional[Words], name: str) -> Words:
    pl, en = (given.pl, given.en) if given is not None else ("", "")
    return Words(pl=pl or en or name, en=en or pl or name)


def from_task(task: Any, prompt: str = "") -> List[PlannedForce]:
    """The surfaces and loads of a sketch task as a list for people, and a push from the side where it has a lever arm."""
    from biotopo.engine.force_sketch import UNITS_MM

    k, numbers = UNITS_MM[task.units], said_loads(prompt)
    out: List[PlannedForce] = []
    at: List[Any] = []
    down: List[Tuple[float, bool]] = []

    def add(row: Any, value: float, unit: str, direction: str, both: bool = False, area: Optional[float] = None) -> None:
        if value <= 0.0:
            return
        same = next((n for n in numbers if n[1] == unit and abs(n[0] - value) <= 0.02 * value), None)      # a number of the description, also when the model did not mark it
        said = same is not None or bool(row.said and numbers)                                              # and no "from your description" when there is no number there
        if same:
            numbers.remove(same)
        q = PlannedForce(id=f"F{len(out) + 1}", label=_words(row.label, row.name or "?"), value=_round(value, said), unit=unit, direction=direction, both=both, instead=row.instead,
                         why=_words(row.why, ""), source="described" if said else "assumed", area_m2=area)
        twin = next((o for o in out if (o.label, o.value, o.unit, o.direction, o.area_m2) == (q.label, q.value, q.unit, q.direction, q.area_m2)), None)
        if twin is not None:
            twin.times += 1
        else:
            out.append(q)

    for s in task.surfaces:
        area = (s.x[1] - s.x[0]) * (s.y[1] - s.y[0]) * k * k * 1e-6
        total = float(s.total_n) if s.total_n is not None else float(s.kpa) * 1e3 * area
        down.append((total, s.instead))
        at += [(s.x[0], s.y[0], s.z), (s.x[1], s.y[1], s.z)]
        add(s, *((float(s.kpa) * 1e3 / G, "kg/m2") if s.kpa is not None else (total / G, "kg")), "down", area=_round(area, True) if s.kpa is not None and area > 0.0 else None)
    for ld in task.loads:
        f = np.asarray(ld.force_n, float)
        size, way = float(np.linalg.norm(f)), direction(f)
        down.append((max(-float(f[2]), 0.0), ld.instead))
        at.append(tuple(np.mean(ld.box, axis=1)) if ld.box is not None else ld.at)
        add(ld, size / G if way == "down" else size, "kg" if way == "down" else "N", way, ld.either_way)
    wind, rule = float(task.wind_n or 0.0), push_size(max(sum(n for n, instead in down if not instead), max((n for n, instead in down if instead), default=0.0)))
    corners = [np.array(s.box, float).T if s.box is not None else np.array([s.at, s.at], float) for s in task.supports]
    if wind > 0.0 and wind >= rule:
        out.append(PlannedForce(id=SIDE, label=Words(pl="Wiatr z boku", en="Wind from the side"), value=_round(wind), unit="N", direction="any_side", why=_words(task.wind_why, ""), source="assumed"))
    elif rule > 0.0 and push_matters(np.array(at, float), corners, 0.25):
        out.append(PlannedForce(id=SIDE, label=Words(pl="Pchnięcie z boku", en="Push from the side"), value=rule, unit="N", direction="any_side", why=RULE, source="assumed"))
    return out


def set_by_hand(items: List[PlannedForce], overrides: Optional[Dict[str, Any]]) -> List[PlannedForce]:
    """A weight, snow or wind from the Physics tab takes the place of the same thing on the list, so that nothing counts twice."""
    o = dict(overrides or {})
    o = {**o, **(o.get("loads") if isinstance(o.get("loads"), dict) else {}), **{k[6:]: v for k, v in o.items() if k.startswith("loads.")}}

    def number(key: str) -> float:
        try:
            return max(float(o.get(key) or 0.0), 0.0)
        except (TypeError, ValueError):
            return 0.0

    def put(value: float, unit: str, direction: str, label: Words, same: List[PlannedForce]) -> None:
        if value <= 0.0:
            return
        old = max(same, key=lambda q: q.value, default=None)
        new = PlannedForce(id=old.id if old else f"M{len(items) + 1}", label=old.label if old else label, value=_round(value, True), unit=unit, direction=direction, why=BY_HAND, source="user")
        items[:] = [new if q is old else q for q in items] + ([] if old else [new])

    put(number("live_load_mass_kg"), "kg", "down", Words(pl="Ciężar", en="Weight"), [q for q in items if q.direction == "down" and q.unit == "kg"])
    put(number("snow_kpa") * 1e3 / G, "kg/m2", "down", Words(pl="Śnieg", en="Snow"), [q for q in items if q.direction == "down" and q.unit == "kg/m2"])
    wind = number("wind_kpa")
    if wind > 0.0:
        items[:] = [q for q in items if q.direction != "any_side" or q.why == RULE]
        put(wind, "kPa", "any_side", Words(pl="Wiatr", en="Wind"), [])
    return _follow_rule(items)


def _follow_rule(items: List[PlannedForce]) -> List[PlannedForce]:
    """The push that is a share of the weight follows a weight that somebody changed; per square metre the total is not known yet."""
    down = [q for q in items if q.on and q.direction == "down"]
    if any(q.source == "user" or not q.on for q in items) and all(q.unit == "kg" for q in down):
        weight = max(sum(q.value * q.times for q in down if not q.instead), max((q.value for q in down if q.instead), default=0.0))
        items[:] = [q if q.id != SIDE or q.why != RULE or q.source == "user" else q.model_copy(update={"value": push_size(weight * G)}) for q in items]
        items[:] = [q for q in items if q.id != SIDE or q.value > 0.0]
    return items


def plan_forces(prompt: str, router: Any = None, provider: str = "heuristic_bionic", model_name: Optional[str] = None, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """{items, say, by}: the forces for a description. `say`: a question or a sentence when there is nothing to list."""
    say: Optional[Words] = None
    by, items = "words", from_words(prompt)
    if router is not None and provider not in ("heuristic_bionic", "heuristic_assistant", "antigravity_mcp"):
        try:
            task = router.force_task(prompt, provider, model_name)
            by, items, say = "ai", [] if task is None else from_task(task, prompt), NOTHING if task is None else None
        except Exception as exc:                                              # no answer or a wrong one: the numbers of the description stay
            logging.getLogger(__name__).info("The AI gave no forces: %s", exc)
            say = None if items else SILENT
    items = set_by_hand(items, overrides)
    if not items and say is None:
        say = ASK
    return {"items": [q.model_dump(mode="json") for q in items], "say": say.model_dump() if say is not None and not items else None, "by": by, "prompt": prompt}


def clean(raw: Any) -> List[PlannedForce]:
    """A list that comes from a client: what cannot be read is left out, every id is there once."""
    out: Dict[str, PlannedForce] = {}
    for i, row in enumerate(raw if isinstance(raw, (list, tuple)) else [], 1):
        try:
            q = row.model_copy(deep=True) if isinstance(row, PlannedForce) else PlannedForce.model_validate(row)
        except ValueError:
            continue
        q.id = q.id if q.id and q.id not in out else f"U{i}"
        q.label = _words(q.label, "?")
        q.carried_by = []
        out[q.id] = q
    return list(out.values())[:12]


# ------------------------------------------------------------------------------------------------ into the project
_UNIT_PL = {"kg/m2": "kg na każdy m²"}
_WAY = {"down": "w dół", "up": "w górę", "side": "w bok albo skośnie", "any_side": "z każdej strony"}


def for_the_designer(raw: Any) -> str:
    """The list for the AI that draws the form: numbers of the user as they are, guesses as a hint. No places and no shapes."""
    items = clean(raw)

    def line(q: PlannedForce) -> str:
        times = f"{q.times} × " if q.times > 1 else ""
        return f"- {q.id} {q.label.pl}: {times}{q.value:g} {_UNIT_PL.get(q.unit, q.unit)} {_WAY[q.direction]}{' i odwrotnie' if q.both else ''}{', zamiast pozostałych ciężarów' if q.instead else ''}"

    given = [line(q) for q in items if q.on and q.source != "assumed" and q.direction != "any_side"]
    guess = [line(q) for q in items if q.on and q.source == "assumed" and q.direction != "any_side"]
    side = [line(q) for q in items if q.on and q.direction == "any_side"]
    off = [q.label.pl for q in items if not q.on]
    if not items:                                                             # None: nobody asked; an empty list: the answer is that it carries nothing
        return "" if raw is None else "\nSIŁY: ta rzecz nie dźwiga nic poza sobą. Nie dodawaj stref `load`, obciążonych płyt, śniegu, wiatru ani uderzeń.\n"
    rows = ["", "SIŁY (robocze, bez zapasu; mówią, co rzecz ma utrzymać, a nie jak ma wyglądać):"]
    rows += ["Podane przez użytkownika, zachowaj wartości:", *given] if given else []
    rows += ["Przypuszczenia z opisu, tylko podpowiedź; dobierz je po swojemu, gdy forma pracuje inaczej:", *guess] if guess else []
    rows += ["Pchnięcie z boku program sam dopisze do kontroli, nie dodawaj go:", *side] if side else []
    rows += [f"Wyłączone przez użytkownika, nie dodawaj: {', '.join(off)}."] if off else []
    if given or guess:
        rows.append("Lista nie jest zamknięta: gdy brakuje siły, która decyduje (np. wiatru na dworze), dodaj ją jak zwykle.")
        rows.append("Zapisz je tak jak zwykle (strefy `load`, obciążone płyty, `snow_kpa`), a w `loads.forces` podaj tylko, co którą siłę niesie: "
                    '`[{"id": "F1", "carried_by": ["nazwa strefy load albo płyty"]}]`; śnieg z `snow_kpa` ma nazwę `snow_kpa`.'
                    + (" Ciężary, które nie działają naraz, rozdziel w `load_cases`." if any(q.instead and q.on for q in items) else "")
                    + " Gdy podajesz `zones` w `load_cases`, wpisz tam też obciążone płyty, a śnieg jako `snieg`: czego nie ma w żadnym przypadku, tego nikt nie policzy.")
    return "\n".join([*rows, ""])


def _fold(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", unicodedata.normalize("NFKD", str(text).lower().replace("ł", "l")).encode("ascii", "ignore").decode())


def _plate_area_mm2(st: Any, spec: BionicSpec) -> float:
    """Of the top, seen from above, with the width the plate really has: its own `width_*`, or the radii, without round corners and openings."""
    from biotopo.engine.plate_load import plan_area, plate_half_dims
    from biotopo.engine.topo_solver import _plate_outer_normal

    cuts = [c for c in spec.strokes if c.kind == "cutout" and c.points and (not c.applies_to or st.name in c.applies_to or (st.group or "") in c.applies_to)]
    if st.corner_mm or cuts:                                          # a round table is a fifth smaller than its box: its cups would weigh too little
        return plan_area(st, cuts) * abs(float(_plate_outer_normal(st)[2]))
    w0, w1, _t0, _t1 = plate_half_dims(st)
    return float(np.linalg.norm(np.diff(np.asarray(st.points, float), axis=0), axis=1).sum()) * (w0 + w1) * abs(float(_plate_outer_normal(st)[2]))


def _top_area_mm2(spec: BionicSpec, s: SurfaceLoad) -> float:
    """Roughly: the named range, or the whole outline of the thing."""
    (bx, by), (x, y) = spec.bounding_box_mm[:2], (s.x_mm, s.y_mm)
    return float((bx if x is None else x[1] - x[0]) * (by if y is None else y[1] - y[0]))


def carriers(spec: BionicSpec) -> Dict[str, np.ndarray]:
    """Everything in the project that presses, pulls or pushes, as newtons (x, y, z). Snow counts as one newton per pascal, its area is known only after the build."""
    scale2 = float(spec.loads.model_scale) ** 2
    out = {z.name: np.asarray(z.force_vector, float) for z in spec.zones if z.role == "load"}
    out.update({s.name: np.array([0.0, 0.0, -float(s.surface_pressure_kpa) * 1e-3 * _plate_area_mm2(s, spec) * scale2]) for s in spec.strokes if s.kind == "plate" and float(s.surface_pressure_kpa or 0.0) > 0.0})
    out.update({s.name: np.array([0.0, 0.0, -float(s.total_n if s.total_n is not None else s.kpa * 1e-3 * _top_area_mm2(spec, s) * scale2)]) for s in spec.loads.surface_loads if not s.permanent})
    out.update({"snow_kpa": np.array([0.0, 0.0, -1e3 * float(spec.loads.snow_kpa)])} if spec.loads.snow_kpa > 0.0 else {})
    out.update({"wind_kpa": np.array([1e3 * float(spec.loads.wind_kpa), 0.0, 0.0])} if spec.loads.wind_kpa > 0.0 else {})
    return {n: v for n, v in out.items() if np.linalg.norm(v) > 0.0}


def _cases(spec: BionicSpec) -> List[Dict[str, Any]]:
    return [c.model_dump(mode="json", exclude_none=True) for c in spec.loads.load_cases]


def _wind_added(spec: BionicSpec) -> bool:
    """With wind in the project and no wind case of its own, the check adds two cases with all the loads."""
    return spec.loads.wind_kpa > 0.0 and bool(spec.loads.load_cases) and not any(c.pattern.lower().startswith(("wind", "wiatr")) for c in spec.loads.load_cases)


def _together(spec: BionicSpec, have: Dict[str, np.ndarray], names: Sequence[str]) -> np.ndarray:
    """The largest force these carriers give at one time: somebody on the middle of a seat or on its edge is one person, not two."""
    known = [SNOW if n == "snow_kpa" else n for n in have]
    sets = [{"snow_kpa" if n == SNOW else n for n, k in acts_in(c, known).items() if k * float(c.get("factor", 1.0)) > 0.0} for c in _cases(spec)]
    if not sets:
        sets = [{n} for n in names] if spec.loads.load_combination == "separate" else [set(names)]
    found = max((sum((have[n] for n in names if n in one), np.zeros(3)) for one in sets), key=lambda v: float(np.linalg.norm(v)))
    return sum((have[n] for n in names), np.zeros(3)) if _wind_added(spec) and np.linalg.norm(found) == 0.0 else found


def _find_carriers(spec: BionicSpec, items: Sequence[PlannedForce]) -> Dict[str, List[str]]:
    """What carries which force: as the designer said, else the same name, else, when the designer named none at all, the only one that is left in this direction."""
    have, said = carriers(spec), {q.id: q.carried_by for q in spec.loads.forces}
    out = {q.id: [n for n in dict.fromkeys(said.get(q.id, [])) if n in have] for q in items}
    for q in items:
        out[q.id] = out[q.id] or [n for n in have if _fold(n) in (_fold(q.label.pl), _fold(q.label.en))]
    taken = {n for names in out.values() for n in names}
    for way in () if any(said.values()) else ("down", "up", "side"):
        open_, left = [q for q in items if q.direction == way and not out[q.id]], [n for n, v in have.items() if n not in taken and n != "wind_kpa" and direction(v) == way]
        if len(open_) == 1 and left:
            out[open_[0].id] = left
    return out


def per_area(unit: str) -> bool:
    return unit in ("kg/m2", "kPa")


def pressure_pa(q: PlannedForce) -> float:
    return q.value * (1e3 if q.unit == "kPa" else G)


def _as_wind(q: PlannedForce) -> bool:
    """A pressure from the side is wind: the check knows the faces it presses on."""
    return q.unit == "kPa" and q.direction in ("side", "any_side")


def _newtons(q: PlannedForce) -> float:
    return q.value * q.times * (G if q.unit == "kg" else 1.0)


def _total(items: Sequence[PlannedForce]) -> float:
    """What these forces give together; a weight that acts instead of the others is not added to them."""
    return max(sum(_newtons(q) for q in items if not q.instead), max((_newtons(q) for q in items if q.instead), default=0.0))


def _scale(spec: BionicSpec, names: Sequence[str], newtons: float) -> None:
    """The carriers get exactly this force together, in the proportion and direction they have."""
    have = carriers(spec)
    now = float(np.linalg.norm(_together(spec, have, names))) or float(np.linalg.norm(sum(have[n] for n in names))) or 1.0
    k = newtons / now
    for z in spec.zones:
        if z.role == "load" and z.name in names:
            z.force_vector = tuple(round(float(v) * k, 3) for v in z.force_vector)
    for s in spec.strokes:
        if s.name in names and float(s.surface_pressure_kpa or 0.0) > 0.0:
            s.surface_pressure_kpa = round(float(s.surface_pressure_kpa) * k, 6)
    for s in spec.loads.surface_loads:
        if s.name in names:
            s.total_n, s.kpa = (None, round(float(s.kpa) * k, 6)) if s.total_n is None else (round(float(s.total_n) * k, 3), None)
    if "snow_kpa" in names and k == 0.0:
        spec.loads.snow_kpa = 0.0


def _per_area(spec: BionicSpec, names: Sequence[str], q: PlannedForce) -> List[str]:
    """A value per square metre stays one: on the loaded plates, else as snow on top of the thing, never as single forces. Returns what carries it."""
    kpa, plates = round(pressure_pa(q) * 1e-3, 6), [s for s in spec.strokes if s.name in names and s.kind == "plate"]
    for s in plates:
        s.surface_pressure_kpa = kpa
    tops = [s for s in spec.loads.surface_loads if s.name in names]
    for s in tops:
        s.total_n, s.kpa = None, kpa
    plates = [*plates, *tops]
    for z in spec.zones:
        if z.role == "load" and z.name in names:
            z.force_vector = (0.0, 0.0, 0.0)
    if not plates or "snow_kpa" in names:
        spec.loads.snow_kpa = 0.0 if plates else kpa
    return [s.name for s in plates] or ["snow_kpa"]


def _add_load(spec: BionicSpec, q: PlannedForce, everywhere: bool = True) -> List[str]:
    """A weight of the user that the designer left out lies on top of the whole thing, in every load case; or `cover` finds its cases."""
    if per_area(q.unit):
        name = SNOW
        spec.loads.snow_kpa = round(pressure_pa(q) * 1e-3, 6)
    else:
        name = next(n for n in (q.label.pl, *(f"{q.label.pl} {i}" for i in range(2, 99))) if n not in carriers(spec))
        spec.loads.surface_loads = [*spec.loads.surface_loads, SurfaceLoad(name=name, total_n=round(_newtons(q), 3))]
    for c in spec.loads.load_cases if everywhere and not q.instead else ():
        if c.zones and name not in c.zones:
            c.zones = [*c.zones, name]
    return ["snow_kpa" if name == SNOW else name]


def _groups(items: Sequence[PlannedForce], where: Dict[str, List[str]]) -> List[Tuple[List[PlannedForce], List[str]]]:
    """Forces that share a carrier belong together: one plate may hold a person and a flower pot."""
    out: List[Tuple[List[PlannedForce], List[str]]] = []
    for q in items:
        if q.direction == "any_side" or _as_wind(q) or not where[q.id]:
            continue
        mates = [g for g in out if set(g[1]) & set(where[q.id])]
        out = [g for g in out if g not in mates] + [([p for g in mates for p in g[0]] + [q], list(dict.fromkeys([n for g in mates for n in g[1]] + where[q.id])))]
    return out


def about_load(spec: BionicSpec, name: str) -> Dict[str, Any]:
    """What the list says about a load of the project: {label, listed, instead}; its own name when it is not on the list."""
    key = "snow_kpa" if name == SNOW else name
    rows = [q for q in spec.loads.forces if key in q.carried_by]
    if not rows:
        return {"label": {"pl": "śnieg", "en": "snow"} if name == SNOW else {"pl": name, "en": name}, "listed": False, "instead": False}
    first = next((q for q in rows if not q.instead), rows[0])
    return {"label": first.label.model_dump(), "listed": True, "instead": first.instead}


def kind_of(spec: BionicSpec, name: str, force: Sequence[float], lying: bool) -> str:
    """How a load joins the others (see `load_habits.joined`). Plates, surfaces and snow lie there; a single weight does too, unless the list
    says that it acts instead of the others, or the forces of the project act one by one and nobody said more."""
    about, way = about_load(spec, name), direction(force)
    if about["instead"] and (lying or way == "down"):
        return "instead"
    if lying or way != "down":
        return "lying" if lying else way
    return "alone" if spec.loads.load_combination == "separate" and not about["listed"] else "lying"


def cover(spec: BionicSpec) -> BionicSpec:
    """A designer who lists the zones of every load case easily forgets a loaded plate or the snow, and then nobody computes it.
    Adds the missing load cases (the same rule as the button beside the note); the present ones and the form stay. In place."""
    have = {n: v for n, v in carriers(spec).items() if n != "wind_kpa"}
    zones, cases = {z.name for z in spec.zones if z.role == "load"}, _cases(spec)
    if not cases or not have or _wind_added(spec):
        return spec
    names = {(SNOW if n == "snow_kpa" else n): v for n, v in have.items()}
    lying = [n for n in names if n not in zones]
    resting = [n for n in lying if not about_load(spec, n)["instead"]]
    rows = [{"name": n, "label": about_load(spec, n)["label"], "kind": kind_of(spec, n, v, n in lying), "newtons": float(np.linalg.norm(v)), "resting": resting} for n, v in names.items()]
    missing = left_out(rows, cases, lambda c, _n: 0.5 if str(c.get("pattern")).startswith(("half_", "side_")) else 1.0)
    if missing:
        spec.loads.load_cases = [LoadCase.model_validate(c) for c in joined(cases, missing, {n: max(-float(v[2]), 0.0) for n, v in names.items()})]
    return spec


def _forget_gone(spec: BionicSpec, gone: set) -> None:
    """Load cases do not name loads that are no longer there; a case with nothing left goes away."""
    if not gone:
        return
    kept = []
    for c in spec.loads.load_cases:
        left = [n for n in c.zones if n not in gone]
        if c.reverse not in gone and (left or not c.zones):
            kept.append(c.model_copy(update={"zones": left}))
    spec.loads.load_cases = kept


def wanted(planned: Optional[Dict[str, Any]]) -> Optional[List[Dict[str, Any]]]:
    """The list for the designer: the forces, [] when the answer is that the thing carries nothing, None when nobody knows."""
    p = planned or {}
    return p.get("items") or ([] if (p.get("say") or {}).get("pl") == NOTHING.pl else None)


def _without_loads(spec: BionicSpec, items: List[PlannedForce]) -> BionicSpec:
    """A thing that carries nothing: loads the designer made up all the same go away, the check computes its own weight."""
    for z in spec.zones:
        if z.role == "load":
            z.force_vector = (0.0, 0.0, 0.0)
    for s in spec.strokes:
        s.surface_pressure_kpa = 0.0
    spec.loads = spec.loads.model_copy(update={"snow_kpa": 0.0, "wind_kpa": 0.0, "surface_loads": [q for q in spec.loads.surface_loads if q.permanent], "load_cases": [], "live_load_mass_kg": None,
                                               "forces": items, "carries_nothing": True})
    return spec


def _without_push(spec: BionicSpec, side: float) -> List[LoadCase]:
    """A push that the larger one of the list replaces; a project that goes round in the loop does not collect them."""
    return [c for c in spec.loads.load_cases if not c.pattern.startswith("push_") or float(c.push_n or 0.0) > side]


def put_in(spec: BionicSpec, raw: Any) -> BionicSpec:
    """The list in a new project. Numbers of the user are exact and always there; a guess stays as the designer placed it. The form is not touched."""
    items, out = clean(raw), spec.model_copy(deep=True)
    if not any(q.on for q in items):
        return _without_loads(out, items)
    where = _find_carriers(out, items)
    before = set(carriers(out))
    alone: List[PlannedForce] = [q for q in items if q.on and q.source != "assumed" and q.direction != "any_side" and not _as_wind(q) and not where[q.id]]
    for group, names in _groups(items, where):
        on = [q for q in group if q.on]
        for q in on:
            q.carried_by = where[q.id]
        if all(q.on and q.source == "assumed" for q in group):
            continue
        area = next((q for q in on if per_area(q.unit)), None)
        if area is None:
            _scale(out, names, _total(on))
            continue
        area.carried_by = _per_area(out, names, area)
        alone += [q for q in on if q is not area and q.source != "assumed"]
    _forget_gone(out, {SNOW if n == "snow_kpa" else n for n in before - set(carriers(out))})
    side = 0.0
    for q in items:
        if not (q.direction == "any_side" or _as_wind(q)) or not q.on:
            continue
        if q.unit == "kPa":
            out.loads.wind_kpa, q.carried_by = q.value, ["wind_kpa"]
        elif q.source == "assumed" and q.why != RULE and out.loads.wind_kpa > 0.0:
            q.carried_by = ["wind_kpa"]                                        # the designer already gave the wind as a pressure: the check knows it better than one force
        else:
            side = max(side, q.value)
    for q in alone:
        if q.direction == "down":
            q.carried_by = _add_load(out, q)
        elif q.direction == "side":                                            # no place for it: at least as a push of the whole thing
            side, q.carried_by = max(side, q.value), []
    down = {(SNOW if n == "snow_kpa" else n): max(-float(v[2]), 0.0) for n, v in carriers(out).items()}
    out.loads.forces = items
    cover(out)
    if side > 0.0:
        out.loads.load_cases = _without_push(out, side)
        out.loads.load_cases = [LoadCase.model_validate(c) for c in with_push(_cases(out), side, {n: v for n, v in down.items() if v > 0.0}, out.loads.load_combination == "separate")]
    return out


# ------------------------------------------------------------------------------------------------ on the list, but nowhere in the project
def not_on_the_way(spec: BionicSpec, computed: Iterable[str], lost: Iterable[str], push: float, wind: bool) -> List[Dict[str, Any]]:
    """Forces of the list that are switched on and that nothing in the project carries. `computed`: loads that some case has, `lost`: loads
    of the project that none has (they are named on their own)."""
    on = [q for q in spec.loads.forces if q.on and q.value > 0.0]
    computed, lost, out = set(computed), set(lost), []
    found = _find_carriers(spec, on)
    for q in on:
        names = {*q.carried_by, *found[q.id], *(n for n in computed | lost if _fold(n) in (_fold(q.label.pl), _fold(q.label.en)))}
        if names & computed or names & lost or (wind and (q.unit == "kPa" or "wind_kpa" in q.carried_by)) or (push > 0.0 and q.direction in ("any_side", "side") and q.unit == "N" and not q.carried_by):
            continue
        num, unit = f"{q.value * q.times:g}", unit_word(q.unit)
        out.append({"name": q.id, "label": q.label.model_dump(), "kind": {"any_side": "side", "down": "instead" if q.instead else "lying"}.get(q.direction, q.direction), "newtons": round(_newtons(q), 3),
                    "size": {"pl": f"{pl_num(num)} {unit}", "en": f"{num} {unit}"}, "share": 0.0, "case": None})
    return out


def missing_places(spec: BionicSpec) -> List[PlannedForce]:
    """Switched on, with a value and a direction of their own, and nothing carries them."""
    found = _find_carriers(spec, spec.loads.forces)
    return [q for q in spec.loads.forces if q.on and q.value > 0.0 and q.direction != "any_side" and not q.carried_by and not found[q.id]]


def ask_for_places(spec: BionicSpec, missing: Sequence[PlannedForce]) -> str:
    """Asks the designer of the form where these forces act on it; the form is finished."""
    parts = [{"name": s.name, "kind": s.kind, "points": s.points, "width": round(2.0 * max(s.radius_start, s.radius_end), 1)} for s in spec.strokes if s.kind != "cutout"][:60]
    used = [{"name": z.name, "center": z.center, "radius": z.radius, "height": z.height} for z in spec.zones if z.role == "load"]
    rows = "\n".join(f"- {q.id} {q.label.pl}: {q.value:g} {unit_word(q.unit)} {_WAY[q.direction]}. {q.why.pl}" for q in missing)
    return (
        "Projekt jest gotowy, kształtu nie zmieniaj. Tych sił nikt na nim nie umieścił. Podaj tylko, gdzie na bryle działają.\n"
        f"{rows}\n\nPROJEKT: {spec.project_name}. {spec.description}\nGabaryt {list(spec.bounding_box_mm)} mm, środek układu (0, 0, 0) w środku gabarytu, z w górę.\n"
        f"Części: {json.dumps(parts, ensure_ascii=False)}\nIstniejące miejsca sił: {json.dumps(used, ensure_ascii=False)}\n\n"
        'Zwróć wyłącznie JSON: {"places": [{"id": "F2", "center": [x, y, z], "half": [x, y, z], "direction": [x, y, z]}]}. Miejsce to prostopadłościan (center i połowy wymiarów), który obejmuje powierzchnię bryły tam, gdzie siła działa. '
        "Jeśli danej siły na tej rzeczy nie da się umieścić, pomiń ją.\n")


def with_places(spec: BionicSpec, answer: str) -> BionicSpec:
    """The listed forces at the places the designer named, with the value of the list. The zones add no material."""
    from biotopo.engine.force_sketch import json_object

    out, half_box = spec.model_copy(deep=True), 0.5 * np.asarray(spec.bounding_box_mm, float)
    want = {q.id: q for q in missing_places(out)}
    for row in json_object(answer).get("places") or []:
        q = want.get(str(row.get("id"))) if isinstance(row, dict) else None
        try:
            at, half, way = (np.asarray([float(v) for v in row[k]], float) for k in ("center", "half", "direction"))
        except (KeyError, TypeError, ValueError):
            continue
        if q is None or q.carried_by or per_area(q.unit) or any(len(v) != 3 or not np.isfinite(v).all() for v in (at, half, way)) or (np.abs(at) > 1.1 * half_box).any() or (half <= 0.0).any():
            continue
        way = np.array([0.0, 0.0, -1.0]) if q.direction == "down" else np.array([0.0, 0.0, 1.0]) if q.direction == "up" else way
        if np.linalg.norm(way) < 1e-9:
            continue
        name = next(n for n in (q.label.pl, *(f"{q.label.pl} {i}" for i in range(2, 99))) if n not in {z.name for z in out.zones})
        out.zones = [*out.zones, FunctionalZone(name=name, role="load", shape="box", center=tuple(at), radius=max(float(half[0]), 0.5), hole_radius=max(float(half[1]), 0.5), height=max(2.0 * float(half[2]), 1.0),
                                                force_vector=tuple(round(float(v), 3) for v in way / np.linalg.norm(way) * _newtons(q)), add_solid_boss=False)]
        q.carried_by = [name]
        others = [n for n in _names(out) if n != name]
        if q.instead and others and (not out.loads.load_cases or any(not c.zones for c in out.loads.load_cases)):
            out.loads.load_cases = _by_name(out, others)
    return cover(out)


def _names(spec: BionicSpec) -> List[str]:
    """Loads of the project as the load cases call them, without the wind and what is fixed to the thing."""
    return [SNOW if n == "snow_kpa" else n for n in carriers(spec) if n != "wind_kpa"]


def _by_name(spec: BionicSpec, names: List[str]) -> List[LoadCase]:
    """The present cases with what they have said by name, so that a weight that acts instead of the others does not join them."""
    return [c if c.zones or c.pattern in ("thermal", "point") else c.model_copy(update={"zones": names}) for c in spec.loads.load_cases] or [LoadCase(name="full", zones=names)]


def placed(spec: BionicSpec, ids: Iterable[str], push_n: Optional[float] = None) -> BionicSpec:
    """The listed forces without a place put where the program can put them: a weight on top of the whole thing, a force from the side as a push."""
    out, ids = spec.model_copy(deep=True), set(ids)
    for q in out.loads.forces:
        if q.id not in ids:
            continue
        if q.direction == "down":
            others = _names(out)
            if q.instead and others:
                out.loads.load_cases = _by_name(out, others)
            q.carried_by = _add_load(out, q, everywhere=False)
        elif q.direction in ("side", "any_side"):
            q.carried_by, push = [], push_n or q.value * q.times
            down = {(SNOW if n == "snow_kpa" else n): max(-float(v[2]), 0.0) for n, v in carriers(out).items()}
            out.loads.load_cases = _without_push(out, push)
            out.loads.load_cases = [LoadCase.model_validate(c) for c in with_push(_cases(out), push, {n: v for n, v in down.items() if v > 0.0}, out.loads.load_combination == "separate")]
    return cover(out)


def listed_notice(spec: BionicSpec, rows: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """`fix` puts the forces on the thing, `skip` switches them off on the list."""
    if not rows:
        return None
    pl, en = left_out_words(rows)
    can = [r["name"] for r in rows if r["kind"] != "up"]
    off = [q.model_copy(update={"on": q.on and q.id not in {r["name"] for r in rows}}).model_dump(mode="json") for q in spec.loads.forces]
    out = {**notice(
        "listed_force_not_computed",
        f"Tej siły z listy nikt nie policzył, bo w projekcie nie ma dla niej miejsca: {pl}. Werdykt jej nie obejmuje. "
        "Połóż ją na wierzchu rzeczy (przycisk), napisz w poprawce, gdzie działa, albo ją pomiń.",
        f"This force of the list was not computed, because the project has no place for it: {en}. The verdict does not cover it. "
        "Put it on top of the thing (button), say in a correction where it acts, or leave it out."),
        "skip": {"pl": "Pomiń tę siłę", "en": "Leave this force out", "patch": {"loads": {"forces": off}}}}
    if can:
        done = placed(spec, can).loads
        out["fix"] = {"pl": "Połóż na wierzchu i policz", "en": "Put it on top and check",
                      "patch": {"loads": {"surface_loads": [q.model_dump(mode="json") for q in done.surface_loads], "snow_kpa": done.snow_kpa, "load_cases": [c.model_dump(mode="json", exclude_none=True) for c in done.load_cases],
                                          "forces": [q.model_dump(mode="json") for q in done.forces]}}}
    return out


def settle(spec: BionicSpec, forces: Any = None, before: Optional[BionicSpec] = None, ask: Optional[Callable[[str], str]] = None) -> BionicSpec:
    """Everything a design of an AI needs before it is built, whichever way it came. `forces`: the list on the card, `before`: the project that
    was corrected (a correction that says nothing about its list keeps it), `ask`: puts a short question to the designer."""
    if forces is None:
        if before is not None and not spec.loads.forces:
            spec.loads.forces = [q.model_copy(deep=True) for q in before.loads.forces]
        return cover(spec)
    from biotopo.force_amounts import match_list

    spec = put_in(spec, forces)
    missing = missing_places(spec)
    if missing and ask is not None:                                          # forgotten: asked once; without an answer the check says that nobody computed it
        try:
            return match_list(with_places(spec, ask(ask_for_places(spec, missing))))
        except Exception as exc:
            logging.getLogger(__name__).info("No places for the forces of the list: %s", exc)
    return match_list(cover(spec))


def with_side_push(items: Sequence[PlannedForce], push_n: float, own: bool) -> List[Dict[str, Any]]:
    """The list after the click "Check a push from the side too": the same row, switched on, with the number that is computed. `own`: the user entered it."""
    row = PlannedForce(id=SIDE, label=Words(pl="Pchnięcie z boku", en="Push from the side"), value=push_n, unit="N", direction="any_side", why=Words() if own else RULE, source="user" if own else "assumed")
    kept = [q for q in items if q.id != SIDE]
    return [q.model_dump(mode="json") for q in [*kept, row]]


# ------------------------------------------------------------------------------------------------ what was really computed
def unit_word(unit: str) -> str:
    return "kg/m²" if unit == "kg/m2" else unit


def _wind_n(fc: Optional[Dict[str, Any]], otherwise: float) -> float:
    wind = ((fc or {}).get("climate") or {}).get("wind") or {}
    return float(np.linalg.norm(np.asarray(wind.get("force_n_plus") or wind.get("force_n_minus") or [otherwise], float)))


def counted(spec: BionicSpec, fc: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The list of the project beside the forces of its check: {items, extra, checked}. `state` of a row: same, differs, missing, off."""
    fc = fc if isinstance(fc, dict) and not fc.get("error") and fc.get("loads") is not None else None
    have = carriers(spec)
    areas: Dict[str, float] = {}
    if fc is not None:
        missed = set(fc.get("load_zones_missed") or [])                         # a load beside the body was not computed, whatever its number
        rows = {r["name"]: r for r in fc["loads"] if not r.get("permanent") and r["name"] not in missed}
        have = {**{n: np.asarray(r["force_n"], float) for n, r in rows.items()}, **{n: have[n] for n in ("snow_kpa", "wind_kpa") if n in have}}
        areas = {n: float(r["area_m2"]) for n, r in rows.items() if r.get("area_m2")}
    gone = None if fc is None else {("snow_kpa" if r["name"] == SNOW else r["name"]) for r in fc.get("loads_left_out") or [] if r["share"] == 0.0}
    push = max((float(c.push_n or 0.0) * abs(float(c.factor)) for c in spec.loads.load_cases if c.pattern.startswith("push_")), default=0.0)
    exact = (fc or {}).get("forces_computed") or {}                            # the check compared every force of the list with the vectors it solved
    items, used = [], set()
    for q in spec.loads.forces:
        used.update(n for n in q.carried_by if n in have)
        names = [n for n in q.carried_by if n in have and n not in (gone or ())]
        value, unit = float(np.linalg.norm(_together(spec, have, names))) if names else 0.0, q.unit
        if q.direction == "any_side" or (q.direction == "side" and not q.carried_by):
            value = float(spec.loads.wind_kpa) if unit == "kPa" else _wind_n(fc, q.value) if names else push
        elif per_area(unit):
            area = sum(areas.get(n, 0.0) for n in names)
            per = 1e3 if unit == "kPa" else G
            value, unit = (1e3 * float(spec.loads.snow_kpa) / per, unit) if "snow_kpa" in names else (value / per / area, unit) if area else (value / G, "kg")
        else:
            mates = [p for p in spec.loads.forces if p.on and not per_area(p.unit) and set(p.carried_by) & set(names)]
            if len(mates) > 1 and _total(mates) > 0.0:                         # one carrier, several forces: each has its share
                value *= _newtons(q) / _total(mates)
            value /= q.times * (G if unit == "kg" else 1.0)
        said = exact.get(q.id) if q.on else None
        if said is not None:
            value, unit = float(said["value"]), q.unit
        only = (said or {}).get("only")
        one_way = bool((said or {}).get("one_way"))
        near = not only and not one_way and (unit != q.unit or abs(value - q.value) <= 0.05 * max(q.value, 1e-9))
        state = "off" if not q.on else "missing" if value <= 0.0 and q.value > 0.0 else "same" if near else "differs"
        items.append({**q.model_dump(mode="json"), "counted": {"value": _round(value, True), "unit": unit, **({"only": only} if only else {}), **({"one_way": True} if one_way else {})}, "state": state})
    extra = []
    for n, v in have.items():
        if n in used or np.linalg.norm(v) <= 0.0:
            continue
        way, size = direction(v), float(np.linalg.norm(v))
        area_load = {"snow_kpa": (Words(pl="Śnieg", en="Snow"), size / G, "kg/m2"), "wind_kpa": (Words(pl="Wiatr", en="Wind"), size / 1e3, "kPa")}.get(n)
        label, value, unit = area_load or (Words(pl=n, en=n), size / G if way == "down" else size, "kg" if way == "down" else "N")
        extra.append({"label": label.model_dump(), "value": _round(value, True), "unit": unit, "direction": "any_side" if n == "wind_kpa" else way,
                      "acts": n not in gone if gone is not None else n == "wind_kpa" or float(np.linalg.norm(_together(spec, have, [n]))) > 0.0})                  # False: in the project, but no load case has it
    if push > 0.0 and not any(q["direction"] in ("any_side", "side") and q["on"] for q in items):
        extra.append({"label": {"pl": "Pchnięcie z boku", "en": "Push from the side"}, "value": _round(push, True), "unit": "N", "direction": "any_side"})
    return {"items": items, "extra": extra, "checked": fc is not None}


def line(q: Dict[str, Any], lang: str = "pl") -> str:
    """One force as a sentence, for the assistant and for agents."""
    en, unit = lang == "en", unit_word(q["unit"])
    num = f"{q['value']:g}" if q.get("times", 1) == 1 else f"{q['times']} × {q['value']:g}"
    tag = {"described": ("z Twojego opisu", "from your description"), "assumed": ("założenie AI", "assumed by the AI"), "user": ("Twoja wartość", "your value")}[q["source"]][en]
    why = q["why"]["en" if en else "pl"]
    return f"{q['label']['en' if en else 'pl']}: {num if en else pl_num(num)} {unit} ({tag}){'. ' + why if why else ''}"


def answer(planned: Dict[str, Any], lang: str = "pl") -> Dict[str, Any]:
    """The same list as an answer of the assistant: its reply, and `forces` for the button that puts them on the card."""
    en, rows = lang == "en", [line(q, lang) for q in planned["items"] if q["on"]]
    head = ("These forces decide:" if en else "Te siły decydują:") if rows else (planned.get("say") or ASK.model_dump())["en" if en else "pl"]
    return {"reply": "\n".join([head, *(f"• {r}" for r in rows)]), "forces": planned if planned["items"] else None}

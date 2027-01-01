"""Settings that belong to the user: they go to the AI as a condition, are put back after its answer, and what could not be kept is said.

`manual_overrides` come flat (`bionic_flair`) or with their section (`bionic.bionic_flair`), from both screens. The AI draws the shape;
the numbers and choices set here are not its business.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

from biotopo.models import BionicSpec

_FLAT = {"optimizer.method": "optimizer_method", "optimizer.methods_mix": "optimizer_methods_mix"}
_SECTION = {"optimizer_method": "optimizer.method", "optimizer_methods_mix": "optimizer.methods_mix"}
# These three become forces on the list (`plan_forces.set_by_hand`), and the list decides how they press; put in twice they would count twice.
AS_FORCES = ("live_load_mass_kg", "snow_kpa", "wind_kpa")
NAMES: Dict[str, Tuple[str, str]] = {
    "bounding_box_mm": ("wymiary", "dimensions"), "material": ("materiał", "material"), "print_material": ("materiał druku", "print material"), "snow_kpa": ("śnieg", "snow"), "wind_kpa": ("wiatr", "wind"), "live_load_mass_kg": ("ciężar", "weight"),
    "bio_pattern": ("wzór natury", "pattern from nature"), "bio_patterns_mix": ("mieszanka wzorów", "mix of patterns"), "strategy_weights": ("udziały wzorów", "shares of the patterns"), "construction_mode": ("budowa", "build"), "construction_modes_mix": ("mieszanka budów", "mix of builds"),
    "bionic_flair": ("fantazja", "imagination"), "material_purpose": ("po co materiał", "what the material is for"), "volume_fraction": ("ilość materiału", "amount of material"), "cortical_shell_mm": ("grubość ścianek", "thickness of walls"), "trabecular_porosity": ("dziurkowatość", "openness"), "trabecular_scale_mm": ("wielkość oczek", "size of the cells"),
    "target_safety_factor": ("wymagany zapas", "required margin"), "optimizer_method": ("sposób szukania kształtu", "the way the shape is found"), "internal_core_mode": ("wnętrze", "the inside"), "mesh_quality": ("dokładność bryły", "precision of the body"),
}


def flat(overrides: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """{'bionic.bionic_flair': 1, 'loads': {'snow_kpa': 1}} -> {'bionic_flair': 1, 'snow_kpa': 1}: the names of design preferences."""
    out: Dict[str, Any] = {}
    for key, v in (overrides or {}).items():
        if v is None:
            continue
        if key in ("bionic", "optimizer", "loads") and isinstance(v, Mapping):
            out.update(flat({f"{key}.{k}": q for k, q in v.items()}))
        else:
            out[_FLAT.get(key, key.split(".", 1)[1] if key.startswith(("bionic.", "optimizer.", "loads.")) else key)] = v
    return out


def _value(spec: BionicSpec, key: str) -> Any:
    path = _SECTION.get(key)
    if path:
        return getattr(spec.optimizer, path.split(".")[1])
    for part in (spec, spec.bionic, spec.optimizer, spec.loads):
        if key in type(part).model_fields:
            return getattr(part, key)
    return None


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None:
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= 1e-3 * max(1.0, abs(float(a)))
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return set(a) == set(b) and all(_same(a[k], b[k]) for k in a)
    return a == b


def hold(spec: BionicSpec, overrides: Optional[Mapping[str, Any]], lang: str = "pl") -> BionicSpec:
    """The project with every setting of the user in its place, whatever the AI wrote there."""
    from biotopo.ai.auto_director import _apply_manual_overrides_to_spec

    given = {_SECTION.get(k, k): v for k, v in flat(overrides).items() if k not in AS_FORCES}
    given = {**{k: given[k] for k in ("bounding_box_mm",) if k in given}, **given}      # the size first: another size scales thicknesses too, and those are the user's
    return _apply_manual_overrides_to_spec(spec, given, lang=lang)[0] if given else spec


def size_of_model(spec: BionicSpec, overrides: Optional[Mapping[str, Any]]) -> Tuple[BionicSpec, Dict[str, Any]]:
    """The user gave the size of the real thing and the design is a 1:50 model of a building: the model gets a fiftieth of that size. (design, settings in lengths of the model)."""
    out, k = dict(overrides or {}), max(1.0, float(spec.loads.model_scale or 1.0))
    size = out.get("bounding_box_mm")
    if k <= 1.0 or not isinstance(size, (list, tuple)) or len(size) != 3:
        return spec, out
    out["bounding_box_mm"] = [round(float(v) / k, 2) for v in size]
    return hold(spec, {"bounding_box_mm": out["bounding_box_mm"]}), out


def _shown(v: Any, i: int) -> str:
    if isinstance(v, bool):
        return (("nie", "no"), ("tak", "yes"))[v][i]
    if isinstance(v, (int, float)):
        text = f"{float(v):g}"
        return text if i else text.replace(".", ",")
    if isinstance(v, (list, tuple)):
        return " × ".join(_shown(q, i) for q in v) or "–"
    return "–" if v is None else str(v)


def broken(spec: BionicSpec, overrides: Optional[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """What is in the finished project other than the user set it, each with a reason: [{key, pl, en}]."""
    out = []
    for key, wish in flat(overrides).items():
        got = _value(spec, key)
        if isinstance(wish, Mapping) and hasattr(got, "model_dump"):               # the mould has settings of its own
            got = {k: v for k, v in got.model_dump().items() if k in wish}
        if key == "live_load_mass_kg" or _same(wish, got) or (got is None and key not in AS_FORCES):
            continue
        name = NAMES.get(key, (key.replace("_", " "),) * 2)
        if key in AS_FORCES:
            listed = any(q.on and q.value > 0.0 and (("kg/m2" == q.unit or q.unit == "kPa") if key == "snow_kpa" else q.direction in ("side", "any_side")) for q in spec.loads.forces)
            if float(wish or 0.0) > 0.0 and listed:                                # it presses on a plate or a zone instead of the whole roof: the list of forces says how
                continue
            why = ("tyle jest na zatwierdzonej liście sił", "so much is on the approved list of forces") if float(got or 0.0) > 0.0 else ("w tej rzeczy nie ma czego nim obciążyć", "there is nothing in this thing for it to press on")
        elif key == "bounding_box_mm":
            why = ("tyle zajmuje kształt z podporami", "the shape with its supports takes that much")
        else:
            why = ("program nie zna takiej wartości albo wychodzi ona poza zakres", "the program does not know such a value or it is out of range")
        out.append({"key": key, "pl": f"{name[0]}: {_shown(wish, 0)} → {_shown(got, 0)}, bo {why[0]}", "en": f"{name[1]}: {_shown(wish, 1)} → {_shown(got, 1)}, because {why[1]}"})
    return out


SIZE_OFF = 0.03                                                      # a body may differ from the wished size by this share before anybody has to know
FILLS = 0.995                                                        # share of the wished size aimed at, so that the finished body stays in its box
MOST_STRETCH = 1.7                                                   # more would not be the same form any more


def off_size(extents: Any, overrides: Optional[Mapping[str, Any]], by: float = SIZE_OFF) -> Optional[Tuple[float, ...]]:
    """The wished size when the body is something else, None when it fits or nobody set a size."""
    wish = flat(overrides).get("bounding_box_mm")
    if extents is None or not isinstance(wish, (list, tuple)) or len(wish) != 3:
        return None
    return tuple(float(v) for v in wish) if any(abs(float(e) / float(w) - 1.0) > by for e, w in zip(extents, wish)) else None


def stretched(spec: BionicSpec, bounds: Any, overrides: Mapping[str, Any]) -> BionicSpec:
    """The same form grown to the size of the user: an AI often leaves air round it in the box. `bounds`: [[x, y, z], [x, y, z]] of the body as drawn."""
    from biotopo.models import rescale_spec_geometry

    lo, hi = ([float(v) for v in row] for row in bounds)
    wish = flat(overrides)["bounding_box_mm"]
    size, middle = [b - a for a, b in zip(lo, hi)], [0.5 * (a + b) for a, b in zip(lo, hi)]
    if min(size) <= 0.0 or any(not 1.0 / MOST_STRETCH <= float(w) / e <= MOST_STRETCH for w, e in zip(wish, size)):
        return spec
    s = spec.model_copy(deep=True)
    for st in s.strokes:
        if st.kind != "ring":                                        # the second point of a ring is a direction, not a place
            st.points = [tuple(round(float(p[k]) - middle[k], 3) for k in range(3)) for p in st.points]
        else:
            st.points = [tuple(round(float(st.points[0][k]) - middle[k], 3) for k in range(3)), *st.points[1:]]
    for z in s.zones:
        z.center = tuple(round(float(z.center[k]) - middle[k], 3) for k in range(3))
    for a in s.loads.surface_loads:
        for k, key in enumerate(("x_mm", "y_mm", "z_mm")):
            if getattr(a, key) is not None:
                setattr(a, key, tuple(float(v) - middle[k] for v in getattr(a, key)))
    s.bounding_box_mm = tuple(v / FILLS for v in size)                # the measured body was a quick one; the final one comes out a little fuller
    return hold(rescale_spec_geometry(s, target_size_mm=tuple(float(w) for w in wish), preserve_bolt_holes=True), overrides)

"""What the material is for (`bionic.material_purpose`): 0 = spare it, 1 = be generous for comfort and looks. The only place with the curve.

None and 0.5 are the program as it was. The value changes three things: how far the fitting and the rounds slim and thicken (`effort`),
how softly parts run into each other (`softness`), and, when the slider moves on a finished body, the thicknesses of the project
(`moved`). It never touches the forces, the load cases or the required factor: the check of the finished body decides as always.

`moved` always counts from the project as it was at its own value (`BionicSpec.purpose_base`), so moving the slider ten times adds nothing up, and
the old value gives back the old project to the last digit.
"""

from __future__ import annotations

import math
import re
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np

_SIZES = ("points", "radius_start", "radius_end", "width_start", "width_end", "thickness_start", "thickness_end", "corner_mm")
_TOUCHED = re.compile(r"siedzi|siad|oparci|pod[łl]okiet|blat|p[óo][łl]k[aię]|uchwyt|por[ęe]cz|r[ąa]czk|seat|backrest|armrest|table_?top|shelf|handle|grip|rail", re.I)

# Growth of a thickness at 0 and at 1. Strength falls faster than the thickness, so sparing goes in small steps here and further in the rounds, which compute.
_GROWTH = {"rod": (0.85, 1.18), "plate": (0.87, 1.12), "touched": (0.90, 1.30), "rib": (1.0, 1.12), "sheet": (1.0, 1.08)}      # a building is spared only by the rounds, which compute it: a hall thinned blindly first came out of them at 40 t instead of 34
FLARE = 0.14                # added at 1 to the end of a branch that runs into another part, so that its foot is wide
SOFT = (0.7, 2.5)           # softness of the joints at 0 and at 1 against today's
CORNER = 0.22               # radius of the corners of a touched plate at 1, as a share of its width


def bend(value: Optional[float]) -> float:
    """-1 = spare, 0 = as always, 1 = generous."""
    return 0.0 if value is None else float(np.clip(2.0 * float(value) - 1.0, -1.0, 1.0))


def of(spec: Any) -> float:
    return bend(getattr(spec.bionic, "material_purpose", None))


def _between(low: float, high: float, h: float) -> float:
    return low ** -h if h < 0.0 else high ** h


def softness(spec: Any) -> float:
    return _between(*SOFT, of(spec))


def fillet(spec: Any) -> float:
    """The same for the bars of a thin-sheet building: a little, they are large already."""
    return _between(0.75, 1.5, of(spec))


def effort(spec: Any, usual: bool = False) -> SimpleNamespace:
    """How the fitting of the first body and the rounds use the material; `usual`: as with the slider in the middle."""
    h = 0.0 if usual else of(spec)
    less, more = max(-h, 0.0), max(h, 0.0)
    never = 1.0 / max(1.0 - more, 1e-9)                                               # a part has to be ever stronger before it gets slimmer; at 1 never
    return SimpleNamespace(slim=more < 0.95, slim_from=(3.0 - 1.65 * less) * never, slim_to=2.0 - 0.85 * less + more, least_slim=0.85 - 0.07 * less,
                           first_from=(3.0 - 1.5 * less) * never, first_to=1.5 - 0.3 * less + more, aim=1.08 - 0.02 * less + 0.42 * more,
                           grow_from=1.0 + 0.25 * more, thin_reserve=1.32 - 0.03 * less + 0.18 * more, generous=more > 0.0, spare=less > 0.0)


# ------------------------------------------------------------------------------------------------ the slider on a finished body
def touched(spec: Any, st: Any) -> bool:
    """A plate that people sit on, lean on or hold."""
    if st.kind != "plate" or float(getattr(spec.loads, "model_scale", 1.0) or 1.0) > 1.0:
        return False
    if _TOUCHED.search(st.name or ""):
        return True
    from biotopo.engine.small_patch import _who

    p = np.asarray(st.points, float)
    size = 0.5 * max(float(st.width_start or 0.0), float(st.width_end or 0.0), 2.0 * st.radius_start)
    for z in spec.zones:
        c = np.asarray(z.center, float)
        if z.role == "load" and ((c >= p.min(0) - size) & (c <= p.max(0) + size)).all() and _who(spec, z, c, np.full(3, float(z.radius))) is not None:
            return True
    return False


def _joined_ends(spec: Any, st: Any) -> Tuple[bool, bool]:
    """Which ends of a bar run into another bar or plate; the thinner one gets the wide foot, the thicker one stays."""
    out = []
    for end, r in ((st.points[0], st.radius_start), (st.points[-1], st.radius_end)):
        q, hit = np.asarray(end, float), False
        for other in spec.strokes:
            if other is st or other.kind not in ("spine", "plate") or len(other.points) < 2:
                continue
            p = np.asarray(other.points, float)
            e = np.diff(p, axis=0)
            t = np.clip(np.einsum("ij,ij->i", q - p[:-1], e) / np.maximum(np.einsum("ij,ij->i", e, e), 1e-9), 0.0, 1.0)
            wide = max(float(other.radius_start), float(other.radius_end))
            if float(np.linalg.norm(q - p[:-1] - t[:, None] * e, axis=1).min()) <= 1.2 * wide and (other.kind == "plate" or wide >= 0.95 * float(r)):
                hit = True
                break
        out.append(hit)
    return out[0], out[1]


def _growth(spec: Any, st: Any, h: float, thin: bool) -> Tuple[float, float]:
    """Factors of the thickness at both ends of a part for the value `h`; 1 at 0."""
    skin = st.kind in ("shell", "wall")                                               # a thickness, no ends to widen
    if thin or (skin and float(getattr(spec.loads, "model_scale", 1.0) or 1.0) > 1.0):
        k = _between(*_GROWTH["rib" if st.kind == "spine" else "sheet"], h)
        return k, k
    if skin:
        k = _between(*_GROWTH["plate"], h)
        return k, k
    if st.kind == "plate":
        k = _between(*_GROWTH["touched" if touched(spec, st) else "plate"], h)
        return k, k
    k, ends = _between(*_GROWTH["rod"], h), _joined_ends(spec, st)
    return tuple(k * (1.0 + (FLARE * max(h, 0.0) if hit else 0.0)) for hit in ends)      # type: ignore[return-value]


def _own(st: Any) -> Dict[str, Any]:
    d = st.model_dump(mode="json", include=set(_SIZES))
    data = st.shell_data if st.kind == "shell" else st.wall_data if st.kind == "wall" else None
    return {**d, "sheet_mm": (data or {}).get("thickness_mm")}


def _put(st: Any, own: Dict[str, Any]) -> Any:
    out = st.model_copy(deep=True)
    for k in _SIZES:
        v = own.get(k)
        setattr(out, k, [tuple(float(q) for q in p) for p in v] if k == "points" else v)
    if own.get("sheet_mm") is not None:
        name = "shell_data" if st.kind == "shell" else "wall_data"
        setattr(out, name, {**getattr(out, name), "thickness_mm": own["sheet_mm"]})
    return out


def _outer(parts: Iterable[Any]) -> Tuple[np.ndarray, np.ndarray]:
    """Outer size of the bars and plates of the project."""
    lo, hi = np.full(3, math.inf), np.full(3, -math.inf)
    for st in parts:
        if st.kind not in ("spine", "plate") or len(st.points) < 2:
            continue
        p = np.asarray(st.points, float)
        t = np.gradient(p, axis=0)
        t = t / np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
        r = np.linspace(float(st.radius_start), float(st.radius_end), len(p))[:, None]
        half = r * np.sqrt(np.maximum(0.0, 1.0 - t ** 2))
        half[[0, -1]] = r[[0, -1]]
        lo, hi = np.minimum(lo, (p - half).min(0)), np.maximum(hi, (p + half).max(0))
    return lo, hi


def moved(spec: Any, value: Optional[float], keep: Iterable[str] = ()) -> Any:
    """The project with `material_purpose` = `value` and its thicknesses with it. `keep`: parts whose size the user gave."""
    old = getattr(spec.bionic, "material_purpose", None)
    out = spec.model_copy(deep=True)
    out.bionic.material_purpose = value
    if bend(old) == bend(value) or spec.external_body is not None or spec.optimizer.method == "force_form":
        return out
    from biotopo.engine.finish import thickness_of
    from biotopo.engine.first_fit import GRID_RESERVE
    from biotopo.engine.rounds import _changed, _faces, _push_on
    from biotopo.engine.thin_rounds import _with, least_mm
    from biotopo.engine.thin_skin import thin_sheets
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    was = spec.purpose_base or {}
    base, made = was.get("parts") or {}, was.get("made") or {}
    keep, parts = set(keep), {}
    root = spec.model_copy(deep=True)                                                 # the project from which everything is counted
    for i, st in enumerate(spec.strokes):
        if st.kind not in ("spine", "plate", "shell", "wall") or st.name in keep or thickness_of(st) is None:
            continue
        now = _own(st)
        known = base.get(st.name)
        parts[st.name] = known if known is not None and made.get(st.name) == now else {"at": old, "own": now}      # changed since by hand, by an AI or by the rounds: counted from here on
        root.strokes[i] = _put(st, parts[st.name]["own"])
    voxel, thin = float(estimate_solver_voxel_mm(root)), bool(thin_sheets(root))
    lo, hi = _outer(root.strokes)
    faces, h = _faces(root), bend(value)
    scale = float(getattr(root.loads, "model_scale", 1.0) or 1.0)
    sheets: Dict[str, Tuple[float, float]] = {}
    for i, st in enumerate(root.strokes):
        if st.name not in parts:
            continue
        ref = bend(parts[st.name]["at"])
        if ref == h:
            out.strokes[i] = st
            continue
        a, b = (new / before for new, before in zip(_growth(root, st, h, thin), _growth(root, st, ref, thin)))
        t, cells = thickness_of(st)
        least = least_mm(root, st) / scale if thin else max(GRID_RESERVE * cells * voxel, float(root.bionic.min_wall_mm or 0.0))
        floor = min(1.0, least / max(t, 1e-9))                                         # what can still be drawn and built
        a, b = max(a, floor), max(b, floor)
        if st.kind in ("shell", "wall") or (thin and st.kind != "plate"):
            own = (float(st.radius_start), float(st.radius_end)) if st.kind == "spine" else (t, t)
            sheets[st.name] = (own[0] * a, own[1] * b)
        elif st.kind in ("spine", "plate") and len(st.points) > 1:
            d = _changed(st, (a, b), lo, hi, _push_on(root, st) if st.kind == "plate" else None, faces)
            new = type(st).model_validate(d)
            if st.kind == "plate" and h > 0.0 and touched(root, st) and not st.flat_top:
                wide = min(v for v in (new.width_start, new.width_end) if v is not None) if (new.width_start or new.width_end) else 2.0 * min(new.radius_start, new.radius_end) * new.flatten_y
                new.corner_mm = round(max(float(st.corner_mm or 0.0), CORNER * h * wide), 2)
            out.strokes[i] = new
    if sheets:
        sized = _with(root, sheets)
        for i, st in enumerate(sized.strokes):
            if st.name in sheets:
                out.strokes[i] = st
    blend = spec.bionic.joint_blend_mm                                                  # None follows the value by itself (`joint_blend`)
    soft = was.get("blend") if was.get("blend") and was["blend"]["made"] == blend else {"at": old, "own": blend, "made": blend}
    if soft["own"] is not None:
        k = _between(*SOFT, h) / _between(*SOFT, bend(soft["at"]))
        out.bionic.joint_blend_mm = soft["own"] if bend(soft["at"]) == h else round(float(np.clip(soft["own"] * k, 0.5, 200.0)), 2)
    left = [n for n, q in parts.items() if bend(q["at"]) != h]
    out.purpose_base = None if not left and (soft["own"] is None or bend(soft["at"]) == h) else {
        "parts": parts, "made": {st.name: _own(st) for st in out.strokes if st.name in parts}, "blend": {**soft, "made": out.bionic.joint_blend_mm}}
    return out


def before_sparing(spec: Any) -> Optional[Any]:
    """The project with the thicknesses it had before the slider made it slimmer, still with its sparing value; None when the slider took nothing away.

    The slider slims every part alike, for the eye. Rounds that start there soon meet a part that is too slim, though others could still give much, so
    they start from here: a chair came out at 9.0 kg instead of 10.2."""
    parts = (spec.purpose_base or {}).get("parts") or {}
    if of(spec) >= 0.0 or not any(bend(q["at"]) > of(spec) for q in parts.values()):
        return None
    out = spec.model_copy(deep=True)
    made = (spec.purpose_base or {}).get("made") or {}
    out.strokes = [_put(st, parts[st.name]["own"]) if st.name in parts and made.get(st.name) == _own(st) else st for st in out.strokes]
    out.purpose_base = None
    return out


def follow(before: Any, after: Any, keep: Iterable[str] = ()) -> Any:
    """`after` with its thicknesses moved, when only the slider was moved; a change that draws the parts anew already knows the value."""
    if bend(before.bionic.material_purpose) == bend(after.bionic.material_purpose) or [st.model_dump() for st in before.strokes] != [st.model_dump() for st in after.strokes]:
        return after
    start = after.model_copy(deep=True)
    start.bionic.material_purpose, start.purpose_base = before.bionic.material_purpose, before.purpose_base
    out = moved(start, after.bionic.material_purpose, keep)
    blend = after.bionic.joint_blend_mm
    if blend != before.bionic.joint_blend_mm and out.bionic.joint_blend_mm != blend:      # given in the same step: it is already the size for this value
        out.bionic.joint_blend_mm = blend
        out.purpose_base = {**(out.purpose_base or {"parts": {}, "made": {}}), "blend": {"at": after.bionic.material_purpose, "own": blend, "made": blend}}
    return out


# ------------------------------------------------------------------------------------------------ one sentence for the AI
_WORDS = (
    ("- PO CO MATERIAŁ (`bionic.material_purpose` = {v}): oszczędnie. Daj tylko tyle materiału, ile potrzebują siły z wymaganym zapasem: smukłe części, małe naroża, nic na wszelki wypadek.",
     "- WHAT THE MATERIAL IS FOR (`bionic.material_purpose` = {v}): sparing. Give only as much material as the forces need with the required margin: slim parts, small fillets, nothing just in case."),
    ("- PO CO MATERIAŁ (`bionic.material_purpose` = {v}): po równo. Materiał idzie za siłami, a tam, gdzie rzeczy dotyka człowiek, może go być trochę więcej.",
     "- WHAT THE MATERIAL IS FOR (`bionic.material_purpose` = {v}): in balance. The material follows the forces, and where people touch the thing there may be a little more of it."),
    ("- PO CO MATERIAŁ (`bionic.material_purpose` = {v}): hojnie. Materiał służy też wygodzie i urodzie: pełniejsze gałęzie, szerokie i miękkie nasady i naroża, grubsze i zaokrąglone siedzisko, blat i krawędzie pod dłoń, ale bez guzów i bez brył doklejonych dla masy.",
     "- WHAT THE MATERIAL IS FOR (`bionic.material_purpose` = {v}): generous. The material also serves comfort and beauty: fuller branches, wide and soft branch feet and fillets, a thicker and rounded seat, table top and edges for the hand, but no lumps and no bodies added only for mass."),
)


def words(value: Any, lang: str = "pl") -> str:
    """The sentence for the prompt; '' when the user left the slider alone, so that the prompt stays the same to the letter."""
    try:
        v = min(1.0, max(0.0, float(value)))
    except (TypeError, ValueError):
        return ""
    return _WORDS[0 if v < 0.35 else 1 if v < 0.65 else 2][1 if lang == "en" else 0].format(v=f"{v:g}")


def parts_changed(before: Any, after: Any) -> List[str]:
    a = {st.name: _own(st) for st in before.strokes}
    return [st.name for st in after.strokes if a.get(st.name) != _own(st)]

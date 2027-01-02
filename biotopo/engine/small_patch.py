"""A large force of a person or of goods on a tiny patch of the project: the check then finds a weak place that real use does not have.

A back does not lean on 8 x 10 mm. A screw, a hook or a blade does press on a few square millimetres, so the program speaks only when the
names say that the force comes from something soft or wide, and stays silent when they name something small and hard. It never changes the
patch by itself: the notice carries a real one as a correction for one click.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from biotopo.notices import notice, pl_num

PRESSURE = 0.5                 # MPa. A sitting person presses with 0.01 to 0.1, a heel or a fist with up to 0.5
SMALL = 2500.0                 # mm2
LEAST_FORCE = 50.0             # N

# (words in the names, how the thing is called, the real patch: across x along, in mm)
_WIDE = (
    (r"oparc|plec|back(?!et)|lean(?!er)", ("plecy", "a back"), (250.0, 80.0)),
    (r"siedz|siad|seat|sit(?!e)|osob|person|people|ludz|czlowiek|człowiek", ("siedząca osoba", "a sitting person"), (250.0, 250.0)),
    (r"dlon|dłon|dłoń|reka|ręka|ręk|hand(?!le)|palm|uchwyt_dl|grip", ("dłoń", "a hand"), (80.0, 40.0)),
    (r"stopa_czl|foot_of|stoj|step(?!per)|tread|schod|walk", ("stopa człowieka", "a foot"), (240.0, 90.0)),
    (r"ksiaz|książ|book|towar|goods|donic|plant|pot(?![a-z])|bagaz|bagaż|luggage", ("rzeczy na półce", "things on a shelf"), (200.0, 150.0)),
)
_HARD = re.compile(r"srub|śrub|screw|bolt|wkret|wkręt|hak|hook|ostrz|noz|nóż|blade|knife|sworz|pin(?![a-z])|os_|oś|axle|shaft|walek|wałek|lozysk|łożysk|bearing|lin[aęy](?![a-z])|rope|cable|kabel|chain|lancuch|łańcuch|"
                   r"zaczep|clip|karabin|ring|kolek|kołek|dowel|nit(?![a-z])|rivet|czop|gwint|thread|nakret|nakręt|nut(?![a-z])|motor|silnik|gwozd|gwóźdź|nail|wieszak|hanger|spring|sprezyn|sprężyn", re.I)


def _axis(force: np.ndarray) -> Optional[int]:
    k = int(np.argmax(np.abs(force)))
    return k if abs(float(force[k])) >= 0.8 * float(np.linalg.norm(force)) else None                # a slanted force has no simple patch


def _half(z: Any) -> Optional[np.ndarray]:
    if z.shape == "box":
        return np.array([z.radius, z.hole_radius or z.radius, 0.5 * z.height])
    if z.shape == "cylinder":
        half = np.full(3, float(z.radius))
        half["xyz".index(z.axis)] = 0.5 * z.height
        return half
    return np.full(3, float(z.radius)) if z.shape == "sphere" else None


def _who(spec: Any, z: Any, at: np.ndarray, half: np.ndarray) -> Optional[Tuple[Tuple[str, str], Tuple[float, float]]]:
    """What presses here, by the names of the zone, of its force in the list and of the panel or plate it lies on."""
    words = [z.name] + [f"{q.label.pl} {q.label.en}" for q in spec.loads.forces if z.name in (q.carried_by or [])]
    said = " ".join(words)
    if _HARD.search(said):
        return None
    under = []
    for b in spec.zones:
        size = _half(b) if b.role == "solid_body" else None
        if size is not None and (np.abs(at - np.asarray(b.center, float)) <= size + half + 8.0).all():
            under.append(b.name)
    for text in (said, " ".join(under)):
        for pattern, who, size in _WIDE:
            if re.search(pattern, text, re.I):
                return who, size
    return None


def _surface_span(spec: Any, mesh: Any, at: np.ndarray, half: np.ndarray, k: int, depth: float) -> Tuple[np.ndarray, np.ndarray]:
    """Extent of the panel or plate under the patch; without one, of the body in a thin layer across the force."""
    spans = []
    for b in spec.zones:
        size = _half(b) if b.role == "solid_body" and b.shape == "box" else None
        if size is not None:
            spans.append((np.asarray(b.center, float) - size, np.asarray(b.center, float) + size))
    for st in spec.strokes:
        if st.kind == "plate" and len(st.points) > 1:
            p = np.asarray(st.points, float)
            n = np.asarray(st.plane_normal if st.plane_normal is not None else (0.0, 0.0, 1.0), float)
            b = np.cross(p[-1] - p[0], n)
            b = np.abs(b) / max(float(np.linalg.norm(b)), 1e-9) * 0.5 * min(float(st.width_start or 2.0 * st.radius_start), float(st.width_end or 2.0 * st.radius_end))
            spans.append((p.min(0) - b, p.max(0) + b))
    here = [q for q in spans if ((at >= q[0] - half - 8.0) & (at <= q[1] + half + 8.0)).all() and int(np.argmin(q[1] - q[0])) == k]
    if here:
        return max(here, key=lambda q: float(np.prod(np.delete(q[1] - q[0], k))))
    v = np.asarray(mesh.vertices)
    near = v[np.abs(v[:, k] - at[k]) <= depth]
    return (near.min(0), near.max(0)) if len(near) > 3 else (at, at)


def _real_field(spec: Any, z: Any, k: int, half: np.ndarray, size: Tuple[float, float], mesh: Any) -> Dict[str, Any]:
    at = np.asarray(z.center, float)
    """The patch grows on its panel, moves away from the edge when it must, and still covers the place that was given."""
    lo, hi = _surface_span(spec, mesh, at, half, k, max(float(half[k]) + 2.0, 6.0))
    a, b = [i for i in range(3) if i != k]
    new, mid = half.copy(), at.copy()
    wide = {a: size[0], b: size[1]} if k == 2 or b == 2 else {a: size[1], b: size[0]}               # across the thing it is long, upwards it is low
    for i, full in wide.items():
        edge = max(0.0, min(float(hi[i] - at[i]), float(at[i] - lo[i])))
        new[i] = max(half[i], 0.5 * min(full, float(hi[i] - lo[i]), 20.0 * edge))                      # moved by 0.9 of its half at most
        if hi[i] - lo[i] > 2.0 * new[i]:
            mid[i] = float(np.clip(at[i], lo[i] + new[i], hi[i] - new[i]))
    return {"name": z.name, "shape": "box", "axis": "z", "center": [round(float(v), 1) for v in mid], "radius": round(float(new[0]), 1), "hole_radius": round(float(new[1]), 1),
            "height": round(2.0 * float(new[2]), 1), "rounded_mm": 0.0, "add_solid_boss": False, "force_vector": [float(v) for v in z.force_vector]}


def found(spec: Any, mesh: Any) -> List[Dict[str, Any]]:
    """[{zone, force_n, patch_mm, who, field}]: tiny patches under a force that needs a wide one."""
    out = []
    if getattr(spec, "external_body", None) is not None or float(getattr(spec.loads, "model_scale", 1.0) or 1.0) > 1.0:
        return out
    for z in spec.zones:
        half = _half(z) if z.role == "load" else None
        force = np.asarray(z.force_vector if z.role == "load" and z.force_vector is not None else (0, 0, 0), float)
        size = float(np.linalg.norm(force))
        k = _axis(force) if size >= LEAST_FORCE else None
        if half is None or k is None or (z.shape == "cylinder" and float(z.hole_radius or 0.0) > 0.0):      # a ring around a tube or a bolt is a clamp, whoever holds the other end
            continue
        across = [2.0 * float(half[i]) for i in range(3) if i != k]
        area = across[0] * across[1]
        if area >= SMALL or size / area < PRESSURE:
            continue
        who = _who(spec, z, np.asarray(z.center, float), half)
        if who is None:
            continue
        field = _real_field(spec, z, k, half, who[1], mesh)
        new = [2.0 * field["radius"], 2.0 * field["hole_radius"], field["height"]]
        wide = [new[i] for i in range(3) if i != k]
        if wide[0] * wide[1] < 2.0 * area:                                               # the body has no more room there: nothing to offer
            continue
        out.append({"zone": z.name, "force_n": size, "patch_mm": across, "field_mm": wide, "who": who[0], "field": field})
    return out


def small_patch_notice(spec: Any, mesh: Any) -> Optional[Dict[str, Any]]:
    rows = found(spec, mesh)
    if not rows:
        return None
    mm = lambda q: f"{q[0]:.0f} × {q[1]:.0f} mm"  # noqa: E731
    pl = "; ".join(f"„{r['zone'].replace('_', ' ')}”: {r['force_n']:.0f} N na {mm(r['patch_mm'])}, a {r['who'][0]} to raczej ok. {mm(r['field_mm'])}" for r in rows)
    en = "; ".join(f"“{r['zone'].replace('_', ' ')}”: {r['force_n']:.0f} N on {mm(r['patch_mm'])}, while {r['who'][1]} is rather about {mm(r['field_mm'])}" for r in rows)
    press = max(r["force_n"] / (r["patch_mm"][0] * r["patch_mm"][1]) for r in rows)
    note = notice(
        "force_on_small_patch",
        f"Duża siła działa na maleńkim polu ({pl}). To nacisk do {pl_num(f'{press:.1f}')} MPa, więc najsłabsze miejsce może wynikać z pola, a nie z kształtu. Wielkość siły się nie zmieni. Jeśli naciska tam coś małego i twardego, zostaw, jak jest.",
        f"A large force acts on a tiny patch ({en}). That is a pressure of up to {press:.1f} MPa, so the weakest place may come from the patch and not from the shape. The size of the force will not change. If something small and hard presses there, leave it as it is.")
    return {**note, "fix": {"pl": "Rozłóż siłę na prawdziwe pole", "en": "Spread the force over a real patch", "patch": {"upsert_zones": [r["field"] for r in rows]}}}

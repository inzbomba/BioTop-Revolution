"""Why this shape: force -> pattern from nature -> what came of it, with places to point at.

Every number is read from the project or measured on the finished body, and `how` says which. A likeness is called a likeness
("resembles"); a pattern is named only when the project uses it. What is not known is left out, so a poor project gets a short story.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

G = 9.81
MANY = 300                                                           # more openings than this are a texture, and nobody counts a texture
PATTERNS = {                                                         # value in the project: (person of the gallery, PL, EN)
    "trabecular_bone": ("wolff", "beleczki kości", "bone struts"), "plant_venation": ("mattheck", "żyłki liścia", "leaf veins"),
    "gyroid": ("schoen", "gyroid", "the gyroid"), "schwarz_p": ("schwarz", "powierzchnia Schwarza P", "the Schwarz P surface"), "schwarz_d": ("schwarz", "powierzchnia Schwarza D", "the Schwarz D surface"),
    "voronoi_truss": ("voronoy", "komórki piany", "foam cells"), "bamboo_nodes": ("thompson", "bambus z przegrodami", "bamboo with its partitions"),
    "euplectella_glass": ("haeckel", "szklana gąbka", "the glass sponge"), "nautilus_spiral": ("thompson", "muszla łodzika", "the nautilus shell"),
    "honeycomb_diatom": ("haeckel", "pancerzyk okrzemki", "the diatom shell"), "arboreal_canopy": ("mandelbrot", "korona drzewa", "the crown of a tree"),
    "bouligand_helicoid": ("bouligand", "skręcone warstwy pancerza kraba", "the turned layers of a crab shell"), "spinodoid": ("turing", "wzór spinodalny", "a spinodal pattern"),
    "octet_truss": ("fuller", "krata z trójkątów", "a lattice of triangles"), "auxetic": (None, "komórki, które przy rozciąganiu grubieją", "cells that grow thicker when pulled"),
}
METHODS = {
    "sko_tree": ("mattheck", "W projekcie wybrana jest metoda SKO.", "The project uses the SKO method."),
    "bone_remodeling": ("wolff", "Program przebudowywał materiał tak, jak robi to kość: ujmował tam, gdzie nic nie pracuje.", "The program remodelled the material the way bone does: it took away where nothing works."),
    "stress_constrained": (None, "Program szukał bryły o równym naprężeniu.", "The program looked for a body with even stress."),
    "force_form": ("bendsoe", "Kształt wyrósł z samych sił: każda liczyła się osobno, a rządziła najgorsza.", "The shape grew from the forces alone: each counted on its own and the worst one led."),
    "simp": ("bendsoe", "Komputer sam rozkładał materiał, szukając najsztywniejszej bryły.", "The computer placed the material by itself, looking for the stiffest body."),
}


def _comma(text: str) -> str:
    return re.sub(r"(?<=\d)\.(?=\d)", ",", text)


def _w(pl: str, en: str) -> Dict[str, str]:
    return {"pl": _comma(pl), "en": en}


def _amount(v: float) -> str:
    return f"{float(f'{v:.3g}'):g}"


def _mm(v: float) -> str:
    return f"{v / 1000:.2f} m" if v >= 1000 else f"{v:.0f} mm" if v >= 10 else f"{v:.1f} mm"


def _name(label: Dict[str, str]) -> Tuple[str, str]:
    """A load that only has the name of its zone ("LC1_seat_1300N") is not a word for people."""
    code = label["pl"] == label["en"] and re.search(r"[_\d]", label["pl"])
    return ("Ciężar w projekcie", "Load in the project") if code else (label["pl"], label["en"])


def _force(q: Dict[str, Any]) -> Tuple[str, str]:
    unit = "kg/m²" if q["unit"] == "kg/m2" else q["unit"]
    times = f"{q['times']} × " if q.get("times", 1) > 1 else ""
    return tuple(f"{name}: {times}{_amount(q['value'])} {unit}" for name in _name(q["label"]))  # type: ignore[return-value]


def together(extra: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One load that a sketch laid in several places (“top 1.1”, “top 1.2” …) is one load again."""
    out: Dict[Any, Dict[str, Any]] = {}
    for q in extra:
        stem = {k: re.sub(r"[\s_]+\d+(\.\d+)+$", "", str(v)) for k, v in q["label"].items()}
        key = (stem.get("pl"), q["unit"], q.get("direction"), q.get("acts", True)) if stem != q["label"] else id(q)
        out[key] = {**q, "label": stem, "value": round(out[key]["value"] + q["value"], 3)} if key in out else {**q, "label": stem}
    return list(out.values())


def _acting(forces: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = [q for q in forces["items"] if q["on"]] or together([q for q in forces["extra"] if q.get("acts", True)])
    weight = lambda q: q["value"] * q.get("times", 1) * (1.0 if q["unit"] == "N" else 1e3 if q["unit"] == "kPa" else G)      # noqa: E731
    return sorted(rows, key=lambda q: (q.get("source") == "assumed", bool(q.get("instead")), -weight(q)))      # what the user asked for comes first


# ------------------------------------------------------------------------------------------------ measured on the body
class Body:
    def __init__(self, mesh: Any) -> None:
        from scipy.spatial import cKDTree

        self.mesh, self.tree = mesh, cKDTree(np.asarray(mesh.vertices))
        self.size = float(np.max(mesh.extents))

    def thickness(self, p: np.ndarray) -> float:
        """Diameter of the largest ball round a point of the axis that still fits in the body."""
        return 2.0 * float(self.tree.query(p)[0])

    def openings(self) -> int:
        """How many times one can see through between its members (the genus, from vertices, edges and triangles); 0 when the surface is open or in pieces."""
        m = self.mesh
        return int(1 - m.euler_number // 2) if m.is_watertight and m.body_count == 1 else 0


def _arms(spines: Sequence[Any], p: np.ndarray, tol: float) -> List[Tuple[float, np.ndarray]]:
    """(radius, direction away from p) of every spine that meets at p; one that runs through gives two."""
    out: List[Tuple[float, np.ndarray]] = []
    for s in spines:
        pts = np.asarray(s.points, float)
        d = np.linalg.norm(pts - p, axis=1)
        i = int(np.argmin(d))
        if d[i] > tol:
            continue
        r = s.radius_start + (s.radius_end - s.radius_start) * i / (len(pts) - 1)
        for j in (i - 1, i + 1):
            if 0 <= j < len(pts):
                v = pts[j] - pts[i]
                if np.linalg.norm(v) > 1e-6:
                    out.append((float(r), v / np.linalg.norm(v)))
    return out


def forks(spec: Any, size: float) -> List[Dict[str, Any]]:
    """Places where one branch divides: {at, trunk, boughs, angle of the two thickest boughs}, the thickest first."""
    spines = [s for s in spec.strokes if s.kind == "spine" and len(s.points) >= 2]
    found: List[Dict[str, Any]] = []
    for s in spines:
        for p, r in ((np.asarray(s.points[0], float), s.radius_start), (np.asarray(s.points[-1], float), s.radius_end)):
            if any(np.linalg.norm(p - f["at"]) < 0.06 * size for f in found):
                continue
            arms = sorted(_arms(spines, p, max(0.8 * r, 1.0)), key=lambda a: -a[0])
            if not 3 <= len(arms) <= 7:
                continue
            a, b = arms[1][1], arms[2][1]
            angle = float(np.degrees(np.arccos(np.clip(a @ b, -1, 1))))
            if arms[0][0] > 1.08 * arms[2][0] and 15.0 <= angle <= 150.0:      # a real fork: one thicker trunk, boughs that part
                found.append({"at": p, "trunk": arms[0][0], "boughs": len(arms) - 1, "angle": angle})
    return sorted(found, key=lambda f: -f["trunk"] * f["boughs"])


def _taper(spec: Any, body: Body) -> Optional[Dict[str, Any]]:
    """The longest branch that starts at a support, when the body is clearly thicker near the support."""
    ends = [np.asarray(z.center, float) for z in spec.zones if z.role in ("anchor", "ground_contact")]
    best = None
    for s in spec.strokes:
        pts = np.asarray(s.points, float)
        if s.kind != "spine" or len(pts) < 3 or not ends:
            continue
        near = [min(np.linalg.norm(p - e) for e in ends) for p in (pts[0], pts[-1])]
        if min(near) > 0.12 * body.size:
            continue
        pts = pts if near[0] <= near[1] else pts[::-1]
        length = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
        low, high = body.thickness(pts[1]), body.thickness(pts[-2] if len(pts) > 3 else pts[-1])
        if length > 0.2 * body.size and low > 1.15 * high > 0 and (best is None or length > best["length"]):
            best = {"at": pts[len(pts) // 2], "low": low, "high": high, "length": length}
    return best


# ------------------------------------------------------------------------------------------------ the story
def _place(ident: str, at: Any, name: Dict[str, str], force: Dict[str, str], body: Dict[str, str], how: Dict[str, str], nature: Optional[Dict[str, str]] = None, who: Optional[str] = None, r: float = 0.0) -> Dict[str, Any]:
    out = {"id": ident, "at": [round(float(v), 2) for v in at], "r": round(float(r), 2), "name": name, "force": force, "body": body, "how": how}
    return {**out, **({"nature": nature} if nature else {}), **({"who": who} if who else {})}


def _hot_spot(body: Body, sm: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    fc = sm.get("final_check") or {}
    name, nature = _w("Tu pracuje najmocniej", "Works hardest here"), _w("Kość w takim miejscu gęstnieje.", "Bone grows denser in such a place.")
    at = fc.get("hotspot_mm")
    if at and not fc.get("error") and fc.get("sf_max_excl"):
        first = (fc.get("exact") or {}).get("sf_max_excl") or fc["sf_max_excl"]
        factor = min(first, (fc.get("spot") or {}).get("factor") or first)
        cut = np.floor(factor * 100 + 1e-9) / 100                    # never rounded up, as in the verdict
        return _place("spot", at, name, _w("Tu spotyka się najwięcej sił.", "The most forces meet here."), _w(f"Zapas w tym punkcie: {cut:.2f}×.", f"Margin at this point: {cut:.2f}×."),
                      _w("Z kontroli gotowej bryły.", "From the check of the finished body."), nature, "wolff", 0.09 * body.size)
    spots = sm.get("stress_hotspots_mm") or []
    if not spots:
        return None
    return _place("spot", spots[0], name, _w("Tu spotyka się najwięcej sił.", "The most forces meet here."), _w("Zapasu jeszcze nie znam. Powie go „Policz”.", "The margin is not known yet. “Calculate” will tell it."),
                  _w("Miejsce wskazało szybkie liczenie.", "The quick calculation points here."), nature, "wolff", 0.09 * body.size)


def _load_place(spec: Any, body: Body, forces: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    zones = [(z.name, np.asarray(z.center, float), float(np.linalg.norm(z.force_vector))) for z in spec.zones if z.role == "load" and np.linalg.norm(z.force_vector) > 0]
    zones += [(s.name, np.mean(np.asarray(s.points, float), axis=0), 0.0) for s in spec.strokes if s.kind == "plate" and float(s.surface_pressure_kpa or 0.0) > 0.0 and s.points]
    if not zones:
        return None
    name, at, _size = max(zones, key=lambda q: q[2])
    row = next((q for q in forces["items"] if name in (q.get("carried_by") or []) and q["on"]), None) or next((q for q in forces["extra"] if q["label"]["pl"] == name), None)
    if row is None:
        return None
    d, i = body.tree.query(at)
    pl, en = _force(row)
    d_sup = [np.asarray(q.center, float) for q in spec.zones if q.role in ("anchor", "ground_contact")]
    far = min((float(np.linalg.norm(at - q)) for q in d_sup), default=0.0)
    return _place("load", body.mesh.vertices[i] if d < 0.2 * body.size else at, _w("Tu siada ciężar", "The load sits here"), _w(pl + ".", en + "."),
                  _w(f"Stąd ma {_mm(far)} w prostej linii do najbliższej podpory." if far else "Stąd ciężar szuka drogi do podpór.", f"From here it is {_mm(far)} in a straight line to the nearest support." if far else "From here the load looks for a way to the supports."),
                  _w("Z projektu: miejsce siły i podpory.", "From the project: the places of the force and the supports."), r=0.12 * body.size)


def _nature(spec: Any, has_forks: bool) -> Tuple[Optional[Dict[str, str]], Optional[str]]:
    used = [k for k, v in sorted((spec.bionic.strategy_weights or {}).items(), key=lambda q: -q[1]) if v > 0 and k in PATTERNS]
    used = used or [k for k in [*(spec.bionic.bio_patterns_mix or []), spec.bionic.bio_pattern] if k in PATTERNS]
    used = list(dict.fromkeys(used))[:3]
    if used:
        pl, en = ", ".join(PATTERNS[k][1] for k in used), ", ".join(PATTERNS[k][2] for k in used)
        return _w(f"Wzór w projekcie: {pl}.", f"Pattern in the project: {en}."), PATTERNS[used[0]][0]
    if has_forks:
        return _w("Przypomina drzewo: pień dzieli się na konary.", "It resembles a tree: a trunk divides into boughs."), "mattheck"
    who, pl, en = METHODS.get(spec.optimizer.method, (None, "", ""))
    return (_w(pl, en), who) if pl and spec.external_body is None else (None, None)


def _count(n: int, one: str, few: str, many: str) -> str:
    return f"{n} {one if n == 1 else few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else many}"


def story(spec: Any, mesh: Any, sm: Dict[str, Any], forces: Dict[str, Any]) -> Dict[str, Any]:
    """{force, nature, body: short lines (left out when unknown), who, said: words of the author of the project, places}."""
    body = Body(mesh)
    split, holes = forks(spec, body.size), body.openings()
    acting, out = _acting(forces), {}
    if acting:
        rows = acting[:2] if len({_name(q["label"]) for q in acting[:2]}) > 1 else acting[:1]              # the same unnamed load twice says nothing more
        words = [_force(q) for q in rows]
        out["force"] = _w(". ".join(w[0] for w in words) + ".", ". ".join(w[1] for w in words) + ".")
    nature, who = _nature(spec, bool(split)) if spec.external_body is None else (None, None)                   # the shape of a body from a file has another author
    if nature:
        out.update(nature=nature, who=who)
    supports = sum(1 for z in spec.zones if z.role in ("anchor", "ground_contact"))
    pl = [_count(supports, "podpora", "podpory", "podpór")] * bool(supports) + [_count(len(split), "rozwidlenie", "rozwidlenia", "rozwidleń")] * bool(split) + [_count(holes, "prześwit", "prześwity", "prześwitów")] * (0 < holes <= MANY)
    en = [f"{supports} support{'s' * (supports != 1)}"] * bool(supports) + [f"{len(split)} fork{'s' * (len(split) != 1)}"] * bool(split) + [f"{holes} opening{'s' * (holes != 1)}"] * (0 < holes <= MANY)
    if pl:
        out["body"] = {"pl": ", ".join(pl) + ".", "en": ", ".join(en) + "."}
    if str(spec.ai_reasoning or "").strip():
        out["said"] = str(spec.ai_reasoning).strip()[:600]

    places = [_load_place(spec, body, forces)]
    for n, f in enumerate(split[:2], 1):
        thick = body.thickness(f["at"])
        places.append(_place(f"fork{n}", f["at"], _w("Rozwidlenie" if n == 1 else "Drugie rozwidlenie", "The fork" if n == 1 else "Another fork"), _w("Jedna droga ciężaru dzieli się na kilka.", "One way of the load divides into several."),
                             _w(f"Konary rozchodzą się pod kątem {f['angle']:.0f}°. Węzeł ma {_mm(thick)} grubości.", f"The boughs part at {f['angle']:.0f}°. The node is {_mm(thick)} thick."),
                             _w("Kąt z osi gałęzi w projekcie, grubość zmierzona na bryle.", "The angle from the axes in the project, the thickness measured on the body."),
                             _w("Przypomina rozwidlenie drzewa: pień grubszy, konary cieńsze.", "It resembles the fork of a tree: a thicker trunk, thinner boughs."), "mattheck", 0.14 * body.size))
    t = _taper(spec, body)
    if t:
        places.append(_place("taper", t["at"], _w("Grubsza przy podporze", "Thicker near the support"), _w("Tędy ciężar schodzi do podpory.", "This is how the load reaches the support."),
                             _w(f"Przy podporze {_mm(t['low'])}, dalej {_mm(t['high'])}.", f"{_mm(t['low'])} near the support, {_mm(t['high'])} further on."), _w("Zmierzone na bryle: największa kula, która mieści się w gałęzi.", "Measured on the body: the largest ball that fits in the branch."),
                             _w("Przypomina pień, grubszy u dołu.", "It resembles a trunk, thicker at the bottom."), "mattheck", 0.2 * body.size))
    places.append(_hot_spot(body, sm))
    return {**out, "places": [p for p in places if p]}

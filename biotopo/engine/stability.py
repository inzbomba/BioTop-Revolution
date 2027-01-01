"""Tipping over and sliding of a body that only stands on its feet, and what each foot asks of the floor.

The FEM check holds the feet, so it cannot see that they slip, lift or turn; the forces it needs to hold them say so."""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

SAFE = 1.5
FRICTION = 0.3


def _hull(p: np.ndarray) -> np.ndarray:
    """Convex hull, counter-clockwise; one point or a line stay as they are."""
    pts = sorted(set(map(tuple, np.round(p, 6))))
    if len(pts) <= 2:
        return np.array(pts, float)

    def half(q: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
        out: List[Tuple[float, float]] = []
        for r in q:
            while len(out) >= 2 and (out[-1][0] - out[-2][0]) * (r[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (r[0] - out[-2][0]) <= 1e-12:
                out.pop()
            out.append(r)
        return out

    a, b = half(pts), half(pts[::-1])
    return np.array(a[:-1] + b[:-1], float)


def falls(t: Any) -> bool:
    """Judged on the exact factor; 0 is a factor like any other (a force that lifts the thing leaves nothing to hold it)."""
    return isinstance(t, dict) and bool(t["falls"] if "falls" in t else t.get("factor") is not None and float(t["factor"]) < 1.0)


def slides(t: Any) -> bool:
    return isinstance(t, dict) and bool(t["slides"] if "slides" in t else t.get("slide_factor") is not None and float(t["slide_factor"]) < 1.0)


def slide_words(t: Dict[str, Any]) -> Tuple[str, str]:
    from biotopo.notices import below, pl_num

    k, mu = below(float(t["slide_factor"]), 1.0), f"{t.get('friction', FRICTION):g}"
    case = f" (układ „{t['slide_case']}”)" if t.get("slide_case") and t["slide_case"] != "all" else ""
    return (f"Rzecz przesunie się po podłodze: przy tarciu {pl_num(mu)} zapas na poślizg wynosi {pl_num(k)}, a musi być co najmniej 1{case}. Przykręć ją, dociąż albo daj gumowe stopy.",
            f"The thing will slide on the floor: with a friction of {mu} the factor against sliding is {k}, at least 1 is needed{case.replace('układ', 'case').replace('„', '“')}. Bolt it down, add weight or use rubber feet.")


def words(t: Dict[str, Any]) -> Tuple[str, str]:
    """One sentence for people about a small factor."""
    from biotopo.notices import below, pl_num

    if t.get("lifts"):
        case = f" (układ „{t['case']}”)" if t.get("case") and t["case"] != "all" else ""
        return (f"Obciążenie unosi rzecz z podłogi, bo ciągnie w górę mocniej, niż ona waży{case}. Przykręć ją albo dociąż.",
                f"The load lifts the thing off the floor, because it pulls up harder than the thing weighs{case.replace('układ', 'case').replace('„', '“')}. Bolt it down or add weight.")
    k = below(float(t["factor"]), 1.0 if falls(t) else SAFE)
    case = f" (układ „{t['case']}”)" if t.get("case") and t["case"] != "all" else ""
    head = ("Rzecz przewraca się", "The thing falls over") if falls(t) else ("Rzecz może się przewrócić", "The thing may tip over")
    return (f"{head[0]}: stoi na stopach, a zapas na przewrócenie wynosi {pl_num(k)}, potrzeba co najmniej 1,5{case}. Rozstaw stopy szerzej, obniż siłę poziomą, dociąż spód albo przykręć.",
            f"{head[1]}: it only stands on its feet and the factor against tipping is {k}, at least 1.5 is needed{case.replace('układ', 'case').replace('„', '“')}. Spread the feet, reduce the sideways force, add weight at the bottom or bolt it down.")


def tipping(feet: np.ndarray, forces: Iterable[Tuple[np.ndarray, np.ndarray]], centre: np.ndarray, weight_n: float, friction: float = FRICTION) -> Dict[str, Any]:
    """`feet`: points of contact (n, 3) on a horizontal floor. Factor = holding moment / overturning moment about the worst edge
    of the feet; below 1 it falls over. Own weight counts as holding only where it holds."""
    feet = np.asarray(feet, float)
    floor = float(feet[:, 2].min())
    pairs_ = list(forces)
    P = np.array([p for p, _f in pairs_] + [centre], float).reshape(-1, 3)
    Q = np.array([f for _p, f in pairs_] + [[0.0, 0.0, -float(weight_n)]], float).reshape(-1, 3)
    hull = _hull(feet[:, :2])
    if len(hull) == 1:
        edges = [(hull[0], np.array([math.cos(t), math.sin(t)])) for t in np.linspace(0, 2 * math.pi, 16, endpoint=False)]
    else:
        pairs = [(hull[i], hull[(i + 1) % len(hull)]) for i in range(len(hull))]
        edges = []
        for a, b in pairs:
            t = (b - a) / max(float(np.linalg.norm(b - a)), 1e-12)
            n = np.array([t[1], -t[0]])                                              # outwards for a counter-clockwise hull
            edges.append((a, n))
            if len(hull) == 2:
                edges += [(a, -n), (a, -t)]
    worst, where = math.inf, None
    for a, n in edges:
        lever = (np.asarray(a) - P[:, :2]) @ n                                      # > 0: the point is on the inner side of the edge
        up, side = -Q[:, 2] * lever, -(Q[:, :2] @ n) * (P[:, 2] - floor)             # moments: > 0 holds, < 0 tips over this edge
        hold = float(np.maximum(up, 0.0).sum() + np.maximum(side, 0.0).sum())
        over = float(np.maximum(-up, 0.0).sum() + np.maximum(-side, 0.0).sum())
        k = math.inf if over <= 1e-9 * max(hold, 1e-9) else hold / over
        if k < worst:
            worst, where = k, (a, n)
    down, push = -float(Q[:, 2].sum()), float(np.linalg.norm(Q[:, :2].sum(0)))
    slide = math.inf if push <= 1e-9 * max(down, 1e-9) else max(friction * down, 0.0) / push
    out: Dict[str, Any] = {"factor": round(min(worst, 99.0), 3), "slide_factor": round(min(slide, 99.0), 3), "friction": friction, "needed": SAFE, "ok": bool(worst >= SAFE),
                           "falls": bool(worst < 1.0), "slides": bool(slide < 1.0), "lifts": bool(down < 0.0)}      # decided before rounding
    if where is not None and math.isfinite(worst):
        out["towards"] = [round(float(v), 3) for v in where[1]]
    return out


# ------------------------------------------------------------------------------------------------ a building in the ground
TALL = 2500.0                                                       # mm: a thing of its own size as large as this is built, not put down


def is_building(spec: Any) -> bool:
    """Does it stand in the ground and not loose on a floor? A model drawn in scale, or a thing as large as a room."""
    if getattr(spec, "external_body", None) is not None or bool(getattr(spec.bionic, "scale_model_mode", False)):
        return False
    scale = float(spec.loads.model_scale or 1.0)
    return scale > 1.0 or str(spec.bionic.archetype) == "bionic_architecture" or scale * float(max(spec.bounding_box_mm)) >= TALL


def on_foundation(feet: np.ndarray, at: np.ndarray, loads: Sequence[np.ndarray], names: Sequence[str]) -> Optional[Dict[str, Any]]:
    """What the building does to its foundation: the case with the largest moment, and the largest forces of all cases. `feet`: held nodes, `at`: all
    nodes, in real mm; `loads` of every case on the nodes, (n, 3) or (n, 6) [N, N mm], with the own weight. By balance the foundation takes exactly what
    is put on the body; reactions of shells would lose the moments of clamped nodes. Moments about the middle of the feet at the floor; no partial factors."""
    feet, at = np.asarray(feet, float), np.asarray(at, float)
    if not len(feet) or not len(loads):
        return None
    mid = np.r_[0.5 * (feet[:, :2].min(0) + feet[:, :2].max(0)), feet[:, 2].min()]
    rows = []
    for name, r in zip(names, loads):
        r = np.asarray(r, float)
        m = np.cross(at - mid, r[:, :3]).sum(0) + (r[:, 3:6].sum(0) if r.shape[1] >= 6 else 0.0)
        f = r[:, :3].sum(0)
        rows.append({"case": name, "moment_knm": 1e-6 * float(np.hypot(m[0], m[1])), "down_kn": -1e-3 * float(f[2]), "sideways_kn": 1e-3 * float(np.hypot(f[0], f[1])), "twist_knm": 1e-6 * abs(float(m[2]))})
    worst = max(rows, key=lambda q: q["moment_knm"])
    tidy = lambda v: float(f"{v:.3g}")  # noqa: E731
    return {**{k: tidy(v) if k != "case" else v for k, v in worst.items()}, "most_down_kn": tidy(max(q["down_kn"] for q in rows)), "most_sideways_kn": tidy(max(q["sideways_kn"] for q in rows)),
            "most_up_kn": tidy(max(0.0, max(-q["down_kn"] for q in rows))), "cases": [{k: tidy(v) if k != "case" else v for k, v in q.items()} for q in rows]}


def foundation_words(f: Dict[str, Any]) -> Tuple[str, str]:
    from biotopo.notices import pl_num

    n = lambda v: f"{float(v):.3g}" if float(v) < 1000 else f"{float(v):.0f}"  # noqa: E731
    case = "" if f["case"] == "all" else f" (układ „{f['case']}”)"
    up = float(f.get("most_up_kn") or 0.0)
    return (f"Założenie: budowla jest zakotwiona w fundamencie, który musi przejąć moment {pl_num(n(f['moment_knm']))} kNm{case}, nacisk do {pl_num(n(f['most_down_kn']))} kN i siłę w bok do {pl_num(n(f['most_sideways_kn']))} kN"
            + (f", a także wyrywanie do {pl_num(n(up))} kN" if up > 0 else "") + ". To wartości bez współczynników obciążeń; fundamentu i zakotwienia program nie dobiera.",
            f"Assumption: the building is anchored in a foundation that has to take a moment of {n(f['moment_knm'])} kNm{case.replace('układ', 'case').replace('„', '“')}, a pressure of up to {n(f['most_down_kn'])} kN and a sideways force of up to {n(f['most_sideways_kn'])} kN"
            + (f", and an uplift of up to {n(up)} kN" if up > 0 else "") + ". These are values without load factors; the program does not size the foundation or the anchors.")


FOUND = {"pl": "Zakotwiona w fundamencie", "en": "Anchored in a foundation", "patch": {"loads": {"founded": True}}}
LOOSE = {"pl": "Jednak tylko stoi", "en": "It only stands after all", "patch": {"loads": {"founded": False}}}

Patch = Tuple[List[Any], np.ndarray, List[np.ndarray]]              # zones, nodes (n, 3) [mm], reaction of every case (n, 3) [N]


def foot_grip(feet: Sequence[Patch], names: Sequence[str], friction: float = FRICTION) -> Optional[Dict[str, Any]]:
    """Can friction alone hold every foot where the check held it? The sideways reaction of a foot against friction x its upward
    reaction; a foot that has to be pulled down has no friction. Legs set apart push their feet outwards even when the
    forces on the whole thing cancel out, so this is judged foot by foot. None without feet."""
    if not feet:
        return None
    worst: Optional[Dict[str, Any]] = None
    for i, name in enumerate(names):
        total = [r[i].sum(0) for _z, _p, r in feet]
        size = sum(float(np.linalg.norm(t)) for t in total)
        for (zones, pts, _r), t in zip(feet, total):
            side, press = float(np.hypot(t[0], t[1])), float(t[2])
            lack = max(side - friction * max(press, 0.0), -press)       # newtons that friction or the weight cannot give
            row = {"zone": zones[0].name, "at_mm": [round(float(v), 1) for v in pts.mean(0)], "case": name, "sideways_n": float(f"{side:.4g}"), "pressing_n": float(f"{press:.4g}"),
                   "friction_n": float(f"{friction * max(press, 0.0):.4g}"), "lifts": bool(-press > 0.01 * size), "ok": bool(lack <= 0.01 * size), "lack": lack / max(size, 1e-300)}
            if worst is None or row["lack"] > worst["lack"]:
                worst = row
    assert worst is not None
    worst.pop("lack")
    return {**worst, "friction": friction, "feet": len(feet)}


def grip_words(g: Dict[str, Any]) -> Tuple[str, str]:
    from biotopo.notices import pl_num

    case = "" if g["case"] == "all" else f" (układ „{g['case']}”)"
    side, grip = f"{g['sideways_n']:.3g}", f"{g['friction_n']:.3g}"
    if g["lifts"]:
        pull = f"{-g['pressing_n']:.3g}"
        head = (f"Stopa „{g['zone']}” odrywa się od podłogi: ciągnie ją w górę {pl_num(pull)} N{case}, a nic jej nie trzyma.",
                f"The foot “{g['zone']}” lifts off the floor: {pull} N pull it up{case.replace('układ', 'case').replace('„', '“')} and nothing holds it.")
        cure = ("Przykręć stopy albo dociąż tę stronę.", "Bolt the feet down or add weight on this side.")
    else:
        head = (f"Stopa „{g['zone']}” może się rozjechać po podłodze: pcha ją w bok {pl_num(side)} N, a tarcie utrzyma ok. {pl_num(grip)} N{case}.",
                f"The foot “{g['zone']}” may slide outwards on the floor: {side} N push it sideways and friction holds about {grip} N{case.replace('układ', 'case').replace('„', '“')}.")
        cure = ("Przykręć stopy albo połącz je ściągiem.", "Bolt the feet down or join them with a tie.")
    return (f"{head[0]} {cure[0]} Policzony zapas i ugięcie zakładają, że stopy się nie ruszą.", f"{head[1]} {cure[1]} The computed safety factor and deflection assume that the feet do not move.")


def turning_held(supports: Sequence[Patch], h: float) -> List[Dict[str, Any]]:
    """Narrow supports (up to two elements wide) whose reaction acts beside them: they do not only carry, they hold the rotation.

    A thing that rests on a narrow support presses on it within its width; anything further out needs a clamp. With a single
    support there is nothing to say: it has to be a clamp."""
    if len(supports) < 2:
        return []
    out = []
    for zones, pts, reactions in supports:
        z = zones[0]
        if len(zones) > 1 or z.shape != "box":
            continue
        width = np.array([2.0 * z.radius, 2.0 * (z.hole_radius or z.radius)])
        a = int(np.argmin(width))
        if width[a] > 2.0 * h or width[1 - a] < 3.0 * width[a]:
            continue
        for r in reactions:
            press = float(r[:, 2].sum())
            if abs(press) <= 0.05 * float(np.abs(r[:, 2]).sum()):          # also a case without any force
                continue
            off = float((r[:, 2] * (pts[:, a] - z.center[a])).sum()) / press
            if abs(off) > max(width[a], h):
                out.append({"zone": z.name, "axis": "xy"[a], "width_mm": round(float(width[a]), 2), "force_beside_mm": round(abs(off), 1)})
                break
    return out

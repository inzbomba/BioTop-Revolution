"""The order of putting parts together, ready to be shown: one source for the screen, the printable guide and the API.

Steps come only from a plan that was checked for collisions. Without one, `ready` is False and `why` says what is missing;
nobody invents an order from the positions of the parts.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from biotopo.print3d.split_check import _travel, pose


def _two(pl: str, en: str) -> Dict[str, str]:
    return {"pl": pl, "en": en}


def steps_from_parts(manifest: Dict[str, Any], verification: Optional[Dict[str, Any]], text_of: Any) -> List[Dict[str, Any]]:
    """Plan of the older one-style splits (one part after another onto everything before it), when its check found every way in free."""
    if (verification or {}).get("insertion_ok") is not True or (verification or {}).get("pose_overlap_ok") is not True:
        return []
    rows, done = [], []
    for p in sorted(manifest.get("parts") or [], key=lambda q: int(q["assembly_step"])):
        if done:
            lock = p.get("twist_lock")
            row = {"step": len(done), "moving": [int(p["part_id"])], "fixed": list(done), "direction": [float(v) for v in p["insertion_vector"]],
                   "twist": {k: lock[k] for k in ("axis", "axis_point_mm", "angle_deg")} if lock else None, "ok": True, "collision_mm3": 0.0}
            rows.append({**row, "seams": [], "text": text_of(row)})
        done.append(int(p["part_id"]))
    return rows


def show_plan(steps: Sequence[Dict[str, Any]], bounds: Dict[int, Any], names: Optional[Dict[int, str]] = None, locked_in_model: Sequence[Sequence[int]] = ()) -> Dict[str, Any]:
    """{ready, why, steps: [{step, moving, fixed, direction, twist, motion, apart_mm, text}]}; `bounds`: part id -> [[x, y, z], [x, y, z]].

    `apart_mm`: how far the moving group stands before the step, measured along its way in. Enough to leave the box of the rest.
    """
    ids = set(bounds)
    label = lambda group: ", ".join((names or {}).get(i, str(i)) for i in sorted(group))      # noqa: E731
    if len(ids) < 2:
        return {"ready": False, "why": _two("Model jest w jednym kawałku.", "The model is in one piece."), "steps": []}
    if locked_in_model:
        who = "; ".join(label(g) for g in locked_in_model)
        return {"ready": False, "steps": [], "why": _two(f"Części {who} są w modelu zamknięte jedna w drugiej i po wydruku nie da się ich włożyć, więc pełnej kolejności nie ma.",
                                                         f"Parts {who} are closed one inside another in the model and cannot be put in once printed, so there is no complete order.")}
    if not steps:
        return {"ready": False, "why": _two("Nie ma sprawdzonej kolejności składania tych części. Ułóż je najpierw na sucho.", "There is no checked order of assembly for these parts. Try them dry first."), "steps": []}
    stuck = [s for s in steps if s.get("ok") is not True]
    if stuck:
        return {"ready": False, "steps": [], "why": _two(f"Nie ma sprawdzonej kolejności składania: część {label(stuck[0]['moving'])} zahacza przy wsuwaniu.",
                                                         f"There is no checked order of assembly: part {label(stuck[0]['moving'])} catches on the way in.")}
    group = {i: frozenset([i]) for i in ids}
    for s in steps:
        moving, fixed = frozenset(s["moving"]), frozenset(s["fixed"])
        odd = next((side for side in (moving, fixed) if not side or not side <= ids or any(group[i] != side for i in side)), None)
        if odd is not None:                                                # a side that no earlier step has put together
            return {"ready": False, "steps": [], "why": _two(f"Nie ma sprawdzonego sposobu połączenia części {label(odd)}, a są potrzebne w kroku {s['step']}.",
                                                             f"There is no checked way to join parts {label(odd)}, and step {s['step']} needs them.")}
        for i in moving | fixed:                                           # two separate groups become one
            group[i] = moving | fixed
    loose = {g for g in group.values()}
    if len(loose) > 1:
        rest = ids - max(loose, key=len)
        return {"ready": False, "steps": [], "why": _two(f"Nie ma sprawdzonej kolejności dla wszystkich części. Bez drogi zostają: {label(rest)}.",
                                                         f"There is no checked order for all parts. No way in was found for: {label(rest)}.")}
    out = []
    for s in steps:
        d = np.asarray(s["direction"], dtype=np.float64)
        d = d / np.linalg.norm(d)
        boxes = {i: np.asarray(bounds[i], dtype=np.float64).reshape(-1) for i in (*s["moving"], *s["fixed"])}
        every = np.array(list(boxes.values()))
        size = float((every[:, 3:].max(0) - every[:, :3].min(0)).max())
        motion = s.get("motion")
        if motion and motion["kind"] != "straight":                        # first the screw or the arc, then straight out from there
            m = pose(motion, float(motion["travel_mm"]))
            corners = {i: np.array([[b[x], b[y], b[z]] for x in (0, 3) for y in (1, 4) for z in (2, 5)]) @ m[:, :3].T + m[:, 3] for i, b in boxes.items() if i in s["moving"]}
            gone = [np.concatenate([c.min(0), c.max(0)]) for c in corners.values()]
            out_way = -(m[:, :3] @ d) if motion["kind"] == "arc" else np.asarray(motion["axis"], dtype=np.float64)
            way = float(motion["travel_mm"]) + _travel(gone, [boxes[i] for i in s["fixed"]], out_way)
        else:
            way = _travel([boxes[i] for i in s["moving"]], [boxes[i] for i in s["fixed"]], -d)
        out.append({**{k: s.get(k) for k in ("step", "moving", "fixed", "direction", "twist", "motion", "text", "seams", "dowels")}, "apart_mm": round(max(way + 0.08 * size, 0.22 * size), 1)})
    return {"ready": True, "why": _two("", ""), "steps": out}

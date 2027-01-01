"""One fitting step for the first body of a design from an AI: a body that does not hold is made thicker where it is weak, a body
many times too strong is made slimmer.

This module only proposes the change and compares two finished checks. It never judges strength itself: every body goes through the
same check of the finished body, and the change stays only when that check likes it more. Surfaces that people use keep their place:
a level plate is slimmed from below. Nothing gets thinner than the grid can show.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from biotopo.engine.finish import BAR_CELLS, PLATE_CELLS, thickness_of
from biotopo.engine.purpose import effort
from biotopo.models import BionicSpec, OrganicStroke
from biotopo.notices import notice, pl_num

ROUNDS = 2                                                       # a second look after thickening; slimming is done once
# From which factor the first body is slimmed (3 times the needed one as a rule) and what stays (1.5): `purpose.effort`.
SLIM_POWER = 4.0                                                 # the weakest factor falls with about this power of the thickness (measured on a shelf 3.8 and a bracket 2.7), not with the square: joints and openings lose more
LEAST_SLIM, MOST_THICK = 0.65, 1.4
GRID_RESERVE = 1.15
WORTH_IT = 0.9                                                   # a slimmer body that saves less than a tenth is not worth another change
_SIZES_GIVEN = re.compile(r"grub(o[sś][cć]|y|a|e|[aą])|[sś]rednic|przekr[oó]j|thick|diameter|cross.?section", re.I)
_ORDER = {"error": 0, "fail": 1, "incomplete": 2, "pass": 3}


def factor(fc: Dict[str, Any]) -> float:
    """The smallest factor of the check over the needed one (1.0 = just enough); 0 when it is not known."""
    target = float(fc.get("target_safety_factor") or 2.0)
    exact = fc.get("exact") or {}
    layers = fc.get("orthotropic") if fc.get("strength_criterion") == "tsai_wu" else None
    if isinstance(layers, dict):
        vals = [layers.get("sf_tsai_wu_p98"), layers.get("sf_tsai_wu_max_excl")]
    else:
        vals = [exact.get("sf_p98", fc.get("sf_p98")), exact.get("sf_max_excl", fc.get("sf_max_excl"))]
    spot = fc.get("spot") or {}
    vals += [spot.get("factor")] if spot.get("status") in ("weak", "peak") or spot.get("confirmed_h_mm") else []
    known = [float(v) for v in vals if v is not None]
    return min(known) / target if known else 0.0


def status(fc: Dict[str, Any]) -> str:
    return str((fc.get("verdict") or {}).get("status") or "error")


def _rods_and_plates(spec: BionicSpec) -> List[OrganicStroke]:
    return [st for st in spec.strokes if st.kind in ("spine", "plate") and len(st.points) > 1]


def _scaled(st: OrganicStroke, k: float) -> Dict[str, Any]:
    from biotopo.engine.spot_zoom import thickened

    d = thickened(st, 100.0 * (k - 1.0))                                              # a plate changes its thickness only, a rod its whole section
    if st.kind == "plate" and k < 1.0:
        pts, t = np.asarray(st.points, float), thickness_of(st)
        n = np.asarray(st.plane_normal if st.plane_normal is not None else (0.0, 0.0, 1.0), float)
        level = abs(float(n[2])) > 0.9 * float(np.linalg.norm(n)) and float(np.ptp(pts[:, 2])) <= 0.1 * float(np.ptp(pts, axis=0).max())
        if level and t is not None:
            d["points"] = [(float(x), float(y), round(float(z) + 0.5 * (1.0 - k) * t[0], 3)) for x, y, z in pts]
    return d


def step(spec: BionicSpec, fc: Dict[str, Any], voxel_mm: float, words: str = "") -> Optional[Dict[str, Any]]:
    """{'kind': 'thicker' | 'slimmer', 'patch': ...} for the checked body, None when nothing should change.

    `words`: the request of the user; sizes of sections given there are his and stay.
    """
    if not isinstance(fc, dict) or fc.get("error") or _SIZES_GIVEN.search(words or "") or spec.external_body is not None:
        return None
    from biotopo.engine.thin_skin import thin_sheets

    if thin_sheets(spec):                                                             # a building: every roof, wall and bar on its own (as the rounds do)
        from biotopo.engine import thin_rounds

        try:
            change = thin_rounds.plan(spec, fc, slim=effort(spec).slim) if status(fc) != "error" else None
        except thin_rounds.NoLook:
            change = None
        return change and {"kind": "slimmer" if change["lighter"] else "thicker", "patch": change["patch"], "names": [*change["thicker"], *change["slimmer"]]}
    use = effort(spec)
    now, state = factor(fc), status(fc)
    if state in ("fail", "incomplete"):
        ready = (fc.get("spot") or {}).get("fix")
        if isinstance(ready, dict) and ready.get("patch"):
            return {"kind": "thicker", "patch": ready["patch"], "names": [s["name"] for s in ready["patch"].get("upsert_strokes") or []]}
        spot = fc.get("spot") or {}
        weak = next((st for st in _rods_and_plates(spec) if st.name == spot.get("part")), None)
        if spot.get("status") in ("weak", "peak") and weak is not None and 0 < float(spot.get("thicker_pct") or 0) <= 100.0 * (MOST_THICK - 1.0):      # not sure enough for a click, sure enough to try: the check decides
            return {"kind": "thicker", "patch": {"upsert_strokes": [_scaled(weak, 1.0 + float(spot["thicker_pct"]) / 100.0)]}, "names": [weak.name]}
        if state == "fail" and 0.0 < now < 1.0:                                       # weak as a whole: every member carries too much
            k = min(MOST_THICK, math.sqrt(1.0 / now) * 1.05)
            parts = _rods_and_plates(spec)
            return {"kind": "thicker", "patch": {"upsert_strokes": [_scaled(st, k) for st in parts]}, "names": [st.name for st in parts]} if parts else None
        return None
    if state != "pass" or not use.slim or now < use.first_from:
        return None
    k0, rows = max(LEAST_SLIM, (use.first_to / now) ** (1.0 / SLIM_POWER)), []
    for st in _rods_and_plates(spec):
        t = thickness_of(st)
        if t is None:
            continue
        least = GRID_RESERVE * (PLATE_CELLS if st.kind == "plate" else BAR_CELLS) * float(voxel_mm)
        k = max(k0, least / max(t[0], 1e-9))
        if k < 0.95:
            rows.append((st, _scaled(st, k)))
    return {"kind": "slimmer", "patch": {"upsert_strokes": [r[1] for r in rows]}, "names": [r[0].name for r in rows]} if rows else None


def better(kind: str, old: Tuple[Dict[str, Any], float], new: Tuple[Dict[str, Any], float], lost_pieces: bool = False) -> bool:
    """Does the changed body stay? `old`, `new`: (its check, its volume)."""
    a, b = status(old[0]), status(new[0])
    if lost_pieces or b == "error":
        return False
    if kind == "slimmer" and new[0].get("method") == "thin_shell_and_bars" and b != "pass":      # what the check cannot tell of a building is no reason to leave it heavy
        from biotopo.engine import rounds

        return rounds.better(old, new) and new[1] < WORTH_IT * old[1]
    if kind == "slimmer":
        return b == "pass" and new[1] < WORTH_IT * old[1]
    fa, fb = factor(old[0]), factor(new[0])
    return _ORDER[b] > _ORDER.get(a, 0) or (b == a and (fb > 1.05 * fa or fb >= 1.0 > fa))                      # reaching the need counts, however small the step


def said(kind: str, names_: List[str], old: Tuple[Dict[str, Any], float], new: Tuple[Dict[str, Any], float]) -> Dict[str, Any]:
    """The notice that tells what the program changed by itself."""
    pct = round(100.0 * (new[1] / max(old[1], 1e-9) - 1.0))
    a, b = (f"{f * float(c.get('target_safety_factor') or 2.0):.2g}" for f, c in ((factor(old[0]), old[0]), (factor(new[0]), new[0])))
    need = f"{float(new[0].get('target_safety_factor') or 2.0):g}"
    if kind == "slimmer":
        return notice("fitted_to_forces", f"Program sam odchudził bryłę o {-pct}%: była wielokrotnie mocniejsza, niż trzeba. Najsłabsze miejsce ma teraz zapas {pl_num(b)} (było {pl_num(a)}, wymagane {pl_num(need)}).",
                      f"The program slimmed the body by {-pct}%: it was many times stronger than needed. The weakest place now has a factor of {b} (it was {a}, {need} is required).", level="info")
    which = f": {', '.join(names_[:4])}{f' (+{len(names_) - 4})' if len(names_) > 4 else ''}" if names_ else ""
    return notice("fitted_to_forces", f"Program sam pogrubił za słabe części{which}. Najsłabsze miejsce ma teraz zapas {pl_num(b)} (było {pl_num(a)}, wymagane {pl_num(need)}).",
                  f"The program made parts that were too weak thicker{which}. The weakest place now has a factor of {b} (it was {a}, {need} is required).", level="info")

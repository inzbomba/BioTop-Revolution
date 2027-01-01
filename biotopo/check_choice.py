"""Is the finished body checked after it is built? The user decides, never the AI that wrote the project.

`optimizer.final_check` arrives in every project JSON, also in one written by an AI, so its value alone says nothing about
what the user wants. `optimizer.final_check_by_user` marks a choice made by the user (the checkbox on the screen,
`POST /api/final_check/config`); it is saved with the project. Without such a choice a form made or corrected by an AI is
always checked. Each built body is checked once: variants, the genetic search and sketches build theirs without a check.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from biotopo.notices import notice

NOT_CHECKED = "strength_not_checked"


def on_by_default() -> bool:
    """`BIOTOPO_FINAL_CHECK=off` (a slow server, tests): no check that nobody asked for."""
    return os.getenv("BIOTOPO_FINAL_CHECK", "").strip().lower() != "off"


def settle(spec: Any, current: Any, *, by_ai: bool = False, own_choice: bool = False) -> Any:
    """Put the choice of the user into `spec` (changed in place and returned).

    `current`: the project on the screen, which holds the choice made so far. `by_ai`: the form was made or corrected by an AI.
    `own_choice`: a project saved by the user or a preset; a choice marked in it counts more than the one made so far.
    """
    opt, cur = spec.optimizer, current.optimizer
    if by_ai:                                                                      # a foundation is an assumption of the user, for these very feet
        spec.loads.founded = bool(current.loads.founded and _feet(spec) == _feet(current))
    if not (own_choice and opt.final_check_by_user):
        opt.final_check_by_user = cur.final_check_by_user
        if cur.final_check_by_user:
            opt.final_check = cur.final_check
        elif not own_choice:
            wanted = by_ai and on_by_default() and spec.external_body is None      # a body from a file has its own check on import
            opt.final_check = "auto" if wanted or "auto" in (opt.final_check, cur.final_check) else "off"
    if opt.final_check_by_user and opt.final_check == "off":
        opt.sf_source = "coarse"                                                   # 'final_body' would run the check all the same
    return spec


def _feet(spec: Any) -> list:
    return sorted((tuple(round(float(v), 1) for v in z.center), round(float(z.radius), 1)) for z in spec.zones if z.role in ("anchor", "ground_contact"))


def is_checked(solver_meta: Optional[Dict[str, Any]]) -> bool:
    fc = (solver_meta or {}).get("final_check")
    return isinstance(fc, dict) and not fc.get("error") and (fc.get("verdict") or {}).get("status") not in (None, "error")


def told(solver_meta: Dict[str, Any], has_body: bool) -> Dict[str, Any]:
    """`solver_meta` as others see it. The factor of the optimiser is a rough estimate: beside a finished body that nobody
    checked it must not look like a result, so it stands only under `safety_factor_coarse` and "strength met" is unknown."""
    out = dict(solver_meta)
    if not has_body:
        return out
    out["strength_checked"] = is_checked(out)
    if not out["strength_checked"]:
        coarse = out.pop("safety_factor", None)
        if coarse is not None:
            out.setdefault("safety_factor_coarse", coarse)
        out["strength_target_met"] = None
    return out


def not_checked_notice() -> Dict[str, Any]:
    return notice(NOT_CHECKED, "Wytrzymałości nie sprawdzono: nie wiadomo, czy ta bryła wytrzyma. Sprawdź gotową bryłę.",
                  "Strength has not been checked: it is not known whether this body holds. Check the finished body.", call={})

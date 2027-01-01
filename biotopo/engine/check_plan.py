"""How long a check will take and how much memory it needs, told before it starts.

The model is simple (work grows with the number of nodes and load cases). It learns the speed of this computer from the
checks already done in this process, so the first estimate is the least certain one.
"""

from __future__ import annotations

import threading
from typing import Any, Dict, Optional, Tuple

from biotopo.notices import pl_num

_LOCK = threading.Lock()
_SPEED = {"static": 1.0, "buckling": 1.0, "modal": 1.0}       # measured / modelled time on this computer
_SEEN = {"static": 0, "buckling": 0, "modal": 0}

COARSER = 5.6                                                  # the rough grid of buckling has twice the element: this many times fewer unknowns, measured on four bodies

# the same body must not get another verdict because the computer was busy: the demo chair needs 24 s on a free one with 12 cores and 105 s on 2 cores
STEP_LIMIT_S = {"concept": 180.0, "exact": 900.0, "modal": 600.0}


def modelled(step: str, dof: float, cases: int = 1, modes: int = 1) -> float:
    m = dof / 1.0e6
    if step == "static":
        return 1.0 + (9.0 + 9.0 * cases) * m
    if step == "buckling":
        return 0.5 + (9.0 + 3.0 * (modes + 3) * cases) * m
    return 0.5 + (9.0 + 6.0 * (modes + 3)) * m


def buckling_work(rough_dof: float, cases: int, fine_dof: float = 0.0, chosen: int = 0, modes: int = 1) -> float:
    """Every case is solved on the rough grid, and on the finer one only the `chosen` cases."""
    return modelled("buckling", rough_dof, cases, modes) + (modelled("buckling", fine_dof, chosen, modes) if chosen and fine_dof else 0.0)


def learn(step: str, dof: float, seconds: float, cases: int = 1, modes: int = 1, work: Optional[float] = None) -> None:
    """`work`: modelled seconds of what was really done, when it was more than one solve on one grid."""
    if dof < 60_000:                                       # small models say little about big ones
        return
    ratio = min(20.0, max(0.05, seconds / (work or modelled(step, dof, cases, modes))))
    with _LOCK:
        n = _SEEN[step] = _SEEN[step] + 1
        _SPEED[step] = ratio if n == 1 else 0.5 * (_SPEED[step] + ratio)


def seconds_for(step: str, dof: float, cases: int = 1, modes: int = 1) -> float:
    with _LOCK:
        k = _SPEED[step]
    return modelled(step, dof, cases, modes) * k


def _words(t: float) -> Tuple[str, str]:
    lo, hi = 0.6 * t, 1.8 * t
    if hi < 90.0:
        a, b = max(1, round(lo)), max(2, round(hi))
        return f"ok. {a}–{b} s", f"about {a}–{b} s"
    a, b = max(1, round(lo / 60.0)), max(2, round(hi / 60.0))
    return f"ok. {a}–{b} min", f"about {a}–{b} min"


def estimate(elements: int, dof: int, cases: int, *, buckling: Optional[str] = None, buckling_dof: int = 0, modes: int = 1, modal: int = 0) -> Dict[str, Any]:
    """Seconds per step, memory in GB and one sentence for people."""
    steps: Dict[str, float] = {"static": seconds_for("static", dof, cases)}
    if buckling:
        fine = float(buckling_dof or dof)                   # exact: all the cases on the grid of the stresses; concept: only the most dangerous on a finer grid of limited size
        with _LOCK:
            speed = _SPEED["buckling"]
        steps["buckling"] = speed * buckling_work(fine / COARSER, cases, fine, cases if buckling == "exact" else min(cases, 2), modes)
    if modal:
        steps["modal"] = seconds_for("modal", dof, 1, modal)
    total = sum(steps.values())
    m = dof / 1.0e6
    memory = 0.5 + 1.6 * m + max(0.03 * cases * m, (1.5 * (buckling_dof or dof) / 1.0e6) if buckling else 0.0, (0.25 * (modal + 3) * m) if modal else 0.0)
    pl, en = _words(total)
    gb = f"{memory:.1f}"
    with _LOCK:
        first = _SEEN["static"] == 0
    return {
        "elements": int(elements), "free_dofs": int(dof), "cases": int(cases), "seconds": {k: round(v, 1) for k, v in steps.items()}, "total_s": round(total, 1), "memory_gb": round(memory, 2),
        "pl": f"Szacunek: {pl}, pamięć ok. {pl_num(gb)} GB ({elements} elementów, układy obciążenia: {cases}).",
        "en": f"Estimate: {en}, memory about {gb} GB ({elements} elements, load cases: {cases}).",
        "note_pl": "Pierwsze liczenie po starcie programu: szacunek jest zgrubny." if first else "", "note_en": "First check since the program started: a rough estimate." if first else "",
    }


def free_memory_gb() -> float:
    from biotopo.engine.voxel_mg_solver import memory_budget_bytes

    return 2.0 * memory_budget_bytes() / 1e9

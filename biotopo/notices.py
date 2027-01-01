"""Honest notes for the user, an AI agent and the UI: what the program did differently than it was told, or cannot judge.

A notice is {code, level, pl, en}. `level` is 'warning' (the command was not carried out as given, or a number is unsafe)
or 'info' (good to know, may be intended). Notices never change a verdict. They travel under the key `notices` of a
validation, `solver_meta`, `final_check` and the precast split; `/api/state` joins them (`collect_notices`).
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional


def check_call(**options: Any) -> Dict[str, Any]:
    """How a program or an agent runs the check with these options; the sentences for people do not name parameters."""
    return {"rest": "POST /api/final_check", "mcp": "biotopo_final_check", "options": options}


def notice(code: str, pl: str, en: str, level: str = "warning", call: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """`call`: options of the check that settles it (see `check_call`)."""
    return {"code": code, "level": level, "pl": pl, "en": en, **({} if call is None else {"call": check_call(**call)})}


def names(items: Iterable[Any], limit: int = 5) -> str:
    """'a, b, c (+4)' for long lists."""
    vals = [str(v) for v in items]
    return ", ".join(vals[:limit]) + (f" (+{len(vals) - limit})" if len(vals) > limit else "")


def pl_num(text: str) -> str:
    """Decimal comma for a number already formatted with a dot."""
    return text.replace(".", ",")


def below(value: float, limit: float, digits: int = 2) -> str:
    """A number that is too small, written so that it also reads as too small: 1.494 against 1.5 is "1.49", not "1.5"."""
    for n in range(digits, 9):
        text = f"{value:.{n}g}"
        if not value < limit or float(text) < limit:
            return text
    return f"{value:.9g}"


def voxel_limit_notice(asked_mm: float, used_mm: float) -> Dict[str, str]:
    a, u = f"{asked_mm:.2f}", f"{used_mm:.2f}"
    return notice(
        "voxel_size_raised",
        f"Zadane oczko siatki {pl_num(a)} mm zwiększono do {pl_num(u)} mm, bo siatka przekroczyłaby limit liczby oczek. "
        f"Szczegóły cieńsze niż ok. {pl_num(f'{2 * used_mm:.1f}')} mm mogą zniknąć.",
        f"The requested voxel size {a} mm was raised to {u} mm, because the grid would exceed the voxel limit. "
        f"Details thinner than about {2 * used_mm:.1f} mm may disappear.")


def attach(report: Dict[str, Any], items: Iterable[Optional[Dict[str, str]]]) -> None:
    """Add notices to a report; warnings also go to the older `warnings` list of Polish sentences."""
    new = [n for n in items if n]
    if not new:
        return
    report["notices"] = list(report.get("notices") or []) + new
    old = list(report.get("warnings") or [])
    report["warnings"] = old + [n["pl"] for n in new if n["level"] == "warning" and n["pl"] not in old]


# forecast by the validator, then measured on the body: only the later one is shown
_MEASURED_LATER = {"voxel_size_raised"}


def collect_notices(*reports: Any) -> List[Dict[str, str]]:
    """Notices of several reports, without repeats, warnings first."""
    by_key: Dict[str, Dict[str, str]] = {}
    for rep in reports:
        seen = _MEASURED_LATER & {str(n["code"]) for n in (rep.get("notices") or ())} if isinstance(rep, dict) else set()
        by_key = {k: v for k, v in by_key.items() if v["code"] not in seen}
        for n in (rep.get("notices") or ()) if isinstance(rep, dict) else ():
            by_key[f"{n['code']}|{n['pl']}"] = n
    return sorted(by_key.values(), key=lambda n: n["level"] != "warning")

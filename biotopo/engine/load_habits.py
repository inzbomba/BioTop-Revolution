"""Things a check of strength leaves out without a word: a load on one half only, a push from the side, and a load that stays for months.

Both come from finished projects. A full load presses an arch, a shell or a roof on trunks along its form; the same load on one
half bends it, and that case usually governs. A plastic that carries a weight for months keeps deforming and may break at a stress it
holds for a minute. A thing that carries only weight has never been pushed: whether it falls over, slides or bends at its foot is
then unknown. The program says so in a notice; the verdict and the form stay as they are until the user decides.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from biotopo.notices import below, check_call, notice, pl_num

SPREAD = 0.4                     # the loaded area covers at least this share of the length of the body
PLASTIC = ("FDM", "FDM-LFAM", "SLS", "SLA")
LONG_SHARE = 0.4                 # of the short-time strength of a plastic: a rule of thumb, no data of a given filament
SIDE_SHARE = 0.1                 # of the weight a thing carries, as a push from the side: a rule of thumb, no standard; the force sketch uses the same
WHOLE = 0.95                     # a load counts as computed when some case has at least this part of it at once
G = 9.81
FOR_THE_USER = ("half_load_not_checked", "side_push_not_checked", "load_not_computed", "listed_force_not_computed", "listed_force_smaller", "own_weight_not_computed")      # a choice about the check, not a flaw of the form: the critic of the AI loop does not get it
_PARTIAL = ("half_x-", "half_x+", "half_y-", "side_y+", "point")


def direction(v: Sequence[float]) -> str:
    size = float(np.linalg.norm(v))
    return "down" if v[2] <= -0.7 * size else "up" if v[2] >= 0.7 * size else "side"


def acts_in(case: Dict[str, Any], names: Iterable[str]) -> Dict[str, float]:
    """Which loads of the project a load case has: 1 as they are given, -1 the opposite way. The check adds up the forces by this very table,
    so a load it does not name was not computed. A single point force and a temperature come without the loads."""
    kind = str(case.get("kind") or case.get("pattern") or "full").lower()
    if kind == "thermal" or kind.startswith("point"):
        return {}
    out = {n: 1.0 for n in (case.get("zones") or names)}
    if case.get("reverse"):
        out[case["reverse"]] = -1.0
    return out


def _as_given(case: Dict[str, Any]) -> float:
    return float(1.0 if case.get("factor") is None else case["factor"])


def left_out(rows: Sequence[Dict[str, Any]], cases: Sequence[Dict[str, Any]], share: Any) -> List[Dict[str, Any]]:
    """The loads that no case has whole and in their own direction, as copies of their `rows` with `share` (the largest part that acts at once)
    and `case` (which case has it). `share(case, name)`: part of the load on the side where a half case acts, 0-1."""
    out = []
    names = [r["name"] for r in rows]
    for r in rows:
        best, where = 0.0, None
        for i, c in enumerate(cases):
            part = float(share(c, r["name"])) if acts_in(c, names).get(r["name"], 0.0) * _as_given(c) > 0.0 else 0.0
            if part > best:
                best, where = part, i
        if best < WHOLE:
            out.append({**r, "share": round(best, 3), "case": where})
    return out


def _unique(cases: Iterable[Dict[str, Any]], kept: int) -> List[Dict[str, Any]]:
    """The first `kept` cases stay as they are; a later one that says the same as an earlier one goes, names stay different."""
    usual = {"factor": 1.0, "wind_factor": 1.0, "radius_mm": 0.0}
    same = lambda a: {k: (sorted(v) if k == "zones" else v) for k, v in a.items() if k != "name" and v not in (None, [], "") and usual.get(k) != v}  # noqa: E731
    out: List[Dict[str, Any]] = []
    for i, c in enumerate(cases):
        if i >= kept and any(same(c) == same(o) for o in out):
            continue
        taken, name, k = {o.get("name") for o in out}, c.get("name") or c.get("pattern") or "full", 2
        while i >= kept and name in taken:
            name, k = f"{c.get('name') or 'full'} {k}", k + 1
        out.append({**c, "name": name} if i >= kept else dict(c))
    return out


def joined(given: Sequence[Dict[str, Any]], missing: Sequence[Dict[str, Any]], weights: Dict[str, float]) -> List[Dict[str, Any]]:
    """The load cases of the project, none changed, and those that compute what was left out. `weights`: downward force of every load by its name.

    What lies there all the time (books, snow, paving) joins every case that names its loads. A weight that acts instead of the others, or a
    single force of a project whose forces act one by one, gets a case of its own; beside a lying load also one together with it. A force from
    the side acts alone and with the weights, a force upwards alone, because a weight would hide it."""
    cases = [dict(c) for c in given]
    names = list(weights)
    label = lambda r: str((r.get("label") or {}).get("pl") or r["name"])  # noqa: E731
    acting = [set(n for n, s in acts_in(c, names).items() if s * _as_given(c) > 0.0) for c in cases]
    together = set().union(*[a for a, c in zip(acting, cases) if a and not c.get("zones")]) if cases else set()
    absent = [r for r in missing if r["share"] == 0.0]
    lying = [r["name"] for r in absent if r["kind"] == "lying"]
    more: List[Dict[str, Any]] = []
    if lying:
        said = " + ".join(label(r) for r in absent if r["kind"] == "lying")
        more = [{**c, "name": f"{c.get('name') or c.get('pattern') or 'full'} + {said}", "zones": [*c["zones"], *lying]} for c, a in zip(cases, acting) if c.get("zones") and a and not c.get("reverse")]
        more = more or [{"name": said, "pattern": "full", "zones": sorted(together | set(lying), key=(names + lying).index)}]
    for r in missing:
        if r["share"] > 0.0 and r.get("case") is not None and r["case"] < len(cases):            # only one half at a time: the whole load too
            whole = {k: v for k, v in cases[r["case"]].items() if k not in ("split_mm", "name", "pattern")}
            more.append({**whole, "name": "full", "pattern": "full"})
    sets = [set(c["zones"]) for c in cases + more if c.get("zones") and _as_given(c) > 0.0] + ([together] if together else [])
    resting = {n for r in missing for n in r.get("resting") or []} | set(lying)
    for r in absent:
        own = {"name": label(r), "pattern": "full", "zones": [r["name"]]}
        if r["kind"] in ("alone", "instead", "up", "side"):
            more.append(own)
        if r["kind"] == "alone" and resting:
            more.append({**own, "name": f"{label(r)} + full", "zones": [r["name"], *sorted(resting - {r["name"]})]})
        if r["kind"] == "side" and sets:
            heavy = max(sets, key=lambda z: sum(weights.get(n, 0.0) for n in z))
            more.append({**own, "name": f"{label(r)} + full", "zones": [r["name"], *sorted(heavy - {r["name"]})]})
        if r["kind"] == "wind":
            more += [{"name": f"wind{tag}", "pattern": f"wind{tag}"} for tag in "+-"]
        if r["kind"] == "permanent":                                               # every case had its own weight and what is fixed to the thing switched off
            first = next((c for c, a in zip(cases, acting) if a), {"pattern": "full"})
            more.append({**{k: v for k, v in first.items() if k != "self_weight"}, "name": f"{first.get('name') or 'full'} + {label(r)}"})
    return _unique([*cases, *more], len(cases))


def amount(r: Dict[str, Any]) -> Tuple[str, str]:
    """How large a load is, in the unit people know: weights in kg, other forces in N; `size` when the row says it itself."""
    if r.get("size"):
        return r["size"]["pl"], r["size"]["en"]
    n = float(r["newtons"])
    v, u = (n / G, "kg") if r["kind"] not in ("side", "up", "wind") else (n, "N")
    v, u = (v / 1000.0, "t") if u == "kg" and v >= 10000.0 else (v / 1000.0, "kN") if u == "N" and v >= 10000.0 else (v, u)
    t = f"{float(f'{v:.3g}'):g}"
    return f"{pl_num(t)} {u}", f"{t} {u}"


def left_out_words(rows: Sequence[Dict[str, Any]], limit: int = 4) -> Tuple[str, str]:
    """„książki” (42 kg), „śnieg” (połowa z 900 kg)"""
    out = []
    for i, lang in enumerate(("pl", "en")):
        said = []
        for r in rows[:limit]:
            size = amount(r)[i]
            part = f"{100.0 * r['share']:.0f}%"
            some = "" if r["share"] == 0.0 else (f", naraz najwyżej {part}", f", at most {part} at once")[i]
            nm = (r.get("label") or {}).get(lang) or r["name"]
            said.append(f"{('„', '“')[i]}{nm}” ({size}{some})")
        out.append(", ".join(said) + (f" (+{len(rows) - limit})" if len(rows) > limit else ""))
    return out[0], out[1]


def left_out_notice(rows: Sequence[Dict[str, Any]], given: Sequence[Dict[str, Any]], weights: Dict[str, float], in_project: bool = True) -> Optional[Dict[str, Any]]:
    """`in_project`: the cases are those of the project; cases asked for in one check only are not written into it."""
    if not rows:
        return None
    pl, en = left_out_words(rows)
    out = notice(
        "load_not_computed",
        f"Tego obciążenia nie ma w całości w żadnym policzonym przypadku: {pl}. Werdykt go nie obejmuje. "
        "Program może dopisać przypadki: to, co leży stale, razem z dotychczasowymi, a ciężar, który działa zamiast innych, osobno. Dotychczasowe zostają.",
        f"No computed load case has this load whole: {en}. The verdict does not cover it. "
        "The program can add cases: what lies there all the time together with the present ones, a weight that acts instead of others on its own. The present ones stay.")
    if not in_project:
        return {**out, "call": check_call()}
    return {**out, "fix": {"pl": "Policz też pominięte obciążenie", "en": "Check the left-out load too", "patch": {"loads": {"load_cases": joined(given, rows, weights)}}}}


_CASE_WORDS = {"full": ("całe obciążenie", "whole load"), "half_x-": ("połowa od strony −X", "half on the −X side"), "half_x+": ("połowa od strony +X", "half on the +X side"),
               "half_y-": ("połowa od strony −Y", "half on the −Y side"), "side_y+": ("połowa od strony +Y", "half on the +Y side")}


def cases_left_out(project: Sequence[Dict[str, Any]], computed: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Load cases of the project that a check with its own list did not compute (both lists already parsed). The name does not matter, the load does."""
    same = lambda c: {k: (sorted(v) if k == "zones" else v) for k, v in c.items() if k != "name"}  # noqa: E731
    done = [same(c) for c in computed]
    return [{"name": c["name"], "pattern": c["pattern"]} for c in project if same(c) not in done]


def case_words(rows: Sequence[Dict[str, Any]], limit: int = 4) -> Tuple[str, str]:
    out = []
    for i in (0, 1):
        said = [_CASE_WORDS[r["pattern"]][i] if r["name"] == r["pattern"] and r["pattern"] in _CASE_WORDS else str(r["name"]) for r in rows[:limit]]
        out.append(", ".join(said) + (f" (+{len(rows) - limit})" if len(rows) > limit else ""))
    return out[0], out[1]


def cases_left_out_notice(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    pl, en = case_words(rows)
    return notice("cases_not_computed",
                  f"To sprawdzenie policzyło tylko wybrane układy obciążenia. Pominięte układy z projektu: {pl}. Sprawdź bryłę jeszcze raz bez własnej listy układów.",
                  f"This check computed only the chosen load cases. Left out, though the project has them: {en}. Check the body again without a list of cases.", call={})


def opposed(by_name: Dict[str, np.ndarray], zones: Sequence[str], cases: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Pairs of forces of zones that act against each other in every computed case, so neither is ever seen without the other.

    `same_place`: they push the same nodes and really cancel, no stress is left. Elsewhere (a clamp, a pulled strip) the body between them does
    work, so that is only worth a word."""
    names = [n for n in dict.fromkeys(zones) if n in by_name]
    ways = [acts_in(c, names) if _as_given(c) != 0.0 else {} for c in cases] or [{n: 1.0 for n in names}]        # with `reverse`, as the check adds them up
    acting = [set(w) & set(names) for w in ways]
    out: List[Dict[str, Any]] = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            both = [w[a] * w[b] for w in ways if a in w and b in w]
            turned = -1.0 if both and all(v < 0.0 for v in both) else 1.0
            va, vb = by_name[a], turned * by_name[b]
            fa, fb = va.reshape(-1, 3).sum(0), vb.reshape(-1, 3).sum(0)
            small = min(float(np.linalg.norm(fa)), float(np.linalg.norm(fb)))
            if small < 0.1 * max(float(np.linalg.norm(fa)), float(np.linalg.norm(fb))) or float(fa @ fb) > -0.7 * float(np.linalg.norm(fa)) * float(np.linalg.norm(fb)):
                continue
            if any(a in s and b not in s for s in acting) and any(b in s and a not in s for s in acting):
                continue
            alone = min(float(np.abs(va).sum()), float(np.abs(vb).sum()))
            lost = 0.5 * float((np.abs(va) + np.abs(vb) - np.abs(va + vb)).sum()) / max(alone, 1e-300)       # part of the smaller force that is gone
            out.append({"zones": [a, b], "same_place": bool(lost > 0.25)})
    seen = {n for r in out for n in r["zones"]}
    for w, s in zip(ways, acting):                                                              # three and more may cancel though no two of them do
        s = [n for n in names if n in s]
        if len(s) < 3 or seen & set(s) or any(0 < len(o & set(s)) < len(s) for o in acting):
            continue
        v = [w[n] * by_name[n].reshape(-1, 3) for n in s]
        most = max(float(np.linalg.norm(q.sum(0))) for q in v)
        size = sum(float(np.linalg.norm(q, axis=1).sum()) for q in v)
        if most > 0.0 and float(np.linalg.norm(sum(v).sum(0))) < 0.3 * most:
            out.append({"zones": s, "same_place": bool(float(np.linalg.norm(sum(v), axis=1).sum()) < 0.5 * size)})
            seen |= set(s)
    return out


def opposed_words(rows: Sequence[Dict[str, Any]], limit: int = 3) -> Tuple[str, str]:
    more = f" (+{len(rows) - limit})" if len(rows) > limit else ""
    pl = [", ".join(f"„{n}”" for n in r["zones"][:-1]) + f" i „{r['zones'][-1]}”" for r in rows[:limit]]
    en = [", ".join(f"“{n}”" for n in r["zones"][:-1]) + f" and “{r['zones'][-1]}”" for r in rows[:limit]]
    return ", ".join(pl) + more, ", ".join(en) + more


def opposed_notice(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    pl, en = opposed_words(rows)
    return {**notice(
        "forces_opposed",
        f"Siły {pl} działają przeciw sobie, a policzono je tylko naraz. Jeśli w życiu działają na zmianę, każda z osobna może obciążyć bryłę dużo mocniej. Policz je osobno.",
        f"The forces {en} act against each other and were computed only at once. If in real life they act in turn, each alone can load the body much more. Compute them separately."),
        "fix": {"pl": "Licz siły osobno", "en": "Compute the forces separately", "patch": {"loads": {"load_combination": "separate"}}}}


def partial_cases(points: np.ndarray, size: Sequence[float], cases: Sequence[Dict[str, Any]], separate: bool) -> List[Dict[str, Any]]:
    """Load cases that are missing: the load on either half. `points`: where a spread load acts (N, 3). Empty when nothing is missing."""
    if separate or len(points) < 4 or any(c.get("kind") in _PARTIAL or c.get("zones") for c in cases):
        return []                                                        # loads that act one by one, or somebody thought of it
    lo, hi = points[:, :2].min(0), points[:, :2].max(0)
    ext = hi - lo
    wide = [k for k in (0, 1) if ext[k] >= SPREAD * float(size[k]) and ext[k] >= 0.5 * float(ext.max()) and ext[k] > 0.0]
    names = (("half_x-", "half_x+"), ("half_y-", "side_y+"))
    return [{"name": p, "pattern": p, "split_mm": round(float(0.5 * (lo[k] + hi[k])), 3)} for k in wide for p in names[k]]


def half_load_notice(missing: List[Dict[str, Any]], given: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """`given`: load cases of the project; the correction keeps them."""
    if not missing:
        return None
    keep = list(given) or [{"name": "full", "pattern": "full"}]
    return {**notice(
        "half_load_not_checked",
        "Policzono tylko obciążenie na całej powierzchni naraz. To samo obciążenie na jednej połowie bywa gorsze, np. śnieg z jednej strony dachu, ludzie po jednej stronie kładki albo książki na jednym końcu półki. Werdykt tego nie obejmuje.",
        "Only a load on the whole surface at once was computed. The same load on one half can be worse, for example snow on one side of a roof, people on one side of a footbridge or books at one end of a shelf. The verdict does not cover it."),
        "fix": {"pl": "Policz też połowę obciążenia", "en": "Check half of the load too", "patch": {"loads": {"load_cases": keep + missing}}}}


def upright(forces: Iterable[Sequence[float]]) -> bool:
    """Every one of these forces is in practice vertical; without any force there is nothing to say."""
    rows = [np.asarray(f, float) for f in forces]
    rows = [f for f in rows if np.linalg.norm(f) > 0.0]
    return bool(rows) and all(float(np.hypot(f[0], f[1])) <= 0.05 * abs(float(f[2])) for f in rows)


def push_matters(at: np.ndarray, supports: Sequence[np.ndarray], share: float = 1.0) -> bool:
    """Has a push a lever arm? `at`: where the loads act (N, 3), `supports`: points of every support. A thing held over a wide
    face close to its load (a coaster, a shelf glued along the wall) hardly feels it; legs, posts and single screws do.
    `share`: how long the arm must be, as a part of the size of the support; less when the supports are only roughly known."""
    if len(at) == 0:
        return False
    middle, boxes = 0.5 * (at.min(0) + at.max(0)), [(p.min(0), p.max(0)) for p in supports if len(p)]
    arms = [(float(np.linalg.norm(np.maximum(np.maximum(a - middle, middle - b), 0.0))), float((b - a).max())) for a, b in boxes]
    return bool(arms) and all(arm > share * size for arm, size in arms)


def push_size(weight_n: float) -> float:
    """The push the program proposes for a carried weight."""
    return float(f"{SIDE_SHARE * weight_n:.2g}")


def with_push(given: Sequence[Dict[str, Any]], push_n: float, weights: Dict[str, float], separate: bool = False) -> List[Dict[str, Any]]:
    """The load cases of the project and a push from each side. `weights`: downward force of every load by its name.

    The push comes together with the loads that already act together; of loads that never act together, with the heaviest set."""
    keep = [dict(c) for c in given] or ([{"name": n, "pattern": "full", "zones": [n]} for n in weights] if separate and len(weights) > 1 else [{"name": "full", "pattern": "full"}])
    sets = [list(c.get("zones") or []) for c in keep]
    heavy = [sum(weights.get(n, 0.0) for n in z) for z in sets]
    zones = [] if [] in sets else min((z for z, w in zip(sets, heavy) if w >= 0.9 * max(heavy)), key=len)          # the weight alone, when a case has it without another force from the side
    return keep + [{"name": f"push_{way}", "pattern": f"push_{way}", "push_n": push_n, **({"zones": zones} if zones else {})} for way in ("x+", "x-", "y+", "y-")]


def push_notice(push_n: float, given: Sequence[Dict[str, Any]], weights: Dict[str, float], separate: bool = False) -> Dict[str, Any]:
    """`fix.ask`: the number that the user may change before the click (`value` of POST /api/notices/fix)."""
    return {**notice(
        "side_push_not_checked",
        "Policzono tylko siły w dół. Nie wiadomo, co się stanie, gdy ktoś rzecz potrąci albo się o nią oprze: czy się nie przewróci, nie przesunie i nie zegnie przy podporach. Werdykt tego nie obejmuje. "
        "Program proponuje pchnięcie równe 10% ciężaru, który rzecz niesie. To przybliżenie, nie norma, więc możesz wpisać własną wartość.",
        "Only forces pointing down were computed. What happens when somebody bumps into the thing or leans on it is unknown: it may fall over, slide or bend at its supports. The verdict does not cover it. "
        "The program proposes a push of 10% of the weight the thing carries. This is a rule of thumb, not a standard, so you may enter your own value."),
        "fix": {"pl": "Policz też pchnięcie z boku", "en": "Check a push from the side too", "ask": {"key": "push_n", "value": push_n, "unit": "N", "pl": "Siła pchnięcia", "en": "Force of the push"},
                "patch": {"loads": {"load_cases": with_push(given, push_n, weights, separate)}}}}


def answered(fix: Dict[str, Any], value: Optional[float]) -> Dict[str, Any]:
    """The patch of a correction with the number the user entered instead of the proposed one."""
    if value is None or "ask" not in fix:
        return fix["patch"]
    if not (np.isfinite(value) and 0.0 < value <= 1.0e8):
        raise ValueError("Podaj siłę większą od zera. / Give a force greater than zero.")
    cases = [{**c, "push_n": float(value)} if str(c.get("pattern", "")).startswith("push_") else c for c in fix["patch"]["loads"]["load_cases"]]
    return {**fix["patch"], "loads": {**fix["patch"]["loads"], "load_cases": cases}}


def long_load(material: Any, factor: float, target: float, down_share: float, ratio: Optional[float], limit: float, e_short: float, e_long: Optional[float]) -> Optional[Dict[str, Any]]:
    """What changes when the load stays, or None when the result has room for it or the load is no weight.

    `down_share`: part of all the forces that press down, like a weight. `ratio`: span / deflection of the short-time check.
    """
    if down_share < 0.5 or factor < target:
        return None
    if str(getattr(material, "process", "")) in PLASTIC:
        left = LONG_SHARE * factor
        return {"kind": "strength", "factor": left} if left < target else None
    if e_long and ratio is not None and ratio >= limit > ratio * e_long / e_short:
        return {"kind": "deflection", "times": e_short / e_long, "ratio": ratio * e_long / e_short, "limit": limit}
    return None


def long_load_notice(found: Optional[Dict[str, Any]], factor: float, target: float) -> Optional[Dict[str, Any]]:
    if not found:
        return None
    if found["kind"] == "strength":
        a, b, c = f"{factor:.2g}", below(found["factor"], target), f"{target:g}"
        return notice(
            "load_stays_for_months",
            f"Wynik dotyczy obciążenia na krótko. Jeśli ciężar ma wisieć albo stać miesiącami, plastik powoli płynie: licz ok. 40% wytrzymałości, czyli zapas ok. {pl_num(b)} zamiast {pl_num(a)} (cel {pl_num(c)}). "
            "To przybliżona reguła, bez danych Twojego filamentu. Pogrub najbardziej obciążone miejsca i trzymaj rzecz z dala od ciepła.",
            f"The result is for a short load. If the weight is to hang or stand there for months, plastic slowly creeps: count on about 40% of the strength, a safety factor of about {b} instead of {a} (target {c}). "
            "This is a rule of thumb without data of your filament. Thicken the most loaded places and keep the thing away from heat.", level="info")
    t, r, lim = f"{found['times']:.2g}", f"L/{int(found['ratio'])}", f"L/{found['limit']:.0f}"
    return notice(
        "load_stays_for_months",
        f"Ugięcie podano dla obciążenia na krótko. Pod stałym ciężarem ten materiał ugina się z czasem ok. {pl_num(t)} raza bardziej: do ok. {r}, a zwykle dopuszcza się {lim}. Jeśli obciążenie zostaje na lata, usztywnij rzecz albo zmniejsz rozpiętość.",
        f"The deflection is for a short load. Under a permanent weight this material deflects about {t} times more in the long run: to about {r}, while {lim} is the usual limit. If the load stays for years, make the thing stiffer or the span shorter.", level="info")

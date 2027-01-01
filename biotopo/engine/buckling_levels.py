"""Buckling of the finished body at two levels; the third level, a sketch, is only Euler's formula for single bars.

  sketch   `euler_bar` (also in `force_sketch`): one straight compressed bar. Says nothing about shells or whole frames.
  concept  the body on a coarse grid, the worst load cases on a second, finer one; answers with a range. Has a time limit.
  exact    the body on the grid of the stress check, every load case, on request only.

A coarse grid makes thin members too stiff, so its multiplier is too high. Two grids show by how much; the lower end of the
range comes from extrapolating them. Linear buckling knows no imperfections: a thin shell may buckle far below the result.
"""

from __future__ import annotations

import math
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from biotopo.engine.bounded_eigen import BucklingModel, extrapolate
from biotopo.engine.cancel import ComputationCancelled, report_progress
from biotopo.engine.check_plan import STEP_LIMIT_S, buckling_work, learn, seconds_for
from biotopo.notices import pl_num

CONCEPT_MAX_DOF = 210_000
SPREAD = 0.20                 # what is left of the uncertainty after extrapolation, from columns with known answers
ONE_GRID = 5.0                # one grid alone overstates the multiplier by at most 1 + ONE_GRID / n^2, n = its elements across the wall
                              # (columns and plates, straight, turned and shifted, n = 0.35-3: 1.0-4.9)
LEVEL_NAMES = {"sketch": ("poziom szkicu, wzór Eulera dla pojedynczych prętów", "sketch level, Euler's formula for single bars"),
               "concept": ("poziom koncepcji, zgrubnie, na rzadkiej siatce", "concept level, rough, on a coarse grid"),
               "exact": ("poziom dokładny, na siatce naprężeń", "exact level, on the grid of the stress check")}


def euler_bar(force_n: float, length_mm: float, e_mpa: float, i_mm4: float, k: float = 1.0) -> float:
    """Load multiplier at which one straight compressed bar buckles; `k` = effective length factor."""
    if force_n <= 0.0:
        return math.inf
    return math.pi ** 2 * e_mpa * i_mm4 / (k * length_mm) ** 2 / force_n


def at_least(rough: float, across: Optional[float]) -> float:
    """What a multiplier found on one coarse grid proves: the real one is not smaller than this; 0 when the thickness is not known.

    `across` holds for all but the thinnest tenth of the material, so a part half as thick is assumed to be the one that buckles.
    """
    return 0.0 if not across else rough / (1.0 + ONE_GRID / (0.5 * across) ** 2)


def slender_compression(fem: Any, stress: np.ndarray, target: float) -> Optional[Dict[str, Any]]:
    """The slender compressed part closest to buckling by a hand formula, when it may buckle below `target` times the load; else None.

    Used only when buckling was not computed. Thin places are what a ball of the given diameter does not reach. Stresses are
    averaged over the thickness first, so that bending (one side in compression) does not count as compression. Every
    connected thin compressed region is taken as a strip as thick as its thickness class allows at least, as long as the
    region, free at one end: pi^2 E t^2 / (12 (2 L)^2). On the safe side for parts held at both ends.
    """
    from scipy.ndimage import label, uniform_filter

    from biotopo.engine.distance import distance

    lo = fem.el.min(0)
    ijk = fem.el - lo + 1
    shape = tuple(ijk.max(0) + 2)
    at = tuple(ijk.T)
    solid = np.zeros(shape, bool)
    solid[at] = True
    fill = np.zeros(shape, np.float32)
    fill[at] = fem.frac
    depth = distance(solid)
    worst: Optional[Dict[str, Any]] = None
    before = 0.0
    seen = np.zeros(fem.nel, bool)
    for d in (1.0, 2.0, 3.0, 4.0, 6.0, 10.0):                                    # thickness classes in elements
        core = depth >= 0.5 * d + 0.25
        reached = distance(~core)[at] <= 0.75 * d + 0.5 if core.any() else np.zeros(fem.nel, bool)
        thin = ~reached & ~seen
        t, before = max(before, 0.5), d
        if thin.sum() < 8:
            continue
        seen |= thin
        size = 2 * int(math.ceil(d)) + 1                                          # from the outer element through the whole thickness
        weight = np.maximum(uniform_filter(fill, size, mode="constant")[at], 1e-9)
        mean = np.empty((int(thin.sum()), 6))
        for c in range(6):
            g = np.zeros(shape, np.float32)
            g[at] = stress[:, c] * fem.frac
            mean[:, c] = (uniform_filter(g, size, mode="constant")[at] / weight)[thin]
        m = np.empty((len(mean), 3, 3))
        for k, (a, b) in enumerate(((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (0, 2))):
            m[:, a, b] = m[:, b, a] = mean[:, k]
        press = -np.linalg.eigvalsh(m)[:, 0]
        ids = np.flatnonzero(thin)
        top = float(press.max(initial=0.0))
        if top <= 0.0:
            continue
        for level in (0.1, 0.5):                                                # the whole pressed region, and its hard-pressed part
            hard = press > level * top
            g = np.zeros(shape, bool)
            g[tuple(ijk[ids[hard]].T)] = True
            lab, n = label(g, structure=np.ones((3, 3, 3)))
            own = lab[tuple(ijk[ids[hard]].T)]
            p, pts = press[hard], fem.exyz[ids[hard]]
            for i in np.flatnonzero(np.bincount(own, minlength=n + 1) >= 8):
                if i == 0:
                    continue
                q = pts[own == i]
                length = float(np.linalg.norm(np.ptp(q, axis=0))) * fem.scale
                e = float(np.median(fem.E_elem[ids[hard]][own == i]))
                sigma = float(np.percentile(p[own == i], 90))
                if length < 5.0 * t * fem.h:                                      # stocky: the material gives way first
                    continue
                k = math.pi ** 2 * e * (t * fem.h) ** 2 / (12.0 * (2.0 * length) ** 2) / max(sigma, 1e-300)
                if worst is None or k < worst["factor"]:
                    worst = {"factor": float(f"{k:.3g}"), "at_mm": [round(float(v), 1) for v in q.mean(0)], "length_mm": round(length, 1), "thickness_mm": round(d * fem.h, 2), "compression_mpa": float(f"{sigma:.3g}")}
    return worst if worst is not None and worst["factor"] < target else None


def not_computed(level: str, target: Tuple[float, str], pl: str, en: str, modes: int = 1) -> Dict[str, Any]:
    """An honest answer without a number."""
    return {"level": level, "level_pl": LEVEL_NAMES[level][0], "level_en": LEVEL_NAMES[level][1], "status": "not_computed", "ok": None, "target": float(target[0]), "target_source": str(target[1]),
            "modes_requested": int(modes), "lambda_crit": None, "lambdas": [], "cases": [], "cases_analysed": 0, "reason_pl": pl, "reason_en": en, "warning": pl}


def _verdict(low: Optional[float], high: Optional[float], target: float) -> Optional[bool]:
    if high is not None and high < target:
        return False
    if low is not None and low >= target:
        return True
    return None


def analyse(fem: Any, fixed_dofs: np.ndarray, names: List[str], us: List[np.ndarray], stress_of: Callable[[int], np.ndarray], modes: int, target: Tuple[float, str],
            level: str = "concept", limit_s: Optional[float] = None, elements_per_wall: Optional[float] = None) -> Dict[str, Any]:
    from biotopo.engine.orthotropic_mechanics import has_compression

    t0 = time.perf_counter()
    limit = float(STEP_LIMIT_S[level] if limit_s is None else limit_s)
    deadline = t0 + limit
    goal = float(target[0])
    late_pl = f"minął limit {limit:.0f} s"
    late_en = f"the limit of {limit:.0f} s has passed"
    rows: List[Dict[str, Any]] = [{"name": n, "status": "waiting", "ok": None, "lambda_crit": None, "lambdas": []} for n in names]
    stopped: Optional[Tuple[str, str]] = None
    model: Optional[BucklingModel] = None
    ratio = 1.0                                                  # multiplier on the finer grid / on the rough one, for the case computed on both
    low_ratio = 1.0
    try:
        report_progress("Wyboczenie: przygotowuję siatkę…", "Buckling: preparing the grid…")
        model = BucklingModel(fem, fixed_dofs, max_dof=CONCEPT_MAX_DOF if level == "concept" else 10 ** 12)
        fine, rough = model.fine, model.rough
        live = []
        for i, row in enumerate(rows):
            if has_compression(stress_of(i)):
                live.append(i)
            else:
                row.update(status="no_compression", ok=True, basis="no_compression", reason="brak ściskania — wyboczenie niemożliwe (dowiedzione)")

        def run(i: int, factor: int, part: str) -> Dict[str, Any]:
            said = [0.0]

            def tell(it: int, mu: np.ndarray, eta: np.ndarray) -> None:
                now = time.perf_counter()
                if now - said[0] > 3.0:
                    said[0] = now
                    only = names[i] == "all"                                       # one case: its name is a word of the program, not of the user
                    report_progress(f"Wyboczenie ({part[0]}): " + ("" if only else f"układ „{names[i]}”, ") + f"krok {it}…", f"Buckling ({part[1]}): " + ("" if only else f"case “{names[i]}”, ") + f"step {it}…")

            return model.solve(factor, stress_of(i), us[i], modes, deadline=deadline, tell=tell)

        for n, i in enumerate(live):                             # every case on the rough grid
            if time.perf_counter() > deadline:
                stopped = (late_pl, late_en)
                break
            r = run(i, rough, (f"rzadka siatka, {n + 1} z {len(live)}", f"coarse grid, {n + 1} of {len(live)}"))
            rows[i].update(rough=r["lambda_crit"], **{k: r[k] for k in ("status", "lambda_crit", "lambdas", "max_rel_residual", "iterations")}, h_mm=round(r["h_mm"], 3))
            if r.get("out_of_time"):
                stopped = (late_pl, late_en)
                break
        order = sorted((i for i in live if rows[i].get("rough") is not None and rows[i]["status"] == "converged"), key=lambda i: rows[i]["rough"])
        worst = order[0] if order else None
        # every case whose coarse answer does not already prove enough, the most dangerous first, as long as the time allows
        across_rough = None if not elements_per_wall else float(elements_per_wall) / rough
        chosen = order + [i for i in live if i not in order] if level == "exact" else [i for i in order if i == worst or at_least(rows[i]["rough"], across_rough) < goal]
        for n, i in enumerate(chosen if stopped is None else []):
            if time.perf_counter() > deadline:
                stopped = (late_pl, late_en)
                break
            if level == "concept" and time.perf_counter() + 0.7 * seconds_for("buckling", 3 * len(fem.nxyz) if fine == 1 else CONCEPT_MAX_DOF, 1, modes) > deadline:
                stopped = (f"na dokładniejszą siatkę zabrakło czasu (limit {limit:.0f} s)", f"no time was left for a finer grid (limit {limit:.0f} s)")
                break
            r = run(i, fine, (f"gęstsza siatka, {n + 1} z {len(chosen)}", f"finer grid, {n + 1} of {len(chosen)}"))
            if r.get("out_of_time") or r["status"] != "converged" or r["lambda_crit"] is None:
                if r["lambda_crit"] is not None and r["lambda_crit"] < goal:          # already an upper bound: enough to say it fails
                    rows[i].update(lambda_crit=r["lambda_crit"], lambdas=r["lambdas"], fine=r["lambda_crit"], status="partial")
                stopped = (late_pl, late_en) if r.get("out_of_time") else ("solver nie zbiegł", "the solver did not converge")
                break
            rows[i].update(fine=r["lambda_crit"], **{k: r[k] for k in ("status", "lambda_crit", "lambdas", "max_rel_residual", "iterations")}, h_mm=round(r["h_mm"], 3))
            if i == worst:
                ratio = r["lambda_crit"] / rows[i]["rough"] if rows[i].get("rough") else 1.0
                low_ratio = extrapolate(r["lambda_crit"], rows[i]["rough"], fine, rough) / rows[i]["rough"] if rows[i].get("rough") else 1.0
    except ComputationCancelled:
        stopped = ("liczenie przerwano", "it was cancelled")
    except MemoryError:
        stopped = ("zabrakło pamięci; podaj większe h_mm", "there was not enough memory; use a larger h_mm")
    except (RuntimeError, ValueError, np.linalg.LinAlgError) as exc:
        stopped = (f"solver zgłosił błąd: {exc}", f"the solver failed: {exc}")

    wall = None if not elements_per_wall or model is None else float(elements_per_wall) / model.fine
    spread = SPREAD if wall is None or wall >= 2.5 else (0.35 if wall >= 1.2 else 0.5)
    have_fine = any("fine" in r for r in rows)
    across_rough = None if wall is None else float(elements_per_wall) / model.rough
    for r in rows:
        if r["status"] in ("waiting", "no_compression") or r["lambda_crit"] is None:
            if r["status"] not in ("no_compression",):
                r.update(status="not_computed", reason=f"nie policzono, bo {stopped[0]}" if stopped else "solver nie znalazł mnożnika", ok=None)
            continue
        if r["status"] == "partial":
            r.update(range=[None, r["lambda_crit"]], ok=False if r["lambda_crit"] < goal else None, basis="upper_bound", reason="przerwane przed końcem: prawdziwy mnożnik jest nie większy niż podany")
            continue
        if "fine" in r:
            low = extrapolate(r["fine"], r["rough"], model.fine, model.rough) if r.get("rough") else 0.6 * r["fine"]
            low, high = min(low, r["fine"]) * (1.0 - spread), max(low, r["fine"])
            if wall is not None:                                   # below two elements the error no longer falls with the square of the grid (low was up to 1.9 x too high)
                low = max(low if wall >= 1.75 else 0.0, at_least(r["fine"], wall))
        elif have_fine:                                            # corrected by the ratio found for the worst case
            r["lambda_crit"] = r["rough"] * min(ratio, 1.0)
            low, high = r["rough"] * min(low_ratio, ratio, 1.0) * (1.0 - 1.25 * spread), r["rough"] * max(ratio, 1.0)
            r["scaled"] = True
        else:
            low, high = r["rough"], r["rough"]
        low = max(low, 0.0)
        if "fine" in r:
            sure = low
        else:                                                      # a rule of three between cases is a good guess, not a proof
            sure = at_least(r["rough"], across_rough)
            low = min(low, sure) if not have_fine else low
        r.update(range=[low, high], ok=_verdict(sure, high, goal), basis="two_grids" if "fine" in r else "rough_grid")
        r["reason"] = {True: "cały przedział powyżej wymaganego mnożnika", False: "cały przedział poniżej wymaganego mnożnika", None: "wymagany mnożnik leży wewnątrz przedziału"}[r["ok"]]
        if level == "exact" and "fine" not in r:
            r.update(ok=None, reason=f"na siatce naprężeń nie policzono, bo {stopped[0] if stopped else 'solver nie zbiegł'}")
    known = [r for r in rows if r["lambda_crit"] is not None]
    if not known and any(r["status"] == "not_computed" for r in rows):
        why = stopped or ("solver nie dał wyniku", "the solver gave no result")
        out = not_computed(level, target, f"Wyboczenia nie policzono, bo {why[0]}.", f"Buckling was not computed, because {why[1]}.", modes)
        out.update(time_s=round(time.perf_counter() - t0, 2), time_limit_s=limit)
        return out
    oks = [r["ok"] for r in rows]
    ok = False if any(o is False for o in oks) else (None if any(o is None for o in oks) else True)
    g = min(known, key=lambda r: r["lambda_crit"]) if known else rows[0]
    lows, highs = [r["range"][0] for r in known if r.get("range")], [r["range"][1] for r in known if r.get("range")]
    rng = [None if None in lows or len(known) < sum(r["status"] != "no_compression" for r in rows) else min(lows), min(highs)] if highs else None
    round_ = lambda v: None if v is None else float(f"{float(v):.4g}")  # noqa: E731
    grids = [] if model is None else [{"h_mm": round(fem.h * f, 3), "free_dofs": int(len(model.grid(f).mg.free))} for f in sorted(model._grids)]
    took = time.perf_counter() - t0
    if model is not None and stopped is None and known:
        size = {k: 3 * len(g.node_ijk) for k, g in model._grids.items()}
        finest = size.get(model.fine, 0) if model.fine != model.rough else 0
        learn("buckling", max(size.values()), took, work=buckling_work(size.get(model.rough, 0), len(live), finest, len(chosen), modes))      # the rough grid costs, too: counted as one solve it made the exact one look 4-8 times longer
    if known:
        num = f"{g['lambda_crit']:.3g}" if g["lambda_crit"] < 1000 else "ponad 1000"
        span_pl = "" if not rng or rng[0] is None else f" (przedział {pl_num(f'{rng[0]:.3g}')}–{pl_num(f'{rng[1]:.3g}')})"
        near_pl, near_en = ("najwyżej przy", "at most at") if g["status"] == "partial" else ("przy ok.", "at about")      # stopped on the way: the true one is not larger
        text_pl = f"Wyboczenie, {LEVEL_NAMES[level][0]}: {near_pl} {pl_num(num)}-krotnym obciążeniu{span_pl}, układ „{g['name']}”."
        text_en = f"Buckling, {LEVEL_NAMES[level][1]}: {near_en} {num.replace('ponad', 'over')} times the load{span_pl.replace('przedział', 'range').replace(',', '.')}, case “{g['name']}”."
    else:
        text_pl, text_en = "Bryła nie jest nigdzie ściskana, więc się nie wyboczy.", "Nothing is in compression, so the body cannot buckle."
    if stopped:
        text_pl += f" Nie wszystko policzono, bo {stopped[0]}."
        text_en += f" Not everything was computed, because {stopped[1]}."
    rep: Dict[str, Any] = {
        "level": level, "level_pl": LEVEL_NAMES[level][0], "level_en": LEVEL_NAMES[level][1], "modes_requested": int(modes),
        "status": {True: "ok", False: "fails", None: "inconclusive"}[ok], "ok": ok, "target": goal, "target_source": str(target[1]),
        "case": g["name"], "lambda_crit": round_(g["lambda_crit"]), "range": None if not rng else [round_(v) for v in rng], "lambdas": [round_(v) for v in g["lambdas"]],
        "method": "lobpcg_mg", "free_dofs": grids[0]["free_dofs"] if grids else 0, "grids": grids, "uncertainty_pct": round(100.0 * spread), "cases_analysed": len(known),
        "max_rel_residual": None if any(r.get("max_rel_residual") is None for r in known) or not known else float(f"{max(r['max_rel_residual'] for r in known):.2e}"),
        "cases": [{**{k: r[k] for k in ("name", "status", "ok", "basis", "reason") if k in r}, "lambda_crit": round_(r["lambda_crit"]), **({"range": [round_(v) for v in r["range"]]} if r.get("range") else {}),
                   **({"h_mm": r["h_mm"]} if r.get("h_mm") else {}), **({"scaled": True} if r.get("scaled") else {})} for r in rows],
        "time_s": round(took, 2), "time_limit_s": limit, "pl": text_pl, "en": text_en,
        "note": "λ = mnożnik całego stanu naprężeń przypadku; wyboczenie liniowe, bez imperfekcji: cienka powłoka może wyboczyć się przy obciążeniu kilka razy mniejszym.",
    }
    left_out = sorted({n for q in (model._grids.values() if model is not None else ()) for n in q.notes})
    if left_out:
        rep["not_modelled"] = left_out
    if stopped:
        rep.update(reason_pl=f"Nie policzono wszystkiego, bo {stopped[0]}.", reason_en=f"Not everything was computed, because {stopped[1]}.", complete=False)
    if ok is None:
        rep["warning"] = next(str(r.get("reason") or "") for r in rows if r["ok"] is None)
        # nothing speaks against the body, there is only no proof: whether that matters depends on slender compressed parts
        rep["unproven"] = all(r["ok"] is not None or r["status"] == "not_computed" or (r.get("basis") == "rough_grid" and r["lambda_crit"] >= goal) for r in rows)
    return rep

"""BioTop-Bench: tabela porównawcza modeli (Markdown + JSON), deterministyczna, stabilnie posortowana i ODPORNA na śmieci.

Wejście `results`: {nazwa_modelu: wyniki}, gdzie wyniki to `SuiteResult`, słownik {task_id: BenchmarkScore | dict}
(dict = `BenchmarkScore.to_dict()`) albo lista takich elementów. Walidacja jest ścisła i rzuca `ValueError` z nazwą
modelu i zadania: `score` to skończona liczba 0..100 (nie bool), `passed` to dokładnie bool, `pass_at_k`/`pass_at_1`
w 0..1, `attempts` ≥ 1, `k` ≤ `attempts`; zaliczenie musi zgadzać się z wynikiem (zaliczone ⇒ score ≥ 85, niezaliczone ⇒
score ≤ 84), a `pass_at_1 > 0` wymaga zaliczenia best-of-n.

Metryki (mianownik ZAWSZE = wszystkie 25 zadań; brak zgłoszenia = 0):
  pass@1               średnia po zadaniach z c/n (odsetek zaliczonych prób) — GŁÓWNE kryterium rankingu („single-attempt”)
  wynik prób           średni wynik prób (brakujące próby = 0)
  best-of-n            liczba zadań zaliczonych w którejkolwiek próbie i średni wynik najlepszej próby
  pass@k               średnia estymatora pass@k (k wspólne dla wszystkich zadań)
  sf_p98, sf_max_excl  obie metryki wytrzymałości, per zadanie (nie wchodzą do rankingu)
  strength_failure     "global" (SF_p98 < próg) albo "local_hotspot" (tylko SF_max_excl < 1); puste gdy brak tej porażki
Ranking: pass@1 ↓, wynik prób ↓, wynik best-of-n ↓, nazwa ↑. Remis (identyczne pass@1 i wynik prób) = to samo miejsce.
Modele porównuje się uczciwie tylko przy tym samym budżecie prób n i tym samym k: różnice są raportowane w
`warnings` / `comparable=false`.

UWAGA: tabela ufa danym wejściowym (to nie podpisany protokół) — publikując ranking, wyniki trzeba liczyć po stronie
ewaluatora, a nie przyjmować od zgłaszającego.
"""

from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from biotopo.benchmarks.signing import verify_score_record
from biotopo.benchmarks.tasks_catalog import CATEGORIES, CATEGORY_TITLES, TASKS, BenchmarkTask

LEADERBOARD_SCHEMA = "biotop-bench-leaderboard/3"
PASS_MIN_SCORE = 85.0
FAIL_MAX_SCORE = 84.0
_VALID_IDS = {t.id for t in TASKS}


def _num(x: Any) -> Optional[float]:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    f = float(x)
    return f if math.isfinite(f) else None


def _fail(model: str, tid: str, msg: str) -> ValueError:
    return ValueError(f"leaderboard: model {model!r}, zadanie {tid!r}: {msg}")


def _extract_provenance(
    model: str,
    tid: str,
    d: Mapping[str, Any],
    *,
    expected_catalog_sha256: Optional[str] = None,
) -> Tuple[str, str, str, str]:
    ver = d.get("verification")
    if not isinstance(ver, Mapping):
        raise _fail(model, tid, "brak lub nieprawidłowy blok 'verification' z metadanymi pochodzenia")
    ev = ver.get("engine_version")
    ch = ver.get("catalog_sha256")
    if not isinstance(ev, str) or not ev.strip() or ev != ev.strip():
        raise _fail(model, tid, "brak lub nieprawidłowe pole verification.engine_version")
    if not isinstance(ch, str) or not ch.strip() or ch != ch.strip():
        raise _fail(model, tid, "brak lub nieprawidłowe pole verification.catalog_sha256")
    if expected_catalog_sha256 is not None:
        if not isinstance(expected_catalog_sha256, str) or not expected_catalog_sha256.strip():
            raise _fail(model, tid, "nieprawidłowe expected_catalog_sha256")
        exp_ch = expected_catalog_sha256.strip()
        if ch != exp_ch:
            raise _fail(model, tid, f"niezgodny skrót katalogu zadań: {ch!r} != {exp_ch!r}")
    eng_used = str(d.get("engine_used") or "").strip()
    fc_solver = str(d.get("final_check_solver_used") or "").strip()
    return (ev, ch, eng_used, fc_solver)


def _validate_entry(
    model: str,
    key: str,
    raw: Any,
    *,
    require_signature: bool = False,
    hmac_secret: Optional[str] = None,
    require_same_provenance: bool = False,
    expected_catalog_sha256: Optional[str] = None,
    provenance_seen: Optional[Set[Tuple[str, str, str, str]]] = None,
) -> Dict[str, Any]:
    """Ścisła walidacja jednego wyniku zadania; zwraca znormalizowany słownik."""
    d = raw.to_dict() if hasattr(raw, "to_dict") else raw
    if not isinstance(d, Mapping):
        raise _fail(model, key, f"oczekiwano BenchmarkScore lub słownika, otrzymano {type(raw).__name__}")
    tid = d.get("task_id", key)
    if not isinstance(tid, str) or tid.strip().upper() not in _VALID_IDS:
        raise _fail(model, str(key), f"nieznane task_id {tid!r}")
    tid = tid.strip().upper()
    if key and str(key).strip().upper() != tid:
        raise _fail(model, str(key), f"klucz nie zgadza się z task_id {tid!r}")
    if require_signature:
        try:
            ver = verify_score_record(
                d,
                secret=hmac_secret,
                expected_catalog_sha256=expected_catalog_sha256,
            )
        except ValueError as exc:
            raise _fail(model, tid, str(exc)) from exc
        except TypeError as exc:
            raise _fail(model, tid, f"nieprawidłowe dane podpisu: {exc}") from exc
        if provenance_seen is not None:
            provenance_seen.add((
                ver["engine_version"],
                ver["catalog_sha256"],
                str(d.get("engine_used") or "").strip(),
                str(d.get("final_check_solver_used") or "").strip(),
            ))
    elif require_same_provenance:
        prov = _extract_provenance(model, tid, d, expected_catalog_sha256=expected_catalog_sha256)
        if provenance_seen is not None:
            provenance_seen.add(prov)
    score = _num(d.get("score"))
    if score is None or not (0.0 <= score <= 100.0):
        raise _fail(model, tid, f"score musi być skończoną liczbą 0..100 (jest {d.get('score')!r})")
    passed = d.get("passed")
    if not isinstance(passed, bool):
        raise _fail(model, tid, f"passed musi być bool (jest {passed!r})")
    if passed and score < PASS_MIN_SCORE:
        raise _fail(model, tid, f"zaliczone zadanie musi mieć score ≥ {PASS_MIN_SCORE:g} (jest {score:g})")
    if not passed and score > FAIL_MAX_SCORE:
        raise _fail(model, tid, f"niezaliczone zadanie nie może mieć score > {FAIL_MAX_SCORE:g} (jest {score:g})")
    attempts = d.get("attempts", 1)
    if isinstance(attempts, bool) or not isinstance(attempts, int) or not (1 <= attempts <= 100):
        raise _fail(model, tid, f"attempts musi być liczbą całkowitą 1..100 (jest {attempts!r})")
    k = d.get("k", 1)
    if isinstance(k, bool) or not isinstance(k, int) or not (1 <= k <= attempts):
        raise _fail(model, tid, f"k musi być liczbą całkowitą 1..attempts (jest {k!r})")
    p1 = d.get("pass_at_1")
    p1 = (1.0 if passed else 0.0) if p1 is None and attempts == 1 else p1
    if p1 is None:
        p1 = 1.0 / attempts if passed else 0.0
    p1 = _num(p1)
    if p1 is None or not (0.0 <= p1 <= 1.0):
        raise _fail(model, tid, f"pass_at_1 musi być liczbą 0..1 (jest {d.get('pass_at_1')!r})")
    if p1 > 0.0 and not passed:
        raise _fail(model, tid, "pass_at_1 > 0, ale zadanie niezaliczone")
    if passed and p1 <= 0.0:
        raise _fail(model, tid, "zadanie zaliczone, ale pass_at_1 = 0")
    pk = d.get("pass_at_k")
    pk = p1 if pk is None and k == 1 else pk
    if pk is None:
        pk = 1.0 if passed else 0.0
    pk = _num(pk)
    if pk is None or not (0.0 <= pk <= 1.0):
        raise _fail(model, tid, f"pass_at_k musi być liczbą 0..1 (jest {d.get('pass_at_k')!r})")
    mas = d.get("mean_attempt_score")
    mas = score if mas is None and attempts == 1 else mas
    if mas is None:
        raise _fail(model, tid, "brak mean_attempt_score przy wielu próbach")
    mas = _num(mas)
    if mas is None or not (0.0 <= mas <= 100.0):
        raise _fail(model, tid, f"mean_attempt_score musi być liczbą 0..100 (jest {d.get('mean_attempt_score')!r})")
    if mas > score + 1e-6:
        raise _fail(model, tid, "mean_attempt_score nie może przekraczać najlepszego wyniku")
    sf_p98 = _opt_sf(model, tid, d, "sf_p98")
    sf_max = _opt_sf(model, tid, d, "sf_max_excl")
    strength = d.get("strength_failure", None)
    if strength not in (None, "global", "local_hotspot"):
        raise _fail(model, tid, f"strength_failure musi być null, 'global' albo 'local_hotspot' (jest {strength!r})")
    if passed and strength:
        raise _fail(model, tid, "zaliczone zadanie nie może mieć strength_failure")
    limitation = d.get("known_engine_limitation", False)
    if not isinstance(limitation, bool):
        raise _fail(model, tid, f"known_engine_limitation musi być bool (jest {limitation!r})")
    return {"task_id": tid, "score": score, "passed": passed, "attempts": attempts, "k": k,
            "pass_at_1": p1, "pass_at_k": pk, "mean_attempt_score": mas,
            "sf_p98": sf_p98, "sf_max_excl": sf_max, "strength_failure": strength,
            "known_engine_limitation": limitation}


def _opt_sf(model: str, tid: str, d: Mapping[str, Any], key: str) -> Optional[float]:
    if key not in d or d.get(key) is None:
        return None
    v = _num(d.get(key))
    if v is None or v < 0.0:
        raise _fail(model, tid, f"{key} musi być skończoną liczbą ≥ 0 albo null (jest {d.get(key)!r})")
    return v


def _normalize_scores(
    model: str,
    raw: Any,
    *,
    require_signature: bool = False,
    hmac_secret: Optional[str] = None,
    require_same_provenance: bool = False,
    expected_catalog_sha256: Optional[str] = None,
    provenance_seen: Optional[Set[Tuple[str, str, str, str]]] = None,
) -> Dict[str, Dict[str, Any]]:
    """Ujednolica wyniki jednego modelu do {task_id: znormalizowany dict}; błędne dane = ValueError."""
    if hasattr(raw, "results") and isinstance(getattr(raw, "results"), Mapping):  # SuiteResult
        raw = raw.results
    items: List[Tuple[str, Any]]
    if isinstance(raw, Mapping):
        items = [(str(k), v) for k, v in raw.items()]
    elif isinstance(raw, (list, tuple)):
        items = [("", v) for v in raw]
    else:
        raise ValueError(f"leaderboard: model {model!r}: wyniki muszą być słownikiem, listą albo SuiteResult")
    out: Dict[str, Dict[str, Any]] = {}
    for key, it in items:
        entry = _validate_entry(
            model,
            key,
            it,
            require_signature=require_signature,
            hmac_secret=hmac_secret,
            require_same_provenance=require_same_provenance,
            expected_catalog_sha256=expected_catalog_sha256,
            provenance_seen=provenance_seen,
        )
        if entry["task_id"] in out:
            raise _fail(model, entry["task_id"], "zduplikowany wynik zadania")
        out[entry["task_id"]] = entry
    return out


def _model_row(
    name: str,
    raw: Any,
    tasks: Sequence[BenchmarkTask],
    *,
    require_signature: bool = False,
    hmac_secret: Optional[str] = None,
    require_same_provenance: bool = False,
    expected_catalog_sha256: Optional[str] = None,
    provenance_seen: Optional[Set[Tuple[str, str, str, str]]] = None,
) -> Dict[str, Any]:
    scores = _normalize_scores(
        name,
        raw,
        require_signature=require_signature,
        hmac_secret=hmac_secret,
        require_same_provenance=require_same_provenance,
        expected_catalog_sha256=expected_catalog_sha256,
        provenance_seen=provenance_seen,
    )
    n_all = len(tasks)
    sums = {"pass_at_1": 0.0, "mean_attempt_score": 0.0, "best_score": 0.0, "pass_at_k": 0.0}
    passed = 0
    cats = {c: {"pass_at_1": 0.0, "mean_attempt_score": 0.0, "best_score": 0.0, "passed": 0, "n": 0} for c in CATEGORIES}
    per_task: Dict[str, Dict[str, Any]] = {}
    attempts_set, k_set = set(), set()
    for t in tasks:
        d = scores.get(t.id)
        e = d or {"score": 0.0, "passed": False, "pass_at_1": 0.0, "pass_at_k": 0.0, "mean_attempt_score": 0.0,
                  "sf_p98": None, "sf_max_excl": None, "strength_failure": None, "known_engine_limitation": False}
        sums["pass_at_1"] += e["pass_at_1"]
        sums["mean_attempt_score"] += e["mean_attempt_score"]
        sums["best_score"] += e["score"]
        sums["pass_at_k"] += e["pass_at_k"]
        passed += 1 if e["passed"] else 0
        c = cats[t.category]
        c["pass_at_1"] += e["pass_at_1"]
        c["mean_attempt_score"] += e["mean_attempt_score"]
        c["best_score"] += e["score"]
        c["passed"] += 1 if e["passed"] else 0
        c["n"] += 1
        if d:
            attempts_set.add(d["attempts"])
            k_set.add(d["k"])
        per_task[t.id] = {
            "score": round(e["score"], 2), "passed": e["passed"], "pass_at_1": round(e["pass_at_1"], 4),
            "mean_attempt_score": round(e["mean_attempt_score"], 2),
            "sf_p98": None if e.get("sf_p98") is None else round(float(e["sf_p98"]), 4),
            "sf_max_excl": None if e.get("sf_max_excl") is None else round(float(e["sf_max_excl"]), 4),
            "strength_failure": e.get("strength_failure"),
            "known_engine_limitation": bool(e.get("known_engine_limitation", False)),
        }
    return {
        "model": name,
        "pass_at_1": round(sums["pass_at_1"] / n_all, 4),
        "mean_attempt_score": round(sums["mean_attempt_score"] / n_all, 3),
        "best_of_n_passed": passed,
        "best_of_n_score": round(sums["best_score"] / n_all, 3),
        "mean_pass_at_k": round(sums["pass_at_k"] / n_all, 4),
        "n_tasks": n_all,
        "coverage": sum(1 for t in tasks if t.id in scores),
        "attempts": sorted(attempts_set),
        "k": sorted(k_set),
        "by_category": {
            cat: {"pass_at_1": round(v["pass_at_1"] / max(v["n"], 1), 4),
                  "mean_attempt_score": round(v["mean_attempt_score"] / max(v["n"], 1), 3),
                  "best_of_n_score": round(v["best_score"] / max(v["n"], 1), 3),
                  "best_of_n_passed": v["passed"], "n": v["n"]}
            for cat, v in cats.items()
        },
        "per_task": per_task,
    }


def _sort_key(row: Mapping[str, Any]) -> Tuple[Any, ...]:
    return (-row["pass_at_1"], -row["mean_attempt_score"], -row["best_of_n_score"], row["model"])


def _provenance_summary(require_signature: bool, provenance_seen: Set[Tuple[str, str, str, str]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "signature_verified": bool(require_signature),
        "engine_versions": sorted({ev for ev, _, _, _ in provenance_seen}),
        "catalog_sha256s": sorted({ch for _, ch, _, _ in provenance_seen}),
    }
    engines = sorted({eu for _, _, eu, _ in provenance_seen if eu})
    solvers = sorted({fs for _, _, _, fs in provenance_seen if fs})
    if engines:
        out["engines_used"] = engines
    if solvers:
        out["final_check_solvers_used"] = solvers
    return out


def build_leaderboard(
    results: Mapping[str, Any],
    *,
    require_signature: bool = False,
    hmac_secret: Optional[str] = None,
    require_same_provenance: bool = False,
    expected_catalog_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Struktura JSON-owa tabeli wyników (deterministyczna kolejność; błędne dane = `ValueError`)."""
    tasks = list(TASKS)
    if isinstance(results, Mapping):
        pairs: List[Tuple[Any, Any]] = list(results.items())
    elif isinstance(results, (list, tuple)):
        pairs = []
        for r in results:
            if not isinstance(r, Mapping) or "model" not in r or "results" not in r:
                raise ValueError("leaderboard: element listy musi mieć klucze 'model' i 'results'")
            pairs.append((r["model"], r["results"]))
    else:
        raise ValueError("leaderboard: results musi być słownikiem {model: wyniki} albo listą")
    names: List[str] = []
    for name, _raw in pairs:
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"leaderboard: nazwa modelu musi być niepustym tekstem (jest {name!r})")
        if name in names:
            raise ValueError(f"leaderboard: zduplikowany model {name!r}")
        names.append(name)
    provenance_seen: Set[Tuple[str, str, str, str]] = set()
    rows = [
        _model_row(
            name,
            raw,
            tasks,
            require_signature=require_signature,
            hmac_secret=hmac_secret,
            require_same_provenance=require_same_provenance,
            expected_catalog_sha256=expected_catalog_sha256,
            provenance_seen=provenance_seen,
        )
        for name, raw in pairs
    ]
    if require_same_provenance and len(provenance_seen) > 1:
        raise ValueError(
            f"leaderboard: mieszane wersje silnika lub katalogu zadań (provenance): {sorted(provenance_seen)}"
        )
    rows.sort(key=_sort_key)
    prev: Optional[Tuple[float, float]] = None
    rank = 0
    for i, row in enumerate(rows, start=1):
        key = (row["pass_at_1"], row["mean_attempt_score"])
        if key != prev:
            rank, prev = i, key
        row["rank"] = rank
    budgets = {tuple(r["attempts"]) for r in rows if r["attempts"]}
    ks = {tuple(r["k"]) for r in rows if r["k"]}
    warnings: List[str] = []
    if len(budgets) > 1 or any(len(b) > 1 for b in budgets):
        warnings.append("różny budżet prób n między modelami/zadaniami — wyniki best-of-n i pass@k nie są porównywalne")
    if len(ks) > 1 or any(len(k) > 1 for k in ks):
        warnings.append("różne k w pass@k między modelami/zadaniami — kolumna pass@k nie jest porównywalna")
    if require_signature and not require_same_provenance and len(provenance_seen) > 1:
        warnings.append("różne wersje silnika lub katalogu zadań (provenance) między wynikami — wyniki nie są porównywalne")
    out: Dict[str, Any] = {
        "schema": LEADERBOARD_SCHEMA,
        "ranking": "pass_at_1, mean_attempt_score, best_of_n_score, model",
        "n_tasks": len(tasks),
        "categories": list(CATEGORIES),
        "comparable": not warnings,
        "warnings": warnings,
        "rows": rows,
    }
    if require_signature or require_same_provenance:
        out["provenance"] = _provenance_summary(require_signature, provenance_seen)
    return out


def build_leaderboard_json(
    results: Mapping[str, Any],
    indent: int = 2,
    *,
    require_signature: bool = False,
    hmac_secret: Optional[str] = None,
    require_same_provenance: bool = False,
    expected_catalog_sha256: Optional[str] = None,
) -> str:
    """Tabela jako JSON (klucze w stałej kolejności; ten sam wynik → ten sam tekst)."""
    return json.dumps(
        build_leaderboard(
            results,
            require_signature=require_signature,
            hmac_secret=hmac_secret,
            require_same_provenance=require_same_provenance,
            expected_catalog_sha256=expected_catalog_sha256,
        ),
        ensure_ascii=False,
        indent=indent,
        sort_keys=False,
    )


def build_leaderboard_markdown(
    results: Mapping[str, Any],
    *,
    lang: str = "pl",
    per_task: bool = False,
    require_signature: bool = False,
    hmac_secret: Optional[str] = None,
    require_same_provenance: bool = False,
    expected_catalog_sha256: Optional[str] = None,
) -> str:
    """Tabela Markdown: miejsce, model, pass@1, wynik prób, best-of-n, pass@k i pass@1 per kategoria."""
    lb = build_leaderboard(
        results,
        require_signature=require_signature,
        hmac_secret=hmac_secret,
        require_same_provenance=require_same_provenance,
        expected_catalog_sha256=expected_catalog_sha256,
    )
    pl = lang == "pl"
    cat_names = [CATEGORY_TITLES[c]["pl" if pl else "en"] for c in CATEGORIES]
    head = ["#", "Model", "pass@1", "Wynik prób" if pl else "Attempt score", "best-of-n", "pass@k", *cat_names]
    lines = [
        f"# BioTop-Bench — {'ranking (kryterium: pass@1)' if pl else 'leaderboard (ranked by pass@1)'}",
        "",
        "| " + " | ".join(head) + " |",
        "|" + "|".join(["---:", ":---", "---:", "---:", "---:", "---:"] + ["---:"] * len(CATEGORIES)) + "|",
    ]
    for r in lb["rows"]:
        cells = [
            str(r["rank"]), r["model"].replace("|", "\\|"), f"{r['pass_at_1']:.2f}", f"{r['mean_attempt_score']:.1f}",
            f"{r['best_of_n_passed']}/{r['n_tasks']} ({r['best_of_n_score']:.1f})", f"{r['mean_pass_at_k']:.2f}",
            *[f"{r['by_category'][c]['pass_at_1']:.2f}" for c in CATEGORIES],
        ]
        lines.append("| " + " | ".join(cells) + " |")
    if per_task and lb["rows"]:
        lines += ["", f"## {'Wyniki per zadanie (wynik prób)' if pl else 'Per-task results (attempt score)'}", ""]
        models = [r["model"] for r in lb["rows"]]
        lines.append("| " + " | ".join(["ID", *[m.replace("|", "\\|") for m in models]]) + " |")
        lines.append("|" + "|".join([":---"] + ["---:"] * len(models)) + "|")
        for t in TASKS:
            cells = []
            for r in lb["rows"]:
                pt = r["per_task"][t.id]
                cell = f"{pt['mean_attempt_score']:.1f}{' ✓' if pt['passed'] else ''}"
                if pt.get("sf_p98") is not None or pt.get("sf_max_excl") is not None:
                    a = "—" if pt.get("sf_p98") is None else f"{pt['sf_p98']:.2f}"
                    b = "—" if pt.get("sf_max_excl") is None else f"{pt['sf_max_excl']:.2f}"
                    cell += f" SF {a}/{b}"
                    if pt.get("strength_failure"):
                        cell += f" {pt['strength_failure']}"
                lines_cell = cell
                cells.append(lines_cell)
            lines.append("| " + " | ".join([t.id, *cells]) + " |")
    for w in lb["warnings"]:
        lines += ["", f"> ⚠ {w}"]
    lines += [
        "",
        ("pass@1 = średnia po wszystkich 25 zadaniach z odsetka zaliczonych prób (brak zgłoszenia = 0); ranking po pass@1, "
         "potem wynik prób. best-of-n = zadania zaliczone w którejkolwiek próbie (nie porównywać przy różnym budżecie prób). "
         "Per zadanie: SF_p98 / SF_max_excl; porażka global (SF_p98 poniżej progu) albo local_hotspot (tylko SF_max_excl < 1). "
         "Wagi punktacji i bramki: `biotopo/benchmarks/evaluator.py`.")
        if pl else
        ("pass@1 = mean over all 25 tasks of the fraction of passing attempts (missing submission = 0); ranked by pass@1, "
         "then attempt score. best-of-n = tasks passed in any attempt (do not compare across different attempt budgets). "
         "Per task: SF_p98 / SF_max_excl; failure global (SF_p98 below the threshold) or local_hotspot (only SF_max_excl < 1). "
         "Scoring weights and gates: `biotopo/benchmarks/evaluator.py`."),
    ]
    return "\n".join(lines) + "\n"


# ====================================================================================== wynik po K ziarnach ukrytego splitu
def _spread(values: Sequence[float]) -> Dict[str, float]:
    import numpy as np

    v = np.asarray(values, float)
    return {
        "mean": round(float(v.mean()), 4), "min": round(float(v.min()), 4), "max": round(float(v.max()), 4),
        "p10": round(float(np.percentile(v, 10)), 4), "p90": round(float(np.percentile(v, 90)), 4),
    }


def build_seed_leaderboard(
    results: Mapping[str, Mapping[Any, Any]],
    *,
    require_signature: bool = False,
    hmac_secret: Optional[str] = None,
    require_same_provenance: bool = False,
    expected_catalog_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Ranking po K ziarnach splitu ``test``: {model: {etykieta_ziarna: wyniki}} → pass@1 ze średnią, min–max i p10/p90.

    Etykiety ziaren to dowolne identyfikatory (nie trafiają do wyniku — tylko liczba ziaren K). Każdy zestaw wyników
    przechodzi tę samą ścisłą walidację co `build_leaderboard` (mianownik 25 zadań, brak zgłoszenia = 0). Ranking:
    średnie pass@1 ↓, średni wynik prób ↓, nazwa ↑. Różne K między modelami = ostrzeżenie `comparable=false`.
    """
    if not isinstance(results, Mapping) or not results:
        raise ValueError("leaderboard: results musi być niepustym słownikiem {model: {ziarno: wyniki}}")
    provenance_seen: Set[Tuple[str, str, str, str]] = set()
    rows: List[Dict[str, Any]] = []
    for name, per_seed in results.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"leaderboard: nazwa modelu musi być niepustym tekstem (jest {name!r})")
        if not isinstance(per_seed, Mapping) or not per_seed:
            raise ValueError(f"leaderboard: model {name!r}: wymagany niepusty słownik {{ziarno: wyniki}}")
        p1, mas, best, passed = [], [], [], []
        for seed_label, raw in per_seed.items():
            row = _model_row(
                name,
                raw,
                list(TASKS),
                require_signature=require_signature,
                hmac_secret=hmac_secret,
                require_same_provenance=require_same_provenance,
                expected_catalog_sha256=expected_catalog_sha256,
                provenance_seen=provenance_seen,
            )
            p1.append(row["pass_at_1"])
            mas.append(row["mean_attempt_score"])
            best.append(row["best_of_n_score"])
            passed.append(row["best_of_n_passed"])
        rows.append({
            "model": name, "k_seeds": len(p1),
            "pass_at_1": _spread(p1), "mean_attempt_score": _spread(mas), "best_of_n_score": _spread(best),
            "best_of_n_passed": _spread([float(x) for x in passed]),
        })
    if require_same_provenance and len(provenance_seen) > 1:
        raise ValueError(
            f"leaderboard: mieszane wersje silnika lub katalogu zadań (provenance): {sorted(provenance_seen)}"
        )
    rows.sort(key=lambda r: (-r["pass_at_1"]["mean"], -r["mean_attempt_score"]["mean"], r["model"]))
    prev, rank = None, 0
    for i, r in enumerate(rows, start=1):
        key = (r["pass_at_1"]["mean"], r["mean_attempt_score"]["mean"])
        if key != prev:
            rank, prev = i, key
        r["rank"] = rank
    ks = {r["k_seeds"] for r in rows}
    warnings = [] if len(ks) == 1 else ["różna liczba ziaren K między modelami — przedziały nie są porównywalne"]
    if require_signature and not require_same_provenance and len(provenance_seen) > 1:
        warnings.append("różne wersje silnika lub katalogu zadań (provenance) między wynikami — wyniki nie są porównywalne")
    out: Dict[str, Any] = {
        "schema": LEADERBOARD_SCHEMA + "+seeds",
        "split": "test",
        "comparable": not warnings,
        "warnings": warnings,
        "rows": rows,
    }
    if require_signature or require_same_provenance:
        out["provenance"] = _provenance_summary(require_signature, provenance_seen)
    return out


def build_seed_leaderboard_markdown(
    results: Mapping[str, Mapping[Any, Any]],
    *,
    lang: str = "pl",
    require_signature: bool = False,
    hmac_secret: Optional[str] = None,
    require_same_provenance: bool = False,
    expected_catalog_sha256: Optional[str] = None,
) -> str:
    lb = build_seed_leaderboard(
        results,
        require_signature=require_signature,
        hmac_secret=hmac_secret,
        require_same_provenance=require_same_provenance,
        expected_catalog_sha256=expected_catalog_sha256,
    )
    pl = lang == "pl"
    head = ["#", "Model", "K", "pass@1 (śr.)" if pl else "pass@1 (mean)", "min–max", "p10–p90",
            "Wynik prób (śr.)" if pl else "Attempt score (mean)"]
    lines = [f"# BioTop-Bench — {'split test, wynik po K ziarnach' if pl else 'test split, result over K seeds'}", "",
             "| " + " | ".join(head) + " |", "|---:|:---|---:|---:|---:|---:|---:|"]
    for r in lb["rows"]:
        p = r["pass_at_1"]
        lines.append("| " + " | ".join([
            str(r["rank"]), r["model"].replace("|", "\\|"), str(r["k_seeds"]), f"{p['mean']:.2f}",
            f"{p['min']:.2f}–{p['max']:.2f}", f"{p['p10']:.2f}–{p['p90']:.2f}", f"{r['mean_attempt_score']['mean']:.1f}",
        ]) + " |")
    for w in lb["warnings"]:
        lines += ["", f"> ⚠ {w}"]
    lines += ["", ("Ziarna splitu `test` są tajne; podajemy tylko liczbę K. Przedziały = rozrzut pass@1 między ziarnami."
                   if pl else "Seeds of the `test` split are secret; only K is reported. Intervals = pass@1 spread across seeds.")]
    return "\n".join(lines) + "\n"

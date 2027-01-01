"""What the program has in hand while it works, for the scene of the Atlas: the forces and curves of the design, the field of the calculation, the body, and the body of every round of the loop.

Nothing here calculates: every state is read as soon as the program has it. Reading never waits for the calculation (only STATE_LOCK is taken).
"""

from __future__ import annotations

import hashlib
import logging
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from fastapi import APIRouter, HTTPException, Request, Response

from biotopo.engine.mending import in_one_sentence
from biotopo.web import round_store
from biotopo.web.atlas import _binary, _grid, _light, _once, _phase, _studio, pack

router = APIRouter()
MOST_CELLS = 14000                                                   # of the grid of the calculation; more would only be slower to draw
DENSE = 0.22                                                         # share of material from which a cell counts as body, the same as in /api/morpho/growth_frames
_LOCK = threading.Lock()
_LAST: Dict[str, Dict[str, Any]] = {}                                # job of the loop -> design and volume of its last round, for the sentence about the change
logger = logging.getLogger(__name__)


def _field_key(cached: Dict[str, Any]) -> str:
    return f"f{id(cached['fem_res']):x}-{hash(str(cached.get('key'))) & 0xFFFFFFFF:x}"


@router.get("/api/atlas/live", tags=["Atlas"])
def api_atlas_live(have: str = "") -> Dict[str, Any]:
    """The newest states of the work under way. `spec` comes only when it is not the one of `have` (its key); `field` and `body` are keys: null until the program has them."""
    app = _studio()
    with app.STATE_LOCK:
        s = app.STATE
        op, spec, cached, mesh = s.get("active_operation"), s["current_spec"], s.get("cached_fem"), s.get("latest_mesh")
        version, ready = s["state_version"], (s.get("stage_status") or {}).get("mesh") == "ready"
    drawn = spec.model_dump_json(include={"project_name", "bounding_box_mm", "zones", "strokes", "loads", "material"})
    key = hashlib.md5(drawn.encode(), usedforsecurity=False).hexdigest()[:16]
    out: Dict[str, Any] = {"step": (op or {}).get("step") if isinstance(op, dict) else None, "version": version, "spec_key": key,
                           "field": _field_key(cached) if isinstance(cached, dict) and cached.get("fem_res") is not None else None,
                           "body": f"{s.get('stl_url')}" if mesh is not None and ready else None}
    if key != have:
        out["spec"] = spec.model_dump(mode="json", include={"project_name", "bounding_box_mm", "bounding_box_center_mm", "zones", "strokes", "loads", "material"})
    return out


@router.get("/api/atlas/live/field", tags=["Atlas"])
def api_atlas_live_field(request: Request) -> Response:
    """The calculation itself: cells of its grid, the stress in them (255 = the highest 2.5%) and how full they were at up to five of its steps, the last one the result."""
    from biotopo.engine.topo_solver import compute_fem_domain_bounds

    app = _studio()
    with app.STATE_LOCK:
        cached, spec = app.STATE.get("cached_fem"), app.STATE["current_spec"]
    if not isinstance(cached, dict) or cached.get("fem_res") is None:
        raise HTTPException(status_code=409, detail={"pl": "Program jeszcze nie policzył dróg sił.", "en": "The program has not calculated the ways of the forces yet."})
    fem, dims = cached["fem_res"], tuple(int(d) for d in cached["dims"])
    key = _field_key(cached)

    def make() -> bytes:
        bounds = np.asarray((getattr(fem, "solver_stats", None) or {}).get("fem_bounds") or compute_fem_domain_bounds(spec), float)
        frames = [f for f in getattr(fem, "growth_frames", None) or [] if np.size(f.get("xphys")) == int(np.prod(dims))] or [{"iteration": int(getattr(fem, "iterations", 0) or 0), "xphys": fem.xphys}]
        full = np.stack([np.asarray(f["xphys"], np.float32).ravel() for f in frames])
        here = np.flatnonzero(full.max(0) >= DENSE)
        if here.size > MOST_CELLS:
            here = np.sort(np.random.default_rng(7).choice(here, MOST_CELLS, replace=False))      # a sample without stripes
        step = (bounds[:, 1] - bounds[:, 0]) / np.array(dims)
        at = bounds[:, 0] + (np.stack(np.unravel_index(here, dims), 1) + 0.5) * step
        lo, size = bounds[:, 0], float(max(np.ptp(bounds, axis=1).max(), 1e-6))
        vm = np.asarray(fem.vm_stress, float).ravel()[here]
        solid = full[-1][here] >= DENSE
        red = float(np.percentile(vm[solid], 97.5)) if solid.any() else float(vm.max(initial=0.0))
        blocks = [("position", _grid(at, lo, size)), ("stress", (np.clip(vm / max(red, 1e-9), 0, 1) * 255).astype(np.uint8))]
        blocks += [(f"full{i}", (np.clip(row[here], 0, 1) * 255).astype(np.uint8)) for i, row in enumerate(full)]
        return pack({"key": key, "lo": lo.tolist(), "size": size, "cell": float(step.max()), "frames": [int(f.get("iteration") or 0) for f in frames], "cells": int(here.size)}, blocks)

    return _binary(request, key, _once("field", key, make))


# ------------------------------------------------------------------------------------------------ rounds of the loop
def _strokes(spec: Any) -> Dict[str, Any]:
    return {s.name: s for s in spec.strokes if s.kind != "cutout"}


def _thick(s: Any) -> float:
    return 0.5 * (float(s.thickness_start or 2.0 * s.radius_start) + float(s.thickness_end or 2.0 * s.radius_end))


def _count(n: int, one: str, few: str, many: str) -> str:
    return f"{n} {one if n == 1 else few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else many}"


def changed(before: Optional[Dict[str, Any]], now: Dict[str, Any]) -> Dict[str, str]:
    """One sentence about what a round changed, read from the two designs and the two bodies."""
    if before is None:
        n = len(_strokes(now["spec"]))
        return {"pl": f"Pierwsza bryła: {_count(n, 'część', 'części', 'części')}." if n else "Pierwsza bryła.", "en": f"The first body: {n} part{'s' if n != 1 else ''}." if n else "The first body."}
    a, b, pl, en = _strokes(before["spec"]), _strokes(now["spec"]), [], []
    new, gone, both = len(set(b) - set(a)), len(set(a) - set(b)), [k for k in b if k in a]
    if new and gone and new >= 0.6 * max(len(b), 1):
        pl.append("forma narysowana na nowo")
        en.append("the form drawn anew")
    else:
        if new:
            pl.append(f"{'doszła' if new == 1 else 'doszły' if new % 10 in (2, 3, 4) and new % 100 not in (12, 13, 14) else 'doszło'} {_count(new, 'część', 'części', 'części')}")
            en.append(f"{new} part{'s' if new > 1 else ''} added")
        if gone:
            pl.append(f"{'zniknęła' if gone == 1 else 'zniknęły' if gone % 10 in (2, 3, 4) and gone % 100 not in (12, 13, 14) else 'zniknęło'} {_count(gone, 'część', 'części', 'części')}")
            en.append(f"{gone} part{'s' if gone > 1 else ''} gone")
        thicker, thinner = sum(_thick(b[k]) > 1.04 * _thick(a[k]) for k in both), sum(_thick(b[k]) < 0.96 * _thick(a[k]) for k in both)
        moved = sum(a[k].points != b[k].points for k in both)
        for n, p, e in ((thicker, "grubsze", "thicker"), (thinner, "cieńsze", "thinner"), (moved, "z nowym przebiegiem", "with a new course")):
            if n:
                pl.append(f"{p}: {n}")
                en.append(f"{e}: {n}")
    for key, p, e in (("bio_pattern", "inny wzór", "another pattern"), ("construction_mode", "inna budowa", "another build")):
        if getattr(before["spec"].bionic, key) != getattr(now["spec"].bionic, key):
            pl.append(p)
            en.append(e)
    va, vb = before["volume"], now["volume"]
    if va > 0 and vb > 0 and abs(vb / va - 1.0) >= 0.02:
        share = round(100.0 * abs(vb / va - 1.0))
        pl.append(f"{share}% {'więcej' if vb > va else 'mniej'} materiału")
        en.append(f"{share}% {'more' if vb > va else 'less'} material")
    if not pl:
        return {"pl": "Prawie bez zmian.", "en": "Almost no change."}
    return {"pl": f"{pl[0][0].upper()}{pl[0][1:]}{''.join(f', {t}' for t in pl[1:])}.", "en": f"{en[0][0].upper()}{en[0][1:]}{''.join(f', {t}' for t in en[1:])}."}


def _root() -> Path:
    return Path(_studio().OUTPUT_DIR) / "_rounds"


def begin_rounds(job: str, about: Dict[str, Any]) -> None:
    """The loop starts: from now on the disk knows about it."""
    with _LOCK:
        _LAST.clear()
    try:
        round_store.begin(_root(), job, about)
    except (OSError, KeyError) as exc:                               # without the disk the loop works as before, only nothing can be taken back
        logger.warning("The loop will not be kept: %s", exc)


def note_rounds(job: str, **now: Any) -> None:
    try:
        round_store.update(_root(), job, **now)
    except OSError as exc:
        logger.warning("The state of the loop was not written: %s", exc)


def keep_round(job: str, record: Dict[str, Any], made: Dict[str, Any]) -> None:
    """Called by the loop with every finished round, also one that is not the best: its body can be looked at and taken back. The body goes to the disk, not to the memory."""
    n, mesh = int(record["iteration"]), made.get("mesh")
    if mesh is None or len(getattr(mesh, "faces", ())) == 0:
        return
    row = {k: made.get(k) for k in ("spec", "mesh", "print_report", "bed_fit", "fem_tuple")}
    row.update(volume=abs(float(getattr(mesh, "volume", 0.0) or 0.0)), preview=(record.get("preview_path"), record.get("preview_url")), solver_meta=dict(made.get("solver_meta") or {}))
    meta = row["solver_meta"]
    for key in ("stl_path", "obj_path"):                             # the files of the round live only as long as the loop does
        src = Path(str(meta.get(key) or ""))
        if meta.get(key) and src.is_file():
            meta[key] = str(round_store.keep_file(_root(), job, n, src))
            ply = src.parent / "latest_stress.ply"
            if key == "stl_path" and ply.is_file():
                round_store.keep_file(_root(), job, n, ply)
    round_store.save(_root(), job, n, row)
    with _LOCK:
        before = _LAST.get(job)
        _LAST.clear()
        _LAST[job] = {"spec": made["spec"].model_copy(deep=True), "volume": row["volume"]}
    mended = record.get("mended")
    if mended:                                                       # the list of the critic, in the words of the program: what was done and whether it stayed
        done = in_one_sentence(mended["done"])
        record["said"] = {lang: f"{done[lang]} {mended['why'][lang]}" for lang in ("pl", "en")}
    else:
        record["said"] = changed(before, _LAST[job])
    record["has_body"] = True


def _round(job: str, n: int) -> Dict[str, Any]:
    row = round_store.load(_root(), job, n)
    if row is None:
        raise HTTPException(status_code=404, detail={"pl": "Tej rundy program już nie pamięta.", "en": "The program does not remember this round any more."})
    return row


@router.get("/api/atlas/rounds/kept", tags=["Atlas"])
def api_atlas_rounds_kept() -> Dict[str, Any]:
    """The newest loop on the disk (`job`, null when there is none) and which run of the program answers (`boot`). `interrupted`: the program stopped before the loop ended; its rounds can still be taken."""
    return {"boot": round_store.BOOT, "job": round_store.newest(_root())}


@router.get("/api/atlas/round/{job}/{n}", tags=["Atlas"])
def api_atlas_round(job: str, n: int, request: Request) -> Response:
    """The body of one round of the loop, packed like /api/atlas/body."""
    from biotopo.engine.external_body import DISPLAY_FACES

    if not round_store.has_safe(_root(), job, n):
        _round(job, n)                                               # says that it is gone
    key = f"r{job}-{n}"

    def make() -> bytes:
        row = _round(job, n)
        mesh = _light([row["mesh"]], DISPLAY_FACES)[0]
        v, f = np.asarray(mesh.vertices), np.asarray(mesh.faces)
        lo, vm, said = v.min(0), None, {"source": None}
        size = float(max(np.ptp(v, axis=0).max(), 1e-6))
        if row["fem_tuple"]:
            fem, dims = row["fem_tuple"]
            vm = np.asarray(_studio()._vertex_stress_for_mesh(row["spec"], mesh, {"fem_res": fem, "dims": dims}), float)
            said = {"source": "estimate", "red_mpa": round(float(np.percentile(vm, 97.5)), 3), "pl": "szacunek z szybkiego liczenia", "en": "an estimate from the quick calculation"}
        blocks = [("position", _grid(v, lo, size)), ("index", f.astype(np.uint32)), ("stress", np.zeros(len(v), np.uint8) if vm is None else (np.clip(vm / max(said["red_mpa"], 1e-9), 0, 1) * 255).astype(np.uint8))]
        phase = _phase(v, row["spec"])
        if phase is not None:
            blocks.append(("growth", (np.clip(phase, 0, 1) * 255).astype(np.uint8)))
        return pack({"key": key, "lo": lo.tolist(), "size": size, "vertices": len(v), "faces": len(f), "all_faces": len(row["mesh"].faces), "stress": said, "material": row["spec"].material}, blocks)

    return _binary(request, key, _once("round", key, make))


@router.post("/api/atlas/round/{job}/{n}/take", tags=["Atlas"])
def api_atlas_round_take(job: str, n: int) -> Dict[str, Any]:
    """Goes back to one round of the loop: its body and design at once, then the usual check of the finished body."""
    app, row = _studio(), _round(job, n)
    with app.JOBS_LOCK:
        now = app.AI_JOBS.get(job) or {}
        if now.get("status") == "running":
            raise HTTPException(status_code=409, detail={"code": "busy", "pl": "Pętla jeszcze pracuje. Do rundy wrócisz, gdy ją zakończysz.", "en": "The loop is still at work. You can go back to a round when it ends."})
    history: List[Dict[str, Any]] = list(now.get("history") or (round_store.about(_root(), job) or {}).get("history") or [])
    preview: Tuple[Optional[str], Optional[str]] = tuple(row["preview"] or (None, None))
    home = round_store.folder(_root(), job, n)
    for key in ("stl_path", "obj_path"):                             # also after the folder of the program has moved
        name = Path(str(row["solver_meta"].get(key) or "")).name
        if name and (home / name).is_file():
            row["solver_meta"][key] = str(home / name)
    with app.PIPELINE_LOCK, app._doing("check", "Wracam do wybranej rundy i sprawdzam ją", "Going back to the chosen round and checking it"):
        app._apply_iter_result_to_state(spec=row["spec"].model_copy(deep=True), mesh=row["mesh"], solver_meta=row["solver_meta"], print_report=row["print_report"], bed_fit=row["bed_fit"], fem_tuple=row["fem_tuple"],
                                        provider_label=f"Runda {n}", preview_path=preview[0], preview_url=preview[1], history=history, warning_msg=None, copy_stl_from_tmp=True)
        spec = app.STATE["current_spec"]
        if app._final_check_wanted(spec):
            app._check_built_body(spec, row["mesh"])                 # in the loop it was a coarser one, without buckling and without force lines
        with app.STATE_LOCK:
            app.STATE["state_version"] += 1
    return app._state_response()

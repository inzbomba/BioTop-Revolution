"""The Atlas screen (1.7): its page and the few things it needs beside the rest of the API.

The program keeps one state for both screens; nothing here changes it. Bodies travel as one small binary file:
4 bytes with the length of a JSON header, the header, then the blocks it names (see `pack`).
"""

from __future__ import annotations

import json
import logging
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

PAGE = Path(__file__).resolve().parent / "static" / "atlas" / "index.html"
NO_BODY = {"pl": "Tej bryły program jeszcze nie zbudował.", "en": "The program has not built this body yet."}
MIN_INSIDE = 0.8                                                     # force lines that leave the body say more about the grid than about the forces
router = APIRouter()
_LOCK, _CACHE = threading.Lock(), {}


def _studio() -> Any:
    """The program itself, which imports this module."""
    return sys.modules["biotopo.web.app"]


def pack(header: Dict[str, Any], blocks: Sequence[Tuple[str, np.ndarray]]) -> bytes:
    """Header and arrays in one file; `header.blocks` = {name: [type, offset from the end of the header, count]}."""
    where, raw, at = {}, [], 0
    for name, a in blocks:
        data = np.ascontiguousarray(a).tobytes()
        data += b"\0" * (-len(data) % 4)
        where[name] = [str(a.dtype), at, int(a.size)]
        raw.append(data)
        at += len(data)
    head = json.dumps({**header, "blocks": where}, ensure_ascii=False).encode()
    head += b" " * (-len(head) % 4)
    return len(head).to_bytes(4, "little") + head + b"".join(raw)


def _grid(vertices: np.ndarray, lo: np.ndarray, size: float) -> np.ndarray:
    """Places on a grid of 65 535 steps over the longest side: for the eye the same as the original."""
    return np.round((vertices - lo) / size * 65534.0 - 32767.0).astype(np.int16)


def _surface(mesh: Any, state: Dict[str, Any], spec: Any) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict[str, Any]]:
    """(vertices, faces, stress in MPa, where the stress comes from) of the body on the screen: the same numbers as the colours of the old screen."""
    from biotopo.engine.external_body import display_mesh

    checked = state.get("check_lines")
    if isinstance(checked, dict) and checked.get("mesh_id") == id(mesh) and checked.get("surface") is not None:
        v, f, vm = checked["surface"]
        view = (state.get("solver_meta") or {}).get("stress_view") or {}
        return v, f, vm, {"source": view.get("source") or "final_check", "red_mpa": view.get("red_mpa"), "pl": view.get("pl"), "en": view.get("en")}
    shown = display_mesh(mesh)[0]
    v, f = np.asarray(shown.vertices), np.asarray(shown.faces)
    if spec.external_body is not None or not state.get("cached_fem"):
        return v, f, np.zeros(len(v), np.float32), {"source": None}
    vm = _studio()._vertex_stress_for_mesh(spec, shown, state["cached_fem"])
    return v, f, vm, {"source": "estimate", "red_mpa": round(float(np.percentile(vm, 97.5)), 3), "pl": "szacunek z szybkiego liczenia", "en": "an estimate from the quick calculation"}


def glass_blocks(spec: Any, body: np.ndarray, lo: np.ndarray, size: float) -> List[Tuple[str, np.ndarray]]:
    """Panes of the windows on the same grid as the body; a picture without them is better than no picture."""
    from biotopo.web.atlas_glass import panes

    try:
        found = panes(spec, body)
    except Exception:                                                # noqa: BLE001
        logging.getLogger(__name__).exception("panes")
        return []
    if found is None:
        return []
    p, f = found
    return [("glass_position", _grid(np.clip(p, lo, lo + size), lo, size)), ("glass_index", f.astype(np.uint16 if len(p) < 65536 else np.uint32).reshape(-1))]


def _ends(spec: Any) -> Tuple[List[Any], List[Any]]:
    """Supports and loads; a shelf has no load zone, only a plate that is pressed all over."""
    supports = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
    pressed = [np.asarray(s.points, float) for s in spec.strokes if s.kind == "plate" and float(s.surface_pressure_kpa or 0.0) > 0.0 and len(s.points) > 1]
    return supports, [z for z in spec.zones if z.role == "load"] + pressed


def _phase(points: np.ndarray, spec: Any) -> Optional[np.ndarray]:
    """0 at the supports, 1 at the loads; None when the project does not say where they are."""
    from biotopo.engine.wolff_fields import compute_organic_growth_phase

    supports, loads = _ends(spec)
    if not loads and float(spec.loads.snow_kpa) > 0.0:                         # only snow: it lies along the ridge
        (bx, by, bz), (cx, cy, cz) = spec.bounding_box_mm, getattr(spec, "bounding_box_center_mm", None) or (0.0, 0.0, 0.0)
        along = np.array([bx, 0.0, 0.0]) if bx >= by else np.array([0.0, by, 0.0])
        loads = [np.array([cx, cy, cz + 0.5 * bz]) + np.outer((-0.45, 0.0, 0.45), along)]
    return np.asarray(compute_organic_growth_phase(points, supports, loads), float) if supports and loads else None


def _now() -> Tuple[Any, Any, Dict[str, Any]]:
    app = _studio()
    with app.STATE_LOCK:
        state = {k: app.STATE.get(k) for k in ("latest_mesh", "check_lines", "cached_fem", "solver_meta", "split_report", "state_version", "stage_status")}
        spec = app.STATE["current_spec"].model_copy(deep=True)
    mesh = state["latest_mesh"]
    if mesh is None or len(getattr(mesh, "faces", ())) == 0:
        raise HTTPException(status_code=409, detail=NO_BODY)
    return spec, mesh, state


def _light(meshes: List[Any], most: int) -> List[Any]:
    """The same parts with no more triangles together than a screen draws smoothly."""
    import trimesh

    from biotopo.engine.preview_renderer import _decimate_vertex_cluster

    size = float(np.ptp(np.concatenate([m.bounds for m in meshes]), axis=0).max())
    for cells in (520, 420, 340, 270, 210):
        if sum(len(m.faces) for m in meshes) <= most:
            break
        meshes = [trimesh.Trimesh(*_decimate_vertex_cluster(np.asarray(m.vertices), np.asarray(m.faces), None, size / cells)[:2], process=False) for m in meshes]
    return meshes


def _once(what: str, key: str, make: Any) -> bytes:
    """One answer of each kind is kept: the phone and the computer ask for the same body."""
    with _LOCK:
        if _CACHE.get(what, (None,))[0] != key:
            _CACHE[what] = (key, make())
        return _CACHE[what][1]


def _binary(request: Request, key: str, data: bytes) -> Response:
    tag = f'"{key}"'
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers={"ETag": tag})
    return Response(data, media_type="application/octet-stream", headers={"ETag": tag, "Cache-Control": "no-cache"})


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
def atlas_page() -> HTMLResponse:
    return HTMLResponse(PAGE.read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache"})


@router.get("/api/atlas/body", tags=["Atlas"])
def api_atlas_body(request: Request, check: int = 0) -> Response:
    """The finished body for the screen: vertices (int16 on a grid), triangles, stress 0-255 (255 = `red_mpa`; `check`: the number of a running check, for its stresses before it ends), order of growth 0-255; `glass_*`: panes of the windows, only for the picture."""
    spec, mesh, state = _now()
    if check:                                                                      # what this check knows already, though it is not over
        early = _studio().first_colours(check)
        if early is None or early.get("mesh_id") != id(mesh):
            raise HTTPException(status_code=409, detail={"pl": "Ta kontrola nie dotyczy bryły na ekranie albo już się skończyła.", "en": "This check is not of the body on the screen, or it is over."})
        state = {**state, "check_lines": early, "solver_meta": {**(state["solver_meta"] or {}), "stress_view": early["stress_view"]}}
    checked = state["check_lines"] if isinstance(state["check_lines"], dict) else {}
    key = f"b{id(mesh):x}-{id(checked.get('surface')):x}-{id(checked.get('disp')):x}"

    def make() -> bytes:
        v, f, vm, said = _surface(mesh, state, spec)
        lo = v.min(0)
        size = float(max(np.ptp(v, axis=0).max(), 1e-6))
        blocks = [("position", _grid(v, lo, size)), ("index", f.astype(np.uint32)), ("stress", (np.clip(vm / max(said.get("red_mpa") or 1.0, 1e-9), 0, 1) * 255).astype(np.uint8))]
        phase = _phase(v, spec)
        if phase is not None:
            blocks.append(("growth", (np.clip(phase, 0, 1) * 255).astype(np.uint8)))
        disp_max_mm: Optional[float] = None
        disp_reported_mm: Optional[float] = None
        hotspot_mm: Optional[List[float]] = None
        disp_raw = checked.get("disp")
        if checked.get("mesh_id") == id(mesh) and disp_raw is not None and len(disp_raw) == len(v):
            u = np.asarray(disp_raw, np.float32)
            surf_max = float(np.linalg.norm(u, axis=1).max()) if len(u) else 0.0
            if np.isfinite(surf_max) and surf_max > 1e-9:
                blocks.append(("disp", np.clip(np.round(u / surf_max * 32767.0), -32767, 32767).astype(np.int16)))
                disp_max_mm = round(surf_max, 4)
                rep = float(checked.get("disp_reported_mm") or surf_max)
                disp_reported_mm = round(rep if rep > 0 else surf_max, 4)
                hotspot_mm = checked.get("hotspot_mm")
        blocks += glass_blocks(spec, v, lo, size)
        return pack({
            "key": key,
            "lo": lo.tolist(),
            "size": size,
            "vertices": len(v),
            "faces": len(f),
            "all_faces": len(mesh.faces),
            "stress": said,
            "disp_max_mm": disp_max_mm,
            "disp_reported_mm": disp_reported_mm,
            "hotspot_mm": hotspot_mm,
        }, blocks)

    return _binary(request, key, _once("first" if check else "body", key, make))


@router.post("/api/atlas/measure", tags=["Atlas"])
def api_atlas_measure(file: UploadFile = File(...)) -> Dict[str, Any]:
    """The size of a body in a file, in the units of the file, before anybody decides what those are. Changes nothing."""
    from biotopo.engine.external_body import MAX_BYTES, BodyError, measure

    try:
        return measure(file.file.read(MAX_BYTES + 1), file.filename or "body")
    except BodyError as exc:
        raise HTTPException(status_code=422, detail={"pl": exc.pl, "en": exc.en}) from exc


@router.get("/api/atlas/parts", tags=["Atlas"])
def api_atlas_parts(request: Request) -> Response:
    """Parts of a divided body, each in the place it has in the whole."""
    import trimesh

    from biotopo.engine.external_body import DISPLAY_FACES

    _spec, _mesh, state = _now()
    report = state["split_report"] or {}
    rows = [p for p in report.get("parts") or [] if p.get("url")]
    if len(rows) < 2 or report.get("from_external_body"):
        raise HTTPException(status_code=404, detail={"pl": "Ta bryła nie jest podzielona na części.", "en": "This body is not divided into parts."})
    key = f"p{id(report):x}-{len(rows)}"

    def make() -> bytes:
        root = _studio().OUTPUT_DIR.resolve()
        meshes = []
        for p in rows:
            path = (root / str(p.get("in_place_url") or p["url"]).split("?")[0].removeprefix("/outputs/")).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise HTTPException(status_code=404, detail={"pl": f"Brak pliku części {p['index']}.", "en": f"The file of part {p['index']} is missing."})
            meshes.append(trimesh.load(str(path), force="mesh"))              # the shape in its place; the file to print may lie flat and be hollow
        meshes = _light(meshes, DISPLAY_FACES)
        lo = np.min([m.bounds[0] for m in meshes], axis=0)
        size = float(np.max(np.max([m.bounds[1] for m in meshes], axis=0) - lo))
        blocks = []
        for p, m in zip(rows, meshes):
            blocks += [(f"position{p['index']}", _grid(np.asarray(m.vertices), lo, size)), (f"index{p['index']}", np.asarray(m.faces).astype(np.uint32))]
        return pack({"key": key, "lo": lo.tolist(), "size": size, "parts": [{"id": p["index"], "color": p.get("color_hex")} for p in rows]}, blocks)

    return _binary(request, key, _once("parts", key, make))


@router.get("/api/atlas/lines", tags=["Atlas"])
def api_atlas_lines() -> Dict[str, Any]:
    """Force lines that run inside this body, with the order from the supports (0) to the loads (1); without lines `why` says the reason."""
    spec, mesh, _state = _now()
    try:
        found = _studio()._compute_wolff_lines_payload()
    except HTTPException as exc:
        pl, _, en = str(exc.detail).partition(" / ")
        return {"lines": [], "why": {"pl": pl, "en": en or pl}}
    kept, inside, points = [], 0, 0
    tree = _near(mesh, float(max(np.ptp(np.asarray(b, float)) / max(n - 1, 1) for b, n in zip(found["bounds_mm"], found["dims"]))))
    for line in found["lines"]:
        p = np.asarray(line["points"], float)
        if len(p) < 3:
            continue
        ok = tree(p)
        inside, points = inside + int(ok.sum()), points + len(p)
        checked, whole = found.get("source") == "final_check", len(p)
        if not checked and ok.mean() < MIN_INSIDE:
            continue
        p = _run_inside(p, ok)                                       # a tail that leaves the body is an error of the grid, not a force
        if len(p) < max(3, 0.4 * whole if checked else 0):
            continue
        phase = _phase(p, spec)
        kept.append({"mode": line["mode"], "mpa": line["mean_stress_mpa"], "points": np.round(p, 2).tolist(), "phase": None if phase is None else np.round(phase, 3).tolist()})
    share = inside / points if points else 0.0
    out: Dict[str, Any] = {"lines": kept, "inside": round(share, 3), "source": found.get("source") or "estimate"}
    if len(kept) < 4:
        out.update(lines=[], why={"pl": "Szybkie liczenie jest tu za zgrubne: linie wychodzą poza bryłę. Dokładne linie będą po „Policz”.", "en": "The quick calculation is too coarse here: the lines leave the body. Exact ones come after “Calculate”."}
                   if out["source"] == "estimate" else {"pl": "W tej bryle nie dało się poprowadzić linii sił.", "en": "No force lines could be traced in this body."})
    return out


def _run_inside(p: np.ndarray, ok: np.ndarray) -> np.ndarray:
    """The longest unbroken piece of a line that lies in the body."""
    edge = np.flatnonzero(np.diff(np.concatenate([[False], ok, [False]]).astype(np.int8)))
    a, b = max(zip(edge[::2], edge[1::2]), key=lambda q: q[1] - q[0], default=(0, 0))
    return p[a:b]


def _near(mesh: Any, step: float) -> Any:
    """points -> which of them lie in the body or right under its skin (a quarter of the grid they were traced on)."""
    from scipy.spatial import cKDTree

    tri = np.asarray(mesh.triangles_center)
    normals, tree = np.asarray(mesh.face_normals), cKDTree(tri)

    def check(p: np.ndarray) -> np.ndarray:
        _d, i = tree.query(p)
        return np.einsum("ij,ij->i", p - tri[i], normals[i]) <= 0.25 * step

    return check


@router.get("/api/atlas/why", tags=["Atlas"])
def api_atlas_why() -> Dict[str, Any]:
    """Why this shape: force, pattern from nature, what came of it, and places on the body. Only what the project says or what was measured."""
    from biotopo.web.atlas_why import story

    spec, mesh, state = _now()
    sm = state["solver_meta"] or {}
    return story(spec, mesh, sm, _studio().counted(spec, sm.get("final_check")))


def _forces_follow(before: Any, spec: Any) -> Any:
    """Loads changed by hand (moved, resized, removed) take the list of forces with them: it must not promise what the project no longer has."""
    from biotopo.plan_forces import SNOW, _forget_gone, carriers, counted

    old, new = carriers(before), carriers(spec)
    touched = {n for n in {*old, *new} if n not in old or n not in new or not np.allclose(old[n], new[n], atol=1e-3)}
    if not touched or spec.loads.forces != before.loads.forces:
        return spec
    _forget_gone(spec, {SNOW if n == "snow_kpa" else n for n in set(old) - set(new)})
    rows = {q["id"]: q for q in counted(spec, None)["items"]}
    for q in spec.loads.forces:
        now = rows[q.id]
        if q.on and touched & set(q.carried_by) and now["state"] != "same":
            q.on = now["counted"]["value"] > 0.0
            if q.on:
                q.value, q.unit, q.source = now["counted"]["value"], now["counted"]["unit"], "user"
    return spec


class RebuildRequest(BaseModel):
    patch: Dict[str, Any] = Field(default_factory=dict, description="Changes of the project, as in /api/ai/patch_spec")
    uniform_scale: Optional[float] = Field(default=None, ge=0.1, le=10.0)
    forces: Optional[List[Dict[str, Any]]] = Field(default=None, description="The whole list of forces as the user left it; the loads of the project follow it")
    provider: str = "heuristic_bionic"
    model_name: Optional[str] = None


@router.post("/api/atlas/rebuild", tags=["Atlas"])
def api_atlas_rebuild(req: RebuildRequest) -> Dict[str, Any]:
    """The same project with another size, material, setting or list of forces, built and checked again in one go."""
    from biotopo.models import rescale_spec_geometry
    from biotopo.plan_forces import settle, wanted

    app = _studio()

    def make(spec: Any) -> Any:
        if spec.external_body is not None and req.uniform_scale:
            raise HTTPException(status_code=409, detail={"pl": "Bryły z pliku nie skaluje się w projekcie: wczytaj ją z właściwą jednostką i skalą.", "en": "A body from a file is not scaled in the project: load it with the right unit and scale."})
        if req.patch:
            before, raw = spec, spec.model_dump()
            if "strategy_weights" in (req.patch.get("bionic") or {}):
                raw["bionic"]["strategy_weights"] = {}                              # shares are given as a whole; merged with the old ones they would mean something else
            spec = _forces_follow(before, app._apply_spec_patch_dict(raw, req.patch))
        if req.uniform_scale and req.uniform_scale != 1.0:
            spec = rescale_spec_geometry(spec, uniform_factor=req.uniform_scale, preserve_bolt_holes=True)
        if req.forces is not None:
            spec = settle(spec, wanted({"items": req.forces}), ask=app.ai_router.asker(req.provider, req.model_name))
        return app._settle_check(spec, by_ai=True)

    return app._on_newest(make, lambda spec: app._run_to_stage(spec, target_stage=4, provider_label="Atlas", force_reset=False, same_project=True))

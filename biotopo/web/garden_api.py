"""The Garden over HTTP: sow four varieties of the body on the screen, cross any two, go back to any plant (`engine/garden.py` has the genes).

Plants grow one after another as sketches on a sparse grid; each is written to the disk (`outputs/garden/<id>/`: a light body for the scene, a small
picture, its outline) and leaves the memory before the next one starts. A sketch says how much it weighs and that nobody has checked its strength; the
usual full check runs only for the plant that the user takes. The body on the screen is not touched while the garden grows, and none is ever lost: the one
from which the garden was sown is plant 0, and a body that was changed since then gets a place in the garden before another one comes in.
"""

from __future__ import annotations

import gc
import json
import logging
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from biotopo.engine import garden as G
from biotopo.engine.cancel import ComputationCancelled, cancel_scope
from biotopo.materials import MATERIALS
from biotopo.models import BionicSpec
from biotopo.web.atlas import _binary, _grid, _light, _phase, _studio, pack
from biotopo.web.atlas_touch import _all_or_nothing

logger = logging.getLogger(__name__)
router = APIRouter()
MOST_PLANTS, KEEP_GARDENS, KEEP_BODIES = 60, 6, 3
ALIKE = 0.93                                                         # shared part of two outlines from which a person would say: the same
FACES = 60_000                                                       # of a sketch on the screen; four stand there at once
_LOCK = threading.RLock()
_STOP = threading.Event()
_NOW: Dict[str, Any] = {"garden": None, "worker": None}
_SHOTS: Dict[Tuple[str, int], Dict[str, Any]] = {}                    # whole bodies with their check, to come back exactly as they were: of the root and of the last ones kept


# ------------------------------------------------------------------------------------------------ on the disk
def _home() -> Path:
    return Path(_studio().OUTPUT_DIR) / "garden"


def _folder(garden: Dict[str, Any]) -> Path:
    return _home() / garden["id"]


def _write(garden: Dict[str, Any]) -> None:
    folder = _folder(garden)
    folder.mkdir(parents=True, exist_ok=True)
    new = folder / "garden.json.new"
    new.write_text(json.dumps(garden, ensure_ascii=False), encoding="utf-8")
    new.replace(folder / "garden.json")


def _garden() -> Optional[Dict[str, Any]]:
    """The garden of now; after a start of the program the last one from the disk, with what was growing then waiting again (caller holds _LOCK)."""
    known = _NOW["garden"]
    if known is not None and _folder(known).is_dir():
        return known
    _NOW["garden"] = None
    for path in sorted(_home().glob("*/garden.json"), key=lambda p: -p.stat().st_mtime)[:1]:
        try:
            _NOW["garden"] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("The garden %s cannot be read: %s", path, exc)
            return None
        if any(set(p.get("genes") or {}) - set(G.Genes.__dataclass_fields__) for p in _NOW["garden"]["plants"]):
            _NOW["garden"] = None                                    # from a program that grew other plants: these would come back as something else
            return None
        for p in _NOW["garden"]["plants"]:
            if p["state"] in ("waiting", "growing"):
                p.update(state="stopped")
    return _NOW["garden"]


def _forget_old() -> None:
    for old in sorted((p for p in _home().glob("*") if p.is_dir()), key=lambda p: -p.stat().st_mtime)[KEEP_GARDENS:]:
        shutil.rmtree(old, ignore_errors=True)


# ------------------------------------------------------------------------------------------------ which body is it
def _mark(spec: BionicSpec) -> str:
    """The same for the same thing, whatever it is called and however fine its grid is."""
    import hashlib

    text = spec.model_dump_json(exclude={"project_name": True, "description": True, "purpose_base": True, "design_choices": True, "optimizer": {"final_check", "final_check_by_user", "sf_source"}, "bionic": {"mesh_quality", "hardware_profile", "exact_cad_booleans"}})
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def _spec_of(garden: Dict[str, Any], plant: Dict[str, Any]) -> BionicSpec:
    if plant.get("spec") is not None:
        return BionicSpec.model_validate(plant["spec"])
    root = BionicSpec.model_validate(garden["plants"][0]["spec"])
    out = G.plant(root, G.Genes(**plant["genes"]), garden["volume_mm3"])
    out.project_name = f"{root.project_name}_odmiana_{plant['n']}"
    return out


def _find(garden: Dict[str, Any], mark: str) -> Optional[Dict[str, Any]]:
    return next((p for p in garden["plants"] if p.get("mark") == mark), None)


# ------------------------------------------------------------------------------------------------ what stays of a body when it leaves the memory
def outline(mesh: Any, lo: np.ndarray, size: float, cells: int = 128) -> np.ndarray:
    """Three shadows of a body (from the front, from the side and askew) in a frame shared by all plants of a garden."""
    import trimesh

    points = np.vstack([trimesh.sample.sample_surface(mesh, 200_000, seed=1)[0], np.asarray(mesh.vertices)])
    q = (points - lo) / size - 0.5
    c, s = np.cos(np.radians(40.0)), np.sin(np.radians(40.0))
    out = np.zeros((3, cells, cells), bool)
    for k, u in enumerate((q[:, 0], q[:, 1], c * q[:, 0] + s * q[:, 1])):
        i, j = (np.clip(((v / 1.5 + 0.5) * cells).astype(int), 0, cells - 1) for v in (u, q[:, 2]))
        out[k, i, j] = True
    return out


def alike(a: np.ndarray, b: np.ndarray) -> float:
    """Shared part of two outlines, 0 to 1; of the view in which they differ the most."""
    return float(min(np.logical_and(x, y).sum() / max(np.logical_or(x, y).sum(), 1) for x, y in zip(a, b)))


def _keep(garden: Dict[str, Any], plant: Dict[str, Any], spec: BionicSpec, mesh: Any) -> None:
    """Writes the light body, the picture and the outline, and the plain facts of a plant."""
    from biotopo.engine.external_body import display_mesh
    from biotopo.engine.preview_renderer import render_mesh_view

    folder, n = _folder(garden), plant["n"]
    folder.mkdir(parents=True, exist_ok=True)
    shown = _light([display_mesh(mesh)[0]], FACES)[0]
    v, f = np.asarray(shown.vertices), np.asarray(shown.faces)
    lo, size = v.min(0), float(max(np.ptp(v, axis=0).max(), 1e-6))
    blocks = [("position", _grid(v, lo, size)), ("index", f.astype(np.uint32)), ("stress", np.zeros(len(v), np.uint8))]
    phase = _phase(v, spec)
    if phase is not None:
        blocks.append(("growth", (np.clip(phase, 0, 1) * 255).astype(np.uint8)))
    (folder / f"{n}.bin").write_bytes(pack({"key": f"g{garden['id']}-{n}", "lo": lo.tolist(), "size": size, "vertices": len(v), "faces": len(f), "all_faces": len(mesh.faces), "stress": {"source": None}, "material": spec.material}, blocks))
    mat = MATERIALS.get(spec.material)
    hexed = str(getattr(mat, "color_hex", "") or "#b8d4cf").lstrip("#")
    color = tuple(int(0.45 * 215 + 0.55 * int(hexed[i:i + 2], 16)) for i in (0, 2, 4))      # also the blackest stuff has to be seen on a dark ground
    picture = render_mesh_view(shown, elev_deg=16.0, azim_deg=-55.0, width=320, height=320, base_color=color, transparent_bg=True, show_axes=False, show_title=False, show_stress=False)
    picture.crop(picture.getbbox() or (0, 0, 320, 320)).save(folder / f"{n}.png")
    if "frame" not in garden:
        garden["frame"] = [*(v.min(0) + 0.5 * np.ptp(v, axis=0) - 0.5 * size).tolist(), size]
    mine = outline(shown, np.asarray(garden["frame"][:3]), garden["frame"][3])
    np.save(folder / f"{n}.npy", np.packbits(mine))
    volume = float(abs(mesh.volume))
    near = [(alike(mine, np.unpackbits(np.load(folder / f"{p['n']}.npy")).astype(bool)[: mine.size].reshape(mine.shape)), p["n"]) for p in garden["plants"] if p["n"] < n and p["state"] in ("ready", "kept") and (folder / f"{p['n']}.npy").is_file()]
    closest = max(near, default=(0.0, None))
    plant.update(volume_mm3=round(volume, 1), mass_g=round(volume * 1e-6 * float(mat.density_kg_m3), 2) if mat else None, mark=_mark(spec), alike=closest[1] if closest[0] >= ALIKE else None, likeness=round(closest[0], 3), alike_to=closest[1])


def _reaches(spec: BionicSpec, mesh: Any) -> bool:
    """Does the body still touch every support and every load? A plant that has let one go is no sketch of this thing."""
    import trimesh
    from scipy.spatial import cKDTree

    zones = [z for z in spec.zones if z.role in ("anchor", "ground_contact", "load")]
    if not zones:
        return True
    skin = np.vstack([trimesh.sample.sample_surface(mesh, 40_000, seed=1)[0], np.asarray(mesh.vertices)])
    far = cKDTree(skin).query(np.asarray([z.center for z in zones], float))[0]
    room = np.array([max(1.6 * float(np.linalg.norm([z.radius, z.hole_radius, 0.5 * z.height])), 0.03 * float(max(spec.bounding_box_mm))) for z in zones])
    return bool((far <= room).all())


# ------------------------------------------------------------------------------------------------ growing
def _sketch(app: Any, garden: Dict[str, Any], plant: Dict[str, Any]) -> None:
    """One plant on a sparse grid, away from the body on the screen."""
    began = time.perf_counter()
    spec = _spec_of(garden, plant)
    quick = spec.model_copy(deep=True)
    quick.bionic.mesh_quality, quick.bionic.hardware_profile, quick.bionic.exact_cad_booleans, quick.optimizer.final_check = "draft", "local_fast", False, "off"
    place = _folder(garden) / f"work_{plant['n']}"
    place.mkdir(parents=True, exist_ok=True)
    try:
        with cancel_scope(_STOP):
            fem, dims = app.run_fem_analysis_and_optimization(quick, cancel_event=_STOP)
            mesh, _meta = app.generate_bionic_mesh(quick, place, cached_fem=(fem, *dims))
        if mesh is None or not len(mesh.faces) or not _reaches(spec, mesh):
            plant.update(state="withered", why={"pl": "Uschła: nie dosięgła do którejś podpory albo siły.", "en": "It withered: it did not reach one of the supports or forces."})
            return
        _keep(garden, plant, spec, mesh)
        plant.update(state="ready")
    finally:
        plant["seconds"] = round(time.perf_counter() - began, 1)
        shutil.rmtree(place, ignore_errors=True)


def _work(gid: str) -> None:
    app = _studio()
    while True:
        with _LOCK:
            garden = _NOW["garden"]
            plant = next((p for p in garden["plants"] if p["state"] == "waiting"), None) if garden and garden["id"] == gid and not _STOP.is_set() else None
            if plant is None:
                _NOW["worker"] = None
                return
        try:
            with app.PIPELINE_LOCK:                                  # one calculation at a time: a build of the user goes between two plants
                if _STOP.is_set():
                    raise ComputationCancelled("stopped")
                plant["state"] = "growing"
                _sketch(app, garden, plant)
        except (ComputationCancelled, app.PipelineCancelledError):
            plant["state"] = "stopped"
        except Exception as exc:                                     # noqa: BLE001 - one plant that fails is not the end of the garden
            if _STOP.is_set():
                plant["state"] = "stopped"
            else:
                logger.warning("Plant %s did not grow: %s", plant["n"], exc, exc_info=True)
                pl, _, en = str(exc).partition(" / ")
                plant.update(state="withered", why={"pl": f"Uschła: {pl[:200]}", "en": f"It withered: {(en or pl)[:200]}"})
        gc.collect()
        with _LOCK:
            _write(garden)
        time.sleep(0.3)                                              # whoever waits for the program goes first, then the next plant


def _start(garden: Dict[str, Any]) -> None:
    """(caller holds _LOCK)"""
    _STOP.clear()
    _write(garden)
    if _NOW["worker"] is None or not _NOW["worker"].is_alive():
        _NOW["worker"] = threading.Thread(target=_work, args=(garden["id"],), name="garden", daemon=True)
        _NOW["worker"].start()


def _add(garden: Dict[str, Any], young: List[Tuple[str, G.Genes]], parents: List[int]) -> List[int]:
    """New plants in the ground (caller holds _LOCK)."""
    if len(garden["plants"]) + len(young) > MOST_PLANTS:
        raise HTTPException(status_code=409, detail={"pl": f"W tym ogrodzie rośnie już {len(garden['plants'])} odmian. Weź jedną z nich i wysiej od nowa.", "en": f"This garden already has {len(garden['plants'])} plants. Take one of them and sow again."})
    generation = 1 + max(garden["plants"][p]["generation"] for p in parents)
    first = len(garden["plants"])
    garden["plants"] += [{"n": first + i, "kind": kind, "genes": genes.as_dict(), "parents": parents, "generation": generation, "state": "waiting"} for i, (kind, genes) in enumerate(young)]
    return list(range(first, first + len(young)))


# ------------------------------------------------------------------------------------------------ whole bodies
def _shoot(app: Any, key: Tuple[str, int]) -> None:
    """The body on the screen with its check and files, to come back exactly as it was (caller holds PIPELINE_LOCK)."""
    shot = app._rounds_snapshot()
    with app.STATE_LOCK:
        shot["beside"] = {k: app.STATE.get(k) for k in ("last_provider", "ai_warning", "ai_fallback", "split_settings", "active_project_id", "active_project_name")}
    _SHOTS[key] = shot
    for old in [k for k in _SHOTS if k[1] != 0 or k[0] != key[0]][: max(0, len(_SHOTS) - KEEP_BODIES)]:
        shutil.rmtree(_SHOTS.pop(old)["folder"], ignore_errors=True)


def _not_in_the_demo() -> None:
    """The garden grows in the background and belongs to the whole program; strangers in the public demo would walk into each other's."""
    from biotopo.web.public_sandbox import is_public_demo_enabled

    if is_public_demo_enabled():
        raise HTTPException(status_code=403, detail={"code": "not_in_the_demo", "pl": "Ogród rośnie tylko w BioTopie na własnym komputerze.", "en": "The Garden grows only in BioTop on your own computer."})


def _of_now(app: Any) -> Tuple[BionicSpec, Any]:
    with app.STATE_LOCK:
        spec, mesh = app.STATE["current_spec"].model_copy(deep=True), app.STATE.get("latest_mesh")
        ready = (app.STATE.get("stage_status") or {}).get("mesh") == "ready"
    if mesh is None or not ready or not len(getattr(mesh, "faces", ())):
        raise HTTPException(status_code=409, detail={"pl": "Najpierw zbuduj bryłę, z której mają wyrosnąć odmiany.", "en": "First build the body from which the varieties are to grow."})
    return spec, mesh


def _told(garden: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    app = _studio()
    if garden is None:
        return {"id": None, "plants": [], "growing": False, "on_screen": None}
    with app.STATE_LOCK:
        now = _find(garden, _mark(app.STATE["current_spec"]))
    said = [{k: p.get(k) for k in ("n", "kind", "parents", "generation", "state", "mass_g", "why", "seconds", "alike")} for p in garden["plants"]]
    return {"id": garden["id"], "name": garden["name"], "plants": said, "growing": any(p["state"] in ("waiting", "growing") for p in said), "on_screen": now["n"] if now else None}


class SowRequest(BaseModel):
    seed: int = Field(default=1, ge=1, le=10_000, description="Another number gives the other hand of the twist and other arches")
    seen: Optional[str] = Field(default=None, description="`stl_url` of the body the user looks at; when the program has another one, the answer is 409 and nothing is sown")


class CrossRequest(BaseModel):
    garden: str
    a: int = Field(ge=0)
    b: int = Field(ge=0)


class PlantRequest(BaseModel):
    garden: str
    plant: int = Field(ge=0)


def _asked(gid: str) -> Dict[str, Any]:
    garden = _garden()
    if garden is None or garden["id"] != gid:
        raise HTTPException(status_code=409, detail={"code": "other_garden", "pl": "W innym oknie wysiano nowy ogród. Pokazuję najnowszy.", "en": "A new garden was sown in another window. The newest one is shown."})
    return garden


@router.get("/api/garden", tags=["Ogród"])
def api_garden() -> Dict[str, Any]:
    """The garden of now: every plant with its parents, generation, weight and state (waiting, growing, ready, withered, stopped, kept)."""
    from biotopo.web.public_sandbox import is_public_demo_enabled

    if is_public_demo_enabled():
        return {"id": None, "plants": [], "growing": False, "on_screen": None}
    with _LOCK:
        return _told(_garden())


@router.post("/api/garden/sow", tags=["Ogród"])
def api_garden_sow(req: Optional[SowRequest] = None) -> Dict[str, Any]:
    """Four varieties of the body on the screen, from the same forces and supports, without an AI. From a plant of the garden they are its children; from any other body a new garden begins."""
    _not_in_the_demo()
    req, app = req or SowRequest(), _studio()
    with app.PIPELINE_LOCK:
        spec, mesh = _of_now(app)
        if req.seen is not None and req.seen != app.STATE.get("stl_url"):
            raise HTTPException(status_code=409, detail={"code": "other_project", "pl": "Na ekranie jest już inna bryła. Nic nie wysiałem.", "en": "The screen shows another body by now. Nothing was sown."})
        try:
            G.ask(spec)
        except G.NoGarden as exc:
            raise HTTPException(status_code=409, detail={"code": "no_garden", "pl": exc.pl, "en": exc.en}) from exc
        with _LOCK:
            garden, mark = _garden(), _mark(spec)
            here = _find(garden, mark) if garden else None
            if here is not None and here.get("genes"):
                mine = G.Genes(**here["genes"])
                _add(garden, [(kind, G.after_one(mine, genes)) for kind, genes in G.first_genes(spec, req.seed + here["n"])], [here["n"]])
            else:
                _STOP.set()                                          # whatever still grows in the old garden
                name = spec.project_name
                garden = {"id": uuid.uuid4().hex[:10], "name": name, "volume_mm3": float(abs(mesh.volume)), "plants": [{"n": 0, "kind": "root", "genes": G.Genes().as_dict(), "parents": [], "generation": 0, "state": "ready", "spec": spec.model_dump(mode="json")}]}
                _keep(garden, garden["plants"][0], spec, mesh)
                _shoot(app, (garden["id"], 0))
                _NOW.update(garden=garden, worker=None)
                _add(garden, G.first_genes(spec, req.seed), [0])
                _forget_old()
            _start(garden)
            return _told(garden)


@router.post("/api/garden/cross", tags=["Ogród"])
def api_garden_cross(req: CrossRequest) -> Dict[str, Any]:
    """Four children of two plants: one after each parent, one half-way, one with a jump of its own."""
    _not_in_the_demo()
    with _LOCK:
        garden = _asked(req.garden)
        known = {p["n"]: p for p in garden["plants"] if p.get("genes") and p["state"] == "ready"}
        if req.a == req.b or req.a not in known or req.b not in known:
            raise HTTPException(status_code=422, detail={"pl": "Do krzyżowania potrzebne są dwie różne odmiany, które już wyrosły.", "en": "Crossing needs two different plants that have already grown."})
        born = sum(1 for p in garden["plants"] if sorted(p["parents"]) == sorted([req.a, req.b]))
        _add(garden, G.cross(G.Genes(**known[req.a]["genes"]), G.Genes(**known[req.b]["genes"]), seed=1 + born), [req.a, req.b])
        _start(garden)
        return _told(garden)


@router.post("/api/garden/stop", tags=["Ogród"])
def api_garden_stop() -> Dict[str, Any]:
    """What has not grown yet stops; what has grown stays."""
    with _LOCK:
        garden = _garden()
        _STOP.set()
        for p in (garden or {}).get("plants", []):
            if p["state"] in ("waiting", "growing"):
                p["state"] = "stopped"
        return _told(garden)


@router.post("/api/garden/take", tags=["Ogród"])
def api_garden_take(req: PlantRequest) -> Dict[str, Any]:
    """The chosen plant becomes the body on the screen: built on the usual grid and fully checked. Plant 0 and kept bodies come back exactly as they were."""
    _not_in_the_demo()
    app = _studio()
    with _LOCK:
        garden = _asked(req.garden)
        if req.plant >= len(garden["plants"]) or garden["plants"][req.plant]["state"] not in ("ready", "kept"):
            raise HTTPException(status_code=422, detail={"pl": "Ta odmiana jeszcze nie wyrosła.", "en": "This plant has not grown yet."})
        plant = garden["plants"][req.plant]
    with app.PIPELINE_LOCK:
        with app.STATE_LOCK:
            spec, mesh = app.STATE["current_spec"].model_copy(deep=True), app.STATE.get("latest_mesh")
            ready = mesh is not None and (app.STATE.get("stage_status") or {}).get("mesh") == "ready" and spec.external_body is None
        with _LOCK:
            now = _find(garden, _mark(spec))
            if ready and now is None:                                # changed since: it gets a place of its own before it leaves the screen
                now = {"n": len(garden["plants"]), "kind": "kept", "genes": None, "parents": [], "generation": max(p["generation"] for p in garden["plants"]), "state": "kept", "spec": spec.model_dump(mode="json")}
                garden["plants"].append(now)
                _keep(garden, now, spec, mesh)
                _shoot(app, (garden["id"], now["n"]))
                _write(garden)
            shot = _SHOTS.get((garden["id"], req.plant))
        if shot is not None:
            app._rounds_restore(shot)
            with app.STATE_LOCK:
                app.STATE.update(shot["beside"])
        else:
            new = _spec_of(garden, plant)

            def build() -> Dict[str, Any]:
                return app._run_to_stage(app._settle_check(new, by_ai=True), target_stage=4, provider_label=f"Ogród: odmiana {plant['n']}", force_reset=False)

            _all_or_nothing(app, build)
            with app.STATE_LOCK:
                app.STATE["active_project_id"] = app.STATE["active_project_name"] = None      # saving it makes a new project: the saved one stays as it is
        return {**app._state_response(), "garden": _told(garden)}


@router.get("/api/garden/{gid}/{n}/body", tags=["Ogród"])
def api_garden_body(gid: str, n: int, request: Request) -> Response:
    """A plant for the scene, in the same form as /api/atlas/body."""
    path = _home() / Path(gid).name / f"{int(n)}.bin"
    if not path.is_file():
        raise HTTPException(status_code=404, detail={"pl": "Tej odmiany już nie ma.", "en": "This plant is gone."})
    return _binary(request, f"g{Path(gid).name}-{int(n)}", path.read_bytes())


@router.get("/api/garden/{gid}/{n}/picture.png", tags=["Ogród"])
def api_garden_picture(gid: str, n: int) -> FileResponse:
    path = _home() / Path(gid).name / f"{int(n)}.png"
    if not path.is_file():
        raise HTTPException(status_code=404, detail={"pl": "Tej odmiany już nie ma.", "en": "This plant is gone."})
    return FileResponse(path, headers={"Cache-Control": "max-age=86400"})

"""Gardener's Touch over HTTP: a touch of the body without an AI, and the way back.

The way back belongs to one body, not to a name: every step remembers the body it made (the mesh itself) and the form of the project from which that
body was built. When another project was opened, in this window or another one, or something was changed since, there is nothing to take back and the
program says so. A step is written down only when its body is built and checked: a build that failed or was stopped brings the former body back and
leaves the steps as they were. Idea and first version: Antigravity.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
import weakref
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from biotopo.models import BionicSpec, OrganicStroke
from biotopo.web.atlas import _studio

router = APIRouter()
MOST = 12
_SOFT = ("joint_blend_mm", "organic_blend_radius", "mattheck_bio_fillet")      # what `touch` changes beside the parts
_LOCK, _PAST = threading.Lock(), []                                  # type: ignore[var-annotated]
OTHER = {"code": "other_project", "pl": "Na ekranie jest już inna bryła niż ta, której dotknąłeś. Nic nie zmieniłem.", "en": "The screen shows another body than the one you touched. Nothing was changed."}
NOTHING = {"code": "nothing_to_undo", "pl": "Nie ma czego cofnąć: ta bryła nie pochodzi z dotyku.", "en": "There is nothing to undo: this body did not come from a touch."}


def _form(spec: BionicSpec) -> Dict[str, Any]:
    d = spec.model_dump(mode="json", include={"strokes": True, "bionic": set(_SOFT)})
    return {"strokes": d["strokes"], "soft": {k: d["bionic"].get(k) for k in _SOFT}}


def _mark(form: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(form, sort_keys=True).encode()).hexdigest()


def _steps(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The steps that lead to the body on the screen; empty when it is another body, or the project has moved on (caller holds STATE_LOCK)."""
    mesh = state.get("latest_mesh")
    with _LOCK:
        if not _PAST or mesh is None or _PAST[-1]["body"]() is not mesh or (state.get("stage_status") or {}).get("mesh") != "ready" or _PAST[-1]["after"] != _mark(_form(state["current_spec"])):
            return []
        return list(_PAST)


def _put_back(spec: BionicSpec, form: Dict[str, Any]) -> BionicSpec:
    """The project of now with its form from before the touch: its name, forces and settings stay."""
    out = spec.model_copy(deep=True)
    out.strokes = [OrganicStroke.model_validate(q) for q in form["strokes"]]
    for k, v in form["soft"].items():
        setattr(out.bionic, k, v)
    return out


def _all_or_nothing(app: Any, work: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    """Whatever stops the work, also in the middle of the check, the body from before comes back (caller holds PIPELINE_LOCK)."""
    shot = app._rounds_snapshot()
    with app.STATE_LOCK:
        beside = {k: app.STATE.get(k) for k in ("last_provider", "ai_warning", "ai_fallback", "split_settings")}
    try:
        return work()
    except BaseException:
        app._rounds_restore(shot)
        with app.STATE_LOCK:
            app.STATE.update(beside)
        raise
    finally:
        shutil.rmtree(shot["folder"], ignore_errors=True)


class TouchRequest(BaseModel):
    action: Literal["grow", "slim", "soften", "undo"]
    at_mm: Optional[Tuple[float, float, float]] = None
    with_twins: bool = True
    strength: float = Field(default=1.0, ge=0.25, le=2.0)
    seen: Optional[str] = Field(default=None, description="`stl_url` of the body the user looks at; when the program has another one, the answer is 409 and nothing changes")


@router.get("/api/atlas/touch", tags=["Atlas"])
def api_atlas_touch_about() -> Dict[str, Any]:
    """Which touches of the body on the screen can be taken back, and which of its parts are twins."""
    from biotopo.engine.touch import twin_names

    app = _studio()
    with app.STATE_LOCK:
        undo, spec, url = len(_steps(app.STATE)), app.STATE["current_spec"], app.STATE.get("stl_url")
    return {"body": url, "undo": undo, "twins": twin_names(spec)}


@router.post("/api/atlas/touch", tags=["Atlas"])
def api_atlas_touch(req: TouchRequest) -> Dict[str, Any]:
    """Thickens, slims or softens the touched part without an AI, builds the body and checks it as always; `undo` takes the last touch back."""
    from biotopo.engine.touch import TouchLimitError, apply_touch

    if req.action in ("grow", "slim") and req.at_mm is None:
        raise HTTPException(status_code=422, detail={"pl": "Wskaż miejsce na bryle.", "en": "Point to a spot on the body."})
    app = _studio()

    def build(spec: BionicSpec) -> Dict[str, Any]:
        return app._run_to_stage(app._settle_check(spec, by_ai=True), target_stage=4, provider_label="Atlas", force_reset=False)

    with app.PIPELINE_LOCK:                                          # read, built and written down in one go: another window waits for its turn
        with app.STATE_LOCK:
            spec, mesh, url = app.STATE["current_spec"].model_copy(deep=True), app.STATE.get("latest_mesh"), app.STATE.get("stl_url")
            steps = _steps(app.STATE)
        if req.seen is not None and req.seen != url:
            raise HTTPException(status_code=409, detail=OTHER)
        if req.action == "undo":
            if not steps:
                raise HTTPException(status_code=409, detail=NOTHING)
            new, told = _put_back(spec, steps[-1]["before"]), {"action": "undo", "pl": "Przywrócono kształt sprzed ostatniego dotyku.", "en": "Restored the shape from before the last touch."}
            left = steps[:-1]
        else:
            try:
                new, told = apply_touch(spec, req.at_mm or (0.0, 0.0, 0.0), req.action, with_twins=req.with_twins, strength=req.strength, bounds=mesh.bounds if mesh is not None and len(getattr(mesh, "faces", ())) else None)
            except TouchLimitError as exc:
                raise HTTPException(status_code=409, detail={"pl": exc.pl, "en": exc.en}) from exc
            left = [*steps, {"before": _form(spec), "after": "", "body": None}][-MOST:]
        state = _all_or_nothing(app, lambda: build(new))
        with app.STATE_LOCK, _LOCK:
            if left:                                                 # the last step now leads to this very body
                left[-1] = {**left[-1], "after": _mark(_form(app.STATE["current_spec"])), "body": weakref.ref(app.STATE["latest_mesh"])}
            _PAST[:] = left
    return {**state, "touched": told, "touch_undo_count": len(left)}

"""The corrections of the critic as buttons: one of them or all, carried out by the program on the newest project, without an AI and without a loop."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from biotopo.engine import mending
from biotopo.models import BionicSpec
from biotopo.web.atlas import _studio
from biotopo.web.atlas_touch import OTHER, _all_or_nothing

router = APIRouter()


class MendRequest(BaseModel):
    fixes: List[Dict[str, Any]] = Field(description="Actions as the critic gives them: {do, part, numbers, why}; see biotopo/engine/mending.py")
    try_only: bool = Field(default=False, description="Only say what each action would do and which cannot be done; nothing changes")
    seen: Optional[str] = Field(default=None, description="`stl_url` of the body the user looks at; when the program has another one, the answer is 409 and nothing changes")


def _planned(row: Dict[str, Any], possible: bool) -> Dict[str, Any]:
    """The sentence of a button: what will be done, not what was done."""
    out = {**row, "possible": possible}
    if possible and row["do"] in mending._WORDS and row["do"] != "soften":
        for lang, head in zip(("pl", "en"), mending._WORDS[row["do"]]):
            out[lang] = f"{head}: {row[lang].split(': ', 1)[-1]}"
    return out


def _carried_out(app: Any, spec: BionicSpec, fixes: List[Dict[str, Any]]) -> Dict[str, Any]:
    from biotopo.ai.validator import validate_bionic_spec
    from biotopo.engine.rounds import given_sizes

    with app.STATE_LOCK:
        built = (app.STATE.get("stage_status") or {}).get("mesh") == "ready"
        mesh, fc = (app.STATE.get("latest_mesh"), (app.STATE.get("solver_meta") or {}).get("final_check")) if built else (None, None)
    bounds = mesh.bounds if mesh is not None and len(getattr(mesh, "faces", ())) else None
    return mending.carry_out(spec, fixes, fc, None, bounds, given_sizes(spec, app._rounds_words()), valid=lambda q: len(validate_bionic_spec(q)["errors"]))


@router.post("/api/ai/mend", tags=["AI & Media"])
def api_mend(req: MendRequest) -> Dict[str, Any]:
    """Carries out exact corrections of named parts, builds the body and checks it as always. Everything else in the project stays to the letter."""
    app = _studio()
    if not mending.clean(req.fixes):
        raise HTTPException(status_code=422, detail={"code": "no_fixes", "pl": "Na liście nie ma poprawki, którą program rozumie.", "en": "There is no correction on the list that the program understands."})
    start = app._project_now()
    with app.STATE_LOCK:
        url = app.STATE.get("stl_url")
    if req.seen is not None and req.seen != url:
        raise HTTPException(status_code=409, detail=OTHER)
    if req.try_only:
        got = _carried_out(app, start["spec"], req.fixes)
        return {"rows": sorted([*(_planned(r, True) for r in got["done"]), *(_planned(r, False) for r in got["skipped"])], key=lambda r: r["n"])}
    told: Dict[str, Any] = {}

    def make(project: BionicSpec) -> BionicSpec:
        with app.STATE_LOCK:                                         # the list speaks of the body the user saw: 30% of a part that got thinner while this waited would be taken twice
            if req.seen is not None and req.seen != app.STATE.get("stl_url"):
                raise HTTPException(status_code=409, detail=OTHER)
        got = _carried_out(app, project, req.fixes)
        if not got["done"]:
            raise HTTPException(status_code=409, detail={"code": "nothing_done", "pl": " ".join(f"{r['pl'][0].upper()}{r['pl'][1:]}." for r in got["skipped"]), "en": " ".join(f"{r['en'][0].upper()}{r['en'][1:]}." for r in got["skipped"])})
        told.update(done=got["done"], skipped=got["skipped"], said=mending.in_one_sentence(got["done"]))
        return app._settle_check(got["spec"], by_ai=True)

    state = app._on_newest(make, lambda project: _all_or_nothing(app, lambda: app._run_to_stage(project, target_stage=4, provider_label="Atlas", force_reset=False, same_project=True)), start)
    return {**state, "mended": told}

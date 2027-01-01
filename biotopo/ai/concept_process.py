"""Gates of the design procedure (`design_knowledge.PROCESS`) for any agent, and the dossier they leave behind.

A gate looks at a proof, never at an assurance: forces that must balance, pictures that must exist and differ, masses
that must agree with the body, and a check result that only the program itself can record. A step may be skipped, but
with a reason that stays visible on the concept card. The dossier is a folder: `concept.json` plus the files.

What a gate cannot know it does not claim: it sees that three pictures differ, not that the three ideas are good.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple, Union

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from biotopo.ai.design_knowledge import CRITERIA, PROCESS, Step
from biotopo.notices import pl_num

Vec3 = Tuple[float, float, float]
SCHEMA = "biotopo.concept.v1"
CARD_FILES = ("karta-koncepcji.html", "karta-koncepcji.json")
MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
MAX_IMAGES = 60                               # per concept
FORCE_TOLERANCE = 0.03                       # of the sum of all force magnitudes
MASS_TOLERANCE = 0.15
LOAD_TOLERANCE = 0.10
SIMPLE_SIZE_MM, SIMPLE_LOAD_N = 2000.0, 5000.0   # above: the short procedure gets a remark on the card
_STEPS: Dict[str, Step] = {s.id: s for s in PROCESS}


class ConceptError(ValueError):
    def __init__(self, pl: str, en: str, missing: bool = False) -> None:
        super().__init__(f"{pl} / {en}")
        self.pl, self.en, self.missing = pl, en, missing


# ------------------------------------------------------------------------------------------- what an agent sends
class Text(BaseModel):
    """Words for people. A plain string is taken as Polish or English by its letters; the card needs both."""

    model_config = ConfigDict(extra="forbid")
    pl: str = Field(default="", max_length=3000)
    en: str = Field(default="", max_length=3000)

    @model_validator(mode="before")
    @classmethod
    def _plain(cls, v: Any) -> Any:
        if isinstance(v, str):
            from biotopo.ai.design_knowledge import guess_lang

            return {guess_lang(v): v}
        return v

    @model_validator(mode="after")
    def _not_empty(self) -> "Text":
        if not (self.pl.strip() or self.en.strip()):
            raise ValueError("pusty tekst / empty text")
        return self


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Quantity(_In):
    """A number with its origin. 'agent' = computed by the agent, 'estimate' = a guess or an indicator; the program's own numbers come only from the program."""

    label: Text
    value: float
    unit: str = Field(max_length=20)
    source: Literal["agent", "estimate"]
    how: Text = Field(description="Method, model or assumption behind the number")


class Force(_In):
    name: Text
    force_n: Vec3 = Field(description="On the body [N], Z up; gravity loads point down (negative z)")
    at_mm: Optional[Vec3] = Field(default=None, description="Point of action; give it for every load and support to have the moments checked, too")
    moment_nmm: Vec3 = (0.0, 0.0, 0.0)


class ForcesStep(_In):
    loads: List[Force] = Field(min_length=1, max_length=60)
    reactions: List[Force] = Field(min_length=1, max_length=60, description="Forces of the supports on the body")
    load_path: Text
    worst_cases: List[Text] = Field(default_factory=list, max_length=20, description="Half span, one side, point load, no load ...")
    should_win: Text = Field(description="Where the design should beat the ordinary solution")


class Variant(_In):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,20}$")
    name: Text
    principle: Text = Field(description="The principle (from nature or statics) that makes it different")
    idea: Text
    image: str = Field(description="Name of an attached PNG / JPG / WebP file")
    numbers: List[Quantity] = Field(min_length=1, max_length=12)


class VariantsStep(_In):
    variants: List[Variant] = Field(min_length=1, max_length=8)


class ChoiceStep(_In):
    chosen: str
    reason: Text
    scores: Dict[str, Dict[str, int]] = Field(description="{variant id: {criterion: 1..5}}")
    rejected: Dict[str, Text] = Field(default_factory=dict, description="{variant id: why not}")


class ElementRow(_In):
    name: Text
    count: int = Field(default=1, ge=1, le=100_000)
    mass_kg: float = Field(gt=0.0, description="Mass of one element")
    size_mm: Vec3

    @model_validator(mode="after")
    def _real_size(self) -> "ElementRow":
        if min(self.size_mm) <= 0.0:
            raise ValueError("wymiary muszą być większe od zera / sizes must be greater than zero")
        return self


class DevelopmentStep(_In):
    one_piece: bool = Field(default=False, description="True = no elements, joints or assembly; then only `why` is needed")
    why: Optional[Text] = None
    elements: List[ElementRow] = Field(default_factory=list, max_length=60)
    joints: Optional[Text] = None
    assembly: List[Text] = Field(default_factory=list, max_length=30)
    mass_outside_body_kg: float = Field(default=0.0, ge=0.0, description="Mass of listed things that are not in the checked body (bolts, tendons)")
    image: str = ""


class CheckStep(_In):
    load_difference: Optional[Text] = Field(default=None, description="Needed when the checked loads differ from step 1 by more than 10%")
    own_numbers: List[Quantity] = Field(default_factory=list, max_length=40, description="What you computed outside the program (tendons, joints, second FEM)")


class ComparisonRow(_In):
    label: Text
    unit: str = Field(max_length=20)
    concept: Union[float, str] = Field(description="A number, or 'biotop:<key>' for a number of the finished-body check; the keys are in `checked.numbers` after the step 'check'")
    concept_source: Literal["agent", "estimate"] = "agent"
    classic: float
    classic_source: Literal["agent", "estimate"]
    better: Literal["lower", "higher", "none"] = "lower"


class Comparison(_In):
    classic_name: Text
    assumptions: Text = Field(description="Same task, span and load? Sizes and indicators taken for the ordinary solution")
    rows: List[ComparisonRow] = Field(min_length=1, max_length=20)
    classic_wins: Text = Field(description="Where the ordinary solution is better")


class CardStep(_In):
    title: Text
    idea: Text = Field(description="One sentence")
    image: str = Field(default="", description="Attached picture; empty = the last view captured from the BioTop screen, else the program's own render")
    horizon: Literal["today", "future"] = Field(default="today", description="'today' = can be made now; 'future' = needs technology that does not exist yet")
    comparison: Optional[Comparison] = None
    no_comparison_reason: Optional[Text] = None
    risks: List[Text] = Field(min_length=1, max_length=20, description="Different risks in words: at least 3 in the full procedure, 1 in the simple one")
    engineer_checks: List[Text] = Field(default_factory=list, max_length=30, description="Added to the list the program makes itself")


MODELS: Dict[str, Any] = {"forces": ForcesStep, "variants": VariantsStep, "choice": ChoiceStep, "development": DevelopmentStep, "check": CheckStep, "card": CardStep}


# ------------------------------------------------------------------------------------------- dossier on disk
def steps_of(scope: str) -> List[Step]:
    return [s for s in PROCESS if scope != "simple" or s.simple]


def start(folder: Path, title: Any, scope: str = "full", author: str = "", now: Optional[float] = None) -> Dict[str, Any]:
    if scope not in ("full", "simple"):
        raise ConceptError("scope to 'full' albo 'simple'.", "scope is 'full' or 'simple'.")
    try:
        name = Text.model_validate(title).model_dump()
    except ValidationError as exc:
        raise ConceptError("Podaj tytuł koncepcji.", "Give the concept a title.") from exc
    slug = re.sub(r"[^a-z0-9]+", "-", (name["en"] or name["pl"]).lower().translate(str.maketrans("ąćęłńóśźż", "acelnoszz"))).strip("-")[:32] or "koncepcja"
    dossier = {"schema": SCHEMA, "id": f"{slug}-{uuid.uuid4().hex[:8]}", "title": name, "scope": scope, "author": str(author)[:80],
               "created_at": time.strftime("%Y-%m-%d %H:%M", time.localtime(now)), "steps": {}, "files": {}}
    save(folder, dossier)
    return dossier


def concept_dir(folder: Path, ident: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]{3,64}", str(ident)):
        raise ConceptError("Niepoprawny identyfikator koncepcji.", "Invalid concept identifier.")
    return folder / ident


def load(folder: Path, ident: str) -> Dict[str, Any]:
    src = concept_dir(folder, ident) / "concept.json"
    if not src.is_file():
        raise ConceptError("Nie ma takiej koncepcji.", "There is no such concept.", missing=True)
    return json.loads(src.read_text(encoding="utf-8"))


def save(folder: Path, dossier: Dict[str, Any]) -> None:
    d = concept_dir(folder, dossier["id"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".concept.{uuid.uuid4().hex[:8]}.tmp"
    tmp.write_text(json.dumps(dossier, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")
    os.replace(tmp, d / "concept.json")


def add_image(folder: Path, dossier: Dict[str, Any], name: str, data: bytes, origin: str = "agent") -> Dict[str, Any]:
    """Keep a picture of the dossier: re-encoded, so nothing but pixels goes into the card."""
    from PIL import Image

    bad = ConceptError(f"Plik „{name}” nie jest obrazem PNG, JPG ani WebP o boku co najmniej 200 px.", f"The file “{name}” is not a PNG, JPG or WebP picture of at least 200 px a side.")
    if len(str(name)) > 160 or (str(name) not in dossier["files"] and len(dossier["files"]) >= MAX_IMAGES):
        raise ConceptError(f"Za długa nazwa pliku albo więcej niż {MAX_IMAGES} obrazów w koncepcji.", f"The file name is too long or the concept has more than {MAX_IMAGES} pictures.")
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ConceptError(f"Obraz „{name}” jest pusty albo większy niż 12 MB.", f"The picture “{name}” is empty or larger than 12 MB.")
    try:
        im = Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP"))
        if im.width * im.height > MAX_IMAGE_PIXELS or min(im.size) < 200:
            raise bad
        im = im.convert("RGBA")
        flat = Image.new("RGB", im.size, (255, 255, 255))
        flat.paste(im, mask=im.getchannel("A"))
        flat.thumbnail((1920, 1920))
    except ConceptError:
        raise
    except Exception as exc:
        raise bad from exc
    if float(np.asarray(flat.convert("L"), dtype=float).std()) < 1.0:
        raise ConceptError(f"Obraz „{name}” jest pusty: ma jeden kolor.", f"The picture “{name}” is blank: it has a single colour.")
    small = np.asarray(flat.convert("L").resize((32, 32)), dtype=float)
    digest = hashlib.sha256(data).hexdigest()
    dst = concept_dir(folder, dossier["id"]) / f"{digest[:16]}.jpg"
    flat.save(dst, quality=88)
    row = {"file": dst.name, "sha256": digest, "origin": origin, "size": list(flat.size), "thumb": [int(v) for v in small.ravel()]}
    dossier["files"][str(name)] = row
    return row


# ------------------------------------------------------------------------------------------- gates
Problem = Dict[str, str]


def _p(pl: str, en: str) -> Problem:
    return {"pl": pl, "en": en}


def _gate_forces(s: ForcesStep, dossier: Dict[str, Any], _state: Dict[str, Any]) -> Tuple[List[Problem], Dict[str, Any]]:
    rows = s.loads + s.reactions
    f, couple = np.array([r.force_n for r in rows], dtype=float), np.array([r.moment_nmm for r in rows], dtype=float)
    acts = (np.linalg.norm(f, axis=1) > 0.0) | (np.linalg.norm(couple, axis=1) > 0.0)
    if not acts[: len(s.loads)].any():
        return [_p("Obciążenia są zerowe.", "The loads are zero.")], {}
    size = float(np.linalg.norm(f, axis=1).sum())
    out: List[Problem] = []
    rest = f.sum(0)
    if float(np.linalg.norm(rest)) > FORCE_TOLERANCE * size:
        t = ", ".join(f"{v:.4g}" for v in rest)
        out.append(_p(f"Siły się nie równoważą: suma obciążeń i reakcji to [{pl_num(t)}] N, a powinna być zero. Reakcje mają zwrot przeciwny do obciążeń.",
                      f"The forces do not balance: loads and reactions sum to [{t}] N instead of zero. Reactions point against the loads."))
    loads = f[: len(s.loads)]
    proof: Dict[str, Any] = {"load_n": round(float(np.linalg.norm(loads.sum(0))), 3), "load_vec_n": [round(float(v), 3) for v in loads.sum(0)],
                             "load_sum_n": round(float(np.linalg.norm(loads, axis=1).sum()), 3),
                             "load_abs_n": [round(float(v), 3) for v in np.abs(loads).sum(0)], "load_moment": bool(couple[: len(s.loads)].any()), "rest_n": [round(float(v), 3) for v in rest], "moments": "not_given"}
    forces_at = [r.at_mm for r, q in zip(rows, f) if np.linalg.norm(q) > 0.0]
    if all(p is not None for p in forces_at):
        # about the middle of the points weighted by the forces: a (nearly) zero force far away must not widen the tolerance
        at = np.array([r.at_mm if r.at_mm is not None else (0.0, 0.0, 0.0) for r in rows], dtype=float)
        weight = np.linalg.norm(f, axis=1)
        mid = (at * weight[:, None]).sum(0) / size if size > 0.0 else np.zeros(3)
        turn = np.cross(at - mid, f)
        m = turn.sum(0) + couple.sum(0)
        scale = float(np.linalg.norm(turn, axis=1).sum() + np.linalg.norm(couple, axis=1).sum())
        proof.update(moments="balanced", rest_moment_nmm=[round(float(v), 1) for v in m])
        if float(np.linalg.norm(m)) > FORCE_TOLERANCE * scale + 1e-6 * size:
            proof["moments"] = "unbalanced"
            t = ", ".join(f"{v / 1000.0:.4g}" for v in m)
            out.append(_p(f"Momenty się nie równoważą: zostaje [{pl_num(t)}] N·m. Sprawdź punkty przyłożenia albo podaj moment utwierdzenia (moment_nmm).",
                          f"The moments do not balance: [{t}] N·m is left. Check the points of action or give the fixing moment (moment_nmm)."))
    elif any(p is not None for p in forces_at) or couple.any():
        out.append(_p("Punkt przyłożenia (at_mm) mają tylko niektóre siły. Podaj go dla wszystkich, wtedy program sprawdzi momenty.",
                      "Only some forces have a point of action (at_mm). Give it for all of them, so that the moments can be checked."))
    if dossier["scope"] == "full" and not s.worst_cases:
        out.append(_p("Podaj co najmniej jeden najgorszy układ obciążenia: połowa, jedna strona, siła skupiona albo brak obciążenia.",
                      "Give at least one worst load arrangement: half, one side, a point load or no load."))
    return out, proof


def _same_picture(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    if a["sha256"] == b["sha256"]:
        return True
    x, y = (np.asarray(q["thumb"], dtype=float) - np.mean(q["thumb"]) for q in (a, b))
    n = float(np.linalg.norm(x) * np.linalg.norm(y))
    return n <= 0.0 or float(x @ y) / n > 0.985


def _gate_variants(s: VariantsStep, dossier: Dict[str, Any], _state: Dict[str, Any]) -> Tuple[List[Problem], Dict[str, Any]]:
    out: List[Problem] = []
    if len(s.variants) < 3:
        out.append(_p(f"Są {len(s.variants)} formy, a potrzeba co najmniej trzech. Możesz pominąć ten krok, ale jawnie, z powodem (skip).",
                      f"There are {len(s.variants)} forms and at least three are needed. You may skip this step, but openly, with a reason (skip)."))
    if len({v.id for v in s.variants}) < len(s.variants):
        out.append(_p("Dwie formy mają to samo id.", "Two forms have the same id."))
    files = dossier["files"]
    for v in s.variants:
        if v.image not in files:
            out.append(_p(f"Forma {v.id}: brak załączonego obrazu „{v.image}”.", f"Form {v.id}: the picture “{v.image}” is not attached."))
    have = [v for v in s.variants if v.image in files]
    for i, a in enumerate(have):
        for b in have[i + 1:]:
            if _same_picture(files[a.image], files[b.image]):
                out.append(_p(f"Obrazy form {a.id} i {b.id} są prawie takie same. Pokaż formy, które naprawdę się różnią.",
                              f"The pictures of forms {a.id} and {b.id} are almost the same. Show forms that really differ."))
    # the card shows the pictures that passed here, even if a file of the same name is sent again later
    return out, {"forms": len(s.variants), "images": {v.id: files[v.image]["file"] for v in have}}


def _gate_choice(s: ChoiceStep, dossier: Dict[str, Any], _state: Dict[str, Any]) -> Tuple[List[Problem], Dict[str, Any]]:
    step = dossier["steps"].get("variants") or {}
    ids = [v["id"] for v in (step.get("data") or {}).get("variants", [])]
    if not ids:
        return [_p("Nie ma form do wyboru: krok „variants” jest pominięty. Pomiń też „choice”.", "There are no forms to choose from: the step “variants” was skipped. Skip “choice”, too.")], {}
    out: List[Problem] = []
    if s.chosen not in ids:
        out.append(_p(f"Nie ma formy „{s.chosen}”. Są: {', '.join(ids)}.", f"There is no form “{s.chosen}”. There are: {', '.join(ids)}."))
    want = [c for c, _t in CRITERIA]
    for i in ids:
        row = s.scores.get(i) or {}
        gaps = [c for c in want if not (isinstance(row.get(c), int) and 1 <= row[c] <= 5)]
        if gaps:
            out.append(_p(f"Forma {i}: brak oceny 1–5 w kolumnach {', '.join(gaps)}.", f"Form {i}: no mark 1–5 in the columns {', '.join(gaps)}."))
        if i != s.chosen and i not in s.rejected:
            out.append(_p(f"Napisz, dlaczego odpadła forma {i} (rejected).", f"Write why form {i} was rejected."))
    if len(ids) > 1 and not out and len({tuple(s.scores[i][c] for c in want) for i in ids}) == 1:
        out.append(_p("Wszystkie formy mają te same oceny, więc niczego nie rozstrzygają.", "All forms have the same marks, so the marks decide nothing."))
    return out, {} if out else {"totals": {i: sum(s.scores[i][c] for c in want) for i in ids}}


def _gate_development(s: DevelopmentStep, dossier: Dict[str, Any], state: Dict[str, Any]) -> Tuple[List[Problem], Dict[str, Any]]:
    if s.one_piece and (s.elements or s.assembly or s.joints):
        return [_p("Podano one_piece = true i jednocześnie elementy, styki albo montaż. Wybierz jedno.", "one_piece = true was given together with elements, joints or assembly. Choose one.")], {}
    if s.one_piece:
        return ([] if s.why else [_p("Napisz w polu why, dlaczego jeden kawałek wystarcza.", "Write in `why` why one piece is enough.")]), {"one_piece": True}
    out: List[Problem] = []
    if not s.elements:
        out.append(_p("Podaj listę elementów z masą i wymiarami albo one_piece = true.", "Give the list of elements with mass and size, or one_piece = true."))
    if not s.joints:
        out.append(_p("Opisz styki.", "Describe the joints."))
    if len(s.assembly) < 2:
        out.append(_p("Podaj kolejność montażu: co najmniej dwa kroki.", "Give the order of assembly: at least two steps."))
    if s.image and s.image not in dossier["files"]:
        out.append(_p(f"Brak załączonego obrazu „{s.image}”.", f"The picture “{s.image}” is not attached."))
    total = sum(e.mass_kg * e.count for e in s.elements)
    if s.elements and s.mass_outside_body_kg > total:
        out.append(_p("Masa rzeczy spoza bryły (mass_outside_body_kg) jest większa niż masa całej listy.", "The mass outside the body (mass_outside_body_kg) is larger than the mass of the whole list."))
    return out, {"element_count": sum(e.count for e in s.elements), "mass_kg": round(total, 3), "heaviest_kg": max((e.mass_kg for e in s.elements), default=0.0)}


def body_facts(state: Dict[str, Any]) -> Dict[str, Any]:
    """Numbers of the finished-body check as the program recorded them: {key: {label, value, unit}} for the card and `biotop:<key>`."""
    fc = state.get("final_check") or {}
    rows: Dict[str, Dict[str, Any]] = {}

    def add(key: str, pl: str, en: str, value: Any, unit: str) -> None:
        if value is not None and math.isfinite(float(value)):
            rows[key] = {"label": {"pl": pl, "en": en}, "value": float(value), "unit": unit}

    mass = fc.get("real_mass_kg") if fc.get("real_mass_kg") is not None else (float(fc["voxel_mass_g"]) / 1000.0 if fc.get("voxel_mass_g") is not None else None)
    add("mass_kg", "masa", "mass", mass, "kg")
    add("volume_m3", "objętość materiału", "volume of material", state.get("volume_m3"), "m³")
    add("safety_factor", "zapas (wymagany podany w werdykcie)", "safety factor (target in the verdict)", fc.get("sf_p98"), "×")
    add("weakest_spot_factor", "zapas w najsłabszym miejscu", "factor at the weakest spot", min((float(v) for v in (fc.get("sf_max_excl"), (fc.get("spot") or {}).get("factor")) if v is not None), default=None), "×")
    d = fc.get("deflection") or {}
    add("deflection_mm", "największe ugięcie", "largest deflection", d.get("max_mm"), "mm")
    modes = (fc.get("modal") or {}).get("modes") or []
    add("first_frequency_hz", "pierwsza częstotliwość drgań", "first natural frequency", modes[0]["f_hz"] if modes else None, "Hz")
    add("tension_mpa", "największe rozciąganie", "largest tension", (fc.get("tension") or {}).get("max_mpa"), "MPa")
    add("buckling_factor", "zapas na wyboczenie", "buckling factor", (fc.get("buckling") or {}).get("lambda_crit"), "×")
    return rows


def _checked_load(fc: Dict[str, Any]) -> Tuple[np.ndarray, np.ndarray]:
    """Sum of the checked loads as a vector and the sums of their sizes along each axis [N]."""
    f = np.array([r.get("force_n") or [0, 0, 0] for r in fc.get("loads") or []] or [[0, 0, 0]], dtype=float)
    return f.sum(0), np.abs(f).sum(0)


def _gate_check(s: CheckStep, dossier: Dict[str, Any], state: Dict[str, Any]) -> Tuple[List[Problem], Dict[str, Any]]:
    fc = state.get("final_check") or {}
    if not fc or fc.get("error") or not (fc.get("verdict") or {}).get("status") or fc["verdict"]["status"] == "error":
        why = (fc.get("verdict") or {}) if fc else {}
        return [_p("Program nie ma wyniku kontroli tej bryły. Zbuduj ją albo wczytaj i uruchom kontrolę gotowej bryły." + (f" Teraz: {why.get('pl')}" if why.get("pl") else ""),
                   "The program has no check result for this body. Build or import it and run the finished-body check." + (f" Now: {why.get('en')}" if why.get("en") else ""))], {}
    out: List[Problem] = []
    if s.load_difference and not _says_something(s.load_difference):
        out.append(_p("Wyjaśnij różnicę obciążeń słowami (load_difference): trafi na kartę.", "Explain the difference in loads in words (load_difference): it goes on the card."))
    first = (dossier["steps"].get("forces") or {}).get("proof") or {}
    vec, used_abs = _checked_load(fc)
    used, planned = float(np.linalg.norm(vec)), float(first.get("load_n") or 0.0)
    size = float(first.get("load_sum_n") or planned)
    # direction counts, not only size; loads that cancel out are compared by the sum of their magnitudes
    plan = np.array(first.get("load_vec_n") or [0.0, 0.0, -planned], dtype=float)
    differs = bool(first) and (float(np.linalg.norm(vec - plan)) > LOAD_TOLERANCE * size
                               or (planned < LOAD_TOLERANCE * size and float(np.linalg.norm(used_abs - np.array(first.get("load_abs_n") or used_abs))) > LOAD_TOLERANCE * size)
                               or bool(first.get("load_moment")))        # the check knows forces only: a load given as a moment has to be explained
    if differs and not s.load_difference:
        a, b = (", ".join(f"{v:.4g}" for v in q) for q in (vec, plan))
        out.append(_p(f"Kontrola policzyła obciążenie [{pl_num(a)}] N, a w kroku 1 jest [{pl_num(b)}] N. Popraw obciążenia i powtórz kontrolę albo wyjaśnij różnicę (load_difference).",
                      f"The check used a load of [{a}] N, while step 1 says [{b}] N. Correct the loads and check again, or explain the difference (load_difference)."))
    proof = {
        "body": state.get("body_mark"), "body_source": state.get("body_source"), "verdict": fc["verdict"], "facts": body_facts(state), "load_n": round(used, 2),
        "loads_differ_from_step_1": bool(differs), "size_mm": state.get("size_mm"), "material": state.get("material"), "material_name": state.get("material_name"),
        "notices": [n for n in state.get("notices") or [] if n.get("level") != "info"], "h_mm": fc.get("h_mm"), "elements": fc.get("elements"),
        "load_cases": [c.get("name") for c in fc.get("load_cases") or []], "tension": fc.get("tension"), "program_version": state.get("program_version"),
    }
    return out, proof


def _unit(u: str) -> str:
    """Plain spelling of a unit; a factor may be written as nothing, a dash, x or ×."""
    u = u.strip().lower().replace("³", "3").replace("²", "2").replace("^", "")
    return "" if u in ("-", "–", "—", "x", "×", "1") else u


def _gate_card(s: CardStep, dossier: Dict[str, Any], state: Dict[str, Any]) -> Tuple[List[Problem], Dict[str, Any]]:
    out: List[Problem] = []
    check = (dossier["steps"].get("check") or {}).get("proof") or {}
    if check and state.get("body_mark") and check.get("body") != state["body_mark"]:
        out.append(_p("Bryła w programie jest inna niż ta, którą sprawdzono w kroku „check”. Powtórz kontrolę i krok „check”.",
                      "The body in the program is not the one checked in the step “check”. Repeat the check and the step."))
    if s.image and s.image not in dossier["files"]:
        out.append(_p(f"Brak załączonego obrazu „{s.image}”.", f"The picture “{s.image}” is not attached."))
    if s.comparison is None and not s.no_comparison_reason:
        out.append(_p("Porównaj koncepcję ze zwykłym rozwiązaniem albo napisz, dlaczego się nie da (no_comparison_reason).",
                      "Compare the concept with an ordinary solution or write why it cannot be done (no_comparison_reason)."))
    facts = check.get("facts") or {}
    for r in (s.comparison.rows if s.comparison else ()):
        if isinstance(r.concept, str) and not (r.concept.startswith("biotop:") and r.concept.removeprefix("biotop:") in facts):
            out.append(_p(f"Kontrola nie ma liczby „{r.concept}”. Są: {', '.join('biotop:' + k for k in facts) or 'żadne'}.",
                          f"The check has no number “{r.concept}”. There are: {', '.join('biotop:' + k for k in facts) or 'none'}."))
        elif isinstance(r.concept, str) and _unit(r.unit) != _unit(facts[r.concept.removeprefix("biotop:")]["unit"]):
            u = facts[r.concept.removeprefix("biotop:")]["unit"]
            out.append(_p(f"Liczba „{r.concept}” jest w jednostce {u}, a wiersz porównania ma {r.unit}. Podaj wartość zwykłego rozwiązania w {u}.",
                          f"The number “{r.concept}” is in {u}, while the row of the comparison is in {r.unit}. Give the ordinary solution in {u}."))
    if s.comparison is None and s.no_comparison_reason and not _says_something(s.no_comparison_reason):
        out.append(_p("Podaj prawdziwy powód braku porównania: trafi na kartę.", "Give a real reason for the missing comparison: it goes on the card."))
    risks = {re.sub(r"\W+", "", (t.pl or t.en).lower()) for t in s.risks if _says_something(t)}
    want = 3 if dossier["scope"] == "full" else 1
    if len(risks) < want:
        out.append(_p(f"Podaj co najmniej {want} różne ryzyka, każde własnymi słowami." if want > 1 else "Opisz ryzyko słowami.", f"Give at least {want} different risks, each in words." if want > 1 else "Describe the risk in words."))
    sentences = [t for t in (s.idea.pl, s.idea.en) if re.search(r"[.!?]\s+[^\W\d_a-ząćęłńóśźż]", t.strip())]
    if sentences:
        out.append(_p("Idea ma być jednym zdaniem.", "The idea must be one sentence."))
    return out, {}


def _says_something(t: Text, least: int = 12) -> bool:
    """At least `least` letters or digits: dots and invisible characters are not a reason. It says nothing about quality."""
    return max(sum(c.isalnum() for c in v) for v in (t.pl, t.en)) >= least


# a step done again (or skipped now) takes back what was built on it
_BUILT_ON = {"forces": ("check", "card"), "variants": ("choice", "development", "check", "card"), "choice": ("development", "check", "card"), "development": ("card",), "check": ("card",), "card": ()}
_ERRORS_PL = {
    "missing": "brakuje tego pola", "extra_forbidden": "nie ma takiego pola", "greater_than": "ma być większe niż {gt}", "greater_than_equal": "ma być co najmniej {ge}",
    "less_than_equal": "ma być najwyżej {le}", "finite_number": "ma być zwykłą liczbą", "float_parsing": "ma być liczbą", "float_type": "ma być liczbą", "int_parsing": "ma być liczbą całkowitą", "int_type": "ma być liczbą całkowitą",
    "string_type": "ma być tekstem", "string_too_long": "za długi tekst, najwyżej {max_length} znaków", "literal_error": "dozwolone: {expected}", "too_short": "za mało pozycji, co najmniej {min_length}",
    "too_long": "za dużo pozycji, najwyżej {max_length}", "list_type": "ma być listą", "dict_type": "ma być słownikiem", "tuple_type": "ma być listą liczb", "string_pattern_mismatch": "niedozwolone znaki (wzorzec {pattern})",
}


def _field_problem(e: Dict[str, Any], step_id: str) -> Problem:
    where = ".".join(map(str, e["loc"])) or step_id
    try:
        pl = _ERRORS_PL[e["type"]].format(**(e.get("ctx") or {}))
    except KeyError:
        pl = e["msg"]
    return _p(f"Pole {where}: {pl}", f"Field {where}: {e['msg']}")


_GATES: Dict[str, Callable[..., Tuple[List[Problem], Dict[str, Any]]]] = {
    "forces": _gate_forces, "variants": _gate_variants, "choice": _gate_choice, "development": _gate_development, "check": _gate_check, "card": _gate_card,
}


def submit(folder: Path, dossier: Dict[str, Any], step_id: str, data: Optional[Dict[str, Any]], state: Dict[str, Any], skip: Any = None) -> List[Problem]:
    """Try to pass one gate. Returns problems (empty = passed) and stores the step only when it passed or was openly skipped."""
    order = [s.id for s in steps_of(dossier["scope"])]
    if step_id not in order:
        raise ConceptError(f"Nie ma kroku „{step_id}”. Kolejność: {', '.join(order)}.", f"There is no step “{step_id}”. The order is: {', '.join(order)}.")
    missing = [s for s in order[: order.index(step_id)] if s not in dossier["steps"]]
    if missing:
        return [_p(f"Najpierw krok „{missing[0]}” ({_STEPS[missing[0]].title[0].lower()}). Możesz go pominąć jawnie, z powodem.",
                   f"First the step “{missing[0]}” ({_STEPS[missing[0]].title[1].lower()}). You may skip it openly, with a reason.")]
    before = dossier["steps"].get(step_id)
    if skip is not None:
        if step_id == "card":
            return [_p("Karty nie można pominąć: to ona pokazuje, co pominięto.", "The card cannot be skipped: it shows what was skipped.")]
        try:
            why = Text.model_validate(skip)
        except ValidationError:
            why = None
        if why is None or not _says_something(why):
            return [_p("Podaj prawdziwy powód pominięcia: trafi na kartę.", "Give a real reason for skipping: it goes on the card.")]
        dossier["steps"][step_id] = {"state": "skipped", "reason": why.model_dump()}
    else:
        try:
            parsed = MODELS[step_id].model_validate(data or {})
        except ValidationError as exc:
            return [_field_problem(e, step_id) for e in exc.errors(include_url=False)[:12]]
        problems, proof = _GATES[step_id](parsed, dossier, state)
        if problems:
            return problems
        dossier["steps"][step_id] = {"state": "passed", "data": parsed.model_dump(), "proof": proof}
    same_form = step_id == "choice" and before and (before.get("data") or {}).get("chosen") == (dossier["steps"][step_id].get("data") or {}).get("chosen")
    if before is not None:
        for later in ("card",) if same_form else _BUILT_ON[step_id]:
            dossier["steps"].pop(later, None)
    if "card" not in dossier["steps"]:
        for name in CARD_FILES:                                # an old card must not outlive the work it was made from
            (concept_dir(folder, dossier["id"]) / name).unlink(missing_ok=True)
    save(folder, dossier)
    return []


def remarks(dossier: Dict[str, Any]) -> List[Problem]:
    """Visible on the card: what the gates let through but a reader should know."""
    out: List[Problem] = []
    steps = dossier["steps"]
    check = (steps.get("check") or {}).get("proof") or {}
    if dossier["scope"] == "simple":
        size, load_n = max(check.get("size_mm") or [0.0]), float(check.get("load_n") or 0.0)
        if size > SIMPLE_SIZE_MM or load_n > SIMPLE_LOAD_N:
            out.append(_p("Użyto krótkiej procedury, choć rzecz jest duża albo mocno obciążona: nie porównano innych form.",
                          "The short procedure was used although the thing is large or heavily loaded: no other forms were compared."))
    dev = steps.get("development") or {}
    mass = ((check.get("facts") or {}).get("mass_kg") or {}).get("value")
    if dev.get("state") == "passed" and not dev["proof"].get("one_piece") and mass:
        listed = dev["proof"]["mass_kg"] - float(dev["data"].get("mass_outside_body_kg") or 0.0)
        if abs(listed - mass) > MASS_TOLERANCE * mass:
            out.append(_p(f"Masa elementów z listy ({pl_num(f'{listed:.4g}')} kg) różni się od masy sprawdzonej bryły ({pl_num(f'{mass:.4g}')} kg) o ponad 15%.",
                          f"The mass of the listed elements ({listed:.4g} kg) differs from the mass of the checked body ({mass:.4g} kg) by more than 15%."))
    if check.get("loads_differ_from_step_1"):
        t = steps["check"]["data"]["load_difference"]
        out.append(_p(f"Obciążenie w kontroli różni się od założonego w kroku 1: {t['pl'] or t['en'] + ' (EN)'}", f"The checked load differs from the one assumed in step 1: {t['en'] or t['pl'] + ' (PL)'}"))
    f = steps.get("forces") or {}
    if f.get("state") == "passed" and f["proof"].get("moments") == "not_given":
        out.append(_p("Równowaga momentów nie była sprawdzona, bo nie podano punktów przyłożenia sił.", "The balance of moments was not checked, because the points of action were not given."))
    choice = steps.get("choice") or {}
    tot = (choice.get("proof") or {}).get("totals") or {}
    if tot and tot.get(choice["data"]["chosen"], 0) < max(tot.values()):
        out.append(_p("Wybrana forma nie ma najwyższej sumy ocen; powód jest w uzasadnieniu.", "The chosen form does not have the highest total of marks; the reason is in the justification."))
    return out


def checked(dossier: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Which body the step 'check' took and the keys of its numbers for the comparison on the card."""
    p = (dossier["steps"].get("check") or {}).get("proof")
    if not p:
        return None
    return {"body_source": p.get("body_source"), "size_mm": p.get("size_mm"), "material": p.get("material"), "load_n": p.get("load_n"), "verdict": {k: p["verdict"].get(k) for k in ("status", "pl", "en")},
            "numbers": {f"biotop:{k}": {"value": float(f"{f['value']:.4g}"), "unit": f["unit"], "pl": f["label"]["pl"], "en": f["label"]["en"]} for k, f in (p.get("facts") or {}).items()}}


def status(dossier: Dict[str, Any]) -> Dict[str, Any]:
    """Where the work stands and what exactly the next gate wants."""
    order = steps_of(dossier["scope"])
    done = dossier["steps"]
    nxt = next((s for s in order if s.id not in done), None)
    res: Dict[str, Any] = {
        "concept_id": dossier["id"], "scope": dossier["scope"],
        "steps": [{"id": s.id, "title": {"pl": s.title[0], "en": s.title[1]}, "state": (done.get(s.id) or {}).get("state", "open")} for s in order], "next": None,
    }
    if nxt is not None:
        res["next"] = {"step": nxt.id, "do": {"pl": nxt.do[0], "en": nxt.do[1]}, "proof": {"pl": nxt.proof[0], "en": nxt.proof[1]}, "send": MODELS[nxt.id].model_json_schema()}
        if nxt.id == "choice":
            res["next"]["criteria"] = {c: {"pl": t[0], "en": t[1]} for c, t in CRITERIA}
    return res

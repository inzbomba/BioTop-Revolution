"""An ordinary chat instead of a connected AI: a command to copy, the answer pasted back, and the body.

Nobody needs a key or a program here: ChatGPT, Gemini, Grok or Claude in a browser is enough. `ask` writes the command, `read` takes
the answer as people paste it (with words around, in a block of code, cut short, in two pieces) and never touches the project on the
screen; when something is missing it says what to write in the chat. `build` is the only step that changes the project.
"""

from __future__ import annotations

import json
import re
import time
import sys
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from biotopo.ai import command_english as english
from biotopo.ai.router import chosen_keys, clean_priorities, only_chosen, priorities_text
from biotopo.own_settings import flat, hold, size_of_model
from biotopo.both_words import Both, en_of, english_name
from biotopo.alive import follow_flair
from biotopo.models import BionicSpec, PlannedForce, Words

router = APIRouter()
LABEL = "Zwykły czat"
GEOMETRY = ("strokes", "zones", "upsert_strokes", "upsert_zones")            # a list cut short here would be a thing with a leg missing
PARTIAL = ("upsert_strokes", "remove_strokes", "upsert_zones", "remove_zones")
MANY = 60                                                                   # braces in the words of a chat before the project; more is no answer of a chat
SETTINGS = ("bionic", "optimizer", "loads")                                  # a wrong value here can fall back to that of the program

FORCES = """
SIŁY: człowiek zatwierdzi je przed budową, więc wypisz je w `loads.forces`, po jednej na każdy ciężar, nacisk albo pchnięcie:
`{"id": "F1", "label": {"pl": "dwa do czterech słów", "en": "…"}, "value": liczba, "unit": "kg" | "kg/m2" | "N", "direction": "down" | "up" | "side" | "any_side", "why": {"pl": "jedno krótkie zdanie, skąd ta liczba", "en": "…"}, "carried_by": ["nazwa strefy load albo płyty, która ją niesie"]}`
Podaj siły, jakie naprawdę się zdarzają, bez zapasu: zapas dolicza program. Ciężar w kg to siła w N podzielona przez 9,81; te same siły muszą być w strefach `load` albo na płytach.
"""
ANSWER = """
ODPOWIEDŹ: jeden blok kodu z kompletnym JSON, bez komentarzy w środku i bez skrótów typu „…”. Człowiek skopiuje go i wklei do programu BioTop, który zbuduje bryłę i policzy, czy wytrzyma. Nie masz tu żadnych narzędzi BioTopu, nie próbuj ich wołać.
"""
CHANGE = """
ZMIANA: nie przepisuj całego projektu. Podaj w JSON tylko to, co się zmienia, tymi polami:
- `upsert_strokes`: [krzywe zmienione albo nowe, każda z `name`; przy zmienionej wystarczą pola, które się zmieniają], `remove_strokes`: [nazwy];
- `upsert_zones`, `remove_zones`: tak samo dla stref;
- `bionic`, `optimizer`, `loads`, `material`, `bounding_box_mm`: tylko zmienione wartości. Gdy zmieniasz `loads.load_cases` albo `loads.forces`, podaj całą tę listę.
Czego nie wymienisz, zostaje bez zmian. `project_name` się nie zmienia.
"""
WITH_IMAGE = "\nOBRAZ: do tej rozmowy dołączony jest obraz. Odtwórz jego sylwetkę i proporcje, ale układ części dobierz tak, żeby niósł siły.\n"


def _studio() -> Any:
    """The program itself, which includes this router."""
    return sys.modules["biotopo.web.app"]


OWN_COMMAND = (("MASZ DO DYSPOZYCJI 4 ARCHETYPY GEOMETRII", "ODPOWIEDŹ: jeden blok kodu"), ("YOU HAVE 4 ARCHETYPES OF GEOMETRY", "ANSWER: one block of code"))     # pasted back by mistake


class Unreadable(ValueError):
    """The answer cannot be used. `tell`: what to write in the chat; `more`: the next piece belongs under this one."""

    def __init__(self, pl: str, en: str, tell: Optional[Tuple[str, str]] = None, code: str = "no_project", more: bool = False) -> None:
        super().__init__(pl)
        self.detail = {"pl": pl, "en": en, "code": code, "more": more, "tell": {"pl": tell[0], "en": tell[1]} if tell else None}


# ------------------------------------------------------------------------------------------------ the command
def _small(spec: BionicSpec, lang: str = "pl") -> str:
    """The project without what is as in every project: a free chat takes only so much text."""
    from biotopo.engine.force_sketch import slim

    raw = slim(spec.model_dump(mode="json", exclude_defaults=True))
    raw.update(project_name=spec.project_name, bounding_box_mm=list(spec.bounding_box_mm), material=spec.material)
    for key in ("ai_reasoning", "design_choices", "print_material"):
        raw.pop(key, None)
    raw.get("optimizer", {}).pop("final_check", None)
    raw.get("optimizer", {}).pop("final_check_by_user", None)
    if lang == "en" and raw.get("description"):
        raw["description"] = english_name(raw["description"])                  # the examples of the program; the words of the user stay
    return json.dumps(raw, ensure_ascii=False, separators=(",", ":"))


def command(app: Any, what: str, prompt: str, spec: Optional[BionicSpec], lang: str = "pl", image: bool = False, goals: Sequence[str] = (), chosen: Optional[Dict[str, Any]] = None) -> str:
    """The same command that a connected AI gets, without what only a program at the other end could use; `lang="en"`: all of it in English."""
    prefs = only_chosen(chosen, chosen) if chosen else {}
    if lang == "en":
        change = what == "change" and spec is not None
        return "".join((english.SYSTEM_PROMPT_EN, "\n", priorities_text(list(goals), "en"), english.choices_text(prefs), english.CHANGE_PROJECT.format(project=_small(spec, "en")) if change else english.NEW_PROJECT, english.WITH_IMAGE if image else "",
                        english.CHANGE if change else english.FORCES, f"\n{english.TO_CHANGE if what == 'change' else english.TASK}:\n{prompt}\n", english.ANSWER))
    text = app.ai_router.build_subscription_prompt_packet(prompt, current_spec=None, refine=False, max_iterations=1, design_preferences={**prefs, **({"priorities": list(goals)} if goals else {})} or None)
    head, _, rest = text.partition("\nKONFIGURACJA PRACY ITERACYJNEJ:")
    head = head.replace(" (bez bloków markdown i bez komentarzy, chyba że prosisz się jawnie o plan/krytykę)", "")
    if what == "change" and spec is not None:
        head = head.replace("\nTRYB NOWEGO PROJEKTU: zaprojektuj geometrię całkowicie od zera.\n", f"\nTRYB ZMIANY istniejącego projektu. Pól, których tu nie ma, dotyczą wartości domyślne.\nPROJEKT:\n{_small(spec)}\n")
        middle = CHANGE
    else:
        middle = FORCES
    return f"{head}{WITH_IMAGE if image else ''}{middle}\n{'CO ZMIENIĆ' if what == 'change' else 'ZADANIE'}:\n{prompt}\n{ANSWER}"


# ------------------------------------------------------------------------------------------------ the answer as people paste it
def _plain(text: str) -> str:
    """Marks that a chat or a phone changed on the way: curly quotes round the names, hard spaces, hidden signs."""
    text = re.sub(r"[​-‍⁠﻿]", "", text.replace(" ", " ").replace(" ", " "))
    return text if re.search(r'"\s*:', text) else re.sub(r"[„”“‟]", '"', text)


def _pieces(text: str) -> List[str]:
    """Where the project may be, the likeliest first: the blocks of code joined (an answer in two pieces), each block, the whole text."""
    lines, blocks, inside = text.splitlines(), [[]], False
    for line in lines:
        if line.strip().startswith("```"):
            inside = not inside
            blocks.append([])
            continue
        blocks[-1].append(line)
    if len(blocks) == 1:
        return [text]
    joined = ["\n".join(b) for b in blocks]
    code = [b for i, b in enumerate(joined) if i % 2 and b.strip()]
    return [*(_join(code) if len(code) > 1 else []), *reversed(code), "\n".join(joined)]


def _join(blocks: List[str]) -> List[str]:
    """The first block with the next one put after it; a repeated end is left out."""
    whole = blocks[0].rstrip()
    for b in blocks[1:]:
        b = b.strip()
        if _scan(whole)[0] and not re.match(r'\{\s*"(project_name|spec|bionic|strokes|zones)"', b):
            same = next((n for n in range(min(len(b), len(whole), 400), 7, -1) if whole.endswith(b[:n])), 0)
            whole += b[same:]
        elif not _scan(b)[0]:                                                 # the chat gave the whole of it once more
            whole = b
    return [whole]


def _code(text: str) -> str:
    """One pasted piece without what the chat said round it."""
    pieces = _pieces(text)
    if len(pieces) > 1:
        return max(pieces[:-1], key=len)
    lines = text.splitlines()
    while lines and not re.search(r'["{}\[\],:]\s*$|["{}\[\]]', lines[0].rstrip(":")) and (not lines[0].strip() or re.search(r"[^\W\d_]{2,}", lines[0])):      # words of the chat; a number is the rest of a number
        lines.pop(0)
    return "\n".join(lines)


def _scan(text: str) -> Tuple[List[str], bool, List[int]]:
    """(brackets still open, inside a string, places after which the text can be closed) from the first brace on."""
    open_, quoted, skip, ends = [], False, False, []
    for i, c in enumerate(text):
        if skip:
            skip = False
        elif quoted:
            if c == "\\":
                skip = True
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
        elif c in "{[":
            open_.append(c)
        elif c in "}]":
            if open_:
                open_.pop()
            ends.append(i + 1)
            if not open_:
                break
        elif c == ",":
            ends.append(i)
    return open_, quoted, ends


def _open_list(text: str) -> bool:
    """Does the text end inside a list of the body (strokes, zones, or their changes)?"""
    for m in re.finditer(r'"(%s)"\s*:\s*\[' % "|".join(GEOMETRY), text):
        if _scan(text[m.end() - 1:])[0]:
            return True
    return bool(re.search(r'"(%s)"\s*:?\s*$' % "|".join(GEOMETRY), text))


def _tidy(text: str) -> str:
    """Comments and commas before a closing bracket: chats add both."""
    out, i, quoted = [], 0, False
    while i < len(text):
        c = text[i]
        if quoted:
            out.append(c)
            if c == "\\" and i + 1 < len(text):
                out.append(text[i + 1])
                i += 1
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
            out.append(c)
        elif text.startswith("//", i):
            i = text.find("\n", i)
            if i < 0:
                break
            continue
        elif text.startswith("/*", i):
            i = text.find("*/", i)
            if i < 0:
                break
            i += 2
            continue
        elif c in "}]":
            while out and (out[-1].isspace() or out[-1] == ","):
                out.pop()
            out.append(c)
        else:
            out.append(c)
        i += 1
    return "".join(out)


def _closed(text: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """What stands before the cut, closed properly, and the list or group in which it was cut (None: between two of them)."""
    for end in reversed(_scan(text)[2][-400:]):
        head = text[:end]
        open_ = _scan(head)[0]
        try:
            data = json.loads(head + "".join("}" if c == "{" else "]" for c in reversed(open_)))
        except ValueError:
            continue
        if not isinstance(data, dict) or not data:
            continue
        inner, depth = data, len(open_)
        if len(data) == 1 and isinstance(next(iter(data.values())), dict) and next(iter(data)) not in SETTINGS:
            inner, depth = next(iter(data.values())), depth - 1              # {"spec": {…}}
        return data, (next(reversed(inner)) if inner and depth > 1 else None)
    return None, None


def find(text: str, earlier: Sequence[str] = ()) -> Tuple[Dict[str, Any], List[Words]]:
    """The project (or the change) in a pasted answer, and what the user should know about it. `earlier`: pieces of the same answer, pasted before."""
    raw = _plain(text or "").strip()
    if not raw:
        raise Unreadable("Pole jest puste. Wklej tu odpowiedź z czatu.", "The field is empty. Paste the answer from the chat here.", code="empty")
    if any(start in raw and end in raw[-2500:] for start, end in OWN_COMMAND):
        raise Unreadable("To jest polecenie z BioTopu, a nie odpowiedź. Wklej je w czacie, wyślij, a tutaj wklej to, co czat odpisze.",
                         "This is the command from BioTop, not an answer. Paste it in the chat, send it, and paste here what the chat replies.", code="own_command")
    together = _join([_code(_plain(p)) for p in [*earlier, raw]]) if earlier else []
    places = [*together, *_pieces(raw)]
    raw = together[0] if together else raw
    best: Optional[Dict[str, Any]] = None
    for piece in places:
        at = 0
        for _ in range(MANY):
            at = piece.find("{", at)
            if at < 0:
                break
            body = _tidy(piece[at:])
            open_, _q, ends = _scan(body)
            if open_:
                break                                                         # not closed: dealt with below
            try:
                data = json.loads(body[: ends[-1]])
            except (ValueError, IndexError):
                at += 1
                continue
            if isinstance(data, dict) and _is_project(data) and (best is None or len(str(data)) > len(str(best))):
                best = data
            at += max(ends[-1], 1)
        if best is not None:
            return best, []
    for piece in places:
        at = piece.find("{")
        if at < 0:
            continue
        data, where = _closed(_tidy(piece[at:]))
        if data is None or not _is_project(data):
            continue
        d = _inner(data)
        if where in GEOMETRY or _open_list(_tidy(piece[at:])) or not (d.get("zones") and _geometry(data) or any(k in d for k in PARTIAL)):
            break                                                              # a leg, a support or a load may be missing
        lost = "" if where is None else where
        return data, [Words(pl=f"Końcówka odpowiedzi była ucięta{f' (w miejscu „{lost}”)' if lost else ''}. Bryła jest cała, brakujące ustawienia program wziął od siebie.",
                            en=f"The end of the answer was cut off{f' (at “{lost}”)' if lost else ''}. The body is whole; the missing settings are those of the program.")]
    if "{" in raw and re.search(r'"(strokes|zones|bounding_box_mm|project_name|upsert_\w+)"\s*:', raw):
        cut = bool(_scan(_tidy(raw[raw.find("{"):]))[0])
        if cut:
            raise Unreadable("Odpowiedź jest ucięta w połowie bryły. Początek mam. Poproś czat o dalszy ciąg i wklej tu samo zakończenie.",
                             "The answer is cut off in the middle of the body. I have the beginning. Ask the chat for the rest and paste only the ending here.",
                             ("Dokończ odpowiedź dokładnie od miejsca, w którym się urwała. Sam dalszy ciąg JSON w bloku kodu, bez powtarzania początku.",
                              "Finish your answer exactly where it broke off. Only the rest of the JSON in a block of code, without repeating the beginning."), "cut", more=True)
        raise Unreadable("W zapisie projektu jest błąd i program nie umie go odczytać.", "There is a mistake in the project and the program cannot read it.",
                         ("Ten JSON ma błąd składni. Sprawdź przecinki, cudzysłowy i nawiasy, i podaj całość jeszcze raz w jednym bloku kodu.", "This JSON has a syntax error. Check the commas, quotes and brackets, and give the whole of it again in one block of code."), "broken")
    if any(_other_json(p) for p in places):
        raise Unreadable("To jest JSON, ale nie projekt BioTopu: nie ma w nim bryły.", "This is JSON, but not a BioTop project: there is no body in it.",
                         ("Podaj projekt w JSON z polami z polecenia: `project_name`, `bounding_box_mm`, `zones` i `strokes`, w jednym bloku kodu.",
                          "Give the project as JSON with the fields from the command: `project_name`, `bounding_box_mm`, `zones` and `strokes`, in one block of code."), "other_json")
    raise Unreadable("W tej odpowiedzi nie ma projektu, jest tylko tekst.", "There is no project in this answer, only text.",
                     ("Podaj projekt jako jeden kompletny blok kodu JSON, tak jak w poleceniu, bez opisu.", "Give the project as one complete block of JSON code, as the command says, without a description."))


def _other_json(text: str) -> bool:
    """Is there a whole JSON object or list in the text? Words in braces are none."""
    for m in list(re.finditer(r'\{\s*"|\[\s*\{', text))[:MANY]:
        try:
            json.JSONDecoder().raw_decode(_tidy(text[m.start():]))
            return True
        except ValueError:
            continue
    return False


def _inner(data: Dict[str, Any]) -> Dict[str, Any]:
    return next((data[k] for k in ("spec", "BionicSpec", "bionic_spec", "current_spec", "patch", "changes") if isinstance(data.get(k), dict)), data)


def _geometry(data: Dict[str, Any]) -> bool:
    d = _inner(data)
    d = {**(d.get("bionic") if isinstance(d.get("bionic"), dict) else {}), **d}
    return bool(d.get("strokes") or d.get("zones"))


def _is_project(data: Dict[str, Any]) -> bool:
    known = {*BionicSpec.model_fields, *PARTIAL}
    return bool(known & set(_inner(data)))


# ------------------------------------------------------------------------------------------------ into a project
def _checked(raw: Dict[str, Any], notes: List[Words], before: Optional[Dict[str, Any]] = None) -> BionicSpec:
    """The project with the settings that make no sense left out (after a change: as they were `before`); a mistake in the body itself goes back to the chat."""
    raw = json.loads(json.dumps(raw))
    for _ in range(12):
        try:
            return BionicSpec.model_validate(raw)
        except ValidationError as exc:
            errors = exc.errors()
            soft = [e["loc"] for e in errors if e["loc"] and e["loc"][0] in SETTINGS and len(e["loc"]) > 1]
            if len(soft) < len(errors):
                raise _wrong([e for e in errors if e["loc"] not in soft]) from exc
            for loc in dict.fromkeys((str(q[0]), str(q[1])) for q in soft):
                group = raw.get(loc[0])
                if isinstance(group, dict) and loc[1] in group:
                    del group[loc[1]]
                    if loc[1] in ((before or {}).get(loc[0]) or {}):
                        group[loc[1]] = before[loc[0]][loc[1]]
                    notes.append(Words(pl=f"Wartości „{loc[0]}.{loc[1]}” z czatu program nie zna, więc wziął swoją.", en=f"The program does not know the value of “{loc[0]}.{loc[1]}” from the chat, so it used its own."))
                else:
                    raw.pop(str(loc[0]), None)
    raise _wrong([])


def _wrong(errors: List[Dict[str, Any]]) -> Unreadable:
    said, said_en = ("; ".join(f"{'.'.join(str(q) for q in e['loc'])}: {word(e['msg'])}" for e in errors[:4]) or "BionicSpec" for word in (str, en_of))
    return Unreadable("Czat pomylił się w opisie bryły. Wklej mu poniższe zdanie, a potem wklej tu poprawioną odpowiedź.", "The chat made a mistake in the body. Give it the sentence below, then paste the corrected answer here.",
                      (f"Popraw te miejsca i podaj całość jeszcze raz w jednym bloku kodu: {said}", f"Correct these places and give the whole of it again in one block of code: {said_en}"), "wrong_value")


def new_project(data: Dict[str, Any], notes: List[Words]) -> BionicSpec:
    from biotopo.ai.router import normalize_chat_spec_dict

    raw, _said = normalize_chat_spec_dict(data)
    if not (raw.get("strokes") or raw.get("zones")):
        raise Unreadable("Ta odpowiedź nie ma bryły, tylko ustawienia.", "This answer has settings but no body.",
                         ("Podaj cały projekt razem z `strokes` i `zones`, w jednym bloku kodu.", "Give the whole project together with `strokes` and `zones`, in one block of code."), "no_body")
    raw.pop("external_body", None)                                             # a body from a file never comes from a chat
    return _checked(raw, notes)


def changed_project(data: Dict[str, Any], now: BionicSpec, notes: List[Words]) -> BionicSpec:
    """The project on the screen with what the chat changed: a change, or the whole project written again."""
    from biotopo.ai.router import normalize_chat_spec_dict
    from biotopo.engine.force_sketch import put_back_plates

    app, d = _studio(), dict(_inner(data))
    lists = {k: d.pop(k) for k in PARTIAL if k in d}
    whole = not lists and d.get("strokes") and (d.get("zones") or not now.zones) and d.get("bounding_box_mm")
    raw, _said = normalize_chat_spec_dict(d)
    before = now.model_dump(mode="json")
    if whole:
        raw = put_back_plates(raw, before)
    else:                                                                      # a list without all the names is a change of the named ones
        for key in ("strokes", "zones"):
            if isinstance(raw.get(key), list):
                lists[f"upsert_{key}"] = [*(lists.get(f"upsert_{key}") or []), *raw.pop(key)]
    lists = {k: v for k, v in lists.items() if isinstance(v, list) and v}
    raw = {k: v for k, v in raw.items() if k in BionicSpec.model_fields and k not in ("project_name", "external_body", "design_priorities", "design_choices", "description")}
    if not raw and not lists:
        raise Unreadable("Ta odpowiedź niczego nie zmienia.", "This answer changes nothing.", ("Podaj zmianę jako JSON z polami z polecenia, w jednym bloku kodu.", "Give the change as JSON with the fields from the command, in one block of code."), "no_change")
    names = {"strokes": {s.name for s in now.strokes}, "zones": {z.name for z in now.zones}}
    for key, have in names.items():
        gone = [n for n in lists.get(f"remove_{key}") or [] if n not in have]
        new = [q for q in lists.get(f"upsert_{key}") or [] if isinstance(q, dict) and q.get("name") not in have]
        if gone:
            notes.append(Words(pl=f"Czat chciał usunąć coś, czego w projekcie nie ma: {', '.join(map(str, gone))}.", en=f"The chat wanted to remove something the project does not have: {', '.join(map(str, gone))}."))
        lost = [q for q in new if not (q.get("points") or q.get("shell_data")) and key == "strokes" or key == "zones" and not q.get("center")]
        if lost:
            raise _wrong([{"loc": (key, q.get("name") or "?"), "msg": Both("nie ma takiego elementu, a nowy musi być kompletny", "no such element, and a new one must be complete")} for q in lost])
    merged = app._deep_merge_dict(before, raw)
    for key in ("strokes", "zones"):
        merged[key] = app._apply_named_list_patch(merged.get(key) or [], lists.get(f"upsert_{key}"), lists.get(f"remove_{key}"))
    out = _checked(merged, notes, before)
    if out.model_dump(exclude={"ai_reasoning"}) == now.model_dump(exclude={"ai_reasoning"}):
        raise Unreadable("Po tej odpowiedzi projekt byłby taki sam jak teraz.", "After this answer the project would be the same as now.", ("Nic się nie zmieniło. Podaj zmienione wartości, a nie te, które już są.", "Nothing has changed. Give the changed values, not the present ones."), "no_change")
    return out


def forces_of(spec: BionicSpec, prompt: str) -> Dict[str, Any]:
    """{items, say, by}: the forces for the user to approve, the same card as after a connected AI."""
    from biotopo.plan_forces import ASK, NOTHING, counted, said_loads

    numbers, items = said_loads(prompt), []

    def source(q: PlannedForce) -> str:
        same = next((n for n in numbers if n[1] == q.unit and abs(n[0] - q.value) <= 0.02 * q.value), None)
        if same:
            numbers.remove(same)
        return "described" if same else "assumed"

    for i, q in enumerate([f for f in spec.loads.forces if f.value > 0.0], 1):
        items.append(q.model_copy(update={"id": q.id or f"F{i}", "source": source(q), "on": True}))
    if not items:                                                             # the chat listed none: what the body itself carries
        spec.loads.forces = []
        for i, r in enumerate(counted(spec, None)["extra"], 1):
            word = {k: str(v).replace("_", " ") for k, v in r["label"].items()}
            row = PlannedForce(id=f"F{i}", label=Words(**word), value=r["value"], unit=r["unit"], direction=r["direction"])
            items.append(row.model_copy(update={"source": source(row)}))
    say = None if items else NOTHING if spec.loads.carries_nothing else ASK
    return {"items": [q.model_dump(mode="json") for q in items], "say": say.model_dump() if say else None, "by": "chat", "prompt": prompt}


# ------------------------------------------------------------------------------------------------ the three steps
What = Literal["create", "change"]


class ChatAsk(BaseModel):
    what: What = "create"
    prompt: str = Field(min_length=1, max_length=8000)
    lang: str = "pl"
    image: bool = Field(default=False, description="The user puts a picture into the same chat")
    priorities: List[str] = Field(default_factory=list, description="Goals ticked by the user, as in /api/ai/auto_generate")
    manual_overrides: Optional[Dict[str, Any]] = Field(default=None, description="Settings of the user, e.g. {\"bionic_flair\": 1.0}: they go into the command")


class ChatRead(BaseModel):
    what: What = "create"
    text: str = Field(max_length=600_000)
    earlier: List[str] = Field(default_factory=list, max_length=8, description="Pieces of the same answer pasted before, when it was cut short")
    prompt: str = Field(default="", max_length=8000)
    base: Optional[str] = Field(default=None, description="`base` of the command: a change belongs to the project it was asked for")


class ChatBuild(BaseModel):
    what: What = "create"
    spec: Dict[str, Any]
    forces: Optional[List[Dict[str, Any]]] = Field(default=None, description="The list as the user approved it")
    prompt: str = Field(default="", max_length=8000)
    base: Optional[str] = None
    priorities: Optional[List[str]] = None
    manual_overrides: Optional[Dict[str, Any]] = Field(default=None, description="Settings of the user: they win with what the chat wrote")
    alive: bool = Field(default=False, description="Ribs, windows, freedom beyond the outline, two scales and soft roots follow the imagination (biotopo/alive.py); those in `manual_overrides` stay")
    real_size: bool = Field(default=False, description="A size in `manual_overrides` is that of the real thing: when the design is a 1:50 model of a building, the model gets a fiftieth of it")


def _current(base: Optional[str] = None) -> BionicSpec:
    app = _studio()
    with app.STATE_LOCK:
        spec = app.STATE["current_spec"].model_copy(deep=True)
    if base and base != app._shape_key(spec):
        raise HTTPException(status_code=409, detail={"code": "other_project", "pl": "Projekt zmienił się od chwili, gdy skopiowano polecenie. Skopiuj polecenie jeszcze raz.", "en": "The project has changed since the command was copied. Copy the command again."})
    return spec


@router.post("/api/atlas/chat/ask", tags=["Atlas"])
def api_chat_ask(req: ChatAsk) -> Dict[str, Any]:
    """The command to paste into an ordinary chat; `change` carries the project on the screen."""
    app, spec = _studio(), _current() if req.what == "change" else None
    if spec is not None and spec.external_body is not None:
        raise HTTPException(status_code=409, detail={"pl": "Ta bryła pochodzi z pliku, więc czat nie zmieni jej kształtu.", "en": "This body comes from a file, so a chat cannot change its shape."})
    return {"text": command(app, req.what, req.prompt.strip(), spec, req.lang, req.image, clean_priorities(req.priorities), flat(req.manual_overrides)), "base": app._shape_key(spec) if spec is not None else None}


@router.post("/api/atlas/chat/read", tags=["Atlas"])
def api_chat_read(req: ChatRead) -> Dict[str, Any]:
    """The pasted answer as a project ready to build, or a sentence about what to do. The project on the screen stays as it is."""
    notes: List[Words] = []
    try:
        now = _current(req.base) if req.what == "change" else None
        data, notes = find(req.text, req.earlier)
        spec = new_project(data, notes) if now is None else changed_project(data, now, notes)
    except Unreadable as exc:
        raise HTTPException(status_code=422, detail=exc.detail) from exc
    if now is None:
        spec.design_priorities, spec.design_choices = [], []                   # the user's choice, never the model's
    forces = forces_of(spec, req.prompt) if now is None else None
    return {"spec": spec.model_dump(mode="json"), "forces": forces, "notes": [n.model_dump() for n in notes]}


@router.post("/api/atlas/chat/build", tags=["Atlas"])
def api_chat_build(req: ChatBuild) -> Dict[str, Any]:
    """Builds and checks what `read` gave, with the forces as approved: the same road as every other project that comes from outside."""
    from biotopo.plan_forces import settle, wanted

    app = _studio()
    now = _current(req.base) if req.what == "change" else None
    spec = BionicSpec.model_validate(req.spec)
    spec = settle(spec, None, before=now) if now is not None else settle(spec, wanted({"items": req.forces or [], "say": {"pl": _nothing()} if req.forces == [] else None}))
    if req.priorities is not None:
        spec.design_priorities = clean_priorities(req.priorities)
    own = req.manual_overrides if now is None else None                         # a change keeps the settings of the project
    if own and req.real_size:
        spec, own = size_of_model(spec, own)
    if now is None and req.alive:
        spec = follow_flair(hold(spec, own) if own else spec, flat(own))
    if own:
        spec = app.to_own_size(hold(spec, own), own, time.monotonic())
        spec.design_choices = chosen_keys(flat(own), overrides=True)
    asked = time.monotonic()
    with app.PIPELINE_LOCK:
        app._my_turn(asked)
        if now is not None:                                                     # the answer belongs to the project it was asked for, also when another build ended meanwhile
            _current(req.base or app._shape_key(now))
        answer = app.api_import_subscription_json(app.ImportJsonRequest(json_text=spec.model_dump_json(), provider_label=LABEL, as_refinement=now is not None, prompt_note=req.prompt))
    return app.say_settings(own, answer) if own else answer


def _nothing() -> str:
    from biotopo.plan_forces import NOTHING

    return NOTHING.pl

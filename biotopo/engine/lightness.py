"""The word "light" in a request: the AI hears what it means in kilograms, and the program slims what carries many times too much.

Why (30 December 2026, a real AI, imagination 85%, "a footbridge, light as the bone of a bird"): the result was 10.8 t of titanium with a factor of 38
where 2 is needed. With bold imagination the program does not touch a form, but somebody who asks for lightness asks for exactly this. The axes and the
outline stay; only sections with much to spare get thinner, and every body goes through the usual check of the finished body.
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any, Dict, Optional, Tuple

from biotopo.models import BionicSpec
from biotopo.notices import notice, pl_num

ROUNDS = 4                                                           # bodies built and checked at most
FAMILY = 0.45                                                        # a rod keeps at least this part of its first thickness: a trunk stays thicker than its branches; `spec.slimmed_to` remembers it, also for the critic (`mending`)
KEEP = 0.93                                                          # a round that saves less mass than this is the last one
USE = SimpleNamespace(slim=True, slim_from=1.7, slim_to=1.45, least_slim=0.5, grow_from=0.0, aim=1.0)      # reserve over the need: from where a part is slimmed and to what

# ------------------------------------------------------------------------------------------------ is lightness asked for?
_SHAPES = r"(?:[lł]uk|krzywi|wygi[eę]|skr[eę]t|pochyl|nachyl|spad(?:ek|k)|odchyl|zaokr[aą]gl|fal|po[lł]ysk|odcie[nń]|wiatr|deszcz|asymetr|zw[eę][zż]|wywini|wypuk|wkl[eę]s|pod[sś]wietl|o[sś]wietl|cie[nń]\b|zarys)"
_CARRIED = r"(?:rzecz|przedmiot|ksi[aą][zż]|kub(?:ek|k)|donicz|ubra|ubiór|[lł]adun|towar|obci[aą][zż]|ruch|zakup|kurt)"
_PL = [re.compile(p, re.I) for p in (
    rf"\b(?:ultra|super)?lekk(?:a|i|ie|iej|iego|iemu|im|ich|imi|[aą])\b(?!\s+(?:\w+\s+)?(?:{_SHAPES[3:-1]}))(?!\s+(?:\w+\s+)?(?:{_CARRIED[3:-1]}))",
    r"\blekko[sś][cć]\w*", r"\b(?:naj)?l[zż]ej(?:sz\w*)?\b", r"\ba[zż]urow\w*|\ba[zż]urem\b", r"\bsmuk[lł]\w*", r"\bzwiewn\w*|\bfiligran\w*",
    r"\bcienk(?:a|i|ie|iej|iego|[aą])\b(?!\s+(?:\w+\s+)?(?:[zż]y[lł]|lini|kresk|warstw|ga[lł][aą]z|rowk|brzeg|kraw[eę]d))", r"\bcieniutk\w*",
    r"(?:ma[lł]o|najmniej|minimum|mniej)\s+materia[lł]u|niewiele\s+wa[zż]|ma[lł]o\s+wa[zż]")]
_EN = [re.compile(p, re.I) for p in (
    r"\b(?:ultra|feather|super)?-?\s?light-?weight\b|\b(?:ultra|feather)-?light\b", r"\blight\s+as\b|\bas\s+light\b|\blightness\b|\blight(?:er|est)\b",
    r"\b(?:a|an|and|but|very|so|really|yet|is|be|extremely|,)\s+light(?=\s*(?:[,.;!?]|$|and\b|but\b|yet\b|(?!blue|green|grey|gray|brown|yellow|pink|colou?r|wood|oak|bulb|fixture|fitting|source|switch|shade|for\b|that\b|which\b|on\b|in\b|with\b|from\b|above\b|over\b|curve|bend|arc|twist|slope|tilt|rain|wind|thing|item|object|book|load|traffic)\w))",
    r"\bslender\b|\bfiligree\b|\bairy\b", r"\bopenwork\b", r"\bthin\b(?!\s+(?:\w+\s+)?(?:line|vein|layer|groove|edge|rim))", r"\b(?:as\s+)?little\s+material\b|\bleast\s+material\b")]
_NOT = re.compile(r"(?:\bnie(?:\s+\w+){0,2}|\bbez|\bnot(?:\s+\w+){0,2}|\bno|\bwithout|\bna|\bdla|\bfor|\bholds?)\s*$", re.I)      # "not light"; "for light things"


def asked(words: Optional[str]) -> bool:
    """Does the person want a light thing? "Lekko wygięta" (slightly bent), light blue, a light for the hall or a shelf for light things are something else."""
    text = " ".join(str(words or "").split())
    for pattern in (*_PL, *_EN):
        for m in pattern.finditer(text):
            before = _NOT.search(text[: m.start()])
            if before is None or (before.group().strip().lower() in ("na", "dla", "for", "hold", "holds") and pattern not in (_PL[0], _EN[2])):
                return True
    return False


# ------------------------------------------------------------------------------------------------ what the AI hears
# Usual masses of the finished thing; round numbers, only to show the order of magnitude.
_USUAL: Tuple[Tuple[str, str, str], ...] = (
    (r"k[lł]adk|most|bridge|walkway", "kładka 8 × 2 m: stalowa ok. 2–4 t, aluminiowa albo z laminatu ok. 0,8–1,5 t (50–100 kg na m² pomostu)", "a footbridge of 8 × 2 m: steel about 2–4 t, aluminium or laminate about 0.8–1.5 t (50–100 kg per m² of deck)"),
    (r"krzes|fotel|siedzi|chair|seat", "krzesło: zwykłe 4–6 kg, bardzo lekkie 2–3 kg", "a chair: a usual one 4–6 kg, a very light one 2–3 kg"),
    (r"sto[lł]ek|taboret|stool", "taboret: 2–4 kg", "a stool: 2–4 kg"),
    (r"st[oó][lł]|table|desk", "stolik kawowy: 6–15 kg, stół dla czterech osób: 20–40 kg", "a coffee table: 6–15 kg, a table for four: 20–40 kg"),
    (r"p[oó][lł]k|shelf", "półka 60 cm ze wspornikami: 1–2 kg", "a shelf of 60 cm with its brackets: 1–2 kg"),
    (r"lamp", "lampa stojąca: 3–8 kg, stołowa: 1–2 kg", "a floor lamp: 3–8 kg, a table lamp: 1–2 kg"),
    (r"wiat|zadasz|daszek|carport|canopy|shelter", "wiata na jedno auto: stalowa albo aluminiowa ok. 0,3–0,8 t bez fundamentu", "a carport for one car: steel or aluminium about 0.3–0.8 t without its foundation"),
    (r"wspornik|uchwyt|bracket|mount|holder|stojak|stand", "wspornik albo uchwyt wielkości dłoni: 50–300 g", "a bracket or holder of the size of a hand: 50–300 g"))


def words_for_the_ai(words: Optional[str], lang: str = "pl") -> str:
    """Empty unless lightness is asked for."""
    if not asked(words):
        return ""
    en = lang == "en"
    near = [q[2 if en else 1] for q in _USUAL if re.search(q[0], words or "", re.I)][:2]
    if en:
        return ("\nLIGHTNESS IS A WISH OF THE USER, as important as the form. Judge it by the mass, not by the look:\n"
                + (f"- Usual masses for comparison: {'; '.join(near)}. Aim at the light end or below it.\n" if near else "- Think what such a thing usually weighs and aim clearly below it.\n")
                + "- Before you hand it over add up the volumes of the parts times the density and give the mass in `ai_reasoning`. A factor many times over the required one means that there is too much material.\n"
                "- Lightness comes from height and division: a thin skin on ribs, limbs that taper, empty space where no force goes. A full thick slab is the heaviest answer; a strong material does not make up for it.\n"
                "- A large thing (above about 3 m) at 1:1 cannot have thin parts: the grid shows no plate below about 1/130 of the length, and a hollow inside is filled. Give it to scale, e.g. 1:20 (`loads.model_scale` 20, all sizes divided by 20, `solid_shell`, no pattern, `internal_core_mode` \"monolithic_solid\", `hollow_wall_mm` 0): then a deck or roof (`plate` with `width_start` and `plane_normal`, without `corner_mm`, or `shell`) has its true thickness, e.g. 10–15 mm of metal, on close round ribs (`spine` without flattening) that run in its surface: without them a thin plate buckles. Give the weight on it in `loads.surface_loads`, not as `surface_pressure_kpa`, and let the zone of a support contain the axis of its limb.\n")
    return ("\nLEKKOŚĆ TO ŻYCZENIE UŻYTKOWNIKA, tak samo ważne jak forma. Mierz ją masą, a nie wyglądem:\n"
            + (f"- Zwykłe masy dla porównania: {'; '.join(near)}. Celuj w lekki koniec albo niżej.\n" if near else "- Pomyśl, ile zwykle waży taka rzecz, i celuj wyraźnie niżej.\n")
            + "- Zanim oddasz, zsumuj objętości części razy gęstość i podaj masę w `ai_reasoning`. Zapas wielokrotnie większy od wymaganego znaczy, że materiału jest za dużo.\n"
            "- Lekkość bierze się z wysokości i podziału: cienka skóra na żebrach, zwężające się konary, pustka tam, gdzie nie idą siły. Pełna gruba płyta to najcięższa odpowiedź i mocny materiał tego nie naprawi.\n"
            "- Duża rzecz (ponad ok. 3 m) w skali 1:1 nie może mieć cienkich części: siatka nie pokaże płyty cieńszej niż ok. 1/130 długości, a puste wnętrze program zaleje. Podaj ją w skali, np. 1:20 (`loads.model_scale` 20, wszystkie wymiary podzielone przez 20, `solid_shell`, bez wzoru, `internal_core_mode` \"monolithic_solid\", `hollow_wall_mm` 0): wtedy pomost albo dach (`plate` z `width_start` i `plane_normal`, bez `corner_mm`, albo `shell`) ma prawdziwą grubość, np. 10–15 mm metalu, na gęstych okrągłych żebrach (`spine` bez spłaszczenia) biegnących w jego powierzchni: bez nich cienka płyta się wyboczy. Ciężar na nim daj w `loads.surface_loads`, nie jako `surface_pressure_kpa`, a strefa podpory ma obejmować oś konaru.\n")


# ------------------------------------------------------------------------------------------------ slimming after the first check
def plan(spec: BionicSpec, fc: Dict[str, Any], voxel_mm: float, bounds: Any, words: str = "", ease: float = 1.0, first: Optional[BionicSpec] = None) -> Optional[Dict[str, Any]]:
    """{'patch', 'names'}: parts with much to spare made thinner, each by its own factor; None when there is nothing to take away. Only for a body that holds.
    `first`: the project before the slimming."""
    from biotopo.engine import rounds
    from biotopo.engine.first_fit import status

    if not isinstance(fc, dict) or status(fc) != "pass":
        return None
    change = rounds.plan(spec, fc, voxel_mm, bounds, keep=rounds.given_sizes(spec, words), use=USE, ease=ease)
    if not change or not change["slimmer"] or change["thicker"]:
        return None
    was, now = {st.name: st for st in (first or spec).strokes}, {st.name: st for st in spec.strokes}
    rows, left = [], dict(spec.slimmed_to)
    for d in change["patch"]["upsert_strokes"]:
        a, b = was.get(d["name"]), now[d["name"]]
        if a is not None and b.kind == "spine":
            for key in ("radius_start", "radius_end", "thickness_start", "thickness_end", "width_start", "width_end"):
                if d.get(key) is not None and getattr(a, key) is not None:
                    d[key] = min(float(getattr(b, key)), max(float(d[key]), round(FAMILY * max(float(getattr(a, key)), float(getattr(b, key)) / float(spec.slimmed_to.get(b.name, 1.0))), 3)))
        if any(d.get(key) is not None and float(d[key]) < 0.985 * float(getattr(b, key) or 0.0) for key in ("radius_start", "radius_end", "thickness_start", "thickness_end")):
            rows.append(d)
            left[d["name"]] = still_there(spec, b, type(b).model_validate(d))
    return {"patch": {**change["patch"], "upsert_strokes": rows, "slimmed_to": left}, "names": sorted(d["name"] for d in rows)} if rows else None


def still_there(spec: BionicSpec, old: Any, new: Any) -> float:
    """The part of its first thickness that a part has after this change, whoever made it thinner before."""
    from biotopo.engine.finish import thickness_of

    a, b = thickness_of(old), thickness_of(new)
    return round(min(1.0, float(spec.slimmed_to.get(old.name, 1.0)) * b[0] / max(a[0], 1e-9)), 4) if a and b else 1.0


def better(old: Tuple[Dict[str, Any], float], new: Tuple[Dict[str, Any], float], lost_pieces: bool = False) -> bool:
    """The slimmer body stays when it still holds, is really lighter, does not bend over the usual limit and has nothing torn off. `old`, `new`: (check, volume)."""
    from biotopo.engine.first_fit import factor, status

    d = new[0].get("deflection") or {}
    soft = d.get("ratio") is not None and float(d["ratio"]) < float(d.get("limit_ratio") or 0.0) and float(d["ratio"]) < 0.98 * float((old[0].get("deflection") or {}).get("ratio") or 0.0)
    return not lost_pieces and status(new[0]) == "pass" and factor(new[0]) >= 1.0 and new[1] < old[1] and not soft


def said(old: Tuple[Dict[str, Any], float], new: Tuple[Dict[str, Any], float], old_kg: float, new_kg: float, at_grid: bool) -> Dict[str, Any]:
    from biotopo.engine.first_fit import factor

    need = float(new[0].get("target_safety_factor") or 2.0)
    mass = lambda kg: f"{kg / 1e3:.2g} t" if kg >= 1e3 else f"{kg:.2g} kg" if kg >= 1.0 else f"{kg * 1e3:.2g} g"  # noqa: E731
    a, b = (f"{factor(q[0]) * need:.2g}" for q in (old, new))
    pl = f"Rzecz miała być lekka, więc program odchudził części z dużym zapasem: {pl_num(mass(old_kg))} → {pl_num(mass(new_kg))}. Osie i sylwetka zostały. Najsłabsze miejsce ma zapas {pl_num(b)} (było {pl_num(a)}, wymagane {pl_num(f'{need:g}')})."
    en = f"The thing was to be light, so the program slimmed the parts with much to spare: {mass(old_kg)} → {mass(new_kg)}. The axes and the outline stayed. The weakest place has a factor of {b} (it was {a}, {need:g} is required)."
    if at_grid:
        pl += " Cieniej się nie da w tej skali, bo siatka tego nie pokaże: duża rzecz podana w skali, np. 1:20, może mieć prawdziwe cienkie płyty."
        en += " It cannot get thinner at this scale, because the grid would not show it: a large thing given to scale, e.g. 1:20, can have truly thin plates."
    return notice("made_light", pl, en, level="info")


def finest(spec: BionicSpec) -> Dict[str, Any]:
    """Settings of the densest grid, so that thin parts can be drawn; empty when it is set already or the user gave a grid of his own."""
    return {} if spec.bionic.voxel_size_mm or spec.bionic.mesh_quality == "ultra" or spec.loads.model_scale > 1.0 else {"bionic": {"mesh_quality": "ultra"}}


def at_the_grid(spec: BionicSpec, fc: Dict[str, Any], voxel_mm: float) -> bool:
    """Do parts still have much to spare, though the grid allows nothing thinner?"""
    from biotopo.engine.finish import thickness_of
    from biotopo.engine.first_fit import GRID_RESERVE

    need, by_name = float(fc.get("target_safety_factor") or 2.0), {st.name: st for st in spec.strokes}
    for r in fc.get("parts") or []:
        st = by_name.get(r["part"])
        t = thickness_of(st) if st is not None else None
        if t is not None and float(r["factor"]) > 4.0 * need and t[0] <= 1.08 * GRID_RESERVE * t[1] * voxel_mm and max(spec.bounding_box_mm) > 3000.0:
            return True
    return False

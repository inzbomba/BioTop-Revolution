"""What the critic hears about numbers and actions, and what the program reads from the answer: a short list of exact changes (`engine/mending.py`
carries it out), a separate field for "draw it anew", and the memory of what the earlier advice brought.

These words stand after all others for the critic, so they win where they differ.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from biotopo.engine import lightness, mending, purpose, rounds
from biotopo.engine.first_fit import _ORDER, factor, status
from biotopo.materials import MATERIALS
from biotopo.models import BionicSpec
from biotopo.notices import below, pl_num

FIXES, REDRAW = "fixes", "redraw"
MUCH = 3.0                                                           # this many times the needed factor is material that could go
PRETTIER, UGLIER = 0.2, 0.5                                          # marks of the critic closer than this say nothing: he does not repeat himself to a few tenths
MUCH_UGLIER = 1.0                                                    # and this much lower a mark may be for the first body that meets the required strength
LIGHTER = 0.97
WORSE = ("broken", "weaker", "lost", "soft")                         # the numbers alone say that the program has to go back


def _of(lang: str, pl: str, en: str) -> str:
    return en if lang == "en" else pl


def _kg(v: float) -> str:
    return f"{v / 1000.0:.3g} t" if v >= 1000.0 else f"{v:.3g} kg" if v >= 1.0 else f"{1000.0 * v:.0f} g"


# ------------------------------------------------------------------------------------------------ the numbers
def _points(st: Any) -> str:
    p = list(st.points)
    if len(p) > 9:                                                   # a course written densely is told with fewer points; the program finds the place by itself
        p = [p[int(i)] for i in np.linspace(0, len(p) - 1, 7).round()]
    return " ".join("[" + ",".join(f"{v:.0f}" for v in q) + "]" for q in p)


def parts_table(spec: BionicSpec, fc: Optional[Dict[str, Any]], lang: str = "pl") -> str:
    """Every part with its course, its size, its share of the mass and its smallest factor."""
    fc = fc if isinstance(fc, dict) and not fc.get("error") else {}
    need = float(fc.get("target_safety_factor") or spec.optimizer.target_safety_factor or 2.0)
    known = {r["part"]: float(r["factor"]) for r in fc.get("parts") or []}
    solid = [st for st in spec.strokes if st.kind in ("spine", "plate") and len(st.points) > 1]
    vol = {st.name: rounds._volume(st) for st in solid}
    total, rows = max(sum(vol.values()), 1e-9), []
    for st in spec.strokes:
        if st.kind == "plate":
            t = st.thickness_start or 2.0 * st.radius_start * st.flatten_z
            size = _of(lang, f"grubość {t:g}, szerokość {st.width_start or 0:g}→{st.width_end or st.width_start or 0:g}", f"thickness {t:g}, width {st.width_start or 0:g}→{st.width_end or st.width_start or 0:g}")
        else:
            size = f"r {st.radius_start:g}→{st.radius_end:g}" + (f", flatten_z {st.flatten_z:g}" if abs(st.flatten_z - 1.0) > 0.01 else "")
        said = ""
        if st.name in known:
            k = known[st.name] / need
            said = _of(lang, f"; zapas {known[st.name]:.3g} z {need:g}", f"; factor {known[st.name]:.3g} of {need:g}")
            said += _of(lang, " ZA SŁABA", " TOO WEAK") if k < 1.0 else _of(lang, f" ({k:.0f} razy za mocna)", f" ({k:.0f} times too strong)") if k >= MUCH else ""
        share = f"; {100.0 * vol[st.name] / total:.0f}% " + _of(lang, "masy", "of the mass") if st.name in vol else ""
        if st.name in spec.slimmed_to:
            left = round(100.0 * spec.slimmed_to[st.name])
            said += _of(lang, f"; już odchudzona do {left}% pierwszej grubości", f"; slimmed already to {left}% of its first thickness")
        rows.append(f"- `{st.name}` ({st.kind}) {_points(st)}; {size}{share}{said}")
    return "\n".join(rows)


def whole(spec: BionicSpec, fc: Optional[Dict[str, Any]], volume_mm3: float, lang: str = "pl") -> str:
    fc = fc if isinstance(fc, dict) and not fc.get("error") else {}
    mass = _kg(volume_mm3 * 1e-9 * float(MATERIALS[spec.material].density_kg_m3) * float(spec.loads.model_scale or 1.0) ** 3) if volume_mm3 > 0 else "?"
    if not fc:
        return _of(lang, f"masa {mass}; gotowej bryły nie sprawdzono", f"mass {mass}; the finished body was not checked")
    need, bend = float(fc.get("target_safety_factor") or 2.0), fc.get("deflection") or {}
    v = fc.get("verdict") or {}
    mm = f"{float(bend['max_mm']):.3g} mm" if bend.get("max_mm") is not None else "?"
    limit = f" (L/{float(bend['ratio']):.0f}, {_of(lang, 'zwykle dopuszcza się', 'usually allowed')} L/{float(bend.get('limit_ratio') or 250):.0f})" if bend.get("ratio") is not None else ""
    return _of(lang, f"masa {mass}; najsłabsze miejsce {factor(fc) * need:.3g}, trzeba {need:g}; ugięcie {mm}{limit}; werdykt: {v.get('label_pl') or v.get('status') or '?'}",
               f"mass {mass}; weakest place {factor(fc) * need:.3g}, {need:g} needed; deflection {mm}{limit}; verdict: {v.get('label_en') or v.get('status') or '?'}")


# ------------------------------------------------------------------------------------------------ the words
def words(spec: BionicSpec, fc: Optional[Dict[str, Any]], volume_mm3: float, memory: Sequence[Dict[str, Any]] = (), lang: str = "pl", wish: str = "", reverted: bool = False, last_round: bool = False, asked: bool = False) -> str:
    """The end of the prompt for the critic. `memory`: `remember` of the earlier rounds. `reverted`: this body was weaker, the program has gone back already.
    `asked`: the user has just asked for a change of a finished form and nobody has drawn it yet."""
    light = lightness.asked(wish) or purpose.of(spec) < 0.0
    slide = purpose.words(spec.bionic.material_purpose, lang).strip()
    out = [_of(lang, "LICZBY, KTÓRYM MASZ WIERZYĆ (z kontroli gotowej bryły; inne wartości wyżej są szacunkami):", "THE NUMBERS TO TRUST (from the check of the finished body; other values above are estimates):"),
           whole(spec, fc, volume_mm3, lang), parts_table(spec, fc, lang)]
    verdict = ((fc or {}).get("verdict") or {}).get("en" if lang == "en" else "pl")
    if verdict:
        out.insert(2, verdict)
    if slide:
        out.append(slide)
    if light:
        out.append(_of(lang, "Użytkownik chce LEKKIEJ rzeczy: odchudzanie części z wielokrotnym zapasem ma pierwszeństwo przed ozdobą.", "The user wants a LIGHT thing: slimming the parts that are many times too strong comes before ornament."))
    if asked:
        out.append(_of(lang, "Użytkownik prosi teraz o zmianę (w celu projektu). Ma ona pierwsze miejsce na liście. Jeśli potrzebuje innej sylwetki, powiedz to w polu `redraw`.",
                       "The user asks for a change now (in the aim of the project). It comes first on the list. When it needs another silhouette, say so in the field `redraw`."))
    if memory:
        out += [_of(lang, "CO DAŁY TWOJE WCZEŚNIEJSZE RADY:", "WHAT YOUR EARLIER ADVICE BROUGHT:"), *(m["en" if lang == "en" else "pl"] for m in memory),
                _of(lang, "Rady, która zepsuła wygląd albo nic nie dała, nie bronisz ani nie rozwijasz: cofnij ją (`undo`). Odrzuconej nie powtarzaj.", "Do not defend or develop advice that spoiled the looks or brought nothing: take it back (`undo`). Do not repeat what was rejected.")]
    if reverted:
        out.append(_of(lang, "Ta bryła wyszła słabsza niż poprzednia, więc program już wrócił do poprzedniej. Twoja lista zostanie wykonana na poprzedniej: daj inne poprawki niż te, które jej zaszkodziły.",
                       "This body came out weaker than the one before, so the program has gone back already. Your list will be carried out on the one before: give other changes than those that harmed it."))
    out.append(_of(lang,
        "POPRAWIASZ, A NIE TYLKO OPOWIADASZ. Program sam, w kilka sekund, wykona Twoją listę na nazwanych częściach. Reszta projektu zostaje co do znaku.\n"
        f"Dodaj do odpowiedzi JSON pole `{FIXES}`: od 3 do {mending.MOST} działań, najważniejsze pierwsze. Kolejność myślenia: odchudź to, co za mocne; wzmocnij słabe drogą sił (przesuń oś, dodaj konar, pogrub na końcu); dopiero potem upiększaj.\n"
        "Każde działanie ma `do`, `part` (dokładna nazwa z listy wyżej), liczby i `why` (powód, jedno krótkie zdanie po polsku):\n"
        '{"do":"slim","part":"kil","percent":30,"why":"…"}  odchudź (najwyżej 45%)\n'
        '{"do":"thicken","part":"konar","percent":15,"why":"…"}  pogrub (najwyżej 60%)\n'
        '{"do":"ends","part":"korzen","radius_start":40,"radius_end":14,"why":"…"}  promienie na końcach, czyli zwężenie\n'
        '{"do":"move","part":"luk","moves":[{"from":[200,-225,-230],"to":[215,-238,-290]}],"why":"…"}  przesuń punkty osi; `from` to punkt z listy. Zamiast `moves` możesz dać `points`: cały nowy przebieg, 3–8 punktów\n'
        '{"do":"remove","part":"patyk","why":"…"}  usuń\n'
        '{"do":"add","part":"nowa_nazwa","from":[0,0,0],"to":[50,20,100],"radius_start":14,"radius_end":9,"why":"…"}  dodaj konar; oba końce w innych częściach albo na podporze; zamiast `from`/`to` mogą być `points`\n'
        '{"do":"plate","part":"siedzisko","thickness":12,"width_start":400,"width_end":380,"corner_mm":60,"why":"…"}  zmień płytę; podaj tylko to, co się zmienia\n'
        '{"do":"opening","part":"otwor","radius_start":30,"why":"…"}  zmień otwór\n'
        '{"do":"soften","part":"","percent":35,"why":"…"}  łagodniejsze przejścia w całej bryle\n'
        '{"do":"undo","part":"obrecz","why":"…"}  cofnij zmianę tej części z poprzedniej rundy\n'
        "Części bliźniacze zmieniają się razem; jeśli chcesz tylko jedną, dodaj `\"alone\":true`. Sił, podpór, miejsca dla człowieka i wymiarów od użytkownika nie zmienisz. Nie pisz działań na częściach, których nie ma na liście.\n"
        f"Pole `{REDRAW}`: null. Tylko gdy sam pomysł jest zły i żadna lista go nie uratuje, wpisz jednym lub dwoma zdaniami, jaką sylwetkę narysować od nowa. To trwa kilka minut i kasuje to, co dobre, więc nie używaj tego do poprawek.\n"
        "`concrete_fix_instructions`: najwyżej dwa zdania, bez powtarzania listy." + (" To ostatnia runda: listę dostanie użytkownik jako przyciski." if last_round else ""),
        "YOU CORRECT, YOU DO NOT ONLY TELL. The program itself carries out your list on the named parts within seconds. The rest of the project stays to the letter.\n"
        f"Add the field `{FIXES}` to the JSON answer: 3 to {mending.MOST} actions, the most important first. Think in this order: slim what is too strong; strengthen what is weak by the way of the forces (move an axis, add a limb, thicken last); only then make it more beautiful.\n"
        "Every action has `do`, `part` (the exact name from the list above), numbers and `why` (the reason, one short sentence in English):\n"
        '{"do":"slim","part":"keel","percent":30,"why":"…"}  slim (45% at most)\n'
        '{"do":"thicken","part":"limb","percent":15,"why":"…"}  thicken (60% at most)\n'
        '{"do":"ends","part":"root","radius_start":40,"radius_end":14,"why":"…"}  radii at the ends, that is the taper\n'
        '{"do":"move","part":"arch","moves":[{"from":[200,-225,-230],"to":[215,-238,-290]}],"why":"…"}  move points of the axis; `from` is a point of the list. Instead of `moves` you may give `points`: the whole new course, 3–8 points\n'
        '{"do":"remove","part":"stick","why":"…"}  remove\n'
        '{"do":"add","part":"new_name","from":[0,0,0],"to":[50,20,100],"radius_start":14,"radius_end":9,"why":"…"}  add a limb; both ends in other parts or on a support; `points` instead of `from`/`to` are fine\n'
        '{"do":"plate","part":"seat","thickness":12,"width_start":400,"width_end":380,"corner_mm":60,"why":"…"}  change a plate; give only what changes\n'
        '{"do":"opening","part":"hole","radius_start":30,"why":"…"}  change an opening\n'
        '{"do":"soften","part":"","percent":35,"why":"…"}  softer transitions in the whole body\n'
        '{"do":"undo","part":"hoop","why":"…"}  take back the change of this part from the round before\n'
        "Twin parts change together; for only one of them add `\"alone\":true`. You cannot change forces, supports, the place for a person or sizes given by the user. Do not write actions on parts that are not on the list.\n"
        f"The field `{REDRAW}`: null. Only when the idea itself is wrong and no list can save it, say in one or two sentences what silhouette to draw anew. This takes minutes and wipes out what is good, so do not use it for corrections.\n"
        "`concrete_fix_instructions`: two sentences at most, without repeating the list." + (" This is the last round: the user gets the list as buttons." if last_round else "")))
    tip = (fc or {}).get("tipping")
    if isinstance(tip, dict) and tip.get("ok") is False:
        out.append(_of(lang, f"Rzecz może się naprawdę przewrócić (zapas {tip['factor']:.2g}, trzeba {tip['needed']:g}). Podpór listą nie przesuniesz: jeśli potrzebny jest szerszy rozstaw nóg, napisz to w `redraw`.",
                       f"The thing may really tip over (factor {tip['factor']:.2g}, {tip['needed']:g} needed). The list cannot move supports: when the legs have to stand wider, say so in `redraw`."))
    out.append(answer_in(lang))
    return "\n".join(out)


def answer_in(lang: str) -> str:
    """The last line of every order for the critic. Without it a critic asked in Polish answered the second round in English (trial of 30 December 2026): the prompt has names and examples in both."""
    return _of(lang, "JĘZYK: napisz po polsku całą odpowiedź, każde zdanie w `strengths`, `defects`, `concrete_fix_instructions`, `why` i `redraw`. Tylko nazwy pól, działań i części zostają bez zmian.",
               "LANGUAGE: write the whole answer in English, every sentence in `strengths`, `defects`, `concrete_fix_instructions`, `why` and `redraw`. Only names of fields, actions and parts stay as they are.")


def read(obj: Dict[str, Any]) -> Dict[str, Any]:
    """The two fields from the answer; `fixes` is missing when the critic did not give the field at all (an older critic, an answer cut short)."""
    out: Dict[str, Any] = {}
    if isinstance(obj.get(FIXES), list):
        out[FIXES] = mending.clean(obj[FIXES])
    again = obj.get(REDRAW)
    if isinstance(again, str) and again.strip().lower() not in ("", "null", "none", "nie", "no", "false"):
        out[REDRAW] = again.strip()[:900]
    return out


# ------------------------------------------------------------------------------------------------ does the corrected body stay
def _bend_ok(old: Dict[str, Any], new: Dict[str, Any]) -> bool:
    a, b = rounds._bend(old), rounds._bend(new)
    d = new.get("deflection") or {}
    return not (a and b and b > 1.05 * a and d.get("ratio") is not None and float(d["ratio"]) < float(d.get("limit_ratio") or 250.0))


def meets(fc: Any) -> bool:
    """The weakest place has the required factor, confirmed as in the verdict (whatever else the check still asks, e.g. about buckling)."""
    return isinstance(fc, dict) and (fc.get("spot") or {}).get("status") != "unclear" and not fc.get("error") and status(fc) not in ("fail", "error") and factor(fc) >= 1.0


def first_to_meet(old: Any, new: Any) -> bool:
    """From "does not meet the requirement" to "meets it", with a verdict that is not worse."""
    return meets(new) and not meets(old) and isinstance(old, dict) and _ORDER.get(status(new), 0) >= _ORDER.get(status(old), 0)


def takes_place(old: Dict[str, Any], new: Dict[str, Any]) -> Tuple[bool, str]:
    """Does a corrected body take the place of the best one so far? {fc, volume, looks, whole: one sound piece}. (yes or no, why): broken, weaker, lost, soft, first, uglier, same (heavier and no better), even (no worse and no heavier), prettier, lighter, stronger.

    Never when it meets the requirements worse; then for its looks at a verdict that is not worse, or for less mass or more strength when it looks no worse."""
    if new["whole"] < old["whole"]:
        return False, "broken"
    a, b, better = old.get("fc") or {}, new.get("fc") or {}, []
    if a and not a.get("error"):
        if not b or b.get("error"):
            return False, "broken"
        if meets(a) and not meets(b):                                # no mark for the looks buys back a requirement that was met
            return False, "lost"
        fa, fb = min(factor(a), 1.0), min(factor(b), 1.0)            # over the need more is not better
        if _ORDER.get(status(b), 0) < _ORDER.get(status(a), 0) or fb < 0.99 * fa:
            return False, "weaker"
        if not _bend_ok(a, b):
            return False, "soft"
        if first_to_meet(a, b) and (new.get("looks") is None or old.get("looks") is None or new["looks"] > old["looks"] - MUCH_UGLIER):
            return True, "first"
        better = ["stronger"] if _ORDER.get(status(b), 0) > _ORDER.get(status(a), 0) or fb > 1.02 * fa else []
    if old["volume"] > 0 and 0 < new["volume"] < LIGHTER * old["volume"]:
        better.append("lighter")
    if new.get("looks") is not None and old.get("looks") is not None:
        if new["looks"] <= old["looks"] - UGLIER:
            return False, "uglier"
        if new["looks"] >= old["looks"] + PRETTIER:
            better.append("prettier")
    if not better and 0 < new["volume"] <= 1.001 * old["volume"]:    # small corrections add up: one that costs nothing stays
        return True, "even"
    return (True, better[0]) if better else (False, "same")


_WHY = {"first": ("pierwsza spełnia wymaganą wytrzymałość", "it is the first to meet the required strength"), "lost": ("przestała spełniać wymaganą wytrzymałość", "it no longer meets the required strength"),
        "broken": ("nie wyszła jako jedna zdrowa bryła", "it did not come out as one sound body"), "weaker": ("gorzej spełnia wymagania", "it meets the requirements worse"), "soft": ("za bardzo się ugina", "it bends too much"),
        "uglier": ("krytyk ocenił ją niżej", "the critic marked it lower"), "same": ("cięższa, a niczego nie zyskała", "it is heavier and gained nothing"), "even": ("nie gorsza i nie cięższa", "it is no worse and no heavier"), "prettier": ("ładniejsza, a werdykt nie gorszy", "it looks better at a verdict that is not worse"),
        "lighter": ("lżejsza, a werdykt nie gorszy", "it is lighter at a verdict that is not worse"), "stronger": ("lepiej spełnia wymagania", "it meets the requirements better")}


def why_words(stays: bool, why: str, old: Optional[Dict[str, Any]] = None, new: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """`old`, `new`: what `takes_place` compared; with them the sentence tells the numbers, and what the critic thought of the looks."""
    pl, en = _WHY[why]
    if why in ("first", "lost") and old and new:
        need = float((new.get("fc") or {}).get("target_safety_factor") or 2.0)
        a, b = (below(factor(q["fc"]) * need, need, 3) for q in (old, new))
        n = f"{need:g}"
        pl, en = f"{pl} (najsłabsze miejsce {pl_num(a)} → {pl_num(b)}, trzeba {pl_num(n)})", f"{en} (weakest place {a} → {b}, {n} needed)"
        if old.get("looks") is not None and new.get("looks") is not None:
            if why == "first" and new["looks"] < old["looks"]:
                pl, en = f"{pl}, a krytyk ocenił ją tylko trochę niżej", f"{en}, and the critic marked it only a little lower"
            if why == "lost" and new["looks"] > old["looks"]:
                pl, en = f"{pl}, choć krytykowi podoba się bardziej", f"{en}, though the critic likes it more"
    return {"pl": f"Ta runda zostaje: {pl}." if stays else f"Ta runda odpada: {pl}. Zostaje wcześniejsza.", "en": f"This round stays: {en}." if stays else f"This round is dropped: {en}. The earlier one stays."}


def remember(n: int, done: Sequence[Dict[str, Any]], skipped: Sequence[Dict[str, Any]], old: Dict[str, Any], new: Dict[str, Any], spec: BionicSpec, stays: bool, why: str) -> Dict[str, str]:
    """One line about a round for the critic of the next one: what was done, what it brought, and what could not be done."""
    out = {}
    for lang in ("pl", "en"):
        def marks(v: Dict[str, Any], _l: str = lang) -> str:
            return whole(spec, v.get("fc"), v["volume"], _l) + (f"; {_of(_l, 'ocena wyglądu', 'mark for the looks')} {v['looks']:g}" if v.get("looks") is not None else "")

        text = _of(lang, f"Runda {n}: ", f"Round {n}: ") + ("; ".join(r[lang] for r in done) or _of(lang, "nic nie dało się zrobić", "nothing could be done")) + ". "
        text += _of(lang, f"Przed: {marks(old)}. Po: {marks(new)}. ", f"Before: {marks(old)}. After: {marks(new)}. ") + why_words(stays, why, old, new)[lang]
        if skipped:
            text += _of(lang, " Nie wykonano: ", " Not done: ") + "; ".join(r[lang] for r in skipped) + "."
        out[lang] = "- " + text
    return out


def just_done(n: int, done: Sequence[Dict[str, Any]], skipped: Sequence[Dict[str, Any]], old: Dict[str, Any], new: Dict[str, Any], spec: BionicSpec) -> Dict[str, str]:
    """The same line for the round the critic is about to judge: its numbers are known, its looks are for him to say."""
    out = {}
    for lang in ("pl", "en"):
        mark = f"; {_of(lang, 'ocena wyglądu', 'mark for the looks')} {old['looks']:g}" if old.get("looks") is not None else ""
        text = _of(lang, f"Runda {n}, ta na obrazie: ", f"Round {n}, the one in the picture: ") + "; ".join(r[lang] for r in done) + ". "
        text += _of(lang, f"Przed: {whole(spec, old.get('fc'), old['volume'], lang)}{mark}. Po: {whole(spec, new.get('fc'), new['volume'], lang)}. Oceń, czy naprawdę wygląda lepiej niż przed zmianą.",
                    f"Before: {whole(spec, old.get('fc'), old['volume'], lang)}{mark}. After: {whole(spec, new.get('fc'), new['volume'], lang)}. Judge whether it really looks better than before the change.")
        if skipped:
            text += _of(lang, " Nie wykonano: ", " Not done: ") + "; ".join(r[lang] for r in skipped) + "."
        out[lang] = "- " + text
    return out

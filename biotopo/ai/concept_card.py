"""Concept card: one self-contained HTML file for a client (PL and EN) and the same data as JSON.

Every number carries its origin: computed in BioTop (only the program can write this), computed by the agent, or an
estimate. Differences against the ordinary solution are computed here from the agent's figures. All texts are escaped and
the page runs no scripts: the language switch is plain CSS.
"""

from __future__ import annotations

import base64
import html
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from biotopo.ai.concept_process import concept_dir, remarks, steps_of
from biotopo.ai.design_knowledge import CRITERIA
from biotopo.notices import pl_num

NOT_A_BUILDING_DESIGN = {
    "pl": "To jest koncepcja, a nie projekt do budowy. Przed wykonaniem rzecz musi zaprojektować i sprawdzić uprawniony projektant.",
    "en": "This is a concept, not a design for construction. Before it is made, a qualified engineer has to design and verify it.",
}
SOURCES = {
    "biotop": ("policzone w BioTopie", "computed in BioTop"),
    "agent": ("policzone przez agenta", "computed by the agent"),
    "estimate": ("szacunek", "estimate"),
}
CASE_NAMES = {
    "full": ("cała powierzchnia", "everywhere"), "half_x-": ("połowa długości (od strony −X)", "half of the length (−X side)"), "half_x+": ("połowa długości (od strony +X)", "half of the length (+X side)"),
    "half_y-": ("jeden bok (−Y)", "one side (−Y)"), "side_y+": ("jeden bok (+Y)", "one side (+Y)"), "thermal": ("temperatura", "temperature"),
}
Pair = Dict[str, str]


def _pair(pl: str, en: str) -> Pair:
    return {"pl": pl, "en": en}


def _engineer_list(check: Dict[str, Any], dev: Dict[str, Any], extra: List[Pair]) -> List[Pair]:
    """What the engineer must verify: from the material, size, loads and notices of the check, then the agent's own points."""
    mat = str(check.get("material") or "")
    size = max(check.get("size_mm") or [0.0])
    out: List[Pair] = [_pair("obciążenia i ich kombinacje według obowiązujących norm", "loads and their combinations according to the applicable codes")]
    if any(k in mat for k in ("concrete", "geopolymer")):
        out += [_pair("zbrojenie, otulina, zarysowanie i pełzanie betonu", "reinforcement, cover, cracking and creep of concrete")]
    elif mat in ("gl24h", "wood_composite"):
        out += [_pair("wilgotność, kierunek włókien i łączniki w drewnie", "moisture, grain direction and fasteners in timber")]
    elif mat in ("alsi10mg", "ti64", "ss316l"):
        out += [_pair("spoiny lub jakość wydruku metalu, zmęczenie i korozja", "welds or quality of the printed metal, fatigue and corrosion")]
    elif mat:
        out += [_pair("wytrzymałość prawdziwego materiału: warstwy druku, temperatura, starzenie", "strength of the real material: print layers, temperature, ageing")]
    if check.get("tension") and check["tension"]["max_mpa"] > check["tension"]["limit_mpa"]:
        t = check["tension"]
        where = ", ".join(f"{v:.0f}" for v in t["at_mm"])
        out.append(_pair(f"rozciąganie do {pl_num(format(t['max_mpa'], '.1f'))} MPa w miejscu [{where}] mm: czym zostanie przejęte",
                         f"tension of up to {t['max_mpa']:.1f} MPa at [{where}] mm: what will take it"))
    if (dev.get("proof") or {}).get("element_count"):
        out += [_pair("styki, kotwy i łączniki: program liczył bryłę jak jednolitą", "joints, anchorages and fasteners: the program treated the body as one piece") if check else _pair("styki, kotwy i łączniki", "joints, anchorages and fasteners"),
                _pair("każdy etap montażu i podnoszenie elementów", "every stage of assembly and the lifting of elements")]
    if check:
        out.append(_pair("przewrócenie i przesunięcie: w kontroli podpory trzymają bryłę, więc tego nie liczono", "tipping over and sliding: in the check the supports hold the body, so they were not computed"))
    if "first_frequency_hz" not in (check.get("facts") or {}) and size > 3000.0:
        out.append(_pair("drgania: w tej kontroli ich nie policzono", "vibrations: they were not computed in this check"))
    if "buckling_factor" not in (check.get("facts") or {}) and size > 1000.0:
        out.append(_pair("wyboczenie cienkich części: w tej kontroli go nie policzono", "buckling of thin parts: it was not computed in this check"))
    if size > 2000.0:
        out.append(_pair("fundamenty lub podłoże, pożar, wiatr, trwałość i dostępność", "foundations or ground, fire, wind, durability and accessibility"))
    seen, res = set(), []
    for p in out + extra:
        if (p["pl"], p["en"]) not in seen:
            seen.add((p["pl"], p["en"]))
            res.append(p)
    return res


def _comparison(card: Dict[str, Any], facts: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    c = card.get("comparison")
    if not c:
        return None
    rows = []
    for r in c["rows"]:
        val, src, label, unit = r["concept"], r["concept_source"], r["label"], r["unit"]
        if isinstance(val, str):                               # a number of the program keeps the program's own name and unit
            f = facts[val.removeprefix("biotop:")]
            val, src, label, unit = f["value"], "biotop", f["label"], f["unit"]
        val, classic = float(val), float(r["classic"])
        diff = 100.0 * (val - classic) / abs(classic) if abs(classic) > 1e-12 else None
        diff = None if diff is None else round(diff, 1)
        wins = None if diff is None or r["better"] == "none" or abs(diff) < 1.0 else ((diff < 0) == (r["better"] == "lower"))
        rows.append({"label": label, "unit": unit, "concept": val, "concept_source": src, "classic": classic, "classic_source": r["classic_source"],
                     "difference_pct": diff, "concept_better": wins})
    return {"classic_name": c["classic_name"], "assumptions": c["assumptions"], "classic_wins": c["classic_wins"], "rows": rows}


def build_card(dossier: Dict[str, Any], image: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """All data of the card; the HTML shows exactly this."""
    st = dossier["steps"]
    get = lambda k, part="data": (st.get(k) or {}).get(part) or {}                        # noqa: E731
    card, check = get("card"), get("check", "proof")
    facts = check.get("facts") or {}
    numbers = [{"label": f["label"], "value": f["value"], "unit": f["unit"], "source": "biotop", "how": _pair(
        f"kontrola gotowej bryły, siatka {pl_num(format(check.get('h_mm') or 0, 'g'))} mm", f"finished-body check, grid {check.get('h_mm') or 0:g} mm")} for f in facts.values()]
    numbers += get("check").get("own_numbers") or []
    choice = get("choice")
    variants = [{"id": v["id"], "name": v["name"], "principle": v["principle"], "idea": v["idea"], "image": (get("variants", "proof").get("images") or {}).get(v["id"]) or dossier["files"][v["image"]]["file"], "numbers": v["numbers"],
                 "scores": (choice.get("scores") or {}).get(v["id"]), "total": (get("choice", "proof").get("totals") or {}).get(v["id"]),
                 "chosen": v["id"] == choice.get("chosen"), "rejected_because": (choice.get("rejected") or {}).get(v["id"])} for v in get("variants").get("variants") or []]
    skipped = [{"step": s.id, "title": _pair(*s.title), "reason": st[s.id]["reason"]} for s in steps_of(dossier["scope"]) if (st.get(s.id) or {}).get("state") == "skipped"]
    forces = get("forces")
    data = {
        "schema": "biotopo.concept_card.v1", "concept_id": dossier["id"], "created_at": dossier["created_at"], "author": dossier.get("author") or "", "scope": dossier["scope"],
        "title": card["title"], "idea": card["idea"], "horizon": card["horizon"], "image": image and {"file": image["file"], "origin": image["origin"]},
        "should_win": forces.get("should_win"), "load_path": forces.get("load_path"), "worst_cases": forces.get("worst_cases") or [],
        "load_n": (get("forces", "proof")).get("load_n"),
        "check": {k: check.get(k) for k in ("verdict", "body_source", "material_name", "size_mm", "load_n", "load_cases", "notices", "h_mm", "elements", "program_version", "picture")} if check else None,
        "numbers": numbers, "variants": variants, "choice_reason": choice.get("reason"),
        "development": {**get("development", "proof"), **get("development")} if (st.get("development") or {}).get("state") == "passed" else None,
        "comparison": _comparison(card, facts), "no_comparison_reason": card.get("no_comparison_reason"),
        "risks": card["risks"], "engineer_checks": _engineer_list(check, st.get("development") or {}, card.get("engineer_checks") or []),
        "skipped_steps": skipped, "remarks": remarks(dossier), "not_a_building_design": NOT_A_BUILDING_DESIGN,
        "sources": {k: _pair(*v) for k, v in SOURCES.items()},
    }
    data["missing_translations"] = _untranslated(data)
    return data


def _untranslated(data: Any, where: str = "") -> List[str]:
    out: List[str] = []
    if isinstance(data, dict):
        if set(data) == {"pl", "en"}:
            return [f"{where}.{k}" for k in ("pl", "en") if not str(data[k]).strip()]
        for k, v in data.items():
            out += _untranslated(v, f"{where}.{k}" if where else str(k))
    elif isinstance(data, list):
        for i, v in enumerate(data):
            out += _untranslated(v, f"{where}[{i}]")
    return out


# ------------------------------------------------------------------------------------------- HTML
def _num(v: float, lang: str) -> str:
    v = float(v)
    s = f"{v:,.0f}".replace(",", " ") if abs(v) >= 10_000 else f"{v:.4g}"
    return pl_num(s) if lang == "pl" else s


_CSS = """
:root{--ink:#1c2a26;--soft:#5a6b65;--line:#d9e2dd;--bg:#f4f6f3;--card:#fff;--b:#0f766e;--a:#9a5b00;--e:#6b7280}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1000px;margin:0 auto;padding:28px 22px 60px}h1{font-size:2rem;line-height:1.15;margin:.2em 0}h2{font-size:1.2rem;margin:2.2em 0 .6em}h3{font-size:1rem;margin:.6em 0 .2em}
p{margin:.4em 0}.idea{font-size:1.2rem;color:#2f423c;max-width:46em}.hero{width:100%;max-height:560px;object-fit:contain;background:#e9eeea;border-radius:12px;margin:14px 0 4px;display:block}
.cap,.soft{color:var(--soft);font-size:.88rem}.banner{border-left:4px solid var(--a);background:#fff7e8;padding:12px 16px;border-radius:6px;margin:16px 0}.verdict{border-left:4px solid var(--e);background:#eef0ee;padding:12px 16px;border-radius:6px}
.verdict.pass,.verdict.ok{border-color:var(--b);background:#eaf5f2}.verdict.fail{border-color:#b42318;background:#fdecea}.verdict.incomplete,.verdict.none{border-color:var(--a);background:#fff7e8}
table{width:100%;border-collapse:collapse;background:var(--card);border-radius:8px;overflow:hidden}th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}th{font-size:.82rem;color:var(--soft);font-weight:600}td.n{white-space:nowrap;font-variant-numeric:tabular-nums}
.scroll{overflow-x:auto}.src{display:inline-block;font-size:.76rem;padding:1px 8px;border-radius:9px;border:1px solid currentColor;white-space:nowrap}.src.biotop{color:var(--b)}.src.agent{color:var(--a)}.src.estimate{color:var(--e)}
.checked{margin:12px 0;max-width:420px}.checked img{width:100%;border-radius:8px;border:1px solid var(--line);display:block}
.vars{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px}.var{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}.var.on{border:2px solid var(--b)}.var img{width:100%;height:170px;object-fit:contain;background:#eef2ef;border-radius:6px}
.tag{color:var(--b);font-weight:700;font-size:.85rem}ul,ol{margin:.3em 0;padding-left:1.3em}li{margin:.25em 0}
.lang{position:absolute;opacity:0}.bar{display:flex;justify-content:flex-end;gap:6px}.bar label{cursor:pointer;padding:3px 12px;border:1px solid var(--line);border-radius:14px;font-size:.85rem;background:#fff}
#l-pl:checked~main .bar label[for=l-pl],#l-en:checked~main .bar label[for=l-en]{background:var(--ink);color:#fff}#l-pl:checked~main .en,#l-en:checked~main .pl{display:none}.lang:focus-visible~main .bar label{outline:2px solid var(--b)}
@media print{.bar{display:none}body{background:#fff}h2{break-after:avoid}.var,tr{break-inside:avoid}}@media(max-width:600px){h1{font-size:1.5rem}main{padding:18px 14px 40px}}
"""


class _Page:
    """Writes every text twice, for both languages; the CSS shows one."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.rows = folder, []                                       # type: Path, List[str]

    @staticmethod
    def esc(t: Any) -> str:
        return html.escape(str(t), quote=True)

    def two(self, p: Any, tag: str = "span") -> str:
        """A bilingual text; a missing translation shows the other language with a mark."""
        if not isinstance(p, dict):
            return self.esc(p or "")
        out = []
        for lang, other in (("pl", "en"), ("en", "pl")):
            t = str(p.get(lang) or "").strip()
            body = self.esc(t).replace("\n", "<br>") if t else f"{self.esc(p.get(other) or '')} <small>({other.upper()})</small>"
            out.append(f'<{tag} class="{lang}" lang="{lang if t else other}">{body}</{tag}>')
        return "".join(out)

    def both(self, pl: str, en: str, tag: str = "span") -> str:
        return self.two({"pl": pl, "en": en}, tag)

    def num(self, v: Any, unit: str = "") -> str:
        u = f" {self.esc(unit)}" if unit else ""
        return f'<span class="pl">{_num(v, "pl")}{u}</span><span class="en">{_num(v, "en")}{u}</span>'

    def src(self, key: str) -> str:
        return f'<span class="src {key}">{self.both(*SOURCES[key])}</span>'

    def img(self, name: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{16}\.jpg", str(name)):
            return ""
        return "data:image/jpeg;base64," + base64.b64encode((self.folder / name).read_bytes()).decode("ascii")

    def add(self, *parts: str) -> None:
        self.rows.extend(parts)

    def h2(self, pl: str, en: str) -> None:
        self.add(f"<h2>{self.both(pl, en)}</h2>")

    def items(self, rows: List[Any], tag: str = "ul") -> None:
        self.add(f"<{tag}>", *[f"<li>{self.two(r)}</li>" for r in rows], f"</{tag}>")


_ORIGIN = {"screen": ("Widok z ekranu BioTopu", "View from the BioTop screen"), "render": ("Render programu BioTop", "Rendered by BioTop"), "agent": ("Obraz od agenta", "Picture from the agent")}


def render_html(d: Dict[str, Any], folder: Path) -> str:
    p = _Page(folder)
    p.add('<div class="bar"><label for="l-pl">Polski</label><label for="l-en">English</label></div>', f"<h1>{p.two(d['title'])}</h1>", f'<p class="idea">{p.two(d["idea"])}</p>')
    if d["image"]:
        cap = p.both(*_ORIGIN.get(d["image"]["origin"], _ORIGIN["agent"]))
        p.add(f'<img class="hero" alt="" src="{p.img(d["image"]["file"])}"><p class="cap">{cap}</p>')
    p.add(f'<div class="banner">{p.two(d["not_a_building_design"])}</div>')
    if d["horizon"] == "future":
        p.add(f'<div class="banner">{p.both("Koncepcja przyszłości: dzisiejsza technologia jeszcze nie pozwala jej wykonać.", "A concept for the future: today’s technology cannot make it yet.")}</div>')
    if d["skipped_steps"] or d["remarks"]:
        p.add('<div class="banner">', f"<strong>{p.both('Czego nie zrobiono', 'What was not done')}</strong><ul>",
              *[f"<li>{p.both('Pominięty krok', 'Skipped step')} „{p.two(s['title'])}”: {p.two(s['reason'])}</li>" for s in d["skipped_steps"]],
              *[f"<li>{p.two(r)}</li>" for r in d["remarks"]], "</ul></div>")
    c = d["check"]
    p.h2("Czy wytrzyma", "Does it hold")
    if c:
        v = c["verdict"]
        size = " × ".join(f"{x:.4g}" for x in c.get("size_mm") or [])
        p.add(f'<div class="verdict {p.esc("incomplete" if v.get("condition") else v["status"])}">{p.esc(v["icon"])} <strong>{p.two({"pl": v["pl"], "en": v["en"]})}</strong><br><span class="soft">{p.two({k: (c.get("body_source") or {}).get(k, "") for k in ("pl", "en")})}; '
              f'{p.esc(c.get("material_name") or "")}; {p.both(pl_num(size), size)} mm; {p.both("obciążenie", "load")} {p.num(c.get("load_n") or 0, "N")}</span></div>')
        if c.get("picture"):                                   # drawn by the program from the body it checked: another body cannot hide behind nice pictures
            p.add(f'<figure class="checked"><img alt="" src="{p.img(c["picture"])}"><figcaption class="cap">{p.both("Sprawdzona bryła, narysowana przez program", "The checked body, drawn by the program")}</figcaption></figure>')
        cases = [str(n) for n in c.get("load_cases") or [] if n]
        if cases:
            p.add(f"<p class=soft>{p.both('Policzone układy obciążenia:', 'Load arrangements computed:')} {p.both(*(', '.join(CASE_NAMES.get(n, (n, n))[i] for n in cases) for i in (0, 1)))}</p>")
        if c["notices"]:
            p.items([{"pl": n["pl"], "en": n["en"]} for n in c["notices"]])
    else:
        p.add(f'<div class="verdict none"><strong>{p.both("Bryły nie sprawdzono w BioTopie.", "The body was not checked in BioTop.")}</strong></div>')
    if d["numbers"]:
        p.h2("Najważniejsze liczby", "Key numbers")
        p.add(f'<div class="scroll"><table><tr><th>{p.both("Wielkość", "Quantity")}</th><th>{p.both("Wartość", "Value")}</th><th>{p.both("Skąd", "Origin")}</th><th>{p.both("Jak", "How")}</th></tr>',
              *[f"<tr><td>{p.two(n['label'])}</td><td class=n>{p.num(n['value'], n['unit'])}</td><td>{p.src(n['source'])}</td><td class=soft>{p.two(n['how'])}</td></tr>" for n in d["numbers"]], "</table></div>")
    if d["should_win"]:
        p.h2("Założenia i droga sił", "Aim and load path")
        p.add(f"<p>{p.two(d['should_win'])}</p><p>{p.two(d['load_path'])}</p>")
        if d["worst_cases"]:
            p.add(f"<p class=soft>{p.both('Najgorsze układy obciążenia:', 'Worst load arrangements:')}</p>")
            p.items(d["worst_cases"])
    if d["variants"]:
        p.h2("Rozważone formy", "Forms considered")
        p.add('<div class="vars">')
        for v in d["variants"]:
            on = v["chosen"]
            p.add(f'<div class="var{" on" if on else ""}"><img alt="" src="{p.img(v["image"])}">', f"<h3>{p.esc(v['id'])}. {p.two(v['name'])}</h3>",
                  f'<div class="tag">{p.both("wybrana", "chosen")}</div>' if on else "", f"<p>{p.two(v['principle'])}</p><p>{p.two(v['idea'])}</p>",
                  *[f"<p class=soft>{p.two(n['label'])}: {p.num(n['value'], n['unit'])} {p.src(n['source'])}</p>" for n in v["numbers"]],
                  f"<p class=soft>{p.both('Odpadła:', 'Rejected:')} {p.two(v['rejected_because'])}</p>" if v["rejected_because"] else "", "</div>")
        p.add("</div>")
        if d["choice_reason"]:
            p.add(f"<h3>{p.both('Dlaczego ta', 'Why this one')}</h3><p>{p.two(d['choice_reason'])}</p>")
        if all(v["scores"] for v in d["variants"]):
            p.add(f'<div class="scroll"><table><tr><th>{p.both("Ocena 1–5 (autora)", "Mark 1–5 (by the author)")}</th>', *[f"<th>{p.esc(v['id'])}</th>" for v in d["variants"]], "</tr>",
                  *[f"<tr><td>{p.both(*t)}</td>" + "".join(f"<td class=n>{p.esc(v['scores'][k])}</td>" for v in d["variants"]) + "</tr>" for k, t in CRITERIA], "</table></div>")
    dev = d["development"]
    if dev:
        p.h2("Elementy i montaż", "Elements and assembly")
        if dev.get("one_piece"):
            p.add(f"<p>{p.two(dev['why'])}</p>")
        else:
            p.add(f'<div class="scroll"><table><tr><th>{p.both("Element", "Element")}</th><th>{p.both("Sztuk", "Count")}</th><th>{p.both("Masa jednego", "Mass of one")}</th><th>{p.both("Wymiary [mm]", "Size [mm]")}</th></tr>',
                  *[f"<tr><td>{p.two(e['name'])}</td><td class=n>{p.esc(e['count'])}</td><td class=n>{p.num(e['mass_kg'], 'kg')}</td><td class=n>{' × '.join(f'{x:.0f}' for x in e['size_mm'])}</td></tr>" for e in dev["elements"]],
                  f"</table></div><p class=cap>{p.src('agent')}</p>")
            p.add(f"<p>{p.two(dev['joints'])}</p>")
            p.items(dev["assembly"], "ol")
    cmp_ = d["comparison"]
    p.h2("Porównanie ze zwykłym rozwiązaniem", "Compared with the ordinary solution")
    if cmp_:
        p.add(f"<p>{p.two(cmp_['classic_name'])}. {p.two(cmp_['assumptions'])}</p>")
        p.add(f'<div class="scroll"><table><tr><th></th><th>{p.both("Koncepcja", "Concept")}</th><th>{p.both("Zwykłe", "Ordinary")}</th><th>{p.both("Różnica", "Difference")}</th></tr>')
        for r in cmp_["rows"]:
            pct = "" if r["difference_pct"] is None else f"{r['difference_pct']:+.{0 if abs(r['difference_pct']) >= 10 else 1}f}%"
            diff = "–" if r["difference_pct"] is None else p.both(pl_num(pct), pct)
            word = {True: p.both(" lepiej", " better"), False: p.both(" gorzej", " worse"), None: ""}[r["concept_better"]]
            p.add(f"<tr><td>{p.two(r['label'])}</td><td class=n>{p.num(r['concept'], r['unit'])}<br>{p.src(r['concept_source'])}</td><td class=n>{p.num(r['classic'], r['unit'])}<br>{p.src(r['classic_source'])}</td><td class=n>{diff}{word}</td></tr>")
        p.add(f"</table></div><p>{p.both('Zwykłe rozwiązanie jest lepsze tu:', 'The ordinary solution is better here:')} {p.two(cmp_['classic_wins'])}</p>")
    else:
        p.add(f"<p>{p.two(d['no_comparison_reason'])}</p>")
    p.h2("Ryzyka", "Risks")
    p.items(d["risks"])
    p.h2("Co musi sprawdzić projektant", "What the engineer must verify")
    p.items(d["engineer_checks"])
    who = p.esc(d["author"]) if d["author"] else p.both("agent", "agent")
    ver = p.esc((c or {}).get("program_version") or "")
    p.add(f'<p class="cap" style="margin-top:2.5em">{p.both("Autor koncepcji:", "Concept by:")} {who}. {p.both("Prowadzenie i kontrola: BioTop", "Guided and checked with BioTop") if c else p.both("Prowadzenie: BioTop", "Guided by BioTop")} {ver}. {p.esc(d["created_at"])}. {p.two(d["not_a_building_design"])}</p>')
    title = p.esc(d["title"].get("pl") or d["title"].get("en"))
    return ('<!doctype html><html lang="pl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src data:; style-src 'unsafe-inline'\">"
            f"<title>{title}</title><style>{_CSS}</style></head><body><input class=lang type=radio name=l id=l-pl checked aria-label=\"Polski\"><input class=lang type=radio name=l id=l-en aria-label=\"English\"><main>"
            + "".join(p.rows) + "</main></body></html>")


def write_card(folder: Path, dossier: Dict[str, Any], image: Optional[Dict[str, Any]]) -> Tuple[Path, Path, Dict[str, Any]]:
    d = concept_dir(folder, dossier["id"])
    data = build_card(dossier, image)
    page, js = d / "karta-koncepcji.html", d / "karta-koncepcji.json"
    texts = {page: render_html(data, d), js: json.dumps(data, ensure_ascii=False, indent=1, allow_nan=False)}
    ready = {dst: dst.with_name(f".{dst.name}.{uuid.uuid4().hex[:8]}.tmp") for dst in texts}
    try:
        for dst, tmp in ready.items():                         # both are on the disk before either is replaced
            tmp.write_text(texts[dst], encoding="utf-8")
        for dst, tmp in ready.items():
            os.replace(tmp, dst)
    finally:
        for tmp in ready.values():
            tmp.unlink(missing_ok=True)
    return page, js, data

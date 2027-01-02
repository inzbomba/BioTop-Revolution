"""The guide that goes with the parts: one self-contained HTML page per language, made to be printed.

It says only what was checked: outlines on the plates, the order and the direction of every step. No promises about
strength; the joints have not been calculated and the set has not been printed.
"""

from __future__ import annotations

import base64
import os
from concurrent.futures import ThreadPoolExecutor
from html import escape
from typing import Any, Dict, List, Optional, Sequence

import manifold3d as mf
import numpy as np

from biotopo.print3d.dowels import list_text, of_parts
from biotopo.print3d.step_pictures import light_mesh, picture

CSS = """
@page{size:A4;margin:14mm}
*{box-sizing:border-box}
body{margin:0 auto;max-width:190mm;padding:8mm 4mm;font:11pt/1.45 Georgia,'Times New Roman',serif;color:#14201c;background:#fff}
h1{font-size:23pt;line-height:1.15;margin:0 0 2mm}h2{font-size:14.5pt;margin:9mm 0 3mm;padding-bottom:1mm;border-bottom:1.2pt solid #097854;break-after:avoid}
p{margin:0 0 2.5mm}.facts{font-size:12pt}.small{font-size:9.3pt;color:#44534e}.warn{border-left:3pt solid #b4690e;padding-left:3mm}
img,svg{display:block;max-width:100%;height:auto}.cover{width:78%;margin:2mm auto 4mm}
table{border-collapse:collapse;width:100%;font-size:9.6pt}th,td{text-align:left;padding:1mm 2mm;border-bottom:.4pt solid #c5cfcb}th{font-weight:600}td:last-child{overflow-wrap:anywhere}tr{break-inside:avoid}
.swatch{display:inline-block;width:4mm;height:4mm;border:.4pt solid #333;vertical-align:-.7mm;margin-right:1.5mm;print-color-adjust:exact;-webkit-print-color-adjust:exact}
.plates{display:grid;grid-template-columns:1fr 1fr;gap:5mm}.plate,.step{break-inside:avoid}.plate b{display:block;margin-bottom:1mm}
.step{display:grid;grid-template-columns:14mm 1fr;margin:0 0 6mm}.step>b{font-size:22pt;line-height:1;color:#097854}.step img{width:88%;margin:1mm 0}.step p.do{font-size:12pt}
ul{margin:0 0 3mm;padding-left:5mm}li{margin-bottom:1mm}
@media(max-width:600px){.plates{grid-template-columns:1fr}.step{grid-template-columns:10mm 1fr}.step img,.cover{width:100%}}
"""

T = {
    "title": ("Jak to złożyć", "How to put it together"),
    "parts": ("Części", "Parts"), "part": ("Część", "Part"), "size": ("Wymiary na stole", "Size on the bed"), "plate": ("Stół", "Plate"), "file": ("Plik", "File"), "supports": ("Podpory", "Supports"),
    "add_brim": ("mały styk ze stołem, dodaj brim", "little contact with the bed, add a brim"),
    "yes": ("raczej potrzebne", "probably needed"), "no": ("raczej nie", "probably not"),
    "plates": ("Stoły do druku", "Plates to print"), "steps": ("Składanie", "Assembly"), "seams": ("Szwy", "Seams"), "before": ("Zanim zaczniesz", "Before you start"),
    "no_plan": ("Instrukcji krok po kroku nie ma", "There are no step-by-step instructions"),
    "dry": ("Złóż wszystko najpierw na sucho, a kleju użyj dopiero, gdy każda część wchodzi do końca.", "Put everything together dry first and reach for the glue only when every part goes all the way in."),
    "front": ("Prawo, lewo, przód i tył w opisie kroków odnoszą się do modelu oglądanego z przodu. Obrazy pokazują go z prawej strony od przodu, a gdy ruchu nie byłoby widać, z innego miejsca.",
              "Right, left, front and back in the steps refer to the model seen from the front. The pictures show it from the front right or, when the move would not be visible, from another side."),
    "grey": ("Kolor ma część, którą dokładasz w danym kroku. Szare już stoją.", "The part you add in a step is in colour. The grey ones are already in place."),
    "checked": ("Program policzył, że części nie nachodzą na siebie i że droga każdego kroku jest wolna.", "The program has calculated that the parts do not overlap and that the way in is free in every step."),
    "unproven": ("Tego zestawu nikt jeszcze nie wydrukował. Wytrzymałości łączeń nie liczono: zanim obciążysz całość, sprawdź ją ostrożnie.", "Nobody has printed this set yet. The strength of the joints was not calculated: test the whole with care before you load it."),
    "petals": ("Płatki (pąk, liana, kielichy, korona) najłatwiej wychodzą, gdy gałąź stoi na stole. Na leżącej wiszą w powietrzu i potrzebują drobnych podpór; oczyść je przed składaniem.",
               "Petals (bud, liana, calyx, crown) print best when the branch stands on the bed. On a branch lying down they hang in the air and need small supports; clean them before assembly."),
    "gap_from": ("Luz 0,10 mm pochodzi z jednej próby: PLA, szwy ok. 10 mm. Na innej drukarce, z innego materiału albo przy dużo większych szwach najpierw wydrukuj małą próbę.",
                 "The 0.10 mm gap comes from one test print: PLA, seams of about 10 mm. With another printer, another material or much larger seams, print a small sample first."),
    "hold": ("Pąk i lianę wkręcaj, trzymając obie części tuż przy łączeniu. Nie skręcaj za stopę ani za daleki koniec: cienka gałąź może pęknąć.",
             "Turn a bud or a liana in while holding both parts close to the joint. Do not twist by the foot or the far end: a thin branch may break."),
    "brim": ("Przed składaniem usuń resztki obrzeża (brim) z krawędzi szwów.", "Before assembly remove what is left of the brim from the edges of the seams."),
    "gluing": ("Sklej każde łączenie na całej powierzchni styku. Kształt ustawia części i ułatwia składanie, a wiąże je klej. Na sucho składaj do przymiarki albo gdy rzecz jest lekka.",
               "Glue every joint over its whole face. The shape lines the parts up and makes assembly easier, the glue binds them. Dry assembly is for a trial fit or for light things."),
    "click": ("Kielich i gładki kielich: ustaw kropki jedna nad drugą i wciskaj prosto do drugiego kliknięcia. Po pierwszym można jeszcze rozłączyć, po drugim trzyma na stałe, więc najpierw przymierz. Część siada do ok. 2 mm głębiej niż na obrazku. Drukuj z plików plates/*.3mf: łączenie stoi tam pionowo, a podpory slicera ustaw „tylko ze stołu”, żeby nie weszły między płatki. Gdy mimo to musisz rozebrać, odginaj na boki, nie szarp: może pęknąć. Przy dużej sile daj w środek kroplę kleju. Nie stawaj na tak złączonej gałęzi: ściskana mocno wzdłuż osi może pęknąć przy łączeniu.",
              "Calyx and smooth calyx: bring the dots into one line and push straight until the second click. After the first one it can still be taken apart, after the second one it holds for good, so try the fit first. The part goes in up to about 2 mm deeper than in the picture. Print from the plates/*.3mf files: the joint stands upright there; set the supports of the slicer to “on build plate only”, so that none get between the petals. If you must take it apart all the same, bend it to the sides, do not jerk: it may break. For a large force put a drop of glue inside. Do not stand on a branch joined like this: pressed hard along its length it may crack at the joint."),
    "hidden": ("Szwy schowane: płatki są w środku, na zewnątrz widać jedną falistą linię. Pąk i lianę kręć w prawo, aż ta linia się zejdzie. Zaczepiają słabiej niż widoczne.",
               "Hidden seams: the petals are inside and one wavy line shows outside. Turn a bud or a liana to the right until that line closes. They hook less than visible ones."),
    "stl_flat": ("Pliki plates/*.3mf mają części ułożone na stołach. Pliki STL leżą na płaskiej stronie cięcia.", "The plates/*.3mf files have the parts laid out on the plates. The STL files lie on the flat side of the cut."),
    "stl_bone": ("Pliki plates/*.3mf mają części ułożone na stołach. Pliki STL leżą tak samo, każda część osobno.", "The plates/*.3mf files have the parts laid out on the plates. The STL files lie the same way, each part on its own."),
    "inside": ("Środek jak w kości", "A middle like in a bone"), "cut": ("Przekrój gotowej części", "A cut through the finished part"), "mass": ("Masa, w nawiasie pełna", "Mass, full one in brackets"), "how": ("Jak to wydrukować", "How to print it"),
    "stl": ("Pliki plates/*.3mf mają części ułożone na stołach. Pliki STL pokazują te same części na miejscach w modelu.", "The plates/*.3mf files have the parts laid out on the plates. The STL files hold the same parts where they belong in the model."),
}


def _mm(values: Sequence[float], pl: bool) -> str:
    return " × ".join(f"{float(v):.0f}" for v in values) + " mm"


def _colours(rows: Sequence[Dict[str, Any]]) -> Dict[int, str]:
    return {int(r["index"]): str(r.get("color_hex") or "#8ab6a4") for r in rows}


def plate_svg(plate: Dict[str, Any], bed: Sequence[float], colours: Dict[int, str], labels: Dict[int, str]) -> str:
    """The plate seen from above, in its real proportions."""
    w, d = float(bed[0]), float(bed[1])
    font = max(w, d) / 22.0
    grid = "".join(f'<path d="M{x:.0f} 0V{d:.0f}" stroke="#dfe6e3" stroke-width="{w / 500:.2f}"/>' for x in np.arange(0, w + 1, 50 if w > 120 else 20)) + "".join(
        f'<path d="M0 {d - y:.0f}H{w:.0f}" stroke="#dfe6e3" stroke-width="{w / 500:.2f}"/>' for y in np.arange(0, d + 1, 50 if d > 120 else 20))
    shapes = []
    for p in plate["parts"]:
        path = "".join("M" + "L".join(f"{x:.1f} {d - y:.1f}" for x, y in loop) + "Z" for loop in p["outline_mm"])
        big = max(p["outline_mm"], key=len, default=[[0, 0]])
        x, y = _inside(p["outline_mm"]) if len(big) > 2 else big[0]
        shapes.append(f'<path d="{path}" fill="{colours[p["part_id"]]}" fill-rule="evenodd" stroke="#26302c" stroke-width="{w / 400:.2f}"/>'
                      f'<text x="{x:.1f}" y="{d - y + font * 0.35:.1f}" font-size="{font:.1f}" text-anchor="middle" font-family="Arial,sans-serif" font-weight="700" paint-order="stroke" stroke="#fff" stroke-width="{font / 5:.1f}">{escape(labels[p["part_id"]])}</text>')
    return f'<svg viewBox="{-w / 100:.1f} {-d / 100:.1f} {w * 1.02:.1f} {d * 1.02:.1f}" role="img"><rect width="{w:.0f}" height="{d:.0f}" fill="#fafbfa" stroke="#26302c" stroke-width="{w / 300:.2f}"/>{grid}{"".join(shapes)}</svg>'


def _inside(loops: Sequence[Sequence[Sequence[float]]]) -> Sequence[float]:
    """A point well inside the outline, for the number."""
    from PIL import Image, ImageDraw
    from scipy.ndimage import distance_transform_edt

    pts = np.concatenate([np.asarray(q) for q in loops])
    lo, step = pts.min(0), max(float(np.ptp(pts, axis=0).max()) / 120.0, 1e-6)
    w, h = (np.ceil(np.ptp(pts, axis=0) / step).astype(int) + 3).tolist()
    img = Image.new("1", (w, h))
    draw = ImageDraw.Draw(img)
    for q in sorted(loops, key=lambda r: -abs(_area(r))):
        draw.polygon([tuple(p) for p in (np.asarray(q) - lo) / step + 1], fill=1 if _area(q) > 0 else 0)
    y, x = np.unravel_index(int(np.argmax(distance_transform_edt(np.asarray(img)))), (h, w))
    return [float(lo[0] + (x - 1) * step), float(lo[1] + (y - 1) * step)]


def _area(loop: Sequence[Sequence[float]]) -> float:
    p = np.asarray(loop, dtype=np.float64)
    q = np.roll(p, -1, 0)
    return 0.5 * float((p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]).sum())


def make_pictures(parts: Sequence[mf.Manifold], rows: Sequence[Dict[str, Any]], plan: Dict[str, Any], labels: Dict[int, str]) -> Dict[str, Any]:
    """{cover, steps: {number: png}} for both languages at once."""
    light = {int(r["index"]): light_mesh(m) for r, m in zip(rows, parts)}
    colours = _colours(rows)
    short = {i: t[:14] for i, t in labels.items()}

    def one(s: Dict[str, Any]) -> bytes:
        here = {i: light[i] for i in sorted((*s["moving"], *s["fixed"]))}
        return picture(here, colours, {i: short[i] for i in here}, s["moving"], s["direction"], s["apart_mm"], s.get("twist"), s.get("motion"))

    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:       # array work: threads really run side by side here
        cover = pool.submit(picture, light, colours, short)
        steps = dict(zip([s["step"] for s in plan["steps"]], pool.map(one, plan["steps"])))
        return {"cover": cover.result(), "steps": steps}


def guide_html(lang: str, project: str, rows: Sequence[Dict[str, Any]], layout: Dict[str, Any], plan: Dict[str, Any], seams: Sequence[Dict[str, Any]], notices: Sequence[Dict[str, str]],
               clearance_mm: Any, pictures: Dict[str, Any], labels: Dict[int, str], stl_flat: bool = False, middle: Optional[Dict[str, Any]] = None, section: str = "") -> str:
    pl = lang == "pl"
    t = lambda key: T[key][0 if pl else 1]      # noqa: E731
    say = lambda o: escape(str((o or {}).get("pl" if pl else "en") or ""))      # noqa: E731
    img = lambda png, cls="", alt="": f'<img{" class=" + chr(34) + cls + chr(34) if cls else ""} alt="{escape(alt)}" src="data:image/png;base64,{base64.b64encode(png).decode()}">'      # noqa: E731
    colours = _colours(rows)
    where = {p["part_id"]: (q["plate"], p) for q in layout["plates"] for p in q["parts"]}
    many = clearance_mm if isinstance(clearance_mm, dict) else None       # different joints may have different gaps
    size = "" if clearance_mm is None else many["text"][lang] if many else f"{f'{clearance_mm:.2f}'.replace('.', ',') if pl else f'{clearance_mm:.2f}'} mm"
    gap = "" if not size else f" Luz w szwach: {size}." if pl else f" Gap in the seams: {size}."
    n, k = len(rows), len(plan["steps"])
    count = f"Części: {n}. Stoły: {layout['plates_count']}. Kroki: {k}." if pl else f"Parts: {n}. Plates: {layout['plates_count']}. Steps: {k}."
    if n == 1:
        count = f"Części: 1. Stoły: {layout['plates_count']}." if pl else f"Parts: 1. Plates: {layout['plates_count']}."
    head = t("how" if n == 1 else "title")
    before = [t("stl_bone" if middle else "stl_flat" if stl_flat else "stl"), *([t("brim")] if n > 1 else []), *([t("dry"), t("checked"), t("unproven")] if plan["ready"] else [t("unproven")] if n > 1 else [])]
    styles = {str(s.get("style")) for s in seams}
    if styles & {"grown_bud", "grown_liana", "grown_calyx", "grown_smooth"}:
        before.insert(1, t("petals"))
    if any(s.get("look") == "hidden" for s in seams):
        before.insert(-1, t("hidden"))
    if any(s.get("glue") == "drop" for s in seams):
        before.insert(-1, t("click"))
    if any(s.get("glue") == "full" for s in seams):
        before.insert(-1, t("gluing"))
    if styles & {"grown_bud", "grown_liana"}:
        before.insert(-1, t("hold"))
    pins = of_parts(rows)
    if pins:
        before.insert(0, list_text(pins)["pl" if pl else "en"])
    if many and many.get("from_test_print"):
        before.insert(1, t("gap_from"))
    out = [f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(project)}: {head}</title><style>{CSS}</style></head><body>',
           f'<h1>{escape(project.replace("_", " "))}</h1><p class="facts">{head}. {count}{gap}</p>', img(pictures["cover"], "cover", project),
           f'<h2>{t("before")}</h2><ul>{"".join(f"<li>{escape(b)}</li>" for b in before)}</ul>']
    out += [f'<p class="warn">{say(q)}</p>' for q in notices]
    if middle:
        out.append(f'<h2>{t("inside")}</h2>' + "".join(f'<p{" class=" + chr(34) + "warn" + chr(34) if q["code"] == "bone_core_print" else ""}>{say(q)}</p>' for q in middle["notices"]))
        if section:
            out.append(f'<div style="width:46%;margin:2mm 0 3mm">{section}</div><p class="small">{t("cut")} {escape(labels[middle["section_part"]])}.</p>')
    weight = {r["part"]: r for r in middle["parts"]} if middle else {}
    grams = lambda v: f"{v:.0f}" if v >= 10 else f"{v:.1f}".replace(".", ",") if pl else f"{v:.1f}"      # noqa: E731
    mass = lambda i: f"<td>{grams(weight[i]['mass_g'])} g ({grams(weight[i]['mass_full_g'])} g)</td>" if weight else ""      # noqa: E731
    table = []
    for r in rows:
        i = int(r["index"])
        plate, p = where.get(i, (None, None))
        table.append(f'<tr><td><span class="swatch" style="background:{colours[i]}"></span><strong>{escape(labels[i])}</strong></td><td>{_mm(p["size_mm"], pl) if p else "–"}</td><td>{plate or "–"}</td>'
                     f'<td>{(t("yes") if p["supports"] else t("no")) + (", " + t("add_brim") if p["narrow_base"] else "") if p else "–"}</td>{mass(i)}<td>{escape(str(r["filename"]))}</td></tr>')
    out.append(f'<h2>{t("parts")}</h2><table><thead><tr>{"".join(f"<th>{t(h)}</th>" for h in ("part", "size", "plate", "supports", *(("mass",) if weight else ()), "file"))}</tr></thead><tbody>{"".join(table)}</tbody></table>')
    drawn = "".join(f'<div class="plate"><b>{t("plate")} {q["plate"]}</b>{plate_svg(q, layout["bed_mm"], colours, labels)}</div>' for q in layout["plates"])
    out.append(f'<h2>{t("plates")}</h2><p class="small">{_mm(layout["bed_mm"], pl)}</p><div class="plates">{drawn}</div>')
    if layout["not_placed"]:
        who = ", ".join(escape(labels[i]) for i in layout["not_placed"])
        out.append(f'<p class="warn">{"Na stole nie mieszczą się części" if pl else "These parts do not fit the bed"}: {who}.</p>')
    if n > 1:
        out.append(f'<h2>{t("steps")}</h2>')
    if n == 1:
        pass
    elif plan["ready"]:
        out.append(f'<p class="small">{t("grey")} {t("front")}</p>')
        by_number = {q["seam"]: q for q in seams}
        for s in plan["steps"]:
            why = [by_number[q] for q in s.get("seams") or [] if q in by_number]
            told = "".join(f'<p class="small">{escape(labels[q["parts"][0]])}–{escape(labels[q["parts"][1]])}: {say(q["why"]) or say(q["name"])}</p>' for q in why)
            out.append(f'<div class="step"><b>{s["step"]}</b><div><p class="do">{say(s["text"])}</p>{img(pictures["steps"][s["step"]], "", str(s["text"]["pl" if pl else "en"]))}{told}</div></div>')
    else:
        out.append(f'<p class="warn"><strong>{t("no_plan")}.</strong> {say(plan["why"])}</p>')
    out.append("</body></html>")
    return "".join(out)

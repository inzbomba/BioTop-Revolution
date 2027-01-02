"""Cuts across the branches a person points at, in any direction: a point on the branch, and if wished the joint, the gap and the way in of that place.

`site_split` cuts the whole model with a plane; here every cut touches only its own branch. The seam takes away a thin sheet of material, the gap, and
what falls apart are the parts. A branch held at both ends therefore needs two points. World frame, mm.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np

from biotopo.engine.cancel import report_progress
from biotopo.print3d import grown_seams as gs
from biotopo.print3d import seam_places as sp
from biotopo.print3d import split_check as sc

STYLES = ("grown_bud", "grown_liana", "grown_calyx", "grown_smooth", "grown_suture", "bio_wave_2d", "flat")


class Sheet:
    """The two plain seams as fields: a flat cut and a wave along the branch section, glued, straight along the branch."""

    def __init__(self, sec: gs.Section, wave: bool) -> None:
        self.sec, self.name = sec, "wave" if wave else "flat"
        self.cycles = max(1.0, round(sec.long / 28.0 * 2.0) * 0.5) if wave else 0.0
        self.height = min(0.055 * sec.long + 1.0, 5.0, 0.72 * sec.long / (2.0 * math.pi * max(self.cycles, 1.0))) if wave else 0.0
        self.span = (-self.height - 1.0, self.height + 1.0)
        c = np.array([*sec.centre, 0.0])
        self.motion = gs.Motion("straight", np.array([0.0, 0.0, 1.0]), c, travel=2.0 * self.height + 2.0, seat=tuple(c), reach=0.55 * max(sec.long, sec.short))

    def field(self, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        if not self.cycles:
            return z + 0.0 * x + 0.0 * y
        s = (x - self.sec.centre[0]) * self.sec.along[0] + (y - self.sec.centre[1]) * self.sec.along[1]
        return z - self.height * np.sin(2.0 * math.pi * self.cycles * np.clip(s / self.sec.long, -0.5, 0.5))


def _refuse(pl: str, en: str, code: str = "bad_place", suggest: Optional[Dict[str, Any]] = None) -> Exception:
    from biotopo.print3d.site_split import SplitRefused

    return SplitRefused(pl, en, code, suggest)


def _wanted(s: Dict[str, Any], eng: Any, given: Dict[str, int]) -> None:
    """The joints of this place, in order. What somebody chose is never replaced silently: without consent (`allow_substitute`) a joint that cannot be used here is refused."""
    from biotopo.print3d.site_split import JOINTS, auto_order

    own = s["place"]["joint"]
    s["asked"] = [own] if own != "auto" else [] if eng.mode == "auto" else list(eng.styles)
    glued = [q for q in auto_order(s["site"]) if q in STYLES and JOINTS[q]["family"] == "field"]
    ranked = [own] if own != "auto" else [q for q in eng._queue(s["site"], given) if q in s["asked"]] if s["asked"] else auto_order(s["site"])
    s["ruled"] = [(q, sp.two("działa tylko przy cięciu płaszczyzną przez cały model", "it works only with a plane cut through the whole model")) for q in ranked if q not in STYLES] if s["asked"] else []
    s["queue"] = [q for q in ranked if q in STYLES]
    s["offer"] = next((q for q in glued if q not in s["asked"]), None) if s["asked"] else None      # what the program would put here with consent
    if s["asked"] and not s["queue"] and not eng.allow_substitute:
        names = [", ".join(f"„{JOINTS[q]['pl']}”" for q in s["asked"]), ", ".join(f"“{JOINTS[q]['en']}”" for q in s["asked"])]
        there = [", ".join(JOINTS[q][k] for q in STYLES) for k in ("pl", "en")]
        many = len(s["asked"]) > 1
        offer = JOINTS[s["offer"] or "flat"]
        raise _refuse(f"Cięcie {s['i']}: {names[0]} {'działają' if many else 'działa'} tylko przy cięciu płaszczyzną przez cały model, a nie na wskazanej gałęzi. Tu możesz wybrać: {there[0]}. Proponuję „{offer['pl']}” z klejem albo tryb Auto.",
                      f"Cut {s['i']}: {names[1]} {'work' if many else 'works'} only with a plane cut through the whole model, not on a branch you point at. Here you can choose: {there[1]}. I suggest a “{offer['en']}” with glue, or Auto mode.",
                      "joint_does_not_fit", _offer(s))
    if s["asked"] and eng.allow_substitute:
        s["queue"] += [q for q in glued if q not in s["queue"]]


def _offer(s: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The proposal that goes with a refusal of a joint somebody chose."""
    return {"split_mode": "auto", **({"or": {"allow_substitute": True, "style": s["offer"]}} if s["offer"] else {})} if s["asked"] else None


def read_places(raw: Optional[Sequence[Any]]) -> List[Dict[str, Any]]:
    """Checked settings: [{point_mm, joint, clearance_mm, slide_direction}]; anything unclear is refused in plain words."""
    out = []
    for i, q in enumerate(raw or [], start=1):
        q = q if isinstance(q, dict) else getattr(q, "model_dump", dict)()
        try:
            p = np.asarray(q["point_mm"], dtype=np.float64).reshape(3)
            d = None if q.get("slide_direction") is None else np.asarray(q["slide_direction"], dtype=np.float64).reshape(3)
            gap = None if q.get("clearance_mm") is None else float(q["clearance_mm"])
            n = None if q.get("normal") is None else np.asarray(q["normal"], dtype=np.float64).reshape(3)
        except (KeyError, TypeError, ValueError) as exc:
            raise _refuse(f"Cięcie {i}: podaj punkt na gałęzi (point_mm: x, y, z).", f"Cut {i}: give a point on the branch (point_mm: x, y, z).", "bad_request") from exc
        joint = str(q.get("joint") or "auto").strip().lower()
        if joint != "auto" and joint not in STYLES:
            raise _refuse(f"Cięcie {i}: nieznane łączenie „{joint}”. Dozwolone: auto, {', '.join(STYLES)}.", f"Cut {i}: unknown joint “{joint}”. Allowed: auto, {', '.join(STYLES)}.", "bad_request")
        if not np.isfinite(p).all() or (d is not None and (not np.isfinite(d).all() or not 1e-9 < float(np.abs(d).max()) < 1e9)) or (gap is not None and not 0.05 <= gap <= 0.6):
            raise _refuse(f"Cięcie {i}: punkt i kierunek to trzy liczby, a luz mieści się między 0,05 a 0,6 mm.", f"Cut {i}: the point and the direction are three numbers, and the gap is between 0.05 and 0.6 mm.", "bad_request")
        look = q.get("look")
        if look not in (None, "visible", "hidden"):
            raise _refuse(f"Cięcie {i}: wygląd szwu to visible (widoczny) albo hidden (schowany).", f"Cut {i}: the look of a seam is visible or hidden.", "bad_request")
        if n is not None and not (np.isfinite(n).all() and 1e-6 < float(np.linalg.norm(n)) < 1e6):
            raise _refuse(f"Cięcie {i}: kierunek gałęzi to trzy liczby.", f"Cut {i}: the direction of the branch is three numbers.", "bad_request")
        cut = q.get("cut")
        out.append({"point": p, "cut": None if cut is None else int(cut), "axis": None if n is None else n / np.linalg.norm(n), "joint": joint, "gap": gap, "hidden": None if look is None else look == "hidden", "slide": None if d is None else d / np.linalg.norm(d)})
    most = 60 if any(q["cut"] is not None for q in out) else 24
    if len(out) > most:
        raise _refuse(f"Wskaż najwyżej {most} miejsc cięcia.", f"Point at no more than {most} places.", "bad_request")
    return out


def planned(man: mf.Manifold, places: Sequence[Dict[str, Any]]) -> List[Tuple[int, float, float, List[Dict[str, Any]]]]:
    """Cuts made one after another, each across the piece that holds its places then (`split_proposals`): [(axis, at, at, places)]. A place added by hand, without a number, becomes the last cut,
    square to the axis of the model that runs closest to its branch."""
    size = float(np.linalg.norm(sc.box(man)[3:] - sc.box(man)[:3]))
    groups: Dict[Any, List[Dict[str, Any]]] = {}
    for i, p in enumerate(places):
        groups.setdefault(p["cut"] if p["cut"] is not None else f"own {i}", []).append(p)
    out = []
    for key in sorted(groups, key=lambda k: (isinstance(k, str), k if isinstance(k, int) else 0, str(k))):
        group = groups[key]
        q = _inside(man, group[0]["point"], size)
        if q is None:
            raise _refuse("W jednym ze wskazanych punktów nie ma bryły. Wskaż miejsce na modelu.", "There is no body at one of the points. Point at the model.")
        along = group[0]["axis"] if group[0]["axis"] is not None else _axis(man, q, size)[0]
        a = int(np.argmax(np.abs(along)))
        at = float(np.median([p["point"][a] for p in group])) if isinstance(key, int) else float(q[a])
        out.append((a, at, at, [{**p, "point": p["point"] if isinstance(key, int) else q} for p in group]))
    return out


def _inside(man: mf.Manifold, p: np.ndarray, size: float) -> Optional[np.ndarray]:
    """A point in the middle of the branch at `p`, which usually lies on the skin, where somebody clicked; a point inside the body stays where it is."""
    if _holds(man, p, 0.95):
        return p
    from trimesh.triangles import closest_point

    t = sc.to_trimesh(man)
    on = closest_point(t.triangles, np.broadcast_to(p, (len(t.faces), 3)))
    far = np.linalg.norm(on - p, axis=1)
    i = int(np.argmin(far))
    q, n = on[i], t.face_normals[i]
    if float(far[i]) > max(6.0, 0.03 * size) and float((p - q) @ n) > 0.0:      # inside the body any depth is fine
        return None
    hit = man.ray_cast((q - 0.02 * n).tolist(), (q - (size + 10.0) * n).tolist())
    return None if not hit else 0.5 * (q + np.asarray(hit[0].position))


def piece_at(comps: Sequence[mf.CrossSection], p: np.ndarray) -> Optional[mf.CrossSection]:
    """The piece of a section that really holds the point `p` (a rod inside a tube lies in the box of both), else the one whose box is nearest."""
    if len(comps) > 1:
        dot = mf.CrossSection.circle(0.4, 12).translate([float(v) for v in p])
        inside = [c for c in comps if float((c ^ dot).area()) > 0.2 * float(dot.area())]
        if inside:
            return inside[0]
    far = [float(np.linalg.norm(np.maximum(np.maximum(np.asarray(c.bounds())[:2] - p, p - np.asarray(c.bounds())[2:]), 0.0))) + 1e-3 * float(c.area()) ** 0.5 for c in comps]
    return comps[int(np.argmin(far))] if comps else None


def _axis(man: mf.Manifold, q: np.ndarray, size: float) -> Tuple[np.ndarray, float]:
    """Direction of the branch at `q`: the one in which its section is smallest. Returns it with the area."""
    r = 0.06 * size + 25.0
    crop = man ^ mf.Manifold.sphere(r, 32).translate(q.tolist())
    k = np.arange(120) + 0.5
    z = 1.0 - k / 120.0                                                   # directions spread evenly over half a sphere
    a = k * math.pi * (3.0 - math.sqrt(5.0))
    dirs = np.column_stack([np.sqrt(1.0 - z * z) * np.cos(a), np.sqrt(1.0 - z * z) * np.sin(a), z])

    def area(d: np.ndarray) -> float:
        own = piece_at([c for c in crop.transform(gs.frame(q, d).tolist()).slice(0.0).decompose() if float(c.area()) > 1.0], np.zeros(2))
        return float(own.area()) if own is not None else math.inf

    got = [area(d) for d in dirs]
    best, least = dirs[int(np.argmin(got))], min(got)
    for step in (0.16, 0.06):
        e1, e2 = gs.frame(q, best)[0, :3], gs.frame(q, best)[1, :3]
        for u in (-1, 0, 1):
            for v in (-1, 0, 1):
                d = best + step * (u * e1 + v * e2)
                d = d / np.linalg.norm(d)
                here = area(d)
                if here < least:
                    best, least = d, here
    if not math.isfinite(least):
        raise ValueError("no branch")
    return best, least


def _where_it_clicks(eng: Any, man: mf.Manifold, i: int, place: Dict[str, Any], q: np.ndarray, axis: np.ndarray) -> Tuple[np.ndarray, np.ndarray, Optional[Dict[str, Any]]]:
    """A joint that clicks was chosen for this place. Where it cannot click here, the nearest place on the same branch where it can; (point, axis, what was moved and why)."""
    from biotopo.print3d import click_places as cp

    style = place["joint"] if place["joint"] != "auto" else eng.styles[0] if eng.mode == "manual" and eng.styles else ""
    hidden = eng.hidden if place["hidden"] is None else place["hidden"]
    if style not in sp.wc.CLICKS or place["slide"] is not None or place.get("chosen_by") == "program" or hidden and style == "grown_calyx":
        return q, axis, None
    report_progress(f"Cięcie {i}: sprawdzam, czy łączenie tu zaskoczy…", f"Cut {i}: seeing whether the joint can click here…")
    bad, _got = cp.try_place(eng, man, q, axis, style, build=True)
    if bad is None or not cp.separates(man, q, axis):                    # held at the other end too: several joints close at once, and no shift will make them click
        return q, axis, None
    report_progress(f"Cięcie {i}: {bad['pl']}. Szukam lepszego miejsca na tej gałęzi…", f"Cut {i}: {bad['en']}. Looking for a better place on this branch…")
    got = cp.nearest(eng, man, q, axis, style)
    if got is None:
        return q, axis, None
    return got["point"], got["axis"], {"mm": round(got["far"], 1), "to": [round(float(v), 1) for v in got["point"]], "why": bad}


def cut_branches(eng: Any, man: mf.Manifold, places: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Cut the model at the given places. Fills parts, seams and cuts of the engine; returns {"parts", "steps"} like `SiteSplitter.split`."""
    from biotopo.print3d.site_split import JOINTS, SplitRefused, _Cut, _perimeter, click_facts, joint_fits, row_of

    size = float(np.linalg.norm(sc.box(man)[3:] - sc.box(man)[:3]))
    spots: List[Dict[str, Any]] = []
    for i, p in enumerate(places, start=1):
        q = _inside(man, p["point"], size)
        if q is None:
            raise _refuse(f"Cięcie {i}: w tym punkcie nie ma gałęzi. Wskaż miejsce na modelu.", f"Cut {i}: there is no branch at this point. Point at the model.")
        try:
            axis = p["axis"] if p.get("axis") is not None else _axis(man, q, size)[0]
        except ValueError as exc:
            raise _refuse(f"Cięcie {i}: w tym punkcie nie ma gałęzi. Wskaż miejsce na modelu.", f"Cut {i}: there is no branch at this point. Point at the model.") from exc
        q, axis, moved = _where_it_clicks(eng, man, i, p, q, axis)
        spots.append({"i": i, "place": p, "axis": axis if axis[int(np.argmax(np.abs(axis)))] > 0 else -axis, "q": q, "moved": moved, "gap": p["gap"] if p["gap"] is not None else eng.g})
    # Branches that run the same way get one common direction, so that they can go together.
    free = list(spots)
    while free:
        first = free[0]["axis"]
        same = [b for b in free if abs(float(b["axis"] @ first)) > math.cos(math.radians(6.0))]
        m = sum(np.sign(b["axis"] @ first) * b["axis"] for b in same)
        for b in same:
            b["common"] = m / np.linalg.norm(m)
        free = [b for b in free if not any(b is q for q in same)]
    for s in spots:
        s["rot"] = gs.frame(np.zeros(3), s["common"])[:, :3]
        cut = _Cut([man], 0, 0.0, s["gap"], eng.nozzle, rot=s["rot"], at_point=s["q"])
        if not cut.sites:
            raise _refuse(f"Cięcie {s['i']}: w tym punkcie nie ma gałęzi. Wskaż miejsce na modelu.", f"Cut {s['i']}: there is no branch at this point. Point at the model.")
        site = cut.sites[0]
        eng._load_site(cut, 0, site)
        site.update({"tried": [], "spot": None, "grown": None, "known": {}, "among_small": False, "wants_hidden": eng.hidden if s["place"]["hidden"] is None else s["place"]["hidden"], "perimeter": max(_perimeter(site["comp"]), 1e-6)})
        s.update({"cut": cut, "site": site})
    if len(spots) + 1 > eng.max_parts + 1:
        eng._too_many()
    # What falls apart: thin flat sheets first.
    sheets = [s["site"]["comp"].offset(1.2).extrude(0.1).translate([0.0, 0.0, s["cut"].at - 0.05]).transform(np.column_stack([s["rot"].T, np.zeros(3)]).tolist()) for s in spots]
    plain = [p for p in (man - mf.Manifold.batch_boolean(sheets, mf.OpType.Add)).decompose() if float(p.volume()) > 1.0]
    if len(plain) > eng.max_parts:
        eng._too_many()
    for s in spots:
        s["ends"] = _ends(plain, s)
        if None in s["ends"]:
            raise _refuse(f"Cięcie {s['i']}: przekrój w tym miejscu jest zbyt poszarpany. Przesuń punkt wzdłuż gałęzi.", f"Cut {s['i']}: the section is too ragged here. Move the point along the branch.")
        if s["ends"][0] == s["ends"][1]:
            raise _refuse(f"Cięcie {s['i']} niczego nie oddziela: ta gałąź trzyma się modelu także z drugiej strony. Wskaż drugie miejsce, w którym ma się rozłączyć.",
                          f"Cut {s['i']} separates nothing: this branch is held by the model at its other end too. Point at the second place where it should come apart.", "not_divided")
    # Order: the largest piece stands, the others are put on one after another; places that close in one move share the way in.
    vol = [float(p.volume()) for p in plain]
    mounted, waiting, order = {int(np.argmax(vol))}, sorted(range(len(plain)), key=lambda k: -vol[k])[1:], []
    while waiting:
        w = next((k for k in waiting if any(k in s["ends"] and set(s["ends"]) <= mounted | {k} for s in spots)), None)
        if w is None:
            raise _refuse("Te części modelu nie łączą się ze sobą.", "These parts of the model are not joined to one another.", "not_divided")
        order.append((w, [s for s in spots if w in s["ends"] and set(s["ends"]) <= mounted | {w}]))
        mounted.add(w)
        waiting.remove(w)
    given: Dict[str, int] = {}
    for _w, pack in order:
        for s in pack:
            s["pack"] = pack
            s["site"]["alone"], s["site"]["bundle"], s["site"]["single"] = len(pack) == 1, list(range(len(pack))), len(pack) == 1
            s["upper"] = s["ends"][1] == _w
            _wanted(s, eng, given)
        _choose_way(pack, joint_fits, eng)
        for s in pack:
            given[s["style"]] = given.get(s["style"], 0) + 1
    slim, bodies = man, [s["cut"].bodies for s in spots]
    while True:
        for s in spots:
            if s["place"]["gap"] is None:
                s["gap"] = eng.gap(s["style"], s["site"])
        if eng.swell or any(s["site"]["click"] for s in spots):
            for s in [q for q in spots if q["site"]["click"]]:            # is there room for the sepals; if not, the calyx for glue
                try:
                    sp.swell(s["cut"].bodies[0], s["spot"])
                except sp.NoPlace as exc:
                    eng.no_wedge(s["site"], exc.why)
                    _choose_way(s["pack"], joint_fits, eng)
                    s["gap"] = eng.gap(s["style"], s["site"]) if s["place"]["gap"] is None else s["place"]["gap"]
            more = [m.transform(np.column_stack([s["rot"].T, np.zeros(3)]).tolist()) for s in spots if s["style"] in sp.GROWN and (eng.swell or s["site"]["click"]) for m in [sp.swell(s["cut"].bodies[0], s["spot"])] if m is not None]
            if more:
                man = mf.Manifold.batch_boolean([slim, *more], mf.OpType.Add)
                for s in spots:
                    s["cut"].bodies = [man.transform(np.column_stack([s["rot"], np.zeros(3)]).tolist())]
        gaps: List[mf.Manifold] = []
        try:
            for s in spots:
                report_progress(f"Wycinam łączenie {len(gaps) + 1} z {len(spots)}…", f"Cutting joint {len(gaps) + 1} of {len(spots)}…")
                gaps.append(_grow(s))
            break
        except SplitRefused:                                             # the shape itself had no room: with consent the next joint in the queue, from the start
            s = spots[len(gaps)]
            if not (s["asked"] and eng.allow_substitute) or s["queue"].index(s["style"]) + 1 >= len(s["queue"]):
                raise
            s["ruled"].append((s["style"], s["no_room"]))
            s["queue"] = s["queue"][s["queue"].index(s["style"]) + 1:]
            man = slim
            for q, b in zip(spots, bodies):
                q["cut"].bodies = b
            for q in s["pack"]:
                q["site"].pop("need", None)
            _choose_way(s["pack"], joint_fits, eng)
    if man is not slim:
        eng.swollen.append(man - slim)
    whole = man - mf.Manifold.batch_boolean(gaps, mf.OpType.Add)
    pieces = [p for p in whole.decompose() if float(p.volume()) > 1.0]
    parts: List[mf.Manifold] = [None] * len(plain)                         # type: ignore[list-item]
    taken: List[int] = []
    for k in range(len(plain)):                                           # the same parts, now with their real seams
        marks = [s["grown"]["below" if s["ends"][0] == k else "above"] for s in spots if k in s["ends"]]
        inside = [i for i, p in enumerate(pieces) if all(_holds(p, m) for m in marks)]
        if len(inside) != 1 or inside[0] in taken or (k == len(plain) - 1 and len(pieces) != len(plain)):      # a bridge left behind, or a piece chipped off
            who = next(s["i"] for s in spots if k in s["ends"])
            raise _refuse(f"Cięcie {who}: w tym miejscu szew nie rozdziela gałęzi do końca. Przesuń punkt o kilka milimetrów albo wybierz inne łączenie.",
                          f"Cut {who}: the seam does not separate the branch completely here. Move the point by a few millimetres or choose another joint.", "not_divided")
        parts[k] = pieces[inside[0]]
        taken.append(inside[0])
    first = len(eng.parts)
    eng.parts += parts
    eng.origin_of += [0] * len(parts)
    eng.removed += float(man.volume()) - sum(float(p.volume()) for p in parts)
    for s in spots:
        g, site, back = s["grown"], s["site"], s["rot"].T
        style = s["style"]
        eng.used[style] = eng.used.get(style, 0) + 1
        seam = s["spot"]["seam"]
        bb = sc.box(g["not_low"])
        eng.seams.append({
            "style": style, "kind": site["kind"], "load": site["load"], "size_mm": [round(site["long"], 1), round(site["thick"] if site["kind"] in ("plate", "tube", "shell") else site["short"], 1)],
            "center_mm": g["centre"], "normal": g["axis"], "tried": site["tried"], "site": site, "spots": [(q, 0.0) for q in g["skin"]], "cut": s["i"], "grid": [(g["below"], g["above"])], "side_a": g["below"], "side_b": g["above"],
            "ball": min(0.4, 0.15 * site["inscribed"]), "slope_deg": round(math.degrees(math.atan(2.0 * math.pi * seam.cycles * seam.height / max(seam.sec.long, 1e-6))), 1) if isinstance(seam, Sheet) else 0.0, "lean_deg": 0.0, "lock_box": bb, "clearance_mm": s["gap"], "gap_mm": s["gap"], "own_gap": s["place"]["gap"] is not None, "hidden": bool(site["quiet"]), "shows": site["shows"], "among": [[first + 1 + k] for k in s["ends"]],
            "grown": {"height_mm": round(2.0 * seam.height if isinstance(seam, Sheet) else seam.span[1] - seam.span[0] - 3.0, 1), **({"petals": seam.n} if hasattr(seam, "n") else {"lobes": seam.lobes, "neck_mm": round(seam.neck, 1)} if hasattr(seam, "lobes") else {}), "shifted_mm": s["spot"]["off"], **click_facts(site)},
            **({"row": row_of(s["spot"], back)} if site["click"] else {}), "holds": bool(JOINTS[style]["holds"]), "swapped": bool(s["asked"]) and style not in s["asked"],
        })
        eng.cuts.append({"axis": "XYZ"[int(np.argmax(np.abs(s["axis"])))], "at_mm": round(float(s["q"][int(np.argmax(np.abs(s["axis"])))]), 2), "seams": [len(eng.seams)], "point_mm": [round(float(v), 2) for v in s["place"]["point"]], **({"moved_mm": s["moved"]["mm"], "moved_to_mm": s["moved"]["to"], "moved_because": s["moved"]["why"]} if s["moved"] else {}),
                         "normal": [round(float(v), 4) for v in back[:, 2]]})
    steps, there = [], [int(np.argmax(vol))]
    for w, pack in order:
        got = [_described(s, s["ends"][1] == w) for s in pack]
        if len(got) > 1 and any(g["kind"] != "straight" or float(np.dot(g["direction"], got[0]["direction"])) < 0.999 for g in got):
            raise _refuse(f"Cięcia {', '.join(str(s['i']) for s in pack)} zamykają się naraz, a ich łączenia nie mają wspólnego ruchu. Wybierz szew pancerza albo zostaw wybór programowi (auto).",
                          f"Cuts {', '.join(str(s['i']) for s in pack)} close at the same time and their joints have no common move. Choose a shell suture or leave the choice to the program (auto).", "joint_does_not_fit")
        motion = got[0] if len(got) == 1 else {"kind": "straight", "direction": got[0]["direction"], "travel_mm": max(g["travel_mm"] for g in got), "reach_mm": max(g["reach_mm"] for g in got), "seats_mm": [g["seat_mm"] for g in got],
                                               **({"from_side": True} if any(g.get("from_side") for g in got) else {})}
        steps.append({"moving": [first + 1 + w], "fixed": sorted(first + 1 + k for k in there), "direction": motion["direction"], "twist": None, "motion": motion})
        there.append(w)
    return {"parts": [first + 1 + k for k in range(len(parts))], "steps": steps}


def _holds(man: mf.Manifold, p: np.ndarray, share: float = 0.3) -> bool:
    b = sc.box(man)
    if np.any(p < b[:3] - 0.5) or np.any(p > b[3:] + 0.5):
        return False
    ball = mf.Manifold.sphere(0.4, 8).translate(p.tolist())
    return float((man ^ ball).volume()) > share * float(ball.volume())


def _ends(pieces: Sequence[mf.Manifold], s: Dict[str, Any]) -> Tuple[Optional[int], Optional[int]]:
    cut, site = s["cut"], s["site"]
    out: List[Optional[int]] = []
    for sign in (-1.0, 1.0):
        p = np.array([*site["probe"], cut.at + sign * (0.15 + min(0.6, 0.2 * site["inscribed"]))]) @ s["rot"]
        out.append(next((k for k, m in enumerate(pieces) if _holds(m, p)), None))
    return out[0], out[1]


def _choose_way(pack: List[Dict[str, Any]], joint_fits: Any, eng: Any) -> None:
    """One way in for the pack: the one asked for, else from the side when every branch agrees, else straight along the branches."""
    wishes = [s["place"]["slide"] for s in pack if s["place"]["slide"] is not None]
    wish = wishes[0] if wishes else None
    if any(float(w @ wish) < 0.99 for w in wishes):
        raise _refuse(f"Cięcia {', '.join(str(s['i']) for s in pack)} zamykają się jednym ruchem, a podane kierunki są różne. Podaj jeden.", f"Cuts {', '.join(str(s['i']) for s in pack)} close in one move, but the directions given are different. Give one.", "bad_request")
    axes = [s["rot"][2] for s in pack]
    parallel = all(float(a @ axes[0]) > 0.99999 for a in axes)
    ways: List[Dict[str, Any]] = []
    if len(pack) == 1:
        ways = [{"kind": "own"}]
    else:
        along = wish is not None and all(abs(float(a @ wish)) > 0.9 for a in axes)      # asked to go straight along the branches
        sides = [wish] if wish is not None and not along else []
        if wish is None and parallel:
            e1, e2 = pack[0]["rot"][0], pack[0]["rot"][1]
            sides = [math.cos(a) * e1 + math.sin(a) * e2 for a in np.arange(0.0, 2.0 * math.pi, math.pi / 4.0)]
        elif wish is None:
            c = np.cross(axes[0], next(a for a in axes if float(a @ axes[0]) < 0.99999))
            sides = [c / np.linalg.norm(c), -c / np.linalg.norm(c)] if float(np.linalg.norm(c)) > 1e-4 else []
        if wish is None:                                                # lobes stand out above the cut: no place may pass over another one
            at = [(s["q"], 0.5 * float(np.hypot(s["site"]["long"], s["site"]["short"]))) for s in pack]
            sides = [d for d in sides if not any(a is not b and float((b[0] - a[0]) @ -d) > 0.0 and float(np.linalg.norm(np.cross(b[0] - a[0], d))) < a[1] + b[1] + 1.0 for a in at for b in at)]
        ways = [{"kind": "side", "world": d} for d in sides] + ([{"kind": "up"}] if parallel and (wish is None or along) and len({s["upper"] for s in pack}) == 1 else [])
    reason: Dict[str, str] = {"pl": "", "en": ""}
    offer: Optional[Dict[str, Any]] = None
    for way in ways:
        done = True
        for s in pack:
            site, cut = s["site"], s["cut"]
            site["tried"], site["known"] = list(s["ruled"]), {}
            site.pop("crop", None)
            local = {"kind": way["kind"], **({"direction": (1.0 if s["upper"] else -1.0) * (s["rot"] @ way["world"])} if "world" in way else {})}      # the part that comes moves along the wish, on whichever side of the seam it is
            wished = (1.0 if s["upper"] else -1.0) * (s["rot"] @ wish) if wish is not None and len(pack) == 1 else None
            s["spot"] = None
            for style in s["queue"]:
                bad = joint_fits(style, site, site["single"], eng.nozzle)
                if bad is None and way["kind"] == "side" and style != "grown_suture" or bad is None and way["kind"] == "up" and style == "grown_suture":
                    bad = sp.two("te części łączą się w kilku miejscach naraz i to łączenie nie ma z pozostałymi wspólnego ruchu", "these parts meet in several places at once and this joint has no common move with the others")
                if bad is None and wished is not None and style != "grown_suture" and abs(float(wished[2])) < 0.97:
                    bad = sp.two("z boku wchodzi tylko szew pancerza", "only a shell suture goes in from the side")
                eng.look(site, style)
                if bad is None:
                    try:
                        if style in sp.GROWN:
                            s["spot"] = sp.set_seam(cut.bodies[0], site, cut.centre3(site), style, local, (), None, towards=wished if style == "grown_suture" and abs(float(wished[2])) < 0.9 else None) if wished is not None else sp.set_seam(cut.bodies[0], site, cut.centre3(site), style, local)
                        else:
                            m = gs.frame(cut.centre3(site), site["normal"] if way["kind"] == "own" else [0.0, 0.0, 1.0])
                            s["spot"] = {"m": m, "seam": Sheet(gs.section_at(cut.bodies[0].transform(m.tolist()), 0.0), style == "bio_wave_2d"), "style": style, "way": local, "off": 0.0, "kind": site["kind"]}
                        s["style"], s["wished"] = style, wished if style == "grown_suture" else None
                        site["spot"] = s["spot"]
                        break
                    except sp.NoPlace as exc:
                        bad = exc.why
                        if site["click"]:                                # sepals need a longer straight stretch: the older calyx may still have room
                            eng.no_wedge(site, bad)
                            eng.look(site, style)
                            old = joint_fits(style, site, site["single"], eng.nozzle)      # the older calyx does not go into every section the wedge goes into
                            if old is not None:
                                site["tried"].append((style, bad))      # the reason of the wedge, not of the petals that nobody asked for
                                continue
                            try:
                                s["spot"] = sp.set_seam(cut.bodies[0], site, cut.centre3(site), style, local)
                                s["style"], s["wished"], site["spot"] = style, None, s["spot"]
                                break
                            except sp.NoPlace as again:
                                bad = again.why
                    except gs.CannotGrow:
                        bad = sp.two("przekrój jest w tym miejscu zbyt nieregularny", "the section is too irregular here")
                site["tried"].append((style, bad))
            if s["spot"] is None:
                last = site["tried"][-1][1] if site["tried"] else reason
                reason = {"pl": f"Cięcie {s['i']}: {last['pl']}", "en": f"Cut {s['i']}: {last['en']}"}
                if any(q in sp.wc.CLICKS for q in s["asked"]):
                    fix = sp.click_help(next(q for q in s["asked"] if q in sp.wc.CLICKS), site)
                    reason = {"pl": f"{reason['pl']}. Pomoże to: {fix['pl']}", "en": f"{reason['en']}. This will help: {fix['en']}"}
                offer = _offer(s) if not eng.allow_substitute else None
                done = False
                break
        if done:
            return
    raise _refuse(f"{reason['pl']}. Wybierz inne łączenie, przesuń punkt albo zostaw wybór programowi (auto).", f"{reason['en']}. Choose another joint, move the point or leave the choice to the program (auto).", "joint_does_not_fit", offer)


def _grow(s: Dict[str, Any]) -> mf.Manifold:
    """The sheet of material the seam takes away, in the world; the ends of the branch are remembered in `s["grown"]`."""
    site, cut, back = s["site"], s["cut"], s["rot"].T
    plane = np.column_stack([site["outer"], np.full(len(site["outer"]), cut.at)])
    try:
        g = sp.grow(cut.bodies[0], site, plane, s["spot"], s["gap"])
    except sp.Longer as exc:
        need = site.setdefault("need", {})
        if s["style"] not in need:                                       # its real length is known now: a longer simple stretch, a little further along the branch
            need[s["style"]] = s["spot"]["half"]
            try:
                s["spot"] = site["spot"] = sp.set_seam(cut.bodies[0], site, cut.centre3(site), s["style"], s["spot"]["way"], (), None, towards=s.get("wished"))
                return _grow(s)
            except sp.NoPlace:
                pass
        s["no_room"] = exc.why
        raise _refuse(f"Cięcie {s['i']}: {exc.why['pl']}. Przesuń punkt albo wybierz inne łączenie.", f"Cut {s['i']}: {exc.why['en']}. Move the point or choose another joint.", "joint_does_not_fit", _offer(s)) from exc
    except (sp.NoPlace, gs.CannotGrow) as exc:
        why = exc.why if isinstance(exc, sp.NoPlace) else sp.two("przekrój jest w tym miejscu zbyt nieregularny", "the section is too irregular here")
        s["no_room"] = why
        raise _refuse(f"Cięcie {s['i']}: {why['pl']}. Przesuń punkt albo wybierz inne łączenie.", f"Cut {s['i']}: {why['en']}. Move the point or choose another joint.", "joint_does_not_fit", _offer(s)) from exc
    turn = np.column_stack([back, np.zeros(3)]).tolist()
    s["grown"] = {**{k: back @ g[k] for k in ("below", "above", "centre", "axis")}, "skin": g["skin"] @ back.T, "not_low": g["not_low"].transform(turn)}
    return (g["not_up"] ^ g["not_low"]).transform(turn)


def _described(s: Dict[str, Any], upper: bool) -> Dict[str, Any]:
    d = s["spot"]["seam"].motion.described(s["spot"]["m"], upper)
    if s["style"] == "grown_suture":
        d["from_side"] = True
    return sp.in_world(d, s["rot"].T)

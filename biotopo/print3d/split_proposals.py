"""Where to divide a body, shown before anything is cut: two or three layouts of places a person can accept, move or remove.

Nothing is carved here, so the answer comes long before the parts. The places go to `branch_cuts` as they are (`cut_places` of the division). A good place has a small force,
a section the joint goes into, parts that fit the bed, and lies where the shape changes anyway, by a fork, rather than in the middle of a calm surface.
World frame, mm.
"""

from __future__ import annotations

import math
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np

from biotopo.engine.cancel import ComputationCancelled, OutOfTime, check_cancelled, report_progress, time_limit
from biotopo.print3d import click_places as cp
from biotopo.print3d import seam_places as sp
from biotopo.print3d import split_check as sc
from biotopo.print3d import step_pictures

MOST_PLACES, MOST_PARTS = 60, 36
CRUMB = 400.0                                                          # mm3: a piece smaller than this is a chip, not a part
ROOM = 6.0                                                             # of the bed kept for petals and stands
WAVES = 13.0                                                           # the same after cuts with planes: a wave swings up to 5.5 mm beyond the cut, and a part may have one at both ends
NAMES = {"fewest": ("Najmniej części", "Fewest parts"), "nicest": ("Najładniej", "Nicest"), "branches": ("Tylko przez gałęzie", "Only across branches"), "surest": ("Najmniej klejenia", "Least glue")}
JOINT = 16.0                                                            # how far the petals reach from the middle of a joint along the branch
SEARCH_S = 150.0                                                        # seconds for all layouts after the first; the best one so far stays
_ASKED: List[Tuple[Tuple[Any, ...], Dict[str, Any]]] = []               # the last body and its proposals
GLUE = 1.5                                                              # parts that one joint for glue is worth: one part more is better than one joint less that clicks


def propose(man: mf.Manifold, bed_mm: Sequence[float], style: str = "grown_calyx", field: Optional[Dict[str, Any]] = None, nodes_mm: Optional[Sequence[Sequence[float]]] = None, nozzle_mm: float = 0.4) -> Dict[str, Any]:
    """{"fits", "layouts": [{"key", "name", "why", "parts", "plates", "places", "chosen"}], "_parts": {key: rough parts}}."""
    from biotopo.print3d.site_split import SiteSplitter, _islands

    nodes = np.asarray(nodes_mm, dtype=np.float64) if nodes_mm is not None and len(nodes_mm) else None
    make = lambda: SiteSplitter(bed_mm, None, nozzle_mm, "manual", [style], True, field, None, nodes)      # noqa: E731
    eng = make()
    if eng.fits(man):
        return {"fits": True, "layouts": [], "_parts": {}}
    if len(_islands([man], [0])) != 1:
        return {"fits": False, "layouts": [], "_parts": {}, "why": sp.two("Model składa się z kilku osobnych brył, więc miejsca dobierze program przy podziale.", "The model consists of several separate bodies, so the program chooses the places while dividing.")}
    for shape, answer in _ASKED:                                         # the division asks again for the body it has just been shown
        if _same(shape, (man, eng.bed, style, nozzle_mm, _load_of(field))):
            return answer
    rough, end = man.simplify(0.15), time.monotonic() + SEARCH_S
    found: List[Dict[str, Any]] = []

    def better(work: Callable[[], Any]) -> Any:
        """The first layout takes as long as it needs; another one only what is left of the time."""
        if not found:
            return work()
        left = end - time.monotonic()
        if left < 3.0:
            return None
        report_progress(f"Mam układ cięć. Szukam lepszego, najwyżej jeszcze {left:.0f} s…", f"There is a layout of cuts. Looking for a better one, {left:.0f} s more at most…")
        try:
            with time_limit(left):
                return work()
        except OutOfTime:
            check_cancelled()                                            # a limit set from outside still holds
            return None

    def add(key: str, plan: Optional[Dict[str, Any]]) -> None:
        q = _layout(make(), rough, style, key, plan)
        if q is not None:
            found.append(q)

    if style in sp.wc.CLICKS:
        try:                                                             # whole branches first, where a joint clicks; planes only through what is still too large then
            with time_limit(0.6 * SEARCH_S):
                first = cp.plan(make(), man, style, ROOM, True, part_way=True)
        except ComputationCancelled:
            raise
        except (ValueError, RuntimeError):
            check_cancelled()
            first = {"places": []}
        limbs = _from_branches(make(), rough, first["places"]) if first["places"] else None
        for key in ("surest", "nicest") if limbs is not None else ():
            def rest_by_planes(key: str = key) -> Optional[Dict[str, Any]]:
                places, parts = list(limbs["places"]), list(first["parts"])
                if first["rest"]:
                    report_progress("Gałęzie odpięte. Dzielę to, co jeszcze za duże…", "Branches taken off. Dividing what is still too large…")
                for body in first["rest"]:
                    more = _by_planes(make(), body, style, key, number=max([q["cut"] + 1 for q in places if q["cut"] is not None], default=0), before=places, end=end)
                    if more is None:
                        return None
                    places += more["places"]
                    parts += more["parts"]
                return _without_needless(make(), {"places": places, "parts": parts})

            add(key, better(rest_by_planes))
            if not first["rest"]:
                break
    for key in ("fewest", "nicest"):
        report_progress(f"Układam miejsca cięcia: {NAMES[key][0].lower()}…", f"Setting the places to cut: {NAMES[key][1].lower()}…")
        plans: List[Dict[str, Any]] = []
        for room in (24.0, WAVES) if style in sp.wc.CLICKS else (WAVES,):      # petals make a part taller: first with room for them
            q = better(lambda: _by_planes(make(), rough, style, key, room, end=end)) if not plans or time.monotonic() < end else None
            if q is not None:
                plans.append(q)
        add(key, min(plans, key=lambda q: len(q["parts"])) if plans else None)
    out: List[Dict[str, Any]] = []
    for q in sorted(found, key=lambda q: (q["misfit"], q["parts"] + GLUE * (q["glued"] + q["through"]), q["plates"], -q["looks"])):      # the same places under two names are one proposal
        if all(not _alike(q, o) for o in out):
            out.append(q)
    if not out:
        return {"fits": False, "layouts": [], "_parts": {}, "why": sp.two("Nie znalazłem układu cięć, przy którym wszystkie części zmieszczą się na stole. Wskaż miejsca sam albo wybierz większy stół.", "No layout of cuts was found with every part fitting the bed. Point at the places yourself or choose a larger bed.")}
    out = out[:3]
    few, nice = min(range(len(out)), key=lambda i: (out[i]["parts"], i)), max(range(len(out)), key=lambda i: (out[i]["looks"], -i))
    for i, q in enumerate(out):                                          # every one is called by what it is best at
        q["key"] = "fewest" if i == few else "surest" if i == 0 else "nicest" if i == nice else f"other_{i}"
    for i, q in enumerate(out):
        n = NAMES.get(q["key"], ("Inny układ", "Another layout"))
        if q["key"] == "surest" and any(o["glued"] <= q["glued"] for o in out if o is not q):      # called by what is true of it
            n = ("Całe gałęzie osobno", "Whole branches apart") if any("cut" not in p for p in q["places"]) else ("Pewniejsze miejsca", "Surer places")
        q.update(name=sp.two(*n), chosen=i == 0, why=_about(q))
    answer = {"fits": False, "layouts": [{k: v for k, v in q.items() if k not in ("_parts", "misfit", "glued", "through")} for q in out], "_parts": {q["key"]: q["_parts"] for q in out}}
    _ASKED[:] = [((man, list(eng.bed), style, nozzle_mm, _load_of(field)), {**answer, "layouts": [dict(q) for q in answer["layouts"]], "_parts": dict(answer["_parts"])})]
    return answer


def _load_of(field: Optional[Dict[str, Any]]) -> Optional[float]:
    return None if not field else float(np.asarray(field["vm"]).sum())


def _same(a: Tuple[Any, ...], b: Tuple[Any, ...]) -> bool:
    """Was this asked for the same body, bed, joint and load."""
    return a[2:] == b[2:] and np.allclose(a[1], b[1]) and a[0].num_tri() == b[0].num_tri() and np.allclose(sc.box(a[0]), sc.box(b[0]), atol=1e-3) and math.isclose(float(a[0].volume()), float(b[0].volume()), rel_tol=1e-6)


def instead_of(places: Sequence[Dict[str, Any]], man: mf.Manifold, bed_mm: Sequence[float], style: str, field: Optional[Dict[str, Any]], nozzle_mm: float) -> List[List[Dict[str, Any]]]:
    """The places of a proposal turned out not to go together in the real joints: the places of the other proposals, best first. Nothing when somebody chose the places by hand, or when no proposal for this body was made."""
    mine = {"places": [{"point_mm": p["point"]} for p in places]}
    got = next((a["layouts"] for shape, a in _ASKED if _same(shape, (man, list(bed_mm), style, nozzle_mm, _load_of(field)))), [])
    return [q["places"] for q in got if not _alike(q, mine)] if any(_alike(q, mine) for q in got) else []


def _alike(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    p, q = (np.array([s["point_mm"] for s in x["places"]]) for x in (a, b))
    return len(p) == len(q) and all(float(np.linalg.norm(q - s, axis=1).min()) < 15.0 for s in p)


def _by_planes(eng: Any, man: mf.Manifold, style: str, taste: str, room: float = WAVES, number: int = 0, before: Sequence[Dict[str, Any]] = (), end: float = math.inf) -> Optional[Dict[str, Any]]:
    """Cuts one after another until everything fits, each tried by the very engine that divides later, on flat halves: {"places", "parts"}, or None when it cannot be done.
    `before`: joints that are already there; a later cut stays away from them. After `end` the first good place is taken."""
    eng.locks += [q["box"] for q in before]
    fits = lambda m: sc.place_on_bed(sc.points_of(m), np.asarray(eng.bed) - room, every=3) is not None      # noqa: E731
    waiting, done, places = [man], [], []
    size = float(np.linalg.norm(sc.box(man)[3:] - sc.box(man)[:3]))
    while waiting:
        check_cancelled()
        body = waiting.pop()
        if fits(body):
            done.append(body)
            continue
        if len(done) + len(waiting) + 2 > MOST_PARTS:
            return None
        world, best, good = sc.box(body), None, 0
        report_progress(f"Kawałków gotowych: {len(done)}, do podziału: {len(waiting) + 1}. Szukam miejsca cięcia {len(places) + 1}…", f"Pieces ready: {len(done)}, still to divide: {len(waiting) + 1}. Looking for the place of cut {len(places) + 1}…")
        for q in eng.candidates([body], world):
            check_cancelled()
            if best is not None and time.monotonic() > end:
                break
            res = eng._cut([{"man": body, "origin": 0}], q, world, draft=True)
            if not res["ok"]:
                continue
            pieces = [b["man"] for c in res["clusters"] for b in c["bodies"]]
            sites = [s for s in res["cut"].sites if not s["skip"]]
            if min(float(p.volume()) for p in pieces) < CRUMB or len(places) + len(sites) > MOST_PLACES:
                continue
            good += 1
            glued = sum(s["style"] != style or style in sp.wc.CLICKS and not s["click"] for s in sites)
            more, wide = sum(1 if fits(p) else eng._estimate(p) for p in pieces), max(s["long"] for s in sites)
            near = _fork(eng.nodes, np.eye(3)[q["axis"]] * q["at"], np.eye(3)[q["axis"]])
            for s in sites:
                s["crosses"] = bool(q.get("crosses_lock"))
            through = _through_fork(body, cut=res["cut"], sites=sites) + (2 if q.get("crosses_lock") else 0)      # a cut through a joint that is already there leaves knife edges and parts that catch
            if taste != "nicest":
                cost = 1.0 * more + (GLUE if taste == "surest" else 0.9) * glued + 0.20 * q["score"] + 0.06 * len(sites) + GLUE * through
            else:
                cost = 0.45 * more + GLUE * glued + 0.6 * q["score"] + 1.3 * wide / size - 0.35 * near + 0.04 * len(sites) + GLUE * through
            if best is None or cost < best[0]:
                best = (cost, res["cut"], sites, pieces)
            if good == (4 if taste == "fewest" else 6):
                break
        if best is None:
            return None
        _cost, cut, sites, pieces = best
        off = [s["spot"]["off"] for s in sites if s["spot"] is not None and s["click"]]
        if off and abs(float(np.median(off))) > 2.0:                     # a joint found its place beside the plane: put the cut there, so that it does not stand on the edge of what is possible
            moved = eng._cut([{"man": body, "origin": 0}], {"axis": cut.axis, "at": cut.at + float(np.median(off)), "rank": 0.0, "score": 0.0}, world, draft=True)
            again = [s for s in moved["cut"].sites if not s["skip"]] if moved["ok"] else []
            if again and sum(bool(s["click"]) for s in again) >= sum(bool(s["click"]) for s in sites) and len(again) <= len(sites):
                halves = [b["man"] for c in moved["clusters"] for b in c["bodies"]]
                if min(float(p.volume()) for p in halves) > CRUMB and sum(map(fits, halves)) >= sum(map(fits, pieces)):
                    cut, sites, pieces = moved["cut"], again, halves
        for s in sites:
            places.append({"point": cut.rot.T @ np.array([*s["probe"], cut.at]), "axis": cut.rot[2].copy(), "cut": number, "site": s, "slim": _slim(cut, s), "box": _box_of(cut, s)})
            eng.locks.append(places[-1]["box"])
        number += 1
        waiting += pieces
    return {"places": places, "parts": done}


def _through_fork(body: mf.Manifold, cut: Any, sites: Sequence[Dict[str, Any]]) -> int:
    """How many places of a cut run through a fork, or along a limb instead of across it: the section is much larger there than a little further on, on both sides. Marks them (`through`)."""
    n = 0
    for s in sites:
        far = 0.9 * s["inscribed"] + 10.0
        near = [max((float(c.area()) for c in cut.bodies[s["body"]].slice(cut.at + d).decompose() if float((c ^ s["comp"]).area()) > 0.15 * float(c.area())), default=0.0) for d in (-far, far)]
        s["through"] = bool(max(near) < 0.6 * s["area"])
        n += s["through"]
    return n


def _box_of(cut: Any, s: Dict[str, Any]) -> np.ndarray:
    """What the joint of this place will take up, in the world: the section, and the petals to both sides of it."""
    ring = np.asarray(s["comp"].bounds(), dtype=np.float64)
    pts = np.array([[u, v, cut.at + z] for u in ring[[0, 2]] for v in ring[[1, 3]] for z in (-JOINT, JOINT)]) @ cut.rot
    return np.concatenate([pts.min(0), pts.max(0)])


def _slim(cut: Any, s: Dict[str, Any]) -> bool:
    """Is this the thinnest place of the branch for a while."""
    near = [next((float(c.area()) for c in cut.bodies[s["body"]].slice(cut.at + d).decompose() if float((c ^ s["comp"]).area()) > 0.3 * min(float(c.area()), s["area"])), math.inf) for d in (-18.0, 18.0)]
    return bool(s["area"] <= 1.05 * min(near) < math.inf)


def _fork(nodes: Optional[np.ndarray], at: np.ndarray, normal: np.ndarray) -> float:
    """1 when a fork lies just beside the plane, not on it."""
    if nodes is None:
        return 0.0
    far = np.abs((nodes - at) @ normal)
    return 1.0 if bool(((far > 14.0) & (far < 45.0)).any()) else 0.0


def _without_needless(eng: Any, plan: Dict[str, Any]) -> Dict[str, Any]:
    """Without the cuts that later ones made needless: where the two parts would fit the bed as one, they stay one. The joints for glue go first, then the rest."""
    places, parts = list(plan["places"]), list(plan["parts"])
    for q in sorted(plan["places"], key=lambda q: (bool(q["site"].get("click")), -q["site"]["area"])):
        if q["cut"] is not None and sum(p["cut"] == q["cut"] for p in places) > 1 or len(parts) < 3:
            continue                                                     # a plane through several places goes or stays as a whole
        sides = [next((i for i, m in enumerate(parts) if cp._on(m, q["point"] + way * 1.5 * q["axis"])), None) for way in (1.0, -1.0)]
        if None in sides or sides[0] == sides[1]:
            continue
        one = mf.Manifold.batch_boolean([parts[sides[0]], parts[sides[1]]], mf.OpType.Add)
        bb = sc.box(one)
        rest = [p for p in places if p is not q]
        joints = [p["axis"] for p in rest if np.all(p["point"] > bb[:3] - 2.0) and np.all(p["point"] < bb[3:] + 2.0) and cp._touches(one, p)]
        if cp._too_large(eng, one, ROOM, joints) == 0.0:
            places, parts = rest, [m for i, m in enumerate(parts) if i not in sides] + [one]
    return {"places": places, "parts": parts}


def _from_branches(eng: Any, man: mf.Manifold, got: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The places of `click_places.plan` in the shape `_by_planes` gives."""
    from biotopo.print3d.site_split import _Cut

    sheets, places = [], []
    for q in got:
        rot = sp.gs.frame(np.zeros(3), q["axis"])[:, :3]
        cut = _Cut([cp._near(man, q["point"], 260.0)], 0, 0.0, 0.1, eng.nozzle, rot=rot, at_point=q["point"])
        if not cut.sites:
            return None
        s = cut.sites[0]
        eng._load_site(cut, 0, s)
        s.update(alone=True, single=True, click=True, style=eng.styles[0])
        sheets.append(s["comp"].offset(1.2).extrude(0.1).translate([0.0, 0.0, cut.at - 0.05]).transform(np.column_stack([rot.T, np.zeros(3)]).tolist()))
        places.append({"point": q["point"], "axis": q["axis"], "cut": None, "site": s, "slim": _slim(cut, s), "box": _box_of(cut, s)})
    return {"places": places, "parts": [p for p in (man - mf.Manifold.batch_boolean(sheets, mf.OpType.Add)).decompose() if float(p.volume()) > 1.0]}


def _layout(eng: Any, man: mf.Manifold, style: str, key: str, plan: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Facts about one layout: its parts, plates, and a short reason for every place."""
    from biotopo.print3d.bed_layout import lay_out

    if plan is None or len(plan["parts"]) < 2:
        return None
    rows, looks, whole = [], [], float(max(sc.box(man)[3:] - sc.box(man)[:3]))
    for q in plan["places"]:
        s = q["site"]
        far = float(np.linalg.norm(eng.nodes - q["point"], axis=1).min()) if eng.nodes is not None else math.inf
        fork = 14.0 < far < 35.0 + 1.2 * s["inscribed"]
        clicks = style in sp.wc.CLICKS and s["style"] == style and bool(s["click"])
        bad = None if clicks or style not in sp.wc.CLICKS else s.get("no_click") or next((w for k, w in s.get("tried") or () if k == style), None) or sp.click_fits(style, s) or sp.two("w tym miejscu brakuje prostego odcinka", "there is no straight stretch here")
        rows.append({**_row(style, s, q["point"], q["axis"], q["slim"], fork, bad), **({} if q["cut"] is None else {"cut": q["cut"]})})
        looks.append(0.5 * fork + 0.3 * q["slim"] - 0.8 * s["long"] / whole - 0.4 * (bad is not None))
    layout = lay_out([p.simplify(0.1) for p in plan["parts"]], eng.bed)
    parts = sorted(plan["parts"], key=lambda p: -float(p.volume()))
    return {"key": key, "parts": len(parts), "plates": len(layout["plates"]), "misfit": len(layout.get("not_placed") or []), "glued": sum(1 for r in rows if r.get("clicks") is False), "through": sum(bool(q["site"].get("through")) + bool(q["site"].get("crosses")) for q in plan["places"]), "looks": round(float(np.mean(looks)) - 0.03 * len(rows), 3), "places": rows, "_parts": parts}


def _row(style: str, s: Dict[str, Any], point: np.ndarray, axis: np.ndarray, slim: bool, fork: bool, bad: Optional[Dict[str, str]]) -> Dict[str, Any]:
    pl, en = [], []
    if slim:
        pl.append("najcieńsze miejsce w okolicy")
        en.append("the thinnest place around")
    if s["load"] == "quiet":
        pl.append("mała siła")
        en.append("a small force")
    elif s["load"] != "unknown":
        word = {"tension": ("siła tu rozciąga", "the force pulls here"), "compression": ("siła tu ściska", "the force presses here"), "bending": ("siła tu zgina", "the force bends here")}[s["load"]]
        pl.append(word[0])
        en.append(word[1])
    if fork:
        pl.append("obok rozwidlenia, szew nie przecina gładkiej powierzchni")
        en.append("beside a fork, so the seam does not cross a calm surface")
    if style in sp.wc.CLICKS:
        sure = s["long"] <= 2.6 * s["short"]                              # petals in a long section are drawn only while dividing: no promise before that
        pl.append(("łączenie zaskoczy" if sure else "łączenie powinno zaskoczyć, program sprawdzi to przy podziale") if bad is None else f"tu na klej: {bad['pl']}")
        en.append(("the joint clicks here" if sure else "the joint should click here, the program checks it while dividing") if bad is None else f"glue here: {bad['en']}")
    first = lambda q: q[0].upper() + q[1:] + "."      # noqa: E731
    return {"point_mm": [round(float(v), 1) for v in point], "normal": [round(float(v), 4) for v in axis], "joint": style, "size_mm": [round(s["long"], 1), round(min(s["thick"], s["short"]), 1)], "load": s["load"],
            **({"clicks": bad is None} if style in sp.wc.CLICKS else {}), "why": sp.two(first(", ".join(pl)) if pl else "", first(", ".join(en)) if en else "")}


def _about(q: Dict[str, Any]) -> Dict[str, str]:
    n, k, glued = q["parts"], q["plates"], sum(1 for p in q["places"] if p.get("clicks") is False)
    forks = sum("rozwidlenia" in p["why"]["pl"] for p in q["places"])
    few = lambda c, one, two_, many: one if c == 1 else two_ if c % 10 in (2, 3, 4) and c % 100 not in (12, 13, 14) else many      # noqa: E731
    pl = f"{n} {few(n, 'część', 'części', 'części')}, {k} {few(k, 'stół', 'stoły', 'stołów')}, {len(q['places'])} {few(len(q['places']), 'łączenie', 'łączenia', 'łączeń')}."
    en = f"{n} parts, {k} {'bed' if k == 1 else 'beds'}, {len(q['places'])} {'joint' if len(q['places']) == 1 else 'joints'}."
    if forks:
        pl, en = pl + f" Szwy przy rozwidleniach: {forks}.", en + f" Seams beside forks: {forks}."
    if glued:
        pl, en = pl + f" Na klej: {glued}.", en + f" For glue: {glued}."
    if q["misfit"]:
        pl, en = pl + " Jedna z części leży na stole tylko z trudem: sprawdź ułożenie.", en + " One of the parts hardly fits the bed: look at the layout."
    return sp.two(pl, en)


def picture(parts: Sequence[mf.Manifold]) -> bytes:
    """The proposed parts in place, each in its own colour (PNG)."""
    from biotopo.print3d.splitter import _PART_COLORS

    light = {i: step_pictures.light_mesh(p) for i, p in enumerate(parts, 1)}
    return step_pictures.picture(light, {i: _PART_COLORS[(i - 1) % len(_PART_COLORS)] for i in light}, {i: str(i) for i in light})

"""Where a joint that clicks can stand: the nearest good place on the same branch, and cuts for a whole model that is too large for the bed.

A wedge needs a single, solid, roughly round branch of the right thickness with a straight stretch free of forks. A person or an agent that points
at a branch does not know all this, so the program looks up and down the same branch and says how far the joint has moved. When nobody has pointed at
anything, `plan` picks the branches itself: every cut goes across one branch and frees one part, so every joint can click.
World frame, mm.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np

from biotopo.engine.cancel import check_cancelled, report_progress
from biotopo.print3d import bed_layout
from biotopo.print3d import grown_seams as gs
from biotopo.print3d import seam_places as sp
from biotopo.print3d import split_check as sc
from biotopo.print3d import wedge_calyx as wc

STEP = 4.0                   # between two looks along a branch
NEAR = 9.0                   # places closer together than this count as one
GRID = 6.0                   # between the planes that look for branches in a whole model
MOST_CUTS = 14
ROOM = (6.0, 16.0)           # of the bed kept free for petals, sepals and stands; the second one when a real part came out too large


def largest(style: str) -> float:
    return wc.LARGEST + (2.0 * wc.INSET if style == "grown_smooth" else 0.0)


def smallest(style: str) -> float:
    return wc.SMALLEST + (2.0 * wc.INSET if style == "grown_smooth" else 0.0)


# --------------------------------------------------------------------------------------
# One place
# --------------------------------------------------------------------------------------

def _near(man: mf.Manifold, q: np.ndarray, r: float) -> mf.Manifold:
    return man ^ mf.Manifold.cube([2.0 * r] * 3, True).translate(np.asarray(q, dtype=np.float64).tolist())


def try_place(eng: Any, man: mf.Manifold, q: np.ndarray, axis: np.ndarray, style: str, build: bool = False) -> Tuple[Optional[Dict[str, str]], Dict[str, Any]]:
    """(None, {"point", "axis", "d"}) when the joint `style` clicks at `q`, else (why not, {"site"}). The very code that cuts later is asked, on the piece of the body round the place."""
    from biotopo.print3d.site_split import _Cut, _perimeter

    check_cancelled()
    rot = gs.frame(np.zeros(3), axis)[:, :3]
    body = _near(man, q, 90.0)
    cut = _Cut([body], 0, 0.0, wc.SEAT, eng.nozzle, rot=rot, at_point=q)
    if not cut.sites:
        return sp.two("w tym punkcie nie ma gałęzi", "there is no branch at this point"), {}
    site = cut.sites[0]
    eng._load_site(cut, 0, site)
    site.update({"tried": [], "spot": None, "grown": None, "known": {}, "among_small": False, "wants_hidden": False, "alone": True, "single": True, "bundle": [0], "perimeter": max(_perimeter(site["comp"]), 1e-6)})
    eng.look(site, style)
    if not site["click"]:
        return site["no_click"], {"site": site}
    try:
        spot = sp.set_seam(cut.bodies[0], site, cut.centre3(site), style, {"kind": "own"})
        if build:
            spot["measure"] = False                                      # only whether it can stand here; how soft it came out is measured on the joint that is cut
            sp.make_seam(cut.bodies[0], spot)
    except sp.NoPlace as exc:
        return exc.why, {"site": site}
    except gs.CannotGrow:
        return sp.two("przekrój jest w tym miejscu zbyt nieregularny", "the section is too irregular here"), {"site": site}
    back = gs.inverse(spot["m"])
    return None, {"point": back[:, 3] @ rot, "axis": back[:, 2] @ rot, "d": float(site["inscribed"]), "site": site}


def _section(man: mf.Manifold, q: np.ndarray, axis: np.ndarray) -> Optional[Dict[str, Any]]:
    """The section of the branch square to `axis` at `q`: its middle in the world, its area and how round it is."""
    from biotopo.print3d.branch_cuts import piece_at

    m = gs.frame(q, axis)
    comp = piece_at([c for c in man.transform(m.tolist()).slice(0.0).decompose() if float(c.area()) > 3.0], np.zeros(2))
    if comp is None:
        return None
    b = np.asarray(comp.bounds(), dtype=np.float64)
    if np.any(b[:2] > 2.0) or np.any(b[2:] < -2.0):                      # the piece found is another branch
        return None
    got = sp._nearest(man.transform(m.tolist()), 0.0, 0.5 * (b[:2] + b[2:]))
    c = got[1] if got is not None else 0.5 * (b[:2] + b[2:])
    return {"middle": q + m[:, :3].T @ np.array([*c, 0.0]), "area": float(comp.area()), "wide": float(np.max(b[2:] - b[:2])), "round": float(comp.area()) / max(float(comp.hull().area()), 1e-9)}


def walk(man: mf.Manifold, q: np.ndarray, axis: np.ndarray, reach: float = 260.0) -> List[Dict[str, Any]]:
    """Points up and down the branch from `q`, the nearest first: {"point", "axis", "far", "d"}. A walk ends where the branch does, or where it runs into something several times larger."""
    start = _section(man, q, axis)
    if start is None:
        return []
    out: List[Dict[str, Any]] = []
    for sign in (1.0, -1.0):
        at, way, far = start["middle"], sign * np.asarray(axis, dtype=np.float64), 0.0
        trail = [at]
        while far < reach:
            check_cancelled()
            here = _section(man, at + STEP * way, way)
            if here is None or here["area"] > 4.5 * start["area"] or here["area"] < 0.12 * start["area"]:
                break
            step = here["middle"] - at
            if float(step @ way) < 0.3 * STEP or float(np.linalg.norm(step)) > 2.5 * STEP:      # the middle jumped to another branch at a fork: go straight on
                here["middle"] = at + STEP * way
                step = STEP * way
            at, far = here["middle"], far + float(np.linalg.norm(step))
            trail.append(at)
            if len(trail) > 3:
                new = trail[-1] - trail[-4]
                way = new / np.linalg.norm(new)
            out.append({"point": at, "axis": way * sign, "far": far, "d": 2.0 * math.sqrt(here["area"] / math.pi), "round": here["round"]})
    return sorted(out, key=lambda p: p["far"])


def nearest(eng: Any, man: mf.Manifold, q: np.ndarray, axis: np.ndarray, style: str) -> Optional[Dict[str, Any]]:
    """The nearest place on the same branch where `style` clicks: {"point", "axis", "far"}; None when the branch has none."""
    lo, hi = smallest(style) * 0.96, largest(style) * 1.12
    start = _section(man, q, axis)
    middle = q if start is None else start["middle"]
    ahead = [p for p in walk(man, q, axis) if lo <= p["d"] <= hi and p["round"] >= 0.93]
    # In a fork nobody can tell which way the branch runs: places with a clear direction that lie straight ahead, through the material, count too.
    ahead += [{**s, "far": float(np.linalg.norm(s["point"] - middle))} for s in branches(_near(man, middle, 130.0).simplify(0.1), style) if _through(man, middle, s["point"])]
    tried: List[np.ndarray] = []
    for p in sorted(ahead, key=lambda p: p["far"]):
        if any(float(np.linalg.norm(p["point"] - t)) < NEAR for t in tried):
            continue
        tried.append(p["point"])
        bad, got = try_place(eng, man, p["point"], p["axis"], style, build=True)
        if bad is None and separates(man, got["point"], got["axis"]):
            return {"point": got["point"], "axis": got["axis"], "far": float(np.linalg.norm(got["point"] - q))}
        if len(tried) >= 24:
            break
    return None


def _through(man: mf.Manifold, a: np.ndarray, b: np.ndarray) -> bool:
    """Does the straight way from `a` to `b` run inside the body."""
    steps = np.linspace(0.0, 1.0, max(3, int(float(np.linalg.norm(b - a)) / 6.0) + 1))[1:]
    return all(_on(man, a + t * (b - a)) for t in steps)


def separates(man: mf.Manifold, q: np.ndarray, axis: np.ndarray) -> bool:
    """Does one cut across the branch at `q` part the model in two: only then can its joint go together by itself."""
    return len(_halves(man, q, axis, 0.0)) == 2


def _halves(man: mf.Manifold, q: np.ndarray, axis: np.ndarray, wide: float) -> List[mf.Manifold]:
    from biotopo.print3d.branch_cuts import piece_at

    m = gs.frame(q, axis)
    comp = piece_at([c for c in man.transform(m.tolist()).slice(0.0).decompose() if float(c.area()) > 3.0], np.zeros(2))
    if comp is None:
        return [man]
    sheet = comp.offset(1.2).extrude(0.1).translate([0.0, 0.0, -0.05]).transform(gs.inverse(m).tolist())
    return [p for p in (man - sheet).decompose() if float(p.volume()) > 1.0]


# --------------------------------------------------------------------------------------
# A whole model
# --------------------------------------------------------------------------------------

def branches(man: mf.Manifold, style: str) -> List[Dict[str, Any]]:
    """Rough places on every branch of about the right thickness, met by planes across the three axes."""
    lo, hi = smallest(style) * 0.94, largest(style) * 1.12
    box, found = sc.box(man), []
    for a in range(3):
        rot = gs.frame(np.zeros(3), np.eye(3)[a])[:, :3]
        loc = man.transform(np.column_stack([rot, np.zeros(3)]).tolist())
        zs = np.arange(box[a] + 8.0, box[a + 3] - 8.0, GRID)
        rows = []
        for z in zs:
            check_cancelled()
            here = []
            for c in loc.slice(float(z)).decompose():
                area = float(c.area())
                if not 0.9 * math.pi / 4.0 * lo * lo < area < 2.0 * math.pi / 4.0 * hi * hi or area < 0.90 * float(c.hull().area()):
                    continue
                b = np.asarray(c.bounds(), dtype=np.float64)
                side = np.sort(b[2:] - b[:2])
                here.append(np.array([*(0.5 * (b[:2] + b[2:])), z, max(0.0, float(side[1] / max(side[0], 1e-6)) - 1.15) + max(0.0, 2.0 * math.sqrt(area / math.pi) / largest(style) - 1.0)]))
            rows.append(here)
        for before, here in zip(rows, rows[1:]):                         # the same branch in two neighbouring planes gives its direction
            for p in here:
                q = min(before, key=lambda s: float(np.linalg.norm(s[:3] - p[:3])), default=None)
                if q is None or float(np.linalg.norm(p[:3] - q[:3])) > 1.7 * GRID:
                    continue
                way = (p[:3] - q[:3]) @ rot
                mid = (0.5 * (p[:3] + q[:3])) @ rot
                if all(float(np.linalg.norm(mid - f["point"])) > NEAR for f in found):
                    found.append({"point": mid, "axis": way / np.linalg.norm(way), "odd": round(float(p[3] + q[3]), 1)})
    return found


def _too_large(eng: Any, man: mf.Manifold, room: float, joints: Sequence[np.ndarray] = ()) -> float:
    """0 when the part fits the bed with `room` to spare, else by how much it does not. `joints`: directions of its joints; one of them has to stand upright then, because a joint printed lying does not click."""
    bb = sc.box(man)
    ext = bb[3:] - bb[:3]
    bed = np.asarray(eng.bed) - room
    if len(joints):
        pts = sc.points_of(man)
        least = math.inf
        for a in joints:
            p = pts @ gs.frame(np.zeros(3), a)[:, :3].T
            if float(np.ptp(p[:, 2])) <= bed[2] and bed_layout._turns(p[:, :2], bed):
                return 0.0
            size = np.array([*np.sort(np.ptp(p[:, :2], axis=0)), np.ptp(p[:, 2])])
            least = min(least, float(np.sum(np.maximum(size / np.array([*np.sort(bed[:2]), bed[2]]) - 1.0, 0.0))))
        return 1.0 + least
    if np.all(ext <= bed) or (float(ext.max()) < 1.45 * float(bed.max()) and sc.place_on_bed(sc.points_of(man), bed, every=3) is not None):
        return 0.0
    return 1.0 + float(np.sum(np.maximum(np.sort(ext) / np.sort(bed) - 1.0, 0.0)))


def plan(eng: Any, man: mf.Manifold, style: str, room: float = ROOM[0], upright: bool = True, part_way: bool = False) -> Dict[str, Any]:
    """Cuts across single branches after which every part fits the bed: {"places": [...], "left": None}. When branches of the right thickness are not enough,
    "places" is empty and "left" tells which piece stays too large and what would help. `upright`: every part has to fit with a joint to the top, the way it clicks best.
    `part_way`: take off whole branches as long as that helps and give back what stays too large in "rest", to be divided in another way."""
    report_progress("Szukam na gałęziach miejsc, w których łączenie zaskoczy…", "Looking along the branches for places where the joint can click…")
    rough = man.simplify(0.15)
    spots = [s for s in branches(rough, style) if not part_way or s["odd"] < 3.0]      # a strip of a board is no branch: planes divide boards
    parts: List[Tuple[mf.Manifold, float]] = [(rough, _too_large(eng, rough, room))]
    stuck: List[mf.Manifold] = []

    def size_of(piece: mf.Manifold, cuts: Sequence[Dict[str, Any]]) -> float:
        b = sc.box(piece)
        return _too_large(eng, piece, room, [c["axis"] for c in cuts if np.all(c["point"] > b[:3] - 2.0) and np.all(c["point"] < b[3:] + 2.0) and _touches(piece, c)] if upright else ())
    chosen: List[Dict[str, Any]] = []
    known: Dict[int, Optional[Dict[str, Any]]] = {}

    def exact(k: int) -> Optional[Dict[str, Any]]:
        if k not in known:
            bad, got = try_place(eng, man, spots[k]["point"], spots[k]["axis"], style, build=True)
            known[k] = got if bad is None else None
        return known[k]

    while any(f > 0.0 for _p, f in parts) and len(chosen) < MOST_CUTS:
        worst = max(range(len(parts)), key=lambda i: parts[i][1])
        body, size = parts[worst]
        box = sc.box(body)
        options = []
        for k, s in enumerate(spots):
            if known.get(k, True) is None or np.any(s["point"] < box[:3]) or np.any(s["point"] > box[3:]) or any(float(np.linalg.norm(s["point"] - c["point"])) < 34.0 for c in chosen):
                continue
            check_cancelled()
            halves = _halves(body, s["point"], s["axis"], 0.0)
            if len(halves) != 2:
                continue
            sizes = [size_of(h, [*chosen, s]) for h in halves]
            spread = [float(np.linalg.norm(sc.box(h)[3:] - sc.box(h)[:3])) for h in halves]
            if part_way and min(sizes) > 0.0 and max(sizes) > size - 0.04 or part_way and max(sizes) > size + 0.01:      # a cut that makes nothing easier
                continue
            options.append(((sum(f > 0.0 for f in sizes), round(sum(sizes), 1), s["odd"], round(max(spread) / 25.0)), -min(spread), k, halves, sizes))      # of places on the same branch the rounder one
        options.sort(key=lambda o: o[:3])
        done = False
        for _rank, _less, k, halves, sizes in options:
            got = exact(k)
            if got is None or any(float(np.linalg.norm(got["point"] - c["point"])) < 34.0 for c in chosen):
                continue
            if sum(sizes) >= size + 1.0 and min(sizes) > 0.0 and float(min(h.volume() for h in halves)) < 0.01 * float(body.volume()):      # a crumb cut off a part that stays as large as it was
                continue
            chosen.append({"point": got["point"], "axis": got["axis"], "d": got["d"]})
            parts[worst:worst + 1] = list(zip(halves, sizes))
            report_progress(f"Miejsca na łączenia: {len(chosen)}. Za dużych kawałków zostało: {sum(f > 0.0 for _p, f in parts)}.", f"Places for joints: {len(chosen)}. Pieces still too large: {sum(f > 0.0 for _p, f in parts)}.")
            done = True
            break
        if not done and part_way:
            stuck.append(body)
            parts.pop(worst)
            continue
        if not done:
            return {"places": [], "left": _left(eng, body, room, style, bool(options))}
    if part_way:
        return {"places": chosen, "left": None, "rest": stuck + [p for p, f in parts if f > 0.0], "parts": [p for p, f in parts if f == 0.0]}
    if any(f > 0.0 for _p, f in parts):
        return {"places": [], "left": _left(eng, max(parts, key=lambda q: q[1])[0], room, style, True)}
    for c in list(chosen):                                               # a cut that a later one made needless goes away
        rest = [q for q in chosen if q is not c]
        pieces = [rough]
        for q in rest:
            pieces = [h for p in pieces for h in (_halves(p, q["point"], q["axis"], 0.0) if np.all(q["point"] >= sc.box(p)[:3]) and np.all(q["point"] <= sc.box(p)[3:]) and _on(p, q["point"]) else [p])]
        if rest and len(pieces) == len(rest) + 1 and all(size_of(p, rest) == 0.0 for p in pieces):
            chosen = rest
    return {"places": chosen, "left": None}


def _touches(man: mf.Manifold, cut: Dict[str, Any]) -> bool:
    """Is this cut one of the ends of the piece: material on one side of it."""
    return any(_on(man, cut["point"] + side * 2.0 * cut["axis"]) for side in (1.0, -1.0))


def _on(man: mf.Manifold, q: np.ndarray) -> bool:
    ball = mf.Manifold.sphere(0.4, 8).translate(np.asarray(q, dtype=np.float64).tolist())
    return float((man ^ ball).volume()) > 0.3 * float(ball.volume())


def _left(eng: Any, man: mf.Manifold, room: float, style: str, some: bool) -> Dict[str, str]:
    """Which piece stays too large, and what to change in the design so that it can be parted with joints that click."""
    bb = sc.box(man)
    ext, at = bb[3:] - bb[:3], 0.5 * (bb[:3] + bb[3:])
    size = " × ".join(f"{v:.0f}" for v in ext)
    bed = " × ".join(f"{v:.0f}" for v in eng.bed)
    where = ", ".join(f"{round(float(v)) + 0:d}" for v in at)
    lo, hi = f"{math.ceil(smallest(style)):.0f}", f"{math.floor(largest(style)):.0f}"
    flat = float(np.sort(ext)[0]) < 0.5 * float(np.sort(ext)[1]) or not some
    help_ = ((f"Zmniejsz ten kawałek (podstawę albo rozstaw gałęzi) tak, żeby zmieścił się na stole z zapasem {room:.0f} mm, albo zrób z niego ramiona o średnicy {lo}–{hi} mm.",
              f"Make this piece (its base or the spread of its branches) small enough for the bed with {room:.0f} mm to spare, or shape it as arms {lo}–{hi} mm thick.") if flat else
             (f"Daj tej części gałąź o średnicy {lo}–{hi} mm z prostym odcinkiem ok. 35 mm bez rozwidleń w miejscu, w którym ma się rozłączyć.",
              f"Give this piece a branch {lo}–{hi} mm thick with a straight stretch of about 35 mm free of forks where it should come apart."))
    return sp.two(f"Kawałek {size} mm (środek w {where}) nie mieści się na stole {bed} mm łączeniem do góry, a nie ma na nim miejsca, w którym łączenie zaskoczy i część się odłączy. {help_[0]}",
                  f"A piece of {size} mm (middle at {where}) does not fit the bed of {bed} mm with its joint to the top, and it has no place where a joint would click and free a part. {help_[1]}")

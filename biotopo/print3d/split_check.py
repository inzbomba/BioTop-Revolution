"""Independent check of a model divided into parts, whoever divided it: BioTop, an agent or a person.

Nothing here knows how a seam was made. Every number is measured on the finished parts: are they closed, do they
overlap, how wide is the gap between them, is any material lost or added, do they fit the printer and can they be
put together. `biotopo.print3d.site_split` uses it on its own work, `/api/split/check` on parts made elsewhere.

An assembly plan is a list of moves `{"moving": [ids], "fixed": [ids], "direction": [x, y, z], "twist": {...}|None}`
in the order of assembly; `direction` is where the moving group travels in its last, straight move. A step may carry a
`motion` instead of a twist, when the parts go together along a screw or an arc:
`{"kind": "straight"|"arc"|"screw", "direction", "axis", "axis_point_mm", "lead_mm" | "radius_mm", "travel_mm", "seat_mm", "reach_mm"}`;
`pose` says where the part is `s` mm before its seat. The first `travel_mm` run along the screw or the arc, the rest is straight.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np
import trimesh
from biotopo.engine.cancel import check_cancelled

V_TOL_MM3 = 0.05             # below this an intersection of two parts is rounding noise: sound splits measured 0.000, a shell suture across a solid block up to 0.017 (2026-12-24), touching STL parts up to 0.008 one metre from the origin;
#                              0.5 let a bump of 1.5 x 1.5 mm through that stood 0.2 mm into the other part
THICK_ENOUGH_MM = 15.0       # walls are not measured beyond this
MIN_WALL_MM = 0.8            # two passes of a 0.4 mm nozzle
AXES = [np.array(v, dtype=np.float64) for v in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))]


def say(pl: str, en: str, code: str, **more: Any) -> Dict[str, Any]:
    return {"code": code, "pl": pl, "en": en, **more}


def _pl(x: float, digits: int = 1) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


def box(man: mf.Manifold) -> np.ndarray:
    return np.asarray(man.bounding_box(), dtype=np.float64)


def boxes_meet(a: np.ndarray, b: np.ndarray, pad: float = 0.0) -> bool:
    return bool(np.all(a[:3] - pad <= b[3:]) and np.all(b[:3] - pad <= a[3:]))


def to_trimesh(man: mf.Manifold) -> trimesh.Trimesh:
    check_cancelled()
    out = man.to_mesh()
    return trimesh.Trimesh(np.asarray(out.vert_properties, dtype=np.float64)[:, :3], np.asarray(out.tri_verts, dtype=np.int64), process=False)


def points_of(man: mf.Manifold) -> np.ndarray:
    return np.asarray(man.to_mesh().vert_properties, dtype=np.float64)[:, :3]


def solids(man: mf.Manifold, min_volume: float = 1e-3) -> List[mf.Manifold]:
    """Separate pieces of material. A closed cavity comes back from `decompose` as a shell of negative volume: it is not a piece."""
    return [p for p in man.decompose() if float(p.volume()) > min_volume]


# ---------------------------------------------------------------- printer
def place_on_bed(points: np.ndarray, bed_mm: Sequence[float], slack: float = 0.0, every: int = 1) -> Optional[Dict[str, Any]]:
    """How to lay a part on the bed: which axis points up and the turn on the bed, or None when it does not fit at all.

    The upright position wins when it fits; the turn is searched every degree (`every` more for a rough answer).
    """
    check_cancelled()
    from scipy.spatial import ConvexHull, QhullError

    pts = np.asarray(points, dtype=np.float64)
    bx, by, bz = (float(b) - slack for b in bed_mm)
    for up in (2, 0, 1):
        height = float(np.ptp(pts[:, up]))
        if height > bz:
            continue
        flat = pts[:, [a for a in range(3) if a != up]]
        try:
            flat = flat[ConvexHull(flat).vertices]
        except (QhullError, ValueError):
            pass
        for deg in range(0, 180, every):
            c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
            w, d = float(np.ptp(flat @ [c, -s])), float(np.ptp(flat @ [s, c]))
            if w <= bx and d <= by:
                return {"up_axis": "XYZ"[up], "turn_deg": deg, "size_mm": [round(w, 1), round(d, 1), round(height, 1)]}
    return None


# ---------------------------------------------------------------- gap and walls at the seam
def _sample(tm: trimesh.Trimesh, lo: np.ndarray, hi: np.ndarray, count: int, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Random points on the walls inside the box, their normals and faces."""
    tri = tm.triangles
    idx = np.nonzero(np.all(tri.min(1) <= hi, 1) & np.all(tri.max(1) >= lo, 1))[0]
    area = tm.area_faces[idx]
    if not len(idx) or float(area.sum()) <= 0.0:
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0, dtype=int)
    face = idx[rng.choice(len(idx), size=count, p=area / area.sum())]
    r = rng.random((count, 2))
    over = r.sum(1) > 1.0
    r[over] = 1.0 - r[over]
    t = tri[face]
    p = t[:, 0] + r[:, :1] * (t[:, 1] - t[:, 0]) + r[:, 1:] * (t[:, 2] - t[:, 0])
    keep = np.all((p >= lo) & (p <= hi), 1)
    return p[keep], tm.face_normals[face][keep], face[keep]


def contact(a: trimesh.Trimesh, b: trimesh.Trimesh, b_man: mf.Manifold, reach: float = 1.5, seed: int = 11, count: int = 7000) -> Optional[Dict[str, Any]]:
    """Gap between two parts: from points on the walls of `a` straight out to the first wall of `b` that faces them."""
    check_cancelled()
    lo, hi = np.maximum(a.bounds[0], b.bounds[0]) - reach, np.minimum(a.bounds[1], b.bounds[1]) + reach
    if np.any(lo > hi):
        return None
    p, n, _f = _sample(a, lo, hi, count, np.random.default_rng(seed))
    hits, gaps = [], []
    for i, (q, w) in enumerate(zip(p, n)):
        hit = b_man.ray_cast((q - 0.02 * w).tolist(), (q + reach * w).tolist())
        if hit and float(np.dot(hit[0].normal, w)) < -0.7:
            hits.append(i)
            gaps.append(max(0.0, float(np.dot(np.asarray(hit[0].position) - q, w))))
    if len(hits) < 12:
        return None
    normal, gap = n[hits].mean(0), np.asarray(gaps)
    length = float(np.linalg.norm(normal))
    return {"points": p[hits], "gap": gap, "median_mm": float(np.median(gap)), "p5_mm": float(np.percentile(gap, 5)), "normal": normal / length if length > 1e-6 else None}


def wall_near(man: mf.Manifold, tm: trimesh.Trimesh, seam: np.ndarray, whole: Optional[mf.Manifold] = None, radius: float = 8.0,
              count: int = 160, seed: int = 5) -> Optional[Dict[str, float]]:
    """Thinnest walls (1st percentile, at most 15 mm) of a part near the seam points, and of the undivided body in the same places."""
    from scipy.spatial import cKDTree

    p, n, _f = _sample(tm, seam.min(0) - radius, seam.max(0) + radius, 5000, np.random.default_rng(seed))
    if len(p) < 20:
        return None
    near = cKDTree(seam).query(p)[0] < radius
    p, n = p[near][:count], n[near][:count]
    after: List[float] = []
    before: List[float] = []
    thinnest: Tuple[float, Optional[np.ndarray]] = (math.inf, None)
    for q, w in zip(p, n):
        for body, out in ((man, after), (whole, before)):
            if body is None or (body is whole and not body.ray_cast((q + 0.02 * w).tolist(), (q - 0.02 * w).tolist())):
                continue                                   # only walls that were there before the cut can be compared
            hit = body.ray_cast((q - 0.005 * w).tolist(), (q - THICK_ENOUGH_MM * w).tolist())      # a short ray: only thin places matter
            if not hit:
                out.append(THICK_ENOUGH_MM)
            elif float(np.dot(hit[0].normal, w)) < -0.9:
                t = float(np.linalg.norm(np.asarray(hit[0].position) - q))
                if t > 0.02:
                    out.append(t)
                    if out is after and t < thinnest[0]:
                        thinnest = (t, q)
    if len(after) < 15:
        return None
    return {"p1_mm": float(np.percentile(after, 1)), "before_p1_mm": float(np.percentile(before, 1)) if len(before) >= 15 else float("inf"), **({"at": thinnest[1].tolist()} if thinnest[1] is not None else {})}


def new_thin_spots(man: mf.Manifold, tm: trimesh.Trimesh, seam: np.ndarray, whole: mf.Manifold, limit: float = MIN_WALL_MM, radius: float = 8.0, count: int = 1200, seed: int = 6) -> int:
    """Places on the old skin near a seam where the cut has left a wall under `limit` that was not thin before: one pore just behind a wave does not show in a percentile."""
    from scipy.spatial import cKDTree

    p, n, _f = _sample(tm, seam.min(0) - radius, seam.max(0) + radius, 6000, np.random.default_rng(seed))
    if len(p) < 20:
        return 0
    near = cKDTree(seam).query(p)[0] < radius
    found = 0
    for q, w in zip(p[near][:count], n[near][:count]):
        hit = man.ray_cast((q - 0.005 * w).tolist(), (q - limit * w).tolist())
        if not hit or float(np.dot(hit[0].normal, w)) > -0.9:
            continue
        t = float(np.linalg.norm(np.asarray(hit[0].position) - q))
        if t > 0.02 and whole.ray_cast((q + 0.02 * w).tolist(), (q - 0.02 * w).tolist()) and not whole.ray_cast((q - 0.03 * w).tolist(), (q - max(1.15 * t, min(1.3 * t, limit)) * w).tolist()):
            found += 1
    return found


NECK_SHARE = 0.65            # a branch that thins below this share of its section beside the seam is weaker than the joint
NECK_WANTED = 0.75           # the share that puts it right
NECK_NOZZLES = 20.0          # thicker than this many nozzles a branch has room for real infill


def narrow_neck(man: mf.Manifold, start: Sequence[float], way: Sequence[float], nozzle_mm: float = 0.4) -> Optional[Dict[str, Any]]:
    """A thin neck of the branch beside a seam, measured on the finished part: from `start`, just beyond the seam, along the branch in the direction `way`.

    Sections are taken square to the branch, whose middle is followed on the way. A neck is thinner than the branch beside the seam and widens again: the tip
    of a branch is none. Returns {diameter_mm (of a circle of the same area), area_mm2, wanted_mm, walls (outlines that fill it), at_mm}, or None.
    """
    from biotopo.print3d.grown_seams import frame

    p, d = np.asarray(start, dtype=np.float64), np.asarray(way, dtype=np.float64) / np.linalg.norm(way)

    def section(q: np.ndarray, body: mf.Manifold) -> Optional[Tuple[np.ndarray, float]]:
        m = frame(q, d)
        best = None
        for c in body.transform(m.tolist()).slice(0.0).decompose():
            area = float(c.area())
            if area < 0.8:
                continue
            b = np.asarray(c.bounds(), dtype=np.float64)
            off = float(np.linalg.norm(np.maximum(np.maximum(b[:2], -b[2:]), 0.0))) + 0.05 * float(np.linalg.norm(b[:2] + b[2:]))
            if best is None or off < best[0]:
                loops = [np.asarray(r, dtype=np.float64) for r in c.to_polygons()]
                cr = [r[:, 0] * np.roll(r[:, 1], -1) - np.roll(r[:, 0], -1) * r[:, 1] for r in loops]
                mid = sum(((r + np.roll(r, -1, 0)) * w[:, None]).sum(0) for r, w in zip(loops, cr)) / (6.0 * area)
                best = (off, m[:, :3].T @ np.array([*mid, 0.0]), area)
        return None if best is None else (q + best[1], best[2])

    first = section(p, man ^ mf.Manifold.sphere(30.0, 16).translate(p.tolist()))
    if first is None:
        return None
    wide = math.sqrt(4.0 * first[1] / math.pi)
    if wide > 4.0 * NECK_NOZZLES * nozzle_mm:                             # nothing that thin belongs to a branch this thick
        return None
    reach, step = 2.5 * wide + 8.0, max(0.9, 0.12 * wide)
    near = man ^ mf.Manifold.cube([2.0 * (reach + wide)] * 3, True).translate(p.tolist())
    near = near.simplify(0.02)
    at, areas, beside = [], [], 0.0
    p = first[0]
    for k in range(int(reach / step) + 1):
        got = section(p, near)
        if got is None or (areas and float(np.linalg.norm(got[0] - p)) > 0.5 * wide):      # the end of the branch
            break
        if areas and got[1] > 2.5 * beside:                              # it has run into something larger: that counts as widening again
            at.append(got[0])
            areas.append(got[1])
            break
        moved = got[0] - (at[-1] if at else got[0])
        if float(np.linalg.norm(moved)) > 0.5 * step:
            d = d + 0.35 * moved / np.linalg.norm(moved)
            d = d / np.linalg.norm(d)
        at.append(got[0])
        areas.append(got[1])
        if k * step <= wide:
            beside = max(beside, got[1])
        p = got[0] + step * d
    if len(areas) < 4:
        return None
    waists = [k for k in range(1, len(areas) - 1) if max(areas[k:]) >= 1.15 * areas[k] and areas[k] <= NECK_SHARE * max(areas[:k])]      # thinner than what lies between it and the seam, and it widens again
    if not waists:
        return None
    i = min(waists, key=lambda k: areas[k])
    beside = min(beside, max(areas[:i]))
    size = math.sqrt(4.0 * areas[i] / math.pi)
    if size > NECK_NOZZLES * nozzle_mm:
        return None
    return {"diameter_mm": round(size, 1), "area_mm2": round(areas[i], 1), "wanted_mm": round(math.sqrt(4.0 * NECK_WANTED * beside / math.pi), 1),
            "walls": int(math.ceil(size / (2.0 * 1.125 * nozzle_mm))), "at_mm": [round(float(v), 1) for v in at[i]]}


# ---------------------------------------------------------------- putting together
def turn(man: mf.Manifold, point: Sequence[float], axis: Sequence[float], deg: float) -> mf.Manifold:
    k = np.asarray(axis, dtype=np.float64)
    k = k / np.linalg.norm(k)
    c, a = np.asarray(point, dtype=np.float64), math.radians(float(deg))
    m = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
    rot = np.eye(3) + math.sin(a) * m + (1.0 - math.cos(a)) * (m @ m)
    return man.transform(np.column_stack([rot, c - rot @ c]).tolist())


def pose(motion: Dict[str, Any], s: float) -> np.ndarray:
    """3 x 4 matrix of a part backed off by `s` mm along its way in (a screw: mm along the axis). s = 0 is the seat."""
    kind = motion["kind"]
    d = np.asarray(motion["direction"], dtype=np.float64)
    d = d / np.linalg.norm(d)
    if kind == "straight":
        return np.column_stack([np.eye(3), -float(s) * d])
    k = np.asarray(motion["axis"], dtype=np.float64)
    k = k / np.linalg.norm(k)
    p = np.asarray(motion["axis_point_mm"], dtype=np.float64)
    on = min(float(s), float(motion["travel_mm"]))
    a = on / float(motion["radius_mm"]) if kind == "arc" else 2.0 * math.pi * on / float(motion["lead_mm"])
    m = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
    rot = np.eye(3) + math.sin(a) * m + (1.0 - math.cos(a)) * (m @ m)
    move = p - rot @ p
    if kind == "screw":
        move = move + float(s) * k
    elif float(s) > on:
        move = move - (float(s) - on) * (rot @ d)
    return np.column_stack([rot, move])


def _corners(b: np.ndarray) -> np.ndarray:
    return np.array([[b[i], b[j], b[k]] for i in (0, 3) for j in (1, 4) for k in (2, 5)], dtype=np.float64)


def _along_motion(moving: Sequence[mf.Manifold], fixed: Sequence[mf.Manifold], motion: Dict[str, Any], v_tol: float, coarse: float, stop_at_hit: bool, fine: Optional[float]) -> Dict[str, Any]:
    """The way in along a screw, an arc or a straight line, looked at backwards. Close to the seam every `fine` mm measured at the skin, the whole group more
    coarsely, then straight out."""
    check_cancelled()
    travel, reach = float(motion.get("travel_mm") or 0.0), float(motion.get("reach_mm") or 0.0)
    fbox = [box(f) for f in fixed]
    turn_per_mm = 0.0 if motion["kind"] == "straight" else 1.0 / float(motion["radius_mm"]) if motion["kind"] == "arc" else 2.0 * math.pi / float(motion["lead_mm"])
    worst, at_mm = 0.0, None

    def hit(group: Sequence[mf.Manifold], corners: Sequence[np.ndarray], rest: Sequence[mf.Manifold], rest_box: Sequence[np.ndarray], s: float) -> float:
        m = pose(motion, s)
        v = 0.0
        for g, c in zip(group, corners):
            p = c @ m[:, :3].T + m[:, 3]                                  # the turned box holds the turned part: never less than the exact box, and the mesh stays untouched
            qb = np.concatenate([p.min(0), p.max(0)])
            meet = [f for f, fb in zip(rest, rest_box) if boxes_meet(qb, fb)]
            if meet:
                q = g.transform(m.tolist())
                v += sum(float((q ^ f).volume()) for f in meet)
        return v

    def sweep(group: Sequence[mf.Manifold], rest: Sequence[mf.Manifold], stations: Sequence[float]) -> bool:
        nonlocal worst, at_mm
        rest_box, corners = [box(f) for f in rest], [_corners(box(g)) for g in group]
        for s in stations:
            v = hit(group, corners, rest, rest_box, s)
            if v > worst:
                worst, at_mm = v, round(float(s), 2)
            if v > v_tol and stop_at_hit:
                return False
        return True

    seats = [np.asarray(q, dtype=np.float64) for q in (motion.get("seats_mm") or ([motion["seat_mm"]] if motion.get("seat_mm") is not None else []))]
    seats = seats if fine else []
    fine = fine or 0.3
    step = fine / math.hypot(1.0, turn_per_mm * reach) if motion["kind"] == "screw" else fine
    ok = True
    for seat in seats:                                                  # the seam itself: small pieces, small steps
        way = np.asarray(motion["direction"], dtype=np.float64) / np.linalg.norm(motion["direction"])
        ball = mf.Manifold.sphere(1.6 * reach + 4.0, 20).translate(seat.tolist())
        crate = mf.Manifold.batch_hull([ball.translate((-k * (travel + 2.0) * way).tolist()) for k in (-1.0, 1.0)])
        near = [[q.simplify(0.015) for q in (g ^ crate for g in group) if not q.is_empty()] for group in (moving, fixed)]
        if near[0] and near[1]:
            close = min(travel, 30.0)                                    # a long slide: past the first 30 mm every 0.8 mm, no wall is thinner than two passes of the nozzle
            stations = np.linspace(0.0, close, int(np.clip(math.ceil(close / step), 1, 1500)) + 1).tolist()
            if travel > close:
                stations += np.linspace(close, travel, int(math.ceil((travel - close) / 0.8)) + 1).tolist()[1:]
            ok = sweep(near[0], near[1], stations) and ok
            if not ok and stop_at_hit:
                return {"ok": False, "collision_mm3": round(worst, 3), "at_mm": at_mm, "at_deg": None}
    arm = 0.0
    if turn_per_mm:                                                     # far ends of the group swing further than the seam
        k = np.asarray(motion["axis"], dtype=np.float64) / np.linalg.norm(motion["axis"])
        corners = np.concatenate([_corners(box(g)) for g in moving])
        arm = float(np.linalg.norm(np.cross(corners - np.asarray(motion["axis_point_mm"], dtype=np.float64), k), axis=1).max())
    count = int(np.clip(math.ceil(travel * math.hypot(1.0, turn_per_mm * arm) / coarse), 8, MAX_STATIONS // 2))      # beyond that the step is wider and the report says so
    ok = sweep(moving, fixed, np.linspace(0.0, travel, count + 1).tolist()) and ok
    widest = travel * math.hypot(1.0, turn_per_mm * arm) / count
    if ok or not stop_at_hit:
        out = pose(motion, travel)
        gone = [g.transform(out.tolist()) for g in moving]
        tail = out[:, :3] @ (np.asarray(motion["direction"], dtype=np.float64) / np.linalg.norm(motion["direction"])) if motion["kind"] != "screw" else -np.asarray(motion["axis"], dtype=np.float64) / np.linalg.norm(motion["axis"])
        far = _stations(_travel([box(g) for g in gone], fbox, -tail) + 0.5, coarse)
        widest = max([widest] + np.diff(far).tolist())
        ok = sweep(moving, fixed, [travel + s for s in far]) and ok
    return {"ok": worst <= v_tol, "collision_mm3": round(worst, 3), "at_mm": at_mm if worst > v_tol else None, "at_deg": None, "step_mm": round(widest, 2)}


def _travel(moving: Sequence[np.ndarray], fixed: Sequence[np.ndarray], back: np.ndarray) -> float:
    """How far a group must be backed off along `back` until its box leaves the box of the rest."""
    lo, hi = np.min([b[:3] for b in fixed], 0), np.max([b[3:] for b in fixed], 0)
    mlo, mhi = np.min([b[:3] for b in moving], 0), np.max([b[3:] for b in moving], 0)
    out = [((hi[a] - mlo[a]) / back[a] if back[a] > 0 else (mhi[a] - lo[a]) / -back[a]) for a in range(3) if abs(back[a]) > 1e-6]
    return max(0.0, min(out)) if out else 0.0


MAX_STATIONS = 2000          # 3 m of travel at full density; a longer way in is looked at more coarsely and the report says so


def _stations(length: float, coarse: float) -> List[float]:
    """Distances from the seat at which the way in is looked at: the seat itself, dense near it, then every `coarse` mm.

    Two walls of 0.8 mm cannot pass each other unseen between stations 1.5 mm apart.
    """
    near = [0.0, 0.1, 0.25, 0.5] + [1.0 + k for k in range(12)]
    step = max(coarse, (length - 12.0) / MAX_STATIONS)
    far = np.arange(12.0 + step, length, step).tolist() if length > 12.0 + step else []
    return [x for x in near + far if x < length] + [length]


def _small(v: float) -> str:
    return f"{v:.1f}" if v >= 1.0 else f"{v:.2f}"


def _noise(parts: Sequence[mf.Manifold]) -> float:
    """Volume of an intersection that means nothing, mm3. Rounding grows with the distance from the origin; a crumb-sized part must not hide in it."""
    far = max(float(np.abs(box(m)).max()) for m in parts)
    return min(V_TOL_MM3 * float(np.clip(far / 1000.0, 1.0, 10.0)), 0.02 * min(float(m.volume()) for m in parts))


def move_in(moving: Sequence[mf.Manifold], fixed: Sequence[mf.Manifold], direction: Sequence[float], twist: Optional[Dict[str, Any]] = None,
            coarse: float = 1.5, stop_at_hit: bool = True, motion: Optional[Dict[str, Any]] = None, fine: Optional[float] = 0.3) -> Dict[str, Any]:
    """Can the group get to its place along `direction` (and then turn), or along `motion`? Checked backwards, from the seated pose out to free space.
    `fine`: step close to the seams of a motion; None leaves the seams to a check already made and looks only at the whole group."""
    d = np.asarray(direction, dtype=np.float64)
    d = d / np.linalg.norm(d)
    if not fixed or not moving:
        return {"ok": True, "collision_mm3": 0.0, "at_mm": None, "at_deg": None}
    fbox = [box(f) for f in fixed]
    v_tol = _noise([*moving, *fixed])
    if motion:
        return _along_motion(moving, fixed, motion, v_tol, coarse, stop_at_hit, fine)

    def hit(group: Sequence[mf.Manifold], boxes: Sequence[np.ndarray]) -> float:
        return sum(float((g ^ f).volume()) for g, gb in zip(group, boxes) for f, fb in zip(fixed, fbox) if boxes_meet(gb, fb))

    worst, at_mm, at_deg, widest = 0.0, None, None, 0.0
    group = list(moving)
    if twist:
        angle = float(twist["angle_deg"])
        k_ax = np.asarray(twist["axis"], dtype=np.float64) / np.linalg.norm(twist["axis"])
        arm = max(float(np.linalg.norm(np.cross(points_of(m) - np.asarray(twist["axis_point_mm"], dtype=np.float64), k_ax), axis=1).max()) for m in moving)
        steps = int(np.clip(math.ceil(math.radians(abs(angle)) * arm / 1.5), 20, 720))
        widest = math.radians(abs(angle)) * arm / steps
        for k in range(1, steps + 1):
            turned = [turn(m, twist["axis_point_mm"], twist["axis"], -angle * k / steps) for m in moving]
            v = hit(turned, [box(t) for t in turned])
            if v > worst:
                worst, at_deg = v, round(abs(angle) * k / steps, 1)
            if v > v_tol and stop_at_hit:
                return {"ok": False, "collision_mm3": round(v, 3), "at_mm": None, "at_deg": at_deg}
        group = [turn(m, twist["axis_point_mm"], twist["axis"], -angle) for m in moving]
    gbox = [box(g) for g in group]
    stations = _stations(_travel(gbox, fbox, -d) + 0.5, coarse)
    widest = max([widest] + np.diff(stations).tolist())
    for s in stations:
        off = -s * d
        v = hit([g.translate(off.tolist()) for g in group], [b + np.concatenate([off, off]) for b in gbox])
        if v > worst:
            worst, at_mm = v, round(float(s), 2)
        if v > v_tol and stop_at_hit:
            return {"ok": False, "collision_mm3": round(v, 3), "at_mm": at_mm, "at_deg": at_deg}
    return {"ok": worst <= v_tol, "collision_mm3": round(worst, 3), "at_mm": at_mm if worst > v_tol else None, "at_deg": at_deg if worst > v_tol else None, "step_mm": round(widest, 2)}


def find_plan(parts: Sequence[mf.Manifold], directions: Sequence[Sequence[float]] = (), keep_together: Sequence[Sequence[int]] = ()) -> Tuple[List[Dict[str, Any]], List[List[int]]]:
    """Look for an order of assembly by taking the whole apart: first along a clean gap between two groups, else one part at a time.

    Returns (moves in the order of assembly, groups of part ids that could not be separated).
    """
    man = {i + 1: m for i, m in enumerate(parts)}
    bbs = {i: box(m) for i, m in man.items()}
    dirs = [np.asarray(d, dtype=np.float64) / np.linalg.norm(d) for d in directions] + AXES
    stuck: List[List[int]] = []

    def two_groups(ids: List[int]) -> Optional[Dict[str, Any]]:
        options = []
        for a in range(3):
            order = sorted(ids, key=lambda i: bbs[i][a] + bbs[i][a + 3])
            for k in range(1, len(order)):
                low, high = order[:k], order[k:]
                overlap = max(bbs[i][a + 3] for i in low) - min(bbs[i][a] for i in high)
                size = min(min(bbs[i][a + 3] - bbs[i][a] for i in low), min(bbs[i][a + 3] - bbs[i][a] for i in high))
                if overlap < max(2.0, 0.45 * size):
                    options.append((overlap > 12.0, abs(len(order) - 2 * k), overlap, a, low, high))
        for _far, _bal, _ov, a, low, high in sorted(options, key=lambda o: o[:3]):
            up = np.eye(3)[a]
            for moving, fixed, back in ((high, low, up), (low, high, -up)):
                if move_in([man[i] for i in moving], [man[i] for i in fixed], -back)["ok"]:
                    return {"moving": moving, "fixed": fixed, "direction": (-back).tolist()}
                break                                      # the other way round is the same relative motion
        return None

    def one_part(ids: List[int]) -> Optional[Dict[str, Any]]:
        for i in sorted(ids, key=lambda q: float(man[q].volume())):
            rest = [q for q in ids if q != i]
            for d in dirs:
                if move_in([man[i]], [man[q] for q in rest], d)["ok"]:
                    return {"moving": [i], "fixed": rest, "direction": d.tolist()}
        return None

    def take_apart(ids: List[int]) -> List[Dict[str, Any]]:
        if len(ids) < 2:
            return []
        move = two_groups(ids) or one_part(ids)
        if move is None:
            stuck.append(ids)
            return []
        return take_apart(sorted(move["fixed"])) + take_apart(sorted(move["moving"])) + [{**move, "twist": None}]

    return take_apart(sorted(man)), stuck


# ---------------------------------------------------------------- the whole check
def check_split(whole: Optional[mf.Manifold], parts: Sequence[mf.Manifold], bed_mm: Sequence[float], clearance_mm: Optional[float] = None,
                plan: Optional[Sequence[Dict[str, Any]]] = None, entangled: Sequence[Sequence[int]] = (), names: Optional[Sequence[str]] = None,
                expected_kerf_mm3: Optional[float] = None, walls: bool = True, joined: Optional[Sequence[Sequence[int]]] = None,
                gaps: Optional[Dict[Any, Tuple[float, float]]] = None) -> Dict[str, Any]:
    """Measure finished parts. `problems` make the split unusable, `remarks` are deviations the user should know about.

    Without `plan` the program looks for an order of assembly itself. `entangled`: groups of parts that come from separate
    pieces already locked inside one another in the model; their mutual assembly is not held against the split.
    `gaps`: {frozenset((a, b)): (smallest, largest) mm} asked for between two parts; joints of one pair may have different gaps.
    `joined`: pairs that share a seam, when known; only their gap is compared with the one asked for (other neighbours
    may have been that far apart in the model already).
    """
    ids = list(range(1, len(parts) + 1))
    name = {i: (names[i - 1] if names else str(i)) for i in ids}
    problems: List[Dict[str, Any]] = []
    remarks: List[Dict[str, Any]] = []
    rows: List[Dict[str, Any]] = []
    for i, m in zip(ids, parts):
        pieces = solids(m)
        lay = place_on_bed(points_of(m), bed_mm)
        size = [round(float(v), 1) for v in box(m)[3:] - box(m)[:3]]
        rows.append({"part_id": i, "pieces": len(pieces), "fits_bed": lay is not None, "print_position": lay, "size_mm": size, "volume_mm3": round(float(m.volume()), 1)})
        if len(pieces) != 1:
            problems.append(say(f"Część {name[i]} składa się z {len(pieces)} osobnych kawałków.", f"Part {name[i]} consists of {len(pieces)} separate pieces.", "loose_pieces", parts=[i]))
        if lay is None:
            problems.append(say(f"Część {name[i]} ({'×'.join(f'{v:.0f}' for v in size)} mm) nie mieści się na stole {'×'.join(f'{float(b):.0f}' for b in bed_mm)} mm.",
                                f"Part {name[i]} ({'×'.join(f'{v:.0f}' for v in size)} mm) does not fit the {'×'.join(f'{float(b):.0f}' for b in bed_mm)} mm bed.", "too_big", parts=[i]))
    seams = None if joined is None else {frozenset(int(i) for i in p) for p in joined}
    reach = max(1.5, 3.0 * float(clearance_mm or 0.0))
    boxes = [box(m) for m in parts]
    tms: Dict[int, trimesh.Trimesh] = {}
    pairs, worst, measured, twice, uneven = [], 0.0, [], 0.0, []
    for x in range(len(parts)):
        for y in range(x + 1, len(parts)):
            if not boxes_meet(boxes[x], boxes[y], reach):
                continue
            v = float((parts[x] ^ parts[y]).volume())
            worst, twice = max(worst, v), twice + v
            if v > _noise([parts[x], parts[y]]):
                problems.append(say(f"Części {name[x + 1]} i {name[y + 1]} nachodzą na siebie ({_small(v).replace('.', ',')} mm³).", f"Parts {name[x + 1]} and {name[y + 1]} overlap ({_small(v)} mm³).", "overlap", parts=[x + 1, y + 1]))
            for k in (x, y):
                tms.setdefault(k, to_trimesh(parts[k]))
            c = contact(tms[x], tms[y], parts[y], reach)
            if c is None:
                continue
            row: Dict[str, Any] = {"parts": [x + 1, y + 1], "gap_median_mm": round(c["median_mm"], 3), "gap_p5_mm": round(c["p5_mm"], 3)}
            measured.append(c["gap"])
            least, most = (gaps or {}).get(frozenset((x + 1, y + 1)), (clearance_mm, clearance_mm))
            if least is not None and (seams is None or frozenset((x + 1, y + 1)) in seams) and not least - max(0.03, 0.35 * least) <= c["median_mm"] <= most + max(0.03, 0.35 * most):
                uneven.append((x + 1, y + 1, c["median_mm"], least, most))
            if walls:
                seen = [wall_near(parts[k], tms[k], c["points"], whole, count=400) for k in (x, y)]
                seen = [s for s in seen if s]
                if seen:
                    row["thinnest_wall_mm"] = round(min(s["p1_mm"] for s in seen), 2)
                    worse = [s for s in seen if s["p1_mm"] < MIN_WALL_MM and s["p1_mm"] < 0.7 * s["before_p1_mm"]]      # each part against its own wall before the cut
                    if worse:
                        s = min(worse, key=lambda q: q["p1_mm"])
                        remarks.append(say(f"Przy szwie między częściami {name[x + 1]} i {name[y + 1]} ścianka ma miejscami {_pl(s['p1_mm'])} mm.",
                                           f"At the seam between parts {name[x + 1]} and {name[y + 1]} the wall is {s['p1_mm']:.1f} mm in places.", "thin_wall", parts=[x + 1, y + 1], wall_mm=round(s["p1_mm"], 2), at_mm=[round(v, 1) for v in s["at"]] if "at" in s else None))
            pairs.append(row)
    all_gaps = np.concatenate(measured) if measured else None
    if uneven:
        lo_g, hi_g = min(u[2] for u in uneven), max(u[2] for u in uneven)
        who = ", ".join(f"{name[a]}–{name[b]}" for a, b, *_g in uneven[:8]) + ("…" if len(uneven) > 8 else "")
        lo_a, hi_a = min(u[3] for u in uneven), max(u[4] for u in uneven)
        want = f"{lo_a:.2f}" if hi_a - lo_a < 0.005 else f"{lo_a:.2f}–{hi_a:.2f}"
        span = f"{lo_g:.2f}" if hi_g - lo_g < 0.01 else f"{lo_g:.2f}–{hi_g:.2f}"
        remarks.append(say(f"Między częściami {who} luz wynosi {span.replace('.', ',')} mm, a zadany to {want.replace('.', ',')} mm.",
                           f"Between parts {who} the gap is {span} mm, while {want} mm was asked for.", "clearance_differs", pairs=[[a, b] for a, b, *_g in uneven]))
    volume: Optional[Dict[str, float]] = None
    if whole is not None:
        total, covered = float(whole.volume()), sum(float((m ^ whole).volume()) for m in parts)
        added = sum(float(m.volume()) for m in parts) - covered
        inside = covered if twice < 1e-3 else float((mf.Manifold.batch_boolean(list(parts), mf.OpType.Add) ^ whole).volume())      # material claimed twice counts once
        lost = total - inside - float(expected_kerf_mm3 or 0.0)
        volume = {"whole_mm3": round(total, 1), "parts_mm3": round(covered + added, 1), "added_mm3": round(added, 1), "missing_mm3": round(total - inside, 1)}
        if added > max(5.0, 0.002 * total) or added > 0.05 * total:
            (problems if added > 0.05 * total else remarks).append(
                say(f"Podział dodał {_pl(added / 1000.0)} cm³ materiału, którego nie ma w modelu ({_pl(100.0 * added / total)}%).",
                    f"The split added {added / 1000.0:.1f} cm³ of material that is not in the model ({100.0 * added / total:.1f}%).", "material_added"))
        if expected_kerf_mm3 is not None and lost > min(max(50.0, 0.005 * total), 0.03 * total):
            problems.append(say(f"Po podziale brakuje {_pl(lost / 1000.0)} cm³ materiału ({_pl(100.0 * lost / total)}%).", f"{lost / 1000.0:.1f} cm³ of material is missing after the split ({100.0 * lost / total:.1f}%).", "material_lost"))
        elif expected_kerf_mm3 is None and total - inside > 0.03 * total:
            problems.append(say(f"Części nie wypełniają modelu: brakuje {_pl((total - inside) / 1000.0)} cm³ ({_pl(100.0 * (total - inside) / total)}%).",
                                f"The parts do not fill the model: {(total - inside) / 1000.0:.1f} cm³ is missing ({100.0 * (total - inside) / total:.1f}%).", "material_lost"))
    light = list(parts)
    if sum(m.num_tri() for m in parts) > 120_000:
        light = [m.simplify(0.01) for m in parts]
    given = plan is not None
    if plan is None:
        plan, stuck = find_plan(light)
        for ids_ in stuck:
            if not any(set(ids_) <= set(e) for e in entangled):
                problems.append(say(f"Nie znalazłem sposobu złożenia części {', '.join(name[i] for i in ids_)}: zahaczają o siebie przy ruchu wzdłuż osi modelu. Jeśli wchodzą inaczej, podaj kierunek albo ruch śrubowy lub po łuku (motion).",
                                    f"No way was found to put parts {', '.join(name[i] for i in ids_)} together: they catch on each other when moved along the axes of the model. If they go in another way, give the direction or a motion along a screw or an arc (motion).", "cannot_assemble", parts=list(ids_)))
    if seams is not None:
        unseen = sorted(tuple(sorted(p)) for p in seams if len(p) == 2 and not any(set(r["parts"]) == p for r in pairs))
        if unseen:
            who = ", ".join(f"{name[a]}–{name[b]}" for a, b in unseen)
            remarks.append(say(f"Luzu między częściami {who} nie dało się zmierzyć, bo styk jest za mały albo za szeroki.", f"The gap between parts {who} could not be measured, the contact is too small or too wide.", "gap_not_measured", pairs=[list(u) for u in unseen]))
    steps = []
    for k, mv in enumerate(plan, start=1):
        res = {"ok": True, "collision_mm3": 0.0, "at_mm": None, "at_deg": None}
        if given:
            res = move_in([light[i - 1] for i in mv["moving"]], [light[i - 1] for i in mv["fixed"]], mv["direction"], mv.get("twist"), stop_at_hit=False, motion=mv.get("motion"))
            if not res["ok"]:
                problems.append(say(f"Krok {k}: część {', '.join(name[i] for i in mv['moving'])} zahacza przy wsuwaniu ({_small(res['collision_mm3']).replace('.', ',')} mm³).",
                                    f"Step {k}: part {', '.join(name[i] for i in mv['moving'])} catches on the way in ({_small(res['collision_mm3'])} mm³).", "blocked", parts=list(mv["moving"])))
        if res.get("step_mm", 0.0) > 1.6:
            remarks.append(say(f"Krok {k}: droga wsuwania jest tak długa, że sprawdzono ją co {_pl(res['step_mm'])} mm. Cieńsze przeszkody mogły umknąć.",
                               f"Step {k}: the way in is so long that it was looked at every {res['step_mm']:.1f} mm. Thinner obstacles could be missed.", "coarse_check"))
        steps.append({"step": k, "moving": list(mv["moving"]), "fixed": list(mv["fixed"]), "direction": [round(float(v), 5) for v in mv["direction"]], "twist": mv.get("twist"), **({"motion": mv["motion"]} if mv.get("motion") else {}), **res})
    return {
        "ok": not problems, "problems": problems, "remarks": remarks, "parts": rows, "pairs": pairs, "volume": volume, "assembly": steps, "assembly_source": "given" if given else "found",
        "max_overlap_mm3": round(worst, 3), "gap_median_mm": None if all_gaps is None else round(float(np.median(all_gaps)), 3),
        "gap_p5_mm": None if all_gaps is None else round(float(np.percentile(all_gaps, 5)), 3),
    }

"""Parts of a divided model laid out the way they go to print: which side down, which plate, where on it.

Orientation: among the sides along the axes of the model and the largest flat faces of the part, the one with the least
underside hanging in the air (the higher, the worse) on which the part does not stand on a narrow edge; a slicer may still
choose another. Plates: the largest part first, each next one in the first
free place of a plate already started, compared by the outline of its shadow, else on a new plate. The finished plates are
then measured again on the exact shadows (`overlap_mm2`, `inside`), so that the answer does not rest on the raster used for searching.

`matrix` (3 rows of 4) takes a point of the model to the plate: corner of the bed at 0, 0, its surface at z = 0, in mm.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np

from biotopo.print3d import print_stands

GAP_MM = 5.0                 # room between neighbours on one plate (brim, nozzle)
STEADY = 0.25                # the weight falls at least a quarter of its height inside the base: about 14 degrees before it tips
HELD_MM = 2.0
FLAT_ENOUGH = 150.0          # mm2 of flat face on the bed: less than that and a part with a joint that clicks gets a stand
OVERHANG_COS = math.cos(math.radians(45.0))      # a face flatter than 45 degrees that looks down needs something below it
OUTLINE_TOL = 0.05
FIT_TOL = 0.005


def _mesh(man: mf.Manifold) -> Tuple[np.ndarray, np.ndarray]:
    m = man.to_mesh()
    return np.asarray(m.vert_properties, dtype=np.float64)[:, :3], np.asarray(m.tri_verts, dtype=np.int64)


def _down(direction: Sequence[float]) -> np.ndarray:
    """Rotation that turns `direction` of the model to the bed (-Z); an identity when it already points there."""
    d = np.asarray(direction, dtype=np.float64)
    d = d / np.linalg.norm(d)
    z = -d
    ref = np.array([1.0, 0.0, 0.0]) if abs(z[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    x = ref - z * float(ref @ z)
    x /= np.linalg.norm(x)
    return np.vstack([x, np.cross(z, x), z])


UPRIGHT_DEG = 12.0           # a joint that clicks may lean this much when it is printed
WORSE_DEG = 45.0             # beyond this its lower walls hang in the air: it comes out worse and the person is told


def _askew(deg: float) -> float:
    """How bad it is to print a joint that clicks at this angle from the vertical, 0..1: best open to the top, then upside down on its petals, worst lying."""
    if deg <= UPRIGHT_DEG:
        return 0.0
    if deg <= WORSE_DEG:
        return 0.4 * (deg - UPRIGHT_DEG) / (WORSE_DEG - UPRIGHT_DEG)
    return DOWN if deg >= 180.0 - UPRIGHT_DEG else 1.0


DOWN, DOWN_WITH_SEPALS = 0.35, 0.8     # a joint that looks at the bed: petals alone stand on their tips; with sepals the thin rims come first and come out worse


def _leaning(axis: np.ndarray, few: bool) -> List[np.ndarray]:
    """Ways down for a part with a joint along `axis`: the joint straight up or down, for a single joint also leaning a little, which spares the rest of the branch supports."""
    out = [-axis, axis]
    if few:
        e = np.cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.8 else [0.0, 1.0, 0.0])
        e /= np.linalg.norm(e)
        f = np.cross(axis, e)
        for deg in (6.0, UPRIGHT_DEG - 0.5):
            for a in np.radians(np.arange(0.0, 360.0, 30.0)):
                out.append(-(math.cos(math.radians(deg)) * axis + math.sin(math.radians(deg)) * (math.cos(a) * e + math.sin(a) * f)))
    return out


def _sides(v: np.ndarray, t: np.ndarray, joints: Sequence[np.ndarray] = (), sepals: Sequence[bool] = ()) -> List[Dict[str, Any]]:
    """Sides on which the part may lie, best first: {down, overhang_mm2, contact_mm2, height_mm}. `joints`: directions out of the part along its joints that click.
    Such a joint has to be printed upright; a part that then has nothing flat to stand on gets a stand (`stand`)."""
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    cross = np.cross(b - a, c - a)
    twice = np.linalg.norm(cross, axis=1)
    ok = twice > 1e-9
    n, area, mid = cross[ok] / twice[ok, None], 0.5 * twice[ok], ((a + b + c) / 3.0)[ok]
    downs: List[np.ndarray] = [np.array(q, dtype=np.float64) for q in ((0, 0, -1), (0, 0, 1), (0, -1, 0), (0, 1, 0), (-1, 0, 0), (1, 0, 0))]
    key, inv = np.unique(np.round(n, 2), axis=0, return_inverse=True)
    share = np.bincount(np.ravel(inv), weights=area, minlength=len(key))
    for k in np.argsort(-share)[:6]:                                   # the largest flat faces: usually the cuts
        q = key[k] / max(float(np.linalg.norm(key[k])), 1e-9)
        if share[k] > 0.02 * float(area.sum()) and all(float(q @ d) < 0.999 for d in downs):
            downs.append(q)
    for q in joints:
        downs += _leaning(np.asarray(q, dtype=np.float64), len(joints) == 1)
    if len(joints) > 1:                                                  # between them all: several joints, each leaning a little, rather than one of them down
        middle = np.sum([np.asarray(q, dtype=np.float64) for q in joints], axis=0)
        if float(np.linalg.norm(middle)) > 0.5:
            downs.append(-middle / np.linalg.norm(middle))
    out = []
    centre = (np.einsum("ij,ij->i", a, np.cross(b, c))[:, None] * (a + b + c)).sum(0) / (4.0 * max(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()), 1e-9))
    whole = float(area.sum())
    for d in downs:
        along, low = mid @ d, float((v @ d).max())
        facing = n @ d
        contact = float(area[(facing > 0.995) & (along > low - 0.15)].sum())
        over = (facing > OVERHANG_COS) & (along <= low - 0.3)
        hanging = float((area * facing)[over].sum())
        props = float((area * facing * (0.1 + (low - along) / 50.0))[over].sum())      # supports 5 mm high cost little, 200 mm high a lot
        height = float(np.ptp(v @ d))
        steady = _steadiness(v @ _down(d).T, _down(d) @ centre, mid[over] @ _down(d).T)
        row = {"down": d, "overhang_mm2": hanging, "contact_mm2": contact, "height_mm": height, "steady": steady, "score": props - 0.5 * contact + 0.02 * height**2 + 0.5 * whole * max(0.0, STEADY - steady)}
        if len(joints):
            row["tilts"] = [math.degrees(math.acos(float(np.clip(-d @ q, -1.0, 1.0)))) for q in joints]
            row["stand"] = contact < FLAT_ENOUGH
            row["score"] = props - 0.5 * contact + 2.0 * whole * float(np.mean([DOWN_WITH_SEPALS if a_ >= 180.0 - UPRIGHT_DEG and k < len(sepals) and sepals[k] else _askew(a_) for k, a_ in enumerate(row["tilts"])])) + (0.0 if row["stand"] else 0.5 * whole * max(0.0, STEADY - steady))
        out.append(row)
    return sorted(out, key=lambda q: q["score"])


def _steadiness(p: np.ndarray, centre: np.ndarray, propped: np.ndarray = np.zeros((0, 3))) -> float:
    """How far inside its base the weight falls, as a share of its height above the bed; negative when the part would tip over.

    The base is everything lower than `HELD_MM` and the places that supports hold from below (`propped`): parts of living shapes
    seldom have a flat side, and they stand on their supports.
    """
    low = float(p[:, 2].min())
    base = _hull(np.concatenate([p[p[:, 2] < low + HELD_MM][:, :2], propped[:, :2]]))
    rise = max(float(centre[2]) - low, 1e-6)
    if len(base) < 3:
        return -1.0
    nxt = np.roll(base, -1, 0) - base
    length = np.maximum(np.linalg.norm(nxt, axis=1), 1e-9)
    inside = (nxt[:, 0] * (centre[1] - base[:, 1]) - nxt[:, 1] * (centre[0] - base[:, 0])) / length      # hull vertices run counter-clockwise
    return float(np.clip(inside.min() / rise, -1.0, 9.0))


def _turned(p: np.ndarray, deg: float) -> np.ndarray:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return p @ np.array([[c, s], [-s, c]])


def _hull(p: np.ndarray) -> np.ndarray:
    from scipy.spatial import ConvexHull, QhullError

    try:
        return p[ConvexHull(p).vertices]
    except (QhullError, ValueError):
        return p


def _turns(flat: np.ndarray, bed: Sequence[float]) -> List[float]:
    """Turns on the bed at which the part fits: straight ones and the tightest rectangle first, any degree as a last resort."""
    h = _hull(flat)
    edges = np.degrees(np.arctan2(*(np.roll(h, -1, 0) - h).T[::-1])) % 90.0
    size = lambda deg: np.ptp(_turned(h, deg), axis=0)      # noqa: E731
    best = min(edges, key=lambda e: float(np.prod(size(-e))), default=0.0)
    room = np.asarray(bed[:2]) + FIT_TOL
    ok = [d for d in dict.fromkeys(float(q) % 360.0 for q in (0.0, 90.0, 180.0, 270.0, -best, 90.0 - best, 180.0 - best, 270.0 - best)) if np.all(size(d) <= room)]
    return ok or [float(d) for d in range(180) if np.all(size(d) <= room)][:4]


def _shadow(man: mf.Manifold, rot: np.ndarray) -> mf.CrossSection:
    """Outline of the part seen from above after the turn, holes included."""
    return man.transform(np.column_stack([rot, np.zeros(3)]).tolist()).project()


def _mask(shadow: mf.CrossSection, grow: float, res: float) -> Tuple[np.ndarray, np.ndarray]:
    """Cells covered by the outline grown by `grow` (holes filled) and the corner of the mask in mm."""
    from PIL import Image, ImageDraw

    loops = [np.asarray(q, dtype=np.float64) for q in shadow.offset(grow, mf.JoinType.Round, 2.0, 24).to_polygons()]
    lo = np.floor(np.min([q.min(0) for q in loops], 0) / res) * res
    hi = np.max([q.max(0) for q in loops], 0)
    w, h = (np.ceil((hi - lo) / res).astype(int) + 1).tolist()
    img = Image.new("1", (w, h))
    draw = ImageDraw.Draw(img)
    for q in loops:
        if len(q) > 2:
            draw.polygon([tuple(p) for p in ((q - lo) / res - 0.5)], fill=1, outline=1)
    return np.asarray(img, dtype=np.float32), lo


class _Plate:
    def __init__(self, bed: Sequence[float], res: float, pad: int):
        self.bed, self.res, self.pad = bed, res, pad
        self.taken = np.zeros((int(math.ceil(bed[1] / res)) + 2 * pad, int(math.ceil(bed[0] / res)) + 2 * pad), dtype=np.float32)
        self.rows: List[Dict[str, Any]] = []

    def find(self, mask: np.ndarray, corner: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> Optional[Tuple[np.ndarray, Tuple[int, int]]]:
        """Shift that puts the part in the lowest, then leftmost free place; `lo`, `hi` is the box of the outline itself."""
        from scipy.signal import fftconvolve

        if mask.shape[0] > self.taken.shape[0] or mask.shape[1] > self.taken.shape[1] or float(mask.sum()) > self.taken.size - float(np.count_nonzero(self.taken)):      # more cells than are free
            return None
        hits = fftconvolve(self.taken, mask[::-1, ::-1], mode="valid")
        r, c = np.nonzero(hits < 0.5)
        if not len(r):
            return None
        shift = np.column_stack([(c - self.pad) * self.res - corner[0], (r - self.pad) * self.res - corner[1]])
        inside = np.all(shift + lo >= -1e-6, 1) & np.all(shift + hi <= np.asarray(self.bed[:2]) + 1e-6, 1)
        if not inside.any():
            return None
        k = np.flatnonzero(inside)
        k = k[np.lexsort((c[k], r[k]))[0]]
        return shift[k], (int(r[k]), int(c[k]))

    def put(self, mask: np.ndarray, at: Tuple[int, int]) -> None:
        self.taken[at[0]: at[0] + mask.shape[0], at[1]: at[1] + mask.shape[1]] += mask


def lay_out(parts: Sequence[mf.Manifold], bed_mm: Sequence[float], gap_mm: float = GAP_MM, joints: Optional[Dict[int, List[Tuple[int, np.ndarray]]]] = None) -> Dict[str, Any]:
    """Plates with the parts of a divided model; part ids are 1, 2, ... in the order given.

    `joints`: {part id: [(number of the seam, direction out of the part along the joint)]} of joints that click; these parts are turned with the joint to the top
    and stand on a stand of their own where they have nothing flat. The stand (`stand` in the row, `_stand`: the body on the bed) belongs to the plate, not to the part."""
    bed = [float(b) for b in bed_mm]
    res = max(1.0, max(bed[:2]) / 400.0)
    grow = 0.5 * gap_mm + 0.71 * res + 2 * OUTLINE_TOL
    pad = int(math.ceil(grow / res)) + 2
    ready: List[Dict[str, Any]] = []
    not_placed: List[int] = []
    for i, man in enumerate(parts, start=1):
        light = man.simplify(OUTLINE_TOL) if man.num_tri() > 4000 else man
        v, t = _mesh(light)
        own = [q[1] for q in (joints or {}).get(i, ())]
        sides = _sides(v, t, own, [bool(q[2]) if len(q) > 2 else False for q in (joints or {}).get(i, ())])
        flat_foot = any(not q["stand"] and max(q["tilts"]) <= UPRIGHT_DEG for q in sides if own)      # it stands on its own base with the joint to the top: nothing is gained by leaning it on a cup
        for side in sides:
            rot = _down(side["down"])
            if side.get("stand"):
                if flat_foot or side["height_mm"] + print_stands.LIFT > bed[2] + FIT_TOL or not _turns((v @ rot.T)[:, :2], bed):      # a stand only makes it larger; building one takes seconds
                    continue
                low = float((v @ rot[2]).min())
                posed = man.transform(np.column_stack([rot, [0.0, 0.0, print_stands.LIFT - low]]).tolist())
                petals = min(180.0 - a for a in side["tilts"]) <= UPRIGHT_DEG
                stand, about = print_stands.build(posed, petals)
                back = np.column_stack([rot.T, -rot.T @ [0.0, 0.0, print_stands.LIFT - low]])
                body = stand.transform(back.tolist())                      # the stand in the frame of the model: it turns and moves with its part from here on
                side = {**side, "body": body, "about": {**about, "on_petals": petals}, "height_mm": side["height_mm"] + print_stands.LIFT}
                if side["height_mm"] <= bed[2] + FIT_TOL:
                    whole = mf.Manifold.batch_boolean([light, body.simplify(OUTLINE_TOL)], mf.OpType.Add)
                    turns = _turns((_mesh(whole)[0] @ rot.T)[:, :2], bed)
                    if turns:
                        ready.append({"id": i, "man": mf.Manifold.batch_boolean([man, body], mf.OpType.Add), "light": whole, "side": side, "rot": rot, "turns": turns, "area": float(_shadow(whole, rot).area()), "seams": [q[0] for q in (joints or {}).get(i, ())]})
                        break
                continue
            turns = _turns((v @ rot.T)[:, :2], bed) if side["height_mm"] <= bed[2] + FIT_TOL else []
            if turns:
                ready.append({"id": i, "man": man, "light": light, "side": side, "rot": rot, "turns": turns, "area": float(_shadow(light, rot).area()), "seams": [q[0] for q in (joints or {}).get(i, ())]})
                break
        else:
            not_placed.append(i)
    plates: List[_Plate] = []
    for q in sorted(ready, key=lambda r: -r["area"]):
        tried = []
        for deg in q["turns"]:
            c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
            rot = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]) @ q["rot"]
            shadow = _shadow(q["light"], rot)
            b = np.asarray(shadow.bounds(), dtype=np.float64)
            tried.append((rot, _mask(shadow, grow, res), b[:2], b[2:]))
        done = False
        for plate in plates:
            spots = [(plate.find(m, corner, lo, hi), rot, m) for rot, (m, corner), lo, hi in tried]
            spots = [s_ for s_ in spots if s_[0] is not None]
            if spots:
                (shift, at), rot, m = min(spots, key=lambda s_: s_[0][1])
                plate.put(m, at)
                plate.rows.append({**q, "rot": rot, "shift": shift})
                done = True
                break
        if not done:                                                       # alone on a new plate: the fit was measured, no raster needed
            plate = _Plate(bed, res, pad)
            rot, (m, corner), lo, _hi = tried[0]
            spot = plate.find(m, corner, lo, _hi)
            shift = spot[0] if spot else -lo + 0.5 * (np.asarray(bed[:2]) - (_hi - lo))
            if spot:
                plate.put(m, spot[1])
            else:
                plate.taken[:] = 1.0                                       # it fills the bed: nobody else on this plate
            plate.rows.append({**q, "rot": rot, "shift": shift})
            plates.append(plate)
    out: List[Dict[str, Any]] = []
    for plate in plates:
        got = _describe(len(out) + 1, plate, gap_mm)
        if len(plate.rows) > 1 and not (got["check"]["overlap_mm2"] == 0.0 and got["check"]["inside"]):      # the exact outlines say no: these parts go one by one
            for q in plate.rows:
                alone = _Plate(bed, res, pad)
                alone.rows = [q]
                out.append(_describe(len(out) + 1, alone, gap_mm))
        else:
            out.append(got)
    return {"bed_mm": bed, "gap_mm": gap_mm, "plates_count": len(out), "plates": out, "not_placed": not_placed,
            "ok": not not_placed and all(p["check"]["overlap_mm2"] == 0.0 and p["check"]["inside"] for p in out)}


def _describe(number: int, plate: _Plate, gap_mm: float) -> Dict[str, Any]:
    """Centre the plate, measure it on the exact outlines and write it down."""
    bed = np.asarray(plate.bed[:2])
    shadows, zs = [], []
    for q in plate.rows:
        shadows.append(_shadow(q["man"], q["rot"]).translate(q["shift"].tolist()))
        up = _mesh(q["man"])[0] @ q["rot"][2]
        zs.append((float(up.min()), float(np.ptp(up))))
    boxes = np.array([s.bounds() for s in shadows], dtype=np.float64)
    mid = 0.5 * bed - 0.5 * (boxes[:, :2].min(0) + boxes[:, 2:].max(0))
    shadows = [s.translate(mid.tolist()) for s in shadows]
    boxes += np.tile(mid, 2)
    overlap, close = 0.0, False
    for a in range(len(shadows)):
        for b in range(a + 1, len(shadows)):
            if np.all(boxes[a, :2] < boxes[b, 2:] + gap_mm) and np.all(boxes[b, :2] < boxes[a, 2:] + gap_mm):
                overlap = max(overlap, float((shadows[a] ^ shadows[b]).area()))
                close = close or float((shadows[a].offset(gap_mm - 0.3, mf.JoinType.Round, 2.0, 24) ^ shadows[b]).area()) > 1e-6
    rows = []
    for q, (z, height), shadow in zip(plate.rows, zs, shadows):
        side = q["side"]
        matrix = np.column_stack([q["rot"], [q["shift"][0] + mid[0], q["shift"][1] + mid[1], -z]])
        b = shadow.bounds()
        rows.append({
            "part_id": q["id"], "matrix": [[round(float(x), 9) for x in r] for r in matrix], "down": [round(float(x), 4) for x in side["down"]],
            "size_mm": [round(b[2] - b[0], 1), round(b[3] - b[1], 1), round(height, 1)], "contact_cm2": round(side["contact_mm2"] / 100.0, 2), "overhang_cm2": round(side["overhang_mm2"] / 100.0, 2),
            "narrow_base": bool(side["steady"] < 0.12 or side["contact_mm2"] < 25.0) and not side.get("body"),
            "supports": bool(side["overhang_mm2"] > max(60.0, 0.05 * float(shadow.area()))),
            **({"joints_tilt_deg": {str(k): int(round(a)) for k, a in zip(q["seams"], side["tilts"])}} if side.get("tilts") else {}),
            **({"stand": side["about"], "_stand": side["body"].transform(matrix.tolist())} if side.get("body") else {}),
            "outline_mm": [[[round(float(x), 2) for x in p] for p in np.asarray(loop)] for loop in shadow.simplify(0.15).to_polygons() if len(loop) > 2],
        })
    inside = bool(np.all(boxes[:, :2] >= -0.01) and np.all(boxes[:, 2:] <= bed + 0.01) and max(h for _z, h in zs) <= plate.bed[2] + 0.01)
    return {"plate": number, "parts": sorted(rows, key=lambda r: r["part_id"]), "height_mm": max(r["size_mm"][2] for r in rows),
            "check": {"overlap_mm2": round(overlap, 3), "inside": inside, "gap_kept": not close}}

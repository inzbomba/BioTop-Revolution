"""How soft a joint is: the program measures its own work and compares it with the round calyx of 27 mm, the one whose shape and hold are known.

Two numbers, read from the finished surface of the seam, whatever made it: the share of it that is a sharp edge (the surface turns within a millimetre), and the
share that is a flat wall (no bend within three). Living forms have little of either. The same measure serves every section, so it says nothing about any one of them.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

import manifold3d as mf
import numpy as np

EDGE_AT, EDGE_RADIUS = 1.0, 1.1          # mm: looked at within this distance; a bend tighter than this radius is an edge
FLAT_AT, FLAT_RADIUS = 3.0, 60.0         # mm: looked at within this distance; a bend wider than this radius is flat
ROUND_27 = {"sharp": 0.011, "flat": 0.0, "rim": 0.132} # measured on the round calyx of 27 mm by `reference`
KEEPS = {"sepal_mm": (1.27, -0.12), "reach": (3.2, 1.0), "slot_mm": (1.3, -0.1), "kinks": (6.0, 0.5), "step": (0.20, 0.10)}      # of `details` on round calyxes of 14 to 31 mm, and how much worse still passes: below for the first and third, above for the others
SLACK = {"sharp": 0.012, "flat": 0.05, "rim": 0.02}   # how much worse than it still counts as equal: the spread of the measure between random samples


def of_points(p: np.ndarray, n: np.ndarray, count: int = 3000, seed: int = 4) -> Dict[str, float]:
    """{"sharp", "flat"}: shares of a surface given by points spread evenly over it, with normals."""
    from scipy.spatial import cKDTree

    tree, rng = cKDTree(p), np.random.default_rng(seed)
    ask = rng.choice(len(p), size=min(count, len(p)), replace=False)
    bends = []
    for at in (EDGE_AT, FLAT_AT):
        bend = np.zeros(len(ask))
        for k, near in enumerate(tree.query_ball_point(p[ask], at, workers=2)):
            near = np.asarray(near)
            if len(near) > 220:
                near = near[:: len(near) // 220 + 1]
            own = n[ask[k]]
            rest = p[near] - p[ask[k]]
            same = (n[near] @ own > -0.3) & (np.abs(rest @ own) < 0.75 * at)      # the other wall of a narrow pit is another surface
            m = n[near[same]].mean(0) if same.sum() > 4 else own
            bend[k] = 2.0 * math.acos(float(np.clip(np.linalg.norm(m), 0.0, 1.0)))      # about at / radius on an arc, the angle itself on an edge
        bends.append(bend)
    return {"sharp": float((bends[0] > EDGE_AT / EDGE_RADIUS).mean()), "flat": float((bends[1] < FLAT_AT / FLAT_RADIUS).mean())}


def surface(part: mf.Manifold, seam: Any, points: int = 45_000, crown: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    """Points and normals on the seam side of a finished part, in the frame of the seam: what lies under the skin of the branch, between the lowest and the highest place of the seam.
    `crown`: of the lower part, which stands bare when the pair is apart, the band where its petals meet the skin."""
    from biotopo.print3d.split_check import to_trimesh

    t = to_trimesh(part)
    c, area = t.triangles_center, t.area_faces
    inside = (_under(seam, c) > 0.6) & (c[:, 2] > seam.span[0]) & (c[:, 2] < seam.span[1])
    if crown:
        inside = (_under(seam, c) > -0.3) & (_above(seam, c) > 1.5) & (c[:, 2] > seam.span[0]) & (c[:, 2] < seam.span[1])
    f = np.flatnonzero(inside)
    if not len(f):
        return np.zeros((0, 3)), np.zeros((0, 3))
    rng = np.random.default_rng(2)
    f = rng.choice(f, size=points, p=area[f] / area[f].sum())
    r = rng.random((points, 2))
    r[r.sum(1) > 1.0] = 1.0 - r[r.sum(1) > 1.0]
    tri = t.triangles[f]
    p = tri[:, 0] + r[:, :1] * (tri[:, 1] - tri[:, 0]) + r[:, 1:] * (tri[:, 2] - tri[:, 0])
    return p, t.face_normals[f]


def _under(seam: Any, c: np.ndarray) -> np.ndarray:
    return seam.at("under", c[:, 0], c[:, 1]) if hasattr(seam, "at") else seam.sec.depth(c[:, 0], c[:, 1])


def _above(seam: Any, c: np.ndarray) -> np.ndarray:
    """Height above the edge of the sepals, which cover the skin below it."""
    return seam._edge(c[:, 0], c[:, 1], c[:, 2])


def measure(up: mf.Manifold, low: mf.Manifold, seam: Any) -> Dict[str, float]:
    """{"sharp", "flat"}: the worse of the two parts, under the skin; "rim": sharp edges of the bare crown of the lower one, its skin included."""
    got = [of_points(*surface(m, seam)) for m in (up, low)]
    return {**{k: round(max(g[k] for g in got), 3) for k in ("sharp", "flat")}, "rim": round(of_points(*surface(low, seam, crown=True))["sharp"], 3)}


def details(up: mf.Manifold, low: mf.Manifold, seam: Any, count: int = 1500) -> Dict[str, float]:
    """What would break, catch or not print: `sepal_mm` the thinnest free sepal, `reach` how far it stands free against its thickness, `slot_mm` the narrowest pit,
    `kinks` how ragged the sharp edges are (turns of over 40 degrees on every centimetre of them)."""
    from scipy.spatial import cKDTree

    from biotopo.print3d.split_check import to_trimesh

    rng, out = np.random.default_rng(6), {}
    t = to_trimesh(up)
    c, n = t.triangles_center, t.face_normals
    out_side = np.flatnonzero((_under(seam, c) < -0.45) & (np.abs(n[:, 2]) < 0.7) & (_above(seam, c) > 1.2) & (c[:, 2] < seam.span[1]))
    f = rng.choice(out_side, size=count, p=t.area_faces[out_side] / t.area_faces[out_side].sum())
    wall = np.array([_ray(up, c[k], -n[k], 3.0) for k in f])
    free = np.isfinite(wall)
    if free.sum() > 20 and (~free).sum() > 20:
        thin = float(np.percentile(wall[free], 3))
        far = cKDTree(c[f][~free]).query(c[f][free])[0]
        out.update(sepal_mm=round(thin, 2), reach=round(float(np.percentile(far, 97)) / max(float(np.median(wall[free])), 0.1), 1))
    slots, kinks, sharp = [], 0, 0.0
    for m in (up, low):
        t = to_trimesh(m)
        c, n = t.triangles_center, t.face_normals
        inside = (_under(seam, c) > 0.3) & (c[:, 2] > seam.span[0]) & (c[:, 2] < seam.span[1])
        steep = np.flatnonzero(inside & (np.abs(n[:, 2]) < 0.35))
        f = rng.choice(steep, size=count, p=t.area_faces[steep] / t.area_faces[steep].sum())
        gap = np.array([_ray(m, c[k], n[k], 12.0, air=True) for k in f])
        slots.append(float(np.percentile(np.where(np.isfinite(gap), gap, 12.0), 1)))
        k, mm = _ragged(t, seam)
        kinks, sharp = kinks + k, sharp + mm
    out.update(slot_mm=round(min(slots), 1), kinks=round(10.0 * kinks / max(sharp, 10.0), 2))
    return out


def ledge(before: mf.Manifold, after: mf.Manifold, seam: Any, count: int = 2500) -> float:
    """How steeply the skin steps in beyond the joint, where what was added fades into the branch: the slope of the skin there against that of the branch itself (0 = none, 1 = a shelf)."""
    from biotopo.print3d.split_check import to_trimesh

    def steep(m: mf.Manifold) -> np.ndarray:
        t = to_trimesh(m)
        c, n = t.triangles_center, t.face_normals
        out = []
        for lo, hi, way in ((seam.span[1], seam.reach[1] + 4.0, 1.0), (seam.reach[0] - 4.0, seam.span[0], -1.0)):
            f = np.flatnonzero((c[:, 2] > lo) & (c[:, 2] < hi) & (_under(seam, c) > -9.0) & (_under(seam, c) < 3.0))
            if not len(f):
                out.append(0.0)
                continue
            k = np.random.default_rng(8).choice(f, size=count, p=t.area_faces[f] / t.area_faces[f].sum())
            out.append(float(np.percentile(np.clip(n[k, 2] * way, 0.0, 1.0), 99)))
        return np.array(out)

    return round(float(np.max(steep(after) - steep(before))), 2)


def _ray(m: mf.Manifold, p: np.ndarray, way: np.ndarray, far: float, air: bool = False) -> float:
    hit = m.ray_cast((p + 0.01 * way).tolist(), (p + far * way).tolist())
    return float(np.linalg.norm(np.asarray(hit[0].position) - p)) if hit else math.inf


def _ragged(t: Any, seam: Any) -> Tuple[int, float]:
    """(kinks, length in mm) of the sharp edges between the lowest and the highest place of the seam."""
    edge = t.face_adjacency_edges[t.face_adjacency_angles > math.radians(35.0)]
    mid = t.vertices[edge].mean(1)
    edge = edge[(mid[:, 2] > seam.span[0]) & (mid[:, 2] < seam.span[1]) & (_under(seam, mid) > -3.0)]
    if not len(edge):
        return 0, 0.0
    length = np.linalg.norm(t.vertices[edge[:, 0]] - t.vertices[edge[:, 1]], axis=1)
    ends, where = np.unique(edge, return_inverse=True)
    where = where.reshape(edge.shape)
    meets: Dict[int, list] = {}
    for k, (a, b) in enumerate(where):
        meets.setdefault(int(a), []).append((k, int(b)))
        meets.setdefault(int(b), []).append((k, int(a)))
    kinks = 0
    for a, two in meets.items():
        if len(two) != 2 or min(length[two[0][0]], length[two[1][0]]) < 0.04:
            continue
        u, v = (t.vertices[ends[q]] - t.vertices[ends[a]] for _k, q in two)
        kinks += float(u @ v) / max(float(np.linalg.norm(u) * np.linalg.norm(v)), 1e-9) > -math.cos(math.radians(40.0))
    return int(kinks), float(length.sum())


def shortfall(got: Dict[str, float]) -> Dict[str, float]:
    """What is worse than in the round calyx and by how much, 1 = by the whole allowance; empty when nothing is."""
    out = {k: (got[k] - ROUND_27[k] - SLACK[k]) / SLACK[k] for k in ROUND_27 if k in got}
    out.update({k: (got[k] - ref - more) / more for k, (ref, more) in KEEPS.items() if k in got})
    return {k: round(v, 2) for k, v in out.items() if v > 0.0}


def soft_enough(got: Dict[str, float]) -> bool:
    return not shortfall(got)


def reference() -> Dict[str, float]:
    """The round calyx of 27 mm measured in the same way; `ROUND_27` holds the result, a test keeps them together."""
    from biotopo.print3d import grown_seams as gs
    from biotopo.print3d import wedge_calyx as wc

    m = mf.Manifold.cylinder(130, 13.5, 13.5, 160).translate([0, 0, -65])
    seam, added = wc.build(m, gs.section_at(m))
    pair = gs.cut(m + added, seam, wc.SEAT)
    return {**measure(*pair, seam), **details(*pair, seam), "step": ledge(m, m + added, seam)}


WORDS = {"sharp": ("ostre krawędzie", "sharp edges"), "flat": ("płaskie ściany", "flat walls"), "rim": ("ostry brzeg przy skórze", "a sharp rim at the skin"), "sepal_mm": ("za cienkie działki", "sepals too thin"),
         "reach": ("działki stoją zbyt wolno", "sepals stand too free"), "slot_mm": ("za wąska szczelina", "a slot too narrow"), "kinks": ("postrzępione krawędzie", "ragged edges"), "step": ("próg na skórze obok łączenia", "a ledge on the skin beside the joint")}


def say(short: Dict[str, float]) -> Dict[str, str]:
    """What fell short, in words."""
    return {"pl": ", ".join(WORDS[k][0] for k in short), "en": ", ".join(WORDS[k][1] for k in short)}

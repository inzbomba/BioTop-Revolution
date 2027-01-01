"""Does a body look like ordinary CAD? Facts about its surface and sections, said as a hint with a named uncertainty.

The program sees geometry, not intentions: a plain box may be exactly what the user asked for. So this never changes a
verdict and never asks for decoration.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np

from biotopo.notices import notice

FLAT_PCT, STEADY_CV, IDLE_PCT = 45.0, 0.04, 45.0


def form_facts(mesh: Any, spec: Optional[Any] = None) -> Dict[str, Any]:
    """flat_pct: flat faces outside supports and used faces, share of the surface; straight_edges: length of straight sharp edges
    / size; steady_sections: the section hardly changes along the body."""
    area = np.asarray(mesh.area_faces, float)
    total = float(area.sum())
    size = float(np.ptp(np.asarray(mesh.bounds, float), axis=0).max())
    out: Dict[str, Any] = {"flat_pct": None, "straight_edges": None, "steady_sections": None}
    if total <= 0.0 or size <= 0.0 or len(area) < 4:
        return out
    n, c = np.asarray(mesh.face_normals, float), np.asarray(mesh.triangles_center, float)
    away = (c * n).sum(1)
    key = np.concatenate([np.round(n / 0.02), np.round(away / (0.002 * size))[:, None]], 1).astype(np.int64)
    _u, inv = np.unique(key, axis=0, return_inverse=True)
    patch = np.bincount(inv.reshape(-1), area)
    flat = patch[inv.reshape(-1)] > 0.004 * total                                       # a plane large enough to be seen
    flat &= ~_used(c, n, spec, size)
    out["flat_pct"] = round(100.0 * float(area[flat].sum()) / total, 1)
    try:
        ang, pairs = np.asarray(mesh.face_adjacency_angles, float), np.asarray(mesh.face_adjacency_edges)
        sharp = ang > math.radians(40.0)
        v = np.asarray(mesh.vertices, float)
        if spec is not None:                                                            # where a plate ends at the wall its face has to have an edge
            from biotopo.engine.wall_plates import on_the_wall

            sharp &= ~on_the_wall(spec, 0.5 * (v[pairs[:, 0]] + v[pairs[:, 1]]), 0.002 * size)
        e = v[pairs[sharp, 1]] - v[pairs[sharp, 0]]
        length = np.linalg.norm(e, axis=1)
        way = e / np.maximum(length, 1e-12)[:, None]
        way *= np.where((np.abs(way).argmax(1)[:, None] == np.arange(3)) & (way < 0), -1.0, 1.0).prod(1)[:, None]
        _q, group = np.unique(np.round(way / 0.03).astype(np.int64), axis=0, return_inverse=True)
        by_way = np.bincount(group.reshape(-1), length) if len(length) else np.zeros(1)
        out["straight_edges"] = round(float(by_way[by_way > 0.25 * size].sum()) / size, 1)
    except (ValueError, IndexError):
        pass
    out["steady_sections"] = _steady(mesh, size)
    return out


def _used(c: np.ndarray, n: np.ndarray, spec: Optional[Any], size: float) -> np.ndarray:
    """Faces that may be flat for a reason: on a support or under a load."""
    ok = np.zeros(len(c), bool)
    if spec is None:
        return ok
    from biotopo.engine.wall_plates import on_the_wall

    ok |= on_the_wall(spec, c, 0.002 * size)                                          # the face that lies on the wall has to be flat
    for z in getattr(spec, "zones", ()):
        if z.role not in ("anchor", "ground_contact", "load"):
            continue
        half = np.array([z.radius, z.hole_radius if z.shape == "box" and z.hole_radius > 0 else z.radius, 0.5 * z.height]) if z.shape == "box" else np.full(3, max(z.radius, 0.5 * z.height if z.shape == "cylinder" else 0.0))
        ok |= (np.abs(c - np.asarray(z.center, float)) <= half + 0.015 * size).all(1)
    for st in getattr(spec, "strokes", ()):                                            # the top on which books lie or people walk
        if st.kind == "plate" and float(st.surface_pressure_kpa or 0.0) > 0.0 and len(st.points) > 1:
            p, wide = np.asarray(st.points, float), 0.5 * max(float(st.width_start or 0.0), float(st.width_end or 0.0), 2.0 * float(st.radius_start) * float(st.flatten_y))
            ok |= (n[:, 2] > 0.95) & (c[:, 2] >= p[:, 2].min() - 1e-6) & (c[:, 2] <= p[:, 2].max() + wide) & (c[:, :2] >= p[:, :2].min(0) - wide).all(1) & (c[:, :2] <= p[:, :2].max(0) + wide).all(1)
    for s in getattr(spec.loads, "surface_loads", ()) or ():
        up = n[:, 2] > 0.95
        for k, r in enumerate((s.x_mm, s.y_mm, s.z_mm)):
            if r is not None:
                up &= (c[:, k] >= r[0] - 1e-6) & (c[:, k] <= r[1] + 1e-6)
        ok |= up
    return ok


def _steady(mesh: Any, size: float) -> Optional[bool]:
    ext = np.ptp(np.asarray(mesh.bounds, float), axis=0)
    ax = int(np.argmax(ext))
    if ext[ax] < 2.5 * np.sort(ext)[1]:
        return None                                                                      # not a long thing: sections say nothing
    normal = np.eye(3)[ax]
    areas = []
    for t in np.linspace(0.12, 0.88, 14):
        at = np.asarray(mesh.bounds[0], float) + t * ext
        try:
            cut = mesh.section(plane_origin=at, plane_normal=normal)
            if cut is None:
                continue
            flat, _m = cut.to_2D()
            areas.append(float(flat.area))
        except Exception:                                                               # an open or degenerate section
            continue
    if len(areas) < 8 or min(areas) <= 0.0:
        return None
    return bool(np.std(areas) / np.mean(areas) < STEADY_CV)


def form_notice(facts: Dict[str, Any], idle_pct: Optional[float]) -> Optional[Dict[str, str]]:
    """A hint when several signs of habit meet; one sign alone is not enough."""
    signs_pl: List[str] = []
    signs_en: List[str] = []
    if (facts.get("flat_pct") or 0.0) > FLAT_PCT:
        p = f"{facts['flat_pct']:.0f}"
        signs_pl.append(f"płaskie ściany zajmują {p}% powierzchni (bez podpór i powierzchni użytkowych)")
        signs_en.append(f"flat faces cover {p}% of the surface (supports and used faces not counted)")
    if (facts.get("straight_edges") or 0.0) > 4.0:
        signs_pl.append("dominują długie proste krawędzie")
        signs_en.append("long straight edges dominate")
    if facts.get("steady_sections"):
        signs_pl.append("przekrój nie zmienia się wzdłuż bryły")
        signs_en.append("the section does not change along the body")
    if idle_pct is not None and idle_pct > IDLE_PCT:
        signs_pl.append(f"{idle_pct:.0f}% materiału prawie nie pracuje")
        signs_en.append(f"{idle_pct:.0f}% of the material does almost no work")
    if len(signs_pl) < 2:
        return None
    return notice(
        "form_from_habit",
        f"Ta forma wygląda na zwykły CAD, a nie na ślad sił: {'; '.join(signs_pl)}. Jeśli prosta rzecz jest zamierzona, zostaw ją i podaj powód. Jeśli nie, wyprowadź ją z dróg sił i zbuduj generatorem. "
        "To wskazówka z geometrii, niepewna: program nie zna zamiaru.",
        f"This form looks like ordinary CAD rather than a trace of the forces: {'; '.join(signs_en)}. If a plain thing is intended, keep it and give the reason. If not, derive it from the paths of the forces and build it with the generator. "
        "This is a hint from geometry, uncertain: the program does not know the intention.", level="info")


def idle_share(stress: np.ndarray, weight: np.ndarray, strong: float) -> float:
    """Share of the material [%] whose largest stress over all cases stays below a tenth of the strong part's."""
    w = float(weight.sum())
    return round(100.0 * float(weight[stress < 0.10 * strong].sum()) / max(w, 1e-12), 1)



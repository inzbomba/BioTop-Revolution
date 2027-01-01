"""Geometry audit of a finished body against its spec. Independent of the solver: it only reads the mesh,
the spec strokes/zones and (optionally) the skeleton written by the pipeline.

`audit_plate_continuity_holes(mesh, spec, voxel_mm)`: unintended holes in plate-like strokes (`plate`, `shell`,
        `wall`). Strokes are grouped into surfaces, the built material of each surface is projected along its dominant
        axis and empty regions enclosed by that material (also gaps between strips that no stroke covers) are holes,
        as are designed-but-unbuilt bites at the outline. Holes that coincide with intended voids (keep_out / opening /
        room_cavity zones, `cutout` strokes, openings of shell/wall, fenestration windows) are listed separately.
        Why: a 3.6 m2 gap in a shell gave `bryly 1`, validation OK and a HIGHER safety factor (dom-wzgorze-v3).

`audit_merged_stroke_pairs(mesh, spec, skeleton=None)`: which strokes merged into one body and through how
        large a section. Every built voxel belongs to its nearest stroke; the faces between voxels of two strokes are
        their junction, measured with an orientation correction (one pass over the grid, scales to hundreds of
        strokes). Kind: `przenikanie` (designed volumes overlap), `styk` (they touch within one voxel),
        `zlanie` (designed apart, joined only by blending/smoothing of the built body). Ready for `open.json` /
        `skeleton.json` (`skeleton_patch()`).

Units: model mm; areas also in m2 of the real object via `spec.loads.model_scale`.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

PLATE_KINDS = ("plate", "shell", "wall")
VOID_ZONE_ROLES = ("keep_out", "opening", "room_cavity")
DEFAULT_MAX_VOXELS = 12_000_000


# ------------------------------------------------------------------------------------------- helpers
def _load_mesh(mesh):
    import trimesh

    if mesh is not None and not hasattr(mesh, "vertices"):
        mesh = trimesh.load(str(mesh), force="mesh")
    if mesh is None or len(getattr(mesh, "faces", ())) == 0:
        raise ValueError("geometry_audit: pusta siatka")
    return mesh


def _scale(spec) -> float:
    try:
        return float(getattr(spec.loads, "model_scale", 1.0) or 1.0)
    except AttributeError:
        return 1.0


def _auto_voxel(bounds: np.ndarray, max_voxels: int) -> float:
    ext = np.maximum(bounds[1] - bounds[0], 1e-6)
    h = float(ext.max()) / 300.0
    while np.prod(np.ceil(ext / h) + 4) > max_voxels:
        h *= 1.15
    return h


def _grid(bounds: np.ndarray, h: float, pad: int = 2):
    lo = np.floor(bounds[0] / h) * h - pad * h
    hi = np.ceil(bounds[1] / h) * h + pad * h
    shape = tuple(int(round(v)) for v in (hi - lo) / h)
    return lo, shape


def _axes(lo, shape, h):
    return [lo[i] + (np.arange(shape[i]) + 0.5) * h for i in range(3)]


def _voxelize_mesh(mesh, lo, shape, h, out: Optional[Dict[str, Any]] = None) -> np.ndarray:
    """Solid voxels (centre inside) by ray parity along z (same method as final_check)."""
    from biotopo.engine.final_check import _voxelize

    solid, odd = _voxelize(mesh, h, lo, shape)
    if out is not None:
        out["odd_columns"] = int(odd)
        if odd:
            out["warnings"].append(f"Siatka nieszczelna: {odd} kolumn wokseli z nieparzystą liczbą przecięć pominięto "
                                   "— część „dziur” może być artefaktem siatki (napraw STL i powtórz).")
    return solid


def _audit_bounds(mesh, strokes, pad: float) -> np.ndarray:
    """Mesh bounds united with the AABB of the audited strokes (a missing edge of the body lies outside the mesh)."""
    b = np.asarray(mesh.bounds, float).copy()
    for st in strokes:
        try:
            sb = _stroke_aabb(st, 0.0)
        except Exception:  # pragma: no cover
            continue
        b[0] = np.minimum(b[0], sb[0]); b[1] = np.maximum(b[1], sb[1])
    ext = b[1] - b[0]
    mb = np.asarray(mesh.bounds, float)
    # guard against runaway conservative AABBs: at most 50 % beyond the mesh on each side
    b[0] = np.maximum(b[0], mb[0] - 0.5 * (mb[1] - mb[0]) - pad)
    b[1] = np.minimum(b[1], mb[1] + 0.5 * (mb[1] - mb[0]) + pad)
    del ext
    return b


def _stroke_sdf(X, Y, Z, st) -> np.ndarray:
    from biotopo.engine.topo_solver import _stroke_sdf_single

    return np.asarray(_stroke_sdf_single(X, Y, Z, st, margin_mm=0.0), dtype=np.float32)


def _stroke_aabb(st, pad: float) -> np.ndarray:
    from biotopo.engine.topo_solver import _stroke_aabb_bounds, _stroke_samples

    try:
        b = _stroke_aabb_bounds(st, _stroke_samples(st))
    except Exception:  # pragma: no cover - unusual stroke: fall back to points + radius
        P = np.asarray(st.points, float)
        r = max(float(st.radius_start), float(st.radius_end)) * max(1.0, float(st.flatten_y), float(st.flatten_z))
        b = (P[:, 0].min() - r, P[:, 0].max() + r, P[:, 1].min() - r, P[:, 1].max() + r, P[:, 2].min() - r, P[:, 2].max() + r)
    return np.array([[b[0] - pad, b[2] - pad, b[4] - pad], [b[1] + pad, b[3] + pad, b[5] + pad]], float)


def _sub(lo, shape, h, box) -> Optional[Tuple[slice, slice, slice]]:
    i0 = np.floor((box[0] - lo) / h).astype(int)
    i1 = np.ceil((box[1] - lo) / h).astype(int)
    i0 = np.clip(i0, 0, shape)
    i1 = np.clip(i1, 0, shape)
    if np.any(i1 <= i0):
        return None
    return tuple(slice(int(a), int(b)) for a, b in zip(i0, i1))


def _intended_void_sdf(spec, X, Y, Z) -> np.ndarray:
    """Union of intended voids (<= 0 inside): void zones, cutout strokes, openings of shell/wall strokes."""
    from biotopo.engine.topo_solver import zone_sdf

    d = np.full(X.shape, np.inf, dtype=np.float32)
    for z in getattr(spec, "zones", ()):
        if z.role in VOID_ZONE_ROLES:
            d = np.minimum(d, np.asarray(zone_sdf(X, Y, Z, z, use_hole=False), np.float32))
    for st in getattr(spec, "strokes", ()):
        if st.kind == "cutout":
            d = np.minimum(d, _stroke_sdf(X, Y, Z, st))
    return d


def _declared_opening_hit(st, P3: np.ndarray) -> np.ndarray:
    """True for points (N, 3) inside a declared opening of a wall/shell stroke (polygons or a raster mask)."""
    from biotopo.engine.shell_formfinding import points_in_polygon

    hit = np.zeros(len(P3), bool)
    if st.kind == "shell":
        sd = getattr(st, "shell_data", None) or {}
        for o in sd.get("openings", []) or []:
            pts = o.get("polygon_mm") if isinstance(o, dict) else None
            if pts and len(pts) >= 3:
                hit |= points_in_polygon(P3[:, 0], P3[:, 1], [tuple(map(float, q[:2])) for q in pts])
        return hit
    if st.kind != "wall":
        return hit
    wd = getattr(st, "wall_data", None) or {}
    org = np.asarray(wd.get("origin_mm", (0, 0, 0)), float)
    u = np.asarray(wd.get("u", (1, 0, 0)), float); u = u / max(np.linalg.norm(u), 1e-12)
    v = np.asarray(wd.get("v", (0, 0, 1)), float); v = v - (v @ u) * u; v = v / max(np.linalg.norm(v), 1e-12)
    pu, pv = (P3 - org) @ u, (P3 - org) @ v
    for o in wd.get("openings_uv_mm", []) or []:
        Pq = np.asarray(o, float)
        if Pq.ndim == 2 and len(Pq) >= 3:
            hit |= points_in_polygon(pu, pv, [tuple(q[:2]) for q in Pq])
    if wd.get("mask") is not None:
        m = np.asarray(wd["mask"], bool)
        cell = float(wd.get("cell_mm", 2.0))
        u0, v0 = (float(c) for c in wd.get("uv_min_mm", (0.0, 0.0)))
        iu = np.floor((pu - u0) / cell).astype(int)
        iv = np.floor((pv - v0) / cell).astype(int)
        ok = (iu >= 0) & (iu < m.shape[0]) & (iv >= 0) & (iv < m.shape[1])
        hit[ok] |= ~m[iu[ok], iv[ok]]
    return hit


# -------------------------------------------------------------------------------------------
def _design_thickness(st, h: float) -> float:
    """Nominal thickness of a plate-like stroke from its parameters (not from the curved designed volume)."""
    if st.kind == "wall":
        t = (getattr(st, "wall_data", None) or {}).get("thickness_mm")
    elif st.kind == "shell":
        t = (getattr(st, "shell_data", None) or {}).get("thickness_mm")
    elif getattr(st, "thickness_start", None) is not None or getattr(st, "thickness_end", None) is not None:
        t = min(float(v) for v in (st.thickness_start, st.thickness_end) if v is not None)
    else:
        t = 2.0 * min(float(st.radius_start), float(st.radius_end)) * float(getattr(st, "flatten_z", 1.0) or 1.0)
    try:
        return max(float(t), h)
    except (TypeError, ValueError):
        return 2.0 * h


def _plate_surfaces(plates, lo, shape, h, xs, ys, zs, cos_adj: float):
    """Per plate stroke: designed sub-volume + normal; strokes grouped into surfaces (AABB-adjacent and similarly
    oriented), so a floor slab under a dome or two walls meeting at a corner are separate surfaces."""
    from biotopo.engine.bionic_advanced import plate_local_frame

    info = []
    for st in plates:
        box = _stroke_aabb(st, 2 * h)
        sl = _sub(lo, shape, h, box)
        if sl is None:
            continue
        X, Y, Z = np.meshgrid(xs[sl[0]], ys[sl[1]], zs[sl[2]], indexing="ij")
        d = _stroke_sdf(X, Y, Z, st)
        des = d <= 0.0
        if int(des.sum()) < 8:
            info.append(dict(st=st, sl=sl, d=d, n=None, box=box))
            continue
        P = np.column_stack([X[des], Y[des], Z[des]])
        fr = plate_local_frame(P)
        info.append(dict(st=st, sl=sl, d=d, n=fr["n"], box=box, frame=fr, thick=_design_thickness(st, h)))
    ok = [k for k, it in enumerate(info) if it["n"] is not None]
    parent = {k: k for k in ok}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for ii, a in enumerate(ok):
        for b in ok[ii + 1:]:
            A, B = info[a], info[b]
            if not (np.all(A["box"][0] <= B["box"][1]) and np.all(A["box"][1] >= B["box"][0])
                    and abs(float(A["n"] @ B["n"])) >= cos_adj):
                continue
            # designed volumes must actually meet (within 2 voxels), not just share a bounding box
            ia = [slice(max(A["sl"][k].start, B["sl"][k].start), min(A["sl"][k].stop, B["sl"][k].stop)) for k in range(3)]
            if any(x.stop <= x.start for x in ia):
                continue
            va = A["d"][tuple(slice(x.start - A["sl"][k].start, x.stop - A["sl"][k].start) for k, x in enumerate(ia))]
            vb = B["d"][tuple(slice(x.start - B["sl"][k].start, x.stop - B["sl"][k].start) for k, x in enumerate(ia))]
            if float(np.min(np.maximum(va, vb))) <= 2.0 * h:
                parent[find(a)] = find(b)
    groups: Dict[int, List[int]] = {}
    for k in ok:
        groups.setdefault(find(k), []).append(k)
    return info, list(groups.values())


def _beyond_polyline_end(st, c: np.ndarray) -> bool:
    """True when point c projects past the first or the last point of the stroke polyline (rounded strip cap)."""
    P = np.asarray(st.points, float)
    if len(P) < 2:
        return False
    for a, b in ((P[0], P[1]), (P[-1], P[-2])):
        d = b - a
        L2 = float(d @ d)
        if L2 > 1e-12 and float((c - a) @ d) / L2 < 0.0:
            # and the end is the nearest part of the polyline
            dist_end = float(np.linalg.norm(c - a))
            rest = min(float(np.linalg.norm(c - q)) for q in P[1:-1]) if len(P) > 2 else math.inf
            if dist_end <= rest:
                return True
    return False


def _rim_is_one_sheet(cells, foot, hmap, h, tol_mm) -> bool:
    """The material around a void lies on one sheet: a plane fitted to the rim (plan position + height) leaves an
    rms residual small against the void size. A helix of stair treads around a well fails this, a gap in a dome
    or a slab passes."""
    from scipy import ndimage

    rim = ndimage.binary_dilation(cells, structure=np.ones((3, 3)), iterations=2) & foot & (hmap >= 0)
    ri, rj = np.nonzero(rim)
    if len(ri) < 6:
        return True
    A = np.column_stack([ri * h, rj * h, np.ones(len(ri))])
    zz = hmap[ri, rj] * h
    coef, *_ = np.linalg.lstsq(A, zz, rcond=None)
    rms = float(np.sqrt(np.mean((A @ coef - zz) ** 2)))
    size = math.sqrt(float(cells.sum())) * h
    return rms <= tol_mm + 0.35 * size


def audit_plate_continuity_holes(
    mesh,
    spec,
    voxel_mm: Optional[float] = None,
    min_area_mm2: Optional[float] = None,
    max_voxels: int = DEFAULT_MAX_VOXELS,
    include_edge_gaps: bool = True,
    edge_depth_cells: float = 3.0,
    band_mm: Optional[float] = None,
    surface_angle_deg: float = 40.0,
    max_gap_width_m: float = 1.0,
) -> Dict[str, Any]:
    """Unintended holes in plate-like strokes (`plate`, `shell`, `wall`). Returns {"holes": [...], "warnings": [...]}.

    Plate strokes are grouped into surfaces (overlapping bounding boxes and normals within `surface_angle_deg`);
    each surface is projected along its dominant axis. Material of the surface = built voxels within `band_mm` of
    its strokes. Holes:
      * enclosed — empty plan regions surrounded by the surface material (also gaps BETWEEN strips that no stroke
        covers, e.g. diverging strips of a form-found shell),
      * slits — narrow gaps (< `max_gap_width_m` of the real object) open to the outline or to an opening: found
        by a morphological closing of the material footprint (e.g. missing strips between the oculus and the edge),
      * edge gaps — designed (stroke SDF <= 0) but not built, open to the outline, reaching `edge_depth_cells` in.
    A candidate cell is dropped when other built material (a trunk, a beam) fills it at the surface height.
    Intended voids (keep_out / opening / room_cavity zones, `cutout` strokes, shell/wall openings, fenestration
    windows) are listed in `intended_openings`. Areas are corrected for the tilt of the surface.
    hole: {stroke, surface, area_mm2, area_m2, center_mm, extent_mm, enclosed, cells}.
    """
    from scipy import ndimage

    mesh = _load_mesh(mesh)
    plates = [st for st in getattr(spec, "strokes", ()) if st.kind in PLATE_KINDS and (len(st.points) >= 1 or st.kind != "plate")]      # a shell and a wall carry their own data, `points` stay empty
    out: Dict[str, Any] = {"schema": "biotopo.audit.plate_continuity.v2", "holes": [], "intended_openings": [],
                           "warnings": [], "plates_checked": 0, "surfaces": [], "model_scale": _scale(spec)}
    if not plates:
        out["warnings"].append("Brak krzywych plate/shell/wall — nie ma czego sprawdzać.")
        return out
    if voxel_mm is not None and not (math.isfinite(float(voxel_mm)) and float(voxel_mm) > 0):
        raise ValueError("voxel_mm musi być > 0")
    bounds = _audit_bounds(mesh, plates, 0.0)
    h = float(voxel_mm) if voxel_mm else _auto_voxel(bounds, max_voxels)
    lo, shape = _grid(bounds, h)
    if int(np.prod(shape)) > 3 * max_voxels:
        raise ValueError(f"Siatka {shape} przekracza budżet — zwiększ voxel_mm (teraz {h:.3f} mm)")
    solid = _voxelize_mesh(mesh, lo, shape, h, out)
    xs, ys, zs = _axes(lo, shape, h)
    out.update(voxel_mm=round(h, 4), grid=list(shape))
    k_m2 = (_scale(spec) / 1000.0) ** 2
    # default: 4 cells, raised to 0.01 m2 of the real object for scale models (but never above 25 cells)
    a_min = float(min_area_mm2) if min_area_mm2 is not None else max(4.0 * h * h, min(0.01 / k_m2, 25.0 * h * h))
    band = float(band_mm) if band_mm is not None else 2.0 * h
    fen = float(getattr(getattr(spec, "bionic", None), "bionic_fenestration", 0.0) or 0.0)
    rejected: List[Tuple[str, str, int, str]] = []
    base_cut = bool(getattr(getattr(spec, "bionic", None), "flat_base_cut", False))
    z_base = float(np.asarray(mesh.bounds, float)[0, 2])
    info, groups = _plate_surfaces(plates, lo, shape, h, xs, ys, zs, math.cos(math.radians(surface_angle_deg)))
    for it in info:
        if it["n"] is None:
            out["warnings"].append(f"{it['st'].name}: zaprojektowana objętość mniejsza niż 8 wokseli przy {h:.2f} mm — pominięto.")
    out["plates_checked"] = sum(len(g) for g in groups)
    for gi, grp in enumerate(groups):
        members = [info[k] for k in grp]
        lo_i = np.min([[m["sl"][a].start for a in range(3)] for m in members], axis=0)
        hi_i = np.max([[m["sl"][a].stop for a in range(3)] for m in members], axis=0)
        SL = tuple(slice(int(a), int(b)) for a, b in zip(lo_i, hi_i))
        dims = tuple(int(b - a) for a, b in zip(lo_i, hi_i))
        d_grp = np.full(dims, np.inf, dtype=np.float32)
        owner = np.full(dims, -1, dtype=np.int32)
        for k, m in zip(grp, members):
            loc = tuple(slice(m["sl"][a].start - lo_i[a], m["sl"][a].stop - lo_i[a]) for a in range(3))
            better = m["d"] < d_grp[loc]
            d_grp[loc] = np.where(better, m["d"], d_grp[loc])
            owner[loc] = np.where(better, k, owner[loc])
        nsum = np.sum([np.abs(m["n"]) for m in members], axis=0)
        ax = int(np.argmax(nsum))
        S = solid[SL]
        mat = S & (d_grp <= band)
        des = d_grp <= 0.0
        # footprint from the MID layer of the designed plates: projecting the full thickness of a tilted plate
        # would hide t*tan(theta) of every gap; built material outside the mid layer only rescues candidates later
        th_own = np.array([info[k].get("thick", h) for k in grp] + [h], dtype=np.float32)
        own_idx = np.searchsorted(np.array(grp), owner).clip(0, len(grp))
        own_idx = np.where(owner >= 0, own_idx, len(grp))
        t_loc = th_own[own_idx]
        mid = d_grp <= np.minimum(0.0, -(0.5 * t_loc - 0.75 * h))
        mid_mat = S & mid
        foot = mid_mat.any(axis=ax) | (mat.any(axis=ax) & ~mid.any(axis=ax))
        dproj = des.any(axis=ax)
        if not dproj.any():
            continue
        # intended voids, only inside the surface's band
        Xg, Yg, Zg = np.meshgrid(xs[SL[0]], ys[SL[1]], zs[SL[2]], indexing="ij")
        thick_max = float(np.median([m.get("thick", h) for m in members]))
        near = d_grp <= max(band, thick_max)
        dv = np.full(dims, np.inf, dtype=np.float32)
        if near.any():
            dv[near] = _intended_void_sdf(spec, Xg[near], Yg[near], Zg[near])
        intended = (dv <= h).any(axis=ax)
        surf_name = members[0]["st"].name if len(members) == 1 else f"powierzchnia_{gi + 1}"
        out["surfaces"].append({"name": surf_name, "strokes": len(members), "axis": "xyz"[ax],
                                "plan_cells": int(dproj.sum())})
        # candidate voids: enclosed by the footprint, slits closed by a disc of radius R, designed-but-unbuilt bites
        cross = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]])
        enclosed_void = ndimage.binary_fill_holes(foot, structure=cross) & ~foot
        r_cells = max(1, int(round(0.5 * max_gap_width_m * 1000.0 / _scale(spec) / h)))
        r_cells = int(min(r_cells, max(2, min(foot.shape) // 8), 120))      # never wider than 1/8 of the plan
        yy, xx = np.mgrid[-r_cells:r_cells + 1, -r_cells:r_cells + 1]
        disc = (xx ** 2 + yy ** 2) <= r_cells ** 2
        padf = np.pad(foot, r_cells + 1)
        closed = ndimage.binary_closing(padf, structure=disc)[r_cells + 1:-r_cells - 1, r_cells + 1:-r_cells - 1]
        slit_void = closed & ~foot & ~enclosed_void
        open_void = (dproj & ~foot) & ~enclosed_void & ~slit_void if include_edge_gaps else np.zeros_like(foot)
        depth = ndimage.distance_transform_edt(np.pad(dproj, 1))[1:-1, 1:-1]
        other_axes = [a for a in range(3) if a != ax]
        coords2 = [xs[SL[a]] if a == 0 else ys[SL[a]] if a == 1 else zs[SL[a]] for a in other_axes]
        # height of the surface (index along the projection axis) and its owner, from the nearest footprint column
        idx_ax = np.arange(dims[ax]).reshape([-1 if a == ax else 1 for a in range(3)])
        cnt = mat.sum(axis=ax)
        hmap = np.where(cnt > 0, (mat * idx_ax).sum(axis=ax) / np.maximum(cnt, 1), -1.0)
        _, (ni, nj) = ndimage.distance_transform_edt(~foot, return_indices=True)
        reach_cells = int(math.ceil((thick_max + band) / h)) + 1

        other_mat = S & (d_grp > band)            # built material that is not this surface (trunk, beam, rib)

        def filled_by_other(ci, cj):
            """Cells whose column holds built material near the interpolated surface height (trunk, beam, rib)."""
            keep = np.ones(len(ci), bool)
            hz = hmap[ni[ci, cj], nj[ci, cj]]
            for t, (a_, b_, z_) in enumerate(zip(ci, cj, hz)):
                if z_ < 0:
                    continue
                z0, z1 = max(0, int(z_) - reach_cells), min(dims[ax], int(z_) + reach_cells + 1)
                col = [0, 0, 0]
                col[other_axes[0]], col[other_axes[1]], col[ax] = int(a_), int(b_), slice(z0, z1)
                if other_mat[tuple(col)].any():
                    keep[t] = False
            return keep

        lab, nlab = ndimage.label(enclosed_void | slit_void | open_void, structure=np.ones((3, 3)))
        for k, bb in enumerate(ndimage.find_objects(lab), start=1):
            if bb is None:
                continue
            cells = np.zeros(lab.shape, bool)
            cells[bb] = lab[bb] == k
            if not (cells & ~enclosed_void).any():
                mode = "enclosed"
            elif (cells & slit_void).any() and float((cells & dproj).sum()) < 0.5 * float(cells.sum()):
                mode = "slit"                 # mostly undesigned: a gap between strips
            else:
                mode = "edge"                 # mostly designed but not built: a bite
            if True:
                # rounded plate ends reach ~t/2 past the polyline: a bite must go deeper than the plate thickness
                if mode == "edge" and float(depth[cells].max()) < max(edge_depth_cells, thick_max / h + 1.0):
                    rejected.append((surf_name, mode, int(cells.sum()), "płytki brzeg"))
                    continue
                n_all = int(cells.sum())
                decl = [info[k2]["st"] for k2 in grp if info[k2]["st"].kind in ("wall", "shell")]
                if decl:
                    ci0, cj0 = np.nonzero(cells)
                    P3 = np.zeros((len(ci0), 3))
                    P3[:, other_axes[0]] = coords2[0][ci0]
                    P3[:, other_axes[1]] = coords2[1][cj0]
                    hz0 = hmap[ni[ci0, cj0], nj[ci0, cj0]]
                    P3[:, ax] = (xs, ys, zs)[ax][SL[ax]][np.clip(np.round(hz0).astype(int), 0, dims[ax] - 1)]
                    hit = np.zeros(len(ci0), bool)
                    for st_d in decl:
                        hit |= _declared_opening_hit(st_d, P3)
                    if hit.any():
                        intended = intended.copy()
                        intended[ci0[hit], cj0[hit]] = True
                n_int = int((cells & intended).sum())
                if n_int >= 0.5 * n_all:
                    out["intended_openings"].append({"surface": surf_name, "area_mm2": round(n_int * h * h, 3),
                                                     "area_m2": round(n_int * h * h * k_m2, 4),
                                                     "intended_by": "strefa/cutout/otwór"})
                cells = cells & ~intended
                ci, cj = np.nonzero(cells)
                if len(ci) == 0:
                    continue
                keep = filled_by_other(ci, cj)
                ci, cj = ci[keep], cj[keep]
                if len(ci) == 0:
                    rejected.append((surf_name, mode, int(cells.sum()), "wypełnione innym materiałem"))
                    continue
                if mode == "slit":
                    sub = np.zeros((ci.max() - ci.min() + 3, cj.max() - cj.min() + 3), bool)
                    sub[ci - ci.min() + 1, cj - cj.min() + 1] = True
                    w_cells = max(1.0, 2.0 * float(ndimage.distance_transform_edt(sub).max()) - 1.0)
                    if all(m["st"].kind == "wall" for m in members) and (len(members) == 1 or w_cells > 3.0):
                        rejected.append((surf_name, mode, int(len(ci)), "poza obrysem ściany"))
                        continue              # a wall has a drawn outline: a step beside a stair rail is a shape, only a crack between two walls is a defect
                    elong = float(len(ci)) / (w_cells * w_cells)
                    if elong < 2.5:
                        rejected.append((surf_name, mode, int(len(ci)), "klin w narożu"))
                        continue              # wedge in a concave corner of the outline (squat), not a slit
                if not _rim_is_one_sheet(cells, foot, hmap, h, thick_max + band):
                    rejected.append((surf_name, mode, int(len(ci)), "brzeg nie na jednym arkuszu"))
                    continue                  # rim at very different heights (helical stair seen from above): no sheet
                # owner stroke and tilt: the nearest designed cell of the surface along the projection axis
                mi, mj = int(round(ci.mean())), int(round(cj.mean()))
                ki = int(np.argmin((ci - mi) ** 2 + (cj - mj) ** 2))
                mi, mj = int(ci[ki]), int(cj[ki])
                fi, fj = ni[mi, mj], nj[mi, mj]
                col = [slice(None)] * 3
                col[other_axes[0]], col[other_axes[1]] = int(fi), int(fj)
                dcol = d_grp[tuple(col)]
                kz = int(np.argmin(dcol))
                own = int(owner[tuple(col)][kz]) if np.isfinite(dcol[kz]) else grp[0]
                m_own = info[own] if own >= 0 else members[0]
                cosn = max(abs(float(m_own["n"][ax])), 0.3)
                area = float(len(ci)) * h * h / cosn
                if area < a_min:
                    rejected.append((surf_name, mode, int(len(ci)), "za mała"))
                    continue
                c3 = [0.0, 0.0, 0.0]
                c3[other_axes[0]] = float(coords2[0][int(round(ci.mean()))])
                c3[other_axes[1]] = float(coords2[1][int(round(cj.mean()))])
                hz = hmap[fi, fj]
                c3[ax] = float((xs, ys, zs)[ax][SL[ax]][int(round(hz)) if hz >= 0 else kz])
                item = {
                    "stroke": m_own["st"].name, "surface": surf_name, "kind": m_own["st"].kind,
                    "area_mm2": round(area, 3), "area_m2": round(area * k_m2, 4),
                    "center_mm": [round(c, 3) for c in c3],
                    "extent_mm": [round(float((ci.max() - ci.min() + 1) * h), 3), round(float((cj.max() - cj.min() + 1) * h), 3)],
                    "enclosed": mode == "enclosed", "type": {"enclosed": "otoczona", "slit": "szczelina",
                                                             "edge": "brak przy krawędzi"}[mode],
                    "cells": int(len(ci)),
                }
                if n_int:                                          # what is left round a designed opening is a hole only where it is wide; one row of cells is the rounded edge of the window
                    left = np.zeros(cells.shape, bool)
                    left[ci, cj] = True
                    item["wide_cells"] = int(ndimage.binary_opening(left, structure=np.ones((2, 2))).sum())
                if fen > 0.01 and mode == "enclosed":
                    item["maybe_fenestration"] = True        # window or defect: the audit cannot tell, keep it
                if mode == "edge" and m_own["st"].kind == "plate" and _beyond_polyline_end(m_own["st"], np.asarray(c3)):
                    rejected.append((surf_name, mode, int(len(ci)), "zaokrąglony koniec pasa"))
                    continue
                if mode == "edge" and base_cut and c3[2] <= z_base + max(3.0 * h, thick_max):
                    item["intended_by"] = "ucięcie podstawy (flat_base_cut)"
                    out["intended_openings"].append(item)
                    continue
                out["holes"].append(item)
    out["rejected_candidates"] = [{"surface": a, "type": b, "cells": c, "reason": d} for a, b, c, d in rejected[:200]]
    out["holes"].sort(key=lambda r: -r["area_mm2"])
    total = sum(r["area_mm2"] for r in out["holes"])
    out["total_hole_area_mm2"] = round(total, 3)
    out["total_hole_area_m2"] = round(total * k_m2, 4)
    for r in out["holes"][:20]:
        if r.get("maybe_fenestration"):
            out["warnings"].append(f"'{r['surface']}': otwór {r['area_m2']:.3f} m² może być oknem fenestracji albo dziurą "
                                   "— sprawdź z maską okien.")
            continue
        where = {"otoczona": "otoczona materiałem", "szczelina": "szczelina otwarta do krawędzi/otworu",
                 "brak przy krawędzi": "brak materiału przy krawędzi pasa"}[r["type"]]
        out["warnings"].append(
            f"Dziura w '{r['surface']}' (pas {r['stroke']}): {r['area_m2']:.3f} m² ({r['area_mm2']:.1f} mm² modelu), "
            f"{where}, środek {r['center_mm']} mm — powłoka nieciągła, SF i walidacja tego nie widzą.")
    if len(out["holes"]) > 20:
        out["warnings"].append(f"… i {len(out['holes']) - 20} mniejszych dziur.")
    return out


# -------------------------------------------------------------------------------------------
def audit_merged_stroke_pairs(
    mesh,
    spec,
    skeleton: Optional[Dict[str, Any]] = None,
    voxel_mm: Optional[float] = None,
    touch_tol_mm: Optional[float] = None,
    reach_mm: Optional[float] = None,
    min_area_mm2: Optional[float] = None,
    max_voxels: int = DEFAULT_MAX_VOXELS,
) -> Dict[str, Any]:
    """Pairs of strokes that merged in the built body, with the contact section area.

    Every built voxel is owned by its nearest stroke (designed SDF). Faces between voxels of different owners
    form the junctions; a pair's section area = number of faces x h^2 / |n|_1 (n = normal of the plane fitted to the
    junction), i.e. unbiased for any orientation. pair: {a, b, kind: przenikanie | styk | zlanie, area_mm2, area_m2,
    overlap_volume_mm3, penetration_mm, gap_mm, center_mm, [measured_radius_mm_a/b from skeleton]}.
    `reach_mm` (default 3 voxels): built voxels farther than that from every stroke are not attributed (stray
    material). Cutout strokes are not bodies and are skipped.
    """
    mesh = _load_mesh(mesh)
    strokes = [st for st in getattr(spec, "strokes", ()) if st.kind != "cutout" and len(st.points) >= 1]
    out: Dict[str, Any] = {"schema": "biotopo.audit.merged_pairs.v2", "pairs": [], "warnings": [],
                           "strokes_checked": len(strokes), "model_scale": _scale(spec)}
    if len(strokes) < 2:
        out["counts"] = {"przenikanie": 0, "styk": 0, "zlanie": 0}
        return out
    bounds = _audit_bounds(mesh, strokes, 0.0)
    h = float(voxel_mm) if voxel_mm else _auto_voxel(bounds, max_voxels)
    tol = float(touch_tol_mm) if touch_tol_mm is not None else h
    reach = float(reach_mm) if reach_mm is not None else 3.0 * h
    a_min = float(min_area_mm2) if min_area_mm2 is not None else 2.0 * h * h
    lo, shape = _grid(bounds, h)
    if int(np.prod(shape)) > 3 * max_voxels:
        raise ValueError(f"Siatka {shape} przekracza budżet — zwiększ voxel_mm (teraz {h:.3f} mm)")
    solid = _voxelize_mesh(mesh, lo, shape, h, out)
    xs, ys, zs = _axes(lo, shape, h)
    out.update(voxel_mm=round(h, 4), grid=list(shape))
    k_m2 = (_scale(spec) / 1000.0) ** 2
    d1 = np.full(shape, np.inf, dtype=np.float32)
    d2 = np.full(shape, np.inf, dtype=np.float32)
    l1 = np.full(shape, -1, dtype=np.int32)
    l2 = np.full(shape, -1, dtype=np.int32)
    for k, st in enumerate(strokes):
        sl = _sub(lo, shape, h, _stroke_aabb(st, reach + h))
        if sl is None:
            continue
        Ssub = solid[sl]
        if not Ssub.any():
            continue
        ii, jj, kk_ = np.nonzero(Ssub)                       # the SDF only where material was built
        dk = _stroke_sdf(xs[sl[0]][ii], ys[sl[1]][jj], zs[sl[2]][kk_], st)
        gi, gj, gk = ii + sl[0].start, jj + sl[1].start, kk_ + sl[2].start
        a1, a2 = d1[gi, gj, gk], d2[gi, gj, gk]
        b1, b2 = l1[gi, gj, gk], l2[gi, gj, gk]
        first = dk < a1
        second = ~first & (dk < a2)
        a2 = np.where(first, a1, np.where(second, dk, a2)); b2 = np.where(first, b1, np.where(second, k, b2))
        a1 = np.where(first, dk, a1); b1 = np.where(first, k, b1)
        d1[gi, gj, gk], d2[gi, gj, gk], l1[gi, gj, gk], l2[gi, gj, gk] = a1, a2, b1, b2
    owned = solid & (l1 >= 0) & (d1 <= reach)
    lab = np.where(owned, l1, -1)
    # junction faces between voxels of different owners
    faces: Dict[Tuple[int, int], List[np.ndarray]] = {}
    gapmin: Dict[Tuple[int, int], float] = {}
    for ax in range(3):
        s0 = [slice(None)] * 3; s1 = [slice(None)] * 3
        s0[ax] = slice(0, -1); s1[ax] = slice(1, None)
        s0, s1 = tuple(s0), tuple(s1)
        A, B = lab[s0], lab[s1]
        f = (A >= 0) & (B >= 0) & (A != B)
        if not f.any():
            continue
        idx = np.argwhere(f)
        la, lb = A[f], B[f]
        gm = np.maximum(d1[s0][f], d1[s1][f])
        ctr = idx.astype(float)
        ctr[:, ax] += 0.5
        lo_ = np.minimum(la, lb); hi_ = np.maximum(la, lb)
        key = lo_.astype(np.int64) * len(strokes) + hi_
        order = np.argsort(key, kind="stable")
        key, ctr, gm = key[order], ctr[order], gm[order]
        uk, start = np.unique(key, return_index=True)
        ends = np.r_[start[1:], len(key)]
        for kk, a0, a1_ in zip(uk, start, ends):
            pair = (int(kk // len(strokes)), int(kk % len(strokes)))
            faces.setdefault(pair, []).append(ctr[a0:a1_])
            gapmin[pair] = min(gapmin.get(pair, np.inf), float(gm[a0:a1_].min()))
    meas = {}
    if skeleton:
        for c in skeleton.get("curves", []) or []:
            meas[str(c.get("name"))] = c
    # overlap (voxels inside both designed volumes) per pair, in one pass
    bi = np.argwhere((d2 <= 0) & (l2 >= 0) & solid)
    ov_cnt: Dict[Tuple[int, int], int] = {}
    ov_pen: Dict[Tuple[int, int], float] = {}
    if len(bi):
        la_, lb_ = l1[tuple(bi.T)], l2[tuple(bi.T)]
        dd = d2[tuple(bi.T)]
        kk2 = np.minimum(la_, lb_).astype(np.int64) * len(strokes) + np.maximum(la_, lb_)
        uk2, inv2, cnt2 = np.unique(kk2, return_inverse=True, return_counts=True)
        pmin = np.full(len(uk2), np.inf)
        np.minimum.at(pmin, inv2, dd)
        for kk_, c_, pm in zip(uk2, cnt2, pmin):
            pr = (int(kk_ // len(strokes)), int(kk_ % len(strokes)))
            ov_cnt[pr], ov_pen[pr] = int(c_), float(-pm)
    from scipy.ndimage import gaussian_filter, map_coordinates

    for (ia, ib), parts in faces.items():
        C = np.concatenate(parts)
        nf = len(C)
        if nf * h * h / 3 ** 0.5 < a_min:
            continue
        # local interface normal from the smoothed owner indicator (a = +1, b = -1) around the junction faces
        blo = np.maximum(np.floor(C.min(0)).astype(int) - 4, 0)
        bhi = np.minimum(np.ceil(C.max(0)).astype(int) + 5, np.array(shape))
        sub = lab[blo[0]:bhi[0], blo[1]:bhi[1], blo[2]:bhi[2]]
        ind = (sub == ia).astype(np.float32) - (sub == ib).astype(np.float32)
        ind = gaussian_filter(ind, 1.5)
        g = np.gradient(ind)
        P = (C - blo).T
        gv = np.stack([map_coordinates(gc, P, order=1, mode="nearest") for gc in g], 1)
        gn = np.linalg.norm(gv, axis=1)
        okn = gn > 1e-6
        n1 = np.ones(nf)
        n1[okn] = np.clip(np.abs(gv[okn]).sum(1) / gn[okn], 1.0, 3 ** 0.5)
        area = float(h * h * np.sum(1.0 / n1))
        if area < a_min:
            continue
        nov = ov_cnt.get((ia, ib), 0)
        overlap = nov * h ** 3
        pen = ov_pen.get((ia, ib), 0.0)
        gap = max(gapmin.get((ia, ib), 0.0), 0.0) if nov == 0 else 0.0
        if nov and pen > tol:
            kind = "przenikanie"
        elif gap <= tol:
            kind = "styk"
        else:
            kind = "zlanie"
        a, b = strokes[ia], strokes[ib]
        ctr_mm = lo + (C.mean(0) + 0.5) * h
        item = {
            "a": a.name, "b": b.name, "kind": kind,
            "area_mm2": round(area, 3), "area_m2": round(area * k_m2, 5),
            "overlap_volume_mm3": round(overlap, 3), "penetration_mm": round(max(pen, 0.0), 3),
            "gap_mm": round(gap, 3), "center_mm": [round(float(c), 3) for c in ctr_mm],
        }
        for tag, st in (("a", a), ("b", b)):
            c = meas.get(st.name)
            if c is not None:
                item[f"measured_radius_mm_{tag}"] = c.get("measured_radius_mm")
                if c.get("measured_thickness_mm") is not None:
                    item[f"measured_thickness_mm_{tag}"] = c.get("measured_thickness_mm")
        out["pairs"].append(item)
    out["pairs"].sort(key=lambda r: -r["area_mm2"])
    stray = int((solid & ~owned).sum())
    if stray:
        out["stray_material_mm3"] = round(stray * h ** 3, 3)
    cnt = {k: sum(1 for p in out["pairs"] if p["kind"] == k) for k in ("przenikanie", "styk", "zlanie")}
    out["counts"] = cnt
    if cnt["zlanie"]:
        out["warnings"].append(f"{cnt['zlanie']} par krzywych zlało się tylko przez wygładzanie (zaprojektowane osobno) "
                               "— siła może iść przez styk, którego nie było w zamyśle.")
    return out


def skeleton_patch(merged: Dict[str, Any], holes: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Fields to merge into `skeleton.json` / `open.json`: {"merged_pairs": [...], "plate_holes": [...]}."""
    patch: Dict[str, Any] = {"merged_pairs": [
        {k: p[k] for k in ("a", "b", "kind", "area_mm2", "area_m2", "center_mm")} for p in merged.get("pairs", [])]}
    if holes is not None:
        patch["plate_holes"] = [{k: r[k] for k in ("stroke", "area_mm2", "area_m2", "center_mm", "enclosed")}
                                for r in holes.get("holes", [])]
        patch["plate_hole_warnings"] = list(holes.get("warnings", []))
    return patch


NOTICE_VOXELS = 4_000_000                       # enough for a notice: about 1-3 s


def real_holes(audit: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Holes that are surely not in the design: surrounded by material or a gap between plates, in a closed mesh, on average
    at least two cells wide (one row of empty cells also appears where a steep edge meets the rim, and all round the rounded edge of a designed window)."""
    if audit.get("odd_columns"):
        return []
    h = float(audit.get("voxel_mm") or 0.0)
    return [r for r in audit.get("holes") or [] if r["type"] in ("otoczona", "szczelina") and not r.get("maybe_fenestration") and r["cells"] * h >= 2.0 * max(r["extent_mm"]) and r.get("wide_cells", r["cells"]) >= 0.5 * r["cells"]]


def hole_words(holes: Sequence[Dict[str, Any]]) -> Tuple[str, str]:
    """One sentence about the largest hole, for people."""
    from biotopo.notices import pl_num

    big = holes[0]
    a, b = sorted((float(v) for v in big["extent_mm"]), reverse=True)
    at = ", ".join(f"{v:.0f}" for v in big["center_mm"])
    n = len(holes)
    size = f"{a:.3g} × {b:.3g}"
    return (f"W części „{big['stroke']}” jest dziura, której nie ma w projekcie: ok. {pl_num(size)} mm koło [{at}] mm" + (f" (takich miejsc jest {n})" if n > 1 else "")
            + ". Zwykle brakuje tam zakładki między płytami albo część jest za cienka na siatkę: poszerz sąsiednie płyty, pogrub je albo zagęść siatkę.",
            f"The part “{big['stroke']}” has a hole that is not in the design: about {size} mm near [{at}] mm" + (f" ({n} such places)" if n > 1 else "")
            + ". Usually neighbouring plates do not overlap there or the part is too thin for the grid: widen the plates, thicken them or refine the grid.")


def _still_there(mesh, spec, holes: List[Dict[str, Any]], h: float) -> List[Dict[str, Any]]:
    """Those of the quick search that a grid with cells 0.65 times as wide finds too. A notch at a sloping rim looked like a hole of 26 x 10 mm on one
    grid, was dropped for its shape on the next body, and was not there at all on finer cells; a real hole does not depend on the grid."""
    if not holes or h <= 0.0:
        return holes
    try:
        finer = real_holes(audit_plate_continuity_holes(mesh, spec, voxel_mm=0.65 * h, max_voxels=2 * NOTICE_VOXELS))
    except ValueError:                                                    # too large for a second look: better said once too often
        return holes
    near = lambda a, b: math.dist(a["center_mm"], b["center_mm"]) <= max(*a["extent_mm"], *b["extent_mm"], 4.0 * h)  # noqa: E731
    return [a for a in holes if any(near(a, b) for b in finer)]


def holes_notice(mesh, spec) -> Optional[Dict[str, Any]]:
    """Notice about a hole in a roof, shell or wall that nobody drew; openwork and windows made by the program are no defects."""
    from biotopo.engine.finish import openwork
    from biotopo.notices import notice

    b = spec.bionic
    fw = getattr(b, "formwork", None)
    if (spec.external_body is not None or openwork(spec) or float(getattr(b, "bionic_fenestration", 0.0) or 0.0) > 0.01 or (fw is not None and fw.enabled)
            or not any(st.kind in PLATE_KINDS for st in spec.strokes)):
        return None
    from biotopo.engine import thin_skin

    if thin_skin.thin_sheets(spec):
        holes = thin_skin.holes(spec, _load_mesh(mesh))
    else:
        mesh = _load_mesh(mesh)
        quick = audit_plate_continuity_holes(mesh, spec, max_voxels=NOTICE_VOXELS)
        holes = _still_there(mesh, spec, real_holes(quick), float(quick.get("voxel_mm") or 0.0))
    return notice("hole_not_in_design", *hole_words(holes)) if holes else None


def audit_geometry(mesh, spec, skeleton: Optional[Dict[str, Any]] = None, voxel_mm: Optional[float] = None) -> Dict[str, Any]:
    """Both audits on one voxel size (convenience for the pipeline / API)."""
    mesh = _load_mesh(mesh)
    h = float(voxel_mm) if voxel_mm else _auto_voxel(np.asarray(mesh.bounds, float), DEFAULT_MAX_VOXELS)
    holes = audit_plate_continuity_holes(mesh, spec, voxel_mm=h)
    from biotopo.engine import thin_skin

    thin = bool(thin_skin.thin_sheets(spec)) and not holes.get("odd_columns")
    if thin:                                                                  # sheets thinner than these cells: told from the body itself
        holes["holes"] = thin_skin.holes(spec, mesh)
    merged = audit_merged_stroke_pairs(mesh, spec, skeleton=skeleton, voxel_mm=h)
    found, checked = holes["holes"] if thin else real_holes(holes), int(holes.get("plates_checked") or 0)
    if found:
        words = hole_words(found)
    elif holes.get("odd_columns"):
        words = ("Powierzchnia bryły nie jest zamknięta, więc dziur nie da się pewnie wskazać. Napraw siatkę i sprawdź jeszcze raz.",
                 "The surface of the body is not closed, so holes cannot be told for sure. Repair the mesh and check again.")
    elif not checked:
        words = ("Ta bryła nie ma płyt, powłok ani ścian, w których szukałoby się dziur.", "This body has no plates, shells or walls in which to look for holes.")
    else:
        words = (f"Nie ma dziur, których nie byłoby w projekcie. Sprawdzone płyty, powłoki i ściany: {checked}.", f"There are no holes that are not in the design. Plates, shells and walls checked: {checked}.")
    return {"plate_continuity": holes, "merged_pairs": merged, "skeleton_patch": skeleton_patch(merged, holes),
            "ok": not found and not holes.get("odd_columns"), "pl": words[0], "en": words[1]}


# ------------------------------------------------------------------------------------------------ openings that a person would see
def _handles(solid: np.ndarray) -> int:
    """Openings through a body made of cells: pieces + cavities - Euler number."""
    from scipy.ndimage import label

    s = np.pad(solid, 1)
    wide = lambda v, axis: v | np.roll(v, 1, axis)  # noqa: E731
    x, y, z = (wide(s, a) for a in range(3))
    xy, xz, yz = wide(x, 1), wide(x, 2), wide(y, 2)
    euler = int(wide(xy, 2).sum()) - int(xy.sum()) - int(xz.sum()) - int(yz.sum()) + int(x.sum()) + int(y.sum()) + int(z.sum()) - int(s.sum())
    return label(s, np.ones((3, 3, 3), bool))[1] + label(~s)[1] - 1 - euler


def openings(mesh: Any, voxel_mm: float, wider: float = 1.1, most: float = 2.0e7) -> int:
    """Openings of the body wider than about two cells of the grid it was built on.

    The triangles count every pinhole and every slit where two parts almost touch: a shelf with 7 openings had 20, 19 and 21 from round to round.
    Here gaps up to 2 x `wider` cells are filled first, so only openings that somebody drew are left.
    """
    from scipy.ndimage import distance_transform_edt

    from biotopo.engine.final_check import _grid_for, _voxelize

    size = np.asarray(mesh.extents, float) + 6.0 * wider * voxel_mm
    h = max(0.5 * float(voxel_mm), (float(np.prod(size)) / most) ** (1.0 / 3.0))
    r = max(wider * float(voxel_mm), 1.5 * h)
    lo, shape = _grid_for(mesh.bounds, h, pad=int(math.ceil(r / h)) + 2)
    solid, _odd = _voxelize(mesh, h, lo, shape)
    far = distance_transform_edt(~solid) * h > r                               # grow by r, then shrink by r
    return _handles(solid | (distance_transform_edt(~far) * h > r))


def closed_opening(old: Any, new: Any, voxel_mm: float) -> bool:
    """Has the new body lost an opening of the old one? Asked at two sizes, so that one gap just at the limit does not decide."""
    return all(openings(new, voxel_mm, w) < openings(old, voxel_mm, w) for w in (1.1, 1.6))

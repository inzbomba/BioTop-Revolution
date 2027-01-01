"""Bridge between BionicSpec (geometry, material, gravity, wind, snow, point loads) and 3D Hex8 FEM Solver."""

from __future__ import annotations
import math
import re
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter, map_coordinates, zoom
import trimesh

from biotopo.engine.fem import CORNERS as _HEX_CORNERS, FEMProblem, FEMResult, TopologyOptimizer, element_nodes
from biotopo.engine.precision import resolve_architecture_zones
from biotopo.engine.wolff_fields import upsample_principal_dir_field
from biotopo.formwork_materials import get_effective_structural_material
from biotopo.materials import get_material
from biotopo.hardware import resolve_hardware_profile
from biotopo.engine.cancel import check_cancelled
from biotopo.models import (
    BASE_CONSTRUCTION_MODES,
    POLYGON_AXES,
    BionicSpec,
    FunctionalZone,
    OrganicStroke,
    get_ground_contact_zones,
    get_ground_plane_z,
    polygon_zone_bounds,
)


def get_grid_resolution(
    spec: BionicSpec,
    extents: Optional[Tuple[float, float, float]] = None,
) -> Tuple[int, int, int, float]:
    """Determine 3D voxel grid dimensions (Nx, Ny, Nz) from explicit voxel_size_mm or mesh quality tier & tight extents."""
    bx, by, bz = extents if extents is not None else spec.bounding_box_mm
    bx = max(float(bx), 12.0)
    by = max(float(by), 12.0)
    bz = max(float(bz), 12.0)

    explicit_vox = getattr(spec.bionic, "voxel_size_mm", None)
    if explicit_vox is not None and float(explicit_vox) > 0.0:
        voxel_mm = float(explicit_vox)
        nx = max(16, int(round(bx / voxel_mm)))
        ny = max(16, int(round(by / voxel_mm)))
        nz = max(16, int(round(bz / voxel_mm)))
        max_vox_cap = 8_000_000
        from biotopo.engine.compute_backend import apply_voxel_budget_cap

        _, max_vox_cap = apply_voxel_budget_cap(max_vox_cap, max_vox_cap)
        if nx * ny * nz > max_vox_cap:
            scale_f = (float(nx * ny * nz) / float(max_vox_cap)) ** (1.0 / 3.0)
            voxel_mm *= scale_f
            nx = max(16, int(round(bx / voxel_mm)))
            ny = max(16, int(round(by / voxel_mm)))
            nz = max(16, int(round(bz / voxel_mm)))
        return nx, ny, nz, float(voxel_mm)

    quality = getattr(spec.bionic, "mesh_quality", "high")
    q_table = {
        "draft": (380_000, 170),
        "standard": (1_100_000, 260),
        "high": (2_300_000, 360),
        "ultra": (3_800_000, 440),
    }
    budget, max_axis = q_table.get(quality, (2_300_000, 360))

    profile = resolve_hardware_profile(spec.bionic.hardware_profile)
    if profile == "local_fast":
        budget = int(budget * 0.65)
        max_axis = max(140, int(max_axis * 0.8))
    elif profile == "high_end_workstation":
        budget = int(min(4_800_000, budget * 1.35))
        max_axis = min(500, int(max_axis * 1.15))

    from biotopo.engine.compute_backend import apply_voxel_budget_cap

    budget, _ = apply_voxel_budget_cap(budget, budget)

    vol_bbox = max(bx * by * bz, 1000.0)
    voxel_mm = (vol_bbox / budget) ** (1.0 / 3.0)
    voxel_mm = max(voxel_mm, max(bx, by, bz) / max_axis)

    nx = max(32, int(round(bx / voxel_mm)))
    ny = max(32, int(round(by / voxel_mm)))
    nz = max(32, int(round(bz / voxel_mm)))
    return nx, ny, nz, float(voxel_mm)


def estimate_solver_voxel_mm(spec: BionicSpec) -> float:
    """Single source of truth for solver voxel size [mm] shared by validator and mesh generator."""
    bounds = compute_tight_active_bounds(spec, None)
    extents = (
        float(bounds[0][1] - bounds[0][0]),
        float(bounds[1][1] - bounds[1][0]),
        float(bounds[2][1] - bounds[2][0]),
    )
    _, _, _, voxel_mm = get_grid_resolution(spec, extents=extents)
    return float(voxel_mm)


def get_fem_resolution(
    spec: BionicSpec,
    extents: Optional[Tuple[float, float, float]] = None,
    voxel_budget_override: Optional[int] = None,
) -> Tuple[int, int, int, float]:
    """Determine 3D Hex8 FEM mesh resolution with voxel budget so slender parts also get good FEM coverage."""
    bx, by, bz = extents if extents is not None else spec.bounding_box_mm
    bx = max(float(bx), 1.0)
    by = max(float(by), 1.0)
    bz = max(float(bz), 1.0)
    profile = resolve_hardware_profile(spec.bionic.hardware_profile)

    if profile == "local_fast":
        fem_budget = 2600
        max_axis = 30
    elif profile == "high_end_workstation":
        fem_budget = 9500
        max_axis = 54
    else:
        fem_budget = 5200
        max_axis = 42

    if spec.bionic.archetype == "organic_sculpt" and len(spec.strokes) >= 6:
        fem_budget = int(fem_budget * 1.35)
        max_axis = max(max_axis, 34 if profile == "local_fast" else 48)

    if voxel_budget_override is not None and int(voxel_budget_override) > 100:
        fem_budget = int(voxel_budget_override)
        max_axis = min(max_axis, 24)

    vol_bbox = max(bx * by * bz, 1000.0)
    elem_mm = max((vol_bbox / fem_budget) ** (1.0 / 3.0), max(bx, by, bz) / max_axis)
    nx = max(8, int(round(bx / elem_mm)))
    ny = max(8, int(round(by / elem_mm)))
    nz = max(8, int(round(bz / elem_mm)))
    return nx, ny, nz, elem_mm


def compute_fem_domain_bounds(
    spec: BionicSpec,
) -> Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]:
    """
    Compute 3D FEM domain bounds: explicit min/center if provided, centered [-b/2, b/2] by default,
    or shifted onto active geometry AABB (e.g. bottom-origin [0..bz]) when geometry extends outside [-b/2, b/2].
    """
    bx, by, bz = [max(float(v), 1.0) for v in spec.bounding_box_mm]
    explicit_min = getattr(spec, "bounding_box_min_mm", None)
    explicit_center = getattr(spec, "bounding_box_center_mm", None)
    if explicit_min is not None:
        mx, my, mz = [float(v) for v in explicit_min]
        return ((mx, mx + bx), (my, my + by), (mz, mz + bz))
    if explicit_center is not None:
        cx, cy, cz = [float(v) for v in explicit_center]
        return (
            (cx - 0.5 * bx, cx + 0.5 * bx),
            (cy - 0.5 * by, cy + 0.5 * by),
            (cz - 0.5 * bz, cz + 0.5 * bz),
        )
    half = (bx * 0.5, by * 0.5, bz * 0.5)
    xs_pts: List[float] = []
    ys_pts: List[float] = []
    zs_pts: List[float] = []
    for z in spec.zones:
        if z.role in ("opening", "keep_out"):
            continue
        if z.shape == "polygon" and getattr(z, "polygon_xy", None) and len(z.polygon_xy) >= 3:
            for acc, lim in zip((xs_pts, ys_pts, zs_pts), polygon_zone_bounds(z)):
                acc.extend(lim)
            continue
        if z.shape in ("box", "dome", "ellipsoid"):
            ex = max(float(z.radius), 2.0)
            ey = max(float(z.hole_radius) if float(z.hole_radius) > 0.0 else float(z.radius), 2.0)
            ez = max(float(z.height) * 0.5, 2.0)
        else:
            r_xy = max(float(z.radius), float(getattr(z, "hole_radius", 0.0)))
            ex = float(z.height) * 0.5 if (z.shape == "cylinder" and z.axis == "x") else r_xy
            ey = float(z.height) * 0.5 if (z.shape == "cylinder" and z.axis == "y") else r_xy
            ez = float(z.height) * 0.5 if (z.axis == "z") else r_xy
        xs_pts.extend([float(z.center[0]) - ex, float(z.center[0]) + ex])
        ys_pts.extend([float(z.center[1]) - ey, float(z.center[1]) + ey])
        zs_pts.extend([float(z.center[2]) - ez, float(z.center[2]) + ez])

    for st in spec.strokes:
        if st.kind == "cutout":
            continue
        pts = st.points or []
        if st.kind in ("shell", "wall"):
            sx0, sx1, sy0, sy1, sz0, sz1 = _shell_or_wall_aabb(st, pad_mm=4.0)
            xs_pts.extend([sx0, sx1])
            ys_pts.extend([sy0, sy1])
            zs_pts.extend([sz0, sz1])
        elif st.kind == "ring" and pts:
            rx0, rx1, ry0, ry1, rz0, rz1 = _ring_stroke_aabb(st, pad_mm=0.0)
            xs_pts.extend([rx0, rx1])
            ys_pts.extend([ry0, ry1])
            zs_pts.extend([rz0, rz1])
        elif st.kind == "plate" and pts:
            px0, px1, py0, py1, pz0, pz1 = _plate_stroke_aabb(st, _stroke_samples(st), pad_mm=0.0)
            xs_pts.extend([px0, px1])
            ys_pts.extend([py0, py1])
            zs_pts.extend([pz0, pz1])
        elif len(pts) >= 2 and has_explicit_section(st):
            px0, px1, py0, py1, pz0, pz1 = _explicit_section_aabb(st, _stroke_samples(st), pad_mm=0.0)
            xs_pts.extend([px0, px1])
            ys_pts.extend([py0, py1])
            zs_pts.extend([pz0, pz1])
        else:
            rx_m = max(float(st.radius_start), float(st.radius_end))
            ry_m = rx_m * max(1.0, float(st.flatten_y))
            rz_m = rx_m * max(1.0, float(st.flatten_z))
            for p in pts:
                xs_pts.extend([float(p[0]) - rx_m, float(p[0]) + rx_m])
                ys_pts.extend([float(p[1]) - ry_m, float(p[1]) + ry_m])
                zs_pts.extend([float(p[2]) - rz_m, float(p[2]) + rz_m])

    out_bounds: List[Tuple[float, float]] = []
    for pts_ax, b_len, h_len in zip((xs_pts, ys_pts, zs_pts), (bx, by, bz), half):
        if not pts_ax:
            out_bounds.append((-h_len, h_len))
            continue
        gmin, gmax = min(pts_ax), max(pts_ax)
        if gmin >= -h_len - 1.5 and gmax <= h_len + 1.5:
            out_bounds.append((-h_len, h_len))
        elif gmin >= -1.5 and gmax <= b_len + 1.5:
            out_bounds.append((0.0, b_len))
        else:
            span = max(b_len, (gmax - gmin) + 2.0)
            ctr = 0.5 * (gmin + gmax)
            out_bounds.append((ctr - 0.5 * span, ctr + 0.5 * span))
    return (out_bounds[0], out_bounds[1], out_bounds[2])


def compute_clip_envelope(
    spec: BionicSpec,
) -> Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]:
    """User envelope for hard clipping and the bbox_exceeded audit: always exactly `bounding_box_mm` in size.

    Position follows the FEM domain (explicit min/center, centered, bottom-origin or shifted). When the geometry is
    larger than the envelope the FEM domain grows, but the envelope must not: it stays bottom-origin or centered.
    """
    out: List[Tuple[float, float]] = []
    for (lo, hi), size in zip(compute_fem_domain_bounds(spec), spec.bounding_box_mm):
        b_len = max(float(size), 1.0)
        if (hi - lo) <= b_len + 1e-3:
            out.append((float(lo), float(hi)))
        elif lo >= -2.5:  # oversized geometry standing on the zero plane (1.5 mm tolerance + 1 mm domain margin)
            out.append((0.0, b_len))
        else:
            out.append((-0.5 * b_len, 0.5 * b_len))
    return (out[0], out[1], out[2])


def _is_pocket_cutout_stroke(st: OrganicStroke) -> bool:
    """Return True for wheel-well/pocket cutouts shelled inward before hollowing."""
    if st.kind != "cutout":
        return False
    name_l = st.name.lower()
    return any(k in name_l for k in ("nadkole", "wheel", "fender", "wneka", "wnęka", "kieszen", "pocket"))


_ARCH_NAME_RE = re.compile(
    r"(?:^|[^a-ząćęłńóśźż])(mikrodom|dom|domek|domy|house|pok[oó]j|[lł]azienk[a-ząćęłńóśźż]*|salon|pawilon|kopu[lł][a-ząćęłńóśźż]*|habitat|schron)(?:$|[^a-ząćęłńóśźż])"
)
_ARCH_ZONE_RE = re.compile(
    r"(?:^|[_\-\s])(room|bath|bathroom|living|salon|lazien\w*|pokoj|hall|kitchen)(?:$|[_\-\s0-9])"
)


def is_architectural_heuristic_only(spec: BionicSpec) -> bool:
    """Return True iff architectural dome mode would trigger solely from name/description/zone-name regex."""
    if spec.bionic.archetype == "bionic_architecture":
        return False
    if any(z.role == "room_cavity" for z in spec.zones):
        return False
    if any(st.kind != "cutout" for st in (spec.strokes or ())):
        return False
    text = f"{spec.project_name} {spec.description}".lower()
    if _ARCH_NAME_RE.search(text):
        return True
    return any(_ARCH_ZONE_RE.search(z.name.lower()) for z in spec.zones)


def is_architectural_or_room_spec(spec: BionicSpec) -> bool:
    """Detect whether the specification describes a Bionic House / Dome / Habitat / Room structure."""
    if spec.bionic.archetype == "bionic_architecture":
        return True
    if any(z.role == "room_cavity" for z in spec.zones):
        return True
    if any(st.kind != "cutout" for st in (spec.strokes or ())):
        return False
    return is_architectural_heuristic_only(spec)


def _polygon_2d_sdf(
    px: np.ndarray,
    py: np.ndarray,
    poly: List[Tuple[float, float]],
) -> np.ndarray:
    """Exact vectorized 2D signed distance [mm] to a closed polygon (negative inside)."""
    n_verts = len(poly)
    if n_verts < 3:
        return np.full_like(px, 1e6, dtype=np.float32)
    min_d2 = np.full_like(px, 1e18, dtype=np.float64)
    inside = np.zeros(px.shape, dtype=bool)
    px64 = px.astype(np.float64, copy=False)
    py64 = py.astype(np.float64, copy=False)

    for i in range(n_verts):
        x1, y1 = float(poly[i][0]), float(poly[i][1])
        x2, y2 = float(poly[(i + 1) % n_verts][0]), float(poly[(i + 1) % n_verts][1])
        ex, ey = x2 - x1, y2 - y1
        len2 = ex * ex + ey * ey
        if len2 > 1e-12:
            t = np.clip(((px64 - x1) * ex + (py64 - y1) * ey) / len2, 0.0, 1.0)
        else:
            t = 0.0
        dx = px64 - (x1 + t * ex)
        dy = py64 - (y1 + t * ey)
        min_d2 = np.minimum(min_d2, dx * dx + dy * dy)

        cond = (y1 > py64) != (y2 > py64)
        if np.any(cond):
            x_int = (x2 - x1) * (py64 - y1) / ((y2 - y1) if abs(y2 - y1) > 1e-12 else 1e-12) + x1
            inside ^= cond & (px64 < x_int)

    dist = np.sqrt(np.maximum(min_d2, 0.0))
    return np.where(inside, -dist, dist).astype(np.float32)


def zone_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    zone: FunctionalZone,
    use_hole: bool = False,
) -> np.ndarray:
    """Compute exact Signed Distance Field (in mm) for a FunctionalZone (negative inside)."""
    cx, cy, cz = zone.center
    dx = X - cx
    dy = Y - cy
    dz = Z - cz
    r = zone.hole_radius if (use_hole and zone.hole_radius > 0.05) else zone.radius
    half_h = zone.height * 0.5

    if zone.shape == "polygon" and getattr(zone, "polygon_xy", None) and len(zone.polygon_xy) >= 3:
        ia, ib, ic = POLYGON_AXES[zone.axis]
        d2d = _polygon_2d_sdf((X, Y, Z)[ia], (X, Y, Z)[ib], list(zone.polygon_xy))
        axial = np.abs((dx, dy, dz)[ic]) - half_h
        outside = np.sqrt(np.maximum(d2d, 0.0) ** 2 + np.maximum(axial, 0.0) ** 2)
        inside = np.minimum(np.maximum(d2d, axial), 0.0)
        return (outside + inside).astype(np.float32)

    if zone.shape == "sphere":
        return (np.sqrt(dx * dx + dy * dy + dz * dz) - r).astype(np.float32)

    if zone.shape == "ellipsoid":
        rx = max(float(r), 1.0)
        ry = max(float(zone.hole_radius) if (not use_hole and zone.hole_radius > 0.2) else rx, 1.0)
        rz = max(float(half_h), 1.0)
        k0 = np.sqrt((dx / rx) ** 2 + (dy / ry) ** 2 + (dz / rz) ** 2)
        k1 = np.sqrt((dx / (rx * rx)) ** 2 + (dy / (ry * ry)) ** 2 + (dz / (rz * rz)) ** 2)
        min_r = min(rx, ry, rz)
        return np.where(k1 > 1e-6, k0 * (k0 - 1.0) / np.maximum(k1, 1e-6), -min_r).astype(np.float32)

    if zone.shape == "dome":
        ry = zone.hole_radius if zone.hole_radius > 0.2 else r
        z_floor = cz - half_h
        z_rel = np.maximum(Z - z_floor, 0.0)
        h_total = max(zone.height, 10.0)
        ellipsoid = np.sqrt((dx / max(r, 1.0)) ** 2 + (dy / max(ry, 1.0)) ** 2 + (z_rel / h_total) ** 1.85) - 1.0
        dist_approx = ellipsoid * min(r, ry, h_total)
        floor_cut = z_floor - Z
        return np.maximum(dist_approx, floor_cut).astype(np.float32)

    if zone.shape == "box":
        ry = zone.hole_radius if (not use_hole and zone.hole_radius > 0.2) else r
        rnd = float(np.clip(getattr(zone, "rounded_mm", 0.0), 0.0, min(r, ry, half_h) * 0.85))
        qx = np.abs(dx) - max(0.5, r - rnd)
        qy = np.abs(dy) - max(0.5, ry - rnd)
        qz = np.abs(dz) - max(0.5, half_h - rnd)
        outside = np.sqrt(np.maximum(qx, 0.0) ** 2 + np.maximum(qy, 0.0) ** 2 + np.maximum(qz, 0.0) ** 2)
        inside = np.minimum(np.maximum(qx, np.maximum(qy, qz)), 0.0)
        return (outside + inside - rnd).astype(np.float32)

    if zone.role == "opening" and zone.axis in ("x", "y"):
        if zone.axis == "y":
            horiz = dx
            along = np.abs(dy) - half_h
        else:
            horiz = dy
            along = np.abs(dx) - half_h
        arch_z = dz
        radial = np.sqrt(horiz * horiz + (np.maximum(arch_z, 0.0)) ** 2) - r
        bottom_plane = (-r) - arch_z
        portal_2d = np.maximum(radial, bottom_plane)
        return np.maximum(portal_2d, along).astype(np.float32)

    if zone.axis == "x":
        radial = np.sqrt(dy * dy + dz * dz) - r
        axial = np.abs(dx) - half_h
    elif zone.axis == "y":
        radial = np.sqrt(dx * dx + dz * dz) - r
        axial = np.abs(dy) - half_h
    else:
        radial = np.sqrt(dx * dx + dy * dy) - r
        axial = np.abs(dz) - half_h

    outside = np.sqrt(np.maximum(radial, 0.0) ** 2 + np.maximum(axial, 0.0) ** 2)
    inside = np.minimum(np.maximum(radial, axial), 0.0)
    return (outside + inside).astype(np.float32)


def _smin(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    h = np.maximum(k - np.abs(a - b), 0.0) / max(k, 1e-4)
    return np.minimum(a, b) - h * h * k * 0.25


def _eval_segment_capsules(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    samples: List[Tuple[np.ndarray, float]],
    fy: float = 1.0,
    fz: float = 1.0,
    flare_end: bool = False,
) -> np.ndarray:
    """Evaluate smooth distance to a polyline of linearly tapered capsule/ellipsoid segments."""
    min_d = np.full_like(X, 1e6, dtype=np.float32)
    fy_c = max(float(fy), 0.04)
    fz_c = max(float(fz), 0.04)
    inv_fy = 1.0 / fy_c
    inv_fz = 1.0 / fz_c
    is_iso = abs(fy_c - 1.0) <= 1e-3 and abs(fz_c - 1.0) <= 1e-3
    min_scale = min(1.0, fy_c, fz_c)

    for idx in range(len(samples) - 1):
        a, ra = samples[idx]
        b, rb = samples[idx + 1]
        ab = b - a
        abx = float(ab[0])
        aby = float(ab[1]) * inv_fy
        abz = float(ab[2]) * inv_fz
        denom = abx * abx + aby * aby + abz * abz + 1e-6

        px = X - float(a[0])
        py = (Y - float(a[1])) * inv_fy
        pz = (Z - float(a[2])) * inv_fz

        h = np.clip((px * abx + py * aby + pz * abz) / denom, 0.0, 1.0)
        dx = px - abx * h
        dy = py - aby * h
        dz = pz - abz * h
        r_interp = float(ra) + (float(rb) - float(ra)) * h
        if flare_end and (idx == 0 or idx == len(samples) - 2):
            if idx == 0:
                r_interp = r_interp * (1.0 + 0.14 * ((1.0 - h) ** 2))
            else:
                r_interp = r_interp * (1.0 + 0.14 * (h ** 2))
        k0 = np.sqrt(dx * dx + dy * dy + dz * dz)
        if is_iso:
            d_seg = k0 - r_interp
        else:
            k1 = np.sqrt(dx * dx + (dy * inv_fy) ** 2 + (dz * inv_fz) ** 2)
            d_seg = np.where(k1 > 1e-6, k0 * (k0 - r_interp) / np.maximum(k1, 1e-6), -r_interp * min_scale)
        min_d = np.minimum(min_d, d_seg)
    return min_d


def _eval_oriented_elliptic_capsules(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    samples: List[Tuple[np.ndarray, float]],
    fy: float = 1.0,
    fz: float = 1.0,
    width_start: Optional[float] = None,
    width_end: Optional[float] = None,
    thickness_start: Optional[float] = None,
    thickness_end: Optional[float] = None,
    plane_normal: Optional[Tuple[float, float, float]] = None,
) -> np.ndarray:
    """Evaluate exact elliptic-section capsules with decoupled width/thickness in an oriented plane."""
    min_d = np.full_like(X, 1e6, dtype=np.float32)
    if len(samples) < 2:
        return min_d

    pts_s = [np.asarray(s[0], dtype=np.float32) for s in samples]
    seg_lens = [float(np.linalg.norm(pts_s[i + 1] - pts_s[i])) for i in range(len(pts_s) - 1)]
    cum_s = [0.0]
    for sl in seg_lens:
        cum_s.append(cum_s[-1] + sl)
    tot_s = max(cum_s[-1], 1e-6)

    n_pref: Optional[np.ndarray] = None
    if plane_normal is not None:
        nv = np.asarray(plane_normal, dtype=np.float32)
        nn = float(np.linalg.norm(nv))
        if nn > 1e-5:
            n_pref = nv / nn
    z_up = np.array([0.0, 0.0, 1.0], dtype=np.float32)

    for idx in range(len(samples) - 1):
        a, ra = pts_s[idx], float(samples[idx][1])
        b, rb = pts_s[idx + 1], float(samples[idx + 1][1])
        seg_len = seg_lens[idx]
        if seg_len < 1e-4:
            continue
        t_dir = (b - a) / seg_len
        ref_n = n_pref if n_pref is not None else z_up
        v_proj = ref_n - float(np.dot(ref_n, t_dir)) * t_dir
        v_norm = float(np.linalg.norm(v_proj))
        if v_norm > 1e-4:
            v_dir = (v_proj / v_norm).astype(np.float32)
        else:
            alt = np.array([1.0, 0.0, 0.0], dtype=np.float32) if abs(float(t_dir[2])) > 0.94 else z_up
            v_dir = np.cross(t_dir, alt)
            v_dir = (v_dir / max(float(np.linalg.norm(v_dir)), 1e-5)).astype(np.float32)
        u_dir = np.cross(v_dir, t_dir)
        u_dir = (u_dir / max(float(np.linalg.norm(u_dir)), 1e-5)).astype(np.float32)

        px = X - float(a[0])
        py = Y - float(a[1])
        pz = Z - float(a[2])
        proj_t = px * float(t_dir[0]) + py * float(t_dir[1]) + pz * float(t_dir[2])
        h = np.clip(proj_t / seg_len, 0.0, 1.0)
        dt = np.maximum(-proj_t, np.maximum(proj_t - seg_len, 0.0))
        u_signed = px * float(u_dir[0]) + py * float(u_dir[1]) + pz * float(u_dir[2])
        v_signed = px * float(v_dir[0]) + py * float(v_dir[1]) + pz * float(v_dir[2])

        f0 = cum_s[idx] / tot_s
        f1 = cum_s[idx + 1] / tot_s
        f_glob = f0 + (f1 - f0) * h
        r_interp = ra + (rb - ra) * h

        if width_start is not None or width_end is not None:
            w0 = float(width_start if width_start is not None else width_end)
            w1 = float(width_end if width_end is not None else width_start)
            half_w = np.maximum(0.5 * (w0 + (w1 - w0) * f_glob), 0.25)
        else:
            half_w = np.maximum(r_interp * max(0.04, float(fy)), 0.25)

        if thickness_start is not None or thickness_end is not None:
            t0 = float(thickness_start if thickness_start is not None else thickness_end)
            t1 = float(thickness_end if thickness_end is not None else thickness_start)
            half_t = np.maximum(0.5 * (t0 + (t1 - t0) * f_glob), 0.25)
        else:
            half_t = np.maximum(r_interp * max(0.04, float(fz)), 0.25)

        c_cap = np.minimum(half_w, half_t)
        k0 = np.sqrt((u_signed / half_w) ** 2 + (v_signed / half_t) ** 2 + (dt / c_cap) ** 2)
        k1 = np.sqrt((u_signed / (half_w * half_w)) ** 2 + (v_signed / (half_t * half_t)) ** 2 + (dt / (c_cap * c_cap)) ** 2)
        d_seg = np.where(k1 > 1e-6, k0 * (k0 - 1.0) / np.maximum(k1, 1e-6), -c_cap)
        min_d = np.minimum(min_d, d_seg.astype(np.float32))
    return min_d


CURL_BAND = 3.6                                                      # a turned edge begins this many of its own rises before the edge


def round_plan(across: np.ndarray, to_end: np.ndarray, half_w: np.ndarray, corner: np.ndarray) -> np.ndarray:
    """Distance to the outline of a plate with round corners seen from above, negative inside [mm]; `to_end`: distance from its end, negative beyond it."""
    x, y = across - (half_w - corner), corner - to_end
    return np.sqrt(np.maximum(x, 0.0) ** 2 + np.maximum(y, 0.0) ** 2) + np.minimum(np.maximum(x, y), 0.0) - corner


def edge_curl(across: np.ndarray, to_end: np.ndarray, half_w: np.ndarray, corner: np.ndarray, rise: float) -> Tuple[np.ndarray, np.ndarray]:
    """(how far the middle of a plate with a turned edge leaves its plane, slope there) [mm]."""
    band = CURL_BAND * abs(rise)
    near = np.clip(-round_plan(across, to_end, half_w, np.minimum(np.maximum(corner, 1.15 * band), half_w)), 0.0, band)
    x = 1.0 - near / band
    return rise * x * x, 2.0 * abs(rise) / band * x


def _eval_segment_plates_with_top(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    samples: List[Tuple[np.ndarray, float]],
    fy: float = 1.0,
    fz: float = 1.0,
    allow_dish: bool = True,
    flat_top: bool = False,
    foot_pad_mm: float = 4.0,
    width_start: Optional[float] = None,
    width_end: Optional[float] = None,
    thickness_start: Optional[float] = None,
    thickness_end: Optional[float] = None,
    plane_normal: Optional[Tuple[float, float, float]] = None,
    corner_mm: float = 0.0,
    edge_curl_mm: float = 0.0,
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """Evaluate smooth beveled lofted plate along a sampled 3D curve, optionally returning flat-top ceiling SDF."""
    min_d: Optional[np.ndarray] = None
    best_d_top: Optional[np.ndarray] = None
    best_in_fp: Optional[np.ndarray] = None
    z_up = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    mean_y = float(np.mean([float(pt[0][1]) for pt in samples])) if samples else 0.0
    prev_u: Optional[np.ndarray] = None
    prev_v_world: Optional[np.ndarray] = None
    check_cancelled()

    seg_lens = [float(np.linalg.norm(samples[i + 1][0] - samples[i][0])) for i in range(max(0, len(samples) - 1))]
    cum_s = [0.0]
    for sl in seg_lens:
        cum_s.append(cum_s[-1] + sl)
    tot_s = max(cum_s[-1], 1e-6)
    n_pref: Optional[np.ndarray] = None
    if plane_normal is not None:
        nv = np.asarray(plane_normal, dtype=np.float32)
        nn = float(np.linalg.norm(nv))
        if nn > 1e-5:
            n_pref = nv / nn
    exact_t = thickness_start is not None or thickness_end is not None

    for idx in range(len(samples) - 1):
        check_cancelled()
        a, ra = samples[idx]
        b, rb = samples[idx + 1]
        ab = b - a
        seg_len = float(np.linalg.norm(ab))
        if seg_len < 1e-4:
            continue
        t_dir = ab / seg_len
        if n_pref is not None:
            v_proj = n_pref - float(np.dot(n_pref, t_dir)) * t_dir
            v_norm = float(np.linalg.norm(v_proj))
            if v_norm > 1e-4:
                v_dir = (v_proj / v_norm).astype(np.float32)
                u_dir = np.cross(v_dir, t_dir)
                u_dir = (u_dir / max(float(np.linalg.norm(u_dir)), 1e-5)).astype(np.float32)
            else:
                alt = np.array([1.0, 0.0, 0.0], dtype=np.float32) if abs(float(t_dir[2])) > 0.94 else z_up
                u_dir = np.cross(alt, t_dir)
                u_dir = (u_dir / max(float(np.linalg.norm(u_dir)), 1e-5)).astype(np.float32)
                v_dir = np.cross(t_dir, u_dir)
                v_dir = (v_dir / max(float(np.linalg.norm(v_dir)), 1e-5)).astype(np.float32)
        else:
            if prev_u is None:
                if abs(float(t_dir[2])) > 0.94:
                    u_dir = np.array([1.0, 0.0, 0.0], dtype=np.float32)
                else:
                    u_dir = np.cross(z_up, t_dir)
                    u_dir = u_dir / max(float(np.linalg.norm(u_dir)), 1e-5)
                    if abs(float(u_dir[0])) > 0.1 and float(u_dir[0]) < 0.0:
                        u_dir = -u_dir
            else:
                u_proj = prev_u - float(np.dot(prev_u, t_dir)) * t_dir
                u_norm = float(np.linalg.norm(u_proj))
                if u_norm > 1e-4:
                    u_dir = (u_proj / u_norm).astype(np.float32)
                else:
                    ref = np.array([1.0, 0.0, 0.0], dtype=np.float32) if abs(float(t_dir[2])) > 0.94 else z_up
                    u_dir = np.cross(ref, t_dir)
                    u_dir = (u_dir / max(float(np.linalg.norm(u_dir)), 1e-5)).astype(np.float32)
                    if float(np.dot(u_dir, prev_u)) < 0.0:
                        u_dir = -u_dir
            v_dir = np.cross(t_dir, u_dir)
            v_dir = (v_dir / max(float(np.linalg.norm(v_dir)), 1e-5)).astype(np.float32)
        prev_u = u_dir

        px = X - float(a[0])
        py = Y - float(a[1])
        pz = Z - float(a[2])

        proj_t = px * float(t_dir[0]) + py * float(t_dir[1]) + pz * float(t_dir[2])
        h = np.clip(proj_t / seg_len, 0.0, 1.0)
        dt = np.maximum(-proj_t, np.maximum(proj_t - seg_len, 0.0))

        u_signed = px * float(u_dir[0]) + py * float(u_dir[1]) + pz * float(u_dir[2])
        v_signed = px * float(v_dir[0]) + py * float(v_dir[1]) + pz * float(v_dir[2])

        f0 = cum_s[idx] / tot_s
        f1 = cum_s[idx + 1] / tot_s
        f_glob = f0 + (f1 - f0) * h
        r_interp = float(ra) + (float(rb) - float(ra)) * h
        if width_start is not None or width_end is not None:
            w0 = float(width_start if width_start is not None else width_end)
            w1 = float(width_end if width_end is not None else width_start)
            half_w = 0.5 * (w0 + (w1 - w0) * f_glob)
        else:
            half_w = r_interp * max(0.04, float(fy))
        if thickness_start is not None or thickness_end is not None:
            t0 = float(thickness_start if thickness_start is not None else thickness_end)
            t1 = float(thickness_end if thickness_end is not None else thickness_start)
            half_t = 0.5 * (t0 + (t1 - t0) * f_glob)
        else:
            half_t = r_interp * max(0.04, float(fz))

        if corner_mm > 0.0:                                          # round corners of both ends, seen from above the plate
            rc = np.minimum(np.minimum(float(corner_mm), half_w), 0.5 * tot_s)
            to_end = np.minimum(f_glob, 1.0 - f_glob) * tot_s
            half_w = half_w - rc + np.sqrt(np.maximum(rc * rc - np.maximum(rc - to_end, 0.0) ** 2, 0.0))
        u_norm = np.clip(u_signed / np.maximum(half_w, 1.0), -1.15, 1.15)
        if allow_dish and not flat_top:
            dish_amp = np.where(half_w > half_t * 2.4, np.minimum(half_t * 0.42, half_w * 0.055), 0.0)
        else:
            dish_amp = 0.0
        if prev_v_world is not None:
            v_orient = 1.0 if float(np.dot(v_dir, prev_v_world)) >= 0.0 else -1.0
        elif abs(float(v_dir[2])) >= abs(float(v_dir[1])):
            cup_up = 1.0 if abs(float(t_dir[1])) > abs(float(t_dir[0])) else -1.0
            v_orient = cup_up if float(v_dir[2]) > 0.0 else -cup_up
        else:
            toward_front = -1.0 if mean_y >= 0.0 else 1.0
            v_orient = toward_front if float(v_dir[1]) >= 0.0 else -toward_front
        prev_v_world = v_dir * float(v_orient)

        du = np.abs(u_signed)
        rise = v_orient * dish_amp * (u_norm * u_norm - 0.25)
        soft_edge = bool(edge_curl_mm)                               # a flat top stays flat: only its outline gets smooth
        if soft_edge:                                                # towards plane_normal, or upwards, when it is positive
            first, last = idx == 0, idx == len(samples) - 2
            beyond = np.where(proj_t < 0.0, proj_t, np.maximum(proj_t - seg_len, 0.0))
            ends = np.where(beyond < 0.0, beyond if first else 0.0, beyond if last else 0.0)
            dt = np.abs(beyond - ends)
            along = f_glob * tot_s + ends
            to_end = np.minimum(along, tot_s - along) + half_t
            full_w = half_w if corner_mm <= 0.0 else half_w + rc - np.sqrt(np.maximum(rc * rc - np.maximum(rc - np.minimum(f_glob, 1.0 - f_glob) * tot_s, 0.0) ** 2, 0.0))
            corner = np.minimum(np.minimum(max(float(corner_mm), 1.0), full_w), 0.5 * tot_s)
            side = round_plan(np.abs(u_signed), to_end, full_w, corner)
            if not flat_top:
                bow, slope = edge_curl(np.abs(u_signed), to_end, full_w, corner, float(edge_curl_mm) * (1.0 if float(np.dot(v_dir, n_pref if n_pref is not None else z_up)) >= 0.0 else -1.0))
                rise = rise + bow
                half_t = half_t * np.sqrt(1.0 + slope * slope)       # as thick across the turned edge as elsewhere
        dv = np.abs(v_signed - rise)
        bevel = np.minimum(full_w, half_t) * 0.92 if soft_edge else np.minimum(half_w, half_t) * 0.62      # as round at the very end as along the sides

        qx = side + bevel if soft_edge else du - np.maximum(0.25, half_w - bevel)
        qy = dv - np.maximum(0.25, half_t - bevel)
        d_seg = np.sqrt(np.maximum(qx, 0.0) ** 2 + np.maximum(qy, 0.0) ** 2 + dt * dt) + np.minimum(np.maximum(qx, qy), 0.0) - bevel
        d_seg32 = d_seg.astype(np.float32)

        if flat_top:
            if abs(float(v_dir[2])) >= 1e-4:
                v_up = v_dir if float(v_dir[2]) >= 0.0 else -v_dir
            else:
                v_up = v_dir * float(v_orient)
            mid = 0.5 * (a + b)
            v_up_signed = (
                (X - float(mid[0])) * float(v_up[0])
                + (Y - float(mid[1])) * float(v_up[1])
                + (Z - float(mid[2])) * float(v_up[2])
            )
            d_top_seg = (v_up_signed - half_t).astype(np.float32)
            d_seg32 = np.maximum(d_seg32, d_top_seg)
            in_fp_seg = (du <= (half_w + foot_pad_mm)) & (dt <= foot_pad_mm) & (v_up_signed >= -half_t * 1.5)
            top_band_lim = np.minimum(half_t * 2.0, max(2.5, float(foot_pad_mm)))
            in_band_seg = in_fp_seg & (d_top_seg <= top_band_lim)
            if min_d is None:
                min_d = d_seg32
                best_d_top = d_top_seg
                best_in_fp = in_band_seg
            else:
                is_better = d_seg32 < min_d
                min_d = np.minimum(min_d, d_seg32)
                best_d_top = np.where(is_better, d_top_seg, best_d_top)
                best_in_fp = np.where(is_better, in_band_seg, best_in_fp)
        else:
            if min_d is None:
                min_d = d_seg32
            elif exact_t:
                # a smooth union of overlapping segments swells the plate; the sampled path has no sharp bends to smooth
                min_d = np.minimum(min_d, d_seg32)
            else:
                seg_k = max(1.6, min(float(ra), float(rb)) * max(0.04, float(fz)) * 0.65)
                min_d = _smin(min_d, d_seg32, seg_k)

    if min_d is None:
        return np.full_like(X, 1e6, dtype=np.float32), None
    ceil_d = (
        np.where(best_in_fp, best_d_top, np.float32(1e6)).astype(np.float32)
        if (flat_top and best_d_top is not None and best_in_fp is not None)
        else None
    )
    return min_d, ceil_d


def _eval_segment_plates(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    samples: List[Tuple[np.ndarray, float]],
    fy: float = 1.0,
    fz: float = 1.0,
    allow_dish: bool = True,
    flat_top: bool = False,
    width_start: Optional[float] = None,
    width_end: Optional[float] = None,
    thickness_start: Optional[float] = None,
    thickness_end: Optional[float] = None,
    plane_normal: Optional[Tuple[float, float, float]] = None,
    corner_mm: float = 0.0,
    edge_curl_mm: float = 0.0,
) -> np.ndarray:
    """Evaluate smooth beveled, subtly contoured lofted plate along a sampled 3D curve."""
    d_plate, _ = _eval_segment_plates_with_top(
        X, Y, Z, samples, fy=fy, fz=fz, allow_dish=allow_dish, flat_top=flat_top,
        width_start=width_start, width_end=width_end,
        thickness_start=thickness_start, thickness_end=thickness_end,
        plane_normal=plane_normal, corner_mm=corner_mm, edge_curl_mm=edge_curl_mm,
    )
    return d_plate


def _stroke_samples(stroke: OrganicStroke) -> List[Tuple[np.ndarray, float]]:
    """Sample polyline/Catmull-Rom control points for an OrganicStroke (fast 2-pt path when straight)."""
    if stroke.kind in ("ring", "shell", "wall"):
        return []
    pts = stroke.points if stroke.points else [(0.0, 0.0, 0.0), (20.0, 0.0, 0.0)]
    if len(pts) == 1:
        return [(np.array(pts[0], dtype=np.float32), float(stroke.radius_start))]
    arr = np.array(pts, dtype=np.float32)
    if len(arr) == 2:
        return [(arr[0], float(stroke.radius_start)), (arr[1], float(stroke.radius_end))]

    samples: List[Tuple[np.ndarray, float]] = []
    n_seg = len(arr) - 1
    for i in range(n_seg):
        p0 = arr[max(0, i - 1)]
        p1 = arr[i]
        p2 = arr[i + 1]
        p3 = arr[min(len(arr) - 1, i + 2)]
        t_vals = np.linspace(0.0, 1.0, 8, endpoint=(i == n_seg - 1), dtype=np.float32)
        for t in t_vals:
            t2 = t * t
            t3 = t2 * t
            pt = 0.5 * (
                (2.0 * p1)
                + (-p0 + p2) * t
                + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2
                + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3
            )
            u = (i + t) / max(n_seg, 1)
            rad = float((1.0 - u) * stroke.radius_start + u * stroke.radius_end)
            samples.append((pt, rad))
    return samples


def has_explicit_section(stroke: OrganicStroke) -> bool:
    """True when the cross-section is given by width / thickness / plane_normal, not only by radius x flatten."""
    return any(
        getattr(stroke, key, None) is not None
        for key in ("width_start", "width_end", "thickness_start", "thickness_end", "plane_normal")
    )


def _plate_half_max(pl: OrganicStroke) -> Tuple[float, float]:
    """(largest half width, largest half thickness) [mm]: the explicit dimensions when given, else radius x flatten."""
    r = max(float(pl.radius_start), float(pl.radius_end))
    w = [0.5 * float(v) for v in (pl.width_start, pl.width_end) if v is not None]
    t = [0.5 * float(v) for v in (pl.thickness_start, pl.thickness_end) if v is not None]
    return (max(w) if w else r * float(pl.flatten_y)), (max(t) if t else r * float(pl.flatten_z))


def inset_explicit_plate(pl: OrganicStroke, rim_mm: float, thicken: float = 1.0) -> Dict[str, float]:
    """Field updates that move the long edges of a plate inward by `rim_mm`; empty when its width comes from the radius."""
    upd: Dict[str, float] = {}
    for key in ("width_start", "width_end"):
        if getattr(pl, key, None) is not None:
            upd[key] = max(2.0, float(getattr(pl, key)) - 2.0 * rim_mm)
    for key in ("thickness_start", "thickness_end"):
        if getattr(pl, key, None) is not None:
            upd[key] = float(getattr(pl, key)) * thicken
    return upd


def _explicit_section_aabb(
    stroke: OrganicStroke,
    samples: List[Tuple[np.ndarray, float]],
    pad_mm: float,
) -> Tuple[float, float, float, float, float, float]:
    """World AABB of a spine / plate / cutout with an explicit section (same frames as the SDF evaluators)."""
    pts = np.asarray([s[0] for s in samples], dtype=np.float64)
    rad = np.asarray([float(s[1]) for s in samples], dtype=np.float64)
    seg = np.diff(pts, axis=0)
    lens = np.linalg.norm(seg, axis=1)
    frac = np.concatenate([[0.0], np.cumsum(lens)]) / max(float(lens.sum()), 1e-6)

    def half(a: Optional[float], b: Optional[float], flatten: float) -> np.ndarray:
        if a is None and b is None:
            return np.maximum(rad * max(0.04, float(flatten)), 0.25)
        v0, v1 = float(a if a is not None else b), float(b if b is not None else a)
        return np.maximum(0.5 * (v0 + (v1 - v0) * frac), 0.25)

    hw = half(stroke.width_start, stroke.width_end, stroke.flatten_y)
    ht = half(stroke.thickness_start, stroke.thickness_end, stroke.flatten_z)
    n = np.asarray(stroke.plane_normal if stroke.plane_normal is not None else (0.0, 0.0, 1.0), dtype=np.float64)
    n_len = float(np.linalg.norm(n))
    n = n / n_len if n_len > 1e-5 else np.array([0.0, 0.0, 1.0])
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for i in range(len(seg)):
        if lens[i] < 1e-4:
            continue
        t = seg[i] / lens[i]
        w, th = float(max(hw[i], hw[i + 1])), float(max(ht[i], ht[i + 1]))
        v = n - float(n @ t) * t
        v_len = float(np.linalg.norm(v))
        # A plate without plane_normal carries its frame along the path; near the normal any frame is possible: use a ball
        if v_len <= 0.35 or (stroke.kind == "plate" and stroke.plane_normal is None and abs(float(t[2])) > 1e-3):
            ext = np.full(3, math.hypot(w, th))
        else:
            v = v / v_len
            ext = np.abs(np.cross(v, t)) * w + np.abs(v) * th + np.abs(t) * min(w, th)
        if stroke.kind == "plate":
            ext = ext + 0.45 * th + 1.2 * abs(float(getattr(stroke, "edge_curl_mm", None) or 0.0))     # dished plates bow by up to 0.42 of the half thickness
        for p in (pts[i], pts[i + 1]):
            lo, hi = np.minimum(lo, p - ext), np.maximum(hi, p + ext)
    if not np.all(np.isfinite(lo)):
        r = float(max(hw.max(), ht.max()))
        lo, hi = pts.min(0) - r, pts.max(0) + r
    lo, hi = lo - pad_mm, hi + pad_mm
    return (float(lo[0]), float(hi[0]), float(lo[1]), float(hi[1]), float(lo[2]), float(hi[2]))


def _plate_stroke_aabb(
    stroke: OrganicStroke,
    samples: List[Tuple[np.ndarray, float]],
    pad_mm: float = 4.0,
) -> Tuple[float, float, float, float, float, float]:
    """Compute tight anisotropic world AABB for a `plate` stroke using its local (t_hat, u_perp, v_up) frame."""
    if len(samples) >= 2 and has_explicit_section(stroke):
        return _explicit_section_aabb(stroke, samples, pad_mm)
    fy = max(0.04, float(stroke.flatten_y))
    fz = max(0.04, float(stroke.flatten_z))
    pts = stroke.points if stroke.points else [(0.0, 0.0, 0.0), (20.0, 0.0, 0.0)]
    if len(samples) < 2:
        p0 = samples[0][0] if samples else np.array(pts[0], dtype=np.float32)
        r0 = float(samples[0][1]) if samples else float(stroke.radius_start)
        ex0 = r0 * 1.06 + pad_mm
        ey0 = r0 * fy * 1.06 + pad_mm
        ez0 = r0 * fz * 1.06 + pad_mm
        return (
            float(p0[0]) - ex0,
            float(p0[0]) + ex0,
            float(p0[1]) - ey0,
            float(p0[1]) + ey0,
            float(p0[2]) - ez0,
            float(p0[2]) + ez0,
        )

    z_up = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    prev_u: Optional[np.ndarray] = None
    xs_b: List[float] = []
    ys_b: List[float] = []
    zs_b: List[float] = []

    for idx in range(len(samples) - 1):
        a, ra = samples[idx]
        b, rb = samples[idx + 1]
        ab = b - a
        seg_len = float(np.linalg.norm(ab))
        if seg_len < 1e-4:
            continue
        t_hat = ab / seg_len
        if prev_u is None:
            if abs(float(t_hat[2])) > 0.94:
                u_perp = np.array([1.0, 0.0, 0.0], dtype=np.float32)
            else:
                u_perp = np.cross(z_up, t_hat)
                u_perp = u_perp / max(float(np.linalg.norm(u_perp)), 1e-5)
                if abs(float(u_perp[0])) > 0.1 and float(u_perp[0]) < 0.0:
                    u_perp = -u_perp
        else:
            u_proj = prev_u - float(np.dot(prev_u, t_hat)) * t_hat
            u_norm = float(np.linalg.norm(u_proj))
            if u_norm > 1e-4:
                u_perp = (u_proj / u_norm).astype(np.float32)
            else:
                ref = np.array([1.0, 0.0, 0.0], dtype=np.float32) if abs(float(t_hat[2])) > 0.94 else z_up
                u_perp = np.cross(ref, t_hat)
                u_perp = (u_perp / max(float(np.linalg.norm(u_perp)), 1e-5)).astype(np.float32)
                if float(np.dot(u_perp, prev_u)) < 0.0:
                    u_perp = -u_perp
        v_up = np.cross(t_hat, u_perp)
        v_up = (v_up / max(float(np.linalg.norm(v_up)), 1e-5)).astype(np.float32)
        prev_u = u_perp

        ux, uy, uz = abs(float(u_perp[0])), abs(float(u_perp[1])), abs(float(u_perp[2]))
        vx, vy, vz = abs(float(v_up[0])), abs(float(v_up[1])), abs(float(v_up[2]))
        for pt, rad in ((a, ra), (b, rb)):
            half_w = float(rad) * fy
            half_t = float(rad) * fz
            ex = ux * half_w + vx * half_t + pad_mm
            ey = uy * half_w + vy * half_t + pad_mm
            ez = uz * half_w + vz * half_t + pad_mm
            xs_b.extend([float(pt[0]) - ex, float(pt[0]) + ex])
            ys_b.extend([float(pt[1]) - ey, float(pt[1]) + ey])
            zs_b.extend([float(pt[2]) - ez, float(pt[2]) + ez])

    if not xs_b:
        pts_arr = np.asarray([s[0] for s in samples], dtype=np.float32)
        r_max = max(float(s[1]) for s in samples)
        return (
            float(pts_arr[:, 0].min()) - r_max - pad_mm,
            float(pts_arr[:, 0].max()) + r_max + pad_mm,
            float(pts_arr[:, 1].min()) - r_max * fy - pad_mm,
            float(pts_arr[:, 1].max()) + r_max * fy + pad_mm,
            float(pts_arr[:, 2].min()) - r_max * fz - pad_mm,
            float(pts_arr[:, 2].max()) + r_max * fz + pad_mm,
        )
    return (min(xs_b), max(xs_b), min(ys_b), max(ys_b), min(zs_b), max(zs_b))


def _ring_stroke_aabb(
    stroke: OrganicStroke,
    pad_mm: float = 0.0,
) -> Tuple[float, float, float, float, float, float]:
    """Compute tight world AABB for a ring stroke in its local plane rather than inflating all axes isotropically."""
    pts = stroke.points if stroke.points else [(0.0, 0.0, 0.0), (0.0, 0.0, 1.0)]
    cx, cy, cz = float(pts[0][0]), float(pts[0][1]), float(pts[0][2])
    if len(pts) >= 2:
        nx_v, ny_v, nz_v = float(pts[1][0]), float(pts[1][1]), float(pts[1][2])
        n_norm = math.sqrt(nx_v * nx_v + ny_v * ny_v + nz_v * nz_v)
        if n_norm > 1e-6:
            nx_v, ny_v, nz_v = nx_v / n_norm, ny_v / n_norm, nz_v / n_norm
        else:
            nx_v, ny_v, nz_v = 0.0, 0.0, 1.0
    else:
        nx_v, ny_v, nz_v = 0.0, 0.0, 1.0

    R = float(stroke.radius_start)
    r = float(stroke.radius_end)
    fy = max(0.04, float(stroke.flatten_y))
    fz = max(0.04, float(stroke.flatten_z))
    r_inplane = R + r * max(1.0, fy)
    r_axial = r * fz

    ext_x = (r_inplane * math.sqrt(max(0.0, 1.0 - nx_v * nx_v)) + r_axial * abs(nx_v)) * 1.06 + pad_mm
    ext_y = (r_inplane * math.sqrt(max(0.0, 1.0 - ny_v * ny_v)) + r_axial * abs(ny_v)) * 1.06 + pad_mm
    ext_z = (r_inplane * math.sqrt(max(0.0, 1.0 - nz_v * nz_v)) + r_axial * abs(nz_v)) * 1.06 + pad_mm
    return (cx - ext_x, cx + ext_x, cy - ext_y, cy + ext_y, cz - ext_z, cz + ext_z)


@lru_cache(maxsize=16)
def _shell_edge_distance(mask: bytes, shape: Tuple[int, int]) -> Tuple[int, np.ndarray]:
    """Plan distance to the smooth outline of the filled cells, in cells, negative inside: (samples per cell, raster).

    The outline runs through the outermost filled cells. On a coarse height grid it is a staircase, so it is smoothed along
    its own length (without shrinking) and measured exactly: a blurred raster left notches in the corners and scallops on the edge.
    """
    from scipy.ndimage import gaussian_filter1d
    from scipy.spatial import cKDTree
    from skimage.draw import polygon as fill_polygon
    from skimage.measure import find_contours

    valid = np.frombuffer(mask, dtype=bool).reshape(shape)
    fine = int(np.clip(np.sqrt(4.0e5 / valid.size), 1, 8))
    size = tuple((n - 1) * fine + 1 for n in shape)
    inside = np.zeros(size, dtype=np.int32)
    edge = []
    for line in find_contours(np.pad(valid, 1).astype(np.float64), 0.98):
        line = line[:-1] - 1.0
        arc = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(line, axis=0, append=line[:1]), axis=1))])
        n = max(12, int(np.ceil(arc[-1] * 4.0)))
        even = np.stack([np.interp(np.arange(n) * arc[-1] / n, arc, np.append(line[:, k], line[0, k])) for k in (0, 1)], axis=1)
        width = min(1.25 * n / arc[-1], n / 12.0)
        soft = gaussian_filter1d(even, width, axis=0, mode="wrap")
        soft = 2.0 * soft - gaussian_filter1d(soft, width, axis=0, mode="wrap")
        r, c = fill_polygon(soft[:, 0] * fine, soft[:, 1] * fine, size)
        inside[r, c] ^= 1                                                     # an opening lies inside the outline
        dense = np.stack([np.interp(np.arange(4 * n) / 4.0, np.arange(n + 1), np.append(soft[:, k], soft[0, k])) for k in (0, 1)], axis=1)
        edge.append(dense)
    if not edge:
        return 1, np.where(valid, 0.0, distance_transform_edt(~valid))
    at = np.stack(np.meshgrid(*(np.arange(n) / fine for n in size), indexing="ij"), axis=-1).reshape(-1, 2)
    far = cKDTree(np.concatenate(edge)).query(at)[0].reshape(size)
    return fine, np.where(inside == 1, -far, far)


def _eval_shell_stroke_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    stroke: OrganicStroke,
) -> np.ndarray:
    """Evaluate smooth mid-surface heightfield shell SDF: |z - z_mid(x,y)| * cos(slope) - t/2."""
    sd = getattr(stroke, "shell_data", None) or {}
    grid = sd.get("grid") or {}
    x0 = float(grid.get("x0_mm", 0.0))
    y0 = float(grid.get("y0_mm", 0.0))
    h_mm = max(float(grid.get("h_mm", 1.0)), 1e-4)
    z_raw = sd.get("z_mid_mm")
    if not z_raw:
        return np.full_like(X, 1e6, dtype=np.float32)

    z_arr = np.array([[np.nan if v is None else float(v) for v in row] for row in z_raw], dtype=np.float64)
    nx_g, ny_g = z_arr.shape
    t_mm = float(sd.get("thickness_mm") or getattr(stroke, "thickness_start", None) or (2.0 * float(stroke.radius_start) * max(0.04, float(stroke.flatten_z))))
    half_t = 0.5 * max(t_mm, 0.2)

    valid = np.isfinite(z_arr)
    if not np.any(valid):
        return np.full_like(X, 1e6, dtype=np.float32)

    dist_out_cells, nearest_idx = distance_transform_edt(~valid, return_indices=True)
    z_filled = z_arr[nearest_idx[0], nearest_idx[1]]
    fine, dist_out_mm = 1, dist_out_cells * h_mm
    if not valid.all():
        fine, dist_out_mm = _shell_edge_distance(valid.tobytes(), valid.shape)
        dist_out_mm = dist_out_mm * h_mm

    gx, gy = np.gradient(z_filled, h_mm)
    cos_slope = 1.0 / np.sqrt(1.0 + gx * gx + gy * gy)

    ix = (X.astype(np.float64) - x0) / h_mm
    iy = (Y.astype(np.float64) - y0) / h_mm
    coords = np.array([ix.ravel(), iy.ravel()])

    z_xy = map_coordinates(z_filled, coords, order=1, mode="nearest").reshape(X.shape)
    cos_xy = map_coordinates(cos_slope, coords, order=1, mode="nearest").reshape(X.shape)
    dout_xy = map_coordinates(dist_out_mm, coords * fine, order=1, mode="nearest").reshape(X.shape)
    x_hi = x0 + (nx_g - 1) * h_mm
    y_hi = y0 + (ny_g - 1) * h_mm
    dx_box = np.maximum(0.0, np.maximum(x0 - X, X - x_hi))
    dy_box = np.maximum(0.0, np.maximum(y0 - Y, Y - y_hi))
    dout_xy = np.maximum(dout_xy, np.hypot(dx_box, dy_box))

    d_normal = np.abs(Z.astype(np.float64) - z_xy) * cos_xy - half_t
    d_plan = np.maximum(dout_xy, 0.0)
    outside = np.sqrt(d_plan * d_plan + np.maximum(d_normal, 0.0) ** 2)
    return np.where(d_plan > 1e-4, outside, d_normal).astype(np.float32)


def _eval_wall_stroke_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    stroke: OrganicStroke,
) -> np.ndarray:
    """Evaluate planar wall/panel SDF with polygon or raster mask openings extruded along plane normal."""
    wd = getattr(stroke, "wall_data", None) or {}
    origin = np.asarray(wd.get("origin_mm", (0.0, 0.0, 0.0)), dtype=np.float64)
    u_ax = np.asarray(wd.get("u", (1.0, 0.0, 0.0)), dtype=np.float64)
    v_ax = np.asarray(wd.get("v", (0.0, 0.0, 1.0)), dtype=np.float64)
    u_ax = u_ax / max(float(np.linalg.norm(u_ax)), 1e-9)
    v_ax = v_ax - float(np.dot(v_ax, u_ax)) * u_ax
    v_ax = v_ax / max(float(np.linalg.norm(v_ax)), 1e-9)
    n_ax = np.asarray(wd.get("n", np.cross(u_ax, v_ax)), dtype=np.float64)
    n_ax = n_ax / max(float(np.linalg.norm(n_ax)), 1e-9)

    t_mm = float(wd.get("thickness_mm") or getattr(stroke, "thickness_start", None) or (2.0 * float(stroke.radius_start) * max(0.04, float(stroke.flatten_z))))
    half_t = 0.5 * max(t_mm, 0.2)

    rx = X.astype(np.float64) - origin[0]
    ry = Y.astype(np.float64) - origin[1]
    rz = Z.astype(np.float64) - origin[2]
    U = rx * u_ax[0] + ry * u_ax[1] + rz * u_ax[2]
    V = rx * v_ax[0] + ry * v_ax[1] + rz * v_ax[2]
    N = rx * n_ax[0] + ry * n_ax[1] + rz * n_ax[2]

    d2d: Optional[np.ndarray] = None
    outline = wd.get("outline_uv_mm")
    if outline and len(outline) >= 3:
        d2d = _polygon_2d_sdf(U, V, [(float(p[0]), float(p[1])) for p in outline]).astype(np.float64)

    mask_raw = wd.get("mask")
    if mask_raw is not None:
        m_arr = np.asarray(mask_raw, dtype=bool)
        if m_arr.ndim == 2 and m_arr.size > 0:
            cell_mm = max(float(wd.get("cell_mm", 2.0)), 1e-4)
            uv_min = wd.get("uv_min_mm", (0.0, 0.0))
            u0, v0 = float(uv_min[0]), float(uv_min[1])
            nu_m, nv_m = m_arr.shape
            d_in = distance_transform_edt(m_arr) * cell_mm
            d_out = distance_transform_edt(~m_arr) * cell_mm
            d_mask = np.where(m_arr, -(np.maximum(d_in - 0.5 * cell_mm, 0.0)), d_out + 0.5 * cell_mm)
            iu = (U - u0) / cell_mm - 0.5
            iv = (V - v0) / cell_mm - 0.5
            coords = np.array([iu.ravel(), iv.ravel()])
            d_m = map_coordinates(d_mask, coords, order=1, mode="nearest").reshape(U.shape)
            u_hi = u0 + nu_m * cell_mm
            v_hi = v0 + nv_m * cell_mm
            du_box = np.maximum(0.0, np.maximum(u0 - U, U - u_hi))
            dv_box = np.maximum(0.0, np.maximum(v0 - V, V - v_hi))
            d_m = np.maximum(d_m, np.hypot(du_box, dv_box))
            d2d = d_m if d2d is None else np.maximum(d2d, d_m)

    if d2d is None:
        return np.full_like(X, 1e6, dtype=np.float32)

    for op_poly in wd.get("openings_uv_mm") or ():
        if len(op_poly) >= 3:
            d_op = _polygon_2d_sdf(U, V, [(float(p[0]), float(p[1])) for p in op_poly]).astype(np.float64)
            d2d = np.maximum(d2d, -d_op)

    d_n = np.abs(N) - half_t
    outside = np.sqrt(np.maximum(d2d, 0.0) ** 2 + np.maximum(d_n, 0.0) ** 2)
    inside = np.minimum(np.maximum(d2d, d_n), 0.0)
    return (outside + inside).astype(np.float32)


def _shell_or_wall_aabb(stroke: OrganicStroke, pad_mm: float = 4.0) -> Tuple[float, float, float, float, float, float]:
    """Compute world AABB for `shell` or `wall` strokes."""
    if stroke.kind == "shell":
        sd = getattr(stroke, "shell_data", None) or {}
        grid = sd.get("grid") or {}
        x0 = float(grid.get("x0_mm", 0.0))
        y0 = float(grid.get("y0_mm", 0.0))
        h_mm = float(grid.get("h_mm", 1.0))
        z_raw = sd.get("z_mid_mm") or []
        nx_g = int(grid.get("nx", len(z_raw) or 2))
        ny_g = int(grid.get("ny", (len(z_raw[0]) if z_raw else 2)))
        z_vals = [float(v) for row in z_raw for v in row if v is not None and math.isfinite(float(v))]
        zmin = min(z_vals) if z_vals else -10.0
        zmax = max(z_vals) if z_vals else 10.0
        half_t = 0.5 * float(sd.get("thickness_mm") or getattr(stroke, "thickness_start", None) or 4.0)
        return (
            x0 - pad_mm,
            x0 + max(nx_g - 1, 1) * h_mm + pad_mm,
            y0 - pad_mm,
            y0 + max(ny_g - 1, 1) * h_mm + pad_mm,
            zmin - half_t - pad_mm,
            zmax + half_t + pad_mm,
        )
    wd = getattr(stroke, "wall_data", None) or {}
    origin = np.asarray(wd.get("origin_mm", (0.0, 0.0, 0.0)), dtype=np.float64)
    u_ax = np.asarray(wd.get("u", (1.0, 0.0, 0.0)), dtype=np.float64)
    v_ax = np.asarray(wd.get("v", (0.0, 0.0, 1.0)), dtype=np.float64)
    n_ax = np.asarray(wd.get("n", np.cross(u_ax, v_ax)), dtype=np.float64)
    u_ax = u_ax / max(float(np.linalg.norm(u_ax)), 1e-9)
    v_ax = v_ax / max(float(np.linalg.norm(v_ax)), 1e-9)
    n_ax = n_ax / max(float(np.linalg.norm(n_ax)), 1e-9)
    half_t = 0.5 * float(wd.get("thickness_mm") or getattr(stroke, "thickness_start", None) or 4.0)
    uv_pts: List[Tuple[float, float]] = list(wd.get("outline_uv_mm") or [])
    if not uv_pts and wd.get("mask") is not None:
        m_arr = np.asarray(wd["mask"])
        cell_mm = float(wd.get("cell_mm", 2.0))
        u0, v0 = wd.get("uv_min_mm", (0.0, 0.0))
        nu_m, nv_m = m_arr.shape
        uv_pts = [(u0, v0), (u0 + nu_m * cell_mm, v0 + nv_m * cell_mm)]
    if not uv_pts:
        return (-10.0, 10.0, -10.0, 10.0, -10.0, 10.0)
    corners = []
    us = [float(p[0]) for p in uv_pts]
    vs = [float(p[1]) for p in uv_pts]
    for uu in (min(us), max(us)):
        for vv in (min(vs), max(vs)):
            for nn in (-half_t, half_t):
                corners.append(origin + uu * u_ax + vv * v_ax + nn * n_ax)
    arr = np.asarray(corners, dtype=np.float64)
    return (
        float(arr[:, 0].min()) - pad_mm,
        float(arr[:, 0].max()) + pad_mm,
        float(arr[:, 1].min()) - pad_mm,
        float(arr[:, 1].max()) + pad_mm,
        float(arr[:, 2].min()) - pad_mm,
        float(arr[:, 2].max()) + pad_mm,
    )


def _stroke_aabb_bounds(
    stroke: OrganicStroke,
    samples: List[Tuple[np.ndarray, float]],
) -> Tuple[float, float, float, float, float, float]:
    """Return conservative world AABB (xmin, xmax, ymin, ymax, zmin, zmax) for spatial culling."""
    fz = max(0.04, float(stroke.flatten_z))
    fy = max(0.04, float(stroke.flatten_y))
    pts = stroke.points if stroke.points else [(0.0, 0.0, 0.0), (20.0, 0.0, 0.0)]
    if stroke.kind in ("shell", "wall"):
        return _shell_or_wall_aabb(stroke, pad_mm=4.0)
    if stroke.kind == "ring":
        return _ring_stroke_aabb(stroke, pad_mm=0.0)
    if stroke.kind == "plate":
        return _plate_stroke_aabb(stroke, samples, pad_mm=4.0)
    if len(samples) >= 2 and has_explicit_section(stroke):
        return _explicit_section_aabb(stroke, samples, pad_mm=1.0)
    if len(samples) <= 1:
        p0 = samples[0][0] if samples else np.array(pts[0], dtype=np.float32)
        r0 = float(stroke.radius_start) * 1.06
        return (
            float(p0[0]) - r0,
            float(p0[0]) + r0,
            float(p0[1]) - r0 * fy,
            float(p0[1]) + r0 * fy,
            float(p0[2]) - r0 * fz,
            float(p0[2]) + r0 * fz,
        )
    pts_arr = np.asarray([s[0] for s in samples], dtype=np.float32)
    r_max = max(float(s[1]) for s in samples)
    px_m = r_max * 1.06
    py_m = r_max * fy * 1.06
    pz_m = r_max * fz * 1.06
    return (
        float(pts_arr[:, 0].min()) - px_m,
        float(pts_arr[:, 0].max()) + px_m,
        float(pts_arr[:, 1].min()) - py_m,
        float(pts_arr[:, 1].max()) + py_m,
        float(pts_arr[:, 2].min()) - pz_m,
        float(pts_arr[:, 2].max()) + pz_m,
    )


def _grid_axes_if_regular(
    X: np.ndarray, Y: np.ndarray, Z: np.ndarray
) -> Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Return 1D monotonic axis vectors (xs, ys, zs) if (X, Y, Z) is a regular ij-indexed 3D meshgrid."""
    if X.ndim != 3 or Y.shape != X.shape or Z.shape != X.shape:
        return None
    if X.shape[0] < 2 or X.shape[1] < 2 or X.shape[2] < 2:
        return None
    xs = X[:, 0, 0]
    ys = Y[0, :, 0]
    zs = Z[0, 0, :]
    if (
        abs(float(X[0, -1, -1] - xs[0])) > 1e-4
        or abs(float(X[-1, -1, -1] - xs[-1])) > 1e-4
        or abs(float(Y[-1, 0, -1] - ys[0])) > 1e-4
        or abs(float(Y[-1, -1, -1] - ys[-1])) > 1e-4
        or abs(float(Z[-1, -1, 0] - zs[0])) > 1e-4
        or abs(float(Z[-1, -1, -1] - zs[-1])) > 1e-4
    ):
        return None
    if not (bool(np.all(np.diff(xs) > 0.0)) and bool(np.all(np.diff(ys) > 0.0)) and bool(np.all(np.diff(zs) > 0.0))):
        return None
    return xs, ys, zs


def _aabb_to_slices(
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    bounds: Tuple[float, float, float, float, float, float],
    margin_mm: float,
) -> Optional[Tuple[slice, slice, slice]]:
    """Convert world AABB + margin into (sx, sy, sz) slices, or None if completely outside grid."""
    x0, x1, y0, y1, z0, z1 = bounds
    m = max(0.0, float(margin_mm))
    ix0 = int(np.searchsorted(xs, x0 - m, side="left"))
    ix1 = int(np.searchsorted(xs, x1 + m, side="right"))
    iy0 = int(np.searchsorted(ys, y0 - m, side="left"))
    iy1 = int(np.searchsorted(ys, y1 + m, side="right"))
    iz0 = int(np.searchsorted(zs, z0 - m, side="left"))
    iz1 = int(np.searchsorted(zs, z1 + m, side="right"))
    if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
        return None
    return (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))


def _eval_stroke_direct(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    stroke: OrganicStroke,
    samples: List[Tuple[np.ndarray, float]],
    allow_dish: bool = True,
) -> np.ndarray:
    """Evaluate exact SDF of a single stroke across the provided grid arrays."""
    check_cancelled()                                # every stroke of a body passes here, also in minutes-long meshing
    pts = stroke.points if stroke.points else [(0.0, 0.0, 0.0), (20.0, 0.0, 0.0)]
    fz = max(0.04, stroke.flatten_z)
    fy = max(0.04, stroke.flatten_y)

    if stroke.kind == "ring":
        cx, cy, cz = pts[0]
        R = stroke.radius_start
        r_tube = stroke.radius_end
        rx = X - cx
        ry = Y - cy
        rz = Z - cz
        if len(pts) >= 2:
            n_vec = np.array(pts[1], dtype=np.float32)
            n_norm = float(np.linalg.norm(n_vec))
            if n_norm > 1e-4:
                n_u = n_vec / n_norm
                ref = np.array([1.0, 0.0, 0.0], dtype=np.float32) if abs(float(n_u[2])) > 0.94 else np.array([0.0, 0.0, 1.0], dtype=np.float32)
                u_ax = np.cross(ref, n_u)
                u_ax = u_ax / max(float(np.linalg.norm(u_ax)), 1e-5)
                v_ax = np.cross(n_u, u_ax)
                du = rx * float(u_ax[0]) + ry * float(u_ax[1]) + rz * float(u_ax[2])
                dv = (rx * float(v_ax[0]) + ry * float(v_ax[1]) + rz * float(v_ax[2])) / fy
                dn = (rx * float(n_u[0]) + ry * float(n_u[1]) + rz * float(n_u[2])) / fz
                q_uv = np.sqrt(du * du + dv * dv) - R
                dist = np.sqrt(q_uv * q_uv + dn * dn) - r_tube
                return (dist * min(1.0, fz, fy)).astype(np.float32)

        dx = rx
        dy = ry / fy
        dz = rz / fz
        q_xy = np.sqrt(dx * dx + dy * dy) - R
        dist = np.sqrt(q_xy * q_xy + dz * dz) - r_tube
        return (dist * min(1.0, fz, fy)).astype(np.float32)

    if stroke.kind == "shell":
        return _eval_shell_stroke_sdf(X, Y, Z, stroke)
    if stroke.kind == "wall":
        return _eval_wall_stroke_sdf(X, Y, Z, stroke)

    if len(samples) == 1:
        p0 = samples[0][0]
        dx = X - float(p0[0])
        dy = (Y - float(p0[1])) / fy
        dz = (Z - float(p0[2])) / fz
        k0 = np.sqrt(dx * dx + dy * dy + dz * dz)
        if abs(fy - 1.0) <= 1e-3 and abs(fz - 1.0) <= 1e-3:
            return (k0 - stroke.radius_start).astype(np.float32)
        k1 = np.sqrt(dx * dx + (dy / fy) ** 2 + (dz / fz) ** 2)
        return np.where(k1 > 1e-6, k0 * (k0 - stroke.radius_start) / np.maximum(k1, 1e-6), -stroke.radius_start * min(1.0, fy, fz)).astype(np.float32)

    w0 = getattr(stroke, "width_start", None)
    w1 = getattr(stroke, "width_end", None)
    t0 = getattr(stroke, "thickness_start", None)
    t1 = getattr(stroke, "thickness_end", None)
    pnorm = getattr(stroke, "plane_normal", None)

    if stroke.kind == "plate":
        return _eval_segment_plates(
            X,
            Y,
            Z,
            samples,
            fy=fy,
            fz=fz,
            allow_dish=allow_dish,
            flat_top=bool(getattr(stroke, "flat_top", False)),
            width_start=w0,
            width_end=w1,
            thickness_start=t0,
            thickness_end=t1,
            plane_normal=pnorm,
            corner_mm=float(getattr(stroke, "corner_mm", None) or 0.0),
            edge_curl_mm=float(getattr(stroke, "edge_curl_mm", None) or 0.0),
        )
    if w0 is not None or w1 is not None or t0 is not None or t1 is not None or pnorm is not None:
        return _eval_oriented_elliptic_capsules(
            X,
            Y,
            Z,
            samples,
            fy=fy,
            fz=fz,
            width_start=w0,
            width_end=w1,
            thickness_start=t0,
            thickness_end=t1,
            plane_normal=pnorm,
        )
    return _eval_segment_capsules(X, Y, Z, samples, fy=fy, fz=fz)


def _eval_stroke_direct_with_top(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    stroke: OrganicStroke,
    samples: List[Tuple[np.ndarray, float]],
    allow_dish: bool = True,
    foot_pad_mm: float = 4.0,
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """Evaluate stroke SDF and optional flat-top ceiling SDF for flat_top plates."""
    if stroke.kind == "plate" and len(samples) >= 2 and bool(getattr(stroke, "flat_top", False)):
        fz = max(0.04, stroke.flatten_z)
        fy = max(0.04, stroke.flatten_y)
        return _eval_segment_plates_with_top(
            X,
            Y,
            Z,
            samples,
            fy=fy,
            fz=fz,
            allow_dish=allow_dish,
            flat_top=True,
            foot_pad_mm=foot_pad_mm,
            width_start=getattr(stroke, "width_start", None),
            width_end=getattr(stroke, "width_end", None),
            thickness_start=getattr(stroke, "thickness_start", None),
            thickness_end=getattr(stroke, "thickness_end", None),
            plane_normal=getattr(stroke, "plane_normal", None),
            corner_mm=float(getattr(stroke, "corner_mm", None) or 0.0),
            edge_curl_mm=float(getattr(stroke, "edge_curl_mm", None) or 0.0),
        )
    return _eval_stroke_direct(X, Y, Z, stroke, samples, allow_dish=allow_dish), None


def stroke_sdf_slice_with_top(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    stroke: OrganicStroke,
    margin_mm: float = 28.0,
    allow_dish: bool = True,
    axes: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]] = None,
    foot_pad_mm: float = 4.0,
) -> Tuple[Optional[Tuple[slice, slice, slice]], Optional[np.ndarray], Optional[np.ndarray]]:
    """Evaluate a stroke strictly on its tight AABB slice, also returning optional flat-top ceiling SDF."""
    samples = _stroke_samples(stroke)
    grid_axes = axes if axes is not None else _grid_axes_if_regular(X, Y, Z)
    if grid_axes is not None:
        xs, ys, zs = grid_axes
        bounds = _stroke_aabb_bounds(stroke, samples)
        sl = _aabb_to_slices(xs, ys, zs, bounds, margin_mm)
        if sl is None:
            return None, None, None
        sub_vox = (sl[0].stop - sl[0].start) * (sl[1].stop - sl[1].start) * (sl[2].stop - sl[2].start)
        if sub_vox < 0.72 * X.size:
            d_sub, ceil_sub = _eval_stroke_direct_with_top(
                X[sl], Y[sl], Z[sl], stroke, samples, allow_dish=allow_dish, foot_pad_mm=foot_pad_mm
            )
            return sl, d_sub, ceil_sub
    full_sl = tuple(slice(None) for _ in range(X.ndim))
    d_full, ceil_full = _eval_stroke_direct_with_top(
        X, Y, Z, stroke, samples, allow_dish=allow_dish, foot_pad_mm=foot_pad_mm
    )
    return full_sl, d_full, ceil_full


def stroke_sdf_slice(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    stroke: OrganicStroke,
    margin_mm: float = 28.0,
    allow_dish: bool = True,
    axes: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]] = None,
) -> Tuple[Optional[Tuple[slice, slice, slice]], Optional[np.ndarray]]:
    """Evaluate a stroke strictly on its tight AABB slice (returning (slice_tuple, sub_sdf) or (None, None))."""
    samples = _stroke_samples(stroke)
    grid_axes = axes if axes is not None else _grid_axes_if_regular(X, Y, Z)
    if grid_axes is not None:
        xs, ys, zs = grid_axes
        bounds = _stroke_aabb_bounds(stroke, samples)
        sl = _aabb_to_slices(xs, ys, zs, bounds, margin_mm)
        if sl is None:
            return None, None
        sub_vox = (sl[0].stop - sl[0].start) * (sl[1].stop - sl[1].start) * (sl[2].stop - sl[2].start)
        if sub_vox < 0.72 * X.size:
            return sl, _eval_stroke_direct(X[sl], Y[sl], Z[sl], stroke, samples, allow_dish=allow_dish)
    full_sl = tuple(slice(None) for _ in range(X.ndim))
    return full_sl, _eval_stroke_direct(X, Y, Z, stroke, samples, allow_dish=allow_dish)


def _stroke_sdf_single(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    stroke: OrganicStroke,
    allow_dish: bool = True,
    margin_mm: Optional[float] = None,
) -> np.ndarray:
    """Compute smooth SDF for an OrganicStroke (spine, plate, ring, or cutout) with AABB culling."""
    samples = _stroke_samples(stroke)
    axes = _grid_axes_if_regular(X, Y, Z)
    if axes is not None:
        xs, ys, zs = axes
        dom_max = max(float(xs[-1] - xs[0]), float(ys[-1] - ys[0]), float(zs[-1] - zs[0]), 24.0)
        eff_margin = float(margin_mm) if margin_mm is not None else max(24.0, dom_max * 0.12)
        bounds = _stroke_aabb_bounds(stroke, samples)
        sl = _aabb_to_slices(xs, ys, zs, bounds, eff_margin)
        if sl is None:
            x0, x1, y0, y1, z0, z1 = bounds
            dx_o = np.maximum(0.0, np.maximum(x0 - xs, xs - x1)).astype(np.float32)
            dy_o = np.maximum(0.0, np.maximum(y0 - ys, ys - y1)).astype(np.float32)
            dz_o = np.maximum(0.0, np.maximum(z0 - zs, zs - z1)).astype(np.float32)
            return np.sqrt(dx_o[:, None, None] ** 2 + dy_o[None, :, None] ** 2 + dz_o[None, None, :] ** 2).astype(np.float32)
        sub_vox = (sl[0].stop - sl[0].start) * (sl[1].stop - sl[1].start) * (sl[2].stop - sl[2].start)
        if sub_vox < 0.65 * X.size:
            x0, x1, y0, y1, z0, z1 = bounds
            dx_o = np.maximum(0.0, np.maximum(x0 - xs, xs - x1)).astype(np.float32)
            dy_o = np.maximum(0.0, np.maximum(y0 - ys, ys - y1)).astype(np.float32)
            dz_o = np.maximum(0.0, np.maximum(z0 - zs, zs - z1)).astype(np.float32)
            out = np.sqrt(dx_o[:, None, None] ** 2 + dy_o[None, :, None] ** 2 + dz_o[None, None, :] ** 2).astype(np.float32)
            out[sl] = _eval_stroke_direct(X[sl], Y[sl], Z[sl], stroke, samples, allow_dish=allow_dish)
            return out
    return _eval_stroke_direct(X, Y, Z, stroke, samples, allow_dish=allow_dish)


def _eval_pos_strokes_body_with_ceiling(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    pos_strokes: List[OrganicStroke],
    blend_k: float,
    allow_dish: bool,
    axes: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]],
    voxel_mm: float = 0.0,
    smoothing_iterations: int = 0,
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """Evaluate smooth union of non-cutout OrganicStrokes with Mattheck concave junction relief and flat-top ceiling."""
    body = np.full_like(X, 1e6, dtype=np.float32)
    first_sdf = np.full_like(X, 1e6, dtype=np.float32)
    second_sdf = np.full_like(X, 1e6, dtype=np.float32)
    has_flat_top = any(st.kind == "plate" and bool(getattr(st, "flat_top", False)) for st in pos_strokes)
    flat_top_ceiling_sdf = np.full_like(X, 1e6, dtype=np.float32) if has_flat_top else None
    pos_count = 0
    cull_margin = max(24.0, float(blend_k) * 3.5)
    foot_pad = max(float(blend_k) * 1.5, 3.0)

    grouped_bodies: Dict[str, np.ndarray] = {}
    grouped_k: Dict[str, float] = {}

    for st in pos_strokes:
        if st.kind == "cutout":
            continue
        pos_count += 1
        sl, d_sub, ceil_sub = stroke_sdf_slice_with_top(
            X, Y, Z, st, margin_mm=cull_margin, allow_dish=allow_dish, axes=axes, foot_pad_mm=foot_pad
        )
        if sl is None or d_sub is None:
            continue
        fy = max(0.04, float(st.flatten_y))
        fz = max(0.04, float(st.flatten_z))
        if st.kind == "ring":
            r_char = float(st.radius_end) * min(1.0, fy, fz)
        elif getattr(st, "thickness_start", None) is not None or getattr(st, "thickness_end", None) is not None:
            t_vals = [float(v) for v in (getattr(st, "thickness_start", None), getattr(st, "thickness_end", None)) if v is not None]
            r_char = 0.5 * min(t_vals)
        else:
            r_char = min(float(st.radius_start), float(st.radius_end)) * min(1.0, fy, fz)

        # Item 26/78/86: mild Taubin shrinkage compensation for slender spine/ring struts (< 3.5 voxels)
        if st.kind in ("spine", "ring") and smoothing_iterations >= 4 and voxel_mm > 0.0 and r_char < 3.5 * voxel_mm:
            comp_mm = min(0.22 * voxel_mm, 0.025 * smoothing_iterations * voxel_mm)
            d_sub = (d_sub - np.float32(comp_mm)).astype(np.float32)

        if flat_top_ceiling_sdf is not None and ceil_sub is not None:
            flat_top_ceiling_sdf[sl] = np.minimum(flat_top_ceiling_sdf[sl], ceil_sub)

        k_st = min(float(blend_k), max(0.9, r_char * 0.72))
        grp_name = (getattr(st, "group", None) or "").strip()
        if grp_name:
            if grp_name not in grouped_bodies:
                grouped_bodies[grp_name] = np.full_like(X, 1e6, dtype=np.float32)
                grouped_k[grp_name] = k_st
            else:
                grouped_k[grp_name] = min(grouped_k[grp_name], k_st)
            grouped_bodies[grp_name][sl] = np.minimum(grouped_bodies[grp_name][sl], d_sub)
            continue

        body[sl] = _smin(body[sl], d_sub, k_st)
        f_sl = first_sdf[sl]
        is_smaller = d_sub < f_sl
        second_sdf[sl] = np.where(is_smaller, f_sl, np.minimum(second_sdf[sl], d_sub))
        first_sdf[sl] = np.minimum(f_sl, d_sub)

    for grp_name, grp_body in grouped_bodies.items():
        k_grp = grouped_k[grp_name]
        body = _smin(body, grp_body, k_grp)
        is_smaller = grp_body < first_sdf
        second_sdf = np.where(is_smaller, first_sdf, np.minimum(second_sdf, grp_body))
        first_sdf = np.minimum(first_sdf, grp_body)

    if pos_count >= 2 and blend_k > 0.5:
        # Mattheck concave junction relief scaled cleanly so dense multi-stroke shells don't blob
        fillet_amp = min(0.12 * float(blend_k), 1.4) * min(1.0, 8.0 / max(pos_count, 8))
        r_band = max(min(float(blend_k), 4.5) * 0.85, 0.8)
        near_junc = (first_sdf < r_band * 1.45) & (second_sdf < r_band * 1.45)
        if np.any(near_junc):
            f_pos = np.maximum(first_sdf, 0.0)
            s_pos = np.maximum(second_sdf, 0.0)
            junction_fillet = (
                fillet_amp * np.exp(-((f_pos * f_pos + s_pos * s_pos) / (2.0 * r_band * r_band)))
            ).astype(np.float32)
            body = np.where(near_junc, body - junction_fillet, body)
    return body.astype(np.float32), flat_top_ceiling_sdf


def _eval_pos_strokes_body(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    pos_strokes: List[OrganicStroke],
    blend_k: float,
    allow_dish: bool,
    axes: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]],
    voxel_mm: float = 0.0,
    smoothing_iterations: int = 0,
) -> np.ndarray:
    """Evaluate smooth union of non-cutout OrganicStrokes with Mattheck concave junction relief."""
    body, _ = _eval_pos_strokes_body_with_ceiling(
        X, Y, Z, pos_strokes, blend_k, allow_dish, axes,
        voxel_mm=voxel_mm, smoothing_iterations=smoothing_iterations,
    )
    return body


def _stroke_passes_above_flat_top(
    st: OrganicStroke,
    flat_plates: List[OrganicStroke],
) -> bool:
    """Return True if a non-plate stroke extends strictly above a flat_top plate top surface within its XY footprint."""
    if not flat_plates or st.kind in ("plate", "cutout", "shell", "wall"):
        return False
    if st.kind == "ring":
        st_samples = [(np.asarray(st.points[0], dtype=np.float32), float(st.radius_end))] if st.points else []
    else:
        st_samples = _stroke_samples(st)
        if not st_samples and st.points:
            st_samples = [(np.asarray(p, dtype=np.float32), float(st.radius_start)) for p in st.points]
    if not st_samples:
        return False

    z_up = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    for pl in flat_plates:
        pl_samples = _stroke_samples(pl)
        if len(pl_samples) < 2:
            continue
        fy = max(0.04, float(pl.flatten_y))
        fz = max(0.04, float(pl.flatten_z))
        w_s, w_e = getattr(pl, "width_start", None), getattr(pl, "width_end", None)
        t_s, t_e = getattr(pl, "thickness_start", None), getattr(pl, "thickness_end", None)
        pnorm = getattr(pl, "plane_normal", None)
        n_pref = None
        if pnorm is not None:
            nv = np.asarray(pnorm, dtype=np.float32)
            if float(np.linalg.norm(nv)) > 1e-5:
                n_pref = nv / float(np.linalg.norm(nv))
        seg_lens = [float(np.linalg.norm(pl_samples[i + 1][0] - pl_samples[i][0])) for i in range(len(pl_samples) - 1)]
        cum_s = [0.0]
        for sl in seg_lens:
            cum_s.append(cum_s[-1] + sl)
        tot_s = max(cum_s[-1], 1e-6)
        prev_u: Optional[np.ndarray] = None

        for idx in range(len(pl_samples) - 1):
            a, ra = pl_samples[idx]
            b, rb = pl_samples[idx + 1]
            seg_len = seg_lens[idx]
            if seg_len < 1e-4:
                continue
            t_dir = (b - a) / seg_len
            if n_pref is not None:
                v_proj = n_pref - float(np.dot(n_pref, t_dir)) * t_dir
                if float(np.linalg.norm(v_proj)) > 1e-4:
                    v_dir = (v_proj / float(np.linalg.norm(v_proj))).astype(np.float32)
                    u_dir = np.cross(v_dir, t_dir)
                    u_dir = (u_dir / max(float(np.linalg.norm(u_dir)), 1e-5)).astype(np.float32)
                else:
                    alt = np.array([1.0, 0.0, 0.0], dtype=np.float32) if abs(float(t_dir[2])) > 0.94 else z_up
                    u_dir = np.cross(alt, t_dir)
                    u_dir = (u_dir / max(float(np.linalg.norm(u_dir)), 1e-5)).astype(np.float32)
                    v_dir = np.cross(t_dir, u_dir)
                    v_dir = (v_dir / max(float(np.linalg.norm(v_dir)), 1e-5)).astype(np.float32)
            else:
                if prev_u is None:
                    u_dir = np.array([1.0, 0.0, 0.0], dtype=np.float32) if abs(float(t_dir[2])) > 0.94 else np.cross(z_up, t_dir)
                    u_dir = (u_dir / max(float(np.linalg.norm(u_dir)), 1e-5)).astype(np.float32)
                    if abs(float(u_dir[0])) > 0.1 and float(u_dir[0]) < 0.0:
                        u_dir = -u_dir
                else:
                    u_proj = prev_u - float(np.dot(prev_u, t_dir)) * t_dir
                    if float(np.linalg.norm(u_proj)) > 1e-4:
                        u_dir = (u_proj / float(np.linalg.norm(u_proj))).astype(np.float32)
                    else:
                        alt = np.array([1.0, 0.0, 0.0], dtype=np.float32) if abs(float(t_dir[2])) > 0.94 else z_up
                        u_dir = np.cross(alt, t_dir)
                        u_dir = (u_dir / max(float(np.linalg.norm(u_dir)), 1e-5)).astype(np.float32)
                v_dir = np.cross(t_dir, u_dir)
                v_dir = (v_dir / max(float(np.linalg.norm(v_dir)), 1e-5)).astype(np.float32)
            prev_u = u_dir
            v_up = v_dir if (abs(float(v_dir[2])) < 1e-4 or float(v_dir[2]) >= 0.0) else -v_dir
            mid = 0.5 * (a + b)

            for pt, rad in st_samples:
                rel = pt - a
                proj_t = float(np.dot(rel, t_dir))
                h = float(np.clip(proj_t / seg_len, 0.0, 1.0))
                dt = max(-proj_t, proj_t - seg_len, 0.0)
                du = abs(float(np.dot(rel, u_dir)))
                f_glob = (cum_s[idx] + seg_len * h) / tot_s
                r_pl = float(ra) + (float(rb) - float(ra)) * h
                half_w = (
                    0.5 * (float(w_s if w_s is not None else w_e) + (float(w_e if w_e is not None else w_s) - float(w_s if w_s is not None else w_e)) * f_glob)
                    if (w_s is not None or w_e is not None)
                    else r_pl * fy
                )
                half_t = (
                    0.5 * (float(t_s if t_s is not None else t_e) + (float(t_e if t_e is not None else t_s) - float(t_s if t_s is not None else t_e)) * f_glob)
                    if (t_s is not None or t_e is not None)
                    else r_pl * fz
                )
                v_up_signed = float(np.dot(pt - mid, v_up))
                if du <= (half_w + float(rad) + 4.0) and dt <= (float(rad) + 4.0) and v_up_signed > (half_t + max(1.5, 0.5 * half_t)):
                    return True
    return False


def _eval_pos_with_flat_top_preservation(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    sub_pos_strokes: List[OrganicStroke],
    blend_k: float,
    allow_dish: bool,
    axes: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]],
    eff_voxel: float,
    eff_smooth: int,
) -> np.ndarray:
    """Evaluate positive strokes, applying flat_top ceiling to plates/under-ribs while preserving passing-through trunks."""
    flat_plates = [st for st in sub_pos_strokes if st.kind == "plate" and bool(getattr(st, "flat_top", False))]
    passing_strokes = [st for st in sub_pos_strokes if _stroke_passes_above_flat_top(st, flat_plates)] if flat_plates else []
    other_strokes = [st for st in sub_pos_strokes if st not in passing_strokes] if passing_strokes else sub_pos_strokes

    plate_strokes = [st for st in other_strokes if st.kind == "plate"]
    rib_strokes = [st for st in other_strokes if st.kind != "plate"]

    body, flat_top_ceiling_sdf = _eval_pos_strokes_body_with_ceiling(
        X, Y, Z, other_strokes, blend_k, allow_dish, axes,
        voxel_mm=eff_voxel, smoothing_iterations=eff_smooth,
    )

    if plate_strokes and rib_strokes and X.ndim == 3 and min(X.shape) >= 4 and blend_k > 0.5:
        plate_only, _ = _eval_pos_strokes_body_with_ceiling(
            X, Y, Z, plate_strokes, blend_k, allow_dish, axes,
            voxel_mm=eff_voxel, smoothing_iterations=eff_smooth,
        )
        rib_only, _ = _eval_pos_strokes_body_with_ceiling(
            X, Y, Z, rib_strokes, blend_k, allow_dish, axes,
            voxel_mm=eff_voxel, smoothing_iterations=eff_smooth,
        )
        cand = (
            (plate_only > -0.8)
            & (plate_only < float(blend_k) * 1.6)
            & (rib_only > 0.20)
            & (rib_only < float(blend_k) * 2.5)
        )
        if np.any(cand):
            gp_x, gp_y, gp_z = np.gradient(plate_only)
            gr_x, gr_y, gr_z = np.gradient(rib_only)
            gp_n = np.sqrt(gp_x * gp_x + gp_y * gp_y + gp_z * gp_z) + 1e-5
            gr_n = np.sqrt(gr_x * gr_x + gr_y * gr_y + gr_z * gr_z) + 1e-5
            dot_n = (gp_x * gr_x + gp_y * gr_y + gp_z * gr_z) / (gp_n * gr_n)
            bleed_w = np.where(
                cand & (dot_n > 0.30),
                (
                    np.clip((dot_n - 0.30) / 0.35, 0.0, 1.0)
                    * np.clip((rib_only - 0.20) / 0.80, 0.0, 1.0)
                    * np.clip((plate_only + 0.80) / 0.90, 0.0, 1.0)
                ),
                0.0,
            ).astype(np.float32)
            clean_u = np.minimum(plate_only, rib_only)
            body = np.where(bleed_w > 1e-3, bleed_w * clean_u + (1.0 - bleed_w) * body, body).astype(np.float32)

    has_ceil: Optional[np.ndarray] = None
    if flat_top_ceiling_sdf is not None:
        has_ceil = flat_top_ceiling_sdf < 1e5
        if np.any(has_ceil):
            body = np.where(has_ceil, np.maximum(body, flat_top_ceiling_sdf), body).astype(np.float32)

    if passing_strokes:
        pass_body, _ = _eval_pos_strokes_body_with_ceiling(
            X, Y, Z, passing_strokes, blend_k, allow_dish, axes,
            voxel_mm=eff_voxel, smoothing_iterations=eff_smooth,
        )
        smin_res = _smin(body, pass_body, min(float(blend_k), 2.5))
        if has_ceil is not None:
            body = np.where(has_ceil, np.minimum(body, pass_body), smin_res).astype(np.float32)
        else:
            body = smin_res.astype(np.float32)

    return body.astype(np.float32)


def shrinking_smoothing(spec: Any) -> int:
    """Passes of the smoothing that makes thin rods thinner, which their drawing has to make up for; 0 with the smoothing that does not (`even_smoothing`)."""
    return 0 if getattr(spec.bionic, "even_smoothing", False) else int(getattr(spec.bionic, "smoothing_iterations", 0) or 0)


def joint_blend(spec: BionicSpec, voxel_mm: float) -> float:
    """How softly the drawn rods and plates run into each other [mm]; every rod limits it further by its own thickness."""
    own = getattr(spec.bionic, "joint_blend_mm", None)
    if own is not None:
        return max(float(own), 1.2, float(voxel_mm) * 0.9)
    from biotopo.engine.purpose import softness

    flair, soft = float(np.clip(getattr(spec.bionic, "bionic_flair", 0.55), 0.0, 1.0)), softness(spec)
    usual = float(np.clip(spec.bionic.organic_blend_radius * (0.45 + 0.35 * flair), max(1.2, voxel_mm * 0.9), 4.2))
    return usual if soft == 1.0 else max(usual * soft, 1.2, min(usual, float(voxel_mm) * 0.9))


def evaluate_strokes_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    strokes: List[OrganicStroke],
    blend_k: float = 4.5,
    allow_dish: bool = True,
    voxel_mm: Optional[float] = None,
    smoothing_iterations: int = 0,
    spec: Optional[BionicSpec] = None,
) -> np.ndarray:
    """Combine all OrganicStrokes (spines & rings unified smoothly with Mattheck junction fillets, cutouts subtracted)."""
    axes = _grid_axes_if_regular(X, Y, Z)
    cull_margin = max(24.0, float(blend_k) * 3.5)
    pos_strokes = [st for st in strokes if st.kind != "cutout"]

    eff_smooth = (
        shrinking_smoothing(spec)
        if spec is not None
        else int(smoothing_iterations or 0)
    )
    eff_voxel = float(voxel_mm) if (voxel_mm is not None and float(voxel_mm) > 0.0) else 0.0

    cutout_strokes = [st for st in strokes if st.kind == "cutout"]
    global_cutouts = [st for st in cutout_strokes if not getattr(st, "applies_to", None)]
    targeted_cutouts = [st for st in cutout_strokes if getattr(st, "applies_to", None)]

    if not targeted_cutouts:
        body = _eval_pos_with_flat_top_preservation(
            X, Y, Z, pos_strokes, blend_k, allow_dish, axes, eff_voxel, eff_smooth
        )
    else:
        buckets: Dict[Tuple[int, ...], List[OrganicStroke]] = {}
        for st in pos_strokes:
            st_grp = (getattr(st, "group", None) or "").strip()
            hit_ids = tuple(
                ci
                for ci, tc in enumerate(targeted_cutouts)
                if st.name in (tc.applies_to or ()) or (st_grp and st_grp in (tc.applies_to or ()))
            )
            buckets.setdefault(hit_ids, []).append(st)

        cut_slices = [
            stroke_sdf_slice(X, Y, Z, tc, margin_mm=cull_margin, allow_dish=allow_dish, axes=axes)
            for tc in targeted_cutouts
        ]
        from biotopo.engine.flowing import round_tips

        body = np.full_like(X, 1e6, dtype=np.float32)
        for hit_ids, sub_strokes in buckets.items():
            sub_body = _eval_pos_with_flat_top_preservation(
                X, Y, Z, sub_strokes, blend_k, allow_dish, axes, eff_voxel, eff_smooth
            )
            for ci in hit_ids:
                sl, d_cut = cut_slices[ci]
                if sl is not None and d_cut is not None:
                    soft = [_plate_half_max(st)[1] for st in sub_strokes if st.kind == "plate" and st.edge_curl_mm]
                    sub_body[sl] = -_smin(-sub_body[sl], d_cut, 0.8 * min(soft)) if soft else np.maximum(sub_body[sl], -d_cut)      # a round lip in a plate with a soft edge
                    for st in sub_strokes if soft else ():
                        if st.kind == "plate" and st.edge_curl_mm:
                            wide, tips = round_tips(st, targeted_cutouts[ci], X, Y, Z, axes)
                            if tips is not None:
                                sub_body[wide] = np.maximum(sub_body[wide], tips)
            body = np.minimum(body, sub_body)

    for st in global_cutouts:
        sl, d_sub = stroke_sdf_slice(
            X, Y, Z, st, margin_mm=cull_margin, allow_dish=allow_dish, axes=axes
        )
        if sl is not None and d_sub is not None:
            body[sl] = np.maximum(body[sl], -d_sub)
    return body.astype(np.float32)


def _bezier_arch_point(p0: np.ndarray, p1: np.ndarray, pm: np.ndarray, t: float) -> np.ndarray:
    return ((1.0 - t) ** 2) * p0 + 2.0 * (1.0 - t) * t * pm + (t**2) * p1


def _capsule_arch_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    p0: np.ndarray,
    p1: np.ndarray,
    arch_offset: np.ndarray,
    radius_start: float,
    radius_end: float,
    min_radius_mm: float = 2.4,
    n_segments: int = 12,
    flare_amp: float = 0.24,
) -> np.ndarray:
    """Smooth continuous tapered quadratic-Bezier capsule arch (no discrete-sphere beading)."""
    t_vals = np.linspace(0.0, 1.0, max(4, n_segments) + 1)
    pm = 0.5 * (p0 + p1) + arch_offset
    r0 = max(min_radius_mm, float(radius_start))
    r1 = max(min_radius_mm, float(radius_end))
    samples: List[Tuple[np.ndarray, float]] = []
    for t in t_vals:
        pt = _bezier_arch_point(p0, p1, pm, float(t))
        flare = 1.0 + flare_amp * ((2.0 * float(t) - 1.0) ** 4)
        r_t = max(min_radius_mm, ((1.0 - float(t)) * r0 + float(t) * r1) * flare)
        samples.append((pt.astype(np.float32), r_t))
    return _eval_segment_capsules(X, Y, Z, samples)


def _point_hits_keepout(pt: np.ndarray, keep_outs: List[FunctionalZone], pad_mm: float = 2.0) -> bool:
    if not keep_outs:
        return False
    px = np.array([float(pt[0])], dtype=np.float32)
    py = np.array([float(pt[1])], dtype=np.float32)
    pz = np.array([float(pt[2])], dtype=np.float32)
    for ko in keep_outs:
        if float(zone_sdf(px, py, pz, ko, use_hole=False)[0]) < pad_mm:
            return True
    return False


def _is_exact_thickness_solid_body(sb: FunctionalZone) -> bool:
    """Return True when a solid_body zone must keep exact CAD thickness without organic morphing."""
    if bool(getattr(sb, "preserve_exact_thickness", False)):
        return True
    if sb.shape == "box":
        rx = float(sb.radius)
        ry = float(sb.hole_radius) if float(sb.hole_radius) > 0.2 else rx
        rz = float(sb.height) * 0.5
        s_dims = sorted([rx, ry, rz])
        if s_dims[1] > 1e-6 and s_dims[0] <= 0.18 * s_dims[1]:
            return True
    return False


def plate_pressure_loads(
    strokes: List[OrganicStroke],
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    active_3d: np.ndarray,
    area_scale: float = 1.0,
) -> List[Dict[str, Any]]:
    """Pressure of `plate` strokes on the element grid (centres xs, ys, zs) of the optimiser.

    force = pressure x area of the plate itself (not of the element band around it); overlapping plates load a spot
    once, with the larger pressure. The plate's outer face is the upper one, or the side face for a steep plate.
    Rows: {name, elements, face_corners, share (sums to 1), force_n, area_mm2}; `area_scale` = model_scale^2 x dynamic.
    """
    from biotopo.engine.plate_load import plate_half_dims, plate_under_points, sub_offsets, subsamples

    nx, ny, nz = active_3d.shape
    axes = [np.asarray(a, dtype=np.float64) for a in (xs, ys, zs)]
    size = [float(a[1] - a[0]) if len(a) > 1 else 0.0 for a in axes]
    size = [v if v > 0.0 else max(max(size), 1e-6) for v in size]           # one element along an axis: assume a cube
    elem_mm = float(np.prod(size)) ** (1.0 / 3.0)
    X, Y, Z = np.meshgrid(*[a.astype(np.float32) for a in axes], indexing="ij")
    sub = max(6, subsamples(strokes, max(size)))                            # coarse elements: 2 points gave errors of 4-6%
    taken: Dict[int, np.ndarray] = {}
    rows: Dict[int, Dict[str, Any]] = {}
    for idx in sorted(range(len(strokes)), key=lambda i: -float(strokes[i].surface_pressure_kpa)):
        st = strokes[idx]
        sdf = _stroke_sdf_single(X, Y, Z, st, allow_dish=False)
        band = (sdf <= max(elem_mm * 1.15, 1.0)) & active_3d
        if not np.any(band):
            band = (sdf <= max(elem_mm * 2.2, 2.0)) & active_3d
        if not np.any(band):
            continue
        n_out = _plate_outer_normal(st)
        ax = 2 if abs(float(n_out[2])) >= 0.35 else (0 if abs(float(n_out[0])) >= abs(float(n_out[1])) else 1)
        sgn = 1.0 if float(n_out[ax]) >= 0.0 else -1.0
        u_ax, v_ax = [a for a in (0, 1, 2) if a != ax]
        lines = np.moveaxis(band, ax, 2)                                    # (u, v, along the face normal)
        iu, iv = np.nonzero(lines.any(axis=2))
        n_ax = lines.shape[2]
        k_out = n_ax - 1 - np.argmax(lines[iu, iv, ::-1], axis=1) if sgn > 0 else np.argmax(lines[iu, iv], axis=1)
        # plan coverage: shoot sub x sub rays per element column through the whole plate
        off_u, off_v = np.meshgrid(sub_offsets(size[u_ax], sub), sub_offsets(size[v_ax], sub), indexing="ij")
        n_sub = sub * sub
        _w0, w1, _t0, t1 = plate_half_dims(st)
        pt = np.asarray([p for p, _r in _stroke_samples(st)], dtype=np.float64)
        lo_ax, hi_ax = float(pt[:, ax].min()) - w1 - t1 - 1.0, float(pt[:, ax].max()) + w1 + t1 + 1.0
        rays = np.empty((len(iu) * n_sub, 3))
        rays[:, u_ax] = (axes[u_ax][iu][:, None] + off_u.ravel()).ravel()
        rays[:, v_ax] = (axes[v_ax][iv][:, None] + off_v.ravel()).ravel()
        rays[:, ax] = hi_ax
        down = np.zeros(3)
        down[ax] = -1.0
        hit = plate_under_points(st, rays, down, hi_ax - lo_ax).reshape(len(iu), n_sub)
        claimed = taken.setdefault(ax, np.zeros((*lines.shape, n_sub), dtype=bool))
        reach = max(1, int(math.ceil(2.0 * t1 / size[ax])))                 # same surface level of a neighbouring plate
        levels = [np.clip(k_out + dk, 0, n_ax - 1) for dk in range(-reach, reach + 1)]
        for kk in levels:
            hit &= ~claimed[iu, iv, kk]
        for kk in levels:
            claimed[iu, iv, kk] |= hit
        cover = hit.mean(axis=1)
        keep = cover > 0.0
        if not np.any(keep):
            continue
        ijk = [None, None, None]
        ijk[u_ax], ijk[v_ax], ijk[ax] = iu[keep], iv[keep], k_out[keep]
        area_proj = float(cover[keep].sum()) * size[u_ax] * size[v_ax]
        area_true = area_proj / max(abs(float(n_out[ax])), 0.35)
        p_mpa = float(st.surface_pressure_kpa) * 1e-3 * float(area_scale)   # 1 kPa = 1e-3 N/mm^2
        if abs(float(n_out[2])) >= 0.85:
            force = np.array([0.0, 0.0, -p_mpa * area_proj])
        else:
            force = -(p_mpa * area_true) * n_out.astype(np.float64)
        rows[idx] = {
            "name": str(getattr(st, "name", "") or f"plate_{idx}"),
            "elements": ijk[0] * (ny * nz) + ijk[1] * nz + ijk[2],
            "face_corners": np.flatnonzero(_HEX_CORNERS[:, ax] == (1 if sgn > 0 else 0)),
            "share": cover[keep] / float(cover[keep].sum()),
            "force_n": force,
            "area_mm2": area_proj if ax == 2 else area_true,
        }
    return [rows[i] for i in sorted(rows)]


def _plate_outer_normal(st: OrganicStroke) -> np.ndarray:
    """Unit normal of the loaded face of a plate stroke: upwards; for a vertical plate its thickness direction."""
    pts = np.asarray(st.points or [], dtype=np.float64)
    up = np.array([0.0, 0.0, 1.0])
    if pts.ndim != 2 or len(pts) < 2:
        return up
    t = pts[-1] - pts[0]
    t_len = float(np.linalg.norm(t))
    if t_len <= 1e-4:
        return up
    t = t / t_len
    pref = getattr(st, "plane_normal", None)
    v = np.zeros(3)
    if pref is not None:
        v = np.asarray(pref, dtype=np.float64)
        v = v - float(v @ t) * t
    if float(np.linalg.norm(v)) <= 1e-4:
        u = np.array([1.0, 0.0, 0.0]) if abs(float(t[2])) > 0.94 else np.cross(up, t)
        v = np.cross(t, u / max(float(np.linalg.norm(u)), 1e-9))
    v = v / max(float(np.linalg.norm(v)), 1e-9)
    return -v if abs(float(v[2])) >= 1e-4 and float(v[2]) < 0.0 else v


def _load_zone_adds_boss(ld: FunctionalZone, plate_strokes: List[OrganicStroke]) -> bool:
    """Return True if a 'load' zone should materialize as a solid boss block in FEM/SDF."""
    boss_flag = getattr(ld, "add_solid_boss", None)
    if boss_flag is False:
        return False
    if boss_flag is True:
        return True
    if not plate_strokes or float(getattr(ld, "hole_radius", 0.0) or 0.0) > 0.0:
        return True
    px = np.array([float(ld.center[0])], dtype=np.float32)
    py = np.array([float(ld.center[1])], dtype=np.float32)
    pz = np.array([float(ld.center[2])], dtype=np.float32)
    tol = max(float(ld.radius), float(ld.height) * 0.5, 2.0)
    for st in plate_strokes:
        if float(_stroke_sdf_single(px, py, pz, st, allow_dish=False)[0]) <= tol:
            return False
    return True


def bionic_solid_body_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    sb: FunctionalZone,
    spec: BionicSpec,
) -> np.ndarray:
    """
    Evaluate an organically morphed SDF for a `solid_body` zone when bionic/organic character is active:
    - Elongated `box` bars/stretchers/rails become sweeping vaulted Bezier arches with hourglass waist & flared ends.
    - Broad `box` plates (seats, backrests, tabletops) get leaf/pebble planform rounding & ergonomic saddle curvature.
    - `cylinder` legs/columns get organic S-curve limb sweep, hourglass waist, flared root/bone ends & biomimetic fluting.
    """
    if _is_exact_thickness_solid_body(sb):
        return zone_sdf(X, Y, Z, sb, use_hole=False)
    pattern = getattr(spec.bionic, "bio_pattern", "trabecular_bone")
    mode = getattr(spec.bionic, "construction_mode", "solid_shell")
    is_sculpt = spec.bionic.archetype == "organic_sculpt"
    if pattern == "solid" and mode == "solid_shell" and not is_sculpt:
        return zone_sdf(X, Y, Z, sb, use_hole=False)

    cx, cy, cz = sb.center
    dx = X - cx
    dy = Y - cy
    dz = Z - cz
    r = max(float(sb.radius), 1.0)
    half_h = max(float(sb.height) * 0.5, 1.0)

    if sb.shape == "box":
        rx = r
        ry = float(sb.hole_radius) if sb.hole_radius > 0.2 else r
        rz = half_h
        exts = [(rx, 0), (ry, 1), (rz, 2)]
        exts_sorted = sorted(exts, key=lambda t: t[0])
        min_ext, min_ax = exts_sorted[0]
        mid_ext, mid_ax = exts_sorted[1]
        max_ext, max_ax = exts_sorted[2]

        # 1) Elongated bar / rail / stretcher -> sweeping vaulted bionic arch
        if max_ext > 2.15 * mid_ext and mid_ext < max(spec.bounding_box_mm) * 0.16:
            p0 = np.array([cx, cy, cz], dtype=np.float32)
            p1 = np.array([cx, cy, cz], dtype=np.float32)
            p0[max_ax] -= max_ext * 0.98
            p1[max_ax] += max_ext * 0.98
            arch_off = np.zeros(3, dtype=np.float32)
            if max_ax != 2:
                # Horizontal rail/stretcher arches gracefully upward (+Z) and slightly toward/away from center
                arch_off[2] = float(np.clip(max_ext * 0.18, 6.0, max_ext * 0.30))
                if abs(cy) > 10.0 and max_ax == 0:
                    arch_off[1] = -np.sign(cy) * min(max_ext * 0.10, abs(cy) * 0.22)
                elif abs(cx) > 10.0 and max_ax == 1:
                    arch_off[0] = -np.sign(cx) * min(max_ext * 0.10, abs(cx) * 0.22)
            else:
                # Vertical bar arches outward away from center
                out_xy = np.array([cx, cy, 0.0], dtype=np.float32)
                n_xy = float(np.linalg.norm(out_xy))
                if n_xy > 5.0:
                    arch_off = (out_xy / n_xy) * (max_ext * 0.12)
            r_bar = max(mid_ext, min_ext)
            return _capsule_arch_sdf(
                X, Y, Z,
                p0, p1, arch_off,
                radius_start=r_bar * 1.24,
                radius_end=r_bar * 1.24,
                min_radius_mm=max(2.0, r_bar * 0.78),
                n_segments=10,
                flare_amp=0.32,
            )

        # 2) Broad panel / plate (e.g. seat, backrest, tabletop) -> organic leaf/pebble contour + ergonomic curvature
        if min_ax == 2:
            # Horizontal plate (XY planform, Z thickness)
            u1 = np.clip(dx / max(rx, 1.0), -1.5, 1.5)
            u2 = np.clip(dy / max(ry, 1.0), -1.5, 1.5)
            dz_erg = dz - rz * 0.52 * (0.45 * (u1 * u1) + 0.30 * (u2 * u2) - 0.28)
            rnd_plan = max(float(getattr(sb, "rounded_mm", 0.0)), min(rx, ry) * 0.42)
            q1 = np.abs(dx) - max(1.0, rx - rnd_plan)
            q2 = np.abs(dy) - max(1.0, ry - rnd_plan)
            d_plan = np.sqrt(np.maximum(q1, 0.0) ** 2 + np.maximum(q2, 0.0) ** 2) + np.minimum(np.maximum(q1, q2), 0.0) - rnd_plan
            # Taper thickness softly near the outer leaf rim
            rim_taper = np.clip(-d_plan / max(min(rx, ry) * 0.35, 4.0), 0.38, 1.08)
            d_thick = np.abs(dz_erg) - rz * rim_taper
            bevel = min(rz * 0.55, 6.0)
            qo1 = d_plan + bevel
            qo2 = d_thick + bevel
            return (np.sqrt(np.maximum(qo1, 0.0) ** 2 + np.maximum(qo2, 0.0) ** 2) + np.minimum(np.maximum(qo1, qo2), 0.0) - bevel).astype(np.float32)

        if min_ax == 1:
            # Vertical plate facing Y (XZ planform, Y thickness — e.g. chair backrest)
            u1 = np.clip(dx / max(rx, 1.0), -1.5, 1.5)
            u2 = np.clip(dz / max(rz, 1.0), -1.5, 1.5)
            sign_y = 1.0 if cy >= 0.0 else -1.0
            dy_erg = dy - sign_y * ry * 1.15 * (0.55 * (1.0 - np.minimum(u1 * u1, 1.2)) - 0.18 * (u2 * u2))
            # Leaf/shield crown taper (narrower near bottom junction, broader in upper lumbar/shoulder wing, arched top)
            rx_prof = rx * (0.94 + 0.12 * np.sin(np.clip(u2, -1.0, 1.0) * 1.2))
            rnd_plan = max(float(getattr(sb, "rounded_mm", 0.0)), min(rx, rz) * 0.44)
            q1 = np.abs(dx) - np.maximum(1.0, rx_prof - rnd_plan)
            q2 = np.abs(dz) - max(1.0, rz - rnd_plan)
            d_plan = np.sqrt(np.maximum(q1, 0.0) ** 2 + np.maximum(q2, 0.0) ** 2) + np.minimum(np.maximum(q1, q2), 0.0) - rnd_plan
            rim_taper = np.clip(-d_plan / max(min(rx, rz) * 0.35, 4.0), 0.42, 1.08)
            d_thick = np.abs(dy_erg) - ry * rim_taper
            bevel = min(ry * 0.55, 6.0)
            qo1 = d_plan + bevel
            qo2 = d_thick + bevel
            return (np.sqrt(np.maximum(qo1, 0.0) ** 2 + np.maximum(qo2, 0.0) ** 2) + np.minimum(np.maximum(qo1, qo2), 0.0) - bevel).astype(np.float32)

        if min_ax == 0:
            # Vertical plate facing X (YZ planform, X thickness)
            u1 = np.clip(dy / max(ry, 1.0), -1.5, 1.5)
            u2 = np.clip(dz / max(rz, 1.0), -1.5, 1.5)
            sign_x = 1.0 if cx >= 0.0 else -1.0
            dx_erg = dx - sign_x * rx * 1.10 * (0.50 * (1.0 - np.minimum(u1 * u1, 1.2)) - 0.15 * (u2 * u2))
            rnd_plan = max(float(getattr(sb, "rounded_mm", 0.0)), min(ry, rz) * 0.44)
            q1 = np.abs(dy) - max(1.0, ry - rnd_plan)
            q2 = np.abs(dz) - max(1.0, rz - rnd_plan)
            d_plan = np.sqrt(np.maximum(q1, 0.0) ** 2 + np.maximum(q2, 0.0) ** 2) + np.minimum(np.maximum(q1, q2), 0.0) - rnd_plan
            rim_taper = np.clip(-d_plan / max(min(ry, rz) * 0.35, 4.0), 0.42, 1.08)
            d_thick = np.abs(dx_erg) - rx * rim_taper
            bevel = min(rx * 0.55, 6.0)
            qo1 = d_plan + bevel
            qo2 = d_thick + bevel
            return (np.sqrt(np.maximum(qo1, 0.0) ** 2 + np.maximum(qo2, 0.0) ** 2) + np.minimum(np.maximum(qo1, qo2), 0.0) - bevel).astype(np.float32)

    if sb.shape == "cylinder":
        if sb.axis == "x":
            ax_coord, t1, t2 = dx, dy, dz
            c1, c2 = cy, cz
        elif sb.axis == "y":
            ax_coord, t1, t2 = dy, dx, dz
            c1, c2 = cx, cz
        else:
            ax_coord, t1, t2 = dz, dx, dy
            c1, c2 = cx, cy

        u = np.clip(ax_coord / max(half_h, 1.0), -1.15, 1.15)
        u_clamped = np.clip(u, -1.0, 1.0)
        c_norm = float(np.hypot(c1, c2))
        if c_norm > 4.0:
            dir1, dir2 = c1 / c_norm, c2 / c_norm
        else:
            dir1, dir2 = 1.0, 0.0

        # Graceful organic S-curve limb/root sweep along shaft
        bow_amp = min(r * 0.78, half_h * 0.088)
        bow = bow_amp * np.sin(u_clamped * 1.5708) * (1.0 - 0.55 * (u_clamped * u_clamped))
        t1_c = t1 - bow * dir1
        t2_c = t2 - bow * dir2

        # Hourglass cortical waist (-18%) + flared root/epiphysis ends (+36%)
        flare = 1.0 - 0.18 * (1.0 - u_clamped * u_clamped) + 0.36 * (u_clamped ** 4)
        theta = np.arctan2(t2_c, t1_c)
        if pattern in ("arboreal_canopy", "plant_venation"):
            flute = 1.0 + 0.16 * (0.35 + 0.65 * (u_clamped * u_clamped)) * np.cos(4.0 * theta + 1.8 * u_clamped)
        elif pattern == "bamboo_nodes":
            flute = 1.0 + 0.18 * (np.cos(u_clamped * np.pi * 3.0) ** 8)
        elif pattern in ("trabecular_bone", "voronoi_truss"):
            flute = 1.0 + 0.11 * np.cos(3.0 * theta + 1.3 * u_clamped)
        else:
            flute = 1.0

        r_eff = np.maximum(1.5, r * flare * flute)
        radial = np.sqrt(t1_c * t1_c + t2_c * t2_c) - r_eff
        axial = np.abs(ax_coord) - half_h
        outside = np.sqrt(np.maximum(radial, 0.0) ** 2 + np.maximum(axial, 0.0) ** 2)
        inside = np.minimum(np.maximum(radial, axial), 0.0)
        return (outside + inside).astype(np.float32)

    return zone_sdf(X, Y, Z, sb, use_hole=False)


def _infer_ground_leg_geometry(
    spec: BionicSpec,
    gz: FunctionalZone,
    cent_xy: Optional[Tuple[float, float]] = None,
) -> Dict[str, Any]:
    """Infer incoming leg radius, outward XY direction, base point, and axis slope for a ground-contact footpad."""
    cx, cy, cz = float(gz.center[0]), float(gz.center[1]), float(gz.center[2])
    r_base = max(float(gz.radius), 2.5)
    r_leg = r_base * 0.85
    dir_x, dir_y = 0.0, 0.0
    has_dir = False

    if cent_xy is not None:
        vx = cx - float(cent_xy[0])
        vy = cy - float(cent_xy[1])
        vn = float(np.hypot(vx, vy))
        if vn > 1.5:
            dir_x, dir_y, has_dir = vx / vn, vy / vn, True

    xy_tol = max(r_base * 2.5, 18.0)
    z_tol = max(float(gz.height) * 3.0, r_base * 2.2, 14.0)
    has_leg = False
    best_dist = float("inf")
    leg_x0, leg_y0, leg_z0 = cx, cy, cz
    slope_x, slope_y = 0.0, 0.0

    for st in spec.strokes:
        if st.kind == "cutout" or not st.points:
            continue
        p0 = st.points[0]
        p1 = st.points[-1]
        d0_xy = float(np.hypot(p0[0] - cx, p0[1] - cy))
        d1_xy = float(np.hypot(p1[0] - cx, p1[1] - cy))
        endpoints: List[Tuple[Tuple[float, float, float], Optional[Tuple[float, float, float]], float]] = []
        if d0_xy <= xy_tol and abs(float(p0[2]) - cz) <= z_tol:
            r_leg = max(r_leg, float(st.radius_start)) if has_leg else float(st.radius_start)
            endpoints.append((p0, st.points[1] if len(st.points) >= 2 else None, float(st.radius_start)))
        if len(st.points) >= 2 and d1_xy <= xy_tol and abs(float(p1[2]) - cz) <= z_tol:
            r_leg = max(r_leg, float(st.radius_end)) if has_leg else float(st.radius_end)
            endpoints.append((p1, st.points[-2], float(st.radius_end)))

        for p_end, p_next, r_end in endpoints:
            has_leg = True
            dist3 = float(np.sqrt((p_end[0] - cx) ** 2 + (p_end[1] - cy) ** 2 + (p_end[2] - cz) ** 2))
            if dist3 < best_dist:
                best_dist = dist3
                leg_x0, leg_y0, leg_z0 = float(p_end[0]), float(p_end[1]), float(p_end[2])
                r_leg = max(2.2, float(r_end))
                if p_next is not None:
                    dz_seg = float(p_next[2]) - float(p_end[2])
                    if dz_seg > 2.0:
                        sx = (float(p_next[0]) - float(p_end[0])) / dz_seg
                        sy = (float(p_next[1]) - float(p_end[1])) / dz_seg
                        s_norm = float(np.hypot(sx, sy))
                        if s_norm > 0.85:
                            sx *= 0.85 / s_norm
                            sy *= 0.85 / s_norm
                        slope_x, slope_y = sx, sy
                    else:
                        slope_x, slope_y = 0.0, 0.0
            if not has_dir and p_next is not None:
                vx = float(p_end[0] - p_next[0])
                vy = float(p_end[1] - p_next[1])
                vn = float(np.hypot(vx, vy))
                if vn > 1e-3:
                    dir_x, dir_y, has_dir = vx / vn, vy / vn, True

    for sb in spec.zones:
        if sb.role != "solid_body":
            continue
        d_xy = float(np.hypot(sb.center[0] - cx, sb.center[1] - cy))
        z_bot_sb = float(sb.center[2]) - float(sb.height) * 0.5
        if d_xy <= max(float(sb.radius) + r_base, 14.0) and abs(z_bot_sb - cz) <= z_tol:
            if float(sb.height) > float(gz.height) * 1.5:
                r_leg = max(r_leg, float(sb.radius)) if has_leg else float(sb.radius)
                has_leg = True
            else:
                r_leg = max(r_leg, float(sb.radius))

    return {
        "r_leg": float(r_leg),
        "dir_x": float(dir_x),
        "dir_y": float(dir_y),
        "has_dir": bool(has_dir),
        "has_leg": bool(has_leg),
        "leg_x0": float(leg_x0),
        "leg_y0": float(leg_y0),
        "leg_z0": float(leg_z0),
        "slope_x": float(slope_x),
        "slope_y": float(slope_y),
    }


def _infer_ground_leg_radius_and_dir(
    spec: BionicSpec,
    gz: FunctionalZone,
    cent_xy: Optional[Tuple[float, float]] = None,
) -> Tuple[float, float, float, bool]:
    """Infer incoming leg radius [mm] and outward splay XY direction for a ground-contact footpad."""
    g = _infer_ground_leg_geometry(spec, gz, cent_xy=cent_xy)
    return float(g["r_leg"]), float(g["dir_x"]), float(g["dir_y"]), bool(g["has_dir"])


def _rod_lying_here(spec: BionicSpec, gz: FunctionalZone) -> Optional[float]:
    """Radius of a rod that passes over this foot and does not end in it, None without one."""
    c, best = np.asarray(gz.center, float), None
    for st in spec.strokes:
        if st.kind != "spine" or len(st.points) < 3:
            continue
        p = np.asarray(st.points, float)
        if min(np.linalg.norm(p[0] - c), np.linalg.norm(p[-1] - c)) <= 2.0 * float(gz.radius):
            continue
        smp = _stroke_samples(st)
        q = np.asarray([a for a, _r in smp], float)
        i = int(np.linalg.norm(q - c, axis=1).argmin())
        r = float(smp[i][1])
        if float(np.linalg.norm(q[i] - c)) <= 1.2 * r + 0.5 * float(gz.height):
            best = r if best is None else max(best, r)
    return best


def _plate_stands_here(spec: BionicSpec, gz: FunctionalZone, z_ground: float) -> bool:
    """Does a thick plate reach the floor by itself at this foot?"""
    q = np.array([[[[float(gz.center[0])]]], [[[float(gz.center[1])]]], [[[float(z_ground) + 0.6 * float(gz.height)]]]], dtype=np.float32)
    return any(float(_eval_stroke_direct(q[0], q[1], q[2], st, _stroke_samples(st))[0, 0, 0]) <= 0.0 for st in spec.strokes if st.kind == "plate" and len(st.points) > 1)


def _ground_pad_params(
    spec: BionicSpec,
    gz: FunctionalZone,
    z_ground: float,
    voxel_mm: float,
    cent_xy: Optional[Tuple[float, float]] = None,
    load_shares: Optional[Dict[str, float]] = None,
    n_gz: int = 1,
) -> Dict[str, Any]:
    """Compute shared bionic paw/footpad geometry parameters for SDF and contact-stress fields."""
    cx, cy, cz = float(gz.center[0]), float(gz.center[1]), float(gz.center[2])
    r_base = max(float(gz.radius), 2.5)
    leg_geom = _infer_ground_leg_geometry(spec, gz, cent_xy=cent_xy)
    r_leg = float(leg_geom["r_leg"])
    ux, uy, has_dir = float(leg_geom["dir_x"]), float(leg_geom["dir_y"]), bool(leg_geom["has_dir"])
    has_leg = bool(leg_geom["has_leg"])

    share_scale = 1.0
    if load_shares and gz.name in load_shares:
        rel = float(load_shares[gz.name]) * max(1, n_gz)
        share_scale = float(np.clip(0.96 + 0.10 * (rel - 1.0), 0.93, 1.10))

    if has_leg:
        r_neck = max(min(r_leg * 0.94, r_base * 0.95), 2.2)
        r_bot_raw = max(r_base * 1.24, r_leg * 1.72, r_leg + 3.0) * share_scale
        r_bot = min(r_bot_raw, max(r_base * 1.25, min(r_leg * 1.50, r_base * 1.35)))
        pad_h = float(np.clip(max(float(gz.height) * 1.30, (r_bot - r_neck) * 1.75, float(voxel_mm) * 3.6), 6.8, 9.6))
        leg_z0 = float(leg_geom["leg_z0"])
        if leg_z0 > z_ground + pad_h * 0.85:
            eff_h = float(min(11.5, max(pad_h, (leg_z0 - z_ground) + r_leg * 0.6)))
        else:
            eff_h = pad_h
        z_top = z_ground + eff_h
        dz_above_p0 = max(0.0, z_top - leg_z0)
        x_top = float(leg_geom["leg_x0"]) + float(leg_geom["slope_x"]) * dz_above_p0
        y_top = float(leg_geom["leg_y0"]) + float(leg_geom["slope_y"]) * dz_above_p0
        shift_xy = float(np.hypot(x_top - cx, y_top - cy))
        max_shift = eff_h * 0.85
        if shift_xy > max_shift and shift_xy > 1e-6:
            x_top = cx + (x_top - cx) * (max_shift / shift_xy)
            y_top = cy + (y_top - cy) * (max_shift / shift_xy)
        d_toe = 0.10 * max(0.0, r_bot - r_neck) if has_dir else 0.0
    else:
        r_neck = max(r_base * 0.95, 2.5)
        r_bot = max(r_base * 1.06 * share_scale, r_base + 1.2)
        eff_h = max(float(gz.height), float(voxel_mm) * 3.2, 5.0)
        r_lying = _rod_lying_here(spec, gz)
        if r_lying is not None and gz.shape != "box":                # a root that runs on along the floor widens a little; a post round it would be a lump
            r_leg = r_lying
            r_neck, r_bot = max(0.7 * r_lying, 2.0), max(min(1.2 * r_lying, r_base), 2.5)
            eff_h = max(0.9 * r_lying, 4.0)
        elif gz.shape != "box" and getattr(spec.bionic, "even_smoothing", False) and _plate_stands_here(spec, gz, z_ground):
            r_neck, r_bot = 0.7 * r_base, r_base                     # a bench that stands with its own body: a low sole that runs out thin, no drum under it
            eff_h = max(1.2 * float(gz.height), 1.8 * float(voxel_mm), 3.0)
        x_top, y_top = cx, cy
        d_toe = 0.0

    return {
        "cx": cx,
        "cy": cy,
        "cz": cz,
        "x_top": float(x_top),
        "y_top": float(y_top),
        "r_base": r_base,
        "r_leg": r_leg,
        "r_neck": float(r_neck),
        "r_bot": float(r_bot),
        "eff_h": float(eff_h),
        "d_toe": float(d_toe),
        "ux": ux,
        "uy": uy,
        "has_dir": has_dir,
        "has_leg": has_leg,
        "share_scale": share_scale,
    }


def _eval_single_ground_pad_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    gz: FunctionalZone,
    z_ground: float,
    params: Dict[str, Any],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Evaluate SDF and normalized flare coordinates for one ground-contact bionic paw."""
    t = np.clip((Z - z_ground) / params["eff_h"], 0.0, 1.0)
    t_flare = np.clip((t - 0.12) / 0.88, 0.0, 1.0)
    flare_curve = (1.0 - t_flare) ** 1.85
    axis_blend = t ** 1.12
    toe_shift = params["d_toe"] * ((1.0 - t) ** 2.0)
    cx_z = params["cx"] + (params["x_top"] - params["cx"]) * axis_blend + params["ux"] * toe_shift
    cy_z = params["cy"] + (params["y_top"] - params["cy"]) * axis_blend + params["uy"] * toe_shift
    dx = X - cx_z
    dy = Y - cy_z

    if gz.shape == "box":
        rx0 = params["r_base"]
        ry0 = float(gz.hole_radius) if gz.hole_radius > 0.2 else rx0
        if params["has_leg"]:
            rx_neck = max(min(rx0 * 0.95, params["r_leg"] * 0.94), 2.2)
            ry_neck = max(min(ry0 * 0.95, params["r_leg"] * 0.94), 2.2)
            rx_bot = min(max(rx0 * 1.16, params["r_leg"] * 1.56, params["r_leg"] + 2.5) * params["share_scale"], max(params["r_leg"] * 1.82, rx0 * 1.24))
            ry_bot = min(max(ry0 * 1.16, params["r_leg"] * 1.56, params["r_leg"] + 2.5) * params["share_scale"], max(params["r_leg"] * 1.82, ry0 * 1.24))
        else:
            rx_neck = max(rx0 * 0.95, 2.5)
            ry_neck = max(ry0 * 0.95, 2.5)
            rx_bot = max(rx0 * 1.06 * params["share_scale"], rx0 + 1.2)
            ry_bot = max(ry0 * 1.06 * params["share_scale"], ry0 + 1.2)
        rx_prof = rx_neck + (rx_bot - rx_neck) * flare_curve
        ry_prof = ry_neck + (ry_bot - ry_neck) * flare_curve
        rnd = min(min(rx0, ry0) * 0.45, max(float(getattr(gz, "rounded_mm", 0.0)), min(rx0, ry0) * 0.25))
        qx = np.abs(dx) - np.maximum(0.5, rx_prof - rnd)
        qy = np.abs(dy) - np.maximum(0.5, ry_prof - rnd)
        radial = (
            np.sqrt(np.maximum(qx, 0.0) ** 2 + np.maximum(qy, 0.0) ** 2)
            + np.minimum(np.maximum(qx, qy), 0.0)
            - rnd
        )
        r_prof = np.maximum(rx_prof, ry_prof)
    else:
        r_prof = params["r_neck"] + (params["r_bot"] - params["r_neck"]) * flare_curve
        if params["has_dir"] and params["has_leg"]:
            d_lon = dx * params["ux"] + dy * params["uy"]
            d_lat = -dx * params["uy"] + dy * params["ux"]
            elong_lon = 1.0 + 0.06 * flare_curve
            radial = np.sqrt((d_lon / elong_lon) ** 2 + d_lat ** 2) - r_prof
        else:
            radial = np.sqrt(dx * dx + dy * dy) - r_prof

    axial = np.maximum(z_ground - Z, Z - (z_ground + params["eff_h"]))
    d_pad = np.sqrt(np.maximum(radial, 0.0) ** 2 + np.maximum(axial, 0.0) ** 2) + np.minimum(
        np.maximum(radial, axial), 0.0
    )
    r_axis = np.sqrt(dx * dx + dy * dy)
    if gz.shape == "cylinder" and 0.2 < float(gz.hole_radius) < float(gz.radius) - 0.5:
        d_pad = np.maximum(d_pad, -(r_axis - float(gz.hole_radius)))
    return d_pad.astype(np.float32), t.astype(np.float32), r_prof.astype(np.float32), r_axis.astype(np.float32), flare_curve.astype(np.float32)


def build_ground_contact_pads_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    spec: BionicSpec,
    voxel_mm: float,
    load_shares: Optional[Dict[str, float]] = None,
) -> Tuple[np.ndarray, Optional[float]]:
    """
    Build flared, flat-bottomed bionic ground-contact paws ("łapy") resting coplanar on `z_ground`.
    Eliminates suboptimal rounded capsule leg endings by creating directional Mattheck root-flared
    pads that smoothly transition from the leg/strut into a wide, flat ground-bearing footprint.
    """
    ground_zones = get_ground_contact_zones(spec)
    if not ground_zones:
        return np.full_like(X, 1e6, dtype=np.float32), None

    z_ground = get_ground_plane_z(spec, ground_zones)
    if z_ground is None:
        return np.full_like(X, 1e6, dtype=np.float32), None

    pads_sdf = np.full_like(X, 1e6, dtype=np.float32)
    n_gz = max(1, len(ground_zones))
    cent_xy: Optional[Tuple[float, float]] = None
    if len(ground_zones) >= 2:
        cent_xy = (
            float(np.mean([float(g.center[0]) for g in ground_zones])),
            float(np.mean([float(g.center[1]) for g in ground_zones])),
        )

    for gz in ground_zones:
        params = _ground_pad_params(
            spec, gz, float(z_ground), voxel_mm, cent_xy=cent_xy, load_shares=load_shares, n_gz=n_gz
        )
        d_pad, _t, _rp, _ra, _fc = _eval_single_ground_pad_sdf(X, Y, Z, gz, float(z_ground), params)
        pads_sdf = np.minimum(pads_sdf, d_pad)

    return pads_sdf.astype(np.float32), float(z_ground)


def _point_load_scale_correction(spec: BionicSpec) -> float:
    """FEM uses physical element edge h_real = elem_mm * model_scale, so stresses are already physical MPa."""
    return 1.0


def evaluate_ground_contact_stress_grid(
    spec: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    ground_stats: Dict[str, Any],
    voxel_mm: float,
    ref_body_vm: Optional[float] = None,
) -> np.ndarray:
    """
    Evaluate physical ground-contact bearing, shear, and root-flare Von Mises stress [MPa]
    across all ground-contact footpads ("łapy") from solved FEM nodal reactions.
    """
    out = np.zeros(X.shape, dtype=np.float32)
    ground_zones = get_ground_contact_zones(spec)
    contacts = list(ground_stats.get("ground_contacts") or [])
    if not ground_zones or not contacts:
        return out

    z_ground = get_ground_plane_z(spec, ground_zones)
    if z_ground is None:
        return out

    scale = max(1.0, float(getattr(spec.loads, "model_scale", 1.0)))
    stress_scale = _point_load_scale_correction(spec)
    c_by_name = {c.get("name"): c for c in contacts if c.get("name")}
    load_shares = {
        c["name"]: float(c.get("load_share_pct", 0.0)) / 100.0
        for c in contacts
        if c.get("name")
    }
    n_gz = max(1, len(ground_zones))
    cent_xy: Optional[Tuple[float, float]] = None
    if len(ground_zones) >= 2:
        cent_xy = (
            float(np.mean([float(g.center[0]) for g in ground_zones])),
            float(np.mean([float(g.center[1]) for g in ground_zones])),
        )

    for gz in ground_zones:
        c = c_by_name.get(gz.name)
        if not c:
            continue
        fn = abs(float(c.get("normal_force_n", 0.0)))
        ft = float(c.get("shear_force_n", 0.0))
        if fn + ft < 1e-4:
            continue

        params = _ground_pad_params(
            spec, gz, float(z_ground), voxel_mm, cent_xy=cent_xy, load_shares=load_shares, n_gz=n_gz
        )
        d_pad, t, r_prof, r_axis, _fc = _eval_single_ground_pad_sdf(X, Y, Z, gz, float(z_ground), params)

        area_geom = float(np.pi * params["r_bot"] * params["r_bot"] * (1.06 if (params["has_dir"] and params["has_leg"]) else 1.0))
        area_eff = max(float(c.get("contact_area_mm2", 0.0)), area_geom, 1.0)
        area_eff_scaled = area_eff * (scale ** 2)
        flare_area_ratio = float(
            np.clip((params["r_neck"] / max(params["r_bot"], params["r_neck"], 1e-3)) ** 1.4, 0.42, 0.85)
        )
        p0 = fn / area_eff_scaled
        tau0 = ft / area_eff_scaled
        vm_sole_nom = float(np.hypot(p0, np.sqrt(3.0) * tau0)) * flare_area_ratio * stress_scale

        rho_r = np.clip(r_axis / np.maximum(r_prof, 1e-3), 0.0, 1.4)
        sole_profile = vm_sole_nom * (
            0.82
            + 0.38 * np.exp(-((rho_r / 0.55) ** 2))
            + 0.26 * np.exp(-(((rho_r - 0.84) / 0.24) ** 2))
        )
        if ref_body_vm is not None and ref_body_vm > 0.0:
            pad_vm_cap = float(0.78 * ref_body_vm)
            if scale <= 1.05:
                pad_vm_cap = max(pad_vm_cap, 0.18)
            sole_profile = np.minimum(sole_profile, pad_vm_cap)
        # Taper ground-contact bearing profile smoothly into the Hex8 leg shaft field (no artificial neck spike)
        sole_fade = np.clip(1.0 - t, 0.0, 1.0) ** 1.25
        pad_vm = sole_profile * sole_fade

        in_pad = (
            (d_pad <= max(float(voxel_mm) * 1.45, 2.0))
            & (Z >= float(z_ground) - max(float(voxel_mm) * 0.65, 0.8))
            & (Z <= float(z_ground) + params["eff_h"] + float(voxel_mm))
        )
        out = np.where(in_pad, np.maximum(out, pad_vm.astype(np.float32)), out)

    return out.astype(np.float32)


def build_bionic_member_gussets_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    spec: BionicSpec,
    voxel_mm: float,
) -> np.ndarray:
    """
    Grow diverging organic root/branch gusset arches between adjacent `solid_body` members
    (e.g., chair legs/posts branching smoothly into the underside of the seat and backrest,
    plus an under-seat vaulted root X-canopy).
    """
    gusset_sdf = np.full_like(X, 1e6, dtype=np.float32)
    solid_bodies = [
        z for z in spec.zones
        if z.role == "solid_body" and not bool(getattr(z, "preserve_exact_thickness", False))
    ]
    if len(solid_bodies) < 2:
        return gusset_sdf

    max_dim = max(spec.bounding_box_mm)
    keep_outs = [z for z in spec.zones if z.role == "keep_out"]
    cyls = [z for z in solid_bodies if z.shape == "cylinder"]
    boxes = [z for z in solid_bodies if z.shape == "box"]
    blend_k = max(1.2 * float(voxel_mm), float(spec.bionic.organic_blend_radius) * 0.85)

    # Identify broad plates vs thin bars among boxes
    plates: List[FunctionalZone] = []
    for b in boxes:
        rx = float(b.radius)
        ry = float(b.hole_radius) if b.hole_radius > 0.2 else rx
        rz = float(b.height) * 0.5
        s_dims = sorted([rx, ry, rz])
        if s_dims[2] <= 2.25 * s_dims[1] or s_dims[1] >= max_dim * 0.14:
            plates.append(b)

    for cyl in cyls:
        cx, cy, cz = cyl.center
        r_c = max(float(cyl.radius), 3.0)
        h_c = max(float(cyl.height) * 0.5, 5.0)
        for pl in plates:
            px, py, pz = pl.center
            rx = float(pl.radius)
            ry = float(pl.hole_radius) if pl.hole_radius > 0.2 else rx
            rz = float(pl.height) * 0.5

            # Check if cylinder endpoint or shaft is near this plate
            z_top = cz + h_c
            z_bot = cz - h_c
            near_z = (abs(z_top - pz) < rz + h_c * 0.45) or (abs(z_bot - pz) < rz + h_c * 0.45) or (z_bot <= pz <= z_top)
            near_xy = (abs(cx - px) <= rx + r_c * 2.5) and (abs(cy - py) <= ry + r_c * 2.5)
            if not (near_z and near_xy):
                continue

            if rz < min(rx, ry) * 0.6:
                # Horizontal plate (e.g. chair seat): branch from 42% along leg shaft into 2 spread points on seat
                p_leg = np.array([cx, cy, cz + (0.22 * h_c if cz < pz else -0.22 * h_c)], dtype=np.float32)
                t_A = np.array([px + 0.42 * (cx - px), cy, pz], dtype=np.float32)
                t_B = np.array([cx, py + 0.42 * (cy - py), pz], dtype=np.float32)
                for p_target in (t_A, t_B):
                    span = float(np.linalg.norm(p_target - p_leg))
                    if span < 8.0:
                        continue
                    off = np.array([0.0, 0.0, 0.16 * span * (1.0 if cz < pz else -1.0)], dtype=np.float32)
                    off = _deflect_midpoint_around_obstacles(p_leg, p_target, off, keep_outs)
                    arch = _capsule_arch_sdf(
                        X, Y, Z, p_leg, p_target, off,
                        radius_start=r_c * 0.92,
                        radius_end=max(r_c * 0.75, rz * 0.85),
                        min_radius_mm=max(voxel_mm * 1.4, r_c * 0.62),
                        n_segments=8,
                        flare_amp=0.22,
                    )
                    gusset_sdf = _smin(gusset_sdf, arch, blend_k)
            else:
                # Vertical plate (e.g. chair backrest): branch from post into center-winged ribs of backrest
                p_post = np.array([cx, cy, cz], dtype=np.float32)
                p_mid = np.array([px + 0.35 * (cx - px), py, pz], dtype=np.float32)
                span = float(np.linalg.norm(p_mid - p_post))
                if span >= 8.0:
                    off = np.array([0.0, 0.0, 0.15 * span], dtype=np.float32)
                    off = _deflect_midpoint_around_obstacles(p_post, p_mid, off, keep_outs)
                    arch = _capsule_arch_sdf(
                        X, Y, Z, p_post, p_mid, off,
                        radius_start=r_c * 0.88,
                        radius_end=r_c * 0.74,
                        min_radius_mm=max(voxel_mm * 1.4, r_c * 0.58),
                        n_segments=8,
                        flare_amp=0.20,
                    )
                    gusset_sdf = _smin(gusset_sdf, arch, blend_k)

    # Under-seat vaulted root X-canopy only for open truss/lattice or box-only layouts (avoid cluttering sculpted 4-leg chairs)
    horiz_plates = [
        p for p in plates
        if (float(p.height) * 0.5) < min(float(p.radius), float(p.hole_radius) if p.hole_radius > 0.2 else float(p.radius)) * 0.6
    ]
    c_mode_g = getattr(spec.bionic, "construction_mode", "solid_shell")
    active_modes_g = resolve_active_construction_modes(spec)
    vaulted_modes_g = {
        "skeletal_truss",
        "openwork_lattice",
        "double_skin",
        "hyper_spatial",
        "graded_cellular",
        "geodesic_diagrid",
        "tension_membrane",
    }
    if horiz_plates and len(cyls) >= 3 and (bool(set(active_modes_g) & vaulted_modes_g) or c_mode_g in vaulted_modes_g or len(spec.strokes) == 0):
        seat = horiz_plates[0]
        sx, sy, sz = seat.center
        s_rz = float(seat.height) * 0.5
        lower_legs = [c for c in cyls if c.center[2] < sz - s_rz]
        if len(lower_legs) >= 3:
            hub = np.array([sx, sy, sz - max(s_rz * 2.5, max_dim * 0.055)], dtype=np.float32)
            for leg in lower_legs:
                lx, ly, lz = leg.center
                r_l = max(float(leg.radius), 3.0)
                p_l = np.array([lx, ly, lz + float(leg.height) * 0.12], dtype=np.float32)
                span = float(np.linalg.norm(hub - p_l))
                if span > 12.0:
                    off = np.array([0.0, 0.0, 0.18 * span], dtype=np.float32)
                    arch = _capsule_arch_sdf(
                        X, Y, Z, p_l, hub, off,
                        radius_start=r_l * 0.85,
                        radius_end=r_l * 0.95,
                        min_radius_mm=max(voxel_mm * 1.4, r_l * 0.62),
                        n_segments=9,
                        flare_amp=0.24,
                    )
                    gusset_sdf = _smin(gusset_sdf, arch, blend_k)

    return gusset_sdf.astype(np.float32)


def build_skeletal_truss_sdf(
    spec: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    rho_fem: Optional[np.ndarray] = None,
    strut_scale: float = 1.0,
    chords_only: bool = False,
) -> np.ndarray:
    """
    Build a 3D biomimetic Pratt/Warren spaceframe truss SDF along anchor->load force paths
    with obstacle deflection, lateral twin-rail bracing for wide bosses, and filleted junctions.
    """
    anchors = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
    loads = [z for z in spec.zones if z.role == "load"]
    keep_outs = [z for z in spec.zones if z.role == "keep_out"]

    max_dim = max(spec.bounding_box_mm)
    spec = apply_effective_load_direction(spec)
    pattern = getattr(spec.bionic, "bio_pattern", "trabecular_bone")
    c_mode_tr = getattr(spec.bionic, "construction_mode", "solid_shell")
    active_modes_tr = resolve_active_construction_modes(spec)
    eff_spatial = effective_spatial_freedom(spec, active_modes_tr)
    flair = float(np.clip(getattr(spec.bionic, "bionic_flair", 0.55), 0.0, 1.0))
    flair_truss = 0.45 + 0.80 * flair
    sf_boost = float(np.clip(0.92 + 0.075 * getattr(spec.optimizer, "target_safety_factor", 2.0), 0.90, 1.38))
    min_r = max(1.65 * voxel_mm, 1.45)
    base_r = max(min_r * 1.15, min(spec.bionic.cortical_shell_mm * 1.15, max_dim * 0.026)) * float(strut_scale) * sf_boost
    blend_k = max(2.2, base_r * 0.9, voxel_mm * 1.6)
    truss_sdf = np.full_like(X, 1e6, dtype=np.float32)

    g_vec = np.array(spec.loads.gravity_dir, dtype=np.float32) * float(spec.loads.gravity_g)
    w_rad = np.radians(spec.loads.wind_dir_deg)
    w_vec = np.array([np.cos(w_rad), np.sin(w_rad), 0.0], dtype=np.float32) * float(spec.loads.wind_kpa * 40.0)

    if not anchors or not loads:
        # Fallback spaceframe: weave arches across available anchor/load/solid_body/stroke hubs if sparse
        hub_pts: List[np.ndarray] = [np.array(z.center, dtype=np.float32) for z in (anchors + loads)]
        for sb in [z for z in spec.zones if z.role == "solid_body"]:
            hub_pts.append(np.array(sb.center, dtype=np.float32))
        for st in spec.strokes:
            if st.kind != "cutout" and len(st.points) >= 2:
                hub_pts.append(np.array(st.points[0], dtype=np.float32))
                hub_pts.append(np.array(st.points[-1], dtype=np.float32))
        if len(hub_pts) >= 2:
            r_hb = max(min_r * 1.05, base_r * 0.82)
            for i in range(len(hub_pts)):
                dists_h = [(float(np.linalg.norm(hub_pts[i] - hub_pts[j])), j) for j in range(len(hub_pts)) if j != i]
                dists_h.sort()
                for d_hb, j in dists_h[:2]:
                    if i < j and max_dim * 0.10 <= d_hb <= max_dim * 0.95:
                        camber = np.array([0.0, 0.0, 0.14 * d_hb * (1.0 + 0.5 * eff_spatial) * flair_truss], dtype=np.float32)
                        off_h = _deflect_midpoint_around_obstacles(hub_pts[i], hub_pts[j], camber, keep_outs)
                        if not _point_hits_keepout(0.5 * (hub_pts[i] + hub_pts[j]) + off_h * 0.5, keep_outs, pad_mm=r_hb + 1.5):
                            bar_h = _capsule_arch_sdf(X, Y, Z, hub_pts[i], hub_pts[j], off_h, r_hb, r_hb, min_r, n_segments=8, flare_amp=0.14 * flair_truss)
                            truss_sdf = _smin(truss_sdf, bar_h, blend_k)
        return truss_sdf

    for anc in anchors:
        p_anc = np.array(anc.center, dtype=np.float32)
        for ld in loads:
            p_ld = np.array(ld.center, dtype=np.float32)
            span_vec = p_ld - p_anc
            span_len = float(np.linalg.norm(span_vec))
            if span_len < 4.0:
                continue
            span_dir = span_vec / span_len

            f_vec = np.array(ld.force_vector, dtype=np.float32) * float(spec.loads.dynamic_factor) + g_vec * 35.0 + w_vec
            f_norm = float(np.linalg.norm(f_vec))
            f_dir = f_vec / f_norm if f_norm > 1e-3 else np.array([0.0, 0.0, -1.0], dtype=np.float32)

            ortho = f_dir - np.dot(f_dir, span_dir) * span_dir
            ortho_norm = float(np.linalg.norm(ortho))
            if ortho_norm > 1e-3:
                ortho = ortho / ortho_norm
            else:
                up = np.array([0.0, 0.0, 1.0], dtype=np.float32)
                if abs(float(span_dir[2])) > 0.85:
                    up = np.array([1.0, 0.0, 0.0], dtype=np.float32)
                ortho = np.cross(span_dir, up)
                ortho = ortho / max(float(np.linalg.norm(ortho)), 1e-4)

            lat = np.cross(span_dir, ortho)
            lat_norm = float(np.linalg.norm(lat))
            lat = lat / lat_norm if lat_norm > 1e-4 else np.array([0.0, 1.0, 0.0], dtype=np.float32)

            # Determine if flanges/bosses are wide along lateral axis (creating dual-plane 3D spaceframe)
            def _axis_proj(zone: FunctionalZone, vec: np.ndarray) -> float:
                ax_map = {"x": np.array([1.0, 0.0, 0.0]), "y": np.array([0.0, 1.0, 0.0]), "z": np.array([0.0, 0.0, 1.0])}
                ax_v = ax_map.get(zone.axis, np.array([0.0, 0.0, 1.0]))
                align = abs(float(np.dot(ax_v, vec)))
                return align * (zone.height * 0.5) + (1.0 - align) * zone.radius

            w_anc = _axis_proj(anc, lat)
            w_ld = _axis_proj(ld, lat)
            lat_span = min(w_anc, w_ld)
            if lat_span > max(base_r * 3.0, 8.5):
                lat_offsets = [-max(base_r * 1.4, lat_span - base_r * 1.65), max(base_r * 1.4, lat_span - base_r * 1.65)]
            else:
                lat_offsets = [0.0]

            r_chord_a = max(min_r * 1.1, min(base_r * 1.25, anc.radius * 0.45))
            r_chord_l = max(min_r * 1.1, min(base_r * 1.25, ld.radius * 0.45))
            r_diag = max(min_r, base_r * 0.66)

            multi_anchor_converging = len(anchors) >= 2 and len(loads) == 1
            if multi_anchor_converging:
                # One gently arched chord per anchor->load ray; triangulation comes cleanly between neighbor anchor rays!
                centroid_anc = np.mean([np.array(a.center, dtype=np.float32) for a in anchors], axis=0)
                outward = p_anc - centroid_anc
                out_dir = outward - np.dot(outward, span_dir) * span_dir
                out_norm = float(np.linalg.norm(out_dir))
                out_dir = (out_dir / out_norm) if out_norm > 1e-3 else ortho
                camber_amp = float(np.clip(0.08 * span_len, 3.5, max_dim * 0.12))
                off_single = _deflect_midpoint_around_obstacles(p_anc, p_ld, out_dir * camber_amp, keep_outs)

                for loff in lat_offsets:
                    shift = lat * float(loff)
                    pa = p_anc + shift
                    pl = p_ld + shift
                    chord = _capsule_arch_sdf(X, Y, Z, pa, pl, off_single, r_chord_a, r_chord_l, min_r, n_segments=10, flare_amp=0.14)
                    truss_sdf = _smin(truss_sdf, chord, blend_k)

                if len(lat_offsets) == 2 and not chords_only:
                    sh_l = lat * float(lat_offsets[0])
                    sh_r = lat * float(lat_offsets[1])
                    pm_c = 0.5 * (p_anc + p_ld) + off_single
                    for t_cross in (0.25, 0.52, 0.78):
                        pt_c = _bezier_arch_point(p_anc, p_ld, pm_c, t_cross)
                        if not _point_hits_keepout(pt_c, keep_outs, pad_mm=r_diag + 1.5):
                            tie = _eval_segment_capsules(
                                X, Y, Z,
                                [((pt_c + sh_l).astype(np.float32), r_diag * 0.88), ((pt_c + sh_r).astype(np.float32), r_diag * 0.88)],
                            )
                            truss_sdf = _smin(truss_sdf, tie, blend_k * 0.72)
                continue

            arch_amp = float(np.clip((0.15 + 0.02 * min(spec.loads.gravity_g, 5.0)) * span_len * (1.0 + 0.45 * eff_spatial) * flair_truss, 6.0, max_dim * (0.24 + 0.08 * eff_spatial) * min(1.25, flair_truss)))
            off_top = _deflect_midpoint_around_obstacles(p_anc, p_ld, -ortho * arch_amp, keep_outs)
            off_bot = _deflect_midpoint_around_obstacles(p_anc, p_ld, ortho * (arch_amp * 0.85), keep_outs)

            if eff_spatial > 0.25 and not chords_only:
                # True 3D out-of-plane twisted helical outrigger chord breaking flat 2D truss planes
                twist_amp = float(np.clip(span_len * (0.14 + 0.16 * eff_spatial), 5.0, max_dim * 0.22))
                for sgn in (-1.0, 1.0):
                    off_lat = _deflect_midpoint_around_obstacles(
                        p_anc, p_ld, (lat * sgn * twist_amp) + (-ortho * 0.35 * arch_amp), keep_outs
                    )
                    if not _point_hits_keepout(0.5 * (p_anc + p_ld) + off_lat * 0.5, keep_outs, pad_mm=r_diag + 2.0):
                        lat_chord = _capsule_arch_sdf(
                            X, Y, Z, p_anc, p_ld, off_lat, r_diag * 1.05, r_diag * 1.05, min_r, n_segments=10, flare_amp=0.16
                        )
                        truss_sdf = _smin(truss_sdf, lat_chord, blend_k * 0.82)
                        pm_lat_arch = 0.5 * (p_anc + p_ld) + off_lat
                        pm_top_c = 0.5 * (p_anc + p_ld) + off_top
                        pm_bot_c = 0.5 * (p_anc + p_ld) + off_bot
                        for t_sp in (0.32, 0.50, 0.68):
                            p_s = _bezier_arch_point(p_anc, p_ld, pm_lat_arch, t_sp)
                            p_t = _bezier_arch_point(p_anc, p_ld, pm_top_c, t_sp)
                            p_b = _bezier_arch_point(p_anc, p_ld, pm_bot_c, t_sp)
                            for p_dest in (p_t, p_b):
                                if not _point_hits_keepout(0.5 * (p_s + p_dest), keep_outs, pad_mm=r_diag + 1.5):
                                    rib_sp = _eval_segment_capsules(X, Y, Z, [(p_s.astype(np.float32), r_diag * 0.82), (p_dest.astype(np.float32), r_diag * 0.82)])
                                    truss_sdf = _smin(truss_sdf, rib_sp, blend_k * 0.68)

            for loff in lat_offsets:
                shift = lat * float(loff)
                pa = p_anc + shift
                pl = p_ld + shift
                pm_top = 0.5 * (pa + pl) + off_top
                pm_bot = 0.5 * (pa + pl) + off_bot

                chord_top = _capsule_arch_sdf(X, Y, Z, pa, pl, off_top, r_chord_a, r_chord_l, min_r, n_segments=10, flare_amp=0.18)
                chord_bot = _capsule_arch_sdf(X, Y, Z, pa, pl, off_bot, r_chord_a * 0.94, r_chord_l * 0.94, min_r, n_segments=10, flare_amp=0.18)
                local_truss = _smin(chord_top, chord_bot, blend_k)

                if not chords_only:
                    # Pattern-aware Pratt/Warren/botanical web bracing linking tension & compression chords
                    n_bays = int(np.clip(round(span_len / max(18.0, spec.bionic.trabecular_scale_mm * 2.3)), 3, 6))
                    ts = np.linspace(0.08, 0.92, n_bays + 1)
                    pts_t = [_bezier_arch_point(pa, pl, pm_top, float(t)) for t in ts]
                    pts_b = [_bezier_arch_point(pa, pl, pm_bot, float(t)) for t in ts]

                    web_segs: List[Tuple[np.ndarray, np.ndarray]] = []
                    for i in range(n_bays):
                        if pattern == "bamboo_nodes":
                            # Vertical bamboo septa rings at every bay + staggered bracing
                            web_segs.append((pts_t[i], pts_b[i]))
                            if i % 2 == 0:
                                web_segs.append((pts_t[i], pts_b[i + 1]))
                        elif pattern in ("plant_venation", "arboreal_canopy"):
                            # Twin curved branching ribs splitting from chord midpoints toward both chords
                            mid_c = 0.5 * (pts_t[i] + pts_b[i + 1]) + ortho * (0.04 * span_len * (1 if i % 2 == 0 else -1))
                            web_segs.append((pts_t[i], mid_c))
                            web_segs.append((mid_c, pts_b[i + 1]))
                            web_segs.append((pts_b[i], mid_c))
                        elif pattern in ("trabecular_bone", "voronoi_truss"):
                            # Dense alternating X-trabeculae triangles
                            web_segs.append((pts_t[i], pts_b[i + 1]))
                            web_segs.append((pts_b[i], pts_t[i + 1]))
                        else:
                            if i % 2 == 0:
                                web_segs.append((pts_t[i], pts_b[i + 1]))
                            else:
                                web_segs.append((pts_b[i], pts_t[i + 1]))
                            if i > 0:
                                web_segs.append((pts_t[i], pts_b[i]))

                    if pattern == "bamboo_nodes":
                        # Bulged nodal rings at joints along both primary chords
                        for t_node in (0.25, 0.50, 0.75):
                            for pm_ch, r_ch in ((pm_top, r_chord_a), (pm_bot, r_chord_l)):
                                pn = _bezier_arch_point(pa, pl, pm_ch, t_node)
                                if not _point_hits_keepout(pn, keep_outs, pad_mm=r_ch + 2.0):
                                    d_node = np.sqrt((X - pn[0]) ** 2 + (Y - pn[1]) ** 2 + (Z - pn[2]) ** 2) - (r_ch * 1.48)
                                    local_truss = _smin(local_truss, d_node, blend_k * 0.55)

                    for ws0, ws1 in web_segs:
                        mid_w = 0.5 * (ws0 + ws1)
                        if keep_outs and _point_hits_keepout(mid_w, keep_outs, pad_mm=r_diag + 2.0):
                            continue
                        w_sdf = _eval_segment_capsules(X, Y, Z, [(ws0.astype(np.float32), r_diag), (ws1.astype(np.float32), r_diag)])
                        local_truss = _smin(local_truss, w_sdf, blend_k * 0.72)

                truss_sdf = _smin(truss_sdf, local_truss, blend_k)

            # Lateral X-bracing tie bars connecting twin planes when 3D spaceframe has 2 planes
            if len(lat_offsets) == 2 and not chords_only:
                sh_l = lat * float(lat_offsets[0])
                sh_r = lat * float(lat_offsets[1])
                pm_top_c = 0.5 * (p_anc + p_ld) + off_top
                pm_bot_c = 0.5 * (p_anc + p_ld) + off_bot
                for t_cross in (0.28, 0.50, 0.72):
                    pt_t = _bezier_arch_point(p_anc, p_ld, pm_top_c, t_cross)
                    pt_b = _bezier_arch_point(p_anc, p_ld, pm_bot_c, t_cross)
                    for pt_c in (pt_t, pt_b):
                        if not _point_hits_keepout(pt_c, keep_outs, pad_mm=r_diag + 1.5):
                            tie = _eval_segment_capsules(
                                X, Y, Z,
                                [((pt_c + sh_l).astype(np.float32), r_diag * 0.92), ((pt_c + sh_r).astype(np.float32), r_diag * 0.92)],
                            )
                            truss_sdf = _smin(truss_sdf, tie, blend_k * 0.75)

    # Anchor-to-anchor boundary chords for multi-anchor stability; full internal triangulation when not chords_only
    if len(anchors) >= 2:
        anc_pts = [np.array(a.center, dtype=np.float32) for a in anchors]
        r_ring = max(min_r, base_r * 0.85)
        r_web = max(min_r, base_r * 0.65)
        paired_anc: List[Tuple[int, int]] = []
        for i in range(len(anc_pts)):
            dists = [
                (float(np.linalg.norm(anc_pts[i] - anc_pts[j])), j)
                for j in range(len(anc_pts))
                if j != i
            ]
            dists.sort()
            for dist_ij, j in dists[:2]:
                if i < j and dist_ij < max_dim * 0.92:
                    paired_anc.append((i, j))
                    mid_ij = 0.5 * (anc_pts[i] + anc_pts[j])
                    if not _point_hits_keepout(mid_ij, keep_outs, pad_mm=r_ring + 2.0):
                        bar = _eval_segment_capsules(X, Y, Z, [(anc_pts[i], r_ring), (anc_pts[j], r_ring)])
                        truss_sdf = _smin(truss_sdf, bar, blend_k * 0.8)

        if len(loads) == 1 and not chords_only:
            p_ld = np.array(loads[0].center, dtype=np.float32)
            centroid_anc = np.mean(anc_pts, axis=0)
            for i, j in paired_anc:
                p_a = anc_pts[i]
                p_b = anc_pts[j]
                avg_span = 0.5 * (float(np.linalg.norm(p_ld - p_a)) + float(np.linalg.norm(p_ld - p_b)))
                n_bays = int(np.clip(round(avg_span / max(22.0, spec.bionic.trabecular_scale_mm * 2.5)), 3, 5))
                ts = np.linspace(0.10, 0.88, n_bays + 1)

                def _ray_pt(pa_pt: np.ndarray, t_v: float) -> np.ndarray:
                    sv = p_ld - pa_pt
                    sl = float(np.linalg.norm(sv)) + 1e-5
                    sd = sv / sl
                    out_v = pa_pt - centroid_anc
                    out_v = out_v - np.dot(out_v, sd) * sd
                    on = float(np.linalg.norm(out_v))
                    od = (out_v / on) if on > 1e-3 else np.array([0.0, 0.0, 1.0], dtype=np.float32)
                    off = _deflect_midpoint_around_obstacles(pa_pt, p_ld, od * float(np.clip(0.08 * sl, 3.5, max_dim * 0.12)), keep_outs)
                    return _bezier_arch_point(pa_pt, p_ld, 0.5 * (pa_pt + p_ld) + off, t_v)

                pts_a = [_ray_pt(p_a, float(t)) for t in ts]
                pts_b = [_ray_pt(p_b, float(t)) for t in ts]
                for b_idx in range(n_bays):
                    s0, s1 = (pts_a[b_idx], pts_b[b_idx + 1]) if b_idx % 2 == 0 else (pts_b[b_idx], pts_a[b_idx + 1])
                    if not _point_hits_keepout(0.5 * (s0 + s1), keep_outs, pad_mm=r_web + 2.0):
                        web_bar = _eval_segment_capsules(X, Y, Z, [(s0.astype(np.float32), r_web), (s1.astype(np.float32), r_web)])
                        truss_sdf = _smin(truss_sdf, web_bar, blend_k * 0.72)
                    if b_idx > 0 and not _point_hits_keepout(0.5 * (pts_a[b_idx] + pts_b[b_idx]), keep_outs, pad_mm=r_web + 2.0):
                        post_bar = _eval_segment_capsules(X, Y, Z, [(pts_a[b_idx].astype(np.float32), r_web * 0.9), (pts_b[b_idx].astype(np.float32), r_web * 0.9)])
                        truss_sdf = _smin(truss_sdf, post_bar, blend_k * 0.72)

    if rho_fem is not None:
        drive = np.clip(np.asarray(rho_fem, dtype=np.float32), 0.0, 1.25)
        r_delta = np.clip((drive - 0.52) * (base_r * 0.45), -base_r * 0.18, base_r * 0.42)
        truss_sdf = (truss_sdf - r_delta).astype(np.float32)
        if not chords_only:
            # Softly merge only concentrated peak FEM stress ridges near primary truss nodes without filling open bays
            near_frame = (truss_sdf < max(base_r * 2.8, voxel_mm * 3.8)) & (drive > 0.78)
            if np.any(near_frame):
                fem_bridge = (0.86 - drive) * max(base_r * 1.15, 2.5)
                truss_sdf = np.where(near_frame, _smin(truss_sdf, fem_bridge, blend_k * 0.65), truss_sdf)

    return truss_sdf.astype(np.float32)


def _deflect_midpoint_around_obstacles(
    p0: np.ndarray,
    p1: np.ndarray,
    base_offset: np.ndarray,
    keep_outs: List[FunctionalZone],
) -> np.ndarray:
    chord = p1 - p0
    chord_len = float(np.linalg.norm(chord)) + 1e-5
    chord_dir = chord / chord_len
    ts = np.array([0.25, 0.4, 0.5, 0.6, 0.75], dtype=np.float32)
    pad_mm = 8.5

    for ko in keep_outs:
        # Evaluate obstacle 3D SDF (respecting shape, axis, height, radii) along finite curve
        pts = (
            (1.0 - ts[:, None]) * p0[None, :]
            + ts[:, None] * p1[None, :]
            + (2.0 * ts[:, None] * (1.0 - ts[:, None])) * base_offset[None, :]
        ).astype(np.float32)
        d_ko = zone_sdf(pts[:, 0], pts[:, 1], pts[:, 2], ko)
        idx_min = int(np.argmin(d_ko))
        min_d = float(d_ko[idx_min])
        if min_d < pad_mm:
            p_bad = pts[idx_min]
            eps = 0.5
            grad = np.array(
                [
                    float(
                        zone_sdf(np.array([p_bad[0] + eps], dtype=np.float32), np.array([p_bad[1]], dtype=np.float32), np.array([p_bad[2]], dtype=np.float32), ko)[0]
                        - zone_sdf(np.array([p_bad[0] - eps], dtype=np.float32), np.array([p_bad[1]], dtype=np.float32), np.array([p_bad[2]], dtype=np.float32), ko)[0]
                    ),
                    float(
                        zone_sdf(np.array([p_bad[0]], dtype=np.float32), np.array([p_bad[1] + eps], dtype=np.float32), np.array([p_bad[2]], dtype=np.float32), ko)[0]
                        - zone_sdf(np.array([p_bad[0]], dtype=np.float32), np.array([p_bad[1] - eps], dtype=np.float32), np.array([p_bad[2]], dtype=np.float32), ko)[0]
                    ),
                    float(
                        zone_sdf(np.array([p_bad[0]], dtype=np.float32), np.array([p_bad[1]], dtype=np.float32), np.array([p_bad[2] + eps], dtype=np.float32), ko)[0]
                        - zone_sdf(np.array([p_bad[0]], dtype=np.float32), np.array([p_bad[1]], dtype=np.float32), np.array([p_bad[2] - eps], dtype=np.float32), ko)[0]
                    ),
                ],
                dtype=np.float32,
            )
            perp = grad - np.dot(grad, chord_dir) * chord_dir
            pnorm = float(np.linalg.norm(perp))
            if pnorm < 1e-4:
                c_ko = np.array(ko.center, dtype=np.float32)
                diff = p_bad - c_ko
                perp = diff - np.dot(diff, chord_dir) * chord_dir
                pnorm = float(np.linalg.norm(perp))
            if pnorm < 1e-4:
                perp = np.array([0.0, 0.0, 1.0], dtype=np.float32)
                if abs(chord_dir[2]) > 0.85:
                    perp = np.array([0.0, 1.0, 0.0], dtype=np.float32)
            else:
                perp = perp / pnorm
            weight = max(float(2.0 * ts[idx_min] * (1.0 - ts[idx_min])), 0.35)
            base_offset = base_offset + perp * ((pad_mm - min_d) / weight)
    return base_offset


_BASE_MODES_SET = set(BASE_CONSTRUCTION_MODES)


def has_explicit_stroke_skeleton(spec: BionicSpec) -> bool:
    """Return True for non-sculpt specs with >= 3 explicit strokes, or any shell/wall/plate/ring primitive."""
    if getattr(spec.bionic, "archetype", "mechanical_bracket") == "organic_sculpt":
        return False
    strokes = spec.strokes or []
    if any(st.kind in ("shell", "wall") for st in strokes):
        return True
    if any(st.kind in ("plate", "ring") and len(st.points) >= 1 for st in strokes):
        return True
    pos_strokes = [st for st in strokes if st.kind != "cutout" and len(st.points) >= 1]
    return len(pos_strokes) >= 3


def effective_spatial_freedom(spec: BionicSpec, active_modes: Optional[List[str]] = None) -> float:
    """Compute effective spatial expansion respecting CAD flair=0 and explicit stroke skeletons."""
    flair = float(np.clip(getattr(spec.bionic, "bionic_flair", 0.55), 0.0, 1.0))
    mode = getattr(spec.bionic, "construction_mode", "solid_shell")
    modes = active_modes if active_modes is not None else resolve_active_construction_modes(spec)
    explicit_hyper = (mode == "hyper_spatial") or ("hyper_spatial" in modes)
    raw_sp = float(np.clip(getattr(spec.bionic, "spatial_freedom", 0.0), 0.0, 1.0))
    if (flair <= 0.05 or not getattr(spec.bionic, "added_branches", True)) and not explicit_hyper:
        return 0.0
    if has_explicit_stroke_skeleton(spec) and not explicit_hyper and raw_sp <= 0.50:
        return 0.0
    return max(raw_sp, 0.85 if mode == "hyper_spatial" else (0.68 if explicit_hyper else 0.0))


def resolve_active_construction_modes(spec: BionicSpec) -> List[str]:
    """Resolve active structural construction modes for single, hybrid_mix, or auto_supreme selection."""
    mode = getattr(spec.bionic, "construction_mode", "solid_shell")
    raw_mix = list(getattr(spec.bionic, "construction_modes_mix", []) or [])
    active_mix = [m for m in raw_mix if m in _BASE_MODES_SET]

    if mode == "auto_supreme":
        arch = getattr(spec.bionic, "archetype", "mechanical_bracket")
        if arch == "organic_sculpt":
            return ["ribbed_monocoque", "graded_cellular", "skeletal_truss"]
        if arch == "bionic_architecture":
            return ["geodesic_diagrid", "double_skin", "tension_membrane"]
        if has_explicit_stroke_skeleton(spec):
            return ["ribbed_monocoque", "exoskeleton_ribs", "graded_cellular"]
        return ["graded_cellular", "exoskeleton_ribs", "skeletal_truss"]

    if mode == "hybrid_mix" or len(active_mix) >= 2:
        if len(active_mix) >= 2:
            return active_mix
        return ["ribbed_monocoque", "openwork_lattice", "skeletal_truss"]

    if mode in _BASE_MODES_SET:
        return [mode]
    return ["solid_shell"]


def _homogenize_single_mode(
    mode: str,
    pattern: str,
    e_pat_por: float,
    k_pat_por: float,
    shear_pat: float,
    rec_opt: str,
    target_sf: float,
) -> Tuple[float, float, float, float, float, str]:
    """Return (e_eff, stress_k, shear_s, all_ax_floor, dom_ax_floor, rec_opt) for a single base construction mode."""
    all_ax_floor = 0.0
    dom_ax_floor = 0.0
    if mode == "solid_shell":
        e_eff = 1.0 if pattern == "solid" else (0.58 + 0.42 * e_pat_por)
        stress_k = 1.0 if pattern == "solid" else (1.0 + 0.42 * (k_pat_por - 1.0))
        shear_s = 0.75 + 0.25 * shear_pat
    elif mode == "exoskeleton_ribs":
        e_eff = 0.70 + 0.26 * e_pat_por
        stress_k = 1.06 + 0.45 * (k_pat_por - 1.0)
        shear_s = max(0.72, shear_pat)
        rec_opt = "sko_tree" if rec_opt == "simp" else rec_opt
    elif mode == "openwork_lattice":
        e_eff = float(np.clip(e_pat_por * 0.76, 0.26, 0.72))
        stress_k = float(np.clip(max(1.28, k_pat_por * 1.18), 1.25, 1.85))
        shear_s = shear_pat * 0.88
        rec_opt = "stress_constrained"
    elif mode == "double_skin":
        e_eff = float(np.clip(0.54 + 0.34 * e_pat_por, 0.48, 0.88))
        stress_k = float(np.clip(1.10 + 0.48 * (k_pat_por - 1.0), 1.08, 1.48))
        shear_s = max(0.74, shear_pat * 0.94)
        dom_ax_floor = 1.18
        rec_opt = "stress_constrained"
    elif mode == "hyper_spatial":
        e_eff = float(np.clip(0.46 + 0.38 * e_pat_por, 0.42, 0.84))
        stress_k = float(np.clip(1.16 + 0.56 * (k_pat_por - 1.0), 1.14, 1.62))
        shear_s = min(1.12, max(0.82, shear_pat * 1.06))
        all_ax_floor = 1.08
        dom_ax_floor = 1.24
        rec_opt = "sko_tree" if target_sf < 2.2 else "stress_constrained"
    elif mode == "graded_cellular":
        e_eff = float(np.clip(0.56 + 0.36 * e_pat_por, 0.50, 0.90))
        stress_k = float(np.clip(1.04 + 0.34 * (k_pat_por - 1.0), 1.04, 1.38))
        shear_s = max(0.76, shear_pat * 0.96)
        dom_ax_floor = 1.12
        rec_opt = "bone_remodeling"
    elif mode == "geodesic_diagrid":
        e_eff = float(np.clip(0.52 + 0.34 * e_pat_por, 0.46, 0.86))
        stress_k = float(np.clip(1.12 + 0.46 * (k_pat_por - 1.0), 1.10, 1.50))
        shear_s = min(1.12, max(0.88, shear_pat * 1.12))
        all_ax_floor = 1.06
        dom_ax_floor = 1.14
        rec_opt = "stress_constrained"
    elif mode == "ribbed_monocoque":
        e_eff = float(np.clip(0.74 + 0.24 * e_pat_por, 0.68, 0.98))
        stress_k = float(np.clip(1.03 + 0.32 * (k_pat_por - 1.0), 1.02, 1.35))
        shear_s = min(1.08, max(0.84, shear_pat * 1.04))
        dom_ax_floor = 1.18
        rec_opt = "sko_tree"
    elif mode == "tension_membrane":
        e_eff = float(np.clip(0.48 + 0.34 * e_pat_por, 0.44, 0.82))
        stress_k = float(np.clip(1.14 + 0.50 * (k_pat_por - 1.0), 1.12, 1.56))
        shear_s = max(0.74, shear_pat * 0.92)
        dom_ax_floor = 1.20
        rec_opt = "sko_tree"
    else:  # skeletal_truss
        e_eff = float(np.clip(0.36 + 0.32 * e_pat_por, 0.34, 0.76))
        stress_k = float(np.clip(1.20 + 0.70 * (k_pat_por - 1.0), 1.18, 1.72))
        shear_s = shear_pat * 0.85
        dom_ax_floor = 1.15
        rec_opt = "stress_constrained" if target_sf >= 2.2 else "sko_tree"
    return e_eff, stress_k, shear_s, all_ax_floor, dom_ax_floor, rec_opt


def get_character_homogenization(spec: BionicSpec) -> Dict[str, Any]:
    """
    Map upfront bionic structure character (pattern, construction mode(s), porosity, load direction)
    to homogenized two-scale Hex8 FEM stiffness, anisotropy, and micro-strut stress concentration.
    """
    pattern = getattr(spec.bionic, "bio_pattern", "trabecular_bone")
    mode = getattr(spec.bionic, "construction_mode", "solid_shell")
    active_modes = resolve_active_construction_modes(spec)
    por = float(np.clip(getattr(spec.bionic, "trabecular_porosity", 0.45), 0.0, 0.85))
    por_rel = por / 0.50

    # Pattern lookup: (e_base, k_stress_base, axial_boost, lateral_scale, shear_scale, rec_optimizer)
    pat_table = {
        "solid": (1.00, 1.00, 1.00, 1.00, 1.00, "simp"),
        "gyroid": (0.64, 1.24, 1.00, 1.00, 0.92, "stress_constrained"),
        "schwarz_p": (0.68, 1.20, 1.06, 1.04, 0.78, "stress_constrained"),
        "schwarz_d": (0.62, 1.18, 1.06, 1.00, 1.05, "stress_constrained"),
        "spinodoid": (0.66, 1.16, 1.24, 0.84, 0.92, "bone_remodeling"),
        "auxetic": (0.48, 1.26, 0.94, 0.94, 1.08, "stress_constrained"),
        "trabecular_bone": (0.66, 1.24, 1.22, 0.90, 0.84, "bone_remodeling"),
        "voronoi_truss": (0.48, 1.42, 1.02, 0.98, 0.72, "stress_constrained"),
        "plant_venation": (0.82, 1.12, 1.28, 0.88, 0.90, "sko_tree"),
        "arboreal_canopy": (0.76, 1.18, 1.20, 0.92, 0.86, "sko_tree"),
        "bamboo_nodes": (0.72, 1.20, 1.38, 0.78, 0.72, "sko_tree"),
        "honeycomb_diatom": (0.84, 1.10, 1.26, 0.94, 0.92, "stress_constrained"),
        "nautilus_spiral": (0.78, 1.12, 1.22, 0.96, 0.90, "sko_tree"),
        "euplectella_glass": (0.74, 1.15, 1.32, 0.90, 0.96, "stress_constrained"),
        "bouligand_helicoid": (0.86, 1.06, 1.24, 0.98, 0.98, "stress_constrained"),
        "auto_supreme": (0.88, 1.05, 1.30, 0.96, 0.95, "auto_supreme"),
    }
    raw_mix = list(getattr(spec.bionic, "bio_patterns_mix", []) or [])
    raw_weights = dict(getattr(spec.bionic, "strategy_weights", {}) or {})
    active_mix = [p for p in raw_mix if p in pat_table]
    resolved_weights: Dict[str, float] = {}
    if pattern == "hybrid_mix" or (pattern != "auto_supreme" and len(active_mix) > 1):
        if len(active_mix) == 0:
            active_mix = [k for k in raw_weights if k in pat_table] or ["trabecular_bone", "plant_venation", "gyroid"]
        w_pairs = [(p, float(raw_weights.get(p, 0.0))) for p in active_mix]
        w_sum = sum(w for _, w in w_pairs if w > 0.0)
        if w_sum > 1e-6:
            weights = [w / w_sum if w > 0.0 else 0.0 for _, w in w_pairs]
            # Fallback if some patterns in active_mix had 0 weight
            if sum(weights) <= 1e-6:
                weights = [1.0 / len(active_mix)] * len(active_mix)
        else:
            weights = [1.0 / len(active_mix)] * len(active_mix)
        resolved_weights = {p: round(w, 4) for p, w in zip(active_mix, weights)}
        rows = [pat_table[p] for p in active_mix]
        e_pat = float(sum(w * r[0] for w, r in zip(weights, rows)))
        k_pat = float(min(sum(w * r[1] for w, r in zip(weights, rows)), 1.18))
        ax_boost = float(sum(w * r[2] for w, r in zip(weights, rows)))
        lat_scale = float(sum(w * r[3] for w, r in zip(weights, rows)))
        shear_pat = float(sum(w * r[4] for w, r in zip(weights, rows)))
        rec_opt = "auto_supreme" if len(active_mix) >= 3 else "stress_constrained"
        pattern_label = f"mix({'+'.join(active_mix[:3])})"
    else:
        e_pat, k_pat, ax_boost, lat_scale, shear_pat, rec_opt = pat_table.get(pattern, pat_table["trabecular_bone"])
        pattern_label = pattern
        if pattern in pat_table:
            resolved_weights = {pattern: 1.0}

    # Determine dominant load axis so bone / venation / bamboo orthotropy aligns with physics
    spec_eff = apply_effective_load_direction(spec)
    dom_vec = np.zeros(3, dtype=float)
    for z in spec_eff.zones:
        if z.role == "load":
            dom_vec += np.abs(np.array(z.force_vector, dtype=float))
    if np.linalg.norm(dom_vec) < 1e-3:
        dom_vec = np.abs(np.array(getattr(spec_eff.loads, "primary_load_dir", (0.0, 0.0, -1.0)), dtype=float))
    if pattern == "bamboo_nodes" and np.linalg.norm(dom_vec) < 1e-3:
        dom_axis = 2
    else:
        dom_axis = int(np.argmax(dom_vec))

    axes = [lat_scale, lat_scale, lat_scale]
    axes[dom_axis] = ax_boost

    # Porosity softens macroscopic modulus and concentrates stress in surviving walls/struts
    e_pat_por = float(np.clip(e_pat * (1.0 - 0.34 * max(0.0, por_rel - 0.5)), 0.28, 1.05))
    k_pat_por = float(np.clip(1.0 + (k_pat - 1.0) * (0.65 + 0.55 * por_rel), 1.0, 1.75))
    target_sf = float(getattr(spec.optimizer, "target_safety_factor", 2.0))

    if len(active_modes) >= 2:
        mode_rows = [
            _homogenize_single_mode(m, pattern, e_pat_por, k_pat_por, shear_pat, rec_opt, target_sf)
            for m in active_modes
        ]
        e_eff = float(np.mean([r[0] for r in mode_rows]))
        stress_k = float(min(np.mean([r[1] for r in mode_rows]), 1.48))
        shear_s = float(np.mean([r[2] for r in mode_rows]))
        all_ax_floor = float(np.mean([r[3] for r in mode_rows]))
        dom_ax_floor = float(np.mean([r[4] for r in mode_rows]))
        if all_ax_floor > 0.0:
            axes = [max(a, all_ax_floor) for a in axes]
        if dom_ax_floor > 0.0:
            axes[dom_axis] = max(axes[dom_axis], dom_ax_floor)
        rec_opt = "auto_supreme" if (len(active_modes) >= 3 or mode == "auto_supreme") else "stress_constrained"
        mode_label = "auto_supreme" if mode == "auto_supreme" else f"mix({'+'.join(active_modes[:3])})"
    else:
        single_m = active_modes[0]
        e_eff, stress_k, shear_s, all_ax_floor, dom_ax_floor, rec_opt = _homogenize_single_mode(
            single_m, pattern, e_pat_por, k_pat_por, shear_pat, rec_opt, target_sf
        )
        if all_ax_floor > 0.0:
            axes = [max(a, all_ax_floor) for a in axes]
        if dom_ax_floor > 0.0:
            axes[dom_axis] = max(axes[dom_axis], dom_ax_floor)
        mode_label = single_m

    eff_spatial = max(
        float(np.clip(getattr(spec.bionic, "spatial_freedom", 0.0), 0.0, 1.0)),
        0.82 if mode == "hyper_spatial" else (0.68 if "hyper_spatial" in active_modes else 0.0),
    )
    if eff_spatial > 0.05:
        mean_ax = float(np.mean(axes))
        axes = [float(a * (1.0 - 0.18 * eff_spatial) + mean_ax * 0.24 * eff_spatial + 0.06 * eff_spatial) for a in axes]
        shear_s = min(1.15, shear_s + 0.10 * eff_spatial)

    fft_summary: Optional[Dict[str, Any]] = None
    if pattern != "solid" or len(active_mix) > 1:
        try:
            from biotopo.engine.fft_homogenization import homogenize_bio_pattern

            ld_signed = np.zeros(3, dtype=float)
            for z in spec_eff.zones:
                if z.role == "load":
                    ld_signed += np.array(z.force_vector, dtype=float)
            if np.linalg.norm(ld_signed) < 1e-3:
                ld_signed = np.array(getattr(spec_eff.loads, "primary_load_dir", (0.0, 0.0, -1.0)), dtype=float)
            ld_norm = float(np.linalg.norm(ld_signed))
            ld_tuple = (
                tuple(float(c / ld_norm) for c in ld_signed)
                if ld_norm > 1e-6
                else (0.0, 0.0, -1.0)
            )
            nu_mat = float(np.clip(get_effective_structural_material(spec).nu, 0.1, 0.45))
            fft_res = homogenize_bio_pattern(
                pattern=pattern,
                patterns_mix=tuple(active_mix),
                porosity=por,
                load_dir=ld_tuple,
                nu_solid=nu_mat,
                grid_n=24,
            )
            fft_summary = {
                "E_eff_ratio": fft_res["E_eff_ratio"],
                "nu_eff": fft_res["nu_eff"],
                "aniso_axes": list(fft_res["aniso_axes"]),
                "shear_scale": fft_res["shear_scale"],
                "solid_fraction": fft_res["solid_fraction"],
                "rve_grid": fft_res["rve_grid"],
                "method": fft_res["method"],
            }
            cellular_modes = {"openwork_lattice", "graded_cellular", "double_skin", "skeletal_truss"}
            is_cellular = any(m in cellular_modes for m in active_modes)
            w_fft = 0.40 if is_cellular else 0.18
            fft_ax = fft_res["aniso_axes"]
            axes = [
                float((1.0 - w_fft) * axes[i] + w_fft * float(fft_ax[i]))
                for i in range(3)
            ]
            shear_s = float((1.0 - w_fft) * shear_s + w_fft * float(fft_res["shear_scale"]))
            if is_cellular and float(fft_res["E_eff_ratio"]) > 0.05:
                e_eff = float((1.0 - 0.30) * e_eff + 0.30 * float(np.clip(fft_res["E_eff_ratio"], 0.25, 1.05)))
        except Exception:
            fft_summary = None

    out = {
        "E_eff_ratio": round(float(np.clip(e_eff, 0.25, 1.15)), 4),
        "stress_k_factor": round(float(np.clip(stress_k, 1.0, 1.85)), 4),
        "aniso_axes": (round(axes[0], 3), round(axes[1], 3), round(axes[2], 3)),
        "shear_scale": round(float(np.clip(shear_s, 0.45, 1.15)), 3),
        "recommended_optimizer": rec_opt,
        "structural_label": f"{mode_label}:{pattern_label}",
        "strategy_weights": resolved_weights,
    }
    if fft_summary is not None:
        out["fft_homogenization"] = fft_summary
    return out


def apply_effective_load_direction(spec: BionicSpec) -> BionicSpec:
    """Resolve custom primary_load_mode direction override onto working copy without altering user's stored AI vectors."""
    if getattr(spec.loads, "primary_load_mode", "auto") != "custom":
        return spec
    d = np.array(getattr(spec.loads, "primary_load_dir", (0.0, 0.0, -1.0)), dtype=float)
    dn = float(np.linalg.norm(d))
    if dn < 1e-6:
        return spec
    u = d / dn
    new_zones: List[FunctionalZone] = []
    has_loads = False
    for z in spec.zones:
        if z.role == "load":
            has_loads = True
            mag = float(np.linalg.norm(np.array(z.force_vector, dtype=float)))
            if mag < 1.0:
                mag = 250.0
            new_zones.append(
                z.model_copy(
                    update={"force_vector": (round(float(u[0] * mag), 2), round(float(u[1] * mag), 2), round(float(u[2] * mag), 2))}
                )
            )
        else:
            new_zones.append(z)
    load_upd: Dict[str, Any] = {}
    if not has_loads:
        load_upd["gravity_dir"] = (round(float(u[0]), 4), round(float(u[1]), 4), round(float(u[2]), 4))
    return spec.model_copy(update={"zones": new_zones, "loads": spec.loads.model_copy(update=load_upd) if load_upd else spec.loads})


def _resolve_effective_loads(spec: BionicSpec) -> Tuple[BionicSpec, float]:
    """
    Resolve directional override, gravity scaling of live weight, and ZMP action-reaction
    balance for standing structures (`ground_contact` + multi-zone seat/backrest load couples).
    """
    spec_eff = apply_effective_load_direction(spec)
    ground_zones = get_ground_contact_zones(spec_eff)

    if getattr(spec_eff.loads, "gravity_scales_live_load", True):
        if (
            float(spec_eff.loads.gravity_g) <= 1e-4
            and not ground_zones
            and getattr(spec_eff.loads, "live_load_mass_kg", None) is None
        ):
            eff_grav_scale = 1.0
        else:
            eff_grav_scale = float(spec_eff.loads.gravity_g)
    else:
        eff_grav_scale = 1.0

    # Scale live load vectors by effective gravity scale
    scaled_zones: List[FunctionalZone] = []
    for z in spec_eff.zones:
        if z.role == "load":
            fx, fy, fz = [float(v) * eff_grav_scale for v in z.force_vector]
            scaled_zones.append(z.model_copy(update={"force_vector": (fx, fy, fz)}))
        else:
            scaled_zones.append(z)

    # ZMP action-reaction couple stabilization for standing chairs/furniture in auto load mode
    if getattr(spec_eff.loads, "primary_load_mode", "auto") == "auto" and len(ground_zones) >= 2:
        load_indices = [i for i, z in enumerate(scaled_zones) if z.role == "load"]
        if len(load_indices) >= 2:
            # Find primary downward seat zone
            seat_idx = None
            best_down = 0.0
            for idx in load_indices:
                fx, fy, fz = [float(v) for v in scaled_zones[idx].force_vector]
                fh = float(np.hypot(fx, fy))
                if fz < -10.0 and -fz >= 1.2 * fh and -fz > best_down:
                    best_down = -fz
                    seat_idx = idx
            if seat_idx is not None:
                z_seat = scaled_zones[seat_idx]
                back_indices = [
                    idx for idx in load_indices
                    if idx != seat_idx
                    and float(scaled_zones[idx].center[2]) > float(z_seat.center[2]) + 5.0
                    and float(np.hypot(scaled_zones[idx].force_vector[0], scaled_zones[idx].force_vector[1])) > 0.15 * abs(float(scaled_zones[idx].force_vector[2])) + 1.0
                ]
                if back_indices:
                    z_g = get_ground_plane_z(spec_eff, ground_zones)
                    if z_g is None:
                        z_g = min(float(gz.center[2]) - float(gz.height) * 0.5 for gz in ground_zones)
                    xc = float(np.mean([float(gz.center[0]) for gz in ground_zones]))
                    yc = float(np.mean([float(gz.center[1]) for gz in ground_zones]))
                    W_tot = sum(max(0.0, -float(scaled_zones[idx].force_vector[2])) for idx in load_indices)
                    Fh_back = np.sum(
                        [np.array([scaled_zones[idx].force_vector[0], scaled_zones[idx].force_vector[1]], dtype=float) for idx in back_indices],
                        axis=0,
                    )
                    fh_norm = float(np.linalg.norm(Fh_back))
                    if W_tot > 1.0 and fh_norm > 1.0:
                        u_h = Fh_back / fh_norm
                        proj_gc = [
                            (float(gz.center[0]) - xc) * u_h[0] + (float(gz.center[1]) - yc) * u_h[1]
                            for gz in ground_zones
                        ]
                        half_base = 0.5 * (max(proj_gc) - min(proj_gc))
                        if half_base > 1.0:
                            def _zmp_offset() -> float:
                                m_tot = 0.0
                                for idx in load_indices:
                                    z_cur = scaled_zones[idx]
                                    fx, fy, fz = [float(v) for v in z_cur.force_vector]
                                    px, py, pz = [float(v) for v in z_cur.center]
                                    m_tot += (-fz) * ((px - xc) * u_h[0] + (py - yc) * u_h[1]) + (fx * u_h[0] + fy * u_h[1]) * (pz - float(z_g))
                                return m_tot / W_tot

                            zmp_cur = _zmp_offset()
                            zmp_limit = 0.40 * half_base
                            if zmp_cur > zmp_limit:
                                h_seat = max(1.0, float(z_seat.center[2]) - float(z_g))
                                dM_need = (zmp_cur - 0.32 * half_base) * W_tot
                                sfx, sfy, sfz = [float(v) for v in z_seat.force_vector]
                                s_seat_h = sfx * u_h[0] + sfy * u_h[1]
                                max_seat_counter = 0.85 * fh_norm
                                if -s_seat_h < max_seat_counter:
                                    add_c = min(max_seat_counter - (-s_seat_h), dM_need / h_seat)
                                    sfx -= add_c * u_h[0]
                                    sfy -= add_c * u_h[1]
                                    scaled_zones[seat_idx] = z_seat.model_copy(update={"force_vector": (sfx, sfy, sfz)})
                                    z_seat = scaled_zones[seat_idx]

                                zmp_cur = _zmp_offset()
                                if zmp_cur > zmp_limit:
                                    # Excess horizontal couple on backrest: cap horizontal components proportionally
                                    m_vert = sum(
                                        (-float(scaled_zones[idx].force_vector[2]))
                                        * ((float(scaled_zones[idx].center[0]) - xc) * u_h[0] + (float(scaled_zones[idx].center[1]) - yc) * u_h[1])
                                        for idx in load_indices
                                    )
                                    m_couple = (zmp_cur * W_tot) - m_vert
                                    if m_couple > 1.0:
                                        alpha = float(np.clip((zmp_limit * W_tot - m_vert) / m_couple, 0.15, 1.0))
                                        sfx, sfy, sfz = [float(v) for v in z_seat.force_vector]
                                        scaled_zones[seat_idx] = z_seat.model_copy(
                                            update={"force_vector": (sfx * alpha, sfy * alpha, sfz)}
                                        )
                                        for idx in back_indices:
                                            zb = scaled_zones[idx]
                                            bfx, bfy, bfz = [float(v) for v in zb.force_vector]
                                            scaled_zones[idx] = zb.model_copy(
                                                update={"force_vector": (bfx * alpha, bfy * alpha, bfz)}
                                            )

    return spec_eff.model_copy(update={"zones": scaled_zones}), eff_grav_scale


def run_fem_analysis_and_optimization(
    spec: BionicSpec,
    _initial_x_3d: Optional[np.ndarray] = None,
    _fast_ga_eval: bool = False,
    cancel_event: Optional[Any] = None,
) -> Tuple[FEMResult, Tuple[int, int, int]]:
    """
    Build and solve a real 3D Hex8 Linear Elastic FEM Topology Optimization problem
    incorporating Material properties (E, nu, density, yield), Gravity (g * dir * dynamic_factor),
    Snow load (kPa), Wind pressure (kPa), and Point Load vectors (N) / stress constraints.
    """
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Obliczenia MES zostały anulowane przez użytkownika.")
    if spec.optimizer.method == "force_form":                         # a road of its own: engine/force_form.py
        from biotopo.engine.cancel import ComputationCancelled, cancel_scope
        from biotopo.engine.force_form import optimise

        if cancel_event is None:
            return optimise(spec)
        with cancel_scope(cancel_event):
            try:
                return optimise(spec)
            except ComputationCancelled as exc:
                raise RuntimeError("Obliczenia MES zostały anulowane przez użytkownika.") from exc
    ga_report: Optional[Dict[str, Any]] = None
    if getattr(spec.optimizer, "genetic_enabled", False) and not _fast_ga_eval:
        from biotopo.engine.genetic import run_genetic_topology_evolution

        ga_out = run_genetic_topology_evolution(spec, return_top_k=1)
        spec = ga_out["champion_spec"]
        if _initial_x_3d is None:
            _initial_x_3d = ga_out.get("champion_xphys_3d")
        ga_report = ga_out.get("genetic_report")

    spec, eff_grav_scale = _resolve_effective_loads(spec)
    mat = get_effective_structural_material(spec)
    fem_bounds = compute_fem_domain_bounds(spec)
    (fx0, fx1), (fy0, fy1), (fz0, fz1) = fem_bounds
    bx, by, bz = fx1 - fx0, fy1 - fy0, fz1 - fz0
    nx, ny, nz, _elem_nom = get_fem_resolution(
        spec,
        extents=(bx, by, bz),
        voxel_budget_override=(1200 if _fast_ga_eval else None),
    )
    dx = bx / max(nx, 1)
    dy = by / max(ny, 1)
    dz = bz / max(nz, 1)
    elem_mm = float((dx * dy * dz) ** (1.0 / 3.0))

    xs = np.linspace(fx0 + dx * 0.5, fx1 - dx * 0.5, nx, dtype=np.float32)
    ys = np.linspace(fy0 + dy * 0.5, fy1 - dy * 0.5, ny, dtype=np.float32)
    zs = np.linspace(fz0 + dz * 0.5, fz1 - dz * 0.5, nz, dtype=np.float32)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")

    nel = nx * ny * nz
    enodes = element_nodes(nx, ny, nz)
    ndof = 3 * (nx + 1) * (ny + 1) * (nz + 1)

    solid = np.zeros(nel, dtype=bool)
    void = np.zeros(nel, dtype=bool)
    anchor_fixed_elems = np.zeros(nel, dtype=bool)
    ground_fixed_elems = np.zeros(nel, dtype=bool)
    zone_support_specs: List[Tuple[np.ndarray, bool, Optional[str]]] = []

    load_cases: List[np.ndarray] = []
    load_names: List[str] = []
    scale = max(1.0, spec.loads.model_scale)
    h_real = elem_mm * scale
    dyn = max(0.1, spec.loads.dynamic_factor)

    is_arch = is_architectural_or_room_spec(spec)
    has_room_cavs = any(z.role == "room_cavity" for z in spec.zones)
    has_structural_zones = any(z.role in ("anchor", "ground_contact", "load") for z in spec.zones)
    use_arch_shell = is_arch and (has_room_cavs or (not has_explicit_stroke_skeleton(spec) and not has_structural_zones))
    solid_bodies = [z for z in spec.zones if z.role == "solid_body"]
    plate_strokes_all = [st for st in (spec.strokes or []) if st.kind == "plate"]
    is_pure_sculpt = spec.bionic.archetype == "organic_sculpt"
    ground_zones_all = get_ground_contact_zones(spec)
    body_sdf: Optional[np.ndarray] = None

    if use_arch_shell:
        # Architectural shell: rooms are void, inner dome liner is solid, outer envelope is design
        room_zones, arch_openings_fem, common_floor_z = resolve_architecture_zones(spec)
        inner_cav = np.full_like(X, 1e6, dtype=np.float32)
        outer_shell = np.full_like(X, 1e6, dtype=np.float32)

        for rz in room_zones:
            rz_al = rz.model_copy(update={"shape": "dome", "center": (rz.center[0], rz.center[1], common_floor_z + rz.height * 0.5)})
            cav = zone_sdf(X, Y, Z, rz_al)
            inner_cav = np.minimum(inner_cav, cav)
            out_z = rz_al.model_copy(
                update={
                    "radius": rz.radius + elem_mm * 3.5,
                    "hole_radius": (rz.hole_radius if rz.hole_radius > 0.2 else rz.radius) + elem_mm * 3.5,
                    "height": rz.height + elem_mm * 3.5,
                }
            )
            outer_shell = _smin(outer_shell, zone_sdf(X, Y, Z, out_z), k=8.0)

        void_3d = (inner_cav < -elem_mm * 0.6) | (outer_shell > elem_mm * 1.5)
        for op in arch_openings_fem:
            void_3d |= zone_sdf(X, Y, Z, op) < 0.0

        solid_3d = (~void_3d) & (np.abs(inner_cav) <= elem_mm * 1.2)
        fixed_3d = (~void_3d) & (Z <= common_floor_z + elem_mm * 1.8)

        solid = solid_3d.ravel()
        void = void_3d.ravel()
        anchor_fixed_elems = fixed_3d.ravel()
    elif is_pure_sculpt and (spec.strokes or solid_bodies):
        use_hollow_fem = float(getattr(spec.bionic, "hollow_wall_mm", 0.0)) > 0.05
        pos_strokes_fem = [st for st in spec.strokes if st.kind != "cutout"]
        pos_count_fem = len(pos_strokes_fem)
        if use_hollow_fem or pos_count_fem >= 12:
            sculpt_k = float(np.clip(spec.bionic.organic_blend_radius * 0.65, max(2.2, elem_mm * 0.9), max(5.5, spec.bionic.organic_blend_radius * 0.85)))
        else:
            sculpt_k = max(
                1.2 * float(elem_mm),
                float(spec.bionic.organic_blend_radius) * 0.85,
            )
        base_strokes_fem = pos_strokes_fem if use_hollow_fem else spec.strokes
        body_sdf = (
            evaluate_strokes_sdf(X, Y, Z, base_strokes_fem, blend_k=sculpt_k, allow_dish=(not use_hollow_fem))
            if base_strokes_fem
            else np.full_like(X, 1e6, dtype=np.float32)
        )
        for sb in solid_bodies:
            if _is_exact_thickness_solid_body(sb):
                body_sdf = np.minimum(body_sdf, zone_sdf(X, Y, Z, sb, use_hole=False))
            else:
                body_sdf = _smin(body_sdf, bionic_solid_body_sdf(X, Y, Z, sb, spec), k=sculpt_k)
        non_exact_sb_fem = [z for z in solid_bodies if not bool(getattr(z, "preserve_exact_thickness", False))]
        if len(non_exact_sb_fem) >= 2:
            body_sdf = _smin(body_sdf, build_bionic_member_gussets_sdf(X, Y, Z, spec, elem_mm), k=sculpt_k)

        ground_zones = ground_zones_all
        ground_names = {gz.name for gz in ground_zones}
        z_ground_fem: Optional[float] = None
        if ground_zones:
            gp_sdf, z_ground_fem = build_ground_contact_pads_sdf(X, Y, Z, spec, elem_mm)
            body_sdf = _smin(body_sdf, gp_sdf, k=min(sculpt_k, 4.0))
            if z_ground_fem is not None:
                body_sdf = np.maximum(body_sdf, float(z_ground_fem) - Z)

        if use_hollow_fem:
            for cst in spec.strokes:
                if _is_pocket_cutout_stroke(cst):
                    body_sdf = np.maximum(body_sdf, -_stroke_sdf_single(X, Y, Z, cst))
            eff_wall_fem = max(float(getattr(spec.bionic, "hollow_wall_mm", 2.0)), elem_mm * 1.15)
            body_sdf = np.maximum(body_sdf, -(body_sdf + eff_wall_fem))

        anchors_fem = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
        loads_fem = [z for z in spec.zones if z.role == "load"]
        active_modes_fem = resolve_active_construction_modes(spec)
        is_fixed_solid_sculpt = (
            spec.bionic.construction_mode == "solid_shell"
            and len(active_modes_fem) == 1
            and spec.bionic.bio_pattern == "solid"
            and float(getattr(spec.bionic, "spatial_freedom", 0.0)) <= 0.12
        )
        eff_sp_fem = max(
            float(np.clip(getattr(spec.bionic, "spatial_freedom", 0.0), 0.0, 1.0)),
            0.82 if spec.bionic.construction_mode == "hyper_spatial" else (0.68 if "hyper_spatial" in active_modes_fem else 0.0),
        )
        if (not use_hollow_fem) and (not is_fixed_solid_sculpt) and anchors_fem and loads_fem:
            if len(spec.strokes) >= 6 and eff_sp_fem <= 0.15:
                outside_sculpt = body_sdf > elem_mm * 0.95
            else:
                corridor_sdf = np.full_like(X, 1e6, dtype=np.float32)
                r_corr = max(elem_mm * 2.5, (0.22 + 0.14 * eff_sp_fem) * max(bx, by, bz))
                for anc in anchors_fem:
                    p_a = np.array(anc.center, dtype=np.float32)
                    for ld in loads_fem:
                        p_l = np.array(ld.center, dtype=np.float32)
                        d_corr = _eval_segment_capsules(X, Y, Z, [(p_a, r_corr), (p_l, r_corr)])
                        corridor_sdf = np.minimum(corridor_sdf, d_corr)
                outside_sculpt = (body_sdf > elem_mm * (3.5 + 2.8 * eff_sp_fem)) & (corridor_sdf > elem_mm * (2.5 + 1.5 * eff_sp_fem))
        else:
            outside_sculpt = body_sdf > (elem_mm * 0.65 if use_hollow_fem else elem_mm * 1.2)

        void = outside_sculpt.ravel()
        for cst in spec.strokes:
            if cst.kind == "cutout" and not getattr(cst, "applies_to", None):
                if use_hollow_fem and _is_pocket_cutout_stroke(cst):
                    continue
                d_cut = _stroke_sdf_single(X, Y, Z, cst).ravel()
                void |= d_cut < -elem_mm * 0.20
        for ko in [z for z in spec.zones if z.role in ("keep_out", "opening")]:
            d_ko = zone_sdf(X, Y, Z, ko, use_hole=False).ravel()
            void |= d_ko < -elem_mm * 0.25
        for anc in anchors_fem:
            if anc.name in ground_names and z_ground_fem is not None:
                d_pad = build_ground_contact_pads_sdf(
                    X, Y, Z, spec.model_copy(update={"zones": [anc]}), elem_mm
                )[0].ravel()
                mask_pad = (d_pad <= elem_mm * 1.05) & (~void)
                solid |= mask_pad
                if np.any(mask_pad):
                    z_min_pad = float(np.min(Z.ravel()[mask_pad]))
                    mask_a = mask_pad & (Z.ravel() <= z_min_pad + elem_mm * 0.45)
                    ground_fixed_elems |= mask_a
                    zone_support_specs.append((mask_a, True, getattr(anc, "fixed_dofs", None)))
            else:
                d_anc = zone_sdf(X, Y, Z, anc, use_hole=False).ravel()
                mask_a = (d_anc <= elem_mm * 1.1) & (~void)
                anchor_fixed_elems |= mask_a
                solid |= mask_a
                zone_support_specs.append((mask_a, False, getattr(anc, "fixed_dofs", None)))
        for ld in loads_fem:
            if not _load_zone_adds_boss(ld, plate_strokes_all):
                continue
            d_ld = zone_sdf(X, Y, Z, ld, use_hole=False).ravel()
            solid |= (d_ld <= elem_mm * 0.95) & (~void)
        if not np.any(anchor_fixed_elems | ground_fixed_elems) and np.any(~void):
            non_void_x = X.ravel()[~void]
            x_cut = float(np.percentile(non_void_x, 15))
            anchor_fixed_elems = (X.ravel() <= x_cut) & (~void)
            solid |= anchor_fixed_elems
        if is_fixed_solid_sculpt:
            shell_tol = elem_mm * 0.65 if use_hollow_fem else elem_mm * 0.9
            solid = (body_sdf.ravel() <= shell_tol) & (~void)
            void |= body_sdf.ravel() > shell_tol
        else:
            # Freeze anchor/load pads and a medial core scaled to member thickness (or shell wall when hollow)
            min_body_sdf = float(np.min(body_sdf)) if body_sdf.size > 0 else 0.0
            core_depth_thresh = min(-elem_mm * 0.55, max(-elem_mm * 2.2, min_body_sdf * 0.45))
            core_solid = (body_sdf.ravel() <= core_depth_thresh) & (~void)
            if np.sum((~void) & (~(solid | core_solid))) >= max(8, int(0.18 * np.sum(~void))):
                solid |= core_solid
    else:
        anchors = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
        loads = [z for z in spec.zones if z.role == "load"]
        keep_outs = [z for z in spec.zones if z.role in ("keep_out", "opening")]
        ground_zones_mech = ground_zones_all
        ground_names_mech = {gz.name for gz in ground_zones_mech}
        z_ground_mech = get_ground_plane_z(spec, ground_zones_mech)

        for anc in anchors:
            if anc.name in ground_names_mech and z_ground_mech is not None:
                d_pad = build_ground_contact_pads_sdf(
                    X, Y, Z, spec.model_copy(update={"zones": [anc]}), elem_mm
                )[0].ravel()
                mask_pad = d_pad <= elem_mm * 0.85
                solid |= mask_pad
                if np.any(mask_pad):
                    z_min_pad = float(np.min(Z.ravel()[mask_pad]))
                    mask_a = mask_pad & (Z.ravel() <= z_min_pad + elem_mm * 0.45)
                    ground_fixed_elems |= mask_a
                    zone_support_specs.append((mask_a, True, getattr(anc, "fixed_dofs", None)))
            else:
                d_anc = zone_sdf(X, Y, Z, anc, use_hole=False).ravel()
                mask_a = d_anc <= elem_mm * 0.75
                solid |= mask_a
                anchor_fixed_elems |= mask_a
                zone_support_specs.append((mask_a, False, getattr(anc, "fixed_dofs", None)))
            if anc.shape == "cylinder" and 0.1 < anc.hole_radius < anc.radius:
                d_hole = zone_sdf(X, Y, Z, anc.model_copy(update={"height": anc.height + 6.0}), use_hole=True).ravel()
                void |= d_hole < -elem_mm * 0.35

        for ld in loads:
            if _load_zone_adds_boss(ld, plate_strokes_all):
                d_ld = zone_sdf(X, Y, Z, ld, use_hole=False).ravel()
                solid |= d_ld <= elem_mm * 0.75
            if ld.shape == "cylinder" and 0.1 < ld.hole_radius < ld.radius:
                d_hole = zone_sdf(X, Y, Z, ld.model_copy(update={"height": ld.height + 6.0}), use_hole=True).ravel()
                void |= d_hole < -elem_mm * 0.35

        for sb in solid_bodies:
            d_sb = zone_sdf(X, Y, Z, sb, use_hole=False).ravel()
            solid |= d_sb <= elem_mm * 0.5

        if spec.strokes:
            pos_strokes_mech = [st for st in spec.strokes if st.kind != "cutout"]
            cut_strokes_mech = [st for st in spec.strokes if st.kind == "cutout"]
            targeted_cuts_mech = [st for st in cut_strokes_mech if getattr(st, "applies_to", None)]
            global_cuts_mech = [st for st in cut_strokes_mech if not getattr(st, "applies_to", None)]
            if has_explicit_stroke_skeleton(spec) and pos_strokes_mech:
                skel_k = max(2.0, min(spec.bionic.organic_blend_radius * 0.55, 4.0))
                body_sdf = evaluate_strokes_sdf(X, Y, Z, pos_strokes_mech + targeted_cuts_mech, blend_k=skel_k, allow_dish=False)
                for sb in solid_bodies:
                    if _is_exact_thickness_solid_body(sb):
                        body_sdf = np.minimum(body_sdf, zone_sdf(X, Y, Z, sb, use_hole=False))
                    else:
                        body_sdf = _smin(body_sdf, bionic_solid_body_sdf(X, Y, Z, sb, spec), k=skel_k)
                for zn in anchors + [ld for ld in loads if _load_zone_adds_boss(ld, plate_strokes_all)]:
                    body_sdf = np.minimum(body_sdf, zone_sdf(X, Y, Z, zn, use_hole=False))
                void |= body_sdf.ravel() > elem_mm * 1.10
                solid |= (body_sdf.ravel() <= -elem_mm * 0.45) & (~void)
                for cst in global_cuts_mech:
                    void |= _stroke_sdf_single(X, Y, Z, cst).ravel() < -elem_mm * 0.20
            else:
                st_pos = evaluate_strokes_sdf(X, Y, Z, spec.strokes, blend_k=max(3.0, spec.bionic.organic_blend_radius * 0.5)).ravel()
                solid |= st_pos <= elem_mm * 0.45

        for ko in keep_outs:
            d_ko = zone_sdf(X, Y, Z, ko, use_hole=False).ravel()
            void |= d_ko < -elem_mm * 0.25

    solid[void] = False
    anchor_fixed_elems[void] = False
    ground_fixed_elems[void] = False
    fixed_elems = anchor_fixed_elems | ground_fixed_elems
    if not np.any(fixed_elems):
        # Fallback: fix lowest Z layer of non-void elements
        z_min_mask = (Z <= zs[1]).ravel() & (~void)
        anchor_fixed_elems = z_min_mask if np.any(z_min_mask) else np.zeros(nel, dtype=bool)
        if not np.any(anchor_fixed_elems):
            anchor_fixed_elems[0] = True
        fixed_elems = anchor_fixed_elems

    fixed_node_parts: List[np.ndarray] = []
    if np.any(anchor_fixed_elems):
        fixed_node_parts.append(enodes[anchor_fixed_elems].ravel())
    if np.any(ground_fixed_elems):
        # Fix ONLY the 4 bottom-face nodes (:4) of the lowest footpad voxel layer so the footpad
        # undergoes physical compression/shear and develops real Von Mises stress at ground contact.
        fixed_node_parts.append(enodes[ground_fixed_elems, :4].ravel())
    fixed_nodes = np.unique(np.concatenate(fixed_node_parts))

    fixed_dofs_arr: Optional[np.ndarray] = None
    if any(d is not None and d != "xyz" for _m, _g, d in zone_support_specs):
        axis_map = {"x": 0, "y": 1, "z": 2}
        fixed_dof_mask = np.zeros(ndof, dtype=bool)
        for m_elem, is_g, dof_str in zone_support_specs:
            m_eff = m_elem & (~void)
            if not np.any(m_eff):
                continue
            znodes = enodes[m_eff, :4].ravel() if is_g else enodes[m_eff].ravel()
            for ax_ch in (dof_str or "xyz"):
                fixed_dof_mask[3 * znodes + axis_map[ax_ch]] = True
        if np.any(fixed_dof_mask):
            fixed_dofs_arr = np.flatnonzero(fixed_dof_mask)

    if (
        is_pure_sculpt
        and (spec.strokes or solid_bodies)
        and spec.bionic.construction_mode == "solid_shell"
        and spec.bionic.bio_pattern == "solid"
    ):
        # Static stress analysis on the exact solid sculpted body geometry
        design = np.zeros(nel, dtype=bool)
    else:
        design = (~solid) & (~void)
        if not np.any(design):
            design = ~void

    # Gravity unit direction vector
    g_dir = np.array(spec.loads.gravity_dir, dtype=float)
    g_norm = float(np.linalg.norm(g_dir))
    if g_norm > 1e-6:
        g_dir = g_dir / g_norm
    else:
        g_dir = np.array([0.0, 0.0, -1.0], dtype=float)

    # Build External Load Cases (Point loads + Live mass + Snow + Wind)
    F_combined = np.zeros(ndof, dtype=float)
    separate_cases: List[Tuple[str, np.ndarray]] = []
    load_zones_fem = [z for z in spec.zones if z.role == "load"]

    for ld in load_zones_fem:
        fx, fy, fz = ld.force_vector
        if abs(fx) + abs(fy) + abs(fz) < 1e-3:
            continue
        d_ld = zone_sdf(X, Y, Z, ld, use_hole=False).ravel()
        ld_elems = np.flatnonzero((d_ld <= elem_mm * 1.1) & (~void))
        if len(ld_elems) == 0 and not _load_zone_adds_boss(ld, plate_strokes_all):
            ld_elems = np.flatnonzero((d_ld <= elem_mm * 2.5) & (~void))
        if len(ld_elems) == 0:
            # Nearest non-void element to load center
            dist2 = ((X - ld.center[0]) ** 2 + (Y - ld.center[1]) ** 2 + (Z - ld.center[2]) ** 2).ravel()
            if np.any(~void):
                dist2 = np.where(~void, dist2, 1e18)
            ld_elems = np.array([int(np.argmin(dist2))])
        ld_nodes = np.unique(enodes[ld_elems].ravel())
        F_case = np.zeros(ndof, dtype=float)
        F_case[3 * ld_nodes + 0] += (fx * dyn) / len(ld_nodes)
        F_case[3 * ld_nodes + 1] += (fy * dyn) / len(ld_nodes)
        F_case[3 * ld_nodes + 2] += (fz * dyn) / len(ld_nodes)
        F_combined += F_case
        separate_cases.append((ld.name, F_case))

    # Apply explicit live_load_mass_kg onto upper structural shell/plate when no explicit `load` zones exist
    if (not load_zones_fem) and getattr(spec.loads, "live_load_mass_kg", None) is not None and float(spec.loads.live_load_mass_kg) > 0.0:
        f_live_mag = float(spec.loads.live_load_mass_kg) * 9.81 * eff_grav_scale * dyn
        if f_live_mag > 1e-4:
            non_void_3d = ~void.reshape(X.shape)
            if np.any(non_void_3d):
                z_top_thresh = float(np.percentile(Z[non_void_3d], 78))
                top_mask = (Z >= z_top_thresh) & non_void_3d
                top_elems = np.flatnonzero(top_mask.ravel())
                if len(top_elems) > 0:
                    top_nodes = np.unique(enodes[top_elems].ravel())
                    F_live = np.zeros(ndof, dtype=float)
                    for d_ax in range(3):
                        F_live[3 * top_nodes + d_ax] += (f_live_mag * float(g_dir[d_ax])) / len(top_nodes)
                    F_combined += F_live
                    separate_cases.append(("ciezar_uzytkowy", F_live))

    active_3d = (~void).reshape(nx, ny, nz)
    snow_force_n = 0.0
    plate_pressure_vert_n = 0.0

    # Distributed surface pressure (kPa = 1e-3 N/mm^2) directly on plate strokes without protruding load bosses
    plate_pressure_strokes = [
        st for st in plate_strokes_all
        if float(getattr(st, "surface_pressure_kpa", 0.0) or 0.0) > 0.0
    ]
    if plate_pressure_strokes and np.any(active_3d):
        for row in plate_pressure_loads(plate_pressure_strokes, xs, ys, zs, active_3d, area_scale=scale * scale * dyn):
            F_plate = np.zeros(ndof, dtype=float)
            face_nodes = enodes[row["elements"]][:, row["face_corners"]].ravel()
            for d_ax in range(3):
                if abs(row["force_n"][d_ax]) > 1e-9:
                    np.add.at(F_plate, 3 * face_nodes + d_ax, np.repeat(row["share"] * row["force_n"][d_ax] / 4.0, 4))
            plate_pressure_vert_n += abs(float(row["force_n"][2]))
            F_combined += F_plate
            separate_cases.append((f"cisnienie_{row['name']}", F_plate))

    # Snow load (kPa = 1e-3 N/mm^2) acting downward on the 1-voxel top exposed projected roof surface
    if spec.loads.snow_kpa > 1e-3 and np.any(active_3d):
        snow_mpa = float(spec.loads.snow_kpa) * 1e-3  # N/mm^2
        col_has = np.any(active_3d, axis=2)
        ii, jj = np.nonzero(col_has)
        if len(ii) > 0:
            k_top = nz - 1 - np.argmax(active_3d[ii, jj, ::-1], axis=1)
            top_elems = ii * (ny * nz) + jj * nz + k_top
            top_nodes = np.unique(enodes[top_elems].ravel())
            area_total_mm2 = len(top_elems) * (dx * scale) * (dy * scale)
            total_snow_N = snow_mpa * area_total_mm2 * dyn
            snow_force_n = float(total_snow_N)
            F_snow = np.zeros(ndof, dtype=float)
            F_snow[3 * top_nodes + 2] -= total_snow_N / len(top_nodes)
            F_combined += F_snow
            separate_cases.append(("snieg", F_snow))

    # Wind pressure (kPa) on 1-voxel windward exposed exterior surface along both +wind_dir and -wind_dir
    F_wind_pos: Optional[np.ndarray] = None
    F_wind_neg: Optional[np.ndarray] = None
    if spec.loads.wind_kpa > 1e-3 and np.any(active_3d):
        wind_mpa = float(spec.loads.wind_kpa) * 1e-3
        rad = np.radians(spec.loads.wind_dir_deg)
        wx, wy = float(np.cos(rad)), float(np.sin(rad))
        ii_w, jj_w, kk_w = np.nonzero(active_3d)
        if len(ii_w) > 0:
            t_coord = X[ii_w, jj_w, kk_w] * (-wy) + Y[ii_w, jj_w, kk_w] * wx
            t0 = float(np.min(t_coord))
            bin_w = max(abs(dx * wy), abs(dy * wx), 1e-4)
            bin_t = np.floor((t_coord - t0) / bin_w + 1e-4).astype(np.int64)
            ray_key = bin_t * nz + kk_w
            along = X[ii_w, jj_w, kk_w] * wx + Y[ii_w, jj_w, kk_w] * wy

            # +wind_dir: first exposed voxel per (bin_t, k) ray entering from -w
            ord_pos = np.lexsort((along, ray_key))
            keys_pos = ray_key[ord_pos]
            first_pos = np.r_[True, keys_pos[1:] != keys_pos[:-1]]
            sel_pos = ord_pos[first_pos]
            w_elems_pos = ii_w[sel_pos] * (ny * nz) + jj_w[sel_pos] * nz + kk_w[sel_pos]
            if len(w_elems_pos) > 0:
                w_nodes_pos = np.unique(enodes[w_elems_pos].ravel())
                area_pos_mm2 = len(w_elems_pos) * (bin_w * scale) * (dz * scale)
                f_pos_n = wind_mpa * area_pos_mm2 * dyn
                F_wind_pos = np.zeros(ndof, dtype=float)
                F_wind_pos[3 * w_nodes_pos + 0] += (f_pos_n * wx) / len(w_nodes_pos)
                F_wind_pos[3 * w_nodes_pos + 1] += (f_pos_n * wy) / len(w_nodes_pos)
                separate_cases.append(("wiatr_plus", F_wind_pos))

            # -wind_dir: first exposed voxel per (bin_t, k) ray entering from +w (bidirectional wind)
            ord_neg = np.lexsort((-along, ray_key))
            keys_neg = ray_key[ord_neg]
            first_neg = np.r_[True, keys_neg[1:] != keys_neg[:-1]]
            sel_neg = ord_neg[first_neg]
            w_elems_neg = ii_w[sel_neg] * (ny * nz) + jj_w[sel_neg] * nz + kk_w[sel_neg]
            if len(w_elems_neg) > 0:
                w_nodes_neg = np.unique(enodes[w_elems_neg].ravel())
                area_neg_mm2 = len(w_elems_neg) * (bin_w * scale) * (dz * scale)
                f_neg_n = wind_mpa * area_neg_mm2 * dyn
                F_wind_neg = np.zeros(ndof, dtype=float)
                F_wind_neg[3 * w_nodes_neg + 0] -= (f_neg_n * wx) / len(w_nodes_neg)
                F_wind_neg[3 * w_nodes_neg + 1] -= (f_neg_n * wy) / len(w_nodes_neg)
                separate_cases.append(("wiatr_minus", F_wind_neg))

    if spec.loads.load_combination == "separate" and len(separate_cases) >= 1:
        for name, fc in separate_cases:
            load_cases.append(fc)
            load_names.append(name)
    elif F_wind_pos is not None and F_wind_neg is not None:
        load_cases.append(F_combined + F_wind_pos)
        load_names.append("combined_wind_pos")
        load_cases.append(F_combined + F_wind_neg)
        load_names.append("combined_wind_neg")
        F_combined = F_combined + F_wind_pos
    else:
        load_cases.append(F_combined)
        load_names.append("combined")

    # Self-weight gravity acceleration [m/s^2] = 9.81 * gravity_g * dynamic_factor * self_weight_factor
    include_sw = bool(getattr(spec.loads, "include_self_weight", True))
    sw_factor = max(0.0, float(getattr(spec.loads, "self_weight_factor", 1.0))) if include_sw else 0.0
    gravity_acc = g_dir * (9.81 * float(spec.loads.gravity_g) * dyn * sw_factor)

    # Apply a small default downward test load only when NO loads/gravity/live-mass/snow/wind are configured on a non-0g empty spec
    if (
        np.linalg.norm(F_combined) < 1e-3
        and np.linalg.norm(gravity_acc) < 1e-3
        and not ground_zones_all
        and not load_zones_fem
        and getattr(spec.loads, "live_load_mass_kg", None) is None
        and include_sw
    ):
        gravity_acc = np.array([0.0, 0.0, -9.81], dtype=float)

    hw_profile = spec.bionic.hardware_profile
    q_tier = getattr(spec.bionic, "mesh_quality", "high")
    is_stress_opt = spec.optimizer.method in ("stress_constrained", "auto_supreme", "hybrid_mix")
    if hw_profile == "local_fast" or q_tier == "draft":
        if is_stress_opt:
            n_iters = min(18, max(10, spec.optimizer.max_iterations // 2))
        else:
            n_iters = min(14, max(8, spec.optimizer.max_iterations // 3))
    elif hw_profile == "high_end_workstation":
        max_n = 32 if is_stress_opt else 24
        n_iters = min(max_n, max(14, spec.optimizer.max_iterations))
    else:
        max_n = 26 if is_stress_opt else 20
        n_iters = min(max_n, max(12, int(round(spec.optimizer.max_iterations * 0.75))))
    if _fast_ga_eval:
        n_iters = min(10, max(8, int(spec.optimizer.max_iterations)))
    rmin_elems = min(4.5, max(1.35, (spec.optimizer.filter_radius_mm or (elem_mm * 1.45)) / elem_mm))
    hom = get_character_homogenization(spec)

    initial_x_1d: Optional[np.ndarray] = None
    if _initial_x_3d is not None and getattr(_initial_x_3d, "ndim", 0) == 3:
        arr3 = np.asarray(_initial_x_3d, dtype=np.float32)
        if arr3.shape != (nx, ny, nz):
            arr3 = zoom(
                arr3,
                (
                    nx / max(arr3.shape[0], 1),
                    ny / max(arr3.shape[1], 1),
                    nz / max(arr3.shape[2], 1),
                ),
                order=1,
            )
        initial_x_1d = np.clip(arr3.ravel(), 0.02, 0.98).astype(float)

    has_skel_or_sb = has_explicit_stroke_skeleton(spec) or bool(solid_bodies)
    min_vf_clamp = 0.06 if has_skel_or_sb else 0.14

    prob = FEMProblem(
        nx=nx,
        ny=ny,
        nz=nz,
        h_real=h_real,
        E=mat.E_mpa,
        nu=mat.nu,
        density=mat.density_kg_m3,
        design=design,
        solid=solid,
        void=void,
        fixed_nodes=fixed_nodes,
        load_cases=load_cases,
        load_case_names=load_names,
        gravity_acc=gravity_acc,
        volfrac=float(np.clip(spec.bionic.volume_fraction, min_vf_clamp, 0.85)),
        penal=spec.optimizer.penal,
        rmin=rmin_elems,
        method=spec.optimizer.method,
        max_iter=n_iters,
        allowable_stress_mpa=mat.allowable_mpa,
        target_safety_factor=float(spec.optimizer.target_safety_factor),
        stress_limit_mpa=spec.optimizer.stress_limit_mpa,
        compressive_strength_ratio=float(getattr(mat, "compressive_strength_ratio", 1.0)),
        E_eff_ratio=hom["E_eff_ratio"],
        stress_k_factor=hom["stress_k_factor"],
        aniso_axes=hom["aniso_axes"],
        shear_scale=hom["shear_scale"],
        structural_label=hom["structural_label"],
        methods_mix=tuple(getattr(spec.optimizer, "methods_mix", []) or ()),
        perturbation_strength=float(getattr(spec.optimizer, "perturbation_strength", 0.15)),
        perturbation_warmup_ratio=float(getattr(spec.optimizer, "perturbation_warmup_ratio", 0.35)),
        spatial_dropout_rate=float(getattr(spec.optimizer, "spatial_dropout_rate", 0.10)),
        random_seed=int(getattr(spec.optimizer, "random_seed", 42)),
        initial_x=initial_x_1d,
        symmetry=tuple(getattr(spec.optimizer, "symmetry", []) or ()),
        fixed_dofs=fixed_dofs_arr,
        cancel_event=cancel_event,
        engine=str(getattr(spec, "engine", "classic") or "classic"),
    )

    opt = TopologyOptimizer(prob, preview_every=0)
    res = opt.run()
    fem_undilated_vol_mm3: Optional[float] = None
    if body_sdf is not None:
        undilated_mask = (body_sdf.ravel() <= 0.0) & (~void)
        if np.any(undilated_mask):
            fem_undilated_vol_mm3 = float(np.sum(np.clip(res.xphys, 0.0, 1.0)[undilated_mask]) * (dx * dy * dz))
    res.solver_stats = {
        **(res.solver_stats or {}),
        "fem_bounds": fem_bounds,
        "snow_force_n": round(float(snow_force_n), 2),
        "plate_pressure_force_n": round(float(plate_pressure_vert_n), 2),
        "load_case_names": list(load_names),
        **({"fem_undilated_vol_mm3": round(fem_undilated_vol_mm3, 2)} if fem_undilated_vol_mm3 is not None else {}),
        **({"fft_homogenization": hom["fft_homogenization"]} if "fft_homogenization" in hom else {}),
        **({"genetic_report": ga_report} if ga_report is not None else {}),
    }
    if is_pure_sculpt and body_sdf is not None and (spec.strokes or solid_bodies) and np.any(design):
        # Preserve full FEM density contrast while keeping a continuous structural spine inside thin primitives
        min_body_sdf = float(np.min(body_sdf)) if body_sdf.size > 0 else 0.0
        core_mask = (body_sdf.ravel() <= min(-elem_mm * 0.85, min_body_sdf * 0.35)) & (~void)
        res.xphys[core_mask] = np.maximum(res.xphys[core_mask], 0.42)

    scale_corr = _point_load_scale_correction(spec)
    if scale_corr > 1.0:
        res.vm_stress = (res.vm_stress * scale_corr).astype(res.vm_stress.dtype)

    if ground_zones_all:
        ground_stats = compute_ground_contact_fem_stats(spec, res, nx, ny, nz)
        if ground_stats.get("ground_contacts"):
            z_g_fem = get_ground_plane_z(spec, ground_zones_all)
            z_g_val = float(
                z_g_fem if z_g_fem is not None else min(gz.center[2] - gz.height * 0.5 for gz in ground_zones_all)
            )
            max_gz_h = max((float(gz.height) for gz in ground_zones_all), default=6.0)
            upper_mask = (res.xphys > 0.32) & (Z.ravel() > z_g_val + max(elem_mm * 1.6, max_gz_h * 1.4, 8.0))
            if not np.any(upper_mask):
                upper_mask = res.xphys > 0.32
            ref_body_vm = float(np.percentile(res.vm_stress[upper_mask], 92)) if np.any(upper_mask) else None
            gc_vm_3d = evaluate_ground_contact_stress_grid(
                spec, X, Y, Z, ground_stats, elem_mm, ref_body_vm=ref_body_vm
            ).ravel()
            active_gc = res.xphys > 0.32
            res.vm_stress[active_gc] = np.maximum(res.vm_stress[active_gc], gc_vm_3d[active_gc])

    return res, (nx, ny, nz)


def compute_ground_contact_fem_stats(
    spec: BionicSpec,
    fem_res: FEMResult,
    fnx: int,
    fny: int,
    fnz: int,
) -> Dict[str, Any]:
    """
    Compute per-contact-point ground reaction forces, load shares, and nominal bearing pressure
    from 3D Hex8 FEM nodal reactions at all ground-contact points.
    """
    ground_zones = get_ground_contact_zones(spec)
    if not ground_zones:
        return {
            "ground_contact_count": 0,
            "ground_contacts": [],
            "ground_total_force_n": 0.0,
            "ground_total_shear_n": 0.0,
            "ground_load_balance_pct": 100.0,
            "ground_uplift_detected": False,
        }

    z_ground = get_ground_plane_z(spec, ground_zones)
    z_g = float(z_ground if z_ground is not None else min(z.center[2] - z.height * 0.5 for z in ground_zones))
    fem_bounds = (getattr(fem_res, "solver_stats", None) or {}).get("fem_bounds") or compute_fem_domain_bounds(spec)
    (fx0, fx1), (fy0, fy1), (fz0, fz1) = fem_bounds
    bx, by, bz = fx1 - fx0, fy1 - fy0, fz1 - fz0
    elem_mm = float(((bx / max(fnx, 1)) * (by / max(fny, 1)) * (bz / max(fnz, 1))) ** (1.0 / 3.0))
    scale = max(1.0, float(getattr(spec.loads, "model_scale", 1.0)))

    R = getattr(fem_res, "nodal_reactions", None)
    per_zone_R = [np.zeros(3, dtype=np.float64) for _ in ground_zones]

    if R is not None and len(R) == (fnx + 1) * (fny + 1) * (fnz + 1):
        nxs = np.linspace(fx0, fx1, fnx + 1, dtype=np.float64)
        nys = np.linspace(fy0, fy1, fny + 1, dtype=np.float64)
        nzs = np.linspace(fz0, fz1, fnz + 1, dtype=np.float64)
        NX, NY, NZ = np.meshgrid(nxs, nys, nzs, indexing="ij")
        coords = np.stack([NX.ravel(), NY.ravel(), NZ.ravel()], axis=1)

        r_mag = np.linalg.norm(R, axis=1)
        active = np.flatnonzero(r_mag > 1e-6)
        if len(active) > 0:
            max_pad_h = max(float(gz.height) for gz in ground_zones)
            z_tol = z_g + max(elem_mm * 2.2, max_pad_h * 1.4, 8.0)
            gz_xy = np.array([[float(gz.center[0]), float(gz.center[1])] for gz in ground_zones], dtype=np.float64)
            gz_rad = np.array([max(float(gz.radius) * 4.2, elem_mm * 3.5, 32.0) for gz in ground_zones], dtype=np.float64)
            for nid in active:
                if coords[nid, 2] > z_tol:
                    continue
                d_xy = np.hypot(coords[nid, 0] - gz_xy[:, 0], coords[nid, 1] - gz_xy[:, 1])
                k_best = int(np.argmin(d_xy))
                if d_xy[k_best] <= gz_rad[k_best]:
                    per_zone_R[k_best] += R[nid]

    total_pos_fn = sum(max(0.0, float(rv[2])) for rv in per_zone_R)
    total_abs_fn = sum(abs(float(rv[2])) for rv in per_zone_R)
    denom_fn = total_pos_fn if total_pos_fn > 1e-4 else max(total_abs_fn, 1e-6)

    contacts: List[Dict[str, Any]] = []
    tot_shear_x = 0.0
    tot_shear_y = 0.0
    uplift = False

    n_gz = max(1, len(ground_zones))
    cent_xy_fem: Optional[Tuple[float, float]] = None
    if len(ground_zones) >= 2:
        cent_xy_fem = (
            float(np.mean([float(g.center[0]) for g in ground_zones])),
            float(np.mean([float(g.center[1]) for g in ground_zones])),
        )

    for gz, rv in zip(ground_zones, per_zone_R):
        rx, ry, rz = float(rv[0]), float(rv[1]), float(rv[2])
        tot_shear_x += rx
        tot_shear_y += ry
        # Rz > 0 means ground pushes upward on foot -> foot pushes downward onto ground with Fn = Rz
        fn_val = rz
        shear_val = float(np.hypot(rx, ry))
        if rz < -1.0:
            uplift = True
        gz_params = _ground_pad_params(spec, gz, z_g, elem_mm, cent_xy=cent_xy_fem, n_gz=n_gz)
        r_nom = float(gz_params["r_bot"])
        if gz.shape == "box":
            rx0_n = float(gz.radius)
            ry0_n = float(gz.hole_radius) if gz.hole_radius > 0.2 else rx0_n
            if gz_params["has_leg"]:
                r_lg = float(gz_params["r_leg"])
                rx_nom = min(max(rx0_n * 1.24, r_lg * 1.72, r_lg + 3.0), max(r_lg * 1.92, rx0_n * 1.30))
                ry_nom = min(max(ry0_n * 1.24, r_lg * 1.72, r_lg + 3.0), max(r_lg * 1.92, ry0_n * 1.30))
            else:
                rx_nom = max(rx0_n * 1.06, rx0_n + 1.2)
                ry_nom = max(ry0_n * 1.06, ry0_n + 1.2)
            area_nom = 4.0 * rx_nom * ry_nom
        else:
            area_nom = float(np.pi * r_nom * r_nom * (1.06 if (gz_params["has_dir"] and gz_params["has_leg"]) else 1.0))
        area_nom_real = area_nom * (scale ** 2)
        share_pct = 100.0 * max(0.0, fn_val) / denom_fn if total_pos_fn > 1e-4 else (100.0 / len(ground_zones))
        press_mpa = abs(fn_val) / max(area_nom_real, 0.25)
        tau_mpa = shear_val / max(area_nom_real, 0.25)
        contact_vm_mpa = float(np.hypot(press_mpa, np.sqrt(3.0) * tau_mpa))
        contacts.append({
            "name": gz.name,
            "center": [round(float(gz.center[0]), 2), round(float(gz.center[1]), 2), round(z_g, 2)],
            "radius_mm": round(r_nom, 2),
            "contact_area_mm2": round(area_nom, 2),
            "reaction_n": [round(rx, 1), round(ry, 1), round(rz, 1)],
            "normal_force_n": round(fn_val, 1),
            "shear_force_n": round(shear_val, 1),
            "load_share_pct": round(share_pct, 1),
            "bearing_pressure_mpa": round(press_mpa, 4),
            "contact_stress_mpa": round(contact_vm_mpa, 4),
            "coplanar_gap_mm": 0.0,
            "is_uplift": bool(rz < -1.0),
        })

    shares = [c["load_share_pct"] for c in contacts if c["load_share_pct"] >= 0.0]
    if len(shares) >= 2 and max(shares) > 1e-3:
        balance_pct = round(100.0 * min(shares) / max(shares), 1)
    elif shares:
        balance_pct = 100.0
    else:
        balance_pct = 0.0

    max_p = max((c["bearing_pressure_mpa"] for c in contacts), default=0.0)
    mean_p = sum(c["bearing_pressure_mpa"] for c in contacts) / max(len(contacts), 1)
    tot_area = sum(c["contact_area_mm2"] for c in contacts)

    return {
        "ground_plane_z_mm": round(z_g, 2),
        "ground_contact_count": len(contacts),
        "ground_contacts": contacts,
        "ground_total_force_n": round(total_pos_fn if total_pos_fn > 1e-4 else total_abs_fn, 1),
        "ground_total_shear_n": round(float(np.hypot(tot_shear_x, tot_shear_y)), 1),
        "ground_contact_area_mm2": round(tot_area, 2),
        "ground_contact_area_cm2": round(tot_area / 100.0, 2),
        "ground_max_pressure_mpa": round(max_p, 4),
        "ground_mean_pressure_mpa": round(mean_p, 4),
        "ground_load_balance_pct": balance_pct,
        "ground_max_coplanar_gap_mm": 0.0,
        "ground_uplift_detected": uplift,
    }


def build_fem_metrics(
    spec: BionicSpec,
    fem_res: FEMResult,
    fnx: int,
    fny: int,
    fnz: int,
    genetic_report: Optional[Dict[str, Any]] = None,
    sdf_solid_volume_mm3: Optional[float] = None,
) -> Dict[str, Any]:
    """Build standardized FEM engineering metrics dict from a solved FEMResult."""
    mat = get_effective_structural_material(spec)
    active_vm = fem_res.vm_stress[fem_res.xphys > 0.35]
    if len(active_vm) == 0:
        active_vm = fem_res.vm_stress
    max_vm = (
        float(np.percentile(fem_res.vm_stress[fem_res.xphys > 0.5], 98))
        if np.any(fem_res.xphys > 0.5)
        else float(np.max(fem_res.vm_stress))
    )
    max_vm = max(0.05, round(max_vm, 2))
    mean_vm = max(0.02, round(float(np.mean(active_vm)), 2))
    fem_kt_ratio = round(float(max_vm / max(mean_vm, 0.02)), 2)
    allowable = max(0.5, mat.allowable_mpa)
    safety_factor = round(min(99.0, allowable / max_vm), 2)
    target_sf = max(1.0, float(spec.optimizer.target_safety_factor))
    design_allow = round(float(spec.optimizer.stress_limit_mpa or (allowable / target_sf)), 2)
    ground_stats = compute_ground_contact_fem_stats(spec, fem_res, fnx, fny, fnz)

    stats = getattr(fem_res, "solver_stats", None) or {}
    fem_bounds_m = stats.get("fem_bounds") or compute_fem_domain_bounds(spec)
    (m_fx0, m_fx1), (m_fy0, m_fy1), (m_fz0, m_fz1) = fem_bounds_m
    bx, by, bz = m_fx1 - m_fx0, m_fy1 - m_fy0, m_fz1 - m_fz0
    elem_mm = float(((bx / max(fnx, 1)) * (by / max(fny, 1)) * (bz / max(fnz, 1))) ** (1.0 / 3.0))
    scale_sw = max(1.0, float(spec.loads.model_scale))
    h_real = elem_mm * scale_sw
    dyn = max(0.1, float(spec.loads.dynamic_factor))
    eff_sdf_vol = (
        float(sdf_solid_volume_mm3)
        if sdf_solid_volume_mm3 is not None
        else (float(stats["sdf_solid_volume_mm3"]) if stats.get("sdf_solid_volume_mm3") is not None else None)
    )
    if eff_sdf_vol is not None and eff_sdf_vol > 0.0:
        sw_mass_kg = eff_sdf_vol * 1e-9 * (scale_sw ** 3) * float(mat.density_kg_m3)
    elif stats.get("fem_undilated_vol_mm3") is not None and float(stats["fem_undilated_vol_mm3"]) > 0.0:
        sw_mass_kg = float(stats["fem_undilated_vol_mm3"]) * 1e-9 * (scale_sw ** 3) * float(mat.density_kg_m3)
    else:
        sw_mass_kg = float(np.sum(np.clip(fem_res.xphys, 0.0, 1.0)) * mat.density_kg_m3 * (h_real ** 3) * 1e-9)
    include_sw = bool(getattr(spec.loads, "include_self_weight", True))
    sw_factor = max(0.0, float(getattr(spec.loads, "self_weight_factor", 1.0))) if include_sw else 0.0
    sw_force_n = sw_mass_kg * 9.81 * float(spec.loads.gravity_g) * dyn * sw_factor

    spec_eff, eff_g_live = _resolve_effective_loads(spec)
    load_zones = [z for z in spec_eff.zones if z.role == "load"]
    g_dir = np.array(spec.loads.gravity_dir, dtype=float)
    g_norm = max(float(np.linalg.norm(g_dir)), 1e-6)
    g_uz = abs(float(g_dir[2])) / g_norm

    if load_zones:
        f_vec_sum = np.sum([np.array(z.force_vector, dtype=float) for z in load_zones], axis=0) * dyn
        live_force_n = float(np.linalg.norm(f_vec_sum))
        live_vert_n = float(abs(f_vec_sum[2]))
        f_1g_sum = np.sum(
            [np.array(z.force_vector, dtype=float) for z in apply_effective_load_direction(spec).zones if z.role == "load"],
            axis=0,
        )
        nom_live_n = float(abs(f_1g_sum[2])) if abs(f_1g_sum[2]) > 0.5 else float(np.linalg.norm(f_1g_sum))
        live_mass_kg = (
            float(spec.loads.live_load_mass_kg)
            if getattr(spec.loads, "live_load_mass_kg", None) is not None
            else (nom_live_n / 9.81)
        )
    elif getattr(spec.loads, "live_load_mass_kg", None) is not None and float(spec.loads.live_load_mass_kg) > 0.0:
        live_mass_kg = float(spec.loads.live_load_mass_kg)
        live_force_n = live_mass_kg * 9.81 * eff_g_live * dyn
        live_vert_n = live_force_n * g_uz
    else:
        live_mass_kg = 0.0
        live_force_n = 0.0
        live_vert_n = 0.0

    snow_vert_n = float(stats.get("snow_force_n", 0.0))
    plate_pressure_vert_n = float(stats.get("plate_pressure_force_n", 0.0))
    total_vertical_n = live_vert_n + sw_force_n * g_uz + snow_vert_n + plate_pressure_vert_n

    ga_rep = (
        genetic_report
        if genetic_report is not None
        else stats.get("genetic_report")
    )
    first_eigenfreq_hz = round(float(stats.get("first_eigenfreq_hz") or 0.0), 2)
    raw_blf = stats.get("buckling_load_factor")
    buckling_load_factor = round(float(raw_blf if raw_blf is not None else 50.0), 2)
    raw_stab = stats.get("stability_ok")
    stability_ok = bool(raw_stab) if raw_stab is not None else bool(buckling_load_factor >= 1.25)

    warnings_list: List[str] = []
    vf_target = float(spec.bionic.volume_fraction)
    vf_solver_target = float(stats.get("volume_fraction_target", vf_target))
    vf_mean_fb = float(np.mean(np.clip(fem_res.xphys, 0.0, 1.0)))
    vf_design = float(stats.get("volume_fraction_design_achieved", vf_mean_fb))
    vf_total = float(stats.get("volume_fraction_total_achieved", vf_mean_fb))
    passive_solid_frac = float(stats.get("passive_solid_fraction", 0.0))
    if vf_total > vf_target * 1.15:
        warnings_list.append(
            f"Osiągnięty udział objętości ({vf_total:.2f}, projektowy {vf_design:.2f}) przekracza cel volume_fraction={vf_target:.2f} o >15% "
            f"z powodu pasywnych brył solid_body/stref stałych (udział pasywny {passive_solid_frac:.2f}) lub dolnego progu gęstości ({vf_solver_target:.2f})."
        )

    member_thicknesses: List[float] = []
    for st in getattr(spec, "strokes", ()) or ():
        if st.kind == "cutout":
            continue
        if st.kind in ("spine", "plate") and has_explicit_section(st):
            from biotopo.engine.plate_load import plate_half_dims

            w_min, _w_max, t_min, _t_max = plate_half_dims(st)
            member_thicknesses.append(2.0 * min(w_min, t_min))
            continue
        fy_st = max(0.04, float(st.flatten_y))
        fz_st = max(0.04, float(st.flatten_z))
        min_r_st = float(st.radius_end) if st.kind == "ring" else min(float(st.radius_start), float(st.radius_end))
        member_thicknesses.append(2.0 * min_r_st * min(1.0, fy_st, fz_st))
    for sb in getattr(spec, "zones", ()) or ():
        if sb.role != "solid_body":
            continue
        if sb.shape in ("box", "dome", "ellipsoid"):
            rx_sb = float(sb.radius)
            ry_sb = float(sb.hole_radius) if float(sb.hole_radius) > 0.2 else rx_sb
            rz_sb = float(sb.height) * 0.5
            member_thicknesses.append(2.0 * min(rx_sb, ry_sb, rz_sb))
        elif sb.shape == "cylinder":
            member_thicknesses.append(min(2.0 * float(sb.radius), float(sb.height)))
        else:
            member_thicknesses.append(2.0 * float(sb.radius))
    min_member_thickness_mm = min(member_thicknesses) if member_thicknesses else None
    real_max_dim_mm = max(float(v) for v in spec.bounding_box_mm) * max(1.0, float(getattr(spec.loads, "model_scale", 1.0) or 1.0))
    coarse_sf_unreliable = bool(
        (min_member_thickness_mm is not None and elem_mm > 1e-6 and min_member_thickness_mm < 3.0 * elem_mm)
        or (real_max_dim_mm > 1000.0 and elem_mm > 20.0)
    )
    if coarse_sf_unreliable:
        if min_member_thickness_mm is not None and elem_mm > 1e-6 and min_member_thickness_mm < 3.0 * elem_mm:
            warnings_list.append(
                f"Pręty/płyty mają mniej niż 3 elementy MES na przekrój (min. {min_member_thickness_mm:.1f} mm < 3×{elem_mm:.1f} mm) — szacunek SF z siatki zgrubnej jest niewiarygodny; uruchom Sprawdzenie gotowej bryły (final_check)."
            )
        else:
            warnings_list.append(
                f"Obiekt wielkogabarytowy ({real_max_dim_mm / 1000.0:.2f} m) przy elemencie MES {elem_mm:.1f} mm — szacunek SF z siatki zgrubnej jest niewiarygodny; uruchom Sprawdzenie gotowej bryły (final_check)."
            )

    stress_constraint_active = bool(
        getattr(fem_res, "stress_constraint_active", False) or stats.get("stress_constraint_active", False)
    )
    peak_stress_ratio = float(
        stats.get("peak_stress_ratio", getattr(fem_res, "peak_stress_ratio", 0.0) or (max_vm / max(design_allow, 0.25)))
    )

    archetype_stroke_mode_note: Optional[str] = None
    if has_explicit_stroke_skeleton(spec):
        arch_name = str(getattr(spec.bionic, "archetype", "mechanical_bracket"))
        n_pos_st = len([s for s in (spec.strokes or []) if s.kind != "cutout"])
        if arch_name == "bionic_architecture" and is_architectural_or_room_spec(spec):
            archetype_stroke_mode_note = (
                f"Tryb bionic_architecture + {n_pos_st} jawnych krzywych strokes: geometria pomieszczeń/kopuły steruje powłoką bazową, a strokes dodają żebra i stropy."
            )
        else:
            archetype_stroke_mode_note = (
                f"Jawne krzywe strokes ({n_pos_st} elementów) sterują geometrią pierwotną bezpośrednio; archetyp '{arch_name}' nie moduluje współczynników gusset/taper w trybie szkieletu krzywych."
            )

    eng_req = str(stats.get("engine_requested", getattr(spec, "engine", "classic") or "classic"))
    eng_fem_used = str(stats.get("engine_fem_used", "classic"))
    eng_fem_fb = stats.get("engine_fem_fallback_reason")
    eng_fb_used = bool(eng_req == "v2" and eng_fem_used == "classic")

    return {
        "engine_requested": eng_req,
        "engine_fem_used": eng_fem_used,
        "engine_fem_fallback_reason": eng_fem_fb,
        "engine_used": "v2" if (eng_req == "v2" and eng_fem_used == "v2") else "classic",
        "engine_fallback_used": eng_fb_used,
        "engine_fallback_reason": eng_fem_fb if eng_fb_used else None,
        "engine_fallback_reason_en": eng_fem_fb if eng_fb_used else None,
        "fem_grid": [fnx, fny, fnz],
        "fem_elem_mm": round(elem_mm, 2),
        "fem_iterations": fem_res.iterations,
        "fem_time_sec": round(fem_res.time_s, 2),
        "compliance_mJ": round(fem_res.compliance, 3),
        "max_von_mises_mpa": max_vm,
        "fem_mean_vm_mpa": mean_vm,
        "fem_kt_ratio": fem_kt_ratio,
        "allowable_stress_mpa": round(allowable, 1),
        "design_allowable_mpa": design_allow,
        "safety_factor": safety_factor,
        "target_safety_factor": round(target_sf, 2),
        "stress_utilization_pct": round(min(999.0, 100.0 * max_vm / max(design_allow, 0.25)), 1),
        "strength_target_met": bool(safety_factor >= target_sf - 0.05),
        "stress_constraint_active": stress_constraint_active,
        "peak_stress_ratio": round(peak_stress_ratio, 4),
        "coarse_sf_unreliable": coarse_sf_unreliable,
        "min_member_thickness_mm": round(min_member_thickness_mm, 2) if min_member_thickness_mm is not None else None,
        "first_eigenfreq_hz": first_eigenfreq_hz,
        "buckling_load_factor": buckling_load_factor,
        "stability_ok": stability_ok,
        "adaptive_volfrac": float(stats.get("adaptive_volfrac", spec.bionic.volume_fraction)),
        "volume_fraction_target": round(vf_target, 4),
        "volume_fraction_design_achieved": round(vf_design, 4),
        "volume_fraction_total_achieved": round(vf_total, 4),
        "passive_solid_fraction": round(passive_solid_frac, 4),
        "structural_label": str(stats.get("structural_label", f"{getattr(spec.bionic, 'construction_mode', 'solid_shell')}:{getattr(spec.bionic, 'bio_pattern', 'solid')}")),
        "E_eff_ratio": float(stats.get("E_eff_ratio", 1.0)),
        "stress_k_factor": float(stats.get("stress_k_factor", 1.0)),
        "aniso_axes": stats.get("aniso_axes", [1.0, 1.0, 1.0]),
        "disp_scale_note": "Dwuskalowy Hex8 MES (8 pkt Gaussa + homogenizacja charakteru struktury)",
        "max_displacement_mm": round(fem_res.max_disp_mm, 4),
        "material_id": mat.id,
        "material_name": mat.name,
        "E_mpa": mat.E_mpa,
        "density_kg_m3": mat.density_kg_m3,
        "gravity_g": spec.loads.gravity_g,
        "dynamic_factor": spec.loads.dynamic_factor,
        "include_self_weight": include_sw,
        "self_weight_factor": round(sw_factor, 2),
        "gravity_scales_live_load": bool(getattr(spec.loads, "gravity_scales_live_load", True)),
        "self_weight_mass_kg": round(sw_mass_kg, 3),
        "self_weight_force_n": round(sw_force_n, 2),
        "live_load_mass_kg": round(live_mass_kg, 2),
        "live_load_force_n": round(live_force_n, 1),
        "plate_pressure_force_n": round(plate_pressure_vert_n, 2),
        "total_vertical_load_n": round(total_vertical_n, 1),
        "primary_load_mode": getattr(spec.loads, "primary_load_mode", "auto"),
        "primary_load_dir": list(getattr(spec.loads, "primary_load_dir", (0.0, 0.0, -1.0))),
        "snow_kpa": spec.loads.snow_kpa,
        "wind_kpa": spec.loads.wind_kpa,
        "optimizer_method": spec.optimizer.method,
        "symmetry": list(stats.get("symmetry", getattr(spec.optimizer, "symmetry", []) or [])),
        "perturbation_strength": stats.get("perturbation_strength", 0.0),
        "warmup_iters": stats.get("warmup_iters", 0),
        "spatial_dropout_rate": stats.get("spatial_dropout_rate", 0.0),
        "random_seed": stats.get("random_seed", 42),
        "compliance_history": [round(c, 2) for c in fem_res.compliance_history[-12:]],
        "warnings": warnings_list,
        **(
            {"sdf_solid_volume_mm3": round(eff_sdf_vol, 2)}
            if eff_sdf_vol is not None
            else {}
        ),
        **(
            {"archetype_stroke_mode_note": archetype_stroke_mode_note}
            if archetype_stroke_mode_note is not None
            else {}
        ),
        **(
            {"fft_homogenization": stats["fft_homogenization"]}
            if stats.get("fft_homogenization") is not None
            else {}
        ),
        **(
            {"genetic_report": ga_rep}
            if ga_rep is not None
            else {}
        ),
        **ground_stats,
    }


def stress_to_colormap_rgba(
    vm_values: np.ndarray,
    ref_values: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Map Von Mises stress array [MPa] to contrast-normalized FEM rainbow RGBA vertex colors."""
    n = len(vm_values)
    rgba = np.zeros((n, 4), dtype=np.uint8)
    if n == 0:
        return rgba
    v_ref_arr = ref_values if (ref_values is not None and len(ref_values) > 0) else vm_values
    v_low = float(np.percentile(v_ref_arr, 5))
    v_high = max(float(np.percentile(v_ref_arr, 97.5)), v_low + 1e-4)
    v_floor = v_low * 0.85
    denom = max(v_high - v_floor, 1e-4)
    t_rel = np.clip((vm_values - v_floor) / denom, 0.0, 1.0)
    t_norm = np.power(t_rel, 0.88)

    rgba[:, 0] = np.clip(np.interp(t_norm, [0.0, 0.45, 0.72, 1.0], [30, 40, 245, 239]), 0, 255).astype(np.uint8)
    rgba[:, 1] = np.clip(np.interp(t_norm, [0.0, 0.25, 0.55, 0.8, 1.0], [90, 210, 225, 195, 50]), 0, 255).astype(np.uint8)
    rgba[:, 2] = np.clip(np.interp(t_norm, [0.0, 0.3, 0.65, 1.0], [235, 220, 60, 45]), 0, 255).astype(np.uint8)
    rgba[:, 3] = 255
    return rgba


def build_fem_preview_mesh(
    fem_res: FEMResult,
    fnx: int,
    fny: int,
    fnz: int,
    spec: BionicSpec,
    threshold: float = 0.32,
) -> trimesh.Trimesh:
    """Create a lightweight colored hexahedral voxel preview mesh of Stage 2 FEM density & Von Mises stress."""
    fem_bounds = (getattr(fem_res, "solver_stats", None) or {}).get("fem_bounds") or compute_fem_domain_bounds(spec)
    (fx0, fx1), (fy0, fy1), (fz0, fz1) = fem_bounds
    bx, by, bz = fx1 - fx0, fy1 - fy0, fz1 - fz0
    xphys = fem_res.xphys.reshape((fnx, fny, fnz))
    vm = fem_res.vm_stress.reshape((fnx, fny, fnz))

    mask = xphys >= threshold
    if not np.any(mask):
        mask = xphys >= float(np.percentile(xphys, 75))

    idx = np.argwhere(mask)
    if len(idx) == 0:
        return trimesh.creation.box(extents=[bx * 0.2, by * 0.2, bz * 0.2])

    dx, dy, dz = bx / fnx, by / fny, bz / fnz
    vm_active = vm[mask]
    rgba = stress_to_colormap_rgba(vm_active)

    # Vectorized unit box assembly (8 verts, 12 tris per active element)
    sx, sy, sz = dx * 0.48, dy * 0.48, dz * 0.48
    unit_v = np.array(
        [
            [-sx, -sy, -sz], [sx, -sy, -sz], [sx, sy, -sz], [-sx, sy, -sz],
            [-sx, -sy, sz], [sx, -sy, sz], [sx, sy, sz], [-sx, sy, sz],
        ],
        dtype=np.float32,
    )
    unit_f = np.array(
        [
            [0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7],
            [0, 1, 5], [0, 5, 4], [2, 3, 7], [2, 7, 6],
            [0, 4, 7], [0, 7, 3], [1, 2, 6], [1, 6, 5],
        ],
        dtype=np.int64,
    )
    centers = np.column_stack([
        fx0 + (idx[:, 0] + 0.5) * dx,
        fy0 + (idx[:, 1] + 0.5) * dy,
        fz0 + (idx[:, 2] + 0.5) * dz,
    ]).astype(np.float32)

    n = len(centers)
    all_v = (centers[:, None, :] + unit_v[None, :, :]).reshape((-1, 3))
    offsets = (np.arange(n, dtype=np.int64) * 8)[:, None, None]
    all_f = (unit_f[None, :, :] + offsets).reshape((-1, 3))
    all_vc = np.repeat(rgba, 8, axis=0)
    return trimesh.Trimesh(vertices=all_v, faces=all_f, vertex_colors=all_vc, process=False)


def compute_tight_active_bounds(
    spec: BionicSpec,
    xphys_3d: Optional[np.ndarray] = None,
    pad_mm: float = 16.0,
) -> Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]:
    """Compute tight active world AABB around geometry + generous air margin so MC surface is always closed."""
    bx, by, bz = spec.bounding_box_mm
    max_dim = max(bx, by, bz)
    active_modes_b = resolve_active_construction_modes(spec)
    eff_spatial_b = effective_spatial_freedom(spec, active_modes_b)
    pad = max(pad_mm, max_dim * (0.06 + 0.08 * eff_spatial_b), spec.bionic.cortical_shell_mm * 4.0)
    is_arch = is_architectural_or_room_spec(spec)
    wall_extra = max(8.0, spec.bionic.cortical_shell_mm * 3.5, max_dim * 0.03) if is_arch else (max_dim * 0.06 * eff_spatial_b)

    xs_pts: List[float] = []
    ys_pts: List[float] = []
    zs_pts: List[float] = []

    z_pad_xy = max(8.0, spec.bionic.cortical_shell_mm * 3.0) + wall_extra
    z_pad_z = 8.0 + wall_extra

    for z in spec.zones:
        if z.role == "opening" or (z.role == "keep_out" and spec.strokes):            # nothing grows in a free place: it must not make the grid coarser
            continue
        if z.shape == "polygon" and getattr(z, "polygon_xy", None) and len(z.polygon_xy) >= 3:
            for acc, (lo_p, hi_p), pad_p in zip((xs_pts, ys_pts, zs_pts), polygon_zone_bounds(z), (z_pad_xy, z_pad_xy, z_pad_z)):
                acc.extend([lo_p - pad_p, hi_p + pad_p])
            continue
        if z.shape in ("box", "dome", "ellipsoid"):
            ex = max(float(z.radius), 2.0) + z_pad_xy
            ey = max(float(z.hole_radius) if float(z.hole_radius) > 0.0 else float(z.radius), 2.0) + z_pad_xy
            ez = max(float(z.height) * 0.5, 2.0) + z_pad_z
        else:
            ext_r = max(z.radius, getattr(z, "hole_radius", 0.0), 4.0) + z_pad_xy
            ext_h = z.height * 0.5 + z_pad_z
            ex = ext_h if z.axis == "x" and z.shape == "cylinder" else ext_r
            ey = ext_h if z.axis == "y" and z.shape == "cylinder" else ext_r
            ez = ext_h if z.axis == "z" else ext_r
        xs_pts.extend([z.center[0] - ex, z.center[0] + ex])
        ys_pts.extend([z.center[1] - ey, z.center[1] + ey])
        zs_pts.extend([z.center[2] - ez, z.center[2] + ez])

    for st in spec.strokes:
        if st.kind == "cutout":
            continue
        if st.kind in ("shell", "wall"):
            sx0, sx1, sy0, sy1, sz0, sz1 = _shell_or_wall_aabb(st, pad_mm=4.0)
            xs_pts.extend([sx0, sx1])
            ys_pts.extend([sy0, sy1])
            zs_pts.extend([sz0, sz1])
            continue
        if st.kind == "ring" and st.points:
            rx0, rx1, ry0, ry1, rz0, rz1 = _ring_stroke_aabb(st, pad_mm=4.0)
            xs_pts.extend([rx0, rx1])
            ys_pts.extend([ry0, ry1])
            zs_pts.extend([rz0, rz1])
            continue
        samples_st = _stroke_samples(st)
        if st.kind == "plate" and st.points:
            px0, px1, py0, py1, pz0, pz1 = _plate_stroke_aabb(st, samples_st, pad_mm=4.0)
            xs_pts.extend([px0, px1])
            ys_pts.extend([py0, py1])
            zs_pts.extend([pz0, pz1])
            continue
        if len(samples_st) >= 2 and has_explicit_section(st):
            px0, px1, py0, py1, pz0, pz1 = _explicit_section_aabb(st, samples_st, pad_mm=8.0)
            xs_pts.extend([px0, px1])
            ys_pts.extend([py0, py1])
            zs_pts.extend([pz0, pz1])
            continue
        r_max_s = max(float(st.radius_start), float(st.radius_end))
        rx_m = r_max_s + 8.0
        ry_m = r_max_s * max(0.04, float(st.flatten_y)) + 8.0
        rz_m = r_max_s * max(0.04, float(st.flatten_z)) + 8.0
        pts_iter = [s[0] for s in samples_st] if samples_st else st.points
        for p in pts_iter:
            xs_pts.extend([float(p[0]) - rx_m, float(p[0]) + rx_m])
            ys_pts.extend([float(p[1]) - ry_m, float(p[1]) + ry_m])
            zs_pts.extend([float(p[2]) - rz_m, float(p[2]) + rz_m])

    (fx0_b, fx1_b), (fy0_b, fy1_b), (fz0_b, fz1_b) = compute_fem_domain_bounds(spec)
    fbx_b, fby_b, fbz_b = fx1_b - fx0_b, fy1_b - fy0_b, fz1_b - fz0_b

    if xphys_3d is not None and xphys_3d.size > 0 and not spec.strokes and not is_arch:
        active = np.argwhere(xphys_3d >= 0.20)
        if len(active) > 0:
            fnx, fny, fnz = xphys_3d.shape
            dx, dy, dz = fbx_b / fnx, fby_b / fny, fbz_b / fnz
            xs_pts.extend([
                float(fx0_b + active[:, 0].min() * dx - dx),
                float(fx0_b + (active[:, 0].max() + 1) * dx + dx),
            ])
            ys_pts.extend([
                float(fy0_b + active[:, 1].min() * dy - dy),
                float(fy0_b + (active[:, 1].max() + 1) * dy + dy),
            ])
            zs_pts.extend([
                float(fz0_b + active[:, 2].min() * dz - dz),
                float(fz0_b + (active[:, 2].max() + 1) * dz + dz),
            ])

    if not xs_pts:
        return (
            (fx0_b - pad, fx1_b + pad),
            (fy0_b - pad, fy1_b + pad),
            (fz0_b - pad, fz1_b + pad),
        )

    xmin = min(xs_pts) - pad
    xmax = max(xs_pts) + pad
    ymin = min(ys_pts) - pad
    ymax = max(ys_pts) + pad
    zmin = min(zs_pts) - pad
    zmax = max(zs_pts) + pad

    # Cap runaway coordinates while still preserving shifted domain origins or slightly wider prototypes
    fx_mid = 0.5 * (fx0_b + fx1_b)
    fy_mid = 0.5 * (fy0_b + fy1_b)
    fz_mid = 0.5 * (fz0_b + fz1_b)
    xmin = max(xmin, fx_mid - bx * 1.5 - pad)
    xmax = min(xmax, fx_mid + bx * 1.5 + pad)
    ymin = max(ymin, fy_mid - by * 1.5 - pad)
    ymax = min(ymax, fy_mid + by * 1.5 + pad)
    zmin = max(zmin, fz_mid - bz * 1.5 - pad)
    zmax = min(zmax, fz_mid + max(bz * 0.5, bz) * 1.5 + pad)

    # Guarantee safe positive span
    if xmax - xmin < 16.0:
        cx = 0.5 * (xmin + xmax)
        xmin, xmax = cx - 8.0, cx + 8.0
    if ymax - ymin < 16.0:
        cy = 0.5 * (ymin + ymax)
        ymin, ymax = cy - 8.0, cy + 8.0
    if zmax - zmin < 16.0:
        cz = 0.5 * (zmin + zmax)
        zmin, zmax = cz - 8.0, cz + 8.0

    return (xmin, xmax), (ymin, ymax), (zmin, zmax)


ADDED_BRANCH_CELLS = 1.9                                                # least radius of a member added by the program, in grid cells


def added_branches(spec: BionicSpec, voxel_mm: float) -> int:
    """How many members the program adds between the supports and the seat or load of this design."""
    if spec.bionic.archetype != "organic_sculpt" or not spec.strokes:
        return 0
    X, Y, Z = np.meshgrid(*[np.array([-1.0, 1.0], dtype=np.float32)] * 3, indexing="ij")
    out: List[str] = []
    build_spatial_sculpt_bionics_sdf(spec, X, Y, Z, float(voxel_mm), np.zeros_like(X), np.zeros_like(X), np.ones_like(X), record=out)
    return len(out)


def _under_plate_axis(X: np.ndarray, Y: np.ndarray, pts: np.ndarray, reach: float) -> Tuple[np.ndarray, np.ndarray]:
    """(cells within `reach` of the axis of a plate seen from above, height of the axis at the nearest place)."""
    near, z_axis = np.full(X.shape, np.inf, dtype=np.float32), np.zeros(X.shape, dtype=np.float32)
    for a, b in zip(pts[:-1], pts[1:]):
        d = b - a
        t = np.clip(((X - a[0]) * d[0] + (Y - a[1]) * d[1]) / max(float(d[0] ** 2 + d[1] ** 2), 1e-9), 0.0, 1.0)
        q = np.hypot(X - a[0] - t * d[0], Y - a[1] - t * d[1])
        z_axis = np.where(q < near, a[2] + t * d[2], z_axis)
        near = np.minimum(near, q)
    return near <= reach, z_axis.astype(np.float32)


def build_spatial_sculpt_bionics_sdf(
    spec: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    rho_fem: np.ndarray,
    vm_highres: np.ndarray,
    base_sdf: np.ndarray,
    record: Optional[List[str]] = None,
) -> np.ndarray:
    """
    `record` collects one name for each member added here (see `added_branches`).
    Apply Mattheck SKO stress-adaptive surface remodeling and grow 3D spatial dendritic Y-branches
    and under-plate vaulted spaceframe ribs driven by FEM density & Von Mises stress fields.
    """
    use_hollow = float(getattr(spec.bionic, "hollow_wall_mm", 0.0)) > 0.05
    max_dim = max(spec.bounding_box_mm)

    plates = [st for st in spec.strokes if st.kind == "plate" and len(st.points) >= 2]
    loads = [z for z in spec.zones if z.role == "load"]
    horiz_plates: List[OrganicStroke] = []
    vert_plates: List[OrganicStroke] = []
    for pl in plates:
        p_arr = np.asarray(pl.points, dtype=np.float32)
        span_xy = max(float(np.ptp(p_arr[:, 0])), float(np.ptp(p_arr[:, 1])), float(pl.radius_start) * float(pl.flatten_y))
        span_z = max(float(np.ptp(p_arr[:, 2])), float(pl.radius_start) * float(pl.flatten_z))
        if span_xy > span_z * 1.15:
            horiz_plates.append(pl)
        if span_z >= span_xy * 0.65:
            vert_plates.append(pl)

    a_skin_mask = np.zeros(X.shape, dtype=bool)
    clear_guard_sdf = np.full(X.shape, -1e6, dtype=np.float32)
    for pl in horiz_plates:
        p_arr = np.asarray(pl.points, dtype=np.float32)
        x_pad = _plate_half_max(pl)[0] * 0.90
        half_t = _plate_half_max(pl)[1]
        z_mid_pl: Any = float(np.mean(p_arr[:, 2]))
        if float(np.ptp(p_arr[:, 1])) >= float(np.ptp(p_arr[:, 0])):
            in_xy = (np.abs(X - float(np.mean(p_arr[:, 0]))) <= x_pad + 3.0) & (
                (Y >= float(np.min(p_arr[:, 1])) - 3.0) & (Y <= float(np.max(p_arr[:, 1])) + 3.0)
            )
        else:                                                           # a plate laid across: judged along its own axis, or members added below come out through its top
            in_xy, z_mid_pl = _under_plate_axis(X, Y, p_arr, x_pad + 3.0)
        z_ceil_pl = z_mid_pl - max(half_t * 0.35, float(voxel_mm) * 0.5)
        clear_guard_sdf = np.maximum(clear_guard_sdf, np.where(in_xy, Z - z_ceil_pl, -1e6)).astype(np.float32)
        a_skin_mask |= in_xy & (Z >= z_mid_pl - half_t * 0.25) & (np.abs(base_sdf) < float(voxel_mm) * 3.2)

    for pl in vert_plates:
        p_arr = np.asarray(pl.points, dtype=np.float32)
        mean_y = float(np.mean(p_arr[:, 1]))
        x_pad = max(float(pl.radius_start), float(pl.radius_end)) * 0.90
        in_xz = (np.abs(X - float(np.mean(p_arr[:, 0]))) <= x_pad + 3.0) & (
            (Z >= float(np.min(p_arr[:, 2])) - 2.0) & (Z <= float(np.max(p_arr[:, 2])) + 4.0)
        )
        half_t = min(_plate_half_max(pl))
        if mean_y >= 0.0:
            y_front_ceil = float(np.min(p_arr[:, 1])) + max(half_t * 0.35, float(voxel_mm) * 0.5)
            clear_guard_sdf = np.maximum(clear_guard_sdf, np.where(in_xz, y_front_ceil - Y, -1e6)).astype(np.float32)
            a_skin_mask |= in_xz & (Y <= mean_y + half_t * 0.25) & (np.abs(base_sdf) < float(voxel_mm) * 3.2)
        else:
            y_front_ceil = float(np.max(p_arr[:, 1])) - max(half_t * 0.35, float(voxel_mm) * 0.5)
            clear_guard_sdf = np.maximum(clear_guard_sdf, np.where(in_xz, Y - y_front_ceil, -1e6)).astype(np.float32)
            a_skin_mask |= in_xz & (Y >= mean_y - half_t * 0.25) & (np.abs(base_sdf) < float(voxel_mm) * 3.2)

    for ld in loads:
        fx, fy, fz = ld.force_vector
        fn = float(np.sqrt(fx * fx + fy * fy + fz * fz))
        if fn > 1e-5:
            ax, ay, az = -float(fx) / fn, -float(fy) / fn, -float(fz) / fn
            cx, cy, cz = ld.center
            dx_l, dy_l, dz_l = X - cx, Y - cy, Z - cz
            along = dx_l * ax + dy_l * ay + dz_l * az
            d_ld = np.sqrt(dx_l * dx_l + dy_l * dy_l + dz_l * dz_l)
            a_skin_mask |= (
                (along > -float(voxel_mm) * 0.5)
                & (d_ld < max(float(ld.radius), 8.0) + 6.0)
                & (np.abs(base_sdf) < float(voxel_mm) * 3.5)
            )

    # A. Stress concentration reduction (Mattheck SKO surface thickening on hot spots, calibrated to safety factor)
    in_body = base_sdf <= float(voxel_mm)
    vm_mean = max(float(np.mean(vm_highres[in_body])), 0.05) if np.any(in_body) else 0.05
    mat = get_effective_structural_material(spec)
    sigma_ref = max(mat.allowable_mpa / max(float(spec.optimizer.target_safety_factor), 1.0), 1.0)
    abs_load_factor = float(np.clip(np.percentile(vm_highres[in_body], 98) / sigma_ref, 0.15, 1.0)) if np.any(in_body) else 0.15
    stress_ratio = np.clip(vm_highres / vm_mean, 0.0, 4.0).astype(np.float32)
    hot_band = (stress_ratio > 1.35) & (np.abs(base_sdf) < float(voxel_mm) * 3.5)
    if np.any(hot_band):
        bulge_cap = (0.22 if use_hollow else 0.75) * abs_load_factor
        bulge_gain = 0.32 * abs_load_factor
        raw_bulge = (
            np.clip((stress_ratio - 1.32) * bulge_gain, 0.0, bulge_cap)
            * float(voxel_mm)
            * np.exp(-((base_sdf / max(float(voxel_mm) * 2.5, 1.0)) ** 2))
        ).astype(np.float32)
        if np.any(a_skin_mask):
            raw_bulge = np.where(a_skin_mask, 0.0, raw_bulge).astype(np.float32)
        stress_bulge = gaussian_filter(raw_bulge, sigma=1.0).astype(np.float32)
        out_sdf = np.where(np.abs(base_sdf) < float(voxel_mm) * 3.5, base_sdf - stress_bulge, base_sdf).astype(np.float32)
    else:
        out_sdf = base_sdf.copy()

    # B. 3D spatial dendritic branching, root junction flares & under-plate vaulted ribs for non-hollow structures
    if float(getattr(spec.bionic, "hollow_wall_mm", 0.0)) > 0.05:
        return out_sdf

    if not getattr(spec.bionic, "added_branches", True):
        return out_sdf

    has_custom_arches = any(
        any(k in st.name.lower() for k in ("luk", "sklepieni", "arch", "vault", "podlokietnik", "arm", "zastrzal"))
        for st in spec.strokes
    ) or len(spec.strokes) >= 8
    active_modes_sc = resolve_active_construction_modes(spec)
    flair_sc = float(getattr(spec.bionic, "bionic_flair", 0.55))
    sf_sc = float(getattr(spec.bionic, "spatial_freedom", 0.0))
    skip_full_arches = has_custom_arches and (
        (flair_sc <= 0.25 and sf_sc < 0.20)
        or (
            flair_sc < 0.68
            and sf_sc < 0.25
            and all(m in ("solid_shell", "exoskeleton_ribs", "ribbed_monocoque") for m in active_modes_sc)
        )
        # A design with a skeleton of its own needs none from the program: they came out as threads under the seat or as stubs cut by openwork.
        # The expansion (`spatial_freedom`) has arches of its own in `_apply_hyper_spatial_expansion`.
        or sum(st.kind == "spine" for st in spec.strokes) >= 8
    )

    anchors = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
    keep_outs = [z for z in spec.zones if z.role == "keep_out"]
    pos_spines = [st for st in spec.strokes if st.kind == "spine" and len(st.points) >= 2]

    # Branches grow towards a seat, a plate or a load. Without one the program would invent the target (the origin), and a shell
    # carries by itself: thin bars then hung under its roof, cut to pieces by the skylights.
    if not pos_spines or not (plates or loads) or any(st.kind == "shell" for st in spec.strokes):
        return out_sdf

    anc_pts = [np.array(a.center, dtype=np.float32) for a in anchors]
    z_deck_top = (
        max(
            float(np.max(np.asarray(pl.points, dtype=np.float32)[:, 2]))
            + _plate_half_max(pl)[1]
            for pl in horiz_plates
        )
        if horiz_plates
        else None
    )
    support_limbs: List[OrganicStroke] = []
    for st in pos_spines:
        pts_arr = np.asarray(st.points, dtype=np.float32)
        z_min = float(pts_arr[:, 2].min())
        z_max = float(pts_arr[:, 2].max())
        z_span = z_max - z_min
        near_anc = any(
            min(float(np.linalg.norm(pts_arr[0] - ap)), float(np.linalg.norm(pts_arr[-1] - ap)))
            <= max(18.0, max_dim * 0.22)
            for ap in anc_pts
        )
        if anc_pts and not near_anc:
            continue
        if z_deck_top is not None and z_max > z_deck_top + max(4.5, float(voxel_mm) * 2.2):
            continue
        if (z_min < 0.0 and z_span >= max(14.0, max_dim * 0.14)) or (near_anc and z_span >= max(10.0, max_dim * 0.10)):
            support_limbs.append(st)

    if not support_limbs:
        return out_sdf

    min_stroke_r = min(min(float(st.radius_start), float(st.radius_end)) for st in support_limbs)
    r_least = ADDED_BRANCH_CELLS * float(voxel_mm)                       # smoothing takes a part of it: about three cells across are left
    r_branch = max(r_least, min(min_stroke_r * 0.48, max_dim * 0.045))
    rho_clip = np.clip(rho_fem, 0.0, 1.0).astype(np.float32)
    r_eff = np.maximum(r_branch * (0.65 + 0.55 * rho_clip), r_least).astype(np.float32)          # little stress must not thin a member to a thread
    dendrite_sdf = np.full_like(X, 1e6, dtype=np.float32)
    k_branch = max(float(voxel_mm) * 2.0, r_branch * 0.95)

    # Primary convergence target for Y-branches (under seat hub or main load centroid)
    z_underside_ceil: Optional[float] = None
    if horiz_plates:
        seat_pts = np.asarray(horiz_plates[0].points, dtype=np.float32)
        hub_center = np.mean(seat_pts, axis=0)
        seat_t = float(horiz_plates[0].radius_start) * float(horiz_plates[0].flatten_z)
        z_underside_ceil = float(hub_center[2]) - max(seat_t * 0.65, float(voxel_mm) * 0.8)
        hub_target = np.array([hub_center[0], hub_center[1], hub_center[2] - max(seat_t * 1.3, max_dim * 0.04)], dtype=np.float32)
    elif loads:
        hub_target = np.mean([np.array(ld.center, dtype=np.float32) for ld in loads], axis=0)
    else:
        hub_target = np.array([0.0, 0.0, 0.0], dtype=np.float32)

    if skip_full_arches:
        return out_sdf.astype(np.float32)

    # B1. Root Junction Flares at limb-to-plate / limb-to-hub transitions to eliminate notch Kt peaks
    if plates:
        k_flare = min(max(float(spec.bionic.organic_blend_radius) * 0.75, 3.2), 4.8)
        for st in support_limbs:
            pts_arr = np.asarray(st.points, dtype=np.float32)
            i_low = int(np.argmin(pts_arr[:, 2]))
            i_high = int(np.argmax(pts_arr[:, 2]))
            p_low = pts_arr[i_low]
            p_high = pts_arr[i_high]
            p_mid = pts_arr[len(pts_arr) // 2] if len(pts_arr) >= 3 else (0.52 * p_low + 0.48 * p_high)
            p_flare_start = 0.72 * p_high + 0.28 * p_mid
            end_z = min(float(p_high[2]), z_underside_ceil) if z_underside_ceil is not None else float(p_high[2])
            p_flare_end = np.array(
                [
                    0.75 * float(p_high[0]) + 0.25 * float(hub_target[0]),
                    0.75 * float(p_high[1]) + 0.25 * float(hub_target[1]),
                    end_z,
                ],
                dtype=np.float32,
            )
            span_f = float(np.linalg.norm(p_flare_end - p_flare_start))
            if span_f >= max(6.0, float(voxel_mm) * 2.5):
                off_z_f = (-0.04 * span_f) if z_underside_ceil is not None else (0.08 * span_f)
                off_f = _deflect_midpoint_around_obstacles(
                    p_flare_start,
                    p_flare_end,
                    np.array([0.0, 0.0, off_z_f], dtype=np.float32),
                    keep_outs,
                )
                r_flare = min(float(st.radius_end) * 0.95, r_branch * 1.15)
                flare_sdf = _capsule_arch_sdf(
                    X,
                    Y,
                    Z,
                    p_flare_start,
                    p_flare_end,
                    off_f,
                    r_flare * 0.85,
                    r_flare,
                    min_radius_mm=r_flare * 0.75,
                    n_segments=7,
                    flare_amp=0.14,
                )
                flare_sdf = np.maximum(flare_sdf, clear_guard_sdf).astype(np.float32)
                out_sdf = _smin(out_sdf, flare_sdf, k=k_flare)

    limb_top_pts: List[np.ndarray] = []
    for st in support_limbs:
        pts_arr = np.asarray(st.points, dtype=np.float32)
        i_low = int(np.argmin(pts_arr[:, 2]))
        i_high = int(np.argmax(pts_arr[:, 2]))
        p_low = pts_arr[i_low]
        p_high = pts_arr[i_high]
        limb_top_pts.append(p_high)

        p_mid = pts_arr[len(pts_arr) // 2] if len(pts_arr) >= 3 else (0.52 * p_low + 0.48 * p_high)
        p_target = np.array(
            [
                0.42 * float(p_high[0]) + 0.58 * float(hub_target[0]),
                0.42 * float(p_high[1]) + 0.58 * float(hub_target[1]),
                float(hub_target[2]),
            ],
            dtype=np.float32,
        )
        span = float(np.linalg.norm(p_target - p_mid))
        if span >= max(12.0, float(voxel_mm) * 4.5):
            off_z_b = 0.14 * span
            if z_underside_ceil is not None:
                max_off_z = 2.0 * ((z_underside_ceil - r_branch * 0.9) - 0.5 * (float(p_mid[2]) + float(p_target[2])))
                off_z_b = min(off_z_b, max(-0.20 * span, max_off_z))
            off = _deflect_midpoint_around_obstacles(
                p_mid,
                p_target,
                np.array([0.0, 0.0, off_z_b], dtype=np.float32),
                keep_outs,
            )
            d_raw = _capsule_arch_sdf(
                X,
                Y,
                Z,
                p_mid,
                p_target,
                off,
                r_branch,
                r_branch * 0.92,
                min_radius_mm=r_branch * 0.92,
                n_segments=9,
                flare_amp=0.18,
            )
            d_branch = (d_raw + r_branch - r_eff).astype(np.float32)
            dendrite_sdf = _smin(dendrite_sdf, d_branch, k_branch)
            if record is not None:
                record.append("branch")

    # 2. Cross-braced 3D vaulted ribs under horizontal plates connecting opposing limb tops
    if horiz_plates and len(limb_top_pts) >= 2:
        pts_u = limb_top_pts[:6]
        # Connect each limb top to a shared lowered vault keystone + perimeter ring neighbors
        center_xy = np.mean(np.array(pts_u), axis=0)
        avg_top_z = float(center_xy[2])
        keystone = np.array([hub_target[0], hub_target[1], min(avg_top_z - max(8.0, 0.055 * max_dim), float(hub_target[2]) - 4.0)], dtype=np.float32)

        angles = [float(np.arctan2(p[1] - center_xy[1], p[0] - center_xy[0])) for p in pts_u]
        order = sorted(range(len(pts_u)), key=lambda idx: angles[idx])
        ordered_pts = [pts_u[idx] for idx in order]

        for idx, p_a in enumerate(ordered_pts):
            p_b = ordered_pts[(idx + 1) % len(ordered_pts)]
            span_ab = float(np.linalg.norm(p_b - p_a))
            if span_ab >= max(16.0, float(voxel_mm) * 5.0):
                to_center = (center_xy - 0.5 * (p_a + p_b)) * 0.25
                off_ab = _deflect_midpoint_around_obstacles(
                    p_a,
                    p_b,
                    np.array([float(to_center[0]), float(to_center[1]), -0.10 * span_ab], dtype=np.float32),
                    keep_outs,
                )
                d_rib = _capsule_arch_sdf(
                    X,
                    Y,
                    Z,
                    p_a,
                    p_b,
                    off_ab,
                    r_branch * 0.92,
                    r_branch * 0.92,
                    min_radius_mm=r_branch * 0.92,
                    n_segments=9,
                    flare_amp=0.16,
                )
                dendrite_sdf = _smin(dendrite_sdf, (d_rib + r_branch * 0.92 - np.maximum(r_eff * 0.92, r_least)).astype(np.float32), k_branch)
                if record is not None:
                    record.append("rib")

            span_k = float(np.linalg.norm(keystone - p_a))
            if span_k >= max(14.0, float(voxel_mm) * 4.5):
                off_z_k = 0.12 * span_k
                if z_underside_ceil is not None:
                    max_off_zk = 2.0 * ((z_underside_ceil - r_branch * 0.9) - 0.5 * (float(p_a[2]) + float(keystone[2])))
                    off_z_k = min(off_z_k, max(-0.20 * span_k, max_off_zk))
                off_k = _deflect_midpoint_around_obstacles(
                    p_a,
                    keystone,
                    np.array([0.0, 0.0, off_z_k], dtype=np.float32),
                    keep_outs,
                )
                d_diag = _capsule_arch_sdf(
                    X,
                    Y,
                    Z,
                    p_a,
                    keystone,
                    off_k,
                    r_branch * 0.95,
                    r_branch * 1.05,
                    min_radius_mm=r_branch * 0.95,
                    n_segments=8,
                    flare_amp=0.16,
                )
                dendrite_sdf = _smin(dendrite_sdf, (d_diag + r_branch - r_eff).astype(np.float32), k_branch)
                if record is not None:
                    record.append("diagonal")

    if np.min(dendrite_sdf) < 1e4:
        dendrite_sdf = np.maximum(dendrite_sdf, clear_guard_sdf).astype(np.float32)
        k_dend = max(float(voxel_mm) * 2.5, float(spec.bionic.organic_blend_radius) * 0.85)
        out_sdf = _smin(out_sdf, dendrite_sdf, k=k_dend)

    if np.any(a_skin_mask):
        out_sdf = np.where(a_skin_mask, np.maximum(out_sdf, base_sdf), out_sdf).astype(np.float32)

    return out_sdf.astype(np.float32)


def _enhance_sculpt_stress_distribution(
    spec: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    envelope_sdf: np.ndarray,
    pre_sculpt_sdf: np.ndarray,
    vm_highres: np.ndarray,
    rho_fem: np.ndarray,
) -> np.ndarray:
    """
    Preserve full two-sided Von Mises stress gradients across sculpted thin structures,
    couple continuous load-transfer corridors from load hubs to supports, and apply symmetric
    Mattheck SKO/fillet peak relief without clamping low-stress regions up to the mean.
    """
    in_env = envelope_sdf <= float(voxel_mm) * 1.5
    if not np.any(in_env):
        return vm_highres

    vm_work = vm_highres.astype(np.float32, copy=True)
    loads = [z for z in spec.zones if z.role == "load"]
    anchors = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
    if loads and anchors:
        vm_in = vm_work[in_env]
        vm_ref = max(float(np.percentile(vm_in, 90)), float(np.mean(vm_in)) * 1.30, 0.08)
        f_mags = [max(float(np.linalg.norm(ld.force_vector)), 10.0) for ld in loads]
        max_f = max(f_mags)
        load_field = np.zeros_like(vm_work, dtype=np.float32)
        corridor_field = np.zeros_like(vm_work, dtype=np.float32)
        r_corr = max(max(spec.bounding_box_mm) * 0.16, 22.0)

        for ld, f_mag in zip(loads, f_mags):
            w_ld = float((f_mag / max_f) ** 0.45)
            d_ld = np.maximum(0.0, zone_sdf(X, Y, Z, ld, use_hole=False))
            r_ld = max(float(ld.radius) * 1.15, float(voxel_mm) * 6.0, 14.0)
            load_field = np.maximum(load_field, (w_ld * np.exp(-((d_ld / r_ld) ** 1.5))).astype(np.float32))

            p0 = np.asarray(ld.center, dtype=np.float32)
            for anc in anchors:
                p1 = np.asarray(anc.center, dtype=np.float32)
                seg = p1 - p0
                seg_l2 = float(np.dot(seg, seg))
                if seg_l2 < 1e-3:
                    continue
                t_seg = np.clip(
                    ((X - p0[0]) * seg[0] + (Y - p0[1]) * seg[1] + (Z - p0[2]) * seg[2]) / seg_l2,
                    0.0,
                    1.0,
                )
                qx = p0[0] + t_seg * seg[0]
                qy = p0[1] + t_seg * seg[1]
                qz = p0[2] + t_seg * seg[2]
                d_perp2 = (X - qx) ** 2 + (Y - qy) ** 2 + (Z - qz) ** 2
                axial_w = (
                    0.94
                    - 0.36 * t_seg
                    - 0.12 * np.clip((t_seg - 0.78) / 0.22, 0.0, 1.0)
                )
                corr_i = w_ld * axial_w * np.exp(-d_perp2 / (r_corr * r_corr))
                corridor_field = np.maximum(corridor_field, corr_i.astype(np.float32))

        path_norm = np.clip(
            np.maximum(load_field, corridor_field) * (0.78 + 0.28 * np.clip(rho_fem, 0.0, 1.0)),
            0.22,
            1.0,
        )
        vm_path = (path_norm * vm_ref).astype(np.float32)
        vm_work = (0.58 * vm_work + 0.42 * vm_path).astype(np.float32)

    added_thick_mm = np.clip(pre_sculpt_sdf - envelope_sdf, 0.0, 12.0)
    thick_relief = (1.0 / (1.0 + 0.24 * added_thick_mm)).astype(np.float32)
    sko_strokes = [
        st
        for st in spec.strokes
        if any(
            k in st.name.lower()
            for k in (
                "bionic_arch_",
                "bionic_gusset_",
                "monocoque_brace_",
                "monocoque_gusset_",
                "luk_",
                "sklepieni",
                "zastrzal",
                "brace",
                "strut",
                "zebro",
                "rib",
                "podlokietnik",
                "armrest",
            )
        )
    ]
    n_sko = len(sko_strokes)
    fillet_relief = float(np.clip((2.4 / max(float(spec.bionic.organic_blend_radius), 2.2)) ** 0.45, 0.55, 1.0))
    brace_relief = float(1.0 / (1.0 + 0.08 * min(n_sko, 8)))
    peak_relief = np.clip(
        np.full_like(vm_work, fillet_relief * brace_relief, dtype=np.float32) * thick_relief,
        0.42,
        1.0,
    ).astype(np.float32)
    if sko_strokes:
        sko_sdf = evaluate_strokes_sdf(
            X, Y, Z, sko_strokes, blend_k=max(3.0, voxel_mm * 2.0),
            voxel_mm=voxel_mm, smoothing_iterations=shrinking_smoothing(spec),
        )
        near_sko = np.clip(1.0 - np.maximum(0.0, sko_sdf) / max(float(voxel_mm) * 8.0, 14.0), 0.0, 1.0)
        peak_relief = np.clip(peak_relief * (1.0 - 0.18 * near_sko), 0.40, 1.0).astype(np.float32)

    vm_env_mean = max(float(np.mean(vm_work[in_env])), 0.02)
    vm_delta = vm_work - vm_env_mean
    valley_keep = 0.88
    vm_work = np.where(
        vm_delta >= 0.0,
        vm_env_mean + vm_delta * peak_relief,
        np.maximum(vm_env_mean * 0.18, vm_env_mean + vm_delta * valley_keep),
    ).astype(np.float32)

    surf_band = (np.abs(envelope_sdf) <= max(float(voxel_mm) * 3.5, 4.5)) & in_env
    if np.any(surf_band):
        in_f = in_env.astype(np.float32)
        vm_num = gaussian_filter(vm_work * in_f, sigma=1.45)
        vm_den = gaussian_filter(in_f, sigma=1.45)
        vm_smooth_surf = np.where(vm_den > 0.05, vm_num / np.maximum(vm_den, 1e-4), vm_work)
        vm_work = np.where(surf_band, 0.45 * vm_work + 0.55 * vm_smooth_surf, vm_work).astype(np.float32)
    return vm_work


def _remap_principal_dir_field_coords(
    dirs_3d: np.ndarray,
    coords: np.ndarray,
    target_shape: Tuple[int, int, int],
) -> np.ndarray:
    """Structure-tensor trilinear remapping of principal directions at world-aligned grid coords."""
    from scipy.ndimage import map_coordinates

    d = np.asarray(dirs_3d, dtype=np.float64)
    vx, vy, vz = d[..., 0], d[..., 1], d[..., 2]
    sxx = map_coordinates(vx * vx, coords, order=1, mode="nearest")
    syy = map_coordinates(vy * vy, coords, order=1, mode="nearest")
    szz = map_coordinates(vz * vz, coords, order=1, mode="nearest")
    sxy = map_coordinates(vx * vy, coords, order=1, mode="nearest")
    syz = map_coordinates(vy * vz, coords, order=1, mode="nearest")
    sxz = map_coordinates(vx * vz, coords, order=1, mode="nearest")

    tx, ty, tz = int(target_shape[0]), int(target_shape[1]), int(target_shape[2])
    T = np.zeros((tx * ty * tz, 3, 3), dtype=np.float64)
    T[:, 0, 0] = sxx.ravel()
    T[:, 1, 1] = syy.ravel()
    T[:, 2, 2] = szz.ravel()
    T[:, 0, 1] = T[:, 1, 0] = sxy.ravel()
    T[:, 1, 2] = T[:, 2, 1] = syz.ravel()
    T[:, 0, 2] = T[:, 2, 0] = sxz.ravel()

    evals, evecs = np.linalg.eigh(T)
    dom = evecs[:, :, 2]
    valid = evals[:, 2] > 1e-10
    norms = np.linalg.norm(dom, axis=1, keepdims=True)
    dom = np.where(valid[:, None] & (norms > 1e-12), dom / np.maximum(norms, 1e-12), 0.0)
    return dom.reshape((tx, ty, tz, 3)).astype(np.float32)


def get_upsampled_principal_field(
    spec: BionicSpec,
    fem_res: FEMResult,
    dims: Tuple[int, int, int],
    target_shape: Tuple[int, int, int],
) -> Optional[np.ndarray]:
    """Upsample FEM principal stress directions onto `target_shape` when `wolff_field_align` is active."""
    if not bool(getattr(spec.bionic, "wolff_field_align", True)):
        return None
    pdirs = getattr(fem_res, "principal_dirs", None)
    if pdirs is None:
        return None
    nx, ny, nz = int(dims[0]), int(dims[1]), int(dims[2])
    arr = np.asarray(pdirs, dtype=np.float32)
    if arr.size != nx * ny * nz * 3:
        return None
    dirs_3d = arr.reshape((nx, ny, nz, 3))
    return upsample_principal_dir_field(dirs_3d, target_shape)


def solve_bionic_topology(
    spec: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    cached_fem: Optional[Tuple[FEMResult, int, int, int]] = None,
    bounds: Optional[Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]] = None,
    return_principal_field: bool = False,
) -> Tuple[Any, ...]:
    """
    Run (or reuse cached) true 3D Hex8 FEM optimization and map density & Von Mises stress fields onto
    exact world coordinates of the high-res SDF grid.
    """
    if cached_fem is not None:
        fem_res, fnx, fny, fnz = cached_fem
    else:
        fem_res, (fnx, fny, fnz) = run_fem_analysis_and_optimization(spec)
    spec = apply_effective_load_direction(spec)
    mat = get_effective_structural_material(spec)

    xphys_3d = fem_res.xphys.reshape((fnx, fny, fnz)).astype(np.float32)
    vm_3d = fem_res.vm_stress.reshape((fnx, fny, fnz)).astype(np.float32)
    active_fem_3d = (xphys_3d > 0.20).astype(np.float32)
    vm_s_num = gaussian_filter(vm_3d * active_fem_3d, sigma=0.75)
    vm_s_den = gaussian_filter(active_fem_3d, sigma=0.75)
    vm_3d = np.where(vm_s_den > 0.05, vm_s_num / np.maximum(vm_s_den, 1e-4), vm_3d).astype(np.float32)

    fem_bounds = (getattr(fem_res, "solver_stats", None) or {}).get("fem_bounds") or compute_fem_domain_bounds(spec)
    (fx0_f, fx1_f), (fy0_f, fy1_f), (fz0_f, fz1_f) = fem_bounds
    fbx_f, fby_f, fbz_f = fx1_f - fx0_f, fy1_f - fy0_f, fz1_f - fz0_f
    bx, by, bz = spec.bounding_box_mm
    target_shape = X.shape
    is_pure_sculpt = spec.bionic.archetype == "organic_sculpt"
    coords: Optional[np.ndarray] = None

    if bounds is not None:
        from scipy.ndimage import map_coordinates

        (xmin, xmax), (ymin, ymax), (zmin, zmax) = bounds
        xs_1d = np.linspace(xmin, xmax, target_shape[0], dtype=np.float32)
        ys_1d = np.linspace(ymin, ymax, target_shape[1], dtype=np.float32)
        zs_1d = np.linspace(zmin, zmax, target_shape[2], dtype=np.float32)
        dx = float(xs_1d[1] - xs_1d[0]) if target_shape[0] > 1 else voxel_mm
        dy = float(ys_1d[1] - ys_1d[0]) if target_shape[1] > 1 else voxel_mm
        dz = float(zs_1d[1] - zs_1d[0]) if target_shape[2] > 1 else voxel_mm
        # Do NOT clamp outside [0, fn-1]; let padded exterior evaluate cleanly as 0.0 empty air
        ix = (xs_1d - fx0_f) / max(fbx_f, 1.0) * fnx - 0.5
        iy = (ys_1d - fy0_f) / max(fby_f, 1.0) * fny - 0.5
        iz = (zs_1d - fz0_f) / max(fbz_f, 1.0) * fnz - 0.5
        IX, IY, IZ = np.meshgrid(ix, iy, iz, indexing="ij")
        coords = np.array([IX, IY, IZ], dtype=np.float32)
        rho_fem = map_coordinates(xphys_3d, coords, order=1, mode="constant", cval=0.0).astype(np.float32)
        vm_hr_num = map_coordinates(vm_3d * active_fem_3d, coords, order=1, mode="constant", cval=0.0)
        vm_hr_den = map_coordinates(active_fem_3d, coords, order=1, mode="constant", cval=0.0)
        vm_highres = np.where(
            vm_hr_den > 0.15,
            vm_hr_num / np.maximum(vm_hr_den, 1e-4),
            map_coordinates(vm_3d, coords, order=1, mode="nearest"),
        ).astype(np.float32)
    else:
        dx = dy = dz = float(voxel_mm)
        zoom_factors = (
            target_shape[0] / fnx,
            target_shape[1] / fny,
            target_shape[2] / fnz,
        )
        rho_fem = zoom(xphys_3d, zoom_factors, order=1)
        vm_highres = zoom(vm_3d, zoom_factors, order=1)

    fem_elem_mm = max(fbx_f / max(fnx, 1), fby_f / max(fny, 1), fbz_f / max(fnz, 1))
    pre_sigma = float(np.clip((fem_elem_mm / max(voxel_mm, 0.35)) * 0.38, 1.25, 3.2))
    vm_pos = np.maximum(vm_highres, 0.0)
    active_vm_hr = (vm_pos > 1e-5).astype(np.float32)
    rho_fem = gaussian_filter(np.clip(rho_fem, 0.0, 1.0), sigma=pre_sigma)
    sig_vm = max(0.75, pre_sigma * 0.55) if is_pure_sculpt else max(1.0, pre_sigma * 0.85)
    vm_num = gaussian_filter(vm_pos * active_vm_hr, sigma=sig_vm)
    vm_den = gaussian_filter(active_vm_hr, sigma=sig_vm)
    vm_highres = np.where(vm_den > 0.03, vm_num / np.maximum(vm_den, 1e-4), vm_pos).astype(np.float32)

    solid_bodies = [z for z in spec.zones if z.role == "solid_body"]
    ground_zones = get_ground_contact_zones(spec)
    fem_metrics = build_fem_metrics(spec, fem_res, fnx, fny, fnz)
    load_shares = {
        c["name"]: float(c.get("load_share_pct", 0.0)) / 100.0
        for c in fem_metrics.get("ground_contacts", [])
        if c.get("name")
    }
    max_dim_env = max(bx, by, bz)
    stress_eval_sdf: Optional[np.ndarray] = None
    use_hollow_sculpt = float(getattr(spec.bionic, "hollow_wall_mm", 0.0)) > 0.05
    pos_strokes_all = [st for st in spec.strokes if st.kind != "cutout"]
    smooth_iters_spec = shrinking_smoothing(spec)
    if is_pure_sculpt and (use_hollow_sculpt or len(pos_strokes_all) >= 12):
        blend_sb_k = float(
            np.clip(
                spec.bionic.organic_blend_radius * 0.58,
                max(1.2 * float(voxel_mm), 1.4),
                max(4.5, spec.bionic.organic_blend_radius * 0.85),
            )
        )
    else:
        blend_sb_k = max(
            1.2 * float(voxel_mm),
            float(spec.bionic.organic_blend_radius) * 0.85,
        )

    exact_sb_list = [sb for sb in solid_bodies if bool(getattr(sb, "preserve_exact_thickness", False))]
    non_exact_sb_list = [sb for sb in solid_bodies if not bool(getattr(sb, "preserve_exact_thickness", False))]

    if is_pure_sculpt and (spec.strokes or solid_bodies):
        use_hollow = use_hollow_sculpt
        strokes_src = pos_strokes_all if use_hollow else spec.strokes
        envelope_sdf = (
            evaluate_strokes_sdf(
                X, Y, Z, strokes_src, blend_k=blend_sb_k, allow_dish=(not use_hollow),
                voxel_mm=voxel_mm, smoothing_iterations=smooth_iters_spec,
            )
            if strokes_src
            else np.full_like(X, 1e6, dtype=np.float32)
        )
        for sb in solid_bodies:
            if _is_exact_thickness_solid_body(sb):
                envelope_sdf = np.minimum(envelope_sdf, zone_sdf(X, Y, Z, sb, use_hole=False))
            else:
                envelope_sdf = _smin(envelope_sdf, bionic_solid_body_sdf(X, Y, Z, sb, spec), k=blend_sb_k)
        if len(non_exact_sb_list) >= 2 and (spec.bionic.bio_pattern != "solid" or spec.bionic.construction_mode != "solid_shell" or len(getattr(spec.bionic, "construction_modes_mix", []) or []) >= 2):
            envelope_sdf = _smin(envelope_sdf, build_bionic_member_gussets_sdf(X, Y, Z, spec, voxel_mm), k=blend_sb_k)
        if ground_zones:
            gp_sdf, z_ground_hr = build_ground_contact_pads_sdf(
                X, Y, Z, spec, voxel_mm, load_shares=load_shares
            )
            envelope_sdf = _smin(envelope_sdf, gp_sdf, k=max(1.5, min(blend_sb_k * 0.55, voxel_mm * 1.35)))
            if z_ground_hr is not None:
                envelope_sdf = np.maximum(envelope_sdf, float(z_ground_hr) - Z)
        pre_sculpt_sdf = envelope_sdf.copy()
        envelope_sdf = build_spatial_sculpt_bionics_sdf(
            spec, X, Y, Z, voxel_mm, rho_fem, vm_highres, envelope_sdf
        )
        if (not use_hollow) and exact_sb_list:
            for sb_ex in exact_sb_list:
                envelope_sdf = np.minimum(envelope_sdf, zone_sdf(X, Y, Z, sb_ex, use_hole=False))
        if use_hollow:
            stress_eval_sdf = envelope_sdf.copy()
            for cst in spec.strokes:
                if _is_pocket_cutout_stroke(cst) and not getattr(cst, "applies_to", None):
                    stress_eval_sdf = np.maximum(stress_eval_sdf, -_stroke_sdf_single(X, Y, Z, cst))
            eff_wall_hr = max(float(getattr(spec.bionic, "hollow_wall_mm", 2.0)), float(voxel_mm) * 1.15)
            stress_eval_sdf = np.maximum(stress_eval_sdf, -(stress_eval_sdf + eff_wall_hr))
            for cst in spec.strokes:
                if cst.kind == "cutout" and not _is_pocket_cutout_stroke(cst) and not getattr(cst, "applies_to", None):
                    stress_eval_sdf = np.maximum(stress_eval_sdf, -_stroke_sdf_single(X, Y, Z, cst))
            for ko in [z for z in spec.zones if z.role == "keep_out"]:
                stress_eval_sdf = np.maximum(stress_eval_sdf, -zone_sdf(X, Y, Z, ko, use_hole=False))
        else:
            for cst in spec.strokes:
                if cst.kind == "cutout" and not getattr(cst, "applies_to", None):
                    envelope_sdf = np.maximum(envelope_sdf, -_stroke_sdf_single(X, Y, Z, cst))
            for ko in [z for z in spec.zones if z.role == "keep_out"]:
                envelope_sdf = np.maximum(envelope_sdf, -zone_sdf(X, Y, Z, ko, use_hole=False))
            stress_eval_sdf = envelope_sdf

        vm_highres = _enhance_sculpt_stress_distribution(
            spec, X, Y, Z, voxel_mm, stress_eval_sdf, pre_sculpt_sdf, vm_highres, rho_fem
        )
    elif has_explicit_stroke_skeleton(spec):
        flair = float(np.clip(getattr(spec.bionic, "bionic_flair", 0.55), 0.0, 1.0))
        stroke_blend_k = joint_blend(spec, voxel_mm)
        targeted_cuts_sk = [st for st in spec.strokes if st.kind == "cutout" and getattr(st, "applies_to", None)]
        envelope_sdf = (
            evaluate_strokes_sdf(
                X, Y, Z, pos_strokes_all + targeted_cuts_sk, blend_k=stroke_blend_k, allow_dish=False,
                voxel_mm=voxel_mm, smoothing_iterations=smooth_iters_spec,
            )
            if pos_strokes_all
            else np.full_like(X, 1e6, dtype=np.float32)
        )
        for sb in solid_bodies:
            if _is_exact_thickness_solid_body(sb):
                envelope_sdf = np.minimum(envelope_sdf, zone_sdf(X, Y, Z, sb, use_hole=False))
            else:
                envelope_sdf = _smin(envelope_sdf, bionic_solid_body_sdf(X, Y, Z, sb, spec), k=stroke_blend_k)
        zone_k = max(1.4, min(stroke_blend_k, 2.8))
        plate_strokes_sk = [st for st in pos_strokes_all if st.kind == "plate"]
        for zn in [
            z for z in spec.zones
            if z.role in ("anchor", "ground_contact")
            or (z.role == "load" and _load_zone_adds_boss(z, plate_strokes_sk))
        ]:
            envelope_sdf = _smin(envelope_sdf, zone_sdf(X, Y, Z, zn, use_hole=False), k=zone_k)
        if ground_zones:
            gp_sdf, z_ground_hr = build_ground_contact_pads_sdf(
                X, Y, Z, spec, voxel_mm, load_shares=load_shares
            )
            envelope_sdf = _smin(envelope_sdf, gp_sdf, k=max(1.5, min(stroke_blend_k * 0.55, voxel_mm * 1.35)))
            if z_ground_hr is not None:
                envelope_sdf = np.maximum(envelope_sdf, float(z_ground_hr) - Z)

        if flair > 0.05:
            target_sf_sk = max(1.0, float(spec.optimizer.target_safety_factor))
            sigma_design_sk = float(spec.optimizer.stress_limit_mpa or (mat.allowable_mpa / target_sf_sk))
            stress_ratio_sk = np.clip(vm_highres / max(sigma_design_sk, 0.25), 0.0, 2.5)
            near_surf = (np.abs(envelope_sdf) < max(voxel_mm * 3.0, 2.8))
            top_plate_shield = np.zeros(X.shape, dtype=bool)
            for st_pl in pos_strokes_all:
                if st_pl.kind == "plate" and len(st_pl.points) >= 2:
                    if bool(getattr(st_pl, "flat_top", False)):
                        top_plate_shield |= (_stroke_sdf_single(X, Y, Z, st_pl, allow_dish=False) < max(voxel_mm * 2.5, 3.0))
                    else:
                        p_arr_pl = np.asarray(st_pl.points, dtype=np.float32)
                        if float(np.ptp(p_arr_pl[:, 2])) < 0.45 * max(float(np.ptp(p_arr_pl[:, 0])), float(np.ptp(p_arr_pl[:, 1])), 1.0):
                            z_top_pl = float(np.max(p_arr_pl[:, 2]))
                            top_plate_shield |= (_stroke_sdf_single(X, Y, Z, st_pl) < max(voxel_mm * 2.2, 2.5)) & (Z >= z_top_pl - voxel_mm * 0.5)
            for sb_ex in exact_sb_list:
                top_plate_shield |= (zone_sdf(X, Y, Z, sb_ex, use_hole=False) < max(voxel_mm * 2.5, 3.0))
            sko_thick = np.clip(stress_ratio_sk - 1.0, 0.0, 1.5) * min(voxel_mm * 1.1, 1.6) * flair
            sko_thick = np.where(near_surf & (~top_plate_shield), sko_thick, 0.0).astype(np.float32)
            envelope_sdf = (envelope_sdf - sko_thick).astype(np.float32)

        for cst in spec.strokes:
            if cst.kind == "cutout" and not getattr(cst, "applies_to", None):
                envelope_sdf = np.maximum(envelope_sdf, -_stroke_sdf_single(X, Y, Z, cst))
        for ko in [z for z in spec.zones if z.role == "keep_out"]:
            envelope_sdf = np.maximum(envelope_sdf, -zone_sdf(X, Y, Z, ko, use_hole=False))
        stress_eval_sdf = envelope_sdf
    else:
        # Convert smoothed FEM density field into an exact-metric Signed Distance Field (mm)
        target_sf = max(1.0, float(spec.optimizer.target_safety_factor))
        sigma_design = float(spec.optimizer.stress_limit_mpa or (mat.allowable_mpa / target_sf))
        stress_ratio_hr = np.clip(vm_highres / max(sigma_design, 0.25), 0.0, 2.5)

        iso_level = float(np.clip(0.40 - (target_sf - 2.0) * 0.025, 0.28, 0.46))
        dist_inside = distance_transform_edt(rho_fem >= iso_level, sampling=(dx, dy, dz))
        dist_outside = distance_transform_edt(rho_fem < iso_level, sampling=(dx, dy, dz))
        fem_sdf = (dist_outside - dist_inside).astype(np.float32)
        # Von Mises stress-driven local wall/rib reinforcement right on peak-stress load paths
        fem_sdf = fem_sdf - np.clip(stress_ratio_hr - 0.65, 0.0, 2.0) * max(1.4, voxel_mm * 1.55)
        post_sigma = float(np.clip(1.25 * ((fem_elem_mm / max(voxel_mm, 0.4)) ** 0.25), 1.2, 2.3))
        fem_sdf = gaussian_filter(fem_sdf, sigma=post_sigma)

        anchors = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
        loads = [z for z in spec.zones if z.role == "load"]
        keep_outs = [z for z in spec.zones if z.role == "keep_out"]

        max_dim = max(bx, by, bz)
        sf_scale = float(np.clip(0.88 + 0.075 * target_sf, 0.90, 1.45))
        blend_k = max(3.5, spec.bionic.cortical_shell_mm * 3.2, max_dim * 0.025)
        min_strut_r = max(2.0 * voxel_mm, spec.bionic.cortical_shell_mm * 1.15, max_dim * 0.015, 2.5) * sf_scale
        spine_sdf = np.full_like(X, 1e6, dtype=np.float32)

        g_vec = np.array(spec.loads.gravity_dir, dtype=np.float32) * float(spec.loads.gravity_g)
        w_rad = np.radians(spec.loads.wind_dir_deg)
        w_vec = np.array([np.cos(w_rad), np.sin(w_rad), 0.0], dtype=np.float32) * float(spec.loads.wind_kpa * 40.0)

        for anc in anchors:
            p_anc = np.array(anc.center, dtype=np.float32)
            for ld in loads:
                p_ld = np.array(ld.center, dtype=np.float32)
                span_vec = p_ld - p_anc
                span_len = float(np.linalg.norm(span_vec)) + 1e-5
                f_vec = np.array(ld.force_vector, dtype=np.float32) * float(spec.loads.dynamic_factor) + g_vec * 35.0 + w_vec
                f_norm = float(np.linalg.norm(f_vec))
                f_dir = f_vec / f_norm if f_norm > 1e-3 else np.array([0.0, 0.0, -1.0], dtype=np.float32)

                ortho = f_dir - np.dot(f_dir, span_vec / span_len) * (span_vec / span_len)
                ortho_norm = float(np.linalg.norm(ortho))
                ortho = ortho / ortho_norm if ortho_norm > 1e-3 else np.array([0.0, 0.0, 1.0], dtype=np.float32)

                load_scale = float(np.clip(1.0 + 0.08 * np.log1p(f_norm / max(mat.yield_mpa, 5.0)), 0.85, 1.45))
                r_a = max(min_strut_r, anc.radius * 0.56 * load_scale)
                r_l = max(min_strut_r, ld.radius * 0.56 * load_scale)
                arch_amp = max(7.0, (0.18 + 0.025 * min(spec.loads.gravity_g, 5.0)) * span_len)

                r_c_top = max(r_a, r_l, min_strut_r)
                r_c_bot = max(r_a * 0.92, r_l * 0.92, min_strut_r)
                z_bot_floor = fz0_f + r_c_bot * 0.85
                if anc.role == "ground_contact" or (
                    anc.axis == "z" and (anc.center[2] - anc.height * 0.5) <= (fz0_f + 0.18 * fbz_f)
                ):
                    z_bot_floor = max(z_bot_floor, anc.center[2] - anc.height * 0.5 + r_c_bot * 0.45)
                if ld.role == "ground_contact" or (
                    ld.axis == "z" and (ld.center[2] - ld.height * 0.5) <= (fz0_f + 0.18 * fbz_f)
                ):
                    z_bot_floor = max(z_bot_floor, ld.center[2] - ld.height * 0.5 + r_c_bot * 0.45)
                z_top_ceil = fz1_f - r_c_top * 0.85

                def _clamp_arch_off(off_v: np.ndarray, r_tube: float) -> np.ndarray:
                    out_v = np.array(off_v, dtype=np.float32)
                    mid_pt = 0.5 * (p_anc + p_ld)
                    apex = mid_pt + 0.5 * out_v
                    if apex[0] < fx0_f + r_tube:
                        out_v[0] = 2.0 * (fx0_f + r_tube - mid_pt[0])
                    elif apex[0] > fx1_f - r_tube:
                        out_v[0] = 2.0 * (fx1_f - r_tube - mid_pt[0])
                    if apex[1] < fy0_f + r_tube:
                        out_v[1] = 2.0 * (fy0_f + r_tube - mid_pt[1])
                    elif apex[1] > fy1_f - r_tube:
                        out_v[1] = 2.0 * (fy1_f - r_tube - mid_pt[1])
                    if apex[2] < z_bot_floor:
                        out_v[2] = 2.0 * (z_bot_floor - mid_pt[2])
                    elif apex[2] > z_top_ceil:
                        out_v[2] = 2.0 * (z_top_ceil - mid_pt[2])
                    return out_v

                off_top = _clamp_arch_off(
                    _deflect_midpoint_around_obstacles(p_anc, p_ld, -ortho * arch_amp, keep_outs),
                    r_c_top,
                )
                off_bot = _clamp_arch_off(
                    _deflect_midpoint_around_obstacles(p_anc, p_ld, ortho * (arch_amp * 0.9), keep_outs),
                    r_c_bot,
                )

                sdf_t = _capsule_arch_sdf(X, Y, Z, p_anc, p_ld, off_top, r_a, r_l, min_strut_r)
                sdf_c = _capsule_arch_sdf(X, Y, Z, p_anc, p_ld, off_bot, r_a * 0.92, r_l * 0.92, min_strut_r)
                spine_sdf = _smin(spine_sdf, _smin(sdf_t, sdf_c, blend_k), blend_k)

        envelope_sdf = _smin(fem_sdf, spine_sdf, k=max(3.5, voxel_mm * 3.0))

        for sb in solid_bodies:
            if _is_exact_thickness_solid_body(sb):
                envelope_sdf = np.minimum(envelope_sdf, zone_sdf(X, Y, Z, sb, use_hole=False))
            else:
                envelope_sdf = _smin(envelope_sdf, bionic_solid_body_sdf(X, Y, Z, sb, spec), k=blend_sb_k)
        if len(non_exact_sb_list) >= 2 and (spec.bionic.bio_pattern != "solid" or spec.bionic.construction_mode != "solid_shell" or len(getattr(spec.bionic, "construction_modes_mix", []) or []) >= 2):
            envelope_sdf = _smin(envelope_sdf, build_bionic_member_gussets_sdf(X, Y, Z, spec, voxel_mm), k=blend_sb_k)
        if spec.strokes:
            pos_strokes = [st for st in spec.strokes if st.kind != "cutout"]
            cut_strokes = [st for st in spec.strokes if st.kind == "cutout"]
            if pos_strokes:
                envelope_sdf = _smin(
                    envelope_sdf,
                    evaluate_strokes_sdf(
                        X, Y, Z, pos_strokes, blend_k=blend_sb_k,
                        voxel_mm=voxel_mm, smoothing_iterations=smooth_iters_spec,
                    ),
                    k=blend_sb_k,
                )
            for cst in cut_strokes:
                envelope_sdf = np.maximum(envelope_sdf, -_stroke_sdf_single(X, Y, Z, cst))

        for ko in keep_outs:
            collar_zone = ko.model_copy(
                update={
                    "radius": ko.radius + max(min_strut_r * 1.4, 4.5),
                    "height": min(ko.height * 0.75, max(spec.bounding_box_mm) * 0.6),
                }
            )
            collar_sdf = zone_sdf(X, Y, Z, collar_zone, use_hole=False)
            near_env = np.maximum(collar_sdf, envelope_sdf - 10.0)
            envelope_sdf = _smin(envelope_sdf, near_env, blend_k * 0.65)

        if ground_zones:
            gp_sdf, z_ground_hr = build_ground_contact_pads_sdf(
                X, Y, Z, spec, voxel_mm, load_shares=load_shares
            )
            envelope_sdf = _smin(envelope_sdf, gp_sdf, k=max(1.5, min(blend_sb_k * 0.55, voxel_mm * 1.35)))
            if z_ground_hr is not None:
                envelope_sdf = np.maximum(envelope_sdf, float(z_ground_hr) - Z)

    if ground_zones and fem_metrics.get("ground_contacts"):
        z_g_hr = get_ground_plane_z(spec, ground_zones)
        z_g_val_hr = float(
            z_g_hr if z_g_hr is not None else min(gz.center[2] - gz.height * 0.5 for gz in ground_zones)
        )
        max_gz_h = max((float(gz.height) for gz in ground_zones), default=6.0)
        upper_hr_mask = (envelope_sdf <= float(voxel_mm) * 1.5) & (
            Z > z_g_val_hr + max(max_gz_h * 1.8, float(voxel_mm) * 3.0, 12.0)
        )
        if not np.any(upper_hr_mask):
            upper_hr_mask = envelope_sdf <= float(voxel_mm) * 1.5
        ref_body_vm_hr = (
            float(np.percentile(vm_highres[upper_hr_mask], 92)) if np.any(upper_hr_mask) else None
        )
        gc_vm_hr = evaluate_ground_contact_stress_grid(
            spec, X, Y, Z, fem_metrics, voxel_mm, ref_body_vm=ref_body_vm_hr
        )
        vm_highres = np.maximum(vm_highres, gc_vm_hr).astype(np.float32)

    eval_sdf_final = stress_eval_sdf if stress_eval_sdf is not None else envelope_sdf
    sdf_solid_volume_mm3 = float(np.count_nonzero(eval_sdf_final <= 0.0)) * float(dx) * float(dy) * float(dz)
    if sdf_solid_volume_mm3 > 0.0:
        old_sw_force_n = float(fem_metrics.get("self_weight_force_n", 0.0))
        g_dir_hr = np.array(spec.loads.gravity_dir, dtype=float)
        g_uz_hr = abs(float(g_dir_hr[2])) / max(float(np.linalg.norm(g_dir_hr)), 1e-6)
        scale_hr = max(1.0, float(spec.loads.model_scale))
        dyn_hr = max(0.1, float(spec.loads.dynamic_factor))
        include_sw_hr = bool(getattr(spec.loads, "include_self_weight", True))
        sw_factor_hr = max(0.0, float(getattr(spec.loads, "self_weight_factor", 1.0))) if include_sw_hr else 0.0
        sw_mass_hr = sdf_solid_volume_mm3 * 1e-9 * (scale_hr ** 3) * float(mat.density_kg_m3)
        sw_force_hr = sw_mass_hr * 9.81 * float(spec.loads.gravity_g) * dyn_hr * sw_factor_hr
        fem_metrics["sdf_solid_volume_mm3"] = round(sdf_solid_volume_mm3, 2)
        fem_metrics["self_weight_mass_kg"] = round(sw_mass_hr, 3)
        fem_metrics["self_weight_force_n"] = round(sw_force_hr, 2)
        fem_metrics["total_vertical_load_n"] = round(
            float(fem_metrics.get("total_vertical_load_n", 0.0)) - old_sw_force_n * g_uz_hr + sw_force_hr * g_uz_hr,
            1,
        )
    if (is_pure_sculpt or has_explicit_stroke_skeleton(spec)) and np.any(eval_sdf_final <= 0.0):
        body_vm = vm_highres[eval_sdf_final <= 0.0]
        if len(body_vm) > 0:
            p98_hr = max(0.05, round(float(np.percentile(body_vm, 98)), 2))
            mean_v = float(np.mean(body_vm))
            filt_vm = body_vm[body_vm >= 0.15 * mean_v]
            mean_hr = max(0.02, round(float(np.mean(filt_vm if len(filt_vm) > 0 else body_vm)), 2))
            allow_hr = max(0.5, float(mat.allowable_mpa))
            target_sf_hr = max(1.0, float(fem_metrics.get("target_safety_factor", spec.optimizer.target_safety_factor)))
            design_allow_hr = max(
                0.25,
                float(fem_metrics.get("design_allowable_mpa", allow_hr / target_sf_hr)),
            )
            sf_hr = round(min(99.0, allow_hr / p98_hr), 2)
            fem_metrics["max_von_mises_mpa"] = p98_hr
            fem_metrics["fem_mean_vm_mpa"] = mean_hr
            fem_metrics["fem_kt_ratio"] = round(float(p98_hr / max(mean_hr, 0.02)), 2)
            fem_metrics["safety_factor"] = sf_hr
            fem_metrics["stress_utilization_pct"] = round(min(999.0, 100.0 * p98_hr / design_allow_hr), 1)
            fem_metrics["strength_target_met"] = bool(sf_hr >= target_sf_hr - 0.05)
            fem_metrics["peak_stress_ratio"] = round(float(p98_hr / design_allow_hr), 4)
    if return_principal_field:
        principal_dir_field: Optional[np.ndarray] = None
        if bool(getattr(spec.bionic, "wolff_field_align", True)) and getattr(fem_res, "principal_dirs", None) is not None:
            same_bounds = bounds is None or all(
                abs(float(a) - float(b)) < 1e-2
                for b1, b2 in zip(bounds, fem_bounds)
                for a, b in zip(b1, b2)
            )
            if same_bounds or coords is None:
                principal_dir_field = get_upsampled_principal_field(spec, fem_res, (fnx, fny, fnz), target_shape)
            else:
                pdirs = np.asarray(fem_res.principal_dirs, dtype=np.float32)
                if pdirs.size == fnx * fny * fnz * 3:
                    principal_dir_field = _remap_principal_dir_field_coords(
                        pdirs.reshape((fnx, fny, fnz, 3)), coords, target_shape
                    )
        return (
            rho_fem.astype(np.float32),
            envelope_sdf.astype(np.float32),
            vm_highres.astype(np.float32),
            fem_metrics,
            principal_dir_field,
        )
    return rho_fem.astype(np.float32), envelope_sdf.astype(np.float32), vm_highres.astype(np.float32), fem_metrics

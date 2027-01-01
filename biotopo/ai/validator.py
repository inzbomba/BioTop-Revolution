"""Deterministic geometric, physical, and printability validator for BioTop BionicSpec.

Performs comprehensive pre-flight verification before running FEM solvers or CAD mesh generators:
- Envelope sanity (positive dimensions, sensible scale bounds)
- Support and Load constraints for mechanical FEM brackets, architecture, and organic sculptures
- Non-zero mechanical load vectors
- Keep-out exclusion clearances (preventing removal of critical anchor/load material)
- Structural continuity heuristic (graph connectivity of zones and organic strokes)
- Coordinate frame mistake detection (detecting negative-Z shift or corner-origin bugs)
- Zero-dimension and bolt sleeve hole sanity
- 3D printability (thin wall shells, clogged lattice cell ratio, volume fraction, printer bed fit)
"""

from __future__ import annotations

from collections import deque
import math
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple, Union

from biotopo.materials import MATERIALS, get_material
from biotopo.models import (
    POLYGON_AXES,
    BionicSpec,
    FunctionalZone,
    OrganicStroke,
    get_ground_contact_zones,
    polygon_zone_bounds,
)
from biotopo.notices import attach, names, notice, voxel_limit_notice


def _all_finite(vals: Iterable[float]) -> bool:
    """Return True iff every value is a finite real number."""
    try:
        return all(math.isfinite(float(v)) for v in vals)
    except Exception:
        return False


def _section_half(st: OrganicStroke, key: str, frac: float, fallback: float) -> float:
    """Half of the explicit `width` / `thickness` at `frac` of the path, or `fallback` (radius x flatten) when not given."""
    a, b = getattr(st, f"{key}_start", None), getattr(st, f"{key}_end", None)
    if a is None and b is None:
        return fallback
    v0, v1 = float(a if a is not None else b), float(b if b is not None else a)
    return 0.5 * (v0 + (v1 - v0) * frac)


def _stroke_min_effective_radius(st: OrganicStroke) -> float:
    """Return effective minimum cross-sectional radius [mm] for a non-cutout OrganicStroke."""
    if st.kind in ("spine", "plate"):
        r = (float(st.radius_start), float(st.radius_end))
        halves = [_section_half(st, key, f, r[int(f)] * float(fl)) for f in (0.0, 1.0)
                  for key, fl in (("width", st.flatten_y), ("thickness", st.flatten_z))]
        if any(getattr(st, k, None) is not None for k in ("width_start", "width_end", "thickness_start", "thickness_end")):
            return min(halves)
    flatten_factor = min(
        1.0,
        float(getattr(st, "flatten_y", 1.0)),
        float(getattr(st, "flatten_z", 1.0)),
    )
    eff_r = float(st.radius_end) if st.kind == "ring" else min(float(st.radius_start), float(st.radius_end))
    return eff_r * flatten_factor


def _point_to_zone_signed_distance(pt: Tuple[float, float, float], z: FunctionalZone) -> float:
    """Axis- and shape-aware signed distance [mm] from point `pt` to FunctionalZone surface (<=0 inside)."""
    dx = float(pt[0]) - float(z.center[0])
    dy = float(pt[1]) - float(z.center[1])
    dz = float(pt[2]) - float(z.center[2])
    r = max(float(z.radius), 0.1)

    if z.shape == "cylinder":
        half_h = max(float(z.height) * 0.5, 0.1)
        if z.axis == "x":
            radial = math.hypot(dy, dz) - r
            axial = abs(dx) - half_h
        elif z.axis == "y":
            radial = math.hypot(dx, dz) - r
            axial = abs(dy) - half_h
        else:
            radial = math.hypot(dx, dy) - r
            axial = abs(dz) - half_h
        return math.hypot(max(radial, 0.0), max(axial, 0.0)) + min(max(radial, axial), 0.0)

    if z.shape == "box":
        hx_b = r
        hy_b = max(float(z.hole_radius) if float(z.hole_radius) > 0.2 else r, 0.1)
        hz_b = max(float(z.height) * 0.5, 0.1)
        qx = abs(dx) - hx_b
        qy = abs(dy) - hy_b
        qz = abs(dz) - hz_b
        return math.sqrt(max(qx, 0.0) ** 2 + max(qy, 0.0) ** 2 + max(qz, 0.0) ** 2) + min(max(qx, qy, qz), 0.0)

    if z.shape == "polygon" and z.polygon_xy and len(z.polygon_xy) >= 3:
        import numpy as np

        from biotopo.engine.topo_solver import zone_sdf

        return float(zone_sdf(*(np.array([float(c)], dtype=np.float64) for c in pt), z)[0])

    if z.shape == "ellipsoid":
        ry = max(float(z.hole_radius) if float(z.hole_radius) > 0.2 else r, 0.1)
        rz = max(float(z.height) * 0.5, 0.1)
        k0 = math.sqrt((dx / r) ** 2 + (dy / ry) ** 2 + (dz / rz) ** 2)
        return (k0 - 1.0) * min(r, ry, rz)

    if z.shape == "dome":
        ry = max(float(z.hole_radius) if float(z.hole_radius) > 0.2 else r, 0.1)
        h_tot = max(float(z.height), 1.0)
        z_floor = float(z.center[2]) - 0.5 * h_tot
        z_rel = max(float(pt[2]) - z_floor, 0.0)
        ell = math.sqrt((dx / r) ** 2 + (dy / ry) ** 2 + (z_rel / h_tot) ** 1.85) - 1.0
        return max(ell * min(r, ry, h_tot), z_floor - float(pt[2]))

    return math.sqrt(dx * dx + dy * dy + dz * dz) - r


def _polygon_corners(z: FunctionalZone) -> List[Tuple[float, float, float]]:
    """Vertices of a polygon zone in world coordinates, at the middle of its height."""
    ia, ib, ic = POLYGON_AXES[z.axis]
    out = []
    for u, v in z.polygon_xy or ():
        p = [0.0, 0.0, 0.0]
        p[ia], p[ib], p[ic] = float(u), float(v), float(z.center[ic])
        out.append((p[0], p[1], p[2]))
    return out


def _sample_zone_geometry(z: FunctionalZone) -> List[Tuple[Tuple[float, float, float], float]]:
    """Sample representative (center_point, radius) spheres covering a FunctionalZone."""
    if not _all_finite((*z.center, z.radius, z.hole_radius, z.height)):
        return []
    cx, cy, cz = z.center
    pts: List[Tuple[Tuple[float, float, float], float]] = []

    if z.shape == "cylinder":
        h = max(float(z.height), 1.0)
        r = max(float(z.radius), 0.5)
        n_samples = max(3, min(7, int(h / 6.0) + 1))
        if z.axis == "x":
            dir_vec = (1.0, 0.0, 0.0)
        elif z.axis == "y":
            dir_vec = (0.0, 1.0, 0.0)
        else:
            dir_vec = (0.0, 0.0, 1.0)

        for i in range(n_samples):
            t = -0.5 + (i / (n_samples - 1)) if n_samples > 1 else 0.0
            px = cx + t * h * dir_vec[0]
            py = cy + t * h * dir_vec[1]
            pz = cz + t * h * dir_vec[2]
            pts.append(((px, py, pz), r))

    elif z.shape == "box":
        rx = max(float(z.radius), 1.0)
        ry = max(float(z.hole_radius) if z.hole_radius > 0.2 else float(z.radius), 1.0)
        rz = max(float(z.height) * 0.5, 1.0)
        r_box = min(rx, ry, rz)
        step = max(r_box * 1.4, 2.0)
        span_x = max(0.0, rx - r_box)
        span_y = max(0.0, ry - r_box)
        span_z = max(0.0, rz - r_box)
        nx = min(5, max(1, int(math.ceil(2.0 * span_x / step)) + 1)) if span_x > 0.1 * r_box else 1
        ny = min(5, max(1, int(math.ceil(2.0 * span_y / step)) + 1)) if span_y > 0.1 * r_box else 1
        nz = min(3, max(1, int(math.ceil(2.0 * span_z / step)) + 1)) if span_z > 0.1 * r_box else 1
        xs = [(-span_x + 2.0 * span_x * i / (nx - 1)) if nx > 1 else 0.0 for i in range(nx)]
        ys = [(-span_y + 2.0 * span_y * j / (ny - 1)) if ny > 1 else 0.0 for j in range(ny)]
        zs = [(-span_z + 2.0 * span_z * k / (nz - 1)) if nz > 1 else 0.0 for k in range(nz)]
        for ox in xs:
            for oy in ys:
                for oz in zs:
                    pts.append(((cx + ox, cy + oy, cz + oz), r_box))

    elif z.shape == "polygon" and z.polygon_xy and len(z.polygon_xy) >= 3:
        # balls inside the prism on a grid of its box, each as large as the free distance to the surface;
        # finer grids for shapes with thin arms, which a coarse grid can miss completely
        import numpy as np

        from biotopo.engine.topo_solver import zone_sdf

        bnd = polygon_zone_bounds(z)
        for n in (9, 27, 81):
            ks = [3 if i == POLYGON_AXES[z.axis][2] else n for i in range(3)]
            grid = np.meshgrid(*[lo + (hi - lo) * (np.arange(k) + 0.5) / k for (lo, hi), k in zip(bnd, ks)], indexing="ij")
            xyz = np.stack([g.ravel() for g in grid], axis=1)
            free = -zone_sdf(xyz[:, 0], xyz[:, 1], xyz[:, 2], z)
            good = np.flatnonzero(free > 0.0)
            if len(good) >= 24:
                break
        good = good[:: max(1, len(good) // 240)]
        pts.extend((tuple(float(c) for c in xyz[i]), float(free[i])) for i in good)
        pts.extend(((float(a), float(b), float(c)), 0.4) for a, b, c in _polygon_corners(z))

    else:  # sphere, dome, ellipsoid
        rx = max(float(z.radius), 1.0)
        ry = max(float(z.hole_radius) if (z.shape in ("dome", "ellipsoid") and z.hole_radius > 0.2) else rx, 1.0)
        rz = max(float(z.height) * 0.5 if z.shape in ("dome", "ellipsoid") else rx, 1.0)
        pts.append(((cx, cy, cz), min(rx, ry, rz)))
        if z.shape in ("dome", "ellipsoid"):
            pts.append(((cx - rx * 0.55, cy, cz), min(ry, rz)))
            pts.append(((cx + rx * 0.55, cy, cz), min(ry, rz)))
            pts.append(((cx, cy - ry * 0.55, cz), min(rx, rz)))
            pts.append(((cx, cy + ry * 0.55, cz), min(rx, rz)))
            pts.append(((cx, cy, cz - rz * 0.55), min(rx, ry)))
            pts.append(((cx, cy, cz + rz * 0.55), min(rx, ry)))

    return pts


def _sample_stroke_geometry(st: OrganicStroke, step_mm: float = 4.0) -> List[Tuple[Tuple[float, float, float], float]]:
    """Sample representative (center_point, radius) spheres covering an OrganicStroke."""
    pts: List[Tuple[Tuple[float, float, float], float]] = []
    if not _all_finite((st.radius_start, st.radius_end, st.flatten_y, st.flatten_z)):
        return pts
    if any(not _all_finite(p) for p in st.points):
        return pts

    fy = max(0.04, float(getattr(st, "flatten_y", 1.0)))
    fz = max(0.04, float(getattr(st, "flatten_z", 1.0)))

    if st.kind == "ring":
        if not st.points:
            return pts
        cx, cy, cz = st.points[0]
        r_maj = max(float(st.radius_start), 1.0)
        r_tube = max(float(st.radius_end), 0.5) * min(1.0, fy, fz)

        # Ring normal orientation
        if len(st.points) >= 2:
            nx, ny, nz = st.points[1]
            norm_len = math.sqrt(nx * nx + ny * ny + nz * nz)
            if norm_len > 1e-4:
                n = (nx / norm_len, ny / norm_len, nz / norm_len)
            else:
                n = (0.0, 0.0, 1.0)
        else:
            n = (0.0, 0.0, 1.0)

        # Orthonormal basis u, v in plane of ring
        ref = (1.0, 0.0, 0.0) if abs(n[0]) < 0.85 else (0.0, 1.0, 0.0)           # never along the normal: an upright ring must not shrink to a point
        ux = n[1] * ref[2] - n[2] * ref[1]
        uy = n[2] * ref[0] - n[0] * ref[2]
        uz = n[0] * ref[1] - n[1] * ref[0]
        u_len = math.sqrt(ux * ux + uy * uy + uz * uz) or 1.0
        u = (ux / u_len, uy / u_len, uz / u_len)

        vx = n[1] * u[2] - n[2] * u[1]
        vy = n[2] * u[0] - n[0] * u[2]
        vz = n[0] * u[1] - n[1] * u[0]
        v = (vx, vy, vz)

        n_circ = max(16, min(160, math.ceil(2.0 * math.pi * r_maj / max(2.0 * r_tube, 1.0))))              # no gaps between the balls: posts may end anywhere on a large ring
        for i in range(n_circ):
            theta = 2.0 * math.pi * i / n_circ
            cos_t = math.cos(theta)
            sin_t = math.sin(theta)
            px = cx + r_maj * (cos_t * u[0] + fy * sin_t * v[0])
            py = cy + r_maj * (cos_t * u[1] + fy * sin_t * v[1])
            pz = cz + r_maj * (cos_t * u[2] + fy * sin_t * v[2])
            pts.append(((px, py, pz), r_tube))

    elif st.kind == "shell":
        sd = st.shell_data if isinstance(st.shell_data, dict) else None
        if sd and isinstance(sd.get("grid"), dict) and sd.get("z_mid_mm") is not None:
            g = sd["grid"]
            x0, y0 = float(g.get("x0_mm", 0.0)), float(g.get("y0_mm", 0.0))
            h_g = float(g.get("h_mm", 1.0))
            z_mid = sd["z_mid_mm"]
            nx = len(z_mid)
            ny = len(z_mid[0]) if nx > 0 else 0
            r_half = max(0.5 * float(sd.get("thickness_mm", 2.0)), 0.5)
            step_i = max(1, nx // 5)
            step_j = max(1, ny // 5)
            for ix in range(0, nx, step_i):
                row = z_mid[ix]
                for iy in range(0, len(row), step_j):
                    zv = row[iy]
                    if zv is not None and math.isfinite(float(zv)):
                        pts.append(((x0 + ix * h_g, y0 + iy * h_g, float(zv)), r_half))
        elif st.points:
            for p in st.points:
                pts.append((p, max(st.radius_start, 0.5)))

    elif st.kind == "wall":
        wd = st.wall_data if isinstance(st.wall_data, dict) else None
        if wd and wd.get("outline_uv_mm"):
            orig = wd.get("origin_mm", (0.0, 0.0, 0.0))
            u_ax = wd.get("u", (1.0, 0.0, 0.0))
            v_ax = wd.get("v", (0.0, 0.0, 1.0))
            r_half = max(0.5 * float(wd.get("thickness_mm", 2.0)), 0.5)
            outline = wd["outline_uv_mm"]
            for uv in outline:
                if len(uv) >= 2:
                    u_v, v_v = float(uv[0]), float(uv[1])
                    px = float(orig[0]) + u_v * float(u_ax[0]) + v_v * float(v_ax[0])
                    py = float(orig[1]) + u_v * float(u_ax[1]) + v_v * float(v_ax[1])
                    pz = float(orig[2]) + u_v * float(u_ax[2]) + v_v * float(v_ax[2])
                    pts.append(((px, py, pz), r_half))
            if pts:
                cx = sum(p[0][0] for p in pts) / len(pts)
                cy = sum(p[0][1] for p in pts) / len(pts)
                cz = sum(p[0][2] for p in pts) / len(pts)
                pts.append(((cx, cy, cz), r_half))
        elif st.points:
            for p in st.points:
                pts.append((p, max(st.radius_start, 0.5)))

    else:  # spine, plate, cutout
        if len(st.points) < 2:
            if st.points:
                pts.append((st.points[0], max(st.radius_start, 0.5)))
            return pts

        # Compute total polyline length for radius interpolation
        seg_lengths = []
        for i in range(len(st.points) - 1):
            p0, p1 = st.points[i], st.points[i + 1]
            d = math.dist(p0, p1)
            seg_lengths.append(d)
        total_len = max(sum(seg_lengths), 1e-4)

        eff_step = max(4.0, float(step_mm))
        explicit = any(getattr(st, k, None) is not None for k in
                       ("width_start", "width_end", "thickness_start", "thickness_end", "plane_normal"))
        cum_len = 0.0
        for i in range(len(st.points) - 1):
            p0, p1 = st.points[i], st.points[i + 1]
            seg_len = seg_lengths[i]
            n_samples = max(2, min(16, int(seg_len / eff_step) + 1))

            # Plate orthonormal frame matching topo_solver._eval_segment_plates (u_dir=width, v_dir=thickness)
            if seg_len > 1e-4:
                tx = (p1[0] - p0[0]) / seg_len
                ty = (p1[1] - p0[1]) / seg_len
                tz = (p1[2] - p0[2]) / seg_len
            else:
                tx, ty, tz = 1.0, 0.0, 0.0
            if abs(tz) > 0.94:
                u_dir = (1.0, 0.0, 0.0)
            else:
                # cross(z_up, t_dir) = (-ty, tx, 0)
                u_len = math.hypot(-ty, tx) or 1.0
                u_dir = (-ty / u_len, tx / u_len, 0.0)
            v_dir = (
                ty * u_dir[2] - tz * u_dir[1],
                tz * u_dir[0] - tx * u_dir[2],
                tx * u_dir[1] - ty * u_dir[0],
            )
            if st.plane_normal is not None:                      # v = normal without its part along the path, u = v x t
                nx, ny, nz = (float(c) for c in st.plane_normal)
                n_t = nx * tx + ny * ty + nz * tz
                v = (nx - n_t * tx, ny - n_t * ty, nz - n_t * tz)
                v_len = math.sqrt(sum(c * c for c in v))
                if v_len > 1e-4 * max(math.sqrt(nx * nx + ny * ny + nz * nz), 1e-9):
                    v_dir = tuple(c / v_len for c in v)
                    u_dir = (v_dir[1] * tz - v_dir[2] * ty, v_dir[2] * tx - v_dir[0] * tz, v_dir[0] * ty - v_dir[1] * tx)

            for j in range(n_samples):
                t = j / (n_samples - 1) if n_samples > 1 else 0.0
                dist_along = cum_len + t * seg_len
                frac = dist_along / total_len
                r = st.radius_start + frac * (st.radius_end - st.radius_start)
                px = p0[0] + t * (p1[0] - p0[0])
                py = p0[1] + t * (p1[1] - p0[1])
                pz = p0[2] + t * (p1[2] - p0[2])
                if st.kind == "plate" or explicit:
                    half_w = max(_section_half(st, "width", frac, r * fy), 0.4)
                    half_t = max(_section_half(st, "thickness", frac, r * fz), 0.4)
                    r_sphere = min(half_w, half_t)
                    if half_w >= half_t:
                        lat_dir, lat_half = u_dir, half_w
                    else:
                        lat_dir, lat_half = v_dir, half_t
                    lat_span = max(0.0, lat_half - r_sphere)
                    if lat_span <= 0.1 * r_sphere:
                        pts.append(((px, py, pz), r_sphere))
                    else:
                        step_lat = max(r_sphere * 1.2, 1.5)
                        n_lat = min(21, max(3, int(math.ceil(2.0 * lat_span / step_lat)) + 1))
                        for k in range(n_lat):
                            s_off = -lat_span + (2.0 * lat_span) * (k / (n_lat - 1))
                            pts.append((
                                (
                                    px + s_off * lat_dir[0],
                                    py + s_off * lat_dir[1],
                                    pz + s_off * lat_dir[2],
                                ),
                                r_sphere,
                            ))
                else:
                    pts.append(((px, py, pz), max(r * min(1.0, fy, fz), 0.4)))
            cum_len += seg_len

    return pts


def _primitive_surface_gap(
    pts_a: List[Tuple[Tuple[float, float, float], float]],
    pts_b: List[Tuple[Tuple[float, float, float], float]],
) -> float:
    """Calculate the minimal surface distance between two primitive point-cloud representations."""
    if not pts_a or not pts_b:
        return float("inf")

    min_gap = float("inf")
    for (pa, ra) in pts_a:
        for (pb, rb) in pts_b:
            d = math.dist(pa, pb)
            gap = d - ra - rb
            if gap < min_gap:
                min_gap = gap
                if min_gap <= 0.0:
                    return min_gap  # Primitives are intersecting/overlapping
    return min_gap


def _box_half_extents(z: FunctionalZone) -> Tuple[float, float, float]:
    """Return (hx, hy, hz) half-extents [mm] for a box FunctionalZone."""
    hx = max(float(z.radius), 0.1)
    hy = max(float(z.hole_radius) if float(z.hole_radius) > 0.2 else float(z.radius), 0.1)
    hz = max(float(z.height) * 0.5, 0.1)
    return hx, hy, hz


KEEP_OUT_CUT_PCT = 20.0     # a keep_out is a cutting tool too: a trimmed edge is wanted, a member that loses a fifth of itself may be a surprise


def _stroke_keepout_cut_warning(st: OrganicStroke, ko: FunctionalZone) -> Optional[str]:
    """Return a warning message if keep_out zone `ko` cuts into material stroke `st`, else None."""
    if st.kind == "cutout":
        return None
    if not _all_finite((*ko.center, ko.radius, ko.hole_radius, ko.height)):
        return None
    if not _all_finite((st.radius_start, st.radius_end, st.flatten_y, st.flatten_z)):
        return None
    if any(not _all_finite(p) for p in st.points):
        return None

    import numpy as np

    from biotopo.engine.topo_solver import zone_sdf

    fy = max(0.04, float(getattr(st, "flatten_y", 1.0)))
    fz = max(0.04, float(getattr(st, "flatten_z", 1.0)))
    explicit = any(
        getattr(st, k, None) is not None
        for k in ("width_start", "width_end", "thickness_start", "thickness_end", "plane_normal")
    )

    # Fast AABB rejection for keep_out
    if ko.shape == "polygon" and ko.polygon_xy and len(ko.polygon_xy) >= 3:
        ko_bnd = polygon_zone_bounds(ko)
        ko_lo = np.array([b[0] for b in ko_bnd], dtype=np.float64)
        ko_hi = np.array([b[1] for b in ko_bnd], dtype=np.float64)
    else:
        kc = np.array([float(c) for c in ko.center], dtype=np.float64)
        kr = max(float(ko.radius), 0.1)
        if ko.shape == "box":
            k_ext = np.array(_box_half_extents(ko), dtype=np.float64)
        elif ko.shape == "cylinder":
            kh = max(float(ko.height) * 0.5, 0.1)
            if ko.axis == "x":
                k_ext = np.array([kh, kr, kr], dtype=np.float64)
            elif ko.axis == "y":
                k_ext = np.array([kr, kh, kr], dtype=np.float64)
            else:
                k_ext = np.array([kr, kr, kh], dtype=np.float64)
        elif ko.shape in ("ellipsoid", "dome"):
            kry = max(float(ko.hole_radius) if float(ko.hole_radius) > 0.2 else kr, 0.1)
            krz = max(float(ko.height) * 0.5, 0.1)
            k_ext = np.array([kr, kry, krz], dtype=np.float64)
        else:  # sphere
            k_ext = np.array([kr, kr, kr], dtype=np.float64)
        ko_lo, ko_hi = kc - k_ext, kc + k_ext

    pen_tol = 0.25  # mm inside keep_out surface to ignore pure tangent contact

    def _box_overlaps(lo: Any, hi: Any) -> bool:
        return bool(np.all(hi >= ko_lo + pen_tol) and np.all(lo <= ko_hi - pen_tol))

    if st.kind in ("spine", "plate"):
        if len(st.points) < 2:
            return None
        pts_arr = np.array([[float(c) for c in p] for p in st.points], dtype=np.float64)
        seg_vecs = pts_arr[1:] - pts_arr[:-1]
        seg_lens = np.linalg.norm(seg_vecs, axis=1)
        total_len = float(np.sum(seg_lens))
        if total_len <= 1e-4:
            return None

        r_max = max(float(st.radius_start), float(st.radius_end))
        w_vals = [float(v) * 0.5 for v in (st.width_start, st.width_end) if v is not None]
        t_vals = [float(v) * 0.5 for v in (st.thickness_start, st.thickness_end) if v is not None]
        max_cross_r = max([r_max * max(1.0, fy, fz), *w_vals, *t_vals, 0.5])
        st_lo = np.min(pts_arr, axis=0) - max_cross_r
        st_hi = np.max(pts_arr, axis=0) + max_cross_r
        if not _box_overlaps(st_lo, st_hi):
            return None

        step = max(0.5, total_len / 240.0)
        c_pts: List[np.ndarray] = []
        c_w: List[float] = []
        hw_list: List[float] = []
        ht_list: List[float] = []
        u_list: List[np.ndarray] = []
        v_list: List[np.ndarray] = []

        cum_len = 0.0
        for i in range(len(seg_lens)):
            slen = float(seg_lens[i])
            if slen <= 1e-6:
                continue
            p0 = pts_arr[i]
            t_vec = seg_vecs[i] / slen
            if abs(t_vec[2]) > 0.94:
                u_vec = np.array([1.0, 0.0, 0.0], dtype=np.float64)
            else:
                u_raw = np.array([-t_vec[1], t_vec[0], 0.0], dtype=np.float64)
                u_vec = u_raw / (float(np.linalg.norm(u_raw)) or 1.0)
            v_vec = np.cross(t_vec, u_vec)
            if st.plane_normal is not None:
                n_raw = np.array([float(c) for c in st.plane_normal], dtype=np.float64)
                n_norm = float(np.linalg.norm(n_raw))
                if n_norm > 1e-9:
                    v_proj = n_raw - float(np.dot(n_raw, t_vec)) * t_vec
                    vp_norm = float(np.linalg.norm(v_proj))
                    if vp_norm > 1e-4 * n_norm:
                        v_vec = v_proj / vp_norm
                        u_vec = np.cross(v_vec, t_vec)

            n_seg = max(1, min(240, int(math.ceil(slen / step))))
            ds = slen / n_seg
            mids = (np.arange(n_seg, dtype=np.float64) + 0.5) / n_seg
            for m in mids:
                frac = (cum_len + m * slen) / total_len
                r = float(st.radius_start) + frac * (float(st.radius_end) - float(st.radius_start))
                if st.kind == "plate" or explicit:
                    hw = max(_section_half(st, "width", frac, r * fy), 0.4)
                    ht = max(_section_half(st, "thickness", frac, r * fz), 0.4)
                else:
                    hw = max(r * fy, 0.4)
                    ht = max(r * fz, 0.4)
                c_pts.append(p0 + (m * slen) * t_vec)
                c_w.append(ds)
                hw_list.append(hw)
                ht_list.append(ht)
                u_list.append(u_vec)
                v_list.append(v_vec)
            cum_len += slen

        if not c_pts:
            return None

        c_arr = np.vstack(c_pts)
        w_arr = np.array(c_w, dtype=np.float64)
        sdf_c = zone_sdf(c_arr[:, 0], c_arr[:, 1], c_arr[:, 2], ko, use_hole=False)
        cut_mask_c = sdf_c < -pen_tol
        cut_len_mm = float(np.sum(w_arr[cut_mask_c]))
        cut_pct_len = 100.0 * cut_len_mm / total_len

        if cut_pct_len >= 99.5:
            return (
                f"Keep-out zone '{ko.name}' ({ko.shape}) removes ~100% (~{total_len:.1f}/{total_len:.1f} mm) "
                f"of stroke '{st.name}' ({st.kind}) — stroke would be completely cut away."
            )

        if cut_pct_len >= KEEP_OUT_CUT_PCT:
            return (
                f"Keep-out zone '{ko.name}' ({ko.shape}) cuts ~{cut_pct_len:.0f}% "
                f"(~{cut_len_mm:.1f}/{total_len:.1f} mm) of stroke '{st.name}' ({st.kind})."
            )

        # Centerline missed: check lateral cross-section shave (e.g. wide plate or thick spine)
        hw_arr = np.array(hw_list, dtype=np.float64)
        ht_arr = np.array(ht_list, dtype=np.float64)
        near_mask = sdf_c < (np.maximum(hw_arr, ht_arr) - pen_tol)
        if not np.any(near_mask):
            return None

        near_idx = np.flatnonzero(near_mask)
        max_hw = float(np.max(hw_arr[near_idx]))
        max_ht = float(np.max(ht_arr[near_idx]))
        n_u = 9 if max_hw >= 2.0 * max_ht else 5
        n_v = 9 if max_ht >= 2.0 * max_hw else 5
        su = (np.arange(n_u, dtype=np.float64) + 0.5) / n_u * 2.0 - 1.0
        sv = (np.arange(n_v, dtype=np.float64) + 0.5) / n_v * 2.0 - 1.0
        gu, gv = np.meshgrid(su, sv, indexing="ij")
        gu_f = gu.ravel()
        gv_f = gv.ravel()
        n_sub = len(gu_f)

        u_arr = np.vstack([u_list[i] for i in near_idx])
        v_arr = np.vstack([v_list[i] for i in near_idx])
        base_pts = c_arr[near_idx]
        hw_n = hw_arr[near_idx]
        ht_n = ht_arr[near_idx]
        sec_w_near = w_arr[near_idx] * hw_n * ht_n
        total_vol_w = float(np.sum(w_arr * hw_arr * ht_arr))

        sample_pts = (
            base_pts[:, None, :]
            + (hw_n[:, None, None] * gu_f[None, :, None]) * u_arr[:, None, :]
            + (ht_n[:, None, None] * gv_f[None, :, None]) * v_arr[:, None, :]
        ).reshape(-1, 3)
        sdf_s = zone_sdf(sample_pts[:, 0], sample_pts[:, 1], sample_pts[:, 2], ko, use_hole=False)
        cut_s = (sdf_s < -pen_tol).reshape(len(near_idx), n_sub)
        if not np.any(cut_s):
            return None

        cut_frac_per_station = np.mean(cut_s, axis=1)
        cut_vol_w = float(np.sum(sec_w_near * cut_frac_per_station))
        cut_pct_vol = 100.0 * cut_vol_w / max(total_vol_w, 1e-6)
        max_depth_mm = float(-np.min(sdf_s))
        if cut_pct_vol >= KEEP_OUT_CUT_PCT:
            if cut_pct_vol >= 99.5:
                return (
                    f"Keep-out zone '{ko.name}' ({ko.shape}) removes ~100% (~{total_len:.1f}/{total_len:.1f} mm) "
                    f"of stroke '{st.name}' ({st.kind}) — stroke would be completely cut away."
                )
            return (
                f"Keep-out zone '{ko.name}' ({ko.shape}) cuts ~{cut_pct_vol:.0f}% of stroke '{st.name}' "
                f"({st.kind}) cross-section (max depth ~{max_depth_mm:.1f} mm)."
            )
        return None

    if st.kind == "ring":
        if not st.points:
            return None
        center = np.array([float(c) for c in st.points[0]], dtype=np.float64)
        r_maj = max(float(st.radius_start), 1.0)
        r_tube = max(float(st.radius_end), 0.5) * max(1.0, fy, fz)
        if not _box_overlaps(center - (r_maj + r_tube), center + (r_maj + r_tube)):
            return None
        if len(st.points) >= 2:
            n_vec = np.array([float(c) for c in st.points[1]], dtype=np.float64)
            n_len = float(np.linalg.norm(n_vec))
            n = (n_vec / n_len) if n_len > 1e-4 else np.array([0.0, 0.0, 1.0], dtype=np.float64)
        else:
            n = np.array([0.0, 0.0, 1.0], dtype=np.float64)
        ref = np.array([1.0, 0.0, 0.0] if abs(n[0]) < 0.85 else [0.0, 1.0, 0.0], dtype=np.float64)
        u = np.cross(n, ref)
        u = u / (float(np.linalg.norm(u)) or 1.0)
        v = np.cross(n, u)
        n_circ = max(48, min(256, int(math.ceil(2.0 * math.pi * r_maj / 2.0))))
        thetas = (np.arange(n_circ, dtype=np.float64) + 0.5) / n_circ * (2.0 * math.pi)
        ring_pts = center[None, :] + r_maj * (
            np.cos(thetas)[:, None] * u[None, :] + (fy * np.sin(thetas))[:, None] * v[None, :]
        )
        nxt = np.roll(ring_pts, -1, axis=0)
        prv = np.roll(ring_pts, 1, axis=0)
        ds = 0.5 * (np.linalg.norm(nxt - ring_pts, axis=1) + np.linalg.norm(ring_pts - prv, axis=1))
        total_len = float(np.sum(ds))
        if total_len <= 1e-4:
            return None
        sdf_r = zone_sdf(ring_pts[:, 0], ring_pts[:, 1], ring_pts[:, 2], ko, use_hole=False)
        cut_len_mm = float(np.sum(ds[sdf_r < -pen_tol]))
        cut_pct = 100.0 * cut_len_mm / total_len
        if cut_pct >= 99.5:
            return (
                f"Keep-out zone '{ko.name}' ({ko.shape}) removes ~100% (~{total_len:.1f}/{total_len:.1f} mm) "
                f"of stroke '{st.name}' ({st.kind}) — stroke would be completely cut away."
            )
        if cut_pct >= KEEP_OUT_CUT_PCT:
            return (
                f"Keep-out zone '{ko.name}' ({ko.shape}) cuts ~{cut_pct:.0f}% "
                f"(~{cut_len_mm:.1f}/{total_len:.1f} mm) of stroke '{st.name}' ({st.kind})."
            )
        return None

    # shell / wall: evaluate sampled surface points against keep_out SDF
    if st.kind == "shell":
        sd = st.shell_data if isinstance(st.shell_data, dict) else None
        if not sd or not isinstance(sd.get("grid"), dict) or sd.get("z_mid_mm") is None:
            return None
        g = sd["grid"]
        x0, y0 = float(g.get("x0_mm", 0.0)), float(g.get("y0_mm", 0.0))
        h_g = float(g.get("h_mm", 1.0))
        z_mid = sd["z_mid_mm"]
        nx = len(z_mid)
        ny = len(z_mid[0]) if nx > 0 else 0
        if nx == 0 or ny == 0:
            return None
        step_ij = max(1, int(math.ceil(math.sqrt((nx * ny) / 2500.0))))
        s_pts = [
            (x0 + ix * h_g, y0 + iy * h_g, float(z_mid[ix][iy]))
            for ix in range(0, nx, step_ij)
            for iy in range(0, len(z_mid[ix]), step_ij)
            if z_mid[ix][iy] is not None and math.isfinite(float(z_mid[ix][iy]))
        ]
        if not s_pts:
            return None
        arr = np.array(s_pts, dtype=np.float64)
        sdf_s = zone_sdf(arr[:, 0], arr[:, 1], arr[:, 2], ko, use_hole=False)
    elif st.kind == "wall":
        sampled = _sample_stroke_geometry(st)
        if not sampled:
            return None
        arr = np.array([[float(c) for c in pt] for pt, _ in sampled], dtype=np.float64)
        sdf_s = zone_sdf(arr[:, 0], arr[:, 1], arr[:, 2], ko, use_hole=False)
    else:
        return None

    cut_mask = sdf_s < -pen_tol
    if not np.any(cut_mask):
        return None
    cut_pct = 100.0 * float(np.sum(cut_mask)) / len(sdf_s)
    max_depth_mm = float(-np.min(sdf_s))
    if cut_pct >= 99.5:
        return (
            f"Keep-out zone '{ko.name}' ({ko.shape}) removes ~100% of stroke '{st.name}' ({st.kind}) "
            f"(max depth ~{max_depth_mm:.1f} mm) — stroke would be completely cut away."
        )
    if cut_pct >= KEEP_OUT_CUT_PCT:
        return (
            f"Keep-out zone '{ko.name}' ({ko.shape}) cuts ~{cut_pct:.0f}% of stroke '{st.name}' ({st.kind}) "
            f"(max depth ~{max_depth_mm:.1f} mm)."
        )
    return None


def _zone_surface_gap(a: FunctionalZone, b: FunctionalZone) -> float:
    """Shape-aware surface gap [mm] between two FunctionalZones (<= 0 means intersecting/touching)."""
    if a.shape == "box" and b.shape == "box":
        ax, ay, az = _box_half_extents(a)
        bx, by, bz = _box_half_extents(b)
        gx = abs(float(a.center[0]) - float(b.center[0])) - (ax + bx)
        gy = abs(float(a.center[1]) - float(b.center[1])) - (ay + by)
        gz = abs(float(a.center[2]) - float(b.center[2])) - (az + bz)
        if gx <= 0.0 and gy <= 0.0 and gz <= 0.0:
            return max(gx, gy, gz)
        return math.sqrt(max(gx, 0.0) ** 2 + max(gy, 0.0) ** 2 + max(gz, 0.0) ** 2)
    if a.shape == "box":
        pts_b = _sample_zone_geometry(b)
        return min((_point_to_zone_signed_distance(pt, a) - r for pt, r in pts_b), default=float("inf"))
    if b.shape == "box":
        pts_a = _sample_zone_geometry(a)
        return min((_point_to_zone_signed_distance(pt, b) - r for pt, r in pts_a), default=float("inf"))
    return _primitive_surface_gap(_sample_zone_geometry(a), _sample_zone_geometry(b))


def _cylinder_wall_sample_points(z: FunctionalZone, n_pts: int = 8) -> List[Tuple[float, float, float]]:
    """Sample points around the solid wall mid-radius of a cylindrical zone."""
    cx, cy, cz = float(z.center[0]), float(z.center[1]), float(z.center[2])
    r_out = max(float(z.radius), 0.1)
    hr = float(getattr(z, "hole_radius", 0.0) or 0.0)
    r_wall = 0.5 * (r_out + hr) if 0.2 < hr < r_out - 0.1 else r_out * 0.9
    pts: List[Tuple[float, float, float]] = []
    for k in range(n_pts):
        ang = 2.0 * math.pi * k / n_pts
        c_val = r_wall * math.cos(ang)
        s_val = r_wall * math.sin(ang)
        if z.axis == "x":
            pts.append((cx, cy + c_val, cz + s_val))
        elif z.axis == "y":
            pts.append((cx + c_val, cy, cz + s_val))
        else:
            pts.append((cx + c_val, cy + s_val, cz))
    return pts


def _sheet_distance(st: OrganicStroke) -> Optional[Callable[[Tuple[float, float, float]], float]]:
    """Distance of a point from the middle surface of a shell or wall, less half its thickness; None when it has no such data.

    A few sample balls cannot stand for a wide thin sheet: between them there would be a gap of many cells that is not there.
    """
    import numpy as np

    if st.kind == "shell":
        sd = st.shell_data if isinstance(st.shell_data, dict) else {}
        g = sd.get("grid")
        if not isinstance(g, dict) or sd.get("z_mid_mm") is None:
            return None
        try:
            z = np.array([[np.nan if v is None else float(v) for v in row] for row in sd["z_mid_mm"]], dtype=np.float64)
        except (TypeError, ValueError):
            return None
        if z.ndim != 2 or min(z.shape) < 2 or not np.isfinite(z).any():
            return None
        x0, y0, h = float(g.get("x0_mm", 0.0)), float(g.get("y0_mm", 0.0)), max(float(g.get("h_mm", 1.0)), 1e-6)
        half = max(0.5 * float(sd.get("thickness_mm", 2.0)), 0.5)
        ii, jj = np.nonzero(np.isfinite(z))
        nodes = np.stack([x0 + h * ii, y0 + h * jj, z[ii, jj]], axis=1)

        def to_shell(pt: Tuple[float, float, float]) -> float:
            best = float(np.sqrt(((nodes - np.asarray(pt, dtype=np.float64)) ** 2).sum(axis=1).min()))
            u, v = (pt[0] - x0) / h, (pt[1] - y0) / h
            i, j = int(math.floor(u)), int(math.floor(v))
            if -1 <= i <= z.shape[0] - 1 and -1 <= j <= z.shape[1] - 1:                 # on the grid (its last row belongs to the cell before)
                i, j = min(max(i, 0), z.shape[0] - 2), min(max(j, 0), z.shape[1] - 2)
                cell = z[i:i + 2, j:j + 2]
                if np.isfinite(cell).all():
                    a, b = min(max(u - i, 0.0), 1.0), min(max(v - j, 0.0), 1.0)
                    at = cell[0, 0] * (1 - a) * (1 - b) + cell[1, 0] * a * (1 - b) + cell[0, 1] * (1 - a) * b + cell[1, 1] * a * b
                    slope = math.hypot(cell[1].mean() - cell[0].mean(), cell[:, 1].mean() - cell[:, 0].mean()) / h
                    off = math.hypot(u - i - a, v - j - b) * h
                    best = min(best, math.hypot(off, abs(pt[2] - float(at)) / math.hypot(1.0, slope)))
            return best - half

        return to_shell
    if st.kind == "wall":
        wd = st.wall_data if isinstance(st.wall_data, dict) else {}
        try:
            uv = np.array([[float(q[0]), float(q[1])] for q in wd.get("outline_uv_mm") or ()], dtype=np.float64)
            o, eu, ev = (np.asarray(wd.get(k, d), dtype=np.float64) for k, d in (("origin_mm", (0, 0, 0)), ("u", (1, 0, 0)), ("v", (0, 0, 1))))
        except (TypeError, ValueError, IndexError):
            return None
        if len(uv) < 3 or min(np.linalg.norm(eu), np.linalg.norm(ev)) < 1e-9:
            return None
        eu, ev = eu / np.linalg.norm(eu), ev / np.linalg.norm(ev)
        half = max(0.5 * float(wd.get("thickness_mm", 2.0)), 0.5)
        a0, a1 = uv, np.roll(uv, -1, axis=0)

        def to_wall(pt: Tuple[float, float, float]) -> float:
            d = np.asarray(pt, dtype=np.float64) - o
            q = np.array([d @ eu, d @ ev])
            off = float(np.linalg.norm(d - q[0] * eu - q[1] * ev))
            up = (a0[:, 1] > q[1]) != (a1[:, 1] > q[1])
            with np.errstate(divide="ignore", invalid="ignore"):
                cross = a0[:, 0] + (q[1] - a0[:, 1]) * (a1[:, 0] - a0[:, 0]) / (a1[:, 1] - a0[:, 1])
            if int(np.count_nonzero(up & (q[0] < cross))) % 2:
                return off - half
            e = a1 - a0
            t = np.clip(((q - a0) * e).sum(axis=1) / np.maximum((e * e).sum(axis=1), 1e-12), 0.0, 1.0)
            return math.hypot(off, float(np.linalg.norm(a0 + t[:, None] * e - q, axis=1).min())) - half

        return to_wall
    if st.kind == "plate" and len(st.points) >= 2:                                      # the same geometry the generator builds: which way the width runs is decided there
        from biotopo.engine.topo_solver import _stroke_sdf_single

        def to_plate(pts: Any) -> Any:
            q = np.atleast_2d(np.asarray(pts, dtype=np.float32))
            return np.asarray(_stroke_sdf_single(q[:, 0], q[:, 1], q[:, 2], st, allow_dish=False), dtype=np.float64)

        to_plate.many = True                                                            # type: ignore[attr-defined]
        return to_plate
    if st.kind == "spine" and st.points and float(st.flatten_z) < 0.5:                  # a wide flat member: its balls are as thin as the member, its width was lost
        try:
            axis = np.array([[float(c) for c in p] for p in st.points], dtype=np.float64)
        except (TypeError, ValueError):
            return None
        rad = np.linspace(float(st.radius_start), float(st.radius_end), len(axis))
        if not np.isfinite(axis).all() or not np.isfinite(rad).all():
            return None
        t = np.linspace(0.0, len(axis) - 1.0, 24 * max(1, len(axis) - 1) + 1)
        axis, rad = np.stack([np.interp(t, np.arange(len(axis)), axis[:, k]) for k in range(3)], axis=1), np.maximum(np.interp(t, np.arange(len(rad)), rad), 0.5)
        wide, high = rad * max(0.04, min(1.0, float(st.flatten_y))), rad * max(0.04, float(st.flatten_z))

        def to_flat(pt: Tuple[float, float, float]) -> float:
            d = np.asarray(pt, dtype=np.float64) - axis
            away = np.linalg.norm(d, axis=1)
            k = np.sqrt((d[:, 0] ** 2 + d[:, 1] ** 2) / wide ** 2 + d[:, 2] ** 2 / high ** 2)
            return float(np.where(k > 1.0, away * (1.0 - 1.0 / np.maximum(k, 1.0)), -0.0).min())

        return to_flat
    return None


def _check_structural_continuity(
    spec: BionicSpec,
    bx: float,
    by: float,
    bz: float,
) -> Tuple[float, List[str], List[str], List[str]]:
    """Heuristic structural continuity check using an adjacency graph over physical primitives.

    Returns:
        (max_stroke_gap_mm, unsupported_zones, continuity_errors, continuity_warnings)
    """
    continuity_errors: List[str] = []
    continuity_warnings: List[str] = []
    unsupported_zones: List[str] = []
    max_stroke_gap_mm = 0.0

    # Primitives to check:
    # - Structural zones (anchor, load, solid_body)
    # - Structural organic strokes (spine, plate, ring)
    primitives: List[Tuple[str, str, List[Tuple[Tuple[float, float, float], float]]]] = []
    zone_objs: Dict[int, FunctionalZone] = {}
    sheets: Dict[int, Callable[[Tuple[float, float, float]], float]] = {}

    for z in spec.zones:
        if z.role in ("anchor", "fixed_support", "ground_contact", "load", "load_application", "solid_body"):
            pts = _sample_zone_geometry(z)
            if pts:
                zone_objs[len(primitives)] = z
                primitives.append((z.name, f"zone:{z.role}", pts))

    step_mm = max(4.0, max(bx, by, bz) / 55.0)
    for st in spec.strokes:
        if st.kind in ("spine", "plate", "ring", "shell", "wall"):
            pts = _sample_stroke_geometry(st, step_mm=step_mm)
            if pts:
                if (sheet := _sheet_distance(st)) is not None:
                    sheets[len(primitives)] = sheet
                has_sp = float(getattr(st, "surface_pressure_kpa", 0.0) or 0.0) > 0.0
                kind_tag = f"stroke:{st.kind}:loaded" if has_sp else f"stroke:{st.kind}"
                primitives.append((st.name, kind_tag, pts))

    num_prims = len(primitives)
    if num_prims <= 1:
        return 0.0, [], continuity_errors, continuity_warnings

    # Connectivity gap threshold: allow 4.0 mm or 5% of minimum domain size
    gap_tol = max(4.0, 0.05 * min(bx, by, bz))

    # Build adjacency list
    adj: List[List[int]] = [[] for _ in range(num_prims)]
    pairwise_gaps: Dict[Tuple[int, int], float] = {}

    for i in range(num_prims):
        for j in range(i + 1, num_prims):
            zi = zone_objs.get(i)
            zj = zone_objs.get(j)
            if zi is not None and zj is not None:
                gap = _zone_surface_gap(zi, zj)
            elif zi is not None and zi.shape == "box":
                gap = min((_point_to_zone_signed_distance(pt, zi) - r for pt, r in primitives[j][2]), default=float("inf"))
            elif zj is not None and zj.shape == "box":
                gap = min((_point_to_zone_signed_distance(pt, zj) - r for pt, r in primitives[i][2]), default=float("inf"))
            else:
                gap = _primitive_surface_gap(primitives[i][2], primitives[j][2])
            for sheet, other in ((sheets.get(i), j), (sheets.get(j), i)):
                if sheet is not None and gap > gap_tol and getattr(sheet, "many", False) and primitives[other][2]:
                    gap = min(gap, min(float(d) - r for d, (_pt, r) in zip(sheet([pt for pt, _r in primitives[other][2]]), primitives[other][2])))
                elif sheet is not None and gap > gap_tol:
                    gap = min(gap, min((sheet(pt) - r for pt, r in primitives[other][2]), default=float("inf")))
            pairwise_gaps[(i, j)] = gap
            pairwise_gaps[(j, i)] = gap
            if gap <= gap_tol:
                adj[i].append(j)
                adj[j].append(i)

    # Compute connected components using BFS
    visited: Set[int] = set()
    components: List[List[int]] = []

    for i in range(num_prims):
        if i not in visited:
            comp: List[int] = []
            queue = deque([i])
            visited.add(i)
            while queue:
                curr = queue.popleft()
                comp.append(curr)
                for neighbor in adj[curr]:
                    if neighbor not in visited:
                        visited.add(neighbor)
                        queue.append(neighbor)
            components.append(comp)

    # In organic sculpts, all strokes and solid bodies must form a single continuous body
    if spec.bionic.archetype == "organic_sculpt":
        if len(components) > 1:
            # Sort components by primitive count descending (main body first)
            components.sort(key=lambda c: len(c), reverse=True)
            main_comp = set(components[0])

            floating_names: List[str] = []
            largest_gap = 0.0

            for comp in components[1:]:
                for prim_idx in comp:
                    p_name, p_type, _ = primitives[prim_idx]
                    floating_names.append(f"{p_name} ({p_type})")
                    unsupported_zones.append(p_name)
                    # Find min distance to main component
                    dist_to_main = min(pairwise_gaps.get((prim_idx, m_idx), float("inf")) for m_idx in main_comp)
                    if dist_to_main > largest_gap and dist_to_main < float("inf"):
                        largest_gap = dist_to_main

            max_stroke_gap_mm = round(largest_gap, 2)
            continuity_errors.append(
                f"Structural continuity failure: organic sculpt consists of {len(components)} disconnected solid islands. "
                f"Floating primitives: {', '.join(floating_names[:4])} have surface gap up to {max_stroke_gap_mm:.1f} mm "
                f"(exceeds gap tolerance {gap_tol:.1f} mm). Primitives must overlap or connect to form a valid solid."
            )
    elif spec.bionic.archetype not in ("organic_sculpt", "bionic_architecture"):
        if len(components) > 1:
            detached_prims: List[Tuple[str, str, int]] = []
            for comp in components:
                comp_types = [primitives[idx][1] for idx in comp]
                has_anchor_or_load = any(
                    t in ("zone:anchor", "zone:fixed_support", "zone:ground_contact", "zone:load", "zone:load_application")
                    or t.endswith(":loaded")
                    for t in comp_types
                )
                if not has_anchor_or_load:
                    for idx in comp:
                        p_name, p_type, _ = primitives[idx]
                        base_type = p_type.removesuffix(":loaded")
                        if base_type in ("zone:solid_body", "stroke:spine", "stroke:plate", "stroke:ring"):
                            detached_prims.append((p_name, base_type, idx))
                            if base_type == "zone:solid_body":
                                unsupported_zones.append(p_name)

            if detached_prims:
                names = ", ".join(f"'{p[0]}' ({p[1]})" for p in detached_prims[:4])
                gap_to_others = 0.0
                for _, _, idx in detached_prims:
                    min_gap = min(
                        (gap for (i, j), gap in pairwise_gaps.items() if i == idx and primitives[j][1] != primitives[idx][1]),
                        default=0.0,
                    )
                    if min_gap > gap_to_others and min_gap < float("inf"):
                        gap_to_others = min_gap

                if gap_to_others > max_stroke_gap_mm:
                    max_stroke_gap_mm = round(gap_to_others, 2)

                continuity_warnings.append(
                    f"Structural continuity warning: primitive(s) {names} are completely detached from "
                    f"anchor/load/support zones (gap > {gap_tol:.1f} mm). Ensure solid body and spine primitives "
                    f"connect to the load path or support structure."
                )

    return max_stroke_gap_mm, unsupported_zones, continuity_errors, continuity_warnings


def _ignored_settings(spec: BionicSpec) -> List[Dict[str, str]]:
    """Notices about settings the program accepts but will not carry out as written."""
    out: List[Dict[str, str]] = []
    unknown = getattr(spec, "_unknown_keys", ())
    if unknown:
        out.append(notice(
            "unknown_fields", f"Program nie zna tych pól i je pominął: {names(unknown)}. Sprawdź nazwy w schemacie.",
            f"The program does not know these fields and dropped them: {names(unknown)}. Check the names in the schema."))
    if spec.bionic.fenestration_mode == "beso":
        out.append(notice(
            "fenestration_beso_not_built",
            "fenestration_mode „beso” nie jest podłączony do budowania bryły: okna powstaną w trybie „periodic”. "
            "Okna z sił policzysz przez POST /api/fenestration/beso i wstawisz jako krzywą „wall”.",
            "fenestration_mode 'beso' is not connected to the shape builder: windows are made in 'periodic' mode. "
            "Compute windows from forces with POST /api/fenestration/beso and insert them as a 'wall' stroke."))
    turned = [z.name for z in spec.zones if z.axis != "z" and z.shape in ("box", "dome", "ellipsoid")]
    if turned:
        out.append(notice(
            "zone_axis_ignored",
            f"Pole axis nie obraca stref box, dome i ellipsoid ({names(turned)}): radius to pół boku w X, hole_radius w Y, height to wysokość w Z.",
            f"axis does not turn box, dome and ellipsoid zones ({names(turned)}): radius is the half size in X, hole_radius in Y, height is the size in Z."))
    flat = [st.name for st in spec.strokes if st.kind in ("ring", "shell", "wall") and any(
        getattr(st, k) is not None for k in ("width_start", "width_end", "plane_normal"))
        or st.kind == "ring" and (st.thickness_start is not None or st.thickness_end is not None)]
    if flat:
        out.append(notice(
            "section_ignored",
            f"Pola width, thickness i plane_normal nie działają na krzywe ring, shell i wall ({names(flat)}).",
            f"width, thickness and plane_normal have no effect on ring, shell and wall strokes ({names(flat)})."))
    unloaded = [st.name for st in spec.strokes if st.surface_pressure_kpa > 0.0 and st.kind != "plate"]
    if unloaded:
        out.append(notice(
            "pressure_ignored",
            f"surface_pressure_kpa działa tylko na krzywe „plate”; obciążenie pominięto na: {names(unloaded)}.",
            f"surface_pressure_kpa works only on 'plate' strokes; the load is left out on: {names(unloaded)}."))
    known = {st.name for st in spec.strokes if st.kind != "cutout"} | {(st.group or "").strip() for st in spec.strokes}
    lost = [f"{st.name} → {t}" for st in spec.strokes if st.kind == "cutout" for t in st.applies_to or () if t not in known]
    if lost:
        out.append(notice(
            "cutout_target_missing",
            f"Wycięcie wskazuje w applies_to krzywą albo grupę, której nie ma: {names(lost)}.",
            f"A cutout names a stroke or group in applies_to that does not exist: {names(lost)}."))
    ld = spec.loads
    if ld.surface_loads:
        out.append(notice(
            "surface_loads_check_only",
            "Pole loads.surface_loads działa tylko w kontroli gotowej bryły. Optymalizacja go nie widzi: daj jej strefy load albo surface_pressure_kpa na płytach.",
            "loads.surface_loads works only in the finished-body check. The optimiser does not see it: give it load zones or surface_pressure_kpa on plates.",
            level="info"))
    if ld.primary_load_mode == "custom" and math.sqrt(sum(float(c) ** 2 for c in ld.primary_load_dir)) < 1e-6:
        out.append(notice(
            "load_dir_zero", "primary_load_dir jest zerowy, więc obowiązują kierunki sił ze stref.",
            "primary_load_dir is zero, so the force directions of the zones apply."))
    return out


def validate_bionic_spec(spec_or_dict: Union[BionicSpec, Dict[str, Any]]) -> Dict[str, Any]:
    """Validate a BionicSpec against geometric, structural, mechanical, and 3D printability rules.

    Returns:
        {
            "ok": bool,                  # True iff len(errors) == 0
            "is_valid": bool,            # Backward compatible alias for ok
            "errors": List[str],         # Critical failures that prevent physical synthesis
            "warnings": List[str],       # Engineering quality or printability warnings
            "notices": List[dict],       # {code, level, pl, en}: settings that will not be carried out as written
            "metrics": Dict[str, Any]    # Diagnostic geometry & topology metrics
        }
    """
    if isinstance(spec_or_dict, dict):
        try:
            spec = BionicSpec.model_validate(spec_or_dict)
        except Exception as exc:
            return {
                "ok": False,
                "is_valid": False,
                "errors": [f"BionicSpec schema validation error: {exc}"],
                "warnings": [],
                "metrics": {},
            }
    else:
        spec = spec_or_dict

    if spec.external_body is not None:
        # the shape is finished and was examined on import; only the boundary conditions can still be wrong
        ext = spec.external_body
        roles = [z.role for z in spec.zones]
        held = any(r in ("anchor", "ground_contact") for r in roles)
        result: Dict[str, Any] = {
            "ok": not ext.problems, "is_valid": not ext.problems, "errors": [f"{p.get('pl')} / {p.get('en')}" for p in ext.problems],
            "warnings": [] if held else ["Bryła nie ma jeszcze podpór, więc nie da się jej sprawdzić. / The body has no supports yet, so it cannot be checked."], "notices": [],
            "metrics": {"envelope": list(spec.bounding_box_mm), "archetype": "external_body", "construction_mode": "external_body", "zone_count": len(roles),
                        "fixed_count": sum(r in ("anchor", "ground_contact") for r in roles), "load_count": roles.count("load"), "stroke_count": 0},
        }
        attach(result, [notice(
            "external_body",
            f"Bryła pochodzi z zewnątrz (plik „{ext.file_name}”{', autor: ' + ext.made_by if ext.made_by else ''}). Program jej nie zmienia: optymalizacja jest pominięta, a strefy i siły służą tylko do sprawdzenia.",
            f"The body comes from outside (file “{ext.file_name}”{', made by ' + ext.made_by if ext.made_by else ''}). The program does not change it: the optimiser is skipped, zones and forces are used only for the check.",
            level="info"), *ext.notices])
        return result

    errors: List[str] = []
    warnings: List[str] = []

    bx, by, bz = spec.bounding_box_mm

    # 1. Envelope Sanity Checks
    if not _all_finite((bx, by, bz)):
        errors.append("Envelope dimensions contain non-finite (NaN/Inf) values.")
        return {
            "ok": False,
            "is_valid": False,
            "errors": errors,
            "warnings": warnings,
            "metrics": {},
        }

    if bx < 5.0 or by < 5.0 or bz < 5.0:
        errors.append(
            f"Envelope dimensions ({bx:.1f}, {by:.1f}, {bz:.1f}) mm are too small. "
            f"All components must be strictly positive and >= 5.0 mm."
        )
        return {
            "ok": False,
            "is_valid": False,
            "errors": errors,
            "warnings": warnings,
            "metrics": {"envelope": [bx, by, bz]},
        }

    if bx > 1200.0 or by > 1200.0 or bz > 1200.0:
        warnings.append(
            f"Large prototype envelope ({bx:.1f}, {by:.1f}, {bz:.1f} mm > 1200 mm): "
            f"verify model_scale (if scaled down), voxel/FEM resolution tier, and multi-part bed splitting."
        )

    try:
        from biotopo.engine.topo_solver import is_architectural_heuristic_only

        if is_architectural_heuristic_only(spec):
            warnings.append(
                "Architectural dome mode was inferred solely from project_name/description/zone names; "
                "set bionic.archetype='bionic_architecture' explicitly (or add 'room_cavity' zones) to avoid unintended template switching."
            )
    except Exception:
        pass

    # Check finite values on zones & strokes first so NaN/Inf cannot bypass < / > comparisons
    bad_zones: Set[int] = set()
    for zi, z in enumerate(spec.zones):
        if not _all_finite((*z.center, z.radius, z.hole_radius, z.height, z.rounded_mm, *(z.force_vector or (0.0, 0.0, 0.0)))):
            bad_zones.add(zi)
            errors.append(f"Zone '{z.name}' contains non-finite (NaN/Inf) coordinates or dimensions.")

    bad_strokes: Set[int] = set()
    for si, st in enumerate(spec.strokes):
        pts_flat = [coord for pt in st.points for coord in pt]
        if not _all_finite((*pts_flat, st.radius_start, st.radius_end, st.flatten_y, st.flatten_z)):
            bad_strokes.add(si)
            errors.append(f"Stroke '{st.name}' contains non-finite (NaN/Inf) coordinates or radii.")

    half_x = bx / 2.0
    half_y = by / 2.0
    half_z = bz / 2.0
    tol = max(3.0, 0.05 * max(bx, by, bz))
    structural_roles = {"anchor", "fixed_support", "ground_contact", "load", "load_application", "solid_body", "room_cavity"}

    explicit_min = getattr(spec, "bounding_box_min_mm", None)
    explicit_center = getattr(spec, "bounding_box_center_mm", None)
    has_explicit_origin = (explicit_min is not None) or (explicit_center is not None)
    if explicit_min is not None:
        x_lo, x_hi = float(explicit_min[0]), float(explicit_min[0]) + bx
        y_lo, y_hi = float(explicit_min[1]), float(explicit_min[1]) + by
        z_lo_exp, z_hi_exp = float(explicit_min[2]), float(explicit_min[2]) + bz
    elif explicit_center is not None:
        x_lo, x_hi = float(explicit_center[0]) - half_x, float(explicit_center[0]) + half_x
        y_lo, y_hi = float(explicit_center[1]) - half_y, float(explicit_center[1]) + half_y
        z_lo_exp, z_hi_exp = float(explicit_center[2]) - half_z, float(explicit_center[2]) + half_z
    else:
        x_lo, x_hi = -half_x, half_x
        y_lo, y_hi = -half_y, half_y
        z_lo_exp, z_hi_exp = -half_z, half_z

    # 2. Coordinate Frame Mistake Detection
    # BioTop convention centers the domain around (0,0,0):
    # X in [-bx/2, bx/2], Y in [-by/2, by/2], Z in [-bz/2, bz/2]
    # Bottom-center Z in [0, bz] is also accepted if used consistently across the whole spec.
    # For ring strokes, points[1] is a direction normal vector, not a spatial coordinate.
    struct_zs: List[float] = []
    for zi, z in enumerate(spec.zones):
        if zi in bad_zones:
            continue
        if z.role in structural_roles:
            struct_zs.append(float(z.center[2]))
    for si, st in enumerate(spec.strokes):
        if si in bad_strokes or st.kind == "cutout":
            continue
        pts_spatial = st.points[:1] if st.kind == "ring" else st.points
        for pt in pts_spatial:
            struct_zs.append(float(pt[2]))

    fits_centered = True
    fits_bottom = True
    use_bottom_frame = False
    if struct_zs and not has_explicit_origin:
        max_z = max(struct_zs)
        min_z = min(struct_zs)
        neg_z_count = sum(1 for z_val in struct_zs if z_val < -5.0)
        neg_frac = neg_z_count / len(struct_zs)
        fits_centered = all((-half_z - tol) <= pz <= (half_z + tol) for pz in struct_zs)
        fits_bottom = all((-tol) <= pz <= (bz + tol) for pz in struct_zs)
        use_bottom_frame = (not fits_centered) and fits_bottom

        # Only flag negative-Z shift when geometry actually falls below [-half_z - tol]
        if min_z < (-half_z - tol) and (max_z < -5.0 or (neg_frac >= 0.85 and max_z <= 0.0)):
            errors.append(
                f"Coordinate frame error: Z coordinates are predominantly negative (min Z = {min_z:.1f}, max Z = {max_z:.1f} mm). "
                f"BioTop convention requires coordinates centered around (0,0,0) "
                f"with Z in [-{half_z:.1f}..{half_z:.1f}] mm or bottom-center Z in [0..{bz:.1f}] mm."
            )
        elif not fits_centered and not fits_bottom and any(pz < (-tol) for pz in struct_zs) and any(pz > (half_z + tol) for pz in struct_zs):
            errors.append(
                f"Coordinate frame error: mixed Z-frames detected (min Z = {min_z:.1f} mm, max Z = {max_z:.1f} mm). "
                f"Use one consistent frame: centered [-{half_z:.1f}..{half_z:.1f}] mm or bottom-center [0..{bz:.1f}] mm."
            )

    # Categorize zones
    anchors = [z for z in spec.zones if z.role in ("anchor", "fixed_support", "ground_contact")]
    ground_contacts = get_ground_contact_zones(spec)
    loads = [z for z in spec.zones if z.role in ("load", "load_application")]
    keep_outs = [z for z in spec.zones if z.role == "keep_out"]
    room_cavities = [z for z in spec.zones if z.role == "room_cavity"]
    openings = [z for z in spec.zones if z.role == "opening"]
    solid_bodies = [z for z in spec.zones if z.role == "solid_body"]

    archetype = spec.bionic.archetype
    is_arch = (archetype == "bionic_architecture") or (len(room_cavities) > 0)

    has_surface_pressure = any(
        float(getattr(st, "surface_pressure_kpa", 0.0) or 0.0) > 0.0
        for st in spec.strokes
        if st.kind != "cutout"
    )

    # 3. Support & Load Requirements
    if not is_arch and archetype != "organic_sculpt":
        if len(anchors) == 0:
            errors.append(
                f"Archetype '{archetype}' in construction mode '{spec.bionic.construction_mode}' requires "
                f"at least 1 'fixed_support' / 'anchor' zone for FEM boundary conditions."
            )
        if len(loads) == 0 and not has_surface_pressure:
            errors.append(
                f"Archetype '{archetype}' in construction mode '{spec.bionic.construction_mode}' requires "
                f"at least 1 'load_application' / 'load' zone (or stroke surface_pressure_kpa > 0) for FEM load-path optimization."
            )

    # Architectural specs requirements
    if is_arch:
        if len(room_cavities) == 0:
            errors.append("Architectural spec requires at least 1 'room_cavity' zone (e.g. dome or interior room volume).")
        if len(openings) == 0:
            errors.append("Architectural spec requires at least 1 'opening' zone (door, window, skylight, or passageway).")
        if spec.bionic.cortical_shell_mm < 2.0:
            errors.append(
                f"Architectural wall thickness (cortical_shell_mm = {spec.bionic.cortical_shell_mm:.1f} mm) is < 2.0 mm. "
                f"Minimum 2.0 mm shell thickness is required for structural shell stability."
            )

    # Organic sculpt requirements
    if archetype == "organic_sculpt":
        if len(spec.strokes) == 0 and len(solid_bodies) == 0:
            errors.append(
                "Archetype 'organic_sculpt' requires at least 1 OrganicStroke in 'strokes' or solid_body in 'zones'."
            )
        if len(loads) > 0 and len(anchors) == 0:
            warnings.append(
                "Archetype 'organic_sculpt' has 'load' zones but no 'anchor' / 'ground_contact' supports; "
                "FEM will fall back to automatic boundary clamping."
            )

    # 4. Load-Force Sanity
    for zi, z in enumerate(spec.zones):
        if zi in bad_zones or z.role not in ("load", "load_application"):
            continue
        f_mag = math.sqrt(sum(f * f for f in z.force_vector))
        if f_mag < 1e-3:
            errors.append(
                f"Load application zone '{z.name}' has zero force vector [0, 0, 0] N. "
                f"Applied mechanical load must have non-zero force magnitude."
            )

    # 5. Zero-Dimension & Hole Sanity Checks
    for zi, z in enumerate(spec.zones):
        if zi in bad_zones:
            continue
        if z.radius <= 0.0:
            errors.append(f"Zone '{z.name}' radius ({z.radius:.1f} mm) must be strictly positive (> 0).")
        if z.shape == "polygon" and len(z.polygon_xy or ()) < 3:
            errors.append(
                f"Zone '{z.name}' has shape 'polygon' but fewer than 3 points in polygon_xy. / "
                f"Strefa „{z.name}” ma kształt polygon, a w polygon_xy są mniej niż 3 punkty."
            )
        if z.shape in ("cylinder", "box", "dome", "ellipsoid") and z.height <= 0.0:
            errors.append(f"Zone '{z.name}' height ({z.height:.1f} mm) must be strictly positive (> 0).")

        # Keep-out hole diameter check
        if z.role == "keep_out" and z.shape == "cylinder":
            hole_dia = 2.0 * z.radius
            if hole_dia < 1.2:
                warnings.append(
                    f"Keep-out hole '{z.name}' diameter ({hole_dia:.2f} mm) is smaller than 1.2 mm; "
                    f"standard FDM nozzles (0.4 mm) may fuse or distort this hole during printing."
                )

        # Bolt sleeve hole sanity
        if z.role in ("anchor", "fixed_support", "ground_contact", "load", "load_application") and z.shape == "cylinder" and z.hole_radius > 0.0:
            if z.hole_radius >= z.radius:
                errors.append(
                    f"Zone '{z.name}' bolt hole radius ({z.hole_radius:.1f} mm) >= outer radius ({z.radius:.1f} mm). "
                    f"Sleeve hole must be strictly smaller than outer cylinder radius."
                )
            elif 2.0 * z.hole_radius < 1.2:
                warnings.append(
                    f"Zone '{z.name}' bolt hole diameter ({2.0 * z.hole_radius:.2f} mm) is smaller than 1.2 mm."
                )
            elif z.radius - z.hole_radius < 1.0:
                warnings.append(
                    f"Zone '{z.name}' bolt sleeve wall ({z.radius - z.hole_radius:.1f} mm) is < 1.0 mm; "
                    f"risk of tear-out under bolt clamping torque."
                )

    # 6. Zone Bounds Check
    # Verify structural zones lie consistently within one Z-frame (explicit origin, centered, or bottom [0..bz]).
    # Note: keep_out protruding outward is explicitly permitted as a cutting tool.
    if has_explicit_origin:
        z_lo, z_hi = z_lo_exp - tol, z_hi_exp + tol
    else:
        z_lo, z_hi = ((-tol, bz + tol) if use_bottom_frame else (-half_z - tol, half_z + tol))
    for zi, z in enumerate(spec.zones):
        if zi in bad_zones:
            continue
        zx, zy, zz = z.center
        if z.role in structural_roles:
            out_x = zx < (x_lo - tol) or zx > (x_hi + tol)
            out_y = zy < (y_lo - tol) or zy > (y_hi + tol)
            out_z = zz < z_lo or zz > z_hi

            if out_x or out_y or out_z:
                errors.append(
                    f"Zone '{z.name}' ({z.role}) center ({zx:.1f}, {zy:.1f}, {zz:.1f}) lies outside domain "
                    f"[{x_lo:.1f}..{x_hi:.1f}] x [{y_lo:.1f}..{y_hi:.1f}] x [{z_lo + tol:.1f}..{z_hi - tol:.1f}] mm."
                )
        elif z.role in ("keep_out", "opening"):
            # Permitted to protrude as cutting tool, but warn if excessively far away
            if abs(zx - 0.5 * (x_lo + x_hi)) > bx * 1.5 or abs(zy - 0.5 * (y_lo + y_hi)) > by * 1.5 or abs(zz - 0.5 * (z_lo + z_hi)) > bz * 1.5:
                warnings.append(f"Keep-out zone '{z.name}' center ({zx:.1f}, {zy:.1f}, {zz:.1f}) is far outside envelope.")

    # Stroke control point bounds (skip ring points[1] which is a normal vector)
    for si, st in enumerate(spec.strokes):
        if si in bad_strokes:
            continue
        if st.kind != "cutout":
            pts_to_check = st.points[:1] if st.kind == "ring" else st.points
            for idx, pt in enumerate(pts_to_check):
                px, py, pz = pt
                out_x = px < (x_lo - tol) or px > (x_hi + tol)
                out_y = py < (y_lo - tol) or py > (y_hi + tol)
                out_z = pz < z_lo or pz > z_hi
                if out_x or out_y or out_z:
                    errors.append(
                        f"Stroke '{st.name}' point {idx} ({px:.1f}, {py:.1f}, {pz:.1f}) lies outside domain bounds."
                    )

    # 7. Axis- & Shape-Aware Keep-Out Clearance vs Active Supports/Loads
    for ki, ko in enumerate(spec.zones):
        if ki in bad_zones or ko.role != "keep_out":
            continue
        for ai, active in enumerate(spec.zones):
            if ai in bad_zones or active.role not in ("anchor", "fixed_support", "ground_contact", "load", "load_application"):
                continue
            sdf = _point_to_zone_signed_distance(active.center, ko)
            if sdf <= 0.0:
                if active.shape == "cylinder":
                    wall_pts = _cylinder_wall_sample_points(active, n_pts=8)
                    wall_clear = sum(1 for wp in wall_pts if _point_to_zone_signed_distance(wp, ko) > 0.5)
                    if wall_clear >= 4:
                        continue
                errors.append(
                    f"Keep-out zone '{ko.name}' ({ko.shape}) swallows {active.role} "
                    f"zone '{active.name}' center {active.center} (clearance {sdf:.1f} mm <= 0). "
                    f"Critical structural material would be eliminated."
                )
            elif sdf < active.radius * 0.5:
                warnings.append(
                    f"Keep-out zone '{ko.name}' heavily overlaps {active.role} zone '{active.name}' (clearance {sdf:.1f} mm)."
                )
        for si, st in enumerate(spec.strokes):
            if si in bad_strokes or st.kind == "cutout":
                continue
            ko_stroke_warn = _stroke_keepout_cut_warning(st, ko)
            if ko_stroke_warn:
                warnings.append(ko_stroke_warn)

    # Anchor vs Load span check
    min_span: Optional[float] = None
    finite_anchors = [z for zi, z in enumerate(spec.zones) if zi not in bad_zones and z.role in ("anchor", "fixed_support", "ground_contact")]
    finite_loads = [z for zi, z in enumerate(spec.zones) if zi not in bad_zones and z.role in ("load", "load_application")]
    if finite_anchors and finite_loads:
        best_d = float("inf")
        best_gap = float("inf")
        best_pair = (finite_anchors[0], finite_loads[0])
        for a in finite_anchors:
            for l in finite_loads:
                d = math.dist(a.center, l.center)
                gap = _zone_surface_gap(a, l)
                if d < best_d:
                    best_d = d
                if gap < best_gap:
                    best_gap = gap
                    best_pair = (a, l)
        min_span = best_d
        if min_span < 1.0 and best_gap <= 0.0:
            errors.append(
                f"Anchor '{best_pair[0].name}' and load '{best_pair[1].name}' coincide at position {best_pair[0].center} "
                f"(distance {min_span:.1f} mm). Anchors and loads must be separated to allow load path material flow."
            )
        elif best_gap < -0.5:
            warnings.append(
                f"Anchor '{best_pair[0].name}' and load '{best_pair[1].name}' overlap significantly "
                f"(surface gap {best_gap:.1f} mm)."
            )

    # 8. Structural Continuity Heuristic
    max_stroke_gap_mm, unsupported_zones, continuity_errors, continuity_warnings = (
        _check_structural_continuity(spec, bx, by, bz)
    )
    errors.extend(continuity_errors)
    warnings.extend(continuity_warnings)

    # 9. 3D Printability & Manufacturing Checks
    design_scope = str(getattr(spec.bionic, "design_scope", "conceptual") or "conceptual")
    fw_enabled = bool(getattr(getattr(spec.bionic, "formwork", None), "enabled", False))
    is_print_3d = (design_scope == "print_3d") or fw_enabled

    approx_vox = max((bx * by * bz / 2_300_000.0) ** (1.0 / 3.0), max(bx, by, bz) / 360.0)
    try:
        from biotopo.engine.topo_solver import estimate_solver_voxel_mm

        voxel_mm = estimate_solver_voxel_mm(spec)
        approx_vox = voxel_mm
    except Exception:
        voxel_mm = approx_vox
    # Hollow wall printability & large-scale voxel resolvability check
    notices = _ignored_settings(spec)
    want_vox = float(spec.bionic.voxel_size_mm or 0.0)
    if want_vox > 0.0 and voxel_mm > 1.02 * want_vox:
        notices.append(voxel_limit_notice(want_vox, voxel_mm))
    if is_print_3d:
        if 0.0 < spec.bionic.hollow_wall_mm < 1.2:
            warnings.append(
                f"Hollow wall thickness (hollow_wall_mm = {spec.bionic.hollow_wall_mm:.2f} mm) is thin (< 1.2 mm); "
                f"risk of slicing voids, fragile shell, or delamination."
            )
        elif spec.bionic.hollow_wall_mm > 0.05:
            if spec.bionic.hollow_wall_mm < approx_vox * 1.4:
                warnings.append(
                    f"hollow_wall_mm ({spec.bionic.hollow_wall_mm:.2f} mm) is thinner than ~1.4x voxel size "
                    f"({approx_vox:.2f} mm) at this scale and will be automatically thickened to ~{approx_vox * 1.5:.2f} mm."
                )

    # Lattice cell spacing resolvability check for openwork/truss/cellular/diagrid modes
    open_or_lattice_modes = {
        "openwork_lattice",
        "skeletal_truss",
        "double_skin",
        "graded_cellular",
        "geodesic_diagrid",
    }
    modes_to_check = set(getattr(spec.bionic, "construction_modes_mix", []) or []) | {spec.bionic.construction_mode}
    if modes_to_check & open_or_lattice_modes:
        if spec.bionic.trabecular_scale_mm < approx_vox * 2.5:
            warnings.append(
                f"Trabecular cell spacing (trabecular_scale_mm = {spec.bionic.trabecular_scale_mm:.2f} mm) is smaller than ~2.5x voxel size "
                f"({approx_vox:.2f} mm); lattice cells may fuse into a solid-clogged block."
            )

    # Cortical shell & FDM nozzle minimum wall-thickness pre-flight check
    nozzle_mm = float(getattr(spec.bionic, "nozzle_mm", 0.4))
    explicit_min_w = getattr(spec.bionic, "min_wall_mm", None)
    mat_low = str(spec.print_material or spec.material).lower()
    if explicit_min_w is not None:
        min_wall_target = float(explicit_min_w)
    elif any(tok in mat_low for tok in ("cf", "gf", "carbon", "wood")):
        min_wall_target = max(nozzle_mm * 4.0, 1.6)
    elif mat_low in ("ti64", "alsi10mg", "ss316l", "pa12_sls", "resin_tough"):
        min_wall_target = max(0.8, nozzle_mm * 2.0)
    elif mat_low in ("concrete_3dp", "concrete", "reinforced_concrete", "geopolymer"):
        min_wall_target = max(nozzle_mm * 3.0, 12.0)
    else:
        min_wall_target = max(nozzle_mm * 3.0, 1.2)

    if is_print_3d:
        if spec.bionic.hollow_wall_mm > 0.05 and spec.bionic.hollow_wall_mm < min_wall_target - 1e-3:
            warnings.append(
                f"DfAM nozzle check (Ø{nozzle_mm:.2f} mm): hollow_wall_mm ({spec.bionic.hollow_wall_mm:.2f} mm) "
                f"is thinner than minimum target {min_wall_target:.2f} mm for '{spec.print_material}'."
            )
        elif spec.bionic.cortical_shell_mm < min_wall_target - 1e-3 and spec.bionic.construction_mode in (
            "exoskeleton_ribs", "double_skin", "ribbed_monocoque", "tension_membrane", "openwork_lattice", "geodesic_diagrid"
        ):
            warnings.append(
                f"DfAM nozzle check (Ø{nozzle_mm:.2f} mm): cortical_shell_mm ({spec.bionic.cortical_shell_mm:.2f} mm) "
                f"is below recommended {min_wall_target:.2f} mm for '{spec.print_material}'."
            )
        for st in spec.strokes:
            if st.kind in ("cutout",) or not st.points:
                continue
            min_diam = 2.0 * min(float(st.radius_start), float(st.radius_end)) * min(
                float(getattr(st, "flatten_y", 1.0)),
                float(getattr(st, "flatten_z", 1.0)),
            )
            if st.kind in ("spine", "plate") and (st.thickness_start or st.thickness_end or st.width_start or st.width_end):
                min_diam = 2.0 * _stroke_min_effective_radius(st)
            if min_diam < min_wall_target * 0.9:
                warnings.append(
                    f"DfAM nozzle check (Ø{nozzle_mm:.2f} mm): stroke '{st.name}' min thickness ({min_diam:.2f} mm) "
                    f"is thinner than {min_wall_target:.2f} mm."
                )

    # Structural material min_feature_mm check (e.g., concrete / concrete_3dp / reinforced_concrete)
    mat_struct = MATERIALS.get(str(spec.material).lower().strip())
    scale_model_mode = bool(getattr(spec.bionic, "scale_model_mode", False))
    if (
        not scale_model_mode
        and design_scope == "print_3d"
        and mat_struct is not None
        and float(mat_struct.min_feature_mm) >= 10.0
    ):
        min_feat_mm = float(mat_struct.min_feature_mm)
        if spec.bionic.hollow_wall_mm > 0.05 and spec.bionic.hollow_wall_mm < min_feat_mm - 1e-3:
            warnings.append(
                f"Material '{mat_struct.id}' min_feature_mm check: hollow_wall_mm ({spec.bionic.hollow_wall_mm:.2f} mm) "
                f"is thinner than minimum feature {min_feat_mm:.1f} mm; increase wall thickness or enable scale_model_mode."
            )
        elif spec.bionic.cortical_shell_mm < min_feat_mm - 1e-3 and (
            spec.bionic.bio_pattern != "solid"
            or spec.bionic.construction_mode in (
                "exoskeleton_ribs", "double_skin", "ribbed_monocoque", "tension_membrane", "openwork_lattice", "geodesic_diagrid"
            )
            or str(getattr(spec.bionic, "print_structure_mode", "auto") or "auto") == "bionic_infill"
        ):
            warnings.append(
                f"Material '{mat_struct.id}' min_feature_mm check: cortical_shell_mm ({spec.bionic.cortical_shell_mm:.2f} mm) "
                f"is thinner than minimum feature {min_feat_mm:.1f} mm; increase shell thickness or enable scale_model_mode."
            )
        for si, st in enumerate(spec.strokes):
            if si in bad_strokes or st.kind == "cutout" or not st.points:
                continue
            min_diam = 2.0 * _stroke_min_effective_radius(st)
            if min_diam < min_feat_mm - 1e-3:
                warnings.append(
                    f"Material '{mat_struct.id}' min_feature_mm check: stroke '{st.name}' min thickness ({min_diam:.2f} mm) "
                    f"is thinner than minimum feature {min_feat_mm:.1f} mm; increase radius or enable scale_model_mode."
                )

    # Curve thickness vs voxel grid resolution check
    thin_voxel_strokes: List[Tuple[str, float]] = []
    for si, st in enumerate(spec.strokes):
        if si in bad_strokes or st.kind == "cutout" or not st.points:
            continue
        min_thick = 2.0 * _stroke_min_effective_radius(st)
        if min_thick < 1.5 * voxel_mm:
            thin_voxel_strokes.append((st.name, min_thick))
    from biotopo.engine.thin_skin import thin_sheets

    if thin_voxel_strokes and not thin_sheets(spec):                 # a building with thin sheets is drawn without this grid
        vox_safe = max(voxel_mm, 1e-6)
        names = ", ".join(
            f"{nm} (grubość {mt:.2f} mm, {mt / vox_safe:.1f} oczka)"
            for nm, mt in thin_voxel_strokes[:5]
        )
        if len(thin_voxel_strokes) > 5:
            names += f" (+{len(thin_voxel_strokes) - 5})"
        quality_hint = (
            "użyj mesh_quality='high'/'ultra' lub włącz scale_model_mode."
            if str(getattr(spec.bionic, "mesh_quality", "high")) != "ultra"
            else "włącz scale_model_mode lub użyj wyższego profilu sprzętowego."
        )
        warnings.append(
            f"{len(thin_voxel_strokes)} krzywych ma grubość mniejszą niż 1.5 oczka siatki (oczko {voxel_mm:.2f} mm): "
            f"{names} — zwiększ promień/grubość, {quality_hint}"
        )

    if spec.bionic.cortical_shell_mm < 0.6:
        warnings.append(
            f"Cortical shell thickness ({spec.bionic.cortical_shell_mm:.2f} mm) is very thin (< 0.6 mm); "
            f"risk of puncture or printing voids."
        )
    elif spec.bionic.cortical_shell_mm > 16.0:
        warnings.append(
            f"Cortical shell thickness ({spec.bionic.cortical_shell_mm:.2f} mm) is unusually thick (> 16 mm)."
        )

    # Volume fraction (the form from forces holds together down to 0.01)
    if spec.optimizer.method == "force_form":
        pass
    elif spec.bionic.volume_fraction < 0.08:
        warnings.append(
            f"Volume fraction ({spec.bionic.volume_fraction:.2f}) is low (< 0.08); risk of disconnected trusses."
        )
    elif spec.bionic.volume_fraction > 0.85:
        warnings.append(
            f"Volume fraction ({spec.bionic.volume_fraction:.2f}) is high (> 0.85); part will be nearly solid."
        )
    if spec.bionic.volume_fraction < 0.14 and spec.optimizer.method != "force_form":
        # topo_solver clamps the optimizer volume fraction to 0.14..0.85; lower values give the same geometry as 0.14.
        warnings.append(
            f"Volume fraction ({spec.bionic.volume_fraction:.2f}) is below the solver minimum 0.14; "
            "the optimizer will use 0.14 (values 0.05-0.14 give the same geometry)."
        )
    if spec.strokes:
        _eff_blend = max(1.2 * approx_vox, float(spec.bionic.organic_blend_radius) * 0.85)
        if float(spec.bionic.organic_blend_radius) * 0.85 < _eff_blend - 1e-6:
            warnings.append(
                f"organic_blend_radius {spec.bionic.organic_blend_radius:.1f} mm is below voxel blend floor: "
                f"effective blend radius is {_eff_blend:.1f} mm (minimum ~1.2x voxel size {approx_vox:.2f} mm)."
            )

    # Printer bed fit & SLA/SLS drain hole hint (only enforced in print_3d mode)
    if is_print_3d:
        if spec.bionic.printer_bed_mm:
            pw, pd, ph = spec.bionic.printer_bed_mm
            if any(s > b for s, b in zip(sorted([bx, by, bz]), sorted([pw, pd, ph]))):
                warnings.append(
                    f"Bounding box ({bx:.0f}x{by:.0f}x{bz:.0f} mm) exceeds printer bed volume ({pw:.0f}x{pd:.0f}x{ph:.0f} mm)."
                )
        from biotopo.print3d.profiles import get_printer_profile as _get_printer_profile
        p_prof = _get_printer_profile(getattr(spec.bionic, "printer_profile", None))
        p_mode = str(getattr(spec.bionic, "print_structure_mode", "auto") or "auto")
        if (
            p_prof
            and p_prof.get("requires_drain_holes")
            and not getattr(spec.bionic, "drain_holes_enabled", False)
            and (
                p_mode == "hollow_shell"
                or (p_mode == "bionic_infill" and getattr(spec.bionic, "enclosed_infill_shell", True))
            )
        ):
            warnings.append(
                f"Printer profile '{p_prof['name']}' requires drainage/powder-escape holes for closed cavities; "
                f"enable bionic.drain_holes_enabled=True."
            )

    # Material existence
    if spec.material not in MATERIALS:
        warnings.append(f"Material '{spec.material}' not found in MATERIALS database; assuming PETG properties.")

    # Ground contact points sanity check
    if ground_contacts:
        if len(ground_contacts) >= 2:
            z_bots = [float(gz.center[2]) - float(gz.height) * 0.5 for gz in ground_contacts]
            if max(z_bots) - min(z_bots) > 6.0:
                warnings.append(
                    f"Ground contact points sit at uneven bottom Z levels (spread {max(z_bots) - min(z_bots):.1f} mm); "
                    f"pads will be extended down to a common floor plane."
                )
        if not spec.bionic.flat_base_cut:
            warnings.append(
                "Ground contact points are defined, but bionic.flat_base_cut is False; "
                "enable flat_base_cut=True for razor-flat coplanar soles."
            )
        flair = float(getattr(spec.bionic, "bionic_flair", 0.55))
        ratio_lim = 2.05 if flair >= 0.70 else 1.75
        add_lim = 5.4 if flair >= 0.70 else 4.2
        for gz in ground_contacts:
            xy_tol = max(float(gz.radius) * 2.5, 18.0)
            z_tol = max(float(gz.height) * 3.0, float(gz.radius) * 2.2, 14.0)
            converging_radii: List[float] = []
            for st in spec.strokes:
                if st.kind == "cutout" or not st.points:
                    continue
                for pt, r_end in (
                    (st.points[0], float(st.radius_start)),
                    (st.points[-1], float(st.radius_end)),
                ):
                    d_xy = math.hypot(float(pt[0]) - float(gz.center[0]), float(pt[1]) - float(gz.center[1]))
                    if d_xy <= xy_tol and abs(float(pt[2]) - float(gz.center[2])) <= z_tol:
                        if r_end > 0.0:
                            converging_radii.append(r_end)
                        break
            if converging_radii:
                max_r_end = max(converging_radii)
                if float(gz.radius) > max(max_r_end * ratio_lim, max_r_end + add_lim):
                    warnings.append(
                        f"Ground contact '{gz.name}' radius ({gz.radius:.1f} mm) is disproportionately wide "
                        f"vs thickest converging support ({max_r_end:.1f} mm) — risk of bulbous hoofs."
                    )

    # 10. Metrics Compilation
    mat = MATERIALS.get(spec.material)
    density_kg_m3 = mat.density_kg_m3 if mat else 1250.0
    bbox_vol_cm3 = (bx * by * bz) / 1000.0
    solid_vol_cm3 = bbox_vol_cm3 * spec.bionic.volume_fraction
    estimated_mass_g = round(solid_vol_cm3 * (density_kg_m3 / 1000.0), 1)

    is_ok = (len(errors) == 0)

    metrics: Dict[str, Any] = {
        "ok": is_ok,
        "envelope": [bx, by, bz],
        "bounding_box_mm": [bx, by, bz],
        "zone_count": len(spec.zones),
        "num_zones": len(spec.zones),
        "stroke_count": len(spec.strokes),
        "num_strokes": len(spec.strokes),
        "fixed_count": len(anchors),
        "num_anchors": len(anchors),
        "ground_contact_count": len(ground_contacts),
        "load_count": len(loads),
        "num_loads": len(loads),
        "solid_count": len(solid_bodies),
        "max_stroke_gap_mm": max_stroke_gap_mm,
        "unsupported_zones": unsupported_zones,
        "anchor_load_min_span_mm": round(min_span, 1) if min_span is not None else None,
        "archetype": spec.bionic.archetype,
        "construction_mode": spec.bionic.construction_mode,
        "construction_modes_mix": list(getattr(spec.bionic, "construction_modes_mix", []) or []),
        "bio_pattern": spec.bionic.bio_pattern,
        "material": spec.material,
        "volume_fraction": spec.bionic.volume_fraction,
        "cortical_shell_mm": spec.bionic.cortical_shell_mm,
        "trabecular_scale_mm": spec.bionic.trabecular_scale_mm,
        "hollow_wall_mm": spec.bionic.hollow_wall_mm,
        "nozzle_mm": float(getattr(spec.bionic, "nozzle_mm", 0.4)),
        "min_wall_target_mm": round(min_wall_target, 2),
        "design_scope": design_scope,
        "print_structure_mode": str(getattr(spec.bionic, "print_structure_mode", "auto") or "auto"),
        "dfam_enforced": is_print_3d,
        "bbox_volume_cm3": round(bbox_vol_cm3, 2),
        "estimated_mass_g": estimated_mass_g,
        "is_architectural": is_arch,
    }

    result: Dict[str, Any] = {
        "ok": is_ok,
        "is_valid": is_ok,
        "errors": errors,
        "warnings": warnings,
        "notices": [],
        "metrics": metrics,
    }
    attach(result, notices)
    return result


def format_validation_feedback(validation: Dict[str, Any]) -> str:
    """Format validation result into concise, actionable feedback in Polish/English for AI critic/repair loop."""
    ok = validation.get("ok", validation.get("is_valid", False))
    errors = validation.get("errors", [])
    warnings = validation.get("warnings", [])
    metrics = validation.get("metrics", {})

    lines: List[str] = []
    if ok:
        mix_m = metrics.get("construction_modes_mix") or []
        mix_str = f" (mix: {', '.join(mix_m)})" if mix_m else ""
        lines.append("### [SUKCES / VALID] Specyfikacja BionicSpec poprawna geometrycznie i fizycznie")
        lines.append(
            f"- **Archetyp:** `{metrics.get('archetype')}` | **Tryb:** `{metrics.get('construction_mode')}`{mix_str} | "
            f"**Wymiary:** {metrics.get('envelope')} mm | **Masa:** ~{metrics.get('estimated_mass_g')} g"
        )
        lines.append(
            f"- **Strefy MES:** {metrics.get('zone_count')} (kotwy/podparcia: {metrics.get('fixed_count')}, "
            f"obciążenia: {metrics.get('load_count')}) | **Krzywe organiczne:** {metrics.get('stroke_count')}"
        )
        if metrics.get("anchor_load_min_span_mm") is not None:
            lines.append(f"- **Rozpiętość nośna (kotwa-obciążenie):** {metrics.get('anchor_load_min_span_mm')} mm")
        if metrics.get("max_stroke_gap_mm", 0.0) > 0.0:
            lines.append(f"- **Maksymalna szczelina krzywych:** {metrics.get('max_stroke_gap_mm')} mm")
    else:
        lines.append(f"### [BŁĄD / INVALID] BionicSpec zawiera {len(errors)} krytycznych problemów geometrycznych")
        lines.append("Przed uruchomieniem solvera MES lub generowania CAD należy naprawić:")
        for err in errors:
            lines.append(f"- ❌ **BŁĄD:** {err}")

    if warnings:
        lines.append("\n**Ostrzeżenia inżynierskie (Warnings):**")
        for warn in warnings:
            lines.append(f"- ⚠️ {warn}")

    if not ok:
        lines.append("\n**Wskazówki naprawcze (Actionable AI repair tips):**")
        err_text = " ".join(errors).lower()
        if "coordinate frame" in err_text or "outside domain" in err_text:
            lines.append(
                "- 📌 **Układ współrzędnych:** BioTop centruje bryłę w `(0,0,0)`. Zakres to `[-bx/2..bx/2, -by/2..by/2, -bz/2..bz/2]`. "
                "Upewnij się, że współrzędne Z nie są przesunięte w ujemną stronę."
            )
        if "fixed_support" in err_text or "anchor" in err_text:
            lines.append("- 📌 **Brak podparcia:** Dodaj strefę `role: 'anchor'` (lub `role: 'fixed_support'`) jako bazę mocującą.")
        if "load_application" in err_text or "load" in err_text or "zero force" in err_text:
            lines.append("- 📌 **Brak lub zerowa siła:** Dodaj strefę `role: 'load'` z niezerowym wektorem `force_vector` w N (np. [0, 0, -200]).")
        if "structural continuity" in err_text or "disconnected" in err_text:
            lines.append("- 📌 **Ciągłość strukturalna:** W rzeźbach organicznych ramiona i elementy bryłowe muszą się stykać lub przenikać (brak wiszących wysp).")
        if "swallows" in err_text:
            lines.append("- 📌 **Kolizja keep_out:** Odsuń lub zmniejsz strefę `keep_out`, aby nie usuwała punktów mocowań/obciążeń.")
        if "bolt hole" in err_text or "sleeve" in err_text:
            lines.append("- 📌 **Tuleja śruby:** `hole_radius` musi być mniejszy niż `radius` strefy.")

    return "\n".join(lines)

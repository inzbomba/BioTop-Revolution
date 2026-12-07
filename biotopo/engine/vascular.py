"""Murray's Law bifurcating vascular channel generator for bionic SDF geometries."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.ndimage import distance_transform_edt

from biotopo.models import BionicSpec

_MURRAY_RATIO: float = 2.0 ** (-1.0 / 3.0)


def _smooth_union(d1: np.ndarray, d2: np.ndarray, k: float) -> np.ndarray:
    """Polynomial smooth minimum blending two SDFs with fillet radius `k` [mm]."""
    k_eff = max(float(k), 1e-4)
    h = np.maximum(k_eff - np.abs(d1 - d2), 0.0) / k_eff
    return np.minimum(d1, d2) - h * h * k_eff * 0.25


def _capsule_polyline_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    points: List[np.ndarray],
    radii: List[float],
) -> np.ndarray:
    """Evaluate exact tapered capsule SDF along a 3D polyline."""
    min_d = np.full_like(X, 1e6, dtype=np.float32)
    for i in range(len(points) - 1):
        a = np.asarray(points[i], dtype=np.float64)
        b = np.asarray(points[i + 1], dtype=np.float64)
        ra = float(radii[i])
        rb = float(radii[i + 1])
        ab = b - a
        denom = float(np.dot(ab, ab)) + 1e-9
        px = X - np.float32(a[0])
        py = Y - np.float32(a[1])
        pz = Z - np.float32(a[2])
        h = np.clip((px * np.float32(ab[0]) + py * np.float32(ab[1]) + pz * np.float32(ab[2])) / np.float32(denom), 0.0, 1.0)
        dx = px - np.float32(ab[0]) * h
        dy = py - np.float32(ab[1]) * h
        dz = pz - np.float32(ab[2]) * h
        r_interp = np.float32(ra) + np.float32(rb - ra) * h
        d_seg = np.sqrt(dx * dx + dy * dy + dz * dz) - r_interp
        min_d = np.minimum(min_d, d_seg)
    return min_d


def _grid_spacings(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
) -> Tuple[float, float, float]:
    dx = float(abs(X[1, 0, 0] - X[0, 0, 0])) if X.shape[0] > 1 else float(voxel_mm)
    dy = float(abs(Y[0, 1, 0] - Y[0, 0, 0])) if Y.shape[1] > 1 else float(voxel_mm)
    dz = float(abs(Z[0, 0, 1] - Z[0, 0, 0])) if Z.shape[2] > 1 else float(voxel_mm)
    return max(dx, 1e-3), max(dy, 1e-3), max(dz, 1e-3)


def _snap_to_deep_core(
    target: np.ndarray,
    core_pts: np.ndarray,
    core_depths: np.ndarray,
    depth_weight: float = 0.65,
) -> np.ndarray:
    """Snap a 3D target point onto the deepest nearby interior core voxel."""
    dists = np.linalg.norm(core_pts - target[None, :], axis=1)
    score = dists - depth_weight * core_depths
    return core_pts[int(np.argmin(score))].copy()


def _find_surface_port(
    interior_pt: np.ndarray,
    anchor_hint: np.ndarray,
    boundary_pts: np.ndarray,
    protected_holes: List[Tuple[np.ndarray, float]],
) -> np.ndarray:
    """Find a surface port point near `anchor_hint`/`interior_pt` that avoids bolt holes."""
    if len(boundary_pts) == 0:
        return interior_pt.copy()
    dists_hint = np.linalg.norm(boundary_pts - anchor_hint[None, :], axis=1)
    dists_int = np.linalg.norm(boundary_pts - interior_pt[None, :], axis=1)
    score = 0.65 * dists_hint + 0.35 * dists_int
    if protected_holes:
        for h_center, h_rad in protected_holes:
            d_hole = np.linalg.norm(boundary_pts - h_center[None, :], axis=1)
            score = np.where(d_hole < h_rad, score + 1e4, score)
    return boundary_pts[int(np.argmin(score))].copy()


def _route_medial_polyline(
    p_start: np.ndarray,
    p_end: np.ndarray,
    core_pts: np.ndarray,
    core_depths: np.ndarray,
) -> List[np.ndarray]:
    """Route a 3-point medial curve between two interior nodes, hugging deep solid material."""
    seg_len = float(np.linalg.norm(p_end - p_start))
    if seg_len < 4.0:
        return [p_start, p_end]
    mid_linear = 0.5 * (p_start + p_end)
    dists = np.linalg.norm(core_pts - mid_linear[None, :], axis=1)
    local_mask = dists <= max(0.45 * seg_len, 6.0)
    if np.any(local_mask):
        cand_pts = core_pts[local_mask]
        cand_depths = core_depths[local_mask]
        cand_d = dists[local_mask]
        mid_snapped = cand_pts[int(np.argmax(cand_depths - 0.35 * cand_d))].copy()
    else:
        mid_snapped = _snap_to_deep_core(mid_linear, core_pts, core_depths, depth_weight=0.9)
    return [p_start, mid_snapped, p_end]


def build_murray_vascular_sdf(
    spec: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    base_sdf: np.ndarray,
    voxel_mm: float,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Construct a smooth bifurcating vascular channel tree inside `base_sdf` obeying Murray's Law.

    Implements Murray's Law (r0^3 = r1^3 + r2^3 => r_child = r_parent * 2^(-1/3)) from the anchor/root
    hub through an interior medial branch junction to upper/load hubs while keeping the outer cortical
    wall intact (>= max(1.4, 1.5 * voxel_mm)) except near ports.
    """
    dx, dy, dz = _grid_spacings(X, Y, Z, voxel_mm)
    v_eff = max(float(voxel_mm), min(dx, dy, dz))
    wall_guard_mm = max(1.4, 1.5 * v_eff)
    murray_exp = 3.0
    murray_ratio_rounded = round(_MURRAY_RATIO, 4)

    solid_mask = base_sdf < 0.0
    if not np.any(solid_mask):
        return np.asarray(base_sdf, dtype=np.float32).copy(), {
            "enabled": True,
            "trunk_radius_mm": 0.0,
            "branch_radius_mm": 0.0,
            "murray_exponent": murray_exp,
            "murray_ratio": murray_ratio_rounded,
            "branch_count": 0,
            "channel_volume_cm3": 0.0,
            "wall_guard_mm": round(wall_guard_mm, 3),
        }

    # Exact Euclidean distance field: pad with False so flush bbox boundaries register as exterior faces.
    pad_in = np.pad(solid_mask, 1, mode="constant", constant_values=False)
    dist_in = distance_transform_edt(pad_in, sampling=(dx, dy, dz)).astype(np.float32)[1:-1, 1:-1, 1:-1]
    dist_out = distance_transform_edt(~solid_mask, sampling=(dx, dy, dz)).astype(np.float32)
    exact_sdf = (dist_out - dist_in).astype(np.float32)

    max_depth = float(np.max(dist_in))
    req_root_diam = float(getattr(spec.bionic, "vascular_root_mm", 4.0) or 4.0)
    req_r0 = max(0.6, 0.5 * req_root_diam)

    if max_depth > wall_guard_mm + 0.6:
        max_safe_r0 = max(0.6, max_depth - wall_guard_mm)
        r0 = min(req_r0, max_safe_r0)
    else:
        r0 = max(0.45 * v_eff, min(req_r0, 0.35 * max_depth))

    r1 = r0 * _MURRAY_RATIO
    r2 = r1 * _MURRAY_RATIO

    # Interior core points & exterior boundary surface points
    core_thresh = max(wall_guard_mm * 0.75, 0.30 * max_depth)
    core_mask = dist_in >= core_thresh
    if not np.any(core_mask):
        core_mask = solid_mask

    core_idx = np.argwhere(core_mask)
    core_pts = np.column_stack(
        [
            X[core_idx[:, 0], core_idx[:, 1], core_idx[:, 2]],
            Y[core_idx[:, 0], core_idx[:, 1], core_idx[:, 2]],
            Z[core_idx[:, 0], core_idx[:, 1], core_idx[:, 2]],
        ]
    ).astype(np.float64)
    core_depths = dist_in[core_idx[:, 0], core_idx[:, 1], core_idx[:, 2]].astype(np.float64)

    surface_mask = solid_mask & (dist_in <= max(v_eff * 1.6, 2.0))
    if not np.any(surface_mask):
        surface_mask = solid_mask
    surf_idx = np.argwhere(surface_mask)
    surf_pts = np.column_stack(
        [
            X[surf_idx[:, 0], surf_idx[:, 1], surf_idx[:, 2]],
            Y[surf_idx[:, 0], surf_idx[:, 1], surf_idx[:, 2]],
            Z[surf_idx[:, 0], surf_idx[:, 1], surf_idx[:, 2]],
        ]
    ).astype(np.float64)

    protected_holes: List[Tuple[np.ndarray, float]] = [
        (np.asarray(z.center, dtype=np.float64), float(z.hole_radius) + wall_guard_mm + r0)
        for z in spec.zones
        if z.shape == "cylinder" and float(z.hole_radius) > 0.2
    ]

    # 1. Anchor / root hub
    anchors = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
    if anchors:
        primary_anc = min(anchors, key=lambda a: (float(a.center[2]), float(a.center[0])))
        anc_hint = np.asarray(primary_anc.center, dtype=np.float64)
    else:
        i_low = int(np.argmin(core_pts[:, 2] + 0.15 * core_pts[:, 0]))
        anc_hint = core_pts[i_low].copy()

    p_root_in = _snap_to_deep_core(anc_hint, core_pts, core_depths, depth_weight=0.7)
    p_root_port = _find_surface_port(p_root_in, anc_hint, surf_pts, protected_holes)

    # 2. Upper / load hubs (at least 2 separated targets for Murray bifurcation)
    loads = [z for z in spec.zones if z.role == "load"]
    if len(loads) >= 2:
        raw_t1 = np.asarray(loads[0].center, dtype=np.float64)
        raw_t2 = np.asarray(loads[1].center, dtype=np.float64)
    elif len(loads) == 1:
        l_pt = np.asarray(loads[0].center, dtype=np.float64)
        span_xyz = np.ptp(core_pts, axis=0)
        trunk_dir = l_pt - p_root_in
        if np.linalg.norm(trunk_dir) < 1e-3:
            trunk_dir = np.array([0.0, 0.0, 1.0], dtype=np.float64)
        trunk_dir = trunk_dir / np.linalg.norm(trunk_dir)
        # Pick transverse spread direction perpendicular to trunk_dir along dominant body axis
        cand_axes = [np.eye(3)[i] for i in np.argsort(-span_xyz)]
        perp = None
        for ax in cand_axes:
            v = np.cross(trunk_dir, ax)
            if np.linalg.norm(v) > 0.2:
                perp = v / np.linalg.norm(v)
                break
        if perp is None:
            perp = np.array([1.0, 0.0, 0.0], dtype=np.float64)
        spread = max(float(loads[0].radius) * 0.7, 0.18 * float(np.max(span_xyz)), 3.0 * r1)
        raw_t1 = l_pt + perp * spread
        raw_t2 = l_pt - perp * spread
    else:
        span_xyz = np.ptp(core_pts, axis=0)
        main_ax = int(np.argmax(span_xyz))
        trans_ax = 0 if main_ax != 0 else 1
        top_thresh = np.percentile(core_pts[:, main_ax], 75.0)
        top_pts = core_pts[core_pts[:, main_ax] >= top_thresh]
        med_t = float(np.median(top_pts[:, trans_ax])) if len(top_pts) > 0 else 0.0
        left_pts = top_pts[top_pts[:, trans_ax] <= med_t]
        right_pts = top_pts[top_pts[:, trans_ax] >= med_t]
        raw_t1 = np.mean(left_pts, axis=0) if len(left_pts) > 0 else core_pts[int(np.argmax(core_pts[:, main_ax]))]
        raw_t2 = np.mean(right_pts, axis=0) if len(right_pts) > 0 else core_pts[int(np.argmax(core_pts[:, main_ax]))]

    p_b1 = _snap_to_deep_core(raw_t1, core_pts, core_depths, depth_weight=0.55)
    p_b2 = _snap_to_deep_core(raw_t2, core_pts, core_depths, depth_weight=0.55)

    # Ensure the two primary branches remain genuinely distinct
    if float(np.linalg.norm(p_b1 - p_b2)) < max(3.0, 2.2 * r1):
        span_xyz = np.ptp(core_pts, axis=0)
        trans_ax = int(np.argsort(-span_xyz)[1]) if len(span_xyz) >= 2 else 0
        offset = np.zeros(3, dtype=np.float64)
        offset[trans_ax] = max(4.0, 0.22 * float(span_xyz[trans_ax]))
        p_b1 = _snap_to_deep_core(p_b1 + offset, core_pts, core_depths, depth_weight=0.4)
        p_b2 = _snap_to_deep_core(p_b2 - offset, core_pts, core_depths, depth_weight=0.4)

    # 3. Interior medial branch junction
    upper_mid = 0.5 * (p_b1 + p_b2)
    junc_guess = 0.45 * p_root_in + 0.55 * upper_mid
    p_junction = _snap_to_deep_core(junc_guess, core_pts, core_depths, depth_weight=1.35)

    # 4. Port points at upper/load hubs (or interior-terminated if too close)
    p_b1_port = _find_surface_port(p_b1, raw_t1, surf_pts, protected_holes)
    p_b2_port = _find_surface_port(p_b2, raw_t2, surf_pts, protected_holes)

    # 5. Build smooth Murray bifurcating SDF segments
    smooth_k = max(0.8, 0.70 * r0)
    trunk_pts = [p_root_port] + _route_medial_polyline(p_root_in, p_junction, core_pts, core_depths)
    trunk_radii = [r0 for _ in trunk_pts]
    channel_sdf = _capsule_polyline_sdf(X, Y, Z, trunk_pts, trunk_radii)
    branch_count = 1

    primary_targets = [
        (p_b1, p_b1_port, raw_t1),
        (p_b2, p_b2_port, raw_t2),
    ]
    port_centers: List[np.ndarray] = [p_root_port]

    use_secondary = (r2 >= max(0.75, 0.70 * v_eff)) and (
        min(float(np.linalg.norm(p_b1 - p_junction)), float(np.linalg.norm(p_b2 - p_junction))) >= max(10.0, 4.5 * r0)
    )

    for p_branch_end, p_branch_port, raw_hint in primary_targets:
        if use_secondary:
            # Bifurcate at 62% along the primary branch into two secondary Murray branches
            p_sub_junc = _snap_to_deep_core(
                0.38 * p_junction + 0.62 * p_branch_end, core_pts, core_depths, depth_weight=0.9
            )
            br_pts = _route_medial_polyline(p_junction, p_sub_junc, core_pts, core_depths)
            br_sdf = _capsule_polyline_sdf(X, Y, Z, br_pts, [r1 for _ in br_pts])
            channel_sdf = _smooth_union(channel_sdf, br_sdf, k=smooth_k)
            branch_count += 1

            b_vec = p_sub_junc - p_junction
            b_norm = np.linalg.norm(b_vec)
            b_dir = (b_vec / b_norm) if b_norm > 1e-4 else np.array([0.0, 0.0, 1.0], dtype=np.float64)
            ref_up = np.array([0.0, 1.0, 0.0], dtype=np.float64) if abs(b_dir[1]) < 0.85 else np.array([1.0, 0.0, 0.0], dtype=np.float64)
            side = np.cross(b_dir, ref_up)
            side = side / max(float(np.linalg.norm(side)), 1e-6)
            sub_spread = max(3.5, 2.5 * r1)
            for sgn in (1.0, -1.0):
                sub_target = _snap_to_deep_core(
                    p_branch_end + sgn * side * sub_spread, core_pts, core_depths, depth_weight=0.5
                )
                sub_port = _find_surface_port(sub_target, raw_hint + sgn * side * sub_spread, surf_pts, protected_holes)
                sub_pts = [p_sub_junc, sub_target, sub_port]
                sub_sdf = _capsule_polyline_sdf(X, Y, Z, sub_pts, [r2, r2, r2])
                channel_sdf = _smooth_union(channel_sdf, sub_sdf, k=max(0.6, 0.7 * r1))
                branch_count += 1
                port_centers.append(sub_port)
        else:
            br_pts = _route_medial_polyline(p_junction, p_branch_end, core_pts, core_depths) + [p_branch_port]
            br_sdf = _capsule_polyline_sdf(X, Y, Z, br_pts, [r1 for _ in br_pts])
            channel_sdf = _smooth_union(channel_sdf, br_sdf, k=smooth_k)
            branch_count += 1
            port_centers.append(p_branch_port)

    # 6. Keep outer cortical wall strictly intact (>= wall_guard_mm) everywhere except near ports
    port_gate_r = max(2.4 * r0, 2.5 * v_eff, 4.0)
    d_ports = np.full_like(X, 1e6, dtype=np.float32)
    for pc in port_centers:
        dp = np.sqrt(
            (X - np.float32(pc[0])) ** 2
            + (Y - np.float32(pc[1])) ** 2
            + (Z - np.float32(pc[2])) ** 2
        )
        d_ports = np.minimum(d_ports, dp)

    port_open_weight = np.clip(1.0 - d_ports / np.float32(port_gate_r), 0.0, 1.0)
    local_wall_guard = (
        np.float32(wall_guard_mm) * (1.0 - port_open_weight)
        - np.float32(0.5 * v_eff) * port_open_weight
    )
    guarded_channel_sdf = np.maximum(channel_sdf, exact_sdf + local_wall_guard).astype(np.float32)

    # Subtract vascular tree cleanly from base_sdf
    carved_sdf = np.maximum(np.asarray(base_sdf, dtype=np.float32), -guarded_channel_sdf).astype(np.float32)

    newly_carved = solid_mask & (carved_sdf >= 0.0)
    channel_vol_cm3 = float(np.sum(newly_carved)) * dx * dy * dz / 1000.0

    vascular_report: Dict[str, Any] = {
        "enabled": True,
        "trunk_radius_mm": round(float(r0), 4),
        "branch_radius_mm": round(float(r1), 4),
        "secondary_radius_mm": round(float(r2), 4) if use_secondary else None,
        "murray_exponent": murray_exp,
        "murray_ratio": round(float(r1 / max(r0, 1e-9)), 4),
        "branch_count": int(branch_count),
        "channel_volume_cm3": round(channel_vol_cm3, 4),
        "wall_guard_mm": round(float(wall_guard_mm), 3),
        "port_count": len(port_centers),
        "ports_mm": [[round(float(c), 2) for c in pc] for pc in port_centers],
    }
    return carved_sdf, vascular_report

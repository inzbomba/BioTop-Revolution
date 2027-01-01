"""Formwork & Casting Shell Geometry Engine (Struktury Szalunkowe / Zalewowe).

Implements 4 manufacturing strategies for pourable materials (PU foams, resins, concrete, composites):
1. stay_in_place  -- permanent composite outer shell + inner grip ribs + pour funnel + air vents + rebar channels
2. peel_away      -- thin sacrificial shell with external V-groove break-away seam along parting plane
3. removable_mold -- 2-part contoured or block split mold with alignment keys, sprue, vents & ZIP export
4. open_top       -- single-piece open-top casting mold with demolding undercut report & ZIP export
5. modular_mold   -- multi-piece self-locking mold (sectors + core plugs + keystone collar), opt-in,
                     see `biotopo.engine.modular_mold` and `build_casting_mold` (D9)
"""

from __future__ import annotations

import json
import logging
import math
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

import manifold3d as mf
import numpy as np
import trimesh
from scipy.ndimage import distance_transform_edt, maximum_filter
from skimage.measure import marching_cubes

from biotopo.both_words import Both, english_name
from biotopo.engine.precision import (
    _filter_significant_components,
    manifold_to_trimesh,
    trimesh_to_manifold,
)
from biotopo.formwork_materials import (
    SHELL_HDT_C,
    compute_composite_fill_properties,
    compute_recommended_wall_mm,
    get_fill_material,
    get_reinforcement,
)
from biotopo.materials import get_material
from biotopo.models import BionicSpec, resolve_effective_pour_port_mm


INSTRUCTION_EN = "casting_instructions.txt"                             # beside the Polish instrukcja_zalewania.txt


def compute_exact_euclidean_sdf(
    sdf: np.ndarray,
    dx: float,
    dy: float,
    dz: float,
) -> np.ndarray:
    """Convert an arbitrary implicit field into an exact Euclidean signed distance field [mm]."""
    inside = sdf < 0.0
    if not np.any(inside) or np.all(inside):
        return np.asarray(sdf, dtype=np.float32)
    spacing = (float(dx), float(dy), float(dz))
    dist_out = distance_transform_edt(~inside, sampling=spacing).astype(np.float32)
    dist_in = distance_transform_edt(inside, sampling=spacing).astype(np.float32)
    return dist_out - dist_in


def _axis_vec(pour_axis: str) -> np.ndarray:
    mapping = {
        "+z": np.array([0.0, 0.0, 1.0], dtype=np.float64),
        "-z": np.array([0.0, 0.0, -1.0], dtype=np.float64),
        "+x": np.array([1.0, 0.0, 0.0], dtype=np.float64),
        "-x": np.array([-1.0, 0.0, 0.0], dtype=np.float64),
        "+y": np.array([0.0, 1.0, 0.0], dtype=np.float64),
        "-y": np.array([0.0, -1.0, 0.0], dtype=np.float64),
    }
    return mapping.get(pour_axis, mapping["+z"])


def _orient_from_plus_z(man: mf.Manifold, pour_axis: str) -> mf.Manifold:
    """Rotate a +Z-oriented manifold so its +Z axis points along `pour_axis`."""
    if pour_axis == "+z":
        return man
    if pour_axis == "-z":
        return man.rotate([180.0, 0.0, 0.0])
    if pour_axis == "+x":
        return man.rotate([0.0, 90.0, 0.0])
    if pour_axis == "-x":
        return man.rotate([0.0, -90.0, 0.0])
    if pour_axis == "+y":
        return man.rotate([-90.0, 0.0, 0.0])
    if pour_axis == "-y":
        return man.rotate([90.0, 0.0, 0.0])
    return man


def _orient_z_to_unit_dir(man: mf.Manifold, direction: np.ndarray) -> mf.Manifold:
    """Rotate a +Z-aligned manifold to align with an arbitrary 3D unit vector."""
    d = np.asarray(direction, dtype=np.float64)
    n = float(np.linalg.norm(d))
    if n < 1e-8:
        return man
    d /= n
    z_axis = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    dot = float(np.clip(np.dot(z_axis, d), -1.0, 1.0))
    if dot > 0.9999:
        return man
    if dot < -0.9999:
        return man.rotate([180.0, 0.0, 0.0])

    # Rodrigues rotation matrix R rotating z_axis -> d, passed to manifold3d 4x3 affine transform
    v = np.cross(z_axis, d)
    s = float(np.linalg.norm(v))
    vx = np.array(
        [
            [0.0, -v[2], v[1]],
            [v[2], 0.0, -v[0]],
            [-v[1], v[0], 0.0],
        ],
        dtype=np.float64,
    )
    rot = np.eye(3, dtype=np.float64) + vx + (vx @ vx) * ((1.0 - dot) / max(s * s, 1e-12))
    mat_4x3 = [
        [float(rot[0, 0]), float(rot[0, 1]), float(rot[0, 2]), 0.0],
        [float(rot[1, 0]), float(rot[1, 1]), float(rot[1, 2]), 0.0],
        [float(rot[2, 0]), float(rot[2, 1]), float(rot[2, 2]), 0.0],
    ]
    return man.transform(mat_4x3)


def _find_pour_and_vent_points(
    cavity_mask: np.ndarray,
    cavity_depth: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    pour_axis: str,
    num_vents: int,
) -> Tuple[Optional[Tuple[float, float, float]], List[Tuple[float, float, float]]]:
    """Select optimal primary pour port apex and spaced air vent points inside the cavity."""
    idx = np.argwhere(cavity_mask)
    if len(idx) == 0:
        return None, []

    pts = np.column_stack(
        [
            X[idx[:, 0], idx[:, 1], idx[:, 2]],
            Y[idx[:, 0], idx[:, 1], idx[:, 2]],
            Z[idx[:, 0], idx[:, 1], idx[:, 2]],
        ]
    ).astype(np.float64)
    depths = cavity_depth[idx[:, 0], idx[:, 1], idx[:, 2]].astype(np.float64)

    ax = _axis_vec(pour_axis)
    proj = pts @ ax
    max_proj = float(np.max(proj))
    min_proj = float(np.min(proj))
    span = max(1.0, max_proj - min_proj)

    # Primary pour port: highest region centered over thick cavity crown so funnel sits squarely
    top_band = proj >= (max_proj - max(4.5, 0.12 * span))
    cand_pts = pts[top_band]
    cand_depths = depths[top_band]
    cand_proj = proj[top_band]
    max_d = float(np.max(cand_depths)) if len(cand_depths) > 0 else 0.0
    deep_mask = cand_depths >= (0.60 * max_d)
    if np.any(deep_mask):
        cand_pts = cand_pts[deep_mask]
        cand_depths = cand_depths[deep_mask]
        cand_proj = cand_proj[deep_mask]
    score = cand_proj + 1.8 * cand_depths
    best_i = int(np.argmax(score))
    pour_pt = (float(cand_pts[best_i, 0]), float(cand_pts[best_i, 1]), float(cand_pts[best_i, 2]))

    vents: List[Tuple[float, float, float]] = []
    if num_vents <= 0:
        return pour_pt, vents

    # Secondary vent points: prioritize local ceiling pockets across the cavity + top 40% projection
    valid_cavity = cavity_mask & (cavity_depth >= 0.6)
    proj_grid = np.where(valid_cavity, X * ax[0] + Y * ax[1] + Z * ax[2], -1e9)
    local_peaks_mask = valid_cavity & (proj_grid >= maximum_filter(proj_grid, size=7) - 1e-4)
    peak_idx = np.argwhere(local_peaks_mask)
    chosen = [np.array(pour_pt, dtype=np.float64)]
    min_sep = max(10.0, min(22.0, 0.12 * span))
    target_vents = min(24, max(int(num_vents), len(peak_idx)))

    if len(peak_idx) > 0:
        p_pts = np.column_stack(
            [
                X[peak_idx[:, 0], peak_idx[:, 1], peak_idx[:, 2]],
                Y[peak_idx[:, 0], peak_idx[:, 1], peak_idx[:, 2]],
                Z[peak_idx[:, 0], peak_idx[:, 1], peak_idx[:, 2]],
            ]
        ).astype(np.float64)
        p_proj = p_pts @ ax
        p_depths = cavity_depth[peak_idx[:, 0], peak_idx[:, 1], peak_idx[:, 2]].astype(np.float64)
        p_order = np.argsort(-(p_proj + 0.35 * p_depths))
        for oi in p_order:
            p = p_pts[oi]
            if all(float(np.linalg.norm(p - c)) >= min_sep for c in chosen):
                vents.append((float(p[0]), float(p[1]), float(p[2])))
                chosen.append(p)
                if len(vents) >= target_vents:
                    break

    if len(vents) < num_vents:
        vent_band = proj >= (max_proj - 0.40 * span)
        v_pts = pts[vent_band]
        v_proj = proj[vent_band]
        v_depths = depths[vent_band]
        order = np.argsort(-(v_proj + 0.35 * v_depths))

        for sep in (min_sep, min_sep * 0.55):
            if len(vents) >= num_vents:
                break
            for oi in order:
                p = v_pts[oi]
                if all(float(np.linalg.norm(p - c)) >= sep for c in chosen):
                    vents.append((float(p[0]), float(p[1]), float(p[2])))
                    chosen.append(p)
                    if len(vents) >= num_vents:
                        break

    return pour_pt, vents


def apply_formwork_shell_sdf(
    spec: BionicSpec,
    sdf: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    voxel_mm: float,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Hollow the solid/optimized SDF into a watertight formwork shell (stay_in_place or peel_away)."""
    fw = spec.bionic.formwork
    dx = float(xs[1] - xs[0])
    dy = float(ys[1] - ys[0])
    dz = float(zs[1] - zs[0])

    exact_sdf = compute_exact_euclidean_sdf(sdf, dx, dy, dz)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")

    solid_mask = exact_sdf < 0.0
    ax = _axis_vec(fw.pour_axis)
    if np.any(solid_mask):
        proj_solid = X[solid_mask] * ax[0] + Y[solid_mask] * ax[1] + Z[solid_mask] * ax[2]
        part_height_mm = float(np.max(proj_solid) - np.min(proj_solid))
    else:
        part_height_mm = float(spec.bounding_box_mm[2])

    rec_wall_mm, peak_kpa = compute_recommended_wall_mm(spec, part_height_mm, voxel_mm)
    req_wall = max(float(fw.wall_mm), rec_wall_mm) if fw.auto_wall_thickness else float(fw.wall_mm)
    effective_wall_mm = max(float(voxel_mm) * 1.55, req_wall)

    if fw.dimension_reference == "inner":
        outer_sdf = (exact_sdf - effective_wall_mm).astype(np.float32)
        cavity_sdf = exact_sdf.astype(np.float32)
    else:
        outer_sdf = exact_sdf.astype(np.float32)
        # Ensure thin parts still leave a meaningful internal cavity where possible
        max_depth = max(0.0, -float(np.min(exact_sdf)))
        if max_depth > effective_wall_mm * 1.15:
            cavity_sdf = (exact_sdf + effective_wall_mm).astype(np.float32)
        elif max_depth > voxel_mm * 2.4:
            effective_wall_mm = max(float(voxel_mm) * 1.25, max_depth * 0.48)
            cavity_sdf = (exact_sdf + effective_wall_mm).astype(np.float32)
        else:
            cavity_sdf = (exact_sdf + effective_wall_mm).astype(np.float32)

    # Optional mechanical interlock ribs inside stay_in_place shell
    if fw.mode == "stay_in_place" and fw.inner_grip:
        rib_period = max(10.0, effective_wall_mm * 4.5)
        rib_wave = np.sin(2.0 * np.pi * Z / rib_period) * np.cos(
            2.0 * np.pi * (X + Y) / (rib_period * 1.35)
        )
        grip_amp = min(0.55, 0.20 * effective_wall_mm)
        cavity_sdf = (cavity_sdf + grip_amp * rib_wave).astype(np.float32)

    shell_sdf = np.maximum(outer_sdf, -cavity_sdf)

    # Keep solid sleeves around anchor / load / ground_contact bolt holes so fill cannot leak out
    for z in spec.zones:
        if z.role in ("anchor", "load", "ground_contact") and z.shape == "cylinder" and z.hole_radius > 0.2:
            cx, cy, cz = float(z.center[0]), float(z.center[1]), float(z.center[2])
            if z.axis == "x":
                d_ax = np.sqrt((Y - cy) ** 2 + (Z - cz) ** 2)
                d_len = np.abs(X - cx) - float(z.height) * 0.55
            elif z.axis == "y":
                d_ax = np.sqrt((X - cx) ** 2 + (Z - cz) ** 2)
                d_len = np.abs(Y - cy) - float(z.height) * 0.55
            else:
                d_ax = np.sqrt((X - cx) ** 2 + (Y - cy) ** 2)
                d_len = np.abs(Z - cz) - float(z.height) * 0.55
            sleeve_r = float(z.hole_radius) + effective_wall_mm * 1.2
            sleeve_cyl = np.maximum(d_ax - sleeve_r, d_len)
            sleeve_sdf = np.maximum(outer_sdf, sleeve_cyl)
            shell_sdf = np.minimum(shell_sdf, sleeve_sdf)

    # Optional open-cell 3-axis anti-bulge internal ties inside the cavity
    if fw.internal_ties:
        spacing = max(20.0, effective_wall_mm * 8.0)
        tie_r = max(float(voxel_mm) * 1.15, 0.55 * effective_wall_mm)
        px = np.mod(X + 0.5 * spacing, spacing) - 0.5 * spacing
        py = np.mod(Y + 0.5 * spacing, spacing) - 0.5 * spacing
        pz = np.mod(Z + 0.5 * spacing, spacing) - 0.5 * spacing
        d_x = np.sqrt(py ** 2 + pz ** 2) - tie_r
        d_y = np.sqrt(px ** 2 + pz ** 2) - tie_r
        d_z = np.sqrt(px ** 2 + py ** 2) - tie_r
        lattice_sdf = np.minimum(d_x, np.minimum(d_y, d_z))
        ties_in_cavity = np.maximum(lattice_sdf, cavity_sdf)
        shell_sdf = np.minimum(shell_sdf, ties_in_cavity)

    # Peel-away external V-groove break-away seam along vertical parting plane
    if fw.mode == "peel_away":
        span_x = float(xs[-1] - xs[0])
        span_y = float(ys[-1] - ys[0])
        groove_depth = max(float(voxel_mm) * 0.85, 0.42 * effective_wall_mm)
        if span_x >= span_y:
            c_plane = 0.5 * float(xs[0] + xs[-1]) if not np.any(solid_mask) else float(np.mean(Y[solid_mask]))
            d_plane = np.abs(Y - c_plane)
        else:
            c_plane = 0.5 * float(ys[0] + ys[-1]) if not np.any(solid_mask) else float(np.mean(X[solid_mask]))
            d_plane = np.abs(X - c_plane)
        groove_half_w = max(float(voxel_mm) * 0.9, 0.45 * effective_wall_mm)
        groove_cut = np.maximum(
            -(outer_sdf + groove_depth),
            d_plane - np.maximum(0.15, groove_half_w + outer_sdf),
        )
        shell_sdf = np.maximum(shell_sdf, -groove_cut)

    cavity_mask = cavity_sdf < 0.0
    voxel_vol = dx * dy * dz
    cavity_volume_mm3 = float(np.sum(cavity_mask) * voxel_vol)
    shell_volume_mm3 = float(np.sum(shell_sdf < 0.0) * voxel_vol)
    min_cavity_span_mm = (
        round(2.0 * abs(float(np.min(cavity_sdf))), 2) if np.any(cavity_mask) else 0.0
    )

    pour_pt, vent_pts = _find_pour_and_vent_points(
        cavity_mask, -cavity_sdf, X, Y, Z, fw.pour_axis, int(fw.num_vents)
    )

    outer_mask = outer_sdf < 0.0
    if np.any(outer_mask):
        proj_outer = X[outer_mask] * ax[0] + Y[outer_mask] * ax[1] + Z[outer_mask] * ax[2]
        outer_max_proj = float(np.max(proj_outer))
        outer_min_proj = float(np.min(proj_outer))
    else:
        outer_max_proj = 0.5 * part_height_mm
        outer_min_proj = -0.5 * part_height_mm

    ctx: Dict[str, Any] = {
        "effective_wall_mm": round(effective_wall_mm, 2),
        "recommended_wall_mm": rec_wall_mm,
        "peak_pressure_kpa": peak_kpa,
        "part_height_mm": part_height_mm,
        "cavity_volume_mm3": cavity_volume_mm3,
        "shell_volume_mm3": shell_volume_mm3,
        "min_cavity_span_mm": min_cavity_span_mm,
        "pour_pt": pour_pt,
        "vent_pts": vent_pts,
        "outer_max_proj": outer_max_proj,
        "outer_min_proj": outer_min_proj,
    }
    return shell_sdf, ctx


def _compute_rebar_chords(
    spec: BionicSpec,
    bbox: Tuple[float, float, float, float, float, float],
) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Determine 1-2 straight through-channel chords for continuous CFRP/GFRP/steel rods."""
    anchors = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
    loads = [z for z in spec.zones if z.role == "load"]

    chords: List[Tuple[np.ndarray, np.ndarray]] = []
    if anchors and loads:
        load_pts = [np.asarray(l.center, dtype=np.float64) for l in loads]
        l_mean = np.mean(load_pts, axis=0)
        if len(anchors) >= 2:
            # Sort anchors by distance from anchor centroid to pick two outer chords (e.g. top & bottom flange)
            anc_sorted = sorted(anchors, key=lambda a: float(a.center[2]), reverse=True)
            chords.append((np.asarray(anc_sorted[0].center, dtype=np.float64), l_mean))
            if float(np.linalg.norm(np.asarray(anc_sorted[-1].center) - np.asarray(anc_sorted[0].center))) > 8.0:
                chords.append((np.asarray(anc_sorted[-1].center, dtype=np.float64), l_mean))
        else:
            chords.append((np.asarray(anchors[0].center, dtype=np.float64), l_mean))
    else:
        xmin, ymin, zmin, xmax, ymax, zmax = bbox
        cx, cy, cz = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax), 0.5 * (zmin + zmax)
        spans = [xmax - xmin, ymax - ymin, zmax - zmin]
        longest = int(np.argmax(spans))
        p0 = np.array([cx, cy, cz], dtype=np.float64)
        p1 = np.array([cx, cy, cz], dtype=np.float64)
        if longest == 0:
            p0[0], p1[0] = xmin, xmax
        elif longest == 1:
            p0[1], p1[1] = ymin, ymax
        else:
            p0[2], p1[2] = zmin, zmax
        chords.append((p0, p1))
    return chords


def _cut_port_cylinder(
    start_pt: np.ndarray,
    axis_vec: np.ndarray,
    pour_axis: str,
    radius: float,
    inward_depth: float,
    outward_reach: float,
) -> mf.Manifold:
    total_len = max(4.0, inward_depth + outward_reach)
    cyl = mf.Manifold.cylinder(total_len, radius, radius, 48, center=False)
    cyl = _orient_from_plus_z(cyl, pour_axis)
    origin = start_pt - axis_vec * inward_depth
    return cyl.translate([float(origin[0]), float(origin[1]), float(origin[2])])


def _fallback_resolve_flow_safe_formwork_ports(fw: Any) -> Tuple[float, float, bool, str]:
    """Fallback rheology-safe port resolver if `resolve_flow_safe_formwork_ports` is absent."""
    eff_pour = float(resolve_effective_pour_port_mm(fw))
    eff_vent = float(getattr(fw, "vent_hole_mm", 4.0))
    comp = compute_composite_fill_properties(
        fw.fill_material, fw.reinforcement, fw.reinforcement_pct
    )
    rec_pour = float(comp["recommended_pour_mm"])
    rec_vent = float(comp["recommended_vent_mm"])
    flow_ok = eff_pour >= rec_pour * 0.78
    adj_note = ""
    if bool(getattr(fw, "auto_adjust_ports_for_flow", True)):
        target_pour = max(eff_pour, round(rec_pour * 0.85, 1)) if not flow_ok else eff_pour
        target_vent = max(eff_vent, round(rec_vent * 0.85, 1))
        if target_pour > eff_pour + 1e-6 or target_vent > eff_vent + 1e-6:
            adj_note = Both(
                f"Automatycznie dostosowano porty pod reologię {fw.fill_material}: "
                f"wlew Ø{eff_pour:.1f}→Ø{target_pour:.1f} mm, odpowietrznik Ø{eff_vent:.1f}→Ø{target_vent:.1f} mm.",
                f"The ports were adjusted automatically to the flow of {fw.fill_material}: "
                f"pouring hole Ø{eff_pour:.1f}→Ø{target_pour:.1f} mm, vent Ø{eff_vent:.1f}→Ø{target_vent:.1f} mm.",
            )
            eff_pour = target_pour
            eff_vent = target_vent
            flow_ok = eff_pour >= rec_pour * 0.78
    return round(eff_pour, 2), round(eff_vent, 2), bool(flow_ok), adj_note


def apply_formwork_brep_finish(
    mesh: trimesh.Trimesh,
    spec: BionicSpec,
    ctx: Dict[str, Any],
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """Cut exact pour ports, attach conical pour funnel, air vents, and optional rebar channels."""
    fw = spec.bionic.formwork
    reinf = get_reinforcement(fw.reinforcement)
    wall_mm = float(ctx.get("effective_wall_mm", fw.wall_mm))

    try:
        from biotopo.formwork_materials import resolve_flow_safe_formwork_ports

        eff_pour_mm, eff_vent_mm, flow_ok, adj_note = resolve_flow_safe_formwork_ports(fw)
    except ImportError:
        eff_pour_mm, eff_vent_mm, flow_ok, adj_note = _fallback_resolve_flow_safe_formwork_ports(fw)

    stats: Dict[str, Any] = {
        "pour_ports_count": 0,
        "vents_count": 0,
        "rebar_channels_count": 0,
        "effective_pour_port_mm": round(float(eff_pour_mm), 2),
        "effective_vent_hole_mm": round(float(eff_vent_mm), 2),
        "flow_safe_ports_ok": bool(flow_ok),
        "brep_warnings": [],
    }
    if adj_note:
        stats["brep_warnings"].append(adj_note)

    man = trimesh_to_manifold(mesh)
    if man is None:
        stats["brep_warnings"].append(Both(
            "Nie udało się przekonwertować powłoki do B-Rep (pominięto porty B-Rep).",
                "The shell could not be converted to B-Rep (the B-Rep ports were left out)."))
        return mesh, stats

    bbox = man.bounding_box()
    xmin, ymin, zmin, xmax, ymax, zmax = [float(v) for v in bbox]
    ax = _axis_vec(fw.pour_axis)

    pour_pt_raw = ctx.get("pour_pt")
    if pour_pt_raw is None:
        cx, cy, cz = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax), 0.5 * (zmin + zmax)
        pour_pt = np.array([cx, cy, cz], dtype=np.float64)
    else:
        pour_pt = np.asarray(pour_pt_raw, dtype=np.float64)

    # Project bounding box extent along pour_axis to know where exterior starts
    corners = np.array(
        [
            [x, y, z]
            for x in (xmin, xmax)
            for y in (ymin, ymax)
            for z in (zmin, zmax)
        ],
        dtype=np.float64,
    )
    max_ext_proj = float(np.max(corners @ ax))

    pour_r = max(2.0, float(eff_pour_mm) * 0.5)
    inward = max(wall_mm * 2.4, 5.0)
    outward = max(12.0, (max_ext_proj - float(np.dot(pour_pt, ax))) + 18.0)

    # 1. Optional conical pour funnel collar placed just outside the shell skin along pour_axis
    if fw.add_pour_funnel:
        try:
            funnel_h = min(18.0, max(8.0, pour_r * 1.25))
            r_bot_out = pour_r + max(1.6, wall_mm)
            r_top_out = pour_r * 1.7 + max(1.6, wall_mm)
            # Overlap cleanly into outer shell skin so union is watertight even on curved crowns
            surface_proj = float(ctx.get("outer_max_proj", float(np.dot(pour_pt, ax))))
            overlap = max(3.5, wall_mm * 1.35)
            base_pt = pour_pt + ax * ((surface_proj - float(np.dot(pour_pt, ax))) - overlap)

            funnel_out = mf.Manifold.cylinder(funnel_h + overlap, r_bot_out, r_top_out, 48, center=False)
            funnel_out = _orient_from_plus_z(funnel_out, fw.pour_axis).translate(
                [float(base_pt[0]), float(base_pt[1]), float(base_pt[2])]
            )
            funnel_bore = mf.Manifold.cylinder(funnel_h + overlap + 4.0, pour_r, pour_r * 1.7, 48, center=False)
            funnel_bore = _orient_from_plus_z(funnel_bore, fw.pour_axis).translate(
                [float(base_pt[0] - ax[0] * 1.0), float(base_pt[1] - ax[1] * 1.0), float(base_pt[2] - ax[2] * 1.0)]
            )
            cand = (man + funnel_out) - funnel_bore
            if cand.status() == mf.Error.NoError and not cand.is_empty():
                man = cand
        except Exception as exc:
            stats["brep_warnings"].append(Both(
                f"Lejek wlewowy ostrzeżenie: {exc}",
                f"Pouring funnel, warning: {exc}"))

    # 2. Primary pour port bore
    cut_solids: List[mf.Manifold] = []
    try:
        pour_cyl = _cut_port_cylinder(pour_pt, ax, fw.pour_axis, pour_r, inward, outward)
        cut_solids.append(pour_cyl)
        stats["pour_ports_count"] = 1
    except Exception as exc:
        stats["brep_warnings"].append(Both(
                f"Otwór wlewowy ostrzeżenie: {exc}",
                f"Pouring hole, warning: {exc}"))

    # 3. Secondary air vents
    vent_r = max(0.75, float(eff_vent_mm) * 0.5)
    for vp in ctx.get("vent_pts", []):
        vp_arr = np.asarray(vp, dtype=np.float64)
        v_out = max(10.0, (max_ext_proj - float(np.dot(vp_arr, ax))) + 14.0)
        try:
            v_cyl = _cut_port_cylinder(vp_arr, ax, fw.pour_axis, vent_r, inward, v_out)
            cut_solids.append(v_cyl)
            stats["vents_count"] += 1
        except Exception:
            logger.warning("Failed to build formwork vent cylinder", exc_info=True)

    # 4. Continuous rebar / CFRP rod channels
    want_rebar = bool(fw.rebar_channels or reinf.needs_rebar_channels)
    if want_rebar:
        rebar_r = max(1.0, float(fw.rebar_diameter_mm) * 0.5)
        chords = _compute_rebar_chords(spec, (xmin, ymin, zmin, xmax, ymax, zmax))
        for p0, p1 in chords:
            vec = p1 - p0
            length = float(np.linalg.norm(vec))
            if length < 4.0:
                continue
            u = vec / length
            pad = 16.0
            cyl = mf.Manifold.cylinder(length + 2.0 * pad, rebar_r, rebar_r, 32, center=False)
            cyl = _orient_z_to_unit_dir(cyl, u)
            start = p0 - u * pad
            cyl = cyl.translate([float(start[0]), float(start[1]), float(start[2])])
            cut_solids.append(cyl)
            stats["rebar_channels_count"] += 1

    if cut_solids:
        try:
            cand = man - mf.Manifold.batch_boolean(cut_solids, mf.OpType.Add)
            if cand.status() == mf.Error.NoError and not cand.is_empty():
                man = cand
        except Exception as exc:
            stats["brep_warnings"].append(Both(
                f"B-Rep otwory szalunkowe: {exc}",
                f"B-Rep holes of the mould: {exc}"))

    man = _filter_significant_components(man)
    if man.status() == mf.Error.NoError and not man.is_empty():
        out_tm = manifold_to_trimesh(man)
        return out_tm, stats
    return mesh, stats


def _comes_out(removable: bool, undercut_cm2: float, draft_deg: float) -> Dict[str, str]:
    """Does the casting come out of the mould, said in both languages."""
    if undercut_cm2 <= 0.0:
        return {"verdict_pl": "forma wyjmowalna (brak podcięć)", "verdict_en": "the mould comes off (no undercuts)"}
    if removable:
        return {"verdict_pl": f"forma wyjmowalna przy pochyleniu ≥ {draft_deg:.1f}°", "verdict_en": f"the mould comes off with a draft of ≥ {draft_deg:.1f}°"}
    return {"verdict_pl": f"forma tracona (podcięcia {undercut_cm2:.1f} cm²)", "verdict_en": f"the mould is lost (undercuts {undercut_cm2:.1f} cm²)"}


def compute_demolding_undercut_report(
    part_mesh: trimesh.Trimesh,
    pull_axis: str = "+z",
) -> Dict[str, Any]:
    """Analyze cast part faces against rigid-mold pull direction to detect true demolding undercuts."""
    if len(part_mesh.faces) == 0 or len(part_mesh.vertices) == 0:
        return {
            "pull_axis": str(pull_axis),
            "total_area_cm2": 0.0,
            "undercut_area_cm2": 0.0,
            "undercut_pct": 0.0,
            "max_undercut_angle_deg": 0.0,
            "required_draft_deg": 0.0,
            "removable": True,
            **_comes_out(True, 0.0, 0.0),
        }

    u = _axis_vec(pull_axis)
    centers = np.asarray(part_mesh.triangles_center, dtype=np.float64)
    areas = np.asarray(part_mesh.area_faces, dtype=np.float64)
    normals = np.asarray(part_mesh.face_normals, dtype=np.float64)
    if part_mesh.is_watertight and float(part_mesh.volume) < 0.0:
        normals = -normals

    proj = centers @ u
    min_proj = float(np.min(proj))
    max_proj = float(np.max(proj))
    span = max(1.0, max_proj - min_proj)
    non_base = proj > (min_proj + max(0.8, 0.02 * span))

    dots = normals @ u
    undercut_mask = non_base & (dots < -0.0175)

    total_area_mm2 = max(1e-6, float(np.sum(areas)))
    undercut_area_mm2 = float(np.sum(areas[undercut_mask])) if np.any(undercut_mask) else 0.0
    undercut_area_cm2 = round(undercut_area_mm2 / 100.0, 2)
    undercut_pct = round(100.0 * undercut_area_mm2 / total_area_mm2, 2)

    if undercut_area_cm2 <= 0.0:
        max_undercut_angle_deg = 0.0
        required_draft_deg = 0.0
        removable = True
    else:
        angles_deg = np.degrees(np.arcsin(np.clip(-dots[undercut_mask], 0.0, 1.0)))
        max_undercut_angle_deg = round(float(np.max(angles_deg)), 2)
        required_draft_deg = round(max_undercut_angle_deg + 1.0, 1)
        removable = max_undercut_angle_deg <= 5.0 and undercut_pct <= 5.0

    return {
        "pull_axis": str(pull_axis),
        "total_area_cm2": round(total_area_mm2 / 100.0, 2),
        "undercut_area_cm2": undercut_area_cm2,
        "undercut_pct": undercut_pct,
        "max_undercut_angle_deg": max_undercut_angle_deg,
        "required_draft_deg": required_draft_deg,
        "removable": removable,
        **_comes_out(removable, undercut_area_cm2, required_draft_deg),
    }


def build_removable_mold(
    part_mesh: trimesh.Trimesh,
    exact_sdf: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    spec: BionicSpec,
    output_dir: Path,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """Build a 2-part split mold around `part_mesh` with sprue, vents, alignment keys & ZIP archive."""
    fw = spec.bionic.formwork
    mw = max(3.0, float(fw.mold_wall_mm))
    clr = max(0.0, float(fw.parting_clearance_mm))

    try:
        from biotopo.formwork_materials import resolve_flow_safe_formwork_ports

        eff_pour_mm, eff_vent_mm, flow_ok, adj_note = resolve_flow_safe_formwork_ports(fw)
    except ImportError:
        eff_pour_mm, eff_vent_mm, flow_ok, adj_note = _fallback_resolve_flow_safe_formwork_ports(fw)

    stats: Dict[str, Any] = {
        "pour_ports_count": 0,
        "vents_count": 0,
        "rebar_channels_count": 0,
        "mold_parts_count": 2,
        "mold_zip_available": False,
        "part_volume_mm3": 0.0,
        "mold_volume_mm3": 0.0,
        "effective_pour_port_mm": round(float(eff_pour_mm), 2),
        "effective_vent_hole_mm": round(float(eff_vent_mm), 2),
        "flow_safe_ports_ok": bool(flow_ok),
        "brep_warnings": [],
    }
    if adj_note:
        stats["brep_warnings"].append(adj_note)

    part_man = trimesh_to_manifold(part_mesh)
    if part_man is None:
        stats["brep_warnings"].append(Both(
            "Konwersja detalu do B-Rep nie powiodła się — zwrócono model referencyjny.",
            "The body could not be converted to B-Rep, so the reference model was returned."))
        return part_mesh, stats

    stats["part_volume_mm3"] = max(0.0, float(part_man.volume()))
    bbox = part_man.bounding_box()
    xmin, ymin, zmin, xmax, ymax, zmax = [float(v) for v in bbox]
    cx, cy, cz = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax), 0.5 * (zmin + zmax)

    # 1. Build outer mold jacket (contoured or rectangular block)
    mold_outer_man: Optional[mf.Manifold] = None
    if fw.mold_style == "contoured":
        try:
            dx = float(xs[1] - xs[0])
            dy = float(ys[1] - ys[0])
            dz = float(zs[1] - zs[0])
            outer_sdf = (exact_sdf - mw).astype(np.float32)
            eps = max(float(dx), float(dy), float(dz), 1.5)
            outer_sdf[0, :, :] = np.maximum(outer_sdf[0, :, :], eps)
            outer_sdf[-1, :, :] = np.maximum(outer_sdf[-1, :, :], eps)
            outer_sdf[:, 0, :] = np.maximum(outer_sdf[:, 0, :], eps)
            outer_sdf[:, -1, :] = np.maximum(outer_sdf[:, -1, :], eps)
            outer_sdf[:, :, 0] = np.maximum(outer_sdf[:, :, 0], eps)
            outer_sdf[:, :, -1] = np.maximum(outer_sdf[:, :, -1], eps)
            if np.any(outer_sdf < 0.0) and np.any(outer_sdf > 0.0):
                v_m, f_m, _, _ = marching_cubes(outer_sdf, level=0.0, spacing=(dx, dy, dz), allow_degenerate=False)
                v_m = v_m + np.array([xs[0], ys[0], zs[0]], dtype=np.float32)
                outer_tm = trimesh.Trimesh(vertices=v_m, faces=f_m, process=True)
                mold_outer_man = trimesh_to_manifold(outer_tm)
                if mold_outer_man is not None:
                    # Trim flat standing base
                    mold_outer_man = mold_outer_man.trim_by_plane([0.0, 0.0, 1.0], float(zmin - mw * 0.85))
        except Exception as exc:
            stats["brep_warnings"].append(Both(
                f"Profilowana forma nie powiodła się ({exc}) — użyto formy blokowej.",
                f"The mould that follows the body failed ({exc}), so a block mould was used."))
            mold_outer_man = None

    if mold_outer_man is None:
        bx = (xmax - xmin) + 2.0 * mw
        by = (ymax - ymin) + 2.0 * mw
        bz = (zmax - zmin) + 2.0 * mw
        mold_outer_man = mf.Manifold.cube([bx, by, bz], center=True).translate([cx, cy, cz])

    # 2. Subtract part cavity from mold block
    try:
        mold_full = mold_outer_man - part_man
        if mold_full.status() != mf.Error.NoError or mold_full.is_empty():
            raise RuntimeError(f"Mold boolean failed: {mold_full.status()}")
    except Exception as exc:
        stats["brep_warnings"].append(Both(
                f"Odejmowanie gniazda formy nie powiodło się: {exc}",
                f"Cutting the cavity out of the mould failed: {exc}"))
        return part_mesh, stats

    # 3. Cut pour sprue (+ flared top cup) and air vents along pour_axis
    ax = _axis_vec(fw.pour_axis)
    m_bbox = mold_full.bounding_box()
    mx0, my0, mz0, mx1, my1, mz1 = [float(v) for v in m_bbox]
    m_corners = np.array(
        [[x, y, z] for x in (mx0, mx1) for y in (my0, my1) for z in (mz0, mz1)],
        dtype=np.float64,
    )
    mold_top_proj = float(np.max(m_corners @ ax))

    dx = float(xs[1] - xs[0])
    dy = float(ys[1] - ys[0])
    dz = float(zs[1] - zs[0])
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    part_mask = exact_sdf < 0.0
    pour_pt_raw, vent_pts = _find_pour_and_vent_points(
        part_mask, -exact_sdf, X, Y, Z, fw.pour_axis, int(fw.num_vents)
    )
    pour_pt = np.asarray(pour_pt_raw if pour_pt_raw is not None else [cx, cy, cz], dtype=np.float64)

    pour_r = max(2.5, float(eff_pour_mm) * 0.5)
    sprue_cuts: List[mf.Manifold] = []
    out_reach = max(14.0, (mold_top_proj - float(np.dot(pour_pt, ax))) + 10.0)
    sprue_cyl = _cut_port_cylinder(pour_pt, ax, fw.pour_axis, pour_r, 4.0, out_reach)
    sprue_cuts.append(sprue_cyl)
    stats["pour_ports_count"] = 1

    if fw.add_pour_funnel:
        cup_h = min(14.0, mw + 4.0)
        cup_start = pour_pt + ax * ((mold_top_proj - float(np.dot(pour_pt, ax))) - cup_h * 0.75)
        cup = mf.Manifold.cylinder(cup_h, pour_r, pour_r * 1.65, 48, center=False)
        cup = _orient_from_plus_z(cup, fw.pour_axis).translate(
            [float(cup_start[0]), float(cup_start[1]), float(cup_start[2])]
        )
        sprue_cuts.append(cup)

    vent_r = max(0.8, float(eff_vent_mm) * 0.5)
    for vp in vent_pts:
        vp_arr = np.asarray(vp, dtype=np.float64)
        v_reach = max(12.0, (mold_top_proj - float(np.dot(vp_arr, ax))) + 10.0)
        sprue_cuts.append(_cut_port_cylinder(vp_arr, ax, fw.pour_axis, vent_r, 3.0, v_reach))
        stats["vents_count"] += 1

    try:
        cand = mold_full - mf.Manifold.batch_boolean(sprue_cuts, mf.OpType.Add)
        if cand.status() == mf.Error.NoError and not cand.is_empty():
            mold_full = cand
    except Exception as exc:
        stats["brep_warnings"].append(Both(
                f"Otwór wlewowy formy: {exc}",
                f"Pouring hole of the mould: {exc}"))

    # 4. Split mold_full along optimal parting plane into Half A and Half B
    span_x = xmax - xmin
    span_y = ymax - ymin
    if span_x >= span_y:
        # Split along Y = cy (clamshell opens along Y)
        split_axis = 1
        c_plane = cy
        n_a = [0.0, -1.0, 0.0]
        n_b = [0.0, 1.0, 0.0]
        shift_dir = np.array([0.0, 1.0, 0.0])
        u0, u1 = xmin - mw * 0.5, xmax + mw * 0.5
        v0, v1 = zmin - mw * 0.4, zmax + mw * 0.4
    else:
        split_axis = 0
        c_plane = cx
        n_a = [-1.0, 0.0, 0.0]
        n_b = [1.0, 0.0, 0.0]
        shift_dir = np.array([1.0, 0.0, 0.0])
        u0, u1 = ymin - mw * 0.5, ymax + mw * 0.5
        v0, v1 = zmin - mw * 0.4, zmax + mw * 0.4

    # trim_by_plane(normal, offset) keeps side where dot(normal, p) >= offset
    half_a = mold_full.trim_by_plane(n_a, -(c_plane - 0.5 * clr))
    half_b = mold_full.trim_by_plane(n_b, (c_plane + 0.5 * clr))

    # 5. Add cylindrical alignment keys (pins on Half A, sockets on Half B) anchored in mold wall
    pin_r = max(1.8, min(3.2, mw * 0.28))
    pin_len = max(3.5, min(7.0, mw * 0.65))
    key_coords = [
        (u0 + 0.5 * mw, v0 + 0.5 * mw),
        (u1 - 0.5 * mw, v0 + 0.5 * mw),
        (u0 + 0.5 * mw, v1 - 0.5 * mw),
        (u1 - 0.5 * mw, v1 - 0.5 * mw),
        (0.5 * (u0 + u1), v0 + 0.45 * mw),
        (0.5 * (u0 + u1), v1 - 0.45 * mw),
    ]
    pins: List[mf.Manifold] = []
    sockets: List[mf.Manifold] = []
    pin_axis = "+y" if split_axis == 1 else "+x"
    for ku, kv in key_coords:
        pos = (
            np.array([ku, c_plane - 0.5 * clr, kv])
            if split_axis == 1
            else np.array([c_plane - 0.5 * clr, ku, kv])
        )
        pin = mf.Manifold.cylinder(pin_len + 2.0, pin_r, pin_r * 0.85, 24, center=False)
        pin = _orient_from_plus_z(pin, pin_axis).translate(
            [float(pos[0] - shift_dir[0] * 1.5), float(pos[1] - shift_dir[1] * 1.5), float(pos[2])]
        )
        # Only place pin where it overlaps Half A wall and does not intrude into the cast cavity
        try:
            if (half_a ^ pin).is_empty() or not (part_man ^ pin).is_empty():
                continue
        except Exception:
            logger.warning("Failed to check alignment pin intersection", exc_info=True)
        sock_r = pin_r + max(0.18, clr)
        sock = mf.Manifold.cylinder(pin_len + 2.5, sock_r, sock_r, 24, center=False)
        sock = _orient_from_plus_z(sock, pin_axis).translate(
            [float(pos[0] - shift_dir[0] * 0.5), float(pos[1] - shift_dir[1] * 0.5), float(pos[2])]
        )
        pins.append(pin)
        sockets.append(sock)
        if len(pins) >= 4:
            break

    if pins:
        try:
            cand_a = half_a + mf.Manifold.batch_boolean(pins, mf.OpType.Add)
            cand_b = half_b - mf.Manifold.batch_boolean(sockets, mf.OpType.Add)
            if (
                cand_a.status() == mf.Error.NoError
                and not cand_a.is_empty()
                and cand_b.status() == mf.Error.NoError
                and not cand_b.is_empty()
            ):
                half_a = cand_a
                half_b = cand_b
        except Exception:
            logger.warning("Failed to apply alignment pin boolean to mold halves", exc_info=True)

    half_a_tm = manifold_to_trimesh(half_a)
    half_b_tm = manifold_to_trimesh(half_b)
    stats["mold_volume_mm3"] = max(0.0, float(half_a.volume() + half_b.volume()))

    # Demolding undercut report perpendicular to the parting split plane
    pull_a = "-y" if split_axis == 1 else "-x"
    pull_b = "+y" if split_axis == 1 else "+x"
    demolding_report: Optional[Dict[str, Any]] = None
    try:
        part_a_man = part_man.trim_by_plane(n_a, -c_plane)
        part_b_man = part_man.trim_by_plane(n_b, c_plane)
        if not part_a_man.is_empty() and not part_b_man.is_empty():
            rep_a = compute_demolding_undercut_report(manifold_to_trimesh(part_a_man), pull_a)
            rep_b = compute_demolding_undercut_report(manifold_to_trimesh(part_b_man), pull_b)
            tot_cm2 = max(1e-6, float(np.asarray(part_mesh.area_faces, dtype=np.float64).sum()) / 100.0)
            uc_cm2 = round(float(rep_a["undercut_area_cm2"]) + float(rep_b["undercut_area_cm2"]), 2)
            uc_pct = round(min(100.0, 100.0 * uc_cm2 / tot_cm2), 2)
            max_ang = max(float(rep_a["max_undercut_angle_deg"]), float(rep_b["max_undercut_angle_deg"]))
            req_draft = round(max_ang + 1.0, 1) if uc_cm2 > 0.0 else 0.0
            rem = uc_cm2 <= 0.0 or (max_ang <= 5.0 and uc_pct <= 5.0)
            demolding_report = {
                "pull_axis": f"{pull_a}/{pull_b}",
                "total_area_cm2": round(tot_cm2, 2),
                "undercut_area_cm2": uc_cm2,
                "undercut_pct": uc_pct,
                "max_undercut_angle_deg": round(max_ang, 2),
                "required_draft_deg": req_draft,
                "removable": rem,
                **_comes_out(rem, uc_cm2, req_draft),
            }
    except Exception:
        demolding_report = None
    if demolding_report is None:
        demolding_report = compute_demolding_undercut_report(part_mesh, fw.pour_axis)
    stats["demolding_report"] = demolding_report

    # 6. Export mold halves + cast reference + instructions to ZIP
    parts_dir = output_dir / "formwork_parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    path_a = parts_dir / "mold_half_A.stl"
    path_b = parts_dir / "mold_half_B.stl"
    path_ref = parts_dir / "cast_part_reference.stl"
    path_txt = parts_dir / "instrukcja_zalewania.txt"

    half_a_tm.export(str(path_a))
    half_b_tm.export(str(path_b))
    part_mesh.export(str(path_ref))

    fill = get_fill_material(fw.fill_material)
    reinf = get_reinforcement(fw.reinforcement)
    cavity_ml = stats["part_volume_mm3"] / 1000.0
    path_txt.write_text(
        f"BioTopo Studio — Instrukcja Formy Odlewniczej ({spec.project_name})\n"
        f"=================================================================\n"
        f"Tryb: Forma rozbieralna 2-częściowa ({fw.mold_style})\n"
        f"Materiał zalewowy: {fill.name}\n"
        f"Zbrojenie: {reinf.name} ({fw.reinforcement_pct:.1f}% obj.)\n"
        f"Objętość gniazda odlewu: {cavity_ml:.1f} ml ({cavity_ml:.2f} cm3)\n"
        f"Otwór wlewowy: Ø{eff_pour_mm:.1f} mm | Odpowietrzniki: {stats['vents_count']}x Ø{eff_vent_mm:.1f} mm\n"
        f"Luz podziału formy: {clr:.2f} mm\n\n"
        f"Pliki w archiwum:\n"
        f"- mold_half_A.stl : Połówka A z kołkami pozycjonującymi\n"
        f"- mold_half_B.stl : Połówka B z gniazdami pozycjonującymi\n"
        f"- cast_part_reference.stl : Docelowy odlew po wyjęciu z formy\n",
        encoding="utf-8",
    )
    path_en = parts_dir / INSTRUCTION_EN
    path_en.write_text(
        f"BioTopo Studio — Casting Mould Instructions ({spec.project_name})\n"
        f"=================================================================\n"
        f"Mode: 2-part removable mould ({fw.mold_style})\n"
        f"Filling: {english_name(fill.name)}\n"
        f"Reinforcement: {english_name(reinf.name)} ({fw.reinforcement_pct:.1f}% by vol.)\n"
        f"Volume of the casting cavity: {cavity_ml:.1f} ml ({cavity_ml:.2f} cm3)\n"
        f"Pouring hole: Ø{eff_pour_mm:.1f} mm | Vents: {stats['vents_count']}x Ø{eff_vent_mm:.1f} mm\n"
        f"Gap between the halves: {clr:.2f} mm\n\n"
        f"Files in the archive:\n"
        f"- mold_half_A.stl : half A with the locating pins\n"
        f"- mold_half_B.stl : half B with the sockets for them\n"
        f"- cast_part_reference.stl : the casting as it comes out of the mould\n",
        encoding="utf-8",
    )

    zip_path = output_dir / "formwork_mold.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(path_en, arcname=INSTRUCTION_EN)
        zf.write(path_a, arcname="mold_half_A.stl")
        zf.write(path_b, arcname="mold_half_B.stl")
        zf.write(path_ref, arcname="cast_part_reference.stl")
        zf.write(path_txt, arcname="instrukcja_zalewania.txt")
    stats["mold_zip_available"] = True
    stats["mold_zip_path"] = str(zip_path)

    # Build slightly separated preview mesh so the parting seam is immediately visible in 3D viewer
    sep = 2.5
    preview_man = half_a.translate((-shift_dir * sep).tolist()) + half_b.translate((shift_dir * sep).tolist())
    preview_tm = manifold_to_trimesh(preview_man)
    return preview_tm, stats


def build_open_top_mold(
    part_mesh: trimesh.Trimesh,
    exact_sdf: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    spec: BionicSpec,
    output_dir: Path,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """Build a single-piece open-top casting tray mold around `part_mesh` with demolding report & ZIP export."""
    fw = spec.bionic.formwork
    mw = max(3.0, float(fw.mold_wall_mm))
    ax = _axis_vec(fw.pour_axis)
    # The report takes the direction in which the MOULD leaves the part; here the part leaves through the open top.
    mould_axis = ("-" if str(fw.pour_axis).startswith("+") else "+") + str(fw.pour_axis)[-1]
    demolding = compute_demolding_undercut_report(part_mesh, mould_axis)
    demolding["pull_axis"] = str(fw.pour_axis)

    stats: Dict[str, Any] = {
        "pour_ports_count": 0,
        "vents_count": 0,
        "rebar_channels_count": 0,
        "mold_parts_count": 1,
        "mold_zip_available": False,
        "part_volume_mm3": 0.0,
        "mold_volume_mm3": 0.0,
        "demolding_report": demolding,
        "brep_warnings": [],
    }
    if not demolding.get("removable", True):
        stats["brep_warnings"].append(Both(
                f"Analiza wyjmowalności formy otwartej: {demolding['verdict_pl']}.",
                f"Does the casting come out of the open mould: {demolding['verdict_en']}."))

    part_man = trimesh_to_manifold(part_mesh)
    if part_man is None:
        stats["brep_warnings"].append(Both(
            "Konwersja detalu do B-Rep nie powiodła się — zwrócono model referencyjny.",
            "The body could not be converted to B-Rep, so the reference model was returned."))
        out_fallback = part_mesh.copy()
        out_fallback.metadata["cast_part_mesh"] = part_mesh
        return out_fallback, stats

    stats["part_volume_mm3"] = max(0.0, float(part_man.volume()))
    bbox = part_man.bounding_box()
    xmin, ymin, zmin, xmax, ymax, zmax = [float(v) for v in bbox]
    cx, cy, cz = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax), 0.5 * (zmin + zmax)

    corners = np.array(
        [[x, y, z] for x in (xmin, xmax) for y in (ymin, ymax) for z in (zmin, zmax)],
        dtype=np.float64,
    )
    proj_corners = corners @ ax
    part_top_proj = float(np.max(proj_corners))
    part_bot_proj = float(np.min(proj_corners))

    # 1. Build outer mold tray/jacket (contoured or rectangular block)
    mold_outer_man: Optional[mf.Manifold] = None
    if fw.mold_style == "contoured":
        try:
            dx = float(xs[1] - xs[0])
            dy = float(ys[1] - ys[0])
            dz = float(zs[1] - zs[0])
            outer_sdf = (exact_sdf - mw).astype(np.float32)
            eps = max(float(dx), float(dy), float(dz), 1.5)
            outer_sdf[0, :, :] = np.maximum(outer_sdf[0, :, :], eps)
            outer_sdf[-1, :, :] = np.maximum(outer_sdf[-1, :, :], eps)
            outer_sdf[:, 0, :] = np.maximum(outer_sdf[:, 0, :], eps)
            outer_sdf[:, -1, :] = np.maximum(outer_sdf[:, -1, :], eps)
            outer_sdf[:, :, 0] = np.maximum(outer_sdf[:, :, 0], eps)
            outer_sdf[:, :, -1] = np.maximum(outer_sdf[:, :, -1], eps)
            if np.any(outer_sdf < 0.0) and np.any(outer_sdf > 0.0):
                v_m, f_m, _, _ = marching_cubes(outer_sdf, level=0.0, spacing=(dx, dy, dz), allow_degenerate=False)
                v_m = v_m + np.array([xs[0], ys[0], zs[0]], dtype=np.float32)
                outer_tm = trimesh.Trimesh(vertices=v_m, faces=f_m, process=True)
                mold_outer_man = trimesh_to_manifold(outer_tm)
                if mold_outer_man is not None:
                    # Trim flat standing base along pour_axis
                    mold_outer_man = mold_outer_man.trim_by_plane(
                        ax.tolist(), float(part_bot_proj - mw * 0.85)
                    )
        except Exception as exc:
            stats["brep_warnings"].append(Both(
                f"Profilowana forma otwarta nie powiodła się ({exc}) — użyto formy blokowej.",
                f"The open mould that follows the body failed ({exc}), so a block mould was used."))
            mold_outer_man = None

    if mold_outer_man is None:
        bx = (xmax - xmin) + 2.0 * mw
        by = (ymax - ymin) + 2.0 * mw
        bz = (zmax - zmin) + 2.0 * mw
        mold_outer_man = mf.Manifold.cube([bx, by, bz], center=True).translate([cx, cy, cz])

    # Leave the entire top face along pour_axis OPEN (keep dot(-ax, p) >= -part_top_proj)
    mold_outer_man = mold_outer_man.trim_by_plane((-ax).tolist(), -part_top_proj)

    # 2. Subtract part cavity from open-top tray
    try:
        mold_full = mold_outer_man - part_man
        if mold_full.status() != mf.Error.NoError or mold_full.is_empty():
            raise RuntimeError(f"Open-top mold boolean failed: {mold_full.status()}")
    except Exception as exc:
        stats["brep_warnings"].append(Both(
                f"Odejmowanie gniazda formy otwartej nie powiodło się: {exc}",
                f"Cutting the cavity out of the open mould failed: {exc}"))
        out_fallback = part_mesh.copy()
        out_fallback.metadata["cast_part_mesh"] = part_mesh
        return out_fallback, stats

    mold_tm = manifold_to_trimesh(mold_full)
    stats["mold_volume_mm3"] = max(0.0, float(mold_full.volume()))

    # 3. Export open-top mold + cast reference + instructions to ZIP
    parts_dir = output_dir / "formwork_parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    path_mold = parts_dir / "open_top_mold.stl"
    path_ref = parts_dir / "cast_part_reference.stl"
    path_txt = parts_dir / "instrukcja_zalewania.txt"

    mold_tm.export(str(path_mold))
    part_mesh.export(str(path_ref))

    fill = get_fill_material(fw.fill_material)
    reinf = get_reinforcement(fw.reinforcement)
    cavity_ml = stats["part_volume_mm3"] / 1000.0
    path_txt.write_text(
        f"BioTopo Studio — Instrukcja Formy Otwartej (Open-Top) ({spec.project_name})\n"
        f"=================================================================\n"
        f"Tryb: Forma jednoczęściowa otwarta od góry ({fw.mold_style}, oś zalewania {fw.pour_axis})\n"
        f"Materiał zalewowy: {fill.name}\n"
        f"Zbrojenie: {reinf.name} ({fw.reinforcement_pct:.1f}% obj.)\n"
        f"Objętość gniazda odlewu: {cavity_ml:.1f} ml ({cavity_ml:.2f} cm3)\n"
        f"Analiza wyjmowalności: {demolding['verdict_pl']} "
        f"(podcięcia: {demolding['undercut_area_cm2']:.2f} cm², wymagane pochylenie: {demolding['required_draft_deg']:.1f}°)\n\n"
        f"Pliki w archiwum:\n"
        f"- open_top_mold.stl : Jednoczęściowa forma otwarta od góry\n"
        f"- cast_part_reference.stl : Docelowy odlew po wyjęciu z formy\n",
        encoding="utf-8",
    )
    path_en = parts_dir / INSTRUCTION_EN
    path_en.write_text(
        f"BioTopo Studio — Open-Top Mould Instructions ({spec.project_name})\n"
        f"=================================================================\n"
        f"Mode: one-piece mould open at the top ({fw.mold_style}, pouring axis {fw.pour_axis})\n"
        f"Filling: {english_name(fill.name)}\n"
        f"Reinforcement: {english_name(reinf.name)} ({fw.reinforcement_pct:.1f}% by vol.)\n"
        f"Volume of the casting cavity: {cavity_ml:.1f} ml ({cavity_ml:.2f} cm3)\n"
        f"Does the casting come out: {demolding['verdict_en']} "
        f"(undercuts: {demolding['undercut_area_cm2']:.2f} cm², draft required: {demolding['required_draft_deg']:.1f}°)\n\n"
        f"Files in the archive:\n"
        f"- open_top_mold.stl : the one-piece mould open at the top\n"
        f"- cast_part_reference.stl : the casting as it comes out of the mould\n",
        encoding="utf-8",
    )

    zip_path = output_dir / "formwork_mold.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(path_en, arcname=INSTRUCTION_EN)
        zf.write(path_mold, arcname="open_top_mold.stl")
        zf.write(path_ref, arcname="cast_part_reference.stl")
        zf.write(path_txt, arcname="instrukcja_zalewania.txt")
    stats["mold_zip_available"] = True
    stats["mold_zip_path"] = str(zip_path)

    if not isinstance(mold_tm.metadata, dict):
        mold_tm.metadata = {}
    mold_tm.metadata["cast_part_mesh"] = part_mesh
    return mold_tm, stats



MOLD_BUILDER_MODES: Tuple[str, ...] = ("removable_mold", "open_top", "modular_mold")


def resolve_formwork_mode(value: Any, default: str = "removable_mold") -> Tuple[str, Dict[str, Any]]:
    """Normalise a formwork mode given as str, dict-like (``{"mode": ..., **options}``) or settings object.

    Returns ``(mode, extra)`` where `extra` holds remaining dict keys (modular_mold option
    overrides). `models.FormworkSettings.mode` does not list "modular_mold" yet (contract D9),
    so the mode may arrive as a plain string or dict from the API / MCP layer.
    """
    if value is None:
        return default, {}
    if isinstance(value, str):
        m = value.strip().lower()
        return (m or default), {}
    if isinstance(value, dict):
        extra = {k: v for k, v in value.items() if k != "mode"}
        mode_val = value.get("mode")
        if isinstance(mode_val, (dict, str)) or mode_val is None:
            m, more = resolve_formwork_mode(mode_val, default)
            extra.update(more)
            return m, extra
        return str(mode_val), extra
    m = getattr(value, "mode", None)
    if m is not None:
        return resolve_formwork_mode(m, default)
    return str(value), {}


def build_casting_mold(
    part_mesh: trimesh.Trimesh,
    exact_sdf: Optional[np.ndarray],
    xs: Optional[np.ndarray],
    ys: Optional[np.ndarray],
    zs: Optional[np.ndarray],
    spec: BionicSpec,
    output_dir: Path,
    *,
    mode: Any = None,
    modular_options: Any = None,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """Dispatch rigid-mold builders by mode; ``modular_mold`` is opt-in (lazy import).

    `mode` may be a string, a dict (``{"mode": "modular_mold", "target_mold_pieces": 8}``)
    or None (then ``spec.bionic.formwork.mode``; the formwork itself may be a dict).
    Legacy modes call the untouched legacy builders with their original arguments.
    """
    fw = spec.bionic.formwork
    m, extra = resolve_formwork_mode(mode if mode is not None else fw)
    if m == "modular_mold":
        from biotopo.engine.modular_mold import (
            ModularMoldOptions,
            build_modular_mold,
            merge_modular_options,
            resolve_modular_options,
        )

        opts = modular_options
        if opts is None or not isinstance(opts, ModularMoldOptions):
            overrides = dict(extra)
            if isinstance(modular_options, dict):
                overrides.update(modular_options)
            opts = resolve_modular_options(fw, spec, overrides)
        elif extra:
            # explicit merge: option keys of the mode dict win over the given options object
            opts = merge_modular_options(opts, extra)
        return build_modular_mold(part_mesh, exact_sdf, xs, ys, zs, spec, output_dir, options=opts)
    if isinstance(fw, dict):
        raise TypeError(
            f"build_casting_mold: formwork jako słownik obsługuje tylko tryb 'modular_mold' "
            f"(tryb '{m}' wymaga FormworkSettings)"
        )
    if m == "open_top":
        return build_open_top_mold(part_mesh, exact_sdf, xs, ys, zs, spec, output_dir)
    if m == "removable_mold":
        return build_removable_mold(part_mesh, exact_sdf, xs, ys, zs, spec, output_dir)
    raise ValueError(f"build_casting_mold: tryb '{m}' nie buduje formy sztywnej")


def collect_cavity_drain_points(
    cavity_mask: np.ndarray,
    cavity_depth: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    max_points: int = 6,
) -> List[Tuple[Tuple[float, float, float], str]]:
    """Find top/bottom/lateral deep cavity points paired with outward cut axes for drainage/powder escape."""
    idx = np.argwhere(cavity_mask)
    if len(idx) == 0:
        return []
    pts = np.column_stack(
        [
            X[idx[:, 0], idx[:, 1], idx[:, 2]],
            Y[idx[:, 0], idx[:, 1], idx[:, 2]],
            Z[idx[:, 0], idx[:, 1], idx[:, 2]],
        ]
    ).astype(np.float64)
    depths = cavity_depth[idx[:, 0], idx[:, 1], idx[:, 2]].astype(np.float64)
    max_d = float(np.max(depths))
    deep_mask = depths >= 0.35 * max_d
    if np.any(deep_mask):
        pts = pts[deep_mask]
        depths = depths[deep_mask]

    out: List[Tuple[Tuple[float, float, float], str]] = []
    # 1. Lowest cavity point -> drain downward (-z)
    i_bot = int(np.argmin(pts[:, 2] - 0.4 * depths))
    out.append(((float(pts[i_bot, 0]), float(pts[i_bot, 1]), float(pts[i_bot, 2])), "-z"))
    if max_points <= 1:
        return out

    # 2. Highest cavity point -> air relief upward (+z)
    i_top = int(np.argmax(pts[:, 2] + 0.4 * depths))
    if np.linalg.norm(pts[i_top] - pts[i_bot]) > 6.0:
        out.append(((float(pts[i_top, 0]), float(pts[i_top, 1]), float(pts[i_top, 2])), "+z"))

    # 3. Optional lateral points along +/-x, +/-y
    for axis_idx, neg_lbl, pos_lbl in ((0, "-x", "+x"), (1, "-y", "+y")):
        if len(out) >= max_points:
            break
        i_min = int(np.argmin(pts[:, axis_idx] - 0.3 * depths))
        if all(np.linalg.norm(pts[i_min] - np.array(p)) > 10.0 for p, _ in out):
            out.append(((float(pts[i_min, 0]), float(pts[i_min, 1]), float(pts[i_min, 2])), neg_lbl))
        if len(out) >= max_points:
            break
        i_max = int(np.argmax(pts[:, axis_idx] + 0.3 * depths))
        if all(np.linalg.norm(pts[i_max] - np.array(p)) > 10.0 for p, _ in out):
            out.append(((float(pts[i_max, 0]), float(pts[i_max, 1]), float(pts[i_max, 2])), pos_lbl))

    return out[:max_points]


def apply_universal_hollow_shell_sdf(
    spec: BionicSpec,
    sdf: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    voxel_mm: float,
    wall_mm: float,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Hollow any SDF archetype into a watertight constant-thickness shell preserving solid anchor/load bosses."""
    dx = float(xs[1] - xs[0])
    dy = float(ys[1] - ys[0])
    dz = float(zs[1] - zs[0])

    exact_sdf = compute_exact_euclidean_sdf(sdf, dx, dy, dz)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")

    effective_wall_mm = max(float(voxel_mm) * 1.45, float(wall_mm))
    outer_sdf = exact_sdf.astype(np.float32)
    max_depth = max(0.0, -float(np.min(exact_sdf)))
    if max_depth <= effective_wall_mm * 1.15 and max_depth > voxel_mm * 2.4:
        effective_wall_mm = max(float(voxel_mm) * 1.25, max_depth * 0.45)

    cavity_sdf = (exact_sdf + effective_wall_mm).astype(np.float32)
    shell_sdf = np.maximum(outer_sdf, -cavity_sdf)

    # Preserve solid sleeves/bosses around mechanical interfaces so bolts & load pads do not crush thin walls
    for z in spec.zones:
        if z.role not in ("anchor", "load", "ground_contact"):
            continue
        cx, cy, cz = float(z.center[0]), float(z.center[1]), float(z.center[2])
        if z.shape == "cylinder":
            if z.axis == "x":
                d_ax = np.sqrt((Y - cy) ** 2 + (Z - cz) ** 2)
                d_len = np.abs(X - cx) - float(z.height) * 0.55
            elif z.axis == "y":
                d_ax = np.sqrt((X - cx) ** 2 + (Z - cz) ** 2)
                d_len = np.abs(Y - cy) - float(z.height) * 0.55
            else:
                d_ax = np.sqrt((X - cx) ** 2 + (Y - cy) ** 2)
                d_len = np.abs(Z - cz) - float(z.height) * 0.55
            boss_r = max(float(z.hole_radius) + effective_wall_mm * 1.25, min(float(z.radius), float(z.hole_radius) + effective_wall_mm * 1.6))
            boss_sdf = np.maximum(outer_sdf, np.maximum(d_ax - boss_r, d_len))
            shell_sdf = np.minimum(shell_sdf, boss_sdf)
        elif z.shape == "box":
            rx = float(z.radius)
            ry = float(z.hole_radius) if float(z.hole_radius) > 0.1 else float(z.radius)
            rz = float(z.height) * 0.5
            pad_sdf = np.maximum.reduce([np.abs(X - cx) - rx, np.abs(Y - cy) - ry, np.abs(Z - cz) - rz])
            shell_sdf = np.minimum(shell_sdf, np.maximum(outer_sdf, pad_sdf))
        elif z.shape == "sphere":
            sph_sdf = np.sqrt((X - cx) ** 2 + (Y - cy) ** 2 + (Z - cz) ** 2) - float(z.radius)
            shell_sdf = np.minimum(shell_sdf, np.maximum(outer_sdf, sph_sdf))

    cavity_mask = cavity_sdf < 0.0
    drain_pts = collect_cavity_drain_points(cavity_mask, -cavity_sdf, X, Y, Z, max_points=6)
    voxel_vol = dx * dy * dz
    ctx: Dict[str, Any] = {
        "effective_wall_mm": round(effective_wall_mm, 2),
        "cavity_volume_mm3": float(np.sum(cavity_mask) * voxel_vol),
        "shell_volume_mm3": float(np.sum(shell_sdf < 0.0) * voxel_vol),
        "drain_pts": drain_pts,
    }
    return shell_sdf, ctx


def apply_drain_holes_brep(
    mesh: trimesh.Trimesh,
    spec: BionicSpec,
    drain_pts: List[Tuple[Tuple[float, float, float], str]],
    hole_diameter_mm: float = 3.5,
    num_holes: int = 2,
) -> Tuple[trimesh.Trimesh, int]:
    """Cut clean cylindrical drainage / powder-escape / pressure-relief holes into a hollow or infilled shell."""
    if not drain_pts or num_holes <= 0:
        return mesh, 0

    man = trimesh_to_manifold(mesh)
    if man is None:
        return mesh, 0

    bbox = man.bounding_box()
    xmin, ymin, zmin, xmax, ymax, zmax = [float(v) for v in bbox]
    max_span = max(xmax - xmin, ymax - ymin, zmax - zmin, 10.0)
    hole_r = max(0.75, float(hole_diameter_mm) * 0.5)

    # Avoid piercing right through small anchor/load centers
    protected_centers = [
        (np.asarray(z.center, dtype=np.float64), float(z.radius) + hole_r + 1.0)
        for z in spec.zones
        if z.role in ("anchor", "load", "ground_contact")
    ]

    cut_solids: List[mf.Manifold] = []
    for pt, axis_lbl in drain_pts:
        if len(cut_solids) >= num_holes:
            break
        p_arr = np.asarray(pt, dtype=np.float64)
        ax = _axis_vec(axis_lbl)
        if any(float(np.linalg.norm(p_arr - zc)) < zr * 0.75 for zc, zr in protected_centers):
            continue
        try:
            cyl = _cut_port_cylinder(p_arr, ax, axis_lbl, hole_r, inward_depth=4.0, outward_reach=max_span + 8.0)
            cut_solids.append(cyl)
        except Exception:
            continue

    if not cut_solids:
        return mesh, 0

    try:
        cand = man - mf.Manifold.batch_boolean(cut_solids, mf.OpType.Add)
        cand = _filter_significant_components(cand)
        if cand.status() == mf.Error.NoError and not cand.is_empty():
            return manifold_to_trimesh(cand), len(cut_solids)
    except Exception:
        pass
    return mesh, 0


def _split_skin_and_core_meshes(
    mesh: trimesh.Trimesh,
    spec: BionicSpec,
) -> Tuple[trimesh.Trimesh, trimesh.Trimesh, float]:
    """Split a finished mesh into an outer cortical skin STL and inner structural core STL."""
    fw = getattr(spec.bionic, "formwork", None)
    if fw is not None and fw.enabled:
        target_skin = float(fw.wall_mm)
    else:
        target_skin = float(getattr(spec.bionic, "cortical_shell_mm", 1.8) or 1.8)
    skin_mm = max(0.8, min(8.0, target_skin))

    if len(mesh.faces) == 0 or len(mesh.vertices) == 0:
        return mesh.copy(), mesh.copy(), round(skin_mm, 2)

    extents = np.asarray(mesh.extents, dtype=np.float64)
    max_ext = float(np.max(extents))
    min_ext = max(float(np.min(extents)), 1.0)
    man = trimesh_to_manifold(mesh)

    try:
        pitch = max(max_ext / 36.0, 0.9)
        vx = mesh.voxelized(pitch=pitch).fill()
        mat = np.pad(vx.matrix.astype(bool), 1, mode="constant", constant_values=False)
        dt = distance_transform_edt(mat, sampling=pitch).astype(np.float32)
        max_depth = float(np.max(dt))
        eff_skin = min(skin_mm, max_depth * 0.45) if max_depth > 1.2 else skin_mm
        if max_depth > eff_skin + pitch * 0.55:
            core_field = eff_skin - dt
            if np.any(core_field < 0.0) and np.any(core_field > 0.0):
                v_c, f_c, _, _ = marching_cubes(core_field, level=0.0, spacing=(pitch, pitch, pitch), allow_degenerate=False)
                origin = np.asarray(vx.transform[:3, 3], dtype=np.float64) - pitch
                core_tm = trimesh.Trimesh(vertices=v_c + origin, faces=f_c, process=True)
                if man is not None:
                    core_man = trimesh_to_manifold(core_tm)
                    if core_man is not None:
                        core_clipped = core_man ^ man
                        skin_man = man - core_clipped
                        if (
                            skin_man.status() == mf.Error.NoError
                            and not skin_man.is_empty()
                            and core_clipped.status() == mf.Error.NoError
                            and not core_clipped.is_empty()
                        ):
                            return (
                                manifold_to_trimesh(skin_man),
                                manifold_to_trimesh(core_clipped),
                                round(float(eff_skin), 2),
                            )
                if core_tm.is_watertight and len(core_tm.faces) > 0:
                    return mesh.copy(), core_tm, round(float(eff_skin), 2)
    except Exception:
        pass

    # Watertight inset fallback when part is already hollow or very thin-walled
    skin_tm = mesh.copy()
    core_tm = mesh.copy()
    try:
        centroid = np.asarray(core_tm.centroid, dtype=np.float64)
        scale_f = max(0.55, 1.0 - (2.0 * skin_mm) / max(min_ext, 4.0))
        core_tm.vertices = centroid + (np.asarray(core_tm.vertices, dtype=np.float64) - centroid) * scale_f
    except Exception:
        pass
    return skin_tm, core_tm, round(skin_mm, 2)


def _build_fallback_wolff_paths(
    spec: BionicSpec,
    mesh: trimesh.Trimesh,
) -> Dict[str, Any]:
    """Synthesize principal load-path fiber trajectories from zones when Wolff streamlines are absent."""
    anchors = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
    loads = [z for z in spec.zones if z.role == "load"]
    lines: List[Dict[str, Any]] = []

    if anchors and loads:
        for anc in anchors[:3]:
            for ld in loads[:3]:
                p0 = [round(float(v), 2) for v in anc.center]
                p1 = [round(float(v), 2) for v in ld.center]
                pm = [round(0.5 * (p0[i] + p1[i]), 2) for i in range(3)]
                lines.append({"points": [p0, pm, p1], "mode": "tension", "mean_stress_mpa": 1.0})
    else:
        bmin, bmax = (
            (mesh.bounds[0], mesh.bounds[1])
            if len(mesh.vertices) > 0
            else (np.zeros(3), np.asarray(spec.bounding_box_mm, dtype=np.float64))
        )
        mid = 0.5 * (bmin + bmax)
        ax = int(np.argmax(bmax - bmin))
        p0 = mid.copy()
        p1 = mid.copy()
        p0[ax] = bmin[ax]
        p1[ax] = bmax[ax]
        lines.append(
            {
                "points": [[round(float(v), 2) for v in p0], [round(float(v), 2) for v in mid], [round(float(v), 2) for v in p1]],
                "mode": "tension",
                "mean_stress_mpa": 1.0,
            }
        )

    return {
        "lines": lines,
        "tension_lines": len(lines),
        "compression_lines": 0,
        "mean_alignment_score": 0.85,
        "source": "zone_chord_fallback",
    }


def export_organ_recipe_bundle(
    spec: BionicSpec,
    mesh: trimesh.Trimesh,
    output_dir: Path,
    solver_meta: Optional[Dict[str, Any]] = None,
    wolff_data: Optional[Dict[str, Any]] = None,
) -> Path:
    """Create `output_dir / 'organ_recipe_bundle.zip'` for multi-material Organ-Fabrication recipes.

    Packages:
    - `cortical_skin.stl`: outer structural skin / shell mesh
    - `core_body.stl`: inner core casting / infill mesh
    - `wolff_fiber_paths.json`: principal-stress Wolff fiber trajectories
    - `organ_recipe.json`: multi-material Skin + Core + Reinforcement workflow, exotherm curing
      schedule, and vascular/formwork port specifications.
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    parts_dir = out_dir / "organ_recipe_parts"
    parts_dir.mkdir(parents=True, exist_ok=True)

    skin_tm, core_tm, eff_skin_mm = _split_skin_and_core_meshes(mesh, spec)
    skin_path = parts_dir / "cortical_skin.stl"
    core_path = parts_dir / "core_body.stl"
    wolff_path = parts_dir / "wolff_fiber_paths.json"
    recipe_path = parts_dir / "organ_recipe.json"

    skin_tm.export(str(skin_path))
    core_tm.export(str(core_path))

    # Resolve Wolff fiber paths
    meta = dict(solver_meta or {})
    raw_wolff = wolff_data
    if not isinstance(raw_wolff, dict) or not raw_wolff.get("lines"):
        cand_meta = meta.get("wolff_lines") or meta.get("wolff_data")
        if isinstance(cand_meta, dict) and cand_meta.get("lines"):
            raw_wolff = cand_meta
    if not isinstance(raw_wolff, dict) or not raw_wolff.get("lines"):
        raw_wolff = _build_fallback_wolff_paths(spec, mesh)

    fw = spec.bionic.formwork
    fill = get_fill_material(fw.fill_material)
    reinf = get_reinforcement(fw.reinforcement)
    comp = compute_composite_fill_properties(fw.fill_material, fw.reinforcement, fw.reinforcement_pct)
    shell_mat = get_material(spec.print_material)
    struct_mat = get_material(spec.material)

    wolff_payload: Dict[str, Any] = {
        "project_name": spec.project_name,
        "material": spec.material,
        "reinforcement_id": reinf.id,
        "reinforcement_name": reinf.name,
        "wolff_field_align": bool(getattr(spec.bionic, "wolff_field_align", True)),
        "lines": list(raw_wolff.get("lines", [])),
        "tension_lines": int(raw_wolff.get("tension_lines", 0)),
        "compression_lines": int(raw_wolff.get("compression_lines", 0)),
        "mean_alignment_score": float(raw_wolff.get("mean_alignment_score", 0.0)),
    }
    wolff_path.write_text(json.dumps(wolff_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    # Volumes & masses
    skin_vol_cm3 = round(abs(float(skin_tm.volume)) / 1000.0, 3) if skin_tm.is_watertight else 0.0
    core_vol_cm3 = round(abs(float(core_tm.volume)) / 1000.0, 3) if core_tm.is_watertight else 0.0
    total_vol_cm3 = round(
        abs(float(mesh.volume)) / 1000.0 if mesh.is_watertight else (skin_vol_cm3 + core_vol_cm3),
        3,
    )
    skin_mass_g = round(skin_vol_cm3 * (shell_mat.density_kg_m3 / 1000.0), 2)
    core_density = float(comp["density_kg_m3"]) if fw.enabled else float(struct_mat.density_kg_m3)
    core_mass_g = round(core_vol_cm3 * (core_density / 1000.0), 2)

    shell_hdt_c = float(SHELL_HDT_C.get(shell_mat.id, 65.0))
    peak_exo_c = float(fill.exotherm_c)
    thermal_safe = peak_exo_c <= shell_hdt_c + 5.0
    cure_hours = float(fill.cure_hours)
    pour_lifts = 2 if (not thermal_safe or core_vol_cm3 > 120.0) else 1

    eff_pour_mm = resolve_effective_pour_port_mm(fw)
    vascular_rep = meta.get("vascular_report") if isinstance(meta.get("vascular_report"), dict) else None

    exotherm_schedule: Dict[str, Any] = {
        "fill_material_id": fill.id,
        "fill_name": fill.name,
        "peak_exotherm_c": peak_exo_c,
        "shell_hdt_c": shell_hdt_c,
        "thermal_safe": thermal_safe,
        "cure_hours": cure_hours,
        "recommended_pour_lifts": pour_lifts,
        "stages": [
            {
                "stage": "1_initial_pour_gel",
                "time_window_h": f"0.0 - {round(min(1.0, cure_hours * 0.15), 2)} h",
                "target_temp_c": round(min(shell_hdt_c - 5.0, 25.0 + 0.35 * (peak_exo_c - 25.0)), 1),
                "action": (
                    f"Pour in {pour_lifts} lift(s) through Ø{eff_pour_mm:.1f} mm port; bleed air via "
                    f"{int(fw.num_vents)} vent(s) Ø{float(fw.vent_hole_mm):.1f} mm."
                ),
            },
            {
                "stage": "2_exotherm_peak_control",
                "time_window_h": f"{round(min(1.0, cure_hours * 0.15), 2)} - {round(max(1.5, cure_hours * 0.45), 2)} h",
                "target_temp_c": round(peak_exo_c, 1),
                "action": (
                    "Monitor shell temperature; allow passive/fan cooling so cortical skin stays below "
                    f"HDT {shell_hdt_c:.0f}°C."
                ),
            },
            {
                "stage": "3_structural_post_cure",
                "time_window_h": f"{round(max(1.5, cure_hours * 0.45), 2)} - {round(cure_hours, 2)} h",
                "target_temp_c": round(min(shell_hdt_c - 10.0, 45.0), 1),
                "action": (
                    "Maintain dimensional fixturing until full cross-linking; seal/trim ports after cure."
                ),
            },
        ],
    }

    manufacturing_steps: List[Dict[str, Any]] = [
        {
            "step": 1,
            "phase": "Cortical Skin Fabrication",
            "target_file": "cortical_skin.stl",
            "material": shell_mat.name,
            "process": shell_mat.process,
            "details": (
                f"Print outer cortical skin ({eff_skin_mm:.2f} mm wall, nozzle Ø{float(spec.bionic.nozzle_mm):.2f} mm, "
                f"100% perimeter sealing) on profile '{spec.bionic.printer_profile}'."
            ),
        },
        {
            "step": 2,
            "phase": "Wolff & Continuous Reinforcement Placement",
            "target_file": "wolff_fiber_paths.json",
            "material": reinf.name,
            "details": (
                f"Align {len(wolff_payload['lines'])} Wolff stress trajectories / "
                f"{'continuous Ø' + str(fw.rebar_diameter_mm) + ' mm rods' if fw.rebar_channels or reinf.needs_rebar_channels else str(comp['effective_vol_pct']) + '% chopped reinforcement'}."
            ),
        },
        {
            "step": 3,
            "phase": "Core Body Casting / Multi-Material Infill",
            "target_file": "core_body.stl",
            "material": fill.name if fw.enabled else struct_mat.name,
            "details": (
                f"Prepare {core_mass_g:.1f} g core ({core_vol_cm3:.2f} cm3); inject along {fw.pour_axis} axis "
                f"via Ø{eff_pour_mm:.1f} mm port with {int(fw.num_vents)} vent(s)."
            ),
        },
        {
            "step": 4,
            "phase": "Exotherm Curing Schedule",
            "target_file": "organ_recipe.json",
            "details": (
                f"Cure for {cure_hours:.1f} h in {pour_lifts} lift(s); peak exotherm {peak_exo_c:.0f}°C vs "
                f"skin HDT {shell_hdt_c:.0f}°C ({'OK' if thermal_safe else 'THERMAL_CAUTION'})."
            ),
        },
    ]

    organ_recipe: Dict[str, Any] = {
        "schema_version": "biotop_organ_recipe_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "project_name": spec.project_name,
        "archetype": spec.bionic.archetype,
        "design_scope": getattr(spec.bionic, "design_scope", "conceptual"),
        "print_structure_mode": getattr(spec.bionic, "print_structure_mode", "auto"),
        "skin_core_split": {
            "skin_thickness_mm": eff_skin_mm,
            "skin_volume_cm3": skin_vol_cm3,
            "core_volume_cm3": core_vol_cm3,
            "total_volume_cm3": total_vol_cm3,
            "skin_mass_g": skin_mass_g,
            "core_mass_g": core_mass_g,
            "skin_material": {"id": shell_mat.id, "name": shell_mat.name, "process": shell_mat.process, "hdt_c": shell_hdt_c},
            "core_material": {
                "id": fill.id if fw.enabled else struct_mat.id,
                "name": fill.name if fw.enabled else struct_mat.name,
                "composite_E_mpa": float(comp["E_mpa"]) if fw.enabled else float(struct_mat.E_mpa),
            },
            "reinforcement": {
                "id": reinf.id,
                "name": reinf.name,
                "kind": reinf.kind,
                "vol_pct": float(comp["effective_vol_pct"]),
            },
        },
        "manufacturing_steps": manufacturing_steps,
        "exotherm_curing_schedule": exotherm_schedule,
        "vascular_and_formwork_ports": {
            "formwork_enabled": bool(fw.enabled),
            "formwork_mode": fw.mode,
            "pour_axis": fw.pour_axis,
            "pour_port_mm": round(eff_pour_mm, 2),
            "vent_hole_mm": float(fw.vent_hole_mm),
            "num_vents": int(fw.num_vents),
            "rebar_channels": bool(fw.rebar_channels or reinf.needs_rebar_channels),
            "rebar_diameter_mm": float(fw.rebar_diameter_mm),
            "drain_holes_enabled": bool(getattr(spec.bionic, "drain_holes_enabled", False)),
            "murray_vascular_channels": bool(getattr(spec.bionic, "murray_vascular_channels", False)),
            "vascular_root_mm": float(getattr(spec.bionic, "vascular_root_mm", 4.0)),
            "vascular_report": vascular_rep,
        },
        "wolff_summary": {
            "lines_count": len(wolff_payload["lines"]),
            "tension_lines": wolff_payload["tension_lines"],
            "compression_lines": wolff_payload["compression_lines"],
            "mean_alignment_score": wolff_payload["mean_alignment_score"],
        },
        "solver_summary": {
            k: meta[k]
            for k in (
                "safety_factor",
                "max_von_mises_mpa",
                "stress_concentration_kt",
                "first_eigenfreq_hz",
                "buckling_load_factor",
                "volume_cm3",
                "mass_g",
            )
            if k in meta
        },
        "bundle_files": [
            "cortical_skin.stl",
            "core_body.stl",
            "wolff_fiber_paths.json",
            "organ_recipe.json",
        ],
    }
    recipe_path.write_text(json.dumps(organ_recipe, indent=2, ensure_ascii=False), encoding="utf-8")

    zip_path = out_dir / "organ_recipe_bundle.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(skin_path, arcname="cortical_skin.stl")
        zf.write(core_path, arcname="core_body.stl")
        zf.write(wolff_path, arcname="wolff_fiber_paths.json")
        zf.write(recipe_path, arcname="organ_recipe.json")
    return zip_path

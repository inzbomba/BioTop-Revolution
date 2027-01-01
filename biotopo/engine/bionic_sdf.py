"""Biomimetic SDF Generator: High-Resolution Tight-Bounds Synthesis, Plant Morphogenesis & Precision B-Rep Finish."""

from __future__ import annotations
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)
import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates
from skimage.measure import marching_cubes
import trimesh

from biotopo.engine.bionic_advanced import (
    _is_cellular_foam_material,
    render_plate_stress_map_top,
)
from biotopo.engine.gpu_kernels_wgpu import gpu_capsule_sdf_field, is_wgpu_compute_ready
from biotopo.engine.narrow_band_sdf import evaluate_narrow_band_sdf, has_numba
from biotopo.engine.sparse_block_sdf import extract_sdf_mesh
from biotopo.engine.formwork import (
    MOLD_BUILDER_MODES,
    apply_drain_holes_brep,
    apply_formwork_brep_finish,
    apply_formwork_shell_sdf,
    apply_universal_hollow_shell_sdf,
    build_casting_mold,
    build_open_top_mold,
    build_removable_mold,
    collect_cavity_drain_points,
    compute_exact_euclidean_sdf,
)
from biotopo.print3d.profiles import compute_wall_from_perimeters
from biotopo.engine import memory_room
from biotopo.engine.cancel import check_cancelled
from biotopo.engine.precision import (
    apply_precision_cad_finish,
    resolve_architecture_zones,
    zone_to_manifold,
)
from biotopo.formwork_materials import compute_formwork_engineering_report
from biotopo.engine.topo_solver import (
    _capsule_arch_sdf,
    _deflect_midpoint_around_obstacles,
    _eval_segment_capsules,
    _eval_stroke_direct,
    _grid_axes_if_regular,
    _is_exact_thickness_solid_body,
    _is_pocket_cutout_stroke,
    _load_zone_adds_boss,
    _point_hits_keepout,
    _stroke_aabb_bounds,
    _stroke_passes_above_flat_top,
    _stroke_samples,
    _stroke_sdf_single,
    apply_effective_load_direction,
    bionic_solid_body_sdf,
    build_bionic_member_gussets_sdf,
    build_fem_metrics,
    build_ground_contact_pads_sdf,
    shrinking_smoothing,
    build_skeletal_truss_sdf,
    compute_clip_envelope,
    compute_fem_domain_bounds,
    compute_tight_active_bounds,
    added_branches,
    effective_spatial_freedom,
    evaluate_ground_contact_stress_grid,
    evaluate_strokes_sdf,
    joint_blend,
    get_effective_structural_material,
    get_grid_resolution,
    has_explicit_stroke_skeleton,
    inset_explicit_plate,
    is_architectural_or_room_spec,
    resolve_active_construction_modes,
    run_fem_analysis_and_optimization,
    solve_bionic_topology,
    stress_to_colormap_rgba,
    stroke_sdf_slice,
    zone_sdf,
)
from biotopo.models import (
    BASE_INTERNAL_CORE_MODES,
    BionicSpec,
    FunctionalZone,
    OrganicStroke,
    get_ground_contact_zones,
    get_ground_plane_z,
)
from biotopo.notices import attach, names, notice, pl_num, voxel_limit_notice


def _eval_arch_union_narrow_band(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    arch_specs: List[Tuple[np.ndarray, np.ndarray, np.ndarray, float, float, float, int, float]],
    blend_k: float,
) -> np.ndarray:
    """Evaluate a smooth union of tapered capsule arches using two-level Narrow-Band SDF on regular grids."""
    if not arch_specs:
        return np.full(X.shape, 1e6, dtype=np.float32)

    def _eval_coords(cx: np.ndarray, cy: np.ndarray, cz: np.ndarray) -> np.ndarray:
        acc = np.full(cx.shape, 1e6, dtype=np.float32)
        for p0, p1, off, r0, r1, r_min, n_seg, flare in arch_specs:
            arch = _capsule_arch_sdf(
                cx, cy, cz, p0, p1, off, r0, r1, min_radius_mm=r_min, n_segments=n_seg, flare_amp=flare
            ).astype(np.float32, copy=False)
            acc = _smooth_union(acc, arch, k=blend_k)
        return acc.astype(np.float32, copy=False)

    axes = _grid_axes_if_regular(X, Y, Z)
    if axes is not None and X.size >= 32_768:
        min_r_all = min(float(item[5]) for item in arch_specs)
        st_nb = 3 if min_r_all >= 2.0 * float(voxel_mm) else 2
        far_v = float(min(5e4, max(36.0, float(blend_k) * 5.0, float(voxel_mm) * 8.0)))

        def _nb_fn(pts_xyz: np.ndarray) -> np.ndarray:
            return _eval_coords(pts_xyz[:, 0], pts_xyz[:, 1], pts_xyz[:, 2])

        nb_sdf, _ = evaluate_narrow_band_sdf(
            _nb_fn, _nb_fn, axes[0], axes[1], axes[2], stride=st_nb, band_voxels=3, far_value=far_v
        )
        return nb_sdf.astype(np.float32, copy=False)

    return _eval_coords(X, Y, Z)


def _compute_flair_gain(bionic_flair: float) -> float:
    """Scale B-surface relief/rib amplitude: strictly 0.0 at CAD flair=0, ramping smoothly to 1.45 at 1.0."""
    fl = float(np.clip(bionic_flair, 0.0, 1.0))
    return 0.0 if fl <= 0.02 else (0.08 + 1.37 * fl)


def _smooth_union(d1: np.ndarray, d2: np.ndarray, k: float) -> np.ndarray:
    h = np.maximum(k - np.abs(d1 - d2), 0.0) / max(k, 1e-4)
    return np.minimum(d1, d2) - h * h * k * 0.25


def _smooth_intersect(d1: np.ndarray, d2: np.ndarray, k: float) -> np.ndarray:
    h = np.maximum(k - np.abs(d1 - d2), 0.0) / max(k, 1e-4)
    return np.maximum(d1, d2) + h * h * k * 0.25


def _smooth_subtract(d_cut: np.ndarray, d_base: np.ndarray, k: float) -> np.ndarray:
    h = np.maximum(k - np.abs(-d_cut - d_base), 0.0) / max(k, 1e-4)
    return np.maximum(-d_cut, d_base) + h * h * k * 0.25


def _mask_to_sdf(mask: np.ndarray, voxel_mm: float) -> np.ndarray:
    """Convert boolean region to a continuous signed distance field [mm] (negative inside mask)."""
    from scipy.ndimage import distance_transform_edt

    d_out = distance_transform_edt(~mask, sampling=voxel_mm).astype(np.float32)
    d_in = distance_transform_edt(mask, sampling=voxel_mm).astype(np.float32)
    return (d_out - d_in - np.float32(float(voxel_mm) * 0.5)).astype(np.float32)


def _nyquist_safe_scale(
    scale_mm: float, voxel_mm: float, max_dim_mm: float, min_periods_vox: float = 4.2
) -> float:
    """Clamp pattern wavelength to prevent Nyquist aliasing spikes while staying slider-responsive."""
    return max(float(scale_mm), min_periods_vox * float(voxel_mm), float(max_dim_mm) * 0.022, 4.4)


# D19 Lipschitz upper bounds per SDF pattern (measured max slope × 1.25 safety margin).
SDF_PATTERN_LIPSCHITZ: Dict[str, float] = {
    "solid": 1.0,
    "octet_truss": 1.25,
    "auxetic": 1.25,
    "trabecular_bone": 1.7,
    "voronoi_truss": 1.7,
    "gyroid": 3.0,
    "schwarz_p": 3.0,
    "schwarz_d": 3.0,
    "neovius": 3.0,
    "spinodoid": 4.5,
    "honeycomb_diatom": 5.5,
    "bamboo_nodes": 5.5,
    "plant_venation": 5.5,
    "arboreal_canopy": 6.0,
    "euplectella_glass": 5.5,
    "nautilus_spiral": 10.5,
    "bouligand_helicoid": 10.5,
}

_TPMS_PATTERNS = frozenset(("gyroid", "schwarz_p", "schwarz_d", "neovius"))


def declare_sdf_lipschitz(
    pattern: str,
    *,
    rib_amp_mm: float = 0.0,
    scale_mm: float = 8.0,
    base_lipschitz: float = 1.0,
) -> float:
    """Return a conservative declared Lipschitz constant for a pattern or surface relief."""
    pat = str(pattern or "solid").strip().lower()
    pat_l = float(SDF_PATTERN_LIPSCHITZ.get(pat, 6.0))
    if float(rib_amp_mm) > 0.0:
        relief_l = float(base_lipschitz) + 1.25 * 1.08 * float(rib_amp_mm) * (7.2 / max(float(scale_mm), 2.0))
        return round(max(float(base_lipschitz), relief_l), 3)
    return round(max(float(base_lipschitz), pat_l), 3)


def _domain_mid(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    domain_mid: Optional[Tuple[float, float, float]] = None,
) -> Tuple[float, float, float]:
    if domain_mid is not None:
        return (float(domain_mid[0]), float(domain_mid[1]), float(domain_mid[2]))
    if X.ndim == 3 and X.shape[0] > 0 and X.shape[1] > 0 and X.shape[2] > 0:
        return (
            0.5 * float(X[0, 0, 0] + X[-1, 0, 0]),
            0.5 * float(Y[0, 0, 0] + Y[0, -1, 0]),
            0.5 * float(Z[0, 0, 0] + Z[0, 0, -1]),
        )
    return (
        0.5 * float(np.min(X) + np.max(X)),
        0.5 * float(np.min(Y) + np.max(Y)),
        0.5 * float(np.min(Z) + np.max(Z)),
    )


def _resolve_local_stress_dirs(
    X: np.ndarray,
    principal_dir_field: Optional[np.ndarray],
    fallback_dir: Tuple[float, float, float] = (0.0, 0.0, -1.0),
    blend_weight: float = 0.78,
) -> Optional[Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
    """Return sign-aligned unit trajectory components (ux, uy, uz, ref_vec) blended with fallback_dir, or None."""
    if principal_dir_field is None:
        return None
    pdir = np.asarray(principal_dir_field, dtype=np.float32)
    if pdir.shape != (*X.shape, 3):
        return None
    fb = np.asarray(fallback_dir, dtype=np.float32)
    fb_n = float(np.linalg.norm(fb))
    fb = fb / fb_n if fb_n > 1e-6 else np.array([0.0, 0.0, 1.0], dtype=np.float32)

    px, py, pz = pdir[..., 0], pdir[..., 1], pdir[..., 2]
    p_norm = np.sqrt(px * px + py * py + pz * pz)
    valid = p_norm > np.float32(1e-4)
    if not np.any(valid):
        return None
    inv_n = np.where(valid, np.float32(1.0) / np.maximum(p_norm, np.float32(1e-4)), np.float32(0.0))
    px = px * inv_n
    py = py * inv_n
    pz = pz * inv_n

    dot_fb = px * fb[0] + py * fb[1] + pz * fb[2]
    sgn = np.where(dot_fb < np.float32(0.0), np.float32(-1.0), np.float32(1.0))
    px, py, pz = px * sgn, py * sgn, pz * sgn

    w = np.float32(np.clip(blend_weight, 0.0, 1.0))
    wb = np.float32(1.0) - w
    bx = np.where(valid, w * px + wb * fb[0], fb[0])
    by = np.where(valid, w * py + wb * fb[1], fb[1])
    bz = np.where(valid, w * pz + wb * fb[2], fb[2])
    bn = np.sqrt(bx * bx + by * by + bz * bz)
    inv_b = np.float32(1.0) / np.maximum(bn, np.float32(1e-6))
    return (bx * inv_b).astype(np.float32), (by * inv_b).astype(np.float32), (bz * inv_b).astype(np.float32), fb


def _local_stress_frame_coords(
    dx: np.ndarray,
    dy: np.ndarray,
    dz: np.ndarray,
    ux: np.ndarray,
    uy: np.ndarray,
    uz: np.ndarray,
    fb: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Project (dx, dy, dz) onto a smooth orthonormal frame (u, e1, e2) aligned to local stress u."""
    min_ax = int(np.argmin(np.abs(fb)))
    ref = np.zeros(3, dtype=np.float32)
    ref[min_ax] = np.float32(1.0)
    # e2 = normalize(u x ref)
    c2x = uy * ref[2] - uz * ref[1]
    c2y = uz * ref[0] - ux * ref[2]
    c2z = ux * ref[1] - uy * ref[0]
    n2 = np.sqrt(c2x * c2x + c2y * c2y + c2z * c2z)
    inv_n2 = np.float32(1.0) / np.maximum(n2, np.float32(1e-5))
    e2x, e2y, e2z = c2x * inv_n2, c2y * inv_n2, c2z * inv_n2
    # e1 = e2 x u
    e1x = e2y * uz - e2z * uy
    e1y = e2z * ux - e2x * uz
    e1z = e2x * uy - e2y * ux

    s_ax = ux * dx + uy * dy + uz * dz
    p1 = e1x * dx + e1y * dy + e1z * dz
    p2 = e2x * dx + e2y * dy + e2z * dz
    return s_ax.astype(np.float32), p1.astype(np.float32), p2.astype(np.float32)


def _trabecular_bone_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
    load_dir: Optional[Tuple[float, float, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Anisotropic 6-wave icosahedral cancellous bone field in [-1, 1] aligned to load trajectories (Wolff's Law)."""
    eff_scale = _nyquist_safe_scale(scale_mm, voxel_mm, max_dim_mm)
    k = (2.0 * np.pi) / eff_scale
    Xs, Ys, Zs = X, Y, Z
    local_dirs = _resolve_local_stress_dirs(
        X, principal_dir_field, fallback_dir=load_dir or (0.0, 0.0, -1.0), blend_weight=0.80
    )
    if local_dirs is not None:
        ux, uy, uz, _fb = local_dirs
        mx, my, mz = _domain_mid(X, Y, Z)
        dx_c, dy_c, dz_c = X - mx, Y - my, Z - mz
        proj = ux * dx_c + uy * dy_c + uz * dz_c
        Xs = X - np.float32(0.28) * proj * ux
        Ys = Y - np.float32(0.28) * proj * uy
        Zs = Z - np.float32(0.28) * proj * uz
    elif load_dir is not None:
        ld = np.asarray(load_dir, dtype=np.float32)
        ln = float(np.linalg.norm(ld))
        if ln > 1e-4:
            u = ld / ln
            # Elongate trabecular lamellae ~28% along dominant stress trajectory
            proj = u[0] * X + u[1] * Y + u[2] * Z
            Xs = X - 0.24 * proj * u[0]
            Ys = Y - 0.24 * proj * u[1]
            Zs = Z - 0.24 * proj * u[2]

    phi = 1.61803398875
    norm = 1.0 / np.sqrt(1.0 + phi * phi)
    dirs = [
        (0.0, 1.0 * norm, phi * norm),
        (0.0, -1.0 * norm, phi * norm),
        (1.0 * norm, phi * norm, 0.0),
        (-1.0 * norm, phi * norm, 0.0),
        (phi * norm, 0.0, 1.0 * norm),
        (-phi * norm, 0.0, 1.0 * norm),
    ]
    field = np.zeros_like(X, dtype=np.float32)
    for idx, (nx_d, ny_d, nz_d) in enumerate(dirs):
        field += np.cos(k * (nx_d * Xs + ny_d * Ys + nz_d * Zs) + 0.7 * idx)
    return (field / 3.2).astype(np.float32)


def _plant_venation_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    centers: List[Tuple[float, float, float]],
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
    load_dir: Optional[Tuple[float, float, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """
    True 3D Botanical Leaf Venation Field (Victoria amazonica / fern branching):
    sharp narrow branching herringbone + reticulate ribs in [0, 1] with wide low-valued lamina cells (~0..0.2) between veins.
    """
    mx, my, mz = _domain_mid(X, Y, Z)
    if centers:
        cx = 0.65 * mx + 0.35 * float(np.mean([c[0] for c in centers]))
        cy = 0.65 * my + 0.35 * float(np.mean([c[1] for c in centers]))
        cz = 0.65 * mz + 0.35 * float(np.mean([c[2] for c in centers]))
    else:
        cx, cy, cz = mx, my, mz

    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    dx = X - cx
    dy = Y - cy
    dz = Z - cz

    local_dirs = _resolve_local_stress_dirs(
        X, principal_dir_field, fallback_dir=load_dir or (1.0, 0.0, 0.0), blend_weight=0.72
    )
    if local_dirs is not None:
        ux, uy, uz, fb = local_dirs
        dx, dy, dz = _local_stress_frame_coords(dx, dy, dz, ux, uy, uz, fb)

    k_main = np.pi / max(eff_scale * 1.15, 6.0)
    k_sec = np.pi / max(eff_scale * 0.85, 5.2)

    # Smooth wavy midrib/primary veins + 3D herringbone lateral veins + arched cross-veinlets
    wave_y = dy + 0.22 * eff_scale * np.sin(0.9 * k_main * dx + 0.4 * k_main * dz)
    primary = np.exp(-((np.sin(k_main * wave_y)) ** 2) / 0.085)

    herring_xz = np.exp(-((np.sin(k_sec * (0.68 * dx + 0.73 * dz + 0.25 * dy))) ** 2) / 0.095)
    herring_xz2 = np.exp(-((np.sin(k_sec * (0.68 * dx - 0.73 * dz - 0.25 * dy))) ** 2) / 0.095)
    herring_xy = np.exp(-((np.sin(k_sec * (0.70 * dx + 0.71 * np.abs(dy) + 0.25 * dz))) ** 2) / 0.10)

    vein = np.maximum(np.maximum(primary, 0.94 * herring_xz), np.maximum(0.94 * herring_xz2, 0.88 * herring_xy))
    return np.clip(vein, 0.0, 1.0).astype(np.float32)


def _arboreal_canopy_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    centers: List[Tuple[float, float, float]],
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
    domain_mid: Optional[Tuple[float, float, float]] = None,
    z_bounds: Optional[Tuple[float, float]] = None,
) -> np.ndarray:
    """
    Symmetric 3D Arboreal Canopy / Bifurcating Y-Limb Field in [0, 1]:
    thick sinuous primary boughs lower down, bifurcating diagonally into upper crown filigree with clear open gaps.
    """
    mx, my, mz = _domain_mid(X, Y, Z, domain_mid=domain_mid)
    if z_bounds is not None:
        zmin, zmax = float(z_bounds[0]), float(z_bounds[1])
    elif Z.ndim == 3 and Z.shape[2] > 0:
        zmin = float(Z[0, 0, 0])
        zmax = float(Z[0, 0, -1])
    else:
        zmin = float(np.min(Z))
        zmax = float(np.max(Z))
    zspan = max(12.0, zmax - zmin)
    h_frac = np.clip((Z - zmin) / zspan, 0.0, 1.0)

    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.25, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    dx = X - mx
    dy = Y - my
    dz = Z - mz
    k_trunk = np.pi / max(eff_scale * 1.45, 7.5)
    k_branch = np.pi / max(eff_scale * 0.95, 5.8)

    # Twisted trunk boughs spanning full bottom-to-mid height
    trunk_a = np.exp(-((np.sin(k_trunk * (dy + 0.35 * eff_scale * np.sin(0.8 * k_trunk * dz) + 0.35 * dx))) ** 2) / 0.11)
    trunk_b = np.exp(-((np.sin(k_trunk * (dx + 0.35 * eff_scale * np.cos(0.8 * k_trunk * dz) - 0.35 * dy))) ** 2) / 0.11) * (1.05 - 0.35 * h_frac)

    # Bifurcating angled crown limbs (Y-splits along X-Z and Y-Z)
    bough_1 = np.exp(-((np.sin(k_branch * (0.62 * dx + 0.78 * dz + 0.18 * eff_scale * np.sin(k_branch * dy)))) ** 2) / 0.095)
    bough_2 = np.exp(-((np.sin(k_branch * (0.62 * dx - 0.78 * dz - 0.18 * eff_scale * np.sin(k_branch * dy)))) ** 2) / 0.095)
    crown_cross = np.exp(-((np.sin(1.35 * k_branch * (0.72 * dy + 0.69 * dz))) ** 2) / 0.105) * (0.35 + 0.65 * h_frac)

    combined = np.maximum(np.maximum(trunk_a * 0.92, trunk_b), np.maximum(np.maximum(bough_1, bough_2), crown_cross * 0.86))
    return np.clip(combined, 0.0, 1.0).astype(np.float32)


def _bamboo_culm_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
) -> np.ndarray:
    """Centered Botanical Bamboo Culm Field: sharp transverse node collars + crisp vascular culm flutes in [0, 1]."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.0)
    cx, cy, cz = _domain_mid(X, Y, Z)
    dx = X - cx
    dy = Y - cy
    dz = Z - cz

    k_node = np.pi / max(8.0, eff_scale * 1.65)
    k_flute = np.pi / max(5.2, eff_scale * 0.78)
    k_diag = np.pi / max(6.5, eff_scale * 1.25)

    # Crisp periodic bamboo diaphragm rings perpendicular to vertical growth AND along span
    nodes_z = np.exp(-((np.cos(k_node * dz)) ** 2) / 0.065)
    nodes_x = np.exp(-((np.cos(k_node * 0.75 * dx)) ** 2) / 0.07) * 0.85
    # Crisp fluted vertical culm fibers (sharp troughs & ridges along Y and X)
    flutes_y = np.exp(-((np.sin(k_flute * dy)) ** 2) / 0.11)
    flutes_x = np.exp(-((np.sin(k_diag * dx + 0.25 * np.sin(2.0 * k_node * dz))) ** 2) / 0.11)

    combined = np.maximum(np.maximum(nodes_z, nodes_x), 0.84 * np.maximum(flutes_y, flutes_x))
    return np.clip(combined, 0.0, 1.0).astype(np.float32)


def _gyroid_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
) -> np.ndarray:
    eff_scale = _nyquist_safe_scale(scale_mm, voxel_mm, max_dim_mm)
    k = (2.0 * np.pi) / eff_scale
    g = np.sin(k * X) * np.cos(k * Y) + np.sin(k * Y) * np.cos(k * Z) + np.sin(k * Z) * np.cos(k * X)
    return np.clip(1.0 - np.abs(g) / 1.35, 0.0, 1.0).astype(np.float32)


def _schwarz_p_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
) -> np.ndarray:
    eff_scale = _nyquist_safe_scale(scale_mm, voxel_mm, max_dim_mm)
    k = (2.0 * np.pi) / eff_scale
    p = np.cos(k * X) + np.cos(k * Y) + np.cos(k * Z)
    return np.clip(1.0 - np.abs(p) / 1.65, 0.0, 1.0).astype(np.float32)


def _schwarz_d_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
) -> np.ndarray:
    """Schwarz Diamond (D) TPMS ridge field in [0, 1], optimal for shear & overhang-free printing."""
    eff_scale = _nyquist_safe_scale(scale_mm, voxel_mm, max_dim_mm)
    k = (2.0 * np.pi) / eff_scale
    kx, ky, kz = k * X, k * Y, k * Z
    sx, cx = np.sin(kx), np.cos(kx)
    sy, cy = np.sin(ky), np.cos(ky)
    sz, cz = np.sin(kz), np.cos(kz)
    d = sx * sy * sz + sx * cy * cz + cx * sy * cz + cx * cy * sz
    return np.clip(1.0 - np.abs(d) / 0.95, 0.0, 1.0).astype(np.float32)


def spinodoid_waves(
    load_dir: Optional[Tuple[float, float, float]] = None, n_waves: int = 24, lean: float = 0.45, seed: int = 4219
) -> Tuple[np.ndarray, np.ndarray, np.random.Generator]:
    """(unit wave vectors, load axis, generator for the phases) of a spinodoid whose walls run along `load_dir`; `lean`: how far they may lean from it (sine)."""
    if load_dir is not None:
        u3 = np.asarray(load_dir, dtype=np.float64)
        n3 = float(np.linalg.norm(u3))
        u3 = u3 / n3 if n3 > 1e-6 else np.array([0.0, 0.0, 1.0], dtype=np.float64)
    else:
        u3 = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    ref = np.array([1.0, 0.0, 0.0], dtype=np.float64) if abs(u3[0]) < 0.85 else np.array([0.0, 1.0, 0.0], dtype=np.float64)
    u1 = np.cross(u3, ref)
    u1 /= max(float(np.linalg.norm(u1)), 1e-8)
    u2 = np.cross(u3, u1)
    u2 /= max(float(np.linalg.norm(u2)), 1e-8)

    rng = np.random.default_rng(seed)
    theta = rng.uniform(0.0, 2.0 * np.pi, size=n_waves)
    z_comp = rng.uniform(-lean, lean, size=n_waves)
    r_eq = np.sqrt(np.maximum(1.0 - z_comp * z_comp, 0.0))
    dirs = (
        r_eq[:, None] * (np.cos(theta)[:, None] * u1[None, :] + np.sin(theta)[:, None] * u2[None, :])
        + z_comp[:, None] * u3[None, :]
    )
    return dirs, u3, rng


def _spinodoid_wave_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    eff_scale: float,
    load_dir: Optional[Tuple[float, float, float]] = None,
    n_waves: int = 24,
    periodic_domain_mm: Optional[float] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Anisotropic Gaussian random wave field (spinodoid) aligned with primary load trajectory."""
    dirs, u3, rng = spinodoid_waves(load_dir, n_waves)

    k_vecs: List[Tuple[float, float, float]] = []
    if periodic_domain_mm is not None and periodic_domain_mm > 1e-6:
        L = float(periodic_domain_mm)
        k_base = (2.0 * np.pi) / L
        ratio = L / max(float(eff_scale), 1e-6)
        seen = set()
        for d_vec in dirs:
            m = tuple(int(round(ratio * float(c))) for c in d_vec)
            if m == (0, 0, 0):
                continue
            canon = min(m, (-m[0], -m[1], -m[2]))
            if canon not in seen:
                seen.add(canon)
                k_vecs.append((m[0] * k_base, m[1] * k_base, m[2] * k_base))
        if len(k_vecs) < 12:
            m_rad = max(1, int(round(ratio)))
            for mx in range(-m_rad, m_rad + 1):
                for my in range(-m_rad, m_rad + 1):
                    for mz in range(-m_rad, m_rad + 1):
                        m = (mx, my, mz)
                        if m == (0, 0, 0):
                            continue
                        norm_m = float(np.sqrt(mx * mx + my * my + mz * mz))
                        if norm_m < 0.5 * m_rad or norm_m > 1.5 * m_rad:
                            continue
                        dot_u3 = abs((mx * u3[0] + my * u3[1] + mz * u3[2]) / norm_m)
                        if dot_u3 > 0.5:
                            continue
                        canon = min(m, (-mx, -my, -mz))
                        if canon not in seen:
                            seen.add(canon)
                            k_vecs.append((mx * k_base, my * k_base, mz * k_base))
                        if len(k_vecs) >= 16:
                            break
                    if len(k_vecs) >= 16:
                        break
                if len(k_vecs) >= 16:
                    break
    else:
        k_mag = (2.0 * np.pi) / max(float(eff_scale), 1e-6)
        k_vecs = [(float(d_vec[0]) * k_mag, float(d_vec[1]) * k_mag, float(d_vec[2]) * k_mag) for d_vec in dirs]

    phases = rng.uniform(0.0, 2.0 * np.pi, size=len(k_vecs))
    Xw, Yw, Zw = X, Y, Z
    if periodic_domain_mm is None and principal_dir_field is not None:
        local_dirs = _resolve_local_stress_dirs(
            X, principal_dir_field, fallback_dir=tuple(float(v) for v in u3), blend_weight=0.76
        )
        if local_dirs is not None:
            ux, uy, uz, _fb = local_dirs
            mx, my, mz = _domain_mid(X, Y, Z)
            proj = ux * (X - mx) + uy * (Y - my) + uz * (Z - mz)
            Xw = (X - np.float32(0.30) * proj * ux).astype(np.float32)
            Yw = (Y - np.float32(0.30) * proj * uy).astype(np.float32)
            Zw = (Z - np.float32(0.30) * proj * uz).astype(np.float32)
    phi = np.zeros(X.shape, dtype=np.float32)
    for (kx, ky, kz), ph in zip(k_vecs, phases):
        phi += np.cos(np.float32(kx) * Xw + np.float32(ky) * Yw + np.float32(kz) * Zw + np.float32(ph))
    if len(k_vecs) > 0:
        phi *= np.float32(np.sqrt(2.0 / float(len(k_vecs))))
    return phi


def _spinodoid_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
    load_dir: Optional[Tuple[float, float, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Spinodoid anisotropic non-periodic ridge field in [0, 1]."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.05, voxel_mm, max_dim_mm, min_periods_vox=5.0)
    phi = _spinodoid_wave_field(
        X, Y, Z, eff_scale, load_dir=load_dir, principal_dir_field=principal_dir_field
    )
    return np.clip(0.5 + 0.35 * phi, 0.0, 1.0).astype(np.float32)


def _auxetic_unit_cell_dist_norm(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    eff_scale: float,
) -> np.ndarray:
    """Normalized Euclidean distance to 3D cubic-symmetric re-entrant auxetic strut skeleton."""
    inv_s = np.float32(1.0 / max(float(eff_scale), 1e-6))
    u = np.abs(np.mod(X * inv_s + np.float32(0.5), np.float32(1.0)) - np.float32(0.5))
    v = np.abs(np.mod(Y * inv_s + np.float32(0.5), np.float32(1.0)) - np.float32(0.5))
    w = np.abs(np.mod(Z * inv_s + np.float32(0.5), np.float32(1.0)) - np.float32(0.5))

    nodes = {
        "Px": (0.28, 0.0, 0.0),
        "Py": (0.0, 0.28, 0.0),
        "Pz": (0.0, 0.0, 0.28),
        "Exy": (0.44, 0.44, 0.0),
        "Eyz": (0.0, 0.44, 0.44),
        "Exz": (0.44, 0.0, 0.44),
        "Bx": (0.5, 0.0, 0.0),
        "By": (0.0, 0.5, 0.0),
        "Bz": (0.0, 0.0, 0.5),
    }
    segs = (
        ("Px", "Exy"),
        ("Py", "Exy"),
        ("Py", "Eyz"),
        ("Pz", "Eyz"),
        ("Pz", "Exz"),
        ("Px", "Exz"),
        ("Px", "Bx"),
        ("Py", "By"),
        ("Pz", "Bz"),
    )

    d2_min = np.full(u.shape, 1e6, dtype=np.float32)
    for na, nb in segs:
        ax, ay, az = nodes[na]
        bx, by, bz = nodes[nb]
        abx = np.float32(bx - ax)
        aby = np.float32(by - ay)
        abz = np.float32(bz - az)
        ab2 = np.float32(max(float(abx * abx + aby * aby + abz * abz), 1e-8))
        du = u - np.float32(ax)
        dv = v - np.float32(ay)
        dw = w - np.float32(az)
        t = np.clip((du * abx + dv * aby + dw * abz) / ab2, np.float32(0.0), np.float32(1.0))
        rx = du - t * abx
        ry = dv - t * aby
        rz = dw - t * abz
        d2 = rx * rx + ry * ry + rz * rz
        d2_min = np.minimum(d2_min, d2)

    return np.sqrt(np.maximum(d2_min, np.float32(0.0))).astype(np.float32)


def _auxetic_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
) -> np.ndarray:
    """3D re-entrant auxetic negative-Poisson ridge field in [0, 1]."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.25, voxel_mm, max_dim_mm, min_periods_vox=6.0)
    d_norm = _auxetic_unit_cell_dist_norm(X, Y, Z, eff_scale)
    return np.clip(1.0 - d_norm / np.float32(0.16), 0.0, 1.0).astype(np.float32)


def _honeycomb_diatom_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    centers: List[Tuple[float, float, float]],
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
) -> np.ndarray:
    """Honeycomb hex lattice fused with concentric Arachnoidiscus diatom silica ribs in [0, 1]."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    mx, my, mz = _domain_mid(X, Y, Z)
    if centers:
        cx = 0.65 * mx + 0.35 * float(np.mean([c[0] for c in centers]))
        cy = 0.65 * my + 0.35 * float(np.mean([c[1] for c in centers]))
        cz = 0.65 * mz + 0.35 * float(np.mean([c[2] for c in centers]))
    else:
        cx, cy, cz = mx, my, mz
    k = np.pi / max(eff_scale * 0.95, 5.2)
    dx, dy, dz = X - cx, Y - cy, Z - cz
    u1 = dx
    u2 = -0.5 * dx + 0.8660254 * dy
    u3 = -0.5 * dx - 0.8660254 * dy
    hex_xy = 1.0 - np.power(np.abs(np.sin(k * u1) * np.sin(k * u2) * np.sin(k * u3)), 0.45)
    v1 = dz
    v2 = -0.5 * dz + 0.8660254 * dx
    v3 = -0.5 * dz - 0.8660254 * dx
    hex_xz = 1.0 - np.power(np.abs(np.sin(k * v1) * np.sin(k * v2) * np.sin(k * v3)), 0.45)
    hex_wall = np.maximum(hex_xy, 0.85 * hex_xz)
    r_xy = np.sqrt(dx * dx + dy * dy + 0.35 * dz * dz)
    diatom_ring = np.exp(-((np.sin(0.65 * k * r_xy)) ** 2) / 0.12)
    return np.clip(np.maximum(hex_wall * 0.92, diatom_ring * 0.88), 0.0, 1.0).astype(np.float32)


def _nautilus_spiral_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    centers: List[Tuple[float, float, float]],
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
) -> np.ndarray:
    """Logarithmic Fibonacci nautilus spiral ribs + arched chamber septa in [0, 1]."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    mx, my, mz = _domain_mid(X, Y, Z)
    if centers:
        cx = 0.65 * mx + 0.35 * float(np.mean([c[0] for c in centers]))
        cy = 0.65 * my + 0.35 * float(np.mean([c[1] for c in centers]))
        cz = 0.65 * mz + 0.35 * float(np.mean([c[2] for c in centers]))
    else:
        cx, cy, cz = mx, my, mz
    dx, dy, dz = X - cx, Y - cy, Z - cz
    k = np.pi / max(eff_scale * 0.95, 5.2)
    r = np.sqrt(dx * dx + dy * dy) + 0.12 * eff_scale
    theta = np.arctan2(dy, dx)
    spiral = np.exp(-((np.sin(3.0 * theta - 2.6 * np.log(r / eff_scale + 1.0) + 0.45 * k * dz)) ** 2) / 0.11)
    septa = np.exp(-((np.sin(k * (r + 0.25 * eff_scale * np.cos(2.0 * theta + 0.5 * k * dz)))) ** 2) / 0.12)
    r_xz = np.sqrt(dx * dx + dz * dz) + 0.12 * eff_scale
    theta_xz = np.arctan2(dz, dx)
    septa_xz = np.exp(-((np.sin(0.85 * k * (r_xz + 0.2 * eff_scale * np.cos(2.0 * theta_xz)))) ** 2) / 0.13)
    return np.clip(np.maximum(spiral, np.maximum(0.88 * septa, 0.80 * septa_xz)), 0.0, 1.0).astype(np.float32)


def _euplectella_glass_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
) -> np.ndarray:
    """Euplectella aspergillum (Venus' flower basket) orthogonal + double-diagonal +-45deg lattice in [0, 1]."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    k = np.pi / max(eff_scale * 0.95, 5.2)
    ortho = np.maximum(np.exp(-((np.sin(k * X)) ** 2) / 0.09), np.exp(-((np.sin(k * Z)) ** 2) / 0.09))
    diag1 = np.exp(-((np.sin(0.7071 * k * (X + Y + Z))) ** 2) / 0.095)
    diag2 = np.exp(-((np.sin(0.7071 * k * (X - Y + Z))) ** 2) / 0.095)
    helical = np.exp(-((np.sin(0.7071 * k * (Y + Z - X))) ** 2) / 0.10)
    return np.clip(np.maximum(0.88 * ortho, np.maximum(diag1, np.maximum(diag2, 0.85 * helical))), 0.0, 1.0).astype(np.float32)


def _bouligand_helicoid_field(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float = 1.0,
    max_dim_mm: float = 120.0,
    load_dir: Optional[Tuple[float, float, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Bouligand helicoidal fiber-ply armor (mantis shrimp dactyl club) with interlayer bridges in [0, 1]."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    k = np.pi / max(eff_scale * 0.95, 5.2)
    local_dirs = _resolve_local_stress_dirs(
        X, principal_dir_field, fallback_dir=load_dir or (0.0, 0.0, 1.0), blend_weight=0.72
    )
    if local_dirs is not None:
        ux, uy, uz, fb = local_dirs
        s_ax, p1, p2 = _local_stress_frame_coords(X, Y, Z, ux, uy, uz, fb)
        stack_coord = np.float32(0.35) * Z + np.float32(0.65) * s_ax
        angle = (np.pi / max(eff_scale * 1.35, 7.0)) * stack_coord
        ca, sa = np.cos(angle), np.sin(angle)
        u_rot = p1 * ca + p2 * sa
        v_rot = -p1 * sa + p2 * ca
        helicoid = np.exp(-((np.sin(k * u_rot)) ** 2) / 0.105)
        cross_bridge = np.exp(-(((np.sin(0.65 * k * v_rot)) ** 2 + (np.sin(0.65 * k * stack_coord)) ** 2) / 0.14))
        return np.clip(np.maximum(helicoid, 0.85 * cross_bridge), 0.0, 1.0).astype(np.float32)

    angle = (np.pi / max(eff_scale * 1.35, 7.0)) * Z
    ca, sa = np.cos(angle), np.sin(angle)
    u_rot = X * ca + Y * sa
    v_rot = -X * sa + Y * ca
    helicoid = np.exp(-((np.sin(k * u_rot)) ** 2) / 0.105)
    cross_bridge = np.exp(-(((np.sin(0.65 * k * v_rot)) ** 2 + (np.sin(0.65 * k * Z)) ** 2) / 0.14))
    return np.clip(np.maximum(helicoid, 0.85 * cross_bridge), 0.0, 1.0).astype(np.float32)


_ALL_SINGLE_PATTERNS = {
    "solid",
    "trabecular_bone",
    "plant_venation",
    "arboreal_canopy",
    "bamboo_nodes",
    "voronoi_truss",
    "gyroid",
    "schwarz_p",
    "schwarz_d",
    "spinodoid",
    "auxetic",
    "octet_truss",
    "honeycomb_diatom",
    "nautilus_spiral",
    "euplectella_glass",
    "bouligand_helicoid",
}


def _resolve_active_patterns(pattern: str, patterns_mix: Optional[List[str]] = None) -> List[str]:
    if pattern == "auto_supreme":
        return ["auto_supreme"]
    cleaned = [p for p in (patterns_mix or []) if p in _ALL_SINGLE_PATTERNS and p != "solid"]
    if len(cleaned) >= 2 or pattern == "hybrid_mix":
        return cleaned if len(cleaned) >= 2 else (cleaned if cleaned else ["trabecular_bone", "plant_venation", "gyroid"])
    return [pattern]


def _eval_single_surface_relief_field(
    pattern: str,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    centers: List[Tuple[float, float, float]],
    voxel_mm: float,
    max_dim_mm: float,
    load_dir: Optional[Tuple[float, float, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    if pattern == "bamboo_nodes":
        return _bamboo_culm_field(X, Y, Z, scale_mm, voxel_mm, max_dim_mm)
    if pattern == "arboreal_canopy":
        return _arboreal_canopy_field(X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm)
    if pattern in ("trabecular_bone", "voronoi_truss"):
        raw = _trabecular_bone_field(
            X, Y, Z, scale_mm, voxel_mm, max_dim_mm, load_dir=load_dir, principal_dir_field=principal_dir_field
        )
        return np.clip(1.0 - np.abs(raw) * 1.15, 0.0, 1.0).astype(np.float32)
    if pattern == "gyroid":
        return _gyroid_field(X, Y, Z, scale_mm, voxel_mm, max_dim_mm)
    if pattern == "schwarz_p":
        return _schwarz_p_field(X, Y, Z, scale_mm, voxel_mm, max_dim_mm)
    if pattern == "schwarz_d":
        return _schwarz_d_field(X, Y, Z, scale_mm, voxel_mm, max_dim_mm)
    if pattern == "spinodoid":
        return _spinodoid_field(
            X, Y, Z, scale_mm, voxel_mm, max_dim_mm, load_dir=load_dir, principal_dir_field=principal_dir_field
        )
    if pattern == "auxetic":
        return _auxetic_field(X, Y, Z, scale_mm, voxel_mm, max_dim_mm)
    if pattern == "octet_truss":
        eff_scale = _nyquist_safe_scale(scale_mm, voxel_mm, max_dim_mm)
        d_oct = _octet_truss_sdf(X, Y, Z, eff_scale, voxel_mm, max_dim_mm, max(voxel_mm * 0.9, eff_scale * 0.08))
        return np.clip(1.0 - np.maximum(d_oct, 0.0) / max(eff_scale * 0.25, 1.0), 0.0, 1.0).astype(np.float32)
    if pattern == "honeycomb_diatom":
        return _honeycomb_diatom_field(X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm)
    if pattern == "nautilus_spiral":
        return _nautilus_spiral_field(X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm)
    if pattern == "euplectella_glass":
        return _euplectella_glass_field(X, Y, Z, scale_mm, voxel_mm, max_dim_mm)
    if pattern == "bouligand_helicoid":
        return _bouligand_helicoid_field(
            X, Y, Z, scale_mm, voxel_mm, max_dim_mm, load_dir=load_dir, principal_dir_field=principal_dir_field
        )
    return _plant_venation_field(
        X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm, load_dir=load_dir, principal_dir_field=principal_dir_field
    )


def _compute_auto_supreme_weights(
    shape: Tuple[int, ...],
    rho_fem: Optional[np.ndarray],
    vm_highres: Optional[np.ndarray],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    if rho_fem is not None and vm_highres is not None:
        vm_ref = max(float(np.percentile(vm_highres, 92)) if vm_highres.size > 0 else 1.0, 0.1)
        drive = np.clip(0.55 * rho_fem + 0.45 * (vm_highres / vm_ref), 0.0, 1.0).astype(np.float32)
    elif rho_fem is not None:
        drive = np.clip(rho_fem, 0.0, 1.0).astype(np.float32)
    else:
        drive = np.full(shape, 0.5, dtype=np.float32)
    w_high = np.clip((drive - 0.52) * 2.5, 0.0, 1.0).astype(np.float32)
    w_low = (1.0 - w_high).astype(np.float32)
    w_mid = (4.0 * w_high * w_low).astype(np.float32)
    w_sum = np.maximum(w_high + w_mid + w_low, 1e-4).astype(np.float32)
    return w_high, w_mid, w_low, w_sum


def _compute_pattern_mix_weights(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    n_pats: int,
    scale_mm: float,
    rho_fem: Optional[np.ndarray] = None,
    vm_highres: Optional[np.ndarray] = None,
) -> np.ndarray:
    """
    Smooth spatially + FEM-stress partitioned weights of shape (n_pats, *X.shape) summing to 1.0.
    Prevents N-pattern mixing (up to all 11 checkboxes) from washing out relief or clogging lattices solid.
    """
    n_pats = max(1, int(n_pats))
    if n_pats == 1:
        return np.ones((1, *X.shape), dtype=np.float32)

    if rho_fem is not None and vm_highres is not None:
        vm_ref = max(float(np.percentile(vm_highres, 92)) if vm_highres.size > 0 else 1.0, 0.1)
        stress_axis = np.clip(0.55 * rho_fem + 0.45 * (vm_highres / vm_ref), 0.0, 1.0)
    elif rho_fem is not None:
        stress_axis = np.clip(rho_fem, 0.0, 1.0)
    else:
        stress_axis = np.full(X.shape, 0.5, dtype=np.float32)

    macro_k = (2.0 * np.pi) / max(float(scale_mm) * 4.2, 26.0)
    spatial_phase = (
        0.5
        + 0.28 * np.sin(macro_k * X + 0.45 * macro_k * Z)
        + 0.22 * np.cos(macro_k * Y - 0.35 * macro_k * X)
    )
    mix_coord = np.clip(0.52 * stress_axis + 0.48 * spatial_phase, 0.0, 1.0).astype(np.float32)

    centers_t = np.linspace(0.0, 1.0, n_pats, dtype=np.float32)
    sigma = max(0.14, 0.72 / float(n_pats))
    logits = np.stack([-((mix_coord - t_i) ** 2) / (2.0 * sigma * sigma) for t_i in centers_t], axis=0)
    logits = logits - np.max(logits, axis=0, keepdims=True)
    exp_w = np.exp(logits).astype(np.float32)
    return (exp_w / np.maximum(np.sum(exp_w, axis=0, keepdims=True), 1e-5)).astype(np.float32)


def _evaluate_surface_relief_field(
    pattern: str,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    centers: List[Tuple[float, float, float]],
    voxel_mm: float,
    max_dim_mm: float,
    load_dir: Optional[Tuple[float, float, float]] = None,
    patterns_mix: Optional[List[str]] = None,
    rho_fem: Optional[np.ndarray] = None,
    vm_highres: Optional[np.ndarray] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Unified scalar biomimetic ridge field in [0, 1] supporting single, mixed, and auto-supreme strategies."""
    active_pats = _resolve_active_patterns(pattern, patterns_mix)
    if active_pats == ["auto_supreme"]:
        w_high, w_mid, w_low, w_sum = _compute_auto_supreme_weights(X.shape, rho_fem, vm_highres)
        f_bone = _eval_single_surface_relief_field("trabecular_bone", X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm, load_dir, principal_dir_field=principal_dir_field)
        f_bou = _eval_single_surface_relief_field("bouligand_helicoid", X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm, load_dir, principal_dir_field=principal_dir_field)
        f_eup = _eval_single_surface_relief_field("euplectella_glass", X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm, load_dir, principal_dir_field=principal_dir_field)
        f_ven = _eval_single_surface_relief_field("plant_venation", X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm, load_dir, principal_dir_field=principal_dir_field)
        f_gyr = _eval_single_surface_relief_field("gyroid", X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm, load_dir, principal_dir_field=principal_dir_field)
        f_hex = _eval_single_surface_relief_field("honeycomb_diatom", X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm, load_dir, principal_dir_field=principal_dir_field)
        f_high = np.maximum(0.5 * (f_bone + f_bou), 0.72 * np.maximum(f_bone, f_bou))
        f_mid = np.maximum(0.5 * (f_eup + f_ven), 0.72 * np.maximum(f_eup, f_ven))
        f_low = np.maximum(0.5 * (f_gyr + f_hex), 0.72 * np.maximum(f_gyr, f_hex))
        blended = (w_high * f_high + w_mid * f_mid + w_low * f_low) / w_sum
        return np.clip(0.85 * blended + 0.15 * np.maximum(f_high, f_mid), 0.0, 1.0).astype(np.float32)

    if len(active_pats) >= 2:
        weights = _compute_pattern_mix_weights(X, Y, Z, len(active_pats), scale_mm, rho_fem=rho_fem, vm_highres=vm_highres)
        blended = np.zeros(X.shape, dtype=np.float32)
        for idx, p in enumerate(active_pats):
            f_p = _eval_single_surface_relief_field(
                p, X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm, load_dir, principal_dir_field=principal_dir_field
            )
            blended += weights[idx] * f_p
        # Preserve crisp ridge-to-valley contrast regardless of how many boxes are checked
        f_lo = float(np.percentile(blended, 15))
        f_hi = float(np.percentile(blended, 92))
        if f_hi - f_lo > 0.12:
            normed = np.clip((blended - f_lo) / (f_hi - f_lo), 0.0, 1.0)
            return (0.45 * blended + 0.55 * normed).astype(np.float32)
        return np.clip(blended, 0.0, 1.0).astype(np.float32)

    return _eval_single_surface_relief_field(
        active_pats[0], X, Y, Z, scale_mm, centers, voxel_mm, max_dim_mm, load_dir, principal_dir_field=principal_dir_field
    )


def _open_gyroid_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Metric-scaled double-sided Gyroid minimal surface SDF responsive to scale_mm & half_wall_mm."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.08, voxel_mm, max_dim_mm, min_periods_vox=5.5)
    k = (2.0 * np.pi) / eff_scale
    g = np.sin(k * X) * np.cos(k * Y) + np.sin(k * Y) * np.cos(k * Z) + np.sin(k * Z) * np.cos(k * X)
    hw_val = np.asarray(half_wall_mm, dtype=np.float32) if isinstance(half_wall_mm, np.ndarray) else np.float32(half_wall_mm)
    hw_safe = np.clip(hw_val, max(float(voxel_mm) * 1.25, 1.05), eff_scale * 0.23)
    iso_g = np.clip((hw_safe / eff_scale) * 2.75 * (1.22 - 0.55 * porosity), 0.24, 0.66)
    if rho_fem is not None:
        iso_g = np.clip(iso_g + 0.14 * (rho_fem - 0.35), 0.22, 0.72)
    return ((np.abs(g) - iso_g) * (eff_scale / 5.4)).astype(np.float32)


def _open_schwarz_p_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Metric-scaled open-channel Schwarz-P TPMS SDF responsive to scale_mm & half_wall_mm."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.12, voxel_mm, max_dim_mm, min_periods_vox=5.6)
    k = (2.0 * np.pi) / eff_scale
    p = np.cos(k * X) + np.cos(k * Y) + np.cos(k * Z)
    hw_val = np.asarray(half_wall_mm, dtype=np.float32) if isinstance(half_wall_mm, np.ndarray) else np.float32(half_wall_mm)
    hw_safe = np.clip(hw_val, max(float(voxel_mm) * 1.25, 1.05), eff_scale * 0.24)
    iso_p = np.clip((hw_safe / eff_scale) * 3.9 * (1.25 - 0.52 * porosity), 0.36, 0.94)
    if rho_fem is not None:
        iso_p = np.clip(iso_p + 0.22 * (rho_fem - 0.35), 0.32, 0.98)
    return ((np.abs(p) - iso_p) * (eff_scale / 5.0)).astype(np.float32)


def _open_trabecular_bone_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
    load_dir: Optional[Tuple[float, float, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """True 3D spongy cancellous bone SDF using load-oriented 6-wave icosahedral bone septa & oval marrow cavities."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.18, voxel_mm, max_dim_mm, min_periods_vox=5.5)
    field = _trabecular_bone_field(
        X, Y, Z, eff_scale, voxel_mm, max_dim_mm, load_dir=load_dir, principal_dir_field=principal_dir_field
    )
    hw_val = np.asarray(half_wall_mm, dtype=np.float32) if isinstance(half_wall_mm, np.ndarray) else np.float32(half_wall_mm)
    hw_safe = np.clip(hw_val, max(float(voxel_mm) * 1.25, 1.05), eff_scale * 0.23)
    iso_t = np.clip((hw_safe / eff_scale) * 2.95 * (1.18 - 0.52 * porosity), 0.24, 0.58)
    if rho_fem is not None:
        iso_t = np.clip(iso_t + 0.16 * (rho_fem - 0.35), 0.22, 0.66)
    return ((np.abs(field) - iso_t) * (eff_scale / 4.8)).astype(np.float32)


def _open_plant_venation_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    centers: List[Tuple[float, float, float]],
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
    load_dir: Optional[Tuple[float, float, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Open-through 3D branching leaf-venation web SDF (crisp curved botanical ribs with open polygon cells)."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    veins = _plant_venation_field(
        X, Y, Z, eff_scale, centers, voxel_mm, max_dim_mm, load_dir=load_dir, principal_dir_field=principal_dir_field
    )
    thresh = np.float32(np.clip(0.42 + porosity * 0.24, 0.36, 0.66))
    if rho_fem is not None:
        thresh = np.clip(thresh - 0.12 * (rho_fem - 0.45), 0.28, 0.68)
    hw_arr = np.asarray(half_wall_mm, dtype=np.float32)
    thick_bias = np.clip((hw_arr - np.float32(1.2)) * np.float32(0.035), np.float32(-0.04), np.float32(0.10))
    return ((thresh - thick_bias - veins) * max(eff_scale * 0.48, 5.0)).astype(np.float32)


def _open_arboreal_canopy_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    centers: List[Tuple[float, float, float]],
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Open-through 3D dendritic canopy tree limbs splitting upward with open crown filigree."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.20, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    canopy = _arboreal_canopy_field(X, Y, Z, eff_scale, centers, voxel_mm, max_dim_mm)
    thresh = np.float32(np.clip(0.44 + porosity * 0.24, 0.36, 0.68))
    if rho_fem is not None:
        thresh = np.clip(thresh - 0.12 * (rho_fem - 0.45), 0.28, 0.70)
    hw_arr = np.asarray(half_wall_mm, dtype=np.float32)
    thick_bias = np.clip((hw_arr - np.float32(1.2)) * np.float32(0.035), np.float32(-0.04), np.float32(0.10))
    return ((thresh - thick_bias - canopy) * max(eff_scale * 0.48, 5.2)).astype(np.float32)


def _open_bamboo_culm_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Open-through segmented bamboo culms: fluted vascular struts bridged by perforated horizontal node septa."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.0)
    bamboo = _bamboo_culm_field(X, Y, Z, eff_scale, voxel_mm, max_dim_mm)
    thresh = np.float32(np.clip(0.46 + porosity * 0.22, 0.36, 0.68))
    if rho_fem is not None:
        thresh = np.clip(thresh - 0.12 * (rho_fem - 0.45), 0.28, 0.70)
    hw_arr = np.asarray(half_wall_mm, dtype=np.float32)
    thick_bias = np.clip((hw_arr - np.float32(1.2)) * np.float32(0.035), np.float32(-0.04), np.float32(0.10))
    return ((thresh - thick_bias - bamboo) * max(eff_scale * 0.48, 5.0)).astype(np.float32)


def _open_honeycomb_diatom_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    centers: List[Tuple[float, float, float]],
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Open-through 3D honeycomb + concentric diatom silica rib SDF."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    field = _honeycomb_diatom_field(X, Y, Z, eff_scale, centers, voxel_mm, max_dim_mm)
    thresh = np.float32(np.clip(0.43 + porosity * 0.24, 0.35, 0.67))
    if rho_fem is not None:
        thresh = np.clip(thresh - 0.12 * (rho_fem - 0.45), 0.27, 0.69)
    hw_arr = np.asarray(half_wall_mm, dtype=np.float32)
    thick_bias = np.clip((hw_arr - np.float32(1.2)) * np.float32(0.035), np.float32(-0.04), np.float32(0.10))
    return ((thresh - thick_bias - field) * max(eff_scale * 0.48, 5.0)).astype(np.float32)


def _open_nautilus_spiral_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    centers: List[Tuple[float, float, float]],
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Open-through 3D logarithmic nautilus spiral + chamber septa SDF."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    field = _nautilus_spiral_field(X, Y, Z, eff_scale, centers, voxel_mm, max_dim_mm)
    thresh = np.float32(np.clip(0.43 + porosity * 0.24, 0.35, 0.67))
    if rho_fem is not None:
        thresh = np.clip(thresh - 0.12 * (rho_fem - 0.45), 0.27, 0.69)
    hw_arr = np.asarray(half_wall_mm, dtype=np.float32)
    thick_bias = np.clip((hw_arr - np.float32(1.2)) * np.float32(0.035), np.float32(-0.04), np.float32(0.10))
    return ((thresh - thick_bias - field) * max(eff_scale * 0.48, 5.0)).astype(np.float32)


def _open_euplectella_glass_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Open-through 3D Euplectella glass sponge double-diagonal anti-torsion lattice SDF."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    field = _euplectella_glass_field(X, Y, Z, eff_scale, voxel_mm, max_dim_mm)
    thresh = np.float32(np.clip(0.43 + porosity * 0.24, 0.35, 0.67))
    if rho_fem is not None:
        thresh = np.clip(thresh - 0.12 * (rho_fem - 0.45), 0.27, 0.69)
    hw_arr = np.asarray(half_wall_mm, dtype=np.float32)
    thick_bias = np.clip((hw_arr - np.float32(1.2)) * np.float32(0.035), np.float32(-0.04), np.float32(0.10))
    return ((thresh - thick_bias - field) * max(eff_scale * 0.48, 5.0)).astype(np.float32)


def _open_bouligand_helicoid_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
    load_dir: Optional[Tuple[float, float, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Open-through 3D Bouligand helicoidal ply lattice SDF."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=5.2)
    field = _bouligand_helicoid_field(
        X, Y, Z, eff_scale, voxel_mm, max_dim_mm, load_dir=load_dir, principal_dir_field=principal_dir_field
    )
    thresh = np.float32(np.clip(0.43 + porosity * 0.24, 0.35, 0.67))
    if rho_fem is not None:
        thresh = np.clip(thresh - 0.12 * (rho_fem - 0.45), 0.27, 0.69)
    hw_arr = np.asarray(half_wall_mm, dtype=np.float32)
    thick_bias = np.clip((hw_arr - np.float32(1.2)) * np.float32(0.035), np.float32(-0.04), np.float32(0.10))
    return ((thresh - thick_bias - field) * max(eff_scale * 0.48, 5.0)).astype(np.float32)


def _open_schwarz_d_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Open-through Schwarz Diamond (D) TPMS lattice SDF in signed mm."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.08, voxel_mm, max_dim_mm, min_periods_vox=5.5)
    k = (2.0 * np.pi) / eff_scale
    kx, ky, kz = k * X, k * Y, k * Z
    sx, cx = np.sin(kx), np.cos(kx)
    sy, cy = np.sin(ky), np.cos(ky)
    sz, cz = np.sin(kz), np.cos(kz)
    d = sx * sy * sz + sx * cy * cz + cx * sy * cz + cx * cy * sz
    hw_safe = np.clip(half_wall_mm, max(float(voxel_mm) * 1.25, 1.05), eff_scale * 0.23)
    iso_d = np.clip((hw_safe / eff_scale) * 2.15 * (1.22 - 0.55 * float(porosity)), 0.18, 0.54)
    if rho_fem is not None:
        iso_d = np.clip(iso_d + 0.11 * (rho_fem - 0.35), 0.16, 0.60)
    return ((np.abs(d) - iso_d) * (eff_scale / 4.2)).astype(np.float32)


def _open_neovius_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Open-through Neovius TPMS lattice SDF in signed mm (stiffer multi-axial surface)."""
    eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.15, voxel_mm, max_dim_mm, min_periods_vox=4.8)
    k = (2.0 * np.pi) / eff_scale
    cx, cy, cz = np.cos(k * X), np.cos(k * Y), np.cos(k * Z)
    f = 3.0 * (cx + cy + cz) + 4.0 * cx * cy * cz
    hw_safe = np.clip(half_wall_mm, max(float(voxel_mm) * 1.15, 0.95), eff_scale * 0.22)
    por_factor = float(np.clip(1.22 - 0.52 * float(porosity), 0.70, 1.25))
    hw_eff = hw_safe * por_factor
    if rho_fem is not None:
        hw_eff = hw_eff * np.clip(0.75 + 0.55 * rho_fem, 0.68, 1.32)
    grad_n = max(3.8 * k, 1e-4)
    return (np.abs(f) / grad_n - hw_eff).astype(np.float32)


def _avian_pneumatic_core_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    wall_t_mm: float,
    extents: Tuple[float, float, float],
    porosity: float = 0.50,
    expansion: float = 0.0,
) -> np.ndarray:
    """Avian / bamboo pneumatic core SDF: periodic slanted anti-buckling septa + cross ribs."""
    ex, ey, ez = float(extents[0]), float(extents[1]), float(extents[2])
    if ex >= ey and ex >= ez:
        s_coord, u_coord, v_coord = X, Y, Z
        long_dim = ex
    elif ey >= ex and ey >= ez:
        s_coord, u_coord, v_coord = Y, X, Z
        long_dim = ey
    else:
        s_coord, u_coord, v_coord = Z, X, Y
        long_dim = ez

    por_clamped = float(np.clip(porosity, 0.20, 0.88))
    exp_clamped = float(np.clip(expansion, 0.0, 1.0))
    air_pitch_mult = 1.0 + 0.32 * exp_clamped + 0.25 * max(0.0, por_clamped - 0.45)
    base_pitch = max(float(scale_mm) * 1.85, float(voxel_mm) * 8.0, min(max(long_dim * 0.14, 10.0), 32.0))
    pitch = base_pitch * air_pitch_mult
    thin_mult = float(np.clip(1.0 - 0.24 * max(0.0, por_clamped - 0.45) - 0.10 * exp_clamped, 0.68, 1.05))
    septa_half = max(float(voxel_mm) * 1.05, float(wall_t_mm) * 0.42 * thin_mult)
    k_s = (2.0 * np.pi) / pitch
    phase_s = (s_coord + 0.18 * u_coord - 0.12 * v_coord) * k_s
    septa_d = np.abs(np.sin(phase_s)) * (pitch / (2.0 * np.pi)) - septa_half

    rib_pitch = pitch * (2.15 + 0.25 * exp_clamped)
    k_r = (2.0 * np.pi) / rib_pitch
    rib_half = max(float(voxel_mm) * 1.0, septa_half * 0.88)
    rib_u = np.abs(np.sin((u_coord + 0.35 * s_coord) * k_r)) * (rib_pitch / (2.0 * np.pi)) - rib_half
    rib_v = np.abs(np.sin((v_coord - 0.35 * s_coord) * k_r)) * (rib_pitch / (2.0 * np.pi)) - rib_half
    return np.minimum(septa_d, np.minimum(rib_u, rib_v)).astype(np.float32)


def _open_spinodoid_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
    load_dir: Optional[Tuple[float, float, float]] = None,
    periodic_domain_mm: Optional[float] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Open-through anisotropic spinodoid Gaussian-field SDF in signed mm."""
    from scipy.special import erfinv

    if periodic_domain_mm is not None:
        eff_scale = float(scale_mm)
    else:
        eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.05, voxel_mm, max_dim_mm, min_periods_vox=5.0)
    phi = _spinodoid_wave_field(
        X, Y, Z, eff_scale, load_dir=load_dir, periodic_domain_mm=periodic_domain_mm,
        principal_dir_field=principal_dir_field,
    )
    f_s: float | np.ndarray = float(np.clip(1.0 - float(porosity), 0.25, 0.75))
    if rho_fem is not None:
        f_s = np.clip(f_s + 0.18 * (rho_fem - 0.45), 0.22, 0.78)
    tau = np.sqrt(2.0) * erfinv(1.0 - 2.0 * np.asarray(f_s, dtype=np.float32))
    return ((tau - phi) * (eff_scale / (2.0 * np.pi))).astype(np.float32)


def _open_auxetic_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    half_wall_mm: float | np.ndarray,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
    periodic_scale_override: Optional[float] = None,
) -> np.ndarray:
    """Open-through 3D re-entrant auxetic strut lattice SDF in signed mm."""
    if periodic_scale_override is not None:
        eff_scale = float(periodic_scale_override)
    else:
        eff_scale = _nyquist_safe_scale(float(scale_mm) * 1.25, voxel_mm, max_dim_mm, min_periods_vox=6.0)
    d_mm = _auxetic_unit_cell_dist_norm(X, Y, Z, eff_scale) * np.float32(eff_scale)
    r_base = np.clip(
        np.asarray(half_wall_mm, dtype=np.float32) * np.float32(1.18 - 0.45 * float(porosity)),
        np.float32(max(float(voxel_mm) * 1.1, 0.85)),
        np.float32(eff_scale * 0.115),
    )
    if rho_fem is not None:
        r_base = np.clip(
            r_base * (np.float32(0.85) + np.float32(0.30) * np.asarray(rho_fem, dtype=np.float32)),
            np.float32(max(float(voxel_mm) * 1.0, 0.75)),
            np.float32(eff_scale * 0.13),
        )
    return (d_mm - r_base).astype(np.float32)


def _octet_truss_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    strut_r_mm: float | np.ndarray,
    *,
    sr_ref: Optional[float] = None,
) -> np.ndarray:
    """Analytic 3D XYZ + all 6 FCC/Octet diagonals spaceframe strut SDF in signed mm."""
    sr_ref_val = (
        float(sr_ref)
        if sr_ref is not None
        else (float(np.median(strut_r_mm)) if isinstance(strut_r_mm, np.ndarray) else float(strut_r_mm))
    )
    eff_scale = _nyquist_safe_scale(
        max(float(scale_mm) * 1.75, sr_ref_val * 8.0),
        voxel_mm,
        max_dim_mm,
        min_periods_vox=7.5,
    )
    k = (2.0 * np.pi) / eff_scale
    u, v, w = k * X, k * Y, k * Z
    su, sv, sw = np.sin(u), np.sin(v), np.sin(w)
    d_xyz = np.minimum(
        np.sqrt(sv * sv + sw * sw),
        np.minimum(np.sqrt(su * su + sw * sw), np.sqrt(su * su + sv * sv)),
    )
    inv_s2 = 0.70710677
    umv, upv = np.sin((u - v) * inv_s2), np.sin((u + v) * inv_s2)
    umw, upw = np.sin((u - w) * inv_s2), np.sin((u + w) * inv_s2)
    vmw, vpw = np.sin((v - w) * inv_s2), np.sin((v + w) * inv_s2)
    d_diag = np.minimum(
        np.minimum(np.sqrt(umv * umv + sw * sw), np.sqrt(upv * upv + sw * sw)),
        np.minimum(
            np.minimum(np.sqrt(umw * umw + sv * sv), np.sqrt(upw * upw + sv * sv)),
            np.minimum(np.sqrt(su * su + vmw * vmw), np.sqrt(su * su + vpw * vpw)),
        ),
    )
    d_mm = np.minimum(d_xyz, d_diag) * (eff_scale / (2.0 * np.pi))
    sr_safe = np.clip(strut_r_mm, max(float(voxel_mm) * 0.95, 0.9), eff_scale * 0.145)
    return (d_mm - sr_safe).astype(np.float32)


def _voronoi_strut_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    strut_r_mm: float | np.ndarray,
    active_mask: Optional[np.ndarray] = None,
) -> np.ndarray:
    """
    True 3D Plateau-Border Voronoi Edge Strut SDF (organic bird-bone / trabecular foam).
    Evaluates masked active voxels only (~0.25-0.45s on 2M grids) for blazing speed & low RAM.
    """
    eff_scale = max(float(scale_mm) * 1.38, 5.2 * float(voxel_mm), float(max_dim_mm) * 0.028, 7.5)
    out = np.full(X.shape, 25.0, dtype=np.float32)

    if active_mask is None:
        mask = np.ones(X.shape, dtype=bool)
    else:
        mask = active_mask
    if not np.any(mask):
        return out

    gx = (X[mask] / eff_scale).astype(np.float32)
    gy = (Y[mask] / eff_scale).astype(np.float32)
    gz = (Z[mask] / eff_scale).astype(np.float32)
    ix = np.floor(gx).astype(np.int64)
    iy = np.floor(gy).astype(np.int64)
    iz = np.floor(gz).astype(np.int64)

    d1 = np.full(gx.shape, 1e6, dtype=np.float32)
    d2 = np.full(gx.shape, 1e6, dtype=np.float32)
    d3 = np.full(gx.shape, 1e6, dtype=np.float32)

    for ox in (-1, 0, 1):
        cx = ix + ox
        hx_part = cx * 73856093
        for oy in (-1, 0, 1):
            cy = iy + oy
            hxy_part = hx_part ^ (cy * 19349663)
            for oz in (-1, 0, 1):
                cz = iz + oz
                h = (hxy_part ^ (cz * 83492791)) & 0xFFFF
                jx = cx.astype(np.float32) + 0.22 + 0.56 * ((h & 31).astype(np.float32) / 31.0)
                jy = cy.astype(np.float32) + 0.22 + 0.56 * (((h >> 5) & 31).astype(np.float32) / 31.0)
                jz = cz.astype(np.float32) + 0.22 + 0.56 * (((h >> 10) & 31).astype(np.float32) / 31.0)
                dist = np.sqrt((gx - jx) ** 2 + (gy - jy) ** 2 + (gz - jz) ** 2)

                m1 = dist < d1
                m2 = (~m1) & (dist < d2)
                m3 = (~m1) & (~m2) & (dist < d3)
                d3 = np.where(m1, d2, np.where(m2, d2, np.where(m3, dist, d3)))
                d2 = np.where(m1, d1, np.where(m2, dist, d2))
                d1 = np.where(m1, dist, d1)

    edge_dist = np.sqrt(np.maximum((d2 - d1) ** 2 + (d3 - d1) ** 2, 0.0)) * (eff_scale * 0.48)
    sr = strut_r_mm[mask] if isinstance(strut_r_mm, np.ndarray) else strut_r_mm
    sr = np.clip(sr, max(float(voxel_mm) * 1.15, 1.05), eff_scale * 0.145)
    out[mask] = (edge_dist - sr).astype(np.float32)
    return out


def _extract_primary_load_dir(spec: BionicSpec) -> Tuple[float, float, float]:
    """Resolve effective primary force vector across the part (honoring custom user load direction)."""
    spec_eff = apply_effective_load_direction(spec)
    if getattr(spec_eff.loads, "primary_load_mode", "auto") == "custom":
        dx, dy, dz = spec_eff.loads.primary_load_dir
        n = float(np.sqrt(dx * dx + dy * dy + dz * dz))
        return (dx / n, dy / n, dz / n) if n > 1e-6 else (0.0, 0.0, -1.0)
    sx, sy, sz = 0.0, 0.0, 0.0
    for z in spec_eff.zones:
        if z.role == "load":
            vx, vy, vz = z.force_vector
            sx += float(vx)
            sy += float(vy)
            sz += float(vz)
    n = float(np.sqrt(sx * sx + sy * sy + sz * sz))
    return (sx / n, sy / n, sz / n) if n > 1e-6 else (0.0, 0.0, -1.0)


def _select_single_openwork_lattice_sdf(
    pattern: str,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim: float,
    strut_r_mm: np.ndarray | float,
    active_mask: Optional[np.ndarray] = None,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
    centers: Optional[List[Tuple[float, float, float]]] = None,
    load_dir: Optional[Tuple[float, float, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    c_list = centers or [(0.0, 0.0, 0.0)]
    if pattern == "trabecular_bone":
        return _open_trabecular_bone_sdf(
            X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, porosity=porosity, rho_fem=rho_fem,
            load_dir=load_dir, principal_dir_field=principal_dir_field,
        )
    if pattern == "voronoi_truss":
        return _voronoi_strut_sdf(X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, active_mask=active_mask)
    if pattern == "schwarz_p":
        return _open_schwarz_p_sdf(X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, porosity=porosity, rho_fem=rho_fem)
    if pattern == "schwarz_d":
        return _open_schwarz_d_sdf(X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, porosity=porosity, rho_fem=rho_fem)
    if pattern == "neovius":
        return _open_neovius_sdf(X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, porosity=porosity, rho_fem=rho_fem)
    if pattern == "octet_truss":
        return _octet_truss_sdf(X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm)
    if pattern == "spinodoid":
        return _open_spinodoid_sdf(
            X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, porosity=porosity, rho_fem=rho_fem,
            load_dir=load_dir, principal_dir_field=principal_dir_field,
        )
    if pattern == "auxetic":
        return _open_auxetic_sdf(X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, porosity=porosity, rho_fem=rho_fem)
    if pattern == "plant_venation":
        return _open_plant_venation_sdf(
            X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, c_list, porosity=porosity, rho_fem=rho_fem,
            load_dir=load_dir, principal_dir_field=principal_dir_field,
        )
    if pattern == "arboreal_canopy":
        return _open_arboreal_canopy_sdf(
            X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, c_list, porosity=porosity, rho_fem=rho_fem
        )
    if pattern == "bamboo_nodes":
        return _open_bamboo_culm_sdf(
            X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, porosity=porosity, rho_fem=rho_fem
        )
    if pattern == "honeycomb_diatom":
        return _open_honeycomb_diatom_sdf(
            X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, c_list, porosity=porosity, rho_fem=rho_fem
        )
    if pattern == "nautilus_spiral":
        return _open_nautilus_spiral_sdf(
            X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, c_list, porosity=porosity, rho_fem=rho_fem
        )
    if pattern == "euplectella_glass":
        return _open_euplectella_glass_sdf(
            X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, porosity=porosity, rho_fem=rho_fem
        )
    if pattern == "bouligand_helicoid":
        return _open_bouligand_helicoid_sdf(
            X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, porosity=porosity, rho_fem=rho_fem,
            load_dir=load_dir, principal_dir_field=principal_dir_field,
        )
    return _open_gyroid_sdf(X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, porosity=porosity, rho_fem=rho_fem)


def _calibrate_mixed_lattice_sdf(
    blended: np.ndarray,
    active_mask: Optional[np.ndarray],
    scale_mm: float,
    voxel_mm: float,
    porosity: float,
) -> np.ndarray:
    """Calibrate multi-pattern blended lattice SDF so its active-zone fill remains genuinely open rather than clogging."""
    mask = active_mask if (active_mask is not None and np.any(active_mask)) else None
    vals = blended[mask] if mask is not None else blended.ravel()
    if vals.size < 32:
        return blended.astype(np.float32)
    target_solid = float(np.clip(0.38 - 0.22 * float(porosity), 0.20, 0.32))
    q_val = float(np.quantile(vals, target_solid))
    max_shift = max(float(scale_mm) * 0.34, float(voxel_mm) * 3.0)
    return (blended - float(np.clip(q_val, -max_shift, max_shift))).astype(np.float32)


def _select_openwork_lattice_sdf(
    pattern: str,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim: float,
    strut_r_mm: np.ndarray | float,
    active_mask: Optional[np.ndarray] = None,
    porosity: float = 0.5,
    rho_fem: Optional[np.ndarray] = None,
    centers: Optional[List[Tuple[float, float, float]]] = None,
    load_dir: Optional[Tuple[float, float, float]] = None,
    patterns_mix: Optional[List[str]] = None,
    vm_highres: Optional[np.ndarray] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Uniform distinct dispatch for open-through 3D biomimetic lattice / mixed / auto-supreme structures."""
    active_pats = _resolve_active_patterns(pattern, patterns_mix)
    if active_pats == ["auto_supreme"]:
        w_high, w_mid, w_low, w_sum = _compute_auto_supreme_weights(X.shape, rho_fem, vm_highres)
        s_bone = _select_single_openwork_lattice_sdf("trabecular_bone", X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, active_mask, porosity, rho_fem, centers, load_dir, principal_dir_field=principal_dir_field)
        s_bou = _select_single_openwork_lattice_sdf("bouligand_helicoid", X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, active_mask, porosity, rho_fem, centers, load_dir, principal_dir_field=principal_dir_field)
        s_eup = _select_single_openwork_lattice_sdf("euplectella_glass", X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, active_mask, porosity, rho_fem, centers, load_dir, principal_dir_field=principal_dir_field)
        s_ven = _select_single_openwork_lattice_sdf("plant_venation", X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, active_mask, porosity, rho_fem, centers, load_dir, principal_dir_field=principal_dir_field)
        s_gyr = _select_single_openwork_lattice_sdf("gyroid", X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, active_mask, porosity, rho_fem, centers, load_dir, principal_dir_field=principal_dir_field)
        s_hex = _select_single_openwork_lattice_sdf("honeycomb_diatom", X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, active_mask, porosity, rho_fem, centers, load_dir, principal_dir_field=principal_dir_field)
        s_high = 0.50 * s_bone + 0.50 * s_bou
        s_mid = 0.50 * s_eup + 0.50 * s_ven
        s_low = 0.50 * s_gyr + 0.50 * s_hex
        blended = ((w_high * s_high + w_mid * s_mid + w_low * s_low) / w_sum).astype(np.float32)
        return _calibrate_mixed_lattice_sdf(blended, active_mask, scale_mm, voxel_mm, porosity)

    if len(active_pats) >= 2:
        weights = _compute_pattern_mix_weights(
            X, Y, Z, len(active_pats), scale_mm, rho_fem=rho_fem, vm_highres=vm_highres
        )
        blended = np.zeros_like(X, dtype=np.float32)
        for idx, p in enumerate(active_pats):
            s_p = _select_single_openwork_lattice_sdf(
                p, X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, active_mask, porosity, rho_fem, centers, load_dir,
                principal_dir_field=principal_dir_field,
            )
            blended += weights[idx] * s_p
        return _calibrate_mixed_lattice_sdf(blended, active_mask, scale_mm, voxel_mm, porosity)

    return _select_single_openwork_lattice_sdf(
        active_pats[0], X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_mm, active_mask, porosity, rho_fem, centers, load_dir,
        principal_dir_field=principal_dir_field,
    )


def _build_bionic_architecture_sdf(
    spec: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    rho_fem: np.ndarray,
    room_zones: Optional[List[FunctionalZone]] = None,
    openings: Optional[List[FunctionalZone]] = None,
    common_floor_z: Optional[float] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, float, List[FunctionalZone], float]:
    """Build a continuous self-supporting bionic house / pavilion shell with smooth portal transitions & optional openwork/skeletal vaults."""
    if room_zones is None or openings is None or common_floor_z is None:
        room_zones, openings, common_floor_z = resolve_architecture_zones(spec)

    construction_mode = getattr(spec.bionic, "construction_mode", "solid_shell")
    active_modes = resolve_active_construction_modes(spec)
    has_hyper = "hyper_spatial" in active_modes
    body_modes = [m for m in active_modes if m != "hyper_spatial"] or ["hyper_spatial"]
    if len(body_modes) > 4:
        body_modes = body_modes[:4]
    spatial_freedom = float(np.clip(getattr(spec.bionic, "spatial_freedom", 0.0), 0.0, 1.0))
    eff_spatial = max(spatial_freedom, 0.85 if construction_mode == "hyper_spatial" else (0.68 if has_hyper else 0.0))
    load_boost = 1.0 + 0.08 * max(0.0, spec.loads.gravity_g - 1.0) + 0.1 * spec.loads.snow_kpa
    max_dim = max(spec.bounding_box_mm)
    wall_mm = max(2.2 * voxel_mm, spec.bionic.cortical_shell_mm * load_boost, max_dim * 0.018, 2.8)
    if any(m in ("exoskeleton_ribs", "double_skin", "ribbed_monocoque", "tension_membrane") for m in active_modes):
        wall_mm = max(2.0 * voxel_mm, wall_mm * 0.72)
    blend_k = max(5.0, spec.bionic.organic_blend_radius, wall_mm * 1.8)

    outer_body_sdf = np.full_like(X, 1e6, dtype=np.float32)
    inner_cavities_sdf = np.full_like(X, 1e6, dtype=np.float32)
    room_centers: List[Tuple[float, float, float]] = []

    for rz in room_zones:
        room_centers.append(rz.center)
        rz_aligned = rz.model_copy(update={"center": (rz.center[0], rz.center[1], common_floor_z + rz.height * 0.5)})
        cav_sdf = zone_sdf(X, Y, Z, rz_aligned, use_hole=False)

        out_h = rz.height + wall_mm * 1.45
        outer_zone = rz_aligned.model_copy(
            update={
                "center": (rz.center[0], rz.center[1], common_floor_z + out_h * 0.5 - wall_mm * 0.6),
                "radius": rz.radius + wall_mm * 1.45,
                "hole_radius": (rz.hole_radius if rz.hole_radius > 8.0 else rz.radius) + wall_mm * 1.45,
                "height": out_h,
            }
        )
        out_sdf = zone_sdf(X, Y, Z, outer_zone, use_hole=False)

        outer_body_sdf = _smooth_union(outer_body_sdf, out_sdf, k=blend_k)
        inner_cavities_sdf = np.minimum(inner_cavities_sdf, cav_sdf)

    # Smooth opening & floor fade masks so ribs NEVER spike or clash with portal jambs or base plinth
    opening_fade = np.ones_like(X, dtype=np.float32)
    portal_lip_band = np.full_like(X, 1e6, dtype=np.float32)
    op_sdf_list: List[Tuple[FunctionalZone, np.ndarray]] = []
    for op in openings:
        op_ext = op.model_copy(update={"height": op.height + 16.0})
        op_sdf = zone_sdf(X, Y, Z, op_ext, use_hole=False)
        op_sdf_list.append((op_ext, op_sdf))
        opening_fade *= np.clip((op_sdf - wall_mm * 0.35) / max(wall_mm * 2.4, 4.5), 0.0, 1.0)
        lip_shell = np.maximum(np.abs(op_sdf) - wall_mm * 0.72, np.abs(outer_body_sdf) - wall_mm * 0.95)
        portal_lip_band = np.minimum(portal_lip_band, lip_shell)

    floor_fade = np.clip((Z - common_floor_z) / max(wall_mm * 2.2, 3.5), 0.0, 1.0).astype(np.float32)
    rib_env_mask = (opening_fade * floor_fade).astype(np.float32)

    # Smooth FEM-driven external structural buttresses
    has_rib_mode = any(m in ("exoskeleton_ribs", "ribbed_monocoque") for m in active_modes)
    fem_rib_amp = wall_mm * (1.25 if has_rib_mode else 0.82) * np.clip(rho_fem - 0.25, 0.0, 1.0) * rib_env_mask
    outer_body_sdf = outer_body_sdf - fem_rib_amp

    # Nyquist-safe biomimetic ribs modulated by FEM load density & tapered smoothly near portals
    pattern = spec.bionic.bio_pattern
    scale_mm = spec.bionic.trabecular_scale_mm
    load_dir = _extract_primary_load_dir(spec)
    rib_boost = 1.65 if has_rib_mode else 1.15
    rib_floor = max(voxel_mm * 1.9, 1.8)
    bionic_flair = float(np.clip(getattr(spec.bionic, "bionic_flair", 0.55), 0.0, 1.0))
    flair_gain = _compute_flair_gain(bionic_flair)
    rib_amp = (
        np.minimum(
            max(wall_mm * 0.92 * rib_boost, max_dim * 0.022),
            np.maximum(rib_floor, wall_mm * 0.65 * rib_boost * (0.45 + spec.bionic.trabecular_porosity)),
        )
        * (0.52 + 0.58 * rho_fem)
        * flair_gain
        * rib_env_mask
    )

    veins = _plant_venation_field(
        X, Y, Z, scale_mm, room_centers, voxel_mm, max_dim, load_dir=load_dir, principal_dir_field=principal_dir_field
    )
    patterns_mix = list(getattr(spec.bionic, "bio_patterns_mix", []) or [])
    if pattern != "solid" or len(patterns_mix) >= 2:
        pat_field = _evaluate_surface_relief_field(
            pattern, X, Y, Z, scale_mm, room_centers, voxel_mm, max_dim, load_dir=load_dir,
            patterns_mix=patterns_mix, rho_fem=rho_fem, principal_dir_field=principal_dir_field,
        )
        outer_body_sdf = outer_body_sdf - np.maximum(pat_field, 0.0) * rib_amp * 1.08
    elif has_rib_mode:
        outer_body_sdf = outer_body_sdf - veins * rib_amp * 0.95

    foundation_bottom_plane = (common_floor_z - wall_mm * 1.35) - Z
    outer_body_sdf = np.maximum(outer_body_sdf, foundation_bottom_plane)

    floor_top_z = common_floor_z + wall_mm * 0.85
    cavity_with_floor = np.maximum(inner_cavities_sdf, floor_top_z - Z)
    base_shell_sdf = np.maximum(outer_body_sdf, -cavity_with_floor)

    parapet_z = common_floor_z + max(8.5, wall_mm * 3.4)
    plinth_keep = Z - parapet_z
    portal_keep = portal_lip_band - wall_mm * 0.55

    def _eval_arch_mode_shell(m_name: str) -> np.ndarray:
        if m_name in ("openwork_lattice", "skeletal_truss", "hyper_spatial"):
            in_canopy_zone = (Z > parapet_z) & (base_shell_sdf < wall_mm * 1.5)
            if m_name == "skeletal_truss":
                pat_sig = _evaluate_surface_relief_field(
                    pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "plant_venation",
                    X, Y, Z, scale_mm, room_centers, voxel_mm, max_dim, load_dir=load_dir,
                    patterns_mix=patterns_mix, rho_fem=rho_fem, principal_dir_field=principal_dir_field,
                )
                rib_signal = np.maximum(pat_sig, np.clip((rho_fem - 0.45) * 1.4, 0.0, 1.0))
                panel_cut = (0.58 - rib_signal) * max(4.0, wall_mm * 2.2)
                allow_solid = np.minimum(plinth_keep, np.minimum(portal_keep, panel_cut))
                return np.maximum(base_shell_sdf, allow_solid)
            arch_cell_scale = max(scale_mm * 2.1, wall_mm * 5.2, max_dim * 0.115)
            strut_r = max(voxel_mm * 1.2, wall_mm * 0.46)
            lat_sdf = _select_openwork_lattice_sdf(
                pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "voronoi_truss",
                X, Y, Z, arch_cell_scale, voxel_mm, max_dim, strut_r,
                active_mask=in_canopy_zone,
                porosity=max(0.55, spec.bionic.trabecular_porosity),
                rho_fem=None,
                centers=room_centers,
                load_dir=load_dir,
                patterns_mix=patterns_mix,
                principal_dir_field=principal_dir_field,
            )
            primary_ribs = (0.76 - veins) * max(3.5, wall_mm * 1.8)
            allow_solid = np.minimum(plinth_keep, np.minimum(portal_keep, np.minimum(lat_sdf, primary_ribs)))
            return np.maximum(base_shell_sdf, allow_solid)
        if m_name == "double_skin":
            gap_mm = max(voxel_mm * 2.4, wall_mm * 1.45, max_dim * 0.024)
            w_out = max(voxel_mm * 1.35, wall_mm * 0.56)
            outer_halo = outer_body_sdf - gap_mm
            brise_skin = np.maximum(outer_halo - w_out, -outer_halo)
            parapet_ds = common_floor_z + max(8.5, wall_mm * 3.0)
            arch_cell_scale = max(scale_mm * 2.0, wall_mm * 4.8, max_dim * 0.10)
            lat_outer = _select_openwork_lattice_sdf(
                pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "voronoi_truss",
                X, Y, Z, arch_cell_scale, voxel_mm, max_dim, max(voxel_mm * 1.2, wall_mm * 0.45),
                active_mask=(Z > parapet_ds) & (np.abs(outer_halo) < wall_mm * 1.8),
                porosity=max(0.54, spec.bionic.trabecular_porosity),
                rho_fem=rho_fem,
                centers=room_centers,
                load_dir=load_dir,
                patterns_mix=patterns_mix,
                principal_dir_field=principal_dir_field,
            )
            plinth_band = Z - parapet_ds
            portal_k_ds = portal_lip_band - wall_mm * 0.65
            brise_skin = np.maximum(brise_skin, np.minimum(plinth_band, np.minimum(portal_k_ds, lat_outer)))
            spacers = np.maximum(
                np.maximum(outer_halo - 0.3 * w_out, -(outer_body_sdf - 0.35 * wall_mm)),
                np.maximum(lat_outer, foundation_bottom_plane),
            )
            brise_skin = np.maximum(_smooth_union(brise_skin, spacers, k=max(1.8, wall_mm * 0.55)), foundation_bottom_plane)
            return _smooth_union(base_shell_sdf, brise_skin, k=max(2.2, wall_mm * 0.7))
        if m_name == "graded_cellular":
            in_canopy = (Z > parapet_z) & (base_shell_sdf < wall_mm * 1.5)
            arch_cell_scale = max(scale_mm * 1.9, wall_mm * 4.4, max_dim * 0.095)
            strut_r = max(voxel_mm * 1.25, wall_mm * (0.36 + 0.44 * np.clip(rho_fem, 0.0, 1.0)))
            lat_sdf = _select_openwork_lattice_sdf(
                pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "gyroid",
                X, Y, Z, arch_cell_scale, voxel_mm, max_dim, strut_r,
                active_mask=in_canopy,
                porosity=max(0.42, spec.bionic.trabecular_porosity),
                rho_fem=rho_fem,
                centers=room_centers,
                load_dir=load_dir,
                patterns_mix=patterns_mix,
                principal_dir_field=principal_dir_field,
            )
            dense_zone = (0.64 - np.clip(rho_fem, 0.0, 1.0)) * max(4.0, wall_mm * 2.0)
            allow_solid = np.minimum(plinth_keep, np.minimum(portal_keep, np.minimum(lat_sdf, dense_zone)))
            return np.maximum(base_shell_sdf, allow_solid)
        if m_name == "geodesic_diagrid":
            pitch_g = max(scale_mm * 2.2, wall_mm * 5.2, max_dim * 0.11)
            cx_g = float(np.mean([c[0] for c in room_centers])) if room_centers else 0.0
            cy_g = float(np.mean([c[1] for c in room_centers])) if room_centers else 0.0
            ang_g = np.arctan2(Y - cy_g, X - cx_g) * max(max_dim * 0.28, 25.0)
            rad_g = np.hypot(X - cx_g, Y - cy_g) + 0.65 * (Z - common_floor_z)
            g1 = np.abs(np.cos(rad_g * (np.pi / pitch_g)))
            g2 = np.abs(np.cos((0.5 * rad_g + 0.866 * ang_g) * (np.pi / pitch_g)))
            g3 = np.abs(np.cos((0.5 * rad_g - 0.866 * ang_g) * (np.pi / pitch_g)))
            rib_w_g = max(voxel_mm * 1.15, wall_mm * 0.42)
            tri_ribs = np.minimum(g1, np.minimum(g2, g3)) * (pitch_g / np.pi) - rib_w_g
            allow_solid = np.minimum(plinth_keep, np.minimum(portal_keep, tri_ribs))
            return np.maximum(base_shell_sdf, allow_solid)
        if m_name == "ribbed_monocoque":
            pitch_r = max(scale_mm * 1.8, wall_mm * 4.2, max_dim * 0.085)
            d1 = np.abs(np.cos((X + 0.55 * Z) * (np.pi / pitch_r)))
            d2 = np.abs(np.cos((0.5 * X + 0.866 * Y - 0.35 * Z) * (np.pi / pitch_r)))
            d3 = np.abs(np.cos((0.5 * X - 0.866 * Y + 0.35 * Z) * (np.pi / pitch_r)))
            iso_sig = np.clip(1.0 - np.minimum(d1, np.minimum(d2, d3)) * 2.1, 0.0, 1.0)
            return base_shell_sdf - iso_sig * max(voxel_mm * 1.8, wall_mm * 0.78) * rib_env_mask
        if m_name == "tension_membrane":
            cx_t = float(np.mean([c[0] for c in room_centers])) if room_centers else 0.0
            cy_t = float(np.mean([c[1] for c in room_centers])) if room_centers else 0.0
            theta_t = np.arctan2(Y - cy_t, X - cx_t)
            arch_ribs = np.abs(np.cos(3.0 * theta_t)) * max(wall_mm * 3.0, 8.0) - max(voxel_mm * 1.3, wall_mm * 0.55)
            wave = np.sin(theta_t * 3.0) * np.cos((Z - common_floor_z) * (np.pi / max(max_dim * 0.25, 22.0)))
            scallop = np.where((Z > parapet_z) & (rho_fem < 0.42), np.maximum(0.0, -wave - 0.35) * wall_mm * 2.2, 0.0)
            mem_shell = np.maximum(base_shell_sdf + scallop * 0.45, -(cavity_with_floor + wall_mm * 0.35))
            return np.minimum(mem_shell, np.maximum(base_shell_sdf - wall_mm * 0.4, arch_ribs))
        return base_shell_sdf

    if len(body_modes) == 1:
        shell_sdf = _eval_arch_mode_shell(body_modes[0])
    else:
        w_arch = _compute_mode_mix_weights(
            X, Y, Z, body_modes, np.clip(rho_fem, 0.0, 1.0), base_shell_sdf,
            np.zeros(X.shape, dtype=bool), is_sculpt=False,
        )
        shell_sdf = np.zeros_like(base_shell_sdf, dtype=np.float32)
        for idx_m, m_name in enumerate(body_modes):
            shell_sdf += w_arch[idx_m] * _eval_arch_mode_shell(m_name)
        plinth_solid = np.maximum(base_shell_sdf, plinth_keep)
        shell_sdf = _smooth_union(shell_sdf, plinth_solid, k=max(1.8, wall_mm * 0.6))

    if eff_spatial > 0.12:
        # Out-of-envelope soaring flying-buttress arches & helical sky exo-ribs
        cx_a = float(np.mean([c[0] for c in room_centers])) if room_centers else 0.0
        cy_a = float(np.mean([c[1] for c in room_centers])) if room_centers else 0.0
        theta_a = np.arctan2(Y - cy_a, X - cx_a)
        arch_reach = max_dim * (0.045 + 0.105 * eff_spatial)
        fly_r = max(voxel_mm * 1.5, wall_mm * (0.58 + 0.28 * eff_spatial))
        ang_buttress = np.abs(np.cos(3.0 * theta_a + Z * (np.pi / max(max_dim * 0.35, 30.0))))
        arch_curve = arch_reach * np.clip(np.sin(np.pi * np.clip((Z - common_floor_z) / max(max_dim * 0.65, 25.0), 0.0, 1.0)), 0.15, 1.0)
        buttress_shell = np.abs(outer_body_sdf - arch_curve) - fly_r
        buttress_ribs = (0.72 - ang_buttress) * max(3.0, fly_r * 1.6)
        radial_tie = (ang_buttress < 0.32) & (outer_body_sdf > -wall_mm * 0.5) & (outer_body_sdf <= arch_curve + fly_r)
        buttress_sdf = np.where(radial_tie, np.minimum(buttress_shell, (0.34 - ang_buttress) * max(3.5, fly_r * 1.8)), buttress_shell)
        buttress_sdf = np.maximum(buttress_sdf, buttress_ribs)
        buttress_sdf = np.maximum(buttress_sdf, foundation_bottom_plane)
        if op_sdf_list:
            op_clear = np.minimum.reduce([op_s for _, op_s in op_sdf_list])
            buttress_sdf = np.maximum(buttress_sdf, wall_mm * 1.2 - op_clear)
        # Fade gently inside domain boundaries
        bx_min, bx_max = float(X[0, 0, 0]), float(X[-1, 0, 0])
        by_min, by_max = float(Y[0, 0, 0]), float(Y[0, -1, 0])
        bz_max = float(Z[0, 0, -1])
        box_guard = max(voxel_mm * 2.8, 3.0) - np.minimum(
            np.minimum(np.minimum(X - bx_min, bx_max - X), np.minimum(Y - by_min, by_max - Y)),
            bz_max - Z,
        )
        buttress_sdf = np.maximum(buttress_sdf, box_guard)
        shell_sdf = _smooth_union(shell_sdf, buttress_sdf, k=max(2.4, wall_mm * 0.85))

    exact_booleans = getattr(spec.bionic, "exact_cad_booleans", True)
    for op_ext, op_sdf in op_sdf_list:
        lip_shell = np.maximum(np.abs(op_sdf) - wall_mm * 0.72, np.abs(outer_body_sdf) - wall_mm * 0.9)
        lip_shell = np.maximum(lip_shell, foundation_bottom_plane)
        shell_sdf = _smooth_union(shell_sdf, lip_shell, k=max(2.0, wall_mm * 0.65))
        if not exact_booleans:
            shell_sdf = np.maximum(shell_sdf, -op_sdf)
        else:
            pilot_r = max(1.0, op_ext.radius - max(1.2, 1.35 * voxel_mm))
            op_pilot = op_ext.model_copy(update={"radius": pilot_r, "hole_radius": pilot_r})
            shell_sdf = np.maximum(shell_sdf, -zone_sdf(X, Y, Z, op_pilot, use_hole=False))

    return shell_sdf.astype(np.float32), float(wall_mm), openings, float(common_floor_z)


def _trim_stroke_polyline(
    points: List[Tuple[float, float, float]],
    trim_frac: float = 0.085,
) -> List[Tuple[float, float, float]]:
    """Trim start/end of a 3D polyline along its true arc length without pulling interior spline bends off-surface."""
    pts = np.asarray(points, dtype=np.float32)
    if len(pts) < 2 or trim_frac <= 0.0:
        return list(points)
    segs = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    cum = np.concatenate([np.zeros(1, dtype=np.float32), np.cumsum(segs)])
    total = float(cum[-1])
    if total < 1e-3:
        return list(points)

    def _interp_at(s_val: float) -> Tuple[float, float, float]:
        s_c = float(np.clip(s_val, 0.0, total))
        idx = int(np.searchsorted(cum, s_c, side="right")) - 1
        idx = max(0, min(len(pts) - 2, idx))
        seg_l = max(float(segs[idx]), 1e-6)
        u = float(np.clip((s_c - float(cum[idx])) / seg_l, 0.0, 1.0))
        p = pts[idx] * (1.0 - u) + pts[idx + 1] * u
        return (float(p[0]), float(p[1]), float(p[2]))

    s0 = float(trim_frac) * total
    s1 = (1.0 - float(trim_frac)) * total
    if s1 <= s0 + 1e-2:
        return list(points)
    out: List[Tuple[float, float, float]] = [_interp_at(s0)]
    for k in range(1, len(pts) - 1):
        if s0 + 0.5 < float(cum[k]) < s1 - 0.5:
            out.append((float(pts[k][0]), float(pts[k][1]), float(pts[k][2])))
    out.append(_interp_at(s1))
    return out


def _compute_ergo_clear_shield(
    spec_eff: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    base_env: np.ndarray,
    voxel_mm: float,
    shell_mm: float,
    max_dim: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Identify ergonomic human-contact skin surfaces, protected anchor/load zones,
    all plate SDFs, and the occupant clearance corridor (seat overhead + backrest front).
    """
    protect_sdf = np.full(X.shape, 1e6, dtype=np.float32)
    ergo_contact_shield = np.zeros(X.shape, dtype=bool)
    all_plate_sdf = np.full(X.shape, 1e6, dtype=np.float32)
    occupant_air_mask = np.zeros(X.shape, dtype=bool)

    for bz in spec_eff.zones:
        if bz.role in ("anchor", "ground_contact", "load"):
            d_bz = zone_sdf(X, Y, Z, bz, use_hole=False)
            protect_sdf = np.minimum(protect_sdf, d_bz)
            if bz.role == "ground_contact":
                ergo_contact_shield |= d_bz < max(shell_mm * 1.1, voxel_mm * 2.2)
            elif bz.role == "load":
                ergo_contact_shield |= d_bz < max(shell_mm * 1.6, voxel_mm * 3.2)
                # Keep free air cone on approach side (-force_vector) outside base_env
                fx, fy, fz = bz.force_vector
                fn = float(np.sqrt(fx * fx + fy * fy + fz * fz))
                if fn > 1e-5:
                    ax, ay, az = -float(fx) / fn, -float(fy) / fn, -float(fz) / fn
                    cx, cy, cz = bz.center
                    dx, dy, dz = X - cx, Y - cy, Z - cz
                    along = dx * ax + dy * ay + dz * az
                    perp2 = np.maximum(0.0, (dx * dx + dy * dy + dz * dz) - along * along)
                    cone_r = max(float(bz.radius), float(bz.hole_radius), 8.0) + max_dim * 0.08
                    occupant_air_mask |= (base_env > voxel_mm * 0.6) & (along > 2.5) & (along < max_dim * 0.45) & (perp2 < cone_r * cone_r)

    plate_strokes = [st for st in spec_eff.strokes if st.kind == "plate" and len(st.points) >= 2]
    if plate_strokes:
        grad_y = np.gradient(base_env, float(voxel_mm), axis=1)
        grad_z = np.gradient(base_env, float(voxel_mm), axis=2)
        plate_band = max(shell_mm * 0.75, voxel_mm * 1.8)
        skin_band = base_env > -max(shell_mm * 1.25, voxel_mm * 2.4)
        for st in plate_strokes:
            d_pl = _stroke_sdf_single(X, Y, Z, st)
            all_plate_sdf = np.minimum(all_plate_sdf, d_pl)
            p_arr = np.asarray(st.points, dtype=np.float32)
            span_xy = max(
                float(np.ptp(p_arr[:, 0])),
                float(np.ptp(p_arr[:, 1])),
                float(st.radius_start) * float(st.flatten_y),
            )
            span_z = max(float(np.ptp(p_arr[:, 2])), float(st.radius_start) * float(st.flatten_z))
            near_pl = (d_pl < plate_band) & skin_band
            if span_xy > span_z * 1.15:
                ergo_contact_shield |= near_pl & (grad_z > 0.22)
                x_pad = max(float(st.radius_start), float(st.radius_end)) * 0.85
                in_xy = (np.abs(X - float(np.mean(p_arr[:, 0]))) < x_pad + 4.0) & (
                    (Y >= float(np.min(p_arr[:, 1])) - 4.0) & (Y <= float(np.max(p_arr[:, 1])) + 4.0)
                )
                occupant_air_mask |= (base_env > voxel_mm * 0.8) & in_xy & (Z > float(np.max(p_arr[:, 2])) + max(shell_mm * 0.8, 3.5))
            if span_z >= span_xy * 0.65:
                mean_y = float(np.mean(p_arr[:, 1]))
                front_grad_mask = (grad_y < -0.20) if mean_y >= 0.0 else (grad_y > 0.20)
                ergo_contact_shield |= near_pl & front_grad_mask
                x_pad = max(float(st.radius_start), float(st.radius_end)) * 0.85
                in_xz = (np.abs(X - float(np.mean(p_arr[:, 0]))) < x_pad + 4.0) & (
                    (Z >= float(np.min(p_arr[:, 2])) - 2.0) & (Z <= float(np.max(p_arr[:, 2])) + max_dim * 0.14)
                )
                if mean_y >= 0.0:
                    occupant_air_mask |= (base_env > voxel_mm * 0.8) & in_xz & (Y < mean_y - max(shell_mm * 1.2, 4.0))
                else:
                    occupant_air_mask |= (base_env > voxel_mm * 0.8) & in_xz & (Y > mean_y + max(shell_mm * 1.2, 4.0))

    return ergo_contact_shield, protect_sdf, all_plate_sdf, occupant_air_mask


def _smooth_b_surface_mask(ergo_contact_shield: np.ndarray) -> np.ndarray:
    """Smoothly feather ~ergo_contact_shield so B-surface ribs never leave sharp voxel warts at A-surface edges."""
    if not np.any(ergo_contact_shield):
        return np.ones(ergo_contact_shield.shape, dtype=np.float32)
    sh_f = ergo_contact_shield.astype(np.float32)
    feathered = np.clip(np.maximum(sh_f, gaussian_filter(sh_f, sigma=1.15) * 1.35), 0.0, 1.0)
    return (1.0 - feathered).astype(np.float32)


def _build_sculpt_frame_sdf(
    spec: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    base_env: np.ndarray,
    voxel_mm: float,
    shell_mm: float,
    struct_drive: np.ndarray,
    keep_solid_limbs: bool = True,
    include_midrib: bool = False,
    include_load_cap: bool = True,
    plate_rim_ratio: float = 0.80,
    load_shares: Optional[Dict[str, float]] = None,
) -> np.ndarray:
    """
    Build a continuous structural contour rim & intact limb skeleton for `organic_sculpt` models
    so open-through bionic lattices/trusses pierce right through broad seats/backrests
    while slim legs/armrests stay smooth & unbroken and curved plate trims never bridge cobwebs.
    """
    frame_sdf = np.full_like(X, 1e6, dtype=np.float32)
    max_dim = max(spec.bounding_box_mm)
    k_f = max(2.0, voxel_mm * 1.45)

    non_pocket_cuts = [
        _stroke_sdf_single(X, Y, Z, st_c)
        for st_c in spec.strokes
        if st_c.kind == "cutout" and not _is_pocket_cutout(st_c) and not getattr(st_c, "applies_to", None)
    ]

    has_stroke_skel_f = has_explicit_stroke_skeleton(spec)
    flair_f = float(np.clip(getattr(spec.bionic, "bionic_flair", 0.55), 0.0, 1.0))

    # 1. Strokes: per-primitive frame rules (plates get true curved-polyline open rim; slim limbs stay smooth)
    load_zones = [z for z in spec.zones if z.role == "load"]
    helix_min_r = max(12.5, voxel_mm * 5.2, shell_mm * 3.4) if keep_solid_limbs else max(9.0, voxel_mm * 4.2, shell_mm * 2.8)
    for st in spec.strokes:
        if st.kind == "cutout":
            continue
        d_full = _stroke_sdf_single(X, Y, Z, st)
        if st.kind == "plate":
            if has_stroke_skel_f and (
                flair_f <= 0.25
                or getattr(st, "mode_hint", None) in ("ribbed_monocoque", "solid_shell", "exoskeleton_ribs")
            ):
                frame_sdf = _smooth_union(frame_sdf, d_full, k=k_f)
                continue
            min_plate_r = min(float(st.radius_start), float(st.radius_end))
            rim_scale = float(np.clip(float(plate_rim_ratio) / 0.80, 0.72, 1.15))
            rim_w = max(float(voxel_mm) * 2.5, float(shell_mm) * 2.0, 6.2) * rim_scale
            if min_plate_r < rim_w * 1.65:
                frame_sdf = _smooth_union(frame_sdf, d_full, k=k_f)
                continue
            pts_np = np.asarray(st.points, dtype=np.float32)
            total_l = float(np.sum(np.linalg.norm(np.diff(pts_np, axis=0), axis=1))) if len(pts_np) >= 2 else 40.0
            minor_flat = min(float(st.flatten_z), float(st.flatten_y))
            fz_inner = min(0.85, max(minor_flat * 2.2, 0.14))
            r_in_start = max(2.5, float(st.radius_start) - rim_w)
            r_in_end = max(2.5, float(st.radius_end) - rim_w)
            half_t_in = max(r_in_start, r_in_end) * fz_inner
            bevel_in = half_t_in * 0.62
            trim_f = float(np.clip((rim_w + bevel_in + 0.5) / max(total_l, 1.0), 0.04, 0.22))
            trimmed_pts = _trim_stroke_polyline(st.points, trim_frac=trim_f)
            upd: Dict[str, Any] = {
                "points": trimmed_pts,
                "radius_start": r_in_start,
                "radius_end": r_in_end,
            }
            if float(st.flatten_z) <= float(st.flatten_y):
                upd["flatten_z"] = fz_inner
            else:
                upd["flatten_y"] = fz_inner
            upd.update(inset_explicit_plate(st, rim_w, thicken=2.2))
            st_inner = st.model_copy(update=upd)
            d_inner = _stroke_sdf_single(X, Y, Z, st_inner)
            plate_frame = np.maximum(d_full, -d_inner)

            if include_midrib:
                r_mid = max(voxel_mm * 1.65, min(st.radius_start, st.radius_end) * min(st.flatten_y, st.flatten_z) * 1.15)
                st_mid = st.model_copy(
                    update={
                        "kind": "spine",
                        "radius_start": r_mid,
                        "radius_end": r_mid,
                        "flatten_y": 1.0,
                        "flatten_z": 1.0,
                    }
                )
                d_mid = np.maximum(d_full, _stroke_sdf_single(X, Y, Z, st_mid))
                plate_frame = np.minimum(plate_frame, d_mid)

            # Optional load collar pad (disabled for openwork/truss so perforations span cleanly across seat & backrest)
            if include_load_cap:
                for lz in load_zones:
                    d_lz = zone_sdf(X, Y, Z, lz, use_hole=False)
                    load_cap = np.maximum(d_full, d_lz - max(voxel_mm * 1.25, shell_mm * 0.65))
                    plate_frame = np.minimum(plate_frame, load_cap)

            for d_cut in non_pocket_cuts:
                plate_frame = np.maximum(plate_frame, -d_cut)
            frame_sdf = _smooth_union(frame_sdf, plate_frame, k=k_f)
        else:
            min_r = min(st.radius_start, st.radius_end) * min(st.flatten_y, st.flatten_z)
            pts_arr = np.asarray(st.points, dtype=np.float32)
            if st.kind == "spine" and len(pts_arr) >= 2 and min_r >= helix_min_r:
                # Only bulky trunk/column spines get a helical open-core cage; slim limbs/armrests stay smooth
                tendon_t = max(voxel_mm * 1.4, shell_mm * 0.72)
                tube_shell = np.maximum(d_full, -(d_full + tendon_t))
                p0, p1 = pts_arr[0], pts_arr[-1]
                ax_vec = p1 - p0
                ax_len = float(np.linalg.norm(ax_vec))
                if ax_len > 1e-3:
                    u_ax = ax_vec / ax_len
                    ref = np.array([1.0, 0.0, 0.0], dtype=np.float32) if abs(float(u_ax[2])) > 0.85 else np.array([0.0, 0.0, 1.0], dtype=np.float32)
                    e1 = np.cross(u_ax, ref)
                    e1 = e1 / max(float(np.linalg.norm(e1)), 1e-5)
                    e2 = np.cross(u_ax, e1)
                    rx, ry, rz = X - float(p0[0]), Y - float(p0[1]), Z - float(p0[2])
                    u_pos = rx * float(u_ax[0]) + ry * float(u_ax[1]) + rz * float(u_ax[2])
                    t_norm = np.clip(u_pos / ax_len, 0.0, 1.0)
                    c1 = rx * float(e1[0]) + ry * float(e1[1]) + rz * float(e1[2])
                    c2 = rx * float(e2[0]) + ry * float(e2[1]) + rz * float(e2[2])
                    theta = np.arctan2(c2, c1)
                    pitch_k = (2.0 * np.pi) / max(float(spec.bionic.trabecular_scale_mm) * 2.2, 18.0)
                    helix_cut = (0.18 - np.cos(3.0 * theta + u_pos * pitch_k)) * max(voxel_mm * 2.2, min_r * 0.42)
                    ring_cut = (0.72 - np.abs(np.cos(u_pos * (np.pi / max(float(spec.bionic.trabecular_scale_mm) * 1.6, 14.0))))) * max(voxel_mm * 2.0, min_r * 0.38)
                    end_seal = np.where((t_norm < 0.14) | (t_norm > 0.86), -max(voxel_mm * 3.0, min_r), 0.0)
                    cage_sdf = np.maximum(tube_shell, np.minimum(end_seal, np.minimum(helix_cut, ring_cut)))
                    st_core = st.model_copy(
                        update={
                            "radius_start": max(voxel_mm * 1.25, st.radius_start * 0.34),
                            "radius_end": max(voxel_mm * 1.25, st.radius_end * 0.34),
                        }
                    )
                    spine_skeleton = np.minimum(cage_sdf, _stroke_sdf_single(X, Y, Z, st_core))
                    frame_sdf = _smooth_union(frame_sdf, spine_skeleton, k=k_f)
                else:
                    frame_sdf = _smooth_union(frame_sdf, d_full, k=k_f)
            else:
                frame_sdf = _smooth_union(frame_sdf, d_full, k=k_f)

    # 2. Solid body zones: perimeter leaf rims + X-root midribs on panels; spiraling 3-tendon cage on bulky cylinders
    solid_bodies = [z for z in spec.zones if z.role == "solid_body"]
    for sb in solid_bodies:
        d_sb = bionic_solid_body_sdf(X, Y, Z, sb, spec)
        cx, cy, cz = sb.center
        dx = X - cx
        dy = Y - cy
        dz = Z - cz

        if sb.shape == "box":
            rx = max(float(sb.radius), 1.0)
            ry = float(sb.hole_radius) if sb.hole_radius > 0.2 else rx
            rz = max(float(sb.height) * 0.5, 1.0)
            exts_sorted = sorted([(rx, 0), (ry, 1), (rz, 2)], key=lambda t: t[0])
            _min_ext, min_ax = exts_sorted[0]
            mid_ext, _mid_ax = exts_sorted[1]
            max_ext, _max_ax = exts_sorted[2]

            if max_ext > 2.15 * mid_ext and mid_ext < max_dim * 0.16:
                bar_core = d_sb + max(0.0, min(mid_ext * 0.36, voxel_mm * 1.15))
                frame_sdf = _smooth_union(frame_sdf, bar_core, k=k_f)
            else:
                if min_ax == 2:
                    sb_in = sb.model_copy(
                        update={"radius": rx * 0.74, "hole_radius": ry * 0.74, "height": sb.height * 3.2}
                    )
                    c1, c2, s1, s2 = dx, dy, rx, ry
                elif min_ax == 1:
                    sb_in = sb.model_copy(
                        update={"radius": rx * 0.74, "hole_radius": ry * 3.2, "height": sb.height * 0.74}
                    )
                    c1, c2, s1, s2 = dx, dz, rx, rz
                else:
                    sb_in = sb.model_copy(
                        update={"radius": rx * 3.2, "hole_radius": ry * 0.74, "height": sb.height * 0.74}
                    )
                    c1, c2, s1, s2 = dy, dz, ry, rz

                d_in = bionic_solid_body_sdf(X, Y, Z, sb_in, spec)
                rim_only = np.maximum(d_sb, -d_in)
                rib_w = max(voxel_mm * 1.55, min(s1, s2) * 0.095)
                midrib = np.abs(c1) - rib_w
                diag_rib = np.abs(np.abs(c1) * (s2 / max(s1, 1.0)) - np.abs(c2) * 0.82) - rib_w * 0.88
                ribs_in_panel = np.maximum(d_sb, np.minimum(midrib, diag_rib))
                frame_sdf = _smooth_union(frame_sdf, np.minimum(rim_only, ribs_in_panel), k=k_f)

        elif sb.shape == "cylinder":
            r_c = max(float(sb.radius), 1.0)
            half_h = max(float(sb.height) * 0.5, 1.0)
            if r_c <= max(voxel_mm * 3.0, 6.5):
                frame_sdf = _smooth_union(frame_sdf, d_sb, k=k_f)
            else:
                if sb.axis == "x":
                    ax_c, t1, t2 = dx, dy, dz
                elif sb.axis == "y":
                    ax_c, t1, t2 = dy, dx, dz
                else:
                    ax_c, t1, t2 = dz, dx, dy
                u = np.clip(ax_c / half_h, -1.0, 1.0)
                theta = np.arctan2(t2, t1)
                tendon_cut = (0.35 - np.cos(3.0 * theta + 2.1 * u)) * r_c * 0.36
                cap_keep = (0.72 - np.abs(u)) * half_h * 0.45
                core_d = d_sb + min(r_c * 0.24, max(voxel_mm * 1.1, r_c * 0.20))
                cyl_frame = np.minimum(core_d, np.maximum(d_sb, np.minimum(tendon_cut, cap_keep)))
                frame_sdf = _smooth_union(frame_sdf, cyl_frame, k=k_f)
        else:
            frame_sdf = _smooth_union(frame_sdf, np.maximum(d_sb, -(d_sb + shell_mm * 1.1)), k=k_f)

    if len(solid_bodies) >= 2:
        gussets = build_bionic_member_gussets_sdf(X, Y, Z, spec, voxel_mm)
        frame_sdf = _smooth_union(frame_sdf, gussets + max(0.0, voxel_mm * 0.35), k=k_f)

    for d_cut in non_pocket_cuts:
        frame_sdf = np.maximum(frame_sdf, -d_cut)

    gp_frame, z_g_frame = build_ground_contact_pads_sdf(
        X, Y, Z, spec, voxel_mm, load_shares=load_shares
    )
    if z_g_frame is not None:
        frame_sdf = _smooth_union(frame_sdf, gp_frame, k=max(1.5, min(k_f, voxel_mm * 1.35)))
        frame_sdf = np.maximum(frame_sdf, float(z_g_frame) - Z)

    return np.maximum(base_env, frame_sdf).astype(np.float32)


def _build_sculpt_skeletal_truss_sdf(
    spec_eff: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    base_env: np.ndarray,
    voxel_mm: float,
    shell_mm: float,
    max_dim: float,
    eff_scale_mm: float,
    struct_drive: np.ndarray,
    sf_scale: float,
    pattern: str,
    patterns_mix: List[str],
    centers: List[Tuple[float, float, float]],
    load_dir: Tuple[float, float, float],
    vm_highres: Optional[np.ndarray],
    all_plate_sdf: np.ndarray,
    occupant_air_mask: np.ndarray,
    is_hollow_shell: bool,
    seam_k: float,
    load_shares: Optional[Dict[str, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """
    Build a genuine crisp 3D Warren / X-diagrid spaceframe truss for `organic_sculpt` parts
    (slender perimeter rails, unbroken tubular limbs, open diagonal X-truss bays on plates
    or geodesic roll-cage diagonals on hollow aerodynamic fairings, plus clean under-seat &
    dorsal Eiffel tension struts free of anchor spikes).
    """
    pat_eff = pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "plant_venation"
    pat_field = _evaluate_surface_relief_field(
        pat_eff, X, Y, Z, eff_scale_mm, centers, voxel_mm, max_dim, load_dir=load_dir,
        patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
        principal_dir_field=principal_dir_field,
    )
    pitch = max(eff_scale_mm * 2.45, max_dim * 0.145, 20.0)
    plate_strokes = [st for st in spec_eff.strokes if st.kind == "plate" and len(st.points) >= 2]
    if plate_strokes:
        pts_all = np.concatenate([np.asarray(st.points, dtype=np.float32) for st in plate_strokes], axis=0)
        x_span = float(np.ptp(pts_all[:, 0]))
        y_span = float(np.ptp(pts_all[:, 1]))
        z_span = float(np.ptp(pts_all[:, 2]))
        if x_span < 0.45 * max(y_span, z_span, 1e-3):
            s_lat, s_lon = Y, Z + 0.58 * X
        else:
            s_lat, s_lon = X, Y + 0.58 * Z
    else:
        s_lat, s_lon = X, Y + 0.58 * Z

    bionic_flair_st = float(np.clip(getattr(spec_eff.bionic, "bionic_flair", 0.55), 0.0, 1.0))
    warp = (pat_field - 0.5) * 0.30 * (1.15 * bionic_flair_st)
    u1 = (0.7071 * s_lat + 0.7071 * s_lon) * (np.pi / pitch) + warp
    u2 = (0.7071 * s_lat - 0.7071 * s_lon) * (np.pi / pitch) - warp
    rib_r = max(voxel_mm * 0.95, shell_mm * 0.32) * sf_scale * (0.86 + 0.18 * struct_drive)
    diag_sdf = np.minimum(np.abs(np.cos(u1)), np.abs(np.cos(u2))) * (pitch / np.pi) - rib_r

    if is_hollow_shell:
        frame_sdf = _build_sculpt_frame_sdf(
            spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, struct_drive,
            keep_solid_limbs=True, include_midrib=False, include_load_cap=False, plate_rim_ratio=0.78,
            load_shares=load_shares,
        )
        diag_shell = np.maximum(base_env, diag_sdf * 0.92)
        sdf = _smooth_union(diag_shell, frame_sdf, k=seam_k)
        return np.maximum(base_env - voxel_mm * 0.35, sdf).astype(np.float32)

    frame_sdf = _build_sculpt_frame_sdf(
        spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, struct_drive,
        keep_solid_limbs=True, include_midrib=False, include_load_cap=False, plate_rim_ratio=0.76,
        load_shares=load_shares,
    )
    if plate_strokes:
        plate_truss = np.maximum(all_plate_sdf, diag_sdf)
        for st_cut in spec_eff.strokes:
            if st_cut.kind == "cutout" and not getattr(st_cut, "applies_to", None):
                plate_truss = np.maximum(plate_truss, -_stroke_sdf_single(X, Y, Z, st_cut))
        sdf = np.maximum(base_env, _smooth_union(frame_sdf, plate_truss, k=seam_k))

        # Lean parametric Eiffel-style under-seat & dorsal diagonal braces (strictly outside foot pads & occupant zone)
        env_in = base_env < 0.0
        ancs = [z for z in spec_eff.zones if z.role in ("anchor", "ground_contact")]
        limb_strokes = [
            st for st in spec_eff.strokes
            if st.kind not in ("plate", "cutout") and len(st.points) >= 2
        ]
        if ancs and np.any(env_in) and not has_explicit_stroke_skeleton(spec_eff):
            z_floor = float(np.min(Z[env_in]))
            # Locate lowest horizontal seat/base plate midpoint
            horiz_cands = []
            for pst in plate_strokes:
                pts_p = np.asarray(pst.points, dtype=np.float32)
                if float(np.ptp(pts_p[:, 2])) <= 0.45 * max(float(np.ptp(pts_p[:, 0])), float(np.ptp(pts_p[:, 1])), 1.0):
                    horiz_cands.append(np.mean(pts_p, axis=0))
            if horiz_cands:
                seat_pt = min(horiz_cands, key=lambda c: float(c[2]))
            else:
                seat_pt = np.mean([np.mean(np.asarray(st.points, dtype=np.float32), axis=0) for st in plate_strokes], axis=0)

            hub_pt = np.array(
                [float(seat_pt[0]), float(seat_pt[1]), max(z_floor + 14.0, float(seat_pt[2]) - max_dim * 0.085)],
                dtype=np.float32,
            )
            r_br = max(voxel_mm * 0.96, shell_mm * 0.38)
            braces = np.full(X.shape, 1e6, dtype=np.float32)

            # Collect upper shaft attachment points (~55% up each leg/limb, never down at floor foot pads)
            shaft_pts: List[np.ndarray] = []
            for st_l in limb_strokes:
                pts_l = np.asarray(st_l.points, dtype=np.float32)
                z_lo, z_hi = float(np.min(pts_l[:, 2])), float(np.max(pts_l[:, 2]))
                if z_hi - z_lo > max_dim * 0.12 and z_lo < float(seat_pt[2]):
                    # Pick point ~52% up from lowest to seat-junction point
                    idx_mid = len(pts_l) // 2
                    p_m = pts_l[idx_mid].copy()
                    if float(p_m[2]) > z_floor + 0.28 * (float(seat_pt[2]) - z_floor):
                        shaft_pts.append(p_m)
            if not shaft_pts:
                for az in ancs:
                    az_p = np.array(az.center, dtype=np.float32)
                    p_m = 0.52 * az_p + 0.48 * np.array([az_p[0], az_p[1], float(seat_pt[2])], dtype=np.float32)
                    shaft_pts.append(p_m)

            keep_outs = [z for z in spec_eff.zones if z.role == "keep_out"]
            brace_arch_specs: List[Tuple[np.ndarray, np.ndarray, np.ndarray, float, float, float, int, float]] = []
            for p_sh in shaft_pts[:6]:
                if float(np.linalg.norm(hub_pt - p_sh)) > 12.0:
                    off_b = np.array([0.0, 0.0, 0.08 * float(np.linalg.norm(hub_pt - p_sh))], dtype=np.float32)
                    brace_arch_specs.append((p_sh, hub_pt, off_b, r_br * 0.96, r_br, r_br * 0.78, 7, 0.10))

            # Cross-bracing on left & right leg pairs (strictly mid-leg, never near floor feet)
            left_pts = [p for p in shaft_pts if float(p[0]) < float(seat_pt[0]) - 5.0]
            right_pts = [p for p in shaft_pts if float(p[0]) > float(seat_pt[0]) + 5.0]
            for side_pts in (left_pts, right_pts):
                if len(side_pts) >= 2:
                    side_pts_sorted = sorted(side_pts, key=lambda p: float(p[1]))
                    p_rear, p_front = side_pts_sorted[0], side_pts_sorted[-1]
                    if float(np.linalg.norm(p_front - p_rear)) > 14.0:
                        off_s = np.array([0.0, 0.0, 4.0], dtype=np.float32)
                        brace_arch_specs.append((p_rear, p_front, off_s, r_br * 0.88, r_br * 0.88, r_br * 0.72, 6, 0.06))
            braces = _eval_arch_union_narrow_band(X, Y, Z, voxel_mm, brace_arch_specs, blend_k=max(1.5, seam_k * 0.7))

            # Keep braces safely behind/under occupant clearance and clear of floor/cutouts
            floor_clear = (float(z_floor) + float(voxel_mm) * 2.5) - Z
            brace_safe = np.maximum(braces, floor_clear)
            if np.any(occupant_air_mask):
                brace_safe = np.maximum(brace_safe, -_mask_to_sdf(occupant_air_mask, voxel_mm))
            for ko in keep_outs:
                brace_safe = np.maximum(brace_safe, 2.0 - zone_sdf(X, Y, Z, ko, use_hole=False))
            for st_cut in spec_eff.strokes:
                if st_cut.kind == "cutout" and not getattr(st_cut, "applies_to", None):
                    brace_safe = np.maximum(brace_safe, 2.0 - _stroke_sdf_single(X, Y, Z, st_cut))
            combined = _smooth_union(sdf, brace_safe, k=seam_k * 0.85)
            sdf = _keep_connected_to_core(combined, sdf < 0.0, voxel_mm)
        else:
            sdf = _keep_connected_to_core(sdf, frame_sdf < 0.0, voxel_mm)
    else:
        truss_3d = build_skeletal_truss_sdf(
            spec_eff, X, Y, Z, voxel_mm, rho_fem=struct_drive, strut_scale=0.82 * sf_scale, chords_only=False
        )
        truss_safe = (
            np.maximum(truss_3d, -_mask_to_sdf(occupant_air_mask, voxel_mm))
            if np.any(occupant_air_mask)
            else truss_3d
        )
        sdf = _smooth_union(frame_sdf, np.maximum(base_env - max_dim * 0.03, truss_safe), k=seam_k)

    return sdf.astype(np.float32)


def _build_double_skin_sdf(
    spec_eff: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    base_env: np.ndarray,
    voxel_mm: float,
    shell_mm: float,
    max_dim: float,
    scale_mm: float,
    strut_r_field: np.ndarray,
    struct_drive: np.ndarray,
    porosity: float,
    pattern: str,
    patterns_mix: List[str],
    centers: List[Tuple[float, float, float]],
    load_dir: Tuple[float, float, float],
    vm_highres: Optional[np.ndarray],
    protect_sdf: np.ndarray,
    ergo_contact_shield: np.ndarray,
    is_sculpt: bool,
    seam_k: float,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """
    Build a true Double-Skin 3D Sandwich structure: pierced contoured outer cortex + offset inner liner shell
    + recessed 3D bionic lattice spacer core clearly visible through bevelled architectural reveal windows.
    """
    w_out = max(voxel_mm * 1.40, shell_mm * 0.56)
    recess = max(voxel_mm * 0.72, w_out * 0.48)
    gap_mm = max(shell_mm * 1.20, voxel_mm * 2.2)
    outer_cortex = np.maximum(base_env, -(base_env + w_out))

    lat_scale = max(float(scale_mm) * (1.40 if is_sculpt else 1.15), voxel_mm * 6.2, 12.5)
    active_m = base_env <= max(voxel_mm * 0.9, 1.2)
    lat_core = _select_openwork_lattice_sdf(
        pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "voronoi_truss",
        X, Y, Z, lat_scale, voxel_mm, max_dim, strut_r_field * 0.90,
        active_mask=active_m, porosity=max(porosity, 0.50), rho_fem=struct_drive,
        centers=centers, load_dir=load_dir, patterns_mix=patterns_mix, vm_highres=vm_highres,
        principal_dir_field=principal_dir_field,
    )
    # Recess core infill slightly beneath the outer cortex so reveal windows show real 3D step-down depth
    core_bound = base_env + (recess * 0.65 if is_sculpt else recess)
    core_infill = np.maximum(core_bound, lat_core)

    inside_vals = struct_drive[base_env < 0]
    drive_ref = float(np.percentile(inside_vals, 68)) if inside_vals.size > 16 else 0.50
    drive_ref = max(drive_ref, 0.28)
    drive_norm = struct_drive / drive_ref

    # Large organic honeycomb/voronoi fenestration windows in lower-stress regions
    win_pat = _evaluate_surface_relief_field(
        "honeycomb_diatom" if pattern == "solid" else pattern,
        X, Y, Z, max(lat_scale * 1.85, max_dim * 0.13, 22.0), centers, voxel_mm, max_dim,
        load_dir=load_dir, patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
        principal_dir_field=principal_dir_field,
    )
    stress_open = (0.94 - drive_norm) * 16.0
    pattern_open = (0.48 - win_pat) * 15.0 * (1.0 - np.clip(drive_norm - 0.85, 0.0, 0.65))
    win_cut = np.minimum(protect_sdf - max(shell_mm * 1.2, voxel_mm * 2.4), np.maximum(stress_open, pattern_open))

    if is_sculpt:
        # On sculpts/chairs: keep slim outer rim rails & primary loaded ergo center strips,
        # while opening reveal bays across flanks, upper/backrest wings, and dorsal skins!
        ergo_primary = ergo_contact_shield & ((drive_norm > 0.72) | (win_pat > 0.52))
        win_cut = np.where(ergo_primary, -10.0, win_cut)
        frame_rim = _build_sculpt_frame_sdf(
            spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, struct_drive,
            keep_solid_limbs=True, include_midrib=False, include_load_cap=False, plate_rim_ratio=0.80,
        )
        win_cut = np.minimum(win_cut, frame_rim)
        core_keep = frame_rim < 0.0
    else:
        rim_chords = build_skeletal_truss_sdf(
            spec_eff, X, Y, Z, voxel_mm, rho_fem=None, strut_scale=0.66, chords_only=True
        )
        win_cut = np.minimum(win_cut, rim_chords)
        core_keep = (protect_sdf < max(shell_mm * 1.2, voxel_mm * 2.4)) | (rim_chords < 0.0)

    windowed_outer = np.maximum(outer_cortex, win_cut)
    sdf = _smooth_union(windowed_outer, core_infill, k=seam_k)

    if np.any(base_env < -(gap_mm + voxel_mm * 1.2)):
        w_in = max(voxel_mm * 1.35, shell_mm * 0.52)
        inner_skin = np.maximum(base_env + gap_mm, -(base_env + gap_mm + w_in))
        sdf = _smooth_union(sdf, inner_skin, k=seam_k)
    elif is_sculpt and np.any(ergo_contact_shield):
        ergo_liner = np.maximum(base_env, _mask_to_sdf(ergo_contact_shield, voxel_mm))
        sdf = _smooth_union(sdf, np.maximum(ergo_liner, -(base_env + w_out * 1.15)), k=seam_k)

    sdf = np.maximum(base_env, sdf).astype(np.float32)
    return _keep_connected_to_core(sdf, core_keep | (sdf < 0.0), voxel_mm)


_MODE_STRESS_AFFINITY: Dict[str, float] = {
    "solid_shell": 0.95,
    "ribbed_monocoque": 0.88,
    "exoskeleton_ribs": 0.78,
    "double_skin": 0.65,
    "graded_cellular": 0.55,
    "geodesic_diagrid": 0.48,
    "tension_membrane": 0.40,
    "skeletal_truss": 0.28,
    "openwork_lattice": 0.18,
    "hyper_spatial": 0.15,
}

_OPENWORK_OR_CELLULAR_MODES = {
    "openwork_lattice",
    "skeletal_truss",
    "geodesic_diagrid",
    "graded_cellular",
    "double_skin",
    "hyper_spatial",
}


def _select_diverse_modes(modes: List[str], max_count: int = 5) -> List[str]:
    """Keep up to `max_count` modes spanning the structural stress-affinity spectrum."""
    ordered = sorted(dict.fromkeys(modes), key=lambda m: _MODE_STRESS_AFFINITY.get(m, 0.5))
    if len(ordered) <= max_count:
        return ordered
    idxs = np.round(np.linspace(0, len(ordered) - 1, max_count)).astype(int)
    return [ordered[int(i)] for i in idxs]


def _compute_mode_mix_weights(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    modes: List[str],
    struct_drive: np.ndarray,
    base_env: np.ndarray,
    ergo_contact_shield: np.ndarray,
    is_sculpt: bool,
) -> np.ndarray:
    """Compute smooth spatial + FEM-stress softmax weights (n_modes, *X.shape) summing to 1.0."""
    n_modes = max(1, len(modes))
    if n_modes == 1:
        return np.ones((1, *X.shape), dtype=np.float32)

    inside = base_env <= 0.0
    if np.any(inside):
        d_ref = max(float(np.percentile(struct_drive[inside], 92)), 0.30)
        stress_norm = np.clip(struct_drive / d_ref, 0.0, 1.0).astype(np.float32)
        z_in = Z[inside]
        z_lo, z_hi = float(np.min(z_in)), float(np.max(z_in))
        z_norm = np.clip((Z - z_lo) / max(z_hi - z_lo, 1.0), 0.0, 1.0).astype(np.float32)
        x_abs = np.abs(X)
        x_hi = max(float(np.max(x_abs[inside])), 1.0)
        lat_norm = np.clip(x_abs / x_hi, 0.0, 1.0).astype(np.float32)
    else:
        stress_norm = np.clip(struct_drive, 0.0, 1.0).astype(np.float32)
        z_norm = np.full(X.shape, 0.5, dtype=np.float32)
        lat_norm = np.full(X.shape, 0.5, dtype=np.float32)

    has_openwork = any(m in _OPENWORK_OR_CELLULAR_MODES for m in modes)
    spatial_axis = np.clip(0.55 * (1.0 - z_norm) + 0.45 * (1.0 - lat_norm), 0.0, 1.0).astype(np.float32)
    if has_openwork:
        mix_coord = np.clip(0.72 * np.power(stress_norm, 1.30) + 0.28 * spatial_axis, 0.0, 1.0).astype(np.float32)
        if is_sculpt and np.any(ergo_contact_shield):
            ergo_primary = ergo_contact_shield & (stress_norm > 0.48)
            mix_coord = np.where(ergo_contact_shield, np.maximum(mix_coord, 0.42), mix_coord).astype(np.float32)
            mix_coord = np.where(ergo_primary, np.maximum(mix_coord, 0.84), mix_coord).astype(np.float32)
        sigma = max(0.11, 0.40 / float(n_modes))
    else:
        mix_coord = np.clip(0.56 * stress_norm + 0.44 * spatial_axis, 0.0, 1.0).astype(np.float32)
        if is_sculpt and np.any(ergo_contact_shield):
            # Gently bias occupant contact A-surface toward the highest-affinity (smoothest) mode in the mix
            mix_coord = np.where(ergo_contact_shield, np.maximum(mix_coord, 0.88), mix_coord).astype(np.float32)
        sigma = max(0.16, 0.56 / float(n_modes))

    centers_t = np.linspace(0.0, 1.0, n_modes, dtype=np.float32)
    logits = np.stack([-((mix_coord - t_i) ** 2) / (2.0 * sigma * sigma) for t_i in centers_t], axis=0)
    logits = logits - np.max(logits, axis=0, keepdims=True)
    exp_w = np.exp(logits).astype(np.float32)
    return (exp_w / np.maximum(np.sum(exp_w, axis=0, keepdims=True), 1e-5)).astype(np.float32)


def _apply_stroke_mode_hints(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    spec_eff: BionicSpec,
    base_sdf: np.ndarray,
    eval_single_mode_fn: Any,
    base_modes: List[str],
    voxel_mm: float,
    cached_mode_sdfs: Optional[Dict[str, np.ndarray]] = None,
) -> Tuple[np.ndarray, List[str]]:
    """Blend stroke-level structural `mode_hint` overrides smoothly into the global SDF."""
    hint_groups: Dict[str, List[OrganicStroke]] = {}
    for st in spec_eff.strokes:
        if st.kind == "cutout":
            continue
        mh = getattr(st, "mode_hint", None)
        if mh and isinstance(mh, str):
            hint_groups.setdefault(mh, []).append(st)

    if not hint_groups:
        return base_sdf, []

    hinted_modes = list(hint_groups.keys())[:4]
    if len(base_modes) == 1 and len(hinted_modes) == 1 and hinted_modes[0] == base_modes[0]:
        return base_sdf, hinted_modes

    trans_mm = max(8.0, float(voxel_mm) * 5.0)
    alphas: List[np.ndarray] = []
    sdf_map: Dict[str, np.ndarray] = dict(cached_mode_sdfs or {})
    if len(base_modes) == 1 and base_modes[0] not in sdf_map:
        sdf_map[base_modes[0]] = base_sdf

    for mh in hinted_modes:
        d_min = np.full(X.shape, 1e6, dtype=np.float32)
        for st in hint_groups[mh]:
            d_min = np.minimum(d_min, _stroke_sdf_single(X, Y, Z, st))
        t = np.clip(1.0 - np.maximum(d_min, 0.0) / trans_mm, 0.0, 1.0).astype(np.float32)
        alpha = (t * t * (3.0 - 2.0 * t)).astype(np.float32)
        alphas.append(alpha)
        if mh not in sdf_map:
            sdf_map[mh] = eval_single_mode_fn(mh)

    hint_sum = np.zeros(X.shape, dtype=np.float32)
    for alpha in alphas:
        hint_sum += alpha
    w_base = np.clip(1.0 - hint_sum, 0.0, 1.0).astype(np.float32)
    denom = np.maximum(w_base + hint_sum, 1e-5).astype(np.float32)

    out_sdf = (w_base / denom) * base_sdf
    for mh, alpha in zip(hinted_modes, alphas):
        out_sdf = out_sdf + (alpha / denom) * sdf_map[mh]
    return out_sdf.astype(np.float32), sorted(hinted_modes)


def _compute_target_min_wall_mm(spec: BionicSpec) -> Tuple[float, float]:
    """Derive nozzle diameter and target minimum printable wall thickness [mm]."""
    nozzle_mm = float(np.clip(getattr(spec.bionic, "nozzle_mm", 0.4), 0.15, 2.0))
    explicit_min = getattr(spec.bionic, "min_wall_mm", None)
    if explicit_min is not None:
        return round(nozzle_mm, 2), round(float(explicit_min), 2)
    mid = str(getattr(spec, "print_material", None) or spec.material).lower()
    if any(tok in mid for tok in ("cf", "gf", "carbon", "wood")):
        target = max(nozzle_mm * 4.0, 1.6)
    elif mid in ("ti64", "alsi10mg", "ss316l", "pa12_sls", "resin_tough"):
        target = max(0.8, nozzle_mm * 2.0)
    elif mid in ("concrete_3dp", "concrete", "reinforced_concrete", "geopolymer"):
        target = max(nozzle_mm * 3.0, 12.0)
    else:
        target = max(nozzle_mm * 3.0, 1.2)
    return round(nozzle_mm, 2), round(target, 2)


def _measure_voxel_wall_thickness(
    sdf: np.ndarray,
    dx: float,
    dy: float,
    dz: float,
    target_min_wall_mm: float,
) -> Dict[str, Any]:
    """Measure 3D medial wall/strut thickness directly on the voxel SDF before Marching Cubes."""
    from scipy.ndimage import distance_transform_edt, maximum_filter

    solid = sdf < 0.0
    if not np.any(solid):
        return {
            "min_wall_target_mm": round(float(target_min_wall_mm), 2),
            "measured_min_wall_mm": 0.0,
            "median_wall_mm": 0.0,
            "thin_wall_pct": 100.0,
            "wall_thickness_ok": False,
            "voxel_sampling_mm": round(float(max(dx, dy, dz)), 2),
        }

    stride = 2 if solid.size > 450_000 else 1
    solid_s = solid[::stride, ::stride, ::stride] if stride > 1 else solid
    if not np.any(solid_s):
        solid_s = solid
        stride = 1
    sampling = (float(dx) * stride, float(dy) * stride, float(dz) * stride)
    edt = distance_transform_edt(solid_s, sampling=sampling).astype(np.float32)
    local_max = maximum_filter(edt, size=3)
    medial = solid_s & (edt > 0.0) & (edt >= local_max - 1e-4)
    if int(np.count_nonzero(medial)) < 20:
        medial = solid_s & (edt > 0.0)

    thickness_mm = 2.0 * edt[medial]
    if thickness_mm.size == 0:
        measured_min_mm = 0.0
        median_mm = 0.0
        thin_pct = 100.0
    else:
        measured_min_mm = float(np.percentile(thickness_mm, 5))
        median_mm = float(np.median(thickness_mm))
        thin_pct = float(100.0 * np.mean(thickness_mm < float(target_min_wall_mm)))

    wall_ok = bool(thin_pct <= 12.0 and measured_min_mm >= 0.78 * float(target_min_wall_mm))
    return {
        "min_wall_target_mm": round(float(target_min_wall_mm), 2),
        "measured_min_wall_mm": round(measured_min_mm, 2),
        "median_wall_mm": round(median_mm, 2),
        "thin_wall_pct": round(thin_pct, 1),
        "wall_thickness_ok": wall_ok,
        "voxel_sampling_mm": round(float(max(sampling)), 2),
    }


def _measure_void_percolation(
    sdf: np.ndarray,
    dx: float,
    dy: float,
    dz: float,
) -> Dict[str, Any]:
    """Check whether all void cavities percolate to the exterior boundary (trapped powder/resin detection)."""
    from scipy.ndimage import label

    void = sdf >= 0.0
    if not np.any(void):
        return {
            "trapped_pocket_count": 0,
            "trapped_void_volume_cm3": 0.0,
            "largest_pocket_cm3": 0.0,
            "trapped_void_pct_of_solid": 0.0,
            "void_percolating": True,
            "voxel_sampling_mm": round(float(max(dx, dy, dz)), 2),
        }

    stride = 2 if void.size > 450_000 else 1
    void_s = void[::stride, ::stride, ::stride] if stride > 1 else void
    if void_s.size == 0:
        void_s = void
        stride = 1

    vox_vol_mm3 = float(dx) * float(stride) * float(dy) * float(stride) * float(dz) * float(stride)
    solid_vox = int(np.count_nonzero(~void_s))

    # Pad 1 voxel of exterior True around the downsampled grid so stride=2 never seals off the outer boundary.
    void_padded = np.pad(void_s, 1, mode="constant", constant_values=True)
    labels, num_features = label(void_padded)
    if num_features <= 1:
        return {
            "trapped_pocket_count": 0,
            "trapped_void_volume_cm3": 0.0,
            "largest_pocket_cm3": 0.0,
            "trapped_void_pct_of_solid": 0.0,
            "void_percolating": True,
            "voxel_sampling_mm": round(float(max(dx, dy, dz) * stride), 2),
        }

    ext_label = int(labels[0, 0, 0])
    counts = np.bincount(labels.ravel())
    min_vox_thresh = 3
    trapped_counts = [
        int(counts[lbl])
        for lbl in range(1, num_features + 1)
        if lbl != ext_label and int(counts[lbl]) >= min_vox_thresh
    ]
    trapped_pocket_count = len(trapped_counts)
    total_trapped_vox = int(sum(trapped_counts))
    max_pocket_vox = int(max(trapped_counts)) if trapped_counts else 0
    trapped_cm3 = (float(total_trapped_vox) * vox_vol_mm3) / 1000.0
    largest_cm3 = (float(max_pocket_vox) * vox_vol_mm3) / 1000.0
    trapped_pct = 100.0 * float(total_trapped_vox) / float(max(solid_vox, 1))

    return {
        "trapped_pocket_count": int(trapped_pocket_count),
        "trapped_void_volume_cm3": round(trapped_cm3, 4),
        "largest_pocket_cm3": round(largest_cm3, 4),
        "trapped_void_pct_of_solid": round(trapped_pct, 2),
        "void_percolating": bool(trapped_pocket_count == 0),
        "voxel_sampling_mm": round(float(max(dx, dy, dz) * stride), 2),
    }


def _build_graded_cellular_sdf(
    spec_eff: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    base_env: np.ndarray,
    voxel_mm: float,
    shell_mm: float,
    max_dim: float,
    eff_scale_mm: float,
    strut_r_field: np.ndarray,
    struct_drive: np.ndarray,
    porosity: float,
    pattern: str,
    patterns_mix: List[str],
    centers: List[Tuple[float, float, float]],
    load_dir: Tuple[float, float, float],
    vm_highres: Optional[np.ndarray],
    protect_sdf: np.ndarray,
    ergo_contact_shield: np.ndarray,
    is_sculpt: bool,
    seam_k: float,
    load_shares: Optional[Dict[str, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Build Functionally Graded Cellular (FGM) structure: continuous density & strut thickness graded by FEM stress."""
    eff_pat = pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "gyroid"
    lat_scale = max(eff_scale_mm * 1.32, max_dim * 0.072, 11.5)
    inside = base_env <= max(voxel_mm * 0.9, 1.2)
    drive_ref = max(float(np.percentile(struct_drive[base_env < 0], 85)) if np.any(base_env < 0) else 0.65, 0.30)
    drive_norm = np.clip(struct_drive / drive_ref, 0.0, 1.35).astype(np.float32)

    graded_r = (strut_r_field * (0.72 + 0.68 * np.clip(drive_norm, 0.0, 1.2))).astype(np.float32)
    lattice = _select_openwork_lattice_sdf(
        eff_pat, X, Y, Z, lat_scale, voxel_mm, max_dim, graded_r,
        active_mask=inside, porosity=float(np.clip(porosity, 0.32, 0.65)), rho_fem=struct_drive,
        centers=centers, load_dir=load_dir, patterns_mix=patterns_mix, vm_highres=vm_highres,
        principal_dir_field=principal_dir_field,
    )
    # High-stress load corridors smoothly solidify into dense cortical skin; low-stress zones grade into open cells
    solid_corridor = (0.78 - drive_norm) * max(voxel_mm * 3.2, shell_mm * 1.9)
    graded_body = np.maximum(base_env, _smooth_union(lattice, solid_corridor, k=max(1.8, seam_k)))

    if is_sculpt:
        frame_sdf = _build_sculpt_frame_sdf(
            spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, struct_drive,
            keep_solid_limbs=True, include_midrib=False, include_load_cap=False, plate_rim_ratio=0.80,
            load_shares=load_shares,
        )
        sdf = np.maximum(base_env, _smooth_union(graded_body, frame_sdf, k=seam_k))
        if np.any(ergo_contact_shield):
            ergo_pad = np.maximum(base_env, _mask_to_sdf(ergo_contact_shield, voxel_mm))
            sdf = np.maximum(base_env, _smooth_union(sdf, np.maximum(ergo_pad, -(base_env + max(voxel_mm * 1.4, shell_mm * 0.72))), k=seam_k))
        core_mask = (frame_sdf < 0.0) | ergo_contact_shield
    else:
        rim_chords = build_skeletal_truss_sdf(
            spec_eff, X, Y, Z, voxel_mm, rho_fem=None, strut_scale=0.70, chords_only=True
        )
        rim_bounded = np.minimum(np.maximum(rim_chords, base_env - shell_mm * 1.1), _build_anchor_flange_sdf(spec_eff, X, Y, Z, voxel_mm, shell_mm, max_dim))
        boss_keep = protect_sdf - max(shell_mm * 1.1, voxel_mm * 2.2)
        sdf = np.maximum(base_env, _smooth_union(graded_body, np.minimum(rim_bounded, boss_keep), k=seam_k))
        core_mask = (rim_bounded < 0.0) | (protect_sdf < max(shell_mm * 1.4, voxel_mm * 2.4))

    return _keep_connected_to_core(sdf, core_mask, voxel_mm)


def _build_geodesic_diagrid_sdf(
    spec_eff: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    base_env: np.ndarray,
    voxel_mm: float,
    shell_mm: float,
    max_dim: float,
    eff_scale_mm: float,
    struct_drive: np.ndarray,
    sf_scale: float,
    pattern: str,
    patterns_mix: List[str],
    centers: List[Tuple[float, float, float]],
    load_dir: Tuple[float, float, float],
    vm_highres: Optional[np.ndarray],
    protect_sdf: np.ndarray,
    ergo_contact_shield: np.ndarray,
    is_sculpt: bool,
    seam_k: float,
    load_shares: Optional[Dict[str, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Build 3-way triangulated Geodesic Diagrid (0 / +60 / -60 deg) shell & spaceframe ribs."""
    pat_eff = pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "euplectella_glass"
    pat_field = _evaluate_surface_relief_field(
        pat_eff, X, Y, Z, eff_scale_mm, centers, voxel_mm, max_dim,
        load_dir=load_dir, patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
        principal_dir_field=principal_dir_field,
    )
    pitch = max(eff_scale_mm * 2.35, max_dim * 0.135, 18.0)
    cx_d, cy_d, _cz_d = _domain_mid(X, Y, Z)
    plate_strokes = [st for st in spec_eff.strokes if st.kind == "plate" and len(st.points) >= 2]
    if plate_strokes:
        pts_all = np.concatenate([np.asarray(st.points, dtype=np.float32) for st in plate_strokes], axis=0)
        if float(np.ptp(pts_all[:, 0])) < 0.45 * max(float(np.ptp(pts_all[:, 1])), float(np.ptp(pts_all[:, 2])), 1.0):
            u_c, v_c = Y - cy_d, Z
        else:
            u_c, v_c = X - cx_d, 0.72 * (Y - cy_d) + 0.69 * Z
    else:
        u_c = X - cx_d
        v_c = 0.72 * (Y - cy_d) + 0.69 * Z

    bionic_flair = float(np.clip(getattr(spec_eff.bionic, "bionic_flair", 0.55), 0.0, 1.0))
    warp = (pat_field - 0.5) * 0.28 * (1.35 * bionic_flair)
    k_g = np.pi / pitch
    g1 = np.abs(np.cos(u_c * k_g + warp))
    g2 = np.abs(np.cos((0.5 * u_c + 0.866025 * v_c) * k_g - warp))
    g3 = np.abs(np.cos((0.5 * u_c - 0.866025 * v_c) * k_g + 0.5 * warp))
    rib_r = max(voxel_mm * 1.05, shell_mm * 0.36) * sf_scale * (0.85 + 0.25 * np.clip(struct_drive, 0.0, 1.2))
    diagrid_sdf = np.minimum(g1, np.minimum(g2, g3)) * (pitch / np.pi) - rib_r

    if is_sculpt:
        frame_sdf = _build_sculpt_frame_sdf(
            spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, struct_drive,
            keep_solid_limbs=True, include_midrib=False, include_load_cap=False, plate_rim_ratio=0.80,
            load_shares=load_shares,
        )
        shell_band = np.maximum(base_env, -(base_env + max(voxel_mm * 1.8, shell_mm * 1.1)))
        geo_shell = np.maximum(shell_band, diagrid_sdf)
        sdf = np.maximum(base_env, _smooth_union(geo_shell, frame_sdf, k=seam_k))
        if np.any(ergo_contact_shield):
            ergo_pad = np.maximum(base_env, _mask_to_sdf(ergo_contact_shield, voxel_mm))
            sdf = _smooth_union(sdf, np.maximum(ergo_pad, -(base_env + max(voxel_mm * 1.35, shell_mm * 0.65))), k=seam_k)
        core_mask = (frame_sdf < 0.0) | ergo_contact_shield
    else:
        shell_band = np.maximum(base_env, -(base_env + max(voxel_mm * 2.0, shell_mm * 1.3)))
        geo_core = np.maximum(base_env, diagrid_sdf)
        rim_chords = build_skeletal_truss_sdf(
            spec_eff, X, Y, Z, voxel_mm, rho_fem=None, strut_scale=0.72 * sf_scale, chords_only=True
        )
        rim_bounded = np.minimum(np.maximum(rim_chords, base_env - shell_mm * 1.1), _build_anchor_flange_sdf(spec_eff, X, Y, Z, voxel_mm, shell_mm, max_dim))
        boss_keep = protect_sdf - max(shell_mm * 1.1, voxel_mm * 2.2)
        sdf = _smooth_union(np.minimum(np.maximum(shell_band, diagrid_sdf), geo_core), np.minimum(rim_bounded, boss_keep), k=seam_k)
        sdf = np.maximum(base_env, sdf)
        core_mask = (rim_bounded < 0.0) | (protect_sdf < max(shell_mm * 1.4, voxel_mm * 2.4))

    return _keep_connected_to_core(sdf, core_mask, voxel_mm)


def _build_ribbed_monocoque_sdf(
    spec_eff: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    base_env: np.ndarray,
    voxel_mm: float,
    shell_mm: float,
    max_dim: float,
    eff_scale_mm: float,
    struct_drive: np.ndarray,
    sf_scale: float,
    pattern: str,
    patterns_mix: List[str],
    centers: List[Tuple[float, float, float]],
    load_dir: Tuple[float, float, float],
    vm_highres: Optional[np.ndarray],
    ergo_contact_shield: np.ndarray,
    is_sculpt: bool,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Build Aerospace Isogrid / Nervi Ribbed Monocoque: silky smooth A-surface skin + deep 3-way B-surface ribs."""
    pat_eff = pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "plant_venation"
    pat_field = _evaluate_surface_relief_field(
        pat_eff, X, Y, Z, eff_scale_mm, centers, voxel_mm, max_dim,
        load_dir=load_dir, patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
        principal_dir_field=principal_dir_field,
    )
    pitch = max(eff_scale_mm * 1.85, max_dim * 0.095, 14.0)
    cx_m, cy_m, _cz_m = _domain_mid(X, Y, Z)
    u_m = X - cx_m
    v_m = 0.65 * (Y - cy_m) + 0.76 * Z
    k_m = np.pi / pitch
    d1 = np.abs(np.cos(u_m * k_m))
    d2 = np.abs(np.cos((0.5 * u_m + 0.866025 * v_m) * k_m))
    d3 = np.abs(np.cos((0.5 * u_m - 0.866025 * v_m) * k_m))
    isogrid_ridge = np.clip(1.0 - np.minimum(d1, np.minimum(d2, d3)) * 2.4, 0.0, 1.0).astype(np.float32)

    bionic_flair = float(np.clip(getattr(spec_eff.bionic, "bionic_flair", 0.55), 0.0, 1.0))
    flair_gain = _compute_flair_gain(bionic_flair)
    rib_signal = np.clip(0.58 * isogrid_ridge + 0.42 * pat_field, 0.0, 1.0).astype(np.float32)
    surface_band = (np.abs(base_env) < max(shell_mm * 2.8, voxel_mm * 4.8)).astype(np.float32)
    rib_mask = surface_band * (_smooth_b_surface_mask(ergo_contact_shield) if is_sculpt else 1.0)
    rib_amp = max(voxel_mm * 1.95, min(shell_mm * 1.25, max_dim * 0.022)) * sf_scale * (0.48 + 0.52 * np.clip(struct_drive, 0.0, 1.2)) * flair_gain
    # Raise crisp ribs outward and gently scallop low-stress pockets without ever puncturing the shell
    delta = (rib_signal - 0.34) * rib_amp * rib_mask
    min_wall_guard = -(base_env + max(voxel_mm * 1.45, shell_mm * 0.55))
    sculpted = base_env - delta
    return np.where(delta < 0.0, np.minimum(sculpted, min_wall_guard), sculpted).astype(np.float32)


def _build_tension_membrane_sdf(
    spec_eff: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    base_env: np.ndarray,
    voxel_mm: float,
    shell_mm: float,
    max_dim: float,
    eff_scale_mm: float,
    struct_drive: np.ndarray,
    sf_scale: float,
    pattern: str,
    patterns_mix: List[str],
    centers: List[Tuple[float, float, float]],
    load_dir: Tuple[float, float, float],
    vm_highres: Optional[np.ndarray],
    protect_sdf: np.ndarray,
    ergo_contact_shield: np.ndarray,
    is_sculpt: bool,
    seam_k: float,
    load_shares: Optional[Dict[str, float]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Build Frei Otto / Gaudi Tensioned Membrane & Swept Catenary Arches structure."""
    pat_eff = pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "nautilus_spiral"
    pat_field = _evaluate_surface_relief_field(
        pat_eff, X, Y, Z, eff_scale_mm * 1.25, centers, voxel_mm, max_dim,
        load_dir=load_dir, patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
        principal_dir_field=principal_dir_field,
    )
    pitch = max(eff_scale_mm * 2.5, max_dim * 0.16, 20.0)
    cx_t, cy_t, cz_t = _domain_mid(X, Y, Z)
    saddle = np.sin((X - cx_t) * (np.pi / pitch)) * np.cos((Y - cy_t + 0.5 * (Z - cz_t)) * (np.pi / pitch))
    bionic_flair = float(np.clip(getattr(spec_eff.bionic, "bionic_flair", 0.55), 0.0, 1.0))
    flair_gain = _compute_flair_gain(bionic_flair)
    catenary_ribs = np.abs(saddle) < 0.22
    rib_lift = np.clip(0.32 - np.abs(saddle), 0.0, 0.32) * max(voxel_mm * 3.2, shell_mm * 1.8) * flair_gain
    inside = base_env < 0.0
    drive_ref = max(float(np.percentile(struct_drive[inside], 75)) if np.any(inside) else 0.55, 0.28)
    drive_norm = struct_drive / drive_ref

    # Scalloped tensioned membrane: thin swept webs between primary boundary arches and catenary ribs
    low_stress_pocket = (0.72 - drive_norm) * (0.45 + 0.55 * np.maximum(0.0, np.abs(saddle) - 0.38))
    if is_sculpt:
        frame_sdf = _build_sculpt_frame_sdf(
            spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, struct_drive,
            keep_solid_limbs=True, include_midrib=True, include_load_cap=False, plate_rim_ratio=0.84,
            load_shares=load_shares,
        )
        b_surf_tm = _smooth_b_surface_mask(ergo_contact_shield)
        pocket_cut = np.where(ergo_contact_shield | catenary_ribs, -10.0, low_stress_pocket * max(voxel_mm * 2.6, shell_mm * 1.4))
        membrane_web = np.maximum(base_env - rib_lift * b_surf_tm * 0.45, pocket_cut)
        membrane_web = np.maximum(membrane_web, base_env - pat_field * voxel_mm * 1.2 * b_surf_tm)
        sdf = np.maximum(base_env, _smooth_union(membrane_web, frame_sdf, k=seam_k))
        if np.any(ergo_contact_shield):
            ergo_pad = np.maximum(base_env, _mask_to_sdf(ergo_contact_shield, voxel_mm))
            sdf = np.maximum(base_env, _smooth_union(sdf, np.maximum(ergo_pad, -(base_env + max(voxel_mm * 1.35, shell_mm * 0.65))), k=seam_k))
        core_mask = (frame_sdf < 0.0) | ergo_contact_shield
    else:
        truss_arches = build_skeletal_truss_sdf(
            spec_eff, X, Y, Z, voxel_mm, rho_fem=struct_drive, strut_scale=0.84 * sf_scale, chords_only=True
        )
        pocket_cut = np.minimum(
            protect_sdf - max(shell_mm * 1.2, voxel_mm * 2.2),
            low_stress_pocket * max(voxel_mm * 2.8, shell_mm * 1.5),
        )
        membrane_web = np.maximum(base_env - rib_lift * 0.4, pocket_cut)
        sdf = np.maximum(base_env - voxel_mm * 0.6, _smooth_union(membrane_web, np.maximum(truss_arches, base_env - shell_mm), k=seam_k))
        core_mask = (truss_arches < 0.0) | (protect_sdf < max(shell_mm * 1.4, voxel_mm * 2.4))

    return _keep_connected_to_core(sdf, core_mask, voxel_mm)


def _keep_connected_to_core(
    sdf: np.ndarray,
    core_seed_mask: np.ndarray,
    voxel_mm: float,
) -> np.ndarray:
    """Remove any detached satellite islands outside the main connected structural core."""
    solid = sdf < 0.0
    if not np.any(solid):
        return sdf
    from scipy.ndimage import label as cc_label
    labeled, num = cc_label(solid)
    if num <= 1:
        return sdf
    seed_labels = np.unique(labeled[solid & core_seed_mask])
    seed_labels = seed_labels[seed_labels > 0]
    if len(seed_labels) == 0:
        counts = np.bincount(labeled[solid])
        counts[0] = 0
        seed_labels = np.array([int(np.argmax(counts))], dtype=labeled.dtype)
    keep = np.isin(labeled, seed_labels)
    drop = solid & (~keep)
    if np.any(drop):
        sdf = np.where(drop, np.maximum(sdf, max(float(voxel_mm) * 0.8, 1.0)), sdf)
    return sdf.astype(np.float32)


def _apply_hyper_spatial_expansion(
    sdf: np.ndarray,
    envelope_sdf: np.ndarray,
    spec_eff: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    shell_mm: float,
    max_dim: float,
    struct_drive: np.ndarray,
    construction_mode: str,
    spatial_freedom: float,
    pattern: str,
    patterns_mix: List[str],
    centers: List[Tuple[float, float, float]],
    load_dir: Tuple[float, float, float],
    vm_highres: Optional[np.ndarray],
    ergo_contact_shield: np.ndarray,
    occupant_air_mask: np.ndarray,
    protect_sdf: np.ndarray,
    is_sculpt: bool,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """
    Generate bold out-of-envelope 3D parametric tubular flying buttresses, counter-helical geodesic ribs,
    and spatial hoop arches whenever `hyper_spatial` mode or `spatial_freedom > 0.12` is active,
    strictly respecting human occupant ergonomics, cutouts, keep-outs, flat floor, and single connectivity.
    """
    eff_spatial = float(spatial_freedom)
    if eff_spatial <= 0.12:
        return sdf

    env_inside = envelope_sdf < 0.0
    if np.any(env_inside):
        x_in, y_in, z_in = X[env_inside], Y[env_inside], Z[env_inside]
        cx0, cy0, cz0 = float(np.mean(x_in)), float(np.mean(y_in)), float(np.mean(z_in))
        mins = [float(np.min(x_in)), float(np.min(y_in)), float(np.min(z_in))]
        maxs = [float(np.max(x_in)), float(np.max(y_in)), float(np.max(z_in))]
        z_floor = mins[2]
    else:
        cx0, cy0, cz0 = centers[0] if centers else (0.0, 0.0, 0.0)
        mins = [float(X[0, 0, 0]), float(Y[0, 0, 0]), float(Z[0, 0, 0])]
        maxs = [float(X[-1, 0, 0]), float(Y[0, -1, 0]), float(Z[0, 0, -1])]
        z_floor = mins[2]

    # Carve airy lattice core inside heavy non-sculpt regions when mode == hyper_spatial
    base_core = sdf
    if construction_mode == "hyper_spatial" and not is_sculpt:
        lat_cell = max(spec_eff.bionic.trabecular_scale_mm * 1.45, voxel_mm * 6.5, max_dim * 0.10)
        hyper_lat = _select_openwork_lattice_sdf(
            pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "gyroid",
            X, Y, Z, lat_cell, voxel_mm, max_dim, max(voxel_mm * 1.45, shell_mm * 0.62),
            active_mask=(envelope_sdf <= max(voxel_mm * 0.9, 1.5)),
            porosity=min(max(spec_eff.bionic.trabecular_porosity, 0.44), 0.52),
            rho_fem=struct_drive, centers=centers, load_dir=load_dir,
            patterns_mix=patterns_mix, vm_highres=vm_highres,
            principal_dir_field=principal_dir_field,
        )
        chords = build_skeletal_truss_sdf(
            spec_eff, X, Y, Z, voxel_mm, rho_fem=None, strut_scale=0.86, chords_only=True
        )
        base_core = _smooth_union(np.maximum(base_core, hyper_lat), np.maximum(envelope_sdf - shell_mm * 0.45, chords), k=max(2.0, voxel_mm * 1.6))
        base_core = np.minimum(base_core, np.maximum(protect_sdf - shell_mm * 0.95, envelope_sdf))

    # Align primary soaring arch span along the dominant structural axis (X on cantilevers, Z on chairs/columns)
    spans = [max(maxs[i] - mins[i], 1.0) for i in range(3)]
    coords = [X, Y, Z]
    ctrs = [cx0, cy0, cz0]
    main_ax = 2 if (is_sculpt or spans[2] >= 0.85 * max(spans)) else int(np.argmax(spans))
    perp_axs = [i for i in range(3) if i != main_ax]
    s_min, s_max = mins[main_ax], maxs[main_ax]
    span_len = max(s_max - s_min, 10.0)
    u_span = np.clip((coords[main_ax] - s_min) / span_len, 0.0, 1.0)

    t1 = coords[perp_axs[0]] - ctrs[perp_axs[0]]
    t2 = coords[perp_axs[1]] - ctrs[perp_axs[1]]
    r_perp = np.sqrt(t1 * t1 + t2 * t2 + 1e-4)
    theta = np.arctan2(t2, t1)

    if is_sculpt:
        # Build sleek C1 parametric 3D flying-buttress & dorsal cathedral arches rooted strictly inside the solid core
        # and bowed outward/dorsally into 3D space (never amputated by occupant-clearance guillotines).
        tube_r = max(voxel_mm * 1.25, shell_mm * (0.48 + 0.14 * eff_spatial), 1.85)
        fly_reach = max_dim * (0.065 + 0.155 * eff_spatial)
        half_x = max(0.5 * (maxs[0] - mins[0]), 10.0)
        half_y = max(0.5 * (maxs[1] - mins[1]), 10.0)
        height_z = max(maxs[2] - mins[2], 10.0)

        dorsal_sign_y = -1.0
        if np.any(occupant_air_mask):
            occ_y = float(np.mean(Y[occupant_air_mask]))
            dorsal_sign_y = -1.0 if occ_y >= cy0 else 1.0

        solid_pts = np.column_stack([X[base_core < 0.0], Y[base_core < 0.0], Z[base_core < 0.0]])
        if len(solid_pts) > 2000:
            solid_pts = solid_pts[::max(1, len(solid_pts) // 2000)]

        def _snap_solid(pt: np.ndarray) -> np.ndarray:
            if len(solid_pts) == 0:
                return pt.astype(np.float32)
            idx_n = int(np.argmin(np.sum((solid_pts - pt[None, :]) ** 2, axis=1)))
            return solid_pts[idx_n].astype(np.float32)

        def _safe_midpoint_offset(pa: np.ndarray, pb: np.ndarray, off_vec: np.ndarray) -> np.ndarray:
            mid = 0.5 * (pa + pb) + off_vec
            ix = int(np.clip(round((float(mid[0]) - float(X[0, 0, 0])) / max(voxel_mm, 0.2)), 0, X.shape[0] - 1))
            iy = int(np.clip(round((float(mid[1]) - float(Y[0, 0, 0])) / max(voxel_mm, 0.2)), 0, Y.shape[1] - 1))
            iz = int(np.clip(round((float(mid[2]) - float(Z[0, 0, 0])) / max(voxel_mm, 0.2)), 0, Z.shape[2] - 1))
            if np.any(occupant_air_mask) and occupant_air_mask[ix, iy, iz]:
                return np.array(
                    [off_vec[0], dorsal_sign_y * max(abs(float(off_vec[1])), fly_reach * 0.72), off_vec[2]],
                    dtype=np.float32,
                )
            return off_vec.astype(np.float32)

        k_sp = max(2.2, tube_r * 0.85, voxel_mm * 1.4)
        mid_hubs: List[np.ndarray] = []
        upper_hubs: List[np.ndarray] = []
        cage_arch_specs: List[Tuple[np.ndarray, np.ndarray, np.ndarray, float, float, float, int, float]] = []

        for sgn_x in (-1.0, 1.0):
            # 1) Lateral outrigger flying buttress from lower leg / plinth to upper shoulder flank
            p_low_target = np.array(
                [cx0 + sgn_x * half_x * 0.72, cy0 + dorsal_sign_y * half_y * 0.10, mins[2] + height_z * 0.14],
                dtype=np.float32,
            )
            p_mid_target = np.array(
                [cx0 + sgn_x * half_x * 0.76, cy0 + dorsal_sign_y * half_y * 0.35, mins[2] + height_z * 0.50],
                dtype=np.float32,
            )
            p_top_target = np.array(
                [cx0 + sgn_x * half_x * 0.58, cy0 + dorsal_sign_y * half_y * 0.78, mins[2] + height_z * 0.88],
                dtype=np.float32,
            )
            p_low = _snap_solid(p_low_target)
            p_mid = _snap_solid(p_mid_target)
            p_top = _snap_solid(p_top_target)

            off_outrigger = _safe_midpoint_offset(
                p_low, p_mid, np.array([sgn_x * fly_reach * 0.96, dorsal_sign_y * fly_reach * 0.28, -fly_reach * 0.08], dtype=np.float32)
            )
            cage_arch_specs.append((p_low, p_mid, off_outrigger, tube_r * 1.05, tube_r * 0.96, tube_r * 0.78, 12, 0.14))
            apex_out = 0.5 * (p_low + p_mid) + 0.5 * off_outrigger
            mid_hubs.append(apex_out)

            # 2) Soaring dorsal butterfly/cathedral rib sweeping from waist to upper backrest/crown
            off_dorsal = _safe_midpoint_offset(
                p_mid, p_top, np.array([sgn_x * fly_reach * 0.56, dorsal_sign_y * fly_reach * 0.95, fly_reach * 0.16], dtype=np.float32)
            )
            cage_arch_specs.append((p_mid, p_top, off_dorsal, tube_r * 0.96, tube_r * 0.88, tube_r * 0.75, 12, 0.14))
            apex_dor = 0.5 * (p_mid + p_top) + 0.5 * off_dorsal
            upper_hubs.append(apex_dor)

            # 3) Diagonal truss strut linking lateral outrigger apex directly to dorsal cathedral rib apex
            if eff_spatial > 0.35 and float(np.linalg.norm(apex_dor - apex_out)) > 10.0:
                off_tie = np.array([sgn_x * fly_reach * 0.22, dorsal_sign_y * fly_reach * 0.26, 0.0], dtype=np.float32)
                cage_arch_specs.append((apex_out, apex_dor, off_tie, tube_r * 0.82, tube_r * 0.82, tube_r * 0.70, 10, 0.08))

        # 4) Dorsal cross-vault crown hoop connecting left & right soaring wings behind the backrest
        if len(upper_hubs) == 2 and float(np.linalg.norm(upper_hubs[1] - upper_hubs[0])) > 12.0:
            off_crown = np.array([0.0, dorsal_sign_y * fly_reach * 0.48, fly_reach * 0.22], dtype=np.float32)
            cage_arch_specs.append((upper_hubs[0], upper_hubs[1], off_crown, tube_r * 0.84, tube_r * 0.84, tube_r * 0.72, 10, 0.08))

        if len(mid_hubs) == 2 and eff_spatial > 0.45 and float(np.linalg.norm(mid_hubs[1] - mid_hubs[0])) > 12.0:
            # Rear waist tension hoop connecting lateral outriggers cleanly behind the lumbar spine
            p_rear_center = _snap_solid(
                np.array([cx0, cy0 + dorsal_sign_y * half_y * 0.65, mins[2] + height_z * 0.42], dtype=np.float32)
            )
            for apex_m in mid_hubs:
                off_m = np.array([0.0, dorsal_sign_y * fly_reach * 0.30, 0.0], dtype=np.float32)
                cage_arch_specs.append((apex_m, p_rear_center, off_m, tube_r * 0.78, tube_r * 0.82, tube_r * 0.68, 8, 0.06))
        spatial_cage = _eval_arch_union_narrow_band(X, Y, Z, voxel_mm, cage_arch_specs, blend_k=k_sp)
    else:
        reach = max_dim * (0.04 + 0.11 * eff_spatial)
        arch_profile = np.maximum(np.sin(np.pi * np.clip((u_span - 0.03) / 0.94, 0.0, 1.0)), 0.0) ** 0.80
        pat_sig = _evaluate_surface_relief_field(
            pattern if (pattern != "solid" or len(patterns_mix) >= 2) else "voronoi_truss",
            X, Y, Z, max(max_dim * 0.14, 18.0), centers, voxel_mm, max_dim, load_dir=load_dir,
            patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
            principal_dir_field=principal_dir_field,
        )
        arch_reach = reach * np.clip(arch_profile * (0.92 + 0.14 * pat_sig), 0.0, 1.12)
        f_hull = envelope_sdf - arch_reach

        n_ribs = 3
        tube_r = max(voxel_mm * 1.28, shell_mm * (0.46 + 0.18 * eff_spatial), 1.75)
        # Family 1 & 2: Exact 3D Euclidean tubes sqrt(f_hull^2 + arc_err^2) - tube_r wrapping outside silhouette
        arc_1 = r_perp * (np.sin(n_ribs * theta + 2.3 * u_span) / float(n_ribs))
        arc_2 = r_perp * (np.sin(n_ribs * theta - 2.3 * u_span + np.pi / n_ribs) / float(n_ribs))
        tube_1 = np.sqrt(f_hull * f_hull + arc_1 * arc_1) - tube_r
        tube_2 = np.sqrt(f_hull * f_hull + arc_2 * arc_2) - (tube_r * 0.88)
        spatial_cage = np.minimum(tube_1, tube_2)

        # Spatial encircling hoop rings tying counter-helical ribs into a closed geodesic vault
        for u_ring in (0.28, 0.56, 0.80):
            f_ring = (coords[main_ax] - (s_min + u_ring * span_len))
            hoop = np.sqrt(f_hull * f_hull + f_ring * f_ring) - (tube_r * 0.82)
            spatial_cage = _smooth_union(spatial_cage, hoop, k=max(1.8, tube_r * 0.7))

        # End anchor collar rings where helical arches lock firmly back into the base core
        root_collar = np.maximum(
            np.abs(envelope_sdf) - tube_r * 0.9,
            np.minimum(u_span - 0.14, 0.86 - u_span) * span_len,
        )
        spatial_cage = np.minimum(spatial_cage, root_collar)

    # Ergonomic (only gentle non-plate check for non-sculpts), CAD, flat-base & domain-margin safety guards
    safe_cut = np.full(X.shape, -1e6, dtype=np.float32)

    for st in spec_eff.strokes:
        if st.kind == "cutout" and not getattr(st, "applies_to", None):
            d_cut = _stroke_sdf_single(X, Y, Z, st)
            safe_cut = np.maximum(safe_cut, max(voxel_mm * 1.5, 2.5) - d_cut)
    for ko in spec_eff.zones:
        if ko.role == "keep_out":
            safe_cut = np.maximum(safe_cut, max(voxel_mm * 1.5, 2.5) - zone_sdf(X, Y, Z, ko, use_hole=False))
        elif ko.role in ("anchor", "load") and ko.shape == "cylinder" and 0.3 < ko.hole_radius < ko.radius - 0.5:
            d_hole = zone_sdf(X, Y, Z, ko.model_copy(update={"height": max_dim}), use_hole=True)
            safe_cut = np.maximum(safe_cut, max(voxel_mm * 1.5, 2.0) - d_hole)

    if getattr(spec_eff.bionic, "flat_base_cut", True):
        gz_list = get_ground_contact_zones(spec_eff)
        zg_cut = get_ground_plane_z(spec_eff, gz_list) if gz_list else None
        z_cut_floor = float(zg_cut) if zg_cut is not None else (float(z_floor) + min(0.12, float(voxel_mm) * 0.12))
        safe_cut = np.maximum(safe_cut, z_cut_floor - Z)

    bx_min, bx_max = float(X[0, 0, 0]), float(X[-1, 0, 0])
    by_min, by_max = float(Y[0, 0, 0]), float(Y[0, -1, 0])
    bz_min, bz_max = float(Z[0, 0, 0]), float(Z[0, 0, -1])
    box_dist = np.minimum(
        np.minimum(np.minimum(X - bx_min, bx_max - X), np.minimum(Y - by_min, by_max - Y)),
        np.minimum(Z - bz_min, bz_max - Z),
    )
    safe_cut = np.maximum(safe_cut, max(voxel_mm * 2.6, 2.8) - box_dist)

    spatial_cage = np.maximum(spatial_cage, safe_cut)
    combined = _smooth_union(base_core, spatial_cage, k=max(2.0, shell_mm * 0.85, voxel_mm * 1.5))
    seed_mask = (protect_sdf < max(shell_mm * 1.5, voxel_mm * 3.0)) | (base_core < 0.0)
    return _keep_connected_to_core(combined, seed_mask, voxel_mm)


def _is_pocket_cutout(st: OrganicStroke) -> bool:
    """Return True for wheel-well/pocket cutouts that should be shelled inward before hollowing."""
    if st.kind != "cutout":
        return False
    name_l = st.name.lower()
    return any(k in name_l for k in ("nadkole", "wheel", "fender", "wneka", "wnęka", "kieszen", "pocket"))


def _build_anchor_flange_sdf(
    spec_eff: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    shell_mm: float,
    max_dim: float,
) -> np.ndarray:
    """Build explicit capsule flange bars bridging paired anchor/ground_contact zones within domain & keep-outs."""
    flange_sdf = np.full(X.shape, 1e6, dtype=np.float32)
    anchors_flange = [z for z in spec_eff.zones if z.role in ("anchor", "ground_contact")]
    if len(anchors_flange) < 2:
        return flange_sdf

    keep_outs = [z for z in spec_eff.zones if z.role == "keep_out"]
    anc_pts = [np.array(a.center, dtype=np.float32) for a in anchors_flange]
    paired: set[Tuple[int, int]] = set()
    for i in range(len(anc_pts)):
        dists = sorted(
            (float(np.linalg.norm(anc_pts[i] - anc_pts[j])), j)
            for j in range(len(anc_pts))
            if j != i
        )
        for dist_ij, j in dists[:2]:
            if len(anc_pts) == 2 or dist_ij < max_dim * 0.95:
                paired.add((min(i, j), max(i, j)))

    seg_a_list: List[np.ndarray] = []
    seg_b_list: List[np.ndarray] = []
    seg_r_list: List[float] = []
    for i, j in sorted(paired):
        r_bar = max(
            voxel_mm * 1.45,
            shell_mm * 1.15,
            min(min(float(anchors_flange[i].radius), float(anchors_flange[j].radius)) * 0.55, shell_mm * 1.85),
        )
        mid_ij = 0.5 * (anc_pts[i] + anc_pts[j])
        if not _point_hits_keepout(mid_ij, keep_outs, pad_mm=r_bar + 1.5):
            seg_a_list.append(anc_pts[i])
            seg_b_list.append(anc_pts[j])
            seg_r_list.append(float(r_bar))

    if seg_a_list:
        seg_a = np.asarray(seg_a_list, dtype=np.float32)
        seg_b = np.asarray(seg_b_list, dtype=np.float32)
        seg_r = np.asarray(seg_r_list, dtype=np.float32)

        def _eval_flange(pts_xyz: np.ndarray) -> np.ndarray:
            return gpu_capsule_sdf_field(pts_xyz, seg_a, seg_b, seg_r)[0]

        axes = _grid_axes_if_regular(X, Y, Z)
        if axes is not None and X.size >= 32_768 and not is_wgpu_compute_ready():
            min_rb = float(np.min(seg_r))
            st_nb = 4 if min_rb >= 2.5 * voxel_mm else (3 if min_rb >= 1.8 * voxel_mm else 2)
            far_v = float(min(5e4, max(32.0, float(shell_mm) * 4.5, float(voxel_mm) * 8.0)))
            flange_sdf, _ = evaluate_narrow_band_sdf(
                _eval_flange, _eval_flange, axes[0], axes[1], axes[2], stride=st_nb, band_voxels=3, far_value=far_v
            )
            flange_sdf = flange_sdf.astype(np.float32, copy=False)
        else:
            pts_all = np.column_stack((X.ravel(), Y.ravel(), Z.ravel())).astype(np.float32)
            flange_sdf = _eval_flange(pts_all).reshape(X.shape).astype(np.float32, copy=False)

    if np.any(flange_sdf < 1e5):
        (bx0, bx1), (by0, by1), (bz0, bz1) = compute_fem_domain_bounds(spec_eff)
        cx_d, hx_d = 0.5 * (bx0 + bx1), 0.5 * (bx1 - bx0)
        cy_d, hy_d = 0.5 * (by0 + by1), 0.5 * (by1 - by0)
        cz_d, hz_d = 0.5 * (bz0 + bz1), 0.5 * (bz1 - bz0)
        domain_box_sdf = np.maximum(
            np.maximum(np.abs(X - cx_d) - hx_d, np.abs(Y - cy_d) - hy_d),
            np.abs(Z - cz_d) - hz_d,
        )
        flange_sdf = np.maximum(flange_sdf, domain_box_sdf)
        for ko in keep_outs:
            flange_sdf = np.maximum(flange_sdf, -zone_sdf(X, Y, Z, ko, use_hole=False))

    return flange_sdf


def _apply_keep_out_sdf(
    spec: BionicSpec,
    sdf: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    exact_booleans: bool,
    force_full_cut: bool = False,
) -> np.ndarray:
    """Enforce keep_out cavities strictly at the SDF level (full cut when voxel-only or forced, else inset pilot cut)."""
    pilot_pad = max(1.0, float(voxel_mm) * 1.25)
    for z in spec.zones:
        if z.role != "keep_out":
            continue
        if z.shape == "polygon" and exact_booleans and not force_full_cut:
            # Exact B-Rep polygon boolean in precision.apply_precision_cad_finish handles arbitrary polygons cleanly
            continue
        if force_full_cut or not exact_booleans:
            ko_sdf = zone_sdf(X, Y, Z, z, use_hole=False)
            sdf = np.maximum(sdf, -ko_sdf)
        elif z.radius > pilot_pad * 1.6 and z.height > pilot_pad * 2.5:
            hr_pilot = max(0.25, float(z.hole_radius) - pilot_pad) if z.hole_radius > 0.2 else 0.0
            ko_pilot = z.model_copy(
                update={
                    "radius": max(0.5, float(z.radius) - pilot_pad),
                    "hole_radius": hr_pilot,
                    "height": max(1.0, float(z.height) - 2.0 * pilot_pad),
                }
            )
            sdf = np.maximum(sdf, -zone_sdf(X, Y, Z, ko_pilot, use_hole=False))
    return sdf.astype(np.float32)


def _apply_support_and_load_pads_sdf(
    spec: BionicSpec,
    sdf: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    bbox_sdf: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Union anchor/ground_contact/load pads at the SDF level AFTER bbox and keep_out cuts."""
    pad_zones = [z for z in spec.zones if z.role in ("anchor", "ground_contact", "load")]
    if not pad_zones:
        return sdf
    pad_k = max(1.2, float(voxel_mm) * 0.9)
    for bz in pad_zones:
        pad_d = zone_sdf(X, Y, Z, bz, use_hole=False)
        if bbox_sdf is not None:
            pad_d = np.maximum(pad_d, bbox_sdf)
        sdf = _smooth_union(sdf, pad_d, k=pad_k)
    if bbox_sdf is not None:
        # Keep smooth-union fillets strictly inside bounding_box_mm when clipping is enabled
        sdf = np.maximum(sdf, bbox_sdf)
    return sdf.astype(np.float32)


def _apply_mechanical_or_organic_sdf(
    spec: BionicSpec,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    rho_fem: np.ndarray,
    envelope_sdf: np.ndarray,
    vm_highres: Optional[np.ndarray] = None,
    load_shares: Optional[Dict[str, float]] = None,
    meta_out: Optional[Dict[str, Any]] = None,
    principal_dir_field: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Apply biomimetic construction modes, stress/safety-factor thickening, visible patterns & collars."""
    spec_eff = apply_effective_load_direction(spec)
    load_dir = _extract_primary_load_dir(spec_eff)
    max_dim = max(spec.bounding_box_mm)
    pattern = spec.bionic.bio_pattern
    patterns_mix = list(getattr(spec.bionic, "bio_patterns_mix", []) or [])
    is_mix_or_auto = (pattern in ("auto_supreme", "hybrid_mix")) or (len(patterns_mix) >= 2)
    construction_mode = getattr(spec.bionic, "construction_mode", "solid_shell")
    active_modes = resolve_active_construction_modes(spec_eff)
    has_hyper = "hyper_spatial" in active_modes
    body_modes = _select_diverse_modes([m for m in active_modes if m != "hyper_spatial"] or ["hyper_spatial"], max_count=5)
    mix_has_openwork = (len(body_modes) >= 2) and any(m in _OPENWORK_OR_CELLULAR_MODES for m in body_modes)
    spatial_freedom = float(np.clip(getattr(spec.bionic, "spatial_freedom", 0.0), 0.0, 1.0))
    bionic_flair = float(np.clip(getattr(spec.bionic, "bionic_flair", 0.55), 0.0, 1.0))
    flair_gain = _compute_flair_gain(bionic_flair)
    scale_mm = spec.bionic.trabecular_scale_mm
    porosity = spec.bionic.trabecular_porosity

    target_sf = float(getattr(spec.optimizer, "target_safety_factor", 2.0))
    mat = get_effective_structural_material(spec)
    stress_limit = getattr(spec.optimizer, "stress_limit_mpa", None)
    sigma_design = (
        float(stress_limit) / max(target_sf, 0.5)
        if stress_limit is not None
        else mat.allowable_mpa / max(target_sf, 0.5)
    )
    sf_scale = float(np.clip((target_sf / 2.0) ** 0.25, 0.85, 1.38))

    if vm_highres is not None:
        stress_ratio = np.clip(vm_highres / max(sigma_design, 1e-3), 0.0, 2.5)
        struct_drive = np.clip(np.maximum(rho_fem, 0.45 * stress_ratio), 0.0, 1.25).astype(np.float32)
    else:
        struct_drive = rho_fem.astype(np.float32)

    shell_mm = max(voxel_mm * 1.45, spec.bionic.cortical_shell_mm * sf_scale, max_dim * 0.008)
    exact_booleans = getattr(spec.bionic, "exact_cad_booleans", True)
    seam_k = max(1.4, voxel_mm * 1.25)

    # Adaptive strut radius modulated by FEM density + Von Mises stress ratio & safety factor
    min_strut_r = max(voxel_mm * 1.2, 1.05)
    base_strut_r = max(min_strut_r, min(shell_mm * 0.88, max_dim * 0.025) * (1.12 - porosity * 0.45) * sf_scale)
    strut_r_field = (base_strut_r * (0.74 + 0.56 * struct_drive)).astype(np.float32)
    centers = [z.center for z in spec_eff.zones if z.role in ("anchor", "ground_contact", "load")] or [z.center for z in spec_eff.zones[:2]] or [(0.0, 0.0, 0.0)]

    is_sculpt = spec.bionic.archetype == "organic_sculpt"
    has_stroke_skel = has_explicit_stroke_skeleton(spec_eff)
    use_stroke_pipeline = is_sculpt or has_stroke_skel
    hollow_wall = max(0.0, float(getattr(spec.bionic, "hollow_wall_mm", 0.0)))
    is_hollow_shell = is_sculpt and (hollow_wall > 0.05)
    eff_scale_mm = max(float(scale_mm) * max(1.0, max_dim / 180.0), voxel_mm * 6.2)

    ergo_contact_shield = np.zeros(X.shape, dtype=bool)
    occupant_air_mask = np.zeros(X.shape, dtype=bool)
    all_plate_sdf = np.full(X.shape, 1e6, dtype=np.float32)
    protect_sdf = np.full(X.shape, 1e6, dtype=np.float32)
    for bz in spec_eff.zones:
        if bz.role in ("anchor", "ground_contact", "load"):
            protect_sdf = np.minimum(protect_sdf, zone_sdf(X, Y, Z, bz, use_hole=False))
    plate_strokes = [st for st in spec_eff.strokes if st.kind == "plate" and len(st.points) >= 2]
    cutout_cache: List[Tuple[OrganicStroke, bool, Optional[Tuple[slice, slice, slice]], Optional[np.ndarray]]] = []
    axes_reg = _grid_axes_if_regular(X, Y, Z)
    eff_wall = max(voxel_mm * 1.5, hollow_wall * sf_scale) if is_hollow_shell else 0.0
    cut_margin = max(24.0, eff_wall * 4.0, voxel_mm * 5.0)
    cut_smooth_k = min(max(1.1, float(voxel_mm) * 1.05), 2.4)
    for st_c in spec.strokes:
        if st_c.kind == "cutout" and not getattr(st_c, "applies_to", None):
            sl_c, d_sub_c = stroke_sdf_slice(X, Y, Z, st_c, margin_mm=cut_margin, axes=axes_reg)
            cutout_cache.append((st_c, _is_pocket_cutout(st_c), sl_c, d_sub_c))

    if use_stroke_pipeline:
        base_env = envelope_sdf.copy()
        outer_skin = base_env

        if is_hollow_shell:
            for _st_c, is_poc, sl_c, d_sub_c in cutout_cache:
                if is_poc and sl_c is not None and d_sub_c is not None:
                    outer_skin[sl_c] = np.maximum(outer_skin[sl_c], -d_sub_c)
            stress_thick = (
                eff_wall * 0.72 * np.clip(struct_drive - 0.55, 0.0, 1.35)
                if vm_highres is not None
                else 0.0
            )
            cut_collar_pad = np.zeros(X.shape, dtype=np.float32)
            through_cut_near_dist = np.full(X.shape, 1e6, dtype=np.float32)
            collar_r = max(voxel_mm * 2.8, eff_wall * 1.8)
            for _st_c, is_poc, sl_c, d_sub_c in cutout_cache:
                if sl_c is not None and d_sub_c is not None:
                    cut_collar_pad[sl_c] = np.maximum(
                        cut_collar_pad[sl_c],
                        np.clip(1.0 - np.abs(d_sub_c) / collar_r, 0.0, 1.0) * eff_wall * 0.40,
                    )
                    if not is_poc:
                        through_cut_near_dist[sl_c] = np.minimum(through_cut_near_dist[sl_c], np.abs(d_sub_c))
            rib_pat = _evaluate_surface_relief_field(
                pattern if (pattern != "solid" or is_mix_or_auto) else "voronoi_truss",
                X, Y, Z, eff_scale_mm, centers, voxel_mm, max_dim, load_dir=load_dir,
                patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
                principal_dir_field=principal_dir_field,
            )
            inner_rib_depth = (
                min(eff_wall * 1.35, voxel_mm * 3.0)
                * np.clip(struct_drive, 0.25, 1.15)
                * np.clip(rib_pat, 0.0, 1.0)
            )
            rib_fade = np.clip(
                (through_cut_near_dist - eff_wall * 1.1) / max(eff_wall * 2.0, voxel_mm * 3.0),
                0.0,
                1.0,
            )
            extra_inner = np.minimum(
                stress_thick + cut_collar_pad + inner_rib_depth * rib_fade,
                eff_wall * 1.15,
            )
            inner_wall = -(outer_skin + eff_wall + extra_inner)
            base_env = np.maximum(outer_skin, inner_wall).astype(np.float32)
            del through_cut_near_dist, cut_collar_pad, rib_fade, extra_inner
            if pattern != "solid" and any(m in ("exoskeleton_ribs", "ribbed_monocoque") for m in active_modes):
                exo_amp = max(voxel_mm * 0.85, min(eff_wall * 0.45, max(1.4, voxel_mm * 1.2)))
                exo_mask = (np.abs(outer_skin) < max(voxel_mm * 2.8, eff_wall * 1.2)).astype(np.float32)
                base_env = (base_env - np.clip(rib_pat - 0.35, 0.0, 1.0) * exo_amp * (0.4 + 0.6 * struct_drive) * exo_mask).astype(np.float32)
        elif (                                       # a plain solid body never reads the shield: skip minutes of work on large models
            body_modes == ["solid_shell"]
            and not is_mix_or_auto
            and (pattern == "solid" or porosity <= 0.05)
            and not any(getattr(st, "mode_hint", None) for st in spec_eff.strokes)      # any hint, even 'solid_shell', reads it
            and effective_spatial_freedom(spec_eff, active_modes) <= 0.12
        ):
            pass
        else:
            ergo_contact_shield, protect_sdf, all_plate_sdf, occupant_air_mask = _compute_ergo_clear_shield(
                spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, max_dim
            )

        surface_mask = (np.abs(base_env) < max(5.0, voxel_mm * 4.5, shell_mm * 2.8)).astype(np.float32)
        b_surf_smooth = _smooth_b_surface_mask(ergo_contact_shield)

        def _eval_sculpt_single_mode(m_name: str) -> np.ndarray:
            if m_name == "openwork_lattice":
                eff_lattice_pat = pattern if (pattern != "solid" or is_mix_or_auto) else "voronoi_truss"
                lat_scale = max(eff_scale_mm * 1.48, max_dim * 0.082, 12.5) if plate_strokes else max(eff_scale_mm * 1.15, 10.0)
                lat_strut_r = np.minimum(strut_r_field * 1.08, max(voxel_mm * 1.72, shell_mm * 0.84)) if plate_strokes else strut_r_field * 0.96
                lat_porosity = max(porosity, 0.50) if plate_strokes else max(porosity, 0.58)
                active_m = base_env <= max(voxel_mm * 0.9, 1.2)
                lattice = _select_openwork_lattice_sdf(
                    eff_lattice_pat,
                    X, Y, Z,
                    lat_scale,
                    voxel_mm, max_dim,
                    lat_strut_r,
                    active_mask=active_m, porosity=lat_porosity, rho_fem=struct_drive,
                    centers=centers, load_dir=load_dir,
                    patterns_mix=patterns_mix, vm_highres=vm_highres,
                    principal_dir_field=principal_dir_field,
                )
                smooth_clip_k = max(1.8, voxel_mm * 1.45, shell_mm * 0.65)
                lattice_body = _smooth_intersect(base_env, lattice, k=smooth_clip_k)
                frame_sdf = _build_sculpt_frame_sdf(
                    spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, struct_drive,
                    keep_solid_limbs=True, include_midrib=False, include_load_cap=False, plate_rim_ratio=0.82,
                    load_shares=load_shares,
                )
                out_m = np.maximum(base_env, _smooth_union(lattice_body, frame_sdf, k=seam_k))
                return _keep_connected_to_core(out_m, frame_sdf < 0.0, voxel_mm)
            if m_name == "skeletal_truss":
                return _build_sculpt_skeletal_truss_sdf(
                    spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, max_dim, eff_scale_mm,
                    struct_drive, sf_scale, pattern, patterns_mix, centers, load_dir, vm_highres,
                    all_plate_sdf, occupant_air_mask, is_hollow_shell, seam_k, load_shares=load_shares,
                    principal_dir_field=principal_dir_field,
                )
            if m_name == "double_skin":
                return _build_double_skin_sdf(
                    spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, max_dim, eff_scale_mm,
                    strut_r_field, struct_drive, porosity, pattern, patterns_mix, centers, load_dir,
                    vm_highres, protect_sdf, ergo_contact_shield, is_sculpt=True, seam_k=seam_k,
                    principal_dir_field=principal_dir_field,
                )
            if m_name == "graded_cellular":
                return _build_graded_cellular_sdf(
                    spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, max_dim, eff_scale_mm,
                    strut_r_field, struct_drive, porosity, pattern, patterns_mix, centers, load_dir,
                    vm_highres, protect_sdf, ergo_contact_shield, is_sculpt=True, seam_k=seam_k, load_shares=load_shares,
                    principal_dir_field=principal_dir_field,
                )
            if m_name == "geodesic_diagrid":
                return _build_geodesic_diagrid_sdf(
                    spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, max_dim, eff_scale_mm,
                    struct_drive, sf_scale, pattern, patterns_mix, centers, load_dir,
                    vm_highres, protect_sdf, ergo_contact_shield, is_sculpt=True, seam_k=seam_k, load_shares=load_shares,
                    principal_dir_field=principal_dir_field,
                )
            if m_name == "ribbed_monocoque":
                if is_hollow_shell:
                    return base_env
                return _build_ribbed_monocoque_sdf(
                    spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, max_dim, eff_scale_mm,
                    struct_drive, sf_scale, pattern, patterns_mix, centers, load_dir,
                    vm_highres, ergo_contact_shield, is_sculpt=True,
                    principal_dir_field=principal_dir_field,
                )
            if m_name == "tension_membrane":
                return _build_tension_membrane_sdf(
                    spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, max_dim, eff_scale_mm,
                    struct_drive, sf_scale, pattern, patterns_mix, centers, load_dir,
                    vm_highres, protect_sdf, ergo_contact_shield, is_sculpt=True, seam_k=seam_k, load_shares=load_shares,
                    principal_dir_field=principal_dir_field,
                )
            if m_name == "hyper_spatial":
                eff_lattice_pat = pattern if (pattern != "solid" or is_mix_or_auto) else "gyroid"
                lat_scale = max(eff_scale_mm * 1.48, max_dim * 0.082, 12.5) if plate_strokes else max(eff_scale_mm * 1.25, 11.0)
                active_m = base_env <= max(voxel_mm * 0.9, 1.2)
                lattice = _select_openwork_lattice_sdf(
                    eff_lattice_pat,
                    X, Y, Z,
                    lat_scale,
                    voxel_mm, max_dim,
                    np.minimum(strut_r_field * 1.06, max(voxel_mm * 1.65, shell_mm * 0.80)) if plate_strokes else strut_r_field,
                    active_mask=active_m, porosity=max(porosity, 0.50) if plate_strokes else max(porosity, 0.58), rho_fem=struct_drive,
                    centers=centers, load_dir=load_dir,
                    patterns_mix=patterns_mix, vm_highres=vm_highres,
                    principal_dir_field=principal_dir_field,
                )
                lattice_body = _smooth_intersect(base_env, lattice, k=max(1.8, voxel_mm * 1.45, shell_mm * 0.65))
                frame_sdf = _build_sculpt_frame_sdf(
                    spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, struct_drive,
                    keep_solid_limbs=True, include_midrib=False, include_load_cap=False, plate_rim_ratio=0.80,
                    load_shares=load_shares,
                )
                out_m = np.maximum(base_env, _smooth_union(lattice_body, frame_sdf, k=seam_k))
                if (not is_hollow_shell) and np.any(ergo_contact_shield):
                    ergo_pad = np.maximum(base_env, _mask_to_sdf(ergo_contact_shield, voxel_mm))
                    out_m = _smooth_union(out_m, np.maximum(ergo_pad, -(base_env + max(voxel_mm * 1.35, shell_mm * 0.65))), k=seam_k)
                return out_m
            if (not is_hollow_shell) and m_name == "exoskeleton_ribs":
                pat_field = _evaluate_surface_relief_field(
                    pattern if (pattern != "solid" or is_mix_or_auto) else "plant_venation",
                    X, Y, Z, eff_scale_mm, centers, voxel_mm, max_dim, load_dir=load_dir,
                    patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
                    principal_dir_field=principal_dir_field,
                )
                rib_amp = max(voxel_mm * 1.55, min(shell_mm * 1.05, max_dim * 0.016)) * max(porosity, 0.36) * flair_gain
                rib_mask = surface_mask * b_surf_smooth
                return base_env - np.clip(pat_field - 0.15, -0.15, 1.0) * rib_amp * (0.60 + 0.50 * struct_drive) * rib_mask
            def _eval_sculpt_solid_shell() -> np.ndarray:
                if (not is_hollow_shell) and (pattern != "solid" or is_mix_or_auto) and porosity > 0.05:
                    if (
                        bool(plate_strokes)
                        or pattern in (
                            "plant_venation",
                            "arboreal_canopy",
                            "bamboo_nodes",
                            "nautilus_spiral",
                            "honeycomb_diatom",
                            "euplectella_glass",
                            "bouligand_helicoid",
                            "auto_supreme",
                            "hybrid_mix",
                        )
                        or is_mix_or_auto
                    ):
                        # Keep continuous silky A-surface ergonomic shell while sculpting expressive B-surface bionic ribs
                        pat_field = _evaluate_surface_relief_field(
                            pattern, X, Y, Z, eff_scale_mm, centers, voxel_mm, max_dim, load_dir=load_dir,
                            patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
                            principal_dir_field=principal_dir_field,
                        )
                        rib_amp = max(voxel_mm * 1.55, min(shell_mm * 0.82, max_dim * 0.015)) * max(porosity, 0.32) * flair_gain
                        rib_mask = surface_mask * b_surf_smooth
                        return base_env - np.clip(pat_field - 0.26, -0.25, 0.85) * rib_amp * (0.50 + 0.55 * struct_drive) * rib_mask
                    cortex = np.maximum(base_env, -(base_env + shell_mm))
                    frame_keep = _build_sculpt_frame_sdf(
                        spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, struct_drive, keep_solid_limbs=False, include_midrib=True,
                        load_shares=load_shares,
                    )
                    window_cut = np.minimum(
                        np.minimum(protect_sdf - max(voxel_mm * 3.0, shell_mm * 1.4), frame_keep - max(voxel_mm * 0.6, shell_mm * 0.3)),
                        (0.38 - struct_drive) * 14.0,
                    )
                    plate_shield = ergo_contact_shield | (all_plate_sdf < max(shell_mm * 0.85, voxel_mm * 2.0))
                    window_cut = np.where(plate_shield, -10.0, window_cut)
                    windowed_cortex = np.maximum(cortex, window_cut)

                    active_m = base_env < max(shell_mm * 2.2, voxel_mm * 3.0)
                    infill_raw = _select_openwork_lattice_sdf(
                        pattern, X, Y, Z, eff_scale_mm, voxel_mm, max_dim, strut_r_field,
                        active_mask=active_m, porosity=porosity, rho_fem=struct_drive,
                        centers=centers, load_dir=load_dir,
                        patterns_mix=patterns_mix, vm_highres=vm_highres,
                        principal_dir_field=principal_dir_field,
                    )
                    out_m = _smooth_union(windowed_cortex, np.maximum(base_env, infill_raw), k=seam_k)

                    pat_field = _evaluate_surface_relief_field(
                        pattern, X, Y, Z, eff_scale_mm, centers, voxel_mm, max_dim, load_dir=load_dir,
                        patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
                        principal_dir_field=principal_dir_field,
                    )
                    rib_mask = surface_mask * b_surf_smooth
                    rib_out = (
                        voxel_mm
                        * (0.45 + 0.95 * porosity)
                        * np.clip(struct_drive - 0.38, 0.0, 0.95)
                        * np.clip(pat_field, 0.0, 1.0)
                        * rib_mask
                    )
                    return np.maximum(base_env - 0.35, out_m - rib_out.astype(np.float32))
                return base_env

            raw_solid = _eval_sculpt_solid_shell()
            if mix_has_openwork and not is_hollow_shell:
                cortex_cap = -(base_env + max(voxel_mm * 0.72, shell_mm * 0.68))
                keep_deep = (protect_sdf < max(shell_mm * 1.4, voxel_mm * 2.2)) | (ergo_contact_shield & (struct_drive > 0.52))
                low_stress_open = np.where((~keep_deep) & (struct_drive < 0.42), (0.42 - struct_drive) * 4.5, -1e6).astype(np.float32)
                raw_solid = np.where(keep_deep, raw_solid, np.maximum(raw_solid, np.maximum(cortex_cap, low_stress_open))).astype(np.float32)
            return raw_solid

        strict_cad_strokes = (
            has_stroke_skel
            and (not is_sculpt)
            and (bionic_flair <= 0.05)
            and construction_mode in ("auto_supreme", "solid_shell", "exoskeleton_ribs", "ribbed_monocoque")
            and len(getattr(spec_eff.bionic, "construction_modes_mix", []) or []) < 2
        )
        if strict_cad_strokes:
            sdf = base_env.copy()
        else:
            if len(body_modes) == 1:
                sdf = _eval_sculpt_single_mode(body_modes[0])
                cached_m = {body_modes[0]: sdf}
            else:
                w_modes = _compute_mode_mix_weights(
                    X, Y, Z, body_modes, struct_drive, base_env, ergo_contact_shield, is_sculpt=True,
                )
                sdf = np.zeros_like(base_env, dtype=np.float32)
                cached_m = {}
                for idx_m, m_name in enumerate(body_modes):
                    m_sdf = _eval_sculpt_single_mode(m_name)
                    cached_m[m_name] = m_sdf
                    sdf += w_modes[idx_m] * m_sdf

            sdf, hinted_modes = _apply_stroke_mode_hints(
                X, Y, Z, spec_eff, sdf, _eval_sculpt_single_mode, body_modes, voxel_mm, cached_mode_sdfs=cached_m
            )
            del cached_m
            if meta_out is not None and hinted_modes:
                meta_out["stroke_mode_hints_used"] = hinted_modes

            if len(body_modes) >= 2 or hinted_modes:
                frame_core = _build_sculpt_frame_sdf(
                    spec_eff, X, Y, Z, base_env, voxel_mm, shell_mm, struct_drive,
                    keep_solid_limbs=True, include_midrib=False, include_load_cap=False,
                    plate_rim_ratio=(0.68 if mix_has_openwork else 0.78),
                    load_shares=load_shares,
                )
                env_cap = base_env if mix_has_openwork else (base_env - voxel_mm * 0.65)
                sdf = np.maximum(env_cap, _smooth_union(sdf, frame_core, k=seam_k))
                has_shell_surface_mode = any(m in ("solid_shell", "ribbed_monocoque", "tension_membrane") for m in body_modes)
                if (not is_hollow_shell) and np.any(ergo_contact_shield) and ((not mix_has_openwork) or has_shell_surface_mode):
                    ergo_pad_mask = (ergo_contact_shield & ((struct_drive > 0.42) | (sdf < voxel_mm * 0.75))) if mix_has_openwork else ergo_contact_shield
                    if np.any(ergo_pad_mask):
                        ergo_pad = np.maximum(base_env, _mask_to_sdf(ergo_pad_mask, voxel_mm))
                        sdf = _smooth_union(sdf, np.maximum(ergo_pad, -(base_env + max(voxel_mm * 1.35, shell_mm * 0.65))), k=seam_k)
                        if mix_has_openwork:
                            sdf = np.maximum(base_env, sdf)
                sdf = _keep_connected_to_core(sdf, (frame_core < 0.0) | ergo_contact_shield, voxel_mm)

            if (not is_hollow_shell) and (np.any(ergo_contact_shield) or np.any(occupant_air_mask)):
                if has_stroke_skel:
                    if np.any(ergo_contact_shield):
                        sdf = np.where(ergo_contact_shield, np.maximum(base_env, sdf), sdf).astype(np.float32)
                else:
                    sdf = np.where(ergo_contact_shield | occupant_air_mask, np.maximum(base_env, sdf), sdf).astype(np.float32)

        # Unconditionally re-apply cached cutout strokes & keep_out voids so lumbar/window openings cleanly pierce ALL modes
        for _st_c, is_poc, sl_c, d_sub_c in cutout_cache:
            if sl_c is not None and d_sub_c is not None:
                if is_hollow_shell and is_poc:
                    sdf[sl_c] = np.maximum(sdf[sl_c], -(d_sub_c + 0.15))
                else:
                    sdf[sl_c] = _smooth_subtract(d_sub_c, sdf[sl_c], k=cut_smooth_k)
        for ko in spec.zones:
            if ko.role == "keep_out":
                sdf = np.maximum(sdf, -zone_sdf(X, Y, Z, ko, use_hole=False))
    else:
        def _eval_mech_single_mode(m_name: str) -> np.ndarray:
            # Treating voronoi_truss explicitly as open-through even if user left default solid_shell
            effective_mode = m_name
            if m_name == "solid_shell" and pattern == "voronoi_truss" and len(body_modes) == 1:
                effective_mode = "openwork_lattice"

            if effective_mode == "openwork_lattice":
                active_m = envelope_sdf < max(shell_mm * 2.2, 4.0)
                lattice = _select_openwork_lattice_sdf(
                    pattern, X, Y, Z, scale_mm, voxel_mm, max_dim, strut_r_field,
                    active_mask=active_m, porosity=porosity, rho_fem=struct_drive,
                    centers=centers, load_dir=load_dir,
                    patterns_mix=patterns_mix, vm_highres=vm_highres,
                    principal_dir_field=principal_dir_field,
                )
                for bz in spec_eff.zones:
                    if bz.role in ("anchor", "ground_contact", "load"):
                        bd = zone_sdf(X, Y, Z, bz, use_hole=False)
                        lattice = lattice + np.maximum(0.0, 0.8 - bd) * 1.5
                smooth_clip_k = max(2.2, voxel_mm * 2.0, shell_mm * 0.85)
                lattice_body = _smooth_intersect(envelope_sdf, lattice, k=smooth_clip_k)
                rim_chords = build_skeletal_truss_sdf(
                    spec_eff, X, Y, Z, voxel_mm, rho_fem=None, strut_scale=0.72 * sf_scale, chords_only=True
                )
                rim_bounded = np.maximum(rim_chords, envelope_sdf - shell_mm * 1.2)
                anchor_flange_sdf = _build_anchor_flange_sdf(spec_eff, X, Y, Z, voxel_mm, shell_mm, max_dim)
                rim_bounded = np.minimum(rim_bounded, anchor_flange_sdf)
                out_m = _smooth_union(lattice_body, rim_bounded, k=max(2.2, shell_mm * 1.05))
                return _keep_connected_to_core(
                    out_m,
                    (rim_bounded < 0.0) | (protect_sdf < max(shell_mm * 1.5, voxel_mm * 2.5)),
                    voxel_mm,
                )

            if effective_mode == "skeletal_truss":
                return build_skeletal_truss_sdf(
                    spec_eff, X, Y, Z, voxel_mm, rho_fem=struct_drive, strut_scale=0.98 * sf_scale, chords_only=False
                )

            if effective_mode == "exoskeleton_ribs":
                skin = np.maximum(envelope_sdf, -(envelope_sdf + shell_mm * 1.15))
                pocket_cut = np.maximum(-envelope_sdf - shell_mm * 1.4, (0.34 - struct_drive) * 12.0)
                pierced_skin = np.maximum(skin, pocket_cut * 0.65)
                rim_chords = build_skeletal_truss_sdf(
                    spec_eff, X, Y, Z, voxel_mm, rho_fem=struct_drive, strut_scale=0.82 * sf_scale, chords_only=True
                )
                exo = _smooth_union(pierced_skin, np.maximum(rim_chords, envelope_sdf - shell_mm), k=max(2.2, shell_mm))
                pat = _evaluate_surface_relief_field(
                    pattern if (pattern != "solid" or is_mix_or_auto) else "plant_venation",
                    X, Y, Z, scale_mm, centers, voxel_mm, max_dim, load_dir=load_dir,
                    patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
                    principal_dir_field=principal_dir_field,
                )
                surface_band = (np.abs(envelope_sdf) < max(shell_mm * 2.5, voxel_mm * 4.5)).astype(np.float32)
                rib_amp = max(voxel_mm * 2.2, min(shell_mm * 0.95, max_dim * 0.02)) * flair_gain
                return exo - np.maximum(pat, 0.0) * rib_amp * (0.48 + 0.52 * struct_drive) * surface_band

            if effective_mode == "double_skin":
                return _build_double_skin_sdf(
                    spec_eff, X, Y, Z, envelope_sdf, voxel_mm, shell_mm, max_dim, scale_mm,
                    strut_r_field, struct_drive, porosity, pattern, patterns_mix, centers, load_dir,
                    vm_highres, protect_sdf, ergo_contact_shield, is_sculpt=False, seam_k=seam_k,
                    principal_dir_field=principal_dir_field,
                )

            if effective_mode == "graded_cellular":
                return _build_graded_cellular_sdf(
                    spec_eff, X, Y, Z, envelope_sdf, voxel_mm, shell_mm, max_dim, eff_scale_mm,
                    strut_r_field, struct_drive, porosity, pattern, patterns_mix, centers, load_dir,
                    vm_highres, protect_sdf, ergo_contact_shield, is_sculpt=False, seam_k=seam_k,
                    principal_dir_field=principal_dir_field,
                )

            if effective_mode == "geodesic_diagrid":
                return _build_geodesic_diagrid_sdf(
                    spec_eff, X, Y, Z, envelope_sdf, voxel_mm, shell_mm, max_dim, eff_scale_mm,
                    struct_drive, sf_scale, pattern, patterns_mix, centers, load_dir,
                    vm_highres, protect_sdf, ergo_contact_shield, is_sculpt=False, seam_k=seam_k,
                    principal_dir_field=principal_dir_field,
                )

            if effective_mode == "ribbed_monocoque":
                return _build_ribbed_monocoque_sdf(
                    spec_eff, X, Y, Z, envelope_sdf, voxel_mm, shell_mm, max_dim, eff_scale_mm,
                    struct_drive, sf_scale, pattern, patterns_mix, centers, load_dir,
                    vm_highres, ergo_contact_shield, is_sculpt=False,
                    principal_dir_field=principal_dir_field,
                )

            if effective_mode == "tension_membrane":
                return _build_tension_membrane_sdf(
                    spec_eff, X, Y, Z, envelope_sdf, voxel_mm, shell_mm, max_dim, eff_scale_mm,
                    struct_drive, sf_scale, pattern, patterns_mix, centers, load_dir,
                    vm_highres, protect_sdf, ergo_contact_shield, is_sculpt=False, seam_k=seam_k,
                    principal_dir_field=principal_dir_field,
                )

            if effective_mode == "hyper_spatial":
                return envelope_sdf.copy()

            # Classic solid_shell
            def _eval_mech_solid_shell() -> np.ndarray:
                if (pattern == "solid" and not is_mix_or_auto) or porosity < 0.05:
                    return envelope_sdf.copy()
                if pattern in ("gyroid", "schwarz_p", "trabecular_bone", "auto_supreme", "hybrid_mix") or is_mix_or_auto:
                    cortex = np.maximum(envelope_sdf, -(envelope_sdf + shell_mm))
                    boss_dist = np.full(X.shape, 1e6, dtype=np.float32)
                    for bz in spec_eff.zones:
                        if bz.role in ("anchor", "ground_contact", "load"):
                            boss_dist = np.minimum(boss_dist, zone_sdf(X, Y, Z, bz, use_hole=False))
                    rim_chords = build_skeletal_truss_sdf(
                        spec_eff, X, Y, Z, voxel_mm, rho_fem=None, strut_scale=0.64 * sf_scale, chords_only=True
                    )
                    drive_ref = max(float(np.percentile(struct_drive[envelope_sdf < 0], 92)) if np.any(envelope_sdf < 0) else 0.72, 0.45)
                    drive_norm = struct_drive / drive_ref
                    window_cut = np.minimum(
                        np.minimum(boss_dist - max(4.5, shell_mm * 1.4), rim_chords),
                        (0.84 - drive_norm) * 14.0,
                    )
                    windowed_cortex = np.maximum(cortex, window_cut)
                    active_m = envelope_sdf < 2.5
                    infill_raw = _select_openwork_lattice_sdf(
                        pattern, X, Y, Z, eff_scale_mm, voxel_mm, max_dim, strut_r_field,
                        active_mask=active_m, porosity=porosity, rho_fem=struct_drive,
                        centers=centers, load_dir=load_dir,
                        patterns_mix=patterns_mix, vm_highres=vm_highres,
                        principal_dir_field=principal_dir_field,
                    )
                    out_m = _smooth_union(windowed_cortex, np.maximum(envelope_sdf, infill_raw), k=seam_k)
                    out_m = _keep_connected_to_core(
                        out_m,
                        (windowed_cortex < 0.0) | (protect_sdf < max(shell_mm * 1.5, voxel_mm * 2.5)),
                        voxel_mm,
                    )
                    if is_mix_or_auto:
                        surface_band = (np.abs(envelope_sdf) < max(shell_mm * 2.2, voxel_mm * 4.0)).astype(np.float32)
                        pat_sup = _evaluate_surface_relief_field(
                            pattern, X, Y, Z, scale_mm, centers, voxel_mm, max_dim, load_dir=load_dir,
                            patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
                            principal_dir_field=principal_dir_field,
                        )
                        rib_sup = max(voxel_mm * 1.8, min(shell_mm * 0.75, max_dim * 0.016)) * (0.45 + 0.55 * struct_drive) * flair_gain
                        out_m = out_m - np.clip(pat_sup - 0.35, 0.0, 1.0) * rib_sup * surface_band
                    return out_m

                surface_band = (np.abs(envelope_sdf) < max(shell_mm * 2.6, voxel_mm * 4.8)).astype(np.float32)
                pat = _evaluate_surface_relief_field(
                    pattern, X, Y, Z, scale_mm, centers, voxel_mm, max_dim, load_dir=load_dir,
                    patterns_mix=patterns_mix, rho_fem=struct_drive, vm_highres=vm_highres,
                    principal_dir_field=principal_dir_field,
                )
                rib_floor = max(voxel_mm * 2.9, 2.8)
                rib_amp = max(rib_floor, min(shell_mm * 1.18, max_dim * 0.026)) * (0.50 + 0.50 * struct_drive) * max(0.45, porosity + 0.22) * flair_gain
                return envelope_sdf - (np.clip(pat, 0.0, 1.0) - 0.32) * rib_amp * surface_band

            raw_solid = _eval_mech_solid_shell()
            if mix_has_openwork:
                cortex_cap = -(envelope_sdf + max(voxel_mm * 1.65, shell_mm * 1.05))
                keep_deep = protect_sdf < max(shell_mm * 1.5, voxel_mm * 2.5)
                raw_solid = np.where(keep_deep, raw_solid, np.maximum(raw_solid, cortex_cap)).astype(np.float32)
            return raw_solid

        if len(body_modes) == 1:
            sdf = _eval_mech_single_mode(body_modes[0])
            cached_m = {body_modes[0]: sdf}
        else:
            w_modes = _compute_mode_mix_weights(
                X, Y, Z, body_modes, struct_drive, envelope_sdf, ergo_contact_shield, is_sculpt=False,
            )
            sdf = np.zeros_like(envelope_sdf, dtype=np.float32)
            cached_m = {}
            for idx_m, m_name in enumerate(body_modes):
                m_sdf = _eval_mech_single_mode(m_name)
                cached_m[m_name] = m_sdf
                sdf += w_modes[idx_m] * m_sdf

        sdf, hinted_modes = _apply_stroke_mode_hints(
            X, Y, Z, spec_eff, sdf, _eval_mech_single_mode, body_modes, voxel_mm, cached_mode_sdfs=cached_m
        )
        del cached_m
        if meta_out is not None and hinted_modes:
            meta_out["stroke_mode_hints_used"] = hinted_modes

        if len(body_modes) >= 2 or hinted_modes:
            rim_chords = build_skeletal_truss_sdf(
                spec_eff, X, Y, Z, voxel_mm, rho_fem=None, strut_scale=0.68 * sf_scale, chords_only=True
            )
            rim_bounded = np.minimum(
                np.maximum(rim_chords, envelope_sdf - shell_mm * 1.1),
                _build_anchor_flange_sdf(spec_eff, X, Y, Z, voxel_mm, shell_mm, max_dim),
            )
            boss_keep = protect_sdf - max(shell_mm * 1.0, voxel_mm * 2.0)
            core_tie = np.minimum(rim_bounded, boss_keep)
            sdf = _smooth_union(sdf, core_tie, k=max(2.0, seam_k))
            sdf = _keep_connected_to_core(
                sdf,
                (rim_bounded < 0.0) | (protect_sdf < max(shell_mm * 1.5, voxel_mm * 2.5)),
                voxel_mm,
            )

    boss_k = max(2.2, min(shell_mm * 1.15, max(3.0, voxel_mm * 2.5)))
    plate_sts_boss = [st for st in spec_eff.strokes if st.kind == "plate" and len(st.points) >= 1]
    for z in spec.zones:
        if z.role in ("anchor", "load"):
            # On organic_sculpt parts, only cylinder zones with a true internal bolt hole are physical bosses
            if is_sculpt and not (z.shape == "cylinder" and 0.2 < z.hole_radius < z.radius - 0.5):
                continue
            if z.role == "anchor" and getattr(z, "add_solid_boss", None) is False:
                continue
            if z.role == "load":
                add_boss_flag = getattr(z, "add_solid_boss", None)
                if add_boss_flag is False:
                    continue
                if add_boss_flag is None and plate_sts_boss and float(getattr(z, "hole_radius", 0.0)) <= 0.0:
                    cx_a = np.array([float(z.center[0])], dtype=np.float32)
                    cy_a = np.array([float(z.center[1])], dtype=np.float32)
                    cz_a = np.array([float(z.center[2])], dtype=np.float32)
                    z_reach = max(float(z.radius), float(z.height) * 0.5, 1.0)
                    if any(float(_stroke_sdf_single(cx_a, cy_a, cz_a, pst)[0]) <= z_reach + 1.5 for pst in plate_sts_boss):
                        continue
            boss_sdf = zone_sdf(X, Y, Z, z, use_hole=False)
            sdf = _smooth_union(sdf, boss_sdf, k=boss_k)

    eff_spatial_arg = effective_spatial_freedom(spec_eff, active_modes)
    if eff_spatial_arg > 0.12:
        sdf = _apply_hyper_spatial_expansion(
            sdf=sdf,
            envelope_sdf=envelope_sdf,
            spec_eff=spec_eff,
            X=X,
            Y=Y,
            Z=Z,
            voxel_mm=voxel_mm,
            shell_mm=shell_mm,
            max_dim=max_dim,
            struct_drive=struct_drive,
            construction_mode=construction_mode,
            spatial_freedom=eff_spatial_arg,
            pattern=pattern,
            patterns_mix=patterns_mix,
            centers=centers,
            load_dir=load_dir,
            vm_highres=vm_highres,
            ergo_contact_shield=ergo_contact_shield,
            occupant_air_mask=occupant_air_mask,
            protect_sdf=protect_sdf,
            is_sculpt=is_sculpt,
            principal_dir_field=principal_dir_field,
        )

    ground_zones = get_ground_contact_zones(spec_eff)
    if ground_zones:
        gp_sdf, z_g = build_ground_contact_pads_sdf(
            X, Y, Z, spec_eff, voxel_mm, load_shares=load_shares
        )
        if z_g is not None:
            sdf = _smooth_union(sdf, gp_sdf, k=max(1.4, min(seam_k, voxel_mm * 1.25)))
            sdf = np.maximum(sdf, float(z_g) - Z)

    # Re-apply cutout strokes after bosses, hyper_spatial expansion & ground pads for ALL archetypes
    if cutout_cache:
        for _st_c, is_poc, sl_c, d_sub_c in cutout_cache:
            if sl_c is not None and d_sub_c is not None:
                if is_hollow_shell and is_poc:
                    sdf[sl_c] = np.maximum(sdf[sl_c], -(d_sub_c + 0.15))
                else:
                    sdf[sl_c] = _smooth_subtract(d_sub_c, sdf[sl_c], k=cut_smooth_k)

    # Clear keep_out cavities (full cut if voxel-only; inset pilot cut before B-Rep CAD so struts don't stub into holes)
    for z in spec.zones:
        if not exact_booleans and z.role in ("anchor", "ground_contact", "load") and z.shape == "cylinder" and 0.2 < z.hole_radius < z.radius - 0.5:
            hole_sdf = zone_sdf(X, Y, Z, z.model_copy(update={"height": z.height + 16.0}), use_hole=True)
            sdf = np.maximum(sdf, -hole_sdf)
    sdf = _apply_keep_out_sdf(spec, sdf, X, Y, Z, voxel_mm, exact_booleans=exact_booleans, force_full_cut=False)

    return sdf.astype(np.float32)


def _select_spaced_points(
    verts: np.ndarray,
    candidate_indices: np.ndarray,
    min_dist_mm: float = 15.0,
    max_pts: int = 3,
) -> List[List[float]]:
    """Pick up to `max_pts` 3D coordinates from ordered `candidate_indices` separated by at least `min_dist_mm`."""
    selected: List[List[float]] = []
    min_d2 = float(min_dist_mm) ** 2
    for idx in candidate_indices:
        p = verts[int(idx)]
        if all((float(p[0] - q[0]) ** 2 + float(p[1] - q[1]) ** 2 + float(p[2] - q[2]) ** 2) >= min_d2 for q in selected):
            selected.append([round(float(p[0]), 2), round(float(p[1]), 2), round(float(p[2]), 2)])
            if len(selected) >= max_pts:
                break
    return selected


def finalize_ground_contact_mesh_report(
    mesh: trimesh.Trimesh,
    spec: BionicSpec,
    fem_metrics: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Measure actual flat ground-contact footprint area [mm^2], coplanarity gap [mm],
    and ground bearing pressure [MPa] on the final post-CAD mesh.
    """
    if len(mesh.vertices) == 0 or len(mesh.faces) == 0:
        return {}

    verts = np.asarray(mesh.vertices, dtype=np.float64)
    z_min = float(verts[:, 2].min())
    z_max = float(verts[:, 2].max())
    fc = np.asarray(mesh.triangles_center, dtype=np.float64)
    fn = np.asarray(mesh.face_normals, dtype=np.float64)
    fa = np.asarray(mesh.area_faces, dtype=np.float64)

    floor_mask = (fc[:, 2] <= z_min + 0.65) & (fn[:, 2] <= -0.92)
    ground_zones = get_ground_contact_zones(spec)
    existing_contacts = list(fem_metrics.get("ground_contacts") or [])

    has_flat_cut = bool(getattr(spec.bionic, "flat_base_cut", False))
    if not ground_zones or not existing_contacts:
        if not has_flat_cut:
            return {}
        flat_area = float(np.sum(fa[floor_mask])) if np.any(floor_mask) else 0.0
        if flat_area <= 0.0:
            return {}
        return {
            "ground_plane_z_mm": round(z_min, 2),
            "ground_contact_area_mm2": round(flat_area, 2),
            "ground_contact_area_cm2": round(flat_area / 100.0, 2),
        }

    gz_xy = np.array([[float(gz.center[0]), float(gz.center[1])] for gz in ground_zones], dtype=np.float64)
    gz_r = np.array([max(float(gz.radius) * 2.8, 22.0) for gz in ground_zones], dtype=np.float64)
    area_per_gz = np.zeros(len(ground_zones), dtype=np.float64)

    if np.any(floor_mask):
        f_centers = fc[floor_mask]
        f_areas = fa[floor_mask]
        d_xy = np.hypot(f_centers[:, 0:1] - gz_xy[:, 0][None, :], f_centers[:, 1:2] - gz_xy[:, 1][None, :])
        best_k = np.argmin(d_xy, axis=1)
        best_d = d_xy[np.arange(len(f_centers)), best_k]
        valid = best_d <= gz_r[best_k]
        if np.any(valid):
            np.add.at(area_per_gz, best_k[valid], f_areas[valid])

    bot_band = verts[:, 2] <= (z_min + max(12.0, 0.14 * max(z_max - z_min, 1.0)))
    verts_bot = verts[bot_band]

    updated_contacts: List[Dict[str, Any]] = []
    for k, (gz, c_dict) in enumerate(zip(ground_zones, existing_contacts)):
        c_new = dict(c_dict)
        a_actual = float(area_per_gz[k])
        fn_val = abs(float(c_new.get("normal_force_n", 0.0)))
        if len(verts_bot) > 0:
            v_dxy = np.hypot(verts_bot[:, 0] - gz_xy[k, 0], verts_bot[:, 1] - gz_xy[k, 1])
            near_leg = verts_bot[v_dxy <= gz_r[k]]
            gap_mm = max(0.0, float(near_leg[:, 2].min()) - z_min) if len(near_leg) > 0 else 0.0
        else:
            gap_mm = 0.0

        scale = max(1.0, float(getattr(spec.loads, "model_scale", 1.0)))
        a_real = a_actual * (scale ** 2)
        press_mpa = fn_val / max(a_real, 0.25) if a_actual > 0.05 else float(c_new.get("bearing_pressure_mpa", 0.0))
        tau_mpa = float(c_new.get("shear_force_n", 0.0)) / max(a_real, 0.25) if a_actual > 0.05 else 0.0
        contact_vm_mpa = float(np.hypot(press_mpa, np.sqrt(3.0) * tau_mpa))
        c_new["center"] = [round(float(gz.center[0]), 2), round(float(gz.center[1]), 2), round(z_min, 2)]
        c_new["contact_area_mm2"] = round(a_actual, 2)
        c_new["bearing_pressure_mpa"] = round(press_mpa, 4)
        c_new["bearing_pressure_kpa"] = round(press_mpa * 1000.0, 1)
        c_new["contact_stress_mpa"] = round(contact_vm_mpa, 4)
        c_new["coplanar_gap_mm"] = round(gap_mm, 2)
        updated_contacts.append(c_new)

    tot_area = sum(c["contact_area_mm2"] for c in updated_contacts)
    max_p = max((c["bearing_pressure_mpa"] for c in updated_contacts), default=0.0)
    mean_p = sum(c["bearing_pressure_mpa"] for c in updated_contacts) / max(len(updated_contacts), 1)
    max_gap = max((c["coplanar_gap_mm"] for c in updated_contacts), default=0.0)

    return {
        "ground_plane_z_mm": round(z_min, 2),
        "ground_contact_count": len(updated_contacts),
        "ground_contacts": updated_contacts,
        "ground_contact_area_mm2": round(tot_area, 2),
        "ground_contact_area_cm2": round(tot_area / 100.0, 2),
        "ground_max_pressure_mpa": round(max_p, 4),
        "ground_mean_pressure_mpa": round(mean_p, 4),
        "ground_max_coplanar_gap_mm": round(max_gap, 2),
    }


def _map_pattern_to_core_mode(pattern: str) -> str:
    """Map legacy bio_pattern identifiers to the 9 canonical internal core architectures."""
    p = str(pattern or "solid").lower().strip()
    if p in ("gyroid", "schwarz_p", "schwarz_d", "neovius"):
        return "tpms_minimal"
    if p in ("spinodoid", "voronoi_truss"):
        return "cellular_spinodoid"
    if p in ("bamboo_nodes",):
        return "avian_pneumatic"
    if p in ("auxetic", "octet_truss"):
        return "micro_truss"
    if p in ("trabecular_bone", "bouligand_helicoid", "auto_supreme", "hybrid_mix"):
        return "trabecular_bone"
    if p == "solid":
        return "monolithic_solid"
    return "trabecular_bone"


def _compute_core_efficiency(
    core_mode: str,
    solid_env_voxels: int,
    final_solid_voxels: int,
    shell_t_mm: float,
    extents: Tuple[float, float, float],
    design_scope: str,
    wolff_aligned: bool,
    core_modes_mix: Optional[List[str]] = None,
    expansion_mm: float = 0.0,
    core_expansion: float = 0.0,
    core_expansion_mode: str = "stress_adaptive",
    avian_reinforcement: float = 0.0,
    expanded_env_voxels: Optional[int] = None,
    local_radius_mm: Optional[float] = None,
    epiphysis_gradient: bool = False,
    anisotropic_expansion: bool = False,
) -> Dict[str, Any]:
    """Estimate mass reduction vs monolith, retained bending stiffness (Gibson-Ashby + cortex inertia + expansion), local shell buckling t/R, and Bone Index."""
    env_vox = max(1, int(solid_env_voxels))
    exp_env_vox = max(1, int(expanded_env_voxels)) if expanded_env_voxels is not None else env_vox
    fin_vox = max(1, int(final_solid_voxels))
    rel_mass_unexpanded = float(np.clip(fin_vox / env_vox, 0.08, 2.5))
    rel_mass_in_envelope = float(np.clip(fin_vox / exp_env_vox, 0.08, 1.0))
    mass_saving_pct = round(max(0.0, (1.0 - rel_mass_unexpanded) * 100.0), 1)
    mass_delta_pct = round((rel_mass_unexpanded - 1.0) * 100.0, 1)
    core_air_fraction_pct = round(max(0.0, (1.0 - rel_mass_in_envelope) * 100.0), 1)

    mean_half = max(float(min(extents)) * 0.5, shell_t_mm * 1.1, 4.0)
    exp_mm = max(0.0, float(expansion_mm))
    vol_exp_ratio = float(np.clip(exp_env_vox / env_vox, 1.0, 4.0))
    if exp_mm > 0.05 or vol_exp_ratio > 1.02:
        r_ratio = float(np.clip((mean_half + exp_mm) / mean_half, 1.0, 2.2))
        # Bending inertia I scales ~ R^4 while beam volume scales ~ R^2 => I ~ (V_exp / V_0)^2.
        # Use conservative 3D structural exponent 1.45 on true voxel envelope expansion ratio.
        inertia_from_vol = vol_exp_ratio ** 1.45
        inertia_from_r = r_ratio ** 2.6
        aniso_bonus = 1.14 if anisotropic_expansion else 1.0
        inertia_gain = round(float(np.clip(max(inertia_from_vol, inertia_from_r) * aniso_bonus, 1.0, 3.6)), 2)
    else:
        inertia_gain = 1.0

    eff_local_r = (
        max(float(local_radius_mm), float(shell_t_mm), 2.0)
        if local_radius_mm is not None
        else max(mean_half * 0.45, float(shell_t_mm), 2.0)
    )
    shell_t_over_r = round(float(np.clip(float(shell_t_mm) / eff_local_r, 0.01, 1.0)), 3)
    if core_mode == "monolithic_solid" or core_air_fraction_pct < 2.0:
        buckling_risk = "low"
    else:
        septa_stab = 0.045 * float(np.clip(avian_reinforcement, 0.0, 1.0)) + (0.025 if core_mode == "avian_pneumatic" else 0.0)
        eff_tr = shell_t_over_r + septa_stab
        if eff_tr < 0.085:
            buckling_risk = "high"
        elif eff_tr < 0.145:
            buckling_risk = "moderate"
        else:
            buckling_risk = "low"

    if core_mode == "monolithic_solid" or (mass_saving_pct < 0.5 and exp_mm <= 0.05 and core_air_fraction_pct < 0.5):
        retained_stiffness_pct = round(100.0 * inertia_gain, 1)
    else:
        eff_half = mean_half + exp_mm
        t_rel = float(np.clip(shell_t_mm / eff_half, 0.10, 0.88))
        skin_contrib = 1.0 - (1.0 - t_rel) ** 4
        core_rho = float(np.clip((rel_mass_in_envelope - 0.35 * t_rel) / max(1.0 - 0.35 * t_rel, 0.15), 0.0, 0.95))
        eff_exp_bonus = {
            "trabecular_bone": 1.10,
            "tpms_minimal": 1.04,
            "cellular_spinodoid": 1.02,
            "avian_pneumatic": 1.14,
            "hollow_shell": 0.96,
            "micro_truss": 1.12,
            "fgm_field": 1.16,
            "fractal_vascular": 1.08,
            "structural_foam": 1.09,
            "fiber_reinforced_foam": 1.18,
            "hybrid_mix": 1.12,
        }.get(core_mode, 1.0)
        avian_bonus = 1.0 + 0.08 * float(np.clip(avian_reinforcement, 0.0, 1.0))
        epi_bonus = 1.05 if epiphysis_gradient else 1.0
        core_contrib = ((1.0 - t_rel) ** 4) * (core_rho ** 1.45) * eff_exp_bonus * avian_bonus * epi_bonus
        base_stiff = float(np.clip((skin_contrib + core_contrib) * (1.04 if wolff_aligned else 1.0), 0.42, 0.995))
        raw_stiff = float(np.clip(base_stiff * inertia_gain, 0.42, 3.60))
        retained_stiffness_pct = round(raw_stiff * 100.0, 1)

    mass_frac_pct = max(10.0, rel_mass_unexpanded * 100.0)
    bone_index = round(retained_stiffness_pct / mass_frac_pct, 2)
    out: Dict[str, Any] = {
        "core_mode": core_mode,
        "mass_saving_vs_monolith_pct": mass_saving_pct,
        "mass_delta_vs_monolith_pct": mass_delta_pct,
        "core_air_fraction_pct": core_air_fraction_pct,
        "section_expansion_mm": round(exp_mm, 2),
        "core_expansion": round(float(np.clip(core_expansion, 0.0, 1.0)), 2),
        "core_expansion_mode": str(core_expansion_mode),
        "avian_core_reinforcement": round(float(np.clip(avian_reinforcement, 0.0, 1.0)), 2),
        "epiphysis_diaphysis_gradient": bool(epiphysis_gradient),
        "anisotropic_bending_expansion": bool(anisotropic_expansion),
        "local_radius_mm": round(eff_local_r, 2),
        "shell_t_over_r": shell_t_over_r,
        "buckling_risk": buckling_risk,
        "inertia_gain_factor": inertia_gain,
        "retained_bending_stiffness_pct": retained_stiffness_pct,
        "bone_efficiency_index": bone_index,
        "wolff_aligned": bool(wolff_aligned),
        "conceptual_unconstrained": bool(design_scope == "conceptual"),
        "fgm_ready": bool(core_mode == "fgm_field" or (core_modes_mix and "fgm_field" in core_modes_mix)),
    }
    if core_modes_mix:
        out["core_modes_mix"] = list(core_modes_mix)
    return out


def _apply_internal_core_architecture(
    work_spec: BionicSpec,
    sdf: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    voxel_mm: float,
    extents: Tuple[float, float, float],
    core_mode: str,
    enforce_print_limits: bool,
    eff_wall_mm: float,
    orig_bio_pattern: str,
    orig_patterns_mix: List[str],
    orig_porosity: float,
    rho_fem: Optional[np.ndarray],
    vm_highres: Optional[np.ndarray],
    principal_dir_field: Optional[np.ndarray],
    core_modes_mix: Optional[List[str]] = None,
) -> Tuple[np.ndarray, List[Tuple[Tuple[float, float, float], str]], Dict[str, Any], Optional[Dict[str, Any]]]:
    """Synthesize internal core architecture inside outer envelope SDF and return (new_sdf, drain_pts, core_efficiency, vascular_report)."""
    dx = float(xs[1] - xs[0])
    dy = float(ys[1] - ys[0])
    dz = float(zs[1] - zs[0])
    exact_sdf = compute_exact_euclidean_sdf(sdf, dx, dy, dz)
    solid_env_voxels = max(1, int(np.count_nonzero(exact_sdf < 0.0)))
    design_scope = str(getattr(work_spec.bionic, "design_scope", "conceptual") or "conceptual")
    wolff_aligned = bool(getattr(work_spec.bionic, "wolff_field_align", True))
    core_expansion = float(np.clip(getattr(work_spec.bionic, "internal_core_expansion", 0.0) or 0.0, 0.0, 1.0))
    core_expansion_mode = str(getattr(work_spec.bionic, "core_expansion_mode", "stress_adaptive") or "stress_adaptive")
    avian_reinf = float(np.clip(getattr(work_spec.bionic, "avian_core_reinforcement", 0.0) or 0.0, 0.0, 1.0))
    epiphysis_grad = bool(getattr(work_spec.bionic, "epiphysis_diaphysis_gradient", False))
    aniso_bending = bool(getattr(work_spec.bionic, "anisotropic_bending_expansion", False))
    load_dir = _extract_primary_load_dir(work_spec)

    valid_base = set(BASE_INTERNAL_CORE_MODES)
    clean_mix: List[str] = []
    for item in (core_modes_mix or []):
        s = str(item).lower().strip()
        if s in valid_base and s not in clean_mix:
            clean_mix.append(s)

    is_mix = (core_mode == "hybrid_mix") or (len(clean_mix) >= 2 and core_mode in ("auto", "hybrid_mix"))
    active_cores: List[str] = []
    if is_mix:
        active_cores = clean_mix if len(clean_mix) >= 1 else ["trabecular_bone", "tpms_minimal"]
        if len(active_cores) == 1:
            core_mode = active_cores[0]
            is_mix = False

    if not is_mix and core_mode == "monolithic_solid":
        eff = _compute_core_efficiency(
            "monolithic_solid", solid_env_voxels, solid_env_voxels, eff_wall_mm, extents, design_scope, wolff_aligned
        )
        return sdf, [], eff, None

    if enforce_print_limits:
        shell_t = max(float(voxel_mm) * 1.45, float(eff_wall_mm))
        strut_r = max(float(voxel_mm) * 1.15, float(work_spec.bionic.nozzle_mm) * 1.25, shell_t * 0.45)
    else:
        base_wall = float(eff_wall_mm) * (0.85 if (not is_mix and core_mode in ("avian_pneumatic", "hollow_shell")) else 1.0)
        shell_t = max(float(voxel_mm) * 1.20, base_wall)
        strut_r = max(float(voxel_mm) * 1.05, shell_t * 0.36)

    if core_expansion > 0.01 and core_expansion_mode == "iso_mass":
        min_shell_floor = (
            max(float(voxel_mm) * 1.35, float(work_spec.bionic.nozzle_mm) * 2.0)
            if enforce_print_limits
            else max(float(voxel_mm) * 1.15, 0.75)
        )
        min_strut_floor = (
            max(float(voxel_mm) * 1.10, float(work_spec.bionic.nozzle_mm) * 1.15)
            if enforce_print_limits
            else max(float(voxel_mm) * 1.02, 0.65)
        )
        shell_t = max(min_shell_floor, shell_t * (1.0 - 0.24 * core_expansion))
        strut_r = max(min_strut_floor, strut_r * (1.0 - 0.22 * core_expansion))

    vm_norm = None
    if vm_highres is not None and vm_highres.shape == exact_sdf.shape:
        vm_pos = vm_highres[exact_sdf < 0.0]
        vm_scale = float(np.percentile(vm_pos, 92)) if vm_pos.size > 16 else float(np.max(vm_highres))
        if vm_scale > 1e-6:
            vm_norm = np.clip(vm_highres / vm_scale, 0.0, 1.2).astype(np.float32)

    mean_expansion_mm = 0.0
    if core_expansion > 0.01:
        min_ext = max(float(min(extents)), 10.0)
        max_inflate_mm = float(np.clip(min_ext * 0.095, 2.2, 18.0))
        base_inflate_mm = core_expansion * max_inflate_mm
        if core_expansion_mode == "uniform":
            inflate_field = np.full_like(exact_sdf, base_inflate_mm, dtype=np.float32)
        elif core_expansion_mode == "iso_mass":
            if vm_norm is not None:
                inflate_field = (base_inflate_mm * (0.85 + 0.50 * np.clip(vm_norm, 0.0, 1.0))).astype(np.float32)
            else:
                inflate_field = np.full_like(exact_sdf, base_inflate_mm * 1.16, dtype=np.float32)
        else:
            # stress_adaptive (default): stronger expansion in high-stress / buckling regions
            if vm_norm is not None:
                inflate_field = (base_inflate_mm * (0.48 + 0.85 * np.clip(vm_norm, 0.0, 1.0))).astype(np.float32)
            else:
                inflate_field = np.full_like(exact_sdf, base_inflate_mm, dtype=np.float32)

        if aniso_bending:
            # Directional bending-plane expansion: inflate top/bottom load-aligned flanges (~1.55x)
            # while keeping lateral neutral-axis sides sleek (~0.38x) -> oval / I-beam cross-section.
            gx, gy, gz = np.gradient(exact_sdf, dx, dy, dz)
            gnorm = np.sqrt(gx * gx + gy * gy + gz * gz) + np.float32(1e-6)
            ldx, ldy, ldz = float(load_dir[0]), float(load_dir[1]), float(load_dir[2])
            align = np.abs(gx * np.float32(ldx) + gy * np.float32(ldy) + gz * np.float32(ldz)) / gnorm
            aniso_mult = (np.float32(0.38) + np.float32(1.18) * np.power(np.clip(align, 0.0, 1.0), 1.35)).astype(np.float32)
            inflate_field = (inflate_field * aniso_mult).astype(np.float32)

        # Smoothly taper expansion near precision mounting/contact interfaces so CAD bosses & holes stay exact
        taper_band = max(3.5, base_inflate_mm * 1.15)
        for bz in work_spec.zones:
            if bz.role in ("anchor", "load", "ground_contact"):
                bz_d = zone_sdf(X, Y, Z, bz, use_hole=False)
                taper = np.clip(bz_d / taper_band, 0.0, 1.0).astype(np.float32)
                inflate_field = (inflate_field * taper).astype(np.float32)

        expanded_raw = (exact_sdf - inflate_field).astype(np.float32)
        for kz in work_spec.zones:
            if kz.role == "keep_out":
                ko_sdf = zone_sdf(X, Y, Z, kz, use_hole=False)
                expanded_raw = np.maximum(expanded_raw, -ko_sdf).astype(np.float32)

        outer_sdf = compute_exact_euclidean_sdf(expanded_raw, dx, dy, dz)
        solid_mask_orig = exact_sdf < 0.0
        if np.any(solid_mask_orig):
            mean_expansion_mm = float(np.mean(inflate_field[solid_mask_orig]))
    else:
        outer_sdf = exact_sdf

    expanded_env_voxels = max(1, int(np.count_nonzero(outer_sdf < 0.0)))
    inside_outer_vals = -outer_sdf[outer_sdf < 0.0]
    local_half_r_mm = (
        float(np.percentile(inside_outer_vals, 85))
        if inside_outer_vals.size > 16
        else max(float(min(extents)) * 0.25, float(shell_t))
    )

    if not is_mix and core_mode == "hollow_shell" and core_expansion <= 0.01 and avian_reinf <= 0.01 and not epiphysis_grad:
        hollow_sdf, hollow_ctx = apply_universal_hollow_shell_sdf(
            work_spec, sdf, xs, ys, zs, voxel_mm, shell_t
        )
        final_vox = max(1, int(np.count_nonzero(hollow_sdf < 0.0)))
        eff = _compute_core_efficiency(
            "hollow_shell",
            solid_env_voxels,
            final_vox,
            float(hollow_ctx.get("effective_wall_mm", shell_t)),
            extents,
            design_scope,
            wolff_aligned,
            local_radius_mm=local_half_r_mm,
        )
        eff["cavity_volume_mm3"] = float(hollow_ctx.get("cavity_volume_mm3", 0.0))
        return hollow_sdf, list(hollow_ctx.get("drain_pts", [])), eff, None

    core_centers = [z.center for z in work_spec.zones[:4]] or [(0.0, 0.0, 0.0)]
    base_infill_scale = max(
        float(getattr(work_spec.bionic, "trabecular_scale_mm", 7.5)),
        float(voxel_mm) * 5.0,
        6.5,
    )
    infill_scale = base_infill_scale * (1.0 + 0.30 * core_expansion)
    por_boost = (0.40 if core_expansion_mode == "iso_mass" else 0.30) * core_expansion
    porosity = float(np.clip(max(0.35, float(orig_porosity)) + por_boost, 0.35, 0.85))
    active_mask = outer_sdf < (-shell_t * 0.35)

    use_fgm = (core_mode == "fgm_field") or (is_mix and "fgm_field" in active_cores)
    if use_fgm and vm_norm is not None:
        shell_field = shell_t * (0.85 + 1.10 * np.clip(vm_norm, 0.0, 1.0))
        skin_sdf = np.maximum(outer_sdf, -(outer_sdf + shell_field)).astype(np.float32)
        strut_field = strut_r * (0.72 + 0.90 * np.clip(vm_norm, 0.0, 1.0))
    else:
        skin_sdf = np.maximum(outer_sdf, -(outer_sdf + shell_t)).astype(np.float32)
        strut_field = strut_r

    diaphysis_w: Optional[np.ndarray] = None
    if epiphysis_grad:
        d_joint = np.full_like(outer_sdf, 1e6, dtype=np.float32)
        has_joint = False
        for bz in work_spec.zones:
            if bz.role in ("anchor", "load", "ground_contact"):
                has_joint = True
                d_joint = np.minimum(d_joint, np.maximum(np.float32(0.0), zone_sdf(X, Y, Z, bz, use_hole=False)))
        if has_joint:
            span_ref = max(float(max(extents)) * 0.28, 14.0)
            u_j = np.clip(d_joint / np.float32(span_ref), 0.0, 1.0).astype(np.float32)
            diaphysis_w = (u_j * u_j * (np.float32(3.0) - np.float32(2.0) * u_j)).astype(np.float32)
            # Dense spongy trabeculae near joints (1.35x) -> leaner airy shaft in mid-span (0.76x)
            epi_strut_mult = (np.float32(1.35) - np.float32(0.59) * diaphysis_w).astype(np.float32)
            min_s_floor = max(float(voxel_mm) * 1.02, 0.65)
            strut_field = np.maximum(np.float32(min_s_floor), np.asarray(strut_field, dtype=np.float32) * epi_strut_mult).astype(np.float32)

    vasc_report: Optional[Dict[str, Any]] = None

    def _build_single_core_field(mode_name: str) -> np.ndarray:
        nonlocal vasc_report
        if mode_name == "trabecular_bone":
            return _select_openwork_lattice_sdf(
                "trabecular_bone", X, Y, Z, infill_scale, voxel_mm, max(extents), strut_field,
                active_mask=active_mask, porosity=porosity, rho_fem=rho_fem, centers=core_centers,
                load_dir=load_dir, patterns_mix=[], vm_highres=vm_highres, principal_dir_field=principal_dir_field,
            )
        if mode_name == "tpms_minimal":
            tpms_pat = orig_bio_pattern if orig_bio_pattern in ("gyroid", "schwarz_p", "schwarz_d", "neovius") else "gyroid"
            return _select_openwork_lattice_sdf(
                tpms_pat, X, Y, Z, infill_scale, voxel_mm, max(extents), strut_field,
                active_mask=active_mask, porosity=porosity, rho_fem=rho_fem, centers=core_centers,
                load_dir=load_dir, patterns_mix=orig_patterns_mix if len(orig_patterns_mix) >= 2 else [],
                vm_highres=vm_highres, principal_dir_field=principal_dir_field,
            )
        if mode_name == "cellular_spinodoid":
            cell_pat = "voronoi_truss" if orig_bio_pattern == "voronoi_truss" else "spinodoid"
            return _select_openwork_lattice_sdf(
                cell_pat, X, Y, Z, infill_scale, voxel_mm, max(extents), strut_field,
                active_mask=active_mask, porosity=porosity, rho_fem=rho_fem, centers=core_centers,
                load_dir=load_dir, patterns_mix=[], vm_highres=vm_highres, principal_dir_field=principal_dir_field,
            )
        if mode_name == "avian_pneumatic":
            return _avian_pneumatic_core_sdf(
                X, Y, Z, infill_scale, voxel_mm, max(extents), float(shell_t), extents,
                porosity=porosity, expansion=core_expansion,
            )
        if mode_name == "micro_truss":
            truss_pat = "auxetic" if orig_bio_pattern == "auxetic" else "octet_truss"
            return _select_single_openwork_lattice_sdf(
                truss_pat, X, Y, Z, infill_scale, voxel_mm, max(extents), strut_field,
                active_mask=active_mask, porosity=porosity, rho_fem=rho_fem, centers=core_centers,
                load_dir=load_dir, principal_dir_field=principal_dir_field,
            )
        if mode_name == "fgm_field":
            fgm_pat = orig_bio_pattern if orig_bio_pattern not in ("solid", "auto_supreme", "hybrid_mix") else "trabecular_bone"
            return _select_openwork_lattice_sdf(
                fgm_pat, X, Y, Z, infill_scale, voxel_mm, max(extents), strut_field,
                active_mask=active_mask, porosity=porosity, rho_fem=rho_fem, centers=core_centers,
                load_dir=load_dir, patterns_mix=[], vm_highres=vm_highres, principal_dir_field=principal_dir_field,
            )
        if mode_name == "fractal_vascular":
            lat = _select_openwork_lattice_sdf(
                "trabecular_bone", X, Y, Z, infill_scale, voxel_mm, max(extents), strut_field,
                active_mask=active_mask, porosity=porosity, rho_fem=rho_fem, centers=core_centers,
                load_dir=load_dir, patterns_mix=[], vm_highres=vm_highres, principal_dir_field=principal_dir_field,
            )
            if not bool(getattr(work_spec.bionic, "murray_vascular_channels", False)):
                from biotopo.engine.vascular import build_murray_vascular_sdf

                vasc_env_sdf, vasc_report = build_murray_vascular_sdf(work_spec, X, Y, Z, sdf, voxel_mm)
                # Keep vascular tunnel void open inside the trabecular core while guarding outer skin
                tunnel_void = np.where(outer_sdf < -shell_t * 0.6, vasc_env_sdf, -10.0).astype(np.float32)
                lat = np.maximum(lat, tunnel_void).astype(np.float32)
            return lat
        if mode_name == "structural_foam":
            from biotopo.engine.bionic_advanced import build_structural_foam_sdf

            foam_fib = float(np.clip(getattr(work_spec.bionic, "foam_fiber_reinforcement", 0.0) or 0.0, 0.0, 1.0))
            warp_s = float(np.clip(getattr(work_spec.bionic, "organic_warp_strength", 0.0) or 0.0, 0.0, 1.0))
            return build_structural_foam_sdf(
                X, Y, Z, infill_scale, voxel_mm, max(extents), float(shell_t),
                porosity=porosity, fiber_reinforcement=foam_fib, principal_dir_field=principal_dir_field,
                load_dir=load_dir, active_mask=active_mask, warp_strength=max(0.22, warp_s),
            )
        if mode_name == "fiber_reinforced_foam":
            from biotopo.engine.bionic_advanced import build_structural_foam_sdf

            foam_fib = max(0.65, float(np.clip(getattr(work_spec.bionic, "foam_fiber_reinforcement", 0.0) or 0.0, 0.0, 1.0)))
            warp_s = float(np.clip(getattr(work_spec.bionic, "organic_warp_strength", 0.0) or 0.0, 0.0, 1.0))
            return build_structural_foam_sdf(
                X, Y, Z, infill_scale, voxel_mm, max(extents), float(shell_t),
                porosity=porosity, fiber_reinforcement=foam_fib, principal_dir_field=principal_dir_field,
                load_dir=load_dir, active_mask=active_mask, warp_strength=max(0.22, warp_s),
            )
        if mode_name == "hollow_shell":
            return np.full_like(X, max(infill_scale * 0.28, shell_t), dtype=np.float32)
        if mode_name == "monolithic_solid":
            return np.full_like(X, -max(infill_scale * 0.28, shell_t), dtype=np.float32)
        fallback_pat = orig_bio_pattern if orig_bio_pattern != "solid" else "gyroid"
        return _select_openwork_lattice_sdf(
            fallback_pat, X, Y, Z, infill_scale, voxel_mm, max(extents), strut_field,
            active_mask=active_mask, porosity=porosity, rho_fem=rho_fem, centers=core_centers,
            load_dir=load_dir, patterns_mix=orig_patterns_mix, vm_highres=vm_highres, principal_dir_field=principal_dir_field,
        )

    if is_mix:
        weights = _compute_pattern_mix_weights(
            X, Y, Z, len(active_cores), infill_scale, rho_fem=rho_fem, vm_highres=vm_highres
        )
        core_lattice = np.zeros_like(X, dtype=np.float32)
        for idx, cm_name in enumerate(active_cores):
            core_lattice += weights[idx] * _build_single_core_field(cm_name)
        eff_mode_label = "hybrid_mix"
        eff_mix_arg: Optional[List[str]] = active_cores
    else:
        core_lattice = _build_single_core_field(core_mode)
        eff_mode_label = core_mode
        eff_mix_arg = None

    # Epiphysis-Diaphysis long-bone gradient: dense trabecular sponge near joints -> hollow pneumatic shaft mid-span
    if diaphysis_w is not None:
        epi_shift = (-np.float32(0.32 * strut_r) * (np.float32(1.0) - diaphysis_w) + np.float32(0.58 * strut_r) * diaphysis_w).astype(np.float32)
        core_lattice = (core_lattice + epi_shift).astype(np.float32)

    # Optional avian pneumatic anti-buckling septa reinforcement (explicit slider, epiphysis-diaphysis shaft, or strong expansion)
    auto_avian_reinf = (
        0.38 * (core_expansion - 0.35) / 0.65
        if (core_expansion > 0.35 and eff_mode_label not in ("avian_pneumatic", "hollow_shell"))
        else 0.0
    )
    epi_avian_reinf = 0.45 if (diaphysis_w is not None and eff_mode_label != "avian_pneumatic") else 0.0
    eff_avian_reinf = max(avian_reinf, auto_avian_reinf, epi_avian_reinf)
    if eff_avian_reinf > 0.02 and eff_mode_label != "avian_pneumatic":
        avian_septa_sdf = _avian_pneumatic_core_sdf(
            X,
            Y,
            Z,
            infill_scale * (1.35 - 0.40 * eff_avian_reinf),
            voxel_mm,
            max(extents),
            float(shell_t) * (0.65 + 0.42 * eff_avian_reinf),
            extents,
            porosity=porosity,
            expansion=core_expansion,
        )
        core_lattice = np.minimum(core_lattice, avian_septa_sdf).astype(np.float32)

    core_in = np.maximum(outer_sdf, core_lattice).astype(np.float32)
    out_sdf = np.minimum(skin_sdf, core_in).astype(np.float32)
    for bz in work_spec.zones:
        if bz.role in ("anchor", "load", "ground_contact"):
            bz_sdf = zone_sdf(X, Y, Z, bz, use_hole=False)
            out_sdf = np.minimum(out_sdf, np.maximum(outer_sdf, bz_sdf)).astype(np.float32)

    cav_mask = (outer_sdf + shell_t) < 0.0
    drain_pts = collect_cavity_drain_points(cav_mask, -(outer_sdf + shell_t), X, Y, Z, max_points=6)
    final_vox = max(1, int(np.count_nonzero(out_sdf < 0.0)))
    skin_vox = int(np.count_nonzero(skin_sdf < 0.0))
    core_only_vox = max(0, int(np.count_nonzero((out_sdf < 0.0) & (skin_sdf >= 0.0))))
    eff = _compute_core_efficiency(
        eff_mode_label,
        solid_env_voxels,
        final_vox,
        shell_t,
        extents,
        design_scope,
        wolff_aligned,
        core_modes_mix=eff_mix_arg,
        expansion_mm=mean_expansion_mm,
        core_expansion=core_expansion,
        core_expansion_mode=core_expansion_mode,
        avian_reinforcement=eff_avian_reinf,
        expanded_env_voxels=expanded_env_voxels,
        local_radius_mm=local_half_r_mm,
        epiphysis_gradient=epiphysis_grad,
        anisotropic_expansion=aniso_bending,
    )
    from biotopo.engine.bionic_advanced import compute_composite_skin_core_report

    comp_rep = compute_composite_skin_core_report(work_spec, skin_vox, core_only_vox, expanded_env_voxels, voxel_mm)
    if comp_rep is not None:
        eff["composite_skin_core"] = comp_rep
    return out_sdf, drain_pts, eff, vasc_report


def _resolve_effective_core_mode(
    orig_core_mode: str,
    orig_core_mix: List[str],
    b_has_composite_core: bool,
    b_core_fill_mat: str,
    b_foam_fiber: float,
    orig_avian_reinf: float,
    orig_core_expansion: float,
    orig_infill_pattern: str,
    default_pattern: str,
) -> str:
    """Resolve effective core architecture without forcing foam modes for non-foam core materials."""
    b_is_foam_core = b_has_composite_core and _is_cellular_foam_material(b_core_fill_mat)
    if orig_core_mode == "hybrid_mix" or (orig_core_mode == "auto" and len(orig_core_mix) >= 2):
        return "hybrid_mix"
    if orig_core_mode != "auto":
        return orig_core_mode
    if b_is_foam_core and (b_foam_fiber > 0.05 or "fiber" in b_core_fill_mat or "cf" in b_core_fill_mat):
        return "fiber_reinforced_foam"
    if b_is_foam_core:
        return "structural_foam"
    if orig_avian_reinf >= 0.35 or (orig_core_expansion >= 0.45 and orig_infill_pattern in ("solid", "bamboo_nodes")):
        return "avian_pneumatic"
    return _map_pattern_to_core_mode(orig_infill_pattern if orig_infill_pattern != "solid" else default_pattern)


def _clamp_flat_top_mesh_vertices(
    mesh: trimesh.Trimesh,
    spec: BionicSpec,
    voxel_mm: float,
) -> None:
    """Hard-clamp post-smoothing vertices inside flat_top plate footprints down to the top plane."""
    flat_plates = [st for st in spec.strokes if st.kind == "plate" and bool(getattr(st, "flat_top", False))]
    if not flat_plates or len(mesh.vertices) == 0:
        return
    verts = np.asarray(mesh.vertices, dtype=np.float64).copy()
    band_top = max(3.0, 2.5 * float(voxel_mm))
    pad_fp = max(2.0, 1.5 * float(voxel_mm))
    z_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    passing_strokes = [
        st_p for st_p in spec.strokes
        if _stroke_passes_above_flat_top(st_p, flat_plates)
    ]
    pass_keep_clear = np.zeros(len(verts), dtype=bool)
    if passing_strokes:
        vx = verts[:, 0].astype(np.float32)
        vy = verts[:, 1].astype(np.float32)
        vz = verts[:, 2].astype(np.float32)
        pad_pass = max(2.0, 1.5 * float(voxel_mm))
        for st_p in passing_strokes:
            d_p = _stroke_sdf_single(vx, vy, vz, st_p)
            pass_keep_clear |= (d_p <= pad_pass)
    changed = False

    for st in flat_plates:
        samples = _stroke_samples(st)
        if len(samples) < 2:
            continue
        fy = max(0.04, float(st.flatten_y))
        fz = max(0.04, float(st.flatten_z))
        w_s = getattr(st, "width_start", None)
        w_e = getattr(st, "width_end", None)
        t_s = getattr(st, "thickness_start", None)
        t_e = getattr(st, "thickness_end", None)
        pnorm = getattr(st, "plane_normal", None)
        n_pref = None
        if pnorm is not None:
            nv = np.asarray(pnorm, dtype=np.float64)
            if float(np.linalg.norm(nv)) > 1e-5:
                n_pref = nv / float(np.linalg.norm(nv))

        seg_lens = [float(np.linalg.norm(samples[i + 1][0] - samples[i][0])) for i in range(len(samples) - 1)]
        cum_s = [0.0]
        for sl in seg_lens:
            cum_s.append(cum_s[-1] + sl)
        tot_s = max(cum_s[-1], 1e-6)
        prev_u: Optional[np.ndarray] = None

        for idx in range(len(samples) - 1):
            a = np.asarray(samples[idx][0], dtype=np.float64)
            b = np.asarray(samples[idx + 1][0], dtype=np.float64)
            ra, rb = float(samples[idx][1]), float(samples[idx + 1][1])
            seg_len = seg_lens[idx]
            if seg_len < 1e-4:
                continue
            t_dir = (b - a) / seg_len
            if n_pref is not None:
                v_proj = n_pref - float(np.dot(n_pref, t_dir)) * t_dir
                if float(np.linalg.norm(v_proj)) > 1e-4:
                    v_dir = v_proj / float(np.linalg.norm(v_proj))
                    u_dir = np.cross(v_dir, t_dir)
                    u_dir /= max(float(np.linalg.norm(u_dir)), 1e-6)
                else:
                    alt = np.array([1.0, 0.0, 0.0]) if abs(t_dir[2]) > 0.94 else z_up
                    u_dir = np.cross(alt, t_dir)
                    u_dir /= max(float(np.linalg.norm(u_dir)), 1e-6)
                    v_dir = np.cross(t_dir, u_dir)
                    v_dir /= max(float(np.linalg.norm(v_dir)), 1e-6)
            else:
                if prev_u is None:
                    if abs(t_dir[2]) > 0.94:
                        u_dir = np.array([1.0, 0.0, 0.0])
                    else:
                        u_dir = np.cross(z_up, t_dir)
                        u_dir /= max(float(np.linalg.norm(u_dir)), 1e-6)
                        if abs(u_dir[0]) > 0.1 and u_dir[0] < 0.0:
                            u_dir = -u_dir
                else:
                    u_proj = prev_u - float(np.dot(prev_u, t_dir)) * t_dir
                    if float(np.linalg.norm(u_proj)) > 1e-4:
                        u_dir = u_proj / float(np.linalg.norm(u_proj))
                    else:
                        ref = np.array([1.0, 0.0, 0.0]) if abs(t_dir[2]) > 0.94 else z_up
                        u_dir = np.cross(ref, t_dir)
                        u_dir /= max(float(np.linalg.norm(u_dir)), 1e-6)
                v_dir = np.cross(t_dir, u_dir)
                v_dir /= max(float(np.linalg.norm(v_dir)), 1e-6)
            prev_u = u_dir
            v_up = v_dir if (abs(v_dir[2]) < 1e-4 or v_dir[2] >= 0.0) else -v_dir

            rel = verts - a[None, :]
            proj_t = rel @ t_dir
            h = np.clip(proj_t / seg_len, 0.0, 1.0)
            dt = np.maximum(-proj_t, np.maximum(proj_t - seg_len, 0.0))
            u_abs = np.abs(rel @ u_dir)

            f_glob = (cum_s[idx] + seg_len * h) / tot_s
            r_interp = ra + (rb - ra) * h
            if w_s is not None or w_e is not None:
                half_w = 0.5 * (float(w_s if w_s is not None else w_e) + (float(w_e if w_e is not None else w_s) - float(w_s if w_s is not None else w_e)) * f_glob)
            else:
                half_w = r_interp * fy
            if t_s is not None or t_e is not None:
                half_t = 0.5 * (float(t_s if t_s is not None else t_e) + (float(t_e if t_e is not None else t_s) - float(t_s if t_s is not None else t_e)) * f_glob)
            else:
                half_t = r_interp * fz

            mid = 0.5 * (a + b)
            v_signed = (verts - mid[None, :]) @ v_up
            d_top = v_signed - half_t
            clamp_mask = (u_abs <= (half_w + pad_fp)) & (dt <= pad_fp) & (d_top > 0.0) & (d_top <= band_top)
            if passing_strokes:
                clamp_mask &= ~pass_keep_clear
            if np.any(clamp_mask):
                verts[clamp_mask] -= d_top[clamp_mask, None] * v_up[None, :]
                changed = True

    if changed:
        mesh.vertices = verts


def _touches_from_inside(mesh: trimesh.Trimesh, sdf_fn: Any, bounds: np.ndarray, tol_mm: float) -> bool:
    """True when part of the body surface lies on the surface of a cutter and faces into it, so the cutter shaped the body."""
    centers = np.asarray(mesh.triangles_center, dtype=np.float32)
    near = np.flatnonzero(np.all((centers >= bounds[0] - 2 * tol_mm) & (centers <= bounds[1] + 2 * tol_mm), axis=1))
    if len(near) == 0:
        return False
    c = centers[near]
    on = np.abs(sdf_fn(c[:, 0], c[:, 1], c[:, 2])) <= tol_mm
    if np.count_nonzero(on) < 3:
        return False
    c, n = c[on], np.asarray(mesh.face_normals, dtype=np.float32)[near[on]]
    step = max(0.5 * tol_mm, 1e-2)
    grad = np.stack([
        sdf_fn(*(c + step * e).T) - sdf_fn(*(c - step * e).T) for e in np.eye(3, dtype=np.float32)
    ], axis=1)
    grad /= np.maximum(np.linalg.norm(grad, axis=1, keepdims=True), 1e-9)
    return int(np.count_nonzero(np.einsum("ij,ij->i", n, grad) < -0.6)) >= 3


def idle_cutters(mesh: trimesh.Trimesh, spec: BionicSpec, voxel_mm: float) -> Tuple[List[str], List[str]]:
    """(cutout strokes, keep_out zones) that removed no material from the finished body."""
    if mesh is None or len(mesh.faces) == 0:
        return [], []
    strokes: List[str] = []
    zones: List[str] = []
    for st in spec.strokes:
        if st.kind != "cutout" or not st.points:
            continue
        samples = _stroke_samples(st)
        b = np.asarray(_stroke_aabb_bounds(st, samples), dtype=np.float64).reshape(3, 2).T
        if not _touches_from_inside(mesh, lambda x, y, z: _eval_stroke_direct(x, y, z, st, samples), b, 0.9 * voxel_mm):
            strokes.append(st.name)
    for zn in spec.zones:
        if zn.role != "keep_out":
            continue
        cutter = zone_to_manifold(zn)
        if cutter is None:
            continue
        b = np.asarray(cutter.bounding_box(), dtype=np.float64).reshape(2, 3)
        if not _touches_from_inside(mesh, lambda x, y, z: zone_sdf(x, y, z, zn), b, 0.9 * voxel_mm):
            zones.append(zn.name)
    return strokes, zones


_FENESTRATION_REASONS = {
    "no_stress_field": ("brak pola naprężeń", "there is no stress field"),
    "no_plate_solid": ("w miejscu płyt nie ma materiału", "there is no material where the plates are"),
    "no_low_stress_web": ("nie ma dość dużej, słabo obciążonej ściany", "there is no low-stress wall that is large enough"),
    "would_remove_over_45pct": ("usunęłyby ponad 45% bryły", "they would remove over 45% of the body"),
}


def _round_feet(st: OrganicStroke, grid: Sequence[np.ndarray], base: float) -> np.ndarray:
    """Cells of the round ends of a rod, beyond an end point that stands on or above the floor `base`."""
    out = np.zeros(grid[0].shape, dtype=bool)
    if st.kind != "spine" or len(st.points) < 2:
        return out
    pts = np.array([np.asarray(q[0], dtype=np.float64) for q in _stroke_samples(st)])
    wide = max(1.0, float(st.flatten_z), float(st.flatten_y))
    for end, before, r in ((pts[0], pts[1], st.radius_start), (pts[-1], pts[-2], st.radius_end)):
        away = end - before
        if float(end[2]) >= base and float(np.linalg.norm(away)) > 1e-9:
            off = [g - float(e) for g, e in zip(grid, end)]
            near = sum(q * q for q in off) <= (1.05 * float(r) * wide) ** 2           # the round end itself, not another stretch of a bent rod behind it
            out |= near & (sum(q * float(a) for q, a in zip(off, away)) > 0.0)
    return out


def _parts_cut_at_base(spec: BionicSpec, mesh: trimesh.Trimesh, voxel_mm: float) -> List[Tuple[str, float, float]]:
    """Strokes that reach below the flat bottom of the finished body: [(name, cut depth mm, share of its volume %)].

    Supports on the ground set one flat bottom (with or without `flat_base_cut`) and everything lower is trimmed. The
    lost share is measured on the stroke's own exact SDF, so fillets and joints do not matter.

    A rod is drawn with round ends that reach one radius beyond its last point. When that point stands above the floor, the
    leg has its full length and the trimmed round end is its foot: nothing that was asked for is missing, so it does not count.
    """
    ground = get_ground_contact_zones(spec)
    if len(mesh.vertices) == 0 or not (ground or spec.bionic.flat_base_cut):
        return []
    base = float(mesh.bounds[0][2])
    plane = get_ground_plane_z(spec, ground) if ground else None
    if plane is not None and abs(base - plane) > max(1.0, 1.5 * voxel_mm):
        return []                                                            # the bottom is somewhere else: something else removed the material
    out: List[Tuple[str, float, float]] = []
    sketched = any(z.role == "keep_out" and str(z.name).startswith("za licem") for z in spec.zones)
    for st in spec.strokes:
        if st.kind == "cutout" or (sketched and str(st.name).startswith(("nasada_", "ramie_"))):         # a sketched limb runs on under the floor on purpose, to end flat
            continue
        x0, x1, y0, y1, z0, z1 = _stroke_aabb_bounds(st, _stroke_samples(st))
        if z0 >= base - max(1.0, voxel_mm):
            continue
        ext = [max(b - a, 1e-3) for a, b in ((x0, x1), (y0, y1), (z0, z1))]
        step = (ext[0] * ext[1] * ext[2] / 250_000.0) ** (1.0 / 3.0)
        nums = [max(8, int(np.ceil(e / step))) for e in ext]
        while float(np.prod(nums)) > 400_000.0:                                # thin plates and long rods: the minimum of 8 across must not blow up the rest
            nums = [max(8, int(0.8 * n)) for n in nums]
        axes = [a + (np.arange(n) + 0.5) * e / n for a, e, n in zip((x0, y0, z0), ext, nums)]
        grid = np.meshgrid(*axes, indexing="ij")
        inside = _stroke_sdf_single(*grid, st, allow_dish=False) <= 0.0
        total = float(inside.sum())
        lost = inside & (grid[2] < base) & ~_round_feet(st, grid, base)
        per_z = lost.sum(axis=(0, 1))
        if not per_z.any():
            continue
        depth = base - float(axes[2][int(np.argmax(per_z > 0))]) + 0.5 * float(axes[2][1] - axes[2][0])
        share = 100.0 * float(per_z.sum()) / total
        if depth > max(1.0, voxel_mm) and share >= 2.0:
            out.append((str(st.name), depth, share))
    return sorted(out, key=lambda r: -r[2])


def _build_notices(
    spec: BionicSpec,
    mesh: trimesh.Trimesh,
    meta: Dict[str, Any],
    voxel_mm: float,
) -> List[Dict[str, str]]:
    """What the finished shape does differently than the spec says."""
    out: List[Dict[str, str]] = []
    asked = float(getattr(spec.bionic, "voxel_size_mm", 0.0) or 0.0)
    short = meta.get("coarser_for_memory")
    if short:
        out.append(memory_room.body_notice(**short))
    if asked > 0.0 and (short["wanted_mm"] if short else voxel_mm) > 1.02 * asked:
        out.append(voxel_limit_notice(asked, float(voxel_mm)))
    from biotopo.engine.finish import finish_notices

    out += finish_notices(spec, float(voxel_mm))
    own = added_branches(spec, float(voxel_mm))
    arches = spec.bionic.archetype == "organic_sculpt" and effective_spatial_freedom(spec) > 0.12
    if own or arches:
        what = [t for t, on in (((f"gałęzie między podporami a siedziskiem lub obciążeniem ({own})", f"branches between the supports and the seat or load ({own})"), own),
                                (("łuki i przypory ekspansji (`spatial_freedom`)", "arches and props of the expansion (`spatial_freedom`)"), arches)) if on]
        note = notice("branches_added",
                      f"Program dołożył od siebie {' oraz '.join(t[0] for t in what)}. Nie ma ich w projekcie.",
                      f"The program added {' and '.join(t[1] for t in what)}. They are not in the design.", level="info")
        out.append({**note, "fix": {"pl": "Usuń dołożone części", "en": "Remove the added parts", "patch": {"bionic": {"added_branches": False}}}})
    cut_names: set = set()                                    # their thickness is wrong because of the cut: one notice is enough
    fw = getattr(spec.bionic, "formwork", None)
    if not (fw is not None and fw.enabled):
        cuts, keeps = idle_cutters(mesh, spec, float(voxel_mm))
        if cuts:
            out.append(notice(
                "cutout_removed_nothing",
                f"W gotowej bryle nie ma śladu wycięcia: {names(cuts)}. Pewnie nie usunęło materiału; sprawdź położenie, width, thickness i applies_to.",
                f"The finished body shows no trace of this cutout: {names(cuts)}. It probably removed no material; check its position, width, thickness and applies_to."))
        if keeps:
            out.append(notice(
                "keep_out_removed_nothing",
                f"Strefa keep_out nie dotyka bryły, więc niczego nie wycięła: {names(keeps)}. To w porządku, jeśli miała tylko zostawić wolne miejsce.",
                f"This keep_out zone does not touch the body, so it cut nothing: {names(keeps)}. That is fine if it only had to keep the space free.",
                level="info"))
        trimmed = _parts_cut_at_base(spec, mesh, float(voxel_mm))
        if trimmed:
            name, depth, share = trimmed[0]
            z_base = float(mesh.bounds[0][2])
            more = [t[0] for t in trimmed[1:]]
            out.append(notice(
                "part_cut_at_base",
                f"Płaski spód bryły uciął część „{name}”: brakuje dolnych {pl_num(f'{depth:.1f}')} mm, czyli {share:.0f}% jej objętości"
                + (f" (ucięte są też: {names(more)})" if more else "") +
                f". Spód leży na z = {pl_num(f'{z_base:.1f}')} mm, bo tak ustawiają go strefy podparcia albo flat_base_cut. "
                f"Żeby zachować zadany wymiar, obniż spód stref podparcia do z = {pl_num(f'{z_base - depth:.1f}')} mm albo podnieś tę część.",
                f"The flat bottom of the body cut the part “{name}”: its lowest {depth:.1f} mm are missing, {share:.0f}% of its volume"
                + (f" (also cut: {names(more)})" if more else "") +
                f". The bottom lies at z = {z_base:.1f} mm, set by the support zones or flat_base_cut. "
                f"To keep the requested size, lower the underside of the support zones to z = {z_base - depth:.1f} mm or raise this part."))
            cut_names = {t[0] for t in trimmed}
    adv = meta.get("bionic_advanced") or {}
    if float(adv.get("bionic_fenestration") or 0.0) > 0.01 and not adv.get("fenestration_applied"):
        why = _FENESTRATION_REASONS.get(str(adv.get("fenestration_skip_reason")), ("brak odpowiedniego miejsca", "there is no suitable place"))
        out.append(notice("fenestration_skipped", f"Okna bioniczne nie powstały: {why[0]}.", f"No bionic windows were made: {why[1]}."))
    if meta.get("engine_fallback_used"):
        out.append(notice(
            "engine_fallback", f"Silnik v2 nie obsłużył tej bryły, użyto klasycznego: {meta.get('engine_fallback_reason')}.",
            f"Engine v2 could not handle this body, the classic one was used: {meta.get('engine_fallback_reason_en')}."))
    from biotopo.engine.wall_plates import against_the_wall

    thick = [
        f"{a['name']} ({pl_num(format(float(a['target_thickness_mm']), '.1f'))} → {pl_num(format(float(a['measured_thickness_mm']), '.1f'))} mm)"
        for a, st in ((a, next((s for s in spec.strokes if s.name == a.get("name")), None)) for a in meta.get("stroke_radius_audit") or [])
        if st is not None and st.kind == "plate" and st.name not in cut_names and not against_the_wall(spec, st) and (st.thickness_start is not None or st.thickness_end is not None)
        and abs(float(a["measured_thickness_mm"]) - float(a["target_thickness_mm"])) > max(0.15 * float(a["target_thickness_mm"]), 0.8 * voxel_mm)
    ]
    if thick:
        out.append(notice(
            "plate_thickness_differs", f"Płyta ma inną grubość niż zadana (żebra i łączenia też się liczą): {names(thick)}.",
            f"A plate has a different thickness than requested (ribs and joints count too): {names(thick)}."))
    return out


def _measure_stroke_radius_audit(
    mesh: trimesh.Trimesh,
    spec: BionicSpec,
) -> List[Dict[str, Any]]:
    """Measure built cross-sectional stroke radii on the final mesh near stroke midpoints."""
    if mesh is None or len(mesh.vertices) == 0 or len(mesh.faces) == 0:
        return []
    from scipy.spatial import cKDTree

    verts = np.asarray(mesh.vertices, dtype=np.float64)
    vnorms = np.asarray(mesh.vertex_normals, dtype=np.float64)
    fcenters = np.asarray(mesh.triangles_center, dtype=np.float64)
    fnorms = np.asarray(mesh.face_normals, dtype=np.float64)
    pts_surf = np.vstack([verts, fcenters])
    norms_surf = np.vstack([vnorms, fnorms])
    kdtree = cKDTree(pts_surf)
    audit: List[Dict[str, Any]] = []

    for st in spec.strokes:
        if st.kind == "cutout" or not st.points:
            continue
        fy = max(0.04, float(st.flatten_y))
        fz = max(0.04, float(st.flatten_z))
        sample_pairs: List[Tuple[np.ndarray, np.ndarray]] = []
        if st.kind == "ring":
            p0 = np.asarray(st.points[0], dtype=np.float64)
            R = float(st.radius_start)
            target_r = float(st.radius_end) * min(1.0, fy, fz)
            target_w = 2.0 * float(st.radius_end) * fy
            target_t = 2.0 * float(st.radius_end) * fz
            if len(st.points) >= 2:
                n_vec = np.asarray(st.points[1], dtype=np.float64)
                n_norm = float(np.linalg.norm(n_vec))
                n_u = n_vec / n_norm if n_norm > 1e-5 else np.array([0.0, 0.0, 1.0], dtype=np.float64)
            else:
                n_u = np.array([0.0, 0.0, 1.0], dtype=np.float64)
            ref = np.array([1.0, 0.0, 0.0]) if abs(n_u[2]) > 0.94 else np.array([0.0, 0.0, 1.0])
            u_ax = np.cross(ref, n_u)
            u_ax /= max(float(np.linalg.norm(u_ax)), 1e-6)
            v_ax = np.cross(n_u, u_ax)
            for ang in (0.0, 0.5 * np.pi, np.pi):
                pt = p0 + R * (np.cos(ang) * u_ax + np.sin(ang) * v_ax)
                t_dir = -np.sin(ang) * u_ax + np.cos(ang) * v_ax
                sample_pairs.append((pt, t_dir / max(float(np.linalg.norm(t_dir)), 1e-6)))
        else:
            samples = _stroke_samples(st)
            if len(samples) < 2:
                continue
            pts_s = np.asarray([s[0] for s in samples], dtype=np.float64)
            segs = np.linalg.norm(np.diff(pts_s, axis=0), axis=1)
            cum = np.concatenate([[0.0], np.cumsum(segs)])
            total_len = max(float(cum[-1]), 1e-6)
            r_mid = 0.5 * (float(st.radius_start) + float(st.radius_end))
            w_s = getattr(st, "width_start", None)
            w_e = getattr(st, "width_end", None)
            t_s = getattr(st, "thickness_start", None)
            t_e = getattr(st, "thickness_end", None)
            if w_s is not None or w_e is not None:
                target_w = 0.5 * (float(w_s if w_s is not None else w_e) + float(w_e if w_e is not None else w_s))
            else:
                target_w = 2.0 * r_mid * fy
            if t_s is not None or t_e is not None:
                target_t = 0.5 * (float(t_s if t_s is not None else t_e) + float(t_e if t_e is not None else t_s))
                target_r = 0.5 * min(target_w, target_t)
            else:
                target_t = 2.0 * r_mid * fz
                target_r = r_mid * min(1.0, fy, fz)
            for u_frac in (0.35, 0.50, 0.65):
                s_len = u_frac * total_len
                idx = int(np.clip(np.searchsorted(cum, s_len, side="right") - 1, 0, len(pts_s) - 2))
                seg_l = max(float(segs[idx]), 1e-6)
                alpha = float(np.clip((s_len - cum[idx]) / seg_l, 0.0, 1.0))
                pt = pts_s[idx] * (1.0 - alpha) + pts_s[idx + 1] * alpha
                t_vec = pts_s[idx + 1] - pts_s[idx]
                t_norm = float(np.linalg.norm(t_vec))
                if t_norm > 1e-6:
                    sample_pairs.append((pt, t_vec / t_norm))

        if not sample_pairs:
            continue

        slab_half = max(4.5, target_r * 0.8)
        r_search = max(target_w * 0.75, target_r * 2.5, target_r + 6.0)
        measured_samples: List[float] = []
        plate_thick_samples: List[float] = []
        plate_width_samples: List[float] = []
        pnorm = getattr(st, "plane_normal", None)
        n_pref = None
        if pnorm is not None:
            nv = np.asarray(pnorm, dtype=np.float64)
            if float(np.linalg.norm(nv)) > 1e-5:
                n_pref = nv / float(np.linalg.norm(nv))
        z_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)

        for p_mid, t_dir in sample_pairs:
            dv = pts_surf - p_mid[None, :]
            ax_proj = dv @ t_dir
            in_slab = np.abs(ax_proj) <= slab_half
            if np.any(in_slab):
                dv_s = dv[in_slab]
                vn_s = norms_surf[in_slab]
                rad_v = dv_s - np.outer(ax_proj[in_slab], t_dir)
                rad_d = np.linalg.norm(rad_v, axis=1)
                near = (rad_d >= 0.2) & (rad_d <= r_search)
                if np.any(near):
                    rad_v_n = rad_v[near]
                    rad_d_n = rad_d[near]
                    rad_u = rad_v_n / rad_d_n[:, None]
                    out_dot = np.sum(vn_s[near] * rad_u, axis=1)
                    outer = (out_dot > -0.05) if st.kind == "plate" else (out_dot > 0.2)
                    vals = rad_d_n[outer] if np.any(outer) else rad_d_n
                    if vals.size > 0:
                        if st.kind == "plate":
                            ref_n = n_pref if n_pref is not None else z_up
                            v_proj_ax = ref_n - float(np.dot(ref_n, t_dir)) * t_dir
                            if float(np.linalg.norm(v_proj_ax)) > 1e-4:
                                v_ax_p = v_proj_ax / float(np.linalg.norm(v_proj_ax))
                            else:
                                alt = np.array([1.0, 0.0, 0.0]) if abs(t_dir[2]) > 0.94 else z_up
                                u_tmp = np.cross(alt, t_dir)
                                u_tmp /= max(float(np.linalg.norm(u_tmp)), 1e-6)
                                v_ax_p = np.cross(t_dir, u_tmp)
                            u_ax_p = np.cross(v_ax_p, t_dir)
                            u_ax_p /= max(float(np.linalg.norm(u_ax_p)), 1e-6)

                            mask_v = outer if np.any(outer) else np.ones(len(rad_v_n), dtype=bool)
                            pts_loc = rad_v_n[mask_v]
                            vn_loc = vn_s[near][mask_v]
                            u_coords = pts_loc @ u_ax_p
                            v_coords = pts_loc @ v_ax_p
                            vn_v = vn_loc @ v_ax_p

                            u_half = max(0.45 * target_w, 2.5)
                            in_span = np.abs(u_coords) <= u_half
                            bin_thicks: List[float] = []
                            bin_edges = np.linspace(-u_half, u_half, 8)
                            for bi in range(len(bin_edges) - 1):
                                m_bin = in_span & (u_coords >= bin_edges[bi]) & (u_coords <= bin_edges[bi + 1])
                                if int(np.count_nonzero(m_bin)) < 2:
                                    continue
                                vb = v_coords[m_bin]
                                vnb = vn_v[m_bin]
                                vp_a = vb[(vb > 0.1) & (vnb > 0.55)]
                                vn_a = -vb[(vb < -0.1) & (vnb < -0.55)]
                                vp = vp_a if vp_a.size > 0 else vb[vb > 0.1]
                                vn = vn_a if vn_a.size > 0 else (-vb[vb < -0.1])
                                if vp.size > 0 and vn.size > 0:
                                    bin_thicks.append(float(np.median(vp) + np.median(vn)))

                            if bin_thicks:
                                # Lower quartile across lateral strips captures true plate thickness away from central ribs
                                th_s = float(np.percentile(bin_thicks, 20))
                                plate_thick_samples.append(th_s)
                                measured_samples.append(0.5 * th_s)
                            else:
                                measured_samples.append(float(np.percentile(vals, 15)))
                            in_midplane = np.abs(v_coords) <= max(0.7 * target_t, 2.5)
                            u_m = u_coords[in_midplane]
                            vn_m_u = vn_loc[in_midplane] @ u_ax_p
                            u_pos_edge = u_m[(u_m > 0.1) & (vn_m_u > 0.5)]
                            u_neg_edge = -u_m[(u_m < -0.1) & (vn_m_u < -0.5)]
                            if u_pos_edge.size >= 2 and u_neg_edge.size >= 2:
                                plate_width_samples.append(float(np.median(u_pos_edge) + np.median(u_neg_edge)))
                            else:
                                u_pos = u_m[u_m > 0.1]
                                u_neg = -u_m[u_m < -0.1]
                                if u_pos.size > 0 and u_neg.size > 0:
                                    plate_width_samples.append(float(np.percentile(u_pos, 95) + np.percentile(u_neg, 95)))
                        else:
                            measured_samples.append(float(np.median(vals)))
                        continue
            d_kd, _idx_kd = kdtree.query(p_mid)
            if np.isfinite(d_kd) and float(d_kd) <= r_search:
                measured_samples.append(float(d_kd))
            else:
                measured_samples.append(0.0)

        if measured_samples:
            built_r = float(np.median(measured_samples))
            delta_pct = round(100.0 * (built_r - target_r) / max(target_r, 1e-6), 1)
            is_aniso = (
                st.kind == "plate"
                or max(fy / fz, fz / fy) > 2.5
                or (target_w > 0.0 and target_t > 0.0 and max(target_w / target_t, target_t / target_w) > 2.5)
            )
            entry: Dict[str, Any] = {
                "name": st.name,
                "kind": st.kind,
                "anisotropic": bool(is_aniso),
                "target_radius_mm": round(target_r, 2),
                "built_radius_mm": round(built_r, 2),
                "delta_mm": round(built_r - target_r, 2),
                "delta_pct": delta_pct,
            }
            if st.kind == "plate":
                meas_t = float(np.median(plate_thick_samples)) if plate_thick_samples else 2.0 * built_r
                meas_w = float(np.median(plate_width_samples)) if plate_width_samples else target_w
                entry["target_thickness_mm"] = round(target_t, 2)
                entry["measured_thickness_mm"] = round(meas_t, 2)
                entry["target_width_mm"] = round(target_w, 2)
                entry["measured_width_mm"] = round(meas_w, 2)
            else:
                entry["measured_thickness_mm"] = round(2.0 * built_r, 2)
            audit.append(entry)
    return audit


def _build_skeleton_payload(
    spec: BionicSpec,
    voxel_mm: float,
    stroke_radius_audit: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Build biotopo.skeleton.v1 JSON payload with sampled curves and clustered graph nodes."""
    audit_map_full = {str(item["name"]): item for item in stroke_radius_audit}
    curves: List[Dict[str, Any]] = []
    endpoints: List[Tuple[np.ndarray, float, str]] = []

    for st in spec.strokes:
        if st.kind == "ring":
            sampled = [(np.asarray(st.points[0], dtype=np.float32), float(st.radius_end))] if st.points else []
        else:
            sampled = _stroke_samples(st)
        sampled_poly = [[round(float(p[0]), 2), round(float(p[1]), 2), round(float(p[2]), 2)] for p, _r in sampled]
        aud_item = audit_map_full.get(st.name) or {}
        curve_entry: Dict[str, Any] = {
            "name": st.name,
            "kind": st.kind,
            "points": [[round(float(c), 2) for c in pt] for pt in st.points],
            "sampled_polyline": sampled_poly,
            "radius_start_mm": round(float(st.radius_start), 2),
            "radius_end_mm": round(float(st.radius_end), 2),
            "measured_radius_mm": aud_item.get("built_radius_mm"),
            "measured_thickness_mm": aud_item.get("measured_thickness_mm"),
            "delta_pct": aud_item.get("delta_pct"),
            "flatten_y": round(float(st.flatten_y), 3),
            "flatten_z": round(float(st.flatten_z), 3),
            "flat_top": bool(getattr(st, "flat_top", False)),
        }
        if st.kind == "plate" and "measured_width_mm" in aud_item:
            curve_entry["measured_width_mm"] = aud_item["measured_width_mm"]
        curves.append(curve_entry)
        if st.kind != "cutout" and st.points:
            endpoints.append((np.asarray(st.points[0], dtype=np.float64), float(st.radius_start), st.name))
            if st.kind != "ring" and len(st.points) >= 2:
                endpoints.append((np.asarray(st.points[-1], dtype=np.float64), float(st.radius_end), st.name))

    clusters: List[Dict[str, Any]] = []
    for pt, rad, st_name in endpoints:
        placed = False
        for cl in clusters:
            tol = max(max(rad, cl["max_r"]) * 1.5, 4.0)
            if float(np.linalg.norm(pt - cl["sum_pt"] / cl["count"])) <= tol:
                cl["sum_pt"] += pt
                cl["count"] += 1
                cl["max_r"] = max(cl["max_r"], rad)
                if st_name not in cl["curves"]:
                    cl["curves"].append(st_name)
                placed = True
                break
        if not placed:
            clusters.append({"sum_pt": pt.copy(), "count": 1, "max_r": rad, "curves": [st_name]})

    nodes: List[Dict[str, Any]] = []
    for idx, cl in enumerate(clusters):
        centroid = cl["sum_pt"] / max(cl["count"], 1)
        role = "junction" if len(cl["curves"]) >= 2 or cl["count"] >= 2 else "terminal"
        best_dist = 1e9
        px_a = np.array([float(centroid[0])], dtype=np.float32)
        py_a = np.array([float(centroid[1])], dtype=np.float32)
        pz_a = np.array([float(centroid[2])], dtype=np.float32)
        for z in spec.zones:
            if z.role in ("opening", "keep_out"):
                continue
            d_z = float(zone_sdf(px_a, py_a, pz_a, z, use_hole=False)[0])
            reach = max(float(z.radius) * 0.6, cl["max_r"] * 1.5, 4.0)
            if d_z <= reach and d_z < best_dist:
                best_dist = d_z
                role = z.role
        nodes.append(
            {
                "id": f"node_{idx}",
                "position_mm": [round(float(centroid[0]), 2), round(float(centroid[1]), 2), round(float(centroid[2]), 2)],
                "role": role,
                "degree": int(cl["count"]),
                "curves": sorted(cl["curves"]),
            }
        )

    return {
        "schema": "biotopo.skeleton.v1",
        "project_name": spec.project_name,
        "model_scale": float(getattr(spec.loads, "model_scale", 1.0)),
        "voxel_mm": round(float(voxel_mm), 3),
        "curves": curves,
        "nodes": nodes,
    }


def _compute_enclosed_cavity_volume_cm3(
    mesh: trimesh.Trimesh,
    hollow_ctx: Optional[Dict[str, Any]],
    core_efficiency: Optional[Dict[str, Any]],
    percolation_audit: Dict[str, Any],
) -> float:
    """Compute enclosed internal cavity volume [cm^3] from hollow context, split shell, or percolation audit."""
    if hollow_ctx is not None and "cavity_volume_mm3" in hollow_ctx:
        return round(max(0.0, float(hollow_ctx["cavity_volume_mm3"]) / 1000.0), 2)
    if isinstance(core_efficiency, dict) and "cavity_volume_mm3" in core_efficiency:
        return round(max(0.0, float(core_efficiency["cavity_volume_mm3"]) / 1000.0), 2)
    if mesh is not None and len(mesh.faces) > 0:
        comps = mesh.split(only_watertight=False)
        if len(comps) > 1:
            wt_comps = [c for c in comps if c.is_watertight]
            if wt_comps and mesh.is_watertight:
                c_outer = max(wt_comps, key=lambda c: abs(float(c.volume)))
                cav_mm3 = abs(float(c_outer.volume)) - abs(float(mesh.volume))
                if cav_mm3 > 1e-3:
                    return round(cav_mm3 / 1000.0, 2)
    return round(max(0.0, float(percolation_audit.get("trapped_void_volume_cm3", 0.0))), 2)


def _classify_sdf_v2_eligibility(
    work_spec: BionicSpec,
    *,
    design_scope: str,
    print_mode: str,
    orig_core_mode: str,
    orig_core_mix: List[str],
    orig_core_expansion: float,
    orig_avian_reinf: float,
    orig_epiphysis_grad: bool,
    orig_enclosed_infill: bool,
    use_arch_shell: bool,
    max_xphys: float = 0.0,
) -> Tuple[bool, float, int, Optional[str], Optional[str]]:
    """Classify whether `work_spec` can run on the low-RAM pointwise Sparse Block SDF (v2) path.

    Returns ``(eligible, lipschitz, band_voxels, reason_pl, reason_en)``.
    """
    b = work_spec.bionic
    pat = str(b.bio_pattern or "solid").strip().lower()
    patterns_mix = list(getattr(b, "bio_patterns_mix", []) or [])
    is_mix_or_auto = (pat in ("auto_supreme", "hybrid_mix")) or (len(patterns_mix) >= 2)
    porosity = float(getattr(b, "trabecular_porosity", 0.42) or 0.0)
    fw_cfg = getattr(b, "formwork", None)

    if use_arch_shell:
        return False, declare_sdf_lipschitz(pat), 2, "powłoka architektoniczna / relief", "architectural shell / relief"
    if (fw_cfg is not None and fw_cfg.enabled) or float(getattr(b, "hollow_wall_mm", 0.0) or 0.0) > 0.05 or (
        design_scope == "print_3d" and print_mode in ("hollow_shell", "formwork_fill")
    ):
        return False, 1.0, 2, "szalunek lub cienkościenna skorupa", "formwork or hollow shell"

    is_solid_slicer = (design_scope == "print_3d" and print_mode == "solid_slicer")
    b_core_fill_mat = str(getattr(b, "core_fill_material", "same") or "same").strip().lower()
    b_foam_fiber = float(getattr(b, "foam_fiber_reinforcement", 0.0) or 0.0)
    b_has_composite_core = b_core_fill_mat not in ("", "same", "none")
    core_active = (not is_solid_slicer) and (
        orig_core_mode not in ("auto", "monolithic_solid")
        or len(orig_core_mix) >= 2
        or orig_core_expansion > 0.01
        or orig_avian_reinf > 0.01
        or orig_epiphysis_grad
        or b_has_composite_core
        or b_foam_fiber > 0.01
        or (design_scope == "print_3d" and print_mode == "bionic_infill" and orig_enclosed_infill)
    )
    if core_active:
        return False, declare_sdf_lipschitz(pat), 2, "wewnętrzny rdzeń / ekspansja rdzenia", "internal core / core expansion"

    adv_active = bool(getattr(b, "murray_vascular_channels", False)) or bool(
        getattr(b, "tensegrity_dual_material", False)
    ) or any(
        float(getattr(b, attr, 0.0) or 0.0) > 0.01
        for attr in (
            "mattheck_bio_fillet",
            "multiscale_hierarchy",
            "stress_streamline_ribs",
            "organic_warp_strength",
            "bionic_fenestration",
        )
    )
    if adv_active:
        return False, declare_sdf_lipschitz(pat), 2, "zaawansowane modyfikatory organiczne", "advanced organic modifiers"

    if str(b.archetype or "") == "organic_sculpt":
        return False, declare_sdf_lipschitz(pat), 2, "rzeźbienie organiczne z maską", "organic sculpting with hard mask"

    spec_eff = apply_effective_load_direction(work_spec)
    active_modes = resolve_active_construction_modes(spec_eff)
    body_modes = _select_diverse_modes([m for m in active_modes if m != "hyper_spatial"] or ["hyper_spatial"], max_count=5)
    eff_spatial_arg = effective_spatial_freedom(spec_eff, active_modes)
    has_mode_hint = any(getattr(st, "mode_hint", None) for st in (work_spec.strokes or ()))
    if len(body_modes) >= 2 or eff_spatial_arg > 0.12 or has_mode_hint:
        return False, declare_sdf_lipschitz(pat), 2, "miks trybów / ekspansja przestrzenna", "multi-mode blend / spatial expansion"

    mode0 = body_modes[0]
    if mode0 not in ("solid_shell", "skeletal_truss", "openwork_lattice"):
        return (
            False,
            declare_sdf_lipschitz(pat),
            2,
            f"relief / rzeźbienie maską ({mode0})",
            f"relief / hard-mask sculpting ({mode0})",
        )

    if mode0 == "solid_shell":
        if (pat == "solid" and not is_mix_or_auto) or porosity < 0.05:
            if any(st.kind == "plate" and bool(getattr(st, "flat_top", False)) for st in (work_spec.strokes or ())):
                return False, 1.0, 2, "płyta flat_top (gradient 3D)", "flat_top plate (3D gradient)"
            if has_explicit_stroke_skeleton(work_spec):
                pos_st = [st for st in (work_spec.strokes or ()) if st.kind != "cutout"]
                min_flat = min(
                    (
                        min(
                            float(getattr(st, "flatten_y", 1.0) or 1.0),
                            float(getattr(st, "flatten_z", 1.0) or 1.0),
                        )
                        for st in pos_st
                    ),
                    default=1.0,
                )
                has_dish = any(float(getattr(st, "dish_depth_mm", 0.0) or 0.0) > 0.01 for st in pos_st)
                if has_dish or min_flat < 0.35:
                    return (
                        False,
                        round(1.0 / max(min_flat, 0.04), 2),
                        2,
                        "silnie spłaszczone wstęgi / profil ergonomiczny (Classic)",
                        "strongly flattened ribbons / ergonomic profile (Classic)",
                    )
                l_decl = round(max(1.85, min(2.35, 1.08 / max(min_flat, 0.45))), 2)
                band_v = max(2, int(np.ceil(l_decl)))
                return True, l_decl, band_v, None, None
            return True, 2.2, 3, None, None
        l_decl = declare_sdf_lipschitz(pat)
        if pat in _TPMS_PATTERNS:
            return False, l_decl, int(np.ceil(l_decl)), f"pole TPMS ({pat}, L={l_decl})", f"TPMS field ({pat}, L={l_decl})"
        return False, l_decl, int(np.ceil(l_decl)), f"wzór organiczny / relief ({pat})", f"organic pattern / relief ({pat})"

    if mode0 == "skeletal_truss":
        if has_explicit_stroke_skeleton(work_spec):
            return (
                False,
                1.8,
                2,
                "szkielet z pociągnięć + kratownica szkieletowa (Classic)",
                "stroke skeleton + skeletal truss (Classic)",
            )
        if float(max_xphys) > 0.72:
            return (
                False,
                2.0,
                2,
                "twarda maska mostków MES (skeletal_truss)",
                "hard FEM bridge mask (skeletal_truss)",
            )
        return True, 1.8, 2, None, None

    # openwork_lattice
    if has_explicit_stroke_skeleton(work_spec):
        l_decl = max(2.0, declare_sdf_lipschitz(pat))
        return (
            False,
            l_decl,
            max(2, int(np.ceil(l_decl))),
            "szkielet z pociągnięć + krata ażurowa (Classic)",
            "stroke skeleton + openwork lattice (Classic)",
        )
    if pat in ("octet_truss", "auxetic") and not is_mix_or_auto:
        l_decl = max(2.0, declare_sdf_lipschitz(pat))
        return True, l_decl, max(2, int(np.ceil(l_decl))), None, None
    l_decl = declare_sdf_lipschitz(pat)
    if pat in _TPMS_PATTERNS:
        return False, l_decl, int(np.ceil(l_decl)), f"pole TPMS ({pat}, L={l_decl})", f"TPMS field ({pat}, L={l_decl})"
    return False, l_decl, int(np.ceil(l_decl)), f"wzór organiczny ({pat})", f"organic pattern ({pat})"


def _build_pointwise_v2_sdf_evaluator(
    work_spec: BionicSpec,
    fem_res: Any,
    fem_dims: Tuple[int, int, int],
    bounds: Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]],
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    voxel_mm: float,
    dx: float,
    dy: float,
    dz: float,
):
    """Build a deterministic pointwise ``(N,3)->(N,)`` SDF callback for D19 Sparse Block SDF v2."""
    from scipy.ndimage import distance_transform_edt as _edt

    spec_eff = apply_effective_load_direction(work_spec)
    mat = get_effective_structural_material(spec_eff)
    fnx, fny, fnz = fem_dims
    nx, ny, nz = len(xs), len(ys), len(zs)
    (xmin, xmax), (ymin, ymax), (zmin, zmax) = bounds

    # Tiny FEM-resolution fields (typically < 100 KB total)
    xphys_3d = fem_res.xphys.reshape((fnx, fny, fnz)).astype(np.float32)
    vm_3d = fem_res.vm_stress.reshape((fnx, fny, fnz)).astype(np.float32)
    active_fem_3d = (xphys_3d > 0.20).astype(np.float32)
    vm_s_num = gaussian_filter(vm_3d * active_fem_3d, sigma=0.75)
    vm_s_den = gaussian_filter(active_fem_3d, sigma=0.75)
    vm_3d = np.where(vm_s_den > 0.05, vm_s_num / np.maximum(vm_s_den, 1e-4), vm_3d).astype(np.float32)

    fem_bounds = (getattr(fem_res, "solver_stats", None) or {}).get("fem_bounds") or compute_fem_domain_bounds(spec_eff)
    (fx0_f, fx1_f), (fy0_f, fy1_f), (fz0_f, fz1_f) = fem_bounds
    fbx_f, fby_f, fbz_f = fx1_f - fx0_f, fy1_f - fy0_f, fz1_f - fz0_f
    fem_elem_mm = max(fbx_f / max(fnx, 1), fby_f / max(fny, 1), fbz_f / max(fnz, 1))
    bx, by, bz = spec_eff.bounding_box_mm
    max_dim = max(bx, by, bz)

    fem_metrics = build_fem_metrics(spec_eff, fem_res, fnx, fny, fnz)
    load_shares = {
        c["name"]: float(c.get("load_share_pct", 0.0)) / 100.0
        for c in fem_metrics.get("ground_contacts", [])
        if c.get("name")
    }

    pattern = str(spec_eff.bionic.bio_pattern or "solid").strip().lower()
    active_modes = resolve_active_construction_modes(spec_eff)
    body_modes = _select_diverse_modes([m for m in active_modes if m != "hyper_spatial"] or ["hyper_spatial"], max_count=5)
    mode0 = body_modes[0]
    scale_mm = float(spec_eff.bionic.trabecular_scale_mm)
    porosity = float(spec_eff.bionic.trabecular_porosity)
    target_sf = float(getattr(spec_eff.optimizer, "target_safety_factor", 2.0))
    stress_limit = getattr(spec_eff.optimizer, "stress_limit_mpa", None)
    sigma_design = (
        float(stress_limit) / max(target_sf, 0.5)
        if stress_limit is not None
        else mat.allowable_mpa / max(target_sf, 0.5)
    )
    sf_scale = float(np.clip((target_sf / 2.0) ** 0.25, 0.85, 1.38))
    sf_scale_env = float(np.clip(0.88 + 0.075 * target_sf, 0.90, 1.45))
    shell_mm = max(voxel_mm * 1.45, float(spec_eff.bionic.cortical_shell_mm) * sf_scale, max_dim * 0.008)
    seam_k = max(1.4, voxel_mm * 1.25)
    boss_k = max(2.2, min(shell_mm * 1.15, max(3.0, voxel_mm * 2.5)))
    exact_booleans = bool(getattr(spec_eff.bionic, "exact_cad_booleans", True))
    clip_bbox_enabled = bool(getattr(spec_eff.bionic, "clip_to_bounding_box", False))
    clip_env = compute_clip_envelope(spec_eff) if clip_bbox_enabled else ((0.0, 0.0),) * 3
    ground_zones = get_ground_contact_zones(spec_eff)
    solid_bodies = [z for z in spec_eff.zones if z.role == "solid_body"]
    has_stroke_skel = has_explicit_stroke_skeleton(spec_eff)
    pos_strokes_all = [st for st in spec_eff.strokes if st.kind != "cutout"]
    cut_strokes_global = [st for st in spec_eff.strokes if st.kind == "cutout" and not getattr(st, "applies_to", None)]
    plate_sts_boss = [st for st in spec_eff.strokes if st.kind == "plate" and len(st.points) >= 1]
    smooth_iters_spec = shrinking_smoothing(spec_eff)
    blend_sb_k = max(1.2 * float(voxel_mm), float(spec_eff.bionic.organic_blend_radius) * 0.85)
    flair = float(np.clip(getattr(spec_eff.bionic, "bionic_flair", 0.55), 0.0, 1.0))

    # Build exact full-res FEM+EDT envelope SDF in 16-plane X-slabs (no X/Y/Z/IX/IY/IZ allocation!)
    fem_sdf_hr: Optional[np.ndarray] = None
    struct_drive_hr: Optional[np.ndarray] = None
    if not has_stroke_skel:
        ix_1d = (xs - fx0_f) / max(fbx_f, 1.0) * fnx - 0.5
        iy_1d = (ys - fy0_f) / max(fby_f, 1.0) * fny - 0.5
        iz_1d = (zs - fz0_f) / max(fbz_f, 1.0) * fnz - 0.5
        rho_hr = np.empty((nx, ny, nz), dtype=np.float32)
        vm_hr = np.empty((nx, ny, nz), dtype=np.float32)
        slab = 16
        for i0 in range(0, nx, slab):
            i1 = min(i0 + slab, nx)
            IXs, IYs, IZs = np.meshgrid(ix_1d[i0:i1], iy_1d, iz_1d, indexing="ij")
            cs = np.array([IXs, IYs, IZs], dtype=np.float32)
            del IXs, IYs, IZs
            rho_hr[i0:i1] = map_coordinates(xphys_3d, cs, order=1, mode="constant", cval=0.0)
            v_num = map_coordinates(vm_3d * active_fem_3d, cs, order=1, mode="constant", cval=0.0)
            v_den = map_coordinates(active_fem_3d, cs, order=1, mode="constant", cval=0.0)
            vm_hr[i0:i1] = np.where(
                v_den > 0.15,
                v_num / np.maximum(v_den, 1e-4),
                map_coordinates(vm_3d, cs, order=1, mode="nearest"),
            )
            del cs, v_num, v_den

        pre_sigma = float(np.clip((fem_elem_mm / max(voxel_mm, 0.35)) * 0.38, 1.25, 3.2))
        np.clip(rho_hr, 0.0, 1.0, out=rho_hr)
        rho_hr = gaussian_filter(rho_hr, sigma=pre_sigma).astype(np.float32, copy=False)
        np.maximum(vm_hr, 0.0, out=vm_hr)
        act_vm = (vm_hr > 1e-5).astype(np.float32)
        sig_vm = max(1.0, pre_sigma * 0.85)
        vm_den_s = gaussian_filter(act_vm, sigma=sig_vm)
        vm_num_s = gaussian_filter(vm_hr * act_vm, sigma=sig_vm)
        del act_vm
        vm_hr = np.where(vm_den_s > 0.03, vm_num_s / np.maximum(vm_den_s, 1e-4), vm_hr).astype(np.float32, copy=False)
        del vm_den_s, vm_num_s

        if mode0 in ("openwork_lattice", "skeletal_truss"):
            s_rat_drv = np.clip(vm_hr / max(sigma_design, 1e-3), 0.0, 2.5)
            struct_drive_hr = np.clip(np.maximum(rho_hr, 0.45 * s_rat_drv), 0.0, 1.25).astype(np.float32)
            del s_rat_drv

        iso_level = float(np.clip(0.40 - (target_sf - 2.0) * 0.025, 0.28, 0.46))
        solid_m_hr = rho_hr >= iso_level
        del rho_hr
        fem_sdf_hr = _edt(~solid_m_hr, sampling=(dx, dy, dz)).astype(np.float32)
        fem_sdf_hr -= _edt(solid_m_hr, sampling=(dx, dy, dz)).astype(np.float32)
        del solid_m_hr
        s_rat_env = np.clip(vm_hr / max(float(spec_eff.optimizer.stress_limit_mpa or (mat.allowable_mpa / max(1.0, target_sf))), 0.25), 0.0, 2.5)
        del vm_hr
        fem_sdf_hr -= (np.clip(s_rat_env - 0.65, 0.0, 2.0) * max(1.4, voxel_mm * 1.55)).astype(np.float32)
        del s_rat_env
        post_sigma = float(np.clip(1.25 * ((fem_elem_mm / max(voxel_mm, 0.4)) ** 0.25), 1.2, 2.3))
        fem_sdf_hr = gaussian_filter(fem_sdf_hr, sigma=post_sigma).astype(np.float32, copy=False)

    # Precompute spine arch specs for non-stroke brackets
    anchors = [z for z in spec_eff.zones if z.role in ("anchor", "ground_contact")]
    loads = [z for z in spec_eff.zones if z.role == "load"]
    keep_outs = [z for z in spec_eff.zones if z.role == "keep_out"]
    blend_k_env = max(3.5, float(spec_eff.bionic.cortical_shell_mm) * 3.2, max_dim * 0.025)
    min_strut_r_env = max(2.0 * voxel_mm, float(spec_eff.bionic.cortical_shell_mm) * 1.15, max_dim * 0.015, 2.5) * sf_scale_env
    spine_arches: List[Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float, float, float]] = []
    if not has_stroke_skel:
        g_vec = np.array(spec_eff.loads.gravity_dir, dtype=np.float32) * float(spec_eff.loads.gravity_g)
        w_rad = np.radians(spec_eff.loads.wind_dir_deg)
        w_vec = np.array([np.cos(w_rad), np.sin(w_rad), 0.0], dtype=np.float32) * float(spec_eff.loads.wind_kpa * 40.0)
        for anc in anchors:
            p_anc = np.array(anc.center, dtype=np.float32)
            for ld in loads:
                p_ld = np.array(ld.center, dtype=np.float32)
                span_vec = p_ld - p_anc
                span_len = float(np.linalg.norm(span_vec)) + 1e-5
                f_vec = np.array(ld.force_vector, dtype=np.float32) * float(spec_eff.loads.dynamic_factor) + g_vec * 35.0 + w_vec
                f_norm = float(np.linalg.norm(f_vec))
                f_dir = f_vec / f_norm if f_norm > 1e-3 else np.array([0.0, 0.0, -1.0], dtype=np.float32)
                ortho = f_dir - np.dot(f_dir, span_vec / span_len) * (span_vec / span_len)
                on = float(np.linalg.norm(ortho))
                ortho = ortho / on if on > 1e-3 else np.array([0.0, 0.0, 1.0], dtype=np.float32)
                load_scale = float(np.clip(1.0 + 0.08 * np.log1p(f_norm / max(mat.yield_mpa, 5.0)), 0.85, 1.45))
                r_a = max(min_strut_r_env, anc.radius * 0.56 * load_scale)
                r_l = max(min_strut_r_env, ld.radius * 0.56 * load_scale)
                arch_amp = max(7.0, (0.18 + 0.025 * min(spec_eff.loads.gravity_g, 5.0)) * span_len)
                r_c_top = max(r_a, r_l, min_strut_r_env)
                r_c_bot = max(r_a * 0.92, r_l * 0.92, min_strut_r_env)
                z_bot_floor = fz0_f + r_c_bot * 0.85
                if anc.role == "ground_contact" or (anc.axis == "z" and (anc.center[2] - anc.height * 0.5) <= (fz0_f + 0.18 * fbz_f)):
                    z_bot_floor = max(z_bot_floor, anc.center[2] - anc.height * 0.5 + r_c_bot * 0.45)
                if ld.role == "ground_contact" or (ld.axis == "z" and (ld.center[2] - ld.height * 0.5) <= (fz0_f + 0.18 * fbz_f)):
                    z_bot_floor = max(z_bot_floor, ld.center[2] - ld.height * 0.5 + r_c_bot * 0.45)
                z_top_ceil = fz1_f - r_c_top * 0.85

                def _clamp_off(off_v: np.ndarray, r_tube: float) -> np.ndarray:
                    ov = np.array(off_v, dtype=np.float32)
                    mp = 0.5 * (p_anc + p_ld)
                    ap = mp + 0.5 * ov
                    if ap[0] < fx0_f + r_tube:
                        ov[0] = 2.0 * (fx0_f + r_tube - mp[0])
                    elif ap[0] > fx1_f - r_tube:
                        ov[0] = 2.0 * (fx1_f - r_tube - mp[0])
                    if ap[1] < fy0_f + r_tube:
                        ov[1] = 2.0 * (fy0_f + r_tube - mp[1])
                    elif ap[1] > fy1_f - r_tube:
                        ov[1] = 2.0 * (fy1_f - r_tube - mp[1])
                    if ap[2] < z_bot_floor:
                        ov[2] = 2.0 * (z_bot_floor - mp[2])
                    elif ap[2] > z_top_ceil:
                        ov[2] = 2.0 * (z_top_ceil - mp[2])
                    return ov

                ot = _clamp_off(_deflect_midpoint_around_obstacles(p_anc, p_ld, -ortho * arch_amp, keep_outs), r_c_top)
                ob = _clamp_off(_deflect_midpoint_around_obstacles(p_anc, p_ld, ortho * (arch_amp * 0.9), keep_outs), r_c_bot)
                spine_arches.append((p_anc, p_ld, ot, ob, r_a, r_l, min_strut_r_env))

    # Precompute anchor flange segments for openwork_lattice
    flange_segs: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]] = None
    if mode0 == "openwork_lattice" and len(anchors) >= 2:
        anc_pts = [np.array(a.center, dtype=np.float32) for a in anchors]
        paired: set[Tuple[int, int]] = set()
        for i in range(len(anc_pts)):
            dists = sorted((float(np.linalg.norm(anc_pts[i] - anc_pts[j])), j) for j in range(len(anc_pts)) if j != i)
            for dist_ij, j in dists[:2]:
                if len(anc_pts) == 2 or dist_ij < max_dim * 0.95:
                    paired.add((min(i, j), max(i, j)))
        sa_l, sb_l, sr_l = [], [], []
        for i, j in sorted(paired):
            r_bar = max(voxel_mm * 1.45, shell_mm * 1.15, min(min(float(anchors[i].radius), float(anchors[j].radius)) * 0.55, shell_mm * 1.85))
            if not _point_hits_keepout(0.5 * (anc_pts[i] + anc_pts[j]), keep_outs, pad_mm=r_bar + 1.5):
                sa_l.append(anc_pts[i])
                sb_l.append(anc_pts[j])
                sr_l.append(float(r_bar))
        if sa_l:
            flange_segs = (np.asarray(sa_l, dtype=np.float32), np.asarray(sb_l, dtype=np.float32), np.asarray(sr_l, dtype=np.float32))

    # Precompute deterministic sr_ref for octet_truss (so eff_scale matches Classic & is batch-invariant)
    min_strut_r_lat = max(voxel_mm * 1.2, 1.05)
    base_strut_r_lat = max(min_strut_r_lat, min(shell_mm * 0.88, max_dim * 0.025) * (1.12 - porosity * 0.45) * sf_scale)
    octet_sr_ref = float(base_strut_r_lat * (0.74 + 0.56 * 0.5))
    if mode0 == "openwork_lattice" and pattern == "octet_truss":
        if struct_drive_hr is not None:
            octet_sr_ref = float(np.median(base_strut_r_lat * (0.74 + 0.56 * struct_drive_hr)))
        else:
            s_rat_f = np.clip(vm_3d / max(sigma_design, 1e-3), 0.0, 2.5)
            drv_f = np.clip(np.maximum(xphys_3d, 0.45 * s_rat_f), 0.0, 1.25)
            octet_sr_ref = float(np.median(base_strut_r_lat * (0.74 + 0.56 * drv_f)))

    boss_zones: List[FunctionalZone] = []
    for z in spec_eff.zones:
        if z.role in ("anchor", "load"):
            if z.role == "anchor" and getattr(z, "add_solid_boss", None) is False:
                continue
            if z.role == "load":
                flag = getattr(z, "add_solid_boss", None)
                if flag is False:
                    continue
                if flag is None and plate_sts_boss and float(getattr(z, "hole_radius", 0.0)) <= 0.0:
                    cx_a = np.array([float(z.center[0])], dtype=np.float32)
                    cy_a = np.array([float(z.center[1])], dtype=np.float32)
                    cz_a = np.array([float(z.center[2])], dtype=np.float32)
                    z_reach = max(float(z.radius), float(z.height) * 0.5, 1.0)
                    if any(float(_stroke_sdf_single(cx_a, cy_a, cz_a, pst)[0]) <= z_reach + 1.5 for pst in plate_sts_boss):
                        continue
            boss_zones.append(z)

    border_eps_lip = np.float32(0.5 * min(dx, dy, dz))
    x0_b, x1_b = np.float32(xs[0]), np.float32(xs[-1])
    y0_b, y1_b = np.float32(ys[0]), np.float32(ys[-1])
    z0_b, z1_b = np.float32(zs[0]), np.float32(zs[-1])

    def _sample_fem_drive(px: np.ndarray, py: np.ndarray, pz: np.ndarray) -> np.ndarray:
        if struct_drive_hr is not None:
            hr_pts = np.vstack((
                (px - x0_b) / max(dx, 1e-5),
                (py - y0_b) / max(dy, 1e-5),
                (pz - z0_b) / max(dz, 1e-5),
            ))
            return map_coordinates(struct_drive_hr, hr_pts, order=1, mode="nearest").astype(np.float32)
        ix = (px - fx0_f) / max(fbx_f, 1.0) * fnx - 0.5
        iy = (py - fy0_f) / max(fby_f, 1.0) * fny - 0.5
        iz = (pz - fz0_f) / max(fbz_f, 1.0) * fnz - 0.5
        c_pts = np.vstack((ix, iy, iz))
        rho = map_coordinates(xphys_3d, c_pts, order=1, mode="constant", cval=0.0).astype(np.float32)
        v_num = map_coordinates(vm_3d * active_fem_3d, c_pts, order=1, mode="constant", cval=0.0)
        v_den = map_coordinates(active_fem_3d, c_pts, order=1, mode="constant", cval=0.0)
        vm = np.where(
            v_den > 0.15,
            v_num / np.maximum(v_den, 1e-4),
            map_coordinates(vm_3d, c_pts, order=1, mode="nearest"),
        ).astype(np.float32)
        sr = np.clip(vm / max(sigma_design, 1e-3), 0.0, 2.5)
        return np.clip(np.maximum(rho, 0.45 * sr), 0.0, 1.25).astype(np.float32)

    def _eval_envelope(px: np.ndarray, py: np.ndarray, pz: np.ndarray, struct_drive: np.ndarray) -> np.ndarray:
        if has_stroke_skel:
            stroke_blend_k = joint_blend(spec_eff, voxel_mm)
            targeted_cuts = [st for st in spec_eff.strokes if st.kind == "cutout" and getattr(st, "applies_to", None)]
            env = (
                evaluate_strokes_sdf(
                    px, py, pz, pos_strokes_all + targeted_cuts, blend_k=stroke_blend_k, allow_dish=False,
                    voxel_mm=voxel_mm, smoothing_iterations=smooth_iters_spec,
                )
                if pos_strokes_all
                else np.full(px.shape, 1e6, dtype=np.float32)
            )
            for sb in solid_bodies:
                if _is_exact_thickness_solid_body(sb):
                    env = np.minimum(env, zone_sdf(px, py, pz, sb, use_hole=False))
                else:
                    env = _smooth_union(env, bionic_solid_body_sdf(px, py, pz, sb, spec_eff), k=stroke_blend_k)
            zone_k = max(1.4, min(stroke_blend_k, 2.8))
            plate_strokes_sk = [st for st in pos_strokes_all if st.kind == "plate"]
            for zn in spec_eff.zones:
                if zn.role in ("anchor", "ground_contact") or (zn.role == "load" and _load_zone_adds_boss(zn, plate_strokes_sk)):
                    env = _smooth_union(env, zone_sdf(px, py, pz, zn, use_hole=False), k=zone_k)
            if ground_zones:
                gp_d, zg = build_ground_contact_pads_sdf(px, py, pz, spec_eff, voxel_mm, load_shares=load_shares)
                env = _smooth_union(env, gp_d, k=max(1.5, min(stroke_blend_k * 0.55, voxel_mm * 1.35)))
                if zg is not None:
                    env = np.maximum(env, np.float32(zg) - pz)
            for cst in cut_strokes_global:
                env = np.maximum(env, -_stroke_sdf_single(px, py, pz, cst))
            for ko in keep_outs:
                env = np.maximum(env, -zone_sdf(px, py, pz, ko, use_hole=False))
            return env.astype(np.float32)

        assert fem_sdf_hr is not None
        hr_pts = np.vstack((
            (px - x0_b) / max(dx, 1e-5),
            (py - y0_b) / max(dy, 1e-5),
            (pz - z0_b) / max(dz, 1e-5),
        ))
        env = map_coordinates(fem_sdf_hr, hr_pts, order=1, mode="nearest").astype(np.float32)
        if spine_arches:
            sp_d = np.full(px.shape, 1e6, dtype=np.float32)
            for p_anc, p_ld, ot, ob, r_a, r_l, msr in spine_arches:
                st_t = _capsule_arch_sdf(px, py, pz, p_anc, p_ld, ot, r_a, r_l, msr)
                st_b = _capsule_arch_sdf(px, py, pz, p_anc, p_ld, ob, r_a * 0.92, r_l * 0.92, msr)
                sp_d = _smooth_union(sp_d, _smooth_union(st_t, st_b, k=blend_k_env), k=blend_k_env)
            env = _smooth_union(env, sp_d, k=max(3.5, voxel_mm * 3.0))
        for sb in solid_bodies:
            if _is_exact_thickness_solid_body(sb):
                env = np.minimum(env, zone_sdf(px, py, pz, sb, use_hole=False))
            else:
                env = _smooth_union(env, bionic_solid_body_sdf(px, py, pz, sb, spec_eff), k=blend_sb_k)
        if pos_strokes_all:
            env = _smooth_union(
                env,
                evaluate_strokes_sdf(px, py, pz, pos_strokes_all, blend_k=blend_sb_k, voxel_mm=voxel_mm, smoothing_iterations=smooth_iters_spec),
                k=blend_sb_k,
            )
        for cst in cut_strokes_global:
            env = np.maximum(env, -_stroke_sdf_single(px, py, pz, cst))
        for ko in keep_outs:
            cz = ko.model_copy(
                update={
                    "radius": ko.radius + max(min_strut_r_env * 1.4, 4.5),
                    "height": min(ko.height * 0.75, max_dim * 0.6),
                }
            )
            near_e = np.maximum(zone_sdf(px, py, pz, cz, use_hole=False), env - 10.0)
            env = _smooth_union(env, near_e, k=blend_k_env * 0.65)
        if ground_zones:
            gp_d, zg = build_ground_contact_pads_sdf(px, py, pz, spec_eff, voxel_mm, load_shares=load_shares)
            env = _smooth_union(env, gp_d, k=max(1.5, min(blend_sb_k * 0.55, voxel_mm * 1.35)))
            if zg is not None:
                env = np.maximum(env, np.float32(zg) - pz)
        return env.astype(np.float32)

    def fine_eval_fn(pts: np.ndarray) -> np.ndarray:
        p32 = np.asarray(pts, dtype=np.float32)
        px, py, pz = p32[:, 0], p32[:, 1], p32[:, 2]
        if px.size == 0:
            return np.empty(0, dtype=np.float32)

        struct_drive = _sample_fem_drive(px, py, pz)
        env = _eval_envelope(px, py, pz, struct_drive)

        if mode0 == "skeletal_truss":
            sdf = build_skeletal_truss_sdf(
                spec_eff, px, py, pz, voxel_mm, rho_fem=struct_drive, strut_scale=0.98 * sf_scale, chords_only=False
            )
        elif mode0 == "openwork_lattice":
            strut_r_pt = (base_strut_r_lat * (0.74 + 0.56 * struct_drive)).astype(np.float32)
            if pattern == "octet_truss":
                lattice = _octet_truss_sdf(px, py, pz, scale_mm, voxel_mm, max_dim, strut_r_pt, sr_ref=octet_sr_ref)
            else:
                lattice = _open_auxetic_sdf(px, py, pz, scale_mm, voxel_mm, max_dim, strut_r_pt, porosity=porosity, rho_fem=struct_drive)
            for bz_z in spec_eff.zones:
                if bz_z.role in ("anchor", "ground_contact", "load"):
                    bd = zone_sdf(px, py, pz, bz_z, use_hole=False)
                    lattice = lattice + np.maximum(0.0, 0.8 - bd) * 1.5
            smooth_clip_k = max(2.2, voxel_mm * 2.0, shell_mm * 0.85)
            lattice_body = _smooth_intersect(env, lattice, k=smooth_clip_k)
            rim_chords = build_skeletal_truss_sdf(
                spec_eff, px, py, pz, voxel_mm, rho_fem=None, strut_scale=0.72 * sf_scale, chords_only=True
            )
            rim_bounded = np.maximum(rim_chords, env - shell_mm * 1.2)
            if flange_segs is not None:
                sa, sb_s, sr = flange_segs
                flange_d = gpu_capsule_sdf_field(p32, sa, sb_s, sr)[0].astype(np.float32)
                cx_d, hx_d = 0.5 * (fx0_f + fx1_f), 0.5 * (fx1_f - fx0_f)
                cy_d, hy_d = 0.5 * (fy0_f + fy1_f), 0.5 * (fy1_f - fy0_f)
                cz_d, hz_d = 0.5 * (fz0_f + fz1_f), 0.5 * (fz1_f - fz0_f)
                dbox = np.maximum(np.maximum(np.abs(px - cx_d) - hx_d, np.abs(py - cy_d) - hy_d), np.abs(pz - cz_d) - hz_d)
                flange_d = np.maximum(flange_d, dbox)
                for ko in keep_outs:
                    flange_d = np.maximum(flange_d, -zone_sdf(px, py, pz, ko, use_hole=False))
                rim_bounded = np.minimum(rim_bounded, flange_d)
            sdf = _smooth_union(lattice_body, rim_bounded, k=max(2.2, shell_mm * 1.05))
        else:
            sdf = env

        for bz_z in boss_zones:
            sdf = _smooth_union(sdf, zone_sdf(px, py, pz, bz_z, use_hole=False), k=boss_k)

        if ground_zones:
            gp_d, zg = build_ground_contact_pads_sdf(px, py, pz, spec_eff, voxel_mm, load_shares=load_shares)
            if zg is not None:
                sdf = _smooth_union(sdf, gp_d, k=max(1.4, min(seam_k, voxel_mm * 1.25)))
                sdf = np.maximum(sdf, np.float32(zg) - pz)

        cut_smooth_k = min(max(1.1, float(voxel_mm) * 1.05), 2.4)
        for cst in cut_strokes_global:
            sdf = _smooth_subtract(_stroke_sdf_single(px, py, pz, cst), sdf, k=cut_smooth_k)

        if not exact_booleans:
            for z in spec_eff.zones:
                if z.role in ("anchor", "ground_contact", "load") and z.shape == "cylinder" and 0.2 < z.hole_radius < z.radius - 0.5:
                    hole_d = zone_sdf(px, py, pz, z.model_copy(update={"height": z.height + 16.0}), use_hole=True)
                    sdf = np.maximum(sdf, -hole_d)
        sdf = _apply_keep_out_sdf(spec_eff, sdf, px, py, pz, voxel_mm, exact_booleans=exact_booleans, force_full_cut=False)

        bbox_d = None
        if clip_bbox_enabled:
            (cx0, cx1), (cy0, cy1), (cz0, cz1) = clip_env
            bbox_d = np.maximum.reduce([
                np.abs(px - np.float32(0.5 * (cx0 + cx1))) - np.float32(0.5 * (cx1 - cx0)),
                np.abs(py - np.float32(0.5 * (cy0 + cy1))) - np.float32(0.5 * (cy1 - cy0)),
                np.abs(pz - np.float32(0.5 * (cz0 + cz1))) - np.float32(0.5 * (cz1 - cz0)),
            ]).astype(np.float32)
            sdf = np.maximum(sdf, bbox_d)
        if keep_outs:
            sdf = _apply_keep_out_sdf(spec_eff, sdf, px, py, pz, voxel_mm, exact_booleans=exact_booleans, force_full_cut=False)
        if clip_bbox_enabled:
            sdf = _apply_support_and_load_pads_sdf(spec_eff, sdf, px, py, pz, voxel_mm, bbox_sdf=bbox_d)

        # 1-Lipschitz positive boundary seal so Sparse Block SDF stays watertight without slope spikes
        d_wall = np.minimum.reduce([px - x0_b, x1_b - px, py - y0_b, y1_b - py, pz - z0_b, z1_b - pz])
        sdf = np.maximum(sdf, border_eps_lip - d_wall)
        return sdf.astype(np.float32)

    def _env_eval_fn(pts: np.ndarray) -> np.ndarray:
        p32 = np.asarray(pts, dtype=np.float32)
        if p32.size == 0:
            return np.empty(0, dtype=np.float32)
        px, py, pz = p32[:, 0], p32[:, 1], p32[:, 2]
        return _eval_envelope(px, py, pz, _sample_fem_drive(px, py, pz))

    fine_eval_fn.eval_envelope = _env_eval_fn  # type: ignore[attr-defined]

    return fine_eval_fn, fem_metrics, vm_3d, fem_bounds, fnx, fny, fnz


def _back_on_surface(v: np.ndarray, field: np.ndarray, origin: Sequence[float], step: Sequence[float]) -> np.ndarray:
    """Points that smoothing has carried off, on the surface of the distance field again: the triangles stay even, the form is the drawn one."""
    o, h = np.asarray(origin, float), np.asarray(step, float)
    at = lambda q: map_coordinates(field, ((q - o) / h).T, order=1, mode="nearest").astype(float)  # noqa: E731
    out = v.copy()
    for _ in range(4):
        d = at(out)
        g = np.stack([at(out + 0.6 * h[c] * np.eye(3)[c]) - at(out - 0.6 * h[c] * np.eye(3)[c]) for c in range(3)], 1) / (1.2 * h)
        size = np.maximum((g * g).sum(1), 0.05)
        go = -(d / size)[:, None] * g
        far = np.linalg.norm(go, axis=1, keepdims=True)
        out += go * np.minimum(1.0, 0.5 * float(h.min()) / np.maximum(far, 1e-9))
    lost = np.linalg.norm(out - v, axis=1) > 1.5 * float(h.max())
    out[lost] = v[lost]
    return out


def generate_bionic_mesh(
    spec: BionicSpec,
    output_dir: Path,
    cached_fem: Optional[Tuple[Any, int, int, int]] = None,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """
    Stage 3 Generator: Tight-AABB High-Res SDF + Taubin Smoothing + Exact manifold3d B-Rep Finish.
    Supports reusing cached Stage 2 FEM results when only Stage 3 geometry parameters changed.
    """
    t0 = time.perf_counter()
    output_dir.mkdir(parents=True, exist_ok=True)

    work_spec = spec.model_copy(deep=True)
    scale_model_thickening_report: Optional[Dict[str, Any]] = None
    if bool(getattr(work_spec.bionic, "scale_model_mode", False)):
        sm_nozzle_mm, base_min_wall_mm = _compute_target_min_wall_mm(work_spec)
        wp = getattr(work_spec.bionic, "wall_perimeters", None)
        if wp is not None and getattr(work_spec.bionic, "min_wall_mm", None) is None:
            min_wall_mm = max(base_min_wall_mm, compute_wall_from_perimeters(sm_nozzle_mm, int(wp)))
        else:
            min_wall_mm = base_min_wall_mm
        model_scale = max(1.0, float(getattr(work_spec.loads, "model_scale", 1.0)))
        thickened_items: List[Dict[str, Any]] = []
        new_strokes: List[OrganicStroke] = []
        for st in work_spec.strokes:
            explicit = {k: float(getattr(st, k)) for k in ("width_start", "width_end", "thickness_start", "thickness_end")
                        if getattr(st, k) is not None} if st.kind in ("plate", "spine") else {}
            for field_name in ("thickness", "width"):               # explicit numbers rule, not radius x flatten
                low = {k: v for k, v in explicit.items() if k.startswith(field_name) and v < min_wall_mm - 1e-4}
                if low:
                    thin = min(low.values())
                    st = st.model_copy(update={k: min_wall_mm for k in low})
                    thickened_items.append({
                        "name": st.name, "kind": st.kind, "field": field_name, "original_thickness_mm": round(thin, 3),
                        "thickened_to_mm": round(min_wall_mm, 3), "delta_model_mm": round(min_wall_mm - thin, 3),
                        "delta_full_scale_mm": round((min_wall_mm - thin) * model_scale, 2),
                        "delta_full_scale_m": round((min_wall_mm - thin) * model_scale / 1000.0, 4),
                    })
            if any(k.startswith("thickness") for k in explicit):
                pass
            elif st.kind == "plate":
                fz = max(0.04, float(st.flatten_z))
                r_min = min(float(st.radius_start), float(st.radius_end))
                cur_thick_mm = 2.0 * r_min * fz
                if cur_thick_mm < min_wall_mm - 1e-4:
                    req_fz = min_wall_mm / max(2.0 * r_min, 1e-4)
                    if req_fz <= 1.0:
                        st = st.model_copy(update={"flatten_z": round(req_fz, 4)})
                    else:
                        req_r = min_wall_mm / max(2.0 * fz, 1e-4)
                        st = st.model_copy(
                            update={
                                "radius_start": max(float(st.radius_start), req_r),
                                "radius_end": max(float(st.radius_end), req_r),
                            }
                        )
                    delta_model_mm = min_wall_mm - cur_thick_mm
                    delta_full_mm = delta_model_mm * model_scale
                    thickened_items.append(
                        {
                            "name": st.name,
                            "kind": "plate",
                            "original_thickness_mm": round(cur_thick_mm, 3),
                            "thickened_to_mm": round(min_wall_mm, 3),
                            "delta_model_mm": round(delta_model_mm, 3),
                            "delta_full_scale_mm": round(delta_full_mm, 2),
                            "delta_full_scale_m": round(delta_full_mm / 1000.0, 4),
                        }
                    )
            elif st.kind == "spine":
                r_min = min(float(st.radius_start), float(st.radius_end))
                cur_diam_mm = 2.0 * r_min
                if cur_diam_mm < min_wall_mm - 1e-4:
                    target_r = min_wall_mm * 0.5
                    st = st.model_copy(
                        update={
                            "radius_start": max(float(st.radius_start), target_r),
                            "radius_end": max(float(st.radius_end), target_r),
                        }
                    )
                    delta_model_mm = min_wall_mm - cur_diam_mm
                    delta_full_mm = delta_model_mm * model_scale
                    thickened_items.append(
                        {
                            "name": st.name,
                            "kind": "spine",
                            "original_thickness_mm": round(cur_diam_mm, 3),
                            "thickened_to_mm": round(min_wall_mm, 3),
                            "delta_model_mm": round(delta_model_mm, 3),
                            "delta_full_scale_mm": round(delta_full_mm, 2),
                            "delta_full_scale_m": round(delta_full_mm / 1000.0, 4),
                        }
                    )
            new_strokes.append(st)
        work_spec.strokes = new_strokes
        scale_model_thickening_report = {
            "enabled": True,
            "model_scale": round(model_scale, 2),
            "nozzle_mm": sm_nozzle_mm,
            "min_wall_mm": round(min_wall_mm, 2),
            "thickened_count": len(thickened_items),
            "strokes": thickened_items,
        }

    design_scope = str(getattr(work_spec.bionic, "design_scope", "conceptual") or "conceptual")
    print_mode = str(getattr(work_spec.bionic, "print_structure_mode", "auto") or "auto")
    orig_core_mode = str(getattr(work_spec.bionic, "internal_core_mode", "auto") or "auto")
    orig_core_mix = list(getattr(work_spec.bionic, "internal_core_modes_mix", []) or [])
    orig_construction_mode = str(work_spec.bionic.construction_mode)
    orig_infill_pattern = str(work_spec.bionic.bio_pattern)
    orig_infill_mix = list(getattr(work_spec.bionic, "bio_patterns_mix", []) or [])
    orig_porosity = float(getattr(work_spec.bionic, "trabecular_porosity", 0.42))
    orig_enclosed_infill = bool(getattr(work_spec.bionic, "enclosed_infill_shell", True))

    if getattr(work_spec.bionic, "wall_perimeters", None):
        eff_print_wall_mm = compute_wall_from_perimeters(
            work_spec.bionic.nozzle_mm, int(work_spec.bionic.wall_perimeters)
        )
    elif float(getattr(work_spec.bionic, "hollow_wall_mm", 0.0)) > 0.05:
        eff_print_wall_mm = float(work_spec.bionic.hollow_wall_mm)
    elif float(getattr(work_spec.bionic, "cortical_shell_mm", 0.0)) > 0.05:
        eff_print_wall_mm = float(work_spec.bionic.cortical_shell_mm)
    else:
        eff_print_wall_mm = max(1.2, float(work_spec.bionic.nozzle_mm) * 3.0)

    from biotopo.print3d.reality_bridge import resolve_active_reality_calibration

    rc_cal = resolve_active_reality_calibration(work_spec)
    if rc_cal.get("active") and abs(float(rc_cal.get("calibrated_wall_offset_mm", 0.0))) > 1e-4:
        eff_print_wall_mm = max(0.4, eff_print_wall_mm + float(rc_cal["calibrated_wall_offset_mm"]))

    if design_scope == "conceptual" and orig_core_mode != "auto" and not bool(getattr(work_spec.bionic.formwork, "enabled", False)):
        if orig_core_mode == "monolithic_solid":
            work_spec.bionic.construction_mode = "solid_shell"
            work_spec.bionic.construction_modes_mix = []
            work_spec.bionic.bio_pattern = "solid"
            work_spec.bionic.bio_patterns_mix = []
            work_spec.bionic.trabecular_porosity = 0.0
            work_spec.bionic.hollow_wall_mm = 0.0
            work_spec.bionic.formwork.enabled = False
        elif orig_construction_mode == "solid_shell":
            work_spec.bionic.construction_mode = "solid_shell"
            work_spec.bionic.construction_modes_mix = []
            work_spec.bionic.bio_pattern = "solid"
            work_spec.bionic.bio_patterns_mix = []
            work_spec.bionic.trabecular_porosity = 0.0
            work_spec.bionic.hollow_wall_mm = 0.0
            work_spec.bionic.formwork.enabled = False

    if design_scope == "print_3d" and print_mode != "auto":
        if print_mode == "solid_slicer":
            work_spec.bionic.construction_mode = "solid_shell"
            work_spec.bionic.construction_modes_mix = []
            work_spec.bionic.bio_pattern = "solid"
            work_spec.bionic.bio_patterns_mix = []
            work_spec.bionic.trabecular_porosity = 0.0
            work_spec.bionic.hollow_wall_mm = 0.0
            work_spec.bionic.formwork.enabled = False
        elif print_mode == "hollow_shell":
            work_spec.bionic.construction_mode = "solid_shell"
            work_spec.bionic.construction_modes_mix = []
            work_spec.bionic.bio_pattern = "solid"
            work_spec.bionic.bio_patterns_mix = []
            work_spec.bionic.trabecular_porosity = 0.0
            work_spec.bionic.hollow_wall_mm = 0.0
            work_spec.bionic.formwork.enabled = False
        elif print_mode == "bionic_infill":
            if orig_enclosed_infill:
                work_spec.bionic.construction_mode = "solid_shell"
                work_spec.bionic.construction_modes_mix = []
                work_spec.bionic.bio_pattern = "solid"
                work_spec.bionic.bio_patterns_mix = []
                work_spec.bionic.trabecular_porosity = 0.0
                work_spec.bionic.hollow_wall_mm = 0.0
                work_spec.bionic.formwork.enabled = False
            else:
                if work_spec.bionic.construction_mode == "solid_shell":
                    work_spec.bionic.construction_mode = "openwork_lattice"
                if orig_core_mode != "auto":
                    open_map = {
                        "trabecular_bone": "trabecular_bone",
                        "tpms_minimal": orig_infill_pattern if orig_infill_pattern in ("gyroid", "schwarz_p", "schwarz_d") else "gyroid",
                        "cellular_spinodoid": "voronoi_truss" if orig_infill_pattern == "voronoi_truss" else "spinodoid",
                        "avian_pneumatic": "bamboo_nodes",
                        "micro_truss": "auxetic" if orig_infill_pattern == "auxetic" else "voronoi_truss",
                        "fgm_field": "trabecular_bone",
                        "fractal_vascular": "trabecular_bone",
                    }
                    work_spec.bionic.bio_pattern = open_map.get(orig_core_mode, work_spec.bionic.bio_pattern)
                if work_spec.bionic.bio_pattern == "solid":
                    work_spec.bionic.bio_pattern = "voronoi_truss"
                work_spec.bionic.cortical_shell_mm = max(
                    float(work_spec.bionic.cortical_shell_mm),
                    float(work_spec.bionic.nozzle_mm) * 2.5,
                )
                work_spec.bionic.formwork.enabled = False
        elif print_mode == "formwork_fill":
            work_spec.bionic.formwork.enabled = True
            work_spec.bionic.construction_mode = "solid_shell"
            work_spec.bionic.construction_modes_mix = []
            work_spec.bionic.bio_pattern = "solid"
            work_spec.bionic.bio_patterns_mix = []
            work_spec.bionic.hollow_wall_mm = 0.0

    if cached_fem is None:
        fem_res, fem_dims = run_fem_analysis_and_optimization(work_spec)
        cached_fem = (fem_res, *fem_dims)
    else:
        fem_res = cached_fem[0]
        fem_dims = (cached_fem[1], cached_fem[2], cached_fem[3])

    xphys_3d = fem_res.xphys.reshape(fem_dims).astype(np.float32)
    bounds = compute_tight_active_bounds(work_spec, xphys_3d)
    from biotopo.engine import thin_skin

    whole_spec, skins = work_spec, thin_skin.thin_sheets(spec)       # sheets thinner than this grid can draw: the body is made another way below
    if skins:
        work_spec = thin_skin.stand_in(work_spec)
    orig_core_expansion = float(np.clip(getattr(work_spec.bionic, "internal_core_expansion", 0.0) or 0.0, 0.0, 1.0))
    orig_core_exp_mode = str(getattr(work_spec.bionic, "core_expansion_mode", "stress_adaptive") or "stress_adaptive")
    orig_avian_reinf = float(np.clip(getattr(work_spec.bionic, "avian_core_reinforcement", 0.0) or 0.0, 0.0, 1.0))
    orig_epiphysis_grad = bool(getattr(work_spec.bionic, "epiphysis_diaphysis_gradient", False))
    orig_aniso_bending = bool(getattr(work_spec.bionic, "anisotropic_bending_expansion", False))
    if orig_core_expansion > 0.01 and orig_core_mode != "monolithic_solid":
        init_min_ext = max(
            min(bounds[0][1] - bounds[0][0], bounds[1][1] - bounds[1][0], bounds[2][1] - bounds[2][0]),
            10.0,
        )
        aniso_pad_mult = 1.55 if orig_aniso_bending else 1.0
        exp_pad = float(np.clip(init_min_ext * 0.095, 2.2, 18.0)) * orig_core_expansion * 1.38 * aniso_pad_mult + 4.0
        bounds = (
            (bounds[0][0] - exp_pad, bounds[0][1] + exp_pad),
            (bounds[1][0] - exp_pad, bounds[1][1] + exp_pad),
            (bounds[2][0] - exp_pad, bounds[2][1] + exp_pad),
        )
    fw_cfg = getattr(work_spec.bionic, "formwork", None)
    if fw_cfg is not None and fw_cfg.enabled:
        if fw_cfg.mode in MOLD_BUILDER_MODES:
            fw_pad = float(fw_cfg.mold_wall_mm) + 6.0
        elif fw_cfg.dimension_reference == "inner":
            fw_pad = float(fw_cfg.wall_mm) + 6.0
        else:
            fw_pad = 0.0
        if fw_pad > 0.0:
            bounds = (
                (bounds[0][0] - fw_pad, bounds[0][1] + fw_pad),
                (bounds[1][0] - fw_pad, bounds[1][1] + fw_pad),
                (bounds[2][0] - fw_pad, bounds[2][1] + fw_pad),
            )
    (xmin, xmax), (ymin, ymax), (zmin, zmax) = bounds
    extents = (xmax - xmin, ymax - ymin, zmax - zmin)

    nx, ny, nz, voxel_mm = get_grid_resolution(work_spec, extents=extents)
    voxel_wanted, room = voxel_mm, memory_room.most_cells()
    if nx * ny * nz > room:                                          # a coarser body and a word about it instead of a program that the system kills
        voxel_mm *= (nx * ny * nz / room) ** (1.0 / 3.0)
        nx, ny, nz = (max(16, int(round(e / voxel_mm))) for e in extents)
    xs = np.linspace(xmin, xmax, nx, dtype=np.float32)
    ys = np.linspace(ymin, ymax, ny, dtype=np.float32)
    zs = np.linspace(zmin, zmax, nz, dtype=np.float32)
    dx = float(xs[1] - xs[0])
    dy = float(ys[1] - ys[0])
    dz = float(zs[1] - zs[0])

    is_arch = is_architectural_or_room_spec(work_spec)
    has_room_cavs = any(z.role == "room_cavity" for z in work_spec.zones)
    has_structural_zones = any(z.role in ("anchor", "ground_contact", "load") for z in work_spec.zones)
    use_arch_shell = is_arch and (has_room_cavs or (not has_explicit_stroke_skeleton(work_spec) and not has_structural_zones))

    engine_requested = "v2" if str(getattr(spec, "engine", "classic") or "classic").strip().lower() == "v2" else "classic"
    engine_sdf_used = "classic"
    engine_sdf_path = "dense"
    engine_sdf_fallback_reason: Optional[str] = None
    engine_sdf_fallback_reason_en: Optional[str] = None
    engine_sdf_lipschitz: Optional[float] = None
    engine_sdf_guard: Optional[Dict[str, Any]] = None
    engine_sdf_guard_time_s: Optional[float] = None
    v2_mesh_ready = False
    true_field: Optional[np.ndarray] = None                          # kept until the smoothing when the surface has to come back to it
    v2_vm_3d: Optional[np.ndarray] = None
    v2_fem_bounds: Optional[Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]] = None
    v2_fem_dims: Optional[Tuple[int, int, int]] = None
    verts = None
    faces = None
    vm_highres: Optional[np.ndarray] = None
    sdf_extra_meta: Dict[str, Any] = {}
    vascular_report: Optional[Dict[str, Any]] = None
    tensegrity_report: Optional[Dict[str, Any]] = None
    fw_ctx: Optional[Dict[str, Any]] = None
    hollow_ctx: Optional[Dict[str, Any]] = None
    exact_sdf_for_mold: Optional[np.ndarray] = None
    drain_pts_for_brep: List[Tuple[Tuple[float, float, float], str]] = []
    effective_core_mode = orig_core_mode
    core_efficiency: Optional[Dict[str, Any]] = None
    streamlines_traced = 0
    fenestration_applied = False
    _fen_reason = None
    b_bio_fillet = float(np.clip(getattr(work_spec.bionic, "mattheck_bio_fillet", 0.0) or 0.0, 0.0, 1.0))
    b_multiscale = float(np.clip(getattr(work_spec.bionic, "multiscale_hierarchy", 0.0) or 0.0, 0.0, 1.0))
    b_streamlines = float(np.clip(getattr(work_spec.bionic, "stress_streamline_ribs", 0.0) or 0.0, 0.0, 1.0))
    b_org_warp = float(np.clip(getattr(work_spec.bionic, "organic_warp_strength", 0.0) or 0.0, 0.0, 1.0))
    b_fenestration = float(np.clip(getattr(work_spec.bionic, "bionic_fenestration", 0.0) or 0.0, 0.0, 1.0))
    b_tensegrity = bool(getattr(work_spec.bionic, "tensegrity_dual_material", False))
    b_core_fill_mat = str(getattr(work_spec.bionic, "core_fill_material", "same") or "same").strip().lower()
    b_foam_fiber = float(np.clip(getattr(work_spec.bionic, "foam_fiber_reinforcement", 0.0) or 0.0, 0.0, 1.0))
    arch_wall_mm = 2.4
    arch_openings: Optional[List[FunctionalZone]] = None
    arch_floor_z: Optional[float] = None

    if engine_requested == "v2" and work_spec.optimizer.method == "force_form":
        engine_sdf_fallback_reason, engine_sdf_fallback_reason_en = "forma z sił ma własną drogę", "the form from forces has its own road"
    elif engine_requested == "v2":
        max_xphys_val = float(np.max(xphys_3d)) if xphys_3d.size > 0 else 0.0
        eligible, decl_l, band_v, r_pl, r_en = _classify_sdf_v2_eligibility(
            work_spec,
            design_scope=design_scope,
            print_mode=print_mode,
            orig_core_mode=orig_core_mode,
            orig_core_mix=orig_core_mix,
            orig_core_expansion=orig_core_expansion,
            orig_avian_reinf=orig_avian_reinf,
            orig_epiphysis_grad=orig_epiphysis_grad,
            orig_enclosed_infill=orig_enclosed_infill,
            use_arch_shell=use_arch_shell,
            max_xphys=max_xphys_val,
        )
        engine_sdf_lipschitz = decl_l
        if not eligible:
            logger.warning("Engine v2 SDF fallback to Classic: %s", r_pl)
            engine_sdf_fallback_reason = r_pl
            engine_sdf_fallback_reason_en = r_en
        else:
            try:
                fine_eval_fn, v2_fem_metrics, v2_vm_3d, v2_fem_bounds, v2_fnx, v2_fny, v2_fnz = (
                    _build_pointwise_v2_sdf_evaluator(
                        work_spec, fem_res, fem_dims, bounds, xs, ys, zs, voxel_mm, dx, dy, dz
                    )
                )
                v2_fem_dims = (v2_fnx, v2_fny, v2_fnz)
                t_v2_sdf = time.perf_counter()
                v_cand, f_cand, sdf_v2_info = extract_sdf_mesh(
                    fine_eval_fn,
                    xs,
                    ys,
                    zs,
                    use_sparse=True,
                    lipschitz=decl_l,
                    band_voxels=band_v,
                    chunk_blocks=4,
                    guard=True,
                    early_abort=True,
                    skip_dense_on_fallback=True,
                )
                engine_sdf_guard_time_s = round(time.perf_counter() - t_v2_sdf, 3)
                engine_sdf_path = str(sdf_v2_info.get("path") or "dense")
                engine_sdf_guard = sdf_v2_info.get("guard")
                if engine_sdf_path == "sparse_streaming" and len(f_cand) > 0:
                    verts = v_cand.astype(np.float32)
                    faces = f_cand
                    fem_metrics = v2_fem_metrics
                    engine_sdf_used = "v2"
                    v2_mesh_ready = True
                    # Lightweight stride=2 audit grid (~1/8 RAM) instead of full dense SDF
                    axs, ays, azs = xs[::2], ys[::2], zs[::2]
                    aX, aY, aZ = np.meshgrid(axs, ays, azs, indexing="ij")
                    a_pts = np.column_stack((aX.ravel(), aY.ravel(), aZ.ravel()))
                    a_shape = aX.shape
                    del aX, aY, aZ
                    audit_sdf = fine_eval_fn(a_pts).reshape(a_shape)
                    adx = float(axs[1] - axs[0]) if len(axs) > 1 else dx
                    ady = float(ays[1] - ays[0]) if len(ays) > 1 else dy
                    adz = float(azs[1] - azs[0]) if len(azs) > 1 else dz
                    nozzle_mm, min_wall_target_mm = _compute_target_min_wall_mm(work_spec)
                    wall_audit = _measure_voxel_wall_thickness(audit_sdf, adx, ady, adz, min_wall_target_mm)
                    percolation_audit = _measure_void_percolation(audit_sdf, adx, ady, adz)
                    fin_vox_est = max(1, int(np.count_nonzero(audit_sdf < 0.0)))
                    del audit_sdf
                    # Mirror solve_bionic_topology() metrics post-processing with low peak RAM:
                    # - Stroke/sculpt models use 16-plane full-resolution X-slab streaming so thin struts
                    #   match Classic's exact SDF volume & p98 stress/SF.
                    # - Non-stroke models use the lightweight stride=2 envelope audit grid.
                    spec_eff_v2 = apply_effective_load_direction(work_spec)
                    mat_v2 = get_effective_structural_material(spec_eff_v2)
                    is_pure_sculpt_v2 = spec_eff_v2.bionic.archetype == "organic_sculpt"
                    need_hr_vm_v2 = bool(is_pure_sculpt_v2 or has_explicit_stroke_skeleton(spec_eff_v2))
                    sdf_solid_volume_mm3 = 0.0
                    body_vm_v2: Optional[np.ndarray] = None
                    if need_hr_vm_v2:
                        (fx0_v2, fx1_v2), (fy0_v2, fy1_v2), (fz0_v2, fz1_v2) = v2_fem_bounds
                        fbx_v2, fby_v2, fbz_v2 = fx1_v2 - fx0_v2, fy1_v2 - fy0_v2, fz1_v2 - fz0_v2
                        xphys_v2 = fem_res.xphys.reshape((v2_fnx, v2_fny, v2_fnz)).astype(np.float32)
                        active_fem_v2 = (xphys_v2 > 0.20).astype(np.float32)
                        ix_1d = (xs - fx0_v2) / max(fbx_v2, 1.0) * v2_fnx - 0.5
                        iy_1d = (ys - fy0_v2) / max(fby_v2, 1.0) * v2_fny - 0.5
                        iz_1d = (zs - fz0_v2) / max(fbz_v2, 1.0) * v2_fnz - 0.5
                        fem_elem_mm_v2 = max(fbx_v2 / max(v2_fnx, 1), fby_v2 / max(v2_fny, 1), fbz_v2 / max(v2_fnz, 1))
                        pre_sigma_v2 = float(np.clip((fem_elem_mm_v2 / max(voxel_mm, 0.35)) * 0.38, 1.25, 3.2))
                        sig_vm_v2 = max(0.75, pre_sigma_v2 * 0.55) if is_pure_sculpt_v2 else max(1.0, pre_sigma_v2 * 0.85)
                        pad_x = int(np.ceil(3.0 * sig_vm_v2))
                        gz_v2 = get_ground_contact_zones(spec_eff_v2)
                        has_gc_v2 = bool(gz_v2 and fem_metrics.get("ground_contacts"))
                        inside_count = 0
                        body_vm_chunks: List[np.ndarray] = []
                        nx_v2 = len(xs)
                        for i0 in range(0, nx_v2, 16):
                            i1 = min(i0 + 16, nx_v2)
                            p0 = max(0, i0 - pad_x)
                            p1 = min(nx_v2, i1 + pad_x)
                            IX_p, IY_p, IZ_p = np.meshgrid(ix_1d[p0:p1], iy_1d, iz_1d, indexing="ij")
                            coords_p = np.array([IX_p, IY_p, IZ_p], dtype=np.float32)
                            del IX_p, IY_p, IZ_p
                            vm_num_p = map_coordinates(v2_vm_3d * active_fem_v2, coords_p, order=1, mode="constant", cval=0.0)
                            vm_den_p = map_coordinates(active_fem_v2, coords_p, order=1, mode="constant", cval=0.0)
                            vm_p = np.where(
                                vm_den_p > 0.15,
                                vm_num_p / np.maximum(vm_den_p, 1e-4),
                                map_coordinates(v2_vm_3d, coords_p, order=1, mode="nearest"),
                            ).astype(np.float32)
                            del coords_p, vm_num_p, vm_den_p
                            vm_pos_p = np.maximum(vm_p, 0.0)
                            act_vm_p = (vm_pos_p > 1e-5).astype(np.float32)
                            vm_s_num_p = gaussian_filter(vm_pos_p * act_vm_p, sigma=sig_vm_v2)
                            vm_s_den_p = gaussian_filter(act_vm_p, sigma=sig_vm_v2)
                            vm_s_p = np.where(vm_s_den_p > 0.03, vm_s_num_p / np.maximum(vm_s_den_p, 1e-4), vm_pos_p).astype(np.float32)
                            vm_slab = vm_s_p[i0 - p0 : i1 - p0]
                            del vm_p, vm_pos_p, act_vm_p, vm_s_num_p, vm_s_den_p, vm_s_p
                            Xs, Ys, Zs = np.meshgrid(xs[i0:i1], ys, zs, indexing="ij")
                            env_slab = fine_eval_fn.eval_envelope(
                                np.column_stack((Xs.ravel(), Ys.ravel(), Zs.ravel()))
                            ).reshape(Xs.shape)
                            if has_gc_v2:
                                gc_vm_s = evaluate_ground_contact_stress_grid(
                                    spec_eff_v2, Xs, Ys, Zs, fem_metrics, float(voxel_mm), ref_body_vm=None
                                )
                                vm_slab = np.maximum(vm_slab, gc_vm_s).astype(np.float32)
                                del gc_vm_s
                            in_mask = env_slab <= 0.0
                            cnt_s = int(np.count_nonzero(in_mask))
                            if cnt_s > 0:
                                inside_count += cnt_s
                                body_vm_chunks.append(np.asarray(vm_slab[in_mask], dtype=np.float32))
                            del Xs, Ys, Zs, env_slab, in_mask, vm_slab
                        sdf_solid_volume_mm3 = float(inside_count) * float(dx) * float(dy) * float(dz)
                        if body_vm_chunks:
                            body_vm_v2 = np.concatenate(body_vm_chunks)
                        del body_vm_chunks, xphys_v2, active_fem_v2
                    else:
                        env_audit_sdf = fine_eval_fn.eval_envelope(a_pts).reshape(a_shape)
                        sdf_solid_volume_mm3 = float(np.count_nonzero(env_audit_sdf <= 0.0)) * adx * ady * adz
                        del env_audit_sdf
                    del a_pts

                    if sdf_solid_volume_mm3 > 0.0:
                        old_sw_force_n = float(fem_metrics.get("self_weight_force_n", 0.0))
                        g_dir_hr = np.array(spec_eff_v2.loads.gravity_dir, dtype=float)
                        g_uz_hr = abs(float(g_dir_hr[2])) / max(float(np.linalg.norm(g_dir_hr)), 1e-6)
                        scale_hr = max(1.0, float(spec_eff_v2.loads.model_scale))
                        dyn_hr = max(0.1, float(spec_eff_v2.loads.dynamic_factor))
                        include_sw_hr = bool(getattr(spec_eff_v2.loads, "include_self_weight", True))
                        sw_factor_hr = max(0.0, float(getattr(spec_eff_v2.loads, "self_weight_factor", 1.0))) if include_sw_hr else 0.0
                        sw_mass_hr = sdf_solid_volume_mm3 * 1e-9 * (scale_hr ** 3) * float(mat_v2.density_kg_m3)
                        sw_force_hr = sw_mass_hr * 9.81 * float(spec_eff_v2.loads.gravity_g) * dyn_hr * sw_factor_hr
                        fem_metrics["sdf_solid_volume_mm3"] = round(sdf_solid_volume_mm3, 2)
                        fem_metrics["self_weight_mass_kg"] = round(sw_mass_hr, 3)
                        fem_metrics["self_weight_force_n"] = round(sw_force_hr, 2)
                        fem_metrics["total_vertical_load_n"] = round(
                            float(fem_metrics.get("total_vertical_load_n", 0.0)) - old_sw_force_n * g_uz_hr + sw_force_hr * g_uz_hr,
                            1,
                        )
                    if body_vm_v2 is not None and len(body_vm_v2) > 0:
                        p98_hr = max(0.05, round(float(np.percentile(body_vm_v2, 98)), 2))
                        mean_v_a = float(np.mean(body_vm_v2))
                        filt_vm_a = body_vm_v2[body_vm_v2 >= 0.15 * mean_v_a]
                        mean_hr = max(0.02, round(float(np.mean(filt_vm_a if len(filt_vm_a) > 0 else body_vm_v2)), 2))
                        allow_hr = max(0.5, float(mat_v2.allowable_mpa))
                        target_sf_hr = max(1.0, float(fem_metrics.get("target_safety_factor", spec_eff_v2.optimizer.target_safety_factor)))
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
                    del body_vm_v2, fine_eval_fn
                    effective_core_mode = "monolithic_solid" if print_mode == "solid_slicer" else (
                        _map_pattern_to_core_mode(orig_infill_pattern)
                        if (orig_infill_pattern != "solid" and orig_porosity >= 0.05)
                        else "monolithic_solid"
                    )
                    core_efficiency = _compute_core_efficiency(
                        effective_core_mode,
                        fin_vox_est,
                        fin_vox_est,
                        eff_print_wall_mm,
                        extents,
                        design_scope,
                        bool(getattr(work_spec.bionic, "wolff_field_align", True)),
                    )
                else:
                    reasons_g = ", ".join((engine_sdf_guard or {}).get("reasons") or ["guard"])
                    logger.warning("Engine v2 SDF Lipschitz guard fallback to Classic (%s)", reasons_g)
                    engine_sdf_used = "classic"
                    engine_sdf_fallback_reason = f"strażnik Lipschitz ({reasons_g})"
                    engine_sdf_fallback_reason_en = f"Lipschitz guard ({reasons_g})"
            except Exception as exc:
                logger.warning("Engine v2 SDF error, falling back to Classic: %s", exc)
                engine_sdf_used = "classic"
                engine_sdf_path = "dense_fallback"
                engine_sdf_fallback_reason = f"błąd v2 SDF ({type(exc).__name__})"
                engine_sdf_fallback_reason_en = f"v2 SDF error ({type(exc).__name__})"

    check_cancelled()
    force_body: Optional[trimesh.Trimesh] = None
    force_notices: List[Dict[str, Any]] = []
    if work_spec.optimizer.method == "force_form":                    # the body follows the found density; nothing below reshapes it
        from biotopo.engine import force_form

        if getattr(fem_res, "force_form", None) is None:
            fem_res, fem_dims = force_form.optimise(work_spec)
        force_body, force_info = force_form.body_from_design(work_spec, fem_res.force_form)
        verts, faces = force_body.vertices, force_body.faces
        fem_metrics = build_fem_metrics(work_spec, fem_res, *fem_dims, sdf_solid_volume_mm3=float(force_info["volume_mm3"]))
        fem_metrics["force_form"] = force_form.report(fem_res.force_form, force_info)
        force_notices = force_form.notices(work_spec, fem_res.force_form, force_info)
        v2_mesh_ready, v2_fem_dims, v2_fem_bounds = True, fem_dims, fem_res.solver_stats["fem_bounds"]
        v2_vm_3d = force_form.stress_field(fem_res, fem_dims)
        nozzle_mm, min_wall_target_mm = _compute_target_min_wall_mm(work_spec)
        f_sdf, f_step = force_info.pop("sdf"), force_info.pop("step")
        wall_audit = _measure_voxel_wall_thickness(f_sdf, *[float(v) for v in f_step], min_wall_target_mm)
        percolation_audit = _measure_void_percolation(f_sdf, *[float(v) for v in f_step])
        full = max(1, int(np.count_nonzero(f_sdf < 0.0)))
        effective_core_mode = "monolithic_solid"
        core_efficiency = _compute_core_efficiency(effective_core_mode, full, full, eff_print_wall_mm, extents, design_scope, bool(getattr(work_spec.bionic, "wolff_field_align", True)))
        del f_sdf
    if not v2_mesh_ready:
        X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
        rho_fem, envelope_sdf, vm_highres, fem_metrics, principal_dir_field = solve_bionic_topology(
            work_spec, X, Y, Z, voxel_mm, cached_fem=cached_fem, bounds=bounds, return_principal_field=True
        )

        if use_arch_shell:
            sdf, arch_wall_mm, arch_openings, arch_floor_z = _build_bionic_architecture_sdf(
                work_spec, X, Y, Z, voxel_mm, rho_fem, principal_dir_field=principal_dir_field
            )
        else:
            load_shares = {
                c["name"]: float(c.get("load_share_pct", 0.0)) / 100.0
                for c in fem_metrics.get("ground_contacts", [])
                if c.get("name")
            }
            sdf = _apply_mechanical_or_organic_sdf(
                work_spec, X, Y, Z, voxel_mm, rho_fem, envelope_sdf, vm_highres=vm_highres,
                load_shares=load_shares, meta_out=sdf_extra_meta, principal_dir_field=principal_dir_field,
            )

        check_cancelled()
        if bool(getattr(work_spec.bionic, "murray_vascular_channels", False)):
            from biotopo.engine.vascular import build_murray_vascular_sdf

            sdf, vascular_report = build_murray_vascular_sdf(work_spec, X, Y, Z, sdf, voxel_mm)

        # --- Advanced Bionic & Organic Features (1-5) ---
        b_has_composite_core = b_core_fill_mat not in ("", "same", "none")

        if any(v > 0.01 for v in (b_bio_fillet, b_multiscale, b_streamlines, b_org_warp, b_fenestration)):
            from biotopo.engine.bionic_advanced import (
                apply_bionic_fenestration,
                apply_mattheck_bio_fillets,
                apply_multiscale_hierarchy,
                apply_organic_surface_warp,
                apply_stress_streamline_ribs,
            )

            prim_ld = _extract_primary_load_dir(work_spec)
            if b_bio_fillet > 0.01:
                sdf = apply_mattheck_bio_fillets(sdf, X, Y, Z, work_spec, vm_highres, voxel_mm, b_bio_fillet)
            if b_org_warp > 0.01:
                sdf = apply_organic_surface_warp(sdf, X, Y, Z, work_spec, voxel_mm, extents, b_org_warp, load_dir=prim_ld)
            if b_multiscale > 0.01:
                sdf = apply_multiscale_hierarchy(
                    sdf, X, Y, Z, work_spec, vm_highres, principal_dir_field,
                    float(getattr(work_spec.bionic, "trabecular_scale_mm", 7.5)),
                    voxel_mm, extents, b_multiscale, warp_strength=b_org_warp, load_dir=prim_ld,
                )
            if b_streamlines > 0.01:
                sdf, streamlines_traced = apply_stress_streamline_ribs(
                    sdf, xs, ys, zs, X, Y, Z, work_spec, vm_highres, principal_dir_field, voxel_mm, extents, b_streamlines
                )
            if b_fenestration > 0.01:
                sdf, fenestration_applied = apply_bionic_fenestration(
                    sdf, X, Y, Z, work_spec, vm_highres, voxel_mm, extents, b_fenestration
                )
                _fen_reason = getattr(apply_bionic_fenestration, "last_reason", None)

        check_cancelled()
        pre_core_solid_voxels = max(1, int(np.count_nonzero(sdf < 0.0)))

        if fw_cfg is not None and fw_cfg.enabled:
            effective_core_mode = "monolithic_solid"
            if fw_cfg.mode in ("stay_in_place", "peel_away"):
                sdf, fw_ctx = apply_formwork_shell_sdf(work_spec, sdf, xs, ys, zs, voxel_mm)
            elif fw_cfg.mode in MOLD_BUILDER_MODES:
                exact_sdf_for_mold = compute_exact_euclidean_sdf(sdf, dx, dy, dz)
        elif design_scope == "print_3d" and print_mode == "hollow_shell":
            effective_core_mode = "hollow_shell"
            sdf, hollow_ctx = apply_universal_hollow_shell_sdf(
                work_spec, sdf, xs, ys, zs, voxel_mm, eff_print_wall_mm
            )
            drain_pts_for_brep = list(hollow_ctx.get("drain_pts", []))
            post_hollow_voxels = max(1, int(np.count_nonzero(sdf < 0.0)))
            core_efficiency = _compute_core_efficiency(
                "hollow_shell",
                pre_core_solid_voxels,
                post_hollow_voxels,
                float(hollow_ctx.get("effective_wall_mm", eff_print_wall_mm)),
                extents,
                design_scope,
                bool(getattr(work_spec.bionic, "wolff_field_align", True)),
            )
        elif design_scope == "print_3d" and (
            (print_mode == "bionic_infill" and orig_enclosed_infill)
            or (
                print_mode == "auto"
                and (orig_core_expansion > 0.01 or orig_avian_reinf > 0.01 or orig_epiphysis_grad or b_has_composite_core or b_foam_fiber > 0.01)
                and orig_core_mode != "monolithic_solid"
            )
        ):
            effective_core_mode = _resolve_effective_core_mode(
                orig_core_mode=orig_core_mode,
                orig_core_mix=orig_core_mix,
                b_has_composite_core=b_has_composite_core,
                b_core_fill_mat=b_core_fill_mat,
                b_foam_fiber=b_foam_fiber,
                orig_avian_reinf=orig_avian_reinf,
                orig_core_expansion=orig_core_expansion,
                orig_infill_pattern=orig_infill_pattern,
                default_pattern="gyroid",
            )
            sdf, drain_pts_for_brep, core_efficiency, core_vasc_report = _apply_internal_core_architecture(
                work_spec, sdf, xs, ys, zs, X, Y, Z, voxel_mm, extents,
                core_mode=effective_core_mode,
                enforce_print_limits=True,
                eff_wall_mm=eff_print_wall_mm,
                orig_bio_pattern=orig_infill_pattern,
                orig_patterns_mix=orig_infill_mix,
                orig_porosity=orig_porosity,
                rho_fem=rho_fem,
                vm_highres=vm_highres,
                principal_dir_field=principal_dir_field,
                core_modes_mix=orig_core_mix,
            )
            if core_vasc_report is not None and vascular_report is None:
                vascular_report = core_vasc_report
        elif design_scope == "conceptual" and (
            orig_core_mode != "auto"
            or len(orig_core_mix) >= 2
            or orig_core_expansion > 0.01
            or orig_avian_reinf > 0.01
            or orig_epiphysis_grad
            or b_has_composite_core
            or b_foam_fiber > 0.01
        ):
            effective_core_mode = _resolve_effective_core_mode(
                orig_core_mode=orig_core_mode,
                orig_core_mix=orig_core_mix,
                b_has_composite_core=b_has_composite_core,
                b_core_fill_mat=b_core_fill_mat,
                b_foam_fiber=b_foam_fiber,
                orig_avian_reinf=orig_avian_reinf,
                orig_core_expansion=orig_core_expansion,
                orig_infill_pattern=orig_infill_pattern,
                default_pattern="trabecular_bone",
            )
            sdf, _concept_drain_pts, core_efficiency, core_vasc_report = _apply_internal_core_architecture(
                work_spec, sdf, xs, ys, zs, X, Y, Z, voxel_mm, extents,
                core_mode=effective_core_mode,
                enforce_print_limits=False,
                eff_wall_mm=eff_print_wall_mm,
                orig_bio_pattern=orig_infill_pattern,
                orig_patterns_mix=orig_infill_mix,
                orig_porosity=orig_porosity,
                rho_fem=rho_fem,
                vm_highres=vm_highres,
                principal_dir_field=principal_dir_field,
                core_modes_mix=orig_core_mix,
            )
            if core_vasc_report is not None and vascular_report is None:
                vascular_report = core_vasc_report

        if core_efficiency is None:
            if print_mode == "solid_slicer":
                effective_core_mode = "monolithic_solid"
            elif effective_core_mode == "auto":
                if float(getattr(work_spec.bionic, "hollow_wall_mm", 0.0)) > 0.05:
                    effective_core_mode = "hollow_shell"
                elif orig_infill_pattern != "solid" and orig_porosity >= 0.05:
                    effective_core_mode = _map_pattern_to_core_mode(orig_infill_pattern)
                else:
                    effective_core_mode = "monolithic_solid"
            env_vox_est = max(pre_core_solid_voxels, int(np.count_nonzero(envelope_sdf < 0.0)))
            fin_vox_now = max(1, int(np.count_nonzero(sdf < 0.0)))
            core_efficiency = _compute_core_efficiency(
                effective_core_mode,
                env_vox_est,
                fin_vox_now,
                eff_print_wall_mm,
                extents,
                design_scope,
                bool(getattr(work_spec.bionic, "wolff_field_align", True)),
            )

        # Final SDF-level boundary, keep_out carving, and support/load pad union (strict order: bbox -> keep_out -> pads)
        clip_bbox_enabled = bool(getattr(work_spec.bionic, "clip_to_bounding_box", False))
        bbox_sdf_final: Optional[np.ndarray] = None
        if clip_bbox_enabled:
            # Declared envelope (honours bounding_box_min_mm / bounding_box_center_mm / bottom-origin geometry)
            (cx0, cx1), (cy0, cy1), (cz0, cz1) = compute_clip_envelope(work_spec)
            bbox_sdf_final = np.maximum.reduce(
                [
                    np.abs(X - np.float32(0.5 * (cx0 + cx1))) - np.float32(0.5 * (cx1 - cx0)),
                    np.abs(Y - np.float32(0.5 * (cy0 + cy1))) - np.float32(0.5 * (cy1 - cy0)),
                    np.abs(Z - np.float32(0.5 * (cz0 + cz1))) - np.float32(0.5 * (cz1 - cz0)),
                ]
            ).astype(np.float32)
            sdf = np.maximum(sdf, bbox_sdf_final).astype(np.float32)

        if fw_cfg is None or not fw_cfg.enabled:
            exact_booleans_final = bool(getattr(work_spec.bionic, "exact_cad_booleans", True))
            ko_zones_final = [z for z in work_spec.zones if z.role == "keep_out"]
            if ko_zones_final:
                has_poly_ko = any(z.shape == "polygon" for z in ko_zones_final)
                sdf = _apply_keep_out_sdf(
                    work_spec,
                    sdf,
                    X,
                    Y,
                    Z,
                    voxel_mm,
                    exact_booleans=exact_booleans_final,
                    force_full_cut=bool(is_arch and not has_poly_ko),
                )
            if clip_bbox_enabled or is_arch:
                sdf = _apply_support_and_load_pads_sdf(
                    work_spec,
                    sdf,
                    X,
                    Y,
                    Z,
                    voxel_mm,
                    bbox_sdf=bbox_sdf_final,
                )

        # Free heavy coordinate & intermediate SDF arrays before Marching Cubes
        if b_tensegrity:
            from biotopo.engine.bionic_advanced import build_tensegrity_dual_meshes

            tensegrity_report = build_tensegrity_dual_meshes(
                sdf, xs, ys, zs, work_spec, vm_highres, rho_fem, output_dir
            )

        del X, Y, Z, rho_fem, envelope_sdf, principal_dir_field

        if not np.any(sdf < 0.0) or not np.any(sdf > 0.0):
            xs2 = np.linspace(xmin, xmax, nx, dtype=np.float32)
            ys2 = np.linspace(ymin, ymax, ny, dtype=np.float32)
            zs2 = np.linspace(zmin, zmax, nz, dtype=np.float32)
            X2, Y2, Z2 = np.meshgrid(xs2, ys2, zs2, indexing="ij")
            cx_f = 0.5 * (float(xmin) + float(xmax))
            cy_f = 0.5 * (float(ymin) + float(ymax))
            cz_f = 0.5 * (float(zmin) + float(zmax))
            r_f = min(0.45 * min(extents), max(min(extents) * 0.2, 4.0))
            sdf = np.sqrt((X2 - cx_f) ** 2 + (Y2 - cy_f) ** 2 + (Z2 - cz_f) ** 2) - r_f

        # Guarantee 6 outer boundary grid faces stay strictly positive so Marching Cubes is 100% closed manifold
        border_eps = max(float(voxel_mm) * 1.8, 2.0)
        sdf[0, :, :] = np.maximum(sdf[0, :, :], border_eps)
        sdf[-1, :, :] = np.maximum(sdf[-1, :, :], border_eps)
        sdf[:, 0, :] = np.maximum(sdf[:, 0, :], border_eps)
        sdf[:, -1, :] = np.maximum(sdf[:, -1, :], border_eps)
        sdf[:, :, 0] = np.maximum(sdf[:, :, 0], border_eps)
        sdf[:, :, -1] = np.maximum(sdf[:, :, -1], border_eps)

        check_cancelled()
        nozzle_mm, min_wall_target_mm = _compute_target_min_wall_mm(work_spec)
        wall_audit = _measure_voxel_wall_thickness(sdf, dx, dy, dz, min_wall_target_mm)
        percolation_audit = _measure_void_percolation(sdf, dx, dy, dz)

        verts, faces, _normals, _values = marching_cubes(sdf, level=0.0, spacing=(dx, dy, dz), allow_degenerate=False)
        true_field = sdf if work_spec.bionic.even_smoothing else None
        del sdf
        verts = verts + np.array([xs[0], ys[0], zs[0]], dtype=np.float32)

    c_mode = getattr(work_spec.bionic, "construction_mode", "solid_shell")
    active_modes_mesh = resolve_active_construction_modes(work_spec)
    open_modes = ("openwork_lattice", "skeletal_truss", "double_skin", "hyper_spatial", "graded_cellular", "geodesic_diagrid", "tension_membrane")
    has_open_mode = any(m in open_modes for m in active_modes_mesh)
    dropped_islands_notice: Optional[Dict[str, str]] = None
    build_notices: List[Dict[str, str]] = list(force_notices)
    mesh = force_body if force_body is not None else trimesh.Trimesh(vertices=verts, faces=faces, process=True)
    if force_body is None and len(mesh.faces) > 0:
        comps = mesh.split(only_watertight=False)
        if len(comps) > 1:
            comps.sort(key=lambda c: len(c.faces), reverse=True)
            main_faces = len(comps[0].faces)
            if c_mode != "solid_shell" or len(active_modes_mesh) >= 2:
                keep_thresh = max(64, int(0.05 * main_faces))
            else:
                keep_thresh = min(600, max(64, int(0.005 * main_faces)))
            kept = [c for c in comps if len(c.faces) >= keep_thresh]
            dropped = [c for c in comps if len(c.faces) < keep_thresh]
            if dropped:
                tot_faces = max(sum(len(c.faces) for c in comps), 1)
                drop_faces = sum(len(c.faces) for c in dropped)
                if all(c.is_watertight for c in comps):
                    tot_v = sum(max(0.0, float(c.volume)) for c in comps)
                    drop_v = sum(max(0.0, float(c.volume)) for c in dropped)
                    drop_frac = (drop_v / tot_v) if tot_v > 1e-6 else (drop_faces / tot_faces)
                else:
                    drop_frac = drop_faces / tot_faces
                if drop_frac > 0.005:
                    has_cutouts = any(st.kind == "cutout" for st in work_spec.strokes)
                    pct = f"{100.0 * drop_frac:.1f}"
                    dropped_islands_notice = notice(
                        "islands_removed",
                        f"Usunięto {len(dropped)} mniejszych brył oderwanych od głównej ({pl_num(pct)}% całości)."
                        + (" Sprawdź zasięg wycięć (applies_to)." if has_cutouts else ""),
                        f"{len(dropped)} smaller pieces detached from the main body were removed ({pct}% of the whole)."
                        + (" Check the reach of the cutouts (applies_to)." if has_cutouts else ""),
                    )
            mesh = trimesh.util.concatenate(kept) if len(kept) > 1 else comps[0]

    base_smooth = int(getattr(work_spec.bionic, "smoothing_iterations", 0) or 0)
    smooth_iters = int(np.clip(base_smooth, 0, 20)) if force_body is None else 0
    exact_sb_zones = [
        z for z in work_spec.zones
        if z.role == "solid_body" and bool(getattr(z, "preserve_exact_thickness", False))
    ]
    if len(mesh.vertices) > 20 and smooth_iters > 0:
        has_gc = bool(get_ground_contact_zones(work_spec)) or bool(getattr(work_spec.bionic, "flat_base_cut", False))
        need_protect = has_gc or bool(exact_sb_zones)
        orig_verts = mesh.vertices.copy() if need_protect else None
        if true_field is None:                                       # with a negative `nu` both steps pull inwards, unevenly: rods get thinner and waves of the grid; older projects keep it
            trimesh.smoothing.filter_taubin(mesh, lamb=0.5, nu=-0.52, iterations=smooth_iters)
        else:
            trimesh.smoothing.filter_taubin(mesh, lamb=0.5, nu=0.52, iterations=smooth_iters)
            mesh.vertices = _back_on_surface(np.asarray(mesh.vertices, float), true_field, (xs[0], ys[0], zs[0]), (dx, dy, dz))
            true_field = None
        if need_protect and orig_verts is not None and len(orig_verts) == len(mesh.vertices):
            w_keep = np.zeros(len(orig_verts), dtype=np.float64)
            if has_gc:
                z_mc_min = float(orig_verts[:, 2].min())
                dz_sole = orig_verts[:, 2] - z_mc_min
                band = max(float(voxel_mm) * 1.8, 2.2)
                w_gc = np.clip(
                    1.0 - np.maximum(0.0, dz_sole - max(float(voxel_mm) * 0.55, 0.5)) / max(band, 1e-3),
                    0.0,
                    1.0,
                )
                w_keep = np.maximum(w_keep, w_gc)
            if exact_sb_zones:
                vx0 = orig_verts[:, 0].astype(np.float32)
                vy0 = orig_verts[:, 1].astype(np.float32)
                vz0 = orig_verts[:, 2].astype(np.float32)
                sb_band = max(float(voxel_mm) * 1.5, 1.8)
                for sbz in exact_sb_zones:
                    d_sbz = np.abs(zone_sdf(vx0, vy0, vz0, sbz, use_hole=False))
                    w_sb = np.clip(
                        1.0 - np.maximum(0.0, d_sbz - float(voxel_mm) * 0.6) / max(sb_band, 1e-3),
                        0.0,
                        1.0,
                    )
                    w_keep = np.maximum(w_keep, w_sb)
            w_keep_col = w_keep[:, None]
            mesh.vertices = (w_keep_col * orig_verts + (1.0 - w_keep_col) * np.asarray(mesh.vertices)).astype(orig_verts.dtype)

    check_cancelled()
    if force_body is None:
        _clamp_flat_top_mesh_vertices(mesh, work_spec, voxel_mm)

        # Exact CAD Precision Boolean Interfaces (bolt holes, arches, flat foundation, keep-outs)
        mesh, cad_stats = apply_precision_cad_finish(
            mesh,
            work_spec,
            is_arch=use_arch_shell,
            wall_mm=arch_wall_mm,
            openings=arch_openings,
            common_floor_z=arch_floor_z,
            voxel_mm=voxel_mm,
        )
    else:
        cad_stats = force_form.cad_stats(work_spec)
    if skins:
        work_spec = whole_spec
        mesh = thin_skin.body(work_spec, voxel_mm)
        dropped_islands_notice = thin_skin.pieces_notice(work_spec, mesh)      # the grid saw only the bars, so what it called loose is not
    ground_mesh_stats = finalize_ground_contact_mesh_report(mesh, work_spec, fem_metrics)
    if ground_mesh_stats:
        fem_metrics = {**fem_metrics, **ground_mesh_stats}

    drain_holes_cut = 0
    if (
        design_scope == "print_3d"
        and not (fw_cfg is not None and fw_cfg.enabled)
        and bool(getattr(work_spec.bionic, "drain_holes_enabled", False))
        and drain_pts_for_brep
    ):
        mesh, drain_holes_cut = apply_drain_holes_brep(
            mesh,
            work_spec,
            drain_pts_for_brep,
            hole_diameter_mm=float(getattr(work_spec.bionic, "drain_hole_diameter_mm", 3.5)),
            num_holes=int(getattr(work_spec.bionic, "num_drain_holes", 2)),
        )

    formwork_report: Optional[Dict[str, Any]] = None
    if fw_cfg is not None and fw_cfg.enabled:
        if fw_cfg.mode in ("stay_in_place", "peel_away") and fw_ctx is not None:
            mesh, fw_brep = apply_formwork_brep_finish(mesh, work_spec, fw_ctx)
            shell_vol_mm3 = (
                max(0.0, float(mesh.volume))
                if mesh.is_watertight
                else float(fw_ctx.get("shell_volume_mm3", 0.0))
            )
            formwork_report = compute_formwork_engineering_report(
                spec=work_spec,
                shell_volume_mm3=shell_vol_mm3,
                cavity_volume_mm3=float(fw_ctx.get("cavity_volume_mm3", 0.0)),
                part_height_mm=float(fw_ctx.get("part_height_mm", work_spec.bounding_box_mm[2])),
                effective_wall_mm=float(fw_ctx.get("effective_wall_mm", fw_cfg.wall_mm)),
                pour_ports_count=int(fw_brep.get("pour_ports_count", 0)),
                vents_count=int(fw_brep.get("vents_count", 0)),
                rebar_channels_count=int(fw_brep.get("rebar_channels_count", 0)),
                mold_parts_count=1,
                mold_zip_available=False,
                min_cavity_span_mm=fw_ctx.get("min_cavity_span_mm"),
                extra_warnings=fw_brep.get("brep_warnings"),
            )
        elif fw_cfg.mode in MOLD_BUILDER_MODES and exact_sdf_for_mold is not None:
            part_mesh_for_mold = mesh
            mesh, fw_mold = build_casting_mold(
                part_mesh_for_mold, exact_sdf_for_mold, xs, ys, zs, work_spec, output_dir
            )
            del exact_sdf_for_mold
            if not isinstance(getattr(mesh, "metadata", None), dict):
                mesh.metadata = {}
            if mesh.metadata.get("cast_part_mesh") is None:
                mesh.metadata["cast_part_mesh"] = part_mesh_for_mold
            part_h = (
                float(part_mesh_for_mold.bounds[1, 2] - part_mesh_for_mold.bounds[0, 2])
                if len(part_mesh_for_mold.vertices) > 0
                else float(work_spec.bounding_box_mm[2])
            )
            demold_rep = fw_mold.get("demolding_report")
            extra_fields: Dict[str, Any] = {}
            if demold_rep is not None:
                extra_fields["demolding_report"] = demold_rep
            if fw_mold.get("demolding_sequence") is not None:
                extra_fields["demolding_sequence"] = fw_mold["demolding_sequence"]
            if fw_cfg.mode == "modular_mold":
                mm_summary = {
                    k: fw_mold[k]
                    for k in (
                        "mold_zip_name",
                        "complete",
                        "demoldable",
                        "demoldable_pieces",
                        "n_sectors",
                        "n_core_plugs",
                        "steps_total",
                        "omitted_pieces",
                    )
                    if k in fw_mold
                }
                if mm_summary:
                    extra_fields["modular_mold"] = mm_summary
            formwork_report = compute_formwork_engineering_report(
                spec=work_spec,
                shell_volume_mm3=float(fw_mold.get("mold_volume_mm3", 0.0)),
                cavity_volume_mm3=float(fw_mold.get("part_volume_mm3", 0.0)),
                part_height_mm=part_h,
                effective_wall_mm=float(fw_cfg.mold_wall_mm),
                pour_ports_count=int(fw_mold.get("pour_ports_count", 0)),
                vents_count=int(fw_mold.get("vents_count", 0)),
                rebar_channels_count=0,
                mold_parts_count=int(fw_mold.get("mold_parts_count", 1 if fw_cfg.mode == "open_top" else 2)),
                mold_zip_available=bool(fw_mold.get("mold_zip_available", False)),
                extra_warnings=fw_mold.get("brep_warnings"),
                extra_report_fields=(extra_fields or None),
                undercut_report=demold_rep,
            )

    check_cancelled()
    # Map high-res FEM Von Mises stress onto final post-CAD vertices
    if len(mesh.vertices) > 0:
        verts_np = np.asarray(mesh.vertices, dtype=np.float32)
        non_clamp_mask = np.ones(len(verts_np), dtype=bool)
        ground_zones_v = get_ground_contact_zones(work_spec)
        z_ground_v = get_ground_plane_z(work_spec, ground_zones_v) if ground_zones_v else None
        for z_anc in work_spec.zones:
            if z_anc.role in ("anchor", "ground_contact"):
                c_a = np.asarray(z_anc.center, dtype=np.float32)
                if z_anc.role == "ground_contact":
                    r_pad = max(float(z_anc.radius) * 1.95, 14.0)
                    d_xy = np.hypot(verts_np[:, 0] - c_a[0], verts_np[:, 1] - c_a[1])
                    z_ref_g = float(
                        z_ground_v if z_ground_v is not None else (c_a[2] - float(z_anc.height) * 0.5)
                    )
                    pad_h_mask = verts_np[:, 2] <= (z_ref_g + max(float(z_anc.height) * 1.8, 14.0))
                    non_clamp_mask &= ~((d_xy <= r_pad) & pad_h_mask)
                else:
                    r_pad = max(float(z_anc.radius) * 1.25, float(z_anc.height) * 0.85, 10.0)
                    d_a = np.linalg.norm(verts_np - c_a[None, :], axis=1)
                    non_clamp_mask &= d_a > r_pad

        if v2_mesh_ready and v2_vm_3d is not None and v2_fem_bounds is not None and v2_fem_dims is not None:
            (fx0_v, fx1_v), (fy0_v, fy1_v), (fz0_v, fz1_v) = v2_fem_bounds
            vfnx, vfny, vfnz = v2_fem_dims
            vfx = np.clip((mesh.vertices[:, 0] - fx0_v) / max(fx1_v - fx0_v, 1.0) * vfnx - 0.5, 0.0, vfnx - 1.0)
            vfy = np.clip((mesh.vertices[:, 1] - fy0_v) / max(fy1_v - fy0_v, 1.0) * vfny - 0.5, 0.0, vfny - 1.0)
            vfz = np.clip((mesh.vertices[:, 2] - fz0_v) / max(fz1_v - fz0_v, 1.0) * vfnz - 0.5, 0.0, vfnz - 1.0)
            v_stress = map_coordinates(v2_vm_3d, np.array([vfx, vfy, vfz]), order=1, mode="nearest")
        else:
            vx = np.clip((mesh.vertices[:, 0] - float(xs[0])) / max(dx, 1e-5), 0.0, nx - 1.0)
            vy = np.clip((mesh.vertices[:, 1] - float(ys[0])) / max(dy, 1e-5), 0.0, ny - 1.0)
            vz = np.clip((mesh.vertices[:, 2] - float(zs[0])) / max(dz, 1e-5), 0.0, nz - 1.0)
            v_stress = map_coordinates(vm_highres, np.array([vx, vy, vz]), order=1, mode="nearest")
        if fem_metrics.get("ground_contacts"):
            ref_body_vm_v = (
                float(np.percentile(v_stress[non_clamp_mask], 95)) if np.any(non_clamp_mask) else None
            )
            v_gc = evaluate_ground_contact_stress_grid(
                spec,
                mesh.vertices[:, 0],
                mesh.vertices[:, 1],
                mesh.vertices[:, 2],
                fem_metrics,
                voxel_mm,
                ref_body_vm=ref_body_vm_v,
            )
            v_stress = np.maximum(v_stress, v_gc)

        v_eval = v_stress[non_clamp_mask] if np.any(non_clamp_mask) else v_stress
        rgba = stress_to_colormap_rgba(v_stress, ref_values=v_eval)
        load_bearing = v_eval[v_eval >= 0.22 * float(np.mean(v_eval))]
        if len(load_bearing) == 0:
            load_bearing = v_eval
        vm_surf_mean = max(float(np.mean(load_bearing)), 1e-4)
        vm_surf_p98 = float(np.percentile(v_eval, 97.5))
        stress_concentration_kt = round(float(vm_surf_p98 / vm_surf_mean), 2)
        stress_uniformity_index = round(float(min(1.0, vm_surf_mean / max(vm_surf_p98, 1e-4))), 3)

        cand_indices = np.flatnonzero(non_clamp_mask) if np.any(non_clamp_mask) else np.arange(len(v_stress))
        sub_order = np.argsort(v_stress[cand_indices])
        ordered_global = cand_indices[sub_order]
        n_cand = min(len(ordered_global), max(2500, len(ordered_global) // 10))
        hot_idx = ordered_global[-n_cand:][::-1]
        low_idx = ordered_global[:n_cand]
        stress_hotspots_mm = _select_spaced_points(verts_np, hot_idx, min_dist_mm=16.0, max_pts=3)
        low_stress_zones_mm = _select_spaced_points(verts_np, low_idx, min_dist_mm=16.0, max_pts=3)

        # Attach FEM stress colormap directly onto mesh visual so preview_renderer & exports show stress fields
        try:
            mesh.visual.vertex_colors = rgba
        except Exception:
            logger.warning("Failed to attach FEM vertex colors to mesh", exc_info=True)
    else:
        v_stress = np.zeros(0, dtype=np.float32)
        rgba = np.zeros((0, 4), dtype=np.uint8)
        stress_concentration_kt = 1.0
        stress_uniformity_index = 1.0
        stress_hotspots_mm = []
        low_stress_zones_mm = []

    if rc_cal.get("active") and abs(float(rc_cal.get("xy_shrinkage_comp_pct", 0.0))) > 1e-4 and len(mesh.vertices) > 0:
        s_xy = 1.0 + float(rc_cal["xy_shrinkage_comp_pct"]) / 100.0
        b_xy = mesh.bounds
        cx = 0.5 * float(b_xy[0, 0] + b_xy[1, 0])
        cy = 0.5 * float(b_xy[0, 1] + b_xy[1, 1])
        mesh.vertices[:, 0] = cx + (mesh.vertices[:, 0] - cx) * s_xy
        mesh.vertices[:, 1] = cy + (mesh.vertices[:, 1] - cy) * s_xy

    safe_proj = re.sub(r"[^A-Za-z0-9_.-]+", "_", spec.project_name).strip("_") or "Bionic_Part"
    stl_path = output_dir / f"{safe_proj}.stl"
    obj_path = output_dir / f"{safe_proj}.obj"
    latest_stl = output_dir / "latest_bionic.stl"
    latest_obj = output_dir / "latest_bionic.obj"
    latest_stress_ply = output_dir / "latest_stress.ply"

    mesh.export(str(stl_path))
    mesh.export(str(obj_path))
    mesh.export(str(latest_stl))
    mesh.export(str(latest_obj))

    stress_mesh = trimesh.Trimesh(
        vertices=mesh.vertices,
        faces=mesh.faces,
        vertex_normals=mesh.vertex_normals,
        vertex_colors=rgba,
        process=False,
    )
    stress_mesh.export(str(latest_stress_ply))

    audit_mesh = (
        mesh.metadata.get("cast_part_mesh")
        if isinstance(getattr(mesh, "metadata", None), dict) and mesh.metadata.get("cast_part_mesh") is not None
        else mesh
    )
    stroke_radius_audit = _measure_stroke_radius_audit(audit_mesh, work_spec)
    skeleton_payload = _build_skeleton_payload(work_spec, voxel_mm, stroke_radius_audit)
    latest_skeleton_path = output_dir / "latest_skeleton.json"
    proj_skeleton_path = output_dir / f"{safe_proj}_skeleton.json"
    skeleton_json_txt = json.dumps(skeleton_payload, indent=2, ensure_ascii=False)
    latest_skeleton_path.write_text(skeleton_json_txt, encoding="utf-8")
    proj_skeleton_path.write_text(skeleton_json_txt, encoding="utf-8")

    plate_stress_map: Optional[Dict[str, Any]] = None
    if any(st.kind == "plate" for st in work_spec.strokes) and len(v_stress) > 0:
        plate_stress_map = render_plate_stress_map_top(
            work_spec,
            mesh,
            v_stress,
            output_dir,
            stress_threshold_mpa=getattr(work_spec.bionic, "fenestration_stress_threshold_mpa", None),
        )

    enclosed_cavity_volume_cm3 = _compute_enclosed_cavity_volume_cm3(
        mesh, hollow_ctx, core_efficiency, percolation_audit
    )

    elapsed_s = round(time.perf_counter() - t0, 2)
    if len(mesh.faces) > 0:
        raw_comps = mesh.split(only_watertight=False)
        solid_comps = [c for c in raw_comps if (not c.is_watertight) or float(c.volume) >= -1e-6]
        conn_comps = len(solid_comps) if solid_comps else len(raw_comps)
        internal_cavities = max(0, len(raw_comps) - len(solid_comps)) if solid_comps else 0
    else:
        conn_comps = 0
        internal_cavities = 0
    hollow_req = float(getattr(spec.bionic, "hollow_wall_mm", 0.0))
    solver_meta = {
        "design_scope": design_scope,
        "print_structure_mode": print_mode,
        "internal_core_mode": orig_core_mode,
        "internal_core_modes_mix": orig_core_mix,
        "internal_core_expansion": round(orig_core_expansion, 2),
        "core_expansion_mode": orig_core_exp_mode,
        "avian_core_reinforcement": round(orig_avian_reinf, 2),
        "epiphysis_diaphysis_gradient": bool(orig_epiphysis_grad),
        "anisotropic_bending_expansion": bool(orig_aniso_bending),
        "effective_core_mode": effective_core_mode,
        "core_efficiency": core_efficiency,
        "drain_holes_cut": int(drain_holes_cut),
        "grid_resolution": [nx, ny, nz],
        "voxel_size_mm": round(voxel_mm, 2),
        "tight_bounds": [[round(b[0], 1), round(b[1], 1)] for b in bounds],
        "construction_mode": c_mode,
        "construction_modes_mix": list(getattr(spec.bionic, "construction_modes_mix", []) or []),
        "stroke_mode_hints_used": list(sdf_extra_meta.get("stroke_mode_hints_used", [])),
        "bionic_flair": round(float(getattr(spec.bionic, "bionic_flair", 0.55)), 2),
        "nozzle_mm": nozzle_mm,
        "min_wall_target_mm": wall_audit["min_wall_target_mm"],
        "measured_min_wall_mm": wall_audit["measured_min_wall_mm"],
        "median_wall_mm": wall_audit["median_wall_mm"],
        "thin_wall_pct": wall_audit["thin_wall_pct"],
        "wall_thickness_ok": wall_audit["wall_thickness_ok"],
        "wall_audit": wall_audit,
        "percolation_audit": percolation_audit,
        "trapped_pocket_count": percolation_audit["trapped_pocket_count"],
        "trapped_void_volume_cm3": percolation_audit["trapped_void_volume_cm3"],
        "enclosed_cavity_volume_cm3": enclosed_cavity_volume_cm3,
        "void_percolating": percolation_audit["void_percolating"],
        "stroke_radius_audit": stroke_radius_audit,
        "skeleton_file": str(proj_skeleton_path),
        **({"scale_model_thickening_report": scale_model_thickening_report} if scale_model_thickening_report is not None else {}),
        **({"plate_stress_map": plate_stress_map} if plate_stress_map is not None else {}),
        "bio_pattern": spec.bionic.bio_pattern,
        "bio_patterns_mix": list(getattr(spec.bionic, "bio_patterns_mix", []) or []),
        "connected_components": int(conn_comps),
        "internal_cavities": int(internal_cavities),
        "compute_time_sec": elapsed_s,
        "vertices": int(len(mesh.vertices)),
        "faces": int(len(mesh.faces)),
        "stress_concentration_kt": stress_concentration_kt,
        "stress_uniformity_index": stress_uniformity_index,
        "stress_hotspots_mm": stress_hotspots_mm,
        "low_stress_zones_mm": low_stress_zones_mm,
        "stl_path": str(stl_path),
        "obj_path": str(obj_path),
        "sdf_accel_backend": (
            "wgpu"
            if is_wgpu_compute_ready()
            else ("numba_narrow_band" if has_numba() else "numpy_narrow_band")
        ),
        **({"effective_hollow_wall_mm": round(max(voxel_mm * 1.5, hollow_req), 2)} if hollow_req > 0.05 else {}),
        **({"formwork_report": formwork_report} if formwork_report is not None else {}),
        **({"vascular_report": vascular_report} if vascular_report is not None else {}),
        **({"composite_skin_core": core_efficiency["composite_skin_core"]} if (isinstance(core_efficiency, dict) and "composite_skin_core" in core_efficiency) else {}),
        **({"tensegrity_report": tensegrity_report} if tensegrity_report is not None else {}),
        "bionic_advanced": {
            "mattheck_bio_fillet": round(b_bio_fillet, 2),
            "multiscale_hierarchy": round(b_multiscale, 2),
            "stress_streamline_ribs": round(b_streamlines, 2),
            "streamlines_traced": int(streamlines_traced),
            "organic_warp_strength": round(b_org_warp, 2),
            "bionic_fenestration": round(b_fenestration, 2),
            "fenestration_applied": bool(fenestration_applied),
            "fenestration_skip_reason": _fen_reason if (b_fenestration > 0.01 and not fenestration_applied) else None,
            "tensegrity_dual_material": bool(b_tensegrity),
            "core_fill_material": b_core_fill_mat,
            "foam_fiber_reinforcement": round(b_foam_fiber, 2),
        },
        **cad_stats,
        **fem_metrics,
    }
    _eng_fem_used = str(solver_meta.get("engine_fem_used") or "classic")
    _eng_fem_fb_pl = solver_meta.get("engine_fem_fallback_reason")
    _fb_reasons_pl: List[str] = []
    _fb_reasons_en: List[str] = []
    if engine_requested == "v2":
        if _eng_fem_used != "v2" and _eng_fem_fb_pl:
            _fb_reasons_pl.append(str(_eng_fem_fb_pl))
            _fb_reasons_en.append(str(_eng_fem_fb_pl))
        if engine_sdf_used != "v2" and engine_sdf_fallback_reason:
            _fb_reasons_pl.append(str(engine_sdf_fallback_reason))
            _fb_reasons_en.append(str(engine_sdf_fallback_reason_en or engine_sdf_fallback_reason))
    _eng_fb_used = bool(engine_requested == "v2" and (_eng_fem_used != "v2" or engine_sdf_used != "v2"))
    solver_meta.update(
        {
            "engine_requested": engine_requested,
            "engine_fem_used": _eng_fem_used,
            "engine_sdf_used": engine_sdf_used,
            "engine_sdf_path": engine_sdf_path,
            "engine_sdf_lipschitz": engine_sdf_lipschitz,
            "engine_sdf_guard": engine_sdf_guard,
            "engine_sdf_guard_time_s": engine_sdf_guard_time_s,
            "engine_used": "v2" if (engine_requested == "v2" and not _eng_fb_used) else "classic",
            "engine_fallback_used": _eng_fb_used,
            "engine_fallback_reason": ("; ".join(_fb_reasons_pl) if _fb_reasons_pl else None) if _eng_fb_used else None,
            "engine_fallback_reason_en": ("; ".join(_fb_reasons_en) if _fb_reasons_en else None) if _eng_fb_used else None,
        }
    )
    if engine_sdf_used == "v2":
        solver_meta["sdf_accel_backend"] = "sparse_block_sdf_v2"
    if len(mesh.vertices) > 0 and len(mesh.faces) > 0:
        ext_vals = [float(v) for v in mesh.extents]
        b_lo = [float(v) for v in mesh.bounds[0]]
        b_hi = [float(v) for v in mesh.bounds[1]]
        bbox_vals = [max(1.0, float(v)) for v in spec.bounding_box_mm]
        env_bounds = compute_clip_envelope(spec)
        excess_mm = [
            max(
                0.0,
                ext_vals[i] - bbox_vals[i],
                float(env_bounds[i][0]) - b_lo[i],
                b_hi[i] - float(env_bounds[i][1]),
            )
            for i in range(3)
        ]
        _fw_env = getattr(spec.bionic, "formwork", None)
        if _fw_env is not None and _fw_env.enabled and _fw_env.mode in ("removable_mold", "open_top", "modular_mold"):
            excess_mm = [0.0, 0.0, 0.0]  # the exported body is the mould, larger than the cast part by design
        excess_pct = [round(excess_mm[i] / bbox_vals[i] * 100.0, 1) for i in range(3)]
        if any(p > 1.0 for p in excess_pct):
            solver_meta["bbox_exceeded"] = True
            solver_meta["bbox_excess_pct"] = excess_pct
            over = max(range(3), key=lambda i: excess_mm[i])
            build_notices.append({**notice(
                "bbox_exceeded",
                f"Bryła wychodzi poza zadany gabaryt, najwięcej o {pl_num(f'{excess_mm[over]:.1f}')} mm w osi {'XYZ'[over]}. "
                "Jeśli gabaryt jest twardym limitem, przytnij ją (w API: bionic.clip_to_bounding_box).",
                f"The body is larger than the requested envelope, by up to {excess_mm[over]:.1f} mm along {'XYZ'[over]}. "
                "If the envelope is a hard limit, clip it (in the API: bionic.clip_to_bounding_box).", level="info"),
                "fix": {"pl": "Przytnij do gabarytu", "en": "Clip to the envelope", "patch": {"bionic": {"clip_to_bounding_box": True}}}})
            warns = list(solver_meta.get("warnings") or [])
            warns.append(
                f"Wynikowa bryła ({ext_vals[0]:.1f}×{ext_vals[1]:.1f}×{ext_vals[2]:.1f} mm; "
                f"zakres [{b_lo[0]:.1f}..{b_hi[0]:.1f}, {b_lo[1]:.1f}..{b_hi[1]:.1f}, {b_lo[2]:.1f}..{b_hi[2]:.1f}]) "
                f"przekracza zadaną kopertę bounding_box_mm ({bbox_vals[0]:.1f}×{bbox_vals[1]:.1f}×{bbox_vals[2]:.1f} mm, "
                f"zakres [{env_bounds[0][0]:.1f}..{env_bounds[0][1]:.1f}, {env_bounds[1][0]:.1f}..{env_bounds[1][1]:.1f}, "
                f"{env_bounds[2][0]:.1f}..{env_bounds[2][1]:.1f}]) o [{excess_pct[0]}%, {excess_pct[1]}%, {excess_pct[2]}%]. "
                f"Ustaw bionic.clip_to_bounding_box=true, jeśli gabaryt jest twardym limitem."
            )
            solver_meta["warnings"] = warns
        else:
            solver_meta["bbox_exceeded"] = False
            solver_meta["bbox_excess_pct"] = [0.0, 0.0, 0.0]

    extra_phase2_warns: List[str] = []
    deviating_strokes = [
        f"{a['name']} ({a['delta_pct']:+.1f}%)"
        for a in stroke_radius_audit
        if a.get("kind") in ("spine", "ring")
        and not bool(a.get("anisotropic", False))
        and abs(float(a.get("delta_pct", 0.0) or 0.0)) > 10.0
    ]
    if deviating_strokes:
        extra_phase2_warns.append(
            f"Odchyłka promienia/grubości > 10% względem zadanego wymiaru: {', '.join(deviating_strokes[:6])}."
        )
    if extra_phase2_warns:
        warns = list(solver_meta.get("warnings") or [])
        warns.extend(extra_phase2_warns)
        solver_meta["warnings"] = warns
    if rc_cal.get("active"):
        solver_meta["reality_calibration_applied"] = rc_cal
    check_cancelled()
    attach(solver_meta, [
        *build_notices,
        dropped_islands_notice,
        *_build_notices(spec, audit_mesh, solver_meta if voxel_mm <= 1.02 * voxel_wanted else {**solver_meta, "coarser_for_memory": {"wanted_mm": float(voxel_wanted), "used_mm": float(voxel_mm)}}, float(voxel_mm)),
    ])
    return mesh, solver_meta

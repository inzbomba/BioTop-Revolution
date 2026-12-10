"""Advanced bionic & organic SDF synthesis (Features 1-6), structural foams, fiber reinforcement, and composite skin+core physics."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import trimesh
from skimage.measure import marching_cubes

from biotopo.engine.topo_solver import zone_sdf
from biotopo.formwork_materials import FILL_MATERIALS
from biotopo.materials import MATERIALS, get_material
from biotopo.models import BionicSpec

FUTURE_CONCEPTUAL_MAT_IDS = {
    m_id for m_id, m in MATERIALS.items() if getattr(m, "is_future_material", False)
} | {
    "cmf_steel_foam",
    "cmf_titanium_foam",
    "graphene_aerogel_foam",
    "niti_shape_memory_foam",
}


def _smin_field(d1: np.ndarray, d2: np.ndarray, k: float | np.ndarray) -> np.ndarray:
    """Quadratic polynomial smooth-minimum supporting scalar or spatial k field."""
    k_arr = np.maximum(np.asarray(k, dtype=np.float32), np.float32(1e-4))
    h = np.clip(np.float32(0.5) + np.float32(0.5) * (d2 - d1) / k_arr, 0.0, 1.0)
    return (d2 * (np.float32(1.0) - h) + d1 * h - k_arr * h * (np.float32(1.0) - h)).astype(np.float32)


def _norm_vm(vm_highres: Optional[np.ndarray], solid_mask: np.ndarray) -> Optional[np.ndarray]:
    if vm_highres is None or vm_highres.shape != solid_mask.shape:
        return None
    vals = vm_highres[solid_mask]
    scale = float(np.percentile(vals, 92)) if vals.size > 16 else float(np.max(vm_highres))
    if scale <= 1e-6:
        return None
    return np.clip(vm_highres / scale, 0.0, 1.25).astype(np.float32)


def warp_coords_organic(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    warp_strength: float,
    scale_mm: float,
    load_dir: Tuple[float, float, float] = (0.0, 0.0, -1.0),
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Feature (4): Low-frequency 3D organic domain warping & directional growth tropism."""
    w = float(np.clip(warp_strength, 0.0, 1.0))
    if w <= 0.01:
        return X, Y, Z
    freq = (2.0 * np.pi) / max(float(scale_mm) * 2.8, 16.0)
    amp = max(float(scale_mm) * 0.42, 2.2) * w
    # Curl-like divergence-free trigonometric warp
    dx = amp * (0.65 * np.sin(freq * Y + 0.7 * np.cos(freq * Z)) + 0.35 * np.cos(freq * 1.43 * Z))
    dy = amp * (0.65 * np.sin(freq * Z + 0.7 * np.cos(freq * X)) + 0.35 * np.cos(freq * 1.37 * X))
    dz = amp * (0.65 * np.sin(freq * X + 0.7 * np.cos(freq * Y)) + 0.35 * np.cos(freq * 1.29 * Y))
    # Subtle tropism twist around load direction
    ldx, ldy, ldz = float(load_dir[0]), float(load_dir[1]), float(load_dir[2])
    trop = (0.14 * w) * np.sin(freq * 0.65 * (X * ldx + Y * ldy + Z * ldz))
    Xw = (X + dx + trop * (Y - Z) * 0.08).astype(np.float32)
    Yw = (Y + dy + trop * (Z - X) * 0.08).astype(np.float32)
    Zw = (Z + dz + trop * (X - Y) * 0.08).astype(np.float32)
    return Xw, Yw, Zw


def apply_organic_surface_warp(
    sdf: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    spec: BionicSpec,
    voxel_mm: float,
    extents: Tuple[float, float, float],
    warp_strength: float,
    load_dir: Tuple[float, float, float] = (0.0, 0.0, -1.0),
) -> np.ndarray:
    """Apply subtle organic growth undulation & tropism to the outer SDF while protecting mounting bosses."""
    w = float(np.clip(warp_strength, 0.0, 1.0))
    if w <= 0.01:
        return sdf
    freq = (2.0 * np.pi) / max(min(extents) * 0.55, 18.0)
    amp = float(np.clip(min(extents) * 0.028, 0.7, 4.5)) * w
    ldx, ldy, ldz = float(load_dir[0]), float(load_dir[1]), float(load_dir[2])
    wave = (
        0.55 * np.sin(freq * X + 0.6 * np.cos(freq * Y)) * np.cos(freq * 0.85 * Z)
        + 0.45 * np.sin(freq * 1.35 * (X * ldx + Y * ldy + Z * ldz) + 0.5 * np.sin(freq * (X - Y)))
    )
    disp = (amp * wave).astype(np.float32)
    # Protect precision mounting bosses and anchors
    taper_band = max(4.0, amp * 2.5)
    for bz in spec.zones:
        if bz.role in ("anchor", "load", "ground_contact"):
            bz_d = zone_sdf(X, Y, Z, bz, use_hole=False)
            disp = (disp * np.clip(bz_d / taper_band, 0.0, 1.0)).astype(np.float32)
    return (sdf + disp).astype(np.float32)


def apply_mattheck_bio_fillets(
    sdf: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    spec: BionicSpec,
    vm_highres: Optional[np.ndarray],
    voxel_mm: float,
    strength: float,
) -> np.ndarray:
    """Feature (1): Mattheck Bio-Fillet / Root Flare — adaptive stress-driven smooth union at structural joints."""
    s = float(np.clip(strength, 0.0, 1.0))
    if s <= 0.01:
        return sdf
    vm_norm = _norm_vm(vm_highres, sdf < 0.0)
    base_k = max(2.8, float(voxel_mm) * 2.4) * (1.0 + 2.2 * s)
    if vm_norm is not None:
        k_field = (base_k * (0.65 + 1.15 * np.clip(vm_norm, 0.0, 1.0))).astype(np.float32)
    else:
        k_field = np.float32(base_k)

    out = sdf.astype(np.float32, copy=True)
    for z in spec.zones:
        if z.role in ("anchor", "load", "ground_contact"):
            bz_sdf = zone_sdf(X, Y, Z, z, use_hole=False)
            # Only flare within a reasonable neighborhood of the boss so distant geometry stays crisp
            out = _smin_field(out, bz_sdf, k_field)
    return out


def apply_multiscale_hierarchy(
    sdf: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    spec: BionicSpec,
    vm_highres: Optional[np.ndarray],
    principal_dir_field: Optional[np.ndarray],
    scale_mm: float,
    voxel_mm: float,
    extents: Tuple[float, float, float],
    strength: float,
    warp_strength: float = 0.0,
    load_dir: Tuple[float, float, float] = (0.0, 0.0, -1.0),
) -> np.ndarray:
    """Feature (2): 2-level multiscale hierarchy (Macro load-bearing arches + Meso secondary ribs)."""
    s = float(np.clip(strength, 0.0, 1.0))
    if s <= 0.01:
        return sdf
    Xw, Yw, Zw = warp_coords_organic(X, Y, Z, warp_strength * 0.7, scale_mm, load_dir=load_dir)
    vm_norm = _norm_vm(vm_highres, sdf < 0.0)
    stress_w = (0.55 + 0.75 * np.clip(vm_norm, 0.0, 1.0)).astype(np.float32) if vm_norm is not None else np.float32(0.85)

    # Octave 1: Macro structural ribs
    s_macro = max(float(scale_mm) * 2.15, float(voxel_mm) * 7.0, 11.0)
    km = (2.0 * np.pi) / s_macro
    f_macro = np.sin(km * Xw) * np.cos(km * Yw) + np.sin(km * Yw) * np.cos(km * Zw) + np.sin(km * Zw) * np.cos(km * Xw)
    rib_macro = np.abs(f_macro) / (1.5 * km) - max(float(voxel_mm) * 1.15, 1.35 + 1.1 * s)

    # Octave 2: Meso secondary articulation ribs
    s_meso = max(float(scale_mm) * 0.78, float(voxel_mm) * 4.5, 5.5)
    kn = (2.0 * np.pi) / s_meso
    f_meso = np.cos(kn * Xw) * np.sin(kn * Zw) + np.cos(kn * Yw) * np.sin(kn * Xw) + np.cos(kn * Zw) * np.sin(kn * Yw)
    rib_meso = np.abs(f_meso) / (1.5 * kn) - max(float(voxel_mm) * 0.95, 0.85 + 0.55 * s)

    # Raise hierarchical ribs smoothly on the surface band (never floating detached in air)
    macro_h = float(np.clip(min(extents) * 0.032, 0.9, 3.8)) * s
    meso_h = macro_h * 0.52
    surf_band_macro = np.maximum(sdf - macro_h * stress_w, rib_macro)
    surf_band_meso = np.maximum(sdf - meso_h * stress_w, rib_meso)
    hier_ribs = np.minimum(surf_band_macro, surf_band_meso)

    # Protect mounting interfaces
    taper_band = max(3.5, macro_h * 2.2)
    mask_prot = np.ones_like(sdf, dtype=np.float32)
    for bz in spec.zones:
        if bz.role in ("anchor", "load", "ground_contact"):
            bz_d = zone_sdf(X, Y, Z, bz, use_hole=False)
            mask_prot = np.minimum(mask_prot, np.clip(bz_d / taper_band, 0.0, 1.0))

    blended = _smin_field(sdf, hier_ribs, max(1.4, float(voxel_mm) * 1.35))
    return (sdf * (np.float32(1.0) - mask_prot) + blended * mask_prot).astype(np.float32)


def _sample_dir_at(
    pt: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    principal_dir_field: Optional[np.ndarray],
    fallback_dir: np.ndarray,
) -> np.ndarray:
    if principal_dir_field is None or principal_dir_field.ndim != 4:
        return fallback_dir
    nx, ny, nz, _ = principal_dir_field.shape
    ix = int(np.clip(np.searchsorted(xs, pt[0]), 0, nx - 1))
    iy = int(np.clip(np.searchsorted(ys, pt[1]), 0, ny - 1))
    iz = int(np.clip(np.searchsorted(zs, pt[2]), 0, nz - 1))
    v = principal_dir_field[ix, iy, iz].astype(np.float32)
    n = float(np.linalg.norm(v))
    if n < 1e-4:
        return fallback_dir
    v = v / n
    if float(np.dot(v, fallback_dir)) < 0.0:
        v = -v
    return v


def apply_stress_streamline_ribs(
    sdf: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    spec: BionicSpec,
    vm_highres: Optional[np.ndarray],
    principal_dir_field: Optional[np.ndarray],
    voxel_mm: float,
    extents: Tuple[float, float, float],
    strength: float,
) -> Tuple[np.ndarray, int]:
    """Feature (3): Continuous organic ribs/tendons traced along principal stress streamlines (Nervi / collagen)."""
    s = float(np.clip(strength, 0.0, 1.0))
    if s <= 0.01:
        return sdf, 0

    loads = [z for z in spec.zones if z.role == "load"]
    anchors = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
    if not loads or not anchors:
        return sdf, 0

    rib_r = max(float(voxel_mm) * 1.25, float(np.clip(min(extents) * 0.036, 1.4, 4.8)) * (0.65 + 0.55 * s))
    stream_sdf = np.full_like(sdf, 1e4, dtype=np.float32)
    traced_count = 0

    # Trace curved organic force-flow streamlines connecting each load zone to each anchor (with upper/lower flange offsets)
    for lz in loads[:3]:
        p_start_base = np.array(lz.center, dtype=np.float32)
        for az in anchors[:3]:
            p_end_base = np.array(az.center, dtype=np.float32)
            span_vec = p_end_base - p_start_base
            span_len = float(np.linalg.norm(span_vec))
            if span_len < 4.0:
                continue
            span_dir = span_vec / span_len
            # Build orthogonal frame for 2 parallel flange streamlines (top + bottom tension/compression ribs)
            ref_up = np.array([0.0, 0.0, 1.0], dtype=np.float32)
            if abs(float(np.dot(span_dir, ref_up))) > 0.9:
                ref_up = np.array([0.0, 1.0, 0.0], dtype=np.float32)
            ortho = np.cross(span_dir, ref_up)
            ortho /= max(float(np.linalg.norm(ortho)), 1e-6)
            flange_dir = np.cross(ortho, span_dir)
            flange_dir /= max(float(np.linalg.norm(flange_dir)), 1e-6)

            flange_off = min(max(float(lz.radius) * 0.55, 2.5), min(extents) * 0.14)
            n_steps = 12
            step_len = span_len / float(n_steps)

            for sign in (-1.0, 1.0):
                pts: List[np.ndarray] = []
                p_cur = p_start_base + flange_dir * (sign * flange_off)
                p_tgt = p_end_base + flange_dir * (sign * flange_off)
                pts.append(p_cur.copy())
                for step_i in range(1, n_steps):
                    t_frac = step_i / float(n_steps)
                    to_tgt = p_tgt - p_cur
                    rem = float(np.linalg.norm(to_tgt))
                    if rem < 1e-3:
                        break
                    dir_tgt = to_tgt / rem
                    p_dir = _sample_dir_at(p_cur, xs, ys, zs, principal_dir_field, dir_tgt)
                    # Blend principal stress direction with target pull so streamline always lands cleanly on anchor
                    w_field = 0.55 * (1.0 - t_frac) * s
                    move_dir = dir_tgt * (1.0 - w_field) + p_dir * w_field
                    move_dir /= max(float(np.linalg.norm(move_dir)), 1e-6)
                    # Arching curvature proportional to sin(pi*t)
                    arch = flange_dir * (sign * flange_off * 0.25 * np.sin(np.pi * t_frac) * s)
                    p_cur = p_cur + move_dir * min(step_len, rem) + arch * 0.15
                    pts.append(p_cur.copy())
                pts.append(p_tgt.copy())

                # Rasterize polyline segments into SDF (fast vectorized capsule distance)
                for seg_i in range(len(pts) - 1):
                    a = pts[seg_i]
                    b = pts[seg_i + 1]
                    ab = b - a
                    ab_len2 = float(np.dot(ab, ab)) + 1e-6
                    t_proj = np.clip(
                        ((X - a[0]) * ab[0] + (Y - a[1]) * ab[1] + (Z - a[2]) * ab[2]) / np.float32(ab_len2),
                        0.0,
                        1.0,
                    )
                    dx_s = X - (a[0] + t_proj * ab[0])
                    dy_s = Y - (a[1] + t_proj * ab[1])
                    dz_s = Z - (a[2] + t_proj * ab[2])
                    d_seg = np.sqrt(dx_s * dx_s + dy_s * dy_s + dz_s * dz_s) - np.float32(rib_r)
                    stream_sdf = np.minimum(stream_sdf, d_seg.astype(np.float32))
                traced_count += 1

    if traced_count == 0:
        return sdf, 0

    # Keep streamline ribs anchored onto/near the structural body (within 1.8 * rib_r of body) so they never detach
    anchored_stream = np.maximum(stream_sdf, sdf - np.float32(rib_r * 1.45))
    out = _smin_field(sdf, anchored_stream, max(1.6, float(voxel_mm) * 1.6))
    return out, traced_count


def apply_bionic_fenestration(
    sdf: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    spec: BionicSpec,
    vm_highres: Optional[np.ndarray],
    voxel_mm: float,
    extents: Tuple[float, float, float],
    strength: float,
) -> Tuple[np.ndarray, bool]:
    """Feature (5): Smooth bionic windows (fenestrations) in low-stress webs with a raised reinforcing rim."""
    s = float(np.clip(strength, 0.0, 1.0))
    apply_bionic_fenestration.last_reason = None  # type: ignore[attr-defined]
    if s <= 0.01:
        return sdf, False

    vm_norm = _norm_vm(vm_highres, sdf < 0.0)
    if vm_norm is None:
        apply_bionic_fenestration.last_reason = "no_stress_field"  # type: ignore[attr-defined]
        return sdf, False

    # Window openings only in genuinely low-stress regions away from precision zones
    win_scale = max(float(min(extents)) * (0.42 - 0.14 * s), float(voxel_mm) * 8.0, 12.0)
    kw = (2.0 * np.pi) / win_scale
    # Organic smooth periodic bubbles
    cell_field = (
        np.cos(kw * X) * np.cos(kw * Y)
        + np.cos(kw * Y) * np.cos(kw * Z)
        + np.cos(kw * Z) * np.cos(kw * X)
    ).astype(np.float32)

    # Low-stress mask (0 = high stress/protected, 1 = safe to fenestrate)
    stress_thresh = 0.24 + 0.26 * s
    low_stress_w = np.clip((np.float32(stress_thresh) - vm_norm) / np.float32(max(stress_thresh, 0.1)), 0.0, 1.0)

    # Protect anchor/load/ground_contact bosses with generous safety collar
    boss_guard = max(6.0, float(min(extents)) * 0.14)
    for bz in spec.zones:
        if bz.role in ("anchor", "load", "ground_contact"):
            bz_d = zone_sdf(X, Y, Z, bz, use_hole=False)
            low_stress_w = (low_stress_w * np.clip((bz_d - np.float32(boss_guard * 0.4)) / np.float32(boss_guard), 0.0, 1.0)).astype(np.float32)

    # Carve smooth windows where cell_field > cutoff AND low_stress_w is strong
    win_cut_mm = (cell_field - np.float32(0.82 - 0.42 * s)) * np.float32(win_scale * 0.24) * low_stress_w
    if float(np.max(win_cut_mm)) < float(voxel_mm) * 1.1:
        # No low-stress web far enough from anchors/loads: the part is too compact or fully loaded for windows.
        apply_bionic_fenestration.last_reason = "no_low_stress_web"  # type: ignore[attr-defined]
        return sdf, False

    # Raised reinforcing rim ("rant") around every carved window perimeter
    rim_w = max(float(voxel_mm) * 2.2, 2.2)
    rim_h = max(float(voxel_mm) * 1.1, 1.0 + 1.4 * s)
    rim_boost = (np.exp(-((win_cut_mm / np.float32(rim_w)) ** 2)) * np.float32(rim_h) * low_stress_w).astype(np.float32)

    sdf_with_rim = (sdf - rim_boost).astype(np.float32)
    # Smoothly subtract the fenestration voids (win_cut_mm > 0 means void)
    carved = np.maximum(sdf_with_rim, win_cut_mm).astype(np.float32)
    # Never delete more than 45% of the solid body (safety guard)
    orig_v = max(1, int(np.count_nonzero(sdf < 0.0)))
    new_v = int(np.count_nonzero(carved < 0.0))
    if new_v < int(orig_v * 0.55):
        apply_bionic_fenestration.last_reason = "would_remove_over_45pct"  # type: ignore[attr-defined]
        return sdf, False
    return carved, True


def build_structural_foam_sdf(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    scale_mm: float,
    voxel_mm: float,
    max_dim_mm: float,
    wall_t_mm: float,
    porosity: float = 0.55,
    fiber_reinforcement: float = 0.0,
    principal_dir_field: Optional[np.ndarray] = None,
    load_dir: Tuple[float, float, float] = (0.0, 0.0, -1.0),
    active_mask: Optional[np.ndarray] = None,
    warp_strength: float = 0.25,
) -> np.ndarray:
    """
    Stochastic closed/open-cell structural foam SDF (PU foam / Alporas / Composite Metal Foam CMF hollow spheres),
    optionally reinforced with continuous directional fiber strands (CF/GF/CNT).
    """
    Xw, Yw, Zw = warp_coords_organic(X, Y, Z, max(0.18, float(warp_strength)), scale_mm, load_dir=load_dir)
    eff_scale = max(float(scale_mm) * 1.18, 4.8 * float(voxel_mm), float(max_dim_mm) * 0.024, 6.5)

    out = np.full(X.shape, 20.0, dtype=np.float32)
    mask = np.ones(X.shape, dtype=bool) if active_mask is None else active_mask
    if not np.any(mask):
        return out

    # Fast 3D jittered hollow-sphere / Voronoi bubble foam (inspired by CMF & closed-cell PU foam)
    gx = (Xw[mask] / eff_scale).astype(np.float32)
    gy = (Yw[mask] / eff_scale).astype(np.float32)
    gz = (Zw[mask] / eff_scale).astype(np.float32)
    ix = np.floor(gx).astype(np.int64)
    iy = np.floor(gy).astype(np.int64)
    iz = np.floor(gz).astype(np.int64)

    d1 = np.full(gx.shape, 1e6, dtype=np.float32)
    d2 = np.full(gx.shape, 1e6, dtype=np.float32)
    for ox in (-1, 0, 1):
        cx = ix + ox
        hx_part = cx * 73856093
        for oy in (-1, 0, 1):
            cy = iy + oy
            hxy_part = hx_part ^ (cy * 19349663)
            for oz in (-1, 0, 1):
                cz = iz + oz
                h = (hxy_part ^ (cz * 83492791)) & 0xFFFF
                jx = cx.astype(np.float32) + 0.18 + 0.64 * ((h & 31).astype(np.float32) / 31.0)
                jy = cy.astype(np.float32) + 0.18 + 0.64 * (((h >> 5) & 31).astype(np.float32) / 31.0)
                jz = cz.astype(np.float32) + 0.18 + 0.64 * (((h >> 10) & 31).astype(np.float32) / 31.0)
                dist = np.sqrt((gx - jx) ** 2 + (gy - jy) ** 2 + (gz - jz) ** 2)
                m1 = dist < d1
                m2 = (~m1) & (dist < d2)
                d2 = np.where(m1, d1, np.where(m2, dist, d2))
                d1 = np.where(m1, dist, d1)

    # Foam cell walls (Plateau borders + bubble membranes): (d2 - d1) == 0 at cell boundaries
    por_c = float(np.clip(porosity, 0.25, 0.86))
    wall_half = max(float(voxel_mm) * 1.05, float(wall_t_mm) * (0.48 - 0.22 * (por_c - 0.35)))
    cell_wall_d = (d2 - d1) * np.float32(eff_scale * 0.50) - np.float32(wall_half)
    out[mask] = cell_wall_d.astype(np.float32)

    # Optional directional fiber reinforcement strands inside the foam matrix
    fib = float(np.clip(fiber_reinforcement, 0.0, 1.0))
    if fib > 0.02:
        ldx, ldy, ldz = float(load_dir[0]), float(load_dir[1]), float(load_dir[2])
        # Construct orthonormal basis (u, v) perpendicular to primary load/fiber direction
        ref = np.array([0.0, 0.0, 1.0], dtype=np.float32)
        d_vec = np.array([ldx, ldy, ldz], dtype=np.float32)
        d_vec /= max(float(np.linalg.norm(d_vec)), 1e-6)
        if abs(float(np.dot(d_vec, ref))) > 0.9:
            ref = np.array([0.0, 1.0, 0.0], dtype=np.float32)
        u_vec = np.cross(d_vec, ref)
        u_vec /= max(float(np.linalg.norm(u_vec)), 1e-6)
        v_vec = np.cross(d_vec, u_vec)
        v_vec /= max(float(np.linalg.norm(v_vec)), 1e-6)

        u_c = Xw * u_vec[0] + Yw * u_vec[1] + Zw * u_vec[2]
        v_c = Xw * v_vec[0] + Yw * v_vec[1] + Zw * v_vec[2]
        w_c = Xw * d_vec[0] + Yw * d_vec[1] + Zw * d_vec[2]

        f_pitch = max(eff_scale * (1.35 - 0.55 * fib), float(voxel_mm) * 5.2, 6.0)
        kf = (2.0 * np.pi) / f_pitch
        fib_r = max(float(voxel_mm) * 1.02, wall_half * (0.85 + 0.45 * fib))
        # Primary load-aligned fibers + secondary cross-tie fibers
        d_fib_main = np.sqrt(np.sin(kf * u_c) ** 2 + np.sin(kf * v_c) ** 2) * np.float32(f_pitch / (2.0 * np.pi)) - np.float32(fib_r)
        d_fib_cross = np.sqrt(np.sin(kf * 0.72 * w_c) ** 2 + np.sin(kf * 0.72 * u_c) ** 2) * np.float32(f_pitch / (1.44 * np.pi)) - np.float32(fib_r * 0.82)
        fiber_sdf = np.minimum(d_fib_main, d_fib_cross).astype(np.float32)
        out = np.minimum(out, fiber_sdf).astype(np.float32)

    return out


def compute_composite_skin_core_report(
    spec: BionicSpec,
    skin_voxels: int,
    core_voxels: int,
    envelope_voxels: int,
    voxel_mm: float,
) -> Optional[Dict[str, Any]]:
    """Compute real physical properties for a Composite Skin + Core pairing (e.g. Metal outer skin + PU/CMF foam core)."""
    core_mat_id = str(getattr(spec.bionic, "core_fill_material", "same") or "same").strip().lower()
    if core_mat_id in ("", "same", "none"):
        return None

    skin_mat = get_material(spec.material)
    if core_mat_id in MATERIALS:
        cm = MATERIALS[core_mat_id]
        core_name = cm.name
        core_density = float(cm.density_kg_m3)
        core_E = float(cm.E_mpa)
        core_yield = float(cm.yield_mpa)
    elif core_mat_id in FILL_MATERIALS:
        fm = FILL_MATERIALS[core_mat_id]
        core_name = fm.name
        core_density = float(fm.density_kg_m3)
        core_E = float(fm.E_mpa)
        core_yield = float(fm.yield_mpa)
    else:
        return None

    vox_cm3 = (float(voxel_mm) ** 3) / 1000.0
    skin_vol_cm3 = max(0.0, float(skin_voxels) * vox_cm3)
    core_vol_cm3 = max(0.0, float(core_voxels) * vox_cm3)
    env_vol_cm3 = max(skin_vol_cm3 + core_vol_cm3, float(envelope_voxels) * vox_cm3, 1e-4)

    skin_mass_g = skin_vol_cm3 * (float(skin_mat.density_kg_m3) / 1000.0)
    core_mass_g = core_vol_cm3 * (core_density / 1000.0)
    total_mass_g = skin_mass_g + core_mass_g
    monolith_skin_mass_g = env_vol_cm3 * (float(skin_mat.density_kg_m3) / 1000.0)

    eff_density = (total_mass_g / max(skin_vol_cm3 + core_vol_cm3, 1e-4)) * 1000.0
    mass_saving_pct = round(max(0.0, (1.0 - total_mass_g / max(monolith_skin_mass_g, 1e-4)) * 100.0), 1)

    # Sandwich composite specific stiffness estimate (skin carries outer bending moment, core prevents buckling & carries shear)
    skin_frac = skin_vol_cm3 / max(skin_vol_cm3 + core_vol_cm3, 1e-4)
    core_frac = 1.0 - skin_frac
    e_eff = float(skin_mat.E_mpa) * (0.82 * (1.0 - (1.0 - skin_frac) ** 2.2) + 0.18 * skin_frac) + core_E * core_frac
    spec_stiff_ratio = round(
        float(np.clip((e_eff / max(eff_density, 1.0)) / max(float(skin_mat.E_mpa) / max(float(skin_mat.density_kg_m3), 1.0), 1e-4), 0.3, 4.5)),
        2,
    )

    is_future = core_mat_id in FUTURE_CONCEPTUAL_MAT_IDS
    return {
        "skin_material_id": skin_mat.id,
        "skin_material_name": skin_mat.name,
        "core_material_id": core_mat_id,
        "core_material_name": core_name,
        "core_material_tier": "future_conceptual" if is_future else "existing_industrial",
        "skin_volume_cm3": round(skin_vol_cm3, 2),
        "core_volume_cm3": round(core_vol_cm3, 2),
        "skin_mass_g": round(skin_mass_g, 1),
        "core_mass_g": round(core_mass_g, 1),
        "total_composite_mass_g": round(total_mass_g, 1),
        "monolith_skin_mass_g": round(monolith_skin_mass_g, 1),
        "mass_saving_vs_monolith_skin_pct": mass_saving_pct,
        "effective_density_kg_m3": round(eff_density, 1),
        "effective_E_mpa": round(e_eff, 1),
        "core_yield_mpa": round(core_yield, 1),
        "specific_stiffness_gain_x": spec_stiff_ratio,
    }


def build_tensegrity_dual_meshes(
    sdf: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    spec: BionicSpec,
    vm_highres: Optional[np.ndarray],
    rho_fem: Optional[np.ndarray],
    output_dir: Path,
) -> Optional[Dict[str, Any]]:
    """
    Feature (6): Dual-Material 'Muscle + Bone' (Tensegrity) splitter.
    Splits solid geometry into rigid compression skeleton (high stress/density + anchor/load bosses)
    and flexible tension tendons/webbing (moderate/low stress peripheral regions) and exports dual STLs + ZIP.
    """
    solid_mask = sdf < 0.0
    total_vox = int(np.count_nonzero(solid_mask))
    if total_vox < 64:
        return None

    dx = float(xs[1] - xs[0])
    dy = float(ys[1] - ys[0])
    dz = float(zs[1] - zs[0])
    origin = np.array([float(xs[0]), float(ys[0]), float(zs[0])], dtype=np.float32)

    vm_norm = _norm_vm(vm_highres, solid_mask)
    if vm_norm is not None:
        # High stress (>= 45th percentile) -> rigid bone/skeleton; lower stress -> flexible muscle/tendon
        thresh = float(np.percentile(vm_norm[solid_mask], 42))
        rigidity_field = (vm_norm - np.float32(thresh)).astype(np.float32)
    elif rho_fem is not None and rho_fem.shape == sdf.shape:
        thresh = float(np.percentile(rho_fem[solid_mask], 42))
        rigidity_field = (rho_fem - np.float32(thresh)).astype(np.float32)
    else:
        return None

    # Scale rigidity_field to mm-like SDF scale for clean marching cubes iso-surface
    split_scale = max(dx, dy, dz) * 3.0
    split_sdf = (rigidity_field * np.float32(split_scale)).astype(np.float32)

    # Rigid skeleton: sdf < 0 AND split_sdf >= 0 (i.e. max(sdf, -split_sdf) < 0)
    skel_sdf = np.maximum(sdf, -split_sdf).astype(np.float32)
    # Flexible tendons: sdf < 0 AND split_sdf < 0 (i.e. max(sdf, split_sdf) < 0)
    tend_sdf = np.maximum(sdf, split_sdf).astype(np.float32)

    skel_vox = int(np.count_nonzero(skel_sdf < 0.0))
    tend_vox = int(np.count_nonzero(tend_sdf < 0.0))
    if skel_vox < 24 or tend_vox < 24:
        return None

    def _extract_part(field: np.ndarray) -> Optional[trimesh.Trimesh]:
        if float(np.min(field)) >= 0.0 or float(np.max(field)) <= 0.0:
            return None
        v, f, _, _ = marching_cubes(field, level=0.0, spacing=(dx, dy, dz))
        v = v + origin
        m = trimesh.Trimesh(vertices=v, faces=f, process=True)
        return m if len(m.faces) > 0 else None

    skel_mesh = _extract_part(skel_sdf)
    tend_mesh = _extract_part(tend_sdf)
    if skel_mesh is None or tend_mesh is None:
        return None

    output_dir.mkdir(parents=True, exist_ok=True)
    skel_path = output_dir / "latest_skeleton.stl"
    tend_path = output_dir / "latest_tendons.stl"
    zip_path = output_dir / "tensegrity_dual_material.zip"

    skel_mesh.export(str(skel_path))
    tend_mesh.export(str(tend_path))

    skin_mat = get_material(spec.material)
    tendon_mat = get_material("tpu")
    readme = (
        f"BioTop Studio — Dual-Material Tensegrity (Muscle + Bone)\n"
        f"Project: {spec.project_name}\n"
        f"1. skeleton_bone.stl : Rigid compression skeleton ({skin_mat.name}) — {round(100.0 * skel_vox / total_vox, 1)}% vol\n"
        f"2. tendons_muscle.stl: Flexible tension tendons ({tendon_mat.name}) — {round(100.0 * tend_vox / total_vox, 1)}% vol\n"
        f"Import both STL files aligned to origin in your multi-material slicer (e.g. Bambu Studio / PrusaSlicer / OrcaSlicer).\n"
    )
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(skel_path, arcname="skeleton_bone.stl")
        zf.write(tend_path, arcname="tendons_muscle.stl")
        zf.writestr("README.txt", readme)

    return {
        "enabled": True,
        "skeleton_volume_pct": round(100.0 * skel_vox / total_vox, 1),
        "tendon_volume_pct": round(100.0 * tend_vox / total_vox, 1),
        "skeleton_material": skin_mat.name,
        "tendon_material": tendon_mat.name,
        "skeleton_faces": int(len(skel_mesh.faces)),
        "tendon_faces": int(len(tend_mesh.faces)),
        "zip_available": True,
        "zip_path": str(zip_path),
    }

"""Advanced bionic & organic SDF synthesis (Features 1-6), structural foams, fiber reinforcement, and composite skin+core physics."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import trimesh
from skimage.measure import marching_cubes

from biotopo.engine.topo_solver import _stroke_sdf_single, inset_explicit_plate, zone_sdf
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

    from biotopo.engine.topo_solver import _load_zone_adds_boss

    plates = [st for st in spec.strokes if st.kind == "plate"]
    out = sdf.astype(np.float32, copy=True)
    for z in spec.zones:
        # A load that is only a force has no body to flare from: its whole zone used to become a cushion on the back and to fill the openings in it.
        if z.role in ("anchor", "ground_contact") or (z.role == "load" and _load_zone_adds_boss(z, plates)):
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


def _axis_is_ascending(axis: np.ndarray) -> bool:
    arr = np.asarray(axis)
    if arr.ndim != 1 or arr.size == 0:
        return False
    return bool(np.all(np.diff(arr) >= 0))


def _capsule_dist(
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    a: np.ndarray,
    b: np.ndarray,
    rib_r: float,
) -> np.ndarray:
    """Signed distance to a capsule (segment a-b, radius rib_r) on the (sub-)grid X, Y, Z (float32 arithmetic)."""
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
    return d_seg.astype(np.float32)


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
    band_mm: Optional[float] = None,
    windowed: bool = True,
) -> Tuple[np.ndarray, int]:
    """Feature (3): Continuous organic ribs/tendons traced along principal stress streamlines (Nervi / collagen).

    D7: every capsule segment is evaluated only on the index window (AABB slice) of the grid that can be closer than
    ``rib_r + k_smin + band`` to the segment, instead of on the whole 3-D grid; the smooth-union with the body is
    evaluated only inside the union of the windows. The result is bit-identical to the full-grid evaluation for every
    voxel with ``sdf <= band`` (``band_mm``, default ``max(12 mm, 0.15 * max(extents))``) - in particular in the rib band
    and at the surface; farther away the original code only shifted already-positive far-field values.
    ``windowed=False`` restores the full-grid evaluation (reference path).
    """
    s = float(np.clip(strength, 0.0, 1.0))
    if s <= 0.01:
        return sdf, 0

    loads = [z for z in spec.zones if z.role == "load"]
    anchors = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
    if not loads or not anchors:
        return sdf, 0

    rib_r = max(float(voxel_mm) * 1.25, float(np.clip(min(extents) * 0.036, 1.4, 4.8)) * (0.65 + 0.55 * s))
    stream_sdf = None  # only allocated for the full-grid reference path
    seg_list: List[Tuple[np.ndarray, np.ndarray]] = []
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

                # Collect polyline segments; capsule distances are rasterised after tracing
                for seg_i in range(len(pts) - 1):
                    seg_list.append((pts[seg_i], pts[seg_i + 1]))
                traced_count += 1

    if traced_count == 0:
        return sdf, 0

    smin_k = max(1.6, float(voxel_mm) * 1.6)
    grid_ok = (
        windowed
        and X.ndim == 3
        and X.shape == (len(xs), len(ys), len(zs))
        and Y.shape == X.shape
        and Z.shape == X.shape
        and sdf.shape == X.shape
        and _axis_is_ascending(xs)
        and _axis_is_ascending(ys)
        and _axis_is_ascending(zs)
    )

    if not grid_ok:
        stream_sdf = np.full_like(sdf, 1e4, dtype=np.float32)
        for a, b in seg_list:
            stream_sdf = np.minimum(stream_sdf, _capsule_dist(X, Y, Z, a, b, rib_r))
        # Keep streamline ribs anchored onto/near the structural body (within 1.8 * rib_r of body) so they never detach
        anchored_stream = np.maximum(stream_sdf, sdf - np.float32(rib_r * 1.45))
        out = _smin_field(sdf, anchored_stream, smin_k)
        return out, traced_count

    band = float(band_mm) if band_mm is not None else max(12.0, 0.15 * float(max(extents)))
    reach = rib_r + smin_k + max(band, 0.0)
    windows: List[Tuple[slice, slice, slice]] = []
    segs_in: List[Tuple[np.ndarray, np.ndarray]] = []
    for a, b in seg_list:
        lo = np.minimum(a, b) - reach
        hi = np.maximum(a, b) + reach
        sl = (
            slice(int(np.searchsorted(xs, lo[0], side="left")), int(np.searchsorted(xs, hi[0], side="right"))),
            slice(int(np.searchsorted(ys, lo[1], side="left")), int(np.searchsorted(ys, hi[1], side="right"))),
            slice(int(np.searchsorted(zs, lo[2], side="left")), int(np.searchsorted(zs, hi[2], side="right"))),
        )
        if sl[0].stop <= sl[0].start or sl[1].stop <= sl[1].start or sl[2].stop <= sl[2].start:
            continue
        windows.append(sl)
        segs_in.append((a, b))
    if not windows:
        return sdf.astype(np.float32, copy=True), traced_count

    u0 = tuple(min(w[ax].start for w in windows) for ax in range(3))
    u1 = tuple(max(w[ax].stop for w in windows) for ax in range(3))
    ub = (slice(u0[0], u1[0]), slice(u0[1], u1[1]), slice(u0[2], u1[2]))
    local = np.full((u1[0] - u0[0], u1[1] - u0[1], u1[2] - u0[2]), 1e4, dtype=np.float32)
    for (a, b), w in zip(segs_in, windows):
        lw = (
            slice(w[0].start - u0[0], w[0].stop - u0[0]),
            slice(w[1].start - u0[1], w[1].stop - u0[1]),
            slice(w[2].start - u0[2], w[2].stop - u0[2]),
        )
        np.minimum(local[lw], _capsule_dist(X[w], Y[w], Z[w], a, b, rib_r), out=local[lw])

    # Keep streamline ribs anchored onto/near the structural body (within 1.8 * rib_r of body) so they never detach
    sdf_ub = sdf[ub]
    anchored_stream = np.maximum(local, sdf_ub - np.float32(rib_r * 1.45))
    out = sdf.astype(np.float32, copy=True)
    out[ub] = _smin_field(sdf_ub, anchored_stream, smin_k)
    return out, traced_count


def _is_cellular_foam_material(mat_id: str) -> bool:
    """Return True ONLY when `mat_id` represents a cellular/aerogel/CMF foam material."""
    mid = str(mat_id or "").strip().lower()
    if not mid or mid in ("same", "none"):
        return False
    if any(tok in mid for tok in ("foam", "cmf", "aerogel")):
        return True
    fm = FILL_MATERIALS.get(mid)
    if fm is not None and getattr(fm, "family", "") == "foam":
        return True
    mat = MATERIALS.get(mid)
    if mat is not None and "foam" in str(getattr(mat, "process", "")).lower():
        return True
    return False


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
    """Feature (5): Smooth bionic windows (fenestrations) in low-stress webs/plates with a raised reinforcing rim."""
    s = float(np.clip(strength, 0.0, 1.0))
    apply_bionic_fenestration.last_reason = None  # type: ignore[attr-defined]
    if s <= 0.01:
        return sdf, False

    solid_mask = sdf < 0.0
    if vm_highres is None or vm_highres.shape != solid_mask.shape or not np.any(solid_mask):
        apply_bionic_fenestration.last_reason = "no_stress_field"  # type: ignore[attr-defined]
        return sdf, False

    plate_strokes = [st for st in spec.strokes if st.kind == "plate" and len(st.points) >= 1]
    spine_strokes = [st for st in spec.strokes if st.kind == "spine" and len(st.points) >= 1]
    thresh_mpa_cfg = getattr(spec.bionic, "fenestration_stress_threshold_mpa", None)
    max_area_pct = float(np.clip(getattr(spec.bionic, "fenestration_max_area_pct", 25.0) or 25.0, 1.0, 75.0))

    if plate_strokes:
        plate_sdf = np.full(X.shape, 1e6, dtype=np.float32)
        plate_inner_mask = np.zeros(X.shape, dtype=bool)
        rim_w_guard = max(float(voxel_mm) * 2.4, 4.0)
        for pst in plate_strokes:
            plate_sdf = np.minimum(plate_sdf, _stroke_sdf_single(X, Y, Z, pst))
            if min(float(pst.radius_start), float(pst.radius_end)) > rim_w_guard * 1.8:
                pst_in = pst.model_copy(
                    update={
                        "radius_start": max(1.0, float(pst.radius_start) - rim_w_guard),
                        "radius_end": max(1.0, float(pst.radius_end) - rim_w_guard),
                        "flatten_z": max(float(pst.flatten_z), 0.25),
                        **inset_explicit_plate(pst, rim_w_guard, thicken=1.5),
                    }
                )
                plate_inner_mask |= _stroke_sdf_single(X, Y, Z, pst_in) < 0.0
            else:
                plate_inner_mask |= plate_sdf <= max(float(voxel_mm) * 0.6, 0.5)

        plate_solid_mask = solid_mask & (plate_sdf <= max(float(voxel_mm) * 0.6, 0.5))
        if not np.any(plate_solid_mask):
            apply_bionic_fenestration.last_reason = "no_plate_solid"  # type: ignore[attr-defined]
            return sdf, False

        spine_guard_sdf = np.full(X.shape, 1e6, dtype=np.float32)
        for sst in spine_strokes:
            spine_guard_sdf = np.minimum(spine_guard_sdf, _stroke_sdf_single(X, Y, Z, sst))
        junction_guard = max(float(voxel_mm) * 2.4, 4.0)

        plate_mask = plate_solid_mask & plate_inner_mask & (spine_guard_sdf > junction_guard)
        if not np.any(plate_mask):
            plate_mask = plate_solid_mask & (spine_guard_sdf > junction_guard * 0.5)
        if not np.any(plate_mask):
            apply_bionic_fenestration.last_reason = "no_low_stress_web"  # type: ignore[attr-defined]
            return sdf, False

        vm_plate = vm_highres[plate_mask]
        if thresh_mpa_cfg is not None:
            stress_cut_mpa = float(thresh_mpa_cfg)
        else:
            q_pct = float(np.clip(max_area_pct * (0.85 + 0.75 * s), 18.0, 65.0))
            stress_cut_mpa = float(np.percentile(vm_plate, q_pct))
            if stress_cut_mpa <= 1e-6:
                stress_cut_mpa = float(np.max(vm_plate)) + 1e-3

        denom = max(stress_cut_mpa, float(np.percentile(vm_plate, 50)) if vm_plate.size > 0 else 1.0, 1e-3)
        low_stress_w = np.clip((np.float32(stress_cut_mpa) - vm_highres) / np.float32(denom), 0.0, 1.0).astype(np.float32)
        low_stress_w = np.where(plate_mask, low_stress_w, np.float32(0.0)).astype(np.float32)

        boss_guard = max(6.0, float(min(extents)) * 0.10)
        for bz in spec.zones:
            if bz.role in ("anchor", "ground_contact") or (
                bz.role == "load" and getattr(bz, "add_solid_boss", None) is not False and bz.hole_radius > 0.0
            ):
                bz_d = zone_sdf(X, Y, Z, bz, use_hole=False)
                low_stress_w = (low_stress_w * np.clip((bz_d - np.float32(boss_guard * 0.4)) / np.float32(boss_guard), 0.0, 1.0)).astype(np.float32)

        plate_pts_xs = X[plate_solid_mask]
        plate_pts_ys = Y[plate_solid_mask]
        plate_span = max(
            float(np.max(plate_pts_xs) - np.min(plate_pts_xs)) if plate_pts_xs.size else float(extents[0]),
            float(np.max(plate_pts_ys) - np.min(plate_pts_ys)) if plate_pts_ys.size else float(extents[1]),
            12.0,
        )
        win_scale = max(min(plate_span * (0.28 - 0.10 * s), float(min(extents)) * 0.42), float(voxel_mm) * 7.0, 12.0)
        kw = (2.0 * np.pi) / win_scale
        cell_field = (
            np.cos(kw * X) * np.cos(kw * Y)
            + np.cos(kw * Y) * np.cos(kw * Z)
            + np.cos(kw * Z) * np.cos(kw * X)
        ).astype(np.float32)

        rim_w = max(float(voxel_mm) * 2.2, 2.2)
        rim_h = max(float(voxel_mm) * 1.1, 1.0 + 1.4 * s)
        plate_vox = max(1, int(np.count_nonzero(plate_solid_mask)))

        cutoff = 0.82 - 0.42 * s
        best_carved: Optional[np.ndarray] = None
        for _step in range(8):
            win_cut_mm = (cell_field - np.float32(cutoff)) * np.float32(win_scale * 0.24) * low_stress_w
            if float(np.max(win_cut_mm)) < float(voxel_mm) * 0.9:
                break
            rim_boost = (np.exp(-((win_cut_mm / np.float32(rim_w)) ** 2)) * np.float32(rim_h) * low_stress_w).astype(np.float32)
            sdf_with_rim = (sdf - rim_boost).astype(np.float32)
            carved = np.maximum(sdf_with_rim, win_cut_mm).astype(np.float32)
            removed_plate_vox = int(np.count_nonzero(plate_solid_mask & (carved >= 0.0)))
            removed_pct = 100.0 * removed_plate_vox / plate_vox
            if removed_pct <= max_area_pct:
                if removed_plate_vox >= max(4, int(0.005 * plate_vox)):
                    best_carved = carved
                break
            cutoff += 0.16

        if best_carved is None:
            apply_bionic_fenestration.last_reason = "no_low_stress_web"  # type: ignore[attr-defined]
            return sdf, False
        return best_carved, True

    vm_norm = _norm_vm(vm_highres, solid_mask)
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
    if thresh_mpa_cfg is not None:
        vm_pos = vm_highres[solid_mask]
        scale_ref = float(np.percentile(vm_pos, 92)) if vm_pos.size > 16 else float(np.max(vm_highres))
        stress_thresh = float(np.clip(float(thresh_mpa_cfg) / max(scale_ref, 1e-4), 0.05, 0.95))
    else:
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
    orig_v = max(1, int(np.count_nonzero(solid_mask)))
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

    is_foam = _is_cellular_foam_material(core_mat_id)
    foam_fiber = max(0.0, min(1.0, float(getattr(spec.bionic, "foam_fiber_reinforcement", 0.0) or 0.0)))
    if is_foam and foam_fiber > 0.0:
        core_E *= 1.0 + 1.8 * foam_fiber
        core_yield *= 1.0 + 1.2 * foam_fiber
        core_density *= 1.0 + 0.15 * foam_fiber

    vox_cm3 = (float(voxel_mm) ** 3) / 1000.0
    skin_vol_cm3 = max(0.0, float(skin_voxels) * vox_cm3)
    core_vol_cm3 = max(0.0, float(core_voxels) * vox_cm3)
    env_vol_cm3 = max(skin_vol_cm3 + core_vol_cm3, float(envelope_voxels) * vox_cm3, 1e-4)
    cavity_vol_cm3 = max(core_vol_cm3, env_vol_cm3 - skin_vol_cm3)

    rho_skin = float(skin_mat.density_kg_m3) / 1000.0
    rho_core = core_density / 1000.0
    skin_mass_g = skin_vol_cm3 * rho_skin
    core_mass_g = cavity_vol_cm3 * rho_core
    total_mass_g = skin_mass_g + core_mass_g
    monolith_skin_mass_g = env_vol_cm3 * rho_skin

    total_vol_cm3 = max(skin_vol_cm3 + cavity_vol_cm3, 1e-4)
    eff_density = (total_mass_g / total_vol_cm3) * 1000.0
    mass_delta_pct = round(((total_mass_g - monolith_skin_mass_g) / max(monolith_skin_mass_g, 1e-4)) * 100.0, 1)
    mass_saving_pct = round(max(0.0, -mass_delta_pct), 1)

    # Exact Voigt-bounded Hashin-Shtrikman blend matching formwork_materials.py
    w_skin = skin_vol_cm3 / total_vol_cm3
    w_core = 1.0 - w_skin
    E_skin = float(skin_mat.E_mpa)
    E_voigt = w_skin * E_skin + w_core * core_E
    if abs(core_E - E_skin) < 1e-6:
        e_eff = E_skin
    else:
        d_hs = core_E * w_skin + E_skin * (1.0 + w_core)
        E_hs = E_skin * (E_skin * w_skin + core_E * (1.0 + w_core)) / max(d_hs, 1e-6)
        if core_E <= E_skin:
            E_cand = max(E_hs, w_skin * E_skin + 0.85 * w_core * core_E)
        else:
            E_cand = E_hs
        e_eff = min(E_cand, E_voigt)

    spec_stiff_ratio = round(
        float(np.clip((e_eff / max(eff_density, 1.0)) / max(E_skin / max(float(skin_mat.density_kg_m3), 1.0), 1e-4), 0.3, 4.5)),
        2,
    )

    is_future = core_mat_id in FUTURE_CONCEPTUAL_MAT_IDS
    core_arch_pl = "Rdzeń piankowy / komórkowy" if is_foam else "Kieszenie rdzenia litego / odlewanego"
    core_arch_en = "Cellular Foam Core" if is_foam else "Solid/Cast Core Pockets"
    mass_summary_pl = (
        f"-{mass_saving_pct:.1f}% oszczędności masy vs monolit"
        if mass_delta_pct < 0.0
        else (f"+{mass_delta_pct:.1f}% masy vs monolit (brak oszczędności)" if mass_delta_pct > 0.0 else "0.0% zmiany masy vs monolit")
    )
    mass_summary_en = (
        f"-{mass_saving_pct:.1f}% mass savings vs monolith"
        if mass_delta_pct < 0.0
        else (f"+{mass_delta_pct:.1f}% mass vs monolith (mass increase)" if mass_delta_pct > 0.0 else "0.0% mass delta vs monolith")
    )
    return {
        "skin_material_id": skin_mat.id,
        "skin_material_name": skin_mat.name,
        "core_material_id": core_mat_id,
        "core_material_name": core_name,
        "core_material_tier": "future_conceptual" if is_future else "existing_industrial",
        "is_foam_core": is_foam,
        "core_architecture_label_pl": core_arch_pl,
        "core_architecture_label_en": core_arch_en,
        "skin_volume_cm3": round(skin_vol_cm3, 2),
        "core_volume_cm3": round(core_vol_cm3, 2),
        "cavity_volume_cm3": round(cavity_vol_cm3, 2),
        "skin_mass_g": round(skin_mass_g, 1),
        "core_mass_g": round(core_mass_g, 1),
        "total_composite_mass_g": round(total_mass_g, 1),
        "monolith_skin_mass_g": round(monolith_skin_mass_g, 1),
        "mass_saving_vs_monolith_skin_pct": mass_saving_pct,
        "mass_savings_vs_monolith_pct": mass_saving_pct,
        "mass_delta_vs_monolith_pct": mass_delta_pct,
        "mass_summary_pl": mass_summary_pl,
        "mass_summary_en": mass_summary_en,
        "effective_density_kg_m3": round(eff_density, 1),
        "effective_E_mpa": round(e_eff, 1),
        "core_yield_mpa": round(core_yield, 1),
        "specific_stiffness_gain_x": spec_stiff_ratio,
    }


def render_plate_stress_map_top(
    spec: BionicSpec,
    mesh: trimesh.Trimesh,
    stress_values: np.ndarray,
    output_dir: Path,
    stress_threshold_mpa: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Project vertex/cell Von Mises stress over `plate` strokes onto a 2D XY grid and save PNG + JSON."""
    plate_strokes = [st for st in spec.strokes if st.kind == "plate" and len(st.points) >= 1]
    if not plate_strokes or mesh is None or len(mesh.vertices) == 0:
        return None

    vals = np.asarray(stress_values, dtype=np.float32).ravel()
    if vals.size == 0:
        return None
    if vals.size == len(mesh.vertices):
        pts = np.asarray(mesh.vertices, dtype=np.float32)
    elif vals.size == len(mesh.faces):
        pts = np.asarray(mesh.triangles_center, dtype=np.float32)
    else:
        return None

    d_plate = np.full(len(pts), 1e6, dtype=np.float32)
    for pst in plate_strokes:
        d_plate = np.minimum(d_plate, _stroke_sdf_single(pts[:, 0], pts[:, 1], pts[:, 2], pst))

    ext_max = float(np.max(mesh.extents)) if len(mesh.vertices) > 0 else 100.0
    mask = d_plate <= max(2.5, 0.02 * ext_max)
    if int(np.count_nonzero(mask)) < 8:
        mask = d_plate <= max(6.0, 0.05 * ext_max)
    if int(np.count_nonzero(mask)) < 4:
        mask = np.ones(len(pts), dtype=bool)

    p_xy = pts[mask, :2]
    p_vm = vals[mask]

    x_min, y_min = float(np.min(p_xy[:, 0])), float(np.min(p_xy[:, 1]))
    x_max, y_max = float(np.max(p_xy[:, 0])), float(np.max(p_xy[:, 1]))
    span_x = max(x_max - x_min, 1.0)
    span_y = max(y_max - y_min, 1.0)

    max_cells = 64
    if span_x >= span_y:
        nx_g = max_cells
        ny_g = max(24, int(round(max_cells * (span_y / span_x))))
    else:
        ny_g = max_cells
        nx_g = max(24, int(round(max_cells * (span_x / span_y))))

    grid = np.full((ny_g, nx_g), -1.0, dtype=np.float32)
    ix = np.clip(((p_xy[:, 0] - x_min) / span_x * (nx_g - 1)).astype(np.int32), 0, nx_g - 1)
    iy = np.clip(((p_xy[:, 1] - y_min) / span_y * (ny_g - 1)).astype(np.int32), 0, ny_g - 1)
    np.maximum.at(grid, (iy, ix), p_vm)

    valid_mask = grid >= 0.0
    valid_vals = grid[valid_mask]
    if valid_vals.size == 0:
        return None

    vm_p95 = float(np.percentile(valid_vals, 95))
    vm_max = max(float(np.max(valid_vals)), 1e-4)
    if stress_threshold_mpa is not None:
        thresh_mpa = float(stress_threshold_mpa)
    else:
        thresh_mpa = max(0.25 * vm_p95, 1e-3)
    low_stress_area_pct = round(
        100.0 * float(np.count_nonzero(valid_vals <= thresh_mpa)) / max(int(valid_vals.size), 1),
        1,
    )

    bounds_mm = {
        "x_min": round(x_min, 2),
        "x_max": round(x_max, 2),
        "y_min": round(y_min, 2),
        "y_max": round(y_max, 2),
    }
    grid_list = [
        [round(float(grid[r, c]), 3) if valid_mask[r, c] else None for c in range(nx_g)]
        for r in range(ny_g)
    ]

    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "latest_plate_stress_grid.json"
    png_path = output_dir / "latest_plate_stress_top.png"

    payload = {
        "schema": "biotopo.plate_stress_grid.v1",
        "project_name": spec.project_name,
        "bounds_mm": bounds_mm,
        "grid_shape": [ny_g, nx_g],
        "stress_threshold_mpa": round(thresh_mpa, 3),
        "low_stress_area_pct": low_stress_area_pct,
        "max_stress_mpa": round(vm_max, 3),
        "p95_stress_mpa": round(vm_p95, 3),
        "grid_MPa": grid_list,
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # Render top-down stress map PNG with PIL
    from PIL import Image, ImageDraw

    w_img, h_img = 640, 680
    pad_l, pad_t, pad_r, pad_b = 36, 48, 36, 84
    plot_w = w_img - pad_l - pad_r
    plot_h = h_img - pad_t - pad_b
    img = Image.new("RGB", (w_img, h_img), (15, 23, 42))
    draw = ImageDraw.Draw(img)

    scale_hi = max(vm_p95, thresh_mpa * 1.2, 1e-4)

    def _stress_rgb(val: float) -> Tuple[int, int, int]:
        t = float(np.clip(val / scale_hi, 0.0, 1.0))
        if t < 0.25:
            u = t / 0.25
            return (int(28 + 10 * u), int(78 + 130 * u), int(216 + 30 * u))
        if t < 0.50:
            u = (t - 0.25) / 0.25
            return (int(38 + 20 * u), int(208 - 10 * u), int(246 - 150 * u))
        if t < 0.75:
            u = (t - 0.50) / 0.25
            return (int(58 + 190 * u), int(198 + 10 * u), int(96 - 76 * u))
        u = (t - 0.75) / 0.25
        return (int(248 - 16 * u), int(208 - 155 * u), int(20 + 18 * u))

    cw = plot_w / nx_g
    ch = plot_h / ny_g
    for r in range(ny_g):
        # Flip Y so +Y is top in image coordinates
        y0 = pad_t + (ny_g - 1 - r) * ch
        y1 = y0 + ch + 0.5
        for c in range(nx_g):
            if not valid_mask[r, c]:
                continue
            v_cell = float(grid[r, c])
            x0 = pad_l + c * cw
            x1 = x0 + cw + 0.5
            col = _stress_rgb(v_cell)
            draw.rectangle([x0, y0, x1, y1], fill=col)
            if v_cell <= thresh_mpa:
                draw.rectangle([x0 + 1, y0 + 1, max(x0 + 2, x1 - 1), max(y0 + 2, y1 - 1)], outline=(224, 242, 254))

    draw.rectangle([pad_l, pad_t, pad_l + plot_w, pad_t + plot_h], outline=(100, 116, 139), width=1)
    draw.text(
        (pad_l, 16),
        f"Plate Top-Down Von Mises Stress | Low-Stress <= {thresh_mpa:.2f} MPa: {low_stress_area_pct:.1f}%",
        fill=(241, 245, 249),
    )
    # Colorbar at bottom
    bar_y0, bar_y1 = h_img - 52, h_img - 36
    for px in range(plot_w):
        rgb = _stress_rgb((px / max(plot_w - 1, 1)) * scale_hi)
        draw.line([(pad_l + px, bar_y0), (pad_l + px, bar_y1)], fill=rgb)
    draw.rectangle([pad_l, bar_y0, pad_l + plot_w, bar_y1], outline=(148, 163, 184), width=1)
    draw.text((pad_l, bar_y1 + 6), "0.0 MPa", fill=(203, 213, 225))
    draw.text((pad_l + plot_w // 2 - 48, bar_y1 + 6), f"Thresh: {thresh_mpa:.2f} MPa", fill=(186, 230, 253))
    draw.text((pad_l + plot_w - 86, bar_y1 + 6), f"{scale_hi:.2f} MPa", fill=(203, 213, 225))
    img.save(str(png_path))

    return {
        "png_path": str(png_path),
        "grid_json_path": str(json_path),
        "low_stress_area_pct": low_stress_area_pct,
        "threshold_mpa": round(thresh_mpa, 3),
        "bounds_mm": bounds_mm,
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
        v, f, _, _ = marching_cubes(field, level=0.0, spacing=(dx, dy, dz), allow_degenerate=False)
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


# =============================================================================================================
# plate / wall stress map in the LOCAL frame (u, v) of the plate (opt-in, new function)
# =============================================================================================================
def plate_local_frame(points: np.ndarray, wall_threshold: float = 0.7) -> Dict[str, Any]:
    """Best-fit plane of `points` (N, 3): origin, unit u, v (in plane) and n (normal).

    Wall (|n_z| < wall_threshold): v = vertical direction projected on the plane (up), u horizontal (towards +x,
    else +y), n = u x v.
    Slab: u = longest in-plane principal direction, v = n x u. Right-handed, deterministic signs.
    """
    P = np.asarray(points, dtype=np.float64)
    if P.ndim != 2 or P.shape[1] != 3 or len(P) < 3:
        raise ValueError("plate_local_frame: potrzeba co najmniej 3 punktów (x, y, z)")
    c = P.mean(0)
    w, V = np.linalg.eigh(np.cov((P - c).T))
    n = V[:, 0]
    if n[2] < 0 or (abs(n[2]) < 1e-9 and (n[1] < 0 or (abs(n[1]) < 1e-9 and n[0] < 0))):
        n = -n
    if abs(n[2]) < wall_threshold:
        v = np.array([0.0, 0.0, 1.0]) - n[2] * n
        v /= np.linalg.norm(v)
        u = np.cross(n, v)
        if u[0] < -1e-9 or (abs(u[0]) <= 1e-9 and u[1] < 0):
            u = -u
        n = np.cross(u, v)                      # keep (u, v, n) right-handed
        kind = "wall"
    else:
        u = V[:, 2] - (V[:, 2] @ n) * n
        u /= np.linalg.norm(u)
        if u[0] < 0 or (abs(u[0]) < 1e-9 and u[1] < 0):
            u = -u
        v = np.cross(n, u)
        kind = "slab"
    return {"origin": c, "u": u, "v": v, "n": n, "kind": kind, "tilt_deg": float(np.degrees(np.arccos(min(1.0, abs(n[2])))))}


def _stress_rgb(val: float, scale_hi: float) -> Tuple[int, int, int]:
    t = float(np.clip(val / max(scale_hi, 1e-12), 0.0, 1.0))
    if t < 0.25:
        u = t / 0.25
        return (int(28 + 10 * u), int(78 + 130 * u), int(216 + 30 * u))
    if t < 0.50:
        u = (t - 0.25) / 0.25
        return (int(38 + 20 * u), int(208 - 10 * u), int(246 - 150 * u))
    if t < 0.75:
        u = (t - 0.50) / 0.25
        return (int(58 + 190 * u), int(198 + 10 * u), int(96 - 76 * u))
    u = (t - 0.75) / 0.25
    return (int(248 - 16 * u), int(208 - 155 * u), int(20 + 18 * u))


def render_plate_stress_map_local(
    spec: BionicSpec,
    mesh: trimesh.Trimesh,
    stress_values: np.ndarray,
    output_dir: Optional[Path] = None,
    strokes: Optional[List[str]] = None,
    z_range_mm: Optional[Tuple[float, float]] = None,
    box_mm: Optional[Tuple[Tuple[float, float, float], Tuple[float, float, float]]] = None,
    cell_m: Optional[float] = None,
    cell_mm: Optional[float] = None,
    model_scale: Optional[float] = None,
    max_cells: int = 400,
    band_mm: Optional[float] = None,
    stress_threshold_mpa: Optional[float] = None,
    name: str = "plate",
) -> Optional[Dict[str, Any]]:
    """Stress map of one plate or wall in its own frame (u, v) with square cells (aspect preserved).

    strokes        names (fnmatch patterns, e.g. "pomost_*") of `plate` strokes to map; default all plates
    z_range_mm     keep only points with z in [z0, z1] (e.g. separate deck from the arch shell)
    box_mm         keep only points inside ((x0, y0, z0), (x1, y1, z1)), e.g. one wall of a building
    cell_m         cell size in metres of the real object (uses `model_scale`, default spec.loads.model_scale);
                   or `cell_mm` in model mm; default: longest side / 64
    band_mm        distance from the plate strokes that counts as "in the plate" (default as the top-down map)
    The frame is fitted to the selected points, so vertical walls and tilted plates map correctly.
    Returns dict with grid (rows = v, cols = u), frame, sizes in mm and m, and PNG/JSON paths if output_dir.
    """
    import fnmatch

    vals = np.asarray(stress_values, dtype=np.float64).ravel()
    if mesh is None or len(getattr(mesh, "vertices", ())) == 0 or vals.size == 0:
        return None
    if vals.size == len(mesh.vertices):
        pts = np.asarray(mesh.vertices, dtype=np.float64)
    elif vals.size == len(mesh.faces):
        pts = np.asarray(mesh.triangles_center, dtype=np.float64)
    else:
        return None
    plates = [st for st in spec.strokes if st.kind == "plate" and len(st.points) >= 1]
    if strokes is None and (z_range_mm is not None or box_mm is not None):
        plates = []                              # explicit region given: do not restrict to plate strokes
    if strokes:
        plates = [st for st in plates if any(fnmatch.fnmatch(str(st.name), pat) for pat in strokes)]
        if not plates:
            raise ValueError(f"plate_stress_map: żaden pas 'plate' nie pasuje do {list(strokes)}")
    mask = np.ones(len(pts), bool)
    if plates:
        d = np.full(len(pts), 1e9)
        for st in plates:
            d = np.minimum(d, _stroke_sdf_single(pts[:, 0], pts[:, 1], pts[:, 2], st))
        ext_max = float(np.max(mesh.extents))
        band = float(band_mm) if band_mm is not None else max(2.5, 0.02 * ext_max)
        mask &= d <= band
    if z_range_mm is not None:
        z0, z1 = float(z_range_mm[0]), float(z_range_mm[1])
        mask &= (pts[:, 2] >= z0) & (pts[:, 2] <= z1)
    if box_mm is not None:
        b0, b1 = np.asarray(box_mm[0], float), np.asarray(box_mm[1], float)
        mask &= np.all((pts >= b0) & (pts <= b1), axis=1)
    if int(mask.sum()) < 4:
        return None
    P, S_ = pts[mask], vals[mask]
    fr = plate_local_frame(P)
    rel = P - fr["origin"]
    uu, vv, nn = rel @ fr["u"], rel @ fr["v"], rel @ fr["n"]
    u0, u1, v0, v1 = float(uu.min()), float(uu.max()), float(vv.min()), float(vv.max())
    span_u, span_v = max(u1 - u0, 1e-6), max(v1 - v0, 1e-6)
    scale = float(model_scale if model_scale is not None else getattr(spec.loads, "model_scale", 1.0) or 1.0)
    if cell_mm is None:
        cell_mm = (float(cell_m) * 1000.0 / scale) if cell_m is not None else max(span_u, span_v) / 64.0
    cell_mm = float(cell_mm)
    if not (np.isfinite(cell_mm) and cell_mm > 0):
        raise ValueError("plate_stress_map: rozmiar komórki musi być > 0")
    coarsened = False
    while max(span_u, span_v) / cell_mm > max_cells:
        cell_mm *= 1.25
        coarsened = True
    nu_g = max(1, int(np.ceil(span_u / cell_mm)))
    nv_g = max(1, int(np.ceil(span_v / cell_mm)))
    iu = np.clip(((uu - u0) / cell_mm).astype(int), 0, nu_g - 1)
    iv = np.clip(((vv - v0) / cell_mm).astype(int), 0, nv_g - 1)
    grid = np.full((nv_g, nu_g), np.nan)
    fin = np.isfinite(S_)
    np.fmax.at(grid, (iv[fin], iu[fin]), S_[fin])
    valid = np.isfinite(grid)
    if not valid.any():
        return None
    vv_ = grid[valid]
    filled_pct = round(100.0 * float(valid.sum()) / float(valid.size), 1)
    p95 = float(np.percentile(vv_, 95))
    vmax = float(vv_.max())
    thr = float(stress_threshold_mpa) if stress_threshold_mpa is not None else max(0.25 * p95, 1e-3)
    low_pct = round(100.0 * float((vv_ <= thr).sum()) / max(vv_.size, 1), 1)
    k_m = scale / 1000.0
    out: Dict[str, Any] = {
        "schema": "biotopo.plate_stress_grid.v2",
        "name": name,
        "plate_kind": fr["kind"], "tilt_deg": round(fr["tilt_deg"], 2),
        "frame": {"origin_mm": [round(float(a), 3) for a in fr["origin"]], "u": [round(float(a), 6) for a in fr["u"]],
                  "v": [round(float(a), 6) for a in fr["v"]], "n": [round(float(a), 6) for a in fr["n"]]},
        "uv_bounds_mm": {"u_min": round(u0, 3), "u_max": round(u1, 3), "v_min": round(v0, 3), "v_max": round(v1, 3)},
        "size_mm": [round(span_u, 3), round(span_v, 3)], "size_m": [round(span_u * k_m, 4), round(span_v * k_m, 4)],
        "thickness_mm": round(float(nn.max() - nn.min()), 3),
        "cell_mm": round(cell_mm, 5), "cell_m": round(cell_mm * k_m, 5), "coarsened_to_max_cells": coarsened,
        "grid_shape": [nv_g, nu_g], "model_scale": scale,
        "strokes": [st.name for st in plates], "z_range_mm": list(z_range_mm) if z_range_mm is not None else None,
        "box_mm": [list(map(float, box_mm[0])), list(map(float, box_mm[1]))] if box_mm is not None else None,
        "points": int(mask.sum()), "filled_cells_pct": filled_pct,
        "selection": "strokes" if plates else ("region" if (z_range_mm is not None or box_mm is not None) else "all"),
        "warnings": ([f"Wypełniono tylko {filled_pct}% komórek — siatka bryły rzadsza niż komórka mapy (zwiększ cell_m)."]
                     if filled_pct < 30.0 else [])
                    + (["Brak pasów 'plate' i filtrów: mapa z całej bryły."] if not plates and z_range_mm is None
                       and box_mm is None else []),
        "stress_threshold_mpa": round(thr, 4), "low_stress_area_pct": low_pct,
        "max_stress_mpa": round(vmax, 4), "p95_stress_mpa": round(p95, 4),
        "grid_MPa": [[round(float(grid[r, c]), 4) if valid[r, c] else None for c in range(nu_g)] for r in range(nv_g)],
    }
    if output_dir is not None:
        from PIL import Image, ImageDraw

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name)
        json_path = output_dir / f"plate_stress_local_{safe}.json"
        png_path = output_dir / f"plate_stress_local_{safe}.png"
        json_path.write_text(json.dumps(out, indent=1), encoding="utf-8")
        plot_max = 900
        px = max(1, int(plot_max / max(nu_g, nv_g)))
        pw, ph = nu_g * px, nv_g * px
        pad_l, pad_t, pad_b = 36, 48, 84
        img = Image.new("RGB", (max(pw + 2 * pad_l, 520), ph + pad_t + pad_b), (15, 23, 42))
        dr = ImageDraw.Draw(img)
        hi = max(p95, thr * 1.2, 1e-4)
        for r in range(nv_g):
            y0 = pad_t + (nv_g - 1 - r) * px
            for c in range(nu_g):
                if valid[r, c]:
                    x0 = pad_l + c * px
                    dr.rectangle([x0, y0, x0 + px - 1, y0 + px - 1], fill=_stress_rgb(float(grid[r, c]), hi))
        dr.rectangle([pad_l - 1, pad_t - 1, pad_l + pw, pad_t + ph], outline=(100, 116, 139))
        dr.text((pad_l, 14), f"{name} ({fr['kind']}): {span_u * k_m:.2f} x {span_v * k_m:.2f} m, cell {cell_mm * k_m:.3f} m | "
                             f"<= {thr:.2f} MPa: {low_pct:.1f}%", fill=(241, 245, 249))
        bar_y = pad_t + ph + 20
        for i in range(pw):
            dr.line([(pad_l + i, bar_y), (pad_l + i, bar_y + 14)], fill=_stress_rgb(i / max(pw - 1, 1) * hi, hi))
        dr.text((pad_l, bar_y + 20), f"0 .. {hi:.2f} MPa   u ->  (v up)", fill=(203, 213, 225))
        img.save(str(png_path))
        out["png_path"], out["grid_json_path"] = str(png_path), str(json_path)
    return out


# =============================================================================================================
# iterative BESO fenestration of a wall (in-plane, membrane) or a slab (bending, Mindlin) panel
# Units: m, kN, kPa.
# =============================================================================================================
def _q4_membrane_unit(h: float, nu: float):
    """Plane-stress Q4 on a square h x h, E = 1, t = 1: KE (8x8), centre B (3x8), D (3x3). Dofs (u, v) per node,
    nodes counter-clockwise (0,0), (h,0), (h,h), (0,h)."""
    D = np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]]) / (1 - nu ** 2)
    xy = np.array([[0, 0], [h, 0], [h, h], [0, h]], float)
    g = 1 / np.sqrt(3)

    def Bm(xi, et):
        dN = 0.25 * np.array([[-(1 - et), (1 - et), (1 + et), -(1 + et)], [-(1 - xi), -(1 + xi), (1 + xi), (1 - xi)]])
        J = dN @ xy
        dNx = np.linalg.solve(J, dN)
        B = np.zeros((3, 8))
        B[0, 0::2] = dNx[0]; B[1, 1::2] = dNx[1]; B[2, 0::2] = dNx[1]; B[2, 1::2] = dNx[0]
        return B, float(np.linalg.det(J))

    KE = np.zeros((8, 8))
    for xi in (-g, g):
        for et in (-g, g):
            B, dJ = Bm(xi, et)
            KE += B.T @ D @ B * dJ
    return KE, Bm(0.0, 0.0)[0], D


def _q4_mindlin_unit(h: float, t: float, nu: float, kappa: float = 5.0 / 6.0):
    """Mindlin-Reissner Q4 plate on a square h x h, E = 1: KE (12x12), centre curvature matrix Bb (3x12), Db.
    Dofs per node (w, tx, ty); curvatures k = (dtx/dx, dty/dy, dtx/dy + dty/dx), shear g = (dw/dx + tx, dw/dy + ty).
    Bending 2x2 Gauss, shear 1 point (selective reduced integration against shear locking)."""
    Db = t ** 3 / 12.0 / (1 - nu ** 2) * np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]])
    Ds = kappa * t / (2 * (1 + nu)) * np.eye(2)
    xy = np.array([[0, 0], [h, 0], [h, h], [0, h]], float)

    def shp(xi, et):
        N = 0.25 * np.array([(1 - xi) * (1 - et), (1 + xi) * (1 - et), (1 + xi) * (1 + et), (1 - xi) * (1 + et)])
        dN = 0.25 * np.array([[-(1 - et), (1 - et), (1 + et), -(1 + et)], [-(1 - xi), -(1 + xi), (1 + xi), (1 - xi)]])
        J = dN @ xy
        return N, np.linalg.solve(J, dN), float(np.linalg.det(J))

    def Bb_at(xi, et):
        _, dNx, dJ = shp(xi, et)
        B = np.zeros((3, 12))
        B[0, 1::3] = dNx[0]; B[1, 2::3] = dNx[1]; B[2, 1::3] = dNx[1]; B[2, 2::3] = dNx[0]
        return B, dJ

    KE = np.zeros((12, 12))
    g = 1 / np.sqrt(3)
    for xi in (-g, g):
        for et in (-g, g):
            B, dJ = Bb_at(xi, et)
            KE += B.T @ Db @ B * dJ
    def Bs_at(xi, et):
        N, dNx, dJ = shp(xi, et)
        Bs = np.zeros((2, 12))
        Bs[0, 0::3] = dNx[0]; Bs[1, 0::3] = dNx[1]; Bs[0, 1::3] = N; Bs[1, 2::3] = N
        return Bs, dJ

    Bs, dJ = Bs_at(0.0, 0.0)
    Ks_red = Bs.T @ Ds @ Bs * dJ * 4.0
    Ks_full = np.zeros((12, 12))
    for xi in (-g, g):
        for et in (-g, g):
            Bs, dJ = Bs_at(xi, et)
            Ks_full += Bs.T @ Ds @ Bs * dJ
    # hourglass control: a small share of the fully integrated shear removes the zero-energy w = xi*eta mode
    # (point supports) while keeping thin plates free of shear locking; share ~ (t/h)^2
    eps = float(np.clip(0.05 * (t / h) ** 2, 1e-4, 1.0))
    KE += (1.0 - eps) * Ks_red + eps * Ks_full
    return KE, Bb_at(0.0, 0.0)[0], Db


class FenestrationPanel:
    """Rectangular design panel [0, Lu] x [0, Lv] (local u along, v up/across) on a square grid h.

    physics      "membrane" (wall loaded in its plane; gravity along -v) or "plate" (slab bent out of plane; gravity
                 = pressure along -w)
    supports     [{"u": (a, b), "v": (c, d), "fix": "all" | "u" | "v" | "w"}]: nodes inside the rectangle fixed
    keep_solid   [(u0, u1, v0, v1)]: never removed (belts at slab levels, corner piers, column heads)
    force_void   [(u0, u1, v0, v1)] or (u0, u1, v0, v1_top, arch_rise): always open (door, entrance with an arch)
    load_cases   [{"name", "factor": 1, "self_weight": 1.35 (factor on gamma), "lines": [{"v": level | "u": position,
                 "from": a, "to": b, "q": kN/m, "dir": "v" | "u" | "w"}], "points": [{"u", "v", "F": (Fu, Fv) | Fw}],
                 "pressure": kPa (plate)}]
    Signs: line loads q > 0 and plate loads (F, pressure) > 0 act DOWN (-v for walls, -w for slabs) as gravity;
    a line load with dir "u" acts along +u. Membrane point loads F = (Fu, Fv) are vectors (Fv > 0 = up).
    Plate moments are reported sagging-positive.
    """

    def __init__(self, Lu: float, Lv: float, h: float, thickness: float, E_mpa: float = 11000.0, nu: float = 0.2,
                 gamma: float = 25.0, physics: str = "membrane", supports: Optional[List[Dict[str, Any]]] = None,
                 keep_solid: Optional[List[Tuple[float, ...]]] = None, force_void: Optional[List[Tuple[float, ...]]] = None,
                 load_cases: Optional[List[Dict[str, Any]]] = None):
        import scipy.sparse as sp  # noqa: F401  (validated early)

        if physics not in ("membrane", "plate"):
            raise ValueError("physics: 'membrane' (ściana) albo 'plate' (płyta)")
        for nm, v in (("Lu", Lu), ("Lv", Lv), ("h", h), ("thickness", thickness), ("E_mpa", E_mpa)):
            if not (np.isfinite(v) and v > 0):
                raise ValueError(f"{nm} musi być > 0")
        if not supports:
            raise ValueError("supports: podaj co najmniej jedną podporę")
        if not load_cases:
            raise ValueError("load_cases: podaj co najmniej jeden przypadek obciążenia")
        self.physics, self.h, self.t, self.nu, self.gamma = physics, float(h), float(thickness), float(nu), float(gamma)
        self.E = float(E_mpa) * 1e3                              # kPa
        self.nx, self.nz = int(round(Lu / h)), int(round(Lv / h))
        if self.nx < 4 or self.nz < 4:
            raise ValueError("Panel za mały względem h (co najmniej 4 elementy w każdą stronę)")
        self.Lu, self.Lv = self.nx * self.h, self.nz * self.h
        nx, nz = self.nx, self.nz
        ix, iz = np.meshgrid(np.arange(nx), np.arange(nz), indexing="ij")
        self.eu, self.ev = ((ix + 0.5) * h).ravel(), ((iz + 0.5) * h).ravel()
        n00 = ix * (nz + 1) + iz
        n10 = (ix + 1) * (nz + 1) + iz
        nodes = np.stack([n00, n10, n10 + 1, n00 + 1], -1).reshape(-1, 4)
        self.nodes = nodes
        self.nd = 2 if physics == "membrane" else 3
        self.nn = (nx + 1) * (nz + 1)
        self.ndof = self.nd * self.nn
        self.edof = np.stack([self.nd * nodes[:, k] + d for k in range(4) for d in range(self.nd)], 1)
        if physics == "membrane":
            self.KE, self.B0, self.D = _q4_membrane_unit(h, nu)
            self.KE = self.KE * self.t
        else:
            self.KE, self.B0, self.D = _q4_mindlin_unit(h, self.t, nu)
        ne = self.nd * 4
        self.iK = np.repeat(self.edof, ne, axis=1).ravel()
        self.jK = np.tile(self.edof, (1, ne)).ravel()
        NU_, NV_ = np.meshgrid(np.arange(nx + 1) * h, np.arange(nz + 1) * h, indexing="ij")
        self.NU, self.NV = NU_.ravel(), NV_.ravel()
        U, V = self.eu, self.ev
        fixed = np.zeros(nx * nz, bool)
        for r in keep_solid or ():
            a, b, c, d = (float(q) for q in r[:4])
            fixed |= (U > a) & (U < b) & (V > c) & (V < d)
        void = np.zeros(nx * nz, bool)
        for r in force_void or ():
            a, b, c, d = (float(q) for q in r[:4])
            if len(r) > 4 and float(r[4]) > 0:
                um, hw, f = (a + b) / 2, (b - a) / 2, float(r[4])
                top = d - f + f * np.clip(1 - ((U - um) / hw) ** 2, 0, 1)
                void |= (U > a) & (U < b) & (V > c) & (V < top)
            else:
                void |= (U > a) & (U < b) & (V > c) & (V < d)
        self.fixed, self.void = fixed & ~void, void
        dof_fixed = []
        dmap = {"membrane": {"u": [0], "v": [1], "all": [0, 1]}, "plate": {"w": [0], "all": [0, 1, 2]}}[physics]
        for s_ in supports:
            a, b = s_.get("u", (0.0, self.Lu)); c, d = s_.get("v", (0.0, self.Lv))
            sel = np.flatnonzero((self.NU >= a - 1e-9) & (self.NU <= b + 1e-9) & (self.NV >= c - 1e-9) & (self.NV <= d + 1e-9))
            if len(sel) == 0:
                raise ValueError(f"supports: prostokąt {s_} nie obejmuje żadnego węzła")
            fx = str(s_.get("fix", "all"))
            if fx not in dmap:
                raise ValueError(f"supports: fix='{fx}' niedostępne dla {physics} (dozwolone: {', '.join(dmap)})")
            for k in dmap[fx]:
                dof_fixed.append(self.nd * sel + k)
        self.fixed_dofs = np.unique(np.concatenate(dof_fixed))
        self.free = np.setdiff1d(np.arange(self.ndof), self.fixed_dofs)
        self.cases = []
        for i, lc in enumerate(load_cases):
            f = np.zeros(self.ndof)
            for ln in lc.get("lines", ()):
                q = float(ln["q"]); dr = str(ln.get("dir", "v" if physics == "membrane" else "w"))
                comp = {"u": 0, "v": 1, "w": 0}[dr] if physics == "membrane" or dr == "w" else None
                if comp is None:
                    raise ValueError("płyta: obciążenia liniowe tylko w kierunku 'w'")
                if "v" in ln:
                    lvl = np.round(float(ln["v"]) / h) * h            # one node row (nearest), never two
                    row = np.flatnonzero(np.abs(self.NV - lvl) < 1e-6 * h + 1e-12)
                    coord = self.NU[row]
                else:
                    lvl = np.round(float(ln["u"]) / h) * h
                    row = np.flatnonzero(np.abs(self.NU - lvl) < 1e-6 * h + 1e-12)
                    coord = self.NV[row]
                a, b = float(ln.get("from", -1e9)), float(ln.get("to", 1e9))
                row = row[(coord >= a - 1e-9) & (coord <= b + 1e-9)]
                if len(row) == 0:
                    raise ValueError(f"load_cases[{i}]: linia obciążenia poza panelem")
                wts = np.full(len(row), h); wts[[0, -1]] = h / 2
                sign = -1.0 if dr in ("v", "w") else 1.0
                f[self.nd * row + comp] += sign * q * wts
            for pt in lc.get("points", ()):
                k = int(np.argmin((self.NU - float(pt["u"])) ** 2 + (self.NV - float(pt["v"])) ** 2))
                F = pt["F"]
                if physics == "membrane":
                    f[2 * k] += float(F[0]); f[2 * k + 1] += float(F[1])
                else:
                    f[3 * k] += -float(F if np.isscalar(F) else F[0])
            if lc.get("pressure"):
                if physics != "plate":
                    raise ValueError("pressure tylko dla physics='plate'")
                np.add.at(f, 3 * nodes.ravel(), np.repeat(np.full(nx * nz, -float(lc["pressure"]) * h * h / 4), 4))
            self.cases.append(dict(name=str(lc.get("name") or f"LC{i + 1}"), f=f * float(lc.get("factor", 1.0)),
                                   sw=float(lc.get("self_weight", 1.0))))
        # self weight of one full element on its 4 nodes (kN): in-plane -v (wall) or -w (slab)
        self.w_el = self.gamma * self.t * h * h
        self._sw_comp = 1 if physics == "membrane" else 0

    def _sw_vector(self, x: np.ndarray, factor: float) -> np.ndarray:
        f = np.zeros(self.ndof)
        if factor:
            np.add.at(f, self.nd * self.nodes.ravel() + self._sw_comp, np.repeat(-factor * self.w_el * x / 4, 4))
        return f

    def solve(self, x: np.ndarray, penal: float = 3.0, xmin: float = 1e-3):
        import scipy.sparse as sp
        from scipy.sparse.linalg import splu

        Ee = xmin + (1 - xmin) * x ** penal
        ne = self.nd * 4
        sK = (self.KE.ravel()[None, :] * (self.E * Ee)[:, None]).ravel()
        K = sp.csr_matrix((sK, (self.iK, self.jK)), shape=(self.ndof, self.ndof))
        lu = splu(K[self.free][:, self.free].tocsc())
        out = []
        for c in self.cases:
            f = c["f"] + self._sw_vector(x, c["sw"])
            u = np.zeros(self.ndof)
            u[self.free] = lu.solve(f[self.free])
            out.append((c["name"], u, f))
        del ne
        return out

    def stresses(self, u: np.ndarray) -> Dict[str, np.ndarray]:
        """Membrane: sigma (MPa), s1, s3. Plate: moments m (kNm/m) and extreme-fibre von Mises (MPa)."""
        ue = u[self.edof]
        if self.physics == "membrane":
            sig = self.E * (ue @ self.B0.T) @ self.D.T / 1000.0
            sx, sz, txz = sig.T
            c = (sx + sz) / 2; r = np.sqrt(((sx - sz) / 2) ** 2 + txz ** 2)
            return {"sigma": sig, "s1": c + r, "s3": c - r, "vm": np.sqrt(sx ** 2 - sx * sz + sz ** 2 + 3 * txz ** 2)}
        m = -self.E * (ue @ self.B0.T) @ self.D.T                        # kNm/m, sagging (tension at bottom) > 0
        s = 6.0 * m / self.t ** 2 / 1000.0                               # MPa at the surface
        vm = np.sqrt(s[:, 0] ** 2 - s[:, 0] * s[:, 1] + s[:, 1] ** 2 + 3 * s[:, 2] ** 2)
        return {"m": m, "vm": vm}


def _beso_filter(nx: int, nz: int, h: float, rmin: float):
    import scipy.sparse as sp

    r = int(np.ceil(rmin / h))
    ix, iz = np.meshgrid(np.arange(nx), np.arange(nz), indexing="ij")
    ix = ix.ravel(); iz = iz.ravel()
    e = ix * nz + iz
    rows, cols, vals = [], [], []
    for dx in range(-r, r + 1):
        for dz in range(-r, r + 1):
            wv = rmin - h * np.hypot(dx, dz)
            if wv <= 0:
                continue
            jx, jz = ix + dx, iz + dz
            ok = (jx >= 0) & (jx < nx) & (jz >= 0) & (jz < nz)
            rows.append(e[ok]); cols.append(jx[ok] * nz + jz[ok]); vals.append(np.full(int(ok.sum()), wv))
    if not rows:
        return sp.identity(nx * nz, format="csr"), np.ones(nx * nz)
    Hm = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(nx * nz, nx * nz))
    return Hm, np.asarray(Hm.sum(1)).ravel()


def _beso_clean(P: FenestrationPanel, m: np.ndarray, min_pane_m2: float, min_pane_width: float) -> np.ndarray:
    """Close openings smaller than the smallest pane (area or width) and drop material islands."""
    from scipy.ndimage import distance_transform_edt, label

    m = m.reshape(P.nx, P.nz).copy()
    void_f = P.void.reshape(P.nx, P.nz)
    lab, n = label(~m)
    dt = distance_transform_edt(~m)                         # in cells
    for i in range(1, n + 1):
        cells = lab == i
        if (cells & void_f).any():
            continue
        if cells.sum() * P.h * P.h < min_pane_m2 or (2 * dt[cells].max() - 1.0) * P.h < min_pane_width:
            m[cells] = True
    lab, n = label(m)
    if n > 1:
        sizes = np.bincount(lab.ravel()); sizes[0] = 0
        m = lab == sizes.argmax()
    m |= P.fixed.reshape(P.nx, P.nz)
    m &= ~void_f
    return m


def beso_fenestration(
    panel: FenestrationPanel,
    void_ratio: float,
    rmin: float = 0.28,
    er: float = 0.015,
    ar_max: float = 0.02,
    max_iter: int = 140,
    symmetric: bool = True,
    min_pane_m2: float = 0.12,
    min_pane_width: float = 0.35,
    penal: float = 3.0,
) -> Dict[str, Any]:
    """Bi-directional ESO: every iteration removes `er` (1.5 %) of material where the panel works least and adds it
    back where it works most (at most `ar_max` of the panel per step), re-analysing the panel after every step
    (all load cases, each weighted by 1 / its compliance), until `void_ratio` of the panel is open and the
    compliance settles.

    Sensitivity = -dC/dx / p: x^(p-1) * strain energy - (work of the element's own weight) / p, i.e. removing an
    element also removes its load (consistent SIMP derivative); filtered with radius `rmin` (= thinnest vein) and
    averaged with the previous iteration. `void_ratio` counts the whole panel (forced voids included). After the
    cleaning (smallest pane, islands) the best cells are re-added until the target is met again.
    Returns mask (nx, nz) True = material.
    """
    P = panel
    if not (0.0 < void_ratio < 0.9):
        raise ValueError("void_ratio musi być w (0, 0.9)")
    if not (0.0 < er <= 0.1) or rmin <= 0 or not (0.0 < ar_max <= 1.0):
        raise ValueError("er w (0, 0.1], ar_max w (0, 1], rmin > 0")
    n = P.nx * P.nz
    if P.void.sum() / n > void_ratio:
        raise ValueError("Otwory wymuszone są już większe niż void_ratio")
    perm = (np.arange(P.nx)[::-1][:, None] * P.nz + np.arange(P.nz)[None, :]).ravel()
    if symmetric and (np.any(P.fixed != P.fixed[perm]) or np.any(P.void != P.void[perm])):
        raise ValueError("symmetric=True wymaga symetrycznych stref keep_solid/force_void (względem środka u); "
                         "ustaw symmetric=False albo dodaj lustrzane strefy")
    x = np.ones(n); x[P.void] = 0.0
    design = ~P.fixed & ~P.void
    n_target = int(round((1 - void_ratio) * n))
    if int(P.fixed.sum()) > n_target:
        raise ValueError("Strefy stałe zajmują więcej niż (1 - void_ratio) panelu")
    Hm, Hs = _beso_filter(P.nx, P.nz, P.h, rmin)
    xmin = 1e-3
    reps_all = np.flatnonzero(design)
    if symmetric:
        reps_all = reps_all[reps_all <= perm[reps_all]]
    wt = np.where(perm[reps_all] == reps_all, 1, 2) if symmetric else np.ones(len(reps_all), int)

    def pick(alpha, eligible, k):
        """Best `k` design cells among `eligible` (mirror pairs together). Returns 0/1 over design cells."""
        out = np.zeros(n)
        r = reps_all[eligible[reps_all]]
        w_ = wt[eligible[reps_all]]
        order = np.argsort(-alpha[r], kind="stable")
        cnt = np.cumsum(w_[order])
        take = order[: int(np.searchsorted(cnt, k, side="right"))]
        out[r[take]] = 1.0
        if symmetric:
            out[perm[r[take]]] = 1.0
        return out

    def sensitivity(xv):
        sol = P.solve(xv, penal, xmin)
        a_tot = np.zeros(n)
        comp = {}
        for name, u, f in sol:
            ue = u[P.edof]
            se = 0.5 * np.einsum("ij,jk,ik->i", ue, P.KE, ue) * P.E
            fe = np.zeros_like(ue)
            sw_factor = next(c["sw"] for c in P.cases if c["name"] == name)
            fe[:, P._sw_comp::P.nd] = -sw_factor * P.w_el / 4
            sw = np.einsum("ij,ij->i", ue, fe)
            a = (xv ** (penal - 1) + (1 - xv) * xmin ** (penal - 1)) * se - sw / penal
            C = float(f @ u)
            comp[name] = C
            a_tot += np.maximum(a, 0.0) / max(C, 1e-30)
        if symmetric:
            a_tot = 0.5 * (a_tot + a_tot[perm])
        return (Hm @ a_tot) / Hs, comp

    hist, alpha_old, C0 = [], None, None
    it = 0
    n_fixed = int(P.fixed.sum())
    for it in range(max_iter):
        alpha, comp = sensitivity(x)
        if C0 is None:
            C0 = dict(comp)
        if alpha_old is not None:
            alpha = 0.5 * (alpha + alpha_old)
        alpha_old = alpha.copy()
        hist.append(sum(comp.values()))
        n_next = max(n_target, int(round(x.sum() * (1 - er))))
        k_des = max(0, n_next - n_fixed)
        # additions limited to the best `ar_max` share of currently empty design cells
        empty = design & (x < 0.5)
        allowed = pick(alpha, empty, int(ar_max * n)) > 0.5
        eligible = design & ((x > 0.5) | allowed)
        xn = x.copy()
        xn[design] = 0.0
        xn += pick(alpha, eligible, k_des) * design
        x = xn
        on_target = abs(int(x.sum()) - n_target) <= (2 if symmetric else 1)
        if it > 12 and on_target:
            last = hist[-6:]
            if (max(last) - min(last)) / max(max(last), 1e-30) < 0.006:
                break
    m_beso = x.reshape(P.nx, P.nz) > 0.5
    m = _beso_clean(P, m_beso, min_pane_m2, min_pane_width)
    if symmetric:
        m = m & m[::-1, :]
    # re-balance after cleaning: re-add the best empty cells (by the last sensitivity) until the target is met
    from scipy.ndimage import binary_dilation

    rebalance = 0
    tol_cells = max(2, int(0.005 * n))
    for rebalance in range(1, 9):
        diff = int(m.sum()) - n_target
        if abs(diff) <= tol_cells:
            break
        alpha, _ = sensitivity(m.ravel().astype(float))
        xs = m.ravel().astype(float)
        if diff < 0:            # too open: re-add the best empty cells
            add = pick(alpha, design & (xs < 0.5), -diff)
            m = (xs + add > 0.5).reshape(P.nx, P.nz)
        else:                   # cleaning closed small panes: grow existing openings where the panel works least
            rim = binary_dilation(~m).ravel() & (xs > 0.5) & design
            keep_rank = pick(-alpha, rim, diff)          # lowest sensitivity first
            m = (xs - keep_rank > 0.5).reshape(P.nx, P.nz)
        m = _beso_clean(P, m, min_pane_m2, min_pane_width)
        if symmetric:
            m = m & m[::-1, :]
    sol = P.solve(m.ravel().astype(float), penal, xmin)
    comp_final = {name: float(f @ u) for name, u, f in sol}
    vm = np.max([P.stresses(u)["vm"] for _, u, _ in sol], axis=0)
    from scipy.ndimage import find_objects, label

    lab, nop = label(~m)
    openings = []
    for i, sl in enumerate(find_objects(lab), 1):
        cells = lab[sl] == i
        openings.append(dict(area_m2=round(float(cells.sum() * P.h ** 2), 4),
                             u=[round(sl[0].start * P.h, 3), round(sl[0].stop * P.h, 3)],
                             v=[round(sl[1].start * P.h, 3), round(sl[1].stop * P.h, 3)],
                             forced=bool((cells & P.void.reshape(P.nx, P.nz)[sl]).any())))
    solid = m.ravel()
    vr = float(1 - m.mean())
    warnings_ = []
    if it + 1 >= max_iter:
        warnings_.append(f"BESO osiągnął limit {max_iter} iteracji (podatność nie ustabilizowała się w 0,6 %).")
    if abs(vr - void_ratio) > 0.03:
        warnings_.append(f"Udział otworów po czyszczeniu {vr:.3f} różni się od celu {void_ratio:.3f} "
                         "(najmniejsza szyba / wyspy materiału) — zmień min_pane_* albo rmin.")
    return {
        "mask": m, "mask_beso_raw": m_beso, "h_m": P.h, "shape": [P.nx, P.nz], "physics": P.physics,
        "void_ratio_target": float(void_ratio), "void_ratio": round(vr, 4),
        "void_ratio_beso": round(float(1 - m_beso.mean()), 4), "rebalance_rounds": rebalance,
        "iterations": it + 1, "compliance_history": [float(c) for c in hist],
        "compliance_full": C0, "compliance_final": comp_final,
        "compliance_ratio": {k: round(comp_final[k] / max(C0[k], 1e-30), 4) for k in comp_final},
        "openings": openings, "n_openings": len(openings),
        "vm_max_mpa": round(float(vm[solid].max()), 4), "vm_p99_mpa": round(float(np.percentile(vm[solid], 99)), 4),
        "warnings": warnings_,
        "params": dict(rmin=rmin, er=er, ar_max=ar_max, symmetric=symmetric, min_pane_m2=min_pane_m2,
                       min_pane_width=min_pane_width, penal=penal),
    }


def carve_panel_mask_into_sdf(
    sdf: np.ndarray, X: np.ndarray, Y: np.ndarray, Z: np.ndarray, frame: Dict[str, Any], mask: np.ndarray,
    cell_mm: float, uv_min_mm: Tuple[float, float] = (0.0, 0.0), half_thickness_mm: Optional[float] = None,
    smooth_mm: float = 0.0,
) -> Tuple[np.ndarray, int]:
    """Cut the openings of a BESO `mask` (nx, nz; True = material, cell `cell_mm`) through a plate or wall SDF.

    frame: {"origin", "u", "v", "n"} (e.g. `plate_local_frame`, model mm); the mask cell (i, k) covers
    u in uv_min_u + [i, i+1]*cell_mm, v in uv_min_v + [k, k+1]*cell_mm. Only voxels with |n| <= half_thickness_mm
    are cut (other plates of the model stay intact). Works for vertical walls and tilted slabs alike.
    `half_thickness_mm` is required (without it every parallel plate in the volume would be cut); `smooth_mm`
    enlarges the cut by that offset. Returns (new sdf, voxels removed).
    """
    if half_thickness_mm is None or not (np.isfinite(half_thickness_mm) and half_thickness_mm > 0):
        raise ValueError("carve_panel_mask_into_sdf: podaj half_thickness_mm > 0 (np. thickness_mm/2 z mapy lokalnej + woksel)")
    from scipy.ndimage import distance_transform_edt, map_coordinates

    m = np.asarray(mask, bool)
    void = ~m
    if not void.any():
        return sdf, 0
    # signed 2D distance of the void (negative inside the openings), in mm, padded so the panel edge stays material
    pad = 2
    vp = np.pad(void, pad, constant_values=False)
    d2 = (distance_transform_edt(~vp) - distance_transform_edt(vp)) * float(cell_mm)
    o = np.asarray(frame["origin"], float)
    rel_x, rel_y, rel_z = X - o[0], Y - o[1], Z - o[2]
    u = rel_x * frame["u"][0] + rel_y * frame["u"][1] + rel_z * frame["u"][2]
    v = rel_x * frame["v"][0] + rel_y * frame["v"][1] + rel_z * frame["v"][2]
    nn = rel_x * frame["n"][0] + rel_y * frame["n"][1] + rel_z * frame["n"][2]
    gi = (u - uv_min_mm[0]) / cell_mm - 0.5 + pad
    gk = (v - uv_min_mm[1]) / cell_mm - 0.5 + pad
    dvoid = map_coordinates(d2, [gi.ravel(), gk.ravel()], order=1, mode="nearest").reshape(X.shape)
    prism = np.maximum(dvoid, np.abs(nn) - float(half_thickness_mm))   # < 0 inside the opening prism
    before = int((sdf < 0).sum())
    out = np.maximum(sdf, -prism + float(smooth_mm)).astype(sdf.dtype)
    return out, before - int((out < 0).sum())

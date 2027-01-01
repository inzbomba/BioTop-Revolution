"""Wolff principal stress streamlines, structure-tensor upsampling, and volumetric field export."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.ndimage import zoom

Bounds3D = Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]


def _normalize_bounds(bounds_mm: Any) -> Bounds3D:
    """Normalize bounds_mm to ((x0, x1), (y0, y1), (z0, z1))."""
    if len(bounds_mm) != 3:
        raise ValueError(f"Expected 3 axes in bounds_mm, got {bounds_mm!r}")
    first = bounds_mm[0]
    if isinstance(first, (int, float, np.floating, np.integer)):
        bx, by, bz = float(bounds_mm[0]), float(bounds_mm[1]), float(bounds_mm[2])
        return ((-0.5 * bx, 0.5 * bx), (-0.5 * by, 0.5 * by), (-0.5 * bz, 0.5 * bz))
    return (
        (float(bounds_mm[0][0]), float(bounds_mm[0][1])),
        (float(bounds_mm[1][0]), float(bounds_mm[1][1])),
        (float(bounds_mm[2][0]), float(bounds_mm[2][1])),
    )


def _trilinear_density(xphys_3d: np.ndarray, u: float, v: float, w: float) -> float:
    """Sample scalar density at continuous index coordinates (u, v, w)."""
    nx, ny, nz = xphys_3d.shape
    if u < 0.0 or u > nx - 1 or v < 0.0 or v > ny - 1 or w < 0.0 or w > nz - 1:
        return 0.0
    i0 = min(int(math.floor(u)), nx - 2)
    j0 = min(int(math.floor(v)), ny - 2)
    k0 = min(int(math.floor(w)), nz - 2)
    fx, fy, fz = u - i0, v - j0, w - k0

    c00 = xphys_3d[i0, j0, k0] * (1.0 - fx) + xphys_3d[i0 + 1, j0, k0] * fx
    c01 = xphys_3d[i0, j0, k0 + 1] * (1.0 - fx) + xphys_3d[i0 + 1, j0, k0 + 1] * fx
    c10 = xphys_3d[i0, j0 + 1, k0] * (1.0 - fx) + xphys_3d[i0 + 1, j0 + 1, k0] * fx
    c11 = xphys_3d[i0, j0 + 1, k0 + 1] * (1.0 - fx) + xphys_3d[i0 + 1, j0 + 1, k0 + 1] * fx
    c0 = c00 * (1.0 - fy) + c10 * fy
    c1 = c01 * (1.0 - fy) + c11 * fy
    return float(c0 * (1.0 - fz) + c1 * fz)


def _sample_aligned_dir(
    dirs_3d: np.ndarray,
    u: float,
    v: float,
    w: float,
    v_prev: np.ndarray,
) -> Optional[np.ndarray]:
    """Trilinearly interpolate principal direction with sign-aligned corner vectors."""
    nx, ny, nz, _ = dirs_3d.shape
    if u < 0.0 or u > nx - 1 or v < 0.0 or v > ny - 1 or w < 0.0 or w > nz - 1:
        return None
    i0 = min(int(math.floor(u)), nx - 2)
    j0 = min(int(math.floor(v)), ny - 2)
    k0 = min(int(math.floor(w)), nz - 2)
    fx, fy, fz = u - i0, v - j0, w - k0

    acc = np.zeros(3, dtype=np.float64)
    for di, wx in ((0, 1.0 - fx), (1, fx)):
        for dj, wy in ((0, 1.0 - fy), (1, fy)):
            for dk, wz in ((0, 1.0 - fz), (1, fz)):
                vec = dirs_3d[i0 + di, j0 + dj, k0 + dk].astype(np.float64)
                if float(np.dot(vec, v_prev)) < 0.0:
                    vec = -vec
                acc += (wx * wy * wz) * vec

    norm = float(np.linalg.norm(acc))
    if norm < 1e-8:
        return None
    return acc / norm


def _trace_half_streamline(
    xphys_3d: np.ndarray,
    dirs_3d: np.ndarray,
    dom_mag: np.ndarray,
    start_idx: np.ndarray,
    init_dir: np.ndarray,
    step_vox: float,
    max_steps: int,
    density_thresh: float = 0.28,
) -> Tuple[List[np.ndarray], List[float], List[float]]:
    """Trace one direction of a streamline using RK2 midpoint integration."""
    pts: List[np.ndarray] = []
    stresses: List[float] = []
    aligns: List[float] = []

    pos = start_idx.astype(np.float64).copy()
    v_prev = init_dir.astype(np.float64).copy()
    nx, ny, nz = xphys_3d.shape

    for _ in range(max_steps):
        v1 = _sample_aligned_dir(dirs_3d, pos[0], pos[1], pos[2], v_prev)
        if v1 is None:
            break
        p_mid = pos + 0.5 * step_vox * v1
        if _trilinear_density(xphys_3d, p_mid[0], p_mid[1], p_mid[2]) <= density_thresh:
            break
        v2 = _sample_aligned_dir(dirs_3d, p_mid[0], p_mid[1], p_mid[2], v1)
        if v2 is None:
            break
        if float(np.dot(v2, v_prev)) < 0.15:
            break
        p_next = pos + step_vox * v2
        if _trilinear_density(xphys_3d, p_next[0], p_next[1], p_next[2]) <= density_thresh:
            break

        aligns.append(abs(float(np.dot(v2, v_prev))))
        ix = min(max(int(round(p_next[0])), 0), nx - 1)
        iy = min(max(int(round(p_next[1])), 0), ny - 1)
        iz = min(max(int(round(p_next[2])), 0), nz - 1)
        stresses.append(float(dom_mag[ix, iy, iz]))
        pts.append(p_next.copy())
        pos = p_next
        v_prev = v2

    return pts, stresses, aligns


def _select_dispersed_seeds(
    solid_mask: np.ndarray,
    dom_mag: np.ndarray,
    max_lines: int,
) -> List[Tuple[int, int, int]]:
    """Select up to max_lines high-stress seed voxels spatially dispersed across the solid body."""
    candidates = np.argwhere(solid_mask & (dom_mag > 1e-6))
    if len(candidates) == 0:
        return []

    mags = dom_mag[candidates[:, 0], candidates[:, 1], candidates[:, 2]]
    order = np.argsort(-mags)
    sorted_pts = candidates[order]

    nx, ny, nz = solid_mask.shape
    min_sep = max(1.4, min(nx, ny, nz) * 0.16)
    selected: List[np.ndarray] = []

    for pass_scale in (1.0, 0.5, 0.0):
        sep_sq = (min_sep * pass_scale) ** 2
        for pt in sorted_pts:
            if len(selected) >= max_lines:
                break
            if any(int(pt[0]) == int(s[0]) and int(pt[1]) == int(s[1]) and int(pt[2]) == int(s[2]) for s in selected):
                continue
            if sep_sq > 0.0 and any(float(np.sum((pt - s) ** 2)) < sep_sq for s in selected):
                continue
            selected.append(pt)
        if len(selected) >= max_lines:
            break

    return [(int(p[0]), int(p[1]), int(p[2])) for p in selected]


def trace_wolff_streamlines(
    xphys_3d: np.ndarray,
    principal_dirs_3d: np.ndarray,
    principal_sigmas_3d: np.ndarray,
    bounds_mm: Any,
    max_lines: int = 48,
) -> Dict[str, Any]:
    """Trace RK2 Wolff principal stress streamlines inside active solid voxels (xphys > 0.28)."""
    x3 = np.asarray(xphys_3d, dtype=np.float32)
    dirs = np.asarray(principal_dirs_3d, dtype=np.float32)
    sigmas = np.asarray(principal_sigmas_3d, dtype=np.float32)

    empty_res: Dict[str, Any] = {
        "lines": [],
        "tension_lines": 0,
        "compression_lines": 0,
        "mean_alignment_score": 0.0,
    }
    if x3.ndim != 3 or dirs.shape[:3] != x3.shape or dirs.shape[-1] != 3:
        return empty_res
    nx, ny, nz = x3.shape
    if nx < 2 or ny < 2 or nz < 2 or max_lines <= 0:
        return empty_res

    if sigmas.ndim == 4 and sigmas.shape[:3] == x3.shape and sigmas.shape[-1] >= 3:
        s1 = sigmas[..., 0]
        s3 = sigmas[..., 2]
    elif sigmas.ndim == 3 and sigmas.shape == x3.shape:
        s1 = np.maximum(sigmas, 0.0)
        s3 = np.minimum(sigmas, 0.0)
    else:
        return empty_res

    abs_s1 = np.abs(s1)
    abs_s3 = np.abs(s3)
    dom_mag = np.maximum(abs_s1, abs_s3)
    is_tension = abs_s1 >= abs_s3

    solid_mask = x3 > 0.28
    if not np.any(solid_mask):
        return empty_res

    seeds = _select_dispersed_seeds(solid_mask, dom_mag, int(max_lines))
    if not seeds:
        return empty_res

    (fx0, fx1), (fy0, fy1), (fz0, fz1) = _normalize_bounds(bounds_mm)
    dx = (fx1 - fx0) / max(nx, 1)
    dy = (fy1 - fy0) / max(ny, 1)
    dz = (fz1 - fz0) / max(nz, 1)

    step_vox = 0.5
    max_steps = max(nx, ny, nz) * 3
    lines_out: List[Dict[str, Any]] = []
    all_aligns: List[float] = []
    tension_count = 0
    compression_count = 0

    for si, sj, sk in seeds:
        v0 = dirs[si, sj, sk].astype(np.float64)
        v0_norm = float(np.linalg.norm(v0))
        if v0_norm < 1e-8:
            continue
        v0 /= v0_norm

        seed_pos = np.array([float(si), float(sj), float(sk)], dtype=np.float64)
        fwd_pts, fwd_sig, fwd_aln = _trace_half_streamline(x3, dirs, dom_mag, seed_pos, v0, step_vox, max_steps)
        bwd_pts, bwd_sig, bwd_aln = _trace_half_streamline(x3, dirs, dom_mag, seed_pos, -v0, step_vox, max_steps)

        idx_pts = list(reversed(bwd_pts)) + [seed_pos] + fwd_pts
        if len(idx_pts) < 2:
            continue
        if len(idx_pts) > 64:
            keep = np.unique(np.round(np.linspace(0, len(idx_pts) - 1, 64)).astype(int))
            idx_pts = [idx_pts[int(k)] for k in keep]

        world_pts = [
            [
                round(fx0 + (float(p[0]) + 0.5) * dx, 3),
                round(fy0 + (float(p[1]) + 0.5) * dy, 3),
                round(fz0 + (float(p[2]) + 0.5) * dz, 3),
            ]
            for p in idx_pts
        ]
        line_sigmas = bwd_sig + [float(dom_mag[si, sj, sk])] + fwd_sig
        mean_stress = float(np.mean(line_sigmas)) if line_sigmas else float(dom_mag[si, sj, sk])
        mode = "tension" if bool(is_tension[si, sj, sk]) else "compression"
        if mode == "tension":
            tension_count += 1
        else:
            compression_count += 1

        all_aligns.extend(fwd_aln)
        all_aligns.extend(bwd_aln)
        lines_out.append(
            {
                "points": world_pts,
                "mode": mode,
                "mean_stress_mpa": round(mean_stress, 4),
            }
        )

    mean_align = float(np.mean(all_aligns)) if all_aligns else (1.0 if lines_out else 0.0)
    return {
        "lines": lines_out,
        "tension_lines": tension_count,
        "compression_lines": compression_count,
        "mean_alignment_score": round(mean_align, 4),
    }


def _symmetric_dominant_eigvec_3x3(
    axx: np.ndarray,
    ayy: np.ndarray,
    azz: np.ndarray,
    axy: np.ndarray,
    ayz: np.ndarray,
    axz: np.ndarray,
    _dtype: Any = np.float32,
) -> Tuple[np.ndarray, np.ndarray]:
    """Analytic dominant eigenpair of many real symmetric 3x3 matrices (float32, vectorised).

    Inputs are 1-D arrays (one entry per matrix): the three diagonal terms and the three off-diagonal terms
    (xy, yz, xz). Returns ``(vec, lam1)`` where ``vec`` is ``(n, 3)`` float32 unit eigenvectors of the largest
    eigenvalue and ``lam1`` the largest eigenvalue ``(n,)`` float32 (in the original, un-scaled units).

    Method (no ``np.linalg.eigh``, no ``(n, 3, 3)`` temporary):

    1. scale by the largest |entry| (float32 safety), subtract trace/3,
    2. eigenvalues by the trigonometric (Smith/Kopp) formula: ``lam = q + 2p cos(phi + 2*pi*k/3)``,
    3. eigenvector of ``lam1`` from the cross product of two rows of ``A - lam1 I`` (the pair with the largest
       cross product, i.e. the best conditioned one),
    4. degeneracy: if ``lam1 ~ lam2`` all cross products vanish and ``A - lam1 I`` is (nearly) rank 1 - any vector
       orthogonal to its dominant row spans the eigenspace, so a vector perpendicular to that row is returned;
       for ``A ~ c*I`` the x axis is returned,
    5. one shifted power-iteration step ``(A - lam3 I) v`` to remove float32 round-off in the direction.

    The acos in step 2 amplifies float32 round-off when ``lam1 ~ lam2`` or ``A ~ c*I`` (spectrum spread tiny relative
    to the scale); those few matrices are re-solved with the same code in float64, so the float32 fast path never
    decides ill-conditioned cases.
    """
    f = _dtype
    axx = np.asarray(axx, dtype=f)
    ayy = np.asarray(ayy, dtype=f)
    azz = np.asarray(azz, dtype=f)
    axy = np.asarray(axy, dtype=f)
    ayz = np.asarray(ayz, dtype=f)
    axz = np.asarray(axz, dtype=f)
    n = axx.shape[0]
    if n == 0:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0,), dtype=np.float32)
    one = f(1.0)
    half = f(0.5)

    scale = np.maximum.reduce([np.abs(axx), np.abs(ayy), np.abs(azz), np.abs(axy), np.abs(ayz), np.abs(axz)])
    inv = one / np.maximum(scale, f(1e-30))
    a11 = axx * inv
    a22 = ayy * inv
    a33 = azz * inv
    a12 = axy * inv
    a23 = ayz * inv
    a13 = axz * inv

    q = (a11 + a22 + a33) * f(1.0 / 3.0)
    b11 = a11 - q
    b22 = a22 - q
    b33 = a33 - q
    p2 = (b11 * b11 + b22 * b22 + b33 * b33 + f(2.0) * (a12 * a12 + a23 * a23 + a13 * a13)) * f(1.0 / 6.0)
    p = np.sqrt(p2)
    ip = one / np.maximum(p, f(1e-8) if f is np.float32 else f(1e-30))
    # det(B / p) / 2, with B = A - qI (symmetric)
    det_b = (
        b11 * (b22 * b33 - a23 * a23)
        - a12 * (a12 * b33 - a23 * a13)
        + a13 * (a12 * a23 - b22 * a13)
    )
    r = np.clip(det_b * (ip * ip * ip) * half, f(-1.0), one)
    phi = np.arccos(r) * f(1.0 / 3.0)
    lam1 = q + f(2.0) * p * np.cos(phi)
    lam3 = q + f(2.0) * p * np.cos(phi + f(2.0 * math.pi / 3.0))

    # Rows of M = A - lam1 I
    m11 = a11 - lam1
    m22 = a22 - lam1
    m33 = a33 - lam1
    r0 = (m11, a12, a13)
    r1 = (a12, m22, a23)
    r2 = (a13, a23, m33)

    def _cross(u: Tuple[np.ndarray, ...], w: Tuple[np.ndarray, ...]) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        return (
            u[1] * w[2] - u[2] * w[1],
            u[2] * w[0] - u[0] * w[2],
            u[0] * w[1] - u[1] * w[0],
        )

    c0 = _cross(r0, r1)
    c1 = _cross(r0, r2)
    c2 = _cross(r1, r2)
    n0 = c0[0] * c0[0] + c0[1] * c0[1] + c0[2] * c0[2]
    n1 = c1[0] * c1[0] + c1[1] * c1[1] + c1[2] * c1[2]
    n2 = c2[0] * c2[0] + c2[1] * c2[1] + c2[2] * c2[2]
    use1 = (n1 > n0) & (n1 >= n2)
    use2 = (n2 > n0) & (n2 > n1)
    vx = np.where(use2, c2[0], np.where(use1, c1[0], c0[0]))
    vy = np.where(use2, c2[1], np.where(use1, c1[1], c0[1]))
    vz = np.where(use2, c2[2], np.where(use1, c1[2], c0[2]))
    nn = np.maximum(np.maximum(n0, n1), n2)

    # Degenerate branch: A - lam1 I has (numerically) rank <= 1, i.e. lam1 ~ lam2 -> the cross products vanish
    # relative to the squared row length. Take a vector perpendicular to the largest row (it lies in the eigenspace).
    l0 = r0[0] * r0[0] + r0[1] * r0[1] + r0[2] * r0[2]
    l1 = r1[0] * r1[0] + r1[1] * r1[1] + r1[2] * r1[2]
    l2 = r2[0] * r2[0] + r2[1] * r2[1] + r2[2] * r2[2]
    lr = np.maximum(np.maximum(l0, l1), l2)
    iso_tol = f((50.0 * float(np.finfo(f).eps)) ** 2)
    iso = lr < iso_tol  # A ~ c I (or zero): any direction is an eigenvector
    deg = (nn < f(1e-8) * lr * lr) | iso
    if np.any(deg):
        pick1 = (l1 > l0) & (l1 >= l2)
        pick2 = (l2 > l0) & (l2 > l1)
        rx = np.where(pick2, r2[0], np.where(pick1, r1[0], r0[0]))
        ry = np.where(pick2, r2[1], np.where(pick1, r1[1], r0[1]))
        rz = np.where(pick2, r2[2], np.where(pick1, r1[2], r0[2]))
        # cross with the coordinate axis least aligned with the row
        ax_ = np.abs(rx)
        ay_ = np.abs(ry)
        az_ = np.abs(rz)
        use_x = (ax_ <= ay_) & (ax_ <= az_)
        use_y = (~use_x) & (ay_ <= az_)
        # row x e_x = (0, rz, -ry); row x e_y = (-rz, 0, rx); row x e_z = (ry, -rx, 0)
        zero = f(0.0)
        dx = np.where(use_x, zero, np.where(use_y, -rz, ry))
        dy = np.where(use_x, rz, np.where(use_y, zero, -rx))
        dz = np.where(use_x, -ry, np.where(use_y, rx, zero))
        dx = np.where(iso, one, dx)
        dy = np.where(iso, zero, dy)
        dz = np.where(iso, zero, dz)
        vx = np.where(deg, dx, vx)
        vy = np.where(deg, dy, vy)
        vz = np.where(deg, dz, vz)

    ln = np.sqrt(vx * vx + vy * vy + vz * vz)
    flat = ln < f(1e-30)
    ln = np.where(flat, one, ln)
    vx = np.where(flat, one, vx / ln)
    vy = np.where(flat, f(0.0), vy / ln)
    vz = np.where(flat, f(0.0), vz / ln)

    # One shifted power-iteration step (A - lam3 I) v: pulls the vector onto the dominant eigenspace
    wx = (a11 - lam3) * vx + a12 * vy + a13 * vz
    wy = a12 * vx + (a22 - lam3) * vy + a23 * vz
    wz = a13 * vx + a23 * vy + (a33 - lam3) * vz
    wn = np.sqrt(wx * wx + wy * wy + wz * wz)
    ok = wn > f(1e-12)
    wn = np.maximum(wn, f(1e-30))
    vx = np.where(ok, wx / wn, vx)
    vy = np.where(ok, wy / wn, vy)
    vz = np.where(ok, wz / wn, vz)

    vec = np.stack([vx, vy, vz], axis=1).astype(np.float32)
    lam1_out = (lam1 * scale).astype(np.float32)

    if f is np.float32:
        # float32 acos amplifies round-off near lam1 ~ lam2 (r ~ -1) and near isotropy (p ~ 0): redo those in float64
        risky = (r < f(-0.9)) | (p < f(0.06))
        risky &= scale > 0.0
        if np.any(risky):
            sel = np.flatnonzero(risky)
            v64, l64 = _symmetric_dominant_eigvec_3x3(
                axx[sel].astype(np.float64),
                ayy[sel].astype(np.float64),
                azz[sel].astype(np.float64),
                axy[sel].astype(np.float64),
                ayz[sel].astype(np.float64),
                axz[sel].astype(np.float64),
                _dtype=np.float64,
            )
            vec[sel] = v64
            lam1_out[sel] = l64
    return vec, lam1_out


def _axis_interp(src_n: int, dst_n: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Linear-interpolation indices/weights equal to ``scipy.ndimage.zoom(order=1)`` along one axis.

    scipy maps output index ``i`` to input coordinate ``i * (src_n - 1) / (dst_n - 1)``.
    """
    if dst_n <= 1 or src_n <= 1:
        pos = np.zeros(max(dst_n, 1), dtype=np.float64)
    else:
        pos = np.arange(dst_n, dtype=np.float64) * ((src_n - 1) / (dst_n - 1))
    i0 = np.minimum(np.floor(pos).astype(np.int64), max(src_n - 2, 0))
    i1 = np.minimum(i0 + 1, src_n - 1)
    frac = (pos - i0).astype(np.float32)
    return i0, i1, frac


def upsample_principal_dir_field(
    principal_dirs_3d: np.ndarray,
    target_shape: Tuple[int, int, int],
    active_mask: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Upsample a principal direction field via structure-tensor (v outer v) interpolation to avoid +-v cancellation.

    The structure tensor ``v (x) v`` is interpolated trilinearly (identical to ``scipy.ndimage.zoom(order=1)``) and the
    dominant eigenvector is extracted - but only on *active* target voxels:

    * by default the active set is derived from the field itself (target voxels whose interpolated tensor trace is
      non-zero, i.e. everything near non-zero source directions; void stays zero exactly as before),
    * ``active_mask`` (optional, bool array of ``target_shape``, e.g. ``rho > 0.03``) restricts the work further:
      voxels outside the mask get the zero vector.

    No ``(n_vox, 3, 3)`` float64 tensor and no ``np.linalg.eigh`` call on empty space are used; the eigenvector comes
    from an analytic float32 solver (:func:`_symmetric_dominant_eigvec_3x3`). Output: ``(tx, ty, tz, 3)`` float32,
    unit vectors on active voxels, zeros elsewhere (sign of each vector is arbitrary, as for ``eigh``).
    """
    dirs = np.asarray(principal_dirs_3d, dtype=np.float32)
    tx, ty, tz = int(target_shape[0]), int(target_shape[1]), int(target_shape[2])
    if dirs.ndim != 4 or dirs.shape[-1] != 3:
        raise ValueError(f"Expected principal_dirs_3d shape (nx, ny, nz, 3), got {dirs.shape}")

    sx, sy, sz, _ = dirs.shape
    if (sx, sy, sz) == (tx, ty, tz):
        d64 = dirs.astype(np.float64)
        norms = np.linalg.norm(d64, axis=-1, keepdims=True)
        out = np.where(norms > 1e-12, d64 / np.maximum(norms, 1e-12), 0.0)
        if active_mask is not None:
            out = np.where(np.asarray(active_mask, dtype=bool)[..., None], out, 0.0)
        return out.astype(np.float32)

    out = np.zeros((tx, ty, tz, 3), dtype=np.float32)
    if min(tx, ty, tz, sx, sy, sz) < 1:
        return out

    vx = dirs[..., 0]
    vy = dirs[..., 1]
    vz = dirs[..., 2]
    # (n_src, 6) float32 structure tensors: xx yy zz xy yz xz
    src = np.stack([vx * vx, vy * vy, vz * vz, vx * vy, vy * vz, vx * vz], axis=-1).reshape(-1, 6)
    tr_src = src[:, 0] + src[:, 1] + src[:, 2]
    nz_src = (tr_src > 0.0).reshape(sx, sy, sz)
    if not np.any(nz_src):
        return out

    # A target voxel can be non-zero only if one of the 8 source corners of its cell is non-zero
    cell = nz_src.copy()
    cell[:-1] |= nz_src[1:]
    t1 = cell.copy()
    t1[:, :-1] |= cell[:, 1:]
    t2 = t1.copy()
    t2[:, :, :-1] |= t1[:, :, 1:]
    cell = t2

    ix0, ix1, fx = _axis_interp(sx, tx)
    iy0, iy1, fy = _axis_interp(sy, ty)
    iz0, iz1, fz = _axis_interp(sz, tz)
    cand = cell[ix0[:, None, None], iy0[None, :, None], iz0[None, None, :]]
    if active_mask is not None:
        am = np.asarray(active_mask, dtype=bool)
        if am.shape != (tx, ty, tz):
            raise ValueError(f"active_mask shape {am.shape} != target_shape {(tx, ty, tz)}")
        cand &= am
    flat_cand = np.flatnonzero(cand)
    del cand
    if flat_cand.size == 0:
        return out

    out_flat = out.reshape(-1, 3)
    chunk = 1 << 17
    syz = sy * sz
    for c0 in range(0, flat_cand.size, chunk):
        fidx = flat_cand[c0 : c0 + chunk]
        ti = fidx // (ty * tz)
        rem = fidx - ti * (ty * tz)
        tj = rem // tz
        tk = rem - tj * tz
        wx1 = fx[ti]
        wy1 = fy[tj]
        wz1 = fz[tk]
        wx0 = np.float32(1.0) - wx1
        wy0 = np.float32(1.0) - wy1
        wz0 = np.float32(1.0) - wz1
        acc = np.zeros((fidx.size, 6), dtype=np.float32)
        for xi, wxx in ((ix0[ti], wx0), (ix1[ti], wx1)):
            for yi, wyy in ((iy0[tj], wy0), (iy1[tj], wy1)):
                wxy = wxx * wyy
                base = xi * syz + yi * sz
                for zi, wzz in ((iz0[tk], wz0), (iz1[tk], wz1)):
                    acc += (wxy * wzz)[:, None] * src[base + zi]
        trace = acc[:, 0] + acc[:, 1] + acc[:, 2]
        keep = trace > np.float32(1e-10)
        if not np.any(keep):
            continue
        sel = np.flatnonzero(keep)
        a = acc[sel]
        vec, lam1 = _symmetric_dominant_eigvec_3x3(a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5])
        good = lam1 > np.float32(1e-10)
        out_flat[fidx[sel[good]]] = vec[good]
    return out


# --------------------------------------------------------------------------------------------------------------
# Growth-phase telemetry for the "Living Morphogenesis" shader (vertex attribute aGrowthPhase)
# --------------------------------------------------------------------------------------------------------------

_FLOW_ANISOTROPY = 0.4  # distance along the local principal direction counts 0.4x (growth follows the force flow)


def _zone_field(zone: Any, key: str, default: Any = None) -> Any:
    if isinstance(zone, dict):
        return zone.get(key, default)
    return getattr(zone, key, default)


def _as_vec3(value: Any) -> np.ndarray:
    arr = np.asarray(value, dtype=np.float32).reshape(-1)
    if arr.size != 3 or not np.all(np.isfinite(arr)):
        raise ValueError(f"Expected a finite 3-vector, got {value!r}")
    return arr


def _polygon_prism_displacement(pts: np.ndarray, poly: np.ndarray, center: np.ndarray, h: float, axis: str = "z") -> np.ndarray:
    """Displacement to the polygon prism of height ``h`` along ``axis`` (exact polygon, as in precision.zone_to_manifold)."""
    from biotopo.models import POLYGON_AXES

    order = list(POLYGON_AXES.get(axis, POLYGON_AXES["z"]))
    pts, cz = pts[:, order], float(center[order[2]])               # work in (polygon u, polygon v, height)
    p = pts[:, :2]
    a, b = poly, np.roll(poly, -1, axis=0)
    best_d2 = np.full(len(p), np.inf, dtype=np.float32)
    best = np.zeros((len(p), 2), dtype=np.float32)
    inside = np.zeros(len(p), dtype=bool)
    for i in range(len(a)):
        e = b[i] - a[i]
        ee = float(e @ e)
        t = np.clip(((p - a[i]) @ e) / ee, 0.0, 1.0) if ee > 1e-12 else np.zeros(len(p), dtype=np.float32)
        dv = p - (a[i][None, :] + t[:, None] * e[None, :])
        d2 = np.einsum("ij,ij->i", dv, dv)
        better = d2 < best_d2
        best = np.where(better[:, None], dv, best)
        best_d2 = np.where(better, d2, best_d2)
        cross = ((a[i, 1] > p[:, 1]) != (b[i, 1] > p[:, 1])) & (
            p[:, 0] < (b[i, 0] - a[i, 0]) * (p[:, 1] - a[i, 1]) / (b[i, 1] - a[i, 1] + 1e-30) + a[i, 0]
        )
        inside ^= cross
    out = np.zeros_like(pts)
    out[:, :2] = np.where(inside[:, None], 0.0, best)
    dz = pts[:, 2] - cz
    out[:, 2] = dz - np.clip(dz, -0.5 * h, 0.5 * h)
    world = np.empty_like(out)
    world[:, order] = out
    return world.astype(np.float32, copy=False)


def _zone_displacement(points: np.ndarray, zone: Any) -> np.ndarray:
    """Vector from the nearest point of ``zone`` to every point (``(n, 3)`` float32; zero inside the zone).

    Accepted ``zone`` formats (all lengths in the same units as the coordinates, usually mm):

    * **FunctionalZone-like** object or dict: ``center`` (3,) plus ``shape`` in ``sphere | cylinder | box | ellipsoid |
      dome | polygon`` and ``radius``, ``hole_radius`` (Y half-axis of box / ellipsoid / dome when > 0.2), ``height``,
      ``axis`` (``x|y|z``, cylinders) - the same semantics as :class:`biotopo.models.FunctionalZone`. Without ``shape`` a
      zone with only ``radius`` is a sphere. A bolt hole (``hole_radius`` of cylinders) is ignored: the zone is solid.
    * **Box by size**: dict with ``center`` and ``size`` (3,) full extents (``half_size`` also accepted).
    * **AABB**: dict with ``min`` and ``max`` (3,), or ``aabb`` = ``[[x0, y0, z0], [x1, y1, z1]]``.
    * **Points**: array-like ``(m, 3)`` (or a single ``(3,)`` point): the zone is the point set.
    * Objects exposing ``bounds`` (``trimesh``) are treated as their AABB.
    """
    pts = points
    if isinstance(zone, (list, tuple, np.ndarray)) and not isinstance(zone, dict):
        cloud = np.asarray(zone, dtype=np.float32)
        if cloud.ndim == 1 and cloud.size == 3:
            cloud = cloud[None, :]
        if cloud.ndim != 2 or cloud.shape[1] != 3 or cloud.shape[0] == 0:
            raise ValueError(f"Point-set zone must have shape (m, 3), got {cloud.shape}")
        if cloud.shape[0] <= 24:
            best = None
            best_d2 = None
            for c in cloud:
                dv = pts - c[None, :]
                d2 = np.einsum("ij,ij->i", dv, dv)
                if best is None:
                    best, best_d2 = dv, d2
                else:
                    better = d2 < best_d2
                    best = np.where(better[:, None], dv, best)
                    best_d2 = np.where(better, d2, best_d2)
            return best.astype(np.float32, copy=False)
        from scipy.spatial import cKDTree

        _, idx = cKDTree(cloud).query(pts, k=1)
        return (pts - cloud[idx]).astype(np.float32, copy=False)

    bounds = _zone_field(zone, "bounds")
    if bounds is not None and _zone_field(zone, "center") is None:
        b = np.asarray(bounds, dtype=np.float32).reshape(2, 3)
        return pts - np.clip(pts, b[0], b[1])
    aabb = _zone_field(zone, "aabb")
    zmin, zmax = _zone_field(zone, "min"), _zone_field(zone, "max")
    if aabb is not None:
        b = np.asarray(aabb, dtype=np.float32).reshape(2, 3)
        return pts - np.clip(pts, np.minimum(b[0], b[1]), np.maximum(b[0], b[1]))
    if zmin is not None and zmax is not None:
        lo, hi = _as_vec3(zmin), _as_vec3(zmax)
        return pts - np.clip(pts, np.minimum(lo, hi), np.maximum(lo, hi))

    center = _zone_field(zone, "center")
    if center is None:
        raise ValueError(f"Unsupported zone format (no center/min/max/aabb/points): {zone!r}")
    c = _as_vec3(center)
    v = pts - c[None, :]
    size = _zone_field(zone, "size")
    half_size = _zone_field(zone, "half_size")
    if size is not None or half_size is not None:
        half = _as_vec3(half_size) if half_size is not None else 0.5 * _as_vec3(size)
        return v - np.clip(v, -half, half)

    shape = str(_zone_field(zone, "shape", "sphere") or "sphere").lower()
    radius = max(float(_zone_field(zone, "radius", 1.0) or 1.0), 1e-6)
    hole = float(_zone_field(zone, "hole_radius", 0.0) or 0.0)
    height = max(float(_zone_field(zone, "height", 2.0 * radius) or 2.0 * radius), 1e-6)
    if shape == "sphere":
        r = np.sqrt(np.einsum("ij,ij->i", v, v))
        k = np.maximum(0.0, 1.0 - radius / np.maximum(r, 1e-12))
        return (v * k[:, None]).astype(np.float32)
    if shape in ("box", "ellipsoid", "dome", "polygon"):
        semi = np.array([radius, hole if hole > 0.2 else radius, 0.5 * height], dtype=np.float32)
        if shape == "polygon":
            poly = _zone_field(zone, "polygon_xy")
            if poly is not None and len(poly) >= 3:
                return _polygon_prism_displacement(pts, np.asarray(poly, dtype=np.float32).reshape(-1, 2), c, max(1.0, height),
                                                   str(_zone_field(zone, "axis", "z") or "z").lower())
        if shape == "dome":
            # Same as precision.zone_to_manifold: upper half of ellipsoid [r, ry, h], base plane at cz - h/2.
            semi_d = np.array([radius, hole if hole > 0.2 else radius, height], dtype=np.float32)
            w = v + np.array([0.0, 0.0, 0.5 * height], dtype=np.float32)[None, :]
            below = np.minimum(w[:, 2], 0.0)
            w = w.copy()
            w[:, 2] = np.maximum(w[:, 2], 0.0)
            u = w / semi_d[None, :]
            ru = np.sqrt(np.einsum("ij,ij->i", u, u))
            k = np.maximum(0.0, 1.0 - 1.0 / np.maximum(ru, 1e-12))
            out = (u * k[:, None] * semi_d[None, :]).astype(np.float32)
            out[:, 2] += below  # points under the base plane keep their vertical gap
            return out
        if shape == "ellipsoid":
            u = v / semi[None, :]
            ru = np.sqrt(np.einsum("ij,ij->i", u, u))
            k = np.maximum(0.0, 1.0 - 1.0 / np.maximum(ru, 1e-12))
            return (u * k[:, None] * semi[None, :]).astype(np.float32)
        return v - np.clip(v, -semi, semi)
    # cylinder (default for unknown shapes with a height)
    ax = {"x": 0, "y": 1, "z": 2}.get(str(_zone_field(zone, "axis", "z") or "z").lower(), 2)
    rad_idx = [i for i in range(3) if i != ax]
    out = np.zeros_like(v)
    va = v[:, ax]
    out[:, ax] = va - np.clip(va, -0.5 * height, 0.5 * height)
    vr = v[:, rad_idx]
    rr = np.sqrt(np.einsum("ij,ij->i", vr, vr))
    k = np.maximum(0.0, 1.0 - radius / np.maximum(rr, 1e-12))
    out[:, rad_idx[0]] = vr[:, 0] * k
    out[:, rad_idx[1]] = vr[:, 1] * k
    return out.astype(np.float32, copy=False)


def _min_zone_distance(
    points: np.ndarray,
    zones: Any,
    flow: Optional[np.ndarray],
) -> Optional[np.ndarray]:
    """Minimum (optionally flow-weighted) distance from every point to the union of ``zones``; None if no zones."""
    if zones is None:
        return None
    if isinstance(zones, dict) or not hasattr(zones, "__iter__") or hasattr(zones, "center") or hasattr(zones, "bounds"):
        zones = [zones]  # one zone object (FunctionalZone / pydantic / trimesh / dict)
    elif isinstance(zones, np.ndarray) and (
        (zones.ndim == 1 and zones.size == 3) or (zones.ndim == 2 and zones.shape[1] == 3)
    ):
        zones = [zones]  # a bare (3,) point or (m, 3) cloud is ONE zone
    elif isinstance(zones, (list, tuple)) and len(zones) == 3 and all(
        isinstance(x, (int, float, np.integer, np.floating)) for x in zones
    ):
        zones = [zones]  # a bare [x, y, z] point
    best: Optional[np.ndarray] = None
    for z in zones:
        if z is None:
            continue
        disp = _zone_displacement(points, z)
        d2 = np.einsum("ij,ij->i", disp, disp)
        if flow is not None:
            along = np.einsum("ij,ij->i", disp, flow)
            d2 = np.maximum(d2 - (1.0 - _FLOW_ANISOTROPY ** 2) * along * along, 0.0)
        best = d2 if best is None else np.minimum(best, d2)
    if best is None:
        return None
    return np.sqrt(best).astype(np.float32, copy=False)


def compute_organic_growth_phase(
    coords_or_vertices: Any,
    anchor_zones: Any,
    load_zones: Any,
    principal_dirs: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Normalised growth phase in ``[0, 1]`` per vertex: 0 at supports (anchors), 1 at loads, monotone along the flow.

    Feeds the per-vertex attribute ``aGrowthPhase`` of the "Living Morphogenesis" GLSL shader (growth front travels
    from the supports along the force flow to the loads) without geodesic computation in JS. Fully vectorised, no
    Python loop over vertices (< 30 ms for 150k vertices and a handful of zones).

    ``phase = d_A / (d_A + d_L)`` where ``d_A`` / ``d_L`` is the distance to the nearest anchor / load zone. This is 0 inside
    an anchor zone, 1 inside a load zone and strictly increases when moving from an anchor towards a load.
    When ``principal_dirs`` is given the distances are *flow-weighted*: displacement along the local principal stress
    direction counts 0.4x, so the iso-phase surfaces elongate along the force flow.

    Parameters
    ----------
    coords_or_vertices:
        ``(n, 3)`` vertex coordinates (mm) - or any array ``(..., 3)`` (e.g. a voxel-centre grid; the result has the
        shape ``(...)``) - or an object with ``.vertices`` (``trimesh.Trimesh``).
    anchor_zones, load_zones:
        One zone or a list of zones. A zone is a FunctionalZone-like object or dict (``center``, ``shape``,
        ``radius``, ``hole_radius``, ``height``, ``axis``), a box dict ``{"center", "size"}``, an AABB
        ``{"min", "max"}`` / ``{"aabb": [[x0, y0, z0], [x1, y1, z1]]}``, or a point array ``(m, 3)`` (see
        :func:`_zone_displacement`). ``None`` / ``[]`` = no zones of that kind.
    principal_dirs:
        Optional per-vertex principal direction ``(n, 3)`` (same order as the vertices), or one global ``(3,)``
        direction. Non-unit vectors are normalised, zero vectors mean "isotropic". Ignored where invalid.

    Returns
    -------
    ``float32`` array in ``[0, 1]``. Edge cases: a vertex in both an anchor and a load zone gets 0 (supports win);
    missing anchors -> ``1 - d_L / max(d_L)`` (growth ends at the loads); missing loads -> ``d_A / max(d_A)``; no zones at
    all (or no vertices) -> zeros; non-finite coordinates -> 0.
    """
    verts = getattr(coords_or_vertices, "vertices", coords_or_vertices)
    pts_all = np.asarray(verts, dtype=np.float32)
    if pts_all.ndim < 2 or pts_all.shape[-1] != 3:
        raise ValueError(f"coords_or_vertices must have shape (..., 3), got {pts_all.shape}")
    lead = pts_all.shape[:-1]
    pts = pts_all.reshape(-1, 3)
    n = pts.shape[0]
    if n == 0:
        return np.zeros(lead, dtype=np.float32)
    finite = np.isfinite(pts).all(axis=1)
    if not finite.all():
        pts = np.where(finite[:, None], pts, 0.0)

    flow: Optional[np.ndarray] = None
    if principal_dirs is not None:
        pd = np.asarray(principal_dirs, dtype=np.float32)
        if pd.shape == (3,):
            pd = np.broadcast_to(pd, (n, 3))
        if pd.ndim >= 2 and pd.shape[-1] == 3 and pd.size == n * 3:
            pd = pd.reshape(n, 3)
            nrm = np.sqrt(np.einsum("ij,ij->i", pd, pd))
            flow = np.where((nrm > 1e-8)[:, None], pd / np.maximum(nrm, 1e-8)[:, None], 0.0).astype(np.float32)
            if not np.isfinite(flow).all():
                flow = np.nan_to_num(flow)
        else:
            flow = None

    d_a = _min_zone_distance(pts, anchor_zones, flow)
    d_l = _min_zone_distance(pts, load_zones, flow)

    if d_a is None and d_l is None:
        phase = np.zeros(n, dtype=np.float32)
    elif d_a is None:
        top = float(np.max(d_l))
        phase = 1.0 - d_l / top if top > 1e-12 else np.ones(n, dtype=np.float32)
    elif d_l is None:
        top = float(np.max(d_a))
        phase = d_a / top if top > 1e-12 else np.zeros(n, dtype=np.float32)
    else:
        denom = d_a + d_l
        phase = np.where(d_a <= 0.0, 0.0, d_a / np.maximum(denom, 1e-12))
    phase = np.clip(phase, 0.0, 1.0).astype(np.float32)
    if not finite.all():
        phase = np.where(finite, phase, 0.0).astype(np.float32)
    return phase.reshape(lead)


def export_volumetric_field_npz(
    path: Path,
    xphys_3d: np.ndarray,
    vm_3d: np.ndarray,
    principal_dirs_3d: np.ndarray,
    principal_sigmas_3d: np.ndarray,
    bounds_mm: Any,
    metadata: dict,
) -> Path:
    """Save 3D FEM density, Von Mises stress, principal stress tensors, bounds, and metadata to compressed .npz."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    norm_bounds = _normalize_bounds(bounds_mm)
    np.savez_compressed(
        out_path,
        xphys_3d=np.asarray(xphys_3d, dtype=np.float32),
        vm_3d=np.asarray(vm_3d, dtype=np.float32),
        principal_dirs_3d=np.asarray(principal_dirs_3d, dtype=np.float32),
        principal_sigmas_3d=np.asarray(principal_sigmas_3d, dtype=np.float32),
        bounds_mm=np.asarray(norm_bounds, dtype=np.float32),
        metadata_json=np.array(json.dumps(metadata or {}, ensure_ascii=False)),
    )
    return out_path


def serialize_growth_frames_json(
    growth_frames: List[Dict[str, Any]],
    dims: Tuple[int, int, int],
    bounds_mm: Any,
    max_voxels_per_frame: int = 1800,
) -> Dict[str, Any]:
    """Serialize FEMResult.growth_frames into compact JSON-ready voxel clouds for 3D timeline playback."""
    nx, ny, nz = int(dims[0]), int(dims[1]), int(dims[2])
    norm_bounds = _normalize_bounds(bounds_mm)
    (fx0, fx1), (fy0, fy1), (fz0, fz1) = norm_bounds
    dx = (fx1 - fx0) / max(nx, 1)
    dy = (fy1 - fy0) / max(ny, 1)
    dz = (fz1 - fz0) / max(nz, 1)

    xs = fx0 + (np.arange(nx, dtype=np.float32) + 0.5) * dx
    ys = fy0 + (np.arange(ny, dtype=np.float32) + 0.5) * dy
    zs = fz0 + (np.arange(nz, dtype=np.float32) + 0.5) * dz
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    X_flat = X.ravel()
    Y_flat = Y.ravel()
    Z_flat = Z.ravel()

    cap = max(1, int(max_voxels_per_frame))
    frames_out: List[Dict[str, Any]] = []
    for fr in growth_frames or []:
        arr = np.asarray(fr["xphys"], dtype=np.float32).ravel()
        if arr.size != nx * ny * nz:
            continue
        mask = arr > 0.22
        if not np.any(mask):
            mask = arr > 0.05
        idx = np.flatnonzero(mask)
        if idx.size > cap:
            pick = np.unique(np.round(np.linspace(0, idx.size - 1, cap)).astype(int))
            idx = idx[pick]

        positions = [
            [round(float(X_flat[i]), 2), round(float(Y_flat[i]), 2), round(float(Z_flat[i]), 2)]
            for i in idx
        ]
        densities = [round(float(arr[i]), 3) for i in idx]
        frames_out.append(
            {
                "progress_pct": round(float(fr.get("progress_pct", 100.0)), 1),
                "iteration": int(fr.get("iteration", 0)),
                "beta": round(float(fr.get("beta", 1.0)), 2),
                "compliance": round(float(fr.get("compliance", 0.0)), 4),
                "volfrac": round(float(fr.get("volfrac", 0.0)), 4),
                "voxel_count": len(positions),
                "positions": positions,
                "densities": densities,
            }
        )

    return {
        "dims": [nx, ny, nz],
        "bounds_mm": [[round(fx0, 3), round(fx1, 3)], [round(fy0, 3), round(fy1, 3)], [round(fz0, 3), round(fz1, 3)]],
        "voxel_size_mm": [round(dx, 3), round(dy, 3), round(dz, 3)],
        "frame_count": len(frames_out),
        "frames": frames_out,
    }

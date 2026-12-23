"""D12: Two-level Narrow-Band SDF & Numba-accelerated CPU capsule SDF (with pure NumPy fallback).

Zero hard dependencies: works on any CPU server (including headless VPS without GPU).
When `numba` is installed, dense capsule SDF batches automatically compile via `@njit(parallel=True)`.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Tuple

import numpy as np
from scipy.ndimage import binary_dilation, map_coordinates

try:
    import numba  # type: ignore[import-untyped]

    _HAS_NUMBA = True
except Exception:
    numba = None  # type: ignore[assignment]
    _HAS_NUMBA = False


if _HAS_NUMBA:

    @numba.njit(parallel=True, fastmath=True, cache=True)
    def _capsule_sdf_numba(
        points: np.ndarray,
        seg_a: np.ndarray,
        seg_b: np.ndarray,
        seg_r: np.ndarray,
    ) -> np.ndarray:
        n_pts = points.shape[0]
        n_seg = seg_a.shape[0]
        out = np.empty(n_pts, dtype=np.float32)
        for i in numba.prange(n_pts):
            px = points[i, 0]
            py = points[i, 1]
            pz = points[i, 2]
            best = np.float32(1e30)
            for j in range(n_seg):
                ax = seg_a[j, 0]
                ay = seg_a[j, 1]
                az = seg_a[j, 2]
                abx = seg_b[j, 0] - ax
                aby = seg_b[j, 1] - ay
                abz = seg_b[j, 2] - az
                denom = abx * abx + aby * aby + abz * abz
                if denom > np.float32(1e-12):
                    t = ((px - ax) * abx + (py - ay) * aby + (pz - az) * abz) / denom
                    if t < np.float32(0.0):
                        t = np.float32(0.0)
                    elif t > np.float32(1.0):
                        t = np.float32(1.0)
                else:
                    t = np.float32(0.0)
                dx = px - (ax + t * abx)
                dy = py - (ay + t * aby)
                dz = pz - (az + t * abz)
                d = np.sqrt(dx * dx + dy * dy + dz * dz) - seg_r[j]
                if d < best:
                    best = d
            out[i] = best
        return out


def has_numba() -> bool:
    return bool(_HAS_NUMBA)


def capsule_sdf_batch_cpu(
    points_xyz: np.ndarray,
    seg_a: np.ndarray,
    seg_b: np.ndarray,
    seg_r: np.ndarray,
) -> Tuple[np.ndarray, str]:
    """Compute exact minimum signed distance from points_xyz (N, 3) to capsules (M, 3)-(M, 3), radius (M,).

    Uses Numba parallel JIT when available and N >= 2048; otherwise vectorized NumPy chunks.
    Returns (distances_f32, backend_name).
    """
    pts = np.ascontiguousarray(points_xyz, dtype=np.float32)
    a = np.ascontiguousarray(seg_a, dtype=np.float32)
    b = np.ascontiguousarray(seg_b, dtype=np.float32)
    r = np.ascontiguousarray(seg_r, dtype=np.float32)
    n_pts = pts.shape[0]
    n_seg = a.shape[0]
    if n_pts == 0:
        return np.zeros((0,), dtype=np.float32), "empty"
    if n_seg == 0:
        return np.full((n_pts,), np.float32(1e6), dtype=np.float32), "empty"

    if _HAS_NUMBA and n_pts >= 2048:
        try:
            return _capsule_sdf_numba(pts, a, b, r), "numba_cpu"
        except Exception:
            pass

    out = np.full((n_pts,), np.float32(1e30), dtype=np.float32)
    ab = b - a
    denom = np.maximum(np.sum(ab * ab, axis=1), np.float32(1e-12))
    seg_chunk = 64
    for s0 in range(0, n_seg, seg_chunk):
        s1 = min(n_seg, s0 + seg_chunk)
        ac = a[s0:s1]
        abc = ab[s0:s1]
        dc = denom[s0:s1]
        rc = r[s0:s1]
        pa = pts[:, None, :] - ac[None, :, :]
        t = np.sum(pa * abc[None, :, :], axis=2) / dc[None, :]
        t = np.clip(t, np.float32(0.0), np.float32(1.0))
        diff = pa - t[:, :, None] * abc[None, :, :]
        dist = np.sqrt(np.sum(diff * diff, axis=2)) - rc[None, :]
        out = np.minimum(out, np.min(dist, axis=1))
    return out.astype(np.float32, copy=False), "numpy_cpu"


def evaluate_narrow_band_sdf(
    coarse_eval_fn: Callable[[np.ndarray], np.ndarray],
    fine_eval_fn: Callable[[np.ndarray], np.ndarray],
    xs: np.ndarray,
    ys: np.ndarray,
    zs: np.ndarray,
    *,
    stride: int = 4,
    band_voxels: int = 3,
    far_value: Optional[float] = None,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Two-level Narrow-Band SDF evaluation reducing fine-grid evaluations & peak RAM.

    Evaluates `coarse_eval_fn` on subsampled axes (`::stride`), dilates the surface band
    mask (|phi_c| <= band_mm or sign-change cell), and calls `fine_eval_fn` strictly on
    active fine-grid points. Outside the band, sign is preserved using the coarse field.
    """
    xs = np.asarray(xs, dtype=np.float32)
    ys = np.asarray(ys, dtype=np.float32)
    zs = np.asarray(zs, dtype=np.float32)
    nx, ny, nz = len(xs), len(ys), len(zs)
    total_vox = int(nx * ny * nz)
    st = max(2, int(stride))

    dx = float(abs(xs[1] - xs[0])) if nx > 1 else 1.0
    dy = float(abs(ys[1] - ys[0])) if ny > 1 else 1.0
    dz = float(abs(zs[1] - zs[0])) if nz > 1 else 1.0
    h_fine = max(dx, dy, dz, 1e-4)
    h_coarse = h_fine * st
    band_mm = float(max(2.0 * h_coarse, (band_voxels + 0.5) * h_fine + 0.87 * h_coarse))

    cxs = xs[::st]
    cys = ys[::st]
    czs = zs[::st]
    if cxs[-1] != xs[-1]:
        cxs = np.append(cxs, xs[-1])
    if cys[-1] != ys[-1]:
        cys = np.append(cys, ys[-1])
    if czs[-1] != zs[-1]:
        czs = np.append(czs, zs[-1])

    cx, cy, cz = np.meshgrid(cxs, cys, czs, indexing="ij")
    c_pts = np.column_stack((cx.ravel(), cy.ravel(), cz.ravel())).astype(np.float32)
    c_vals = np.asarray(coarse_eval_fn(c_pts), dtype=np.float32).reshape(len(cxs), len(cys), len(czs))

    # Sign-change detection + distance band on the coarse grid
    sign = c_vals <= 0.0
    sign_change = np.zeros_like(sign, dtype=bool)
    if sign.shape[0] > 1:
        sc = sign[:-1, :, :] != sign[1:, :, :]
        sign_change[:-1, :, :] |= sc
        sign_change[1:, :, :] |= sc
    if sign.shape[1] > 1:
        sc = sign[:, :-1, :] != sign[:, 1:, :]
        sign_change[:, :-1, :] |= sc
        sign_change[:, 1:, :] |= sc
    if sign.shape[2] > 1:
        sc = sign[:, :, :-1] != sign[:, :, 1:]
        sign_change[:, :, :-1] |= sc
        sign_change[:, :, 1:] |= sc

    active_coarse = (np.abs(c_vals) <= band_mm) | sign_change
    active_coarse = binary_dilation(active_coarse, iterations=1)

    # Map fine coordinates into coarse index space
    c_ix = np.interp(xs, cxs, np.arange(len(cxs), dtype=np.float32))
    c_iy = np.interp(ys, cys, np.arange(len(cys), dtype=np.float32))
    c_iz = np.interp(zs, czs, np.arange(len(czs), dtype=np.float32))

    ii = np.rint(c_ix).astype(np.int32)
    jj = np.rint(c_iy).astype(np.int32)
    kk = np.rint(c_iz).astype(np.int32)
    # Mark fine voxels whose surrounding coarse cell is active
    c_lo_x = np.clip(np.floor(c_ix).astype(np.int32), 0, len(cxs) - 1)
    c_hi_x = np.clip(np.ceil(c_ix).astype(np.int32), 0, len(cxs) - 1)
    c_lo_y = np.clip(np.floor(c_iy).astype(np.int32), 0, len(cys) - 1)
    c_hi_y = np.clip(np.ceil(c_iy).astype(np.int32), 0, len(cys) - 1)
    c_lo_z = np.clip(np.floor(c_iz).astype(np.int32), 0, len(czs) - 1)
    c_hi_z = np.clip(np.ceil(c_iz).astype(np.int32), 0, len(czs) - 1)

    active_fine = (
        active_coarse[np.ix_(c_lo_x, c_lo_y, c_lo_z)]
        | active_coarse[np.ix_(c_hi_x, c_hi_y, c_hi_z)]
        | active_coarse[np.ix_(ii, jj, kk)]
    )

    far = float(far_value if far_value is not None else max(band_mm, 5.0 * h_fine))
    # Initialize outside band with sign-preserving coarse interpolation clamped to +-far
    fx, fy, fz = np.meshgrid(c_ix, c_iy, c_iz, indexing="ij")
    coarse_up = map_coordinates(c_vals, [fx.ravel(), fy.ravel(), fz.ravel()], order=1, mode="nearest").reshape(nx, ny, nz)
    sdf_out = np.where(coarse_up <= 0.0, np.float32(-far), np.float32(far)).astype(np.float32)

    active_idx = np.argwhere(active_fine)
    eval_vox = int(len(active_idx))
    if eval_vox > 0:
        pts_act = np.column_stack(
            (xs[active_idx[:, 0]], ys[active_idx[:, 1]], zs[active_idx[:, 2]])
        ).astype(np.float32)
        vals_act = np.asarray(fine_eval_fn(pts_act), dtype=np.float32)
        sdf_out[active_idx[:, 0], active_idx[:, 1], active_idx[:, 2]] = vals_act

    stats = {
        "total_voxels": total_vox,
        "coarse_voxels": int(c_vals.size),
        "evaluated_voxels": eval_vox,
        "active_fraction": round(float(eval_vox) / max(1, total_vox), 4),
        "stride": st,
        "band_mm": round(band_mm, 3),
        "backend": "numba_cpu" if _HAS_NUMBA else "numpy_cpu",
    }
    return sdf_out, stats

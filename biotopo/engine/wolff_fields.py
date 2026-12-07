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


def upsample_principal_dir_field(
    principal_dirs_3d: np.ndarray,
    target_shape: Tuple[int, int, int],
) -> np.ndarray:
    """Upsample a principal direction field via structure-tensor (v outer v) interpolation to avoid +-v cancellation."""
    dirs = np.asarray(principal_dirs_3d, dtype=np.float64)
    tx, ty, tz = int(target_shape[0]), int(target_shape[1]), int(target_shape[2])
    if dirs.ndim != 4 or dirs.shape[-1] != 3:
        raise ValueError(f"Expected principal_dirs_3d shape (nx, ny, nz, 3), got {dirs.shape}")

    sx, sy, sz, _ = dirs.shape
    if (sx, sy, sz) == (tx, ty, tz):
        norms = np.linalg.norm(dirs, axis=-1, keepdims=True)
        out = np.where(norms > 1e-12, dirs / np.maximum(norms, 1e-12), 0.0)
        return out.astype(np.float32)

    vx = dirs[..., 0]
    vy = dirs[..., 1]
    vz = dirs[..., 2]
    zf = (tx / max(sx, 1), ty / max(sy, 1), tz / max(sz, 1))

    sxx = zoom(vx * vx, zf, order=1)
    syy = zoom(vy * vy, zf, order=1)
    szz = zoom(vz * vz, zf, order=1)
    sxy = zoom(vx * vy, zf, order=1)
    syz = zoom(vy * vz, zf, order=1)
    sxz = zoom(vx * vz, zf, order=1)

    # Guarantee exact target shape even if zoom rounds differently
    if sxx.shape != (tx, ty, tz):
        sxx = sxx[:tx, :ty, :tz]
        syy = syy[:tx, :ty, :tz]
        szz = szz[:tx, :ty, :tz]
        sxy = sxy[:tx, :ty, :tz]
        syz = syz[:tx, :ty, :tz]
        sxz = sxz[:tx, :ty, :tz]

    n_vox = tx * ty * tz
    T = np.zeros((n_vox, 3, 3), dtype=np.float64)
    T[:, 0, 0] = sxx.ravel()
    T[:, 1, 1] = syy.ravel()
    T[:, 2, 2] = szz.ravel()
    T[:, 0, 1] = T[:, 1, 0] = sxy.ravel()
    T[:, 1, 2] = T[:, 2, 1] = syz.ravel()
    T[:, 0, 2] = T[:, 2, 0] = sxz.ravel()

    evals, evecs = np.linalg.eigh(T)
    dom_vecs = evecs[:, :, 2]  # largest eigenvalue eigenvector
    valid = evals[:, 2] > 1e-10
    norms = np.linalg.norm(dom_vecs, axis=1, keepdims=True)
    dom_vecs = np.where(valid[:, None] & (norms > 1e-12), dom_vecs / np.maximum(norms, 1e-12), 0.0)
    return dom_vecs.reshape((tx, ty, tz, 3)).astype(np.float32)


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

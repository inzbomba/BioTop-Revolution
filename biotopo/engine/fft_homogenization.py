"""Lightweight 3D FFT RVE Homogenization (Moulinec-Suquet Lippmann-Schwinger scheme).

Clean-room NumPy implementation computing the full 6x6 effective linear-elasticity
stiffness tensor C_eff on periodic 3D voxel RVEs for biomimetic and metamaterial patterns.
"""

from __future__ import annotations

import functools
from typing import Any, Dict, Tuple

import numpy as np


def _isotropic_voigt_stiffness(E: float, nu: float) -> np.ndarray:
    """Return 6x6 Voigt stiffness matrix for isotropic linear elasticity [xx, yy, zz, yz, xz, xy]."""
    mu = E / (2.0 * (1.0 + nu))
    lam = (E * nu) / ((1.0 + nu) * (1.0 - 2.0 * nu))
    c11 = lam + 2.0 * mu
    c12 = lam
    return np.array(
        [
            [c11, c12, c12, 0.0, 0.0, 0.0],
            [c12, c11, c12, 0.0, 0.0, 0.0],
            [c12, c12, c11, 0.0, 0.0, 0.0],
            [0.0, 0.0, 0.0, mu, 0.0, 0.0],
            [0.0, 0.0, 0.0, 0.0, mu, 0.0],
            [0.0, 0.0, 0.0, 0.0, 0.0, mu],
        ],
        dtype=np.float64,
    )


def _extract_effective_engineering_constants(
    C_eff: np.ndarray,
    solid_fraction: float,
    nu_solid: float,
    rve_grid: int,
    iterations_mean: float,
) -> Dict[str, Any]:
    """Invert 6x6 Voigt stiffness tensor to extract directional moduli, Poisson's ratio, and anisotropy."""
    C_sym = 0.5 * (C_eff + C_eff.T)
    S_eff = np.linalg.inv(C_sym + 1e-12 * np.eye(6, dtype=np.float64))

    Ex = 1.0 / max(float(S_eff[0, 0]), 1e-12)
    Ey = 1.0 / max(float(S_eff[1, 1]), 1e-12)
    Ez = 1.0 / max(float(S_eff[2, 2]), 1e-12)
    Gyz = 1.0 / max(float(S_eff[3, 3]), 1e-12)
    Gxz = 1.0 / max(float(S_eff[4, 4]), 1e-12)
    Gxy = 1.0 / max(float(S_eff[5, 5]), 1e-12)

    nu_xy = -float(S_eff[1, 0]) * Ex
    nu_xz = -float(S_eff[2, 0]) * Ex
    nu_yz = -float(S_eff[2, 1]) * Ey
    nu_eff = float(np.mean([nu_xy, nu_xz, nu_yz]))

    E_mean = float(np.mean([Ex, Ey, Ez]))
    G_mean = float(np.mean([Gyz, Gxz, Gxy]))
    G_iso_ref = max(E_mean / (2.0 * (1.0 + max(float(nu_solid), 0.0))), 1e-9)

    aniso_axes = tuple(round(float(np.clip(e / max(E_mean, 1e-9), 0.45, 1.85)), 3) for e in (Ex, Ey, Ez))
    shear_scale = round(float(np.clip(G_mean / G_iso_ref, 0.35, 1.35)), 3)

    return {
        "C_eff": np.round(C_sym, 6).tolist(),
        "E_eff_ratio": round(float(E_mean), 4),
        "Ex_ratio": round(float(Ex), 4),
        "Ey_ratio": round(float(Ey), 4),
        "Ez_ratio": round(float(Ez), 4),
        "G_mean_ratio": round(float(G_mean), 4),
        "nu_eff": round(float(nu_eff), 4),
        "aniso_axes": aniso_axes,
        "shear_scale": shear_scale,
        "solid_fraction": round(float(solid_fraction), 4),
        "rve_grid": int(rve_grid),
        "iterations_mean": round(float(iterations_mean), 1),
        "method": "fft_rve_3d",
    }


def homogenize_rve_fft(
    phase_mask: np.ndarray,
    E_solid: float = 1.0,
    nu_solid: float = 0.33,
    E_void_ratio: float = 1e-3,
    tol: float = 2e-3,
    max_iter: int = 35,
) -> Dict[str, Any]:
    """Compute effective 6x6 stiffness tensor C_eff via Moulinec-Suquet FFT Lippmann-Schwinger solver."""
    mask = np.asarray(phase_mask, dtype=np.float64)
    if mask.ndim != 3 or mask.shape[0] != mask.shape[1] or mask.shape[1] != mask.shape[2]:
        raise ValueError("phase_mask must be a cubic 3D array (N, N, N)")

    N = int(mask.shape[0])
    nu = float(np.clip(nu_solid, 0.05, 0.46))
    E_s = float(max(E_solid, 1e-9))
    E_v = E_s * float(np.clip(E_void_ratio, 1e-5, 0.1))
    solid_fraction = float(np.mean(mask))

    if solid_fraction >= 0.999:
        C_iso = _isotropic_voigt_stiffness(E_s, nu)
        return _extract_effective_engineering_constants(C_iso, 1.0, nu, N, 0.0)
    if solid_fraction <= 0.005:
        C_void = _isotropic_voigt_stiffness(E_v, nu)
        return _extract_effective_engineering_constants(C_void, solid_fraction, nu, N, 0.0)

    E_field = E_v + (E_s - E_v) * mask
    mu = E_field / (2.0 * (1.0 + nu))
    lam = (E_field * nu) / ((1.0 + nu) * (1.0 - 2.0 * nu))

    mu_s = E_s / (2.0 * (1.0 + nu))
    lam_s = (E_s * nu) / ((1.0 + nu) * (1.0 - 2.0 * nu))
    mu_v = E_v / (2.0 * (1.0 + nu))
    lam_v = (E_v * nu) / ((1.0 + nu) * (1.0 - 2.0 * nu))

    mu0 = 0.5 * (mu_s + mu_v)
    lam0 = 0.5 * (lam_s + lam_v)
    alpha = (lam0 + mu0) / (mu0 * (lam0 + 2.0 * mu0))
    inv_2mu0 = 0.5 / mu0

    kx = np.fft.fftfreq(N)
    ky = np.fft.fftfreq(N)
    kz = np.fft.rfftfreq(N)
    KX, KY, KZ = np.meshgrid(kx, ky, kz, indexing="ij")
    K2 = KX * KX + KY * KY + KZ * KZ
    nz_mask = K2 > 0.0
    k_norm = np.sqrt(np.where(nz_mask, K2, 1.0))
    qx = np.where(nz_mask, KX / k_norm, 0.0)
    qy = np.where(nz_mask, KY / k_norm, 0.0)
    qz = np.where(nz_mask, KZ / k_norm, 0.0)

    # 6 unit engineering strain load cases [xx, yy, zz, gamma_yz, gamma_xz, gamma_xy]
    # Represented internally as symmetric tensor components (e_xx, e_yy, e_zz, e_yz, e_xz, e_xy)
    macro_tensor_cases = (
        (1.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        (0.0, 1.0, 0.0, 0.0, 0.0, 0.0),
        (0.0, 0.0, 1.0, 0.0, 0.0, 0.0),
        (0.0, 0.0, 0.0, 0.5, 0.0, 0.0),
        (0.0, 0.0, 0.0, 0.0, 0.5, 0.0),
        (0.0, 0.0, 0.0, 0.0, 0.0, 0.5),
    )

    C_eff = np.zeros((6, 6), dtype=np.float64)
    iter_counts = []

    for col_idx, e_mac in enumerate(macro_tensor_cases):
        eps = np.empty((6, N, N, N), dtype=np.float64)
        for c in range(6):
            eps[c].fill(e_mac[c])

        s_prev = np.zeros(6, dtype=np.float64)
        iters_used = 0
        s_voigt = np.zeros(6, dtype=np.float64)

        for it in range(1, int(max_iter) + 1):
            iters_used = it
            tr = eps[0] + eps[1] + eps[2]
            lam_tr = lam * tr
            s0 = lam_tr + 2.0 * mu * eps[0]
            s1 = lam_tr + 2.0 * mu * eps[1]
            s2 = lam_tr + 2.0 * mu * eps[2]
            s3 = 2.0 * mu * eps[3]
            s4 = 2.0 * mu * eps[4]
            s5 = 2.0 * mu * eps[5]

            s_voigt = np.array(
                [
                    float(np.mean(s0)),
                    float(np.mean(s1)),
                    float(np.mean(s2)),
                    float(np.mean(s3)),
                    float(np.mean(s4)),
                    float(np.mean(s5)),
                ],
                dtype=np.float64,
            )
            if it > 2:
                rel_diff = float(np.linalg.norm(s_voigt - s_prev) / max(np.linalg.norm(s_voigt), 1e-12))
                if rel_diff < tol:
                    break
            s_prev = s_voigt

            lam0_tr = lam0 * tr
            tau = np.stack(
                [
                    s0 - (lam0_tr + 2.0 * mu0 * eps[0]),
                    s1 - (lam0_tr + 2.0 * mu0 * eps[1]),
                    s2 - (lam0_tr + 2.0 * mu0 * eps[2]),
                    s3 - 2.0 * mu0 * eps[3],
                    s4 - 2.0 * mu0 * eps[4],
                    s5 - 2.0 * mu0 * eps[5],
                ],
                axis=0,
            )

            T_hat = np.fft.rfftn(tau, axes=(-3, -2, -1))
            # Index mapping: 0=xx, 1=yy, 2=zz, 3=yz, 4=xz, 5=xy
            tx = T_hat[0] * qx + T_hat[5] * qy + T_hat[4] * qz
            ty = T_hat[5] * qx + T_hat[1] * qy + T_hat[3] * qz
            tz = T_hat[4] * qx + T_hat[3] * qy + T_hat[2] * qz
            q_dot_t = qx * tx + qy * ty + qz * tz

            ef_hat = np.stack(
                [
                    -inv_2mu0 * (2.0 * tx * qx) + alpha * q_dot_t * qx * qx,
                    -inv_2mu0 * (2.0 * ty * qy) + alpha * q_dot_t * qy * qy,
                    -inv_2mu0 * (2.0 * tz * qz) + alpha * q_dot_t * qz * qz,
                    -inv_2mu0 * (ty * qz + tz * qy) + alpha * q_dot_t * qy * qz,
                    -inv_2mu0 * (tx * qz + tz * qx) + alpha * q_dot_t * qx * qz,
                    -inv_2mu0 * (tx * qy + ty * qx) + alpha * q_dot_t * qx * qy,
                ],
                axis=0,
            )
            ef_hat[:, 0, 0, 0] = 0.0

            eps_fluct = np.fft.irfftn(ef_hat, s=(N, N, N), axes=(-3, -2, -1))
            for c in range(6):
                eps[c] = e_mac[c] + eps_fluct[c]

        C_eff[:, col_idx] = s_voigt
        iter_counts.append(iters_used)

    return _extract_effective_engineering_constants(
        C_eff,
        solid_fraction=solid_fraction,
        nu_solid=nu,
        rve_grid=N,
        iterations_mean=float(np.mean(iter_counts)) if iter_counts else 0.0,
    )


@functools.lru_cache(maxsize=64)
def _homogenize_bio_pattern_cached(
    pattern: str,
    patterns_mix: Tuple[str, ...],
    porosity_q: float,
    load_dir_q: Tuple[float, float, float],
    nu_q: float,
    grid_n: int,
) -> Dict[str, Any]:
    from biotopo.engine.bionic_sdf import (
        _open_auxetic_sdf,
        _open_spinodoid_sdf,
        _select_single_openwork_lattice_sdf,
    )

    if pattern == "solid" and not patterns_mix:
        C_iso = _isotropic_voigt_stiffness(1.0, nu_q)
        return _extract_effective_engineering_constants(C_iso, 1.0, nu_q, grid_n, 0.0)

    L = 24.0
    voxel_mm = L / float(grid_n)
    axis = np.linspace(0.0, L, grid_n, endpoint=False, dtype=np.float32)
    X, Y, Z = np.meshgrid(axis, axis, axis, indexing="ij")
    scale_mm = 12.0
    half_wall_mm = 2.0

    def _eval_rve_sdf(pat_name: str) -> np.ndarray:
        if pat_name == "auxetic":
            return _open_auxetic_sdf(
                X,
                Y,
                Z,
                scale_mm=L,
                voxel_mm=voxel_mm,
                max_dim_mm=L,
                half_wall_mm=1.45,
                porosity=porosity_q,
                periodic_scale_override=L,
            )
        if pat_name == "spinodoid":
            return _open_spinodoid_sdf(
                X,
                Y,
                Z,
                scale_mm=scale_mm,
                voxel_mm=voxel_mm,
                max_dim_mm=L,
                half_wall_mm=half_wall_mm,
                porosity=porosity_q,
                load_dir=load_dir_q,
                periodic_domain_mm=L,
            )
        return _select_single_openwork_lattice_sdf(
            pat_name,
            X,
            Y,
            Z,
            scale_mm=scale_mm,
            voxel_mm=voxel_mm,
            max_dim=L,
            strut_r_mm=half_wall_mm,
            porosity=porosity_q,
            centers=[(0.5 * L, 0.5 * L, 0.5 * L)],
            load_dir=load_dir_q,
        )

    active = [p for p in patterns_mix if p != "solid"] if patterns_mix else [pattern]
    if pattern == "auto_supreme":
        active = ["trabecular_bone", "gyroid", "schwarz_d"]
    elif pattern == "hybrid_mix" and not patterns_mix:
        active = ["trabecular_bone", "plant_venation", "gyroid"]

    if len(active) >= 2:
        sdfs = [_eval_rve_sdf(p) for p in active[:4]]
        sdf = np.mean(sdfs, axis=0).astype(np.float32)
    else:
        sdf = _eval_rve_sdf(active[0])

    phase_mask = sdf < 0.0
    return homogenize_rve_fft(phase_mask, E_solid=1.0, nu_solid=nu_q)


def homogenize_bio_pattern(
    pattern: str,
    patterns_mix: Tuple[str, ...] = (),
    porosity: float = 0.5,
    load_dir: Tuple[float, float, float] = (0.0, 0.0, 1.0),
    nu_solid: float = 0.33,
    grid_n: int = 24,
) -> Dict[str, Any]:
    """Cached 3D FFT RVE homogenization for a BioTopo biomimetic pattern or mix."""
    lx, ly, lz = load_dir
    n_l = float(np.sqrt(lx * lx + ly * ly + lz * lz))
    if n_l > 1e-6:
        ld_q = (round(lx / n_l, 1), round(ly / n_l, 1), round(lz / n_l, 1))
    else:
        ld_q = (0.0, 0.0, 1.0)
    mix_q = tuple(sorted(str(p) for p in patterns_mix if p))
    porosity_q = round(float(np.clip(porosity, 0.05, 0.85)), 2)
    nu_q = round(float(np.clip(nu_solid, 0.1, 0.45)), 2)
    return _homogenize_bio_pattern_cached(
        str(pattern),
        mix_q,
        porosity_q,
        ld_q,
        nu_q,
        int(grid_n),
    )

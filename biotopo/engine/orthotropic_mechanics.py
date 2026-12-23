"""Orthotropic FDM mechanics, linear buckling and Goodman fatigue (opt-in in `final_check`).

All functions are vectorised (NumPy / SciPy), no Python loops over elements.

Voigt convention of the repository (`biotopo.engine.fem`: B rows, `von_mises`):
    sigma = [s_xx, s_yy, s_zz, t_xy, t_yz, t_xz],   eps = [e_xx, e_yy, e_zz, g_xy, g_yz, g_xz]  (engineering shear).

1. `build_orthotropic_D_matrix`  transversely isotropic stiffness of printed layers: in-plane E, nu (isotropic in the
   layer plane), across the layers (= along the print / build axis n) E_z = ez_ratio * E, nu_xz = nu_z, G_xz = G_yz =
   G_z. The local matrix is rotated to the global frame with the Bond strain matrix: D_g = T_eps^T D_l T_eps.
   ez_ratio = 1, nu_z = nu, G_z = G gives the isotropic matrix for any axis (to round-off).
2. `compute_tsai_wu_index`  3D Tsai-Wu in the material frame. Reported index is the *load-linear* one,
   FI = 1 / R, where R is the proportional load multiplier reaching the Tsai-Wu surface (a R^2 + b R = 1),
   so FI(k sigma) = k FI(sigma) for k >= 0 and FI = 1 on the failure surface. Separate interlayer (delamination)
   index FI_delam = sqrt(<s_zz>_+^2 / Zt^2 + t_xz^2 / Sxz^2 + t_yz^2 / Syz^2) (opening + interlayer shear;
   compression across layers does not open the interface).
3. `assemble_geometric_stiffness` + `solve_linear_buckling`  geometric (initial stress) stiffness of Hex8 voxels
   K_G,e = (sum_p sigma_e,p H_p) (x) I3 (element-constant stress, 2x2x2 Gauss), eigenproblem
   (K + lambda K_G) phi = 0 solved as -K_G phi = mu K phi, mu = 1/lambda, largest algebraic mu (dense `eigh` for
   small systems, `eigsh` mode 2 which='LA' with a sparse LU of K, or LOBPCG + AMG for large models), every pair
   verified by its residual. The accept / reject decision can be certified independently of the eigen-solver by
   the Sturm count of K + s K_G (`sturm_count`). NOT `mode='buckling'` with sigma=0 (no spectral separation).
4. `compute_goodman_safety_factor`  Basquin S_e(N) = S_u N^b (b = -0.12 default for FDM polymers) and the Goodman
   line n = 1 / (sigma_a / S_e + max(sigma_m, 0) / S_u) (a compressive mean stress is not credited).

Conventions that differ from the usual textbook form: the repository Voigt order (xy, yz, xz instead of yz, xz, xy) and the in-plane material frame (see
`material_frame`).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional, Tuple

import numpy as np
import scipy.sparse as sp

# Voigt pairs of the repository order [xx, yy, zz, xy, yz, xz]
VOIGT_I = np.array([0, 1, 2, 0, 1, 0])
VOIGT_J = np.array([0, 1, 2, 1, 2, 2])

DEFAULT_EZ_RATIO = 0.75          # E_z / E_xy of FDM parts (literature ~0.55-0.9; material field `ez_ratio` wins)
DEFAULT_TSAI_WU_F_STAR = -0.5    # normalised interaction F_ij = f* sqrt(F_ii F_jj) (Tsai-Hahn)
DEFAULT_BASQUIN_B = -0.12        # S-N exponent of FDM PLA / PETG / ABS (~ -0.08 .. -0.15), working value only
MAX_BUCKLING_MODES = 20
BUCKLING_DIRECT_MAX_DOF = 45_000  # same switch as the static solver in final_check (sparse LU below, AMG above)
BUCKLING_DENSE_MAX_DOF = 600     # complete dense spectrum (scipy.linalg.eigh) for small systems

_AXIS_NAMES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
STRENGTH_KEYS = ("Xt", "Xc", "Yt", "Yc", "Zt", "Zc", "Sxy", "Sxz", "Syz")


# ------------------------------------------------------------------------------------------------ frames
def resolve_print_axis(axis: Any) -> np.ndarray:
    """Unit print (build) axis from 'x' | 'y' | 'z' (optionally signed, '-z') or a 3-vector."""
    if isinstance(axis, str):
        a = axis.strip().lower()
        sign = -1.0 if a.startswith("-") else 1.0
        a = a.lstrip("+-")
        if a not in _AXIS_NAMES:
            raise ValueError(f"orthotropic_print_axis: nieznana oś '{axis}' (x, y, z albo wektor [x, y, z])")
        return sign * np.asarray(_AXIS_NAMES[a], dtype=np.float64)
    try:
        v = np.asarray(axis, dtype=np.float64).reshape(-1)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"orthotropic_print_axis: niepoprawna oś {axis!r}") from exc
    if v.size != 3 or not np.all(np.isfinite(v)):
        raise ValueError(f"orthotropic_print_axis: wektor osi musi mieć 3 skończone składowe (podano {axis!r})")
    n = float(np.linalg.norm(v))
    if n < 1e-12:
        raise ValueError("orthotropic_print_axis: wektor osi nie może być zerowy")
    return v / n


def material_frame(axis: Any) -> np.ndarray:
    """Rotation Q (rows = local x, y, z axes written in global coordinates); local z = print axis.

    Local x = the first global axis (x, then y) that is not nearly parallel to the print axis, projected onto the
    layer plane; local y = z_l x x_l (right-handed). For axis 'z' the frame is the global one (Q = I). The in-plane
    choice only matters when Xt != Yt (transverse isotropy of the stiffness makes D independent of it).
    """
    n = resolve_print_axis(axis)
    ref = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    ex = ref - float(ref @ n) * n
    ex /= np.linalg.norm(ex)
    ey = np.cross(n, ex)
    return np.stack([ex, ey, n])


def stress_strain_transformations(Q: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Bond matrices (T_sigma, T_eps), both global -> local, in the repository Voigt order.

    sigma_l = T_sigma sigma_g, eps_l = T_eps eps_g (engineering shear); T_sigma^T T_eps = I.
    """
    Q = np.asarray(Q, dtype=np.float64)
    i, j = VOIGT_I, VOIGT_J
    P = Q[i, :, None] * Q[j, None, :]                     # P[p, k, l] = Q[i_p, k] Q[j_p, l]
    Ts = P[:, i, j] + P[:, j, i] * (i != j)[None, :]
    c = np.array([1.0, 1.0, 1.0, 2.0, 2.0, 2.0])
    Te = Ts * c[:, None] / c[None, :]
    return Ts, Te


# ------------------------------------------------------------------------------------------------ stiffness
def local_orthotropic_D(E: float = 1.0, nu: float = 0.35, ez_ratio: float = DEFAULT_EZ_RATIO,
                        nu_z: Optional[float] = None, gz_ratio: Optional[float] = None) -> np.ndarray:
    """Transversely isotropic stiffness in the material frame (local z = print axis), repository Voigt order.

    nu_z = nu_xz = -eps_z / eps_x under load along x (reciprocity: nu_zx = ez_ratio * nu_z); default nu_z = nu.
    gz_ratio = G_xz / G_xy; default G_z = E_z / (2 (1 + nu_z)) (an engineering estimate, G_z is an independent
    material constant). Raises ValueError when the compliance is not positive definite.
    """
    E, nu, r = float(E), float(nu), float(ez_ratio)
    nz = nu if nu_z is None else float(nu_z)
    if not (np.isfinite(E) and E > 0.0):
        raise ValueError(f"E musi być > 0 (podano {E})")
    if not (np.isfinite(r) and r > 0.0):
        raise ValueError(f"ez_ratio musi być > 0 (podano {r})")
    if not (np.isfinite(nu) and -1.0 < nu < 1.0) or not np.isfinite(nz):
        raise ValueError(f"nu musi spełniać -1 < nu < 1 (podano nu={nu}, nu_z={nz})")
    Ez = r * E
    Gxy = E / (2.0 * (1.0 + nu))
    Gz = (r * E / (2.0 * (1.0 + nz))) if gz_ratio is None else float(gz_ratio) * Gxy
    if not (np.isfinite(Gz) and Gz > 0.0):
        raise ValueError(f"G_z musi być > 0 (gz_ratio={gz_ratio}, nu_z={nz})")
    if 1.0 - nu - 2.0 * r * nz * nz <= 0.0:
        raise ValueError(f"Macierz sprężystości nie jest dodatnio określona: 1 - nu - 2 ez_ratio nu_z^2 = "
                         f"{1.0 - nu - 2.0 * r * nz * nz:.3g} <= 0 (nu={nu}, nu_z={nz}, ez_ratio={r})")
    S = np.zeros((6, 6))
    S[0, 0] = S[1, 1] = 1.0 / E
    S[2, 2] = 1.0 / Ez
    S[0, 1] = S[1, 0] = -nu / E
    S[0, 2] = S[2, 0] = S[1, 2] = S[2, 1] = -nz / E
    S[3, 3] = 1.0 / Gxy                                  # xy (in the layer plane)
    S[4, 4] = S[5, 5] = 1.0 / Gz                         # yz, xz (across the layers)
    D = np.linalg.inv(S)
    return 0.5 * (D + D.T)


def build_orthotropic_D_matrix(E: float = 1.0, nu: float = 0.35, ez_ratio: float = DEFAULT_EZ_RATIO,
                               print_axis: Any = "z", nu_z: Optional[float] = None,
                               gz_ratio: Optional[float] = None) -> np.ndarray:
    """Global 6x6 stiffness of FDM layers whose normal is `print_axis` (D_g = T_eps^T D_l T_eps), symmetric SPD."""
    Dl = local_orthotropic_D(E, nu, ez_ratio, nu_z, gz_ratio)
    _, Te = stress_strain_transformations(material_frame(print_axis))
    Dg = Te.T @ Dl @ Te
    return 0.5 * (Dg + Dg.T)


def hex8_unit_stiffness_from_D(D: np.ndarray) -> np.ndarray:
    """24x24 stiffness of the unit Hex8 cube for an arbitrary 6x6 D (full 2x2x2 Gauss integration, det J = 1/8).

    Same layout as `fem.hex8_unit_matrices` (KE of a cube with edge h is h * KE). Note: no selective reduced
    integration (the isotropic path uses SRI only for nu > 0.42).
    """
    from biotopo.engine.fem import hex8_gauss_B

    B = hex8_gauss_B()                                   # (8, 6, 24)
    KE = np.einsum("gpi,pq,gqj->ij", B, np.asarray(D, dtype=np.float64), B) * 0.125
    return 0.5 * (KE + KE.T)


# ------------------------------------------------------------------------------------------------ Tsai-Wu
def default_fdm_strengths(yield_mpa: float, compressive_strength_ratio: float = 1.0,
                          z_strength_factor: float = 1.0) -> Dict[str, float]:
    """Strengths [MPa] from the existing Material fields (used until the material has explicit Xt..Syz).

    In-plane Xt = Yt = yield, Xc = Yc = ratio * yield; across layers Zt = z_factor * yield, Zc = Xc (compression
    across layers is not weakened by poor bonding); shear Sxy = yield / sqrt(3), Sxz = Syz = Zt / sqrt(3).
    All three inputs must be > 0 (no silent clamping; `Material` itself keeps compressive_strength_ratio >= 1).
    """
    y, cr, zf = float(yield_mpa), float(compressive_strength_ratio), float(z_strength_factor)
    for name, v in (("yield_mpa", y), ("compressive_strength_ratio", cr), ("z_strength_factor", zf)):
        if not np.isfinite(v) or v <= 0.0:
            raise ValueError(f"Tsai-Wu: {name} musi być > 0 (podano {v})")
    s3 = np.sqrt(3.0)
    return {"Xt": y, "Xc": cr * y, "Yt": y, "Yc": cr * y, "Zt": zf * y, "Zc": cr * y,
            "Sxy": y / s3, "Sxz": zf * y / s3, "Syz": zf * y / s3}


def _check_strengths(strengths: Dict[str, Any]) -> Dict[str, float]:
    missing = [k for k in STRENGTH_KEYS if k not in strengths]
    if missing:
        raise ValueError(f"Tsai-Wu: brak wytrzymałości {missing} (wymagane {list(STRENGTH_KEYS)})")
    out = {}
    for k in STRENGTH_KEYS:
        v = float(strengths[k])
        if not np.isfinite(v) or v <= 0.0:
            raise ValueError(f"Tsai-Wu: wytrzymałość {k} musi być > 0 (wartość bezwzględna, podano {v})")
        out[k] = v
    return out


def tsai_wu_coefficients(strengths: Dict[str, Any], f_star: float = DEFAULT_TSAI_WU_F_STAR
                         ) -> Tuple[np.ndarray, np.ndarray]:
    """Linear f (6,) and quadratic F (6, 6) Tsai-Wu coefficients, repository Voigt order (material frame)."""
    s = _check_strengths(strengths)
    if isinstance(f_star, bool):
        raise ValueError(f"Tsai-Wu: f_star musi być liczbą skończoną w [-0.5, 0] (podano {f_star!r})")
    try:
        fs = float(f_star)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Tsai-Wu: niepoprawna wartość f_star {f_star!r}") from exc
    if not np.isfinite(fs) or not (-0.5 <= fs <= 0.0):
        raise ValueError(f"Tsai-Wu: f_star musi być liczbą skończoną w [-0.5, 0] (podano {f_star!r})")
    T = np.array([s["Xt"], s["Yt"], s["Zt"]])
    C = np.array([s["Xc"], s["Yc"], s["Zc"]])
    f = np.r_[1.0 / T - 1.0 / C, np.zeros(3)]
    d = np.r_[1.0 / (T * C), 1.0 / s["Sxy"] ** 2, 1.0 / s["Syz"] ** 2, 1.0 / s["Sxz"] ** 2]
    F = np.diag(d)
    ii, jj = np.triu_indices(3, 1)
    F[ii, jj] = F[jj, ii] = fs * np.sqrt(d[ii] * d[jj])
    return f, F


def compute_tsai_wu_index(stress: np.ndarray, print_axis: Any = "z", strengths: Optional[Dict[str, Any]] = None,
                          *, f_star: float = DEFAULT_TSAI_WU_F_STAR, mask: Optional[np.ndarray] = None,
                          delamination_threshold: float = 1.0, percentile: float = 98.0,
                          chunk: int = 200_000) -> Dict[str, Any]:
    """Tsai-Wu failure index field of global stresses `stress` (n, 6) [MPa] for layers normal to `print_axis`.

    Returns arrays `fi` (load-linear index 1/R), `fi_quadratic` (classic a + b), `fi_delam` (interlayer index),
    `delam_share` (eta = FI_delam^2 / (FI_delam^2 + q_inplane), 0..1) and statistics over `mask` (default all):
    `tsai_wu_p98`, `tsai_wu_max`, `delamination_fi_p98`, `delamination_risk_pct` (% of voxels with
    FI_delam >= `delamination_threshold`) and `delamination_governs_pct` (% of the voxels with FI >= p98 in which the
    interlayer mechanism dominates, eta > 0.5). `strengths` = dict Xt..Syz [MPa] (positive values).
    """
    if strengths is None:
        raise ValueError("Tsai-Wu: podaj wytrzymałości Xt, Xc, Yt, Yc, Zt, Zc, Sxy, Sxz, Syz")
    st = _check_strengths(strengths)
    f, F = tsai_wu_coefficients(st, f_star)
    Ts, _ = stress_strain_transformations(material_frame(print_axis))
    s_g = np.asarray(stress, dtype=np.float64).reshape(-1, 6)
    n = len(s_g)
    fi = np.empty(n)
    fq = np.empty(n)
    fd = np.empty(n)
    eta = np.empty(n)
    Xpm = (st["Xt"], st["Xc"])
    Ypm = (st["Yt"], st["Yc"])
    for a0 in range(0, n, max(int(chunk), 1)):   # chunks bound the memory of the (m, 6) temporaries
        s = s_g[a0:a0 + chunk] @ Ts.T            # material frame
        a = np.einsum("ni,ij,nj->n", s, F, s)
        b = s @ f
        a = np.maximum(a, 0.0)                   # F is PSD for |f*| <= 0.5: negatives are round-off
        disc = np.hypot(b, 2.0 * np.sqrt(a))
        den = disc - b
        lin = np.where(b >= 0.0, 0.5 * (disc + b),
                       np.divide(2.0 * a, den, out=np.zeros_like(a), where=(b < 0.0) & (den > 0.0)))
        fi[a0:a0 + chunk] = lin
        fq[a0:a0 + chunk] = a + b
        q_open = (np.maximum(s[:, 2], 0.0) / st["Zt"]) ** 2
        q_shear = (s[:, 4] / st["Syz"]) ** 2 + (s[:, 5] / st["Sxz"]) ** 2
        qd = q_open + q_shear
        fd[a0:a0 + chunk] = np.sqrt(qd)
        q_in = ((s[:, 0] / np.where(s[:, 0] >= 0.0, *Xpm)) ** 2 + (s[:, 1] / np.where(s[:, 1] >= 0.0, *Ypm)) ** 2
                + (s[:, 3] / st["Sxy"]) ** 2)
        eta[a0:a0 + chunk] = qd / (qd + q_in + 1e-300)
    m = np.ones(n, bool) if mask is None else np.asarray(mask, bool).reshape(-1)
    if not m.any():
        m = np.ones(n, bool)
    p = float(np.percentile(fi[m], percentile)) if n else 0.0
    top = m & (fi >= p)
    return {
        "fi": fi, "fi_quadratic": fq, "fi_delam": fd, "delam_share": eta,
        "tsai_wu_p98": p,
        "tsai_wu_max": float(fi[m].max()) if n else 0.0,
        "delamination_fi_p98": float(np.percentile(fd[m], percentile)) if n else 0.0,
        "delamination_risk_pct": float(100.0 * np.mean(fd[m] >= float(delamination_threshold))) if n else 0.0,
        "delamination_governs_pct": float(100.0 * np.mean(eta[top] > 0.5)) if top.any() else 0.0,
        "delamination_threshold": float(delamination_threshold),
        "percentile": float(percentile),
    }


# ------------------------------------------------------------------------------------------------ buckling
def hex8_geometric_unit_matrices() -> np.ndarray:
    """H (6, 8, 8): K_G of the unit Hex8 cube for unit stress components (repository Voigt order).

    H_p[a, b] = sum_q sym(g_a g_b^T)_(i_p j_p) w_q det J_q with the off-diagonal pairs symmetrised (shear enters once,
    no extra factor 2). For a cube of edge h the matrices scale with h (gradients 1/h, volume h^3).
    """
    from biotopo.engine.fem import CORNERS

    s = 2 * CORNERS - 1                                  # (8, 3) node signs
    g = 1.0 / np.sqrt(3.0)
    gp = np.array([[x, y, z] for x in (-g, g) for y in (-g, g) for z in (-g, g)])   # (8, 3)
    # dN_a/dxi_k at Gauss point q: s_ak/8 * prod_{m != k} (1 + s_am xi_qm); unit cube -> d/dx = 2 d/dxi
    one = 1.0 + gp[:, None, :] * s[None, :, :]            # (q, a, 3)
    G = np.empty((8, 8, 3))
    for k in range(3):
        others = [m for m in range(3) if m != k]
        G[:, :, k] = s[None, :, k] / 8.0 * one[:, :, others[0]] * one[:, :, others[1]] * 2.0
    wJ = np.full(8, 0.125)
    U = np.eye(3)
    C = U[VOIGT_I, :, None] * U[VOIGT_J, None, :]
    C[3:] = C[3:] + C[3:].transpose(0, 2, 1)
    return np.einsum("qai,pij,qbj,q->pab", G, C, G, wJ)


def assemble_geometric_stiffness(enodes: np.ndarray, stress: np.ndarray, h: float, n_nodes: int,
                                 frac: Optional[np.ndarray] = None, chunk: int = 50_000) -> sp.csr_matrix:
    """Global K_G (3 n_nodes x 3 n_nodes, DOF 3*node + d) of Hex8 voxels with element-constant global stress.

    `stress` (ne, 6) [MPa], `h` = element edge [mm] (-> K_G in N/mm), `frac` = element volume fraction (the
    stiffness of partial voxels is scaled the same way). Tension positive, compression negative.
    Built as kron(M_nodes, I3) of the scalar 8x8 blocks (3x fewer entries than the 24x24 assembly).
    """
    H = hex8_geometric_unit_matrices() * float(h)
    enodes = np.asarray(enodes, dtype=np.int64)
    s = np.asarray(stress, dtype=np.float64).reshape(-1, 6)
    if frac is not None:
        s = s * np.asarray(frac, dtype=np.float64).reshape(-1, 1)
    ne = len(enodes)
    rows = np.repeat(np.arange(8), 8)
    cols = np.tile(np.arange(8), 8)
    Mn = sp.csr_matrix((int(n_nodes), int(n_nodes)))
    for a0 in range(0, ne, max(int(chunk), 1)):
        en = enodes[a0:a0 + chunk]
        Me = np.einsum("ep,pab->eab", s[a0:a0 + chunk], H).reshape(len(en), 64)
        Mn = Mn + sp.coo_matrix((Me.ravel(), (en[:, rows].ravel(), en[:, cols].ravel())),
                                shape=(int(n_nodes), int(n_nodes))).tocsr()
    Mn = 0.5 * (Mn + Mn.T)
    return sp.kron(Mn, sp.identity(3, format="csr"), format="csr")


def has_compression(stress: np.ndarray, rel_tol: float = 1e-9) -> bool:
    """True when some element has a negative principal stress (below -rel_tol * max |sigma|).

    If every element stress tensor is positive semi-definite, u^T K_G u = sum_d grad(u_d)^T sigma grad(u_d) >= 0,
    i.e. K_G is PSD and the body cannot buckle under this load sign.
    """
    s = np.asarray(stress, dtype=np.float64).reshape(-1, 6)
    if s.size == 0:
        return False
    T = np.empty((len(s), 3, 3))
    T[:, VOIGT_I, VOIGT_J] = s
    T[:, VOIGT_J, VOIGT_I] = s
    smin = np.linalg.eigvalsh(T)[:, 0]
    scale = float(np.abs(s).max())
    return bool(scale > 0.0 and float(smin.min()) < -rel_tol * scale)


def rigid_body_modes(node_xyz: np.ndarray) -> np.ndarray:
    """(3 n_nodes, 6) rigid translations and rotations (AMG near-null space of the elasticity operator)."""
    xyz = np.asarray(node_xyz, dtype=np.float64)
    xyz = xyz - xyz.mean(0)
    B = np.zeros((3 * len(xyz), 6))
    for d in range(3):
        B[d::3, d] = 1.0
    x, y, z = xyz.T
    B[1::3, 3], B[2::3, 3] = -z, y
    B[0::3, 4], B[2::3, 4] = z, -x
    B[0::3, 5], B[1::3, 5] = -y, x
    return B


def sturm_count(K: sp.spmatrix, K_G: sp.spmatrix, shift: float) -> Dict[str, Any]:
    """Number of buckling multipliers in (0, shift) from the inertia of K + shift K_G (Sylvester / Sturm check).

    K + s K_G = K^1/2 (I - s K^-1/2 (-K_G) K^-1/2) K^1/2 has as many negative eigenvalues as there are mu > 1/s,
    i.e. lambda = 1/mu in (0, s). The matrix is factorised with SuperLU in symmetric mode without off-diagonal
    pivoting (P A P^T = L U, U = D L^T), so the signs of diag(U) are the inertia. `valid` = False when SuperLU had
    to pivot off the diagonal, hit an exact zero pivot or failed - then the count is not a certificate.
    """
    import scipy.sparse.linalg as spla

    s = float(shift)
    out: Dict[str, Any] = {"shift": s, "negative_count": None, "valid": False}
    try:
        A = (sp.csc_matrix(K) + s * sp.csc_matrix(K_G)).tocsc()
        lu = spla.splu(A, permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options={"SymmetricMode": True})
        d = lu.U.diagonal()
        out["negative_count"] = int(np.sum(d < 0.0))
        out["valid"] = bool(np.array_equal(lu.perm_r, lu.perm_c) and np.all(d != 0.0) and np.all(np.isfinite(d)))
    except (RuntimeError, ValueError) as exc:   # exactly singular: shift on an eigenvalue
        out["error"] = str(exc)
    return out


def solve_linear_buckling(K: sp.spmatrix, K_G: sp.spmatrix, k: int = 1, *, free: Optional[np.ndarray] = None,
                          method: str = "auto", tol: float = 1e-8, K_solve: Optional[Callable] = None,
                          near_null: Optional[np.ndarray] = None, return_modes: bool = False,
                          seed: int = 42, compressive: Optional[bool] = None, check_shift: Optional[float] = None,
                          res_tol: float = 1e-6, maxiter: int = 30) -> Dict[str, Any]:
    """First `k` positive critical load multipliers of (K + lambda K_G) phi = 0, with an explicit status.

    `K`, `K_G`: full (ndof) matrices with `free` DOF indices, or already reduced to the free DOFs (`free=None`).
    K must be SPD on the free DOFs. Solved as -K_G phi = mu K phi, mu = 1/lambda, largest algebraic mu:
      * n_free <= BUCKLING_DENSE_MAX_DOF: dense `scipy.linalg.eigh` (complete spectrum, exact answer);
      * 'eigsh' (default up to BUCKLING_DIRECT_MAX_DOF): ARPACK mode 2 (M = K, LU of K), which='LA', bounded by
        `maxiter` restarts (the largest-algebraic end converges fast when it is separated; it stalls only when the
        positive end sits inside the dense cluster at mu ~ 0, i.e. (almost) pure tension - see `check_shift`);
      * 'lobpcg' (above): LOBPCG on (-K_G, K) with an AMG preconditioner of K (`near_null` = rigid modes).
    A pair counts only with mu > 0 and normwise backward error rho = |K_G phi + mu K phi| / ((|K_G|_1 + mu |K|_1)
    |phi|) <= `res_tol` (sign judged per pair, not against max |mu|).

    `check_shift` = s > 0 (direct paths): Sturm count of the multipliers in (0, s) from K + s K_G (`sturm_count`) -
    a certificate that does not depend on the eigen-solver converging. `compressive=False` (from
    `has_compression`) proves that nothing can buckle and skips the solve.

    Returns {status, lambdas (ascending), lambda_crit, residuals, max_rel_residual, n_found, free_dofs, method,
    time_s, [sturm], [lambda_lower_bound], [note], [modes]}. status:
      'no_compression'  proven: K_G is PSD (no compression) or zero -> no positive multiplier;
      'converged'       the k smallest positive multipliers are found and verified, or fewer and the converged set
                        proves there are no more (complete dense spectrum / a converged non-positive 'LA' value);
      'partial'         some verified positive multipliers, but not provably the smallest k;
      'failed'          no verified positive multiplier and no proof that none exists.
    `lambda_lower_bound` = s only when the Sturm count proves no multiplier in (0, s).
    """
    import scipy.sparse.linalg as spla

    t0 = time.perf_counter()
    k = int(k)
    if k < 1:
        raise ValueError(f"buckling: k musi być >= 1 (podano {k})")
    k = min(k, MAX_BUCKLING_MODES)
    if free is not None:
        free = np.asarray(free, dtype=np.int64)
        Kf = sp.csr_matrix(K)[free][:, free]
        Gf = sp.csr_matrix(K_G)[free][:, free]
    else:
        Kf, Gf = sp.csr_matrix(K), sp.csr_matrix(K_G)
    nf = Kf.shape[0]
    res: Dict[str, Any] = {"status": "failed", "lambdas": [], "lambda_crit": None, "residuals": [],
                           "max_rel_residual": 0.0, "n_found": 0, "free_dofs": int(nf)}
    g_scale = float(abs(Gf).max()) if Gf.nnz else 0.0
    if nf == 0 or g_scale == 0.0:
        res.update(status="no_compression", method="none", time_s=round(time.perf_counter() - t0, 3),
                   note="brak naprężeń — macierz K_G jest zerowa")
        return res
    if compressive is False:
        res.update(status="no_compression", method="none", time_s=round(time.perf_counter() - t0, 3),
                   note="brak ściskania: K_G jest dodatnio półokreślona, wyboczenie niemożliwe")
        return res
    method = str(method or "auto").lower()
    if method not in ("auto", "eigsh", "lobpcg", "dense"):
        raise ValueError(f"buckling.method: nieznana metoda '{method}' (auto, dense, eigsh, lobpcg)")
    if method == "auto":
        if nf <= BUCKLING_DENSE_MAX_DOF:
            method = "dense"
        else:
            method = "eigsh" if (nf <= BUCKLING_DIRECT_MAX_DOF or K_solve is not None) else "lobpcg"
    A = (-Gf).tocsr()
    rng = np.random.default_rng(seed)
    nev = min(k + 4, nf - 2) if nf > 3 else 1
    exhausted = False          # the converged set proves there are no further positive multipliers
    notes = []
    if method == "dense" or nf <= 3:
        import scipy.linalg as sla

        mu, V = sla.eigh(A.toarray(), Kf.toarray())
        exhausted = True
        used = "dense_eigh"
    elif method == "eigsh":
        if K_solve is None:
            K_solve = spla.splu(Kf.tocsc()).solve
        Minv = spla.LinearOperator(Kf.shape, matvec=K_solve, dtype=np.float64)
        try:
            mu, V = spla.eigsh(A, k=nev, M=Kf.tocsc(), Minv=Minv, which="LA", tol=tol,
                               v0=rng.standard_normal(nf), ncv=min(nf - 1, max(24, 2 * nev + 1)),
                               maxiter=int(maxiter))
            converged_all = True
        except spla.ArpackNoConvergence as exc:   # keep the converged part (verified by the residual below)
            mu, V = exc.eigenvalues, exc.eigenvectors
            converged_all = False
            notes.append(f"ARPACK nie zbiegł w {int(maxiter)} restartach ({len(mu)} z {nev} wartości)")
        mu = np.asarray(mu, dtype=np.float64)
        used = "eigsh_mode2_LA"
    else:
        import warnings

        import pyamg

        kd = float(Kf.diagonal().mean()) or 1.0
        Ks = (Kf / kd).tocsr()
        Bn = None if near_null is None else np.asarray(near_null, dtype=np.float64)
        ml = pyamg.smoothed_aggregation_solver(Ks, B=Bn, max_coarse=500)
        X0 = rng.standard_normal((nf, nev))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)   # checked below on the true residual
            # tol 1e-10 / 800 it.: residual ~5e-8 on a 100k-DOF column in ~8 s (1e-6 left ~1e-4 .. 6e-3)
            mu, V = spla.lobpcg((A / kd).tocsr(), X0, B=Ks, M=ml.aspreconditioner(cycle="V"), largest=True,
                                tol=1e-10, maxiter=800)
        mu = np.asarray(mu, dtype=np.float64)
        converged_all = False      # LOBPCG gives no proof that the block holds the largest mu
        used = "lobpcg_amg"

    import scipy.sparse.linalg as _spla_n

    nK = float(_spla_n.norm(Kf, 1)) or 1.0
    nG = float(_spla_n.norm(Gf, 1)) or 1.0

    def _rho(m, phi):
        # normwise backward error of (-K_G - mu K) phi = 0: |r| / ((|K_G| + |mu| |K|) |phi|) - invariant to the
        # scaling of the pencil and not fooled by a huge eigenvalue elsewhere in the spectrum (review D15 #4)
        r = -(Gf @ phi) - m * (Kf @ phi)
        den = (nG + abs(m) * nK) * float(np.linalg.norm(phi))
        return float(np.linalg.norm(r)) / max(den, 1e-300)

    rho_all = np.array([_rho(float(mu[j]), V[:, j]) for j in range(len(mu))]) if len(mu) else np.zeros(0)
    ok_pair = rho_all <= float(res_tol)
    pos = np.flatnonzero((mu > 0.0) & ok_pair)
    pos = pos[np.argsort(mu[pos])[::-1]]
    if method == "eigsh" and converged_all and ok_pair.all() and np.any(mu <= 0.0):
        exhausted = True            # 'LA' converged on a non-positive value (all pairs verified): no more positives
    if not ok_pair.all():
        exhausted = False           # a rejected pair could be a missed positive multiplier
    sel = pos[:k]
    lam = 1.0 / mu[sel]
    rho = [float(rho_all[j]) for j in sel]
    proven_top = used == "dense_eigh" or (used == "eigsh_mode2_LA" and converged_all and ok_pair.all())
    if used == "lobpcg_amg" and len(sel) >= k:
        status = "converged"        # verified pairs; LOBPCG gives no proof that they are the smallest lambdas
    elif (proven_top and len(sel) >= k) or (exhausted and len(pos) == len(sel)):
        status = "converged"
    elif len(sel):
        status = "partial"
    else:
        status = "failed"
    if len(mu) and not ok_pair.all():
        notes.append(f"{int((~ok_pair).sum())} par odrzucono (residuum > {res_tol:g})")
    res.update(status=status, lambdas=[float(v) for v in lam], lambda_crit=float(lam[0]) if len(lam) else None,
               residuals=rho, max_rel_residual=float(max(rho)) if rho else 0.0, n_found=int(len(lam)),
               method=used)
    if check_shift is not None and used != "dense_eigh" and used != "lobpcg_amg":
        st = sturm_count(Kf, Gf, float(check_shift))
        res["sturm"] = st
        if st["valid"] and st["negative_count"] == 0:
            res["lambda_lower_bound"] = float(check_shift)
    elif check_shift is not None and used == "dense_eigh":
        n_below = int(np.sum((mu > 1.0 / float(check_shift)) & ok_pair))
        res["sturm"] = {"shift": float(check_shift), "negative_count": n_below, "valid": True,
                        "source": "pełne widmo"}
        if n_below == 0:
            res["lambda_lower_bound"] = float(check_shift)
    if status == "converged" and len(lam) < k:
        notes.append(f"znaleziono {len(lam)} z {k} dodatnich mnożników — więcej postaci nie ma "
                     f"przy tym znaku obciążenia")
    if notes:
        res["note"] = "; ".join(notes)
    res["time_s"] = round(time.perf_counter() - t0, 3)
    if return_modes:
        res["modes"] = V[:, sel]
    return res


def buckling_verdict(r: Dict[str, Any], target: float) -> Tuple[Optional[bool], str, str]:
    """(ok, basis, reason) of a `solve_linear_buckling` result against the required multiplier `target`.

    ok = True only when lambda_crit >= target is proven (no compression; Sturm count 0 below target; complete
    spectrum or converged 'LA' set without a smaller multiplier). ok = False when a multiplier below target is proven
    (Sturm count > 0 or a residual-verified pair lambda < target). Otherwise None = inconclusive (must not pass).
    """
    st = r.get("status")
    lam = r.get("lambda_crit")
    t = float(target)
    if st == "no_compression":
        return True, "no_compression", "brak ściskania — wyboczenie niemożliwe (dowiedzione)"
    stu = r.get("sturm")
    if stu and stu.get("valid") and abs(float(stu.get("shift", t)) - t) <= 1e-12 * max(1.0, abs(t)):
        n = int(stu["negative_count"])
        basis = "spectrum" if stu.get("source") else "sturm"
        if n == 0:
            if lam is not None and lam < t:
                return None, basis, (f"sprzeczność: solver dał λ = {lam:.4g} < {t:g}, a test Sturma 0 mnożników "
                                     f"poniżej {t:g} — nierozstrzygnięte")
            return True, basis, f"brak mnożników λ w (0, {t:g}) (test Sturma / pełne widmo)"
        return False, basis, f"{n} mnożnik(ów) λ w (0, {t:g}) (test Sturma / pełne widmo)"
    if lam is not None and lam < t:
        return False, "eigenpair", f"zweryfikowana para własna λ = {lam:.4g} < {t:g}"
    if st == "converged":
        basis = "lobpcg" if str(r.get("method", "")).startswith("lobpcg") else "converged"
        return True, basis, ("solver zbieżny, najmniejsze λ ≥ target" + (" (LOBPCG: bez certyfikatu, że blok "
                                                                    "zawiera największe μ)" if basis == "lobpcg" else ""))
    return None, "none", "nierozstrzygnięte: solver nie zbiegł i brak certyfikatu Sturma"


# ------------------------------------------------------------------------------------------------ fatigue
def basquin_endurance(ultimate_mpa: Any, n_cycles: float, basquin_b: float = DEFAULT_BASQUIN_B) -> Any:
    """Fully reversed fatigue strength S_e(N) = S_u N^b (N >= 1, b < 0)."""
    N = float(n_cycles)
    if not np.isfinite(N) or N < 1.0:
        raise ValueError(f"fatigue: liczba cykli musi być >= 1 (podano {n_cycles})")
    b = float(basquin_b)
    if not np.isfinite(b) or b >= 0.0:
        raise ValueError(f"fatigue: wykładnik Basquina b musi być < 0 (podano {basquin_b})")
    return np.asarray(ultimate_mpa, dtype=np.float64) * N ** b


def compute_goodman_safety_factor(sigma_max: Any, ultimate_mpa: Any, n_cycles: float, r_ratio: float = 0.0,
                                  basquin_b: float = DEFAULT_BASQUIN_B,
                                  sigma_min: Optional[Any] = None,
                                  endurance_mpa: Optional[Any] = None) -> Dict[str, Any]:
    """Goodman safety factor of a cyclic stress between sigma_min and sigma_max (signed, MPa).

    sigma_min = r_ratio * sigma_max unless given (R = -1 fully reversed, R = 0 pulsating from zero).
    sigma_a = |sigma_max - sigma_min| / 2, sigma_m = (sigma_max + sigma_min) / 2,
    n = 1 / (sigma_a / S_e(N) + max(sigma_m, 0) / S_u), S_e(N) = S_u N^b. Element-wise for arrays; n = inf where the
    stress is zero. Do not feed an unsigned von Mises stress (the mean-stress sign would be lost): use
    `signed_von_mises`. `endurance_mpa` = measured fully reversed fatigue strength at N cycles (e.g. a coupon test
    or a datasheet endurance limit) replaces the Basquin estimate S_u N^b; S_u still bounds the mean stress.
    """
    smax = np.asarray(sigma_max, dtype=np.float64)
    if sigma_min is None:
        R = float(r_ratio)
        if not np.isfinite(R):
            raise ValueError(f"fatigue: R musi być skończone (podano {r_ratio})")
        smin = R * smax
    else:
        smin = np.asarray(sigma_min, dtype=np.float64)
    Su = np.asarray(ultimate_mpa, dtype=np.float64)
    if np.any(~np.isfinite(Su)) or np.any(Su <= 0.0):
        raise ValueError("fatigue: wytrzymałość S_u musi być > 0")
    if endurance_mpa is None:
        Se = basquin_endurance(Su, n_cycles, basquin_b)
    else:
        Se = np.asarray(endurance_mpa, dtype=np.float64)
        if np.any(~np.isfinite(Se)) or np.any(Se <= 0.0):
            raise ValueError("fatigue: endurance_limit_mpa musi być > 0")
    sa = 0.5 * np.abs(smax - smin)
    sm = 0.5 * (smax + smin)
    usage = sa / Se + np.maximum(sm, 0.0) / Su
    usage = np.asarray(usage, dtype=np.float64)
    n = np.divide(1.0, usage, out=np.full_like(usage, np.inf), where=usage > 0.0)
    return {"sf": n if n.ndim else float(n), "sigma_a": sa, "sigma_m": sm, "se_mpa": Se, "usage": usage}


def signed_von_mises(stress: np.ndarray) -> np.ndarray:
    """Von Mises stress with the sign of the first invariant (tension +, compression -), (n, 6) -> (n,)."""
    from biotopo.engine.fem import von_mises

    s = np.asarray(stress, dtype=np.float64).reshape(-1, 6)
    tr = s[:, 0] + s[:, 1] + s[:, 2]
    return np.where(tr < 0.0, -1.0, 1.0) * von_mises(s)


# ------------------------------------------------------------------------------------------------ options
@dataclass
class OrthotropicOptions:
    axis: np.ndarray
    ez_ratio: Optional[float] = None
    nu_z: Optional[float] = None
    gz_ratio: Optional[float] = None
    strengths: Optional[Dict[str, float]] = None
    f_star: float = DEFAULT_TSAI_WU_F_STAR
    raw_axis: Any = None
    extra: Dict[str, Any] = field(default_factory=dict)


def parse_orthotropic_option(raw: Any) -> OrthotropicOptions:
    """`orthotropic_print_axis` = 'x' | 'y' | 'z' | (x, y, z) | {axis, ez_ratio, nu_z, gz_ratio, strengths, f_star}.

    `strengths` may be partial (missing keys are taken from the material defaults later).
    """
    if isinstance(raw, dict) or hasattr(raw, "model_dump"):
        d = raw if isinstance(raw, dict) else raw.model_dump()
        axis = d.get("axis", d.get("print_axis", "z"))
        opts = OrthotropicOptions(axis=resolve_print_axis(axis), raw_axis=axis)
        for key in ("ez_ratio", "nu_z", "gz_ratio"):
            if d.get(key) is not None:
                try:
                    v = float(d[key])
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"orthotropic_print_axis.{key}: niepoprawna wartość {d[key]!r}") from exc
                if not np.isfinite(v):
                    raise ValueError(f"orthotropic_print_axis.{key} musi być liczbą skończoną")
                if key != "nu_z" and v <= 0.0:
                    raise ValueError(f"orthotropic_print_axis.{key} musi być > 0 (podano {v})")
                setattr(opts, key, v)
        if d.get("f_star") is not None:
            fs = float(d["f_star"])
            if not (-0.5 <= fs <= 0.0):
                raise ValueError(f"orthotropic_print_axis.f_star musi leżeć w [-0.5, 0] (podano {fs})")
            opts.f_star = fs
        st = d.get("strengths")
        if st is not None:
            if not isinstance(st, dict):
                raise ValueError("orthotropic_print_axis.strengths musi być słownikiem Xt..Syz [MPa]")
            bad = [k for k in st if k not in STRENGTH_KEYS]
            if bad:
                raise ValueError(f"orthotropic_print_axis.strengths: nieznane klucze {bad} ({list(STRENGTH_KEYS)})")
            vals = {}
            for k2, v in st.items():
                v = float(v)
                if not np.isfinite(v) or v <= 0.0:
                    raise ValueError(f"orthotropic_print_axis.strengths.{k2} musi być > 0 (podano {v})")
                vals[k2] = v
            opts.strengths = vals
        return opts
    return OrthotropicOptions(axis=resolve_print_axis(raw), raw_axis=raw)


def parse_buckling_modes(raw: Any) -> int:
    if raw is None:
        return 0
    if isinstance(raw, bool):
        raise ValueError(f"buckling_modes: niepoprawna wartość {raw!r} (oczekiwano liczby całkowitej >= 0)")
    try:
        v = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"buckling_modes: niepoprawna wartość {raw!r}") from exc
    if not np.isfinite(v) or v < 0 or v != int(v):
        raise ValueError(f"buckling_modes musi być nieujemną liczbą całkowitą (podano {raw!r})")
    return min(int(v), MAX_BUCKLING_MODES)


def parse_fatigue_option(raw: Any) -> Optional[Dict[str, Any]]:
    """`fatigue_cycles` = N | {n_cycles, r_ratio=0, basquin_b=-0.12, ultimate_mpa=None, endurance_limit_mpa=None}.

    None, False, 0 (or n_cycles = 0) -> off: fatigue joins the check (and `meets_target`) only for N > 0 cycles.
    """
    if raw is None or raw is False:
        return None
    if raw is True:
        raise ValueError("fatigue_cycles: niepoprawna wartość True (oczekiwano liczby cykli lub False)")
    d = raw if isinstance(raw, dict) else {"n_cycles": raw}
    raw_n = d.get("n_cycles")
    if isinstance(raw_n, bool):
        raise ValueError(f"fatigue_cycles: niepoprawna liczba cykli {raw_n!r}")
    for key in ("r_ratio", "basquin_b", "ultimate_mpa", "endurance_limit_mpa"):
        if isinstance(d.get(key), bool):
            raise ValueError(f"fatigue_cycles.{key}: niepoprawna wartość {d.get(key)!r}")
    try:
        N = float(raw_n)
        R = float(d.get("r_ratio", 0.0) if d.get("r_ratio") is not None else 0.0)
        b = float(d.get("basquin_b", DEFAULT_BASQUIN_B) if d.get("basquin_b") is not None else DEFAULT_BASQUIN_B)
        su = None if d.get("ultimate_mpa") is None else float(d["ultimate_mpa"])
        se = None if d.get("endurance_limit_mpa") is None else float(d["endurance_limit_mpa"])
    except (TypeError, ValueError) as exc:
        raise ValueError(f"fatigue_cycles: niepoprawne wartości ({exc})") from exc
    if not np.isfinite(R) or R > 1.0:
        raise ValueError(f"fatigue_cycles.r_ratio musi być skończone i <= 1 (podano {R})")
    if not np.isfinite(b) or b >= 0.0:
        raise ValueError(f"fatigue_cycles.basquin_b musi być < 0 (podano {b})")
    if su is not None and (not np.isfinite(su) or su <= 0.0):
        raise ValueError(f"fatigue_cycles.ultimate_mpa musi być > 0 (podano {su})")
    if se is not None and (not np.isfinite(se) or se <= 0.0):
        raise ValueError(f"fatigue_cycles.endurance_limit_mpa musi być > 0 (podano {se})")
    if N == 0.0:
        return None
    if not np.isfinite(N) or N < 1.0:
        raise ValueError(f"fatigue_cycles: liczba cykli musi być >= 1 (podano {N})")
    return {"n_cycles": N, "r_ratio": R, "basquin_b": b, "ultimate_mpa": su, "endurance_limit_mpa": se}


def parse_target_factor(raw: Any, name: str) -> Optional[float]:
    """Optional required factor (> 0, finite) of an opt-in check; None -> the check's default rule."""
    if raw is None:
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name}: niepoprawna wartość {raw!r}") from exc
    if not np.isfinite(v) or v <= 0.0:
        raise ValueError(f"{name} musi być liczbą > 0 (podano {raw!r})")
    return v


THIN_WALLED_CONSTRUCTION_MODES = ("ribbed_monocoque", "double_skin", "tension_membrane", "geodesic_diagrid")
BUCKLING_FACTOR_SOLID = 2.0     # minimum required linear buckling multiplier (bars, frames, solid bodies)
BUCKLING_FACTOR_SHELL = 3.0     # thin-walled / shell forms: imperfection-sensitive, linear buckling is unconservative


def thin_walled_signal(spec: Any) -> Optional[str]:
    """Reason why `spec` describes a shell / thin-walled body, or None.

    Signals (explicit in the spec, no geometry guessing): bionic.internal_core_mode == 'hollow_shell' (hollow body
    with a thin skin), bionic.construction_mode in THIN_WALLED_CONSTRUCTION_MODES (monocoque skin, dual-wall
    sandwich, tensioned membrane, diagrid shell) or a stroke of kind 'shell' (funicular shell). The default
    construction_mode 'solid_shell' means a closed skin of a solid body and is not a signal.
    """
    bio = getattr(spec, "bionic", None)
    core = str(getattr(bio, "internal_core_mode", "") or "")
    if core == "hollow_shell":
        return "spec.bionic.internal_core_mode=hollow_shell"
    cm = str(getattr(bio, "construction_mode", "") or "")
    if cm in THIN_WALLED_CONSTRUCTION_MODES:
        return f"spec.bionic.construction_mode={cm}"
    for st in getattr(spec, "strokes", ()) or ():
        if getattr(st, "kind", None) == "shell":
            return f"spec.strokes[{getattr(st, 'name', '?')}].kind=shell"
    return None


def resolve_buckling_target(spec: Any, target_safety_factor: float,
                            override: Optional[float] = None) -> Tuple[float, str]:
    """Required buckling multiplier and its source (Antigravity decision 2026-12-19).

    override (argument `buckling_target_factor`) > thin-walled spec: max(target, 3.0) > max(target, 2.0).
    """
    t = float(target_safety_factor)
    if override is not None:
        return float(override), "argument buckling_target_factor"
    why = thin_walled_signal(spec)
    if why:
        return max(t, BUCKLING_FACTOR_SHELL), f"cienkościenny ({why}): max(target_safety_factor, 3.0)"
    return max(t, BUCKLING_FACTOR_SOLID), "max(target_safety_factor, 2.0)"

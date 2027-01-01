"""3D linear-elastic FEM on a voxel grid (8-node hexahedra) + topology optimisation.

Methods
-------
simp            : compliance minimisation, SIMP + density filter + Heaviside projection, OC update.
bone_remodeling : Huiskes-type adaptive bone remodeling (Wolff's law). Stimulus = strain-energy density
                  per unit mass, with a 'lazy zone' where bone neither grows nor resorbs.
sko_tree        : Mattheck's Soft Kill Option (imitates the remodelling of bone; tree growth is his CAO). Stimulus = von Mises
                  stress; material grows where stress is high and is killed where it is low.

All methods share the same FEM, filter and volume constraint, and include design-dependent
self-weight (gravity) in every load case.

Units: mm, N, MPa, kg. Element size `h` passed to the solver is the REAL size (model size * scale).
"""

from __future__ import annotations
import ctypes
import glob
import logging
import math
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import scipy.sparse as sp
from scipy.ndimage import correlate, gaussian_filter
from scipy.sparse.linalg import LinearOperator, cg, spsolve

logger = logging.getLogger(__name__)


def _clamp_blas_threads(n_threads: int = 1) -> None:
    """Prevent OpenBLAS thread contention inside CG/AMG even if numpy/scipy were imported earlier."""
    site_dir = os.path.dirname(os.path.dirname(np.__file__))
    patterns = (
        os.path.join(site_dir, "numpy.libs", "*openblas*.so*"),
        os.path.join(site_dir, "scipy.libs", "*openblas*.so*"),
    )
    rtld_noload = getattr(ctypes, "RTLD_NOLOAD", 0)
    for pat in patterns:
        for lib_path in glob.glob(pat):
            try:
                lib = ctypes.CDLL(lib_path, mode=rtld_noload) if rtld_noload else ctypes.CDLL(lib_path)
            except Exception:
                continue
            for fn in (
                "openblas_set_num_threads",
                "scipy_openblas_set_num_threads",
                "scipy_openblas_set_num_threads64_",
            ):
                setter = getattr(lib, fn, None)
                if setter is not None:
                    try:
                        setter(int(n_threads))
                    except Exception:
                        pass


_clamp_blas_threads(1)

CORNERS = np.array(
    [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=np.int64
)


# --------------------------------------------------------------------------------------
# Element matrices
# --------------------------------------------------------------------------------------
def _elasticity_matrix_parts(
    nu: float,
    aniso_axes: Tuple[float, float, float] = (1.0, 1.0, 1.0),
    shear_scale: float = 1.0,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (D, D_vol, D_dev) elasticity matrices with orthotropic/shear scaling."""
    c = 1.0 / ((1.0 + nu) * (1.0 - 2.0 * nu))
    D = np.zeros((6, 6))
    D[:3, :3] = nu
    np.fill_diagonal(D[:3, :3], 1.0 - nu)
    D[3, 3] = D[4, 4] = D[5, 5] = (1.0 - 2.0 * nu) / 2.0
    D *= c

    k_bulk = 1.0 / (3.0 * (1.0 - 2.0 * nu))
    D_vol = np.zeros((6, 6))
    D_vol[:3, :3] = k_bulk
    D_dev = D - D_vol

    kx, ky, kz = [max(0.15, float(v)) for v in aniso_axes]
    sh = max(0.15, float(shear_scale))
    s_diag = np.sqrt(
        np.array(
            [
                kx,
                ky,
                kz,
                sh * np.sqrt(kx * ky),
                sh * np.sqrt(ky * kz),
                sh * np.sqrt(kx * kz),
            ],
            dtype=np.float64,
        )
    )
    D_full = (s_diag[:, None] * D) * s_diag[None, :]
    D_vol_s = (s_diag[:, None] * D_vol) * s_diag[None, :]
    D_dev_s = (s_diag[:, None] * D_dev) * s_diag[None, :]
    return D_full, D_vol_s, D_dev_s


def _elasticity_matrix(
    nu: float,
    aniso_axes: Tuple[float, float, float] = (1.0, 1.0, 1.0),
    shear_scale: float = 1.0,
) -> np.ndarray:
    D, _, _ = _elasticity_matrix_parts(nu, aniso_axes=aniso_axes, shear_scale=shear_scale)
    return D


def _strain_displacement(xi: float, eta: float, zeta: float) -> np.ndarray:
    """B matrix of a unit cube hexahedron at natural coordinates (xi, eta, zeta)."""
    s = 2 * CORNERS - 1
    dN = np.empty((8, 3))
    dN[:, 0] = s[:, 0] * (1 + s[:, 1] * eta) * (1 + s[:, 2] * zeta) / 8.0
    dN[:, 1] = s[:, 1] * (1 + s[:, 0] * xi) * (1 + s[:, 2] * zeta) / 8.0
    dN[:, 2] = s[:, 2] * (1 + s[:, 0] * xi) * (1 + s[:, 1] * eta) / 8.0
    dN *= 2.0  # d(xi)/dx = 2 for a unit cube
    B = np.zeros((6, 24))
    for i in range(8):
        dx, dy, dz = dN[i]
        c = 3 * i
        B[0, c] = dx
        B[1, c + 1] = dy
        B[2, c + 2] = dz
        B[3, c], B[3, c + 1] = dy, dx
        B[4, c + 1], B[4, c + 2] = dz, dy
        B[5, c], B[5, c + 2] = dz, dx
    return B


def hex8_gauss_B() -> np.ndarray:
    """Return the 8 Gauss-point strain-displacement matrices (8, 6, 24) for a unit Hex8 cube."""
    g = 1.0 / np.sqrt(3.0)
    pts = [
        _strain_displacement(xi, eta, zeta)
        for xi in (-g, g)
        for eta in (-g, g)
        for zeta in (-g, g)
    ]
    return np.stack(pts, axis=0)


def hex8_unit_matrices(
    nu: float,
    aniso_axes: Tuple[float, float, float] = (1.0, 1.0, 1.0),
    shear_scale: float = 1.0,
):
    """Stiffness of a unit cube with E = 1 (uses SRI when nu > 0.42 to avoid volumetric locking)."""
    D, D_vol, D_dev = _elasticity_matrix_parts(nu, aniso_axes=aniso_axes, shear_scale=shear_scale)
    B0 = _strain_displacement(0.0, 0.0, 0.0)
    KE = np.zeros((24, 24))
    if nu > 0.42:
        # Selective Reduced Integration (1-pt centroid volumetric + 8-pt Gauss deviatoric/shear)
        KE += B0.T @ D_vol @ B0
        for B in hex8_gauss_B():
            KE += B.T @ D_dev @ B * 0.125
    else:
        for B in hex8_gauss_B():
            KE += B.T @ D @ B * 0.125  # det(J) = 1/8, weights = 1
    return KE, D, B0


def von_mises(s: np.ndarray) -> np.ndarray:
    sx, sy, sz, txy, tyz, tzx = s.T
    return np.sqrt(
        0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2) + 3.0 * (txy**2 + tyz**2 + tzx**2)
    )


# --------------------------------------------------------------------------------------
# Problem definition
# --------------------------------------------------------------------------------------
@dataclass
class FEMProblem:
    nx: int
    ny: int
    nz: int
    h_real: float  # element edge [mm], real scale
    E: float  # [MPa]
    nu: float
    density: float  # [kg/m^3]
    design: np.ndarray  # bool (nel,)
    solid: np.ndarray  # bool (nel,) passive solid
    void: np.ndarray  # bool (nel,) passive void
    fixed_nodes: np.ndarray  # int node ids (all 3 DOFs fixed)
    load_cases: List[np.ndarray]  # external nodal forces (ndof,) [N]
    load_case_names: List[str]
    gravity_acc: np.ndarray  # (3,) [m/s^2], already includes g-factor and dynamic factor
    volfrac: float = 0.3
    penal: float = 3.0
    rmin: float = 1.5  # filter radius in elements
    method: str = "simp"
    max_iter: int = 45
    allowable_stress_mpa: float = 30.0
    target_safety_factor: float = 2.0
    stress_limit_mpa: Optional[float] = None
    E_eff_ratio: float = 1.0
    stress_k_factor: float = 1.0
    aniso_axes: Tuple[float, float, float] = (1.0, 1.0, 1.0)
    shear_scale: float = 1.0
    structural_label: str = "isotropic_solid"
    methods_mix: Tuple[str, ...] = ()
    perturbation_strength: float = 0.0
    perturbation_warmup_ratio: float = 0.35
    spatial_dropout_rate: float = 0.0
    random_seed: int = 42
    initial_x: Optional[np.ndarray] = None
    compressive_strength_ratio: float = 1.0
    capture_growth_frames: bool = True
    symmetry: Tuple[str, ...] = ()
    fixed_dofs: Optional[np.ndarray] = None  # optional explicit constrained DOF indices (3*node + axis)
    cancel_event: Optional[Any] = None  # optional threading.Event checked each iteration
    engine: str = "classic"

    @property
    def nel(self) -> int:
        return self.nx * self.ny * self.nz

    @property
    def nnodes(self) -> int:
        return (self.nx + 1) * (self.ny + 1) * (self.nz + 1)


@dataclass
class FEMResult:
    xphys: np.ndarray
    compliance_history: List[float]
    volume_history: List[float]
    iterations: int
    vm_stress: np.ndarray  # (nel,) von Mises [MPa], worst load case, solid-material stress
    max_disp_mm: float
    disp_per_case: List[float]
    compliance: float
    time_s: float
    solver_stats: Dict = field(default_factory=dict)
    nodal_reactions: Optional[np.ndarray] = None  # (nnodes, 3) [N], reaction forces exerted BY supports ON body
    reactions_per_case: Optional[List[np.ndarray]] = None
    principal_dirs: Optional[np.ndarray] = None  # (nel, 3) float32 dominant principal stress direction
    principal_sigmas: Optional[np.ndarray] = None  # (nel, 3) float32 sigma1 >= sigma2 >= sigma3 [MPa]
    growth_frames: List[Dict[str, Any]] = field(default_factory=list)
    stress_constraint_active: bool = False
    peak_stress_ratio: float = 0.0


def node_id(i, j, k, ny: int, nz: int):
    return (i * (ny + 1) + j) * (nz + 1) + k


def element_nodes(nx: int, ny: int, nz: int) -> np.ndarray:
    I, J, K = np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij")
    I, J, K = I.ravel(), J.ravel(), K.ravel()
    return np.stack([node_id(I + a, J + b, K + c, ny, nz) for a, b, c in CORNERS], axis=1)


# --------------------------------------------------------------------------------------
# Optimiser
# --------------------------------------------------------------------------------------
ProgressFn = Callable[[Dict, Optional[np.ndarray]], None]


class TopologyOptimizer:
    E_MIN_RATIO = 1e-3
    X_LIN = 0.1  # below this density stiffness is linear (fixes self-weight parasitic effect)

    def __init__(self, prob: FEMProblem, progress: Optional[ProgressFn] = None, preview_every: int = 5):
        self.p = prob
        self.progress = progress
        self.preview_every = preview_every
        self.shape = (prob.nx, prob.ny, prob.nz)
        t0 = time.perf_counter()

        self.KE, self.D, self.B0 = hex8_unit_matrices(
            prob.nu,
            aniso_axes=prob.aniso_axes,
            shear_scale=prob.shear_scale,
        )
        self.B_gauss = hex8_gauss_B()
        self.KE_flat = self.KE.ravel()
        self.enodes = element_nodes(prob.nx, prob.ny, prob.nz)
        self.edof = (3 * self.enodes[:, :, None] + np.arange(3)).reshape(-1, 24)
        self.ndof = 3 * prob.nnodes

        fixed = np.zeros(self.ndof, dtype=bool)
        fn = np.unique(prob.fixed_nodes)
        if prob.fixed_dofs is not None and len(prob.fixed_dofs) > 0:
            fixed[np.unique(np.asarray(prob.fixed_dofs, dtype=np.int64))] = True
        else:
            for d in range(3):
                fixed[3 * fn + d] = True
        self.fixed_mask = fixed
        self.free = np.flatnonzero(~fixed)
        self.nfree = len(self.free)
        if not np.any(fixed):
            raise ValueError("Brak podpór (anchor) – konstrukcja nie jest zamocowana.")

        self.engine_requested = "v2" if str(getattr(prob, "engine", "classic")).strip().lower() == "v2" else "classic"
        self._engine_fem_used = self.engine_requested
        self._engine_fem_fallback_reason: Optional[str] = None
        self._csr_ready = False
        self.nnz = 0
        self.rbm = None
        if self.engine_requested == "classic":
            self._ensure_classic_csr()
        self._build_filter(prob.rmin)

        # self-weight: full-density element mass [kg] and its nodal force pattern
        self.m_full = prob.density * prob.h_real**3 * 1e-9
        self.g = np.asarray(prob.gravity_acc, dtype=float)
        self.setup_time = time.perf_counter() - t0
        self.ml = None
        self._last_cg = 0
        self.cg_iters_total = 0

    def _ensure_classic_csr(self) -> None:
        if self._csr_ready:
            return
        self._build_pattern()
        self._build_near_nullspace()
        self._csr_ready = True

    def _fallback_to_classic(self, reason: str) -> None:
        logger.warning("Engine v2 FEM (MG) fallback to classic CSR: %s", reason)
        self._engine_fem_used = "classic"
        if self._engine_fem_fallback_reason is None:
            self._engine_fem_fallback_reason = reason
        self._ensure_classic_csr()

    # ---------------- sparse assembly with fixed pattern ----------------
    def _build_pattern(self) -> None:
        fmap = np.full(self.ndof, -1, dtype=np.int64)
        fmap[self.free] = np.arange(self.nfree)
        ed = fmap[self.edof]
        r = np.repeat(ed, 24, axis=1)
        c = np.tile(ed, (1, 24))
        valid = ((r >= 0) & (c >= 0)).ravel()
        keys = r.ravel()[valid] * self.nfree + c.ravel()[valid]
        del r, c
        uniq, inv = np.unique(keys, return_inverse=True)
        del keys
        self.nnz = len(uniq)
        inv_full = np.full(valid.size, self.nnz, dtype=np.int32)  # invalid -> dump bin
        inv_full[valid] = inv.astype(np.int32)
        self.inv_full = inv_full
        rows = uniq // self.nfree
        self.cols = (uniq % self.nfree).astype(np.int32)
        self.indptr = np.searchsorted(rows, np.arange(self.nfree + 1)).astype(np.int32)

    def assemble(self, Ee: np.ndarray) -> sp.csr_matrix:
        vals = (Ee[:, None] * self.KE_flat[None, :]).ravel()
        data = np.bincount(self.inv_full, weights=vals, minlength=self.nnz + 1)[: self.nnz]
        return sp.csr_matrix((data, self.cols, self.indptr), shape=(self.nfree, self.nfree))

    def _build_near_nullspace(self) -> None:
        p = self.p
        I, J, K = np.meshgrid(np.arange(p.nx + 1), np.arange(p.ny + 1), np.arange(p.nz + 1), indexing="ij")
        xyz = np.stack([I.ravel(), J.ravel(), K.ravel()], axis=1).astype(float)
        xyz -= xyz.mean(axis=0)
        xyz /= max(p.nx, p.ny, p.nz)
        n = len(xyz)
        B = np.zeros((self.ndof, 6))
        for d in range(3):
            B[d::3, d] = 1.0
        x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
        B[1::3, 3], B[2::3, 3] = -z, y
        B[0::3, 4], B[2::3, 4] = z, -x
        B[0::3, 5], B[1::3, 5] = -y, x
        self.rbm = np.ascontiguousarray(B[self.free])
        del n

    def _build_filter(self, rmin: float) -> None:
        R = max(1, int(np.ceil(rmin)) - 1)
        rng = np.arange(-R, R + 1)
        dx, dy, dz = np.meshgrid(rng, rng, rng, indexing="ij")
        w = np.maximum(0.0, rmin - np.sqrt(dx**2 + dy**2 + dz**2))
        self.fw = w
        self.fnorm = correlate(np.ones(self.shape), w, mode="constant")

    def filt(self, x: np.ndarray) -> np.ndarray:
        return (correlate(x.reshape(self.shape), self.fw, mode="constant") / self.fnorm).ravel()

    def filt_T(self, g: np.ndarray) -> np.ndarray:
        return correlate(g.reshape(self.shape) / self.fnorm, self.fw, mode="constant").ravel()

    # ---------------- interpolation & projection ----------------
    def interp(self, x: np.ndarray, p: float):
        xs = self.X_LIN
        lin = xs ** (p - 1.0)
        f = np.where(x >= xs, x**p, lin * x)
        df = np.where(x >= xs, p * np.maximum(x, 1e-9) ** (p - 1.0), lin)
        return f, df

    @staticmethod
    def project(xt: np.ndarray, beta: float, eta: float = 0.5):
        a = np.tanh(beta * eta)
        den = a + np.tanh(beta * (1.0 - eta))
        t = np.tanh(beta * (xt - eta))
        return (a + t) / den, beta * (1.0 - t**2) / den

    def _sym_axes(self) -> Tuple[int, ...]:
        """Return unique 3D grid axis indices for active symmetry planes."""
        ax_map = {"x": 0, "y": 1, "z": 2}
        raw = getattr(self.p, "symmetry", ()) or ()
        axes: List[int] = []
        for ax_name in raw:
            idx = ax_map.get(str(ax_name).strip().lower())
            if idx is not None and idx not in axes:
                axes.append(idx)
        return tuple(axes)

    def _symmetrize(self, arr: np.ndarray, active_mask: Optional[np.ndarray] = None) -> np.ndarray:
        """Mirror-symmetrize a 1D element field across configured symmetry axes over active elements."""
        axes = self._sym_axes()
        if not axes:
            return arr
        out = arr.reshape(self.shape).copy()
        act = (~self.p.void if active_mask is None else active_mask).reshape(self.shape)
        for ax in axes:
            act_flip = np.flip(act, axis=ax)
            both = act & act_flip
            out_flip = np.flip(out, axis=ax)
            out = np.where(both, 0.5 * (out + out_flip), out)
        return out.ravel()

    def physical(self, x: np.ndarray, beta: float):
        xt = self.filt(x)
        xp, dH = self.project(xt, beta)
        xp[self.p.solid] = 1.0
        xp[self.p.void] = 0.0
        dH[self.p.solid | self.p.void] = 0.0
        return xp, dH

    # ---------------- linear solve ----------------
    def _setup_amg(self, K: sp.csr_matrix) -> None:
        if self.nfree < 24:
            self.ml = None
            return
        try:
            import pyamg

            B = self.rbm if (self.rbm is not None and self.rbm.shape == (self.nfree, 6)) else None
            try:
                self.ml = pyamg.smoothed_aggregation_solver(K, B=B, max_coarse=50, coarse_solver="splu")
            except Exception:
                self.ml = pyamg.smoothed_aggregation_solver(K, B=B, max_coarse=15)
        except Exception:
            self.ml = None

    def _jacobi_preconditioner(self, K: sp.csr_matrix) -> LinearOperator:
        inv_diag = 1.0 / np.maximum(K.diagonal(), 1e-12)
        return LinearOperator((self.nfree, self.nfree), matvec=inv_diag.__mul__, dtype=float)

    def solve(
        self,
        K: sp.csr_matrix,
        f: np.ndarray,
        x0: Optional[np.ndarray],
        rtol: float,
        maxiter: int = 110,
    ) -> np.ndarray:
        if self.nfree == 0:
            self._last_cg = 0
            return np.zeros(0, dtype=float)
        if float(np.linalg.norm(f)) < 1e-30:
            self._last_cg = 0
            return np.zeros_like(f, dtype=float)

        iters = [0]

        def _cb(_xk: np.ndarray) -> None:
            iters[0] += 1

        try:
            M = self.ml.aspreconditioner(cycle="V") if self.ml is not None else self._jacobi_preconditioner(K)
        except Exception:
            self.ml = None
            M = self._jacobi_preconditioner(K)

        u, info = cg(K, f, x0=x0, rtol=rtol, maxiter=maxiter, M=M, callback=_cb)

        if info != 0 or not np.all(np.isfinite(u)):
            # Refresh AMG (or build if missing) and retry with higher maxiter before direct fallback
            self._setup_amg(K)
            try:
                M2 = self.ml.aspreconditioner(cycle="V") if self.ml is not None else self._jacobi_preconditioner(K)
            except Exception:
                self.ml = None
                M2 = self._jacobi_preconditioner(K)
            x_init = u if np.all(np.isfinite(u)) else x0
            u, info = cg(K, f, x0=x_init, rtol=rtol, maxiter=max(maxiter * 3, 350), M=M2, callback=_cb)

        if (info != 0 or not np.all(np.isfinite(u))) and self.nfree <= 25_000:
            try:
                u_direct = np.asarray(spsolve(K, f), dtype=float)
                if np.all(np.isfinite(u_direct)):
                    u = u_direct
            except Exception:
                pass

        self._last_cg = int(iters[0])
        self.cg_iters_total += int(iters[0])
        return u

    def gravity_force(self, xphys: np.ndarray) -> np.ndarray:
        F = np.zeros(self.ndof)
        if not np.any(self.g):
            return F
        w = self.m_full * xphys / 8.0  # kg per node
        for d in range(3):
            if self.g[d] != 0.0:
                np.add.at(F, 3 * self.enodes.ravel() + d, np.repeat(w * self.g[d], 8))
        return F

    # ---------------- main loop ----------------
    def run(self) -> FEMResult:
        p = self.p
        t0 = time.perf_counter()
        design = p.design
        rng = np.random.default_rng(int(getattr(p, "random_seed", 42)))
        if getattr(p, "initial_x", None) is not None and len(p.initial_x) == p.nel:
            x = np.clip(np.asarray(p.initial_x, dtype=float).copy(), 0.01, 1.0)
        else:
            x = np.full(p.nel, p.volfrac, dtype=float)
        perturb_s = max(0.0, float(getattr(p, "perturbation_strength", 0.0)))
        dropout_r = max(0.0, min(0.45, float(getattr(p, "spatial_dropout_rate", 0.0))))
        warmup_ratio = max(0.10, min(0.75, float(getattr(p, "perturbation_warmup_ratio", 0.35))))
        if perturb_s > 1e-4 and p.max_iter >= 6 and np.any(design):
            raw_init = gaussian_filter(rng.standard_normal(self.shape), sigma=max(0.8, float(p.rmin) * 0.8)).ravel()
            d_vals = raw_init[design]
            d_std = float(np.std(d_vals))
            if d_std > 1e-8:
                z_norm = (raw_init - float(np.mean(d_vals))) / d_std
                target_mean = float(np.mean(x[design]))
                x[design] = np.clip(x[design] + 0.18 * perturb_s * float(p.volfrac) * z_norm[design], 0.02, 0.98)
                cur_mean = float(np.mean(x[design]))
                if cur_mean > 1e-6:
                    x[design] = np.clip(x[design] * (target_mean / cur_mean), 0.02, 0.98)
        x[p.solid] = 1.0
        x[p.void] = 0.0
        sym_axes = self._sym_axes()
        if sym_axes:
            x = self._symmetrize(x, active_mask=design)
            x[p.solid] = 1.0
            x[p.void] = 0.0
        warmup_iters = (
            max(2, min(p.max_iter - 4, int(round(p.max_iter * warmup_ratio))))
            if (perturb_s > 1e-4 and p.max_iter >= 8)
            else 0
        )
        beta_every = max(2, p.max_iter // 4) if p.max_iter < 12 else max(3, p.max_iter // 4)
        beta, beta_max = 1.0, 8.0
        u_prev = [None] * len(p.load_cases)
        u_prev_full: List[Optional[np.ndarray]] = [None] * len(p.load_cases)
        hist_c: List[float] = []
        hist_v: List[float] = []
        E0 = float(p.E) * max(0.08, float(p.E_eff_ratio))
        E_stress = E0 * max(0.50, float(p.stress_k_factor))
        emin = self.E_MIN_RATIO
        dp_ratio = max(1.0, float(getattr(p, "compressive_strength_ratio", 1.0)))
        capture_frames = bool(getattr(p, "capture_growth_frames", True))
        raw_frames: List[Dict[str, Any]] = []
        g_pattern = np.tile(self.g, 8)  # (24,)
        it = 0
        sigma_design = (
            float(p.stress_limit_mpa)
            if p.stress_limit_mpa is not None
            else max(0.3, float(p.allowable_stress_mpa) / max(1.0, float(p.target_safety_factor)))
        )
        active_volfrac = float(p.volfrac)
        min_adaptive_vf = min(0.14, float(p.volfrac))
        stress_active_flag = False
        peak_stress_ratio_run = 0.0

        auto_supreme_weights = {
            "stress_constrained": 0.38,
            "bone_remodeling": 0.24,
            "sko_tree": 0.24,
            "simp": 0.14,
        }
        valid_single = {"simp", "stress_constrained", "bone_remodeling", "sko_tree"}
        if p.method == "auto_supreme":
            method_weights = dict(auto_supreme_weights)
        elif p.method == "hybrid_mix" or len(p.methods_mix) > 1:
            valid_mix = [m for m in p.methods_mix if m in valid_single]
            if not valid_mix:
                method_weights = dict(auto_supreme_weights)
            elif len(valid_mix) == 1:
                method_weights = {valid_mix[0]: 1.0}
            else:
                w = 1.0 / len(valid_mix)
                method_weights = {m: w for m in valid_mix}
        else:
            method_weights = {p.method if p.method in valid_single else "simp": 1.0}
        is_multi_method = len(method_weights) > 1

        if design.sum() > 0:
            for it in range(1, p.max_iter + 1):
                if getattr(p, "cancel_event", None) is not None and p.cancel_event.is_set():
                    raise RuntimeError("Obliczenia MES zostały anulowane przez użytkownika.")
                if sym_axes:
                    x = self._symmetrize(x, active_mask=design)
                    x[p.solid] = 1.0
                    x[p.void] = 0.0
                xphys, dH = self.physical(x, beta)
                f, df = self.interp(xphys, p.penal)
                Ee = E0 * (emin + (1.0 - emin) * f) * p.h_real
                Fg = self.gravity_force(xphys)

                c_tot = 0.0
                dc = np.zeros(p.nel)
                stim_wolff = np.zeros(p.nel)
                stim_sko = np.zeros(p.nel)
                vm_iter = np.zeros(p.nel)
                need_vm = (
                    ("sko_tree" in method_weights)
                    or ("stress_constrained" in method_weights)
                    or p.target_safety_factor > 1.05
                    or it >= 2
                )

                solved_v2 = False
                if self._engine_fem_used == "v2":
                    try:
                        if self.nfree < 24:
                            raise RuntimeError("too few free DOFs for MG")
                        from .matrix_free_fem import Hex8Operator

                        op_v2 = Hex8Operator.from_problem(
                            p, xphys.reshape(self.shape), use_numba=True, parallel=False
                        )
                        u_list_v2: List[np.ndarray] = []
                        cg_sum_v2 = 0
                        last_cg_v2 = 0
                        for li, Fext in enumerate(p.load_cases):
                            F = Fext + Fg
                            mg_res = op_v2.solve(
                                F, rtol=2e-3, maxiter=240, x0=u_prev_full[li], preconditioner="mg"
                            )
                            if not np.all(np.isfinite(mg_res.u)):
                                raise RuntimeError("non-finite displacement from MG solver")
                            u_list_v2.append(mg_res.u)
                            last_cg_v2 = int(mg_res.iterations)
                            cg_sum_v2 += last_cg_v2
                        for li, u in enumerate(u_list_v2):
                            u_prev_full[li] = u
                            u_prev[li] = u[self.free]
                        self._last_cg = last_cg_v2
                        self.cg_iters_total += cg_sum_v2
                        u_iter_list = u_list_v2
                        solved_v2 = True
                    except Exception as exc:
                        if "anulowane" in str(exc).lower():
                            raise
                        self._fallback_to_classic(f"MES MG: {type(exc).__name__}: {exc}")

                if not solved_v2:
                    self._ensure_classic_csr()
                    K = self.assemble(Ee)
                    if self.ml is None or (it % 5 == 1) or getattr(self, "_last_cg", 0) > 40:
                        self._setup_amg(K)
                    u_iter_list = []
                    for li, Fext in enumerate(p.load_cases):
                        F = Fext + Fg
                        uf = self.solve(K, F[self.free], u_prev[li], rtol=2e-3)
                        u_prev[li] = uf
                        u = np.zeros(self.ndof)
                        u[self.free] = uf
                        u_prev_full[li] = u
                        u_iter_list.append(u)

                for li, Fext in enumerate(p.load_cases):
                    F = Fext + Fg
                    u = u_iter_list[li]
                    ue = u[self.edof]
                    ce = np.einsum("ij,jk,ik->i", ue, self.KE, ue)
                    c_tot += float(F @ u)
                    dc += -E0 * (1.0 - emin) * df * p.h_real * ce
                    if np.any(self.g):
                        dc += 2.0 * self.m_full / 8.0 * (ue @ g_pattern)
                    if need_vm or ("bone_remodeling" in method_weights):
                        if need_vm:
                            sig_c = (ue @ self.B0.T) @ self.D.T
                            vm_c = von_mises(sig_c)
                            vm_g0 = von_mises((ue @ self.B_gauss[0].T) @ self.D.T)
                            vm_g7 = von_mises((ue @ self.B_gauss[7].T) @ self.D.T)
                            vm_elem = np.maximum(vm_c, 0.78 * np.maximum(vm_g0, vm_g7))
                            if dp_ratio > 1.05:
                                # Drucker-Prager asymmetric compression tolerance: attenuate effective stress stimulus when I1 < 0
                                i1 = sig_c[:, 0] + sig_c[:, 1] + sig_c[:, 2]
                                sigma_dp = ((dp_ratio - 1.0) / (2.0 * dp_ratio)) * i1 + (
                                    (dp_ratio + 1.0) / (2.0 * dp_ratio)
                                ) * vm_c
                                dp_scale = np.where(
                                    i1 < 0.0,
                                    np.clip(sigma_dp / np.maximum(vm_c, 1e-12), 1.0 / dp_ratio, 1.0),
                                    1.0,
                                )
                                vm_elem = vm_elem * dp_scale
                            vm_solid = vm_elem * E_stress / p.h_real
                            vm_qp = vm_solid * np.power(np.maximum(xphys, 0.05), 0.5)
                            vm_iter = np.maximum(vm_iter, vm_qp)
                        if "bone_remodeling" in method_weights:
                            stim_wolff += 0.5 * Ee * ce / np.maximum(xphys, 1e-3)
                        if "sko_tree" in method_weights:
                            vm_sko = vm_elem * E_stress * f / p.h_real
                            stim_sko = np.maximum(stim_sko, vm_sko)

                hist_c.append(c_tot)
                hist_v.append(float(xphys[design].mean()))

                # Neural-inspired early exploration: cosine-annealed SGLD sensitivity noise + Spatial Dropout
                if warmup_iters > 0 and it <= warmup_iters and np.any(design):
                    temp = perturb_s * 0.5 * (1.0 + math.cos(math.pi * (it - 1) / max(1, warmup_iters)))
                    g3 = gaussian_filter(rng.standard_normal(self.shape), sigma=max(0.75, float(p.rmin) * 0.65)).ravel()
                    if sym_axes:
                        g3 = self._symmetrize(g3, active_mask=design)
                    g_std = float(np.std(g3[design])) + 1e-8
                    g_norm = (g3 - float(np.mean(g3[design]))) / g_std
                    mult = np.ones(p.nel, dtype=float)
                    mult[design] = np.exp(np.clip(temp * 0.42 * g_norm[design], -0.85, 0.85))
                    if dropout_r > 1e-3 and it <= max(2, warmup_iters // 2 + 1):
                        d3 = gaussian_filter(rng.standard_normal(self.shape), sigma=max(1.1, float(p.rmin) * 0.9)).ravel()
                        if sym_axes:
                            d3 = self._symmetrize(d3, active_mask=design)
                        q_drop = float(np.quantile(d3[design], dropout_r))
                        drop_mask = design & (d3 <= q_drop)
                        mult[drop_mask] *= 0.35
                    dc = dc * mult
                    stim_wolff = stim_wolff * mult
                    stim_sko = stim_sko * mult

                if sym_axes:
                    dc = self._symmetrize(dc, active_mask=design)
                    stim_wolff = self._symmetrize(stim_wolff, active_mask=design)
                    stim_sko = self._symmetrize(stim_sko, active_mask=design)

                # Evaluate current 96th-percentile solid stress vs design ceiling (allowable / target SF)
                s_smooth = np.zeros(p.nel)
                if need_vm:
                    if sym_axes:
                        vm_iter = self._symmetrize(vm_iter, active_mask=(~p.void))
                    s_ratio = vm_iter / max(sigma_design, 0.25)
                    s_smooth = gaussian_filter(s_ratio.reshape(self.shape), sigma=0.7).ravel()
                    if sym_axes:
                        s_smooth = self._symmetrize(s_smooth, active_mask=(~p.void))
                    act_s = design | p.solid
                    if np.any(act_s):
                        peak_stress_ratio_run = max(peak_stress_ratio_run, float(np.max(s_ratio[act_s])))
                    if it >= 3:
                        solid_m = (xphys > 0.45) & (design | p.solid)
                        vm_p96 = float(np.percentile(vm_iter[solid_m], 96)) if np.any(solid_m) else 0.0
                        if vm_p96 > sigma_design * 1.03:
                            excess = min(2.5, vm_p96 / max(sigma_design, 0.25) - 1.0)
                            step_up = min(0.06, 0.02 + 0.025 * excess)
                            active_volfrac = min(0.84, active_volfrac + step_up)
                            stress_active_flag = True
                        elif ("stress_constrained" in method_weights) and it >= 5 and vm_p96 < sigma_design * 0.58 and p.target_safety_factor <= 2.2:
                            active_volfrac = max(max(min_adaptive_vf, p.volfrac * 0.70), active_volfrac - 0.015)
                            stress_active_flag = True

                if need_vm and np.any(design):
                    s_des = s_smooth[design]
                    if ("stress_constrained" in method_weights) and np.any(s_des > 0.35):
                        stress_active_flag = True
                    elif ("simp" in method_weights) and np.any(s_des > 0.70):
                        stress_active_flag = True
                    elif (("bone_remodeling" in method_weights) or ("sko_tree" in method_weights)) and p.target_safety_factor > 1.2 and np.any(s_des > 0.65):
                        stress_active_flag = True
                    elif is_multi_method and np.any(s_des > 0.85):
                        stress_active_flag = True

                if not is_multi_method:
                    single_m = next(iter(method_weights))
                    if single_m == "stress_constrained":
                        stress_boost = 1.0 + 3.2 * np.power(np.clip(s_smooth - 0.35, 0.0, 3.0), 1.65)
                        sens = self.filt_T(dc * stress_boost * dH)
                        x_new = self._oc(x, sens, beta, target_volfrac=active_volfrac)
                    elif single_m == "simp":
                        stress_boost = 1.0 + 1.1 * np.clip(s_smooth - 0.70, 0.0, 2.5) if need_vm else 1.0
                        sens = self.filt_T(dc * stress_boost * dH)
                        x_new = self._oc(x, sens, beta, target_volfrac=active_volfrac)
                    else:
                        lazy = 0.08 if single_m == "bone_remodeling" else 0.0
                        stim_cur = stim_wolff if single_m == "bone_remodeling" else stim_sko
                        if need_vm and p.target_safety_factor > 1.2:
                            stim_cur = stim_cur * (1.0 + 0.85 * np.clip(s_smooth - 0.65, 0.0, 2.0))
                        s3 = gaussian_filter(stim_cur.reshape(self.shape), sigma=0.7).ravel()
                        x_new = self._remodel(x, s3, beta, lazy, target_volfrac=active_volfrac)
                else:
                    candidates: Dict[str, np.ndarray] = {}
                    for m_name in method_weights:
                        if m_name == "stress_constrained":
                            sb = 1.0 + 3.2 * np.power(np.clip(s_smooth - 0.35, 0.0, 3.0), 1.65)
                            candidates[m_name] = self._oc(x, self.filt_T(dc * sb * dH), beta, target_volfrac=active_volfrac)
                        elif m_name == "simp":
                            sb = 1.0 + 1.1 * np.clip(s_smooth - 0.70, 0.0, 2.5) if need_vm else 1.0
                            candidates[m_name] = self._oc(x, self.filt_T(dc * sb * dH), beta, target_volfrac=active_volfrac)
                        elif m_name == "bone_remodeling":
                            st_w = stim_wolff * (1.0 + 0.85 * np.clip(s_smooth - 0.65, 0.0, 2.0)) if (need_vm and p.target_safety_factor > 1.2) else stim_wolff
                            s3_w = gaussian_filter(st_w.reshape(self.shape), sigma=0.7).ravel()
                            candidates[m_name] = self._remodel(x, s3_w, beta, 0.08, target_volfrac=active_volfrac)
                        elif m_name == "sko_tree":
                            st_s = stim_sko * (1.0 + 0.85 * np.clip(s_smooth - 0.65, 0.0, 2.0)) if (need_vm and p.target_safety_factor > 1.2) else stim_sko
                            s3_s = gaussian_filter(st_s.reshape(self.shape), sigma=0.7).ravel()
                            candidates[m_name] = self._remodel(x, s3_s, beta, 0.0, target_volfrac=active_volfrac)

                    x_blend = np.zeros(p.nel, dtype=float)
                    for m_name, w in method_weights.items():
                        x_blend += w * candidates[m_name]

                    stress_ref = candidates.get("stress_constrained", candidates.get("sko_tree", x_blend))
                    hot_w = np.clip((s_smooth - 0.85) * 1.4, 0.0, 0.65)
                    x_new = np.clip(x_blend * (1.0 - hot_w) + np.maximum(x_blend, stress_ref) * hot_w, 0.0, 1.0)
                    x_new[p.solid] = 1.0
                    x_new[p.void] = 0.0

                if sym_axes:
                    x_new = self._symmetrize(x_new, active_mask=design)
                    x_new[p.solid] = 1.0
                    x_new[p.void] = 0.0

                change = float(np.abs(x_new - x)[design].max())
                x = x_new

                if it % beta_every == 0 and beta < beta_max:
                    beta *= 2.0

                info = {
                    "iter": it,
                    "max_iter": p.max_iter,
                    "compliance": c_tot,
                    "volume": hist_v[-1],
                    "change": change,
                    "beta": beta,
                    "cg_iters": getattr(self, "_last_cg", 0),
                    "elapsed": time.perf_counter() - t0,
                }
                preview = xphys.copy() if (self.preview_every and it % self.preview_every == 0) else None
                if capture_frames:
                    raw_frames.append(
                        {
                            "iteration": int(it),
                            "beta": float(beta),
                            "compliance": float(c_tot),
                            "volfrac": float(hist_v[-1]),
                            "xphys": xphys.astype(np.float32).copy(),
                        }
                    )
                if self.progress:
                    self.progress(info, preview)
                if beta >= beta_max and change < 0.01 and it > max(15, warmup_iters):
                    break

        # ---------- final analysis on the final physical design ----------
        xphys, _ = self.physical(x, beta)
        f, _ = self.interp(xphys, p.penal)
        Ee = E0 * (emin + (1.0 - emin) * f) * p.h_real
        Fg = self.gravity_force(xphys)
        solid_e = xphys > 0.5
        solid_nodes = np.unique(self.enodes[solid_e].ravel()) if solid_e.any() else np.arange(p.nnodes)
        fn = np.unique(p.fixed_nodes)
        vm_worst = np.zeros(p.nel)
        disp: List[float] = []
        reactions_per_case: List[np.ndarray] = []
        c_final = 0.0
        u_worst: Optional[np.ndarray] = None
        best_disp = -1.0
        K_final: Optional[sp.csr_matrix] = None
        op_final = None

        final_solved_v2 = False
        if self._engine_fem_used == "v2":
            try:
                if self.nfree < 24:
                    raise RuntimeError("too few free DOFs for MG")
                from .matrix_free_fem import Hex8Operator, reaction_forces

                op_final = Hex8Operator.from_problem(
                    p, xphys.reshape(self.shape), use_numba=True, parallel=False
                )
                u_final_list: List[np.ndarray] = []
                r_final_list: List[np.ndarray] = []
                cg_sum_final = 0
                for li, Fext in enumerate(p.load_cases):
                    F = Fext + Fg
                    mg_res = op_final.solve(
                        F, rtol=1e-4, maxiter=350, x0=u_prev_full[li], preconditioner="mg"
                    )
                    if not np.all(np.isfinite(mg_res.u)):
                        raise RuntimeError("non-finite displacement from MG final solve")
                    u_final_list.append(mg_res.u)
                    r_final_list.append(reaction_forces(op_final, mg_res.u, F))
                    cg_sum_final += int(mg_res.iterations)
                self.cg_iters_total += cg_sum_final
                for li, Fext in enumerate(p.load_cases):
                    F = Fext + Fg
                    u = u_final_list[li]
                    c_final += float(F @ u)
                    reactions_per_case.append(r_final_list[li])
                    ue = u[self.edof]
                    vm_cent = von_mises((ue @ self.B0.T) @ self.D.T)
                    vm_gauss_peak = np.max(
                        np.stack([von_mises((ue @ bg.T) @ self.D.T) for bg in self.B_gauss], axis=0),
                        axis=0,
                    )
                    vm = (0.75 * vm_gauss_peak + 0.25 * vm_cent) * E_stress / p.h_real
                    vm[~solid_e] = 0.0
                    vm_worst = np.maximum(vm_worst, vm)
                    un = np.linalg.norm(u.reshape(-1, 3)[solid_nodes], axis=1)
                    case_disp = float(un.max()) if len(un) else 0.0
                    disp.append(case_disp)
                    if u_worst is None or case_disp > best_disp:
                        best_disp = case_disp
                        u_worst = u
                final_solved_v2 = True
            except Exception as exc:
                op_final = None
                vm_worst = np.zeros(p.nel)
                disp = []
                reactions_per_case = []
                c_final = 0.0
                u_worst = None
                best_disp = -1.0
                self._fallback_to_classic(f"MES MG (final): {type(exc).__name__}: {exc}")

        if not final_solved_v2:
            self._ensure_classic_csr()
            K_final = self.assemble(Ee)
            self._setup_amg(K_final)
            for li, Fext in enumerate(p.load_cases):
                F = Fext + Fg
                uf = self.solve(K_final, F[self.free], u_prev[li], rtol=1e-4, maxiter=240)
                u = np.zeros(self.ndof)
                u[self.free] = uf
                c_final += float(F @ u)
                ue = u[self.edof]
                fe = Ee[:, None] * (ue @ self.KE)
                F_int = np.zeros(self.ndof, dtype=float)
                np.add.at(F_int, self.edof.ravel(), fe.ravel())
                R_fixed_flat = np.zeros(self.ndof, dtype=float)
                R_fixed_flat[self.fixed_mask] = (F_int - F)[self.fixed_mask]
                reactions_per_case.append(R_fixed_flat.reshape(-1, 3))

                vm_cent = von_mises((ue @ self.B0.T) @ self.D.T)
                vm_gauss_peak = np.max(
                    np.stack([von_mises((ue @ bg.T) @ self.D.T) for bg in self.B_gauss], axis=0),
                    axis=0,
                )
                vm = (0.75 * vm_gauss_peak + 0.25 * vm_cent) * E_stress / p.h_real  # micro-strut/fiber stress in solid material
                vm[~solid_e] = 0.0
                vm_worst = np.maximum(vm_worst, vm)
                un = np.linalg.norm(u.reshape(-1, 3)[solid_nodes], axis=1)
                case_disp = float(un.max()) if len(un) else 0.0
                disp.append(case_disp)
                if u_worst is None or case_disp > best_disp:
                    best_disp = case_disp
                    u_worst = u

        worst_case_idx = int(np.argmax(disp)) if disp else 0
        nodal_reactions = reactions_per_case[worst_case_idx] if reactions_per_case else None

        principal_sigmas, principal_dirs = self._compute_principal_stresses(u_worst, xphys, E_stress)
        first_eigenfreq_hz, buckling_load_factor, stability_ok = self._compute_stability_stats(
            xphys, K_final, u_worst, E0, principal_sigmas, op_v2=op_final
        )
        non_void = ~p.void
        final_vf = float(xphys[design].mean()) if np.any(design) else (float(xphys[non_void].mean()) if np.any(non_void) else float(xphys.mean()))
        total_vf = float(xphys[non_void].mean()) if np.any(non_void) else float(xphys.mean())
        solid_frac = float(p.solid[non_void].mean()) if np.any(non_void) else 0.0
        final_stress_mask = solid_e & non_void
        if not np.any(final_stress_mask):
            final_stress_mask = non_void
        final_peak_vm = float(np.max(vm_worst[final_stress_mask])) if np.any(final_stress_mask) else 0.0
        peak_stress_ratio = max(peak_stress_ratio_run, final_peak_vm / max(sigma_design, 0.25))
        growth_frames = (
            self._select_growth_keyframes(raw_frames, it, beta, c_final, final_vf, xphys)
            if capture_frames
            else []
        )

        return FEMResult(
            xphys=xphys,
            compliance_history=hist_c,
            volume_history=hist_v,
            iterations=it,
            vm_stress=vm_worst,
            max_disp_mm=max(disp) if disp else 0.0,
            disp_per_case=disp,
            compliance=c_final,
            time_s=time.perf_counter() - t0,
            nodal_reactions=nodal_reactions,
            reactions_per_case=reactions_per_case,
            principal_dirs=principal_dirs,
            principal_sigmas=principal_sigmas,
            growth_frames=growth_frames,
            stress_constraint_active=bool(stress_active_flag),
            peak_stress_ratio=round(float(peak_stress_ratio), 4),
            solver_stats={
                "setup_s": round(self.setup_time, 2),
                "dofs": int(self.nfree),
                "nnz": int(self.nnz) if self._csr_ready else 0,
                "engine_requested": self.engine_requested,
                "engine_fem_used": self._engine_fem_used,
                "engine_fem_fallback_reason": self._engine_fem_fallback_reason,
                "cg_iters_total": int(self.cg_iters_total),
                "beta_final": round(float(beta), 2),
                "adaptive_volfrac": round(active_volfrac, 3),
                "volume_fraction_target": round(float(p.volfrac), 4),
                "volume_fraction_design_achieved": round(final_vf, 4),
                "volume_fraction_total_achieved": round(total_vf, 4),
                "passive_solid_fraction": round(solid_frac, 4),
                "stress_constraint_active": bool(stress_active_flag),
                "peak_stress_ratio": round(float(peak_stress_ratio), 4),
                "symmetry": list(getattr(p, "symmetry", ()) or ()),
                "target_sigma_mpa": round(sigma_design, 2),
                "structural_label": p.structural_label,
                "E_eff_ratio": round(float(p.E_eff_ratio), 3),
                "stress_k_factor": round(float(p.stress_k_factor), 3),
                "aniso_axes": [round(float(v), 3) for v in p.aniso_axes],
                "perturbation_strength": round(perturb_s, 3),
                "warmup_iters": int(warmup_iters),
                "spatial_dropout_rate": round(dropout_r, 3),
                "random_seed": int(getattr(p, "random_seed", 42)),
                "first_eigenfreq_hz": first_eigenfreq_hz,
                "buckling_load_factor": buckling_load_factor,
                "stability_ok": stability_ok,
            },
        )

    def _compute_principal_stresses(
        self,
        u_worst: Optional[np.ndarray],
        xphys: np.ndarray,
        E_stress: float,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Compute centroidal Cauchy stress eigenvalues (sigma1 >= sigma2 >= sigma3) and dominant directions."""
        p = self.p
        principal_sigmas = np.zeros((p.nel, 3), dtype=np.float32)
        principal_dirs = np.zeros((p.nel, 3), dtype=np.float32)
        if u_worst is None or p.nel <= 0:
            return principal_sigmas, principal_dirs

        ue_w = u_worst[self.edof]
        sig6 = ((ue_w @ self.B0.T) @ self.D.T) * (E_stress / p.h_real)
        T = np.zeros((p.nel, 3, 3), dtype=np.float64)
        T[:, 0, 0] = sig6[:, 0]
        T[:, 1, 1] = sig6[:, 1]
        T[:, 2, 2] = sig6[:, 2]
        T[:, 0, 1] = T[:, 1, 0] = sig6[:, 3]
        T[:, 1, 2] = T[:, 2, 1] = sig6[:, 4]
        T[:, 0, 2] = T[:, 2, 0] = sig6[:, 5]

        evals, evecs = np.linalg.eigh(T)
        evals_desc = evals[:, ::-1]
        evecs_desc = evecs[:, :, ::-1]
        use_s1 = np.abs(evals_desc[:, 0]) >= np.abs(evals_desc[:, 2])
        dom_dirs = np.where(use_s1[:, None], evecs_desc[:, :, 0], evecs_desc[:, :, 2])
        norms = np.linalg.norm(dom_dirs, axis=1, keepdims=True)
        dom_dirs = np.where(norms > 1e-12, dom_dirs / np.maximum(norms, 1e-12), 0.0)

        inactive = xphys <= 0.1
        evals_desc[inactive] = 0.0
        dom_dirs[inactive] = 0.0
        return evals_desc.astype(np.float32), dom_dirs.astype(np.float32)

    def _compute_stability_stats(
        self,
        xphys: np.ndarray,
        K: Optional[sp.csr_matrix],
        u_worst: Optional[np.ndarray],
        E0: float,
        principal_sigmas: np.ndarray,
        op_v2: Optional[Any] = None,
    ) -> Tuple[float, float, bool]:
        """Compute first Rayleigh eigenfrequency [Hz] and linearized Euler buckling load factor."""
        p = self.p
        first_eigenfreq_hz = 0.0
        if u_worst is not None and self.nfree > 0:
            m_elem = self.m_full * np.clip(xphys, 1e-4, 1.0)
            m_node = np.zeros(p.nnodes, dtype=np.float64)
            np.add.at(m_node, self.enodes.ravel(), np.repeat(m_elem / 8.0, 8))
            u_sq_node = np.sum(u_worst.reshape(-1, 3) ** 2, axis=1)
            uMu = float(np.sum(m_node * u_sq_node))
            if op_v2 is not None and K is None:
                uKu = float(u_worst @ op_v2.matvec(u_worst))
            elif K is not None:
                uf_w = u_worst[self.free]
                uKu = float(uf_w @ (K @ uf_w))
            else:
                uKu = 0.0
            if uMu > 1e-24 and uKu > 0.0:
                omega2 = 1000.0 * uKu / uMu  # K in N/mm, u in mm, M in kg -> 1000 rad^2/s^2
                first_eigenfreq_hz = round(float(math.sqrt(omega2) / (2.0 * math.pi)), 2)

        act_e = xphys > 0.35
        if not np.any(act_e):
            act_e = xphys > 0.1
        buckling_load_factor = 50.0
        if np.any(act_e) and p.nel > 0:
            I, J, K_idx = np.meshgrid(np.arange(p.nx), np.arange(p.ny), np.arange(p.nz), indexing="ij")
            pts = np.stack(
                [
                    (I.ravel()[act_e] + 0.5) * p.h_real,
                    (J.ravel()[act_e] + 0.5) * p.h_real,
                    (K_idx.ravel()[act_e] + 0.5) * p.h_real,
                ],
                axis=1,
            )
            if len(pts) >= 2:
                cov = np.cov(pts, rowvar=False)
                cov_evals = np.sort(np.maximum(np.linalg.eigvalsh(cov), 0.0))
                r_min_sq = max(float(cov_evals[0]), (p.h_real ** 2) / 12.0)
                l_span_sq = max(12.0 * float(cov_evals[2]), p.h_real ** 2)
            else:
                r_min_sq = (p.h_real ** 2) / 12.0
                l_span_sq = p.h_real ** 2

            sigma_euler = (math.pi ** 2) * E0 * r_min_sq / max(l_span_sq, 1e-9)
            comp_stresses = np.maximum(-principal_sigmas[act_e, 2], 0.0)
            comp_p95 = float(np.percentile(comp_stresses, 95))
            if comp_p95 >= 1e-6:
                buckling_load_factor = round(float(np.clip(sigma_euler / comp_p95, 0.1, 50.0)), 2)

        stability_ok = bool(buckling_load_factor >= 1.25)
        return first_eigenfreq_hz, buckling_load_factor, stability_ok

    @staticmethod
    def _select_growth_keyframes(
        raw_frames: List[Dict[str, Any]],
        final_it: int,
        final_beta: float,
        final_c: float,
        final_vf: float,
        final_xphys: np.ndarray,
    ) -> List[Dict[str, Any]]:
        """Downsample captured iteration snapshots to at most 5 evenly spaced keyframes ending at 100%."""
        final_entry = {
            "progress_pct": 100.0,
            "iteration": int(final_it),
            "beta": round(float(final_beta), 2),
            "compliance": float(final_c),
            "volfrac": float(final_vf),
            "xphys": final_xphys.astype(np.float32).copy(),
        }
        if not raw_frames:
            return [final_entry]

        frames = list(raw_frames)
        if frames[-1]["iteration"] == int(final_it):
            frames[-1] = final_entry
        else:
            frames.append(final_entry)

        if len(frames) > 5:
            pick_idx = np.unique(np.round(np.linspace(0, len(frames) - 1, 5)).astype(int))
            frames = [frames[int(idx)] for idx in pick_idx]

        denom = max(int(final_it), 1)
        out: List[Dict[str, Any]] = []
        for idx, fr in enumerate(frames):
            pct = 100.0 if idx == len(frames) - 1 else round(100.0 * float(fr["iteration"]) / denom, 1)
            out.append(
                {
                    "progress_pct": pct,
                    "iteration": int(fr["iteration"]),
                    "beta": round(float(fr["beta"]), 2),
                    "compliance": float(fr["compliance"]),
                    "volfrac": float(fr["volfrac"]),
                    "xphys": fr["xphys"],
                }
            )
        return out

    # ---------------- updates (volume constraint by bisection) ----------------
    def _bisect(self, make_x, beta: float, target_volfrac: Optional[float] = None) -> np.ndarray:
        p = self.p
        vf_goal = float(p.volfrac if target_volfrac is None else target_volfrac)
        has_sym = bool(self._sym_axes())

        def make_sym(lam: float) -> np.ndarray:
            xn = make_x(lam)
            if has_sym:
                xn = self._symmetrize(xn, active_mask=p.design)
                xn[p.solid] = 1.0
                xn[p.void] = 0.0
            return xn

        l1, l2 = 1e-5, 1e5
        xn = make_sym(np.sqrt(l1 * l2))
        for _ in range(16):
            lm = np.sqrt(l1 * l2)
            xn = make_sym(lm)
            xp, _ = self.project(xn, beta)
            if xp[p.design].mean() > vf_goal:
                l1 = lm
            else:
                l2 = lm
            if l2 / l1 < 1.002:
                break
        return xn

    def _oc(
        self, x: np.ndarray, dc: np.ndarray, beta: float, move: float = 0.15, target_volfrac: Optional[float] = None
    ) -> np.ndarray:
        p = self.p
        Bk = np.maximum(-dc, 1e-30)
        Bk = Bk / max(Bk[p.design].mean(), 1e-30)

        def make_x(lam):
            xn = np.clip(x * np.sqrt(Bk / lam), x - move, x + move)
            xn = np.clip(xn, 0.0, 1.0)
            xn[p.solid] = 1.0
            xn[p.void] = 0.0
            return xn

        return self._bisect(make_x, beta, target_volfrac=target_volfrac)

    def _remodel(
        self,
        x: np.ndarray,
        stim: np.ndarray,
        beta: float,
        lazy: float,
        move: float = 0.12,
        target_volfrac: Optional[float] = None,
    ):
        p = self.p
        S = stim / max(stim[p.design].mean(), 1e-30)
        logS = np.log(np.maximum(S, 1e-12))

        def make_x(ref):
            r = logS - np.log(ref)
            if lazy > 0:
                r = np.where(np.abs(r) < lazy, 0.0, r - np.sign(r) * lazy)
            xn = x + np.clip(0.35 * r, -move, move)
            xn = np.clip(xn, 0.0, 1.0)
            xn[p.solid] = 1.0
            xn[p.void] = 0.0
            return xn

        return self._bisect(make_x, beta, target_volfrac=target_volfrac)

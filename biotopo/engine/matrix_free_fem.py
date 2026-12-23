"""Opt-in structured Hex8 element-by-element operator, PCG and geometric multigrid.

All vectors use full C-order (nx+1, ny+1, nz+1, 3) numbering, flattened.
True in dof_mask means free. We apply P K P with the free-DOF projector P;
no assembled fine stiffness, element connectivity table or reduced index map.

D18 adds (all opt-in, D17 defaults unchanged):

* ``solve(..., preconditioner="block_jacobi" | "mg")``: nodal 3x3 block Jacobi
  or a geometric multigrid V-cycle (Chebyshev-Jacobi smoothing, exact
  element-wise Galerkin coarse operators, sparse direct coarsest solve).
* ``parallel=True``: race-free Numba EBE kernels (red/black x-slabs).
* ``gravity_load``/``load_vector``/``reaction_forces``: load assembly and support
  reactions with the same conventions as ``fem.TopologyOptimizer.run``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from itertools import product
from typing import Literal

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import LinearOperator, cg, splu

from .fem import CORNERS, FEMProblem, TopologyOptimizer, hex8_unit_matrices

try:
    from numba import njit, prange
except ImportError:
    njit = None
    prange = range

Preconditioner = Literal["jacobi", "block_jacobi", "mg"]
PRECONDITIONERS = ("jacobi", "block_jacobi", "mg")


def _ebe_loop(u, weights, ke_t, offsets):
    nx, ny, nz = weights.shape
    out = np.zeros_like(u)
    fe = np.empty(24)
    for i in range(nx):
        for j in range(ny):
            base = 3 * (i * (ny + 1) + j) * (nz + 1)
            for k in range(nz):
                origin = base + 3 * k
                fe.fill(0.0)
                for a in range(24):
                    ua = u[origin + offsets[a]]
                    for b in range(24):
                        fe[b] += ua * ke_t[a, b]
                for b in range(24):
                    out[origin + offsets[b]] += weights[i, j, k] * fe[b]
    return out


def _ebe_slabs(u, weights, ke_t, offsets):
    # Elements of x-slab i touch node planes i and i+1 only, so slabs of equal
    # parity never share an output node: two race-free parallel passes.
    nx, ny, nz = weights.shape
    out = np.zeros_like(u)
    for parity in range(2):
        for s in prange((nx - parity + 1) // 2):
            i = 2 * s + parity
            fe = np.empty(24)
            for j in range(ny):
                base = 3 * (i * (ny + 1) + j) * (nz + 1)
                for k in range(nz):
                    origin = base + 3 * k
                    fe.fill(0.0)
                    for a in range(24):
                        ua = u[origin + offsets[a]]
                        for b in range(24):
                            fe[b] += ua * ke_t[a, b]
                    w = weights[i, j, k]
                    for b in range(24):
                        out[origin + offsets[b]] += w * fe[b]
    return out


def _ebe_general_loop(u, kes, offsets):
    # Per-element 24x24 matrices (coarse multigrid levels), symmetric.
    nx, ny, nz = kes.shape[:3]
    out = np.zeros_like(u)
    fe = np.empty(24)
    for i in range(nx):
        for j in range(ny):
            base = 3 * (i * (ny + 1) + j) * (nz + 1)
            for k in range(nz):
                origin = base + 3 * k
                fe.fill(0.0)
                for a in range(24):
                    ua = u[origin + offsets[a]]
                    for b in range(24):
                        fe[b] += ua * kes[i, j, k, a, b]
                for b in range(24):
                    out[origin + offsets[b]] += fe[b]
    return out


def _ebe_general_slabs(u, kes, offsets):
    nx, ny, nz = kes.shape[:3]
    out = np.zeros_like(u)
    for parity in range(2):
        for s in prange((nx - parity + 1) // 2):
            i = 2 * s + parity
            fe = np.empty(24)
            for j in range(ny):
                base = 3 * (i * (ny + 1) + j) * (nz + 1)
                for k in range(nz):
                    origin = base + 3 * k
                    fe.fill(0.0)
                    for a in range(24):
                        ua = u[origin + offsets[a]]
                        for b in range(24):
                            fe[b] += ua * kes[i, j, k, a, b]
                    for b in range(24):
                        out[origin + offsets[b]] += fe[b]
    return out


if njit is not None:
    _ebe_jit = njit(_ebe_loop)
    _ebe_par_jit = njit(parallel=True)(_ebe_slabs)
    _ebe_general_jit = njit(_ebe_general_loop)
    _ebe_general_par_jit = njit(parallel=True)(_ebe_general_slabs)
else:
    _ebe_jit = _ebe_par_jit = _ebe_general_jit = _ebe_general_par_jit = None


def _corner_views(nodes, start, stop):
    for corner in CORNERS:
        yield nodes[tuple(slice(i + d, j + d) for i, j, d in zip(start, stop, corner))]


def _ebe_numpy(u, weights, ke_t):
    # One shifted node view per corner. Within each view the scatter is
    # one-to-one; sequential corner additions sum shared nodes without add.at.
    nodes = u.reshape(*(n + 1 for n in weights.shape), 3)
    out = np.zeros_like(nodes)
    tile = 32
    for start in product(*(range(0, n, tile) for n in weights.shape)):
        stop = tuple(min(i + tile, n) for i, n in zip(start, weights.shape))
        scale = weights[tuple(map(slice, start, stop))]
        ue = np.stack(list(_corner_views(nodes, start, stop)), axis=-2)
        fe = (ue.reshape(-1, 24) @ ke_t).reshape(ue.shape)
        fe *= scale[..., None, None]
        for c, target in enumerate(_corner_views(out, start, stop)):
            target += fe[..., c, :]
    return out.ravel()


def _ebe_general_numpy(u, kes):
    shape = kes.shape[:3]
    nodes = u.reshape(*(n + 1 for n in shape), 3)
    out = np.zeros_like(nodes)
    tile = 16
    for start in product(*(range(0, n, tile) for n in shape)):
        stop = tuple(min(i + tile, n) for i, n in zip(start, shape))
        k = kes[tuple(map(slice, start, stop))]
        ue = np.stack(list(_corner_views(nodes, start, stop)), axis=-2)
        fe = np.matmul(k.reshape(-1, 24, 24), ue.reshape(-1, 24, 1)).reshape(ue.shape)
        for c, target in enumerate(_corner_views(out, start, stop)):
            target += fe[..., c, :]
    return out.ravel()


def _node_offsets(shape):
    _, ny, nz = shape
    node_offsets = CORNERS @ np.array([(ny + 1) * (nz + 1), nz + 1, 1])
    return (3 * node_offsets[:, None] + np.arange(3)).ravel()


def _element_dofs(shape, nodal):
    """Gather a (nx+1, ny+1, nz+1, 3) nodal array into (nx, ny, nz, 24) element DOFs."""
    return np.concatenate(list(_corner_views(nodal, (0, 0, 0), shape)), axis=-1)


def _scatter_element_dofs(shape, values):
    """Sum (nx, ny, nz, 24) element values into a (nx+1, ny+1, nz+1, 3) nodal array."""
    out = np.zeros(tuple(n + 1 for n in shape) + (3,))
    for c, target in enumerate(_corner_views(out, (0, 0, 0), shape)):
        target += values[..., 3 * c:3 * c + 3]
    return out


@dataclass(frozen=True)
class PCGResult:
    u: np.ndarray
    compliance: float
    iterations: int
    relative_residual: float
    preconditioner: str = "jacobi"
    setup_seconds: float = 0.0


class Hex8Operator:
    """Reuse interpolated element weights and KE over several loads/iterations.

    ``ke`` is the full-density element matrix including E0*h_real. Density
    interpolation and the residual stiffness floor are applied here, once.
    ``parallel=True`` selects the race-free multithreaded Numba kernels
    (thread count follows ``NUMBA_NUM_THREADS``); default stays serial.
    """

    MAX_RESTARTS = 2

    def __init__(self, xphys_3d, ke, dof_mask, *, penal=3.0, use_numba=True, parallel=False):
        x = np.asarray(xphys_3d, dtype=float, order="C")
        if x.ndim != 3 or min(x.shape) < 1 or not np.isfinite(x).all() or x.min() < 0 or x.max() > 1:
            raise ValueError("expected a non-empty 3D physical density in [0, 1]")
        if not np.isfinite(penal) or penal <= 0:
            raise ValueError("penal must be positive")
        self.ke_t = np.array(ke, dtype=float).T.copy()
        if self.ke_t.shape != (24, 24) or not np.isfinite(self.ke_t).all():
            raise ValueError("expected a finite 24x24 element matrix")
        self.ndof = 3 * int(np.prod(np.array(x.shape) + 1))
        self.free = np.array(dof_mask, copy=True)
        if self.free.dtype != bool or self.free.shape != (self.ndof,):
            raise ValueError("expected a flat boolean free DOF mask")
        # Mirror TopologyOptimizer.interp without building its CSR pattern.
        xs = TopologyOptimizer.X_LIN
        emin = TopologyOptimizer.E_MIN_RATIO
        self.weights = np.where(x >= xs, x ** penal, xs ** (penal - 1) * x)
        self.weights *= 1 - emin
        self.weights += emin
        self.offsets = _node_offsets(x.shape)
        self.use_numba = use_numba and _ebe_jit is not None
        self.parallel = bool(parallel) and self.use_numba and _ebe_par_jit is not None
        self._mg = None
        self._block_inv = None

    @property
    def shape(self):
        return self.weights.shape

    @classmethod
    def from_problem(cls, problem: FEMProblem, xphys_3d, *, use_numba=True, parallel=False) -> Hex8Operator:
        """Construct from fem.py data without instantiating TopologyOptimizer."""
        p = problem
        if np.shape(xphys_3d) != (p.nx, p.ny, p.nz):
            raise ValueError("density shape does not match FEMProblem")
        free = np.ones(3 * p.nnodes, dtype=bool)
        if p.fixed_dofs is not None and len(p.fixed_dofs):
            free[np.asarray(p.fixed_dofs, dtype=np.int64)] = False
        else:
            free.reshape(-1, 3)[p.fixed_nodes] = False
        if free.all():
            raise ValueError("no prescribed supports")
        ke, _, _ = hex8_unit_matrices(p.nu, aniso_axes=p.aniso_axes, shear_scale=p.shear_scale)
        ke *= p.E * max(0.08, p.E_eff_ratio) * p.h_real
        return cls(xphys_3d, ke, free, penal=p.penal, use_numba=use_numba, parallel=parallel)

    def _project(self, vector):
        v = np.array(vector, dtype=float, copy=True, order="C")
        if v.shape != (self.ndof,):
            raise ValueError("expected a full flat nodal vector")
        v[~self.free] = 0
        return v

    def _apply(self, v):
        if self.parallel:
            return _ebe_par_jit(v, self.weights, self.ke_t, self.offsets)
        if self.use_numba:
            return _ebe_jit(v, self.weights, self.ke_t, self.offsets)
        return _ebe_numpy(v, self.weights, self.ke_t)

    def matvec(self, u: np.ndarray) -> np.ndarray:
        out = self._apply(self._project(u))
        out[~self.free] = 0
        return out

    def internal_forces(self, u: np.ndarray) -> np.ndarray:
        """Unprojected K (P u): nodal internal forces including supported DOFs."""
        return self._apply(self._project(u))

    def diagonal(self) -> np.ndarray:
        """Projected diagonal by adding the eight shifted corner contributions."""
        shape = self.weights.shape
        diag = np.zeros(tuple(n + 1 for n in shape) + (3,))
        local = self.ke_t.diagonal().reshape(8, 3)
        for c, target in enumerate(_corner_views(diag, (0, 0, 0), shape)):
            for axis in range(3):
                target[..., axis] += local[c, axis] * self.weights
        diag = diag.ravel()
        diag[~self.free] = 0
        return diag

    def block_diagonal_inverse(self) -> np.ndarray:
        """Inverse projected nodal 3x3 diagonal blocks, shape (nnodes, 3, 3); fixed rows/cols zero."""
        if self._block_inv is None:
            shape = self.weights.shape
            ke = self.ke_t.T
            blocks = np.zeros(tuple(n + 1 for n in shape) + (3, 3))
            for c, target in enumerate(_corner_views(blocks, (0, 0, 0), shape)):
                target += self.weights[..., None, None] * ke[3 * c:3 * c + 3, 3 * c:3 * c + 3]
            blocks = blocks.reshape(-1, 3, 3)
            m = self.free.reshape(-1, 3)
            blocks *= m[:, :, None] & m[:, None, :]
            blocks[:, np.arange(3), np.arange(3)] += ~m  # identity on fixed DOFs keeps blocks invertible
            inv = np.linalg.inv(blocks)
            inv *= m[:, :, None] & m[:, None, :]
            self._block_inv = inv
        return self._block_inv

    def multigrid(
        self, *, max_levels=None, coarse_dofs=3000, degree=2, coarse_degree=None, eig_lower=0.05, rebuild=False
    ):
        """Build (or return the cached) geometric multigrid hierarchy for this operator.

        Parameters only take effect on the first call or with ``rebuild=True``.
        """
        if self._mg is None or rebuild:
            self._mg = Hex8Multigrid(
                self,
                max_levels=max_levels,
                coarse_dofs=coarse_dofs,
                degree=degree,
                coarse_degree=coarse_degree,
                eig_lower=eig_lower,
            )
        return self._mg

    def solve(
        self,
        force,
        *,
        rtol=1e-10,
        maxiter=3000,
        x0=None,
        preconditioner: Preconditioner = "jacobi",
    ) -> PCGResult:
        """Preconditioned CG on the free subspace. Supply total nodal loads including gravity.

        ``preconditioner``: ``"jacobi"`` (D17 default), ``"block_jacobi"`` (nodal
        3x3) or ``"mg"`` (geometric multigrid V-cycle, hierarchy cached on the
        operator and reused for further loads). Raises rather than returning an
        unconverged design or assembling a direct fallback. Residual is
        recomputed from the returned displacement.
        """
        if not 0 < rtol < 1 or maxiter < 1:
            raise ValueError("expected 0 < rtol < 1 and positive maxiter")
        if preconditioner not in PRECONDITIONERS:
            raise ValueError(f"preconditioner must be one of {PRECONDITIONERS}")
        rhs = self._project(force)
        norm = np.linalg.norm(rhs)
        if norm == 0:
            return PCGResult(rhs, 0.0, 0, 0.0, preconditioner)
        shape = (self.ndof, self.ndof)
        t0 = time.perf_counter()
        if preconditioner == "jacobi":
            inv = self.diagonal()
            if np.any((inv <= 0) & self.free):
                raise ValueError("nonpositive diagonal on free DOFs")
            np.reciprocal(inv, where=self.free, out=inv)
            apply_m = inv.__mul__
        elif preconditioner == "block_jacobi":
            binv = self.block_diagonal_inverse()

            def apply_m(r):
                return np.matmul(binv, r.reshape(-1, 3, 1)).ravel()
        else:
            apply_m = self.multigrid().vcycle
        setup = time.perf_counter() - t0
        op = LinearOperator(shape, matvec=self.matvec, dtype=float)
        m_op = LinearOperator(shape, matvec=apply_m, dtype=float)
        iterations = 0

        def count(_u):
            nonlocal iterations
            iterations += 1

        initial = None if x0 is None else self._project(x0)
        u, info = cg(op, rhs, x0=initial, rtol=rtol, atol=0, maxiter=maxiter, M=m_op, callback=count)
        residual = float(np.linalg.norm(rhs - self.matvec(u)) / norm)
        for _ in range(self.MAX_RESTARTS):
            # CG's recursive residual can drift below the true one on large
            # systems; restart from u (true residual) within the same budget.
            if info != 0 or not np.isfinite(residual) or residual <= 2 * rtol or iterations >= maxiter:
                break
            u, info = cg(
                op, rhs, x0=u, rtol=rtol, atol=0, maxiter=maxiter - iterations, M=m_op, callback=count
            )
            residual = float(np.linalg.norm(rhs - self.matvec(u)) / norm)
        if info != 0 or not np.isfinite(residual) or residual > 2 * rtol:
            raise RuntimeError(f"Hex8 PCG failed: info={info}, relative residual={residual:.3g}")
        return PCGResult(u, float(rhs @ u), iterations, residual, preconditioner, setup)


# --------------------------------------------------------------------------------------
# Geometric multigrid
# --------------------------------------------------------------------------------------
def _axis_slice(axis, s):
    return (slice(None),) * axis + (s,)


def _prolong_axis(a, axis, n_fine_nodes):
    shape = list(a.shape)
    shape[axis] = n_fine_nodes
    out = np.empty(shape)
    even = (n_fine_nodes + 1) // 2
    odd = n_fine_nodes // 2
    out[_axis_slice(axis, slice(0, None, 2))] = a[_axis_slice(axis, slice(0, even))]
    mid = out[_axis_slice(axis, slice(1, None, 2))]
    np.add(a[_axis_slice(axis, slice(0, odd))], a[_axis_slice(axis, slice(1, odd + 1))], out=mid)
    mid *= 0.5
    return out


def _restrict_axis(a, axis, n_coarse_nodes):
    shape = list(a.shape)
    n_fine_nodes = shape[axis]
    shape[axis] = n_coarse_nodes
    out = np.zeros(shape)
    even = (n_fine_nodes + 1) // 2
    odd = n_fine_nodes // 2
    out[_axis_slice(axis, slice(0, even))] += a[_axis_slice(axis, slice(0, None, 2))]
    half = 0.5 * a[_axis_slice(axis, slice(1, None, 2))]
    out[_axis_slice(axis, slice(0, odd))] += half
    out[_axis_slice(axis, slice(1, odd + 1))] += half
    return out


def _interp_1d(factor):
    """Per-axis trilinear weights (factor, 2 fine-local, 2 coarse-local) for nested sub-cells."""
    p = np.arange(factor)[:, None] + np.arange(2)[None, :]
    t = p / factor
    return np.stack([1 - t, t], axis=-1)


def _sub_cell_interpolation(factors):
    """Node interpolation N[g, fine_corner, coarse_corner] for every nested fine sub-cell g."""
    nx_, ny_, nz_ = (_interp_1d(f) for f in factors)
    c = CORNERS
    n = (
        nx_[:, None, None, c[:, 0][:, None], c[:, 0][None, :]]
        * ny_[None, :, None, c[:, 1][:, None], c[:, 1][None, :]]
        * nz_[None, None, :, c[:, 2][:, None], c[:, 2][None, :]]
    )
    return n.reshape(-1, 8, 8)


def _kron_dofs(n):
    """Expand node interpolation (..., 8, 8) to DOF interpolation (..., 24, 24)."""
    return np.einsum("...ij,ab->...iajb", n, np.eye(3)).reshape(n.shape[:-2] + (24, 24))


def _galerkin_sub_cells(ke, factors):
    """Unit Galerkin contributions M[g] = Pe_g^T ke Pe_g of every nested fine sub-cell."""
    pe = _kron_dofs(_sub_cell_interpolation(factors))
    return np.matmul(pe.transpose(0, 2, 1), np.matmul(ke, pe))


def _blocks(arr, factors, nc):
    """Pad element array (n..., *tail) to factor*nc and view as (nc..., factors..., *tail)."""
    tail = arr.shape[3:]
    pad = [(0, f * c - n) for f, c, n in zip(factors, nc, arr.shape[:3])] + [(0, 0)] * len(tail)
    a = np.pad(arr, pad)
    a = a.reshape(nc[0], factors[0], nc[1], factors[1], nc[2], factors[2], *tail)
    return a.transpose(0, 2, 4, 1, 3, 5, *range(6, 6 + len(tail)))


@dataclass(eq=False)
class _Level:
    shape: tuple
    free: np.ndarray
    kes: np.ndarray | None  # (nx, ny, nz, 24, 24) Galerkin element matrices, None on the finest level
    offsets: np.ndarray
    dinv: np.ndarray | None = None
    cheb: tuple | None = None  # (theta, delta) of the Chebyshev interval
    coarsen: tuple = (False, False, False)  # axes halved towards the next level
    factors: tuple = (1, 1, 1)  # fine elements per element along each axis


class Hex8Multigrid:
    """Geometric multigrid V-cycle for :class:`Hex8Operator` (symmetric, usable as PCG preconditioner).

    Coarse operators are the exact Galerkin products ``P^T K P`` of nested
    trilinear interpolation, formed element by element: unconstrained coarse
    elements as a weighted sum of fine sub-cell contributions, elements whose
    closure touches supports recursively with the projected child matrices.
    Odd element counts are padded with zero-stiffness virtual elements. Each
    level smooths with Chebyshev polynomials of D^-1 A (Lanczos estimate of the
    top eigenvalue, interval [eig_lower, 1.1] x lambda_max); intermediate
    levels use ``coarse_degree`` (default ``degree + 2``, cheap there and it
    offsets the weaker coarse representation of one-element members). The
    coarsest level (at most ``coarse_dofs`` free DOFs, unless no axis can be
    halved) is factorised with SuperLU.
    """

    MAX_SUBCELLS = 4096

    def __init__(
        self, op: Hex8Operator, *, max_levels=None, coarse_dofs=3000, degree=2, coarse_degree=None, eig_lower=0.05
    ):
        coarse_degree = degree + 2 if coarse_degree is None else coarse_degree
        if min(degree, coarse_degree) < 1 or not 0 < eig_lower < 1 or coarse_dofs < 1:
            raise ValueError("expected degrees >= 1, 0 < eig_lower < 1 and positive coarse_dofs")
        if max_levels is not None and max_levels < 1:
            raise ValueError("max_levels must be positive")
        t0 = time.perf_counter()
        self.op = op
        self.degree = int(degree)
        self.coarse_degree = int(coarse_degree)
        self.eig_lower = float(eig_lower)
        self.use_numba = op.use_numba
        self.parallel = op.parallel
        ke = op.ke_t.T
        fixed_nodes = ~op.free.reshape(tuple(n + 1 for n in op.shape) + (3,))
        fine_touch = np.zeros(op.shape, dtype=bool)
        for view in _corner_views(fixed_nodes.any(axis=-1), (0, 0, 0), op.shape):
            fine_touch |= view
        levels = [_Level(op.shape, op.free, None, op.offsets)]
        while max_levels is None or len(levels) < max_levels:
            cur = levels[-1]
            coarsen = tuple(n >= 2 for n in cur.shape)
            if int(cur.free.sum()) <= coarse_dofs or not any(coarsen):
                break
            cur.coarsen = coarsen
            nc = tuple((n + 1) // 2 if c else n for n, c in zip(cur.shape, coarsen))
            factors = tuple(f * (2 if c else 1) for f, c in zip(cur.factors, coarsen))
            free = self._coarse_free(cur, nc)
            kes = self._coarse_matrices(cur, nc, factors, ke, fine_touch)
            levels.append(_Level(nc, free, kes, _node_offsets(nc), factors=factors))
        self.levels = levels
        for l in range(len(levels) - 1):
            self._setup_smoother(l)
        self._setup_coarse(levels[-1], ke)
        self.setup_seconds = time.perf_counter() - t0

    # ---- transfer -------------------------------------------------------------------
    @staticmethod
    def _nodal(shape, v):
        return v.reshape(tuple(n + 1 for n in shape) + (3,))

    def prolong(self, l, coarse):
        """Interpolate level l+1 vector to level l (projected onto level l free DOFs)."""
        fine, crs = self.levels[l], self.levels[l + 1]
        a = self._nodal(crs.shape, coarse)
        for axis in range(3):
            if fine.coarsen[axis]:
                a = _prolong_axis(a, axis, fine.shape[axis] + 1)
        out = np.ascontiguousarray(a).ravel()
        out[~fine.free] = 0
        return out

    def restrict(self, l, fine_vec):
        """Transpose of prolong: level l vector to level l+1 (projected)."""
        fine, crs = self.levels[l], self.levels[l + 1]
        v = fine_vec.copy()
        v[~fine.free] = 0
        a = self._nodal(fine.shape, v)
        for axis in range(3):
            if fine.coarsen[axis]:
                a = _restrict_axis(a, axis, crs.shape[axis] + 1)
        out = np.ascontiguousarray(a).ravel()
        out[~crs.free] = 0
        return out

    def _coarse_free(self, cur, nc):
        nodal_free = self._nodal(cur.shape, cur.free)
        reach = nodal_free.astype(float)
        coincident = nodal_free
        for axis in range(3):
            if cur.coarsen[axis]:
                reach = _restrict_axis(reach, axis, nc[axis] + 1)
                pad = [(0, 0)] * 4
                pad[axis] = (0, nc[axis] + 1 - (cur.shape[axis] + 2) // 2)
                coincident = np.pad(coincident[_axis_slice(axis, slice(0, None, 2))], pad, constant_values=True)
        return ((reach > 0) & coincident).ravel()

    # ---- Galerkin coarse element matrices ---------------------------------------------
    def _coarse_matrices(self, cur, nc, factors, ke, fine_touch):
        op = self.op
        nel = int(np.prod(nc))
        touch = _blocks(fine_touch, factors, nc).reshape(nel, -1).any(axis=1)
        g = int(np.prod(factors))
        if g <= self.MAX_SUBCELLS:
            m = _galerkin_sub_cells(ke, factors).reshape(g, 576)
            w = _blocks(op.weights, factors, nc).reshape(nel, g)
            kes = (w @ m).reshape(nel, 24, 24)
            recurse = np.flatnonzero(touch)
        else:  # very deep hierarchy: every element from its children
            kes = np.empty((nel, 24, 24))
            recurse = np.arange(nel)
        if len(recurse):
            kes[recurse] = self._galerkin_children(cur, nc, ke, recurse)
        return kes.reshape(nc + (24, 24))

    def _galerkin_children(self, cur, nc, ke, idx):
        """Exact sum_c Pe_c^T (D_c K_c D_c) Pe_c over the children of selected coarse elements."""
        child_factors = tuple(2 if c else 1 for c in cur.coarsen)
        ijk = np.unravel_index(idx, nc)
        mask = _element_dofs(cur.shape, self._nodal(cur.shape, cur.free)).astype(float)
        pe = _kron_dofs(_sub_cell_interpolation(child_factors))
        out = np.zeros((len(idx), 24, 24))
        for g, off in enumerate(product(*(range(f) for f in child_factors))):
            ci = tuple(f * i + o for f, i, o in zip(child_factors, ijk, off))
            valid = np.all([c < n for c, n in zip(ci, cur.shape)], axis=0)
            if not valid.any():
                continue
            sel = tuple(c[valid] for c in ci)
            if cur.kes is None:
                kc = self.op.weights[sel][:, None, None] * ke
            else:
                kc = cur.kes[sel]
            d = mask[sel]
            kc = kc * d[:, :, None] * d[:, None, :]
            out[valid] += pe[g].T @ kc @ pe[g]
        return out

    # ---- level operators --------------------------------------------------------------
    def matvec(self, l, u):
        lvl = self.levels[l]
        if lvl.kes is None:
            return self.op.matvec(u)
        v = u.copy()
        v[~lvl.free] = 0
        if self.parallel:
            out = _ebe_general_par_jit(v, lvl.kes, lvl.offsets)
        elif self.use_numba:
            out = _ebe_general_jit(v, lvl.kes, lvl.offsets)
        else:
            out = _ebe_general_numpy(v, lvl.kes)
        out[~lvl.free] = 0
        return out

    def _diagonal(self, lvl):
        if lvl.kes is None:
            return self.op.diagonal()
        d = np.diagonal(lvl.kes, axis1=-2, axis2=-1)
        diag = _scatter_element_dofs(lvl.shape, d).ravel()
        diag[~lvl.free] = 0
        return diag

    def _setup_smoother(self, l):
        lvl = self.levels[l]
        diag = self._diagonal(lvl)
        if np.any((diag <= 0) & lvl.free):
            raise ValueError("nonpositive diagonal on a multigrid level")
        lvl.dinv = np.zeros_like(diag)
        np.reciprocal(diag, where=lvl.free, out=lvl.dinv)
        lmax = 1.1 * self._lanczos_lmax(l, lvl)
        lmin = self.eig_lower * lmax
        lvl.cheb = (0.5 * (lmax + lmin), 0.5 * (lmax - lmin))

    def _lanczos_lmax(self, l, lvl, steps=12):
        """Top eigenvalue of D^-1 A from a few Jacobi-PCG steps (Lanczos tridiagonal)."""
        rng = np.random.default_rng(1234)
        b = rng.standard_normal(lvl.free.shape)
        b[~lvl.free] = 0
        x = np.zeros_like(b)
        r = b
        z = lvl.dinv * r
        p = z.copy()
        rz = r @ z
        alphas, betas = [], []
        for _ in range(min(steps, int(lvl.free.sum()))):
            ap = self.matvec(l, p)
            pap = p @ ap
            if pap <= 0 or rz <= 0:
                break
            alpha = rz / pap
            x += alpha * p
            r = r - alpha * ap
            z = lvl.dinv * r
            rz_new = r @ z
            alphas.append(alpha)
            beta = rz_new / rz
            betas.append(beta)
            rz = rz_new
            if rz <= 1e-30 * (b @ b):
                break
            p = z + beta * p
        k = len(alphas)
        if k == 0:
            return 2.0
        t = np.zeros((k, k))
        for i in range(k):
            t[i, i] = 1 / alphas[i] + (betas[i - 1] / alphas[i - 1] if i else 0)
            if i + 1 < k:
                t[i, i + 1] = t[i + 1, i] = np.sqrt(betas[i]) / alphas[i]
        return float(np.linalg.eigvalsh(t)[-1])

    def _setup_coarse(self, lvl, ke):
        shape = lvl.shape
        if lvl.kes is None:
            kes = self.op.weights[..., None, None] * ke
        else:
            kes = lvl.kes
        nel = int(np.prod(shape))
        edof = _element_dofs(shape, np.arange(3 * int(np.prod(np.array(shape) + 1))).reshape(
            tuple(n + 1 for n in shape) + (3,))).reshape(nel, 24)
        rows = np.repeat(edof, 24, axis=1).ravel()
        cols = np.tile(edof, (1, 24)).ravel()
        ndof = lvl.free.size
        k = sp.csr_matrix((kes.reshape(nel, 576).ravel(), (rows, cols)), shape=(ndof, ndof))
        self.coarse_index = np.flatnonzero(lvl.free)
        kff = k[self.coarse_index][:, self.coarse_index].tocsc()
        self.coarse_lu = splu(kff) if len(self.coarse_index) else None

    # ---- cycle --------------------------------------------------------------------------
    def _smooth(self, l, b, x=None):
        lvl = self.levels[l]
        theta, delta = lvl.cheb
        if x is None:
            r = b.copy()
            x = np.zeros_like(b)
        else:
            r = b - self.matvec(l, x)
        d = lvl.dinv * r / theta
        x += d
        sigma = theta / delta
        rho = 1 / sigma
        for _ in range((self.degree if l == 0 else self.coarse_degree) - 1):
            r -= self.matvec(l, d)
            rho_new = 1 / (2 * sigma - rho)
            d *= rho_new * rho
            d += (2 * rho_new / delta) * (lvl.dinv * r)
            x += d
            rho = rho_new
        return x

    def _cycle(self, l, b):
        if l == len(self.levels) - 1:
            x = np.zeros_like(b)
            if self.coarse_lu is not None:
                x[self.coarse_index] = self.coarse_lu.solve(b[self.coarse_index])
            return x
        x = self._smooth(l, b)
        r = b - self.matvec(l, x)
        x += self.prolong(l, self._cycle(l + 1, self.restrict(l, r)))
        return self._smooth(l, b, x)

    def vcycle(self, r):
        """One symmetric V-cycle M^-1 r on the finest level (input and output projected)."""
        b = np.array(r, dtype=float, copy=True)
        b[~self.op.free] = 0
        return self._cycle(0, b)

    def summary(self):
        """Per-level shape, free DOFs, fine elements per element and stored element-matrix bytes."""
        return [
            {
                "shape": lvl.shape,
                "free_dofs": int(lvl.free.sum()),
                "factors": lvl.factors,
                "matrix_bytes": 0 if lvl.kes is None else int(lvl.kes.nbytes),
            }
            for lvl in self.levels
        ]


# --------------------------------------------------------------------------------------
# Loads and reactions
# --------------------------------------------------------------------------------------
def gravity_load(xphys_3d, *, h_real, density, gravity_acc) -> np.ndarray:
    """Self-weight nodal forces [N] like ``TopologyOptimizer.gravity_force``.

    Element mass ``density * h_real^3 * 1e-9 * x`` (kg, h in mm) split equally
    over its eight nodes and multiplied by ``gravity_acc`` (m/s^2, already with
    g-factor and dynamic factor). Physical density, not the SIMP stiffness.
    """
    x = np.asarray(xphys_3d, dtype=float)
    if x.ndim != 3:
        raise ValueError("expected a 3D physical density")
    g = np.asarray(gravity_acc, dtype=float).reshape(3)
    out = np.zeros(tuple(n + 1 for n in x.shape) + (3,))
    if np.any(g):
        w = density * h_real**3 * 1e-9 * x / 8.0
        nodal = np.zeros(tuple(n + 1 for n in x.shape))
        for view in _corner_views(nodal, (0, 0, 0), x.shape):
            view += w
        out[...] = nodal[..., None] * g
    return out.ravel()


def load_vector(problem: FEMProblem, xphys_3d, load_case=0, *, nodal_loads=None, include_gravity=True) -> np.ndarray:
    """Total nodal force: ``problem.load_cases[load_case]`` (or ``nodal_loads``) plus self-weight."""
    p = problem
    if np.shape(xphys_3d) != (p.nx, p.ny, p.nz):
        raise ValueError("density shape does not match FEMProblem")
    ndof = 3 * p.nnodes
    if nodal_loads is not None:
        f = np.array(nodal_loads, dtype=float).reshape(ndof)
    elif load_case is None:
        f = np.zeros(ndof)
    else:
        f = np.array(p.load_cases[load_case], dtype=float).reshape(ndof)
    if include_gravity:
        f = f + gravity_load(xphys_3d, h_real=p.h_real, density=p.density, gravity_acc=p.gravity_acc)
    return f


def reaction_forces(op: Hex8Operator, u, force) -> np.ndarray:
    """Support reactions (nnodes, 3) as in ``fem.TopologyOptimizer.run``: ``(K u - F)`` on fixed DOFs, 0 elsewhere.

    Sum over all nodes plus the total applied load is zero for a converged ``u``.
    """
    f = np.asarray(force, dtype=float).reshape(op.ndof)
    r = op.internal_forces(u) - f
    r[op.free] = 0
    return r.reshape(-1, 3)


def matvec_hex8_ebe(u, xphys_3d, ke, dof_mask, *, penal=3.0, use_numba=True) -> np.ndarray:
    """One-shot P K P matvec; ke includes E0*h_real, True means free."""
    return Hex8Operator(xphys_3d, ke, dof_mask, penal=penal, use_numba=use_numba).matvec(u)

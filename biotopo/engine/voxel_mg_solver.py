"""D22: matrix-free Hex8 geometric multigrid for the sparse voxel model of ``final_check._VoxelFEM``.

``_VoxelFEM`` keeps only the active voxels of a body (``solid``), with a fill fraction ``frac`` per element,
an element modulus ``E_elem`` (D10 composite: core/skin moduli), an optional rotated unit matrix ``KE`` (D15
orthotropy), optional absolute 24x24 blocks ``extra_K`` (D10 coating) and supports as single DOFs
(``fixed_dofs``, D6). Element stiffness = ``frac * E_elem * h * KE`` (+ ``extra_K``), exactly as
``_VoxelFEM._assemble``.

Method (D22, chosen by measurement over the D18 box embedding):

* level 0 is an element-by-element (EBE) operator over the active voxels only (gather / dense 24x24 / scatter
  on the compressed node numbering of ``_VoxelFEM``), no assembled fine matrix;
* coarse levels are sparse: a coarse cell exists when it contains an active child; every coarse node gets one
  copy per connected piece of material inside its trilinear support (members separated by a gap are not glued
  into one coarse function), coarse DOFs are copies whose hat reaches a free fine DOF, minus DOFs coinciding
  with a support DOF (as in D18). Inactive space has no DOFs at all: no ``E_MIN`` floor, no box-sized arrays;
* coarse "sub-elements" (cell + its 8 node copies) carry exact Galerkin matrices ``P^T K P`` formed element
  by element (D18 sub-cell interpolation): weights times unit sub-cell products for unconstrained fine
  children, explicit masked products for children touching supports, coating or a coarser level;
* transfers are sparse CSR prolongations; smoothing is Chebyshev in ``D^-1 A`` (D18 settings); the coarsest
  level (<= ``coarse_dofs`` = 20 000 free DOFs) is factorised with SuperLU; the V-cycle preconditions CG,
  which stops on the relative residual and a small last step (displacement accuracy on nearly singular
  models), checks the true residual and restarts if it drifted; further load cases start from the Galerkin
  projection onto the previous solutions (load combinations converge in 0-1 iterations).

Public contract::

    us, info = solve_voxel_mg(el_ijk, frac, E_elem, nu, h, fs, fixed_dofs, tol=1e-6)

``us`` are full-length displacement vectors (zero on ``fixed_dofs``) in the node numbering of ``_VoxelFEM``
(sorted unique corner nodes of ``el_ijk``); ``info`` has ``solver``, ``iterations``, ``rel_residual``,
``time_s``, ``fallback_reason`` and diagnostics. When multigrid cannot deliver (no convergence, memory budget)
the explicit fallback is SuperLU (up to ``direct_max_free``) or pyamg CG with rigid body modes, named in
``info["solver"]`` and ``info["fallback_reason"]``; ``fallback="none"`` raises :class:`VoxelMGError` instead.
"""

from __future__ import annotations

import os
import threading
import time
from itertools import product
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

from .cancel import check_cancelled, report_progress
from .fem import CORNERS, hex8_unit_matrices
from .matrix_free_fem import _kron_dofs, _sub_cell_interpolation

try:
    from numba import njit, prange
except ImportError:  # pragma: no cover - numba is optional (`pip install numba`); NumPy kernels are slower but give the same result
    njit = None
    prange = range

__all__ = ["VoxelMGError", "VoxelMultigrid", "solve_voxel_mg", "voxel_node_numbering"]

DIRECT_FALLBACK_MAX_FREE = 250_000
ACCEPT_RESIDUAL = 1e-5  # final relative residual accepted from any path (D22 acceptance)


class VoxelMGError(RuntimeError):
    """Multigrid could not deliver a solution (and the caller asked for no fallback)."""


# ------------------------------------------------------------------------------------------------ kernels
# Column by column: every unknown of the element is added to all 24 sums at once, so the processor does several additions in
# one step. The sums come out in the same order as row by row, so not one digit changes. `ket` is the transposed matrix.
def _ebe_shared_slabs(u, edof, w, ket, out, slab_ptr):
    # Elements are sorted by x index; x-slabs of equal parity share no node: two race-free parallel passes. Every unknown gets
    # its parts in the same order for any number of threads, so the result does not depend on the computer.
    ns = slab_ptr.shape[0] - 1
    for parity in range(2):
        for s in prange((ns - parity + 1) // 2):
            i = 2 * s + parity
            fe = np.empty(24, out.dtype)
            for e in range(slab_ptr[i], slab_ptr[i + 1]):
                fe[:] = 0.0
                for a in range(24):
                    d = edof[e, a]
                    if d >= 0:
                        ua = u[d]
                        for b in range(24):
                            fe[b] += ket[a, b] * ua
                we = w[e]
                for b in range(24):
                    d = edof[e, b]
                    if d >= 0:
                        out[d] += we * fe[b]


def _ebe_general_slabs(u, edof, kes, out, slab_ptr):
    ns = slab_ptr.shape[0] - 1
    for parity in range(2):
        for s in prange((ns - parity + 1) // 2):
            i = 2 * s + parity
            fe = np.empty(24, out.dtype)
            for e in range(slab_ptr[i], slab_ptr[i + 1]):
                fe[:] = 0.0
                for a in range(24):
                    d = edof[e, a]
                    if d >= 0:
                        ua = u[d]
                        for b in range(24):
                            fe[b] += kes[e, a, b] * ua
                for b in range(24):
                    d = edof[e, b]
                    if d >= 0:
                        out[d] += fe[b]


# Vectors: the steps of the smoother and of CG, several in one pass over the memory, which is what limits the speed here.
def _smooth_first(b, dinv, c, r, d, x):
    for i in prange(len(b)):
        r[i] = b[i]
        d[i] = x[i] = c * dinv[i] * b[i]


def _smooth_again(b, q, dinv, c, r, d, x):
    for i in prange(len(b)):
        r[i] = b[i] - q[i]
        d[i] = c * dinv[i] * r[i]
        x[i] += d[i]


def _smooth_step(q, dinv, c1, c2, r, d, x):
    for i in prange(len(q)):
        r[i] -= q[i]
        d[i] = c1 * d[i] + c2 * dinv[i] * r[i]
        x[i] += d[i]


def _csr_times(ptr, idx, val, x, y, keep, sign, b):
    # y = keep * y + sign * A x + b (b may be empty)
    more = len(b) > 0
    for i in prange(len(ptr) - 1):
        t = keep * y[i]
        for k in range(ptr[i], ptr[i + 1]):
            t += sign * val[k] * x[idx[k]]
        y[i] = t + b[i] if more else t


ENOUGH = 60_000                                                      # unknowns
TRIAL_LASTS = 20.0                                                   # seconds: after that the computer may be busier or freer than before
_LAST_TRIAL: Dict[str, Tuple[float, int, int]] = {}                  # (when, threads found, most allowed)
PIECE = 4096                                                         # sums are made of pieces of this length, added in order: the same digits for any number of threads


def _dot_pieces(a, b, part):
    for k in prange(len(part)):
        t = 0.0
        for i in range(k * PIECE, min(len(a), (k + 1) * PIECE)):
            t += a[i] * b[i]
        part[k] = t


def _cg_step(alpha, p, ap, x, r, part):
    # x += alpha p, r -= alpha A p; squares of r, p and x in `part`
    for k in prange(part.shape[0]):
        rr = pp = xx = 0.0
        for i in range(k * PIECE, min(len(x), (k + 1) * PIECE)):
            x[i] += alpha * p[i]
            r[i] -= alpha * ap[i]
            rr += r[i] * r[i]
            pp += p[i] * p[i]
            xx += x[i] * x[i]
        part[k, 0], part[k, 1], part[k, 2] = rr, pp, xx


def _next_direction(z, beta, p):
    for i in prange(len(p)):
        p[i] = z[i] + beta * p[i]


def _clear(out):
    for i in prange(len(out)):
        out[i] = 0


def _scaled_copy(a, c, out):
    for i in prange(len(a)):
        out[i] = c * a[i]


def _compiled(loop, **options):
    """Compiled once per computer, not once per start of the program; where nothing can be stored, once per start."""
    try:
        return njit(cache=True, **options)(loop)
    except RuntimeError:                                             # no folder that this user may write to
        return njit(**options)(loop)


if njit is not None:
    _ebe_shared_par_jit, _ebe_general_par_jit = _compiled(_ebe_shared_slabs, parallel=True), _compiled(_ebe_general_slabs, parallel=True)
    _smooth_first_jit, _smooth_again_jit, _smooth_step_jit = (_compiled(q, parallel=True) for q in (_smooth_first, _smooth_again, _smooth_step))
    _csr_jit, _dot_jit, _cg_step_jit, _next_jit, _copy_jit, _clear_jit = (_compiled(q, parallel=True) for q in (_csr_times, _dot_pieces, _cg_step, _next_direction, _scaled_copy, _clear))
else:  # pragma: no cover
    _ebe_shared_par_jit = _ebe_general_par_jit = None


_ONE_AT_A_TIME = threading.RLock()                                 # one of the engines behind numba (the only one on many Macs) ends the program when two Python threads start parallel loops together


def _parallel(threads, loop, *args):
    import numba

    with _ONE_AT_A_TIME:
        before = numba.get_num_threads()
        numba.set_num_threads(min(threads, numba.config.NUMBA_NUM_THREADS))
        try:
            loop(*args)
        finally:
            numba.set_num_threads(before)


_NONE32 = np.zeros(0, np.float32)


def _ebe_numpy(u, edof, w, ke, kes, n):
    """NumPy fallback (no numba): gather with a trailing zero slot, dense products, bincount scatter."""
    up = np.append(u, 0.0)
    idx = np.where(edof >= 0, edof, n)
    out = np.zeros(n + 1)
    ch = 20000
    for s0 in range(0, len(edof), ch):
        ue = up[idx[s0:s0 + ch]]
        if kes is None:
            fe = (ue @ ke.T) * w[s0:s0 + ch, None]
        else:
            fe = np.einsum("eab,eb->ea", kes[s0:s0 + ch], ue)
        out += np.bincount(idx[s0:s0 + ch].ravel(), weights=fe.ravel(), minlength=n + 1)
    return out[:n]


# ------------------------------------------------------------------------------------------------ helpers
def voxel_node_numbering(el_ijk: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Node numbering of ``_VoxelFEM``: ``(enodes (nel, 8), node_ijk (nn, 3))``.

    ``_VoxelFEM`` numbers the sorted unique global corner ids ``((i * ny1) + j) * nz1 + k``; the order is
    lexicographic in (i, j, k) and does not depend on the grid size, so it is reproduced from ``el_ijk`` alone.
    """
    el = np.asarray(el_ijk, dtype=np.int64)
    lo = el.min(axis=0)
    rel = el - lo
    dims = rel.max(axis=0) + 2
    ny1, nz1 = int(dims[1]), int(dims[2])
    gn = np.stack([((rel[:, 0] + a) * ny1 + (rel[:, 1] + b)) * nz1 + (rel[:, 2] + c) for a, b, c in CORNERS], 1)
    used, inv = np.unique(gn.ravel(), return_inverse=True)
    k = used % nz1
    t = used // nz1
    j = t % ny1
    i = t // ny1
    return inv.reshape(gn.shape).astype(np.int64), np.stack([i, j, k], 1) + lo


def _keys(ijk: np.ndarray, dims: Sequence[int]) -> np.ndarray:
    return (ijk[:, 0] * int(dims[1]) + ijk[:, 1]) * int(dims[2]) + ijk[:, 2]


def _lookup(sorted_keys: np.ndarray, keys: np.ndarray) -> np.ndarray:
    """Index of ``keys`` in ``sorted_keys`` (-1 when absent)."""
    pos = np.searchsorted(sorted_keys, keys)
    pos = np.minimum(pos, len(sorted_keys) - 1)
    return np.where(sorted_keys[pos] == keys, pos, -1)


def _slab_ptr(ijk: np.ndarray, nx: int) -> np.ndarray:
    return np.searchsorted(ijk[:, 0], np.arange(nx + 1)).astype(np.int64)


def memory_budget_bytes() -> int:
    """Half of the memory that is still available to this process (limit of its group or of the computer, see `memory_room`)."""
    from biotopo.engine.memory_room import free_bytes

    avail = free_bytes()
    return 8 << 30 if avail is None else int(0.5 * avail)


class _Level:
    __slots__ = ("ijk", "dims", "slab", "enode", "edof", "nfree", "w", "kes", "node_ijk", "free_idx", "supp",
                 "dinv", "cheb", "coarsen", "P", "PT", "factors", "w_low", "dinv_low", "P_low", "PT_low", "work")

    def __init__(self):
        self.kes = None
        self.w = None
        self.dinv = None
        self.cheb = None
        self.P = None
        self.PT = None
        self.work = None


class VoxelMultigrid:
    """Sparse-voxel Hex8 operator with a geometric multigrid V-cycle (build once, solve many loads).

    Parameters mirror ``_VoxelFEM``: ``el_ijk`` (nel, 3) active voxel indices, per-element ``frac`` and
    ``E_elem``, Poisson ratio ``nu``, physical element edge ``h`` [mm], ``fixed_dofs`` in the ``_VoxelFEM``
    numbering. ``ke_unit`` overrides the isotropic unit matrix (D15: ``fem.KE``); ``extra_K`` = (element ids,
    (n, 24, 24)) absolute blocks (D10 coating, ``fem.extra_K``).

    ``split_nodes=True`` (default) gives every coarse node one copy per connected piece of material inside its
    trilinear support. Members separated by a gap then get independent coarse functions (plain trilinear
    interpolation glues them together, which made thin lattices converge slowly). Each copy keeps the trilinear
    weights, so linear fields stay exactly representable and the coarse operators remain exact element-wise
    Galerkin products (coarse "sub-elements" = coarse cells with their node copies).

    ``single=True`` (default, needs numba): the V-cycle, which only guesses the next step of CG, runs in single precision, half
    the memory traffic. The operator of the finest level, CG and its stopping test stay in double precision, so the answer
    is as exact as before. ``parallel``: threads as told by `cores.numba_threads`, at most; `tune` picks the fastest number.
    """

    def __init__(self, el_ijk, frac, E_elem, nu, h, fixed_dofs, *, ke_unit=None, extra_K=None,
                 coarse_dofs=20000, degree=2, coarse_degree=None, eig_lower=0.05, max_levels=None,
                 parallel=False, use_numba=True, max_bytes=None, cycle="V", split_nodes=True, single=True):
        t0 = time.perf_counter()
        if cycle not in ("V", "W"):
            raise ValueError("cycle must be 'V' or 'W'")
        self.cycle = cycle
        self.split_nodes = bool(split_nodes)
        el = np.asarray(el_ijk, dtype=np.int64)
        if el.ndim != 2 or el.shape[1] != 3 or len(el) == 0:
            raise ValueError("el_ijk must be a non-empty (nel, 3) integer array")
        nel = len(el)
        frac = np.broadcast_to(np.asarray(frac, dtype=np.float64), (nel,))
        E_elem = np.broadcast_to(np.asarray(E_elem, dtype=np.float64), (nel,))
        if ke_unit is None:
            ke_unit = hex8_unit_matrices(nu)[0]
        ke_unit = np.asarray(ke_unit, dtype=np.float64)
        if ke_unit.shape != (24, 24) or not np.isfinite(ke_unit).all():
            raise ValueError("ke_unit must be a finite 24x24 matrix")
        self.degree = int(degree)
        self.coarse_degree = int(degree + 2 if coarse_degree is None else coarse_degree)
        self.eig_lower = float(eig_lower)
        self.use_numba = bool(use_numba) and _ebe_shared_par_jit is not None
        self.parallel = bool(parallel) and self.use_numba
        self.threads = 1
        if self.parallel:
            import numba

            self.threads = int(numba.get_num_threads())
        self.most, self.tuned = self.threads, 0.0
        self.single = False
        self.ke = np.ascontiguousarray(ke_unit * float(h))
        self.ket = np.ascontiguousarray(self.ke.T)

        # ---- level 0: _VoxelFEM numbering, elements sorted lexicographically (x-slabs contiguous)
        enodes, node_ijk = voxel_node_numbering(el)
        nn = len(node_ijk)
        self.ndof = 3 * nn
        fixed = np.zeros(self.ndof, bool)
        fixed[np.asarray(fixed_dofs, dtype=np.int64)] = True
        self.fixed = fixed
        self.free = np.flatnonzero(~fixed)
        if len(self.free) == 0:
            raise ValueError("all DOFs are fixed")
        free_idx = np.full(self.ndof, -1, np.int64)
        free_idx[self.free] = np.arange(len(self.free))
        lo = node_ijk.min(axis=0)
        order = np.lexsort((el[:, 2], el[:, 1], el[:, 0]))
        self._order = order
        L0 = _Level()
        L0.ijk = el[order] - lo
        L0.node_ijk = node_ijk - lo
        L0.dims = tuple(int(v) for v in L0.ijk.max(axis=0) + 1)
        L0.slab = _slab_ptr(L0.ijk, L0.dims[0])
        L0.enode = enodes[order]
        L0.edof = free_idx[(3 * L0.enode[:, :, None] + np.arange(3)).reshape(-1, 24)]
        L0.nfree = len(self.free)
        L0.w = np.ascontiguousarray((frac * E_elem)[order])
        L0.free_idx = free_idx.reshape(nn, 3)
        L0.supp = fixed.reshape(nn, 3).copy()
        L0.factors = (1, 1, 1)
        if np.any(L0.w < 0) or not np.isfinite(L0.w).all():
            raise ValueError("frac * E_elem must be finite and non-negative")
        self.extra = None
        if extra_K is not None:
            x_ids, x_ke = extra_K
            inv_order = np.empty(nel, np.int64)
            inv_order[order] = np.arange(nel)
            xi = inv_order[np.asarray(x_ids, dtype=np.int64)]
            xk = np.asarray(x_ke, dtype=np.float64).reshape(len(xi), 24, 24)
            srt = np.argsort(xi, kind="stable")
            xi, xk = xi[srt], np.ascontiguousarray(xk[srt])
            self.extra = (xi, xk, np.ascontiguousarray(L0.edof[xi]), _slab_ptr(L0.ijk[xi], L0.dims[0]))
        self.levels: List[_Level] = [L0]
        self.coarse_dofs = int(coarse_dofs)
        self.max_bytes = memory_budget_bytes() if max_bytes is None else int(max_bytes)
        self._build_hierarchy(max_levels)
        if single and self.use_numba:
            self._lower()
        self.tune()
        self.setup_seconds = time.perf_counter() - t0

    # ---------------------------------------------------------------------------------- hierarchy
    def _build_hierarchy(self, max_levels):
        est = 0
        while max_levels is None or len(self.levels) < max_levels:
            cur = self.levels[-1]
            coarsen = tuple(n >= 2 for n in cur.dims)
            if cur.nfree <= self.coarse_dofs or not any(coarsen):
                break
            cur.coarsen = coarsen
            nxt, parent, sub = self._coarsen(cur, coarsen)
            est += len(nxt.ijk) * 576 * 8
            if est > self.max_bytes:
                raise MemoryError(f"multigrid element matrices need ~{est / 2**20:.0f} MiB > budget "
                                  f"{self.max_bytes / 2**20:.0f} MiB")
            nxt.kes = self._galerkin(cur, nxt, parent, sub, coarsen)
            self.levels.append(nxt)
            if nxt.nfree == 0 or nxt.nfree >= cur.nfree:
                break
        for l in range(len(self.levels) - 1):
            self._setup_smoother(l)
        self._setup_coarse()

    def _coarsen(self, cur, coarsen):
        """Coarse cells, (split) coarse nodes, prolongation and coarse DOF numbering for one level."""
        f2 = np.array([2 if c else 1 for c in coarsen], np.int64)
        nxt = _Level()
        nxt.dims = tuple(int((n + 1) // 2 if c else n) for n, c in zip(cur.dims, coarsen))
        nxt.factors = tuple(int(a * b) for a, b in zip(cur.factors, f2))
        ne = len(cur.ijk)
        nn_cur = len(cur.node_ijk)
        ndims = np.array([n + 1 for n in nxt.dims], np.int64)
        pe = cur.ijk // f2                                            # parent cell of every element
        sub = ((cur.ijk % f2) * np.array([f2[1] * f2[2], f2[2], 1])).sum(1)
        cell_key = _keys(pe, nxt.dims)
        # trilinear weight of every parent-cell corner c on every element node a: wgt[e, c, a]
        q = cur.node_ijk[cur.enode] - (pe * f2)[:, None, :]           # (ne, 8, 3) in {0..f}
        wax = np.where(f2 == 2, q / 2.0, q.astype(np.float64))        # local coordinate in [0, 1]
        bits = CORNERS[:, None, None, :]                              # (8 corners, 1, 1, 3)
        per_axis = np.where(bits == 1, wax[None], 1.0 - wax[None])    # (8, ne, 8, 3)
        wgt = per_axis.prod(-1).transpose(1, 0, 2)                    # (ne, 8 corners, 8 nodes)
        xkey = _keys((pe[:, None, :] + CORNERS[None, :, :]).reshape(-1, 3), ndims).reshape(ne, 8)
        # coarse node copies: connected pieces of {(X, e)} linked through shared positive-weight nodes y
        pos_e, pos_c, pos_a = np.nonzero(wgt > 0.0)
        xy = xkey[pos_e, pos_c] * nn_cur + cur.enode[pos_e, pos_a]   # vertex (X, y)
        uxy, xy_id = np.unique(xy, return_inverse=True)
        npair = 8 * ne
        if self.split_nodes:
            from scipy.sparse.csgraph import connected_components

            rows = (pos_e * 8 + pos_c).astype(np.int64)
            cols = npair + xy_id
            g = sp.coo_matrix((np.ones(len(rows), np.int8), (rows, cols)), shape=(npair + len(uxy),) * 2)
            _, lab = connected_components(g, directed=False)
            del g, rows, cols
            pair_lab, xy_lab = lab[:npair], lab[npair:]
        else:  # plain trilinear: one coarse node per position
            pair_lab = xkey.ravel()
            xy_lab = uxy // nn_cur
        ucopy, copy_of_pair = np.unique(pair_lab, return_inverse=True)
        copy_of_xy = np.searchsorted(ucopy, xy_lab)
        ncn = len(ucopy)
        copy_pos_key = np.empty(ncn, np.int64)
        copy_pos_key[copy_of_pair] = xkey.ravel()
        nxt.node_ijk = np.stack([copy_pos_key // (ndims[1] * ndims[2]), (copy_pos_key // ndims[2]) % ndims[1],
                                 copy_pos_key % ndims[2]], 1)
        enode_c = copy_of_pair.reshape(ne, 8)
        # sub-elements: parent cell + its 8 corner copies (sorted by cell key -> x-slabs contiguous)
        rowsig = np.concatenate([cell_key[:, None], enode_c], 1)
        usig, parent = np.unique(rowsig, axis=0, return_inverse=True)
        parent = parent.ravel()
        ck = usig[:, 0]
        nxt.ijk = np.stack([ck // (nxt.dims[1] * nxt.dims[2]), (ck // nxt.dims[2]) % nxt.dims[1],
                            ck % nxt.dims[2]], 1)
        nxt.enode = np.ascontiguousarray(usig[:, 1:])
        nxt.slab = _slab_ptr(nxt.ijk, nxt.dims[0])
        # prolongation stencil (y -> copy, weight), unique per (X, y)
        wv = np.empty(len(uxy))
        wv[xy_id] = wgt[pos_e, pos_c, pos_a]
        y_of = uxy % nn_cur
        reach = np.zeros((ncn, 3), bool)
        for d in range(3):
            reach[copy_of_xy[cur.free_idx[y_of, d] >= 0], d] = True
        coinc = wv == 1.0
        supp = np.zeros((ncn, 3), bool)
        supp[copy_of_xy[coinc]] = cur.supp[y_of[coinc]]
        free_c = reach & ~supp
        nxt.supp = supp
        nxt.free_idx = np.full((ncn, 3), -1, np.int64)
        nxt.nfree = int(free_c.sum())
        nxt.free_idx[free_c] = np.arange(nxt.nfree)
        nxt.edof = nxt.free_idx[nxt.enode].reshape(-1, 24)
        pr, pc, pv = [], [], []
        for d in range(3):
            r = cur.free_idx[y_of, d]
            c = nxt.free_idx[copy_of_xy, d]
            ok = (r >= 0) & (c >= 0)
            pr.append(r[ok]); pc.append(c[ok]); pv.append(wv[ok])
        P = sp.csr_matrix((np.concatenate(pv), (np.concatenate(pr), np.concatenate(pc))),
                          shape=(cur.nfree, nxt.nfree))
        cur.P, cur.PT = P, P.T.tocsr()
        return nxt, parent, sub

    def _galerkin(self, cur, nxt, parent, sub, coarsen):
        """Exact sum_c Pe_c^T (D_c K_c D_c) Pe_c over the children of every coarse sub-element.

        Children of the finest level without constrained DOFs or coating are summed as weights times the
        unit sub-cell products (one matrix product); all other children explicitly with their masked matrices.
        """
        f2 = tuple(2 if c else 1 for c in coarsen)
        pe = _kron_dofs(_sub_cell_interpolation(f2))
        g = pe.shape[0]
        ne_c = len(nxt.ijk)
        kes = np.zeros((ne_c, 24, 24))
        explicit = np.ones(len(cur.ijk), bool)
        if cur.kes is None:
            explicit = np.any(cur.edof < 0, axis=1)
            xmap = None
            if self.extra is not None:
                explicit[self.extra[0]] = True
                xmap = np.full(len(cur.ijk), -1, np.int64)
                xmap[self.extra[0]] = np.arange(len(self.extra[0]))
            m = np.matmul(pe.transpose(0, 2, 1), np.matmul(self.ke, pe)).reshape(g, 576)
            plain = np.flatnonzero(~explicit)
            W = np.bincount(parent[plain] * g + sub[plain], weights=cur.w[plain], minlength=ne_c * g)
            kes += (W.reshape(ne_c, g) @ m).reshape(ne_c, 24, 24)
        ex = np.flatnonzero(explicit)
        ch = 40000
        for gi in range(g):
            cg = ex[sub[ex] == gi]
            for s0 in range(0, len(cg), ch):
                c = cg[s0:s0 + ch]
                if cur.kes is None:
                    kc = cur.w[c][:, None, None] * self.ke
                    if xmap is not None:
                        xi = xmap[c]
                        has = xi >= 0
                        if has.any():
                            kc[has] += self.extra[1][xi[has]]
                else:
                    kc = cur.kes[c].copy()
                dm = (cur.edof[c] >= 0).astype(np.float64)
                kc *= dm[:, :, None] * dm[:, None, :]
                np.add.at(kes, parent[c], pe[gi].T @ kc @ pe[gi])  # node copies: several children per sub-cell
        return kes


    def _lower(self) -> None:
        """The arrays of the V-cycle in single precision; the element matrices of the coarse levels are kept only so."""
        low = np.float32
        for lvl in self.levels[:-1]:
            if lvl.kes is not None:
                lvl.kes = lvl.kes.astype(low)
            lvl.w_low = None if lvl.w is None else lvl.w.astype(low)
            lvl.dinv_low = lvl.dinv.astype(low)
            lvl.P_low, lvl.PT_low = lvl.P.astype(low), lvl.PT.astype(low)
            lvl.work = {k: np.zeros(lvl.nfree, low) for k in "bxrdq"}
        if len(self.levels) > 1:
            self.levels[-1].work = {k: np.zeros(self.levels[-1].nfree, low) for k in "bx"}
        self.ket_low = np.ascontiguousarray(self.ket.astype(low))
        self.extra_low = None if self.extra is None else self.extra[1].astype(low)
        self.single = True

    def tune(self) -> None:
        """Try a few numbers of threads on the real work and keep the fastest: on a busy computer, or where the memory is the
        bottleneck, fewer are faster. Costs a few steps; the numbers do not depend on it."""
        if not self.parallel:
            return
        if self.levels[0].nfree < ENOUGH:
            self.threads = 1
            return
        if self.most < 3:
            return
        when, said, most = _LAST_TRIAL.get("found", (-1e9, 1, 0))
        if time.perf_counter() - when < TRIAL_LASTS and most == self.most:      # the many small windows of one check do not each ask again
            self.threads, self.tuned = said, when
            return
        u, best = np.ones(self.levels[0].nfree), None
        for n in sorted({max(2, (self.most + 1) // 4), max(2, (self.most + 1) // 3), max(2, (self.most + 1) // 2), self.most}):
            self.threads = n
            took = []
            for _ in range(2):
                t = time.perf_counter()
                self.vcycle(u)
                took.append(time.perf_counter() - t)
            if best is not None and min(took) > 1.5 * best[0]:        # it only gets worse from here
                break
            if best is None or min(took) < 0.93 * best[0]:            # more threads only when they really help
                best = (min(took), n)
        self.threads, self.tuned = best[1], time.perf_counter()
        _LAST_TRIAL["found"] = (self.tuned, self.threads, self.most)

    def _share(self, work: int) -> int:
        """Threads for a loop of about `work` unknowns: sharing out a short one costs more than it gives."""
        return self.threads if work >= ENOUGH else 1

    # ---------------------------------------------------------------------------------- operators
    def matvec(self, l: int, u: np.ndarray, out: Optional[np.ndarray] = None) -> np.ndarray:
        """K u on level `l`, in the precision of `out` (double when not given)."""
        lvl = self.levels[l]
        n = self._share(lvl.nfree)
        if out is None:
            out = np.zeros(lvl.nfree)
        else:
            _parallel(n, _clear_jit, out)
        low = out.dtype == np.float32
        if lvl.kes is None:
            if self.use_numba:
                _parallel(n, _ebe_shared_par_jit, u, lvl.edof, lvl.w_low if low else lvl.w, self.ket_low if low else self.ket, out, lvl.slab)
            else:
                out += _ebe_numpy(u, lvl.edof, lvl.w, self.ke, None, lvl.nfree)
            if self.extra is not None:
                _, xk, xed, xslab = self.extra
                if self.use_numba:
                    _parallel(n, _ebe_general_par_jit, u, xed, self.extra_low if low else xk, out, xslab)
                else:
                    out += _ebe_numpy(u, xed, None, None, xk, lvl.nfree)
        elif self.use_numba:
            _parallel(n, _ebe_general_par_jit, u, lvl.edof, lvl.kes, out, lvl.slab)
        else:
            out += _ebe_numpy(u, lvl.edof, None, None, lvl.kes, lvl.nfree)
        return out

    def _diagonal(self, l):
        lvl = self.levels[l]
        idx = np.where(lvl.edof >= 0, lvl.edof, lvl.nfree)
        if lvl.kes is None:
            vals = lvl.w[:, None] * np.diagonal(self.ke)[None, :]
            diag = np.bincount(idx.ravel(), weights=vals.ravel(), minlength=lvl.nfree + 1)
            if self.extra is not None:
                _, xk, xed, _ = self.extra
                xi = np.where(xed >= 0, xed, lvl.nfree)
                diag += np.bincount(xi.ravel(), weights=np.diagonal(xk, axis1=1, axis2=2).ravel(),
                                    minlength=lvl.nfree + 1)
        else:
            diag = np.bincount(idx.ravel(), weights=np.diagonal(lvl.kes, axis1=1, axis2=2).ravel(),
                               minlength=lvl.nfree + 1)
        return diag[:lvl.nfree]

    def _setup_smoother(self, l):
        lvl = self.levels[l]
        diag = self._diagonal(l)
        tiny = 1e-14 * float(diag.max()) if diag.size else 0.0
        lvl.dinv = np.where(diag > tiny, 1.0 / np.maximum(diag, tiny if tiny > 0 else 1.0), 0.0)
        lmax = 1.1 * self._lanczos_lmax(l, lvl)
        lmin = self.eig_lower * lmax
        lvl.cheb = (0.5 * (lmax + lmin), 0.5 * (lmax - lmin))

    def _lanczos_lmax(self, l, lvl, steps=12):
        rng = np.random.default_rng(1234)
        b = rng.standard_normal(lvl.nfree)
        x = np.zeros_like(b)
        r = b
        z = lvl.dinv * r
        p = z.copy()
        rz = r @ z
        alphas, betas = [], []
        for _ in range(min(steps, lvl.nfree)):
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

    def _setup_coarse(self):
        lvl = self.levels[-1]
        self.coarse_lu = None
        if lvl.nfree == 0:
            return
        if lvl.kes is None:  # single level: assemble the fine operator itself
            kes = lvl.w[:, None, None] * self.ke
        else:
            kes = lvl.kes
        A = self._assemble(lvl.edof, kes, lvl.nfree)
        if self.extra is not None and lvl.kes is None:
            A = A + self._assemble(self.extra[2], self.extra[1], lvl.nfree)
        d = A.diagonal()
        A = A + sp.diags(1e-13 * float(d.max()) * np.ones(lvl.nfree))  # null space of P^T K P is harmless
        self.coarse_lu = splu(A.tocsc())

    @staticmethod
    def _assemble(edof, kes, n):
        r = np.repeat(edof, 24, axis=1).ravel()
        c = np.tile(edof, (1, 24)).ravel()
        v = np.asarray(kes).reshape(len(edof), 576).ravel()
        ok = (r >= 0) & (c >= 0)
        return sp.csr_matrix((v[ok], (r[ok], c[ok])), shape=(n, n))

    # ---------------------------------------------------------------------------------- cycle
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
            if self.coarse_lu is None:
                return np.zeros_like(b)
            return self.coarse_lu.solve(b)
        x = self._smooth(l, b)
        r = b - self.matvec(l, x)
        lvl = self.levels[l]
        x += lvl.P @ self._cycle(l + 1, lvl.PT @ r)
        if self.cycle == "W" and l + 2 < len(self.levels):  # second coarse correction (symmetric W-cycle)
            r = b - self.matvec(l, x)
            x += lvl.P @ self._cycle(l + 1, lvl.PT @ r)
        return self._smooth(l, b, x)

    def _smooth_low(self, l, first):
        lvl, n = self.levels[l], self._share(self.levels[l].nfree)
        w, f = lvl.work, np.float32
        theta, delta = lvl.cheb
        if first:
            _parallel(n, _smooth_first_jit, w["b"], lvl.dinv_low, f(1.0 / theta), w["r"], w["d"], w["x"])
        else:
            self.matvec(l, w["x"], w["q"])
            _parallel(n, _smooth_again_jit, w["b"], w["q"], lvl.dinv_low, f(1.0 / theta), w["r"], w["d"], w["x"])
        sigma = theta / delta
        rho = 1 / sigma
        for _ in range((self.degree if l == 0 else self.coarse_degree) - 1):
            self.matvec(l, w["d"], w["q"])
            rho_new = 1 / (2 * sigma - rho)
            _parallel(n, _smooth_step_jit, w["q"], lvl.dinv_low, f(rho_new * rho), f(2 * rho_new / delta), w["r"], w["d"], w["x"])
            rho = rho_new

    def _cycle_low(self, l):
        """`_cycle` in single precision, from work["b"] to work["x"] of the level."""
        lvl, one = self.levels[l], np.float32(1.0)
        w = lvl.work
        if l == len(self.levels) - 1:
            w["x"][:] = 0.0 if self.coarse_lu is None else self.coarse_lu.solve(w["b"].astype(np.float64))
            return
        self._smooth_low(l, True)
        down, n = self.levels[l + 1].work, self._share(lvl.nfree)
        for _ in range(2 if self.cycle == "W" and l + 2 < len(self.levels) else 1):
            self.matvec(l, w["x"], w["q"])
            _parallel(n, _next_jit, w["b"], -one, w["q"])          # q = b - q
            _parallel(n, _csr_jit, lvl.PT_low.indptr, lvl.PT_low.indices, lvl.PT_low.data, w["q"], down["b"], np.float32(0.0), one, _NONE32)
            self._cycle_low(l + 1)
            _parallel(n, _csr_jit, lvl.P_low.indptr, lvl.P_low.indices, lvl.P_low.data, down["x"], w["x"], one, one, _NONE32)
        self._smooth_low(l, False)

    def vcycle(self, r: np.ndarray) -> np.ndarray:
        """One symmetric V-cycle on the free DOFs (usable as CG / LOBPCG preconditioner)."""
        r = np.ascontiguousarray(r, dtype=np.float64)
        if not self.single or len(self.levels) == 1:
            return self._cycle(0, r)
        top = float(np.abs(r).max(initial=0.0))
        if not np.isfinite(top) or top == 0.0:
            return np.zeros_like(r)
        w, out = self.levels[0].work, np.empty_like(r)
        _parallel(self.threads, _copy_jit, r, 1.0 / top, w["b"])                # near one: far from the ends of the range of single precision
        self._cycle_low(0)
        _parallel(self.threads, _copy_jit, w["x"], top, out)
        return out

    def _dot(self, a: np.ndarray, b: np.ndarray) -> float:
        if not self.use_numba:
            return float(a @ b)
        part = np.empty(-(-len(a) // PIECE))
        _parallel(self.threads, _dot_jit, a, b, part)
        return float(part.sum())

    def _advance(self, alpha: float, p: np.ndarray, ap: np.ndarray, x: np.ndarray, r: np.ndarray) -> Tuple[float, float, float]:
        """x += alpha p, r -= alpha A p; the lengths of r, p and x."""
        if not self.use_numba:
            x += alpha * p
            r -= alpha * ap
            return float(np.linalg.norm(r)), float(np.linalg.norm(p)), float(np.linalg.norm(x))
        part = np.empty((-(-len(x) // PIECE), 3))
        _parallel(self.threads, _cg_step_jit, alpha, p, ap, x, r, part)
        return tuple(float(v) for v in np.sqrt(part.sum(0)))

    def apply_K(self, uf: np.ndarray) -> np.ndarray:
        """Fine operator on the free DOFs (equal to ``_VoxelFEM._assemble(free) @ uf``)."""
        return self.matvec(0, np.ascontiguousarray(uf, dtype=np.float64))

    def aslinearoperators(self):
        """(A, M) scipy LinearOperators on the free DOFs: fine operator and V-cycle preconditioner."""
        from scipy.sparse.linalg import LinearOperator

        n = self.levels[0].nfree
        return (LinearOperator((n, n), matvec=self.apply_K, dtype=float),
                LinearOperator((n, n), matvec=self.vcycle, dtype=float))

    def pcg(self, b: np.ndarray, *, tol=1e-6, maxiter=500, x0=None, max_restarts=2,
            step_tol=None) -> Tuple[np.ndarray, int, float]:
        """V-cycle preconditioned CG; returns (u_free, iterations, true rel. residual).

        Stops when the relative residual is <= ``tol`` and the last update is <= ``step_tol`` (default
        ``0.1 * tol``) relative to the solution, then checks the true residual (restart if it drifted).
        """
        step_tol = 0.1 * tol if step_tol is None else float(step_tol)
        nb = float(np.linalg.norm(b))
        if nb == 0.0:
            return np.zeros_like(b), 0, 0.0
        x = np.zeros_like(b) if x0 is None else np.array(x0, dtype=np.float64)
        its = 0
        res = np.inf
        for _ in range(max_restarts + 1):
            r = b - self.apply_K(x) if its or x0 is not None else b.copy()
            if float(np.linalg.norm(r)) <= tol * nb:  # e.g. a recycled start that already solves the system
                res = float(np.linalg.norm(r)) / nb
                break
            z = self.vcycle(r)
            p = z.copy()
            rz = self._dot(r, z)
            while its < maxiter:
                check_cancelled()
                ap = self.apply_K(p)
                pap = self._dot(p, ap)
                if not np.isfinite(pap) or pap <= 0.0:
                    break
                alpha = rz / pap
                lr, lp, lx = self._advance(alpha, p, ap, x, r)
                its += 1
                # stop on the residual AND a small last step: on nearly singular voxel models (corner-connected
                # voxels) a small residual alone can leave ~1e-4 displacement error in the soft modes
                if lr <= tol * nb and abs(alpha) * lp <= step_tol * lx:
                    break
                z = self.vcycle(r)
                rz_new = self._dot(r, z)
                if not np.isfinite(rz_new) or rz_new <= 0.0:
                    break
                if self.use_numba:
                    _parallel(self.threads, _next_jit, z, rz_new / rz, p)
                else:
                    p *= rz_new / rz
                    p += z
                rz = rz_new
            res = float(np.linalg.norm(b - self.apply_K(x))) / nb
            if res <= tol or its >= maxiter or not np.isfinite(res):
                break
        return x, its, res

    def summary(self) -> List[Dict[str, Any]]:
        return [{"dims": lvl.dims, "elements": int(len(lvl.ijk)), "free_dofs": int(lvl.nfree),
                 "factors": lvl.factors, "matrix_bytes": 0 if lvl.kes is None else int(lvl.kes.nbytes)}
                for lvl in self.levels]

    def nbytes(self) -> int:
        tot = 0
        for lvl in self.levels:
            tot += lvl.edof.nbytes + (0 if lvl.kes is None else lvl.kes.nbytes)
            if lvl.P is not None:
                tot += 2 * (lvl.P.data.nbytes + lvl.P.indices.nbytes + lvl.P.indptr.nbytes)
        return int(tot)


# ------------------------------------------------------------------------------------------------ fallback
def _fallback_solver(el_ijk, frac, E_elem, h, ke_unit, extra_K, free, ndof, kind, tol):
    """Assembled CSR exactly like ``_VoxelFEM._assemble`` and a direct / AMG solve closure."""
    enodes, node_ijk = voxel_node_numbering(np.asarray(el_ijk, dtype=np.int64))
    edof = (3 * enodes[:, :, None] + np.arange(3)).reshape(-1, 24)
    fmap = np.full(ndof, -1, np.int64)
    fmap[free] = np.arange(len(free))
    nel = len(edof)
    w = np.broadcast_to(np.asarray(frac, float), (nel,)) * np.broadcast_to(np.asarray(E_elem, float), (nel,))
    K = VoxelMultigrid._assemble(fmap[edof], w[:, None, None] * (ke_unit * h)[None], len(free))
    if extra_K is not None:
        x_ids, x_ke = extra_K
        K = K + VoxelMultigrid._assemble(fmap[edof[np.asarray(x_ids)]], np.asarray(x_ke, float), len(free))
    K = K.tocsr()
    if kind == "direct":
        from scipy.sparse.linalg import factorized

        lu = factorized(K.tocsc())
        return K, lambda b: lu(b)
    import pyamg

    xyz = node_ijk * float(h)
    xyz = xyz - xyz.mean(0)
    Bn = np.zeros((ndof, 6))
    for d in range(3):
        Bn[d::3, d] = 1.0
    x, y, z = xyz.T
    Bn[1::3, 3], Bn[2::3, 3] = -z, y
    Bn[0::3, 4], Bn[2::3, 4] = z, -x
    Bn[0::3, 5], Bn[1::3, 5] = -y, x
    ml = pyamg.smoothed_aggregation_solver(K, B=Bn[free], max_coarse=500)
    return K, lambda b: ml.solve(b, tol=max(tol, 1e-6), accel="cg", maxiter=2000)


# ------------------------------------------------------------------------------------------------ contract
def solve_voxel_mg(el_ijk, frac, E_elem, nu, h, fs, fixed_dofs, tol=1e-6, *, ke_unit=None, extra_K=None,
                   maxiter=500, fallback="auto", direct_max_free=DIRECT_FALLBACK_MAX_FREE, parallel=False,
                   max_bytes=None, coarse_dofs=20000, degree=2, use_numba=True, recycle=True):
    """Solve ``K u = f`` for every ``f`` in ``fs`` on the sparse voxel model with the D22 voxel multigrid.

    Arguments follow ``_VoxelFEM`` (``fem.el, fem.frac, fem.E_elem, nu, fem.h``; D15: ``ke_unit=fem.KE``;
    D10: ``extra_K=fem.extra_K``). ``tol`` is the relative residual target of CG (true residual checked).

    Returns ``(us, info)``: full-length displacement vectors and ``info`` with ``solver`` (``"voxel_mg"``,
    ``"voxel_mg+direct"``, ``"voxel_mg+amg_cg"`` or the fallback alone when multigrid could not be built),
    ``iterations`` (per load case), ``rel_residual`` (worst true residual), ``time_s``, ``setup_s``,
    ``fallback_reason`` (None when multigrid solved everything), ``levels`` and ``mg_bytes``.

    ``fallback``: ``"auto"`` (SuperLU up to ``direct_max_free`` free DOFs, pyamg CG above), ``"direct"``,
    ``"amg"`` or ``"none"`` (raise :class:`VoxelMGError`). A result above the acceptance residual 1e-5 is
    never returned silently: it raises :class:`VoxelMGError`.

    ``recycle``: start CG of every further load case from the Galerkin projection onto the solutions of the
    previous cases (``x0 = U (U^T K U)^-1 U^T b``). Load combinations (ULS = a G + b Q + c T) then need few or
    no iterations; the stopping test is the same true residual, so the result does not depend on it.
    """
    t0 = time.perf_counter()
    fs = [np.asarray(f, dtype=np.float64) for f in fs]
    el = np.asarray(el_ijk, dtype=np.int64)
    if ke_unit is None:
        ke_unit = hex8_unit_matrices(nu)[0]
    ke_unit = np.asarray(ke_unit, dtype=np.float64)
    info: Dict[str, Any] = {"solver": "voxel_mg", "iterations": [], "rel_residual": 0.0, "time_s": 0.0,
                            "setup_s": 0.0, "fallback_reason": None, "levels": [], "mg_bytes": 0}
    mg = None
    try:
        mg = VoxelMultigrid(el, frac, E_elem, nu, h, fixed_dofs, ke_unit=ke_unit, extra_K=extra_K,
                            coarse_dofs=coarse_dofs, degree=degree, parallel=parallel, max_bytes=max_bytes,
                            use_numba=use_numba)
        ndof, free = mg.ndof, mg.free
        info["setup_s"] = round(mg.setup_seconds, 3)
        info["levels"] = mg.summary()
        info["mg_bytes"] = mg.nbytes()
    except MemoryError as exc:
        info["fallback_reason"] = f"memory: {exc}"
    except (np.linalg.LinAlgError, RuntimeError, ValueError) as exc:
        if isinstance(exc, ValueError) and "all DOFs are fixed" in str(exc):
            nn = len(voxel_node_numbering(el)[1])
            info.update(solver="fixed", time_s=round(time.perf_counter() - t0, 3))
            return [np.zeros(3 * nn) for _ in fs], info
        if isinstance(exc, ValueError) and "must be" in str(exc):
            raise
        info["fallback_reason"] = f"setup: {type(exc).__name__}: {exc}"
    if mg is None:
        nn = len(voxel_node_numbering(el)[1])
        ndof = 3 * nn
        fixed = np.zeros(ndof, bool)
        fixed[np.asarray(fixed_dofs, dtype=np.int64)] = True
        free = np.flatnonzero(~fixed)
        if len(free) == 0:
            info.update(solver="fixed", time_s=round(time.perf_counter() - t0, 3))
            return [np.zeros(ndof) for _ in fs], info
    fb: Dict[str, Any] = {"K": None, "solve": None, "kind": None}

    def fallback_solve(b, reason):
        if fallback == "none":
            raise VoxelMGError(f"voxel multigrid failed ({reason}) and fallback='none'")
        if fb["solve"] is None:
            kind = fallback
            if kind == "auto":
                kind = "direct" if len(free) <= direct_max_free else "amg"
            fb["K"], fb["solve"] = _fallback_solver(el, frac, E_elem, h, ke_unit, extra_K, free, ndof, kind, tol)
            fb["kind"] = "direct" if kind == "direct" else "amg_cg"
            info["fallback_reason"] = info["fallback_reason"] or reason
        uf = fb["solve"](b)
        res = float(np.linalg.norm(b - fb["K"] @ uf)) / (float(np.linalg.norm(b)) or 1.0)
        return uf, res

    us, worst = [], 0.0
    basis_u: List[np.ndarray] = []
    basis_ku: List[np.ndarray] = []
    for n, f in enumerate(fs):
        if len(free) > 60_000:
            report_progress(f"Naprężenia i ugięcia: układ obciążenia {n + 1} z {len(fs)}…", f"Stresses and deflections: load case {n + 1} of {len(fs)}…")
        b = f[free]
        uf, its, res = None, 0, np.inf
        if mg is not None:
            x0 = None
            if recycle and basis_u and float(np.linalg.norm(b)) > 0.0:
                U = np.stack(basis_u, 1)
                G = U.T @ np.stack(basis_ku, 1)
                c = np.linalg.lstsq(0.5 * (G + G.T), U.T @ b, rcond=1e-12)[0]
                x0 = U @ c
            if time.perf_counter() - mg.tuned > TRIAL_LASTS:                       # the computer may be busier than before
                mg.tune()
            uf, its, res = mg.pcg(b, tol=tol, maxiter=maxiter, x0=x0)
            if mg.single and (not np.all(np.isfinite(uf)) or res > ACCEPT_RESIDUAL):      # not seen so far: single precision was not enough for this body
                mg = VoxelMultigrid(el, frac, E_elem, nu, h, fixed_dofs, ke_unit=ke_unit, extra_K=extra_K, coarse_dofs=coarse_dofs,
                                    degree=degree, parallel=parallel, max_bytes=max_bytes, use_numba=use_numba, single=False)
                uf, its, res = mg.pcg(b, tol=tol, maxiter=maxiter, x0=x0)
            if not np.all(np.isfinite(uf)) or res > ACCEPT_RESIDUAL:
                uf, res = fallback_solve(b, f"no convergence: {its} it., rel. residual {res:.2e}")
            elif recycle and its > 0:
                basis_u.append(uf)
                basis_ku.append(mg.apply_K(uf))
        else:
            uf, res = fallback_solve(b, info["fallback_reason"])
        if not np.all(np.isfinite(uf)) or res > ACCEPT_RESIDUAL:
            raise VoxelMGError(f"voxel FEM did not converge (rel. residual {res:.2e}, "
                               f"reason: {info['fallback_reason']})")
        info["iterations"].append(int(its))
        worst = max(worst, res)
        u = np.zeros(ndof)
        u[free] = uf
        us.append(u)
    if fb["kind"] is not None:
        info["solver"] = f"voxel_mg+{fb['kind']}" if mg is not None else fb["kind"]
    info["rel_residual"] = worst
    info["time_s"] = round(time.perf_counter() - t0, 3)
    return us, info

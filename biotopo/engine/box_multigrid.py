"""Linear elasticity on a full box of brick elements: conjugate gradients with a geometric multigrid, NumPy only.

Made for topology optimisation, where every element of the box exists and only its stiffness changes from step to
step. Degrees of freedom are stored component first, `u[d, i, j, k]`, so that gathering and scattering are plain
copies of lines and the element product is one matrix product per slab; slabs run in threads (NumPy and BLAS release
the interpreter lock). numba is not needed.

* level 0: one unit matrix of a brick `dx x dy x dz` times the stiffness of the element;
* coarser levels: exact Galerkin matrices `P^T K P`, one 24 x 24 block per element, trilinear `P`;
* smoothing: Chebyshev polynomial of the Jacobi-scaled operator; coarsest level: sparse factorisation;
* supports are masks, one set per `Support` group, so symmetric and antisymmetric loads share the element matrices.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

CORNERS = [(a, b, c) for a in (0, 1) for b in (0, 1) for c in (0, 1)]
_GAUSS = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]


def elasticity(nu: float) -> np.ndarray:
    lam, mu = nu / ((1 + nu) * (1 - 2 * nu)), 0.5 / (1 + nu)
    D = np.zeros((6, 6))
    D[:3, :3] = lam
    D[range(3), range(3)] += 2 * mu
    D[range(3, 6), range(3, 6)] = mu
    return D


def strain_matrix(point: Sequence[float], size: Sequence[float]) -> np.ndarray:
    """B of a brick at `point` in [0, 1]^3; strains xx, yy, zz, xy, yz, zx."""
    B = np.zeros((6, 24))
    p = np.asarray(point, float)
    for a, corner in enumerate(CORNERS):
        n = np.array(corner)
        s = np.where(n == 1, p, 1 - p)
        g = np.where(n == 1, 1.0, -1.0) / np.asarray(size, float)
        d = (g[0] * s[1] * s[2], s[0] * g[1] * s[2], s[0] * s[1] * g[2])
        for i in range(3):
            B[i, 3 * a + i] = d[i]
        B[3, 3 * a], B[3, 3 * a + 1] = d[1], d[0]
        B[4, 3 * a + 1], B[4, 3 * a + 2] = d[2], d[1]
        B[5, 3 * a], B[5, 3 * a + 2] = d[2], d[0]
    return B


def unit_matrix(size: Sequence[float], nu: float) -> np.ndarray:
    D, V = elasticity(nu), float(np.prod(size))
    return sum(B.T @ D @ B for B in (strain_matrix([0.5 + g / 12 ** 0.5 for g in gp], size) for gp in _GAUSS)) * V / 8


@lru_cache(maxsize=4096)
def _slices(corner: Tuple[int, int, int], n: Tuple[int, ...]) -> Tuple[slice, ...]:
    return tuple(slice(c, c + m) for c, m in zip(corner, n))


def _child_interpolation(child: Tuple[int, int, int]) -> np.ndarray:
    """24 x 24: values at the corners of one of the eight children from the corners of the parent."""
    P = np.zeros((8, 8))
    for f, fine in enumerate(CORNERS):
        x = [(c + q) * 0.5 for c, q in zip(child, fine)]
        for c, coarse in enumerate(CORNERS):
            P[f, c] = np.prod([v if q else 1 - v for v, q in zip(x, coarse)])
    return np.kron(P, np.eye(3))


_P = [_child_interpolation(c) for c in CORNERS]


def threads() -> int:
    asked = os.environ.get("BIOTOPO_FORCE_FORM_THREADS")
    return max(1, int(asked)) if asked and asked.isdigit() else max(1, min(8, (os.cpu_count() or 2) - 2))


class BoxMultigrid:
    """`fixed`: name of a support group -> boolean mask (3, nx+1, ny+1, nz+1); `anchors` as in `coarse_masks`."""

    def __init__(self, shape: Sequence[int], size: Sequence[float], nu: float, fixed: Dict[str, np.ndarray],
                 coarse_elements: int = 1600):
        self.dims: List[Tuple[int, int, int]] = [tuple(int(v) for v in shape)]
        while all(v % 2 == 0 for v in self.dims[-1]) and np.prod(self.dims[-1]) > coarse_elements:
            self.dims.append(tuple(v // 2 for v in self.dims[-1]))
        self.size = tuple(float(v) for v in size)
        self.KE = unit_matrix(size, nu)
        self.KE32 = self.KE.astype(np.float32)
        root = 1.0 / np.sqrt(np.diag(self.KE))
        self.bound = float(np.linalg.eigvalsh(root[:, None] * self.KE * root)[-1])      # no body of such elements has a larger eigenvalue of D^-1 K
        self.fixed = {name: self._masks(mask) for name, mask in fixed.items()}
        self.pool = ThreadPoolExecutor(threads())
        self.workers = threads()
        self._probe: Dict[Tuple[str, int], np.ndarray] = {}
        self.iterations = 0

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)

    def _masks(self, mask: np.ndarray) -> List[np.ndarray]:
        """Supports on the coarser levels: nodes that coincide with a held one; a small support keeps its nearest node."""
        out = [mask]
        for dims in self.dims[1:]:
            fine = out[-1]
            coarse = fine[:, ::2, ::2, ::2].copy()
            for d in range(3):
                held = np.argwhere(fine[d])
                if len(held):
                    # held nodes between coarse ones count only when no neighbour of theirs is held already
                    odd = held[(held % 2 == 1).any(1)]
                    if len(odd):
                        low, high = odd // 2, np.minimum((odd + 1) // 2, np.array(dims))
                        near = coarse[d][tuple(low.T)] | coarse[d][tuple(high.T)]
                        for q in odd[~near][:: max(1, len(odd) // 4000)]:
                            box = tuple(slice(max(0, v // 2 - 1), v // 2 + 2) for v in q)
                            if not coarse[d][box].any():
                                coarse[d][tuple(q // 2)] = True
            out.append(coarse)
        return out

    # ---- operators -------------------------------------------------------------------------------------------------
    def _slabs(self, nx: int, layer: int) -> List[Tuple[int, int]]:
        count = min(nx, max(1, nx * layer // 6000))                    # small levels are faster without threads
        cut = np.linspace(0, nx, count + 1).astype(int)
        return [(a, b) for a, b in zip(cut[:-1], cut[1:]) if b > a]

    def _apply(self, level: int, u: np.ndarray) -> np.ndarray:
        """K u without supports."""
        nx, ny, nz = self.dims[level]
        single = u.dtype == np.float32
        K = (self.KE32 if single else self.KE) if level == 0 else self.blocks[level]
        E = self.E32 if single else self.E
        y = np.zeros_like(u)

        def slab(ab: Tuple[int, int]) -> Tuple[int, int, np.ndarray]:
            a, b = ab
            n, part = (b - a, ny, nz), u[:, a:b + 1]
            U = np.empty((24, *n), u.dtype)
            for q, corner in enumerate(CORNERS):
                U[3 * q:3 * q + 3] = part[(slice(None), *_slices(corner, n))]
            if level == 0:
                U *= E[a:b]
                F = (K @ U.reshape(24, -1)).reshape(U.shape)
            else:
                F = np.einsum("rcn,cn->rn", K[:, :, a * ny * nz:b * ny * nz], U.reshape(24, -1)).reshape(U.shape)
            out = np.zeros((3, b - a + 1, ny + 1, nz + 1), u.dtype)
            for q, corner in enumerate(CORNERS):
                out[(slice(None), *_slices(corner, n))] += F[3 * q:3 * q + 3]
            return a, b, out

        parts = self._slabs(nx, ny * nz)
        for a, b, out in (map(slab, parts) if len(parts) == 1 else self.pool.map(slab, parts)):
            y[:, a:b + 1] += out
        return y

    def _A(self, group: str, level: int, u: np.ndarray) -> np.ndarray:
        y = self._apply(level, u)
        y[self.fixed[group][level]] = 0
        return y

    def set_stiffness(self, E: np.ndarray) -> None:
        """`E` (nx, ny, nz): stiffness of every element [MPa]. Rebuilds the coarse levels."""
        self.E = np.ascontiguousarray(E, np.float64)
        self.E32 = self.E.astype(np.float32)
        self.blocks: List[Optional[np.ndarray]] = [None]
        for level, dims in enumerate(self.dims[1:]):
            n = int(np.prod(dims))
            if level == 0:
                W = np.stack([self.E[tuple(slice(c, None, 2) for c in child)].ravel() for child in CORNERS])
                M = np.stack([(P.T @ self.KE @ P).ravel() for P in _P], 1)
                K = (M @ W).reshape(24, 24, n)
            else:
                fine = self.blocks[level].reshape(24, 24, *self.dims[level])
                K = np.zeros((24, 24, n))
                for child, P in zip(CORNERS, _P):
                    k = fine[(slice(None), slice(None), *(slice(c, None, 2) for c in child))].reshape(24, -1).astype(np.float64)
                    half = (P.T @ k).reshape(24, 24, n).transpose(1, 0, 2).reshape(24, -1)
                    K += (P.T @ half).reshape(24, 24, n)
            self.blocks.append(K if level == len(self.dims) - 2 else K.astype(np.float32))      # the last one is factorised: full precision
        self.smoother: Dict[Tuple[str, int], Tuple[np.ndarray, float]] = {}
        self.coarse = {}
        diagonals = [self._diagonal(level) for level in range(len(self.dims))]
        for group, masks in self.fixed.items():
            for level in range(len(self.dims) - 1):
                d = np.where(masks[level] | (diagonals[level] <= 0), 1.0, diagonals[level])
                inv = (1.0 / d).astype(np.float32)
                key = (group, level)
                if level == 0:
                    self.smoother[key] = (inv, 1.01 * self.bound)
                    continue
                fresh = key not in self._probe
                v = self._probe.get(key)
                if fresh:
                    v = np.random.default_rng(1).standard_normal(inv.shape).astype(np.float32)
                v = np.where(masks[level], 0, v).astype(np.float32)
                top = 0.0
                for _ in range(14 if fresh else 6):
                    v /= np.linalg.norm(v)
                    v = inv * self._A(group, level, v)
                    top = float(np.linalg.norm(v))
                self._probe[key] = v
                self.smoother[key] = (inv, top * 1.2)
            self.coarse[group] = self._factor(masks[-1], masks[0], diagonals[0])

    def _diagonal(self, level: int) -> np.ndarray:
        nx, ny, nz = self.dims[level]
        out = np.zeros((3, nx + 1, ny + 1, nz + 1))
        for q, corner in enumerate(CORNERS):
            for d in range(3):
                r = 3 * q + d
                out[(d, *_slices(corner, (nx, ny, nz)))] += self.E * self.KE[r, r] if level == 0 else self.blocks[level][r, r].reshape(nx, ny, nz)
        return out

    def _factor(self, mask: np.ndarray, held: np.ndarray, stiff: np.ndarray):
        """Sparse factors of the coarsest level. A small support may keep a single node there, and the body could turn around
        it; so every held node of the fine grid also acts as a spring on the coarse nodes round it."""
        nx, ny, nz = self.dims[-1]
        i, j, k = (v.ravel() for v in np.meshgrid(range(nx), range(ny), range(nz), indexing="ij"))
        node = lambda a, b, c: (a * (ny + 1) + b) * (nz + 1) + c
        n = (nx + 1) * (ny + 1) * (nz + 1)
        ed = np.concatenate([[node(i + a, j + b, k + c) + d * n for d in range(3)] for a, b, c in CORNERS])      # (24, nel), component first
        K = self.blocks[-1] if len(self.dims) > 1 else self.KE[:, :, None] * self.E.ravel()
        A = sp.coo_matrix((K.astype(np.float64).ravel(), (np.repeat(ed, 24, 0).ravel(), np.tile(ed, (24, 1)).ravel())), shape=(3 * n, 3 * n)).tocsc()
        if len(self.dims) > 1:
            d, *at = np.nonzero(held)
            at, step = np.stack(at, 1), 2 ** (len(self.dims) - 1)
            low = np.minimum(at // step, np.array([nx, ny, nz]) - 1)
            part = at / step - low
            cols = np.stack([node(*(low + np.array(c)).T) + d * n for c in CORNERS], 1)
            weights = np.stack([np.prod(np.where(np.array(c) == 1, part, 1 - part), 1) for c in CORNERS], 1)
            P = sp.csr_matrix((weights.ravel(), cols.ravel(), np.arange(0, 8 * len(d) + 1, 8)), shape=(len(d), 3 * n))
            A = (A + P.T @ sp.diags(stiff[held]) @ P).tocsc()
        free = np.flatnonzero(~mask.ravel())
        A = A[free][:, free]
        A = A + sp.diags(A.diagonal() * 1e-8)
        return free, splu(A, permc_spec="MMD_AT_PLUS_A", options=dict(SymmetricMode=True), diag_pivot_thresh=0.0)

    # ---- cycle -----------------------------------------------------------------------------------------------------
    def _smooth(self, group: str, level: int, b: np.ndarray, x: Optional[np.ndarray]) -> np.ndarray:
        inv, high = self.smoother[(group, level)]
        low = 0.08 * high
        theta, delta = 0.5 * (high + low), 0.5 * (high - low)
        r = b if x is None else b - self._A(group, level, x)
        x = np.zeros_like(b) if x is None else x
        sigma = theta / delta
        rho = 1 / sigma
        d = inv * r / np.float32(theta)
        for q in range(3):
            x = x + d
            if q == 2:
                break
            r = r - self._A(group, level, d)
            new = 1 / (2 * sigma - rho)
            d = np.float32(new * rho) * d + np.float32(2 * new / delta) * inv * r
            rho = new
        return x

    @staticmethod
    def _along(a: np.ndarray, axis: int, up: bool) -> np.ndarray:
        """Linear interpolation (`up`) between the nodes of two levels along one axis, or its transpose."""
        a = np.moveaxis(a, axis, 0)
        if up:
            out = np.empty((2 * a.shape[0] - 1, *a.shape[1:]), a.dtype)
            out[::2] = a
            out[1::2] = 0.5 * (a[1:] + a[:-1])
        else:
            out = a[::2].copy()
            out[:-1] += 0.5 * a[1::2]
            out[1:] += 0.5 * a[1::2]
        return np.moveaxis(out, 0, axis)

    def _cycle(self, group: str, level: int, b: np.ndarray) -> np.ndarray:
        if level == len(self.dims) - 1:
            free, lu = self.coarse[group]
            x = np.zeros(b.size, np.float32)
            x[free] = lu.solve(b.ravel()[free].astype(np.float64))
            return x.reshape(b.shape)
        x = self._smooth(group, level, b, None)
        r = b - self._A(group, level, x)
        for axis in (1, 2, 3):
            r = self._along(r, axis, False)
        r[self.fixed[group][level + 1]] = 0
        e = self._cycle(group, level + 1, r)
        for axis in (1, 2, 3):
            e = self._along(e, axis, True)
        e[self.fixed[group][level]] = 0
        return self._smooth(group, level, b, x + e)

    def solve(self, group: str, f: np.ndarray, x: Optional[np.ndarray] = None, tol: float = 1e-6, most: int = 300) -> np.ndarray:
        """Displacements for the load `f` (3, nx+1, ny+1, nz+1); `x` = first guess."""
        mask = self.fixed[group][0]
        b = np.where(mask, 0.0, f)
        x = np.zeros_like(b) if x is None else np.where(mask, 0.0, x)
        size = float(np.linalg.norm(b))
        self.iterations, self.residual = 0, 0.0
        if size == 0.0:
            return np.zeros_like(b)
        r = b - self._A(group, 0, x)
        p, rz, repairs = None, 1.0, 0
        for _ in range(most):
            if float(np.linalg.norm(r)) / size <= tol:
                break
            z = self._cycle(group, 0, (r / size).astype(np.float32)).astype(np.float64) * size
            new = float(np.vdot(r, z))
            if not np.isfinite(new) or new <= 0.0:                    # an estimate of the smoother was too low: widen it and start again from here
                repairs += 1
                if repairs > 5:
                    break
                for level in range(1, len(self.dims) - 1):
                    inv, top = self.smoother[(group, level)]
                    self.smoother[(group, level)] = (inv, 1.3 * top)
                p, r = None, b - self._A(group, 0, x)
                continue
            p = z if p is None else z + (new / rz) * p
            rz = new
            q = self._A(group, 0, p)
            bend = float(np.vdot(p, q))
            if not np.isfinite(bend) or bend <= 0.0:
                break
            step = rz / bend
            x = x + step * p
            r = r - step * q
            self.iterations += 1
        self.residual = float(np.linalg.norm(r)) / size
        return x

    def energy(self, u: np.ndarray) -> np.ndarray:
        """u^T KE u of every element (stiffness 1), (nx, ny, nz)."""
        nx, ny, nz = self.dims[0]

        def slab(ab):
            a, b = ab
            n, part = (b - a, ny, nz), u[:, a:b + 1]
            U = np.empty((24, *n))
            for q, corner in enumerate(CORNERS):
                U[3 * q:3 * q + 3] = part[(slice(None), *_slices(corner, n))]
            U = U.reshape(24, -1)
            return np.einsum("rn,rn->n", U, self.KE @ U).reshape(n)

        return np.concatenate(list(self.pool.map(slab, self._slabs(nx, ny * nz))), 0)

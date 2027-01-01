"""Largest eigenvalues of A x = mu K x on big voxel models, with a time limit, progress and cancelling.

Used for buckling (A = -K_G, load multiplier = 1/mu) and vibration (A = M, omega^2 = 1/mu). The solver is LOBPCG with a
multigrid preconditioner. Unlike the library version it can be stopped at any moment and then still says something true:
by the Rayleigh principle every value it holds is a lower bound of mu, so 1/mu is an upper bound of the critical multiplier.

`BucklingModel` analyses buckling on the grid of the static check or, for a large model, on a grid 2, 3, ... times
coarser: element stresses are averaged from the fine grid, so no load has to be applied again. Two grids give the
sensitivity to the grid, which is reported.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from biotopo.engine.cancel import check_cancelled

ETA_OK = 0.03                 # relative residual in the energy norm; the eigenvalue error is of the order of its square
BUCKLING_MAX_DOF = 260_000    # grid used for buckling: at most about this many free DOF


class OutOfTime(RuntimeError):
    """The time limit of this step has passed."""


@dataclass
class EigenResult:
    mu: np.ndarray                                    # descending
    vectors: np.ndarray                               # K-orthonormal columns
    eta: np.ndarray                                   # relative residual per value
    iterations: int
    converged: bool
    out_of_time: bool = False


def columns(op: Callable[[np.ndarray], np.ndarray], X: np.ndarray) -> np.ndarray:
    """Operator that takes one vector, applied to every column."""
    return np.stack([op(X[:, j]) for j in range(X.shape[1])], 1)


def largest_eigenpairs(apply_A: Callable[[np.ndarray], np.ndarray], apply_K: Callable[[np.ndarray], np.ndarray],
                       apply_M: Callable[[np.ndarray], np.ndarray], X0: np.ndarray, wanted: int, *, eta_ok: float = ETA_OK,
                       max_it: int = 300, deadline: Optional[float] = None,
                       tell: Optional[Callable[[int, np.ndarray, np.ndarray], None]] = None) -> EigenResult:
    """`apply_A` takes a block, `apply_K` / `apply_M` (operator and preconditioner ~ K^-1) take one vector.

    `deadline` is a `time.perf_counter()` value; when it passes, the current values come back with `out_of_time`.
    """
    def ritz(S: np.ndarray, KS: np.ndarray, AS: np.ndarray, keep: int) -> Tuple[np.ndarray, np.ndarray]:
        d = 1.0 / np.sqrt(np.maximum(np.einsum("ij,ij->j", S, KS), 1e-300))
        G = (S.T @ KS) * d * d[:, None]
        w, Q = np.linalg.eigh(0.5 * (G + G.T))
        good = w > 1e-10 * w[-1]                                                  # directions that the block already holds
        T = d[:, None] * Q[:, good] / np.sqrt(w[good])
        H = T.T @ (S.T @ AS) @ T
        val, C = np.linalg.eigh(0.5 * (H + H.T))
        top = np.argsort(val)[::-1][:keep]
        return val[top], T @ C[:, top]

    def over() -> bool:
        return deadline is not None and time.perf_counter() > deadline

    b = X0.shape[1]
    wanted = min(wanted, b)
    X = np.array(X0, dtype=np.float64)
    KX, AX = columns(apply_K, X), apply_A(X)
    mu, C = ritz(X, KX, AX, b)
    X, KX, AX = X @ C, KX @ C, AX @ C
    P = KP = AP = None
    eta, done, late, it = np.full(len(mu), np.inf), False, False, 0
    for it in range(1, max_it + 1):
        check_cancelled()
        if over():
            late = True
            break
        R = AX - KX * mu
        W = columns(apply_M, R)
        KW = columns(apply_K, W)
        top = max(float(np.abs(mu[:wanted]).max()), 1e-300)
        # |R| in the norm of K^-1, measured with the direction W: it does not depend on the scale of the preconditioner
        eta = np.abs(np.einsum("ij,ij->j", R, W)) / np.sqrt(np.maximum(np.einsum("ij,ij->j", W, KW), 1e-300)) / np.maximum(np.abs(mu), 0.01 * top)
        if tell is not None:
            tell(it, mu, eta)
        if float(eta[:wanted].max()) <= eta_ok:
            done = True
            break
        if over():
            late = True
            break
        C = KX.T @ W
        W, KW = W - X @ C, KW - KX @ C
        AW = apply_A(W)
        parts = [(X, KX, AX), (W, KW, AW)] + ([(P, KP, AP)] if P is not None else [])
        S, KS, AS = (np.concatenate([p[i] for p in parts], 1) for i in range(3))
        nx = X.shape[1]
        mu, C = ritz(S, KS, AS, b)
        P, KP, AP = S[:, nx:] @ C[nx:], KS[:, nx:] @ C[nx:], AS[:, nx:] @ C[nx:]
        X, KX, AX = S @ C, KS @ C, AS @ C
    return EigenResult(mu=mu, vectors=X, eta=eta, iterations=it, converged=done, out_of_time=late)


# ------------------------------------------------------------------------------------------------ buckling on a chosen grid
@dataclass
class _Grid:
    factor: int
    mg: Any
    enodes: np.ndarray
    node_ijk: np.ndarray
    frac: np.ndarray
    group: Optional[np.ndarray]                       # fine element -> element of this grid
    weight: Optional[np.ndarray]
    setup_s: float = 0.0
    modes: Optional[np.ndarray] = None                # block of the last solved case (all DOF), start of the next one
    notes: List[str] = field(default_factory=list)


def _solid_nodes(fem: Any) -> np.ndarray:
    return np.rint((fem.nxyz - fem.nxyz.min(0)) / fem.h_geo).astype(np.int64) + fem.el.min(0)


class BucklingModel:
    """Buckling of a solved static model `fem` (`final_check._VoxelFEM`)."""

    def __init__(self, fem: Any, fixed_dofs: np.ndarray, max_dof: int = BUCKLING_MAX_DOF, parallel: bool = True):
        self.fem, self.fixed = fem, np.asarray(fixed_dofs, dtype=np.int64)
        self.parallel = parallel
        self._grids: Dict[int, _Grid] = {}
        f = 1
        while f < 12 and self._dof_at(f) > max_dof:
            f += 1
        self.fine, self.rough = f, f + 1

    def _dof_at(self, factor: int) -> int:
        from biotopo.engine.voxel_mg_solver import voxel_node_numbering

        return int(self.fem.ndof) if factor == 1 else 3 * len(voxel_node_numbering(np.unique(self.fem.el // factor, axis=0))[1])

    def grid(self, factor: int) -> _Grid:
        if factor in self._grids:
            return self._grids[factor]
        from biotopo.engine.voxel_mg_solver import VoxelMultigrid, voxel_node_numbering

        t0, fem = time.perf_counter(), self.fem
        check_cancelled()
        extra = None
        if factor == 1:
            el, frac, E, fixed = fem.el, fem.frac, fem.E_elem, self.fixed
            group = weight = None
            enodes, node_ijk = voxel_node_numbering(el)
            extra = fem.extra_K
        else:
            el, group = np.unique(fem.el // factor, axis=0, return_inverse=True)
            group = group.reshape(-1)
            n = len(el)
            weight = np.bincount(group, fem.frac, n)
            frac = weight / float(factor) ** 3
            E = np.bincount(group, fem.frac * fem.E_elem, n) / np.maximum(weight, 1e-12)
            enodes, node_ijk = voxel_node_numbering(el)
            axis, node = self.fixed % 3, self.fixed // 3
            at = _solid_nodes(fem)[node] / float(factor)
            fixed = self._hold(node_ijk, axis, (np.rint(at),))
            if self._loose(node_ijk, fixed):                                          # a small support shrank to a point: take the cells around it
                fixed = self._hold(node_ijk, axis, tuple(np.floor(at) + np.asarray(c) for c in np.ndindex(2, 2, 2)))
            if self._loose(node_ijk, fixed):
                raise ValueError("the supports are too small for this coarse grid")
        mg = VoxelMultigrid(el, frac, E, None, fem.h * factor, fixed, ke_unit=fem.KE, extra_K=extra, parallel=self.parallel)
        g = _Grid(factor, mg, enodes, node_ijk, frac, group, weight, time.perf_counter() - t0)
        if factor > 1 and fem.extra_K is not None:
            g.notes.append("sztywność powłoki na rzadkiej siatce")
        self._grids[factor] = g
        return g

    def _hold(self, node_ijk: np.ndarray, axis: np.ndarray, places: Tuple[np.ndarray, ...]) -> np.ndarray:
        out = [self._nearest(node_ijk, p.astype(np.int64)) * 3 + axis for p in places]
        found = np.concatenate([q[q >= 0] for q in out])
        return np.unique(found)

    @staticmethod
    def _loose(node_ijk: np.ndarray, fixed: np.ndarray) -> bool:
        from biotopo.engine.final_check import _rigid_body_check

        return len(fixed) < 6 or _rigid_body_check(node_ijk.astype(float), fixed)[0] is not None

    @staticmethod
    def _nearest(node_ijk: np.ndarray, want: np.ndarray) -> np.ndarray:
        """Index of the grid node at `want`; -1 when the body has no node there."""
        lo, dims = node_ijk.min(0), np.ptp(node_ijk, axis=0) + 1
        key = lambda q: ((q[:, 0] - lo[0]) * dims[1] + (q[:, 1] - lo[1])) * dims[2] + (q[:, 2] - lo[2])  # noqa: E731
        have = key(node_ijk)                                                      # sorted: nodes are numbered lexicographically
        inside = ((want >= lo) & (want < lo + dims)).all(1)
        k = np.where(inside, key(want), -1)
        pos = np.minimum(np.searchsorted(have, k), len(have) - 1)
        return np.where(inside & (have[pos] == k), pos, -1)

    def _start(self, g: _Grid, block: int, u: np.ndarray, rng: np.random.Generator) -> np.ndarray:
        """Block to start from: modes of the previous case, or of the rougher grid, or the deflection with random vectors."""
        free = g.mg.free
        if g.modes is not None:
            X = g.modes[free]
        elif (other := next((q for q in self._grids.values() if q.modes is not None), None)) is not None:
            X = np.stack([self._move(other, g, other.modes[:, j]) for j in range(other.modes.shape[1])], 1)[free]
        else:
            X = np.zeros((len(free), 0))
        X = X[:, :block - 2]                                                         # always some new directions: old modes alone could hide the one that matters now
        if X.shape[1] < block:
            R = rng.standard_normal((len(free), block - X.shape[1]))
            X = np.concatenate([X, columns(g.mg.vcycle, R)], 1)
        return X

    @staticmethod
    def _move(a: _Grid, b: _Grid, v: np.ndarray) -> np.ndarray:
        """Trilinear values of a nodal field of grid `a` at the nodes of grid `b`."""
        p = b.node_ijk * (b.factor / a.factor)
        lo = np.floor(p).astype(np.int64)
        t = p - lo
        out, tot, V = np.zeros((len(p), 3)), np.zeros(len(p)), v.reshape(-1, 3)
        for c in np.ndindex(2, 2, 2):
            c = np.asarray(c)
            w = np.prod(np.where(c == 1, t, 1.0 - t), axis=1)
            idx = BucklingModel._nearest(a.node_ijk, lo + c)
            ok = (idx >= 0) & (w > 0.0)
            out[ok] += w[ok, None] * V[idx[ok]]
            tot[ok] += w[ok]
        return (out / np.maximum(tot, 1e-9)[:, None]).ravel()

    def solve(self, factor: int, stress: np.ndarray, u: np.ndarray, modes: int, *, deadline: Optional[float] = None,
              tell: Optional[Callable[[int, np.ndarray, np.ndarray], None]] = None) -> Dict[str, Any]:
        """Result in the form of `orthotropic_mechanics.solve_linear_buckling`, with `out_of_time` when the limit passed."""
        from biotopo.engine.orthotropic_mechanics import assemble_geometric_stiffness

        t0 = time.perf_counter()
        g = self.grid(factor)
        if g.group is None:
            s = stress
        else:
            s = np.stack([np.bincount(g.group, self.fem.frac * stress[:, c], len(g.frac)) for c in range(6)], 1) / np.maximum(g.weight, 1e-12)[:, None]
        free = g.mg.free
        KG = assemble_geometric_stiffness(g.enodes, s, self.fem.h * factor, len(g.node_ijk), frac=g.frac)[free][:, free]
        block = modes + 3
        X0 = self._start(g, block, u, np.random.default_rng(7))
        r = largest_eigenpairs(lambda X: -(KG @ X), g.mg.apply_K, g.mg.vcycle, X0, modes, deadline=deadline, tell=tell)
        full = np.zeros((3 * len(g.node_ijk), r.vectors.shape[1]))
        full[free] = r.vectors
        g.modes = full
        pos = r.mu > 1e-9 * max(float(np.abs(r.mu).max()), 1e-300)
        sel = np.flatnonzero(pos)[:modes]
        lam = (1.0 / r.mu[sel]).tolist()
        out: Dict[str, Any] = {
            "status": "converged" if r.converged and (len(sel) == modes or not pos.all()) else ("partial" if lam else "failed"),
            "lambdas": lam, "lambda_crit": lam[0] if lam else None, "max_rel_residual": float(np.max(r.eta[sel])) if r.converged and len(sel) else None,
            "n_found": len(lam), "free_dofs": int(len(free)), "method": "lobpcg_mg", "iterations": r.iterations, "time_s": round(time.perf_counter() - t0, 3),
            "h_mm": self.fem.h * factor,
        }
        if r.out_of_time:
            out["out_of_time"] = True
        return out


def extrapolate(fine: float, rough: float, h_fine: float, h_rough: float) -> float:
    """Load multiplier for an infinitely fine grid when the error falls with h^2 (bending of Hex8 elements)."""
    return fine - (rough - fine) / ((h_rough / h_fine) ** 2 - 1.0)

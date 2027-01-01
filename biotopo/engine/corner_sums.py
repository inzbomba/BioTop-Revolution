"""Stresses at the corners of the elements summed at the nodes: one pass over the elements on several cores, for `_VoxelFEM.node_stresses`."""

from __future__ import annotations

from typing import Optional

import numpy as np

from biotopo.engine.cores import check_threads, numba_threads

try:
    from numba import prange
except ImportError:                                                  # pragma: no cover - then `_VoxelFEM` uses its NumPy way
    prange = range


def _sums(u, edof, rows, share, e_h, at_corner, initial, total, slab_ptr):
    # x-slabs of equal parity share no node, so two parallel passes never write to one place at a time
    ns = slab_ptr.shape[0] - 1
    for parity in range(2):
        for q in prange((ns - parity + 1) // 2):
            i = 2 * q + parity
            s = np.empty(6)
            for e in range(slab_ptr[i], slab_ptr[i + 1]):
                for c in range(8):
                    s[:] = 0.0
                    for a in range(24):
                        ua = u[edof[e, a]]
                        for k in range(6):
                            s[k] += at_corner[c, a, k] * ua
                    r = rows[e, c]
                    for k in range(6):
                        t = e_h[e] * s[k]
                        if len(initial):
                            t -= initial[e, k]
                        total[r, k] += t * share[e]


def corner_sums(u: np.ndarray, edof: np.ndarray, rows: np.ndarray, x_of: np.ndarray, share: np.ndarray, e_h: np.ndarray, at_corner: np.ndarray,
                initial: Optional[np.ndarray], count: int) -> Optional[np.ndarray]:
    """(count, 6): sum over the elements of stress x `share` at the rows of their corners; `at_corner` (8, 24, 6): stress of a unit element from its
    displacements. None when numba is missing or the elements are not sorted along x."""
    try:
        from biotopo.engine.voxel_mg_solver import _ONE_AT_A_TIME, _compiled, njit
    except ImportError:                                              # pragma: no cover
        return None
    if njit is None or (np.diff(x_of) < 0).any():
        return None
    global _jit
    if _jit is None:
        _jit = _compiled(_sums, parallel=True)
    total = np.zeros((count, 6))
    ptr = np.searchsorted(x_of, np.arange(int(x_of[-1]) + 2)).astype(np.int64)
    with _ONE_AT_A_TIME, numba_threads(max(1, (check_threads() + 1) // 2)):
        _jit(np.ascontiguousarray(u, np.float64), edof, rows, share, e_h, at_corner, np.zeros((0, 6)) if initial is None else np.ascontiguousarray(np.broadcast_to(initial, (len(edof), 6)), np.float64), total, ptr)
    return total


_jit = None

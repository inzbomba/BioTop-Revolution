"""Distance of every cell to the nearest empty one, on several cores: the same numbers as `scipy.ndimage.distance_transform_edt`.

Squared distances between cells are whole numbers, so they are computed exactly (Meijster 2000: one axis after another, the
lines of an axis do not depend on each other); only the root is rounded, as in scipy.
"""

from __future__ import annotations

import numpy as np

from biotopo.engine.cores import numba_threads

try:
    from numba import njit, prange
except ImportError:                                                  # pragma: no cover - then scipy does it
    njit = None
    prange = range

SMALL = 300_000                                                      # cells: below this scipy is quick enough


def _line(g, n, s, t, out):
    """out[u] = min over i of (u - i)^2 + g[i]; `s`, `t`: work arrays."""
    q = 0
    s[0] = t[0] = 0
    for u in range(1, n):
        while q >= 0 and (t[q] - s[q]) ** 2 + g[s[q]] > (t[q] - u) ** 2 + g[u]:
            q -= 1
        if q < 0:
            q = 0
            s[0] = u
            t[0] = 0
        else:
            i = s[q]
            w = 1 + (u * u - i * i + g[u] - g[i]) // (2 * (u - i))
            if w < n:
                q += 1
                s[q] = u
                t[q] = w
    for u in range(n - 1, -1, -1):
        out[u] = (u - s[q]) ** 2 + g[s[q]]
        if u == t[q]:
            q -= 1


def _squares(full, sq):
    nx, ny, nz = full.shape
    far = nx + ny + nz
    for x in prange(nx):
        g, out = np.empty(ny, np.int64), np.empty(ny, np.int64)
        s, t = np.empty(ny, np.int64), np.empty(ny, np.int64)
        for y in range(ny):
            d = far
            for z in range(nz):
                d = min(d + 1, far) if full[x, y, z] else 0
                sq[x, y, z] = d
            d = far
            for z in range(nz - 1, -1, -1):
                d = min(d + 1, far) if full[x, y, z] else 0
                k = min(d, sq[x, y, z])
                sq[x, y, z] = k * k
        for z in range(nz):
            for y in range(ny):
                g[y] = sq[x, y, z]
            _line(g, ny, s, t, out)
            for y in range(ny):
                sq[x, y, z] = out[y]
    for y in prange(ny):
        g, out = np.empty((nz, nx), np.int64), np.empty(nx, np.int64)
        s, t = np.empty(nx, np.int64), np.empty(nx, np.int64)
        for x in range(nx):
            for z in range(nz):
                g[z, x] = sq[x, y, z]
        for z in range(nz):
            _line(g[z], nx, s, t, out)
            for x in range(nx):
                g[z, x] = out[x]
        for x in range(nx):
            for z in range(nz):
                sq[x, y, z] = g[z, x]


if njit is not None:
    from biotopo.engine.voxel_mg_solver import _ONE_AT_A_TIME, _compiled

    _line = _compiled(_line)
    _squares_jit = _compiled(_squares, parallel=True)


def distance(full: np.ndarray) -> np.ndarray:
    full = np.ascontiguousarray(full, dtype=bool)
    if njit is None or full.ndim != 3 or full.size < SMALL or max(full.shape) > 20_000 or full.all():
        from scipy.ndimage import distance_transform_edt

        return distance_transform_edt(full)
    from biotopo.engine.cores import check_threads

    sq = np.empty(full.shape, np.int32)
    with _ONE_AT_A_TIME, numba_threads(check_threads()):
        _squares_jit(full, sq)
    return np.sqrt(sq)

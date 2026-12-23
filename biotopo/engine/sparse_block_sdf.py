"""Opt-in narrow-band SDF on 8³ sample bricks, in (x, y, z) order.

D17: brick storage and one-window extraction. D19: windowed extraction with
seam welding, a sampling guard for the Lipschitz / coarse-error contract and
:func:`extract_sdf_mesh`, an off-by-default entry point that falls back to
the dense path.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from math import prod
import sys
from typing import Callable

import numpy as np

_BLOCK = 8
_Key = tuple[int, int, int]
_Window = tuple[slice, slice, slice]
_Evaluator = Callable[[np.ndarray], np.ndarray]
_EPS32 = float(np.finfo(np.float32).eps)
_OFFSETS = np.indices((_BLOCK,) * 3).reshape(3, -1).T


def _sample(fn: _Evaluator, points: np.ndarray) -> np.ndarray:
    values = np.asarray(fn(points), dtype=np.float32)
    if values.shape != (len(points),) or not np.isfinite(values).all():
        raise ValueError("SDF evaluator must return one finite value per point")
    return values


def _brick_samples(fn: _Evaluator, axes: tuple, keys: np.ndarray) -> np.ndarray:
    """All 8³ samples of each brick key, (len(keys), 512), padding clamped."""
    indices = (keys[:, None, :] * _BLOCK + _OFFSETS).reshape(-1, 3)
    points = np.column_stack([a[np.minimum(i, len(a) - 1)] for a, i in zip(axes, indices.T)])
    return _sample(fn, points).reshape(len(keys), -1)


class _Audit:
    """Contract evidence gathered for ``safe_evaluate_from_coarse``."""

    def __init__(self, lipschitz: float, coarse_error: float, tolerance: float):
        self.lipschitz, self.coarse_error, self.tol = float(lipschitz), float(coarse_error), float(tolerance)
        self.fine_slope, self.fine_violations, self.fine_pairs = 0.0, 0, 0

    def start(self, grid: SparseBlockGrid, centres: list, shape: tuple) -> None:
        self.grid, self.centres = grid, centres
        self.coarse = np.empty(shape, dtype=np.float32)
        self.margin = np.empty(shape)  # > 0 exactly when the brick was rejected

    def _limit(self, dist, a, b, extra=0.0):
        # Allowed |a - b| for points ``dist`` apart, float32 rounding included.
        return self.lipschitz * dist * (1 + self.tol) + extra + 8 * _EPS32 * np.maximum(np.abs(a), np.abs(b))

    def fine_slopes(self, keys: np.ndarray, samples: np.ndarray) -> None:
        values = samples.reshape(len(keys), *(_BLOCK,) * 3).astype(float)
        for axis, coords in enumerate(self.grid.axes):
            idx = np.minimum(keys[:, axis, None] * _BLOCK + np.arange(_BLOCK), len(coords) - 1)
            shape = [len(keys), 1, 1, 1]
            shape[axis + 1] = _BLOCK - 1
            step = np.diff(coords[idx], axis=1).reshape(shape)  # 0 between padding copies
            lo = np.take(values, np.arange(_BLOCK - 1), axis=axis + 1)
            hi = np.take(values, np.arange(1, _BLOCK), axis=axis + 1)
            jump = np.abs(hi - lo)
            valid = np.broadcast_to(step > 0, jump.shape)
            if not valid.any():
                continue
            dist = np.where(step > 0, step, 1.0)
            self.fine_slope = max(self.fine_slope, float((jump / dist)[valid].max()))
            self.fine_violations += int(np.count_nonzero(valid & (jump > self._limit(dist, lo, hi))))
            self.fine_pairs += int(np.count_nonzero(valid))

    def finish(
        self,
        fine_eval_fn: _Evaluator,
        probe_blocks: int,
        rng: np.random.Generator,
        *,
        early_abort: bool = False,
    ) -> dict:
        grid, coarse, ce = self.grid, self.coarse.astype(float), self.coarse_error
        if early_abort and self.fine_violations > 0:
            return {
                "fallback_recommended": True,
                "reasons": ["fine_lipschitz"],
                "early_aborted": True,
                "lipschitz": self.lipschitz, "coarse_error": ce, "band": grid.band, "tolerance": self.tol,
                "bricks_total": int(coarse.size), "bricks_fine_sampled": int(np.count_nonzero(self.margin <= 0)),
                "bricks_active": len(grid.blocks),
                "fine_max_slope": self.fine_slope, "fine_violations": self.fine_violations,
                "fine_pairs_checked": self.fine_pairs,
                "coarse_max_slope": 0.0, "coarse_violations": 0,
                "coarse_error_observed": 0.0, "coarse_error_violations": 0,
                "coarse_error_probes": 0,
                "probed_rejected_bricks": 0, "missed_surface_bricks": 0,
            }
        coarse_slope, coarse_bad = 0.0, 0
        for axis in range(3):
            n = coarse.shape[axis]
            if n < 2:
                continue
            shape = [1, 1, 1]
            shape[axis] = n - 1
            dist = np.diff(self.centres[axis]).reshape(shape)
            a, b = np.take(coarse, np.arange(n - 1), axis=axis), np.take(coarse, np.arange(1, n), axis=axis)
            jump = np.abs(b - a)
            coarse_slope = max(coarse_slope, float(((jump - 2 * ce) / dist).max()))
            coarse_bad += int(np.count_nonzero(jump > self._limit(dist, a, b, 2 * ce)))

        margin = self.margin.ravel()
        rejected = np.flatnonzero(margin > 0)
        near = rejected[np.argsort(margin[rejected], kind="stable")[:probe_blocks]]
        rest = np.setdiff1d(rejected, near)
        far = rng.choice(rest, size=min(probe_blocks, len(rest)), replace=False) if len(rest) else rest
        probed = np.concatenate([near, far]).astype(np.int64)
        missed = 0
        for start in range(0, len(probed), 32):
            keys = np.column_stack(np.unravel_index(probed[start:start + 32], coarse.shape))
            samples = _brick_samples(fine_eval_fn, grid.axes, keys)
            self.fine_slopes(keys, samples)
            sign = grid.inside[tuple(keys.T)]
            lost = (np.min(np.abs(samples), axis=1) <= grid.band) | np.any((samples < 0) != sign[:, None], axis=1)
            missed += int(np.count_nonzero(lost))

        sampled = np.flatnonzero(margin <= 0)
        picked = rng.choice(sampled, size=min(probe_blocks, len(sampled)), replace=False) if len(sampled) else sampled
        ids = np.concatenate([probed, picked]).astype(np.int64)
        err_max, err_bad = 0.0, 0
        for start in range(0, len(ids), 4096):
            ijk = np.unravel_index(ids[start:start + 4096], coarse.shape)
            fine = _sample(fine_eval_fn, np.column_stack([c[i] for c, i in zip(self.centres, ijk)])).astype(float)
            approx = coarse[ijk]
            err = np.abs(approx - fine)
            err_max = max(err_max, float(err.max()))
            allowed = ce * (1 + self.tol) + 8 * _EPS32 * np.maximum(np.abs(approx), np.abs(fine))
            err_bad += int(np.count_nonzero(err > allowed))

        reasons = [name for name, bad in (("fine_lipschitz", self.fine_violations), ("coarse_lipschitz", coarse_bad),
                                          ("coarse_error", err_bad), ("missed_surface", missed)) if bad]
        return {
            "fallback_recommended": bool(reasons), "reasons": reasons,
            "lipschitz": self.lipschitz, "coarse_error": ce, "band": grid.band, "tolerance": self.tol,
            "bricks_total": int(coarse.size), "bricks_fine_sampled": int(len(sampled)),
            "bricks_active": len(grid.blocks),
            "fine_max_slope": self.fine_slope, "fine_violations": self.fine_violations,
            "fine_pairs_checked": self.fine_pairs,
            "coarse_max_slope": coarse_slope, "coarse_violations": coarse_bad,
            "coarse_error_observed": err_max, "coarse_error_violations": err_bad,
            "coarse_error_probes": int(len(ids)),
            "probed_rejected_bricks": int(len(probed)), "missed_surface_bricks": missed,
        }


@dataclass(slots=True)
class SparseBlockGrid:
    """Only active bricks own fine samples. Far bricks retain one sign each."""

    axes: tuple[np.ndarray, np.ndarray, np.ndarray]
    blocks: dict[_Key, np.ndarray]
    inside: np.ndarray
    band: float

    @property
    def shape(self) -> _Key:
        return tuple(map(len, self.axes))

    @classmethod
    def evaluate_from_coarse(
        cls, coarse_eval_fn: _Evaluator, fine_eval_fn: _Evaluator,
        xs: np.ndarray, ys: np.ndarray, zs: np.ndarray, *,
        band_voxels: float = 2, coarse_error: float = 0.0, lipschitz: float = 1.0,
    ) -> SparseBlockGrid:
        """Sample a 1-Lipschitz signed distance, negative inside.

        Both callbacks take (N, 3) world coordinates. ``coarse_error`` must
        bound the coarse absolute error at brick centres in world units. The
        band is measured in units of the largest axis step; at least one
        step ensures both endpoints of every zero-crossing edge are exact.
        Partial final bricks repeat their last sample for padding.

        ``lipschitz`` (D19, default 1) declares a known bound ``L`` on the
        field's slope for fields that are not true distances. Rejection then
        uses ``band + L * half-diagonal + coarse_error`` and the band must
        cover ``L`` steps (``band_voxels >= L``). It is a declaration, not a
        check; see :meth:`safe_evaluate_from_coarse`.
        """
        return cls._evaluate(coarse_eval_fn, fine_eval_fn, (xs, ys, zs),
                             band_voxels, coarse_error, lipschitz, None)

    @classmethod
    def _evaluate(
        cls, coarse_eval_fn: _Evaluator, fine_eval_fn: _Evaluator, raw_axes: tuple,
        band_voxels: float, coarse_error: float, lipschitz: float, audit: _Audit | None,
        early_abort: bool = False,
    ) -> SparseBlockGrid:
        axes = tuple(np.array(a, dtype=float, copy=True) for a in raw_axes)
        for a in axes:
            if a.ndim != 1 or len(a) < 2 or not np.isfinite(a).all() or np.any(np.diff(a) <= 0):
                raise ValueError("expected three finite, strictly increasing axes")
        if not np.isfinite(band_voxels) or band_voxels < 1 or not np.isfinite(coarse_error) or coarse_error < 0:
            raise ValueError("band_voxels must be >= 1 and coarse_error >= 0")
        if not np.isfinite(lipschitz) or lipschitz <= 0 or band_voxels < lipschitz:
            raise ValueError("lipschitz must be positive and covered by band_voxels")
        band = float(band_voxels * max(np.diff(a).max() for a in axes))
        starts = [np.arange(0, len(a), _BLOCK) for a in axes]
        spans = [a[np.minimum(s + _BLOCK - 1, len(a) - 1)] - a[s] for a, s in zip(axes, starts)]
        centres = [a[s] + d / 2 for a, s, d in zip(axes, starts, spans)]
        shape = tuple(map(len, starts))
        grid = cls(axes, {}, np.empty(shape, dtype=bool), band)
        if audit is not None:
            audit.start(grid, centres, shape)
        # Distance cannot change by more than L times half the brick diagonal.
        # Batch both passes, never constructing a fine-domain mask or XYZ.
        aborted = False
        for first in range(0, prod(shape), 4096):
            ids = np.arange(first, min(first + 4096, prod(shape)))
            ijk = np.unravel_index(ids, shape)
            points = np.column_stack([c[i] for c, i in zip(centres, ijk)])
            phi = _sample(coarse_eval_fn, points)
            grid.inside[ijk] = phi < 0
            radius = np.sqrt(sum(d[i] ** 2 for d, i in zip(spans, ijk))) / 2
            bound = (band + lipschitz * radius + coarse_error) * (1 + 4 * np.finfo(np.float32).eps)
            if audit is not None:
                audit.coarse[ijk] = phi
                audit.margin[ijk] = np.abs(phi) - bound
            candidates = np.column_stack(ijk)[np.abs(phi) <= bound]
            for start in range(0, len(candidates), 32):
                keys = candidates[start:start + 32]
                samples = _brick_samples(fine_eval_fn, axes, keys)
                if audit is not None:
                    audit.fine_slopes(keys, samples)
                # A loose coarse bound may even predict the wrong far sign.
                grid.inside[tuple(keys.T)] = samples[:, 0] < 0
                active = np.min(np.abs(samples), axis=1) <= band
                for key, values in zip(keys[active], samples[active]):
                    grid.blocks[tuple(map(int, key))] = values.reshape((_BLOCK,) * 3).copy()
                if audit is not None and early_abort and audit.fine_violations > 0:
                    aborted = True
                    break
            if aborted:
                break
        return grid

    @classmethod
    def safe_evaluate_from_coarse(
        cls, coarse_eval_fn: _Evaluator, fine_eval_fn: _Evaluator,
        xs: np.ndarray, ys: np.ndarray, zs: np.ndarray, *,
        band_voxels: float = 2, coarse_error: float = 0.0, lipschitz: float = 1.0,
        probe_blocks: int = 64, tolerance: float = 0.01, seed: int = 0,
        early_abort: bool = False,
    ) -> tuple[SparseBlockGrid, dict]:
        """:meth:`evaluate_from_coarse` plus control sampling of its contract.

        Returns ``(grid, report)``. ``report["fallback_recommended"]`` is True
        when any check contradicts the declared ``lipschitz``/``coarse_error``:
        axis slopes inside every finely sampled brick, slopes between
        neighbouring coarse centres (``+ 2 * coarse_error``), the coarse error
        at probed brick centres, and full fine sampling of ``probe_blocks``
        rejected bricks closest to the rejection bound plus as many random
        ones (surface or wrong sign there = material the grid would lose).
        Checks are evidence, not proof: an unprobed rejected brick can still
        hide a violation. ``tolerance`` is relative, plus float32 rounding.
        """
        if isinstance(probe_blocks, bool) or int(probe_blocks) != probe_blocks or probe_blocks < 0:
            raise ValueError("probe_blocks must be a non-negative integer")
        if not np.isfinite(tolerance) or tolerance < 0:
            raise ValueError("tolerance must be >= 0")
        audit = _Audit(lipschitz, coarse_error, tolerance)
        grid = cls._evaluate(coarse_eval_fn, fine_eval_fn, (xs, ys, zs),
                             band_voxels, coarse_error, lipschitz, audit, early_abort=early_abort)
        return grid, audit.finish(
            fine_eval_fn, int(probe_blocks), np.random.default_rng(seed), early_abort=early_abort
        )

    @property
    def memory_bytes(self) -> int:
        """Retained CPython size including owning arrays, dictionary and keys.

        Counts even shared integer key components per occurrence (upper
        estimate); excludes temporary evaluation and extraction workspace.
        """
        size = sum(map(sys.getsizeof, (self, self.axes, *self.axes, self.inside, self.band, self.blocks)))
        return size + sum(sys.getsizeof(k) + sum(map(sys.getsizeof, k)) + sys.getsizeof(v)
                          for k, v in self.blocks.items())

    def _bounds(self, window: _Window | None) -> tuple[_Key, _Key]:
        if window is None:
            return (0, 0, 0), self.shape
        if len(window) != 3 or any(s.step not in (None, 1) for s in window):
            raise ValueError("expected three unit-stride slices")
        lo, hi, _ = zip(*(s.indices(n) for s, n in zip(window, self.shape)))
        return lo, hi

    def to_dense(self, window: _Window | None = None) -> np.ndarray:
        """Materialize just the requested window; far values are ±2*band."""
        lo, hi = self._bounds(window)
        indices = np.ix_(*(np.arange(a, b) // _BLOCK for a, b in zip(lo, hi)))
        far = np.float32(2 * self.band)
        out = np.where(self.inside[indices], -far, far)
        for key, block in self.blocks.items():
            origin = tuple(i * _BLOCK for i in key)
            if any(o >= b or o + _BLOCK <= a for o, a, b in zip(origin, lo, hi)):
                continue
            dst = tuple(slice(max(0, o - a), o + _BLOCK - a) for o, a in zip(origin, lo))
            src = tuple(slice(max(0, a - o), b - o) for o, a, b in zip(origin, lo, hi))
            out[dst] = block[src]
        return out

    def marching_cubes(self, window: _Window | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Zero mesh (world vertices, faces) in one stitched sample window.

        Defaults to the active bounding box. A window cutting through the
        surface deliberately leaves it open at that window's boundary.
        """
        from skimage.measure import marching_cubes

        if window is None and self.blocks:
            keys = np.asarray(list(self.blocks))
            window = tuple(slice(i * _BLOCK, (j + 1) * _BLOCK) for i, j in zip(keys.min(0), keys.max(0)))
        if not self.blocks:
            return np.empty((0, 3)), np.empty((0, 3), dtype=np.int32)
        lo, hi = self._bounds(window)
        field = self.to_dense(window)
        if min(field.shape) < 2 or not field.min() <= 0 < field.max():
            return np.empty((0, 3)), np.empty((0, 3), dtype=np.int32)
        vertices, faces, _, _ = marching_cubes(field, level=0, allow_degenerate=False)
        world = np.column_stack([np.interp(v, np.arange(b - a), axis[a:b])
                                 for v, axis, a, b in zip(vertices.T, self.axes, lo, hi)])
        return world, faces

    def _window_field(self, lo: _Key, hi: _Key) -> np.ndarray:
        """``to_dense`` for samples ``lo:hi`` looking up only the bricks inside."""
        far = np.float32(2 * self.band)
        out = np.where(self.inside[np.ix_(*(np.arange(a, b) // _BLOCK for a, b in zip(lo, hi)))], -far, far)
        for key in product(*(range(a // _BLOCK, (b - 1) // _BLOCK + 1) for a, b in zip(lo, hi))):
            block = self.blocks.get(key)
            if block is None:
                continue
            origin = tuple(i * _BLOCK for i in key)
            dst = tuple(slice(max(0, o - a), o + _BLOCK - a) for o, a in zip(origin, lo))
            src = tuple(slice(max(0, a - o), b - o) for o, a, b in zip(origin, lo, hi))
            out[dst] = block[src]
        return out

    def marching_cubes_streaming(self, chunk_blocks: int = 4) -> tuple[np.ndarray, np.ndarray]:
        """Zero mesh (world vertices, int32 faces) without a full dense field.

        Cells are split into windows of ``chunk_blocks`` bricks per axis, each
        read with a one-sample halo so a window boundary is a shared sample
        plane. Seam vertices are welded by their exact global index position:
        both windows interpolate the same edge from the same two samples. The
        surface is that of ``to_dense()`` over the whole domain (open where
        it meets the domain boundary). Windows without active bricks are
        skipped unless their far signs disagree (a broken contract). Samples
        within ``1e-3`` of the smallest step from zero move away from it, sign
        kept and 0 counted inside as skimage does, so no vertex sits exactly
        on a sample (such vertices could not be welded by position).
        Peak memory: one window, seam table, output mesh (twice, on concat).
        """
        from skimage.measure import marching_cubes

        if isinstance(chunk_blocks, bool) or int(chunk_blocks) != chunk_blocks or chunk_blocks < 1:
            raise ValueError("chunk_blocks must be a positive integer")
        step = int(chunk_blocks) * _BLOCK
        n = self.shape
        active = np.zeros(self.inside.shape, dtype=bool)
        if self.blocks:
            active[tuple(np.asarray(list(self.blocks)).T)] = True
        snap = np.float32(1e-3 * min(np.diff(a).min() for a in self.axes))
        index_axes = [np.arange(m, dtype=float) for m in n]
        seam: dict[tuple[float, float, float], int] = {}
        vertices: list[np.ndarray] = []
        faces: list[np.ndarray] = []
        count = 0
        for x0 in range(0, n[0] - 1, step):
            seam = {k: v for k, v in seam.items() if k[0] >= x0}  # earlier slabs are closed
            for y0, z0 in product(range(0, n[1] - 1, step), range(0, n[2] - 1, step)):
                lo = (x0, y0, z0)
                hi = tuple(min(a + step + 1, m) for a, m in zip(lo, n))
                bricks = tuple(slice(a // _BLOCK, (b - 1) // _BLOCK + 1) for a, b in zip(lo, hi))
                if not active[bricks].any():
                    signs = self.inside[bricks]
                    if signs.all() or not signs.any():
                        continue
                field = self._window_field(lo, hi)
                np.copyto(field, np.minimum(field, -snap), where=field <= 0)
                np.copyto(field, np.maximum(field, snap), where=field > 0)
                if not field.min() < 0 < field.max():
                    continue
                local, tri, _, _ = marching_cubes(field, level=0, allow_degenerate=False)
                del field
                g = local.astype(float) + lo
                on_seam = np.zeros(len(g), dtype=bool)
                for axis in range(3):
                    if lo[axis] > 0:
                        on_seam |= g[:, axis] == lo[axis]
                    if hi[axis] < n[axis]:
                        on_seam |= g[:, axis] == hi[axis] - 1
                rows = np.flatnonzero(on_seam)
                keys = list(map(tuple, g[rows].tolist()))
                known = np.fromiter((seam.get(k, -1) for k in keys), dtype=np.int64, count=len(keys))
                fresh = ~on_seam
                fresh[rows[known < 0]] = True
                order = np.flatnonzero(fresh)
                ids = np.empty(len(g), dtype=np.int64)
                ids[order] = count + np.arange(len(order))
                ids[rows[known >= 0]] = known[known >= 0]
                for key, row, old in zip(keys, rows.tolist(), known.tolist()):
                    if old < 0:
                        seam[key] = int(ids[row])
                count += len(order)
                if count >= np.iinfo(np.int32).max:
                    raise OverflowError("mesh exceeds int32 vertex indices")
                vertices.append(np.column_stack([np.interp(g[order, a], index_axes[a], self.axes[a]) for a in range(3)]))
                faces.append(ids[tri].astype(np.int32))
        if not faces:
            return np.empty((0, 3)), np.empty((0, 3), dtype=np.int32)
        return np.concatenate(vertices), np.concatenate(faces)


def _dense_marching_cubes(fn: _Evaluator, axes: tuple) -> tuple[np.ndarray, np.ndarray]:
    """Dense reference path: full float32 field in x slabs, one skimage call."""
    from skimage.measure import marching_cubes

    field = np.empty(tuple(map(len, axes)), dtype=np.float32)
    for i in range(0, len(axes[0]), 8):
        xyz = np.meshgrid(axes[0][i:i + 8], *axes[1:], indexing="ij")
        field[i:i + 8] = _sample(fn, np.stack(xyz, axis=-1).reshape(-1, 3)).reshape(xyz[0].shape)
    if not field.min() <= 0 < field.max():
        return np.empty((0, 3)), np.empty((0, 3), dtype=np.int32)
    local, faces, _, _ = marching_cubes(field, level=0, allow_degenerate=False)
    del field
    world = np.column_stack([np.interp(v, np.arange(len(a)), a) for v, a in zip(local.T, axes)])
    return world, faces


def extract_sdf_mesh(
    fine_eval_fn: _Evaluator, xs: np.ndarray, ys: np.ndarray, zs: np.ndarray, *,
    use_sparse: bool = False, coarse_eval_fn: _Evaluator | None = None,
    band_voxels: float = 2, coarse_error: float = 0.0, lipschitz: float = 1.0,
    chunk_blocks: int = 4, guard: bool = True, probe_blocks: int = 64, seed: int = 0,
    early_abort: bool = False, skip_dense_on_fallback: bool = False,
) -> tuple[np.ndarray, np.ndarray, dict]:
    """Zero mesh of an SDF callback; brick path opt-in, dense path otherwise.

    ``use_sparse=False`` (default) evaluates the full float32 field and runs
    one marching cubes. ``use_sparse=True`` builds the brick grid (guarded
    unless ``guard=False``) and extracts with :meth:`marching_cubes_streaming`;
    when the guard recommends a fallback the grid is dropped and the dense
    path runs (unless ``skip_dense_on_fallback=True``). ``info["path"]`` is
    ``"dense"``, ``"dense_fallback"`` or ``"sparse_streaming"``; ``info["guard"]``
    holds the guard report.
    """
    axes = tuple(np.asarray(a, dtype=float) for a in (xs, ys, zs))
    if not use_sparse:
        return (*_dense_marching_cubes(fine_eval_fn, axes), {"path": "dense", "guard": None})
    coarse = fine_eval_fn if coarse_eval_fn is None else coarse_eval_fn
    options = dict(band_voxels=band_voxels, coarse_error=coarse_error, lipschitz=lipschitz)
    if guard:
        grid, report = SparseBlockGrid.safe_evaluate_from_coarse(
            coarse, fine_eval_fn, *axes, probe_blocks=probe_blocks, seed=seed,
            early_abort=early_abort, **options)
    else:
        grid, report = SparseBlockGrid.evaluate_from_coarse(coarse, fine_eval_fn, *axes, **options), None
    if report is not None and report["fallback_recommended"]:
        del grid
        if skip_dense_on_fallback:
            return (
                np.empty((0, 3)),
                np.empty((0, 3), dtype=np.int32),
                {"path": "dense_fallback", "guard": report},
            )
        return (*_dense_marching_cubes(fine_eval_fn, axes), {"path": "dense_fallback", "guard": report})
    vertices, faces = grid.marching_cubes_streaming(chunk_blocks)
    return vertices, faces, {"path": "sparse_streaming", "guard": report, "memory_bytes": grid.memory_bytes}

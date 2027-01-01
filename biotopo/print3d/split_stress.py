"""Stresses on the parts of a divided model: the field of the undivided body shown on every part, cut faces included.

The joints were not calculated: a part carries the colours the whole body has in the same place. One scale for all parts.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Sequence, Tuple

import numpy as np
import trimesh


def stress_at(field: Dict[str, Any], points: np.ndarray) -> np.ndarray:
    """Von Mises stress in MPa at points of the body, between the cells; empty cells take the value of the nearest full one.

    `solid` says which cells hold material; without it only cells with no stress at all are taken for empty."""
    from scipy.ndimage import distance_transform_edt, map_coordinates

    s = np.nan_to_num(np.asarray(field["principal_sigmas_3d"], dtype=np.float64))
    vm = np.sqrt(np.maximum(0.5 * ((s[..., 0] - s[..., 1]) ** 2 + (s[..., 1] - s[..., 2]) ** 2 + (s[..., 2] - s[..., 0]) ** 2), 0.0))
    solid = np.asarray(field["solid"]) > 0.5 if field.get("solid") is not None else vm > 1e-9 * max(float(vm.max()), 1e-30)
    if not solid.any():
        return np.zeros(len(points))
    vm = vm[tuple(distance_transform_edt(~solid, return_distances=False, return_indices=True))]
    lo, hi = (np.array([b[k] for b in field["bounds_mm"]], dtype=np.float64) for k in (0, 1))
    at = (np.asarray(points, dtype=np.float64) - lo) / (hi - lo) * vm.shape - 0.5
    return map_coordinates(vm, at.T, order=1, mode="nearest")


def colour_parts(parts: Sequence[Tuple[int, trimesh.Trimesh]], whole: trimesh.Trimesh, field: Dict[str, Any], folder: Path, to_colour: Callable[..., np.ndarray]) -> List[Tuple[int, Path]]:
    """Write part_XX_stress.ply for every part; the scale is the one of the whole body."""
    skin = stress_at(field, np.asarray(whole.vertices))
    edge = float(np.max(whole.extents)) / 70.0
    out = []
    for i, tm in parts:
        v, f = np.asarray(tm.vertices), np.asarray(tm.faces)
        if len(f) < 400_000:                                               # large flat faces of a cut would otherwise get one colour
            v, f = trimesh.remesh.subdivide_to_size(v, f, max_edge=max(edge, float(np.ptp(v, axis=0).max()) / 60.0), max_iter=12)
        mesh = trimesh.Trimesh(v, f, process=False)
        mesh.visual.vertex_colors = to_colour(stress_at(field, v), ref_values=skin)
        path = folder / f"part_{i:02d}_stress.ply"
        tmp = folder / f".part_{i:02d}_stress.{uuid.uuid4().hex[:8]}.ply"
        mesh.export(str(tmp))
        tmp.replace(path)
        out.append((i, path))
    return out


"""How far every point of the picture moves in the check of a building with thin sheets: read from the displacements that the check has already
computed, nothing is solved here. For the view “Flex” (`/api/atlas/body`)."""

from __future__ import annotations

import logging
from typing import Any, List, Optional, Sequence

import numpy as np

logger = logging.getLogger(__name__)


def moved_at(skin: Any, points: np.ndarray, nearest: np.ndarray, us: Sequence[np.ndarray], names: List[str], case: Optional[str]) -> np.ndarray:
    """Displacements [mm of the real thing] at `points`. `nearest`: the triangle or, counted on from them, the bar of the model next to each point."""
    import trimesh

    nodal = np.asarray(us[names.index(case) if case in names else 0], float)[:, :3]
    out, n_tri = np.zeros((len(points), 3), np.float32), len(skin.model.tri)
    for sheet in (True, False):
        rows = np.flatnonzero((nearest < n_tri) == sheet)
        if not len(rows):
            continue
        nodes = skin.model.tri[nearest[rows]] if sheet else skin.model.bar[nearest[rows] - n_tri]
        c = skin.at[nodes]
        if sheet:
            w = np.clip(trimesh.triangles.points_to_barycentric(c, trimesh.triangles.closest_point(c, points[rows])), 0.0, 1.0)
            w /= np.maximum(w.sum(1, keepdims=True), 1e-30)
        else:
            e = c[:, 1] - c[:, 0]
            t = np.clip(np.einsum("ij,ij->i", points[rows] - c[:, 0], e) / np.maximum(np.einsum("ij,ij->i", e, e), 1e-300), 0.0, 1.0)
            w = np.c_[1.0 - t, t]
        out[rows] = np.einsum("ij,ijk->ik", w, nodal[nodes])
    return out


def for_the_picture(*args: Any) -> dict:
    """{"u_mm": …}, or nothing: the picture of the bending is not worth losing the verdict, but its loss is told in the log."""
    try:
        return {"u_mm": moved_at(*args)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("No picture of the bending for this check: %s", exc, exc_info=True)
        return {}

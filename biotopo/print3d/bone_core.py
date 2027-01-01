"""A spongy middle for a finished part, dense where the forces are (Wolff's law), written into the part itself: full skin, full joints, necks and screw holes, open marrow elsewhere.

A slicer fills every part of a print in the same way and leaves thin necks empty. Here the hollows are in the file, so the part is
printed with 100% infill. Everything is made in the position in which the part lies on the bed (`matrix`, model -> bed):

* density follows the stress of the check of the body; where there is none, or its grid is too coarse, a rule of thumb from the shape of the part;
* the trabeculae are the walls of a spinodoid (`bionic_sdf.spinodoid_waves`, the same waves as in the core of the generator). They run along the
  forces as far as the printer allows: a leg lying on the bed gets upright walls along the leg, and a hollow closes upwards like a pointed arch;
* a hollow never touches the skin, so the outside and the joints stay exactly as they were.

All lengths in mm.
"""

from __future__ import annotations

import math
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter, label, map_coordinates
from scipy.special import erfinv

from biotopo.engine.cancel import check_cancelled
from biotopo.engine.bionic_sdf import spinodoid_waves
from biotopo.engine.final_check import voxelize_mesh

MOST_VOXELS = 14_000_000     # of the box round a part: about 1.5 GB at the peak
LINE = 1.05                  # width of an extruded line in nozzles
SKIN_LINES = 3               # as many outlines as a slicer gives by default
LEAN_DEG = 22.0              # how far a family of walls may lean from the vertical; its waves lean a little more
WAVE_LEAN = 0.18
WAVES = 36
UPRIGHT = 0.3                # walls of a lying branch: how far their waves may point up or down (sine)
# Chosen on voxel models of a root 73 mm high pushed sideways: hollows right under the skin cost twice as much stiffness as the same hollows in the middle.
LEAST = 0.1                  # density of the marrow when lightest
PORES = 5.5                  # pores across a thick place
SLIM = 0.8                   # how fast the guessed stress falls with the thickness of a branch
RIM_WIDE = (0.6, 2.0)        # how deep under the skin the sponge is denser, in pores: lightest, strongest
BRIDGE_NOZZLES = 5.0         # a flat ceiling this wide is bridged by any printer that extrudes plastic
FINEST = {"sla": 0.8, "sls": 1.0}                 # thinnest trabecula that survives washing or blowing out
WIDE_MESH = {"sla": 6.0, "sls": 9.0}              # finer sponge would keep the resin or the powder
DRAIN_MM = {"sla": 3.5, "sls": 5.0}               # diameter of a hole through which it leaves
SCREW_MM = 11.0                                   # a hole up to this wide is taken for a screw hole: M10 with room round it
WORTH = 0.03                                      # a part that would lose less of its mass stays full
NOTCH_MM = 1.2                                    # radius below which a narrow place is a fillet or a fork, not a hole


@dataclass(frozen=True)
class Core:
    """What the user may choose; None: the program picks it for every part."""

    strength: float = 0.5                          # 0 = lighter, 1 = stronger
    cortical_shell_mm: Optional[float] = None
    trabecular_porosity: Optional[float] = None    # in the least loaded places
    trabecular_scale_mm: Optional[float] = None


# --------------------------------------------------------------------------------------
# Small tools on grids
# --------------------------------------------------------------------------------------

def _smooth(x: np.ndarray, a: float, b: float) -> np.ndarray:
    t = np.clip((x - a) / max(b - a, 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _far(mask: np.ndarray, h: float) -> np.ndarray:
    """Distance of every cell inside `mask` to the outside."""
    return (distance_transform_edt(mask) * h).astype(np.float32)


def _spread(a: np.ndarray, axis: int) -> np.ndarray:
    out = a.copy()
    lo, hi = [slice(None)] * 3, [slice(None)] * 3
    lo[axis], hi[axis] = slice(None, -1), slice(1, None)
    out[tuple(hi)] |= a[tuple(lo)]
    out[tuple(lo)] |= a[tuple(hi)]
    return out


def _grow(a: np.ndarray) -> np.ndarray:
    """One cell outwards: a ball three cells wide (a cube without its corners)."""
    x, y = _spread(a, 0), _spread(a, 1)
    return _spread(x, 1) | _spread(x, 2) | _spread(y, 2)


def _open(a: np.ndarray) -> np.ndarray:
    """Without everything narrower than three cells."""
    return _grow(~_grow(~a)) & a


def _apply(m: np.ndarray, p: np.ndarray) -> np.ndarray:
    return p @ m[:, :3].T + m[:, 3]


def _back(m: np.ndarray) -> np.ndarray:
    r = m[:, :3].T
    return np.column_stack([r, -r @ m[:, 3]])


def _snug(m: np.ndarray, part: mf.Manifold) -> np.ndarray:
    """`m` turned about the vertical so that the box round the part is small: a leg lying across the bed would waste most of the grid."""
    p = np.asarray(part.transform(m.tolist()).hull().to_mesh().vert_properties, dtype=np.float64)[:, :2]
    best, turn = 0.9 * float(np.prod(np.ptp(p, axis=0))), 0.0
    for deg in range(5, 90, 5):
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        area = float(np.prod(np.ptp(p @ np.array([[c, s], [-s, c]]), axis=0)))
        if area < best:
            best, turn = area, math.radians(deg)
    c, s = math.cos(turn), math.sin(turn)
    return m if turn == 0.0 else np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]) @ m


class _Coarse:
    """Slowly changing fields live on a coarser grid; `up` brings them to the fine one."""

    def __init__(self, shape: Sequence[int], every: int) -> None:
        self.fine, self.every = tuple(shape), every
        self.shape = tuple(max(2, int(math.ceil((n - 1) / every)) + 1) for n in shape)

    def points(self, lo: np.ndarray, h: float) -> np.ndarray:
        ax = [lo[a] + (np.arange(n) * self.every + 0.5) * h for a, n in enumerate(self.shape)]
        return np.stack(np.meshgrid(*ax, indexing="ij"), -1).reshape(-1, 3)

    def down(self, a: np.ndarray) -> np.ndarray:
        ix = [np.minimum(np.arange(n) * self.every, f - 1) for n, f in zip(self.shape, self.fine)]
        return a[np.ix_(*ix)]

    def up(self, a: np.ndarray) -> np.ndarray:
        out = a.astype(np.float32)
        for axis, n in enumerate(self.fine):
            pos = np.arange(n) / self.every
            i = np.minimum(pos.astype(int), out.shape[axis] - 2)
            t = (pos - i).astype(np.float32).reshape([-1 if k == axis else 1 for k in range(3)])
            out = np.take(out, i, axis) * (1.0 - t) + np.take(out, i + 1, axis) * t
        return out


def _thickness(far: np.ndarray, h: float) -> np.ndarray:
    """Local thickness: the widest ball that holds the place and stays inside the part."""
    out = np.where(far > 0.0, h, 0.0).astype(np.float32)
    top = float(far.max())
    sizes = [1.5 * h * 1.15 ** k for k in range(200) if 1.5 * h * 1.15 ** k < top]
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:          # the distance transform works outside the lock of Python
        for r, held in zip(sizes, pool.map(lambda r: (distance_transform_edt(far < r) * h <= r) & (far > 0.0), sizes)):
            out[held] = 2.0 * r
    return out


def _narrow_air(inside: np.ndarray, h: float) -> np.ndarray:
    """Air in holes and slots up to `SCREW_MM` wide, found from the shape alone: imported bodies do not say where their screws go."""
    wide = 0.5 * SCREW_MM
    out = _far(np.pad(~inside, int(math.ceil(wide / h)) + 2, constant_values=True), h)
    close = (distance_transform_edt(out < wide) * h > wide) & (out > 0.0)
    if not close.any():
        return np.zeros_like(inside)
    lab, n = label(close)
    deep = np.zeros(n + 1, dtype=np.float32)
    np.maximum.at(deep, lab.ravel(), out.ravel())
    deep[0] = 0.0
    k = int(math.ceil(wide / h)) + 2
    return (deep >= NOTCH_MM)[lab][k:-k, k:-k, k:-k]


# --------------------------------------------------------------------------------------
# Forces
# --------------------------------------------------------------------------------------

def body_scale(field: Dict[str, Any]) -> float:
    """The stress that asks for full material: high for this body, without its few sharpest peaks."""
    vm = np.asarray(field["vm"])
    vm = vm[vm > 1e-6 * max(float(vm.max(initial=0.0)), 1e-30)]
    return float(np.percentile(vm, 95)) if vm.size else 0.0


def _field_reason(field: Optional[Dict[str, Any]], world: np.ndarray, inside: np.ndarray, thick: np.ndarray) -> Tuple[str, float]:
    """("", cell) when the calculated stresses may lead the trabeculae of this part, else (why not, cell)."""
    if not field:
        return "none", 0.0
    b, grid = np.asarray(field["bounds"]), np.asarray(field["grid"])
    cell = float(((b[:, 1] - b[:, 0]) / grid).max())
    if body_scale(field) <= 0.0:
        return "none", cell
    if float(np.median(thick[inside])) < 2.5 * cell:
        return "coarse", cell
    idx = np.floor((world[inside.ravel()] - b[:, 0]) / (b[:, 1] - b[:, 0]) * grid).astype(int)
    ok = np.all((idx >= 0) & (idx < grid), 1)
    seen = ok.copy()
    vm = np.asarray(field["vm"])
    seen[ok] = vm[tuple(idx[ok].T)] > 1e-6 * float(vm.max())
    return ("" if float(seen.mean()) > 0.6 else "elsewhere"), cell


def _families(technology: str) -> np.ndarray:
    """Directions in which walls may run, in the axes of the bed."""
    if technology == "sls":                                               # powder holds everything
        v = [(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (0, 1) if (x, y, z) > (0, 0, 0) or z]
        d = np.array(v, dtype=np.float64)
        d = d[[i for i in range(len(d)) if not any(abs(abs(float(d[i] @ d[j])) - np.linalg.norm(d[i]) * np.linalg.norm(d[j])) < 1e-9 for j in range(i))]]
        return d / np.linalg.norm(d, axis=1)[:, None]
    s, c = math.sin(math.radians(LEAN_DEG)), math.cos(math.radians(LEAN_DEG))
    return np.array([(0.0, 0.0, 1.0)] + [(s * math.cos(a), s * math.sin(a), c) for a in np.arange(6) * math.pi / 3.0] + [(math.cos(a), math.sin(a), 0.0) for a in np.arange(4) * math.pi / 4.0])


def _from_field(field: Dict[str, Any], world: np.ndarray, turn: np.ndarray, families: np.ndarray, shape: Sequence[int]) -> Tuple[np.ndarray, np.ndarray]:
    """(stress 0..1 of what asks for full material, how much every family is wanted) at the places `world`."""
    b, grid = np.asarray(field["bounds"]), np.asarray(field["grid"])
    vm = np.asarray(field["vm"], dtype=np.float64)
    solid = vm > 1e-6 * float(vm.max())
    near = tuple(distance_transform_edt(~solid, return_distances=False, return_indices=True))      # empty cells speak with the voice of the nearest full one
    dirs = np.asarray(field["dirs"], dtype=np.float64)
    if field["frames"]:
        pairs = [(dirs[..., k, :], np.abs(np.asarray(field[s], dtype=np.float64))) for k, s in enumerate(("s1", "s2", "s3"))]
    else:
        pairs = [(dirs, vm)]
    at = ((world - b[:, 0]) / (b[:, 1] - b[:, 0]) * grid - 0.5).T
    read = lambda a: map_coordinates(gaussian_filter(a[near], 0.7), at, order=1, mode="nearest").reshape(shape)      # noqa: E731
    wanted = np.stack([read(sum(s * np.abs(d @ (turn.T @ f)) ** 6 for d, s in pairs)).astype(np.float32) for f in families], -1)
    return np.clip(read(vm) / body_scale(field), 0.0, 1.0), wanted


def _from_shape(far: np.ndarray, thick: np.ndarray, families: np.ndarray, step: float) -> Tuple[np.ndarray, np.ndarray]:
    """A rule of thumb when nothing was calculated: thin places carry more than thick ones, the outside more than the middle (bending), forces run along the branch."""
    inside = far > 0.0
    base = float(np.percentile(thick[inside], 10))
    depth = np.clip(1.0 - 2.0 * far / np.maximum(thick, 1e-6), 0.0, 1.0)
    slim = np.clip(base / np.maximum(thick, 1e-6), 0.0, 1.0)
    middle = 0.1 + 0.5 * _smooth(slim, 0.7, 1.0)                           # the narrowest places have less marrow
    s = slim ** SLIM * (middle + (1.0 - middle) * depth)
    size = float(np.percentile(thick[inside], 90))
    g = np.stack(np.gradient(gaussian_filter(np.where(inside, far, 0.0), 1.0), step), -1)
    wide = max(1.0, 0.5 * size / step)
    t = np.stack([np.stack([gaussian_filter(np.where(inside, g[..., a] * g[..., b], 0.0), wide) for b in range(3)], -1) for a in range(3)], -2)
    t /= np.maximum(np.trace(t, axis1=-2, axis2=-1), 1e-12)[..., None, None]
    along = np.stack([np.clip(1.0 - np.einsum("...ij,i,j->...", t, f, f), 0.0, 1.0) ** 8 for f in families], -1).astype(np.float32)
    return s, along


# --------------------------------------------------------------------------------------
# Hollows
# --------------------------------------------------------------------------------------

def _waves(shape: Sequence[int], h: float, scale: float, direction: np.ndarray, upright: bool) -> np.ndarray:
    """Spinodoid of one family over the whole grid (mean 0, variance 1): a sum of plane waves, each a product of three thin arrays. `upright`: no walls that lie."""
    if upright and abs(direction[2]) < 0.5:
        d, _u, rng = spinodoid_waves(tuple(direction), 12 * WAVES, 0.45)
        d = d[np.abs(d[:, 2]) < UPRIGHT][:WAVES]
    else:
        d, _u, rng = spinodoid_waves(tuple(direction), WAVES, WAVE_LEAN)
    k = d * (2.0 * math.pi / scale) * h
    phase = rng.uniform(0.0, 2.0 * math.pi, size=len(k))
    a, b, c = (np.exp(1j * np.outer(np.arange(n), k[:, q])).astype(np.complex64) for q, n in enumerate(shape))
    ab = ((a * np.exp(1j * phase).astype(np.complex64))[:, None, :] * b[None, :, :]).reshape(-1, len(k))
    out = ab.real @ c.real.T - ab.imag @ c.imag.T
    return (out * math.sqrt(2.0 / len(k))).reshape(shape)


def _carve(hollow: np.ndarray, room: np.ndarray, layers: int = 1) -> np.ndarray:
    """Material hanging over a hollow is taken away until every edge leans at most 45 degrees: from the bed up, a hollow closes by one cell a side per layer."""
    v = np.ascontiguousarray(np.moveaxis(hollow, 2, 0))
    r = np.ascontiguousarray(np.moveaxis(room, 2, 0))
    for k in range(1, len(v)):
        p = v[k - 1]
        q = p.copy()
        q[1:] &= p[:-1]
        q[:-1] &= p[1:]
        q[:, 1:] &= p[:, :-1]
        q[:, :-1] &= p[:, 1:]
        if k % 2:                                                          # every other layer also corners: an octagon rather than a diamond
            q[1:, 1:] &= p[:-1, :-1]
            q[:-1, :-1] &= p[1:, 1:]
            q[1:, :-1] &= p[:-1, 1:]
            q[:-1, 1:] &= p[1:, :-1]
        v[k] |= q & r[k]
    return np.moveaxis(v, 0, 2)


def _headroom(room: np.ndarray, h: float) -> np.ndarray:
    """Height of the free room above every cell."""
    out = np.zeros(room.shape, dtype=np.float32)
    run = np.zeros(room.shape[:2], dtype=np.float32)
    for k in range(room.shape[2] - 1, -1, -1):
        run = np.where(room[:, :, k], run + h, 0.0).astype(np.float32)
        out[:, :, k] = run
    return out


def _pieces(mask: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    lab, _n = label(mask)
    return lab, np.bincount(lab.ravel())


def _grains(solid: np.ndarray, outside: np.ndarray) -> np.ndarray:
    """Material that holds on to nothing: pieces that do not reach the outer surface of the part. A body made of several separate solids keeps them all."""
    lab, _n = label(solid)
    return solid & ~np.isin(lab, np.unique(lab[solid & _grow(outside)]))


def hanging(solid: np.ndarray, where: np.ndarray, h: float) -> Dict[str, float]:
    """What the printer lays over air inside the part: the widest flat ceiling, its area, and islands that start in the air."""
    widest, area, islands = 0.0, 0.0, 0
    for k in range(1, solid.shape[2]):
        below, here = solid[:, :, k - 1], solid[:, :, k]
        if not (here & ~below & where[:, :, k]).any():
            continue
        near = below.copy()
        for a in (0, 1):
            near = near | np.roll(near, 1, a) | np.roll(near, -1, a)
        loose = here & ~near & where[:, :, k]
        if not loose.any():
            continue
        area += float(loose.sum()) * h * h
        widest = max(widest, 2.0 * float(distance_transform_edt(np.pad(loose, 1)).max()) * h + 2.0 * h)
        lab, n = label(here, np.ones((3, 3)))
        held = np.unique(lab[near & here])
        islands += int(len(np.setdiff1d(np.unique(lab[loose]), held)))
    return {"widest_mm": round(widest, 2), "area_mm2": round(area, 1), "islands": islands}


def _body(field: np.ndarray, lo: np.ndarray, h: float) -> mf.Manifold:
    from skimage.measure import marching_cubes

    v, t, _n, _v = marching_cubes(np.pad(field, 1), 0.5, spacing=(h,) * 3)
    v = (v + lo - 0.5 * h).astype(np.float32)
    a, b, c = (v[t[:, k]].astype(np.float64) for k in range(3))
    out = float(np.einsum("ij,ij->", a, np.cross(b, c))) > 0.0
    m = mf.Manifold(mf.Mesh(v, np.ascontiguousarray(t if out else t[:, ::-1], np.uint32)))
    if m.status() != mf.Error.NoError:
        raise RuntimeError("the hollows did not close")
    return m


def _trimesh(man: mf.Manifold) -> Any:
    import trimesh

    m = man.to_mesh()
    return trimesh.Trimesh(np.asarray(m.vert_properties, dtype=np.float64)[:, :3], np.asarray(m.tri_verts, dtype=np.int64), process=False)


def _axis_distance(hole: Dict[str, Any], p: np.ndarray) -> np.ndarray:
    """Distance of places from the wall of a screw hole {center, axis, radius, height}."""
    a = np.asarray(hole["axis"], dtype=np.float64)
    a = a / np.linalg.norm(a)
    q = p - np.asarray(hole["center"], dtype=np.float64)
    along = q @ a
    aside = np.linalg.norm(q - along[:, None] * a, axis=1) - float(hole["radius"])
    return np.hypot(np.maximum(aside, 0.0), np.maximum(np.abs(along) - 0.5 * float(hole["height"]), 0.0))


def grow(part: mf.Manifold, matrix: Any = None, *, neighbours: Sequence[mf.Manifold] = (), holes: Sequence[Dict[str, Any]] = (), field: Optional[Dict[str, Any]] = None,
         core: Core = Core(), nozzle: float = 0.4, technology: str = "fdm", most_voxels: int = MOST_VOXELS) -> Tuple[mf.Manifold, Dict[str, Any]]:
    """(the part with a spongy middle, report). `matrix`: model -> bed; `neighbours`: parts it is joined to; `field`: normalised stresses (`interlocking.load_field_data`)."""
    m = np.eye(3, 4) if matrix is None else np.asarray(matrix, dtype=np.float64)
    full = float(part.volume())
    if part.is_empty():
        raise ValueError("an empty part")
    m = _snug(m, part)
    report: Dict[str, Any] = {"hollow": False, "volume_full_cm3": round(full / 1000.0, 3), "volume_cm3": round(full / 1000.0, 3), "lighter_pct": 0.0, "stress": None, "why_not": None}
    lying = part.transform(m.tolist())
    line = LINE * nozzle
    finest = FINEST.get(technology, 2.0 * line)
    strong = float(np.clip(core.strength, 0.0, 1.0))
    box = np.asarray(lying.bounding_box(), dtype=np.float64).reshape(2, 3)
    if float((box[1] - box[0]).min()) < 4.0 * line + 6.0 * finest / 3.0:
        return part, {**report, "why_not": "too_thin"}
    h = finest / 3.0                                                       # three cells, the least that is kept, are the thinnest trabecula
    while float(np.prod(np.ceil((box[1] - box[0]) / h) + 5.0)) > most_voxels:
        h *= 1.02
    lo = box[0] - 2.5 * h
    shape = tuple(int(math.ceil(v / h)) + 5 for v in box[1] - box[0])
    inside, _odd = voxelize_mesh(_trimesh(lying), h, lo, shape)
    if not inside.any():
        return part, {**report, "why_not": "too_small"}
    far = _far(inside, h)
    outside = _open_air(inside)[0]
    check_cancelled()
    grid = _Coarse(shape, max(2, int(round(min(1.6, max(0.8, 2.0 * h)) / h))))
    c_far = grid.down(far)
    step = grid.every * h
    thick = _thickness(c_far, step)

    # sizes: a trabecula is never thinner than two lines (or three cells of the grid); large parts get a coarser sponge
    least = 1.0 - core.trabecular_porosity if core.trabecular_porosity is not None else LEAST + 0.25 * strong
    least = float(np.clip(least, 0.12, 0.9))
    wall = max(finest, 3.0 * h)
    big = float(np.percentile(thick[c_far > 0.0], 75))
    skin = core.cortical_shell_mm if core.cortical_shell_mm is not None else max(SKIN_LINES * line, (0.045 + 0.03 * strong) * big)
    skin = max(float(skin), 2.0 * line, 2.5 * h)
    scale = max(core.trabecular_scale_mm if core.trabecular_scale_mm is not None else big / PORES, wall / max(least, 0.36), 6.0 * h, WIDE_MESH.get(technology, 0.0))
    room_needed = 2.0 * skin + 1.6 * scale                                 # thinner than that: nothing but a hole or two would fit, so it stays full
    report.update(skin_mm=round(skin, 2), scale_mm=round(scale, 2), finest_mm=round(wall, 2), least_density=round(least, 2), grid_mm=round(h, 3), full_below_mm=round(room_needed, 1))
    if float(thick.max()) < 1.05 * room_needed:
        return part, {**report, "why_not": "too_thin"}

    # where it stays full: 1 = as hollow as the forces allow, 0 = full
    world = _apply(_back(m), grid.points(lo, h))
    apart = np.ones(grid.shape)                                            # 0 at joints and screws, 1 well away from them
    margin = max(3.0, 1.5 * skin)
    k = max(1, int(round(0.7 / h)))                                        # enough to see an M3 hole
    screws = _narrow_air(inside[::k, ::k, ::k], k * h)
    if screws.any():
        at = ((grid.points(lo, h) - lo) / h - 0.5).T / k
        apart = apart * _smooth(map_coordinates(_far(~screws, k * h), at, order=1, mode="nearest").reshape(grid.shape), margin, margin + 1.2 * scale)
    del screws
    if neighbours:
        there = np.zeros(shape, dtype=bool)
        for o in neighbours:
            q = o.transform(m.tolist())
            b = np.asarray(q.bounding_box()).reshape(2, 3)
            if np.all(b[0] < box[1] + margin) and np.all(b[1] > box[0] - margin):
                there |= voxelize_mesh(_trimesh(q), h, lo, shape)[0]
        if there.any():
            apart = apart * _smooth(grid.down((distance_transform_edt(~there) * h).astype(np.float32)), margin, margin + 1.2 * scale)
        del there
    for hole in holes:
        apart = apart * _smooth(_axis_distance(hole, world).reshape(grid.shape), margin, margin + 1.2 * scale)
    free = _smooth(thick, room_needed, 1.5 * room_needed) * apart
    if float((free[c_far > skin] > 0.5).mean() if (c_far > skin).any() else 0.0) < 0.02:
        return part, {**report, "why_not": "only_joints"}

    # density and direction from the forces
    families = _families(technology)
    why, cell = _field_reason(field, world, c_far > 0.0, thick)
    if why:
        load, wanted = _from_shape(c_far, thick, families, step)
    else:
        load, wanted = _from_field(field, world, m[:, :3], families, grid.shape)      # type: ignore[arg-type]
    report["stress"] = {"source": "shape" if why else "check", "reason": why or None, "cell_mm": round(cell, 2) if cell else None}
    dense = least + (1.0 - least) * load ** (1.5 - 0.9 * strong)
    hollow_share = gaussian_filter((1.0 - dense) * free, 0.4 * scale / step)
    hollow_share = np.minimum(hollow_share, 1.3 * free)                    # smoothing must not carry hollows into a joint
    wanted = np.stack([gaussian_filter(np.nan_to_num(wanted[..., i]), 0.5 * scale / step) for i in range(len(families))], -1)
    wanted = wanted + 1e-3 * float(wanted.max() or 1.0) * (np.arange(len(families)) == 0)
    wanted /= np.sqrt((wanted ** 2).sum(-1, keepdims=True))

    # hollows: everything below the level that gives the wanted share
    check_cancelled()
    share = grid.up(hollow_share)
    room = (far > skin + h) & (share > 0.10)                                # distances run between the middles of cells: up to a cell longer than to the surface
    if technology != "sls":
        share = np.minimum(share, np.maximum(2.0 * (_headroom(room, h) - h) / scale, 0.0))      # under a ceiling a hollow narrows like a pointed arch
    share *= _smooth(far, skin, skin + (RIM_WIDE[0] + (RIM_WIDE[1] - RIM_WIDE[0]) * strong) * scale)      # as in a long bone: marrow in the middle, dense towards the skin, which carries the bending
    wave = np.zeros(shape, dtype=np.float32)
    for i, f in enumerate(families):
        if float(wanted[..., i].max()) > 0.03:
            wave += _waves(shape, h, scale, f, technology != "sls") * grid.up(wanted[..., i])
            check_cancelled()
    level = (math.sqrt(2.0) * erfinv(np.clip(2.0 * share - 1.0, -0.9999, 0.9999))).astype(np.float32)
    hollow = room & (wave < level) & (share > 0.05)
    del wave, level, share
    hollow = _open(hollow)
    for _ in range(3):
        solid = inside & ~hollow
        thin = solid & ~_open(solid) & room
        hollow &= ~_grow(thin)                                             # what is too thin to print gets thicker
        hollow |= _grains(inside & ~hollow, outside)
        if technology == "sls":
            break
        hollow = _carve(hollow, room)
    check_cancelled()
    return _finish(part, m, inside, outside, hollow, room, far, grid.up(apart) > 0.9 if technology in DRAIN_MM else room, lo, h, scale, technology, report)


def _open_air(inside: np.ndarray, extra: Optional[np.ndarray] = None) -> Tuple[np.ndarray, np.ndarray]:
    """(air joined with the outside, air shut in the part). `extra`: more air besides that outside the part."""
    air = ~inside if extra is None else ~inside | extra
    lab, _n = label(air)
    edge = np.unique(np.concatenate([lab[s].ravel() for s in ((0,), (-1,), (slice(None), 0), (slice(None), -1), (slice(None), slice(None), 0), (slice(None), slice(None), -1))]))
    out = np.isin(lab, edge[edge > 0])
    return out, air & ~out


def _bore(c: np.ndarray, end: np.ndarray, lo: np.ndarray, h: float, width: float) -> mf.Manifold:
    """Round hole from the middle of cell `c` to a little beyond cell `end`."""
    way = (end - c) * h
    long = max(float(np.linalg.norm(way)), 1e-9)
    z = way / long
    x = np.cross(z, (1.0, 0.0, 0.0) if abs(z[0]) < 0.9 else (0.0, 1.0, 0.0))
    x /= np.linalg.norm(x)
    start = lo + (c + 0.5) * h - z * 0.35 * width
    return mf.Manifold.cylinder(long + 0.95 * width, 0.5 * width, 0.5 * width, 32).transform(np.column_stack([x, np.cross(z, x), z, start]).tolist())


def _cells_of(body: mf.Manifold, lo: np.ndarray, h: float, shape: Sequence[int]) -> Tuple[Tuple[slice, ...], np.ndarray]:
    """(window of the grid, cells of the body in it)."""
    b = np.asarray(body.bounding_box()).reshape(2, 3)
    a = np.clip(((b[0] - lo) / h).astype(int) - 1, 0, None)
    e = np.minimum(((b[1] - lo) / h).astype(int) + 2, shape)
    return tuple(slice(int(p), int(q)) for p, q in zip(a, e)), voxelize_mesh(_trimesh(body), h, lo + a * h, tuple(int(v) for v in e - a))[0]


def _drains(hollow: np.ndarray, inside: np.ndarray, outside: np.ndarray, far: np.ndarray, calm: np.ndarray, lo: np.ndarray, h: float, scale: float,
            width: float) -> Tuple[np.ndarray, List[mf.Manifold], List[np.ndarray], np.ndarray]:
    """Two holes for every hollow, one low and one far from it, straight through the skin and away from joints and screws; a hollow that cannot have them is filled.
    Returns (hollows, holes as bodies, where they come out, cells of the holes)."""
    lab, size = _pieces(hollow)
    out, bored = np.zeros_like(hollow), np.zeros_like(hollow)
    holes: List[mf.Manifold] = []
    places: List[np.ndarray] = []
    near = distance_transform_edt(~outside, return_distances=False, return_indices=True)
    reach = float(far[hollow].min()) + 0.6 * scale
    bed = lo[2] + 2.5 * h

    def best(c: np.ndarray, end: np.ndarray, cost: np.ndarray) -> Optional[Tuple[int, mf.Manifold, Any]]:
        for k in np.argsort(cost)[:: max(1, len(cost) // 4000)][:60]:      # the whole width of the hole has to keep clear of joints, not only its middle
            hole = _bore(c[k], end[k], lo, h, width)
            window, cells = _cells_of(hole, lo, h, inside.shape)
            if not (cells & inside[window] & ~calm[window]).any():
                return int(k), hole, (window, cells)
        return None

    for i in np.argsort(-size[1:]) + 1:
        if size[i] * h ** 3 < 2.0 * scale ** 3:
            continue
        c = np.argwhere((lab == i) & (far < reach) & calm)
        end = near[:, c[:, 0], c[:, 1], c[:, 2]].T
        exits = lo + (end + 0.5) * h
        ok = exits[:, 2] > bed + 0.7 * width                               # a hole lying on the bed would be shut while the part is being made
        c, end, exits = c[ok], end[ok], exits[ok]
        length = np.linalg.norm((end - c) * h, axis=1)
        first = best(c, end, exits[:, 2] + 2.0 * length) if len(c) else None
        if first is None:
            continue
        gap = np.linalg.norm(exits - exits[first[0]], axis=1)
        far_enough = np.flatnonzero(gap > 2.0 * width)
        second = best(c[far_enough], end[far_enough], (2.0 * length - gap)[far_enough]) if len(far_enough) else None
        if second is None:
            continue
        for at, (_k, hole, (window, cells)) in ((first[0], first), (int(far_enough[second[0]]), second)):
            holes.append(hole)
            places.append(exits[at])
            bored[window] |= cells
        out |= lab == i
    return out, holes, places, bored


def _shut_in(body: mf.Manifold) -> List[mf.Manifold]:
    """Hollows without a way out, as solids: what a slicer finds in the file, not what the grid showed."""
    out = []
    for q in body.decompose():
        if q.volume() < 0.0:
            m = q.to_mesh()
            out.append(mf.Manifold(mf.Mesh(np.array(m.vert_properties[:, :3], np.float32, order="C"), np.array(m.tri_verts[:, ::-1], np.uint32, order="C"))))
    return out


def _finish(part: mf.Manifold, m: np.ndarray, inside: np.ndarray, outside: np.ndarray, hollow: np.ndarray, room: np.ndarray, far: np.ndarray, calm: np.ndarray, lo: np.ndarray, h: float,
            scale: float, technology: str, report: Dict[str, Any]) -> Tuple[mf.Manifold, Dict[str, Any]]:
    """From cells to a body: crumbs of air filled in, surfaces smoothed, the part measured again."""
    full = float(part.volume())
    lab, size = _pieces(hollow)
    small = np.flatnonzero(size * h ** 3 < (0.8 * scale) ** 3)
    hollow &= ~np.isin(lab, small[small > 0])
    if not hollow.any():
        return part, {**report, "why_not": "too_thin"}
    holes: List[mf.Manifold] = []
    places: List[np.ndarray] = []
    bored: Optional[np.ndarray] = None
    if technology in DRAIN_MM:
        hollow, holes, places, bored = _drains(hollow, inside, outside, far, calm, lo, h, scale, DRAIN_MM[technology])
        if not holes:
            return part, {**report, "why_not": "no_way_out"}
    old = _open_air(inside)[1]                                             # hollows that were in the part before
    for _ in range(4):
        if bored is not None:
            hollow |= _grains(inside & ~hollow & ~bored, outside)          # a trabecula cut off by a hole would rattle inside
        soft = gaussian_filter(hollow.astype(np.float32), 0.75)
        hollow = soft > 0.5                                                # smoothing may close a narrow passage: count what is really left
        shut = _open_air(inside, hollow if bored is None else hollow | bored)[1] & ~old
        if bored is None or not shut.any():
            break
        hollow &= ~_grow(_grow(shut))
    if not hollow.any():
        return part, {**report, "why_not": "no_way_out" if bored is not None else "too_thin"}
    body = _body(soft, lo, h).simplify(min(0.12, 0.2 * h))
    back = _back(m)
    out = part - mf.Manifold.batch_boolean([body, *holes], mf.OpType.Add).transform(back.tolist())
    if out.status() != mf.Error.NoError or out.is_empty():
        raise RuntimeError("the part did not take its hollows")
    before = [np.asarray(q.bounding_box()) for q in _shut_in(part)]
    left = [q for q in _shut_in(out) if not any(np.abs(np.asarray(q.bounding_box()) - b).max() < 0.02 for b in before)]
    if bored is not None and left:                                         # resin or powder must not stay in a pocket that the grid took for open
        out = mf.Manifold.batch_boolean([out, *left], mf.OpType.Add)
        left = [q for q in _shut_in(out) if not any(np.abs(np.asarray(q.bounding_box()) - b).max() < 0.02 for b in before)]
    vol = float(out.volume())
    if vol > (1.0 - WORTH) * full:
        return part, {**report, "why_not": "little_gain"}
    report.update(hollow=True, volume_cm3=round(vol / 1000.0, 3), lighter_pct=round(100.0 * (1.0 - vol / full), 1), closed_hollows=len(left), closed_before=len(before),
                  drains=[[round(float(v), 1) for v in _apply(back, q[None])[0]] for q in places], hanging=None if technology == "sls" else hanging(inside & ~hollow, _grow(room), h))
    if holes:
        report["drain_mm"] = DRAIN_MM[technology]
    return out, report


def section_svg(man: mf.Manifold, matrix: Any = None, label_text: str = "") -> str:
    """Upright cut through a part as it lies on the bed, where it shows most of its inside: drawn from the finished body, not from a sketch."""
    m = np.eye(3, 4) if matrix is None else np.asarray(matrix, dtype=np.float64)
    best: Tuple[float, List[np.ndarray]] = (-1.0, [])
    area = lambda q: 0.5 * float(np.dot(q[:, 0], np.roll(q[:, 1], -1)) - np.dot(q[:, 1], np.roll(q[:, 0], -1)))      # noqa: E731
    for turn in ([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0]], [[0, 1, 0, 0], [0, 0, 1, 0], [1, 0, 0, 0]]):
        q = man.transform(m.tolist()).transform(turn)
        b = q.bounding_box()
        for f in (0.3, 0.4, 0.5, 0.6, 0.7):
            loops = [np.asarray(p) for p in q.slice(b[2] + f * (b[5] - b[2])).to_polygons()]
            holes = -sum(a for a in map(area, loops) if a < 0.0)
            if loops and holes > best[0]:
                best = (holes, loops)
    if not best[1]:
        return ""
    pts = np.concatenate(best[1])
    lo, hi = pts.min(0), pts.max(0)
    w, d = hi - lo
    path = "".join("M" + "L".join(f"{x - lo[0]:.2f} {hi[1] - y:.2f}" for x, y in p) + "Z" for p in best[1])
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-0.02 * w:.2f} {-0.02 * d:.2f} {1.04 * w:.2f} {1.04 * d:.2f}" role="img" aria-label="{label_text}">'
            f'<path d="{path}" fill="#d9b48f" stroke="#7a5638" stroke-width="{max(w, d) / 500:.2f}" fill-rule="evenodd"/></svg>')

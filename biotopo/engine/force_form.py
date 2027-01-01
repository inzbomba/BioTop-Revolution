"""Form from forces: topology optimisation whose finished body keeps what the optimiser found.

Chosen with `optimizer.method = "force_form"`; every other method goes its old way. What is different here:

* every force is a load case of its own and the worst one leads (a P-norm of the mean displacement at the forces), so
  forces that would cancel each other in a sum still shape the body; with `load_combination = "simultaneous"` all
  forces together are one more case;
* the smallest thickness is a condition inside the optimisation: the stiffness comes from a thinned (eroded) copy of
  the design, therefore members thinner than about `min_member_mm` cannot carry anything and do not appear;
* two grids: a coarse one finds where material is worth most, a fine one the shape; planes of symmetry are found and used;
* the body is a level surface of the smooth design field, at the level that gives exactly the wanted volume. No bars of
  our own, no retreat from the walls of the box; holes, seats and keep-outs are cut exactly;
* handles, sockets and feet grow with the form (`soft_handles`): flat only where something touches them. Where the box
  or a pocket cuts the form and nothing lies against it, the edge is round.

The volume asked for is `volume_fraction` of the bounding box.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.ndimage import correlate, distance_transform_edt, gaussian_filter, map_coordinates, maximum_filter, zoom

from biotopo.engine.box_multigrid import BoxMultigrid, elasticity, strain_matrix, _slices, CORNERS
from biotopo.engine import soft_handles
from biotopo.engine.cancel import check_cancelled, report_progress
from biotopo.formwork_materials import get_effective_structural_material
from biotopo.models import BionicSpec, FunctionalZone
from biotopo.notices import names, notice, pl_num

logger = logging.getLogger(__name__)

METHOD = "force_form"
ELEMENTS = {"draft": 16_000, "standard": 50_000, "high": 90_000, "ultra": 180_000}      # after the use of symmetry
SOFT = 1e-6                                                                          # stiffness of empty space
NORM = 12.0                                                                          # P-norm over the load cases
RESOLVED = 1.9                                                                       # smallest radius of the filter in elements
BEYOND = 1.0                                                                         # weight of the emptiness behind a free wall of the box in the filter: 0 leaves sharp cuts, 1 keeps broad faces away from the wall
EDGE = 1.0                                                                           # radius of the edges of that space in smallest thicknesses; more would open the pocket of a screw in a corner
THINNING = 0.2                                                                       # shift of the projection threshold that thins the design by about the smallest member

# (penalty of half-empty material, sharpness of the projection, steps). The coarse grid solves only the problem without a
# penalty, which has one answer; bars and walls are decided on the fine grid. There the steps are shares of `max_iterations`:
# once that many while the penalty grows, once more while the edges sharpen.
COARSE_PLAN = [(1.0, 0.0, 20)]
FINE_PLAN = [(1.5, 0.0, 0.2), (2.0, 0.0, 0.2), (2.5, 0.0, 0.2), (3.0, 0.0, 0.36), (3.0, 1.0, 0.2), (3.0, 2.0, 0.2), (3.0, 4.0, 0.2), (3.0, 8.0, 0.16), (3.0, 16.0, 0.14), (3.0, 32.0, 0.14)]


class ForceFormError(ValueError):
    """The project lacks something without which no form can grow (supports, forces, room)."""


@dataclass
class Case:
    name: str
    force: np.ndarray                  # (3, nx+1, ny+1, nz+1) [N], on the reduced grid
    size: float                        # sum of the magnitudes of the forces [N], of the whole body
    group: str = ""


@dataclass
class Grid:
    """The box in elements. `half`: axes along which only the lower half is computed."""

    lo: np.ndarray
    hi: np.ndarray
    n: Tuple[int, int, int]
    half: Tuple[bool, bool, bool] = (False, False, False)

    @property
    def d(self) -> np.ndarray:
        return (self.hi - self.lo) / np.array(self.n)

    def centres(self) -> List[np.ndarray]:
        return np.meshgrid(*[self.lo[i] + self.d[i] * (np.arange(self.n[i]) + 0.5) for i in range(3)], indexing="ij")

    def nodes(self) -> List[np.ndarray]:
        return np.meshgrid(*[self.lo[i] + self.d[i] * np.arange(self.n[i] + 1) for i in range(3)], indexing="ij")

    def reduced(self) -> Tuple[int, int, int]:
        return tuple(n // 2 if h else n for n, h in zip(self.n, self.half))


@dataclass
class Setting:
    """Zones of the project on one grid (whole box)."""

    grid: Grid
    solid: np.ndarray
    void: np.ndarray
    copy: Optional[np.ndarray]         # for elements of a held place: index of the element of the design they repeat
    held: Dict[str, np.ndarray]        # direction -> mask of nodes
    cases: List[Tuple[str, np.ndarray, float]]
    notes: List[Dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------------------------------------------------
# the project on the grid
# ---------------------------------------------------------------------------------------------------------------------
def _envelope(spec: BionicSpec) -> Tuple[np.ndarray, np.ndarray]:
    from biotopo.engine.topo_solver import compute_clip_envelope

    box = np.array(compute_clip_envelope(spec), float)
    return box[:, 0], box[:, 1]


def supports(spec: BionicSpec) -> List[FunctionalZone]:
    return [z for z in spec.zones if z.role in ("anchor", "ground_contact")]


def keeps_pad(zone: FunctionalZone) -> bool:
    """A support that is a part of its own (a foot, an eye of a screw). A box is a wall: the form decides where it holds on to it."""
    if zone.add_solid_boss is not None:
        return bool(zone.add_solid_boss)
    return zone.role == "ground_contact" or zone.shape != "box"


def bolt_hole(zone: FunctionalZone) -> bool:
    return zone.role in ("anchor", "ground_contact", "load") and zone.shape == "cylinder" and zone.hole_radius > 0.2 and zone.radius > zone.hole_radius + 0.5


def own_parts(spec: BionicSpec) -> Tuple[List[FunctionalZone], List[FunctionalZone]]:
    """Zones where material must be: (with the exact shape, only as a place). A force on a part needs no block of its own."""
    from biotopo.engine.topo_solver import zone_sdf

    parts = [z for z in spec.zones if z.role == "solid_body" or (z.role in ("anchor", "ground_contact") and keeps_pad(z))]
    for z in [z for z in spec.zones if z.role == "load"]:
        at = [np.array([v]) for v in z.center]
        if z.add_solid_boss or soft_handles.exact(z) or not any(float(zone_sdf(*at, q)[0]) <= 0.0 for q in parts if q.role != "load"):
            parts.append(z)
    return [z for z in parts if soft_handles.exact(z)], [z for z in parts if not soft_handles.exact(z)]


def _forces(spec: BionicSpec) -> List[Tuple[FunctionalZone, np.ndarray]]:
    from biotopo.engine.topo_solver import _resolve_effective_loads

    spec, _ = _resolve_effective_loads(spec)
    dyn = max(0.1, float(spec.loads.dynamic_factor))
    return [(z, np.array(z.force_vector, float) * dyn) for z in spec.zones if z.role == "load" and np.abs(z.force_vector).sum() > 1e-3]


def lay_out(spec: BionicSpec, grid: Grid) -> Setting:
    from biotopo.engine.topo_solver import evaluate_strokes_sdf, zone_sdf

    X, Y, Z = grid.centres()
    XN, YN, ZN = grid.nodes()
    reach = 0.5 * float(grid.d.max())
    lo, hi = _envelope(spec)
    outside = np.zeros(X.shape, bool)
    for q, a, b in zip((X, Y, Z), lo, hi):
        outside |= (q < a) | (q > b)
    solid, void = np.zeros(X.shape, bool), np.zeros(X.shape, bool)

    def inside(zone: FunctionalZone) -> np.ndarray:
        got = zone_sdf(X, Y, Z, zone) <= 0.0
        if not got.any():                                             # smaller than an element: the nearest one
            d = np.stack([X - zone.center[0], Y - zone.center[1], Z - zone.center[2]])
            got = np.zeros(X.shape, bool)
            got[np.unravel_index(int((d * d).sum(0).argmin()), X.shape)] = True
        return got

    sharp, soft = own_parts(spec)
    for z in sharp:
        solid |= inside(z)
    grips = soft_handles.handles(spec, soft, (lo, hi))
    for h in grips:
        got = soft_handles.core(h, (X, Y, Z)) <= 0.0
        solid |= got if got.any() else inside(h.zone)
    limbs = [s for s in spec.strokes if s.kind != "cutout"]
    if limbs:
        solid |= evaluate_strokes_sdf(X, Y, Z, limbs) <= 0.0
    cuts = [s for s in spec.strokes if s.kind == "cutout"]
    for z in spec.zones:
        if z.role in ("keep_out", "opening", "room_cavity"):
            void |= zone_sdf(X, Y, Z, z) < 0.0
        elif bolt_hole(z):
            void |= zone_sdf(X, Y, Z, z, use_hole=True) < 0.0
    for s in cuts:
        void |= evaluate_strokes_sdf(X, Y, Z, [s.model_copy(update={"kind": "spine"})]) < 0.0
    for h in grips:
        for seat in soft_handles.seat_cutters(h):
            free = zone_sdf(X, Y, Z, seat) < 0.0
            for z in sharp:
                free &= zone_sdf(X, Y, Z, z) > 0.0
            void |= free
    solid &= ~void
    outside |= _free_walls(spec, (X, Y, Z), lo, hi) < 0.0
    for h in grips:
        outside |= soft_handles.room(h, (X, Y, Z), void) < 0.0
    void |= outside & ~solid                                          # a zone that must be there may stick out of the box, the form may not

    # held nodes; elements inside a held place carry nothing themselves: they repeat the design next to them
    held = {a: np.zeros(XN.shape, bool) for a in "xyz"}
    resting = np.zeros(X.shape, bool)
    for z in supports(spec):
        d = zone_sdf(XN, YN, ZN, z)
        got = d <= 1e-6 * float(grid.d.max())
        if not got.any():
            got = d <= max(float(d.min()) + 1e-6, 0.0)
        for a in z.fixed_dofs or "xyz":
            held[a] |= got
        if not keeps_pad(z):
            resting |= zone_sdf(X, Y, Z, z) < 0.0
    if not any(m.any() for m in held.values()):
        raise ForceFormError("Brak podpór (stref „anchor” albo „ground_contact”): nie wiadomo, na czym forma ma się trzymać. / "
                             "No supports (zones `anchor` or `ground_contact`): the form has nothing to hold on to.")
    _no_loose_motion(held, (XN, YN, ZN))
    copy = None
    resting &= ~(solid | void)
    if resting.any():
        free = ~(resting | void)
        if free.any():
            where = distance_transform_edt(~free, sampling=tuple(grid.d), return_distances=False, return_indices=True)
            copy = np.arange(X.size).reshape(X.shape)
            copy[resting] = np.ravel_multi_index(tuple(w[resting] for w in where), X.shape)

    cases: List[Tuple[str, np.ndarray, float]] = []
    given = _forces(spec)
    if not given:
        raise ForceFormError("Brak sił (stref „load”): forma nie ma z czego wyrosnąć. / No forces (zones `load`): the form has nothing to grow from.")
    for zone, vector in given:
        spots = inside(zone) & ~void
        if not spots.any():
            dist = np.where(void, np.inf, np.abs(zone_sdf(X, Y, Z, zone)))
            if not np.isfinite(dist).any():
                raise ForceFormError("Cały gabaryt jest wycięty. / The whole box is cut away.")
            spots = dist <= dist.min() + reach
        if (spots & solid).any():                                     # the force goes into the material of the handle, not into the empty part of its place
            spots &= solid
        i, j, k = np.nonzero(spots)
        F = np.zeros((3, *XN.shape))
        for a, b, c in CORNERS:
            for axis in range(3):
                if vector[axis]:
                    np.add.at(F[axis], (i + a, j + b, k + c), vector[axis] / (8 * len(i)))
        solid |= spots
        if any(np.abs(F[d][~held[a]]).max(initial=0.0) > 1e-9 for d, a in enumerate("xyz")):
            cases.append((zone.name, F, float(np.linalg.norm(vector))))
    if not cases:
        raise ForceFormError("Wszystkie siły działają prosto na podpory, więc niczego nie zginają. / All forces act right on the supports, so they bend nothing.")
    if len(cases) > 1 and spec.loads.load_combination != "separate":
        cases.append(("razem", sum(c[1] for c in cases), sum(c[2] for c in cases)))
    return Setting(grid, solid, void, copy, held, _different(cases))


def _no_loose_motion(held: Dict[str, np.ndarray], nodes: Sequence[np.ndarray]) -> None:
    """The supports must stop all six motions of a rigid body, otherwise nothing holds the part."""
    size = max(float(np.ptp(q)) for q in nodes)
    rows = []
    for d, a in enumerate("xyz"):
        x, y, z = [(q[held[a]] - q.mean()) / size for q in nodes]
        one, none = np.ones_like(x), np.zeros_like(x)
        turn = ((none, z, -y), (-z, none, x), (y, -x, none))[d]
        rows.append(np.stack([one if d == 0 else none, one if d == 1 else none, one if d == 2 else none, *turn], 1))
    M = np.concatenate(rows)
    if np.linalg.eigvalsh(M.T @ M / len(M))[0] < 1e-9:
        raise ForceFormError("Podpory pozwalają części się przesunąć albo obrócić. Dodaj podporę albo zablokuj więcej kierunków. / "
                             "The supports let the part slide or turn. Add a support or hold more directions.")


def _different(cases: List[Tuple[str, np.ndarray, float]]) -> List[Tuple[str, np.ndarray, float]]:
    """Cases that are multiples of one another bend the body in the same way: the one that moves its forces most stands for all."""
    kept: List[Tuple[str, np.ndarray, float]] = []
    for name, F, size in sorted(cases, key=lambda c: -float(np.vdot(c[1], c[1])) / max(c[2], 1e-9)):
        n = float(np.linalg.norm(F))
        if n > 1e-9 * max(size, 1e-9) and not any(abs(abs(float(np.vdot(F, G))) - n * float(np.linalg.norm(G))) < 1e-6 * n * float(np.linalg.norm(G)) for _, G, _ in kept):
            kept.append((name, F, size))
    return kept


def _parity(F: np.ndarray, axis: int) -> int:
    """+1: the load is its own mirror image across the middle plane, -1: with the opposite sign, 0: neither."""
    G = np.flip(F, axis + 1).copy()
    G[axis] *= -1
    top = float(np.abs(F).max()) * 1e-6
    return 1 if np.abs(F - G).max() <= top else -1 if np.abs(F + G).max() <= top else 0


def symmetry(s: Setting) -> Tuple[Tuple[bool, bool, bool], List[Tuple[int, int, int]]]:
    """Planes on which the box can be halved, and how every case behaves across them."""
    par = [[_parity(F, a) for a in range(3)] for _, F, _ in s.cases]
    half = []
    for a in range(3):
        same = s.grid.n[a] % 2 == 0 and all(p[a] for p in par) and all(np.array_equal(m, np.flip(m, a)) for m in (s.solid, s.void, *s.held.values()))
        half.append(bool(same))
    return tuple(half), [tuple(p[a] if half[a] else 0 for a in range(3)) for p in par]


# ---------------------------------------------------------------------------------------------------------------------
# optimisation
# ---------------------------------------------------------------------------------------------------------------------
class ConeFilter:
    """Weighted mean over a ball. Near a wall of the box that nothing lies against, the emptiness beyond it counts with the
    weight `BEYOND`: a broad face still reaches the wall, an edge on it grows round, and the optimiser knows that.
    `beyond`: that weight around the whole box, see `beyond_walls`; None: only what is inside counts, everywhere."""

    def __init__(self, shape: Sequence[int], d: np.ndarray, radius: float, half: Sequence[bool], beyond: Optional[Any] = None):
        m = [max(1, int(np.ceil(radius / v - 1e-9)) - 1) for v in d]
        axes = np.meshgrid(*[np.arange(-q, q + 1) * v for q, v in zip(m, d)], indexing="ij")
        self.weights = np.maximum(0.0, radius - np.sqrt(sum(a * a for a in axes)))
        if self.weights.sum() <= 0:
            self.weights[tuple(m)] = 1.0
        self.m, self.half = m, tuple(half)
        self.norm = self._sum(np.ones(tuple(shape))) if beyond is None else \
            _halve(correlate(beyond(m), self.weights, mode="constant")[tuple(slice(v, -v) for v in m)], self.half)

    def _sum(self, x: np.ndarray) -> np.ndarray:
        for axis, (m, h) in enumerate(zip(self.m, self.half)):         # the computed half is the lower one: its mirror lies above
            pad = [(0, 0)] * 3
            pad[axis] = (m, 0 if h else m)
            y = np.pad(x, pad)
            if h:
                y = np.concatenate([y, np.flip(np.take(y, range(y.shape[axis] - m, y.shape[axis]), axis), axis)], axis)
            x = y
        out = correlate(x, self.weights, mode="constant")
        return out[tuple(slice(m, -m) for m in self.m)]

    def __call__(self, x: np.ndarray) -> np.ndarray:
        return self._sum(x) / self.norm

    def back(self, g: np.ndarray) -> np.ndarray:
        return self._sum(g / self.norm)


def beyond_walls(spec: BionicSpec, grid: Grid, m: Sequence[int], reach: float) -> np.ndarray:
    """Weight of every element of the box and of `m` layers around it: 1 inside, 0 behind a support and behind the thin skin of a pocket, `BEYOND` elsewhere."""
    from biotopo.engine.topo_solver import zone_sdf

    axes = [grid.lo[i] + grid.d[i] * (np.arange(-m[i], grid.n[i] + m[i]) + 0.5) for i in range(3)]
    P = np.meshgrid(*axes, indexing="ij")
    out = np.full(P[0].shape, BEYOND)
    lo, hi = _envelope(spec)
    for z in supports(spec):
        for axis, side in soft_handles.lies_on(z, lo, hi):
            past = P[axis] < lo[axis] if side < 0 else P[axis] > hi[axis]
            out[past & (zone_sdf(*P, soft_handles.outline(z, axis)) <= reach)] = 0.0
    for z in spec.zones:                                              # between a pocket and the wall is only a thin skin: weakened from both sides it would tear
        if z.role in ("keep_out", "opening", "room_cavity"):
            a, b = _zone_box(z)
            close = zone_sdf(*P, z) < 2.0 * reach
            for axis in range(3):
                for past, gap in ((P[axis] < lo[axis], a[axis] - lo[axis]), (P[axis] > hi[axis], hi[axis] - b[axis])):
                    if 0.05 < gap < 2.0 * reach:
                        out[past & close] = 0.0
    out[tuple(slice(v, -v) for v in m)] = 1.0
    return out


def project(x: np.ndarray, sharp: float, level: float) -> Tuple[np.ndarray, np.ndarray]:
    if sharp < 0.1:
        return x, np.ones_like(x)
    a = np.tanh(sharp * level)
    low = a + np.tanh(sharp * (1 - level))
    t = np.tanh(sharp * (x - level))
    return (a + t) / low, sharp * (1 - t * t) / low


def _halve(a: np.ndarray, half: Sequence[bool], nodes: bool = False) -> np.ndarray:
    return a[(Ellipsis, *(slice(0, (n - 1) // 2 + 1 if nodes else n // 2) if h else slice(None) for n, h in zip(a.shape[-3:], half)))]


def _whole(a: np.ndarray, half: Sequence[bool]) -> np.ndarray:
    for axis, h in enumerate(half):
        if h:
            a = np.concatenate([a, np.flip(a, axis)], axis)
    return a


class Optimiser:
    def __init__(self, spec: BionicSpec, s: Setting, volume: float, radius: float):
        self.spec, self.s, self.grid = spec, s, s.grid
        mat = get_effective_structural_material(spec)
        self.E, self.nu, self.scale = float(mat.E_mpa), float(mat.nu), max(1.0, float(spec.loads.model_scale))
        self.half, parity = symmetry(s)
        self.grid.half = self.half
        self.copies = 2 ** sum(self.half)
        cut = lambda a, nodes=False: _halve(a, self.half, nodes)
        self.solid, self.void = cut(s.solid), cut(s.void)
        self.design = ~(self.solid | self.void)
        self.shape = self.solid.shape
        self.copy = None
        if s.copy is not None:
            low = np.stack(np.unravel_index(cut(s.copy), s.solid.shape))
            low = np.stack([np.where((q >= n) & h, 2 * n - 1 - q, q) for q, n, h in zip(low, self.shape, self.half)])
            self.copy = np.ravel_multi_index(tuple(low), self.shape)
        # a plane of symmetry holds the nodes on it: along its normal for a mirrored load, in the plane for an antisymmetric one
        groups: Dict[str, np.ndarray] = {}
        self.cases: List[Case] = []
        for (name, F, size), p in zip(s.cases, parity):
            key = "".join("0+-"[v] for v in p)
            if key not in groups:
                mask = np.stack([cut(s.held[a], True) for a in "xyz"]).copy()
                for axis, v in enumerate(p):
                    if v:
                        plane = [slice(None)] * 4
                        plane[axis + 1] = -1
                        for d in range(3):
                            if (d == axis) == (v > 0):
                                plane[0] = d
                                mask[tuple(plane)] = True
                groups[key] = mask
            G = cut(F, True).copy()
            for axis, h in enumerate(self.half):                     # nodes on the plane belong to both halves
                if h:
                    plane = [slice(None)] * 4
                    plane[axis + 1] = -1
                    G[tuple(plane)] *= 0.5
            self.cases.append(Case(name, G, size, key))
        self.solver = BoxMultigrid(self.shape, self.grid.d * self.scale, self.nu, groups)
        self.filter = ConeFilter(self.shape, self.grid.d, radius, self.half, lambda m: beyond_walls(spec, self.grid, m, 0.5 * radius))
        self.thinning = THINNING * float(np.clip(min_member_mm(spec) / radius, 0.65, 1.0))      # a coarse grid keeps some thin parts away by itself; with less thinning walls get small holes
        self.cell = float(np.prod(self.grid.d))
        self.wanted = volume / self.cell / self.copies               # material of the computed part, in elements
        room = float(self.solid.sum()) + float(self.design.sum())
        if self.wanted <= 1.05 * float(self.solid.sum()):
            raise ForceFormError(f"Same strefy zajmują {self.solid.sum() * self.cell * self.copies / 1000:.0f} cm³, a cała forma ma mieć {volume / 1000:.0f} cm³. Zwiększ udział materiału. / "
                                 f"The zones alone take {self.solid.sum() * self.cell * self.copies / 1000:.0f} cm³ and the whole form should have {volume / 1000:.0f} cm³. Increase the share of material.")
        self.wanted = min(self.wanted, 0.98 * room)
        self.mirror = [a for a, name in enumerate("xyz") if name in (getattr(spec.optimizer, "symmetry", None) or []) and not self.half[a]]      # asked for, though the forces are not symmetric
        self.u: Dict[str, np.ndarray] = {}
        self.weights = np.full(len(self.cases), 1.0 / len(self.cases))
        self.history: List[Dict[str, float]] = []
        self.rest = 0.0                                              # largest residual of the last analysis

    # the chain x -> filter -> repeat next to a held place -> projection -> zones
    def smooth(self, x: np.ndarray) -> np.ndarray:
        y = self._mirrored(self.filter(x))
        return y if self.copy is None else y.ravel()[self.copy]

    def _mirrored(self, a: np.ndarray) -> np.ndarray:
        for axis in self.mirror:
            a = 0.5 * (a + np.flip(a, axis))
        return a

    def _back(self, g: np.ndarray) -> np.ndarray:
        g = np.where(self.design, g, 0.0)
        if self.copy is not None:
            g = np.bincount(self.copy.ravel(), weights=g.ravel(), minlength=g.size).reshape(self.shape)
        return self.filter.back(self._mirrored(g))

    def _zones(self, x: np.ndarray) -> np.ndarray:
        return np.where(self.solid, 1.0, np.where(self.void, 0.0, x))

    def start(self) -> np.ndarray:
        return self._zones(np.full(self.shape, (self.wanted - self.solid.sum()) / max(self.design.sum(), 1)))

    def displacements(self, density: np.ndarray, power: float, tol: float) -> Tuple[np.ndarray, np.ndarray]:
        """Mean displacement at the forces for every case [mm] and its gradient by density, weighted by the worst case."""
        self.solver.set_stiffness(self.E * (SOFT + (1 - SOFT) * density ** power))
        out, parts = [], []
        for c in self.cases:
            check_cancelled()
            self.u[c.name] = self.solver.solve(c.group, c.force, self.u.get(c.name), tol, 60)
            out.append(float(np.vdot(c.force, self.u[c.name])) * self.copies / c.size)
            parts.append(self.solver.energy(self.u[c.name]) * self.copies / c.size)
        u = np.array(out)
        worst = float((u ** NORM).sum() ** (1 / NORM))
        w = (u / worst) ** (NORM - 1)
        self.weights = 0.5 * self.weights + 0.5 * w / w.sum()          # damped, so that two equal cases do not take turns
        slope = -power * (1 - SOFT) * self.E * np.maximum(density, 1e-9) ** (power - 1)
        return u, slope * sum(v * p for v, p in zip(self.weights, parts))

    def run(self, x: np.ndarray, plan: Sequence[Tuple[float, float, int]], words: Tuple[str, str], tol: float = 1e-2) -> np.ndarray:
        total, done = sum(p[2] for p in plan), 0
        for power, sharp, steps in plan:
            thin = self.thinning if sharp >= 1 else 0.0
            for _ in range(steps):
                done += 1
                report_progress(f"{words[0]}: krok {done} z {total}", f"{words[1]}: step {done} of {total}")
                xf = self.smooth(x)
                eroded, de = project(xf, sharp, 0.5 + thin)
                body, db = project(xf, sharp, 0.5)
                body = self._zones(body)
                u, g = self.displacements(self._zones(eroded), power, tol)
                g = np.minimum(self._back(g * de), -1e-30)
                v = np.maximum(self._back(db), 0.0)
                v = np.maximum(v, 1e-6 * v.max())
                ratio = np.where(self.design, -g / v, 0.0)
                ratio /= max(float(ratio[self.design].mean()), 1e-30)
                self.history.append({"u": float(u.max()), "volume": float(body.sum()) / self.wanted, "power": power, "sharp": sharp, "cg": self.solver.iterations})
                x = self._step(x, ratio, v, self.wanted - float(body.sum()), 0.2 if sharp < 8 else 0.1, 1e-3 if power <= 1 else 0.0)
        return x

    def _step(self, x: np.ndarray, ratio: np.ndarray, v: np.ndarray, missing: float, move: float, least: float) -> np.ndarray:
        """Optimality criteria: more material where it saves more bending per volume; the volume by its linear estimate."""
        root = np.sqrt(ratio)
        low, high = 1e-6, 1e6
        new = x
        for _ in range(60):
            level = (low * high) ** 0.5
            new = np.where(self.design, np.clip(np.clip(x * root / level, x - move, x + move), least, 1.0), x)
            gain = float((v * (new - x)).sum())
            if gain > missing:
                low = level
            else:
                high = level
            if high / low < 1 + 1e-6:
                break
        return new

    def judge(self, x: np.ndarray, sharp: float = 32.0) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float]:
        """Density of the body, von Mises stress of the worst case [MPa], displacement of every case, largest displacement."""
        body = self._zones(project(self.smooth(x), sharp, 0.5)[0])
        self.solver.set_stiffness(self.E * (SOFT + (1 - SOFT) * body))
        D = self.E * elasticity(self.nu) @ strain_matrix((0.5, 0.5, 0.5), self.grid.d * self.scale)
        worst, us, most = np.zeros(self.shape), [], 0.0
        for c in self.cases:
            u = self.u[c.name] = self.solver.solve(c.group, c.force, self.u.get(c.name), 1e-4)
            self.rest = max(self.rest, self.solver.residual)
            us.append(float(np.vdot(c.force, u)) * self.copies / c.size)
            stress = np.zeros((6, *self.shape))
            for q, corner in enumerate(CORNERS):
                part = u[(slice(None), *_slices(corner, self.shape))]
                stress += np.tensordot(D[:, 3 * q:3 * q + 3], part, 1)
            a, b, c_, d, e, f = stress
            worst = np.maximum(worst, np.sqrt(0.5 * ((a - b) ** 2 + (b - c_) ** 2 + (c_ - a) ** 2) + 3 * (d * d + e * e + f * f)))
            solid = np.zeros(u.shape[1:], bool)
            for corner in CORNERS:
                solid[_slices(corner, self.shape)] |= body > 0.5
            most = max(most, float(np.sqrt((u * u).sum(0))[solid].max(initial=0.0)))
        return body, worst, np.array(us), most


def _grid(spec: BionicSpec, elements: float, multiple: int) -> Grid:
    """Nearly cubic elements that divide the box exactly; the number along every axis is a multiple of `multiple`."""
    lo, hi = _envelope(spec)
    for z in spec.zones:                                              # a support or a part of its own may stick out of the box
        if z.role in ("solid_body", "load") or (z.role in ("anchor", "ground_contact") and keeps_pad(z)):
            a, b = _zone_box(z)
            lo, hi = np.minimum(lo, a), np.maximum(hi, b)
    size = hi - lo
    edge = float((np.prod(size) / max(elements, 64)) ** (1 / 3))
    n = [max(multiple, int(round(v / edge / multiple)) * multiple) for v in size]
    return Grid(lo, hi, tuple(n))


def _zone_box(z: FunctionalZone) -> Tuple[np.ndarray, np.ndarray]:
    from biotopo.engine.precision import zone_to_manifold

    body = zone_to_manifold(z)
    if body is None:
        c = np.asarray(z.center, float)
        return c, c
    b = np.array(body.bounding_box())
    return b[:3], b[3:]


def min_member_mm(spec: BionicSpec) -> float:
    """What the user asked for, otherwise three lines of the nozzle or the limit of the material."""
    if spec.optimizer.filter_radius_mm:
        return float(spec.optimizer.filter_radius_mm)
    mat = get_effective_structural_material(spec)
    return max(4.0 * float(spec.bionic.nozzle_mm), 2.0 * float(getattr(mat, "min_feature_mm", 0.8) or 0.8))


def optimise(spec: BionicSpec):
    """-> (FEMResult, (nx, ny, nz)) like `run_fem_analysis_and_optimization`; the design field travels in `result.force_form`."""
    from biotopo.engine.fem import FEMResult

    t0 = time.perf_counter()
    lo, hi = _envelope(spec)
    volume = float(spec.bionic.volume_fraction) * float(np.prod(hi - lo))
    budget = ELEMENTS.get(str(spec.bionic.mesh_quality), ELEMENTS["high"])
    trial = _grid(spec, 4000, 4)
    half, _ = symmetry(lay_out(spec, trial))
    fine = _grid(spec, budget * 2 ** sum(half), 8)
    coarse = Grid(fine.lo, fine.hi, tuple(v // 2 for v in fine.n))
    asked = min_member_mm(spec)
    steps = int(spec.optimizer.max_iterations)

    def radius(grid: Grid) -> float:                                  # below two elements the grid cannot hold a member
        return max(asked, RESOLVED * float(grid.d.max()))

    setting = lay_out(spec, coarse)
    first = Optimiser(spec, setting, volume, radius(coarse))
    try:
        x = _whole(first.run(first.start(), COARSE_PLAN, ("Szukam układu", "Looking for the layout")), first.half)
    finally:
        first.solver.close()
    second = Optimiser(spec, lay_out(spec, fine), volume, radius(fine))
    x = zoom(x, [a / b for a, b in zip(fine.n, x.shape)], order=1, grid_mode=True, mode="nearest")
    x = second._zones(np.clip(_halve(x, second.half), 0.0, 1.0))
    part = np.maximum(1, np.round(np.array([p[2] for p in FINE_PLAN]) * steps)).astype(int)
    try:
        x = second.run(x, [(power, sharp, int(n)) for (power, sharp, _), n in zip(FINE_PLAN, part)], ("Dopracowuję kształt", "Refining the shape"))
        body, stress, us, most = second.judge(x)
    finally:
        second.solver.close()
    whole = lambda a: _whole(a, second.half)
    s = second.s
    cases = {c.name: float(v) for c, v in zip(second.cases, us)}
    compliance = max(float(v) * c.size for c, v in zip(second.cases, us))
    result = FEMResult(
        xphys=whole(body).astype(np.float32).ravel(),
        compliance_history=[h["u"] for h in first.history + second.history],
        volume_history=[h["volume"] * volume / float(np.prod(fine.hi - fine.lo)) for h in first.history + second.history],
        iterations=len(first.history) + len(second.history),
        vm_stress=whole(stress).astype(np.float32).ravel(),
        max_disp_mm=most, disp_per_case=[float(v) for v in us], compliance=compliance, time_s=time.perf_counter() - t0,
        solver_stats={
            "fem_bounds": tuple((float(a), float(b)) for a, b in zip(fine.lo, fine.hi)),
            "load_case_names": [c.name for c in second.cases],
            "volume_fraction_target": float(spec.bionic.volume_fraction),
            "volume_fraction_design_achieved": float(whole(body).sum()) * second.cell / float(np.prod(hi - lo)),
            "volume_fraction_total_achieved": float(whole(body).sum()) * second.cell / float(np.prod(hi - lo)),
        },
    )
    result.force_form = {
        "field": whole(second.smooth(x)).astype(np.float32), "solid": s.solid, "void": s.void, "grid": fine,
        "volume_mm3": volume, "min_member_mm": radius(fine), "asked_member_mm": asked, "cases_mm": cases, "symmetry": [a for a, h in zip("xyz", second.half) if h],
        "coarse_grid": list(coarse.n), "seconds": time.perf_counter() - t0, "residual": second.rest,
    }
    logger.info("force_form: %s, symmetry %s, %.0f s, %s", fine.n, result.force_form["symmetry"], result.time_s, cases)
    return result, fine.n


# ---------------------------------------------------------------------------------------------------------------------
# density -> body
# ---------------------------------------------------------------------------------------------------------------------
def _soft_max(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    return -soft_handles.soft_min(-a, -b, k)


def _axes(grid: Grid, g: float, margin: int = 6) -> List[np.ndarray]:
    """Points half a step off the walls of the box: a wall that meets the points exactly gives ragged edges."""
    out = []
    for lo, hi in zip(grid.lo, grid.hi):
        n = max(4, int(round((hi - lo) / g)))
        out.append(lo + (hi - lo) / n * (np.arange(-margin, n + margin) + 0.5))
    return out


def design_on(spec: BionicSpec, form: Dict[str, Any], axes: Sequence[np.ndarray]) -> np.ndarray:
    """The design field on finer points. Empty zones and the outside do not count in the mean, so the field runs on
    into them unchanged and the surface meets their walls at the angle it had, without a retreat."""
    grid: Grid = form["grid"]
    weight = (~form["void"]).astype(np.float32)
    value = np.where(form["solid"], 1.0, form["field"]).astype(np.float32) * weight
    sigma = 1.0
    pad = 4
    w = gaussian_filter(np.pad(weight, pad), sigma)
    v = gaussian_filter(np.pad(value, pad), sigma)
    far = w < 0.02
    near = distance_transform_edt(far, return_distances=False, return_indices=True)
    f = v / np.maximum(w, 0.02)
    f = f[tuple(near)]
    at = np.meshgrid(*[(a - lo) / d - 0.5 + pad for a, lo, d in zip(axes, grid.lo, grid.d)], indexing="ij")
    return map_coordinates(f, at, order=3, mode="nearest").astype(np.float32)


def edge_mm(spec: BionicSpec) -> float:
    """Radius of the edges of the space the form grows in. A part that nearly fills its box needs the corners."""
    lo, hi = _envelope(spec)
    return float(min(EDGE * min_member_mm(spec), 0.15 * (hi - lo).min()) * np.clip((0.7 - spec.bionic.volume_fraction) / 0.2, 0.0, 1.0))


def _free_walls(spec: BionicSpec, P: Sequence[np.ndarray], lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """Distance to the walls of the space the form grows in, positive inside: the box with round edges. Where a support lies
    on a wall the form goes on through it, so that face stays flat to its edge."""
    from biotopo.engine.topo_solver import zone_sdf

    R = max(edge_mm(spec), 1e-3)
    far = max(R, 1.2 * min_member_mm(spec))
    held = [(z, soft_handles.lies_on(z, lo, hi)) for z in supports(spec)]
    least, corner = np.full(P[0].shape, 1e3, np.float32), np.zeros(P[0].shape, np.float32)
    for axis in range(3):
        nearest = np.full(P[0].shape, 1e3, np.float32)
        for side in (-1, 1):
            d = (P[axis] - lo[axis]) if side < 0 else (hi[axis] - P[axis])
            for z, faces in held:
                if (axis, side) in faces:
                    d = d + far * np.clip(1.0 - np.maximum(zone_sdf(*P, soft_handles.outline(z, axis)), 0.0) / (0.75 * far), 0.0, 1.0)
            nearest = np.minimum(nearest, d)
        least = np.minimum(least, nearest)
        corner += np.maximum(R - nearest, 0.0) ** 2
    return np.where(corner > 0.0, R - np.sqrt(corner), least).astype(np.float32)


def _surface(d: np.ndarray, axes: Sequence[np.ndarray], step: np.ndarray, g: float, band: float):
    """Closed solid of `d` > 0, or None when there is nothing."""
    import manifold3d as mf
    import trimesh
    from skimage.measure import marching_cubes

    d = np.where(np.abs(d) < 1e-3 * g, -1e-3 * g, d)
    d[[0, -1]] = d[:, [0, -1]] = d[:, :, [0, -1]] = -band
    if d.max() <= 0:
        return None
    v, t, _, _ = marching_cubes(d, 0.0, spacing=tuple(step))
    shell = trimesh.Trimesh(v + np.array([a[0] for a in axes]), t[:, ::-1], process=True)
    if shell.volume < 0:
        shell.invert()
    man = mf.Manifold(mf.Mesh(vert_properties=np.asarray(shell.vertices, np.float32), tri_verts=np.asarray(shell.faces, np.uint32)))
    return man if man.status() == mf.Error.NoError and not man.is_empty() else None


def body_from_design(spec: BionicSpec, form: Dict[str, Any]):
    """-> (mesh, information). Level surface of the design field with exactly the wanted volume after all cuts."""
    import manifold3d as mf

    from biotopo.engine.precision import _keep_out_cutter, manifold_to_trimesh, zone_to_manifold
    from biotopo.engine.topo_solver import evaluate_strokes_sdf, zone_sdf

    grid: Grid = form["grid"]
    lo, hi = _envelope(spec)
    member = float(form["min_member_mm"])
    g = max(float(grid.d.min()) * 0.5, float((np.prod(grid.hi - grid.lo) / 7.0e6) ** (1 / 3)))
    axes = _axes(grid, g)
    step = np.array([a[1] - a[0] for a in axes])
    X, Y, Z = np.meshgrid(*axes, indexing="ij")
    field_ = design_on(spec, form, axes)
    slope = np.sqrt(sum(s * s for s in np.gradient(field_, *step)))
    slope = np.maximum(slope, 0.25 / member)
    sharp, soft = own_parts(spec)
    grips = soft_handles.handles(spec, soft, (lo, hi))
    ball = float(min(0.3 * member, 0.1 * (hi - lo).min()))             # what is still sharp at a wall or a pocket is rounded over this length
    root = float(np.clip(1.2 * member, 3.0, 6.0))                      # a handle flows into the form over this length
    band = max(3.0 * g, root, 1.4 * member)
    box = np.minimum.reduce([X - lo[0], hi[0] - X, Y - lo[1], hi[1] - Y, Z - lo[2], hi[2] - Z]).astype(np.float32)

    limbs = [s for s in spec.strokes if s.kind != "cutout"]
    cutouts = [s.model_copy(update={"kind": "spine"}) for s in spec.strokes if s.kind == "cutout"]
    fillet = min(0.35 * member, 3.0)
    own = np.full(X.shape, -1e3, np.float32)                          # zones that must be there; distance, positive inside
    for z in sharp:
        own = np.maximum(own, -zone_sdf(X, Y, Z, z))
    if limbs:
        own = np.maximum(own, -evaluate_strokes_sdf(X, Y, Z, limbs))
    grip = np.full(X.shape, -1e3, np.float32)                         # the same for handles that are only a place
    for h in grips:
        grip = np.maximum(grip, -soft_handles.core(h, (X, Y, Z)))
    seats = [q for h in grips for q in soft_handles.seat_cutters(h)]
    empty = np.full(X.shape, 1e3, np.float32)                         # distance to keep-outs and holes, positive outside them
    for z in spec.zones:
        if z.role in ("keep_out", "opening", "room_cavity"):
            empty = np.minimum(empty, zone_sdf(X, Y, Z, z))
        elif bolt_hole(z):
            empty = np.minimum(empty, zone_sdf(X, Y, Z, z, use_hole=True))
    for s in cutouts:
        empty = np.minimum(empty, evaluate_strokes_sdf(X, Y, Z, [s]))
    for q in seats:
        empty = np.minimum(empty, np.maximum(zone_sdf(X, Y, Z, q), own))
    cell = float(np.prod(step))
    edge = np.minimum(_free_walls(spec, (X, Y, Z), lo, hi), empty)     # to the nearest cut that nothing lies against
    for h in grips:
        edge = np.minimum(edge, soft_handles.room(h, (X, Y, Z), np.minimum(empty, box) <= 0.0, root))
    near = np.clip((4.0 * ball - edge) / (2.0 * ball), 0.0, 1.0)

    def rounded(d: np.ndarray) -> np.ndarray:
        """Edges where the box or a pocket cuts the form. A mean over a small ball leaves flat and gently curved skin where it is
        and takes only edges away; it would eat thin parts, so they stay as they grew."""
        raw = np.clip(np.minimum(d, edge), -band, band)
        fine = gaussian_filter(raw, ball / step, truncate=3.0)
        size = np.maximum(3, 2 * np.round(1.2 * member / step).astype(int) + 1)
        thick = gaussian_filter(maximum_filter(raw, tuple(int(v) for v in size)), ball / step, truncate=3.0)
        return d + near * np.clip((thick - 0.5 * member) / (0.4 * member), 0.0, 1.0) * (fine - d)

    def distance(level: float) -> np.ndarray:
        d = rounded(np.clip((field_ - level) / slope, -band, band))
        d = soft_handles.soft_min(d, np.clip(edge, -band, band), 0.5 * member)      # thin parts too meet the wall without an edge
        d = np.minimum(d, np.maximum(box, -band)) if soft_out else d
        d = np.maximum(_soft_max(d, np.clip(own, -band, band), fillet), np.minimum(own, band))
        return np.maximum(_soft_max(d, np.clip(grip, -band, band), root), np.minimum(grip, band)) if grips else d

    def volume_of(level: float) -> float:
        d = np.minimum(np.minimum(distance(level), np.maximum(np.maximum(box, own), grip) if soft_out else np.maximum(box, own)), empty)
        return float(np.clip(0.5 + d / float(step.mean()), 0.0, 1.0).sum()) * cell

    soft_out = [h for h in grips if np.any(h.box[0] < lo - 1e-3) or np.any(h.box[1] > hi + 1e-3)]      # handles that stick out of the box
    wanted = float(form["volume_mm3"])
    low, high = 0.02, 0.98
    for _ in range(12):
        check_cancelled()
        level = 0.5 * (low + high)
        if volume_of(level) > wanted:
            low = level
        else:
            high = level

    solids = [m for m in (zone_to_manifold(z) for z in sharp) if m is not None]
    walls = mf.Manifold.cube(list(hi - lo)).translate(list(lo))
    for h in soft_out:
        walls = walls + mf.Manifold.cube(list(h.box[1] - h.box[0] + 1.0)).translate(list(h.box[0] - 0.5))

    def build(level: float):
        man = _surface(distance(level), axes, step, g, band)
        if man is None:
            raise ForceFormError("Nie udało się zamknąć bryły. / The body could not be closed.")
        man = man ^ walls
        if solids:
            man = mf.Manifold.batch_boolean([man, *solids], mf.OpType.Add)
        cuts = []
        for z in spec.zones:
            if z.role in ("keep_out", "opening", "room_cavity"):
                cuts.append(_keep_out_cutter(man, z))
            elif bolt_hole(z):
                cuts.append(zone_to_manifold(z, use_hole=True, height_pad=2.0))
        for q in seats:
            free = zone_to_manifold(q)
            cuts.append(free - mf.Manifold.batch_boolean(solids, mf.OpType.Add) if solids else free)
        cuts = [c for c in (*cuts, cutter) if c is not None]
        if cuts:
            man = man - mf.Manifold.batch_boolean(cuts, mf.OpType.Add)
        pieces = sorted(man.decompose(), key=lambda q: -q.volume())
        return pieces

    if cutouts:                                                       # freeform cutouts have no exact solid: a surface of their own
        hole = np.full(X.shape, 1e3, np.float32)
        for s in cutouts:
            hole = np.minimum(hole, evaluate_strokes_sdf(X, Y, Z, [s]))
        cutter = _surface(-np.clip(hole, -band, band), axes, step, g, band)
    else:
        cutter = None

    before = None
    for turn in range(5):                                                # the grid estimate of the volume is good to about 1%; the rest by secant
        check_cancelled()
        pieces = build(level)
        volume = pieces[0].volume()
        if abs(volume / wanted - 1) < 2e-3 or turn == 4:
            break
        if before is None or abs(volume - before[1]) < 1e-6 * wanted:
            there = volume_of(level)
            rate = (volume_of(level + 0.01) - there) / 0.01 or -1.0
        else:
            rate = (volume - before[1]) / (level - before[0])
        before = (level, volume)
        level = float(np.clip(level + np.clip((wanted - volume) / rate, -0.15, 0.15), 0.01, 0.99))
    lost = [q.volume() for q in pieces[1:] if q.volume() > 0]
    mesh = manifold_to_trimesh(pieces[0])
    signed = np.minimum(np.minimum(distance(level), np.maximum(np.maximum(box, own), grip) if soft_out else np.maximum(box, own)), empty)
    info = {"level": round(level, 4), "volume_mm3": volume, "wanted_mm3": wanted, "loose_pieces": len(lost), "loose_mm3": float(sum(lost)),
            "sdf": -signed, "axes": axes, "step": step, "fillet_mm": fillet}
    return mesh, info


# ---------------------------------------------------------------------------------------------------------------------
# what the generator needs
# ---------------------------------------------------------------------------------------------------------------------
def _left_out(spec: BionicSpec) -> List[Tuple[str, str]]:
    """Settings of the other roads that this one does not know: the user should hear that they had no effect."""
    b, out = spec.bionic, []
    if spec.loads.snow_kpa > 0 or spec.loads.wind_kpa > 0:
        out.append(("śnieg i wiatr (policzy je kontrola gotowej bryły)", "snow and wind (the check of the finished body computes them)"))
    if spec.loads.surface_loads or spec.loads.load_cases:
        out.append(("obciążenia powierzchni i własna lista układów (policzy je kontrola gotowej bryły)", "area loads and your own list of load cases (the check of the finished body computes them)"))
    if b.bio_pattern != "solid":
        out.append(("wzór bioniczny", "the bionic pattern"))
    if b.construction_mode != "solid_shell":
        out.append(("typ konstrukcji", "the type of construction"))
    if b.formwork.enabled:
        out.append(("szalunek", "the formwork"))
    if float(b.hollow_wall_mm or 0.0) > 0.05 or (b.design_scope == "print_3d" and b.print_structure_mode in ("hollow_shell", "bionic_infill")) or b.internal_core_mode not in ("auto", "monolithic_solid"):
        out.append(("puste wnętrze i rdzeń (forma jest lita)", "the hollow inside and the core (the form is solid)"))
    if spec.optimizer.genetic_enabled:
        out.append(("algorytm genetyczny", "the genetic algorithm"))
    return out


def notices(spec: BionicSpec, form: Dict[str, Any], info: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    given = _forces(spec)
    total, alone = float(np.linalg.norm(sum(v for _, v in given))), sum(float(np.linalg.norm(v)) for _, v in given)
    if len(given) > 1 and spec.loads.load_combination != "separate" and total < 0.6 * alone:
        out.append({**notice(
            "forces_cancel",
            f"Siły w projekcie częściowo się znoszą: razem dają {total:.0f} N, a osobno {alone:.0f} N. Forma wyrosła dla każdej siły z osobna, "
            "ale kontrola liczy tylko wszystkie naraz. Jeśli działają w różnych chwilach, włącz układy osobno, bo inaczej wynik kontroli jest zbyt łaskawy.",
            f"The forces of the project partly cancel each other: together {total:.0f} N, one by one {alone:.0f} N. The form grew for every force on its own, "
            "but the check computes only all of them at once. If they act at different times, turn on separate load cases, otherwise the result of the check is too kind."),
            "fix": {"pl": "Licz siły osobno", "en": "Compute the forces separately", "patch": {"loads": {"load_combination": "separate"}}}})
    member, asked = float(form["min_member_mm"]), float(form["asked_member_mm"])
    if member > 1.15 * asked:
        out.append(notice(
            "member_limited_by_grid",
            f"Najmniejsza grubość to około {pl_num(f'{member:.1f}')} mm zamiast {pl_num(f'{asked:.1f}')} mm: cieńszych części nie widać na tej siatce. Wyższa jakość siatki pozwoli na cieńsze.",
            f"The smallest thickness is about {member:.1f} mm instead of {asked:.1f} mm: this grid cannot show thinner parts. A higher mesh quality allows thinner ones.", level="info"))
    blocks = [z for z in own_parts(spec)[0] if z.shape in ("box", "cylinder", "polygon") and not (z.shape == "box" and z.rounded_mm > 0.5)]
    if blocks:
        listed, listed_en = names(f"„{z.name}”" for z in blocks), names(f'"{z.name}"' for z in blocks)
        out.append({**notice(
            "handles_exact",
            f"Te miejsca mają dokładnie podany kształt, więc zostały im ostre krawędzie: {listed}. Jeśli zależy Ci tylko na otworze i miejscu pod podkładkę, "
            "pozwól im wyrosnąć razem z formą.",
            f"These places have exactly the given shape, so their edges stayed sharp: {listed_en}. If only the hole and the seat of the washer matter, "
            "let them grow with the form.", level="info"),
            "fix": {"pl": "Niech wyrosną z formą", "en": "Let them grow with the form",
                    "patch": {"zones": [z.model_copy(update={"preserve_exact_thickness": False}).model_dump(mode="json") for z in spec.zones]}}})
    missed = _left_out(spec)
    if missed:
        out.append(notice("force_form_ignores", f"Forma z sił nie używa tych ustawień: {', '.join(m[0] for m in missed)}.",
                          f"The form from forces does not use these settings: {', '.join(m[1] for m in missed)}.", level="info"))
    if float(form.get("residual", 0.0)) > 1e-2:
        out.append(notice("form_not_converged", "Rachunek ugięć nie zbiegł się do końca, więc ugięcia formy są przybliżone. Rozstrzyga kontrola gotowej bryły.",
                          "The computation of the displacements did not converge fully, so those of the form are approximate. The check of the finished body decides."))
    if info["loose_mm3"] > 0.002 * info["wanted_mm3"]:
        share = 100.0 * info["loose_mm3"] / info["wanted_mm3"]
        out.append(notice("islands_removed", f"Usunięto części oderwane od głównej bryły: {info['loose_pieces']} ({pl_num(f'{share:.1f}')}% całości).",
                          f"Parts detached from the main body were removed: {info['loose_pieces']} ({share:.1f}% of the whole)."))
    if abs(info["volume_mm3"] / info["wanted_mm3"] - 1) > 0.02:
        out.append(notice("volume_missed", f"Bryła ma {info['volume_mm3'] / 1000:.0f} cm³ zamiast {info['wanted_mm3'] / 1000:.0f} cm³.",
                          f"The body has {info['volume_mm3'] / 1000:.0f} cm³ instead of {info['wanted_mm3'] / 1000:.0f} cm³."))
    return out


def report(form: Dict[str, Any], info: Dict[str, Any]) -> Dict[str, Any]:
    """Plain numbers for `solver_meta["force_form"]`."""
    return {
        "displacement_at_forces_mm": {k: round(float(v), 4) for k, v in form["cases_mm"].items()},
        "worst_case": max(form["cases_mm"], key=form["cases_mm"].get),
        "grid": list(form["grid"].n), "first_grid": form["coarse_grid"], "element_mm": [round(float(v), 3) for v in form["grid"].d],
        "symmetry": form["symmetry"], "min_member_mm": round(float(form["min_member_mm"]), 2),
        "volume_mm3": round(float(info["volume_mm3"]), 1), "wanted_volume_mm3": round(float(info["wanted_mm3"]), 1),
        "loose_pieces": info["loose_pieces"], "optimisation_s": round(float(form["seconds"]), 1),
    }


def cad_stats(spec: BionicSpec) -> Dict[str, Any]:
    """The same keys as `apply_precision_cad_finish`: here the cuts were made together with the body."""
    return {"cad_precision_applied": True, "holes_cut": sum(1 for z in spec.zones if bolt_hole(z)), "portals_cut": 0, "subdivided": False,
            "flat_base_trimmed": False, "flat_base_cut_z_mm": None, "flat_base_cut_offset_mm": 0.0}


def stress_field(result: Any, dims: Sequence[int]) -> np.ndarray:
    """Stress for the colours of the surface: material only, spread over the first empty elements."""
    full = result.xphys.reshape(dims) > 0.5
    if not full.any():
        return result.vm_stress.reshape(dims)
    near = distance_transform_edt(~full, return_distances=False, return_indices=True)
    return result.vm_stress.reshape(dims)[tuple(near)]

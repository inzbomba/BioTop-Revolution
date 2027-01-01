"""Handles, sockets and feet of the form from forces: flat only where something touches them, soft everywhere else.

A zone of the project says where a part is held and where a force acts. Unless its shape was declared exact
(`preserve_exact_thickness`), it is a place and not a block. What must be there is the core: a drum around every hole,
with an exact flat seat for the washer at its ends, and the sole on a support. The rest of the zone belongs to the
optimiser, so the form itself grows around the core. A zone without holes keeps its place with soft edges.

Distances here are positive outside and negative inside, like `zone_sdf`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np

from biotopo.models import BionicSpec, FunctionalZone

LIFT = 0.3                  # seats are made this much too high and then cut by an exact plane [mm]
SOLE = 3.0                  # thickness of the sole of a foot [mm]
BLEND = 4.0                 # drums and the sole of one handle flow into each other over this length [mm]
SKIN = 1.0                  # the form may cover the core of a compact handle this thick within its place [mm]
RIM = 2.0                    # the ball of a head bends into its flat seats over this length [mm]
FLARE = 1.1                 # radius of the trumpet in which the form widens behind a head, in radii of the head
SHAPED = ("sphere", "ellipsoid", "dome")      # round by themselves


def washer_mm(hole: float) -> float:
    """Radius of the flat seat around a hole of radius `hole`: a common washer (M6: 6 mm) and about 1 mm to spare."""
    return 1.95 * hole + 0.6


@dataclass
class Bore:
    axis: int
    centre: Tuple[float, float, float]
    hole: float
    flat: float                                   # radius of the seat
    outer: float                                  # radius of the drum
    ends: Tuple[float, float]                     # the faces of the zone along the axis
    seats: Tuple[bool, bool]                      # does the hole come out here


@dataclass
class Contact:
    axis: int
    side: int                                     # -1 lower face, +1 upper face
    face: float
    support: FunctionalZone
    on_wall: bool                                 # the wall of the box cuts it exactly


@dataclass
class Handle:
    zone: FunctionalZone
    box: Tuple[np.ndarray, np.ndarray]
    bores: List[Bore] = field(default_factory=list)
    contacts: List[Contact] = field(default_factory=list)
    walls: List[Tuple[int, int]] = field(default_factory=list)      # faces (axis, side) that lie on a wall of the box
    compact: bool = False                         # the drums stand for the whole zone
    open: List[Tuple[int, int]] = field(default_factory=list)       # faces of a compact zone where the body can arrive


def exact(zone: FunctionalZone) -> bool:
    return bool(zone.preserve_exact_thickness)


def _cross(axis: int) -> Tuple[int, int]:
    return tuple(a for a in range(3) if a != axis)


def outline(zone: FunctionalZone, axis: int) -> Optional[FunctionalZone]:
    """The zone made endless along `axis`: its distance is the distance to its outline on the face. None: it has no such outline."""
    if zone.shape == "box":
        size = [zone.radius, zone.hole_radius if zone.hole_radius > 0.2 else zone.radius, zone.height]
        size[axis] = 2e4 if axis == 2 else 1e4
        return zone.model_copy(update={"radius": size[0], "hole_radius": size[1], "height": size[2], "rounded_mm": 0.0})
    if zone.shape in ("cylinder", "polygon") and "xyz".index(zone.axis) == axis:
        return zone.model_copy(update={"height": 2e4})
    return None


def lies_on(support: FunctionalZone, lo: np.ndarray, hi: np.ndarray) -> List[Tuple[int, int]]:
    """Walls of the box (axis, side) that the support lies on with its broad face. A plate on one wall also reaches the walls
    beside it with its narrow edge, but nothing holds the form there."""
    from biotopo.engine.force_form import _zone_box

    a, b = _zone_box(support)
    met = [(i, side) for i in range(3) for side, wall in ((-1, lo[i]), (1, hi[i]))
           if a[i] <= wall + 0.3 and b[i] >= wall - 0.3 and outline(support, i) is not None]
    if not met:
        return []
    thin = min(float(b[i] - a[i]) for i, _ in met)
    return [(i, side) for i, side in met if float(b[i] - a[i]) <= 1.01 * thin]


def _bores(zone: FunctionalZone, box, spec: BionicSpec) -> List[Bore]:
    from biotopo.engine.force_form import bolt_hole

    if zone.shape in SHAPED:
        return []
    out: List[Bore] = []
    lo, hi = box
    c = 0.5 * (lo + hi)
    holes = [(z, z.radius) for z in spec.zones if z.role == "keep_out" and z.shape == "cylinder"]
    if bolt_hole(zone):
        holes.append((zone, zone.hole_radius))
    for z, r in holes:
        a = "xyz".index(z.axis)
        across = _cross(a)
        at = np.array(z.center, float)
        own = "xyz".index(zone.axis) if zone.shape == "cylinder" else -1
        if own == a:
            room = zone.radius - float(np.hypot(*[at[q] - c[q] for q in across]))
        else:
            room = min(min(at[q] - lo[q], hi[q] - at[q]) for q in across)
            if own >= 0:
                side = next(q for q in across if q != own)
                room = min(room, 0.8 * zone.radius - abs(at[side] - c[side]))
        z0, z1 = at[a] - 0.5 * z.height, at[a] + 0.5 * z.height
        if room < r + 1.5 or min(z1, hi[a]) - max(z0, lo[a]) < 0.5 * (hi[a] - lo[a]):
            continue                                                  # beside the zone, or a pocket much too large for a screw
        flat = min(washer_mm(r), room - 0.5)
        near = max(3.0, 1.5 * r)                                      # a hole that runs on is not made for a washer here
        if z is zone:
            seats = (True, True)
        else:
            seats = (-0.05 <= lo[a] - z0 <= near, -0.05 <= z1 - hi[a] <= near)
        out.append(Bore(a, tuple(at), r, flat, max(flat + 0.5, min(flat + 2.5, room - 0.35 * BLEND)), (float(lo[a]), float(hi[a])), seats))
    return out


def _open_sides(h: Handle, spec: BionicSpec, envelope) -> List[Tuple[int, int]]:
    """Faces with no seat, no wall of the box and no pocket in front of them."""
    from biotopo.engine.topo_solver import zone_sdf

    lo, hi = h.box
    mid, half = 0.5 * (lo + hi), 0.5 * (hi - lo)
    seats = {(b.axis, side) for b in h.bores for side, open_ in ((-1, b.seats[0]), (1, b.seats[1])) if open_}
    out = []
    for axis in range(3):
        u, v = _cross(axis)
        for side in (-1, 1):
            if (axis, side) in seats or (axis, side) in h.walls:
                continue
            i, j = np.meshgrid((-0.5, 0.0, 0.5), (-0.5, 0.0, 0.5))
            P = [np.full(9, m) for m in mid]
            P[axis] = P[axis] + side * (half[axis] + SOLE)
            P[u], P[v] = P[u] + half[u] * i.ravel(), P[v] + half[v] * j.ravel()
            if not envelope[0][axis] < P[axis][0] < envelope[1][axis]:
                continue
            if all(float(zone_sdf(*P, z).min()) > 0.0 for z in spec.zones if z.role in ("keep_out", "opening", "room_cavity")):
                out.append((axis, side))
    return out


def handles(spec: BionicSpec, parts: Sequence[FunctionalZone], envelope) -> List[Handle]:
    """The parts whose shape is not exact, with everything that touches them."""
    from biotopo.engine.force_form import _zone_box, supports

    out = []
    for z in parts:
        if exact(z):
            continue
        h = Handle(z, _zone_box(z))
        lo, hi = h.box
        h.walls = [(i, side) for i in range(3) for side, face, wall in ((-1, lo[i], envelope[0][i]), (1, hi[i], envelope[1][i])) if abs(face - wall) < 0.3]
        h.bores = _bores(z, h.box, spec)
        h.compact = any(max(0.5 * (hi[q] - lo[q]) for q in _cross(b.axis)) <= 2.2 * b.flat for b in h.bores)
        h.open = _open_sides(h, spec, envelope) if h.compact else []
        for s in supports(spec):
            a_, b_ = _zone_box(s)
            if np.any(a_ > hi + 0.3) or np.any(b_ < lo - 0.3):
                continue
            for axis, side in lies_on(s, *envelope):
                face = float(lo[axis] if side < 0 else hi[axis])
                if abs(face - envelope[0 if side < 0 else 1][axis]) < 0.3:
                    h.contacts.append(Contact(axis, side, face, s, True))
            if s is z and s.role == "ground_contact" and outline(s, 2) is not None and not any(c.axis == 2 and c.side < 0 for c in h.contacts):
                h.contacts.append(Contact(2, -1, float(lo[2]), s, False))
        out.append(h)
    return out


def _rounded(side: np.ndarray, end: np.ndarray, e: float) -> np.ndarray:
    """A prism from the distance to its outline and to its ends, with edges of the radius `e`."""
    q, p = side + e, end + e
    return np.hypot(np.maximum(q, 0.0), np.maximum(p, 0.0)) + np.minimum(np.maximum(q, p), 0.0) - e


def soft_min(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1 - h) + a * h - k * h * (1 - h)


def _soft_zone(h: Handle, P: Sequence[np.ndarray]) -> np.ndarray:
    """The zone with round edges; a face on a support stays whole."""
    from biotopo.engine.topo_solver import zone_sdf

    z = h.zone
    if z.shape in SHAPED:
        return zone_sdf(*P, z)
    lo, hi = h.box
    mid, half = 0.5 * (lo + hi), 0.5 * (hi - lo)
    Q = list(P)
    for c in h.contacts:                                              # beyond the middle the zone goes on: no edge at the contact
        Q[c.axis] = np.maximum(Q[c.axis], mid[c.axis]) if c.side < 0 else np.minimum(Q[c.axis], mid[c.axis])
    e = (0.85 if half.max() < 2.0 * half.min() else 0.6) * float(half.min())      # a cube becomes a knob, a plate stays a plate
    if z.shape == "box":
        rest = [np.abs(q - m) - (v - e) for q, m, v in zip(Q, mid, half)]
        far = np.sqrt(sum(np.maximum(r, 0.0) ** 2 for r in rest))
        d = far + np.minimum(np.maximum(np.maximum(rest[0], rest[1]), rest[2]), 0.0) - e
    else:
        axis = "xyz".index(z.axis)
        d = _rounded(zone_sdf(*Q, outline(z, axis)), np.abs(Q[axis] - mid[axis]) - half[axis], e)
    for c in h.contacts:
        if not c.on_wall:
            d = np.maximum(d, c.side * (P[c.axis] - c.face))
    return d


def _head(h: Handle) -> Optional[Tuple[np.ndarray, float]]:
    """One hole, or holes that cross in one point, in a compact place: the head of a joint, a ball with a flat seat at every
    hole (centre, radius). A long eye and a foot with one hole stay a drum."""
    if not h.compact:
        return None
    first = h.bores[0]
    centre = np.array(first.centre, float)
    other = next((b for b in h.bores if b.axis != first.axis), None)
    if other is not None:
        centre[first.axis] = other.centre[first.axis]
    elif len(h.bores) == 1 and h.open and not h.contacts and first.ends[1] - first.ends[0] <= 3.4 * first.flat:
        centre[first.axis] = 0.5 * sum(first.ends)
    else:
        return None
    for b in h.bores:
        if any(abs(b.centre[q] - centre[q]) > 0.5 for q in _cross(b.axis)):
            return None
    reach = [np.hypot(max(b.ends[1] - centre[b.axis], centre[b.axis] - b.ends[0]), b.flat) for b in h.bores]
    return centre, float(max(reach)) + 0.35 * RIM                     # what the bend into the seat takes away


def _ball(h: Handle, head: Tuple[np.ndarray, float], P: Sequence[np.ndarray]) -> np.ndarray:
    centre, radius = head
    d = np.sqrt(sum((q - c) ** 2 for q, c in zip(P, centre))) - radius
    seats = {(b.axis, side) for b in h.bores for side, open_ in ((-1, b.seats[0]), (1, b.seats[1])) if open_}
    for axis in range(3):
        for side, face in ((-1, h.box[0][axis]), (1, h.box[1][axis])):
            plane = side * (P[axis] - face)
            if (axis, side) in seats:
                d = -soft_min(-d, LIFT - plane, RIM)
            elif (axis, side) not in h.open:                          # towards the body the ball stays whole: that is its neck
                d = -soft_min(-d, -plane, 1.75 * BLEND)
    return d


def core(h: Handle, P: Sequence[np.ndarray]) -> np.ndarray:
    """What must be there. Seats of washers stand out by `LIFT`; `seat_cutters` cut them flat."""
    from biotopo.engine.topo_solver import zone_sdf

    head = _head(h)
    pieces = [] if head is None else [_ball(h, head, P)]
    for b in h.bores if head is None else []:
        u, v = _cross(b.axis)
        away = np.hypot(P[u] - b.centre[u], P[v] - b.centre[v]) - b.outer
        q = P[b.axis]
        end = np.maximum(b.ends[0] - LIFT * b.seats[0] - q, q - b.ends[1] - LIFT * b.seats[1])
        pieces.append(_rounded(away, end, max(b.outer - b.flat, 0.5)))
    if h.compact:
        for c in h.contacts:
            q = P[c.axis]
            side = zone_sdf(*P, outline(c.support, c.axis))
            own = outline(h.zone, c.axis)
            if own is not None:
                side = np.maximum(side, zone_sdf(*P, own))
            sole = _rounded(side, -c.side * (q - c.face) - SOLE, 0.6 * SOLE)
            pieces.append(sole if c.on_wall else np.maximum(sole, c.side * (q - c.face)))
    else:
        pieces.append(_soft_zone(h, P))
    d = pieces[0]
    for p in pieces[1:]:
        d = soft_min(d, p, BLEND)
    return d.astype(np.float32)


def _trumpet(h: Handle, head: Tuple[np.ndarray, float], P: Sequence[np.ndarray]) -> np.ndarray:
    """Room behind the head of a joint, positive inside: a waist a little narrower than the head, then the form widens along
    an arc, like a bone behind its head. Without it the body would end flat against the pockets beside the head: a groove."""
    centre, radius = head
    bend = FLARE * radius
    out = np.full(P[0].shape, -1e3)
    for axis, side in h.open:
        u, v = _cross(axis)
        away = np.hypot(P[u] - centre[u], P[v] - centre[v])
        along = side * (P[axis] - centre[axis])
        end = side * ((h.box[1] if side > 0 else h.box[0])[axis] - centre[axis])
        waist = 0.93 * min(0.5 * float(h.box[1][q] - h.box[0][q]) for q in (u, v))
        start = end + 0.5 * SOLE
        arc = np.hypot(away - waist - bend, along - start) - bend
        tube = np.where((along < start) & (away < waist + bend), waist - away, arc)
        cone = tube - 0.6 * np.maximum(1.4 * end - along, 0.0)      # the form begins as a cone inside the head, not beside its seats
        out = np.maximum(out, np.where(away < waist + bend, cone, tube))
    return out


def room(h: Handle, P: Sequence[np.ndarray], blocked: np.ndarray, blend: float = 0.0) -> np.ndarray:
    """Where the form may grow, positive inside: anywhere around a handle, but it does not fill the corners of its place,
    otherwise the block would come back. Behind the head of a joint it widens in a trumpet.
    `blend`: the length over which the handle and the form flow into each other; the form stays that much below a head, or the head would swell.
    `blocked`: points in a pocket or outside the box; a face of the place on that side is closed, or a film would stay on it."""
    from biotopo.engine.topo_solver import zone_sdf

    if not h.compact:
        return np.full(P[0].shape, 1e3, np.float32)
    head = _head(h)
    if head is not None and h.open:
        return np.maximum(_trumpet(h, head, P), -core(h, P) - blend).astype(np.float32)
    skin, out = SKIN - core(h, P), zone_sdf(*P, h.zone)
    return np.where((out > 0.0) & ~(blocked & (out < 2.0 * SOLE)), np.maximum(skin, out + SOLE), np.maximum(skin, -SOLE)).astype(np.float32)


def seat_cutters(h: Handle) -> List[FunctionalZone]:
    """Free room for the washer, the nut and the tool in front of every seat; its bottom is the exact plane of the seat."""
    out = []
    for i, b in enumerate(h.bores):
        for side, face, open_ in ((-1, b.ends[0], b.seats[0]), (1, b.ends[1], b.seats[1])):
            if not open_ or any(c.axis == b.axis and c.side == side for c in h.contacts):
                continue
            length = 2.4 * b.hole + 1.0
            centre = list(b.centre)
            centre[b.axis] = face + side * 0.5 * length
            out.append(FunctionalZone(name=f"{h.zone.name}_seat{i}{'-+'[side > 0]}", role="keep_out", shape="cylinder", axis="xyz"[b.axis],
                                      center=tuple(centre), radius=b.flat + 1.5, height=length))
    return out

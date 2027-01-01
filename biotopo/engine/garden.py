"""The Garden: four offspring of a finished thing, and children of any two of them, without an AI.

The forces, the supports, the places that must stay empty and the plates that people touch are the same in every plant. What differs are the genes:

* `thick`   how much material (1 = as in the parent), `flare` how much wider the parts get towards their supports, like roots;
* `waist`   the form draws in (below 0) or swells (above 0) half-way between its supports and its loads;
* `twist`, `lean`  the ways of the forces turn round that line or lean aside;
* `strands` a rod becomes two or three thinner ones wound round each other;
* `meet`, `arch`  only for a thing that nobody drew: how far on the way to the loads its limbs meet, and how high they arch over the straight way.

A thing drawn with rods is bent by one smooth field that is still at the supports, loads and plates, so rods that met still meet. A thing that grew from
its forces has no rods, so its plants get their own: a tapering limb from every support, all running into one neck that ends at the load. (Growing such
plants anew with `force_form`, with round stones in the way, was tried on 30 December: on a sketch grid they came out heavy, full of holes and uglier than
their parent, and with little material as crumbs of a truss, in 12-54 s each. Limbs take 3-5 s.) Nothing here judges strength: a plant is a sketch until the usual check of the finished body has seen it.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from biotopo.alive import drawn
from biotopo.engine.genetic import _clamp
from biotopo.models import BionicSpec, FunctionalZone, OrganicStroke

LIMITS = {"thick": (0.45, 2.0), "flare": (0.0, 0.8), "waist": (-0.85, 0.5), "twist": (-110.0, 110.0), "lean": (-0.25, 0.25), "strands": (1, 3), "meet": (0.35, 0.95), "arch": (-0.35, 0.35)}
CROWDED = -0.38                                                      # the most a crowd of rods draws in
STONE = "kamien_ogrodu"                                              # zones that gardens of 30 December put in; they never pass to the next generation
SHARE = 0.5                                                          # a plant of limbs as thick as its parent has this share of its material: a grown body is mostly full


class NoGarden(ValueError):
    """Why nothing can be sown from this thing, in both languages."""

    def __init__(self, pl: str, en: str) -> None:
        super().__init__(pl)
        self.pl, self.en = pl, en


@dataclass(frozen=True)
class Genes:
    thick: float = 1.0
    flare: float = 0.0
    waist: float = 0.0
    twist: float = 0.0
    lean: float = 0.0
    strands: int = 1
    meet: float = 0.6
    arch: float = 0.0
    seed: int = 1

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _held(g: Genes) -> Genes:
    out = {k: _clamp(getattr(g, k), lo, hi) for k, (lo, hi) in LIMITS.items()}
    return replace(g, **{k: int(round(v)) if k == "strands" else round(float(v), 3) for k, v in out.items()})


KINDS = (("slender", "Smukła", "Slender"), ("strong", "Mocna", "Strong"), ("open", "Ażurowa", "Openwork"), ("bold", "Śmiała mutacja", "Bold mutation"))


def first_genes(spec: BionicSpec, seed: int = 1) -> List[Tuple[str, Genes]]:
    """The four of the first sowing. `seed`: another one gives the other hand of the twist and other arches."""
    way = 1.0 if seed % 2 else -1.0
    return [(k, _held(g)) for k, g in (
        ("slender", Genes(thick=0.62, waist=-0.34, flare=0.1, meet=0.6 + 0.04 * way, seed=seed)),
        ("strong", Genes(thick=1.55, waist=0.16, flare=0.55, meet=0.93, arch=0.05, seed=seed + 1)),
        ("open", Genes(thick=0.82, waist=0.22, strands=3, meet=0.8, arch=0.05 * way, seed=seed + 2)),
        ("bold", Genes(thick=1.1, waist=-0.7, twist=80.0 * way, lean=0.13 * way, flare=0.45, meet=0.5, arch=0.3, seed=seed + 3)))]


def cross(a: Genes, b: Genes, seed: int = 1) -> List[Tuple[str, Genes]]:
    """Four children: one after each parent with something of the other, one half-way, one with a jump of its own."""
    rng = np.random.default_rng(int(seed) * 7919 + a.seed * 31 + b.seed)

    def child(w: float, jump: float) -> Genes:
        out: Dict[str, Any] = {}
        for k, (lo, hi) in LIMITS.items():
            x, y = float(getattr(a, k)), float(getattr(b, k))
            mean = math.exp(w * math.log(x) + (1 - w) * math.log(y)) if k == "thick" else w * x + (1 - w) * y
            out[k] = mean + jump * (hi - lo) * float(rng.normal())
        return _held(Genes(**{**out, "strands": round(out["strands"])}, seed=int(rng.integers(1, 1 << 30))))

    return [("first", child(0.75, 0.03)), ("second", child(0.25, 0.03)), ("middle", child(0.5, 0.05)), ("jump", child(0.5, 0.17))]


def after_one(parent: Genes, trait: Genes) -> Genes:
    """A child of one plant: its parent with one of the four characters laid over it."""
    out = {k: float(getattr(parent, k)) + float(getattr(trait, k)) for k in ("flare", "waist", "twist", "lean")}
    return _held(Genes(thick=parent.thick * trait.thick, strands=max(parent.strands, trait.strands), meet=0.5 * (parent.meet + trait.meet), arch=0.5 * (parent.arch + trait.arch), seed=trait.seed, **out))


# ------------------------------------------------------------------------------------------------ what stays, and the line from the supports to the loads
def _own_zones(spec: BionicSpec) -> List[FunctionalZone]:
    return [z for z in spec.zones if not z.name.startswith(STONE)]


def _line(spec: BionicSpec) -> Tuple[np.ndarray, np.ndarray, float]:
    """(a point, direction, length) from the middle of the supports to the middle of the loads; upwards when they lie together."""
    held = [z.center for z in _own_zones(spec) if z.role in ("anchor", "ground_contact")]
    loads = [z.center for z in _own_zones(spec) if z.role == "load"]
    box = np.asarray(spec.bounding_box_mm, float)
    if not held or not loads:
        p = np.asarray([q for s in spec.strokes for q in s.points] or [(0.0, 0.0, 0.0)], float)
        lo, hi = p.min(0), p.max(0)
        return np.array([*(0.5 * (lo + hi))[:2], lo[2]]), np.array([0.0, 0.0, 1.0]), max(float(hi[2] - lo[2]), 1.0)
    a, b = np.mean(np.asarray(held, float), 0), np.mean(np.asarray(loads, float), 0)
    if any(z.role == "ground_contact" for z in _own_zones(spec)):     # what stands on the ground grows upwards, also when somebody leans on its back
        return a, np.array([0.0, 0.0, 1.0]), max(float(b[2] - a[2]), 0.3 * float(box[2]), 1.0)
    d = b - a
    if float(np.linalg.norm(d)) < 0.2 * float(box.max()):
        return a, np.array([0.0, 0.0, 1.0]), max(0.6 * float(box[2]), 1.0)
    return a, d / float(np.linalg.norm(d)), float(np.linalg.norm(d))


def _away(spec: BionicSpec, p: np.ndarray) -> np.ndarray:
    """Distance from the supports, the loads and the parts that are not rods."""
    far = np.full(len(p), np.inf)
    for z in _own_zones(spec):
        if z.role not in ("keep_out", "opening", "room_cavity"):
            half = np.array([z.radius, z.radius, float(z.radius) if z.shape == "sphere" else 0.5 * float(z.height)])
            far = np.minimum(far, np.linalg.norm(np.maximum(np.abs(p - np.asarray(z.center, float)) - half, 0.0), axis=1))
    for st in spec.strokes:
        if st.kind in ("plate", "ring") and st.points:
            far = np.minimum(far, np.maximum(_from_part(st, p), 0.0))
    return far


def _bent(spec: BionicSpec, p: np.ndarray, g: Genes, reach: float) -> np.ndarray:
    """One smooth field for all rods: a single soft arch between the places that stay. `reach`: how far from those places the furthest rod gets."""
    base, way, length = _line(spec)
    swell = np.sin(0.5 * np.pi * np.clip(_away(spec, p) / max(reach, 1e-9), 0.0, 1.0)) ** 1.5
    foot = base + np.outer((p - base) @ way, way)
    out = p - foot
    turn = np.radians(g.twist) * swell
    side = np.cross(way, out)
    aside = _across(way)[0]
    return foot + (out * np.cos(turn)[:, None] + side * np.sin(turn)[:, None]) * (1.0 + g.waist * swell)[:, None] + g.lean * length * swell[:, None] * aside


def _across(way: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    a = np.cross(way, [0.0, 0.0, 1.0]) if abs(way[2]) < 0.9 else np.cross(way, [0.0, 1.0, 0.0])
    a = a / max(float(np.linalg.norm(a)), 1e-9)
    return a, np.cross(way, a)


def _finer(st: OrganicStroke, n: int = 8) -> np.ndarray:
    from biotopo.engine import topo_solver as ts

    p = np.array([q[0] for q in ts._stroke_samples(st)], float)
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    u = np.linspace(0.0, s[-1], n)
    return np.stack([np.interp(u, s, p[:, c]) for c in range(3)], 1)


def _thinned(rods: Sequence[OrganicStroke]) -> set:
    """Names of rods that an airy plant does without when its rods are too thin to be split: every other pair of a crown of eight or more twins."""
    from biotopo.engine.rounds import twins

    return {st.name for group in twins(rods) if len(group) >= 8 for i, (st, _turned) in enumerate(group) if i % 4 > 1}


def _woven(spec: BionicSpec, g: Genes, least: float) -> List[OrganicStroke]:
    rods = [s for s in spec.strokes if s.kind == "spine" and len(s.points) > 1]
    lengths = {id(s): float(np.linalg.norm(np.diff(np.asarray(s.points, float), axis=0), axis=1).sum()) for s in rods}
    split = {id(s) for s in sorted(rods, key=lambda s: -(s.radius_start + s.radius_end) * lengths[id(s)])[:24]} if g.strands > 1 else set()
    base, way, length = _line(spec)
    lo, hi = np.min([np.min(np.asarray(s.points, float), 0) for s in rods], 0), np.max([np.max(np.asarray(s.points, float), 0) for s in rods], 0)
    reach = float(np.percentile(np.concatenate([_away(spec, _finer(s)) for s in rods]), 98))
    moving = sum(float(_away(spec, _finer(s)).max()) > 0.5 * reach for s in rods)
    if moving > 10:                                                  # a basket of many rods drawn into one trunk is a lump, not a form
        g = replace(g, waist=max(g.waist, CROWDED))
    fits = [s for s in rods if id(s) in split and min(s.radius_start, s.radius_end) * math.sqrt(g.thick) / math.sqrt(g.strands) * 1.06 >= least]
    gone = _thinned(rods) if g.strands > 1 and not fits else set()
    out: List[OrganicStroke] = []
    for st in spec.strokes:
        if st.name in gone:
            continue
        if st.kind != "spine" or len(st.points) < 2:
            out.append(st.model_copy(deep=True))
            continue
        p = np.clip(_bent(spec, _finer(st), g, reach), lo, hi)
        h = np.clip((p[[0, -1]] - base) @ way / length, 0.0, 1.0)
        k = math.sqrt(g.thick) * (1.0 + g.flare * (1.0 - h) ** 2)
        r = np.maximum(np.array([st.radius_start, st.radius_end]) * k, least)
        change = lambda q, a, name: st.model_copy(update={"name": name, "points": [tuple(round(float(v), 3) for v in x) for x in q], "radius_start": round(float(a[0]), 3), "radius_end": round(float(a[1]), 3),  # noqa: E731
                                                          **{key: round(float(getattr(st, key)) * float(kk), 3) for key, kk in (("thickness_start", k[0]), ("thickness_end", k[1]), ("width_start", k[0]), ("width_end", k[1])) if getattr(st, key) is not None}}, deep=True)
        thin = r / math.sqrt(g.strands) * 1.06
        if id(st) not in split or thin.min() < least or lengths[id(st)] < 7.0 * float(r.max()):
            out.append(change(p, r, st.name))
            continue
        t = np.gradient(p, axis=0)
        t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
        a = np.cross(t, [0.0, 0.0, 1.0] if abs(t[len(t) // 2][2]) < 0.8 else [1.0, 0.0, 0.0])
        a /= np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-9)
        b = np.cross(t, a)
        u = np.linspace(0.0, 1.0, len(p))
        apart = (1.9 * float(r.mean()) * np.sin(np.pi * u) ** 0.7) * np.minimum(1.0, lengths[id(st)] / (14.0 * float(r.mean())))
        for i in range(g.strands):
            turn = 2.0 * np.pi * (i / g.strands + 0.55 * u)
            out.append(change(p + apart[:, None] * (np.cos(turn)[:, None] * a + np.sin(turn)[:, None] * b), thin, st.name if i == 0 else f"{st.name}_splot{i + 1}"))
    return out


# ------------------------------------------------------------------------------------------------ limbs for a thing that nobody drew
def _apart(centres: Sequence[Sequence[float]], near: float) -> List[np.ndarray]:
    """Places without those that lie together: several forces often act on one eye."""
    out: List[np.ndarray] = []
    for c in (np.asarray(q, float) for q in centres):
        if all(float(np.linalg.norm(c - q)) > near for q in out):
            out.append(c)
    return out


def _soft_line(p: np.ndarray, way_p: np.ndarray, q: np.ndarray, way_q: np.ndarray, n: int = 6) -> np.ndarray:
    t, far = np.linspace(0.0, 1.0, n)[:, None], float(np.linalg.norm(q - p))
    return (2 * t ** 3 - 3 * t ** 2 + 1) * p + (t ** 3 - 2 * t ** 2 + t) * far * way_p + (3 * t ** 2 - 2 * t ** 3) * q + (t ** 3 - t ** 2) * far * way_q


def _material(p: np.ndarray, r0: float, r1: float) -> float:
    return math.pi / 3.0 * (r0 * r0 + r0 * r1 + r1 * r1) * float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())


def _limbs(spec: BionicSpec, g: Genes, volume: float) -> List[OrganicStroke]:
    """A limb from every support, tapering, all into one neck; from there one neck to every load. `volume`: of all of them."""
    size = float(max(spec.bounding_box_mm))
    held = [z for z in _own_zones(spec) if z.role in ("anchor", "ground_contact")]
    pushed = [z for z in _own_zones(spec) if z.role == "load" and np.abs(z.force_vector).sum() > 1e-3]
    loads = _apart([z.center for z in pushed], 0.06 * size)
    base, way, length = _line(spec)
    feet = _apart([z.center for z in held], 0.02 * size)
    if len(feet) == 1:                                               # one support: three limbs out of one foot
        a, b = _across(way)
        r = 0.55 * float(held[0].radius)
        feet = [feet[0] + r * (math.cos(t) * a + math.sin(t) * b) for t in (0.5, 2.6, 4.7)]
    goal = np.mean(loads, axis=0)
    a, b = np.mean(feet, axis=0), goal
    up = np.array([0.0, 0.0, 1.0]) - way[2] * way
    up = up / np.linalg.norm(up) if np.linalg.norm(up) > 0.3 else _across(way)[0]
    joint = a + g.meet * (b - a) + g.arch * float(np.linalg.norm(b - a)) * up
    onward = way + 0.9 * (goal - joint) / max(float(np.linalg.norm(goal - joint)), 1e-9)
    onward /= max(float(np.linalg.norm(onward)), 1e-9)
    parts, names = [], []
    for p in feet:
        out = way + 0.5 * (joint - p) / max(float(np.linalg.norm(joint - p)), 1e-9)
        parts.append((_soft_line(p, 1.35 * out / max(float(np.linalg.norm(out)), 1e-9), joint, onward), 1.0, 0.72))      # straight at first, so that a screw stays in the middle of the limb
        names.append(f"konar_{len(names) + 1}")
    for i, q in enumerate(loads):
        end = (q - joint) / max(float(np.linalg.norm(q - joint)), 1e-9)
        start = joint - 0.02 * length * onward
        z = next(z for z in pushed if np.allclose(z.center, q))
        bore = np.eye(3)["xyz".index(z.axis)]
        if z.hole_radius > 0.0 and abs(float(end @ bore)) > 0.6:     # a hole straight ahead would drill the neck away: it opens like a cup and holds the ring
            a, b = _across(bore)
            ring, first = 0.5 * (float(z.hole_radius) + float(z.radius)), np.asarray(feet[0], float) - q
            turn = math.atan2(float(first @ b), float(first @ a))
            for m in range(4):
                t = turn + 0.5 * math.pi * m
                aim = q + ring * (math.cos(t) * a + math.sin(t) * b)
                parts.append((_soft_line(start, onward, aim, 0.7 * end), 0.52, 0.40))
                names.append(f"szyja_{i + 1}_{m + 1}")
        else:
            parts.append((_soft_line(start, onward, q, end), 0.87, 0.62))
            names.append(f"szyja_{i + 1}")
    whole = sum(_material(p, r0, r1) for p, r0, r1 in parts)
    k = math.sqrt(volume / max(whole, 1e-9))
    return [OrganicStroke(name=n, kind="spine", points=[tuple(round(float(v), 3) for v in x) for x in p], radius_start=round(k * r0, 3), radius_end=round(k * r1, 3)) for n, (p, r0, r1) in zip(names, parts)]


def _from_part(st: OrganicStroke, p: np.ndarray) -> np.ndarray:
    q = np.asarray(st.points, float)
    if st.kind == "ring" or len(q) < 2:
        off = p - q[0]
        return np.hypot(np.hypot(off[:, 0], off[:, 1]) - float(st.radius_start), off[:, 2]) - float(st.radius_end)
    n = np.asarray(st.plane_normal if st.plane_normal is not None else (0.0, 0.0, 1.0), float)
    n /= max(float(np.linalg.norm(n)), 1e-9)
    wide = 0.5 * float(max(st.width_start or 0.0, st.width_end or 0.0, 2.0 * st.radius_start * st.flatten_y))
    near = np.full(len(p), np.inf)
    for a, b in zip(q[:-1], q[1:]):
        e = b - a
        t = np.clip((p - a) @ e / max(float(e @ e), 1e-9), 0.0, 1.0)
        off = p - a - t[:, None] * e
        up = off @ n
        near = np.minimum(near, np.hypot(np.maximum(np.linalg.norm(off - up[:, None] * n, axis=1) - wide, 0.0), up))
    return near


def _grown(spec: BionicSpec, g: Genes, volume: float, least: float) -> BionicSpec:
    out = spec.model_copy(deep=True)
    out.zones = _own_zones(out)
    wanted = SHARE * g.thick * volume
    out.strokes = [*_limbs(spec, g, wanted), *(s for s in out.strokes if s.kind == "cutout")]
    out.strokes = _woven(out, replace(g, thick=1.0), least)
    rods = [s for s in out.strokes if s.kind == "spine"]
    k = math.sqrt(wanted / max(sum(_material(np.asarray(s.points, float), s.radius_start, s.radius_end) for s in rods), 1e-9))
    for s in rods:                                                   # wide roots and longer ways take their material from the whole
        s.radius_start, s.radius_end = round(max(k * s.radius_start, least), 3), round(max(k * s.radius_end, least), 3)
    out.optimizer.method = "sko_tree" if out.optimizer.method == "force_form" else out.optimizer.method
    out.optimizer.genetic_enabled, out.optimizer.symmetry = False, []
    out.bionic.bio_pattern, out.bionic.construction_mode = "solid", "solid_shell"
    out.bionic.bio_patterns_mix, out.bionic.construction_modes_mix = [], []
    return out


def can_grow(spec: BionicSpec) -> bool:
    """Has the thing supports and forces from which a form can grow by itself?"""
    zones = _own_zones(spec)
    return any(z.role in ("anchor", "ground_contact") for z in zones) and any(z.role == "load" and np.abs(z.force_vector).sum() > 1e-3 for z in zones) and not any(s.surface_pressure_kpa for s in spec.strokes)


def ask(spec: BionicSpec) -> None:
    """Raises `NoGarden` with the reason when nothing can be sown from this thing."""
    if spec.external_body is not None:
        raise NoGarden("Tej bryły program nie narysował, wczytano ją z pliku. Nie wie, co w niej wolno zmienić.", "The program did not draw this body, it came from a file. It does not know what may change in it.")
    if any(s.kind in ("shell", "wall") for s in spec.strokes):
        raise NoGarden("To budynek z dachem albo ścianami. Jego żebra muszą leżeć dokładnie na dachu, a Ogród tego jeszcze nie umie.", "This is a building with a roof or walls. Its ribs have to lie exactly on the roof, and the Garden cannot do that yet.")
    if not drawn(spec) and spec.bionic.formwork.enabled:
        raise NoGarden("To forma do odlewania. Najpierw wybierz kształt samej rzeczy, a formę zrób na końcu.", "This is a mould for casting. Choose the shape of the thing itself first and make the mould at the end.")
    if not drawn(spec) and not can_grow(spec):
        raise NoGarden("Ten projekt nie mówi, gdzie są podpory i siły, więc odmiany nie mają z czego wyrosnąć.", "This project does not say where the supports and forces are, so the varieties have nothing to grow from.")


def plant(root: BionicSpec, genes: Genes, volume_mm3: float) -> BionicSpec:
    """The project of one plant. `root`: the thing from which the garden was sown, `volume_mm3`: of its finished body."""
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    ask(root)
    least = max(0.5 * float(root.bionic.min_wall_mm or 0.0), 1.3 * float(estimate_solver_voxel_mm(root)))
    if can_grow(root) and not drawn(root):
        return _grown(root, genes, volume_mm3, least)
    out = root.model_copy(deep=True)
    out.zones = _own_zones(out)
    out.strokes = _woven(root, genes, least)
    return out

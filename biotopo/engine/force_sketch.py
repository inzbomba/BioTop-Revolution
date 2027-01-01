"""Force sketch: from loads, supports and used surfaces straight to forms that follow the forces.

A task says what must be held, where it may stand and which places stay free. The answer is 2-4 different principles
(bone, tree, one gesture, tendons): paths of compression and tension, a smooth body, a picture, and a project that the
generator can go on growing. It takes seconds and is a SKETCH: equilibrium, bending of a frame with stiff joints and Euler's
formula for single bars. It says nothing certain about strength; that is the job of the check of the finished body.
"""

from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

import numpy as np
from pydantic import BaseModel, Field, model_validator

from biotopo.engine.cancel import OutOfTime, check_cancelled, report_progress, time_limit
from biotopo.engine.force_body import Foot, Plate, apart, arms, end_to_end, ends_of, limb_curves, limb_radii, plate_thickness, rooted, rounded_hull, rising_limbs, sample_points, tucked, sketch_mesh, veins
from biotopo.engine.force_layout import DECK, FREE, LOAD, SUPPORT, Frame, Layout, NoEquilibrium, Rule, _symmetric, adrift, fork, grow, joined, merge_close, move_joints, pieces, prune, seed, size_limbs, straighten, symmetries, without_idle
from biotopo.engine.load_habits import SIDE_SHARE
from biotopo.engine.stability import tipping
from biotopo.materials import MATERIALS
from biotopo.models import Words
from biotopo.notices import notice, pl_num

Vec3 = Tuple[float, float, float]
Span = Tuple[float, float]
VARIANT_LIMIT_S, TOTAL_LIMIT_S = 45.0, 90.0          # a sketch is a quick first move: it never keeps anybody waiting longer
UNITS_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0}
SKETCH_PL = "To szkic z sił: równowaga, zginanie ramy ze sztywnymi węzłami i wzór Eulera dla pojedynczych prętów. O wytrzymałości mówi dopiero kontrola gotowej bryły."
SKETCH_EN = "This is a sketch from forces: equilibrium, bending of a frame with stiff joints and Euler's formula for single bars. Only the check of the finished body speaks about strength."


class _Strict(BaseModel):
    model_config = {"extra": "forbid"}


class Place(_Strict):
    """Box, or a point with a radius (a sphere; with `height` a cylinder)."""

    name: str = Field(default="", max_length=60)
    box: Optional[Tuple[Span, Span, Span]] = Field(default=None, description="[[x0, x1], [y0, y1], [z0, z1]]")
    at: Optional[Vec3] = Field(default=None, description="Middle, for a cylinder also the middle of its height")
    radius: Optional[float] = Field(default=None, gt=0.0)
    height: Optional[float] = Field(default=None, gt=0.0, description="Height of a cylinder")
    axis: Literal["x", "y", "z"] = "z"

    @model_validator(mode="after")
    def _one(self) -> "Place":
        if (self.box is None) == (self.at is None):
            raise ValueError("Podaj box albo at. / Give box or at.")
        if self.box is not None and any(b[0] > b[1] for b in self.box):
            raise ValueError("box: najpierw mniejsza liczba. / box: smaller number first.")
        return self


class Screw(_Strict):
    at: Vec3 = Field(description="Where the axis of the screw meets the wall or floor")
    d: float = Field(default=5.0, gt=0.0, description="Hole")
    head: Optional[float] = Field(default=None, gt=0.0, description="Free way for the head and the screwdriver; default 2.2 x hole")


class Support(Place):
    kind: Literal["fixed", "stands"] = Field(default="fixed", description="'fixed' = bolted, founded or glued; 'stands' = only stands on the floor: no pulling, friction 0.3")
    on: Optional[Literal["floor", "wall_x-", "wall_x+", "wall_y-", "wall_y+", "ceiling"]] = Field(default=None, description="Which way the support faces: floor below, wall on the side x- ... Guessed from the shape when missing")
    screws: List[Screw] = Field(default_factory=list, max_length=12, description="Holes for screws: the form gets a flat seat around each, a hole and free access; the forces are led to them")


class Surface(_Strict):
    """A face that people or things use. The top stays exactly here."""

    name: str = Field(default="powierzchnia", max_length=60)
    kind: Literal["shelf", "seat", "table", "roof", "deck", "other"] = "other"
    x: Span
    y: Span
    z: float = Field(description="Height of the upper face (of the edge, when domed)")
    kpa: Optional[float] = Field(default=None, ge=0.0, description="Load per area, downwards")
    total_n: Optional[float] = Field(default=None, ge=0.0, description="Or the whole load in newtons")
    thickness: Optional[float] = Field(default=None, gt=0.0)
    rise: Optional[float] = Field(default=None, ge=0.0, description="Height of the dome; 0 = flat. Default: flat, a roof 6% of its shorter side")
    rounding: float = Field(default=0.5, ge=0.0, le=1.0, description="0 = rectangle, 1 = ellipse")
    rim: float = Field(default=0.0, ge=0.0, description="Height of a raised edge all around that keeps things from sliding off (pots, tools)")
    from_above: bool = Field(default=False, description="May the structure pass above it (mast, stays)?")
    label: Optional[Words] = Field(default=None, description="What presses or pushes here, in two to four plain words, {pl, en}")
    why: Optional[Words] = Field(default=None, description="One short sentence: where the value comes from, {pl, en}")
    said: bool = Field(default=False, description="True only when the user gave this value")
    instead: bool = Field(default=False, description="The same weight in another place or way, e.g. on the edge: it never acts together with the others")

    @model_validator(mode="after")
    def _load(self) -> "Surface":
        if self.rim > min(self.x[1] - self.x[0], self.y[1] - self.y[0]) > 0.0:
            raise ValueError("rim: rant wyższy niż szerokość powierzchni. / a rim taller than the surface is wide.")
        if (self.kpa is None) == (self.total_n is None):
            raise ValueError("Podaj kpa albo total_n. / Give kpa or total_n.")
        if not (self.x[0] < self.x[1] and self.y[0] < self.y[1]):
            raise ValueError("x i y: najpierw mniejsza liczba. / smaller number first.")
        return self


class Load(Place):
    force_n: Vec3
    either_way: bool = Field(default=False, description="The force may also act the opposite way (pushing and pulling)")
    label: Optional[Words] = Field(default=None, description="What presses or pushes here, in two to four plain words, {pl, en}")
    why: Optional[Words] = Field(default=None, description="One short sentence: where the value comes from, {pl, en}")
    said: bool = Field(default=False, description="True only when the user gave this value")
    instead: bool = Field(default=False, description="The same weight in another place or way, e.g. on the edge: it never acts together with the others")


class SketchTask(_Strict):
    name: str = Field(default="Szkic z sil", max_length=80)
    units: Literal["mm", "cm", "m"] = "mm"
    material: str = Field(default="gl24h", description="Id from the material list")
    supports: List[Support] = Field(default_factory=list, max_length=24, description="Default: the floor (z = 0) under the surfaces, the thing only stands")
    surfaces: List[Surface] = Field(default_factory=list, max_length=8)
    loads: List[Load] = Field(default_factory=list, max_length=24)
    keep_out: List[Place] = Field(default_factory=list, max_length=24, description="Places that stay free: legs, car, bicycle, window")
    space: Optional[Tuple[Span, Span, Span]] = Field(default=None, description="Box in which the limbs may run; default: around supports, surfaces and loads. Used faces may lie outside it")
    sideways: float = Field(default=SIDE_SHARE, ge=0.0, le=1.0, description="Horizontal push in every direction as a share of the vertical load (wind, leaning, shaking)")
    wind_n: Optional[float] = Field(default=None, ge=0.0, description="Horizontal force on the surfaces in newtons, when known; replaces `sideways` if larger")
    wind_why: Optional[Words] = Field(default=None, description="One short sentence: where the wind force comes from, {pl, en}")
    target_safety_factor: float = Field(default=2.0, ge=1.0, le=10.0)
    variants: int = Field(default=3, ge=1, le=4)
    principles: Optional[List[Literal["tree", "arch", "bone", "gesture", "tendons"]]] = Field(default=None, description="Only these; default: those that fit")
    min_thickness: Optional[float] = Field(default=None, gt=0.0, description="Thinnest limb (diameter)")
    printable: bool = Field(default=False, description="For 3D printing without supports: limbs rise at least about 45 degrees from the bed. A thing on a wall is printed on its back, a thing with a flat top upside down")
    lang: Literal["pl", "en"] = "pl"

    @model_validator(mode="after")
    def _some_load(self) -> "SketchTask":
        self.loads = [ld for ld in self.loads if any(abs(v) > 1e-9 for v in ld.force_n)]
        if not self.surfaces and not self.loads:
            raise ValueError("Podaj co najmniej jedną powierzchnię albo siłę. / Give at least one surface or load.")
        if not self.supports:
            if not self.surfaces:
                raise ValueError("Podaj supports: gdzie rzecz może się oprzeć. / Give supports: where the thing may be held.")
            x = [v for s in self.surfaces for v in s.x]
            y = [v for s in self.surfaces for v in s.y]
            dx, dy = 0.08 * (max(x) - min(x)), 0.08 * (max(y) - min(y))
            self.supports = [Support(name="podłoga", box=((min(x) + dx, max(x) - dx), (min(y) + dy, max(y) - dy), (0.0, 0.0)), kind="stands", on="floor")]
        if self.material not in MATERIALS:
            raise ValueError(f"Nieznany materiał „{self.material}”. Dostępne: {', '.join(MATERIALS)}. / Unknown material.")
        return self


EXAMPLE: Dict[str, Any] = {
    "name": "Podest pod donicę", "units": "mm", "material": "gl24h",
    "surfaces": [{"name": "blat", "kind": "other", "x": [-220, 220], "y": [-220, 220], "z": 500, "total_n": 600}],
    "supports": [{"name": "podłoga", "box": [[-190, 190], [-190, 190], [0, 0]], "kind": "stands"}],
}


class SketchError(ValueError):
    def __init__(self, pl: str, en: str) -> None:
        super().__init__(f"{pl} / {en}")
        self.pl, self.en = pl, en


# `guide` = where material is cheapest: 'trunk' gathers the forces into few stems, 'arch' into one bow, None lets them run freely
PRINCIPLES: Dict[str, Dict[str, Any]] = {
    "tree": dict(name=("Drzewo", "Tree"), guide="trunk", pull_in=6.0, body=0.020, alpha=0.5, slim=0.020, joint=0.05, root=1.0, press=1.0, pull=2.0, limit=12, reach=16.0, bend=1.2,
                 idea=("obciążenie zbiera się z gałęzi do konarów i pnia; prawie wszystko jest ściskane, rozpór zamyka płyta", "the load gathers from twigs to boughs to a trunk; nearly everything is in compression, the plate closes the thrust")),
    "arch": dict(name=("Łuk", "Arch"), guide="arch", pull_in=5.0, body=0.018, alpha=0.5, slim=0.018, joint=0.08, root=0.8, press=1.0, pull=1.5, limit=14, reach=16.0, lane=15.0, bend=0.9,
                 idea=("siły idą jednym łukiem od podpory do podpory; łuk i krótkie ramiona niosą płytę", "the forces run in one bow from support to support, the plate rests on it and on short limbs")),
    "bone": dict(name=("Kość", "Bone"), guide="trunk", pull_in=0.8, body=0.015, alpha=0.62, slim=0.013, joint=0.10, root=0.6, press=1.0, pull=1.0, limit=14, reach=20.0, bend=0.9,
                 idea=("materiał wzdłuż obu rodzin sił: ściskane i rozciągane ramiona dzielą się pracą, w środku zostaje pusto", "material along both families of forces: compressed and pulled limbs share the work, the middle stays empty")),
    "gesture": dict(name=("Jeden gest", "One gesture"), guide="trunk", pull_in=9.0, few=True, body=0.026, alpha=0.35, slim=0.032, joint=0.4, root=2.0, press=1.0, pull=1.0, limit=9, reach=20.0, lane=24.0, bend=1.3,
                    idea=("jak najmniej ramion, za to mocnych: jedna czytelna droga siły", "as few limbs as possible, strong ones: one clear path of the force")),
    "tendons": dict(name=("Ścięgna", "Tendons"), guide=None, pull_in=0.0, body=0.013, alpha=0.65, slim=0.009, joint=0.06, root=0.3, press=2.2, pull=0.35, limit=14, reach=18.0, bend=0.5,
                    idea=("mało grubych ściskanych części, a resztę trzymają smukłe rozciągane ścięgna", "a few thick compressed parts, the rest is held by slender pulled tendons")),
}


# ------------------------------------------------------------------------------------------------ the task as points and forces
class _Setting:
    """The task in millimetres."""

    def __init__(self, task: SketchTask) -> None:
        k = UNITS_MM[task.units]
        self.task, self.k = task, k
        mat = MATERIALS[task.material]
        self.mat = mat
        self.E = float(mat.E_mpa)
        self.allow = max(0.5, float(mat.allowable_mpa)) / float(task.target_safety_factor)
        self.density = float(mat.density_kg_m3)
        self.nu = float(getattr(mat, "nu", 0.3))
        self.supports = [self._place(s) for s in task.supports]
        self.keep = [self._place(p) for p in task.keep_out]
        self.loads = [(ld.name or f"sila {i + 1}", self._middle(ld), np.asarray(ld.force_n, float), ld.either_way) for i, ld in enumerate(task.loads)]
        lo = np.min([s[0] for s in self.supports] + [np.array([p.x[0], p.y[0], p.z]) * k for p in task.surfaces] + [q for _n, q, _f, _e in self.loads], axis=0)
        hi = np.max([s[1] for s in self.supports] + [np.array([p.x[1], p.y[1], p.z]) * k for p in task.surfaces] + [q for _n, q, _f, _e in self.loads], axis=0)
        self.lo, self.hi = lo.astype(float), hi.astype(float)
        self.size = float((self.hi - self.lo).max())
        self.space = None if task.space is None else (np.array([b[0] for b in task.space], float) * k, np.array([b[1] for b in task.space], float) * k)
        self.r_min = 0.5 * (task.min_thickness * k if task.min_thickness is not None else max(3.0, 0.012 * self.size))
        self.limb = max(self.r_min, 0.018 * self.size * float(np.clip((11000.0 / self.E) ** 0.25, 0.45, 1.3)))      # usual radius of a strong limb
        self.plates: List[Plate] = []
        self.press: List[float] = []
        for s in task.surfaces:
            a, b = (s.x[1] - s.x[0]) * k, (s.y[1] - s.y[0]) * k
            q = float(s.kpa) if s.kpa is not None else float(s.total_n) / (a * b) * 1e3          # kPa
            t = s.thickness * k if s.thickness is not None else float(np.clip(min(a, b) / (22.0 if s.kind == "roof" else 13.0), max(a, b) / 60.0, max(a, b) / 24.0))
            rise = s.rise * k if s.rise is not None else (0.06 * min(a, b) if s.kind == "roof" else 0.0)
            self.plates.append(Plate(s.name, (s.x[0] * k, s.x[1] * k), (s.y[0] * k, s.y[1] * k), s.z * k, t if s.thickness is not None else max(t, 2.0 * self.r_min * 0.8), rise,
                                     edge=0.45 if s.kind == "roof" else 0.55, square=2.0 * (9.0 / 2.0) ** (1.0 - s.rounding), taper=s.rounding ** 3))
            self.press.append(q * self.plates[-1].share if s.kpa is not None else q)                 # spread over the whole rectangle in the calculation, the same force in the end
        self.on_plate: Dict[int, int] = {}                                            # forces given on a plate; on a dome they lie on the dome, wherever between its edge and crown they were given
        for i, (nm, at, f, both) in enumerate(self.loads):
            for k_, p_ in enumerate(self.plates):
                here = np.array(at[0]), np.array(at[1])
                if float(p_.rho(*here)) < 1.05 and p_.z - 1.5 * p_.thickness <= at[2] <= float(p_.top(*here)) + 0.5 * p_.thickness:
                    self.on_plate[i] = k_
                    self.loads[i] = (nm, np.array([at[0], at[1], float(np.clip(at[2], float(p_.top(*here)) - p_.thickness, float(p_.top(*here))))]), f, both)
                    break
        self.lifted_free: List[str] = []
        self.cut_rims: List[str] = []
        for i, p in enumerate(task.keep_out):                                         # a free place on a shelf is meant for what stands there: it begins where the shelf ends
            a, b = self.keep[i]
            upright = p.box is not None or (p.height is not None and p.axis == "z")
            for pl in self.plates if upright else ():
                mid, tall = 0.5 * (a + b), float(b[2] - a[2])
                top = float(pl.top(mid[0], mid[1]))
                if float(pl.rho(mid[0], mid[1])) > 1.0 or a[2] >= top or b[2] <= top or tall < 6.0 * pl.thickness:       # a short one is a hole in the plate
                    continue
                if p.box is None and abs(mid[2] - top) <= pl.thickness + 0.1 * tall:      # `at` was meant as the bottom
                    up = max(float(mid[2]), top) - a[2]
                    a, b = a + [0.0, 0.0, up], b + [0.0, 0.0, up]
                    self.lifted_free.append(p.name or f"{i + 1}")
                elif a[2] >= top - 1.5 * pl.thickness:
                    a = np.array([a[0], a[1], top])
                self.keep[i] = (a, b)
        self.vertical = sum(q * 1e-3 * (p.x[1] - p.x[0]) * (p.y[1] - p.y[0]) for q, p in zip(self.press, self.plates)) + sum(abs(f[2]) for _n, _p, f, _e in self.loads)
        self.total = max(self.vertical, sum(float(np.linalg.norm(f)) for _n, _p, f, _e in self.loads), 1e-6)

    def _place(self, p: Place) -> Tuple[np.ndarray, np.ndarray]:
        if p.box is not None:
            return np.array([b[0] for b in p.box], float) * self.k, np.array([b[1] for b in p.box], float) * self.k
        c, r = np.asarray(p.at, float) * self.k, float(p.radius or 0.0) * self.k
        half = np.full(3, r)
        if p.height is not None:
            half["xyz".index(p.axis)] = 0.5 * p.height * self.k
        elif isinstance(p, Support):                                             # a round foot is flat
            half[2] = 0.0
        return c - half, c + half

    def _middle(self, p: Place) -> np.ndarray:
        a, b = self._place(p)
        return 0.5 * (a + b)

    def face(self, i: int) -> Tuple[int, float]:
        """Axis of the support's normal and the side on which the structure is (+1 / -1)."""
        on = self.task.supports[i].on
        if on is not None:
            return {"floor": (2, 1.0), "ceiling": (2, -1.0), "wall_x-": (0, 1.0), "wall_x+": (0, -1.0), "wall_y-": (1, 1.0), "wall_y+": (1, -1.0)}[on]
        a, b = self.supports[i]
        size, mid = b - a, 0.5 * (a + b)
        ax = int(np.argmin(size)) if size.min() < 0.35 * np.median(size) or size.min() == 0.0 else 2
        if np.isclose(size, size[ax]).sum() == 3:
            ax = 2
        centre = 0.5 * (self.lo + self.hi)
        if ax == 2 and self.plates:
            return 2, 1.0 if mid[2] <= max(p.z for p in self.plates) else -1.0
        return ax, 1.0 if centre[ax] >= mid[ax] else -1.0

    def bed(self) -> Tuple[np.ndarray, Tuple[str, str]]:
        """Direction of printing and what lies on the bed."""
        ax, side = self.face(0)
        if ax != 2:
            return side * np.eye(3)[ax], ("płaski tył (ściana)", "the flat back (wall side)")
        if self.plates and all(p.rise == 0.0 for p in self.plates):
            return np.array([0.0, 0.0, -1.0]), ("płaski wierzch, do góry nogami", "the flat top, upside down")
        return np.array([0.0, 0.0, side]), ("spód", "the bottom")

    def screws(self) -> List[Tuple[Place, np.ndarray, np.ndarray, Dict[str, Any]]]:
        """For every screw the free way of its head (a cylinder) and the flat seat around the hole."""
        out = []
        for i, s in enumerate(self.task.supports):
            ax, side = self.face(i)
            flat = self.supports[i][0][ax] if side > 0 else self.supports[i][1][ax]
            for q in s.screws:
                head = (q.head or 2.2 * q.d) * self.k
                seat = max(0.8 * q.d * self.k, 0.6 * self.r_min, 2.5, 0.012 * self.size)            # thick enough for the grid of the generator too
                reach = min(max(0.5 * self.size, 60.0), max(180.0, 12.0 * head))            # as long as a tool with a hand, not up to the roof
                c = np.asarray(q.at, float) * self.k
                c[ax] = flat + side * (seat + 0.5 * reach)
                p = Place(at=tuple(c / self.k), radius=0.5 * head / self.k, height=reach / self.k, axis="xyz"[ax])
                a, b = self._place(p)
                out.append((p, a, b, {"axis": ax, "side": side, "flat": flat, "centre": np.asarray(q.at, float) * self.k, "hole": 0.5 * q.d * self.k, "head": 0.5 * head, "rim": 0.5 * head + max(1.1 * self.limb, 2.5), "seat": seat, "support": i}))
        return out

    def cut(self) -> Any:
        """> 0 outside the allowed places: behind the faces of the supports and inside the keep-outs."""
        planes = []
        for i in range(len(self.supports)):
            ax, side = self.face(i)
            a, b = self.supports[i]
            at = a[ax] if side > 0 else b[ax]
            if not any(q[0] == ax and q[2] == side and abs(q[1] - at) < 1e-6 for q in planes):
                planes.append((ax, at, side))
        # a floor is a plane for the whole body only when every support that faces this way lies on it
        planes = [q for q in planes if all(p[1] == q[1] for p in planes if p[0] == q[0] and p[2] == q[2])]
        keeps = [(self.task.keep_out[i], self.keep[i]) for i in range(len(self.keep))]
        screws = self.screws()

        def fn(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
            shape = np.broadcast(x, y, z).shape
            ground, taken = np.full(shape, -1e9, np.float32), np.full(shape, -1e9, np.float32)
            for ax, at, side in planes:
                ground = np.maximum(ground, side * (at - (x, y, z)[ax]))
            for p, (a, b) in keeps:
                taken = np.maximum(taken, -_outside(p, a, b, (x, y, z)))
            for p, a, b, q in screws:                                                 # the head and the hole itself, not counted as lost material
                o = [c for c in range(3) if c != q["axis"]]
                hole = q["hole"] - np.sqrt(((x, y, z)[o[0]] - q["centre"][o[0]]) ** 2 + ((x, y, z)[o[1]] - q["centre"][o[1]]) ** 2)
                hole = np.minimum(hole, 1.5 * q["seat"] - np.abs((x, y, z)[q["axis"]] - q["flat"]))        # through the seat, not through everything above it
                ground = np.maximum(np.maximum(ground, -_outside(p, a, b, (x, y, z))), hole)
            return ground, taken

        return fn


def _outside(p: Place, a: np.ndarray, b: np.ndarray, q: Tuple[np.ndarray, np.ndarray, np.ndarray]) -> np.ndarray:
    """Distance to a place, negative inside."""
    mid, half = 0.5 * (a + b), 0.5 * (b - a)
    d = [q[c] - mid[c] for c in range(3)]
    if p.box is not None:
        e = [np.abs(d[c]) - half[c] for c in range(3)]
        out = np.sqrt(sum(np.maximum(v, 0.0) ** 2 for v in e))
        return out + np.minimum(np.maximum(np.maximum(e[0], e[1]), e[2]), 0.0)
    if p.height is None:
        return np.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2) - half[0]
    ax = "xyz".index(p.axis)
    o = [c for c in range(3) if c != ax]
    e0, e1 = np.sqrt(d[o[0]] ** 2 + d[o[1]] ** 2) - half[o[0]], np.abs(d[ax]) - half[ax]
    return np.sqrt(np.maximum(e0, 0.0) ** 2 + np.maximum(e1, 0.0) ** 2) + np.minimum(np.maximum(e0, e1), 0.0)


def _tips(st: _Setting, how: Dict[str, Any], reach: float) -> List[Tuple[int, int]]:
    """How many limbs may meet each plate along x and y. A plate spans at most `reach` of its thickness between them."""
    out = []
    for p, q in zip(st.plates, st.press):
        cell = 0.8 * p.thickness / max(plate_thickness(1.0, q + 1e-6 * st.density * 9.81 * p.thickness, st.allow, st.E), 1e-9)
        cell = min(cell, reach * p.thickness)
        a, b = p.x[1] - p.x[0], p.y[1] - p.y[0]
        n = [1 if v < max(a, b) and v <= how.get("lane", 13.0) * p.thickness else int(np.clip(math.ceil(v / cell - 0.2), 2, 6)) for v in (a, b)]
        long_ = 0 if a >= b else 1
        if min(a, b) > 0.72 * max(a, b):                                             # nearly square: held at both directions alike
            out.append((max(2, n[0]), max(2, n[1])))
            continue
        if how["guide"] == "arch":                                                   # one limb at the crown of the bow
            n[long_] += 1 - n[long_] % 2
        elif how["guide"] == "trunk":                                                # every stem gets the same crown
            few = len(st.supports) > 1 and len(st.supports) <= 4
            k = len({round(0.5 * float(s[0][long_] + s[1][long_]), 3) for s in st.supports}) if few else (1 if st.face(0)[0] != 2 else _stems(st, how, long_, p.z - st.supports[0][0][2]))
            n[long_] = min(6, max(k, int(math.ceil(n[long_] / k)) * k)) if k <= 3 else n[long_]
            if n[long_] == k and how["pull_in"] > 1.0 and not how.get("few"):
                n[long_] = min(6, 2 * k)
        out.append((n[0], n[1]))
    return out


def _stems(st: _Setting, how: Dict[str, Any], long_: int, height: float) -> int:
    """How many stems carry the surfaces: a crown is about twice as wide as the stem is tall."""
    if not st.plates:
        return 1
    wide = max(p.x[1] if long_ == 0 else p.y[1] for p in st.plates) - min(p.x[0] if long_ == 0 else p.y[0] for p in st.plates)
    n = int(np.clip(round(wide / (2.0 * max(height, 0.05 * st.size))), 1, 4))
    return max(1, n - 1) if how.get("few") else n


def _roots(st: _Setting, how: Dict[str, Any], i: int) -> Optional[List[np.ndarray]]:
    """A wide support area gets few feet, placed as the principle wants them: a floor in two rows, a wall low and high."""
    a, b = st.supports[i]
    ax, _side = st.face(i)
    size = b - a
    if len(st.supports) > 1 or float(size.max()) < 0.3 * st.size or not st.plates:
        return None
    across = [c for c in range(3) if c != ax]
    long_ = across[0] if ax == 2 and size[across[0]] >= size[across[1]] else (across[1] if ax == 2 else next(c for c in across if c != 2))
    other = next(c for c in across if c != long_)
    height = abs(np.mean([p.z for p in st.plates]) - 0.5 * (a[2] + b[2])) if ax == 2 else 0.6 * float(size[2])
    n = _stems(st, how, long_, float(height))
    pad = np.minimum(1.2 * st.r_min, 0.2 * size)
    lo, hi = a[long_] + pad[long_], b[long_] - pad[long_]
    if how["guide"] == "arch" or how["guide"] is None:
        along = np.array([lo, hi])
    elif n == 1:
        along = np.array([0.5 * (lo + hi)]) if how["guide"] == "trunk" and ax != 2 else np.array([0.5 * (lo + hi) - 0.18 * (hi - lo), 0.5 * (lo + hi) + 0.18 * (hi - lo)])
    else:
        load = [(p.x, p.y)[long_] for p in st.plates]
        l0, l1 = min(q[0] for q in load), max(q[1] for q in load)
        along = np.clip(l0 + (l1 - l0) * (np.arange(n) + 0.5) / n, lo, hi)
        if how["pull_in"] < 1.0:                                                     # a bone stands wider, near its ends
            along = 0.5 * (lo + hi) + (along - 0.5 * (lo + hi)) * 1.35
            along = np.clip(along, lo, hi)
    if st.task.supports[i].kind == "stands":                                         # with the load on one half the feet still have to stand under it
        load = [(p.x, p.y)[long_] for p in st.plates]
        l0, l1 = min(q[0] for q in load), max(q[1] for q in load)
        need = 0.31 * (l1 - l0)
        if np.ptp(along) < 2.0 * need:
            along = np.clip(0.5 * (l0 + l1) + need * np.array([-1.0, 1.0]), lo, hi)
    cross = np.array([a[other] + pad[other], b[other] - pad[other]]) if size[other] > 0.05 * st.size else np.array([0.5 * (a[other] + b[other])])
    out: List[np.ndarray] = [np.zeros(0)] * 3
    out[long_], out[other], out[ax] = np.unique(along), cross, np.zeros(0)
    return out


def _guide(st: _Setting, how: Dict[str, Any], pt: Dict[str, Any]) -> Any:
    """Price factor of a bar: 1 on the guide (stems or a bow), more away from it. This is what a principle chooses; the forces are computed."""
    X, kind = pt["X"], pt["kind"]
    act = np.array([(X[e] * abs(f[2] if abs(f[2]) > 0 else 1.0)).tolist() + [abs(f[2]) if abs(f[2]) > 0 else 1.0] for e, f in pt["force"].items()] +
                   [(X[pt["points"][i]] * float(np.linalg.norm(f))).tolist() + [float(np.linalg.norm(f))] for i, (_n, _a, f, _b) in enumerate(st.loads)])
    where, weight = act[:, :3] / act[:, 3:4], act[:, 3]
    feet = X[kind == SUPPORT]
    ax, side = st.face(0)
    height = max(float(abs(np.average(where[:, ax], weights=weight) - feet[:, ax].mean())), 0.15 * st.size) if ax == 2 else max(float(np.ptp(where[:, ax])), float(np.average(np.abs(where[:, ax] - feet[:, ax].mean()), weights=weight)), 0.1 * st.size)
    across = [c for c in range(3) if c != ax]
    long_ = across[int(np.argmax([np.ptp(where[:, c]) for c in across]))]
    many = len(st.plates) > 1 and ax != 2
    if ax != 2:
        long_ = next(c for c in across if c != 2)
    if how["guide"] == "arch":
        lo, hi = float(feet[:, long_].min()), float(feet[:, long_].max())
        base, top = float(feet[:, 2].min()), float(where[:, 2].min()) - 0.6 * (st.plates[0].thickness if st.plates else 0.0)

        def off(W: np.ndarray) -> np.ndarray:
            s = np.clip((W[..., long_] - lo) / max(hi - lo, 1e-9), 0.0, 1.0)
            bow = base + (top - base) * (1.0 - (2.0 * s - 1.0) ** 2)
            slope = np.abs(4.0 * (top - base) * (1.0 - 2.0 * s) / max(hi - lo, 1e-9))
            return np.minimum(np.abs(W[..., 2] - bow) / np.sqrt(1.0 + slope ** 2) / height, 0.35)
    else:
        small = [0.5 * (a + b) for a, b in st.supports if float(np.max(b - a)) < 0.3 * st.size]
        if len(small) == len(st.supports) and len(small) <= 6 and not many:
            base = np.array(small)
        else:
            mid = 0.5 * (feet.min(0) + feet.max(0))
            rows_ = np.unique(np.round(feet[:, long_], 3))
            if len(rows_) > 4 or _stems(st, how, long_, height) == 1:
                rows_ = np.array([mid[long_]])
            base = np.repeat(mid[None], len(rows_), 0)
            base[:, long_] = rows_
        near = np.argmin(np.abs(where[:, None, long_] - base[None, :, long_]) + 0.2 * np.linalg.norm(where[:, None] - base[None], axis=2), axis=1)
        tops = np.array([np.average(where[near == k], axis=0, weights=weight[near == k]) if (near == k).any() else base[k] for k in range(len(base))])
        if many:                                                                     # a stem along the wall with the surfaces as its leaves
            depth = 0.30 * float(np.ptp(where[:, ax]) + np.abs(where[:, ax] - feet[0, ax]).min())
            base[:, ax] = tops[:, ax] = feet[0, ax] + side * max(depth, 2.0 * st.r_min)

            def off(W: np.ndarray) -> np.ndarray:
                d = [np.hypot(W[..., long_] - base[k, long_], 0.6 * (W[..., ax] - base[k, ax])) for k in range(len(base))]
                return np.min(d, axis=0) / height
        else:
            way = tops - base

            def off(W: np.ndarray) -> np.ndarray:
                d = []
                for k in range(len(base)):
                    v = W - base[k]
                    s = np.clip(np.einsum("...i,i->...", v, way[k]) / max(float(way[k] @ way[k]), 1e-9), 0.0, 1.0)
                    d.append(np.linalg.norm(v - s[..., None] * way[k], axis=-1) * np.clip(4.0 * s * (1.15 - s), 0.0, 1.0))
                return np.min(d, axis=0) / height
    t = np.array([0.1, 0.3, 0.5, 0.7, 0.9])

    def slack(P: np.ndarray, Q: np.ndarray) -> np.ndarray:
        W = P[:, None] + (Q - P)[:, None] * t[None, :, None]
        return 1.0 + how["pull_in"] * off(W).mean(1)

    return slack


def _points(st: _Setting, how: Dict[str, Any], denser: float, above: bool, round_corners: float = 0.0) -> Dict[str, Any]:
    X: List[np.ndarray] = []
    kind: List[int] = []
    stands: List[bool] = []
    owner: List[int] = []
    normals: Dict[int, np.ndarray] = {}

    def add(p: Any, what: int, own: int = -1, st_: bool = False) -> int:
        X.append(np.asarray(p, float))
        kind.append(what)
        owner.append(own)
        stands.append(st_)
        return len(X) - 1

    for i, (a, b) in enumerate(st.supports):
        ax, side = st.face(i)
        flat = a[ax] if side > 0 else b[ax]
        axes = []
        screws = [np.asarray(q.at, float) * st.k for q in st.task.supports[i].screws]
        before = len(X)
        if screws:                                                                   # the forces go to the screws, beside the free way of the head
            n = np.zeros(3)
            n[ax] = side
            middle = 0.5 * (st.lo + st.hi)
            for q, sc in zip(screws, st.task.supports[i].screws):
                rim = 0.5 * st.k * (sc.head or 2.2 * sc.d) + 1.3 * st.limb
                way = middle - q
                way[ax] = 0.0
                others = [np.eye(3)[c] for c in range(3) if c != ax]
                aim = way / max(float(np.linalg.norm(way)), 1e-9) if float(np.linalg.norm(way)) > 0.05 * st.size else others[0]
                for v in {tuple(np.round(w, 6)) for w in (aim, others[0], -others[0], others[1], -others[1])}:
                    p = q + np.array(v) * rim
                    p[ax] = flat
                    if (p >= a - 1e-6).all() and (p <= b + 1e-6).all():
                        j = add(p, SUPPORT, -1 - i, st.task.supports[i].kind == "stands")
                        normals[j] = n
            if len(X) == before:                                                       # the plate is too small for limbs beside the head: they start at the rim that fits
                for q in screws:
                    p = np.clip(q, a, b)
                    p[ax] = flat
                    normals[add(p, SUPPORT, -1 - i, st.task.supports[i].kind == "stands")] = n
            continue
        roots = _roots(st, how, i) if denser == 1.0 else None                      # when few feet cannot do it, the second try allows the whole area
        for c in range(3):
            if c == ax:
                axes.append([flat])
                continue
            if roots is not None:
                axes.append(list(roots[c]))
                continue
            size, inset = b[c] - a[c], min(1.2 * st.r_min, 0.25 * (b[c] - a[c]))
            count = 1 if size < 0.02 * st.size else (2 if size < 0.22 * st.size else (3 if size < 0.5 * st.size else 5))
            axes.append([0.5 * (a[c] + b[c])] if count == 1 else list(np.linspace(a[c] + inset, b[c] - inset, count)))
        round_ = st.task.supports[i].at is not None
        n = np.zeros(3)
        n[ax] = side
        for p in np.array(np.meshgrid(*axes, indexing="ij")).reshape(3, -1).T:
            if round_:                                                            # corners of the square pulled onto the circle
                mid = 0.5 * (a + b)
                v = p - mid
                r = float(np.linalg.norm(v))
                p = mid + v * min(1.0, 0.8 * 0.5 * float(np.max(b - a)) / r) if r > 0 else p
            j = add(p, SUPPORT, -1 - i, st.task.supports[i].kind == "stands")
            normals[j] = n
    tips = _tips(st, how, how["reach"] / denser)
    force: Dict[int, np.ndarray] = {}
    bars: List[Tuple[int, int, float, int]] = []                                     # strips of the plates: ends, width, plate
    for q, (p, press, (nx, ny)) in enumerate(zip(st.plates, st.press, tips)):
        a, b = p.x[1] - p.x[0], p.y[1] - p.y[0]
        xs, ys = p.x[0] + a * (np.arange(nx) + 0.5) / nx, p.y[0] + b * (np.arange(ny) + 0.5) / ny
        num = np.zeros((nx, ny), int)
        for i, x in enumerate(xs):
            for j, y in enumerate(ys):
                pull = min(1.0, 0.84 / max(float(p.rho(np.array(x), np.array(y))), 1e-9))          # inside a rounded outline
                x_, y_ = 0.5 * sum(p.x) + pull * (x - 0.5 * sum(p.x)), 0.5 * sum(p.y) + pull * (y - 0.5 * sum(p.y))
                e = add((x_, y_, float(p.top(np.array(x_), np.array(y_))) - 0.5 * p.thickness), DECK, q)
                num[i, j] = e
                normals[e] = np.array([0.0, 0.0, -1.0])
                force[e] = np.array([0.0, 0.0, -press * 1e-3 * a * b / (nx * ny)])
        for i in range(nx):
            for j in range(ny):
                if i + 1 < nx:
                    bars.append((num[i, j], num[i + 1, j], b / ny, q))
                if j + 1 < ny:
                    bars.append((num[i, j], num[i, j + 1], a / nx, q))
                if i + 1 < nx and j + 1 < ny:
                    w = 0.25 * min(a / nx, b / ny)
                    bars += [(num[i, j], num[i + 1, j + 1], w, q), (num[i + 1, j], num[i, j + 1], w, q)]
    points: Dict[int, int] = {}
    spread: Dict[int, List[Tuple[int, float]]] = {}                                  # a force on a plate: shares of the plate points, same resultant in the same place
    for i, (_name, at, f, _both) in enumerate(st.loads):                              # several forces in one place share a point
        on = st.on_plate.get(i)
        if on is not None:
            ids = [e for e in force if owner[e] == on]
            Q = np.array([X[e] for e in ids])[:, :2] - at[:2]
            A = np.vstack([np.ones(len(ids)), (Q / st.size).T])
            close = 1.0 / np.sqrt((Q ** 2).sum(1) / st.size ** 2 + 1e-12)                # the nearest points take the most
            w = close * np.linalg.lstsq(A * close, np.array([1.0, 0.0, 0.0]), rcond=1e-9)[0]
            by = np.argsort((Q ** 2).sum(1))
            if np.abs(A @ w - [1.0, 0.0, 0.0]).max() < 1e-3:
                points[i], spread[i] = ids[int(by[0])], list(zip(ids, w.tolist()))
            else:                                                                     # one row of points cannot take a force beside it (it twists the plate): a point of its own
                p = st.plates[on]
                e = add((at[0], at[1], float(p.top(np.array(at[0]), np.array(at[1]))) - 0.5 * p.thickness), DECK, on)
                normals[e], force[e], points[i] = np.array([0.0, 0.0, -1.0]), np.zeros(3), e
                bars += [(e, ids[int(q)], 0.5 * min(p.x[1] - p.x[0], p.y[1] - p.y[0]), on) for q in by[:2]]
            continue
        same = next((k for k in points if kind[points[k]] == LOAD and float(np.linalg.norm(st.loads[k][1] - at)) < 5e-3 * st.size), None)
        points[i] = points[same] if same is not None else add(at, LOAD)
    lo, hi = (st.lo.copy(), st.hi.copy()) if st.space is None else (st.space[0].copy(), st.space[1].copy())
    if above and st.plates and st.space is None:
        hi[2] += 0.35 * (hi[2] - lo[2])
    ext = np.maximum(hi - lo, 1e-6)
    inner = np.maximum(ext, 0.02 * ext.max())
    d = max(float((np.prod(inner) / 150.0) ** (1.0 / 3.0)), float(inner.max()) / 10.0)
    axes = []
    for c in range(3):
        n = int(np.clip(round(ext[c] / d) + 1, 1, 12))
        axes.append(np.linspace(lo[c], hi[c], n) if n > 1 else np.array([0.5 * (lo[c] + hi[c])]))
    grid = np.array(np.meshgrid(*axes, indexing="ij")).reshape(3, -1).T
    if round_corners > 0.0:                                                           # the shortest way around a box turns at its edges: possible joints right there
        extra = []
        for a, b in st.keep:
            u, v = a - round_corners, b + round_corners
            for q in np.array(np.meshgrid(*[(u[c], 0.5 * (u[c] + v[c]), v[c]) for c in range(3)], indexing="ij")).reshape(3, -1).T:
                if sum(abs(q[c] - 0.5 * (u[c] + v[c])) > 1e-9 * st.size for c in range(3)) >= 2:
                    extra.append(np.clip(q, lo, hi))
        E = np.unique(np.round(extra, 3), axis=0) if extra else np.zeros((0, 3))
        rank = np.argsort(np.linalg.norm(E[:, None] - np.array(X)[None], axis=2).min(1)) if len(E) else np.zeros(0, int)
        grid = np.vstack([E[rank[:140]], grid])
    have = np.array(X)
    r = min(1.6 * st.r_min, 0.9 * round_corners) if round_corners > 0.0 else 1.6 * st.r_min
    ok = np.ones(len(grid), bool)
    for p, (a, b) in zip(st.task.keep_out, st.keep):
        ok &= _outside(p, a, b, (grid[:, 0], grid[:, 1], grid[:, 2])) > r
    for p, s in zip(st.plates, st.task.surfaces):
        inside = p.rho(grid[:, 0], grid[:, 1]) < 1.15
        zt = p.top(grid[:, 0], grid[:, 1])
        ok &= ~(inside & (grid[:, 2] > zt - 1.6 * p.thickness) & (grid[:, 2] < zt + p.thickness))
        if not above and len(st.plates) == 1:
            ok &= grid[:, 2] < p.z - 1.3 * p.thickness if p.rise == 0 else ~(grid[:, 2] > zt - 1.6 * p.thickness)
    for i in range(len(st.supports)):
        ax, side = st.face(i)
        a, b = st.supports[i]
        flat = a[ax] if side > 0 else b[ax]
        ok &= side * (grid[:, ax] - flat) > 0.35 * d if len(st.supports) == 1 or ax == 2 else np.ones(len(grid), bool)
    grid = grid[ok]
    if len(grid):
        gap = np.min(np.linalg.norm(grid[:, None] - have[None], axis=2), axis=1)
        grid = grid[gap > (0.3 if round_corners == 0.0 else 0.08) * d]
    for p in grid:
        add(p, FREE)
    return dict(X=np.array(X), kind=np.array(kind), stands=np.array(stands), owner=np.array(owner), normals=normals, force=force, bars=bars, points=points, spread=spread, box=(lo, hi), step=d, tips=tips)


def _cases(st: _Setting, pt: Dict[str, Any]) -> Tuple[np.ndarray, List[str]]:
    """Whole load, one half and the other of every direction, and a push from every side."""
    n = len(pt["X"])
    base = np.zeros((n, 3))
    for e, f in pt["force"].items():
        base[e] += f
    single = np.zeros((n, 3))

    def put(to: np.ndarray, i: int, f: np.ndarray) -> None:
        for q, share in pt["spread"].get(i, [(pt["points"][i], 1.0)]):
            to[q] += share * f

    for i, (_nm, _at, f, _b) in enumerate(st.loads):
        put(single, i, f)
    for i, (_nm, _at, f, both) in enumerate(st.loads):
        if both:                                                                     # a jerk comes one way at a time, never together with the others
            put(single, i, -f)
    cases, names = [base + single], ["full"]
    if pt["force"]:
        ids = np.array(list(pt["force"]))
        P = pt["X"][ids]
        for ax, (a, b) in ((0, ("half_x-", "half_x+")), (1, ("half_y-", "side_y+"))):
            mid = 0.5 * (P[:, ax].min() + P[:, ax].max())
            if np.ptp(P[:, ax]) < 0.05 * st.size:
                continue
            for name, take in ((a, P[:, ax] < mid - 1e-6 * st.size), (b, P[:, ax] > mid + 1e-6 * st.size)):
                f = np.zeros((n, 3))
                f[ids[take]] = base[ids[take]]
                f[ids[np.abs(P[:, ax] - mid) <= 1e-6 * st.size]] = 0.5 * base[ids[np.abs(P[:, ax] - mid) <= 1e-6 * st.size]]
                cases.append(f + single)
                names.append(name)
    for i, (nm, _at, f, both) in enumerate(st.loads):
        if both:
            for s, way in ((1.0, "+"), (-1.0, "-")):
                g = (base + single).copy()
                put(g, i, s * f)
                cases.append(g)
                names.append(f"{nm} {way}")
    push = max(st.task.sideways * st.vertical, float(st.task.wind_n or 0.0))
    if push > 0.0:
        w = np.linalg.norm(base, axis=1) if float(np.abs(base).max(initial=0.0)) > 0.0 else np.zeros(n)
        if not w.any():                                                               # nothing presses down: the wind still acts on the plates or on the loaded points
            w[list(pt["force"]) or list(pt["points"].values())] = 1.0
        w = w / w.sum()
        for ax, s, name in ((0, 1.0, "bok x+"), (0, -1.0, "bok x-"), (1, 1.0, "bok y+"), (1, -1.0, "bok y-")):
            f = cases[0].copy()
            f[:, ax] += s * push * w
            cases.append(f)
            names.append(name)
    return np.array(cases), names


def _allowed(st: _Setting, pt: Dict[str, Any], above: bool, clear: float, tidy: bool = False) -> Any:
    """Which straight bars may exist: they keep clear of the free places and do not pierce a plate. `tidy`: and none stands where things are put on a used face."""
    keeps = [(p, a, b) for p, (a, b) in zip(st.task.keep_out, st.keep)] + [(p, a, b) for p, a, b, _seat in st.screws()]
    s = np.linspace(0.0, 1.0, 13)
    put_on = _put_on(st)
    held = [q for q, k in zip(pt["X"], pt["kind"]) if k == LOAD] + [q for q, k in zip(pt["X"], pt["kind"]) if k == SUPPORT]
    near: List[List[Tuple[np.ndarray, float]]] = []                                  # what is held or fixed often touches a free place (the bicycle on its hook): there the gap may shrink
    for p, a, b in keeps:
        gaps = [(q, float(_outside(p, a, b, (q[0], q[1], q[2])))) for q in held]
        near.append([(q, g) for q, g in gaps if -1e-6 * st.size <= g < clear])          # inside is no touch: that is a contradiction to be told
    low = min(a[2] for a, _b in st.supports)
    floor = all(st.face(i) == (2, 1.0) for i in range(len(st.supports)))

    def fn(P: np.ndarray, Q: np.ndarray) -> np.ndarray:
        ok = np.ones(len(P), bool)
        W = P[:, None] + (Q - P)[:, None] * s[None, :, None]
        x, y, z = W[..., 0], W[..., 1], W[..., 2]
        # a free place on top of a plate begins where the plate ends: a limb that comes from below is behind the plate and needs no gap
        behind = [(q, (q.rho(x, y) < 1.1) & (z <= q.top(x, y) - 0.4 * q.thickness)) for q in st.plates]
        for (p, a, b), touching in zip(keeps, near):
            away = _outside(p, a, b, (x, y, z))
            need = np.full(x.shape, clear)
            for q, gap in touching:
                need = np.minimum(need, gap - 2e-6 * st.size + 0.35 * np.sqrt((x - q[0]) ** 2 + (y - q[1]) ** 2 + (z - q[2]) ** 2))
            free = away > need
            for q, under in behind:
                free |= (away > 0.0) & under & (a[2] >= q.top(x, y) - 0.05 * q.thickness)
            ok &= free.all(1)
        for p in st.plates:
            inside = p.rho(x, y) < 1.02
            side = np.sign(z - (p.top(x, y) - 0.5 * p.thickness))
            mid = np.abs(z - (p.top(x, y) - 0.5 * p.thickness)) < 0.3 * p.thickness
            under, over = (inside & (side < 0) & ~mid).any(1), (inside & (side > 0) & ~mid).any(1)
            ok &= ~(under & over) & ~(inside & (np.abs(z - (p.top(x, y) - 0.5 * p.thickness)) < 0.6 * p.thickness)).all(1)     # hidden in the plate: the plate does this itself
            if not above and len(st.plates) == 1:
                ok &= ~over
        for (x0, x1, y0, y1, top, tall) in put_on if tidy else ():
            on = np.maximum(np.abs(x - 0.5 * (x0 + x1)) / (0.4 * (x1 - x0)), np.abs(y - 0.5 * (y0 + y1)) / (0.4 * (y1 - y0))) < 1.0
            ok &= ~(on & (z > top) & (z < top + tall)).any(1)
        if floor:
            ok &= (z > low - 1e-6).all(1)
        return ok

    return fn


def _steep(st: _Setting, other: Any) -> Any:
    """Limbs flatter than about 45 degrees to the print bed cost more."""
    up, _bed = st.bed()

    def slack(P: np.ndarray, Q: np.ndarray) -> np.ndarray:
        v = Q - P
        s = np.abs(v @ up) / np.maximum(np.linalg.norm(v, axis=1), 1e-9)
        return (1.0 if other is None else other(P, Q)) * (1.0 + 6.0 * np.clip(0.72 - s, 0.0, None) / 0.72)

    return slack


def _put_on(st: _Setting) -> List[Tuple[float, ...]]:
    """Fields where things are put: x0, x1, y0, y1, height, free height. Rails or slats at one level carry the same thing; a long narrow shelf may have a stem in its middle."""
    out = []
    left = [p for p, s_ in zip(st.plates, st.task.surfaces) if not s_.from_above and s_.kind != "roof"]
    while left:
        same = [p for p in left if abs(p.z - left[0].z) < left[0].thickness]
        left = [p for p in left if p not in same]
        x0, x1, y0, y1 = min(p.x[0] for p in same), max(p.x[1] for p in same), min(p.y[0] for p in same), max(p.y[1] for p in same)
        short, long_ = sorted((x1 - x0, y1 - y0))
        if short > 0.4 * long_:
            out.append((x0, x1, y0, y1, same[0].z + 0.3 * same[0].thickness, 0.7 * short))
    return out


def _in_the_way(st: _Setting, other: Any) -> Any:
    """Limbs that stand in the middle of a used face cost more: something is meant to be put there."""
    used = [p for p, s in zip(st.plates, st.task.surfaces) if not s.from_above and s.kind != "roof"]
    s = np.linspace(0.0, 1.0, 13)

    def slack(P: np.ndarray, Q: np.ndarray) -> np.ndarray:
        W = P[:, None] + (Q - P)[:, None] * s[None, :, None]
        hit = np.zeros(len(P))
        for p in used:
            over = W[..., 2] - p.top(W[..., 0], W[..., 1])
            hit = np.maximum(hit, ((p.rho(W[..., 0], W[..., 1]) < 0.9) & (over > 0.0) & (over < 0.6 * min(p.x[1] - p.x[0], p.y[1] - p.y[0]))).mean(1))
        return (1.0 if other is None else other(P, Q)) * np.where(hit > 0.0, 2.0 + 2.0 * hit, 1.0)

    return slack


def _idle(st: _Setting, lay: Layout) -> List[int]:
    """Supports that no limb of this variant uses."""
    feet = lay.X[np.flatnonzero(lay.kind == SUPPORT)]
    return [i for i, (a, b) in enumerate(st.supports) if not ((feet >= a - 1e-6).all(1) & (feet <= b + 1e-6).all(1)).any()]


def _cut_off(st: _Setting, lay: Layout) -> bool:
    """Some support has no way to anything that has to be held."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(lay.X)
    inner = lay.deck | ~((lay.kind[lay.I] == SUPPORT) & (lay.kind[lay.J] == SUPPORT))
    # a support must not count as a link to another one
    ends = [lay.I[inner], lay.J[inner]]
    free = ~((lay.kind[ends[0]] == SUPPORT) | (lay.kind[ends[1]] == SUPPORT))
    _c, lab = connected_components(coo_matrix((np.ones(int(free.sum())), (ends[0][free], ends[1][free])), shape=(n, n)), directed=False)
    good = np.isin(lab, lab[np.isin(lay.kind, (DECK, LOAD))])
    held = {int(a) if lay.kind[a] == SUPPORT else int(b) for a, b in zip(ends[0][~free], ends[1][~free]) if good[b if lay.kind[a] == SUPPORT else a]}
    X = lay.X[sorted(held)] if held else np.zeros((0, 3))
    return any(not ((X >= a - 1e-6).all(1) & (X <= b + 1e-6).all(1)).any() for a, b in st.supports)


def _towards(st: _Setting, idle: List[int], other: Any) -> Any:
    """The next variant is led to the supports that the first one left alone: the others cost more."""
    busy = [q for i, q in enumerate(st.supports) if i not in idle]

    def slack(P: np.ndarray, Q: np.ndarray) -> np.ndarray:
        hit = np.zeros(len(P), bool)
        for a, b in busy:
            for W in (P, Q):
                hit |= ((W >= a - 1e-6) & (W <= b + 1e-6)).all(1)
        return (1.0 if other is None else other(P, Q)) * np.where(hit, 6.0, 1.0)

    return slack


def _print_facts(st: _Setting, mesh: Any) -> Dict[str, Any]:
    """How much of the surface hangs flatter than 45 degrees over nothing when the sketch is printed on its natural bed."""
    up, bed = st.bed()
    h = mesh.triangles_center @ up
    n, area = mesh.face_normals @ up, mesh.area_faces
    hang = (n < -0.72) & (h > h.min() + 0.01 * st.size)
    pct = round(100.0 * float(area[hang].sum() / area.sum()), 1)
    return {"bed": {"pl": bed[0], "en": bed[1]}, "overhang_pct": pct, "size_mm": [round(float(v), 1) for v in mesh.extents]}


# ------------------------------------------------------------------------------------------------ one variant
class TipsOver(NoEquilibrium):
    """It only stands and the load falls outside the feet, whatever the form."""

    def __init__(self, case: str, factor: float) -> None:
        super().__init__(f"tips over in case {case}")
        said = {"full": ("pełne obciążenie", "the whole load"), "bok": ("pchnięcie z boku", "a push from the side"), "half": ("obciążona tylko jedna strona", "only one side loaded"), "side": ("obciążona tylko jedna strona", "only one side loaded")}
        pl, en = next((v for k, v in said.items() if case.startswith(k)), (case, case))
        way = f" ({case[-2:]})" if case[-1:] in "+-" else ""
        self.pl = f"rzecz tylko stoi i przewraca się w układzie: {pl}{way}, zapas {pl_num(f'{factor:.2g}')}"
        self.en = f"the thing only stands and tips over in the case: {en}{way}, factor {factor:.2g}"


class NoWay(NoEquilibrium):
    """The free places leave no path from a loaded place to a support."""

    def __init__(self, what: List[str]) -> None:
        super().__init__(f"no path to a support from: {', '.join(what)}")
        self.pl = f"miejsca zakazane zamykają każdą drogę do podpór od: {', '.join(what)}"
        self.en = f"the keep-outs block every path to the supports from: {', '.join(what)}"


def _grow(st: _Setting, key: str, denser: float = 1.0, corners: bool = False, idle: Sequence[int] = (), tidy: bool = True) -> Dict[str, Any]:
    how = PRINCIPLES[key]
    above = key in ("tendons",) and any(s.from_above or s.kind == "roof" for s in st.task.surfaces) or any(s.from_above for s in st.task.surfaces) or len(st.plates) > 1 or st.space is not None
    thick = how["body"] / 0.018 * st.limb                                            # stiffer material, slimmer limbs
    pt = _points(st, how, denser, above, 1.1 * max(st.r_min, thick) if corners else 0.0)
    X, kind = pt["X"], pt["kind"]
    F, names = _cases(st, pt)
    allowed = _allowed(st, pt, above, (0.5 if corners else 0.8) * max(st.r_min, thick), tidy)          # a narrow way is still a way: what sticks out is cut and said
    if pt["stands"].any() and pt["stands"][kind == SUPPORT].all():                     # it only stands: no form helps when the load lies outside the feet
        feet = X[kind == SUPPORT]
        own_n = [(p.x[1] - p.x[0]) * (p.y[1] - p.y[0]) * p.thickness * 0.85 * st.density * 1e-9 * 9.81 for p in st.plates] or [0.0]
        mid = np.average([[0.5 * sum(p.x), 0.5 * sum(p.y), p.z] for p in st.plates] or [feet.mean(0)], axis=0, weights=own_n if sum(own_n) > 0 else None)
        for k in range(len(F)):
            act = [(X[q], F[k][q]) for q in np.flatnonzero(np.abs(F[k]).sum(1) > 0)]
            factor = float(tipping(feet, act, mid, sum(own_n))["factor"])
            if factor < 1.02:
                raise TipsOver(names[k], factor)
    I, J = np.triu_indices(len(X), 1)
    L = np.linalg.norm(X[J] - X[I], axis=1)
    own = pt["owner"]
    diag = float(np.linalg.norm(st.hi - st.lo))
    ok = (L > 1e-6) & (L < 0.8 * diag) & ~((kind[I] == SUPPORT) & (kind[J] == SUPPORT)) & ~((kind[I] == DECK) & (kind[J] == DECK) & (own[I] == own[J]))
    ok &= (L < 3.6 * pt["step"]) | (kind[I] != FREE) | (kind[J] != FREE)
    I, J = I[ok], J[ok]
    good = allowed(X[I], X[J])
    I, J = I[good], J[good]
    db = pt["bars"]
    strips = {"I": np.array([b[0] for b in db], int), "J": np.array([b[1] for b in db], int), "width": np.array([b[2] for b in db], float), "plate": np.array([b[3] for b in db], int),
              "thick": np.array([st.plates[b[3]].thickness for b in db], float)}
    rule = Rule(alpha=how["alpha"], r0=how["slim"] * diag, joint=how["joint"] * 0.35 * diag, press=how["press"], pull=how["pull"], root=how["root"] * 0.35 * diag)
    if how["guide"]:
        rule.slack = _guide(st, how, pt)
    if st.task.printable:
        rule.slack = _steep(st, rule.slack)
    if len(st.plates) > 1:
        rule.slack = _in_the_way(st, rule.slack)
    if idle:
        rule.slack = _towards(st, list(idle), rule.slack)
    near, box, inside = 0.075 * diag, pt["box"], _inside_supports(st)
    start = seed(X, kind, pt["stands"], F, names, I, J, strips)
    lost = adrift(start)
    if (len(lost) or _cut_off(st, start)) and st.keep and not corners:
        return _grow(st, key, denser, corners=True, idle=idle, tidy=tidy)
    if len(lost) and tidy and above and st.plates:
        return _grow(st, key, denser, idle=idle, tidy=False)
    if len(lost):                                                                    # nothing to grow from: say what is closed off instead of searching
        what = sorted({(st.plates[own[q]].name or f"powierzchnia {own[q] + 1}") if kind[q] == DECK else next((ld[0] for i, ld in enumerate(st.loads) if pt["points"][i] == q), "?") for q in lost})
        raise NoWay(what)
    for _again in range(4):                                                          # several surfaces have to grow into one body
        lay = grow(start, rule)
        if len(st.plates) < 2 or pieces(lay) == 1:
            break
        rule.root = 2.5 * rule.root + 0.3 * diag
    def together(a: np.ndarray, b: np.ndarray) -> bool:
        """Feet of one support area may become one foot, feet of two foundations may not."""
        return any(all((q >= lo_ - 1e-6).all() and (q <= hi_ + 1e-6).all() for q in (a, b)) for lo_, hi_ in st.supports)

    lay = merge_close(lay, rule, 0.6 * near, allowed, together=together)
    lay = prune(lay, rule, 2 * how["limit"])
    lay = fork(lay, rule, allowed)
    lay = move_joints(lay, rule, box, allowed, inside)
    lay = merge_close(lay, rule, near, allowed, together=together)
    lay = straighten(prune(lay, rule, how["limit"]), rule, allowed)
    lay = fork(lay, rule, allowed)
    lay = move_joints(lay, rule, box, allowed, inside)
    lay = straighten(merge_close(lay, rule, near, allowed, together=together), rule, allowed)
    lay = straighten(prune(lay, rule, how["limit"], worse=1.12), rule, allowed)
    lay = move_joints(lay, rule, box, allowed, inside, steps=12)
    sag = max(diag / 350.0, 0.5)
    lay = joined(lay, allowed)
    if pieces(lay) > 1:
        raise NoEquilibrium("the limbs do not join into one body")
    lay = without_idle(lay, lambda q: size_limbs(q, st.allow, st.E, st.density, st.r_min, np.zeros(len(q.I)), sag, rounds=8, body=thick), sag)
    lay = _every_screw(st, straighten(lay, rule, allowed), allowed)
    return _shape(st, key, lay, allowed, pt["tips"])


def _shape(st: _Setting, key: str, lay: Layout, allowed: Any, tips: Any, boost: Optional[np.ndarray] = None, straight: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Sections and curves of a finished layout. `boost`: wish of the user per bar, times the radius that the forces need; `straight`: bars that stay straight."""
    how = PRINCIPLES[key]
    diag = float(np.linalg.norm(st.hi - st.lo))
    sag, thick = max(diag / 350.0, 0.5), how["body"] / 0.018 * st.limb
    normals = _normals(st, lay)
    bow = np.zeros(len(lay.I))
    frame: Optional[Frame] = None
    curves = np.zeros((len(lay.I), 17, 3))
    stiff = np.zeros(len(lay.I), bool) if straight is None else straight
    for turn in range(2):                                                            # curved limbs add bending, bending changes the sections
        frame = size_limbs(lay, st.allow, st.E, st.density, st.r_min, bow, sag, rounds=14 if turn == 0 else 8, body=thick)
        if boost is not None and (np.abs(boost - 1.0) > 1e-9).any():
            frame = size_limbs(lay, st.allow, st.E, st.density, st.r_min, bow, sag, rounds=14, body=thick, wish=np.where(np.abs(boost - 1.0) > 1e-9, frame.r * boost, 0.0))
        curves, bow = limb_curves(lay, frame.r ** 2, normals, bend=how["bend"])
        for _q in range(3):                                                          # bent limbs must keep out as well: straighten those that do not
            bad = np.array([not (lay.deck[e] or allowed(curves[e][:-1], curves[e][1:]).all()) for e in range(len(lay.I))]) | (stiff & (_q == 2))
            if not bad.any():
                continue
            line = curves[bad][:, :1] + (curves[bad][:, -1:] - curves[bad][:, :1]) * np.linspace(0, 1, 17)[None, :, None]
            curves[bad] = line + 0.4 * (curves[bad] - line) if _q < 2 else line
            bow[bad] *= 0.4 if _q < 2 else 0.0
    assert frame is not None
    if frame.balance_pct > 0.1:
        raise NoEquilibrium(f"forces do not balance ({frame.balance_pct:.2g}%)")
    return dict(key=key, layout=lay, frame=frame, curves=curves, tips=tips, arms=arms(lay), boost=boost, straight=straight, extras=_rims(st))


def _rims(st: _Setting) -> List[Dict[str, Any]]:
    """Raised edges as closed lines on top of each other."""
    out = []
    for p, s in zip(st.plates, st.task.surfaces):
        if s.rim <= 0.0:
            continue
        tall = s.rim * st.k
        r = float(np.clip(0.5 * p.depth(np.array(p.x[1]), np.array(0.5 * sum(p.y))), max(0.6, 0.35 * st.r_min), max(0.6, 0.5 * tall)))
        half = 0.5 * min(p.x[1] - p.x[0], p.y[1] - p.y[0])

        def ring(out_: float) -> Tuple[np.ndarray, float]:
            """Line at the same distance from the edge all around, and the free room beside it."""
            o = max(out_, -0.7 * half)
            e = replace(p, x=(p.x[0] - o, p.x[1] + o), y=(p.y[0] - o, p.y[1] + o)).outline(count=96)
            z = p.top(e[:, 0], e[:, 1]) + 0.7 * tall
            return e, min([float(_outside(q, lo, hi, (e[:, 0], e[:, 1], z)).min()) for q, (lo, hi) in zip(st.task.keep_out, st.keep)] or [np.inf])

        edge, low = ring(-1.3 * r)[0], 0.0                                            # inside the shelf, or around it when the thing takes the whole shelf
        if ring(-1.3 * r)[1] < 1.02 * r:
            wider = next((e for e, room in (ring(k * r) for k in (0.0, 0.3, 0.6, 0.85)) if room >= 1.02 * r), None)
            if wider is not None:
                edge, low = wider, -0.5 * p.thickness
            elif ring(-1.3 * r)[1] < 0.0:
                st.cut_rims.append(p.name)
        edge = np.vstack([edge, edge[:1]])
        levels = np.linspace(low, tall - r, max(2, int(math.ceil((tall - r - low) / (0.9 * r))) + 1)) if tall - r > low else np.array([tall - r])
        for n, z in enumerate(levels):
            out.append({"name": f"rant {s.name}" + (f" {n + 1}" if n else ""), "line": np.column_stack([edge, p.top(edge[:, 0], edge[:, 1]) + z]).round(4).tolist(), "diameter": 2.0 * r})
    return out


def _embody(st: _Setting, g: Dict[str, Any], cells: float, exact: bool = False) -> None:
    """Body of a variant."""
    t = time.perf_counter()
    radii = limb_radii(g["layout"], g["frame"].r, st.plates)
    feet = _feet(st, g["layout"], g["frame"].r)
    mesh, about = sketch_mesh(g["layout"], g["curves"], radii, st.plates, cells=cells, cut=st.cut(), veins=veins(g["layout"], g["frame"], st.plates), seats=[q for _p, _a, _b, q in _used_screws(st, g["layout"], feet)], feet=feet,
                              extras=[(np.asarray(x["line"], float), 0.5 * x["diameter"]) for x in g["extras"]], exact=exact)
    g.update(mesh=mesh, about=about, radii=radii, feet=feet, body_s=round(time.perf_counter() - t, 2))
    g["calm"] = calm(st, g)
    logging.getLogger(__name__).info("%s: %s, loose %s%%", g["key"], g["calm"], about["loose_pct"])


def calm(st: _Setting, g: Dict[str, Any]) -> Dict[str, Any]:
    """How quiet a form is. `limbs` against what it has to join; `detour`: way of the forces along the limbs / straight way to the nearest support; `stubs`: share of limbs that are lumps, not limbs."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra

    lay, r = g["layout"], g["frame"].r
    n = len(lay.X)
    w = np.where(lay.deck, 0.6, 1.0) * lay.L
    way = dijkstra(coo_matrix((w, (lay.I, lay.J)), shape=(n, n)).tocsr(), directed=False, indices=np.flatnonzero(lay.kind == SUPPORT)).min(0)
    push = np.linalg.norm(lay.F[0], axis=1)
    on = np.flatnonzero(push > 0)
    feet = np.array([[0.5 * (a + b), 0.5 * (b - a)] for a, b in st.supports])
    direct = np.array([min(float(np.linalg.norm(np.maximum(np.abs(lay.X[q] - m) - h, 0.0))) for m, h in feet) for q in on])
    direct = np.maximum(direct, 0.12 * st.size)
    ends = {q for arm in g["arms"] for q in ends_of(lay, arm)}
    held = sum(1 for q in ends if lay.kind[q] in (DECK, LOAD)) + len(g["feet"])           # tips and feet that the limbs have to join
    arms_, long_ = len(g["arms"]), [float(lay.L[[e for e, _t in arm]].sum()) for arm in g["arms"]]
    stubs = float(np.mean([v < 2.4 * float(r[[e for e, _t in arm]].max()) for v, arm in zip(long_, g["arms"])])) if arms_ else 0.0
    return {"limbs": arms_, "joins": held, "detour": round(float(np.average(way[on] / direct, weights=push[on])), 2) if len(on) else 1.0, "stubs": round(stubs, 2), "blocked": bool(st.keep)}


def _inside_supports(st: _Setting) -> Any:
    middle = 0.5 * (st.lo + st.hi)

    def fn(old: np.ndarray, new: np.ndarray) -> np.ndarray:
        out = old.copy()
        for q in range(len(old)):
            for i, (a, b) in enumerate(st.supports):
                if (old[q] >= a - 1e-6).all() and (old[q] <= b + 1e-6).all():
                    if st.task.supports[i].screws:                                    # held where the screws are
                        break
                    inset = np.minimum(1.2 * st.r_min, 0.25 * (b - a))
                    p = np.clip(new[q], a + inset, b - inset)
                    ax, _s = st.face(i)
                    p[ax] = old[q][ax]
                    if st.task.supports[i].kind == "stands":                          # a standing thing never draws its feet closer: it would tip over
                        way = old[q] - middle
                        p = middle + np.where(np.abs(p - middle) < np.abs(way), way, p - middle)
                        p[ax] = old[q][ax]
                    if st.task.supports[i].at is not None:
                        mid = 0.5 * (a + b)
                        r, lim = float(np.linalg.norm(p - mid)), 0.42 * float(np.max(b - a))
                        p = mid + (p - mid) * min(1.0, lim / max(r, 1e-9))
                    out[q] = p
                    break
        return out

    return fn


def _normals(st: _Setting, lay: Layout) -> Dict[int, np.ndarray]:
    out: Dict[int, np.ndarray] = {}
    for q in np.flatnonzero(lay.kind == DECK):
        ids = np.flatnonzero(((lay.I == q) | (lay.J == q)) & ~lay.deck)
        up = [lay.X[lay.J[e] if lay.I[e] == q else lay.I[e]][2] > lay.X[q][2] for e in ids]
        out[int(q)] = np.array([0.0, 0.0, 1.0 if up and all(up) else -1.0])
    for q in np.flatnonzero(lay.kind == SUPPORT):
        gap = [float(np.linalg.norm(np.maximum(np.maximum(a - lay.X[q], lay.X[q] - b), 0.0))) for a, b in st.supports]
        ax, side = st.face(int(np.argmin(gap)))
        n = np.zeros(3)
        n[ax] = side
        out[int(q)] = n
    return out


def _round(v: Any, digits: int = 4) -> Any:
    return [_round(q, digits) for q in v] if isinstance(v, (list, tuple, np.ndarray)) else float(f"{float(v):.{digits}g}")


def _screw_groups(st: _Setting) -> List[List[int]]:
    """Screws of one support that are close enough to share one foot."""
    q = [s_[3] for s_ in st.screws()]
    group = list(range(len(q)))
    for i in range(len(q)):
        for j in range(i):
            lo, hi = st.supports[q[i]["support"]]
            compact = float((hi - lo).max()) < 0.35 * st.size                         # one small foundation or wall plate, one foot
            if q[i]["support"] == q[j]["support"] and (compact or float(np.linalg.norm(q[i]["centre"] - q[j]["centre"])) < 1.3 * (q[i]["rim"] + q[j]["rim"])):
                group = [group[j] if g == group[i] else g for g in group]
    return [[i for i, g in enumerate(group) if g == k] for k in dict.fromkeys(group)]


def _every_screw(st: _Setting, lay: Layout, allowed: Any) -> Layout:
    """Screws are given to be used: one that the growth left alone gets the shortest way to the form, or a strap along the wall to its neighbour."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra

    screws = st.screws()
    whole_lay = lay                                                                   # what is given back; candidates stay on `lay` until a way is found
    for ids in _screw_groups(st):
        lay = whole_lay
        q0 = screws[ids[0]][3]
        a, b = st.supports[q0["support"]]
        place = []                                                                    # beside the head, where a limb may take hold
        for i in ids:
            for c in [c for c in range(3) if c != q0["axis"]]:
                for way in (-1.0, 1.0):
                    p = screws[i][3]["centre"].copy()
                    p[c] += way * (screws[i][3]["head"] + 1.3 * st.limb)
                    p[q0["axis"]] = q0["flat"]
                    if (p >= a - 1e-6).all() and (p <= b + 1e-6).all():
                        place.append(p)
        feet = lay.X[lay.kind == SUPPORT]
        place = [p for p in place if not len(feet) or float(np.linalg.norm(feet - p, axis=1).min()) > 0.05 * q0["rim"]]
        if place:
            k = len(place)
            lay = replace(lay, X=np.vstack([lay.X, place]), kind=np.append(lay.kind, np.full(k, SUPPORT)), stands=np.append(lay.stands, np.full(k, st.task.supports[q0["support"]].kind == "stands")),
                          F=np.concatenate([lay.F, np.zeros((len(lay.F), k, 3))], axis=1), group=[(np.arange(len(lay.X) + k), np.ones(3))])
        inside = (lay.kind == SUPPORT) & (lay.X >= a - 1e-6).all(1) & (lay.X <= b + 1e-6).all(1)
        near = inside & (np.min([np.linalg.norm(lay.X - screws[i][3]["centre"], axis=1) for i in ids], axis=0) < 1.7 * q0["rim"] + 2.0)
        used = np.zeros(len(lay.X), bool)
        used[np.concatenate([lay.I, lay.J])] = True
        if not near.any() or (near & used).any() or not (inside & used).any():        # a support that the form does not use at all may stay unused
            continue
        n = len(lay.X)
        I, J = np.triu_indices(n, 1)
        ok = ~((lay.kind[I] == SUPPORT) & (lay.kind[J] == SUPPORT)) & (near[I] | (lay.kind[I] == FREE) | used[I]) & (near[J] | (lay.kind[J] == FREE) | used[J])
        I, J = I[ok], J[ok]
        ok = allowed(lay.X[I], lay.X[J])
        I, J = I[ok], J[ok]
        L = np.linalg.norm(lay.X[I] - lay.X[J], axis=1) + 0.08 * st.size              # few joints
        dist, back, _src = dijkstra(coo_matrix((L, (I, J)), shape=(n, n)).tocsr(), directed=False, indices=np.flatnonzero(near), min_only=True, return_predecessors=True)
        goal = np.where(used & ~inside & (lay.kind != LOAD), dist, np.inf)
        new: List[Tuple[int, int]] = []
        if np.isfinite(goal.min()) and goal.min() < 1.2 * st.size:
            q = int(np.argmin(goal))
            while back[q] >= 0:
                new.append((int(back[q]), q))
                q = int(back[q])
        else:                                                                         # flat on the wall from one foot to the next
            P, Q = np.flatnonzero(near), np.flatnonzero(inside & used)
            I, J = (v.ravel() for v in np.meshgrid(P, Q, indexing="ij"))
            free = allowed(lay.X[I], lay.X[J])
            if not free.any():
                continue
            k = int(np.argmin(np.where(free, np.linalg.norm(lay.X[I] - lay.X[J], axis=1), np.inf)))
            new = [(int(I[k]), int(J[k]))]
        whole = symmetries(lay.X, lay.kind, lay.stands, lay.F, 1e-3 * st.size)
        have = {(min(i, j), max(i, j)) for i, j in zip(lay.I.tolist(), lay.J.tolist())}
        both = sorted({(min(int(p[i]), int(p[j])), max(int(p[i]), int(p[j]))) for p, _s in whole for i, j in new} - have)               # a symmetric form stays symmetric
        if both and allowed(lay.X[[i for i, _j in both]], lay.X[[j for _i, j in both]]).all():             # unless a free place lies on one side only
            new = both
        else:
            new, whole = [q for q in new if (min(q), max(q)) not in have], whole[:1]
        m, mean = len(new), float(np.median(lay.a[~lay.deck]))
        lay = replace(lay, I=np.append(lay.I, [i for i, _j in new]), J=np.append(lay.J, [j for _i, j in new]), a=np.append(lay.a, np.full(m, mean)), deck=np.append(lay.deck, np.zeros(m, bool)),
                      width=np.append(lay.width, np.ones(m)), thick=np.append(lay.thick, np.ones(m)), plate=np.append(lay.plate, np.full(m, -1)), group=whole)
        whole_lay = _symmetric(lay)
    return whole_lay


def _feet(st: _Setting, lay: Layout, r: np.ndarray) -> List[Foot]:
    """One foot per place where limbs meet a support. Screws that no limb goes to get none: a seat in the air would be a loose piece."""
    screws, out, taken = st.screws(), [], set()
    nodes = np.intersect1d(np.flatnonzero(lay.kind == SUPPORT), np.concatenate([lay.I, lay.J])) if len(lay.I) else np.zeros(0, int)
    root = {int(q): float(max(r[e] for e in np.flatnonzero(((lay.I == q) | (lay.J == q)) & ~lay.deck))) if (((lay.I == q) | (lay.J == q)) & ~lay.deck).any() else st.r_min for q in nodes}
    at = {}
    for q in nodes:
        gap = [float(np.linalg.norm(np.maximum(np.maximum(a - lay.X[q], lay.X[q] - b), 0.0))) for a, b in st.supports]
        at[int(q)] = int(np.argmin(gap))
    for ids in _screw_groups(st):
        q0 = screws[ids[0]][3]
        across = [c for c in range(3) if c != q0["axis"]]
        near = [q for q in at if q not in taken and at[q] == q0["support"] and min(float(np.linalg.norm(lay.X[q] - screws[i][3]["centre"])) for i in ids) < 1.7 * q0["rim"] + 2.0]
        if not near:
            continue
        taken.update(near)
        thick = max(root[q] for q in near)
        a, b = st.supports[q0["support"]]
        c = np.array([screws[i][3]["centre"][across] for i in ids])
        keep = np.array([max(1.6 * screws[i][3]["head"], 1.15 * screws[i][3]["hole"] + 1.0) for i in ids])[:, None]          # the plate stays on its support area, but always closes around the hole
        outline = rounded_hull([(p, screws[i][3]["rim"]) for p, i in zip(c, ids)] + [(lay.X[q][across], 1.3 * thick) for q in near], np.minimum(a[across], (c - keep).min(0)), np.maximum(b[across], (c + keep).max(0)))
        wide = 0.5 * float(np.ptp(outline, axis=0).min())
        out.append(Foot(st.task.supports[q0["support"]].name or f"podpora {q0['support'] + 1}", q0["axis"], q0["side"], q0["flat"], outline, max(screws[i][3]["seat"] for i in ids), tuple(near), float(np.clip(0.8 * wide, 1.15 * thick, 1.6 * thick)),
                        st.task.supports[q0["support"]].kind == "stands"))
    for q, i in at.items():
        if q in taken:
            continue
        ax, side = st.face(i)
        a, b = st.supports[i]
        across = [c for c in range(3) if c != ax]
        spread = 1.3 * root[q]
        out.append(Foot(st.task.supports[i].name or f"podpora {i + 1}", ax, side, float(a[ax] if side > 0 else b[ax]), rounded_hull([(lay.X[q][across], spread)]), 0.0, (q,), spread, st.task.supports[i].kind == "stands"))
    return out


def _used_screws(st: _Setting, lay: Layout, feet: Optional[List[Foot]] = None) -> List[Tuple[Place, np.ndarray, np.ndarray, Dict[str, Any]]]:
    """Screws of the feet that grew."""
    feet = _feet(st, lay, np.full(len(lay.I), st.limb)) if feet is None else feet
    return [q for q in st.screws() if any(ft.depth > 0.0 and ft.axis == q[3]["axis"] and ft.flat == q[3]["flat"] and float(ft.outside([np.array(v) for v in q[3]["centre"]])) < 0.0 for ft in feet)]


def _dome(p: Plate) -> Dict[str, Any]:
    """Domed plate as the height grid of a `shell` stroke."""
    a, b = p.x[1] - p.x[0], p.y[1] - p.y[0]
    h = max(a, b) / 72.0
    if min(a, b) < 4.0 * h:                                                           # a long strip: rows from edge to edge, else none or too few of them meet it
        h = min(a, b) / 8.0
    nx, ny = (9 if v <= 8.0 * h * (1.0 + 1e-9) else int(v / h) + 2 for v in (a, b))
    x0, y0 = 0.5 * sum(p.x) - 0.5 * h * (nx - 1), 0.5 * sum(p.y) - 0.5 * h * (ny - 1)
    gx, gy = np.meshgrid(x0 + h * np.arange(nx), y0 + h * np.arange(ny), indexing="ij")
    z = np.where(p.rho(gx, gy) <= 1.0 + 1e-6, p.top(gx, gy) - 0.5 * p.thickness, np.nan)
    return {"grid": {"x0_mm": round(float(x0), 4), "y0_mm": round(float(y0), 4), "h_mm": round(float(h), 5), "nx": nx, "ny": ny}, "thickness_mm": round(float(p.thickness), 4), "openings": [],
            "z_mid_mm": [[None if not np.isfinite(v) else round(float(v), 3) for v in row] for row in z]}


def _project(st: _Setting, g: Dict[str, Any], title: Tuple[str, str]) -> Dict[str, Any]:
    """BionicSpec of the variant: the limbs as strokes, supports and loads as zones. The generator can grow it further."""
    from biotopo.models import BionicParameters, BionicSpec, FunctionalZone, LoadSettings, OptimizerSettings, OrganicStroke

    lay, fr, curves, radii, feet = g["layout"], g["frame"], g["curves"], g["radii"], g["feet"]
    strokes: List[Any] = []
    blend = float(np.clip(0.9 * np.median(fr.r[~lay.deck]), 1.0, 80.0))
    root = {q: ft for ft in feet for q in ft.nodes}
    rising = rising_limbs(lay, curves, st.plates)
    for n, arm in enumerate(g["arms"], 1):
        line, rad = end_to_end(curves, arm).copy(), end_to_end(radii, arm)
        whole = line.copy()
        for end, node in zip((0, -1), ends_of(lay, arm)):                             # its last point stands just above the face, so the cut round end is its foot
            if node in root:
                line[end, root[node].axis] += root[node].side * 0.05 * float(rad[end])
        stood = set().union(*(rising.get(e, ()) for e, _t in arm))
        line = tucked(line, rad, st.plates, stood, blend)
        half = len(rad) // 2
        strokes.append(OrganicStroke(name=f"ramie_{n}", kind="spine", points=sample_points(line, min(6 + 3 * (len(arm) - 1), 14)), radius_start=round(max(0.5, float(np.mean(rad[2:half + 1]))), 3),
                                     radius_end=round(max(0.4, float(np.mean(rad[half:-2]))), 3)))
        for end, node in zip((0, -1), ends_of(lay, arm)):                             # spreads into its foot
            if node in root and not root[node].stands:
                ft = root[node]
                c, q = rooted(whole, rad, end, ft.side * np.eye(3)[ft.axis], ft.spread)
                c, q = (c[:6], q[:6]) if end == 0 else (c[::-1][:6], q[::-1][:6])
                strokes.append(OrganicStroke(name=f"nasada_{n}", kind="spine", points=[tuple(float(v) for v in c[k]) for k in (0, 1, 5)], radius_start=round(float(q[0]), 3), radius_end=round(float(q[5]), 3)))
    for x in g["extras"]:
        c = np.asarray(x["line"], float)
        strokes.append(OrganicStroke(name=x["name"], kind="spine", points=[tuple(float(v) for v in q) for q in c], radius_start=round(0.5 * x["diameter"], 3), radius_end=round(0.5 * x["diameter"], 3)))
    for i, p in enumerate(st.plates):
        strokes.append(OrganicStroke(name=p.name or f"plyta_{i + 1}", kind="shell", points=[], shell_data=_dome(p), radius_start=5.0, radius_end=5.0))
    zones: List[Any] = []
    for n_, ft in enumerate(feet, 1):                                                 # only the feet that grew, not the whole area where they were allowed
        ax, c = "xyz"[ft.axis], ft.across
        lo_, hi_ = ft.outline.min(0) - 1.5 * ft.spread, ft.outline.max(0) + 1.5 * ft.spread
        mid = np.zeros(3)
        if ft.depth > 0.0:
            mid[ft.axis] = ft.flat + 0.5 * ft.side * ft.depth
            mid[c] = ft.outline.mean(0)
            zones.append(FunctionalZone(name=f"stopa {n_}: {ft.name}", role="anchor", shape="polygon", polygon_xy=[(round(float(u), 3), round(float(v), 3)) for u, v in ft.outline], center=tuple(mid),
                                        radius=0.5 * float(np.ptp(ft.outline, axis=0).max()), height=ft.depth, axis=ax))
        else:
            q = ft.nodes[0]
            rim = ft.spread
            depth = max(0.8 * rim, 2.0)
            mid = lay.X[q].copy()
            mid[ft.axis] = ft.flat + 0.5 * ft.side * depth
            zones.append(FunctionalZone(name=f"{ft.name} {n_}", role="ground_contact" if ft.stands else "anchor", shape="cylinder", center=tuple(mid), radius=rim, height=depth, axis=ax, add_solid_boss=False))
        behind = np.zeros(3)                                                          # nothing reaches behind the face of the wall or floor
        deep = 2.4 * ft.spread
        behind[ft.axis], behind[c] = ft.flat - 0.5 * ft.side * deep, 0.5 * (lo_ + hi_)
        half = np.zeros(3)
        half[ft.axis], half[c] = 0.5 * deep, 0.5 * (hi_ - lo_)
        zones.append(FunctionalZone(name=f"za licem {n_}: {ft.name}", role="keep_out", shape="box", center=tuple(behind), radius=float(half[0]), hole_radius=float(half[1]), height=float(2.0 * half[2])))
    for n_, (p, a, b, q) in enumerate(_used_screws(st, lay, feet), 1):                          # its hole, and the free way of the head
        mid = q["centre"].copy()
        mid[q["axis"]] = q["flat"] + q["side"] * 0.5 * q["seat"]
        zones.append(FunctionalZone(name=f"sruba {n_}", role="anchor", shape="cylinder", center=tuple(mid), radius=min(q["rim"], 1.6 * q["head"]), hole_radius=q["hole"], height=q["seat"], axis="xyz"[q["axis"]], add_solid_boss=False))
        zones.append(FunctionalZone(name=f"dojscie do sruby {n_}", role="keep_out", shape="cylinder", center=tuple(0.5 * (a + b)), radius=float(p.radius * st.k), height=float(p.height * st.k), axis=p.axis))
    for i, p in enumerate(st.plates):                                                   # a flat face stays flat: nothing grows through it
        if p.rise or any(i in v for v in rising.values()):
            continue
        tall = max(2.5 * float(fr.r.max()), 3.0 * p.thickness)
        over = [q.z - q.thickness - p.z for q in st.plates if q.z > p.z + 0.5 * q.thickness and q.x[0] < p.x[1] and q.x[1] > p.x[0] and q.y[0] < p.y[1] and q.y[1] > p.y[0]]
        tall = min([tall] + [0.9 * v for v in over])                                  # never into the next shelf
        if tall < 0.5 * p.thickness:
            continue
        pts = np.vstack([curves[~lay.deck].reshape(-1, 3), *[np.asarray(x["line"], float) for x in g["extras"] if not x["name"].startswith("rant ")]])
        inner = min([1.02] + [1.0 - 2.5 * x["diameter"] / min(p.x[1] - p.x[0], p.y[1] - p.y[0]) for x in g["extras"] if x["name"] == f"rant {p.name}"])          # inside a raised edge
        if inner < 0.2:
            continue
        if ((p.rho(pts[:, 0], pts[:, 1]) < 1.02) & (pts[:, 2] > p.z + 0.5 * p.thickness) & (pts[:, 2] < p.z + tall)).any():
            continue
        edge = [(round(float(u), 3), round(float(v), 3)) for u, v in p.outline(inner)]
        zones.append(FunctionalZone(name=f"plaski wierzch: {p.name or i + 1}", role="keep_out", shape="polygon", polygon_xy=edge, center=(0.5 * sum(p.x), 0.5 * sum(p.y), p.z + 0.5 * tall), radius=0.5 * max(p.x[1] - p.x[0], p.y[1] - p.y[0]), height=tall))
    for p, q in zip(st.plates, st.press):                                               # the load of a plate as a field of small zones on its upper face
        a, b = p.x[1] - p.x[0], p.y[1] - p.y[0]
        nx, ny = (int(np.clip(math.ceil(v / (7.0 * p.thickness)), 2 if v > 0.35 * max(a, b) else 1, 5)) for v in (a, b))
        for i in range(nx):
            for j in range(ny):
                x, y = p.x[0] + a * (i + 0.5) / nx, p.y[0] + b * (j + 0.5) / ny
                zones.append(FunctionalZone(name=f"{p.name or 'plyta'} {i + 1}.{j + 1}", role="load", shape="cylinder", center=(x, y, float(p.top(np.array(x), np.array(y))) - 0.3 * p.thickness), radius=0.3 * min(a / nx, b / ny),
                                            height=0.6 * p.thickness, force_vector=(0.0, 0.0, -q * 1e-3 * a * b / (nx * ny)), add_solid_boss=False))
    for nm, at, f, _both in st.loads:
        r = max(1.5 * st.r_min, 1.0)
        zones.append(FunctionalZone(name=nm, role="load", shape="sphere", center=tuple(at), radius=r, force_vector=tuple(f), add_solid_boss=False))
    for i, (p, (a, b)) in enumerate(zip(st.task.keep_out, st.keep)):
        mid, half = 0.5 * (a + b), 0.5 * (b - a)
        if p.box is not None:
            zones.append(FunctionalZone(name=p.name or f"wolne {i + 1}", role="keep_out", shape="box", center=tuple(mid), radius=float(half[0]), hole_radius=float(half[1]), height=float(2 * half[2])))
        elif p.height is None:
            zones.append(FunctionalZone(name=p.name or f"wolne {i + 1}", role="keep_out", shape="sphere", center=tuple(mid), radius=float(half[0])))
        else:
            r = float(max(half[c] for c in range(3) if "xyz"[c] != p.axis))
            zones.append(FunctionalZone(name=p.name or f"wolne {i + 1}", role="keep_out", shape="cylinder", center=tuple(mid), radius=r, height=float((b - a)["xyz".index(p.axis)]), axis=p.axis))
    allp = np.concatenate([curves[~lay.deck].reshape(-1, 3), np.array([[p.x[i], p.y[j], p.z + q * p.rise - (1 - q) * p.thickness] for p in st.plates for i in (0, 1) for j in (0, 1) for q in (0, 1)]).reshape(-1, 3)])
    allp = np.vstack([allp, *[np.asarray(x["line"], float) for x in g["extras"]]])
    pad = 1.5 * max([float(fr.r.max())] + [0.5 * x["diameter"] for x in g["extras"]])
    held = np.array([z.center for z in zones if z.role != "keep_out"], float).reshape(-1, 3)                        # every support and load lies inside the project box
    lo, hi = np.vstack([allp, held]).min(0) - pad, np.vstack([allp, held]).max(0) + pad
    names = [c for c in lay.names if c in ("full", "half_x-", "half_x+", "half_y-", "side_y+")]
    spec = BionicSpec(project_name=f"{st.task.name}: {title[0 if st.task.lang == 'pl' else 1]}", description=f"{SKETCH_PL} {SKETCH_EN}", bounding_box_mm=tuple(float(v) for v in hi - lo), bounding_box_center_mm=tuple(float(v) for v in 0.5 * (lo + hi)),
                      material=st.task.material, print_material=st.task.material, strokes=strokes, zones=zones,
                      bionic=BionicParameters(archetype="mechanical_bracket", design_scope="conceptual", construction_mode="solid_shell", bio_pattern="solid", bionic_flair=0.0, internal_core_mode="monolithic_solid", mesh_quality="ultra",
                                              hardware_profile="high_end_workstation", smoothing_iterations=5, flat_base_cut=all(st.face(i) == (2, 1.0) for i in range(len(st.supports))), organic_blend_radius=blend),       # smooth and continuous like a bone; openwork only on purpose
                      loads=LoadSettings(load_cases=[{"pattern": c, "name": c} for c in names] + _side_cases(st), gravity_scales_live_load=False),
                      optimizer=OptimizerSettings(method="bone_remodeling", target_safety_factor=st.task.target_safety_factor))
    return spec.model_dump(mode="json", exclude_defaults=True)


def _check_setup(st: _Setting, title: Tuple[str, str], lay: Layout, feet: List[Foot]) -> Dict[str, Any]:
    """The same supports and loads in the form that the check of a finished body takes (file in mm)."""
    sup = []
    for n_, (_p, _a, _b, q) in enumerate(_used_screws(st, lay, feet), 1):                       # held at the seats of the screws, not on the whole area
        box = [[float(q["centre"][c] - 0.8 * q["rim"]), float(q["centre"][c] + 0.8 * q["rim"])] for c in range(3)]
        box[q["axis"]] = [q["flat"] - 0.4 * st.r_min, q["flat"] + 0.4 * st.r_min]
        sup.append({"name": f"śruba {n_}", "box": _round(box, 6), "fix": "xyz", "kind": "fixed"})
    for i, (s, (a, b)) in enumerate(zip(st.task.supports, st.supports)):
        if s.screws:
            continue
        ax, side = st.face(i)
        inside_ = (lay.X[lay.kind == SUPPORT] >= a - 1e-6).all(1) & (lay.X[lay.kind == SUPPORT] <= b + 1e-6).all(1)
        if not inside_.any():                                                        # no limb came here
            continue
        flat = a[ax] if side > 0 else b[ax]
        box = [[float(a[c]), float(b[c])] for c in range(3)]
        box[ax] = [flat - 0.4 * st.r_min, flat + 0.4 * st.r_min]
        sup.append({"name": s.name or f"podpora {i + 1}", "box": _round(box, 6), "fix": "xyz", "kind": s.kind})
    out: Dict[str, Any] = {"units": "mm", "material": st.task.material, "name": f"{st.task.name}: {title[0]}", "supports": sup, "target_safety_factor": st.task.target_safety_factor, "made_by": "szkic z sił"}
    if st.plates:
        out["surface_loads"] = [{"name": p.name, "total_n": _round(q * 1e-3 * (p.x[1] - p.x[0]) * (p.y[1] - p.y[0]), 6), "x": _round(p.x, 6), "y": _round(p.y, 6),
                                 "z": _round([p.z - 0.45 * p.thickness, p.z + p.rise + 0.2 * p.thickness], 6)} for p, q in zip(st.plates, st.press)]
        out["load_cases"] = ["full", "half_x+", "side_y+"]
    side = _side_cases(st)
    if side:
        out["load_cases"] = (out.get("load_cases") or ["full"]) + side
    if st.loads:
        r = 1.6 * st.r_min
        out["loads"] = [{"name": nm, "center": _round(at, 6), "radius": _round(r), "force_n": _round(f, 6)} for nm, at, f, _b in st.loads]
    return out


def _tipping(st: _Setting, g: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """For bodies that only stand: how far the resultant of the worst case stays inside the feet."""
    lay, fr = g["layout"], g["frame"]
    if not lay.stands.any() or not lay.stands[lay.kind == SUPPORT].all():
        return None
    feet = lay.X[lay.kind == SUPPORT]
    weight = abs(float(g["mesh"].volume)) * st.density * 1e-9 * 9.81                   # the whole body, plates too
    centre = np.asarray(g["mesh"].center_mass, float)
    worst = None
    for k, nm in enumerate(lay.names):
        act = [(lay.X[i], lay.F[k][i]) for i in np.flatnonzero(np.abs(lay.F[k]).sum(1) > 0)]
        t = tipping(feet, act, centre, weight)
        if worst is None or t["factor"] < worst["factor"]:
            worst = {**t, "case": nm}
    return worst


def seat_corner(task: "SketchTask", k: float, feet: np.ndarray, centre: Any, weight_n: float) -> Optional[float]:
    """For things that only stand and are sat on: how far they are from tipping when somebody sits down on a corner of the seat; below 1 they fall over. People do sit there, though no load of the task says so."""
    seats = [p for p in task.surfaces if p.kind == "seat"]
    if not seats or not len(feet):
        return None
    worst = math.inf
    for s in seats:
        total = s.total_n if s.total_n is not None else s.kpa * 1e3 * (s.x[1] - s.x[0]) * (s.y[1] - s.y[0]) * k ** 2 * 1e-6
        out = 0.9 * (1.0 - 0.29 * s.rounding)                                          # a person sits in from the very corner, more so when it is round
        mid, half = np.array([sum(s.x), sum(s.y)]) * 0.5 * k, np.array([s.x[1] - s.x[0], s.y[1] - s.y[0]]) * 0.5 * k * out
        for way in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
            at = np.array([*(mid + half * way), s.z * k])
            worst = min(worst, tipping(feet, [(at, np.array([0.0, 0.0, -float(total)]))], np.asarray(centre, float), weight_n)["factor"])
    return round(float(worst), 3)


def corner_notice(legs: int) -> Dict[str, Any]:
    return notice("tips_from_corner", f"Stoi na {legs} nogach i przewróci się, gdy ktoś usiądzie na rogu siedziska.", f"It stands on {legs} legs and falls over when somebody sits on a corner of the seat.")


def steady_first(made: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What falls over with a person on it is never the first proposal when another one stands."""
    return sorted(made, key=lambda g: g["corner"] is not None and g["corner"] < 1.0)


def _seat_corner(st: _Setting, g: Dict[str, Any]) -> Optional[float]:
    lay = g["layout"]
    if not lay.stands.any() or not lay.stands[lay.kind == SUPPORT].all():
        return None
    return seat_corner(st.task, st.k, lay.X[lay.kind == SUPPORT], g["mesh"].center_mass, abs(float(g["mesh"].volume)) * st.density * 1e-9 * 9.81)


def make_sketch(task: SketchTask, folder: Optional[Path] = None, size: Tuple[int, int] = (720, 560), cells: float = 3.0e6) -> Dict[str, Any]:
    """Variants, picture and files of a task. Takes seconds; may be cancelled."""
    t0 = time.perf_counter()
    st = _Setting(task)
    if st.space is not None and ((st.space[0] > st.lo + 0.4 * (st.hi - st.lo) + 1.0).any() or (st.space[1] < st.hi - 0.4 * (st.hi - st.lo) - 1.0).any()):
        raise SketchError("`space` nie obejmuje podpór i powierzchni.", "`space` does not contain the supports and surfaces.")
    below = bool(st.plates) and all(st.face(i)[0] == 2 and st.face(i)[1] > 0 for i in range(len(st.supports)))
    between = max(float(np.ptp([v for s in st.supports for v in (s[0][c], s[1][c])])) for c in (0, 1))
    order = list(task.principles or ((["tree", "arch", "bone", "tendons"] if between > 0.45 * st.size and st.plates else ["tree", "bone", "gesture", "tendons"]) if below else ["bone", "gesture", "tendons", "tree"]))
    made: List[Dict[str, Any]] = []
    left_out: List[Dict[str, str]] = []
    troubles: List[Exception] = []
    restless: List[Tuple[Dict[str, Any], Tuple[str, str]]] = []
    for key in order:
        if len(made) >= task.variants or (not made and time.perf_counter() - t0 > TOTAL_LIMIT_S):
            break
        nm = PRINCIPLES[key]["name"]
        report_progress(f"Szkic z sił: {nm[0]}…", f"Force sketch: {nm[1]}…")
        t1 = time.perf_counter()
        g = None
        why = ("", "")
        end = time.perf_counter() + VARIANT_LIMIT_S
        for fan in (1.0, 1.5):
            now = time.perf_counter()
            left = min(end - now, t0 + TOTAL_LIMIT_S - now)
            try:
                if left <= 0.0:
                    raise OutOfTime
                with time_limit(left):
                    g = _grow(st, key, fan, idle=_idle(st, made[0]["layout"]) if made else ())
                break
            except OutOfTime as exc:
                check_cancelled()                                                     # the limit of the caller is not ours to swallow
                logging.getLogger(__name__).info("%s, try %s: out of time", key, fan)
                why = ("nie policzono, bo skończył się czas przeznaczony na szkic", "not computed, the time meant for the sketch ran out")
                troubles.append(exc)
                break
            except (NoWay, TipsOver) as exc:
                logging.getLogger(__name__).info("%s, try %s: %s", key, fan, exc)
                why = (exc.pl, exc.en)
                troubles.append(exc)
            except NoEquilibrium as exc:
                logging.getLogger(__name__).info("%s, try %s: %s", key, fan, exc)
                troubles.append(exc)
                why = ("w tej zasadzie siły się nie domykają przy podanych podporach i miejscach zakazanych", "with these supports and keep-outs the forces cannot be closed in this principle")
        if g is None:
            left_out.append({"principle": key, "pl": f"{nm[0]}: {why[0]}.", "en": f"{nm[1]}: {why[1]}."})
            continue
        t2 = time.perf_counter()
        g["forces_s"] = round(t2 - t1, 2)
        _embody(st, g, cells)
        worry = _worry(g)
        if worry is not None:                                                         # not shown as an ordinary proposal: only when nothing calmer comes
            if g["about"]["loose_pct"] <= 0.5:
                restless.append((g, worry))
            left_out.append({"principle": key, "pl": f"{nm[0]}: {worry[0]}.", "en": f"{nm[1]}: {worry[1]}."})
            continue
        lines = g["curves"][~g["layout"].deck]
        twin = next((m for m in made if apart(m["curves"][~m["layout"].deck], lines, st.size) < 0.022), None)
        if twin is not None:
            left_out.append({"principle": key, "pl": f"{nm[0]}: wyszło prawie to samo co „{PRINCIPLES[twin['key']]['name'][0]}”.", "en": f"{nm[1]}: came out almost the same as “{PRINCIPLES[twin['key']]['name'][1]}”."})
            continue
        made.append(g)
    if not made and restless:
        g, worry = min(restless, key=lambda q: q[0]["calm"]["limbs"] * q[0]["calm"]["detour"])
        g["worry"] = worry
        left_out = [q for q in left_out if q["principle"] != g["key"]]
        made.append(g)
    if len(made) > 1:                                                                 # a heavy form is not the first proposal
        light = min(abs(float(g["mesh"].volume)) for g in made)
        made.sort(key=lambda g: abs(float(g["mesh"].volume)) > 1.8 * light)
        for g in [g for g in made if abs(float(g["mesh"].volume)) > 2.5 * light]:
            nm, more = PRINCIPLES[g["key"]]["name"], f"{abs(float(g['mesh'].volume)) / light:.1f}"
            left_out.append({"principle": g["key"], "pl": f"{nm[0]}: wyszło {pl_num(more)} razy cięższe od najlżejszej formy.", "en": f"{nm[1]}: came out {more} times heavier than the lightest form."})
            made = [q for q in made if q is not g]
    for g in made:
        g["corner"] = _seat_corner(st, g)
    made = steady_first(made)
    closed = troubles[0] if troubles and all(type(q) is type(troubles[0]) for q in troubles) else None
    if not made and any(isinstance(q, OutOfTime) for q in troubles):
        took = time.perf_counter() - t0
        raise SketchError(f"Szkic nie powstał w {took:.0f} s, bo zadanie jest za bogate na szybki szkic. Podaj mniej powierzchni naraz albo mniej miejsc zakazanych.",
                          f"No sketch within {took:.0f} s: the task is too rich for a quick sketch. Give fewer surfaces at once or fewer keep-outs.")
    if not made and isinstance(closed, TipsOver):
        raise SketchError(f"Nie ma sensu szkicować: {closed.pl}. Rozsuń podpory, przysuń ciężar nad stopy albo przykręć rzecz (kind: fixed).",
                          f"No point in sketching: {closed.en}. Move the supports apart, bring the weight over the feet or bolt the thing (kind: fixed).")
    if not made and isinstance(closed, NoWay) and st.keep:
        raise SketchError(f"Nie ma czego szkicować: {closed.pl}. Zmniejsz albo przesuń keep_out.", f"Nothing to sketch: {closed.en}. Make the keep_out smaller or move it.")
    if not made and not troubles:
        raise SketchError("Siły się domykają, ale bryła rozpada się na części: miejsca wolne przecinają ramiona albo ramiona są cieńsze niż siatka szkicu. Zmniejsz keep_out albo podaj większe min_thickness.",
                          "The forces close, but the body falls apart: free places cut through limbs or the limbs are thinner than the grid of the sketch. Reduce keep_out or give a larger min_thickness.")
    if not made:
        raise SketchError("Siły nie domykają się w żadnym wariancie. Rzecz przewraca się albo miejsca zakazane zamykają wszystkie drogi: rozsuń podpory, przykręć je (kind: fixed) albo zmniejsz keep_out.",
                          "The forces cannot be balanced in any variant. The thing tips over or the keep-outs block every path: move the supports apart, bolt them (kind: fixed) or reduce keep_out.")
    out = _report(st, made, left_out)
    if folder is not None:
        _write(st, made, out, folder, size)
    out["time_s"] = round(time.perf_counter() - t0, 2)
    out["_made"] = made
    return out


def _write(st: _Setting, made: List[Dict[str, Any]], out: Dict[str, Any], folder: Path, size: Tuple[int, int]) -> None:
    """Picture, bodies, projects and the layouts for later corrections."""
    from biotopo.engine.preview_renderer import _view_rotation_matrix
    from biotopo.engine.sketch_picture import draw_body, draw_forces, sheet

    from biotopo.engine.force_edit import pack

    task = st.task
    folder.mkdir(parents=True, exist_ok=True)
    lo = np.min([m["mesh"].bounds[0] for m in made], axis=0)
    hi = np.max([m["mesh"].bounds[1] for m in made], axis=0)
    ext = hi - lo
    rot = _view_rotation_matrix(14.0, 28.0).astype(float)
    box = np.array([[(lo, hi)[i][0], (lo, hi)[j][1], (lo, hi)[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)]) @ rot.T
    size = (size[0], int(np.clip(size[0] * 0.80 * 1.18 * np.ptp(box[:, 1]) / np.ptp(box[:, 0]) / 0.80, 0.42 * size[0], size[1])))
    azim = 32.0 if ext[1] > 0.12 * ext[0] else 24.0
    if any(st.face(i)[0] == 0 and st.face(i)[1] < 0 for i in range(len(st.supports))):
        azim = -azim
    elev = 14.0
    floor = float(lo[2]) if all(st.face(i) == (2, 1.0) for i in range(len(st.supports))) else None
    rows = []
    i_l = 0 if task.lang == "pl" else 1
    for m, v in zip(made, out["variants"]):
        check_cancelled()
        lay, fr = m["layout"], m["frame"]
        bars = np.flatnonzero(~lay.deck)
        lead = fr.N[np.argmax(np.abs(fr.N), axis=0), np.arange(fr.N.shape[1])]
        scale = np.sqrt(np.abs(lead[bars]) / max(float(np.abs(lead[bars]).max()), 1e-9))
        loads = [(lay.X[q], lay.F[0][q]) for q in np.flatnonzero(np.linalg.norm(lay.F[0], axis=1) > 0)]
        left = draw_forces([m["curves"][e] for e in bars], lead[bars], scale, st.plates, loads, lay.X[np.intersect1d(np.flatnonzero(lay.kind == SUPPORT), np.concatenate([lay.I, lay.J]))], size, azim, elev, (lo, hi), numbers=[end_to_end(m["curves"], arm) for arm in m["arms"]])
        right = draw_body(m["mesh"], size, azim, elev, floor, (lo, hi))
        stem = f"{len(rows) + 1}-{m['key']}"
        m["mesh"].export(folder / f"{stem}.stl")
        (folder / f"{stem}.project.json").write_text(json.dumps(m["spec"], ensure_ascii=False, indent=1), encoding="utf-8")
        (folder / f"{stem}.check.json").write_text(json.dumps(v["check_setup"], ensure_ascii=False, indent=1), encoding="utf-8")
        (folder / f"{stem}.layout.json").write_text(json.dumps(pack(m)), encoding="utf-8")
        v["files"] = {"body": str(folder / f"{stem}.stl"), "project": str(folder / f"{stem}.project.json"), "check_setup": str(folder / f"{stem}.check.json")}
        rows.append((left, right, v["name"][("pl", "en")[i_l]], v["line"][("pl", "en")[i_l]]))
    picture = sheet(rows, (("ściskanie", "rozciąganie") if i_l == 0 else ("compression", "tension")), f"{task.name} · {('szkic z sił', 'force sketch')[i_l]}", folder / "szkic.png")
    out["picture"] = str(picture)


def _separate_things(st: _Setting) -> List[str]:
    """Names of the fixings that belong to separate things: each has its own load close by, and a wide gap lies between them. Empty = one thing."""
    boxes = [(np.asarray(a, float), np.asarray(b, float), "s") for a, b in st.supports] + [(at, at, "f") for _n, at, _f, _b in st.loads]
    boxes += [(np.array([p.x[0], p.y[0], p.z - p.thickness]), np.array([p.x[1], p.y[1], p.z + p.rise]), "f") for p in st.plates]
    group = list(range(len(boxes)))
    for i in range(len(boxes)):
        for j in range(i):
            gap = float(np.linalg.norm(np.maximum(np.maximum(boxes[i][0] - boxes[j][1], boxes[j][0] - boxes[i][1]), 0.0)))
            if gap < 0.3 * st.size:
                group = [group[j] if g == group[i] else g for g in group]
    out = []
    for g in dict.fromkeys(group):
        ids = [i for i, q in enumerate(group) if q == g]
        mine = [i for i in ids if boxes[i][2] == "s" and st.task.supports[i].kind == "fixed"]
        if any(boxes[i][2] == "f" for i in ids):
            if not mine:
                return []                                                             # a load far from every fixing: something has to reach it
            out.append(st.task.supports[mine[0]].name or f"podpora {mine[0] + 1}")
    return out if len(out) > 1 else []


def _worry(g: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    """What makes a form no good proposal, in words; None = fine."""
    q = g["calm"]
    if g["about"]["loose_pct"] > 0.5:
        return "część bryły nie trzyma się reszty", "a part of the body does not hold on to the rest"
    if q["limbs"] >= 13 and q["limbs"] > 1.45 * q["joins"]:
        return f"kłąb prętów: {pl_count(q['limbs'])} na {q['joins']} miejsc do połączenia", f"a tangle: {q['limbs']} limbs to join {q['joins']} places"
    if q["stubs"] > 0.4:
        return "zamiast ramion wychodzą krótkie bulwy, bo jest za ciasno", "short lumps instead of limbs, the space is too tight"
    if q["detour"] > 3.0 and q["blocked"]:                                            # only free places in the way make a detour a fault: a stem along a wall is none
        return f"siły nadkładają drogi {pl_num(str(q['detour']))} razy", f"the forces take a way {q['detour']} times too long"
    return None


def _in_between(st: _Setting) -> List[str]:
    """Free places that lie on the straight ways from the loads to the nearest support, the most disturbing one first."""
    feet = [(a, b) for a, b in st.supports]
    ways = []
    for _n, at, _f, _b in st.loads:
        ways.append((at, min((np.clip(at, a, b) for a, b in feet), key=lambda q: float(np.linalg.norm(q - at)))))
    for p in st.plates:
        at = np.array([0.5 * sum(p.x), 0.5 * sum(p.y), p.z - p.thickness])
        ways.append((at, min((np.clip(at, a, b) for a, b in feet), key=lambda q: float(np.linalg.norm(q - at)))))
    t = np.linspace(0.02, 0.98, 60)
    hit = []
    for i, (p, (a, b)) in enumerate(zip(st.task.keep_out, st.keep)):
        n = sum(bool((_outside(p, a, b, tuple((u + (v - u) * t[:, None]).T)) < st.limb).any()) for u, v in ways)
        if n:
            hit.append((n, p.name or f"keep_out {i + 1}"))
    return [q for _n, q in sorted(hit, key=lambda q: -q[0])]


def pl_count(n: int) -> str:
    return f"{n} {'ramię' if n == 1 else ('ramiona' if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else 'ramion')}"


def _report(st: _Setting, made: List[Dict[str, Any]], left_out: List[Dict[str, str]]) -> Dict[str, Any]:
    rows = []
    notes: List[Dict[str, str]] = [notice("sketch_only", SKETCH_PL, SKETCH_EN, level="info")]
    if st.cut_rims:
        who = ", ".join(sorted(set(st.cut_rims)))
        notes.append(notice("rim_cut", f"Rant ({who}) wchodzi w miejsce wolne i będzie w nim przerwany. Zmniejsz to miejsce albo poszerz powierzchnię.", f"The raised edge ({who}) enters a free place and will be interrupted there. Reduce that place or widen the surface."))
    if st.lifted_free:
        who = ", ".join(st.lifted_free)
        notes.append(notice("keep_out_starts_on_shelf", f"Wolne miejsce ({who}) miało środek na wysokości półki, więc przyjęto, że zaczyna się na półce i idzie w górę. `at` to środek, także wysokości.",
                            f"The free place ({who}) had its middle at the height of the shelf, so it was taken to begin on the shelf and go up. `at` is the middle, also of the height.", level="info"))
    for g in made:
        lay, fr, how = g["layout"], g["frame"], PRINCIPLES[g["key"]]
        bars = np.flatnonzero(~lay.deck)
        volume = float(g["mesh"].volume)
        kg = volume * 1e-9 * st.density
        g["spec"] = _project(st, g, how["name"])
        weak = [float(min(fr.euler[e] for e, _t in arm)) for arm in g["arms"]]
        worst = int(np.argmin(weak)) if weak else -1
        euler = weak[worst] if weak else math.inf
        limbs = []
        for n, arm in enumerate(g["arms"], 1):
            es = [e for e, _t in arm]
            p0, p1 = ends_of(lay, arm)
            c, t = float(np.maximum(-fr.N[:, es], 0).max()), float(np.maximum(fr.N[:, es], 0).max())
            limbs.append({"limb": n, "from": _round(lay.X[p0] / st.k), "to": _round(lay.X[p1] / st.k), "works": "compression" if c > 3.0 * t else ("tension" if t > 3.0 * c else "both"),
                          "compression_n": round(c, 1), "tension_n": round(t, 1), "diameter": _round(2.0 * float(fr.r[es].max()) / st.k), "length": _round(float(lay.L[es].sum()) / st.k), "euler_factor": None if not np.isfinite(weak[n - 1]) else _round(weak[n - 1], 3)})
        feet = np.flatnonzero(lay.kind == SUPPORT)
        out_of = _normals(st, lay)                                                   # from the support towards the body: a reaction against it is a pull on the fixing
        react = [{"at": _round(lay.X[q] / st.k), "full_n": _round(fr.reactions[0][q]), "largest_pull_n": round(float(max(0.0, -(fr.reactions[:, q] @ out_of[int(q)]).min())), 1)} for q in feet]
        gap = fr.balance_pct
        sag = float(np.linalg.norm(fr.u, axis=2).max())
        plate_pull = float(np.maximum(fr.N[:, lay.deck], 0).max()) if lay.deck.any() else 0.0
        size = st.size
        m3 = volume * 1e-9
        weight = f"{kg:.0f}" if kg >= 100.0 else f"{kg:.3g}"
        amount = (f"{m3:.3g} m³" if m3 >= 0.05 else (f"{volume * 1e-3:.0f} cm³" if volume >= 1e5 else f"{volume * 1e-3:.3g} cm³"))
        pl = f"{pl_count(len(limbs))} · {pl_num(amount)} · {pl_num(weight)} kg · siły domknięte ({pl_num(f'{max(gap, 0.01):.2g}')}%)"
        en = f"{len(limbs)} {'limb' if len(limbs) == 1 else 'limbs'} · {amount} · {weight} kg · forces closed ({max(gap, 0.01):.2g}%)"
        own: List[Dict[str, str]] = []
        apart_ = _separate_things(st)
        if apart_:
            who = ", ".join(apart_)
            own.append(notice("two_things", f"To właściwie osobne rzeczy ({who}): każda ma swoje mocowanie i swój ciężar, a łączy je tylko długie ramię. Zrób osobne szkice, wyjdą lżejsze i prostsze.",
                              f"These are really separate things ({who}): each has its own fixing and its own load, and only a long limb ties them together. Make separate sketches, they come out lighter and simpler."))
        if g.get("worry"):
            stop = _in_between(st)[:3]
            own.append(notice("restless_form", f"To nie jest dobra propozycja: {g['worry'][0]}. " + (f"Na prostej drodze sił leżą miejsca wolne: {', '.join(stop)}. Zmniejsz je do tego, co naprawdę musi zostać wolne, albo podziel zadanie na osobne rzeczy." if stop else "Podziel zadanie na osobne rzeczy albo daj więcej podpór."),
                              f"This is no good proposal: {g['worry'][1]}. " + (f"Free places lie on the straight ways of the forces: {', '.join(stop)}. Reduce them to what really has to stay free, or split the task into separate things." if stop else "Split the task into separate things or give more supports.")))
        alone = len(st.screws()) - len(_used_screws(st, lay, g["feet"])) - sum(len(st.task.supports[i].screws) for i in _idle(st, lay))
        if alone > 0:
            own.append(notice("screw_not_used", f"Śruby, które w tym wariancie nic nie trzymają: {alone}. Nie znalazła się do nich prosta droga. Przesuń je, zmniejsz `keep_out` albo weź inny wariant.", f"Screws that hold nothing in this variant: {alone}. No simple way to them was found. Move them, reduce `keep_out` or take another variant."))
        named = [x["name"] for x in g["extras"] if not x["name"].startswith("rant ")]
        if named:
            own.append(notice("extras_not_counted", f"Dodatki bez sił w szkicu: {', '.join(named)}. Policzy je dopiero kontrola bryły, z własnym obciążeniem.",
                              f"Additions without forces in the sketch: {', '.join(named)}. Only the check of the body counts them, with a load of their own.", level="info"))
        idle = [st.task.supports[i].name or f"podpora {i + 1}" for i in _idle(st, lay)]
        if idle:
            own.append(notice("support_not_used", f"Ten wariant nie korzysta z podpory: {', '.join(idle)}. Jeśli ma być użyta, usuń inną albo weź drugi wariant.", f"This variant does not use the support: {', '.join(idle)}. If it has to be used, remove another one or take the other variant.", level="info"))
        thin = float(fr.stress[lay.deck].max(initial=0.0))
        if thin > 1.0:
            own.append(notice("plate_too_thin", f"Płyta między ramionami jest za cienka: naprężenie {pl_num(f'{thin:.2g}')} razy ponad dopuszczalne. Pogrub ją (`thickness`) albo weź wariant z gęstszymi ramionami.",
                              f"The plate between the limbs is too thin: stress {thin:.2g} times the allowable. Make it thicker (`thickness`) or take a variant with closer limbs."))
        if euler < 2.4:
            own.append(notice("slender_limb", f"Smukłe ramię: według wzoru Eulera wyboczy się przy {pl_num(f'{euler:.2g}')}-krotnym obciążeniu. Pogrub je albo skróć.",
                              f"A slender limb: by Euler's formula it buckles at {euler:.2g} times the load. Make it thicker or shorter."))
        if g["about"]["cut_away_pct"] > 3.0:
            own.append(notice("sketch_cut", f"Miejsca zakazane albo podłoga ucięły {pl_num(str(g['about']['cut_away_pct']))}% bryły.", f"Keep-outs or the floor cut away {g['about']['cut_away_pct']}% of the body."))
        lost = g["about"].get("removed_mm") or []
        if lost:
            own.append(notice("pieces_removed", f"Z bryły usunięto odcięte kawałki: {len(lost)}, największy ma {pl_num(f'{lost[0]:.3g}')} mm. Zwykle odcina je `keep_out` albo podłoga. Jeśli to była potrzebna część, przesuń miejsce wolne albo pogrub ramię.",
                              f"Cut-off pieces were removed from the body: {len(lost)}, the largest measures {lost[0]:.3g} mm. Usually a `keep_out` or the floor cuts them off. If it was a part you need, move the free place or thicken the limb."))
        coarse = [(p, 1.5 * float(g["about"]["cell_mm"])) for p in st.plates if 1.5 * float(g["about"]["cell_mm"]) > 1.05 * p.thickness]
        if coarse:
            p, seen = min(coarse, key=lambda q: q[0].thickness)
            own.append(notice("plate_shown_thicker", f"Bryła szkicu pokazuje płytę „{p.name or 'bez nazwy'}” grubszą, niż jest w projekcie: ok. {pl_num(f'{seen:.3g}')} mm zamiast {pl_num(f'{p.thickness:.3g}')} mm, bo siatka szkicu jest za rzadka. Objętość i masa szkicu są przez to zawyżone; w projekcie zostaje podana grubość.",
                              f"The body of the sketch shows the plate “{p.name or 'unnamed'}” thicker than the project has it: about {seen:.3g} mm instead of {p.thickness:.3g} mm, because the grid of the sketch is too coarse. Volume and mass of the sketch are too high for that reason; the project keeps the given thickness."))
        tip = _tipping(st, g)
        if tip is not None and tip["factor"] < 1.5:
            own.append(notice("tips_over", f"Rzecz tylko stoi i może się przewrócić: zapas {pl_num(f'''{tip['factor']:.2g}''')} w układzie „{tip['case']}”. Rozstaw stopy szerzej albo przykręć.",
                              f"The thing only stands and may tip over: factor {tip['factor']:.2g} in case “{tip['case']}”. Spread the feet or bolt it."))
        corner = g.get("corner")
        if corner is not None and corner < 1.0:
            own.append(corner_notice(int((lay.kind == SUPPORT).sum())))
        rows.append({
            "corner": corner, "principle": g["key"], "name": {"pl": how["name"][0], "en": how["name"][1]}, "idea": {"pl": how["idea"][0], "en": how["idea"][1]}, "line": {"pl": pl, "en": en},
            "limbs": limbs, "supports": react, "volume_mm3": round(volume, 1), "mass_kg": _round(kg), "plate_thickness": [_round(p.thickness / st.k) for p in st.plates], "plate_tension_n": round(plate_pull, 1),
            "equilibrium_error_pct": float(f"{gap:.2g}"), "sketch_deflection": _round(sag / st.k, 3), "weakest_euler": None if not np.isfinite(euler) else {"factor": _round(euler, 3), "limb": worst + 1},
            **({"print": _print_facts(st, g["mesh"])} if st.size <= 600.0 or st.task.printable else {}),
            "tipping": tip, "closed_surface": g["about"]["watertight"], "cell_mm": g["about"]["cell_mm"], "seconds": {"forces": g["forces_s"], "body": g["body_s"]}, "notices": own, "check_setup": _check_setup(st, how["name"], lay, g["feet"]), "size_mm": _round(size),
        })
    return {
        "level": "sketch", "task": st.task.model_dump(mode="json", exclude_defaults=True), "load_cases": made[0]["layout"].names, "loads_total_n": _round(st.vertical), "variants": rows, "left_out": left_out, "notices": notes,
        "says": {"pl": SKETCH_PL, "en": SKETCH_EN},
    }


def _side_cases(st: _Setting) -> List[Dict[str, Any]]:
    """The push from every side and the forces that act both ways, as load cases of the check: the sketch sized the limbs for them."""
    push = _round(max(st.task.sideways * st.vertical, float(st.task.wind_n or 0.0)), 6)
    out: List[Dict[str, Any]] = [{"pattern": f"push_{way}", "name": f"bok {way}", "push_n": push} for way in ("x+", "x-", "y+", "y-")] if push > 0.0 else []
    return out + [{"pattern": "full", "name": f"{nm} -", "reverse": nm} for nm, _at, _f, both in st.loads if both]


# ------------------------------------------------------------------------------------------------ words for an AI
def task_prompt(request: str) -> str:
    """Asks a model only for the forces and places of a task, not for a shape."""
    return (
        "Wypisz siły i miejsca dla zadania poniżej. NIE projektuj kształtu: policzy go program z sił.\n"
        "Zwróć wyłącznie obiekt JSON z polami:\n"
        "- name; units: 'mm' albo 'm'; material: id z listy;\n"
        "- supports: gdzie rzecz może się oprzeć: [{name, box: [[x0,x1],[y0,y1],[z0,z1]] (płaski: jedna oś ma zero grubości) albo at + radius, kind: 'fixed' (przykręcone, fundament) | 'stands' (tylko stoi), on: 'floor' | 'wall_x-' | 'wall_x+' | 'wall_y-' | 'wall_y+' | 'ceiling', screws: [{at, d}]}];\n"
        "- surfaces: powierzchnie, których używa człowiek lub które niosą obciążenie: [{name, kind: 'shelf'|'seat'|'table'|'roof'|'deck'|'other', x: [od, do], y: [od, do], z: wysokość wierzchu, kpa albo total_n, thickness?, rise? (wyniesienie dachu), rim? (rant, który trzyma rzecz na półce), rounding 0..1}];\n"
        "- loads: siły skupione [{name, at, force_n: [x,y,z], either_way: true gdy działa w obie strony}];\n"
        "- keep_out: miejsca, które zostają wolne [{name, box}]: przejście, nogi, samochód, rower. Zostaw obok nich drogę dla ramion od obciążenia do podpór;\n"
        "- wind_n: pozioma siła wiatru w N na całą rzecz; podaj ją zawsze, gdy rzecz stoi na dworze; wind_why: {pl, en}, skąd ta wartość.\n"
        "Przy każdej powierzchni i sile dodaj dla laika: label: {pl, en}, dwa do czterech słów, co tu naciska albo pcha; why: {pl, en}, jedno krótkie zdanie, skąd ta wartość, w kilogramach, bez kPa i żargonu; said: true tylko wtedy, gdy wartość podał użytkownik; instead: true, gdy to ten sam ciężar w innym miejscu, który nigdy nie działa razem z resztą.\n"
        "Podaj siły robocze, jakie naprawdę się zdarzają, bez współczynnika bezpieczeństwa: zapas dolicza program. Tylko te, które decydują, bez kilku wersji tej samej siły. Siłę w bok albo w górę dodaj, jeśli rzecz będzie tak używana. Zwykłego potrącenia z boku nie wpisuj, program dodaje je sam.\n"
        "Układ: z w górę, podłoga z = 0. Prawdziwe wymiary i siły rzeczy, nie makiety. Dach: śnieg i ciężar pokrycia razem w kpa. Jeśli zadanie nie ma żadnych sił (wazon, rzeźba), zwróć {}.\n"
        f"Materiały: {', '.join(MATERIALS)}.\n\nZADANIE:\n{request}\n"
    )


def json_object(text: str) -> Dict[str, Any]:
    """JSON object from the answer of a model; {} when there is none."""
    a, b = text.find("{"), text.rfind("}")
    data = json.loads(text[a: b + 1]) if 0 <= a < b else {}
    return data if isinstance(data, dict) else {}


def read_task(text: str) -> Dict[str, Any]:
    """The task from the answer of a model; {} when there is none."""
    data = json_object(text)
    known = set(SketchTask.model_fields)
    return {k: v for k, v in data.items() if k in known and v is not None}


def slim(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Project without the long height grids of its plates, for a prompt."""
    raw = json.loads(json.dumps(raw))
    for st in raw.get("strokes") or []:
        if isinstance(st.get("shell_data"), dict) and st["shell_data"].get("z_mid_mm"):
            st["shell_data"] = {k: q for k, q in st["shell_data"].items() if k != "z_mid_mm"}
            st["note"] = "powłoka z gotową siatką wysokości: zostaw ją albo pomiń, program wstawi oryginał; inną zapisz jako kind plate"
    return raw


def put_back_plates(spec: Any, original: Dict[str, Any]) -> Any:
    """Plates that the model left without their height grid, or left out, come back from the project it was given."""
    kept = {st["name"]: st for st in original.get("strokes") or [] if st.get("kind") == "shell" and (st.get("shell_data") or {}).get("z_mid_mm")}
    strokes = spec.get("strokes") if isinstance(spec, dict) else None
    if not strokes or not kept:
        return spec
    have = {st.get("name") for st in strokes}
    out = []
    for st in strokes:
        st.pop("note", None)
        data = st.get("shell_data")
        out.append(kept[st["name"]] if st.get("kind") == "shell" and st.get("name") in kept and not (isinstance(data, dict) and data.get("z_mid_mm")) else st)
    return {**spec, "strokes": out + [st for name, st in kept.items() if name not in have]}


def restore_plates(answer: str, original: Dict[str, Any]) -> str:
    """The same for the raw answer of a model; an answer that is no JSON stays as it is, the usual repair deals with it."""
    a, b = answer.find("{"), answer.rfind("}")
    try:
        return json.dumps(put_back_plates(json.loads(answer[a: b + 1]), original), ensure_ascii=False)
    except (ValueError, KeyError, TypeError, AttributeError):
        return answer


# ------------------------------------------------------------------------------------------------ beside a body made elsewhere
def task_from_spec(spec: Any, mesh: Any) -> Optional[Dict[str, Any]]:
    """The supports and loads of a checked body as a sketch task, in mm; None when they do not describe one."""
    lo, hi = np.asarray(mesh.bounds, float)
    size = float((hi - lo).max())
    sup = []
    for z in spec.zones:
        if z.role not in ("anchor", "ground_contact"):
            continue
        c = np.asarray(z.center, float)
        if z.shape == "box":
            half = np.array([z.radius, z.hole_radius if z.hole_radius > 0 else z.radius, 0.5 * z.height])
        elif z.shape == "cylinder":
            half = np.full(3, float(z.radius))
            half["xyz".index(z.axis)] = 0.5 * z.height
        else:
            half = np.full(3, float(z.radius))
        a, b = np.maximum(c - half, lo), np.minimum(c + half, hi)
        if (a > b + 1e-6).any():
            continue
        gap = np.concatenate([np.abs(a - lo), np.abs(hi - b)])                          # the face of the body that this support lies on
        thin = b - a < 0.35 * np.median(b - a) + 1e-9
        order = sorted(range(6), key=lambda q: (not thin[q % 3], gap[q] + (0.0 if q == 2 else 0.01 * size)))
        q = order[0]
        ax, side = q % 3, ("wall_x-", "wall_y-", "floor", "wall_x+", "wall_y+", "ceiling")[q]
        flat = float(a[ax] if q < 3 else b[ax])
        box = [[float(a[k]), float(max(b[k], a[k]))] for k in range(3)]
        box[ax] = [flat, flat]
        sup.append({"name": z.name, "box": box, "kind": "stands" if z.role == "ground_contact" and side == "floor" else "fixed", "on": side})
    surfaces = []
    for s in list(spec.loads.surface_loads) + ([None] if spec.loads.snow_kpa > 0 else []):
        x, y = (s.x_mm, s.y_mm) if s is not None else (None, None)
        x, y = [list(map(float, r)) if r is not None else [float(lo[k]), float(hi[k])] for k, r in enumerate((x, y))]
        x, y = [max(x[0], lo[0]), min(x[1], hi[0])], [max(y[0], lo[1]), min(y[1], hi[1])]
        if x[1] - x[0] < 0.02 * size or y[1] - y[0] < 0.02 * size:
            continue
        near = mesh.triangles_center[(mesh.face_normals[:, 2] > 0.6)]
        inside = near[(near[:, 0] > x[0]) & (near[:, 0] < x[1]) & (near[:, 1] > y[0]) & (near[:, 1] < y[1])]
        if s is not None and s.z_mm is not None:
            inside = inside[(inside[:, 2] >= s.z_mm[0] - 1e-6) & (inside[:, 2] <= s.z_mm[1] + 1e-6)]
        if not len(inside):
            continue
        top = float(np.percentile(inside[:, 2], 50))
        area = (x[1] - x[0]) * (y[1] - y[0]) * 1e-6
        kpa = float(spec.loads.snow_kpa) if s is None else float(s.kpa) if s.kpa is not None else float(s.total_n) / area * 1e-3
        same = next((q for q in surfaces if abs(q["z"] - top) < 0.05 * size and min(q["x"][1], x[1]) - max(q["x"][0], x[0]) > 0.6 * min(q["x"][1] - q["x"][0], x[1] - x[0])
                     and min(q["y"][1], y[1]) - max(q["y"][0], y[0]) > 0.6 * min(q["y"][1] - q["y"][0], y[1] - y[0])), None)
        if same is not None:                                                             # several loads of one face: snow, covering, people
            same["kpa"] += kpa * area / ((same["x"][1] - same["x"][0]) * (same["y"][1] - same["y"][0]) * 1e-6)
        else:
            surfaces.append({"name": getattr(s, "name", None) or "śnieg", "kind": "roof" if s is None else "other", "x": x, "y": y, "z": top, "kpa": kpa, "rounding": 0.3})
    loads = [{"name": z.name, "at": [float(v) for v in z.center], "force_n": [float(v) for v in z.force_vector]} for z in spec.zones if z.role == "load" and float(np.linalg.norm(z.force_vector)) > 1e-6]
    if not sup or not (surfaces or loads) or len(sup) > 24 or len(surfaces) > 8 or len(loads) > 24:                 # leaving some out would change the task
        return None
    return {"name": f"{spec.project_name}: szkic z sił"[:80], "material": spec.material if spec.material in MATERIALS else "gl24h", "supports": sup, "surfaces": surfaces, "loads": loads, "target_safety_factor": spec.optimizer.target_safety_factor}


def differences(mesh: Any, spec: Any, report: Dict[str, Any], check: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The body in the window beside the sketch: numbers first, then what they mean, without a judgement of taste."""
    from biotopo.engine.form_check import form_facts

    own, best = abs(float(mesh.volume)), min(report["variants"], key=lambda v: v["volume_mm3"])
    facts = form_facts(mesh, spec)
    ratio = own / max(best["volume_mm3"], 1e-9)
    pl = [f"Twoja bryła ma {pl_num(f'{ratio:.2g}')} razy objętość szkicu „{best['name']['pl']}”." if ratio >= 1.05 else f"Twoja bryła jest lżejsza od szkicu „{best['name']['pl']}” (× {pl_num(f'{ratio:.2g}')})."]
    en = [f"Your body has {ratio:.2g} times the volume of the sketch “{best['name']['en']}”." if ratio >= 1.05 else f"Your body is lighter than the sketch “{best['name']['en']}” (× {ratio:.2g})."]
    if facts["flat_pct"] is not None:
        pl.append(f"Płaskie ściany poza powierzchniami użytkowymi i podporami: {facts['flat_pct']:.0f}% powierzchni; w szkicu ramiona są krągłe.")
        en.append(f"Flat faces other than used faces and supports: {facts['flat_pct']:.0f}% of the surface; the limbs of the sketch are round.")
    idle = ((check or {}).get("form") or {}).get("idle_pct")
    if idle is not None:
        pl.append(f"Prawie nie pracuje {idle:.0f}% materiału.")
        en.append(f"{idle:.0f}% of the material does almost no work.")
    pl.append("To szkic, nie wyrok: wybierz jego wariant (`biotopo_use_sketch`) albo napisz, dlaczego zostajesz przy swojej formie.")
    en.append("This is a sketch, not a verdict: take one of its variants (`biotopo_use_sketch`) or write why you keep your form.")
    return {"differences": {"volume_ratio": _round(ratio, 3), **facts}, "pl": " ".join(pl), "en": " ".join(en)}

"""What an agent says about its own body: supports, loads, material, in the units and axes of its file.

`BodySetup` is the request of `POST /api/body/import` and of the MCP tool `biotopo_check_body`. `build_spec` turns it
into an ordinary BionicSpec, so that the body goes through exactly the same finished-body check and verdict as a body
grown in BioTop. Unknown fields are refused: a misspelt load must not disappear.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from biotopo.engine.external_body import BodyError, file_transform
from biotopo.materials import MATERIALS
from biotopo.models import BionicSpec, ExternalBody, FormStory, FunctionalZone, LoadSettings, OptimizerSettings

Range = Tuple[float, float]
Vec3 = Tuple[float, float, float]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Region(_Strict):
    """A place on the body, in file units: a box of ranges, or a sphere / cylinder around `center`."""

    name: str = Field(default="", max_length=80)
    box: Optional[Tuple[Range, Range, Range]] = Field(default=None, description="[[x0, x1], [y0, y1], [z0, z1]]")
    center: Optional[Vec3] = None
    radius: Optional[float] = Field(default=None, gt=0.0)
    height: Optional[float] = Field(default=None, gt=0.0, description="With center + radius: a cylinder of this height; without it: a sphere")
    axis: Literal["x", "y", "z"] = "z"

    @model_validator(mode="after")
    def _one_shape(self) -> "Region":
        if self.box is not None:
            if self.center is not None or self.radius is not None or self.height is not None:
                raise ValueError(f"'{self.name}': podaj box albo center + radius, nie oba / give box or center + radius, not both")
            if any(not (math.isfinite(a) and math.isfinite(b) and a <= b) for a, b in self.box):
                raise ValueError(f"'{self.name}': box to trzy zakresy [min, max] / box is three ranges [min, max]")
        elif self.center is None or self.radius is None:
            raise ValueError(f"'{self.name}': brak miejsca: podaj box albo center + radius / no place given: box or center + radius")
        return self


class Support(Region):
    kind: Literal["fixed", "stands"] = Field(default="fixed", description="'fixed' = bolted, founded, glued; 'stands' = only stands on the floor: the check also says whether it may tip over")
    fix: str = Field(default="xyz", pattern=r"^[xyz]{1,3}$", description="Directions held: 'xyz' fixed, 'z' slides in plan, 'yz' slides along x")

    @model_validator(mode="after")
    def _axes_once(self) -> "Support":
        if len(set(self.fix)) != len(self.fix):
            raise ValueError(f"'{self.name}': fix wymienia oś dwa razy / fix names an axis twice")
        return self


class PointLoad(Region):
    force_n: Vec3 = Field(description="Force [N] of the real object along the file axes")


class AreaLoad(_Strict):
    name: str = Field(default="", max_length=80)
    kpa: Optional[float] = Field(default=None, ge=0.0, le=5000.0, description="Pressure per plan area [kPa]")
    total_n: Optional[float] = Field(default=None, ge=0.0, description="Total force [N] spread over the area, instead of kpa")
    x: Optional[Range] = None
    y: Optional[Range] = None
    z: Optional[Range] = Field(default=None, description="Height range of the loaded surface (file axes); None = the highest surface")
    permanent: bool = Field(default=False, description="Paving, finishes, equipment: in every load case with the factor of self weight, adds its mass to vibrations")

    @model_validator(mode="after")
    def _sound(self) -> "AreaLoad":
        if (self.kpa is None) == (self.total_n is None):
            raise ValueError(f"'{self.name}': podaj dokładnie jedno z pól kpa, total_n / give exactly one of kpa, total_n")
        if any(r is not None and not r[0] < r[1] for r in (self.x, self.y, self.z)):
            raise ValueError(f"'{self.name}': zakres to [mniejsza, większa] / a range is [smaller, larger]")
        return self


_CASE_KEYS = {"name", "pattern", "factor", "self_weight", "wind_factor", "temperature_factor", "split", "radius", "x", "y", "P", "push_n", "reverse"}


class Element(_Strict):
    """One element of the body in the exploded view: found by a point in or near its middle."""

    at: Vec3 = Field(description="Point near the middle of the element, file units")
    name: str = Field(default="", max_length=60)
    move: Optional[Vec3] = Field(default=None, description="Way and distance it moves when fully exploded, file units; None = the program spreads elements along the longest axis, layers apart")


class BodySetup(_Strict):
    units: Literal["mm", "cm", "m", "in"] = Field(description="Units of the file. Never guessed.")
    scale: float = Field(default=1.0, gt=0.0, description="Real size / size in the file")
    up_axis: Literal["z", "y"] = "z"
    expected_size: Optional[Vec3] = Field(default=None, description="Size of the body along x, y, z in file units; a difference over 2% stops the check")
    repair: List[Literal["union", "fill_holes", "fix_normals"]] = Field(default_factory=list, description="Only these repairs may be made; each one is reported")
    name: str = Field(default="Bryla_agenta", max_length=80)
    description: str = Field(default="", max_length=2000)
    story: Optional[FormStory] = Field(default=None, description="Shown on the screen as 'Where this form comes from': principle from nature, load path, chosen strategy")
    elements: List[Element] = Field(default_factory=list, max_length=60, description="Names and moves of elements (of `parts`, or of the pieces of the body) for the exploded view")
    origin: Literal["agent", "person"] = Field(default="agent", description="'person' = imported by hand on the screen; only the label depends on it")
    made_by: str = Field(default="", max_length=80, description="Who built the body, e.g. 'Claude', 'my OpenSCAD script'")
    material: str = Field(description="Id from the BioTop material list")
    supports: List[Support] = Field(default_factory=list, max_length=64)
    loads: List[PointLoad] = Field(default_factory=list, max_length=64)
    surface_loads: List[AreaLoad] = Field(default_factory=list, max_length=64)
    load_cases: List[Union[str, Dict[str, Any]]] = Field(default_factory=list, max_length=32, description="Where the loads act. A name: 'full' everywhere, 'half_x-' / 'half_x+' only where x is below / above the middle, 'half_y-' / 'side_y+' the same across. "
                                                              "Or {pattern, name, factor, self_weight (1 or 0), split (the border instead of the middle)}. One force: {pattern: 'point', x, y, P (newtons, downward), radius}. "
                                                              "All loads and a push from the side: {pattern: 'push_x+' | 'push_x-' | 'push_y+' | 'push_y-', push_n}. A load the other way: {pattern: 'full', reverse: name of the load}. Places in file units, axes after Z is turned up")
    include_self_weight: bool = True
    gravity_g: float = Field(default=1.0, ge=0.0, le=20.0)
    gravity_scales_live_load: bool = Field(default=False, description="True = the forces in `loads` are weights and follow gravity_g; False = newtons as written")
    dynamic_factor: float = Field(default=1.0, ge=0.1, le=20.0)
    snow_kpa: float = Field(default=0.0, ge=0.0, le=10.0)
    wind_kpa: float = Field(default=0.0, ge=0.0, le=5.0)
    wind_dir_deg: float = 0.0
    temperature_uniform_k: float = 0.0
    target_safety_factor: float = Field(default=2.0, ge=1.0, le=20.0)


def _box_mm(m3: np.ndarray, box: Any) -> Tuple[np.ndarray, np.ndarray]:
    pts = np.array([[box[0][i], box[1][j], box[2][k]] for i in (0, 1) for j in (0, 1) for k in (0, 1)], dtype=float) @ m3.T
    return pts.min(0), pts.max(0)


def _zone(m3: np.ndarray, k: float, r: Region, role: str, name: str, **extra: Any) -> FunctionalZone:
    if r.box is not None:
        lo, hi = _box_mm(m3, r.box)
        half = np.maximum(0.5 * (hi - lo), 0.25)                                  # a zone needs some size; the check keeps line supports narrow
        return FunctionalZone(name=name, role=role, shape="box", center=tuple(0.5 * (lo + hi)), radius=float(half[0]), hole_radius=float(half[1]),
                              height=float(2.0 * half[2]), **extra)
    c = tuple(np.asarray(r.center, float) @ m3.T)
    if r.height is None:
        return FunctionalZone(name=name, role=role, shape="sphere", center=c, radius=r.radius * k, **extra)
    direction = m3 @ np.eye(3)["xyz".index(r.axis)]
    return FunctionalZone(name=name, role=role, shape="cylinder", center=c, radius=r.radius * k, height=r.height * k,
                          axis="xyz"[int(np.argmax(np.abs(direction)))], **extra)


def build_spec(setup: BodySetup, info: Dict[str, Any]) -> BionicSpec:
    """BionicSpec of the imported body: same coordinates as the file, only in millimetres with Z up."""
    if setup.material not in MATERIALS:
        raise BodyError(f"Nieznany materiał „{setup.material}”. Dostępne: {', '.join(MATERIALS)}.", f"Unknown material “{setup.material}”. Available: {', '.join(MATERIALS)}.")
    m3 = file_transform(setup.units, setup.scale, setup.up_axis)
    k = float(np.linalg.norm(m3[:, 0]))
    turn = m3 / k
    zones: List[FunctionalZone] = []
    used: set = set()

    def name_of(given: str, base: str) -> str:
        n, i = given.strip() or base, 2
        while n in used:
            n, i = f"{given.strip() or base} {i}", i + 1
        used.add(n)
        return n

    for s in setup.supports:
        axes = "".join(sorted({"xyz"[int(np.argmax(np.abs(turn @ np.eye(3)["xyz".index(a)])))] for a in s.fix}))
        zones.append(_zone(m3, k, s, "ground_contact" if s.kind == "stands" else "anchor", name_of(s.name, "podpora"), fixed_dofs=axes))
    for ld in setup.loads:
        zones.append(_zone(m3, k, ld, "load", name_of(ld.name, "sila"), force_vector=tuple(turn @ np.asarray(ld.force_n, float)), add_solid_boss=False))
    surface = []
    for a in setup.surface_loads:
        far = 1e9
        full = [r if r is not None else (-far, far) for r in (a.x, a.y, a.z)]
        lo, hi = _box_mm(m3, full)
        rng = [None if hi[i] - lo[i] > far * k else (float(lo[i]), float(hi[i])) for i in range(3)]
        surface.append({"name": name_of(a.name, "obciazenie_powierzchni"), "kpa": a.kpa, "total_n": a.total_n, "x_mm": rng[0], "y_mm": rng[1], "z_mm": rng[2],
                        "permanent": a.permanent})
    cases = []
    for c in setup.load_cases:
        c = {"pattern": c} if isinstance(c, str) else dict(c)
        odd = sorted(set(c) - _CASE_KEYS)
        if odd:
            raise BodyError(f"load_cases: nieznane pola {', '.join(map(str, odd))}. Dostępne: {', '.join(sorted(_CASE_KEYS))}.",
                            f"load_cases: unknown fields {', '.join(map(str, odd))}. Available: {', '.join(sorted(_CASE_KEYS))}.")
        if str(c.get("pattern")) == "point" and not all(isinstance(c.get(q), (int, float)) for q in "xyP"):
            raise BodyError("load_cases: siła skupiona wymaga liczb x, y i P.", "load_cases: a point load needs the numbers x, y and P.")
        for src, dst in (("split", "split_mm"), ("radius", "radius_mm")):
            if src in c:
                c[dst] = float(c.pop(src)) * k
        if "x" in c and "y" in c:
            if setup.up_axis != "z":
                raise BodyError("Siła skupiona w load_cases działa tylko przy up_axis = z.", "A point load in load_cases works only with up_axis = z.")
            c["x"], c["y"] = float(c["x"]) * k, float(c["y"]) * k
        cases.append(c)
    lo, hi = np.asarray(info["bounds_mm"][0], float), np.asarray(info["bounds_mm"][1], float)
    return BionicSpec(
        project_name=setup.name.strip() or "Bryla_agenta", description=setup.description, bounding_box_mm=tuple(float(max(v, 0.01)) for v in hi - lo),
        bounding_box_center_mm=tuple(float(v) for v in 0.5 * (lo + hi)), zones=zones, strokes=[], material=setup.material, print_material=setup.material,
        loads=LoadSettings(gravity_g=setup.gravity_g, gravity_scales_live_load=setup.gravity_scales_live_load, dynamic_factor=setup.dynamic_factor, include_self_weight=setup.include_self_weight, snow_kpa=setup.snow_kpa,
                           wind_kpa=setup.wind_kpa, wind_dir_deg=setup.wind_dir_deg, temperature_uniform_k=setup.temperature_uniform_k, load_cases=cases, surface_loads=surface),
        optimizer=OptimizerSettings(target_safety_factor=setup.target_safety_factor),
        external_body=ExternalBody(body_id=info["body_id"], file_name=info["file_name"], made_by=setup.made_by, origin=setup.origin, units=setup.units, scale=setup.scale, up_axis=setup.up_axis,
                                   faces=info["faces"], pieces=info["pieces"], volume_mm3=info["volume_mm3"], story=setup.story,
                                   elements=[{"name": e.name, "at_mm": [float(v) for v in np.asarray(e.at, float) @ m3.T],
                                              "move_mm": None if e.move is None else [float(v) for v in np.asarray(e.move, float) @ m3.T]} for e in setup.elements], operations=info["operations"], problems=info["problems"], notices=info["notices"]),
    )


def to_file_units(ext: ExternalBody, point_mm: Any) -> List[float]:
    """Program coordinates (mm, Z up) back to the coordinates of the agent's file."""
    m3 = file_transform(ext.units, ext.scale, ext.up_axis)
    return [float(f"{v:.7g}") for v in np.linalg.solve(m3, np.asarray(point_mm, float))]


def places_in_file(ext: ExternalBody, fc: Dict[str, Any]) -> Dict[str, Any]:
    """Weakest spot, largest deflection and tension peak of a finished check in the coordinates of the agent's file."""
    out: Dict[str, Any] = {"units": ext.units}
    for key, val in (("weakest_spot", fc.get("hotspot_mm")), ("largest_deflection", (fc.get("deflection") or {}).get("point_mm")),
                     ("largest_tension", (fc.get("tension") or {}).get("at_mm"))):
        if val is not None:
            out[key] = to_file_units(ext, val)
    return out

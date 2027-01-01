"""Data models and nature-inspired presets for BioTopo Studio.

Units in the spec: geometry in *model* millimetres. `loads.model_scale` converts the model
to real size (e.g. 50 => model 1:50) - gravity effects scale with real size, so a 1:50 house
model is analysed as a real house.
"""

from __future__ import annotations
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple, Union
from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator


# shape == 'polygon': which world coordinates the two polygon numbers mean, and the extrusion direction, per `axis`
POLYGON_AXES: Dict[str, Tuple[int, int, int]] = {"x": (1, 2, 0), "y": (0, 2, 1), "z": (0, 1, 2)}


def polygon_zone_bounds(zone: "FunctionalZone") -> List[Tuple[float, float]]:
    """World (min, max) per axis of a polygon zone."""
    ia, ib, ic = POLYGON_AXES[zone.axis]
    out: List[Tuple[float, float]] = [(0.0, 0.0)] * 3
    for i, k in ((ia, 0), (ib, 1)):
        vals = [float(p[k]) for p in zone.polygon_xy or ()]
        out[i] = (min(vals), max(vals))
    out[ic] = (float(zone.center[ic]) - 0.5 * float(zone.height), float(zone.center[ic]) + 0.5 * float(zone.height))
    return out


class FunctionalZone(BaseModel):
    """Mechanical, structural body, or architectural functional zone."""

    name: str = Field(default="zone_1")
    role: Literal["anchor", "ground_contact", "load", "keep_out", "room_cavity", "opening", "solid_body", "membrane"] = Field(
        default="anchor",
        description=(
            "anchor = fixed support, ground_contact = floor/ground support pad distributing load onto the ground, "
            "load = force application pad, keep_out = void (no material), "
            "solid_body = structural mass block/dome/shell volume, "
            "room_cavity = interior room (architecture), opening = door/window cut through the shell, "
            "membrane = target zone for capillary meniscus membranes in dip_membrane_bridge coating (D10)"
        ),
    )
    shape: Literal["cylinder", "sphere", "box", "dome", "ellipsoid", "polygon"] = Field(default="cylinder")
    polygon_xy: Optional[List[Tuple[float, float]]] = Field(
        default=None,
        description=(
            "Polygon vertices in absolute mm, extruded over `height` along `axis` when shape == 'polygon': "
            "[(x, y), ...] for axis 'z' (default), [(x, z), ...] for 'y', [(y, z), ...] for 'x'"
        ),
    )
    center: Tuple[float, float, float] = Field(default=(0.0, 0.0, 0.0))
    radius: float = Field(default=8.0, gt=0.0, description="Outer radius / half-width X [mm]")
    hole_radius: float = Field(default=0.0, ge=0.0, description="Bolt hole radius (or Y half-axis for box/dome/ellipsoid) [mm]")
    height: float = Field(default=10.0, gt=0.0, description="Height along the axis [mm]")
    axis: Literal["x", "y", "z"] = Field(default="z")
    rounded_mm: float = Field(default=0.0, ge=0.0, le=2000.0, description="Optional edge rounding radius for box [mm]")
    force_vector: Tuple[float, float, float] = Field(
        default=(0.0, 0.0, -100.0), description="Force [N] for role == 'load' (real-world value)"
    )
    add_solid_boss: Optional[bool] = Field(
        default=None,
        description="Whether a zone adds a solid boss block (None = legacy auto; False = surface load only without protruding boss). "
            "For an anchor: False = held at the body as it is, without a pad of its own",
    )
    preserve_exact_thickness: bool = Field(
        default=False,
        description="For role == 'solid_body': preserve exact specified thickness without organic inflation or smoothing",
    )
    fixed_dofs: Optional[str] = Field(
        default=None,
        description=(
            "For role in ('anchor', 'ground_contact'): constrained translation axes subset of 'xyz' "
            "(e.g. 'z', 'yz', 'xz', 'xyz'; None = full 'xyz' fixity)."
        ),
    )

    @field_validator("fixed_dofs", mode="before")
    @classmethod
    def _normalize_fixed_dofs(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if isinstance(v, str):
            raw = v.strip().lower()
            if not raw:
                return None
            chars = list(raw)
        elif isinstance(v, (list, tuple, set)):
            chars = [str(item).strip().lower() for item in v if str(item).strip()]
            if not chars:
                return None
        else:
            raise ValueError("fixed_dofs musi być ciągiem osi z zestawu {'x', 'y', 'z'} (np. 'z', 'yz', 'xyz').")
        bad = [c for c in chars if c not in ("x", "y", "z")]
        if bad:
            raise ValueError(f"Nieprawidłowe osie w fixed_dofs: {bad}; dozwolone są tylko 'x', 'y', 'z'.")
        canon = "".join(ax for ax in ("x", "y", "z") if ax in chars)
        return canon or None

    @field_validator("center", "force_vector")
    @classmethod
    def _check_finite_vec3(cls, v: Tuple[float, float, float]) -> Tuple[float, float, float]:
        if not all(math.isfinite(float(x)) for x in v):
            raise ValueError("Współrzędne i wektor siły muszą być skończonymi liczbami rzeczywistymi.")
        return v

    @field_validator("radius", "hole_radius", "height", "rounded_mm")
    @classmethod
    def _check_finite_scalar(cls, v: float) -> float:
        if not math.isfinite(float(v)):
            raise ValueError("Wymiar strefy musi być skończoną liczbą rzeczywistą.")
        return v

    @field_validator("role", mode="before")
    @classmethod
    def _alias_role(cls, v: str) -> str:
        aliases = {
            "body": "solid_body",
            "solid": "solid_body",
            "mass": "solid_body",
            "void": "keep_out",
            "cutout": "keep_out",
            "cavity": "room_cavity",
            "fixed_support": "anchor",
            "fixed": "anchor",
            "support": "anchor",
            "ground": "ground_contact",
            "floor": "ground_contact",
            "floor_contact": "ground_contact",
            "foot": "ground_contact",
            "foot_pad": "ground_contact",
            "podloze": "ground_contact",
            "podłoże": "ground_contact",
            "stopa": "ground_contact",
            "styk": "ground_contact",
            "styk_z_podlozem": "ground_contact",
            "load_application": "load",
            "force": "load",
            "blona": "membrane",
            "błona": "membrane",
            "dragonfly_membrane": "membrane",
        }
        return aliases.get(str(v).lower().strip(), v) if isinstance(v, str) else v

    @field_validator("shape", mode="before")
    @classmethod
    def _alias_shape(cls, v: str) -> str:
        aliases = {"cube": "box", "rect": "box", "block": "box", "capsule": "cylinder", "tube": "cylinder"}
        return aliases.get(str(v).lower().strip(), v) if isinstance(v, str) else v


class OrganicStroke(BaseModel):
    """Smooth parametric 3D organic limb, spine, lofted plate, oriented ring, shell, wall, or cutout."""

    name: str = Field(default="limb_1")
    kind: Literal["spine", "ring", "cutout", "plate", "shell", "wall"] = Field(
        default="spine",
        description=(
            "spine = smooth tapered curve/branch; ring = torus loop (points[0]=center, optional points[1]=normal vector); "
            "plate = flat/beveled wide loft ribbon along polyline, reaching half its thickness beyond the first and the last point (length = distance of the points + thickness); shell = heightfield funicular shell; "
            "wall = planar panel with polygon/mask openings; cutout = smooth subtraction"
        ),
    )
    points: List[Tuple[float, float, float]] = Field(
        default_factory=lambda: [(-30.0, 0.0, 0.0), (0.0, 0.0, 5.0), (30.0, 0.0, 0.0)],
        min_length=0,
        description="2 to 8 control points [mm] defining the organic path (or center [+ normal vector] for ring; optional for shell/wall)",
    )
    radius_start: float = Field(default=5.0, ge=0.5, le=5000.0, description="Radius / half-width at start (or major radius for ring)")
    radius_end: float = Field(default=3.5, ge=0.4, le=5000.0, description="Radius / half-width at end (or tube radius for ring)")
    flatten_z: float = Field(default=1.0, ge=0.04, le=5.0, description="<1.0 flattens Z thickness (handles, blades, panels)")
    flatten_y: float = Field(default=1.0, ge=0.04, le=25.0, description="<1.0 flattens Y; up to 25.0 for wide architectural plates/webs")
    flat_top: bool = Field(
        default=False,
        description="For kind == 'plate': clamp upper surface to an exact flat plane without capsule waviness or rib blend bulge",
    )
    surface_pressure_kpa: float = Field(
        default=0.0,
        ge=0.0,
        le=5000.0,
        description="Distributed surface pressure [kPa] of the real object on a plate stroke: force = pressure x plan area; overlapping plates load a spot once, with the larger pressure",
    )
    group: Optional[str] = Field(
        default=None,
        description="Optional stroke group name: hard union within the same group, _smin only between groups",
    )
    applies_to: Optional[List[str]] = Field(
        default=None,
        description="For kind == 'cutout': list of stroke names or group names to cut (None = cut all)",
    )
    width_start: Optional[float] = Field(
        default=None, gt=0.0, le=10000.0, description="Explicit total cross-section width at start [mm] (decouples from thickness)"
    )
    width_end: Optional[float] = Field(
        default=None, gt=0.0, le=10000.0, description="Explicit total cross-section width at end [mm] (decouples from thickness)"
    )
    thickness_start: Optional[float] = Field(
        default=None, gt=0.0, le=5000.0, description="Explicit total thickness at start [mm] (decouples from width)"
    )
    thickness_end: Optional[float] = Field(
        default=None, gt=0.0, le=5000.0, description="Explicit total thickness at end [mm] (decouples from width)"
    )
    corner_mm: Optional[float] = Field(
        default=None, ge=0.0, le=5000.0,
        description="For kind == 'plate': radius [mm] of the corners at both ends, seen from above the plate; None or 0 = cut straight like a board, half the width = a round end. The ends lie half the thickness beyond the first and the last point: a board 800 mm long and 18 mm thick has its points at -391 and 391",
    )
    edge_curl_mm: Optional[float] = Field(
        default=None, ge=-500.0, le=500.0,
        description="For kind == 'plate' with an explicit width and thickness: how far its edge turns softly out of the plane [mm], towards `plane_normal` (upwards without it) when positive, the other way when negative; None or 0 = a flat edge. For a seat or a back the edge turns away from the person, by 3 to 4% of the width",
    )
    plane_normal: Optional[Tuple[float, float, float]] = Field(
        default=None,
        description="Optional thickness normal vector [nx, ny, nz] for plates/veins in arbitrary 3D planes",
    )
    shell_data: Optional[Dict[str, Any]] = Field(
        default=None,
        description="For kind == 'shell': {grid: {x0_mm, y0_mm, h_mm, nx, ny}, z_mid_mm, thickness_mm, openings}",
    )
    wall_data: Optional[Dict[str, Any]] = Field(
        default=None,
        description="For kind == 'wall': {origin_mm, u, v, n, thickness_mm, outline_uv_mm, openings_uv_mm, mask, cell_mm, uv_min_mm, corner_radius_mm}",
    )
    mode_hint: Optional[
        Literal[
            "solid_shell",
            "openwork_lattice",
            "skeletal_truss",
            "exoskeleton_ribs",
            "double_skin",
            "hyper_spatial",
            "graded_cellular",
            "geodesic_diagrid",
            "ribbed_monocoque",
            "tension_membrane",
        ]
    ] = Field(
        default=None,
        description=(
            "Optional local structural form override for this stroke zone "
            "(e.g. 'solid_shell' for seat/pad, 'geodesic_diagrid' for backrest, 'skeletal_truss' for legs)."
        ),
    )

    @field_validator("mode_hint", mode="before")
    @classmethod
    def _alias_mode_hint(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, str):
            key = v.lower().strip()
            if not key or key in ("none", "null", "auto", "auto_supreme", "hybrid_mix", "default"):
                return None
            mapped = _CONSTRUCTION_MODE_ALIASES.get(key, key)
            if mapped in ("auto_supreme", "hybrid_mix"):
                return None
            return mapped
        return v

    @model_validator(mode="after")
    def _validate_stroke_points(self) -> "OrganicStroke":
        for pt in self.points:
            if not all(math.isfinite(float(c)) for c in pt):
                raise ValueError("Punkty krzywej OrganicStroke muszą mieć skończone współrzędne.")
        if self.kind in ("spine", "plate", "cutout") and len(self.points) < 2:
            raise ValueError(f"Krzywa '{self.name}' (kind={self.kind}) wymaga co najmniej 2 punktów kontrolnych.")
        if self.kind == "ring" and len(self.points) < 1:
            raise ValueError(f"Krzywa '{self.name}' (kind=ring) wymaga co najmniej 1 punktu środka.")
        if self.kind == "shell" and not self.shell_data:
            raise ValueError(f"Prymityw '{self.name}' (kind=shell) wymaga pola shell_data.")
        if self.kind == "wall" and not self.wall_data:
            raise ValueError(f"Prymityw '{self.name}' (kind=wall) wymaga pola wall_data.")
        return self


class LoadCase(BaseModel):
    """Single mechanical/thermal load case definition for final_check envelope analysis."""

    name: str = Field(default="", description="Optional label for the load case")
    pattern: str = Field(
        default="full",
        description="Pattern: 'full', 'half_x-', 'half_x+', 'half_y-', 'side_y+', 'point', 'thermal', 'wind+', 'wind-', 'push_x+', 'push_x-', 'push_y+', 'push_y-' (all loads and a sideways push of push_n newtons where they act). 'point' = only the force P down at (x, y): zones, loaded plates and snow do NOT act in this case (own weight does); to have both, give a small load zone and a 'full' case",
    )
    factor: float = Field(default=1.0, description="Multiplier for mechanical loads in this case")
    self_weight: Optional[float] = Field(
        default=None,
        ge=0.0,
        description="Optional self-weight multiplier for this load case (None = default 1.0 when self-weight is enabled)",
    )
    wind_factor: float = Field(
        default=1.0,
        description="Multiplier for wind loads in wind+/wind- load cases",
    )
    temperature_factor: Optional[float] = Field(
        default=None,
        description="Optional multiplier for thermal delta-T in this case",
    )
    split_mm: Optional[float] = Field(
        default=None,
        description="Optional split coordinate [mm] for half/side patterns",
    )
    radius_mm: float = Field(default=0.0, ge=0.0, description="Influence radius [mm] for point load pattern")
    x: Optional[float] = Field(default=None, description="Point load X coordinate [mm] when pattern='point'")
    y: Optional[float] = Field(default=None, description="Point load Y coordinate [mm] when pattern='point'")
    P: Optional[float] = Field(default=None, description="Point load magnitude [N] when pattern='point'")
    push_n: Optional[float] = Field(default=None, ge=0.0, description="Sideways force [N] of the patterns push_x+ ... push_y-, spread like the other loads")
    zones: List[str] = Field(default_factory=list, description="Names of the load zones that act in this case; empty = all of them (e.g. a back is pushed only while somebody sits)")
    reverse: Optional[str] = Field(default=None, description="Name of a load zone whose force acts the opposite way in this case (pulling instead of pushing)")


class SurfaceLoad(BaseModel):
    """Vertical load spread over the top of the finished body inside a box; used by final_check only.

    Every (x, y) column carries it once, on its highest surface within the z range. Give either `kpa` or `total_n`.
    """

    name: str = Field(default="surface_load")
    kpa: Optional[float] = Field(default=None, ge=0.0, le=5000.0, description="Pressure of the real object [kPa], per plan area")
    total_n: Optional[float] = Field(default=None, ge=0.0, description="Total force [N] spread evenly over the loaded plan area (instead of kpa)")
    x_mm: Optional[Tuple[float, float]] = Field(default=None, description="X range [min, max] in body coordinates; None = whole body")
    y_mm: Optional[Tuple[float, float]] = Field(default=None, description="Y range [min, max]; None = whole body")
    z_mm: Optional[Tuple[float, float]] = Field(default=None, description="Z range of the loaded surface; None = any height")
    permanent: bool = Field(
        default=False,
        description="True = finishes, paving, equipment: acts in every load case like self weight and adds its mass to the vibration check",
    )

    @model_validator(mode="after")
    def _check(self) -> "SurfaceLoad":
        if (self.kpa is None) == (self.total_n is None):
            raise ValueError(f"surface_loads '{self.name}': podaj dokładnie jedno z pól kpa, total_n.")
        if not all(math.isfinite(float(v)) for v in (self.kpa, self.total_n) if v is not None):
            raise ValueError(f"surface_loads '{self.name}': wartość musi być skończona.")
        for key in ("x_mm", "y_mm", "z_mm"):
            r = getattr(self, key)
            if r is not None and not (math.isfinite(r[0]) and math.isfinite(r[1]) and r[0] < r[1]):
                raise ValueError(f"surface_loads '{self.name}': {key} musi być zakresem [min, max].")
        return self


class Words(BaseModel):
    """The same short text in both languages of the program."""

    pl: str = Field(default="", max_length=300)
    en: str = Field(default="", max_length=300)


class PlannedForce(BaseModel):
    """One force as people talk about it, e.g. "Books: 40 kg". The check counts the zones, plates and cases; this row says which of them carry it."""

    id: str = Field(default="", max_length=12)
    label: Words = Field(default_factory=Words)
    value: float = Field(default=0.0, ge=0.0, le=1.0e9, description="Working value, without a safety factor")
    unit: Literal["kg", "kg/m2", "N", "kPa"] = "kg"
    direction: Literal["down", "up", "side", "any_side"] = Field(default="down", description="any_side = a push checked from all sides, as load cases")
    times: int = Field(default=1, ge=1, le=100, description="How many equal ones, e.g. 4 coats; `value` is one of them")
    both: bool = Field(default=False, description="Also the opposite way (pushing and pulling)")
    instead: bool = Field(default=False, description="Never acts together with the other weights, e.g. the same person on the edge of the seat")
    why: Words = Field(default_factory=Words, description="One sentence: where the value comes from")
    source: Literal["described", "assumed", "user"] = Field(default="assumed", description="A number of the description or of the user is kept exactly; an assumption is only a hint")
    on: bool = True
    area_m2: Optional[float] = Field(default=None, gt=0.0, le=1.0e6, description="For kg/m2: the surface it lies on, so that people see the whole weight")
    carried_by: List[str] = Field(default_factory=list, max_length=64, description="Names of load zones, loaded plates or surface_loads, or 'snow_kpa' / 'wind_kpa'. A push from any side stays []: four load cases push_x+, push_x-, push_y+, push_y- with push_n carry it. The check compares the size: clearly less than value x times stops the verdict")

    @field_validator("label", "why", mode="before")
    @classmethod
    def _plain_text(cls, v: Any) -> Any:
        return {"pl": v[:300], "en": v[:300]} if isinstance(v, str) else v


class LoadSettings(BaseModel):
    """Physical environment: gravity, environmental loads, scale."""

    gravity_g: float = Field(default=1.0, ge=0.0, le=20.0, description="Gravity in multiples of 9.81 m/s^2")
    gravity_dir: Tuple[float, float, float] = Field(default=(0.0, 0.0, -1.0))
    dynamic_factor: float = Field(
        default=1.0, ge=0.1, le=20.0, description="Multiplier for gravity + point loads (impact, acceleration)"
    )
    snow_kpa: float = Field(default=0.0, ge=0.0, le=10.0, description="Snow / roof load [kPa] (architecture)")
    wind_kpa: float = Field(default=0.0, ge=0.0, le=5.0, description="Wind pressure [kPa]; the final check blows from four sides: along wind_dir_deg and at a right angle, both ways")
    wind_dir_deg: float = Field(default=0.0, description="Wind azimuth in XY plane [deg]")
    load_combination: Literal["simultaneous", "separate"] = Field(
        default="simultaneous",
        description="simultaneous = all point loads act together; separate = each one is its own load case",
    )
    primary_load_mode: Literal["auto", "custom"] = Field(
        default="auto",
        description="auto = AI/preset load vectors determine direction; custom = orient primary load along primary_load_dir",
    )
    primary_load_dir: Tuple[float, float, float] = Field(
        default=(0.0, 0.0, -1.0),
        description="Primary load direction vector [dx, dy, dz] used when primary_load_mode == 'custom'",
    )
    model_scale: float = Field(default=1.0, ge=1.0, le=500.0, description="Real size / model size")
    include_self_weight: bool = Field(
        default=True,
        description="Uwzględnij ciężar własny konstrukcji w polu grawitacji",
    )
    self_weight_factor: float = Field(
        default=1.0,
        ge=0.0,
        le=500.0,
        description="Mnożnik ciężaru własnego (np. skala rzeczywista / współczynnik masy własnej)",
    )
    live_load_mass_kg: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=5000.0,
        description="Masa użytkowa / ciężar człowieka lub ładunku [kg] (None = wylicz automatycznie z przyłożonych sił)",
    )
    gravity_scales_live_load: bool = Field(
        default=True,
        description="Skaluj ciężar użytkowy (siły grawitacyjne) proporcjonalnie do gravity_g",
    )
    temperature_uniform_k: float = Field(
        default=0.0,
        description="Uniform temperature change ΔT [K] for thermal pre-strain in final_check",
    )
    floor_friction: float = Field(
        default=0.3, ge=0.05, le=1.0,
        description="Friction between the feet and the floor for things that only stand: 0.3 = plastic or wood on a smooth floor, about 0.5 = rubber pads glued under the feet",
    )
    founded: bool = Field(
        default=False,
        description="The user says that the feet of this building are anchored in a foundation: it does not stand loose, and the check tells the moment and the forces the foundation has to take. Only the user may set it, not an AI",
    )
    load_cases: List[LoadCase] = Field(
        default_factory=list,
        description="Optional load case definitions for final_check envelope analysis",
    )
    surface_loads: List[SurfaceLoad] = Field(
        default_factory=list,
        max_length=64,
        description="Area loads on top of the finished body for final_check: people, snow drifts, and with permanent=true paving or equipment",
    )
    forces: List[PlannedForce] = Field(
        default_factory=list,
        max_length=24,
        description="The forces in plain words, as the window lists them: {id, label, value, unit, source, carried_by}. A note beside the loads: it adds no load by itself",
    )

    carries_nothing: bool = Field(
        default=False,
        description="The thing carries nothing but itself (a vase, a sculpture): without any load the check computes its own weight and says so. Leave false when you only do not know the loads",
    )

    @field_validator("forces", mode="before")
    @classmethod
    def _readable_forces(cls, v: Any) -> Any:
        """The list is a note: an entry that cannot be read must not cost the whole project."""
        rows = []
        for row in v if isinstance(v, (list, tuple)) else []:
            try:
                rows.append(row if isinstance(row, PlannedForce) else PlannedForce.model_validate(row))
            except ValueError:
                continue
        return rows[:24]


class OptimizerSettings(BaseModel):
    method: Literal["simp", "stress_constrained", "bone_remodeling", "sko_tree", "auto_supreme", "hybrid_mix", "force_form"] = Field(
        default="simp",
        description=(
            "simp = classic compliance minimisation (OC); "
            "stress_constrained = Von Mises stress-driven SIMP targeting target_safety_factor; "
            "bone_remodeling = Huiskes strain-energy remodeling with lazy zone (Wolff's law); "
            "sko_tree = Mattheck Soft Kill Option, imitates bone remodelling: material that hardly works disappears; "
            "auto_supreme = adaptive fusion of all 4 biological/FEM optimization laws; "
            "hybrid_mix = custom weighted blend of checked methods_mix; "
            "force_form = form from forces for a solid part in a box: every force on its own and the worst one leads, `filter_radius_mm` = smallest thickness "
            "kept during the optimisation, volume = volume_fraction of the bounding box, the body follows the found density without bars of its own"
        ),
    )
    methods_mix: List[str] = Field(
        default_factory=list,
        description="Optional list of checked FEM optimization methods to blend (e.g. ['stress_constrained', 'bone_remodeling', 'sko_tree'])",
    )
    max_iterations: int = Field(default=45, ge=10, le=200)
    penal: float = Field(default=3.0, ge=1.0, le=5.0)
    filter_radius_mm: Optional[float] = Field(
        default=None, description="Min member size [model mm]; None = auto from material + grid"
    )
    rib_side: Literal["outside", "inside"] = Field(
        default="outside", description="Architecture: ribs outside (exoskeleton) or inside (Nervi / Victoria leaf)"
    )
    target_safety_factor: float = Field(default=2.0, ge=1.0, le=10.0)
    stress_limit_mpa: Optional[float] = Field(
        default=None, ge=0.5, le=2000.0, description="Optional explicit Von Mises stress ceiling [MPa]"
    )
    perturbation_strength: float = Field(
        default=0.15,
        ge=0.0,
        le=1.0,
        description="Siła zakłóceń eksploracyjnych we wczesnych iteracjach MES (0 = deterministyczny start, 0.15 = wyżarzanie SGLD łamiące symetrię i lokalne minima).",
    )
    perturbation_warmup_ratio: float = Field(
        default=0.35,
        ge=0.10,
        le=0.75,
        description="Ułamek początkowych iteracji objętych kosinusowym wyżarzaniem zakłóceń do 0.",
    )
    spatial_dropout_rate: float = Field(
        default=0.10,
        ge=0.0,
        le=0.45,
        description="Chwilowe wygaszanie losowych podobszarów (Spatial Dropout) we wczesnych iteracjach, wymuszające alternatywne ścieżki sił.",
    )
    random_seed: int = Field(
        default=42,
        ge=0,
        le=999999,
        description="Ziarno losowe zapewniające 100% powtarzalności eksploracji i GA.",
    )
    genetic_enabled: bool = Field(
        default=False,
        description="Włącz wielopokoleniowy Algorytm Genetyczny (selekcja, krzyżowanie genów i pól 3D, mutacja).",
    )
    ga_population_size: int = Field(default=6, ge=4, le=16, description="Liczba osobników w pokoleniu GA.")
    ga_generations: int = Field(default=3, ge=1, le=10, description="Liczba pokoleń ewolucji GA.")
    ga_mutation_rate: float = Field(
        default=0.25, ge=0.05, le=0.80, description="Współczynnik mutacji genów i pola gęstości."
    )
    final_check: Literal["off", "auto"] = Field(
        default="off",
        description=(
            "Final-body check (voxel FEM on the finished mesh, incl. internal core): 'auto' runs it after every "
            "mesh build (+2-120 s), 'off' only on demand via POST /api/final_check. The program sets it: the value in a "
            "project written by an AI is ignored, the choice of the user counts, and without one the body is checked."
        ),
    )
    final_check_by_user: bool = Field(
        default=False,
        description="True when the user chose `final_check` (POST /api/final_check/config). Set by the program, ignored in a project from an AI.",
    )
    final_check_solver: Literal["auto", "mg", "amg", "direct"] = Field(
        default="auto",
        description=(
            "Linear solver for final_check voxel FEM (independent of compute engine): 'auto' (default: Voxel-MG "
            "above ~45k free DOF, sparse direct/amg below or on fallback), 'mg' (always try Voxel-MG), 'amg' "
            "(force classic pyamg AMG-CG), or 'direct' (force SuperLU)."
        ),
    )
    final_check_threads: Union[int, Literal["auto"]] = Field(
        default="auto",
        description=(
            "Thread count for Voxel-MG in final_check: 'auto' (all cores but one; the numbers do not depend on it) "
            "or a positive integer."
        ),
    )
    sf_source: Literal["coarse", "final_body"] = Field(
        default="coarse",
        description=(
            "Which safety factor drives Stage 3 reports, strength_target_met, /api/final_check, /api/ai/critique "
            "and run_iterative_design: 'coarse' = optimiser grid (fast, optimistic on thin members/cores), "
            "'final_body' = final-body check (forces final_check)."
        ),
    )
    symmetry: List[Literal["x", "y", "z"]] = Field(
        default_factory=list,
        description="Optional mirror symmetry axes enforced on density/sensitivity fields during FEM optimization (e.g. ['y'])",
    )

    @field_validator("methods_mix", mode="before")
    @classmethod
    def _clean_methods_mix(cls, v: Any) -> List[str]:
        if not isinstance(v, (list, tuple)):
            return []
        valid = {"simp", "stress_constrained", "bone_remodeling", "sko_tree"}
        out: List[str] = []
        for item in v:
            s = str(item).strip()
            if s in valid and s not in out:
                out.append(s)
        return out


_PATTERN_ALIASES = {
    "arboreal_tendons": "arboreal_canopy",
    "tree_roots": "arboreal_canopy",
    "roots": "arboreal_canopy",
    "drzewo": "arboreal_canopy",
    "korzenie": "arboreal_canopy",
    "solid_organic": "solid",
    "bamboo_stem": "bamboo_nodes",
    "bamboo": "bamboo_nodes",
    "bone_trabecular": "trabecular_bone",
    "bone": "trabecular_bone",
    "leaf_venation": "plant_venation",
    "leaf": "plant_venation",
    "voronoi": "voronoi_truss",
    "truss": "voronoi_truss",
    "open_gyroid": "gyroid",
    "honeycomb": "honeycomb_diatom",
    "diatom": "honeycomb_diatom",
    "okrzemki": "honeycomb_diatom",
    "plaster_miodu": "honeycomb_diatom",
    "nautilus": "nautilus_spiral",
    "spirala": "nautilus_spiral",
    "euplectella": "euplectella_glass",
    "venus_basket": "euplectella_glass",
    "gabka": "euplectella_glass",
    "bouligand": "bouligand_helicoid",
    "helicoid": "bouligand_helicoid",
    "mantis": "bouligand_helicoid",
    "diamond": "schwarz_d",
    "schwarz_diamond": "schwarz_d",
    "tpms_diamond": "schwarz_d",
    "tpms_d": "schwarz_d",
    "schwarzd": "schwarz_d",
    "spinodal": "spinodoid",
    "spinodoids": "spinodoid",
    "gaussian_field": "spinodoid",
    "anisotropic_spinodal": "spinodoid",
    "auxetics": "auxetic",
    "reentrant": "auxetic",
    "re_entrant": "auxetic",
    "negative_poisson": "auxetic",
    "chiral": "auxetic",
    "octet": "octet_truss",
    "octet_truss": "octet_truss",
    "auto": "auto_supreme",
    "all_best": "auto_supreme",
    "mix": "hybrid_mix",
}

BASE_CONSTRUCTION_MODES: Tuple[str, ...] = (
    "solid_shell",
    "openwork_lattice",
    "skeletal_truss",
    "exoskeleton_ribs",
    "double_skin",
    "hyper_spatial",
    "graded_cellular",
    "geodesic_diagrid",
    "ribbed_monocoque",
    "tension_membrane",
)

_CONSTRUCTION_MODE_ALIASES: Dict[str, str] = {
    "solid": "solid_shell",
    "shell": "solid_shell",
    "lattice": "openwork_lattice",
    "openwork": "openwork_lattice",
    "ażur": "openwork_lattice",
    "azurowa": "openwork_lattice",
    "truss": "skeletal_truss",
    "skeletal": "skeletal_truss",
    "szkielet": "skeletal_truss",
    "exoskeleton": "exoskeleton_ribs",
    "egzoszkielet": "exoskeleton_ribs",
    "ribs": "exoskeleton_ribs",
    "sandwich": "double_skin",
    "double": "double_skin",
    "hyper": "hyper_spatial",
    "hyperspatial": "hyper_spatial",
    "fgm": "graded_cellular",
    "graded": "graded_cellular",
    "cellular": "graded_cellular",
    "komorkowa": "graded_cellular",
    "komórkowa": "graded_cellular",
    "gradientowa": "graded_cellular",
    "geodesic": "geodesic_diagrid",
    "diagrid": "geodesic_diagrid",
    "geodezyjna": "geodesic_diagrid",
    "fuller": "geodesic_diagrid",
    "monocoque": "ribbed_monocoque",
    "monokok": "ribbed_monocoque",
    "isogrid": "ribbed_monocoque",
    "ribbed": "ribbed_monocoque",
    "nervi": "ribbed_monocoque",
    "membrane": "tension_membrane",
    "membrana": "tension_membrane",
    "tension": "tension_membrane",
    "catenary": "tension_membrane",
    "gaudi": "tension_membrane",
    "otto": "tension_membrane",
    "mix": "hybrid_mix",
    "hybrid": "hybrid_mix",
    "auto": "auto_supreme",
    "all_best": "auto_supreme",
}

INTERNAL_CORE_MODES: Tuple[str, ...] = (
    "auto",
    "trabecular_bone",
    "tpms_minimal",
    "cellular_spinodoid",
    "avian_pneumatic",
    "hollow_shell",
    "micro_truss",
    "fgm_field",
    "fractal_vascular",
    "structural_foam",
    "fiber_reinforced_foam",
    "monolithic_solid",
)

BASE_INTERNAL_CORE_MODES: Tuple[str, ...] = (
    "trabecular_bone",
    "tpms_minimal",
    "cellular_spinodoid",
    "avian_pneumatic",
    "hollow_shell",
    "micro_truss",
    "fgm_field",
    "fractal_vascular",
    "structural_foam",
    "fiber_reinforced_foam",
    "monolithic_solid",
)

_INTERNAL_CORE_MODE_ALIASES: Dict[str, str] = {
    "auto": "auto",
    "default": "auto",
    "bone": "trabecular_bone",
    "trabecular": "trabecular_bone",
    "cancellous": "trabecular_bone",
    "kosc": "trabecular_bone",
    "kość": "trabecular_bone",
    "rdzen_kostny": "trabecular_bone",
    "beleczki": "trabecular_bone",
    "tpms": "tpms_minimal",
    "gyroid": "tpms_minimal",
    "schwarz": "tpms_minimal",
    "schwarz_p": "tpms_minimal",
    "schwarz_d": "tpms_minimal",
    "neovius": "tpms_minimal",
    "spinodoid": "cellular_spinodoid",
    "voronoi": "cellular_spinodoid",
    "foam": "cellular_spinodoid",
    "piana": "cellular_spinodoid",
    "avian": "avian_pneumatic",
    "bird": "avian_pneumatic",
    "bird_bone": "avian_pneumatic",
    "pneumatic": "avian_pneumatic",
    "septa": "avian_pneumatic",
    "bamboo": "avian_pneumatic",
    "ptasia": "avian_pneumatic",
    "przegrody": "avian_pneumatic",
    "hollow": "hollow_shell",
    "shell": "hollow_shell",
    "tube": "hollow_shell",
    "pipe": "hollow_shell",
    "rura": "hollow_shell",
    "skorupa": "hollow_shell",
    "pusta": "hollow_shell",
    "pusta_rura": "hollow_shell",
    "pusta_powloka": "hollow_shell",
    "pusta_powłoka": "hollow_shell",
    "kosc_ptasia": "avian_pneumatic",
    "kość_ptasia": "avian_pneumatic",
    "lity_monolit": "monolithic_solid",
    "lity_beton": "monolithic_solid",
    "truss": "micro_truss",
    "octet": "micro_truss",
    "octet_truss": "micro_truss",
    "auxetic": "micro_truss",
    "kagome": "micro_truss",
    "kratownica": "micro_truss",
    "fgm": "fgm_field",
    "gradient": "fgm_field",
    "organ_recipe": "fgm_field",
    "vascular": "fractal_vascular",
    "murray": "fractal_vascular",
    "fractal": "fractal_vascular",
    "naczynia": "fractal_vascular",
    "structural_foam": "structural_foam",
    "piana_strukturalna": "structural_foam",
    "piana_metaliczna": "structural_foam",
    "metal_foam": "structural_foam",
    "cmf": "structural_foam",
    "pu_foam": "structural_foam",
    "pianka": "structural_foam",
    "fiber_reinforced_foam": "fiber_reinforced_foam",
    "piana_zbrojona": "fiber_reinforced_foam",
    "fiber_foam": "fiber_reinforced_foam",
    "reinforced_foam": "fiber_reinforced_foam",
    "piana_z_wloknami": "fiber_reinforced_foam",
    "solid": "monolithic_solid",
    "monolith": "monolithic_solid",
    "monolit": "monolithic_solid",
    "lity": "monolithic_solid",
    "beton": "monolithic_solid",
    "hybrid_mix": "hybrid_mix",
    "mix": "hybrid_mix",
    "hybrid": "hybrid_mix",
    "miks": "hybrid_mix",
}


class FormworkSettings(BaseModel):
    enabled: bool = Field(
        default=False,
        description="Enable formwork / casting shell mode (hollow shell or 2-part mold for liquid/composite fill)",
    )
    mode: Literal["stay_in_place", "peel_away", "removable_mold", "open_top", "modular_mold"] = Field(
        default="stay_in_place",
        description="stay_in_place (lost composite shell), peel_away (break-away V-groove shell), removable_mold (2-part split mold), open_top (single-piece open-top casting mold), modular_mold (multi-piece self-locking mold with keystone collar, D9)",
    )
    fill_material: str = Field(
        default="epoxy_resin",
        description="Pourable fill material id (see formwork_materials.FILL_MATERIALS)",
    )
    reinforcement: str = Field(
        default="chopped_carbon_fiber",
        description="Fiber or rod reinforcement id (see formwork_materials.REINFORCEMENTS)",
    )
    reinforcement_pct: float = Field(
        default=10.0,
        ge=0.0,
        le=55.0,
        description="Reinforcement volume fraction [%] in the pourable fill",
    )
    wall_mm: float = Field(
        default=2.4,
        ge=0.8,
        le=40.0,
        description="Formwork shell wall thickness [mm] (used when auto_wall_thickness=False or as floor)",
    )
    auto_wall_thickness: bool = Field(
        default=True,
        description="Automatically compute safe shell thickness from hydrostatic + foaming expansion pressure",
    )
    dimension_reference: Literal["outer", "inner"] = Field(
        default="outer",
        description="outer (keep target CAD outer envelope), inner (preserve core geometry and grow shell outward)",
    )
    pour_axis: Literal["+z", "-z", "+x", "-x", "+y", "-y"] = Field(
        default="+z",
        description="Direction from which liquid fill is poured (pour port placed at top along this axis)",
    )
    pour_port_mm: float = Field(
        default=14.0,
        ge=4.0,
        le=80.0,
        description="Primary pour port / sprue diameter [mm]",
    )
    add_pour_funnel: bool = Field(
        default=True,
        description="Attach conical pour funnel collar on the primary pour port",
    )
    vent_hole_mm: float = Field(
        default=4.0,
        ge=1.5,
        le=20.0,
        description="Air bleed vent hole diameter [mm]",
    )
    num_vents: int = Field(
        default=2,
        ge=0,
        le=6,
        description="Number of air vents placed at secondary high cavity pockets",
    )
    internal_ties: bool = Field(
        default=False,
        description="Add open-cell internal anti-bulge flow-through ties resisting hydrostatic/foaming pressure",
    )
    inner_grip: bool = Field(
        default=True,
        description="Add subtle interior anchor ribs for mechanical interlock in stay_in_place mode",
    )
    rebar_channels: bool = Field(
        default=False,
        description="Cut through-channels along primary load paths for continuous CFRP/GFRP/steel rods",
    )
    rebar_diameter_mm: float = Field(
        default=6.0,
        ge=2.0,
        le=32.0,
        description="Diameter of continuous reinforcement rod channels [mm]",
    )
    mold_style: Literal["contoured", "block"] = Field(
        default="contoured",
        description="External shape of removable 2-part mold: contoured shell jacket or rectangular block",
    )
    mold_wall_mm: float = Field(
        default=8.0,
        ge=3.0,
        le=40.0,
        description="Minimum outer wall thickness of removable mold halves [mm]",
    )
    parting_clearance_mm: float = Field(
        default=0.25,
        ge=0.0,
        le=2.0,
        description="Clearance gap along mold parting seam and alignment sockets [mm]",
    )
    use_composite_in_fem: bool = Field(
        default=True,
        description="Couple composite fill + reinforcement stiffness & strength into Stage 2 FEM optimization",
    )
    applicator_preset: Literal[
        "custom",
        "funnel_pour",
        "pu_foam_straw",
        "pu_foam_gun",
        "glue_syringe_nozzle",
        "cartridge_cone",
    ] = Field(
        default="custom",
        description="Profil otworu technologicznego pod metodę aplikacji wypełnienia (lejek, słomka/pistolet pianki PU, strzykawka/kartusz kleju).",
    )
    auto_adjust_ports_for_flow: bool = Field(
        default=True,
        description="Automatically widen pour port and vents to rheology minimum when flowability_ok is False",
    )
    target_mold_pieces: Optional[int] = Field(
        default=None,
        ge=2,
        le=32,
        description="Target number of modular mold pieces (None = auto; D9 clamps to 3..16 with K_CLAMPED)",
    )
    mold_draft_deg: float = Field(
        default=1.5,
        ge=0.0,
        le=15.0,
        description="Draft angle [deg] for modular_mold sectors",
    )
    modular_core_plugs: bool = Field(
        default=True,
        description="Generate removable core plugs for through-holes in modular_mold",
    )
    modular_collar: bool = Field(
        default=True,
        description="Generate self-locking keystone collar around modular_mold drum",
    )
    modular_collar_taper_deg: float = Field(
        default=6.0,
        ge=2.0,
        le=15.0,
        description="Keystone collar taper angle [deg] (self-locking <= atan(mu))",
    )
    modular_split_over_bed: bool = Field(
        default=True,
        description="Automatically split oversized modular_mold pieces to fit printer_bed_mm",
    )
    modular_locks: bool = Field(
        default=True,
        description="Generate interlocking registration pins/locks between modular_mold pieces",
    )
    modular_tongue: bool = Field(
        default=True,
        description="Generate tongue-and-groove sealing seams between modular_mold sectors",
    )


class ElectroplatingSettings(BaseModel):
    """Settings for electroplating coating audit (D10)."""

    anode: Literal["box", "walls_x", "walls_xy"] = "box"
    anode_gap_mm: Optional[float] = Field(default=None, gt=0.0)
    r_min_mm: float = Field(default=1.5, gt=0.0)
    add_cathode_ear: bool = False
    ear_ring_r_mm: float = Field(default=6.0, gt=0.0)
    ear_wire_r_mm: float = Field(default=1.5, gt=0.0)


class DipCoatingSettings(BaseModel):
    """Settings for dip coating audit (D10)."""

    dip_mode: Literal["dip_strut_coat", "dip_membrane_bridge"] = "dip_strut_coat"
    bath: str = "epoxy_2k"
    bridge_d_mm: Optional[float] = Field(default=None, gt=0.0)
    withdraw_mm_s: float = Field(default=2.0, gt=0.0)
    membrane_zones: List[str] = Field(default_factory=list)


class SprayAccessCone(BaseModel):
    """Optional nozzle access cone restriction for spray_skin audit (D10)."""

    axis: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    half_angle_deg: float = Field(default=45.0, gt=0.0, le=90.0)


class SpraySkinSettings(BaseModel):
    """Settings for spray skin line-of-sight audit (D10)."""

    theta_max_deg: float = Field(default=55.0, gt=0.0, le=90.0)
    n_dirs: int = Field(default=256, ge=16, le=2048)
    access_cone: Optional[SprayAccessCone] = None
    backing: bool = False
    envelope_r_mm: float = Field(default=10.0, gt=0.0)
    pitch_mm: float = Field(default=15.0, gt=0.0)
    strut_r_mm: float = Field(default=1.2, gt=0.0)
    max_shadow_pct: float = Field(default=5.0, ge=0.0, le=100.0)


class CoatingSettings(BaseModel):
    """Post-print coating settings for electroplating, dip coating, and spray skin (D10)."""

    enabled: bool = False
    process: Literal["electroplating", "dip_coating", "spray_skin"] = "electroplating"
    material: str = "cu_acid_electroplated"
    t_nom_mm: float = Field(default=0.05, gt=0.0)
    hang_dir: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    use_in_final_check: bool = True
    adhesion_mpa: Optional[float] = Field(default=None, gt=0.0)
    residual_stress_mpa: Optional[float] = None
    electroplating: ElectroplatingSettings = Field(default_factory=ElectroplatingSettings)
    dip: DipCoatingSettings = Field(default_factory=DipCoatingSettings)
    spray: SpraySkinSettings = Field(default_factory=SpraySkinSettings)


def resolve_effective_pour_port_mm(fw: FormworkSettings) -> float:
    """Resolve effective pour/application port diameter [mm] from applicator preset and explicit pour_port_mm."""
    preset = getattr(fw, "applicator_preset", "custom")
    explicit = float(getattr(fw, "pour_port_mm", 14.0))
    if preset == "pu_foam_straw":
        return 6.5
    if preset == "pu_foam_gun":
        return 9.0
    if preset == "glue_syringe_nozzle":
        return 5.0
    if preset == "cartridge_cone":
        return 8.0
    if preset == "funnel_pour":
        return max(explicit, 14.0)
    return explicit


class BionicParameters(BaseModel):
    archetype: Literal["mechanical_bracket", "bionic_architecture", "botanical_column", "organic_sculpt"] = Field(
        default="mechanical_bracket"
    )
    construction_mode: Literal[
        "solid_shell",
        "openwork_lattice",
        "skeletal_truss",
        "exoskeleton_ribs",
        "double_skin",
        "hyper_spatial",
        "graded_cellular",
        "geodesic_diagrid",
        "ribbed_monocoque",
        "tension_membrane",
        "auto_supreme",
        "hybrid_mix",
    ] = Field(
        default="solid_shell",
        description=(
            "Structural form: solid_shell (closed skin), openwork_lattice (open-through porous lattice), "
            "skeletal_truss (macro spaceframe chords & diagonals), exoskeleton_ribs (hollowed pockets + external ribs), "
            "double_skin (dual-wall aerospace sandwich with exposed truss core), "
            "hyper_spatial (out-of-envelope 3D vaulted flying buttresses & twisted spatial exo-cage), "
            "graded_cellular (FGM stress-graded bone porosity transitioning from solid load paths to airy cells), "
            "geodesic_diagrid (3-way triangulated geodesic shell/diagrid ribs), "
            "ribbed_monocoque (smooth A-surface skin with deep aerospace isogrid/Nervi B-surface stiffeners), "
            "tension_membrane (swept catenary arches supporting thin anticlastic tensioned webs), "
            "auto_supreme, or hybrid_mix"
        ),
    )
    construction_modes_mix: List[str] = Field(
        default_factory=list,
        description="List of checked structural construction modes to blend spatially by FEM stress & geometry",
    )
    spatial_freedom: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Out-of-envelope 3D spatial expansion intensity (0=standard bounds, 1=bold non-standard 3D spatial architecture)",
    )
    added_branches: bool = Field(
        default=True,
        description="May the program add branches of its own between the supports and the seat or load; false = only the members of the design, whatever the expression and expansion",
    )
    bionic_flair: float = Field(
        default=0.55,
        ge=0.0,
        le=1.0,
        description="Bionic sculptural expressiveness & AI architectural imagination (0=restrained CAD, 0.55=balanced bionic, 1=avant-garde organic sculpture)",
    )
    material_purpose: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="What the material is for: 0 = spare it (fitting and rounds slim to the required factor), 0.5 or empty = as always, 1 = generous for comfort and looks (nothing is slimmed, wide soft joints, thicker seat and edges). "
                    "Never lowers the required factor, the forces or the load cases",
    )
    bio_pattern: Literal[
        "solid",
        "plant_venation",
        "arboreal_canopy",
        "trabecular_bone",
        "voronoi_truss",
        "gyroid",
        "schwarz_p",
        "schwarz_d",
        "spinodoid",
        "auxetic",
        "octet_truss",
        "bamboo_nodes",
        "honeycomb_diatom",
        "nautilus_spiral",
        "euplectella_glass",
        "bouligand_helicoid",
        "auto_supreme",
        "hybrid_mix",
    ] = Field(
        default="trabecular_bone",
        description="Biomimetic structure or hybrid/auto-supreme strategy",
    )
    bio_patterns_mix: List[str] = Field(
        default_factory=list,
        description="List of checked biomimetic patterns to blend when mixing strategies",
    )
    strategy_weights: Dict[str, float] = Field(
        default_factory=dict,
        description="Normalized autofusion weights across biomimetic/mathematical strategies (sum=1.0)",
    )
    volume_fraction: float = Field(default=0.28, ge=0.01, le=0.9, description="Material fraction of design domain (at least 0.05; the method `force_form` can go down to 0.01)")
    cortical_shell_mm: float = Field(default=1.8, ge=0.4, le=200.0, description="Shell thickness kept around infill")
    trabecular_scale_mm: float = Field(default=7.5, ge=2.0, le=500.0, description="Cell/vein spacing [mm]")
    trabecular_porosity: float = Field(default=0.42, ge=0.0, le=0.85, description="Porosity / rib relief depth")
    organic_blend_radius: float = Field(default=8.0, ge=1.5, le=250.0, description="Smooth SDF blend radius [mm]")
    joint_blend_mm: Optional[float] = Field(default=None, ge=0.5, le=200.0, description="How softly rods and plates of a drawn skeleton run into each other [mm]; None = from organic_blend_radius, at most 4.2. The rounds raise it at a sharp fork")
    even_smoothing: bool = Field(
        default=False,
        description="The surface is smoothed without shrinking: rods keep their thickness and get no waves from the grid. The program sets it for forms from an AI; False = as in earlier versions",
    )
    smoothing_iterations: int = Field(default=8, ge=0, le=30)
    simp_iterations: int = Field(default=24, ge=5, le=80)
    hardware_profile: Literal["auto", "local_fast", "local_rtx3060", "high_end_workstation"] = Field(
        default="auto", description="FEM & SDF resolution profile (auto adapts to host RAM/CPU)"
    )
    mesh_quality: Literal["draft", "standard", "high", "ultra"] = Field(
        default="standard",
        description="Grid resolution & surface finish tier (draft, standard, high, ultra)",
    )
    exact_cad_booleans: bool = Field(
        default=True,
        description="Apply razor-sharp manifold3d B-Rep cuts for holes, bosses, flat bases & openings",
    )
    flat_base_cut: bool = Field(
        default=False,
        description="Trim bottom plane flat onto build plate for crisp 3D printing (auto-on for architecture)",
    )
    hollow_wall_mm: float = Field(
        default=0.0,
        ge=0.0,
        le=200.0,
        description="If > 0, shells solid/sculpted bodies to this wall thickness [mm] (car bodies, enclosures, cowlings)",
    )
    nozzle_mm: float = Field(
        default=0.4,
        ge=0.15,
        le=2.0,
        description="FDM extruder nozzle diameter [mm] used for hard DfAM minimum wall-thickness audit",
    )
    min_wall_mm: Optional[float] = Field(
        default=None,
        ge=0.4,
        le=20.0,
        description="Optional explicit minimum printable wall thickness [mm]; if None, derived from nozzle_mm & material",
    )
    printer_profile: str = Field(
        default="creality_k1",
        description="3D printer preset id (creality_k1, creality_k1_max, bambu_x1c, bambu_a1_mini, prusa_mk4, voron_300, prusa_xl, custom)",
    )
    printer_bed_mm: Tuple[float, float, float] = Field(
        default=(220.0, 220.0, 250.0),
        description="Target 3D printer build volume (X, Y, Z) in mm for Stage 4 fit check & splitting",
    )
    design_scope: Literal["conceptual", "print_3d"] = Field(
        default="conceptual",
        description="Nadrzędny tryb projektowania: 'conceptual' (swobodna fizyka MES bez ograniczeń wytwarzania) lub 'print_3d' (projektowanie pod druk 3D / szalunek).",
    )
    print_structure_mode: Literal["auto", "solid_slicer", "bionic_infill", "hollow_shell", "formwork_fill"] = Field(
        default="auto",
        description="Strategia struktury pod druk 3D: 'auto', 'solid_slicer' (czysty lity STL zewnętrzny), 'bionic_infill' (ażur bioniczny w STL), 'hollow_shell' (pusta skorupa o zadanej ściance), 'formwork_fill' (szalunek/forma z otworami technologicznymi).",
    )
    internal_core_mode: Literal[
        "auto",
        "trabecular_bone",
        "tpms_minimal",
        "cellular_spinodoid",
        "avian_pneumatic",
        "hollow_shell",
        "micro_truss",
        "fgm_field",
        "fractal_vascular",
        "structural_foam",
        "fiber_reinforced_foam",
        "monolithic_solid",
        "hybrid_mix",
    ] = Field(
        default="auto",
        description=(
            "Architektura struktury wewnętrznej: 'auto', 'trabecular_bone' (rdzeń kostny/Wolff), "
            "'tpms_minimal' (Gyroid/Schwarz/Neovius), 'cellular_spinodoid' (spinodoid/Voronoi), "
            "'avian_pneumatic' (kość ptasia z przegrodami), 'hollow_shell' (pusta powłoka/rura), "
            "'micro_truss' (Octet/Auxetic), 'fgm_field' (ciągły gradient FGM), "
            "'fractal_vascular' (rdzeń + kanały Murraya), 'structural_foam' (piana PU/metaliczna CMF), "
            "'fiber_reinforced_foam' (piana zbrojona włóknami CF/GF/CNT), 'monolithic_solid' (lity monolit), "
            "'hybrid_mix' (strefowy miks zaznaczonych struktur wewnętrznych)."
        ),
    )
    internal_core_modes_mix: List[str] = Field(
        default_factory=list,
        description="List of checked internal core architectures to blend spatially across zones (when internal_core_mode='hybrid_mix' or >=2 checked).",
    )
    internal_core_expansion: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description=(
            "Ekspansja struktur wewnętrznych (0.0 = standardowy przekrój, 1.0 = maksymalne przestrzenne "
            "pogrubienie obiektu przez silnie napowietrzony / gąbczasty rdzeń o zwiększonym momencie bezwładności)."
        ),
    )
    core_expansion_mode: Literal["stress_adaptive", "uniform", "iso_mass"] = Field(
        default="stress_adaptive",
        description=(
            "Tryb ekspansji rdzenia: 'stress_adaptive' (pogrubia mocniej strefy naprężeń z ochroną gniazd), "
            "'uniform' (równomierne pogrubienie całego przekroju), "
            "'iso_mass' (ekspansja izomasowa — stała masa, większy przekrój i napowietrzenie dla maks. sztywności)."
        ),
    )
    avian_core_reinforcement: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description=(
            "Zwiększenie roli ptasiego rdzenia pneumatycznego (0.0 = brak dodatkowych przegród, "
            "1.0 = intensywne ukośne przegrody antywyboczeniowe i komory powietrzne kości ptasiej)."
        ),
    )
    epiphysis_diaphysis_gradient: bool = Field(
        default=False,
        description=(
            "Biomimetyczny gradient kości (Epifiza–Trzon): gęstsza gąbka beleczkowa przy nasadach/gniazdach "
            "montażowych płynnie przechodząca w lekki, pneumatyczny trzon z przegrodami w środku rozpiętości."
        ),
    )
    anisotropic_bending_expansion: bool = Field(
        default=False,
        description=(
            "Kierunkowa ekspansja przekroju w płaszczyźnie działania głównego obciążenia (tworzy owalny / "
            "dwuteowy profil o maksymalnym momencie bezwładności zginania zamiast izotropowego pogrubiania)."
        ),
    )
    # --- Zaawansowana Organiczność & Bionika (1-6) ---
    mattheck_bio_fillet: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Bio-Fillet / Root Flare Matthecka: adaptacyjne zaokrąglenia węzłów sterowane naprężeniami (redukcja Kt).",
    )
    multiscale_hierarchy: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Hierarchia wieloskalowa 2-poziomowa: makro-łuki nośne + mezo-żebra/pory wtórne.",
    )
    stress_streamline_ribs: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Ciągłe żebra/ścięgna prowadzone wzdłuż linii naprężeń głównych (Nervi / kolagen).",
    )
    organic_warp_strength: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Organiczny Domain Warping 3D & tropizm wzrostu łamiący matematyczną powtarzalność.",
    )
    bionic_fenestration: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Bioniczne fenestracje (okna w strefach niskich naprężeń z pogrubionym rantem wzmacniającym).",
    )
    tensegrity_dual_material: bool = Field(
        default=False,
        description="Tryb dwumateriałowy Mięsień+Kość (Tensegrity): sztywny szkielet ściskany + elastyczne ścięgna rozciągane (osobne STL).",
    )
    # --- Kompozyt Powłoka + Rdzeń & Zbrojenie Piany ---
    core_fill_material: str = Field(
        default="same",
        description=(
            "Materiał wypełnienia rdzenia w kompozycie powłoka+rdzeń ('same' = jak materiał zewnętrzny, "
            "lub np. 'pu_foam_structural', 'pu_foam_cf_reinforced', 'al_foam_closed_cell', 'cmf_steel_foam', 'graphene_aerogel_foam')."
        ),
    )
    foam_fiber_reinforcement: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Intensywność zbrojenia włóknami kierunkowymi (CF/GF/CNT) wewnątrz struktur pianowych (0..1).",
    )
    wall_perimeters: Optional[int] = Field(
        default=None,
        ge=1,
        le=12,
        description="Liczba obrysów dyszy wyznaczająca docelową ściankę w trybie druku 3D.",
    )
    enclosed_infill_shell: bool = Field(
        default=True,
        description="W trybie 'bionic_infill': True = zewnętrzna gładka skórka + ażurowy rdzeń, False = otwarty ażur.",
    )
    drain_holes_enabled: bool = Field(
        default=False,
        description="Automatyczne otwory technologiczne / drenażowe / odpylające w pustej skorupie lub zamkniętym ażurze.",
    )
    drain_hole_diameter_mm: float = Field(
        default=3.5,
        ge=1.5,
        le=25.0,
        description="Średnica otworów drenażowych [mm].",
    )
    num_drain_holes: int = Field(
        default=2,
        ge=1,
        le=6,
        description="Liczba otworów drenażowych.",
    )
    wolff_field_align: bool = Field(
        default=True,
        description="Align anisotropic trabecular/lattice structure orientation to FEM principal stress vectors (Wolff's law)",
    )
    murray_vascular_channels: bool = Field(
        default=False,
        description="Carve bifurcating internal channels obeying Murray's Law (r0^3 = r1^3 + r2^3) for cooling, fluids, or cabling",
    )
    vascular_root_mm: float = Field(
        default=4.0,
        ge=1.2,
        le=30.0,
        description="Trunk/root channel radius [mm] for Murray's Law internal vascular tree",
    )
    formwork: FormworkSettings = Field(
        default_factory=FormworkSettings,
        description="Formwork / casting shell parameters for pourable fills (foam, resin, concrete, composites)",
    )
    coating: Optional[CoatingSettings] = Field(
        default=None,
        description="Optional post-print coating settings (electroplating / dip_coating / spray_skin, D10)",
    )
    clip_to_bounding_box: bool = Field(
        default=False,
        description="Hard-clip final SDF geometry to spec.bounding_box_mm envelope",
    )
    scale_model_mode: bool = Field(
        default=False,
        description="Scale-model ('makieta') mode: automatically thicken members thinner than nozzle minimum with 1:1 full-scale report",
    )
    fenestration_max_area_pct: float = Field(
        default=25.0,
        ge=0.0,
        le=75.0,
        description="Maximum area fraction [%] removed by skylight / plate fenestration cutouts",
    )
    fenestration_stress_threshold_mpa: Optional[float] = Field(
        default=None,
        ge=0.0,
        description="Optional Von Mises stress threshold [MPa] below which plate skylights/fenestrations are cut",
    )
    allow_disconnected: bool = Field(
        default=False,
        description="Allow intentionally multi-body outputs without flagging result_flag='disconnected'",
    )
    voxel_size_mm: Optional[float] = Field(
        default=None,
        ge=0.2,
        le=50.0,
        description="Explicit SDF voxel size [mm] overriding automatic grid budget (capped for memory safety)",
    )
    fenestration_mode: Literal["periodic", "beso"] = Field(
        default="periodic",
        description=(
            "Pattern of `bionic_fenestration` windows; only 'periodic' exists. 'beso' is accepted from older projects, "
            "built as 'periodic' and reported. For windows from forces use POST /api/fenestration/beso with a `wall` stroke."
        ),
        json_schema_extra={"enum": ["periodic"]},
    )

    @model_validator(mode="after")
    def _sync_manufacturing_flags(self) -> "BionicParameters":
        if self.print_structure_mode == "formwork_fill":
            self.formwork.enabled = True
            self.design_scope = "print_3d"
        elif self.formwork.enabled and self.print_structure_mode == "auto":
            self.print_structure_mode = "formwork_fill"
            self.design_scope = "print_3d"
        return self

    @field_validator("internal_core_mode", mode="before")
    @classmethod
    def _alias_internal_core_mode(cls, v: Any) -> Any:
        if isinstance(v, str):
            key = v.lower().strip().replace("-", "_").replace(" ", "_")
            return _INTERNAL_CORE_MODE_ALIASES.get(key, key)
        return v

    @field_validator("core_expansion_mode", mode="before")
    @classmethod
    def _alias_core_expansion_mode(cls, v: Any) -> Any:
        if isinstance(v, str):
            key = v.lower().strip().replace("-", "_").replace(" ", "_")
            aliases = {
                "adaptive": "stress_adaptive",
                "adaptacyjna": "stress_adaptive",
                "stress": "stress_adaptive",
                "naprezenia": "stress_adaptive",
                "naprężenia": "stress_adaptive",
                "wolff": "stress_adaptive",
                "uniform": "uniform",
                "rownomierna": "uniform",
                "równomierna": "uniform",
                "equal": "uniform",
                "iso_mass": "iso_mass",
                "isomass": "iso_mass",
                "izomasowa": "iso_mass",
                "stala_masa": "iso_mass",
                "stała_masa": "iso_mass",
                "constant_mass": "iso_mass",
            }
            return aliases.get(key, key)
        return v

    @field_validator("internal_core_modes_mix", mode="before")
    @classmethod
    def _clean_internal_core_modes_mix(cls, v: Any) -> List[str]:
        if not isinstance(v, (list, tuple)):
            return []
        valid = set(BASE_INTERNAL_CORE_MODES)
        out: List[str] = []
        for item in v:
            key = str(item).lower().strip().replace("-", "_").replace(" ", "_")
            s = _INTERNAL_CORE_MODE_ALIASES.get(key, key)
            if s in valid and s not in out:
                out.append(s)
        return out

    @field_validator("construction_mode", mode="before")
    @classmethod
    def _alias_construction_mode(cls, v: Any) -> Any:
        if isinstance(v, str):
            key = v.lower().strip()
            return _CONSTRUCTION_MODE_ALIASES.get(key, key)
        return v

    @field_validator("construction_modes_mix", mode="before")
    @classmethod
    def _clean_construction_modes_mix(cls, v: Any) -> List[str]:
        if not isinstance(v, (list, tuple)):
            return []
        valid = set(BASE_CONSTRUCTION_MODES)
        out: List[str] = []
        for item in v:
            key = str(item).lower().strip()
            s = _CONSTRUCTION_MODE_ALIASES.get(key, key)
            if s in valid and s not in out:
                out.append(s)
        return out

    @field_validator("bio_pattern", mode="before")
    @classmethod
    def _alias_pattern(cls, v: Any) -> Any:
        if isinstance(v, str):
            key = v.lower().strip()
            return _PATTERN_ALIASES.get(key, key)
        return v

    @field_validator("bio_patterns_mix", mode="before")
    @classmethod
    def _clean_patterns_mix(cls, v: Any) -> List[str]:
        if not isinstance(v, (list, tuple)):
            return []
        valid = {
            "solid",
            "plant_venation",
            "arboreal_canopy",
            "trabecular_bone",
            "voronoi_truss",
            "gyroid",
            "schwarz_p",
            "schwarz_d",
            "spinodoid",
            "auxetic",
            "octet_truss",
            "bamboo_nodes",
            "honeycomb_diatom",
            "nautilus_spiral",
            "euplectella_glass",
            "bouligand_helicoid",
        }
        out: List[str] = []
        for item in v:
            key = str(item).lower().strip()
            s = _PATTERN_ALIASES.get(key, key)
            if s in valid and s not in out:
                out.append(s)
        return out

    @field_validator("strategy_weights", mode="before")
    @classmethod
    def _clean_strategy_weights(cls, v: Any) -> Dict[str, float]:
        if not isinstance(v, dict):
            return {}
        valid = {
            "solid",
            "plant_venation",
            "arboreal_canopy",
            "trabecular_bone",
            "voronoi_truss",
            "gyroid",
            "schwarz_p",
            "schwarz_d",
            "spinodoid",
            "auxetic",
            "octet_truss",
            "bamboo_nodes",
            "honeycomb_diatom",
            "nautilus_spiral",
            "euplectella_glass",
            "bouligand_helicoid",
        }
        cleaned: Dict[str, float] = {}
        for k, raw_w in v.items():
            key = str(k).lower().strip()
            s = _PATTERN_ALIASES.get(key, key)
            if s not in valid:
                continue
            try:
                w = float(raw_w)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(w) or w <= 0.0:
                continue
            cleaned[s] = cleaned.get(s, 0.0) + w
        total = sum(cleaned.values())
        if total <= 0.0 or not cleaned:
            return {}
        normed = {k: round(val / total, 4) for k, val in cleaned.items()}
        diff = round(1.0 - sum(normed.values()), 4)
        if abs(diff) > 0.0:
            max_k = max(normed, key=lambda item: normed[item])
            normed[max_k] = round(max(0.0001, normed[max_k] + diff), 4)
        return normed


class PrecastTendonSpec(BaseModel):
    """Post-tensioning tendon / duct specification for `bionic_precast`."""

    # none of these fields changes the split yet: no ducts are cut and no strands are sized (a notice says so when set)
    arch_strands: int = Field(default=14, ge=0, le=120, description="Not used yet: total Y1860 Ø15.7 strands in arch chord ducts")
    deck_strands: int = Field(default=10, ge=0, le=120, description="Not used yet: total Y1860 Ø15.7 strands in deck chord ducts")
    tie_prestress_kn: float = Field(default=0.0, ge=0.0, le=50_000.0, description="Not used yet: external tie-rod prestress force [kN]")
    duct_diameter_mm: float = Field(default=70.0, ge=1.0, le=100.0, description="Not used yet: duct diameter [mm]; the splitter cuts no ducts")
    duct_count_per_chord: int = Field(default=2, ge=1, le=8, description="Not used yet: parallel ducts per chord / rib")
    spacing_mm: Optional[float] = Field(default=None, gt=0.0, description="Not used yet: center-to-center spacing between ducts [mm]")


class PrecastSplitSpec(BaseModel):
    """Architectural precast segmentation parameters (`segmentation='bionic_precast'`)."""

    material: str = Field(default="concrete", description="Precast material key ('concrete', 'concrete_dry', 'concrete_mortar')")
    density_kg_m3: float = Field(default=2500.0, gt=100.0, le=10_000.0)
    f_cd_mpa: float = Field(default=30.0, gt=1.0, le=200.0, description="Not used by the splitter; give it to final_check.precast_joints")
    friction_mu: float = Field(default=0.60, gt=0.05, le=1.5)
    gamma_friction: float = Field(default=1.25, ge=1.0, le=3.0, description="Not used by the splitter; give it to final_check.precast_joints")
    max_module_mass_kg: float = Field(default=18_500.0, gt=100.0, le=500_000.0)
    transport_limit_mm: Tuple[float, float, float] = Field(
        default=(13_500.0, 3_800.0, 4_000.0), description="Largest box of an element [mm]; an element may be turned to fit"
    )
    max_forms: int = Field(default=5, ge=1, le=32)
    min_wall_mm: float = Field(default=40.0, ge=1.0, le=500.0)
    cover_mm: float = Field(default=45.0, ge=1.0, le=300.0, description="Not used yet: concrete cover of ducts [mm]")
    pad_thickness_mm: float = Field(default=8.0, ge=0.0, le=100.0)
    pad_E_mpa: float = Field(default=600.0, gt=1.0, le=100_000.0, description="Not used by the splitter; give it to final_check.precast_joints")
    clearance_mm: float = Field(default=5.0, ge=0.0, le=50.0)
    symmetry: Literal["none", "x"] = "x"
    candidate_module_counts: Tuple[int, ...] = (5, 7, 9)
    tendons: PrecastTendonSpec = Field(default_factory=PrecastTendonSpec)


# keys of older projects that are moved or used outside the schema on purpose
_LEGACY_SPEC_KEYS = {"domain_bounds_mm", "schema_version", "version", "optimizer.engine", "bionic.engine", "$schema"}


def unknown_spec_keys(data: Any, model: Any, path: str = "") -> List[str]:
    """Paths of keys in `data` that the schema does not have, so the program drops them (e.g. 'bionic.voxel_mm')."""
    if not isinstance(data, dict) or not isinstance(model, BaseModel):
        return []
    out: List[str] = []
    fields = type(model).model_fields
    for key, val in data.items():
        where = f"{path}{key}"
        if key not in fields:
            if where not in _LEGACY_SPEC_KEYS:
                out.append(where)
            continue
        cur = getattr(model, key, None)
        if isinstance(cur, BaseModel):
            out += unknown_spec_keys(val, cur, f"{where}.")
        elif isinstance(cur, (list, tuple)) and isinstance(val, (list, tuple)) and len(cur) == len(val):
            for item, raw in zip(cur, val):
                if isinstance(item, BaseModel):
                    out += unknown_spec_keys(raw, item, f"{where}[{getattr(item, 'name', '') or '?'}].")
    return out


class FormStory(BaseModel):
    """Why the form is as it is, in the agent's own words; the program only shows it. Text or {"pl": ..., "en": ...}."""

    model_config = {"extra": "forbid"}
    principle: Union[str, Dict[Literal["pl", "en"], str]] = Field(default="", description="Principle from nature and what it does here")
    load_path: Union[str, Dict[Literal["pl", "en"], str]] = Field(default="", description="How the force gets from the load to the supports")
    strategy: Union[str, Dict[Literal["pl", "en"], str]] = Field(default="", description="Chosen strategy: material, elements, assembly, what was rejected")

    @field_validator("principle", "load_path", "strategy")
    @classmethod
    def _short(cls, v: Any) -> Any:
        if any(len(t) > 700 for t in (v.values() if isinstance(v, dict) else [v])):
            raise ValueError("Opis formy: najwyżej 700 znaków na pole / form story: at most 700 characters per field")
        return v


class ExternalBody(BaseModel):
    """The project shows a body built outside BioTop: `strokes` and the optimiser do not shape it, zones and loads check it.

    The geometry itself is stored next to the projects under its fingerprint `body_id`.
    """

    body_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    file_name: str = ""
    made_by: str = Field(default="", max_length=80)
    origin: Literal["agent", "person"] = "agent"
    units: Literal["mm", "cm", "m", "in"] = "mm"
    scale: float = Field(default=1.0, gt=0.0)
    up_axis: Literal["z", "y"] = "z"
    faces: int = 0
    pieces: int = 1
    volume_mm3: float = 0.0
    operations: List[Dict[str, Any]] = Field(default_factory=list)
    story: Optional[FormStory] = None
    elements: List[Dict[str, Any]] = Field(default_factory=list, description="Names and exploded-view moves of elements: {name, at_mm, move_mm}")
    parts_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{64}$", description="Optional separate elements for the exploded view; never analysed")
    sketch_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{12}$", description="The force sketch that this body shows (GET /api/sketch/{id}); kept with the project, so that the next step is there after a break")
    sketch_variant: Optional[int] = Field(default=None, ge=1, le=4)
    problems: List[Dict[str, str]] = Field(default_factory=list, description="Reasons why the body cannot be checked; empty = it can")
    notices: List[Dict[str, str]] = Field(default_factory=list)


class BionicSpec(BaseModel):
    _unknown_keys: Tuple[str, ...] = PrivateAttr(default=())

    project_name: str = Field(default="Bionic_Part")
    description: str = Field(default="")
    segmentation: Literal["none", "print_bed", "bionic_precast"] = Field(
        default="none",
        description="Optional segmentation mode: 'none', 'print_bed' (D8 FDM), or 'bionic_precast' (architectural concrete).",
    )
    precast: Optional[PrecastSplitSpec] = Field(
        default=None,
        description="Optional configuration for `segmentation='bionic_precast'`.",
    )
    bounding_box_mm: Tuple[float, float, float] = Field(default=(100.0, 50.0, 60.0))
    bounding_box_center_mm: Optional[Tuple[float, float, float]] = Field(
        default=None,
        description="Optional explicit domain center [x, y, z] in mm instead of auto-centered 0",
    )
    bounding_box_min_mm: Optional[Tuple[float, float, float]] = Field(
        default=None,
        description="Optional explicit domain minimum corner [x_min, y_min, z_min] in mm",
    )
    front_axis: Literal["+x", "-x", "+y", "-y", "+z", "-z"] = Field(
        default="+x",
        description="Semantic front direction of the object for automated scene placement",
    )

    @model_validator(mode="wrap")
    @classmethod
    def _remember_unknown_keys(cls, data: Any, handler: Any) -> "BionicSpec":
        """Pydantic drops unknown keys silently; keep their names so that the validator can tell the author."""
        spec = handler(data)
        if isinstance(data, dict):
            spec._unknown_keys = tuple(dict.fromkeys(unknown_spec_keys(data, spec)))
        return spec

    @model_validator(mode="before")
    @classmethod
    def _migrate_legacy_spec_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        copied = None
        if "bounding_box_mm" not in data and "domain_bounds_mm" in data:
            copied = dict(data)
            copied["bounding_box_mm"] = copied["domain_bounds_mm"]
        if "engine" not in data:
            opt_d = data.get("optimizer")
            bio_d = data.get("bionic")
            hoisted = None
            if isinstance(opt_d, dict) and "engine" in opt_d and opt_d.get("engine") is not None:
                hoisted = opt_d.get("engine")
            elif isinstance(bio_d, dict) and "engine" in bio_d and bio_d.get("engine") is not None:
                hoisted = bio_d.get("engine")
            if hoisted is not None:
                if copied is None:
                    copied = dict(data)
                copied["engine"] = hoisted
        return copied if copied is not None else data

    @model_validator(mode="after")
    def _enough_material(self) -> "BionicSpec":
        """Only the form from forces can hold a very thin structure together; the other methods keep their old limit."""
        if self.bionic.volume_fraction < 0.05 and self.optimizer.method != "force_form":
            raise ValueError("bionic.volume_fraction poniżej 0.05 działa tylko z optimizer.method = 'force_form' / bionic.volume_fraction below 0.05 works only with optimizer.method = 'force_form'")
        return self

    @field_validator("engine", mode="before")
    @classmethod
    def _normalize_engine(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @field_validator("bounding_box_mm")
    @classmethod
    def _check_positive_bbox(cls, v: Tuple[float, float, float]) -> Tuple[float, float, float]:
        if not all(math.isfinite(float(dim)) and float(dim) > 0.0 for dim in v):
            raise ValueError("bounding_box_mm musi zawierać 3 dodatnie, skończone wymiary [mm].")
        return v
    zones: List[FunctionalZone] = Field(default_factory=list)
    strokes: List[OrganicStroke] = Field(
        default_factory=list,
        description="Optional freeform 3D organic spines, ribs, claws, rings, and cutouts",
    )
    bionic: BionicParameters = Field(default_factory=BionicParameters)
    material: str = Field(default="pla", description="Structural material id (see materials.py)")
    print_material: str = Field(default="pla", description="Material used to print the model")
    loads: LoadSettings = Field(default_factory=LoadSettings)
    optimizer: OptimizerSettings = Field(default_factory=OptimizerSettings)
    engine: Literal["classic", "v2"] = Field(
        default="classic",
        description="Compute engine for FEM + SDF: 'classic' (default, all shapes) or 'v2' (Engine 2.0 opt-in: Matrix-Free MG + Sparse Block SDF with auto-fallback to classic).",
    )
    ai_reasoning: Optional[str] = None
    design_priorities: List[Literal["daylight", "water_snow_runoff", "easy_cleaning", "simple_smooth", "low_material"]] = Field(
        default_factory=list, description="Goals ticked by the user for the AI; they change no setting of the engine",
    )
    slimmed_to: Dict[str, float] = Field(
        default_factory=dict,
        description="Kept by the program: parts that were made thinner and the part of their first thickness that is left (0.7 = 70%), so that two ways of slimming do not take the same material twice",
    )
    purpose_base: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Kept by the program: thicknesses of the project before `bionic.material_purpose` was moved, so that moving it back gives them back. Do not write it",
    )
    design_choices: List[str] = Field(
        default_factory=list, description="Names of the settings the user chose himself; only these go to an AI as settings to keep. Kept by the program, do not write it by hand",
    )
    external_body: Optional[ExternalBody] = Field(
        default=None, description="Set by the program when an agent's own body was imported (POST /api/body/import); do not write it by hand",
    )


def _scaled_section(st: "OrganicStroke", sx: float, sy: float, sz: float) -> Dict[str, Any]:
    """New width / thickness / plane_normal of a stroke whose space is stretched by (sx, sy, sz).

    The width runs along u, the thickness along v (both across the path): width grows with |S u|, the distance between
    the two parallel faces with 1 / |S^-1 v|. Equal factors give plain multiplication.
    """
    upd: Dict[str, Any] = {}
    s = (sx, sy, sz)
    pts = st.points or [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0)]
    n = st.plane_normal or (0.0, 0.0, 1.0)
    path = next((d for d in ([b - a for a, b in zip(pts[0], q)] for q in reversed(pts[1:])) if math.hypot(*d) > 1e-6), [1.0, 0.0, 0.0])
    t_len = math.hypot(*path)
    t = [c / t_len for c in path]
    n_t = sum(a * b for a, b in zip(n, t))
    v = [a - n_t * b for a, b in zip(n, t)]
    v_len = math.hypot(*v)
    if v_len < 1e-4 * max(math.hypot(*n), 1e-9):                       # normal along the path: no direction, use the mean factor
        k_w = k_t = (sx * sy * sz) ** (1.0 / 3.0)
    else:
        v = [c / v_len for c in v]
        u = [v[1] * t[2] - v[2] * t[1], v[2] * t[0] - v[0] * t[2], v[0] * t[1] - v[1] * t[0]]
        k_w = math.hypot(*[a * b for a, b in zip(s, u)])
        k_t = 1.0 / max(math.hypot(*[b / a for a, b in zip(s, v)]), 1e-9)
    for key, k in (("width_start", k_w), ("width_end", k_w), ("thickness_start", k_t), ("thickness_end", k_t)):
        if getattr(st, key) is not None:
            upd[key] = round(float(getattr(st, key)) * k, 3)
    if st.corner_mm:
        upd["corner_mm"] = round(float(st.corner_mm) * k_w, 3)
    if st.edge_curl_mm:
        upd["edge_curl_mm"] = round(float(st.edge_curl_mm) * k_t, 3)
    if st.plane_normal is not None and not (sx == sy == sz):
        turned = [b / a for a, b in zip(s, st.plane_normal)]
        size = math.hypot(*turned)
        if size > 1e-9:
            upd["plane_normal"] = tuple(round(c / size, 6) for c in turned)
    return upd


def _scaled_panel(st: "OrganicStroke", sx: float, sy: float, sz: float) -> Dict[str, Any]:
    """`shell_data` / `wall_data` of a stroke whose space is stretched by (sx, sy, sz).

    A wall stays a plane: its axes u, v are stretched, their lengths go into the uv coordinates, the thickness follows
    the distance between its two faces. Shells and wall masks have square cells, so with unequal plan factors the
    height grid is resampled and the mask is sampled again at the cell size of the smaller factor.
    """
    import copy

    import numpy as np

    s = np.array([sx, sy, sz], dtype=float)
    if st.kind == "shell" and isinstance(st.shell_data, dict):
        d = copy.deepcopy(st.shell_data)
        g = d.get("grid") or {}
        z_raw = d.get("z_mid_mm")
        if not z_raw:
            return {}
        z = np.array([[np.nan if v is None else float(v) for v in row] for row in z_raw], dtype=float) * sz
        h = float(g.get("h_mm", 1.0))
        g.update(x0_mm=float(g.get("x0_mm", 0.0)) * sx, y0_mm=float(g.get("y0_mm", 0.0)) * sy)
        k = min(sx, sy)
        if abs(sx - sy) > 1e-9:
            # both sides must be whole numbers of square cells: take the finer cell that fits them best
            miss = lambda m: max(abs(q - round(q)) / max(q, 1.0) for q in ((z.shape[0] - 1) * sx / k * m, (z.shape[1] - 1) * sy / k * m))      # noqa: E731
            m = min(range(1, 9), key=lambda q: (round(miss(q), 4), q))
            k /= m
            if (z.shape[0] * sx / k) * (z.shape[1] * sy / k) > 4e6:
                raise ValueError("Siatka powłoki po skalowaniu byłaby za duża (ponad 4 mln oczek).")
            i, j = (np.linspace(0.0, n - 1.0, int(round((n - 1) * f / k)) + 1) for n, f in ((z.shape[0], sx), (z.shape[1], sy)))
            i0, j0 = np.minimum(i.astype(int), max(z.shape[0] - 2, 0)), np.minimum(j.astype(int), max(z.shape[1] - 2, 0))
            fi, fj = (i - i0)[:, None], (j - j0)[None, :]
            i1, j1 = np.minimum(i0 + 1, z.shape[0] - 1), np.minimum(j0 + 1, z.shape[1] - 1)
            near = z[np.round(i).astype(int)][:, np.round(j).astype(int)]
            lin = (z[i0][:, j0] * (1 - fi) * (1 - fj) + z[i1][:, j0] * fi * (1 - fj) + z[i0][:, j1] * (1 - fi) * fj + z[i1][:, j1] * fi * fj)
            z = np.where(np.isfinite(near), np.where(np.isfinite(lin), lin, near), np.nan)     # the edge of the shell keeps its cells
        g.update(h_mm=h * k, nx=int(z.shape[0]), ny=int(z.shape[1]))
        d["grid"] = g
        d["z_mid_mm"] = [[None if not math.isfinite(v) else round(float(v), 4) for v in row] for row in z]
        if d.get("thickness_mm"):
            d["thickness_mm"] = round(float(d["thickness_mm"]) * sz, 4)            # a flat-lying shell: its thickness is vertical
        for op in d.get("openings") or ():
            if isinstance(op, dict) and op.get("polygon_mm"):
                op["polygon_mm"] = [[round(float(p[0]) * sx, 4), round(float(p[1]) * sy, 4)] for p in op["polygon_mm"]]
        return {"shell_data": d}
    if st.kind == "wall" and isinstance(st.wall_data, dict):
        d = copy.deepcopy(st.wall_data)
        unit = lambda q: q / max(float(np.linalg.norm(q)), 1e-9)                   # noqa: E731
        u = unit(np.asarray(d.get("u", (1.0, 0.0, 0.0)), dtype=float))
        v = np.asarray(d.get("v", (0.0, 0.0, 1.0)), dtype=float)
        v = unit(v - float(v @ u) * u)
        n = unit(np.asarray(d.get("n", np.cross(u, v)), dtype=float))
        ku, kv = float(np.linalg.norm(u * s)), float(np.linalg.norm(v * s))
        kt = 1.0 / max(float(np.linalg.norm(n / s)), 1e-9)
        us, vs = unit(u * s), v * s
        shear = float(vs @ us)                                                     # u and v stop being square to each other in a turned wall
        kv = float(np.linalg.norm(vs - shear * us))
        vn = unit(vs - shear * us)
        to_uv = lambda p: [round(float(p[0]) * ku + float(p[1]) * shear, 4), round(float(p[1]) * kv, 4)]   # noqa: E731
        d["origin_mm"] = [round(float(c), 4) for c in np.asarray(d.get("origin_mm", (0.0, 0.0, 0.0)), dtype=float) * s]
        d.update(u=[float(c) for c in us], v=[float(c) for c in vn])
        if "n" in d:
            w = np.cross(us, vn)
            d["n"] = [float(c) for c in (w if float(w @ (n / s)) >= 0.0 else -w)]
        if d.get("thickness_mm"):
            d["thickness_mm"] = round(float(d["thickness_mm"]) * kt, 4)
        if d.get("outline_uv_mm"):
            d["outline_uv_mm"] = [to_uv(p) for p in d["outline_uv_mm"]]
        if d.get("openings_uv_mm"):
            d["openings_uv_mm"] = [[to_uv(p) for p in poly] for poly in d["openings_uv_mm"]]
        if d.get("corner_radius_mm"):
            d["corner_radius_mm"] = float(d["corner_radius_mm"]) * min(ku, kv)
        if d.get("mask") is not None:
            m = np.asarray(d["mask"], dtype=bool)
            cell, (u0, v0), k = float(d.get("cell_mm", 2.0)), d.get("uv_min_mm", (0.0, 0.0)), min(ku, kv)
            if abs(ku - kv) > 1e-9 or abs(shear) > 1e-9:
                corners = [to_uv((float(u0) + a * m.shape[0] * cell, float(v0) + b * m.shape[1] * cell)) for a in (0, 1) for b in (0, 1)]
                a0, a1 = min(c[0] for c in corners), max(c[0] for c in corners)
                b0, b1 = min(c[1] for c in corners), max(c[1] for c in corners)
                ca, cb = np.meshgrid(a0 + (np.arange(int(round((a1 - a0) / (cell * k)))) + 0.5) * cell * k,
                                     b0 + (np.arange(int(round((b1 - b0) / (cell * k)))) + 0.5) * cell * k, indexing="ij")
                pv = cb / kv
                iu = np.floor(((ca - pv * shear) / ku - float(u0)) / cell).astype(int)
                iv = np.floor((pv - float(v0)) / cell).astype(int)
                ok = (iu >= 0) & (iu < m.shape[0]) & (iv >= 0) & (iv < m.shape[1])
                new = np.zeros(ca.shape, dtype=bool)
                new[ok] = m[iu[ok], iv[ok]]
                d["mask"], d["uv_min_mm"] = new.tolist(), [a0, b0]
            else:
                d["uv_min_mm"] = [float(u0) * k, float(v0) * k]
            d["cell_mm"] = cell * k
        return {"wall_data": d}
    return {}


def rescale_spec_geometry(
    spec: "BionicSpec",
    target_size_mm: Optional[Tuple[float, float, float]] = None,
    uniform_factor: Optional[float] = None,
    preserve_bolt_holes: bool = False,
) -> "BionicSpec":
    """Proportionally scale bounding box, zones, and organic strokes to new dimensions."""
    if spec.external_body is not None:
        raise ValueError("Bryły wczytanej z zewnątrz nie skaluje się w projekcie: podaj właściwe units i scale przy wczytaniu.")
    s = spec.model_copy(deep=True)
    bx, by, bz = s.bounding_box_mm
    if uniform_factor is not None and uniform_factor > 0.05:
        sx = sy = sz = float(uniform_factor)
    elif target_size_mm is not None:
        sx = max(0.05, float(target_size_mm[0]) / max(bx, 1.0))
        sy = max(0.05, float(target_size_mm[1]) / max(by, 1.0))
        sz = max(0.05, float(target_size_mm[2]) / max(bz, 1.0))
    else:
        return s

    s_iso = (sx * sy * sz) ** (1.0 / 3.0)
    for a in s.loads.surface_loads:                                                # places on the body move with it; kPa and newtons stay
        for key, f in (("x_mm", sx), ("y_mm", sy), ("z_mm", sz)):
            if getattr(a, key) is not None:
                setattr(a, key, tuple(round(float(v) * f, 4) for v in getattr(a, key)))
    for c in s.loads.load_cases:
        along = sy if "_y" in str(c.pattern) else sx
        c.split_mm = None if c.split_mm is None else float(c.split_mm) * along
        c.x, c.y = None if c.x is None else float(c.x) * sx, None if c.y is None else float(c.y) * sy
        c.radius_mm = float(c.radius_mm) * s_iso
    s.bounding_box_mm = (round(bx * sx, 1), round(by * sy, 1), round(bz * sz, 1))

    new_zones = []
    for z in s.zones:
        r_scale = sy if z.axis == "x" else (sx if z.axis == "y" else 0.5 * (sx + sy))
        h_scale = sx if z.axis == "x" else (sy if z.axis == "y" else sz)
        new_r = z.radius * (sx if z.shape in ("box", "dome", "ellipsoid") else r_scale)
        if (
            preserve_bolt_holes
            and z.shape == "cylinder"
            and z.role in ("anchor", "ground_contact", "load")
            and z.hole_radius > 0.2
        ):
            max_hr = max(0.1, new_r - 0.8) if new_r > 1.0 else max(0.05, new_r * 0.5)
            new_hr = min(z.hole_radius, max_hr)
        else:
            new_hr = z.hole_radius * (sy if z.shape in ("box", "dome", "ellipsoid") else r_scale)
        new_zones.append(
            z.model_copy(
                update={
                    "center": (round(z.center[0] * sx, 2), round(z.center[1] * sy, 2), round(z.center[2] * sz, 2)),
                    "radius": round(max(0.1, new_r), 2),
                    "hole_radius": round(max(0.0, new_hr), 2),
                    "height": round(max(0.1, z.height * h_scale), 2),
                    "rounded_mm": round(min(2000.0, z.rounded_mm * s_iso), 2) if z.rounded_mm > 0 else 0.0,
                    **({"polygon_xy": [
                        (round(p[0] * (sx, sy, sz)[POLYGON_AXES[z.axis][0]], 3), round(p[1] * (sx, sy, sz)[POLYGON_AXES[z.axis][1]], 3))
                        for p in z.polygon_xy
                    ]} if z.polygon_xy else {}),
                }
            )
        )
    s.zones = new_zones

    new_strokes = []
    for st in s.strokes:
        if st.kind == "ring" and len(st.points) >= 2:
            nx, ny, nz = st.points[1]
            n_scaled = (float(nx) / sx, float(ny) / sy, float(nz) / sz)
            n_len = math.sqrt(sum(v * v for v in n_scaled))
            n_normed = (
                tuple(round(v / n_len, 4) for v in n_scaled)  # type: ignore[assignment]
                if n_len > 1e-8
                else st.points[1]
            )
            pts = [
                (round(st.points[0][0] * sx, 2), round(st.points[0][1] * sy, 2), round(st.points[0][2] * sz, 2)),
                n_normed,
            ]
        else:
            pts = [(round(p[0] * sx, 2), round(p[1] * sy, 2), round(p[2] * sz, 2)) for p in st.points]
        new_fy = round(min(25.0, max(0.04, st.flatten_y * (sy / s_iso))), 4)
        new_fz = round(min(5.0, max(0.04, st.flatten_z * (sz / s_iso))), 4)
        new_strokes.append(
            st.model_copy(
                update={
                    "points": pts,
                    "radius_start": round(min(5000.0, max(0.5, st.radius_start * s_iso)), 2),
                    "radius_end": round(min(5000.0, max(0.4, st.radius_end * s_iso)), 2),
                    "flatten_y": new_fy,
                    "flatten_z": new_fz,
                    **_scaled_section(st, sx, sy, sz),
                    **_scaled_panel(st, sx, sy, sz),
                }
            )
        )
    s.strokes = new_strokes

    # Scale shell, blend, hollow wall & pattern wavelength gently, preserving printability bounds
    s.bionic.cortical_shell_mm = round(float(min(200.0, max(1.0, s.bionic.cortical_shell_mm * (s_iso ** 0.45)))), 2)
    s.bionic.organic_blend_radius = round(float(min(250.0, max(1.5, s.bionic.organic_blend_radius * (s_iso ** 0.5)))), 2)
    if float(getattr(s.bionic, "hollow_wall_mm", 0.0)) > 0.05:
        s.bionic.hollow_wall_mm = round(float(min(200.0, max(1.2, s.bionic.hollow_wall_mm * (s_iso ** 0.65)))), 2)
    s.bionic.trabecular_scale_mm = round(float(min(500.0, max(2.0, s.bionic.trabecular_scale_mm * (s_iso ** 0.7)))), 2)
    return s


def _cyl(name, role, center, r, hr=0.0, h=10.0, axis="z", force=(0.0, 0.0, 0.0)) -> FunctionalZone:
    return FunctionalZone(
        name=name, role=role, shape="cylinder", center=center, radius=r, hole_radius=hr,
        height=h, axis=axis, force_vector=force,
    )


def get_ground_contact_zones(spec: BionicSpec) -> List[FunctionalZone]:
    """
    Return zones acting as physical ground-contact supports (explicit `ground_contact` roles,
    or floor-level unbolted `anchor` feet on standing `organic_sculpt` structures like chairs/tables).
    """
    explicit = [z for z in spec.zones if z.role == "ground_contact"]
    if explicit:
        return explicit

    if spec.bionic.archetype != "organic_sculpt" or float(getattr(spec.bionic, "hollow_wall_mm", 0.0)) > 0.05:
        return []

    z_anchors = [
        z for z in spec.zones
        if z.role == "anchor" and z.axis == "z" and float(z.hole_radius) <= 0.35
    ]
    if not z_anchors:
        return []

    bz = float(spec.bounding_box_mm[2]) if len(spec.bounding_box_mm) >= 3 else 100.0
    stroke_zs = [
        float(p[2])
        for st in spec.strokes
        if st.kind != "cutout"
        for p in st.points
    ]
    min_struct_z = min([float(z.center[2]) - float(z.height) * 0.5 for z in z_anchors] + stroke_zs)
    foot_tags = ("stopa", "foot", "pad", "podstawa", "ground", "floor", "noga", "leg")
    out: List[FunctionalZone] = []
    for z in z_anchors:
        z_bot = float(z.center[2]) - float(z.height) * 0.5
        if (z_bot <= min_struct_z + max(12.0, 0.09 * bz)) or any(t in z.name.lower() for t in foot_tags):
            out.append(z)
    return out


def get_ground_plane_z(
    spec: BionicSpec,
    ground_zones: Optional[List[FunctionalZone]] = None,
) -> Optional[float]:
    """Compute the common horizontal ground contact plane Z [mm] inside the domain bounding box."""
    gzs = ground_zones if ground_zones is not None else get_ground_contact_zones(spec)
    if not gzs:
        return None
    raw_z = min(float(z.center[2]) - float(z.height) * 0.5 for z in gzs)
    bz = float(spec.bounding_box_mm[2]) if len(spec.bounding_box_mm) >= 3 else 100.0
    return float(max(-bz * 0.55, min(bz * 0.85, raw_z)))


def _load_preset_json(filename: str) -> BionicSpec:
    """Load and validate a packaged preset JSON spec from biotopo/presets/."""
    preset_path = Path(__file__).resolve().parent / "presets" / filename
    data = json.loads(preset_path.read_text(encoding="utf-8"))
    return BionicSpec.model_validate(data)


PRESETS: Dict[str, BionicSpec] = {
    "femur_cantilever": BionicSpec(
        project_name="Wspornik_Kosc_Udowa",
        description="Wspornik ścienny: 2 śruby M5 w ścianie, obciążenie 250 N na końcu ramienia.",
        bounding_box_mm=(110.0, 40.0, 70.0),
        zones=[
            _cyl("kotwa_gorna_M5", "anchor", (-49.0, 0.0, 24.0), 7.5, 2.7, 10.0, "x"),
            _cyl("kotwa_dolna_M5", "anchor", (-49.0, 0.0, -24.0), 7.5, 2.7, 10.0, "x"),
            _cyl("ucho_obciazenia_M6", "load", (44.0, 0.0, -14.0), 8.5, 3.2, 14.0, "y", (0.0, 0.0, -250.0)),
        ],
        bionic=BionicParameters(volume_fraction=0.18, bio_pattern="solid", cortical_shell_mm=1.6),
        material="petg",
        print_material="petg",
        optimizer=OptimizerSettings(method="bone_remodeling"),
        ai_reasoning=(
            "Jak szyjka kości udowej: optymalizacja przebudowy kości (prawo Wolffa) tworzy pas rozciągany "
            "u góry i ściskany u dołu, połączone beleczkami ukośnymi wzdłuż trajektorii naprężeń."
        ),
    ),
    "arboreal_drone_mount": BionicSpec(
        project_name="Korzen_Uchwyt_Drona",
        description="Łoże silnika na 4 śruby M4 – przeciążenia 6 g podczas manewrów.",
        bounding_box_mm=(84.0, 84.0, 40.0),
        zones=[
            _cyl("baza_M4_1", "anchor", (-32.0, -32.0, -15.0), 6.0, 2.2, 8.0),
            _cyl("baza_M4_2", "anchor", (32.0, -32.0, -15.0), 6.0, 2.2, 8.0),
            _cyl("baza_M4_3", "anchor", (-32.0, 32.0, -15.0), 6.0, 2.2, 8.0),
            _cyl("baza_M4_4", "anchor", (32.0, 32.0, -15.0), 6.0, 2.2, 8.0),
            _cyl("piasta_silnika", "load", (0.0, 0.0, 14.0), 13.0, 5.0, 8.0, "z", (40.0, 0.0, 180.0)),
        ],
        bionic=BionicParameters(volume_fraction=0.14, bio_pattern="solid", cortical_shell_mm=1.2),
        material="pa_cf",
        print_material="pa_cf",
        loads=LoadSettings(dynamic_factor=6.0, load_combination="simultaneous"),
        optimizer=OptimizerSettings(method="sko_tree"),
        ai_reasoning=(
            "Metoda SKO (Mattheck) naśladuje przebudowę kości: materiał zostaje tam, gdzie naprężenie "
            "jest wysokie, i zanika tam, gdzie jest niskie – powstają rozgałęzione 'korzenie' do 4 kotew."
        ),
    ),
    "gyroid_aero_bridge": BionicSpec(
        project_name="Most_Lukowy_Gyroid",
        description="Łącznik mostowy podparty na 2 sworzniach, obciążenie centralne 400 N, wnętrze gyroid.",
        bounding_box_mm=(130.0, 36.0, 56.0),
        zones=[
            _cyl("sworzen_lewy", "anchor", (-56.0, 0.0, -18.0), 8.0, 3.2, 36.0, "y"),
            _cyl("sworzen_prawy", "anchor", (56.0, 0.0, -18.0), 8.0, 3.2, 36.0, "y"),
            _cyl("korona_obciazenia", "load", (0.0, 0.0, 18.0), 10.0, 4.0, 36.0, "y", (0.0, 0.0, -400.0)),
        ],
        bionic=BionicParameters(volume_fraction=0.22, bio_pattern="gyroid", cortical_shell_mm=1.6, trabecular_scale_mm=6.0),
        material="pa12_sls",
        print_material="pa12_sls",
        optimizer=OptimizerSettings(method="simp"),
        ai_reasoning="Klasyczny SIMP tworzy łuk z wieszakami (jak most łukowy); grube pręty wypełnia gyroid TPMS.",
    ),
    "bionic_house_1p_bath": BionicSpec(
        project_name="Dom_Bioniczny_1P_Lazienka",
        description=(
            "Mikrodom: salon + łazienka, model 1:50 (rzeczywiście ~7.5 × 5 m). Ciężar własny betonu, śnieg 1.2 kPa, "
            "wiatr 0.6 kPa z obu stron. Żebra powłoki wyznacza MES – jak unerwienie liścia Victoria amazonica."
        ),
        bounding_box_mm=(150.0, 100.0, 62.0),
        zones=[
            FunctionalZone(name="salon", role="room_cavity", shape="dome", center=(-20.0, 0.0, 0.0),
                           radius=40.0, hole_radius=36.0, height=50.0),
            FunctionalZone(name="lazienka", role="room_cavity", shape="dome", center=(42.0, 4.0, 0.0),
                           radius=22.0, hole_radius=21.0, height=42.0),
            _cyl("drzwi_wejsciowe", "opening", (-20.0, -38.0, -14.0), 11.0, 11.0, 30.0, "y"),
            _cyl("przejscie_lazienka", "opening", (18.0, 3.0, -15.0), 9.0, 9.0, 30.0, "x"),
            _cyl("okno_salon", "opening", (-50.0, -18.0, -4.0), 8.0, 8.0, 30.0, "y"),
            _cyl("okno_ogrod", "opening", (-22.0, 36.0, -4.0), 10.0, 10.0, 30.0, "y"),
            _cyl("okno_lazienka", "opening", (62.0, 4.0, -4.0), 6.0, 6.0, 24.0, "x"),
            _cyl("swietlik", "opening", (-20.0, 0.0, 24.0), 8.0, 8.0, 24.0, "z"),
            _cyl("fundament_salon", "anchor", (-20.0, 0.0, -26.6), 44.0, 0.0, 2.4, "z"),             # in the floor: without supports no check could say anything
            _cyl("fundament_lazienka", "anchor", (42.0, 4.0, -26.6), 23.0, 0.0, 2.4, "z"),
        ],
        bionic=BionicParameters(
            archetype="bionic_architecture", volume_fraction=0.35, bio_pattern="plant_venation", cortical_shell_mm=2.4,
        ),
        material="concrete_3dp",
        print_material="pla",
        loads=LoadSettings(model_scale=50.0, snow_kpa=1.2, wind_kpa=0.6, wind_dir_deg=90.0),
        optimizer=OptimizerSettings(method="simp", rib_side="outside", max_iterations=40),
        ai_reasoning=(
            "Powłoka wewnętrzna (sufit pomieszczeń) jest ciągła, a MES wyznacza zewnętrzne żebra przenoszące "
            "ciężar własny, śnieg i wiatr do fundamentu – podobnie jak żebra na spodzie liścia Victoria amazonica."
        ),
    ),
    "hall_leaf_veins": _load_preset_json("hall_leaf_veins.json"),
    "house_on_a_tree": _load_preset_json("house_on_a_tree.json"),
    "leaf_chair": _load_preset_json("leaf_chair.json"),
    "bionic_gazebo_5p": _load_preset_json("bionic_gazebo_5p.json"),
    "bionic_chair": _load_preset_json("bionic_chair.json"),
    "bionic_bauble_kociorozek": _load_preset_json("bionic_bauble_kociorozek.json"),
    "bionic_coral_lamp": _load_preset_json("bionic_coral_lamp.json"),
    "bionic_headphone_stand": _load_preset_json("bionic_headphone_stand.json"),
    "formwork_cf_epoxy_beam": BionicSpec(
        project_name="Szalunek_Belka_Epoksyd_CF",
        description=(
            "Wspornik kompozytowy w szalunku traconym (PETG): zamknięta skorupa zalewana żywicą epoksydową 2K "
            "z 12% ciętego włókna węglowego oraz kanałami pod pręty CFRP Ø6 mm wzdłuż pasm nośnych."
        ),
        bounding_box_mm=(120.0, 42.0, 64.0),
        zones=[
            _cyl("kotwa_gorna_M5", "anchor", (-52.0, 0.0, 20.0), 8.5, 2.7, 12.0, "x"),
            _cyl("kotwa_dolna_M5", "anchor", (-52.0, 0.0, -20.0), 8.5, 2.7, 12.0, "x"),
            _cyl("ucho_obciazenia_M6", "load", (48.0, 0.0, -10.0), 9.5, 3.2, 16.0, "y", (0.0, 0.0, -450.0)),
        ],
        bionic=BionicParameters(
            archetype="mechanical_bracket",
            construction_mode="solid_shell",
            bio_pattern="solid",
            volume_fraction=0.34,
            cortical_shell_mm=2.2,
            organic_blend_radius=7.5,
            smoothing_iterations=6,
            flat_base_cut=True,
            design_scope="print_3d",
            print_structure_mode="formwork_fill",
            formwork=FormworkSettings(
                enabled=True,
                mode="stay_in_place",
                fill_material="epoxy_resin",
                reinforcement="chopped_carbon_fiber",
                reinforcement_pct=12.0,
                wall_mm=3.2,                      # 2.4 left 2.6 of 2.5 at the pouring funnel, on a grid too coarse to be sure
                auto_wall_thickness=False,
                dimension_reference="outer",
                pour_axis="+z",
                pour_port_mm=14.0,
                add_pour_funnel=True,
                vent_hole_mm=4.0,
                num_vents=2,
                internal_ties=False,
                inner_grip=True,
                rebar_channels=True,
                rebar_diameter_mm=6.0,
                use_composite_in_fem=True,
            ),
        ),
        material="petg",
        print_material="petg",
        optimizer=OptimizerSettings(method="stress_constrained", target_safety_factor=2.5),
        ai_reasoning=(
            "Szalunek tracony PETG tworzy szczelną formę z lejkiem zalewowym, 2 odpowietrznikami i przelotowymi "
            "kanałami pod pręty węglowe CFRP — po zalaniu żywicą epoksydową + CF tworzy monolityczną belkę kompozytową."
        ),
    ),
    "formwork_concrete_column": BionicSpec(
        project_name="Forma_Kolumna_Beton_UHPC",
        description=(
            "Kolumna bioniczna odlewana w rozbieralnej 2-częściowej formie drukowanej 3D (PETG) pod beton UHPC "
            "zbrojony włóknem bazaltowym/szklanym, z kołkami pozycjonującymi i kanałem wlewowym."
        ),
        bounding_box_mm=(96.0, 96.0, 120.0),
        zones=[
            _cyl("stopa_baza", "ground_contact", (0.0, 0.0, -52.0), 34.0, 0.0, 10.0, "z"),
            _cyl("glowica_obciazenie", "load", (0.0, 0.0, 50.0), 24.0, 0.0, 12.0, "z", (0.0, 0.0, -1800.0)),
        ],
        bionic=BionicParameters(
            archetype="botanical_column",
            construction_mode="solid_shell",
            bio_pattern="solid",
            volume_fraction=0.38,
            cortical_shell_mm=3.0,
            organic_blend_radius=9.0,
            smoothing_iterations=6,
            flat_base_cut=True,
            design_scope="print_3d",
            print_structure_mode="formwork_fill",
            formwork=FormworkSettings(
                enabled=True,
                mode="removable_mold",
                fill_material="uhpc_concrete",
                reinforcement="basalt_fiber",
                reinforcement_pct=8.0,
                wall_mm=3.0,
                auto_wall_thickness=True,
                dimension_reference="outer",
                pour_axis="+z",
                pour_port_mm=22.0,
                add_pour_funnel=True,
                vent_hole_mm=5.0,
                num_vents=2,
                mold_style="contoured",
                mold_wall_mm=8.0,
                parting_clearance_mm=0.25,
                use_composite_in_fem=True,
            ),
        ),
        material="petg",
        print_material="petg",
        optimizer=OptimizerSettings(method="bone_remodeling", target_safety_factor=2.5),
        ai_reasoning=(
            "Dwuczęściowa rozbieralna forma profilowana dokładnie wokół bionicznej kolumny, z wlewem górnym Ø22 mm "
            "dla betonu UHPC + włókna bazaltowego oraz 4 zamkami pozycjonującymi połówki A i B."
        ),
    ),
}


PRESET_CATEGORIES: Dict[str, Dict[str, Any]] = {
    "leaf_chair": {
        "category": "sculpt",
        "icon": "🍃",
        "label_pl": "Krzesło jak liść",
        "label_en": "Leaf Chair",
    },
    "hall_leaf_veins": {
        "category": "architecture",
        "icon": "🏛️",
        "label_pl": "Hala 20 × 40 m",
        "label_en": "Hall 20 × 40 m",
    },
    "house_on_a_tree": {
        "category": "architecture",
        "icon": "🌳",
        "label_pl": "Dom na drzewie",
        "label_en": "House on a Tree",
    },
    "femur_cantilever": {
        "category": "mechanics",
        "icon": "🦴",
        "label_pl": "Wspornik (Kość Udowa)",
        "label_en": "Femur Cantilever",
    },
    "arboreal_drone_mount": {
        "category": "mechanics",
        "icon": "🌿",
        "label_pl": "Łoże Drona (Korzeń)",
        "label_en": "Arboreal Drone Mount",
    },
    "gyroid_aero_bridge": {
        "category": "mechanics",
        "icon": "🌀",
        "label_pl": "Mostek Gyroid (Lotniczy)",
        "label_en": "Gyroid Aero Bridge",
    },
    "bionic_chair": {
        "category": "sculpt",
        "icon": "🪑",
        "label_pl": "Krzesło Bionik Max",
        "label_en": "Bionic Chair Max",
    },
    "bionic_bauble_kociorozek": {
        "category": "sculpt",
        "icon": "🎄",
        "label_pl": "Bombka Kocio-Rożek",
        "label_en": "Cat-Unicorn Bauble",
    },
    "bionic_coral_lamp": {
        "category": "sculpt",
        "icon": "🏮",
        "label_pl": "Lampa Koralowa Voronoi",
        "label_en": "Coral Voronoi Lamp",
    },
    "bionic_headphone_stand": {
        "category": "sculpt",
        "icon": "🎧",
        "label_pl": "Stojak na Słuchawki",
        "label_en": "Bionic Headphone Stand",
    },
    "bionic_gazebo_5p": {
        "category": "architecture",
        "icon": "⛱️",
        "label_pl": "Altana Bioniczna (5 osób)",
        "label_en": "Bionic Gazebo (5-Person)",
    },
    "bionic_house_1p_bath": {
        "category": "architecture",
        "icon": "🏠",
        "label_pl": "Dom Kopułowy 1P",
        "label_en": "Bionic Dome House",
    },
    "formwork_cf_epoxy_beam": {
        "category": "formwork",
        "icon": "🧪",
        "label_pl": "Szalunek Belka Epoksyd+CF",
        "label_en": "Formwork Epoxy+CF Beam",
    },
    "formwork_concrete_column": {
        "category": "formwork",
        "icon": "🧱",
        "label_pl": "Forma 2-cz. Kolumna UHPC",
        "label_en": "2-Part UHPC Column Mold",
    },
}

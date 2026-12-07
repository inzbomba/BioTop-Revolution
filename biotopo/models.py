"""Data models and nature-inspired presets for BioTopo Studio.

Units in the spec: geometry in *model* millimetres. `loads.model_scale` converts the model
to real size (e.g. 50 => model 1:50) - gravity effects scale with real size, so a 1:50 house
model is analysed as a real house.
"""

from __future__ import annotations
import math
from typing import Any, Dict, List, Literal, Optional, Tuple
from pydantic import BaseModel, Field, field_validator, model_validator


class FunctionalZone(BaseModel):
    """Mechanical, structural body, or architectural functional zone."""

    name: str = Field(default="zone_1")
    role: Literal["anchor", "ground_contact", "load", "keep_out", "room_cavity", "opening", "solid_body"] = Field(
        default="anchor",
        description=(
            "anchor = fixed support, ground_contact = floor/ground support pad distributing load onto the ground, "
            "load = force application pad, keep_out = void (no material), "
            "solid_body = structural mass block/dome/shell volume, "
            "room_cavity = interior room (architecture), opening = door/window cut through the shell"
        ),
    )
    shape: Literal["cylinder", "sphere", "box", "dome", "ellipsoid"] = Field(default="cylinder")
    center: Tuple[float, float, float] = Field(default=(0.0, 0.0, 0.0))
    radius: float = Field(default=8.0, gt=0.0, description="Outer radius / half-width X [mm]")
    hole_radius: float = Field(default=0.0, ge=0.0, description="Bolt hole radius (or Y half-axis for box/dome/ellipsoid) [mm]")
    height: float = Field(default=10.0, gt=0.0, description="Height along the axis [mm]")
    axis: Literal["x", "y", "z"] = Field(default="z")
    rounded_mm: float = Field(default=0.0, ge=0.0, le=2000.0, description="Optional edge rounding radius for box [mm]")
    force_vector: Tuple[float, float, float] = Field(
        default=(0.0, 0.0, -100.0), description="Force [N] for role == 'load' (real-world value)"
    )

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
        }
        return aliases.get(str(v).lower().strip(), v) if isinstance(v, str) else v

    @field_validator("shape", mode="before")
    @classmethod
    def _alias_shape(cls, v: str) -> str:
        aliases = {"cube": "box", "rect": "box", "block": "box", "capsule": "cylinder", "tube": "cylinder"}
        return aliases.get(str(v).lower().strip(), v) if isinstance(v, str) else v


class OrganicStroke(BaseModel):
    """Smooth parametric 3D organic limb, spine, lofted plate, oriented ring, or cutout for freeform & bionic designs."""

    name: str = Field(default="limb_1")
    kind: Literal["spine", "ring", "cutout", "plate"] = Field(
        default="spine",
        description=(
            "spine = smooth tapered curve/branch; ring = torus loop (points[0]=center, optional points[1]=normal vector); "
            "plate = flat/beveled wide loft ribbon along polyline; cutout = smooth subtraction"
        ),
    )
    points: List[Tuple[float, float, float]] = Field(
        default_factory=lambda: [(-30.0, 0.0, 0.0), (0.0, 0.0, 5.0), (30.0, 0.0, 0.0)],
        min_length=1,
        description="2 to 8 control points [mm] defining the organic path (or center [+ normal vector] for ring)",
    )
    radius_start: float = Field(default=5.0, ge=0.5, le=5000.0, description="Radius / half-width at start (or major radius for ring)")
    radius_end: float = Field(default=3.5, ge=0.4, le=5000.0, description="Radius / half-width at end (or tube radius for ring)")
    flatten_z: float = Field(default=1.0, ge=0.04, le=5.0, description="<1.0 flattens Z thickness (handles, blades, panels)")
    flatten_y: float = Field(default=1.0, ge=0.04, le=5.0, description="<1.0 flattens Y")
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
        if self.kind != "ring" and len(self.points) < 2:
            raise ValueError(f"Krzywa '{self.name}' (kind={self.kind}) wymaga co najmniej 2 punktów kontrolnych.")
        return self


class LoadSettings(BaseModel):
    """Physical environment: gravity, environmental loads, scale."""

    gravity_g: float = Field(default=1.0, ge=0.0, le=20.0, description="Gravity in multiples of 9.81 m/s^2")
    gravity_dir: Tuple[float, float, float] = Field(default=(0.0, 0.0, -1.0))
    dynamic_factor: float = Field(
        default=1.0, ge=0.1, le=20.0, description="Multiplier for gravity + point loads (impact, acceleration)"
    )
    snow_kpa: float = Field(default=0.0, ge=0.0, le=10.0, description="Snow / roof load [kPa] (architecture)")
    wind_kpa: float = Field(default=0.0, ge=0.0, le=5.0, description="Wind pressure [kPa], both directions")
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


class OptimizerSettings(BaseModel):
    method: Literal["simp", "stress_constrained", "bone_remodeling", "sko_tree", "auto_supreme", "hybrid_mix"] = Field(
        default="simp",
        description=(
            "simp = classic compliance minimisation (OC); "
            "stress_constrained = Von Mises stress-driven SIMP targeting target_safety_factor; "
            "bone_remodeling = Huiskes strain-energy remodeling with lazy zone (Wolff's law); "
            "sko_tree = Mattheck Soft-Kill-Option, stress-driven growth like trees/bones; "
            "auto_supreme = adaptive fusion of all 4 biological/FEM optimization laws; "
            "hybrid_mix = custom weighted blend of checked methods_mix"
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


class FormworkSettings(BaseModel):
    enabled: bool = Field(
        default=False,
        description="Enable formwork / casting shell mode (hollow shell or 2-part mold for liquid/composite fill)",
    )
    mode: Literal["stay_in_place", "peel_away", "removable_mold"] = Field(
        default="stay_in_place",
        description="stay_in_place (lost composite shell), peel_away (break-away V-groove shell), removable_mold (2-part split mold)",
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
    bionic_flair: float = Field(
        default=0.55,
        ge=0.0,
        le=1.0,
        description="Bionic sculptural expressiveness & AI architectural imagination (0=restrained CAD, 0.55=balanced bionic, 1=avant-garde organic sculpture)",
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
    volume_fraction: float = Field(default=0.28, ge=0.05, le=0.9, description="Material fraction of design domain")
    cortical_shell_mm: float = Field(default=1.8, ge=0.4, le=200.0, description="Shell thickness kept around infill")
    trabecular_scale_mm: float = Field(default=7.5, ge=2.0, le=500.0, description="Cell/vein spacing [mm]")
    trabecular_porosity: float = Field(default=0.42, ge=0.0, le=0.85, description="Porosity / rib relief depth")
    organic_blend_radius: float = Field(default=8.0, ge=1.5, le=250.0, description="Smooth SDF blend radius [mm]")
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

    @model_validator(mode="after")
    def _sync_manufacturing_flags(self) -> "BionicParameters":
        if self.print_structure_mode == "formwork_fill":
            self.formwork.enabled = True
            self.design_scope = "print_3d"
        elif self.formwork.enabled and self.print_structure_mode == "auto":
            self.print_structure_mode = "formwork_fill"
            self.design_scope = "print_3d"
        return self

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


class BionicSpec(BaseModel):
    project_name: str = Field(default="Bionic_Part")
    description: str = Field(default="")
    bounding_box_mm: Tuple[float, float, float] = Field(default=(100.0, 50.0, 60.0))

    @model_validator(mode="before")
    @classmethod
    def _migrate_legacy_spec_keys(cls, data: Any) -> Any:
        if isinstance(data, dict) and "bounding_box_mm" not in data and "domain_bounds_mm" in data:
            copied = dict(data)
            copied["bounding_box_mm"] = copied["domain_bounds_mm"]
            return copied
        return data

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
    ai_reasoning: Optional[str] = None


def rescale_spec_geometry(
    spec: "BionicSpec",
    target_size_mm: Optional[Tuple[float, float, float]] = None,
    uniform_factor: Optional[float] = None,
    preserve_bolt_holes: bool = False,
) -> "BionicSpec":
    """Proportionally scale bounding box, zones, and organic strokes to new dimensions."""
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
        new_fy = round(min(5.0, max(0.04, st.flatten_y * (sy / s_iso))), 4)
        new_fz = round(min(5.0, max(0.04, st.flatten_z * (sz / s_iso))), 4)
        new_strokes.append(
            st.model_copy(
                update={
                    "points": pts,
                    "radius_start": round(min(5000.0, max(0.5, st.radius_start * s_iso)), 2),
                    "radius_end": round(min(5000.0, max(0.4, st.radius_end * s_iso)), 2),
                    "flatten_y": new_fy,
                    "flatten_z": new_fz,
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
            "Metoda SKO (Mattheck) naśladuje wzrost drzew i kości: materiał narasta tam, gdzie naprężenie "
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
    "victoria_leaf_pavilion": BionicSpec(
        project_name="Kolumna_Drzewiasta_Lisc_Wiktorii",
        description=(
            "Bioniczna kolumna i wspornik kielichowy inspirowany łodygą bambusa, koroną drzewa (dendryty) "
            "oraz promienistym unerwieniem liścia Victoria amazonica."
        ),
        bounding_box_mm=(104.0, 104.0, 76.0),
        zones=[
            _cyl("stopa_korzeniowa_centralna", "anchor", (0.0, 0.0, -30.0), 18.0, 4.2, 10.0, "z"),
            _cyl("galez_nosna_NW", "load", (-28.0, -28.0, 26.0), 11.0, 2.7, 8.0, "z", (0.0, 0.0, -180.0)),
            _cyl("galez_nosna_NE", "load", (28.0, -28.0, 26.0), 11.0, 2.7, 8.0, "z", (0.0, 0.0, -180.0)),
            _cyl("galez_nosna_SW", "load", (-28.0, 28.0, 26.0), 11.0, 2.7, 8.0, "z", (0.0, 0.0, -180.0)),
            _cyl("galez_nosna_SE", "load", (28.0, 28.0, 26.0), 11.0, 2.7, 8.0, "z", (0.0, 0.0, -180.0)),
        ],
        bionic=BionicParameters(
            archetype="botanical_column",
            bio_pattern="arboreal_canopy",
            volume_fraction=0.32,
            cortical_shell_mm=2.0,
            trabecular_scale_mm=9.0,
        ),
        material="wood_composite",
        print_material="pla",
        loads=LoadSettings(gravity_g=1.0, dynamic_factor=1.5),
        optimizer=OptimizerSettings(method="sko_tree"),
        ai_reasoning=(
            "Metoda SKO (Mattheck) oraz rozgałęzienie dendrytyczne tworzą pień rozdzielający się w 4 konary "
            "wzdłuż głównych trajektorii ściskania z unerwieniem liścia Victoria amazonica."
        ),
    ),
    "bionic_back_scratcher": BionicSpec(
        project_name="Drapaczka_Bioniczna",
        description=(
            "Ergonomiczna drapaczka do pleców (220 mm pod druk 3D) wzorowana na łodydze bambusa, "
            "kręgosłupie i pazurach drapieżnego ptaka – z oczkiem do zawieszenia i 5 zaokrąglonymi palcami."
        ),
        bounding_box_mm=(220.0, 56.0, 34.0),
        zones=[
            _cyl("uchwyt_dlon", "anchor", (-72.0, 0.0, 0.0), 9.0, 0.0, 14.0, "z"),
            _cyl("nacisk_pazury", "load", (84.0, 0.0, -5.0), 12.0, 0.0, 8.0, "z", (0.0, 0.0, 35.0)),
        ],
        strokes=[
            OrganicStroke(
                name="uchwyt_glowny",
                kind="spine",
                points=[(-86.0, 0.0, 0.0), (-45.0, 0.0, 3.0), (10.0, 0.0, -2.0), (58.0, 0.0, 5.0), (74.0, 0.0, 7.0)],
                radius_start=6.8,
                radius_end=4.6,
                flatten_z=0.58,
            ),
            OrganicStroke(
                name="oczko_zawieszka",
                kind="ring",
                points=[(-94.0, 0.0, 0.0)],
                radius_start=8.5,
                radius_end=2.8,
                flatten_z=0.85,
            ),
            OrganicStroke(
                name="nasada_dloni",
                kind="spine",
                points=[(66.0, -10.0, 6.0), (74.0, 0.0, 7.0), (66.0, 10.0, 6.0)],
                radius_start=3.6,
                radius_end=3.6,
                flatten_z=0.6,
            ),
            OrganicStroke(
                name="pazur_1",
                kind="spine",
                points=[(69.0, -12.0, 6.0), (88.0, -18.0, 3.0), (96.0, -19.5, -7.5)],
                radius_start=2.8,
                radius_end=1.4,
            ),
            OrganicStroke(
                name="pazur_2",
                kind="spine",
                points=[(71.0, -6.0, 6.5), (91.0, -9.0, 3.5), (99.0, -10.0, -7.5)],
                radius_start=2.8,
                radius_end=1.4,
            ),
            OrganicStroke(
                name="pazur_3_srodkowy",
                kind="spine",
                points=[(72.0, 0.0, 7.0), (93.0, 0.0, 3.8), (101.0, 0.0, -7.5)],
                radius_start=3.0,
                radius_end=1.5,
            ),
            OrganicStroke(
                name="pazur_4",
                kind="spine",
                points=[(71.0, 6.0, 6.5), (91.0, 9.0, 3.5), (99.0, 10.0, -7.5)],
                radius_start=2.8,
                radius_end=1.4,
            ),
            OrganicStroke(
                name="pazur_5",
                kind="spine",
                points=[(69.0, 12.0, 6.0), (88.0, 18.0, 3.0), (96.0, 19.5, -7.5)],
                radius_start=2.8,
                radius_end=1.4,
            ),
        ],
        bionic=BionicParameters(
            archetype="organic_sculpt",
            bio_pattern="bamboo_nodes",
            volume_fraction=0.36,
            cortical_shell_mm=1.8,
            trabecular_scale_mm=8.0,
            trabecular_porosity=0.28,
            organic_blend_radius=4.5,
            smoothing_iterations=8,
        ),
        material="petg",
        print_material="petg",
        loads=LoadSettings(gravity_g=1.0, dynamic_factor=1.0),
        optimizer=OptimizerSettings(method="simp"),
        ai_reasoning=(
            "Profil trzonka spłaszczony (flatten_z=0.58) z węzłami bambusowymi zwiększa sztywność zginania "
            "przy minimalnej masie, a 5 wygiętych palców o zaokrąglonych końcach drukuje się łatwo na boku bez podpór."
        ),
    ),
    "openwork_voronoi_cantilever": BionicSpec(
        project_name="Kratownica_Azurowa_Voronoi",
        description=(
            "Ażurowy wspornik bioniczny 200 mm z otwartą kratownicą Voronoi 3D / beleczkami naprężeń "
            "zoptymalizowany pod PA12-CF / Creality K1 (ultralekka konstrukcja bez pustych zamkniętych komór)."
        ),
        bounding_box_mm=(200.0, 48.0, 96.0),
        zones=[
            _cyl("baza_gorna_M8", "anchor", (-80.0, 0.0, 26.0), 14.0, 4.2, 48.0, "y"),
            _cyl("baza_dolna_M8", "anchor", (-80.0, 0.0, -26.0), 14.0, 4.2, 48.0, "y"),
            _cyl("strefa_odciazenia", "keep_out", (-10.0, 0.0, -4.0), 18.0, 0.0, 56.0, "y"),
            _cyl("uchwyt_obciazenia", "load", (78.0, 0.0, -14.0), 15.0, 5.2, 48.0, "y", (0.0, 0.0, -520.0)),
        ],
        bionic=BionicParameters(
            archetype="mechanical_bracket",
            construction_mode="openwork_lattice",
            bio_pattern="voronoi_truss",
            volume_fraction=0.34,
            cortical_shell_mm=1.8,
            trabecular_scale_mm=12.0,
            trabecular_porosity=0.52,
            organic_blend_radius=6.0,
            smoothing_iterations=10,
        ),
        material="pa_cf",
        print_material="pa_cf",
        loads=LoadSettings(gravity_g=1.5, dynamic_factor=1.4),
        optimizer=OptimizerSettings(method="bone_remodeling"),
        ai_reasoning=(
            "Otwarta na wylot sieć Voronoi 3D (bez zaślepionej skóry zewnętrznej) wzmocniona pasmem "
            "rozciągano-ściskanym wzdłuż głównych trajektorii MES redukuje masę i ułatwia druk/odpylanie."
        ),
    ),
    "bionic_chair": BionicSpec(
        project_name="Krzeslo_Bioniczne",
        description=(
            "Ergonomiczny fotel / krzesło bioniczne (skala prototypowa 140×128×188 mm dla wysokiej precyzji siatki): "
            "smukła, anatomiczna muszla siedziska (rant podkolanowy waterfall + profilowane podparcie bioder) i oparcia typu S "
            "z czystą powierzchnią A-surface od frontu, oknem lędźwiowym, opływowymi podłokietnikami, żebrami wzmacniającymi "
            "wyłącznie na rewersie B-surface oraz 4 smukłymi łukowymi odnogami korzeniowymi zakończonymi płaskimi stopami styku z podłożem."
        ),
        bounding_box_mm=(140.0, 128.0, 188.0),
        zones=[
            _cyl("stopa_przod_lewa", "ground_contact", (-39.0, -37.0, -86.5), 7.2, 0.0, 5.0, "z"),
            _cyl("stopa_przod_prawa", "ground_contact", (39.0, -37.0, -86.5), 7.2, 0.0, 5.0, "z"),
            _cyl("stopa_tyl_lewa", "ground_contact", (-41.0, 39.0, -86.5), 7.6, 0.0, 5.0, "z"),
            _cyl("stopa_tyl_prawa", "ground_contact", (41.0, 39.0, -86.5), 7.6, 0.0, 5.0, "z"),
            _cyl("obciazenie_siedziska", "load", (0.0, -8.0, -11.0), 30.0, 0.0, 5.5, "z", (0.0, -95.0, -750.0)),
            _cyl("obciazenie_oparcia", "load", (0.0, 41.0, 44.0), 21.0, 0.0, 5.5, "y", (0.0, 140.0, -50.0)),
        ],
        strokes=[
            OrganicStroke(
                name="siedzisko_muszla",
                kind="plate",
                points=[
                    (0.0, -39.0, -21.0),
                    (0.0, -26.0, -13.0),
                    (0.0, -2.0, -14.0),
                    (0.0, 22.0, -12.0),
                    (0.0, 32.0, -8.5),
                ],
                radius_start=39.0,
                radius_end=34.0,
                flatten_y=0.95,
                flatten_z=0.068,
            ),
            OrganicStroke(
                name="oparcie_muszla",
                kind="plate",
                points=[
                    (0.0, 30.0, -10.5),
                    (0.0, 36.0, 10.0),
                    (0.0, 42.0, 34.0),
                    (0.0, 45.0, 60.0),
                    (0.0, 40.0, 84.0),
                ],
                radius_start=35.0,
                radius_end=30.0,
                flatten_y=0.96,
                flatten_z=0.072,
            ),
            OrganicStroke(
                name="okno_ledzwiowe",
                kind="cutout",
                points=[(0.0, 20.0, 22.0), (0.0, 56.0, 24.0)],
                radius_start=10.5,
                radius_end=10.5,
            ),
            OrganicStroke(
                name="korzen_przod_lewy",
                kind="spine",
                points=[(-39.0, -37.0, -83.5), (-33.0, -27.0, -50.0), (-25.0, -16.0, -14.0)],
                radius_start=4.8,
                radius_end=5.8,
            ),
            OrganicStroke(
                name="korzen_przod_prawy",
                kind="spine",
                points=[(39.0, -37.0, -83.5), (33.0, -27.0, -50.0), (25.0, -16.0, -14.0)],
                radius_start=4.8,
                radius_end=5.8,
            ),
            OrganicStroke(
                name="korzen_tyl_lewy",
                kind="spine",
                points=[(-41.0, 39.0, -83.5), (-35.0, 31.0, -48.0), (-26.0, 24.0, -10.5)],
                radius_start=5.0,
                radius_end=6.0,
            ),
            OrganicStroke(
                name="korzen_tyl_prawy",
                kind="spine",
                points=[(41.0, 39.0, -83.5), (35.0, 31.0, -48.0), (26.0, 24.0, -10.5)],
                radius_start=5.0,
                radius_end=6.0,
            ),
            OrganicStroke(
                name="podlokietnik_lewy",
                kind="spine",
                points=[(-34.0, -22.0, -12.5), (-40.0, -2.0, 12.0), (-37.0, 20.0, 21.0), (-30.0, 38.0, 29.0)],
                radius_start=3.6,
                radius_end=4.0,
            ),
            OrganicStroke(
                name="podlokietnik_prawy",
                kind="spine",
                points=[(34.0, -22.0, -12.5), (40.0, -2.0, 12.0), (37.0, 20.0, 21.0), (30.0, 38.0, 29.0)],
                radius_start=3.6,
                radius_end=4.0,
            ),
            OrganicStroke(
                name="luk_sklepieniowy_lewy",
                kind="spine",
                points=[(-34.0, -29.0, -50.0), (-21.0, -2.0, -16.0), (-35.0, 31.0, -48.0)],
                radius_start=3.8,
                radius_end=3.8,
            ),
            OrganicStroke(
                name="luk_sklepieniowy_prawy",
                kind="spine",
                points=[(34.0, -29.0, -50.0), (21.0, -2.0, -16.0), (35.0, 31.0, -48.0)],
                radius_start=3.8,
                radius_end=3.8,
            ),
            OrganicStroke(
                name="zebro_tylne_lewe",
                kind="spine",
                points=[(-24.0, 29.0, -10.0), (-25.0, 41.0, 10.0), (-21.0, 46.5, 36.0)],
                radius_start=3.8,
                radius_end=3.0,
            ),
            OrganicStroke(
                name="zebro_tylne_prawe",
                kind="spine",
                points=[(24.0, 29.0, -10.0), (25.0, 41.0, 10.0), (21.0, 46.5, 36.0)],
                radius_start=3.8,
                radius_end=3.0,
            ),
        ],
        bionic=BionicParameters(
            archetype="organic_sculpt",
            construction_mode="solid_shell",
            bio_pattern="plant_venation",
            volume_fraction=0.28,
            cortical_shell_mm=2.2,
            trabecular_scale_mm=10.5,
            trabecular_porosity=0.28,
            organic_blend_radius=4.5,
            smoothing_iterations=7,
            flat_base_cut=True,
        ),
        material="petg",
        print_material="petg",
        loads=LoadSettings(gravity_g=1.0, dynamic_factor=1.2),
        optimizer=OptimizerSettings(method="auto_supreme", target_safety_factor=2.4),
        ai_reasoning=(
            "Smukła, anatomiczna muszla siedziska i oparcia z gładką powierzchnią A-surface od frontu, "
            "żebrami wzmacniającymi wyłącznie na rewersie (+Y) oraz 4 smukłymi odnogami korzeniowymi i łukami pod siedziskiem."
        ),
    ),
    "bionic_car_body": BionicSpec(
        project_name="Karoseria_Bioniczna_Monocoque",
        description=(
            "Aerodynamiczna karoseria monocoque (skala 1:18 ~ coupé hatchback 196×92×76 mm): "
            "jednoczęściowa pusta skorupa A-surface z wgłębnymi nadkolami, przelotową szybą przednią, tylną i dzielonymi "
            "oknami bocznymi zachowującymi słupki A/B/C oraz zintegrowaną ramą podwozia."
        ),
        bounding_box_mm=(196.0, 92.0, 76.0),
        zones=[
            _cyl("kielich_FL", "anchor", (52.0, -16.0, -14.0), 6.5, 0.0, 9.0, "z"),
            _cyl("kielich_FR", "anchor", (52.0, 16.0, -14.0), 6.5, 0.0, 9.0, "z"),
            _cyl("kielich_RL", "anchor", (-54.0, -16.0, -14.0), 6.5, 0.0, 9.0, "z"),
            _cyl("kielich_RR", "anchor", (-54.0, 16.0, -14.0), 6.5, 0.0, 9.0, "z"),
            _cyl("docisk_aero_dach", "load", (-10.0, 0.0, 24.0), 14.0, 0.0, 6.0, "z", (0.0, 0.0, -650.0)),
            _cyl("zderzak_przod_crash", "load", (80.0, 0.0, -13.0), 11.0, 0.0, 10.0, "x", (-950.0, 0.0, -180.0)),
        ],
        strokes=[
            OrganicStroke(
                name="podwozie_monocoque",
                kind="plate",
                points=[(-86.0, 0.0, -10.0), (-52.0, 0.0, -9.0), (0.0, 0.0, -9.0), (52.0, 0.0, -10.0), (86.0, 0.0, -13.0)],
                radius_start=34.0,
                radius_end=33.0,
                flatten_y=1.08,
                flatten_z=0.38,
            ),
            OrganicStroke(
                name="maska_aerodynamiczna",
                kind="plate",
                points=[(26.0, 0.0, 1.0), (56.0, 0.0, -4.0), (84.0, 0.0, -12.0)],
                radius_start=32.0,
                radius_end=28.0,
                flatten_y=1.00,
                flatten_z=0.22,
            ),
            OrganicStroke(
                name="kabina_dach",
                kind="plate",
                points=[(-72.0, 0.0, 0.0), (-50.0, 0.0, 10.0), (-18.0, 0.0, 13.0), (8.0, 0.0, 11.5), (32.0, 0.0, 1.0)],
                radius_start=27.0,
                radius_end=25.5,
                flatten_y=0.92,
                flatten_z=0.46,
            ),
            OrganicStroke(
                name="slupek_A_lewy",
                kind="spine",
                points=[(34.0, -23.5, 2.0), (21.0, -21.5, 14.0), (7.0, -19.5, 23.0)],
                radius_start=3.8,
                radius_end=3.4,
            ),
            OrganicStroke(
                name="slupek_A_prawy",
                kind="spine",
                points=[(34.0, 23.5, 2.0), (21.0, 21.5, 14.0), (7.0, 19.5, 23.0)],
                radius_start=3.8,
                radius_end=3.4,
            ),
            OrganicStroke(
                name="luk_B_dachowy",
                kind="spine",
                points=[(-13.0, -26.0, -2.0), (-13.0, -23.5, 14.0), (-13.0, 0.0, 25.5), (-13.0, 23.5, 14.0), (-13.0, 26.0, -2.0)],
                radius_start=3.8,
                radius_end=3.8,
            ),
            OrganicStroke(
                name="slupek_C_lewy",
                kind="spine",
                points=[(-62.0, -23.5, 0.0), (-50.0, -21.5, 14.0), (-32.0, -19.5, 23.0)],
                radius_start=4.0,
                radius_end=3.6,
            ),
            OrganicStroke(
                name="slupek_C_prawy",
                kind="spine",
                points=[(-62.0, 23.5, 0.0), (-50.0, 21.5, 14.0), (-32.0, 19.5, 23.0)],
                radius_start=4.0,
                radius_end=3.6,
            ),
            OrganicStroke(
                name="zastrzal_podwozia_X1",
                kind="spine",
                points=[(52.0, -16.0, -14.0), (0.0, 0.0, -13.0), (-54.0, 16.0, -14.0)],
                radius_start=4.0,
                radius_end=4.0,
            ),
            OrganicStroke(
                name="zastrzal_podwozia_X2",
                kind="spine",
                points=[(52.0, 16.0, -14.0), (0.0, 0.0, -13.0), (-54.0, -16.0, -14.0)],
                radius_start=4.0,
                radius_end=4.0,
            ),
            OrganicStroke(
                name="nadkole_FL",
                kind="cutout",
                points=[(52.0, -33.0, -20.0), (52.0, -50.0, -20.0)],
                radius_start=14.0,
                radius_end=14.0,
                flatten_y=0.65,
            ),
            OrganicStroke(
                name="nadkole_FR",
                kind="cutout",
                points=[(52.0, 33.0, -20.0), (52.0, 50.0, -20.0)],
                radius_start=14.0,
                radius_end=14.0,
                flatten_y=0.65,
            ),
            OrganicStroke(
                name="nadkole_RL",
                kind="cutout",
                points=[(-54.0, -33.0, -20.0), (-54.0, -50.0, -20.0)],
                radius_start=14.0,
                radius_end=14.0,
                flatten_y=0.65,
            ),
            OrganicStroke(
                name="nadkole_RR",
                kind="cutout",
                points=[(-54.0, 33.0, -20.0), (-54.0, 50.0, -20.0)],
                radius_start=14.0,
                radius_end=14.0,
                flatten_y=0.65,
            ),
            OrganicStroke(
                name="szyba_przednia",
                kind="cutout",
                points=[(12.0, 0.0, 21.0), (28.0, 0.0, 12.0)],
                radius_start=8.5,
                radius_end=8.0,
                flatten_y=1.95,
                flatten_z=0.95,
            ),
            OrganicStroke(
                name="szyba_tylna",
                kind="cutout",
                points=[(-35.0, 0.0, 20.5), (-55.0, 0.0, 11.5)],
                radius_start=8.5,
                radius_end=8.0,
                flatten_y=1.90,
                flatten_z=0.95,
            ),
            OrganicStroke(
                name="okno_boczne_przod",
                kind="cutout",
                points=[(-2.0, 0.0, 13.0), (11.0, 0.0, 12.0)],
                radius_start=8.4,
                radius_end=7.6,
                flatten_y=4.8,
                flatten_z=0.68,
            ),
            OrganicStroke(
                name="okno_boczne_tyl",
                kind="cutout",
                points=[(-40.0, 0.0, 12.0), (-25.0, 0.0, 13.0)],
                radius_start=7.4,
                radius_end=8.4,
                flatten_y=4.8,
                flatten_z=0.65,
            ),
        ],
        bionic=BionicParameters(
            archetype="organic_sculpt",
            construction_mode="solid_shell",
            bio_pattern="voronoi_truss",
            volume_fraction=0.34,
            cortical_shell_mm=2.4,
            trabecular_scale_mm=10.5,
            trabecular_porosity=0.25,
            organic_blend_radius=4.5,
            smoothing_iterations=6,
            hollow_wall_mm=2.4,
            flat_base_cut=True,
        ),
        material="pa_cf",
        print_material="petg",
        loads=LoadSettings(model_scale=1.0, gravity_g=1.0, wind_kpa=0.8, dynamic_factor=1.4),
        optimizer=OptimizerSettings(method="stress_constrained", target_safety_factor=2.2),
        ai_reasoning=(
            "Jednoobjętościowa pusta skorupa monocoque z płynnym profilem coupé, wgłębnymi kieszeniami nadkoli, "
            "przelotową szybą przednią, tylną oraz dzielonymi oknami bocznymi z zachowanymi słupkami A/B/C."
        ),
    ),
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
                wall_mm=2.4,
                auto_wall_thickness=True,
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
    "openwork_voronoi_cantilever": {
        "category": "mechanics",
        "icon": "🕳️",
        "label_pl": "Ażur Voronoi 3D",
        "label_en": "Openwork Voronoi",
    },
    "bionic_house_1p_bath": {
        "category": "architecture",
        "icon": "🏠",
        "label_pl": "Dom Kopułowy 1P",
        "label_en": "Bionic Dome House",
    },
    "victoria_leaf_pavilion": {
        "category": "architecture",
        "icon": "🪷",
        "label_pl": "Pawilon Victoria",
        "label_en": "Victoria Pavilion",
    },
    "bionic_back_scratcher": {
        "category": "sculpt",
        "icon": "🪵",
        "label_pl": "Drapaczka Ergonomiczna",
        "label_en": "Ergonomic Back Scratcher",
    },
    "bionic_chair": {
        "category": "sculpt",
        "icon": "🪑",
        "label_pl": "Krzesło Biometryczne",
        "label_en": "Biometric Chair",
    },
    "bionic_car_body": {
        "category": "sculpt",
        "icon": "🏎️",
        "label_pl": "Karoseria Coupé",
        "label_en": "Bionic Coupé Body",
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

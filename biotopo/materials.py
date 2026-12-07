"""Material database for FEM topology optimization and 3D-printing (DfAM) analysis.

Units: E and yield in MPa (N/mm^2), density in kg/m^3, min_feature in mm.
Values are typical datasheet values for printed parts (not injection moulded);
treat them as engineering estimates, not certified design values.
"""

from __future__ import annotations
import warnings
from typing import Dict
from pydantic import BaseModel, Field


class Material(BaseModel):
    id: str
    name: str
    process: str = Field(description="Manufacturing process (FDM, SLA, SLS, DMLS, 3DCP ...)")
    E_mpa: float = Field(description="Young's modulus [MPa]")
    nu: float = Field(description="Poisson ratio [-]")
    density_kg_m3: float
    yield_mpa: float = Field(description="Yield / design strength [MPa]")
    compressive_strength_ratio: float = Field(
        default=1.0,
        ge=1.0,
        le=12.0,
        description="Ratio of compressive strength to tensile/yield strength (>= 1.0 for Drucker-Prager asymmetry)",
    )
    z_strength_factor: float = Field(
        default=1.0,
        description="Strength knock-down between layers (anisotropy of printed parts). Used conservatively.",
    )
    min_feature_mm: float = Field(description="Smallest reliable printable strut/wall [mm]")
    max_overhang_deg: float = Field(default=45.0, description="Max self-supporting overhang from vertical [deg]")
    cost_per_kg_pln: float = 0.0
    color_hex: str = "#d9d4c7"
    note: str = ""

    @property
    def allowable_mpa(self) -> float:
        return self.yield_mpa * self.z_strength_factor


MATERIALS: Dict[str, Material] = {
    m.id: m
    for m in [
        Material(
            id="pla", name="PLA", process="FDM", E_mpa=3500, nu=0.36, density_kg_m3=1240,
            yield_mpa=50, compressive_strength_ratio=1.25, z_strength_factor=0.55, min_feature_mm=1.2, cost_per_kg_pln=80,
            color_hex="#e8e2d4", note="Sztywny, kruchy, mięknie ~55°C",
        ),
        Material(
            id="petg", name="PETG", process="FDM", E_mpa=2100, nu=0.38, density_kg_m3=1270,
            yield_mpa=45, z_strength_factor=0.65, min_feature_mm=1.2, cost_per_kg_pln=85,
            color_hex="#9fd3e6", note="Udarny, odporny chemicznie, ~75°C",
        ),
        Material(
            id="asa", name="ASA / ABS", process="FDM", E_mpa=2200, nu=0.35, density_kg_m3=1070,
            yield_mpa=40, z_strength_factor=0.6, min_feature_mm=1.2, cost_per_kg_pln=95,
            color_hex="#f2f2f2", note="Odporny na UV (ASA), ~95°C",
        ),
        Material(
            id="pa_cf", name="PA12-CF (nylon + włókno węglowe)", process="FDM", E_mpa=7500, nu=0.35,
            density_kg_m3=1150, yield_mpa=85, z_strength_factor=0.45, min_feature_mm=1.6,
            cost_per_kg_pln=320, color_hex="#3a3d42", note="Bardzo sztywny, silnie anizotropowy",
        ),
        Material(
            id="tpu", name="TPU 95A (elastyczny)", process="FDM", E_mpa=26, nu=0.48, density_kg_m3=1210,
            yield_mpa=8, z_strength_factor=0.8, min_feature_mm=1.6, max_overhang_deg=35,
            cost_per_kg_pln=140, color_hex="#e86a5a", note="Amortyzatory, uchwyty miękkie",
        ),
        Material(
            id="resin_tough", name="Żywica Tough (SLA)", process="SLA", E_mpa=2700, nu=0.38,
            density_kg_m3=1180, yield_mpa=55, z_strength_factor=0.95, min_feature_mm=0.6,
            max_overhang_deg=30, cost_per_kg_pln=350, color_hex="#c9c3b5", note="Wysoka precyzja",
        ),
        Material(
            id="pa12_sls", name="PA12 (SLS proszek)", process="SLS", E_mpa=1700, nu=0.39,
            density_kg_m3=1010, yield_mpa=48, z_strength_factor=0.9, min_feature_mm=0.8,
            max_overhang_deg=90, cost_per_kg_pln=400, color_hex="#efefea",
            note="Bez podpór – idealny dla struktur bionicznych",
        ),
        Material(
            id="alsi10mg", name="Aluminium AlSi10Mg (DMLS)", process="DMLS", E_mpa=70000, nu=0.33,
            density_kg_m3=2670, yield_mpa=230, z_strength_factor=0.9, min_feature_mm=0.6,
            cost_per_kg_pln=2500, color_hex="#b8bcc2",
        ),
        Material(
            id="ti64", name="Tytan Ti6Al4V (DMLS)", process="DMLS", E_mpa=110000, nu=0.34,
            density_kg_m3=4430, yield_mpa=880, z_strength_factor=0.92, min_feature_mm=0.5,
            cost_per_kg_pln=6000, color_hex="#8e949c", note="Lotnictwo, implanty",
        ),
        Material(
            id="ss316l", name="Stal 316L (DMLS)", process="DMLS", E_mpa=193000, nu=0.3,
            density_kg_m3=7990, yield_mpa=470, z_strength_factor=0.92, min_feature_mm=0.5,
            cost_per_kg_pln=1800, color_hex="#a5a9ad",
        ),
        Material(
            id="concrete_3dp", name="Beton drukowany 3D (3DCP)", process="3DCP", E_mpa=30000, nu=0.2,
            density_kg_m3=2300, yield_mpa=3.0, compressive_strength_ratio=6.0, z_strength_factor=0.7, min_feature_mm=40.0,
            max_overhang_deg=20, cost_per_kg_pln=0.6, color_hex="#b5aea3",
            note="Wytrzymałość na ROZCIĄGANIE ~3 MPa (ściskanie ~40 MPa) – liczone konserwatywnie",
        ),
        Material(
            id="concrete", name="Beton konstrukcyjny C30/37 (czysty beton)", process="Szalunek / Odlew", E_mpa=33000, nu=0.2,
            density_kg_m3=2400, yield_mpa=3.0, compressive_strength_ratio=6.0, z_strength_factor=0.95, min_feature_mm=50.0,
            max_overhang_deg=90, cost_per_kg_pln=0.28, color_hex="#a9a49c",
            note="Czysty beton niezbrojony C30/37: rozciąganie ~3 MPa, ściskanie ~37 MPa (liczone konserwatywnie po rozciąganiu), szalunek bez limitu zwisu",
        ),
        Material(
            id="reinforced_concrete", name="Żelbet (beton C35/45 + zbrojenie stalowe B500)", process="Szalunek / Prefabrykat", E_mpa=36000, nu=0.2,
            density_kg_m3=2500, yield_mpa=25.0, z_strength_factor=0.95, min_feature_mm=60.0,
            max_overhang_deg=90, cost_per_kg_pln=0.85, color_hex="#8f9296",
            note="Żelbet (beton zbrojony prętami stalowymi): kompozytowa wytrzymałość projektowa ~25 MPa (ściskanie betonu + rozciąganie stali), idealny na mosty i stropy",
        ),
        Material(
            id="geopolymer", name="Geopolimer / glina stabilizowana (3DCP)", process="3DCP", E_mpa=12000,
            nu=0.2, density_kg_m3=1900, yield_mpa=1.5, z_strength_factor=0.7, min_feature_mm=40.0,
            max_overhang_deg=15, cost_per_kg_pln=0.4, color_hex="#c49a6c",
            note="Niskoemisyjny, rozciąganie ~1.5 MPa",
        ),
        Material(
            id="wood_composite", name="Kompozyt drzewny (WPC / druk biomasy)", process="FDM-LFAM",
            E_mpa=4000, nu=0.3, density_kg_m3=1150, yield_mpa=25, z_strength_factor=0.5,
            min_feature_mm=6.0, cost_per_kg_pln=25, color_hex="#a87b4f",
        ),
    ]
}

# Gravity presets (multiples of Earth's standard gravity 9.81 m/s^2)
GRAVITY_PRESETS: Dict[str, float] = {
    "Ziemia (1 g)": 1.0,
    "Mars (0.38 g)": 0.378,
    "Księżyc (0.165 g)": 0.165,
    "Brak (0 g – orbita)": 0.0,
}


def get_material(mat_id: str) -> Material:
    key = str(mat_id).lower().strip()
    if key in MATERIALS:
        return MATERIALS[key]
    warnings.warn(f"Nieznany materiał '{mat_id}' — użyto domyślnego 'pla'.", RuntimeWarning, stacklevel=2)
    return MATERIALS["pla"]

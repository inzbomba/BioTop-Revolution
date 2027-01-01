"""Material database for FEM topology optimization and 3D-printing (DfAM) analysis.

Units: E and yield in MPa (N/mm^2), density in kg/m^3, min_feature in mm.
Values are typical datasheet values for printed parts (not injection moulded);
treat them as engineering estimates, not certified design values.
"""

from __future__ import annotations
import warnings
from pathlib import Path
from typing import Any, Dict, Literal, Optional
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
    alpha_per_k: float = Field(
        default=0.0,
        ge=0.0,
        description="Thermal expansion coefficient [1/K]; 0.0 falls back to final_check THERMAL_ALPHA_PER_K table",
    )
    E_dyn_mpa: Optional[float] = Field(
        default=None,
        gt=0.0,
        description="Optional dynamic Young's modulus [MPa] for modal analysis (None = use E_mpa)",
    )
    E_long_mpa: Optional[float] = Field(
        default=None,
        gt=0.0,
        description="Optional long-term effective Young's modulus [MPa] for creep/deflection checks (None = use E_mpa)",
    )
    mu_static: Optional[float] = Field(
        default=None,
        gt=0.0,
        le=2.0,
        description="Static friction coefficient for self-locking interlocking joints (None = fallback table)",
    )
    ez_ratio: Optional[float] = Field(
        default=None,
        gt=0.0,
        le=1.5,
        description="Optional out-of-plane FDM modulus ratio E_z/E_xy for D15 orthotropic FEM.",
    )
    fdm_strengths_mpa: Optional[Dict[str, float]] = Field(
        default=None,
        description="Optional D15 orthotropic strengths {Xt, Xc, Yt, Yc, Zt, Zc, Sxy, Sxz, Syz} [MPa].",
    )
    tensile_crack_mpa: Optional[float] = Field(
        default=None,
        gt=0.0,
        description="Brittle materials only: tension at which the material itself cracks [MPa] (concrete: mean f_ctm, EN 1992-1-1 table 3.1). "
        "final_check compares it with the largest principal stress and warns; the verdict does not depend on it.",
    )
    min_feature_mm: float = Field(description="Smallest reliable printable strut/wall [mm]")
    max_overhang_deg: float = Field(default=45.0, description="Max self-supporting overhang from vertical [deg]")
    cost_per_kg_pln: float = 0.0
    color_hex: str = "#d9d4c7"
    is_future_material: bool = Field(
        default=False,
        description="True dla materiałów koncepcyjnych / przyszłościowych (Future Tech, TRL 2-5), wyraźnie oznaczanych w UI.",
    )
    future_horizon: str = Field(
        default="",
        description="Opcjonalna etykieta horyzontu / kategorii technologii przyszłości (np. 'TRL 4 • Future Tech').",
    )
    note: str = ""

    @property
    def allowable_mpa(self) -> float:
        return self.yield_mpa * self.z_strength_factor


MATERIALS: Dict[str, Material] = {
    m.id: m
    for m in [
        Material(
            id="pla", name="PLA", process="FDM", E_mpa=3500, nu=0.36, density_kg_m3=1240,
            yield_mpa=50, compressive_strength_ratio=1.25, z_strength_factor=0.55, mu_static=0.35, min_feature_mm=1.2, cost_per_kg_pln=80,
            color_hex="#e8e2d4", note="Sztywny, kruchy, mięknie ~55°C",
        ),
        Material(
            id="petg", name="PETG", process="FDM", E_mpa=2100, nu=0.38, density_kg_m3=1270,
            yield_mpa=45, z_strength_factor=0.65, mu_static=0.28, min_feature_mm=1.2, cost_per_kg_pln=85,
            color_hex="#9fd3e6", note="Udarny, odporny chemicznie, ~75°C",
        ),
        Material(
            id="asa", name="ASA / ABS", process="FDM", E_mpa=2200, nu=0.35, density_kg_m3=1070,
            yield_mpa=40, z_strength_factor=0.6, mu_static=0.32, min_feature_mm=1.2, cost_per_kg_pln=95,
            color_hex="#f2f2f2", note="Odporny na UV (ASA), ~95°C",
        ),
        Material(
            id="pa_cf", name="PA12-CF (nylon + włókno węglowe)", process="FDM", E_mpa=7500, nu=0.35,
            density_kg_m3=1150, yield_mpa=85, z_strength_factor=0.45, mu_static=0.25, min_feature_mm=1.6,
            cost_per_kg_pln=320, color_hex="#3a3d42", note="Bardzo sztywny, silnie anizotropowy",
        ),
        Material(
            id="tpu", name="TPU 95A (elastyczny)", process="FDM", E_mpa=26, nu=0.48, density_kg_m3=1210,
            yield_mpa=8, z_strength_factor=0.8, mu_static=0.60, min_feature_mm=1.6, max_overhang_deg=35,
            cost_per_kg_pln=140, color_hex="#e86a5a", note="Amortyzatory, uchwyty miękkie",
        ),
        Material(
            id="resin_tough", name="Żywica Tough (SLA)", process="SLA", E_mpa=2700, nu=0.38,
            density_kg_m3=1180, yield_mpa=55, z_strength_factor=0.95, mu_static=0.30, min_feature_mm=0.6,
            max_overhang_deg=30, cost_per_kg_pln=350, color_hex="#c9c3b5", note="Wysoka precyzja",
        ),
        Material(
            id="pa12_sls", name="PA12 (SLS proszek)", process="SLS", E_mpa=1700, nu=0.39,
            density_kg_m3=1010, yield_mpa=48, z_strength_factor=0.9, mu_static=0.25, min_feature_mm=0.8,
            max_overhang_deg=90, cost_per_kg_pln=400, color_hex="#efefea",
            note="Bez podpór – idealny dla struktur bionicznych",
        ),
        Material(
            id="alsi10mg", name="Aluminium AlSi10Mg (DMLS)", process="DMLS", E_mpa=70000, nu=0.33,
            density_kg_m3=2670, yield_mpa=230, z_strength_factor=0.9, mu_static=0.22, min_feature_mm=0.6,
            cost_per_kg_pln=2500, color_hex="#b8bcc2",
        ),
        Material(
            id="ti64", name="Tytan Ti6Al4V (DMLS)", process="DMLS", E_mpa=110000, nu=0.34,
            density_kg_m3=4430, yield_mpa=880, z_strength_factor=0.92, mu_static=0.24, min_feature_mm=0.5,
            cost_per_kg_pln=6000, color_hex="#8e949c", note="Lotnictwo, implanty",
        ),
        Material(
            id="ss316l", name="Stal 316L (DMLS)", process="DMLS", E_mpa=193000, nu=0.3,
            density_kg_m3=7990, yield_mpa=470, z_strength_factor=0.92, mu_static=0.22, min_feature_mm=0.5,
            cost_per_kg_pln=1800, color_hex="#a5a9ad",
        ),
        Material(
            id="concrete_3dp", name="Beton drukowany 3D (3DCP)", process="3DCP", E_mpa=30000,
            E_dyn_mpa=30000, E_long_mpa=10000, nu=0.2,
            density_kg_m3=2300, yield_mpa=3.0, tensile_crack_mpa=3.0, compressive_strength_ratio=6.0, z_strength_factor=0.7, mu_static=0.55, min_feature_mm=40.0,
            max_overhang_deg=20, cost_per_kg_pln=0.6, color_hex="#b5aea3",
            note="Wytrzymałość na ROZCIĄGANIE ~3 MPa (ściskanie ~40 MPa) – liczone konserwatywnie",
        ),
        Material(
            id="concrete", name="Beton konstrukcyjny C30/37 (czysty beton)", process="Szalunek / Odlew", E_mpa=33000,
            E_dyn_mpa=33000, E_long_mpa=11000, nu=0.2,
            density_kg_m3=2400, yield_mpa=3.0, tensile_crack_mpa=2.9, compressive_strength_ratio=6.0, z_strength_factor=0.95, mu_static=0.55, min_feature_mm=15.0,
            max_overhang_deg=90, cost_per_kg_pln=0.28, color_hex="#a9a49c",
            note="Czysty beton niezbrojony C30/37: rozciąganie ~3 MPa, ściskanie ~37 MPa (liczone konserwatywnie po rozciąganiu), szalunek bez limitu zwisu",
        ),
        Material(
            id="reinforced_concrete", name="Żelbet (beton C35/45 + zbrojenie stalowe B500)", process="Szalunek / Prefabrykat", E_mpa=36000,
            E_dyn_mpa=33000, E_long_mpa=11000, nu=0.2,
            density_kg_m3=2500, yield_mpa=25.0, tensile_crack_mpa=3.2, z_strength_factor=0.95, mu_static=0.55, min_feature_mm=35.0,
            max_overhang_deg=90, cost_per_kg_pln=0.85, color_hex="#8f9296",
            note="Żelbet (beton zbrojony prętami stalowymi): kompozytowa wytrzymałość projektowa ~25 MPa (ściskanie betonu + rozciąganie stali), idealny na mosty i stropy",
        ),
        Material(
            id="gypsum", name="Gips konstrukcyjny / alfa-gips odlewniczy", process="Szalunek / Odlew", E_mpa=8500, nu=0.24,
            density_kg_m3=1750, yield_mpa=4.5, tensile_crack_mpa=4.5, compressive_strength_ratio=4.5, z_strength_factor=0.95, mu_static=0.45, min_feature_mm=6.0,
            max_overhang_deg=90, cost_per_kg_pln=3.50, color_hex="#edeae4",
            note="Gips odlewniczy wysokiej twardości (alfa-gips): rozciąganie/zginanie ~4.5 MPa, ściskanie ~20 MPa; idealny do makiet i demonstratorów w formach.",
        ),
        Material(
            id="geopolymer", name="Geopolimer / glina stabilizowana (3DCP)", process="3DCP", E_mpa=12000,
            E_dyn_mpa=12000, E_long_mpa=4800,
            nu=0.2, density_kg_m3=1900, yield_mpa=1.5, tensile_crack_mpa=1.5, z_strength_factor=0.7, mu_static=0.50, min_feature_mm=40.0,
            max_overhang_deg=15, cost_per_kg_pln=0.4, color_hex="#c49a6c",
            note="Niskoemisyjny, rozciąganie ~1.5 MPa",
        ),
        Material(
            id="wood_composite", name="Kompozyt drzewny (WPC / druk biomasy)", process="FDM-LFAM",
            E_mpa=4000, nu=0.3, density_kg_m3=1150, yield_mpa=25, z_strength_factor=0.5, mu_static=0.40,
            min_feature_mm=6.0, cost_per_kg_pln=25, color_hex="#a87b4f",
        ),
        Material(
            id="gl24h",
            name="Drewno klejone warstwowo GL24h",
            process="CNC / Stolarstwo",
            E_mpa=11000, E_dyn_mpa=11500, E_long_mpa=6900, nu=0.35, density_kg_m3=420, yield_mpa=16.0,
            compressive_strength_ratio=1.5, z_strength_factor=0.9, min_feature_mm=15.0,
            max_overhang_deg=90, cost_per_kg_pln=18.0, color_hex="#c8a27a",
            note="Drewno konstrukcyjne klejone warstwowo GL24h (EN 14080): lekkie, sztywne, idealne na meble i konstrukcje.",
        ),
        # --- Istniejące materiały pianowe i piany zbrojone ---
        Material(
            id="pu_foam_structural",
            name="Piana poliuretanowa konstrukcyjna PU (240 kg/m³)",
            process="Piana / Kompozyt",
            E_mpa=260, nu=0.30, density_kg_m3=240, yield_mpa=5.2, compressive_strength_ratio=1.6,
            z_strength_factor=0.95, min_feature_mm=4.0, max_overhang_deg=90,
            cost_per_kg_pln=55, color_hex="#e6d3a3",
            note="Istniejąca sztywna piana konstrukcyjna PU — rdzenie sandwich, tłumienie drgań i izolacja.",
        ),
        Material(
            id="pu_foam_cf_reinforced",
            name="Piana PU zbrojona włóknem CF/GF (360 kg/m³)",
            process="Piana zbrojona",
            E_mpa=1850, nu=0.30, density_kg_m3=360, yield_mpa=22.0, compressive_strength_ratio=1.7,
            z_strength_factor=0.92, min_feature_mm=3.5, max_overhang_deg=90,
            cost_per_kg_pln=135, color_hex="#5c636a",
            note="Istniejąca piana poliuretanowa ze zbrojeniem włóknami ciętymi (węglowe/szklane) — 7× wyższa sztywność niż czysta piana.",
        ),
        Material(
            id="syntactic_foam_epoxy",
            name="Piana syntaktyczna epoksydowa (mikrosfery szklane)",
            process="Kompozyt pianowy",
            E_mpa=2900, nu=0.33, density_kg_m3=580, yield_mpa=42.0, compressive_strength_ratio=2.1,
            z_strength_factor=0.96, min_feature_mm=3.0, max_overhang_deg=90,
            cost_per_kg_pln=220, color_hex="#8da9c4",
            note="Lotnicza i głębinowa piana syntaktyczna (puste mikrosfery szklane w osnowie epoksydowej).",
        ),
        Material(
            id="al_foam_closed_cell",
            name="Piana aluminiowa zamkniętokomórkowa (Alporas)",
            process="Piana metaliczna",
            E_mpa=3800, nu=0.32, density_kg_m3=420, yield_mpa=14.0, compressive_strength_ratio=2.0,
            z_strength_factor=0.95, min_feature_mm=3.0, max_overhang_deg=90,
            cost_per_kg_pln=480, color_hex="#c8ced6",
            note="Istniejąca przemysłowa piana aluminiowa — pochłanianie energii zderzeń, niepalność, lekkość (15% gęstości Al).",
        ),
        # --- Przyszłe / koncepcyjne materiały przyszłości (Future Tech) ---
        Material(
            id="cmf_steel_foam",
            name="🚀 Piana Metaliczna Kompozytowa CMF (Stal — Materiał Przyszłości)",
            process="Koncepcyjny (CMF)",
            E_mpa=38000, nu=0.30, density_kg_m3=2400, yield_mpa=185.0, compressive_strength_ratio=2.4,
            z_strength_factor=0.98, min_feature_mm=1.2, max_overhang_deg=90,
            cost_per_kg_pln=3200, color_hex="#7d8691",
            is_future_material=True, future_horizon="TRL 5 • Future Tech",
            note="Composite Metal Foam (puste sfery stalowe w osnowie metalicznej): ~3× lżejsza od stali, 7–8× większa absorpcja energii uderzeń, bariera termiczna >600°C.",
        ),
        Material(
            id="cmf_titanium_foam",
            name="🚀 Piana Metaliczna Tytanowa Ti-CMF (Materiał Przyszłości)",
            process="Koncepcyjny (CMF)",
            E_mpa=34000, nu=0.33, density_kg_m3=1450, yield_mpa=260.0, compressive_strength_ratio=2.2,
            z_strength_factor=0.98, min_feature_mm=1.0, max_overhang_deg=90,
            cost_per_kg_pln=7500, color_hex="#9aa4b2",
            is_future_material=True, future_horizon="TRL 4 • Future Tech",
            note="Przyszłościowa piana tytanowa ze sferami drążonymi — ekstremalna wytrzymałość właściwa dla lotnictwa, kosmosu i implantów.",
        ),
        Material(
            id="graphene_aerogel_foam",
            name="🚀 Piana Grafenowo-Aerożelowa / CNT (Materiał Przyszłości)",
            process="Koncepcyjny (Nano)",
            E_mpa=14500, nu=0.26, density_kg_m3=180, yield_mpa=140.0, compressive_strength_ratio=1.8,
            z_strength_factor=0.98, min_feature_mm=0.8, max_overhang_deg=90,
            cost_per_kg_pln=12000, color_hex="#2f3640",
            is_future_material=True, future_horizon="TRL 3 • Nano-Future",
            note="Metamateriał komórkowy z grafenu i nanorurek węglowych: gęstość 0.18 g/cm³ przy sztywności zbliżonej do stopów lekkich.",
        ),
        Material(
            id="niti_shape_memory_foam",
            name="🚀 Piana Metamateriałowa NiTi — Pamięć Kształtu (Materiał Przyszłości)",
            process="Koncepcyjny (Meta)",
            E_mpa=24000, nu=0.33, density_kg_m3=1950, yield_mpa=320.0, compressive_strength_ratio=1.9,
            z_strength_factor=0.98, min_feature_mm=1.0, max_overhang_deg=90,
            cost_per_kg_pln=8800, color_hex="#6c7a89",
            is_future_material=True, future_horizon="TRL 4 • Smart Meta",
            note="Supersprężysta piana ze stopu niklowo-tytanowego odzyskująca kształt po ekstremalnym ugięciu i uderzeniu.",
        ),
        Material(
            id="bulk_metallic_glass",
            name="🚀 Szkło Metaliczne Masywne BMG / Vitreloy (Materiał Przyszłości)",
            process="Koncepcyjny (BMG)",
            E_mpa=96000, nu=0.36, density_kg_m3=6100, yield_mpa=1900.0, compressive_strength_ratio=1.2,
            z_strength_factor=0.99, min_feature_mm=0.4, max_overhang_deg=90,
            cost_per_kg_pln=9500, color_hex="#b0c4de",
            is_future_material=True, future_horizon="TRL 5 • Amorficzny Metal",
            note="Bezkrystaliczny, amorficzny stop Zr-Ti: 2× wyższa granica plastyczności niż tytan (1900 MPa), sprężystość 2%, brak dyslokacji i korozji.",
        ),
        Material(
            id="cnt_buckypaper_composite",
            name="🚀 Kompozyt z Nanorurek Węglowych CNT Macro-Fiber (Materiał Przyszłości)",
            process="Koncepcyjny (Nano-CNT)",
            E_mpa=340000, nu=0.24, density_kg_m3=1450, yield_mpa=4200.0, compressive_strength_ratio=1.1,
            z_strength_factor=0.96, min_feature_mm=0.5, max_overhang_deg=90,
            cost_per_kg_pln=25000, color_hex="#1e242b",
            is_future_material=True, future_horizon="TRL 3 • Kosmos / Lotnictwo",
            note="Makroskopowe włókna z nanorurek węglowych w osnowie polimerowej: sztywność wyższa niż stal przy gęstości 5.5× niższej.",
        ),
        Material(
            id="diamond_nanothread_matrix",
            name="🚀 Nanonici Diamentowe / Carbyne Composite (Materiał Przyszłości)",
            process="Koncepcyjny (Nano-DNT)",
            E_mpa=480000, nu=0.20, density_kg_m3=1650, yield_mpa=6500.0, compressive_strength_ratio=1.3,
            z_strength_factor=0.98, min_feature_mm=0.5, max_overhang_deg=90,
            cost_per_kg_pln=55000, color_hex="#7dd3fc",
            is_future_material=True, future_horizon="TRL 2 • Orbital / Hipersonika",
            note="Ultralekkie łańcuchy wiązań diamentowych sp³ w elastycznej osnowie — najwyższa teoretyczna wytrzymałość właściwa dla struktur orbitalnych.",
        ),
        Material(
            id="spider_silk_biocomposite",
            name="🚀 Syntetyczny Jedwab Pająka + Chityna Bio-Kompozyt (Materiał Przyszłości)",
            process="Koncepcyjny (Bio-Synth)",
            E_mpa=18000, nu=0.34, density_kg_m3=1300, yield_mpa=1100.0, compressive_strength_ratio=1.1,
            z_strength_factor=0.97, min_feature_mm=0.6, max_overhang_deg=90,
            cost_per_kg_pln=4200, color_hex="#f3e5ab",
            is_future_material=True, future_horizon="TRL 4 • Bio-Fabrykacja",
            note="Biodegradowalny bioniczny kompozyt białkowy o udarności przewyższającej Kevlar i potencjale enzymatycznej samoregeneracji.",
        ),
        Material(
            id="self_healing_bionic_ceramic",
            name="🚀 Samonaprawialna Ceramika Nacre / MAX-Phase (Materiał Przyszłości)",
            process="Koncepcyjny (Bio-Ceramika)",
            E_mpa=260000, nu=0.22, density_kg_m3=3800, yield_mpa=820.0, compressive_strength_ratio=3.2,
            z_strength_factor=0.98, min_feature_mm=0.8, max_overhang_deg=90,
            cost_per_kg_pln=11000, color_hex="#e2d9f3",
            is_future_material=True, future_horizon="TRL 4 • 1200°C / Masa Perłowa",
            note="Inspirowana masą perłową (cegiełki ceramiczne + warstwa poślizgowa) z samoczynnym zabliźnianiem mikropęknięć w wysokiej temperaturze.",
        ),
        Material(
            id="mycelium_bio_concrete_living",
            name="🚀 Żywy Bio-Beton Grzybniowo-Bakteryjny CO₂-Negative (Materiał Przyszłości)",
            process="Koncepcyjny (Living-Arch)",
            E_mpa=28000, nu=0.21, density_kg_m3=1450, yield_mpa=18.0, compressive_strength_ratio=5.0,
            z_strength_factor=0.95, min_feature_mm=12.0, max_overhang_deg=90,
            cost_per_kg_pln=18, color_hex="#c7b99b",
            is_future_material=True, future_horizon="TRL 4 • Żywa Architektura",
            note="Samoregenerujący się bio-beton z kalcytem bakteryjnym i siecią grzybni — wiąże CO₂, leczy rysy wilgocią i jest 40% lżejszy od betonu.",
        ),
        Material(
            id="auxetic_metamaterial_alloy",
            name="🚀 Stop Metamateriałowy Auksetyczny (ν_eff = -0.35 • Materiał Przyszłości)",
            process="Koncepcyjny (Meta-Stop)",
            E_mpa=85000, nu=0.18, density_kg_m3=2100, yield_mpa=760.0, compressive_strength_ratio=2.0,
            z_strength_factor=0.98, min_feature_mm=0.7, max_overhang_deg=90,
            cost_per_kg_pln=14000, color_hex="#38bdf8",
            is_future_material=True, future_horizon="TRL 3 • Metamateriał",
            note="Mikrostrukturalny stop auksetyczny (ujemny efektywny Poisson ν_eff = -0.35): pod uderzeniem zagęszcza się w punkcie kontaktu zamiast rozpychać na boki.",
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


def effective_allowable_mpa(
    mat: Material,
    spec: Any = None,
    workspace_dir: Optional[Path] = None,
) -> float:
    """Return allowable strength [MPa], scaled by Reality Bridge measured_strength_factor in print_3d mode."""
    base = float(mat.allowable_mpa)
    if spec is None or str(getattr(getattr(spec, "bionic", None), "design_scope", "conceptual") or "conceptual") != "print_3d":
        return base
    from biotopo.print3d.reality_bridge import resolve_active_reality_calibration

    rc = resolve_active_reality_calibration(spec, workspace_dir=workspace_dir)
    if not rc.get("active"):
        return base
    return base * float(rc.get("measured_strength_factor", 1.0))


class CoatingBath(BaseModel):
    """Rheological parameters of a dip-coating bath (D10)."""

    surface_tension_n_m: float = Field(gt=0.0)
    liquid_density_kg_m3: float = Field(gt=0.0)
    viscosity_pa_s: float = Field(gt=0.0)


class CoatingMaterial(BaseModel):
    """Post-print coating material properties for electroplating, dip coating, or spray skin (D10)."""

    id: str
    name: str
    process: Literal["electroplating", "dip_coating", "spray_skin"]
    E_mpa: float = Field(gt=0.0)
    nu: float = Field(gt=-1.0, lt=0.5)
    density_kg_m3: float = Field(gt=0.0)
    allowable_mpa: float = Field(gt=0.0)
    adhesion_mpa: float = Field(gt=0.0)
    residual_stress_mpa: float = 0.0
    alpha_per_k: float = Field(default=0.0, ge=0.0)
    t_nom_mm: float = Field(gt=0.0)
    t_min_mm: float = Field(gt=0.0)
    t_max_mm: float = Field(gt=0.0)
    bath: Optional[CoatingBath] = None
    note: str = ""


COATING_BATHS: Dict[str, CoatingBath] = {
    "water": CoatingBath(surface_tension_n_m=0.072, liquid_density_kg_m3=1000.0, viscosity_pa_s=0.001),
    "ceramic_slip": CoatingBath(surface_tension_n_m=0.055, liquid_density_kg_m3=1750.0, viscosity_pa_s=0.5),
    "epoxy_2k": CoatingBath(surface_tension_n_m=0.043, liquid_density_kg_m3=1150.0, viscosity_pa_s=1.0),
    "pu_2k": CoatingBath(surface_tension_n_m=0.035, liquid_density_kg_m3=1100.0, viscosity_pa_s=0.8),
    "sol_gel_ethanol": CoatingBath(surface_tension_n_m=0.028, liquid_density_kg_m3=900.0, viscosity_pa_s=0.003),
    "sol_gel_water": CoatingBath(surface_tension_n_m=0.060, liquid_density_kg_m3=1100.0, viscosity_pa_s=0.005),
}


COATING_MATERIALS: Dict[str, CoatingMaterial] = {
    m.id: m
    for m in [
        CoatingMaterial(
            id="cu_acid_electroplated",
            name="Miedź galwaniczna (kwaśna)",
            process="electroplating",
            E_mpa=110_000.0,
            nu=0.34,
            density_kg_m3=8920.0,
            allowable_mpa=200.0,
            adhesion_mpa=5.0,
            residual_stress_mpa=0.0,
            alpha_per_k=1.7e-5,
            t_nom_mm=0.05,
            t_min_mm=0.01,
            t_max_mm=0.50,
            note="Wartość audytowa (nie atest): powłoka przewodząca Cu z kąpieli kwaśnej.",
        ),
        CoatingMaterial(
            id="ni_watts_electroplated",
            name="Nikiel galwaniczny (Watts)",
            process="electroplating",
            E_mpa=200_000.0,
            nu=0.31,
            density_kg_m3=8900.0,
            allowable_mpa=300.0,
            adhesion_mpa=5.0,
            residual_stress_mpa=125.0,
            alpha_per_k=1.3e-5,
            t_nom_mm=0.05,
            t_min_mm=0.01,
            t_max_mm=0.40,
            note="Wartość audytowa: kąpiel Wattsa wykazuje istotne naprężenie własne rozciągające (+125 MPa).",
        ),
        CoatingMaterial(
            id="cr_hard_electroplated",
            name="Chrom twardy",
            process="electroplating",
            E_mpa=250_000.0,
            nu=0.21,
            density_kg_m3=7190.0,
            allowable_mpa=100.0,
            adhesion_mpa=5.0,
            residual_stress_mpa=0.0,
            alpha_per_k=6.2e-6,
            t_nom_mm=0.02,
            t_min_mm=0.005,
            t_max_mm=0.20,
            note="Wartość audytowa: cienka, twarda powłoka odporna na ścieranie.",
        ),
        CoatingMaterial(
            id="polyurea_spray",
            name="Polimocznik natryskowy",
            process="spray_skin",
            E_mpa=300.0,
            nu=0.45,
            density_kg_m3=1080.0,
            allowable_mpa=10.0,
            adhesion_mpa=5.0,
            residual_stress_mpa=0.0,
            alpha_per_k=1.5e-4,
            t_nom_mm=2.0,
            t_min_mm=0.5,
            t_max_mm=6.0,
            note="Wartość audytowa: elastyczna skóra ochronna (np. Line-X).",
        ),
        CoatingMaterial(
            id="zn_arc_spray",
            name="Cynk natryskiwany łukowo",
            process="spray_skin",
            E_mpa=40_000.0,
            nu=0.25,
            density_kg_m3=6500.0,
            allowable_mpa=20.0,
            adhesion_mpa=5.0,
            residual_stress_mpa=0.0,
            alpha_per_k=2.9e-5,
            t_nom_mm=0.2,
            t_min_mm=0.05,
            t_max_mm=1.0,
            note="Wartość audytowa: efektywny moduł E obniżony przez porowatość natrysku łukowego.",
        ),
        CoatingMaterial(
            id="epoxy_2k_dip",
            name="Żywica epoksydowa 2K (kąpiel)",
            process="dip_coating",
            E_mpa=3000.0,
            nu=0.35,
            density_kg_m3=1150.0,
            allowable_mpa=30.0,
            adhesion_mpa=10.0,
            residual_stress_mpa=0.0,
            alpha_per_k=6.0e-5,
            t_nom_mm=0.2,
            t_min_mm=0.05,
            t_max_mm=1.5,
            bath=COATING_BATHS["epoxy_2k"],
            note="Wartość audytowa: powłoka zanurzeniowa / błony meniskowe (dip_coating).",
        ),
    ]
}


def get_coating_material(mat_id: str) -> CoatingMaterial:
    key = str(mat_id).lower().strip()
    if key in COATING_MATERIALS:
        return COATING_MATERIALS[key]
    known = ", ".join(sorted(COATING_MATERIALS.keys()))
    raise KeyError(f"Nieznany materiał powłoki '{mat_id}'. Dostępne: {known}")

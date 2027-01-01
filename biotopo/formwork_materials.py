"""Database of pourable fill materials, fiber/rod reinforcements, and composite formwork engineering helpers.

Supports liquid/semi-liquid casting into 3D-printed formwork shells:
- Expanding PU foams (rigid & structural)
- 2K casting resins (epoxy, polyurethane, polyester)
- Fine/SCC concrete, UHPC, geopolymer, polymer gypsum, silicone elastomer
- Chopped fibers (carbon, glass, basalt, aramid, steel microfiber) & continuous rods (CFRP, GFRP, steel rebar)
"""

from __future__ import annotations

import math
import warnings
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from biotopo.both_words import Both, english_name, pairs
from biotopo.materials import MATERIALS, Material, get_material

if TYPE_CHECKING:
    from biotopo.models import BionicSpec


class FillMaterial(BaseModel):
    id: str
    name: str
    family: Literal["foam", "resin", "concrete", "gypsum", "elastomer"]
    density_kg_m3: float = Field(description="Uncured/cured bulk density [kg/m^3]")
    E_mpa: float = Field(description="Young's modulus of neat cured fill [MPa]")
    nu: float = Field(default=0.32, description="Poisson ratio [-]")
    yield_mpa: float = Field(description="Tensile / flexural design yield strength [MPa]")
    compressive_mpa: float = Field(description="Compressive strength [MPa]")
    expansion_pressure_kpa: float = Field(
        default=0.0,
        description="Internal expansion pressure during foaming/curing [kPa]",
    )
    vibration_factor: float = Field(
        default=1.0,
        description="Hydrostatic pressure multiplier for concrete vibration/pumping",
    )
    exotherm_c: float = Field(
        default=45.0,
        description="Peak exothermic cure temperature [deg C] in medium section",
    )
    shrinkage_pct: float = Field(default=0.3, description="Linear cure shrinkage [%]")
    cure_hours: float = Field(default=24.0, description="Full demold/structural cure time [h]")
    min_channel_mm: float = Field(default=6.0, description="Minimum internal cavity channel for void-free flow [mm]")
    recommended_pour_mm: float = Field(default=12.0, description="Recommended pour port diameter [mm]")
    recommended_vent_mm: float = Field(default=3.5, description="Recommended air vent diameter [mm]")
    cost_per_kg_pln: float = 0.0
    mix_note: str = ""
    mix_note_en: str = ""
    note: str = ""


class ReinforcementAdditive(BaseModel):
    id: str
    name: str
    kind: Literal["none", "chopped_fiber", "continuous_rod"]
    compatible_families: List[str] = Field(default_factory=list)
    E_fiber_mpa: float = 0.0
    tensile_mpa: float = 0.0
    density_kg_m3: float = 1800.0
    default_vol_pct: float = 0.0
    max_vol_pct: float = 30.0
    efficiency_k: float = Field(
        default=0.30,
        description="Krenchel orientation/length efficiency factor (0.25-0.35 chopped 3D, ~0.80 continuous)",
    )
    viscosity_penalty: float = Field(
        default=1.0,
        description="Multiplier on min_channel_mm and pour_port_mm due to fiber bridging/viscosity",
    )
    needs_rebar_channels: bool = False
    cost_per_kg_pln: float = 0.0
    note: str = ""


FILL_MATERIALS: Dict[str, FillMaterial] = {
    m.id: m
    for m in [
        FillMaterial(
            id="pu_foam_rigid",
            name="Pianka PU sztywna zamkniętokomórkowa (100 kg/m³)",
            family="foam",
            density_kg_m3=100.0,
            E_mpa=32.0,
            nu=0.28,
            yield_mpa=0.75,
            compressive_mpa=0.95,
            expansion_pressure_kpa=60.0,
            vibration_factor=1.0,
            exotherm_c=60.0,
            shrinkage_pct=0.8,
            cure_hours=2.0,
            min_channel_mm=8.0,
            recommended_pour_mm=12.0,
            recommended_vent_mm=4.0,
            cost_per_kg_pln=55.0,
            mix_note="Składnik A+B 1:1 obj., czas żelowania ~90 s; zalać max 35% objętości przed rozprężeniem.",
            mix_note_en="Component A+B 1:1 by volume, gel time ~90 s; pour at most 35% of the volume before it expands.",
            note="Ultralekki rdzeń termoizolacyjny i akustyczny tłumiący drgania skorupy.",
        ),
        FillMaterial(
            id="pu_foam_structural",
            name="Pianka PU strukturalna wysokiej gęstości (320 kg/m³)",
            family="foam",
            density_kg_m3=320.0,
            E_mpa=185.0,
            nu=0.30,
            yield_mpa=3.2,
            compressive_mpa=5.8,
            expansion_pressure_kpa=120.0,
            vibration_factor=1.0,
            exotherm_c=75.0,
            shrinkage_pct=0.5,
            cure_hours=4.0,
            min_channel_mm=10.0,
            recommended_pour_mm=16.0,
            recommended_vent_mm=5.0,
            cost_per_kg_pln=78.0,
            mix_note="Wysokie ciśnienie rozprężania (120 kPa) — wymagana sztywna ścianka i odpowietrzniki!",
            mix_note_en="High expansion pressure (120 kPa): a stiff wall and vents are required!",
            note="Rdzeń sandwich do łopat, ramion dronów i lekkich wsporników kompozytowych.",
        ),
        FillMaterial(
            id="epoxy_resin",
            name="Żywica epoksydowa odlewnicza 2K",
            family="resin",
            density_kg_m3=1150.0,
            E_mpa=3100.0,
            nu=0.36,
            yield_mpa=62.0,
            compressive_mpa=95.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.0,
            exotherm_c=85.0,
            shrinkage_pct=0.25,
            cure_hours=24.0,
            min_channel_mm=4.0,
            recommended_pour_mm=10.0,
            recommended_vent_mm=3.5,
            cost_per_kg_pln=95.0,
            mix_note="Zalewać warstwami przy grubych przekrojach >40 mm dla ograniczenia egzotermii (~85°C).",
            mix_note_en="In sections thicker than 40 mm pour in layers, to limit the exotherm (~85°C).",
            note="Znakomita adhezja do PETG/ASA/PA-CF i wysoka wytrzymałość z ciętym włóknem węglowym/szklanym.",
        ),
        FillMaterial(
            id="polyurethane_resin",
            name="Żywica poliuretanowa odlewnicza (szybka 2K)",
            family="resin",
            density_kg_m3=1120.0,
            E_mpa=1450.0,
            nu=0.38,
            yield_mpa=38.0,
            compressive_mpa=58.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.0,
            exotherm_c=70.0,
            shrinkage_pct=0.45,
            cure_hours=2.0,
            min_channel_mm=4.5,
            recommended_pour_mm=11.0,
            recommended_vent_mm=3.5,
            cost_per_kg_pln=85.0,
            mix_note="Krótki pot-life (4–8 min) — wymieszać dokładnie przed zalaniem; wysoka udarność.",
            mix_note_en="Short pot life (4–8 min): mix thoroughly before pouring; high impact strength.",
            note="Odporna na uderzenia żywica do odlewów mechanicznych i obudów.",
        ),
        FillMaterial(
            id="polyester_resin",
            name="Żywica poliestrowa konstrukcyjna + MEKP",
            family="resin",
            density_kg_m3=1200.0,
            E_mpa=3600.0,
            nu=0.35,
            yield_mpa=50.0,
            compressive_mpa=105.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.0,
            exotherm_c=90.0,
            shrinkage_pct=1.8,
            cure_hours=12.0,
            min_channel_mm=5.0,
            recommended_pour_mm=12.0,
            recommended_vent_mm=3.5,
            cost_per_kg_pln=42.0,
            mix_note="Silny skurcz (~1.8%) i wysoka egzotermia (~90°C) — zalecane formy ASA/PA-CF lub rozbieralne.",
            mix_note_en="Strong shrinkage (~1.8%) and a high exotherm (~90°C): moulds of ASA/PA-CF or removable moulds are advised.",
            note="Ekonomiczna żywica do laminatów i odlewów z włóknem szklanym.",
        ),
        FillMaterial(
            id="concrete_fine",
            name="Beton drobnoziarnisty samozagęszczalny (SCC C40/50)",
            family="concrete",
            density_kg_m3=2350.0,
            E_mpa=34000.0,
            nu=0.20,
            yield_mpa=4.2,
            compressive_mpa=50.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.35,
            exotherm_c=40.0,
            shrinkage_pct=0.06,
            cure_hours=72.0,
            min_channel_mm=18.0,
            recommended_pour_mm=28.0,
            recommended_vent_mm=6.0,
            cost_per_kg_pln=0.9,
            mix_note="Kruszywo max 2–4 mm + superplastyfikator PCE; odpowietrzyć wibratorem lub stolikiem wibracyjnym.",
            mix_note_en="Aggregate up to 2–4 mm + PCE superplasticiser; let the air out with a vibrator or a vibrating table.",
            note="Klasyczny beton architektoniczny i konstrukcyjny do szalunków traconych i form 2-częściowych.",
        ),
        FillMaterial(
            id="uhpc_concrete",
            name="Beton ultrawytrzymały UHPC (140 MPa)",
            family="concrete",
            density_kg_m3=2450.0,
            E_mpa=48000.0,
            nu=0.21,
            yield_mpa=11.0,
            compressive_mpa=140.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.35,
            exotherm_c=45.0,
            shrinkage_pct=0.04,
            cure_hours=72.0,
            min_channel_mm=12.0,
            recommended_pour_mm=22.0,
            recommended_vent_mm=5.0,
            cost_per_kg_pln=5.5,
            mix_note="Mieszanka proszkowa o niskim w/c (~0.20); znakomita ciągliwość z mikrowłóknem stalowym/bazaltowym.",
            mix_note_en="A powder mix with a low w/c (~0.20); excellent ductility with steel or basalt microfibre.",
            note="Ekstremalna wytrzymałość na ściskanie i cienkościenne profile bioniczne.",
        ),
        FillMaterial(
            id="geopolymer_cast",
            name="Geopolimer odlewniczy niskowęglowy",
            family="concrete",
            density_kg_m3=2050.0,
            E_mpa=22000.0,
            nu=0.20,
            yield_mpa=3.8,
            compressive_mpa=45.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.25,
            exotherm_c=42.0,
            shrinkage_pct=0.08,
            cure_hours=48.0,
            min_channel_mm=14.0,
            recommended_pour_mm=24.0,
            recommended_vent_mm=5.0,
            cost_per_kg_pln=2.2,
            mix_note="Aktywator krzemianowy + metakaolin/popiół; bardzo odporny termicznie i chemicznie.",
            mix_note_en="Silicate activator + metakaolin/ash; resists heat and chemicals very well.",
            note="Ekologiczna alternatywa dla cementu portlandzkiego.",
        ),
        FillMaterial(
            id="gypsum_polymer",
            name="Gips polimerowy / Jesmonite AC730",
            family="gypsum",
            density_kg_m3=1800.0,
            E_mpa=8500.0,
            nu=0.25,
            yield_mpa=14.0,
            compressive_mpa=42.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.1,
            exotherm_c=48.0,
            shrinkage_pct=0.10,
            cure_hours=4.0,
            min_channel_mm=8.0,
            recommended_pour_mm=16.0,
            recommended_vent_mm=4.0,
            cost_per_kg_pln=28.0,
            mix_note="Baza mineralna + dyspersja akrylowa; łatwy w obróbce, bezwonny, szybko wiąże.",
            mix_note_en="Mineral base + acrylic dispersion; easy to work, odourless, sets quickly.",
            note="Idealny do szybkich prototypów, mebli i form z włóknem szklanym.",
        ),
        FillMaterial(
            id="pu_foam_mounting_low_exp",
            name="Pianka montażowa PU niskoprężna (pistolet/słomka)",
            family="foam",
            density_kg_m3=28.0,
            E_mpa=18.0,
            nu=0.30,
            yield_mpa=0.28,
            compressive_mpa=0.32,
            expansion_pressure_kpa=12.0,
            vibration_factor=1.0,
            exotherm_c=42.0,
            shrinkage_pct=0.2,
            cure_hours=2.0,
            min_channel_mm=6.0,
            recommended_pour_mm=9.0,
            recommended_vent_mm=4.0,
            cost_per_kg_pln=48.0,
            mix_note="Aplikować warstwami z pistoletu/słomki; zwilżyć wnętrze mgiełką wody dla szybszej polimeryzacji.",
            mix_note_en="Apply in layers with a gun or straw; mist the inside with water so that it cures faster.",
            note="Ultralekkie szybkie wypełnienie warsztatowe skorup 3D (wygłuszające, usztywniające przeciw wgnieceniu).",
        ),
        FillMaterial(
            id="glue_epoxy_2k",
            name="Klej epoksydowy konstrukcyjny 2K (strzykawka/mieszacz)",
            family="resin",
            density_kg_m3=1180.0,
            E_mpa=3100.0,
            nu=0.35,
            yield_mpa=58.0,
            compressive_mpa=85.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.0,
            exotherm_c=65.0,
            shrinkage_pct=0.25,
            cure_hours=12.0,
            min_channel_mm=3.5,
            recommended_pour_mm=6.0,
            recommended_vent_mm=3.0,
            cost_per_kg_pln=165.0,
            mix_note="Dozować z podwójnej strzykawki lub mieszacza statycznego 1:1 bez pęcherzy powietrza.",
            mix_note_en="Dispense from a double syringe or a static mixer 1:1, without air bubbles.",
            note="Wysoka wytrzymałość na ścinanie i bardzo dobra adhezja do PETG/PLA/PA-CF.",
        ),
        FillMaterial(
            id="glue_pu_expanding",
            name="Klej poliuretanowy konstrukcyjny (pęczniejący)",
            family="resin",
            density_kg_m3=650.0,
            E_mpa=850.0,
            nu=0.33,
            yield_mpa=18.0,
            compressive_mpa=24.0,
            expansion_pressure_kpa=18.0,
            vibration_factor=1.0,
            exotherm_c=48.0,
            shrinkage_pct=0.1,
            cure_hours=4.0,
            min_channel_mm=4.5,
            recommended_pour_mm=6.5,
            recommended_vent_mm=3.5,
            cost_per_kg_pln=95.0,
            mix_note="Lekko pęcznieje w trakcie wiązania, dokładnie wypełniając szczeliny i żebra kotwiące.",
            mix_note_en="Swells slightly while it sets and fills the gaps and the anchoring ribs exactly.",
            note="Kompromis między sztywnością kleju epoksydowego a ekspansją pianki PU.",
        ),
        FillMaterial(
            id="hot_melt_polyamide",
            name="Klej termotopliwy / masa zalewowa na gorąco",
            family="resin",
            density_kg_m3=980.0,
            E_mpa=420.0,
            nu=0.38,
            yield_mpa=12.0,
            compressive_mpa=16.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.0,
            exotherm_c=135.0,
            shrinkage_pct=0.8,
            cure_hours=0.2,
            min_channel_mm=5.0,
            recommended_pour_mm=8.0,
            recommended_vent_mm=3.5,
            cost_per_kg_pln=72.0,
            mix_note="Aplikacja na gorąco (~135°C) — wymaga powłoki z PETG-HT / ABS / ASA / PA-CF (nie PLA!).",
            mix_note_en="Applied hot (~135°C): it needs a shell of PETG-HT / ABS / ASA / PA-CF (not PLA!).",
            note="Błyskawiczne zastyganie w kilka minut, wysoka udarność i elastyczność.",
        ),
        FillMaterial(
            id="silicone_cast",
            name="Silikon addycyjny Shore 40A (elastyczny rdzeń)",
            family="elastomer",
            density_kg_m3=1180.0,
            E_mpa=3.2,
            nu=0.49,
            yield_mpa=5.5,
            compressive_mpa=12.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.0,
            exotherm_c=28.0,
            shrinkage_pct=0.10,
            cure_hours=12.0,
            min_channel_mm=5.0,
            recommended_pour_mm=12.0,
            recommended_vent_mm=3.5,
            cost_per_kg_pln=110.0,
            mix_note="Zalecane odpowietrzenie próżniowe przed wylaniem; brak skurczu i brak egzotermii.",
            mix_note_en="Vacuum degassing is advised before pouring; no shrinkage and no exotherm.",
            note="Do wibroizolatorów, elastycznych przegubów i tłumików drgań wewnątrz skorupy TPU/PETG.",
        ),
        FillMaterial(
            id="pu_foam_fiber_reinforced",
            name="Piana PU zbrojona włóknem CF/GF (360 kg/m³)",
            family="foam",
            density_kg_m3=360.0,
            E_mpa=1850.0,
            nu=0.30,
            yield_mpa=22.0,
            compressive_mpa=36.0,
            expansion_pressure_kpa=45.0,
            vibration_factor=1.0,
            exotherm_c=58.0,
            shrinkage_pct=0.2,
            cure_hours=2.0,
            min_channel_mm=8.0,
            recommended_pour_mm=14.0,
            recommended_vent_mm=4.0,
            cost_per_kg_pln=135.0,
            mix_note="Piana poliuretanowa z domieszką ciętych włókien węglowych/szklanych — idealna do kompozytów metal+piana.",
            mix_note_en="Polyurethane foam with chopped carbon/glass fibres: ideal for metal + foam composites.",
            note="Istniejąca piana konstrukcyjna ze zbrojeniem włóknistym o wysokiej sztywności ścinania rdzenia.",
        ),
        FillMaterial(
            id="syntactic_foam_epoxy",
            name="Piana syntaktyczna epoksydowa (mikrosfery szklane)",
            family="foam",
            density_kg_m3=580.0,
            E_mpa=2900.0,
            nu=0.33,
            yield_mpa=42.0,
            compressive_mpa=88.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.0,
            exotherm_c=60.0,
            shrinkage_pct=0.15,
            cure_hours=24.0,
            min_channel_mm=6.0,
            recommended_pour_mm=14.0,
            recommended_vent_mm=4.0,
            cost_per_kg_pln=220.0,
            mix_note="Pasta/zawiesina mikrosfer szklanych w żywicy epoksydowej — zero ciśnienia rozprężania.",
            mix_note_en="A paste/suspension of glass microspheres in epoxy resin: no expansion pressure at all.",
            note="Istniejąca piana lotnicza i morska o gigantycznej odporności na zgniatanie hydrostatyczne.",
        ),
        FillMaterial(
            id="al_foam_closed_cell",
            name="Piana aluminiowa zamkniętokomórkowa (Alporas)",
            family="foam",
            density_kg_m3=420.0,
            E_mpa=3800.0,
            nu=0.32,
            yield_mpa=14.0,
            compressive_mpa=28.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.0,
            exotherm_c=650.0,
            shrinkage_pct=0.5,
            cure_hours=1.0,
            min_channel_mm=8.0,
            recommended_pour_mm=16.0,
            recommended_vent_mm=5.0,
            cost_per_kg_pln=480.0,
            mix_note="Rdzeń metaliczny spieniany (AlSi + TiH2) — idealny do kompozytów z powłoką aluminiową lub stalową.",
            mix_note_en="A foamed metal core (AlSi + TiH2): ideal for composites with an aluminium or steel skin.",
            note="Istniejąca piana metaliczna: pochłania energię uderzeń, niepalna, bardzo sztywny rdzeń sandwich.",
        ),
        FillMaterial(
            id="cmf_steel_foam",
            name="🚀 Piana Metaliczna Kompozytowa CMF (Stal — Future Tech)",
            family="foam",
            density_kg_m3=2400.0,
            E_mpa=38000.0,
            nu=0.30,
            yield_mpa=185.0,
            compressive_mpa=440.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.0,
            exotherm_c=1100.0,
            shrinkage_pct=0.2,
            cure_hours=2.0,
            min_channel_mm=4.0,
            recommended_pour_mm=12.0,
            recommended_vent_mm=4.0,
            cost_per_kg_pln=3200.0,
            mix_note="Koncepcyjny spiek pustych sfer stalowych w osnowie metalicznej (Composite Metal Foam).",
            mix_note_en="A conceptual sinter of hollow steel spheres in a metal matrix (Composite Metal Foam).",
            note="Przyszłościowa piana metaliczna: 7–8× większa absorpcja energii uderzeń, bariera termiczna >600°C i ekranowanie radiacyjne.",
        ),
        FillMaterial(
            id="cmf_titanium_foam",
            name="🚀 Piana Metaliczna Tytanowa Ti-CMF (Future Tech)",
            family="foam",
            density_kg_m3=1450.0,
            E_mpa=34000.0,
            nu=0.33,
            yield_mpa=260.0,
            compressive_mpa=570.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.0,
            exotherm_c=1350.0,
            shrinkage_pct=0.2,
            cure_hours=2.0,
            min_channel_mm=3.5,
            recommended_pour_mm=12.0,
            recommended_vent_mm=4.0,
            cost_per_kg_pln=7500.0,
            mix_note="Koncepcyjna piana tytanowa ze sferami drążonymi — do struktur lotniczych i kosmicznych.",
            mix_note_en="A conceptual titanium foam with hollow spheres: for structures in aviation and space.",
            note="Ekstremalny stosunek wytrzymałości i pochłaniania energii do masy.",
        ),
        FillMaterial(
            id="graphene_aerogel_foam",
            name="🚀 Piana Grafenowo-Aerożelowa / CNT (Future Tech)",
            family="foam",
            density_kg_m3=180.0,
            E_mpa=14500.0,
            nu=0.26,
            yield_mpa=140.0,
            compressive_mpa=250.0,
            expansion_pressure_kpa=0.0,
            vibration_factor=1.0,
            exotherm_c=25.0,
            shrinkage_pct=0.05,
            cure_hours=4.0,
            min_channel_mm=2.5,
            recommended_pour_mm=10.0,
            recommended_vent_mm=3.0,
            cost_per_kg_pln=12000.0,
            mix_note="Koncepcyjny rdzeń z nanorurek węglowych i aerożelu grafenowego (0.18 g/cm³).",
            mix_note_en="A conceptual core of carbon nanotubes and graphene aerogel (0.18 g/cm³).",
            note="Ultralekki metamateriał przyszłości o sztywności zbliżonej do stopów lekkich i ekstremalnej izolacji.",
        ),
    ]
}


REINFORCEMENTS: Dict[str, ReinforcementAdditive] = {
    r.id: r
    for r in [
        ReinforcementAdditive(
            id="none",
            name="Brak zbrojenia (czysty materiał zalewowy)",
            kind="none",
            compatible_families=["foam", "resin", "concrete", "gypsum", "elastomer"],
            E_fiber_mpa=0.0,
            tensile_mpa=0.0,
            density_kg_m3=1000.0,
            default_vol_pct=0.0,
            max_vol_pct=0.0,
            efficiency_k=0.0,
            viscosity_penalty=1.0,
            needs_rebar_channels=False,
            cost_per_kg_pln=0.0,
            note="Jednorodny odlew bez dodatków zbrojących.",
        ),
        ReinforcementAdditive(
            id="chopped_carbon_fiber",
            name="Włókno węglowe cięte (3–6 mm)",
            kind="chopped_fiber",
            compatible_families=["resin", "foam", "concrete", "gypsum"],
            E_fiber_mpa=230000.0,
            tensile_mpa=3800.0,
            density_kg_m3=1780.0,
            default_vol_pct=10.0,
            max_vol_pct=25.0,
            efficiency_k=0.32,
            viscosity_penalty=1.35,
            needs_rebar_channels=False,
            cost_per_kg_pln=180.0,
            note="Radykalnie zwiększa sztywność i wytrzymałość na rozciąganie żywic epoksydowych i PU.",
        ),
        ReinforcementAdditive(
            id="chopped_glass_fiber",
            name="Włókno szklane cięte E-Glass / AR (6–12 mm)",
            kind="chopped_fiber",
            compatible_families=["resin", "foam", "concrete", "gypsum"],
            E_fiber_mpa=72000.0,
            tensile_mpa=2400.0,
            density_kg_m3=2550.0,
            default_vol_pct=12.0,
            max_vol_pct=30.0,
            efficiency_k=0.30,
            viscosity_penalty=1.30,
            needs_rebar_channels=False,
            cost_per_kg_pln=35.0,
            note="Ekonomiczne zbrojenie rozproszone odporne na alkalia (AR) do betonu, gipsu i żywic.",
        ),
        ReinforcementAdditive(
            id="basalt_fiber",
            name="Włókno bazaltowe cięte (6–12 mm)",
            kind="chopped_fiber",
            compatible_families=["concrete", "resin", "gypsum"],
            E_fiber_mpa=89000.0,
            tensile_mpa=3000.0,
            density_kg_m3=2650.0,
            default_vol_pct=8.0,
            max_vol_pct=25.0,
            efficiency_k=0.32,
            viscosity_penalty=1.30,
            needs_rebar_channels=False,
            cost_per_kg_pln=48.0,
            note="Naturalne włókno mineralne — wyższa wytrzymałość i odporność na alkalia w betonie/UHPC.",
        ),
        ReinforcementAdditive(
            id="aramid_kevlar",
            name="Włókno aramidowe / Kevlar cięte (3–6 mm)",
            kind="chopped_fiber",
            compatible_families=["resin", "foam", "elastomer"],
            E_fiber_mpa=120000.0,
            tensile_mpa=3400.0,
            density_kg_m3=1440.0,
            default_vol_pct=8.0,
            max_vol_pct=20.0,
            efficiency_k=0.30,
            viscosity_penalty=1.45,
            needs_rebar_channels=False,
            cost_per_kg_pln=260.0,
            note="Najwyższa udarność i odporność na pękanie zmęczeniowe w kompozytach żywicznych.",
        ),
        ReinforcementAdditive(
            id="steel_microfiber",
            name="Mikrowłókno stalowe mosiężnowane (13 mm)",
            kind="chopped_fiber",
            compatible_families=["concrete", "gypsum"],
            E_fiber_mpa=210000.0,
            tensile_mpa=2200.0,
            density_kg_m3=7850.0,
            default_vol_pct=3.0,
            max_vol_pct=8.0,
            efficiency_k=0.35,
            viscosity_penalty=1.40,
            needs_rebar_channels=False,
            cost_per_kg_pln=22.0,
            note="Standard zbrojenia rozproszonego UHPC — ogranicza kruche pękanie betonu.",
        ),
        ReinforcementAdditive(
            id="carbon_rods",
            name="Pręty węglowe ciągłe CFRP (w kanałach nośnych)",
            kind="continuous_rod",
            compatible_families=["resin", "concrete", "foam", "gypsum"],
            E_fiber_mpa=145000.0,
            tensile_mpa=2400.0,
            density_kg_m3=1600.0,
            default_vol_pct=6.0,
            max_vol_pct=25.0,
            efficiency_k=0.82,
            viscosity_penalty=1.10,
            needs_rebar_channels=True,
            cost_per_kg_pln=340.0,
            note="Generuje przelotowe kanały wzdłuż ścieżek sił dla prętów CFRP wklejanych przy zalewaniu.",
        ),
        ReinforcementAdditive(
            id="glass_rebar",
            name="Pręty kompozytowe GFRP (szklano-epoksydowe)",
            kind="continuous_rod",
            compatible_families=["concrete", "resin", "gypsum"],
            E_fiber_mpa=50000.0,
            tensile_mpa=1000.0,
            density_kg_m3=2100.0,
            default_vol_pct=6.0,
            max_vol_pct=25.0,
            efficiency_k=0.78,
            viscosity_penalty=1.10,
            needs_rebar_channels=True,
            cost_per_kg_pln=38.0,
            note="Nierdzewne pręty zbrojeniowe do betonu i geopolimerów (generuje kanały zbrojeniowe).",
        ),
        ReinforcementAdditive(
            id="steel_rebar",
            name="Pręty stalowe żebrowane B500 (w kanałach nośnych)",
            kind="continuous_rod",
            compatible_families=["concrete"],
            E_fiber_mpa=205000.0,
            tensile_mpa=500.0,
            density_kg_m3=7850.0,
            default_vol_pct=5.0,
            max_vol_pct=20.0,
            efficiency_k=0.80,
            viscosity_penalty=1.15,
            needs_rebar_channels=True,
            cost_per_kg_pln=6.0,
            note="Klasyczne pręty stalowe żelbetowe wsuwane w kanały przed zalaniem betonu.",
        ),
    ]
}


SHELL_HDT_C: Dict[str, float] = {
    "pla": 55.0,
    "petg": 75.0,
    "asa": 95.0,
    "pa_cf": 140.0,
    "tpu": 70.0,
    "resin_tough": 65.0,
    "pa12_sls": 160.0,
    "wood_composite": 60.0,
    "alsi10mg": 450.0,
    "ti64": 600.0,
    "ss316l": 650.0,
    "concrete_3dp": 300.0,
    "concrete": 300.0,
    "reinforced_concrete": 300.0,
    "geopolymer": 300.0,
    "gypsum": 120.0,
}


def get_fill_material(fill_id: str) -> FillMaterial:
    key = str(fill_id or "epoxy_resin").lower().strip()
    if key in FILL_MATERIALS:
        return FILL_MATERIALS[key]
    warnings.warn(f"Nieznany materiał zalewowy '{fill_id}' — użyto 'epoxy_resin'.", RuntimeWarning, stacklevel=2)
    return FILL_MATERIALS["epoxy_resin"]


def get_reinforcement(reinf_id: str) -> ReinforcementAdditive:
    key = str(reinf_id or "none").lower().strip()
    if key in REINFORCEMENTS:
        return REINFORCEMENTS[key]
    warnings.warn(f"Nieznane zbrojenie '{reinf_id}' — użyto 'none'.", RuntimeWarning, stacklevel=2)
    return REINFORCEMENTS["none"]


def compute_composite_fill_properties(
    fill_id: str,
    reinf_id: str,
    reinf_vol_pct: float,
) -> Dict[str, Any]:
    """Compute effective composite core properties using modified Rule of Mixtures + Krenchel factor."""
    fill = get_fill_material(fill_id)
    reinf = get_reinforcement(reinf_id)

    compat_ok = fill.family in reinf.compatible_families or reinf.kind == "none"
    compat_note = ""
    if not compat_ok:
        compat_note = Both(
            f"Zbrojenie '{reinf.name}' jest zwykle niezalecane dla rodziny '{fill.family}' "
            f"(zalecane: {', '.join(reinf.compatible_families)}).",
            f"The reinforcement “{english_name(reinf.name)}” is usually not advised for the family “{fill.family}” "
            f"(advised: {', '.join(reinf.compatible_families)}).",
        )

    if reinf.kind == "none" or reinf.max_vol_pct <= 0.0:
        vf_pct = 0.0
    else:
        vf_pct = float(min(max(0.0, reinf_vol_pct), reinf.max_vol_pct))
    vf = vf_pct / 100.0

    # Modified Rule of Mixtures with Krenchel orientation/length efficiency factor
    e_eff = (1.0 - vf) * fill.E_mpa + reinf.efficiency_k * vf * reinf.E_fiber_mpa
    # Matrix-interface-bounded tensile/flexural transfer
    sigma_transfer = min(reinf.tensile_mpa * 0.35, fill.yield_mpa * 12.0 + 0.18 * reinf.tensile_mpa)
    yield_eff = (1.0 - vf) * fill.yield_mpa + reinf.efficiency_k * vf * sigma_transfer
    rho_eff = (1.0 - vf) * fill.density_kg_m3 + vf * reinf.density_kg_m3

    # Viscosity & fiber-bridging adjustment for ports and internal channels
    visc_mult = 1.0 + max(0.0, reinf.viscosity_penalty - 1.0) * (0.4 + 0.6 * (vf_pct / max(reinf.max_vol_pct, 1.0)))
    min_channel_mm = round(fill.min_channel_mm * visc_mult, 1)
    rec_pour_mm = round(fill.recommended_pour_mm * visc_mult, 1)
    rec_vent_mm = round(fill.recommended_vent_mm * (1.0 + 0.15 * (visc_mult - 1.0)), 1)

    # Mass fraction for accurate costing
    mass_reinf = vf * reinf.density_kg_m3
    mass_matrix = (1.0 - vf) * fill.density_kg_m3
    total_mass_per_m3 = max(1e-6, mass_reinf + mass_matrix)
    reinf_mass_frac = mass_reinf / total_mass_per_m3
    cost_per_kg = (1.0 - reinf_mass_frac) * fill.cost_per_kg_pln + reinf_mass_frac * reinf.cost_per_kg_pln

    return {
        "fill_id": fill.id,
        "reinforcement_id": reinf.id,
        "reinforcement_kind": reinf.kind,
        "effective_vol_pct": round(vf_pct, 1),
        "reinf_mass_frac": round(reinf_mass_frac, 4),
        "E_mpa": round(float(e_eff), 1),
        "nu": float(fill.nu),
        "yield_mpa": round(float(yield_eff), 2),
        "compressive_mpa": round(float(fill.compressive_mpa * (1.0 + 0.35 * vf)), 1),
        "density_kg_m3": round(float(rho_eff), 1),
        "min_channel_mm": min_channel_mm,
        "recommended_pour_mm": rec_pour_mm,
        "recommended_vent_mm": rec_vent_mm,
        "cost_per_kg_pln": round(float(cost_per_kg), 2),
        "compatibility_ok": compat_ok,
        "compatibility_note": compat_note,
    }


def _resolve_core_fill_material_props(core_mat_id: str) -> Optional[Dict[str, Any]]:
    """Resolve core fill material properties from MATERIALS or FILL_MATERIALS."""
    key = str(core_mat_id or "").strip().lower()
    if key in ("", "same", "none"):
        return None
    if key in MATERIALS:
        cm = MATERIALS[key]
        return {
            "id": cm.id,
            "name": cm.name,
            "E_mpa": float(cm.E_mpa),
            "yield_mpa": float(cm.yield_mpa),
            "density_kg_m3": float(cm.density_kg_m3),
            "nu": float(cm.nu),
            "cost_per_kg_pln": float(cm.cost_per_kg_pln),
            "is_future_material": bool(cm.is_future_material),
            "future_horizon": str(cm.future_horizon or ""),
        }
    if key in FILL_MATERIALS:
        fm = FILL_MATERIALS[key]
        return {
            "id": fm.id,
            "name": fm.name,
            "E_mpa": float(fm.E_mpa),
            "yield_mpa": float(fm.yield_mpa),
            "density_kg_m3": float(fm.density_kg_m3),
            "nu": float(fm.nu),
            "cost_per_kg_pln": float(fm.cost_per_kg_pln),
            "is_future_material": False,
            "future_horizon": "",
        }
    return None


def _has_no_internal_cavities(spec: "BionicSpec") -> bool:
    """Return True when spec configures a monolithic solid without internal cavities."""
    internal_core_mode = str(getattr(spec.bionic, "internal_core_mode", "auto") or "auto").strip().lower()
    design_scope = getattr(spec.bionic, "design_scope", "conceptual")
    print_structure_mode = getattr(spec.bionic, "print_structure_mode", "auto")
    return internal_core_mode == "monolithic_solid" or (
        design_scope == "print_3d" and print_structure_mode == "solid_slicer"
    )


def _compute_composite_skin_core_effective(spec: "BionicSpec", base_mat: Material) -> Optional[Material]:
    """Compute effective sandwich Material for Skin+Core composite (core_fill_material != 'same')."""
    if _has_no_internal_cavities(spec):
        return None
    core_mat_id = str(getattr(spec.bionic, "core_fill_material", "same") or "same").strip().lower()
    core_props = _resolve_core_fill_material_props(core_mat_id)
    if core_props is None:
        return None

    foam_fiber = max(0.0, min(1.0, float(getattr(spec.bionic, "foam_fiber_reinforcement", 0.0) or 0.0)))
    core_E = float(core_props["E_mpa"])
    core_yield = float(core_props["yield_mpa"])
    core_rho = float(core_props["density_kg_m3"])
    core_nu = float(core_props["nu"])
    core_cost = float(core_props["cost_per_kg_pln"])
    if foam_fiber > 0.0:
        core_E *= 1.0 + 1.8 * foam_fiber
        core_yield *= 1.0 + 1.2 * foam_fiber
        core_rho *= 1.0 + 0.15 * foam_fiber

    cortical = float(getattr(spec.bionic, "cortical_shell_mm", 1.8) or 1.8)
    exp_val = float(getattr(spec.bionic, "internal_core_expansion", 0.0) or 0.0)
    w_skin = max(0.22, min(0.55, 0.32 + 0.02 * (cortical - 1.8) - 0.12 * exp_val))
    w_core = 1.0 - w_skin

    E_voigt = w_skin * base_mat.E_mpa + w_core * core_E
    if abs(core_E - base_mat.E_mpa) < 1e-6:
        E_blend = float(base_mat.E_mpa)
    else:
        d_hs = core_E * w_skin + base_mat.E_mpa * (1.0 + w_core)
        E_hs = base_mat.E_mpa * (base_mat.E_mpa * w_skin + core_E * (1.0 + w_core)) / max(d_hs, 1e-6)
        if core_E <= base_mat.E_mpa:
            E_cand = max(E_hs, w_skin * base_mat.E_mpa + 0.85 * w_core * core_E)
        else:
            E_cand = E_hs
        E_blend = min(E_cand, E_voigt)

    if core_yield >= base_mat.yield_mpa:
        yield_blend = base_mat.yield_mpa * (1.0 + 0.12 * w_core)
    else:
        yield_blend = max(
            base_mat.yield_mpa * (0.72 + 0.28 * w_skin),
            w_skin * base_mat.yield_mpa + w_core * core_yield,
        )
    rho_blend = w_skin * base_mat.density_kg_m3 + w_core * core_rho
    nu_blend = w_skin * base_mat.nu + w_core * core_nu
    reinf_tag = f" + włókna {int(round(foam_fiber * 100))}%" if foam_fiber > 0.01 else ""

    return Material(
        id=f"comp_{base_mat.id}_{core_mat_id}",
        name=f"{base_mat.name} + {core_props['name']}{reinf_tag}",
        process="Kompozyt (Powłoka+Rdzeń)",
        E_mpa=max(1.0, round(E_blend, 1)),
        nu=float(min(0.49, max(0.1, nu_blend))),
        density_kg_m3=max(50.0, round(rho_blend, 1)),
        yield_mpa=max(0.2, round(yield_blend, 2)),
        compressive_strength_ratio=base_mat.compressive_strength_ratio,
        z_strength_factor=base_mat.z_strength_factor,
        min_feature_mm=base_mat.min_feature_mm,
        max_overhang_deg=base_mat.max_overhang_deg,
        cost_per_kg_pln=round(w_skin * base_mat.cost_per_kg_pln + w_core * core_cost, 2),
        color_hex=base_mat.color_hex,
        is_future_material=bool(base_mat.is_future_material or core_props["is_future_material"]),
        future_horizon=str(core_props["future_horizon"] or base_mat.future_horizon or ""),
        note="Efektywny kompozyt Powłoka+Rdzeń obliczony dla MES.",
    )


def get_effective_structural_material(spec: "BionicSpec") -> Material:
    """Return effective structural Material for FEM: formwork composite first, then Skin+Core composite, else base."""
    base_mat = get_material(spec.material)
    fw = getattr(spec.bionic, "formwork", None)
    if fw is not None and fw.enabled and fw.use_composite_in_fem:
        comp = compute_composite_fill_properties(fw.fill_material, fw.reinforcement, fw.reinforcement_pct)
        shell_mat = get_material(spec.print_material)

        if fw.mode == "stay_in_place":
            # Approximate sandwich/composite contribution of permanent outer shell (~18% stiffness share) + core (~82%)
            w_shell = 0.18
            w_core = 0.82
            E_blend = w_shell * shell_mat.E_mpa + w_core * float(comp["E_mpa"])
            yield_blend = w_shell * shell_mat.yield_mpa + w_core * float(comp["yield_mpa"])
            rho_blend = w_shell * shell_mat.density_kg_m3 + w_core * float(comp["density_kg_m3"])
            nu_blend = w_shell * shell_mat.nu + w_core * float(comp["nu"])
        else:
            # Peel-away or removable mold: finished structural part is purely the cured composite fill
            E_blend = float(comp["E_mpa"])
            yield_blend = float(comp["yield_mpa"])
            rho_blend = float(comp["density_kg_m3"])
            nu_blend = float(comp["nu"])

        fill = get_fill_material(fw.fill_material)
        reinf = get_reinforcement(fw.reinforcement)
        reinf_label = f" + {reinf.name}" if reinf.kind != "none" else ""
        return Material(
            id=f"fw_{fill.id}_{reinf.id}",
            name=f"{fill.name}{reinf_label}",
            process=f"Szalunek ({fw.mode})",
            E_mpa=max(1.0, round(E_blend, 1)),
            nu=float(min(0.49, max(0.1, nu_blend))),
            density_kg_m3=max(50.0, round(rho_blend, 1)),
            yield_mpa=max(0.2, round(yield_blend, 2)),
            z_strength_factor=0.92 if fw.mode != "stay_in_place" else 0.85,
            min_feature_mm=float(comp["min_channel_mm"]),
            max_overhang_deg=shell_mat.max_overhang_deg,
            cost_per_kg_pln=float(comp["cost_per_kg_pln"]),
            color_hex=shell_mat.color_hex,
            note="Efektywny kompozyt zalewowy obliczony dla MES.",
        )

    comp_skin_core = _compute_composite_skin_core_effective(spec, base_mat)
    if comp_skin_core is not None:
        return comp_skin_core

    return base_mat


def describe_effective_fem_material(spec: "BionicSpec") -> Dict[str, Any]:
    """Return structured metadata describing which material or composite FEM actually evaluates."""
    base_mat = get_material(spec.material)
    eff_mat = get_effective_structural_material(spec)
    fw = getattr(spec.bionic, "formwork", None)

    if fw is not None and fw.enabled and fw.use_composite_in_fem:
        fill = get_fill_material(fw.fill_material)
        reinf = get_reinforcement(fw.reinforcement)
        shell_mat = get_material(spec.print_material)
        reinf_label = (
            f"{reinf.name} ({round(float(fw.reinforcement_pct), 1)}%)"
            if reinf.kind != "none" and float(fw.reinforcement_pct) > 0
            else ""
        )
        parts_pl = [shell_mat.name if fw.mode == "stay_in_place" else f"Forma ({fw.mode})", fill.name]
        if reinf_label:
            parts_pl.append(reinf_label)
        return {
            "mode": "formwork",
            "effective_id": eff_mat.id,
            "effective_name": eff_mat.name,
            "shell_material_id": shell_mat.id,
            "shell_material_name": shell_mat.name,
            "core_material_id": fill.id,
            "core_material_name": fill.name,
            "reinforcement_label": reinf_label,
            "E_mpa": float(eff_mat.E_mpa),
            "yield_mpa": float(eff_mat.yield_mpa),
            "allowable_mpa": round(float(eff_mat.allowable_mpa), 2),
            "density_kg_m3": float(eff_mat.density_kg_m3),
            "is_future_material": bool(eff_mat.is_future_material),
            "future_horizon": str(eff_mat.future_horizon or ""),
            "label_pl": "Szalunek [" + " + ".join(parts_pl) + "]",
            "label_en": "Formwork [" + " + ".join(parts_pl) + "]",
        }

    core_mat_id = str(getattr(spec.bionic, "core_fill_material", "same") or "same").strip().lower()
    core_props = _resolve_core_fill_material_props(core_mat_id)
    if core_props is not None and not _has_no_internal_cavities(spec):
        foam_fiber = max(0.0, min(1.0, float(getattr(spec.bionic, "foam_fiber_reinforcement", 0.0) or 0.0)))
        reinf_label = f"Włókna CF/GF/CNT {int(round(foam_fiber * 100))}%" if foam_fiber > 0.01 else ""
        parts = [base_mat.name, str(core_props["name"])]
        if reinf_label:
            parts.append(reinf_label)
        return {
            "mode": "composite_skin_core",
            "effective_id": eff_mat.id,
            "effective_name": eff_mat.name,
            "shell_material_id": base_mat.id,
            "shell_material_name": base_mat.name,
            "core_material_id": str(core_props["id"]),
            "core_material_name": str(core_props["name"]),
            "reinforcement_label": reinf_label,
            "E_mpa": float(eff_mat.E_mpa),
            "yield_mpa": float(eff_mat.yield_mpa),
            "allowable_mpa": round(float(eff_mat.allowable_mpa), 2),
            "density_kg_m3": float(eff_mat.density_kg_m3),
            "is_future_material": bool(eff_mat.is_future_material),
            "future_horizon": str(eff_mat.future_horizon or ""),
            "label_pl": "Kompozyt [" + " + ".join(parts) + "]",
            "label_en": "Composite [" + " + ".join(parts) + "]",
        }

    return {
        "mode": "mono",
        "effective_id": base_mat.id,
        "effective_name": base_mat.name,
        "shell_material_id": base_mat.id,
        "shell_material_name": base_mat.name,
        "core_material_id": base_mat.id,
        "core_material_name": base_mat.name,
        "reinforcement_label": "",
        "E_mpa": float(base_mat.E_mpa),
        "yield_mpa": float(base_mat.yield_mpa),
        "allowable_mpa": round(float(base_mat.allowable_mpa), 2),
        "density_kg_m3": float(base_mat.density_kg_m3),
        "is_future_material": bool(base_mat.is_future_material),
        "future_horizon": str(base_mat.future_horizon or ""),
        "label_pl": f"{base_mat.name} (Monomateriał)",
        "label_en": f"{base_mat.name} (Monomaterial)",
    }


def compute_recommended_wall_mm(
    spec: "BionicSpec",
    part_height_mm: float,
    voxel_mm: float = 1.0,
) -> Tuple[float, float]:
    """Estimate peak hydrostatic + foaming pressure [kPa] and safe formwork shell wall thickness [mm]."""
    fw = spec.bionic.formwork
    fill = get_fill_material(fw.fill_material)
    comp = compute_composite_fill_properties(fw.fill_material, fw.reinforcement, fw.reinforcement_pct)
    shell_mat = get_material(spec.print_material)

    h_m = max(0.02, float(part_height_mm) / 1000.0)
    hydro_kpa = float(comp["density_kg_m3"]) * 9.81 * h_m * float(fill.vibration_factor) / 1000.0
    peak_kpa = hydro_kpa + float(fill.expansion_pressure_kpa)

    nozzle = float(getattr(spec.bionic, "nozzle_mm", 0.4) or 0.4)
    min_print_wall = max(shell_mat.min_feature_mm, 3.0 * nozzle, 1.4)

    # Pressure-based wall heuristic scaled to typical unsupported span (~30-80 mm) and shell strength
    allow_mpa = max(4.0, shell_mat.allowable_mpa)
    pressure_wall = 1.2 + math.sqrt(max(0.0, peak_kpa) / allow_mpa) * 1.15
    if fw.internal_ties:
        pressure_wall *= 0.78

    if fw.mode == "peel_away":
        # Peel-away needs to be thick enough to hold shape yet thin enough to crack along V-groove
        rec_wall = max(min_print_wall, min(3.6, pressure_wall))
    elif fw.mode in ("removable_mold", "modular_mold"):
        rec_wall = max(4.5, float(fw.mold_wall_mm), pressure_wall * 1.6)
    else:
        rec_wall = max(min_print_wall, pressure_wall)

    rec_wall = max(rec_wall, float(voxel_mm) * 1.45)
    return round(float(rec_wall), 2), round(float(peak_kpa), 2)


def resolve_flow_safe_formwork_ports(fw: Any) -> Tuple[float, float, bool, Optional[str]]:
    """Resolve effective pour/vent diameters, widening automatically when rheology requires."""
    from biotopo.models import resolve_effective_pour_port_mm

    comp = compute_composite_fill_properties(fw.fill_material, fw.reinforcement, fw.reinforcement_pct)
    eff_pour = float(resolve_effective_pour_port_mm(fw))
    eff_vent = float(getattr(fw, "vent_hole_mm", 4.0))
    flow_ok = eff_pour >= float(comp["recommended_pour_mm"]) * 0.78
    if not flow_ok and bool(getattr(fw, "auto_adjust_ports_for_flow", True)):
        eff_pour = max(eff_pour, float(comp["recommended_pour_mm"]))
        eff_vent = max(eff_vent, float(comp["recommended_vent_mm"]))
        note = Both(
            f"Automatycznie powiększono wlew do Ø{eff_pour:.1f} mm "
            f"i odpowietrzenia do Ø{eff_vent:.1f} mm dla lepkości materiału.",
            f"The pouring hole was widened automatically to Ø{eff_pour:.1f} mm "
            f"and the vents to Ø{eff_vent:.1f} mm, because the material is viscous.",
        )
        return (round(eff_pour, 1), round(eff_vent, 1), True, note)
    return (round(eff_pour, 1), round(eff_vent, 1), flow_ok, None)


def compute_formwork_engineering_report(
    spec: "BionicSpec",
    shell_volume_mm3: float,
    cavity_volume_mm3: float,
    part_height_mm: float,
    effective_wall_mm: float,
    pour_ports_count: int,
    vents_count: int,
    rebar_channels_count: int,
    mold_parts_count: int = 1,
    mold_zip_available: bool = False,
    min_cavity_span_mm: Optional[float] = None,
    extra_warnings: Optional[List[str]] = None,
    extra_report_fields: Optional[Dict[str, Any]] = None,
    undercut_report: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build complete casting, dosing, pressure, thermal, and cost report for BioTopo UI & API."""
    fw = spec.bionic.formwork
    fill = get_fill_material(fw.fill_material)
    reinf = get_reinforcement(fw.reinforcement)
    shell_mat = get_material(spec.print_material)
    comp = compute_composite_fill_properties(fw.fill_material, fw.reinforcement, fw.reinforcement_pct)
    rec_wall_mm, peak_kpa = compute_recommended_wall_mm(spec, part_height_mm)

    shell_vol_cm3 = max(0.0, float(shell_volume_mm3) / 1000.0)
    cavity_vol_cm3 = max(0.0, float(cavity_volume_mm3) / 1000.0)
    # Expanding foams should be poured to ~45% nominal cavity charge or full cured density mass
    shell_mass_g = shell_vol_cm3 * (shell_mat.density_kg_m3 / 1000.0)
    fill_total_mass_g = cavity_vol_cm3 * (float(comp["density_kg_m3"]) / 1000.0)
    reinf_frac = float(comp["reinf_mass_frac"])
    reinf_mass_g = fill_total_mass_g * reinf_frac
    matrix_mass_g = fill_total_mass_g - reinf_mass_g
    total_mass_g = fill_total_mass_g if fw.mode != "stay_in_place" else (shell_mass_g + fill_total_mass_g)

    shell_cost = (shell_mass_g / 1000.0) * shell_mat.cost_per_kg_pln
    matrix_cost = (matrix_mass_g / 1000.0) * fill.cost_per_kg_pln
    reinf_cost = (reinf_mass_g / 1000.0) * reinf.cost_per_kg_pln
    total_cost = shell_cost + matrix_cost + reinf_cost

    eff_pour_port_mm, eff_vent_hole_mm, flowability_ok, port_adjustment_note = resolve_flow_safe_formwork_ports(fw)
    ports_auto_adjusted = port_adjustment_note is not None
    export_blocked_by_flowability = (not flowability_ok) and (not bool(getattr(fw, "auto_adjust_ports_for_flow", True)))
    shell_hdt_c = float(SHELL_HDT_C.get(shell_mat.id, 65.0))
    thermal_ok = fill.exotherm_c <= shell_hdt_c + 5.0
    wall_pressure_ok = float(effective_wall_mm) >= rec_wall_mm * 0.88

    fill_en, reinf_en = english_name(fill.name), english_name(reinf.name)
    warnings_list: List[str] = list(extra_warnings or [])
    if port_adjustment_note:
        warnings_list.append(port_adjustment_note)
    if not comp["compatibility_ok"]:
        warnings_list.append(comp["compatibility_note"])
    if not thermal_ok:
        warnings_list.append(Both(
            f"Ryzyko deformacji termicznej: egzotermia {fill.name} (~{fill.exotherm_c:.0f}°C) "
            f"przekracza HDT materiału powłoki {shell_mat.name} (~{shell_hdt_c:.0f}°C). "
            f"Zalecany PETG/ASA/PA-CF lub zalewanie warstwami.",
            f"Risk of warping from heat: the exotherm of {fill_en} (~{fill.exotherm_c:.0f}°C) "
            f"is above the HDT of the shell material {english_name(shell_mat.name)} (~{shell_hdt_c:.0f}°C). "
            f"PETG/ASA/PA-CF or pouring in layers is advised.",
        ))
    if not wall_pressure_ok:
        warnings_list.append(Both(
            f"Zbyt cienka ścianka szalunku ({effective_wall_mm:.1f} mm < zalecane {rec_wall_mm:.1f} mm) "
            f"dla ciśnienia {peak_kpa:.1f} kPa. Włącz żebra spinające lub zwiększ grubość ścianki.",
            f"The wall of the mould is too thin ({effective_wall_mm:.1f} mm < advised {rec_wall_mm:.1f} mm) "
            f"for a pressure of {peak_kpa:.1f} kPa. Turn on the ties inside or make the wall thicker.",
        ))
    if not flowability_ok:
        warnings_list.append(Both(
            f"Otwór zalewowy Ø{eff_pour_port_mm:.1f} mm może być zbyt wąski dla {fill.name} "
            f"(zalecane ≥ Ø{comp['recommended_pour_mm']:.1f} mm).",
            f"The pouring hole of Ø{eff_pour_port_mm:.1f} mm may be too narrow for {fill_en} "
            f"(advised ≥ Ø{comp['recommended_pour_mm']:.1f} mm).",
        ))
    if min_cavity_span_mm is not None and min_cavity_span_mm < float(comp["min_channel_mm"]):
        warnings_list.append(Both(
            f"Wąskie kanały wewnętrzne ({min_cavity_span_mm:.1f} mm < {comp['min_channel_mm']:.1f} mm) "
            "mogą utrudnić odpowietrzenie.",
            f"Narrow channels inside ({min_cavity_span_mm:.1f} mm < {comp['min_channel_mm']:.1f} mm) "
            "may trap air.",
        ))

    steps: List[str] = []
    if fw.mode == "removable_mold":
        steps.append(Both("1. Wydrukuj połówki formy A i B (PETG/ASA, 4–5 obrysów), wyszlifuj i nałóż rozdzielacz (wosk/PVA).",
                          "1. Print the mould halves A and B (PETG/ASA, 4–5 perimeters), sand them and apply a release agent (wax/PVA)."))
        steps.append(Both("2. Złóż połówki na kołki pozycjonujące i ściśnij ściskami stolarskimi lub śrubami.",
                          "2. Put the halves together on the locating pins and press them with carpenter’s clamps or screws."))
    elif fw.mode == "modular_mold":
        steps.append(Both("1. Wydrukuj sektory formy, wkładki rdzeniowe oraz obejmę klinową (keystone collar) z paczki modular_mold_bundle.zip.",
                          "1. Print the mould sectors, the core plugs and the wedge collar (keystone collar) from the package modular_mold_bundle.zip."))
        steps.append(Both("2. Złóż elementy wg kolejności assembly_order z demolding_sequence.json i zaciśnij obejmę samoklinującą.",
                          "2. Put the pieces together in the order assembly_order from demolding_sequence.json and tighten the self-locking collar."))
    elif fw.mode == "peel_away":
        steps.append(Both("1. Wydrukuj jednorazowy szalunek z nacięciem V-groove (zalecany PETG/HIPS/PVB, uszczelnij łączenia taśmą).",
                          "1. Print the single-use mould with the V-groove (PETG/HIPS/PVB advised; seal the joints with tape)."))
        steps.append(Both("2. Wnętrze warto natrzeć cienką warstwą rozdzielacza woskowego przed zalaniem.",
                          "2. It is worth rubbing the inside with a thin layer of wax release agent before pouring."))
    else:
        steps.append(Both("1. Wydrukuj skorupę szalunku traconego (100% szczelności obrysów, min. 3–4 perimeters).",
                          "1. Print the shell of the stay-in-place mould (perimeters 100% tight, at least 3–4 of them)."))

    if rebar_channels_count > 0:
        rod_label = reinf.name if reinf.kind == "continuous_rod" else "pręty zbrojeniowe (CFRP / GFRP / stalowe)"
        rod_label_en = reinf_en if reinf.kind == "continuous_rod" else "reinforcing rods (CFRP / GFRP / steel)"
        steps.append(Both(
            f"2. Wsuń zbrojenie ciągłe ({rod_label}, Ø{fw.rebar_diameter_mm:.1f} mm) w {rebar_channels_count} kanał(y) przed zalewaniem.",
            f"2. Slide the continuous reinforcement ({rod_label_en}, Ø{fw.rebar_diameter_mm:.1f} mm) into {rebar_channels_count} channel(s) before pouring.",
        ))

    reinf_dosage_str = (
        f" + {reinf_mass_g:.1f} g ({comp['effective_vol_pct']:.1f}% obj.) {reinf.name}"
        if reinf_mass_g > 0.05
        else ""
    )
    reinf_dosage_en = f" + {reinf_mass_g:.1f} g ({comp['effective_vol_pct']:.1f}% by vol.) {reinf_en}" if reinf_mass_g > 0.05 else ""
    steps.append(Both(
        f"3. Przygotuj wsad: {matrix_mass_g:.1f} g {fill.name}{reinf_dosage_str} "
        f"(objętość komory: {cavity_vol_cm3:.1f} ml). {fill.mix_note}",
        f"3. Prepare the mix: {matrix_mass_g:.1f} g {fill_en}{reinf_dosage_en} "
        f"(volume of the cavity: {cavity_vol_cm3:.1f} ml). {fill.mix_note_en}",
    ))
    if fill.family == "concrete":
        steps.append(Both(
            f"4. Wlewaj powoli przez lej Ø{eff_pour_port_mm:.0f} mm przy delikatnym wibrowaniu aż do pojawienia się zaprawy w {vents_count} odpowietrznikach.",
            f"4. Pour slowly through the Ø{eff_pour_port_mm:.0f} mm funnel with gentle vibration until the mix shows in the {vents_count} vents.",
        ))
    elif fill.family == "foam":
        steps.append(Both(
            f"4. Wstrzyknij szybko wymieszaną pianę PU przez port Ø{eff_pour_port_mm:.0f} mm — nadmiar wypłynie odpowietrznikami (Ø{eff_vent_hole_mm:.1f} mm).",
            f"4. Inject the quickly mixed PU foam through the Ø{eff_pour_port_mm:.0f} mm port; what is too much comes out of the vents (Ø{eff_vent_hole_mm:.1f} mm).",
        ))
    else:
        steps.append(Both(
            f"4. Zalewaj powoli cienkim strumieniem przez lej Ø{eff_pour_port_mm:.0f} mm, obserwując wypływ powietrza przez {vents_count} odpowietrzniki.",
            f"4. Pour slowly in a thin stream through the Ø{eff_pour_port_mm:.0f} mm funnel and watch the air leave through the {vents_count} vents.",
        ))

    if fw.mode == "removable_mold":
        steps.append(Both(f"5. Po utwardzeniu ({fill.cure_hours:.0f} h) rozłóż połówki formy i usuń nadlewki wlewowe.",
                          f"5. When it has cured ({fill.cure_hours:.0f} h), take the mould halves apart and cut off the sprues."))
    elif fw.mode == "modular_mold":
        steps.append(Both(f"5. Po utwardzeniu ({fill.cure_hours:.0f} h) zdejmij najpierw obejmę klinową i rozformuj sektory wg kroków demolding_sequence.json.",
                          f"5. When it has cured ({fill.cure_hours:.0f} h), take off the wedge collar first, then the sectors in the steps of demolding_sequence.json."))
    elif fw.mode == "peel_away":
        steps.append(Both(f"5. Po pełnym związaniu ({fill.cure_hours:.0f} h) rozłam skorupę wzdłuż bruzdy V-groove.",
                          f"5. When it has set fully ({fill.cure_hours:.0f} h), break the shell along the V-groove."))
    else:
        steps.append(Both(f"5. Pozostaw do pełnego utwardzenia ({fill.cure_hours:.0f} h) — skorupa tworzy zintegrowaną warstwę ochronną.",
                          f"5. Leave it to cure fully ({fill.cure_hours:.0f} h); the shell stays as a protective layer."))

    report: Dict[str, Any] = {
        "enabled": True,
        "mode": fw.mode,
        "fill_id": fill.id,
        "fill_name": fill.name,
        "fill_name_en": fill_en,
        "fill_family": fill.family,
        "reinforcement_id": reinf.id,
        "reinforcement_name": reinf.name,
        "reinforcement_name_en": reinf_en,
        "reinforcement_pct": comp["effective_vol_pct"],
        "composite": comp,
        "shell_material_name": shell_mat.name,
        "shell_volume_cm3": round(shell_vol_cm3, 2),
        "cavity_volume_cm3": round(cavity_vol_cm3, 2),
        "cavity_volume_ml": round(cavity_vol_cm3, 1),
        "shell_mass_g": round(shell_mass_g, 1),
        "matrix_mass_g": round(matrix_mass_g, 1),
        "reinforcement_mass_g": round(reinf_mass_g, 1),
        "fill_mass_g": round(fill_total_mass_g, 1),
        "total_mass_g": round(total_mass_g, 1),
        "shell_cost_pln": round(shell_cost, 2),
        "fill_cost_pln": round(matrix_cost, 2),
        "reinforcement_cost_pln": round(reinf_cost, 2),
        "total_cost_pln": round(total_cost, 2),
        "peak_pressure_kpa": peak_kpa,
        "effective_wall_mm": round(float(effective_wall_mm), 2),
        "recommended_wall_mm": rec_wall_mm,
        "wall_pressure_ok": wall_pressure_ok,
        "exotherm_c": fill.exotherm_c,
        "shell_hdt_c": shell_hdt_c,
        "thermal_ok": thermal_ok,
        "flowability_ok": flowability_ok,
        "effective_pour_port_mm": eff_pour_port_mm,
        "effective_vent_hole_mm": eff_vent_hole_mm,
        "ports_auto_adjusted": ports_auto_adjusted,
        "export_blocked_by_flowability": export_blocked_by_flowability,
        "pour_ports_count": int(pour_ports_count),
        "vents_count": int(vents_count),
        "rebar_channels_count": int(rebar_channels_count),
        "mold_parts_count": int(mold_parts_count),
        "mold_zip_available": bool(mold_zip_available),
        "warnings": warnings_list,
        "casting_steps": steps,
        "warnings_said": pairs(warnings_list),
        "casting_steps_said": pairs(steps),
    }
    if undercut_report is not None:
        report["undercut_report"] = undercut_report
    if extra_report_fields:
        report.update(extra_report_fields)
    return report

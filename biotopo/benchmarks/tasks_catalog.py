"""BioTop-Bench: katalog 25 zadań fizyczno-przestrzennych 3D (5 kategorii × 5).

Każde zadanie to deterministyczny, w pełni jawny zestaw warunków brzegowych (podpory, obciążenia, strefy zakazane
keep-out, materiał, ewentualna zmiana temperatury) oraz progi zaliczenia (`min_sf`, `max_mass_g`, `must_watertight`,
`min_wall_mm`, jedna część). Treść promptu PL/EN jest GENEROWANA z tych liczb (`prompt_pl`, `prompt_en`), więc tekst
nigdy nie rozjeżdża się z warunkami, które egzekwuje `evaluator.py`.

Układ współrzędnych zadań: początek w narożniku obrysu (0,0,0), osie X/Y/Z wzdłuż jego krawędzi, jednostki mm, N, K.
`BenchmarkTask.build_spec()` przesuwa je do układu BionicSpec (obrys wyśrodkowany w zerze) i zwraca poprawny
`models.BionicSpec` ze strefami zadania (`anchor` / `ground_contact` / `load` / `keep_out`), materiałem i
NEUTRALNYMI (domyślnymi) parametrami projektowymi — publiczne zadanie nie zawiera rozwiązania. Skalibrowane
rozwiązania referencyjne leżą osobno w `KNOWN_SOLUTIONS` (tylko do kalibracji i testów; nie trafiają do `to_dict()`
ani `catalog_json()`).

Moduł niczego nie losuje i nie korzysta z sieci.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from biotopo.models import BionicSpec

Vec3 = Tuple[float, float, float]

CATEGORIES: Tuple[str, ...] = (
    "brackets_mechanics",
    "bridges_interlocking",
    "thermal_climate",
    "dfam_print_3d",
    "bio_architecture_formwork",
)

CATEGORY_TITLES: Dict[str, Dict[str, str]] = {
    "brackets_mechanics": {"pl": "Wsporniki i mechanika", "en": "Brackets & mechanics"},
    "bridges_interlocking": {"pl": "Mosty i połączenia zazębione", "en": "Bridges & interlocking"},
    "thermal_climate": {"pl": "Termika i klimat", "en": "Thermal & climate"},
    "dfam_print_3d": {"pl": "Projektowanie pod druk 3D (DfAM)", "en": "Design for additive manufacturing"},
    "bio_architecture_formwork": {"pl": "Bioarchitektura i szalunki", "en": "Bio-architecture & formwork"},
}

#: Lista archetypów objętych flagą `known_engine_limitation` (pusta po poprawce SDF `6d1196e`: `bionic_architecture`
#: respektuje teraz podpory, obciążenia i keep-out oraz przechodzi BA-01/BA-02; `botanical_column` NIE jest na tej
#: liście: w `bionic_sdf.py` nie ma osobnej ścieżki, więc daje tę samą bryłę co `mechanical_bracket` i strefy respektuje).
ENGINE_LIMITED_ARCHETYPES: Tuple[str, ...] = ()

#: Tolerancja geometryczna współrzędnych względem obrysu [mm].
BBOX_TOL_MM = 1e-6
#: Pomiar grubości jest wokselowy: zaliczona jest grubość ≥ WALL_TOLERANCE·min_wall_mm (jak audyt ścianek silnika).
WALL_TOLERANCE = 0.78


@dataclass(frozen=True)
class BenchZone:
    """Pole podparcia albo obciążenia: prostopadłościan o środku `center` i półwymiarach `half` [mm]."""

    name: str
    kind: str  # "anchor" | "ground_contact" | "load"
    center: Vec3
    half: Vec3
    fixed_dofs: Optional[str] = None  # tylko podpory; None = 'xyz'
    force_n: Vec3 = (0.0, 0.0, 0.0)  # tylko obciążenia [N]

    def aabb(self) -> Tuple[Vec3, Vec3]:
        lo = tuple(float(c) - float(h) for c, h in zip(self.center, self.half))
        hi = tuple(float(c) + float(h) for c, h in zip(self.center, self.half))
        return lo, hi  # type: ignore[return-value]


@dataclass(frozen=True)
class KeepOut:
    """Strefa zakazana (bez materiału): prostopadłościan min..max [mm]."""

    name: str
    min_mm: Vec3
    max_mm: Vec3

    @property
    def volume_mm3(self) -> float:
        return float((self.max_mm[0] - self.min_mm[0]) * (self.max_mm[1] - self.min_mm[1]) * (self.max_mm[2] - self.min_mm[2]))


@dataclass(frozen=True)
class BenchmarkTask:
    id: str
    category: str
    title_pl: str
    title_en: str
    scenario_pl: str
    scenario_en: str
    bounding_box_mm: Vec3
    material: str
    supports: Tuple[BenchZone, ...]
    loads: Tuple[BenchZone, ...]
    keep_out: Tuple[KeepOut, ...]
    min_sf: float
    max_mass_g: float
    min_mass_g: float
    min_wall_mm: float
    envelope_tol_mm: float = 6.0  # dopuszczalne wystawanie bryły poza obrys [mm] (jawne w prompcie)
    design_scope: str = "conceptual"  # BionicParameters.design_scope: 'conceptual' | 'print_3d'
    must_watertight: bool = True
    temperature_delta_k: float = 0.0  # jednostajna zmiana temperatury ΔT [K] (final_check: ε0 = α·ΔT)
    difficulty: int = 1  # 1..3

    @property
    def wall_gate_mm(self) -> float:
        """Faktyczny próg pomiaru grubości (z tolerancją pomiaru wokselowego)."""
        return WALL_TOLERANCE * float(self.min_wall_mm)

    # ------------------------------------------------------------------ geometria / spec
    @property
    def bbox_center_shift(self) -> Vec3:
        return tuple(float(v) / 2.0 for v in self.bounding_box_mm)  # type: ignore[return-value]

    def to_spec_frame(self, p: Vec3) -> Vec3:
        s = self.bbox_center_shift
        return (float(p[0]) - s[0], float(p[1]) - s[1], float(p[2]) - s[2])

    def build_zones(self) -> List[Any]:
        """Strefy zadania jako `FunctionalZone` w układzie BionicSpec (obrys wyśrodkowany)."""
        from biotopo.models import FunctionalZone

        zones: List[Any] = []
        for z in self.supports:
            zones.append(FunctionalZone(
                name=z.name, role=z.kind, shape="box", center=self.to_spec_frame(z.center),
                radius=float(z.half[0]), hole_radius=float(z.half[1]), height=2.0 * float(z.half[2]),
                fixed_dofs=z.fixed_dofs,
            ))
        for z in self.loads:
            zones.append(FunctionalZone(
                name=z.name, role="load", shape="box", center=self.to_spec_frame(z.center),
                radius=float(z.half[0]), hole_radius=float(z.half[1]), height=2.0 * float(z.half[2]),
                force_vector=tuple(float(v) for v in z.force_n), add_solid_boss=False,
            ))
        for k in self.keep_out:
            ctr = tuple((a + b) / 2.0 for a, b in zip(k.min_mm, k.max_mm))
            half = tuple((b - a) / 2.0 for a, b in zip(k.min_mm, k.max_mm))
            zones.append(FunctionalZone(
                name=k.name, role="keep_out", shape="box", center=self.to_spec_frame(ctr),  # type: ignore[arg-type]
                radius=float(half[0]), hole_radius=float(half[1]), height=2.0 * float(half[2]),
            ))
        return zones

    def build_spec(self, seed: Optional[Dict[str, Any]] = None, *, mesh_quality: str = "draft") -> BionicSpec:
        """Poprawny `BionicSpec` zadania. Bez `seed` = neutralne, domyślne parametry projektowe (BEZ rozwiązania)."""
        from biotopo.models import BionicParameters, LoadSettings, OptimizerSettings

        sd = copy.deepcopy(seed if seed is not None else NEUTRAL_SEED)
        bionic_kw = dict(sd.get("bionic") or {})
        bionic_kw.update(design_scope=self.design_scope, mesh_quality=mesh_quality, hardware_profile="local_fast")
        opt_kw = dict(sd.get("optimizer") or {})
        loads = LoadSettings(temperature_uniform_k=float(self.temperature_delta_k), include_self_weight=True)
        return BionicSpec(
            project_name=f"BioTopBench_{self.id}",
            description=self.title_en,
            bounding_box_mm=tuple(float(v) for v in self.bounding_box_mm),
            zones=self.build_zones(),
            bionic=BionicParameters(**bionic_kw),
            material=self.material,
            print_material=self.material,
            loads=loads,
            optimizer=OptimizerSettings(**opt_kw),
        )

    # ------------------------------------------------------------------ prompty (generowane z liczb)
    @property
    def prompt_en(self) -> str:
        return _prompt(self, "en")

    @property
    def prompt_pl(self) -> str:
        return _prompt(self, "pl")

    def to_dict(self) -> Dict[str, Any]:
        """Serializacja JSON (stabilna kolejność pól) — do publikacji katalogu."""
        return {
            "id": self.id, "category": self.category, "difficulty": self.difficulty,
            "title_pl": self.title_pl, "title_en": self.title_en,
            "prompt_pl": self.prompt_pl, "prompt_en": self.prompt_en,
            "bounding_box_mm": list(self.bounding_box_mm), "material": self.material,
            "supports": [
                {"name": z.name, "kind": z.kind, "center_mm": list(z.center), "half_mm": list(z.half),
                 "fixed_dofs": z.fixed_dofs or "xyz"} for z in self.supports
            ],
            "loads": [
                {"name": z.name, "center_mm": list(z.center), "half_mm": list(z.half), "force_n": list(z.force_n)}
                for z in self.loads
            ],
            "keep_out": [{"name": k.name, "min_mm": list(k.min_mm), "max_mm": list(k.max_mm)} for k in self.keep_out],
            "temperature_delta_k": self.temperature_delta_k,
            "min_sf": self.min_sf, "max_mass_g": self.max_mass_g, "min_mass_g": self.min_mass_g,
            "min_wall_mm": self.min_wall_mm, "wall_gate_mm": round(self.wall_gate_mm, 3),
            "envelope_tol_mm": self.envelope_tol_mm, "must_watertight": self.must_watertight,
            "design_scope": self.design_scope,
            # false: żadne publiczne zadanie nie narzuca archetypu z ENGINE_LIMITED_ARCHETYPES
            "known_engine_limitation": False,
            "engine_limited_archetypes": list(ENGINE_LIMITED_ARCHETYPES),
        }


# ====================================================================================== prompty
def _v(p: Vec3) -> str:
    return "(" + ", ".join(f"{float(x):g}" for x in p) + ")"


def _dofs_text(dofs: Optional[str], lang: str) -> str:
    d = dofs or "xyz"
    if d == "xyz":
        return "pełne utwierdzenie" if lang == "pl" else "fully fixed"
    return (f"blokada osi {d.upper()}" if lang == "pl" else f"constrained axes {d.upper()}")


def _prompt(t: BenchmarkTask, lang: str) -> str:
    pl = lang == "pl"
    bx = "×".join(f"{v:g}" for v in t.bounding_box_mm)
    lines: List[str] = []
    lines.append(t.scenario_pl if pl else t.scenario_en)
    lines.append(
        (f"Obrys projektowy: {bx} mm; układ współrzędnych o początku w narożniku obrysu (osie X, Y, Z wzdłuż krawędzi), "
         f"wszystkie współrzędne w mm. Materiał: {t.material}.")
        if pl else
        (f"Design envelope: {bx} mm; coordinate origin at the envelope corner (X, Y, Z along its edges), "
         f"all coordinates in mm. Material: {t.material}.")
    )
    for z in t.supports:
        kind = ("podpora na gruncie" if z.kind == "ground_contact" else "podpora") if pl else (
            "ground support" if z.kind == "ground_contact" else "support")
        lines.append(
            (f"- {kind} „{z.name}” ({_dofs_text(z.fixed_dofs, lang)}): pole o środku {_v(z.center)} i półwymiarach {_v(z.half)}.")
            if pl else
            (f"- {kind} \"{z.name}\" ({_dofs_text(z.fixed_dofs, lang)}): pad centred at {_v(z.center)}, half-sizes {_v(z.half)}.")
        )
    for z in t.loads:
        lines.append(
            (f"- obciążenie „{z.name}”: siła {_v(z.force_n)} N na polu o środku {_v(z.center)} i półwymiarach {_v(z.half)}.")
            if pl else
            (f"- load \"{z.name}\": force {_v(z.force_n)} N on a pad centred at {_v(z.center)}, half-sizes {_v(z.half)}.")
        )
    for k in t.keep_out:
        lines.append(
            (f"- strefa zakazana „{k.name}” (zero materiału): od {_v(k.min_mm)} do {_v(k.max_mm)}.")
            if pl else
            (f"- keep-out \"{k.name}\" (no material allowed): from {_v(k.min_mm)} to {_v(k.max_mm)}.")
        )
    if abs(t.temperature_delta_k) > 0.0:
        lines.append(
            (f"- temperatura: cała bryła zmienia temperaturę równomiernie o ΔT = {t.temperature_delta_k:+g} K "
             f"(odkształcenie początkowe ε0 = α·ΔT; podpory krępują rozszerzanie).")
            if pl else
            (f"- temperature: the whole body changes uniformly by ΔT = {t.temperature_delta_k:+g} K "
             f"(initial strain ε0 = α·ΔT; the supports restrain the expansion).")
        )
    lines.append(
        (f"Kryteria zaliczenia: SF_p98 (dopuszczalne / p98 naprężeń von Mises na końcowej bryle) "
         f"≥ {t.min_sf:g} i SF_max_excl ≥ 1 poza strefami podpór i obciążeń; masa ≤ {t.max_mass_g:g} g (i ≥ {t.min_mass_g:g} g); "
         + ("bryła szczelna (watertight), " if t.must_watertight else "")
         + f"jedna spójna część; najcieńszy element ≥ {t.wall_gate_mm:.2f} mm (pomiar wokselowy; nominalnie {t.min_wall_mm:g} mm); "
         f"brak materiału w strefach zakazanych; bryła w obrysie z tolerancją {t.envelope_tol_mm:g} mm; "
         f"każda podpora i pole obciążenia musi być przecięte przez bryłę; zakres projektowania: {t.design_scope}. "
         "Warunki brzegowe są narzucane przez ewaluator — oddajesz tylko parametry projektu.")
        if pl else
        (f"Pass criteria: SF_p98 (allowable / p98 von Mises on the final body) ≥ {t.min_sf:g} "
         f"and SF_max_excl ≥ 1 away from supports and loads; mass ≤ {t.max_mass_g:g} g (and ≥ {t.min_mass_g:g} g); "
         + ("watertight mesh, " if t.must_watertight else "")
         + f"one connected part; thinnest member ≥ {t.wall_gate_mm:.2f} mm (voxel measurement; nominal {t.min_wall_mm:g} mm); "
         f"no material inside keep-out zones; body within the envelope with a {t.envelope_tol_mm:g} mm tolerance; "
         f"every support and load pad must be intersected by the body; design scope: {t.design_scope}. "
         "The boundary conditions are enforced by the evaluator — you submit design parameters only.")
    )
    lines.append(
        ("Rozróżnienie wytrzymałości: porażka global, gdy SF_p98 jest poniżej progu; porażka local_hotspot, "
         "gdy SF_p98 jest spełnione, ale SF_max_excl < 1 (lokalne uplastycznienie albo artefakt siatki).")
        if pl else
        ("Strength classes: failure global when SF_p98 is below the threshold; failure local_hotspot when SF_p98 "
         "passes but SF_max_excl < 1 (local yielding or a mesh artefact).")
    )
    if ENGINE_LIMITED_ARCHETYPES:
        limited = ", ".join(ENGINE_LIMITED_ARCHETYPES)
        lines.append(
            (f"Uwaga silnika: archetyp {limited} ma status known_engine_limitation "
             "(nie respektuje podpór, obciążeń ani keep-out). Nie używaj go. "
             "botanical_column nie ma tej flagi: dziś idzie ścieżką wspornika mechanicznego i strefy respektuje.")
            if pl else
            (f"Engine note: archetype {limited} is flagged known_engine_limitation "
             "(it does not honour supports, loads or keep-outs). Do not use it. "
             "botanical_column is not flagged: it currently follows the mechanical-bracket path and does honour zones.")
        )
    return "\n".join(lines)


# ====================================================================================== katalog
#: Neutralne parametry projektowe publicznego zadania: wszystkie domyślne wartości `BionicParameters` / `OptimizerSettings`.
NEUTRAL_SEED: Dict[str, Any] = {"bionic": {}, "optimizer": {}}

_SEED_SIMP: Dict[str, Any] = {
    "bionic": {
        "archetype": "mechanical_bracket", "construction_mode": "solid_shell", "bio_pattern": "solid",
        "volume_fraction": 0.30, "simp_iterations": 8, "smoothing_iterations": 2,
    },
    "optimizer": {"method": "simp", "max_iterations": 12},
}


def _seed(**bionic: Any) -> Dict[str, Any]:
    s = copy.deepcopy(_SEED_SIMP)
    s["bionic"].update(bionic)
    return s


def _wall(name: str, x: float, y: float, z: float, hx: float, hy: float, hz: float, dofs: Optional[str] = None,
          kind: str = "anchor") -> BenchZone:
    return BenchZone(name=name, kind=kind, center=(x, y, z), half=(hx, hy, hz), fixed_dofs=dofs)


#: Generator konstrukcji dokłada wokół pola obciążenia pogrubienie (~8 mm nad środkiem pola, proporcjonalne do jego
#: półszerokości X); pola obciążeń mają więc małą półszerokość X, żeby bryła referencyjna mieściła się w obrysie.
MAX_LOAD_PAD_HALF_X_MM = 5.0


def _load(name: str, x: float, y: float, z: float, hx: float, hy: float, hz: float, f: Vec3) -> BenchZone:
    hx = min(float(hx), MAX_LOAD_PAD_HALF_X_MM)
    return BenchZone(name=name, kind="load", center=(x, y, z), half=(hx, hy, hz), force_n=f)


#: Dopuszczalne wystawanie poza obrys [mm] (jawne w prompcie): generator dokłada kołnierze przy podporach i zgrubienia
#: wokół obciążeń; wartości = zmierzone wystawanie znanego rozwiązania zaokrąglone w górę + 1 mm (min. 6 mm).
_ENV_TOL: Dict[str, float] = {
    "BM-04": 14.0, "BI-01": 7.0, "BI-02": 8.0, "BI-03": 14.0, "BI-04": 7.0, "BM-03": 10.0, "TC-02": 8.0, "TC-03": 7.0,
    "TC-04": 11.0, "DF-02": 7.0, "DF-03": 7.0, "DF-04": 7.0, "BA-03": 15.0, "BA-04": 13.0, "BA-05": 10.0,
}


def _t(**kw: Any) -> BenchmarkTask:
    kw.setdefault("envelope_tol_mm", _ENV_TOL.get(kw["id"], 6.0))
    return BenchmarkTask(**kw)


TASKS: Tuple[BenchmarkTask, ...] = (
    # ------------------------------------------------------------------ brackets_mechanics
    _t(id="BM-01", category="brackets_mechanics", difficulty=1,
       title_pl="Wspornik półki ściennej", title_en="Wall shelf bracket",
       scenario_pl="Zaprojektuj wspornik półki z PLA mocowany do ściany dwiema łapami; pod półką ma zostać wolna wnęka.",
       scenario_en="Design a PLA shelf bracket fixed to a wall by two feet; a free recess must remain under the shelf.",
       bounding_box_mm=(120.0, 40.0, 90.0), material="pla",
       supports=(_wall("sciana_gora", 1.5, 20, 76, 1.5, 16, 9), _wall("sciana_dol", 1.5, 20, 14, 1.5, 16, 9)),
       loads=(_load("polka", 108, 20, 87, 8, 14, 3, (0, 0, -300)),),
       keep_out=(KeepOut("wneka", (62, 0, 0), (120, 40, 28)),),
       min_sf=2.0, max_mass_g=85.0, min_mass_g=4.0, min_wall_mm=1.2),
    _t(id="BM-02", category="brackets_mechanics", difficulty=2,
       title_pl="Ramię wspornikowe z kanałem na kabel", title_en="Cantilever arm with cable channel",
       scenario_pl="Ramię z PETG utwierdzone jednym końcem, z pionową i boczną siłą na końcu; w środku kanał na kabel.",
       scenario_en="A PETG arm fixed at one end, loaded vertically and laterally at the tip, with a cable channel in the middle.",
       bounding_box_mm=(200.0, 36.0, 48.0), material="petg",
       supports=(_wall("utwierdzenie", 2, 18, 24, 2, 18, 24),),
       loads=(_load("koniec", 194, 18, 38, 5, 14, 3, (0, -10, -40)),),
       keep_out=(KeepOut("kanal_kabla", (50, 12, 14), (150, 24, 34)),),
       min_sf=2.0, max_mass_g=130.0, min_mass_g=5.0, min_wall_mm=1.2),
    _t(id="BM-03", category="brackets_mechanics", difficulty=2,
       title_pl="Stalowy widelec zawieszenia", title_en="Steel clevis hanger",
       scenario_pl="Stalowy (316L, DMLS) widelec przykręcony do podłoża dwiema stopami; ciąg ukośny w górę przez sworzeń na szczycie.",
       scenario_en="A 316L (DMLS) steel clevis bolted to the base by two feet, loaded by an oblique upward pull through a top pin.",
       bounding_box_mm=(90.0, 60.0, 50.0), material="ss316l",
       supports=(_wall("stopa_lewa", 20, 30, 1.5, 10, 26, 1.5), _wall("stopa_prawa", 70, 30, 1.5, 10, 26, 1.5)),
       loads=(_load("sworzen", 45, 30, 40, 10, 22, 3, (12000, 0, 40000)),),
       keep_out=(KeepOut("jezyk_wspolpracujacy", (30, 0, 18), (60, 60, 30)),),
       min_sf=2.0, max_mass_g=620.0, min_mass_g=30.0, min_wall_mm=1.0),
    _t(id="BM-04", category="brackets_mechanics", difficulty=3,
       title_pl="Żelbetowy wspornik słupa (korbel)", title_en="Reinforced-concrete column corbel",
       scenario_pl="Wspornik (korbel) przy słupie z żelbetu, niosący belkę; pod półką ma zostać prześwit na kanał.",
       scenario_en="A reinforced-concrete column corbel carrying a beam; a clearance for a duct must remain under the shelf.",
       bounding_box_mm=(300.0, 200.0, 300.0), material="reinforced_concrete",
       supports=(_wall("slup", 2, 100, 150, 2, 70, 100),),
       loads=(_load("belka", 230, 100, 288, 40, 70, 3, (0, 0, -35000)),),
       keep_out=(KeepOut("kanal", (120, 0, 0), (300, 200, 120)),),
       min_sf=2.0, max_mass_g=16000.0, min_mass_g=700.0, min_wall_mm=3.0),
    _t(id="BM-05", category="brackets_mechanics", difficulty=3,
       title_pl="Uchwyt kamery z prześwitem na obiektyw", title_en="Camera bracket with lens clearance",
       scenario_pl="Lekki uchwyt z PA12-CF przykręcony z tyłu dwiema śrubami, niosący kamerę na górze nad obiektywem.",
       scenario_en="A light PA12-CF bracket screwed on at the back with two screws, carrying a camera on top above the lens.",
       bounding_box_mm=(90.0, 70.0, 70.0), material="pa_cf",
       supports=(_wall("sruba_lewa", 1.5, 18, 35, 1.5, 6, 6), _wall("sruba_prawa", 1.5, 52, 35, 1.5, 6, 6)),
       loads=(_load("kamera", 80, 35, 67, 8, 14, 3, (0, 8, -60)),),
       keep_out=(KeepOut("obiektyw", (36, 12, 0), (90, 58, 38)),),
       min_sf=2.0, max_mass_g=60.0, min_mass_g=2.0, min_wall_mm=1.0),
    # ------------------------------------------------------------------ bridges_interlocking
    _t(id="BI-01", category="bridges_interlocking", difficulty=1,
       title_pl="Łuk ze zwornikiem", title_en="Keystone arch",
       scenario_pl="Pojedynczy łuk z PLA na dwóch przyczółkach z jedną siłą na zworniku; pod łukiem swobodny przejazd.",
       scenario_en="A single PLA arch on two abutments with one force on the keystone; free passage under the arch.",
       bounding_box_mm=(200.0, 40.0, 70.0), material="pla",
       supports=(_wall("przyczolek_lewy", 12, 20, 1.5, 12, 20, 1.5, kind="ground_contact"),
                 _wall("przyczolek_prawy", 188, 20, 1.5, 12, 20, 1.5, kind="ground_contact")),
       loads=(_load("zwornik", 100, 20, 67, 20, 16, 3, (0, 0, -250)),),
       keep_out=(KeepOut("przejazd", (30, 0, 0), (170, 40, 38)),),
       min_sf=2.0, max_mass_g=118.0, min_mass_g=6.0, min_wall_mm=1.2),
    _t(id="BI-02", category="bridges_interlocking", difficulty=2,
       title_pl="Kładka dwuobciążeniowa", title_en="Two-load footbridge",
       scenario_pl="Kładka z PETG swobodnie podparta na dwóch stopach, z dwoma punktami obciążenia na pomoście; pod kładką prześwit.",
       scenario_en="A PETG footbridge simply resting on two feet with two load points on the deck; clear space under the bridge.",
       bounding_box_mm=(240.0, 40.0, 50.0), material="petg",
       supports=(_wall("stopa_lewa", 14, 20, 1.5, 14, 18, 1.5, kind="ground_contact"),
                 _wall("stopa_prawa", 226, 20, 1.5, 14, 18, 1.5, kind="ground_contact")),
       loads=(_load("pomost_a", 80, 20, 47, 10, 16, 3, (0, 0, -1000)), _load("pomost_b", 160, 20, 47, 10, 16, 3, (0, 0, -1000))),
       keep_out=(KeepOut("przeswit", (36, 0, 0), (204, 40, 18)),),
       min_sf=2.4, max_mass_g=180.0, min_mass_g=7.0, min_wall_mm=1.2),
    _t(id="BI-03", category="bridges_interlocking", difficulty=2,
       title_pl="Żelbetowy łuk klinowy", title_en="Reinforced-concrete wedge arch",
       scenario_pl="Łuk z żelbetu z klińcami składany na dwóch przyczółkach, obciążony siłą w kluczu; pod łukiem otwór przejazdowy.",
       scenario_en="A reinforced-concrete wedge arch on two abutments loaded at the crown; a passage opening under the arch.",
       bounding_box_mm=(400.0, 100.0, 150.0), material="reinforced_concrete",
       supports=(_wall("przyczolek_lewy", 30, 50, 3, 30, 46, 3, kind="ground_contact"),
                 _wall("przyczolek_prawy", 370, 50, 3, 30, 46, 3, kind="ground_contact")),
       loads=(_load("klucz", 200, 50, 147, 30, 40, 3, (0, 0, -20000)),),
       keep_out=(KeepOut("otwor", (80, 0, 0), (320, 100, 70)),),
       min_sf=1.5, max_mass_g=6500.0, min_mass_g=800.0, min_wall_mm=8.0),
    _t(id="BI-04", category="bridges_interlocking", difficulty=3,
       title_pl="Aluminiowa kratownica z łożyskiem przesuwnym", title_en="Aluminium truss with a sliding bearing",
       scenario_pl="Kratownicowy przęsło z AlSi10Mg: lewy koniec utwierdzony, prawy na łożysku przesuwnym (blokada Y i Z); siła na górze.",
       scenario_en="An AlSi10Mg truss span: left end fixed, right end on a sliding bearing (Y and Z locked); load on top.",
       bounding_box_mm=(240.0, 40.0, 60.0), material="alsi10mg",
       supports=(_wall("lozysko_stale", 3, 20, 14, 3, 18, 12), _wall("lozysko_przesuwne", 237, 20, 14, 3, 18, 12, dofs="yz")),
       loads=(_load("obciazenie", 120, 20, 57, 15, 16, 3, (0, 0, -3000)),),
       keep_out=(KeepOut("kanal_serwisowy", (90, 0, 0), (150, 40, 16)),),
       min_sf=2.0, max_mass_g=450.0, min_mass_g=13.0, min_wall_mm=1.0),
    _t(id="BI-05", category="bridges_interlocking", difficulty=1,
       title_pl="Wspornik z gniazdem zamka klinowego", title_en="Cantilever with a wedge-lock slot",
       scenario_pl="Wspornik z PLA wychodzący ze ściany, bez podparcia końca; w dolnej półce gniazdo na klin zamka.",
       scenario_en="A PLA cantilever from a wall, tip unsupported; a slot for a lock wedge in the lower flange.",
       bounding_box_mm=(160.0, 36.0, 40.0), material="pla",
       supports=(_wall("sciana", 2, 18, 20, 2, 18, 20),),
       loads=(_load("koniec", 154, 18, 30, 6, 14, 3, (0, 0, -60)),),
       keep_out=(KeepOut("gniazdo_klina", (60, 0, 0), (100, 36, 14)),),
       min_sf=2.0, max_mass_g=125.0, min_mass_g=4.0, min_wall_mm=1.2),
    # ------------------------------------------------------------------ thermal_climate
    _t(id="TC-01", category="thermal_climate", difficulty=1,
       title_pl="Belka krępowana cieplnie (PLA)", title_en="Thermally restrained beam (PLA)",
       scenario_pl="Belka z PLA utwierdzona na obu końcach nagrzewa się; dodatkowo siła w środku. Podatność kształtu zmniejsza naprężenia cieplne.",
       scenario_en="A PLA beam fixed at both ends heats up; there is also a central force. Shape compliance reduces the thermal stress.",
       bounding_box_mm=(120.0, 30.0, 40.0), material="pla", temperature_delta_k=25.0,
       supports=(_wall("lewa", 2, 15, 20, 2, 15, 20), _wall("prawa", 118, 15, 20, 2, 15, 20)),
       loads=(_load("srodek", 60, 15, 37, 8, 12, 3, (0, 0, -150)),),
       keep_out=(KeepOut("kanal_chlodzacy", (35, 8, 0), (85, 22, 14)),),
       min_sf=2.0, max_mass_g=65.0, min_mass_g=3.0, min_wall_mm=1.2),
    _t(id="TC-02", category="thermal_climate", difficulty=2,
       title_pl="Panel osłony słonecznej (PETG)", title_en="Sun-shield panel (PETG)",
       scenario_pl="Płaski panel z PETG zamocowany na lewej krawędzi, nagrzewany słońcem; boczny wiatr i ciężar na prawej krawędzi.",
       scenario_en="A flat PETG panel fixed at its left edge, heated by the sun; side wind and weight at the right edge.",
       bounding_box_mm=(180.0, 120.0, 30.0), material="petg", temperature_delta_k=30.0,
       supports=(_wall("slup_a", 4, 14, 15, 4, 8, 15), _wall("slup_b", 4, 106, 15, 4, 8, 15),
                 _wall("slup_c", 176, 60, 15, 4, 8, 15, dofs="yz")),
       loads=(_load("wiatr_i_ciezar", 150, 60, 27, 10, 14, 3, (40, 0, -60)),),
       keep_out=(KeepOut("wnek_srodek", (60, 40, 0), (110, 80, 12)),),
       min_sf=1.8, max_mass_g=200.0, min_mass_g=10.0, min_wall_mm=1.2),
    _t(id="TC-03", category="thermal_climate", difficulty=3,
       title_pl="Żebro osłony cieplnej (316L)", title_en="Heat-shield rib (316L)",
       scenario_pl="Stalowe żebro (316L) sztywno zamocowane na obu końcach i silnie nagrzane; pełne krępowanie zużywa większość wytrzymałości — potrzebna podatność kształtu.",
       scenario_en="A 316L steel rib rigidly fixed at both ends and strongly heated; full restraint uses up most of the strength, so shape compliance is needed.",
       bounding_box_mm=(180.0, 60.0, 60.0), material="ss316l", temperature_delta_k=40.0,
       supports=(_wall("lewy", 3, 30, 30, 3, 26, 26), _wall("prawy", 177, 30, 30, 3, 26, 26)),
       loads=(_load("srodek", 90, 30, 57, 10, 20, 3, (0, 0, -3000)),),
       keep_out=(KeepOut("przeswit", (60, 0, 0), (120, 60, 22)),),
       min_sf=1.5, max_mass_g=1300.0, min_mass_g=50.0, min_wall_mm=1.0),
    _t(id="TC-04", category="thermal_climate", difficulty=3,
       title_pl="Betonowy ekran zacieniający", title_en="Concrete shading screen",
       scenario_pl="Ekran z żelbetu na dwóch stopach, ΔT = +30 K od słońca i boczne parcie wiatru na górze; w ekranie okno.",
       scenario_en="A reinforced-concrete screen on two feet, ΔT = +30 K from the sun and lateral wind force at the top; a window in the screen.",
       bounding_box_mm=(300.0, 60.0, 240.0), material="reinforced_concrete", temperature_delta_k=30.0,
       supports=(_wall("stopa_a", 40, 30, 3, 36, 26, 3, kind="ground_contact"), _wall("stopa_b", 260, 30, 3, 36, 26, 3, kind="ground_contact")),
       loads=(_load("wiatr", 150, 30, 237, 40, 24, 3, (3000, 0, -600)),),
       keep_out=(KeepOut("okno", (100, 0, 70), (200, 60, 190)),),
       min_sf=1.5, max_mass_g=6500.0, min_mass_g=450.0, min_wall_mm=8.0),
    _t(id="TC-05", category="thermal_climate", difficulty=2,
       title_pl="Pokrywa obudowy z żebrami chłodzącymi", title_en="Enclosure cover with cooling ribs",
       scenario_pl="Pokrywa z PA12-CF przykręcona czterema śrubami w narożnikach, nagrzewana od elektroniki; pod nią wnęka na układy.",
       scenario_en="A PA12-CF cover screwed on at four corners, heated by the electronics; a cavity for the circuits underneath.",
       bounding_box_mm=(140.0, 100.0, 40.0), material="pa_cf", temperature_delta_k=25.0,
       supports=(_wall("sruba_1", 8, 8, 20, 8, 8, 20), _wall("sruba_2", 132, 8, 20, 8, 8, 20),
                 _wall("sruba_3", 8, 92, 20, 8, 8, 20), _wall("sruba_4", 132, 92, 20, 8, 8, 20)),
       loads=(_load("nacisk", 70, 50, 30, 10, 10, 3, (0, 0, -80)),),
       keep_out=(KeepOut("wneka", (20, 16, 0), (120, 84, 24)),),
       min_sf=2.0, max_mass_g=130.0, min_mass_g=9.0, min_wall_mm=1.0),
    # ------------------------------------------------------------------ dfam_print_3d
    _t(id="DF-01", category="dfam_print_3d", difficulty=2,
       title_pl="Hak podblatowy", title_en="Under-desk hook",
       scenario_pl="Hak z PLA przykręcony od spodu blatu dwiema śrubami; gardziel haka musi zostać wolna, cały element drukowany bez podpór.",
       scenario_en="A PLA hook screwed under a desk with two screws; the hook throat must stay free and the part is printed without supports.",
       bounding_box_mm=(80.0, 40.0, 100.0), material="pla", design_scope="print_3d",
       supports=(_wall("sruba_a", 12, 10, 98.5, 6, 6, 1.5), _wall("sruba_b", 12, 30, 98.5, 6, 6, 1.5)),
       loads=(_load("ladunek", 68, 20, 28.5, 8, 14, 1.5, (0, 0, -100)),),
       keep_out=(KeepOut("gardziel", (26, 0, 32), (80, 40, 100)),),
       min_sf=2.0, max_mass_g=70.0, min_mass_g=3.0, min_wall_mm=1.2),
    _t(id="DF-02", category="dfam_print_3d", difficulty=2,
       title_pl="Narożnik dwuścienny z oknem na przewód", title_en="Two-wall corner bracket with a cable window",
       scenario_pl="Narożnik z PETG mocowany do dwóch prostopadłych ścian po dwie śruby, z oknem na przewód pod obciążonym wieszakiem.",
       scenario_en="A PETG corner bracket fixed to two perpendicular walls with two screws each, with a cable window under the loaded hanger.",
       bounding_box_mm=(100.0, 100.0, 70.0), material="petg", design_scope="print_3d",
       supports=(_wall("sciana_x_a", 1.5, 30, 35, 1.5, 6, 8), _wall("sciana_x_b", 1.5, 70, 35, 1.5, 6, 8),
                 _wall("sciana_y_a", 30, 1.5, 35, 6, 1.5, 8), _wall("sciana_y_b", 70, 1.5, 35, 6, 1.5, 8)),
       loads=(_load("wieszak", 88, 88, 58, 8, 8, 3, (0, 0, -150)),),
       keep_out=(KeepOut("okno_przewodu", (40, 40, 0), (70, 70, 28)),),
       min_sf=2.0, max_mass_g=175.0, min_mass_g=5.0, min_wall_mm=1.2),
    _t(id="DF-03", category="dfam_print_3d", difficulty=3,
       title_pl="Wysięgnik ramowy z oknem serwisowym", title_en="Jib with a service window",
       scenario_pl="Wysięgnik z PLA wychodzący ze ściany, z oknem serwisowym w środku; ramy wokół okna mają być drukowalne bez podpór.",
       scenario_en="A PLA jib from a wall with a service window in the middle; the frame around the window must print without supports.",
       bounding_box_mm=(220.0, 60.0, 80.0), material="pla", design_scope="print_3d",
       supports=(_wall("sciana_a", 2, 30, 62, 2, 24, 14), _wall("sciana_b", 2, 30, 18, 2, 24, 14)),
       loads=(_load("koniec", 212, 30, 70, 6, 20, 3, (0, 0, -70)),),
       keep_out=(KeepOut("okno_serwisowe", (80, 16, 16), (150, 44, 64)),),
       min_sf=1.5, max_mass_g=125.0, min_mass_g=8.0, min_wall_mm=1.2),
    _t(id="DF-04", category="dfam_print_3d", difficulty=2,
       title_pl="Cienkościenna obejma rury (żywica)", title_en="Thin-wall pipe clamp (resin)",
       scenario_pl="Obejma z żywicy Tough (SLA) przykręcona do podłoża, z kwadratowym otworem na rurę i boczną siłą od rury; cienkie ścianki dozwolone do 0,6 mm.",
       scenario_en="A Tough-resin (SLA) clamp bolted to the base with a square bore for a pipe and a lateral force from the pipe; walls down to 0.6 mm are allowed.",
       bounding_box_mm=(70.0, 50.0, 60.0), material="resin_tough", design_scope="print_3d",
       supports=(_wall("stopa_a", 10, 25, 1.5, 8, 20, 1.5), _wall("stopa_b", 60, 25, 1.5, 8, 20, 1.5)),
       loads=(_load("rura", 62, 25, 50, 6, 20, 6, (-60, 0, -40)),),
       keep_out=(KeepOut("otwor_na_rure", (20, 12, 12), (50, 38, 60)),),
       min_sf=2.0, max_mass_g=50.0, min_mass_g=2.0, min_wall_mm=0.6),
    _t(id="DF-05", category="dfam_print_3d", difficulty=1,
       title_pl="Ramię uchwytu szpuli (ASA)", title_en="Spool holder arm (ASA)",
       scenario_pl="Ramię z ASA wychodzące ze ściany, niosące szpulę na końcu; od dołu wolny prześwit pod ramieniem.",
       scenario_en="An ASA arm from a wall carrying a spool at its end; free clearance under the arm.",
       bounding_box_mm=(160.0, 30.0, 60.0), material="asa", design_scope="print_3d",
       supports=(_wall("sciana", 2, 15, 30, 2, 13, 26),),
       loads=(_load("szpula", 150, 15, 50, 8, 12, 3, (0, 0, -45)),),
       keep_out=(KeepOut("przeswit", (50, 0, 0), (160, 30, 18)),),
       min_sf=2.0, max_mass_g=92.0, min_mass_g=4.0, min_wall_mm=1.2),
    # ------------------------------------------------------------------ bio_architecture_formwork
    _t(id="BA-01", category="bio_architecture_formwork", difficulty=2,
       title_pl="Kopuła osłonowa z portalem", title_en="Shelter dome with a portal",
       scenario_pl="Płytka kopuła z PETG oparta na czterech narożnikach, z siłą na szczycie; w jednym boku portal wejściowy.",
       scenario_en="A shallow PETG dome resting on its four corners with a force at the crown; an entrance portal in one side.",
       bounding_box_mm=(300.0, 300.0, 110.0), material="petg", design_scope="conceptual",
       supports=(_wall("naroznik_1", 15, 15, 2, 15, 15, 2, kind="ground_contact"), _wall("naroznik_2", 285, 15, 2, 15, 15, 2, kind="ground_contact"),
                 _wall("naroznik_3", 15, 285, 2, 15, 15, 2, kind="ground_contact"), _wall("naroznik_4", 285, 285, 2, 15, 15, 2, kind="ground_contact")),
       loads=(_load("szczyt", 150, 150, 98, 25, 25, 2, (0, 0, -3000)),),
       keep_out=(KeepOut("portal", (100, 0, 0), (200, 60, 70)),),
       min_sf=2.0, max_mass_g=2400.0, min_mass_g=30.0, min_wall_mm=1.2),
    _t(id="BA-02", category="bio_architecture_formwork", difficulty=2,
       title_pl="Słup rozgałęziony z przejściem u podstawy", title_en="Branching column with a base passage",
       scenario_pl="Słup z PLA o topologii drzewa: cztery stopy na gruncie, siła pionowa i pozioma na głowicy; u podstawy przejście.",
       scenario_en="A PLA tree-like column: four feet on the ground, vertical and horizontal force at the capital; a passage at the base.",
       bounding_box_mm=(160.0, 160.0, 260.0), material="pla",
       supports=(_wall("stopa_1", 14, 14, 2, 14, 14, 2, kind="ground_contact"), _wall("stopa_2", 146, 14, 2, 14, 14, 2, kind="ground_contact"),
                 _wall("stopa_3", 14, 146, 2, 14, 14, 2, kind="ground_contact"), _wall("stopa_4", 146, 146, 2, 14, 14, 2, kind="ground_contact")),
       loads=(_load("glowica", 80, 80, 246, 25, 25, 3, (800, 0, -6000)),),
       keep_out=(KeepOut("przejscie", (50, 0, 0), (110, 160, 70)),),
       min_sf=2.0, max_mass_g=1800.0, min_mass_g=20.0, min_wall_mm=1.2),
    _t(id="BA-03", category="bio_architecture_formwork", difficulty=2,
       title_pl="Stalowy rygiel szalunku z otworem na ściąg", title_en="Steel formwork waler with a tie hole",
       scenario_pl="Rygiel szalunkowy z aluminium (AlSi10Mg) zamocowany na obu końcach, obciążony parciem mieszanki w dwóch miejscach; w środku otwór na ściąg.",
       scenario_en="An AlSi10Mg formwork waler fixed at both ends, loaded by fresh-mix pressure at two places; a tie hole in the middle.",
       bounding_box_mm=(400.0, 60.0, 160.0), material="alsi10mg",
       supports=(_wall("lewy_gora", 3, 30, 130, 3, 26, 20), _wall("lewy_dol", 3, 30, 30, 3, 26, 20),
                 _wall("prawy_gora", 397, 30, 130, 3, 26, 20), _wall("prawy_dol", 397, 30, 30, 3, 26, 20)),
       loads=(_load("parcie_a", 110, 57, 80, 20, 3, 30, (0, -2500, 0)), _load("parcie_b", 290, 57, 80, 20, 3, 30, (0, -2500, 0))),
       keep_out=(KeepOut("otwor_na_sciag", (180, 0, 60), (220, 60, 100)),),
       min_sf=2.0, max_mass_g=3000.0, min_mass_g=55.0, min_wall_mm=1.0),
    _t(id="BA-04", category="bio_architecture_formwork", difficulty=3,
       title_pl="Betonowa łupina kolebkowa", title_en="Concrete barrel vault",
       scenario_pl="Łupina kolebkowa z żelbetu na dwóch wezgłowiach, z dwiema siłami użytkowymi na grzbiecie; pod łupiną prześwit.",
       scenario_en="A reinforced-concrete barrel vault on two springings with two service forces on its crown; clearance beneath.",
       bounding_box_mm=(400.0, 200.0, 120.0), material="reinforced_concrete",
       supports=(_wall("wezglowie_lewe", 20, 100, 3, 20, 96, 3, kind="ground_contact"), _wall("wezglowie_prawe", 380, 100, 3, 20, 96, 3, kind="ground_contact")),
       loads=(_load("uzytkowe_a", 140, 100, 108, 30, 60, 3, (0, 0, -8000)), _load("uzytkowe_b", 260, 100, 108, 30, 60, 3, (0, 0, -5000))),
       keep_out=(KeepOut("przeswit", (60, 0, 0), (340, 200, 62)),),
       min_sf=1.5, max_mass_g=8800.0, min_mass_g=700.0, min_wall_mm=8.0),
    _t(id="BA-05", category="bio_architecture_formwork", difficulty=3,
       title_pl="Usztywnienie szalunku drewnianego (GL24h)", title_en="Timber formwork stiffener (GL24h)",
       scenario_pl="Belka-usztywnienie szalunku z drewna klejonego zamocowana dwoma ściągami na końcach, z parciem betonu w trzech miejscach i otworami technologicznymi.",
       scenario_en="A glued-laminated timber formwork stiffener fixed by two ties at its ends, with concrete pressure at three places and service openings.",
       bounding_box_mm=(320.0, 60.0, 120.0), material="gl24h",
       supports=(_wall("sciag_lewy", 8, 30, 60, 8, 24, 30), _wall("sciag_prawy", 312, 30, 60, 8, 24, 30)),
       loads=(_load("parcie_1", 80, 57, 60, 15, 3, 40, (0, -400, 0)), _load("parcie_2", 160, 57, 60, 15, 3, 40, (0, -400, 0)),
              _load("parcie_3", 240, 57, 60, 15, 3, 40, (0, -400, 0))),
       keep_out=(KeepOut("otwor_1", (110, 0, 40), (130, 60, 80)), KeepOut("otwor_2", (190, 0, 40), (210, 60, 80))),
       min_sf=1.5, max_mass_g=430.0, min_mass_g=45.0, min_wall_mm=2.0),
)

TASKS_BY_ID: Dict[str, BenchmarkTask] = {t.id: t for t in TASKS}

class KnownSolutionsUnavailable(LookupError):
    """Raised when private reference solutions (`_reference_solutions.py`) are not present (e.g. public release)."""


def _load_known_solutions() -> Dict[str, Dict[str, Any]]:
    try:
        from biotopo.benchmarks import _reference_solutions as _ref
    except ImportError as exc:
        raise KnownSolutionsUnavailable(
            "znane rozwiązania nie są częścią wydania publicznego"
        ) from exc
    return _ref.build_known_solutions(TASKS, _seed)


def known_solution_seed(task_id: str) -> Dict[str, Any]:
    """Kopia znanego rozwiązania referencyjnego (kalibracja / testy). Nie używać do publikowania zadań agentom."""
    tid = get_task(task_id).id
    try:
        from biotopo.benchmarks import _reference_solutions as _ref
    except ImportError as exc:
        raise KnownSolutionsUnavailable(
            "znane rozwiązania nie są częścią wydania publicznego"
        ) from exc
    return _ref.reference_seed(tid, _seed)


def __getattr__(name: str) -> Any:
    if name == "KNOWN_SOLUTIONS":
        return _load_known_solutions()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def list_tasks(category: Optional[str] = None) -> List[BenchmarkTask]:
    """Zadania w stałej kolejności katalogu; opcjonalnie tylko jednej kategorii."""
    if category is None:
        return list(TASKS)
    if category not in CATEGORIES:
        raise KeyError(f"Nieznana kategoria: {category!r} (dostępne: {', '.join(CATEGORIES)})")
    return [t for t in TASKS if t.category == category]


def get_task(task_id: str) -> BenchmarkTask:
    try:
        return TASKS_BY_ID[str(task_id).strip().upper()]
    except KeyError:
        raise KeyError(f"Nieznane zadanie BioTop-Bench: {task_id!r}") from None


def catalog_json(indent: int = 2) -> str:
    """Cały katalog jako JSON (stabilna kolejność, bez losowości)."""
    return json.dumps([t.to_dict() for t in TASKS], ensure_ascii=False, indent=indent, sort_keys=False)


# ====================================================================================== spójność i ukryty split
#: Wersja algorytmu wariantów. Zmiana zakresów = nowa wersja (stare ziarna nie są porównywalne).
#: v2 (D21b): przesunięcie keep-out zachowuje jego styk ze ścianami obrysu (otwór przelotowy zostaje przelotowy).
VARIANT_ALGO = "biotop-bench-v2"
#: Tolerancja styku keep-out ze ścianą obrysu [mm] (współrzędne wariantów są zaokrąglane do 0,1 mm).
FACE_CONTACT_TOL_MM = 0.05
SPLIT_NAMES: Tuple[str, ...] = ("dev", "test")


def _solid_fill_mass_g(task: BenchmarkTask) -> float:
    """Masa pełnego obrysu minus suma objętości keep-out (ta sama reguła co test „nie zalej obrysu”)."""
    from biotopo.materials import get_material

    vol = float(np.prod(np.asarray(task.bounding_box_mm, float))) - sum(k.volume_mm3 for k in task.keep_out)
    return max(vol, 0.0) * float(get_material(task.material).density_kg_m3) * 1e-6


def _load_path_connected(task: BenchmarkTask) -> bool:
    """Wolna przestrzeń łączy środek każdej podpory i każdego obciążenia (ta sama siatka co test katalogu)."""
    from scipy.ndimage import generate_binary_structure, label

    bb = np.asarray(task.bounding_box_mm, float)
    h = max(2.0, float(bb.max()) / 120.0)
    n = np.ceil(bb / h).astype(int)
    while int(np.prod(n)) > 2_000_000:
        h *= 1.25
        n = np.ceil(bb / h).astype(int)
    ax = [(np.arange(int(n[i])) + 0.5) * h for i in range(3)]
    free = np.ones(tuple(int(x) for x in n), dtype=bool)
    for k in task.keep_out:
        mx = (ax[0] > k.min_mm[0]) & (ax[0] < k.max_mm[0])
        my = (ax[1] > k.min_mm[1]) & (ax[1] < k.max_mm[1])
        mz = (ax[2] > k.min_mm[2]) & (ax[2] < k.max_mm[2])
        free &= ~(mx[:, None, None] & my[None, :, None] & mz[None, None, :])
    lab, _ = label(free, structure=generate_binary_structure(3, 1))
    comps = set()
    for z in list(task.supports) + list(task.loads):
        c = np.asarray(z.center, float)
        idx = tuple(int(np.clip(c[i] // h, 0, int(n[i]) - 1)) for i in range(3))
        if int(lab[idx]) <= 0:
            return False
        comps.add(int(lab[idx]))
    return len(comps) == 1


def _face_contacts(k: KeepOut, bb: Sequence[float]) -> Tuple[Tuple[bool, bool], ...]:
    """Dla każdej osi: (keep-out dotyka ściany min obrysu, dotyka ściany max)."""
    return tuple(
        (float(k.min_mm[i]) <= FACE_CONTACT_TOL_MM, float(k.max_mm[i]) >= float(bb[i]) - FACE_CONTACT_TOL_MM)
        for i in range(3)
    )


def consistency_issues(task: BenchmarkTask, template: Optional[BenchmarkTask] = None) -> List[str]:
    """Pusta lista = zadanie albo wariant spójny.

    Sprawdza: progi dodatnie, punkty w obrysie, keep-out nie zasłania podpór/obciążeń (≤ 25 % objętości pola),
    droga siły nieprzecięta, limit masy wg reguły „pełny blok ≥ 1,3 × max_mass”, ΔT tylko w kategorii termicznej,
    brak szczeliny między keep-out a ścianą obrysu cieńszej niż `min_wall_mm` (błona, której nie da się wykonać,
    a która zamyka otwór przelotowy). Z `template` (wariant): każdy keep-out dotyka tych samych ścian obrysu co
    w szablonie (otwór przelotowy zostaje przelotowy, wnęka od ściany zostaje wnęką).
    """
    issues: List[str] = []
    if task.min_sf <= 0 or task.max_mass_g <= 0 or task.min_mass_g <= 0 or task.min_wall_mm <= 0:
        issues.append("progi nie są dodatnie")
    if not (task.min_mass_g < task.max_mass_g):
        issues.append("min_mass >= max_mass")
    bb = np.asarray(task.bounding_box_mm, float)
    if np.any(bb <= 0):
        return issues + ["obrys ma wymiar ≤ 0"]
    for z in list(task.supports) + list(task.loads):
        lo, hi = (np.asarray(v, float) for v in z.aabb())
        if np.any(np.asarray(z.half, float) <= 0):
            issues.append(f"puste pole: {z.name}")
        if np.any(lo < -BBOX_TOL_MM) or np.any(hi > bb + BBOX_TOL_MM):
            issues.append(f"poza obrysem: {z.name}")
        vol_z = float(np.prod(np.maximum(hi - lo, 0.0)))
        for k in task.keep_out:
            klo, khi = np.asarray(k.min_mm, float), np.asarray(k.max_mm, float)
            ov = np.minimum(hi, khi) - np.maximum(lo, klo)
            vol_ov = float(np.prod(np.clip(ov, 0.0, None)))
            if vol_z > 0.0 and vol_ov > 0.25 * vol_z:
                issues.append(f"keep-out {k.name} zasłania {z.name}")
    for k in task.keep_out:
        lo, hi = np.asarray(k.min_mm, float), np.asarray(k.max_mm, float)
        if np.any(hi <= lo + BBOX_TOL_MM) or np.any(lo < -BBOX_TOL_MM) or np.any(hi > bb + BBOX_TOL_MM):
            issues.append(f"keep-out poza obrysem: {k.name}")
        for i, ax in enumerate("xyz"):
            for side, gap in (("min", float(lo[i])), ("max", float(bb[i] - hi[i]))):
                if FACE_CONTACT_TOL_MM < gap < float(task.min_wall_mm) - 1e-9:
                    issues.append(
                        f"szczelina {gap:.1f} mm między keep-out {k.name} a ścianą {ax}-{side} obrysu "
                        f"cieńsza niż min_wall {task.min_wall_mm:g} mm"
                    )
    if template is not None:
        tpl_keep = {k.name: k for k in template.keep_out}
        if sorted(tpl_keep) != sorted(k.name for k in task.keep_out):
            issues.append("keep-out wariantu nie odpowiada szablonowi")
        else:
            for k in task.keep_out:
                if _face_contacts(k, bb) != _face_contacts(tpl_keep[k.name], template.bounding_box_mm):
                    issues.append(f"keep-out {k.name} zmienił styk ze ścianami obrysu względem szablonu")
    if not _load_path_connected(task):
        issues.append("keep-out przecina drogę siły")
    block = _solid_fill_mass_g(task)
    if block < 1.3 * float(task.max_mass_g) - 1e-3:
        issues.append(f"limit masy zbyt luźny (blok {block:.1f} g < 1.3×{task.max_mass_g:g} g)")
    if task.category == "thermal_climate":
        if abs(float(task.temperature_delta_k)) <= 0.0:
            issues.append("zadanie termiczne bez ΔT")
    elif float(task.temperature_delta_k) != 0.0:
        issues.append("ΔT poza kategorią termiczną")
    return issues


def _require_seed(seed: Any) -> int:
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError(f"ziarno wariantu musi być liczbą całkowitą (podaje je ewaluator), jest {type(seed).__name__}")
    return int(seed)


def _unit_floats(seed: int, task_id: str, n: int) -> List[float]:
    """n liczb z [0, 1) ze skrótu SHA-256 (stabilne między procesami; nie `random` ani `hash()`)."""
    out: List[float] = []
    counter = 0
    while len(out) < n:
        block = hashlib.sha256(f"{VARIANT_ALGO}|{seed}|{task_id}|{counter}".encode()).digest()
        counter += 1
        for i in range(0, len(block), 4):
            out.append(int.from_bytes(block[i:i + 4], "big") / 2**32)
    return out[:n]


def _band(u: float, lo_a: float, hi_a: float, lo_b: float, hi_b: float) -> float:
    """Dwa rozłączne przedziały po obu stronach 1, żeby wariant nigdy nie był kopią szablonu."""
    if u < 0.5:
        return lo_a + (hi_a - lo_a) * (u / 0.5)
    return lo_b + (hi_b - lo_b) * ((u - 0.5) / 0.5)


def _r1(x: float) -> float:
    return round(float(x) + 1e-9, 1)


def _clamp_zone(center: Sequence[float], half: Sequence[float], bb: Sequence[float]) -> Tuple[Vec3, Vec3]:
    c = np.asarray(center, float)
    h = np.maximum(np.asarray(half, float), 0.5)
    b = np.asarray(bb, float)
    h = np.minimum(h, np.maximum(b / 2.0 - 0.05, 0.5))
    c = np.minimum(np.maximum(c, h), b - h)
    return tuple(_r1(v) for v in c), tuple(_r1(max(v, 0.5)) for v in h)  # type: ignore[return-value]


def _clamp_keep(mn: Sequence[float], mx: Sequence[float], bb: Sequence[float]) -> Tuple[Vec3, Vec3]:
    b = np.asarray(bb, float)
    lo = np.clip(np.minimum(np.asarray(mn, float), np.asarray(mx, float)), 0.0, b)
    hi = np.clip(np.maximum(np.asarray(mn, float), np.asarray(mx, float)), 0.0, b)
    for i in range(3):
        if hi[i] - lo[i] < 1.0:
            mid = 0.5 * (float(lo[i]) + float(hi[i]))
            lo[i] = max(0.0, mid - 0.5)
            hi[i] = min(float(b[i]), float(lo[i]) + 1.0)
            if hi[i] - lo[i] < 1.0:
                lo[i] = max(0.0, float(hi[i]) - 1.0)
    return tuple(_r1(v) for v in lo), tuple(_r1(v) for v in hi)  # type: ignore[return-value]


def _scaled_mass_limits(template: BenchmarkTask, geom: BenchmarkTask) -> Tuple[float, float]:
    """Ten sam stosunek masy pełnego bloku do limitu co w szablonie dev (po zaokrągleniu reguła 1,3× nie słabnie)."""
    b0 = _solid_fill_mass_g(template)
    b1 = _solid_fill_mass_g(geom)
    if b0 <= 0.0 or b1 <= 0.0:
        raise RuntimeError(f"{template.id}: zerowa objętość przy liczeniu limitu masy")
    ratio = b1 / b0
    max_g = math.floor(float(template.max_mass_g) * ratio * 10.0 + 1e-9) / 10.0
    min_g = math.ceil(float(template.min_mass_g) * ratio * 10.0 - 1e-9) / 10.0
    max_g = max(max_g, 0.2)
    if min_g >= max_g:
        min_g = math.floor((max_g - 0.1) * 10.0) / 10.0
    if min_g <= 0.0:
        min_g = 0.1
    return min_g, max_g


def _assemble(
    template: BenchmarkTask, bb: Vec3, supports: Sequence[BenchZone], loads: Sequence[BenchZone],
    keep: Sequence[KeepOut], delta_k: float,
) -> BenchmarkTask:
    draft = replace(
        template, bounding_box_mm=tuple(float(v) for v in bb), supports=tuple(supports), loads=tuple(loads),
        keep_out=tuple(keep), temperature_delta_k=float(delta_k),
    )
    min_g, max_g = _scaled_mass_limits(template, draft)
    return replace(draft, min_mass_g=min_g, max_mass_g=max_g)


def _sub_seed(seed: int, attempt: int) -> int:
    """Derive a deterministic sub-seed for `attempt > 0`; `attempt == 0` returns `seed` unchanged."""
    att = int(attempt)
    if att < 0:
        raise ValueError(f"attempt musi być >= 0 (podano {attempt!r})")
    if att == 0:
        return int(seed)
    return int.from_bytes(
        hashlib.sha256(f"{int(seed)}:{att}".encode("ascii")).digest()[:8],
        "big",
    ) & 0x7FFF_FFFF


def generate_task_variant(task_id: str, seed: int, *, attempt: int = 0) -> BenchmarkTask:
    """Deterministyczny wariant liczbowy szablonu (ukryty split ``test``).

    Ziarno podaje ewaluator przy wywołaniu. Nie jest zapisywane w repozytorium, w ``to_dict()`` ani w ``catalog_json()``.
    `attempt=0` (domyślnie) zachowuje 100% zgodności wstecznej; `attempt > 0` używa deterministycznego podziarna (K3).
    Bezpieczne zakresy wokół szablonu dev (algorytm ``VARIANT_ALGO``):
      * skala liniowa całego obrysu i stref: 0,90–0,97 albo 1,03–1,10 (nigdy 1),
      * siły: ×0,80–0,95 albo ×1,05–1,20 (kierunek bez zmian, składowe zerowe zostają zerowe),
      * ΔT: ten sam mnożnik, tylko zadania termiczne (pozostałe zostają przy 0),
      * wspólne przesunięcie keep-out o kilka mm, jeśli po nim wariant jest spójny; inaczej samo skalowanie.
        Ściana keep-out przylegająca do ściany obrysu zostaje na miejscu: na osi, na której keep-out dotyka obu
        ścian (otwór przelotowy), nie ma przesunięcia; przy jednej ścianie przesuwa się tylko ściana wolna
        (zmienia się głębokość wnęki); bez styku cały keep-out jest przesuwany.
    Limit masy jest przeliczany tą samą regułą co próg „pełny blok ≥ 1,3 × max_mass” szablonu.
    """
    seed = _sub_seed(_require_seed(seed), attempt)
    template = get_task(task_id)
    u = _unit_floats(seed, template.id, 16 + len(template.loads))
    scale = _band(u[0], 0.90, 0.97, 1.03, 1.10)
    force_scale = _band(u[1], 0.80, 0.95, 1.05, 1.20)
    temp_scale = _band(u[2], 0.80, 0.95, 1.05, 1.20)
    bb = tuple(max(10.0, _r1(v * scale)) for v in template.bounding_box_mm)
    supports: List[BenchZone] = []
    for z in template.supports:
        c, h = _clamp_zone(tuple(v * scale for v in z.center), tuple(v * scale for v in z.half), bb)
        supports.append(BenchZone(z.name, z.kind, c, h, z.fixed_dofs))
    loads: List[BenchZone] = []
    for i, z in enumerate(template.loads):
        local = force_scale * (0.975 + 0.05 * u[10 + i])
        c, h = _clamp_zone(tuple(v * scale for v in z.center), tuple(min(v * scale, MAX_LOAD_PAD_HALF_X_MM) if ax == 0 else v * scale for ax, v in enumerate(z.half)), bb)
        force: List[float] = []
        for comp in z.force_n:
            if abs(float(comp)) < 1e-9:
                force.append(0.0)
            else:
                val = round(float(comp) * local, 1)
                if abs(val) < 0.1:
                    val = 0.1 if comp > 0 else -0.1
                force.append(float(val))
        loads.append(BenchZone(z.name, "load", c, h, None, tuple(force)))
    base_keep: List[KeepOut] = []
    for k in template.keep_out:
        lo, hi = _clamp_keep(tuple(v * scale for v in k.min_mm), tuple(v * scale for v in k.max_mm), bb)
        base_keep.append(KeepOut(k.name, lo, hi))
    if template.temperature_delta_k:
        delta = round(float(template.temperature_delta_k) * temp_scale, 1)
        if abs(delta) < 0.5:
            delta = 0.5 if template.temperature_delta_k > 0 else -0.5
    else:
        delta = 0.0
    direction = np.array([u[3] - 0.5, u[4] - 0.5, u[5] - 0.5], float)
    norm = float(np.linalg.norm(direction)) or 1.0
    direction /= norm
    mag0 = 3.0 + 5.0 * u[6]  # 3..8 mm
    last: Optional[BenchmarkTask] = None
    zero: Optional[BenchmarkTask] = None
    for mag in (mag0, -mag0, 0.5 * mag0, -0.5 * mag0, 0.0):
        shift = (0.0, 0.0, 0.0) if mag == 0.0 else tuple(_r1(v) for v in direction * mag)
        keep: List[KeepOut] = []
        for k in base_keep:
            contacts = _face_contacts(k, bb)
            new_lo, new_hi = list(k.min_mm), list(k.max_mm)
            for i, (at_lo, at_hi) in enumerate(contacts):
                if not at_lo:
                    new_lo[i] = float(k.min_mm[i]) + shift[i]
                if not at_hi:
                    new_hi[i] = float(k.max_mm[i]) + shift[i]
            lo, hi = _clamp_keep(new_lo, new_hi, bb)
            keep.append(KeepOut(k.name, lo, hi))  # type: ignore[arg-type]
        variant = _assemble(template, bb, supports, loads, keep, delta)  # type: ignore[arg-type]
        last = variant
        if mag == 0.0:
            zero = variant
        if mag != 0.0 and not consistency_issues(variant, template):
            return variant
    if zero is not None and not consistency_issues(zero, template):
        return zero
    raise RuntimeError(
        f"wariant {template.id} (seed={seed}) nie przeszedł walidacji spójności: "
        + "; ".join(consistency_issues(last, template) if last is not None else ["brak kandydata"])
    )


def build_split(name: str, seed: Optional[int] = None) -> List[BenchmarkTask]:
    """Publiczny split ``dev`` (25 zadań z katalogu; ziarno ignorowane) albo ukryty ``test`` z ziarna.

    Ziarna splitu ``test`` nie zapisujemy. Ten sam seed daje te same warianty; inny seed — inne liczby.
    """
    if name == "dev":
        return list(TASKS)
    if name == "test":
        if seed is None:
            raise ValueError("split 'test' wymaga ziarna (podaje je ewaluator; nie zapisujemy go w repozytorium)")
        return [generate_task_variant(t.id, seed) for t in TASKS]
    raise ValueError(f"nieznany split {name!r} (dostępne: dev, test)")

"""BioTop-Bench: ewaluator zgłoszeń (wynik 0..100 + zaliczenie) dla zadań z `tasks_catalog`.

Zgłoszenie to `BionicSpec` / słownik (parametry projektowe) albo gotowa siatka (`mesh=`). Ewaluator
  1. NARZUCA warunki zadania (obrys, materiał, podpory, obciążenia, keep-out, ΔT, ciężar własny) — od zgłoszenia
     przyjmuje wyłącznie parametry projektowe (`bionic`, `strokes`, `optimizer`, strefy projektowe); próba podmiany
     warunków brzegowych jest wykrywana (`overridden_fields`) i domyślnie odrzucana (`reject_tampering=True`);
  2. generuje bryłę potokiem BioTop (`generate_bionic_mesh`, jakość `mesh_quality`) albo bierze podaną siatkę;
  3. mierzy geometrię (szczelność, części, obrys, keep-out, styk z podporami i obciążeniami) i fizykę końcowej bryły
     (`final_check.run_final_check`: MES Hex8 na wokselach, ciężar własny, ΔT jako ε0 = αΔT);
  4. liczy wynik wg jawnych wag (patrz `SCORE_WEIGHTS`) i decyzję `passed` według twardych bramek.

Nigdy nie rzuca wyjątku z powodu złego zgłoszenia — zwraca `BenchmarkScore(passed=False, rejection_reasons=[...])`.
(Nieznane `task_id` to błąd wywołującego: `KeyError`.)

Punktacja (suma wag = 100):
  validity      10  szczelność i poprawna orientacja powłok (4) + jedna spójna część (3) + bryła w obrysie (3)
  keep_out      10  brak materiału w strefach zakazanych (stopniowo: 10·(1 − wtargnięcie/10 %))
  supports_loads 15 każda podpora i pole obciążenia jest FAKTYCZNIE przecięte przez bryłę (lokalna wokselizacja, bez
                    rozszerzania stref) i `load_path_ok`; MES musi przypisać węzły podporom i obciążeniom
  strength      25  25·min(1, SF_p98/min_sf), ×0.6 gdy SF_max_excl < 1 (lokalne uplastycznienie poza podporami).
                    Porażka `global`, gdy SF_p98 < min_sf; `local_hotspot`, gdy SF_p98 jest spełnione, a SF_max_excl < 1.
                    Obie metryki są w BenchmarkScore i w leaderboardzie.
  mass          15  15 gdy min_mass ≤ m ≤ max_mass; powyżej limitu liniowo do 0 przy 2·max_mass; poniżej minimum 0
  wall          10  najcieńszy element ≥ task.wall_gate_mm (= 0.78·min_wall; ta liczba stoi w prompcie), stopniowo poniżej
  efficiency    15  tylko gdy passed: 7.5·min(1,(1−m/max)/0.5) + 7.5·min(1,(SF/min_sf−1)/0.5)
Zaliczone (passed) ⇒ wszystkie bramki spełnione ⇒ score ≥ 85. Niezaliczone ⇒ score ≤ 84.

Masa = fizyczna objętość powłok (materiał − pustki wewnątrz materiału; powłoka o ujemnej objętości poza materiałem to
`inverted_shell` = odrzucenie) × gęstość, kontrolowana względem masy wokselowej MES (rozbieżność > 30 % = odrzucenie).

Próby: `evaluate_benchmark_submission(..., k=1, max_attempts=n)` — `passed`/`score` to best-of-n, a `pass_at_1` (c/n) i
`mean_attempt_score` opisują ocenę pojedynczej próby; ranking (leaderboard.py) idzie po pass@1.
"""

from __future__ import annotations

import json
import math
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from biotopo.benchmarks.tasks_catalog import (
    CATEGORIES,
    ENGINE_LIMITED_ARCHETYPES,
    WALL_TOLERANCE,
    BenchmarkTask,
    build_split,
    generate_task_variant,
    get_task,
    known_solution_seed,
    list_tasks,
)

SCORE_WEIGHTS: Dict[str, float] = {
    "validity": 10.0, "keep_out": 10.0, "supports_loads": 15.0, "strength": 25.0,
    "mass": 15.0, "wall": 10.0, "efficiency": 15.0,
}
FAIL_SCORE_CAP = 84.0          # niezaliczone zgłoszenie nigdy nie przebija zaliczonego (min. 85)
KEEP_OUT_TOLERANCE_MM = 0.1      # tolerancja dyskretyzacji: warstwa 0,1 mm na całej powierzchni strefy (objętościowo)
KEEP_OUT_ZERO_CREDIT_FRAC = 0.10
SIGNIFICANT_COMPONENT_FRAC = 0.005  # część „znacząca”: ≥ 0,5 % objętości; mniejsze to pył
DEBRIS_MAX_FRAC = 0.01              # pył łącznie ≤ 1 % objętości
MIN_CONTACT_VOXELS = 4              # minimalna liczba wokselów bryły WEWNĄTRZ strefy podpory/obciążenia
MIN_CONTACT_FRAC = 0.01             # i minimalny udział objętości strefy zajęty przez bryłę
CONTACT_TOL_FRAC = 0.25             # tolerancja styku = 0,25 piksela lokalnej siatki (≪ szczelina 0,5 mm)
KEEP_OUT_DEEP_MM = 1.0              # woksel bryły głębiej niż 1 mm w keep-out = naruszenie bez względu na ułamek
MASS_CROSS_CHECK_REL = 0.30         # masa z siatki vs masa wokselowa MES: rozbieżność > 30 % = siatka niespójna
MAX_FACES = 2_000_000
MAX_ATTEMPTS = 100
_FC_MAX_ELEMENTS = {"draft": 30_000, "standard": 150_000, "high": 300_000, "ultra": 450_000}
_DRAFT_CAPS = {"simp_iterations": 12, "max_iterations": 16}

#: Pola `LoadSettings`, które definiują obciążenie zadania (nie wolno ich zmieniać zgłoszeniem).
_LOAD_FIELDS = (
    "gravity_g", "gravity_dir", "dynamic_factor", "snow_kpa", "wind_kpa", "wind_dir_deg", "load_combination",
    "primary_load_mode", "primary_load_dir", "model_scale", "include_self_weight", "self_weight_factor",
    "live_load_mass_kg", "temperature_uniform_k", "load_cases",
)
_BC_ROLES = ("anchor", "ground_contact", "load", "keep_out")


@dataclass
class BenchmarkScore:
    task_id: str
    score: float = 0.0
    passed: bool = False
    pass_at_k: Optional[float] = None
    rejection_reasons: List[str] = field(default_factory=list)
    # metryki fizyczne / geometryczne (None = nie zmierzono)
    connected_components: Optional[int] = None
    is_watertight: Optional[bool] = None
    keep_out_clear: Optional[bool] = None
    sf_p98: Optional[float] = None
    mass_g: Optional[float] = None
    wall_thickness_ok: Optional[bool] = None
    # dodatkowe
    envelope_overshoot_mm: Optional[float] = None
    sf_max_excl: Optional[float] = None
    thinnest_member_mm: Optional[float] = None
    voxel_mass_g: Optional[float] = None
    keep_out_intrusion_pct: Optional[float] = None
    load_path_ok: Optional[bool] = None
    inside_envelope: Optional[bool] = None
    temperature_applied: Optional[bool] = None
    strength_failure: Optional[str] = None  # "global" | "local_hotspot" | None
    known_engine_limitation: bool = False
    engine_limitation: Optional[str] = None
    overridden_fields: List[str] = field(default_factory=list)
    components: Dict[str, float] = field(default_factory=dict)
    attempts: int = 1                       # n: budżet prób (brakujące próby = porażki)
    k: int = 1                              # k użyte w pass@k (1 ≤ k ≤ n)
    pass_at_1: float = 0.0                  # c/n: odsetek zaliczonych prób (ocena „single-attempt”)
    mean_attempt_score: float = 0.0         # średni wynik prób (brakujące = 0)
    attempts_truncated: int = 0             # ile prób ponad budżet odrzucono
    attempt_scores: List[float] = field(default_factory=list)
    mesh_quality: str = "draft"
    final_body_checked: bool = False
    time_s: float = 0.0
    # pochodzenie silnika (v1.5, opt-in `engine`); None = nie dotyczy / nie zmierzono (np. gotowa siatka bez MES).
    # Pola są częścią `to_dict()`, więc podpis HMAC (`signing.sign_score_record`) obejmuje je bez zmiany schematu.
    engine_submitted: Optional[str] = None       # co zgłoszenie podało w `engine` (ewaluator go nie przejmuje)
    engine_requested: Optional[str] = None       # silnik narzucony przez ewaluator przy generowaniu
    engine_used: Optional[str] = None            # silnik faktycznie użyty przy generowaniu (classic | v2)
    engine_sdf_path: Optional[str] = None        # ścieżka SDF generatora (dense | sparse_streaming | dense_fallback …)
    engine_fallback_reason: Optional[str] = None  # powód powrotu v2 → classic przy generowaniu
    final_check_engine_used: Optional[str] = None  # silnik MES końcowej bryły (`run_final_check`)
    final_check_solver_used: Optional[str] = None  # solver liniowy końcowej bryły (voxel_mg | amg_cg | direct …)
    variant_attempt: int = 0  # K3: podziarno (attempt) użyte przy generowaniu wariantu testowego

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        for key, val in list(d.items()):
            if isinstance(val, float):
                d[key] = round(val, 4) if math.isfinite(val) else None
        d["components"] = {k: round(float(v), 3) for k, v in self.components.items()}
        return d


@dataclass
class SuiteResult:
    """Wynik `run_benchmark_suite`: wyniki per zadanie + agregaty."""

    results: Dict[str, BenchmarkScore]
    n_tasks: int
    n_passed: int
    mean_score: float
    mean_pass_at_k: Optional[float]
    by_category: Dict[str, Dict[str, float]]
    mean_pass_at_1: float = 0.0
    mean_attempt_score: float = 0.0
    split: str = "dev"  # "dev" = katalog publiczny; "test" = warianty z ziarna (ziarna tu NIE zapisujemy)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "split": self.split,
            "n_tasks": self.n_tasks, "n_passed": self.n_passed, "mean_score": round(self.mean_score, 3),
            "mean_pass_at_k": None if self.mean_pass_at_k is None else round(self.mean_pass_at_k, 4),
            "mean_pass_at_1": round(self.mean_pass_at_1, 4), "mean_attempt_score": round(self.mean_attempt_score, 3),
            "by_category": self.by_category,
            "results": {k: v.to_dict() for k, v in self.results.items()},
        }


# ====================================================================================== pass@k
def pass_at_k_estimate(n: int, c: int, k: int) -> float:
    """Nieobciążony estymator pass@k (Chen i in. 2021): 1 − C(n−c, k)/C(n, k)."""
    n, c, k = int(n), int(c), int(k)
    if not (1 <= k <= n):
        raise ValueError(f"pass@k wymaga 1 ≤ k ≤ n (k={k}, n={n})")
    if not (0 <= c <= n):
        raise ValueError(f"liczba zaliczonych c={c} poza zakresem 0..n={n}")
    if n - c < k:
        return 1.0
    return float(1.0 - math.comb(n - c, k) / math.comb(n, k))


# ====================================================================================== wejście
def _load_mesh(mesh: Any) -> Any:
    import trimesh

    if mesh is None:
        return None
    if isinstance(mesh, (str, Path)):
        mesh = trimesh.load(str(mesh), force="mesh")
    if isinstance(mesh, trimesh.Scene):
        mesh = mesh.to_geometry() if hasattr(mesh, "to_geometry") else mesh.dump(concatenate=True)
    if not hasattr(mesh, "vertices") or not hasattr(mesh, "faces"):
        raise TypeError(f"Nieobsługiwany typ siatki: {type(mesh).__name__}")
    v = np.asarray(mesh.vertices)
    f = np.asarray(mesh.faces)
    if v.ndim != 2 or v.shape[1] != 3 or f.ndim != 2 or f.shape[1] != 3:
        raise ValueError("siatka musi mieć wierzchołki (N,3) i trójkąty (M,3)")
    if len(f) > MAX_FACES:
        raise ValueError(f"siatka ma {len(f)} trójkątów (limit {MAX_FACES})")
    if len(v) and not np.all(np.isfinite(v)):
        raise ValueError("siatka zawiera NaN/Inf we współrzędnych")
    if len(f) and (f.min() < 0 or f.max() >= len(v)):
        raise ValueError("trójkąty odwołują się do nieistniejących wierzchołków")
    return mesh


def _coerce_submission(task: BenchmarkTask, sub: Any) -> Tuple[Optional[Any], Optional[Dict[str, Any]], List[str]]:
    """(BionicSpec | None, surowy słownik | None, błędy). None na wejściu = brak parametrów (OK przy `mesh=`)."""
    from biotopo.models import BionicSpec

    if sub is None:
        return None, None, []
    if isinstance(sub, BionicSpec):
        return sub, None, []
    raw: Optional[Dict[str, Any]] = None
    try:
        if isinstance(sub, (str, bytes)):
            raw = json.loads(sub)
        elif isinstance(sub, Mapping):
            raw = dict(sub)
        else:
            return None, None, [f"invalid_submission: nieobsługiwany typ {type(sub).__name__}"]
        if not isinstance(raw, dict):
            return None, None, ["invalid_submission: oczekiwano obiektu JSON/słownika"]
        return BionicSpec.model_validate(raw), raw, []
    except Exception as exc:  # pydantic.ValidationError, JSONDecodeError, ...
        msg = str(exc).strip().splitlines()
        return None, raw, [f"invalid_spec: {type(exc).__name__}: {msg[0] if msg else ''}"[:300]]


def _close(a: Any, b: Any, tol: float = 1e-6) -> bool:
    try:
        return bool(np.allclose(np.asarray(a, float), np.asarray(b, float), rtol=0.0, atol=tol))
    except Exception:
        return False


def _zone_key(z: Any) -> Tuple[Any, ...]:
    return (
        str(z.role), str(z.shape), tuple(round(float(v), 4) for v in z.center), round(float(z.radius), 4),
        round(float(z.hole_radius), 4), round(float(z.height), 4),
        tuple(round(float(v), 4) for v in z.force_vector) if z.role == "load" else (),
        (z.fixed_dofs or "xyz") if z.role in ("anchor", "ground_contact") else "",
    )


def _detect_overrides(task: BenchmarkTask, sub: Any, raw: Optional[Dict[str, Any]]) -> List[str]:
    """Pola zgłoszenia, które próbują zmienić warunki zadania (tylko jawnie ustawione i różne od zadania)."""
    from biotopo.models import LoadSettings

    out: List[str] = []
    fields = set(sub.model_fields_set) if raw is None else set(raw.keys()) | set(sub.model_fields_set)
    if "domain_bounds_mm" in fields:
        fields.add("bounding_box_mm")
    if "bounding_box_mm" in fields and not _close(sub.bounding_box_mm, task.bounding_box_mm):
        out.append("bounding_box_mm")
    for f in ("bounding_box_center_mm", "bounding_box_min_mm"):
        if f in fields and getattr(sub, f, None) is not None:
            out.append(f)
    for f in ("material", "print_material"):
        if f in fields and str(getattr(sub, f)).strip().lower() != task.material:
            out.append(f)
    if "zones" in fields:
        task_zones = task.build_zones()
        want_spec = sorted(_zone_key(z) for z in task_zones)
        shifted = []
        for z in task_zones:
            zc = z.model_copy(update={"center": tuple(float(c) + s for c, s in zip(z.center, task.bbox_center_shift))})
            shifted.append(_zone_key(zc))
        want_task = sorted(shifted)
        got = sorted(_zone_key(z) for z in sub.zones if z.role in _BC_ROLES)
        if got and got != want_spec and got != want_task:
            out.append("zones")
    ld_fields = set(sub.loads.model_fields_set) if hasattr(sub.loads, "model_fields_set") else set()
    if "loads" in fields and ld_fields:
        ref = task.build_spec().loads
        for f in _LOAD_FIELDS:
            if f in ld_fields:
                a, b = getattr(sub.loads, f), getattr(ref, f)
                same = (a == b) if not isinstance(a, (tuple, list)) or f == "load_cases" else _close(a, b)
                if not same:
                    out.append(f"loads.{f}")
    if any(float(getattr(s, "surface_pressure_kpa", 0.0) or 0.0) > 0.0 for s in sub.strokes):
        out.append("strokes.surface_pressure_kpa")
    bi = sub.bionic
    bi_fields = set(bi.model_fields_set)
    if "design_scope" in bi_fields and str(bi.design_scope) != task.design_scope:
        out.append("bionic.design_scope")
    if bool(getattr(bi.formwork, "enabled", False)):
        out.append("bionic.formwork")
    if str(getattr(bi, "core_fill_material", "same") or "same").strip().lower() not in ("", "same", "none"):
        out.append("bionic.core_fill_material")
    if bool(getattr(bi, "scale_model_mode", False)):
        out.append("bionic.scale_model_mode")
    return sorted(set(out))


def build_enforced_spec(task: BenchmarkTask, sub: Optional[Any], *, mesh_quality: str = "draft") -> Any:
    """Spec do generowania i oceny: warunki z zadania + parametry projektowe ze zgłoszenia (jeśli są)."""
    base = task.build_spec(mesh_quality=mesh_quality)
    if sub is None:
        return base
    spec = base.model_copy(deep=True)
    bi = sub.bionic.model_copy(deep=True)
    bi.design_scope = task.design_scope
    bi.mesh_quality = mesh_quality
    bi.hardware_profile = "local_fast"
    bi.core_fill_material = "same"
    bi.formwork = type(bi.formwork)()          # domyślny, wyłączony szalunek
    bi.print_structure_mode = "auto"
    if hasattr(bi, "scale_model_mode"):
        bi.scale_model_mode = False
    opt = sub.optimizer.model_copy(deep=True)
    opt.final_check = "off"
    opt.sf_source = "coarse"
    if mesh_quality == "draft":
        bi.simp_iterations = min(int(bi.simp_iterations), _DRAFT_CAPS["simp_iterations"])
        opt.max_iterations = min(int(opt.max_iterations), _DRAFT_CAPS["max_iterations"])
        opt.genetic_enabled = False
    strokes = [s.model_copy(update={"surface_pressure_kpa": 0.0}) for s in sub.strokes]
    design_zones = [z for z in sub.zones if z.role not in _BC_ROLES]
    spec.bionic = bi
    spec.optimizer = opt
    spec.strokes = strokes
    spec.zones = list(base.zones) + design_zones
    return spec




# ====================================================================================== geometria
def _mesh_in_spec_frame(task: BenchmarkTask, mesh: Any, frame: str) -> Any:
    if frame == "spec":
        return mesh
    m = mesh.copy()
    m.apply_translation([-s for s in task.bbox_center_shift])
    return m


def _zone_boxes_spec(task: BenchmarkTask) -> Dict[str, List[Tuple[str, np.ndarray, np.ndarray]]]:
    sh = np.asarray(task.bbox_center_shift, float)
    out: Dict[str, List[Tuple[str, np.ndarray, np.ndarray]]] = {"support": [], "load": [], "keep_out": []}
    for z in task.supports:
        lo, hi = z.aabb()
        out["support"].append((z.name, np.asarray(lo) - sh, np.asarray(hi) - sh))
    for z in task.loads:
        lo, hi = z.aabb()
        out["load"].append((z.name, np.asarray(lo) - sh, np.asarray(hi) - sh))
    for k in task.keep_out:
        out["keep_out"].append((k.name, np.asarray(k.min_mm, float) - sh, np.asarray(k.max_mm, float) - sh))
    return out


def _mesh_voxelize(mesh: Any, pitch: float, origin: Any, shape: Any) -> Any:
    """Publiczny alias `final_check.voxelize_mesh`, a do czasu jego wystawienia — `_voxelize`."""
    from biotopo.engine import final_check as fc

    fn = getattr(fc, "voxelize_mesh", None) or fc._voxelize
    return fn(mesh, pitch, origin, shape)


def _local_solid(mesh: Any, b_lo: np.ndarray, b_hi: np.ndarray, pitch: float) -> Tuple[np.ndarray, List[np.ndarray], float]:
    """Wokselizacja (parzystość promieni) lokalnego okna wokół strefy; zwraca (bryła, środki osi, pitch)."""
    ext = b_hi - b_lo
    while True:
        shape = tuple(int(math.ceil((ext[i] + 4.0 * pitch) / pitch)) for i in range(3))
        if np.prod(shape) <= 3_000_000:
            break
        pitch *= 1.25
    lo = b_lo - 2.0 * pitch
    solid, _odd = _mesh_voxelize(mesh, pitch, lo, shape)
    centers = [lo[i] + (np.arange(shape[i]) + 0.5) * pitch for i in range(3)]
    return solid, centers, pitch


def _box_mask(centers: List[np.ndarray], b_lo: np.ndarray, b_hi: np.ndarray) -> np.ndarray:
    mx = (centers[0] >= b_lo[0]) & (centers[0] <= b_hi[0])
    my = (centers[1] >= b_lo[1]) & (centers[1] <= b_hi[1])
    mz = (centers[2] >= b_lo[2]) & (centers[2] <= b_hi[2])
    return mx[:, None, None] & my[None, :, None] & mz[None, None, :]


def _zone_contact(mesh: Any, b_lo: np.ndarray, b_hi: np.ndarray) -> bool:
    """Bryła FAKTYCZNIE przecina strefę (woksele bryły wewnątrz strefy z tolerancją ≪ typowej szczeliny)."""
    ext = b_hi - b_lo
    p0 = float(np.clip(ext.min() / 4.0, 0.3, 1.5))
    solid, centers, p = _local_solid(mesh, b_lo, b_hi, p0)
    tol = CONTACT_TOL_FRAC * p
    n = int((solid & _box_mask(centers, b_lo - tol, b_hi + tol)).sum())
    return bool(n >= MIN_CONTACT_VOXELS and n * p ** 3 >= MIN_CONTACT_FRAC * float(np.prod(ext)))


def _keepout_intrusion(mesh: Any, b_lo: np.ndarray, b_hi: np.ndarray) -> Tuple[float, float, int]:
    """(objętość bryły w keep-out [mm³], objętość tolerowana [mm³], liczba wokselów głębiej niż KEEP_OUT_DEEP_MM)."""
    ext = b_hi - b_lo
    p0 = float(np.clip(ext.min() / 10.0, 0.5, 2.0))
    solid, centers, p = _local_solid(mesh, b_lo, b_hi, p0)
    vol_in = float((solid & _box_mask(centers, b_lo, b_hi)).sum()) * p ** 3
    area = 2.0 * float(ext[0] * ext[1] + ext[0] * ext[2] + ext[1] * ext[2])
    deep = 0
    if np.all(ext > 2.0 * KEEP_OUT_DEEP_MM):
        deep = int((solid & _box_mask(centers, b_lo + KEEP_OUT_DEEP_MM, b_hi - KEEP_OUT_DEEP_MM)).sum())
    return vol_in, KEEP_OUT_TOLERANCE_MM * area, deep


def _shell_analysis(mesh: Any, bbox: np.ndarray) -> Dict[str, Any]:
    """Topologia i fizyczna objętość: orientacja KAŻDEJ powłoki, pustki wewnętrzne, części znaczące i pył.

    Powłoka o dodatniej objętości = materiał; o ujemnej = albo pustka wewnątrz materiału (legalna, gdy leży w bryle
    innej powłoki — sprawdzane parzystością promieni), albo odwrócona powłoka (odrzucana). Objętość fizyczna =
    Σ materiał − Σ pustki (nie |objętość całej siatki|, którą da się zafałszować odwróconym klockiem).
    """
    parts = mesh.split(only_watertight=False)
    pos: List[Tuple[Any, float]] = []
    neg: List[Tuple[Any, float]] = []
    open_parts = 0
    bad_winding = 0
    for p in parts:
        if len(p.faces) < 4 or not p.is_watertight:
            open_parts += 1
            continue
        if not p.is_winding_consistent:
            bad_winding += 1
            continue
        v = float(p.volume)
        if v > 0.0:
            pos.append((p, v))
        elif v < 0.0:
            neg.append((p, -v))
        else:
            open_parts += 1
    info: Dict[str, Any] = {"n_parts": len(parts), "open_parts": open_parts, "bad_winding": bad_winding,
                            "inverted": 0, "volume_mm3": None, "components": 0, "dust_frac": 0.0}
    if not pos:
        return info
    tot_pos = sum(v for _p, v in pos)
    sig = [v for _p, v in pos if v / tot_pos >= SIGNIFICANT_COMPONENT_FRAC]
    info["components"] = max(len(sig), 1)
    info["dust_frac"] = float(sum(v for _p, v in pos if v / tot_pos < SIGNIFICANT_COMPONENT_FRAC) / tot_pos)
    cavity_vol = 0.0
    if neg:
        import trimesh

        merged = trimesh.util.concatenate([p for p, _v in pos])
        h = float(np.clip(float(np.max(bbox)) / 200.0, 0.5, 2.5))
        lo = np.asarray(merged.bounds[0], float) - 2.0 * h
        shape = tuple(int(math.ceil((merged.bounds[1][i] - merged.bounds[0][i] + 4.0 * h) / h)) for i in range(3))
        if int(np.prod(shape)) > 20_000_000:
            raise MemoryError("siatka zbyt duża do kontroli orientacji powłok")
        inside, _odd = _mesh_voxelize(merged, h, lo, shape)
        for p, v in neg:
            verts = np.asarray(p.vertices, float)
            take = verts[:: max(1, len(verts) // 300)]
            idx = np.floor((take - lo) / h).astype(int)
            ok = np.all((idx >= 0) & (idx < np.asarray(shape)), axis=1)
            hit = np.zeros(len(take), bool)
            hit[ok] = inside[idx[ok, 0], idx[ok, 1], idx[ok, 2]]
            if float(hit.mean()) >= 0.9:
                cavity_vol += v
            else:
                info["inverted"] += 1
    info["volume_mm3"] = float(tot_pos - cavity_vol)
    return info


def _voxel_mass_ok(mass_g: Optional[float], voxel_mass_g: Optional[float]) -> bool:
    if mass_g is None or voxel_mass_g is None or voxel_mass_g <= 0.0:
        return True
    return abs(mass_g - voxel_mass_g) <= MASS_CROSS_CHECK_REL * voxel_mass_g


# ====================================================================================== ocena
def _score_components(task: BenchmarkTask, m: Dict[str, Any]) -> Dict[str, float]:
    w = SCORE_WEIGHTS
    comp: Dict[str, float] = {}
    v = 0.0
    if m.get("is_watertight") and m.get("shells_ok", True):
        v += 0.4
    if m.get("connected_components") == 1 and m.get("debris_ok", True):
        v += 0.3
    if m.get("inside_envelope"):
        v += 0.3
    comp["validity"] = w["validity"] * v
    intr = m.get("keep_out_intrusion_frac")
    if intr is None:
        comp["keep_out"] = 0.0
    else:
        comp["keep_out"] = w["keep_out"] * float(np.clip(1.0 - intr / KEEP_OUT_ZERO_CREDIT_FRAC, 0.0, 1.0))
    frac = m.get("contact_frac")
    sl = 0.0 if frac is None else float(frac)
    if m.get("load_path_ok") is not True:
        sl *= 0.5
    comp["supports_loads"] = w["supports_loads"] * sl
    sf = m.get("sf_p98")
    if sf is None or not np.isfinite(sf):
        comp["strength"] = 0.0
    else:
        s_ = float(np.clip(sf / task.min_sf, 0.0, 1.0))
        if m.get("sf_max_excl") is not None and m["sf_max_excl"] < 1.0:
            s_ *= 0.6
        comp["strength"] = w["strength"] * s_
    mass = m.get("mass_g")
    if mass is None or not np.isfinite(mass):
        comp["mass"] = 0.0
    elif mass < task.min_mass_g:
        comp["mass"] = 0.0
    elif mass <= task.max_mass_g:
        comp["mass"] = w["mass"]
    else:
        comp["mass"] = w["mass"] * float(np.clip(2.0 - mass / task.max_mass_g, 0.0, 1.0))
    thin = m.get("thinnest_member_mm")
    if thin is None or not np.isfinite(thin):
        comp["wall"] = 0.0
    else:
        comp["wall"] = w["wall"] * float(np.clip(thin / task.wall_gate_mm, 0.0, 1.0))
    comp["efficiency"] = 0.0
    if m.get("passed") and mass is not None and sf is not None:
        e_m = float(np.clip((1.0 - mass / task.max_mass_g) / 0.5, 0.0, 1.0))
        e_s = float(np.clip((sf / task.min_sf - 1.0) / 0.5, 0.0, 1.0))
        comp["efficiency"] = w["efficiency"] * 0.5 * (e_m + e_s)
    return comp


def _f(x: Any) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _finish(task: BenchmarkTask, res: BenchmarkScore, m: Dict[str, Any], t0: float) -> BenchmarkScore:
    res.passed = bool(not res.rejection_reasons and m.get("has_geometry") and res.final_body_checked
                      and res.sf_p98 is not None and res.wall_thickness_ok is True)
    if not res.passed and not res.rejection_reasons:
        res.rejection_reasons.append("incomplete: brak wyniku MES lub grubości ścianek")
    m["passed"] = res.passed
    res.components = _score_components(task, m)
    score = float(sum(res.components.values()))
    if not res.passed:
        score = min(score, FAIL_SCORE_CAP)
    res.score = float(np.clip(score, 0.0, 100.0))
    res.mean_attempt_score = res.score
    res.pass_at_1 = 1.0 if res.passed else 0.0
    res.pass_at_k = res.pass_at_1
    res.time_s = round(time.perf_counter() - t0, 2)
    return res


def _evaluate_one(
    task: BenchmarkTask,
    spec_or_dict: Any,
    *,
    mesh: Any = None,
    mesh_frame: str = "task",
    run_final_body: bool = True,
    mesh_quality: str = "draft",
    reject_tampering: bool = True,
    engine: str = "classic",
    final_check_solver: str = "auto",
) -> BenchmarkScore:
    """Jedna próba. Nigdy nie rzuca wyjątku (nieoczekiwany błąd = odrzucenie `internal_error`)."""
    t0 = time.perf_counter()
    res = BenchmarkScore(task_id=task.id, mesh_quality=str(mesh_quality))
    m: Dict[str, Any] = {}
    try:
        return _evaluate_one_inner(task, spec_or_dict, res, m, t0, mesh=mesh, mesh_frame=mesh_frame,
                                   run_final_body=run_final_body, mesh_quality=mesh_quality,
                                   reject_tampering=reject_tampering, engine=engine,
                                   final_check_solver=final_check_solver)
    except MemoryError:
        res.rejection_reasons.append("internal_error: MemoryError")
    except Exception as exc:  # ostatnia linia obrony: zgłoszenie nie może wywrócić ewaluatora
        res.rejection_reasons.append(f"internal_error: {type(exc).__name__}: {str(exc)[:200]}")
    res.passed = False
    m["passed"] = False
    res.components = _score_components(task, m)
    res.score = float(min(sum(res.components.values()), FAIL_SCORE_CAP))
    res.mean_attempt_score = res.score
    res.time_s = round(time.perf_counter() - t0, 2)
    return res


def _evaluate_one_inner(
    task: BenchmarkTask, spec_or_dict: Any, res: BenchmarkScore, m: Dict[str, Any], t0: float, *,
    mesh: Any, mesh_frame: str, run_final_body: bool, mesh_quality: str, reject_tampering: bool,
    engine: str = "classic", final_check_solver: str = "auto",
) -> BenchmarkScore:
    eng_policy = str(engine or "classic").strip().lower()
    if eng_policy not in ("classic", "v2"):
        raise ValueError(f"Nieznany silnik benchmarku engine={engine!r}; dozwolone: 'classic', 'v2'.")
    fc_solver_policy = str(final_check_solver or "auto").strip().lower()
    reasons: List[str] = res.rejection_reasons
    mq = str(mesh_quality or "draft").lower()
    if mq not in _FC_MAX_ELEMENTS:
        reasons.append(f"invalid_mesh_quality: {mesh_quality!r}")
        mq = "draft"
    res.mesh_quality = mq
    if mesh_frame not in ("task", "spec"):
        reasons.append(f"invalid_mesh_frame: {mesh_frame!r}")
        mesh_frame = "task"

    sub, raw, errs = _coerce_submission(task, spec_or_dict)
    reasons.extend(errs)
    _note_engine_limitation(res, sub)
    if sub is not None:
        res.engine_submitted = _engine_str(getattr(sub, "engine", None))
    if sub is not None:
        res.overridden_fields = _detect_overrides(task, sub, raw)
        if res.overridden_fields and reject_tampering:
            reasons.append("boundary_condition_tampering: " + ", ".join(res.overridden_fields))

    body = None
    spec = None
    if not errs:
        try:
            body = _load_mesh(mesh)
        except Exception as exc:
            reasons.append(f"invalid_mesh: {type(exc).__name__}: {str(exc)[:200]}")
        fatal = any(r.startswith("invalid_mesh") for r in reasons)
        if body is None and not fatal:
            if sub is None:
                reasons.append("no_submission: brak parametrów projektu i brak siatki")
            else:
                try:
                    spec = build_enforced_spec(task, sub, mesh_quality=mq)
                    spec.engine = eng_policy
                    from biotopo.engine.bionic_sdf import generate_bionic_mesh

                    res.engine_requested = _engine_str(getattr(spec, "engine", None))
                    with tempfile.TemporaryDirectory(prefix="biotop_bench_") as tmp:
                        body, _meta = generate_bionic_mesh(spec, Path(tmp))
                    _note_engine_provenance(res, _meta)
                    body = _load_mesh(body)
                except MemoryError:
                    reasons.append("generation_failed: MemoryError")
                    body = None
                except Exception as exc:
                    reasons.append(f"generation_failed: {type(exc).__name__}: {str(exc)[:240]}")
                    body = None
        elif body is not None:
            body = _mesh_in_spec_frame(task, body, mesh_frame)
            spec = build_enforced_spec(task, sub, mesh_quality=mq)
            spec.engine = eng_policy

    from biotopo.materials import get_material

    mat = get_material(task.material)
    if body is not None and (len(body.faces) == 0 or len(body.vertices) == 0):
        reasons.append("empty_mesh: siatka bez trójkątów")
        body = None

    fc: Optional[Dict[str, Any]] = None
    if body is not None:
        m["has_geometry"] = True
        bbox = np.asarray(task.bounding_box_mm, float)
        # --- topologia i fizyczna objętość
        shells: Optional[Dict[str, Any]] = None
        try:
            shells = _shell_analysis(body, bbox)
        except MemoryError:
            reasons.append("shell_analysis_failed: MemoryError")
        except Exception as exc:
            reasons.append(f"shell_analysis_failed: {type(exc).__name__}: {str(exc)[:200]}")
        wt = bool(body.is_watertight and body.is_winding_consistent)
        shells_ok = shells is not None
        if shells is not None:
            if shells["open_parts"] or shells["bad_winding"]:
                wt = False
            if shells["inverted"]:
                shells_ok = False
                reasons.append(f"inverted_shell: {shells['inverted']} powłok o odwróconej orientacji poza materiałem")
            if shells["volume_mm3"] is None or shells["volume_mm3"] <= 0.0:
                wt = False
                shells_ok = False
            n_comp = int(shells["components"])
            res.connected_components = n_comp
            m["connected_components"] = n_comp
            m["debris_ok"] = shells["dust_frac"] <= DEBRIS_MAX_FRAC
            if n_comp != 1:
                reasons.append(f"disconnected: {n_comp} znaczących części (wymagana 1)")
            if shells["dust_frac"] > DEBRIS_MAX_FRAC:
                reasons.append(f"debris: {100 * shells['dust_frac']:.1f} % objętości w drobnych odłamkach")
        m["shells_ok"] = shells_ok
        res.is_watertight = bool(wt and shells_ok)
        m["is_watertight"] = res.is_watertight
        if task.must_watertight and not wt:
            reasons.append("not_watertight: siatka nie jest szczelna / ma niespójne ściany")
        # --- obrys
        bnd = np.asarray(body.bounds, float)
        over = float(max(np.max(-bbox / 2.0 - bnd[0]), np.max(bnd[1] - bbox / 2.0), 0.0))
        res.envelope_overshoot_mm = round(over, 2)
        res.inside_envelope = bool(over <= task.envelope_tol_mm)
        m["inside_envelope"] = res.inside_envelope
        if not res.inside_envelope:
            reasons.append(f"outside_envelope: bryła wystaje poza obrys o {over:.1f} mm (tolerancja {task.envelope_tol_mm:g})")
        # --- keep-out i styk ze strefami (lokalne okna, bez rozszerzania stref)
        try:
            boxes = _zone_boxes_spec(task)
            contact: Dict[str, bool] = {}
            for kind in ("support", "load"):
                for name, b_lo, b_hi in boxes[kind]:
                    contact[name] = _zone_contact(body, b_lo, b_hi)
            excess_max, raw_max, deep_max = 0.0, 0.0, 0
            worst = ""
            for name, b_lo, b_hi in boxes["keep_out"]:
                vol_in, tol_vol, deep = _keepout_intrusion(body, b_lo, b_hi)
                vbox = max(float(np.prod(b_hi - b_lo)), 1e-9)
                excess = max(0.0, vol_in - tol_vol) / vbox
                if excess >= excess_max and (excess > 0.0 or not worst):
                    excess_max, worst = excess, name
                raw_max = max(raw_max, vol_in / vbox)
                deep_max = max(deep_max, deep)
            m["keep_out_intrusion_frac"] = float(excess_max)
            res.keep_out_intrusion_pct = round(100.0 * float(raw_max), 3)
            res.keep_out_clear = bool(not task.keep_out or (excess_max <= 0.0 and deep_max < MIN_CONTACT_VOXELS))
            if not res.keep_out_clear:
                reasons.append(f"keep_out_violated: materiał w strefie „{worst}” (nadmiar {100 * excess_max:.2f} % jej objętości ponad tolerancję {KEEP_OUT_TOLERANCE_MM:g} mm, {deep_max} wokseli głębiej niż {KEEP_OUT_DEEP_MM:g} mm)")
            missed = [k for k, ok in contact.items() if not ok]
            m["contact_frac"] = sum(contact.values()) / max(len(contact), 1)
            if missed:
                reasons.append("zones_not_touched: bryła nie przecina stref: " + ", ".join(missed))
        except MemoryError:
            reasons.append("geometry_check_failed: MemoryError")
        except Exception as exc:
            reasons.append(f"geometry_check_failed: {type(exc).__name__}: {str(exc)[:200]}")
        # --- masa (fizyczna objętość powłok × gęstość)
        mass_g: Optional[float] = None
        if shells is not None and shells["volume_mm3"] is not None and shells_ok:
            mass_g = float(shells["volume_mm3"]) * float(mat.density_kg_m3) * 1e-6
        # --- fizyka końcowej bryły
        if run_final_body and spec is not None:
            try:
                from biotopo.engine.final_check import run_final_check

                budget = _FC_MAX_ELEMENTS[mq]
                for _try in range(3):  # duża bryła może przekroczyć budżet wokseli: powiększ go (maks. ×4)
                    fc = run_final_check(
                        spec, body, h_mm=None, max_elements=budget,
                        temperature_uniform_k=float(task.temperature_delta_k) if task.temperature_delta_k else None,
                        self_weight=True, climate_loads=False,
                        engine=eng_policy,
                        final_check_solver=fc_solver_policy,
                    )
                    if str(fc.get("error", "")).startswith(("Za dużo elementów", "Siatka wokseli jest zbyt duża")):
                        budget *= 2
                        continue
                    break
                res.final_body_checked = True
            except MemoryError:
                reasons.append("final_check_failed: MemoryError")
            except Exception as exc:
                reasons.append(f"final_check_failed: {type(exc).__name__}: {str(exc)[:240]}")
            if fc is not None:
                res.final_check_engine_used = _engine_str(fc.get("engine_used"))
                res.final_check_solver_used = _engine_str(fc.get("final_check_solver_used") or fc.get("solver"))
                if fc.get("error"):
                    reasons.append(f"final_check_error: {str(fc['error'])[:240]}")
                else:
                    res.sf_p98 = _f(fc.get("sf_p98"))
                    res.sf_max_excl = _f(fc.get("sf_max_excl"))
                    res.load_path_ok = bool(fc.get("load_path_ok"))
                    res.thinnest_member_mm = _f(fc.get("thinnest_member_mm"))
                    res.voxel_mass_g = _f(fc.get("voxel_mass_g"))
                    m.update(sf_p98=res.sf_p98, sf_max_excl=res.sf_max_excl, load_path_ok=res.load_path_ok,
                             thinnest_member_mm=res.thinnest_member_mm)
                    if res.sf_p98 is None:
                        reasons.append("final_check_error: brak SF")
                    if not res.load_path_ok:
                        reasons.append("load_path: obciążenie nie ma drogi do podpór (strefa poza bryłą albo brak podpór)")
                    loads_info = fc.get("loads") or []
                    if int(fc.get("supports_nodes") or 0) <= 0 or any(int(li.get("nodes", 0)) <= 0 for li in loads_info):
                        reasons.append("fem_zones_empty: MES nie przypisał węzłów podporom albo polom obciążenia")
                    if task.temperature_delta_k:
                        res.temperature_applied = bool(fc.get("temperature"))
                        if not res.temperature_applied:
                            reasons.append("thermal_not_applied: final_check nie zastosował ΔT")
                    if float(fc.get("loose_volume_pct") or 0.0) > 1.0:
                        reasons.append(f"loose_voxel_islands: {fc.get('loose_volume_pct')} % objętości odłączone od głównej bryły")
                    global_fail = res.sf_p98 is not None and res.sf_p98 < task.min_sf
                    local_fail = res.sf_max_excl is not None and res.sf_max_excl < 1.0
                    if global_fail:
                        extra = ""
                        if local_fail:
                            extra = f"; także lokalny hotspot SF_max_excl {res.sf_max_excl:.2f} < 1"
                        reasons.append(f"global: SF_p98 {res.sf_p98:.2f} < {task.min_sf:g}{extra}")
                        res.strength_failure = "global"
                    elif local_fail and res.sf_p98 is not None:
                        reasons.append(
                            f"local_hotspot: SF_max_excl {res.sf_max_excl:.2f} < 1 "
                            f"(SF_p98 {res.sf_p98:.2f} ≥ {task.min_sf:g}; uplastycznienie poza podporami albo artefakt siatki)"
                        )
                        res.strength_failure = "local_hotspot"
                    if res.thinnest_member_mm is not None:
                        res.wall_thickness_ok = bool(res.thinnest_member_mm >= task.wall_gate_mm)
                        if not res.wall_thickness_ok:
                            reasons.append(
                                f"wall_too_thin: najcieńszy element ~{res.thinnest_member_mm:.2f} mm < {task.wall_gate_mm:.2f} mm")
                    if mass_g is not None and not _voxel_mass_ok(mass_g, res.voxel_mass_g):
                        reasons.append(
                            f"mass_inconsistent: masa z siatki {mass_g:.1f} g vs masa wokselowa MES {res.voxel_mass_g:.1f} g (rozbieżność > {100 * MASS_CROSS_CHECK_REL:.0f} %)")
        elif not run_final_body:
            reasons.append("physics_not_checked: run_final_body=False (zaliczenie wymaga MES)")
        if mass_g is None and res.voxel_mass_g is not None and shells_ok:
            mass_g = res.voxel_mass_g
        res.mass_g = mass_g
        m["mass_g"] = mass_g
        if mass_g is None:
            reasons.append("mass_unknown: nie da się policzyć masy")
        elif mass_g > task.max_mass_g:
            reasons.append(f"too_heavy: {mass_g:.1f} g > {task.max_mass_g:g} g")
        elif mass_g < task.min_mass_g:
            reasons.append(f"too_light: {mass_g:.1f} g < {task.min_mass_g:g} g (bryła zdegenerowana)")
    return _finish(task, res, m, t0)


# ====================================================================================== API publiczne
def _engine_str(value: Any) -> Optional[str]:
    """Krótka nazwa silnika/ścieżki do pochodzenia wyniku (None, gdy brak)."""
    if value is None:
        return None
    s = str(value).strip()
    return s[:64] if s else None


def _note_engine_provenance(res: BenchmarkScore, meta: Any) -> None:
    """Przepisuje pola silnika z metadanych `generate_bionic_mesh` (solver_meta) do wyniku."""
    if not isinstance(meta, Mapping):
        return
    if meta.get("engine_requested") is not None:
        res.engine_requested = _engine_str(meta.get("engine_requested"))
    res.engine_used = _engine_str(meta.get("engine_used"))
    res.engine_sdf_path = _engine_str(meta.get("engine_sdf_path"))
    reason = meta.get("engine_fallback_reason")
    res.engine_fallback_reason = None if reason is None else str(reason)[:240]


def _note_engine_limitation(res: BenchmarkScore, sub: Optional[Any]) -> None:
    """Flaga dla archetypów z listy `ENGINE_LIMITED_ARCHETYPES` (znane ograniczenie silnika w respektowaniu stref).

    Lista jest dziś pusta: `bionic_architecture` respektuje strefy od poprawki silnika (`6d1196e`/`8e84548`), więc flaga
    nie jest nadawana. Mechanizm zostaje na wypadek przyszłych ograniczeń: wpis do `ENGINE_LIMITED_ARCHETYPES`
    włącza flagę bez zmian w ewaluatorze. To flaga, nie przyczyna odrzucenia: sama flaga nie oblewa.
    """
    if sub is None:
        return
    arch = str(getattr(getattr(sub, "bionic", None), "archetype", "") or "")
    if arch in ENGINE_LIMITED_ARCHETYPES:
        res.known_engine_limitation = True
        res.engine_limitation = (
            f"known_engine_limitation: archetyp {arch} jest na liście ENGINE_LIMITED_ARCHETYPES "
            "(znane ograniczenie silnika w respektowaniu podpór, obciążeń lub keep_out). "
            "Wynik kontaktu ze strefami po generowaniu tym archetypem może być niewiarygodny."
        )


def _failed_attempt(task_id: str, reason: str, mesh_quality: str) -> BenchmarkScore:
    return BenchmarkScore(task_id=task_id, rejection_reasons=[reason], mesh_quality=mesh_quality)


def evaluate_benchmark_submission(
    task_id: str,
    spec_or_dict: Any,
    *,
    run_final_body: bool = True,
    mesh_quality: str = "draft",
    mesh: Any = None,
    mesh_frame: str = "task",
    reject_tampering: bool = True,
    k: int = 1,
    max_attempts: Optional[int] = None,
    variant_seed: Optional[int] = None,
    variant_attempt: int = 0,
    engine: str = "classic",
    final_check_solver: str = "auto",
) -> BenchmarkScore:
    """Oceń zgłoszenie dla zadania `task_id`.

    `variant_seed`: gdy podane, warunki brzegowe bierze z ukrytego wariantu
    `generate_task_variant(task_id, seed, attempt=variant_attempt)` (split ``test``), a nie z publicznego szablonu.
    Ziarna nie zapisujemy w wyniku; `variant_attempt` trafia do podpisanego wyniku.

    `spec_or_dict`: `BionicSpec`, słownik/JSON albo LISTA prób. `mesh` (opcjonalnie): gotowa siatka (`trimesh.Trimesh`
    lub ścieżka STL/PLY) w układzie zadania (`mesh_frame="task"`, początek w narożniku obrysu) albo BionicSpec
    (`"spec"`); wtedy potok generowania jest pomijany. Dla wielu prób `mesh` może być listą tej samej długości.

    Wiele prób (pass@k, best-of-n): budżet n = `max_attempts` (brakujące próby liczą się jako porażki, nadmiarowe są
    odrzucane i liczone w `attempts_truncated`) albo liczba podanych prób. Wymagane 1 ≤ k ≤ n (inaczej `ValueError`).
    Wynik: `score`/`passed` = najlepsza próba (best-of-n), `pass_at_1` = c/n, `mean_attempt_score` = średnia z n prób
    (ocena „single-attempt”), `pass_at_k` = nieobciążony estymator. Warunki zadania są zawsze narzucane.
    """
    task = (
        get_task(task_id)
        if variant_seed is None
        else generate_task_variant(task_id, variant_seed, attempt=int(variant_attempt))
    )
    mq = str(mesh_quality)
    multi = isinstance(spec_or_dict, (list, tuple)) and len(spec_or_dict) > 0
    attempts: List[Any] = list(spec_or_dict) if multi else [spec_or_dict]
    meshes: List[Any]
    input_error: Optional[str] = None
    if isinstance(mesh, (list, tuple)):
        meshes = list(mesh)
        if multi and len(meshes) != len(attempts):
            input_error = f"invalid_input: lista siatek ({len(meshes)}) i lista zgłoszeń ({len(attempts)}) mają różne długości"
        elif not multi:
            attempts = [spec_or_dict] * max(len(meshes), 1)
    else:
        meshes = [mesh] * len(attempts)
    n_given = len(attempts)
    n = int(max_attempts) if max_attempts is not None else n_given
    if not (1 <= n <= MAX_ATTEMPTS):
        raise ValueError(f"budżet prób n musi być w 1..{MAX_ATTEMPTS} (podano {n})")
    k = int(k)
    if not (1 <= k <= n):
        raise ValueError(f"pass@k wymaga 1 ≤ k ≤ n (k={k}, n={n})")
    if input_error:
        scores = [_failed_attempt(task.id, input_error, mq) for _ in range(n)]
        truncated = 0
    else:
        use = min(n_given, n)
        scores = [
            _evaluate_one(task, attempts[i], mesh=meshes[i], mesh_frame=mesh_frame, run_final_body=run_final_body,
                          mesh_quality=mq, reject_tampering=reject_tampering, engine=engine,
                          final_check_solver=final_check_solver)
            for i in range(use)
        ]
        truncated = max(0, n_given - n)
    padded = list(scores) + [_failed_attempt(task.id, "no_attempt: próba niewykonana (budżet n)", mq) for _ in range(n - len(scores))]
    best = max(scores, key=lambda s: (s.passed, s.score))
    c = sum(1 for s in padded if s.passed)
    best.attempts = n
    best.k = k
    best.pass_at_1 = c / n
    best.pass_at_k = pass_at_k_estimate(n, c, k)
    best.mean_attempt_score = float(sum(s.score for s in padded) / n)
    best.attempts_truncated = truncated
    best.attempt_scores = [round(s.score, 3) for s in padded]
    best.variant_attempt = int(variant_attempt)
    return best


def run_benchmark_suite(
    submissions: Mapping[str, Any],
    *,
    task_ids: Optional[Sequence[str]] = None,
    categories: Optional[Sequence[str]] = None,
    run_final_body: bool = True,
    mesh_quality: str = "draft",
    k: int = 1,
    attempts: int = 1,
    meshes: Optional[Mapping[str, Any]] = None,
    mesh_frame: str = "task",
    reject_tampering: bool = True,
    split: str = "dev",
    seed: Optional[int] = None,
    task_attempts: Optional[Mapping[str, int]] = None,
    engine: str = "classic",
    final_check_solver: str = "auto",
) -> "SuiteResult":
    """Oceń wiele zadań przy JEDNAKOWYM budżecie prób `attempts` (n) i `k` dla wszystkich zadań i modeli.

    `split="dev"` (domyślnie) = publiczne 25 zadań. `split="test"` wymaga `seed` i ocenia warianty liczbowe;
    ziarno nie trafia do wyniku.

    `submissions`: {task_id: zgłoszenie | lista prób}. Brak zgłoszenia = 0 (n porażek). Mianownik średnich to
    wszystkie zadania zakresu (`task_ids` / `categories`, domyślnie cały katalog), więc częściowy bieg nie wygrywa
    z pełnym. Nie uruchamiaj całości w wysokiej jakości na słabym sprzęcie — `draft` to kilka–kilkanaście sekund na zadanie.
    """
    attempts = int(attempts)
    k = int(k)
    if not (1 <= k <= attempts <= MAX_ATTEMPTS):
        raise ValueError(f"wymagane 1 ≤ k ≤ attempts ≤ {MAX_ATTEMPTS} (k={k}, attempts={attempts})")
    if split not in ("dev", "test"):
        raise ValueError(f"nieznany split {split!r} (dev|test)")
    if split == "test":
        if seed is None:
            raise ValueError("split 'test' wymaga ziarna (podaje je ewaluator; nie zapisujemy go w repozytorium)")
        tasks = build_split("test", seed)
        if task_ids is not None:
            wanted = {str(t).strip().upper() for t in task_ids}
            tasks = [t for t in tasks if t.id in wanted]
            missing = wanted - {t.id for t in tasks}
            if missing:
                raise KeyError(f"Nieznane zadanie BioTop-Bench: {sorted(missing)[0]!r}")
    else:
        tasks = list_tasks()
        if task_ids is not None:
            tasks = [get_task(str(t)) for t in task_ids]
    if categories is not None:
        for c in categories:
            if c not in CATEGORIES:
                raise KeyError(f"Nieznana kategoria: {c!r}")
        tasks = [t for t in tasks if t.category in set(categories)]
    results: Dict[str, BenchmarkScore] = {}
    for t in tasks:
        sub = submissions.get(t.id) if submissions else None
        mm = meshes.get(t.id) if meshes else None
        if sub is None and mm is None:
            r = _failed_attempt(t.id, "no_submission: brak zgłoszenia", mesh_quality)
            r.attempts, r.k, r.pass_at_1, r.pass_at_k, r.mean_attempt_score = attempts, k, 0.0, 0.0, 0.0
            r.attempt_scores = [0.0] * attempts
            results[t.id] = r
            continue
        results[t.id] = evaluate_benchmark_submission(
            t.id, sub, run_final_body=run_final_body, mesh_quality=mesh_quality, mesh=mm, mesh_frame=mesh_frame,
            reject_tampering=reject_tampering, k=k, max_attempts=attempts,
            variant_seed=seed if split == "test" else None,
            variant_attempt=int(task_attempts.get(t.id, 0)) if (split == "test" and task_attempts) else 0,
            engine=engine,
            final_check_solver=final_check_solver,
        )
    out = summarize_results(results, tasks)
    out.split = split
    return out


def summarize_results(results: Mapping[str, BenchmarkScore], tasks: Optional[Sequence[BenchmarkTask]] = None) -> SuiteResult:
    tasks = list(tasks) if tasks is not None else [get_task(i) for i in results]
    n = len(tasks)

    def mean(vals: Sequence[float]) -> float:
        return float(sum(vals) / n) if n else 0.0

    got = {t.id: results[t.id] for t in tasks if t.id in results}
    by_cat: Dict[str, Dict[str, float]] = {}
    for cat in CATEGORIES:
        ts = [t for t in tasks if t.category == cat]
        if not ts:
            continue
        sub = [got.get(t.id) for t in ts]
        by_cat[cat] = {
            "n": float(len(ts)),
            "pass_at_1": round(sum(s.pass_at_1 for s in sub if s) / len(ts), 4),
            "mean_attempt_score": round(sum(s.mean_attempt_score for s in sub if s) / len(ts), 3),
            "mean_score": round(sum(s.score for s in sub if s) / len(ts), 3),
            "pass_rate": round(sum(1.0 for s in sub if s and s.passed) / len(ts), 4),
        }
    return SuiteResult(
        results=dict(results), n_tasks=n, n_passed=sum(1 for s in got.values() if s.passed),
        mean_score=mean([s.score for s in got.values()]),
        mean_pass_at_k=mean([s.pass_at_k if s.pass_at_k is not None else 0.0 for s in got.values()]),
        by_category=by_cat,
        mean_pass_at_1=mean([s.pass_at_1 for s in got.values()]),
        mean_attempt_score=mean([s.mean_attempt_score for s in got.values()]),
    )


# ====================================================================================== wybór ziaren ukrytego splitu (opt-in)
def validate_seed(
    seed: int,
    *,
    mesh_quality: str = "draft",
    task_ids: Optional[Sequence[str]] = None,
    stop_on_fail: bool = False,
    per_task: bool = False,
    max_attempts: int = 8,
) -> Dict[str, Any]:
    """Czy ziarno `seed` daje split `test`, w którym KAŻDE znane rozwiązanie zalicza swój wariant?

    Zwraca {"seed", "valid", "tasks": {task_id: {"passed", "reasons", "sf_p98", "sf_max_excl", "mass_g"}}, "error"}.
    Przy `per_task=True` (K3) dla nieprzechodzących zadań szuka kolejnego podziarna (`attempt=1..max_attempts-1`)
    i zapisuje mapę `task_attempts: {task_id: attempt}`.
    """
    from biotopo.benchmarks.tasks_catalog import generate_task_variant

    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError(f"ziarno musi być liczbą całkowitą, jest {type(seed).__name__}")
    max_att = max(1, int(max_attempts))
    ids = [get_task(str(t)).id for t in task_ids] if task_ids is not None else [t.id for t in list_tasks()]
    report: Dict[str, Any] = {"seed": int(seed), "valid": True, "tasks": {}, "error": None}
    if per_task:
        report["task_attempts"] = {}
    for tid in ids:
        attempts_to_try = range(max_att) if per_task else (0,)
        last_entry: Optional[Dict[str, Any]] = None
        chosen_att = 0
        for att in attempts_to_try:
            try:
                variant = generate_task_variant(tid, int(seed), attempt=att)
            except Exception as exc:  # RuntimeError: wariant niespójny
                if not per_task:
                    report.update(valid=False, error=f"{tid}: wariant niespójny: {str(exc)[:160]}")
                    return report
                last_entry = {"passed": False, "reasons": [f"inconsistent_variant: {str(exc)[:160]}"],
                              "sf_p98": None, "sf_max_excl": None, "mass_g": None, "attempt": att}
                continue
            spec = variant.build_spec(known_solution_seed(tid), mesh_quality=str(mesh_quality))
            sc = evaluate_benchmark_submission(
                tid,
                spec,
                mesh_quality=mesh_quality,
                variant_seed=int(seed),
                variant_attempt=att,
            )
            last_entry = {
                "passed": sc.passed, "reasons": list(sc.rejection_reasons), "sf_p98": sc.sf_p98,
                "sf_max_excl": sc.sf_max_excl, "mass_g": None if sc.mass_g is None else round(sc.mass_g, 1),
            }
            if per_task:
                last_entry["attempt"] = att
            chosen_att = att
            if sc.passed:
                break
        assert last_entry is not None
        report["tasks"][tid] = last_entry
        if per_task:
            report["task_attempts"][tid] = chosen_att
        if not last_entry["passed"]:
            report["valid"] = False
            if stop_on_fail and not per_task:
                return report
    return report


def select_valid_seeds(
    candidate_seeds: Sequence[int],
    *,
    mesh_quality: str = "draft",
    task_ids: Optional[Sequence[str]] = None,
    return_reports: bool = False,
    per_task: bool = False,
    max_attempts: int = 8,
) -> Any:
    """Opt-in: z kandydatów zostawia ziarna, dla których każde znane rozwiązanie zalicza swój wariant `test`.

    Domyślnie liczy cały katalog (25 ocen na ziarno); `task_ids` zawęża zakres (testy, szybkie przeglądy).
    Przy `per_task=True` (K3) nieprzechodzące zadania otrzymują podziarno `attempt=k`.
    """
    if not isinstance(candidate_seeds, (list, tuple)) or not candidate_seeds:
        raise ValueError("candidate_seeds musi być niepustą listą liczb całkowitych")
    seen: List[int] = []
    for sd in candidate_seeds:
        if isinstance(sd, bool) or not isinstance(sd, int):
            raise TypeError(f"ziarno musi być liczbą całkowitą, jest {type(sd).__name__}")
        if sd not in seen:
            seen.append(int(sd))
    reports: Dict[int, Dict[str, Any]] = {}
    valid: List[int] = []
    for sd in seen:
        rep = validate_seed(
            sd,
            mesh_quality=mesh_quality,
            task_ids=task_ids,
            stop_on_fail=(not per_task),
            per_task=per_task,
            max_attempts=max_attempts,
        )
        reports[sd] = rep
        if rep["valid"]:
            valid.append(sd)
    return (valid, reports) if return_reports else valid

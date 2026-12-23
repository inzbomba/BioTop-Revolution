"""Memetic Genetic Algorithm for Bionic Topology Optimization (3D Density Crossover + Gene Evolution)."""

from __future__ import annotations

import math
import os
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from biotopo.models import BASE_CONSTRUCTION_MODES, BionicSpec, OrganicStroke


_COMPATIBLE_OPT_METHODS: Tuple[str, ...] = (
    "bone_remodeling",
    "sko_tree",
    "stress_constrained",
    "simp",
    "auto_supreme",
)

_COMPATIBLE_BIO_PATTERNS: Tuple[str, ...] = (
    "trabecular_bone",
    "gyroid",
    "voronoi_truss",
    "schwarz_d",
    "plant_venation",
    "bouligand_helicoid",
)

_VALID_BASE_PATTERNS: Tuple[str, ...] = (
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
)

_PATTERN_FAMILY_MAP: Dict[str, str] = {
    "gyroid": "tpms",
    "schwarz_d": "tpms",
    "schwarz_p": "tpms",
    "trabecular_bone": "trabecular_voronoi",
    "voronoi_truss": "trabecular_voronoi",
    "spinodoid": "trabecular_voronoi",
    "auxetic": "trabecular_voronoi",
    "plant_venation": "organic_branching",
    "arboreal_canopy": "organic_branching",
    "nautilus_spiral": "organic_branching",
    "bouligand_helicoid": "shell_laminate",
    "honeycomb_diatom": "shell_laminate",
    "euplectella_glass": "shell_laminate",
    "bamboo_nodes": "shell_laminate",
    "solid": "shell_laminate",
    "hybrid_mix": "hybrid",
    "auto_supreme": "hybrid",
}


def _pattern_family(bio_pattern: str) -> str:
    return _PATTERN_FAMILY_MAP.get(str(bio_pattern).strip().lower(), "other")


def _porosity_band(porosity: float) -> str:
    p = float(porosity)
    if p < 0.30:
        return "low"
    if p < 0.50:
        return "medium"
    return "high"


@dataclass
class _Individual:
    random_seed: int
    perturbation_strength: float
    spatial_dropout_rate: float
    volume_fraction: float
    cortical_shell_mm: float
    trabecular_scale_mm: float
    trabecular_porosity: float
    bionic_flair: float
    optimizer_method: str
    bio_pattern: str
    stroke_scales: List[float] = field(default_factory=list)
    initial_x_3d: Optional[np.ndarray] = None
    # Evaluated fields
    fitness: float = -1e9
    safety_factor: float = 0.0
    safety_surplus: float = -10.0
    compliance_mj: float = 1e6
    vf_used: float = 0.3
    kt_ratio: float = 2.0
    bionic_flair_stiffness: float = 0.0
    pareto_rank: int = 1
    crowding_distance: float = 0.0
    xphys_3d: Optional[np.ndarray] = None
    vm_stress_3d: Optional[np.ndarray] = None
    is_baseline: bool = False

    def objectives(self) -> Tuple[float, float, float, float]:
        """4 objectives to maximize: (safety_surplus, -vf_used, -kt_ratio, bionic_flair_stiffness)."""
        return (
            float(self.safety_surplus),
            -float(self.vf_used),
            -float(self.kt_ratio),
            float(self.bionic_flair_stiffness),
        )

    def niche(self) -> Tuple[str, str]:
        return (_pattern_family(self.bio_pattern), _porosity_band(self.trabecular_porosity))

    def signature(self) -> Tuple[Any, ...]:
        return (
            self.optimizer_method,
            self.bio_pattern,
            round(self.volume_fraction, 3),
            round(self.cortical_shell_mm, 2),
            round(self.trabecular_scale_mm, 2),
            round(self.bionic_flair, 2),
            self.random_seed,
        )


def _clamp(val: float, lo: float, hi: float) -> float:
    return float(max(lo, min(hi, val)))


def _apply_genome_to_spec(
    base_spec: BionicSpec,
    ind: _Individual,
    *,
    fast_surrogate: bool,
) -> BionicSpec:
    s = base_spec.model_copy(deep=True)
    s.optimizer.genetic_enabled = False
    s.optimizer.random_seed = int(ind.random_seed)
    s.optimizer.perturbation_strength = float(ind.perturbation_strength)
    s.optimizer.spatial_dropout_rate = float(ind.spatial_dropout_rate)
    s.optimizer.method = ind.optimizer_method  # type: ignore[assignment]

    s.bionic.volume_fraction = round(float(ind.volume_fraction), 3)
    s.bionic.cortical_shell_mm = round(float(ind.cortical_shell_mm), 2)
    s.bionic.trabecular_scale_mm = round(float(ind.trabecular_scale_mm), 2)
    s.bionic.trabecular_porosity = round(float(ind.trabecular_porosity), 3)
    s.bionic.bionic_flair = round(float(ind.bionic_flair), 2)
    s.bionic.bio_pattern = ind.bio_pattern  # type: ignore[assignment]

    if ind.stroke_scales and s.strokes:
        k = 0
        for st in s.strokes:
            if st.kind == "cutout":
                continue
            if k < len(ind.stroke_scales):
                sc = float(ind.stroke_scales[k])
                st.radius_start = round(_clamp(float(st.radius_start) * sc, 0.5, 5000.0), 2)
                st.radius_end = round(_clamp(float(st.radius_end) * sc, 0.4, 5000.0), 2)
            k += 1

    if fast_surrogate:
        s.bionic.hardware_profile = "local_fast"
        s.bionic.mesh_quality = "draft"
        s.bionic.exact_cad_booleans = False
        s.optimizer.max_iterations = 10
    return s


def _spatial_crossover_3d(
    x_a: Optional[np.ndarray],
    x_b: Optional[np.ndarray],
    child_vf: float,
    rng: np.random.Generator,
) -> Optional[np.ndarray]:
    """Blend two parent 3D density fields across a random smooth spatial plane."""
    if x_a is None or x_b is None or x_a.shape != x_b.shape or x_a.ndim != 3:
        return None
    nx, ny, nz = x_a.shape
    xs = np.linspace(-1.0, 1.0, nx, dtype=np.float32)
    ys = np.linspace(-1.0, 1.0, ny, dtype=np.float32)
    zs = np.linspace(-1.0, 1.0, nz, dtype=np.float32)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")

    n = rng.standard_normal(3)
    norm = float(np.linalg.norm(n))
    if norm < 1e-6:
        n = np.array([1.0, 0.0, 0.0])
    else:
        n = n / norm
    offset = float(rng.uniform(-0.25, 0.25))
    dist = n[0] * X + n[1] * Y + n[2] * Z - offset
    smooth_w = 0.24
    w_mask = 1.0 / (1.0 + np.exp(-np.clip(dist / smooth_w, -12.0, 12.0)))
    blended = w_mask * x_a + (1.0 - w_mask) * x_b
    out = np.clip(0.58 * blended + 0.42 * float(child_vf), 0.02, 0.98)
    return out.astype(np.float32)


def _assign_pareto_nsga2(inds: List[_Individual]) -> List[List[_Individual]]:
    """Assign NSGA-II non-dominated ranks (1-based) and crowding distances across 4 objectives."""
    n = len(inds)
    if n == 0:
        return []

    objs = [ind.objectives() for ind in inds]
    dom_count = [0] * n
    dominates: List[List[int]] = [[] for _ in range(n)]
    fronts_idx: List[List[int]] = [[]]

    for p in range(n):
        op = objs[p]
        for q in range(p + 1, n):
            oq = objs[q]
            p_ge_q = all(op[m] >= oq[m] for m in range(4))
            q_ge_p = all(oq[m] >= op[m] for m in range(4))
            p_gt_q = p_ge_q and any(op[m] > oq[m] for m in range(4))
            q_gt_p = q_ge_p and any(oq[m] > op[m] for m in range(4))
            if p_gt_q:
                dominates[p].append(q)
                dom_count[q] += 1
            elif q_gt_p:
                dominates[q].append(p)
                dom_count[p] += 1
        if dom_count[p] == 0:
            inds[p].pareto_rank = 1
            fronts_idx[0].append(p)

    rank_idx = 0
    while rank_idx < len(fronts_idx) and fronts_idx[rank_idx]:
        next_front: List[int] = []
        for p in fronts_idx[rank_idx]:
            for q in dominates[p]:
                dom_count[q] -= 1
                if dom_count[q] == 0:
                    inds[q].pareto_rank = rank_idx + 2
                    next_front.append(q)
        if next_front:
            fronts_idx.append(next_front)
        rank_idx += 1

    fronts: List[List[_Individual]] = []
    for f_idx in fronts_idx:
        if not f_idx:
            continue
        f_len = len(f_idx)
        dist = {i: 0.0 for i in f_idx}
        if f_len <= 2:
            for i in f_idx:
                dist[i] = float("inf")
        else:
            for m in range(4):
                ordered = sorted(f_idx, key=lambda idx: objs[idx][m])
                dist[ordered[0]] = float("inf")
                dist[ordered[-1]] = float("inf")
                span = objs[ordered[-1]][m] - objs[ordered[0]][m]
                if span > 1e-12:
                    for k in range(1, f_len - 1):
                        if math.isfinite(dist[ordered[k]]):
                            dist[ordered[k]] += (objs[ordered[k + 1]][m] - objs[ordered[k - 1]][m]) / span
        for i in f_idx:
            inds[i].crowding_distance = dist[i]
        fronts.append([inds[i] for i in f_idx])

    return fronts


def _safe_crowding(val: float) -> float:
    if not math.isfinite(float(val)):
        return 999.0
    return round(float(val), 4)


def _serialize_pareto_entry(ind: _Individual) -> Dict[str, Any]:
    pf, pb = ind.niche()
    return {
        "optimizer_method": ind.optimizer_method,
        "bio_pattern": ind.bio_pattern,
        "pattern_family": pf,
        "porosity_band": pb,
        "fitness": round(float(ind.fitness), 3),
        "safety_factor": round(float(ind.safety_factor), 2),
        "safety_surplus": round(float(ind.safety_surplus), 3),
        "vf_used": round(float(ind.vf_used), 4),
        "kt_ratio": round(float(ind.kt_ratio), 2),
        "bionic_flair": round(float(ind.bionic_flair), 2),
        "bionic_flair_stiffness": round(float(ind.bionic_flair_stiffness), 3),
        "compliance_mj": round(float(ind.compliance_mj), 2),
        "pareto_rank": int(ind.pareto_rank),
        "crowding_distance": _safe_crowding(ind.crowding_distance),
    }


def _update_map_elites(
    map_elites: Dict[Tuple[str, str], _Individual],
    candidates: List[_Individual],
) -> None:
    """Insert/replace MAP-Elites niche elites keyed by (pattern_family, porosity_band)."""
    for cand in candidates:
        niche = cand.niche()
        cur = map_elites.get(niche)
        if cur is None:
            map_elites[niche] = cand
            continue
        if cand.pareto_rank < cur.pareto_rank or (
            cand.pareto_rank == cur.pareto_rank and cand.fitness > cur.fitness + 1e-9
        ):
            map_elites[niche] = cand


def _compute_fitness(
    sf: float,
    target_sf: float,
    vf_used: float,
    compliance_mj: float,
    kt_ratio: float,
    c_ref: float,
) -> float:
    if sf < target_sf:
        sf_term = -35.0 * (((target_sf - sf) / max(target_sf, 0.5)) ** 1.5)
    else:
        sf_term = 4.0 * math.log1p(min(sf - target_sf, 3.0))

    mass_term = 18.0 * (1.0 - _clamp(vf_used, 0.05, 0.95))
    stiff_term = 8.0 * min(3.0, c_ref / max(compliance_mj, 1e-6))
    uniformity_penalty = -1.5 * max(0.0, kt_ratio - 1.8)
    return round(float(sf_term + mass_term + stiff_term + uniformity_penalty), 4)


def _ga_eval_task(task: Tuple[BionicSpec, Optional[np.ndarray]]) -> Dict[str, Any]:
    """Evaluate ONE individual (fast Hex8 FEM surrogate). Module-level so it can run in a worker process.

    The result depends only on ``task`` (the spec carries the per-individual ``optimizer.random_seed`` and the FEM seeds its own
    ``np.random.default_rng``), never on the process or on the order of execution - which is what makes the GA
    deterministic independently of ``max_workers``.
    """
    from biotopo.engine.topo_solver import build_fem_metrics, run_fem_analysis_and_optimization

    eval_spec, initial_x_3d = task
    # pyamg (AMG preconditioner of the FEM CG solve) draws its spectral-radius start vector from the *global* numpy RNG,
    # which made two identical evaluations differ in the last digits. Seed it per individual and restore the caller's state,
    # so an evaluation is a pure function of (spec, initial_x_3d) in any process and in any order.
    rng_state = np.random.get_state()
    try:
        np.random.seed(int(getattr(eval_spec.optimizer, "random_seed", 42)) % (2**32))
        fem_res, dims = run_fem_analysis_and_optimization(
            eval_spec,
            _initial_x_3d=initial_x_3d,
            _fast_ga_eval=True,
        )
        metrics = build_fem_metrics(eval_spec, fem_res, *dims)
    finally:
        np.random.set_state(rng_state)
    x3d = fem_res.xphys.reshape(dims).astype(np.float32)
    vm_raw = getattr(fem_res, "vm_stress", None)
    vm3d = vm_raw.reshape(dims).astype(np.float32) if vm_raw is not None else None
    return {"metrics": metrics, "x3d": x3d, "vm3d": vm3d, "dims": tuple(int(d) for d in dims)}


def _resolve_ga_workers(max_workers: Optional[int]) -> int:
    """Effective worker count: explicit argument > ``BIOTOP_GA_WORKERS`` > 1 (sequential by default).

    Parallelism is opt-in: scripts without an ``if __name__ == "__main__"`` guard would re-run entirely in every pool
    worker. Always 1 in any multiprocessing child process (no nested pools) and in frozen (PyInstaller) builds.
    """
    n: Optional[int] = None
    if max_workers is not None:
        n = int(max_workers)
    else:
        env = os.environ.get("BIOTOP_GA_WORKERS", "").strip()
        if env:
            try:
                n = int(env)
            except ValueError:
                n = None
    if n is None:
        n = 1
    if getattr(sys, "frozen", False):
        return 1
    try:
        import multiprocessing as _mp

        if _mp.parent_process() is not None or _mp.current_process().daemon:
            return 1
    except Exception:
        pass
    return max(1, int(n))


class _EvalPool:
    """Order-preserving evaluator: ``ProcessPoolExecutor`` when ``workers > 1``, in-process otherwise.

    * ``map`` returns results in task order, so callers apply them exactly as a sequential loop would.
    * Any failure of the pool path (broken pool, pickling error, OS limits, an exception inside a worker) falls back to
      evaluating the whole batch sequentially in-process and disables the pool for the rest of the run (``fell_back``).
    * Start method: ``forkserver`` (Python 3.14 default on Linux; fork-safe with threads) preloaded with the FEM modules,
      else ``spawn``. Workers inherit ``sys.path`` / ``PYTHONPATH`` of the parent.
    """

    def __init__(self, workers: int) -> None:
        self.workers = max(1, int(workers))
        self.fell_back = False
        self._executor: Any = None

    def _ensure_executor(self) -> Any:
        if self._executor is None:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor

            methods = mp.get_all_start_methods()
            method = "forkserver" if "forkserver" in methods else "spawn"
            ctx = mp.get_context(method)
            if method == "forkserver":
                try:
                    ctx.set_forkserver_preload(["biotopo.engine.topo_solver", "biotopo.engine.genetic"])
                except Exception:
                    pass
            self._executor = ProcessPoolExecutor(max_workers=self.workers, mp_context=ctx)
        return self._executor

    def map(self, tasks: List[Tuple[BionicSpec, Optional[np.ndarray]]]) -> List[Dict[str, Any]]:
        if self.workers > 1 and len(tasks) > 1 and not self.fell_back:
            try:
                executor = self._ensure_executor()
                return list(executor.map(_ga_eval_task, tasks))
            except Exception:
                self.fell_back = True
                self.close()
        return [_ga_eval_task(t) for t in tasks]

    def close(self) -> None:
        ex, self._executor = self._executor, None
        if ex is not None:
            try:
                ex.shutdown(wait=True, cancel_futures=True)
            except Exception:
                pass

    def __enter__(self) -> "_EvalPool":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def run_genetic_topology_evolution(
    spec: BionicSpec,
    return_top_k: int = 1,
    progress_cb: Optional[Callable[[str], None]] = None,
    max_workers: Optional[int] = None,
) -> Dict[str, Any]:
    """Evolve bionic parameters & 3D density fields across generations using fast Hex8 FEM evaluation.

    D7: the individuals of a generation are evaluated in parallel (``ProcessPoolExecutor``, ``max_workers``; default
    ``BIOTOP_GA_WORKERS`` or ``min(4, cpu_count)``, ``1`` = sequential). Genomes, children and the random stream are
    generated sequentially in the parent first and the results are applied in the original order, so the outcome is
    identical for every ``max_workers`` (each individual carries its own ``optimizer.random_seed``).
    """
    t0 = time.perf_counter()
    pop_size = int(getattr(spec.optimizer, "ga_population_size", 6))
    generations = int(getattr(spec.optimizer, "ga_generations", 3))
    mut_rate = float(getattr(spec.optimizer, "ga_mutation_rate", 0.25))
    base_seed = int(getattr(spec.optimizer, "random_seed", 42))
    target_sf = float(getattr(spec.optimizer, "target_safety_factor", 2.0))

    rng = np.random.default_rng(base_seed + 1017)

    fw_enabled = bool(getattr(getattr(spec.bionic, "formwork", None), "enabled", False))
    solid_locked = str(getattr(spec.bionic, "print_structure_mode", "auto")) == "solid_slicer"
    allow_pattern_evo = (not fw_enabled) and (not solid_locked)

    opt_pool = list(_COMPATIBLE_OPT_METHODS)
    if spec.optimizer.method not in opt_pool:
        opt_pool.append(spec.optimizer.method)
    pat_pool = list(_COMPATIBLE_BIO_PATTERNS)
    if spec.bionic.bio_pattern not in pat_pool:
        pat_pool.append(spec.bionic.bio_pattern)

    non_cutout_strokes = [st for st in (spec.strokes or []) if st.kind != "cutout"]
    n_strokes = len(non_cutout_strokes)

    base_vf = float(spec.bionic.volume_fraction)
    base_cort = float(spec.bionic.cortical_shell_mm)
    base_scale = float(spec.bionic.trabecular_scale_mm)
    base_por = float(spec.bionic.trabecular_porosity)
    base_flair = float(spec.bionic.bionic_flair)
    base_pert = float(getattr(spec.optimizer, "perturbation_strength", 0.15))
    base_drop = float(getattr(spec.optimizer, "spatial_dropout_rate", 0.10))

    def _make_baseline() -> _Individual:
        return _Individual(
            random_seed=base_seed,
            perturbation_strength=base_pert,
            spatial_dropout_rate=base_drop,
            volume_fraction=base_vf,
            cortical_shell_mm=base_cort,
            trabecular_scale_mm=base_scale,
            trabecular_porosity=base_por,
            bionic_flair=base_flair,
            optimizer_method=str(spec.optimizer.method),
            bio_pattern=str(spec.bionic.bio_pattern),
            stroke_scales=[1.0] * n_strokes,
            is_baseline=True,
        )

    def _make_random_neighbor() -> _Individual:
        return _Individual(
            random_seed=int(rng.integers(1, 999999)),
            perturbation_strength=round(_clamp(float(rng.uniform(0.08, 0.45)), 0.0, 0.8), 3),
            spatial_dropout_rate=round(_clamp(float(rng.uniform(0.0, 0.25)), 0.0, 0.4), 3),
            volume_fraction=round(_clamp(base_vf * float(rng.uniform(0.78, 1.22)), 0.10, 0.78), 3),
            cortical_shell_mm=round(_clamp(base_cort * float(rng.uniform(0.75, 1.25)), 0.8, 12.0), 2),
            trabecular_scale_mm=round(_clamp(base_scale * float(rng.uniform(0.70, 1.30)), 2.5, 40.0), 2),
            trabecular_porosity=round(_clamp(float(rng.uniform(0.18, 0.72)), 0.0, 0.85), 3),
            bionic_flair=round(_clamp(base_flair + float(rng.uniform(-0.20, 0.20)), 0.0, 1.0), 2),
            optimizer_method=str(rng.choice(opt_pool)) if allow_pattern_evo else str(spec.optimizer.method),
            bio_pattern=str(rng.choice(pat_pool)) if allow_pattern_evo else str(spec.bionic.bio_pattern),
            stroke_scales=[round(float(rng.uniform(0.82, 1.22)), 3) for _ in range(n_strokes)],
        )

    eval_count = 0
    c_ref_box = [None]  # Reference compliance from baseline
    eval_pool = _EvalPool(_resolve_ga_workers(max_workers))

    def _apply_eval(ind: _Individual, res: Dict[str, Any]) -> None:
        """Fold one FEM result into the individual (parent process, strictly in submission order)."""
        nonlocal eval_count
        metrics = res["metrics"]
        eval_count += 1

        sf = float(metrics.get("safety_factor", 1.0))
        comp = float(metrics.get("compliance_mJ", 1.0))
        kt = float(metrics.get("fem_kt_ratio", 2.0))
        x3d = res["x3d"]
        vm3d = res["vm3d"]
        vf_used = float(np.mean(x3d > 0.35)) if x3d.size > 0 else float(ind.volume_fraction)

        if c_ref_box[0] is None:
            c_ref_box[0] = max(comp, 1e-6)
        c_ref = float(c_ref_box[0])
        stiffness_norm = min(3.0, c_ref / max(comp, 1e-6))

        ind.safety_factor = sf
        ind.safety_surplus = round(float(sf - target_sf), 4)
        ind.compliance_mj = comp
        ind.vf_used = round(vf_used, 4)
        ind.kt_ratio = kt
        ind.bionic_flair_stiffness = round(
            float(stiffness_norm * (0.65 + 0.35 * _clamp(ind.bionic_flair, 0.0, 1.0))),
            4,
        )
        ind.xphys_3d = x3d
        ind.vm_stress_3d = vm3d
        ind.fitness = _compute_fitness(sf, target_sf, vf_used, comp, kt, c_ref)

    def _evaluate_many(inds: List[_Individual]) -> None:
        """Evaluate all not-yet-evaluated individuals (in parallel when the pool allows) and apply in list order."""
        todo = [ind for ind in inds if not (ind.xphys_3d is not None and ind.fitness > -1e8)]
        if not todo:
            return
        tasks = [(_apply_genome_to_spec(spec, ind, fast_surrogate=True), ind.initial_x_3d) for ind in todo]
        for ind, res in zip(todo, eval_pool.map(tasks)):
            _apply_eval(ind, res)

    def _tournament_select(pop: List[_Individual], k: int = 3) -> _Individual:
        idx = rng.choice(len(pop), size=min(k, len(pop)), replace=False)
        cands = [pop[int(i)] for i in idx]
        return min(
            cands,
            key=lambda c: (int(c.pareto_rank), -float(c.crowding_distance), -float(c.fitness)),
        )

    def _crossover(p1: _Individual, p2: _Individual) -> _Individual:
        alpha = 0.20

        def _blx(a: float, b: float, lo: float, hi: float) -> float:
            mn, mx = min(a, b), max(a, b)
            span = mx - mn
            return _clamp(float(rng.uniform(mn - alpha * span, mx + alpha * span)), lo, hi)

        c_vf = round(_blx(p1.volume_fraction, p2.volume_fraction, 0.10, 0.78), 3)
        c_scales = [
            round(_blx(s1, s2, 0.78, 1.25), 3)
            for s1, s2 in zip(p1.stroke_scales, p2.stroke_scales)
        ]
        child_x = _spatial_crossover_3d(p1.xphys_3d, p2.xphys_3d, c_vf, rng)
        return _Individual(
            random_seed=int(rng.integers(1, 999999)),
            perturbation_strength=round(_blx(p1.perturbation_strength, p2.perturbation_strength, 0.05, 0.50), 3),
            spatial_dropout_rate=round(_blx(p1.spatial_dropout_rate, p2.spatial_dropout_rate, 0.0, 0.30), 3),
            volume_fraction=c_vf,
            cortical_shell_mm=round(_blx(p1.cortical_shell_mm, p2.cortical_shell_mm, 0.8, 14.0), 2),
            trabecular_scale_mm=round(_blx(p1.trabecular_scale_mm, p2.trabecular_scale_mm, 2.5, 45.0), 2),
            trabecular_porosity=round(_blx(p1.trabecular_porosity, p2.trabecular_porosity, 0.10, 0.80), 3),
            bionic_flair=round(_blx(p1.bionic_flair, p2.bionic_flair, 0.0, 1.0), 2),
            optimizer_method=p1.optimizer_method if rng.random() < 0.5 else p2.optimizer_method,
            bio_pattern=p1.bio_pattern if rng.random() < 0.5 else p2.bio_pattern,
            stroke_scales=c_scales,
            initial_x_3d=child_x,
        )

    def _mutate(ind: _Individual, gen_idx: int) -> None:
        eff_rate = mut_rate * (1.0 - 0.35 * gen_idx / max(1, generations))
        if rng.random() < eff_rate:
            ind.volume_fraction = round(_clamp(ind.volume_fraction * float(rng.normal(1.0, 0.10)), 0.10, 0.78), 3)
        if rng.random() < eff_rate:
            ind.cortical_shell_mm = round(_clamp(ind.cortical_shell_mm * float(rng.normal(1.0, 0.12)), 0.8, 14.0), 2)
        if rng.random() < eff_rate:
            ind.trabecular_scale_mm = round(_clamp(ind.trabecular_scale_mm * float(rng.normal(1.0, 0.15)), 2.5, 45.0), 2)
        if rng.random() < eff_rate:
            ind.trabecular_porosity = round(_clamp(ind.trabecular_porosity + float(rng.normal(0.0, 0.08)), 0.10, 0.80), 3)
        if rng.random() < eff_rate:
            ind.bionic_flair = round(_clamp(ind.bionic_flair + float(rng.normal(0.0, 0.10)), 0.0, 1.0), 2)
        if rng.random() < eff_rate:
            ind.perturbation_strength = round(_clamp(ind.perturbation_strength + float(rng.normal(0.0, 0.08)), 0.05, 0.55), 3)
            ind.spatial_dropout_rate = round(_clamp(ind.spatial_dropout_rate + float(rng.normal(0.0, 0.05)), 0.0, 0.32), 3)
        if allow_pattern_evo and rng.random() < eff_rate * 0.65:
            ind.optimizer_method = str(rng.choice(opt_pool))
        if allow_pattern_evo and rng.random() < eff_rate * 0.65:
            ind.bio_pattern = str(rng.choice(pat_pool))
        for si in range(len(ind.stroke_scales)):
            if rng.random() < eff_rate:
                ind.stroke_scales[si] = round(_clamp(ind.stroke_scales[si] * float(rng.normal(1.0, 0.08)), 0.78, 1.25), 3)
        ind.random_seed = int(rng.integers(1, 999999))

    # Generation 1
    population: List[_Individual] = [_make_baseline()] + [
        _make_random_neighbor() for _ in range(max(3, pop_size - 1))
    ]
    try:
        _evaluate_many(population)
    except BaseException:
        eval_pool.close()
        raise

    baseline_fitness = float(population[0].fitness)
    history: List[Dict[str, Any]] = []
    archive: List[_Individual] = list(population)
    map_elites: Dict[Tuple[str, str], _Individual] = {}

    for gen in range(1, generations + 1):
        _assign_pareto_nsga2(population)
        _update_map_elites(map_elites, population)
        population.sort(key=lambda c: c.fitness, reverse=True)
        best = population[0]
        mean_fit = float(np.mean([c.fitness for c in population]))
        history.append(
            {
                "generation": gen,
                "best_fitness": round(best.fitness, 3),
                "mean_fitness": round(mean_fit, 3),
                "best_sf": round(best.safety_factor, 2),
                "best_vf": round(best.vf_used, 3),
                "best_method": best.optimizer_method,
                "best_pattern": best.bio_pattern,
                "pareto_front_size": sum(1 for c in population if c.pareto_rank == 1),
                "map_elites_niches": len(map_elites),
            }
        )
        if progress_cb:
            progress_cb(
                f"GA pokolenie {gen}/{generations}: best fitness={best.fitness:.2f} (SF={best.safety_factor:.2f}, {best.bio_pattern})"
            )
        if gen >= generations:
            break

        # Preserve top scalar fitness elite + most diverse Pareto rank-1 elite
        next_pop: List[_Individual] = [population[0]]
        if pop_size >= 2 and len(population) >= 2:
            pareto_cands = sorted(
                population[1:],
                key=lambda c: (int(c.pareto_rank), -float(c.crowding_distance), -float(c.fitness)),
            )
            next_pop.append(pareto_cands[0])
        # Breed the whole generation first (sequential, shared RNG stream), then evaluate it as one parallel batch
        children: List[_Individual] = []
        while len(next_pop) + len(children) < pop_size:
            p1 = _tournament_select(population)
            p2 = _tournament_select(population)
            child = _crossover(p1, p2)
            _mutate(child, gen)
            children.append(child)
        try:
            _evaluate_many(children)
        except BaseException:
            eval_pool.close()
            raise
        next_pop.extend(children)
        archive.extend(children)
        population = next_pop

    eval_pool.close()
    fronts = _assign_pareto_nsga2(archive)
    map_elites.clear()
    _update_map_elites(map_elites, archive)

    archive.sort(key=lambda c: c.fitness, reverse=True)
    champion = archive[0]

    # Pick distinct top-k individuals prioritizing distinct Pareto rank-1 + MAP-Elites niches
    target_k = max(1, return_top_k)
    top_inds: List[_Individual] = [champion]
    seen_sigs = {champion.signature()}
    seen_niches = {champion.niche()}

    pareto_pool = sorted(
        fronts[0] if fronts else archive,
        key=lambda c: (float(c.fitness), float(c.crowding_distance)),
        reverse=True,
    )
    me_pool = sorted(
        map_elites.values(),
        key=lambda c: (-int(c.pareto_rank), float(c.fitness)),
        reverse=True,
    )

    for pool, require_new_niche in (
        (pareto_pool, True),
        (me_pool, True),
        (pareto_pool, False),
        (archive, False),
    ):
        for cand in pool:
            if len(top_inds) >= target_k:
                break
            sig = cand.signature()
            niche = cand.niche()
            if sig in seen_sigs:
                continue
            if require_new_niche and niche in seen_niches:
                continue
            seen_sigs.add(sig)
            seen_niches.add(niche)
            top_inds.append(cand)
        if len(top_inds) >= target_k:
            break

    while len(top_inds) < target_k:
        top_inds.append(champion)

    top_specs_payload: List[Dict[str, Any]] = []
    for idx_t, ind_t in enumerate(top_inds):
        sp_t = _apply_genome_to_spec(spec, ind_t, fast_surrogate=False)
        pf, pb = ind_t.niche()
        top_specs_payload.append(
            {
                "rank": idx_t + 1,
                "spec": sp_t,
                "xphys_3d": ind_t.xphys_3d,
                "fitness": round(ind_t.fitness, 3),
                "safety_factor": round(ind_t.safety_factor, 2),
                "vf_used": round(ind_t.vf_used, 3),
                "compliance_mj": round(ind_t.compliance_mj, 2),
                "kt_ratio": round(ind_t.kt_ratio, 2),
                "pareto_rank": int(ind_t.pareto_rank),
                "crowding_distance": _safe_crowding(ind_t.crowding_distance),
                "niche": {"pattern_family": pf, "porosity_band": pb},
                "optimizer_method": ind_t.optimizer_method,
                "bio_pattern": ind_t.bio_pattern,
            }
        )

    champion_spec = _apply_genome_to_spec(spec, champion, fast_surrogate=False)
    denom = max(abs(baseline_fitness), 1.0)
    improvement_pct = round(((champion.fitness - baseline_fitness) / denom) * 100.0, 2)

    pareto_front_payload: List[Dict[str, Any]] = []
    seen_pf_sigs = set()
    for ind_pf in pareto_pool:
        sig = ind_pf.signature()
        if sig in seen_pf_sigs:
            continue
        seen_pf_sigs.add(sig)
        pareto_front_payload.append(_serialize_pareto_entry(ind_pf))

    map_elites_grid: Dict[str, Dict[str, Any]] = {}
    for (pf, pb), ind_me in sorted(map_elites.items()):
        map_elites_grid[f"{pf}:{pb}"] = _serialize_pareto_entry(ind_me)

    genetic_report = {
        "enabled": True,
        "population_size": pop_size,
        "generations": generations,
        "mutation_rate": round(mut_rate, 2),
        "evaluations_count": int(eval_count),
        "elapsed_sec": round(time.perf_counter() - t0, 2),
        "parallel_workers": 1 if eval_pool.fell_back else int(eval_pool.workers),
        "parallel_fallback": bool(eval_pool.fell_back),
        "baseline_fitness": round(baseline_fitness, 3),
        "best_fitness": round(champion.fitness, 3),
        "improvement_pct": improvement_pct,
        "winner_method": champion.optimizer_method,
        "winner_bio_pattern": champion.bio_pattern,
        "champion_summary": (
            f"method={champion.optimizer_method}, pattern={champion.bio_pattern}, "
            f"VF={champion.volume_fraction:.2f}, SF={champion.safety_factor:.2f}, "
            f"seed={champion.random_seed}"
        ),
        "pareto_front": pareto_front_payload,
        "map_elites_niches_filled": int(len(map_elites_grid)),
        "map_elites_grid": map_elites_grid,
        "history": history,
    }

    return {
        "champion_spec": champion_spec,
        "champion_xphys_3d": champion.xphys_3d,
        "top_specs": top_specs_payload,
        "genetic_report": genetic_report,
    }


def _stress_weighted_spatial_crossover_3d(
    x_a: Optional[np.ndarray],
    vm_a: Optional[np.ndarray],
    x_b: Optional[np.ndarray],
    vm_b: Optional[np.ndarray],
    weight_a: float,
    rng: np.random.Generator,
    bias_mode: str = "balanced",
) -> Optional[np.ndarray]:
    """Stress-weighted 3D spatial crossover preserving high-VM load paths & crisp voids without uniform void fog."""
    if x_a is None or x_b is None or x_a.ndim != 3 or x_b.ndim != 3:
        return None
    xa = np.asarray(x_a, dtype=np.float32)
    xb = np.asarray(x_b, dtype=np.float32)
    vma = np.asarray(vm_a, dtype=np.float32) if vm_a is not None else np.ones_like(xa, dtype=np.float32)
    vmb = np.asarray(vm_b, dtype=np.float32) if vm_b is not None else np.ones_like(xb, dtype=np.float32)

    if xb.shape != xa.shape:
        from scipy.ndimage import zoom

        factors = tuple(xa.shape[ax] / max(xb.shape[ax], 1) for ax in range(3))
        xb = zoom(xb, factors, order=1).astype(np.float32)
        vmb = zoom(vmb, factors, order=1).astype(np.float32)
    if vma.shape != xa.shape:
        vma = np.ones_like(xa, dtype=np.float32)
    if vmb.shape != xa.shape:
        vmb = np.ones_like(xa, dtype=np.float32)

    nx, ny, nz = xa.shape
    xs = np.linspace(-1.0, 1.0, nx, dtype=np.float32)
    ys = np.linspace(-1.0, 1.0, ny, dtype=np.float32)
    zs = np.linspace(-1.0, 1.0, nz, dtype=np.float32)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")

    n = rng.standard_normal(3)
    norm = float(np.linalg.norm(n))
    n = np.array([1.0, 0.0, 0.0]) if norm < 1e-6 else (n / norm)
    w_a = _clamp(float(weight_a), 0.05, 0.95)
    offset = float(rng.uniform(-0.22, 0.22)) - 0.35 * (w_a - 0.5)
    dist = n[0] * X + n[1] * Y + n[2] * Z - offset
    w_plane = 1.0 / (1.0 + np.exp(-np.clip(dist / 0.22, -12.0, 12.0)))

    p95_a = max(float(np.percentile(vma, 95)), 1e-4)
    p95_b = max(float(np.percentile(vmb, 95)), 1e-4)
    sa = np.clip(vma / p95_a, 0.0, 2.5)
    sb = np.clip(vmb / p95_b, 0.0, 2.5)

    wa_vox = w_a * (0.35 + 0.65 * w_plane) * (0.45 + sa * np.clip(xa, 0.05, 1.0))
    wb_vox = (1.0 - w_a) * (0.35 + 0.65 * (1.0 - w_plane)) * (0.45 + sb * np.clip(xb, 0.05, 1.0))
    alpha = wa_vox / np.maximum(wa_vox + wb_vox, 1e-8)
    blended = alpha * xa + (1.0 - alpha) * xb

    # Preserve high Von Mises load paths from both parents & crisp voids (zero uniform fog)
    high_path = np.maximum(
        np.where((xa > 0.45) & (sa > 0.80), xa, 0.0),
        np.where((xb > 0.45) & (sb > 0.80), xb, 0.0),
    )
    blended = np.where(high_path > 0.0, np.maximum(blended, 0.88 * high_path), blended)

    both_void = (xa < 0.16) & (xb < 0.16)
    blended = np.where(both_void, np.minimum(blended, 0.5 * (xa + xb)), blended)

    if bias_mode == "stiff":
        blended = np.where(blended > 0.28, np.clip(blended * 1.12, 0.0, 0.99), blended * 0.90)
    elif bias_mode == "light":
        blended = np.where(
            high_path > 0.0,
            blended,
            np.where((sa + sb) < 0.85, blended * 0.72, blended * 0.92),
        )

    return np.clip(blended, 0.01, 0.99).astype(np.float32)


def _merge_hybrid_mixes(
    spec_a: BionicSpec,
    spec_b: BionicSpec,
    weight_a: float,
) -> Tuple[str, List[str], str, List[str]]:
    """Merge distinct bio_patterns_mix and construction_modes_mix into 'hybrid_mix'."""
    valid_patterns = set(_VALID_BASE_PATTERNS)
    valid_modes = set(BASE_CONSTRUCTION_MODES)

    def _collect_patterns(sp: BionicSpec) -> List[str]:
        mix = [p for p in (getattr(sp.bionic, "bio_patterns_mix", None) or []) if p in valid_patterns]
        if mix:
            return mix
        pat = str(sp.bionic.bio_pattern)
        return [pat] if pat in valid_patterns else []

    def _collect_modes(sp: BionicSpec) -> List[str]:
        mix = [m for m in (getattr(sp.bionic, "construction_modes_mix", None) or []) if m in valid_modes]
        if mix:
            return mix
        mode = str(sp.bionic.construction_mode)
        return [mode] if mode in valid_modes else []

    pat_order = (_collect_patterns(spec_a) + _collect_patterns(spec_b)) if weight_a >= 0.5 else (
        _collect_patterns(spec_b) + _collect_patterns(spec_a)
    )
    merged_patterns = list(dict.fromkeys(pat_order))
    if len(merged_patterns) >= 2:
        out_pattern = "hybrid_mix"
        out_patterns_mix = merged_patterns
    elif len(merged_patterns) == 1:
        out_pattern = merged_patterns[0]
        out_patterns_mix = []
    else:
        dom = spec_a if weight_a >= 0.5 else spec_b
        out_pattern = str(dom.bionic.bio_pattern)
        out_patterns_mix = list(getattr(dom.bionic, "bio_patterns_mix", []) or [])

    mode_order = (_collect_modes(spec_a) + _collect_modes(spec_b)) if weight_a >= 0.5 else (
        _collect_modes(spec_b) + _collect_modes(spec_a)
    )
    merged_modes = list(dict.fromkeys(mode_order))
    if len(merged_modes) >= 2:
        out_mode = "hybrid_mix"
        out_modes_mix = merged_modes
    elif len(merged_modes) == 1:
        out_mode = merged_modes[0]
        out_modes_mix = []
    else:
        dom = spec_a if weight_a >= 0.5 else spec_b
        out_mode = str(dom.bionic.construction_mode)
        out_modes_mix = list(getattr(dom.bionic, "construction_modes_mix", []) or [])

    return out_pattern, out_patterns_mix, out_mode, out_modes_mix


def _prepare_fast_eval_spec(spec: BionicSpec) -> BionicSpec:
    s = spec.model_copy(deep=True)
    s.optimizer.genetic_enabled = False
    s.bionic.hardware_profile = "local_fast"
    s.bionic.mesh_quality = "draft"
    s.bionic.exact_cad_booleans = False
    s.optimizer.max_iterations = 10
    return s


def breed_variants(
    spec_a: BionicSpec,
    spec_b: BionicSpec,
    weight_a: float = 0.5,
    random_seed: int = 108,
    max_workers: Optional[int] = None,
) -> Dict[str, Any]:
    """Breed two BionicSpec parents using stress-weighted 3D spatial crossover and hybrid mix fusion.

    D7: the two parents (then the three children) are evaluated in parallel processes (``max_workers``, default
    ``BIOTOP_GA_WORKERS`` or ``min(4, cpu_count)``, ``1`` = sequential, automatic fallback on pool errors). The random stream
    is consumed in the parent in the original order, so results do not depend on ``max_workers``.
    """
    t0 = time.perf_counter()
    w_a = _clamp(float(weight_a), 0.05, 0.95)
    w_b = 1.0 - w_a
    rng = np.random.default_rng(int(random_seed))

    eval_a = _prepare_fast_eval_spec(spec_a)
    eval_b = _prepare_fast_eval_spec(spec_b)

    eval_pool = _EvalPool(_resolve_ga_workers(max_workers))
    try:
        res_a, res_b = eval_pool.map([(eval_a, None), (eval_b, None)])
    except BaseException:
        eval_pool.close()
        raise
    metrics_a, metrics_b = res_a["metrics"], res_b["metrics"]
    xa_3d, xb_3d = res_a["x3d"], res_b["x3d"]
    vma_3d, vmb_3d = res_a["vm3d"], res_b["vm3d"]

    dom_parent = spec_a if w_a >= 0.5 else spec_b
    out_pat, out_pats_mix, out_mode, out_modes_mix = _merge_hybrid_mixes(spec_a, spec_b, w_a)

    c_ref = max(
        1e-6,
        0.5 * (float(metrics_a.get("compliance_mJ", 1.0)) + float(metrics_b.get("compliance_mJ", 1.0))),
    )
    target_sf = float(dom_parent.optimizer.target_safety_factor)

    vf_blend = w_a * float(spec_a.bionic.volume_fraction) + w_b * float(spec_b.bionic.volume_fraction)
    cort_blend = w_a * float(spec_a.bionic.cortical_shell_mm) + w_b * float(spec_b.bionic.cortical_shell_mm)
    scale_blend = w_a * float(spec_a.bionic.trabecular_scale_mm) + w_b * float(spec_b.bionic.trabecular_scale_mm)
    por_blend = w_a * float(spec_a.bionic.trabecular_porosity) + w_b * float(spec_b.bionic.trabecular_porosity)
    flair_blend = w_a * float(spec_a.bionic.bionic_flair) + w_b * float(spec_b.bionic.bionic_flair)
    blend_r = w_a * float(spec_a.bionic.organic_blend_radius) + w_b * float(spec_b.bionic.organic_blend_radius)
    spatial_f = w_a * float(spec_a.bionic.spatial_freedom) + w_b * float(spec_b.bionic.spatial_freedom)

    fw_locked = bool(getattr(getattr(dom_parent.bionic, "formwork", None), "enabled", False))
    solid_locked = str(getattr(dom_parent.bionic, "print_structure_mode", "auto")) == "solid_slicer"

    profiles = [
        ("child_balanced", "Potomek Zbalansowany (Hybrid)", "balanced", 1.00, 1.00, 1.00, 0.00),
        ("child_stiff", "Potomek Sztywny (High-SF)", "stiff", 1.15, 1.18, 0.82, -0.05),
        ("child_light", "Potomek Lekki (Ażurowy)", "light", 0.82, 0.85, 1.18, 0.08),
    ]

    child_builds: List[Tuple[str, str, str, BionicSpec, Optional[np.ndarray], BionicSpec]] = []
    for cid, clabel, bias_mode, vf_mul, cort_mul, por_mul, flair_delta in profiles:
        child_spec = dom_parent.model_copy(deep=True)
        child_spec.project_name = f"{dom_parent.project_name}_{cid}"
        child_spec.optimizer.genetic_enabled = False
        child_spec.optimizer.random_seed = int(rng.integers(1, 999999))
        child_spec.bionic.volume_fraction = round(_clamp(vf_blend * vf_mul, 0.10, 0.85), 3)
        child_spec.bionic.cortical_shell_mm = round(_clamp(cort_blend * cort_mul, 0.6, 200.0), 2)
        child_spec.bionic.trabecular_scale_mm = round(_clamp(scale_blend, 2.0, 500.0), 2)
        child_spec.bionic.trabecular_porosity = round(_clamp(por_blend * por_mul, 0.05, 0.85), 3)
        child_spec.bionic.bionic_flair = round(_clamp(flair_blend + flair_delta, 0.0, 1.0), 2)
        child_spec.bionic.organic_blend_radius = round(_clamp(blend_r, 1.5, 250.0), 2)
        child_spec.bionic.spatial_freedom = round(_clamp(spatial_f, 0.0, 1.0), 2)

        if not fw_locked and not solid_locked:
            child_spec.bionic.bio_pattern = out_pat  # type: ignore[assignment]
            child_spec.bionic.bio_patterns_mix = list(out_pats_mix)
            child_spec.bionic.construction_mode = out_mode  # type: ignore[assignment]
            child_spec.bionic.construction_modes_mix = list(out_modes_mix)

        if bias_mode == "stiff" and child_spec.optimizer.method not in ("stress_constrained", "auto_supreme"):
            child_spec.optimizer.method = "stress_constrained"

        # Blend matching stroke radii if both parents share stroke layout
        if spec_a.strokes and spec_b.strokes and len(spec_a.strokes) == len(spec_b.strokes):
            blended_strokes: List[OrganicStroke] = []
            for st_dom, st_a, st_b in zip(child_spec.strokes, spec_a.strokes, spec_b.strokes):
                if st_a.kind == st_b.kind:
                    r0 = round(_clamp((w_a * st_a.radius_start + w_b * st_b.radius_start) * vf_mul, 0.5, 5000.0), 2)
                    r1 = round(_clamp((w_a * st_a.radius_end + w_b * st_b.radius_end) * vf_mul, 0.4, 5000.0), 2)
                    blended_strokes.append(st_dom.model_copy(update={"radius_start": r0, "radius_end": r1}))
                else:
                    blended_strokes.append(st_dom)
            child_spec.strokes = blended_strokes

        child_x_init = _stress_weighted_spatial_crossover_3d(
            xa_3d, vma_3d, xb_3d, vmb_3d, w_a, rng, bias_mode=bias_mode
        )
        eval_child = _prepare_fast_eval_spec(child_spec)
        child_builds.append((cid, clabel, bias_mode, child_spec, child_x_init, eval_child))

    try:
        child_results = eval_pool.map([(ev, cx) for _, _, _, _, cx, ev in child_builds])
    finally:
        eval_pool.close()

    offspring_payload: List[Dict[str, Any]] = []
    for (cid, clabel, bias_mode, child_spec, _child_x, _eval_child), res_c in zip(child_builds, child_results):
        metrics_c = res_c["metrics"]
        x3d_c = res_c["x3d"]

        sf_c = float(metrics_c.get("safety_factor", 1.0))
        comp_c = float(metrics_c.get("compliance_mJ", 1.0))
        kt_c = float(metrics_c.get("fem_kt_ratio", 2.0))
        vf_used_c = round(float(np.mean(x3d_c > 0.35)) if x3d_c.size > 0 else float(child_spec.bionic.volume_fraction), 4)
        fit_c = _compute_fitness(sf_c, target_sf, vf_used_c, comp_c, kt_c, c_ref)

        offspring_payload.append(
            {
                "id": cid,
                "name": cid,
                "label": clabel,
                "spec": child_spec,
                "xphys_3d": x3d_c,
                "fitness": fit_c,
                "safety_factor": round(sf_c, 2),
                "vf_used": vf_used_c,
                "compliance_mj": round(comp_c, 2),
                "kt_ratio": round(kt_c, 2),
                "max_von_mises_mpa": float(metrics_c.get("max_von_mises_mpa", 0.0)),
                "bio_pattern": str(child_spec.bionic.bio_pattern),
                "bio_patterns_mix": list(child_spec.bionic.bio_patterns_mix),
                "construction_mode": str(child_spec.bionic.construction_mode),
                "construction_modes_mix": list(child_spec.bionic.construction_modes_mix),
                "optimizer_method": str(child_spec.optimizer.method),
                "metrics": metrics_c,
            }
        )

    champion_entry = max(offspring_payload, key=lambda o: float(o["fitness"]))
    breeding_report = {
        "weight_a": round(w_a, 3),
        "weight_b": round(w_b, 3),
        "random_seed": int(random_seed),
        "hybrid_patterns_merged": list(out_pats_mix),
        "hybrid_modes_merged": list(out_modes_mix),
        "parent_a": {
            "bio_pattern": str(spec_a.bionic.bio_pattern),
            "construction_mode": str(spec_a.bionic.construction_mode),
            "safety_factor": float(metrics_a.get("safety_factor", 0.0)),
            "compliance_mj": float(metrics_a.get("compliance_mJ", 0.0)),
            "kt_ratio": float(metrics_a.get("fem_kt_ratio", 1.0)),
        },
        "parent_b": {
            "bio_pattern": str(spec_b.bionic.bio_pattern),
            "construction_mode": str(spec_b.bionic.construction_mode),
            "safety_factor": float(metrics_b.get("safety_factor", 0.0)),
            "compliance_mj": float(metrics_b.get("compliance_mJ", 0.0)),
            "kt_ratio": float(metrics_b.get("fem_kt_ratio", 1.0)),
        },
        "winner_id": champion_entry["id"],
        "winner_fitness": champion_entry["fitness"],
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }

    return {
        "offspring": offspring_payload,
        "champion_spec": champion_entry["spec"],
        "champion_xphys_3d": champion_entry["xphys_3d"],
        "breeding_report": breeding_report,
    }


def _point_in_void_obstacle(pt: Tuple[float, float, float], spec: BionicSpec, pad_mm: float = 3.0) -> bool:
    for z in spec.zones:
        if z.role in ("keep_out", "opening"):
            r_obs = max(float(z.radius), float(getattr(z, "hole_radius", 0.0)))
            if math.dist(pt, z.center) < r_obs + pad_mm:
                return True
    for st in spec.strokes:
        if st.kind == "cutout" and st.points:
            r_cut = max(float(st.radius_start), float(st.radius_end)) + pad_mm
            for p_c in st.points:
                if math.dist(pt, p_c) < r_cut:
                    return True
    return False


def _clamp_to_bounds(
    pt: Tuple[float, float, float],
    bounds_mm: Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]],
) -> Tuple[float, float, float]:
    (x0, x1), (y0, y1), (z0, z1) = bounds_mm
    return (
        round(_clamp(float(pt[0]), x0 + 0.5, x1 - 0.5), 2),
        round(_clamp(float(pt[1]), y0 + 0.5, y1 - 0.5), 2),
        round(_clamp(float(pt[2]), z0 + 0.5, z1 - 0.5), 2),
    )


def _stroke_already_covered(
    p0: Tuple[float, float, float],
    p2: Tuple[float, float, float],
    existing_strokes: List[OrganicStroke],
    tol_mm: float,
) -> bool:
    for st in existing_strokes:
        if st.kind == "cutout" or len(st.points) < 2:
            continue
        q0, q1 = st.points[0], st.points[-1]
        if (math.dist(p0, q0) < tol_mm and math.dist(p2, q1) < tol_mm) or (
            math.dist(p0, q1) < tol_mm and math.dist(p2, q0) < tol_mm
        ):
            return True
    return False


def crystallize_strokes_from_density_delta(
    spec: BionicSpec,
    evolved_x3d: np.ndarray,
    bounds_mm: Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]],
) -> BionicSpec:
    """Detect up to 2 dominant load-bearing bridges in evolved_x3d and add smooth OrganicStroke struts."""
    updated = spec.model_copy(deep=True)
    if evolved_x3d is None:
        return updated
    x3d = np.asarray(evolved_x3d, dtype=np.float32)
    if x3d.ndim != 3 or min(x3d.shape) < 3:
        return updated

    (x0, x1), (y0, y1), (z0, z1) = bounds_mm
    bx, by, bz = float(x1 - x0), float(y1 - y0), float(z1 - z0)
    if bx <= 1e-3 or by <= 1e-3 or bz <= 1e-3:
        return updated

    if float(np.std(x3d)) < 0.03:
        return updated

    dense = x3d >= 0.55
    if int(np.sum(dense)) < 6:
        dense = x3d >= 0.40
    dense_frac = float(np.mean(dense))
    if int(np.sum(dense)) < 6 or dense_frac > 0.85:
        return updated

    from scipy.ndimage import distance_transform_edt, find_objects, label

    nx, ny, nz = x3d.shape
    dx, dy, dz = bx / nx, by / ny, bz / nz
    elem_mm = float((dx * dy * dz) ** (1.0 / 3.0))
    max_dim = max(bx, by, bz)

    xs = np.linspace(x0 + 0.5 * dx, x1 - 0.5 * dx, nx, dtype=np.float32)
    ys = np.linspace(y0 + 0.5 * dy, y1 - 0.5 * dy, ny, dtype=np.float32)
    zs = np.linspace(z0 + 0.5 * dz, z1 - 0.5 * dz, nz, dtype=np.float32)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    edt = distance_transform_edt(dense).astype(np.float32)

    labeled, n_comp = label(dense)
    clusters: List[np.ndarray] = []
    if n_comp >= 2:
        # D7: score every component on its own bounding-box slice (scipy.ndimage.find_objects) instead of building a
        # full-grid ``labeled == cid`` mask per component; only the (at most 2) winning components get a full mask.
        comp_scores: List[Tuple[float, int]] = []
        for cid, sl in enumerate(find_objects(labeled), start=1):
            if sl is None:
                continue
            sub = labeled[sl] == cid
            cnt = int(np.count_nonzero(sub))
            if cnt >= 4:
                comp_scores.append((float(np.sum(x3d[sl][sub])), cid))
        comp_scores.sort(key=lambda item: item[0], reverse=True)
        clusters = [labeled == cid for _, cid in comp_scores[:2]]

    if not clusters:
        coords = np.column_stack([X[dense], Y[dense], Z[dense]])
        if coords.shape[0] < 6:
            return updated
        centered = coords - np.mean(coords, axis=0, keepdims=True)
        cov = (centered.T @ centered) / max(coords.shape[0] - 1, 1)
        eigvals, eigvecs = np.linalg.eigh(cov)
        e2 = eigvecs[:, 1]
        proj2 = centered @ e2
        if float(np.std(proj2)) > max(1.5 * elem_mm, 0.08 * max_dim):
            pos_mask = np.zeros_like(dense, dtype=bool)
            neg_mask = np.zeros_like(dense, dtype=bool)
            idx_tuple = np.nonzero(dense)
            pos_sel = proj2 >= 0.0
            neg_sel = proj2 < 0.0
            if int(np.sum(pos_sel)) >= 4 and int(np.sum(neg_sel)) >= 4:
                pos_mask[idx_tuple[0][pos_sel], idx_tuple[1][pos_sel], idx_tuple[2][pos_sel]] = True
                neg_mask[idx_tuple[0][neg_sel], idx_tuple[1][neg_sel], idx_tuple[2][neg_sel]] = True
                clusters = [pos_mask, neg_mask]
            else:
                clusters = [dense]
        else:
            clusters = [dense]

    existing_cryst = sum(1 for st in updated.strokes if st.name.startswith("crystallized_limb_"))
    max_to_add = max(0, 2 - existing_cryst)
    if max_to_add == 0:
        return updated

    min_span = max(8.0, 0.12 * max_dim)
    dup_tol = max(6.0, 0.08 * max_dim)
    added = 0

    for mask in clusters:
        if added >= max_to_add:
            break
        pts = np.column_stack([X[mask], Y[mask], Z[mask]])
        if pts.shape[0] < 4:
            continue
        weights = x3d[mask] * (0.4 + edt[mask])
        w_sum = float(np.sum(weights))
        if w_sum <= 1e-6:
            continue

        mean_pt = np.sum(pts * weights[:, None], axis=0) / w_sum
        centered = pts - mean_pt
        cov = (centered.T @ centered) / max(pts.shape[0] - 1, 1)
        _, eigvecs = np.linalg.eigh(cov)
        axis = eigvecs[:, 2]
        t_proj = centered @ axis
        t_min, t_max = float(np.min(t_proj)), float(np.max(t_proj))
        if (t_max - t_min) < min_span:
            continue

        t_norm = (t_proj - t_min) / max(t_max - t_min, 1e-6)
        bin_pts: List[Tuple[float, float, float]] = []
        bin_radii: List[float] = []
        for lo, hi in ((0.0, 0.34), (0.33, 0.67), (0.66, 1.01)):
            sel = (t_norm >= lo) & (t_norm < hi)
            if not np.any(sel):
                continue
            bw = weights[sel]
            bw_sum = float(np.sum(bw))
            c_bin = np.sum(pts[sel] * bw[:, None], axis=0) / max(bw_sum, 1e-6)
            bin_pts.append(_clamp_to_bounds((float(c_bin[0]), float(c_bin[1]), float(c_bin[2])), bounds_mm))
            local_r = max(2.2, min(0.14 * max_dim, 22.0, float(np.mean(edt[mask][sel]) * elem_mm * 0.85 + 0.55 * elem_mm)))
            bin_radii.append(round(local_r, 2))

        if len(bin_pts) < 2:
            continue
        if len(bin_pts) == 2:
            mid = (
                0.5 * (bin_pts[0][0] + bin_pts[1][0]),
                0.5 * (bin_pts[0][1] + bin_pts[1][1]),
                0.5 * (bin_pts[0][2] + bin_pts[1][2]),
            )
            bin_pts = [bin_pts[0], _clamp_to_bounds(mid, bounds_mm), bin_pts[1]]
            bin_radii = [bin_radii[0], round(0.5 * (bin_radii[0] + bin_radii[1]), 2), bin_radii[1]]

        p0, p1, p2 = bin_pts[0], bin_pts[1], bin_pts[2]
        if math.dist(p0, p2) < min_span:
            continue
        if _point_in_void_obstacle(p0, updated) or _point_in_void_obstacle(p2, updated):
            continue
        if _point_in_void_obstacle(p1, updated):
            # Deflect midpoint gently out of void obstacle
            shift = max(4.0, 0.08 * max_dim)
            deflected = None
            for dx_s, dy_s, dz_s in (
                (0.0, 0.0, shift),
                (0.0, 0.0, -shift),
                (shift, 0.0, 0.0),
                (-shift, 0.0, 0.0),
                (0.0, shift, 0.0),
                (0.0, -shift, 0.0),
            ):
                cand_mid = _clamp_to_bounds((p1[0] + dx_s, p1[1] + dy_s, p1[2] + dz_s), bounds_mm)
                if not _point_in_void_obstacle(cand_mid, updated):
                    deflected = cand_mid
                    break
            if deflected is None:
                continue
            p1 = deflected

        if _stroke_already_covered(p0, p2, updated.strokes, dup_tol):
            continue

        r_start = round(_clamp(bin_radii[0], 2.0, max(2.5, 0.14 * max_dim)), 2)
        r_end = round(_clamp(bin_radii[-1], 2.0, max(2.5, 0.14 * max_dim)), 2)
        added += 1
        updated.strokes.append(
            OrganicStroke(
                name=f"crystallized_limb_{existing_cryst + added}",
                kind="spine",
                points=[p0, p1, p2],
                radius_start=r_start,
                radius_end=r_end,
            )
        )

    return updated

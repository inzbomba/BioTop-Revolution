"""Final-body check ("Sprawdź gotową bryłę"): linear Hex8 FEM on the voxelised FINAL mesh.

Why: the optimiser's safety factor is computed on a coarse density grid (element 2.5-15 mm) before the internal
core is carved and before thresholding/smoothing. Members thinner than ~2 elements are smeared, so the reported SF
can be several times optimistic on slender trusses, and it does not depend on `internal_core_mode` at all.
This module re-analyses the finished body (what will actually be printed) on fine voxels with the same boundary
conditions taken from the spec zones and the same material/allowable as the optimiser.

Validated against Euler-Bernoulli cantilever (tests/test_final_check.py) and against an independent harness used in
independent Hex8 reference benchmarks (cantilever preset: coarse 16.4 vs final 15.9).

Result fields (all MPa / mm / s):
  sf_p98        allowable / the von Mises stress that 98 % of the material stays below (largest value in every element)
  sf_p999       allowable / p99.9
  sf_max_excl   allowable / max outside a 2h..3 mm collar around supports and loads (singular BC zones)
  hotspot_mm    location of that max
  load_path_ok  every load zone touches the main body and the body has at least one support
  not_modelled  load types the optimiser applies but this check does not (self weight, snow, wind, ...)
  loose_parts   voxel components not connected to the main body
  h_mm, elements, time_s, solver

Opt-in extensions (absent options = unchanged behaviour and output):
  temperature   uniform temperature change dT [K] as initial strain eps0 = alpha*dT; alpha from
                `alpha_per_k` argument > `Material.alpha_per_k` > table `THERMAL_ALPHA_PER_K` > process heuristics
  load_cases    list of load arrangements of the zone/plate loads: `full`, `half_x-`, `half_x+`,
                `half_y-`, `side_y+`, `point(x,y,P)` [mm, mm, N downward], `thermal` (temperature only);
                `wind+` / `wind-` = zone loads + snow + wind in / against `loads.wind_dir_deg` (D6, `wind_factor`);
                each also gets a twin at a right angle (`wind_side+` / `wind_side-`, added by the check, not a pattern to give).
                each case: {name, pattern, factor=1, temperature_factor=1 if dT else 0, split_mm, radius_mm}.
                Report: `load_cases` (per case) + `envelope` (max stress/displacement, min SF, governing cases).
  modal         first n natural frequencies with the static supports: lumped mass from the voxels,
                shift-invert Lanczos (small) or LOBPCG + AMG (large); per mode f [Hz], effective modal mass
                ratios x/y/z (`mass_participation`) and kinetic-energy direction shares (`direction_share`).

Real scale and self weight:
  real_scale    `loads.model_scale` = s > 1 (model 1:s) -> the voxel model is analysed as the real object: physical
                element edge h_real = h * s (stiffness ~ h, thermal force ~ h^2, mass ~ h^3), zone/point forces are real
                newtons (as in the optimiser), plate pressures act on the real area (x s^2). Stresses MPa and
                displacements mm are then real; coordinates (hotspot_mm, split_mm, point x/y, zones) stay in model mm.
                Default: on whenever s > 1 (`real_scale=False` restores the old model-size check); s == 1: unchanged.
  self_weight   body force rho * g * gravity_g * dynamic_factor * self_weight_factor along `gravity_dir` on every
                voxel (skin and core densities). Default: on with real scale and `loads.include_self_weight`; at
                s == 1 off unless `self_weight=True`. Self weight is permanent: it acts in every case (load_cases:
                per-case factor `self_weight`, default 1; `thermal` cases included) and adds to the temperature.
  modal         mass = real voxel mass (+ optional `load_mass_factor` * downward (-z) part of the zone/plate loads / g,
                e.g. 0.1-0.2 of a crowd; point loads from `load_cases` are not turned into mass).
  note          one rule for gravity, the same as in the optimiser: zone forces x gravity_g x dynamic_factor when
                `loads.gravity_scales_live_load` (default), else as written x dynamic_factor; pressures (plates, snow,
                wind, surface_loads) never depend on gravity_g; self weight always does.

Opt-in (both off = identical result and keys):
  coating       {material_id | E_mpa, nu, allowable_mpa, ...; t_nom_mm; thickness_ratio_vertex | _face; embed_depth}:
                the coating is an embedded membrane (plane stress in the tangent plane, stiffness through the Hex8
                shape functions of the element containing each surface sample, `coated_skeleton.coating_fem_setup`);
                its mass joins self weight and modal mass. Report key `coating`: sf_coating (allowable / p99.9 of the
                coating von Mises), tau_interface_max_mpa + delamination_ok, wrinkling_sf (Allen); `meets_target`
                then also needs sf_coating >= 1, delamination_ok and wrinkling_sf >= 1 (if any point is compressed).
  export_deformation_field
                `deformation_field` = {u_static_mm (governing case), mode1_disp_norm (1st mode, max nodal norm 1,
                largest component positive)} as float32 (V, 3) arrays sampled at the vertices of the checked mesh.

Opt-in (`biotopo.engine.orthotropic_mechanics`; all off = identical result and keys):
  orthotropic_print_axis
                'x' | 'y' | 'z' | (x, y, z) | {axis, ez_ratio, nu_z, gz_ratio, strengths{Xt..Syz}, f_star}: printed
                layers normal to the axis (transversely isotropic D rotated by the Bond matrix replaces the isotropic
                D in the stiffness, stresses, thermal load and modal analysis). Report key `orthotropic`: Tsai-Wu
                (load-linear FI = 1/R) `tsai_wu_p98`, `sf_tsai_wu_p98`, `sf_tsai_wu_max_excl`, interlayer
                `delamination_risk_pct` (FI_delam >= 1/target) ...; the strength part of `meets_target` is then
                sf_tsai_wu_p98 >= target and sf_tsai_wu_max_excl >= 1 (instead of the von Mises sf_p98).
  buckling_modes
                k > 0: first k linear buckling load multipliers lambda of every static case with compression
                (geometric stiffness K_G of the case stresses, -K_G phi = mu K phi). Report key `buckling` with
                status ok / fails / inconclusive; `meets_target` needs a proven lambda_crit >= buckling target
                (Sturm count of K + target K_G up to 45k DOF, converged LOBPCG above); inconclusive does not pass.
  fatigue_cycles
                N | {n_cycles, r_ratio=0, basquin_b=-0.12, ultimate_mpa, endurance_limit_mpa}: Goodman per voxel on the signed
                von Mises stress (S_u = allowable unless given; S_e = endurance_limit_mpa if given, else Basquin).
                Report key `fatigue` + top-level `fatigue_ok`, `fatigue_sf_p98`; `meets_target` needs
                sf_goodman_p98 >= `fatigue_target_factor` (None -> target) and sf_goodman_min_excl >= 1. 0 / None
                cycles = off (fatigue never blocks unless requested).
  buckling_target_factor
                required buckling multiplier; None -> max(target, 2.0), or max(target, 3.0) for a thin-walled spec
                (internal_core_mode hollow_shell, construction_mode ribbed_monocoque / double_skin /
                tension_membrane / geodesic_diagrid, shell strokes). Reported as buckling.target + target_source.
  strength criterion
                with `orthotropic_print_axis` the strength part of `meets_target` is Tsai-Wu instead of the
                isotropic sf_p98 / sf_max_excl (kept as reference); `strength_criterion` = 'tsai_wu' | 'von_mises'
                (key present only when a D15 option is used).
"""

from __future__ import annotations

import functools
import inspect
import logging
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import scipy.sparse as sp

from biotopo.engine.cancel import ComputationCancelled, check_cancelled, is_cancelled, publish_partial, report_progress
from biotopo.engine.cores import check_threads, numba_threads
from biotopo.engine.corner_sums import corner_sums
from biotopo.engine.memory_room import SHARE, check_notice, give_back
from biotopo.engine.fem import CORNERS, _strain_displacement, hex8_unit_matrices, von_mises
from biotopo.models import BionicSpec, polygon_zone_bounds
from biotopo.notices import attach, below, check_call, names, notice, pl_num

OWN_WEIGHT_SHARE = 0.02      # of the other loads: from here the own weight is added by itself
LEAST_ELEMENTS = 8_000                                               # a coarser grid than this decides nothing
DEFAULT_MAX_ELEMENTS = 200_000  # interactive budget (small parts: seconds; furniture: ~1-3 min, < ~3 GB); pass max_elements for finer checks
MIN_H_MM = 0.5
MAX_H_MM = 3.0
MIN_ELEMENTS_PER_WALL = 3.0  # below: bending of a wall is poorly resolved, deflection / frequencies / buckling are rough
THIN_SHARE = 0.10            # this part of the volume may be thinner without a notice
DEFLECTION_LIMIT = 250.0     # usual serviceability limit L/250 (a warning, never part of the verdict status)

# Linear thermal expansion coefficients [1/K] for materials in biotopo.materials. Used until
# `Material.alpha_per_k` exists; a material attribute (if present and > 0) always wins over this table.
THERMAL_ALPHA_PER_K: Dict[str, float] = {
    "pla": 6.8e-5, "petg": 6.8e-5, "asa": 9.0e-5, "pa_cf": 4.0e-5, "tpu": 1.5e-4,
    "resin_tough": 8.0e-5, "pa12_sls": 1.1e-4,
    "alsi10mg": 2.1e-5, "ti64": 8.6e-6, "ss316l": 1.6e-5,
    "concrete_3dp": 1.0e-5, "concrete": 1.0e-5, "reinforced_concrete": 1.0e-5,
    "gypsum": 1.2e-5, "geopolymer": 1.0e-5, "wood_composite": 3.5e-5,
    "gl24h": 5.0e-6,  # parallel to grain (EN 1995 / EN 14080 practice); across grain ~3e-5
    "pu_foam_structural": 7.0e-5, "pu_foam_cf_reinforced": 4.0e-5, "syntactic_foam_epoxy": 4.0e-5,
    "al_foam_closed_cell": 2.3e-5, "cmf_steel_foam": 1.2e-5, "cmf_titanium_foam": 8.6e-6,
    "bulk_metallic_glass": 9.0e-6,
    # core / casting fills (biotopo.formwork_materials.FILL_MATERIALS)
    "pu_foam_rigid": 7.0e-5, "pu_foam_mounting_low_exp": 8.0e-5, "pu_foam_fiber_reinforced": 4.0e-5,
    "epoxy_resin": 6.0e-5, "glue_epoxy_2k": 6.0e-5, "polyurethane_resin": 1.0e-4, "polyester_resin": 1.0e-4,
    "glue_pu_expanding": 1.0e-4, "hot_melt_polyamide": 1.2e-4, "silicone_cast": 2.5e-4,
    "concrete_fine": 1.0e-5, "uhpc_concrete": 1.1e-5, "geopolymer_cast": 1.0e-5, "gypsum_polymer": 2.0e-5,
    "graphene_aerogel_foam": 1.0e-5,
    # conceptual materials: order-of-magnitude values of the parent class (NiTi, CNT/epoxy, ceramic, concrete, ...)
    "niti_shape_memory_foam": 1.1e-5, "cnt_buckypaper_composite": 2.0e-5, "diamond_nanothread_matrix": 5.0e-6,
    "spider_silk_biocomposite": 5.0e-5, "self_healing_bionic_ceramic": 8.0e-6, "mycelium_bio_concrete_living": 1.0e-5,
    "auxetic_metamaterial_alloy": 1.2e-5,
}
_ALPHA_BY_PROCESS = (  # (substring of Material.process, lower-case) -> alpha; first match wins
    ("dmls", 1.6e-5), ("3dcp", 1.0e-5), ("szalunek", 1.0e-5), ("odlew", 1.0e-5), ("prefabrykat", 1.0e-5),
    ("stolarstwo", 5.0e-6), ("cnc", 5.0e-6), ("fdm", 7.0e-5), ("sla", 8.0e-5), ("sls", 1.1e-4),
    ("piana", 7.0e-5),
)
DEFAULT_ALPHA_PER_K = 1.0e-5


_POINT_RE = None


def _parse_load_cases(raw: Any) -> List[Dict[str, Any]]:
    """Normalise `load_cases` (dicts, pydantic objects or bare pattern strings). Raises ValueError on bad input."""
    import re

    global _POINT_RE
    if _POINT_RE is None:
        num = r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)"
        _POINT_RE = re.compile(rf"^point\(\s*{num}\s*,\s*{num}\s*,\s*{num}\s*\)$")
    aliases = {"half_left": "half_x-", "half_right": "half_x+", "side_y-": "half_y-", "half_y+": "side_y+",
               "all": "full", "temperature": "thermal", "wiatr+": "wind+", "wiatr-": "wind-", "wiatr_plus": "wind+",
               "wiatr_minus": "wind-", "wind_plus": "wind+", "wind_minus": "wind-"}
    out: List[Dict[str, Any]] = []
    for i, item in enumerate(raw or ()):
        if isinstance(item, str):
            item = {"pattern": item}
        elif not isinstance(item, dict):
            item = item.model_dump(mode="json") if hasattr(item, "model_dump") else dict(vars(item))
        pat = str(item.get("pattern", "full") or "full").strip().replace(" ", "").lower()
        pat = aliases.get(pat, pat)
        case: Dict[str, Any] = {
            "name": str(item.get("name") or {"wind+": "wiatr+", "wind-": "wiatr-"}.get(pat, pat)),
            "factor": float(item.get("factor", 1.0) if item.get("factor") is not None else 1.0),
            "temperature_factor": None if item.get("temperature_factor") is None else float(item["temperature_factor"]),
            "split_mm": None if item.get("split_mm") is None else float(item["split_mm"]),
            "radius_mm": float(item.get("radius_mm") or 0.0),
            "self_weight": None,
            "wind_factor": float(item.get("wind_factor", 1.0) if item.get("wind_factor") is not None else 1.0),
            "push_n": 0.0, "reverse": str(item.get("reverse") or "") or None, "zones": [str(n) for n in item.get("zones") or []],
        }
        sw_raw = item.get("self_weight", item.get("g_factor"))
        if sw_raw is not None:
            try:
                case["self_weight"] = float(sw_raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"load_cases[{i}]: self_weight musi być liczbą (podano {sw_raw!r})") from exc
            if not np.isfinite(case["self_weight"]):
                raise ValueError(f"load_cases[{i}]: self_weight musi być liczbą skończoną")
        m = _POINT_RE.match(pat.lower()) if pat.lower().startswith("point(") else None
        if m:
            case.update(kind="point", x=float(m.group(1)), y=float(m.group(2)), P=float(m.group(3)))
        elif pat.lower() == "point":
            try:
                case.update(kind="point", x=float(item["x"]), y=float(item["y"]), P=float(item["P"]))
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"load_cases[{i}]: pattern 'point' wymaga pól x, y, P") from exc
        elif pat in ("full", "half_x-", "half_x+", "half_y-", "side_y+", "thermal", "wind+", "wind-"):
            case["kind"] = pat
        elif pat in ("push_x+", "push_x-", "push_y+", "push_y-"):
            case.update(kind=pat, push_n=float(item.get("push_n") or 0.0))
            if not (math.isfinite(case["push_n"]) and case["push_n"] > 0.0):
                raise ValueError(f"load_cases[{i}]: pattern '{pat}' wymaga push_n > 0 (siła z boku w N)")
        else:
            raise ValueError(f"load_cases[{i}]: nieznany wzorzec '{pat}' (full, half_x-, half_x+, half_y-, side_y+, "
                             f"point(x,y,P), thermal, wind+, wind-, push_x+, push_x-, push_y+, push_y-)")
        case["pattern"] = pat if case["kind"] != "point" else f"point({case['x']:g},{case['y']:g},{case['P']:g})"
        out.append(case)
    seen: set = set()
    for c in out:  # unique names (the report is keyed by name)
        base, k, name = c["name"], 1, c["name"]
        while name in seen:
            k += 1
            name = f"{base}#{k}"
        c["name"] = name
        seen.add(name)
    return out


WIND_CASES = {"+": "wiatr+", "-": "wiatr-", "side+": "wiatr w poprzek+", "side-": "wiatr w poprzek-"}      # key of `f_wind` -> name of the case


def _add_wind_across(cases: List[Dict[str, Any]]) -> None:
    """Every wind case along `wind_dir_deg` gets its twin at a right angle to it, with the same loads and factors."""
    blowing = [c for c in cases if str(c["kind"]) in ("wind+", "wind-") and c["wind_factor"] * c["factor"] != 0.0]
    names = {c["name"] for c in cases}
    for tag in "+-":
        for c in [c for c in blowing if c["kind"][-1] == tag] or blowing:
            name = WIND_CASES[f"side{tag}"] if c["name"] in ("wiatr+", "wiatr-") else f"{c['name']}, w poprzek{tag}"
            while name in names:
                name += "'"
            names.add(name)
            cases.append({**c, "name": name, "kind": f"wind_side{tag}", "pattern": f"wind_side{tag}", "auto": True})


def _top_surface(fem, solid):
    """Elements whose +z face is exposed and, per element, its 4 top-face node ids."""
    ix, iy, iz = fem.el[:, 0], fem.el[:, 1], fem.el[:, 2]
    nzg = solid.shape[2]
    exposed = iz == nzg - 1
    inner = ~exposed
    exposed[inner] = ~solid[ix[inner], iy[inner], iz[inner] + 1]
    top = np.flatnonzero(exposed)
    top_corners = np.flatnonzero(np.asarray(CORNERS)[:, 2] == 1)
    return top, fem.enodes[top][:, top_corners]


def _not_computed(spec: Any, cases: List[Dict[str, Any]], infos: List[Dict[str, Any]], halves: List[np.ndarray], forces: Dict[str, np.ndarray], wind: Optional[Dict[str, np.ndarray]],
                  fixed: Dict[str, float], missed: List[str], dyn: float, amounts: Dict[str, Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(loads of the project, forces of its list) that no load case has whole, and forces of the list computed with clearly less than it says (`amounts`: `force_amounts.measure`).
    Without load cases every load acts, together or one by one."""
    from biotopo.engine import load_habits as habits
    from biotopo.force_amounts import too_small
    from biotopo.plan_forces import SNOW, about_load, kind_of, not_on_the_way

    zones = {z.name for z in spec.zones if z.role == "load"}
    lying = [n for n in forces if n not in zones]                                     # plates, surfaces and snow: they lie there, whatever else happens
    resting = [n for n in lying if not about_load(spec, n)["instead"]]
    rows: List[Dict[str, Any]] = []
    size = {n: np.linalg.norm(v.reshape(-1, 3), axis=1) for n, v in forces.items()}
    for n, v in forces.items():
        total = v.reshape(-1, 3).sum(0) / dyn
        newtons = float(np.linalg.norm(total)) or float(size[n].sum()) / dyn
        kind = kind_of(spec, n, total, n in lying)
        rows.append({"name": n, "label": about_load(spec, n)["label"], "kind": kind, "newtons": round(newtons, 3), **({"resting": resting} if kind == "alone" and resting else {})})

    def share(case: Dict[str, Any], name: str) -> float:
        keep = halves[next(i for i, c in enumerate(cases) if c is case)]
        return float(size[name][keep].sum() / max(float(size[name].sum()), 1e-300))

    out = habits.left_out(rows, cases, share) if cases else []
    if cases and wind is not None and not any(str(c["kind"]).startswith("wind") and c["wind_factor"] * c["factor"] != 0.0 for c in cases):
        w = max(float(np.linalg.norm(v.reshape(-1, 3).sum(0))) for v in wind.values()) / dyn
        out.append({"name": "wind_kpa", "label": {"pl": "wiatr", "en": "wind"}, "kind": "wind", "newtons": round(w, 3), "share": 0.0, "case": None})
    if cases and not any(float(i.get("self_weight_factor") or 0.0) > 0.0 for i in infos):
        out += [{"name": n, "label": {"pl": n, "en": n}, "kind": "permanent", "newtons": round(v / dyn, 3), "share": 0.0, "case": None} for n, v in fixed.items()]
    gone = {r["name"] for r in out}
    there = {("snow_kpa" if n == SNOW else n) for n in forces if n not in gone and n not in missed}
    push = max((float(c["push_n"]) * abs(float(c["factor"])) for c in cases if str(c["kind"]).startswith("push_")), default=0.0)
    named = {("snow_kpa" if n == SNOW else n) for n in gone} | set(missed)
    unplaced = not_on_the_way(spec, there | set(fixed) - gone, named, push, wind is not None and "wind_kpa" not in gone)
    return out, unplaced, too_small(spec, {i: r for i, r in amounts.items() if i not in {q["name"] for q in unplaced}}, named)


def _push_notice(given: List[Dict[str, Any]], forces: Dict[str, np.ndarray], own: Optional[np.ndarray], wind: bool, separate: bool, at: np.ndarray,
                 supports: List[Tuple[Any, np.ndarray]], dyn: float) -> Optional[Dict[str, Any]]:
    """Says that nobody pushed the thing from the side, when all the computed forces point down and a push would matter."""
    from biotopo.engine import load_habits

    if wind or not forces or any(str(c.get("pattern", "")).lower().startswith(("push_", "wind", "wiatr")) for c in given):
        return None
    total = {n: v.reshape(-1, 3).sum(0) for n, v in forces.items()}
    down = {n: max(-float(v[2]), 0.0) / dyn for n, v in total.items()}
    heaviest = max(down.values()) if separate else sum(down.values())
    nodes = np.unique(np.concatenate([np.flatnonzero(np.any(v.reshape(-1, 3) != 0.0, axis=1)) for v in forces.values()]))
    if heaviest <= 0.0 or not load_habits.upright([*total.values(), *([] if own is None else [own.reshape(-1, 3).sum(0)])]) or not load_habits.push_matters(at[nodes], [at[n] for _z, n in supports]):
        return None
    return load_habits.push_notice(load_habits.push_size(heaviest), given, down, separate)


def _parse_modal(modal: Any) -> Dict[str, Any]:
    """`modal` = n | {n, e_factor=1, method='auto'|'eigsh'|'lobpcg', load_mass_factor=0}; n <= 0 / None -> off."""
    if modal is None or modal is False:
        return {"n": 0}
    if isinstance(modal, (int, float)) and not isinstance(modal, bool):
        if not np.isfinite(float(modal)):
            raise ValueError("modal: n musi być liczbą skończoną")
        return {"n": int(modal), "e_factor": 1.0, "e_factor_given": False, "method": "auto", "load_mass_factor": 0.0}
    if modal is True:
        return {"n": 6, "e_factor": 1.0, "e_factor_given": False, "method": "auto", "load_mass_factor": 0.0}
    d = modal if isinstance(modal, dict) else (modal.model_dump() if hasattr(modal, "model_dump") else dict(vars(modal)))
    method = str(d.get("method") or "auto").lower()
    if method not in ("auto", "eigsh", "lobpcg"):
        raise ValueError(f"modal.method: nieznana metoda '{method}' (auto, eigsh, lobpcg)")
    try:
        n = int(d.get("n") or 0)
        ef = 1.0 if d.get("e_factor") is None else float(d["e_factor"])
        lmf = 0.0 if d.get("load_mass_factor") is None else float(d["load_mass_factor"])
    except (TypeError, ValueError) as exc:
        raise ValueError(f"modal: n, e_factor i load_mass_factor muszą być liczbami ({exc})") from exc
    if not np.isfinite(ef) or ef <= 0.0:
        raise ValueError(f"modal.e_factor musi być > 0 (podano {ef})")
    if not np.isfinite(lmf) or lmf < 0.0:
        raise ValueError(f"modal.load_mass_factor musi być >= 0 (podano {lmf})")
    return {"n": n, "e_factor": ef, "e_factor_given": d.get("e_factor") is not None, "method": method,
            "load_mass_factor": lmf}


MODAL_DIRECT_MAX_DOF = 45_000  # same switch as the static solver (sparse LU below, AMG above)


def _modal_analysis(fem, fixed_dofs, rho_elem, n: int, e_factor: float = 1.0, method: str = "auto",
                    extra_node_mass_t: Optional[np.ndarray] = None, return_mode1: bool = False,
                    limit_s: Optional[float] = None) -> Dict[str, Any]:
    """K phi = omega^2 M phi on the voxel model. Units: K [N/mm], M [t] -> omega^2 [1/s^2].

    `fem.h` is the physical element edge (model h x model_scale), so the mass is the real one. `extra_node_mass_t`
    (per node, tonnes) adds non-structural mass (finishes, crowd) to the lumped mass matrix.
    """
    import scipy.sparse.linalg as spla

    t0 = time.perf_counter()
    fixed = np.zeros(fem.ndof, bool)
    fixed[fixed_dofs] = True
    free = np.flatnonzero(~fixed)
    nf = len(free)
    k = int(min(n, max(nf // 6, 1), 60))
    k_cap_note = None
    if nf > MODAL_DIRECT_MAX_DOF and k > 20:  # LOBPCG keeps ~3(k+4) dense blocks of nf: bound the memory
        k_cap_note = f"Ograniczono liczbę postaci z {k} do 20 (duży model, pamięć LOBPCG)."
        k = 20
    rho = np.broadcast_to(np.asarray(rho_elem, dtype=np.float64), (fem.nel,))
    m_el_t = fem.frac * rho * fem.h ** 3 * 1e-12                     # kg/m3 * mm3 * 1e-9 -> kg; * 1e-3 -> t
    mnode = np.zeros(fem.nn)
    np.add.at(mnode, fem.enodes.ravel(), np.repeat(m_el_t / 8.0, 8))
    m_struct = float(mnode.sum())
    if extra_node_mass_t is not None:
        mnode = mnode + np.asarray(extra_node_mass_t, dtype=np.float64)
    m_total = float(mnode.sum())
    Md = np.repeat(mnode, 3)[free]
    if method == "auto":
        method = "eigsh" if nf <= MODAL_DIRECT_MAX_DOF else "lobpcg"
    if method == "eigsh":
        K = fem._assemble(free) * float(e_factor)
        vals, vecs = spla.eigsh(K.tocsc(), k=k, M=sp.diags(Md).tocsc(), sigma=0.0, which="LM")
        apply_K = lambda v: K @ v  # noqa: E731
        used, energy_res = "eigsh_shift_invert", None
    else:
        from biotopo.engine.bounded_eigen import columns, largest_eigenpairs
        from biotopo.engine.check_plan import STEP_LIMIT_S, learn
        from biotopo.engine.voxel_mg_solver import VoxelMultigrid

        limit = float(STEP_LIMIT_S["modal"] if limit_s is None else limit_s)
        mg = VoxelMultigrid(fem.el, fem.frac, fem.E_elem, None, fem.h, fixed_dofs, ke_unit=fem.KE, extra_K=fem.extra_K, parallel=True)
        apply_K = lambda v: float(e_factor) * mg.apply_K(v)  # noqa: E731
        said = [0.0]

        def tell(it: int, mu: np.ndarray, eta: np.ndarray) -> None:
            now = time.perf_counter()
            if now - said[0] > 3.0:
                said[0] = now
                f1 = math.sqrt(float(e_factor) / max(float(mu[0]), 1e-300)) / (2.0 * math.pi)
                report_progress(f"Drgania: krok {it}, pierwsza postać poniżej {pl_num(f'{f1:.3g}')} Hz…", f"Vibration: step {it}, first mode below {f1:.3g} Hz…")

        xyz = fem.nxyz - fem.nxyz.mean(0)
        shapes = [np.eye(3)[d][None, :] * np.ones((fem.nn, 1)) for d in range(3)] + [np.eye(3)[d][None, :] * xyz[:, a: a + 1] for a in range(3) for d in range(3)]
        X0 = np.stack([(Md * q.ravel()[free]) for q in shapes[: k + 3]], 1)
        if X0.shape[1] < k + 3:
            X0 = np.concatenate([X0, np.random.default_rng(2).standard_normal((nf, k + 3 - X0.shape[1])) * Md[:, None]], 1)
        X0 /= np.linalg.norm(X0, axis=0)
        # B = M is the operator whose largest eigenvalues are sought: mu = 1 / omega^2
        sol = largest_eigenpairs(lambda X: Md[:, None] * X, mg.apply_K, mg.vcycle, columns(mg.vcycle, X0), k, eta_ok=0.01, deadline=t0 + limit, tell=tell)
        if not sol.converged:
            f1 = math.sqrt(float(e_factor) / max(float(sol.mu[0]), 1e-300)) / (2.0 * math.pi)
            why = (f"minął limit {limit:.0f} s", f"the limit of {limit:.0f} s has passed") if sol.out_of_time else ("solver nie zbiegł", "the solver did not converge")
            return {"error": f"Drgań nie policzono, bo {why[0]}.", "error_en": f"Vibration was not computed, because {why[1]}.", "first_mode_below_hz": round(f1, 3), "free_dofs": int(nf),
                    "time_s": round(time.perf_counter() - t0, 2)}
        vals, vecs = float(e_factor) / np.maximum(sol.mu, 1e-300), sol.vectors
        learn("modal", nf, time.perf_counter() - t0, 1, k)
        used, energy_res = "lobpcg_mg", float(sol.eta[:k].max())   # in the energy norm: the plain norm is ruled by the finest details of the grid
    order = np.argsort(vals)[:k]
    vals, vecs = vals[order], vecs[:, order]
    modes, cum = [], np.zeros(3)
    worst_res = 0.0
    for j in range(len(vals)):
        lam = float(max(vals[j], 0.0))
        phi = vecs[:, j]
        Kphi = apply_K(phi)
        lmp = lam * (Md * phi)
        worst_res = max(worst_res, float(np.linalg.norm(Kphi - lmp) / max(float(np.linalg.norm(lmp)), 1e-300)) if energy_res is None else energy_res)
        mphi = Md * phi
        gen_mass = float(phi @ mphi)
        u = np.zeros(fem.ndof)
        u[free] = phi
        gam = np.array([float(mphi[(free % 3) == d].sum()) for d in range(3)])  # phi^T M r_d
        eff = gam ** 2 / max(gen_mass, 1e-30) / max(m_total, 1e-30)
        cum += eff
        en = np.array([float((mnode * u[d::3] ** 2).sum()) for d in range(3)])
        share = en / max(en.sum(), 1e-30)
        f_hz = float(np.sqrt(lam) / (2.0 * np.pi))
        modes.append(dict(
            mode=j + 1, f_hz=round(f_hz, 4), period_s=round(1.0 / f_hz, 5) if f_hz > 0 else None,
            mass_participation={a: round(float(v), 4) for a, v in zip("xyz", eff)},
            direction_share={a: round(float(v), 4) for a, v in zip("xyz", share)},
            dominant="xyz"[int(np.argmax(share))],
        ))
    res = dict(
        n_requested=int(n), n=len(modes), method=used, e_factor=float(e_factor),
        total_mass_kg=round(m_total * 1e3, 4), free_dofs=int(nf),
        modes=modes, cumulative_mass_participation={a: round(float(v), 4) for a, v in zip("xyz", cum)},
        max_rel_residual=float(f"{worst_res:.2e}"), time_s=round(time.perf_counter() - t0, 2),
    )
    if extra_node_mass_t is not None:  # key only when non-structural mass was added (unchanged report otherwise)
        res["structural_mass_kg"] = round(m_struct * 1e3, 4)
    if k_cap_note:
        res["note"] = k_cap_note
    if worst_res > (1e-3 if energy_res is None else 0.05):
        res["warning"] = f"Postacie słabo zbieżne (residuum {worst_res:.1e}) — zwiększ h_mm albo zmień metodę."
    if return_mode1 and len(vals):  # D10: full first mode vector (the caller removes the key)
        u1 = np.zeros(fem.ndof)
        u1[free] = vecs[:, 0]
        res["_mode1_u"] = u1
    return res


def resolve_alpha_per_k(material: Any, override: Optional[float] = None) -> Tuple[float, str]:
    """Thermal expansion coefficient [1/K] and its source: override > attribute > table > process > default."""
    if override is not None and float(override) > 0.0:
        return float(override), "override"
    attr = getattr(material, "alpha_per_k", None)
    if attr is not None and float(attr) > 0.0:
        return float(attr), "material"
    mid = str(getattr(material, "id", "") or "").strip().lower()
    if mid in THERMAL_ALPHA_PER_K:
        return THERMAL_ALPHA_PER_K[mid], "table"
    import re

    words = set(re.findall(r"[a-z0-9ąćęłńóśźż]+", str(getattr(material, "process", "") or "").lower()))
    for key, val in _ALPHA_BY_PROCESS:
        if key in words:
            return val, "process"
    return DEFAULT_ALPHA_PER_K, "default"


# ------------------------------------------------------------------------------------------- voxelisation
def _column_hits(mesh, h: float, origin, shape):
    """Where the vertical lines through the voxel centres meet the surface: (column id, z, surface faces up), sorted."""
    nx, ny, _nz = shape
    ox, oy, _oz = origin
    eps = np.array([1.37e-4, 2.71e-4]) * h
    tri = np.asarray(mesh.vertices, dtype=np.float64)[np.asarray(mesh.faces)]
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    xmin = tri[:, :, 0].min(1); xmax = tri[:, :, 0].max(1)
    ymin = tri[:, :, 1].min(1); ymax = tri[:, :, 1].max(1)
    i0 = np.maximum(np.ceil((xmin - ox - eps[0]) / h - 0.5).astype(np.int64), 0)              # only the lines of this grid: a triangle may be far larger
    i1 = np.minimum(np.floor((xmax - ox - eps[0]) / h - 0.5).astype(np.int64), nx - 1)
    j0 = np.maximum(np.ceil((ymin - oy - eps[1]) / h - 0.5).astype(np.int64), 0)
    j1 = np.minimum(np.floor((ymax - oy - eps[1]) / h - 0.5).astype(np.int64), ny - 1)
    ni = np.maximum(i1 - i0 + 1, 0); nj = np.maximum(j1 - j0 + 1, 0)
    cnt = ni * nj
    keep = cnt > 0
    tid = np.repeat(np.flatnonzero(keep), cnt[keep])
    start = np.repeat(np.cumsum(cnt[keep]) - cnt[keep], cnt[keep])
    loc = np.arange(len(tid)) - start
    nj_t = nj[tid]
    ii = i0[tid] + loc // nj_t
    jj = j0[tid] + loc % nj_t
    px = ox + (ii + 0.5) * h + eps[0]
    py = oy + (jj + 0.5) * h + eps[1]
    A, B, C = a[tid], b[tid], c[tid]
    d = (B[:, 0] - A[:, 0]) * (C[:, 1] - A[:, 1]) - (C[:, 0] - A[:, 0]) * (B[:, 1] - A[:, 1])
    ok = np.abs(d) > 1e-14
    w1 = (B[:, 0] - px) * (C[:, 1] - py) - (C[:, 0] - px) * (B[:, 1] - py)
    w2 = (C[:, 0] - px) * (A[:, 1] - py) - (A[:, 0] - px) * (C[:, 1] - py)
    w3 = (A[:, 0] - px) * (B[:, 1] - py) - (B[:, 0] - px) * (A[:, 1] - py)
    with np.errstate(divide="ignore", invalid="ignore"):
        l1, l2, l3 = w1 / d, w2 / d, w3 / d
        zhit = l1 * A[:, 2] + l2 * B[:, 2] + l3 * C[:, 2]
    inside = ok & (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
    ii, jj, zhit, up = ii[inside], jj[inside], zhit[inside], d[inside] > 0.0
    valid = (ii >= 0) & (ii < nx) & (jj >= 0) & (jj < ny)
    ii, jj, zhit, up = ii[valid], jj[valid], zhit[valid], up[valid]
    col = ii * ny + jj
    order = np.lexsort((zhit, col))
    return col[order], zhit[order], up[order]


def _voxelize(mesh, h: float, origin, shape):
    """Solid voxels (centre inside mesh) by ray parity along Z columns. Returns (solid, odd_columns)."""
    nx, ny, nz = shape
    oz = origin[2]
    col, zhit, _up = _column_hits(mesh, h, origin, shape)
    _ucol, first, counts = np.unique(col, return_index=True, return_counts=True)
    odd = counts % 2 == 1
    diff = np.zeros((nx * ny, nz + 1), dtype=np.int16)
    rank = np.arange(len(col)) - np.repeat(first, counts)
    good = np.repeat(~odd, counts)
    zin = zhit[(rank % 2 == 0) & good]
    zout = zhit[(rank % 2 == 1) & good]
    cpair = col[(rank % 2 == 0) & good]
    k0 = np.clip(np.ceil((zin - oz) / h - 0.5).astype(np.int64), 0, nz)
    k1 = np.clip(np.floor((zout - oz) / h - 0.5).astype(np.int64) + 1, 0, nz)
    m = k1 > k0
    np.add.at(diff, (cpair[m], k0[m]), 1)
    np.add.at(diff, (cpair[m], k1[m]), -1)
    solid = (np.cumsum(diff, axis=1, dtype=np.int16)[:, :nz] > 0).reshape(nx, ny, nz)
    return solid, int(odd.sum())


voxelize_mesh = _voxelize


FILL_RAYS = 8                # vertical rays through every column of elements, each at its own x and its own y inside the column


def _voxel_fraction(mesh, h, origin, shape):
    """Filled part of every element: exact along z, to 1/8 of the element along x and y.

    Half elements (2 x 2 x 2 points) are not enough: a wall three elements thick could then come out 17% too thick or too thin,
    that is up to 60% too stiff in bending.
    """
    nx, ny, nz = shape
    fill = np.zeros((nx * ny, nz + 2), dtype=np.float32)
    nodd = np.zeros(nx * ny, dtype=bool)
    for k in range(FILL_RAYS):
        at = np.array([k + 0.5, int(f"{k:03b}"[::-1], 2) + 0.5]) / FILL_RAYS
        col, z, _up = _column_hits(mesh, h, (origin[0] + (at[0] - 0.5) * h, origin[1] + (at[1] - 0.5) * h, origin[2]), shape)
        ids, first, counts = np.unique(col, return_index=True, return_counts=True)
        odd = counts % 2 == 1
        nodd[ids[odd]] = True
        way = np.where((np.arange(len(col)) - np.repeat(first, counts)) % 2 == 0, 1.0, -1.0) * np.repeat(~odd, counts)
        p = np.clip((z - origin[2]) / h, 0.0, float(nz))
        cell = np.floor(p).astype(np.int64)
        np.add.at(fill, (col, cell), (way * (1.0 - (p - cell))).astype(np.float32))      # the cell of the border gets its part, the cells above it the rest
        np.add.at(fill, (col, cell + 1), (way * (p - cell)).astype(np.float32))
    frac = np.cumsum(fill, axis=1, dtype=np.float64)[:, :nz] / FILL_RAYS
    return np.clip(np.round(frac, 4), 0.0, 1.0).reshape(nx, ny, nz).astype(np.float32), int(nodd.sum())


def _grid_for(bounds, h, pad=1):
    lo = np.floor(np.asarray(bounds[0]) / h) * h - pad * h
    hi = np.ceil(np.asarray(bounds[1]) / h) * h + pad * h
    shape = tuple(int(round(v)) for v in (hi - lo) / h)
    return lo, shape


def _elements_per_wall(mesh, h: float, max_elements: int) -> Optional[float]:
    """Elements of size h across the thin walls and bars of the body, capped at 3 (= enough).

    A place is d thick when a ball of diameter d fits there (corners next to the ball count with it). The answer is the
    largest d for which at most THIN_SHARE of the volume is thinner than d, so edges and single tips do not decide.
    """
    from biotopo.engine.distance import distance

    box_mm3 = float(np.prod(np.maximum(np.asarray(mesh.extents, float), h)))
    h0 = float(np.clip(h / 4.0, (box_mm3 / (60.0 * max_elements)) ** (1.0 / 3.0), h))
    lo, shape = _grid_for(mesh.bounds, h0)
    solid, _ = _voxelize(mesh, h0, lo, shape)
    total = int(solid.sum())
    if total == 0:
        return None
    # An odd number of layers reads one h0 too thick, an even one is exact. On a fine probe this only avoids a false alarm
    # at exactly 3 elements; on a coarse one (large light bodies, limited memory) it would hide thin walls: take the mean.
    depth = distance(solid) * h0 - (0.25 * h0 if h0 > h / 3.0 else 0.0)

    def thin_share(d: float) -> float:
        core = depth >= 0.5 * d
        if not core.any():
            return 1.0
        return float(np.count_nonzero(solid & (distance(~core) * h0 > 0.75 * d + 0.5 * h0))) / total

    if thin_share(MIN_ELEMENTS_PER_WALL * h) <= THIN_SHARE:
        return MIN_ELEMENTS_PER_WALL
    low, high = 0.0, MIN_ELEMENTS_PER_WALL
    for _ in range(3):
        mid = 0.5 * (low + high)
        low, high = (mid, high) if thin_share(mid * h) <= THIN_SHARE else (low, mid)
    return round(0.5 * (low + high), 1)


def _thinnest_member(mesh, h0: float, max_elements: int) -> Tuple[float, float]:
    """(thickness of the thinnest members [mm], solid volume [mm3]) on a probe grid of step h0.

    Thickness = 2 x distance to the surface on the medial ridge, 5th percentile, so single tips do not decide.
    """
    from scipy.ndimage import maximum_filter

    from biotopo.engine.distance import distance

    lo, shape = _grid_for(mesh.bounds, h0)
    while np.prod(shape) > 120 * max_elements:  # memory of very large parts (> ~1.5 m)
        h0 *= 1.25
        lo, shape = _grid_for(mesh.bounds, h0)
    solid, _ = _voxelize(mesh, h0, lo, shape)
    t_min = float("nan")
    if solid.any():
        edt = distance(solid) * h0
        vals = 2.0 * edt[(edt >= maximum_filter(edt, size=3)) & solid]
        if vals.size:
            t_min = float(np.percentile(vals, 5))
    return t_min, float(solid.sum()) * h0 ** 3


def auto_voxel_size(mesh, max_elements: int = DEFAULT_MAX_ELEMENTS) -> Dict[str, float]:
    """h ≈ thinnest member / 3, clamped to [0.5, 3] mm and to the element budget."""
    if mesh is None or len(getattr(mesh, "faces", ())) == 0 or mesh.bounds is None:
        return {"h_mm": MAX_H_MM, "thinnest_member_mm": float("nan"), "h_budget_mm": MAX_H_MM}
    ext = np.asarray(mesh.extents, float)
    if ext.size != 3 or float(ext.max()) <= 0.0:
        return {"h_mm": MAX_H_MM, "thinnest_member_mm": float("nan"), "h_budget_mm": MAX_H_MM}
    # probe grid fine enough to see thin skins of large parts (a 870 mm chair at /120 = 7 mm missed 3-5 mm shells)
    t_min, solid_mm3 = _thinnest_member(mesh, float(np.clip(ext.max() / 320.0, 0.5, 3.0)), max_elements)
    vol = float(abs(mesh.volume)) if mesh.is_volume else solid_mm3
    h_budget = (max(vol, 1.0) / float(max_elements)) ** (1.0 / 3.0)
    h_thin = (t_min / 3.0) if np.isfinite(t_min) else MAX_H_MM
    h_thin = min(h_thin, float(ext.min()) / 16.0)  # at least ~16 voxels across the thinnest overall dimension
    h = float(np.clip(max(h_thin, h_budget), MIN_H_MM, MAX_H_MM))
    return {"h_mm": h, "thinnest_member_mm": t_min, "h_budget_mm": h_budget}


# ------------------------------------------------------------------------------------------- FEM
def _surface_points(el: np.ndarray, ids: np.ndarray, fill: np.ndarray) -> np.ndarray:
    """Where the stress of the partly filled elements `ids` is read: (n, 8, 3) points in the unit cube.

    The surface is taken as a plane across the outward normal (from the filling around the element) that leaves the right part
    of the cube below it; corners above the plane move back to it. The depth used is not the filling f but 1 - (1 - f)^4: the
    stiffness of such an element is spread over all of it, which makes a wall of n elements up to 3/n^2 too stiff in bending,
    and reading the stress that much further out gives back what the stiffness took away (rectangular section, f on both
    sides, 2-4 elements across: within 7%). In plain tension the place makes no difference.
    """
    f = fill[tuple(el[ids].T)].astype(np.float64)
    pad = np.pad(fill, 1)
    out = np.zeros((len(ids), 3))
    for off in np.ndindex(3, 3, 3):
        d = np.asarray(off) - 1
        if d.any():
            out -= (pad[tuple((el[ids] + 1 + d).T)] / float(np.abs(d).sum()))[:, None] * d
    side = out >= 0.0
    n = np.abs(out) + 0.01 * np.abs(out).max(1, initial=0.0)[:, None] + 1e-6
    n /= n.sum(1)[:, None]
    want = (1.0 - (1.0 - np.clip(f, 0.0, 1.0)) ** 4) * 6.0 * n.prod(1)
    lo, hi = np.zeros(len(ids)), np.ones(len(ids))
    for _ in range(24):                                                       # volume of the cube below the plane n.x = c
        c = 0.5 * (lo + hi)
        vol = c ** 3 - (np.maximum(c[:, None] - n, 0.0) ** 3).sum(1) + (np.maximum(c[:, None] - 1.0 + n, 0.0) ** 3).sum(1)
        low = vol < want
        lo, hi = np.where(low, c, lo), np.where(low, hi, c)
    corner = np.asarray(CORNERS, dtype=np.float64)[None]
    x = np.where(side[:, None], corner, 1.0 - corner)                          # corner numbers stay, axes turned so that the normal points up
    up = (x * n[:, None]).sum(2)
    x = x * np.minimum(1.0, hi[:, None] / np.maximum(up, 1e-12))[:, :, None]
    return np.where(side[:, None], x, 1.0 - x)


def _share_below(values: np.ndarray, volume: np.ndarray, pct: float) -> float:
    """The value that `pct` percent of the material stays below."""
    order = np.argsort(values)
    total = np.cumsum(volume[order])
    return float(values[order][min(int(np.searchsorted(total, 0.01 * pct * total[-1])), len(order) - 1)])


class _VoxelFEM:
    """Hex8 voxel model. `h` = voxel edge in model mm (geometry: nxyz/exyz); `scale` = model_scale, the physics
    (stiffness, loads, stresses, mass) uses the real element edge `self.h = h * scale`."""

    def __init__(self, solid, h, origin, E, nu, frac, scale: float = 1.0):
        self.h_geo = float(h)
        self.scale = float(scale)
        self.h = float(h) * self.scale
        nx, ny, nz = solid.shape
        el = np.argwhere(solid)
        self.el = el
        self.E_elem = np.broadcast_to(np.asarray(E, dtype=np.float64), (self.nel,))
        self.E = float(np.mean(self.E_elem)) if self.nel > 0 else float(np.mean(np.asarray(E, dtype=np.float64)))
        ny1, nz1 = ny + 1, nz + 1
        gn = np.stack([((el[:, 0] + a) * ny1 + (el[:, 1] + b)) * nz1 + (el[:, 2] + c) for a, b, c in CORNERS], 1)
        used, inv = np.unique(gn.ravel(), return_inverse=True)
        self.enodes = inv.reshape(gn.shape).astype(np.int64)
        self.nn = len(used)
        k = used % nz1; t = used // nz1; j = t % ny1; i = t // ny1
        self.nxyz = np.asarray(origin, float) + np.stack([i, j, k], 1) * self.h_geo
        self.exyz = np.asarray(origin, float) + (el + 0.5) * self.h_geo
        KE, D, B0 = hex8_unit_matrices(nu)
        self.KE, self.D, self.B0 = KE, D, B0
        self.B_corner = np.stack([_strain_displacement(*(2.0 * c - 1.0)) for c in CORNERS])
        self.mean_dilatation = nu > 0.42                                 # as in hex8_unit_matrices
        self.ndof = 3 * self.nn
        self.frac = frac[el[:, 0], el[:, 1], el[:, 2]].astype(np.float64)
        self.edof = (3 * self.enodes[:, :, None] + np.arange(3)).reshape(-1, 24)
        self.partial = np.flatnonzero(self.frac < 0.999)
        self.reach = _surface_points(el, self.partial, np.asarray(frac, dtype=np.float32) * solid) if len(self.partial) else np.zeros((0, 8, 3))
        self.extra_K: Optional[Tuple[np.ndarray, np.ndarray]] = None  # D10: (element ids, (n, 24, 24)) coating blocks

    @property
    def nel(self) -> int:
        return len(self.el)

    def _assemble(self, free):
        fmap = np.full(self.ndof, -1, dtype=np.int64)
        fmap[free] = np.arange(len(free))
        nf = len(free)
        ke_unit = (self.h * self.KE).ravel()
        # Chunked CSR blocks merged pairwise (tree): O(n log n) work and ~2x final memory, instead of one huge COO
        # (576 entries per element x 16 B) or repeated CSR additions (quadratic copying).
        blocks = []
        ch = 40000
        for s0 in range(0, self.nel, ch):
            ed = fmap[self.edof[s0:s0 + ch]]
            r = np.repeat(ed, 24, axis=1).ravel()
            c = np.tile(ed, (1, 24)).ravel()
            v = ((self.frac[s0:s0 + ch] * self.E_elem[s0:s0 + ch])[:, None] * ke_unit[None, :]).ravel()
            ok = (r >= 0) & (c >= 0)
            blk = sp.coo_matrix((v[ok], (r[ok].astype(np.int32), c[ok].astype(np.int32))), shape=(nf, nf)).tocsr()
            del r, c, v, ok
            blocks.append(blk)
            while len(blocks) >= 2 and blocks[-1].nnz >= 0.5 * blocks[-2].nnz:
                b2 = blocks.pop()
                b1 = blocks.pop()
                blocks.append(b1 + b2)
        if self.extra_K is not None:  # D10 coating (absolute stiffness [N/mm], not scaled by E_elem / frac)
            x_ids, x_ke = self.extra_K
            ed = fmap[self.edof[x_ids]]
            r = np.repeat(ed, 24, axis=1).ravel()
            c = np.tile(ed, (1, 24)).ravel()
            v = np.asarray(x_ke, dtype=np.float64).reshape(len(x_ids), -1).ravel()
            ok = (r >= 0) & (c >= 0)
            blocks.append(sp.coo_matrix((v[ok], (r[ok].astype(np.int32), c[ok].astype(np.int32))),
                                        shape=(nf, nf)).tocsr())
        while len(blocks) > 1:
            b2 = blocks.pop()
            b1 = blocks.pop()
            blocks.append(b1 + b2)
        return blocks[0] if blocks else sp.csr_matrix((nf, nf))

    def solve(self, f, fixed_dofs, tol=1e-8):
        us, used, res = self.solve_many([f], fixed_dofs, tol=tol)
        return us[0], used, res

    # D21a: floor AMG-CG tolerance above attainable accuracy of ill-conditioned voxel systems
    # (SuperLU on BM-02 gives 2.2e-8 > 1e-8; pyamg cg recomputes true residual every 8 it. and stalls).
    AMG_TOL_FLOOR = 1e-6
    AMG_MAXITER = 500
    DIRECT_FALLBACK_MAX_FREE = 250_000
    VOXEL_MG_MIN_FREE = 45_000  # D22: below this the sparse LU path is faster and exact

    def solve_many(self, fs, fixed_dofs, tol=1e-8, *, solver="auto", threads="auto"):
        """Solve K u = f for several load cases with one assembly/factorisation.

        Independent of compute engine (`classic` / `v2`):
          - ``solver="auto"`` (default): Voxel-MG above ~45k free DOF; direct/AMG below or on fallback.
          - ``solver="mg"``: always try Voxel-MG first (with fallback to classic CSR on error).
          - ``solver="amg"``: force classic pyamg AMG-CG path.
          - ``solver="direct"``: force SuperLU direct factorization (with fallback to AMG on error).
          - ``threads="auto"``: all cores but one (`cores.check_threads`); or explicit int >= 1. The numbers do not depend on it.
        """
        solver_req = str(solver or "auto").strip().lower()
        if solver_req not in ("auto", "mg", "amg", "direct"):
            raise ValueError(f"Nieznany final_check_solver={solver!r}; dozwolone: 'auto', 'mg', 'amg', 'direct'.")
        if isinstance(threads, str):
            if threads.strip().lower() != "auto":
                raise ValueError(f"Nieznany final_check_threads={threads!r}; dozwolone: 'auto' lub liczba całkowita >= 1.")
            n_threads_auto = True
            n_threads_val = 1
        else:
            n_threads_auto = False
            n_threads_val = max(1, int(threads))

        self.solver_fallback_reason = None
        self.v2_fallback_reason = None
        fixed = np.zeros(self.ndof, bool)
        fixed[fixed_dofs] = True
        free = np.flatnonzero(~fixed)
        if len(free) == 0:
            return [np.zeros(self.ndof) for _ in fs], "fixed", 0.0

        n_threads = check_threads() if n_threads_auto else n_threads_val
        try_mg = solver_req == "mg" or (solver_req == "auto" and len(free) > self.VOXEL_MG_MIN_FREE)
        if try_mg:
            from biotopo.engine.voxel_mg_solver import VoxelMGError, solve_voxel_mg

            try:
                with numba_threads(n_threads):
                    us, info = solve_voxel_mg(
                        self.el,
                        self.frac,
                        self.E_elem,
                        None,
                        self.h,
                        fs,
                        fixed_dofs,
                        tol=max(float(tol), self.AMG_TOL_FLOOR),
                        ke_unit=self.KE,
                        extra_K=self.extra_K,
                        fallback="none",
                        parallel=True,                              # also with one thread: the same order of sums, so the same digits
                    )
                self.v2_info = {k: v for k, v in info.items() if k != "levels"}
                return us, info["solver"], float(info["rel_residual"])
            except (VoxelMGError, MemoryError) as exc:
                reason = f"{type(exc).__name__}: {exc}"
                self.solver_fallback_reason = reason
                self.v2_fallback_reason = reason

        K = self._assemble(free)
        used = "direct"
        state: Dict[str, Any] = {"ml2": None, "lu": None, "fallback": None}
        use_direct = solver_req == "direct" or (solver_req in ("auto", "mg") and len(free) <= self.VOXEL_MG_MIN_FREE)
        if use_direct:
            from scipy.sparse.linalg import factorized

            try:
                lu = factorized(K.tocsc())
                solve_one = lambda b: lu(b)  # noqa: E731
            except Exception as exc:
                if solver_req == "direct":
                    self.solver_fallback_reason = f"{type(exc).__name__}: {exc}"
                    use_direct = False
                else:
                    raise
        if not use_direct:
            import pyamg

            xyz = self.nxyz - self.nxyz.mean(0)
            Bn = np.zeros((self.ndof, 6))
            for d in range(3):
                Bn[d::3, d] = 1.0
            x, y, z = xyz.T
            Bn[1::3, 3], Bn[2::3, 3] = -z, y
            Bn[0::3, 4], Bn[2::3, 4] = z, -x
            Bn[0::3, 5], Bn[1::3, 5] = -y, x
            ml = pyamg.smoothed_aggregation_solver(K, B=Bn[free], max_coarse=500)
            used = "amg_cg"
            amg_tol = max(float(tol), self.AMG_TOL_FLOOR)

            def solve_one(b):
                nb = float(np.linalg.norm(b)) or 1.0
                uf = ml.solve(b, tol=amg_tol, accel="cg", maxiter=self.AMG_MAXITER)
                if not np.all(np.isfinite(uf)) or float(np.linalg.norm(b - K @ uf)) / nb > 1e-5:
                    if len(free) <= self.DIRECT_FALLBACK_MAX_FREE:
                        if state["lu"] is None:
                            from scipy.sparse.linalg import factorized

                            state["lu"] = factorized(K.tocsc())
                        uf = state["lu"](b)
                        state["fallback"] = "direct"
                    else:
                        if state["ml2"] is None:
                            state["ml2"] = pyamg.smoothed_aggregation_solver(
                                K, B=Bn[free], max_coarse=500,
                                presmoother=("jacobi", {"omega": 0.5, "iterations": 2}),
                                postsmoother=("jacobi", {"omega": 0.5, "iterations": 2}),
                            )
                        uf = state["ml2"].solve(b, tol=amg_tol, accel="cg", maxiter=2000)
                        state["fallback"] = "amg_cg_jacobi"
                return uf

        us, worst = [], 0.0
        for f in fs:
            b = f[free]
            nb = float(np.linalg.norm(b)) or 1.0
            uf = solve_one(b)
            res = float(np.linalg.norm(b - K @ uf)) / nb
            if not np.all(np.isfinite(uf)) or res > 1e-4:
                raise RuntimeError(f"Final-check FEM did not converge (solver={used}, rel. residual={res:.2e}).")
            worst = max(worst, res)
            u = np.zeros(self.ndof)
            u[free] = uf
            us.append(u)
        if used == "amg_cg" and state["fallback"]:
            used = f"amg_cg+{state['fallback']}"
            if self.solver_fallback_reason is None:
                self.solver_fallback_reason = f"amg_cg residual > 1e-5; fell back to {state['fallback']}"
        return us, used, worst

    def stresses(self, u, ids=slice(None)):
        """Mean stress of every element (its middle), or of the elements `ids`: for forces in a section and for buckling. For strength see `node_stresses`."""
        eps = u[self.edof[ids]] @ self.B0.T / self.h
        return self.E_elem[ids][:, None] * (eps @ self.D.T)

    def node_stresses(self, u, initial=None, part=None):
        """Stresses at 8 points on the border of every element: (values (m, 6), rows (nel, 8)).

        Full elements: their corners, averaged over the elements that meet there. Elements that the surface cuts: points moved
        from the corners towards the material (`_surface_points`), interpolated between the averaged corners.

        Bending is largest on the surface; the middle of an element lies half an element below it and shows only 1 - 1/n of
        it (n = elements across the wall). Single corners would show it too, but on slanted surfaces they add peaks of the
        stair steps that grow on finer grids; the mean over the neighbours does not (measured in tests/test_v16_surface_stress.py).
        `initial`: stress per element to subtract (temperature). `part`: number of the material per element; no averaging across.
        """
        if part is None:                                                   # the nodes are numbered without gaps already
            count, rows = self.nn, self.enodes
        else:
            used, rows = np.unique((self.enodes + self.nn * np.asarray(part, dtype=np.int64)[:, None]).ravel(), return_inverse=True)
            count, rows = len(used), rows.reshape(self.nel, 8)
        weight = np.bincount(rows.ravel(), np.repeat(self.frac, 8), count)
        plain = np.array(self.B_corner)                                        # strain at every corner from the 24 displacements
        if self.mean_dilatation:                                               # nearly incompressible: as in the stiffness, volume change is taken from the middle
            plain[:, :3] += (self.B0[:3].sum(0) - plain[:, :3].sum(1))[:, None] / 3.0
        at_corner = np.ascontiguousarray((self.D @ plain).transpose(0, 2, 1))   # (8, 24, 6): stress for E = h = 1
        total = corner_sums(u, self.edof, rows, self.el[:, 0], self.frac, self.E_elem / self.h, at_corner, initial, count)
        if total is None:
            ue, total = u[self.edof], np.zeros((count, 6))
            for c in range(8):
                s = (self.E_elem / self.h)[:, None] * (ue @ at_corner[c])
                if initial is not None:
                    s -= initial
                for k in range(6):
                    total[:, k] += np.bincount(rows[:, c], s[:, k] * self.frac, count)
        total /= np.maximum(weight, 1e-300)[:, None]
        if len(self.partial) == 0:
            return total, rows
        more = np.empty((8 * len(self.partial), 6))
        for a in range(0, len(self.partial), 50_000):
            x = self.reach[a:a + 50_000]
            w = np.where(np.asarray(CORNERS)[None, None] == 1, x[:, :, None], 1.0 - x[:, :, None]).prod(3)       # (n, points, corners)
            more[8 * a:8 * (a + len(x))] = np.einsum("npc,nck->npk", w, total[rows[self.partial[a:a + 50_000]]]).reshape(-1, 6)
        rows = rows.copy()
        rows[self.partial] = len(total) + np.arange(len(more)).reshape(-1, 8)
        return np.concatenate([total, more]), rows

    def reactions(self, u, f):
        """What the supports do to the body: K u - f per node (nn, 3) [N]; zero (to the accuracy of the solver) at free nodes."""
        out = np.zeros(self.ndof)
        for a in range(0, self.nel, 50_000):
            ed, k = self.edof[a:a + 50_000], (self.frac * self.E_elem * self.h)[a:a + 50_000, None]
            out += np.bincount(ed.ravel(), (k * (u[ed] @ self.KE)).ravel(), self.ndof)
        if self.extra_K is not None:
            ids, ke = self.extra_K
            ed = self.edof[ids]
            out += np.bincount(ed.ravel(), np.einsum("nij,nj->ni", np.asarray(ke).reshape(len(ids), 24, 24), u[ed]).ravel(), self.ndof)
        return (out - f).reshape(-1, 3)

    def thermal_load(self, alpha_dt):
        """Equivalent nodal forces and initial stress for a uniform initial strain eps0 = alpha*dT (per element).

        f = sum_e frac_e * h^2 * B0^T sigma0_e  (exact for constant sigma0 on a Hex8 cube),
        sigma0_e = E_e * D * eps0_e; the true stress is then sigma = E D (B u - eps0) = stresses(u) - sigma0.
        """
        a = np.broadcast_to(np.asarray(alpha_dt, dtype=np.float64), (self.nel,))
        unit = self.D @ np.array([1.0, 1.0, 1.0, 0.0, 0.0, 0.0])            # D eps0 for eps0 = 1 (E = 1)
        sig0 = (self.E_elem * a)[:, None] * unit[None, :]                  # MPa, (nel, 6)
        fe_unit = (self.h ** 2) * (self.B0.T @ unit)                       # (24,)
        f = np.zeros(self.ndof)
        np.add.at(f, self.edof.ravel(), ((self.frac * self.E_elem * a)[:, None] * fe_unit[None, :]).ravel())
        return f, sig0

    def gravity_load(self, rho_elem, acc_m_s2):
        """Nodal body force [N] of the element masses (frac * rho * h_real^3) in acceleration `acc_m_s2` (3-vector),
        lumped 1/8 per corner (consistent for a constant body force on a Hex8 cube). Returns (f, mass_kg)."""
        rho = np.broadcast_to(np.asarray(rho_elem, dtype=np.float64), (self.nel,))
        m_kg = self.frac * rho * self.h ** 3 * 1e-9
        f = np.zeros(self.ndof)
        acc = np.asarray(acc_m_s2, dtype=np.float64)
        for d in range(3):
            if acc[d] != 0.0:
                np.add.at(f, 3 * self.enodes.ravel() + d, np.repeat(m_kg * acc[d] / 8.0, 8))
        return f, float(m_kg.sum())


def _zone_nodes(fem, zone, margin, exact: bool = False):
    """Nodes of a support or load zone, widened by `margin` (one element).

    `exact` (bodies from outside, whose author gives real contact places): nodes in the zone itself, and only if there are
    none, the nearest ones within `margin`. So a line support stays a line; widened by an element it would hold the
    rotation of the end, too.
    """
    from biotopo.engine.topo_solver import zone_sdf

    if exact and zone.shape == "box":                                          # zone_sdf makes boxes at least 1 mm wide
        half = np.array([zone.radius, zone.hole_radius or zone.radius, 0.5 * zone.height])
        d = np.linalg.norm(np.maximum(np.abs(fem.nxyz - np.asarray(zone.center)) - half, 0.0), axis=1)
    else:
        d = zone_sdf(fem.nxyz[:, 0], fem.nxyz[:, 1], fem.nxyz[:, 2], zone)
    if exact and len(d):
        near = max(float(d.min()), 0.0)
        return np.flatnonzero(d <= near + 1e-3 * fem.h_geo) if near <= margin else np.zeros(0, np.int64)
    return np.flatnonzero(d <= margin)


def _near_mask(fem, nodes, rad):
    from scipy.spatial import cKDTree

    if len(nodes) == 0:
        return np.zeros(fem.nel, bool)
    d, _ = cKDTree(fem.nxyz[np.unique(nodes)]).query(fem.exyz, k=1)
    return d <= rad


# ------------------------------------------------------------------------------------------- public API
def _drop_hinged_parts(main: np.ndarray) -> Tuple[np.ndarray, int]:
    """Remove parts that hang on the rest of the voxel body only by an element edge or corner.

    Two elements that share one edge form a hinge: the part turns freely, so the stiffness matrix is singular. Such
    parts carry nothing; any load on them (self weight, snow) has no static answer and stops the solver. A part stays
    when it shares at least three non-collinear nodes with the body. Returns (mask, number of removed parts).
    """
    from scipy.ndimage import label

    lab, n = label(main)                                  # face neighbours only
    if n <= 1:
        return main, 0
    cells = np.argwhere(main)
    owner = lab[main]
    order = np.argsort(owner, kind="stable")
    cells = cells[order]
    ends = np.cumsum(np.bincount(owner, minlength=n + 1))
    parts = [cells[ends[i - 1]:ends[i]] for i in range(1, n + 1)]
    corners = np.asarray(CORNERS)

    def nodes(part: np.ndarray) -> np.ndarray:
        return np.unique((part[:, None, :] + corners[None]).reshape(-1, 3), axis=0)

    held = np.zeros(np.asarray(main.shape) + 1, dtype=bool)
    waiting = sorted(range(n), key=lambda i: -len(parts[i]))
    keep = [waiting.pop(0)]
    held[tuple(nodes(parts[keep[0]]).T)] = True
    part_nodes = {i: nodes(parts[i]) for i in waiting}
    grew = True
    while grew and waiting:
        grew = False
        for i in list(waiting):
            nd = part_nodes[i]
            shared = nd[held[tuple(nd.T)]]
            if len(shared) >= 3 and np.linalg.matrix_rank((shared - shared[0]).astype(float)) >= 2:
                held[tuple(nd.T)] = True
                waiting.remove(i)
                keep.append(i)
                grew = True
    if not waiting:
        return main, 0
    out = np.zeros_like(main)
    for i in keep:
        out[tuple(parts[i].T)] = True
    return out, len(waiting)


def _largest_component(frac):
    """Return (main_mask, loose_parts_count, loose_volume_pct), or (None, 0, 0.0) if empty.

    Parts held only by an element edge count as loose (see `_drop_hinged_parts`).
    """
    from scipy.ndimage import generate_binary_structure, label

    solid = frac >= 0.125
    lab, ncomp = label(solid, structure=generate_binary_structure(3, 2))
    if ncomp == 0:
        return None, 0, 0.0
    sizes = np.bincount(lab.ravel())
    sizes[0] = 0
    main = lab == int(sizes.argmax())
    small = int(((sizes > 0) & (np.arange(len(sizes)) != int(sizes.argmax()))).sum())
    main, hinged = _drop_hinged_parts(main)
    small += hinged
    loose_pct = round(100.0 * (1.0 - main.sum() / max(solid.sum(), 1)), 2)
    return main, small, loose_pct



_AXES = "xyz"


def _contact_patches(fem, zones: List[Tuple[Any, np.ndarray]]) -> List[Tuple[List[Any], np.ndarray]]:
    """Support nodes grouped into places of contact (one zone may hold several feet, two zones may share one): (zones, nodes)."""
    from scipy.ndimage import label

    held = [(z, nd) for z, nd in zones if len(nd)]
    if not held:
        return []
    nodes = np.unique(np.concatenate([nd for _z, nd in held]))
    ijk = np.rint((fem.nxyz[nodes] - fem.nxyz[nodes].min(0)) / fem.h_geo).astype(np.int64)
    grid = np.zeros(ijk.max(0) + 1, bool)
    grid[tuple(ijk.T)] = True
    lab = label(grid, structure=np.ones((3, 3, 3)))[0][tuple(ijk.T)]
    out = []
    for i in range(1, int(lab.max()) + 1):
        own = nodes[lab == i]
        out.append(([z for z, nd in held if np.isin(own, nd, assume_unique=True).any()], own))
    return out


def _rigid_body_free_motions(nxyz: np.ndarray, dofs: np.ndarray) -> Optional[str]:
    """None when the constrained DOFs remove all 6 rigid-body motions; else a Polish description of a free one."""
    return _rigid_body_check(nxyz, dofs)[0]


def _rigid_body_check(nxyz: np.ndarray, dofs: np.ndarray) -> Tuple[Optional[str], float]:
    """(message or None, conditioning). Conditioning = lambda_min / lambda_max of R^T R (1 = ideal); below ~1e-3 the
    supports hold some motion only through the size of the support patch (a warning, not an error).

    R (rows = constrained DOFs, columns = 3 translations + 3 rotations about the centroid, coordinates scaled by the
    body size) must have full column rank. Checks axes first (nothing blocks X / Y / Z at all), then the rank.
    """
    dofs = np.asarray(dofs, dtype=np.int64)
    if dofs.size == 0:
        return "brak jakiejkolwiek blokady podpar", 0.0
    node, ax = dofs // 3, dofs % 3
    for a in range(3):
        if not np.any(ax == a):
            return (f"brak blokady w osi {_AXES[a].upper()} (\u017cadna podpora nie blokuje przesuwu w {_AXES[a].upper()}"
                    f"; dodaj '{_AXES[a]}' do fixed_dofs jednej ze stref podparcia)"), 0.0
    pts = np.asarray(nxyz, dtype=np.float64)
    c = pts[np.unique(node)].mean(0)                       # rotations about the centroid of the supported nodes
    L = float(np.ptp(pts, axis=0).max()) or 1.0
    r = (pts[node] - c) / L
    R = np.zeros((len(dofs), 6))
    R[np.arange(len(dofs)), ax] = 1.0                      # translation along the DOF axis
    rx, ry, rz = r[:, 0], r[:, 1], r[:, 2]
    # u = omega x r: u_x = wy*rz - wz*ry ; u_y = wz*rx - wx*rz ; u_z = wx*ry - wy*rx
    R[ax == 0, 4] = rz[ax == 0]
    R[ax == 0, 5] = -ry[ax == 0]
    R[ax == 1, 5] = rx[ax == 1]
    R[ax == 1, 3] = -rz[ax == 1]
    R[ax == 2, 3] = ry[ax == 2]
    R[ax == 2, 4] = -rx[ax == 2]
    lam, vec = np.linalg.eigh(R.T @ R)
    cond = float(lam[0] / max(float(lam[-1]), 1e-30))
    if lam[0] > 1e-10 * max(float(lam[-1]), 1e-30):
        return None, cond
    v = vec[:, 0]
    comp = np.abs(v)
    names = ["przesuw w osi X", "przesuw w osi Y", "przesuw w osi Z", "obr\u00f3t wok\u00f3\u0142 osi X", "obr\u00f3t wok\u00f3\u0142 osi Y",
             "obr\u00f3t wok\u00f3\u0142 osi Z"]
    order = np.argsort(-comp)
    desc = names[int(order[0])]
    if comp[order[1]] > 0.35:
        desc += " z " + names[int(order[1])].replace("przesuw w osi", "przesuwem w osi").replace("obr\u00f3t wok\u00f3\u0142",
                                                                                          "obrotem wok\u00f3\u0142")
    return (f"uk\u0142ad geometrycznie zmienny: bry\u0142a mo\u017ce si\u0119 swobodnie poruszy\u0107 ({desc}, wzgl\u0119dem punktu podparcia); "
            f"doda\u0107 blokad\u0119 albo podpor\u0119"), cond


def _surface_load(fem, item: Any, h: float, scale: float) -> Tuple[Optional[np.ndarray], float]:
    """`loads.surface_loads` item as nodal forces of 1 kPa and the loaded plan area [mm2, real object].

    One rule per (x, y) column: the highest element whose top lies in `z_mm` (within half an element) carries the load, if
    that top is exposed. A column cut by the edge of the box counts with the part of its area that lies inside, and the
    force acts in the middle of that part.
    """
    ex = fem.exyz
    share, mid = np.ones(fem.nel), np.full((fem.nel, 2), 0.5)
    for ax, rng in ((0, item.x_mm), (1, item.y_mm)):
        if rng is not None:
            a, b = (np.clip((q - ex[:, ax]) / h + 0.5, 0.0, 1.0) for q in rng)
            share, mid[:, ax] = share * (b - a), 0.5 * (a + b)
    ok = share > 1e-9
    if item.z_mm is not None:
        ok &= (ex[:, 2] + h / 2 >= item.z_mm[0] - h / 2) & (ex[:, 2] + h / 2 <= item.z_mm[1] + h / 2)
    ids = np.flatnonzero(ok)
    if len(ids) == 0:
        return None, 0.0
    el = fem.el
    col = el[:, 0].astype(np.int64) * (int(el[:, 1].max()) + 1) + el[:, 1]
    order = ids[np.lexsort((el[ids, 2], col[ids]))]
    last = np.r_[col[order][1:] != col[order][:-1], True]
    top = order[last]                                                      # highest candidate of every column
    code = col * (int(el[:, 2].max()) + 2) + el[:, 2]
    top = top[~np.isin(code[top] + 1, code)]                               # covered by material above: not a surface
    if len(top) == 0:
        return None, 0.0
    area = share[top] * (h * scale) ** 2
    above = np.flatnonzero(np.asarray(CORNERS)[:, 2] == 1)
    cx, cy = np.asarray(CORNERS, dtype=float)[above, :2].T
    xi, eta = mid[top, 0][:, None], mid[top, 1][:, None]
    w = (cx * xi + (1 - cx) * (1 - xi)) * (cy * eta + (1 - cy) * (1 - eta))      # bilinear shape functions at the middle of the loaded part
    f = np.zeros(fem.ndof)
    np.add.at(f, 3 * fem.enodes[top][:, above].ravel() + 2, -(area[:, None] * 1e-3 * w).ravel())
    return f, float(area.sum())


def _largest_principal(s: np.ndarray) -> np.ndarray:
    """Largest principal stress of (n, 6) stresses xx, yy, zz, xy, yz, zx (closed form)."""
    m = s[:, :3].mean(1)
    d = s[:, :3] - m[:, None]
    j2 = 0.5 * (d ** 2).sum(1) + (s[:, 3:] ** 2).sum(1)
    j3 = (d[:, 0] * d[:, 1] * d[:, 2] + 2.0 * s[:, 3] * s[:, 4] * s[:, 5]
          - d[:, 0] * s[:, 4] ** 2 - d[:, 1] * s[:, 5] ** 2 - d[:, 2] * s[:, 3] ** 2)
    r = np.sqrt(np.maximum(j2, 0.0) / 3.0)
    c = np.clip(j3 / np.maximum(2.0 * r ** 3, 1e-300), -1.0, 1.0)
    return m + 2.0 * r * np.cos(np.arccos(c) / 3.0)


def _seen_from_above(mesh: Any, h: float, x: Optional[Sequence[float]] = None, y: Optional[Sequence[float]] = None, z: Optional[Sequence[float]] = None) -> float:
    """Plan area [mm2] of the body as it is, not of its grid: a sheet thinner than the grid vanishes there and its load with it.

    Triangles that face up are painted from the lowest to the highest; what is on top counts, inside the ranges when they are given.
    """
    from PIL import Image, ImageDraw

    up = np.asarray(mesh.face_normals)[:, 2] > 1e-3
    tri = np.asarray(mesh.triangles, dtype=np.float64)[up]
    if len(tri) == 0:
        return 0.0
    tri = tri[np.argsort(tri[:, :, 2].mean(1), kind="stable")]
    lo, hi = tri[:, :, :2].reshape(-1, 2).min(0), tri[:, :, :2].reshape(-1, 2).max(0)
    px = max(0.5 * h, float((hi - lo).max()) / 3000.0)
    size = np.maximum(np.ceil((hi - lo) / px).astype(int), 1)
    image = Image.new("I", (int(size[0]), int(size[1])), 0)
    draw = ImageDraw.Draw(image)
    for i, q in enumerate(((tri[:, :, :2] - lo) / px - 0.5).reshape(-1, 6).tolist(), 1):
        draw.polygon(q, fill=i)
    top = np.asarray(image)
    row, col = np.nonzero(top)
    keep = np.ones(len(row), bool)
    for rng, at in ((x, lo[0] + (col + 0.5) * px), (y, lo[1] + (row + 0.5) * px), (z, tri[:, :, 2].mean(1)[top[row, col] - 1])):
        if rng is not None:
            keep &= (at >= rng[0]) & (at <= rng[1])
    return float(keep.sum()) * px ** 2


def _snow_load(fem, solid_shape, kpa: float, dyn: float):
    """Snow on the top face of the highest element of every (x, y) column (projected area), downward.

    Returns (vector, info) or (None, info). Force per column = kpa * h_real^2 * dyn, 1/4 on each node of the top face.
    """
    nx, ny, nz = solid_shape
    ix, iy, iz = fem.el[:, 0], fem.el[:, 1], fem.el[:, 2]
    key = ix * ny + iy
    top_k = np.full(nx * ny, -1, dtype=np.int64)
    np.maximum.at(top_k, key, iz)
    top = np.flatnonzero(iz == top_k[key])
    if len(top) == 0:
        return None, {"kpa": kpa, "columns": 0}
    top_corners = np.flatnonzero(np.asarray(CORNERS)[:, 2] == 1)
    nodes = fem.enodes[top][:, top_corners]
    f_col = kpa * 1e-3 * fem.h ** 2 * dyn                       # N per column (kPa = 1e-3 N/mm^2)
    vec = np.zeros(fem.ndof)
    np.add.at(vec, 3 * nodes.ravel() + 2, -f_col / 4.0)
    return vec, {"kpa": kpa, "columns": int(len(top)), "area_m2": round(len(top) * fem.h ** 2 * 1e-6, 6),
                 "force_n": float(f"{f_col * len(top):.6g}")}


def _wind_loads(fem, solid_shape, kpa: float, dir_deg: float, dyn: float):
    """Wind pressure on the windward face of the first element of every (transverse, z) ray, in +w and -w.

    Direction w = (cos, sin) of `wind_dir_deg` (blows towards +w). Returns ({'+': vec, '-': vec}, info).
    """
    nx, ny, nz = solid_shape
    rad = np.radians(float(dir_deg))
    wx, wy = float(np.cos(rad)), float(np.sin(rad))
    hg = fem.h_geo
    X, Y = fem.exyz[:, 0], fem.exyz[:, 1]
    iz = fem.el[:, 2]
    t = X * (-wy) + Y * wx
    along = X * wx + Y * wy
    bin_w = max(hg * abs(wy), hg * abs(wx), 1e-4)
    bin_t = np.floor((t - t.min()) / bin_w + 1e-4).astype(np.int64)
    ray = bin_t * nz + iz
    corners = np.asarray(CORNERS)
    out: Dict[str, np.ndarray] = {}
    info: Dict[str, Any] = {"kpa": kpa, "dir_deg": float(dir_deg)}
    area_each = bin_w * fem.scale * fem.h                       # real area of one ray [mm^2]
    for sign, tag in ((1.0, "+"), (-1.0, "-")):
        order = np.lexsort((sign * along, ray))
        first = np.r_[True, ray[order][1:] != ray[order][:-1]]
        sel = order[first]
        wv = np.array([sign * wx, sign * wy])
        ax = int(np.argmax(np.abs(wv)))
        side = 0 if wv[ax] > 0 else 1                          # windward face: opposite to the flow direction
        fn = np.flatnonzero(corners[:, ax] == side)
        nodes = fem.enodes[sel][:, fn]
        f_ray = kpa * 1e-3 * area_each * dyn
        vec = np.zeros(fem.ndof)
        for d in range(2):
            if abs(wv[d]) > 1e-12:
                np.add.at(vec, 3 * nodes.ravel() + d, f_ray * wv[d] / 4.0)
        out[tag] = vec
        info[f"windward_area_m2_{'plus' if tag == '+' else 'minus'}"] = round(len(sel) * area_each * 1e-6, 6)
        info[f"force_n_{'plus' if tag == '+' else 'minus'}"] = float(f"{f_ray * len(sel):.6g}")
    return out, info


def _d15_setup_orthotropy(fem, cfg, mat_src, nu: float, is_core_elem) -> Dict[str, Any]:
    """D15: replace the isotropic unit D / KE of `fem` by the rotated transversely isotropic layer matrix.

    Returns the report header (or {'error': ...}); the resolved strengths travel in the private key `_strengths`.
    ez_ratio / strengths: argument > material attribute (`ez_ratio`, `fdm_strengths_mpa`) > defaults from
    yield_mpa, compressive_strength_ratio and z_strength_factor.
    """
    from biotopo.engine import orthotropic_mechanics as om

    ez, ez_src = cfg.ez_ratio, "argument"
    if ez is None:
        attr = getattr(mat_src, "ez_ratio", None)
        if attr is not None and float(attr) > 0.0:
            ez, ez_src = float(attr), "material"
        else:
            ez, ez_src = om.DEFAULT_EZ_RATIO, "default"
    try:
        Dg = om.build_orthotropic_D_matrix(1.0, nu, ez, cfg.axis, cfg.nu_z, cfg.gz_ratio)
    except ValueError as exc:
        return {"error": f"orthotropic_print_axis: {exc}"}
    fem.D = Dg
    fem.KE = om.hex8_unit_stiffness_from_D(Dg)
    fem.mean_dilatation = False
    try:
        strengths = om.default_fdm_strengths(float(getattr(mat_src, "yield_mpa", 0.0) or 0.0) or 1.0,
                                             float(getattr(mat_src, "compressive_strength_ratio", 1.0) or 1.0),
                                             float(getattr(mat_src, "z_strength_factor", 1.0) or 1.0))
    except (TypeError, ValueError) as exc:
        return {"error": f"material: {exc}"}
    st_src = "material (yield_mpa, compressive_strength_ratio, z_strength_factor)"
    mat_st = getattr(mat_src, "fdm_strengths_mpa", None)
    if isinstance(mat_st, dict) and mat_st:
        for k, v in mat_st.items():
            if k not in om.STRENGTH_KEYS:
                continue
            if isinstance(v, bool):
                return {"error": f"material.fdm_strengths_mpa.{k} musi być skończoną liczbą > 0 (podano {v!r})"}
            try:
                fv = float(v)
            except (TypeError, ValueError):
                return {"error": f"material.fdm_strengths_mpa.{k}: niepoprawna wartość {v!r}"}
            if not np.isfinite(fv) or fv <= 0.0:
                return {"error": f"material.fdm_strengths_mpa.{k} musi być skończoną liczbą > 0 (podano {v!r})"}
            strengths[k] = fv
        st_src = "material (fdm_strengths_mpa)"
    if cfg.strengths:
        strengths.update(cfg.strengths)
        st_src = "argument" if set(cfg.strengths) >= set(om.STRENGTH_KEYS) else st_src + " + argument"
    nu_z = nu if cfg.nu_z is None else float(cfg.nu_z)
    gz = (ez * (1.0 + nu) / (1.0 + nu_z)) if cfg.gz_ratio is None else float(cfg.gz_ratio)
    info: Dict[str, Any] = {
        "print_axis": [round(float(v), 6) for v in cfg.axis], "ez_ratio": round(float(ez), 6),
        "ez_ratio_source": ez_src, "nu": nu, "nu_z": nu_z, "gz_ratio": round(gz, 6),
        "strengths_mpa": {k: round(float(v), 4) for k, v in strengths.items()}, "strengths_source": st_src,
        "f_star": cfg.f_star, "_strengths": strengths, "notes": [],
    }
    if nu > 0.42:
        info["notes"].append("pełne całkowanie 2x2x2 (bez SRI) — przy nu > 0.42 możliwe blokowanie objętościowe")
    if is_core_elem is not None:  # one KE per model: the core gets the skin's layers (split = separate task)
        info["core_orthotropy_assumed"] = "same_as_skin"
        info["warning"] = ("rdzeń kompozytu dostaje tę samą ortotropię co skóra (jedna macierz KE na model); "
                           "Tsai-Wu liczony tylko w skórze — sztywność rdzenia jest przybliżona")
    return info


def _d15_reports(out, fem, fixed_dofs, names, us, t_factors, case_stress, surface_stress, cases, core, pool, allow_elem,
                 ortho_cfg, ortho_info, n_buckling: int, fat_cfg, is_core_elem, has_coating: bool,
                 target: float, b_target: Tuple[float, str] = (2.0, "max(target_safety_factor, 2.0)"),
                 f_target: Optional[Tuple[float, str]] = None, buckling_level: str = "exact",
                 buckling_limit_s: Optional[float] = None) -> None:
    """D15 opt-in reports (`orthotropic`, `buckling`, `fatigue`) on the solved static cases (in place on `out`).

    `case_stress(u, tf)`: mean stress of every element (buckling); `surface_stress(u, tf)`: corner stresses (strength)."""
    from biotopo.engine import orthotropic_mechanics as om

    multi = len(names) > 1
    if ortho_info is not None:
        t1 = time.perf_counter()
        mask, pm = core, pool
        if is_core_elem is not None and (core & ~is_core_elem).any():
            mask = core & ~is_core_elem
            pm = pool & ~is_core_elem if (pool & ~is_core_elem).any() else mask
        rows = []
        for name, u, tf in zip(names, us, t_factors):
            table, at = surface_stress(u, tf)                      # the worst corner of every element, for each index on its own
            tw = om.compute_tsai_wu_index(table, ortho_cfg.axis, ortho_info["_strengths"], f_star=ortho_cfg.f_star)
            fi, fd = tw["fi"][at], tw["fi_delam"][at].max(1)
            gov = np.take_along_axis(tw["delam_share"][at], fi.argmax(1)[:, None], 1)[:, 0]
            fi = fi.max(1)
            ids = np.flatnonzero(pm)
            i_max = int(ids[int(np.argmax(fi[ids]))])
            p98 = _share_below(fi[mask], fem.frac[mask], 98)
            rows.append(dict(name=name, p98=p98, max_excl=float(fi[i_max]), idx=i_max, d98=_share_below(fd[mask], fem.frac[mask], 98),
                             risk=100.0 * float((fd[mask] >= 1.0 / max(target, 1e-9)).mean()), gov=100.0 * float((gov[mask & (fi >= p98)] > 0.5).mean())))
        r98 = max(rows, key=lambda r: r["p98"])
        rmx = max(rows, key=lambda r: r["max_excl"])
        sf98_raw = 1.0 / max(r98["p98"], 1e-9)       # decisions on unrounded values, rounding only for the report
        sfmx_raw = 1.0 / max(rmx["max_excl"], 1e-9)
        sf98, sfmx = round(min(99.0, sf98_raw), 2), round(min(99.0, sfmx_raw), 2)
        rep = {k: v for k, v in ortho_info.items() if not k.startswith("_")}
        rep.update(
            exact={"sf_tsai_wu_p98": min(99.0, sf98_raw), "sf_tsai_wu_max_excl": min(99.0, sfmx_raw)},
            tsai_wu_p98=round(r98["p98"], 4), sf_tsai_wu_p98=sf98, tsai_wu_max_excl=round(rmx["max_excl"], 4),
            sf_tsai_wu_max_excl=sfmx, hotspot_mm=[round(float(v), 1) for v in fem.exyz[rmx["idx"]]],
            delamination_fi_p98=round(max(r["d98"] for r in rows), 4),
            delamination_risk_pct=round(max(r["risk"] for r in rows), 3),
            delamination_threshold_fi=round(1.0 / max(target, 1e-9), 4),
            delamination_governs_pct=round(r98["gov"], 2), governing_case=r98["name"],
            ok=bool(sf98_raw >= target and sfmx_raw >= 1.0), time_s=round(time.perf_counter() - t1, 3),
        )
        if multi:
            rep["cases"] = [{"name": r["name"], "sf_tsai_wu_p98": round(min(99.0, 1.0 / max(r["p98"], 1e-9)), 2),
                             "sf_tsai_wu_max_excl": round(min(99.0, 1.0 / max(r["max_excl"], 1e-9)), 2),
                             "delamination_risk_pct": round(r["risk"], 3)} for r in rows]
        rep["notes"] = list(rep["notes"]) + [
            "FI = 1/R (liniowy w obciążeniu): FI = 1 na powierzchni Tsai-Wu; sf_tsai_wu = 1/FI względem "
            "wytrzymałości charakterystycznych (strengths_mpa), bez z_strength_factor jako globalnej redukcji",
            "delamination_risk_pct = % wokseli (frac >= 0.5) z FI_delam >= 1/target (otwieranie + ścinanie "
            "międzywarstwowe); sf_p98 / vm_* powyżej liczone są na naprężeniach z modelu ortotropowego",
        ]
        out["orthotropic"] = rep
    if n_buckling > 0 and (buckling_level == "concept" or fem.ndof - len(np.unique(fixed_dofs)) > om.BUCKLING_DIRECT_MAX_DOF):
        from biotopo.engine.buckling_levels import analyse

        out["buckling"] = analyse(fem, fixed_dofs, names, us, lambda i: case_stress(us[i], t_factors[i]), n_buckling, b_target, buckling_level, buckling_limit_s, out.get("elements_per_wall"))
        if has_coating:
            out["buckling"]["not_modelled"] = ["naprężenia membranowe powłoki (D10) w K_G"] + list(out["buckling"].get("not_modelled") or [])
    elif n_buckling > 0:
        report_progress("Liczę wyboczenie…", "Computing buckling…")
        bt, bt_src = float(b_target[0]), str(b_target[1])
        t1 = time.perf_counter()
        try:
            fixed = np.zeros(fem.ndof, bool)
            fixed[np.asarray(fixed_dofs, dtype=np.int64)] = True
            free = np.flatnonzero(~fixed)
            K = fem._assemble(free)
            K_solve = None
            rows = []
            for i in range(len(names)):  # every case: compression of a slender member may sit in any of them
                report_progress(f"Wyboczenie: układ {i + 1} z {len(names)}, „{names[i]}”…", f"Buckling: case {i + 1} of {len(names)}, “{names[i]}”…")
                s_i = case_stress(us[i], t_factors[i])
                comp = om.has_compression(s_i)
                try:
                    if comp and K_solve is None:
                        import scipy.sparse.linalg as spla

                        K_solve = spla.splu(K.tocsc()).solve
                    KG = (om.assemble_geometric_stiffness(fem.enodes, s_i, fem.h, fem.nn, frac=fem.frac)[free][:, free]
                          if comp else sp.csr_matrix((len(free), len(free))))
                    r = om.solve_linear_buckling(K, KG, k=n_buckling, K_solve=K_solve, compressive=comp, check_shift=bt)
                except ComputationCancelled:
                    raise
                except Exception as exc:  # one failing case makes the result inconclusive, not a pass
                    r = {"status": "failed", "lambdas": [], "lambda_crit": None, "max_rel_residual": 0.0,
                         "method": "error", "error": str(exc)}
                ok_i, basis_i, why_i = om.buckling_verdict(r, bt)
                rows.append(dict(name=names[i], ok=ok_i, basis=basis_i, reason=why_i, **r))
            oks = [r["ok"] for r in rows]
            ok = False if any(o is False for o in oks) else (None if any(o is None for o in oks) else True)
            live = [r for r in rows if r["lambda_crit"] is not None]
            g = min(live, key=lambda r: r["lambda_crit"]) if live else (
                next((r for r in rows if r["ok"] is not True), rows[0]))
            lam = g["lambda_crit"]
            rep = {
                "modes_requested": int(n_buckling),
                "status": {True: "ok", False: "fails", None: "inconclusive"}[ok], "ok": ok, "target": bt,
                "target_source": bt_src,
                "case": g["name"], "lambda_crit": None if lam is None else round(float(lam), 5),
                "lambdas": [round(float(v), 5) for v in g["lambdas"]],
                "method": g["method"], "free_dofs": int(len(free)),
                "max_rel_residual": float(f"{max(r['max_rel_residual'] for r in rows):.2e}"),
                "cases_analysed": len(rows),
                "cases": [{"name": r["name"], "status": r["status"], "ok": r["ok"], "basis": r["basis"],
                           "reason": r["reason"],
                           "lambda_crit": None if r["lambda_crit"] is None else round(float(r["lambda_crit"]), 5),
                           **({"sturm_negative_count": r["sturm"]["negative_count"]} if r.get("sturm") else {}),
                           **({"lambda_lower_bound": r["lambda_lower_bound"]} if r.get("lambda_lower_bound")
                              is not None else {}),
                           **({"error": r["error"]} if r.get("error") else {}),
                           **({"note": r["note"]} if r.get("note") else {})} for r in rows],
                "time_s": round(time.perf_counter() - t1, 3),
                "note": ("λ = mnożnik całego stanu naprężeń przypadku (z ciężarem własnym i temperaturą, jeśli są); "
                         "wyboczenie liniowe bez imperfekcji — dla konstrukcji wrażliwych na imperfekcje "
                         "(cienkie powłoki) wynik jest nieostrożny; ok = True tylko przy dowiedzionym λ_crit ≥ target "
                         "(test Sturma K + target·K_G, pełne widmo albo zbieżny solver), nierozstrzygnięte nie zalicza "
                         "meets_target"),
            }
            if ok is None:
                rep["warning"] = next(r["reason"] for r in rows if r["ok"] is None)
            from biotopo.engine.buckling_levels import LEVEL_NAMES

            rep.update(level="exact", level_pl=LEVEL_NAMES["exact"][0], level_en=LEVEL_NAMES["exact"][1])
            if lam is not None:
                rep["pl"] = f"Wyboczenie, {rep['level_pl']}: przy ok. {pl_num(f'{lam:.3g}')}-krotnym obciążeniu, układ „{g['name']}”."
                rep["en"] = f"Buckling, {rep['level_en']}: at about {lam:.3g} times the load, case “{g['name']}”."
            if has_coating:
                rep["not_modelled"] = ["naprężenia membranowe powłoki (D10) w K_G"]
            out["buckling"] = rep
        except ComputationCancelled:
            raise
        except Exception as exc:  # the static check stays valid; an unanswered buckling request does not pass
            out["buckling"] = {"error": f"Analiza wyboczenia nie powiodła się: {exc}", "ok": None,
                               "status": "inconclusive", "target": bt, "target_source": bt_src}
    if fat_cfg is not None:
        t1 = time.perf_counter()
        su = fat_cfg["ultimate_mpa"]
        se_fix = fat_cfg.get("endurance_limit_mpa")
        ft, ft_src = f_target if f_target is not None else (target, "target_safety_factor")
        su_arr = np.broadcast_to(np.asarray(allow_elem if su is None else su, dtype=np.float64), (fem.nel,))
        f_mask, f_pool = core, pool
        core_masked = False
        if is_core_elem is not None and (core & ~is_core_elem).any():
            f_mask = core & ~is_core_elem
            f_pool = pool & ~is_core_elem if (pool & ~is_core_elem).any() else f_mask
            core_masked = True
        mask_ids = np.flatnonzero(f_mask)
        pool_in_mask = f_pool[f_mask]
        rows = []
        for name, u, tf in zip(names, us, t_factors):
            table, at = surface_stress(u, tf)                      # corners of the elements: cracks start on the surface
            su_row = np.zeros(len(table))
            su_row[at[f_mask].ravel()] = np.repeat(su_arr[f_mask], 8)
            asked = np.flatnonzero(su_row > 0.0)                   # without the core of a composite
            gd = om.compute_goodman_safety_factor(om.signed_von_mises(table[asked]), su_row[asked], fat_cfg["n_cycles"], fat_cfg["r_ratio"],
                                                  fat_cfg["basquin_b"], endurance_mpa=se_fix)
            use_row = np.zeros(len(table))
            use_row[asked] = gd["usage"]
            use_m = use_row[at[f_mask]].max(1)
            ids_local = np.flatnonzero(pool_in_mask)
            i_local = int(ids_local[int(np.argmax(use_m[ids_local]))])
            i_max = int(mask_ids[i_local])
            rows.append(dict(name=name, u98=_share_below(use_m, fem.frac[mask_ids], 98), umax=float(use_m[i_local]), idx=i_max))
        r98 = max(rows, key=lambda r: r["u98"])
        rmx = max(rows, key=lambda r: r["umax"])
        sf98_raw = 1.0 / max(r98["u98"], 1e-9)
        sfmx_raw = 1.0 / max(rmx["umax"], 1e-9)
        sf98, sfmx = round(min(99.0, sf98_raw), 2), round(min(99.0, sfmx_raw), 2)
        rep = {
            "n_cycles": fat_cfg["n_cycles"], "r_ratio": fat_cfg["r_ratio"], "basquin_b": fat_cfg["basquin_b"],
            "se_source": "endurance_limit_mpa" if se_fix is not None else "basquin S_u·N^b",
            "ultimate_source": "argument" if su is not None else "allowable_mpa",
            "stress_measure": "signed von Mises (znak I1)",
            "exact": {"sf_goodman_p98": min(99.0, sf98_raw), "sf_goodman_min_excl": min(99.0, sfmx_raw)},
            "sf_goodman_p98": sf98, "sf_goodman_min_excl": sfmx, "governing_case": r98["name"],
            "hotspot_mm": [round(float(v), 1) for v in fem.exyz[rmx["idx"]]],
            "ok": bool(sf98_raw >= ft and sfmx_raw >= 1.0), "target": ft, "target_source": ft_src,
            "time_s": round(time.perf_counter() - t1, 3),
            "note": ("cykl od σmin = R·σmax do σmax = pełny stan przypadku; S_e(N) = S_u·N^b (Basquin), Goodman bez "
                     "premii za ściskające naprężenie średnie; b = -0.12 to wartość robocza dla FDM, nie stała "
                     "zwalidowana"),
        }
        if se_fix is None:
            rep["se_over_su"] = round(float(fat_cfg["n_cycles"] ** fat_cfg["basquin_b"]), 5)
        else:
            rep["endurance_limit_mpa"] = se_fix
            rep["note"] = ("cykl od σmin = R·σmax do σmax = pełny stan przypadku; S_e = endurance_limit_mpa (podana "
                           "wytrzymałość zmęczeniowa przy N cyklach), S_u ogranicza naprężenie średnie; Goodman bez "
                           "premii za ściskające naprężenie średnie")
        if core_masked:
            rep["core_masked_out"] = True
            rep["note"] += "; w kompozycie skóra–rdzeń zmęczenie liczone tylko dla elementów skóry (rdzeń wyłączony)"
        if multi:
            rep["cases"] = [{"name": r["name"], "sf_goodman_p98": round(min(99.0, 1.0 / max(r["u98"], 1e-9)), 2)}
                            for r in rows]
        out["fatigue"] = rep
        out["fatigue_ok"] = rep["ok"]               # separate top-level fields (Antigravity decision 2026-12-19)
        out["fatigue_sf_p98"] = sf98


# ---- v1.6: one verdict and one sentence for every place that shows the result
_NOT_MODELLED = (  # prefix in `not_modelled` -> words of the PL / EN sentence
    ("ciężar własny", "ciężar własny", "self-weight"),
    ("śnieg (brak wierzchu bryły)", "śnieg (brak wierzchu bryły)", "snow (no top surface)"),
    ("reszty śniegu: część bryły jest za cienka dla siatki, policzono", "reszty śniegu: część bryły jest za cienka dla siatki, policzono", "the rest of the snow: a part of the body is too thin for the grid, computed"),
    ("reszty obciążenia: część bryły jest za cienka dla siatki, policzono", "reszty obciążenia: część bryły jest za cienka dla siatki, policzono", "the rest of the load: a part of the body is too thin for the grid, computed"),
    ("porównanie z rzadszą siatką, bo zabrakło pamięci", "porównania z rzadszą siatką, bo zabrakło pamięci", "the comparison with a coarser grid, because memory ran out"),
    ("porównanie z rzadszą siatką", "porównania z rzadszą siatką", "the comparison with a coarser grid"),
    ("drobny otwór albo szczelina: ", "drobnego otworu albo szczeliny, których siatka nie widzi: ", "a small opening or slit that the grid does not see: "),
    ("oderwane części bryły", "oderwanych części bryły", "detached parts of the body"),
    ("wiatr jako parcie z boku i ssanie od góry", "wiatru jako parcia z boku i ssania od góry", "wind as pressure from the side and suction from above"),
    ("śnieg", "śnieg", "snow"), ("wiatr", "wiatr", "wind"),
    ("bryła inna niż opis projektu", "bryła inna niż opis projektu", "a body that differs from the project"), ("cienka warstwa na powierzchni", "cienka warstwa na powierzchni", "the coating"),
    ("kierunek warstw druku", "kierunek warstw druku", "the direction of the print layers"), ("zmęczenie", "zmęczenie", "fatigue"), ("styki segmentów", "styki segmentów", "the joints of the segments"),
    ("drgania", "drgania", "vibration"), ("temperatura", "temperatura", "temperature"), ("inny materiał rdzenia", "inny materiał rdzenia", "another material of the core"),
    ("polecenie, żeby pominąć skalę", "polecenie, żeby pominąć skalę", "the request to leave out the scale"), ("nacisk zadany na płycie", "nacisk zadany na płycie", "the pressure given on a plate"),
    ("dokładność rozwiązania", "dokładność rozwiązania", "the accuracy of the solution"),
    ("obciążenie użytkowe", "obciążenie użytkowe", "live load"),
    ("primary_load_mode=", "ręcznie zadany kierunek obciążenia, primary_load_mode=", "manually set load direction, primary_load_mode="),
    ("poziome parcie na pochyłą płytę", "poziome parcie na pochyłą płytę", "sideways pressure on the inclined plate"),
    ("model_scale=", "skala obiektu, model_scale=", "object scale, model_scale="),
)
_ERRORS_EN = (
    ("Brak podpór albo", "there are no supports, or no load zone touches the main body"),
    ("Grawitacja 0 g", "gravity of 0 g cancels the zone forces, so there is nothing to check; turn off loads.gravity_scales_live_load if they are not weights"),
    ("Siatka jest za rzadka", "the analysis grid is too coarse: parts with supports or loads are not attached to the main body, reduce h_mm"),
    ("Pusta siatka", "empty mesh, nothing to check"), ("Pusta bryła", "the body is empty after voxelisation"),
    ("Siatka wokseli jest zbyt duża", "the voxel grid is too large for the memory, increase h_mm"),
    ("Za dużo elementów", "too many elements, increase h_mm"), ("Za mało pamięci", "not enough memory, increase h_mm"),
    ("Żaden układ z load_cases", "no load case applies any load"),
    ("Podpory:", "the supports leave a rigid-body motion free"),
)
SEEN = 0.9                 # share of the loaded area of the body that the grid has to have, or a load is missing
MAX_LOOSE_PCT = 2.0        # more of the body than this outside the analysed part: no "holds"
_VERDICT_LABELS = {"pass": ("✅", "Wytrzyma", "Holds"), "fail": ("❌", "Nie wytrzyma", "Does not hold"),
                   "incomplete": ("⚠️", "Nierozstrzygnięte", "Undecided"), "error": ("⚠️", "Nie sprawdzono", "Not checked")}


FEET_FIXED = ("⚠️", "Wytrzyma po przykręceniu stóp", "Holds once the feet are fixed")      # a pass with a condition: `condition` = "feet_fixed" in the verdict


def _with_sliding_feet(fc: Dict[str, Any]) -> Optional[float]:
    """The factor of a thing that only stands and whose feet can spread, when it was computed and is below the need."""
    free, goal = (fc.get("feet") or {}).get("loose"), float(fc.get("target_safety_factor") or 2.0)
    if not isinstance(free, dict) or free.get("sf_max_excl") is None:
        return None
    least = min(float(free["sf_max_excl"]), float(free.get("sf_p98") or free["sf_max_excl"]))
    return least if least < goal else None


def _exact(report: Any, key: str) -> Optional[float]:
    """A factor as it was computed; the rounded one only in reports that hold nothing better (older ones)."""
    if not isinstance(report, dict):
        return None
    v = (report.get("exact") or {}).get(key, report.get(key))
    return None if v is None else float(v)


def _coating_holds(c: Dict[str, Any]) -> bool:
    wrinkling = _exact(c, "wrinkling_sf")
    return (_exact(c, "sf_coating") or 0.0) >= 1.0 and bool(c.get("delamination_ok")) and (wrinkling is None or wrinkling >= 1.0)


def _unasked(part: Dict[str, Any]) -> bool:
    """A rough look at buckling that nobody asked for and that gave no proof, in a body without slender compressed parts: said in
    a notice, no reason to change the verdict."""
    return part.get("requested") is False and not part.get("stopped_by_user") and bool(part.get("status") == "not_computed" or part.get("unproven")) and not part.get("slender")


def _buckling_stopped(part: Any) -> Tuple[str, str]:
    """Why the buckling calculation did not finish, to be put into a sentence (PL, EN): ", bo minął limit 180 s". Empty when it did."""
    if not isinstance(part, dict) or part.get("complete") is not False:
        return "", ""
    pl, en = str(part.get("reason_pl") or ""), str(part.get("reason_en") or "")
    return (", bo " + pl.split(", bo ", 1)[1].rstrip(". ") if ", bo " in pl else ""), (", because " + en.split(", because ", 1)[1].rstrip(". ") if ", because " in en else "")


def _missing_loads(names: List[str], lang: int) -> str:
    """Names from `not_modelled` in words; lang 1 = PL, 2 = EN."""
    res = []
    for name in map(str, names):
        row = next((r for r in _NOT_MODELLED if name.startswith(r[0])), None)
        res.append(row[lang] + name[len(row[0]):] if row else name)
    return ", ".join(res)


def _not_seen_together(out: Dict[str, Any], spec: Any, load_zones: Sequence[Any], by_name: Dict[str, np.ndarray], n_loads: int, cases: List[Dict[str, Any]], own_list: bool) -> None:
    """Report keys and notices about forces that cancel each other and about load cases of the project that this check did not compute.
    `cases`: the given load cases, parsed (empty: all at once or one by one); `own_list`: the check came with a list of its own."""
    from biotopo.engine import load_habits

    ld = spec.loads
    if (cases or getattr(ld, "load_combination", "simultaneous") != "separate") and n_loads > 1:      # forces against each other in one place: together they are nearly nothing
        against = load_habits.opposed(by_name, [z.name for z in load_zones], cases)
        if against:
            out["forces_opposed"] = against
            attach(out, [load_habits.opposed_notice(against)])
    left_cases = load_habits.cases_left_out(_parse_load_cases(ld.load_cases), cases) if own_list and ld.load_cases else []
    if left_cases:                                                          # this check was asked for fewer load cases than the project has
        out["cases_left_out"] = left_cases
        attach(out, [load_habits.cases_left_out_notice(left_cases)])


def _own_weight_gap(own_kg: float, has_own: float, other_n: float, g: float, dyn: float, switched_off: Optional[bool]) -> Dict[str, Any]:
    """Report keys about the own weight that no load case has. `has_own`: the largest part of it in some case; `switched_off`: None when it is on."""
    from biotopo.engine.load_habits import WHOLE

    if not (has_own < 0.9 and own_kg > 0.0 and other_n > 0.0):
        return {}
    lack = own_kg * 9.81 * (g or 1.0) * (1.0 - has_own) * dyn / other_n
    about = {"mass_kg": float(f"{own_kg:.3g}"), "share_pct": float(f"{100.0 * lack:.2g}")}
    if lack > 1.0 - WHOLE:                                                  # the same rule as for every load: it counts as computed when at least 95% of all of it is there
        return {"own_weight_missing": {**about, "computed_pct": round(100.0 * has_own)}}
    return {} if switched_off is None else {"own_weight_left_out": {**about, "switched_off": switched_off}}          # too small to matter, but said


def _tipping_report(feet: np.ndarray, at: np.ndarray, centre: np.ndarray, own_n: float, cases: Sequence[Tuple[str, np.ndarray, float, float]], friction: float) -> Optional[Dict[str, Any]]:
    """The worst case for falling over and for sliding. `cases`: (name, forces without the own weight, largest force of the case, part of the own weight that holds)."""
    from biotopo.engine.stability import tipping

    tip: Optional[Dict[str, Any]] = None
    slide: Optional[Dict[str, Any]] = None
    for name, q, size, share in cases:
        on = np.flatnonzero(np.abs(q).sum(1) > 1e-9 * max(size, 1e-300))
        t = tipping(feet, zip(at[on], q[on]), centre, own_n * share, friction)
        if tip is None or (not t["falls"], t["ok"], t["factor"]) < (not tip["falls"], tip["ok"], tip["factor"]):
            tip = {**t, "case": name}
        if slide is None or (not t["slides"], t["slide_factor"]) < (not slide["slides"], slide["slide_factor"]):
            slide = {**t, "case": name}
    return None if tip is None or slide is None else {**tip, "slide_factor": slide["slide_factor"], "slide_case": slide["case"], "slides": slide["slides"]}


def _deflection_report(fem, zones: List[Tuple[Any, np.ndarray]], us: List[np.ndarray], names: List[str]) -> Dict[str, Any]:
    """Largest deflection (vector length, real mm) and the span L it should be compared with.

    L is stated only when geometry decides it:
      between_supports  the point lies between two supports and no further off their line than half their distance;
                        L = the shortest such distance between support centres
      cantilever        the point is further from every support than the supports are from each other;
                        L = 2 x the distance to the nearest support (usual rule for overhangs)
      unknown           anything else (e.g. sway of a wide frame): no L, no ratio
    Only supports that hold the main direction of the displacement count. The ratio uses the part of the displacement
    across the member (`bending_mm`); when most of it runs along the member (a column getting shorter), L is unknown.
    """
    best = max(range(len(us)), key=lambda i: float(np.square(us[i]).reshape(-1, 3).sum(1).max()))
    length = np.linalg.norm(us[best].reshape(-1, 3), axis=1)
    node = int(np.argmax(length))
    p, umax = fem.nxyz[node], float(length[node])
    out: Dict[str, Any] = {"max_mm": float(f"{umax:.4g}"), "point_mm": [round(float(v), 1) for v in p], "case": names[best],
                           "span_mm": None, "basis": "unknown", "ratio": None, "limit_ratio": DEFLECTION_LIMIT}
    vec = us[best].reshape(-1, 3)[node]
    main_axis = _AXES[int(np.argmax(np.abs(vec)))]
    held = [(_zone_middle(z), fem.nxyz[nd]) for z, nd in zones if len(nd) and main_axis in str(getattr(z, "fixed_dofs", None) or "xyz")]
    if not held:
        return out
    spans, widest = [], 0.0
    for i in range(len(held)):
        for j in range(i + 1, len(held)):
            a, ab = held[i][0], held[j][0] - held[i][0]
            dist = float(np.linalg.norm(ab))
            widest = max(widest, dist)
            if dist < 1e-6:
                continue
            t = float((p - a) @ ab) / dist ** 2
            if 0.1 <= t <= 0.9 and float(np.linalg.norm(p - a - t * ab)) <= 0.5 * dist:
                spans.append((dist, ab / dist))
    root = min((nd[int(np.argmin(np.linalg.norm(nd - p, axis=1)))] for _c, nd in held), key=lambda q: float(np.linalg.norm(q - p)))
    reach = float(np.linalg.norm(p - root))
    if spans:
        basis, (span, along) = "between_supports", min(spans, key=lambda q: q[0])
    elif reach > max(widest, 1e-6):
        basis, span, along = "cantilever", 2.0 * reach, (p - root) / reach
    else:
        return out
    bending = float(np.linalg.norm(vec - float(vec @ along) * along))
    if bending < 0.5 * umax:
        return out
    span *= fem.scale
    out.update(basis=basis, span_mm=round(span, 1), bending_mm=float(f"{bending:.4g}"), ratio=round(span / max(bending, 1e-9), 1))
    return out


def _zone_middle(zone: Any) -> np.ndarray:
    if zone.shape == "polygon" and len(zone.polygon_xy or ()) >= 3:               # `center` places a polygon only along its axis
        return np.asarray([0.5 * (lo + hi) for lo, hi in polygon_zone_bounds(zone)], dtype=np.float64)
    return np.asarray(zone.center, dtype=np.float64)


_SPAN_WORDS = {"between_supports": ("rozstaw podpór", "distance between supports"),
               "cantilever": ("dwukrotny wysięg", "twice the overhang")}


def _spot_words(spot: Dict[str, Any]) -> Tuple[str, str]:
    """What is wrong at the weakest place and what to do about it, without a dot at the end."""
    from biotopo.engine.spot_zoom import worst_of

    where, goal, pct = spot["words"], f"{float(spot['needed']):g}", spot.get("thicker_pct")
    k = f"{math.floor(worst_of(spot) * 100.0) / 100.0:.2f}"
    finer = bool(spot.get("finer_h_mm"))
    seen = ("", "")
    if spot.get("confirmed_h_mm") and float(spot["grid_factor"]) >= float(spot["needed"]):                          # the first grid saw enough, a finer one did not
        was, hh = f"{math.floor(float(spot['grid_factor']) * 100.0) / 100.0:.2f}", f"{float(spot['confirmed_h_mm']):.2g}"
        seen = (f". Na rzadszej siatce wychodziło tu {pl_num(was)}, zapas {pl_num(k)} dało oczko {pl_num(hh)} mm", f". The coarser grid showed {was} here, the factor of {k} comes from cells of {hh} mm")
    if spot["status"] == "unclear" and float(spot["grid_factor"]) >= float(spot["needed"]):
        todo = ("policz je na gęstszej siatce albo pogrub", "compute it on a finer grid or make it thicker") if finer else ("pogrub je", "make it thicker")
        return (f"najsłabsze miejsce ma zapas {pl_num(k)} przy wymaganym {pl_num(goal)}, a siatka jest tam za rzadka, żeby to potwierdzić: {todo[0]} ({where[0]})",
                f"the weakest place has a safety factor of {k} against a target of {goal}, and the grid there is too coarse to confirm it: {todo[1]} ({where[1]})")
    by = (f" o ok. {pct}%", f"about {pct}% ") if pct else ("", "")
    head = (f"najsłabsze miejsce ma zapas {pl_num(k)}, a wymagany jest {pl_num(goal)}", f"the weakest place has a safety factor of {k} and {goal} is required")
    if spot["status"] == "peak":
        more = (", albo policz je na gęstszej siatce", ", or compute it on a finer grid") if finer else ("", "")
        edge = ("; w ostrym rogu rośnie ono z każdą gęstszą siatką, więc sama siatka tego nie naprawi", "; in a sharp corner it grows with every finer grid, so the grid alone will not cure it") if seen[0] else ("", "")
        return (f"{head[0]} ({where[0]}){seen[0]}. Naprężenie skupia się tam w jednym punkcie, jak w ostrym narożu albo łączeniu{edge[0]}: zaokrąglij to miejsce łagodniej, pogrub je{by[0]}{more[0]}",
                f"{head[1]} ({where[1]}){seen[1]}. The stress gathers there at one point, as in a sharp corner or joint{edge[1]}: make it rounder, make it {by[1]}thicker{more[1]}")
    return f"{head[0]}: pogrub je{by[0]} ({where[0]}){seen[0]}", f"{head[1]}: make it {by[1]}thicker ({where[1]}){seen[1]}"


def _spot_call(spot: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return {"h_mm": spot["finer_h_mm"]} if spot.get("finer_h_mm") and spot["status"] in ("unclear", "peak") else None


def _spot_notice(spot: Dict[str, Any]) -> Dict[str, Any]:
    pl, en = _spot_words(spot)
    note = notice("weakest_spot_below_target", pl[0].upper() + pl[1:] + ".", en[0].upper() + en[1:] + ".", call=_spot_call(spot))
    return {**note, "fix": spot["fix"]} if spot.get("fix") else note


def _own_weight_words(own: Dict[str, Any]) -> Tuple[str, str]:
    kg = float(own["mass_kg"])
    mass = f"{kg / 1000.0:.3g} t" if kg >= 1000.0 else f"{kg:.3g} kg"
    if own.get("computed_pct"):
        return f"policzono tylko {own['computed_pct']}% ciężaru własnego (ok. {pl_num(mass)})", f"only {own['computed_pct']}% of the own weight (about {mass}) was computed"
    return f"nie policzono ciężaru własnego (ok. {pl_num(mass)})", f"the own weight (about {mass}) was not computed"


def _own_weight_notice(spec: Any, own: Optional[Dict[str, Any]], in_project: bool, given: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The button turns the own weight on; load cases without it stay and get a copy that has it."""
    if not own:
        return None
    ld = spec.loads
    zero = float(ld.gravity_g) <= 0.0
    pl, en = _own_weight_words(own)
    pct = f"{own['share_pct']:g}"
    out = notice(
        "own_weight_not_computed",
        f"{pl[0].upper()}{pl[1:]}. To {pl_num(pct)}% policzonych sił, więc werdykt bez niego nic nie znaczy.{' Grawitacja jest ustawiona na 0 g.' if zero else ''} Dolicz go (przycisk).",
        f"{en[0].upper()}{en[1:]}. It is {pct}% of the computed forces, so a verdict without it means nothing.{' Gravity is set to 0 g.' if zero else ''} Add it (button).", call=None if in_project else {"self_weight": True})
    if not in_project:
        return out
    patch: Dict[str, Any] = {"include_self_weight": True, **({"gravity_g": 1.0} if zero else {}), **({"self_weight_factor": 1.0} if float(ld.self_weight_factor) < 0.9 else {})}
    light = [c for c in given if c.get("self_weight") is not None and float(c["self_weight"]) < 0.9]
    if given and len(light) == len(given):
        patch["load_cases"] = [*given, *({**{k: v for k, v in c.items() if k != "self_weight"}, "name": f"{c.get('name') or c.get('pattern') or 'full'} + ciężar własny"} for c in light)]
    return {**out, "fix": {"pl": "Dolicz ciężar własny", "en": "Add the own weight", "patch": {"loads": patch}}}


def _least_ratio(d: Dict[str, Any]) -> float:
    """L / deflection with the deflection as large as it may be on this grid."""
    return float(d["ratio"]) * float(d["max_mm"]) / max(float(d.get("may_reach_mm") or d["max_mm"]), 1e-300)


def _deflection_words(d: Any) -> Tuple[str, str]:
    """Sentence about the deflection for the verdict (PL, EN), with a leading space; empty when it is not known."""
    if not isinstance(d, dict) or d.get("max_mm") is None:
        return "", ""
    if max(float(d["max_mm"]), float(d.get("may_reach_mm") or 0.0)) < 0.01 and (d.get("ratio") is None or _least_ratio(d) >= float(d.get("limit_ratio") or DEFLECTION_LIMIT)):
        return " Ugięcie: mniej niż 0,01 mm.", " Deflection: less than 0.01 mm."
    u = f"{float(d['max_mm']):.3g}" if float(d["max_mm"]) < 100 else f"{float(d['max_mm']):.0f}"
    more = ("", "")
    if d.get("may_reach_mm") is not None:
        top = f"{float(f'{float(d["may_reach_mm"]):.2g}'):g}"
        more = (f"; siatka jest rzadka, więc prawdziwe może być większe, nawet ok. {pl_num(top)} mm",
                f"; the grid is coarse, so the real one may be larger, even about {top} mm")
    if d.get("ratio") is None:
        return f" Największe ugięcie: {pl_num(u)} mm{more[0]}.", f" Largest deflection: {u} mm{more[1]}."
    ratio, span = f"L/{math.floor(float(d['ratio']))}", f"{float(d['span_mm']):.0f}"
    limit = float(d.get("limit_ratio") or DEFLECTION_LIMIT)
    if _least_ratio(d) >= limit:
        return f" Największe ugięcie: {pl_num(u)} mm ({ratio}){more[0]}.", f" Largest deflection: {u} mm ({ratio}){more[1]}."
    lim = f"L/{limit:.0f}"
    how = _SPAN_WORDS.get(str(d.get("basis")), ("", ""))
    if float(d["ratio"]) >= limit:                                             # only the error of the grid takes it over the limit
        least = f"L/{math.floor(_least_ratio(d))}"
        return (f" Uwaga, ugięcie może być za duże: {pl_num(u)} mm ({ratio}){more[0]}, czyli {least}, a zwykle dopuszcza się {lim} (L = {span} mm, {how[0]}).",
                f" Note, the deflection may be too large: {u} mm ({ratio}){more[1]}, that is {least}, while {lim} is the usual limit (L = {span} mm, {how[1]}).")
    return (f" Uwaga, duże ugięcie: {pl_num(u)} mm, czyli {ratio}, a zwykle dopuszcza się {lim} (L = {span} mm, {how[0]}){more[0]}.",
            f" Note the large deflection: {u} mm, that is {ratio}, while {lim} is the usual limit (L = {span} mm, {how[1]}){more[1]}.")


def _check_notices(out: Dict[str, Any], h: float, volume_mm3: float, max_elements: int, live_g: float) -> List[Dict[str, str]]:
    """Notices of a finished check: deflection above the usual limit, too few elements across a wall, load factor."""
    from biotopo.engine.stability import falls, slide_words, slides

    res: List[Dict[str, str]] = []
    d = out.get("deflection") or {}
    if d.get("ratio") is not None and _least_ratio(d) < DEFLECTION_LIMIT:
        pl, en = _deflection_words(d)
        res.append(notice("deflection_over_limit", pl.strip() + " Werdykt o wytrzymałości tego nie obejmuje.",
                          en.strip() + " The strength verdict does not cover it."))
    per_wall = out.get("elements_per_wall")
    if per_wall is not None and per_wall < MIN_ELEMENTS_PER_WALL:
        wall = float(per_wall) * h
        need = wall / MIN_ELEMENTS_PER_WALL
        fits = volume_mm3 / max(need, 1e-6) ** 3 <= 1.6 * max_elements
        w, n, hh, hn = f"{wall:.1f}", below(float(per_wall), float(MIN_ELEMENTS_PER_WALL)), f"{h:.2f}", f"{math.floor(need * 100) / 100:.2f}"
        todo = ((f"Ustaw h_mm na {pl_num(hn)} lub mniej.", f"Set h_mm to {hn} or less.") if fits else
                ("Gęstsza siatka przekroczy limit elementów, więc traktuj te liczby jako przybliżone.",
                 "A finer grid would exceed the element limit, so treat these numbers as approximate."))
        res.append(notice(
            "wall_under_three_elements",
            f"Cienkie ściany lub pręty (ok. {pl_num(w)} mm) mają tylko ok. {pl_num(n)} elementu siatki na grubość (h = {pl_num(hh)} mm), "
            f"a potrzeba co najmniej 3. Zapas, ugięcie, drgania i wyboczenie są przez to mniej pewne. {todo[0]}",
            f"Thin walls or bars (about {w} mm) have only about {n} grid elements across (h = {hh} mm), at least 3 are needed. "
            f"Safety factor, deflection, frequencies and buckling are less certain. {todo[1]}"))
    ortho = out.get("orthotropic") if out.get("strength_criterion") == "tsai_wu" else None
    spot = out.get("spot") or {}
    if spot.get("status") in ("weak", "peak", "unclear"):
        res.append(_spot_notice(spot))
    if int(out.get("loose_parts") or 0) > 0 and float(out.get("loose_volume_pct") or 0.0) <= MAX_LOOSE_PCT:
        n, share = int(out["loose_parts"]), float(out.get("loose_volume_pct") or 0.0)
        pct = f"{share:.1f}" if share >= 0.1 else "< 0.1"
        res.append(notice(
            "loose_parts_left_out",
            f"Pominięto {n} {'część' if n == 1 else 'części'} (razem {pl_num(pct)}% bryły), bo w siatce obliczeniowej nie trzymają się reszty. Wynik nie obejmuje ich siły ani ciężaru. Cienki pręt albo ściąg sprawdź z mniejszym h_mm lub pogrub.",
            f"Left out: {n} {'part' if n == 1 else 'parts'} ({pct}% of the body in total), because in the analysis grid they are not attached to the rest. The result does not cover their strength or weight. Check a thin bar or tie with a smaller h_mm, or make it thicker."))
    if int(out.get("odd_columns") or 0) > 0:
        n = int(out["odd_columns"])
        res.append(notice(
            "surface_not_closed",
            f"Powierzchnia bryły ma dziury: {n} pionowych pasów siatki pominięto, więc tam brakuje materiału w obliczeniach. Napraw siatkę (repair) i sprawdź jeszcze raz.",
            f"The surface of the body has holes: {n} vertical columns of the grid were skipped, so material is missing there in the analysis. Repair the mesh and check again."))
    bk = out.get("buckling") or {}
    if bk.get("status") == "not_computed":
        res.append(notice("buckling_not_computed", f"{bk['reason_pl']} Naprężenia i ugięcia są policzone. Smukłe ściskane części sprawdź osobno albo włącz dokładne liczenie wyboczenia.",
                          f"{bk['reason_en']} Stresses and deflections are ready. Check slender compressed parts separately or turn on the exact buckling calculation.", call={"buckling": "exact"}))
    elif bk.get("level") == "concept":
        wide = f"{bk.get('uncertainty_pct', 0)}"
        res.append(notice("buckling_rough", f"{bk['pl']} To wynik zgrubny (niepewność ok. {wide}% po poprawce na siatkę), bez wstępnych krzywizn: cienka powłoka może wyboczyć się dużo wcześniej. Dokładniejszy wynik da dokładne liczenie wyboczenia.",
                          f"{bk['en']} This is a rough result (about {wide}% uncertain after the grid correction) without initial imperfections: a thin shell may buckle much earlier. The exact buckling calculation gives a surer result.", level="info", call={"buckling": "exact"}))
    if out.get("tipping") and not out["tipping"]["ok"]:
        from biotopo.engine.stability import words

        res.append(_foundation_fix(notice("tips_over", *words(out["tipping"])), out))
    if out.get("foundation"):
        from biotopo.engine.stability import LOOSE, foundation_words

        res.append({**notice("on_a_foundation", *foundation_words(out["foundation"]), level="info"), "fix": LOOSE})
    whole = out.get("tipping")
    if slides(whole) and not whole.get("lifts"):
        rubber = float(whole["slide_factor"]) * 0.5 / max(float(whole.get("friction") or 0.3), 1e-9) >= 1.02            # offered only when it is enough
        res.append({**notice("slides", *slide_words(whole)), **({"fix": {"pl": "Dodaj gumowe podkładki pod stopy", "en": "Add rubber pads under the feet", "patch": {"loads": {"floor_friction": 0.5}}}} if rubber else {})})
        if out.get("may_be_founded"):
            res[-1] = _foundation_fix(res[-1], out)
    if out.get("feet") and not out["feet"]["ok"] and not slides(whole) and not falls(whole):      # one message: when the whole thing goes, single feet add nothing
        from biotopo.engine.stability import grip_words

        from biotopo.engine import loose_feet

        short = _with_sliding_feet(out) is not None                                     # nearly as strong as with held feet, but below the need: not "no screws needed"
        after = loose_feet.words({**out["feet"], "loose": {**out["feet"]["loose"], "ok": out["feet"]["loose"]["ok"] and not short}}) if out["feet"].get("loose") else None
        if loose_feet.stand_free(out["feet"]) and not short:
            res.append(notice("feet_hold_without_screws", *after, level="info"))
        else:
            res.append(notice("feet_need_fixing", *(f"{a} {b}" for a, b in zip(grip_words(out["feet"]), after or ("", "")))) if after else notice("feet_need_fixing", *grip_words(out["feet"])))
            if out.get("may_be_founded"):
                res[-1] = _foundation_fix(res[-1], out)
    if out.get("supports_hold_turning"):
        who = names(q["zone"] for q in out["supports_hold_turning"])
        res.append(notice(
            "support_holds_turning",
            f"Wąska podpora trzyma tu także obrót, jakby była sztywno zamocowana: {who}. Jeśli rzecz tylko na niej leży, ugięcie i naprężenia między podporami będą większe, niż podano (w prostej belce naprężenie do 2 razy, ugięcie do 4 razy).",
            f"A narrow support also holds the rotation here, as if it were clamped: {who}. If the thing only rests on it, deflection and stresses between the supports will be larger than given (in a straight beam up to 2 times the stress and 4 times the deflection)."))
    if out.get("form"):
        from biotopo.engine.form_check import form_notice

        hint = form_notice(out["form"], out["form"].get("idle_pct"))
        if hint is not None:
            res.append(hint)
    own = out.get("own_weight_left_out")
    if own:
        kg, pct = f"{own['mass_kg']:g}", f"{own['share_pct']:g}"
        why = ("jest wyłączony", "it is switched off") if own.get("switched_off") else ("program pomija go poniżej 2%", "the program leaves it out below 2%")
        res.append(notice("own_weight_left_out", f"Ciężaru własnego nie doliczono: {pl_num(kg)} kg to tylko {pl_num(pct)}% obciążenia ({why[0]}). Zmienia to wynik mniej więcej o tyle samo.",
                          f"The own weight was not added: {kg} kg is only {pct}% of the load ({why[1]}). The result changes by about as little.", level="info", call={"self_weight": True}))
    if out.get("supports_missed"):
        lost = names(out["supports_missed"])
        res.append(notice("support_misses_body", f"Podpora nie dotyka bryły, więc jej nie trzyma: {lost}. Popraw jej położenie albo jednostki.",
                          f"A support does not touch the body, so it holds nothing: {lost}. Correct its position or units."))
    if out.get("material_id") == "gl24h":
        res.append(notice(
            "wood_grain",
            "Drewno policzono jak materiał tak samo mocny w każdą stronę, a ono jest dużo słabsze w poprzek włókien i na ścinanie wzdłuż nich. Zapas dotyczy sił biegnących wzdłuż włókien: prowadź je wzdłuż prętów i żeber, a zagięcia, otwory i połączenia daj do sprawdzenia konstruktorowi.",
            "Wood was computed as if it were equally strong in every direction, but it is much weaker across the grain and in shear along it. The safety factor holds for forces that run along the grain: lay the grain along bars and ribs, and have a structural engineer check bends, openings and joints."))
    t = out.get("tension") or {}
    if t.get("over_limit"):
        val, lim = f"{t['max_mpa']:.1f}", f"{t['limit_mpa']:.1f}"
        pct = f"{t['share_over_limit_pct']:.1f}" if t["share_over_limit_pct"] >= 0.1 else "< 0.1"
        where = ", ".join(f"{float(v):.0f}" for v in t["at_mm"])
        case = "" if t["case"] == "all" else f", {t['case']}"
        steel = out.get("material_id") == "reinforced_concrete"
        todo = (("Beton tam zarysuje: siłę musi przejąć zbrojenie albo sprężenie, a dobiera je projektant.",
                 "The concrete cracks there: reinforcement or prestress has to take the force, and a structural engineer sizes it.") if steel else
                ("Kruchy materiał bez zbrojenia tam pęka: zmień kształt, dodaj zbrojenie albo ściśnij to miejsce.",
                 "A brittle material without reinforcement cracks there: change the shape, reinforce it or put this spot in compression."))
        res.append(notice(
            "brittle_tension",
            f"Rozciąganie w kruchym materiale: do {pl_num(val)} MPa w miejscu [{where}] mm{case}, a pęka on przy ok. {pl_num(lim)} MPa. "
            f"Ponad tę granicę jest {pl_num(pct)}% materiału. {todo[0]}",
            f"Tension in a brittle material: up to {val} MPa at [{where}] mm{case}, while it cracks at about {lim} MPa. "
            f"{pct}% of the material is above this limit. {todo[1]}"))
    if abs(live_g - 1.0) > 1e-6:
        g = f"{live_g:g}"
        res.append(notice(
            "live_load_gravity",
            f"Siły ze stref są pomnożone przez grawitację ({pl_num(g)} g), tak samo w optymalizacji i w tym sprawdzeniu. "
            "Jeśli to nie są ciężary, wyłącz loads.gravity_scales_live_load.",
            f"The zone forces are multiplied by gravity ({g} g), the same in the optimiser and in this check. "
            "If they are not weights, turn off loads.gravity_scales_live_load.", level="info"))
    return res


LINE_GRID = 72                 # cells along the longest side of the coarse grid that force lines are traced on


def _view_fields(fem, solid: np.ndarray, lo: np.ndarray, sigma: Any, corners: Any, names: List[str], points: np.ndarray, u_disp: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """What the 3D view shows about this very check: envelope of von Mises stress at `points` [MPa, float32],
    optional static displacements `u_mm` [real mm, float32] in one shared pass, and, for the hardest case
    (largest 98th percentile of von Mises), the stress tensor averaged on a coarse grid."""
    from biotopo.engine.coated_skeleton import sample_nodal_field

    nodal, top, hard = np.zeros(fem.nn), -1.0, 0
    for i in range(len(names)):
        v, rows = corners(i)
        np.maximum.at(nodal, fem.enodes.ravel(), v[rows.ravel()])
        if (p98 := _share_below(v[rows].max(1), fem.frac, 98)) > top:
            top, hard = p98, i
    worst = sigma(hard)
    if u_disp is not None:
        packed = np.column_stack([nodal[:, None], np.asarray(u_disp, float).reshape(-1, 3)])
        sampled = sample_nodal_field(fem, solid, lo, packed, points)
        out: Dict[str, Any] = {"vm_mpa": sampled[:, 0].astype(np.float32), "u_mm": sampled[:, 1:4].astype(np.float32), "cases": list(names)}
    else:
        out = {"vm_mpa": sample_nodal_field(fem, solid, lo, nodal[:, None], points)[:, 0].astype(np.float32), "cases": list(names)}
    k = max(1, int(math.ceil(max(solid.shape) / LINE_GRID)))
    dims = tuple(int(math.ceil(n / k)) for n in solid.shape)
    cell = np.ravel_multi_index(tuple((fem.el // k).T), dims)
    n = int(np.prod(dims))
    full = np.bincount(cell, fem.frac, n)
    used = np.flatnonzero(full > 0.02 * k ** 3)
    t = np.stack([np.bincount(cell, worst[:, i] * fem.frac, n)[used] / full[used] for i in range(6)], 1)
    m = np.empty((len(used), 3, 3))
    for i, (a, b) in enumerate(((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (0, 2))):
        m[:, a, b] = m[:, b, a] = t[:, i]
    ev, vec = np.linalg.eigh(m)
    pick = np.where(np.abs(ev[:, 2]) >= np.abs(ev[:, 0]), 2, 0)
    solid_c, dirs, sig = np.zeros(n, np.float32), np.zeros((n, 3), np.float32), np.zeros((n, 3), np.float32)
    solid_c[used], dirs[used], sig[used] = 1.0, vec[np.arange(len(used)), :, pick], ev[:, ::-1]
    end = lo + np.asarray(dims) * k * fem.h_geo
    out["lines"] = {"solid": solid_c.reshape(dims), "dirs": dirs.reshape(*dims, 3), "sigmas": sig.reshape(*dims, 3),
                    "bounds_mm": [(float(a), float(b)) for a, b in zip(lo, end)], "case": names[hard]}
    return out


SURPLUS = 4.0                                                       # this many times the required factor: strength did not set the thickness


def _size(mm: float) -> str:
    return f"{mm / 1000.0:.2g} m" if mm >= 1000.0 else (f"{mm / 10.0:.2g} cm" if mm >= 10.0 else f"{mm:.2g} mm")


def _about_words(fc: Dict[str, Any], sf: float, target: float) -> Tuple[str, str]:
    """What the numbers are about: the real object behind a scale model, and a strength far above the need."""
    pl, en = "", ""
    scale = float((fc.get("scale") or {}).get("model_scale") or 1.0)
    if scale > 1.0 and (fc.get("scale") or {}).get("real_scale"):
        thin, mass = float(fc.get("thinnest_member_mm") or 0.0) * scale, float(fc.get("real_mass_kg") or 0.0)
        kg = f"{float(f'{mass / 1000.0:.3g}'):g} t" if mass >= 1000.0 else f"{mass:.3g} kg"
        have = [q for q in ((f"najcieńsza część ok. {pl_num(_size(thin))}", f"the thinnest part about {_size(thin)}") if thin > 0.0 else None, (f"masa ok. {pl_num(kg)}", f"mass about {kg}") if mass > 0.0 else None) if q]
        pl += f" Policzono prawdziwy obiekt, nie model 1:{scale:g}" + (": " + ", ".join(q[0] for q in have) if have else "") + "."
        en += f" This is the real object, not the 1:{scale:g} model" + (": " + ", ".join(q[1] for q in have) if have else "") + "."
    if sf >= SURPLUS * target:
        pl += " Zapas jest wielokrotnie większy, niż potrzeba: o grubości decyduje tu siatka, druk albo sam projekt, a nie siły. To nie jest konstrukcja odchudzona."
        en += " The strength is many times above the need: the grid, the print or the design itself sets the thickness here, not the forces. This is not a slimmed-down structure."
    return pl, en


def _foundation_fix(note: Dict[str, Any], out: Dict[str, Any]) -> Dict[str, Any]:
    """A building does not stand loose: one button says that it is anchored."""
    from biotopo.engine.stability import FOUND

    if not out.get("may_be_founded"):
        return note
    return {**note, "pl": note["pl"] + " Budowla zwykle nie stoi luzem: jeśli ma być zakotwiona w fundamencie, potwierdź to przyciskiem, a program poda, co fundament musi przejąć.",
            "en": note["en"] + " A building does not usually stand loose: if it is to be anchored in a foundation, confirm it with the button and the program tells what the foundation has to take.", "fix": FOUND}


def build_verdict(fc: Dict[str, Any]) -> Dict[str, Any]:
    """The only verdict of a final-body check: {status, icon, label_pl/en, pl, en}.

    pl / en: one sentence about strength and, when known, one about the deflection (it never changes the status).

    condition: only with 'pass', "feet_fixed": it holds only when the feet cannot slide. The label says so and no screen shows it as a plain pass.
    status: 'pass' (= meets_target) | 'fail' (computed and too weak) | 'incomplete' (strong enough so far, but a load
    or a requested check is missing) | 'error'. UI, log, API and AI prompts show this text and do not judge again.
    """
    bend_pl, bend_en = _deflection_words(fc.get("deflection"))
    from biotopo.engine.stability import falls, slides

    tip, fixed = fc.get("tipping"), False
    from biotopo.engine.loose_feet import stand_free

    if isinstance(fc.get("feet"), dict) and fc["feet"].get("ok") is False and not falls(tip) and not slides(tip) and (not stand_free(fc["feet"]) or _with_sliding_feet(fc) is not None):
        bend_pl += " Założenie: stopy są przykręcone albo połączone ściągiem, bo samo tarcie może ich nie utrzymać."
        bend_en += " Assumption: the feet are bolted down or joined with a tie, because friction alone may not hold them."
        sliding, goal = _with_sliding_feet(fc), float(fc.get("target_safety_factor") or 2.0)
        if sliding is not None:                                              # the number is known, so it is told, and "holds" gets its condition
            fixed = True
            k = f"{math.floor(sliding * 100.0) / 100.0:.2f}"
            bend_pl += f" Gdy tylko stoi i stopy mogą się rozjechać, najsłabsze miejsce ma {pl_num(k)} z wymaganych {pl_num(f'{goal:g}')}."
            bend_en += f" When it only stands and the feet can spread, the weakest place has {k} of the required {goal:g}."

    if fc.get("foundation"):
        from biotopo.engine.stability import foundation_words

        f_pl, f_en = foundation_words(fc["foundation"])
        bend_pl += f" {f_pl}"
        bend_en += f" {f_en}"

    if fc.get("own_weight_only"):
        bend_pl += " Policzono tylko ciężar własny, bo według projektu ta rzecz niczego nie dźwiga."
        bend_en += " Only the own weight was computed, because by the project this thing carries nothing."

    apart = [r for r in fc.get("forces_opposed") or [] if not r["same_place"]]
    if apart:
        from biotopo.engine.load_habits import opposed_words

        op_pl, op_en = opposed_words(apart)
        bend_pl += f" Założenie: siły {op_pl} działają zawsze razem, bo tylko tak je policzono."
        bend_en += f" Assumption: the forces {op_en} always act together, because they were computed only that way."

    mu = float(tip.get("friction") or 0.0) if isinstance(tip, dict) else 0.0
    if mu > 0.3:                                                             # the result rests on it, so it stands in the verdict
        bend_pl += f" Założenie: tarcie o podłogę {pl_num(f'{mu:g}')}, np. gumowe podkładki pod stopami."
        bend_en += f" Assumption: a friction of {mu:g} on the floor, e.g. rubber pads under the feet."

    pull = fc.get("tension") if isinstance(fc.get("tension"), dict) and fc["tension"].get("over_limit") else None
    steel = pull is not None and fc.get("material_id") == "reinforced_concrete"
    if steel:                                                                # the allowable stress of the material counts on the bars
        now, limit = f"{float(pull['max_mpa']):.1f}", f"{float(pull['limit_mpa']):.1f}"
        bend_pl += f" Założenie: jest zbrojenie, które przejmie rozciąganie do {pl_num(now)} MPa, bo sam beton pęka przy ok. {pl_num(limit)} MPa. Program go nie dobiera, musi je policzyć konstruktor."
        bend_en += f" Assumption: there is reinforcement that takes tension up to {now} MPa, because the concrete alone cracks at about {limit} MPa. The program does not size it, a structural engineer has to."

    def pack(status: str, pl: str, en: str, call: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        only_fixed = status == "pass" and fixed
        icon, lab_pl, lab_en = FEET_FIXED if only_fixed else _VERDICT_LABELS[status]
        return {**({"condition": "feet_fixed"} if only_fixed else {}), "status": status, "icon": icon, "label_pl": lab_pl, "label_en": lab_en,
                "pl": f"{lab_pl}: {pl}.{bend_pl}", "en": f"{lab_en}: {en}.{bend_en}", **({} if call is None else {"call": check_call(**call)})}

    if fc.get("error"):
        msg = str(fc["error"]).rstrip(". ")
        en = str(fc.get("error_en") or "").rstrip(". ") or next((en for pl, en in _ERRORS_EN if msg.startswith(pl)), msg)
        return pack("error", msg, en)
    target = float(fc.get("target_safety_factor") or 2.0)
    ortho = fc.get("orthotropic") if fc.get("strength_criterion") == "tsai_wu" else None
    sf = _exact(ortho, "sf_tsai_wu_p98") if ortho else _exact(fc, "sf_p98")
    worst = _exact(ortho, "sf_tsai_wu_max_excl") if ortho else _exact(fc, "sf_max_excl")
    sf, worst = float(sf if sf is not None else 0.0), float(worst if worst is not None else 0.0)
    # truncated, not rounded: 1.997 must not read as "2.0 of the required 2.0" in a failing verdict
    num = [f"{math.floor(v * 100.0 + 1e-9) / 100.0:.2f}" for v in (sf, worst)] + [f"{target:g}"]
    sf_t, worst_t, target_t = num
    sf_p, worst_p, target_p = (n.replace(".", ",") for n in num)
    hs = fc.get("hotspot_mm")
    at = f" [{', '.join(f'{float(v):.0f}' for v in hs)}] mm" if isinstance(hs, (list, tuple)) and len(hs) == 3 else ""
    layers_pl, layers_en = (" między warstwami druku", " across the print layers") if ortho else ("", "")
    if (ortho.get("ok") is False if ortho else False) or sf < target or worst < 1.0:
        if sf < target:
            return pack("fail", f"zapas{layers_pl} wynosi {sf_p}, a wymagany jest {target_p}",
                        f"the safety factor{layers_en} is {sf_t}, the target is {target_t}")
        return pack("fail", f"ogólny zapas {sf_p} wystarcza, ale najsłabsze miejsce{at} jest przeciążone ({worst_p} zamiast co najmniej 1)",
                    f"the overall safety factor {sf_t} is enough, but the weakest spot{at} is overloaded ({worst_t} instead of at least 1)")
    spot = fc.get("spot")
    if isinstance(spot, dict) and spot.get("status") == "weak" and spot.get("factor") is not None and float(spot["factor"]) < 1.0:                  # the first grid hid it
        k = f"{math.floor(float(spot['factor']) * 100.0) / 100.0:.2f}"
        return pack("fail", f"ogólny zapas {sf_p} wystarcza, ale najsłabsze miejsce ({spot['words'][0]}) policzone gęściej jest przeciążone ({k.replace('.', ',')} zamiast co najmniej 1)",
                    f"the overall safety factor {sf_t} is enough, but the weakest place ({spot['words'][1]}), computed on a finer grid, is overloaded ({k} instead of at least 1)")
    coat = fc.get("coating")
    if isinstance(coat, dict) and not _coating_holds(coat):
        return pack("fail", f"bryła ma zapas {sf_p}, ale powłoka pęka, odkleja się albo faluje",
                    f"the body has a safety factor of {sf_t}, but the coating cracks, peels or wrinkles")
    for key, pl, en in (("buckling", "wyboczenie", "buckling"), ("fatigue", "zmęczenie", "fatigue")):
        part = fc.get(key)
        if isinstance(part, dict) and part.get("ok") is False:
            return pack("fail", f"statycznie zapas {sf_p} wystarcza, ale nie przechodzi {pl}",
                        f"the static safety factor {sf_t} is enough, but {en} fails")
    joints = fc.get("precast_joints")
    if isinstance(joints, dict) and joints.get("all_ok") is not True:
        return pack("fail", f"bryła ma zapas {sf_p}, ale nie wszystkie styki segmentów są dociśnięte",
                    f"the body has a safety factor of {sf_t}, but not every segment joint stays compressed")
    loose = float(fc.get("loose_volume_pct") or 0.0)
    if loose > MAX_LOOSE_PCT:
        lt = f"{loose:.1f}"
        return pack("incomplete", f"zapas {sf_p} dotyczy tylko głównej części, a {lt.replace('.', ',')}% bryły nie trzyma się jej w siatce obliczeniowej: zmniejsz h_mm albo połącz części",
                    f"the safety factor {sf_t} covers only the main part, and {lt}% of the body is not attached to it in the analysis grid: reduce h_mm or join the parts")
    if fc.get("load_path_ok") is False:
        missed = ", ".join(str(n) for n in fc.get("load_zones_missed") or [])
        return pack("incomplete", "obciążenie nie dotyka bryły" + (f" ({missed})" if missed else "") + ", więc wynik go nie obejmuje",
                    "a load does not touch the body" + (f" ({missed})" if missed else "") + ", so the result leaves it out")
    lost = [*(fc.get("loads_left_out") or []), *(fc.get("forces_left_out") or [])]
    if lost:
        from biotopo.engine.load_habits import left_out_words

        lost_pl, lost_en = left_out_words(lost)
        return pack("incomplete", f"zapas {sf_p} wystarcza, ale nie policzono: {lost_pl}", f"the safety factor {sf_t} is enough, but this was not computed: {lost_en}")
    if any(r["same_place"] for r in fc.get("forces_opposed") or []):
        from biotopo.engine.load_habits import opposed_words

        op_pl, op_en = opposed_words([r for r in fc["forces_opposed"] if r["same_place"]])
        return pack("incomplete", f"siły {op_pl} działają przeciw sobie w tym samym miejscu i policzone naraz się znoszą, więc zapas {sf_p} ich nie obejmuje: policz je osobno",
                    f"the forces {op_en} act against each other in the same place and cancel when computed at once, so the safety factor {sf_t} does not cover them: compute them separately")
    if fc.get("cases_left_out"):
        from biotopo.engine.load_habits import case_words

        gone_pl, gone_en = case_words(fc["cases_left_out"])
        return pack("incomplete", f"zapas {sf_p} dotyczy tylko części układów obciążenia z projektu, a nie policzono: {gone_pl}",
                    f"the safety factor {sf_t} covers only some load cases of the project, and these were not computed: {gone_en}")
    small = fc.get("forces_too_small")
    if small:
        from biotopo.force_amounts import words

        small_pl, small_en = words(small)
        return pack("incomplete", f"{small_pl}. Zapas {sf_p} dotyczy tylko tego, co policzono", f"{small_en}. The safety factor {sf_t} covers only what was computed")
    if fc.get("own_weight_missing"):
        own_pl, own_en = _own_weight_words(fc["own_weight_missing"])
        return pack("incomplete", f"{own_pl}, więc zapas {sf_p} go nie obejmuje", f"{own_en}, so the safety factor {sf_t} does not cover it")
    if fc.get("not_modelled"):
        return pack("incomplete", f"zapas {sf_p} wystarcza, ale bez uwzględnienia: {_missing_loads(fc['not_modelled'], 1)}",
                    f"the safety factor {sf_t} is enough, but it leaves out: {_missing_loads(fc['not_modelled'], 2)}")
    place = spot if isinstance(spot, dict) and spot.get("status") in ("weak", "peak", "unclear") else None
    only_grid = place is not None and place["status"] == "unclear" and float(place["grid_factor"]) >= float(place["needed"])      # nothing wrong was found, the grid is only too coarse to be sure

    def weakest() -> Dict[str, Any]:
        do_pl, do_en = _spot_words(place)
        if only_grid and fc.get("coarser_for_memory"):
            return pack("incomplete", f"ogólny zapas {sf_p} wystarcza, ale zabrakło wolnej pamięci na gęstszą siatkę i najsłabszego miejsca nie udało się potwierdzić ({place['words'][0]}): zamknij inne programy i policz jeszcze raz",
                        f"the overall safety factor {sf_t} is enough, but there was not enough free memory for a finer grid and the weakest place could not be confirmed ({place['words'][1]}): close other programs and calculate again")
        return pack("incomplete", f"ogólny zapas {sf_p} wystarcza, ale {do_pl}", f"the overall safety factor {sf_t} is enough, but {do_en}", call=_spot_call(place))

    if place is not None and not only_grid:
        return weakest()
    if worst < target and fc.get("preliminary"):
        return pack("incomplete", f"ogólny zapas {sf_p} wystarcza, a najsłabsze miejsce{at} ma {worst_p} przy wymaganym {target_p}: program przyjrzy mu się dokładniej",
                    f"the overall safety factor {sf_t} is enough and the weakest spot{at} has {worst_t} against a target of {target_t}: the program will look at it more closely")
    if worst < target:                                                      # a report without a closer look (an older one)
        return pack("incomplete", f"ogólny zapas {sf_p} wystarcza, ale najsłabsze miejsce{at} ma {worst_p}, a wymagany jest {target_p}: pogrub je albo sprawdź jeszcze raz na gęstszej siatce",
                    f"the overall safety factor {sf_t} is enough, but the weakest spot{at} has {worst_t} and {target_t} is required: make it thicker or check again on a finer grid")
    bk = fc.get("buckling")
    if isinstance(bk, dict) and bk.get("ok") is None and bk.get("imperfect"):                 # a perfect shell would stand, a real one is never perfect
        k, goal = below(float(bk["imperfect"]["factor"]), float(bk["imperfect"]["needed"]), 3), f"{float(bk['imperfect']['needed']):.3g}"
        return pack("incomplete", f"zapas {sf_p} wystarcza na naprężenia, ale cienka powłoka może się wyboczyć: idealny kształt wytrzyma {pl_num(k)}-krotne obciążenie, a na drobne krzywizny z budowy potrzeba {pl_num(goal)}. Pogrub ją albo zagęść żebra",
                    f"the safety factor {sf_t} is enough for the stresses, but the thin shell may buckle: the ideal shape stands {k} times the load and small errors of building need {goal}. Make it thicker or put the ribs closer")
    slender = fc.get("slender_compression") or (bk.get("slender") if isinstance(bk, dict) and bk.get("ok") is None else None)
    if slender:
        spot = ", ".join(f"{float(v):.0f}" for v in slender["at_mm"])
        why_pl, why_en = _buckling_stopped(bk)                      # a slower or a busy computer gets here with the same body
        if isinstance(bk, dict) and bk.get("level") == "exact" and bk.get("complete") is False:                  # the exact one has already been asked for
            return pack("incomplete", f"zapas {sf_p} wystarcza na naprężenia, ale smukła ściskana część koło [{spot}] mm może się wyboczyć, a dokładne liczenie tego nie rozstrzygnęło{why_pl}: pogrub tę część",
                        f"the safety factor {sf_t} is enough for the stresses, but the slender compressed part near [{spot}] mm may buckle and the exact calculation did not settle it{why_en}: make this part thicker")
        todo_pl, todo_en = "włącz dokładne liczenie wyboczenia albo pogrub tę część", "turn on the exact buckling calculation or make this part thicker"
        return pack("incomplete", f"zapas {sf_p} wystarcza na naprężenia, ale smukła ściskana część koło [{spot}] mm może się wyboczyć, a tego nie udało się potwierdzić{why_pl}: {todo_pl}",
                    f"the safety factor {sf_t} is enough for the stresses, but the slender compressed part near [{spot}] mm may buckle and this could not be ruled out{why_en}: {todo_en}", call={"buckling": "exact"})
    if isinstance(bk, dict) and bk.get("stopped_by_user"):
        return pack("incomplete", f"zapas {sf_p} wystarcza, ale wyboczenia nie sprawdzono do końca, bo liczenie przerwano: sprawdź bryłę jeszcze raz",
                    f"the safety factor {sf_t} is enough, but the buckling check was stopped before its end: check the body again")
    for key, pl, en in (("orthotropic", "warstw druku", "print layers"), ("buckling", "wyboczenia", "buckling"), ("fatigue", "zmęczenia", "fatigue")):
        part = fc.get(key)
        if isinstance(part, dict) and part.get("ok") is None and part.get("range") and not _unasked(part):
            low, high = float(part["range"][0] or 0.0), float(part["range"][1])
            if low <= 0.0 or high > 10.0 * low:                      # "0 to 287 times the load" tells nobody anything
                why_pl, why_en = _buckling_stopped(part)
                if part.get("level") == "exact":
                    return pack("incomplete", f"zapas {sf_p} wystarcza, ale także dokładne liczenie nie rozstrzyga wyboczenia{why_pl}: pogrub ściskane części albo policz na rzadszej siatce",
                                f"the safety factor {sf_t} is enough, but even the exact calculation does not settle buckling{why_en}: make the compressed parts thicker or use a coarser grid")
                return pack("incomplete", f"zapas {sf_p} wystarcza, ale zgrubne liczenie nie rozstrzyga wyboczenia{why_pl}: włącz dokładne liczenie wyboczenia",
                            f"the safety factor {sf_t} is enough, but the rough calculation does not settle buckling{why_en}: turn on the exact buckling calculation", call={"buckling": "exact"})
            a, b = below(low, float(part.get("target") or 0.0), 3), f"{high:.3g}"
            goal = f"{float(part.get('target') or 0.0):g}"
            return pack("incomplete", f"zapas {sf_p} wystarcza, ale wyboczenie wypada przy {pl_num(a)}–{pl_num(b)}-krotnym obciążeniu, a wymagane jest {pl_num(goal)}: włącz dokładne liczenie wyboczenia",
                        f"the safety factor {sf_t} is enough, but buckling comes at {a}–{b} times the load and {goal} is required: turn on the exact buckling calculation", call={"buckling": "exact"})
        if isinstance(part, dict) and part.get("ok") is not True and not _unasked(part):
            return pack("incomplete", f"zapas {sf_p} wystarcza, ale sprawdzenie {pl} nie dało wyniku",
                        f"the safety factor {sf_t} is enough, but the {en} check gave no answer")
    if pull is not None and not steel:
        now, limit = f"{float(pull['max_mpa']):.1f}", f"{float(pull['limit_mpa']):.1f}"
        return pack("incomplete", f"zapas {sf_p} wystarcza, ale kruchy materiał bez zbrojenia może pęknąć: rozciąganie dochodzi do {pl_num(now)} MPa, a pęka on przy ok. {pl_num(limit)} MPa. Zmień kształt, dodaj zbrojenie albo ściśnij to miejsce",
                    f"the safety factor {sf_t} is enough, but a brittle material without reinforcement may crack: tension reaches {now} MPa and it cracks at about {limit} MPa. Change the shape, reinforce it or put this spot in compression")
    if falls(tip):
        if tip.get("lifts"):
            return pack("incomplete", f"zapas {sf_p} wystarcza, ale rzecz tylko stoi, a to obciążenie unosi ją z podłogi: przykręć ją albo dociąż",
                        f"the safety factor {sf_t} is enough, but the thing only stands and this load lifts it off the floor: bolt it down or add weight")
        k = below(float(tip["factor"]), 1.0)
        return pack("incomplete", f"zapas {sf_p} wystarcza, ale rzecz tylko stoi i przewraca się pod tym obciążeniem (zapas na przewrócenie {pl_num(k)})",
                    f"the safety factor {sf_t} is enough, but the thing only stands and falls over under this load (factor against tipping {k})")
    if slides(tip):
        k = below(float(tip["slide_factor"]), 1.0)
        return pack("incomplete", f"zapas {sf_p} wystarcza, ale rzecz tylko stoi i przesunie się pod tym obciążeniem (zapas na poślizg {pl_num(k)}, a musi być co najmniej 1): przykręć ją, dociąż albo daj gumowe stopy",
                    f"the safety factor {sf_t} is enough, but the thing only stands and will slide under this load (factor against sliding {k}, at least 1 is needed): bolt it down, add weight or use rubber feet")
    grid = fc.get("grid")
    if isinstance(grid, dict) and grid.get("ok") is False:
        what_pl, what_en = {"fatigue": (f"zapas {sf_p} wystarcza, także na zmęczenie", f"the safety factor {sf_t} is enough, for fatigue too")}.get(
                                str(grid.get("about")), (f"zapas {sf_p} przy wymaganym {target_p} wygląda na wystarczający", f"the safety factor {sf_t} against a target of {target_t} looks sufficient"))
        return pack("incomplete", f"{what_pl}, ale {grid['words'][0]}", f"{what_en}, but {grid['words'][1]}")
    if only_grid:
        return weakest()
    if fc.get("meets_target") is False:                                     # a reason this function does not know: never a pass
        return pack("incomplete", f"zapas {sf_p} wystarcza, ale sprawdzenie nie potwierdziło celu",
                    f"the safety factor {sf_t} is enough, but the check did not confirm the target")
    more_pl, more_en = _about_words(fc, sf, target)
    cap_pl, cap_en = ("co najmniej ", "at least ") if sf >= 99.0 else ("", "")                # 99 is the end of the scale, not a measured value
    near_pl, near_en = "", ""
    if isinstance(spot, dict) and spot.get("confirmed_h_mm") and spot.get("factor") is not None:                  # read again on a finer grid: that number is told
        hh, worst_t = f"{float(spot['confirmed_h_mm']):.2g}", f"{math.floor(min(worst, float(spot['factor'])) * 100.0 + 1e-9) / 100.0:.2f}"
        worst_p, near_pl, near_en = worst_t.replace(".", ","), f" (sprawdzone na gęstszej siatce, oczko {pl_num(hh)} mm)", f" (checked on a finer grid, cells of {hh} mm)"
    out = pack("pass", f"zapas {cap_pl}{sf_p} przy wymaganym {target_p}, a najsłabsze miejsce ma {worst_p}{near_pl}",
               f"safety factor {cap_en}{sf_t} against a target of {target_t}, and {worst_t} at the weakest place{near_en}")
    return {**out, "pl": out["pl"] + more_pl, "en": out["en"] + more_en}


def apply_final_verdict(solver_meta: Dict[str, Any], fc: Dict[str, Any]) -> Dict[str, Any]:
    """Store the check in `solver_meta` so that the state holds one verdict; returns the verdict.

    A finished check outranks the coarse estimate: `strength_target_met` follows it whatever `sf_source` is
    (`safety_factor` itself still follows `sf_source`). A failed run leaves the coarse fields alone.
    """
    if not isinstance(fc.get("verdict"), dict):
        fc["verdict"] = build_verdict(fc)
    solver_meta["final_check"] = fc
    solver_meta["verdict"] = fc["verdict"]
    if fc["verdict"]["status"] != "error":
        solver_meta["strength_target_met"] = fc["verdict"]["status"] == "pass"
    return fc["verdict"]


def _one_check(
    spec: BionicSpec,
    mesh: Any,
    h_mm: Optional[float] = None,
    max_elements: int = DEFAULT_MAX_ELEMENTS,
    temperature_uniform_k: Optional[float] = None,
    alpha_per_k: Optional[float] = None,
    load_cases: Optional[List[Any]] = None,
    modal: Any = None,
    real_scale: Optional[bool] = None,
    self_weight: Optional[bool] = None,
    e_mode: str = "short",
    climate_loads: Optional[bool] = None,
    coating: Optional[Dict[str, Any]] = None,
    export_deformation_field: bool = False,
    orthotropic_print_axis: Optional[Any] = None,
    buckling_modes: int = 0,
    fatigue_cycles: Optional[float] = None,
    buckling_target_factor: Optional[float] = None,
    fatigue_target_factor: Optional[float] = None,
    engine: Optional[str] = None,
    final_check_solver: Optional[str] = None,
    final_check_threads: Optional[Any] = None,
    export_stress_field: bool = False,
    precast_joints: Optional[Dict[str, Any]] = None,
    view_points: Optional[np.ndarray] = None,
    buckling_level: Optional[str] = None,
    step_limit_s: Optional[float] = None,
    wanted_h_mm: Optional[float] = None,
    as_listed: bool = False,
) -> Dict[str, Any]:
    """Analyse the finished body `mesh` (trimesh.Trimesh or path) with BCs from `spec` zones.

    D6: support zones (`anchor`, `ground_contact`) constrain only the axes of `fixed_dofs` (None = 'xyz'); a support
    set that leaves a rigid-body motion free returns an error naming the motion. `climate_loads` (None = auto: on when
    `loads.snow_kpa` / `loads.wind_kpa` > 0, not in the model-size mode) applies snow (top face of every column,
    projected area) and wind (windward face, four directions, cases `wiatr+` / `wiatr-` / `wiatr w poprzek+` / `wiatr w poprzek-`) as surface loads of the real
    object. `e_mode` = 'short' (E_mpa, default) | 'dyn' (Material.E_dyn_mpa) | 'long' (Material.E_long_mpa) selects the
    Young's modulus of the static analysis; modal frequencies use E_dyn_mpa when it is set and `modal.e_factor` is
    not given. With E_dyn_mpa / E_long_mpa = None and the default arguments the result equals the pre-D6 check.

    D5: `real_scale` (None = auto: on when `spec.loads.model_scale` > 1) analyses the model as the real object;
    `self_weight` (None = auto: on with real scale and `loads.include_self_weight`) adds the self weight to every
    case. At model_scale == 1 (the model is the object) None adds the self weight only when `include_self_weight` is set
    and it exceeds 2% of the other (non-zero) loads (v1.6; before, such a check could never meet the target).

    Opt-in (D2): `temperature_uniform_k` (else `spec.loads.temperature_uniform_k` if that field exists) adds the
    uniform temperature change as initial strain alpha*dT to every analysed case; `alpha_per_k` overrides alpha.
    `load_cases` (else `spec.loads.load_cases` if that field exists) replaces the default case set with load
    arrangements of the same zone/plate loads; the report gets per-case results and an `envelope`.
    `modal` (n or {n, e_factor, method}) adds `modal` with the first n natural frequencies (same supports).

    D10 (opt-in): `coating` adds a thin coating as an embedded membrane (report key `coating`, see module docstring);
    `export_deformation_field=True` adds `deformation_field` (u_static_mm, mode1_disp_norm as float32 (V, 3)).

    D15 (opt-in): `orthotropic_print_axis` (FDM layers, Tsai-Wu, delamination -> key `orthotropic`),
    `buckling_modes` (linear buckling with K_G -> key `buckling`), `fatigue_cycles` (Goodman/Basquin -> key
    `fatigue`); see the module docstring. Defaults (None, 0, None) leave the check unchanged.

    v1.6: `buckling_level` = 'concept' (coarse grids, a range, short time limit) | 'exact' (grid of the stress check) | None
    ('exact' when `buckling_modes` > 0). 'concept' also works without `buckling_modes`: then an unanswered question about
    buckling is a notice and does not change the verdict. `step_limit_s` limits buckling and vibration, each on its own.
    Deflections and stresses are ready first and go to `cancel.partial_scope`; cancelling later keeps them.

    v1.6: `view_points` (N, 3) adds `view` with fields for the 3D view (`_view_fields`); numbers do not change.
    `as_listed`: before anything is solved, stop with {"as_listed": (project, PL, EN)} when a force of the list is in its place and only too small (`force_amounts.as_listed`).
    `wanted_h_mm`: the grid that was given up, because the memory was short (`run_final_check`) or to save time (`check_of_a_round`); close places have to hold on that one.
    """
    import trimesh

    from biotopo.engine import thin_skin
    from biotopo.formwork_materials import _resolve_core_fill_material_props, get_effective_structural_material
    from biotopo.materials import get_material

    if thin_skin.thin_sheets(spec):                                          # a building with sheets thinner than any grid: shells and bars instead of cubes
        body = mesh if mesh is None or hasattr(mesh, "vertices") else trimesh.load(str(mesh), force="mesh")
        if body is not None and len(body.faces):
            return thin_skin.check(spec, body, dict(h_mm=h_mm, temperature_uniform_k=temperature_uniform_k, load_cases=load_cases, modal=modal, real_scale=real_scale, self_weight=self_weight, e_mode=e_mode, climate_loads=climate_loads,
                                                    coating=coating, orthotropic_print_axis=orthotropic_print_axis, fatigue_cycles=fatigue_cycles, buckling_target_factor=buckling_target_factor,
                                                    precast_joints=precast_joints, view_points=view_points, as_listed=as_listed))
    t0 = time.perf_counter()
    raw_engine = engine if engine is not None else getattr(spec, "engine", "classic")
    engine_requested = str(raw_engine or "classic").strip().lower()
    if engine_requested not in ("classic", "v2"):
        raise ValueError(f"Nieznany silnik engine={raw_engine!r}; dozwolone: 'classic', 'v2'.")
    raw_fc_solver = (
        final_check_solver
        if final_check_solver is not None
        else getattr(spec.optimizer, "final_check_solver", "auto")
    )
    fc_solver_req = str(raw_fc_solver or "auto").strip().lower()
    if fc_solver_req not in ("auto", "mg", "amg", "direct"):
        raise ValueError(
            f"Nieznany final_check_solver={raw_fc_solver!r}; dozwolone: 'auto', 'mg', 'amg', 'direct'."
        )
    raw_fc_threads = (
        final_check_threads
        if final_check_threads is not None
        else getattr(spec.optimizer, "final_check_threads", "auto")
    )
    if isinstance(raw_fc_threads, str):
        if raw_fc_threads.strip().lower() != "auto":
            raise ValueError(
                f"Nieznany final_check_threads={raw_fc_threads!r}; dozwolone: 'auto' lub liczba całkowita >= 1."
            )
        fc_threads_req: Any = "auto"
    else:
        fc_threads_req = max(1, int(raw_fc_threads))
    engine_used = "classic"  # D22: becomes "v2" when engine='v2' and solve_many used voxel multigrid
    # opt-in D2 options are validated before the (expensive) voxelisation
    lc_raw = load_cases if load_cases is not None else getattr(spec.loads, "load_cases", None)
    dT = temperature_uniform_k if temperature_uniform_k is not None else getattr(spec.loads, "temperature_uniform_k", None)
    opt_err: Optional[str] = None
    try:
        lc_list = _parse_load_cases(lc_raw) if lc_raw else []
    except (ValueError, TypeError) as exc:
        lc_list, opt_err = [], str(exc)
    try:
        dT = float(dT or 0.0)
    except (TypeError, ValueError):
        dT, opt_err = 0.0, f"temperature_uniform_k: niepoprawna wartość {dT!r}"
    if not np.isfinite(dT):
        opt_err = f"temperature_uniform_k musi być liczbą skończoną (podano {dT})"
    ld = spec.loads
    try:
        s_spec = float(getattr(ld, "model_scale", 1.0) or 1.0)
    except (TypeError, ValueError):
        s_spec, opt_err = 1.0, f"loads.model_scale: niepoprawna wartość {getattr(ld, 'model_scale', None)!r}"
    if not np.isfinite(s_spec) or s_spec <= 0.0:
        opt_err = f"loads.model_scale musi być liczbą > 0 (podano {s_spec})"
    coat_cfg: Optional[Dict[str, Any]] = None
    if coating is not None:  # D10 opt-in, validated before the voxelisation
        from biotopo.engine.coated_skeleton import parse_coating

        try:
            coat_cfg = parse_coating(coating)
        except (ValueError, TypeError) as exc:
            opt_err = str(exc)
    ortho_cfg: Any = None
    n_buckling, asked_buckling = 0, False
    fat_cfg: Optional[Dict[str, Any]] = None
    b_factor: Optional[float] = None
    f_factor: Optional[float] = None
    if (orthotropic_print_axis is not None or buckling_modes or fatigue_cycles is not None
            or buckling_target_factor is not None or fatigue_target_factor is not None):  # D15 opt-in
        from biotopo.engine import orthotropic_mechanics as _om

        try:
            if orthotropic_print_axis is not None:
                ortho_cfg = _om.parse_orthotropic_option(orthotropic_print_axis)
            n_buckling = _om.parse_buckling_modes(buckling_modes)
            asked_buckling = n_buckling > 0
            fat_cfg = _om.parse_fatigue_option(fatigue_cycles)
            b_factor = _om.parse_target_factor(buckling_target_factor, "buckling_target_factor")
            f_factor = _om.parse_target_factor(fatigue_target_factor, "fatigue_target_factor")
        except (ValueError, TypeError) as exc:
            opt_err = str(exc)
    level = str(buckling_level or ("exact" if n_buckling else "off")).strip().lower()
    if level not in ("off", "concept", "exact"):
        opt_err = f"buckling_level: nieznany poziom '{level}' (off, concept, exact)"
    if level == "off":
        n_buckling, asked_buckling = 0, False
    elif n_buckling == 0:
        n_buckling, asked_buckling = 1, level == "exact"
    if b_factor is None and buckling_target_factor is not None and opt_err is None:
        b_factor = float(buckling_target_factor)
    if step_limit_s is not None and not (float(step_limit_s) > 0.0):
        opt_err = f"step_limit_s musi być liczbą > 0 (podano {step_limit_s})"
    e_mode = str(e_mode or "short").strip().lower()
    if e_mode not in ("short", "dyn", "long"):
        opt_err = f"e_mode: nieznany tryb '{e_mode}' (short, dyn, long)"
    use_scale = bool(real_scale is not False and s_spec > 1.0 + 1e-9 and np.isfinite(s_spec))
    scale = s_spec if use_scale else 1.0
    g_mult = float(getattr(ld, "gravity_g", 1.0) or 0.0)
    swf = float(getattr(ld, "self_weight_factor", 1.0) if getattr(ld, "self_weight_factor", None) is not None else 1.0)
    if self_weight is None:
        sw_on = (use_scale or bool(getattr(ld, "carries_nothing", False))) and bool(getattr(ld, "include_self_weight", True))
    else:
        sw_on = bool(self_weight)
    sw_on = sw_on and g_mult > 0.0 and swf > 0.0
    # D6: snow / wind as surface loads of the real object (not in the model-size mode, where the area is meaningless)
    climate_on = bool(climate_loads is not False and not (s_spec > 1.0 + 1e-9 and not use_scale))
    if opt_err:
        return {"method": "voxel_hex8_final_body", "error": opt_err, "time_s": round(time.perf_counter() - t0, 2)}
    orig_mesh_path = Path(str(mesh)) if (mesh is not None and not hasattr(mesh, "vertices")) else None
    if mesh is not None and not hasattr(mesh, "vertices"):
        mesh = trimesh.load(str(mesh), force="mesh")
    evaluated_target: Optional[str] = None
    fw = getattr(spec.bionic, "formwork", None)
    if (
        fw is not None
        and bool(getattr(fw, "enabled", False))
        and getattr(fw, "mode", None) in ("removable_mold", "open_top", "modular_mold")
        and bool(getattr(fw, "use_composite_in_fem", False))
    ):
        cast_part = None
        meta = getattr(mesh, "metadata", None)
        if isinstance(meta, dict) and meta.get("cast_part_mesh") is not None:
            cast_part = meta["cast_part_mesh"]
            if not hasattr(cast_part, "vertices"):
                cast_part = trimesh.load(str(cast_part), force="mesh")
        elif orig_mesh_path is not None:
            cand = orig_mesh_path.parent / "cast_part_reference.stl"
            if not cand.is_file():
                cand2 = orig_mesh_path.parent / "formwork_parts" / "cast_part_reference.stl"
                if cand2.is_file():
                    cand = cand2
            if cand.is_file():
                cast_part = trimesh.load(str(cand), force="mesh")
        if cast_part is not None:
            mesh = cast_part
            evaluated_target = "cast_part"
    mat = get_effective_structural_material(spec)
    allow = max(0.5, float(mat.allowable_mpa))
    out: Dict[str, Any] = {
        "method": "voxel_hex8_final_body",
        "material_id": getattr(mat, "id", None),
        "allowable_mpa": round(allow, 3),
        "E_mpa": float(mat.E_mpa),
        "stl_watertight": bool(getattr(mesh, "is_watertight", False)),
    }
    if evaluated_target is not None:
        out["evaluated_target"] = evaluated_target
    # ---- D6: modulus of the static analysis (e_mode) and of the modal analysis (E_dyn_mpa)
    # in a skin/core composite the effective material has no E_dyn / E_long: take them from the skin material
    _core_early = str(getattr(spec.bionic, "core_fill_material", "same") or "same").strip().lower()
    _composite_early = (
        not (fw is not None and bool(getattr(fw, "enabled", False)) and bool(getattr(fw, "use_composite_in_fem", False)))
        and _core_early not in ("", "same", "none")
    )
    e_mat = get_material(spec.material) if _composite_early else mat
    e_short = float(e_mat.E_mpa)
    e_dyn = getattr(e_mat, "E_dyn_mpa", None)
    e_dyn = float(e_dyn) if (e_dyn is not None and float(e_dyn) > 0.0) else None
    e_long = getattr(e_mat, "E_long_mpa", None)
    e_long = float(e_long) if (e_long is not None and float(e_long) > 0.0) else None
    e_ratio = 1.0
    if e_mode != "short":
        e_pick = e_dyn if e_mode == "dyn" else e_long
        e_name = "E_dyn_mpa" if e_mode == "dyn" else "E_long_mpa"
        e_ratio = (e_pick / e_short) if e_pick else 1.0
        out["E_mpa"] = float(mat.E_mpa) * e_ratio
        out["e_mode"] = {"requested": e_mode, "applied": e_mode if e_pick else "short",
                         "E_used_mpa": round(e_short * e_ratio, 3), "E_short_mpa": e_short, "ratio": round(e_ratio, 6)}
        if not e_pick:
            out["e_mode"]["note"] = f"materiał {getattr(e_mat, 'id', '?')} nie ma {e_name} — użyto E_mpa"
        elif _composite_early:
            out["e_mode"]["note"] = "w kompozycie skóra–rdzeń stosunek E skóry dotyczy też rdzenia"
    if mesh is None or len(getattr(mesh, "faces", ())) == 0 or getattr(mesh, "bounds", None) is None:
        out.update(error="Pusta siatka — brak geometrii do sprawdzenia.", time_s=round(time.perf_counter() - t0, 2))
        return out
    if h_mm is None:
        auto = auto_voxel_size(mesh, max_elements=max_elements)
        h = auto["h_mm"]
        out["thinnest_member_mm"] = round(auto["thinnest_member_mm"], 2) if np.isfinite(auto["thinnest_member_mm"]) else None
    else:
        h = float(h_mm)
    lo, shape = _grid_for(mesh.bounds, h)
    # memory guard for very sparse/large parts (int16 supersampled grid ~5 B per fine cell, 8 fine cells per cell)
    if h_mm is None:
        max_auto_h = max(MAX_H_MM, float(np.max(mesh.extents)) / 60.0)
        while np.prod(shape) > 120 * max_elements and h < max_auto_h:
            h = min(max_auto_h, h * 1.15)
            lo, shape = _grid_for(mesh.bounds, h)
    if np.prod(shape) > 150 * max_elements:
        out.update(error=f"Siatka wokseli jest zbyt duża dla pamięci przy h={h:.2f} mm — zwiększ h_mm.",
                   time_s=round(time.perf_counter() - t0, 2))
        return out
    report_progress("Dzielę bryłę na elementy…", "Dividing the body into elements…")
    frac, nodd = _voxel_fraction(mesh, h, lo, shape)
    main, small, loose_pct = _largest_component(frac)
    if main is None:
        out.update(error="Pusta bryła po wokselizacji.", time_s=round(time.perf_counter() - t0, 2))
        return out
    out.update(h_mm=round(h, 3), loose_parts=small, loose_volume_pct=loose_pct, odd_columns=nodd)
    if main.sum() > max_elements * 1.15 and h_mm is None:
        # automatic size slightly under-estimated the voxel count (partial voxels): coarsen once to fit the budget
        coarsen_cap = max(MAX_H_MM * 1.5, float(np.max(mesh.extents)) / 60.0)
        h = min(coarsen_cap, h * (float(main.sum()) / float(max_elements)) ** (1.0 / 3.0) * 1.03)
        out["coarsened_for_budget"] = True
        lo, shape = _grid_for(mesh.bounds, h)
        frac, nodd = _voxel_fraction(mesh, h, lo, shape)
        main, small, loose_pct = _largest_component(frac)
        if main is None:
            out.update(error="Pusta bryła po wokselizacji.", time_s=round(time.perf_counter() - t0, 2))
            return out
        out.update(h_mm=round(h, 3), loose_parts=small, loose_volume_pct=loose_pct, odd_columns=nodd)
    if main.sum() > max_elements * 1.6:
        out.update(error=f"Za dużo elementów ({int(main.sum())}) — zwiększ h_mm.", time_s=round(time.perf_counter() - t0, 2))
        return out
    # Thin shells breaking into loose voxel islands = grid too coarse for this part: refine once if the budget allows.
    if h_mm is None and out["loose_volume_pct"] > 0.5 and h > MIN_H_MM * 1.2 and main.sum() * 2.6 < max_elements:
        h2 = max(MIN_H_MM, h / 1.4)
        lo2, shape2 = _grid_for(mesh.bounds, h2)
        if np.prod(shape2) <= 120 * max_elements:
            out["refined_from_h_mm"] = round(h, 3)
            h, lo, shape = h2, lo2, shape2
            frac, nodd = _voxel_fraction(mesh, h, lo, shape)
            main2, small2, loose_pct2 = _largest_component(frac)
            if main2 is None:
                out.update(error="Pusta bryła po wokselizacji.", time_s=round(time.perf_counter() - t0, 2))
                return out
            main = main2
            out.update(h_mm=round(h, 3), loose_parts=small2, loose_volume_pct=loose_pct2, odd_columns=nodd)
    core_id = str(getattr(spec.bionic, "core_fill_material", "same") or "same").strip().lower()
    composite_active = (
        not (fw is not None and bool(getattr(fw, "enabled", False)) and bool(getattr(fw, "use_composite_in_fem", False)))
        and core_id not in ("", "same", "none")
    )
    core_props = _resolve_core_fill_material_props(core_id) if composite_active else None
    fem_solid = main
    is_core_elem: Optional[np.ndarray] = None
    core_alpha_src: Any = None
    rho_elem: Any = float(mat.density_kg_m3)
    allow_elem: Any = allow
    if composite_active and core_props is not None:
        from scipy.ndimage import label

        skin_mat = get_material(spec.material)
        E_skin = float(skin_mat.E_mpa) * e_ratio
        allow_skin = float(skin_mat.allowable_mpa)
        rho_skin = float(skin_mat.density_kg_m3)
        nu_skin = float(getattr(skin_mat, "nu", 0.35))

        foam_fiber = float(np.clip(getattr(spec.bionic, "foam_fiber_reinforcement", 0.0) or 0.0, 0.0, 1.0))
        E_core = float(core_props["E_mpa"]) * (1.0 + 1.8 * foam_fiber) * e_ratio
        allow_core = float(core_props["yield_mpa"]) * (1.0 + 1.2 * foam_fiber)
        rho_core = float(core_props["density_kg_m3"]) * (1.0 + 0.15 * foam_fiber)

        empty = ~main
        padded = np.pad(empty, 1, mode="constant", constant_values=True)
        lab_e, _ = label(padded)
        ext_lbl = lab_e[0, 0, 0]
        cavity_mask = (lab_e[1:-1, 1:-1, 1:-1] > 0) & (lab_e[1:-1, 1:-1, 1:-1] != ext_lbl)

        if cavity_mask.any() and getattr(spec.bionic, "internal_core_mode", None) != "monolithic_solid":
            combined_solid = main | cavity_mask
            frac_comb = np.where(cavity_mask, 1.0, frac)
            el = np.argwhere(combined_solid)
            is_core = cavity_mask[el[:, 0], el[:, 1], el[:, 2]]
            E_elem = np.where(is_core, E_core, E_skin)
            allow_elem = np.maximum(0.5, np.where(is_core, allow_core, allow_skin))
            rho_elem = np.where(is_core, rho_core, rho_skin)
            fem_solid = combined_solid
            is_core_elem = is_core
            from types import SimpleNamespace

            from biotopo.materials import MATERIALS as _ALL_MATERIALS

            core_alpha_src = _ALL_MATERIALS.get(str(core_props.get("id", ""))) or SimpleNamespace(id=core_props.get("id"))
            fem = _VoxelFEM(combined_solid, h, lo, E_elem, nu_skin, frac_comb, scale=scale)
            out["composite_fem_mode"] = "two_material_skin_core"
            out["skin_elements"] = int((~is_core).sum())
            out["core_elements"] = int(is_core.sum())
            out["enclosed_cavity_volume_cm3"] = round(float(cavity_mask.sum()) * h ** 3 * 1e-3, 2)
        else:
            allow = max(0.5, allow_skin)
            allow_elem = allow
            rho_elem = rho_skin
            out["material_id"] = getattr(skin_mat, "id", out["material_id"])
            out["allowable_mpa"] = round(allow, 3)
            out["E_mpa"] = E_skin
            out["composite_fem_mode"] = "skin_only_no_cavities"
            out["enclosed_cavity_volume_cm3"] = 0.0
            fem = _VoxelFEM(main, h, lo, E_skin, nu_skin, frac, scale=scale)
    else:
        fem = _VoxelFEM(main, h, lo, float(mat.E_mpa) * e_ratio, float(getattr(mat, "nu", 0.35)), frac, scale=scale)
    out["elements"] = int(fem.nel)
    ortho_info: Optional[Dict[str, Any]] = None
    if ortho_cfg is not None:  # D15: transversely isotropic layers replace the isotropic D / KE (E = 1 units)
        ortho_info = _d15_setup_orthotropy(fem, ortho_cfg, get_material(spec.material) if composite_active else mat,
                                           float(nu_skin) if (composite_active and core_props is not None)
                                           else float(getattr(mat, "nu", 0.35)), is_core_elem)
        if "error" in ortho_info:
            out.update(error=ortho_info["error"], time_s=round(time.perf_counter() - t0, 2))
            return out
    coat_setup: Optional[Dict[str, Any]] = None
    if coat_cfg is not None:  # D10: coating stiffness blocks and mass (before any load / solve)
        from biotopo.engine.coated_skeleton import coating_fem_setup

        try:
            coat_setup = coating_fem_setup(fem, fem_solid, lo, mesh, coat_cfg)
        except ValueError as exc:
            out.update(error=str(exc), time_s=round(time.perf_counter() - t0, 2))
            return out
        fem.extra_K = (coat_setup["eids"], coat_setup["Ke"])
    margin = max(h, 0.75)
    given_places = getattr(spec, "external_body", None) is not None
    # the same gravity factor as in the optimiser; primary_load_mode = 'custom': also the same turned forces
    from biotopo.engine.topo_solver import _resolve_effective_loads

    spec_turned, live_g = _resolve_effective_loads(spec)
    load_spec, zone_g = spec, float(live_g)
    if getattr(ld, "primary_load_mode", "auto") == "custom":
        load_spec, zone_g = spec_turned, 1.0                                   # the turned forces already carry the factor
        out["load_direction"] = {"mode": "custom", "dir": [round(float(v), 4) for v in ld.primary_load_dir]}
    load_zones = [z for z in load_spec.zones if z.role == "load"]
    # Loads: zone forces x dynamic_factor (as in the optimiser). Distributed load types are not modelled here yet —
    # they are listed in `not_modelled` and then the target is never reported as met.
    dyn = float(getattr(ld, "dynamic_factor", 1.0) or 1.0)
    not_modelled = []
    sw_pending, sw_auto = None, False
    if isinstance(rho_elem, np.ndarray):
        own_kg = float((fem.frac * rho_elem).sum()) * (h ** 3) * 1e-9
    else:
        own_kg = (float(abs(mesh.volume)) if getattr(mesh, "is_volume", False) else float(fem.frac.sum()) * (h ** 3)) * 1e-9 * float(rho_elem)
    own_kg *= float(getattr(ld, "model_scale", 1.0) or 1.0) ** 3
    zone_n = sum(float(np.linalg.norm(z.force_vector)) for z in load_zones) * dyn * zone_g
    if not sw_on and bool(getattr(ld, "include_self_weight", True)) and g_mult > 0.0 and swf > 0.0:
        sw_pending = (len(not_modelled), own_kg * 9.81 * g_mult * swf)     # decided after snow / wind are known (D6)
    if float(getattr(ld, "snow_kpa", 0.0) or 0.0) > 1e-3 and not climate_on:
        not_modelled.append("śnieg")
    if float(getattr(ld, "wind_kpa", 0.0) or 0.0) > 1e-3 and not climate_on:
        not_modelled.append("wiatr")
    if getattr(ld, "live_load_mass_kg", None) and not any(z.role == "load" for z in spec.zones):
        not_modelled.append("obciążenie użytkowe (live_load_mass_kg)")
    if abs(s_spec - 1.0) > 1e-6 and not use_scale:
        not_modelled.append(f"model_scale={ld.model_scale}")
    if use_scale:
        out["scale"] = {
            "model_scale": s_spec, "real_scale": True, "h_real_mm": round(fem.h, 3),
            "units": ("siły N i ciśnienia kPa obiektu rzeczywistego; naprężenia MPa, przemieszczenia mm, "
                      "real_mass_kg, self_weight i modal obiektu rzeczywistego; współrzędne (hotspot_mm, strefy, "
                      "split_mm, point x/y), h_mm, voxel_mass_g i enclosed_cavity_volume_cm3 w skali modelu"),
        }
    elif abs(s_spec - 1.0) > 1e-6:
        out["scale"] = {"model_scale": s_spec, "real_scale": False,
                        "units": "makieta: geometria i wyniki w mm/MPa modelu, skala nie jest liczona"}
    out["dynamic_factor"] = dyn
    out["not_modelled"] = not_modelled
    fixed = []
    support_zones: List[Tuple[Any, np.ndarray]] = []
    sup_dofs: List[np.ndarray] = []
    sup_info: List[Dict[str, Any]] = []
    for z in spec.zones:
        if z.role not in ("anchor", "ground_contact"):
            continue
        zn = _zone_nodes(fem, z, margin, given_places)
        fixed.append(zn)
        support_zones.append((z, zn))
        axes = str(getattr(z, "fixed_dofs", None) or "xyz")
        sup_dofs.append(np.concatenate([3 * zn + _AXES.index(a) for a in axes]) if len(zn) else np.array([], np.int64))
        sup_info.append({"zone": z.name, "dofs": axes, "nodes": int(len(zn))})
    fixed_nodes = np.unique(np.concatenate(fixed)) if fixed else np.array([], int)
    if any(i["nodes"] == 0 for i in sup_info):
        out["supports_missed"] = [i["zone"] for i in sup_info if i["nodes"] == 0]
    if any(i["dofs"] != "xyz" for i in sup_info):
        out["support_dofs"] = sup_info
    separate = getattr(ld, "load_combination", "simultaneous") == "separate"
    case_fs, case_names = [], []
    f, f_zones = np.zeros(fem.ndof), np.zeros(fem.ndof)
    loads, load_nodes, missed = [], [], []
    spread: List[np.ndarray] = []                                         # nodes under a load that lies on a surface: it may also lie on one half
    weights: List[np.ndarray] = []                                        # the same for single weights; three or more of them are a spread load
    node_fill = np.bincount(fem.enodes.ravel(), np.repeat(fem.frac, 8), fem.nn)
    for z in load_zones:
        F = np.asarray(z.force_vector, float) * dyn * zone_g
        if float(np.linalg.norm(F)) < 1e-9:
            continue
        n = _zone_nodes(fem, z, margin, given_places)
        loads.append({"name": z.name, "nodes": int(len(n)), "force_n": F.round(2).tolist()})
        if len(n) == 0:
            missed.append(z.name)
            continue
        w = node_fill[n] / node_fill[n].sum()                             # shares follow the material around a node: the force runs through the middle of the section, not of the grid
        fz = np.zeros(fem.ndof)
        for d in range(3):
            if F[d] != 0.0:
                np.add.at(fz, 3 * n + d, w * F[d])
        f += fz
        f_zones += fz
        case_fs.append(fz)
        case_names.append(z.name)
        load_nodes.append(n)
        if F[2] < -0.5 * float(np.linalg.norm(F)):
            weights.append(n)
    plate_strokes = [
        st for st in getattr(spec, "strokes", ())
        if getattr(st, "kind", None) == "plate" and float(getattr(st, "surface_pressure_kpa", 0.0) or 0.0) > 0.0
    ]
    plate_n, surface_n, live_surface = 0.0, 0.0, False
    if plate_strokes:
        from biotopo.engine.plate_load import assign_top_faces
        from biotopo.engine.topo_solver import _plate_outer_normal

        top_el_p, top_nd_p = _top_surface(fem, fem_solid)
        centers = fem.exyz[top_el_p] + np.array([0.0, 0.0, 0.5 * h])
        shares = assign_top_faces(plate_strokes, centers, h)
        for idx_st, (st, (faces_p, frac_p, touches)) in enumerate(zip(plate_strokes, shares)):
            st_name = str(getattr(st, "name", "") or f"plate_{idx_st}")
            if len(faces_p) == 0:
                loads.append({"name": st_name, "nodes": 0, "force_n": [0.0, 0.0, 0.0]})
                if not touches:
                    missed.append(st_name)
                continue
            # force = pressure x loaded area of the real object; a quarter of each face goes to each of its corners
            face_mm2 = frac_p * (h * scale) ** 2
            f_face = float(st.surface_pressure_kpa) * 1e-3 * face_mm2 * dyn
            nd = top_nd_p[faces_p]
            fp = np.zeros(fem.ndof)
            np.add.at(fp, 3 * nd.ravel() + 2, -np.repeat(f_face / 4.0, 4))
            n = np.unique(nd)
            loads.append({"name": st_name, "nodes": int(len(n)), "force_n": [0.0, 0.0, round(-float(f_face.sum()), 2)],
                          "area_m2": round(float(face_mm2.sum()) * 1e-6, 6)})
            plate_n += float(f_face.sum())
            if abs(float(_plate_outer_normal(st)[2])) < 0.85:                # as in the optimiser: from here pressure also pushes sideways
                not_modelled.append(f"poziome parcie na pochyłą płytę {st_name}")
            f += fp
            spread.append(n)
            case_fs.append(fp)
            case_names.append(st_name)
            load_nodes.append(n)
    # ---- v1.6: area loads on the finished body (`loads.surface_loads`); permanent ones join the self weight below
    f_dead: Optional[np.ndarray] = None
    fixed_loads: Dict[str, float] = {}                                      # permanent area loads by name [N]
    for item in getattr(ld, "surface_loads", None) or ():
        unit, area = _surface_load(fem, item, h, scale)
        kpa = 0.0 if unit is None else float(item.kpa) if item.kpa is not None else float(item.total_n) / area * 1e3
        total = kpa * 1e-3 * area * dyn
        loads.append({"name": item.name, "nodes": 0 if unit is None else int(np.count_nonzero(unit)), "force_n": [0.0, 0.0, round(-total, 2)],
                      "area_m2": round(area * 1e-6, 6), "kpa": round(kpa, 6), "permanent": bool(item.permanent)})
        if unit is None:
            missed.append(item.name)
            continue
        if item.kpa is not None and total > 0.0:
            got_ = area / scale ** 2 / max(_seen_from_above(mesh, h, item.x_mm, item.y_mm, item.z_mm), 1e-9)
            if got_ < SEEN:
                not_modelled.append(f"reszty obciążenia: część bryły jest za cienka dla siatki, policzono {100.0 * got_:.0f}% „{item.name}”")
        if total <= 0.0:
            continue
        fs = unit * kpa * dyn
        surface_n += total
        if item.permanent:
            f_dead = fs if f_dead is None else f_dead + fs
            fixed_loads[item.name] = total
        else:
            f += fs
            spread.append(np.flatnonzero(unit[2::3]))
            case_fs.append(fs)
            case_names.append(item.name)
            live_surface = True
    # ---- D6: snow (top faces, projected area) and wind (windward faces, both directions) of the real object
    f_snow: Optional[np.ndarray] = None
    f_wind: Optional[Dict[str, np.ndarray]] = None
    if climate_on:
        climate: Dict[str, Any] = {}
        snow_kpa = float(getattr(ld, "snow_kpa", 0.0) or 0.0)
        wind_kpa = float(getattr(ld, "wind_kpa", 0.0) or 0.0)
        if snow_kpa > 1e-3:
            f_snow, s_info = _snow_load(fem, fem_solid.shape, snow_kpa, dyn)
            climate["snow"] = s_info
            if f_snow is None:
                not_modelled.append("śnieg (brak wierzchu bryły)")
            else:
                got_ = s_info["columns"] * h ** 2 / max(_seen_from_above(mesh, h), 1e-9)
                if got_ < SEEN:
                    not_modelled.append(f"reszty śniegu: część bryły jest za cienka dla siatki, policzono {100.0 * got_:.0f}%")
                f += f_snow
                spread.append(np.flatnonzero(f_snow[2::3]))
                case_fs.append(f_snow)
                case_names.append("snieg")
        if wind_kpa > 1e-3:
            f_wind, w_info = _wind_loads(fem, fem_solid.shape, wind_kpa, float(getattr(ld, "wind_dir_deg", 0.0) or 0.0), dyn)
            across_, a_info = _wind_loads(fem, fem_solid.shape, wind_kpa, float(getattr(ld, "wind_dir_deg", 0.0) or 0.0) + 90.0, dyn)
            f_wind.update({f"side{t}": v for t, v in across_.items()})       # it blows from every side, whatever the shape was designed for
            climate["wind"] = {**w_info, "across": a_info}
        if climate:
            out["climate"] = climate
    clim_n = 0.0
    if f_snow is not None:
        clim_n += float(np.abs(f_snow[2::3]).sum())
    if f_wind is not None:
        clim_n += max(float(np.hypot(f_wind[t][0::3].sum(), f_wind[t][1::3].sum())) for t in f_wind)
    other_n = zone_n + clim_n + plate_n + surface_n
    if sw_pending is not None:
        sw_pos, sw_val = sw_pending
        if sw_val * dyn > OWN_WEIGHT_SHARE * max(other_n, 1e-9) and other_n > 0.0 and self_weight is None and abs(s_spec - 1.0) <= 1e-6:
            # the spec asks for self weight (include_self_weight) and the model is the object itself (scale 1:1):
            # compute it instead of refusing a verdict because of a missing load
            sw_on, sw_auto = True, True
        elif sw_val * dyn > OWN_WEIGHT_SHARE * max(other_n, 1e-9):
            not_modelled.insert(sw_pos, f"ciężar własny (~{sw_val:.0f} N)" if sw_val >= 0.5 else f"ciężar własny (~{sw_val:.2g} N)")
    out.update(loads=loads, supports_nodes=int(len(fixed_nodes)), load_path_ok=bool(len(fixed_nodes) > 0 and not missed),
               load_zones_missed=missed)
    # ---- D5: self weight as a permanent body force (opt-in at scale 1, default with real scale)
    f_G: Optional[np.ndarray] = None
    if sw_on:
        gdir = np.asarray(getattr(load_spec.loads, "gravity_dir", (0.0, 0.0, -1.0)) or (0.0, 0.0, -1.0), dtype=np.float64)
        gn = float(np.linalg.norm(gdir))
        gdir = gdir / gn if gn > 1e-9 else np.array([0.0, 0.0, -1.0])
        acc = gdir * 9.81 * g_mult * dyn * swf
        f_G, m_kg = fem.gravity_load(rho_elem, acc)
        if coat_setup is not None:  # D10: coating mass in the self weight
            for d in range(3):
                if acc[d] != 0.0:
                    f_G[d::3] += coat_setup["node_mass_kg"] * acc[d]
            m_kg += float(coat_setup["node_mass_kg"].sum())
        out["self_weight"] = {
            "included": True, "mass_kg": round(m_kg, 3),
            "force_n": [round(float(v), 2) for v in f_G.reshape(-1, 3).sum(0)],
            "acceleration_m_s2": [round(float(v), 4) for v in acc],
            "factors": {"gravity_g": g_mult, "dynamic_factor": dyn, "self_weight_factor": swf},
            "source": ("argument self_weight" if self_weight is not None else
                       "auto (include_self_weight, > 2% obciążenia)" if sw_auto else "auto (real_scale + include_self_weight)"),
        }
    if f_dead is not None:                                                # permanent like the self weight: same cases, same factor
        f_G = f_dead if f_G is None else f_G + f_dead
    # ---- uniform temperature change as initial strain (opt-in)
    f_T: Optional[np.ndarray] = None
    sig0: Optional[np.ndarray] = None
    if abs(dT) > 1e-12:
        skin_src = get_material(spec.material) if is_core_elem is not None else mat
        a_skin, a_src = resolve_alpha_per_k(skin_src, alpha_per_k)
        alpha_e: Any = a_skin
        tinfo: Dict[str, Any] = {"delta_t_k": dT, "alpha_per_k": a_skin, "alpha_source": a_src,
                                 "free_strain": float(f"{a_skin * dT:.4e}")}
        if is_core_elem is not None:
            a_core, c_src = resolve_alpha_per_k(core_alpha_src, None)
            alpha_e = np.where(is_core_elem, a_core, a_skin)
            tinfo.update(alpha_core_per_k=a_core, alpha_core_source=c_src)
        f_T, sig0 = fem.thermal_load(np.asarray(alpha_e, dtype=np.float64) * dT)
        out["temperature"] = tinfo
    # ---- load arrangements (opt-in)
    lc_vecs: List[np.ndarray] = []
    lc_tf: List[float] = []
    lc_info: List[Dict[str, Any]] = []
    halves: List[np.ndarray] = []                                           # per case: where a half case acts
    if lc_list:
        from biotopo.engine.load_habits import acts_in

        cx, cy = (np.asarray(mesh.bounds[0], float) + np.asarray(mesh.bounds[1], float))[:2] / 2.0
        NX, NY = fem.nxyz[:, 0], fem.nxyz[:, 1]
        top_el = top_nd = None
        if f_wind is not None and not any(str(c["kind"]).startswith("wind") for c in lc_list):
            for tag in ("+", "-"):  # as in the optimiser: wind acts in both directions together with the other loads
                lc_list.append({"name": f"wiatr{tag}", "factor": 1.0, "temperature_factor": None, "split_mm": None,
                                "radius_mm": 0.0, "self_weight": None, "wind_factor": 1.0, "kind": f"wind{tag}",
                                "pattern": f"wind{tag}", "auto": True})
        if f_wind is not None:
            _add_wind_across(lc_list)
        for c in lc_list:
            kind = c["kind"]
            vec = np.zeros(fem.ndof)
            keep = np.ones(fem.nn, bool)
            info: Dict[str, Any] = {"name": c["name"], "pattern": c["pattern"]}
            if c.get("auto"):
                info["auto"] = True
            if kind == "point":
                if top_el is None:
                    top_el, top_nd = _top_surface(fem, fem_solid)
                rad = max(1.5 * h, c["radius_mm"])
                exy = fem.exyz[top_el, :2]
                near = np.flatnonzero(np.hypot(exy[:, 0] - c["x"], exy[:, 1] - c["y"]) <= rad)
                if len(near):  # highest surface under the point (deck above an arch, not the arch)
                    ez = fem.exyz[top_el[near], 2]
                    near = near[ez >= ez.max() - 1.5 * h]
                    pn = np.unique(top_nd[near].ravel())
                    np.add.at(vec, 3 * pn + 2, -c["P"] / len(pn))
                    load_nodes.append(pn)
                    info["nodes"] = int(len(pn))
                else:
                    missed.append(c["name"])
                    info["nodes"] = 0
                    info["warning"] = "punkt poza wierzchem bryły — obciążenie nie przyłożone"
            elif kind != "thermal":
                if kind in ("half_x-", "half_x+"):
                    s = c["split_mm"] if c["split_mm"] is not None else cx
                    keep = NX < s if kind == "half_x-" else NX >= s
                elif kind in ("half_y-", "side_y+"):
                    s = c["split_mm"] if c["split_mm"] is not None else cy
                    keep = NY < s if kind == "half_y-" else NY >= s
                if c.get("zones"):
                    unknown = [n for n in c["zones"] if n not in case_names and n not in missed]
                    if unknown:
                        out.update(error=f"load_cases „{c['name']}”: nie ma obciążenia „{unknown[0]}”.", error_en=f"load_cases “{c['name']}”: there is no load “{unknown[0]}”.",
                                   time_s=round(time.perf_counter() - t0, 2))
                        return out
                    info["zones"] = list(c["zones"])
                if c.get("reverse") in missed:
                    info["warning"] = f"obciążenie „{c['reverse']}” nie dotyka bryły"
                elif c.get("reverse"):
                    if c["reverse"] not in case_names:
                        out.update(error=f"load_cases „{c['name']}”: nie ma obciążenia „{c['reverse']}”, które miałoby działać w drugą stronę.",
                                   error_en=f"load_cases “{c['name']}”: there is no load “{c['reverse']}” to act the other way.", time_s=round(time.perf_counter() - t0, 2))
                        return out
                table_ = {n: s for n, s in acts_in(c, case_names).items() if n in case_names}
                acting = sum((table_[n] * v for n, v in zip(case_names, case_fs) if n in table_), np.zeros(fem.ndof))      # every load, also two of the same name
                vec = acting * np.repeat(keep, 3)
                if kind.startswith("push_"):                                   # a push from the side acts where the loads are, in their proportion
                    at_ = np.linalg.norm(acting.reshape(-1, 3), axis=1)
                    if at_.sum() > 0.0:
                        vec["xy".index(kind[5])::3] += (1.0 if kind[-1] == "+" else -1.0) * c["push_n"] * dyn * at_ / at_.sum()
                    else:
                        info["warning"] = "nie ma obciążenia, przy którym działałoby parcie z boku"
                if kind.startswith("wind"):
                    if f_wind is None:
                        info["warning"] = "brak wiatru: loads.wind_kpa = 0 albo climate_loads=False — przypadek bez wiatru"
                    else:
                        vec = vec + c["wind_factor"] * f_wind[kind[4:].lstrip("_")]
            vec = vec * c["factor"]
            tf = c["temperature_factor"]
            if tf is None:
                tf = 1.0 if f_T is not None else 0.0
            if f_T is None and (tf or kind == "thermal"):
                info["warning"] = "temperatura pominięta: brak temperature_uniform_k"
                tf = 0.0
            info["applied_force_n"] = [round(float(v), 3) for v in vec.reshape(-1, 3).sum(0)]
            info["factor"] = c["factor"]
            info["temperature_factor"] = tf
            info["empty"] = bool(not tf and not np.any(vec))
            if info["empty"] and "warning" not in info:
                info["warning"] = "układ nie przykłada żadnego obciążenia"
            gf = 0.0
            if f_G is not None and kind == "point" and info.get("nodes") == 0:
                # missed point: the case is not applied at all (no G-only stand-in that could govern the report)
                info["self_weight_factor"] = 0.0
            elif f_G is not None:
                gf = 1.0 if c["self_weight"] is None else float(c["self_weight"])
                info["self_weight_factor"] = gf
                if gf:
                    own = f_G if f_dead is None else f_G - f_dead
                    info["self_weight_force_n"] = [round(float(v), 2) for v in (gf * own).reshape(-1, 3).sum(0)]
                    if f_dead is not None:
                        info["permanent_loads_force_n"] = [round(float(v), 2) for v in (gf * f_dead).reshape(-1, 3).sum(0)]
                    info["empty"] = False
                    if info.get("warning") == "układ nie przykłada żadnego obciążenia":
                        info.pop("warning")
            elif c["self_weight"]:
                info["self_weight_note"] = "ciężar własny wyłączony w tym sprawdzeniu — współczynnik pominięty"
            vtot = vec + tf * f_T if tf else vec
            halves.append(keep)
            lc_vecs.append(vtot + gf * f_G if gf else vtot)
            lc_tf.append(float(tf))
            lc_info.append(info)
        out.update(load_path_ok=bool(len(fixed_nodes) > 0 and not missed), load_zones_missed=missed)
        if all(i["empty"] for i in lc_info):
            out.update(error=("Żaden układ z load_cases nie przykłada obciążenia (brak sił w strefach i brak temperatury)."
                              if f_G is None else "Żaden układ z load_cases nie przykłada obciążenia (brak sił "
                              "w strefach i temperatury, punkty poza bryłą albo self_weight = 0)."),
                       load_path_ok=False, time_s=round(time.perf_counter() - t0, 2))
            return out
    has_own = float(swf * (max((float(i.get("self_weight_factor") or 0.0) for i in lc_info), default=0.0) if lc_list else 1.0)) if sw_on else 0.0      # the largest part of the own weight that some case has
    if not any(str(q).startswith("ciężar własny") for q in not_modelled):
        out.update(_own_weight_gap(own_kg, has_own, other_n, g_mult, dyn, None if sw_on else sw_pending is None))
    from biotopo import force_amounts

    by_name: Dict[str, np.ndarray] = {}                                     # two zones may have the same name: they act together
    for n_, v_ in zip(case_names, case_fs):
        by_name[n_] = by_name[n_] + v_ if n_ in by_name else v_
    areas_ = {str(r["name"]): float(r["area_m2"]) for r in loads if r.get("area_m2")}
    if f_snow is not None:
        areas_["snow_kpa"] = float(out["climate"]["snow"]["area_m2"])
    if any(q.unit in ("kg/m2", "kPa") for q in getattr(load_spec.loads, "forces", ())):
        cells_ = np.rint((fem.nxyz - fem.nxyz.min(0)) / h).astype(np.int64)
        for n_ in {z.name for z in load_zones} & set(by_name):
            v_ = by_name[n_].reshape(-1, 3)
            covered_ = force_amounts.covered_area(cells_[np.any(v_ != 0.0, axis=1)], v_.sum(0)) * h ** 2                    # the check reaches one element beyond the zone
            areas_[n_] = min(covered_, sum(force_amounts.outline_area(z, v_.sum(0)) for z in load_zones if z.name == n_)) * scale ** 2 * 1e-6
    seen_ = force_amounts.from_check(load_spec, lc_list or [], lc_info, halves, by_name, f_wind, areas_, dyn, float(live_g))
    amounts_ = force_amounts.measure(load_spec, seen_)
    left_, listed_, small_ = _not_computed(load_spec, lc_list, lc_info, halves, by_name, f_wind, fixed_loads, missed, dyn, amounts_)
    if amounts_:
        out["forces_computed"] = {i: {"value": float(f"{r['value']:.6g}"), **({"only": r["only"]} if "only" in r else {}), **({"one_way": True} if r["one_way"] else {})} for i, r in amounts_.items() if r["value"] is not None}
    if small_:
        out["forces_too_small"] = small_
        if as_listed and load_cases is None and load_spec is spec and spec.external_body is None and (larger_ := force_amounts.as_listed(load_spec, seen_, small_)) is not None:
            return {"as_listed": larger_}
    if left_:
        out["loads_left_out"] = left_
    if listed_:
        out["forces_left_out"] = listed_
    if len(fixed_nodes) == 0 or (not load_nodes and f_T is None and f_G is None and f_snow is None
                                 and f_wind is None and not live_surface and not lc_list):
        msg = "Brak podpór albo żadna strefa obciążenia nie dotyka głównej bryły."
        if load_zones and zone_g <= 1e-6:
            msg = "Grawitacja 0 g zeruje siły ze stref, więc nie ma czego sprawdzić. Wyłącz loads.gravity_scales_live_load, jeśli to nie są ciężary."
        if float(out.get("loose_volume_pct") or 0.0) > MAX_LOOSE_PCT:        # the supports or loads sit on a part that fell off
            msg = (f"Siatka jest za rzadka: {out['loose_volume_pct']:.1f}% bryły nie trzyma się głównej części, a na niej są podpory "
                   f"albo obciążenia. Zmniejsz h_mm (teraz {h:.2f} mm).")
        out.update(error=msg,
                   time_s=round(time.perf_counter() - t0, 2))
        return out
    fixed_dofs = np.unique(np.concatenate(sup_dofs)) if sup_dofs else np.array([], np.int64)
    mech, sup_cond = _rigid_body_check(fem.nxyz, fixed_dofs)
    if mech:
        out.update(error=f"Podpory: {mech}.", load_path_ok=False, time_s=round(time.perf_counter() - t0, 2))
        return out
    if sup_cond < 1e-4 and "support_dofs" in out:
        out["support_warning"] = (f"Podpory słabo uwarunkowane (λmin/λmax = {sup_cond:.1e}): któryś ruch bryły trzyma "
                                  f"tylko rozmiar strefy podparcia — wynik jest wrażliwy na jej geometrię.")
    # load_combination="separate": every load zone is its own case (as in the optimiser); report the worst case
    rhs = case_fs if (separate and len(case_fs) > 1) else [f]
    names = case_names if (separate and len(case_fs) > 1) else ["all"]
    if f_wind is not None and not lc_list:
        if separate:  # as in the optimiser: every zone / snow case on its own, plus wind in both directions
            rhs, names = (list(case_fs) + [f_wind[t] for t in WIND_CASES], list(case_names) + list(WIND_CASES.values()))
        else:
            rhs, names = [f + f_wind[t] for t in WIND_CASES], list(WIND_CASES.values())
    t_factors = [0.0] * len(rhs)
    if not load_nodes and not live_surface and f_snow is None and f_wind is None and (f_T is not None or f_G is not None):  # temperature and/or self weight only
        rhs, names = [np.zeros(fem.ndof)], ["temperature" if f_G is None else ("self_weight" if f_T is None
                                                                                else "self_weight+temperature")]
        out["own_weight_only"] = bool(f_T is None and getattr(ld, "carries_nothing", False))
    if f_T is not None:
        rhs = [r + f_T for r in rhs]
        t_factors = [1.0] * len(rhs)
    if f_G is not None:  # permanent action: present in every case
        rhs = [r + f_G for r in rhs]
    if lc_list:
        rhs, names, t_factors = lc_vecs, [c["name"] for c in lc_list], lc_tf
    try:
        n_modal = _parse_modal(modal)["n"]
    except (ValueError, TypeError):
        n_modal = 0
    from biotopo.engine import check_plan
    from biotopo.engine.buckling_levels import CONCEPT_MAX_DOF

    plan = check_plan.estimate(fem.nel, fem.ndof, len(rhs), buckling=level if n_buckling else None,
                               buckling_dof=min(fem.ndof, CONCEPT_MAX_DOF) if level == "concept" else fem.ndof, modes=n_buckling, modal=n_modal)
    slow = buckling_level is not None or fem.ndof > 60_000          # a small plain check keeps its short report
    if slow:
        out["estimate"] = plan
    free_gb = check_plan.free_memory_gb()
    if h_mm is None and plan["memory_gb"] > SHARE * free_gb and fem.nel > LEAST_ELEMENTS:      # `run_final_check` goes to a coarser grid when this one has let its arrays go
        return {"too_large": {"elements": int(fem.nel), "h_mm": float(h), "memory_gb": float(plan["memory_gb"]), "free_gb": float(free_gb)}}
    if plan["memory_gb"] > free_gb and fem.ndof > 100_000:
        need = h * (plan["memory_gb"] / max(0.8 * free_gb, 0.3)) ** (1.0 / 3.0)
        out.update(error=f"Za mało pamięci: kontrola potrzebuje ok. {plan['memory_gb']:.1f} GB, a wolne jest {free_gb:.1f} GB. Podaj h_mm co najmniej {need:.3g} albo zamknij inne programy.",
                   error_en=f"Not enough memory: the check needs about {plan['memory_gb']:.1f} GB and {free_gb:.1f} GB is free. Use h_mm of at least {need:.3g} or close other programs.",
                   time_s=round(time.perf_counter() - t0, 2))
        return out
    report_progress(plan["pl"], plan["en"])
    report_progress(f"Liczę ugięcia i naprężenia: {fem.nel} elementów, przypadki obciążenia: {len(rhs)}…",
                    f"Computing deflections and stresses: {fem.nel} elements, load cases: {len(rhs)}…")
    t_static = time.perf_counter()
    us, solver_used, resid = fem.solve_many(
        rhs, fixed_dofs, solver=fc_solver_req, threads=fc_threads_req
    )
    if engine_requested == "v2" and str(solver_used).startswith("voxel_mg"):
        engine_used = "v2"
    core = np.ones(fem.nel, bool)                                    # partly filled elements count with their filling: in a thin wall they are the surface
    excl = _near_mask(fem, np.concatenate([fixed_nodes] + [np.asarray(n, int) for n in load_nodes]),
                      max(2.0 * h, 3.0 / scale))  # 3 mm of the real object (model coordinates here)

    def _case_stress(u, tf):
        s = fem.stresses(u)
        return s - tf * sig0 if (sig0 is not None and tf) else s

    def _surface_stress(u, tf):
        """Stresses at the corners of the elements: strength is judged where the stress is largest, not in the middle."""
        return fem.node_stresses(u, tf * sig0 if (sig0 is not None and tf) else None, is_core_elem)

    kept_mises: Dict[int, np.ndarray] = {}
    kept_rows: List[np.ndarray] = []

    def _surface_mises(i: int) -> Tuple[np.ndarray, np.ndarray]:
        """(von Mises stress at the corners, rows (nel, 8)) of case `i`: computed once, needed by the numbers, the colours and the search for the weakest place."""
        if i not in kept_mises:
            table_i, rows_i = _surface_stress(us[i], t_factors[i])
            kept_mises[i] = von_mises(table_i)
            if not kept_rows:
                kept_rows.append(rows_i)                              # the same for every case
        return kept_mises[i], kept_rows[0]

    def surface_of(i: int) -> np.ndarray:
        v_i, rows_i = _surface_mises(i)
        return v_i[rows_i].max(1)

    inner = core & ~excl
    pool = inner if inner.any() else core
    cases = []
    look_at_form = buckling_level is not None and not composite_active      # a body for people to look at, not a step of an optimiser
    strongest = np.zeros(fem.nel) if look_at_form else None
    for i_c, (name, u, tf) in enumerate(zip(names, us, t_factors)):
        vm_c = surface_of(i_c)
        if strongest is not None:
            np.maximum(strongest, vm_c, out=strongest)
        util_c = vm_c / allow_elem
        idx_c = np.flatnonzero(pool)[int(np.argmax(util_c[pool]))]
        cases.append(dict(
            name=name,
            p98=_share_below(vm_c, fem.frac, 98),
            p999=_share_below(vm_c, fem.frac, 99.9),
            vmax=float(vm_c[idx_c]),
            util_p98=_share_below(util_c, fem.frac, 98),
            util_p999=_share_below(util_c, fem.frac, 99.9),
            util_vmax=float(util_c[idx_c]),
            idx=int(idx_c),
            umax=float(np.abs(u).reshape(-1, 3).max()),
            p50=_share_below(vm_c, fem.frac, 50),
            vmax_all=float(vm_c[core].max()) if tf else None,
            util_all=float(util_c[core].max()) if tf else None,
        ))
    worst = max(cases, key=lambda c: c["util_p98"])
    p98, p999 = worst["p98"], max(c["p999"] for c in cases)
    util_p98 = worst["util_p98"]
    util_p999 = max(c["util_p999"] for c in cases)
    wmax = max(cases, key=lambda c: c["util_vmax"])
    vmax, util_vmax, idx = wmax["vmax"], wmax["util_vmax"], wmax["idx"]
    u = us[[c["name"] for c in cases].index(wmax["name"])]
    if lc_list:
        rows = []
        for c, info in zip(cases, lc_info):
            empty = info.pop("empty", False)
            if empty or (info.get("nodes") == 0 and not info.get("temperature_factor")):  # nothing applied: no numbers that look like a pass
                rows.append(dict(info, sf_p98=None, sf_max_excl=None, vm_p50_mpa=None, vm_p98_mpa=None,
                                 vm_max_excl_mpa=None, max_displacement_mm=None, hotspot_mm=None))
                continue
            row = dict(info, sf_p98=round(min(99.0, 1.0 / max(c["util_p98"], 1e-9)), 2),
                       sf_max_excl=round(min(99.0, 1.0 / max(c["util_vmax"], 1e-9)), 2),
                       vm_p50_mpa=round(c["p50"], 3), vm_p98_mpa=round(c["p98"], 3),
                       vm_max_excl_mpa=round(c["vmax"], 3), max_displacement_mm=round(c["umax"], 4),
                       hotspot_mm=[round(float(v), 1) for v in fem.exyz[c["idx"]]])
            if c["vmax_all"] is not None:
                row["vm_max_incl_supports_mpa"] = round(c["vmax_all"], 3)
                row["sf_max_incl_supports"] = round(min(99.0, 1.0 / max(c["util_all"], 1e-9)), 2)
            rows.append(row)
        out["load_cases"] = rows
        out["governing_case"] = wmax["name"]
        live = [r for r in rows if r["sf_p98"] is not None]
        if not live:
            out.update(error="Żaden układ z load_cases nie został przyłożony (punkty poza bryłą).", load_path_ok=False,
                       time_s=round(time.perf_counter() - t0, 2))
            return out
        g_p98 = min(live, key=lambda r: r["sf_p98"])
        g_max = min(live, key=lambda r: r["sf_max_excl"])
        g_u = max(live, key=lambda r: r["max_displacement_mm"])
        rows = live
        out["envelope"] = dict(
            cases=len(rows), cases_without_load=len(out["load_cases"]) - len(rows),
            sf_p98_min=g_p98["sf_p98"], governing_sf_p98=g_p98["name"],
            sf_max_excl_min=g_max["sf_max_excl"], governing_sf_max_excl=g_max["name"],
            vm_p98_max_mpa=max(r["vm_p98_mpa"] for r in rows),
            vm_max_excl_max_mpa=max(r["vm_max_excl_mpa"] for r in rows),
            max_displacement_mm=g_u["max_displacement_mm"], governing_displacement=g_u["name"],
        )
    if (crack := getattr(mat if is_core_elem is None else get_material(spec.material), "tensile_crack_mpa", None)):
        # v1.6: brittle material: where the largest principal tension is; a notice and a word in the verdict
        in_skin = pool if is_core_elem is None else pool & ~is_core_elem
        peak = np.full(fem.nel, -np.inf)
        by_case = np.zeros(fem.nel, dtype=np.int32)
        for i, (u_c, tf_c) in enumerate(zip(us, t_factors)):
            table_c, corner_c = _surface_stress(u_c, tf_c)
            s1 = _largest_principal(table_c)[corner_c].max(1)
            by_case[s1 > peak] = i
            peak = np.maximum(peak, s1)
        ids = np.flatnonzero(in_skin)
        if len(ids):
            at = int(ids[int(np.argmax(peak[ids]))])
            vol = fem.frac[ids]
            out["tension"] = {
                "limit_mpa": float(crack), "max_mpa": round(float(peak[at]), 3), "p99_mpa": round(_share_below(peak[ids], vol, 99), 3),
                "at_mm": [round(float(v), 1) for v in fem.exyz[at]], "case": names[int(by_case[at])],
                "over_limit": bool(peak[at] > float(crack)), "share_over_limit_pct": round(100.0 * float(vol[peak[ids] > float(crack)].sum() / vol.sum()), 2),
            }
    if not lc_list and len(cases) > 1:
        out["load_cases"] = [
            {"name": c["name"], "sf_p98": round(min(99.0, 1.0 / max(c["util_p98"], 1e-9)), 2),
             "sf_max_excl": round(min(99.0, 1.0 / max(c["util_vmax"], 1e-9)), 2)} for c in cases
        ]
        out["governing_case"] = wmax["name"]
    voxel_mass_g = float((fem.frac * rho_elem).sum()) * h ** 3 * 1e-6
    out.update(
        vm_p98_mpa=round(p98, 3), vm_p999_mpa=round(p999, 3), vm_max_excl_mpa=round(vmax, 3),
        sf_p98=round(min(99.0, 1.0 / max(util_p98, 1e-9)), 2),
        sf_p999=round(min(99.0, 1.0 / max(util_p999, 1e-9)), 2),
        sf_max_excl=round(min(99.0, 1.0 / max(util_vmax, 1e-9)), 2),
        exact={"sf_p98": min(99.0, 1.0 / max(util_p98, 1e-9)), "sf_max_excl": min(99.0, 1.0 / max(util_vmax, 1e-9)), "voxel_mass_g": voxel_mass_g, "volume_cm3": float(fem.frac.sum()) * h ** 3 * 1e-3},      # not rounded: what is compared
        hotspot_mm=[round(float(v), 1) for v in fem.exyz[idx]],
        max_displacement_mm=round(max(c["umax"] for c in cases), 4),
        deflection=_deflection_report(fem, support_zones, us, names),
        elements_per_wall=_elements_per_wall(mesh, h, max_elements),
        voxel_mass_g=round(voxel_mass_g, 1),  # model (printed part) mass
        solver=solver_used, rel_residual=float(f"{resid:.2e}"),
        final_check_solver_used=solver_used,
        final_check_solver_fallback_reason=getattr(fem, "solver_fallback_reason", None),
        engine_requested=engine_requested,
        engine_used=engine_used,
        time_s=round(time.perf_counter() - t0, 2),
    )
    if strongest is not None:
        from biotopo.engine.form_check import form_facts, idle_share

        try:
            out["form"] = {**form_facts(mesh, spec), "idle_pct": idle_share(strongest, fem.frac, p98)}
        except Exception as exc:                                       # a hint only
            logging.getLogger(__name__).info("Form facts skipped: %s", exc)
    friction_ = float(getattr(spec.loads, "floor_friction", 0.3) or 0.3)
    supports_ = [z for z in spec.zones if z.role in ("anchor", "ground_contact")]
    from biotopo.engine.stability import is_building, on_foundation

    founded_ = bool(getattr(spec.loads, "founded", False)) and bool(supports_) and is_building(spec)
    if supports_ and not founded_ and all(z.role == "ground_contact" for z in supports_):   # nothing is bolted: the FEM holds the feet, so tipping is a separate sum
        at_mm = fem.nxyz * fem.scale
        feet_ = at_mm[fixed_nodes]
        own = np.broadcast_to(np.asarray(rho_elem, dtype=np.float64), (fem.nel,)) * fem.frac * fem.h ** 3 * 1e-9 * 9.81 * g_mult
        centre_ = (fem.exyz * fem.scale * own[:, None]).sum(0) / max(float(own.sum()), 1e-300)
        own_f = None if f_G is None else (f_G if f_dead is None else f_G - f_dead)
        table_t = []
        for i_c, (name, vec) in enumerate(zip(names, rhs)):
            # forces without the own weight that this very case contains and without temperature (it pushes on nothing outside)
            share = 1.0 if not lc_list else float(lc_info[i_c].get("self_weight_factor", 1.0))
            live = vec - (0.0 if own_f is None else share * own_f) - (t_factors[i_c] * f_T if f_T is not None else 0.0)
            # the weight that holds the thing down is the one of the case; factors above 1 make a load heavier, never the grip
            table_t.append((name, live.reshape(-1, 3), float(np.abs(vec).max()), min(1.0, share * swf)))
        if found_t := _tipping_report(feet_, at_mm, centre_, float(own.sum()), table_t, friction_):
            out["tipping"] = found_t
        out["may_be_founded"] = is_building(spec)
    from biotopo.engine.stability import falls, foot_grip, slides, turning_held

    push = [fem.reactions(u_c, r_c) for u_c, r_c in zip(us, rhs)]
    patches = _contact_patches(fem, support_zones)
    if founded_:                                                       # the user says it: the feet are held as the FEM holds them, and what holds them is told
        out["foundation"] = on_foundation(fem.nxyz[fixed_nodes] * fem.scale, fem.nxyz * fem.scale, [np.asarray(r_c).reshape(-1, 3) for r_c in rhs], names)
    grip = None if founded_ else foot_grip([(zs, fem.nxyz[nd], [p[nd] for p in push]) for zs, nd in patches if all(z.role == "ground_contact" for z in zs)], names, friction_)
    loose_s_ = 0.0
    if grip is not None:
        out["feet"] = grip
        whole_ = out.get("tipping")
        if not grip["ok"] and whole_ and not falls(whole_) and not slides(whole_) and (look_at_form or fem.ndof <= 200_000):
            from biotopo.engine import loose_feet

            t_loose_ = time.perf_counter()
            slip_ = [i for i in range(len(rhs)) if not foot_grip([(zs, fem.nxyz[nd], [push[i][nd]]) for zs, nd in patches], [names[i]], friction_)["ok"]]

            def factors_(u_f: np.ndarray, i: int) -> Tuple[float, float]:
                table_f, corner_f = _surface_stress(u_f, t_factors[i])
                util_f = von_mises(table_f)[corner_f].max(1) / allow_elem
                return min(99.0, 1.0 / max(_share_below(util_f, fem.frac, 98), 1e-9)), min(99.0, 1.0 / max(float(util_f[pool].max()), 1e-9))

            report_progress("Sprawdzam, czy stopy potrzebują śrub: liczę jeszcze raz na stopach, które mogą się przesunąć…", "Checking whether the feet need screws: computing once more with feet that may slide…")
            try:
                loose_ = loose_feet.check(fem, patches, fixed_dofs, rhs, push, names, slip_, friction_, lambda fs, fd: fem.solve_many(fs, fd, solver=fc_solver_req, threads=fc_threads_req)[0], factors_,
                                          {"sf_p98": min(99.0, 1.0 / max(max(cases[i]["util_p98"] for i in slip_), 1e-9)), "sf_max_excl": min(99.0, 1.0 / max(max(cases[i]["util_vmax"] for i in slip_), 1e-9))})
            except (RuntimeError, MemoryError) as exc:                      # without an answer the notice stays as it is
                logging.getLogger(__name__).info("Loose feet not computed: %s", exc)
                loose_ = None
            if loose_ is not None:
                grip["loose"] = loose_
            loose_s_ = time.perf_counter() - t_loose_
    if turned := turning_held([(zs, fem.nxyz[nd], [p[nd] for p in push]) for zs, nd in patches], h):
        out["supports_hold_turning"] = turned
    del push
    check_plan.learn("static", fem.ndof, time.perf_counter() - t_static - loose_s_, len(rhs))
    if slow:
        out["step_times_s"] = {"static": round(time.perf_counter() - t0, 2)}
    if (n_buckling or n_modal) and precast_joints is None and coat_setup is None:  # the numbers that are ready, before the slower steps
        ready = {k: v for k, v in out.items() if k != "estimate"}
        ready.update(target_safety_factor=float(getattr(spec.optimizer, "target_safety_factor", 2.0) or 2.0))
        ready["pending"] = [k for k, on in (("buckling", n_buckling > 0), ("modal", n_modal > 0)) if on]
        ready["preliminary"] = True
        ready["verdict"] = build_verdict(ready)
        publish_partial(ready)
        report_progress(f"Naprężenia i ugięcia gotowe: zapas {pl_num(str(out['sf_p98']))}, największe przemieszczenie {pl_num(str(round(out['max_displacement_mm'], 2)))} mm. Liczę dalej…",
                        f"Stresses and deflections are ready: safety factor {out['sf_p98']}, largest displacement {round(out['max_displacement_mm'], 2)} mm. Going on…")
    else:
        ready = None
    if view_points is not None:
        disp_case = (out.get("deflection") or {}).get("case")
        u_disp = us[names.index(disp_case)] if disp_case in names else (us[0] if us else None)
        out["view"] = _view_fields(fem, fem_solid, lo, lambda i: _case_stress(us[i], t_factors[i]), _surface_mises, names, np.asarray(view_points, np.float64), u_disp=u_disp)
        if ready is not None:
            publish_partial({**ready, "view": out["view"]})          # the stresses for the screen, while buckling is still being computed
    if engine_requested == "v2" and getattr(fem, "v2_fallback_reason", None):
        out["engine_fallback_reason"] = fem.v2_fallback_reason
    if coat_setup is not None:  # D10: coating stresses, interface shear and wrinkling over all static cases
        from biotopo.engine.coated_skeleton import coating_fem_report

        out["coating"] = coating_fem_report(coat_setup, fem, us, names, excl,
                                            float(nu_skin) if (composite_active and core_props is not None)
                                            else float(getattr(mat, "nu", 0.35)))
        if abs(dT) > 1e-12:
            out["coating"]["not_modelled"].insert(0, f"ΔT = {dT:g} K w powłoce (tylko rdzeń dostaje ε0 = αΔT)")
        out["time_s"] = round(time.perf_counter() - t0, 2)
    if "temperature" in out:
        tc = [c for c in cases if c["vmax_all"] is not None]
        if tc:
            wt = max(tc, key=lambda c: c["util_all"])
            out["temperature"].update(
                vm_max_incl_supports_mpa=round(wt["vmax_all"], 3),
                sf_max_incl_supports=round(min(99.0, 1.0 / max(wt["util_all"], 1e-9)), 2),
                note=("Naprężenia od skrępowanej rozszerzalności są największe przy podporach, które sf_max_excl "
                      "wycina; sf_max_incl_supports je obejmuje (z osobliwością utwierdzenia — wartość górna)."),
            )
    if ortho_info is not None or n_buckling > 0 or fat_cfg is not None:  # D15 opt-in reports on the static cases
        from biotopo.engine import orthotropic_mechanics as _om2

        _t_sf = float(getattr(spec.optimizer, "target_safety_factor", 2.0) or 2.0)
        _d15_reports(out, fem, fixed_dofs, names, us, t_factors, _case_stress, _surface_stress, cases, core, pool, allow_elem,
                     ortho_cfg, ortho_info, n_buckling, fat_cfg, is_core_elem, coat_setup is not None,
                     _t_sf, _om2.resolve_buckling_target(spec, _t_sf, b_factor),
                     (f_factor, "argument fatigue_target_factor") if f_factor is not None
                     else (_t_sf, "target_safety_factor"), level, step_limit_s)
        if isinstance(out.get("buckling"), dict):
            out["buckling"]["requested"] = asked_buckling
            if slow:
                out["step_times_s"]["buckling"] = out["buckling"].get("time_s", 0.0)
        out["time_s"] = round(time.perf_counter() - t0, 2)
    bk_ = out.get("buckling")
    if isinstance(bk_, dict) and bk_.get("ok") is None and is_cancelled():        # the user is waiting for the end: no search for slender parts, and no pass without it
        bk_["stopped_by_user"] = True
    elif not isinstance(bk_, dict) or (bk_.get("ok") is None and (bk_.get("status") == "not_computed" or bk_.get("unproven"))):
        # no answer about buckling: does it matter here? Only slender compressed parts can buckle
        from biotopo.engine.buckling_levels import slender_compression
        from biotopo.engine.orthotropic_mechanics import resolve_buckling_target

        goal_ = float(resolve_buckling_target(spec, float(getattr(spec.optimizer, "target_safety_factor", 2.0) or 2.0), b_factor)[0])
        found_ = [r for r in (slender_compression(fem, _case_stress(u_c, tf_c), goal_) for u_c, tf_c in zip(us, t_factors)) if r is not None]
        if found_:
            thin_ = {**min(found_, key=lambda r: r["factor"]), "target": goal_}
            if isinstance(bk_, dict):
                bk_["slender"] = thin_
            else:
                out["slender_compression"] = thin_
    # ---- bionic_precast: optional dense stress field export & per-seam joint audit
    if export_stress_field or precast_joints is not None:
        h_real_m = float(fem.h) * 1e-3
        exyz_m = fem.exyz * float(fem.scale if use_scale else 1.0) * 1e-3
        s_env_list = [_case_stress(u_c, tf_c) for u_c, tf_c in zip(us, t_factors)]
        # Compute dense stress envelope principal compression sigma3 & direction e3
        s3_min = np.full(fem.nel, np.inf, dtype=np.float64)
        s1_max = np.full(fem.nel, -np.inf, dtype=np.float64)
        e3_dir = np.zeros((fem.nel, 3), dtype=np.float64)
        e3_dir[:, 0] = 1.0
        for s_c in s_env_list:
            T_c = np.zeros((fem.nel, 3, 3), dtype=np.float64)
            T_c[:, 0, 0] = s_c[:, 0]
            T_c[:, 1, 1] = s_c[:, 1]
            T_c[:, 2, 2] = s_c[:, 2]
            T_c[:, 0, 1] = T_c[:, 1, 0] = s_c[:, 3]
            T_c[:, 1, 2] = T_c[:, 2, 1] = s_c[:, 4]
            T_c[:, 0, 2] = T_c[:, 2, 0] = s_c[:, 5]
            ev_c, evec_c = np.linalg.eigh(T_c)
            s3_c = ev_c[:, 0]
            s1_c = ev_c[:, 2]
            upd = s3_c < s3_min
            if np.any(upd):
                s3_min[upd] = s3_c[upd]
                v_u = evec_c[upd, :, 0]
                flip = v_u[:, 0] < 0.0
                v_u[flip] *= -1.0
                e3_dir[upd] = v_u
            np.maximum(s1_max, s1_c, out=s1_max)
        if export_stress_field:
            out["stress_field"] = {
                "exyz_mm": fem.exyz.astype(np.float32),
                "h_real_mm": float(fem.h),
                "scale": float(fem.scale if use_scale else 1.0),
                "frac": fem.frac.astype(np.float32),
                "sigma3_min_mpa": s3_min.astype(np.float32),
                "sigma1_max_mpa": s1_max.astype(np.float32),
                "e3_dir": e3_dir.astype(np.float32),
            }
        if precast_joints is not None:
            pj_cfg = dict(precast_joints)
            seams_x = [float(x) for x in (pj_cfg.get("seams_x_m") or pj_cfg.get("seams_m") or [])]
            pad_t_m = float(pj_cfg.get("pad_thickness_mm", 8.0)) * 1e-3
            pad_E = float(pj_cfg.get("pad_E_mpa", 600.0))
            mu_p = float(pj_cfg.get("friction_mu", 0.60))
            gamma_f = float(pj_cfg.get("gamma_friction", 1.25))
            f_cd = float(pj_cfg.get("f_cd_mpa", 30.0))
            p_arch = float(pj_cfg.get("arch_prestress_kn", 0.0))
            p_deck = float(pj_cfg.get("deck_prestress_kn", 0.0))
            tie_z_cut = pj_cfg.get("exclude_tie_z_below_m")
            valid_bone = np.ones(fem.nel, dtype=bool)          # partly filled elements count with their filling
            if tie_z_cut is not None:
                valid_bone &= exyz_m[:, 2] >= float(tie_z_cut)
            e_base_mpa = float(e_short * e_ratio)
            t_over_h = min(pad_t_m / max(h_real_m, 1e-6), 0.95)
            e_eq_mpa = (
                1.0 / ((1.0 - t_over_h) / max(e_base_mpa, 1.0) + t_over_h / max(pad_E, 1.0))
                if pad_t_m > 0.0
                else e_base_mpa
            )
            pad_mask = np.zeros(fem.nel, dtype=bool)
            pj_warnings: List[str] = []
            seam_rows: List[Dict[str, Any]] = []
            for s_idx, x_s in enumerate(seams_x, start=1):
                # exactly one layer of elements, the one that contains the seam; its section area = sum(filling) x h^2
                x_model = x_s * 1e3 / float(fem.scale if use_scale else 1.0)
                pos = (x_model - float(lo[0])) / h
                layer = int(math.floor(pos + 1e-6))
                if abs(pos - round(pos)) < 1e-6:              # on the border of two layers: the smaller section is the common one
                    fill = [float(fem.frac[valid_bone & (fem.el[:, 0] == q)].sum()) for q in (layer - 1, layer)]
                    if 0.0 < fill[0] < fill[1] or fill[1] == 0.0:
                        layer -= 1
                in_layer = fem.el[:, 0] == layer
                pad_mask |= in_layer
                idx_s = np.flatnonzero(valid_bone & in_layer)
                if len(idx_s) == 0:
                    pj_warnings.append(f"Szew {s_idx} (x={x_s:+.2f} m): brak danych pola naprężeń.")
                    seam_rows.append({
                        "seam_id": s_idx, "x_m": round(x_s, 3), "e3_coverage_pct": 0.0,
                        "compressed_in_sls": False, "ok": False, "warning": "no_field_data",
                    })
                    continue
                dA = fem.frac[idx_s] * h_real_m ** 2
                A_m2 = float(dA.sum())
                zc = float(np.sum(dA * exyz_m[idx_s, 2]) / max(A_m2, 1e-12))
                dz = exyz_m[idx_s, 2] - zc
                I_y = float(np.sum(dA * dz ** 2))
                y_bot = max(zc - float(exyz_m[idx_s, 2].min()), 0.05)
                y_top = max(float(exyz_m[idx_s, 2].max()) - zc, 0.05)
                W_bot = max(I_y / y_bot, 1e-6)
                W_top = max(I_y / y_top, 1e-6)
                r_core_top = W_bot / max(A_m2, 1e-9)
                r_core_bot = W_top / max(A_m2, 1e-9)
                # Weighted principal compression direction e3 on the section
                valid_e3 = s3_min[idx_s] < -0.05
                e3_cov = 100.0 * float(valid_e3.sum()) / max(len(idx_s), 1)
                if valid_e3.any():
                    w_e3 = np.abs(s3_min[idx_s][valid_e3])
                    e3_avg = (e3_dir[idx_s][valid_e3] * w_e3[:, None]).sum(axis=0)
                    e3_avg /= max(float(np.linalg.norm(e3_avg)), 1e-12)
                    e3_ang = float(np.degrees(np.arctan2(e3_avg[2], max(abs(e3_avg[0]), 1e-9))))
                else:
                    e3_avg = np.array([1.0, 0.0, 0.0])
                    e3_ang = 0.0
                    pj_warnings.append(f"Szew {s_idx} (x={x_s:+.2f} m): brak ściskania |σ3|>0.05 MPa dla e3.")
                N_p = p_arch + p_deck
                max_ecc = 0.0
                n_min = math.inf
                min_sig = 1e9
                max_v_util = 0.0
                max_b_util = 0.0
                max_rot_mrad = 0.0
                for s_c in s_env_list:
                    s_sec = s_c[idx_s]
                    sc = -s_sec[:, 0]
                    N_kn = float(np.sum(sc * dA) * 1000.0) + N_p
                    n_min = min(n_min, N_kn)
                    V_kn = float(np.sum(-s_sec[:, 5] * dA) * 1000.0)
                    M_knm = float(np.sum(sc * dz * dA) * 1000.0)
                    e_m = M_knm / N_kn if N_kn > 0 else 999.0
                    ecc_r = (e_m / r_core_top) if e_m >= 0 else (abs(e_m) / r_core_bot)
                    st_top = (N_kn * 1e-3) / max(A_m2, 1e-9) + (M_knm * 1e-3) / W_top
                    st_bot = (N_kn * 1e-3) / max(A_m2, 1e-9) - (M_knm * 1e-3) / W_bot
                    min_sig = min(min_sig, st_top, st_bot)
                    max_ecc = max(max_ecc, ecc_r)
                    v_rd = (mu_p * max(N_kn, 0.0)) / gamma_f
                    max_v_util = max(max_v_util, abs(V_kn) / max(v_rd, 1e-6))
                    max_b_util = max(max_b_util, max(st_top, st_bot) * 1.35 / max(f_cd, 1e-6))
                    if pad_t_m > 0.0 and pad_E > 0.0:
                        rot = abs(st_top - st_bot) / max(pad_E, 1.0) * pad_t_m / max(y_top + y_bot, 0.1) * 1000.0
                        max_rot_mrad = max(max_rot_mrad, rot)
                comp_ok = bool(min_sig >= 0.0 and max_ecc <= 1.0)
                ok_s = bool(comp_ok and max_v_util <= 1.0 and max_b_util <= 1.0)
                seam_rows.append({
                    "seam_id": s_idx,
                    "x_m": round(x_s, 3),
                    "A_m2": round(A_m2, 3) if A_m2 >= 1.0 else float(f"{A_m2:.4g}"),
                    "N_min_kn": float(f"{n_min:.4g}"),
                    "e3_dir": [round(float(v), 4) for v in e3_avg],
                    "e3_angle_deg": round(e3_ang, 2),
                    "e3_coverage_pct": round(e3_cov, 1),
                    "max_ecc_ratio": round(max_ecc, 3),
                    "min_edge_stress_mpa": round(min_sig, 2),
                    "max_shear_util": round(max_v_util, 3),
                    "max_bearing_util": round(max_b_util, 3),
                    "max_rotation_mrad": round(max_rot_mrad, 3),
                    "compressed_in_sls": comp_ok,
                    "ok": ok_s,
                })
            # Temporarily soften pad voxels for the modal analysis below so f1 reflects joint pads
            if bool(pad_mask.any()) and pad_t_m > 0.0:
                _orig_E_pj = fem.E_elem.copy()
                _new_E_pj = _orig_E_pj.copy()
                _new_E_pj[pad_mask] = e_eq_mpa
                fem.E_elem = _new_E_pj
            else:
                _orig_E_pj = None
            pj_disclaimer = (
                "uproszczona ocena styków (bez kontaktu, krata na płaszczyźnie szwu); nie używać do decyzji"
            )
            if pj_disclaimer not in pj_warnings:
                pj_warnings.insert(0, pj_disclaimer)
            out["precast_joints"] = {
                "seams": seam_rows,
                "all_compressed_sls": bool(all(r["compressed_in_sls"] for r in seam_rows)) if seam_rows else False,
                "all_ok": bool(all(r["ok"] for r in seam_rows)) if seam_rows else False,
                "disclaimer": pj_disclaimer,
                "pad_thickness_mm": round(pad_t_m * 1000.0, 2),
                "pad_E_mpa": pad_E,
                "e_eq_pad_mpa": round(e_eq_mpa, 1),
                "pad_voxels": int(pad_mask.sum()),
                "warnings": pj_warnings,
            }
        else:
            _orig_E_pj = None
    else:
        _orig_E_pj = None
    # ---- natural frequencies (opt-in)
    try:
        mopt = _parse_modal(modal)
    except (ValueError, TypeError) as exc:
        mopt = {"n": 0}
        out["modal"] = {"error": str(exc)}
    if use_scale:
        out["real_mass_kg"] = round(float((fem.frac * np.broadcast_to(np.asarray(rho_elem, np.float64), (fem.nel,))).sum())
                                    * fem.h ** 3 * 1e-9, 3)
    mode1_u: Optional[np.ndarray] = None
    if mopt["n"] > 0 and is_cancelled():                                # stopped in the step before: what is ready stays
        out["modal"] = {"error": "Drgań nie policzono, bo liczenie przerwano.", "error_en": "Vibration was not computed, because it was cancelled."}
        mopt = {"n": 0}
    if mopt["n"] > 0:
        extra_t = None
        lmf = float(mopt.get("load_mass_factor", 0.0) or 0.0)
        if lmf > 0.0:
            fz = -(f + f_zones * (1.0 / live_g - 1.0 if live_g > 1e-6 else 0.0))[2::3] / max(dyn, 1e-9)   # downward live load per node [N] at 1 g: mass does not depend on gravity
            extra_t = np.clip(fz, 0.0, None) * lmf / 9.81 * 1e-3  # kg -> t
        if f_dead is not None:  # v1.6: paving and equipment always vibrate with the body
            extra_t = (0.0 if extra_t is None else extra_t) - f_dead[2::3] / max(dyn, 1e-9) / 9.81 * 1e-3
        if coat_setup is not None:  # D10: coating mass (non-structural for the voxel body)
            extra_t = (0.0 if extra_t is None else extra_t) + coat_setup["node_mass_kg"] * 1e-3
        report_progress(f"Liczę drgania: {mopt['n']} postaci. To trwa najdłużej…", f"Computing vibrations: {mopt['n']} modes. This takes the longest…")
        # frequencies: explicit modal.e_factor wins; else E_dyn_mpa of the material (if set) relative to the E used
        # in the static analysis; else the same E (result unchanged vs. pre-D6)
        e_used = e_short * e_ratio
        if mopt.get("e_factor_given"):
            # explicit factor on the short-term modulus (as before D6), independent of e_mode
            ef_modal = mopt["e_factor"] * e_short / e_used
            e_src = "modal.e_factor" if abs(e_used - e_short) > 1e-9 * e_short else None
            e_modal_mpa = e_short * mopt["e_factor"]
        elif e_dyn is not None:
            ef_modal, e_src, e_modal_mpa = e_dyn / e_used, "E_dyn_mpa", e_dyn
        elif abs(e_used - e_short) > 1e-9 * e_short:
            ef_modal, e_src, e_modal_mpa = e_short / e_used, "E_mpa", e_short  # long-term E must not soften frequencies
        else:
            ef_modal, e_src, e_modal_mpa = 1.0, None, e_short
        t_modal = time.perf_counter()
        try:
            out["modal"] = _modal_analysis(fem, fixed_dofs, rho_elem, mopt["n"], ef_modal, mopt["method"],
                                           extra_node_mass_t=extra_t, return_mode1=bool(export_deformation_field), limit_s=step_limit_s)
            if slow:
                out["step_times_s"]["modal"] = round(time.perf_counter() - t_modal, 2)
            mode1_u = out["modal"].pop("_mode1_u", None)
            if e_src and "error" not in out["modal"]:
                out["modal"]["e_source"] = e_src
                out["modal"]["E_modal_mpa"] = round(e_modal_mpa, 3)
            if lmf > 0.0 and "error" not in out["modal"]:
                out["modal"]["load_mass_factor"] = lmf
        except ComputationCancelled:                                  # stresses and deflections are ready: keep them
            out["modal"] = {"error": "Drgań nie policzono, bo liczenie przerwano.", "error_en": "Vibration was not computed, because it was cancelled."}
        except Exception as exc:  # the static check stays valid even if the eigen-solver fails
            out["modal"] = {"error": f"Analiza modalna nie powiodła się: {exc}"}
        finally:
            if _orig_E_pj is not None:
                fem.E_elem = _orig_E_pj
        out["time_s"] = round(time.perf_counter() - t0, 2)
    elif _orig_E_pj is not None:
        fem.E_elem = _orig_E_pj
    target = float(getattr(spec.optimizer, "target_safety_factor", 2.0) or 2.0)
    out["target_safety_factor"] = target
    if isinstance(out.get("orthotropic"), dict) and "ok" in out["orthotropic"]:
        # D15 (decision 2026-12-19): with printed layers the strength criterion is Tsai-Wu (sf_tsai_wu_p98 >= target,
        # sf_tsai_wu_max_excl >= 1); the isotropic von Mises sf_p98 stays in the report as a reference only
        strength_ok = out["orthotropic"]["ok"] is True
        out["strength_criterion"] = "tsai_wu"
    else:
        strength_ok = bool(out["exact"]["sf_p98"] >= target and out["exact"]["sf_max_excl"] >= 1.0)
        if n_buckling > 0 or fat_cfg is not None:   # key only with D15 options (default report unchanged)
            out["strength_criterion"] = "von_mises"

    use_, case_ = np.zeros(fem.nel), np.zeros(fem.nel, np.int32)                                # 1 / factor of every element, the largest over the cases
    for i in range(len(us)):
        row_ = surface_of(i) / allow_elem
        case_[row_ > use_] = i
        np.maximum(use_, row_, out=use_)
    if out.get("strength_criterion") == "tsai_wu":                                              # the same places, with the factor of the layers
        least_ = _exact(out["orthotropic"], "sf_tsai_wu_max_excl")
        use_ = use_ * (1.0 / max(float(least_ or 0.0), 1e-9)) / max(float(use_[pool].max()), 1e-300)
    if spec.external_body is None and getattr(spec, "strokes", None):
        from biotopo.engine.part_use import part_use

        out["parts"] = part_use(spec, fem.exyz, use_, pool, fem.h_geo, case_, names)
    if strength_ok:                                  # enough on paper: is the grid fine enough to say so?
        from biotopo.engine import grid_trust

        i_w = names.index(worst["name"])
        ortho_ = out["orthotropic"] if out.get("strength_criterion") == "tsai_wu" else None
        sf_, spot_ = (_exact(ortho_, "sf_tsai_wu_p98"), _exact(ortho_, "sf_tsai_wu_max_excl")) if ortho_ else (out["exact"]["sf_p98"], out["exact"]["sf_max_excl"])
        fat_ = {**out["fatigue"], **out["fatigue"]["exact"]} if isinstance(out.get("fatigue"), dict) else {}
        most = grid_trust.reserve(0.0)
        if min(sf_ / target, float(fat_.get("sf_goodman_p98", 99.0)) / float(fat_.get("target", 1.0)), float(fat_.get("sf_goodman_min_excl", 99.0))) < most:
            surf = surface_of(i_w)
            util_w = surf / allow_elem
            high = np.flatnonzero(util_w >= _share_below(util_w, fem.frac, 98))                  # the hardest 2% decide the overall factor
            across = grid_trust.wall_elements_at(mesh, h, max_elements, fem.exyz[high])
            bend = grid_trust.bending_share(fem, _case_stress(us[i_w], t_factors[i_w]), high, surf, across)
            rows_ = [dict(grid_trust.judge(sf_, target, across, bend), about="overall")]
            if fat_.get("ok"):
                rows_.append(dict(grid_trust.judge(fat_["sf_goodman_p98"], fat_["target"], across, bend), about="fatigue"))
                if fat_["sf_goodman_min_excl"] < most:                                         # cracks start at one place: at least 1 there, with the reserve for the grid
                    i_f = int(np.argmin(np.linalg.norm(fem.exyz - np.asarray(fat_["hotspot_mm"], float), axis=1)))
                    rows_.append(dict(grid_trust.judge(fat_["sf_goodman_min_excl"], 1.0, grid_trust.wall_elements_at(mesh, h, max_elements, fem.exyz[i_f][None]), 1.0), about="fatigue"))
            bad_ = [r for r in rows_ if not r["ok"]]
            out["grid"] = min(bad_ or rows_, key=lambda r: r["factor"] / r["needed"])
            if bad_:
                out["grid"]["words"] = grid_trust.words(out["grid"], h, max(MIN_H_MM, h * (float(fem.frac.sum()) / (1.5 * max_elements)) ** (1.0 / 3.0)))
        from biotopo.engine import spot_zoom                                                     # the weakest place needs the whole factor too; what is wrong there?

        kept = np.unique(np.concatenate([fixed_nodes] + [np.asarray(n, int) for n in load_nodes]))
        tree_, rad_ = None, max(2.0 * h, 3.0 / scale)

        def beside(points: np.ndarray) -> np.ndarray:
            nonlocal tree_
            if tree_ is None:
                from scipy.spatial import cKDTree

                tree_ = cKDTree(fem.nxyz[kept]) if len(kept) else False
            return tree_.query(points)[0] <= rad_ if tree_ is not False else np.zeros(len(points), bool)

        plain = is_core_elem is None and fem.extra_K is None and not any(t_factors) and float(np.ptp(fem.E_elem)) == 0.0
        out["spot"] = spot_zoom.judge(mesh, fem, float(getattr(mat, "nu", 0.35)), use_, case_, pool, target, us, rhs, np.unique(np.asarray(fixed_dofs) // 3), beside, can_look=plain, coarser=max(1.0, h / wanted_h_mm) if wanted_h_mm else 1.0,
                                      surface=surface_of if plain else None)
        bad_spots_ = out["spot"].pop("bad_spots", None) or [dict(out["spot"])]
        parts_ = [None if spec.external_body is not None else spot_zoom.part_at(spec, r["at_mm"], r["thickness_mm"]) for r in bad_spots_]
        if parts_[0]:
            out["spot"]["part"] = parts_[0][0].name
        for row_, part_ in zip(bad_spots_, parts_):                                                          # the rounds thicken by these rows, so they have to know what the finer grid found
            if part_ and row_.get("confirmed_h_mm") and row_["status"] != "ok":
                for line_ in out.get("parts") or []:
                    if line_["part"] == part_[0].name:
                        line_["factor"] = round(min(float(line_["factor"]), float(row_["factor"])), 3)
        out["spot"]["words"] = spot_zoom.place_words(out["spot"], mesh.bounds)
        waits_ = out["spot"]["status"] == "unclear" and out["spot"]["grid_factor"] >= target                    # enough so far: the place itself has to get a clearly fine grid
        finer_ = max(MIN_H_MM, h * min(0.8, float(out["spot"].get("elements_across") or 3.0) / (1.05 * spot_zoom.FINE if waits_ else 6.5)))        # fine enough to decide, when the limits allow it
        if out["spot"]["status"] == "peak" and out["spot"].get("confirmed_h_mm"):
            pass                                                                                             # a finer grid has already been asked
        elif finer_ <= 0.9 * h and float(fem.frac.sum()) * (h / finer_) ** 3 <= 1.5 * max_elements:
            out["spot"]["finer_h_mm"] = math.floor(finer_ * 1000.0) / 1000.0
        if out["spot"]["status"] in ("weak", "peak"):
            pct_ = out["spot"]["thicker_pct"] = spot_zoom.thicker_by(bad_spots_)
            if pct_ <= 60 and int(out["spot"]["places"]) == len(bad_spots_) and all(q and q[1] for q in parts_):       # one click only when every such place lies in a known part that is as thin as measured
                those = {q[0].name: q[0] for q in parts_}
                out["spot"]["fix"] = {"pl": f"Pogrub {', '.join(f'„{n}”' for n in those)} o {pct_}%", "en": f"Make {', '.join(f'“{n}”' for n in those)} {pct_}% thicker",
                                      "patch": {"upsert_strokes": [spot_zoom.thickened(st, pct_) for st in those.values()]}}
    bent = out["deflection"]                         # bending is too stiff on a coarse grid: how much larger may the deflection be?
    i_d = names.index(bent["case"])
    if bent["max_mm"] > 0.0:
        from biotopo.engine import grid_trust

        more_d, across_d = grid_trust.deflection_reserve(mesh, h, max_elements, fem, _case_stress(us[i_d], t_factors[i_d]), surface_of(i_d))
        if more_d > 1.0:
            bent.update(may_reach_mm=float(f"{bent['max_mm'] * more_d:.3g}"), elements_per_wall=across_d)
    out["meets_target"] = bool(strength_ok and out["spot"]["status"] == "ok" and out["load_path_ok"] and not out.get("not_modelled"))
    if "coating" in out:  # D10: the coating must hold too
        out["meets_target"] = bool(out["meets_target"] and _coating_holds(out["coating"]))
    if out.get("loads_left_out") or out.get("forces_left_out") or out.get("forces_too_small") or out.get("own_weight_missing"):
        out["meets_target"] = False
    if out.get("slender_compression"):   # buckling was not computed at all and may decide here
        out["meets_target"] = False
    for key in ("buckling", "fatigue"):  # D15: opt-in checks must hold too (fatigue only with fatigue_cycles > 0)
        if isinstance(out.get(key), dict) and out[key].get("ok") is not True and not _unasked(out[key]):  # inconclusive does not pass
            out["meets_target"] = False
    if isinstance(out.get("precast_joints"), dict) and out["precast_joints"].get("all_ok") is not True:
        out["meets_target"] = False
    from biotopo.engine import geometry_audit, load_habits

    try:
        attach(out, [geometry_audit.holes_notice(mesh, spec)])
    except Exception as exc:                                         # a hint only
        logging.getLogger(__name__).info("Search for holes skipped: %s", exc)
    try:
        from biotopo.engine.small_patch import small_patch_notice

        attach(out, [small_patch_notice(spec, mesh)])
    except Exception as exc:                                         # a hint only
        logging.getLogger(__name__).info("Search for small patches skipped: %s", exc)
    attach(out, _check_notices(out, h, float(fem.frac.sum()) * h ** 3, max_elements, live_g if load_zones else 1.0))
    _not_seen_together(out, spec, load_zones, by_name, len(case_fs), lc_list, load_cases is not None)
    if precast_joints is None:                                       # a load on one half, a load that stays: what this check left out
        sf_all, lying = out["exact"]["sf_p98"], spread + (weights if len(weights) >= 3 else [])
        at_ = np.unique(np.concatenate(lying)) if lying else np.array([], int)
        missing = load_habits.partial_cases(fem.nxyz[at_], np.ptp(np.asarray(mesh.bounds, float), axis=0), lc_list or [], bool(separate and len(case_fs) > 1))
        down_ = -sum(float(np.minimum(r[2::3], 0.0).sum()) for r in rhs) / max(sum(float(np.abs(r).sum()) for r in rhs), 1e-300)
        stays = None if f_T is not None or e_mode != "short" else load_habits.long_load(
            mat, sf_all, target, down_, _least_ratio(bent) if bent.get("ratio") is not None else None, DEFLECTION_LIMIT, e_short, e_long)
        given = [c.model_dump(mode="json", exclude_none=True) for c in ld.load_cases]
        down_all = {n: max(-float(v.reshape(-1, 3)[:, 2].sum()), 0.0) / dyn for n, v in by_name.items()}
        from biotopo.plan_forces import listed_notice

        attach(out, [load_habits.left_out_notice(out.get("loads_left_out") or [], given, down_all, load_cases is None), listed_notice(spec, out.get("forces_left_out") or []), force_amounts.small_notice(spec, seen_, small_, load_cases is None),
                     _own_weight_notice(spec, out.get("own_weight_missing"), self_weight is None and load_cases is None, given),
                     load_habits.half_load_notice(missing, given), _push_notice(given, by_name, f_G, f_wind is not None, separate, fem.nxyz, support_zones, dyn),
                     load_habits.long_load_notice(stays, sf_all, target)])
    out["verdict"] = build_verdict(out)
    out["meets_target"] = bool(out["meets_target"] and out["verdict"]["status"] == "pass")
    if export_deformation_field:  # D10: displacement fields for the 3D view ("Oddychająca Konstrukcja")
        from biotopo.engine.coated_skeleton import sample_nodal_field

        t_df = time.perf_counter()
        verts = np.asarray(mesh.vertices, dtype=np.float64)
        df: Dict[str, Any] = {
            "case": wmax["name"], "n_vertices": int(len(verts)),
            "units": ("mm obiektu rzeczywistego przy real_scale (inaczej mm modelu); współrzędne wierzchołków w mm "
                      "modelu; mode1_disp_norm bez wymiaru (max norma węzłowa = 1)"),
            "u_static_mm": sample_nodal_field(fem, fem_solid, lo, u.reshape(-1, 3), verts).astype(np.float32),
        }
        m1 = mode1_u if mopt["n"] > 0 else None
        f1 = None
        if m1 is None:
            e_used = e_short * e_ratio
            if e_dyn is not None:
                ef1 = e_dyn / e_used
            elif abs(e_used - e_short) > 1e-9 * e_short:
                ef1 = e_short / e_used
            else:
                ef1 = 1.0
            x_t = None if coat_setup is None else coat_setup["node_mass_kg"] * 1e-3
            if f_dead is not None:
                x_t = (0.0 if x_t is None else x_t) - f_dead[2::3] / max(dyn, 1e-9) / 9.81 * 1e-3
            try:
                t_m = time.perf_counter()
                md1 = _modal_analysis(fem, fixed_dofs, rho_elem, 1, ef1, "auto", extra_node_mass_t=x_t,
                                      return_mode1=True)
                m1 = md1.pop("_mode1_u", None)
                f1 = md1["modes"][0]["f_hz"] if md1["modes"] else None
                df["modal_time_s"] = round(time.perf_counter() - t_m, 3)
            except ComputationCancelled:
                raise
            except Exception as exc:  # the static field stays valid
                df["mode1_error"] = f"Postać 1 nie policzona: {exc}"
        elif isinstance(out.get("modal"), dict) and out["modal"].get("modes"):
            f1 = out["modal"]["modes"][0]["f_hz"]
        if m1 is not None:
            mv = m1.reshape(-1, 3)
            nrm = np.linalg.norm(mv, axis=1)
            mv = mv / max(float(nrm.max()), 1e-300)
            k = int(np.argmax(np.abs(mv).ravel()))
            if mv.ravel()[k] < 0.0:
                mv = -mv
            df["mode1_disp_norm"] = sample_nodal_field(fem, fem_solid, lo, mv, verts).astype(np.float32)
        df["f1_hz"] = f1
        df["time_s"] = round(time.perf_counter() - t_df, 3)
        out["deformation_field"] = df
        out["time_s"] = round(time.perf_counter() - t0, 2)
    if nodd:
        out["warning"] = f"Siatka nie jest szczelna: pominięto {nodd} kolumn wokseli (możliwe dziury w bryle)."
    return out


@functools.wraps(_one_check)
def run_final_check(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """The check of one body. When the free memory is too small for the grid the program chose, the grid gets coarser and the report says so; a grid somebody asked for stays."""
    first = None
    for _ in range(4):
        with numba_threads(check_threads()):                          # one core stays free for the screen
            out = _one_check(*args, **kwargs)
        large = out.get("too_large")
        if large is None:
            break
        first, tight = first or large["h_mm"], large
        given = inspect.signature(_one_check).bind(*args, **kwargs).arguments
        fits = large["elements"] * max(0.15, min(0.8, (0.95 * SHARE * large["free_gb"] - 0.5) / max(large["memory_gb"] - 0.5, 0.1)))      # half a gigabyte does not depend on the grid
        args, kwargs = (), {**given, "max_elements": max(int(fits), LEAST_ELEMENTS), "wanted_h_mm": min(first, float(given.get("wanted_h_mm") or first))}
        give_back()
    if out.get("too_large") or (first is not None and out.get("error")):          # also when the coarser grid can no longer show the body
        free = (out.get("too_large") or tight)["free_gb"]
        out = {"method": "voxel_hex8_final_body", "error": f"Za mało pamięci na sprawdzenie bryły: wolne jest {free:.1f} GB. Zamknij inne programy i policz jeszcze raz.",
               "error_en": f"Not enough memory to check the body: {free:.1f} GB is free. Close other programs and calculate again."}
        out["verdict"] = build_verdict(out)
    elif first is not None:
        out["coarser_for_memory"] = {"wanted_mm": round(first, 3), "used_mm": out.get("h_mm")}
        if out["verdict"]["status"] == "incomplete":                                   # when only the grid is in doubt, the reason is the memory
            out["verdict"] = build_verdict(out)
        attach(out, [check_notice(first, float(out.get("h_mm") or first))])
    return out


ALMOST = 0.9               # of the need: from here on a round is computed on the grid of the verdict


def check_of_a_round(spec: Any, mesh: Any, max_elements: int) -> Dict[str, Any]:
    """The check of one body among several: quick on a coarser grid while the answer is plain, on the usual grid when it is close.

    So a round never says that a body meets the need when the verdict of the same body will say something else.
    """
    from biotopo.engine.first_fit import factor
    from biotopo.engine.thin_skin import thin_sheets

    if max_elements >= DEFAULT_MAX_ELEMENTS or thin_sheets(spec):
        return run_final_check(spec, mesh, max_elements=max_elements)

    def grid(most: int) -> float:                                                               # the wish stops at MAX_H_MM, the limit of elements makes a large body coarser than that
        size = auto_voxel_size(mesh, most)
        return max(float(size["h_mm"]), float(size["h_budget_mm"]))

    usual = grid(DEFAULT_MAX_ELEMENTS)
    if grid(max_elements) <= 1.02 * usual:                                                      # a small body gets the usual grid anyway
        return run_final_check(spec, mesh)
    quick = run_final_check(spec, mesh, max_elements=max_elements, wanted_h_mm=usual)
    if quick.get("error"):
        return quick
    spot, need = quick.get("spot") or {}, float(quick.get("target_safety_factor") or 2.0)
    seen = min(1.0, factor(quick))
    plain = seen < ALMOST or (spot.get("status") == "ok" and (quick.get("grid") or {}).get("ok") is not False)
    if plain and not (spot.get("status") == "unclear" and float(spot.get("grid_factor") or 0.0) >= need):
        return quick
    give_back()
    try:
        closer = run_final_check(spec, mesh)
    except MemoryError:
        return quick
    return quick if closer.get("error") else closer

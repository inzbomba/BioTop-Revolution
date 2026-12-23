"""Final-body check ("Sprawdź gotową bryłę"): linear Hex8 FEM on the voxelised FINAL mesh.

Why: the optimiser's safety factor is computed on a coarse density grid (element 2.5-15 mm) before the internal
core is carved and before thresholding/smoothing. Members thinner than ~2 elements are smeared, so the reported SF
can be several times optimistic on slender trusses, and it does not depend on `internal_core_mode` at all.
This module re-analyses the finished body (what will actually be printed) on fine voxels with the same boundary
conditions taken from the spec zones and the same material/allowable as the optimiser.

Validated against Euler-Bernoulli cantilever (tests/test_final_check.py) and against an independent harness used in
independent Hex8 reference benchmarks (cantilever preset: coarse 16.4 vs final 15.9).

Result fields (all MPa / mm / s):
  sf_p98        allowable / p98 of von Mises in voxels >= 50 % full  (same statistic as the optimiser SF)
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
                `wind+` / `wind-` = zone loads + snow + wind in / against `loads.wind_dir_deg` (D6, `wind_factor`).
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
  note          zone forces are taken as given x dynamic_factor (as before D5); the optimiser additionally scales live
                loads by gravity_g (`gravity_scales_live_load`) - with gravity_g != 1 the two can differ.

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

import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import scipy.sparse as sp

from biotopo.engine.fem import CORNERS, hex8_unit_matrices, von_mises
from biotopo.models import BionicSpec

DEFAULT_MAX_ELEMENTS = 200_000  # interactive budget (small parts: seconds; furniture: ~1-3 min, < ~3 GB); pass max_elements for finer checks
MIN_H_MM = 0.5
MAX_H_MM = 3.0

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
        else:
            raise ValueError(f"load_cases[{i}]: nieznany wzorzec '{pat}' (full, half_x-, half_x+, half_y-, side_y+, "
                             f"point(x,y,P), thermal, wind+, wind-)")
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
                    extra_node_mass_t: Optional[np.ndarray] = None, return_mode1: bool = False) -> Dict[str, Any]:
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
    K = fem._assemble(free) * float(e_factor)
    Msp = sp.diags(Md)
    if method == "auto":
        method = "eigsh" if nf <= MODAL_DIRECT_MAX_DOF else "lobpcg"
    if method == "eigsh":
        vals, vecs = spla.eigsh(K.tocsc(), k=k, M=Msp.tocsc(), sigma=0.0, which="LM")
        used = "eigsh_shift_invert"
    else:
        import pyamg

        xyz = fem.nxyz - fem.nxyz.mean(0)
        Bn = np.zeros((fem.ndof, 6))
        for d in range(3):
            Bn[d::3, d] = 1.0
        x, y, z = xyz.T
        Bn[1::3, 3], Bn[2::3, 3] = -z, y
        Bn[0::3, 4], Bn[2::3, 4] = z, -x
        Bn[0::3, 5], Bn[1::3, 5] = -y, x
        # LOBPCG's tolerance is absolute, so scale the pencil to lambda_1 ~ 1: A = K/kd, B = M*lam_est/kd, where
        # lam_est is the Rayleigh quotient of the static deflection under inertia load M*1 (close to lambda_1).
        kd = float(K.diagonal().mean()) or 1.0
        Ks = (K / kd).tocsr()
        ml = pyamg.smoothed_aggregation_solver(Ks, B=Bn[free], max_coarse=500)
        u_est = ml.solve(Md / float(Md.mean() or 1.0), tol=1e-6, accel="cg", maxiter=500)
        lam_est = float(u_est @ (K @ u_est)) / max(float(u_est @ (Md * u_est)), 1e-300)
        if not np.isfinite(lam_est) or lam_est <= 0.0:
            lam_est = kd / (float(Md.mean()) or 1.0)
        bs = lam_est / kd
        rng = np.random.default_rng(2)
        X0 = rng.standard_normal((nf, k + 4))
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # convergence is checked below on the true residual
            vals, vecs = spla.lobpcg(Ks, X0, B=sp.diags(Md * bs), M=ml.aspreconditioner(cycle="V"),
                                     largest=False, maxiter=600, tol=1e-7)
        vals = np.asarray(vals) * lam_est
        used = "lobpcg_amg"
    order = np.argsort(vals)[:k]
    vals, vecs = vals[order], vecs[:, order]
    modes, cum = [], np.zeros(3)
    worst_res = 0.0
    for j in range(len(vals)):
        lam = float(max(vals[j], 0.0))
        phi = vecs[:, j]
        Kphi = K @ phi
        lmp = lam * (Md * phi)
        worst_res = max(worst_res, float(np.linalg.norm(Kphi - lmp) / max(float(np.linalg.norm(lmp)), 1e-300)))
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
    if worst_res > 1e-3:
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
def _voxelize(mesh, h: float, origin, shape):
    """Solid voxels (centre inside mesh) by ray parity along Z columns. Returns (solid, odd_columns)."""
    nx, ny, nz = shape
    ox, oy, oz = origin
    eps = np.array([1.37e-4, 2.71e-4]) * h
    tri = np.asarray(mesh.vertices, dtype=np.float64)[np.asarray(mesh.faces)]
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    xmin = tri[:, :, 0].min(1); xmax = tri[:, :, 0].max(1)
    ymin = tri[:, :, 1].min(1); ymax = tri[:, :, 1].max(1)
    i0 = np.ceil((xmin - ox - eps[0]) / h - 0.5).astype(np.int64)
    i1 = np.floor((xmax - ox - eps[0]) / h - 0.5).astype(np.int64)
    j0 = np.ceil((ymin - oy - eps[1]) / h - 0.5).astype(np.int64)
    j1 = np.floor((ymax - oy - eps[1]) / h - 0.5).astype(np.int64)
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
    ii, jj, zhit = ii[inside], jj[inside], zhit[inside]
    valid = (ii >= 0) & (ii < nx) & (jj >= 0) & (jj < ny)
    ii, jj, zhit = ii[valid], jj[valid], zhit[valid]
    col = ii * ny + jj
    order = np.lexsort((zhit, col))
    col, zhit = col[order], zhit[order]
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


def _voxel_fraction(mesh, h, origin, shape, ss=2):
    nx, ny, nz = shape
    fine, nodd = _voxelize(mesh, h / ss, origin, (nx * ss, ny * ss, nz * ss))
    frac = fine.reshape(nx, ss, ny, ss, nz, ss).sum(axis=(1, 3, 5)) / float(ss ** 3)
    return frac.astype(np.float32), nodd


def _grid_for(bounds, h, pad=1):
    lo = np.floor(np.asarray(bounds[0]) / h) * h - pad * h
    hi = np.ceil(np.asarray(bounds[1]) / h) * h + pad * h
    shape = tuple(int(round(v)) for v in (hi - lo) / h)
    return lo, shape


def auto_voxel_size(mesh, max_elements: int = DEFAULT_MAX_ELEMENTS) -> Dict[str, float]:
    """h ≈ thinnest member / 3, clamped to [0.5, 3] mm and to the element budget."""
    from scipy.ndimage import distance_transform_edt, maximum_filter

    if mesh is None or len(getattr(mesh, "faces", ())) == 0 or mesh.bounds is None:
        return {"h_mm": MAX_H_MM, "thinnest_member_mm": float("nan"), "h_budget_mm": MAX_H_MM}
    ext = np.asarray(mesh.extents, float)
    if ext.size != 3 or float(ext.max()) <= 0.0:
        return {"h_mm": MAX_H_MM, "thinnest_member_mm": float("nan"), "h_budget_mm": MAX_H_MM}
    # probe grid fine enough to see thin skins of large parts (a 870 mm chair at /120 = 7 mm missed 3-5 mm shells)
    h0 = float(np.clip(ext.max() / 320.0, 0.5, 3.0))
    lo, shape = _grid_for(mesh.bounds, h0)
    # Prevent probe OOM on very large parts (> ~1.5 m)
    while np.prod(shape) > 120 * max_elements:
        h0 *= 1.25
        lo, shape = _grid_for(mesh.bounds, h0)
    solid, _ = _voxelize(mesh, h0, lo, shape)
    t_min = float("nan")
    if solid.any():
        edt = distance_transform_edt(solid) * h0
        ridge = (edt >= maximum_filter(edt, size=3)) & solid
        vals = 2.0 * edt[ridge]
        if vals.size:
            t_min = float(np.percentile(vals, 5))
    vol = float(abs(mesh.volume)) if mesh.is_volume else float(solid.sum()) * h0 ** 3
    h_budget = (max(vol, 1.0) / float(max_elements)) ** (1.0 / 3.0)
    h_thin = (t_min / 3.0) if np.isfinite(t_min) else MAX_H_MM
    h_thin = min(h_thin, float(ext.min()) / 16.0)  # at least ~16 voxels across the thinnest overall dimension
    h = float(np.clip(max(h_thin, h_budget), MIN_H_MM, MAX_H_MM))
    return {"h_mm": h, "thinnest_member_mm": t_min, "h_budget_mm": h_budget}


# ------------------------------------------------------------------------------------------- FEM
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
        self.ndof = 3 * self.nn
        self.frac = frac[el[:, 0], el[:, 1], el[:, 2]].astype(np.float64)
        self.edof = (3 * self.enodes[:, :, None] + np.arange(3)).reshape(-1, 24)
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
    VOXEL_MG_AUTO_THREADS_DOF = 200_000  # auto threads: 4 from ~200k free DOF, else 1

    def solve_many(self, fs, fixed_dofs, tol=1e-8, *, solver="auto", threads="auto"):
        """Solve K u = f for several load cases with one assembly/factorisation.

        Independent of compute engine (`classic` / `v2`):
          - ``solver="auto"`` (default): Voxel-MG above ~45k free DOF; direct/AMG below or on fallback.
          - ``solver="mg"``: always try Voxel-MG first (with fallback to classic CSR on error).
          - ``solver="amg"``: force classic pyamg AMG-CG path.
          - ``solver="direct"``: force SuperLU direct factorization (with fallback to AMG on error).
          - ``threads="auto"``: 4 Numba threads when ``len(free) >= 200_000``, else 1; or explicit int >= 1.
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

        n_threads = (4 if len(free) >= self.VOXEL_MG_AUTO_THREADS_DOF else 1) if n_threads_auto else n_threads_val
        try_mg = solver_req == "mg" or (solver_req == "auto" and len(free) > self.VOXEL_MG_MIN_FREE)
        if try_mg:
            from biotopo.engine.voxel_mg_solver import VoxelMGError, solve_voxel_mg

            prev_numba_threads = None
            numba_mod = None
            use_parallel = n_threads > 1
            try:
                if use_parallel:
                    try:
                        import numba as _numba

                        numba_mod = _numba
                        prev_numba_threads = int(_numba.get_num_threads())
                        max_t = int(getattr(_numba, "config", None).NUMBA_NUM_THREADS)
                        _numba.set_num_threads(max(1, min(n_threads, max_t)))
                    except Exception:
                        numba_mod = None
                        prev_numba_threads = None
                        use_parallel = False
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
                    parallel=use_parallel,
                )
                self.v2_info = {k: v for k, v in info.items() if k != "levels"}
                return us, info["solver"], float(info["rel_residual"])
            except (VoxelMGError, MemoryError) as exc:
                reason = f"{type(exc).__name__}: {exc}"
                self.solver_fallback_reason = reason
                self.v2_fallback_reason = reason
            finally:
                if numba_mod is not None and prev_numba_threads is not None:
                    try:
                        numba_mod.set_num_threads(prev_numba_threads)
                    except Exception:
                        pass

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

    def stresses(self, u):
        eps = u[self.edof] @ self.B0.T / self.h
        return self.E_elem[:, None] * (eps @ self.D.T)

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


def _zone_nodes(fem, zone, margin):
    from biotopo.engine.topo_solver import zone_sdf

    X, Y, Z = fem.nxyz[:, 0], fem.nxyz[:, 1], fem.nxyz[:, 2]
    return np.flatnonzero(zone_sdf(X, Y, Z, zone) <= margin)


def _near_mask(fem, nodes, rad):
    from scipy.spatial import cKDTree

    if len(nodes) == 0:
        return np.zeros(fem.nel, bool)
    d, _ = cKDTree(fem.nxyz[np.unique(nodes)]).query(fem.exyz, k=1)
    return d <= rad


# ------------------------------------------------------------------------------------------- public API
def _largest_component(frac):
    """Return (main_mask, loose_parts_count, loose_volume_pct), or (None, 0, 0.0) if empty."""
    from scipy.ndimage import generate_binary_structure, label

    solid = frac >= 0.125
    lab, ncomp = label(solid, structure=generate_binary_structure(3, 2))
    if ncomp == 0:
        return None, 0, 0.0
    sizes = np.bincount(lab.ravel())
    sizes[0] = 0
    main = lab == int(sizes.argmax())
    small = int(((sizes > 0) & (np.arange(len(sizes)) != int(sizes.argmax()))).sum())
    loose_pct = round(100.0 * (1.0 - main.sum() / max(solid.sum(), 1)), 2)
    return main, small, loose_pct



_AXES = "xyz"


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


def _d15_reports(out, fem, fixed_dofs, names, us, t_factors, case_stress, cases, core, pool, allow_elem,
                 ortho_cfg, ortho_info, n_buckling: int, fat_cfg, is_core_elem, has_coating: bool,
                 target: float, b_target: Tuple[float, str] = (2.0, "max(target_safety_factor, 2.0)"),
                 f_target: Optional[Tuple[float, str]] = None) -> None:
    """D15 opt-in reports (`orthotropic`, `buckling`, `fatigue`) on the solved static cases (in place on `out`)."""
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
            tw = om.compute_tsai_wu_index(case_stress(u, tf), ortho_cfg.axis, ortho_info["_strengths"],
                                          f_star=ortho_cfg.f_star, mask=mask,
                                          delamination_threshold=1.0 / max(target, 1e-9))
            ids = np.flatnonzero(pm)
            i_max = int(ids[int(np.argmax(tw["fi"][ids]))])
            rows.append(dict(name=name, p98=tw["tsai_wu_p98"], max_excl=float(tw["fi"][i_max]), idx=i_max,
                             d98=tw["delamination_fi_p98"], risk=tw["delamination_risk_pct"],
                             gov=tw["delamination_governs_pct"]))
        r98 = max(rows, key=lambda r: r["p98"])
        rmx = max(rows, key=lambda r: r["max_excl"])
        sf98_raw = 1.0 / max(r98["p98"], 1e-9)       # decisions on unrounded values, rounding only for the report
        sfmx_raw = 1.0 / max(rmx["max_excl"], 1e-9)
        sf98, sfmx = round(min(99.0, sf98_raw), 2), round(min(99.0, sfmx_raw), 2)
        rep = {k: v for k, v in ortho_info.items() if not k.startswith("_")}
        rep.update(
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
    if n_buckling > 0:
        bt, bt_src = float(b_target[0]), str(b_target[1])
        t1 = time.perf_counter()
        try:
            fixed = np.zeros(fem.ndof, bool)
            fixed[np.asarray(fixed_dofs, dtype=np.int64)] = True
            free = np.flatnonzero(~fixed)
            K = fem._assemble(free)
            direct = len(free) <= om.BUCKLING_DIRECT_MAX_DOF
            K_solve = near_null = None
            rows = []
            for i in range(len(names)):  # every case: compression of a slender member may sit in any of them
                s_i = case_stress(us[i], t_factors[i])
                comp = om.has_compression(s_i)
                try:
                    if comp and K_solve is None and near_null is None:
                        if direct:
                            import scipy.sparse.linalg as spla

                            K_solve = spla.splu(K.tocsc()).solve
                        else:
                            near_null = om.rigid_body_modes(fem.nxyz)[free]
                    KG = (om.assemble_geometric_stiffness(fem.enodes, s_i, fem.h, fem.nn, frac=fem.frac)[free][:, free]
                          if comp else sp.csr_matrix((len(free), len(free))))
                    r = om.solve_linear_buckling(K, KG, k=n_buckling, K_solve=K_solve, near_null=near_null,
                                                 method="auto" if direct else "lobpcg", compressive=comp,
                                                 check_shift=bt if direct else None)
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
            if not direct:
                rep["note"] += "; model > 45k DOF: LOBPCG bez certyfikatu Sturma"
            if has_coating:
                rep["not_modelled"] = ["naprężenia membranowe powłoki (D10) w K_G"]
            out["buckling"] = rep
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
            gd = om.compute_goodman_safety_factor(om.signed_von_mises(case_stress(u, tf)[f_mask]), su_arr[f_mask],
                                                  fat_cfg["n_cycles"], fat_cfg["r_ratio"], fat_cfg["basquin_b"],
                                                  endurance_mpa=se_fix)
            use_m = np.asarray(gd["usage"], dtype=np.float64)
            ids_local = np.flatnonzero(pool_in_mask)
            i_local = int(ids_local[int(np.argmax(use_m[ids_local]))])
            i_max = int(mask_ids[i_local])
            rows.append(dict(name=name, u98=float(np.percentile(use_m, 98)), umax=float(use_m[i_local]), idx=i_max))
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


def run_final_check(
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
) -> Dict[str, Any]:
    """Analyse the finished body `mesh` (trimesh.Trimesh or path) with BCs from `spec` zones.

    D6: support zones (`anchor`, `ground_contact`) constrain only the axes of `fixed_dofs` (None = 'xyz'); a support
    set that leaves a rigid-body motion free returns an error naming the motion. `climate_loads` (None = auto: on when
    `loads.snow_kpa` / `loads.wind_kpa` > 0, not in the model-size mode) applies snow (top face of every column,
    projected area) and wind (windward face, both directions, cases `wiatr+` / `wiatr-`) as surface loads of the real
    object. `e_mode` = 'short' (E_mpa, default) | 'dyn' (Material.E_dyn_mpa) | 'long' (Material.E_long_mpa) selects the
    Young's modulus of the static analysis; modal frequencies use E_dyn_mpa when it is set and `modal.e_factor` is
    not given. With E_dyn_mpa / E_long_mpa = None and the default arguments the result equals the pre-D6 check.

    D5: `real_scale` (None = auto: on when `spec.loads.model_scale` > 1) analyses the model as the real object;
    `self_weight` (None = auto: on with real scale and `loads.include_self_weight`) adds the self weight to every
    case. Both None at model_scale == 1 -> identical result to the pre-D5 check.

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
    """
    import trimesh

    from biotopo.formwork_materials import _resolve_core_fill_material_props, get_effective_structural_material
    from biotopo.materials import get_material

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
    n_buckling = 0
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
            fat_cfg = _om.parse_fatigue_option(fatigue_cycles)
            b_factor = _om.parse_target_factor(buckling_target_factor, "buckling_target_factor")
            f_factor = _om.parse_target_factor(fatigue_target_factor, "fatigue_target_factor")
        except (ValueError, TypeError) as exc:
            opt_err = str(exc)
    e_mode = str(e_mode or "short").strip().lower()
    if e_mode not in ("short", "dyn", "long"):
        opt_err = f"e_mode: nieznany tryb '{e_mode}' (short, dyn, long)"
    use_scale = bool(real_scale is not False and s_spec > 1.0 + 1e-9 and np.isfinite(s_spec))
    scale = s_spec if use_scale else 1.0
    g_mult = float(getattr(ld, "gravity_g", 1.0) or 0.0)
    swf = float(getattr(ld, "self_weight_factor", 1.0) if getattr(ld, "self_weight_factor", None) is not None else 1.0)
    if self_weight is None:
        sw_on = use_scale and bool(getattr(ld, "include_self_weight", True))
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
    # Loads: zone forces x dynamic_factor (as in the optimiser). Distributed load types are not modelled here yet —
    # they are listed in `not_modelled` and then the target is never reported as met.
    dyn = float(getattr(ld, "dynamic_factor", 1.0) or 1.0)
    not_modelled = []
    sw_pending = None
    if (not sw_on and bool(getattr(ld, "include_self_weight", True))
            and float(getattr(ld, "gravity_g", 1.0) or 0.0) > 0.0):
        if isinstance(rho_elem, np.ndarray):
            sw_n = float((fem.frac * rho_elem).sum()) * (h ** 3) * 1e-9 * 9.81 * float(ld.gravity_g)
        else:
            vol_mm3 = float(abs(mesh.volume)) if getattr(mesh, "is_volume", False) else float(fem.frac.sum()) * (h ** 3)
            sw_n = vol_mm3 * 1e-9 * float(rho_elem) * 9.81 * float(ld.gravity_g)
        sw_n *= float(getattr(ld, "self_weight_factor", 1.0) or 1.0) * float(getattr(ld, "model_scale", 1.0) or 1.0) ** 3
        zone_n = sum(float(np.linalg.norm(z.force_vector)) for z in spec.zones if z.role == "load") * dyn
        sw_pending = (len(not_modelled), sw_n, zone_n)     # decided after snow / wind are known (D6)
    if float(getattr(ld, "snow_kpa", 0.0) or 0.0) > 1e-3 and not climate_on:
        not_modelled.append("śnieg")
    if float(getattr(ld, "wind_kpa", 0.0) or 0.0) > 1e-3 and not climate_on:
        not_modelled.append("wiatr")
    if getattr(ld, "live_load_mass_kg", None) and not any(z.role == "load" for z in spec.zones):
        not_modelled.append("obciążenie użytkowe (live_load_mass_kg)")
    if getattr(ld, "primary_load_mode", "auto") not in ("auto", None):
        not_modelled.append(f"primary_load_mode={ld.primary_load_mode}")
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
    sup_dofs: List[np.ndarray] = []
    sup_info: List[Dict[str, Any]] = []
    for z in spec.zones:
        if z.role not in ("anchor", "ground_contact"):
            continue
        zn = _zone_nodes(fem, z, margin)
        fixed.append(zn)
        axes = str(getattr(z, "fixed_dofs", None) or "xyz")
        sup_dofs.append(np.concatenate([3 * zn + _AXES.index(a) for a in axes]) if len(zn) else np.array([], np.int64))
        sup_info.append({"zone": z.name, "dofs": axes, "nodes": int(len(zn))})
    fixed_nodes = np.unique(np.concatenate(fixed)) if fixed else np.array([], int)
    if any(i["dofs"] != "xyz" for i in sup_info):
        out["support_dofs"] = sup_info
    separate = getattr(ld, "load_combination", "simultaneous") == "separate"
    case_fs, case_names = [], []
    f = np.zeros(fem.ndof)
    loads, load_nodes, missed = [], [], []
    for z in spec.zones:
        if z.role != "load":
            continue
        F = np.asarray(z.force_vector, float) * dyn
        if float(np.linalg.norm(F)) < 1e-9:
            continue
        n = _zone_nodes(fem, z, margin)
        loads.append({"name": z.name, "nodes": int(len(n)), "force_n": F.round(2).tolist()})
        if len(n) == 0:
            missed.append(z.name)
            continue
        w = np.full(len(n), 1.0 / len(n))
        fz = np.zeros(fem.ndof)
        for d in range(3):
            if F[d] != 0.0:
                np.add.at(fz, 3 * n + d, w * F[d])
        f += fz
        case_fs.append(fz)
        case_names.append(z.name)
        load_nodes.append(n)
    plate_strokes = [
        st for st in getattr(spec, "strokes", ())
        if getattr(st, "kind", None) == "plate" and float(getattr(st, "surface_pressure_kpa", 0.0) or 0.0) > 0.0
    ]
    if plate_strokes:
        from scipy.spatial import cKDTree

        ix_el, iy_el, iz_el = fem.el[:, 0], fem.el[:, 1], fem.el[:, 2]
        nz_grid = fem_solid.shape[2]
        at_top_bound = iz_el == (nz_grid - 1)
        top_exposed = at_top_bound.copy()
        not_bound = ~at_top_bound
        top_exposed[not_bound] = ~fem_solid[ix_el[not_bound], iy_el[not_bound], iz_el[not_bound] + 1]
        top_elems = np.flatnonzero(top_exposed)
        all_top_nodes = np.unique(fem.enodes[top_elems, 4:].ravel()) if len(top_elems) > 0 else np.array([], int)

        for idx_st, st in enumerate(plate_strokes):
            p_kpa = float(getattr(st, "surface_pressure_kpa", 0.0) or 0.0)
            st_name = str(getattr(st, "name", "") or f"plate_{idx_st}")
            pts = np.asarray(getattr(st, "points", ()), dtype=np.float64)
            if pts.ndim != 2 or len(pts) == 0 or len(all_top_nodes) == 0:
                loads.append({"name": st_name, "nodes": 0, "force_n": [0.0, 0.0, 0.0]})
                missed.append(st_name)
                continue
            if len(pts) >= 2:
                sampled = [pts[0]]
                step = max(h * 0.5, 1.0)
                for p0, p1 in zip(pts[:-1], pts[1:]):
                    seg_len = float(np.linalg.norm(p1 - p0))
                    n_sub = max(2, int(np.ceil(seg_len / step)))
                    for t_val in np.linspace(0.0, 1.0, n_sub + 1)[1:]:
                        sampled.append(p0 + t_val * (p1 - p0))
                poly_pts = np.asarray(sampled, dtype=np.float64)
            else:
                poly_pts = pts
            rad_p = max(
                h * 1.5,
                float(getattr(st, "radius_start", 5.0)) * float(getattr(st, "flatten_y", 1.0)),
            )
            tree_p = cKDTree(poly_pts)
            d_nodes, _ = tree_p.query(fem.nxyz[all_top_nodes], k=1)
            n = all_top_nodes[d_nodes <= rad_p]
            if len(n) == 0:
                loads.append({"name": st_name, "nodes": 0, "force_n": [0.0, 0.0, 0.0]})
                missed.append(st_name)
                continue
            d_elems, _ = tree_p.query(fem.exyz[top_elems], k=1)
            n_top_faces = int((d_elems <= rad_p).sum())
            area_mm2 = float(n_top_faces if n_top_faces > 0 else len(n)) * (h ** 2) * scale ** 2  # real area
            F = np.array([0.0, 0.0, -(area_mm2 * p_kpa * 1e-3) * dyn], dtype=float)
            loads.append({"name": st_name, "nodes": int(len(n)), "force_n": F.round(2).tolist()})
            w = np.full(len(n), 1.0 / len(n))
            fp = np.zeros(fem.ndof)
            np.add.at(fp, 3 * n + 2, w * F[2])
            f += fp
            case_fs.append(fp)
            case_names.append(st_name)
            load_nodes.append(n)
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
                f += f_snow
                case_fs.append(f_snow)
                case_names.append("snieg")
        if wind_kpa > 1e-3:
            f_wind, w_info = _wind_loads(fem, fem_solid.shape, wind_kpa, float(getattr(ld, "wind_dir_deg", 0.0) or 0.0), dyn)
            climate["wind"] = w_info
        if climate:
            out["climate"] = climate
    if sw_pending is not None:
        sw_pos, sw_val, sw_zone_n = sw_pending
        clim_n = 0.0
        if f_snow is not None:
            clim_n += float(np.abs(f_snow[2::3]).sum())
        if f_wind is not None:
            clim_n += max(float(np.hypot(f_wind[t][0::3].sum(), f_wind[t][1::3].sum())) for t in "+-")
        if sw_val > 0.02 * max(sw_zone_n + clim_n, 1e-9):
            not_modelled.insert(sw_pos, f"ciężar własny (~{sw_val:.0f} N)" if sw_val >= 0.5 else f"ciężar własny (~{sw_val:.2g} N)")
    out.update(loads=loads, supports_nodes=int(len(fixed_nodes)), load_path_ok=bool(len(fixed_nodes) > 0 and not missed),
               load_zones_missed=missed)
    # ---- D5: self weight as a permanent body force (opt-in at scale 1, default with real scale)
    f_G: Optional[np.ndarray] = None
    if sw_on:
        gdir = np.asarray(getattr(ld, "gravity_dir", (0.0, 0.0, -1.0)) or (0.0, 0.0, -1.0), dtype=np.float64)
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
            "source": "argument self_weight" if self_weight is not None else "auto (real_scale + include_self_weight)",
        }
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
    if lc_list:
        from scipy.spatial import cKDTree

        cx, cy = (np.asarray(mesh.bounds[0], float) + np.asarray(mesh.bounds[1], float))[:2] / 2.0
        NX, NY = fem.nxyz[:, 0], fem.nxyz[:, 1]
        top_el = top_nd = None
        if f_wind is not None and not any(str(c["kind"]).startswith("wind") for c in lc_list):
            for tag in ("+", "-"):  # as in the optimiser: wind acts in both directions together with the other loads
                lc_list.append({"name": f"wiatr{tag}", "factor": 1.0, "temperature_factor": None, "split_mm": None,
                                "radius_mm": 0.0, "self_weight": None, "wind_factor": 1.0, "kind": f"wind{tag}",
                                "pattern": f"wind{tag}", "auto": True})
        for c in lc_list:
            kind = c["kind"]
            vec = np.zeros(fem.ndof)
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
                else:
                    keep = np.ones(fem.nn, bool)
                vec = f * np.repeat(keep, 3)
                if kind in ("wind+", "wind-"):
                    if f_wind is None:
                        info["warning"] = "brak wiatru: loads.wind_kpa = 0 albo climate_loads=False — przypadek bez wiatru"
                    else:
                        vec = vec + c["wind_factor"] * f_wind[kind[-1]]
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
                    info["self_weight_force_n"] = [round(float(v), 2) for v in (gf * f_G).reshape(-1, 3).sum(0)]
                    info["empty"] = False
                    if info.get("warning") == "układ nie przykłada żadnego obciążenia":
                        info.pop("warning")
            elif c["self_weight"]:
                info["self_weight_note"] = "ciężar własny wyłączony w tym sprawdzeniu — współczynnik pominięty"
            vtot = vec + tf * f_T if tf else vec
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
    if len(fixed_nodes) == 0 or (not load_nodes and f_T is None and f_G is None and f_snow is None
                                 and f_wind is None and not lc_list):
        out.update(error="Brak podpór albo żadna strefa obciążenia nie dotyka głównej bryły.",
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
            rhs, names = (list(case_fs) + [f_wind["+"], f_wind["-"]], list(case_names) + ["wiatr+", "wiatr-"])
        else:
            rhs, names = [f + f_wind["+"], f + f_wind["-"]], ["wiatr+", "wiatr-"]
    t_factors = [0.0] * len(rhs)
    if not load_nodes and f_snow is None and f_wind is None and (f_T is not None or f_G is not None):  # temperature and/or self weight only
        rhs, names = [np.zeros(fem.ndof)], ["temperature" if f_G is None else ("self_weight" if f_T is None
                                                                                else "self_weight+temperature")]
    if f_T is not None:
        rhs = [r + f_T for r in rhs]
        t_factors = [1.0] * len(rhs)
    if f_G is not None:  # permanent action: present in every case
        rhs = [r + f_G for r in rhs]
    if lc_list:
        rhs, names, t_factors = lc_vecs, [c["name"] for c in lc_list], lc_tf
    us, solver_used, resid = fem.solve_many(
        rhs, fixed_dofs, solver=fc_solver_req, threads=fc_threads_req
    )
    if engine_requested == "v2" and str(solver_used).startswith("voxel_mg"):
        engine_used = "v2"
    core = fem.frac >= 0.5
    if not core.any():
        core = np.ones(fem.nel, bool)
    excl = _near_mask(fem, np.concatenate([fixed_nodes] + [np.asarray(n, int) for n in load_nodes]),
                      max(2.0 * h, 3.0 / scale))  # 3 mm of the real object (model coordinates here)

    def _case_stress(u, tf):
        s = fem.stresses(u)
        return s - tf * sig0 if (sig0 is not None and tf) else s

    inner = core & ~excl
    pool = inner if inner.any() else core
    cases = []
    for name, u, tf in zip(names, us, t_factors):
        vm_c = von_mises(_case_stress(u, tf))
        util_c = vm_c / allow_elem
        idx_c = np.flatnonzero(pool)[int(np.argmax(util_c[pool]))]
        cases.append(dict(
            name=name,
            p98=float(np.percentile(vm_c[core], 98)),
            p999=float(np.percentile(vm_c[core], 99.9)),
            vmax=float(vm_c[idx_c]),
            util_p98=float(np.percentile(util_c[core], 98)),
            util_p999=float(np.percentile(util_c[core], 99.9)),
            util_vmax=float(util_c[idx_c]),
            idx=int(idx_c),
            umax=float(np.abs(u).reshape(-1, 3).max()),
            p50=float(np.percentile(vm_c[core], 50)),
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
    elif len(cases) > 1:
        out["load_cases"] = [
            {"name": c["name"], "sf_p98": round(min(99.0, 1.0 / max(c["util_p98"], 1e-9)), 2),
             "sf_max_excl": round(min(99.0, 1.0 / max(c["util_vmax"], 1e-9)), 2)} for c in cases
        ]
        out["governing_case"] = wmax["name"]
    out.update(
        vm_p98_mpa=round(p98, 3), vm_p999_mpa=round(p999, 3), vm_max_excl_mpa=round(vmax, 3),
        sf_p98=round(min(99.0, 1.0 / max(util_p98, 1e-9)), 2),
        sf_p999=round(min(99.0, 1.0 / max(util_p999, 1e-9)), 2),
        sf_max_excl=round(min(99.0, 1.0 / max(util_vmax, 1e-9)), 2),
        hotspot_mm=[round(float(v), 1) for v in fem.exyz[idx]],
        max_displacement_mm=round(max(c["umax"] for c in cases), 4),
        voxel_mass_g=round(float((fem.frac * rho_elem).sum()) * h ** 3 * 1e-6, 1),  # model (printed part) mass
        solver=solver_used, rel_residual=float(f"{resid:.2e}"),
        final_check_solver_used=solver_used,
        final_check_solver_fallback_reason=getattr(fem, "solver_fallback_reason", None),
        engine_requested=engine_requested,
        engine_used=engine_used,
        time_s=round(time.perf_counter() - t0, 2),
    )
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
        _d15_reports(out, fem, fixed_dofs, names, us, t_factors, _case_stress, cases, core, pool, allow_elem,
                     ortho_cfg, ortho_info, n_buckling, fat_cfg, is_core_elem, coat_setup is not None,
                     _t_sf, _om2.resolve_buckling_target(spec, _t_sf, b_factor),
                     (f_factor, "argument fatigue_target_factor") if f_factor is not None
                     else (_t_sf, "target_safety_factor"))
        out["time_s"] = round(time.perf_counter() - t0, 2)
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
            valid_bone = fem.frac >= 0.5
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
            half_band = max(h_real_m * 0.65, 1e-3)
            dx_slice = max(half_band * 2.0, h_real_m)
            for s_idx, x_s in enumerate(seams_x, start=1):
                smask = valid_bone & (np.abs(exyz_m[:, 0] - x_s) <= half_band)
                pad_mask |= np.abs(exyz_m[:, 0] - x_s) <= h_real_m * 0.55
                idx_s = np.flatnonzero(smask)
                if len(idx_s) == 0:
                    pj_warnings.append(f"Szew {s_idx} (x={x_s:+.2f} m): brak danych pola naprężeń.")
                    seam_rows.append({
                        "seam_id": s_idx, "x_m": round(x_s, 3), "e3_coverage_pct": 0.0,
                        "compressed_in_sls": False, "ok": False, "warning": "no_field_data",
                    })
                    continue
                dA = fem.frac[idx_s] * (h_real_m ** 3) / dx_slice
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
                min_sig = 1e9
                max_v_util = 0.0
                max_b_util = 0.0
                max_rot_mrad = 0.0
                for s_c in s_env_list:
                    s_sec = s_c[idx_s]
                    sc = -s_sec[:, 0]
                    N_kn = float(np.sum(sc * dA) * 1000.0) + N_p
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
                    "A_m2": round(A_m2, 3),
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
    if mopt["n"] > 0:
        extra_t = None
        lmf = float(mopt.get("load_mass_factor", 0.0) or 0.0)
        if lmf > 0.0:
            fz = -f[2::3] / max(dyn, 1e-9)            # static vertical (downward) live/plate load per node [N]
            extra_t = np.clip(fz, 0.0, None) * lmf / 9.81 * 1e-3  # kg -> t
        if coat_setup is not None:  # D10: coating mass (non-structural for the voxel body)
            extra_t = (0.0 if extra_t is None else extra_t) + coat_setup["node_mass_kg"] * 1e-3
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
        try:
            out["modal"] = _modal_analysis(fem, fixed_dofs, rho_elem, mopt["n"], ef_modal, mopt["method"],
                                           extra_node_mass_t=extra_t, return_mode1=bool(export_deformation_field))
            mode1_u = out["modal"].pop("_mode1_u", None)
            if e_src and "error" not in out["modal"]:
                out["modal"]["e_source"] = e_src
                out["modal"]["E_modal_mpa"] = round(e_modal_mpa, 3)
            if lmf > 0.0 and "error" not in out["modal"]:
                out["modal"]["load_mass_factor"] = lmf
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
        strength_ok = bool(out["sf_p98"] >= target and out["sf_max_excl"] >= 1.0)
        if n_buckling > 0 or fat_cfg is not None:   # key only with D15 options (default report unchanged)
            out["strength_criterion"] = "von_mises"
    out["meets_target"] = bool(strength_ok and out["load_path_ok"] and not out.get("not_modelled"))
    if "coating" in out:  # D10: the coating must hold too
        cr = out["coating"]
        out["meets_target"] = bool(out["meets_target"] and cr["sf_coating"] >= 1.0 and cr["delamination_ok"]
                                   and (cr["wrinkling_sf"] is None or cr["wrinkling_sf"] >= 1.0))
    for key in ("buckling", "fatigue"):  # D15: opt-in checks must hold too (fatigue only with fatigue_cycles > 0)
        if isinstance(out.get(key), dict) and out[key].get("ok") is not True:  # inconclusive does not pass
            out["meets_target"] = False
    if isinstance(out.get("precast_joints"), dict) and out["precast_joints"].get("all_ok") is not True:
        out["meets_target"] = False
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
            try:
                t_m = time.perf_counter()
                md1 = _modal_analysis(fem, fixed_dofs, rho_elem, 1, ef1, "auto", extra_node_mass_t=x_t,
                                      return_mode1=True)
                m1 = md1.pop("_mode1_u", None)
                f1 = md1["modes"][0]["f_hz"] if md1["modes"] else None
                df["modal_time_s"] = round(time.perf_counter() - t_m, 3)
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

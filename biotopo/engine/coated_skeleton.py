"""Coated-Skeleton Fab: audits and modifiers for skeletons that get a coating after printing.

Three processes, one module (units: mm, MPa = N/mm^2, N, s, kg/m^3, like `final_check`):

  electroplating  primary current distribution (Laplace, cut-cell Dirichlet after Gibou 2002) -> relative deposit
                  thickness `coating_thickness_ratio` = |dphi/dn| / <|dphi/dn|>_A in [0, 2]; convex node radius audit
                  R_min >= 1.5 mm (quadric fit on the mesh) and `round_sharp_nodes`; H2 gas traps for the hanging
                  axis (`hang_dir`); optional cathode ear.
  dip_coating     capillary bridging threshold d_bridge = 2 sqrt(gamma / (rho g)); window throats from the void EDT;
                  monotonic drain audit (morphological reconstruction = priority flood, finds U syphons that simple
                  percolation lets through); sub-modes `dip_strut_coat` (windows must stay open) and
                  `dip_membrane_bridge` (dragonfly wing: every throat between two free regions gets a meniscus
                  membrane, `membrane_mesh` / `membrane_face_mask`).
  spray_skin      line-of-sight visibility of a far nozzle (Fibonacci sphere, incidence <= 55 deg, sphere tracing on
                  the grid SDF; no Embree / rtree needed) -> `spray_visibility_ratio` in [0, 1], `geodesic_backing`.

`final_check.run_final_check(coating=...)` uses `coating_fem_setup` / `coating_fem_report` from here: the coating is an
embedded membrane (plane stress in the true tangent plane, stiffness through the Hex8 shape functions of the element
that contains the surface point), not a Voigt mix in the skin voxels.

"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

G_ACC = 9.81
MAX_CELLS_DEFAULT = 128 ** 3

# Audit values, not certificates (spec D10 section 5.1). Replaced by materials.COATING_MATERIALS when it exists.
COATING_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "cu_acid_electroplated": dict(name="Miedź galwaniczna (kwaśna)", process="electroplating", E_mpa=110_000.0,
                                  nu=0.34, density_kg_m3=8920.0, allowable_mpa=200.0, adhesion_mpa=5.0,
                                  residual_stress_mpa=0.0, alpha_per_k=1.7e-5, t_nom_mm=0.05),
    "ni_watts_electroplated": dict(name="Nikiel galwaniczny (Watts)", process="electroplating", E_mpa=200_000.0,
                                   nu=0.31, density_kg_m3=8900.0, allowable_mpa=300.0, adhesion_mpa=5.0,
                                   residual_stress_mpa=125.0, alpha_per_k=1.3e-5, t_nom_mm=0.05),
    "cr_hard_electroplated": dict(name="Chrom twardy", process="electroplating", E_mpa=250_000.0, nu=0.21,
                                  density_kg_m3=7190.0, allowable_mpa=100.0, adhesion_mpa=5.0,
                                  residual_stress_mpa=0.0, alpha_per_k=6.2e-6, t_nom_mm=0.02),
    "polyurea_spray": dict(name="Polimocznik natryskowy", process="spray_skin", E_mpa=300.0, nu=0.45,
                           density_kg_m3=1080.0, allowable_mpa=10.0, adhesion_mpa=5.0, residual_stress_mpa=0.0,
                           alpha_per_k=1.5e-4, t_nom_mm=2.0),
    "zn_arc_spray": dict(name="Cynk natryskiwany łukowo", process="spray_skin", E_mpa=40_000.0, nu=0.25,
                         density_kg_m3=6500.0, allowable_mpa=20.0, adhesion_mpa=5.0, residual_stress_mpa=0.0,
                         alpha_per_k=2.9e-5, t_nom_mm=0.2),
    "epoxy_2k_dip": dict(name="Żywica epoksydowa 2K (kąpiel)", process="dip_coating", E_mpa=3000.0, nu=0.35,
                         density_kg_m3=1150.0, allowable_mpa=30.0, adhesion_mpa=10.0, residual_stress_mpa=0.0,
                         alpha_per_k=6.0e-5, t_nom_mm=0.2),
}

# Bath presets for the capillary bridge (spec D10 section 1b): surface tension [N/m], density [kg/m^3], viscosity [Pa s]
BATH_DEFAULTS: Dict[str, Dict[str, float]] = {
    "water": dict(surface_tension_n_m=0.072, liquid_density_kg_m3=1000.0, viscosity_pa_s=0.001),
    "ceramic_slip": dict(surface_tension_n_m=0.055, liquid_density_kg_m3=1750.0, viscosity_pa_s=0.5),
    "epoxy_2k": dict(surface_tension_n_m=0.043, liquid_density_kg_m3=1150.0, viscosity_pa_s=1.0),
    "pu_2k": dict(surface_tension_n_m=0.035, liquid_density_kg_m3=1100.0, viscosity_pa_s=0.8),
    "sol_gel_ethanol": dict(surface_tension_n_m=0.028, liquid_density_kg_m3=900.0, viscosity_pa_s=0.003),
    "sol_gel_water": dict(surface_tension_n_m=0.060, liquid_density_kg_m3=1100.0, viscosity_pa_s=0.005),
}

_MAT_KEYS = ("E_mpa", "nu", "density_kg_m3", "allowable_mpa", "adhesion_mpa", "residual_stress_mpa", "alpha_per_k")


def resolve_coating_material(spec_or_id: Union[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Coating material: dict (own values, optional `id` / `material_id` as base) > materials.COATING_MATERIALS
    (if Antigravity adds it) > COATING_DEFAULTS. Raises ValueError for an unknown id or non-physical values."""
    base: Dict[str, Any] = {}
    src = "defaults"
    over: Dict[str, Any] = {}
    if isinstance(spec_or_id, str):
        mid = spec_or_id
    elif isinstance(spec_or_id, dict):
        over = dict(spec_or_id)
        mid = over.get("material_id") or over.get("id") or over.get("material")
    else:
        raise ValueError("coating material: podaj id albo słownik z E_mpa, nu, allowable_mpa")
    if mid is not None and not isinstance(mid, str):
        mid = str(mid)
    if mid:
        key = mid.strip().lower()
        found = None
        try:  # future contract (D10.md section "Kontrakty"); absent today
            from biotopo import materials as _materials

            table = getattr(_materials, "COATING_MATERIALS", None)
            if table and key in table:
                m = table[key]
                found = m.model_dump() if hasattr(m, "model_dump") else dict(m if isinstance(m, dict) else vars(m))
                src = "materials.COATING_MATERIALS"
        except Exception:  # pragma: no cover - import problems must not break the audit
            found = None
        if found is None and key in COATING_DEFAULTS:
            found = dict(COATING_DEFAULTS[key])
            src = "coated_skeleton.COATING_DEFAULTS"
        if found is None and not all(k in over for k in ("E_mpa", "nu", "allowable_mpa")):
            raise ValueError(f"coating: nieznany materiał powłoki '{mid}' (znane: {', '.join(sorted(COATING_DEFAULTS))})")
        base = found or {}
        base["id"] = key
    else:
        src = "argument"
    out = dict(base)
    for k, v in over.items():
        if k in _MAT_KEYS or k in ("process", "name", "t_nom_mm"):
            out[k] = v
    if over and any(k in over for k in _MAT_KEYS):
        src = src + "+argument" if base else "argument"
    for k in ("E_mpa", "nu", "allowable_mpa"):
        if k not in out:
            raise ValueError(f"coating: brak pola {k}")
    out.setdefault("density_kg_m3", 0.0)
    out.setdefault("adhesion_mpa", float("inf"))
    out.setdefault("residual_stress_mpa", 0.0)
    out.setdefault("alpha_per_k", 0.0)
    for k in _MAT_KEYS:
        try:
            out[k] = float(out[k])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"coating: {k} musi być liczbą (podano {out[k]!r})") from exc
    if not (np.isfinite(out["E_mpa"]) and out["E_mpa"] > 0.0):
        raise ValueError(f"coating: E_mpa musi być > 0 (podano {out['E_mpa']})")
    if not (-1.0 < out["nu"] < 0.5):
        raise ValueError(f"coating: nu musi być w (-1, 0.5) (podano {out['nu']})")
    if not (out["allowable_mpa"] > 0.0):
        raise ValueError(f"coating: allowable_mpa musi być > 0 (podano {out['allowable_mpa']})")
    if out["density_kg_m3"] < 0.0 or not (out["adhesion_mpa"] > 0.0):
        raise ValueError("coating: density_kg_m3 >= 0 i adhesion_mpa > 0")
    out["source"] = src
    return out


# ------------------------------------------------------------------------------------------- closed forms
def capillary_bridge_diameter_mm(gamma_n_m: float, rho_kg_m3: float, g: float = G_ACC) -> float:
    """d_bridge = 2 * lambda_c = 2 sqrt(gamma / (rho g)) [mm] (Bond number rho g d^2 / gamma = 4)."""
    gamma, rho = float(gamma_n_m), float(rho_kg_m3)
    if gamma <= 0.0 or rho <= 0.0 or g <= 0.0:
        raise ValueError("gamma, rho i g muszą być > 0")
    return 2.0 * float(np.sqrt(gamma / (rho * g))) * 1000.0


def bath_bridge_diameter_mm(bath: Union[str, Dict[str, float]]) -> float:
    b = BATH_DEFAULTS[bath] if isinstance(bath, str) else bath
    return capillary_bridge_diameter_mm(b["surface_tension_n_m"], b["liquid_density_kg_m3"])


def lld_film_thickness_mm(eta_pa_s: float, withdraw_mm_s: float, gamma_n_m: float, rho_kg_m3: float) -> Dict[str, float]:
    """Landau-Levich-Derjaguin film on withdrawal: t = 0.94 (eta U)^(2/3) / (gamma^(1/6) (rho g)^(1/2)).

    Valid for capillary number Ca = eta U / gamma < 0.1 and t << strut radius (`valid`)."""
    eta, U, gamma, rho = float(eta_pa_s), float(withdraw_mm_s) * 1e-3, float(gamma_n_m), float(rho_kg_m3)
    t_m = 0.94 * (eta * U) ** (2.0 / 3.0) / (gamma ** (1.0 / 6.0) * (rho * G_ACC) ** 0.5)
    ca = eta * U / gamma
    return {"film_mm": float(t_m * 1000.0), "capillary_number": float(ca), "valid": bool(ca < 0.1)}


def fibonacci_sphere(n: int) -> np.ndarray:
    """(n, 3) unit directions: z_i = 1 - 2 (i + 1/2) / n, phi_i = pi (1 + sqrt 5) i."""
    n = int(n)
    if n < 1:
        raise ValueError("n >= 1")
    i = np.arange(n, dtype=np.float64)
    z = 1.0 - 2.0 * (i + 0.5) / n
    phi = np.pi * (1.0 + np.sqrt(5.0)) * i
    r = np.sqrt(np.clip(1.0 - z * z, 0.0, None))
    return np.stack([r * np.cos(phi), r * np.sin(phi), z], axis=1)


def allen_b1(nu_core: float) -> float:
    """B1(nu) = 3 [12 (3 - nu)^2 (1 + nu)^2]^(-1/3); B1(0.30) = 0.567 (the textbook 0.57)."""
    nu = float(nu_core)
    return 3.0 * (12.0 * (3.0 - nu) ** 2 * (1.0 + nu) ** 2) ** (-1.0 / 3.0)


def allen_wrinkling(E_coat: float, E_core: float, nu_core: float, t_mm: float,
                    core_thickness_mm: Optional[float] = None) -> Dict[str, Any]:
    """Wrinkling of a thin face on a thick elastic isotropic core (Allen 1969).

    sigma_cr = B1(nu) E_c^(1/3) E_core^(2/3); half-wave l = pi t [E_c (3 - nu)(1 + nu) / (12 E_core)]^(1/3).
    `applicable` = core thicker than one half-wave (when given) and E_c / E_core >= 10. sigma_cr is NOT a strength:
    the coating capacity is min(allowable, sigma_cr)."""
    Ec, Ek, nu, t = float(E_coat), float(E_core), float(nu_core), float(t_mm)
    b1 = allen_b1(nu)
    s_cr = b1 * Ec ** (1.0 / 3.0) * Ek ** (2.0 / 3.0)
    half = np.pi * t * (Ec * (3.0 - nu) * (1.0 + nu) / (12.0 * Ek)) ** (1.0 / 3.0)
    why = []
    if Ec / Ek < 10.0:
        why.append("E_c/E_core < 10")
    if core_thickness_mm is not None and float(core_thickness_mm) < half:
        why.append("rdzeń cieńszy niż półfala")
    return {"sigma_cr_mpa": float(s_cr), "B1": float(b1), "halfwave_mm": float(half), "applicable": not why,
            "reason": ", ".join(why) or None}


# ------------------------------------------------------------------------------------------- grid and SDF
def rotation_to_z(up: Sequence[float]) -> np.ndarray:
    """Rotation matrix R with R @ up_hat = +z (Rodrigues; identity for up = +z)."""
    u = np.asarray(up, dtype=np.float64)
    n = float(np.linalg.norm(u))
    if n < 1e-12:
        raise ValueError("kierunek (hang_dir / up) nie może być zerowy")
    u = u / n
    z = np.array([0.0, 0.0, 1.0])
    c = float(u @ z)
    if c > 1.0 - 1e-12:
        return np.eye(3)
    if c < -1.0 + 1e-12:
        return np.diag([1.0, -1.0, -1.0])  # 180 deg about x
    v = np.cross(u, z)
    s = float(np.linalg.norm(v))
    vx = np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])
    return np.eye(3) + vx + vx @ vx * ((1.0 - c) / (s * s))


def _sample_grid(arr: np.ndarray, grid: Dict[str, Any], pts: np.ndarray, cval: float = 0.0,
                 order: int = 1) -> np.ndarray:
    """Trilinear sample of a cell-centred array at points [mm] (outside -> cval)."""
    from scipy.ndimage import map_coordinates

    q = (np.asarray(pts, dtype=np.float64) - grid["origin"]) / grid["h"] - 0.5
    return map_coordinates(arr, q.T, order=order, mode="constant", cval=cval)


def _cell_centres(grid: Dict[str, Any], idx: np.ndarray) -> np.ndarray:
    return grid["origin"] + (np.asarray(idx, dtype=np.float64) + 0.5) * grid["h"]


def mesh_unsigned_distance(mesh, pts: np.ndarray, k: int = 8, chunk: int = 40_000,
                           cache: Optional[Dict[str, Any]] = None) -> np.ndarray:
    """Exact distance from points to the triangle soup: candidates = k nearest triangle centroids of a mesh
    subdivided to edges <= the typical spacing, then `trimesh.triangles.closest_point` (pure numpy, no rtree).
    `cache` (a dict) keeps the triangles and the KD-tree between calls on the same mesh."""
    import trimesh
    from scipy.spatial import cKDTree

    if cache is not None and cache.get("mesh") is mesh:
        tri, tree = cache["tri"], cache["tree"]
    else:
        tri = np.asarray(mesh.triangles, dtype=np.float64)
        tree = cKDTree(tri.mean(axis=1))
        if cache is not None:
            cache.update(mesh=mesh, tri=tri, tree=tree)
    k = int(min(k, len(tri)))
    pts = np.asarray(pts, dtype=np.float64)
    out = np.empty(len(pts))
    for s0 in range(0, len(pts), chunk):
        p = pts[s0:s0 + chunk]
        _, idx = tree.query(p, k=k)
        idx = np.asarray(idx).reshape(len(p), k)
        pr = np.repeat(p, k, axis=0)
        cp = trimesh.triangles.closest_point(tri[idx.ravel()], pr)
        d = np.linalg.norm(cp - pr, axis=1).reshape(len(p), k)
        out[s0:s0 + chunk] = d.min(axis=1)
    return out


def _sdf_mesh(mesh, h: Optional[float] = None) -> Any:
    """Mesh subdivided (edges <= ~1.5 h) so that the k nearest triangle centroids contain the nearest triangle."""
    import trimesh

    ext = float(np.max(mesh.extents)) if len(mesh.vertices) else 1.0
    edges = np.asarray(mesh.edges_unique_length) if len(mesh.faces) else np.array([1.0])
    target = float(np.median(edges)) if h is None else min(float(np.median(edges)), 1.5 * float(h))
    target = max(target, ext / 400.0)
    v, f = trimesh.remesh.subdivide_to_size(np.asarray(mesh.vertices), np.asarray(mesh.faces), max_edge=target,
                                             max_iter=8)
    return trimesh.Trimesh(v, f, process=False)


def make_grid(solid: np.ndarray, h: float, origin: Sequence[float], sdf: Optional[np.ndarray] = None,
              R: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Grid dict from a solid mask (tests and analytic shapes). sdf [mm] > 0 in the void; default = voxel EDT."""
    from scipy.ndimage import distance_transform_edt

    solid = np.asarray(solid, dtype=bool)
    h = float(h)
    if sdf is None:
        sdf = np.where(solid, -(distance_transform_edt(solid) - 0.5) * h, (distance_transform_edt(~solid) - 0.5) * h)
    return {"solid": solid, "h": h, "origin": np.asarray(origin, dtype=np.float64), "shape": solid.shape,
            "sdf": np.asarray(sdf, dtype=np.float64), "R": np.eye(3) if R is None else np.asarray(R, float),
            "mesh_rot": None, "sdf_mesh": None}


def grid_from_sdf(sdf_func: Callable[[np.ndarray], np.ndarray], lo: Sequence[float], hi: Sequence[float],
                  h: float) -> Dict[str, Any]:
    """Grid of an analytic SDF (sdf_func(points (n,3)) -> mm, > 0 in the void)."""
    lo = np.asarray(lo, dtype=np.float64)
    shape = tuple(int(np.ceil(v)) for v in (np.asarray(hi, float) - lo) / float(h) - 1e-9)
    idx = np.indices(shape).reshape(3, -1).T
    pts = lo + (idx + 0.5) * float(h)
    s = np.asarray(sdf_func(pts), dtype=np.float64).reshape(shape)
    g = make_grid(s <= 0.0, h, lo, sdf=s)
    g["sdf_func"] = sdf_func
    return g


def build_grid(mesh, h_mm: Optional[float] = None, margin_mm: float = 10.0, up: Sequence[float] = (0, 0, 1),
               max_cells: int = MAX_CELLS_DEFAULT, max_cells_axis: int = 96, band_cells: float = 3.0,
               margin_lo_mm: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """Rotate `mesh` so that `up` -> +z, voxelise (final_check._voxelize, centre-in-mesh parity) and compute a signed
    distance [mm] (> 0 in the void): exact distance to the triangles in a band of `band_cells` cells around the
    surface, voxel EDT outside it. Returns {mesh_rot, R, origin, h, shape, solid, sdf}."""
    from scipy.ndimage import distance_transform_edt

    from biotopo.engine.final_check import _voxelize

    R = rotation_to_z(up)
    mr = mesh.copy()
    T = np.eye(4)
    T[:3, :3] = R
    mr.apply_transform(T)
    b0, b1 = np.asarray(mr.bounds[0], float), np.asarray(mr.bounds[1], float)
    mlo = np.full(3, float(margin_mm)) if margin_lo_mm is None else np.asarray(margin_lo_mm, float)
    span = (b1 - b0) + mlo + float(margin_mm)
    if h_mm is None:
        h = float(span.max()) / float(max_cells_axis)
    else:
        h = float(h_mm)
    if h <= 0.0:
        raise ValueError("h_mm musi być > 0")
    lo = np.floor((b0 - mlo) / h) * h
    shape = tuple(int(np.ceil(v)) for v in ((b1 + float(margin_mm)) - lo) / h)
    if int(np.prod(shape)) > int(max_cells):
        raise ValueError(f"Siatka {shape} ma {int(np.prod(shape))} komórek > limit {max_cells} — zwiększ h_mm.")
    with np.errstate(invalid="ignore", divide="ignore"):  # degenerate triangles: skipped by _voxelize
        solid, nodd = _voxelize(mr, h, lo, shape)
    d_in = distance_transform_edt(solid)
    d_out = distance_transform_edt(~solid)
    sdf = np.where(solid, -(d_in - 0.5) * h, (d_out - 0.5) * h)
    band = np.abs(sdf) <= band_cells * h
    sm = _sdf_mesh(mr, h)
    idx = np.argwhere(band)
    if len(idx):
        dist = mesh_unsigned_distance(sm, _cell_centres({"origin": lo, "h": h}, idx))
        sgn = np.where(solid[band], -1.0, 1.0)
        sdf[band] = sgn * dist
    return {"mesh_rot": mr, "sdf_mesh": sm, "R": R, "origin": lo, "h": h, "shape": shape, "solid": solid,
            "sdf": sdf, "odd_columns": int(nodd), "band_mm": float(band_cells) * h}


def fit_h_to_cells(mesh, h_mm: float, margin_fn, up: Sequence[float] = (0, 0, 1),
                   max_cells: int = MAX_CELLS_DEFAULT, grow: float = 1.05) -> float:
    """Smallest h >= h_mm (in steps of `grow`) whose build_grid fits in `max_cells` (margin_fn(h) -> margin [mm],
    bounds in the rotated frame, the same rounding as build_grid). For facade defaults: a big part gets a coarser
    grid instead of a ValueError (P2 of the D10 review)."""
    R = rotation_to_z(up)
    V = np.asarray(mesh.vertices, dtype=np.float64) @ R.T
    b0, b1 = V.min(axis=0), V.max(axis=0)
    h = float(h_mm)
    for _ in range(400):
        m = float(margin_fn(h))
        lo = np.floor((b0 - m) / h) * h
        if int(np.prod([int(np.ceil(v)) for v in ((b1 + m) - lo) / h])) <= int(max_cells):
            return h
        h *= float(grow)
    return h


def _vertex_areas(mesh) -> np.ndarray:
    a = np.zeros(len(mesh.vertices))
    np.add.at(a, np.asarray(mesh.faces).ravel(), np.repeat(np.asarray(mesh.area_faces) / 3.0, 3))
    return a


# ------------------------------------------------------------------------------------------- electroplating
ANODE_PRESETS: Dict[str, Tuple[str, ...]] = {
    "box": ("x-", "x+", "y-", "y+", "z-", "z+"),
    "walls_x": ("x-", "x+"),
    "walls_xy": ("x-", "x+", "y-", "y+"),
}
_FACE_AX = {"x-": (0, 0), "x+": (0, 1), "y-": (1, 0), "y+": (1, 1), "z-": (2, 0), "z+": (2, 1)}


def _anode_faces(anode: Union[str, Sequence[str]], bath_top: str) -> List[str]:
    if isinstance(anode, str):
        if anode in ANODE_PRESETS:
            faces = list(ANODE_PRESETS[anode])
        elif anode in _FACE_AX:
            faces = [anode]
        elif anode in ("none", "sdf"):
            faces = []
        else:
            raise ValueError(f"anode: nieznany układ '{anode}' (box, walls_x, walls_xy, x-..z+, sdf)")
    else:
        faces = [str(a) for a in anode]
        bad = [a for a in faces if a not in _FACE_AX]
        if bad:
            raise ValueError(f"anode: nieznane ściany {bad}")
    if bath_top == "free":
        faces = [a for a in faces if a != "z+"]  # bath surface: insulating (Neumann)
    elif bath_top not in ("anode", "closed"):
        raise ValueError("bath_top: 'free' (lustro kąpieli, Neumann), 'anode' albo 'closed'")
    elif bath_top == "anode" and "z+" not in faces:
        faces.append("z+")
    return faces


def solve_plating_potential(grid: Dict[str, Any], anode: Union[str, Sequence[str]] = "box",
                            bath_top: str = "free", anode_sdf: Any = None, tol: float = 1e-8) -> Dict[str, Any]:
    """Primary current distribution: Laplace phi = 0 in the electrolyte, phi = 0 on the cathode (the part, sdf <= 0),
    phi = 1 on the anode (domain faces of `anode` at half a cell beyond the last centre, or cells with anode_sdf <= 0),
    dphi/dn = 0 on insulating faces and on the free bath surface.

    Cut-cell Dirichlet (Gibou 2002): a neighbour across the cathode at fraction theta = s_C / (s_C - s_N) of the cell
    adds 1/theta to the diagonal (symmetric, positive definite). Electrolyte not connected to any anode has phi = 0
    and is reported as `isolated_electrolyte_mm3` (it would make the matrix singular)."""
    import scipy.sparse as sp
    from scipy.ndimage import label

    t0 = time.perf_counter()
    s = np.asarray(grid["sdf"], dtype=np.float64)
    h = float(grid["h"])
    shape = s.shape
    faces = _anode_faces(anode, bath_top)
    a = None
    if anode_sdf is not None:
        if callable(anode_sdf):
            idx = np.indices(shape).reshape(3, -1).T
            a = np.asarray(anode_sdf(_cell_centres(grid, idx)), dtype=np.float64).reshape(shape)
        else:
            a = np.asarray(anode_sdf, dtype=np.float64)
            if a.shape != shape:
                raise ValueError("anode_sdf: kształt inny niż siatka")
    if not faces and a is None:
        raise ValueError("Brak anody: podaj anode (ściany) albo anode_sdf.")
    cath = s <= 0.0
    anode_cells = np.zeros(shape, bool) if a is None else ((a <= 0.0) & ~cath)
    elec = ~cath & ~anode_cells
    lab, nlab = label(elec)  # 6-connected
    touch = np.zeros(nlab + 1, bool)
    for f in faces:
        ax, side = _FACE_AX[f]
        sl = [slice(None)] * 3
        sl[ax] = -1 if side else 0
        touch[np.unique(lab[tuple(sl)])] = True
    if anode_cells.any():
        from scipy.ndimage import binary_dilation

        touch[np.unique(lab[binary_dilation(anode_cells) & elec])] = True
    touch[0] = False
    active = touch[lab] & elec
    isolated = elec & ~active
    n = int(active.sum())
    num = np.full(shape, -1, dtype=np.int64)
    num[active] = np.arange(n)
    diag = np.zeros(n)
    rhs = np.zeros(n)
    rows: List[np.ndarray] = []
    cols: List[np.ndarray] = []
    face_set = set(faces)
    for ax in range(3):
        for side, step in ((0, -1), (1, 1)):
            src = [slice(None)] * 3
            dst = [slice(None)] * 3
            if step > 0:
                src[ax], dst[ax] = slice(0, -1), slice(1, None)
            else:
                src[ax], dst[ax] = slice(1, None), slice(0, -1)
            src_t, dst_t = tuple(src), tuple(dst)
            c_act = active[src_t]
            ci = num[src_t][c_act]
            n_act = active[dst_t][c_act]
            diag += np.bincount(ci[n_act], minlength=n)
            rows.append(ci[n_act])
            cols.append(num[dst_t][c_act][n_act])
            sc = s[src_t][c_act]
            # cathode neighbour
            n_cat = cath[dst_t][c_act]
            th = np.clip(sc[n_cat] / (sc[n_cat] - s[dst_t][c_act][n_cat]), 0.05, 1.0)
            diag += np.bincount(ci[n_cat], weights=1.0 / th, minlength=n)
            if a is not None:
                n_an = anode_cells[dst_t][c_act]
                ac = a[src_t][c_act][n_an]
                th = np.clip(ac / (ac - a[dst_t][c_act][n_an]), 0.05, 1.0)
                diag += np.bincount(ci[n_an], weights=1.0 / th, minlength=n)
                rhs += np.bincount(ci[n_an], weights=1.0 / th, minlength=n)
            # domain face: anode at half a cell (theta = 0.5) or Neumann
            fname = "xyz"[ax] + ("+" if side else "-")
            if fname in face_set:
                bl = [slice(None)] * 3
                bl[ax] = -1 if side else 0
                bi = num[tuple(bl)][active[tuple(bl)]]
                diag += np.bincount(bi, minlength=n) * 2.0
                rhs += np.bincount(bi, minlength=n) * 2.0
    r_all = np.concatenate(rows)
    c_all = np.concatenate(cols)
    A = sp.csr_matrix((np.concatenate([diag, -np.ones(len(r_all))]),
                       (np.concatenate([np.arange(n), r_all]), np.concatenate([np.arange(n), c_all]))), shape=(n, n))
    t_asm = time.perf_counter() - t0
    method, iters = "none", 0
    x = np.zeros(n)
    if n:
        it = [0]

        def _cb(_x):
            it[0] += 1

        try:
            import pyamg

            ml = pyamg.smoothed_aggregation_solver(A, max_coarse=500)
            x = ml.solve(rhs, tol=tol, accel="cg", maxiter=500, callback=_cb)
            method = "amg_cg"
        except ImportError:  # pragma: no cover
            from scipy.sparse.linalg import cg

            dinv = sp.diags(1.0 / A.diagonal())
            x, _info = cg(A, rhs, rtol=tol, maxiter=5000, M=dinv, callback=_cb)
            method = "cg_jacobi"
        iters = it[0]
    res = float(np.linalg.norm(rhs - A @ x) / max(float(np.linalg.norm(rhs)), 1e-300)) if n else 0.0
    if n and (not np.all(np.isfinite(x)) or res > max(1e-6, 100 * tol)):
        raise RuntimeError(f"Laplace (galwanizacja) nie zbiegł się (residuum {res:.2e}, metoda {method}).")
    phi = np.zeros(shape, dtype=np.float64)
    phi[active] = x
    return {"phi": phi, "active": active, "unknowns": n, "method": method, "iterations": iters,
            "rel_residual": float(f"{res:.2e}"), "anode_faces": faces,
            "isolated_electrolyte_mm3": float(isolated.sum()) * h ** 3,
            "time_s": round(time.perf_counter() - t0, 3), "assembly_s": round(t_asm, 3)}


def _to_rot(grid: Dict[str, Any], pts: np.ndarray) -> np.ndarray:
    return np.asarray(pts, dtype=np.float64) @ np.asarray(grid["R"]).T


def surface_normal_derivative(grid: Dict[str, Any], phi: np.ndarray, pts_rot: np.ndarray,
                              nrm_rot: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """dphi/dn at surface points (grid frame) by one-sided quadratic extrapolation along the normal with phi(0) = 0:
    phi1 at 1.5 h, phi2 at 3 h -> (4 phi1 - phi2) / (3 h). Returns (gradient, gap_below_resolution) where the gap
    flag marks points whose phi1 sample lies in the body (gap < 1.5 h): their gradient is 0."""
    h = float(grid["h"])
    n = np.asarray(nrm_rot, dtype=np.float64)
    n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
    p = np.asarray(pts_rot, dtype=np.float64)
    p1 = p + 1.5 * h * n
    p2 = p + 3.0 * h * n
    f1 = _sample_grid(phi, grid, p1)
    f2 = _sample_grid(phi, grid, p2)
    s1 = _sample_grid(grid["sdf"], grid, p1, cval=1e9)
    gap = s1 <= 0.0
    g = (4.0 * f1 - f2) / (3.0 * h)
    g[gap] = 0.0
    return np.maximum(g, 0.0), gap


def plating_thickness_map(mesh, grid: Dict[str, Any], phi: np.ndarray, exclude_above_z: Optional[float] = None,
                          points: Optional[np.ndarray] = None, normals: Optional[np.ndarray] = None,
                          areas: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Relative deposit thickness r = |dphi/dn| / <|dphi/dn|>_A (area mean over the immersed cathode).

    Points default to the vertices of `mesh` (input frame; rotated into the grid frame here). Returns
    `coating_thickness_ratio` (float32, clip [0, 2]), `r_raw`, `r_max`, `thin_area_pct` (r < 0.5),
    `burn_area_pct` (r > 1.5), `gap_below_resolution` (bool per point), `mean_dphi_dn_per_mm`."""
    if points is None:
        points = np.asarray(mesh.vertices, dtype=np.float64)
        normals = np.asarray(mesh.vertex_normals, dtype=np.float64)
        areas = _vertex_areas(mesh)
    if normals is None:
        raise ValueError("normals są wymagane razem z points")
    areas = np.ones(len(points)) if areas is None else np.asarray(areas, dtype=np.float64)
    pr = _to_rot(grid, points)
    nr = _to_rot(grid, normals)
    g, gap = surface_normal_derivative(grid, phi, pr, nr)
    immersed = np.ones(len(pr), bool) if exclude_above_z is None else pr[:, 2] <= float(exclude_above_z)
    use = immersed & ~gap
    w = areas[use]
    mean_g = float((g[use] * w).sum() / max(float(w.sum()), 1e-300)) if use.any() else 0.0
    r = g / mean_g if mean_g > 0.0 else np.zeros_like(g)
    r[~immersed] = 0.0
    A = float(areas[immersed].sum()) or 1.0
    return {
        "coating_thickness_ratio": np.clip(r, 0.0, 2.0).astype(np.float32),
        "r_raw": r, "r_max": float(r.max()) if len(r) else 0.0,
        "thin_area_pct": round(100.0 * float(areas[immersed & (r < 0.5)].sum()) / A, 3),
        "burn_area_pct": round(100.0 * float(areas[immersed & (r > 1.5)].sum()) / A, 3),
        "gap_below_resolution": gap, "gap_points": int(gap.sum()),
        "mean_dphi_dn_per_mm": mean_g,
        "note": "primary_current_distribution: górne oszacowanie nierównomierności (Wa << 1)",
    }


# ------------------------------------------------------------------------------------------- curvature, R_min
def _tangent_frame(n: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    n = np.asarray(n, dtype=np.float64)
    ref = np.where(np.abs(n[:, 0:1]) < 0.9, np.array([[1.0, 0.0, 0.0]]), np.array([[0.0, 1.0, 0.0]]))
    a = np.cross(n, ref)
    a /= np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-300)
    b = np.cross(n, a)
    return a, b


def surface_curvature(mesh, radius_mm: Optional[float] = None, max_neighbours: int = 96) -> Dict[str, Any]:
    """Principal curvatures per vertex from a weighted quadric fit z = c0 x^2 + c1 xy + c2 y^2 + c3 x + c4 y in the
    local frame (n, a, b) over the neighbours within `radius_mm` (default max(0.6 mm, 2 x mean edge)) whose normals
    face the same side. kappa > 0 = convex for the outward normal. Returns k1 >= k2 [1/mm], r_min_mm = 1/max|k|,
    radius_mm. Accuracy ~ +-7 % for R >= 1 mm on ~0.1 mm edges; marching-cubes meshes need smoothing first."""
    from scipy.spatial import cKDTree

    V = np.asarray(mesh.vertices, dtype=np.float64)
    N = np.asarray(mesh.vertex_normals, dtype=np.float64)
    e_mean = float(np.mean(mesh.edges_unique_length)) if len(mesh.faces) else 1.0
    rho = float(radius_mm) if radius_mm is not None else max(0.6, 2.0 * e_mean)
    nv = len(V)
    a_v = float(mesh.area) / max(nv, 1)
    K = int(np.clip(1.4 * np.pi * rho * rho / max(a_v, 1e-12), 16, max_neighbours))
    K = min(K, nv)
    tree = cKDTree(V)
    k1 = np.full(nv, np.nan)
    k2 = np.full(nv, np.nan)
    for s0 in range(0, nv, 20_000):
        sl = slice(s0, min(nv, s0 + 20_000))
        dist, idx = tree.query(V[sl], k=K, distance_upper_bound=rho)
        dist = np.asarray(dist).reshape(-1, K)
        idx = np.asarray(idx).reshape(-1, K)
        ok = np.isfinite(dist) & (idx < nv)
        idx_c = np.where(ok, idx, 0)
        n0 = N[sl]
        a, b = _tangent_frame(n0)
        d = V[idx_c] - V[sl][:, None, :]
        ok &= np.einsum("pkd,pd->pk", N[idx_c], n0) > 0.2
        x = np.einsum("pkd,pd->pk", d, a)
        y = np.einsum("pkd,pd->pk", d, b)
        z = np.einsum("pkd,pd->pk", d, n0)
        A = np.stack([x * x, x * y, y * y, x, y], axis=-1)
        w = ok.astype(np.float64)
        AtA = np.einsum("pki,pk,pkj->pij", A, w, A)
        Atz = np.einsum("pki,pk,pk->pi", A, w, z)
        scale = np.maximum(np.trace(AtA, axis1=1, axis2=2), 1e-30)
        AtA += (1e-9 * scale)[:, None, None] * np.eye(5)
        c = np.linalg.solve(AtA, Atz[..., None])[..., 0]
        Hm = np.stack([np.stack([2 * c[:, 0], c[:, 1]], -1), np.stack([c[:, 1], 2 * c[:, 2]], -1)], -2)
        lam = np.linalg.eigvalsh(Hm)                       # ascending; kappa = -lambda (convex > 0)
        enough = ok.sum(axis=1) >= 6
        k1[sl] = np.where(enough, -lam[:, 0], np.nan)
        k2[sl] = np.where(enough, -lam[:, 1], np.nan)
    kmax = np.max(np.abs(np.nan_to_num(np.stack([k1, k2]), nan=0.0)), axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        rmin = np.where(kmax > 0, 1.0 / kmax, np.inf)
    rmin[np.isnan(k1)] = np.nan                                   # < 6 usable neighbours: no estimate
    return {"k1": k1, "k2": k2, "r_min_mm": rmin, "radius_mm": rho}


R_MIN_MAP_CAP_MM = 100.0          # r_min map for the UI: flat / larger radius -> this value
R_MIN_MAP_UNASSESSED = -1.0       # r_min map for the UI: no estimate (too few neighbours)


def r_min_ui_map(r_min_mm: np.ndarray, cap_mm: float = R_MIN_MAP_CAP_MM) -> np.ndarray:
    """float32 map for shaders: finite everywhere. r > cap (incl. inf = flat) -> cap, NaN (no estimate) -> -1."""
    r = np.asarray(r_min_mm, dtype=np.float64)
    out = np.where(np.isnan(r), R_MIN_MAP_UNASSESSED, np.minimum(np.where(np.isinf(r), cap_mm, r), cap_mm))
    return out.astype(np.float32)


def audit_sharp_nodes(mesh, r_min_mm: float = 1.5, radius_mm: Optional[float] = None,
                      min_patch_vertices: int = 4, max_edge_mm: Optional[float] = None,
                      max_faces: int = 2_000_000, max_unassessed_pct: float = 1.0) -> Dict[str, Any]:
    """Convex nodes sharper than `r_min_mm` (dendrites / burning in electroplating). Only convex curvature
    (k1 > 1/r_min) counts; concave corners only get a thinner deposit (shown by the thickness map).

    The fit runs on the mesh subdivided to edges <= max_edge_mm (default min(r_min / 3, 0.5 mm); P1 of the D10
    review: on a coarse CAD mesh - a 12-triangle cube, a 32-facet cylinder - the vertices had < 6 neighbours, no
    estimate, and the sharp edges passed). If the subdivision would exceed `max_faces`, the edge grows and
    `resolution_note` says so. Vertices without an estimate are 'unassessed' (`unassessed_area_pct`); `ok` needs no
    sharp patch AND unassessed area <= max_unassessed_pct. Maps (`r_min_mm`, `k1`, `k2`) are for the INPUT
    vertices (subdivision keeps them); `r_min_mm` keeps NaN (no estimate) / inf (flat), the UI map is
    `r_min_ui_map` (cap 100 mm, -1 = unassessed)."""
    import scipy.sparse as sp
    import trimesh
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    V0 = np.asarray(mesh.vertices, dtype=np.float64)
    F0 = np.asarray(mesh.faces, dtype=np.int64)
    e_max = float(max_edge_mm) if max_edge_mm is not None else min(float(r_min_mm) / 3.0, 0.5)
    note = None
    work = mesh
    if len(F0):
        tri_area = max(float(mesh.area), 1e-12)
        est = tri_area / (0.43 * e_max * e_max)
        if est > max_faces:
            e_new = float(np.sqrt(tri_area / (0.43 * max_faces)))
            note = (f"podział do krawędzi {e_new:.2f} mm zamiast {e_max:.2f} mm (limit {max_faces} ścian): "
                    f"ostre krawędzie na zgrubnej siatce mogą być niedoszacowane")
            e_max = e_new
        if float(mesh.edges_unique_length.max()) > e_max:
            v, f = trimesh.remesh.subdivide_to_size(V0, F0, max_edge=e_max, max_iter=32)
            work = trimesh.Trimesh(v, f, process=True)
    cur = surface_curvature(work, radius_mm=radius_mm)
    k1 = np.nan_to_num(cur["k1"], nan=0.0)
    sharp = k1 > 1.0 / float(r_min_mm)
    area_v = _vertex_areas(work)
    A = float(area_v.sum()) or 1.0
    unassessed = np.isnan(cur["k1"])
    patches: List[Dict[str, Any]] = []
    if sharp.any():
        e = np.asarray(work.edges_unique)
        e = e[sharp[e[:, 0]] & sharp[e[:, 1]]]
        nv = len(work.vertices)
        G = sp.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(nv, nv))
        _nc, lab = connected_components(G, directed=False)
        for L in np.unique(lab[sharp]):
            vid = np.flatnonzero((lab == L) & sharp)
            if len(vid) < min_patch_vertices:
                continue
            patches.append({"vertices": int(len(vid)),
                            "centroid_mm": [round(float(v), 3) for v in np.asarray(work.vertices)[vid].mean(0)],
                            "r_min_mm": round(float(1.0 / k1[vid].max()), 3),
                            "area_mm2": round(float(area_v[vid].sum()), 3)})
        patches.sort(key=lambda p: p["r_min_mm"])
    un_pct = round(100.0 * float(area_v[unassessed].sum()) / A, 3)
    if work is mesh:
        r_map, k1m, k2m = cur["r_min_mm"], cur["k1"], cur["k2"]
    else:
        _d, ix = cKDTree(np.asarray(work.vertices)).query(V0, k=1)
        r_map, k1m, k2m = cur["r_min_mm"][ix], cur["k1"][ix], cur["k2"][ix]
    out = {"ok": bool(not patches and un_pct <= float(max_unassessed_pct)), "r_min_required_mm": float(r_min_mm),
           "sharp_convex_area_pct": round(100.0 * float(area_v[sharp].sum()) / A, 3),
           "unassessed_area_pct": un_pct, "fit_edge_mm": round(float(np.mean(work.edges_unique_length)), 4)
           if len(work.faces) else None, "evaluated_vertices": int(len(work.vertices)),
           "patches": patches, "r_min_mm": r_map, "k1": k1m, "k2": k2m, "fit_radius_mm": cur["radius_mm"]}
    if note:
        out["resolution_note"] = note
    return out


def _mc_mesh(field: np.ndarray, grid: Dict[str, Any], level: float = 0.0, mask=None):
    import trimesh
    from skimage.measure import marching_cubes

    h = float(grid["h"])
    v, f, _n, _vals = marching_cubes(field, level=level, spacing=(h, h, h), mask=mask, allow_degenerate=False)
    v = v + grid["origin"] + 0.5 * h
    v = v @ np.asarray(grid["R"])          # back to the input frame (R orthonormal: R^-1 = R^T)
    m = trimesh.Trimesh(v, f, process=True)
    if m.is_watertight and m.volume < 0.0:  # inside = values above level: make the normals point outwards
        m.invert()
    return m


def round_sharp_nodes(mesh, r_min_mm: float = 1.5, h_mm: Optional[float] = None, protect_thin: bool = True,
                      smooth_iterations: int = 10, max_cells: int = MAX_CELLS_DEFAULT,
                      margin_factor: float = 1.1) -> Dict[str, Any]:
    """Morphological opening of the body with a ball of radius margin_factor * r_min (rounds convex edges against
    dendrites; the 10 % margin keeps the re-audit of the voxel/marching-cubes result above r_min).

    The opening also deletes members thinner than ~2 r: with `protect_thin` they are kept from the original as
    unions of their inscribed balls (seeds = removed voxels whose distance to the kept body or the void is
    >= max(0.35 r, 1.5 h): a rod, not the shaving of an edge (0.17 r) or a corner (0.27 r)); rods thinner than
    ~0.7 r are still removed (counted in members_removed / members_removed_mm3 with a warning, bodies_before /
    bodies_after show a split), and the kept members may still fail the audit. Returns {mesh, volume_change_pct,
    thin_members_kept, members_removed, members_removed_mm3, bodies_before, bodies_after, [warning], audit_after,
    h_mm, opening_radius_mm}."""
    import trimesh
    from scipy.ndimage import distance_transform_edt, label

    if float(r_min_mm) <= 0.0 or float(margin_factor) < 1.0:
        raise ValueError("r_min_mm musi być > 0, margin_factor >= 1")
    r = float(r_min_mm) * float(margin_factor)
    h = float(h_mm) if h_mm is not None else float(r_min_mm) / 5.0
    ext = np.asarray(mesh.extents, float) + 2 * (2 * r + 3 * h)
    while np.prod(np.ceil(ext / h)) > max_cells:
        h *= 1.25
    g = build_grid(mesh, h_mm=h, margin_mm=2.0 * r + 3.0 * h, max_cells=max_cells, band_cells=r / h + 2.0)
    s = g["sdf"]
    solid = g["solid"]
    se = s + r
    core = se <= 0.0
    if core.any():
        dist, ind = distance_transform_edt(~core, return_indices=True)
        d = dist * h + se[tuple(ind)]
        f_open = np.where(core, -s, r - np.maximum(d, 0.0))
    else:
        f_open = np.full(s.shape, -1e9)
    removed = solid & (f_open < 0.0)
    kept = 0
    F = f_open
    if protect_thin and removed.any():
        # a member, not an edge shaving: the removed region itself is thick there. The inscribed radius of the
        # shaving of a 90 deg edge is 0.17 r, of a cube corner 0.27 r; a rod of radius rho gives ~rho.
        d_rem = (distance_transform_edt(removed) - 0.5) * h
        seeds = removed & (d_rem >= max(0.35 * r, 1.5 * h))
        if seeds.any():
            dist2, ind2 = distance_transform_edt(~seeds, return_indices=True)
            zone = dist2 * h <= (-s[tuple(ind2)] + 1.5 * h)
            F = np.maximum(f_open, np.where(zone, -s, -1e9))
            _lab, kept = label(zone & removed)
    if not (F > 0).any():
        raise ValueError("round_sharp_nodes: po otwarciu nic nie zostało (r_min większe niż bryła)")
    # minor 3 of the D10 review: members thinner than ~0.7 r vanish; report them instead of removing them silently.
    # An edge / corner shaving lies within (sqrt(3) - 1) r of the kept body, a removed member reaches farther.
    keep_b = F > 0.0
    lost = solid & ~keep_b
    members, members_mm3 = 0, 0.0
    if lost.any():
        far = lost & (distance_transform_edt(~keep_b) * h > float(r) + h)
        if far.any():
            lab_l, _nl = label(lost)
            ids = np.unique(lab_l[far])
            members = int(len(ids))
            members_mm3 = float(np.isin(lab_l, ids).sum()) * h ** 3
    bodies_before = int(label(solid)[1])
    bodies_after = int(label(keep_b)[1])
    new = _mc_mesh(F, g)
    if smooth_iterations:
        trimesh.smoothing.filter_taubin(new, iterations=int(smooth_iterations))
    v0 = float(abs(mesh.volume)) if mesh.is_volume else float(solid.sum()) * h ** 3
    v1 = float(abs(new.volume))
    res = {"mesh": new, "volume_change_pct": round(100.0 * (v1 - v0) / max(v0, 1e-12), 3),
           "thin_members_kept": int(kept), "members_removed": members,
           "members_removed_mm3": round(members_mm3, 3), "bodies_before": bodies_before, "bodies_after": bodies_after,
           "h_mm": h, "opening_radius_mm": r, "audit_after": audit_sharp_nodes(new, float(r_min_mm))}
    if members or bodies_after != bodies_before:
        res["warning"] = (f"Zaokrąglenie usunęło {members} człon(y) cieńsze niż ~0,7·r ({members_mm3:.1f} mm³); "
                          f"brył przed/po: {bodies_before}/{bodies_after}. Pogrub je albo zmniejsz r_min.")
    return res


def add_cathode_ear(mesh, hang_dir: Sequence[float] = (0, 0, 1), ring_r_mm: float = 6.0, wire_r_mm: float = 1.5,
                    stem_len_mm: float = 8.0, ear_min_area_mm2: float = 3.0, segments: int = 48) -> Dict[str, Any]:
    """Cathode hanging ear: a stem (cylinder r_e) from the highest sufficiently thick point of the part along
    `hang_dir`, closed by a vertical ring (torus R_e, r_e); union with manifold3d. The ear belongs to the cathode
    (it is part of the returned mesh, so the H2 audit sees it)."""
    import manifold3d as mf

    from biotopo.engine.precision import manifold_to_trimesh, trimesh_to_manifold

    re_, Re, Ls = float(wire_r_mm), float(ring_r_mm), float(stem_len_mm)
    if re_ <= 0 or Re <= re_ or Ls < 0:
        raise ValueError("ucho: wire_r_mm > 0, ring_r_mm > wire_r_mm, stem_len_mm >= 0")
    R = rotation_to_z(hang_dir)
    T = np.eye(4)
    T[:3, :3] = R
    mr = mesh.copy()
    mr.apply_transform(T)
    V = np.asarray(mr.vertices)
    zmax = float(V[:, 2].max())
    ext = float(np.max(mr.extents))
    h = max(re_ / 2.0, ext / 96.0)
    g = build_grid(mr, h_mm=h, margin_mm=2.0 * h)
    # candidates: the top surface of every (x, y) column of the voxel model (not only mesh vertices: a box has
    # vertices only at its corners, the worst place for an ear)
    solid = g["solid"]
    nz = solid.shape[2]
    has = solid.any(axis=2)
    ktop = nz - 1 - np.argmax(solid[:, :, ::-1], axis=2)
    ii, jj = np.nonzero(has)
    kk = ktop[ii, jj]
    cen = _cell_centres(g, np.stack([ii, jj, kk], 1))
    cen[:, 2] += -g["sdf"][ii, jj, kk]                      # up to the surface (top faces are ~horizontal)
    band = max(2.0 * re_, 0.05 * ext)
    sel = cen[:, 2] >= zmax - band
    cand = cen[sel]
    depth = -_sample_grid(g["sdf"], g, cand - np.array([0.0, 0.0, re_]), cval=1e9)
    lateral = -_sample_grid(g["sdf"], g, cand - np.array([0.0, 0.0, 0.5 * re_]), cval=1e9)
    score = np.minimum(depth, lateral)
    good = score >= 0.5 * re_
    warn = None
    c_xy = V[:, :2].mean(0)
    if good.any():
        cg = cand[good]
        top = np.flatnonzero(cg[:, 2] >= cg[:, 2].max() - 0.5 * h)
        p = cg[top[np.argmin(np.linalg.norm(cg[top, :2] - c_xy, axis=1))]].copy()
    else:
        p = cand[int(np.argmax(score))].copy()
        warn = "Brak dość grubego miejsca na ucho na wierzchu części — ucho na najgrubszym z najwyższych punktów."
    stem = mf.Manifold.cylinder(Ls + 1.5 * re_, re_, re_, segments).translate([p[0], p[1], p[2] - 1.5 * re_])
    circle = mf.CrossSection.circle(re_, segments).translate([Re, 0.0])
    ring = mf.Manifold.revolve(circle, segments).rotate([90.0, 0.0, 0.0])
    ring = ring.translate([p[0], p[1], p[2] + Ls + Re - 0.5 * re_])
    body = trimesh_to_manifold(mr)
    if body is None:
        raise ValueError("ucho: siatka części nie jest zamkniętą bryłą (manifold3d)")
    out = manifold_to_trimesh(body + stem + ring)
    Ti = np.eye(4)
    Ti[:3, :3] = R.T
    out.apply_transform(Ti)
    ear_top = float(p[2] + Ls + 2.0 * Re + 0.5 * re_)
    area = float(np.pi * re_ ** 2)
    audit = {"ear_top_above_part_mm": round(ear_top - zmax, 3), "ear_section_mm2": round(area, 3),
             "section_ok": area >= float(ear_min_area_mm2), "attach_depth_mm": round(float(-_sample_grid(
                 g["sdf"], g, (p - np.array([0.0, 0.0, re_]))[None], cval=1e9)[0]), 3)}
    res = {"mesh": out, "attach_point_mm": (p @ R).round(4).tolist(), "audit": audit}
    if warn:
        res["warning"] = warn
    return res


# ------------------------------------------------------------------------------------------- gas traps and drainage
def _priority_fill(void: np.ndarray, elev: np.ndarray, seeds: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Morphological reconstruction by erosion (= priority flood): for every void cell the lowest possible maximum
    of `elev` along a 6-connected void path to a seed. Returns (depth = filled - elev in the void, reached)."""
    from scipy.ndimage import generate_binary_structure
    from skimage.morphology import reconstruction

    void = np.asarray(void, bool)
    if not void.any():
        return np.zeros(void.shape), np.zeros(void.shape, bool)
    span = float(np.ptp(elev[void])) if void.any() else 1.0
    big = float(elev[void].max()) + 10.0 * (span + 1.0)
    mask = np.where(void, elev, big)
    seed = np.where(void & seeds, elev, big)
    filled = reconstruction(seed, mask, method="erosion", footprint=generate_binary_structure(3, 1))
    reached = void & (filled < big - 1e-9)
    depth = np.where(reached, filled - elev, 0.0)
    depth[np.abs(depth) < 1e-9] = 0.0
    return depth, reached


def _z_centres(grid: Dict[str, Any]) -> np.ndarray:
    nz = grid["shape"][2]
    z = grid["origin"][2] + (np.arange(nz) + 0.5) * grid["h"]
    return np.broadcast_to(z[None, None, :], grid["shape"])


def _boundary_mask(shape: Tuple[int, int, int], faces: Sequence[str] = ("x-", "x+", "y-", "y+", "z-", "z+")) -> np.ndarray:
    m = np.zeros(shape, bool)
    for f in faces:
        ax, side = _FACE_AX[f]
        sl = [slice(None)] * 3
        sl[ax] = -1 if side else 0
        m[tuple(sl)] = True
    return m


def _components(mask: np.ndarray, grid: Dict[str, Any], depth: np.ndarray, min_mm3: float,
                extra: Optional[Callable[[np.ndarray], Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    from scipy.ndimage import find_objects, label

    h = float(grid["h"])
    lab, n = label(mask)
    out = []
    for i, sl in enumerate(find_objects(lab), start=1):
        if sl is None:
            continue
        loc = lab[sl] == i
        vol = float(loc.sum()) * h ** 3
        if vol < min_mm3:
            continue
        idx = np.argwhere(loc) + np.array([s.start for s in sl])
        pts = _cell_centres(grid, idx) @ np.asarray(grid["R"])   # back to the input frame
        zc = _cell_centres(grid, idx)[:, 2]
        row = {"volume_mm3": round(vol, 3), "centroid_mm": [round(float(v), 3) for v in pts.mean(0)],
               "z_top_mm": round(float(zc.max() + 0.5 * h), 3), "z_bottom_mm": round(float(zc.min() - 0.5 * h), 3),
               "max_depth_mm": round(float(depth[sl][loc].max()), 3)}
        if extra is not None:
            row.update(extra((sl, loc)))
        out.append(row)
    out.sort(key=lambda r: -r["volume_mm3"])
    return out


def _surface_flag(mesh, grid: Dict[str, Any], cell_mask: np.ndarray, offset_cells: float = 0.75) -> np.ndarray:
    """Per vertex: the electrolyte cell just outside the surface (v + offset h n, grid frame) is in `cell_mask`."""
    pr = _to_rot(grid, np.asarray(mesh.vertices))
    nr = _to_rot(grid, np.asarray(mesh.vertex_normals))
    q = pr + offset_cells * float(grid["h"]) * nr
    ijk = np.floor((q - grid["origin"]) / grid["h"]).astype(np.int64)
    ok = np.all((ijk >= 0) & (ijk < np.asarray(grid["shape"])), axis=1)
    flag = np.zeros(len(pr), bool)
    flag[ok] = cell_mask[tuple(ijk[ok].T)]
    return flag


def audit_gas_traps(grid: Dict[str, Any], mesh=None, min_trap_mm3: Optional[float] = None,
                    electrolyte: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """H2 bubbles rise (+z of the grid = hanging axis `hang_dir`). An electrolyte cell lets the gas out when a
    6-connected electrolyte path with non-decreasing z leads to the bath surface (top layer); otherwise the gas column
    below the spill point is trapped (`depth_mm` = its height). Bubbles smaller than h and surface tension are not
    modelled. Closed cavities hold no current and no gas (reported separately)."""
    h = float(grid["h"])
    void = ~grid["solid"] if electrolyte is None else np.asarray(electrolyte, bool)
    top = _boundary_mask(grid["shape"], ("z+",))
    depth, reached = _priority_fill(void, -_z_centres(grid), top)
    trap = reached & (depth > 0.0)
    min_v = (2.0 * h) ** 3 if min_trap_mm3 is None else float(min_trap_mm3)
    comps = _components(trap, grid, depth, min_v)
    res: Dict[str, Any] = {
        "trap_volume_mm3": round(float(trap.sum()) * h ** 3, 3), "components": comps,
        "isolated_electrolyte_mm3": round(float((void & ~reached).sum()) * h ** 3, 3),
        "trap_mask": trap, "gas_depth": depth.astype(np.float32), "ok": not comps,
    }
    if mesh is not None:
        flag = _surface_flag(mesh, grid, trap)
        av = _vertex_areas(mesh)
        res["h2_trap_area_pct"] = round(100.0 * float(av[flag].sum()) / max(float(av.sum()), 1e-300), 3)
        res["vertex_in_trap"] = flag
    return res


def audit_drainage(grid: Dict[str, Any], outlets: Optional[np.ndarray] = None, d_bridge_mm: Optional[float] = None,
                   min_volume_mm3: Optional[float] = None) -> Dict[str, Any]:
    """Liquid left after withdrawal (dip coating, +z of the grid = up while draining): reconstruction by erosion on
    elev = z with seeds on the void cells of the domain boundary (or `outlets`). `ret_depth` > 0 = retained liquid.
    Each retained component reports `percolating` (its void is connected to the outside: a U syphon percolates and
    still holds liquid - plain percolation misses it) and `capillary_hold` (narrower than d_bridge, may hold liquid
    even where gravity drains it)."""
    from scipy.ndimage import distance_transform_edt, label

    h = float(grid["h"])
    void = ~grid["solid"]
    seeds = _boundary_mask(grid["shape"]) if outlets is None else np.asarray(outlets, bool)
    depth, reached = _priority_fill(void, _z_centres(grid), seeds)
    ret = reached & (depth > 0.0)
    lab_v, _ = label(void)
    seeded = np.zeros(int(lab_v.max()) + 1, bool)
    seeded[np.unique(lab_v[seeds & void])] = True
    seeded[0] = False
    dv = distance_transform_edt(void) * h if d_bridge_mm is not None else None

    def _extra(arg):
        sl, loc = arg
        row: Dict[str, Any] = {"percolating": bool(seeded[np.unique(lab_v[sl][loc])].all())}
        filled = (depth + _z_centres(grid))[sl][loc]
        row["z_spill_mm"] = round(float(filled.max()), 3)
        if dv is not None:
            d_est = 2.0 * float(dv[sl][loc].max()) + h
            row["d_est_mm"] = round(d_est, 3)
            row["capillary_hold"] = bool(d_est < float(d_bridge_mm))
        return row

    min_v = h ** 3 if min_volume_mm3 is None else float(min_volume_mm3)
    comps = _components(ret, grid, depth, min_v, extra=_extra)
    return {"retained_volume_mm3": round(float(ret.sum()) * h ** 3, 3), "components": comps,
            "sealed_void_mm3": round(float((void & ~reached).sum()) * h ** 3, 3),
            "ret_depth": depth.astype(np.float32), "retained_mask": ret, "ok": not comps}


# ------------------------------------------------------------------------------------------- dip: throats, membranes
def _inscribed_radius(grid: Dict[str, Any], idx: np.ndarray, top: int = 12) -> float:
    """Largest distance [mm] from the void cells `idx` to the body surface: exact (sdf_mesh / sdf_func) at the cell
    centres, refined at 27 sub-points (+-h/3) around the `top` best cells; grids without geometry: |sdf|."""
    h = float(grid["h"])
    pts = _cell_centres(grid, idx)
    if grid.get("sdf_mesh") is not None:
        cache = grid.setdefault("_udist_cache", {})
        dist = lambda q: mesh_unsigned_distance(grid["sdf_mesh"], q, cache=cache)  # noqa: E731
    elif grid.get("sdf_func") is not None:
        dist = lambda q: np.abs(np.asarray(grid["sdf_func"](q), dtype=np.float64)).ravel()  # noqa: E731
    else:
        return float(np.abs(grid["sdf"][tuple(np.asarray(idx).T)]).max())
    d = dist(pts)
    best = pts[np.argsort(-d)[:top]]
    off = (np.indices((3, 3, 3)).reshape(3, -1).T - 1.0) * (h / 3.0)
    return float(max(d.max(), dist((best[:, None, :] + off[None]).reshape(-1, 3)).max()))


def _closed_narrow_sections(void: np.ndarray, h: float, rb: float) -> np.ndarray:
    """Void cells whose 2-D void component in an x, y or z slice of the grid is closed (does not touch the in-plane
    grid boundary; 8-connected, so a diagonal gap leaks) and narrow (inscribed radius (max in-plane EDT - 0.5) h <
    rb + h/2, loose: the caller checks the exact inscribed radius). The hole of a thin plate or the window of a
    lattice parallel to a grid plane, whatever the plate thickness (N1 of review 2). Cost per axis: one EDT and one
    labelling of the grid."""
    from scipy.ndimage import distance_transform_edt, label, maximum

    out = np.zeros(void.shape, dtype=bool)
    for ax in range(3):
        samp = [1.0, 1.0, 1.0]
        samp[ax] = 1e6                                   # in-plane distance only
        d2 = distance_transform_edt(void, sampling=samp)
        st = np.zeros((3, 3, 3), dtype=bool)
        sl = [slice(None)] * 3
        sl[ax] = 1
        st[tuple(sl)] = True
        lab, n = label(void, structure=st)
        if n == 0:
            continue
        keep = np.zeros(n + 1, dtype=bool)
        keep[1:] = (np.asarray(maximum(d2, lab, index=np.arange(1, n + 1))) - 0.5) * h < rb + 0.5 * h  # loose
        del d2
        for b in range(3):
            if b == ax:
                continue
            for end in (0, -1):
                s = [slice(None)] * 3
                s[b] = end
                keep[np.unique(lab[tuple(s)])] = False
        keep[0] = False
        out |= keep[lab]
    return out


def find_bridging_windows(grid: Dict[str, Any], d_bridge_mm: float, min_volume_mm3: Optional[float] = None,
                          zones: Any = None, thin_walls: bool = True) -> Dict[str, Any]:
    """Places narrower than the capillary bridge d_bridge (meniscus closes there on withdrawal).

    dv = EDT(void) h; O = opening of the void by a ball of radius d_bridge/2 (where such a ball moves freely);
    M = void \\ O. Each component of M is classified by the free regions next to it, labelled LOCALLY in a frame of
    r_b + 2 h around it (globally the two sides of a plate are one region): >= 2 regions -> 'window' (a membrane
    spans it - also a hole from the outside to the outside, the dragonfly wing), 1 -> 'pocket_fill' (blind recess
    fills with liquid), 0 -> 'sealed_channel'. With 1 region the throat is still a 'window' when free cells touch it
    across its faces from two opposite sides (`_throat_sides`: a hole next to a plate edge, the windows of a lattice,
    whose two faces meet around the edge inside the frame); `classified_by` = 'regions' | 'throat_sides'. D_est = 2 max(dv) + h (2 EDT underestimates by ~h). Needs
    h <= d_bridge / 6 and a margin >= d_bridge + 2 h around the part.

    Thin walls (N1 of review 2): the balls from both faces of a plate thinner than ~2 sqrt(r_b^2 - a^2) cover a
    hole of radius a < r_b although no ball passes through it, so M misses the window at any h. A second source of
    throats are void cells in a CLOSED, narrow cross-section of a grid plane (`_closed_narrow_sections`: the 2-D
    void component in an x, y or z slice does not reach the grid boundary and its inscribed radius is < r_b).
    Such cells join M and leave O; a component found only this way is reported only when it is a 'window'
    (`detected_by` = 'section'; 'ball' otherwise), so blind recesses and concave bottoms keep their old pocket
    report. Grid-plane sections see walls parallel to the grid axes (the facade builds the window grid in the
    frame of the part)."""
    from scipy.ndimage import binary_dilation, distance_transform_edt, find_objects, label

    h = float(grid["h"])
    db = float(d_bridge_mm)
    if db <= 0.0:
        raise ValueError("d_bridge_mm musi być > 0")
    rb = 0.5 * db
    void = ~grid["solid"]
    dv = distance_transform_edt(void) * h
    core = void & (dv >= rb)
    O = void & (distance_transform_edt(~core) * h <= rb) if core.any() else np.zeros_like(void)
    M_ball = void & ~O
    S = _closed_narrow_sections(void, h, rb) if thin_walls else np.zeros_like(void)
    M = M_ball | S
    O = O & ~S
    labM, _n = label(M)
    min_v = (2.0 * h) ** 3 if min_volume_mm3 is None else float(min_volume_mm3)
    mrg = int(np.ceil((rb + 2.0 * h) / h)) + 1
    shape = np.asarray(grid["shape"])
    windows: List[Dict[str, Any]] = []
    for i, sl in enumerate(find_objects(labM), start=1):
        if sl is None:
            continue
        vol = float((labM[sl] == i).sum()) * h ** 3
        if vol < min_v:
            continue
        lo = np.maximum([s.start - mrg for s in sl], 0)
        hi = np.minimum([s.stop + mrg for s in sl], shape)
        fr = tuple(slice(int(a), int(b)) for a, b in zip(lo, hi))
        comp = labM[fr] == i
        labO, _nO = label(O[fr])
        ring = binary_dilation(comp) & ~comp
        regs, cnt = np.unique(labO[ring & (labO > 0)], return_counts=True)
        order = np.argsort(-cnt)
        regs, cnt = regs[order], cnt[order]
        ab = tuple(int(r) for r in regs[:2])
        how = "regions"
        if len(regs) == 1:
            # the two faces of a plate often meet around its edge (or through a neighbouring window) inside the
            # frame: tell the sides apart by the throat plane instead of by connectivity
            sides = _throat_sides(comp, O[fr], ring)
            if sides is not None:
                labO, ab, how = sides, (1, 2), "throat_sides"
        kind = ("window" if (len(regs) >= 2 or how == "throat_sides")
                else ("pocket_fill" if len(regs) == 1 else "sealed_channel"))
        by_ball = bool(M_ball[fr][comp].any())
        if not by_ball and kind != "window":
            continue
        idx = np.argwhere(comp) + lo
        if not by_ball:
            # the section filter is loose by ~h/2 (cell-centre EDT); decide on the inscribed radius from the exact
            # distance to the surface (D 4.5 hole in epoxy is not a window, a 3.6 mm lattice window is)
            d_sec = 2.0 * _inscribed_radius(grid, idx)
            if d_sec >= db:
                continue
        cen = _cell_centres(grid, idx)
        d_est = 2.0 * float(dv[fr][comp].max()) + h if by_ball else d_sec
        w = {"kind": kind, "d_est_mm": round(d_est, 3), "d_bridge_mm": round(db, 4),
             "centroid_mm": [round(float(v), 3) for v in (cen.mean(0) @ np.asarray(grid["R"]))],
             "volume_mm3": round(vol, 3), "regions": int(len(regs)), "classified_by": how,
             "detected_by": "ball" if by_ball else "section",
             "_frame": fr, "_comp": comp, "_labO": labO, "_ab": ab}
        if kind == "window":
            w["suggestion"] = (f"powiększ okno do D ≥ {1.15 * db:.2f} mm (1,15·d_bridge) albo zmień kąpiel "
                               f"(mniejsze napięcie powierzchniowe / większa gęstość)")
        if zones is not None:
            w["in_zone"] = bool(_in_zones(zones, cen.mean(0) @ np.asarray(grid["R"])))
        windows.append(w)
    windows.sort(key=lambda w: (w["kind"] != "window", -w["volume_mm3"]))
    return {"windows": windows, "d_bridge_mm": db, "h_mm": h,
            "n_windows": sum(w["kind"] == "window" for w in windows),
            "pocket_fill_mm3": round(sum(w["volume_mm3"] for w in windows if w["kind"] == "pocket_fill"), 3),
            "sealed_channels": sum(w["kind"] == "sealed_channel" for w in windows),
            "resolution_ok": bool(h <= db / 6.0 + 1e-12)}


def _throat_sides(comp: np.ndarray, O: np.ndarray, ring: np.ndarray, min_share: float = 0.25,
                  min_cells: int = 2) -> Optional[np.ndarray]:
    """Sides of a throat whose free regions meet inside the local frame (B1 of the D10 review: a hole near a plate
    edge, a window of a lattice). A throat is a window when free cells touch it ACROSS ITS FACES from two opposite
    sides of some direction n: candidates are the principal axes of the throat cells and the grid axes; a face step e
    counts for +n / -n when e.n >= 0.7 / <= -0.7, and both sides need >= max(min_cells, min_share * all free cells
    touching the throat). A blind recess or slot is entered from one side (its mouth) and stays a pocket; the corner
    strip of a concave edge is touched along its length, its two ends are a small share. Returns labels in the frame
    (1 = free cells beyond the throat on +n, 2 = beyond it on -n, 0 = rest) for the Voronoi membrane, else None."""
    idx = np.argwhere(comp).astype(np.float64)
    ro = ring & O
    n_touch = int(ro.sum())
    if len(idx) < 4 or n_touch < 2 * min_cells:
        return None
    c = idx.mean(axis=0)
    _w, V = np.linalg.eigh(np.cov((idx - c).T))
    touch = []                                    # (unit step e, cells of ro reached from comp by e)
    for ax in range(3):
        for sgn in (1, -1):
            sh = np.zeros_like(comp)
            src = [slice(None)] * 3
            dst = [slice(None)] * 3
            src[ax], dst[ax] = (slice(0, -1), slice(1, None)) if sgn > 0 else (slice(1, None), slice(0, -1))
            sh[tuple(dst)] = comp[tuple(src)]
            e = np.zeros(3)
            e[ax] = sgn
            touch.append((e, int((ro & sh).sum())))
    need = max(min_cells, min_share * n_touch)
    best, best_n = 0.0, None
    for n in list(V.T) + list(np.eye(3)):
        plus = sum(k for e, k in touch if float(e @ n) >= 0.7)
        minus = sum(k for e, k in touch if float(e @ n) <= -0.7)
        m = min(plus, minus)
        if m >= need and m > best:
            best, best_n = m, n
    if best_n is None:
        return None
    s = np.tensordot(np.indices(comp.shape, dtype=np.float64) - c[:, None, None, None], best_n, axes=([0], [0]))
    sc = s[comp]
    lab = np.zeros(comp.shape, np.int32)
    lab[O & (s > float(sc.max()))] = 1
    lab[O & (s < float(sc.min()))] = 2
    if not (lab == 1).any() or not (lab == 2).any():
        return None
    return lab


def _in_zones(zones: Any, p: np.ndarray) -> bool:
    """zones: callable(points) -> bool, list of (lo, hi) boxes [mm], or FunctionalZone-like objects (zone_sdf <= 0)."""
    p = np.asarray(p, dtype=np.float64).reshape(1, 3)
    if callable(zones):
        return bool(np.asarray(zones(p)).ravel()[0])
    for z in zones:
        if isinstance(z, (tuple, list)) and len(z) == 2:
            lo, hi = np.asarray(z[0], float), np.asarray(z[1], float)
            if np.all(p[0] >= lo) and np.all(p[0] <= hi):
                return True
        else:
            from biotopo.engine.topo_solver import zone_sdf

            if float(np.asarray(zone_sdf(p[:, 0], p[:, 1], p[:, 2], z)).ravel()[0]) <= 0.0:
                return True
    return False


def build_membranes(mesh, grid: Dict[str, Any], windows: Dict[str, Any], zones: Any = None,
                    t_membrane_mm: Optional[float] = None) -> Dict[str, Any]:
    """Meniscus membranes for every 'window' (dip_membrane_bridge): the equidistant (Voronoi) surface between the two
    largest free regions next to the throat, f = EDT(not A) - EDT(not B) = 0, marching cubes inside the dilated
    throat, triangles clipped to the void (centroid sdf > 0) and the free edge snapped onto the body along the SDF
    gradient. Returns membrane_mesh, membrane_area_mm2, combined_mesh (skeleton + membranes) and
    membrane_face_mask (bool per face of combined_mesh, True = membrane; for a transmission/iridescence material)."""
    import trimesh
    from scipy.ndimage import binary_dilation, distance_transform_edt
    from skimage.measure import marching_cubes

    h = float(grid["h"])
    R = np.asarray(grid["R"])
    grad = np.stack(np.gradient(grid["sdf"], h), axis=0)
    parts = []
    per_window = []
    for w in windows["windows"]:
        if w["kind"] != "window":
            continue
        if zones is not None and not w.get("in_zone", _in_zones(zones, np.asarray(w["centroid_mm"]))):
            continue
        fr, comp, labO = w["_frame"], w["_comp"], w["_labO"]
        A, B = w["_ab"]
        f = (distance_transform_edt(labO != A) - distance_transform_edt(labO != B)).astype(np.float64)
        mask = binary_dilation(comp, iterations=2)
        if f[mask].min() >= 0.0 or f[mask].max() <= 0.0:
            continue
        try:
            v, fc, _n, _val = marching_cubes(f, level=0.0, spacing=(h, h, h), mask=mask, allow_degenerate=False)
        except (ValueError, RuntimeError):
            continue
        off = grid["origin"] + (np.array([s.start for s in fr]) + 0.5) * h
        v = v + off
        cen = v[fc].mean(axis=1)
        keep = _sample_grid(grid["sdf"], grid, cen, cval=-1.0) > 0.0
        fc = fc[keep]
        if not len(fc):
            continue
        m = trimesh.Trimesh(v, fc, process=True)
        # snap the free edge onto the body surface: p - s(p) grad s / |grad s|
        edges = m.edges_sorted
        uniq, cnt = np.unique(edges, axis=0, return_counts=True)
        bverts = np.unique(uniq[cnt == 1].ravel())
        if len(bverts):
            pv = np.asarray(m.vertices)[bverts]
            sv = _sample_grid(grid["sdf"], grid, pv, cval=0.0)
            gv = np.stack([_sample_grid(grad[k], grid, pv) for k in range(3)], axis=1)
            gn = np.maximum(np.linalg.norm(gv, axis=1, keepdims=True), 1e-12)
            near = np.abs(sv) < 1.5 * h                         # also vertices of edge triangles inside the body
            newv = np.asarray(m.vertices).copy()
            newv[bverts[near]] = pv[near] - (sv[near][:, None] * gv[near] / gn[near])
            m = trimesh.Trimesh(newv, np.asarray(m.faces), process=False)
        m.apply_transform(_rot4(R.T))
        parts.append(m)
        per_window.append({"centroid_mm": w["centroid_mm"], "d_est_mm": w["d_est_mm"],
                           "area_mm2": round(float(m.area), 3)})
    skel = mesh.copy() if mesh is not None else trimesh.Trimesh()
    memb = trimesh.util.concatenate(parts) if parts else trimesh.Trimesh()
    combined = trimesh.util.concatenate([skel, memb]) if parts else skel
    mask = np.zeros(len(combined.faces), bool)
    mask[len(skel.faces):] = True
    return {"membrane_mesh": memb, "membrane_area_mm2": round(float(memb.area) if parts else 0.0, 3),
            "membranes": per_window, "membrane_t_mm": t_membrane_mm, "combined_mesh": combined,
            "membrane_face_mask": mask}


def _rot4(R: np.ndarray) -> np.ndarray:
    T = np.eye(4)
    T[:3, :3] = R
    return T


# ------------------------------------------------------------------------------------------- spray skin
def spray_visibility(mesh, grid: Dict[str, Any], theta_max_deg: float = 55.0, n_dirs: int = 256,
                     access_cone: Optional[Dict[str, Any]] = None, max_samples: int = 8000, seed: int = 0,
                     points: Optional[np.ndarray] = None, normals: Optional[np.ndarray] = None,
                     areas: Optional[np.ndarray] = None, shadow_threshold: float = 0.2,
                     l_max_mm: Optional[float] = None, max_steps: int = 200, chunk: int = 250_000,
                     start_offset: float = 0.05) -> Dict[str, Any]:
    """Line-of-sight visibility of a far spray nozzle. For a surface point with normal n the directions d of a
    Fibonacci sphere with d.n >= cos(theta_max) (and inside `access_cone` = {axis, half_angle_deg}, e.g. no spraying
    from below a part standing on a table) are sphere-traced on the grid SDF from p + start_offset h n (hits ignored
    until the ray is h above the tangent plane); a direction is visible when the ray leaves the domain (or runs
    l_max) without coming closer than 0.25 h to the body. Outside the exact SDF
    band the voxel distance minus h is used (a lower bound, thin ribs are not skipped).

    spray_visibility_ratio = visible / directions in the cone (float32, [0, 1]); shadow_area_pct = area with
    ratio < shadow_threshold; spray_thickness_ratio = clip(ratio / area mean, 0, 2) ("thickness ~ number of passes").
    Near nozzles, reflection and overspray are not modelled; 55 deg is a process rule, not optics."""
    from scipy.spatial import cKDTree

    t0 = time.perf_counter()
    h = float(grid["h"])
    R = np.asarray(grid["R"])
    from_mesh = points is None
    if from_mesh:
        points = np.asarray(mesh.vertices, dtype=np.float64)
        normals = np.asarray(mesh.vertex_normals, dtype=np.float64)
        areas = _vertex_areas(mesh)
    if normals is None:
        raise ValueError("normals są wymagane razem z points")
    P = _to_rot(grid, points)
    N = _to_rot(grid, normals)
    N = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-300)
    areas = np.ones(len(P)) if areas is None else np.asarray(areas, dtype=np.float64)
    D = fibonacci_sphere(int(n_dirs)) @ R.T                   # input-frame directions -> grid frame
    allowed = np.ones(len(D), bool)
    if access_cone:
        ax = np.asarray(access_cone.get("axis", (0, 0, 1)), dtype=np.float64)
        ax = (ax / np.linalg.norm(ax)) @ R.T
        allowed = D @ ax >= np.cos(np.radians(float(access_cone.get("half_angle_deg", 180.0)))) - 1e-12
    cth = np.cos(np.radians(float(theta_max_deg)))
    rng = np.random.default_rng(int(seed))
    sample = np.arange(len(P)) if len(P) <= max_samples else np.sort(rng.choice(len(P), int(max_samples), replace=False))
    sdf = grid["sdf"]
    band = float(grid.get("band_mm", 3.0 * h))
    lo = grid["origin"]
    hi = lo + np.asarray(grid["shape"]) * h
    lmax = float(l_max_mm) if l_max_mm is not None else 2.0 * float(np.linalg.norm(hi - lo))
    omega = np.zeros(len(sample))
    n_in_cone = np.zeros(len(sample), np.int64)
    cone = (N[sample] @ D.T >= cth) & allowed[None, :]
    pi, di = np.nonzero(cone)
    n_in_cone = np.bincount(pi, minlength=len(sample))
    vis = np.zeros(len(pi), bool)
    used_gpu = False
    if len(pi) >= 32_768:
        try:
            from biotopo.engine.gpu_kernels_wgpu import gpu_spray_visibility_eval, is_wgpu_compute_ready

            if is_wgpu_compute_ready():
                o_all = P[sample][pi] + start_offset * h * N[sample][pi]
                d_all = D[di]
                t_skip_all = h / np.maximum(np.einsum("ij,ij->i", d_all, N[sample][pi]), 0.2)
                g_vis, g_backend = gpu_spray_visibility_eval(
                    o_all, d_all, t_skip_all, sdf, lo, h, band, lmax, max_steps=int(max_steps), chunk_rays=int(chunk)
                )
                if g_vis is not None and g_backend == "wgpu":
                    vis = g_vis
                    used_gpu = True
        except Exception:
            used_gpu = False
    if not used_gpu:
        for s0 in range(0, len(pi), chunk):
            a, b = pi[s0:s0 + chunk], di[s0:s0 + chunk]
            o = P[sample][a] + start_offset * h * N[sample][a]
            d = D[b]
            # P3 (D10 review): the ray starts just above the surface (a start at p + h n saw a pit from h higher, Omega
            # too large by ~h / depth); hits are ignored until the ray is h above the tangent plane (no self-hits on
            # the SDF / at averaged edge normals)
            t_skip = h / np.maximum(np.einsum("ij,ij->i", d, N[sample][a]), 0.2)
            t = np.zeros(len(a))
            state = np.zeros(len(a), np.int8)                     # 0 running, 1 visible, 2 hit
            act = np.arange(len(a))
            for _ in range(int(max_steps)):
                if not len(act):
                    break
                q = o[act] + t[act, None] * d[act]
                out = np.any((q < lo) | (q > hi), axis=1) | (t[act] > lmax)
                state[act[out]] = 1
                act, q = act[~out], q[~out]
                if not len(act):
                    break
                sv = _sample_grid(sdf, grid, q, cval=1e9)
                sv = np.where(np.abs(sv) > band, sv - h, sv)
                hit = (sv <= 0.25 * h) & (t[act] >= t_skip[act])
                state[act[hit]] = 2
                act, sv = act[~hit], sv[~hit]
                t[act] += np.maximum(sv, 0.5 * h)
            state[act] = 1                                        # step budget exhausted far from the body
            vis[s0:s0 + chunk] = state == 1
    cnt = np.bincount(pi, weights=vis.astype(np.float64), minlength=len(sample))
    omega = np.where(n_in_cone > 0, cnt / np.maximum(n_in_cone, 1), 0.0)
    if len(sample) < len(P):
        _d, nn = cKDTree(P[sample]).query(P, k=1)
        full = omega[nn]
    else:
        full = omega
    A = float(areas.sum()) or 1.0
    mean = float((full * areas).sum()) / A
    return {"spray_visibility_ratio": full.astype(np.float32),
            "spray_thickness_ratio": np.clip(full / mean if mean > 0 else np.zeros_like(full), 0.0, 2.0).astype(np.float32),
            "shadow_area_pct": round(100.0 * float(areas[full < float(shadow_threshold)].sum()) / A, 3),
            "mean_visibility": round(mean, 4), "theta_max_deg": float(theta_max_deg), "n_dirs": int(n_dirs),
            "dirs_in_cone_mean": round(float(n_in_cone.mean()) if len(n_in_cone) else 0.0, 2),
            "rays": int(len(pi)), "sampled_points": int(len(sample)), "time_s": round(time.perf_counter() - t0, 3)}


def _resample_polyline(pl: np.ndarray, step: float) -> np.ndarray:
    pl = np.asarray(pl, dtype=np.float64).reshape(-1, 3)
    if len(pl) < 2:
        return pl
    seg = np.linalg.norm(np.diff(pl, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    n = max(int(np.ceil(s[-1] / max(step, 1e-9))), 1)
    q = np.linspace(0.0, s[-1], n + 1)
    return np.stack([np.interp(q, s, pl[:, k]) for k in range(3)], axis=1)


def geodesic_backing(mesh, ribs: Optional[List[np.ndarray]] = None, envelope_r_mm: float = 10.0,
                     pitch_mm: float = 15.0, strut_r_mm: float = 1.2, max_span_mm: float = 120.0,
                     visibility: Optional[np.ndarray] = None, union: bool = False, h_mm: Optional[float] = None,
                     density_kg_m3: float = 1240.0, spec: Any = None) -> Dict[str, Any]:
    """Light backing mesh for a spray skin: geodesic struts over the skin envelope between neighbouring main ribs.

    Envelope = closing of the skeleton by a ball of `envelope_r_mm` (marching cubes); ribs = `ribs` polylines or
    `spec.strokes` of kind rib / plate / branch (v1 needs one of them). For every pair of ribs closer than
    `max_span_mm`, points every `pitch_mm` on rib A are joined to rib B by the shortest path over the envelope
    (Dijkstra on its edge graph). Struts = capsules of radius `strut_r_mm` (`backing_mesh`; `union=True` merges them
    with the part in manifold3d). Paths with min spray visibility < 0.2 get `needs_reorientation`."""
    import trimesh
    import scipy.sparse as sp
    from scipy.ndimage import distance_transform_edt
    from scipy.sparse.csgraph import dijkstra
    from scipy.spatial import cKDTree

    if ribs is None and spec is not None:
        ribs = [np.asarray(st.points, float) for st in getattr(spec, "strokes", ())
                if getattr(st, "kind", None) in ("rib", "plate", "branch") and len(getattr(st, "points", ())) >= 2]
    if not ribs or len(ribs) < 2:
        raise ValueError("geodesic_backing: podaj co najmniej 2 żebra (ribs) albo spec.strokes z kind rib/plate/branch")
    rE = float(envelope_r_mm)
    ext = float(np.max(mesh.extents))
    h = float(h_mm) if h_mm is not None else (ext + 2.0 * rE) / 128.0
    g = build_grid(mesh, h_mm=h, margin_mm=rE + 3.0 * h)
    dil = g["sdf"] <= rE
    F = distance_transform_edt(dil) * h - rE
    if not (F > 0).any():
        raise ValueError("geodesic_backing: obwiednia pusta (envelope_r_mm za małe?)")
    env = _mc_mesh(F, g)
    V = np.asarray(env.vertices)
    e = np.asarray(env.edges_unique)
    w = np.asarray(env.edges_unique_length)
    G = sp.coo_matrix((w, (e[:, 0], e[:, 1])), shape=(len(V), len(V))).tocsr()
    tree = cKDTree(V)
    ribs = [np.asarray(r_, dtype=np.float64).reshape(-1, 3) for r_ in ribs]
    dense = [_resample_polyline(r_, h) for r_ in ribs]
    vis_tree = cKDTree(np.asarray(mesh.vertices)) if visibility is not None else None
    paths: List[Dict[str, Any]] = []
    for i in range(len(ribs)):
        for j in range(i + 1, len(ribs)):
            dmin = float(cKDTree(dense[j]).query(dense[i], k=1)[0].min())
            if dmin >= float(max_span_mm):
                continue
            src_pts = _resample_polyline(ribs[i], float(pitch_mm))
            src = np.unique(tree.query(src_pts, k=1)[1])
            tgt = np.unique(tree.query(dense[j], k=1)[1])
            dist, pred = dijkstra(G, directed=False, indices=src, return_predecessors=True,
                                  limit=1.5 * float(max_span_mm))
            for row, sv in enumerate(src):
                dt = dist[row, tgt]
                if not np.isfinite(dt).any():
                    continue
                k = int(tgt[int(np.argmin(dt))])
                chain = [k]
                while chain[-1] != sv and pred[row, chain[-1]] >= 0:
                    chain.append(int(pred[row, chain[-1]]))
                pts = V[chain[::-1]]
                row_d: Dict[str, Any] = {"ribs": [i, j], "length_mm": round(float(dist[row, k]), 3),
                                         "points": pts}
                if vis_tree is not None:
                    om = float(np.asarray(visibility)[vis_tree.query(pts, k=1)[1]].min())
                    row_d["omega_path"] = round(om, 3)
                    row_d["needs_reorientation"] = bool(om < 0.2)
                paths.append(row_d)
    caps = []
    for pth in paths:
        pts = _resample_polyline(pth["points"], max(2.0 * float(strut_r_mm), h))
        for a, b in zip(pts[:-1], pts[1:]):
            if np.linalg.norm(b - a) > 1e-9:
                caps.append(trimesh.creation.capsule(height=float(np.linalg.norm(b - a)), radius=float(strut_r_mm),
                                                     count=[8, 8]).apply_transform(_segment_transform(a, b)))
    backing = trimesh.util.concatenate(caps) if caps else trimesh.Trimesh()
    total = float(sum(p_["length_mm"] for p_ in paths))
    res: Dict[str, Any] = {
        "paths": paths, "backing_length_mm": round(total, 3), "backing_mesh": backing, "envelope_mesh": env,
        "backing_mass_g": round(total * np.pi * float(strut_r_mm) ** 2 * float(density_kg_m3) * 1e-6, 3),
        "note": "kropla nie pełznie po geodezyjnej: ścieżka to tor pręta podkładu, nie spływu",
    }
    if union and caps:
        from biotopo.engine.precision import manifold_to_trimesh, trimesh_to_manifold

        import manifold3d as mf

        parts = [trimesh_to_manifold(mesh)] + [trimesh_to_manifold(c) for c in caps]
        if all(p_ is not None for p_ in parts):
            res["mesh"] = manifold_to_trimesh(mf.Manifold.batch_boolean(parts, mf.OpType.Add))
        else:
            res["warning"] = "unia manifold3d niemożliwa (siatka nie jest zamknięta) — zwrócono osobne backing_mesh"
    return res


def _segment_transform(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Transform of a z-aligned primitive centred at 0 onto the segment a-b."""
    d = (b - a) / np.linalg.norm(b - a)
    T = _rot4(rotation_to_z(d).T)
    T[:3, 3] = 0.5 * (a + b)
    return T


# ------------------------------------------------------------------------------------------- facade
PROCESSES = ("electroplating", "dip_coating", "spray_skin")
DIP_MODES = ("dip_strut_coat", "dip_membrane_bridge")


def _axis_permutation(R: np.ndarray) -> bool:
    """True when the rotation only permutes / flips the axes (grid planes stay parallel to the part's planes)."""
    a = np.abs(np.asarray(R, dtype=np.float64))
    return bool(np.all((a < 1e-9) | (np.abs(a - 1.0) < 1e-9)))


def _off_axis_thin_walls(mesh, grid: Dict[str, Any], d_bridge_mm: float, tilt_deg: float = 8.0,
                         join_deg: float = 2.0, flat_deg: float = 6.0) -> Dict[str, Any]:
    """Review 3: are there broad, flat, thin walls whose normal is more than `tilt_deg` away from every axis of the
    window grid? The window detection of `find_bridging_windows` is blind to them (the balls from both faces cover
    a hole of a plate thinner than d_bridge, and the closed-section source only sees walls parallel to a grid
    plane), so 'no window found' is not a proof there.

    Planar patch = faces joined over edges whose dihedral angle <= `join_deg`, with the area-weighted mean normal
    within `flat_deg` of every face normal, more than `tilt_deg` from the nearest grid axis, area >= (1.5 d_bridge)^2
    and the smaller in-plane extent >= 1.5 d_bridge (a rod, a strut or a narrow bar is not a wall). It is thin when
    the solid along the inward normal ends within d_bridge (ray march in the grid, area-weighted sample of <= 96
    face centres, >= half of them). Smooth curved shells and meshes without flat facets (marching cubes) are not
    flat patches and are not seen by this check."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    db = float(d_bridge_mm)
    R = np.asarray(grid["R"], dtype=np.float64)
    h = float(grid["h"])
    out: Dict[str, Any] = {"reliable": True, "code": None, "tilt_deg_threshold": float(tilt_deg), "patches": []}
    F = len(mesh.faces)
    if F < 4:
        return out
    n = np.asarray(mesh.face_normals, dtype=np.float64) @ R.T
    A = np.asarray(mesh.area_faces, dtype=np.float64)
    c_tilt = float(np.cos(np.radians(tilt_deg)))
    off = (np.max(np.abs(n), axis=1) < c_tilt) & (A > 0.0)
    if not off.any():
        return out
    adj = np.asarray(mesh.face_adjacency)
    ang = np.asarray(mesh.face_adjacency_angles)
    ok = (ang <= np.radians(join_deg)) & off[adj[:, 0]] & off[adj[:, 1]]
    a, b = adj[ok, 0], adj[ok, 1]
    g = coo_matrix((np.ones(len(a)), (a, b)), shape=(F, F))
    _nc, lab = connected_components(g, directed=False)
    idx = np.flatnonzero(off)
    order = idx[np.argsort(lab[idx], kind="stable")]
    cuts = np.flatnonzero(np.diff(lab[order])) + 1
    cen = np.asarray(mesh.triangles_center, dtype=np.float64) @ R.T
    solid = grid["solid"].astype(np.float32)
    c_flat = float(np.cos(np.radians(flat_deg)))
    for grp in np.split(order, cuts):
        area = float(A[grp].sum())
        if area < (1.5 * db) ** 2:
            continue
        m = (A[grp, None] * n[grp]).sum(0)
        rm = float(np.linalg.norm(m))
        if rm < c_flat * area:
            continue
        m = m / rm
        if np.min(n[grp] @ m) < c_flat:
            continue
        u = np.cross(m, [1.0, 0.0, 0.0] if abs(m[0]) < 0.9 else [0.0, 1.0, 0.0])
        u /= np.linalg.norm(u)
        v = np.cross(m, u)
        pc = cen[grp] - np.average(cen[grp], axis=0, weights=A[grp])
        co = np.cov(np.stack([pc @ u, pc @ v]), aweights=A[grp])
        if float(np.sqrt(12.0 * max(np.linalg.eigvalsh(co)[0], 0.0))) < 1.5 * db:
            continue
        pick = grp[np.argsort(-A[grp], kind="stable")[:96]] if len(grp) > 96 else grp
        s = np.arange(0.5, db / h + 1.0, 0.5) * h
        pts = cen[pick, None, :] - n[pick, None, :] * s[None, :, None]
        val = _sample_grid(solid, grid, pts.reshape(-1, 3), cval=0.0).reshape(len(pick), len(s))
        ends = (val < 0.5) & (s[None, :] < db)
        thin = float(np.mean(ends.any(axis=1)))
        if thin >= 0.5:
            out["patches"].append({"area_mm2": round(area, 2), "tilt_deg": round(float(np.degrees(np.arccos(
                min(1.0, float(np.max(np.abs(m))))))), 1), "thin_share": round(thin, 2)})
    if out["patches"]:
        out["reliable"] = False
        out["code"] = "WINDOWS_OFF_AXIS"
    return out


def _public(d: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in d.items() if not k.startswith("_") and not isinstance(v, np.ndarray)}


def run_coating_audit(mesh, process: str, params: Optional[Dict[str, Any]] = None, spec: Any = None) -> Dict[str, Any]:
    """One entry point for API / MCP / UI. process in {'electroplating', 'dip_coating', 'spray_skin'}; for dip
    coating params['dip_mode'] in {'dip_strut_coat', 'dip_membrane_bridge'}.

    Returns {process, ok, checks{...}, maps{vertex: {name: float32 (V,)}, face: {...}}, meshes{...}, grid{...},
    coating_for_final_check{...}, warnings[], not_modelled[], time_s}. Vertex maps follow mesh.vertices of the INPUT
    mesh (or of meshes['part'] when a modifier changed the part, e.g. the cathode ear). `ok` is True / False, or None
    (not assessed) for dip_strut_coat that found no failure on a grid coarser than d_bridge/6 or with thin, flat walls
    tilted away from the grid axes (warning WINDOWS_OFF_AXIS, `checks.windows_reliability`); dip coating adds
    `resolution_ok` on the top level."""
    t0 = time.perf_counter()
    p = dict(params or {})
    process = str(process or "").strip().lower()
    if process not in PROCESSES:
        raise ValueError(f"process: '{process}' (dozwolone: {', '.join(PROCESSES)})")
    if mesh is None or len(getattr(mesh, "faces", ())) == 0:
        raise ValueError("Pusta siatka — brak geometrii do audytu powłoki.")
    up = p.get("hang_dir", p.get("up", (0.0, 0.0, 1.0)))
    ext = float(np.max(mesh.extents))
    max_cells = int(p.get("max_cells", MAX_CELLS_DEFAULT))
    warnings: List[str] = []
    out: Dict[str, Any] = {"process": process, "checks": {}, "maps": {"vertex": {}, "face": {}}, "meshes": {},
                           "warnings": warnings, "not_modelled": []}
    material = p.get("material")
    t_nom = p.get("t_nom_mm")
    if process == "electroplating":
        part = mesh
        if p.get("add_cathode_ear"):
            ear = add_cathode_ear(mesh, hang_dir=up, ring_r_mm=float(p.get("ear_ring_r_mm", 6.0)),
                                  wire_r_mm=float(p.get("ear_wire_r_mm", 1.5)))
            part = ear["mesh"]
            out["meshes"]["part"] = part
            out["checks"]["cathode_ear"] = ear["audit"]
            if "warning" in ear:
                warnings.append(ear["warning"])
        gap = float(p.get("anode_gap_mm") or max(10.0, 0.5 * ext))
        g = build_grid(part, h_mm=p.get("h_mm"), margin_mm=gap, up=up, max_cells=max_cells,
                       max_cells_axis=int(p.get("max_cells_axis", 96)))
        if g["h"] > 2.0:
            warnings.append(f"Krok siatki {g['h']:.2f} mm: kanały węższe niż ~{3 * g['h']:.1f} mm nie są rozdzielone.")
        sol = solve_plating_potential(g, anode=p.get("anode", "box"), bath_top=p.get("bath_top", "free"))
        tm = plating_thickness_map(part, g, sol["phi"])
        sharp = audit_sharp_nodes(part, float(p.get("r_min_mm", 1.5)))
        gas = audit_gas_traps(g, mesh=part)
        out["checks"].update(
            current={k: tm[k] for k in ("r_max", "thin_area_pct", "burn_area_pct", "gap_points",
                                        "mean_dphi_dn_per_mm", "note")} | {
                "solver": {k: sol[k] for k in ("unknowns", "method", "iterations", "rel_residual", "time_s")},
                "isolated_electrolyte_mm3": sol["isolated_electrolyte_mm3"]},
            sharp_nodes={k: sharp[k] for k in ("ok", "r_min_required_mm", "sharp_convex_area_pct", "patches",
                                                "fit_radius_mm", "unassessed_area_pct", "fit_edge_mm",
                                                "evaluated_vertices", "resolution_note") if k in sharp},
            gas_traps={k: gas[k] for k in ("ok", "trap_volume_mm3", "components", "isolated_electrolyte_mm3",
                                           "h2_trap_area_pct")},
        )
        out["maps"]["vertex"]["coating_thickness_ratio"] = tm["coating_thickness_ratio"]
        out["maps"]["vertex"]["r_min_mm"] = r_min_ui_map(sharp["r_min_mm"])
        if "resolution_note" in sharp:
            warnings.append("R_min: " + sharp["resolution_note"])
        out["ok"] = bool(sharp["ok"] and gas["ok"])
        out["not_modelled"] += ["rozkład wtórny/trzeciorzędny prądu (Wa, transport masy)",
                                "przewodząca farba/metalizacja chemiczna w cieniu natrysku (patrz spray_skin)"]
        mat_id = material or "cu_acid_electroplated"
        ratio = tm["coating_thickness_ratio"]
        part_for_fc = part
    elif process == "dip_coating":
        mode = str(p.get("dip_mode", "dip_strut_coat"))
        if mode not in DIP_MODES:
            raise ValueError(f"dip_mode: '{mode}' (dozwolone: {', '.join(DIP_MODES)})")
        bath = p.get("bath", "epoxy_2k")
        bath_d = BATH_DEFAULTS[bath] if isinstance(bath, str) else dict(bath)
        db = float(p.get("bridge_d_mm") or capillary_bridge_diameter_mm(bath_d["surface_tension_n_m"],
                                                                          bath_d["liquid_density_kg_m3"]))
        h = p.get("h_mm")
        if h is None:
            h0 = max(db / 6.0, (ext + 2.0 * db) / float(p.get("max_cells_axis", 160)))
            h = fit_h_to_cells(mesh, h0, lambda hh: db + 3.0 * hh, up=up, max_cells=max_cells)
            if h > h0 * (1.0 + 1e-9):
                warnings.append(f"Kąpiel: krok siatki zwiększony z {h0:.3f} do {h:.3f} mm, żeby zmieścić się w limicie "
                                f"{max_cells} komórek (max_cells); okna węższe niż ~3 h = {3 * h:.2f} mm są niepewne.")
        g = build_grid(mesh, h_mm=float(h), margin_mm=db + 3.0 * float(h), up=up, max_cells=max_cells)
        gw, w_frame = g, "hang_dir"
        if not _axis_permutation(g["R"]):
            # windows do not depend on the hanging direction; their thin-wall sections need the grid planes along
            # the axes of the part (N1 of review 2), so an oblique hang_dir gets a second grid in the part frame
            try:
                gw = build_grid(mesh, h_mm=float(h), margin_mm=db + 3.0 * float(h), up=(0.0, 0.0, 1.0),
                                max_cells=max_cells)
                w_frame = "part"
            except ValueError:
                warnings.append("Kąpiel: okna liczone w siatce obróconej do hang_dir (siatka w układzie części "
                                "przekracza max_cells); okna w cienkich ściankach mogą zostać pominięte.")
        W = find_bridging_windows(gw, db, zones=p.get("membrane_zones"))
        off_axis = _off_axis_thin_walls(mesh, gw, db)
        if not off_axis["reliable"]:
            warnings.append("WINDOWS_OFF_AXIS: cienkie ścianki pochylone względem osi siatki "
                            f"({len(off_axis['patches'])} płatów, największy {max(q['area_mm2'] for q in off_axis['patches']):.0f} mm²): "
                            "okna w nich mogą zostać pominięte, brak okien nie jest dowodem. Obróć część tak, by "
                            "ścianki leżały w osiach (płaszczyzny x/y/z) i powtórz audyt.")
        if not W["resolution_ok"]:
            warnings.append(f"h = {g['h']:.2f} mm > d_bridge/6 = {db / 6.0:.2f} mm: średnice okien niepewne.")
        dr = audit_drainage(g, d_bridge_mm=db)
        film = None
        if "viscosity_pa_s" in bath_d:
            film = lld_film_thickness_mm(bath_d["viscosity_pa_s"], float(p.get("withdraw_mm_s", 2.0)),
                                         bath_d["surface_tension_n_m"], bath_d["liquid_density_kg_m3"])
        wins = [_public(w) for w in W["windows"] if w["kind"] == "window"]
        out["checks"].update(
            d_bridge_mm=round(db, 4), dip_mode=mode, film=film,
            bridged_windows=wins,
            pocket_fill=[_public(w) for w in W["windows"] if w["kind"] == "pocket_fill"],
            sealed_channels=[_public(w) for w in W["windows"] if w["kind"] == "sealed_channel"],
            drainage={k: dr[k] for k in ("ok", "retained_volume_mm3", "components", "sealed_void_mm3")},
            windows_reliability=off_axis,
        )
        if mode == "dip_membrane_bridge":
            mb = build_membranes(mesh, gw, W, zones=p.get("membrane_zones"),
                                 t_membrane_mm=(film or {}).get("film_mm"))
            out["meshes"].update(membrane_mesh=mb["membrane_mesh"], combined_mesh=mb["combined_mesh"])
            out["maps"]["face"]["membrane_face_mask"] = mb["membrane_face_mask"]
            out["checks"]["membranes"] = {"membrane_area_mm2": mb["membrane_area_mm2"], "count": len(mb["membranes"]),
                                          "membranes": mb["membranes"], "membrane_t_mm": mb["membrane_t_mm"]}
            out["ok"] = bool(dr["ok"])
            out["not_modelled"].append("trwałość błon (odciek, żelowanie): kryterium Bonda to tylko statyka")
        else:
            out["ok"] = bool(not wins and dr["ok"])
            if out["ok"] and not off_axis["reliable"]:
                out["ok"] = None            # review 3: tilted thin walls - 'no window found' is not a proof
                warnings.append("Kąpiel: ok=None (nieocenione) — WINDOWS_OFF_AXIS, patrz wyżej.")
            if out["ok"] and not W["resolution_ok"]:
                # remark 1 of review 2: no window found on a grid too coarse to resolve them is not a pass
                out["ok"] = None
                warnings.append("Kąpiel: ok=None (nieocenione) — przy h > d_bridge/6 brak okien nie jest dowodem; "
                                "podaj h_mm ≤ d_bridge/6 (i max_cells) albo sprawdź okna w mniejszym fragmencie.")
        out["resolution_ok"] = bool(W["resolution_ok"])
        out["not_modelled"].append("tiksotropia i kąt zwilżania (zakładane θ ≲ 30°)")
        mat_id = material or "epoxy_2k_dip"
        ratio = np.ones(len(mesh.vertices), dtype=np.float32)
        part_for_fc = mesh
    else:
        h = p.get("h_mm") or max(ext / float(p.get("max_cells_axis", 96)), 1e-3)
        g = build_grid(mesh, h_mm=float(h), margin_mm=3.0 * float(h), max_cells=max_cells)
        sv = spray_visibility(mesh, g, theta_max_deg=float(p.get("theta_max_deg", 55.0)),
                              n_dirs=int(p.get("n_dirs", 256)), access_cone=p.get("access_cone"),
                              max_samples=int(p.get("max_samples", 8000)))
        out["maps"]["vertex"]["spray_visibility_ratio"] = sv["spray_visibility_ratio"]
        out["maps"]["vertex"]["spray_thickness_ratio"] = sv["spray_thickness_ratio"]
        out["checks"]["spray"] = {k: sv[k] for k in ("shadow_area_pct", "mean_visibility", "theta_max_deg", "n_dirs",
                                                     "dirs_in_cone_mean", "rays", "sampled_points", "time_s")}
        max_shadow = float(p.get("max_shadow_pct", 5.0))
        out["ok"] = bool(sv["shadow_area_pct"] <= max_shadow)
        if p.get("backing"):
            bk = geodesic_backing(mesh, ribs=p.get("ribs"), envelope_r_mm=float(p.get("envelope_r_mm", 10.0)),
                                  pitch_mm=float(p.get("pitch_mm", 15.0)), strut_r_mm=float(p.get("strut_r_mm", 1.2)),
                                  visibility=sv["spray_visibility_ratio"], spec=spec)
            out["meshes"]["backing_mesh"] = bk["backing_mesh"]
            out["checks"]["backing"] = {"backing_length_mm": bk["backing_length_mm"],
                                        "backing_mass_g": bk["backing_mass_g"],
                                        "paths": [{k: v for k, v in q.items() if k != "points"} for q in bk["paths"]]}
        out["not_modelled"] += ["dysza bliska (pętla po pozycjach dyszy)", "odbicia i overspray"]
        mat_id = material or "polyurea_spray"
        ratio = sv["spray_thickness_ratio"]
        part_for_fc = mesh
    mat = resolve_coating_material(mat_id)
    out["coating_for_final_check"] = {
        "material_id": mat.get("id"), "process": process,
        "t_nom_mm": float(t_nom if t_nom is not None else mat.get("t_nom_mm", 0.05)),
        "thickness_ratio_vertex": np.asarray(ratio, dtype=np.float32),
    }
    if part_for_fc is not mesh:
        out["coating_for_final_check"]["note"] = "mapa dotyczy meshes['part'] (część z uchem)"
    out["grid"] = {"h_mm": float(g["h"]), "shape": list(g["shape"]), "up": list(map(float, np.asarray(up, float)))}
    if process == "dip_coating":
        out["grid"]["windows_frame"] = w_frame
    out["time_s"] = round(time.perf_counter() - t0, 3)
    return out


# ------------------------------------------------------------------------------------------- coating in final_check
_CORN = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=np.float64)


def hex8_shape(xi: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Trilinear shape functions N (P, 8) and dN/dxi (P, 8, 3) of the unit cube at local xi in [0, 1]^3, node order
    of `fem.CORNERS` (same as fem._strain_displacement(2 xi - 1))."""
    xi = np.asarray(xi, dtype=np.float64)
    f = _CORN[None, :, :] * xi[:, None, :] + (1.0 - _CORN[None, :, :]) * (1.0 - xi[:, None, :])   # (P, 8, 3)
    df = (2.0 * _CORN - 1.0)[None, :, :]
    N = f.prod(axis=2)
    dN = np.empty(f.shape)
    dN[..., 0] = df[..., 0] * f[..., 1] * f[..., 2]
    dN[..., 1] = f[..., 0] * df[..., 1] * f[..., 2]
    dN[..., 2] = f[..., 0] * f[..., 1] * df[..., 2]
    return N, dN


def hex8_B(xi: np.ndarray, h: float) -> np.ndarray:
    """Strain-displacement (P, 6, 24) at local xi of a cube with edge h; Voigt order xx, yy, zz, xy, yz, zx with
    engineering shear (fem.py convention)."""
    _N, dN = hex8_shape(xi)
    dN = dN / float(h)
    P = len(dN)
    B = np.zeros((P, 6, 24))
    for i in range(8):
        c = 3 * i
        dx, dy, dz = dN[:, i, 0], dN[:, i, 1], dN[:, i, 2]
        B[:, 0, c] = dx
        B[:, 1, c + 1] = dy
        B[:, 2, c + 2] = dz
        B[:, 3, c], B[:, 3, c + 1] = dy, dx
        B[:, 4, c + 1], B[:, 4, c + 2] = dz, dy
        B[:, 5, c], B[:, 5, c + 2] = dz, dx
    return B


_VOIGT = ((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (2, 0))


def _voigt_to_tensor(v: np.ndarray, strain: bool) -> np.ndarray:
    T = np.zeros(v.shape[:-1] + (3, 3))
    for k, (i, j) in enumerate(_VOIGT):
        val = v[..., k] * (0.5 if (strain and i != j) else 1.0)
        T[..., i, j] = val
        T[..., j, i] = val
    return T


def _tensor_to_voigt(T: np.ndarray) -> np.ndarray:
    return np.stack([T[..., i, j] for i, j in _VOIGT], axis=-1)


def membrane_C(n: np.ndarray, E: float, nu: float) -> np.ndarray:
    """(P, 6, 6) plane-stress stiffness of a membrane in the tangent plane of n (Voigt, engineering shear):
    sigma = E/(1 - nu^2) [nu tr(P eps P) P + (1 - nu) P eps P], P = I - n n^T."""
    n = np.asarray(n, dtype=np.float64)
    n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
    Pm = np.eye(3)[None] - n[:, :, None] * n[:, None, :]
    C = np.zeros((len(n), 6, 6))
    c0 = float(E) / (1.0 - float(nu) ** 2)
    for k in range(6):
        e = np.zeros(6)
        e[k] = 1.0
        eps = _voigt_to_tensor(e, strain=True)
        PeP = Pm @ eps @ Pm
        tr = np.trace(PeP, axis1=1, axis2=2)
        sig = c0 * (float(nu) * tr[:, None, None] * Pm + (1.0 - float(nu)) * PeP)
        C[:, :, k] = _tensor_to_voigt(sig)
    return C


def _clip_triangles_to_grid(tri: np.ndarray, fid: np.ndarray, origin: np.ndarray, h: float,
                            max_pass: int = 64) -> Tuple[np.ndarray, np.ndarray]:
    """Split a triangle soup (n, 3, 3) by every grid plane origin + k h (x, then y, then z) so that each piece lies in
    one voxel cell. A crossing triangle is cut at its first grid plane into 3 triangles (orientation kept); repeated
    until nothing crosses. Exact areas per cell (centroid assignment of uncut triangles mixes cells)."""
    tri = np.asarray(tri, dtype=np.float64)
    fid = np.asarray(fid, dtype=np.int64)
    eps = 1e-9 * float(h)
    for ax in range(3):
        for _ in range(max_pass):
            c_lo = tri[:, :, ax].min(axis=1)
            c_hi = tri[:, :, ax].max(axis=1)
            k_plane = np.floor((c_lo - origin[ax] + eps) / h) + 1.0
            plane = origin[ax] + k_plane * h
            cross = (c_lo < plane - eps) & (c_hi > plane + eps)
            if not cross.any():
                break
            T = tri[cross]
            sv = T[:, :, ax] - plane[cross][:, None]
            above = sv > 0.0
            n_above = above.sum(axis=1)
            # lone vertex: the only one above (n_above == 1) or the only one below (n_above == 2)
            lone = np.where(n_above == 1, np.argmax(above, axis=1), np.argmax(~above, axis=1))
            r = np.arange(len(T))
            i0, i1, i2 = lone, (lone + 1) % 3, (lone + 2) % 3
            A, B, C = T[r, i0], T[r, i1], T[r, i2]
            sA, sB, sC = sv[r, i0], sv[r, i1], sv[r, i2]
            P = A + (B - A) * (sA / (sA - sB))[:, None]
            Q = A + (C - A) * (sA / (sA - sC))[:, None]
            new = np.concatenate([np.stack([A, P, Q], 1), np.stack([P, B, C], 1), np.stack([P, C, Q], 1)])
            tri = np.concatenate([tri[~cross], new])
            fid = np.concatenate([fid[~cross], np.tile(fid[cross], 3)])
    return tri, fid


def _sample_surface(mesh, h_geo: float, origin: Optional[np.ndarray] = None, sub: int = 2) -> Dict[str, np.ndarray]:
    """Surface pieces of the coating: the mesh is subdivided to edges <= h and cut along the planes origin + k h / sub
    (sub = 2: each piece in one octant of one element, exact area per element and per octant); one point per piece
    at its centroid, with area, normal, original face and barycentric coordinates in that face. The pieces are
    merged per (element, octant, normal class) in coating_fem_setup (P4 of the D10 review: the old second
    subdivision to 0.75 h gave ~47 points / mm^2 at h = 1 and grew with the triangle count of the STL)."""
    import trimesh

    V0 = np.asarray(mesh.vertices, dtype=np.float64)
    F0 = np.asarray(mesh.faces, dtype=np.int64)
    v, f, idx = trimesh.remesh.subdivide_to_size(V0, F0, max_edge=float(h_geo), max_iter=24, return_index=True)
    tri, fid = v[f], np.asarray(idx, dtype=np.int64)
    if origin is not None:
        tri, fid = _clip_triangles_to_grid(tri, fid, np.asarray(origin, dtype=np.float64), float(h_geo) / int(sub))
    c = tri.mean(axis=1)
    cr = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    a = 0.5 * np.linalg.norm(cr, axis=1)
    ok = a > 1e-14 * float(h_geo) ** 2
    n = cr[ok] / (2.0 * a[ok, None])
    bary = trimesh.triangles.points_to_barycentric(V0[F0[fid[ok]]], c[ok])
    return {"p": c[ok], "area": a[ok], "n": n, "face": fid[ok], "bary": bary, "tri": tri[ok]}


_NORMAL_CLASSES = None


def _normal_class(n: np.ndarray) -> np.ndarray:
    """Nearest of the 26 directions of a cube (faces, edges, corners): sides of a sharp edge stay apart."""
    global _NORMAL_CLASSES
    if _NORMAL_CLASSES is None:
        d = np.array([(i, j, k) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1) if (i, j, k) != (0, 0, 0)],
                     dtype=np.float64)
        _NORMAL_CLASSES = d / np.linalg.norm(d, axis=1, keepdims=True)
    return np.argmax(np.asarray(n) @ _NORMAL_CLASSES.T, axis=1)


def _merge_samples(e: np.ndarray, xi: np.ndarray, n: np.ndarray, p: np.ndarray, A: np.ndarray, t: np.ndarray,
                   delta: np.ndarray, coated: np.ndarray) -> Dict[str, np.ndarray]:
    """One quadrature point per (element, octant of xi, normal class, coated): area-weighted centroid, xi, normal
    and delta, summed area, t = sum(t A) / sum(A). Element areas are kept exactly; 4 points per coated element face
    (a 2x2 rule: no hourglass), so EA (uniform strain) is exact and the count follows h, not the STL."""
    octant = ((xi[:, 0] >= 0.5).astype(np.int64) + 2 * (xi[:, 1] >= 0.5) + 4 * (xi[:, 2] >= 0.5))
    key = ((e.astype(np.int64) * 8 + octant) * 26 + _normal_class(n)) * 2 + coated.astype(np.int64)
    uk, inv = np.unique(key, return_inverse=True)
    G = len(uk)
    Asum = np.bincount(inv, weights=A, minlength=G)
    Aw = np.maximum(Asum, 1e-300)

    def avg(x):
        return np.stack([np.bincount(inv, weights=A * x[:, d], minlength=G) for d in range(x.shape[1])], 1) / Aw[:, None]

    nm = avg(n)
    nm /= np.maximum(np.linalg.norm(nm, axis=1, keepdims=True), 1e-300)
    first = np.zeros(G, dtype=np.int64)
    first[inv[::-1]] = np.arange(len(inv))[::-1]
    return {"inv": inv, "e": e[first], "xi": np.clip(avg(xi), 0.0, 1.0), "n": nm, "p": avg(p), "A": Asum,
            "t": np.bincount(inv, weights=A * t, minlength=G) / Aw,
            "delta": np.bincount(inv, weights=A * delta, minlength=G) / Aw, "coated": coated[first]}


def _coating_ratio(coating: Dict[str, Any], mesh, S: Dict[str, np.ndarray]) -> np.ndarray:
    nv, nf = len(mesh.vertices), len(mesh.faces)
    rv = coating.get("thickness_ratio_vertex")
    rf = coating.get("thickness_ratio_face")
    fn = coating.get("thickness_ratio_fn")
    if fn is not None:
        return np.asarray(fn(S["p"], S["n"]), dtype=np.float64).reshape(-1)
    if rf is not None:
        rf = np.asarray(rf, dtype=np.float64).reshape(-1)
        if len(rf) != nf:
            raise ValueError(f"coating.thickness_ratio_face: {len(rf)} wartości, siatka ma {nf} ścian")
        return rf[S["face"]]
    if rv is not None:
        rv = np.asarray(rv, dtype=np.float64).reshape(-1)
        pts = coating.get("thickness_ratio_points")
        if pts is not None:                       # map from another mesh (e.g. before cast_part) by nearest point
            from scipy.spatial import cKDTree

            pts = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
            if len(pts) != len(rv):
                raise ValueError("coating.thickness_ratio_points i thickness_ratio_vertex mają różne długości")
            return rv[cKDTree(pts).query(S["p"], k=1)[1]]
        if len(rv) != nv:
            raise ValueError(f"coating.thickness_ratio_vertex: {len(rv)} wartości, siatka ma {nv} wierzchołków "
                             f"(podaj thickness_ratio_points dla innej siatki)")
        F0 = np.asarray(mesh.faces)[S["face"]]
        return (rv[F0] * S["bary"]).sum(axis=1)
    return np.ones(len(S["p"]))


def parse_coating(coating: Any) -> Dict[str, Any]:
    """Validate the `coating` argument of run_final_check (raises ValueError)."""
    if not isinstance(coating, dict):
        if hasattr(coating, "model_dump"):
            coating = coating.model_dump()
        else:
            raise ValueError("coating: oczekiwano słownika {material_id | E_mpa..., t_nom_mm, ...}")
    c = dict(coating)
    mat_src = c.get("material", c.get("material_id"))
    mat_arg: Union[str, Dict[str, Any]] = c if mat_src is None or any(k in c for k in _MAT_KEYS) else str(mat_src)
    if isinstance(mat_arg, dict) and mat_src is not None:
        mat_arg = dict(mat_arg, material_id=mat_src)
    mat = resolve_coating_material(mat_arg)
    for k in ("adhesion_mpa", "residual_stress_mpa", "allowable_mpa"):
        if c.get(k) is not None:
            mat[k] = float(c[k])
    t = c.get("t_nom_mm", mat.get("t_nom_mm"))
    try:
        t = float(t)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"coating.t_nom_mm musi być liczbą (podano {t!r})") from exc
    if not (np.isfinite(t) and t > 0.0):
        raise ValueError(f"coating.t_nom_mm musi być > 0 (podano {t})")
    ed = c.get("embed_depth", "auto")
    if ed != "auto":
        try:
            ed = float(ed)
        except (TypeError, ValueError) as exc:
            raise ValueError("coating.embed_depth: 'auto' albo liczba (w krokach siatki h)") from exc
        if not (0.0 <= ed <= 1.0):
            raise ValueError("coating.embed_depth musi być w [0, 1] (ułamek h)")
    return {"mat": mat, "t_nom_mm": t, "embed_depth": ed, "raw": c,
            "return_fields": bool(c.get("return_fields", False))}


def coating_fem_setup(fem, solid: np.ndarray, origin: np.ndarray, mesh, coating: Dict[str, Any],
                      chunk: int = 20_000) -> Dict[str, Any]:
    """Embedded membrane: every surface sample p (area A, normal n, thickness t = t_nom ratio) adds
    t A B(xi)^T C_m(n) B(xi) to the element that contains p - delta n (delta = 0 on axis-aligned faces, h/2
    otherwise, `embed_depth`). Returns the per-element blocks (fem.extra_K), the nodal coating mass [kg] and the
    point data for the stress report. Physical area / mass use the real element edge (fem.h = h_geo * scale)."""
    from scipy.ndimage import distance_transform_edt

    cfg = parse_coating(coating) if "mat" not in coating else coating
    mat = cfg["mat"]
    hg, hr, sc = float(fem.h_geo), float(fem.h), float(fem.scale)
    S = _sample_surface(mesh, hg, origin=np.asarray(origin, dtype=np.float64))
    ratio = _coating_ratio(cfg["raw"], mesh, S)
    if len(ratio) != len(S["p"]) or not np.all(np.isfinite(ratio)) or ratio.min() < 0.0:
        raise ValueError("coating: mapa grubości musi być skończona i >= 0")
    t_all = cfg["t_nom_mm"] * ratio
    coated = t_all > 0.0
    n = S["n"]
    if cfg["embed_depth"] == "auto":
        delta = np.where(np.abs(n).max(axis=1) >= 0.95, 0.0, 0.5 * hg)
    else:
        delta = np.full(len(n), float(cfg["embed_depth"]) * hg)
    q = S["p"] - (delta + 1e-7 * hg)[:, None] * n
    ijk = np.floor((q - origin) / hg).astype(np.int64)
    shp = np.asarray(solid.shape)
    eid = np.full(solid.shape, -1, dtype=np.int64)
    eid[tuple(fem.el.T)] = np.arange(fem.nel)
    inb = np.all((ijk >= 0) & (ijk < shp), axis=1)
    e = np.full(len(q), -1, dtype=np.int64)
    e[inb] = eid[tuple(ijk[inb].T)]
    miss = e < 0
    if miss.any():                                  # nearest element (clipped xi = no extrapolation)
        _d, ind = distance_transform_edt(eid < 0, return_indices=True)
        cl = np.clip(ijk[miss], 0, shp - 1)
        near = ind[:, cl[:, 0], cl[:, 1], cl[:, 2]].T
        ijk[miss] = near
        e[miss] = eid[tuple(near.T)]
    xi = np.clip((q - (origin + ijk * hg)) / hg, 0.0, 1.0)
    raw_points = int(len(q))
    okE = e >= 0
    Mg = _merge_samples(e[okE], xi[okE], n[okE], S["p"][okE], S["area"][okE], t_all[okE], delta[okE], coated[okE])
    # W1 of review 2: box (in xi) of the coated pieces of every merged point, from the piece vertices; the reported
    # stress is the worst of its corners (the in-plane field of a Hex8 face is bilinear, von Mises convex: the max
    # over the box is at a corner, so the peak is never lower than at any pre-merge piece of the same element)
    G = len(Mg["e"])
    xv = (S["tri"][okE] - ((delta[okE] + 1e-7 * hg)[:, None] * n[okE])[:, None, :]
          - (origin + ijk[okE] * hg)[:, None, :]) / hg
    xv = np.clip(xv, 0.0, 1.0)
    xi_lo = np.full((G, 3), np.inf)
    xi_hi = np.full((G, 3), -np.inf)
    np.minimum.at(xi_lo, Mg["inv"], xv.min(axis=1))
    np.maximum.at(xi_hi, Mg["inv"], xv.max(axis=1))
    del xv, S
    e, xi, n, t_all, delta, coated = Mg["e"], Mg["xi"], Mg["n"], Mg["t"], Mg["delta"], Mg["coated"]
    S = {"p": Mg["p"], "area": Mg["A"]}
    del Mg
    A_real = S["area"] * sc * sc
    keep = np.flatnonzero(coated & (e >= 0))
    C = membrane_C(n[keep], mat["E_mpa"], mat["nu"])
    w = t_all[keep] * A_real[keep]
    ek = e[keep]
    order = np.argsort(ek, kind="stable")
    ue, start = np.unique(ek[order], return_index=True)
    Ke = np.zeros((len(ue), 24, 24))
    pos = np.searchsorted(ue, ek)
    for s0 in range(0, len(keep), chunk):
        sl = slice(s0, s0 + chunk)
        B = hex8_B(xi[keep][sl], hr)
        kp = np.einsum("pji,pjk,pkl->pil", B, C[sl], B) * w[sl, None, None]
        np.add.at(Ke, pos[sl], kp)
    m_kg = float(mat["density_kg_m3"]) * w * 1e-9
    Nn, _ = hex8_shape(xi[keep])
    node_kg = np.zeros(fem.nn)
    np.add.at(node_kg, fem.enodes[ek].ravel(), (Nn * m_kg[:, None]).ravel())
    pk = S["p"][keep]
    nk = n[keep]
    xk = xi[keep]
    core_t = local_core_thickness(solid, origin, hg, hr, pk, nk)
    return {"cfg": cfg, "mat": mat, "eids": ue, "Ke": Ke, "node_mass_kg": node_kg,
            "p": pk, "n": nk, "t": t_all[keep], "A": A_real[keep], "e": ek, "xi": xk, "C": C,
            "xi_lo": xi_lo[keep], "xi_hi": xi_hi[keep],
            "core_thickness_mm": core_t, "all_p": S["p"], "all_n": n, "all_coated": coated, "all_e": e,
            "coated_area_mm2": float(A_real[keep].sum()), "coating_mass_g": float(m_kg.sum() * 1e3),
            "surface_points": int(len(keep)), "surface_pieces_raw": raw_points, "delta": delta[keep]}


def local_core_thickness(solid: np.ndarray, origin: np.ndarray, h_geo: float, h_real: float, points: np.ndarray,
                         normals: np.ndarray, step: float = 0.5) -> np.ndarray:
    """Core thickness under every surface point [real mm]: the chord of the FEM body along the inward normal (depth
    of the substrate under the coating, what Allen's thick-core condition compares with the half-wave). The ray
    marches in steps of step * h, independent of the part size (B2 of the D10 review: a step of size/23 jumped out of
    the members of long parts), and stops at its first sample outside the body (occupancy < 0.5, after one h)."""
    occ = np.asarray(solid, dtype=np.float32)
    g = {"origin": np.asarray(origin, float), "h": float(h_geo)}
    hg = float(h_geo)
    d_max = float(np.linalg.norm(np.asarray(solid.shape))) * hg + hg
    ds = step * hg
    P = np.asarray(points, dtype=np.float64)
    N = np.asarray(normals, dtype=np.float64)
    out = np.full(len(P), d_max)
    alive = np.ones(len(P), bool)
    dd = ds
    while dd <= d_max + 1e-12 and alive.any():
        idx = np.flatnonzero(alive)
        v = _sample_grid(occ, g, P[idx] - dd * N[idx], cval=0.0)
        if dd >= hg:
            done = idx[v < 0.5]
            out[done] = dd - 0.5 * ds
            alive[done] = False
        dd += ds
    return out * float(h_real) / hg


def _point_stress(setup: Dict[str, Any], fem, u: np.ndarray, chunk: int = 20_000,
                  xi: Optional[np.ndarray] = None) -> np.ndarray:
    """Coating stress (P, 6) Voigt [MPa]: C_m B u_e + sigma_res P, at the quadrature points or at `xi` (P, 3) in the
    same elements (corners of the coated box, W1)."""
    P = len(setup["p"])
    sig = np.empty((P, 6))
    xs = setup["xi"] if xi is None else xi
    for s0 in range(0, P, chunk):
        sl = slice(s0, s0 + chunk)
        B = hex8_B(xs[sl], fem.h)
        ue = u[fem.edof[setup["e"][sl]]]
        eps = np.einsum("pij,pj->pi", B, ue)
        sig[sl] = np.einsum("pij,pj->pi", setup["C"][sl], eps)
    sres = float(setup["mat"].get("residual_stress_mpa", 0.0) or 0.0)
    if sres:
        n = setup["n"]
        Pm = np.eye(3)[None] - n[:, :, None] * n[:, None, :]
        sig = sig + sres * _tensor_to_voigt(Pm)
    return sig


def _in_plane(setup: Dict[str, Any], sig: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Tangent frame (a, b) and the 2x2 in-plane stress tensor; returns (S2 (P,2,2), a, b)."""
    a, b = _tangent_frame(setup["n"])
    T = _voigt_to_tensor(sig, strain=False)
    ab = np.stack([a, b], axis=2)                          # (P, 3, 2)
    S2 = np.einsum("pia,pij,pjb->pab", ab, T, ab)
    return S2, a, b


def _anchors(e: np.ndarray, n: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Group surface samples per (element, normal class): one anchor per coated element face."""
    ax = np.argmax(np.abs(n), axis=1)
    sgn = (n[np.arange(len(n)), ax] > 0).astype(np.int64)
    key = np.asarray(e, dtype=np.int64) * 6 + ax * 2 + sgn
    uk, inv = np.unique(key, return_inverse=True)
    return uk, inv


def _interface_shear(setup: Dict[str, Any], sig: np.ndarray, h_real: float, sc: float,
                     k: int = 40) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Interface shear [MPa] from the equilibrium of a coating patch: tau = |div_s N|, N = t sigma [N/mm].

    Samples are first averaged per coated element face (anchor: area-weighted position, normal and N), then the
    in-plane components of N are fitted linearly over the anchors within 2.5 h on the same side (n.n > 0.9); the
    divergence follows from the gradients. An anchor with an uncoated anchor within 1.5 h is a coating edge, where the
    shear-lag bound tau_edge = |N m| / h (m = in-plane direction to the uncoated side) applies. Values are mapped back
    to the samples. Returns (tau_div, tau_edge, is_edge) per coated sample."""
    from scipy.spatial import cKDTree

    p = setup["p"] * sc
    n = setup["n"]
    w = setup["A"]
    N3 = setup["t"][:, None, None] * _voigt_to_tensor(sig, strain=False)
    uk, inv = _anchors(setup["e"], n)
    G = len(uk)
    wsum = np.bincount(inv, weights=w, minlength=G)
    ap = np.stack([np.bincount(inv, weights=w * p[:, d], minlength=G) for d in range(3)], 1) / wsum[:, None]
    an = np.stack([np.bincount(inv, weights=w * n[:, d], minlength=G) for d in range(3)], 1)
    an /= np.maximum(np.linalg.norm(an, axis=1, keepdims=True), 1e-300)
    aN = np.zeros((G, 3, 3))
    for i in range(3):
        for j in range(3):
            aN[:, i, j] = np.bincount(inv, weights=w * N3[:, i, j], minlength=G) / wsum
    a, b = _tangent_frame(an)
    rad = 2.5 * h_real
    K = min(k, G)
    tree = cKDTree(ap)
    dist, idx = tree.query(ap, k=K, distance_upper_bound=rad)
    dist = np.asarray(dist).reshape(G, K)
    idx = np.asarray(idx).reshape(G, K)
    ok = np.isfinite(dist) & (idx < G)
    idx_c = np.where(ok, idx, 0)
    ok &= np.einsum("gkd,gd->gk", an[idx_c], an) > 0.9
    d = ap[idx_c] - ap[:, None, :]
    da = np.einsum("gkd,gd->gk", d, a)
    db = np.einsum("gkd,gd->gk", d, b)
    Nn = aN[idx_c]
    comps = (np.einsum("gi,gkij,gj->gk", a, Nn, a), np.einsum("gi,gkij,gj->gk", a, Nn, b),
             np.einsum("gi,gkij,gj->gk", b, Nn, b))
    A = np.stack([np.ones_like(da), da, db], axis=-1)
    W = ok.astype(np.float64)
    AtA = np.einsum("gki,gk,gkj->gij", A, W, A)
    AtA += 1e-12 * (np.trace(AtA, axis1=1, axis2=2) + 1.0)[:, None, None] * np.eye(3)[None]
    grads = []
    for comp in comps:
        Atz = np.einsum("gki,gk,gk->gi", A, W, comp)
        grads.append(np.linalg.solve(AtA, Atz[..., None])[..., 0][:, 1:])
    taua = grads[0][:, 0] + grads[1][:, 1]
    taub = grads[1][:, 0] + grads[2][:, 1]
    enough = ok.sum(axis=1) >= 4
    tau_div = np.where(enough, np.hypot(taua, taub), 0.0)
    tau_edge = np.zeros(G)
    is_edge = np.zeros(G, bool)
    unc = ~setup["all_coated"]
    if unc.any():
        uk2, inv2 = _anchors(setup["all_e"][unc], setup["all_n"][unc])
        G2 = len(uk2)
        pu = setup["all_p"][unc] * sc
        cnt = np.bincount(inv2, minlength=G2).astype(np.float64)
        up = np.stack([np.bincount(inv2, weights=pu[:, d], minlength=G2) for d in range(3)], 1) / cnt[:, None]
        un = np.stack([np.bincount(inv2, weights=setup["all_n"][unc][:, d], minlength=G2) for d in range(3)], 1)
        un /= np.maximum(np.linalg.norm(un, axis=1, keepdims=True), 1e-300)
        K2 = min(16, G2)
        d2, i2 = cKDTree(up).query(ap, k=K2, distance_upper_bound=1.5 * h_real)
        d2 = np.asarray(d2).reshape(G, K2)
        i2 = np.asarray(i2).reshape(G, K2)
        ok2 = np.isfinite(d2) & (i2 < G2)
        i2c = np.where(ok2, i2, 0)
        ok2 &= np.einsum("gkd,gd->gk", un[i2c], an) > -0.5
        is_edge = ok2.any(axis=1)
        if is_edge.any():
            # direction to the uncoated side: at a body edge the tangent part of the uncoated faces' normal (robust),
            # on a flat mask boundary the tangent part of the direction to their centroid
            okf = ok2.astype(np.float64)
            m_n = np.einsum("gk,gkd->gd", okf, un[i2c])
            m_n -= np.einsum("gd,gd->g", m_n, an)[:, None] * an
            m_c = (np.einsum("gk,gkd->gd", okf, up[i2c]) / np.maximum(ok2.sum(1), 1)[:, None]) - ap
            m_c -= np.einsum("gd,gd->g", m_c, an)[:, None] * an
            use_n = np.linalg.norm(m_n, axis=1) > 0.3 * np.maximum(ok2.sum(1), 1)
            m = np.where(use_n[:, None], m_n, m_c)
            m /= np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-300)
            tau_edge = np.where(is_edge, np.linalg.norm(np.einsum("gij,gj->gi", aN, m), axis=1) / h_real, 0.0)
    return tau_div[inv], tau_edge[inv], is_edge[inv]


def _weighted_percentile(x: np.ndarray, w: np.ndarray, q: float) -> float:
    """Smallest x with at least q % of the total weight at or below it (area-weighted percentile, no interpolation)."""
    x = np.asarray(x, dtype=np.float64)
    o = np.argsort(x, kind="stable")
    cw = np.cumsum(np.asarray(w, dtype=np.float64)[o])
    return float(x[o][min(int(np.searchsorted(cw, q / 100.0 * cw[-1])), len(x) - 1)])


def coating_fem_report(setup: Dict[str, Any], fem, us: Sequence[np.ndarray], names: Sequence[str],
                       excl_el: np.ndarray, nu_core: float) -> Dict[str, Any]:
    """Coating results over all static cases (worst case per quantity): sf_coating = allowable / p99.9 of the
    coating von Mises outside the support / load collar, sf_coating_max, interface shear and delamination,
    Allen wrinkling of every compressed point on a soft core (E_c / E_core >= 10). Points whose core is thinner
    than one half-wave are outside Allen's thick-core model: they still enter `wrinkling_sf` (never skipped
    silently - B2 of the D10 review) and are counted in `wrinkling_points_out_of_range_pct` with a warning;
    `wrinkling_sf_in_range` is the minimum over the points inside the model."""
    mat = setup["mat"]
    allow = float(mat["allowable_mpa"])
    pool = ~np.asarray(excl_el, bool)[setup["e"]]
    if not pool.any():
        pool = np.ones(len(setup["e"]), bool)
    Ec = float(mat["E_mpa"])
    Ecore = np.asarray(fem.E_elem, dtype=np.float64)[setup["e"]]
    b1 = allen_b1(nu_core)
    s_cr = b1 * Ec ** (1.0 / 3.0) * Ecore ** (2.0 / 3.0)
    half = np.pi * setup["t"] * (Ec * (3.0 - nu_core) * (1.0 + nu_core) / (12.0 * Ecore)) ** (1.0 / 3.0)
    in_range = setup["core_thickness_mm"] >= half
    soft = Ec / Ecore >= 10.0
    applicable = in_range & soft
    worst: Dict[str, Any] = {}
    fields: Dict[str, Any] = {}
    from biotopo.engine.fem import von_mises

    lo, hi = setup.get("xi_lo"), setup.get("xi_hi")
    p_rep = setup["p"].copy()
    for name, u in zip(names, us):
        sig_q = _point_stress(setup, fem, u)                 # quadrature points: interface shear (patch equilibrium)
        if lo is None:
            sig, vm = sig_q, von_mises(sig_q)
            smin = np.linalg.eigvalsh(_in_plane(setup, sig)[0])[:, 0]
        else:
            # W1: worst corner of the coated box of every point (8 corners; on an axis face 4 distinct)
            vm = np.full(len(lo), -np.inf)
            smin = np.full(len(lo), np.inf)
            sig = np.empty_like(sig_q)
            for k in range(8):
                bits = np.array([(k >> d) & 1 for d in range(3)], dtype=bool)
                xc = np.where(bits[None, :], hi, lo)
                s_c = _point_stress(setup, fem, u, xi=xc)
                v_c = von_mises(s_c)
                better = v_c > vm
                vm = np.where(better, v_c, vm)
                sig[better] = s_c[better]
                p_rep[better] = setup["p"][better] + (xc[better] - setup["xi"][better]) * float(fem.h_geo)
                smin = np.minimum(smin, np.linalg.eigvalsh(_in_plane(setup, s_c)[0])[:, 0])
        p999 = _weighted_percentile(vm[pool], setup["A"][pool], 99.9)      # share of the coated AREA (minor 5)
        i_max = np.flatnonzero(pool)[int(np.argmax(vm[pool]))]
        tdiv, tedge, is_edge = _interface_shear(setup, sig_q, fem.h, fem.scale)
        del sig_q
        tau_d = _weighted_percentile(tdiv[pool], setup["A"][pool], 99.9) if pool.any() else 0.0
        tau_e = float(tedge[pool & is_edge].max()) if (pool & is_edge).any() else 0.0
        comp = pool & soft & (smin < 0.0)
        wr = float((s_cr[comp] / -smin[comp]).min()) if comp.any() else None
        comp_in = comp & in_range
        wr_in = float((s_cr[comp_in] / -smin[comp_in]).min()) if comp_in.any() else None
        oor = 100.0 * float((comp & ~in_range).sum()) / max(int(comp.sum()), 1)
        row = {"name": name, "p999": p999, "vmax": float(vm[i_max]), "i_max": int(i_max),
               "hot_p": [float(v) for v in p_rep[i_max]],
               "tau": max(tau_d, tau_e), "tau_src": "edge_shear_lag" if tau_e > tau_d else "divergence",
               "wr": wr, "wr_in": wr_in, "oor": oor,
               "s_cr": float(s_cr[comp].min()) if comp.any() else float(s_cr.min()),
               "half": float(half[comp].min()) if comp.any() else float(half.min())}
        if not worst or row["p999"] > worst["p999"]:
            worst["p999_row"] = row
            worst["p999"] = row["p999"]
        if "vmax" not in worst or row["vmax"] > worst["vmax"]["vmax"]:
            worst["vmax"] = row
        if "tau" not in worst or row["tau"] > worst["tau"]["tau"]:
            worst["tau"] = row
        if row["wr"] is not None and ("wr" not in worst or row["wr"] < worst["wr"]["wr"]):
            worst["wr"] = row
        if row["wr_in"] is not None and ("wr_in" not in worst or row["wr_in"] < worst["wr_in"]):
            worst["wr_in"] = row["wr_in"]
        worst["oor"] = max(worst.get("oor", 0.0), oor)
        if setup["cfg"]["return_fields"]:
            fields[name] = {"vm_mpa": vm.astype(np.float32), "sigma_min_mpa": smin.astype(np.float32),
                            "peak_points_mm": p_rep.astype(np.float32),
                            "tau_div_mpa": tdiv.astype(np.float32), "tau_edge_mpa": tedge.astype(np.float32),
                            "is_edge": is_edge, "sigma_voigt_mpa": sig.astype(np.float32)}
    vrow = worst["vmax"]
    trow = worst["tau"]
    wrow = worst.get("wr")
    adh = float(mat.get("adhesion_mpa", float("inf")))
    out = {
        "material_id": mat.get("id"), "E_mpa": Ec, "nu": float(mat["nu"]), "allowable_mpa": allow,
        "adhesion_mpa": adh if np.isfinite(adh) else None,
        "residual_stress_mpa": float(mat.get("residual_stress_mpa", 0.0) or 0.0),
        "t_nom_mm": setup["cfg"]["t_nom_mm"], "material_source": mat.get("source"),
        "surface_points": setup["surface_points"], "coated_area_mm2": round(setup["coated_area_mm2"], 3),
        "surface_points_per_element_face": round(setup["surface_points"] * float(fem.h) ** 2
                                                 / max(setup["coated_area_mm2"], 1e-12), 3),
        "coating_mass_g": round(setup["coating_mass_g"], 4), "embed_depth": setup["cfg"]["embed_depth"],
        "exact": {"sf_coating": min(99.0, allow / max(worst["p999"], 1e-9)), "wrinkling_sf": None if wrow is None else min(99.0, wrow["wr"])},
        "sf_coating": round(min(99.0, allow / max(worst["p999"], 1e-9)), 3),
        "sf_coating_max": round(min(99.0, allow / max(vrow["vmax"], 1e-9)), 3),
        "vm_coat_p999_mpa": round(worst["p999"], 3), "vm_coat_max_mpa": round(vrow["vmax"], 3),
        "hotspot_mm": [round(float(v), 2) for v in vrow["hot_p"]],
        "governing_case": worst["p999_row"]["name"],
        "tau_interface_max_mpa": round(trow["tau"], 4), "tau_interface_source": trow["tau_src"],
        "delamination_ok": bool(trow["tau"] <= adh),
        "wrinkling_sf": None if wrow is None else round(min(99.0, wrow["wr"]), 3),
        "sigma_cr_mpa": round((wrow or vrow)["s_cr"], 2), "wrinkle_halfwave_mm": round((wrow or vrow)["half"], 4),
        "wrinkling_points_excluded_pct": round(100.0 * float((~applicable).mean()), 2),
        "wrinkling_sf_in_range": None if worst.get("wr_in") is None else round(min(99.0, worst["wr_in"]), 3),
        "wrinkling_points_out_of_range_pct": round(worst.get("oor", 0.0), 2),
        "wrinkling_stiff_core_pct": round(100.0 * float((~soft).mean()), 2),
        "stiffness_note": ("powłoka = membrana zanurzona (stan płaski w płaszczyźnie stycznej, funkcje kształtu Hex8); "
                           "na ścianach skośnych próbkowana h/2 pod powierzchnią (sztywność giętna zaniżona — "
                           "strona bezpieczna dla ugięcia); membrana leży na powierzchni rdzenia, nie na t/2 nad nią "
                           "(ramię zaniżone o t/2: powłoka jednostronna Ni 0,1 mm na pręcie 6 mm daje ugięcie "
                           "+4,7 %, 0,3 mm +10,9 % wobec belki z przesuniętą osią obojętną — strona bezpieczna dla "
                           "ugięcia, przy grubych powłokach naprężenie w powłoce też zaniżone o ~t/H)"),
        "not_modelled": ["rozszerzalność cieplna powłoki ((α_c − α_core)·ΔT)", "zginanie własne powłoki",
                         "naprężenia własne poza oceną wytężenia powłoki"],
    }
    warns = []
    if worst.get("oor", 0.0) > 0.0:
        warns.append(f"Pofałdowanie (Allen): {worst['oor']:.1f} % ściskanych punktów powłoki leży na rdzeniu cieńszym "
                     f"niż półfala {out['wrinkle_halfwave_mm']:.2f} mm (poza zakresem modelu grubego rdzenia); "
                     f"wliczone do wrinkling_sf jako wartość orientacyjna, nie pominięte.")
    out["warnings"] = warns
    if setup["cfg"]["return_fields"]:
        out["fields"] = {"points_mm": setup["p"].astype(np.float32),
                         "normals": setup["n"].astype(np.float32),
                         "thickness_mm": setup["t"].astype(np.float32), "in_pool": pool, "cases": fields}
    return out


def sample_nodal_field(fem, solid: np.ndarray, origin: np.ndarray, nodal: np.ndarray, points: np.ndarray) -> np.ndarray:
    """Trilinear interpolation of a nodal field (nn, k) of the voxel FEM at points [model mm]: element of the point
    (nearest element outside the body), xi clipped to [0, 1] (no extrapolation). Exact for linear fields."""
    from scipy.ndimage import distance_transform_edt

    hg = float(fem.h_geo)
    pts = np.asarray(points, dtype=np.float64)
    ijk = np.floor((pts - origin) / hg).astype(np.int64)
    shp = np.asarray(solid.shape)
    eid = np.full(solid.shape, -1, dtype=np.int64)
    eid[tuple(fem.el.T)] = np.arange(fem.nel)
    inb = np.all((ijk >= 0) & (ijk < shp), axis=1)
    e = np.full(len(pts), -1, dtype=np.int64)
    e[inb] = eid[tuple(ijk[inb].T)]
    miss = e < 0
    if miss.any():
        _d, ind = distance_transform_edt(eid < 0, return_indices=True)
        cl = np.clip(ijk[miss], 0, shp - 1)
        near = ind[:, cl[:, 0], cl[:, 1], cl[:, 2]].T
        ijk[miss] = near
        e[miss] = eid[tuple(near.T)]
    xi = np.clip((pts - (origin + ijk * hg)) / hg, 0.0, 1.0)
    N, _ = hex8_shape(xi)
    vals = np.asarray(nodal)[fem.enodes[e]]                  # (P, 8, k)
    return np.einsum("pa,pak->pk", N, vals.reshape(len(pts), 8, -1))

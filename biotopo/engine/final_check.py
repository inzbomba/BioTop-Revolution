"""Final-body check ("Sprawdź gotową bryłę"): linear Hex8 FEM on the voxelised FINAL mesh.

Why: the optimiser's safety factor is computed on a coarse density grid (element 2.5-15 mm) before the internal
core is carved and before thresholding/smoothing. Members thinner than ~2 elements are smeared, so the reported SF
can be several times optimistic on slender trusses, and it does not depend on `internal_core_mode` at all.
This module re-analyses the finished body (what will actually be printed) on fine voxels with the same boundary
conditions taken from the spec zones and the same material/allowable as the optimiser.

Validated against Euler-Bernoulli cantilever (tests/test_final_check.py) and against an independent harness used in
Domino's 2026-12-10 test campaign (wspornik preset: coarse 16.4 vs final 15.9).

Result fields (all MPa / mm / s):
  sf_p98        allowable / p98 of von Mises in voxels >= 50 % full  (same statistic as the optimiser SF)
  sf_p999       allowable / p99.9
  sf_max_excl   allowable / max outside a 2h..3 mm collar around supports and loads (singular BC zones)
  hotspot_mm    location of that max
  load_path_ok  every load zone touches the main body and the body has at least one support
  not_modelled  load types the optimiser applies but this check does not (self weight, snow, wind, ...)
  loose_parts   voxel components not connected to the main body
  h_mm, elements, time_s, solver
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

import numpy as np
import scipy.sparse as sp

from biotopo.engine.fem import CORNERS, hex8_unit_matrices, von_mises
from biotopo.models import BionicSpec

DEFAULT_MAX_ELEMENTS = 200_000  # interactive budget (small parts: seconds; furniture: ~1-3 min, < ~3 GB); pass max_elements for finer checks
MIN_H_MM = 0.5
MAX_H_MM = 3.0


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
    inside = ok & (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
    zhit = l1 * A[:, 2] + l2 * B[:, 2] + l3 * C[:, 2]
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
    def __init__(self, solid, h, origin, E, nu, frac):
        self.h = float(h)
        self.E = float(E)
        nx, ny, nz = solid.shape
        el = np.argwhere(solid)
        self.el = el
        ny1, nz1 = ny + 1, nz + 1
        gn = np.stack([((el[:, 0] + a) * ny1 + (el[:, 1] + b)) * nz1 + (el[:, 2] + c) for a, b, c in CORNERS], 1)
        used, inv = np.unique(gn.ravel(), return_inverse=True)
        self.enodes = inv.reshape(gn.shape).astype(np.int64)
        self.nn = len(used)
        k = used % nz1; t = used // nz1; j = t % ny1; i = t // ny1
        self.nxyz = np.asarray(origin, float) + np.stack([i, j, k], 1) * self.h
        self.exyz = np.asarray(origin, float) + (el + 0.5) * self.h
        KE, D, B0 = hex8_unit_matrices(nu)
        self.KE, self.D, self.B0 = KE, D, B0
        self.ndof = 3 * self.nn
        self.frac = frac[el[:, 0], el[:, 1], el[:, 2]].astype(np.float64)
        self.edof = (3 * self.enodes[:, :, None] + np.arange(3)).reshape(-1, 24)

    @property
    def nel(self) -> int:
        return len(self.el)

    def _assemble(self, free):
        fmap = np.full(self.ndof, -1, dtype=np.int64)
        fmap[free] = np.arange(len(free))
        nf = len(free)
        ke = (self.E * self.h * self.KE).ravel()
        # Chunked CSR blocks merged pairwise (tree): O(n log n) work and ~2x final memory, instead of one huge COO
        # (576 entries per element x 16 B) or repeated CSR additions (quadratic copying).
        blocks = []
        ch = 40000
        for s0 in range(0, self.nel, ch):
            ed = fmap[self.edof[s0:s0 + ch]]
            r = np.repeat(ed, 24, axis=1).ravel()
            c = np.tile(ed, (1, 24)).ravel()
            v = (self.frac[s0:s0 + ch, None] * ke[None, :]).ravel()
            ok = (r >= 0) & (c >= 0)
            blk = sp.coo_matrix((v[ok], (r[ok].astype(np.int32), c[ok].astype(np.int32))), shape=(nf, nf)).tocsr()
            del r, c, v, ok
            blocks.append(blk)
            while len(blocks) >= 2 and blocks[-1].nnz >= 0.5 * blocks[-2].nnz:
                b2 = blocks.pop()
                b1 = blocks.pop()
                blocks.append(b1 + b2)
        while len(blocks) > 1:
            b2 = blocks.pop()
            b1 = blocks.pop()
            blocks.append(b1 + b2)
        return blocks[0] if blocks else sp.csr_matrix((nf, nf))

    def solve(self, f, fixed_dofs, tol=1e-8):
        us, used, res = self.solve_many([f], fixed_dofs, tol=tol)
        return us[0], used, res

    def solve_many(self, fs, fixed_dofs, tol=1e-8):
        """Solve K u = f for several load cases with one assembly/factorisation (AMG hierarchy)."""
        fixed = np.zeros(self.ndof, bool)
        fixed[fixed_dofs] = True
        free = np.flatnonzero(~fixed)
        if len(free) == 0:
            return [np.zeros(self.ndof) for _ in fs], "fixed", 0.0
        K = self._assemble(free)
        used = "direct"
        if len(free) <= 45_000:
            from scipy.sparse.linalg import factorized

            lu = factorized(K.tocsc())
            solve_one = lambda b: lu(b)  # noqa: E731
        else:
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
            state = {"ml2": None}

            def solve_one(b):
                nb = float(np.linalg.norm(b)) or 1.0
                uf = ml.solve(b, tol=tol, accel="cg", maxiter=1500)
                if not np.all(np.isfinite(uf)) or float(np.linalg.norm(b - K @ uf)) / nb > 1e-5:
                    if state["ml2"] is None:
                        state["ml2"] = pyamg.smoothed_aggregation_solver(
                            K, max_coarse=500,
                            presmoother=("jacobi", {"omega": 0.5, "iterations": 2}),
                            postsmoother=("jacobi", {"omega": 0.5, "iterations": 2}),
                        )
                    uf = state["ml2"].solve(b, tol=tol, accel="cg", maxiter=4000)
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
        return us, used, worst

    def stresses(self, u):
        eps = u[self.edof] @ self.B0.T / self.h
        return self.E * eps @ self.D.T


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
    from scipy.ndimage import label

    solid = frac >= 0.125
    lab, ncomp = label(solid)
    if ncomp == 0:
        return None, 0, 0.0
    sizes = np.bincount(lab.ravel())
    sizes[0] = 0
    main = lab == int(sizes.argmax())
    small = int(((sizes > 0) & (np.arange(len(sizes)) != int(sizes.argmax()))).sum())
    loose_pct = round(100.0 * (1.0 - main.sum() / max(solid.sum(), 1)), 2)
    return main, small, loose_pct


def run_final_check(
    spec: BionicSpec,
    mesh: Any,
    h_mm: Optional[float] = None,
    max_elements: int = DEFAULT_MAX_ELEMENTS,
) -> Dict[str, Any]:
    """Analyse the finished body `mesh` (trimesh.Trimesh or path) with BCs from `spec` zones."""
    import trimesh

    from biotopo.formwork_materials import get_effective_structural_material

    t0 = time.perf_counter()
    if mesh is not None and not hasattr(mesh, "vertices"):
        mesh = trimesh.load(str(mesh), force="mesh")
    mat = get_effective_structural_material(spec)
    allow = max(0.5, float(mat.allowable_mpa))
    out: Dict[str, Any] = {
        "method": "voxel_hex8_final_body",
        "material_id": getattr(mat, "id", None),
        "allowable_mpa": round(allow, 3),
        "E_mpa": float(mat.E_mpa),
        "stl_watertight": bool(getattr(mesh, "is_watertight", False)),
    }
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
    fem = _VoxelFEM(main, h, lo, float(mat.E_mpa), float(getattr(mat, "nu", 0.35)), frac)
    out["elements"] = int(fem.nel)
    margin = max(h, 0.75)
    # Loads: zone forces x dynamic_factor (as in the optimiser). Distributed load types are not modelled here yet —
    # they are listed in `not_modelled` and then the target is never reported as met.
    ld = spec.loads
    dyn = float(getattr(ld, "dynamic_factor", 1.0) or 1.0)
    not_modelled = []
    if bool(getattr(ld, "include_self_weight", True)) and float(getattr(ld, "gravity_g", 1.0) or 0.0) > 0.0:
        vol_mm3 = float(abs(mesh.volume)) if getattr(mesh, "is_volume", False) else float(fem.frac.sum()) * (h ** 3)
        sw_n = vol_mm3 * 1e-9 * float(mat.density_kg_m3) * 9.81 * float(ld.gravity_g)
        sw_n *= float(getattr(ld, "self_weight_factor", 1.0) or 1.0) * float(getattr(ld, "model_scale", 1.0) or 1.0) ** 3
        zone_n = sum(float(np.linalg.norm(z.force_vector)) for z in spec.zones if z.role == "load") * dyn
        if sw_n > 0.02 * max(zone_n, 1e-9):
            not_modelled.append(f"ciężar własny (~{sw_n:.0f} N)")
    if float(getattr(ld, "snow_kpa", 0.0) or 0.0) > 1e-3:
        not_modelled.append("śnieg")
    if float(getattr(ld, "wind_kpa", 0.0) or 0.0) > 1e-3:
        not_modelled.append("wiatr")
    if getattr(ld, "live_load_mass_kg", None) and not any(z.role == "load" for z in spec.zones):
        not_modelled.append("obciążenie użytkowe (live_load_mass_kg)")
    if getattr(ld, "primary_load_mode", "auto") not in ("auto", None):
        not_modelled.append(f"primary_load_mode={ld.primary_load_mode}")
    if abs(float(getattr(ld, "model_scale", 1.0) or 1.0) - 1.0) > 1e-6:
        not_modelled.append(f"model_scale={ld.model_scale}")
    out["dynamic_factor"] = dyn
    out["not_modelled"] = not_modelled
    fixed = [_zone_nodes(fem, z, margin) for z in spec.zones if z.role in ("anchor", "ground_contact")]
    fixed_nodes = np.unique(np.concatenate(fixed)) if fixed else np.array([], int)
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
    out.update(loads=loads, supports_nodes=int(len(fixed_nodes)), load_path_ok=bool(len(fixed_nodes) > 0 and not missed),
               load_zones_missed=missed)
    if len(fixed_nodes) == 0 or not load_nodes:
        out.update(error="Brak podpór albo żadna strefa obciążenia nie dotyka głównej bryły.",
                   time_s=round(time.perf_counter() - t0, 2))
        return out
    fixed_dofs = np.concatenate([3 * fixed_nodes, 3 * fixed_nodes + 1, 3 * fixed_nodes + 2])
    # load_combination="separate": every load zone is its own case (as in the optimiser); report the worst case
    rhs = case_fs if (separate and len(case_fs) > 1) else [f]
    names = case_names if (separate and len(case_fs) > 1) else ["all"]
    us, solver_used, resid = fem.solve_many(rhs, fixed_dofs)
    core = fem.frac >= 0.5
    if not core.any():
        core = np.ones(fem.nel, bool)
    excl = _near_mask(fem, np.concatenate([fixed_nodes] + load_nodes), max(2.0 * h, 3.0))
    inner = core & ~excl
    pool = inner if inner.any() else core
    cases = []
    for name, u in zip(names, us):
        vm_c = von_mises(fem.stresses(u))
        idx_c = np.flatnonzero(pool)[int(np.argmax(vm_c[pool]))]
        cases.append(dict(name=name, p98=float(np.percentile(vm_c[core], 98)), p999=float(np.percentile(vm_c[core], 99.9)),
                          vmax=float(vm_c[idx_c]), idx=int(idx_c), umax=float(np.abs(u).reshape(-1, 3).max())))
    worst = max(cases, key=lambda c: c["p98"])
    p98, p999 = worst["p98"], max(c["p999"] for c in cases)
    wmax = max(cases, key=lambda c: c["vmax"])
    vmax, idx = wmax["vmax"], wmax["idx"]
    u = us[[c["name"] for c in cases].index(wmax["name"])]
    if len(cases) > 1:
        out["load_cases"] = [
            {"name": c["name"], "sf_p98": round(min(99.0, allow / max(c["p98"], 1e-9)), 2),
             "sf_max_excl": round(min(99.0, allow / max(c["vmax"], 1e-9)), 2)} for c in cases
        ]
        out["governing_case"] = wmax["name"]
    out.update(
        vm_p98_mpa=round(p98, 3), vm_p999_mpa=round(p999, 3), vm_max_excl_mpa=round(vmax, 3),
        sf_p98=round(min(99.0, allow / max(p98, 1e-9)), 2),
        sf_p999=round(min(99.0, allow / max(p999, 1e-9)), 2),
        sf_max_excl=round(min(99.0, allow / max(vmax, 1e-9)), 2),
        hotspot_mm=[round(float(v), 1) for v in fem.exyz[idx]],
        max_displacement_mm=round(max(c["umax"] for c in cases), 4),
        voxel_mass_g=round(float(fem.frac.sum()) * h ** 3 * float(mat.density_kg_m3) * 1e-6, 1),
        solver=solver_used, rel_residual=float(f"{resid:.2e}"),
        time_s=round(time.perf_counter() - t0, 2),
    )
    target = float(getattr(spec.optimizer, "target_safety_factor", 2.0) or 2.0)
    out["target_safety_factor"] = target
    out["meets_target"] = bool(out["sf_p98"] >= target and out["sf_max_excl"] >= 1.0 and out["load_path_ok"]
                               and not out.get("not_modelled"))
    if nodd:
        out["warning"] = f"Siatka nie jest szczelna: pominięto {nodd} kolumn wokseli (możliwe dziury w bryle)."
    return out

"""Funicular arch / vault creator (pkt 84): arch axis from equilibrium under shape-dependent dead load, trabeculae
from principal-stress trajectories of half-span load patterns, and a BionicSpec of the whole bridge-like object.

Pattern: galaktyka/tresci/biotop-budownictwo/kladka-kosc/kod/forma.py (24 m arch footbridge "kładka-kość").

Frame: x along the span (mid-span x = 0), y across, z up; z = 0 = springing seat on the abutment. Units: m, kN, kPa.

1. AXIS. H z'' = -w(x), z(+-L/2) = z_s, crown fixed (touching the deck underside, or `crown_z`).
   w(x) [kN/m of plan] = deck + finishes + arch self weight on its true length + trabecular web (proportional to the
   web depth d(x) = deck underside - arch top). The web weight depends on the shape -> fixed-point iteration.
2. TRABECULAE. Plane-stress Q4 model of the side view (deck band, smeared web continuum, arch band) under
   G + crowd on the full span and on each half (`full`, `half_left`, `half_right`). Trajectories of sigma3 in the
   web are traced (RK2) from the deck underside down to the arch; families of both half patterns cross into a
   lattice (as trabeculae in the femoral neck). The trabeculae are the envelope of the half-span patterns.
3. SPEC. Ribs (`spine`), shell between the ribs and the deck (`plate`, segmented so width and thickness stay
   independent), trabeculae (`spine`), condyles = support zones at the springings, deck bearings.
"""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import spsolve

DEFAULT_ARCH: Dict[str, Any] = dict(
    L=24.0,            # span between springing axes [m]
    Z_S=0.45,          # arch axis at the springing above the seat [m]
    crown_z=None,      # None -> crown touches the deck underside; float -> free arch with this crown height [m]
    DECK=True,         # False -> free-standing arch / vault without deck and trabeculae
    DECK_Z0=3.55,      # deck top above the springing seat at x = +-L/2 [m]
    CAMBER=0.30,       # deck camber [m]
    DECK_HALF=13.3,    # deck to x = +-DECK_HALF [m]
    T_DECK=0.16,       # deck slab [m]
    B_DECK=3.70,       # deck width [m]
    B_USE=3.30,        # usable width (crowd) [m]
    T_RIB0=0.32, T_RIB1=0.50,   # rib depth at crown / springing [m]
    W_RIB=0.55,        # rib width [m]
    T_SHELL=0.14,      # shell between the ribs [m]
    BA0=2.70, BA1=4.00,  # rib axis spacing at crown / springing [m]
    WEB_A=0.20,        # trabecular web: equivalent area per m of height (both sides) [m2/m]
    GAMMA=25.0,        # kN/m3
    G_FIN=4.3,         # finishes on the deck [kN/m]
    Q_CROWD=5.0,       # crowd [kPa]
    G_EXTRA=0.0,       # extra dead load on a free arch (no deck) [kN/m]
    E_MPA=11000.0,     # effective modulus of the plane model (creep) [MPa]
    NU=0.2,
    NX=241,            # axis points
)

PATTERN_ALIASES = {"full": "full", "half_left": "half_left", "half_x-": "half_left",
                   "half_right": "half_right", "half_x+": "half_right"}


def _p(params: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    p = copy.deepcopy(DEFAULT_ARCH)
    for k, v in (params or {}).items():
        if k not in p:
            raise ValueError(f"arch: nieznany parametr '{k}' (dozwolone: {', '.join(sorted(p))})")
        p[k] = v
    positive = ("L", "T_DECK", "B_DECK", "B_USE", "T_RIB0", "T_RIB1", "W_RIB", "T_SHELL", "BA0", "BA1", "E_MPA")
    nonneg = ("GAMMA", "Q_CROWD", "G_FIN", "WEB_A", "G_EXTRA", "CAMBER")
    finite = ("Z_S", "DECK_Z0", "DECK_HALF", "NU")
    for key in positive + nonneg + finite + (("crown_z",) if p["crown_z"] is not None else ()):
        try:
            v = float(p[key])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"arch: {key} musi być liczbą") from exc
        if not math.isfinite(v):
            raise ValueError(f"arch: {key} musi być liczbą skończoną")
        if key in positive and v <= 0.0:
            raise ValueError(f"arch: {key} musi być > 0")
        if key in nonneg and v < 0.0:
            raise ValueError(f"arch: {key} musi być >= 0")
    if not (0.0 <= float(p["NU"]) < 0.5):
        raise ValueError("arch: NU w [0, 0.5)")
    if not (int(p["NX"]) >= 21):
        raise ValueError("arch: NX >= 21")
    p["NX"] = int(p["NX"])
    if p["NX"] % 2 == 0:
        p["NX"] += 1  # crown on a node
    if p["DECK"] and p["crown_z"] is not None:
        raise ValueError("arch: crown_z tylko dla łuku bez pomostu (DECK=False); z pomostem zwornik styka się ze spodem pomostu")
    if not p["DECK"] and p["crown_z"] is None:
        raise ValueError("arch: dla łuku bez pomostu podaj crown_z")
    return p


def deck_top(x, p):
    return p["DECK_Z0"] + p["CAMBER"] * (1 - (np.asarray(x) / (p["L"] / 2)) ** 2)


def _lerp_end(x, a0, a1, p):
    s = np.clip(np.abs(np.asarray(x, float)) / (p["L"] / 2), 0, 1)
    return a0 + (a1 - a0) * (1 - np.cos(np.pi * s / 2))


def t_rib(x, p):
    return _lerp_end(x, p["T_RIB0"], p["T_RIB1"], p)


def b_arch(x, p):
    return _lerp_end(x, p["BA0"], p["BA1"], p)


def a_arch(x, p):
    """Arch cross-section [m2]: two ribs + shell between them."""
    return 2 * p["W_RIB"] * t_rib(x, p) + p["T_SHELL"] * np.maximum(b_arch(x, p) - p["W_RIB"], 0)


# ------------------------------------------------------------------------------------------- 1. axis
def funicular_axis(params: Optional[Dict[str, Any]] = None, iters: int = 80) -> Dict[str, Any]:
    p = _p(params)
    L = p["L"]
    x = np.linspace(-L / 2, L / 2, p["NX"])
    dx = x[1] - x[0]
    mid = len(x) // 2
    if p["DECK"]:
        zdb = deck_top(x, p) - p["T_DECK"]
        z_ac = zdb[mid] - t_rib(0.0, p) / 2
    else:
        zdb = None
        z_ac = float(p["crown_z"])
    f = z_ac - p["Z_S"]
    if f <= 0:
        raise ValueError("arch: zwornik musi być wyżej niż oś w wezgłowiu (sprawdź DECK_Z0 / T_DECK / crown_z)")
    par = p["Z_S"] + f * (1 - (2 * x / L) ** 2)
    z = par.copy()
    it = 0
    for it in range(iters):
        zp = np.gradient(z, dx)
        w = p["GAMMA"] * a_arch(x, p) * np.sqrt(1 + zp ** 2)
        if p["DECK"]:
            d = np.maximum(zdb - (z + t_rib(x, p) / 2), 0.0)
            w = w + p["GAMMA"] * p["T_DECK"] * p["B_DECK"] + p["G_FIN"] + p["GAMMA"] * p["WEB_A"] * d
        else:
            w = w + p["G_EXTRA"]
        V0 = np.trapezoid(w * (L / 2 - x), x) / L
        Vx = V0 - np.concatenate([[0], np.cumsum((w[1:] + w[:-1]) / 2 * dx)])
        M0 = np.concatenate([[0], np.cumsum((Vx[1:] + Vx[:-1]) / 2 * dx)])
        H = M0[mid] / f
        zn = p["Z_S"] + M0 / H
        if np.max(np.abs(zn - z)) < 1e-8:
            z = zn
            break
        z = 0.5 * (z + zn)
    converged = bool(np.max(np.abs(zn - z)) < 1e-6)
    zp = np.gradient(z, dx, edge_order=2)          # reporting: second order also at the springings
    d = np.maximum(zdb - (z + t_rib(x, p) / 2), 0.0) if p["DECK"] else np.zeros_like(x)
    N = H * np.sqrt(1 + zp ** 2)
    return dict(params=p, x=x, z=z, zp=zp, w=w, H=float(H), f=float(f), V=float(V0), d=d, iters=it + 1, converged=converged,
                N=N, sigma_axial_mpa=N / a_arch(x, p) / 1e3,
                dev_from_parabola=float(np.max(np.abs(z - par))))


def thrust_line_check(axis: Dict[str, Any]) -> Dict[str, Any]:
    """Equilibrium residual of the axis: H z'' + w = 0 (relative), and the bending a 3-hinged arch would see."""
    x, z, w, H = axis["x"], axis["z"], axis["w"], axis["H"]
    dx = x[1] - x[0]
    zpp = np.gradient(np.gradient(z, dx), dx)
    r = H * zpp[2:-2] + w[2:-2]
    return dict(rel_residual=float(np.max(np.abs(r)) / max(float(np.max(np.abs(w))), 1e-12)))


# ------------------------------------------------------------------------------------------- 2. plane model
def _q4_B(xy, xi, et):
    dN = 0.25 * np.array([[-(1 - et), (1 - et), (1 + et), -(1 + et)],
                          [-(1 - xi), -(1 + xi), (1 + xi), (1 - xi)]])
    J = dN @ xy
    dNx = np.linalg.solve(J, dN)
    B = np.zeros((3, 8))
    B[0, 0::2] = dNx[0]; B[1, 1::2] = dNx[1]; B[2, 0::2] = dNx[1]; B[2, 1::2] = dNx[0]
    return B, float(np.linalg.det(J))


def plane_model(axis: Dict[str, Any], patterns: Sequence[str] = ("full", "half_left", "half_right"),
                n_arch: int = 3, n_web: int = 14, n_deck: int = 2) -> Dict[str, Any]:
    p = axis["params"]
    if not p["DECK"]:
        raise ValueError("plane_model: wymaga pomostu (DECK=True)")
    x, z = axis["x"], axis["z"]
    nx = len(x)
    tr = t_rib(x, p)
    ab, at = z - tr / 2, z + tr / 2
    zdt = deck_top(x, p)
    zdb = zdt - p["T_DECK"]
    wb = np.maximum(zdb, at + 0.03)
    levels = ([ab + (at - ab) * k / n_arch for k in range(n_arch)] + [at + (wb - at) * k / n_web for k in range(n_web)]
              + [wb + (zdt - wb) * k / n_deck for k in range(n_deck + 1)])
    Z = np.stack(levels, 1)
    nz = Z.shape[1]
    X = np.repeat(x[:, None], nz, 1)
    nid = np.arange(nx * nz).reshape(nx, nz)
    E, nu = p["E_MPA"] * 1e3, p["NU"]                      # kPa
    D = E / (1 - nu ** 2) * np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]])
    ii, jj = np.meshgrid(np.arange(nx - 1), np.arange(nz - 1), indexing="ij")
    ii, jj = ii.ravel(), jj.ravel()
    elems = np.stack([nid[ii, jj], nid[ii + 1, jj], nid[ii + 1, jj + 1], nid[ii, jj + 1]], 1)
    xm = 0.5 * (x[ii] + x[ii + 1])
    region = np.where(jj < n_arch, "luk", np.where(jj < n_arch + n_web, "beleczki", "pomost"))
    thick = np.where(region == "luk", a_arch(xm, p) / t_rib(xm, p), np.where(region == "beleczki", p["WEB_A"], p["B_DECK"]))
    XY = np.stack([X.ravel(), Z.ravel()], 1)
    ndof = 2 * len(XY)
    g = 1 / math.sqrt(3)
    gps = ((-g, -g), (g, -g), (g, g), (-g, g))
    Ke = np.zeros((len(elems), 8, 8))
    area = np.zeros(len(elems))
    B0 = np.zeros((len(elems), 3, 8))
    for e, nodes in enumerate(elems):
        xy = XY[nodes]
        for xi, et in gps:
            B, dJ = _q4_B(xy, xi, et)
            Ke[e] += B.T @ D @ B * dJ * thick[e]
            area[e] += dJ
        B0[e] = _q4_B(xy, 0.0, 0.0)[0]
    dofs = np.stack([2 * elems, 2 * elems + 1], 2).reshape(-1, 8)
    K = sp.csr_matrix((Ke.ravel(), (np.repeat(dofs, 8, 1).ravel(), np.tile(dofs, (1, 8)).ravel())), shape=(ndof, ndof))
    fG = np.zeros(ndof)
    np.add.at(fG, 2 * elems + 1, np.repeat((-p["GAMMA"] * area * thick / 4)[:, None], 4, 1))
    top = nid[:, -1]

    def line_load(q_of_x):
        f = np.zeros(ndof)
        xmid = 0.5 * (x[1:] + x[:-1])
        q = q_of_x(xmid) * np.diff(x) / 2
        np.add.at(f, 2 * top[:-1] + 1, -q)
        np.add.at(f, 2 * top[1:] + 1, -q)
        return f

    fFin = line_load(lambda xx: np.full_like(xx, p["G_FIN"]))
    qline = p["Q_CROWD"] * p["B_USE"]
    live = {"full": lambda xx: np.full_like(xx, qline),
            "half_left": lambda xx: np.where(xx < 0, qline, 0.0),
            "half_right": lambda xx: np.where(xx > 0, qline, 0.0)}
    fixed = []
    for i in (0, nx - 1):
        for j in range(n_arch + 1):
            fixed += [2 * nid[i, j], 2 * nid[i, j] + 1]
        for j in range(n_arch + n_web, nz):
            fixed += [2 * nid[i, j] + 1]                       # deck: vertical bearing on the abutment
    fixed = np.unique(fixed)
    free = np.setdiff1d(np.arange(ndof), fixed)
    from scipy.sparse.linalg import splu

    lu = splu(K[free][:, free].tocsc())
    cases = {"G": fG + fFin}
    for pat in patterns:
        key = PATTERN_ALIASES.get(str(pat).lower())
        if key is None:
            raise ValueError(f"arch: nieznany wzorzec obciążenia '{pat}' (full, half_left, half_right)")
        cases["G+" + key] = fG + fFin + line_load(live[key])
    res = {}
    for name, f in cases.items():
        u = np.zeros(ndof)
        u[free] = lu.solve(f[free])
        sig = np.einsum("ij,ejk,ek->ei", D, B0, u[dofs])        # kPa, element centre
        res[name] = dict(u=u, sig=sig)
    return dict(X=X, Z=Z, nid=nid, elems=elems, region=region, thick=thick, XY=XY, res=res,
                n_arch=n_arch, n_web=n_web, at=at, wb=wb, x=x)


def principal2(s):
    sx, sz, txz = s[..., 0], s[..., 1], s[..., 2]
    c = (sx + sz) / 2
    r = np.sqrt(((sx - sz) / 2) ** 2 + txz ** 2)
    th3 = 0.5 * np.arctan2(2 * txz, sx - sz) + np.pi / 2
    return c + r, c - r, th3


def trace_family(M: Dict[str, Any], case: str, x_starts: Sequence[float], L: float, step: float = 0.04):
    """sigma3 trajectories in the web from the deck underside down to the arch top (RK2)."""
    from scipy.interpolate import RegularGridInterpolator as RGI

    x = M["x"]; nx = len(x); nw, na = M["n_web"], M["n_arch"]
    nzE = M["Z"].shape[1] - 1
    S = M["res"][case]["sig"].reshape(nx - 1, nzE, 3)[:, na:na + nw, :]
    xc = 0.5 * (x[1:] + x[:-1]); sc = (np.arange(nw) + 0.5) / nw
    itp = [RGI((xc, sc), S[:, :, k], bounds_error=False, fill_value=None) for k in range(3)]
    AT, WB = M["at"], M["wb"]

    def s_of(xx, zz):
        a = np.interp(xx, x, AT); b = np.interp(xx, x, WB)
        return (zz - a) / max(b - a, 1e-6)

    def dirn(xx, zz):
        st = np.array([f((xx, float(np.clip(s_of(xx, zz), 0, 1)))) for f in itp]).ravel()
        _, s3, th = principal2(st[None, :])
        return np.array([math.cos(th[0]), math.sin(th[0])]), float(s3[0])

    def half(x0, z0, sgn):
        pts = [(x0, z0)]; s3s = []
        prev = np.array([0.0, float(sgn)])
        for _ in range(4000):
            xx, zz = pts[-1]
            d, s3 = dirn(xx, zz)
            if d @ prev < 0:
                d = -d
            d2, _ = dirn(*(np.array([xx, zz]) + 0.5 * step * d))
            if d2 @ d < 0:
                d2 = -d2
            nxt = np.array([xx, zz]) + step * d2
            prev = d2; s3s.append(s3)
            s = s_of(*nxt)
            if abs(nxt[0]) > L / 2 - 0.05 or s <= 0 or s >= 1:
                xa = float(np.clip(nxt[0], -L / 2 + 0.05, L / 2 - 0.05))
                pts.append((xa, float(np.interp(xa, x, AT if s <= 0.5 else WB))))
                return pts, s3s, (s <= 0.5) == (sgn < 0)
            pts.append((float(nxt[0]), float(nxt[1])))
        return pts, s3s, False

    lines = []
    for x0 in x_starts:
        z0 = 0.5 * (np.interp(x0, x, AT) + np.interp(x0, x, WB))
        dn, s3d, okd = half(x0, z0, -1)
        up, s3u, oku = half(x0, z0, +1)
        lines.append(dict(x0=float(x0), pts=np.array(up[::-1] + dn[1:]), s3_mean=float(np.mean(s3d + s3u)) if s3d + s3u else 0.0,
                          ok=bool(okd and oku)))
    return lines


def _simplify(pts, n=4):
    seg = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    t = np.linspace(0, seg[-1], n)
    return np.stack([np.interp(t, seg, pts[:, 0]), np.interp(t, seg, pts[:, 1])], 1), float(seg[-1])


def design_arch(params: Optional[Dict[str, Any]] = None,
                load_patterns: Sequence[str] = ("full", "half_left", "half_right"),
                spacing: float = 1.45, d_min: float = 0.45) -> Dict[str, Any]:
    """Axis + (with a deck) plane model, trabeculae from the half-span patterns and region stresses."""
    if not (math.isfinite(spacing) and spacing >= 0.2):
        raise ValueError("arch: spacing beleczek musi być >= 0.2 m")
    if not (math.isfinite(d_min) and d_min >= 0.0):
        raise ValueError("arch: d_min musi być >= 0")
    axis = funicular_axis(params)
    p = axis["params"]
    x = axis["x"]
    out: Dict[str, Any] = dict(
        params=p, x=x.round(4).tolist(), z_axis=axis["z"].round(5).tolist(), w_kN_m=axis["w"].round(3).tolist(),
        t_rib=t_rib(x, p).round(4).tolist(), b_arch=b_arch(x, p).round(4).tolist(), a_arch=a_arch(x, p).round(4).tolist(),
        H_G_kN=round(axis["H"], 2), V_G_kN=round(axis["V"], 2), rise_m=round(axis["f"], 4),
        rise_to_span=round(axis["f"] / p["L"], 4), iterations=axis["iters"],
        dev_from_parabola_m=round(axis["dev_from_parabola"], 4),
        springing_slope_deg=round(math.degrees(math.atan(abs(float(axis["zp"][0])))), 2),
        sigma_axial_G_mpa=dict(crown=round(float(axis["sigma_axial_mpa"][len(x) // 2]), 3),
                               springing=round(float(axis["sigma_axial_mpa"][0]), 3)),
        equilibrium=thrust_line_check(axis), trabeculae=[], plane_model={}, load_patterns=[],
        axis_converged=axis["converged"],
    )
    warnings_: List[str] = []
    if not axis["converged"]:
        warnings_.append("Oś łuku nie zbiegła się w limicie iteracji — sprawdź parametry.")
    out["warnings"] = warnings_
    if not p["DECK"]:
        return out
    pats = [PATTERN_ALIASES.get(str(s).lower(), s) for s in load_patterns]
    M = plane_model(axis, pats)
    d = axis["d"]
    zone = np.abs(x[d > d_min])
    if zone.size == 0:
        warnings_.append("Brak przestrzeni na beleczki (wysokość < d_min na całym przęśle).")
        x_in = p["L"] / 2
    else:
        x_in = float(zone.min())
    starts, xx = [], x_in + 0.6
    while xx < p["L"] / 2 - 0.6:
        starts.append(xx); xx += spacing
    starts = [-s for s in starts] + starts
    regions = M["region"]
    for case, R in M["res"].items():
        s1, s3, _ = principal2(R["sig"])
        out["plane_model"][case] = {
            r: dict(s1_max_mpa=round(float(s1[regions == r].max() / 1e3), 3), s3_min_mpa=round(float(s3[regions == r].min() / 1e3), 3))
            for r in ("luk", "beleczki", "pomost")}
        out["plane_model"][case]["uz_min_mm"] = round(float(R["u"][1::2].min() * 1e3), 3)
    out["load_patterns"] = pats
    families = [c for c in ("G+half_left", "G+half_right") if c in M["res"]] or [c for c in M["res"] if c != "G"]
    for case in families:
        for ln in trace_family(M, case, starts, p["L"]):
            pts4, Ltr = _simplify(ln["pts"], 4)
            out["trabeculae"].append(dict(family=case, x0=round(ln["x0"], 3), pts=pts4.round(4).tolist(), length_m=round(Ltr, 3),
                                          s3_mean_kpa=round(ln["s3_mean"], 1), deck_to_arch=ln["ok"]))
    out["x_core_m"] = round(x_in, 3)
    if not any(t["deck_to_arch"] for t in out["trabeculae"]):
        warnings_.append("Żadna beleczka nie łączy pomostu z łukiem — za mała wysokość między nimi albo za duży rozstaw.")
    return out


# ------------------------------------------------------------------------------------------- 3. spec
def generate_arch_support_spec(
    params: Optional[Dict[str, Any]] = None,
    load_patterns: Sequence[str] = ("full", "half_left", "half_right"),
    project_name: str = "Kladka_Luk_Funikularny",
    material_id: str = "reinforced_concrete",
    model_scale: float = 100.0,
    target_safety_factor: float = 2.0,
    trab_radius_m: float = 0.13,
    spacing: float = 1.45,
    d_min: float = 0.45,
    segments_per_half: int = 6,
    design: Optional[Dict[str, Any]] = None,
):
    """BionicSpec (model mm = m * 1000 / model_scale) + audit (the `design_arch` result)."""
    from biotopo.materials import get_material
    from biotopo.models import (BionicParameters, BionicSpec, FunctionalZone, LoadSettings, OptimizerSettings,
                                OrganicStroke)

    if not (math.isfinite(model_scale) and 1.0 <= model_scale <= 500.0):
        raise ValueError("model_scale must be in [1.0, 500.0].")
    if int(segments_per_half) < 1:
        raise ValueError("segments_per_half musi być >= 1")
    if not (math.isfinite(trab_radius_m) and trab_radius_m > 0.0):
        raise ValueError("trab_radius_m musi być > 0")
    D = design or design_arch(params, load_patterns, spacing=spacing, d_min=d_min)
    p = D["params"]
    k = 1000.0 / float(model_scale)
    mat = get_material(material_id)
    x = np.asarray(D["x"]); z = np.asarray(D["z_axis"]); tr = np.asarray(D["t_rib"]); ba = np.asarray(D["b_arch"])
    L = p["L"]
    strokes: List[Any] = []

    def P3(a, b, c):
        return (round(float(a) * k, 4), round(float(b) * k, 4), round(float(c) * k, 4))

    def clamp_r(r):
        return float(np.clip(r, 0.5, 5000.0))

    # segment edges along the span: finer near springings is not needed; equal plan segments per half
    edges = np.linspace(-L / 2, L / 2, 2 * segments_per_half + 1)
    for side in (-1, 1):
        for i in range(len(edges) - 1):
            xa, xb = edges[i], edges[i + 1]
            sel = (x >= xa - 1e-9) & (x <= xb + 1e-9)
            xs_, zs_ = x[sel], z[sel]
            pick = np.unique(np.linspace(0, len(xs_) - 1, 4).round().astype(int))
            ys_ = side * np.interp(xs_[pick], x, ba) / 2
            tm = float(np.mean(tr[sel]))
            r = clamp_r(0.5 * tm * k)
            strokes.append(OrganicStroke(
                name=f"zebro_{'L' if side < 0 else 'P'}_{i + 1}", kind="spine",
                points=[P3(a, b, c) for a, b, c in zip(xs_[pick], ys_, zs_[pick])],
                radius_start=round(r, 4), radius_end=round(clamp_r(r * 0.999), 4),
                flatten_y=round(float(np.clip(p["W_RIB"] / max(tm, 1e-6), 0.04, 5.0)), 4), flatten_z=1.0))
    # shell between the ribs (plate, one per segment: width and thickness independent)
    for i in range(len(edges) - 1):
        xa, xb = edges[i], edges[i + 1]
        sel = (x >= xa - 1e-9) & (x <= xb + 1e-9)
        hw = 0.5 * max(float(np.mean(ba[sel])) - p["W_RIB"], 0.05)
        ht = 0.5 * p["T_SHELL"]
        r = clamp_r(hw * k)
        strokes.append(OrganicStroke(
            name=f"lupina_{i + 1}", kind="plate",
            points=[P3(x[sel][0], 0.0, z[sel][0]), P3(x[sel][-1], 0.0, z[sel][-1])],
            radius_start=round(r, 4), radius_end=round(r, 4), flatten_y=1.0,
            flatten_z=round(float(np.clip(ht / hw, 0.04, 5.0)), 5), mode_hint="solid_shell"))
    zones: List[Any] = []
    for side, tag in ((-1, "L"), (1, "P")):
        xs_ = side * L / 2
        zones.append(FunctionalZone(
            name=f"klykiec_{tag}", role="ground_contact", shape="box",
            center=P3(xs_ + side * 0.15, 0.0, max(p["Z_S"] - 0.5 * float(tr[0]), 0.05) / 2),
            radius=round(max(0.6, 0.45 * k), 4), hole_radius=round(max(0.6, 0.5 * float(ba[0]) * k + p["W_RIB"] * k / 2), 4),
            height=round(max(0.6, max(p["Z_S"] - 0.5 * float(tr[0]), 0.05) * k), 4)))
    surface_kpa = 0.0
    if p["DECK"]:
        xd = np.linspace(-p["DECK_HALF"], p["DECK_HALF"], 2 * segments_per_half + 1)
        zd = deck_top(xd, p) - p["T_DECK"] / 2
        hw = p["B_DECK"] / 2
        r = clamp_r(hw * k)
        surface_kpa = float(p["Q_CROWD"])
        for i in range(len(xd) - 1):
            strokes.append(OrganicStroke(
                name=f"pomost_{i + 1}", kind="plate", points=[P3(xd[i], 0.0, zd[i]), P3(xd[i + 1], 0.0, zd[i + 1])],
                radius_start=round(r, 4), radius_end=round(r, 4), flatten_y=1.0,
                flatten_z=round(float(np.clip(p["T_DECK"] / 2 / hw, 0.04, 5.0)), 5), flat_top=True,
                surface_pressure_kpa=surface_kpa, mode_hint="solid_shell"))
        for side, tag in ((-1, "L"), (1, "P")):
            xe = side * (p["DECK_HALF"] - 0.25)
            zb = float(deck_top(np.array([side * p["DECK_HALF"]]), p)[0] - p["T_DECK"])
            zones.append(FunctionalZone(
                name=f"lozysko_pomostu_{tag}", role="ground_contact", shape="box",
                center=P3(xe, 0.0, zb - 0.05), radius=round(max(0.6, 0.25 * k), 4),
                hole_radius=round(max(0.6, hw * k), 4), height=round(max(0.6, 0.1 * k), 4)))
        r_tr = clamp_r(trab_radius_m * k)
        for j, t in enumerate(D["trabeculae"]):
            if not t["deck_to_arch"]:
                continue
            pts = np.asarray(t["pts"])
            for side, tag in ((-1, "L"), (1, "P")):
                ys = side * np.interp(pts[:, 0], x, ba) / 2
                strokes.append(OrganicStroke(
                    name=f"beleczka_{tag}_{j + 1}", kind="spine",
                    points=[P3(a, b, c) for (a, c), b in zip(pts, ys)],
                    radius_start=round(r_tr, 4), radius_end=round(r_tr, 4)))
    z_top = (float(deck_top(np.array([0.0]), p)[0]) if p["DECK"] else float(np.max(z) + tr.max() / 2)) + 0.1
    x_ext = max(L / 2 + 0.6, p["DECK_HALF"] + 0.1 if p["DECK"] else 0.0)
    y_ext = max(float(ba.max()) / 2 + p["W_RIB"], p["B_DECK"] / 2 if p["DECK"] else 0.0) + 0.2
    spec = BionicSpec(
        project_name=project_name,
        description=(f"Łuk funikularny {L:.1f} m (strzałka {D['rise_m']:.2f} m, H(G) = {D['H_G_kN']:.0f} kN), "
                     f"beleczki z obwiedni {', '.join(D['load_patterns']) or '—'}, skala 1:{int(round(model_scale))}."),
        bounding_box_mm=(round(2 * x_ext * k, 2), round(2 * y_ext * k, 2), round(z_top * k + 2.0, 2)),
        zones=zones,
        strokes=strokes,
        # not "bionic_architecture": since pkt 46 that archetype explicitly switches to the room/dome template and
        # ignores all strokes (D4 verification, pkt 84); the bridge is a stroke skeleton like the kladka-kosc r6 spec
        bionic=BionicParameters(archetype="mechanical_bracket", construction_mode="solid_shell", bio_pattern="solid",
                                volume_fraction=0.22, smoothing_iterations=6, flat_base_cut=True),
        material=mat.id,
        print_material="pla",
        loads=LoadSettings(gravity_g=1.0, gravity_dir=(0.0, 0.0, -1.0), model_scale=float(model_scale),
                           include_self_weight=True, primary_load_mode="custom", primary_load_dir=(0.0, 0.0, -1.0)),
        optimizer=OptimizerSettings(method="sko_tree", target_safety_factor=float(target_safety_factor)),
        ai_reasoning=(f"Oś łuku z równowagi pod ciężarem zależnym od kształtu ({D['iterations']} iteracji, odchyłka od "
                      f"paraboli {D['dev_from_parabola_m'] * 100:.1f} cm); beleczki = trajektorie σ3 przy tłumie na "
                      "połowach przęsła, krzyżujące się w kratę."),
    )
    audit = {k_: v for k_, v in D.items() if k_ not in ("x", "z_axis", "w_kN_m", "t_rib", "b_arch", "a_arch")}
    audit.update(model_scale=float(model_scale), material_id=mat.id, strokes=len(strokes),
                 trabeculae_used=sum(1 for t in D["trabeculae"] if t["deck_to_arch"]),
                 note_bearings="Łożyska pomostu są w specyfikacji utwierdzeniem (ground_contact); w naturze przesuwne.")
    return spec, audit

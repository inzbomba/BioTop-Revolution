"""Shell form-finding from force equilibrium (force density / constant projected membrane force).

The shell is a membrane with constant horizontal (projected) force n0 in every direction, i.e. a force-density net
with one density. Vertical equilibrium of the projected net:

    n0 * laplacian(z) = -p(x, y, z)        inside the plan domain
    z = z_edge(x, y)                       on the outer edge and on the edges of openings

p is shape dependent: uniform layers + self weight of the shell on its true (sloped) area + optional soil whose
depth follows the shell (constant cover) or fills up to a level (soil = level - top of shell). The non-linear
part is solved by fixed-point iteration; n0 is either given or found so that the crown reaches `crown_z`.

Openings are holes in the plan domain whose edge height is prescribed (e.g. the upper chord of an arch over a
window): that is the boundary condition. Openings may cross the outer edge (a notch / "eye").


Units: m, kN, kPa (kN/m2), kN/m3. Output is plain data (grid of heights + thickness + opening outlines), ready to
feed a future `kind: "shell"` primitive (see `ShellForm.primitive()`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

XY = Tuple[float, float]


# ------------------------------------------------------------------------------------------- geometry helpers
def ellipse_outline(a: float, b: float, n: int = 180, center: XY = (0.0, 0.0)) -> List[XY]:
    t = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    return [(float(center[0] + a * math.cos(v)), float(center[1] + b * math.sin(v))) for v in t]


def points_in_polygon(x: np.ndarray, y: np.ndarray, poly: Sequence[XY]) -> np.ndarray:
    """Even-odd ray casting, vectorised over points."""
    P = np.asarray(poly, dtype=np.float64)
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    inside = np.zeros(np.broadcast(x, y).shape, dtype=bool)
    x1, y1 = P[:, 0], P[:, 1]
    x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
    for a, b, c, d in zip(x1, y1, x2, y2):
        cond = (b > y) != (d > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            xint = a + (y - b) * (c - a) / (d - b)
        inside ^= cond & (x < xint)
    return inside


def _edge_z_list(edge_z: Union[float, Sequence[float]], n: int) -> np.ndarray:
    if isinstance(edge_z, (int, float)):
        return np.full(n, float(edge_z))
    z = np.asarray(edge_z, dtype=np.float64)
    if z.shape != (n,):
        raise ValueError(f"edge_z: oczekiwano {n} wysokości (po jednej na wierzchołek), podano {z.shape}")
    return z


def _sample_polyline(poly: np.ndarray, z: np.ndarray, ds: float) -> Tuple[np.ndarray, np.ndarray]:
    """Closed polygon -> dense samples (xy, z) with z linear along every edge."""
    pts, zs = [], []
    n = len(poly)
    for i in range(n):
        p0, p1 = poly[i], poly[(i + 1) % n]
        z0, z1 = z[i], z[(i + 1) % n]
        k = max(1, int(math.ceil(float(np.linalg.norm(p1 - p0)) / ds)))
        t = np.arange(k) / k
        pts.append(p0[None, :] + t[:, None] * (p1 - p0)[None, :])
        zs.append(z0 + t * (z1 - z0))
    return np.concatenate(pts), np.concatenate(zs)


def arch_opening(
    name: str,
    center_xy: XY,
    facing_deg: float,
    width: float,
    rise: float,
    depth: float,
    spring_z: float = 0.0,
    reach: float = 6.0,
    shape_exp: float = 2.2,
    crown_exp: float = 0.42,
    n: int = 41,
) -> Dict[str, Any]:
    """Opening ("eye") at the shell edge whose edge is the upper chord of an arch.

    The opening is a notch: its outer part lies outside the shell plan, so it cuts the edge. `center_xy` is the
    middle of the arch chord on the shell edge, `facing_deg` the outward direction (0 = +x), `width` the chord,
    `depth` how far the arch bows into the plan (parabolic plan), `rise` the arch height above `spring_z`
    (profile (1 - |u/w|^shape_exp)^crown_exp, as dom-wzgorze-v2 z_up). Returns {name, polygon, edge_z}.
    """
    c, s = math.cos(math.radians(facing_deg)), math.sin(math.radians(facing_deg))
    hw = 0.5 * width
    u = np.linspace(-hw, hw, n)
    w = np.clip(np.abs(u) / hw, 0.0, 1.0)
    v_in = -depth * (1.0 - w ** 2)                       # into the plan (outward normal is +v)
    z_edge = spring_z + rise * (1.0 - w ** shape_exp) ** crown_exp
    # close the notch far outside the plan at spring level (those edges are outside the domain: unused)
    u_all = np.concatenate([u, [hw, -hw]])
    v_all = np.concatenate([v_in, [reach, reach]])
    z_all = np.concatenate([z_edge, [spring_z, spring_z]])
    gx = center_xy[0] + v_all * c - u_all * s
    gy = center_xy[1] + v_all * s + u_all * c
    return {"name": name, "polygon": [(float(a), float(b)) for a, b in zip(gx, gy)], "edge_z": z_all.tolist()}


def _self_intersects(poly: np.ndarray) -> bool:
    """True if two non-adjacent edges of the closed polygon cross (O(n^2), vectorised per edge)."""
    a = poly
    b = np.roll(poly, -1, axis=0)
    n = len(a)

    def orient(p, q, r):
        return np.sign((q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0]))

    for i in range(n):
        j = np.arange(i + 2, n)
        if i == 0:
            j = j[j != n - 1]
        if len(j) == 0:
            continue
        o1 = orient(a[i], b[i], a[j]); o2 = orient(a[i], b[i], b[j])
        o3 = orient(a[j], b[j], a[i][None, :]); o4 = orient(a[j], b[j], b[i][None, :])
        if np.any((o1 * o2 < 0) & (o3 * o4 < 0)):
            return True
    return False


def _max_slope_deg(Z: np.ndarray, h: float) -> Optional[float]:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        gx, gy = np.gradient(Z, h)
        g = np.hypot(gx, gy)
    return round(float(np.degrees(np.arctan(np.nanmax(g)))), 2) if np.isfinite(g).any() else None


# ------------------------------------------------------------------------------------------- result
@dataclass
class ShellForm:
    xs: np.ndarray
    ys: np.ndarray
    Z: np.ndarray                    # (nx, ny); NaN outside the plan domain
    inside: np.ndarray
    thickness: float
    n0: float
    outline: List[XY]
    holes: List[Dict[str, Any]]
    info: Dict[str, Any] = field(default_factory=dict)
    spring_z: Union[float, Sequence[float]] = 0.0

    @property
    def h(self) -> float:
        return float(self.xs[1] - self.xs[0])

    def z_at(self, x, y) -> np.ndarray:
        from scipy.interpolate import RegularGridInterpolator

        Zf = np.where(self.inside, self.Z, np.nan)
        f = RegularGridInterpolator((self.xs, self.ys), Zf, bounds_error=False, fill_value=np.nan)
        x = np.asarray(x, float)
        y = np.asarray(y, float)
        return f(np.column_stack([x.ravel(), y.ravel()])).reshape(x.shape)

    def primitive(self, model_scale: float = 1.0, name: str = "shell") -> Dict[str, Any]:
        """Proposed contract of a future `kind: "shell"` stroke (heightfield, mid-surface, model mm).

        SDF of the primitive: |z - z_mid(x, y)| * cos(slope) - t/2 inside the plan mask, plan mask = grid cells
        with z defined (openings already excluded). Units in the model: mm = m * 1000 / model_scale.
        """
        k = 1000.0 / float(model_scale)
        z = np.where(self.inside, self.Z, np.nan) * k
        return {
            "kind": "shell",
            "name": name,
            "representation": "heightfield",
            "grid": {"x0_mm": float(self.xs[0] * k), "y0_mm": float(self.ys[0] * k), "h_mm": self.h * k,
                     "nx": int(len(self.xs)), "ny": int(len(self.ys))},
            "z_mid_mm": [[None if not np.isfinite(v) else round(float(v), 4) for v in row] for row in z],
            "thickness_mm": round(self.thickness * k, 4),
            "openings": [{"name": hh["name"], "polygon_mm": [(round(a * k, 4), round(b * k, 4)) for a, b in hh["polygon"]]}
                         for hh in self.holes],
        }

    def summary(self) -> Dict[str, Any]:
        d = dict(self.info)
        d.update(n0_kN_m=round(self.n0, 4), thickness_m=self.thickness, grid_h_m=self.h,
                 nx=int(len(self.xs)), ny=int(len(self.ys)), nodes=int(self.inside.sum()))
        return d


# ------------------------------------------------------------------------------------------- the flattest place
FLAT_LIMIT, KNOCK_DOWN = 3.0, 0.2                 # wanted factor against buckling; share of the ideal value left by small errors of shape


def flat_place(xs: np.ndarray, ys: np.ndarray, Z: np.ndarray, inside: np.ndarray, p_kpa: np.ndarray, thickness: float, e_mpa: float = 11000.0,
               nu: float = 0.2) -> Optional[Dict[str, Any]]:
    """Factor against buckling where the shell is flattest for its load (m, kPa, MPa); None for a grid too small to tell.

    Doubly curved: p_cr = 0.2 * 2E / sqrt(3(1 - nu2)) * t2 / (R1 R2). Nearly a cylinder: the bending stiffness of the strip still
    holds it, p_cr = 3 E t3 / (12 (1 - nu2) R3). Curvature and load are taken at the same place, over about a fifth of the span:
    "flattest times heaviest" of different places gave a false alarm in a finished project. `e_mpa`: default is concrete in the long run.
    """
    from scipy.ndimage import distance_transform_edt, gaussian_filter

    h = float(xs[1] - xs[0])
    window = max(4.0 * h, 0.2 * float(min(np.ptp(xs[inside.any(1)]), np.ptp(ys[inside.any(0)]))))
    away = distance_transform_edt(inside) * h
    calm = away >= max(3.0 * h, 0.25 * window)
    if int(calm.sum()) < 9:
        return None
    filled = Z[tuple(distance_transform_edt(~inside, return_indices=True)[1])]
    load = np.where(inside, p_kpa, 0.0)

    def smooth(q: np.ndarray) -> np.ndarray:
        s = 0.25 * window / h
        return gaussian_filter(np.where(inside, q, 0.0), s) / np.maximum(gaussian_filter(inside.astype(float), s), 1e-9)

    zx, zy = np.gradient(filled, h)
    zxx, zxy = np.gradient(zx, h)
    zyx, zyy = np.gradient(zy, h)
    core = away > 2.9 * h                                                         # second differences next to the edge mix in the filled values
    zxx, zyy, zxy = (np.where(core, q, 0.0) for q in (zxx, zyy, 0.5 * (zxy + zyx)))
    share = np.maximum(smooth(core.astype(float)), 1e-9)
    zxx, zyy, zxy, q = smooth(zxx) / share, smooth(zyy) / share, smooth(zxy) / share, smooth(load)
    w2 = 1.0 + zx ** 2 + zy ** 2
    gauss = (zxx * zyy - zxy ** 2) / w2 ** 2
    mean = ((1.0 + zy ** 2) * zxx - 2.0 * zx * zy * zxy + (1.0 + zx ** 2) * zyy) / (2.0 * w2 ** 1.5)
    k1 = np.abs(mean) + np.sqrt(np.maximum(mean ** 2 - gauss, 0.0))               # the stronger curvature
    e = e_mpa * 1e3
    double = KNOCK_DOWN * 2.0 * e / math.sqrt(3.0 * (1.0 - nu ** 2)) * thickness ** 2 * np.abs(gauss)
    strip = 3.0 * e * thickness ** 3 / (12.0 * (1.0 - nu ** 2)) * k1 ** 3
    factor = np.where(calm, np.maximum(double, strip) / np.maximum(q, 1e-9), np.inf)
    i, j = np.unravel_index(int(np.argmin(factor)), factor.shape)
    return {"factor": round(float(np.quantile(factor[calm], 0.05)), 2), "at_m": [round(float(xs[i]), 2), round(float(ys[j]), 2)],
            "radius_m": round(float(1.0 / math.sqrt(max(abs(float(gauss[i, j])), 1e-9))), 1), "limit": FLAT_LIMIT, "e_mpa": e_mpa}


def flat_notice(flat: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    from biotopo.notices import below, notice, pl_num

    if flat is None or flat["factor"] >= flat["limit"]:
        return None
    k, at = below(float(flat["factor"]), float(flat["limit"])), f"x = {flat['at_m'][0]:g} m, y = {flat['at_m'][1]:g} m"
    return notice(
        "shell_too_flat",
        f"Powłoka jest za płaska koło {pl_num(at.replace(', y', '; y'))}: zapas na wyboczenie ze wzoru ok. {pl_num(k)}, a potrzeba co najmniej {flat['limit']:g}. Ugięcie tego nie pokaże. "
        "Podnieś szczyt, obniż łuki otworów (szczyt otworu wyraźnie niżej niż szczyt powłoki), pogrub powłokę albo dodaj żebra.",
        f"The shell is too flat near {at}: the factor against buckling from the formula is about {k}, at least {flat['limit']:g} is needed. The deflection does not show it. "
        "Raise the crown, lower the arches of the openings (their top well below the top of the shell), thicken the shell or add ribs.")


# ------------------------------------------------------------------------------------------- a project from the form
def shell_spec(form: "ShellForm", project_name: str = "Powloka_Z_Rownowagi", material_id: str = "reinforced_concrete", model_scale: float = 50.0, live_kpa: float = 1.0):
    """BionicSpec of a found form: the shell, a rim that stands on the ground, an arch along each opening, supports along the rim and
    a load on the whole surface and on each half. Model mm = m * 1000 / model_scale, moved to the middle of the envelope."""
    from biotopo.models import BionicParameters, BionicSpec, FunctionalZone, LoadSettings, OrganicStroke

    k = 1000.0 / float(model_scale)
    outline = np.asarray(form.outline, float)
    z_in = form.Z[form.inside]
    edge = _rim_heights(form, outline)
    rim = max(0.75 * form.thickness, 0.010 * float(np.ptp(outline, axis=0).max()))                 # radius [m]
    lo = np.array([*outline.min(0), min(float(edge.min()), float(z_in.min()))]) - rim
    hi = np.array([*outline.max(0), float(z_in.max()) + 0.5 * form.thickness]) + np.array([rim, rim, 0.0])
    mid = 0.5 * (lo + hi)

    def mm(pts: np.ndarray) -> List[Tuple[float, float, float]]:
        return [tuple(round(float(v), 3) for v in q) for q in (np.asarray(pts, float) - mid) * k]

    sd = form.primitive(model_scale=model_scale)
    g = sd["grid"]
    g["x0_mm"], g["y0_mm"] = round(g["x0_mm"] - mid[0] * k, 4), round(g["y0_mm"] - mid[1] * k, 4)
    sd["z_mid_mm"] = [[None if v is None else round(v - mid[2] * k, 4) for v in row] for row in sd["z_mid_mm"]]
    sd["openings"] = [{**o, "polygon_mm": [(round(a - mid[0] * k, 3), round(b - mid[1] * k, 3)) for a, b in o["polygon_mm"]]} for o in sd["openings"]]
    strokes = [OrganicStroke(name="powloka", kind="shell", points=[], shell_data={q: sd[q] for q in ("grid", "z_mid_mm", "thickness_mm", "openings")})]

    def line(name: str, pts: np.ndarray, r: float) -> None:
        for n, i in enumerate(range(0, len(pts) - 1, 5), 1):
            strokes.append(OrganicStroke(name=f"{name}_{n}", kind="spine", points=mm(pts[i:i + 6]), radius_start=round(r * k, 3), radius_end=round(r * k, 3)))

    holes = [np.asarray(q["polygon"], float) for q in form.holes]
    ring = np.column_stack([outline, edge])
    ring = _even(np.vstack([ring, ring[:1]]), 48)
    free = np.zeros(len(ring), bool)
    for poly in holes:
        free |= points_in_polygon(ring[:, 0], ring[:, 1], poly)
    for n, run in enumerate(_runs(~free), 1):
        line(f"obrzeze_{n}", ring[run], rim)
    for n, q in enumerate(form.holes, 1):
        poly = np.column_stack([np.asarray(q["polygon"], float), np.asarray(q["edge_z"], float)])
        poly = _even(np.vstack([poly, poly[:1]]), 48)
        for m, run in enumerate(_runs(points_in_polygon(poly[:, 0], poly[:, 1], outline)), 1):
            line(f"luk_otworu_{n}_{m}", poly[run], rim)
    feet = [i for i in range(0, len(ring) - 1, 3) if not free[i]]
    zones = [FunctionalZone(name=f"podpora_{n}", role="anchor", shape="box", center=mm(ring[i:i + 1])[0], radius=round(rim * k, 3), hole_radius=round(rim * k, 3), height=round(rim * k, 3)) for n, i in enumerate(feet, 1)]
    loads = LoadSettings(model_scale=float(model_scale), include_self_weight=True, snow_kpa=float(live_kpa),
                         load_cases=[{"name": n, "pattern": n} for n in ("full", "half_x-", "half_x+", "half_y-", "side_y+")])
    return BionicSpec(
        project_name=project_name, description="Powłoka z równowagi sił: pod równym ciężarem jest ściskana, a obrzeże i łuki otworów przejmują rozpór.",
        bounding_box_mm=tuple(round(float(v) * k * 1.02, 3) for v in hi - lo), material=material_id, strokes=strokes, zones=zones, loads=loads,
        bionic=BionicParameters(archetype="organic_sculpt", bio_pattern="solid", construction_mode="solid_shell", internal_core_mode="monolithic_solid", spatial_freedom=0.0, added_branches=False,
                                organic_blend_radius=max(1.5, round(0.5 * rim * k, 3)), flat_base_cut=False))


def _rim_heights(form: "ShellForm", outline: np.ndarray) -> np.ndarray:
    return _edge_z_list(form.spring_z, len(outline))


def _even(pts: np.ndarray, n: int) -> np.ndarray:
    """`n` + 1 points at even distances along a polyline."""
    s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    return np.column_stack([np.interp(np.linspace(0.0, s[-1], n + 1), s, pts[:, i]) for i in range(pts.shape[1])])


def _runs(ok: np.ndarray) -> List[slice]:
    """Unbroken runs of at least two points."""
    out, start = [], None
    for i, v in enumerate([*ok, False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= 2:
                out.append(slice(start, i))
            start = None
    return out


# ------------------------------------------------------------------------------------------- solver
def solve_shell_form(
    outline: Union[Sequence[XY], Dict[str, float]],
    holes: Sequence[Dict[str, Any]] = (),
    spring_z: Union[float, Sequence[float]] = 0.0,
    crown_z: Optional[float] = None,
    n0: Optional[float] = None,
    grid_h: Optional[float] = None,
    thickness: float = 0.20,
    gamma_concrete: float = 25.0,
    q_uniform: float = 0.0,
    soil: Optional[Dict[str, float]] = None,
    max_iter: int = 60,
    tol: float = 1e-6,
) -> ShellForm:
    """Find the funicular shell over a plan `outline` with prescribed edge heights.

    outline   polygon [(x, y), ...] in m, or {"ellipse": [a, b]} (centre 0, 0)
    holes     openings: {"name", "polygon", "edge_z": float | per-vertex list}; see `arch_opening()`
    spring_z  height of the outer edge (scalar or one value per outline vertex)
    crown_z   target height of the highest point of the mid-surface (then n0 is found), or give `n0` [kN/m]
    soil      {"gamma": 19, "cover": 0.5, "layers": 0.2, "level_z": None}: soil on top of the shell; with
              `level_z` the soil fills up to that level (depth = level_z - top of shell, never less than cover)
    """
    if isinstance(outline, dict):
        a, b = outline.get("ellipse", (None, None))
        if not a or not b:
            raise ValueError("outline: podaj wielokąt albo {'ellipse': [a, b]}")
        outline = ellipse_outline(float(a), float(b))
    poly = np.asarray(outline, dtype=np.float64)
    if poly.ndim != 2 or poly.shape[0] < 3 or poly.shape[1] != 2:
        raise ValueError("outline: wielokąt musi mieć co najmniej 3 punkty (x, y)")
    if not np.all(np.isfinite(poly)):
        raise ValueError("outline: współrzędne muszą być skończone")
    if _self_intersects(poly):
        raise ValueError("outline: obrys przecina sam siebie")
    for nm, v in (("crown_z", crown_z), ("n0", n0), ("grid_h", grid_h), ("q_uniform", q_uniform),
                  ("gamma_concrete", gamma_concrete)):
        if v is not None and not math.isfinite(float(v)):
            raise ValueError(f"{nm} musi być liczbą skończoną")
    if q_uniform < 0 or gamma_concrete < 0:
        raise ValueError("q_uniform i gamma_concrete muszą być >= 0")
    if grid_h is not None and grid_h <= 0:
        raise ValueError("grid_h musi być > 0")
    if not np.all(np.isfinite(np.atleast_1d(np.asarray(spring_z, dtype=np.float64)))):
        raise ValueError("spring_z musi być skończone")
    if (crown_z is None) == (n0 is None):
        raise ValueError("Podaj dokładnie jedno z: crown_z (wysokość szczytu) albo n0 (siła błonowa).")
    if not (math.isfinite(thickness) and thickness > 0.0):
        raise ValueError("thickness musi być > 0")
    if n0 is not None and not n0 > 0.0:
        raise ValueError("n0 musi być > 0")
    soil = dict(soil or {})
    for key in ("gamma", "cover", "layers", "level_z"):
        if soil.get(key) is not None and not math.isfinite(float(soil[key])):
            raise ValueError(f"soil.{key} musi być liczbą skończoną")
    if soil and (float(soil.get("gamma", 19.0)) < 0 or float(soil.get("cover", 0.0)) < 0 or float(soil.get("layers", 0.0)) < 0):
        raise ValueError("soil: gamma, cover, layers muszą być >= 0")
    g_s = float(soil.get("gamma", 19.0)) if soil else 0.0
    cover = float(soil.get("cover", 0.0)) if soil else 0.0
    layers = float(soil.get("layers", 0.0)) if soil else 0.0
    level_z = soil.get("level_z") if soil else None

    lo, hi = poly.min(0), poly.max(0)
    span = float(max(hi - lo))
    hg = float(grid_h) if grid_h else span / 120.0
    pad = 2.0 * hg
    xs = np.arange(lo[0] - pad, hi[0] + pad + 1e-9, hg)
    ys = np.arange(lo[1] - pad, hi[1] + pad + 1e-9, hg)
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    inside = points_in_polygon(X, Y, poly)
    hole_list: List[Dict[str, Any]] = []
    for i, hh in enumerate(holes or ()):
        hp = np.asarray(hh["polygon"], dtype=np.float64)
        if hp.ndim != 2 or len(hp) < 3:
            raise ValueError(f"holes[{i}]: wielokąt otworu musi mieć co najmniej 3 punkty")
        hz = _edge_z_list(hh.get("edge_z", 0.0), len(hp))
        if not (np.all(np.isfinite(hp)) and np.all(np.isfinite(hz))):
            raise ValueError(f"holes[{i}]: współrzędne i edge_z muszą być skończone")
        hole_list.append({"name": str(hh.get("name") or f"otwor_{i + 1}"), "poly": hp, "z": hz})
        inside &= ~points_in_polygon(X, Y, hp)
    # keep one-cell border free so every inside node has 4 grid neighbours
    inside[[0, -1], :] = False
    inside[:, [0, -1]] = False
    n = int(inside.sum())
    if n < 9:
        raise ValueError("Za mało węzłów siatki w obrysie — zmniejsz grid_h.")

    # boundary heights: outer edge outside openings + opening edges inside the outline
    ds = 0.25 * hg
    ozs = _edge_z_list(spring_z, len(poly))
    bxy, bz = _sample_polyline(poly, ozs, ds)
    keep = np.ones(len(bxy), bool)
    for hh in hole_list:
        keep &= ~points_in_polygon(bxy[:, 0], bxy[:, 1], hh["poly"])
    B_xy, B_z, B_t = [bxy[keep]], [bz[keep]], [np.zeros(int(keep.sum()), int)]
    for k, hh in enumerate(hole_list, start=1):
        hxy, hz = _sample_polyline(hh["poly"], hh["z"], ds)
        kk = points_in_polygon(hxy[:, 0], hxy[:, 1], poly)
        B_xy.append(hxy[kk]); B_z.append(hz[kk]); B_t.append(np.full(int(kk.sum()), k))
    B_xy = np.concatenate(B_xy); B_z = np.concatenate(B_z); B_t = np.concatenate(B_t)
    from scipy.spatial import cKDTree

    tree = cKDTree(B_xy)

    idx = -np.ones(X.shape, int)
    idx[inside] = np.arange(n)
    I, J = np.nonzero(inside)
    k_in = idx[I, J]
    rows, cols, vals = [k_in], [k_in], [np.full(n, -4.0)]
    rhs_b = np.zeros(n)
    links_in, links_zb, links_type = [], [], []
    for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        I2, J2 = I + di, J + dj
        ins = inside[I2, J2]
        rows.append(k_in[ins]); cols.append(idx[I2[ins], J2[ins]]); vals.append(np.ones(int(ins.sum())))
        out_nodes = np.column_stack([X[I2[~ins], J2[~ins]], Y[I2[~ins], J2[~ins]]])
        # boundary value at the link crossing: nearest boundary sample to the midpoint of the link
        mids = 0.5 * (out_nodes + np.column_stack([X[I[~ins], J[~ins]], Y[I[~ins], J[~ins]]]))
        _, kb = tree.query(mids)
        np.subtract.at(rhs_b, k_in[~ins], B_z[kb])
        links_in.append(k_in[~ins]); links_zb.append(B_z[kb]); links_type.append(B_t[kb])
    Lap = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)) / hg ** 2
    rhs_b /= hg ** 2
    links_in = np.concatenate(links_in); links_zb = np.concatenate(links_zb); links_type = np.concatenate(links_type)

    Zfull = np.full(X.shape, np.nan)
    off = 0.5 * thickness + layers

    def loads(z):
        Zg = np.where(inside, 0.0, np.nan)
        Zg[inside] = z
        # slope from neighbours that are inside (one-sided at the edge)
        Zp = np.where(inside, Zg, np.nan)
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN pairs at isolated edge nodes -> slope 0
            gx = np.nanmean(np.stack([(np.roll(Zp, -1, 0) - Zp) / hg, (Zp - np.roll(Zp, 1, 0)) / hg]), axis=0)
            gy = np.nanmean(np.stack([(np.roll(Zp, -1, 1) - Zp) / hg, (Zp - np.roll(Zp, 1, 1)) / hg]), axis=0)
        slope = np.sqrt(1.0 + np.nan_to_num(gx) ** 2 + np.nan_to_num(gy) ** 2)[inside]
        p_sw = gamma_concrete * thickness * slope
        p_const = q_uniform + p_sw
        if level_z is not None and g_s > 0.0:
            act = (float(level_z) - (z + off)) > cover
            diag = np.where(act, g_s, 0.0)
            pc = p_const + np.where(act, g_s * (float(level_z) - off), g_s * cover)
        else:
            diag = np.zeros(n)
            pc = p_const + g_s * cover
        return diag, pc, p_sw

    def solve_for(n0_val, z0, strict=False):
        z = z0.copy()
        it = 0
        dz = math.inf
        for it in range(max_iter):
            diag, pc, _ = loads(z)
            M = (n0_val * Lap - sp.diags(diag)).tocsc()
            znew = spla.spsolve(M, n0_val * rhs_b - pc)
            dz = float(np.abs(znew - z).max())
            z = 0.5 * (z + znew) if it < 3 else znew
            if dz < tol:
                break
        if strict and not (np.all(np.isfinite(z)) and dz < 100.0 * tol):
            raise ValueError(f"Forma powłoki nie zbiega się (zmiana {dz:.1e} m po {it + 1} iteracjach) — "
                             "zwiększ n0 / obniż crown_z albo zmniejsz obciążenie zależne od kształtu.")
        return z, it + 1

    z0 = np.full(n, float(np.mean(B_z)))
    steps = 0
    if n0 is None:
        target = float(crown_z)
        if target <= float(B_z.max()):
            raise ValueError("crown_z musi być wyżej niż najwyższa krawędź (obrys i otwory).")
        # rise ~ 1/n0 for a fixed load; with shape-dependent load: secant on (log n0, log rise) inside a bracket
        base = float(B_z.max())
        want = math.log(target - base)
        # start: linear problem with the load of a flat shell, z = z_harm + z_p / n0 (exact superposition)
        Lc = Lap.tocsc()
        z_harm = spla.spsolve(Lc, rhs_b)
        p_flat = q_uniform + gamma_concrete * thickness + g_s * cover
        if level_z is not None and g_s > 0.0:
            p_flat = q_uniform + gamma_concrete * thickness + g_s * max(cover, float(level_z) - off - float(np.mean(B_z)))
        z_p = spla.spsolve(Lc, -np.full(n, max(p_flat, 1e-9)))
        a_lo, a_hi = 1e-9, 1e9
        for _ in range(200):
            a_mid = math.sqrt(a_lo * a_hi)
            if float(np.max(z_harm + z_p / a_mid)) > target:
                a_lo = a_mid
            else:
                a_hi = a_mid
            if a_hi / a_lo < 1.0001:
                break
        n_val = math.sqrt(a_lo * a_hi)
        lo_n, hi_n = 0.0, math.inf        # rise(lo_n) > target > rise(hi_n)
        pts: List[Tuple[float, float]] = []
        z = z_harm + z_p / n_val
        for steps in range(1, 50):
            z_new, _ = solve_for(n_val, z)
            rise = float(z_new.max()) - base if np.all(np.isfinite(z_new)) else math.inf
            if np.isfinite(rise):
                z = z_new
            if abs(rise + base - target) < 1e-5 * max(1.0, abs(target)):
                break
            if rise > target - base:
                lo_n = max(lo_n, n_val)
            else:
                hi_n = min(hi_n, n_val)
            n_next = None
            if np.isfinite(rise) and rise > 0.0:
                pts.append((math.log(n_val), math.log(rise)))
                if len(pts) >= 2:
                    (x0, y0), (x1, y1) = pts[-2], pts[-1]
                    sl = (y1 - y0) / (x1 - x0) if abs(x1 - x0) > 1e-12 else -1.0
                    sl = sl if -5.0 < sl < -0.05 else -1.0
                else:
                    sl = -1.0
                n_next = math.exp(pts[-1][0] + (want - pts[-1][1]) / sl)
            if n_next is None or not (lo_n < n_next < hi_n):
                n_next = (2.0 * n_val if hi_n == math.inf else
                          (0.5 * n_val if lo_n == 0.0 else math.sqrt(lo_n * hi_n)))
            n_val = n_next
        else:
            raise ValueError("Nie udało się dobrać n0 do crown_z (forma nie jest zbieżna) — zmień crown_z lub obciążenie.")
        n0_val = n_val
    else:
        n0_val = float(n0)
        z, _ = solve_for(n0_val, z0)
    z, iters = solve_for(n0_val, z, strict=True)
    diag, pc, p_sw = loads(z)
    p = pc - diag * z
    Zfull[inside] = z
    # vertical equilibrium: total load = sum over boundary links of n0 * (z_in - z_edge)
    flux = n0_val * (z[links_in] - links_zb)
    total = float(p.sum() * hg ** 2)
    react_out = float(flux[links_type == 0].sum())
    holes_out = []
    for k, hh in enumerate(hole_list, start=1):
        sel = links_type == k
        holes_out.append({"name": hh["name"], "vertical_reaction_kN": round(float(flux[sel].sum()), 4),
                          "links": int(sel.sum())})
    warn = [f"Krawędź otworu '{o['name']}' ciągnie powłokę w górę (reakcja {o['vertical_reaction_kN']:.1f} kN): "
            "krawędź jest wyżej niż powłoka obok — obniż łuk otworu albo zakotwij go."
            for o in holes_out if o["vertical_reaction_kN"] < 0.0]
    imax = int(np.argmax(z))
    info = dict(
        crown_z=round(float(z.max()), 5), crown_xy=(round(float(X[inside][imax]), 4), round(float(Y[inside][imax]), 4)),
        n0_steps=steps, fixed_point_iters=iters,
        plan_area_m2=round(n * hg ** 2, 4),
        load_total_kN=round(total, 4), self_weight_kN=round(float(p_sw.sum() * hg ** 2), 4),
        reaction_outer_kN=round(react_out, 4), reaction_openings=holes_out,
        equilibrium_rel_residual=float(f"{abs(total - float(flux.sum())) / max(abs(total), 1e-12):.2e}"),
        max_slope_deg=_max_slope_deg(Zfull, hg),
        warnings=warn,
    )
    load_map = np.zeros_like(X)
    load_map[inside] = p
    info["flattest"] = flat_place(xs, ys, Zfull, inside, load_map, float(thickness))
    info["notices"] = [q for q in (flat_notice(info["flattest"]),) if q]
    holes_public = [{"name": hh["name"], "polygon": [(float(a), float(b)) for a, b in hh["poly"]],
                     "edge_z": [float(v) for v in hh["z"]]} for hh in hole_list]
    return ShellForm(xs=xs, ys=ys, Z=Zfull, inside=inside, thickness=float(thickness), n0=float(n0_val),
                     outline=[(float(a), float(b)) for a, b in poly], holes=holes_public, info=info, spring_z=spring_z)

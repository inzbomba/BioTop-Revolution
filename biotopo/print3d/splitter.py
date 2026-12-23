"""Stage 4: Printer Bed Fit Analysis & Interlocking Multi-Part Mesh Splitting."""

from __future__ import annotations
import math
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import manifold3d as mf
import numpy as np
import trimesh

from biotopo.engine.precision import manifold_to_trimesh, trimesh_to_manifold
from biotopo.print3d import interlocking as _il
from biotopo.print3d.profiles import PRINTER_PROFILES, get_printer_profile

SPLIT_STYLES: Tuple[str, ...] = (
    "flat",
    "bio_wave_2d",
    "cranial_suture",
    "organic_dovetail",
    "scarf_wave",
)

_PART_COLORS = [
    "#38bdf8",  # sky
    "#34d399",  # emerald
    "#f59e0b",  # amber
    "#a78bfa",  # violet
    "#f472b6",  # pink
    "#fb7185",  # rose
    "#22d3ee",  # cyan
    "#facc15",  # yellow
]


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_")
    return cleaned or "model"


def _best_z_rotation_fit(
    verts_2d: np.ndarray,
    ext_z: float,
    bed_x: float,
    bed_y: float,
    bed_z: float,
) -> Optional[Tuple[float, float, float]]:
    """Find best Z-rotation angle [0..90 deg] placing 2D footprint onto (bed_x, bed_y) when ext_z <= bed_z."""
    if ext_z > bed_z or len(verts_2d) == 0:
        return None
    try:
        from scipy.spatial import ConvexHull

        hull = ConvexHull(verts_2d)
        pts_2d = verts_2d[hull.vertices]
        if len(pts_2d) > 4000:
            pts_2d = pts_2d[:: len(pts_2d) // 4000 + 1]
    except Exception:
        pts_2d = verts_2d[:: len(verts_2d) // 4000 + 1] if len(verts_2d) > 4000 else verts_2d

    deg_candidates = [float(d) for d in range(0, 90)] + [90.0]
    rads = np.radians(deg_candidates)
    cos_vals = np.cos(rads)
    sin_vals = np.sin(rads)

    rot_x = pts_2d[:, 0:1] * cos_vals - pts_2d[:, 1:2] * sin_vals
    rot_y = pts_2d[:, 0:1] * sin_vals + pts_2d[:, 1:2] * cos_vals
    rot_w_arr = np.ptp(rot_x, axis=0)
    rot_d_arr = np.ptp(rot_y, axis=0)

    fits_mask = (rot_w_arr <= bed_x - 1.0) & (rot_d_arr <= bed_y - 1.0)
    indices = np.where(fits_mask)[0]
    if len(indices) == 0:
        return None
    best_i = indices[np.argmin(np.maximum(rot_w_arr[indices] / bed_x, rot_d_arr[indices] / bed_y))]
    return float(deg_candidates[best_i]), float(rot_w_arr[best_i]), float(rot_d_arr[best_i])


def analyze_bed_fit(
    mesh: trimesh.Trimesh,
    bed_mm: Tuple[float, float, float] = (220.0, 220.0, 250.0),
    margin_mm: float = 6.0,
) -> Dict[str, Any]:
    """Check whether a mesh fits within 3D printer build volume and compute cut counts."""
    ext = [float(v) for v in mesh.extents] if len(mesh.vertices) > 0 else [0.0, 0.0, 0.0]
    bed = [max(20.0, float(b)) for b in bed_mm]
    usable = [max(20.0, b - max(0.0, margin_mm)) for b in bed]

    ext_x, ext_y, ext_z = ext
    bed_x, bed_y, bed_z = bed
    raw_overflow_axes = [ax for ax, e, b in zip(("X", "Y", "Z"), ext, bed) if e > b]

    # 1. Raw axis-aligned fit check
    recommended_rotation_xyz_deg = [0.0, 0.0, 0.0]
    fits_on_bed = False
    overflow_axes = raw_overflow_axes
    cuts = [1 if e <= b else max(1, int(math.ceil(e / u))) for e, b, u in zip(ext, bed, usable)]
    total_parts = cuts[0] * cuts[1] * cuts[2]
    recommended_rotation_z_deg = 0.0
    rotated_extents_mm = [round(e, 1) for e in ext]

    if ext_x <= bed_x and ext_y <= bed_y and ext_z <= bed_z:
        fits_on_bed = True
        overflow_axes = []
        cuts = [1, 1, 1]
        total_parts = 1
    elif ext_z <= bed_z and (ext_x > bed_x or ext_y > bed_y) and len(mesh.vertices) > 0:
        # 2. Evaluate rotating 2D vertices around Z axis by deg from 0 to 90
        z_fit = _best_z_rotation_fit(mesh.vertices[:, :2], ext_z, bed_x, bed_y, bed_z)
        if z_fit is not None:
            best_deg, best_w, best_d = z_fit
            fits_on_bed = True
            overflow_axes = []
            cuts = [1, 1, 1]
            total_parts = 1
            recommended_rotation_z_deg = round(best_deg, 1)
            recommended_rotation_xyz_deg = [0.0, 0.0, recommended_rotation_z_deg]
            rotated_extents_mm = [round(best_w, 1), round(best_d, 1), round(ext_z, 1)]

    # 3. If still overflowing, test laying onto X or Y (90-deg rotations) + Z-axis rotation
    if not fits_on_bed and len(mesh.vertices) > 0:
        verts = np.asarray(mesh.vertices, dtype=np.float64)
        laid_candidates = [
            # rotate([0, 90, 0]): (x, y, z) -> (z, y, -x), Z-height = ext_x
            (0.0, 90.0, np.column_stack([verts[:, 2], verts[:, 1]]), ext_x),
            # rotate([90, 0, 0]): (x, y, z) -> (x, -z, y), Z-height = ext_y
            (90.0, 0.0, np.column_stack([verts[:, 0], -verts[:, 2]]), ext_y),
        ]
        for rx_deg, ry_deg, pts_laid_2d, rz_ext in laid_candidates:
            z_fit = _best_z_rotation_fit(pts_laid_2d, rz_ext, bed_x, bed_y, bed_z)
            if z_fit is not None:
                best_deg, best_w, best_d = z_fit
                fits_on_bed = True
                overflow_axes = []
                cuts = [1, 1, 1]
                total_parts = 1
                recommended_rotation_z_deg = round(best_deg, 1)
                recommended_rotation_xyz_deg = [rx_deg, ry_deg, recommended_rotation_z_deg]
                rotated_extents_mm = [round(best_w, 1), round(best_d, 1), round(rz_ext, 1)]
                break

    return {
        "fits_on_bed": fits_on_bed,
        "fits_without_rotation": bool(ext_x <= bed_x and ext_y <= bed_y and ext_z <= bed_z),
        "part_extents_mm": [round(e, 1) for e in ext],
        "bed_mm": [round(b, 1) for b in bed],
        "recommended_cuts": cuts,
        "total_parts_needed": total_parts,
        "overflow_axes": overflow_axes,
        "recommended_rotation_z_deg": recommended_rotation_z_deg,
        "recommended_rotation_xyz_deg": recommended_rotation_xyz_deg,
        "rotated_extents_mm": rotated_extents_mm,
        "estimated_from_bbox": False,
    }


def _poly_signed_area(pts: np.ndarray) -> float:
    x = pts[:, 0]
    y = pts[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _find_dowel_pin_manifolds(
    piece: mf.Manifold,
    axis_idx: int,
    cut_coord: float,
    pin_radius_mm: float,
    pin_depth_mm: float,
) -> List[mf.Manifold]:
    """Locate 1-3 deep interior solid centers on cut plane via 2D cross-section EDT and verify full ±pin_depth_mm containment."""
    from PIL import Image, ImageDraw
    from scipy.ndimage import distance_transform_edt

    if axis_idx == 0:
        piece_z = piece.rotate([0.0, -90.0, 0.0])
        map_pt = lambda u, v: [float(cut_coord), float(v), float(-u)]
    elif axis_idx == 1:
        piece_z = piece.rotate([90.0, 0.0, 0.0])
        map_pt = lambda u, v: [float(u), float(cut_coord), float(-v)]
    else:
        piece_z = piece
        map_pt = lambda u, v: [float(u), float(v), float(cut_coord)]

    cs = piece_z.slice(float(cut_coord))
    if cs.is_empty():
        return []

    expected_full_vol = math.pi * (pin_radius_mm ** 2) * (2.0 * pin_depth_mm)
    if float(cs.area()) < math.pi * (pin_radius_mm ** 2) * 2.5:
        return []

    polys = cs.to_polygons()
    if not polys:
        return []

    u0, v0, u1, v1 = [float(b) for b in cs.bounds()]
    span_u = max(u1 - u0, 1e-3)
    span_v = max(v1 - v0, 1e-3)
    res = max(0.32, min(0.85, max(span_u, span_v) / 160.0))
    pad_px = 3
    w_px = int(math.ceil(span_u / res)) + 2 * pad_px + 2
    h_px = int(math.ceil(span_v / res)) + 2 * pad_px + 2
    if w_px < 6 or h_px < 6:
        return []

    img = Image.new("L", (w_px, h_px), 0)
    draw = ImageDraw.Draw(img)
    poly_infos: List[Tuple[float, float, np.ndarray]] = []
    for p in polys:
        arr = np.asarray(p, dtype=np.float64)
        if len(arr) >= 3:
            sa = _poly_signed_area(arr)
            poly_infos.append((abs(sa), sa, arr))
    # Outer contours (CCW, positive area) first -> fill 1; nested holes (CW, negative) -> fill 0
    poly_infos.sort(key=lambda item: item[0], reverse=True)
    for _abs_a, sa, arr in poly_infos:
        px_pts = [
            (float((pt[0] - u0) / res + pad_px), float((pt[1] - v0) / res + pad_px))
            for pt in arr
        ]
        draw.polygon(px_pts, fill=(1 if sa >= 0.0 else 0))

    mask = np.asarray(img, dtype=bool)
    if not np.any(mask):
        return []

    edt = distance_transform_edt(mask) * res
    min_wall_pref = 0.80
    min_wall_abs = 0.35
    valid_mask = edt >= (pin_radius_mm + min_wall_pref)
    if not np.any(valid_mask):
        valid_mask = edt >= (pin_radius_mm + min_wall_abs)
    if not np.any(valid_mask):
        return []

    ys_idx, xs_idx = np.nonzero(valid_mask)
    cand_u = u0 + (xs_idx - pad_px) * res
    cand_v = v0 + (ys_idx - pad_px) * res
    cand_edt = edt[ys_idx, xs_idx]

    # Sort descending by EDT clearance so deepest wall centers are tested first
    order = np.argsort(-cand_edt)
    min_sep = max(18.0, pin_radius_mm * 6.0)
    max_pins = 3 if (float(cs.area()) > 3500.0 and max(span_u, span_v) > 90.0) else 2

    # Build candidate shortlist using greedy farthest-clearance selection
    shortlist: List[Tuple[float, float, float]] = []
    for idx in order:
        cu, cv, ce = float(cand_u[idx]), float(cand_v[idx]), float(cand_edt[idx])
        if all(math.hypot(cu - su, cv - sv) >= min_sep for su, sv, _ in shortlist):
            shortlist.append((cu, cv, ce))
            if len(shortlist) >= 12:
                break

    # Also test maximal separation opposite the first deepest center (for wide rings / pipes / frames)
    if shortlist and max_pins >= 2:
        u_first, v_first, _ = shortlist[0]
        dist_from_first = np.hypot(cand_u - u_first, cand_v - v_first)
        far_score = dist_from_first + 2.5 * np.minimum(cand_edt, pin_radius_mm + 4.0)
        far_order = np.argsort(-far_score)
        for idx in far_order[:24]:
            cu, cv, ce = float(cand_u[idx]), float(cand_v[idx]), float(cand_edt[idx])
            if math.hypot(cu - u_first, cv - v_first) >= min_sep:
                shortlist.insert(1, (cu, cv, ce))
                break

    pins: List[mf.Manifold] = []
    chosen_pts: List[np.ndarray] = []

    for cu, cv, _ce in shortlist:
        pos = map_pt(cu, cv)
        pos_arr = np.array(pos, dtype=np.float64)
        if any(float(np.linalg.norm(pos_arr - c)) < min_sep for c in chosen_pts):
            continue

        full_pin = mf.Manifold.cylinder(pin_depth_mm * 2.0, pin_radius_mm, pin_radius_mm, 32, center=True)
        if axis_idx == 0:
            full_pin = full_pin.rotate([0.0, 90.0, 0.0])
        elif axis_idx == 1:
            full_pin = full_pin.rotate([90.0, 0.0, 0.0])
        full_pin = full_pin.translate(pos)

        # Verify full ±pin_depth_mm containment in BOTH lower and upper halves (piece encloses >= 98% of pin)
        outside_vol = float((full_pin - piece).volume())
        if outside_vol <= 0.02 * expected_full_vol:
            pins.append(full_pin)
            chosen_pts.append(pos_arr)
            if len(pins) >= max_pins:
                break

    return pins


_SPLIT_STYLE_ALIASES: Dict[str, str] = {
    "wave": "bio_wave_2d",
    "wave_2d": "bio_wave_2d",
    "bionic": "bio_wave_2d",
    "suture": "cranial_suture",
    "cranial": "cranial_suture",
    "dovetail": "organic_dovetail",
    "interlock": "organic_dovetail",
    "scarf": "scarf_wave",
    "plane": "flat",
}


def _normalize_split_style(style: Optional[str]) -> str:
    s = str(style or "bio_wave_2d").strip().lower()
    s = _SPLIT_STYLE_ALIASES.get(s, s)
    return s if s in SPLIT_STYLES else "bio_wave_2d"


def _resolve_split_style_strict(style: Optional[str]) -> Tuple[str, Optional[str]]:
    """Return (legacy_seam_style, d8_style_or_None). Unknown names raise ValueError (D8: no silent fallback)."""
    d8_style = _il.resolve_interlocking_style(style)
    if d8_style is not None:
        return "flat", d8_style
    raw = str(style or "bio_wave_2d").strip().lower()
    if raw not in SPLIT_STYLES and raw not in _SPLIT_STYLE_ALIASES:
        known = ", ".join(SPLIT_STYLES + _il.INTERLOCKING_STYLES)
        raise ValueError(f"Nieznany split_style={style!r}; dozwolone: {known}.")
    return _normalize_split_style(style), None


def _eval_seam_displacement(
    u: np.ndarray | float,
    v: np.ndarray | float,
    u_mid: float,
    u_span: float,
    v_mid: float,
    v_span: float,
    split_style: str,
    amplitude_mm: float,
    axis_idx: int,
) -> np.ndarray:
    """Evaluate bounded zero-mean interlocking wave offset [mm] along `axis_idx`."""
    u_arr = np.asarray(u, dtype=np.float64)
    v_arr = np.asarray(v, dtype=np.float64)
    if split_style == "flat" or amplitude_mm <= 1e-4:
        return np.zeros_like(u_arr, dtype=np.float64)

    u_norm = np.clip((u_arr - u_mid) / max(u_span, 1.0), -0.5, 0.5)
    v_norm = np.clip((v_arr - v_mid) / max(v_span, 1.0), -0.5, 0.5)
    # Choose wave cycles relative to orthogonal span so wavelength stays well above nozzle width (>= ~25 mm)
    cycles = max(1.5, min(4.0, round(max(u_span, 30.0) / 55.0 * 2.0) * 0.5))
    # Clamp amplitude dynamically so surface slope stays comfortably printable (<= ~38 deg)
    half_wl = max(u_span / (2.0 * cycles), 8.0)
    slope_cap = 0.72 * (half_wl / math.pi)
    A = float(min(amplitude_mm, slope_cap))

    if split_style == "bio_wave_2d":
        # Purely horizontal wave for vertical cuts (axis 0/1 -> u is X/Y, v is Z): keeps build plate contact 100% flat
        disp = A * np.sin(2.0 * math.pi * cycles * u_norm)
    elif split_style == "cranial_suture":
        disp = (
            0.68 * A * np.sin(2.0 * math.pi * cycles * u_norm) * np.cos(math.pi * v_norm)
            + 0.32 * A * np.sin(4.0 * math.pi * cycles * u_norm + 0.7) * np.sin(2.0 * math.pi * v_norm)
        )
    elif split_style == "organic_dovetail":
        # Rounded interlocking teardrop lobes (smooth tanh + harmonic — zero 90-deg stress risers)
        raw = np.tanh(2.1 * np.sin(2.0 * math.pi * cycles * u_norm)) + 0.18 * np.sin(6.0 * math.pi * cycles * u_norm)
        disp = A * (raw / 1.08)
    elif split_style == "scarf_wave":
        # Angled scarf chamfer across thickness plus gentle organic wave
        slope_v = 0.65 * A * np.clip(2.0 * v_norm, -1.0, 1.0)
        wave_u = 0.35 * A * np.sin(2.0 * math.pi * cycles * u_norm)
        disp = slope_v + wave_u
    else:
        disp = A * np.sin(2.0 * math.pi * cycles * u_norm)

    return np.clip(disp, -A, A)


def _build_bionic_halfspace_manifold(
    bounds_min: np.ndarray,
    bounds_max: np.ndarray,
    axis_idx: int,
    cut_coord: float,
    split_style: str,
    offset_mm: float = 0.0,
    amplitude_mm: float = 4.2,
    grid_n: int = 34,
) -> mf.Manifold:
    """Build a watertight 3D wavy half-space Manifold extending below `cut_coord + offset_mm + disp(u,v)`."""
    u_axis, v_axis = {0: (1, 2), 1: (0, 2), 2: (0, 1)}[axis_idx]
    u0, u1 = float(bounds_min[u_axis]), float(bounds_max[u_axis])
    v0, v1 = float(bounds_min[v_axis]), float(bounds_max[v_axis])
    u_mid, u_span = 0.5 * (u0 + u1), max(u1 - u0, 1.0)
    v_mid, v_span = 0.5 * (v0 + v1), max(v1 - v0, 1.0)

    pad = max(22.0, 2.5 * amplitude_mm + 10.0)
    c_back = min(float(bounds_min[axis_idx]) - pad, float(cut_coord) + float(offset_mm) - abs(amplitude_mm) - pad)

    n = max(12, int(grid_n))
    us = np.linspace(u0 - pad, u1 + pad, n + 1, dtype=np.float64)
    vs = np.linspace(v0 - pad, v1 + pad, n + 1, dtype=np.float64)
    U, V = np.meshgrid(us, vs, indexing="ij")  # shape (n+1, n+1)

    disp = _eval_seam_displacement(U, V, u_mid, u_span, v_mid, v_span, split_style, amplitude_mm, axis_idx)
    C_front = float(cut_coord) + float(offset_mm) + disp
    C_back = np.full_like(C_front, c_back)

    m_pts = (n + 1) * (n + 1)
    verts_front = np.zeros((m_pts, 3), dtype=np.float64)
    verts_front[:, u_axis] = U.ravel()
    verts_front[:, v_axis] = V.ravel()
    verts_front[:, axis_idx] = C_front.ravel()

    verts_back = np.zeros((m_pts, 3), dtype=np.float64)
    verts_back[:, u_axis] = U.ravel()
    verts_back[:, v_axis] = V.ravel()
    verts_back[:, axis_idx] = C_back.ravel()

    verts = np.vstack([verts_front, verts_back])

    def _idx_f(i: int, j: int) -> int:
        return i * (n + 1) + j

    def _idx_b(i: int, j: int) -> int:
        return m_pts + i * (n + 1) + j

    faces: List[List[int]] = []
    # Front and back grid faces
    for i in range(n):
        for j in range(n):
            f00, f10, f11, f01 = _idx_f(i, j), _idx_f(i + 1, j), _idx_f(i + 1, j + 1), _idx_f(i, j + 1)
            faces.append([f00, f10, f11])
            faces.append([f00, f11, f01])
            b00, b10, b11, b01 = _idx_b(i, j), _idx_b(i + 1, j), _idx_b(i + 1, j + 1), _idx_b(i, j + 1)
            faces.append([b00, b11, b10])
            faces.append([b00, b01, b11])

    # 4 side walls connecting boundary ring of F <-> B 1:1 with zero T-junctions
    for i in range(n):
        # j = 0 edge
        f0, f1, b1, b0 = _idx_f(i, 0), _idx_f(i + 1, 0), _idx_b(i + 1, 0), _idx_b(i, 0)
        faces.append([f0, b0, b1])
        faces.append([f0, b1, f1])
        # j = n edge
        f0, f1, b1, b0 = _idx_f(i, n), _idx_f(i + 1, n), _idx_b(i + 1, n), _idx_b(i, n)
        faces.append([f0, f1, b1])
        faces.append([f0, b1, b0])
    for j in range(n):
        # i = 0 edge
        f0, f1, b1, b0 = _idx_f(0, j), _idx_f(0, j + 1), _idx_b(0, j + 1), _idx_b(0, j)
        faces.append([f0, f1, b1])
        faces.append([f0, b1, b0])
        # i = n edge
        f0, f1, b1, b0 = _idx_f(n, j), _idx_f(n, j + 1), _idx_b(n, j + 1), _idx_b(n, j)
        faces.append([f0, b0, b1])
        faces.append([f0, b1, f1])

    faces_arr = np.asarray(faces, dtype=np.int64)
    tm = trimesh.Trimesh(vertices=verts, faces=faces_arr, process=False)
    if float(tm.volume) < 0.0:
        tm = trimesh.Trimesh(vertices=verts, faces=faces_arr[:, ::-1], process=False)
    man = trimesh_to_manifold(tm)
    if man is None or man.is_empty():
        raise RuntimeError(f"Nie udało się zbudować bionicznej powierzchni cięcia ({split_style}).")
    return man


def _load_vertex_stress(stress_mesh_path: Optional[Path]) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """Recover normalized FEM Von Mises stress scalar [0..1] per vertex from `latest_stress.ply` RGB colormap."""
    if not stress_mesh_path or not Path(stress_mesh_path).is_file():
        return None
    try:
        sm = trimesh.load(str(stress_mesh_path), force="mesh", process=False)
        vc = getattr(getattr(sm, "visual", None), "vertex_colors", None)
        if vc is None or len(vc) != len(sm.vertices) or len(sm.vertices) == 0:
            return None
        rgb = np.asarray(vc[:, :3], dtype=np.float32)
        t_lut = np.linspace(0.0, 1.0, 21, dtype=np.float32)
        r_lut = np.interp(t_lut, [0.0, 0.45, 0.72, 1.0], [30, 40, 245, 239])
        g_lut = np.interp(t_lut, [0.0, 0.25, 0.55, 0.8, 1.0], [90, 210, 225, 195, 50])
        b_lut = np.interp(t_lut, [0.0, 0.3, 0.65, 1.0], [235, 220, 60, 45])
        lut = np.stack([r_lut, g_lut, b_lut], axis=1)  # (21, 3)

        n_pts = len(rgb)
        stride = max(1, n_pts // 25000)
        verts_s = np.asarray(sm.vertices[::stride], dtype=np.float64)
        rgb_s = rgb[::stride]
        diff = rgb_s[:, None, :] - lut[None, :, :]
        dist2 = np.sum(diff * diff, axis=2)
        stress_s = t_lut[np.argmin(dist2, axis=1)].astype(np.float64)
        return verts_s, stress_s
    except Exception:
        return None


def _optimize_stress_guided_cut_coord(
    nominal_coord: float,
    axis_idx: int,
    piece_min: float,
    piece_max: float,
    bed_limit_mm: float,
    vertex_stress: Optional[Tuple[np.ndarray, np.ndarray]],
    seam_reserve_mm: float = 2.0,
) -> Tuple[float, Dict[str, Any]]:
    """Shift cut plane inside a bed-safe window around `nominal_coord` to avoid peak FEM Von Mises stress."""
    span = max(piece_max - piece_min, 1.0)
    reserve = max(2.0, float(seam_reserve_mm))
    # Candidate coordinate must keep upper & lower pieces <= bed_limit_mm including wavy seam protrusion
    safe_margin = min(14.0, 0.12 * span)
    lo_bound = max(piece_min + safe_margin, piece_max - bed_limit_mm + reserve, nominal_coord - 0.16 * span)
    hi_bound = min(piece_max - safe_margin, piece_min + bed_limit_mm - reserve, nominal_coord + 0.16 * span)
    diag: Dict[str, Any] = {
        "axis": ("X", "Y", "Z")[axis_idx],
        "nominal_mm": round(float(nominal_coord), 2),
        "chosen_mm": round(float(nominal_coord), 2),
        "shift_mm": 0.0,
        "stress_guided_applied": False,
    }
    if vertex_stress is None or hi_bound <= lo_bound + 1.5:
        return float(nominal_coord), diag

    verts, stress = vertex_stress
    if len(verts) < 20 or len(verts) != len(stress):
        return float(nominal_coord), diag

    slab_half = max(4.5, 0.045 * span)
    cands = np.linspace(lo_bound, hi_bound, 11, dtype=np.float64)
    # Include nominal coordinate explicitly so we only move when it genuinely lowers stress
    cands = np.unique(np.append(cands, np.clip(nominal_coord, lo_bound, hi_bound)))

    def _score_coord(c: float) -> Optional[float]:
        mask = np.abs(verts[:, axis_idx] - c) <= slab_half
        if int(np.count_nonzero(mask)) < 4:
            return None
        s_vals = stress[mask]
        return float(np.mean(s_vals) + 0.45 * np.percentile(s_vals, 90))

    nom_score = _score_coord(float(nominal_coord))
    if nom_score is None:
        return float(nominal_coord), diag
    best_coord = float(nominal_coord)
    best_score = nom_score

    for c in cands:
        sc = _score_coord(float(c))
        if sc is not None and sc < best_score - 1e-4:
            best_score = sc
            best_coord = float(c)

    reduction_pct = (
        round(max(0.0, (nom_score - best_score) / max(nom_score, 1e-6) * 100.0), 1)
        if (math.isfinite(best_score) and nom_score > 1e-6)
        else 0.0
    )
    diag.update({
        "chosen_mm": round(best_coord, 2),
        "shift_mm": round(best_coord - float(nominal_coord), 2),
        "stress_reduction_pct": reduction_pct,
        "stress_guided_applied": abs(best_coord - float(nominal_coord)) > 0.25,
    })
    return best_coord, diag


def _split_piece_along_axis(
    piece: mf.Manifold,
    axis_idx: int,
    n_cuts: int,
    add_dowel_pins: bool,
    pin_radius_mm: float,
    pin_depth_mm: float,
    cut_coords: Optional[List[float]] = None,
    split_style: str = "bio_wave_2d",
    seam_clearance_mm: float = 0.20,
    bed_limit_mm: float = 220.0,
    warnings_out: Optional[List[str]] = None,
) -> Tuple[List[mf.Manifold], int]:
    """Split a Manifold piece into aligned or bionic interlocking slabs along `axis_idx`."""
    if (n_cuts <= 1 and not cut_coords) or piece.is_empty():
        return [piece], 0

    bbox = piece.bounding_box()
    c_min = float(bbox[axis_idx])
    c_max = float(bbox[axis_idx + 3])
    if c_max - c_min < 20.0:
        return [piece], 0

    if cut_coords is not None:
        active_cuts = [c for c in sorted(cut_coords) if (c_min + 2.0) < c < (c_max - 2.0)]
    else:
        step = (c_max - c_min) / n_cuts
        active_cuts = [c_min + k * step for k in range(1, n_cuts)]

    if not active_cuts:
        return [piece], 0

    norm_style = _normalize_split_style(split_style)
    clearance = float(max(0.0, min(0.6, seam_clearance_mm)))
    normal = [0.0, 0.0, 0.0]
    normal[axis_idx] = 1.0

    u_axis, v_axis = {0: (1, 2), 1: (0, 2), 2: (0, 1)}[axis_idx]

    result: List[mf.Manifold] = []
    remaining = piece
    pins_added_total = 0

    for cut_idx, cut_coord in enumerate(active_cuts):
        if remaining.is_empty():
            break
        rem_bb = remaining.bounding_box()
        rem_min = np.array(rem_bb[:3], dtype=np.float64)
        rem_max = np.array(rem_bb[3:], dtype=np.float64)
        u_span = max(float(rem_max[u_axis] - rem_min[u_axis]), 1.0)
        v_span = max(float(rem_max[v_axis] - rem_min[v_axis]), 1.0)

        pins: List[mf.Manifold] = []
        if add_dowel_pins:
            try:
                pins = _find_dowel_pin_manifolds(remaining, axis_idx, cut_coord, pin_radius_mm, pin_depth_mm)
            except Exception:
                pins = []

        lower = mf.Manifold()
        upper = mf.Manifold()

        use_flat = norm_style == "flat"
        amp_mm = 0.0
        if not use_flat:
            # Keep wavy protrusion strictly inside bed_limit_mm for both the lower slab and the upcoming upper slab
            next_hi = float(active_cuts[cut_idx + 1]) if (cut_idx + 1 < len(active_cuts)) else float(rem_max[axis_idx])
            slab_lo_ext = cut_coord - float(rem_min[axis_idx])
            slab_hi_ext = next_hi - cut_coord
            # If the upper slab will also receive a wave at next_cut, reserve half the spare budget per seam
            hi_div = 2.0 if (cut_idx + 1 < len(active_cuts)) else 1.0
            spare_lo = max(0.0, float(bed_limit_mm) - slab_lo_ext - 0.6)
            spare_hi = max(0.0, (float(bed_limit_mm) - slab_hi_ext - 0.6) / hi_div)
            spare_bed = min(spare_lo, spare_hi)
            raw_amp = min(5.2, max(1.6, 0.055 * u_span))
            amp_mm = min(raw_amp, max(0.0, 0.72 * spare_bed))
            if amp_mm < 0.45:
                use_flat = True

        if use_flat:
            if clearance > 0.01:
                upper, _ = remaining.split_by_plane(normal, cut_coord + 0.5 * clearance)
                _, lower = remaining.split_by_plane(normal, cut_coord - 0.5 * clearance)
            else:
                upper, lower = remaining.split_by_plane(normal, cut_coord)
        else:
            try:
                cutter_lo = _build_bionic_halfspace_manifold(
                    rem_min, rem_max, axis_idx, cut_coord, norm_style,
                    offset_mm=-0.5 * clearance, amplitude_mm=amp_mm,
                )
                cutter_hi = _build_bionic_halfspace_manifold(
                    rem_min, rem_max, axis_idx, cut_coord, norm_style,
                    offset_mm=+0.5 * clearance, amplitude_mm=amp_mm,
                )
                lower = remaining ^ cutter_lo
                upper = remaining - cutter_hi
                if lower.is_empty() or upper.is_empty():
                    raise RuntimeError("Bionic Boolean produced an empty half.")
            except Exception as exc:
                if warnings_out is not None:
                    warnings_out.append(f"Fallback do płaskiego cięcia przy osi {('X','Y','Z')[axis_idx]} ({exc})")
                upper, lower = remaining.split_by_plane(normal, cut_coord)

        if pins:
            try:
                pin_union = mf.Manifold.batch_boolean(pins, mf.OpType.Add) if len(pins) > 1 else pins[0]
                if not lower.is_empty():
                    lower = lower - pin_union
                if not upper.is_empty():
                    upper = upper - pin_union
                pins_added_total += len(pins)
            except Exception:
                pass

        if not lower.is_empty():
            result.append(lower)
        remaining = upper

    if not remaining.is_empty():
        result.append(remaining)
    return result, pins_added_total


def _lay_part_flat_on_bed(piece_tm: trimesh.Trimesh) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """Orient a split mesh piece so its largest planar facet cluster rests flat on z = 0."""
    if piece_tm is None or len(piece_tm.faces) == 0 or len(piece_tm.vertices) == 0:
        return piece_tm, {
            "lay_flat_applied": False,
            "bed_face_area_mm2": 0.0,
            "tilt_corrected_deg": 0.0,
        }

    normals = np.asarray(piece_tm.face_normals, dtype=np.float64)
    areas = np.asarray(piece_tm.area_faces, dtype=np.float64)
    norms_len = np.linalg.norm(normals, axis=1)
    valid = np.isfinite(areas) & (areas > 1e-8) & np.isfinite(norms_len) & (norms_len > 1e-6)
    if not np.any(valid):
        return piece_tm, {
            "lay_flat_applied": False,
            "bed_face_area_mm2": 0.0,
            "tilt_corrected_deg": 0.0,
        }

    unit_normals = normals[valid] / norms_len[valid, None]
    face_areas = areas[valid]

    # Pre-group by finely quantized unit normals before ~3 deg (dot >= 0.9985) clustering
    quant = np.round(unit_normals, 3)
    _, inv = np.unique(quant, axis=0, return_inverse=True)
    bin_area = np.bincount(inv, weights=face_areas)
    bin_vec_sum = np.column_stack(
        [np.bincount(inv, weights=unit_normals[:, d] * face_areas) for d in range(3)]
    )
    bin_norms = np.linalg.norm(bin_vec_sum, axis=1)
    order = np.argsort(-bin_area)

    clusters: List[Dict[str, Any]] = []
    for idx in order:
        if bin_norms[idx] <= 1e-8 or bin_area[idx] <= 0.0:
            continue
        bn = bin_vec_sum[idx] / bin_norms[idx]
        ba = float(bin_area[idx])
        matched = False
        for cl in clusters:
            if float(np.dot(bn, cl["normal"])) >= 0.9985:
                cl["vec_sum"] = cl["vec_sum"] + bn * ba
                vlen = float(np.linalg.norm(cl["vec_sum"]))
                if vlen > 1e-8:
                    cl["normal"] = cl["vec_sum"] / vlen
                cl["area"] += ba
                matched = True
                break
        if not matched:
            clusters.append({"normal": bn.copy(), "vec_sum": bn * ba, "area": ba})

    if not clusters:
        return piece_tm, {
            "lay_flat_applied": False,
            "bed_face_area_mm2": 0.0,
            "tilt_corrected_deg": 0.0,
        }

    max_area = max(cl["area"] for cl in clusters)
    near_best = [cl for cl in clusters if cl["area"] >= max_area * 0.9999]
    target_down = np.array([0.0, 0.0, -1.0], dtype=np.float64)
    best_cl = max(near_best, key=lambda cl: float(np.dot(cl["normal"], target_down)))

    n_best = best_cl["normal"] / max(float(np.linalg.norm(best_cl["normal"])), 1e-12)
    cos_theta = float(np.clip(np.dot(n_best, target_down), -1.0, 1.0))
    tilt_deg = float(math.degrees(math.acos(cos_theta)))

    rotated_tm = piece_tm.copy()
    if tilt_deg > 0.05:
        rot_mat = trimesh.geometry.align_vectors(n_best, target_down)
        rotated_tm.apply_transform(rot_mat)

    z_min = float(rotated_tm.bounds[0][2])
    if abs(z_min) > 1e-6:
        rotated_tm.apply_translation([0.0, 0.0, -z_min])

    return rotated_tm, {
        "lay_flat_applied": True,
        "bed_face_area_mm2": round(float(best_cl["area"]), 2),
        "tilt_corrected_deg": round(tilt_deg, 2),
    }


def _decompose_and_filter_slivers(
    pieces: List[mf.Manifold],
    source_man: mf.Manifold,
) -> List[mf.Manifold]:
    """Decompose disconnected islands and filter tiny clipped-strut slivers from porous/wavy cuts."""
    total_mesh_vol = max(float(source_man.volume()), 1.0)
    sliver_min_vol = max(25.0, min(800.0, 0.01 * total_mesh_vol))
    final_manifolds: List[mf.Manifold] = []
    for p in pieces:
        valid_islands = [
            island for island in p.decompose()
            if not island.is_empty() and island.num_tri() >= 12 and float(island.volume()) >= 25.0
        ]
        kept_islands = [isl for isl in valid_islands if float(isl.volume()) >= sliver_min_vol]
        if not kept_islands and valid_islands:
            kept_islands = [max(valid_islands, key=lambda isl: float(isl.volume()))]
        final_manifolds.extend(kept_islands)

    return final_manifolds if final_manifolds else [source_man]


def split_mesh_for_bed(
    mesh: trimesh.Trimesh,
    output_dir: Path,
    project_name: str = "model",
    bed_mm: Tuple[float, float, float] = (220.0, 220.0, 250.0),
    add_dowel_pins: bool = True,
    pin_radius_mm: float = 2.1,
    pin_depth_mm: float = 8.0,
    margin_mm: float = 6.0,
    max_parts: int = 36,
    split_style: str = "bio_wave_2d",
    seam_clearance_mm: float = 0.20,
    stress_guided: bool = True,
    stress_mesh_path: Optional[Path] = None,
    vertex_stress: Optional[Tuple[np.ndarray, np.ndarray]] = None,
    custom_cut_axis: Optional[str] = None,
    custom_cut_offset_mm: Optional[float] = None,
    custom_cut_points: Optional[List[Tuple[float, float, float]]] = None,
    auto_lay_flat: bool = True,
    split_trigger: str = "bed_overflow",
    target_modules: Optional[int] = None,
    grid_divisions: Optional[Tuple[int, int]] = None,
    field_data: Optional[Any] = None,
    joinery_target: Optional[str] = None,
    nozzle_mm: float = 0.4,
    material: str = "pla",
    wedge_angle_deg: Optional[float] = None,
    tendon_diameter_mm: float = _il.DEFAULT_TENDON_DIAMETER_MM,
    engrave_part_numbers: bool = True,
    verify_assembly: bool = True,
    skeleton: Optional[Any] = None,
) -> Dict[str, Any]:
    """Split a watertight mesh into bed-compatible (or custom-cut) interlocking STL parts + ZIP bundle.

    D8 (opt-in, see `biotopo.print3d.interlocking`): `split_trigger="intentional_modular"` splits even when
    the model fits the bed (`target_modules` or `grid_divisions`); `split_style` in `voussoir_wedge`,
    `osteomorphic_tia`, `condyle_tendon`, `tapered_dovetail`, `branch_bayonet`; `joinery_target`;
    `field_data` (dict or `.biotop.field.npz`); `skeleton` (branch polylines for `branch_bayonet`: one cut
    across the local axis of every branch instead of a global X/Y/Z guillotine).
    A D8 style or `intentional_modular` adds `assembly_manifest` to the result and `assembly_manifest.json` to
    the ZIP; `field_data` alone only replaces the RGB PLY in stress-guided cut placement (legacy result keys).
    """
    norm_style, d8_style = _resolve_split_style_strict(split_style)
    trigger = _il.normalize_split_trigger(split_trigger)
    joinery = _il.normalize_joinery_target(joinery_target)
    if joinery is not None and d8_style is None:
        raise ValueError(
            f"joinery_target={joinery!r} działa ze stylami samoklinującymi ({', '.join(_il.INTERLOCKING_STYLES)}), "
            f"a nie z split_style={norm_style!r}."
        )
    if d8_style is not None and joinery is None:
        joinery = "direct_print"
    d8_active = bool(d8_style is not None or trigger == "intentional_modular")
    branches = _il.normalize_skeleton(skeleton, max_branches=max(1, int(max_parts) - 1))  # ValueError before any CSG
    if branches is not None and d8_style != "branch_bayonet":
        raise ValueError(
            f"skeleton jest obsługiwany tylko przez split_style='branch_bayonet', nie przez {(d8_style or norm_style)!r}."
        )
    if not (math.isfinite(float(nozzle_mm)) and 0.1 <= float(nozzle_mm) <= 2.0):
        raise ValueError(f"nozzle_mm={nozzle_mm!r} poza zakresem 0.1..2.0 mm.")
    clearance = round(float(max(0.0, min(0.6, seam_clearance_mm))), 2)
    safe_proj = _safe_name(project_name)
    # The field is read only when something uses it (D8 joints / roles, or stress-guided cut placement).
    field_needed = bool(field_data is not None and (d8_active or (stress_guided and vertex_stress is None)))
    field = _il.load_field_data(field_data) if field_needed else None
    field_notes: List[str] = []
    if field_needed and field is None:
        field_notes.append(
            f"field_data: brak pliku {Path(str(field_data)).name!r} — pole MES pominięte, użyto latest_stress.ply "
            "(jeśli jest) i osi bryły."
        )
    elif field is not None:
        coverage = _il.field_coverage_note(field, mesh.bounds[0], mesh.bounds[1])
        if coverage:
            field_notes.append(coverage)

    has_custom_points = custom_cut_points is not None and len(custom_cut_points) == 3
    custom_axis_idx: Optional[int] = None
    if custom_cut_axis is not None:
        axis_key = str(custom_cut_axis).strip().lower()
        axis_map = {"x": 0, "y": 1, "z": 2}
        if axis_key not in axis_map:
            raise ValueError(f"Nieprawidłowa oś cięcia custom_cut_axis={custom_cut_axis!r}; dozwolone: 'x', 'y', 'z'.")
        custom_axis_idx = axis_map[axis_key]
    has_custom_cut = has_custom_points or (custom_axis_idx is not None)
    if has_custom_cut and (d8_style is not None or trigger == "intentional_modular"):
        raise ValueError(
            "custom_cut_axis / custom_cut_points nie łączą się z split_trigger='intentional_modular' "
            "ani ze stylami samoklinującymi D8 (jedna ręczna płaszczyzna cięcia = dotychczasowy tryb)."
        )

    fit_info = analyze_bed_fit(mesh, bed_mm=bed_mm, margin_mm=margin_mm)
    cuts = fit_info.get("recommended_cuts", [1, 1, 1])
    force_split = False
    if trigger == "intentional_modular" and branches is not None:
        # The skeleton decides where the branches are cut: one module per branch + the trunk.
        if target_modules is not None or grid_divisions is not None:
            raise ValueError("skeleton wyznacza cięcia gałęzi — nie łącz go z target_modules ani grid_divisions.")
        cuts = [1, 1, 1]
        force_split = True
    elif trigger == "intentional_modular":
        # Validation happens before any CSG: bad target_modules / grid_divisions raise ValueError here.
        cuts = _il.plan_modular_cuts(
            [float(v) for v in mesh.extents],
            target_modules=target_modules,
            grid_divisions=grid_divisions,
            min_modules=3 if d8_style == "voussoir_wedge" else _il.MIN_TARGET_MODULES,
            max_parts=max_parts,
        )
        force_split = True
    # D8 / P1: loose dowels on two perpendicular seam families cannot be assembled (a tile would have to slide
    # along both pin axes at once). Intentional 2D / 3D grids with a legacy seam style therefore get no dowels.
    pins_enabled = bool(add_dowel_pins)
    dowel_conflict = bool(
        add_dowel_pins and force_split and d8_style is None and sum(1 for c in cuts if int(c) > 1) >= 2
    )
    if dowel_conflict:
        pins_enabled = False
    pin_axes: List[int] = []
    total_needed = int(cuts[0]) * int(cuts[1]) * int(cuts[2])
    if (not has_custom_cut) and (not force_split) and (not fit_info["fits_on_bed"]) and total_needed > max_parts:
        return {
            "status": "too_many_parts",
            "error": (
                f"Model wymaga podziału na {total_needed} części (limit bezpieczeństwa: {max_parts}) "
                f"dla stołu {int(bed_mm[0])}×{int(bed_mm[1])}×{int(bed_mm[2])} mm. "
                "Zmniejsz skalę modelu w Etapie 1 lub wybierz większy stół drukarki."
            ),
            "fit_analysis": fit_info,
            "parts_count": 0,
            "dowel_pins_added": False,
            "split_style": d8_style or norm_style,
            "seam_clearance_mm": clearance,
            "stress_guided_used": False,
            "cut_diagnostics": [],
            "zip_path": None,
            "zip_url": None,
            "parts": [],
        }

    split_dir = output_dir / "split_parts"
    split_dir.mkdir(parents=True, exist_ok=True)
    for stale in split_dir.glob("*.stl"):
        stale.unlink()
    (split_dir / _il.MANIFEST_FILENAME).unlink(missing_ok=True)

    man = trimesh_to_manifold(mesh)
    if man is None:
        raise RuntimeError("Nie udało się przekonwertować siatki na zamknięty Manifold do podziału.")

    actual_pins_added = 0
    cut_diagnostics: List[Dict[str, Any]] = []
    warnings_out: List[str] = list(field_notes)
    stress_data = vertex_stress
    if stress_data is None and stress_guided:
        # D8: the real FEM field (vm_3d) wins over the RGB colormap of latest_stress.ply; PLY stays the fallback.
        stress_data = _il.field_vertex_stress(field) if field is not None else None
        if stress_data is None:
            stress_data = _load_vertex_stress(stress_mesh_path)
    if dowel_conflict:
        warnings_out.append(
            "Kołki ustalające pominięto: przy celowym podziale siatką w dwóch osiach kołki na prostopadłych szwach "
            "wykluczają montaż (kod dowel_axis_conflict). Moduły prowadzi sam kształt szwu; kołki są dostępne "
            "przy podziale w jednej osi (target_modules)."
        )
    stress_guided_used = False
    module_rows: Optional[List[Dict[str, Any]]] = None
    d8_extra: Dict[str, Any] = {}
    source_man = man

    if has_custom_points:
        p0, p1, p2 = [np.asarray(pt, dtype=np.float64) for pt in custom_cut_points[:3]]
        n_raw = np.cross(p1 - p0, p2 - p0)
        n_len = float(np.linalg.norm(n_raw))
        if n_len < 1e-8:
            raise ValueError("Podane 3 punkty custom_cut_points są współliniowe — nie można wyznaczyć płaszczyzny cięcia.")
        n = n_raw / n_len
        d = float(np.dot(n, p0))

        pins: List[mf.Manifold] = []
        if add_dowel_pins:
            try:
                rot_align = trimesh.geometry.align_vectors(n, np.array([0.0, 0.0, 1.0]))
                rot_inv = np.linalg.inv(rot_align)
                man_aligned = man.transform(rot_align[:3, :])
                aligned_pins = _find_dowel_pin_manifolds(
                    man_aligned,
                    axis_idx=2,
                    cut_coord=d,
                    pin_radius_mm=pin_radius_mm,
                    pin_depth_mm=pin_depth_mm,
                )
                pins = [p.transform(rot_inv[:3, :]) for p in aligned_pins]
            except Exception:
                pins = []

        if clearance > 0.01:
            upper = man.trim_by_plane(n.tolist(), d + 0.5 * clearance)
            lower = man.trim_by_plane((-n).tolist(), -(d - 0.5 * clearance))
        else:
            upper, lower = man.split_by_plane(n.tolist(), d)

        if pins:
            try:
                pin_union = mf.Manifold.batch_boolean(pins, mf.OpType.Add) if len(pins) > 1 else pins[0]
                if not lower.is_empty():
                    lower = lower - pin_union
                if not upper.is_empty():
                    upper = upper - pin_union
                actual_pins_added += len(pins)
            except Exception:
                pass

        pieces = [p for p in (lower, upper) if not p.is_empty()]
        if not pieces:
            warnings_out.append("Niestandardowa płaszczyzna cięcia nie podzieliła bryły na dwie części.")
            pieces = [man]

        cut_diagnostics.append({
            "axis": "CUSTOM_PLANE",
            "normal": [round(float(v), 4) for v in n],
            "offset_mm": round(float(d), 2),
            "stress_guided_applied": False,
            "custom_cut": True,
        })
        final_manifolds = _decompose_and_filter_slivers(pieces, man)

    elif custom_axis_idx is not None:
        bb = man.bounding_box()
        c_min = float(bb[custom_axis_idx])
        c_max = float(bb[custom_axis_idx + 3])
        if custom_cut_offset_mm is None:
            cut_coord = 0.5 * (c_min + c_max)
        else:
            cut_coord = float(custom_cut_offset_mm)

        if not (c_min + 2.0 < cut_coord < c_max - 2.0):
            warnings_out.append(
                f"Płaszczyzna cięcia {('X', 'Y', 'Z')[custom_axis_idx]}={cut_coord:.1f} mm leży poza zakresem modelu ({c_min:.1f}..{c_max:.1f} mm)."
            )

        pieces, actual_pins_added = _split_piece_along_axis(
            man,
            axis_idx=custom_axis_idx,
            n_cuts=2,
            add_dowel_pins=add_dowel_pins,
            pin_radius_mm=pin_radius_mm,
            pin_depth_mm=pin_depth_mm,
            cut_coords=[cut_coord],
            split_style=norm_style,
            seam_clearance_mm=clearance,
            bed_limit_mm=float(bed_mm[custom_axis_idx]),
            warnings_out=warnings_out,
        )
        cut_diagnostics.append({
            "axis": ("X", "Y", "Z")[custom_axis_idx],
            "nominal_mm": round(cut_coord, 2),
            "chosen_mm": round(cut_coord, 2),
            "shift_mm": 0.0,
            "stress_guided_applied": False,
            "custom_cut": True,
        })
        final_manifolds = _decompose_and_filter_slivers(pieces, man)

    elif d8_style is not None and (force_split or not fit_info["fits_on_bed"]):
        d8_cuts = [int(c) for c in cuts]
        if branches is not None:
            d8_cuts = [1, 1, 1]  # bed_overflow with a skeleton: the branches are the modules
        elif not force_split:
            # bed_overflow: module counts come from the bed analysis, reshaped to what the joint family supports.
            d8_cuts, note = _il.adapt_bed_cuts(d8_style, d8_cuts, [float(v) for v in mesh.extents])
            if note:
                warnings_out.append(note)
        plan = _il.split_interlocking(
            man,
            style=d8_style,
            cuts=d8_cuts,
            clearance_mm=clearance,
            nozzle_mm=float(nozzle_mm),
            material=material,
            joinery_target=joinery,
            field=field,
            wedge_angle_deg=wedge_angle_deg,
            tendon_diameter_mm=float(tendon_diameter_mm),
            engrave_part_numbers=bool(engrave_part_numbers),
            warnings_out=warnings_out,
            skeleton=branches,
        )
        final_manifolds = plan["manifolds"]
        module_rows = plan["modules"]
        d8_extra = plan.get("extra", {})
        cut_diagnostics.extend(plan.get("cut_diagnostics", []))
        # The FEM field steered at least one seam normal (e3): that is stress guidance as well.
        stress_guided_used = any(bool(d.get("stress_guided_applied")) for d in plan.get("cut_diagnostics", []))
        usable = sorted(float(b) - 2.0 * float(margin_mm) for b in bed_mm)
        for k, pm_man in enumerate(final_manifolds, start=1):
            pbb = pm_man.bounding_box()
            dims = sorted(float(pbb[a + 3] - pbb[a]) for a in range(3))
            if any(d > u + 0.5 for d, u in zip(dims, usable)):
                warnings_out.append(
                    f"Moduł {k} ({dims[2]:.0f}×{dims[1]:.0f}×{dims[0]:.0f} mm) nie mieści się na stole "
                    f"{int(bed_mm[0])}×{int(bed_mm[1])}×{int(bed_mm[2])} mm — zwiększ target_modules."
                )

    elif fit_info["fits_on_bed"] and not force_split:
        if branches is not None:
            warnings_out.append(
                "skeleton podano, ale model mieści się na stole, a split_trigger='bed_overflow' tnie tylko za duże "
                "modele — nie cięto gałęzi; użyj split_trigger='intentional_modular'."
            )
        rot_xyz = fit_info.get("recommended_rotation_xyz_deg")
        rot_deg = float(fit_info.get("recommended_rotation_z_deg", 0.0))
        if isinstance(rot_xyz, (list, tuple)) and len(rot_xyz) == 3 and any(abs(float(v)) > 1e-3 for v in rot_xyz):
            man = man.rotate([float(rot_xyz[0]), float(rot_xyz[1]), float(rot_xyz[2])])
        elif abs(rot_deg) > 1e-3:
            man = man.rotate([0.0, 0.0, rot_deg])
        final_manifolds = [man]
    else:
        global_bbox = man.bounding_box()
        pieces = [man]
        for axis_idx, n_cuts in enumerate(cuts):
            if n_cuts <= 1:
                continue
            g_min = float(global_bbox[axis_idx])
            g_max = float(global_bbox[axis_idx + 3])
            step = (g_max - g_min) / n_cuts
            nominal_cuts = [g_min + k * step for k in range(1, n_cuts)]
            bed_lim = float(bed_mm[axis_idx])
            global_cuts: List[float] = []
            seam_res_mm = 2.0 if norm_style == "flat" else 6.0
            for k_idx, nom_c in enumerate(nominal_cuts):
                seg_lo = g_min if k_idx == 0 else global_cuts[-1]
                seg_hi = g_max if k_idx == len(nominal_cuts) - 1 else nominal_cuts[k_idx + 1]
                if stress_guided and stress_data is not None:
                    best_c, diag = _optimize_stress_guided_cut_coord(
                        nom_c, axis_idx, seg_lo, seg_hi, bed_lim, stress_data, seam_reserve_mm=seam_res_mm
                    )
                    if diag.get("stress_guided_applied"):
                        stress_guided_used = True
                else:
                    best_c = nom_c
                    diag = {
                        "axis": ("X", "Y", "Z")[axis_idx],
                        "nominal_mm": round(nom_c, 2),
                        "chosen_mm": round(nom_c, 2),
                        "shift_mm": 0.0,
                        "stress_guided_applied": False,
                    }
                global_cuts.append(best_c)
                cut_diagnostics.append(diag)

            next_pieces: List[mf.Manifold] = []
            for p in pieces:
                slabs, n_pins = _split_piece_along_axis(
                    p,
                    axis_idx=axis_idx,
                    n_cuts=n_cuts,
                    add_dowel_pins=pins_enabled,
                    pin_radius_mm=pin_radius_mm,
                    pin_depth_mm=pin_depth_mm,
                    cut_coords=global_cuts,
                    split_style=norm_style,
                    seam_clearance_mm=clearance,
                    bed_limit_mm=bed_lim,
                    warnings_out=warnings_out,
                )
                next_pieces.extend(slabs)
                actual_pins_added += n_pins
                if n_pins > 0 and axis_idx not in pin_axes:
                    pin_axes.append(axis_idx)
            pieces = next_pieces

        final_manifolds = _decompose_and_filter_slivers(pieces, man)

    parts_meta: List[Dict[str, Any]] = []
    exported_files: List[Path] = []

    for idx, pm in enumerate(final_manifolds, start=1):
        tm = manifold_to_trimesh(pm)
        if has_custom_cut and auto_lay_flat:
            tm, lay_info = _lay_part_flat_on_bed(tm)
        else:
            lay_info = {
                "lay_flat_applied": False,
                "bed_face_area_mm2": 0.0,
                "tilt_corrected_deg": 0.0,
            }

        fname = f"{safe_proj}_part_{idx:02d}.stl"
        fpath = split_dir / fname
        tm.export(str(fpath))
        exported_files.append(fpath)

        b = tm.bounds
        ext = tm.extents
        ctr = tm.centroid
        parts_meta.append(
            {
                "index": idx,
                "name": f"Część {idx}",
                "filename": fname,
                "url": f"/outputs/split_parts/{fname}",
                "extents_mm": [round(float(ext[0]), 1), round(float(ext[1]), 1), round(float(ext[2]), 1)],
                "center_mm": [round(float(ctr[0]), 2), round(float(ctr[1]), 2), round(float(ctr[2]), 2)],
                "bounds": [[round(float(x), 2) for x in b[0]], [round(float(x), 2) for x in b[1]]],
                "volume_cm3": round(abs(float(tm.volume)) / 1000.0, 2),
                "faces": int(len(tm.faces)),
                "is_watertight": bool(tm.is_watertight),
                "color_hex": _PART_COLORS[(idx - 1) % len(_PART_COLORS)],
                "lay_flat_info": lay_info,
            }
        )

    manifest: Optional[Dict[str, Any]] = None
    verification: Optional[Dict[str, Any]] = None
    manifest_path: Optional[Path] = None
    if d8_active:
        src_bb = source_man.bounding_box()
        if module_rows is None:
            comp_dirs = None
            if field is not None:
                comp_dirs = [_il.sample_principal_axes(field, pm_["center_mm"])["e3"] for pm_ in parts_meta]
            module_rows = _il.describe_axis_aligned_modules(
                [pm_["center_mm"] for pm_ in parts_meta],
                [pm_["extents_mm"] for pm_ in parts_meta],
                src_bb[:3],
                src_bb[3:],
                cuts if (force_split or not fit_info["fits_on_bed"]) else [1, 1, 1],
                feature_amplitude_mm=0.0 if norm_style == "flat" else 5.2,
                compression_dirs=comp_dirs,
            )
        manifest_parts = []
        for pm_, row in zip(parts_meta, module_rows):
            pm_["role"] = row["role"]
            pm_["assembly_step"] = int(row["assembly_step"])
            if row["role"] == "keystone":
                pm_["name"] = "Zwornik K"
            manifest_parts.append({
                **{k: v for k, v in row.items() if not k.startswith("_")},
                "part_id": pm_["index"],
                "stl_filename": pm_["filename"],
                "center_mm": pm_["center_mm"],
            })
        manifest_extra = {k: v for k, v in d8_extra.items() if k not in ("tendon_paths_mm", "tendon_radius_mm")}
        if d8_style is None:
            # Loose dowels are not solids of any module: declare them so that the verification can judge them.
            manifest_extra["dowel_pins"] = {
                "requested": bool(add_dowel_pins),
                "applied": bool(actual_pins_added > 0),
                "count": int(actual_pins_added),
                "axes": ["XYZ"[a] for a in sorted(pin_axes)],
                "radius_mm": round(float(pin_radius_mm), 3),
                "depth_mm": round(float(pin_depth_mm), 3),
                "reason": "dowel_axis_conflict" if dowel_conflict else None,
            }
        manifest = _il.build_assembly_manifest(
            manifest_parts,
            project=safe_proj,
            split_style=d8_style or norm_style,
            split_trigger=trigger,
            joinery_target=joinery,
            clearance_mm=clearance,
            nozzle_mm=float(nozzle_mm),
            tendon_paths_mm=d8_extra.get("tendon_paths_mm"),
            tendon_radius_mm=d8_extra.get("tendon_radius_mm"),
            extra=manifest_extra,
        )
        if verify_assembly:
            verification = _il.verify_interlocking_assembly(
                final_manifolds, manifest, clearance_mm=clearance, nozzle_mm=float(nozzle_mm)
            )
            manifest["verification"] = verification
        manifest_path = _il.write_assembly_manifest(manifest, split_dir)

    latest_zip = output_dir / "latest_split_parts.zip"
    named_zip = output_dir / f"{safe_proj}_split_parts.zip"
    for zp in (latest_zip, named_zip):
        with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for fp in exported_files:
                zf.write(fp, arcname=fp.name)
            if manifest_path is not None:
                zf.write(manifest_path, arcname=manifest_path.name)

    d8_result: Dict[str, Any] = {}
    if d8_active:
        d8_result = {
            "split_trigger": trigger,
            "joinery_target": joinery,
            "assembly_manifest": manifest,
            "assembly_manifest_path": str(manifest_path) if manifest_path is not None else None,
            "assembly_verification": verification,
        }

    return {
        **d8_result,
        "fit_analysis": fit_info,
        "parts_count": len(parts_meta),
        "dowel_pins_added": bool(actual_pins_added > 0),
        "dowel_pins_count": int(actual_pins_added),
        "split_style": d8_style or norm_style,
        "seam_clearance_mm": clearance,
        "stress_guided_used": bool(stress_guided_used),
        "custom_cut_applied": bool(has_custom_cut),
        "cut_diagnostics": cut_diagnostics,
        "warnings": warnings_out,
        "zip_path": str(latest_zip),
        "zip_url": "/outputs/latest_split_parts.zip",
        "parts": parts_meta,
    }

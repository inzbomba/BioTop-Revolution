"""Stage 4: Printer Bed Fit Analysis & Interlocking Multi-Part Mesh Splitting."""

from __future__ import annotations
import math
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import manifold3d as mf
import numpy as np
import trimesh

from biotopo.engine.cancel import check_cancelled, report_progress
from biotopo.engine.precision import manifold_to_trimesh, trimesh_to_manifold
from biotopo.print3d import dowels as _dowels
from biotopo.print3d import interlocking as _il
from biotopo.print3d import site_split as _sites
from biotopo.print3d import seam_softness
from biotopo.print3d import split_check as _check
from biotopo.print3d.assembly_plan import show_plan, steps_from_parts
from biotopo.print3d.bed_layout import lay_out
from biotopo.print3d.bone_parts import BoneJob
from biotopo.print3d.bone_parts import make as make_bone
from biotopo.print3d.profiles import PRINTER_PROFILES, get_printer_profile
from biotopo.print3d.split_package import extra_files, part_labels, publish, write_package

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
    # Three passes of a 0.4 mm nozzle must stay around the hole; where they do not fit there is no dowel.
    min_wall = 1.2
    valid_mask = edt >= (pin_radius_mm + min_wall)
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

        # The pin with its wall must lie in the material along the whole depth, not only in the plane of the cut.
        around = (pin_radius_mm + min_wall) / math.cos(math.pi / 32)
        sleeve = mf.Manifold.cylinder(2.0 * pin_depth_mm + 2.0 * min_wall, around, around, 32, center=True)
        sleeve = (sleeve.rotate([0.0, 90.0, 0.0]) if axis_idx == 0 else sleeve.rotate([90.0, 0.0, 0.0]) if axis_idx == 1 else sleeve).translate(pos)
        if float((sleeve - piece).volume()) <= 0.002 * expected_full_vol:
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


def _middle(m: mf.Manifold) -> np.ndarray:
    bb = np.asarray(m.bounding_box(), dtype=np.float64)
    return 0.5 * (bb[:3] + bb[3:])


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
    holes_out: Optional[List[_dowels.Hole]] = None,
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
        check_cancelled()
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
                if holes_out is not None:
                    holes_out += [(_middle(q), np.asarray(normal)) for q in pins]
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


def _one_style_chain(man: mf.Manifold, **kw: Any) -> Dict[str, Any]:
    """`split_interlocking` whose refusals speak to the user: joint names instead of identifiers, Polish and English."""
    style = str(kw["style"])
    try:
        return _il.split_interlocking(man, **kw)
    except (_il.SeamNotPossible, NotImplementedError):
        raise
    except (ValueError, RuntimeError) as exc:
        text = str(exc)
        name = _sites.JOINTS[style]
        if isinstance(exc, RuntimeError) or text.startswith("assembly_manifest"):
            text = "kształtu tego łączenia nie da się zbudować na tej bryle"
        for key, names in _sites.JOINTS.items():
            text = text.replace(f"split_style={key!r}", f"„{names['pl']}”").replace(f"{key}: ", "").replace(key, names["pl"])
        text = text.replace("target_modules", "liczbę modułów").replace("(cut_at_mm) ", "").replace("grid_divisions", "siatka modułów")
        raise _sites.SplitRefused(
            f"{name['pl'][0].upper() + name['pl'][1:]}: {text.rstrip('.')}. Użyj trybu Auto, który dobiera łączenie osobno do każdego miejsca.",
            f"{name['en'][0].upper() + name['en'][1:]}: this joint does not fit the body where it would be cut (too thin, hollow, branched or cut off). Use Auto, which picks a joint for every place separately.",
            "joint_does_not_fit", {"split_mode": "auto"}) from exc


def _chain_troubles(whole: mf.Manifold, parts: Sequence[mf.Manifold], style: str, extra: Dict[str, Any], bed_mm: Sequence[float], trigger: str, warnings: List[str]) -> List[Dict[str, str]]:
    """What makes parts of a one-style split unusable: too big for the bed, material added. Smaller deviations are only named."""
    out: List[Dict[str, str]] = []
    big = [str(i) for i, p in enumerate(parts, start=1) if _check.place_on_bed(_check.points_of(p), bed_mm) is None]
    if big:
        bed = "×".join(f"{float(b):.0f}" for b in bed_mm)
        out.append({"code": "too_big", "pl": f"części {', '.join(big)} nie mieszczą się na stole {bed} mm" + (", zwiększ liczbę modułów" if trigger == "intentional_modular" else ""),
                    "en": f"parts {', '.join(big)} do not fit the {bed} mm bed" + (", raise the number of modules" if trigger == "intentional_modular" else "")})
    total = float(whole.volume())
    added = float(((extra.get("joinery") or {}).get("added_volume_mm3")) or 0.0)
    if added > max(5.0, 0.002 * total) or added > 0.05 * total:
        share = 100.0 * added / max(total, 1e-9)
        row = {"code": "material_added", "pl": f"przy szwach doszło {f'{added / 1000.0:.1f}'.replace('.', ',')} cm³ materiału, którego nie ma w modelu ({f'{share:.1f}'.replace('.', ',')}%), bo to łączenie potrzebuje pełnego przekroju",
               "en": f"{added / 1000.0:.1f} cm³ of material that is not in the model was added at the seams ({share:.1f}%), because this joint needs a solid section"}
        if share > 5.0:
            out.append(row)
        else:
            warnings.append(f"Uwaga: {row['pl']}. / Note: {row['en']}.")
    return out


def _refuse_chain(style: str, troubles: Sequence[Dict[str, str]]) -> ValueError:
    name = _sites.JOINTS[style]
    return _sites.SplitRefused(
        f"„{name['pl'][0].upper() + name['pl'][1:]}” na całej bryle nie daje dobrego podziału: {'; '.join(t['pl'] for t in troubles)}. Użyj trybu Auto, który tnie i łączy każdą gałąź osobno.",
        f"“{name['en'][0].upper() + name['en'][1:]}” used on the whole body does not give a good split: {'; '.join(t['en'] for t in troubles)}. Use Auto, which cuts and joins every branch separately.",
        troubles[0]["code"], {"split_mode": "auto"})


def _plain_manifest(parts: Sequence[mf.Manifold], meta: List[Dict[str, Any]], project: str, style: str, trigger: str, clearance: float, nozzle: float, bed_mm: Sequence[float], warnings: List[str]) -> Dict[str, Any]:
    """Order and direction of assembly for the older seams: slices first, then slices with one another, checked for collisions."""
    light = [p.simplify(0.01) for p in parts] if sum(p.num_tri() for p in parts) > 60_000 else list(parts)
    plan, stuck = _check.find_plan(light)
    steps = [{"step": k, "moving": m["moving"], "fixed": m["fixed"], "direction": m["direction"], "twist": None, "ok": True, "collision_mm3": 0.0} for k, m in enumerate(plan, start=1)]
    rows = [{**st, "seams": [], "text": _step_text(st, st["fixed"], True)} for st in steps]
    lay = {str(i): _check.place_on_bed(_check.points_of(p), bed_mm) for i, p in enumerate(parts, start=1)}
    if stuck:
        warnings.append("Nie znalazłem kolejności składania dla części: " + "; ".join(", ".join(map(str, g)) for g in stuck) + ". Sprawdź je przed drukiem. / No order of assembly was found for parts: "
                        + "; ".join(", ".join(map(str, g)) for g in stuck) + ". Check them before printing.")
    return _manifest_from_plan(rows, meta, project, style, trigger, None, clearance, nozzle, None, {
        "instruction": "assembly_plan", "bed_mm": [float(b) for b in bed_mm], "assembly_plan": rows, "print_positions": lay,
        "verification": {"ok": not stuck and all(lay.values()), "insertion_ok": not stuck, "codes": (["cannot_assemble"] if stuck else []) + ([] if all(lay.values()) else ["too_big"]), "not_separable": stuck}})


_SHARE = ((1 / 4, "1/4"), (1 / 3, "1/3"), (1 / 2, "1/2"), (2 / 3, "2/3"), (3 / 4, "3/4"), (1.0, "1"))


def _motion_text(motion: Dict[str, Any], who: str, where: str, many: bool, several: bool, way: Tuple[str, str]) -> Tuple[str, str]:
    """The move of a seam that grows from the form: turned in, or slid in from the side."""
    pl_who, en_who = ("Zespół części" if many else "Część") + f" {who}", ("Group of parts" if many else "Part") + f" {who}"
    if motion["kind"] == "screw":
        turn = abs(float(motion["travel_mm"]) / float(motion["lead_mm"]))
        share = min(_SHARE, key=lambda q: abs(q[0] - turn))[1]
        if turn >= 1.05:                                                   # far from the usual third of a turn: the number itself
            share = f"{turn:.1f}"
        small = turn < 0.2 and f"{5.0 * max(1, round(72.0 * turn)):.0f}°"          # several branches turned in together: a short turn is easier to picture in degrees
        right = float(motion["lead_mm"]) > 0.0                            # a right-hand screw goes in clockwise, seen along the push
        return (f"{pl_who}: wkręć {way[0]} w {'zespół części' if several else 'część'} {where}, w {'prawo' if right else 'lewo'}, ok. {small or share.replace('.', ',') + ' obrotu'}, do oporu",
                f"{en_who}: turn {way[1]} into {'the group of parts' if several else 'part'} {where}, to the {'right' if right else 'left'}, about {small or share + ' of a turn'}, until it stops")
    bow = motion["kind"] == "arc"
    return (f"{pl_who}: wsuń z boku{', po łuku,' if bow else ''} {way[0]} do {'zespołu części' if several else 'części'} {where}, do oporu",
            f"{en_who}: slide in from the side{' along an arc,' if bow else ''} {way[1]} into {'the group of parts' if several else 'part'} {where}, until it stops")


def _step_text(st: Dict[str, Any], onto: Sequence[int], glue: Optional[bool], names: Optional[Sequence[str]] = None, clicks: bool = False, dots: int = 0) -> Dict[str, str]:
    """One line of the assembly instruction. `glue`: True = only glue holds it, False = it hooks as well, None = nothing to say."""
    pl_way, en_way = _way(st["direction"])
    who, where = (", ".join(str(names[i - 1]) if names else str(i) for i in sorted(group)) for group in (st["moving"], onto))
    many, several = len(st["moving"]) > 1, len(onto) > 1
    pl = f"{'Zespół części' if many else 'Część'} {who}: wsuń {pl_way} do {'zespołu części' if several else 'części'} {where}"
    en = f"{'Group of parts' if many else 'Part'} {who}: push {en_way} into {'the group of parts' if several else 'part'} {where}"
    motion = st.get("motion")
    if motion and (motion["kind"] != "straight" or motion.get("from_side")):
        pl, en = _motion_text(motion, who, where, many, several, (pl_way, en_way))
    if st.get("twist"):
        tw = st["twist"]
        right = float(np.dot(np.asarray(tw["axis"], dtype=np.float64), np.asarray(st["direction"], dtype=np.float64))) * float(tw["angle_deg"]) > 0.0      # right-hand rule, seen along the push
        ang = abs(float(tw["angle_deg"]))
        pl = pl + f" i obróć o {ang:.0f}° w {'prawo' if right else 'lewo'}, patrząc w kierunku wsuwania"
        en = en + f" and turn by {ang:.0f}° to the {'right' if right else 'left'}, looking along the push"
    if clicks:
        n = "kropka" if dots == 1 else "kropki"
        pl, en = pl + (f", {n} do {'kropki' if dots == 1 else 'kropek'} ({'●' * dots})" if dots else "") + ". Wciskaj prosto do drugiego kliknięcia", en + (f", dot{'' if dots == 1 else 's'} to dot{'' if dots == 1 else 's'} ({'●' * dots})" if dots else "") + ". Push straight until the second click"
    elif glue is not None:
        pl, en = pl + (", na klej" if glue else ", zaczepia; sklej całą powierzchnię"), en + (", with glue" if glue else ", it hooks in; glue the whole face")
    return {"pl": pl + ".", "en": en + "."}


def _stand_notices(layout: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """What a person has to know about parts that stand on a stand, and which joint comes out worse because it cannot be printed upright."""
    from biotopo.print3d.bed_layout import WORSE_DEG

    rows = [p for q in (layout or {}).get("plates", []) for p in q["parts"]]
    out: List[Dict[str, str]] = []
    on = [str(p["part_id"]) for p in rows if p.get("stand")]
    if on:
        out.append({"code": "print_stands", "pl": f"Części {', '.join(on)} stoją na stole łączeniem pionowo, na podstawkach dodanych przez program (są w plikach plates/*.3mf). Po druku odłam podstawkę i podpórki, wygładź ślad, a w łączeniu nie zostawiaj resztek.",
                    "en": f"Parts {', '.join(on)} stand on the bed with the joint upright, on stands added by the program (they are in the plates/*.3mf files). After printing snap off the stand and the props, smooth the mark and leave nothing in the joint."})
    bad = [(int(k), p["part_id"], a) for p in rows for k, a in (p.get("joints_tilt_deg") or {}).items() if WORSE_DEG < a < 180.0 - WORSE_DEG]
    if bad:
        pl, en = ", ".join(f"łączenie {k} w części {i} (pochylone o {a}°)" for k, i, a in sorted(bad)), ", ".join(f"joint {k} in part {i} (leaning {a}°)" for k, i, a in sorted(bad))
        out.append({"code": "joint_leans", "pl": f"Ta część ma łączenia w kilku kierunkach, więc nie każde da się wydrukować pionowo. Gorzej wyjdzie {pl}: jego dolna strona wisi w powietrzu. Przymierz je najpierw; gdy nie klika, wygładź nawis albo daj kroplę kleju.",
                    "en": f"This part has joints in several directions, so not each of them can be printed upright. Worse will come out {en}: its lower side hangs in the air. Try it first; if it does not click, smooth the overhang or add a drop of glue."})
    down = [(int(k), p["part_id"]) for p in rows if (p.get("stand") or {}).get("on_petals") for k, a in (p.get("joints_tilt_deg") or {}).items() if a > 180.0 - WORSE_DEG]
    if down:
        pl, en = ", ".join(f"łączenie {k} w części {i}" for k, i in down), ", ".join(f"joint {k} in part {i}" for k, i in down)
        out.append({"code": "joint_down", "pl": f"Przeczytaj przed drukiem. Ta część ma łączenia na dwóch końcach, więc jedno drukuje się w dół: {pl}. Podparte są tylko czubki, w gnieździe nie ma podpór i nie włączaj ich w slicerze. Sufity dołków mogą lekko zwisać: po druku przymierz parę, zanim złożysz resztę. Pewniej jest podzielić tak, żeby każda część miała jedno łączenie.",
                    "en": f"Read before printing. This part has joints at both ends, so one of them is printed facing down: {en}. Only the tips are held; there are no supports in the socket, and do not switch them on in the slicer. The vaults of the pits may sag a little: try the pair before you assemble the rest. It is safer to divide so that every part has one joint."})
    return out


def _finish(parts: Sequence[mf.Manifold], meta: List[Dict[str, Any]], manifest: Optional[Dict[str, Any]], steps: Sequence[Dict[str, Any]], seams: Sequence[Dict[str, Any]], notices: Sequence[Dict[str, str]],
            project: str, bed_mm: Sequence[float], clearance: Any, files: Sequence[Path], zip_paths: Sequence[Path], locked: Sequence[Sequence[int]] = (), stl_flat: bool = False, layout: Optional[Dict[str, Any]] = None, bone: Optional[BoneJob] = None, nozzle: float = 0.4) -> Tuple[Dict[str, Any], List[Tuple[Path, Path]]]:
    """Plates, the plan to show and the package. Returns the fields of the report (`bed_layout`, `assembly_view`, `bone_core`) and the packages to publish."""
    layout = layout or lay_out(parts, bed_mm)
    printed, middle, picture = make_bone(parts, meta, layout, files, bone, nozzle) if bone else (parts, None, "")
    view = show_plan(steps, {m["index"]: np.asarray(p.bounding_box()).reshape(2, 3).tolist() for m, p in zip(meta, parts)}, part_labels(meta), locked)
    extras = extra_files(parts, meta, project, layout, view, seams, notices, clearance, stl_flat, printed, middle, picture)
    slim = {**layout, "plates": [{**q, "parts": [{k: v for k, v in p.items() if k != "outline_mm" and not k.startswith("_")} for p in q["parts"]]} for q in layout["plates"]]}
    if manifest is not None:
        manifest.update(bed_layout=slim, assembly_ready=view["ready"], assembly_why_not=None if view["ready"] else view["why"])
        if middle:
            manifest["bone_core"] = {k: v for k, v in middle.items() if k not in ("notices", "section_url")}
    return {"bed_layout": slim, "assembly_view": view, **({"bone_core": middle} if middle else {})}, write_package(zip_paths, files, extras, manifest, _il.MANIFEST_FILENAME)


def _manifest_from_plan(steps: Sequence[Dict[str, Any]], meta: List[Dict[str, Any]], project: str, style: str, trigger: str, joinery: Optional[str], clearance: float, nozzle: float,
                        field: Optional[Dict[str, Any]], extra: Dict[str, Any], joint_kinds: Optional[Dict[int, str]] = None) -> Dict[str, Any]:
    """The manifest contract (one step and one direction per part) filled from a plan that also moves whole groups."""
    order: List[int] = []
    way: Dict[int, Sequence[float]] = {}
    for st in steps:
        order += [i for i in list(st["fixed"]) + list(st["moving"]) if i not in order]
        for i in st["moving"]:
            way.setdefault(i, st["direction"])
    order += [m["index"] for m in meta if m["index"] not in order]
    rows = []
    for m in meta:
        i = m["index"]
        comp = _il.sample_principal_axes(field, m["center_mm"])["e3"] if field else None
        rows.append({"part_id": i, "stl_filename": m["filename"], "role": "abutment" if order.index(i) == 0 else "segment", "assembly_step": order.index(i) + 1,
                     "insertion_vector": np.asarray(way.get(i, (0.0, 0.0, -1.0)), dtype=np.float64), "recommended_explode_mm": _il.recommended_explode_mm(max(m["extents_mm"]), 5.0),
                     "local_compression_dir": comp if comp is not None else np.eye(3)[int(np.argmax(m["extents_mm"]))], "center_mm": m["center_mm"], "joint_kind": (joint_kinds or {}).get(i)})
    return _il.build_assembly_manifest(rows, project=project, split_style=style, split_trigger=trigger, joinery_target=joinery, clearance_mm=clearance, nozzle_mm=nozzle, extra=extra)


_WAY = {"XYZ"[a] + sg: names for a, pair in enumerate(((("w prawo", "to the right"), ("w lewo", "to the left")), (("do tyłu", "to the back"), ("do przodu", "to the front")), (("do góry", "up"), ("w dół", "down"))))
        for sg, names in zip("+-", pair)}


def _way(direction: Sequence[float]) -> Tuple[str, str]:
    """Direction of a move in words, seen from the front (Y goes away from the viewer)."""
    d = np.asarray(direction, dtype=np.float64)
    a = int(np.argmax(np.abs(d)))
    words = [_WAY["XYZ"[k] + ("+" if d[k] > 0 else "-")] for k in np.argsort(-np.abs(d)) if abs(d[k]) > 0.15]
    if abs(d[a]) > 0.97:
        return words[0]
    return "skosem " + " i ".join(w[0] for w in words), "at a slant " + " and ".join(w[1] for w in words)      # the exact direction is in the manifest


def _split_place_by_place(
    mesh: trimesh.Trimesh, output_dir: Path, project_name: str, bed_mm: Sequence[float], mode: str, split_style: str, mix_styles: Optional[Sequence[str]], allow_substitute: bool,
    add_dowel_pins: bool, pin_radius_mm: float, pin_depth_mm: float, max_parts: int, seam_clearance_mm: Optional[float], stress_guided: bool, stress_mesh_path: Optional[Path],
    vertex_stress: Optional[Tuple[np.ndarray, np.ndarray]], custom_cut_axis: Optional[str], custom_cut_offset_mm: Optional[float], custom_cut_points: Optional[Sequence[Any]], split_trigger: str,
    target_modules: Optional[int], grid_divisions: Optional[Sequence[int]], field_data: Optional[Any], nozzle_mm: float, engrave_part_numbers: bool, skeleton_nodes: Optional[Sequence[Sequence[float]]],
    swell_seams: bool = False, cut_places: Optional[Sequence[Any]] = None, seam_look: str = "visible", bone: Optional[BoneJob] = None,
) -> Dict[str, Any]:
    """`split_mode` of `split_mesh_for_bed`: seams chosen place by place, assembly plan and an independent check for every split."""
    trigger = _il.normalize_split_trigger(split_trigger)
    if custom_cut_points is not None or grid_divisions is not None:
        raise _sites.SplitRefused("Cięcie przez trzy punkty i siatka modułów działają tylko bez trybu Auto, Wybieram sam i Mix.", "A cut through three points and a grid of modules work only without the Auto, I choose and Mix modes.", "bad_request")
    if not (math.isfinite(float(nozzle_mm)) and 0.1 <= float(nozzle_mm) <= 2.0):
        raise _sites.SplitRefused("Średnica dyszy musi mieścić się między 0,1 a 2,0 mm.", "The nozzle diameter must be between 0.1 and 2.0 mm.", "bad_request")
    if seam_look not in ("visible", "hidden"):
        raise _sites.SplitRefused("Wygląd szwu to visible (widoczny) albo hidden (schowany).", "The look of a seam is visible or hidden.", "bad_request")
    styles: List[str] = []
    for raw in ([split_style] if mode == "manual" else list(mix_styles or []) if mode == "mix" else []):
        key = str(raw).strip().lower()
        styles.append(_il.resolve_interlocking_style(key) or _SPLIT_STYLE_ALIASES.get(key, key))
    clearance = None if seam_clearance_mm is None else round(float(max(0.05, min(0.6, seam_clearance_mm))), 2)      # with no gap at all the parts would share walls in the file
    field = _il.load_field_data(field_data) if field_data is not None else None
    stress = vertex_stress if stress_guided else None
    if stress is None and stress_guided:
        stress = _il.field_vertex_stress(field) or _load_vertex_stress(stress_mesh_path)
    man = trimesh_to_manifold(mesh)
    if man is None:
        raise _sites.SplitRefused("Siatka modelu nie jest zamknięta, więc nie da się jej podzielić. Napraw ją i spróbuj ponownie.", "The mesh of the model is not closed, so it cannot be divided. Repair it and try again.", "not_closed")
    plane = None
    if custom_cut_axis is not None:
        a = "xyz".find(str(custom_cut_axis).strip().lower())
        if a < 0:
            raise _sites.SplitRefused("Oś cięcia to x, y albo z.", "The axis of a cut is x, y or z.", "bad_request")
        bb = man.bounding_box()
        plane = (a, 0.5 * (bb[a] + bb[a + 3]) if custom_cut_offset_mm is None else float(custom_cut_offset_mm))
    if trigger == "intentional_modular" and plane is None and target_modules is None:
        raise _sites.SplitRefused("Podaj liczbę modułów.", "Give the number of modules.", "bad_request")
    if target_modules is not None and trigger == "intentional_modular":
        _il.plan_modular_cuts([float(v) for v in mesh.extents], target_modules=target_modules, max_parts=max_parts)      # range check
    out = _sites.split_by_sites(
        man, bed_mm, mode=mode, styles=styles, allow_substitute=allow_substitute, clearance_mm=clearance, nozzle_mm=float(nozzle_mm), field=field, stress=stress, nodes_mm=skeleton_nodes,
        dowels=add_dowel_pins, dowel_radius_mm=pin_radius_mm, dowel_depth_mm=pin_depth_mm, numbers=engrave_part_numbers,
        target_modules=target_modules if trigger == "intentional_modular" and plane is None else None, plane=plane, max_parts=max_parts, swell=swell_seams, hidden=seam_look == "hidden", places=cut_places,
    )
    if seam_clearance_mm is not None and seam_clearance_mm < 0.05:
        out["check"]["remarks"].append(_check.say("Luz mniejszy niż 0,05 mm zamieniono na 0,05 mm, bo inaczej ściany części leżałyby na sobie.", "A gap below 0.05 mm was raised to 0.05 mm, otherwise the walls of the parts would lie on each other.", "gap_raised"))
    return _deliver_sites(out, mesh, output_dir, project_name, bed_mm, mode, styles, clearance, float(nozzle_mm), trigger, stress is not None, plane is not None, field, bone)


def _read_motion(raw: Any, d: np.ndarray, twist: Any) -> Dict[str, Any]:
    """A way in along a screw or an arc given from outside, checked; `reach_mm` and `seat_mm` may be missing. Its own `direction` is the one that counts."""
    Refused = _sites.SplitRefused
    good, kind = False, ""
    try:
        kind = str(raw["kind"])
        if kind == "straight" and twist is None:
            return {"kind": "straight", "direction": (d / np.linalg.norm(d)).tolist(), "travel_mm": 0.0}
        axis, point = np.asarray(raw["axis"], dtype=np.float64).reshape(3), np.asarray(raw["axis_point_mm"], dtype=np.float64).reshape(3)
        size, travel, reach = float(raw["lead_mm" if kind == "screw" else "radius_mm"]), float(raw["travel_mm"]), float(raw.get("reach_mm") or 0.0)
        seat = np.asarray(raw["seat_mm"], dtype=np.float64).reshape(3) if raw.get("seat_mm") is not None else None
        numbers = np.array([*axis, *point, size, travel, reach, *(seat if seat is not None else ())])
        good = kind in ("screw", "arc") and twist is None and bool(np.isfinite(numbers).all()) and float(np.abs(numbers).max()) <= 1e5 and float(np.linalg.norm(axis)) > 1e-9
        good = good and abs(size) >= 1.0 and 0.0 < travel <= 2000.0 and 0.0 <= reach <= 500.0 and (kind == "screw" or size > 0.0) and travel / abs(size) * (360.0 if kind == "screw" else 57.3) <= 1080.0
        if good:
            axis = axis / np.linalg.norm(axis)
            if kind == "screw":
                d = -axis                                                  # a screw goes in along its own axis, whatever else was written
                seat = point if seat is None else seat
            else:
                if seat is None:
                    side = np.cross(-d / np.linalg.norm(d), axis)
                    seat = point + size * side / max(float(np.linalg.norm(side)), 1e-9) if np.linalg.norm(side) > 0.05 else point
                arm = seat - point - float((seat - point) @ axis) * axis
                good = abs(float(np.linalg.norm(arm)) - size) <= 0.05 * size + 0.5      # the seat has to lie on the arc
                if good:
                    d = -np.cross(axis, arm)
    except (KeyError, TypeError, ValueError, AttributeError):
        good = False
    if not good:
        raise Refused("Ruch potrzebuje pól kind (screw albo arc), axis, axis_point_mm, lead_mm (śruba) albo radius_mm (łuk) i travel_mm, najwyżej trzy obroty, bez twist; punkt seat_mm leży na łuku.",
                      "A motion needs kind (screw or arc), axis, axis_point_mm, lead_mm (screw) or radius_mm (arc) and travel_mm, at most three turns, without twist; the point seat_mm lies on the arc.", "bad_request")
    return {"kind": kind, "direction": (d / np.linalg.norm(d)).tolist(), "axis": axis.tolist(), "axis_point_mm": point.tolist(), "lead_mm" if kind == "screw" else "radius_mm": size, "travel_mm": travel,
            "reach_mm": reach, "seat_mm": seat.tolist()}


def check_external_split(
    whole: trimesh.Trimesh, parts: Sequence[trimesh.Trimesh], output_dir: Path, project_name: str, bed_mm: Sequence[float], clearance_mm: float = 0.2, nozzle_mm: float = 0.4,
    names: Optional[Sequence[str]] = None, assembly: Optional[Sequence[Dict[str, Any]]] = None, seams: Optional[Sequence[Dict[str, Any]]] = None, made_by: str = "",
) -> Dict[str, Any]:
    """Parts divided outside BioTop (an agent's own code, another program) measured with the same check as BioTop's own.

    `parts` lie where they belong in the model, in mm. `assembly`: [{"part": id | "parts": [ids], "onto": [ids]?, "direction": [x, y, z], "twist": {...}? | "motion": {...}?}] in order; without it the program
    looks for an order itself. `seams`: optional [{"parts": [a, b], "joint": text, "why": text}] shown next to the parts. The files are kept as they came; nothing is repaired.
    """
    Refused = _sites.SplitRefused
    if not 2 <= len(parts) <= 120:
        raise Refused("Podaj od 2 do 120 części.", "Give 2 to 120 parts.", "bad_request")
    if names is not None and len(names) != len(parts):
        raise Refused(f"Podano {len(names)} nazw na {len(parts)} części.", f"{len(names)} names for {len(parts)} parts were given.", "bad_request")
    man = trimesh_to_manifold(whole)
    if man is None:
        raise Refused("Model w programie nie jest zamkniętą bryłą, więc nie ma z czym porównać części.", "The model in the program is not a closed body, so there is nothing to compare the parts with.", "not_closed")
    solids: List[mf.Manifold] = []
    for i, tm in enumerate(parts, start=1):
        m = mf.Manifold(mf.Mesh(vert_properties=np.asarray(tm.vertices, dtype=np.float32), tri_verts=np.asarray(tm.faces, dtype=np.uint32)))
        if m.status() != mf.Error.NoError or m.is_empty() or float(m.volume()) <= 0.0:
            who = names[i - 1] if names else str(i)
            raise Refused(f"Część {who} nie jest szczelną bryłą. Zamknij jej siatkę i wyślij ponownie.", f"Part {who} is not a closed body. Close its mesh and send it again.", "not_closed")
        solids.append(m)
    by_name = {str(n): i for i, n in enumerate(names, start=1)} if names else {}
    lo, hi = _check.box(man)[:3], _check.box(man)[3:]
    far = [i for i, m in enumerate(solids, start=1) if np.any(_check.box(m)[:3] < lo - 0.25 * (hi - lo).max()) or np.any(_check.box(m)[3:] > hi + 0.25 * (hi - lo).max())]
    if far:
        raise Refused(f"Części {', '.join(names[i - 1] if names else str(i) for i in far)} leżą poza modelem. Zapisz je na ich miejscach w modelu, w tych samych jednostkach.",
                      f"Parts {', '.join(names[i - 1] if names else str(i) for i in far)} lie outside the model. Save them where they belong in the model, in the same units.", "out_of_place")

    def who_is(raw: Any) -> int:
        """A number is the position of the file, a text is the name (or the number written as text when no part has such a name)."""
        if isinstance(raw, str) and raw in by_name:
            return by_name[raw]
        try:
            i = int(raw)
        except (TypeError, ValueError):
            i = 0
        if isinstance(raw, bool) or not 1 <= i <= len(parts):
            raise Refused(f"Nie ma części „{raw}”.", f"There is no part “{raw}”.", "bad_request")
        return i

    plan: Optional[List[Dict[str, Any]]] = None
    if assembly:
        plan, moved = [], [[who_is(q) for q in (st.get("parts") or [st.get("part")])] for st in assembly]
        group = {i: {i} for i in range(1, len(parts) + 1)}               # what is already joined with what; every step joins two groups
        if all(any(i in m for m in moved) for i in group) and not assembly[0].get("onto"):
            raise Refused("Wszystkie części się ruszają. Wskaż w pierwszym kroku, do czego dokładamy (onto).", "Every part moves. Say in the first step what the part is put onto (onto).", "bad_request")
        still = [i for i in group if all(i not in m for m in moved)]
        base = still[0] if still else who_is(assembly[0]["onto"][0])
        for st, moving in zip(assembly, moved):
            try:
                d = np.asarray(st.get("direction"), dtype=np.float64).reshape(3)
            except (TypeError, ValueError) as exc:
                raise Refused("Kierunek wsuwania to trzy liczby [x, y, z].", "The direction of a move is three numbers [x, y, z].", "bad_request") from exc
            if not np.isfinite(d).all() or float(np.linalg.norm(d)) < 1e-9:
                raise Refused("Kierunek wsuwania nie może być zerowy.", "The direction of a move cannot be zero.", "bad_request")
            whole_group = set().union(*(group[i] for i in moving))
            target = set().union(*(group[who_is(q)] for q in st["onto"])) if st.get("onto") else set(group[base])
            label = lambda ids: ", ".join(names[i - 1] if names else str(i) for i in sorted(ids))      # noqa: E731
            if len({id(group[i]) for i in moving}) != 1 or whole_group != set(moving):
                raise Refused(f"Części {label(whole_group)}: razem ruszają się tylko części już połączone, i to wszystkie. Dodaj kroki, które je łączą.",
                              f"Parts {label(whole_group)}: only parts already joined move together, and all of them. Add the steps that join them.", "bad_request")
            if len({id(group[i]) for i in target}) != 1 or target & whole_group:
                raise Refused(f"Części {label(target)} nie są jeszcze jednym zespołem albo same się ruszają. Dodaj krok, który je łączy.",
                              f"Parts {label(target)} are not one group yet or move themselves. Add the step that joins them.", "bad_request")
            moving, fixed = sorted(whole_group), sorted(target)
            tw = st.get("twist")
            if tw is not None:
                try:
                    tw = {"axis": [float(v) for v in tw["axis"]], "axis_point_mm": [float(v) for v in tw["axis_point_mm"]], "angle_deg": float(tw["angle_deg"])}
                    good = len(tw["axis"]) == 3 and len(tw["axis_point_mm"]) == 3 and np.isfinite([*tw["axis"], *tw["axis_point_mm"], tw["angle_deg"]]).all() and np.linalg.norm(tw["axis"]) > 1e-9 and 0 < abs(tw["angle_deg"]) <= 360
                except (KeyError, TypeError, ValueError):
                    good = False
                if not good:
                    raise Refused("Obrót potrzebuje pól axis, axis_point_mm i angle_deg.", "A turn needs axis, axis_point_mm and angle_deg.", "bad_request")
            motion = _read_motion(st["motion"], d, tw) if st.get("motion") else None
            plan.append({"moving": moving, "fixed": fixed, "direction": motion["direction"] if motion else (d / np.linalg.norm(d)).tolist(), "twist": tw, **({"motion": motion} if motion else {})})
            joined = whole_group | target
            for i in joined:
                group[i] = joined
    clearance = float(max(0.0, min(2.0, clearance_mm)))
    report = _check.check_split(man, solids, bed_mm, clearance, plan, names=list(names) if names else None)
    if plan is not None and (not plan or len(plan[-1]["moving"]) + len(plan[-1]["fixed"]) != len(parts)):
        report["problems"].append(_check.say("Kroki składania nie łączą wszystkich części w całość.", "The steps of assembly do not join all parts into one.", "plan_incomplete"))
        report["ok"] = False
    rows = []
    for k, pr in enumerate(report["pairs"], start=1):
        told = next((q for q in seams or [] if isinstance(q, dict) and sorted(who_is(x) for x in q.get("parts") or []) == pr["parts"]), {})
        joint, why = str(told.get("joint") or "").strip()[:80], str(told.get("why") or "").strip()[:300]
        rows.append({"seam": k, "parts": pr["parts"], "style": "external", "name": {"pl": joint or "szew spoza programu", "en": joint or "seam made outside"}, "why": {"pl": why, "en": why}, "holds_when_pulled": None,
                     "glue": None, "gap_mm": pr["gap_median_mm"], "thinnest_wall_mm": pr.get("thinnest_wall_mm"), "substituted": False})
    out = {"parts": solids, "seams": [], "seam_rows": rows, "steps": report["assembly"], "check": report, "cuts": [], "pins": 0, "entangled": [], "marks": [{"label": str(i), "engraved": None} for i in range(1, len(parts) + 1)], "names": [str(n)[:60] for n in names] if names else None}
    res = _deliver_sites(out, whole, Path(output_dir), project_name, bed_mm, "external", [], clearance, float(nozzle_mm), "bed_overflow", False, False, None)
    res.update({"made_by": made_by[:80], "problems": report["problems"], "remarks": report["remarks"], "ok": report["ok"]})
    return res


def _deliver_sites(out: Dict[str, Any], mesh: trimesh.Trimesh, output_dir: Path, project_name: str, bed_mm: Sequence[float], mode: str, styles: Sequence[str], clearance: Optional[float], nozzle: float,
                   trigger: str, stressed: bool, custom: bool, field: Optional[Dict[str, Any]], bone: Optional[BoneJob] = None) -> Dict[str, Any]:
    """Files, manifest and the report of a place-by-place split."""
    safe = _safe_name(project_name)
    target = output_dir / "split_parts"
    folder = output_dir / f".split_parts.{uuid.uuid4().hex[:8]}"          # the old set stays whole until the new one is complete
    folder.mkdir(parents=True)
    try:
        report = _write_sites(out, mesh, output_dir, folder, project_name, safe, bed_mm, mode, styles, clearance, nozzle, trigger, stressed, custom, field, bone)
        old = output_dir / f"{folder.name}.old"
        if target.exists():
            target.rename(old)
        try:
            folder.rename(target)
        except OSError:
            if old.exists():
                old.rename(target)
            raise
        try:
            publish(report.pop("_packed"))                                # the package last: it never describes parts that are not there
        except OSError:
            target.rename(folder)
            if old.exists():
                old.rename(target)
            raise
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if report["assembly_manifest"] is not None:
        report["assembly_manifest_path"] = str(target / _il.MANIFEST_FILENAME)
    return report


def _neck_notice(necks: Sequence[Dict[str, Any]], nozzle: float) -> Dict[str, str]:
    """A branch thinner beside the joint than at the joint: a root of the test plate broke right there (5.8 mm, solid petals on one side, an empty core on the other)."""
    mm = lambda v: f"{v:.1f}"      # noqa: E731
    n0 = necks[0]
    if len(necks) == 1:
        pl, en = f"część {n0['part']} przy szwie {n0['seam']} ma tylko {mm(n0['diameter_mm'])} mm średnicy", f"part {n0['part']} at seam {n0['seam']} is only {mm(n0['diameter_mm'])} mm across"
        fat_pl = fat_en = f"{mm(n0['wanted_mm'])} mm"
    else:
        shown, more = necks[:6], len(necks) - 6
        pl = "średnica w mm, w nawiasie zalecana: " + ", ".join(f"część {n['part']} przy szwie {n['seam']} {mm(n['diameter_mm'])} ({mm(n['wanted_mm'])})" for n in shown) + (f" i jeszcze {more}" if more > 0 else "")
        en = "diameter in mm, the advised one in brackets: " + ", ".join(f"part {n['part']} at seam {n['seam']} {mm(n['diameter_mm'])} ({mm(n['wanted_mm'])})" for n in shown) + (f" and {more} more" if more > 0 else "")
        fat_pl, fat_en = "średnicy podanej w nawiasie", "the diameter in brackets"
    walls = max(n["walls"] for n in necks)
    noun = "obrysy" if walls % 10 in (2, 3, 4) and walls % 100 not in (12, 13, 14) else "obrysów"
    size = f"{nozzle:g}"
    return {"code": "narrow_neck",
            "pl": re.sub(r"(\d)\.(\d)", r"\1,\2", f"Cienka szyjka obok łączenia: {pl}. To miejsce może być słabsze niż samo łączenie i pęknąć od nacisku z boku albo przy skręcaniu podczas składania. Najpierw pogrub je w modelu do ok. {fat_pl}. Dopiero gdy ma zostać cienkie: co najmniej {walls} {noun} przy dyszy {size} mm albo pełne wypełnienie w tym miejscu, żeby w środku nie było pusto. Program niczego sam nie pogrubił."),
            "en": f"A thin neck beside a joint: {en}. This place may be weaker than the joint itself and break when pushed sideways or twisted during assembly. First thicken it in the model to about {fat_en}. Only if it has to stay thin: at least {walls} outlines with a {size} mm nozzle or solid infill there, so that the middle is not empty. The program has not thickened anything by itself."}


def _edge_notice(edges: Sequence[Tuple[Dict[str, Any], Dict[str, Any]]]) -> Dict[str, str]:
    """A joint that stayed although its walls came out thin: nothing smaller fitted and another joint was not allowed."""
    def one(r: Dict[str, Any], e: Dict[str, Any], pl: bool) -> str:
        wall = f", {e['wall_mm']:.1f} mm" if e.get("wall_mm") is not None else ""
        where = " / ".join(f"{v:.0f}" for v in r["center_mm"])
        text = f"szew {r['seam']} ({r['name']['pl']}, części {r['parts'][0]} i {r['parts'][1]}, przy X / Y / Z = {where} mm{wall.replace('.', ',')})" if pl else f"seam {r['seam']} ({r['name']['en']}, parts {r['parts'][0]} and {r['parts'][1]}, at X / Y / Z = {where} mm{wall})"
        return text

    more = len(edges) - 6
    pl = "; ".join(one(r, e, True) for r, e in edges[:6]) + (f" i jeszcze {more}" if more > 0 else "")
    en = "; ".join(one(r, e, False) for r, e in edges[:6]) + (f" and {more} more" if more > 0 else "")
    return {"code": "thin_joint_wall",
            "pl": f"Cienka ścianka przy wybranym łączeniu: {pl}. Może się nie wydrukować albo pęknąć. Mniejsze takie łączenie się tam nie zmieściło, a na inne nie ma zgody. Pozwól programowi dać tam łączenie na klej, przesuń cięcie albo pogrub model w tym miejscu.",
            "en": f"A thin wall at the joint you chose: {en}. It may not print or may break. No smaller joint of this kind fitted there and another one was not allowed. Let the program use a glued joint there, move the cut or thicken the model in this place."}


def _gaps_of(seams: Sequence[Dict[str, Any]], asked: Optional[float]) -> Dict[str, Any]:
    """Gaps of a finished split: {"least_mm", "most_mm", "chosen_by", "text"}. `chosen_by`: "you" for one asked for, "program" when each joint took its own."""
    plain = {s["style"] for s in seams} <= {*_sites.sp.GROWN, "bio_wave_2d", "flat"}
    clicks = sum(1 for s in seams if (s.get("grown") or {}).get("clicks"))      # a wedge has no gap to choose: it closes until it jams
    if clicks:
        rest = [s for s in seams if not (s.get("grown") or {}).get("clicks")]
        if not rest:
            return {"least_mm": seams[0]["gap_mm"], "most_mm": seams[0]["gap_mm"], "chosen_by": "program", "text": {"pl": "klin dosiada sam, luzu się nie ustawia", "en": "the wedge seats by itself, there is no gap to set"}, "from_test_print": False}
        out = _gaps_of(rest, asked)
        return {**out, "text": {"pl": out["text"]["pl"] + "; klin w kielichu dosiada sam", "en": out["text"]["en"] + "; the wedge of a calyx seats by itself"}}
    own = sum(1 for s in seams if s.get("own_gap"))                       # places where somebody gave a gap of their own
    grown = sorted({s["gap_mm"] for s in seams if s["style"] in _sites.sp.GROWN})
    other = sorted({s["gap_mm"] for s in seams if s["style"] not in _sites.sp.GROWN})
    every = sorted({*grown, *other}) or [_sites.GAP_FIELD if asked is None else asked]
    span = lambda q: f"{q[0]:.2f}" if q[0] == q[-1] else f"{q[0]:.2f}–{q[-1]:.2f}"      # noqa: E731
    if asked is None and grown and other and grown != other:
        en, pl = f"{span(grown)} mm in petals and shell sutures, {span(other)} mm in {'waves and plain cuts' if plain else 'the other joints'}", f"{span(grown)} mm w płatkach i szwach pancerza, {span(other)} mm w {'falach i płaskich cięciach' if plain else 'pozostałych łączeniach'}"
    else:
        en = pl = f"{span(every)} mm"
    # The number of the program comes from one test print; the reader has to know which.
    printed = asked is None and any(s["style"] in _sites.sp.GROWN and s["gap_mm"] == _sites.GAP_GROWN and not s.get("own_gap") for s in seams)
    return {"least_mm": every[0], "most_mm": every[-1], "chosen_by": "you" if asked is not None or (own and own == len(seams)) else "mixed" if own else "program", "text": {"pl": pl.replace(".", ","), "en": en}, "from_test_print": printed}


def _write_sites(out: Dict[str, Any], mesh: trimesh.Trimesh, output_dir: Path, folder: Path, project_name: str, safe: str, bed_mm: Sequence[float], mode: str, styles: Sequence[str], clearance: Optional[float], nozzle: float,
                 trigger: str, stressed: bool, custom: bool, field: Optional[Dict[str, Any]], bone: Optional[BoneJob] = None) -> Dict[str, Any]:
    parts, seams, steps, check = out["parts"], out["seams"], out["steps"], out["check"]
    report_progress("Zapisuję pliki części i instrukcję składania…", "Writing the files of the parts and the assembly guide…")
    gaps = _gaps_of(seams, clearance)
    clearance = gaps["least_mm"]
    warnings: List[str] = []
    thin = [p for p in check["remarks"] if p["code"] == "thin_wall"]
    notices: List[Dict[str, str]] = [{k: p[k] for k in ("pl", "en", "code")} for p in check["problems"] + [r for r in check["remarks"] if r["code"] != "thin_wall"]]
    if thin:
        least = min(p["wall_mm"] for p in thin)
        between = ", ".join("–".join(map(str, p["parts"])) for p in thin)
        own_place = mode == "external" or custom or any("point_mm" in c for c in out["cuts"])      # the cuts were given: the program did not look for other places
        end = ("Możesz przesunąć tam cięcie.", "You can move the cut there.") if own_place else ("Program szukał lepszego miejsca i nie znalazł.", "The program looked for a better place and did not find one.")
        notices.append({"code": "thin_wall", "pl": f"Cienkie brzegi przy szwach między częściami {between}: miejscami {least:.1f} mm. Drukarka może ich nie wydrukować. ".replace(f"{least:.1f}", f"{least:.1f}".replace(".", ",")) + end[0],
                        "en": f"Thin edges at the seams between parts {between}: {least:.1f} mm in places. The printer may skip them. " + end[1]})
    meta: List[Dict[str, Any]] = []
    files: List[Path] = []
    fresh = uuid.uuid4().hex[:8]                                          # same file names, new shapes: the browser must not show the old ones
    for i, pm in enumerate(parts, start=1):
        tm = manifold_to_trimesh(pm)
        path = folder / f"{safe}_part_{i:02d}.stl"
        tm.export(str(path))
        files.append(path)
        row = check["parts"][i - 1]
        meta.append({
            "index": i, "name": out["names"][i - 1] if out.get("names") else f"Część {i}", "filename": path.name, "url": f"/outputs/split_parts/{path.name}?v={fresh}", "extents_mm": [round(float(v), 1) for v in tm.extents],
            "center_mm": [round(float(v), 2) for v in tm.bounds.mean(0)], "bounds": [[round(float(x), 2) for x in b] for b in tm.bounds], "volume_cm3": round(abs(float(tm.volume)) / 1000.0, 2),
            "faces": int(len(tm.faces)), "is_watertight": bool(tm.is_watertight), "color_hex": _PART_COLORS[(i - 1) % len(_PART_COLORS)],
            "lay_flat_info": {"lay_flat_applied": False, "bed_face_area_mm2": 0.0, "tilt_corrected_deg": 0.0},
            "fits_bed": row["fits_bed"], "print_position": row["print_position"], "number": out["marks"][i - 1], **({"own_name": True} if out.get("names") else {}),
        })
    holes = [_dowels.measure(parts, s.get("holes") or []) for s in seams]      # read from the finished parts
    dowels = [h for group in holes for h in group]
    _dowels.note_parts(meta, dowels)
    seam_rows: List[Dict[str, Any]] = list(out.get("seam_rows") or [])
    for k, s in enumerate(seams, start=1):
        joint = _sites.JOINTS[s["style"]]
        first_choice = s["tried"] if mode != "auto" or s.get("swapped") or (s["tried"] and s["tried"][0][0] != s["style"]) else []
        seam_rows.append({
            "seam": k, "parts": s["parts"], "pairs": s["pairs"], "style": s["style"], "name": _sites.seam_name(s["style"], s["site"]), "place": s["kind"], "size_mm": s["size_mm"], "load": s["load"],
            "why": _sites.why(s["style"], s["site"], first_choice[:1], int(s.get("pins") or 0)), "holds_when_pulled": bool(joint["holds"]) and not s.get("crossed"), "glue": "drop" if (s.get("grown") or {}).get("clicks") and not s.get("crossed") else "full", "crossed_by_later_cut": bool(s.get("crossed")),
            "center_mm": [round(float(v), 2) for v in s["center_mm"]], "normal": [round(float(v), 4) for v in s["normal"]], "pins": int(s.get("pins") or 0), "clearance_mm": s["gap_mm"], "look": "hidden" if s.get("hidden") else "visible", **({"visible_because": s["shows"]} if s.get("shows") else {}), "lean_deg": s["lean_deg"], "relief_slope_deg": s["slope_deg"],
            **({"dowels": _dowels.needed(holes[k - 1])} if holes[k - 1] else {}), "substituted": bool(s["swapped"] if "swapped" in s else mode != "auto" and s["style"] not in styles), **({"lock": s["lock"]} if s.get("lock") else {}), **({"grown": s["grown"]} if s.get("grown") else {}), **({"dots": s["dots"]} if s.get("dots") else {}),
        })
    for r, s in zip(seam_rows[len(seam_rows) - len(seams):], seams):
        because = _sites.why_no_click(styles, s["site"])
        if because is not None:
            r["grown"] = {**(r.get("grown") or {}), "clicks": False, "clicks_not_because": because, "clicks_if": _sites.sp.click_help(next(q for q in styles if q in _sites.sp.wc.CLICKS), s["site"])}
    for r in seam_rows:
        if r.get("crossed_by_later_cut"):
            r["why"] = {"pl": r["why"]["pl"] + " Późniejsze cięcie przechodzi przez to łączenie, więc sklej całą powierzchnię.", "en": r["why"]["en"] + " A later cut runs through this joint, so glue the whole face."}
    swapped = [r["seam"] for r in seam_rows if r["substituted"]]
    if out.get("added_mm3"):
        cm3 = out["added_mm3"] / 1000.0
        if not out.get("swell_asked", True):
            notices.append({"code": "sepals", "pl": f"Działki Kielicha leżą na gałęziach i dodały {cm3:.1f} cm³ materiału. Gładki kielich niczego nie dodaje.".replace(f"{cm3:.1f}", f"{cm3:.1f}".replace(".", ",")), "en": f"The sepals of the Calyx lie on the branches and added {cm3:.1f} cm³ of material. The smooth calyx adds nothing."})
        else:
            notices.append({"code": "swollen", "pl": f"Zgrubienie przy szwach dodało {cm3:.1f} cm³ materiału, na Twoje życzenie.".replace(f"{cm3:.1f}", f"{cm3:.1f}".replace(".", ",")), "en": f"The swelling round the seams added {cm3:.1f} cm³ of material, as you asked."})
    for k, c in enumerate(out["cuts"], start=1):
        if c.get("moved_mm"):
            to = ", ".join(f"{v:.0f}" for v in c["moved_to_mm"])
            notices.append({"code": "place_moved", "pl": f"Cięcie {k}: łączenie stoi {c['moved_mm']:.0f} mm dalej na tej samej gałęzi, w punkcie ({to}) mm, bo we wskazanym miejscu by nie zaskoczyło: {c['moved_because']['pl']}.",
                            "en": f"Cut {k}: the joint stands {c['moved_mm']:.0f} mm further along the same branch, at ({to}) mm, because at the place you pointed at it would not click: {c['moved_because']['en']}."})
    hard = [(k, s["grown"]["soft"]) for k, s in enumerate(seams, start=1) if (s.get("grown") or {}).get("soft") and not s["grown"]["soft"]["ok"]]
    if hard:
        worst = seam_softness.say({k: v for _k, q in hard for k, v in (q.get("short") or {}).items()})
        who = ", ".join(str(k) for k, _s in hard)
        notices.append({"code": "seam_hard", "pl": f"Łączenia {who} wyszły gorzej niż okrągły Kielich, choć program poprawiał je dalej: {worst['pl']}. Grubszy albo okrąglejszy przekrój w tym miejscu pomoże.",
                        "en": f"Joints {who} came out worse than the round Calyx, though the program kept correcting them: {worst['en']}. A thicker or rounder section there will help."})
    if out.get("instead"):
        notices.append({"code": "other_layout", **out["instead"]})
    if out.get("not_upright"):
        notices.append({"code": "clicks_need_shape", "pl": "Łączenia klikają, ale nie każdą część da się wydrukować łączeniem do góry. " + out["not_upright"]["pl"], "en": "The joints click, but not every part can be printed with its joint to the top. " + out["not_upright"]["en"]})
    if out.get("not_by_branches"):
        notices.append({"code": "clicks_need_shape", "pl": "Nie wszystkie łączenia są na klik. " + out["not_by_branches"]["pl"], "en": "Not every joint clicks. " + out["not_by_branches"]["en"]})
    if swapped:
        notices.append({"code": "substituted", "pl": f"Wybrane łączenie nie pasuje przy szwach: {', '.join(map(str, swapped))}. Za Twoją zgodą jest tam łączenie na klej dobrane przez program.",
                        "en": f"The chosen joint does not fit at seams: {', '.join(map(str, swapped))}. With your consent they have a glued joint picked by the program."})
    shown = [(r["seam"], r["visible_because"]) for r in seam_rows if r.get("visible_because")]
    if shown:
        why_not: Dict[str, List[int]] = {}
        for k, w in shown:
            why_not.setdefault(w["pl"], []).append(k)
        en_of = {w["pl"]: w["en"] for _k, w in shown}
        few = lambda n: "szwy" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "szwów"      # noqa: E731
        one = lambda ks, a, b: f"{a if len(ks) == 1 else b} {', '.join(map(str, ks))}" if len(ks) <= 6 else f"{len(ks)} {few(len(ks)) if a == 'szew' else b}"      # noqa: E731
        notices.append({"code": "seam_stays_visible", "pl": "Nie każdy szew da się schować. Widoczne zostają: " + "; ".join(f"{one(ks, 'szew', 'szwy')} ({w})" for w, ks in why_not.items()) + ".",
                        "en": "Not every seam can be hidden. These stay visible: " + "; ".join(f"{one(ks, 'seam', 'seams')} ({en_of[w]})" for w, ks in why_not.items()) + "."})
    known = {frozenset(p["parts"]) for p in thin}
    edges = [(r, s["site"]["thin_edge"]) for r, s in zip(seam_rows, seams) if s["site"].get("thin_edge") and s["style"] != "flat" and not any(frozenset(q) in known for q in r["pairs"])]
    if edges:
        notices.append(_edge_notice(edges))
    if out.get("necks"):
        notices.append(_neck_notice(out["necks"], nozzle))
    bare = [i + 1 for i, m in enumerate(out["marks"]) if m["engraved"] is False]
    if bare and len(parts) > 1:
        notices.append({"code": "no_number", "pl": f"Numer nie zmieścił się na częściach: {', '.join(map(str, bare))}. Rozpoznasz je po nazwie pliku.", "en": f"There was no room for a number on parts: {', '.join(map(str, bare))}. Tell them by the file name."})
    if out["entangled"]:
        notices.append({"code": "locked_in_model", "pl": "W modelu są osobne bryły zamknięte jedna w drugiej; po wydruku nie da się ich włożyć: " + "; ".join(", ".join(map(str, g)) for g in out["entangled"]) + ".",
                        "en": "The model has separate bodies locked inside one another; once printed they cannot be put in: " + "; ".join(", ".join(map(str, g)) for g in out["entangled"]) + "."})
    plan_rows = []
    for st in check["assembly"]:
        mv, fx = set(st["moving"]), set(st["fixed"])
        joined = [(r, p) for r in seam_rows for p in r.get("pairs") or [r["parts"]] if (p[0] in mv and p[1] in fx) or (p[1] in mv and p[0] in fx)]
        link = [r for k, r in enumerate(seam_rows) if any(q is r for q, _p in joined)]
        onto = sorted({i for _r, p in joined for i in p} & fx) or st["fixed"]
        plan_rows.append({**st, "seams": [r["seam"] for r in link], "text": _step_text(st, onto, not any(r["holds_when_pulled"] for r in link) if link and link[0]["glue"] else None, out.get("names"), bool(link) and all(r["glue"] == "drop" for r in link), max((int(r.get("dots") or 0) for r in link), default=0))})
    _dowels.tell_steps(plan_rows, dowels)
    manifest: Optional[Dict[str, Any]] = None
    manifest_path: Optional[Path] = None
    verification = {"ok": bool(check["ok"]), "codes": sorted({p["code"] for p in check["problems"]}), "problems": check["problems"], "remarks": check["remarks"], "insertion_ok": all(s["ok"] for s in check["assembly"]) and not any(p["code"] in ("cannot_assemble", "plan_incomplete") for p in check["problems"]),
                    "all_watertight": all(m["is_watertight"] for m in meta), "max_pose_overlap_mm3": check["max_overlap_mm3"], "gap_median_mm": check["gap_median_mm"], "volume": check["volume"], "pairs": check["pairs"]}
    if len(parts) > 1:
        kinds = {m["index"]: "+".join(sorted({r["style"] for r in seam_rows if any(m["index"] in p for p in r.get("pairs") or [r["parts"]])})) or None for m in meta}
        manifest = _manifest_from_plan(plan_rows, meta, safe, styles[0] if mode == "manual" else mode, trigger, "direct_print", clearance, nozzle, field, {
            "instruction": "assembly_plan", "split_mode": mode, "chosen_styles": list(styles), "bed_mm": [float(b) for b in bed_mm], "seams": seam_rows, "assembly_plan": plan_rows, "locked_in_model": out["entangled"], "verification": verification,
            "print_positions": {str(m["index"]): m["print_position"] for m in meta}, "numbers": {str(m["index"]): m["number"] for m in meta}, **({"dowels": _dowels.needed(dowels)} if dowels else {})}, kinds)
        for m, row in zip(meta, sorted(manifest["parts"], key=lambda q: q["part_id"])):
            m["role"], m["assembly_step"] = row["role"], row["assembly_step"]
    notices += _stand_notices(out.get("layout"))                           # before the guide is written: it has to say so too
    zip_path = output_dir / "latest_split_parts.zip"
    shown: Dict[str, Any] = {}
    if manifest is not None or bone:
        shown, packed = _finish(parts, meta, manifest, plan_rows, seam_rows, notices, project_name, bed_mm, gaps, files, (zip_path, output_dir / f"{safe}_split_parts.zip"), out["entangled"], layout=out.get("layout"), bone=bone, nozzle=nozzle)
        notices += (shown.get("bone_core") or {}).pop("notices", [])
        manifest_path = _il.write_assembly_manifest(manifest, folder) if manifest is not None else None
    else:
        packed = write_package((zip_path, output_dir / f"{safe}_split_parts.zip"), files, {}, None, "")
    warnings += [n["pl"] for n in notices]
    used: Dict[str, int] = {}
    for r in seam_rows:
        used[r["style"]] = used.get(r["style"], 0) + 1
    return {
        "split_mode": mode, "split_trigger": trigger, "joinery_target": "direct_print", "assembly_manifest": manifest, "assembly_manifest_path": str(manifest_path) if manifest_path else None,
        "assembly_verification": verification, "seams": seam_rows, "assembly_plan": plan_rows, "styles_used": used, "notices": notices,
        "fit_analysis": analyze_bed_fit(mesh, bed_mm=tuple(bed_mm)), "parts_count": len(parts), "dowel_pins_added": bool(out["pins"]), "dowel_pins_count": int(out["pins"]), **({"dowels": _dowels.needed(dowels)} if dowels else {}),      # type: ignore[arg-type]
        "split_style": styles[0] if mode == "manual" else mode, "seam_clearance_mm": clearance if gaps["least_mm"] == gaps["most_mm"] else None, "seam_gaps": gaps, "thin_necks": out.get("necks") or [], "bevelled_parts": out.get("bevelled") or [], "stress_guided_used": stressed and not custom, "custom_cut_applied": custom,
        "cut_diagnostics": [{"axis": c["axis"], "nominal_mm": c["at_mm"], "chosen_mm": c["at_mm"], "shift_mm": 0.0, "stress_guided_applied": stressed and not custom, **{k: v for k, v in c.items() if k not in ("axis", "at_mm")}} for c in out["cuts"]],
        "warnings": warnings, "zip_path": str(zip_path), "zip_url": "/outputs/latest_split_parts.zip", "parts": meta, **shown, "_packed": packed,
    }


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
    seam_clearance_mm: Optional[float] = None,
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
    split_mode: Optional[str] = None,
    mix_styles: Optional[Sequence[str]] = None,
    allow_substitute: bool = False,
    skeleton_nodes: Optional[Sequence[Sequence[float]]] = None,
    allow_deviations: bool = False,
    swell_seams: bool = False,
    cut_places: Optional[Sequence[Any]] = None,
    seam_look: str = "visible",
    bone: Optional[BoneJob] = None,
) -> Dict[str, Any]:
    """Split a watertight mesh into bed-compatible (or custom-cut) interlocking STL parts + ZIP bundle.

    D8 (opt-in, see `biotopo.print3d.interlocking`): `split_trigger="intentional_modular"` splits even when
    the model fits the bed (`target_modules` or `grid_divisions`); `split_style` in `voussoir_wedge`,
    `osteomorphic_tia`, `condyle_tendon`, `tapered_dovetail`, `branch_bayonet`; `joinery_target`;
    `field_data` (dict or `.biotop.field.npz`); `skeleton` (branch polylines for `branch_bayonet`: one cut
    across the local axis of every branch instead of a global X/Y/Z guillotine).
    A D8 style or `intentional_modular` adds `assembly_manifest` to the result and `assembly_manifest.json` to
    the ZIP; `field_data` alone only replaces the RGB PLY in stress-guided cut placement (legacy result keys).

    1.6: `split_mode` = "auto" | "manual" | "mix" cuts and joins every branch on its own (`site_split`). "manual" takes
    `split_style`, "mix" takes `mix_styles`; `allow_substitute` lets the program use a wave with glue where the chosen
    joint does not fit (without it the answer is a refusal with a proposal). `skeleton_nodes`: forks to keep away from.
    `cut_places`: cuts across single branches, [{point_mm, joint, clearance_mm, slide_direction}], instead of cuts of the program.
    `seam_clearance_mm`: one gap for every seam. Without it each joint takes its own: 0.10 mm where petals or lobes grow from the form, 0.20 mm in waves, plain cuts
    and the older one-style split (`site_split.default_gap`).
    `seam_look`: "visible" (petals show on the skin) or "hidden": petals of buds, lianas and calyxes stay inside and one calm line shows; seams that cannot be hidden say why.
    `bone`: parts to print get a spongy middle (`bone_parts.BoneJob`), dense where the forces are; the STL files then lie as on the plate and `in_place_url` holds the solid shape for the screen.
    `swell_seams`: branches a little thicker round the seams; the added volume is given in `notices`.
    Without `split_mode` the older one-style-for-the-whole-model split runs. A self-locking style is then refused when a
    part would not fit the bed, more than 5% of material would be added or the parts could not be put together;
    `allow_deviations=True` returns such parts anyway, with every deviation named in `warnings`.
    """
    if split_mode is None and str(split_style or "").strip().lower() == "locking_suture":
        split_mode = "manual"                                             # this joint exists only place by place
    if cut_places and split_mode is None:
        split_mode = "auto"
    if split_mode is None and seam_look == "hidden":
        raise _sites.SplitRefused("Schowany szew działa w trybach Auto, Wybieram sam i Mix, a nie przy jednym stylu na całą bryłę.", "A hidden seam works in the Auto, I choose and Mix modes, not with one style for the whole body.", "bad_request")
    if split_mode is not None:
        return _split_place_by_place(
            mesh, Path(output_dir), project_name, bed_mm, str(split_mode).strip().lower(), split_style, mix_styles, allow_substitute, add_dowel_pins, pin_radius_mm, pin_depth_mm, max_parts,
            seam_clearance_mm, stress_guided, stress_mesh_path, vertex_stress, custom_cut_axis, custom_cut_offset_mm, custom_cut_points, split_trigger, target_modules, grid_divisions, field_data,
            nozzle_mm, engrave_part_numbers, skeleton_nodes, swell_seams, cut_places, seam_look, bone,
        )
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
    clearance = round(float(max(0.0, min(0.6, _sites.GAP_FIELD if seam_clearance_mm is None else seam_clearance_mm))), 2)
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
    pin_holes: List[_dowels.Hole] = []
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
    troubles: List[Dict[str, str]] = []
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
                pin_holes += [(_middle(q), n) for q in pins]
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
            holes_out=pin_holes,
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
        plan = _one_style_chain(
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
            flank_fit_mm=max(clearance, 0.04),
        )
        final_manifolds = plan["manifolds"]
        module_rows = plan["modules"]
        d8_extra = plan.get("extra", {})
        cut_diagnostics.extend(plan.get("cut_diagnostics", []))
        # The FEM field steered at least one seam normal (e3): that is stress guidance as well.
        stress_guided_used = any(bool(d.get("stress_guided_applied")) for d in plan.get("cut_diagnostics", []))
        troubles.extend(_chain_troubles(man, final_manifolds, d8_style, d8_extra, bed_mm, trigger, warnings_out))

    elif fit_info["fits_on_bed"] and not force_split:
        if branches is not None:
            warnings_out.append(
                "skeleton podano, ale model mieści się na stole, a split_trigger='bed_overflow' tnie tylko za duże "
                "modele — nie cięto gałęzi; użyj split_trigger='intentional_modular'."
            )
        rot_xyz = fit_info.get("recommended_rotation_xyz_deg")
        rot_deg = float(fit_info.get("recommended_rotation_z_deg", 0.0))
        if bone:
            pass                                                           # the plate turns the part; here it stays in the axes of the calculated stresses
        elif isinstance(rot_xyz, (list, tuple)) and len(rot_xyz) == 3 and any(abs(float(v)) > 1e-3 for v in rot_xyz):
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
                    holes_out=pin_holes,
                )
                next_pieces.extend(slabs)
                actual_pins_added += n_pins
                if n_pins > 0 and axis_idx not in pin_axes:
                    pin_axes.append(axis_idx)
            pieces = next_pieces

        final_manifolds = _decompose_and_filter_slivers(pieces, man)

    parts_meta: List[Dict[str, Any]] = []
    exported_files: List[Path] = []
    fresh = uuid.uuid4().hex[:8]

    for idx, pm in enumerate(final_manifolds, start=1):
        check_cancelled()
        tm = manifold_to_trimesh(pm)
        if has_custom_cut and auto_lay_flat:
            tm.export(str(split_dir / f"in_place_{idx:02d}.stl"))      # the file to print lies flat; the screen needs the part where it belongs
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
                **({"in_place_url": f"/outputs/split_parts/in_place_{idx:02d}.stl?v={fresh}"} if lay_info["lay_flat_applied"] else {}),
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
        try:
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
        except ValueError as exc:                                      # a joint out of the range the contract allows: say it as a refusal
            if d8_style is None:
                raise
            raise _refuse_chain(d8_style, [{"code": "joint_does_not_fit", "pl": "wymiary zamka wychodzą poza dozwolony zakres", "en": "the size of the lock is out of the allowed range"}]) from exc
        if verify_assembly:
            verification = _il.verify_interlocking_assembly(
                final_manifolds, manifest, clearance_mm=clearance, nozzle_mm=float(nozzle_mm)
            )
            manifest["verification"] = verification
            if d8_style is not None and len(final_manifolds) > 1 and not (verification["insertion_ok"] and verification["pose_overlap_ok"]):
                stuck = [str(r["part_id"]) for r in verification["parts"] if r["status"] != "clear"]
                troubles.append({"code": "blocked", "pl": f"części nie da się złożyć bez kolizji (zahacza część {', '.join(stuck)})", "en": f"the parts cannot be put together without a collision (part {', '.join(stuck)} catches)"})
        for t in troubles if allow_deviations else ():
            warnings_out.append(f"Uwaga: {t['pl']}. / Note: {t['en']}.")
        if troubles and not allow_deviations:
            for fp in exported_files:
                fp.unlink(missing_ok=True)
            raise _refuse_chain(d8_style or norm_style, troubles)
        manifest_path = _il.write_assembly_manifest(manifest, split_dir)
    elif len(final_manifolds) > 1 and not has_custom_points:
        manifest = _plain_manifest(final_manifolds, parts_meta, safe_proj, norm_style, trigger, clearance, float(nozzle_mm), bed_mm, warnings_out)
        manifest_path = _il.write_assembly_manifest(manifest, split_dir)

    dowels = _dowels.measure(final_manifolds, pin_holes)
    _dowels.note_parts(parts_meta, dowels)
    if manifest is not None and dowels:
        manifest["dowels"] = _dowels.needed(dowels)
    latest_zip = output_dir / "latest_split_parts.zip"
    zips = (latest_zip, output_dir / f"{safe_proj}_split_parts.zip")
    shown: Dict[str, Any] = {}
    steps: List[Dict[str, Any]] = []
    if len(final_manifolds) > 1 or bone:
        steps = list(manifest.get("assembly_plan") or []) if manifest is not None else []
        if not steps and d8_active and manifest is not None:
            steps = steps_from_parts(manifest, verification, lambda st: _step_text(st, st["fixed"], None))
            manifest["assembly_plan"] = steps
        _dowels.tell_steps(steps, dowels)
        shown, packed = _finish(final_manifolds, parts_meta, manifest, steps, [], [], project_name, bed_mm, clearance if len(final_manifolds) > 1 else None, exported_files, zips, stl_flat=any("in_place_url" in p for p in parts_meta), bone=bone, nozzle=float(nozzle_mm))
        if manifest is not None:
            manifest_path = _il.write_assembly_manifest(manifest, split_dir)
    else:
        packed = write_package(zips, exported_files, {}, manifest, _il.MANIFEST_FILENAME)
    publish(packed)
    if bone:
        shown["notices"] = shown["bone_core"].pop("notices")
        warnings_out += [n["pl"] for n in shown["notices"]]

    d8_result: Dict[str, Any] = {}
    if d8_active:
        d8_result = {
            "split_trigger": trigger,
            "joinery_target": joinery,
            "assembly_manifest": manifest,
            "assembly_manifest_path": str(manifest_path) if manifest_path is not None else None,
            "assembly_verification": verification,
            **({"assembly_plan": steps} if steps else {}),
        }
    elif manifest is not None:
        d8_result = {"assembly_manifest": manifest, "assembly_plan": manifest["assembly_plan"], "assembly_verification": manifest["verification"]}

    return {
        **d8_result,
        **shown,
        "fit_analysis": fit_info,
        "parts_count": len(parts_meta),
        "dowel_pins_added": bool(actual_pins_added > 0),
        "dowel_pins_count": int(actual_pins_added),
        **({"dowels": _dowels.needed(dowels)} if dowels else {}),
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


def hollow_whole(mesh: trimesh.Trimesh, output_dir: Path, project_name: str, bed_mm: Tuple[float, float, float], bone: BoneJob, nozzle_mm: float = 0.4) -> Dict[str, Any]:
    """A body in one piece with a spongy middle (`bone`): the package of a split that has one part. Refuses a body larger than the bed."""
    man = trimesh_to_manifold(mesh)
    if man is None:
        raise _sites.SplitRefused("Siatka modelu nie jest zamknięta, więc nie da się zrobić środka jak w kości. Napraw ją i spróbuj ponownie.", "The mesh of the model is not closed, so it cannot get a middle like in a bone. Repair it and try again.", "not_closed")
    if lay_out([man], bed_mm)["not_placed"]:
        raise _sites.SplitRefused("Model nie mieści się w całości na stole. Podziel go na części (split_for_bed), a środek jak w kości dostanie każda z nich.", "The model does not fit the bed in one piece. Divide it into parts (split_for_bed) and each of them will get a middle like in a bone.", "too_large")
    return split_mesh_for_bed(mesh, output_dir, project_name=project_name, bed_mm=bed_mm, nozzle_mm=nozzle_mm, stress_guided=False, bone=bone)

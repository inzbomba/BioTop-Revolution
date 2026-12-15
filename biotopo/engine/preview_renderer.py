"""Fast headless multi-view 3D software renderer (pure NumPy + PIL, zero OpenGL).

Generates 2x2 CAD inspection sheets (Izometria 3D, Przód XZ, Bok YZ, Góra XY)
for Stage 1 conceptual blueprints (FunctionalZone + OrganicStroke) and Stages 2-4
meshes so multimodal AI critics and humans can visually catch detached parts,
misaligned axes, holes, or silhouette defects.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple, Union

import numpy as np
import trimesh
from PIL import Image, ImageDraw, ImageFont

if TYPE_CHECKING:
    from biotopo.models import BionicSpec


_ROLE_COLORS: Dict[str, Tuple[int, int, int]] = {
    "anchor": (245, 166, 35),        # amber
    "ground_contact": (6, 182, 212), # cyan ground contact
    "load": (239, 68, 68),           # crimson red
    "keep_out": (56, 189, 248),      # cyan cutout
    "solid_body": (52, 211, 153),    # emerald green
    "room_cavity": (96, 165, 250),   # sky blue
    "opening": (167, 139, 250),      # purple
}


def _load_font(size: int = 13) -> ImageFont.ImageFont:
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _view_rotation_matrix(elev_deg: float, azim_deg: float) -> np.ndarray:
    """Build 3x3 rotation matrix mapping world (X, Y, Z-up) -> camera (u-right, v-up, depth-toward-cam)."""
    az = math.radians(azim_deg)
    el = math.radians(elev_deg)
    # Rotate around Z so camera looks along +Y when az=0 -> u=+X, forward=+Y, up=+Z
    cz, sz = math.cos(az), math.sin(az)
    rz = np.array(
        [
            [cz, sz, 0.0],
            [-sz, cz, 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float32,
    )
    # Tilt by elev: positive elev_deg looks down from +Z onto the model
    ce, se = math.cos(el), math.sin(el)
    rx = np.array(
        [
            [1.0, 0.0, 0.0],
            [0.0, ce, -se],
            [0.0, se, ce],
        ],
        dtype=np.float32,
    )
    # Reorder (right, depth, up) -> (u=right, v=up, depth)
    r = rx @ rz
    return np.vstack([r[0], r[2], -r[1]])


def _project_points(
    pts: np.ndarray,
    rot: np.ndarray,
    center: np.ndarray,
    scale: float,
    width: int,
    height: int,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    local = pts - center[None, :]
    cam = local @ rot.T
    u = (width * 0.5) + cam[:, 0] * scale
    v = (height * 0.5) - cam[:, 1] * scale
    return u, v, cam[:, 2]


def _draw_wireframe_box(
    draw: ImageDraw.ImageDraw,
    min_pt: np.ndarray,
    max_pt: np.ndarray,
    rot: np.ndarray,
    center: np.ndarray,
    scale: float,
    width: int,
    height: int,
    color: Tuple[int, int, int],
    line_width: int = 1,
) -> None:
    x0, y0, z0 = min_pt
    x1, y1, z1 = max_pt
    corners = np.array(
        [
            [x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
            [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1],
        ],
        dtype=np.float32,
    )
    u, v, _ = _project_points(corners, rot, center, scale, width, height)
    edges = (
        (0, 1), (1, 2), (2, 3), (3, 0),
        (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7),
    )
    for a, b in edges:
        draw.line((float(u[a]), float(v[a]), float(u[b]), float(v[b])), fill=color, width=line_width)


def _draw_axes_triad(
    draw: ImageDraw.ImageDraw,
    rot: np.ndarray,
    width: int,
    height: int,
    font: ImageFont.ImageFont,
) -> None:
    ox, oy = 34.0, float(height - 30)
    axis_len = 22.0
    axes = (
        ("X", np.array([1.0, 0.0, 0.0], dtype=np.float32), (248, 113, 113)),
        ("Y", np.array([0.0, 1.0, 0.0], dtype=np.float32), (74, 222, 128)),
        ("Z", np.array([0.0, 0.0, 1.0], dtype=np.float32), (96, 165, 250)),
    )
    for label, vec, col in axes:
        cam = rot @ vec
        ex = ox + float(cam[0]) * axis_len
        ey = oy - float(cam[1]) * axis_len
        draw.line((ox, oy, ex, ey), fill=col, width=2)
        draw.text((ex + 3, ey - 6), label, fill=col, font=font)


def _zone_wire_bounds(z: Any) -> Tuple[np.ndarray, np.ndarray]:
    cx, cy, cz = [float(c) for c in z.center]
    r = float(getattr(z, "radius", 6.0))
    hr = float(getattr(z, "hole_radius", 0.0))
    h = float(getattr(z, "height", 10.0))
    if z.shape in ("box", "ellipsoid", "dome"):
        hx = r
        hy = hr if hr > 0.2 else r
        hz = h * 0.5
        if z.shape == "dome":
            return np.array([cx - hx, cy - hy, cz - hz], dtype=np.float32), np.array([cx + hx, cy + hy, cz + hz], dtype=np.float32)
        return np.array([cx - hx, cy - hy, cz - hz], dtype=np.float32), np.array([cx + hx, cy + hy, cz + hz], dtype=np.float32)
    if z.shape == "sphere":
        return np.array([cx - r, cy - r, cz - r], dtype=np.float32), np.array([cx + r, cy + r, cz + r], dtype=np.float32)
    ax = getattr(z, "axis", "z")
    hx = h * 0.5 if ax == "x" else r
    hy = h * 0.5 if ax == "y" else r
    hz = h * 0.5 if ax == "z" else r
    return np.array([cx - hx, cy - hy, cz - hz], dtype=np.float32), np.array([cx + hx, cy + hy, cz + hz], dtype=np.float32)


def render_mesh_view(
    mesh: Optional[trimesh.Trimesh],
    elev_deg: float = 26.0,
    azim_deg: float = 38.0,
    width: int = 520,
    height: int = 400,
    zones: Optional[List[Any]] = None,
    strokes: Optional[List[Any]] = None,
    title: str = "",
    base_color: Tuple[int, int, int] = (115, 200, 228),
    bounds_mm: Optional[Tuple[float, float, float]] = None,
    cull_backfaces: bool = True,
    meta: Optional[Dict[str, Any]] = None,
    show_stress: bool = True,
    transparent_bg: bool = False,
    show_axes: bool = True,
    show_title: bool = True,
) -> Image.Image:
    """Render an orthographic shaded 3D view of a mesh onto a studio or transparent RGBA canvas."""
    img = (
        Image.new("RGBA", (width, height), (0, 0, 0, 0))
        if transparent_bg
        else Image.new("RGB", (width, height), (15, 21, 32))
    )
    draw = ImageDraw.Draw(img)
    font = _load_font(12)
    rot = _view_rotation_matrix(elev_deg, azim_deg)

    # Compute framing bounds from mesh and/or explicit bounds
    pts_for_bounds: List[np.ndarray] = []
    if mesh is not None and len(getattr(mesh, "vertices", [])) > 0:
        pts_for_bounds.append(mesh.bounds)
    if bounds_mm is not None:
        hx, hy, hz = [float(b) * 0.5 for b in bounds_mm]
        pts_for_bounds.append(np.array([[-hx, -hy, -hz], [hx, hy, hz]], dtype=np.float32))
    if not pts_for_bounds:
        if show_title:
            draw.text((14, 14), f"{title} (brak geometrii)" if title else "Brak geometrii", fill=(248, 113, 113), font=font)
            draw.text((14, 34), "Brak trojkatow siatki", fill=(248, 113, 113), font=font)
        return img

    stacked = np.vstack(pts_for_bounds)
    bmin = stacked.min(axis=0).astype(np.float32)
    bmax = stacked.max(axis=0).astype(np.float32)
    center = ((bmin + bmax) * 0.5).astype(np.float32)

    corners = np.array(
        [
            [bmin[0], bmin[1], bmin[2]], [bmax[0], bmin[1], bmin[2]],
            [bmin[0], bmax[1], bmin[2]], [bmax[0], bmax[1], bmin[2]],
            [bmin[0], bmin[1], bmax[2]], [bmax[0], bmin[1], bmax[2]],
            [bmin[0], bmax[1], bmax[2]], [bmax[0], bmax[1], bmax[2]],
        ],
        dtype=np.float32,
    )
    cam_corners = (corners - center[None, :]) @ rot.T
    span_u = max(1e-3, float(cam_corners[:, 0].max() - cam_corners[:, 0].min()))
    span_v = max(1e-3, float(cam_corners[:, 1].max() - cam_corners[:, 1].min()))
    scale = min((width * 0.78) / span_u, (height * 0.74) / span_v)

    # Subtle ground plane / bounding envelope box
    if bounds_mm is not None:
        hx, hy, hz = [float(b) * 0.5 for b in bounds_mm]
        _draw_wireframe_box(
            draw,
            np.array([-hx, -hy, -hz], dtype=np.float32),
            np.array([hx, hy, hz], dtype=np.float32),
            rot,
            center,
            scale,
            width,
            height,
            color=(48, 66, 94),
            line_width=1,
        )

    # Rasterize shaded triangles sorted back-to-front
    if mesh is not None and len(mesh.faces) > 0 and len(mesh.vertices) > 0:
        verts = np.asarray(mesh.vertices, dtype=np.float32)
        faces = np.asarray(mesh.faces, dtype=np.int32)
        max_draw_faces = 550000
        face_colors = None
        is_stress_colormap = False
        if show_stress:
            try:
                vis_kind = getattr(mesh.visual, "kind", None)
                v_cols = getattr(mesh.visual, "vertex_colors", None)
                f_cols = getattr(mesh.visual, "face_colors", None)
                if vis_kind == "vertex" and v_cols is not None and len(v_cols) == len(verts):
                    face_colors = np.asarray(v_cols, dtype=np.float32)[faces, :3].mean(axis=1)
                    is_stress_colormap = True
                elif f_cols is not None and len(f_cols) == len(faces):
                    face_colors = np.asarray(f_cols[:, :3], dtype=np.float32)
                elif v_cols is not None and len(v_cols) == len(verts):
                    face_colors = np.asarray(v_cols, dtype=np.float32)[faces, :3].mean(axis=1)
                    is_stress_colormap = True
            except Exception:
                face_colors = None
        else:
            # When show_stress=False, ignore vertex_colors and use explicit face_colors only (e.g. Stage 1 parts)
            try:
                vis_kind = getattr(mesh.visual, "kind", None)
                f_cols = getattr(mesh.visual, "face_colors", None)
                if vis_kind == "face" and f_cols is not None and len(f_cols) == len(faces):
                    face_colors = np.asarray(f_cols[:, :3], dtype=np.float32)
            except Exception:
                face_colors = None

        if len(faces) > max_draw_faces:
            # Vertex grid-merge decimation preserves contiguous surface without Swiss-cheese holes
            try:
                v_bmin = verts.min(axis=0)
                span = max(float(np.max(verts.max(axis=0) - v_bmin)), 1.0)
                target_ratio = max_draw_faces / float(len(faces))
                grid_n = max(48, int(round(180 * (target_ratio ** 0.5))))
                cell = span / grid_n
                q = np.floor((verts - v_bmin) / max(cell, 1e-4)).astype(np.int64)
                _, inv = np.unique(q, axis=0, return_inverse=True)
                n_new = int(inv.max()) + 1
                new_verts = np.zeros((n_new, 3), dtype=np.float32)
                counts = np.bincount(inv).astype(np.float32)[:, None]
                np.add.at(new_verts, inv, verts)
                new_verts /= np.maximum(counts, 1.0)
                new_faces = inv[faces]
                keep_f = (
                    (new_faces[:, 0] != new_faces[:, 1])
                    & (new_faces[:, 1] != new_faces[:, 2])
                    & (new_faces[:, 0] != new_faces[:, 2])
                )
                new_faces = new_faces[keep_f]
                if len(new_faces) > 100:
                    verts = new_verts
                    faces = new_faces.astype(np.int32)
                    if face_colors is not None:
                        face_colors = face_colors[keep_f]
            except Exception:
                pass

        u, v, zcam = _project_points(verts, rot, center, scale, width, height)
        tri_u = u[faces]
        tri_v = v[faces]
        tri_z = zcam[faces].mean(axis=1)

        # Face normals in camera space
        v0 = verts[faces[:, 0]]
        v1 = verts[faces[:, 1]]
        v2 = verts[faces[:, 2]]
        world_n = np.cross(v1 - v0, v2 - v0)
        n_len = np.linalg.norm(world_n, axis=1, keepdims=True)
        n_len = np.maximum(n_len, 1e-8)
        world_n /= n_len
        cam_n = world_n @ rot.T

        if cull_backfaces:
            vis = cam_n[:, 2] >= -0.05
        else:
            vis = np.ones(len(faces), dtype=bool)
            flip = cam_n[:, 2] < 0
            cam_n[flip] *= -1.0

        vis_idx = np.nonzero(vis)[0]
        if len(vis_idx) > 0:
            order = vis_idx[np.argsort(tri_z[vis_idx])]  # far -> near
            key_light = np.array([0.45, 0.55, 0.70], dtype=np.float32)
            key_light /= np.linalg.norm(key_light)
            fill_light = np.array([-0.60, -0.25, 0.50], dtype=np.float32)
            fill_light /= np.linalg.norm(fill_light)

            n_sel = cam_n[order]
            kd = np.clip(n_sel @ key_light, 0.0, 1.0)
            kf = np.clip(n_sel @ fill_light, 0.0, 1.0)
            rim = np.power(np.clip(1.0 - np.abs(n_sel[:, 2]), 0.0, 1.0), 2.0)
            intensity = 0.34 + 0.68 * kd + 0.24 * kf + 0.18 * rim

            if face_colors is not None:
                if is_stress_colormap:
                    # Keep saturated Von Mises stress hues vivid while preventing pitch-black crevices
                    base_cols = np.maximum(face_colors[order], np.array([25.0, 28.0, 34.0], dtype=np.float32))
                else:
                    # Lift near-black filament colors slightly so 3D shading stays readable
                    base_cols = np.maximum(face_colors[order], np.array([95.0, 108.0, 125.0], dtype=np.float32))
            else:
                base_cols = np.broadcast_to(np.array(base_color, dtype=np.float32), (len(order), 3))

            shaded = np.clip(base_cols * intensity[:, None], 0, 255).astype(np.uint8)
            poly_u = tri_u[order]
            poly_v = tri_v[order]

            poly_fn = draw.polygon
            for k in range(len(order)):
                c = shaded[k]
                pu = poly_u[k]
                pv = poly_v[k]
                poly_fn(
                    ((float(pu[0]), float(pv[0])), (float(pu[1]), float(pv[1])), (float(pu[2]), float(pv[2]))),
                    fill=(int(c[0]), int(c[1]), int(c[2])),
                )

    # Overlay zone wireframes & force vectors
    if zones:
        gc_map = {
            c.get("name"): c
            for c in ((meta or {}).get("ground_contacts") or [])
            if isinstance(c, dict) and c.get("name")
        }
        for z in zones:
            role = getattr(z, "role", "anchor")
            col = _ROLE_COLORS.get(role, (200, 200, 200))
            zmin, zmax = _zone_wire_bounds(z)
            _draw_wireframe_box(draw, zmin, zmax, rot, center, scale, width, height, color=col, line_width=1)
            if role == "load" and getattr(z, "force_vector", None):
                fv = np.asarray(z.force_vector, dtype=np.float32)
                if float(np.linalg.norm(fv)) > 1e-3:
                    fdir = fv / float(np.linalg.norm(fv))
                    p_end = np.asarray(z.center, dtype=np.float32)
                    p_start = p_end - fdir * max(16.0, float(np.max(bmax - bmin)) * 0.22)
                    pts_a = np.vstack([p_start, p_end])
                    au, av, _ = _project_points(pts_a, rot, center, scale, width, height)
                    draw.line((float(au[0]), float(av[0]), float(au[1]), float(av[1])), fill=(251, 191, 36), width=2)
                    draw.ellipse((float(au[1]) - 3, float(av[1]) - 3, float(au[1]) + 3, float(av[1]) + 3), fill=(251, 191, 36))
            elif role == "ground_contact" or getattr(z, "name", "") in gc_map:
                gc = gc_map.get(getattr(z, "name", ""))
                rv = np.asarray(gc.get("reaction_n", [0.0, 0.0, 1.0]), dtype=np.float32) if gc else np.array([0.0, 0.0, 1.0], dtype=np.float32)
                r_norm = float(np.linalg.norm(rv))
                rdir = rv / r_norm if r_norm > 1e-3 else np.array([0.0, 0.0, 1.0], dtype=np.float32)
                share = float(gc.get("load_share_pct", 25.0)) if gc else 25.0
                arrow_l = max(10.0, float(np.max(bmax - bmin)) * 0.08 * (0.6 + 0.02 * share))
                p_end = np.array([float(z.center[0]), float(z.center[1]), float(zmin[2])], dtype=np.float32)
                p_start = p_end - rdir * arrow_l
                pts_a = np.vstack([p_start, p_end])
                au, av, _ = _project_points(pts_a, rot, center, scale, width, height)
                draw.line((float(au[0]), float(av[0]), float(au[1]), float(av[1])), fill=(34, 211, 238), width=2)
                draw.ellipse((float(au[1]) - 3, float(av[1]) - 3, float(au[1]) + 3, float(av[1]) + 3), fill=(34, 211, 238))

    # Overlay stroke centerline guides if provided without solid mesh
    if strokes and (mesh is None or len(mesh.faces) < 20):
        for st in strokes:
            pts = np.asarray(getattr(st, "points", []), dtype=np.float32)
            if len(pts) >= 2 and getattr(st, "kind", "") != "ring":
                su, sv, _ = _project_points(pts, rot, center, scale, width, height)
                xy = [(float(su[i]), float(sv[i])) for i in range(len(pts))]
                draw.line(xy, fill=(45, 212, 191), width=2)

    if mesh is None or len(getattr(mesh, "faces", [])) == 0 or len(getattr(mesh, "vertices", [])) == 0:
        if show_title or not transparent_bg:
            draw.text((14, 36), "Brak trojkatow siatki", fill=(248, 113, 113), font=font)

    if show_axes:
        _draw_axes_triad(draw, rot, width, height, font)
    if show_title and title:
        tb = draw.textbbox((13, 12), title, font=font)
        badge_x1 = min(width - 8, int(tb[2]) + 8)
        badge_y1 = max(30, int(tb[3]) + 5)
        draw.rectangle((8, 8, badge_x1, badge_y1), fill=(11, 17, 28))
        draw.text((13, 12), title, fill=(226, 232, 240), font=font)

    return img


def _fit_text_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width_px: int,
) -> str:
    """Truncate text with '...' so rendered bounding box width fits within max_width_px."""
    if max_width_px <= 16:
        return ""
    if int(draw.textbbox((0, 0), text, font=font)[2]) <= max_width_px:
        return text
    lo, hi = 0, len(text)
    best = "..."
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = text[:mid].rstrip() + "..."
        if int(draw.textbbox((0, 0), cand, font=font)[2]) <= max_width_px:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _mesh_has_stress_colormap(mesh: Optional[trimesh.Trimesh], meta: Optional[Dict[str, Any]]) -> bool:
    if str((meta or {}).get("safety_factor", "")) == "Stage1":
        return False
    if mesh is None or len(getattr(mesh, "faces", [])) == 0 or len(getattr(mesh, "vertices", [])) == 0:
        return False
    vis = getattr(mesh, "visual", None)
    if vis is None:
        return False
    vis_kind = getattr(vis, "kind", None)
    v_cols = getattr(vis, "vertex_colors", None)
    f_cols = getattr(vis, "face_colors", None)
    n_verts = len(mesh.vertices)
    if vis_kind == "vertex" and v_cols is not None and len(v_cols) == n_verts:
        return True
    if vis_kind != "face" and f_cols is None and v_cols is not None and len(v_cols) == n_verts:
        return True
    return False


def render_single_highres_view(
    mesh: Optional[trimesh.Trimesh],
    output_path: Union[Path, str],
    view: str = "iso",
    width: int = 1920,
    height: int = 1080,
    azimuth_deg: Optional[float] = None,
    elevation_deg: Optional[float] = None,
    show_stress: bool = True,
    transparent_bg: bool = False,
    show_axes: bool = False,
    show_title: bool = False,
    spec: Optional[BionicSpec] = None,
    include_zones: bool = False,
    base_color: Tuple[int, int, int] = (180, 195, 215),
) -> Path:
    """Render a single high-resolution (up to 4096x4096) PNG view with optional alpha & stress toggle."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    w = max(320, min(4096, int(width)))
    h = max(320, min(4096, int(height)))

    view_map: Dict[str, Tuple[float, float]] = {
        "iso": (38.0, 26.0),
        "top": (0.0, 89.9),
        "front": (0.0, 0.0),
        "side": (90.0, 0.0),
        "bottom": (0.0, -89.9),
    }
    view_key = str(view or "iso").strip().lower()
    if view_key in view_map:
        az, el = view_map[view_key]
    else:
        az = 38.0 if azimuth_deg is None else float(azimuth_deg)
        el = 26.0 if elevation_deg is None else float(elevation_deg)

    zones: Optional[List[Any]] = None
    strokes: Optional[List[Any]] = None
    if spec is not None and include_zones:
        try:
            from biotopo.engine.topo_solver import apply_effective_load_direction

            spec_eff = apply_effective_load_direction(spec)
        except Exception:
            spec_eff = spec
        zones = getattr(spec_eff, "zones", None)
        strokes = getattr(spec_eff, "strokes", None)

    has_geom = mesh is not None and len(getattr(mesh, "faces", [])) > 0 and len(getattr(mesh, "vertices", [])) > 0
    bounds_mm = None if has_geom or spec is None else getattr(spec, "bounding_box_mm", None)

    title_str = ""
    if show_title:
        proj_name = getattr(spec, "project_name", "") if spec is not None else ""
        title_str = f"{proj_name} ({view_key})" if proj_name else view_key

    img = render_mesh_view(
        mesh=mesh,
        elev_deg=el,
        azim_deg=az,
        width=w,
        height=h,
        zones=zones,
        strokes=strokes,
        title=title_str,
        base_color=base_color,
        bounds_mm=bounds_mm,
        show_stress=show_stress,
        transparent_bg=transparent_bg,
        show_axes=show_axes,
        show_title=show_title,
    )
    img.save(out, format="PNG", optimize=True)
    return out


def render_multiview_sheet(
    mesh: Optional[trimesh.Trimesh],
    out_path: Union[Path, str],
    project_name: str = "",
    meta: Optional[Dict[str, Any]] = None,
    zones: Optional[List[Any]] = None,
    strokes: Optional[List[Any]] = None,
    panel_w: int = 520,
    panel_h: int = 400,
    bounds_mm: Optional[Tuple[float, float, float]] = None,
    cull_backfaces: bool = True,
    show_stress: bool = True,
) -> Path:
    """Create a 2x2 CAD inspection sheet (Iso 3D, Front XZ, Side YZ, Top XY) with metrics footer."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    panel_w = max(160, min(4096, int(520 if panel_w is None else panel_w)))
    panel_h = max(120, min(4096, int(400 if panel_h is None else panel_h)))

    views = (
        ("Izometria 3D", 26.0, 38.0),
        ("Przod (XZ)", 0.0, 0.0),
        ("Bok (YZ)", 0.0, 90.0),
        ("Gora (XY)", 90.0, 0.0),
    )

    footer_h = 56
    sheet = Image.new("RGB", (panel_w * 2, panel_h * 2 + footer_h), (11, 15, 24))
    for idx, (label, el, az) in enumerate(views):
        panel = render_mesh_view(
            mesh=mesh,
            elev_deg=el,
            azim_deg=az,
            width=panel_w,
            height=panel_h,
            zones=zones,
            strokes=strokes,
            title=label,
            bounds_mm=bounds_mm,
            cull_backfaces=cull_backfaces,
            meta=meta,
            show_stress=show_stress,
        )
        px = (idx % 2) * panel_w
        py = (idx // 2) * panel_h
        sheet.paste(panel, (px, py))

    draw = ImageDraw.Draw(sheet)
    # Crisp divider crosshairs
    draw.line((panel_w, 0, panel_w, panel_h * 2), fill=(36, 50, 74), width=2)
    draw.line((0, panel_h, panel_w * 2, panel_h), fill=(36, 50, 74), width=2)
    draw.line((0, panel_h * 2, panel_w * 2, panel_h * 2), fill=(56, 189, 248), width=2)

    font_title = _load_font(12)
    font_small = _load_font(11)
    m = meta or {}
    ext_str = "-"
    if mesh is not None and len(getattr(mesh, "vertices", [])) > 0:
        ext = mesh.extents
        ext_str = f"{ext[0]:.1f}x{ext[1]:.1f}x{ext[2]:.1f} mm"
    elif bounds_mm is not None:
        ext_str = f"{bounds_mm[0]:.1f}x{bounds_mm[1]:.1f}x{bounds_mm[2]:.1f} mm"

    has_stress_legend = show_stress and _mesh_has_stress_colormap(mesh, m)
    bar_w = min(190, max(60, panel_w // 2))
    bar_h = 10
    bar_x0 = panel_w * 2 - bar_w - 18
    bar_y0 = panel_h * 2 + 28
    max_text_w = (bar_x0 - 26) if has_stress_legend else (panel_w * 2 - 28)

    proj_disp = project_name or "BioTopo"
    line1_suffix = (
        f" | Wymiary: {ext_str} | "
        f"Trojkaty: {m.get('faces', len(mesh.faces) if mesh is not None else 0)} | "
        f"Komponenty: {m.get('connected_components', '?')} | "
        f"WT: {m.get('is_watertight', '?')}"
    )
    line1_full = f"Projekt: {proj_disp}{line1_suffix}"
    if int(draw.textbbox((0, 0), line1_full, font=font_title)[2]) > max_text_w:
        suf_w = int(draw.textbbox((0, 0), f"Projekt: {line1_suffix}", font=font_title)[2])
        if max_text_w - suf_w >= 48:
            proj_fit = _fit_text_width(draw, proj_disp, font_title, max_text_w - suf_w)
            line1 = f"Projekt: {proj_fit}{line1_suffix}"
        else:
            line1 = _fit_text_width(draw, line1_full, font_title, max_text_w)
    else:
        line1 = line1_full

    vm_str = m.get("max_von_mises_mpa", "-")
    kt_str = m.get("stress_concentration_kt", m.get("fem_kt_ratio", "-"))
    gc_str = ""
    if int(m.get("ground_contact_count") or 0) > 0:
        gc_str = f" | Styk: {m.get('ground_contact_area_cm2', '-')} cm2 ({m.get('ground_max_pressure_mpa', '-')} MPa)"
    sf_unreliable = bool(m.get("coarse_sf_unreliable")) and m.get("sf_source") != "final_body"
    sf_label = (
        "SF MES: niewiarygodny (siatka za rzadka)"
        if sf_unreliable
        else f"SF MES: {m.get('safety_factor', '-')}"
    )
    line2 = _fit_text_width(
        draw,
        (
            f"{sf_label} | "
            f"Max VM: {vm_str} MPa | "
            f"Kt: {kt_str} | "
            f"Obj: {m.get('volume_cm3', '-')} cm3 | "
            f"Masa: {m.get('selected_mass_g', '-')} g{gc_str}"
        ),
        font_small,
        max_text_w,
    )
    draw.text((14, panel_h * 2 + 8), line1, fill=(241, 245, 249), font=font_title)
    draw.text((14, panel_h * 2 + 30), line2, fill=(148, 163, 184), font=font_small)

    # Compact Von Mises stress colorbar legend only when mesh actually carries stress vertex colors
    if has_stress_legend:
        legend_stops = [
            (30, 90, 235),   # Niskie (niebieski)
            (45, 200, 145),  # Optymalne (zielony/cyjan)
            (242, 198, 45),  # Podwyzszone (zolty)
            (239, 50, 45),   # Wysokie / koncentracja (czerwony)
        ]
        for px in range(bar_w):
            t = px / max(1, bar_w - 1)
            seg = min(len(legend_stops) - 2, int(t * (len(legend_stops) - 1)))
            local_t = t * (len(legend_stops) - 1) - seg
            c0 = legend_stops[seg]
            c1 = legend_stops[seg + 1]
            col = tuple(int(round(c0[k] + (c1[k] - c0[k]) * local_t)) for k in range(3))
            draw.line([(bar_x0 + px, bar_y0), (bar_x0 + px, bar_y0 + bar_h)], fill=col)
        draw.rectangle([bar_x0, bar_y0, bar_x0 + bar_w, bar_y0 + bar_h], outline=(100, 116, 139), width=1)
        draw.text((bar_x0, panel_h * 2 + 10), "VM: Niskie -> Opt. -> Wysokie", fill=(203, 213, 225), font=font_small)

    sheet.save(out, format="PNG", optimize=True)
    return out


def _build_zone_preview_mesh(z: Any) -> trimesh.Trimesh:
    col = _ROLE_COLORS.get(getattr(z, "role", "anchor"), (160, 180, 200))
    cx, cy, cz = [float(v) for v in z.center]
    r = max(1.0, float(z.radius))
    hr = float(z.hole_radius)
    h = max(1.0, float(z.height))

    if z.shape == "sphere":
        m = trimesh.creation.icosphere(subdivisions=2, radius=r)
        m.apply_translation([cx, cy, cz])
    elif z.shape == "ellipsoid":
        ry = max(1.0, hr if hr > 0.2 else r)
        m = trimesh.creation.icosphere(subdivisions=2, radius=1.0)
        m.apply_scale([r, ry, h * 0.5])
        m.apply_translation([cx, cy, cz])
    elif z.shape == "dome":
        ry = max(1.0, hr if hr > 0.2 else r)
        m = trimesh.creation.icosphere(subdivisions=2, radius=1.0)
        # Flatten bottom hemisphere above local Z=0 -> shifted down by h/2
        verts = m.vertices.copy()
        verts[:, 2] = np.maximum(0.0, verts[:, 2])
        m.vertices = verts
        m.apply_scale([r, ry, h])
        m.apply_translation([cx, cy, cz - h * 0.5])
    elif z.shape == "box":
        sy = max(2.0, hr * 2.0 if hr > 0.2 else r * 2.0)
        m = trimesh.creation.box(extents=[r * 2.0, sy, h])
        m = m.subdivide()
        m.apply_translation([cx, cy, cz])
    else:
        if 0.2 < hr < r - 0.3:
            m = trimesh.creation.annulus(r_min=hr, r_max=r, height=h, sections=20)
        else:
            m = trimesh.creation.cylinder(radius=r, height=h, sections=20)
        if z.axis == "x":
            m.apply_transform(trimesh.transformations.rotation_matrix(math.pi * 0.5, [0, 1, 0]))
        elif z.axis == "y":
            m.apply_transform(trimesh.transformations.rotation_matrix(math.pi * 0.5, [1, 0, 0]))
        m.apply_translation([cx, cy, cz])

    rgba = np.array([col[0], col[1], col[2], 255], dtype=np.uint8)
    m.visual.face_colors = np.tile(rgba, (len(m.faces), 1))
    return m


def _build_stroke_preview_mesh(st: Any) -> Optional[trimesh.Trimesh]:
    pts = np.asarray(getattr(st, "points", []), dtype=np.float32)
    if len(pts) == 0:
        return None
    kind = getattr(st, "kind", "spine")
    col = (244, 63, 94) if kind == "cutout" else ((56, 189, 248) if kind == "ring" else (45, 212, 191))

    fy = max(0.04, float(getattr(st, "flatten_y", 1.0)))
    fz = max(0.04, float(getattr(st, "flatten_z", 1.0)))

    if kind == "ring":
        m = trimesh.creation.torus(
            major_radius=max(1.5, float(st.radius_start)),
            minor_radius=max(0.6, float(st.radius_end)),
            major_sections=28,
            minor_sections=12,
        )
        m.apply_scale([1.0, fy, fz])
        if len(pts) >= 2:
            n = pts[1].astype(np.float64)
            n_norm = float(np.linalg.norm(n))
            if n_norm > 1e-4:
                n /= n_norm
                rot_mat = trimesh.geometry.align_vectors([0.0, 0.0, 1.0], n)
                m.apply_transform(rot_mat)
        m.apply_translation(pts[0])
        m.visual.face_colors = np.tile(np.array([col[0], col[1], col[2], 255], dtype=np.uint8), (len(m.faces), 1))
        return m

    if len(pts) < 2:
        return None

    seg_meshes: List[trimesh.Trimesh] = []
    n_seg = len(pts) - 1
    r0 = float(st.radius_start)
    r1 = float(st.radius_end)
    z_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)

    for i in range(n_seg):
        p0, p1 = pts[i], pts[i + 1]
        vec = p1 - p0
        seg_len = float(np.linalg.norm(vec))
        if seg_len < 1e-3:
            continue
        t_mid = (i + 0.5) / n_seg
        rm = max(0.6, r0 + (r1 - r0) * t_mid)
        if kind == "plate":
            box = trimesh.creation.box(extents=[max(1.0, rm * 2.0 * fy), max(0.8, rm * 2.0 * fz), seg_len])
            box = box.subdivide()
            dir_v = (vec / seg_len).astype(np.float64)
            if abs(float(dir_v[2])) > 0.94:
                u_dir = np.array([1.0, 0.0, 0.0], dtype=np.float64)
            else:
                u_dir = np.cross(z_up, dir_v)
                u_dir /= max(float(np.linalg.norm(u_dir)), 1e-6)
            v_dir = np.cross(dir_v, u_dir)
            rot4 = np.eye(4, dtype=np.float64)
            rot4[:3, 0] = u_dir
            rot4[:3, 1] = v_dir
            rot4[:3, 2] = dir_v
            box.apply_transform(rot4)
            box.apply_translation((p0 + p1) * 0.5)
            seg_meshes.append(box)
        else:
            p0_s = np.array([float(p0[0]), float(p0[1]) / fy, float(p0[2]) / fz], dtype=np.float64)
            p1_s = np.array([float(p1[0]), float(p1[1]) / fy, float(p1[2]) / fz], dtype=np.float64)
            vec_s = p1_s - p0_s
            len_s = float(np.linalg.norm(vec_s))
            if len_s < 1e-3:
                continue
            cyl = trimesh.creation.cylinder(radius=max(0.6, rm), height=len_s, sections=14)
            cyl.apply_transform(trimesh.geometry.align_vectors([0.0, 0.0, 1.0], vec_s / len_s))
            cyl.apply_translation((p0_s + p1_s) * 0.5)
            cyl.apply_scale([1.0, fy, fz])
            seg_meshes.append(cyl)

    if not seg_meshes:
        return None
    comb = trimesh.util.concatenate(seg_meshes)
    comb.visual.face_colors = np.tile(np.array([col[0], col[1], col[2], 255], dtype=np.uint8), (len(comb.faces), 1))
    return comb


def render_stage1_blueprint(
    spec: Any,
    out_path: Union[Path, str],
    panel_w: int = 520,
    panel_h: int = 400,
) -> Path:
    """Fast Stage 1 conceptual 4-view render of FunctionalZones & OrganicStrokes before 3D FEM/SDF."""
    parts: List[trimesh.Trimesh] = []
    for z in getattr(spec, "zones", []):
        try:
            parts.append(_build_zone_preview_mesh(z))
        except Exception:
            pass
    for st in getattr(spec, "strokes", []):
        try:
            sm = _build_stroke_preview_mesh(st)
            if sm is not None:
                parts.append(sm)
        except Exception:
            pass

    combined = trimesh.util.concatenate(parts) if parts else None
    meta = {
        "faces": len(combined.faces) if combined is not None else 0,
        "connected_components": len(parts),
        "is_watertight": "Stage1-Blueprint",
        "construction_mode": spec.bionic.construction_mode,
        "safety_factor": "Stage1",
        "volume_cm3": "-",
        "selected_mass_g": "-",
        "best_orientation_overhang_pct": "-",
    }
    from biotopo.engine.topo_solver import apply_effective_load_direction

    spec_eff = apply_effective_load_direction(spec)
    return render_multiview_sheet(
        mesh=combined,
        out_path=out_path,
        project_name=f"{spec.project_name} [Szkic Etap 1]",
        meta=meta,
        zones=spec_eff.zones,
        strokes=spec_eff.strokes,
        panel_w=panel_w,
        panel_h=panel_h,
        bounds_mm=spec.bounding_box_mm,
        cull_backfaces=False,
    )

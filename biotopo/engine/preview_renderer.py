"""Fast headless multi-view 3D software renderer (pure NumPy + PIL, zero OpenGL).

Generates 2x2 CAD inspection sheets (Izometria 3D, Przód XZ, Bok YZ, Góra XY)
for Stage 1 conceptual blueprints (FunctionalZone + OrganicStroke) and Stages 2-4
meshes so multimodal AI critics and humans can visually catch detached parts,
misaligned axes, holes, or silhouette defects.
"""

from __future__ import annotations

import math
import os
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple, Union

import numpy as np
import trimesh
from PIL import Image, ImageDraw, ImageFont

from biotopo.engine.sheet_footer import VIEWS, clean_lang, footer, word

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


_BG_RGB = (15, 21, 32)
_RASTER_SIZE_CLASSES = (1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256)
_RASTER_MAX_CANDIDATES = 1_500_000  # candidate pixels per chunk (bounds peak memory to ~60 MB)


def _rasterize_triangles(
    canvas: np.ndarray,
    tri_u: np.ndarray,
    tri_v: np.ndarray,
    colors: np.ndarray,
    tol: float = 0.5,
) -> None:
    """Vectorised flat-shaded triangle rasteriser with a per-pixel depth-rank buffer (NumPy only).

    ``canvas`` is an ``(H, W, 3|4)`` uint8 image modified in place. ``tri_u`` / ``tri_v`` are ``(n, 3)`` pixel coordinates
    (``PIL.ImageDraw`` coordinates: pixel ``i`` spans ``[i, i + 1)``) and ``colors`` is ``(n, 3)`` uint8.
    The triangles MUST be given in painter order (far -> near): the position in the array is the depth rank, and for
    every pixel the covered triangle with the highest rank wins (a Z-buffer on the triangle sort key - the same
    visibility rule as the former back-to-front ``ImageDraw.polygon`` loop, without a Python call per triangle).

    Coverage is conservative (a pixel is covered when its centre is within ``tol`` px of the triangle, and the pixel
    containing the centroid is always covered), so sub-pixel triangles never leave holes in the silhouette.
    Triangles are bucketed by bounding-box size; each bucket is expanded to a ``(n_tri, size*size)`` candidate grid and
    resolved with the edge-function test - no per-triangle Python loop.
    """
    height, width = canvas.shape[:2]
    n = int(tri_u.shape[0])
    if n == 0:
        return
    u = np.asarray(tri_u, dtype=np.float32) - np.float32(0.5)  # PIL coordinates: pixel i covers [i, i + 1)
    v = np.asarray(tri_v, dtype=np.float32) - np.float32(0.5)
    x0, x1, x2 = u[:, 0], u[:, 1], u[:, 2]
    y0, y1, y2 = v[:, 0], v[:, 1], v[:, 2]
    # explicit column ops: ``ndarray.min/max/mean(axis=1)`` on (n, 3) arrays is several times slower
    fin = np.isfinite(x0 + x1 + x2 + y0 + y1 + y2)
    umin = np.minimum(np.minimum(x0, x1), x2)
    umax = np.maximum(np.maximum(x0, x1), x2)
    vmin = np.minimum(np.minimum(y0, y1), y2)
    vmax = np.maximum(np.maximum(y0, y1), y2)
    tolf = np.float32(tol)
    cxr = np.rint((x0 + x1 + x2) * np.float32(1.0 / 3.0))
    cyr = np.rint((y0 + y1 + y2) * np.float32(1.0 / 3.0))
    ix0 = np.minimum(np.ceil(umin - tolf), cxr)
    ix1 = np.maximum(np.floor(umax + tolf), cxr)
    iy0 = np.minimum(np.ceil(vmin - tolf), cyr)
    iy1 = np.maximum(np.floor(vmax + tolf), cyr)
    alive = fin & (ix1 >= 0) & (iy1 >= 0) & (ix0 <= width - 1) & (iy0 <= height - 1)
    if not np.any(alive):
        return
    idx = np.flatnonzero(alive)
    ix0 = ix0[idx].astype(np.int32)
    iy0 = iy0[idx].astype(np.int32)
    bw = (ix1[idx].astype(np.int32) - ix0 + 1)
    bh = (iy1[idx].astype(np.int32) - iy0 + 1)
    size = np.maximum(bw, bh)
    # Edge functions e_i(p) = A_i * px + B_i * py + C_i (sign normalised by the triangle orientation)
    x0, x1, x2 = x0[idx], x1[idx], x2[idx]
    y0, y1, y2 = y0[idx], y1[idx], y2[idx]
    area2 = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    sgn = np.where(area2 < 0.0, np.float32(-1.0), np.float32(1.0))
    dx0, dy0 = x1 - x0, y1 - y0
    dx1, dy1 = x2 - x1, y2 - y1
    dx2, dy2 = x0 - x2, y0 - y2
    a_e = np.stack([-dy0 * sgn, -dy1 * sgn, -dy2 * sgn], axis=1)
    b_e = np.stack([dx0 * sgn, dx1 * sgn, dx2 * sgn], axis=1)
    c_e = np.stack(
        [(dy0 * x0 - dx0 * y0) * sgn, (dy1 * x1 - dx1 * y1) * sgn, (dy2 * x2 - dx2 * y2) * sgn], axis=1
    )
    margin = -tolf * np.stack([np.hypot(dx0, dy0), np.hypot(dx1, dy1), np.hypot(dx2, dy2)], axis=1)
    cxi = cxr[idx].astype(np.int32)
    cyi = cyr[idx].astype(np.int32)

    rank_buf = np.full(width * height, -1, dtype=np.int32)
    ix0f = ix0.astype(np.float32)
    iy0f = iy0.astype(np.float32)
    cxf = cxi.astype(np.float32)
    cyf = cyi.astype(np.float32)
    lo_class = 0
    classes = list(_RASTER_SIZE_CLASSES)
    top = int(size.max())
    if top > classes[-1]:
        classes.append(top)
    for cls in classes:
        sel = np.flatnonzero((size > lo_class) & (size <= cls))
        lo_class = cls
        if sel.size == 0:
            continue
        side = int(cls)
        cells = side * side
        oxf = np.tile(np.arange(side, dtype=np.float32), side)
        oyf = np.repeat(np.arange(side, dtype=np.float32), side)
        step = max(1, _RASTER_MAX_CANDIDATES // cells)
        for c0 in range(0, sel.size, step):
            ti = sel[c0 : c0 + step]
            pxf = ix0f[ti][:, None] + oxf[None, :]
            pyf = iy0f[ti][:, None] + oyf[None, :]
            # candidates beyond the (tolerance-padded) bounding box fail the edge test, so no extra box check is needed
            inside = None
            for k in range(3):
                e = a_e[ti, k][:, None] * pxf + b_e[ti, k][:, None] * pyf
                e += c_e[ti, k][:, None]
                cond = e >= margin[ti, k][:, None]
                inside = cond if inside is None else (inside & cond)
            inside |= (pxf == cxf[ti][:, None]) & (pyf == cyf[ti][:, None])
            rows, cols = np.nonzero(inside)
            if rows.size == 0:
                continue
            hx = pxf[rows, cols].astype(np.int32)
            hy = pyf[rows, cols].astype(np.int32)
            # bounding-box guard on the hits only (collinear/degenerate triangles pass the edge test along their whole line)
            tri_h = ti[rows]
            inb = (hx >= 0) & (hx < width) & (hy >= 0) & (hy < height)
            inb &= (cols % side) < bw[tri_h]
            inb &= (cols // side) < bh[tri_h]
            if not np.all(inb):
                hx = hx[inb]
                hy = hy[inb]
                rows = rows[inb]
            pix = hy * width + hx
            rk = idx[ti[rows]].astype(np.int32)
            keep = rk > rank_buf[pix]
            if not np.all(keep):
                pix = pix[keep]
                rk = rk[keep]
            rank_buf[pix] = rk  # rows are in ascending triangle order -> the nearest triangle writes last

    hit = np.flatnonzero(rank_buf >= 0)
    if hit.size == 0:
        return
    flat = canvas.reshape(-1, canvas.shape[2])
    flat[hit, :3] = colors[rank_buf[hit]]
    if canvas.shape[2] == 4:
        flat[hit, 3] = 255


def _decimate_vertex_cluster(
    verts: np.ndarray,
    faces: np.ndarray,
    face_colors: Optional[np.ndarray],
    cell: float,
) -> Tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]:
    """Vertex grid-merge decimation (cell size ``cell``); keeps the surface contiguous. Returns the input on failure."""
    try:
        v_bmin = verts.min(axis=0)
        q = np.floor((verts - v_bmin) / max(cell, 1e-4)).astype(np.int64)
        _, inv = np.unique(q, axis=0, return_inverse=True)
        inv = inv.reshape(-1)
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
            return new_verts, new_faces.astype(np.int32), (face_colors[keep_f] if face_colors is not None else None)
    except Exception:
        pass
    return verts, faces, face_colors


def _view_scale(
    bmin: np.ndarray,
    bmax: np.ndarray,
    rot: np.ndarray,
    center: np.ndarray,
    width: int,
    height: int,
) -> float:
    """Pixels-per-mm of the orthographic framing used by :func:`render_mesh_view`."""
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
    return min((width * 0.78) / span_u, (height * 0.74) / span_v)


def _prepare_render_geometry(
    mesh: trimesh.Trimesh,
    show_stress: bool = True,
    px_per_mm: Optional[float] = None,
    decimate_above: int = 120_000,
) -> Dict[str, Any]:
    """View-independent mesh preparation (colours, decimation, face normals) shared by all views of a sheet.

    Meshes above ``max_draw_faces`` (550k) are always grid-merged (as before D7). When ``px_per_mm`` is given (sheet
    rendering) meshes above ``decimate_above`` faces are additionally merged ONCE on a grid of ~0.7 px, below which
    triangles are sub-pixel and cannot change the silhouette; that removes redundant work in all four views.
    """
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
        v_bmin = verts.min(axis=0)
        span = max(float(np.max(verts.max(axis=0) - v_bmin)), 1.0)
        target_ratio = max_draw_faces / float(len(faces))
        grid_n = max(48, int(round(180 * (target_ratio ** 0.5))))
        verts, faces, face_colors = _decimate_vertex_cluster(verts, faces, face_colors, span / grid_n)
    if px_per_mm is not None and len(faces) > int(decimate_above) and px_per_mm > 0.0:
        # merge only when triangles really are sub-pixel (median edge < 1 px); otherwise the merge cannot pay off
        step = max(1, len(faces) // 4000)
        probe = faces[::step]
        edge = np.linalg.norm(verts[probe[:, 1]] - verts[probe[:, 0]], axis=1)
        if float(np.median(edge)) * float(px_per_mm) < 1.0:
            verts, faces, face_colors = _decimate_vertex_cluster(verts, faces, face_colors, 0.7 / float(px_per_mm))

    v0 = verts[faces[:, 0]]
    world_n = np.cross(verts[faces[:, 1]] - v0, verts[faces[:, 2]] - v0)
    n_len = np.maximum(np.linalg.norm(world_n, axis=1, keepdims=True), 1e-8)
    world_n /= n_len
    return {
        "verts": verts,
        "faces": faces,
        "face_colors": face_colors,
        "is_stress": is_stress_colormap,
        "world_n": world_n.astype(np.float32, copy=False),
    }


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
    prepared: Optional[Dict[str, Any]] = None,
) -> Image.Image:
    """Render an orthographic shaded 3D view of a mesh onto a studio or transparent RGBA canvas.

    ``prepared`` (internal, optional) is the output of :func:`_prepare_render_geometry` so that several views of the
    same mesh share colours, decimation and face normals; when omitted it is computed here.
    """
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

    scale = _view_scale(bmin, bmax, rot, center, width, height)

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

    # Rasterize shaded triangles sorted back-to-front (NumPy depth-rank buffer, no per-triangle Python call)
    if mesh is not None and len(mesh.faces) > 0 and len(mesh.vertices) > 0:
        geo = prepared if prepared is not None else _prepare_render_geometry(mesh, show_stress)
        verts = geo["verts"]
        faces = geo["faces"]
        face_colors = geo["face_colors"]
        is_stress_colormap = geo["is_stress"]
        world_n = geo["world_n"]

        u, v, zcam = _project_points(verts, rot, center, scale, width, height)
        tri_z = (zcam[faces[:, 0]] + zcam[faces[:, 1]] + zcam[faces[:, 2]]) * np.float32(1.0 / 3.0)
        cam_n = world_n @ rot.T

        if cull_backfaces:
            vis = cam_n[:, 2] >= -0.05
        else:
            vis = np.ones(len(faces), dtype=bool)
            flip = cam_n[:, 2] < 0
            cam_n = np.where(flip[:, None], -cam_n, cam_n)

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
            tri_idx = faces[order]
            poly_u = u[tri_idx]
            poly_v = v[tri_idx]

            canvas = np.array(img)
            _rasterize_triangles(canvas, poly_u, poly_v, shaded)
            img.paste(Image.fromarray(canvas), (0, 0))

    # Overlay zone wireframes & force vectors (D14: dict zones are accepted like FunctionalZone objects)
    zones = _zones_as_objects(zones)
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


# ---------------------------------------------------------------------------------------------------------------------
# D14: opt-in engineering annotations (mm grid, zone labels, force arrows, stress hotspots) for the orthographic panels
# ---------------------------------------------------------------------------------------------------------------------

_ANN_GREEN = (34, 197, 94)
_ANN_RED = (239, 68, 68)
_ANN_BLUE = (59, 130, 246)
_ANN_HOTSPOT = (255, 112, 32)  # amber-red
_ANN_GROUP_COLORS: Dict[str, Tuple[int, int, int]] = {"A": _ANN_GREEN, "L": _ANN_RED, "K": _ANN_BLUE}
_ANN_ROLE_GROUP: Dict[str, str] = {
    "anchor": "A",
    "ground_contact": "A",
    "load": "L",
    "keep_out": "K",
    "opening": "K",
}
_ANN_STEPS_MM = (0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, 100.0, 200.0, 500.0, 1000.0, 2000.0, 5000.0)
_ANN_MAX_HOTSPOTS = 3
_ANN_AXIS_NAMES = "XYZ"
_ANN_FONT_CACHE: Dict[int, Any] = {}


def _ann_font(size: int) -> Any:
    f = _ANN_FONT_CACHE.get(size)
    if f is None:
        f = _load_font(size)
        _ANN_FONT_CACHE[size] = f
    return f


def adaptive_grid_step_mm(extent_mm: float, target_lines: int = 8) -> float:
    """Grid pitch (1-2-5 series: ..., 10, 20, 50, 100, ... mm) giving roughly ``target_lines`` lines over ``extent_mm``."""
    try:
        ext = float(extent_mm)
    except (TypeError, ValueError):
        return 10.0
    if not math.isfinite(ext) or ext <= 0.0:
        return 10.0
    raw = ext / max(2, int(target_lines))
    for s in _ANN_STEPS_MM:
        if s >= raw:
            return s
    return float(10.0 ** math.ceil(math.log10(raw)))


def _zget(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _xyz(v: Any) -> Optional[Tuple[float, float, float]]:
    """3 finite floats from a sequence / ndarray / dict(x,y,z|point|position); otherwise None."""
    try:
        if isinstance(v, dict):
            for key in ("point", "position", "xyz", "center", "p"):
                if key in v:
                    return _xyz(v[key])
            if all(k in v for k in ("x", "y", "z")):
                v = (v["x"], v["y"], v["z"])
            else:
                return None
        arr = [float(c) for c in list(v)[:3]]
        if len(arr) < 3 or not all(math.isfinite(c) for c in arr):
            return None
        return arr[0], arr[1], arr[2]
    except Exception:
        return None


def _collect_annotation_items(
    zones: Optional[List[Any]], meta: Optional[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], List[Tuple[float, float, float]]]:
    """Labelled zones (A anchor/ground_contact, L load, K keep_out/opening) and up to 3 stress hotspots (mm)."""
    counters = {"A": 0, "L": 0, "K": 0}
    items: List[Dict[str, Any]] = []
    for z in zones or []:
        try:
            group = _ANN_ROLE_GROUP.get(str(_zget(z, "role", "") or ""))
            if group is None:
                continue
            c = _xyz(_zget(z, "center"))
            if c is None:
                continue
            counters[group] += 1
            force = _xyz(_zget(z, "force_vector")) if group == "L" else None
            items.append(
                {
                    "label": f"{group}{counters[group]}",
                    "group": group,
                    "center": np.array(c, dtype=np.float32),
                    "force": None if force is None else np.array(force, dtype=np.float32),
                }
            )
        except Exception:
            continue
    hotspots: List[Tuple[float, float, float]] = []
    raw = (meta or {}).get("stress_hotspots_mm") if isinstance(meta, dict) else None
    if isinstance(raw, np.ndarray) and raw.ndim == 0:
        raw = None
    if isinstance(raw, (list, tuple, np.ndarray)):
        try:
            for h in raw:
                p = _xyz(h)
                if p is not None:
                    hotspots.append(p)
                if len(hotspots) >= _ANN_MAX_HOTSPOTS:
                    break
        except Exception:
            pass
    return items, hotspots


_ZONE_DICT_DEFAULTS: Dict[str, Any] = {
    "name": "",
    "role": "anchor",
    "shape": "cylinder",
    "radius": 8.0,
    "hole_radius": 0.0,
    "height": 10.0,
    "axis": "z",
    "force_vector": (0.0, 0.0, -100.0),
}


def _zone_to_dict(z: Any) -> Optional[Dict[str, Any]]:
    """Normalised dict view of a dict zone (defaults filled, ``center`` as 3 floats); None when it has no valid centre."""
    if not isinstance(z, dict):
        return None
    c = _xyz(z.get("center"))
    if c is None:
        return None
    data = dict(_ZONE_DICT_DEFAULTS)
    data.update({k: v for k, v in z.items() if v is not None})
    data["center"] = c
    return data


def _zones_as_objects(zones: Optional[List[Any]]) -> Optional[List[Any]]:
    """Single zone normaliser for both render paths: wireframe code reads zone attributes, so dict zones become
    ``SimpleNamespace`` (malformed dicts are dropped). Object-only lists are returned untouched (bit-identical output)."""
    if not zones or not any(isinstance(z, dict) for z in zones):
        return zones
    out: List[Any] = []
    for z in zones:
        if isinstance(z, dict):
            data = _zone_to_dict(z)
            if data is not None:
                out.append(SimpleNamespace(**data))
        else:
            out.append(z)
    return out


def _rect_hit(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def _place_label_rect(
    tw: int,
    th: int,
    ax: float,
    ay: float,
    blocked: List[Tuple[float, float, float, float]],
    width: int,
    height: int,
    extra: Optional[List[Tuple[float, float, float, float]]] = None,
    skip: int = -1,
) -> Tuple[int, int, int, int]:
    """First label rectangle near the anchor that stays in the panel and overlaps nothing.

    ``blocked`` and ``extra`` are checked in place (no per-call list copies); ``extra[skip]`` is ignored (own anchor dot).
    Cost is O(candidates x obstacles) per label (<= 32 candidates), i.e. a few ms for dozens of zones.
    """
    first: Optional[Tuple[int, int, int, int]] = None
    extra = extra or []
    for radius in (9, 22, 38, 56):
        for dx, dy in ((1, -1), (1, 1), (-1, -1), (-1, 1), (0, -1), (0, 1), (1, 0), (-1, 0)):
            x0 = ax + dx * radius - (tw if dx < 0 else (tw * 0.5 if dx == 0 else 0))
            y0 = ay + dy * radius - (th if dy < 0 else (th * 0.5 if dy == 0 else 0))
            x0 = int(round(min(max(x0, 2), width - tw - 2)))
            y0 = int(round(min(max(y0, 2), height - th - 2)))
            rect = (x0, y0, x0 + tw, y0 + th)
            if first is None:
                first = rect
            if any(_rect_hit(rect, b) for b in blocked):
                continue
            if any(i != skip and _rect_hit(rect, b) for i, b in enumerate(extra)):
                continue
            return rect
    return first if first is not None else (2, 2, 2 + tw, 2 + th)


def _draw_halo_text(draw: ImageDraw.ImageDraw, xy: Tuple[float, float], text: str, font: Any, fill: Tuple[int, ...]) -> None:
    try:
        draw.text(xy, text, fill=fill, font=font, stroke_width=1, stroke_fill=(8, 12, 20, 255))
    except TypeError:  # very old Pillow without stroke support
        draw.text(xy, text, fill=fill, font=font)


def annotate_ortho_panel(
    panel: Image.Image,
    rot: np.ndarray,
    center: np.ndarray,
    scale: float,
    grid_lo: np.ndarray,
    grid_hi: np.ndarray,
    step_mm: float,
    items: List[Dict[str, Any]],
    hotspots: List[Tuple[float, float, float]],
) -> Image.Image:
    """Draw mm grid, end-point captions, zone labels (+force arrows) and hotspot markers on one orthographic panel."""
    width, height = panel.size
    a_u = int(np.argmax(np.abs(rot[0])))
    a_v = int(np.argmax(np.abs(rot[1])))
    if a_u == a_v or abs(float(rot[0][a_u])) < 0.99 or abs(float(rot[1][a_v])) < 0.99:
        return panel  # not an axis-aligned orthographic view
    s_u = 1.0 if rot[0][a_u] > 0 else -1.0
    s_v = 1.0 if rot[1][a_v] > 0 else -1.0
    sc = float(scale)

    def px_u(t: float) -> float:
        return width * 0.5 + s_u * (t - float(center[a_u])) * sc

    def px_v(t: float) -> float:
        return height * 0.5 - s_v * (t - float(center[a_v])) * sc

    def proj(p: Any) -> Tuple[float, float]:
        return px_u(float(p[a_u])), px_v(float(p[a_v]))

    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    f_tick = _ann_font(10)
    f_lab = _ann_font(12)

    u_lo, u_hi = sorted((px_u(float(grid_lo[a_u])), px_u(float(grid_hi[a_u]))))
    v_lo, v_hi = sorted((px_v(float(grid_lo[a_v])), px_v(float(grid_hi[a_v]))))
    step = max(float(step_mm), 1e-6)

    # --- semi-transparent mm grid on the bounding box ---
    def _ticks(lo: float, hi: float) -> List[float]:
        k0 = int(math.ceil(lo / step - 1e-9))
        k1 = int(math.floor(hi / step + 1e-9))
        if k1 - k0 > 400:
            return []
        return [k * step for k in range(k0, k1 + 1)]

    t_u = _ticks(float(grid_lo[a_u]), float(grid_hi[a_u]))
    t_v = _ticks(float(grid_lo[a_v]), float(grid_hi[a_v]))
    grid_col = (148, 163, 184, 62)
    zero_col = (186, 198, 214, 120)
    for t in t_u:
        x = px_u(t)
        d.line((x, v_lo, x, v_hi), fill=zero_col if abs(t) < 1e-9 else grid_col, width=1)
    for t in t_v:
        y = px_v(t)
        d.line((u_lo, y, u_hi, y), fill=zero_col if abs(t) < 1e-9 else grid_col, width=1)
    d.rectangle((u_lo, v_lo, u_hi, v_hi), outline=(203, 213, 225, 150), width=1)

    def _fmt(v: float) -> str:
        return f"{v:.0f}" if abs(v - round(v)) < 1e-6 else f"{v:.1f}"

    tick_fill = (203, 213, 225, 255)
    end_fill = (251, 191, 36, 255)
    # Captions follow the projection of the actual limit values, so mirrored axes (s_u / s_v = -1) stay correct.
    gu0, gu1 = float(grid_lo[a_u]), float(grid_hi[a_u])
    gv0, gv1 = float(grid_lo[a_v]), float(grid_hi[a_v])
    y_cap = min(v_hi + 3, height - 14)
    # horizontal axis (below the box): the end caption sits outside-aligned at its own end; axis name goes with the max
    end_u = [(gu0, _fmt(gu0)), (gu1, f"{_fmt(gu1)} {_ANN_AXIS_NAMES[a_u]}")]
    end_px = []
    overlap_row = False
    for val, txt in end_u:
        x = px_u(val)
        w = int(d.textlength(txt, font=f_tick))
        left_end = abs(x - u_lo) <= abs(x - u_hi)
        end_px.append((x, w, left_end))
    if end_px[0][2] == end_px[1][2]:  # degenerate (zero-width box): stack the two captions
        overlap_row = True
    for k, ((val, txt), (x, w, left_end)) in enumerate(zip(end_u, end_px)):
        x0 = x - w / 2 if left_end else x - w
        _draw_halo_text(d, (x0, y_cap + (11 if overlap_row and k else 0)), txt, f_tick, end_fill)
    min_gap = 12
    for n_t, t in enumerate(t_u):
        x = px_u(t)
        txt = _fmt(t)
        w = int(d.textlength(txt, font=f_tick))
        if any(abs(x - ex) < (w + ew) / 2 + min_gap for ex, ew, _ in end_px):
            continue
        if (u_hi - u_lo) / max(1, len(t_u)) < w + 6 and n_t % 2:
            continue
        _draw_halo_text(d, (x - w / 2, y_cap), txt, f_tick, tick_fill)
    # vertical axis (left of the box): every caption is vertically centred on the projection of its own value
    end_v = [(gv0, _fmt(gv0)), (gv1, f"{_ANN_AXIS_NAMES[a_v]} {_fmt(gv1)}")]
    end_vy = [px_v(val) for val, _ in end_v]
    for (val, txt), y in zip(end_v, end_vy):
        w = int(d.textlength(txt, font=f_tick))
        _draw_halo_text(d, (max(1, u_lo - 4 - w), y - 6), txt, f_tick, end_fill)
    for n_t, t in enumerate(t_v):
        y = px_v(t)
        if any(abs(y - ey) < 13 for ey in end_vy):
            continue
        txt = _fmt(t)
        w = int(d.textlength(txt, font=f_tick))
        if (v_hi - v_lo) / max(1, len(t_v)) < 13 and n_t % 2:
            continue
        _draw_halo_text(d, (max(1, u_lo - 4 - w), y - 6), txt, f_tick, tick_fill)

    # --- pre-compute positions; blocked rectangles for the simple label collision avoidance ---
    blocked: List[Tuple[float, float, float, float]] = [(0.0, 0.0, 150.0, 34.0)]  # title badge
    pts_2d = [proj(it["center"]) for it in items]
    hs_2d = [proj(h) for h in hotspots]
    dots: List[Tuple[float, float, float, float]] = []
    for x, y in list(pts_2d) + list(hs_2d):
        dots.append((x - 6, y - 6, x + 6, y + 6))

    # force arrows first (so labels avoid them)
    arrow_len = 38.0
    for it, (x, y) in zip(items, pts_2d):
        fv = it.get("force")
        if it["group"] != "L" or fv is None:
            continue
        nf = float(np.linalg.norm(fv))
        if nf <= 1e-6:
            continue
        cam = rot @ (fv / nf)
        d2 = np.array([float(cam[0]), -float(cam[1])], dtype=np.float32)
        n2 = float(np.linalg.norm(d2))
        col = (255, 96, 96, 255)
        if n2 < 0.3:  # force mostly along the viewing axis: draw the standard dot / cross symbol
            r = 7
            d.ellipse((x - r - 1, y - r - 1, x + r + 1, y + r + 1), fill=(8, 12, 20, 230))
            d.ellipse((x - r, y - r, x + r, y + r), outline=col, width=2)
            if float(cam[2]) > 0:
                d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=col)
            else:
                d.line((x - 4, y - 4, x + 4, y + 4), fill=col, width=2)
                d.line((x - 4, y + 4, x + 4, y - 4), fill=col, width=2)
            blocked.append((x - 9, y - 9, x + 9, y + 9))
            it["axial"] = True
            continue
        e = d2 / n2
        tx, ty = x, y
        sx, sy = tx - e[0] * arrow_len, ty - e[1] * arrow_len
        nx, ny = -e[1], e[0]
        hl, hw = 11.0, 5.5
        base = (tx - e[0] * hl, ty - e[1] * hl)
        head = [(tx, ty), (base[0] + nx * hw, base[1] + ny * hw), (base[0] - nx * hw, base[1] - ny * hw)]
        d.line((sx, sy, base[0], base[1]), fill=(8, 12, 20, 235), width=5)
        d.polygon([(tx + e[0] * 1.5, ty + e[1] * 1.5), (base[0] + nx * (hw + 1.5), base[1] + ny * (hw + 1.5)),
                   (base[0] - nx * (hw + 1.5), base[1] - ny * (hw + 1.5))], fill=(8, 12, 20, 235))
        d.line((sx, sy, base[0], base[1]), fill=col, width=3)
        d.polygon(head, fill=col)
        blocked.append((min(sx, tx) - 3, min(sy, ty) - 3, max(sx, tx) + 3, max(sy, ty) + 3))

    # --- zone labels A / L / K ---
    for i, (it, (x, y)) in enumerate(zip(items, pts_2d)):
        col = _ANN_GROUP_COLORS[it["group"]]
        text = it["label"]
        fv = it.get("force")
        if it["group"] == "L" and fv is not None:
            nf = float(np.linalg.norm(fv))
            if nf > 1e-6:
                text += f" {nf:.0f}N"
        bb = d.textbbox((0, 0), text, font=f_lab)
        tw, th = int(bb[2] - bb[0]) + 8, int(bb[3] - bb[1]) + 6
        rect = _place_label_rect(tw, th, x, y, blocked, width, height, dots, i)
        blocked.append((rect[0], rect[1], rect[2], rect[3]))
        if not it.get("axial"):  # an axial-force symbol (dot / cross in a circle) already marks the point
            d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(8, 12, 20, 235))
            d.ellipse((x - 3, y - 3, x + 3, y + 3), fill=col + (255,))
        if not it.get("axial"):
            d.line((x, y, (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2), fill=col + (170,), width=1)
        d.rectangle(rect, fill=(8, 12, 20, 235), outline=col + (255,), width=2)
        tcol = tuple(min(255, int(c * 0.35 + 255 * 0.65)) for c in col) + (255,)
        d.text((rect[0] + 4 - bb[0], rect[1] + 3 - bb[1]), text, fill=tcol, font=f_lab)

    # --- hotspot markers HS1..HS3 ---
    for j, ((x, y), p) in enumerate(zip(hs_2d, hotspots)):
        r = 7
        d.line((x - r, y, x + r, y), fill=(8, 12, 20, 255), width=5)
        d.line((x, y - r, x, y + r), fill=(8, 12, 20, 255), width=5)
        d.line((x - r, y, x + r, y), fill=_ANN_HOTSPOT + (255,), width=3)
        d.line((x, y - r, x, y + r), fill=_ANN_HOTSPOT + (255,), width=3)
        text = f"HS{j + 1} ({p[0]:.0f},{p[1]:.0f},{p[2]:.0f})"
        bb = d.textbbox((0, 0), text, font=f_tick)
        tw, th = int(bb[2] - bb[0]) + 8, int(bb[3] - bb[1]) + 6
        rect = _place_label_rect(tw, th, x, y, blocked, width, height, dots, len(items) + j)
        blocked.append((rect[0], rect[1], rect[2], rect[3]))
        d.rectangle(rect, fill=(8, 12, 20, 235), outline=_ANN_HOTSPOT + (255,), width=2)
        d.text((rect[0] + 4 - bb[0], rect[1] + 3 - bb[1]), text, fill=(255, 190, 140, 255), font=f_tick)

    base_img = panel if panel.mode == "RGBA" else panel.convert("RGBA")
    return Image.alpha_composite(base_img, ov).convert("RGB")


def _annotation_frame(
    mesh: Optional[trimesh.Trimesh],
    bounds_mm: Optional[Tuple[float, float, float]],
    rot: np.ndarray,
    width: int,
    height: int,
) -> Optional[Tuple[np.ndarray, float, np.ndarray, np.ndarray]]:
    """(center, scale, grid_lo, grid_hi) exactly as framed by :func:`render_mesh_view` (None when there is no geometry)."""
    pts: List[np.ndarray] = []
    has_mesh = mesh is not None and len(getattr(mesh, "vertices", [])) > 0
    if has_mesh:
        pts.append(np.asarray(mesh.bounds, dtype=np.float32))
    grid_box: Optional[np.ndarray] = None
    if bounds_mm is not None:
        hx, hy, hz = [float(b) * 0.5 for b in bounds_mm]
        grid_box = np.array([[-hx, -hy, -hz], [hx, hy, hz]], dtype=np.float32)
        pts.append(grid_box)
    if not pts:
        return None
    stacked = np.vstack(pts)
    bmin = stacked.min(axis=0).astype(np.float32)
    bmax = stacked.max(axis=0).astype(np.float32)
    center = ((bmin + bmax) * 0.5).astype(np.float32)
    scale = _view_scale(bmin, bmax, rot, center, width, height)
    if grid_box is None:
        grid_box = np.asarray(mesh.bounds, dtype=np.float32)
    return center, float(scale), grid_box[0], grid_box[1]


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
    annotate_engineering_grid: bool = False,
    lang: str = "pl",
) -> Path:
    """Create a 2x2 CAD inspection sheet (Iso 3D, Front XZ, Side YZ, Top XY) with metrics footer.

    ``annotate_engineering_grid`` (D14, opt-in, default False = pixel-identical to the plain sheet): overlays a
    semi-transparent mm grid with adaptive pitch, end-point captions, zone labels A1.. (green, anchor/ground_contact),
    L1.. (red, load, with force arrow), K1.. (blue, keep_out/opening) and up to 3 hotspot markers HS1..HS3
    (``meta['stress_hotspots_mm']``) on the three orthographic panels, to help multimodal critics read the sheet.
    """
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    panel_w = max(160, min(4096, int(520 if panel_w is None else panel_w)))
    panel_h = max(120, min(4096, int(400 if panel_h is None else panel_h)))

    views = tuple((name, el, az) for name, (el, az) in zip(VIEWS[clean_lang(lang)], ((26.0, 38.0), (0.0, 0.0), (0.0, 90.0), (90.0, 0.0))))

    footer_h = 56
    sheet = Image.new("RGB", (panel_w * 2, panel_h * 2 + footer_h), (11, 15, 24))

    # D7: mesh preparation (colours, one-off decimation, face normals) is done once for all four views
    prepared: Optional[Dict[str, Any]] = None
    if mesh is not None and len(getattr(mesh, "faces", [])) > 0 and len(getattr(mesh, "vertices", [])) > 0:
        pts_b: List[np.ndarray] = [mesh.bounds]
        if bounds_mm is not None:
            bhx, bhy, bhz = [float(b) * 0.5 for b in bounds_mm]
            pts_b.append(np.array([[-bhx, -bhy, -bhz], [bhx, bhy, bhz]], dtype=np.float32))
        stk = np.vstack(pts_b)
        sb_min = stk.min(axis=0).astype(np.float32)
        sb_max = stk.max(axis=0).astype(np.float32)
        sb_center = ((sb_min + sb_max) * 0.5).astype(np.float32)
        best_scale = max(
            _view_scale(sb_min, sb_max, _view_rotation_matrix(el, az), sb_center, panel_w, panel_h)
            for _, el, az in views
        )
        prepared = _prepare_render_geometry(mesh, show_stress, px_per_mm=best_scale)

    ann_items: List[Dict[str, Any]] = []
    ann_hotspots: List[Tuple[float, float, float]] = []
    ann_step = 0.0
    if annotate_engineering_grid:
        ann_items, ann_hotspots = _collect_annotation_items(zones, meta)
        ext_src: List[float] = []
        if bounds_mm is not None:
            ext_src = [float(b) for b in bounds_mm]
        elif mesh is not None and len(getattr(mesh, "vertices", [])) > 0:
            ext_src = [float(b) for b in mesh.extents]
        ann_step = adaptive_grid_step_mm(max(ext_src) if ext_src else 0.0)

    def _panel(idx_view: Tuple[int, Tuple[str, float, float]]) -> Image.Image:
        _, (label, el, az) = idx_view
        img = render_mesh_view(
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
            prepared=prepared,
        )
        if annotate_engineering_grid and idx_view[0] != 0:
            try:
                rot_v = _view_rotation_matrix(el, az)
                frame = _annotation_frame(mesh, bounds_mm, rot_v, panel_w, panel_h)
                if frame is not None:
                    img = annotate_ortho_panel(
                        img, rot_v, frame[0], frame[1], frame[2], frame[3], ann_step, ann_items, ann_hotspots
                    )
            except Exception:
                pass  # annotations are best-effort; never break the sheet
        return img

    # The four views are independent; NumPy releases the GIL in the heavy array kernels, so threads overlap them.
    if prepared is not None and len(prepared["faces"]) > 20_000:
        with ThreadPoolExecutor(max_workers=min(4, len(views))) as pool:
            panels = list(pool.map(_panel, list(enumerate(views))))
    else:
        panels = [_panel(iv) for iv in enumerate(views)]
    for idx, panel in enumerate(panels):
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
    size_mm = None
    if mesh is not None and len(getattr(mesh, "vertices", [])) > 0:
        size_mm = mesh.extents
    elif bounds_mm is not None:
        size_mm = bounds_mm

    has_stress_legend = show_stress and _mesh_has_stress_colormap(mesh, m)
    bar_w = min(190, max(60, panel_w // 2))
    bar_h = 10
    bar_x0 = panel_w * 2 - bar_w - 18
    bar_y0 = panel_h * 2 + 28
    max_text_w = (bar_x0 - 26) if has_stress_legend else (panel_w * 2 - 28)

    proj_disp = project_name or "BioTopo"
    words = footer(m, len(mesh.faces) if mesh is not None else 0, size_mm, lang)
    line1_suffix = f" | {words['about']}"
    head = word("project", lang)
    line1_full = f"{head}: {proj_disp}{line1_suffix}"
    if int(draw.textbbox((0, 0), line1_full, font=font_title)[2]) > max_text_w:
        suf_w = int(draw.textbbox((0, 0), f"{head}: {line1_suffix}", font=font_title)[2])
        if max_text_w - suf_w >= 48:
            proj_fit = _fit_text_width(draw, proj_disp, font_title, max_text_w - suf_w)
            line1 = f"{head}: {proj_fit}{line1_suffix}"
        else:
            line1 = _fit_text_width(draw, line1_full, font_title, max_text_w)
    else:
        line1 = line1_full

    line2 = _fit_text_width(draw, words["strength"], font_small, max_text_w)
    draw.text((14, panel_h * 2 + 8), line1, fill=(241, 245, 249), font=font_title)
    draw.text((14, panel_h * 2 + 30), line2, fill=(148, 163, 184), font=font_small)

    if annotate_engineering_grid:
        legend = word("grid", lang).format(step=f"{ann_step:g}")
        draw.text((14, panel_h * 2 + 44), _fit_text_width(draw, legend, _ann_font(10), max_text_w), fill=(125, 211, 252), font=_ann_font(10))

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
        draw.text((bar_x0, panel_h * 2 + 10), word("scale", lang), fill=(203, 213, 225), font=font_small)

    # D7: zlib level 9 + filter search (optimize=True) cost ~0.4 s for the 1040x856 sheet (>> the whole render);
    # level 6 is ~8x faster for a file ~10% larger, with identical pixels. BIOTOP_PNG_OPTIMIZE=1 restores the old behaviour.
    if os.environ.get("BIOTOP_PNG_OPTIMIZE", "") == "1":
        sheet.save(out, format="PNG", optimize=True)
    else:
        sheet.save(out, format="PNG", compress_level=6)
    return out


def _build_zone_preview_mesh(z: Any) -> trimesh.Trimesh:
    col = _ROLE_COLORS.get(getattr(z, "role", "anchor"), (160, 180, 200))
    cx, cy, cz = [float(v) for v in z.center]
    r = max(1.0, float(z.radius))
    hr = float(z.hole_radius)
    h = max(1.0, float(z.height))

    if z.shape == "polygon" and len(getattr(z, "polygon_xy", None) or ()) >= 3:
        from biotopo.engine.precision import manifold_to_trimesh, zone_to_manifold

        m = manifold_to_trimesh(zone_to_manifold(z))
    elif z.shape == "sphere":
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


def _explicit(st: Any, key: str, frac: float) -> Optional[float]:
    """Explicit `width` / `thickness` of a stroke at `frac` of its path; None when the section comes from the radius."""
    a, b = getattr(st, f"{key}_start", None), getattr(st, f"{key}_end", None)
    if a is None and b is None:
        return None
    v0, v1 = float(a if a is not None else b), float(b if b is not None else a)
    return v0 + (v1 - v0) * frac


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
        width, thick = _explicit(st, "width", t_mid), _explicit(st, "thickness", t_mid)
        normal = getattr(st, "plane_normal", None)
        if kind == "plate" or width is not None or thick is not None:
            box = trimesh.creation.box(extents=[max(1.0, width if width is not None else rm * 2.0 * fy),
                                                max(0.8, thick if thick is not None else rm * 2.0 * fz), seg_len])
            box = box.subdivide()
            dir_v = (vec / seg_len).astype(np.float64)
            if abs(float(dir_v[2])) > 0.94:
                u_dir = np.array([1.0, 0.0, 0.0], dtype=np.float64)
            else:
                u_dir = np.cross(z_up, dir_v)
                u_dir /= max(float(np.linalg.norm(u_dir)), 1e-6)
            v_dir = np.cross(dir_v, u_dir)
            if normal is not None:
                v_n = np.asarray(normal, dtype=np.float64)
                v_n = v_n - float(v_n @ dir_v) * dir_v
                if float(np.linalg.norm(v_n)) > 1e-4:
                    v_dir = v_n / float(np.linalg.norm(v_n))
                    u_dir = np.cross(v_dir, dir_v)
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
    lang: str = "pl",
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
        project_name=f"{spec.project_name} [{word('stage1', lang)}]",
        meta=meta,
        zones=spec_eff.zones,
        strokes=spec_eff.strokes,
        panel_w=panel_w,
        panel_h=panel_h,
        bounds_mm=spec.bounding_box_mm,
        cull_backfaces=False,
        lang=lang,
    )

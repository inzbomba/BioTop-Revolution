"""Picture of a force sketch: on the left the paths of the forces, on the right the body that grew on them, with a shadow."""

from __future__ import annotations

from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

import numpy as np
import trimesh
from PIL import Image, ImageDraw

from biotopo.engine.preview_renderer import _load_font, _rasterize_triangles, _view_rotation_matrix

PAPER, INK, FLOOR = (238, 236, 231), (60, 62, 60), (226, 223, 216)
PRESS, PULL, QUIET = (222, 128, 38), (46, 134, 171), (150, 150, 146)            # compression, tension, plates
BONE = np.array([236.0, 226.0, 206.0])


def _hits(verts: np.ndarray, faces: np.ndarray, rot: np.ndarray, mid: np.ndarray, scale: float, size: Tuple[int, int], shift: Tuple[float, float]) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Number of the visible triangle per pixel (-1: none), its depth, and the points in camera axes."""
    w, h = size
    cam = (verts - mid) @ rot.T
    u, v, d = 0.5 * w + shift[0] + cam[:, 0] * scale, 0.5 * h + shift[1] - cam[:, 1] * scale, cam[:, 2]
    depth = d[faces].mean(1)
    order = np.argsort(depth)
    ids = np.arange(len(faces), dtype=np.uint32)
    col = np.stack([ids & 255, (ids >> 8) & 255, (ids >> 16) & 255], 1).astype(np.uint8)
    canvas = np.zeros((h, w, 4), np.uint8)
    _rasterize_triangles(canvas, u[faces[order]], v[faces[order]], col[order])
    num = canvas[..., 0].astype(np.int64) + (canvas[..., 1].astype(np.int64) << 8) + (canvas[..., 2].astype(np.int64) << 16)
    num[canvas[..., 3] == 0] = -1
    z = np.full((h, w), -1e30, np.float32)
    seen = num >= 0
    z[seen] = depth[num[seen]]
    return num, z, cam


def _blur(a: np.ndarray, r: int) -> np.ndarray:
    from scipy.ndimage import uniform_filter

    return uniform_filter(uniform_filter(a, r), r)


def draw_body(mesh: trimesh.Trimesh, size: Tuple[int, int], azim: float, elev: float, floor: Optional[float], frame: Tuple[np.ndarray, np.ndarray], colours: Optional[np.ndarray] = None) -> Image.Image:
    ss = 2
    w, h = size[0] * ss, size[1] * ss
    rot, mid, scale, shift = camera(frame, (w, h), azim, elev)
    v, f = np.asarray(mesh.vertices, float), np.asarray(mesh.faces)
    size_ = float(np.ptp(v, axis=0).max())
    if np.linalg.norm(v[f] - v[f[:, [1, 2, 0]]], axis=2).max() > 0.05 * size_:        # triangles are sorted by their middle: long ones would hide each other wrongly
        v, f = trimesh.remesh.subdivide_to_size(v, f, 0.04 * size_, max_iter=12)
        mesh = trimesh.Trimesh(v, f, process=True)
        v, f = np.asarray(mesh.vertices, float), np.asarray(mesh.faces)
    num, z, _cam = _hits(v, f, rot, mid, scale, (w, h), shift)
    normal = np.asarray(mesh.face_normals)
    # soft normals: the average of the neighbours hides the steps of the grid
    vn = np.zeros_like(v)
    for c in range(3):
        np.add.at(vn, f[:, c], normal * np.asarray(mesh.area_faces)[:, None])
    vn /= np.maximum(np.linalg.norm(vn, axis=1), 1e-12)[:, None]
    normal = vn[f].mean(1)
    normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-12)[:, None]
    light = np.array([-0.45, -0.55, 0.95])
    light = (np.array([[np.cos(np.radians(azim)), -np.sin(np.radians(azim)), 0], [np.sin(np.radians(azim)), np.cos(np.radians(azim)), 0], [0, 0, 1.0]]) @ light)
    light /= np.linalg.norm(light)
    # depth seen from the light
    e3 = light
    e1 = np.cross([0.0, 0.0, 1.0], e3)
    e1 /= max(np.linalg.norm(e1), 1e-9)
    e2 = np.cross(e3, e1)
    lrot = np.stack([e1, e2, e3])
    side = 1100
    pts = (v - mid) @ lrot.T
    lscale = 0.92 * side / max(float(np.ptp(pts[:, :2], axis=0).max()), 1e-9)
    lshift = (-0.5 * float(pts[:, 0].min() + pts[:, 0].max()) * lscale, 0.5 * float(pts[:, 1].min() + pts[:, 1].max()) * lscale)
    _n, lz, _c = _hits(v, f, lrot, mid, lscale, (side, side), lshift)
    tol = 3.0 / lscale + 0.004 * float(np.ptp(v, axis=0).max())

    def lit(p: np.ndarray) -> np.ndarray:
        q = (p - mid) @ lrot.T
        a = np.clip((0.5 * side + lshift[0] + q[:, 0] * lscale).astype(int), 0, side - 1)
        b = np.clip((0.5 * side + lshift[1] - q[:, 1] * lscale).astype(int), 0, side - 1)
        s = np.zeros(len(p))
        for i, j in ((0, 0), (2, 0), (-2, 0), (0, 2), (0, -2)):
            s += lz[np.clip(b + j, 0, side - 1), np.clip(a + i, 0, side - 1)] < q[:, 2] + tol
        return s / 5.0

    img = np.empty((h, w, 3), np.float32)
    img[:] = np.array(PAPER, np.float32)
    yy, xx = np.mgrid[0:h, 0:w]
    if floor is not None:                                                          # shadow on the floor
        cu, cv = (xx - 0.5 * w - shift[0]) / scale, -(yy - 0.5 * h - shift[1]) / scale
        toward = rot[2]
        base = mid + cu[..., None] * rot[0] + cv[..., None] * rot[1]
        t = (floor - base[..., 2]) / (toward[2] if abs(toward[2]) > 1e-6 else 1e-6)
        ground = base + t[..., None] * toward
        lo, hi = frame
        grow = 0.35 * float((hi - lo).max())
        on = (ground[..., 0] > lo[0] - grow) & (ground[..., 0] < hi[0] + grow) & (ground[..., 1] > lo[1] - grow) & (ground[..., 1] < hi[1] + grow)
        shade = np.ones((h, w), np.float32)
        sel = on & (num < 0)
        shade[sel] = 0.60 + 0.40 * lit(ground[sel])
        img *= _blur(shade, 7)[..., None]
    seen = num >= 0
    ids = num[seen]
    pos = v[f[ids]].mean(1)
    n = normal[ids]
    sun = np.clip(n @ light, 0.0, 1.0) * (0.25 + 0.75 * lit(pos))
    sky = 0.5 + 0.5 * n[:, 2]
    fill = np.clip(n @ rot[2], 0.0, 1.0)
    base = BONE if colours is None else colours[ids]
    shade = 0.30 + 0.24 * sky + 0.14 * fill + 0.50 * sun
    img[seen] = np.clip(base * shade[:, None], 0, 255)
    # crevices are darker: compare the depth with its neighbourhood
    zz = np.where(seen, z, np.nan)
    m = np.isfinite(zz).astype(np.float32)
    r = max(5, w // 70)
    avg = _blur(np.where(m > 0, np.nan_to_num(zz), 0.0).astype(np.float32), r) / np.maximum(_blur(m, r), 1e-3)
    occl = np.clip((avg - np.nan_to_num(zz)) * scale / r, 0.0, 1.0)
    img[seen] *= (1.0 - 0.35 * occl[seen])[:, None]
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).resize(size, Image.LANCZOS)


def camera(frame: Tuple[np.ndarray, np.ndarray], size: Tuple[int, int], azim: float, elev: float) -> Tuple[np.ndarray, np.ndarray, float, Tuple[float, float]]:
    lo, hi = frame
    rot = _view_rotation_matrix(elev, azim).astype(float)
    mid = 0.5 * (lo + hi)
    corners = np.array([[(lo, hi)[i][0], (lo, hi)[j][1], (lo, hi)[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)])
    cam = (corners - mid) @ rot.T
    span = np.ptp(cam[:, :2], axis=0)
    scale = 0.80 * min(size[0] / max(span[0], 1e-9), size[1] / max(span[1], 1e-9))
    return rot, mid, scale, (-0.5 * float(cam[:, 0].min() + cam[:, 0].max()) * scale, 0.5 * float(cam[:, 1].min() + cam[:, 1].max()) * scale)


def draw_forces(curves: Sequence[np.ndarray], force: np.ndarray, strength: np.ndarray, plates: Sequence[Any], loads: Sequence[Tuple[np.ndarray, np.ndarray]], feet: np.ndarray, size: Tuple[int, int],
                azim: float, elev: float, frame: Tuple[np.ndarray, np.ndarray], numbers: Sequence[np.ndarray] = ()) -> Image.Image:
    """`force`: sign per bar (tension positive); `strength`: 0..1, width of the line; `numbers`: whole limbs, each gets its number."""
    ss = 2
    w, h = size[0] * ss, size[1] * ss
    rot, mid, scale, shift = camera(frame, (w, h), azim, elev)

    def at(p: np.ndarray) -> List[Tuple[float, float]]:
        c = (np.atleast_2d(p) - mid) @ rot.T
        return [(0.5 * w + shift[0] + a * scale, 0.5 * h + shift[1] - b * scale) for a, b in c[:, :2]]

    im = Image.new("RGB", (w, h), PAPER)
    d = ImageDraw.Draw(im, "RGBA")
    for p in plates:
        x, y = p.outline().T
        d.polygon(at(np.stack([x, y, p.top(x, y)], 1)), fill=(*QUIET, 60), outline=(*QUIET, 220))
    order = np.argsort([float(((c - mid) @ rot[2]).mean()) for c in curves])
    for e in order:
        col = PULL if force[e] > 0 else PRESS
        width = max(3, int(round((3 + 20 * float(strength[e])) * ss / 2)))
        pts = at(curves[e])
        d.line(pts, fill=(*col, 235), width=width, joint="curve")
        for q in (pts[0], pts[-1]):
            r = 0.5 * width
            d.ellipse([q[0] - r, q[1] - r, q[0] + r, q[1] + r], fill=(*col, 235))
    for q in at(feet) if len(feet) else []:
        d.ellipse([q[0] - 9, q[1] - 9, q[0] + 9, q[1] + 9], fill=(*INK, 255))
    span = float((frame[1] - frame[0]).max())
    top = max([float(np.linalg.norm(f)) for _p, f in loads] or [1.0])
    for p, f in loads:
        s = 0.10 * span * (0.5 + 0.5 * float(np.linalg.norm(f)) / top)
        u = f / max(float(np.linalg.norm(f)), 1e-9)
        a, b = at(np.stack([p - u * s, p]))
        d.line([a, b], fill=(*INK, 150), width=4)
        q = np.array(b) - np.array(a)
        q = q / max(np.linalg.norm(q), 1e-9)
        s2 = np.array([-q[1], q[0]])
        d.polygon([tuple(b), tuple(np.array(b) - 16 * q + 7 * s2), tuple(np.array(b) - 16 * q - 7 * s2)], fill=(*INK, 200))
    font, placed = _load_font(13 * ss), []
    for n, c in enumerate(numbers, 1):                                                # where the other numbers are not
        pts = at(c)
        best = max((pts[int(f * (len(pts) - 1))] for f in (0.5, 0.38, 0.62, 0.28, 0.72)), key=lambda q: min([((q[0] - a) ** 2 + (q[1] - b) ** 2) ** 0.5 for a, b in placed] + [30.0 * ss]))
        placed.append(best)
        half = 0.5 * d.textlength(str(n), font=font) + 4 * ss
        d.rounded_rectangle([best[0] - half, best[1] - 9 * ss, best[0] + half, best[1] + 9 * ss], radius=6 * ss, fill=(*PAPER, 235), outline=(*INK, 170), width=ss)
        d.text(best, str(n), fill=INK, font=font, anchor="mm")
    return im.resize(size, Image.LANCZOS)


def sheet(rows: Sequence[Tuple[Image.Image, Image.Image, str, str]], legend: Tuple[str, str], head: str, out: Path) -> Path:
    """One row per variant: forces, body, name and a line of numbers."""
    w, h = rows[0][0].size
    top, foot = 58, 40
    im = Image.new("RGB", (2 * w, top + len(rows) * (h + 56) + foot), PAPER)
    d = ImageDraw.Draw(im)
    d.text((24, 16), head, fill=INK, font=_load_font(24))
    y = top
    for left, right, name, line in rows:
        im.paste(left, (0, y))
        im.paste(right, (w, y))
        d.text((24, y + h + 4), name, fill=INK, font=_load_font(20))
        d.text((24, y + h + 30), line, fill=(110, 110, 106), font=_load_font(15))
        y += h + 56
    x = 24
    for col, text in ((PRESS, legend[0]), (PULL, legend[1])):
        d.ellipse([x, y + 10, x + 14, y + 24], fill=col)
        d.text((x + 22, y + 8), text, fill=INK, font=_load_font(15))
        x += 40 + int(d.textlength(text, font=_load_font(15)))
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out, optimize=True)
    return out

"""Pictures of the steps of assembly for the printable guide: numpy and Pillow only, no window and no graphics card.

A real depth buffer (not a painter's order of triangles), dark lines where one part meets another or the surface folds, a
number on every part that is visible enough and an arrow in the direction of the move.
"""

from __future__ import annotations

import io
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np
from PIL import Image, ImageDraw

from biotopo.engine.preview_renderer import _load_font, _view_rotation_matrix
from biotopo.print3d.split_check import pose

SIZE = (860, 620)
OVER = 2                                   # rendered larger, then reduced: smooth edges
VIEWS = ((24.0, 38.0), (24.0, -38.0), (58.0, 38.0), (12.0, 70.0))      # elevation, azimuth; the first one is the usual view, from the front right


def light_mesh(man: mf.Manifold, limit: int = 16_000) -> np.ndarray:
    """(n, 3, 3) corners of triangles, simplified for a picture."""
    size = float(np.ptp(np.asarray(man.bounding_box()).reshape(2, 3), axis=0).max())
    for tol in (0.0, 0.0004, 0.001, 0.002, 0.004):
        if man.num_tri() <= limit:
            break
        man = man.simplify(tol * size) if tol else man
    m = man.to_mesh()
    return np.asarray(m.vert_properties, dtype=np.float64)[:, :3][np.asarray(m.tri_verts, dtype=np.int64)]


def _nearest(tri: np.ndarray, width: int, height: int) -> Tuple[np.ndarray, np.ndarray]:
    """Depth buffer: index of the nearest triangle of every pixel (-1 = none) and its depth. `tri`: (n, 3, 3) of pixel x, pixel y, depth (larger = nearer).

    Row by row: for every triangle and every row it crosses the covered span is computed, so only covered pixels cost anything.
    """
    who = np.full(width * height, -1, dtype=np.int64)
    deep = np.full(width * height, -np.inf)
    x, y, z = tri[:, :, 0], tri[:, :, 1], tri[:, :, 2]
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    top = np.maximum(np.ceil(y.min(1) - 0.5), 0).astype(np.int64)
    rows = np.minimum(np.floor(y.max(1) - 0.5), height - 1).astype(np.int64) - top + 1
    use = np.flatnonzero((np.abs(det) > 1e-9) & (rows > 0) & (x.max(1) > 0) & (x.min(1) < width))
    turn = np.sign(det)
    # inside: a_k * px + b_k * py + c_k >= 0 for the three edges
    px, py = np.roll(x, -1, 1) - x, np.roll(y, -1, 1) - y
    a, b = -py * turn[:, None], px * turn[:, None]
    c = -(a * x + b * y)
    slack = 1e-3 * (np.abs(a) + np.abs(b))                                 # no pinholes along a shared edge
    safe = np.where(np.abs(det) > 1e-9, det, 1.0)
    zx, zy = (e1[:, 2] * e2[:, 1] - e2[:, 2] * e1[:, 1]) / safe, (e2[:, 2] * e1[:, 0] - e1[:, 2] * e2[:, 0]) / safe
    part = np.cumsum(rows[use]) // 400_000
    for block in range(int(part[-1]) + 1 if len(use) else 0):
        chosen = use[part == block]
        t = np.repeat(chosen, rows[chosen])
        r = top[t] + _count(rows[chosen])
        rest = b[t] * (r + 0.5)[:, None] + c[t] + slack[t]
        with np.errstate(divide="ignore", invalid="ignore"):
            at = -rest / a[t]
        lo = np.where(a[t] > 0, at, np.where((a[t] == 0) & (rest < 0), np.inf, -np.inf)).max(1)
        hi = np.where(a[t] < 0, at, np.inf).min(1)
        first = np.maximum(np.ceil(np.clip(lo - 0.5, -1, width + 1)), 0).astype(np.int64)
        many = np.minimum(np.floor(np.clip(hi - 0.5, -2, width)), width - 1).astype(np.int64) - first + 1
        k = np.flatnonzero(many > 0)
        if not len(k):
            continue
        tt = np.repeat(t[k], many[k])
        cx, cy = np.repeat(first[k], many[k]) + _count(many[k]), np.repeat(r[k], many[k])
        depth = z[tt, 0] + zx[tt] * (cx + 0.5 - x[tt, 0]) + zy[tt] * (cy + 0.5 - y[tt, 0])
        pix = cy * width + cx
        np.maximum.at(deep, pix, depth)
        win = depth >= deep[pix]
        who[pix[win]] = tt[win]
    return who.reshape(height, width), deep.reshape(height, width)


def _count(n: np.ndarray) -> np.ndarray:
    """0, 1, .. n0-1, 0, 1, .. n1-1, ..."""
    ends = np.cumsum(n)
    return np.arange(ends[-1] if len(ends) else 0) - np.repeat(ends - n, n)


def _rgb(colour: str) -> np.ndarray:
    c = colour.lstrip("#")
    return np.array([int(c[i: i + 2], 16) for i in (0, 2, 4)], dtype=np.float64)


def _turned(tri: np.ndarray, twist: Dict[str, Any]) -> np.ndarray:
    k = np.asarray(twist["axis"], dtype=np.float64)
    k = k / np.linalg.norm(k)
    c, a = np.asarray(twist["axis_point_mm"], dtype=np.float64), -math.radians(float(twist["angle_deg"]))
    p = tri - c
    return c + p * math.cos(a) + np.cross(k, p) * math.sin(a) + k * (p @ k)[..., None] * (1.0 - math.cos(a))


def pick_view(direction: Optional[Sequence[float]]) -> int:
    """The usual view, unless the move would run almost straight at the viewer."""
    if direction is None:
        return 0
    d = np.asarray(direction, dtype=np.float64) / np.linalg.norm(direction)
    along = [abs(float(_view_rotation_matrix(e, a).astype(np.float64)[2] @ d)) for e, a in VIEWS]
    return 0 if along[0] < 0.8 else int(np.argmin(along))


def picture(parts: Dict[int, np.ndarray], colours: Dict[int, str], labels: Dict[int, str], moving: Sequence[int] = (), direction: Optional[Sequence[float]] = None,
            apart_mm: float = 0.0, twist: Optional[Dict[str, Any]] = None, motion: Optional[Dict[str, Any]] = None) -> bytes:
    """PNG of the given parts; the `moving` ones stand `apart_mm` before their place and an arrow shows the way: straight, along an arc or a screw."""
    w, h = SIZE[0] * OVER, SIZE[1] * OVER
    view = _view_rotation_matrix(*VIEWS[pick_view(direction if moving else None)]).astype(np.float64)
    d = None if direction is None else np.asarray(direction, dtype=np.float64) / np.linalg.norm(direction)
    away = pose(motion, apart_mm) if motion and d is not None and motion["kind"] != "straight" else None
    ids, blocks = [], []
    for i, tri in parts.items():
        if i in moving and d is not None:
            tri = tri @ away[:, :3].T + away[:, 3] if away is not None else (_turned(tri, twist) if twist else tri) - d * apart_mm
        ids.append(np.full(len(tri), i))
        blocks.append(tri)
    owner, tri = np.concatenate(ids), np.concatenate(blocks)
    cam = tri @ view.T
    lo, hi = cam[:, :, :2].reshape(-1, 2).min(0), cam[:, :, :2].reshape(-1, 2).max(0)
    scale = min((w * 0.88) / max(hi[0] - lo[0], 1e-6), (h * 0.88) / max(hi[1] - lo[1], 1e-6))
    mid = 0.5 * (lo + hi)
    to_px = lambda p: np.stack([w / 2 + (p[..., 0] - mid[0]) * scale, h / 2 - (p[..., 1] - mid[1]) * scale], -1)      # noqa: E731
    who, deep = _nearest(np.concatenate([to_px(cam), cam[:, :, 2:] * scale], 2), w, h)
    n = np.cross(cam[:, 1] - cam[:, 0], cam[:, 2] - cam[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    n[n[:, 2] < 0] *= -1.0
    light = 0.50 + 0.42 * np.clip(n @ np.array([-0.40, 0.62, 0.67]), 0, 1) + 0.12 * n[:, 2]
    base = {i: _rgb(colours[i]) if (not moving or i in moving) else 0.30 * _rgb(colours[i]) + 0.70 * np.array([224.0, 226.0, 222.0]) for i in parts}
    order = sorted(parts)
    rgb = np.array([base[i] for i in order])[np.searchsorted(order, owner)]
    rgb = np.clip(rgb * light[:, None], 0, 255)
    hit = who >= 0
    img = np.full((h, w, 3), 255.0)
    img[hit] = rgb[who[hit]]
    part_of = np.where(hit, owner[np.maximum(who, 0)], 0)
    normal = np.where(hit[..., None], n[np.maximum(who, 0)], 0.0)
    line = np.zeros((h, w), dtype=bool)
    for ax in (0, 1):
        a, b = (slice(None, -1), slice(None)) if ax == 0 else (slice(None), slice(None, -1)), (slice(1, None), slice(None)) if ax == 0 else (slice(None), slice(1, None))
        fold = (part_of[a] != part_of[b]) | (np.einsum("...k,...k", normal[a], normal[b]) < 0.72) & hit[a] & hit[b]
        with np.errstate(invalid="ignore"):
            fold |= hit[a] & hit[b] & (np.abs(deep[a] - deep[b]) > 14.0 * OVER)
        line[a] |= fold
        line[b] |= fold
    img[line] = 0.25 * img[line] + 0.75 * np.array([38.0, 48.0, 44.0])
    out = Image.fromarray(img.astype(np.uint8)).resize(SIZE, Image.LANCZOS)
    draw = ImageDraw.Draw(out)
    if moving and d is not None and apart_mm > 0:
        if away is None:
            _arrow(draw, to_px, view, parts, moving, d, apart_mm, twist)
        else:
            _curved_arrow(draw, to_px, view, motion, apart_mm)
    _numbers(draw, part_of[::OVER, ::OVER], labels, moving)
    buf = io.BytesIO()
    out.quantize(160, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _arrow(draw: ImageDraw.ImageDraw, to_px: Any, view: np.ndarray, parts: Dict[int, np.ndarray], moving: Sequence[int], d: np.ndarray, apart: float, twist: Optional[Dict[str, Any]]) -> None:
    pts = np.concatenate([(_turned(parts[i], twist) if twist else parts[i]).reshape(-1, 3) for i in moving])
    seat = np.asarray(twist["axis_point_mm"], dtype=np.float64) if twist else 0.5 * (pts.min(0) + pts.max(0))      # a turn goes round its axis
    a, b = (to_px((seat - d * apart * f) @ view.T) / OVER for f in (1.0, 0.0))
    way = b - a
    if float(np.linalg.norm(way)) < 14.0:
        return
    u = way / np.linalg.norm(way)
    flat = to_px((pts - d * apart) @ view.T) / OVER - a                    # the arrow starts in front of the part, not on top of it
    band = np.abs(flat @ np.array([-u[1], u[0]])) < 14.0
    front = float((flat[band] @ u).max()) if band.any() else 0.0
    a = a + u * (front + 8.0)
    b = a + u * float(np.clip(np.linalg.norm(way) - 12.0, 44.0, 150.0))
    run = b - a
    length = float(np.linalg.norm(run))
    if length < 14.0:
        return
    u = run / length
    side = np.array([-u[1], u[0]])
    head = min(26.0, 0.45 * length)
    for grow, colour in ((3.5, (255, 255, 255)), (0.0, (9, 120, 84))):
        t = 5.0 + grow
        k = b - u * head
        draw.polygon([tuple(p) for p in (a - u * grow + side * t, k + side * t, k + side * (head * 0.55 + grow * 1.4), b + u * grow * 1.8, k - side * (head * 0.55 + grow * 1.4), k - side * t, a - u * grow - side * t)], fill=colour)
    if twist:                                                              # the turn itself, drawn round its axis in space: the head shows which way
        k = np.asarray(twist["axis"], dtype=np.float64) / np.linalg.norm(twist["axis"])
        e1 = np.cross(k, [0.0, 0.0, 1.0] if abs(k[2]) < 0.9 else [1.0, 0.0, 0.0])
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(k, e1)
        mm_per_px = apart / float(np.linalg.norm(way))
        ang = math.radians(float(twist["angle_deg"]))
        th = np.linspace(-ang if abs(ang) > 0.6 else -math.copysign(0.6, ang), 0.0, 24)
        ring = seat - d * apart * 0.5 + 46.0 * mm_per_px * (np.cos(th)[:, None] * e1 + np.sin(th)[:, None] * e2)
        line = [tuple(p) for p in to_px(ring @ view.T) / OVER]
        tail, tip = np.array(line[-4]), np.array(line[-1])
        v = (tip - tail) / max(float(np.linalg.norm(tip - tail)), 1e-6)
        w = np.array([-v[1], v[0]])
        for grow, colour in ((4, (255, 255, 255)), (0, (9, 120, 84))):
            draw.line(line, fill=colour, width=5 + 2 * grow, joint="curve")
            draw.polygon([tuple(p) for p in (tip + v * (16 + grow), tip + w * (10 + grow), tip - w * (10 + grow))], fill=colour)
        draw.text((max(p[0] for p in line) + 12, line[0][1] - 10), f"{abs(float(twist['angle_deg'])):.0f}°", fill=(9, 120, 84), font=_load_font(20), stroke_width=3, stroke_fill=(255, 255, 255))



def _curved_arrow(draw: ImageDraw.ImageDraw, to_px: Any, view: np.ndarray, motion: Dict[str, Any], apart: float) -> None:
    """The way of the seam itself. A screw: a ribbon that winds round the axis, with the angle; an arc: the bow the part follows."""
    seat, travel = np.asarray(motion["seat_mm"], dtype=np.float64), float(motion["travel_mm"])
    axis = np.asarray(motion["axis"], dtype=np.float64) / np.linalg.norm(motion["axis"])
    screw = motion["kind"] == "screw"
    mm_per_px = 1.0 / max(float(np.linalg.norm(to_px((seat + [1.0, 0.0, 0.0]) @ view.T) - to_px(seat @ view.T)) / OVER), float(np.linalg.norm(to_px((seat + [0.0, 0.0, 1.0]) @ view.T) - to_px(seat @ view.T)) / OVER), 1e-6)
    side = np.cross(axis, [0.0, 0.0, 1.0] if abs(axis[2]) < 0.9 else [1.0, 0.0, 0.0])
    side /= np.linalg.norm(side)
    if screw:                                                           # drawn half-way between the parts, wide enough to be seen round the branch
        turn = 2.0 * math.pi * travel / float(motion["lead_mm"])
        radius = max(1.8 * float(motion.get("reach_mm") or 8.0), 34.0 * mm_per_px)
        middle, rise = seat + axis * 0.5 * apart, max(travel, 30.0 * mm_per_px)
        t = np.linspace(1.0, 0.0, 40)
        front = np.cross(axis, side)
        angle = turn * t - 0.5 * turn + math.atan2(float(view[2] @ front), float(view[2] @ side))      # the middle of the ribbon looks at the viewer
        line3 = middle + radius * (np.cos(angle)[:, None] * side + np.sin(angle)[:, None] * front) + (rise * (t - 0.5))[:, None] * axis
    else:
        far = max(travel, min(apart, 90.0 * mm_per_px))
        line3 = np.array([m[:, :3] @ seat + m[:, 3] for m in (pose(motion, s) for s in np.linspace(far, 0.12 * far, 32))])      # the way itself: past the arc it runs straight
    line = to_px(line3 @ view.T) / OVER
    tail, tip = line[-4], line[-1]
    v = (tip - tail) / max(float(np.linalg.norm(tip - tail)), 1e-6)
    w = np.array([-v[1], v[0]])
    for grow, colour in ((4, (255, 255, 255)), (0, (9, 120, 84))):
        draw.line([tuple(p) for p in line], fill=colour, width=7 + 2 * grow, joint="curve")
        draw.polygon([tuple(p) for p in (tip + v * (20 + grow), tip + w * (12 + grow), tip - w * (12 + grow))], fill=colour)
    if screw:
        draw.text((float(line[:, 0].max()) + 14, float(line[:, 1].mean()) - 12), f"{360.0 * travel / abs(float(motion['lead_mm'])):.0f}°", fill=(9, 120, 84), font=_load_font(22), stroke_width=3, stroke_fill=(255, 255, 255))


def _numbers(draw: ImageDraw.ImageDraw, part_of: np.ndarray, labels: Dict[int, str], moving: Sequence[int]) -> None:
    from scipy.ndimage import distance_transform_edt

    for i, text in labels.items():
        area = part_of == i
        if int(area.sum()) < 60:
            continue
        inside = distance_transform_edt(np.pad(area, 1))[1:-1, 1:-1]
        y, x = np.unravel_index(int(np.argmax(inside)), inside.shape)
        font = _load_font(24 if i in moving or not moving else 18)
        box = draw.textbbox((0, 0), text, font=font)
        draw.text((x - 0.5 * (box[0] + box[2]), y - 0.5 * (box[1] + box[3])), text, fill=(12, 24, 20), font=font, stroke_width=4, stroke_fill=(255, 255, 255))

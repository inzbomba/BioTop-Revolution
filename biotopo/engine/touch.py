"""Gardener's Touch (Dotyk Ogrodnika): direct organic sculpting of a touched member.

This module never changes forces, load cases or safety thresholds. It reuses the exact
taper, twin, boundary-preservation and neighbor-following helpers from `rounds.py` and
`thin_rounds.py` so every touch stays smooth (no right angles, no steps at joints) and
respects the safe grid/wall floor. Every touch is then rebuilt and checked as usual.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

import numpy as np

from biotopo.alive import drawn
from biotopo.engine import rounds, thin_rounds
from biotopo.engine.finish import thickness_of
from biotopo.engine.first_fit import GRID_RESERVE
from biotopo.engine.purpose import _outer
from biotopo.engine.thin_skin import thin_sheets
from biotopo.engine.topo_solver import estimate_solver_voxel_mm, joint_blend
from biotopo.models import BionicSpec, OrganicStroke

logger = logging.getLogger(__name__)
TouchAction = Literal["grow", "slim", "soften"]
SHEETS = ("shell", "wall")           # parts whose thickness is in their own data; a plate has it like a rod (`thin_skin.SHEETS` counts plates too, and a touched plate then stayed as it was)


class TouchLimitError(ValueError):
    """Raised when a touch cannot be applied safely or has already reached its limit."""

    def __init__(self, pl: str, en: str) -> None:
        super().__init__(pl)
        self.pl = pl
        self.en = en


def _project_polyline(pts: np.ndarray, q: np.ndarray) -> Tuple[float, float]:
    """Return (axis_dist, arc_t in [0, 1]) of point `q` onto polyline `pts`."""
    if len(pts) < 2:
        return float(np.linalg.norm(q - pts[0])), 0.5
    segs = np.diff(pts, axis=0)
    lens = np.linalg.norm(segs, axis=1)
    total = float(lens.sum())
    if total < 1e-9:
        return float(np.linalg.norm(q - pts[0])), 0.5
    best_d = math.inf
    best_s = 0.0
    acc = 0.0
    for a, seg, seg_len in zip(pts[:-1], segs, lens):
        if seg_len < 1e-9:
            continue
        u = float(np.clip(np.dot(q - a, seg) / (seg_len * seg_len), 0.0, 1.0))
        d = float(np.linalg.norm(q - (a + u * seg)))
        if d < best_d:
            best_d = d
            best_s = acc + u * float(seg_len)
        acc += float(seg_len)
    return best_d, float(np.clip(best_s / total, 0.0, 1.0))


def _stroke_sizes(st: OrganicStroke, t: float) -> Tuple[float, float]:
    """Approximate (thickness_mm, width_mm) at normalized position `t` along stroke."""
    r0 = float(st.radius_start or 0.0)
    r1 = float(st.radius_end or r0)
    if st.kind == "plate":
        th0 = float(st.thickness_start or st.thickness_end or 2.0 * r0 * float(st.flatten_z or 1.0))
        th1 = float(st.thickness_end or st.thickness_start or 2.0 * r1 * float(st.flatten_z or 1.0))
        w0 = float(st.width_start or st.width_end or 2.0 * r0 * float(st.flatten_y or 1.0))
        w1 = float(st.width_end or st.width_start or 2.0 * r1 * float(st.flatten_y or 1.0))
        th = (1.0 - t) * th0 + t * th1
        w = (1.0 - t) * w0 + t * w1
        return max(th, 0.1), max(w, th, 0.1)
    r = (1.0 - t) * r0 + t * r1
    fy = float(st.flatten_y or 1.0)
    fz = float(st.flatten_z or 1.0)
    if st.thickness_start is not None or st.thickness_end is not None:
        th0 = float(st.thickness_start or st.thickness_end or 2.0 * r0 * fz)
        th1 = float(st.thickness_end or st.thickness_start or 2.0 * r1 * fz)
        th = (1.0 - t) * th0 + t * th1
    else:
        th = 2.0 * r * min(fy, fz)
    if st.width_start is not None or st.width_end is not None:
        w0 = float(st.width_start or st.width_end or 2.0 * r0 * fy)
        w1 = float(st.width_end or st.width_start or 2.0 * r1 * fy)
        w = (1.0 - t) * w0 + t * w1
    else:
        w = 2.0 * r * max(fy, fz)
    return max(th, 0.1), max(w, th, 0.1)


def _distance_to_stroke(st: OrganicStroke, q: np.ndarray) -> Tuple[float, float, float]:
    """Return (skin_dist_mm, arc_t, local_width_mm) for any changeable stroke kind."""
    if st.kind == "shell" and st.shell_data:
        g = st.shell_data.get("grid") or {}
        z_mid = st.shell_data.get("z_mid_mm")
        if z_mid is not None and g.get("h_mm"):
            arr = np.asarray([[np.nan if v is None else float(v) for v in row] for row in z_mid], float)
            nx, ny = arr.shape
            x0, y0, h = float(g.get("x0_mm", 0.0)), float(g.get("y0_mm", 0.0)), float(g["h_mm"])
            xs = x0 + np.arange(nx) * h
            ys = y0 + np.arange(ny) * h
            gx, gy = np.meshgrid(xs, ys, indexing="ij")
            ok = np.isfinite(arr)
            if ok.any():
                pts = np.column_stack([gx[ok], gy[ok], arr[ok]])
                d = float(np.linalg.norm(pts - q[None, :], axis=1).min())
                thick = float(st.shell_data.get("thickness_mm") or 0.0)
                return max(0.0, d - 0.5 * thick), 0.5, max(thick, 10.0)
        return math.inf, 0.5, 10.0

    if st.kind == "wall" and st.wall_data:
        wd = st.wall_data
        o = np.asarray(wd.get("origin_mm") or (0.0, 0.0, 0.0), float)
        u = np.asarray(wd.get("u") or (1.0, 0.0, 0.0), float)
        v = np.asarray(wd.get("v") or (0.0, 0.0, 1.0), float)
        u = u / max(float(np.linalg.norm(u)), 1e-9)
        v = v / max(float(np.linalg.norm(v)), 1e-9)
        n = np.cross(u, v)
        n = n / max(float(np.linalg.norm(n)), 1e-9)
        off = q - o
        dist_n = abs(float(np.dot(off, n)))
        outline = np.asarray(wd.get("outline_uv_mm") or [], float)
        thick = float(wd.get("thickness_mm") or 0.0)
        if len(outline) >= 3:
            uv = np.array([float(np.dot(off, u)), float(np.dot(off, v))])
            lo, hi = outline.min(0), outline.max(0)
            outside = float(np.linalg.norm(np.maximum(np.maximum(lo - uv, uv - hi), 0.0)))
            return max(0.0, math.hypot(max(0.0, dist_n - 0.5 * thick), outside)), 0.5, max(thick, 10.0)
        return max(0.0, dist_n - 0.5 * thick), 0.5, max(thick, 10.0)

    pts = np.asarray(st.points, float)
    if len(pts) < 2:
        return math.inf, 0.5, 10.0

    if st.kind == "plate":
        # Oriented ribbon distance: keep a wide seat from stealing clicks on legs below it.
        n = np.asarray(st.plane_normal if st.plane_normal is not None else (0.0, 0.0, 1.0), float)
        n = n / max(float(np.linalg.norm(n)), 1e-9)
        segs = np.diff(pts, axis=0)
        lens = np.linalg.norm(segs, axis=1)
        total = float(lens.sum()) or 1.0
        best_skin = math.inf
        best_t = 0.5
        best_w = 10.0
        acc = 0.0
        for i, (a, seg, seg_len) in enumerate(zip(pts[:-1], segs, lens)):
            if seg_len < 1e-9:
                continue
            u = float(np.clip(np.dot(q - a, seg) / (seg_len * seg_len), 0.0, 1.0))
            t = float(np.clip((acc + u * float(seg_len)) / total, 0.0, 1.0))
            th, w = _stroke_sizes(st, t)
            c = a + u * seg
            off = q - c
            n_off = abs(float(np.dot(off, n)))
            tang = seg / float(seg_len)
            lat = np.cross(n, tang)
            lat_len = float(np.linalg.norm(lat))
            if lat_len > 1e-6:
                lat_off = abs(float(np.dot(off, lat / lat_len)))
                along_over = 0.0
            else:
                lat_off = float(np.linalg.norm(off - np.dot(off, n) * n))
                along_over = 0.0
            # Include slight overshoot beyond segment ends using radial distance
            raw_end = float(np.linalg.norm(off - np.dot(off, n) * n))
            if (i == 0 and u <= 0.0) or (i == len(segs) - 1 and u >= 1.0):
                along_over = max(0.0, math.hypot(raw_end, 0.0) - max(lat_off, 0.5 * w))
            d_n = max(0.0, n_off - 0.5 * th)
            d_lat = max(0.0, lat_off - 0.5 * w)
            skin = math.sqrt(d_n * d_n + d_lat * d_lat + along_over * along_over)
            if skin < best_skin:
                best_skin = skin
                best_t = t
                best_w = w
            acc += float(seg_len)
        return best_skin, best_t, best_w

    axis_d, t = _project_polyline(pts, q)
    th, w = _stroke_sizes(st, t)
    return max(0.0, axis_d - 0.5 * max(th, w)), t, max(th, w)


def _alike(a: OrganicStroke, b: OrganicStroke) -> bool:
    """Do two parts differ only by crumbs (a rounded coordinate), read from the same end or from the other one?"""
    if a.kind != b.kind or len(a.points) != len(b.points):
        return False

    def told(st: OrganicStroke, back: bool) -> Tuple[np.ndarray, np.ndarray]:
        p = np.asarray(st.points, float)[:: -1 if back else 1]
        ends = [[float(v or 0.0) for v in row] for row in ((st.radius_start, st.thickness_start, st.width_start), (st.radius_end, st.thickness_end, st.width_end))]
        return np.r_[np.hypot(p[:, 0], p[:, 1]), p[:, 2], np.linalg.norm(np.diff(p, axis=0), axis=1)], np.asarray(ends[::-1] if back else ends)

    where, ends = told(a, False)
    return any(float(np.abs(where - w).max()) <= 0.3 and float(np.abs(ends - e).max()) <= 0.06 for w, e in (told(b, False), told(b, True)))


def _twin_groups(spec: BionicSpec, parts: Sequence[OrganicStroke]) -> List[List[Tuple[OrganicStroke, bool]]]:
    """Twins as the rounds see them, except that two halves of one group split by the rounding of a coordinate are one group again."""
    groups = thin_rounds._twins(spec, parts) if thin_sheets(spec) else rounds.twins(parts)
    out: List[List[Tuple[OrganicStroke, bool]]] = []
    for group in groups:
        first, turned = group[0]
        same = next((g for g in out if first.kind not in SHEETS and _alike(g[0][0], first)), None)
        if same is None:
            out.append(list(group))
            continue
        head, head_turned = same[0]
        p, q = np.asarray(head.points, float), np.asarray(first.points, float)
        rz = lambda v: np.c_[np.hypot(v[:, 0], v[:, 1]), v[:, 2]]  # noqa: E731
        back = float(np.abs(rz(p) - rz(q)).max()) > float(np.abs(rz(p) - rz(q[::-1])).max())
        flip = turned != (head_turned != back)
        same.extend((st, t != flip) for st, t in group)
    return out


def twin_names(spec: BionicSpec) -> List[List[str]]:
    """Names of parts that a touch changes together; the screen counts them from here, so that it says what the program does."""
    if spec.external_body is not None:
        return []
    return [[st.name for st, _back in g] for g in _twin_groups(spec, rounds.changeable(spec)) if len(g) > 1]


def _move_alike(targets: Sequence[Tuple[OrganicStroke, bool]], changed: Dict[str, Dict[str, Any]]) -> None:
    """Twins stay twins. The outer size is a box, so on a round thing only the copies that stand by its sides are pushed inwards; then every copy
    goes inwards as far as the one that had to go the furthest. Where the copies moved alike already (four legs of a chair) nothing changes."""
    rows = []
    for st, back in targets:
        if st.kind != "spine" or st.name not in changed:
            return
        way = -1 if back else 1
        p, q = (np.asarray(v, float)[::way] for v in (st.points, changed[st.name]["points"]))
        far = np.hypot(p[:, 0], p[:, 1])
        out = p[:, :2] / np.maximum(far, 1e-9)[:, None]
        rows.append((st.name, way, p, out, np.einsum("ij,ij->i", (q - p)[:, :2], out), (q - p)[:, 2], np.linalg.norm(q - p, axis=1)))
    if len(rows) < 2 or float(np.ptp(np.array([r[6] for r in rows]), axis=0).max()) <= 0.05:
        return
    inwards, up = np.array([r[4] for r in rows]), np.array([r[5] for r in rows])
    k = np.arange(inwards.shape[1])
    d, dz = inwards[np.abs(inwards).argmax(0), k], up[np.abs(up).argmax(0), k]
    for name, way, p, out, *_ in rows:
        q = p + np.c_[out * d[:, None], dz]
        changed[name]["points"] = [tuple(round(float(v), 3) for v in x) for x in q[::way]]


def locate_touch(spec: BionicSpec, at_mm: Sequence[float]) -> Dict[str, Any]:
    """Identify the organic member and normalized position `t in [0, 1]` at point `at_mm`."""
    if spec.external_body is not None:
        return {"editable": False, "can_soften": False, "reason": "external", "stroke": None, "t": 0.5, "thickness_mm": None, "twins": [], "me_turned": False}
    parts = rounds.changeable(spec)
    if not parts:
        return {"editable": False, "can_soften": True, "reason": "no_strokes", "stroke": None, "t": 0.5, "thickness_mm": None, "twins": [], "me_turned": False}

    q = np.asarray(at_mm, float)
    best: Optional[Tuple[float, OrganicStroke, float, float]] = None
    for st in parts:
        skin, t, wide = _distance_to_stroke(st, q)
        if best is None or skin < best[0]:
            best = (skin, st, t, wide)

    if best is None:
        return {"editable": False, "can_soften": True, "reason": "no_strokes", "stroke": None, "t": 0.5, "thickness_mm": None, "twins": [], "me_turned": False}

    skin, stroke, t, wide = best
    if skin > max(18.0, 0.45 * wide):
        return {"editable": False, "can_soften": True, "reason": "too_far", "stroke": None, "t": 0.5, "thickness_mm": None, "twins": [], "me_turned": False}

    groups = _twin_groups(spec, parts)
    my_group: List[Tuple[OrganicStroke, bool]] = [(stroke, False)]
    me_turned = False
    for group in groups:
        for st, turned in group:
            if st.name == stroke.name:
                my_group = group
                me_turned = turned
                break

    if stroke.kind in SHEETS:
        thick = float((stroke.shell_data or stroke.wall_data or {}).get("thickness_mm") or 0.0) or None
    else:
        th_info = thickness_of(stroke)
        thick = float(th_info[0]) if th_info else _stroke_sizes(stroke, t)[0]

    return {
        "editable": True,
        "can_soften": True,
        "reason": None,
        "stroke": stroke,
        "t": round(t, 3),
        "thickness_mm": None if thick is None else round(thick, 2),
        "twins": my_group,
        "me_turned": me_turned,
    }


def _place_words(t: float) -> Tuple[str, str]:
    if t <= 0.3:
        return "przy początku", "near one end"
    if t >= 0.7:
        return "przy końcu", "near the far end"
    return "pośrodku", "in the middle"


def _scale_sheet(st: OrganicStroke, k: float) -> Dict[str, Any]:
    d = st.model_dump(mode="json", exclude_none=True)
    if st.kind == "shell" and d.get("shell_data") is not None:
        d["shell_data"]["thickness_mm"] = round(float(d["shell_data"]["thickness_mm"]) * k, 3)
    elif st.kind == "wall" and d.get("wall_data") is not None:
        d["wall_data"]["thickness_mm"] = round(float(d["wall_data"]["thickness_mm"]) * k, 3)
    return d


def _soften_spec(spec: BionicSpec, strength: float) -> Tuple[BionicSpec, Dict[str, Any]]:
    new_spec = spec.model_copy(deep=True)
    voxel_mm = float(estimate_solver_voxel_mm(spec))
    is_drawn = drawn(spec)

    if is_drawn:
        cur_jb = float(joint_blend(spec, voxel_mm))
        base_jb = float(spec.bionic.joint_blend_mm) if spec.bionic.joint_blend_mm is not None else cur_jb
        parts = rounds.changeable(spec)
        thick_vals = []
        for st in parts:
            if st.kind in SHEETS:
                thick_vals.append(float((st.shell_data or st.wall_data or {}).get("thickness_mm") or 0.0))
            else:
                info = thickness_of(st)
                if info:
                    thick_vals.append(float(info[0]))
        med_t = float(np.median([v for v in thick_vals if v > 0])) if thick_vals else 14.0
        jb_cap = min(40.0, max(12.0, 0.9 * med_t, base_jb * rounds.MOST_ROUND * 1.5))
        new_jb = min(jb_cap, max(cur_jb + 1.2 * strength, cur_jb * (1.0 + 0.35 * strength)))

        cur_obr = float(spec.bionic.organic_blend_radius)
        obr_cap = min(60.0, max(18.0, cur_obr * rounds.MOST_ROUND))
        new_obr = min(obr_cap, cur_obr * (1.0 + 0.25 * strength))

        if new_jb <= cur_jb * 1.02 and new_obr <= cur_obr * 1.02:
            raise TouchLimitError(
                "Przejścia w tym projekcie są już maksymalnie łagodne.",
                "The joints in this project are already as soft as safely allowed.",
            )
        new_spec.bionic.joint_blend_mm = round(new_jb, 2)
        new_spec.bionic.organic_blend_radius = round(new_obr, 2)
        # Keep mattheck_bio_fillet untouched on drawn bodies so ground_contact feet do not flare into lumps.
        return new_spec, {
            "action": "soften",
            "stroke": None,
            "t": None,
            "changed": ["joint_blend_mm", "organic_blend_radius"],
            "pl": f"Złagodzono przejścia między częściami (promień {round(cur_jb, 1)} → {round(new_jb, 1)} mm).",
            "en": f"Softened transitions between parts (radius {round(cur_jb, 1)} → {round(new_jb, 1)} mm).",
        }

    # Non-stroke bodies (SIMP, force_form, dome without drawn strokes)
    cur_obr = float(spec.bionic.organic_blend_radius)
    obr_cap = min(250.0, max(24.0, cur_obr * rounds.MOST_ROUND))
    new_obr = min(obr_cap, max(cur_obr + 3.0 * strength, cur_obr * (1.0 + 0.35 * strength)))

    cur_fillet = float(getattr(spec.bionic, "mattheck_bio_fillet", 0.0) or 0.0)
    new_fillet = min(1.0, round(max(cur_fillet + 0.22 * strength, 0.30), 2))

    if new_obr <= cur_obr * 1.02 and new_fillet <= cur_fillet + 0.01:
        raise TouchLimitError(
            "Przejścia w tej bryle są już maksymalnie łagodne.",
            "The transitions in this body are already as soft as safely allowed.",
        )
    new_spec.bionic.organic_blend_radius = round(new_obr, 2)
    new_spec.bionic.mattheck_bio_fillet = new_fillet
    return new_spec, {
        "action": "soften",
        "stroke": None,
        "t": None,
        "changed": ["organic_blend_radius", "mattheck_bio_fillet"],
        "pl": f"Złagodzono przejścia całej bryły (promień {round(cur_obr, 1)} → {round(new_obr, 1)} mm).",
        "en": f"Softened transitions of the whole body (radius {round(cur_obr, 1)} → {round(new_obr, 1)} mm).",
    }


def apply_touch(
    spec: BionicSpec,
    at_mm: Sequence[float],
    action: TouchAction,
    *,
    with_twins: bool = True,
    strength: float = 1.0,
    bounds: Optional[Any] = None,
) -> Tuple[BionicSpec, Dict[str, Any]]:
    """Apply a single organic touch (`grow`, `slim`, `soften`) and return `(new_spec, summary)`."""
    if spec.external_body is not None:
        raise TouchLimitError(
            "Bryły z pliku nie można rzeźbić dotykiem — jej kształt zostaje taki, jaki wczytałeś.",
            "A body loaded from a file cannot be sculpted by touch — its shape stays as loaded.",
        )
    strength = float(max(0.25, min(2.0, strength)))

    if action == "soften":
        return _soften_spec(spec, strength)

    loc = locate_touch(spec, at_mm)
    if not loc["editable"] or loc["stroke"] is None:
        if loc["reason"] == "too_far":
            raise TouchLimitError(
                "Nie udało się przypisać tego punktu do konkretnej gałęzi lub płyty. Możesz złagodzić przejścia całej bryły.",
                "Could not match this spot to a specific branch or plate. You can still soften the whole body's transitions.",
            )
        raise TouchLimitError(
            "Ta bryła nie składa się z gałęzi ani płyt do bezpośredniego pogrubiania — możesz za to złagodzić przejścia.",
            "This body is not made of touch-editable branches or plates — you can still soften its transitions.",
        )

    me: OrganicStroke = loc["stroke"]
    t = float(loc["t"])
    me_turned = bool(loc["me_turned"])
    share_canon = (1.0 - t) if me_turned else t
    targets: List[Tuple[OrganicStroke, bool]] = list(loc["twins"]) if with_twins else [(me, me_turned)]

    is_thin = thin_sheets(spec)
    voxel_mm = float(estimate_solver_voxel_mm(spec))
    model_scale = float(spec.loads.model_scale or 1.0)
    parts = rounds.changeable(spec)
    by_name = {st.name: st for st in parts}

    todo_ends: Dict[str, Tuple[float, float]] = {}
    follow: Dict[str, Tuple[float, float]] = {}
    followed: List[List[Tuple[OrganicStroke, bool]]] = []
    sheet_scales: Dict[str, float] = {}

    if action == "grow":
        k_req = min(rounds.MOST_THICK, 1.0 + 0.25 * strength)
        if me.kind in SHEETS:
            for st, _back in targets:
                sheet_scales[st.name] = k_req
        else:
            a, b = rounds._taper(k_req, share_canon)
            for st, back in targets:
                todo_ends[st.name] = (b, a) if back else (a, b)
            # Meeting rods follow by half so joints stay smooth with zero step.
            for name, ks in list(todo_ends.items()):
                cur = by_name[name]
                if cur.kind == "plate":
                    continue
                for end, k in zip(rounds._ends(cur), ks):
                    for other in parts:
                        if other.name in todo_ends or other.kind in ("plate", *SHEETS):
                            continue
                        for i, q in enumerate(rounds._ends(other)):
                            if float(np.linalg.norm(q - end)) <= max(3.0, 0.6 * float(cur.radius_start or 10.0)):
                                was = list(follow.get(other.name, (1.0, 1.0)))
                                was[i] = max(was[i], 1.0 + 0.5 * (k - 1.0))
                                follow[other.name] = (was[0], was[1])
            if with_twins:                                           # one leg of three may not follow alone: its twins go with it
                for group in _twin_groups(spec, parts):
                    ks = [follow[st.name][::-1] if back else follow[st.name] for st, back in group if st.name in follow]
                    if ks and not any(st.name in todo_ends for st, _back in group):
                        both = (max(k[0] for k in ks), max(k[1] for k in ks))
                        follow.update({st.name: both[::-1] if back else both for st, back in group})
                        followed.append(group)
    elif action == "slim":
        k_raw = max(rounds.LEAST_SLIM, 1.0 - 0.14 * strength)
        if me.kind in SHEETS:
            cur_mm = float((me.shell_data or me.wall_data or {}).get("thickness_mm") or 0.0)
            floor_mm = thin_rounds.least_mm(spec, me) / max(model_scale, 1e-6)
            k = max(k_raw, floor_mm / max(cur_mm, 1e-6))
            if k >= 0.99:
                raise TouchLimitError(
                    "Ta ściana lub dach jest już na minimalnej bezpiecznej grubości.",
                    "This wall or roof is already at its minimum safe thickness.",
                )
            for st, _back in targets:
                sheet_scales[st.name] = k
        else:
            info = thickness_of(me)
            if not info:
                raise TouchLimitError(
                    "Nie udało się odczytać grubości tej części.",
                    "Could not read the thickness of this part.",
                )
            cur_mm, cells = info
            floor_mm = max(GRID_RESERVE * cells * voxel_mm, float(spec.bionic.min_wall_mm or 0.0))
            if is_thin:
                floor_mm = max(floor_mm, thin_rounds.least_mm(spec, me) / max(model_scale, 1e-6))
            k = max(k_raw, floor_mm / max(cur_mm, 1e-6))
            if k >= 0.99:
                raise TouchLimitError(
                    f"Ta część jest już przy bezpiecznej minimalnej grubości ({round(cur_mm, 1)} mm).",
                    f"This part is already at its minimum safe thickness ({round(cur_mm, 1)} mm).",
                )
            # Slightly deeper slimming near touched end while keeping the opposite end gently supported.
            a, b = rounds._taper(k, share_canon)
            a = max(a, floor_mm / max(cur_mm, 1e-6))
            b = max(b, floor_mm / max(cur_mm, 1e-6))
            for st, back in targets:
                todo_ends[st.name] = (b, a) if back else (a, b)
    else:
        raise TouchLimitError(f"Nieznana akcja dotyku: {action}", f"Unknown touch action: {action}")

    # Apply updated strokes onto a deep copy of spec.
    if bounds is not None:
        lo, hi = np.asarray(bounds, float)
    else:
        lo, hi = _outer(spec.strokes)
    faces = rounds._faces(spec)

    changed_map: Dict[str, Dict[str, Any]] = {}
    for name, k in sheet_scales.items():
        changed_map[name] = _scale_sheet(by_name[name], k)
    for name, ends in {**follow, **todo_ends}.items():
        st = by_name[name]
        push = rounds._push_on(spec, st) if st.kind == "plate" else None
        changed_map[name] = rounds._changed(st, ends, lo, hi, push, faces)

    for group in [targets, *followed]:
        _move_alike(group, changed_map)

    new_spec = spec.model_copy(deep=True)
    new_spec.strokes = [
        OrganicStroke.model_validate(changed_map[st.name]) if st.name in changed_map else st
        for st in new_spec.strokes
    ]

    touched_names = list(sheet_scales.keys()) + list(todo_ends.keys())
    who = rounds._people(touched_names)
    pos_pl, pos_en = _place_words(t)
    pct = round(100.0 * abs(max(
        [abs(k - 1.0) for k in sheet_scales.values()]
        + [max(abs(a - 1.0), abs(b - 1.0)) for a, b in todo_ends.values()],
        default=0.0,
    )))
    if action == "grow":
        pl = f"Dołożono tkanki: {who} ({pos_pl}, do +{pct}%)."
        en = f"Added tissue: {who} ({pos_en}, up to +{pct}%)."
    else:
        pl = f"Odchudzono: {who} ({pos_pl}, do −{pct}%)."
        en = f"Slimmed: {who} ({pos_en}, up to −{pct}%)."

    return new_spec, {
        "action": action,
        "stroke": me.name,
        "t": round(t, 3),
        "changed": sorted(changed_map.keys()),
        "followers": sorted(follow.keys()),
        "pl": pl,
        "en": en,
    }

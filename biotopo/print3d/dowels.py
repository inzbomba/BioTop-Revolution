"""Loose dowels: what the finished parts need, measured in their holes, and the words that go with it.

A hole is known by a point in the middle of the seam and its direction. Size and length are read from the finished parts, never from the settings.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence, Tuple

import manifold3d as mf
import numpy as np

Hole = Tuple[np.ndarray, np.ndarray]


def _first(parts: Sequence[mf.Manifold], p: np.ndarray, d: np.ndarray, far: float) -> Tuple[float, int]:
    """(distance to the nearest wall from `p` along `d`, which part it belongs to)."""
    best, who = math.inf, 0
    for i, m in enumerate(parts, start=1):
        hit = m.ray_cast(p.tolist(), (p + far * d).tolist())
        if hit:
            near = float(np.linalg.norm(np.asarray(hit[0].position) - p))
            if near < best:
                best, who = near, i
    return best, who


def measure(parts: Sequence[mf.Manifold], holes: Sequence[Hole]) -> List[Dict[str, Any]]:
    """[{parts: [a, b], hole_diameter_mm, hole_length_mm, depths_mm, dowel_diameter_mm, dowel_length_mm, at_mm}] for holes that really are there."""
    out: List[Dict[str, Any]] = []
    for p, d in holes:
        p, d = np.asarray(p, dtype=np.float64), np.asarray(d, dtype=np.float64) / np.linalg.norm(d)
        (back, a), (front, b) = _first(parts, p, -d, 200.0), _first(parts, p, d, 200.0)
        if not a or not b or a == b:
            continue
        e = np.cross(d, np.eye(3)[int(np.argmin(np.abs(d)))])
        e /= np.linalg.norm(e)
        f = np.cross(d, e)
        wide = [_first(parts, p + t * d, math.cos(w) * e + math.sin(w) * f, 50.0)[0] for t in (-0.7 * back, 0.7 * front) for w in np.linspace(0.0, 2.0 * math.pi, 24, endpoint=False)]
        size = 2.0 * min(wide)
        if not 1.0 <= size <= 40.0:
            continue
        out.append({"parts": sorted((a, b)), "hole_diameter_mm": round(size, 1), "hole_length_mm": round(back + front, 1), "depths_mm": {str(a): round(back, 1), str(b): round(front, 1)},
                    "dowel_diameter_mm": math.floor(2.0 * (size - 0.15)) / 2.0, "dowel_length_mm": float(max(1, math.floor(back + front - 0.9))), "at_mm": [round(float(v), 2) for v in p]})
    return out


def needed(found: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The shopping list: equal dowels counted together."""
    keys = ("dowel_diameter_mm", "dowel_length_mm", "hole_diameter_mm", "hole_length_mm")
    rows: Dict[Tuple[float, ...], int] = {}
    for h in found:
        k = tuple(h[q] for q in keys)
        rows[k] = rows.get(k, 0) + 1
    return [{"count": n, **dict(zip(keys, k))} for k, n in sorted(rows.items())]


def _n(v: float, pl: bool) -> str:
    return f"{v:g}".replace(".", ",") if pl else f"{v:g}"


def _list(rows: Sequence[Dict[str, Any]], pl: bool) -> str:
    if pl:
        return "; ".join(f"{r['count']} szt., średnica {_n(r['dowel_diameter_mm'], pl)} mm, długość najwyżej {_n(r['dowel_length_mm'], pl)} mm" for r in rows)
    return "; ".join(f"{r['count']} pcs, {_n(r['dowel_diameter_mm'], pl)} mm in diameter, at most {_n(r['dowel_length_mm'], pl)} mm long" for r in rows)


def list_text(found: Sequence[Dict[str, Any]]) -> Dict[str, str]:
    """What to prepare before the assembly."""
    rows = needed(found)
    holes_pl = "; ".join(f"średnica {_n(r['hole_diameter_mm'], True)} mm, razem w obu częściach {_n(r['hole_length_mm'], True)} mm długości" for r in rows)
    holes_en = "; ".join(f"{_n(r['hole_diameter_mm'], False)} mm in diameter, {_n(r['hole_length_mm'], False)} mm long in both parts together" for r in rows)
    return {"pl": f"Przygotuj kołki, bo w paczce ich nie ma: {_list(rows, True)}. Otwory: {holes_pl}. Kołek ustawia części i ułatwia składanie, a wiąże je klej, więc klej jest zalecany. Bez kołków części też się złożą.",
            "en": f"Prepare the dowels, they are not in the package: {_list(rows, False)}. Holes: {holes_en}. A dowel lines the parts up and makes assembly easier, the glue binds them, so glue is advised. The parts also go together without dowels."}


def tell_steps(steps: Sequence[Dict[str, Any]], found: Sequence[Dict[str, Any]]) -> None:
    """Every step that closes a hole gets its dowels: the numbers in `dowels` and one sentence in `text`."""
    for st in steps:
        moving, fixed = set(st["moving"]), set(st["fixed"])
        here = [h for h in found if (h["parts"][0] in moving and h["parts"][1] in fixed) or (h["parts"][1] in moving and h["parts"][0] in fixed)]
        if not here:
            continue
        rows = needed(here)
        into = ", ".join(map(str, sorted({i for h in here for i in h["parts"]} & fixed)))
        several = "," in into
        st["dowels"] = rows
        st["text"] = {"pl": f"{st['text']['pl']} Przed złożeniem włóż kołki w otwory {'w częściach' if several else 'w części'} {into}: {_list(rows, True)}.",
                      "en": f"{st['text']['en']} Before closing, put the dowels into the holes in {'parts' if several else 'part'} {into}: {_list(rows, False)}."}


def note_parts(meta: Sequence[Dict[str, Any]], found: Sequence[Dict[str, Any]]) -> None:
    """Rows of the parts remember their holes: the guide and the screen read them from there."""
    for m in meta:
        own = [h for h in found if int(m["index"]) in h["parts"]]
        if own:
            m["dowel_holes"] = own


def of_parts(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every hole once, from the rows of the parts."""
    seen: Dict[Tuple[float, ...], Dict[str, Any]] = {}
    for r in rows:
        for h in r.get("dowel_holes") or []:
            seen.setdefault(tuple(h["at_mm"]), h)
    return list(seen.values())


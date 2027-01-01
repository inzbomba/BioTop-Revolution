"""The list of the critic carried out by the program: exact changes of named parts, in seconds and without another call to an AI.

Why (trial with a real AI, 29 December 2026): the critic gave exact coordinates and radii, then the designer wrote the WHOLE project anew for 5 to 7
minutes and changed on the way what nobody had asked for. Here every action touches only its part and the twins of that part; all other parts, the
forces, the supports and the settings stay to the letter. An action that cannot be done, or would spoil the body, is left out and named.

This module never judges strength: the body is built and checked afterwards as always. The factors of the last check only hold back what is plainly
wrong, e.g. slimming the weakest part.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np

from biotopo.engine import lightness, rounds, thin_rounds
from biotopo.engine.finish import thickness_of
from biotopo.engine.first_fit import GRID_RESERVE
from biotopo.engine.flowing import _along, _curve
from biotopo.engine.purpose import _outer
from biotopo.engine.spot_zoom import _sizes
from biotopo.engine.thin_skin import thin_sheets
from biotopo.engine.topo_solver import _eval_stroke_direct, _stroke_samples, estimate_solver_voxel_mm, zone_sdf
from biotopo.engine.touch import TouchLimitError, _scale_sheet, _soften_spec, _twin_groups
from biotopo.models import BionicSpec, OrganicStroke
from biotopo.notices import pl_num

SHEETS = ("shell", "wall")                                          # parts whose thickness is in their own data; a plate has it like a rod
MOST = 8                                                             # actions in one list
DEEPEST, THICKEST = 0.55, 1.6                                        # of the thickness of a part, in one action
SLIM_FROM, SPARE_AFTER = lightness.USE.slim_from, lightness.USE.slim_to      # times the need: from where a part may be slimmed and to what. The same as in `lightness`, so what the program has slimmed already is not slimmed again
CARRIES = 1.3                                                        # a part below this many times the need carries too much to be taken away
CALM = 0.8                                                           # parts count as joined when their skins overlap: the axis of one lies at most this share of its radius outside the skin of the other
JOINED = 0.92                                                        # the same for an end, which is round and flows into the part beside it
DO = {"slim": "slim", "odchudz": "slim", "odchudź": "slim", "thin": "slim", "thicken": "thicken", "pogrub": "thicken", "grow": "thicken", "ends": "ends", "radii": "ends", "konce": "ends", "końce": "ends", "taper": "ends",
      "move": "move", "przesun": "move", "przesuń": "move", "axis": "move", "remove": "remove", "usun": "remove", "usuń": "remove", "delete": "remove", "add": "add", "dodaj": "add", "soften": "soften", "zlagodz": "soften",
      "złagodź": "soften", "blend": "soften", "plate": "plate", "plyta": "plate", "płyta": "plate", "opening": "opening", "otwor": "opening", "otwór": "opening", "undo": "undo", "cofnij": "undo"}
_SOLID = ("spine", "plate", "ring", *SHEETS)


class Refused(ValueError):
    """An action the program does not do; the words go to the user and to the critic."""

    def __init__(self, pl: str, en: str) -> None:
        super().__init__(pl)
        self.pl, self.en = pl, en


# ------------------------------------------------------------------------------------------------ reading the list
def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return None
    try:
        x = float(str(v).replace(",", ".").replace("%", "").strip()) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _point(v: Any) -> Optional[List[float]]:
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        return None
    q = [_num(x) for x in v]
    return None if any(x is None or abs(x) > 1e6 for x in q) else [float(x) for x in q]                                       # type: ignore[arg-type]


NUMBERS = ("percent", "radius_start", "radius_end", "flatten_z", "thickness", "width_start", "width_end", "corner_mm")


def clean(raw: Any) -> List[Dict[str, Any]]:
    """The list as the program reads it: known actions, numbers that are numbers, at most `MOST`. What cannot be read at all is dropped here."""
    out: List[Dict[str, Any]] = []
    for q in raw if isinstance(raw, list) else []:
        if not isinstance(q, dict):
            continue
        do = DO.get(str(q.get("do") or q.get("action") or "").strip().lower())
        part = str(q.get("part") or q.get("name") or "").strip()[:80]
        if do is None or not part and do != "soften":
            continue
        row: Dict[str, Any] = {"do": do, "part": part, "why": str(q.get("why") or "").strip()[:240]}
        for key in NUMBERS:
            v = _num(q.get(key))
            if v is not None:
                row[key] = abs(v) if key == "percent" else v
        for key in ("from", "to"):
            v = _point(q.get(key))
            if v is not None:
                row[key] = v
        pts = [_point(p) for p in q["points"]] if isinstance(q.get("points"), list) else []
        if pts and all(p is not None for p in pts):
            row["points"] = pts[:12]
        moves = [{"from": _point(m.get("from")), "to": _point(m.get("to"))} for m in q["moves"] if isinstance(m, dict)] if isinstance(q.get("moves"), list) else []
        if do == "move" and not moves and "from" in row and "to" in row:
            moves = [{"from": row["from"], "to": row["to"]}]
        moves = [m for m in moves if m["from"] is not None and m["to"] is not None]
        if moves:
            row["moves"] = moves[:12]
        if q.get("alone") is True:
            row["alone"] = True
        if q.get("free_end") is True:
            row["free_end"] = True
        out.append(row)
    return out[:MOST]


# ------------------------------------------------------------------------------------------------ how the parts hang together
def _drawn(st: OrganicStroke) -> Tuple[np.ndarray, np.ndarray]:
    """Points on the axis (of a plate also across it) and the half thickness there."""
    if st.kind in SHEETS or not st.points:
        return np.zeros((0, 3)), np.zeros(0)
    if st.kind == "ring":
        c, n = np.asarray(st.points[0], float), np.asarray(st.points[1] if len(st.points) > 1 else (0.0, 0.0, 1.0), float)
        n = n / max(float(np.linalg.norm(n)), 1e-9)
        u = np.cross(n, (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0))
        u = u / np.linalg.norm(u)
        a = np.linspace(0.0, 2.0 * math.pi, 24, endpoint=False)[:, None]
        return c + float(st.radius_start) * (np.cos(a) * u + np.sin(a) * np.cross(n, u)), np.full(24, float(st.radius_end))
    if len(st.points) < 2:
        return np.asarray(st.points, float), np.array([float(st.radius_start)])
    p = _curve(st.points, max(1, 32 // (len(st.points) - 1)))
    s = np.linspace(0.0, 1.0, len(p))
    pick = np.unique(np.linspace(0, len(p) - 1, min(len(p), 40)).round().astype(int))                 # both ends are always among them
    p, s = p[pick], s[pick]
    size = np.array([_sizes(st, float(k)) for k in s])
    if st.kind != "plate":
        return p, 0.5 * size[:, 0]
    n = np.asarray(st.plane_normal if st.plane_normal is not None else (0.0, 0.0, 1.0), float)
    side = np.cross(n, np.gradient(p, axis=0))
    side = side / np.maximum(np.linalg.norm(side, axis=1, keepdims=True), 1e-9)
    rows = [p + k * size[:, 1:2] * side for k in (0.0, -0.4, -0.2, 0.2, 0.4)]
    return np.vstack(rows), np.tile(0.5 * size[:, 0], 5)


def _gaps(st: OrganicStroke, q: np.ndarray) -> np.ndarray:
    g = np.asarray(q, np.float32)
    X, Y, Z = (g[:, k].reshape(-1, 1, 1) for k in range(3))
    return np.asarray(_eval_stroke_direct(X, Y, Z, st, _stroke_samples(st)), float).reshape(-1)


def _reach(z: Any) -> float:
    return max(float(z.radius), float(z.hole_radius or 0.0), 0.5 * float(z.height))


def _net(spec: BionicSpec) -> Dict[str, Any]:
    """In how many pieces the parts lie, which ends are joined, and how far every support and every force is from the nearest part."""
    solid = [st for st in spec.strokes if st.kind in _SOLID and (st.points or st.kind in SHEETS)]
    at = [_drawn(st) for st in solid]
    first = np.r_[0, np.cumsum([len(p) for p, _r in at])]
    zones = [z for z in spec.zones if z.role in ("load", "anchor", "ground_contact")]
    P = np.vstack([*(p for p, _r in at), np.array([z.center for z in zones], float).reshape(-1, 3)])
    R = np.concatenate([*(r for _p, r in at), np.zeros(len(zones))])
    G = np.array([_gaps(st, P) for st in solid]) if len(P) else np.zeros((len(solid), 0))
    boss = {len(solid) + k: np.asarray(zone_sdf(*(P[:, c].astype(np.float32).reshape(-1, 1, 1) for c in range(3)), z), float).reshape(-1)
            for k, z in enumerate(q for q in spec.zones if q.role in ("solid_body", "anchor"))}
    root = list(range(len(solid) + len(boss)))

    def find(i: int) -> int:
        while root[i] != i:
            i = root[i]
        return i

    for j in range(len(solid)):
        mine = slice(first[j], first[j + 1])
        for i in range(len(solid)):
            if i != j and first[j + 1] > first[j] and bool((G[i, mine] <= CALM * R[mine]).any()):
                root[find(i)] = find(j)
        for i, d in boss.items():
            if first[j + 1] > first[j] and bool((d[mine] <= CALM * R[mine]).any()):
                root[find(i)] = find(j)
    ends: Dict[Tuple[str, int], bool] = {}
    for j, st in enumerate(solid):
        if st.kind != "spine" or len(st.points) < 2:
            continue
        for end, k in ((0, first[j]), (-1, first[j + 1] - 1)):
            others = np.delete(G[:, k], j)
            on_zone = any(float(np.linalg.norm(P[k] - np.asarray(z.center, float))) <= 1.3 * _reach(z) + R[k] for z in zones)
            ends[(st.name, end)] = bool(on_zone or len(others) and float(others.min()) <= JOINED * R[k])
    base = first[-1]
    return {"pieces": len({find(i) for i in range(len(solid))}), "ends": ends, "near": {z.name: float(G[:, base + k].min()) if len(solid) else math.inf for k, z in enumerate(zones)},
            "zones": {z.name: z for z in zones}}


def _still_sound(before: Dict[str, Any], after: Dict[str, Any], free: Iterable[str] = ()) -> None:
    """Raises `Refused` when something came apart, hangs in the air, or a support or a force lost its part."""
    for name, z in after["zones"].items():
        a, b = before["near"].get(name, math.inf), after["near"][name]
        slack = max(0.3 * float(z.radius), 3.0) if z.role == "load" else _reach(z)
        if b > a + 0.5 and b > (max(a, 0.0) + slack if z.role == "load" else slack):
            what = ("miejsce siły" if z.role == "load" else "podpora", "the place of a force" if z.role == "load" else "the support")
            raise Refused(f"{what[0]} „{_name(name)}” zostałoby bez oparcia w bryle" if z.role == "load" else f"{what[0]} „{_name(name)}” zostałaby bez części, którą trzyma", f"{what[1]} “{_name(name)}” would lose the part it belongs to")
    loose = [n for (n, end), joined in after["ends"].items() if not joined and before["ends"].get((n, end), True) and n not in set(free)]
    if loose:
        raise Refused(f"w powietrzu zostałby koniec: {_people(loose)}", f"an end would be left in the air: {_people(loose)}")
    if after["pieces"] > before["pieces"]:
        raise Refused("bryła rozpadłaby się na kawałki", "the body would fall apart")


# ------------------------------------------------------------------------------------------------ twins that move together
def _twins(spec: BionicSpec, st: OrganicStroke, alone: bool) -> List[Tuple[OrganicStroke, bool]]:
    if alone:
        return [(st, False)]
    parts = rounds.changeable(spec)
    if st.name not in {q.name for q in parts}:
        return [(st, False)]
    for group in _twin_groups(spec, parts):
        for q, turned in group:
            if q.name == st.name:
                return sorted(((other, back != turned) for other, back in group), key=lambda g: g[0].name != st.name)
    return [(st, False)]


def _carried_over(a: OrganicStroke, b: OrganicStroke, back: bool) -> Optional[np.ndarray]:
    """The mirror or the turn about the vertical axis that brings part `a` onto its twin `b`."""
    p, q = np.asarray(a.points, float)[:, :2], np.asarray(b.points, float)[:: -1 if back else 1, :2]
    if p.shape != q.shape:
        return None
    ways = [np.diag([-1.0, 1.0]), np.diag([1.0, -1.0]), np.diag([-1.0, -1.0])]
    u, _s, vt = np.linalg.svd(q.T @ p)
    ways += [u @ vt, u @ np.diag([1.0, -1.0]) @ vt]
    best = min(ways, key=lambda m: float(np.abs(p @ m.T - q).max()))
    if float(np.abs(p @ best.T - q).max()) > max(1.0, 0.004 * float(np.abs(q).max())):
        return None
    out = np.eye(3)
    out[:2, :2] = best
    return out


# ------------------------------------------------------------------------------------------------ one action
def _name(name: str) -> str:
    return str(name).replace("_", " ").strip()


def _people(names: Iterable[str]) -> str:
    """Parts by their full names, because the user and the critic look for them in the project."""
    l = [_name(n) for n in dict.fromkeys(names)]
    return ", ".join(l[:3]) + (f" (+{len(l) - 3})" if len(l) > 3 else "")


def _pair(names: Sequence[str], lang: str = "pl") -> str:
    """A part together with its twins: „noga lewa i bliźniacze (3)”."""
    n = len(names) - 1
    if n < 1:
        return _name(names[0]) if names else ""
    return f"{_name(names[0])} " + ((f"i bliźniacza {_name(names[1])}" if n == 1 else f"i bliźniacze ({n})") if lang == "pl" else (f"and its twin {_name(names[1])}" if n == 1 else f"and its twins ({n})"))


def _mm(v: float) -> str:
    return f"{v:.0f}" if v >= 20.0 else f"{v:.1f}".rstrip("0").rstrip(".")


class _Work:
    """The project while the list is carried out."""

    def __init__(self, spec: BionicSpec, fc: Optional[Dict[str, Any]], voxel_mm: Optional[float], bounds: Any, keep: Iterable[str], former: Optional[Dict[str, Any]]) -> None:
        self.spec, self.fc, self.keep, self.former = spec, fc if isinstance(fc, dict) and not fc.get("error") else {}, set(keep), former or {}
        self.voxel = float(voxel_mm or estimate_solver_voxel_mm(spec))
        self.lo, self.hi = np.asarray(bounds, float) if bounds is not None else _outer(spec.strokes)
        self.need = float(self.fc.get("target_safety_factor") or spec.optimizer.target_safety_factor or 2.0)
        self.factor = {r["part"]: float(r["factor"]) for r in self.fc.get("parts") or []}
        spot = self.fc.get("spot") or {}
        if spot.get("part") and spot.get("factor") is not None and spot.get("status") in ("weak", "peak"):
            self.factor[spot["part"]] = min(self.factor.get(spot["part"], math.inf), float(spot["factor"]))
        self.net = _net(spec)

    def part(self, name: str) -> OrganicStroke:
        low = name.lower().replace(" ", "_")
        for st in self.spec.strokes:
            if st.name == name or st.name.lower().replace(" ", "_") == low:
                return st
        raise Refused(f"nie ma części „{_name(name)}”", f"there is no part “{_name(name)}”")

    def put(self, new: Dict[str, Optional[OrganicStroke]], more: Sequence[OrganicStroke] = (), free: Iterable[str] = (), look: bool = True) -> None:
        """The changed parts go in, all others stay the very same objects. Refused when the body would not hang together any more."""
        after = self.spec.model_copy()
        after.strokes = [q for st in self.spec.strokes if (q := new.get(st.name, st)) is not None] + list(more)
        if look:
            net = _net(after)
            _still_sound(self.net, net, free)
            self.net = net
        self.spec = after

    # -------------------------------------------------------------------------------------------- limits
    def own_size(self, group: Sequence[Tuple[OrganicStroke, bool]]) -> None:
        if any(st.name in self.keep for st, _b in group):
            raise Refused("ten wymiar podał użytkownik", "this size was given by the user")

    def least(self, st: OrganicStroke) -> float:
        """Least share of its thickness that a part may keep: what the grid shows, the wall the user wants, and strength as far as it is known."""
        if st.kind in SHEETS:
            now = float((st.shell_data or st.wall_data or {}).get("thickness_mm") or 0.0)
            return thin_rounds.least_mm(self.spec, st) / max(float(self.spec.loads.model_scale or 1.0), 1e-6) / max(now, 1e-6)
        got = thickness_of(st)
        if got is None:
            raise Refused("nie znam grubości tej części", "the thickness of this part is not known")
        now, cells = got
        floor = max(GRID_RESERVE * cells * self.voxel, float(self.spec.bionic.min_wall_mm or 0.0), now * lightness.FAMILY / float(self.spec.slimmed_to.get(st.name, 1.0)) if st.kind == "spine" else 0.0)
        if thin_sheets(self.spec):
            floor = max(floor, thin_rounds.least_mm(self.spec, st) / max(float(self.spec.loads.model_scale or 1.0), 1e-6))
        return floor / now

    def too_thin(self, group: Sequence[Tuple[OrganicStroke, bool]]) -> Refused:
        st = max((s for s, _b in group), key=self.least)
        k = self.least(st)
        left = float(self.spec.slimmed_to.get(st.name, 1.0))
        if st.kind == "spine" and lightness.FAMILY / left > 0.97:
            return Refused(f"była już odchudzona i ma {round(100 * left)}% pierwszej grubości", f"it was slimmed already and has {round(100 * left)}% of its first thickness")
        if k > 0.97 and st.kind not in SHEETS:
            now = thickness_of(st)[0]                                                                                       # type: ignore[index]
            return Refused(f"ma {pl_num(_mm(now))} mm, a siatka tej bryły pokazuje najmniej {pl_num(_mm(k * now))} mm", f"it has {_mm(now)} mm and the grid of this body shows at least {_mm(k * now)} mm")
        return Refused("jest już tak cienka, jak pozwala jej zapas", "it is already as thin as its factor allows")

    def strong_enough(self, group: Sequence[Tuple[OrganicStroke, bool]]) -> float:
        known = [self.factor[st.name] for st, _b in group if st.name in self.factor]
        if not known:
            return 0.0
        f = min(known)
        if f < SLIM_FROM * self.need:
            raise Refused(f"zapas tej części to tylko {pl_num(f'{f:.2g}')} (trzeba {pl_num(f'{self.need:g}')})", f"this part has a factor of only {f:.2g} ({self.need:g} needed)")
        return (SPARE_AFTER * self.need / f) ** (1.0 / 3.0)

    def for_a_person(self, st: OrganicStroke) -> bool:
        return st.kind == "plate" and (float(st.surface_pressure_kpa or 0.0) > 0.0 or rounds._push_on(self.spec, st) is not None)

    def in_room(self, st: OrganicStroke, changed: Sequence[int]) -> OrganicStroke:
        """New points stay above the ground and inside the outer size; none may go where the project wants nothing."""
        half = 0.5 * np.asarray(self.spec.bounding_box_mm, float)
        p, n = np.asarray(st.points, float), max(len(st.points) - 1, 1)
        for i in changed:
            thin, wide = _sizes(st, i / n)
            r = 0.5 * np.array([wide if st.kind == "plate" else thin] * 2 + [thin if st.kind == "plate" or st.flatten_z < 1.0 else wide])
            if st.kind == "plate":
                r[:2] = 0.0
            on_zone = any(z.role in ("anchor", "ground_contact") and float(np.linalg.norm(p[i] - np.asarray(z.center, float))) <= 1.3 * _reach(z) + r[2] for z in self.spec.zones)
            lo, hi = -half + (0.0 if on_zone else r), half - (0.0 if on_zone else r)
            p[i] = np.where(lo < hi, np.clip(p[i], lo, hi), p[i])
        out = st.model_copy(update={"points": [tuple(round(float(v), 2) for v in q) for q in p]})
        for z in self.spec.zones:
            if z.role not in ("keep_out", "opening", "room_cavity"):
                continue
            old = next((q for q in self.spec.strokes if q.name == st.name), None)
            deep = lambda s: float((zone_sdf(*(a.astype(np.float32).reshape(-1, 1, 1) for a in _drawn(s)[0].T), z).reshape(-1) - _drawn(s)[1]).min())  # noqa: E731
            if deep(out) < min(-0.5, (deep(old) if old is not None else 0.0) - 1.0):
                raise Refused(f"weszłaby w miejsce, które ma być puste („{_name(z.name)}”)", f"it would enter a place that is to stay empty (“{_name(z.name)}”)")
        return out

    # -------------------------------------------------------------------------------------------- the actions
    def thickness(self, q: Dict[str, Any]) -> Tuple[List[str], str, str]:
        st, slim = self.part(q["part"]), q["do"] == "slim"
        if st.kind in ("cutout", "ring"):
            raise Refused("to nie jest pręt ani płyta", "this is neither a rod nor a plate")
        group = _twins(self.spec, st, bool(q.get("alone")))
        self.own_size(group)
        asked = float(q.get("percent") or (20.0 if slim else 15.0)) / 100.0
        if slim:
            k = max(1.0 - asked, DEEPEST, self.strong_enough(group), max(self.least(s) for s, _b in group))
            if k > 0.97:
                raise self.too_thin(group)
        else:
            k = min(1.0 + asked, THICKEST)
            if k < 1.01:
                raise Refused("zmiana jest za mała", "the change is too small")
        self.scaled([(s, (k, k)) for s, _b in group])
        names, pct = [s.name for s, _b in group], round(100.0 * abs(k - 1.0))
        less = slim and k > 1.0 - asked + 0.02
        return (names, f"odchudzone: {_pair(names)} o {pct}%" + (" (więcej się nie dało)" if less else ""), f"made slimmer: {_pair(names, 'en')} by {pct}%" + (" (as far as it could go)" if less else "")) if slim else (
            names, f"pogrubione: {_pair(names)} o {pct}%", f"made thicker: {_pair(names, 'en')} by {pct}%")

    def scaled(self, rows: Sequence[Tuple[OrganicStroke, Tuple[float, float]]]) -> None:
        faces, new = rounds._faces(self.spec), {}
        for st, ks in rows:
            if st.kind in SHEETS:
                new[st.name] = OrganicStroke.model_validate(_scale_sheet(st, ks[0]))
            else:
                push = rounds._push_on(self.spec, st) if st.kind == "plate" else None
                new[st.name] = OrganicStroke.model_validate(rounds._changed(st, ks, self.lo, self.hi, push, faces))
                if st.kind == "spine" and min(ks) < 1.0:
                    new[st.name] = self.seated(st, new[st.name])
        self.put(new)

    def seated(self, old: OrganicStroke, new: OrganicStroke) -> OrganicStroke:
        """A rod that got slimmer still reaches as deep into the parts at its ends as it did."""
        p, r0, r1 = np.asarray(new.points, float), (old.radius_start, old.radius_end), (new.radius_start, new.radius_end)
        s, shift = _along(p), np.zeros_like(p)
        for k, end in enumerate((0, -1)):
            hosts = [(float(_gaps(q, p[end][None])[0]), q) for q in self.spec.strokes if q.kind in ("spine", "plate", "ring") and q.name != old.name and q.points]
            gap, host = min(hosts, key=lambda h: h[0], default=(math.inf, None))
            if host is None or not 0.6 * float(r1[k]) < gap <= float(r0[k]):
                continue
            c = _drawn(host)[0]
            way = c[int(np.linalg.norm(c - p[end], axis=1).argmin())] - p[end]
            by = way / max(float(np.linalg.norm(way)), 1e-9) * min(gap - 0.6 * float(r1[k]), float(np.linalg.norm(way)))
            u = np.clip(np.abs(s - s[end]) / max(min(4.0 * float(r0[k]), 0.5 * float(s[-1])), 1e-9), 0.0, 1.0)[:, None]
            shift += (1.0 - u * u * (3.0 - 2.0 * u)) * by
        return new if not shift.any() else new.model_copy(update={"points": [tuple(round(float(v), 3) for v in x) for x in p + shift]})

    def ends(self, q: Dict[str, Any]) -> Tuple[List[str], str, str]:
        st = self.part(q["part"])
        if st.kind == "plate":
            return self.plate(q)
        if st.kind == "cutout":
            return self.opening(q)
        if st.kind != "spine":
            raise Refused("to nie jest pręt", "this is not a rod")
        group = _twins(self.spec, st, bool(q.get("alone")))
        self.own_size(group)
        want = [q.get("radius_start"), q.get("radius_end")]
        have = [float(st.radius_start), float(st.radius_end)]
        if want == [None, None] or any(v is not None and v <= 0 for v in want):
            raise Refused("nie podano promieni", "no radii were given")
        ks = [1.0 if v is None else float(v) / h for v, h in zip(want, have)]
        floor = self.least(st) * min(have)
        limit = max(self.strong_enough(group), DEEPEST) if min(ks) < 0.99 else DEEPEST
        ks = [min(max(k, limit, floor / h if k < 1.0 else 0.0), THICKEST) if abs(k - 1.0) > 0.005 else 1.0 for k, h in zip(ks, have)]
        if max(abs(k - 1.0) for k in ks) < 0.02:
            raise Refused("promienie są już takie albo cieńsze być nie mogą", "the radii are like that already or cannot be smaller")
        self.scaled([(s, (ks[1], ks[0]) if back else (ks[0], ks[1])) for s, back in group])
        names, r = [s.name for s, _b in group], [k * h for k, h in zip(ks, have)]
        a, b = (f"{_mm(have[0])}→{_mm(have[1])}", f"{_mm(r[0])}→{_mm(r[1])}")
        return names, f"nowe zwężenie: {_pair(names)}, promień {pl_num(b)} mm zamiast {pl_num(a)}", f"new taper: {_pair(names, 'en')}, radius {b} mm instead of {a}"

    def plate(self, q: Dict[str, Any]) -> Tuple[List[str], str, str]:
        st = self.part(q["part"])
        if st.kind == "cutout":
            return self.opening(q)
        if st.kind != "plate":
            raise Refused("to nie jest płyta", "this is not a plate")
        group = _twins(self.spec, st, bool(q.get("alone")))
        self.own_size(group)
        person, pl, en, names = any(self.for_a_person(s) for s, _b in group), [], [], [s.name for s, _b in group]
        now = thickness_of(st)[0]                                                                                           # type: ignore[index]
        if (q.get("width_start") or q.get("width_end")) and person:
            raise Refused("na tej płycie działa siła, jej szerokość zostaje", "a force acts on this plate, its width stays")
        want = q.get("thickness") or (2.0 * max(q.get("radius_start") or 0.0, q.get("radius_end") or 0.0)) or None
        spec, net = self.spec, self.net
        try:
            if want and want > 0 and abs(want / now - 1.0) > 0.02:
                k = min(want / now, THICKEST)
                if k < 1.0:
                    k = max(k, DEEPEST, self.strong_enough(group), max(self.least(s) for s, _b in group))
                if abs(k - 1.0) > 0.02:
                    self.scaled([(s, (k, k)) for s, _b in group])
                    pl.append(f"grubość {pl_num(_mm(now * k))} zamiast {pl_num(_mm(now))} mm")
                    en.append(f"thickness {_mm(now * k)} instead of {_mm(now)} mm")
            new: Dict[str, Optional[OrganicStroke]] = {}
            for s, back in group:
                cur, up = self.part(s.name), {}
                w = [float(cur.width_start or cur.width_end or 2.0 * cur.radius_start * cur.flatten_y), float(cur.width_end or cur.width_start or 2.0 * cur.radius_end * cur.flatten_y)]
                for i, key in enumerate(("width_start", "width_end")):
                    v = q.get(("width_end", "width_start")[i] if back else key)
                    if v and v > 0:
                        w[i] = min(max(float(v), 0.4 * w[i], 2.0 * now), 2.0 * w[i])
                        up = {"width_start": round(w[0], 2), "width_end": round(w[1], 2)}
                if q.get("corner_mm") is not None and q["corner_mm"] >= 0:
                    up["corner_mm"] = round(min(float(q["corner_mm"]), 0.5 * min(w)), 2)
                if up:
                    new[s.name] = OrganicStroke.model_validate({**cur.model_dump(mode="json"), **up})
            if new:
                self.put(new)
                one = new[st.name]
                if "width_start" in q or "width_end" in q:
                    pl.append(f"szerokość {_mm(one.width_start)}→{_mm(one.width_end)} mm")                                    # type: ignore[union-attr]
                    en.append(f"width {_mm(one.width_start)}→{_mm(one.width_end)} mm")                                        # type: ignore[union-attr]
                if q.get("corner_mm") is not None:
                    pl.append(f"naroża o promieniu {_mm(one.corner_mm or 0.0)} mm")                                           # type: ignore[union-attr]
                    en.append(f"corners with a radius of {_mm(one.corner_mm or 0.0)} mm")                                     # type: ignore[union-attr]
        except Refused:
            self.spec, self.net = spec, net
            raise
        if not pl:
            raise self.too_thin(group) if want and want < now else Refused("płyta jest już taka", "the plate is like that already")
        return names, f"zmieniona płyta: {_pair(names)}, {', '.join(pl)}", f"changed plate: {_pair(names, 'en')}, {', '.join(en)}"

    def opening(self, q: Dict[str, Any]) -> Tuple[List[str], str, str]:
        st = self.part(q["part"])
        if st.kind != "cutout":
            raise Refused("to nie jest otwór", "this is not an opening")
        r = float(q.get("radius_start") or q.get("radius_end") or st.radius_start * (1.0 + (q.get("percent") or 0.0) / 100.0))
        k = min(max(r / float(st.radius_start), 0.4), 2.5)
        if abs(k - 1.0) < 0.02:
            raise Refused("nie podano nowego promienia otworu", "no new radius of the opening was given")
        grown = st.model_copy(update={"radius_start": round(st.radius_start * k, 2), "radius_end": round(st.radius_end * k, 2)})
        if k > 1.0:
            axis = _curve(st.points, 6) if len(st.points) > 1 else np.asarray(st.points, float)
            for host in (h for h in self.spec.strokes if h.kind == "plate" and (not st.applies_to or h.name in st.applies_to or h.group in st.applies_to)):
                p = _curve(host.points, 12)
                n = np.asarray(host.plane_normal if host.plane_normal is not None else (0.0, 0.0, 1.0), float)
                side = np.cross(n, p[-1] - p[0])
                side = side / max(float(np.linalg.norm(side)), 1e-9)
                d = np.linalg.norm(axis[:, None] - p[None], axis=2)
                i, j = np.unravel_index(int(d.argmin()), d.shape)
                wide = _sizes(host, j / (len(p) - 1))[1]
                if d[i, j] > 0.5 * wide + grown.radius_start:
                    continue
                room = min(0.5 * wide - abs(float((axis[i] - p[j]) @ side)), float(np.linalg.norm(axis[i] - p[0])), float(np.linalg.norm(axis[i] - p[-1])))
                if grown.radius_start > room - 0.07 * wide:
                    raise Refused("otwór przeciąłby brzeg płyty", "the opening would cut the edge of the plate")
        self.put({st.name: grown}, look=False)
        a, b = _mm(2.0 * st.radius_start), _mm(2.0 * grown.radius_start)
        return [st.name], f"otwór {_name(st.name)}: {pl_num(b)} mm zamiast {pl_num(a)}", f"opening {_name(st.name)}: {b} mm instead of {a}"

    def move(self, q: Dict[str, Any]) -> Tuple[List[str], str, str]:
        st = self.part(q["part"])
        if st.kind in SHEETS or st.kind == "ring" or len(st.points) < 2:
            raise Refused("ta część nie ma osi do przesunięcia", "this part has no axis to move")
        if self.for_a_person(st):
            raise Refused("na tej płycie działa siła, jej miejsce zostaje", "a force acts on this plate, its place stays")
        old = np.asarray(st.points, float)
        if q.get("moves"):
            shift = _shifts(old, q["moves"])
            new, changed = old + shift, np.flatnonzero(np.linalg.norm(shift, axis=1) > 0.05)
        elif len(q.get("points") or []) >= 2:
            new = _resampled(np.asarray(q["points"], float), len(old))
            changed = np.arange(len(new))
        else:
            raise Refused("nie podano, co i dokąd przesunąć", "it was not said what to move and where")
        if not len(changed) or len(new) == len(old) and float(np.linalg.norm(new - old, axis=1).max()) < 0.5:
            raise Refused("te punkty już tam są", "these points are there already")
        done: Dict[str, Optional[OrganicStroke]] = {}
        group = _twins(self.spec, st, bool(q.get("alone"))) if st.kind != "cutout" else [(st, False)]
        for s, back in group:
            m = np.eye(3) if s is st else _carried_over(st, s, back)
            if m is None:
                raise Refused("bliźniacza część nie leży symetrycznie, więc nie wiem, jak ją poprowadzić", "the twin part is not placed symmetrically, so its way is not known")
            p, ids = new @ m.T, changed
            if back:
                p, ids = p[::-1], len(p) - 1 - changed
            moved = s.model_copy(update={"points": [tuple(round(float(v), 2) for v in x) for x in p]})
            if s.kind != "cutout":
                moved = self.in_room(moved, [int(i) for i in ids])
                _no_knee(s, moved)
            done[s.name] = moved
        names = list(done)
        if st.kind != "cutout":
            done.update(self.followers(done))
        far = float(np.linalg.norm(new - old, axis=1).max()) if len(new) == len(old) else None
        self.put(done, look=st.kind != "cutout")
        also = [n for n in done if n not in names]
        pl, en = (f"; za nią poszło: {_people(also)}", f"; what grows from it followed: {_people(also)}") if also else ("", "")
        if not q.get("moves"):
            return list(done), f"nowy przebieg: {_pair(names)}{pl}", f"new course: {_pair(names, 'en')}{en}"
        return list(done), f"przesunięte: {_pair(names)}, do {_mm(far or 0.0)} mm{pl}", f"moved: {_pair(names, 'en')}, by up to {_mm(far or 0.0)} mm{en}"

    def followers(self, moved: Dict[str, Optional[OrganicStroke]]) -> Dict[str, OrganicStroke]:
        """Ends of other rods that sat in a moved part go with it; the rest of such a rod bends after its end and fades out."""
        out: Dict[str, OrganicStroke] = {}
        for name, new in moved.items():
            old = self.part(name)
            a, b = _curve(old.points, 8), _curve(new.points, 8)                                                             # type: ignore[union-attr]
            if len(a) != len(b):
                t = np.linspace(0.0, 1.0, len(a))
                b = np.column_stack([np.interp(t, np.linspace(0.0, 1.0, len(b)), b[:, c]) for c in range(3)])
            for st in self.spec.strokes:
                if st.name in moved or st.kind != "spine" or len(st.points) < 2:
                    continue
                cur = out.get(st.name, st)
                p = np.asarray(cur.points, float)
                s, shift = _along(p), np.zeros_like(p)
                for end, r in ((0, st.radius_start), (-1, st.radius_end)):
                    if float(_gaps(old, np.asarray(st.points, float)[end][None])[0]) > CALM * float(r):
                        continue
                    by = (b - a)[int(np.linalg.norm(a - np.asarray(st.points[end], float), axis=1).argmin())]
                    if float(np.linalg.norm(by)) < 0.5:
                        continue
                    tip = np.asarray(st.points, float)[end][None]
                    if any(q.kind in _SOLID and q.name not in moved and q.name != st.name and float(_gaps(q, tip)[0]) <= 0.0 for q in self.spec.strokes):
                        continue                                     # something that stays holds this end
                    fade = min(0.8 * float(s[-1]), max(4.0 * float(np.linalg.norm(by)), 6.0 * float(r)))
                    u = np.clip(np.abs(s - s[end]) / max(fade, 1e-9), 0.0, 1.0)[:, None]
                    shift += (1.0 - u * u * (3.0 - 2.0 * u)) * by
                if float(np.abs(shift).max()) > 0.3:
                    ids = np.flatnonzero(np.abs(shift).max(1) > 0.05)
                    out[st.name] = self.in_room(cur.model_copy(update={"points": [tuple(round(float(v), 2) for v in x) for x in p + shift]}), [int(i) for i in ids])
        return out

    def remove(self, q: Dict[str, Any]) -> Tuple[List[str], str, str]:
        st = self.part(q["part"])
        group = _twins(self.spec, st, bool(q.get("alone"))) if st.kind != "cutout" else [(st, False)]
        names = [s.name for s, _b in group]
        if st.kind == "cutout":
            self.put({st.name: None}, look=False)
            return names, f"usunięty otwór: {_name(st.name)}", f"removed opening: {_name(st.name)}"
        if any(self.for_a_person(s) for s, _b in group):
            raise Refused("na tej części działa siła", "a force acts on this part")
        weak = min((self.factor[n] for n in names if n in self.factor), default=math.inf)
        if weak < CARRIES * self.need:
            raise Refused("ta część niesie teraz najwięcej, bez niej bryła byłaby słabsza", "this part carries the most now, the body would be weaker without it")
        holes = {c.name: None for c in self.spec.strokes if c.kind == "cutout" and c.applies_to and set(c.applies_to) <= set(names)}
        self.put({**{n: None for n in names}, **holes})
        return names, f"usunięte: {_pair(names)}", f"removed: {_pair(names, 'en')}"

    def add(self, q: Dict[str, Any]) -> Tuple[List[str], str, str]:
        name = "_".join(q["part"].split())
        if any(st.name == name for st in self.spec.strokes):
            raise Refused("część o tej nazwie już jest", "a part of this name is there already")
        pts = q.get("points") or ([q["from"], q["to"]] if "from" in q and "to" in q else [])
        if len(pts) < 2:
            raise Refused("nie podano, skąd dokąd ma iść", "it was not said from where to where it should go")
        p = np.asarray(pts, float)
        if float(np.linalg.norm(np.diff(p, axis=0), axis=1).min()) < 1.0:
            raise Refused("punkty leżą w jednym miejscu", "the points lie in one place")
        a, b = (float(q.get(k) or 0.0) for k in ("radius_start", "radius_end"))
        rods = [st for st in self.spec.strokes if st.kind == "spine"]
        usual = float(np.median([0.5 * (st.radius_start + st.radius_end) for st in rods])) if rods else 5.0
        a = a or b or usual
        b = b or 0.7 * a
        flat = float(min(max(q.get("flatten_z") or 1.0, 0.3), 1.5))
        from biotopo.engine.finish import BAR_CELLS

        least = 0.5 * max(GRID_RESERVE * BAR_CELLS * self.voxel, float(self.spec.bionic.min_wall_mm or 0.0)) / min(flat, 1.0)
        big = max([usual * 3.0, *(max(st.radius_start, st.radius_end) for st in rods)])
        a, b = min(max(a, least), big), min(max(b, least), big)
        if len(p) == 2:
            p = self.bough(p, a)
        new = OrganicStroke(name=name, kind="spine", points=[tuple(round(float(v), 2) for v in x) for x in p], radius_start=round(a, 2), radius_end=round(b, 2), flatten_z=round(flat, 3))
        new = self.in_room(new, range(len(p)))
        self.put({}, [new], free=[name] if q.get("free_end") else ())
        return [name], f"dodany konar: {_name(name)}, promień {pl_num(_mm(a))}→{pl_num(_mm(b))} mm", f"added limb: {_name(name)}, radius {_mm(a)}→{_mm(b)} mm"

    def bough(self, p: np.ndarray, r: float) -> np.ndarray:
        """From one place to another as a bough: it leaves the part it grows from along that part and turns away in one soft arc."""
        chord = p[1] - p[0]
        long = float(np.linalg.norm(chord))
        ways = []
        for q, toward in ((p[0], chord), (p[1], -chord)):
            unit = toward / long
            host = min((st for st in self.spec.strokes if st.kind == "spine" and len(st.points) > 1), key=lambda st: float(_gaps(st, q[None])[0]), default=None)
            if host is None or float(_gaps(host, q[None])[0]) > r:
                ways.append(unit)
                continue
            c = _curve(host.points, 8)
            i = int(np.linalg.norm(c - q, axis=1).argmin())
            t = c[min(i + 1, len(c) - 1)] - c[max(i - 1, 0)]
            t = t / max(float(np.linalg.norm(t)), 1e-9)
            t = t if float(t @ unit) >= 0.0 else -t
            w = 0.6 * t + 0.4 * unit
            ways.append(w / max(float(np.linalg.norm(w)), 1e-9))
        u = np.linspace(0.0, 1.0, 6)[:, None]
        c1, c2 = p[0] + ways[0] * 0.36 * long, p[1] + ways[1] * 0.36 * long
        line = (1 - u) ** 3 * p[0] + 3 * (1 - u) ** 2 * u * c1 + 3 * (1 - u) * u ** 2 * c2 + u ** 3 * p[1]
        bow = np.linalg.norm(np.cross(line - p[0], chord / long), axis=1).max()
        if bow < 0.04 * long:                                        # nothing to lean on: a slight bow, up or outwards, never a stick
            side = np.array([0.0, 0.0, 1.0]) - chord[2] / long * chord / long
            if float(np.linalg.norm(side)) < 0.3:
                side = np.r_[p.mean(0)[:2], 0.0] if float(np.linalg.norm(p.mean(0)[:2])) > 1.0 else np.array([1.0, 0.0, 0.0])
                side = side - float(side @ chord) / long ** 2 * chord
            line = line + np.sin(math.pi * u) * 0.08 * long * side / max(float(np.linalg.norm(side)), 1e-9)
        return line

    def soften(self, q: Dict[str, Any]) -> Tuple[List[str], str, str]:
        try:
            new, told = _soften_spec(self.spec, min(max((q.get("percent") or 35.0) / 35.0, 0.25), 2.0))
        except TouchLimitError as exc:
            raise Refused(exc.pl.rstrip(".").lower(), exc.en.rstrip(".").lower()) from exc
        new.strokes = self.spec.strokes
        self.spec = new
        return [], told["pl"].rstrip(".")[0].lower() + told["pl"].rstrip(".")[1:], told["en"].rstrip(".")[0].lower() + told["en"].rstrip(".")[1:]

    def undo(self, q: Dict[str, Any]) -> Tuple[List[str], str, str]:
        name = next((n for n in self.former if n == q["part"] or n.lower() == q["part"].lower().replace(" ", "_")), None)
        if name is None:
            raise Refused("ta część nie była ostatnio zmieniana", "this part was not changed lately")
        was, now = self.former[name], next((st for st in self.spec.strokes if st.name == name), None)
        if was is None and now is None or was is not None and now is not None and OrganicStroke.model_validate(was) == now:
            raise Refused("ta część jest już taka jak wcześniej", "this part is as it was already")
        if was is None:
            self.put({name: None})
        else:
            old = OrganicStroke.model_validate(was)
            self.put({name: old} if now is not None else {}, [] if now is not None else [old])
        return [name], f"cofnięta wcześniejsza zmiana: {_name(name)}", f"taken back: the earlier change of {_name(name)}"


def _no_knee(old: OrganicStroke, new: OrganicStroke) -> None:
    """A moved point may not fold the axis: no corner sharper than a right angle that was not there."""
    def sharpest(st: OrganicStroke) -> float:
        d = np.diff(np.asarray(st.points, float), axis=0)
        d = d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9)
        return float(np.degrees(np.arccos(np.clip((d[1:] * d[:-1]).sum(1), -1.0, 1.0))).max()) if len(d) > 1 else 0.0

    if sharpest(new) > max(85.0, sharpest(old) + 5.0):
        raise Refused("oś złamałaby się w ostre kolano", "the axis would break into a sharp knee")


def _shifts(p: np.ndarray, moves: Sequence[Dict[str, Any]]) -> np.ndarray:
    """How far every control point goes. A course written with a few points moves only in the named ones; one written densely bends softly around them."""
    s, long = _along(p), float(_along(p)[-1])
    fine = _curve(p, 8)
    named: Dict[int, np.ndarray] = {}
    for m in moves:
        a, b = np.asarray(m["from"], float), np.asarray(m["to"], float)
        i = int(np.linalg.norm(p - a, axis=1).argmin())
        off = float(np.linalg.norm(fine - a, axis=1).min())
        if off > max(0.12 * long, 15.0):
            raise Refused(f"punkt {_place(a)} nie leży na tej części", f"the point {_place(a)} does not lie on this part")
        named[i] = b - (a if float(np.linalg.norm(p[i] - a)) > 1.0 else p[i])
    out, ids = np.zeros_like(p), sorted(named)
    for i in ids:
        out[i] = named[i]
    if len(p) <= 9:
        return out
    ease = lambda x: x * x * (3.0 - 2.0 * x)  # noqa: E731
    reach = 0.25 * long
    for k in range(len(p)):
        if k in named:
            continue
        left, right = max((i for i in ids if i < k), default=None), min((i for i in ids if i > k), default=None)
        if left is not None and right is not None:
            u = ease((s[k] - s[left]) / max(s[right] - s[left], 1e-9))
            out[k] = (1.0 - u) * named[left] + u * named[right]
        else:
            i = left if left is not None else right
            out[k] = (1.0 - ease(min(abs(s[k] - s[i]) / reach, 1.0))) * named[i]                                              # type: ignore[index]
    return out


def _resampled(p: np.ndarray, n: int) -> np.ndarray:
    """A new course with even steps, so that the thickness runs evenly along it."""
    if float(np.linalg.norm(np.diff(p, axis=0), axis=1).min()) < 1.0:
        raise Refused("punkty leżą w jednym miejscu", "the points lie in one place")
    fine = _curve(p, 16)
    s = _along(fine)
    t = np.linspace(0.0, float(s[-1]), min(max(n, len(p), 4), 12))
    return np.column_stack([np.interp(t, s, fine[:, c]) for c in range(3)])


def _place(p: Sequence[float]) -> str:
    return "[" + ", ".join(f"{v:.0f}" for v in p) + "]"


# ------------------------------------------------------------------------------------------------ the whole list
def carry_out(spec: BionicSpec, fixes: Any, fc: Optional[Dict[str, Any]] = None, voxel_mm: Optional[float] = None, bounds: Any = None, keep: Iterable[str] = (),
              former: Optional[Dict[str, Any]] = None, valid: Optional[Callable[[BionicSpec], int]] = None, each: bool = False) -> Dict[str, Any]:
    """{spec, done, skipped, before}. `done` and `skipped`: rows {n, do, part, parts, why, pl, en}; `before`: the changed parts as they were (None: a new part).

    `fc`: the last check of the body. `keep`: parts whose size the user gave. `former`: parts as they were before the round before, for "undo".
    `valid(spec)`: the number of errors in a project; an action that adds one is left out (`each`: asked after every action, because the whole list
    brought an error). `spec` itself is never changed.
    """
    rows = clean(fixes)
    if spec.external_body is not None:
        no = Refused("bryła z pliku zostaje taka, jaka jest", "a body from a file stays as it is")
        return {"spec": spec, "done": [], "skipped": [_row(i, q, [], no.pl, no.en, True) for i, q in enumerate(rows)], "before": {}}
    if not rows:
        return {"spec": spec, "done": [], "skipped": [], "before": {}}
    w = _Work(spec, fc, voxel_mm, bounds, keep, former)
    errors = valid(spec) if valid and each else 0
    done: List[Dict[str, Any]] = []
    act = {"slim": w.thickness, "thicken": w.thickness, "ends": w.ends, "move": w.move, "remove": w.remove, "add": w.add, "soften": w.soften, "plate": w.plate, "opening": w.opening, "undo": w.undo}
    waits, why = list(enumerate(rows)), {}
    while waits:                                                     # a limb may be removed once the new one holds what hung on it: what was refused is tried again after the others
        again = []
        for i, q in waits:
            was, net = w.spec, w.net
            try:
                same = next((r for r in done if r["do"] == q["do"] and r["part"] != q["part"] and q["part"] in r["parts"]), None) if q["do"] in ("slim", "thicken", "ends", "plate", "move", "remove") and not q.get("alone") else None
                if same is not None:                                 # the critic names both twins, the program has changed them together already
                    raise Refused(f"zrobione już razem z bliźniaczą „{_name(same['part'])}”", f"done already together with its twin “{_name(same['part'])}”")
                names, pl, en = act[q["do"]](q)
                if valid and each and valid(w.spec) > errors:
                    raise Refused("projekt miałby wtedy błąd", "the project would then have an error")
                done.append(_row(i, q, names, pl, en))
            except (Refused, ValueError, IndexError, ZeroDivisionError, np.linalg.LinAlgError) as exc:
                w.spec, w.net = was, net
                why[i] = (exc.pl, exc.en) if isinstance(exc, Refused) else ("tych liczb nie da się zastosować", "these numbers cannot be used")
                again.append((i, q))
        if len(again) == len(waits):
            break
        waits = again
    if done and valid and not each and valid(w.spec) > valid(spec):
        return carry_out(spec, fixes, fc, voxel_mm, bounds, keep, former, valid, each=True)
    now, old = {st.name: st for st in w.spec.strokes}, {st.name: st for st in spec.strokes}
    before = {n: (old[n].model_dump(mode="json") if n in old else None) for n in {*now, *old} if now.get(n) != old.get(n)}
    out = w.spec.model_copy(deep=True) if done else spec
    if done:
        left = {n: v for n, v in spec.slimmed_to.items() if n in now}
        for n in before:
            if n in old and n in now and old[n].kind in ("spine", "plate"):
                left[n] = lightness.still_there(spec, old[n], now[n])
        out.slimmed_to = {n: v for n, v in left.items() if v < 0.995}
    return {"spec": out, "done": sorted(done, key=lambda r: r["n"]), "skipped": [_row(i, q, [], *why[i], True) for i, q in waits], "before": before}


_WORDS = {"slim": ("odchudzenie", "slimming"), "thicken": ("pogrubienie", "thickening"), "ends": ("nowe zwężenie", "a new taper"), "move": ("przesunięcie", "moving"), "remove": ("usunięcie", "removing"),
          "add": ("nowy konar", "a new limb"), "soften": ("łagodniejsze przejścia", "softer transitions"), "plate": ("zmiana płyty", "changing the plate"), "opening": ("zmiana otworu", "changing the opening"), "undo": ("cofnięcie zmiany", "taking back the change")}


def _row(i: int, q: Dict[str, Any], names: Sequence[str], pl: str, en: str, left_out: bool = False) -> Dict[str, Any]:
    if left_out:
        a, b = _WORDS[q["do"]]
        who = f": {_name(q['part'])}" if q["part"] else ""
        pl, en = f"{a}{who}. Pominięte, bo {pl}", f"{b}{who}. Left out: {en}"
    return {"n": i, "do": q["do"], "part": q["part"], "parts": list(names), "why": q["why"], "pl": pl, "en": en}


def in_one_sentence(done: Sequence[Dict[str, Any]], most: int = 4) -> Dict[str, str]:
    out = {}
    for lang, more in (("pl", "i jeszcze {}"), ("en", "and {} more")):
        said = "; ".join(r[lang] for r in done[:most]) + (f"; {more.format(len(done) - most)}" if len(done) > most else "")
        out[lang] = f"{said[0].upper()}{said[1:]}." if said else ""
    return out

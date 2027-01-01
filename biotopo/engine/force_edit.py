"""Targeted corrections of a force sketch: remove, thicken, straighten or move a limb, add a limb, add a rail or handle.

The numbers of the limbs are the ones in the picture. After every set of corrections the forces are solved again on the
changed frame, so the sizes and the balance are real; a correction that takes the last support away is refused with a reason.
"""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence, Set, Tuple

import numpy as np
from pydantic import Field, model_validator

from biotopo.engine.force_body import arms, ends_of
from biotopo.engine.force_layout import DECK, FREE, LOAD, SUPPORT, Layout, NoEquilibrium, _reaches, _symmetric, pieces, symmetries
from biotopo.engine.force_sketch import SketchError, SketchTask, Vec3, _allowed, _embody, _outside, _report, _Setting, _shape, _Strict, _write

ARRAYS = ("X", "kind", "stands", "F", "I", "J", "a", "deck", "width", "thick", "plate")


class SketchEdit(_Strict):
    """One correction. Lengths in the units of the task."""

    op: Literal["remove", "thickness", "straight", "move", "add", "extra"] = Field(
        description="remove: limbs; thickness: limbs, times; straight: limbs; move: limb, point, by or to; add: points (a new limb that carries); extra: points, diameter, name (rail, rim, handle: no forces in the sketch)")
    limbs: List[int] = Field(default_factory=list, max_length=60, description="Numbers from the picture")
    limb: Optional[int] = Field(default=None, description="One number from the picture (same as limbs with one number)")
    times: Optional[float] = Field(default=None, ge=0.4, le=4.0, description="thickness: 1.3 = 30% thicker. Below 1 only as far as the forces allow")
    point: Literal["from", "middle", "to"] = Field(default="middle", description="move: which point of the limb")
    by: Optional[Vec3] = Field(default=None, description="move: shift")
    to: Optional[Vec3] = Field(default=None, description="move: new place")
    points: List[Vec3] = Field(default_factory=list, max_length=60, description="add, extra: at least two points. The ends of a new limb join the nearest limb, plate or support")
    diameter: Optional[float] = Field(default=None, gt=0.0, description="extra: diameter")
    closed: bool = Field(default=False, description="extra: joins the last point with the first (rim)")
    corners: bool = Field(default=False, description="extra: straight pieces with corners instead of one soft line")
    name: str = Field(default="", max_length=60)

    @model_validator(mode="after")
    def _complete(self) -> "SketchEdit":
        if self.limb is not None:
            self.limbs = [*self.limbs, self.limb]
        need = {"remove": bool(self.limbs), "thickness": bool(self.limbs) and self.times is not None, "straight": bool(self.limbs), "move": len(self.limbs) == 1 and (self.by is None) != (self.to is None),
                "add": len(self.points) >= 2, "extra": len(self.points) >= 2 and self.diameter is not None}
        if not need[self.op]:
            raise ValueError({"remove": "remove: podaj limbs. / give limbs.", "thickness": "thickness: podaj limbs i times. / give limbs and times.", "straight": "straight: podaj limbs. / give limbs.",
                              "move": "move: podaj jedno limb oraz by albo to. / give one limb and by or to.", "add": "add: podaj co najmniej dwa points. / give at least two points.",
                              "extra": "extra: podaj co najmniej dwa points i diameter. / give at least two points and a diameter."}[self.op])
        return self


def pack(g: Dict[str, Any]) -> Dict[str, Any]:
    lay = g["layout"]
    m = len(lay.I)
    return {"key": g["key"], "names": lay.names, **{k: np.asarray(getattr(lay, k)).tolist() for k in ARRAYS}, "boost": (np.ones(m) if g.get("boost") is None else g["boost"]).tolist(),
            "straight": (np.zeros(m, bool) if g.get("straight") is None else g["straight"]).tolist(), "extras": g.get("extras") or []}


def _unpack(raw: Dict[str, Any]) -> Layout:
    kinds = {"kind": int, "I": int, "J": int, "plate": int, "stands": bool, "deck": bool}
    v = {k: np.asarray(raw[k], dtype=kinds.get(k, float)) for k in ARRAYS}
    lay = Layout(names=list(raw["names"]), **v)
    return replace(lay, group=[(np.arange(len(lay.X)), np.ones(3))])


class _Bench:
    """The layout on the bench: bars keep their identity while others come and go."""

    def __init__(self, st: _Setting, raw: Dict[str, Any]) -> None:
        self.st, self.lay = st, _unpack(raw)
        self.boost, self.straight = np.asarray(raw["boost"], float), np.asarray(raw["straight"], bool)
        self.uid = np.arange(len(self.lay.I))
        self.next = len(self.uid)
        self.arms: Dict[int, Tuple[Set[int], Tuple[int, int]]] = {n: ({e for e, _t in arm}, ends_of(self.lay, arm)) for n, arm in enumerate(arms(self.lay), 1)}
        self.extras: List[Dict[str, Any]] = list(raw["extras"])
        self.moved: List[int] = []

    def keep(self, mask: np.ndarray) -> None:
        self.lay, self.boost, self.straight, self.uid = self.lay.only(mask), self.boost[mask], self.straight[mask], self.uid[mask]

    def node(self, p: np.ndarray, kind: int = FREE, stands: bool = False) -> int:
        lay = self.lay
        self.lay = replace(lay, X=np.vstack([lay.X, p]), kind=np.append(lay.kind, kind), stands=np.append(lay.stands, stands), F=np.concatenate([lay.F, np.zeros((len(lay.F), 1, 3))], axis=1),
                           group=[(np.arange(len(lay.X) + 1), np.ones(3))])
        return len(self.lay.X) - 1

    def bar(self, i: int, j: int, like: Optional[int] = None) -> int:
        lay, own = self.lay, ~self.lay.deck
        a = float(lay.a[like]) if like is not None else float(np.median(lay.a[own])) if own.any() else 0.3
        self.lay = replace(lay, I=np.append(lay.I, i), J=np.append(lay.J, j), a=np.append(lay.a, a), deck=np.append(lay.deck, False), width=np.append(lay.width, 1.0), thick=np.append(lay.thick, 1.0), plate=np.append(lay.plate, -1))
        self.boost = np.append(self.boost, 1.0 if like is None else self.boost[like])
        self.straight = np.append(self.straight, False if like is None else self.straight[like])
        self.uid = np.append(self.uid, self.next)
        self.next += 1
        return self.next - 1

    def strip(self, i: int, j: int, width: float, thick: float, plate: int) -> None:
        """Piece of a plate between two of its points."""
        self.bar(i, j)
        lay = self.lay
        last = np.arange(len(lay.I)) == len(lay.I) - 1
        self.lay = replace(lay, a=np.where(last, 1.0, lay.a), deck=lay.deck | last, width=np.where(last, width, lay.width), thick=np.where(last, thick, lay.thick), plate=np.where(last, plate, lay.plate))

    def of(self, n: int) -> np.ndarray:
        """Bars of a limb of the picture that are still there."""
        if n not in self.arms:
            raise SketchError(f"Nie ma ramienia {n}. Obraz ma ramiona 1–{len(self.arms)}.", f"There is no limb {n}. The picture has limbs 1–{len(self.arms)}.")
        hit = np.flatnonzero(np.isin(self.uid, list(self.arms[n][0])))
        if not len(hit):
            raise SketchError(f"Ramię {n} jest już usunięte.", f"Limb {n} has been removed already.")
        return hit

    def path(self, n: int) -> List[int]:
        """Nodes of a limb from end to end."""
        bars, (first, last) = list(self.of(n)), self.arms[n][1]
        out = [first]
        while bars and out[-1] != last:
            e = next((e for e in bars if out[-1] in (self.lay.I[e], self.lay.J[e])), None)
            if e is None:
                break
            bars.remove(e)
            out.append(int(self.lay.J[e] if self.lay.I[e] == out[-1] else self.lay.I[e]))
        return out

    def split(self, e: int, p: np.ndarray) -> int:
        """New joint in a bar."""
        i, j, own = int(self.lay.I[e]), int(self.lay.J[e]), int(self.uid[e])
        q = self.node(p)
        new = {self.bar(i, q, e), self.bar(q, j, e)}
        for bars, _ends in self.arms.values():
            if own in bars:
                bars |= new
        self.keep(np.arange(len(self.lay.I)) != e)
        return q

    def join(self, p: np.ndarray) -> int:
        """Where the end of a new limb takes hold: a joint, a support, a plate or the side of a limb."""
        st, lay = self.st, self.lay
        used = np.unique(np.concatenate([lay.I, lay.J, np.flatnonzero(np.isin(lay.kind, (SUPPORT, DECK, LOAD)))]))
        gap = np.linalg.norm(lay.X[used] - p, axis=1)
        if gap.min() < 0.05 * st.size:
            return int(used[np.argmin(gap)])
        for i, (a, b) in enumerate(st.supports):
            q = np.clip(p, a, b)
            if float(np.linalg.norm(q - p)) < 0.04 * st.size:
                ax, side = st.face(i)
                q[ax] = a[ax] if side > 0 else b[ax]
                return self.node(q, SUPPORT, st.task.supports[i].kind == "stands")
        for k, plate in enumerate(st.plates):
            if float(plate.rho(p[0], p[1])) < 1.05 and abs(p[2] - float(plate.top(p[0], p[1]))) < max(2.0 * plate.thickness, 0.05 * st.size):
                own = np.unique(np.concatenate([lay.I[lay.plate == k], lay.J[lay.plate == k]]))
                near = own[np.argsort(np.linalg.norm(lay.X[own] - p, axis=1))[:2]]
                q = self.node(np.array([p[0], p[1], float(plate.top(p[0], p[1])) - 0.5 * plate.thickness]), DECK)            # a place of its own in the plate
                for j in near:
                    self.strip(q, int(j), 0.5 * min(plate.x[1] - plate.x[0], plate.y[1] - plate.y[0]), plate.thickness, k)
                return q
        bars = np.flatnonzero(~lay.deck)
        air = SketchError(f"Koniec nowego ramienia {_say(p / st.k)} wisi w powietrzu: doprowadź go do ramienia, płyty albo podpory.", f"The end of the new limb {_say(p / st.k)} hangs in the air: bring it to a limb, a plate or a support.")
        if not len(bars):
            raise air
        P, d, L = lay.X[lay.I[bars]], lay.d[bars], lay.L[bars]
        t = np.clip(np.einsum("mi,mi->m", p - P, d), 0.1 * L, 0.9 * L)
        foot = P + t[:, None] * d
        near = int(np.argmin(np.linalg.norm(foot - p, axis=1)))
        if float(np.linalg.norm(foot[near] - p)) > 0.15 * st.size:
            raise air
        return self.split(int(bars[near]), foot[near])


def _say(p: Sequence[float]) -> str:
    return "[" + ", ".join(f"{float(v):.4g}" for v in p) + "]"


def _line(e: SketchEdit, k: float) -> np.ndarray:
    """Points of an addition: straight between two, a soft line through more."""
    from scipy.interpolate import CubicSpline

    P = np.asarray(e.points, float) * k
    if e.closed:
        P = np.vstack([P[:-1] if float(np.linalg.norm(P[0] - P[-1])) < 1e-3 * float(np.ptp(P, axis=0).max()) and len(P) > 3 else P, P[:1]])
    s = np.concatenate([[0.0], np.cumsum(np.maximum(np.linalg.norm(np.diff(P, axis=0), axis=1), 1e-9))])
    if e.corners or len(P) == 2:
        return np.vstack([P[:1], *[p + (q - p) * np.linspace(0.0, 1.0, 9)[1:, None] for p, q in zip(P[:-1], P[1:])]])
    t = np.unique(np.concatenate([s, np.linspace(0.0, s[-1], 8 * len(P))]))
    return CubicSpline(s, P, bc_type="periodic" if e.closed else "natural")(t)


def _apply(b: _Bench, e: SketchEdit) -> None:
    st, k = b.st, b.st.k
    if e.op == "remove":
        gone = np.concatenate([b.of(n) for n in dict.fromkeys(e.limbs)])
        b.keep(~np.isin(np.arange(len(b.lay.I)), gone))
    elif e.op == "thickness":
        for n in dict.fromkeys(e.limbs):
            b.boost[b.of(n)] *= float(e.times or 1.0)
    elif e.op == "straight":
        for n in dict.fromkeys(e.limbs):
            nodes, bars = b.path(n), b.of(n)
            many = np.bincount(np.concatenate([b.lay.I[~b.lay.deck], b.lay.J[~b.lay.deck]]), minlength=len(b.lay.X))
            stay = [nodes[0], *[q for q in nodes[1:-1] if many[q] > 2 or b.lay.kind[q] != FREE], nodes[-1]]          # other limbs hold on to these
            like = int(bars[np.argmax(b.lay.a[bars])])
            fresh = set()
            for i, j in zip(stay[:-1], stay[1:]):
                fresh.add(b.bar(i, j, like))
                b.straight[-1] = True
            b.keep(~np.isin(np.arange(len(b.lay.I)), bars))
            b.arms[n] = (fresh, (nodes[0], nodes[-1]))
    elif e.op == "move":
        n = e.limbs[0]
        nodes = b.path(n)
        if e.by is not None and not np.any(e.by):
            return
        if e.point == "middle":
            if len(nodes) > 2:
                q = nodes[len(nodes) // 2]
            else:
                only = int(b.of(n)[0])
                q = b.split(only, 0.5 * (b.lay.X[nodes[0]] + b.lay.X[nodes[-1]]))
        else:
            q = nodes[0] if e.point == "from" else nodes[-1]
        if b.lay.kind[q] in (DECK, LOAD):
            raise SketchError(f"Koniec ramienia {n} trzyma obciążenie i musi tam zostać. Przesuń środek (point: middle) albo zmień miejsce siły w zadaniu.", f"The end of limb {n} holds the load and has to stay there. Move the middle (point: middle) or change the place of the force in the task.")
        p = b.lay.X[q] + np.asarray(e.by, float) * k if e.by is not None else np.asarray(e.to, float) * k
        if b.lay.kind[q] == SUPPORT:                                                  # a foot slides on its support, it does not leave it
            i = int(np.argmin([float(np.linalg.norm(np.maximum(np.maximum(a - b.lay.X[q], b.lay.X[q] - c), 0.0))) for a, c in st.supports]))
            ax, _side = st.face(i)
            flat = b.lay.X[q][ax]
            p = np.clip(p, *st.supports[i])
            p[ax] = flat
        X = b.lay.X.copy()
        X[q] = p
        b.moved.append(q)
        b.lay = replace(b.lay, X=X)
    elif e.op == "add":
        P = np.asarray(e.points, float) * k
        nodes = [b.join(P[0]), *[b.node(p) for p in P[1:-1]]]
        nodes.append(b.join(P[-1]))
        if nodes[0] == nodes[-1]:
            raise SketchError("Oba końce nowego ramienia trafiają w to samo miejsce.", "Both ends of the new limb meet the same place.")
        for i, j in zip(nodes[:-1], nodes[1:]):
            same = ~b.lay.deck & (((b.lay.I == i) & (b.lay.J == j)) | ((b.lay.I == j) & (b.lay.J == i)))
            if same.any() or float(np.linalg.norm(b.lay.X[i] - b.lay.X[j])) < 1e-3 * st.size:
                raise SketchError("Tam już biegnie ramię. Pogrub je (op: thickness) zamiast dokładać drugie.", "A limb runs there already. Make it thicker (op: thickness) instead of adding a second one.")
            b.bar(i, j)
    else:
        b.extras.append({"name": e.name or f"dodatek {len(b.extras) + 1}", "line": _line(e, k).round(4).tolist(), "diameter": float(e.diameter or 1.0) * k})


def _tidy(b: _Bench) -> None:
    """Limbs whose free end holds nothing go; the rest has to be one body that still carries everything."""
    while True:
        lay = b.lay
        bars = np.flatnonzero(~lay.deck)
        many = np.bincount(np.concatenate([lay.I, lay.J]), minlength=len(lay.X))
        loose = [e for e in bars if any(many[q] == 1 and lay.kind[q] == FREE for q in (lay.I[e], lay.J[e]))]
        if not loose:
            break
        b.keep(~np.isin(np.arange(len(lay.I)), loose))
    if not (~b.lay.deck).any() or not _reaches(b.lay) or pieces(b.lay) > 1:
        raise SketchError("Po tej zmianie coś zostaje bez podparcia albo forma rozpada się na części. Zostaw jedno z usuniętych ramion albo dodaj nowe (op: add).",
                          "After this change something is left without support or the form falls apart. Keep one of the removed limbs or add a new one (op: add).")


def fine_body(task: SketchTask, raw: Dict[str, Any], path: Path, cells: float = 3.0e7) -> Dict[str, Any]:
    """The body of a sketch on a fine grid, to hand over: the same limbs and forces, smooth edges and rims."""
    g = edit_sketch(task, raw, [], cells=cells, exact=True)["_made"][0]
    mesh = _lighter(g["mesh"], 0.06 * float(g["about"]["cell_mm"]))
    mesh.export(path)
    return {"file": str(path), "cell": round(g["about"]["cell_mm"] / _Setting(task).k, 5), "closed": bool(mesh.is_watertight), "faces": len(mesh.faces)}


def _lighter(mesh: Any, tolerance: float) -> Any:
    """The same surface within `tolerance` with far fewer triangles: flat faces need few, and a check of a million takes gigabytes."""
    from biotopo.engine.precision import manifold_to_trimesh, trimesh_to_manifold

    solid = trimesh_to_manifold(mesh)
    if solid is None:
        return mesh
    out = manifold_to_trimesh(solid.simplify(tolerance))
    good = len(out.faces) > 0 and out.is_watertight and abs(float(out.volume) - float(mesh.volume)) < 2e-3 * abs(float(mesh.volume)) and np.abs(out.bounds - mesh.bounds).max() < 4.0 * tolerance
    return out if good else mesh


def edit_sketch(task: SketchTask, raw: Dict[str, Any], edits: Sequence[SketchEdit], folder: Optional[Path] = None, size: Tuple[int, int] = (720, 560), cells: float = 3.0e6, exact: bool = False) -> Dict[str, Any]:
    """The corrected variant in the same form as `make_sketch` gives, with one variant."""
    t0 = time.perf_counter()
    st = _Setting(task)
    b = _Bench(st, raw)
    for e in edits:
        _apply(b, e)
    _tidy(b)
    lay = b.lay
    lay = _symmetric(replace(lay, group=symmetries(lay.X, lay.kind, lay.stands, lay.F, 1e-3 * st.size)))
    allowed = _allowed(st, {"X": lay.X, "kind": lay.kind}, True, 0.3 * st.r_min)
    try:
        g = _shape(st, raw["key"], lay, allowed, None, boost=b.boost, straight=b.straight)
    except NoEquilibrium as exc:
        raise SketchError("Po tej zmianie siły się nie domykają: rzecz traci podparcie albo się przewraca. Cofnij usunięcie albo dodaj ramię po drugiej stronie.",
                          "After this change the forces cannot be balanced: the thing loses its support or tips over. Take the removal back or add a limb on the other side.") from exc
    fresh = np.flatnonzero(~lay.deck & (b.uid >= len(raw["I"])) | np.isin(lay.I, b.moved) | np.isin(lay.J, b.moved))
    for i, (p, (lo, hi)) in enumerate(zip(st.task.keep_out, st.keep)):               # only what was changed: the rest was fine before
        for e in fresh:
            c = g["curves"][e]
            t = np.linspace(0.0, 1.0, 9)[:, None, None]
            c = (c[None, :-1] * (1.0 - t) + c[None, 1:] * t).reshape(-1, 3)
            if not lay.deck[e] and float(_outside(p, lo, hi, (c[:, 0], c[:, 1], c[:, 2])).min()) < 0.0:
                raise SketchError(f"Zmienione ramię wchodzi w miejsce wolne „{p.name or i + 1}”. Poprowadź je obok albo zmniejsz to miejsce w zadaniu.", f"The changed limb enters the free place “{p.name or i + 1}”. Lead it around or reduce that place in the task.")
    g["extras"], g["forces_s"] = b.extras, round(time.perf_counter() - t0, 2)
    _embody(st, g, cells, exact)
    skin = np.asarray(g["mesh"].vertices)
    for x in b.extras[len(raw["extras"]):]:                                           # a small loose hook would vanish without a word
        q = np.asarray(x["line"], float)
        gone = max(float(np.linalg.norm(skin - p, axis=1).min()) for p in q[[0, len(q) // 2, -1]])
        if gone > max(1.2 * x["diameter"], 4.0 * float(g["about"]["cell_mm"])):
            raise SketchError(f"Dodatek „{x['name']}” nie dotyka formy. Doprowadź jego koniec do płyty albo do ramienia.", f"The addition “{x['name']}” does not touch the form. Bring its end to a plate or a limb.")
    if g["about"]["loose_pct"] > 0.5:
        raise SketchError("Po tej zmianie część bryły nie trzyma się reszty. Doprowadź dodatek do samej formy albo sprawdź, czy miejsce wolne nie przecina ramienia.",
                          "After this change a part of the body does not hold on to the rest. Bring the addition right to the form or check that no free place cuts a limb.")
    out = _report(st, [g], [])
    if folder is not None:
        _write(st, [g], out, folder, size)
    out["time_s"] = round(time.perf_counter() - t0, 2)
    out["_made"] = [g]
    return out

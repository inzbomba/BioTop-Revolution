"""Limbs where the forces flow: the calculation behind the force sketch.

A cloud of thin bars fills the allowed space. Every bar that carries something grows, idle ones fade, and the price of a
section grows slower than the section itself (exponent below 1, as Euler's formula gives for compressed bars). This is the
rule behind branching: many thin paths join into few strong ones. The joints are stiff, as in one grown body, so side
pushes and half loads are taken by bending of a trunk and need no scaffolding of diagonals.

1. `grow`: sections of all bars for all load cases at once.   2. `settle`: joints slide to better places and close ones merge.
3. `size_limbs`: real sections from axial force, bending, sway and Euler's formula.

Units: mm, N, MPa. Tension is positive. The equilibrium of every joint is part of the solved equations and is reported.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.linalg import LinAlgError, cho_factor, cho_solve
from scipy.spatial import cKDTree

from biotopo.engine.cancel import check_cancelled

FREE, SUPPORT, DECK, LOAD = 0, 1, 2, 3
SLIP = 0.10                                          # sideways stiffness of a standing foot / of the frame: it holds by friction only


class NoEquilibrium(RuntimeError):
    """The given supports and space cannot carry the loads."""


@dataclass
class Rule:
    """How a form grows. Different rules lead to different principles."""

    alpha: float = 0.5                               # price ~ section ** alpha
    r0: float = 20.0                                 # radius of the strongest limb while growing [mm]
    joint: float = 0.0                               # added to the length of every bar [mm]
    press: float = 1.0                               # price of compression
    pull: float = 1.0                                # price of tension
    root: float = 0.0                                # added to the length of a bar that touches a support: few feet, shared by many limbs
    plate: float = 0.02                              # bending stiffness of plates while growing, share of the real one: limbs have to reach out
    slack: Optional[Callable[[np.ndarray, np.ndarray], np.ndarray]] = None            # price factor of a bar from its end points


@dataclass
class Layout:
    X: np.ndarray                                    # (n, 3)
    kind: np.ndarray                                 # (n,)
    stands: np.ndarray                               # (n,) bool: a foot that only pushes on the floor
    F: np.ndarray                                    # (cases, n, 3)
    names: List[str]
    I: np.ndarray                                    # noqa: E741  bars
    J: np.ndarray
    a: np.ndarray                                    # section / section of the strongest limb
    deck: np.ndarray                                 # (m,) bool: strip of a plate
    width: np.ndarray                                # strips: width and thickness [mm]
    thick: np.ndarray
    plate: np.ndarray                                # strips: number of the plate
    group: List[Tuple[np.ndarray, np.ndarray]] = field(default_factory=list)          # symmetries: (node permutation, signs)

    @property
    def L(self) -> np.ndarray:
        return np.linalg.norm(self.X[self.J] - self.X[self.I], axis=1)

    @property
    def d(self) -> np.ndarray:
        return (self.X[self.J] - self.X[self.I]) / np.maximum(self.L, 1e-9)[:, None]

    def only(self, keep: np.ndarray) -> "Layout":
        return replace(self, **{k: getattr(self, k)[keep] for k in ("I", "J", "a", "deck", "width", "thick", "plate")})


# ------------------------------------------------------------------------------------------------ symmetry
def symmetries(X: np.ndarray, kind: np.ndarray, stands: np.ndarray, F: np.ndarray, tol: float) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Mirror planes x = mid and y = mid that map points, supports and the whole set of load cases onto themselves."""
    n = len(X)
    group = [(np.arange(n), np.ones(3))]
    tree = cKDTree(X)
    scale = max(float(np.abs(F).max()), 1e-12)
    for ax in (0, 1):
        fixed = X[kind != FREE]
        mid = 0.5 * (fixed[:, ax].min() + fixed[:, ax].max())
        M = X.copy()
        M[:, ax] = 2.0 * mid - M[:, ax]
        dist, perm = tree.query(M)
        if dist.max() > tol or len(np.unique(perm)) != n or (kind[perm] != kind).any() or (stands[perm] != stands).any():
            continue
        sign = np.ones(3)
        sign[ax] = -1.0

        def mirror(f: np.ndarray) -> np.ndarray:
            out = np.zeros_like(f)
            out[perm] = f * sign
            return out

        if all(any(np.abs(mirror(F[k]) - F[q]).max() <= 1e-6 * scale for q in range(len(F))) for k in range(len(F))):
            group += [(p[perm], s * sign) for p, s in group]
    return group


def bar_orbits(I: np.ndarray, J: np.ndarray, n: int, group: Sequence[Tuple[np.ndarray, np.ndarray]]) -> Tuple[np.ndarray, bool]:
    """Symmetry class of every bar, and whether the set of bars is symmetric at all."""
    key = np.minimum(I, J) * n + np.maximum(I, J)
    order = np.argsort(key)
    lowest, whole = np.arange(len(I)), True
    for p, _s in group:
        a, b = p[I], p[J]
        k = np.minimum(a, b) * n + np.maximum(a, b)
        pos = np.minimum(np.searchsorted(key[order], k), len(key) - 1)
        hit = key[order][pos] == k
        whole &= bool(hit.all())
        lowest = np.minimum(lowest, np.where(hit, order[pos], lowest))
    _u, orbit = np.unique(lowest, return_inverse=True)
    return orbit.reshape(-1), whole


def _symmetric(lay: Layout) -> Layout:
    if len(lay.group) > 1 and not bar_orbits(lay.I, lay.J, len(lay.X), lay.group)[1]:
        return replace(lay, group=lay.group[:1])
    return lay


# ------------------------------------------------------------------------------------------------ frame with stiff joints
def _axes(d: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Two directions across each bar; the first one is horizontal."""
    ref = np.where(np.abs(d[:, 2:3]) < 0.98, np.array([[0.0, 0.0, 1.0]]), np.array([[1.0, 0.0, 0.0]]))
    e2 = np.cross(ref, d)
    e2 /= np.maximum(np.linalg.norm(e2, axis=1), 1e-12)[:, None]
    return e2, np.cross(d, e2)


def _parts(X: np.ndarray, I: np.ndarray, J: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Stiffness of the bars for unit E in global axes: axial (A = 1), bending (3 blocks: I about the horizontal and about the
    other axis = 1), torsion with G / E = 0.38 (J = 1). Each (m, 12, 12)."""
    v = X[J] - X[I]
    L = np.linalg.norm(v, axis=1)
    d = v / L[:, None]
    e2, e3 = _axes(d)
    m = len(I)
    axial, turn = np.zeros((m, 12)), np.zeros((m, 12))
    axial[:, :3], axial[:, 6:9] = -d, d
    turn[:, 3:6], turn[:, 9:12] = -d, d
    Ka = np.einsum("mi,mj->mij", axial, axial) / L[:, None, None]
    Kt = 0.38 * np.einsum("mi,mj->mij", turn, turn) / L[:, None, None]
    Kb = np.zeros((2, m, 12, 12))
    for q, (across, about, s) in enumerate(((e3, e2, -1.0), (e2, e3, 1.0))):          # q = 0: bending about the horizontal axis e2
        w = np.zeros((m, 4, 12))                                                     # deflection and rotation at both ends
        w[:, 0, 0:3], w[:, 1, 3:6], w[:, 2, 6:9], w[:, 3, 9:12] = across, s * about, across, s * about
        k = np.empty((m, 4, 4))
        c = 1.0 / L ** 3
        for i, j, val in ((0, 0, 12 * c), (0, 1, 6 * L * c), (0, 2, -12 * c), (0, 3, 6 * L * c), (1, 1, 4 * L * L * c), (1, 2, -6 * L * c), (1, 3, 2 * L * L * c), (2, 2, 12 * c),
                          (2, 3, -6 * L * c), (3, 3, 4 * L * L * c)):
            k[:, i, j] = k[:, j, i] = val
        Kb[q] = np.einsum("mai,mab,mbj->mij", w, k, w)
    return Ka, Kb, Kt


@dataclass
class _Solved:
    u: np.ndarray                                    # (cases, 6n)
    down: np.ndarray                                 # (cases, feet) bool: the foot is pressed to the floor


def _sections(lay: Layout, r: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    A = np.where(lay.deck, lay.width * lay.thick, math.pi * r ** 2)
    round_ = 0.25 * math.pi * r ** 4
    flat, tall = lay.width * lay.thick ** 3 / 12.0, lay.thick * lay.width ** 3 / 12.0
    return A, np.where(lay.deck, flat, round_), np.where(lay.deck, tall, round_), np.where(lay.deck, 4.0 * flat, 2.0 * round_)


def _solve(lay: Layout, F: np.ndarray, K_el: np.ndarray, down: Optional[np.ndarray] = None, tries: int = 14) -> _Solved:
    """Displacements of all cases. Standing feet let go when they would be pulled; sideways they hold by friction (springs)."""
    n, C = len(lay.X), len(F)
    dof = np.concatenate([6 * lay.I[:, None] + np.arange(6), 6 * lay.J[:, None] + np.arange(6)], 1)
    used = np.zeros(n, bool)
    used[lay.I] = used[lay.J] = True
    if (np.abs(F).sum((0, 2)) > 0.0)[~used].any():
        raise NoEquilibrium("a loaded point has no limb")
    sup = lay.kind == SUPPORT
    fixed = np.zeros((n, 6), bool)
    fixed[~used] = True
    fixed[sup & ~lay.stands] = True
    free = np.flatnonzero(~fixed.ravel())
    place = np.full(6 * n, -1)
    place[free] = np.arange(len(free))
    q = place[dof]
    nf = len(free)
    rows, cols = np.repeat(q, 12, axis=1).ravel(), np.tile(q, (1, 12)).ravel()
    ok = (rows >= 0) & (cols >= 0)
    K = np.bincount(rows[ok] * nf + cols[ok], K_el.reshape(len(lay.I), -1).ravel()[ok], nf * nf).reshape(nf, nf)
    diag = np.arange(nf)
    move = free % 6 < 3
    big = float(K[diag, diag][move].mean()) if move.any() else 1.0
    K[diag, diag] += 1e-10 * np.where(move, big, float(K[diag, diag][~move].mean()) if (~move).any() else 1.0)
    f = np.zeros((6 * n, C))
    for c in range(3):
        f[c::6] = F[:, :, c].T
    f = f[free]
    feet = np.flatnonzero(sup & lay.stands & used)
    z, xy = place[6 * feet + 2], place[np.concatenate([6 * feet, 6 * feet + 1])]
    if down is None or down.shape != (C, len(feet)):
        down = np.ones((C, len(feet)), bool)
    # one factorisation with every foot on the floor; feet that let go only take springs away again (a small correction, Woodbury)
    springs = np.concatenate([z, xy]).astype(int)
    stiff = np.concatenate([np.full(len(z), 50.0), np.full(len(xy), SLIP)]) * big
    K[springs, springs] += stiff
    try:
        factor = cho_factor(K, lower=True, check_finite=False)
    except LinAlgError as exc:
        raise NoEquilibrium(str(exc)) from exc
    x_all = cho_solve(factor, f, check_finite=False)
    if len(springs):
        E = np.zeros((nf, len(springs)))
        E[springs, np.arange(len(springs))] = 1.0
        Z = cho_solve(factor, E, check_finite=False)
        S = Z[springs]
    x = x_all.copy()
    for turn in range(tries):
        if len(feet):
            patterns, which = np.unique(down, axis=0, return_inverse=True)
            for p, pat in enumerate(patterns):
                sel = np.flatnonzero(which.reshape(-1) == p)
                gone = np.flatnonzero(~np.concatenate([pat, pat, pat]))
                if not len(gone):
                    x[:, sel] = x_all[:, sel]
                    continue
                small = S[np.ix_(gone, gone)] - np.diag(1.0 / (stiff[gone] - 1e-8 * big))          # a trace of a spring stays, as a guard against a loose piece
                try:
                    x[:, sel] = x_all[:, sel] - Z[:, gone] @ np.linalg.solve(small, x_all[springs[gone]][:, sel])
                except np.linalg.LinAlgError as exc:
                    raise NoEquilibrium(str(exc)) from exc
        if not len(feet):
            break
        new = (x[z] < 0.0).T
        if turn >= 6:                                                                 # a foot that wavers stays up: from here feet only let go, so this ends
            new &= down
        if (new == down).all():
            break
        down = new
    if len(feet):                                                                    # a foot in the air must not hold anything
        held = 1e-8 * big * np.abs(x[z].T)
        if (held[~down] > 1e-3 * max(float(np.abs(F).max()), 1e-12)).any():
            raise NoEquilibrium("a standing foot would have to be pulled")
    u = np.zeros((6 * n, C))
    u[free] = x
    if not np.isfinite(u).all():
        raise NoEquilibrium("no finite answer")
    return _Solved(u.T, down)


def _bar_u(lay: Layout, u: np.ndarray) -> np.ndarray:
    dof = np.concatenate([6 * lay.I[:, None] + np.arange(6), 6 * lay.J[:, None] + np.arange(6)], 1)
    return u[:, dof]                                                                  # (cases, m, 12)


# ------------------------------------------------------------------------------------------------ growth
def _price(lay: Layout, rule: Rule, L: np.ndarray, force: Optional[np.ndarray] = None) -> np.ndarray:
    c = L + rule.joint + rule.root * ((lay.kind[lay.I] == SUPPORT) | (lay.kind[lay.J] == SUPPORT))
    if rule.slack is not None:
        c = c * rule.slack(lay.X[lay.I], lay.X[lay.J])
    if force is not None:                                                             # share of compression in the squares of the axial force
        c = c * (force * rule.press + (1.0 - force) * rule.pull)
    return c


def _energies(lay: Layout, rule: Rule, parts: Tuple[np.ndarray, np.ndarray, np.ndarray], a: np.ndarray, down: Optional[np.ndarray]) -> Tuple[np.ndarray, np.ndarray, np.ndarray, _Solved, float]:
    r = rule.r0 * np.sqrt(a)
    A, Ih, Iv, Jt = _sections(lay, r)
    Ih = np.where(lay.deck, rule.plate * Ih, Ih)
    Ka, Kb, Kt = parts
    soft = Ih[:, None, None] * Kb[0] + Iv[:, None, None] * Kb[1] + Jt[:, None, None] * Kt
    ax = A[:, None, None] * Ka
    sol = _solve(lay, lay.F, ax + soft, down)
    U = _bar_u(lay, sol.u)
    wa = np.einsum("cmi,mij,cmj->m", U, ax, U)
    wb = np.einsum("cmi,mij,cmj->m", U, soft, U)
    N = np.einsum("cmi,mi->cm", U[:, :, 6:9] - U[:, :, :3], lay.d) * A / lay.L
    press = (np.minimum(N, 0.0) ** 2).sum(0) / np.maximum((N ** 2).sum(0), 1e-300)
    work = float(sum(lay.F[c].ravel() @ sol.u[c].reshape(-1, 6)[:, :3].ravel() for c in range(len(lay.F))))
    return wa, wb, press, sol, work


def grow(lay: Layout, rule: Rule, turns: int = 60, start: float = 1.0) -> Layout:
    """Sections of the bars after `turns` rounds of growth. `start` = exponent of the price at the beginning (1 = no branching)."""
    lay = _symmetric(lay)
    a = np.where(lay.deck, 1.0, np.maximum(lay.a, 1e-6))
    parts = _parts(lay.X, lay.I, lay.J)
    orbit, _ok = bar_orbits(lay.I, lay.J, len(lay.X), lay.group)
    down = None
    bars = ~lay.deck
    for turn in range(turns):
        if turn % 5 == 0:
            check_cancelled()
        wa, wb, press, sol, _w = _energies(lay, rule, parts, a, down)
        down = sol.down
        alpha = start + (rule.alpha - start) * min(1.0, turn / max(1.0, 0.55 * turns))
        c = _price(lay, rule, lay.L, press) * alpha
        want = np.where(bars, (wa + 2.0 * wb) / np.maximum(c * a ** alpha, 1e-300), 0.0)
        want /= max(float((want * a * lay.L)[bars].sum() / max(float((a * lay.L)[bars].sum()), 1e-300)), 1e-300)
        new = a * np.clip(want, 1e-4, 1e4) ** 0.5
        new = new / max(float(new[bars].max()), 1e-300)
        mean = np.bincount(orbit, new) / np.bincount(orbit)
        a = np.where(bars, np.maximum(mean[orbit], 1e-7), 1.0)
        if turn % 4 == 3 or turn == turns - 1:
            keep = lay.deck | (a > (2e-4 if turn < 0.6 * turns else 2e-3))
            if not keep.all():
                lay, a, orbit = replace(lay, a=a).only(keep), a[keep], orbit[keep]
                parts = (parts[0][keep], parts[1][:, keep], parts[2][keep])
                _u, orbit = np.unique(orbit, return_inverse=True)
                bars = ~lay.deck
    return drop_unused(replace(lay, a=a))


def drop_unused(lay: Layout) -> Layout:
    """Remove points without bars (never points that carry a load)."""
    used = np.isin(lay.kind, (DECK, LOAD))
    used[lay.I] = used[lay.J] = True
    new = np.cumsum(used) - 1
    return replace(lay, X=lay.X[used], kind=lay.kind[used], stands=lay.stands[used], F=lay.F[:, used], I=new[lay.I], J=new[lay.J], group=[(new[p[used]], s) for p, s in lay.group])


def worth(lay: Layout, rule: Rule) -> float:
    """What the form costs: price of the material times the work of the loads (smaller is better)."""
    wa, wb, press, _sol, work = _energies(lay, rule, _parts(lay.X, lay.I, lay.J), lay.a, None)
    bars = ~lay.deck
    price = float((_price(lay, rule, lay.L, press) * lay.a ** rule.alpha)[bars].sum())
    return price * max(work, 1e-300) ** 0.5


# ------------------------------------------------------------------------------------------------ joints that move and merge
Allowed = Callable[[np.ndarray, np.ndarray], np.ndarray]


def _free_of(lay: Layout, allowed: Allowed) -> bool:
    b = ~lay.deck
    return bool(allowed(lay.X[lay.I[b]], lay.X[lay.J[b]]).all())


def _along_plate(lay: Layout) -> np.ndarray:
    """Limbs that run between two points of the same plate."""
    home = np.full(len(lay.X), -1)
    home[lay.I[lay.deck]] = lay.plate[lay.deck]
    home[lay.J[lay.deck]] = lay.plate[lay.deck]
    return ~lay.deck & (home[lay.I] >= 0) & (home[lay.I] == home[lay.J])


def merged(lay: Layout, i: int, j: int) -> Optional[Layout]:
    """Joint j goes into joint i, together with every mirror image of this pair."""
    n = len(lay.X)
    parent = np.arange(n)

    def root(q: int) -> int:
        while parent[q] != q:
            q = int(parent[q])
        return q

    for p, _s in lay.group:
        a, b = root(int(p[i])), root(int(p[j]))
        if a != b:
            if lay.kind[a] == FREE and lay.kind[b] != FREE:
                a, b = b, a
            if lay.kind[b] != FREE and not (lay.kind[a] == SUPPORT and lay.kind[b] == SUPPORT):
                return None
            parent[b] = a
    to = np.array([root(q) for q in range(n)])
    X = lay.X.copy()
    weight = np.full(n, 1e-9)
    np.add.at(weight, lay.I, np.where(lay.deck, 0.0, lay.a))
    np.add.at(weight, lay.J, np.where(lay.deck, 0.0, lay.a))
    for q in np.unique(to[to != np.arange(n)]):
        mates = np.flatnonzero(to == q)
        if lay.kind[q] == FREE or (lay.kind[mates] == SUPPORT).all():
            X[q] = np.average(lay.X[mates], axis=0, weights=weight[mates])
    I, J = to[lay.I], to[lay.J]
    ok = np.flatnonzero(I != J)
    if (to == np.arange(n)).all() or len(ok) == 0 or (~lay.deck[ok]).sum() == 0:
        return None
    key = np.minimum(I, J)[ok] * n + np.maximum(I, J)[ok]
    _u, first, inv = np.unique(key, return_index=True, return_inverse=True)
    area = np.bincount(inv.reshape(-1), lay.a[ok])
    F = np.zeros_like(lay.F)
    for k in range(len(F)):
        np.add.at(F[k], to, lay.F[k])
    used = to == np.arange(n)
    new = np.cumsum(used) - 1
    out = replace(lay, X=X, F=F).only(ok[first])
    out = replace(out, I=new[I[ok[first]]], J=new[J[ok[first]]], X=X[used], kind=lay.kind[used], stands=lay.stands[used], F=F[:, used], group=[(new[to[p]][used], s) for p, s in lay.group])
    a = np.where(out.deck, 1.0, area)
    double = _along_plate(out)                                                        # two limbs met under a plate: the plate itself does this work
    if double.any() and (~out.deck & ~double).any():
        out, a = out.only(~double), a[~double]
    a = np.where(out.deck, 1.0, a / a[~out.deck].max())
    return drop_unused(replace(out, a=a))


def merge_close(lay: Layout, rule: Rule, near: float, allowed: Allowed, worse: float = 1.10, together: Optional[Callable[[np.ndarray, np.ndarray], bool]] = None) -> Layout:
    """Joints closer than `near` become one while the form gets at most `worse` times as expensive."""
    value = worth(lay, rule)
    refused: set = set()
    for _round in range(200):
        check_cancelled()
        L, pairs = lay.L, []
        for e in np.flatnonzero((L < near) & ~lay.deck):
            pairs.append((float(L[e]), int(lay.I[e]), int(lay.J[e])))
        for what, reach in ((FREE, near), (SUPPORT, 0.8 * near)):
            ids = np.flatnonzero(lay.kind == what)
            if len(ids) > 1:
                pairs += [(float(np.linalg.norm(lay.X[ids[a]] - lay.X[ids[b]])), int(ids[a]), int(ids[b])) for a, b in cKDTree(lay.X[ids]).query_pairs(reach)
                          if what == FREE or (lay.stands[ids[a]] == lay.stands[ids[b]] and (together is None or together(lay.X[ids[a]], lay.X[ids[b]])))]
        for _d, i, j in sorted(pairs):
            mark = (tuple(np.round(lay.X[i], 2)), tuple(np.round(lay.X[j], 2)))
            if mark in refused:
                continue
            if lay.kind[i] == FREE and lay.kind[j] != FREE:
                i, j = j, i
            refused.add(mark)
            trial = None if lay.kind[j] != FREE and not (lay.kind[i] == SUPPORT and lay.kind[j] == SUPPORT) else merged(lay, i, j)
            if trial is None or not _free_of(trial, allowed):
                continue
            try:
                v = worth(trial, rule)
            except NoEquilibrium:
                continue
            if v <= worse * value:
                lay, value = trial, min(v, value)
                break
        else:
            return lay
    return lay


def move_joints(lay: Layout, rule: Rule, box: Tuple[np.ndarray, np.ndarray], allowed: Allowed, inside: Callable[[np.ndarray, np.ndarray], np.ndarray], steps: int = 24) -> Layout:
    """Free joints (and feet inside their areas) slide to where the form gets cheaper; the sections follow."""
    span = float(np.ptp(np.stack(box), axis=0).max())
    reach = 0.05 * span
    value = worth(lay, rule)
    for _it in range(steps):
        check_cancelled()
        g = _slope(lay, rule)
        can = np.isin(lay.kind, (FREE, SUPPORT))
        g[~can] = 0.0
        size = np.linalg.norm(g, axis=1)
        if size.max() < 1e-300:
            break
        step = -g / np.maximum(size, 0.2 * size.max())[:, None] * reach
        total = np.zeros_like(step)
        for p, s in lay.group:
            q = np.zeros_like(step)
            np.add.at(q, p, step * s)
            total += q
        X = lay.X + total / len(lay.group)
        fr, su = lay.kind == FREE, lay.kind == SUPPORT
        X[fr] = np.clip(X[fr], box[0], box[1])
        if su.any():
            X[su] = inside(lay.X[su], X[su])
        trial = replace(lay, X=X)
        if trial.L[~lay.deck].min() > 2e-3 * span and _free_of(trial, allowed):
            try:
                trial = grow(trial, rule, turns=3, start=rule.alpha)
                v = worth(trial, rule)
            except NoEquilibrium:
                v = math.inf
            if v < value * (1.0 - 1e-4):
                lay, value, reach = trial, v, min(1.3 * reach, 0.10 * span)
                continue
        reach *= 0.45
        if reach < 1.5e-3 * span:
            break
    return lay


def _slope(lay: Layout, rule: Rule) -> np.ndarray:
    """Change of log(worth) when a joint moves, from the stiffness of its bars (finite differences bar by bar)."""
    parts = _parts(lay.X, lay.I, lay.J)
    _wa, _wb, press, sol, work = _energies(lay, rule, parts, lay.a, None)
    A, Ih, Iv, Jt = _sections(lay, rule.r0 * np.sqrt(lay.a))
    Ih = np.where(lay.deck, rule.plate * Ih, Ih)
    U = _bar_u(lay, sol.u)
    bars = ~lay.deck
    price = _price(lay, rule, lay.L, press) * lay.a ** rule.alpha
    whole = float(price[bars].sum())
    g = np.zeros_like(lay.X)
    L = lay.L
    for c in range(3):
        for end, sign in ((lay.J, 1.0), (lay.I, -1.0)):
            h = 1e-4 * L
            P, Q = lay.X[lay.I].copy(), lay.X[lay.J].copy()
            (Q if sign > 0 else P)[:, c] += h
            m = len(L)
            Ka, Kb, Kt = _parts(np.concatenate([P, Q]), np.arange(m), np.arange(m) + m)
            dK = (A[:, None, None] * (Ka - parts[0]) + Ih[:, None, None] * (Kb[0] - parts[1][0]) + Iv[:, None, None] * (Kb[1] - parts[1][1]) + Jt[:, None, None] * (Kt - parts[2])) / h[:, None, None]
            dwork = -np.einsum("cmi,mij,cmj->m", U, dK, U)                            # softer bar: more work of the loads
            moved = replace(lay, X=np.concatenate([P, Q]), I=np.arange(m), J=np.arange(m) + m, kind=np.concatenate([lay.kind[lay.I], lay.kind[lay.J]]))
            dprice = (_price(moved, rule, moved.L, press) * lay.a ** rule.alpha - price) / h
            np.add.at(g[:, c], end, np.where(bars, 0.5 * dwork / work + dprice / whole, 0.5 * dwork / work))
    return g


def prune(lay: Layout, rule: Rule, limit: int, worse: float = 1.05) -> Layout:
    """Weak limbs go one symmetric group after another: always while there are more than `limit`, later only when it costs little."""
    lay = _symmetric(lay)
    while True:
        check_cancelled()
        bars = np.flatnonzero(~lay.deck)
        orbit, _ok = bar_orbits(lay.I, lay.J, len(lay.X), lay.group)
        value = worth(lay, rule)
        most = 0.45 if len(bars) > limit else 0.12
        size = {int(o): float((lay.a * lay.L)[orbit == o].max()) for o in np.unique(orbit[bars])}
        weak = sorted({int(orbit[e]) for e in bars if lay.a[e] < most}, key=size.get)[:8]
        threads = {int(orbit[e]) for e in bars if lay.a[e] < 0.03}                     # hair-thin limbs only disturb the form
        feet = {int(orbit[e]) for e in bars if SUPPORT in (lay.kind[lay.I[e]], lay.kind[lay.J[e]])}
        best = None
        for o in weak + sorted(feet - set(weak), key=size.get)[:8]:                   # a foot may also go, when the form gets no worse without it
            keep = orbit != o
            if not (~lay.deck[keep]).any():
                continue
            trial = drop_unused(lay.only(keep))
            if _loose_end(trial) or not _reaches(trial):
                continue
            try:
                trial = grow(trial, rule, turns=4, start=rule.alpha)
                v = worth(trial, rule)
            except NoEquilibrium:
                continue
            if o not in weak and v > 1.02 * value:
                continue
            if best is None or v < best[0]:
                best = (v, trial)
        if best is None or best[0] > value * (2.5 if len(bars) > limit else max(worse, 1.15 if threads else 1.0)):
            return lay
        lay = best[1]


def fork(lay: Layout, rule: Rule, allowed: Allowed, spread: float = 0.45) -> Layout:
    """Limbs that leave a joint side by side go together for a while and part later, when this is cheaper (branching)."""
    tried: set = set()
    for _round in range(60):
        check_cancelled()
        lay = _symmetric(lay)
        value, d, L = worth(lay, rule), lay.d, lay.L
        options = []
        for q in np.flatnonzero(lay.kind != DECK):
            ends = [(int(e), d[e], int(lay.J[e])) for e in np.flatnonzero((lay.I == q) & ~lay.deck)] + [(int(e), -d[e], int(lay.I[e])) for e in np.flatnonzero((lay.J == q) & ~lay.deck)]
            if len(ends) < 2:
                continue
            sets = [ends] if lay.kind[q] == SUPPORT else []
            sets += [[a, b] for i, a in enumerate(ends) for b in ends[i + 1:]]
            for group in sets:
                way = sum(v * lay.a[e] ** 0.5 for e, v, _o in group)
                way = way / max(float(np.linalg.norm(way)), 1e-9)
                if min(float(v @ way) for _e, v, _o in group) < spread:
                    continue
                options.append((-len(group), -min(float(v @ way) for _e, v, _o in group), int(q), [e for e, _v, _o in group], way, min(L[e] for e, _v, _o in group)))
        best = None
        for _n, _s, q, es, way, short in sorted(options, key=lambda t: t[:3])[:14]:
            mark = (tuple(np.round(lay.X[q], 1)), len(es), tuple(np.round(way, 2)))
            if mark in tried:
                continue
            for part in (0.55, 0.3):
                trial = _forked(lay, q, es, way * part * short)
                if trial is None or not _free_of(trial, allowed):
                    continue
                try:
                    trial = grow(trial, rule, turns=4, start=rule.alpha)
                    v = worth(trial, rule)
                except NoEquilibrium:
                    continue
                if v < 0.995 * value and (best is None or v < best[0]):
                    best = (v, trial)
                    break
            else:
                tried.add(mark)
            if best is not None and best[0] < 0.95 * value:
                break
        if best is None:
            return lay
        lay = best[1]
    return lay


def _forked(lay: Layout, q: int, es: List[int], shift: np.ndarray) -> Optional[Layout]:
    """A new joint near q takes over the bars `es`; the same in every mirror image."""
    n = len(lay.X)
    key = np.minimum(lay.I, lay.J) * n + np.maximum(lay.I, lay.J)
    where = {int(k): i for i, k in enumerate(key)}
    I, J = lay.I.copy(), lay.J.copy()
    new_x: List[np.ndarray] = []
    trunks: List[Tuple[int, int, float]] = []
    done: Dict[Any, int] = {}
    for p, s in lay.group:
        bars = []
        for e in es:
            a, b = int(p[lay.I[e]]), int(p[lay.J[e]])
            bars.append(where.get(min(a, b) * n + max(a, b), -1))
        if min(bars) < 0:
            return None
        node, mark = int(p[q]), (int(p[q]), tuple(sorted(bars)))
        if mark not in done:
            if any(set(mark[1]) & set(m[1]) for m in done if m[0] == node):            # two images want the same limb
                return None
            done[mark] = n + len(new_x)
            new_x.append(lay.X[node] + shift * s)
            for e in bars:
                if I[e] == node:
                    I[e] = done[mark]
                else:
                    J[e] = done[mark]
            trunks.append((node, done[mark], float(lay.a[bars].sum())))
    k = len(new_x)
    X = np.concatenate([lay.X, np.array(new_x)])
    F = np.concatenate([lay.F, np.zeros((len(lay.F), k, 3))], 1)
    ones = np.ones(k)
    out = Layout(X, np.concatenate([lay.kind, np.full(k, FREE)]), np.concatenate([lay.stands, np.zeros(k, bool)]), F, lay.names, np.concatenate([I, [t[0] for t in trunks]]).astype(int),
                 np.concatenate([J, [t[1] for t in trunks]]).astype(int), np.concatenate([lay.a, np.minimum([t[2] for t in trunks], 1.0)]), np.concatenate([lay.deck, np.zeros(k, bool)]), np.concatenate([lay.width, ones]),
                 np.concatenate([lay.thick, ones]), np.concatenate([lay.plate, np.full(k, -1)]).astype(int))
    span = float(np.ptp(X, axis=0).max())
    return drop_unused(replace(out, group=symmetries(X, out.kind, out.stands, F, 1e-3 * span)))


def _loose_end(lay: Layout) -> bool:
    """A free joint with one bar only: a stump."""
    count = np.bincount(np.concatenate([lay.I, lay.J]), minlength=len(lay.X))
    return bool(((lay.kind == FREE) & (count == 1)).any())


def adrift(lay: Layout) -> np.ndarray:
    """Loaded points and plate points that no chain of bars connects with a support."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(lay.X)
    _c, lab = connected_components(coo_matrix((np.ones(len(lay.I)), (lay.I, lay.J)), shape=(n, n)), directed=False)
    return np.flatnonzero(np.isin(lay.kind, (DECK, LOAD)) & ~np.isin(lab, lab[lay.kind == SUPPORT]))


def _reaches(lay: Layout) -> bool:
    """Every loaded point is connected with a support."""
    return not len(adrift(lay))


def pieces(lay: Layout) -> int:
    """Number of separate bodies (limbs and plates that hang together)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(lay.X)
    _c, lab = connected_components(coo_matrix((np.ones(len(lay.I)), (lay.I, lay.J)), shape=(n, n)), directed=False)
    return len(set(lab[lay.I].tolist()))


def joined(lay: Layout, allowed: Allowed, area: float = 0.25) -> Layout:
    """Separate bodies get the shortest allowed limb between them (often along the wall that both stand on) until all is one."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    for _round in range(12):
        n = len(lay.X)
        used = np.zeros(n, bool)
        used[lay.I] = used[lay.J] = True
        _c, lab = connected_components(coo_matrix((np.ones(len(lay.I)), (lay.I, lay.J)), shape=(n, n)), directed=False)
        if len(set(lab[used].tolist())) < 2:
            return lay
        ids = np.flatnonzero(used)
        a, b = np.triu_indices(len(ids), 1)
        a, b = ids[a], ids[b]
        other = lab[a] != lab[b]
        a, b = a[other], b[other]
        both_deck = (lay.kind[a] == DECK) & (lay.kind[b] == DECK)
        order = np.argsort(np.linalg.norm(lay.X[a] - lay.X[b], axis=1) * np.where(both_deck, 1.6, 1.0))
        pick = next((k for k in order[:400] if allowed(lay.X[a[k]][None], lay.X[b[k]][None])[0]), None)
        if pick is None:
            return lay
        new = sorted({(min(int(p[a[pick]]), int(p[b[pick]])), max(int(p[a[pick]]), int(p[b[pick]]))) for p, _s in lay.group})
        k = len(new)
        lay = replace(lay, I=np.concatenate([lay.I, [q[0] for q in new]]).astype(int), J=np.concatenate([lay.J, [q[1] for q in new]]).astype(int), a=np.concatenate([lay.a, np.full(k, area)]),
                      deck=np.concatenate([lay.deck, np.zeros(k, bool)]), width=np.concatenate([lay.width, np.ones(k)]), thick=np.concatenate([lay.thick, np.ones(k)]), plate=np.concatenate([lay.plate, np.full(k, -1)]).astype(int))
    return lay


def straighten(lay: Layout, rule: Rule, allowed: Allowed, worse: float = 1.04) -> Layout:
    """A free joint in the middle of one limb (two bars, nearly in line) is not needed."""
    while True:
        count = np.bincount(np.concatenate([lay.I[~lay.deck], lay.J[~lay.deck]]), minlength=len(lay.X))
        value = worth(lay, rule)
        for q in np.flatnonzero((lay.kind == FREE) & (count == 2)):
            e = np.flatnonzero((lay.I == q) | (lay.J == q))
            other = [int(lay.J[k] if lay.I[k] == q else lay.I[k]) for k in e]
            u, v = lay.X[other[0]] - lay.X[q], lay.X[other[1]] - lay.X[q]
            if float(u @ v) > -0.80 * float(np.linalg.norm(u) * np.linalg.norm(v)):
                continue
            trial = merged(lay, other[0] if lay.kind[other[0]] != FREE or np.linalg.norm(u) < np.linalg.norm(v) else other[1], int(q))
            if trial is None or not _free_of(trial, allowed):
                continue
            # the joint disappears, its neighbours stay where they were
            for p, _s in lay.group:
                for o in other:
                    k = int(np.argmin(np.linalg.norm(trial.X - lay.X[p[o]], axis=1)))
                    if trial.kind[k] == FREE:
                        trial.X[k] = lay.X[p[o]]
            try:
                w = worth(trial, rule)
            except NoEquilibrium:
                continue
            if w <= worse * value and _free_of(trial, allowed):
                lay = trial
                break
        else:
            return lay


# ------------------------------------------------------------------------------------------------ real sections
@dataclass
class Frame:
    r: np.ndarray                                    # radius of every limb [mm], 0 for strips of plates
    N: np.ndarray                                    # (cases, m)
    M: np.ndarray                                    # (cases, m) largest bending moment
    u: np.ndarray                                    # (cases, n, 3)
    reactions: np.ndarray                            # (cases, n, 3)
    balance_pct: float                               # largest force missing from the balance, share of the load
    euler: np.ndarray                                # (m,) load multiplier of the limb on its own, inf without compression
    stress: np.ndarray                               # (m,) largest stress / allowable, strips of plates too
    lifted: List[str]                                # cases in which some foot leaves the floor


def free_length(lay: Layout) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Length over which a bar can buckle, whether that stretch is rooted, and its number: a joint without a branch does not hold it sideways."""
    m = len(lay.I)
    lead, bars = list(range(m)), np.flatnonzero(~lay.deck)
    at: Dict[int, List[int]] = {}
    for e in bars:
        for q in (int(lay.I[e]), int(lay.J[e])):
            at.setdefault(q, []).append(int(e))

    def root(e: int) -> int:
        while lead[e] != e:
            e = lead[e]
        return e

    for q, es in at.items():
        if len(es) == 2 and lay.kind[q] == FREE:
            lead[root(es[0])] = root(es[1])
    run = np.array([root(e) for e in range(m)])
    total = np.bincount(run, np.where(lay.deck, 0.0, lay.L), minlength=m)[run]
    held = (lay.kind[lay.I] == SUPPORT) | (lay.kind[lay.J] == SUPPORT)
    rooted = np.bincount(run, held.astype(float), minlength=m)[run] > 0
    return np.where(lay.deck, lay.L, total), rooted, run


def size_limbs(lay: Layout, allow: float, E: float, density: float, r_min: float, bow: np.ndarray, sag: float, buckling_sf: float = 2.5, rounds: int = 14, slender: float = 50.0,
               body: float = 0.0, wish: Optional[np.ndarray] = None) -> Frame:
    """Sections for stress (axial force, bending, the bow of a curved limb), Euler's formula, sway and slenderness.

    `body`: radius of the strongest limb at least; the others keep the proportions that they had while growing.
    `wish`: radius per bar that the user wants, 0 = none; never below what stress and buckling need."""
    m, C, n = len(lay.I), len(lay.F), len(lay.X)
    L, bars = lay.L, ~lay.deck
    parts = _parts(lay.X, lay.I, lay.J)
    orbit, _ok = bar_orbits(lay.I, lay.J, n, lay.group)
    span, rooted, run = free_length(lay)
    floor = np.maximum(np.maximum(r_min, span / slender), body * np.sqrt(lay.a))
    r = np.where(bars, np.maximum(floor, 2.0 * r_min * np.sqrt(lay.a)), 0.0)
    e2, e3 = _axes(lay.d)
    sup = lay.kind == SUPPORT
    K_len = np.where(rooted, 2.0, 1.0)                               # a limb that rises from a support may sway with everything on it: twice its length in Euler's formula
    out: Optional[Frame] = None
    for it in range(rounds):
        check_cancelled()
        A, Ih, Iv, Jt = _sections(lay, r)
        K = E * (A[:, None, None] * parts[0] + Ih[:, None, None] * parts[1][0] + Iv[:, None, None] * parts[1][1] + Jt[:, None, None] * parts[2])
        F = lay.F.copy()
        own = np.where(bars, A, 0.0) * L * density * 1e-9 * 9.81 / 2.0
        for k in range(C):
            np.add.at(F[k, :, 2], lay.I, -own)
            np.add.at(F[k, :, 2], lay.J, -own)
        sol = _solve(lay, F, K)
        U = _bar_u(lay, sol.u)
        q = np.einsum("mij,cmj->cmi", K, U)                                           # forces on the bar ends
        N = np.einsum("cmi,mi->cm", q[:, :, 6:9], lay.d)
        M, M2, M3 = np.zeros((C, m)), np.zeros((C, m)), np.zeros((C, m))
        for s in (3, 9):
            b2, b3 = np.abs(np.einsum("cmi,mi->cm", q[:, :, s:s + 3], e2)), np.abs(np.einsum("cmi,mi->cm", q[:, :, s:s + 3], e3))
            M, M2, M3 = np.maximum(M, np.hypot(b2, b3)), np.maximum(M2, b2), np.maximum(M3, b3)
        twist = np.abs(np.einsum("cmi,mi->cm", q[:, :, 3:6], lay.d))
        M = M + np.abs(N) * bow + own * np.hypot(lay.d[:, 0], lay.d[:, 1]) * L / 4.0                # the bow of a limb and its own weight between the joints
        rs = np.where(bars, r, 1.0)
        round_s = np.hypot(np.abs(N) / (math.pi * rs ** 2) + 4.0 * M / (math.pi * rs ** 3), math.sqrt(3.0) * 2.0 * twist / (math.pi * rs ** 3))
        strip_s = np.abs(N) / (lay.width * lay.thick) + 6.0 * M2 / (lay.width * lay.thick ** 2) + 6.0 * M3 / (lay.thick * lay.width ** 2)
        stress = np.where(bars, round_s, strip_s).max(0) / allow
        p = np.maximum(-N, 0.0).max(0)
        euler = np.where(bars & (p > 1e-9), math.pi ** 3 * E * r ** 4 / 4.0 / np.maximum(K_len * span, 1e-9) ** 2 / np.maximum(p, 1e-9), np.inf)
        node = np.zeros((C, n, 3))
        for k in range(C):
            np.add.at(node[k], lay.I, q[k, :, :3])
            np.add.at(node[k], lay.J, q[k, :, 6:9])
        react = np.where(sup[None, :, None], node - F, 0.0)
        miss = max(max(float(np.abs((node[k] - F[k])[~sup]).max(initial=0.0)), float(np.abs(react[k].sum(0) + F[k].sum(0)).max())) / max(float(np.linalg.norm(F[k].sum(0))), float(np.abs(F[k]).max()), 1e-9)
                   for k in range(C))
        feet = np.flatnonzero(sup & lay.stands)
        lifted = [lay.names[k] for k in range(C) if len(feet) and not sol.down[k].all()]
        out = Frame(r.copy(), N, M, sol.u.reshape(C, n, 6)[:, :, :3], react, 100.0 * miss, euler, stress, lifted)
        if it == rounds - 1:
            break
        need = r * np.clip(np.maximum(stress, 1e-6) ** 0.36, 0.70, 1.6)
        need = np.maximum(need, (4.0 * buckling_sf * p * (K_len * span) ** 2 / (math.pi ** 3 * E)) ** 0.25)
        move = float(np.linalg.norm(out.u[:, ~sup], axis=2).max()) if (~sup).any() else 0.0
        must = np.maximum(np.maximum(need, r_min), span / slender)
        need = np.maximum(need, floor)
        if move > 0.97 * sag:
            k = int(np.argmax([float(np.linalg.norm(out.u[c_][~sup], axis=1).max()) for c_ in range(C)]))          # stiffer where the work of bending is done, not everywhere
            work = np.where(bars, np.einsum("mi,mi->m", q[k], U[k]) / np.maximum(math.pi * rs ** 2 * L, 1e-9), 0.0)
            share = work * rs ** 2 * L
            usual = float((work * share)[bars].sum() / max(float(share[bars].sum()), 1e-300))
            lead = np.clip((np.maximum(work, 0.0) / max(usual, 1e-300)) ** 0.2, 0.75, 1.15)
            need = np.maximum(need, r * min(1.25, (move / sag) ** 0.25) * lead)
        if wish is not None:
            need = np.where(wish > 0.0, np.maximum(must, wish), need)
        one = np.zeros(m)                                                             # a limb without a branch has nearly one thickness from end to end
        np.maximum.at(one, run, np.where(bars, need, 0.0))
        need = np.maximum(need, 0.8 * one[run])
        top = np.zeros(int(orbit.max()) + 1)
        np.maximum.at(top, orbit, need)
        need = np.where(bars, top[orbit], 0.0)
        r = np.where(bars, need if it < 4 else 0.5 * (r + need), 0.0)
    assert out is not None
    return out


def without_idle(lay: Layout, size: Callable[[Layout], Frame], sag: float, least: int = 3) -> Layout:
    """Limbs that hardly work at their smallest practical thickness go, when the rest holds without them and gets lighter."""
    for _round in range(24):
        check_cancelled()
        lay = _symmetric(lay)
        fr = size(lay)
        bars = np.flatnonzero(~lay.deck)
        orbit, _ok = bar_orbits(lay.I, lay.J, len(lay.X), lay.group)
        work = {int(o): float((fr.stress * fr.r ** 2)[(orbit == o) & ~lay.deck].max()) for o in np.unique(orbit[bars])}          # what a limb carries, not how thin it is
        top = max(work.values())
        mass = float((fr.r ** 2 * lay.L).sum())
        for o in sorted((o for o in work if work[o] < 0.04 * top), key=work.get)[:6]:
            keep = orbit != o
            if int((~lay.deck[keep]).sum()) < least:
                continue
            trial = drop_unused(lay.only(keep))
            if _loose_end(trial) or not _reaches(trial) or pieces(trial) > pieces(lay):
                continue
            try:
                f = size(trial)
            except NoEquilibrium:
                continue
            moved = float(np.linalg.norm(f.u[:, trial.kind != SUPPORT], axis=2).max())
            if float((f.r ** 2 * trial.L).sum()) < mass and f.stress[~trial.deck].max() < 1.02 and f.stress[trial.deck].max(initial=0.0) <= max(1.0, fr.stress[lay.deck].max(initial=0.0)) and f.euler.min() > 2.45 and moved <= 1.02 * sag and set(f.lifted) <= set(fr.lifted):
                lay = trial
                break
        else:
            return lay
    return lay


def seed(X: np.ndarray, kind: np.ndarray, stands: np.ndarray, F: np.ndarray, names: List[str], I: np.ndarray, J: np.ndarray, strips: Dict[str, np.ndarray]) -> Layout:
    """All allowed bars, equally thin, and the strips of the plates (`strips`: I, J, width, thick, plate)."""
    X, F = np.asarray(X, dtype=np.float64), np.asarray(F, dtype=np.float64)
    k, s = len(I), len(strips["I"])
    lay = Layout(X, kind, stands, F, names, np.concatenate([I, strips["I"]]).astype(int), np.concatenate([J, strips["J"]]).astype(int), np.concatenate([np.full(k, 0.05), np.ones(s)]),
                 np.concatenate([np.zeros(k, bool), np.ones(s, bool)]), np.concatenate([np.ones(k), strips["width"]]), np.concatenate([np.ones(k), strips["thick"]]), np.concatenate([np.full(k, -1), strips["plate"]]).astype(int))
    span = float(np.ptp(X, axis=0).max())
    lay = replace(lay, group=symmetries(X, kind, stands, F, 1e-4 * span))
    for p, _s in lay.group[1:]:                                                       # a symmetric task gets a symmetric choice of bars: one that lost its mirror image to a rounding error goes too
        n = len(X)
        key = np.minimum(lay.I, lay.J) * n + np.maximum(lay.I, lay.J)
        a, b = p[lay.I], p[lay.J]
        lay = lay.only(np.isin(np.minimum(a, b) * n + np.maximum(a, b), key))
    return lay

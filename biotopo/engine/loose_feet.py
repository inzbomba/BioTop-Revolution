"""What happens when the feet are not bolted down: may friction alone keep the thing as strong as computed?

The check holds every foot still, and then the floor takes the outward push of slanted legs. A tie between two feet gets no
force in that model, however strong it is, because its ends do not move; lowering it to the floor makes its share smaller still. Here
the same body is computed once more with feet that may slide. The floor gives sideways only what balances the load as a
whole, shared by the feet in proportion to their pressure, and nothing against the push of the legs: that goes into the tie or into
bending. This is a state of balance the thing can reach without a screw. When friction covers it and the numbers of the check stay
almost the same, the feet need no screws. When they do not, the notice says what the loose feet would change.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

SAME = 0.9                       # the safety factors with loose feet are at least this part of the computed ones
SPREAD = 1.0 / 300.0             # and two feet move apart by at most this part of their distance: the shape for buckling and deflection is then the same


def floor_share(at: np.ndarray, press: np.ndarray, load: np.ndarray, turn: float) -> np.ndarray:
    """Sideways force of the floor on every foot (n, 2) that balances the sideways load (x, y) and its turning about the z axis through the
    origin: the smallest one, measured by the pressure of the feet. `at`: middles of the feet (n, 2)."""
    n, w = len(at), np.maximum(press, 1e-6 * max(float(press.max(initial=0.0)), 1e-12))
    A = np.zeros((3, 2 * n))
    A[0, 0::2], A[1, 1::2] = 1.0, 1.0
    A[2, 0::2], A[2, 1::2] = -at[:, 1], at[:, 0]
    W = np.repeat(w, 2)
    lam = np.linalg.lstsq((A * W) @ A.T, -np.array([load[0], load[1], turn]), rcond=1e-12)[0]
    return (W * (A.T @ lam)).reshape(n, 2)


def check(fem: Any, patches: Sequence[Tuple[Sequence[Any], np.ndarray]], fixed_dofs: np.ndarray, rhs: Sequence[np.ndarray], push: Sequence[np.ndarray], names: Sequence[str], which: Sequence[int],
          friction: float, solve: Callable[[List[np.ndarray], np.ndarray], List[np.ndarray]], factors: Callable[[np.ndarray, int], Tuple[float, float]], held: Dict[str, float]) -> Optional[Dict[str, Any]]:
    """`patches`: all the places of contact, feet that only stand; `push`: reactions of the held feet per case (nn, 3); `which`: the cases that
    friction did not cover; `factors(u, case)`: (safety factor, that of the weakest place); `held`: the same two of the check."""
    if len(patches) < 2:
        return None
    nodes = [nd for _z, nd in patches]
    middle = np.array([fem.nxyz[nd].mean(0) for nd in nodes])
    on = np.zeros(fem.ndof, bool)
    on[fixed_dofs] = True
    if not all(on[3 * nd].all() and on[3 * nd + 1].all() and on[3 * nd + 2].all() for nd in nodes):
        return None                                                             # somebody already said how these feet move
    foot = np.concatenate(nodes)
    on[3 * foot] = on[3 * foot + 1] = False
    a, b = nodes[0], nodes[int(np.argmax(np.linalg.norm(middle - middle[0], axis=1)))]
    pin, far = a[int(np.argmin(np.linalg.norm(fem.nxyz[a] - middle[0], axis=1)))], b[int(np.argmin(np.linalg.norm(fem.nxyz[b] - fem.nxyz[b].mean(0), axis=1)))]
    along = np.abs(fem.nxyz[far] - fem.nxyz[pin])
    on[[3 * pin, 3 * pin + 1, 3 * far + int(along[0] >= along[1])]] = True          # only the place on the floor; the loads below balance, so these three carry nothing

    loads = []
    given = []
    for i in which:
        f = rhs[i].reshape(-1, 3)
        share = floor_share(middle[:, :2], np.array([push[i][nd, 2].sum() for nd in nodes]), f[:, :2].sum(0), float((fem.nxyz[:, 0] * f[:, 1] - fem.nxyz[:, 1] * f[:, 0]).sum()))
        g = f.copy()
        for nd, t in zip(nodes, share):
            g[nd, :2] += t / len(nd)
        loads.append(g.ravel())
        given.append(share)
    us = solve(loads, np.flatnonzero(on))
    out: Dict[str, Any] = {"ok": True, "cases": [names[i] for i in which]}
    worst_grip, sf, sf_max, spread, apart = 0.0, 99.0, 99.0, 0.0, 0.0
    for u, g, share, i in zip(us, loads, given, which):
        r = fem.reactions(u, g)
        for nd, t in zip(nodes, share):
            up, side = float(r[nd, 2].sum()), t + r[nd, :2].sum(0)
            grip = float(np.linalg.norm(side)) / max(friction * up, 1e-300) if up > 0.0 else (0.0 if np.linalg.norm(side) + abs(up) <= 1e-2 * float(np.abs(r[foot, 2]).sum()) else float("inf"))
            worst_grip = max(worst_grip, grip)
        p98, least = factors(u, i)
        sf, sf_max = min(sf, p98), min(sf_max, least)
        moved = np.array([u.reshape(-1, 3)[nd].mean(0) for nd in nodes])
        for p in range(len(nodes)):
            for q in range(p):
                gap = float(np.linalg.norm(middle[p] - middle[q])) * fem.scale
                more = abs(float(np.dot(moved[p] - moved[q], (middle[p] - middle[q]) / max(gap / fem.scale, 1e-12))))
                spread, apart = max(spread, more / max(gap, 1e-12)), max(apart, more)
    out.update(held_sf_p98=float(f"{held['sf_p98']:.4g}"), held_sf_max_excl=float(f"{held['sf_max_excl']:.4g}"), sf_p98=float(f"{sf:.4g}"), sf_max_excl=float(f"{sf_max:.4g}"), grip_used=float(f"{min(worst_grip, 1e6):.3g}"), feet_apart_mm=float(f"{apart:.3g}"), spread=float(f"{spread:.3g}"))
    out["ok"] = bool(worst_grip <= 1.0 and sf >= SAME * held["sf_p98"] and sf_max >= SAME * held["sf_max_excl"] and spread <= SPREAD)
    return out


def stand_free(feet: Any) -> bool:
    """The computed numbers are true for feet without screws, too."""
    return isinstance(feet, dict) and isinstance(feet.get("loose"), dict) and feet["loose"].get("ok") is True


def words(g: Dict[str, Any]) -> Tuple[str, str]:
    """After the check on loose feet: what they change."""
    from biotopo.notices import pl_num

    q = g["loose"]
    mm, sf, was = f"{q['feet_apart_mm']:.2g}", f"{q['sf_max_excl']:.3g}", f"{q['held_sf_max_excl']:.3g}"
    if q["ok"]:
        side, grip = f"{g['sideways_n']:.3g}", f"{g['friction_n']:.3g}"
        return (f"Stopy nie potrzebują śrub. Nogi rozpychają je mocniej ({pl_num(side)} N), niż utrzyma tarcie (ok. {pl_num(grip)} N), ale ten rozpór przejmuje sama rzecz (ściąg albo sztywne połączenia). "
                f"Policzono ją jeszcze raz na stopach, które mogą się przesunąć: zapas w najsłabszym miejscu {pl_num(sf)}, przy nieruchomych {pl_num(was)}, a stopy odsuwają się od siebie o {pl_num(mm)} mm.",
                f"The feet need no screws. The legs push them outwards harder ({side} N) than friction holds (about {grip} N), but the thing itself takes this push (a tie or stiff joints). "
                f"It was computed once more with feet that may slide: safety factor in the weakest place {sf}, with fixed feet {was}, and the feet move apart by {mm} mm.")
    slip = q["grip_used"] > 1.0
    return (f"Na stopach, które mogą się przesunąć, zapas w najsłabszym miejscu wynosi {pl_num(sf)} zamiast {pl_num(was)}, a stopy rozjeżdżają się o {pl_num(mm)} mm{' i nadal nie wystarcza im tarcia' if slip else ''}. Ściąg blisko podłogi zmniejsza ten rozjazd.",
            f"With feet that may slide the safety factor in the weakest place is {sf} instead of {was}, and the feet move apart by {mm} mm{' and friction is still not enough for them' if slip else ''}. A tie close to the floor makes this smaller.")

"""Thin shells and bars: finite elements on the middle surface, where the thickness is a number and not a count of grid cells.

Sheets: flat triangles with 6 unknowns per node, bending by the discrete Kirchhoff triangle (Batoz 1980), membrane by the
optimal triangle with drilling rotations (Felippa 2003). Bars: Timoshenko beams of round section. Both have a geometric
stiffness, so buckling comes from the same matrices. Parts that overlap in space are tied by rigid arms (`Model.tie`).
Units: N and mm of the real object. Tests against hand calculations: tests/test_v18_thin_skin.py.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from biotopo.engine.cancel import check_cancelled

SHEAR = 0.9                                # shear factor of a full round section


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-300)


def plane_stiffness(E: float, nu: float) -> np.ndarray:
    return E / (1.0 - nu * nu) * np.array([[1.0, nu, 0.0], [nu, 1.0, 0.0], [0.0, 0.0, 0.5 * (1.0 - nu)]])


def triangle_frames(p: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Local axes (n, 3, 3; rows are x, y, normal), plane coordinates (n, 3, 2) and areas of the triangles `p` (n, 3, 3)."""
    ex = _unit(p[:, 1] - p[:, 0])
    normal = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    area = 0.5 * np.linalg.norm(normal, axis=1)
    ez = _unit(normal)
    R = np.stack([ex, np.cross(ez, ex), ez], axis=1)
    return R, np.einsum("nij,nkj->nki", R[:, :2], p - p[:, :1]), area


def bending_b(xy: np.ndarray, area: np.ndarray, xi: float, eta: float) -> np.ndarray:
    """Curvatures (n, 3, 9) of the discrete Kirchhoff triangle at (xi, eta) from (w, dw/dy, -dw/dx) of its corners."""
    x, y = xy[..., 0], xy[..., 1]
    P, q, r, t = {}, {}, {}, {}
    for k, (i, j) in {4: (1, 2), 5: (2, 0), 6: (0, 1)}.items():
        a, b = x[:, i] - x[:, j], y[:, i] - y[:, j]
        l2 = a * a + b * b
        P[k], q[k], r[k], t[k] = -6 * a / l2, 3 * a * b / l2, 3 * b * b / l2, -6 * b / l2
    u, v = 1.0 - 2.0 * xi, 1.0 - 2.0 * eta
    hx_xi = np.stack([P[6] * u + (P[5] - P[6]) * eta, q[6] * u - (q[5] + q[6]) * eta, -4 + 6 * (xi + eta) + r[6] * u - eta * (r[5] + r[6]),
                      -P[6] * u + eta * (P[4] + P[6]), q[6] * u - eta * (q[6] - q[4]), -2 + 6 * xi + r[6] * u + eta * (r[4] - r[6]),
                      -eta * (P[5] + P[4]), eta * (q[4] - q[5]), -eta * (r[5] - r[4])], 1)
    hy_xi = np.stack([t[6] * u + eta * (t[5] - t[6]), 1 + r[6] * u - eta * (r[5] + r[6]), -q[6] * u + eta * (q[5] + q[6]),
                      -t[6] * u + eta * (t[4] + t[6]), -1 + r[6] * u + eta * (r[4] - r[6]), -q[6] * u - eta * (q[4] - q[6]),
                      -eta * (t[4] + t[5]), eta * (r[4] - r[5]), -eta * (q[4] - q[5])], 1)
    hx_eta = np.stack([-P[5] * v - xi * (P[6] - P[5]), q[5] * v - xi * (q[5] + q[6]), -4 + 6 * (xi + eta) + r[5] * v - xi * (r[5] + r[6]),
                       xi * (P[4] + P[6]), xi * (q[4] - q[6]), -xi * (r[6] - r[4]),
                       P[5] * v - xi * (P[4] + P[5]), q[5] * v + xi * (q[4] - q[5]), -2 + 6 * eta + r[5] * v + xi * (r[4] - r[5])], 1)
    hy_eta = np.stack([-t[5] * v - xi * (t[6] - t[5]), 1 + r[5] * v - xi * (r[5] + r[6]), -q[5] * v + xi * (q[5] + q[6]),
                       xi * (t[4] + t[6]), xi * (r[4] - r[6]), -xi * (q[4] - q[6]),
                       t[5] * v - xi * (t[4] + t[5]), -1 + r[5] * v + xi * (r[4] - r[5]), -q[5] * v - xi * (q[4] - q[5])], 1)
    x31, y31, x12, y12 = (c[:, None] for c in (x[:, 2] - x[:, 0], y[:, 2] - y[:, 0], x[:, 0] - x[:, 1], y[:, 0] - y[:, 1]))
    B = np.stack([y31 * hx_xi + y12 * hx_eta, -x31 * hy_xi - x12 * hy_eta, -x31 * hx_xi - x12 * hx_eta + y31 * hy_xi + y12 * hy_eta], 1)
    return B / (2.0 * area)[:, None, None]


def membrane_l(xy: np.ndarray, area: np.ndarray) -> np.ndarray:
    """(n, 3, 9): mean membrane strain of the triangle from (u, v, drilling rotation) of its corners (alpha = 3/2)."""
    x, y, ab = xy[..., 0], xy[..., 1], 1.5
    d = lambda c, i, j: c[:, i] - c[:, j]                                                                                    # noqa: E731
    o = np.zeros(len(xy))
    cols = []
    for i, j, k in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
        yjk, xkj = d(y, j, k), d(x, k, j)
        cols += [np.stack([yjk, o, xkj], 1), np.stack([o, xkj, yjk], 1),
                 np.stack([ab / 6 * yjk * (d(y, i, k) - d(y, j, i)), ab / 6 * xkj * (d(x, k, i) - d(x, i, j)),
                           ab / 3 * (d(x, k, i) * d(y, i, k) - d(x, i, j) * d(y, j, i))], 1)]
    return np.stack(cols, 2) / (2.0 * area)[:, None, None]


def membrane_k(xy: np.ndarray, area: np.ndarray, D: np.ndarray, t: np.ndarray, nu: float) -> np.ndarray:
    """Membrane stiffness (n, 9, 9), unknowns (u, v, drilling) of every corner."""
    x, y, A = xy[..., 0], xy[..., 1], area
    V = A * t
    L = membrane_l(xy, area)
    K = np.einsum("nia,ij,njb,n->nab", L, D, L, V)
    x12, x23, x31 = x[:, 0] - x[:, 1], x[:, 1] - x[:, 2], x[:, 2] - x[:, 0]
    y12, y23, y31 = y[:, 0] - y[:, 1], y[:, 1] - y[:, 2], y[:, 2] - y[:, 0]
    x21, x32, x13, y21, y32, y13 = -x12, -x23, -x31, -y12, -y23, -y31
    l21, l32, l13 = x21 ** 2 + y21 ** 2, x32 ** 2 + y32 ** 2, x13 ** 2 + y13 ** 2
    o, a4 = np.zeros_like(A), 4.0 * A
    T = np.stack([np.stack([x32, y32, a4 * (i == 0), x13, y13, a4 * (i == 1), x21, y21, a4 * (i == 2)], 1) for i in range(3)], 1) / a4[:, None, None]
    Te = np.stack([np.stack([y23 * y13 * l21, y31 * y21 * l32, y12 * y32 * l13], 1), np.stack([x23 * x13 * l21, x31 * x21 * l32, x12 * x32 * l13], 1),
                   np.stack([(y23 * x31 + x32 * y13) * l21, (y31 * x12 + x13 * y21) * l32, (y12 * x23 + x21 * y32) * l13], 1)], 1) / (4.0 * A * A)[:, None, None]
    En = np.einsum("nia,ij,njb->nab", Te, D, Te)
    b = (1, 2, 1, 0, 1, -1, -1, -1, -2)
    rows = ((0, 1, 2, 3, 4, 5, 6, 7, 8), (8, 6, 7, 2, 0, 1, 5, 3, 4), (4, 5, 3, 7, 8, 6, 1, 2, 0))
    ll = np.stack([l21, l32, l13], 1)
    Q = [np.array([b[i] for i in m], float).reshape(3, 3)[None] / ll[:, :, None] * (2.0 * A / 3.0)[:, None, None] for m in rows]
    Kt = sum(np.einsum("nia,nij,njb->nab", q, En, q) for q in ((Q[0] + Q[1]) / 2, (Q[1] + Q[2]) / 2, (Q[2] + Q[0]) / 2))
    b0 = max(0.5 * (1.0 - 4.0 * nu * nu), 0.01)
    return K + np.einsum("nia,nij,njb,n->nab", T, Kt, T, 0.75 * b0 * V)


_M = np.array([0, 1, 5, 6, 7, 11, 12, 13, 17])            # membrane unknowns of the 18 local ones
_B = np.array([2, 3, 4, 8, 9, 10, 14, 15, 16])            # bending: w, rotation about x (dw/dy), rotation about y (-dw/dx)
_MID = ((0.5, 0.0), (0.5, 0.5), (0.0, 0.5))
_CORNER = ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0))


class Model:
    """Nodes, sheets of triangles, bars and rigid ties. Add everything, then `solve` and `buckling`."""

    def __init__(self, E: float, nu: float):
        self.E, self.nu = float(E), float(nu)
        self.xyz = np.zeros((0, 3))
        self.tri, self.t = np.zeros((0, 3), np.int64), np.zeros(0)
        self.bar, self.r = np.zeros((0, 2), np.int64), np.zeros(0)
        self.bar_up, self.strip = np.zeros((0, 3)), np.zeros(0)
        self.share = np.zeros(0)                                           # part of the section of a bar that no thicker bar already has
        self.ties: List[Tuple[int, np.ndarray, np.ndarray]] = []           # (node, masters, weights): the masters carry it with a rigid arm
        self._lu: Any = None

    def add_sheet(self, xyz: np.ndarray, tri: np.ndarray, t: Any) -> np.ndarray:
        n0 = len(self.xyz)
        self.xyz = np.vstack([self.xyz, xyz])
        self.tri = np.vstack([self.tri, np.asarray(tri, np.int64) + n0])
        self.t = np.concatenate([self.t, np.broadcast_to(np.asarray(t, float), (len(tri),))])
        return np.arange(n0, n0 + len(xyz))

    def add_bar(self, xyz: np.ndarray, radius: np.ndarray, share: Optional[np.ndarray] = None) -> np.ndarray:
        """A chain of beams through `xyz`, `radius` at every point; `share` of every beam: what of its section is its own."""
        n0, n = len(self.xyz), len(xyz)
        ids = np.arange(n0, n0 + n)
        self.xyz = np.vstack([self.xyz, xyz])
        self.bar = np.vstack([self.bar, np.c_[ids[:-1], ids[1:]]])
        self.r = np.concatenate([self.r, 0.5 * (np.asarray(radius)[:-1] + np.asarray(radius)[1:])])
        self.bar_up = np.vstack([self.bar_up, np.zeros((n - 1, 3))])
        self.strip = np.concatenate([self.strip, np.zeros(n - 1)])
        self.share = np.concatenate([self.share, np.ones(n - 1) if share is None else np.asarray(share, float)])
        return ids

    # ------------------------------------------------------------------ matrices
    def _tie_matrix(self) -> Tuple[sp.csr_matrix, np.ndarray]:
        """(T, free nodes): all unknowns = T x unknowns of the nodes that are not tied. Ties may lead to tied nodes, never in a circle."""
        n = len(self.xyz)
        slave = np.zeros(n, bool)
        rows, cols, vals = [], [], []
        for s, m, w in self.ties:
            slave[s] = True
            for a, wa in zip(m, w):
                d = self.xyz[s] - self.xyz[a]
                for i in range(6):
                    rows.append(6 * s + i), cols.append(6 * a + i), vals.append(wa)
                for i, j, v in ((0, 4, d[2]), (0, 5, -d[1]), (1, 3, -d[2]), (1, 5, d[0]), (2, 3, d[1]), (2, 4, -d[0])):      # rotation x arm
                    rows.append(6 * s + i), cols.append(6 * a + j), vals.append(wa * v)
        keep = np.flatnonzero(np.repeat(~slave, 6))
        own = sp.csr_matrix((np.ones(len(keep)), (keep, keep)), shape=(6 * n, 6 * n))
        T = own + sp.csr_matrix((vals, (rows, cols)), shape=(6 * n, 6 * n))
        for _ in range(12):
            if T[:, np.flatnonzero(np.repeat(slave, 6))].nnz == 0:
                break
            T = (T @ T).tocsr()
            T.eliminate_zeros()
        else:
            raise ValueError("ties lead in a circle")
        return T[:, keep].tocsr(), np.flatnonzero(~slave)

    def _triangles(self) -> None:
        R, xy, area = triangle_frames(self.xyz[self.tri])
        D = plane_stiffness(self.E, self.nu)
        K = np.zeros((len(self.tri), 18, 18))
        K[np.ix_(range(len(K)), _M, _M)] = membrane_k(xy, area, D, self.t, self.nu)
        kb = np.zeros((len(K), 9, 9))
        for a, b in _MID:
            B = bending_b(xy, area, a, b)
            kb += np.einsum("nia,ij,njb,n->nab", B, D, B, area / 3.0 * self.t ** 3 / 12.0)
        K[np.ix_(range(len(K)), _B, _B)] = kb
        self.tri_R, self.tri_xy, self.tri_area = R, xy, area
        self.tri_K = _rotate(K, R, 6)
        self.tri_dof = (6 * self.tri[:, :, None] + np.arange(6)).reshape(len(self.tri), 18)

    def _bars(self) -> None:
        p, q = self.xyz[self.bar[:, 0]], self.xyz[self.bar[:, 1]]
        L = np.linalg.norm(q - p, axis=1)
        ex = _unit(q - p)
        up = self.bar_up - np.einsum("ij,ij->i", self.bar_up, ex)[:, None] * ex
        bad = np.linalg.norm(up, axis=1) < 0.1
        ref = np.where(np.abs(ex[:, 2:3]) < 0.9, [[0.0, 0.0, 1.0]], [[1.0, 0.0, 0.0]])
        up[bad] = (ref - np.einsum("ij,ij->i", ref, ex)[:, None] * ex)[bad]
        ez = _unit(up)                                                     # local z: away from the sheet the bar lies on
        R = np.stack([ex, np.cross(ez, ex), ez], 1)
        r, G = self.r, self.E / (2.0 * (1.0 + self.nu))
        own = np.maximum(self.share, 1e-3)
        A, I = np.pi * r ** 2, np.pi * r ** 4 / 4.0
        cut = np.minimum(self.strip, 0.5 * np.pi * r)                      # the sheet runs through the bar: its strip is already in the sheet
        A_, Iy, Iz = A - np.minimum(2.0 * r * cut, 0.5 * A), I - np.minimum(2.0 * r * cut ** 3 / 12.0, 0.5 * I), I - np.minimum(cut * (2.0 * r) ** 3 / 12.0, 0.5 * I)
        A, I, A_, Iy, Iz = A * own, I * own, A_ * own, Iy * own, Iz * own
        K = np.zeros((len(L), 12, 12))
        for i, j, k in ((0, 6, self.E * A_ / L), (3, 9, G * 2.0 * I / L)):
            K[:, i, i] = K[:, j, j] = k
            K[:, i, j] = K[:, j, i] = -k
        for (v1, r1, v2, r2), I_, s in (((1, 5, 7, 11), Iz, 1.0), ((2, 4, 8, 10), Iy, -1.0)):
            phi = 12.0 * self.E * I_ / (G * SHEAR * A * L ** 2)
            c = self.E * I_ / (L ** 3 * (1.0 + phi))
            ids = [v1, r1, v2, r2]
            k = np.empty((len(L), 4, 4))
            k[:, 0, 0] = k[:, 2, 2] = 12 * c
            k[:, 0, 2] = k[:, 2, 0] = -12 * c
            k[:, 0, 1] = k[:, 1, 0] = k[:, 0, 3] = k[:, 3, 0] = s * 6 * L * c
            k[:, 1, 2] = k[:, 2, 1] = k[:, 2, 3] = k[:, 3, 2] = -s * 6 * L * c
            k[:, 1, 1] = k[:, 3, 3] = (4 + phi) * L ** 2 * c
            k[:, 1, 3] = k[:, 3, 1] = (2 - phi) * L ** 2 * c
            K[np.ix_(range(len(L)), ids, ids)] = k
        self.bar_R, self.bar_L, self.bar_A, self.bar_Ae, self.bar_K0 = R, L, A, A_, K
        self.bar_Wy, self.bar_Wz, self.bar_Wt = Iy / r, Iz / r, 2.0 * I / r                 # the same sections as in the stiffness, so what is left of a bar carries its whole moment
        self.bar_K = _rotate(K, R, 4)
        self.bar_dof = (6 * self.bar[:, :, None] + np.arange(6)).reshape(len(self.bar), 12)

    def _sum(self, parts: Sequence[Tuple[np.ndarray, np.ndarray]]) -> sp.csr_matrix:
        n = 6 * len(self.xyz)
        out = sp.csr_matrix((n, n))
        for dof, K in parts:
            m = dof.shape[1]
            out = out + sp.csr_matrix((K.ravel(), (np.repeat(dof, m, 1).ravel(), np.tile(dof, (1, m)).ravel())), shape=(n, n))
        return out

    def factor(self, fixed: np.ndarray) -> None:
        """`fixed`: unknowns (6 x node + 0..5) held by the supports; a held node must not be tied."""
        check_cancelled()
        self._triangles(), self._bars()
        self.T, free_nodes = self._tie_matrix()
        self.lead = (6 * free_nodes[:, None] + np.arange(6)).ravel()
        full = np.zeros(6 * len(self.xyz), bool)
        full[fixed] = True
        self.free = np.flatnonzero(~full[(6 * free_nodes[:, None] + np.arange(6)).ravel()])
        self.Tf = self.T[:, self.free].tocsr()
        self.K_all = self._sum([(self.tri_dof, self.tri_K), (self.bar_dof, self.bar_K)])
        K = (self.Tf.T @ self.K_all @ self.Tf).tocsc()
        self.scale = 1.0 / np.sqrt(np.maximum(K.diagonal(), 1e-300))       # shifts and rotations have different units
        S = sp.diags(self.scale)
        self.K = (S @ K @ S).tocsc()
        check_cancelled()
        self.release()
        self.hold()
        piv = np.abs(self._lu.U.diagonal())
        self.weak = float(piv.min() / piv.max())                           # near zero: some part is not held

    def hold(self) -> None:
        """The factors, by far the largest thing in memory; `release` them while another model is computed."""
        if self._lu is None:
            self._lu = spla.splu(self.K, permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options=dict(SymmetricMode=True))

    def release(self) -> None:
        self._lu = None

    def solve(self, f: np.ndarray) -> np.ndarray:
        """Displacements (nodes x 6) from forces and moments `f` (nodes x 6)."""
        b = self.scale * (self.Tf.T @ f.ravel())
        x = self._lu.solve(b)
        x += self._lu.solve(b - self.K @ x)
        self.residual = float(np.linalg.norm(b - self.K @ x) / max(np.linalg.norm(b), 1e-300))
        return (self.Tf @ (self.scale * x)).reshape(-1, 6)

    def reactions(self, u: np.ndarray, f: np.ndarray) -> np.ndarray:
        """Forces of the supports on the nodes (nodes x 3): what is missing to balance every node, ties carried over to the nodes that lead."""
        r = self.T.T @ (self.K_all @ u.ravel() - f.ravel())
        out = np.zeros(6 * len(self.xyz))
        out[self.lead] = r
        return out.reshape(-1, 6)[:, :3]

    # ------------------------------------------------------------------ results
    def sheet_forces(self, u: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Membrane forces N (n, 3) [N/mm] and bending moments at the corners M (n, 3, 3) [Nmm/mm] in local axes."""
        ul = np.einsum("nij,ncj->nci", self.tri_R, u[self.tri].reshape(len(self.tri), 6, 3)).reshape(len(self.tri), 18)
        D = plane_stiffness(self.E, self.nu)
        N = np.einsum("ij,njb,nb->ni", D, membrane_l(self.tri_xy, self.tri_area), ul[:, _M]) * self.t[:, None]
        M = np.stack([np.einsum("ij,njb,nb->ni", D, bending_b(self.tri_xy, self.tri_area, a, b), ul[:, _B]) for a, b in _CORNER], 1) * (self.t ** 3 / 12.0)[:, None, None]
        return N, M

    def sheet_stress(self, u: np.ndarray) -> np.ndarray:
        """Largest von Mises stress on both faces of every triangle, over its corners [MPa]."""
        N, M = self.sheet_forces(u)
        worst = np.zeros(len(N))
        for side in (1.0, -1.0):
            s = N[:, None] / self.t[:, None, None] + side * 6.0 * M / (self.t ** 2)[:, None, None]
            worst = np.maximum(worst, np.sqrt(np.maximum(s[..., 0] ** 2 + s[..., 1] ** 2 - s[..., 0] * s[..., 1] + 3.0 * s[..., 2] ** 2, 0.0)).max(1))
        return worst

    def sheet_tension(self, u: np.ndarray) -> np.ndarray:
        """Largest principal tension on both faces of every triangle, over its corners [MPa]."""
        N, M = self.sheet_forces(u)
        most = np.full(len(N), -np.inf)
        for side in (1.0, -1.0):
            s = N[:, None] / self.t[:, None, None] + side * 6.0 * M / (self.t ** 2)[:, None, None]
            most = np.maximum(most, (0.5 * (s[..., 0] + s[..., 1]) + np.hypot(0.5 * (s[..., 0] - s[..., 1]), s[..., 2])).max(1))
        return most

    def bar_forces(self, u: np.ndarray) -> np.ndarray:
        """End forces (n, 12) in local axes."""
        ul = np.einsum("nij,ncj->nci", self.bar_R, u[self.bar].reshape(len(self.bar), 4, 3)).reshape(len(self.bar), 12)
        return np.einsum("nij,nj->ni", self.bar_K0, ul)

    def _bar_edge(self, u: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(axial stress, tension positive; bending stress at the edge; shear with torsion) of every beam [MPa]."""
        f, Wy, Wz = self.bar_forces(u), self.bar_Wy, self.bar_Wz
        bend = np.maximum(np.hypot(f[:, 4] / Wy, f[:, 5] / Wz), np.hypot(f[:, 10] / Wy, f[:, 11] / Wz))
        return f[:, 6] / self.bar_Ae, bend, np.hypot(f[:, 1], f[:, 2]) * 4.0 / (3.0 * self.bar_A) + np.abs(f[:, 3]) / self.bar_Wt

    def bar_stress(self, u: np.ndarray) -> np.ndarray:
        """Largest von Mises stress of every beam [MPa]: axial and bending at the edge, shear and torsion added to it."""
        if not len(self.bar):
            return np.zeros(0)
        axial, bend, tau = self._bar_edge(u)
        return np.sqrt((np.abs(axial) + bend) ** 2 + 3.0 * tau ** 2)

    def bar_tension(self, u: np.ndarray) -> np.ndarray:
        """Largest principal tension of every beam [MPa]."""
        if not len(self.bar):
            return np.zeros(0)
        axial, bend, tau = self._bar_edge(u)
        return 0.5 * (axial + bend) + np.hypot(0.5 * (axial + bend), tau)

    def buckling(self, u: np.ndarray, modes: int = 4, hold: Optional[np.ndarray] = None) -> Tuple[np.ndarray, List[np.ndarray]]:
        """Multipliers of the load behind `u` at which the structure buckles (smallest first) and the shapes. Linear theory, perfect shape."""
        check_cancelled()
        N, _ = self.sheet_forces(u)
        x, y, A = self.tri_xy[..., 0], self.tri_xy[..., 1], self.tri_area
        g = np.stack([np.stack([y[:, 1] - y[:, 2], y[:, 2] - y[:, 0], y[:, 0] - y[:, 1]], 1), np.stack([x[:, 2] - x[:, 1], x[:, 0] - x[:, 2], x[:, 1] - x[:, 0]], 1)], 1) / (2.0 * A)[:, None, None]
        s = np.stack([np.stack([N[:, 0], N[:, 2]], 1), np.stack([N[:, 2], N[:, 1]], 1)], 1)
        k = np.einsum("nia,nij,njb,n->nab", g, s, g, A)
        G = np.zeros((len(A), 18, 18))
        for d in range(3):
            i = np.array([0, 6, 12]) + d
            G[np.ix_(range(len(A)), i, i)] = k                               # the same for every direction, so no turning is needed
        parts = [(self.tri_dof, G)]
        if len(self.bar):
            L, P = self.bar_L, self.bar_forces(u)[:, 6]
            Gb = np.zeros((len(L), 12, 12))
            for (v1, r1, v2, r2), sg in (((1, 5, 7, 11), 1.0), ((2, 4, 8, 10), -1.0)):
                ids = [v1, r1, v2, r2]
                k4 = np.empty((len(L), 4, 4))
                k4[:, 0, 0] = k4[:, 2, 2] = 36.0
                k4[:, 0, 2] = k4[:, 2, 0] = -36.0
                k4[:, 0, 1] = k4[:, 1, 0] = k4[:, 0, 3] = k4[:, 3, 0] = sg * 3 * L
                k4[:, 1, 2] = k4[:, 2, 1] = k4[:, 2, 3] = k4[:, 3, 2] = -sg * 3 * L
                k4[:, 1, 1] = k4[:, 3, 3] = 4 * L ** 2
                k4[:, 1, 3] = k4[:, 3, 1] = -L ** 2
                Gb[np.ix_(range(len(L)), ids, ids)] = k4 * (P / (30.0 * L))[:, None, None]
            parts.append((self.bar_dof, _rotate(Gb, self.bar_R, 4)))
        S = sp.diags(self.scale)
        KG = (S @ (self.Tf.T @ self._sum(parts) @ self.Tf) @ S).tocsc()
        n = self.K.shape[0]
        inv = spla.LinearOperator((n, n), matvec=self._lu.solve, dtype=float)
        mu, v = spla.eigsh(-KG, k=modes, M=self.K, Minv=inv, which="LA", tol=1e-5, ncv=max(4 * modes, 24), maxiter=400,
                          v0=np.random.default_rng(7).uniform(-1.0, 1.0, n))       # the same start every time: the same answer every time
        order = np.argsort(-mu)
        good = [i for i in order if mu[i] > 1e-9]
        return np.array([1.0 / mu[i] for i in good]), [(self.Tf @ (self.scale * v[:, i])).reshape(-1, 6) for i in good]


def _rotate(K: np.ndarray, R: np.ndarray, blocks: int) -> np.ndarray:
    """R^T K R with the 3 x 3 rotation repeated `blocks` times."""
    n = len(K)
    B = K.reshape(n, blocks, 3, blocks, 3)
    return np.einsum("nki,nakbl,nlj->naibj", R, B, R, optimize=True).reshape(n, 3 * blocks, 3 * blocks)

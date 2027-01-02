"""Bionic splitter, place by place: one cut may cross several legs or struts, and every crossing is a site of its own.

For every cut the program looks at each site (strut, plate, tube, lattice; size; pulled, pressed or bent), leans the seam
square to the local axis of the branch and gives the site its own joint. Three ways to choose the joint:
  auto   - the program picks and says why,
  manual - one style everywhere; where it does not fit, the answer is a refusal with a proposal (never a silent swap),
  mix    - the user marks several styles and the program shares them out; one seam = one joint.

Three families of joints:
  grown - the seam is one surface that grows from the branch (`grown_seams`): bud, liana, calyx or crown, shell suture;
  field - the seam is a height field over the cut plane (flat, waves, wedge, osteomorphic): parts pull straight apart. The wave
          is one for the whole cut, so in openwork and shells it runs on from strut to strut;
  key   - the older solid locks on a flat seam (tapered dovetail, bayonet, locking suture), kept for those who choose them.
Nothing is added to the body, unless the user asks for a swelling round the seams; where there is too little material the joint
does not fit.

Order of assembly is the reverse of cutting: parts into groups, groups into bigger groups. Every joining move is checked
on the solids right after the cut. The finished parts are then measured by `split_check`, which knows nothing about joints.
All lengths in mm. Work on a cut happens in a permuted frame (u, v, h) with h along the cut axis.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np

from biotopo.engine.cancel import ComputationCancelled, OutOfTime, report_progress
from biotopo.print3d import bed_edges, branch_cuts
from biotopo.print3d import interlocking as il
from biotopo.print3d import seam_places as sp
from biotopo.print3d import split_check as sc
from biotopo.print3d.bed_layout import lay_out

MODES: Tuple[str, ...] = ("auto", "manual", "mix")

# id -> names, does it hold when pulled, does it need glue, family
JOINTS: Dict[str, Dict[str, Any]] = {
    "grown_bud": {"pl": "pąk", "en": "twisted bud", "holds": True, "family": "grown"},
    "grown_liana": {"pl": "liana", "en": "liana", "holds": True, "family": "grown"},
    "grown_calyx": {"pl": "kielich", "en": "calyx", "holds": False, "family": "grown"},
    "grown_smooth": {"pl": "gładki kielich", "en": "smooth calyx", "holds": False, "family": "grown"},
    "grown_suture": {"pl": "szew pancerza", "en": "shell suture", "holds": True, "family": "grown"},
    "flat": {"pl": "płaskie cięcie", "en": "flat cut", "holds": False, "family": "field"},
    "bio_wave_2d": {"pl": "fala bioniczna", "en": "bionic wave", "holds": False, "family": "field"},
    "cranial_suture": {"pl": "fala czaszkowa 3D", "en": "3D cranial wave", "holds": False, "family": "field"},
    "organic_dovetail": {"pl": "zaokrąglone zęby", "en": "rounded teeth", "holds": False, "family": "field"},
    "scarf_wave": {"pl": "skośny szew falisty", "en": "slanted wavy seam", "holds": False, "family": "field"},
    "voussoir_wedge": {"pl": "klin", "en": "wedge", "holds": False, "family": "field", "classic": True},
    "osteomorphic_tia": {"pl": "zazębienie osteomorficzne", "en": "osteomorphic interlock", "holds": False, "family": "field"},
    "condyle_tendon": {"pl": "kłykieć z cięgnem", "en": "condyle with a tendon", "holds": True, "family": "chain"},
    "tapered_dovetail": {"pl": "stożkowy jaskółczy ogon", "en": "tapered dovetail", "holds": True, "family": "key", "classic": True},
    "branch_bayonet": {"pl": "bagnet", "en": "bayonet", "holds": True, "family": "key", "classic": True},
    "locking_suture": {"pl": "szew z zamkami", "en": "locking suture", "holds": True, "family": "key", "classic": True},
}
SLOPE_MAX = 0.72             # steepest printable flank of a relief (about 36 degrees)
TILT_MAX = 0.75              # a seam leans at most this much (tangent) to follow a slanted branch
SLIVER_MM3 = 60.0
WORK_LIMIT = 1_500_000       # triangles in trial cuts; beyond it the first cut that passes the check is taken
WAVE_MAX = 7.0               # height of the common wave on large cuts; 1.5 stopped at 5.2
WAVES = ((1.0, 0.0), (1.0, math.pi), (0.75, 0.5 * math.pi), (0.75, -0.5 * math.pi), (0.5, 0.0), (0.5, math.pi), (0.35, 0.5 * math.pi))      # height and phase of the common wave, tried in turn when its edges come out thin
LIGHT_MM = 0.01              # finished parts are simplified by this much: files half as large, the gap unchanged
HOOK_MIN = 0.4               # a lock must keep at least this much undercut beyond its own gap
PEEL = 1.2                   # how much worse a cut is when it peels a layer off a branch instead of cutting across it
MODE_HINT = 0.35             # how much worse a cut is when none of its thick branches can take a seam that grows from it (forks right there)
FORK_HINT = 0.32             # how much worse a cut is when a branch that could be turned in stands there next to a fork: a few millimetres further it may stand free
GAP_GROWN = 0.10             # mm: petals and lobes. Test print 2026-12-24, PLA, seams about 10 mm: 0.10 went in tight by hand and held, 0.20 and 0.30 were loose
GAP_FIELD = 0.20             # mm: glued waves, plain cuts and the older locks; not printed yet, and glue needs room
KIND_NAMES = {"rod": ("pręt", "strut"), "plate": ("płyta", "plate"), "tube": ("rura", "tube"), "shell": ("skorupa", "shell"),
              "lattice": ("ażur", "lattice"), "block": ("gruby przekrój", "thick section")}
LOAD_NAMES = {"tension": ("rozciąganie", "pulled"), "compression": ("ściskanie", "pressed"), "bending": ("zginanie", "bent"), "quiet": ("słabo obciążone", "lightly loaded"),
              "unknown": ("siły nieznane", "forces unknown")}


def two(pl: str, en: str) -> Dict[str, str]:
    return {"pl": pl, "en": en}


def default_gap(style: str) -> float:
    """The gap of a joint when nobody chose one."""
    return GAP_GROWN if style in sp.GROWN else GAP_FIELD


def pl_mm(x: float, digits: int = 0) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


class SplitRefused(ValueError):
    """The split cannot be made as asked; both languages and a proposal for the user."""

    def __init__(self, pl: str, en: str, code: str = "split_refused", suggest: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(f"{pl} / {en}")
        self.pl, self.en, self.code, self.suggest = pl, en, code, suggest

    def detail(self) -> Dict[str, Any]:
        return {"pl": self.pl, "en": self.en, "code": self.code, **({"suggest": self.suggest} if self.suggest else {})}


# --------------------------------------------------------------------------------------
# Frames and sections
# --------------------------------------------------------------------------------------

def _to_local(axis: int) -> np.ndarray:
    """World -> (u, v, h) as a cyclic permutation (a proper rotation without rounding)."""
    return np.eye(3)[[(axis + 1) % 3, (axis + 2) % 3, axis]]


def _apply(man: mf.Manifold, rot: np.ndarray) -> mf.Manifold:
    return man.transform(np.column_stack([rot, np.zeros(3)]).tolist())


def _polys(cs: mf.CrossSection) -> List[np.ndarray]:
    return [np.asarray(p, dtype=np.float64) for p in cs.to_polygons() if len(p) >= 3]


def _signed_area(p: np.ndarray) -> float:
    return 0.5 * float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1)))


def _perimeter(cs: mf.CrossSection) -> float:
    return sum(float(np.linalg.norm(np.roll(p, -1, 0) - p, axis=1).sum()) for p in _polys(cs))


def _centroid(cs: mf.CrossSection) -> np.ndarray:
    total, c = 0.0, np.zeros(2)
    for p in _polys(cs):
        q = np.roll(p, -1, 0)
        cr = p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]
        total += float(cr.sum()) / 2.0
        c += ((p + q) * cr[:, None]).sum(0) / 6.0
    return c / total if abs(total) > 1e-9 else np.zeros(2)


def _min_rect(points: np.ndarray) -> Tuple[float, float, np.ndarray]:
    """(long side, short side, unit direction of the long side) of the smallest rectangle around the points."""
    from scipy.spatial import ConvexHull

    hull = points[ConvexHull(points).vertices]
    e = np.roll(hull, -1, 0) - hull
    ang = np.unique(np.round(np.arctan2(e[:, 1], e[:, 0]) % (0.5 * math.pi), 3))
    best = None
    for a in ang:
        d = np.array([math.cos(a), math.sin(a)])
        w, h = float(np.ptp(hull @ d)), float(np.ptp(hull @ [-d[1], d[0]]))
        if best is None or w * h < best[0]:
            best = (w * h, w, h, d)
    _a, w, h, d = best
    return (w, h, d) if w >= h else (h, w, np.array([-d[1], d[0]]))


class _Raster:
    """Labelled picture of a section: which component is nearest, how far, how deep inside."""

    def __init__(self, comps: Sequence[mf.CrossSection], pad: float = 22.0) -> None:
        from PIL import Image, ImageDraw
        from scipy.ndimage import distance_transform_edt

        bounds = np.array([c.bounds() for c in comps], dtype=np.float64)
        self.lo = bounds[:, :2].min(0) - pad
        span = bounds[:, 2:].max(0) + pad - self.lo
        thin = min(2.0 * float(c.area()) / max(_perimeter(c), 1e-6) for c in comps)
        self.res = max(min(thin / 6.0, float(span.max()) / 700.0, 0.8), float(span.max()) / 1799.0)      # never more than 1800 pixels a side
        w, h = (np.ceil(span / self.res).astype(int) + 1)
        img = Image.new("I", (int(w), int(h)), 0)
        draw = ImageDraw.Draw(img)
        rings = [(abs(_signed_area(p)), k + 1 if _signed_area(p) > 0 else 0, p) for k, c in enumerate(comps) for p in _polys(c)]
        for _area, value, p in sorted(rings, key=lambda r: -r[0]):
            draw.polygon([tuple(q) for q in ((p - self.lo) / self.res)], fill=int(value))
        self.label = np.asarray(img, dtype=np.int32)                                     # [row = v, column = u]
        dist, idx = distance_transform_edt(self.label == 0, return_indices=True)
        self.near = self.label[idx[0], idx[1]]
        self.dist = dist * self.res
        self.depth = np.maximum(distance_transform_edt(self.label > 0) - 1.0, 0.0) * self.res          # the drawn outline is a pixel wide

    def at(self, u: np.ndarray, v: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """(nearest component 0.. or -1, distance to it) at the given points; outside of the picture: far away."""
        col = np.round((np.asarray(u) - self.lo[0]) / self.res).astype(int)
        row = np.round((np.asarray(v) - self.lo[1]) / self.res).astype(int)
        ok = (row >= 0) & (col >= 0) & (row < self.label.shape[0]) & (col < self.label.shape[1])
        r, c = np.where(ok, row, 0), np.where(ok, col, 0)
        return np.where(ok, self.near[r, c] - 1, -1), np.where(ok, self.dist[r, c], 1e6)

    def inside(self, k: int, step: float) -> np.ndarray:
        """Points (u, v) spread over component k."""
        n = max(1, int(round(step / self.res)))
        row, col = np.nonzero(self.label[::n, ::n] == k + 1)
        return self.lo + np.column_stack([col, row]) * n * self.res


# --------------------------------------------------------------------------------------
# Sites
# --------------------------------------------------------------------------------------

def _describe_sites(comps: List[mf.CrossSection], body_of: List[int], raster: _Raster, above: List[mf.CrossSection], below: List[mf.CrossSection], delta: float) -> List[Dict[str, Any]]:
    from scipy.ndimage import maximum_filter

    sites: List[Dict[str, Any]] = []
    for k, comp in enumerate(comps):
        polys = _polys(comp)
        outer = max(polys, key=_signed_area)
        holes = [p for p in polys if _signed_area(p) < 0]
        area, hull = float(comp.area()), float(comp.hull().area())
        long_side, short_side, along = _min_rect(outer)
        mask = raster.label == k + 1
        depth = np.where(mask, raster.depth, 0.0)
        top = max(float(depth.max()) if mask.any() else 0.0, area / max(_perimeter(comp), 1e-6))
        ridge = depth[(depth == maximum_filter(depth, 3)) & (depth > 0.35 * top)]
        thick = min(2.0 * float(np.median(ridge)) if len(ridge) else 2.0 * top, short_side)
        # A picture of the section is as fine as its pixels: small round sections take the exact area instead.
        solidity, hole_area = area / max(hull, 1e-9), sum(-_signed_area(p) for p in holes)
        real_holes = [p for p in holes if -_signed_area(p) > max(2.0, 0.02 * hull)]
        if len(real_holes) >= 2:
            kind = "lattice"
        elif len(real_holes) == 1 and hole_area > 0.08 * hull:
            kind = "tube"
        elif solidity < 0.72 and thick < 0.45 * short_side:
            kind = "shell"
        elif long_side > 2.2 * short_side:
            kind = "plate"
        else:
            kind = "rod" if short_side <= 70.0 else "block"
        row, col = np.unravel_index(int(np.argmax(depth)), depth.shape)
        spots = []                                                   # deep places, far from one another: probes and dowels
        yy, xx = np.nonzero(depth > 0.6 * top)
        for q in np.argsort(-depth[yy, xx], kind="stable")[:4000]:
            p = raster.lo + np.array([xx[q], yy[q]]) * raster.res
            if all(np.linalg.norm(p - s[0]) >= 18.0 for s in spots):
                spots.append((p, float(depth[yy[q], xx[q]])))
                if len(spots) == 6:
                    break
        centre = _centroid(comp)
        # Lean of the branch: how the middle of this component moves between two sections above and below.
        reach = comp.offset(1.1 * delta + 0.2)
        ends = []
        for sections in (below, above):
            parts = [q for s in sections[body_of[k]:body_of[k] + 1] for q in (s ^ reach).decompose()]
            own = [q for q in parts if float((q ^ comp).area()) > 0.2 * min(float(q.area()), area)]
            ends.append((_centroid(mf.CrossSection.batch_boolean(own, mf.OpType.Add)), sum(float(q.area()) for q in own)) if own else None)
        lean = np.zeros(2)
        if ends[0] and ends[1] and max(ends[0][1], ends[1][1]) < 1.6 * min(ends[0][1], ends[1][1]):
            lean = (ends[1][0] - ends[0][0]) / (2.0 * delta)
        sites.append({"comp": comp, "body": body_of[k], "outer": outer, "area": area, "long": long_side, "short": short_side, "along": along, "thick": thick, "inscribed": 2.0 * top,
                      "solidity": solidity, "holes": len(real_holes), "kind": kind, "centre": centre, "probe": raster.lo + np.array([col, row]) * raster.res, "spots": spots, "lean": lean})
    small = [s for s in sites if s["inscribed"] < 10.0]
    if len(sites) >= 8 and len(small) >= 0.6 * len(sites):
        for s in small:
            s["kind"] = "lattice"
    return sites


def _site_load(field: Optional[Dict[str, Any]], pts: np.ndarray, normal: np.ndarray) -> Tuple[str, Optional[float]]:
    """Is this section pulled, pressed or bent: traction along the seam normal from the principal stresses at points of the section."""
    if not field or not len(pts):
        return "unknown", None
    b, grid = field["bounds"], np.asarray(field["grid"])
    rel = (pts - b[:, 0]) / (b[:, 1] - b[:, 0])
    ok = np.all((rel >= 0.0) & (rel < 1.0), 1)
    if not ok.any():
        return "unknown", None
    i, j, k = (np.floor(rel[ok] * grid).astype(int)).T
    s1, s2, s3 = field["s1"][i, j, k], field["s2"][i, j, k], field["s3"][i, j, k]
    d = field["dirs"][i, j, k]
    if field["frames"]:
        q = np.einsum("nij,j->ni", d, normal) ** 2
        tr = s1 * q[:, 0] + s2 * q[:, 1] + s3 * q[:, 2]
    else:
        lead = np.where(np.abs(s1) >= np.abs(s3), s1, s3)
        tr = lead * (d @ normal) ** 2
    vm = field["vm"]
    solid = vm[vm > 0.0]
    scale = float(np.percentile(solid, 95)) if solid.size else 0.0
    if scale <= 0.0:
        return "unknown", None
    mean, peak = float(tr.mean()), float(np.percentile(np.abs(tr), 90))
    if peak < 0.04 * scale:
        return "quiet", mean
    if abs(mean) < 0.45 * peak and float((tr > 0.2 * peak).mean()) > 0.12 and float((tr < -0.2 * peak).mean()) > 0.12:
        return "bending", mean
    return ("tension" if mean > 0.0 else "compression"), mean


# --------------------------------------------------------------------------------------
# Joints
# --------------------------------------------------------------------------------------

def joint_fits(style: str, site: Dict[str, Any], single: bool, nozzle: float) -> Optional[Dict[str, str]]:
    """None when the style suits the site by size and shape, else the reason in both languages. Geometry has the last word later."""
    kind, d, t = site["kind"], site["inscribed"], site["thick"]
    name = two(*KIND_NAMES[kind])
    size = f"{pl_mm(d, 1)} mm", f"{d:.1f} mm"
    if style in sp.GROWN:
        return sp.grown_fits(style, site, bool(site.get("alone", single)))
    if style == "condyle_tendon":
        return two("trzyma dopiero z cięgnem przez całą długość i działa na jednym prostym albo łukowym pręcie", "it holds only with a tendon along the whole length and works on one straight or arched bar")
    if JOINTS[style]["family"] == "key":
        if kind in ("tube", "shell", "lattice"):
            return two(f"to {name['pl']}, a zamek potrzebuje pełnego materiału; zaślepienie wnętrza zmieniłoby model", f"this is a {name['en']} and a lock needs solid material; filling the inside would change the model")
        if style == "branch_bayonet":
            if kind == "plate" or site["long"] > 1.7 * site["short"]:
                return two("obraca się, więc potrzebuje zwartego, mniej więcej okrągłego przekroju", "it turns, so it needs a compact, roughly round section")
            if d < 9.8:
                return two(f"pręt ma {size[0]}, bagnet potrzebuje co najmniej 10 mm", f"the strut is {size[1]}, a bayonet needs at least 10 mm")
            if not single:
                return two("te części łączą się w kilku miejscach naraz, więc nie da się ich obrócić", "these parts meet in several places at once, so they cannot be turned")
        if style == "tapered_dovetail":
            if min(d, site["short"]) < 15.5:
                return two(f"przekrój ma {size[0]}, stożkowy ogon potrzebuje co najmniej 16 mm", f"the section is {size[1]}, a tapered dovetail needs at least 16 mm")
            if not single:
                return two("te części łączą się w kilku miejscach naraz, a ogon wsuwa się tylko w jednym kierunku", "these parts meet in several places at once, and a dovetail slides in one direction only")
        if style == "locking_suture":
            if t < 3.8:
                return two(f"ścianka ma {pl_mm(t, 1)} mm, zamki potrzebują co najmniej 4 mm", f"the wall is {t:.1f} mm, locks need at least 4 mm")
            if site["long"] < 13.5:
                return two(f"przekrój ma {pl_mm(site['long'], 1)} mm szerokości, zamek potrzebuje co najmniej 14 mm", f"the section is {site['long']:.1f} mm wide, a lock needs at least 14 mm")
        return None
    if style == "osteomorphic_tia" and (t < 3.9 or kind in ("tube", "shell", "lattice") or site["short"] > 1.45 * t + 1.0):
        return two("potrzebuje równej, pełnej ścianki od 4 mm", "it needs an even, solid wall of at least 4 mm")
    if style == "voussoir_wedge" and (d < 8.0 or kind in ("tube", "shell", "lattice")):
        return two("potrzebuje pełnego przekroju od 8 mm", "it needs a solid section of at least 8 mm")
    if style in ("cranial_suture", "scarf_wave") and t < 7.8:
        return two(f"ścianka ma {pl_mm(t, 1)} mm; ten szew potrzebuje co najmniej 8 mm, inaczej brzegi wychodzą za cienkie", f"the wall is {t:.1f} mm; this seam needs at least 8 mm, otherwise its edges come out too thin")
    if style not in ("flat", "bio_wave_2d") and site["long"] < 7.5:
        return two(f"przekrój ma {pl_mm(site['long'], 1)} mm; na falę jest za mały", f"the section is {site['long']:.1f} mm; it is too small for a wave")
    return None


def auto_order(site: Dict[str, Any]) -> List[str]:
    """What to try at this place, best first. Thick branches get a seam that grows from them; thin walls and openwork the common wave."""
    kind, d = site["kind"], site["inscribed"]
    if kind in ("shell", "lattice"):
        return ["bio_wave_2d", "flat"]
    if kind == "tube":
        return ["grown_calyx", "bio_wave_2d", "flat"]
    if kind == "plate":
        return ["grown_suture", "bio_wave_2d", "osteomorphic_tia", "flat"]      # the third keeps its edges thick where the wave would sharpen them
    if d < 5.4:
        return ["bio_wave_2d", "flat"] if site.get("among_small") else ["flat"]
    if d < 9.8:
        return ["grown_calyx", "bio_wave_2d", "flat"]
    hooks = ["grown_liana", "grown_bud"] if site.get("perimeter", math.pi * d) < 2.5 * 23.0 else ["grown_bud", "grown_liana"]
    if not pulled_apart(site):
        return ["grown_calyx", "grown_suture", "bio_wave_2d", "flat"]
    return hooks + ["grown_suture", "grown_calyx", "bio_wave_2d", "flat"]


def pulled_apart(site: Dict[str, Any]) -> bool:
    """Does anything pull the parts apart here. Without a trustworthy answer: yes, so that the joint hooks."""
    f = site.get("forces")
    if f is not None:
        return bool(f["apart"])
    return not (site.get("load") == "compression" and site.get("load_sure", True))


def petals_pl(n: int) -> str:
    return f"{n} płatki" if 2 <= n <= 4 else f"{n} płatków"


PRINTED = (18.5, 27.5)                                             # mm: round branches whose pairs, cut by this program, were printed and pushed together (2026-12-31)
BY_HAND, WITH_WEIGHT = 120.0, 300.0                                # N: what two hands push, what the weight of a person pushes on a table


def click_facts(site: Dict[str, Any]) -> Dict[str, Any]:
    """What the report says about a calyx: does it click, how deep it may still go, how much pressure the wedge may get, how large its faces are and how hard it goes in."""
    if site.get("click"):
        spot = site["spot"]
        style = spot["style"]
        area = sp.wf.areas_of(spot["seam"])
        round_ = sp.proven_shape(style, site)
        push = 5.0 * round(sp.wf.push_n(area["flanks"]) / 5.0)
        return {"clicks": True, "deeper_mm": round(spot["seam"].most, 1), "press_limit_n": sp.press_limit(style, site), "shape": "round" if round_ else "own",
                "printed": bool(round_ and PRINTED[0] <= site["inscribed"] <= PRINTED[1]), "glue_cm2": round(area["joint"], 1), "cut_cm2": round(area["cut"], 1), "glue_times": round(area["joint"] / max(area["cut"], 1e-9), 1),
                "push_n": int(push), "how_to_push": how_to_push(push, site["long"]), **({"soft": spot["soft"]} if spot.get("soft") else {})}
    return {"clicks": False, "clicks_not_because": site["no_click"], "clicks_if": sp.click_help(site["style"], site)} if site.get("no_click") and site.get("style") in sp.wc.CLICKS else {"clicks": False, "clicks_not_because": site["no_click"]} if site.get("no_click") else {}


def why_no_click(wanted: Sequence[str], site: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """A joint that clicks was asked for and this place got another one: the reason, always."""
    style = next((q for q in wanted if q in sp.wc.CLICKS), None)
    if style is None or site.get("click"):
        return None
    return (site.get("no_wedge") or {}).get(style) or next((r for q, r in site.get("tried") or () if q == style), None) or site.get("no_click") or sp.click_fits(style, site) or two("w tym miejscu brakuje prostego odcinka na płatki", "there is no straight stretch for the petals here")


def row_of(spot: Dict[str, Any], back: np.ndarray) -> np.ndarray:
    """The long side of the section of a joint, in the world."""
    return back @ (np.asarray(spot["seam"].sec.along) @ np.asarray(spot["m"])[:2, :3])


def how_to_push(push: float, long: float) -> Dict[str, str]:
    """By hand, with one's weight or with a clamp; a long seam goes in step by step."""
    if push <= BY_HAND and long <= 80.0:
        return two("wciśniesz rękami", "two hands are enough")
    if long > 80.0:
        n = max(2, int(math.ceil(long / 70.0)))
        return two(f"użyj ścisku stolarskiego z podkładkami: dociskaj po trochu od jednego końca do drugiego, w {n} miejscach, i wróć na początek, aż siądzie równo",
                   f"use a carpenter's clamp with pads: press a little at a time from one end to the other, in {n} places, and start again until it sits evenly")
    if push <= WITH_WEIGHT:
        return two("oprzyj na stole i dociśnij ciężarem ciała", "stand it on a table and push with your weight")
    return two("użyj ścisku stolarskiego z podkładkami i dociskaj po osi", "use a carpenter's clamp with pads and press along the axis")


def seam_name(style: str, site: Dict[str, Any]) -> Dict[str, str]:
    """Name of the joint in this place: a calyx through the wall of a tube is a crown."""
    if style == "grown_calyx" and site["kind"] == "tube":
        return two("korona", "crown")
    if style in sp.wc.CLICKS and not site.get("click") and not (site.get("quiet") and style == "grown_calyx"):
        return two("kielich na klej", "glued calyx")
    return two(JOINTS[style]["pl"], JOINTS[style]["en"])


def _grown_reason(style: str, site: Dict[str, Any]) -> Tuple[str, str]:
    seam = site["spot"]["seam"] if site.get("spot") else None
    n = int(getattr(seam, "n", 0) or 3)
    places = len(site.get("bundle") or [0])
    known = site.get("forces") is not None or site.get("load") in ("tension", "bending")
    if site.get("quiet") and style != "grown_smooth":
        name = {"grown_bud": ("pąk schowany, 3 płatki w środku", "a hidden bud, 3 petals inside"), "grown_liana": ("liana schowana, 2 skręcone płatki w środku", "a hidden liana, two twisted petals inside"),
                "grown_calyx": ("kielich schowany, 3 płatki w środku", "a hidden calyx, 3 petals inside")}[style]
        more = (f"; te części łączą się w {places} miejscach wokół jednej osi, więc wkręcają się razem", f"; these parts meet in {places} places round one axis, so they are turned in together") if places > 1 and style != "grown_calyx" else ("", "")
        hook = ("ustawia części; wiąże klej", "it lines the parts up; glue binds them") if style == "grown_calyx" else ("zaczepia słabiej niż widoczny; wiąże klej", "it hooks less than a visible one; glue binds the parts")
        return f"{name[0]}, z zewnątrz jedna spokojna linia{more[0]}; {hook[0]}", f"{name[1]}, one calm line outside{more[1]}; {hook[1]}"
    if style in ("grown_bud", "grown_liana"):
        what = (f"pąk, {petals_pl(n)}", f"a twisted bud with {n} petals") if style == "grown_bud" else ("liana, 2 długie skręcone płatki", "a liana, two long twisted petals")
        because = ("bo coś odrywa te części, a jedna z nich może się obrócić", "because these parts are pulled apart and one of them can turn") if known and pulled_apart(site) else ("bo po wkręceniu zaczepia, a część może się obrócić", "because it hooks once turned in, and the part can turn")
        if places > 1:
            return (f"{what[0]}; te części łączą się w {places} miejscach wokół jednej osi, więc wkręcają się razem, jak jeden duży pąk. Zaczepia; sklej całą powierzchnię",
                    f"{what[1]}; these parts meet in {places} places round one axis, so they are turned in together like one large bud. It hooks; glue the whole face")
        return f"{what[0]}, {because[0]}; sklej całą powierzchnię", f"{what[1]}, {because[1]}; glue the whole face"
    if style in sp.wc.CLICKS:
        if site["kind"] == "tube":
            return f"korona, {petals_pl(n)} przez całą ściankę; środek zostaje pusty, trzyma klej", f"a crown, {n} petals through the whole wall; the inside stays open, glue holds it"
        if site.get("click"):
            most, fact = sp.press_limit(style, site), click_facts(site)
            pl, en = ("gładki kielich, skóra bez progu" if style == "grown_smooth" else "kielich, działki obejmują gałąź"), ("a smooth calyx, no step on the skin" if style == "grown_smooth" else "a calyx, its sepals hold the branch")
            if fact["shape"] == "own":
                pl, en = f"{pl}, {petals_pl(n)} w kształcie tego przekroju", f"{en}, {n} petals drawn for this section"
            known_pl, known_en = ("Taką gałąź sprawdzono wydrukiem", "A branch like this was tried in print") if fact["printed"] else ("Policzone, jeszcze niewydrukowane: najpierw wydrukuj próbkę samego szwu", "Calculated, not yet printed: print a sample of the seam alone first")
            under_pl, under_en = (" Tę część ściska ciężar, a klin pod ściskaniem rozpiera gniazdo: daj jej pełne oparcie albo sklej.", " Weight presses this part, and under pressure the wedge drives the socket apart: give it full support or glue it.") if site.get("load") == "compression" else ("", "")
            return (f"{pl}. Wciskaj do drugiego kliknięcia. Po pierwszym można jeszcze rozłączyć, po drugim trzyma na stałe. {known_pl}. Siła wciskania ok. {fact['push_n']} N (zgrubny szacunek, nikt jej nie mierzył): {fact['how_to_push']['pl']}. "
                    f"Gdybyś chciał skleić: {pl_mm(fact['glue_cm2'], 1)} cm², {pl_mm(fact['glue_times'], 1)} raza tyle, co przy płaskim cięciu. Nie ściskaj wzdłuż gałęzi siłą ponad ok. {most} N (zgrubny rachunek), bo klin rozeprze gniazdo.{under_pl}".rstrip("."),
                    f"{en}. Push until the second click. After the first one it can still be taken apart, after the second one it holds for good. {known_en}. It takes about {fact['push_n']} N to push in (a rough estimate, nobody has measured it): {fact['how_to_push']['en']}. "
                    f"Should you want to glue it: {fact['glue_cm2']:.1f} cm², {fact['glue_times']:.1f} times a plain cut. Do not press along the branch with more than about {most} N (a rough calculation), or the wedge drives the socket apart.{under_en}".rstrip("."))
        if site.get("no_click"):
            fix = sp.click_help(style, site)
            return (f"kielich na klej, {petals_pl(n)}. Kielicha na klik tu nie ma, bo {site['no_click']['pl']}. Żeby klikał: {fix['pl']}", f"a glued calyx with {n} petals. No Calyx that clicks here, because {site['no_click']['en']}. To make it click: {fix['en']}")
        if site.get("load") == "compression" and not pulled_apart(site):
            return f"kielich, {petals_pl(n)}, bo siła dociska tu części; na wyrwanie trzyma klej", f"a calyx with {n} petals, because the force presses the parts here; glue holds it when pulled"
        return f"kielich, {petals_pl(n)} ustawia{'ją' if n < 5 else ''} części i nie daje się obrócić; trzyma klej".replace("ustawiają części i nie daje", "ustawiają części i nie dają"), f"a calyx, {n} petals line the parts up and cannot turn; glue holds it"
    if places > 1:
        return (f"szew pancerza; te części łączą się w {places} miejscach naraz, więc wchodzą jednym ruchem z boku. Zaczepia; sklej całą powierzchnię",
                f"a shell suture; these parts meet in {places} places at once, so they go in with one move from the side. It hooks; glue the whole face")
    return "szew pancerza, wsuwany z boku; zaczepia, sklej całą powierzchnię", "a shell suture, slid in from the side; it hooks, glue the whole face"


def why(style: str, site: Dict[str, Any], tried: Sequence[Tuple[str, Dict[str, str]]] = (), pins: int = 0) -> Dict[str, str]:
    """One sentence about the choice at this seam."""
    kind, load, d = site["kind"], site["load"], site["inscribed"]
    size_pl = f"{pl_mm(site['long'])}×{pl_mm(site['thick'])} mm" if kind in ("plate", "shell", "tube") else f"{pl_mm(d)} mm"
    size_en = size_pl.replace(",", ".")
    place_pl, place_en = f"{KIND_NAMES[kind][0]} {size_pl}", f"{KIND_NAMES[kind][1]} {size_en}"
    if load != "unknown":
        place_pl, place_en = f"{place_pl}, {LOAD_NAMES[load][0]}", f"{place_en}, {LOAD_NAMES[load][1]}"
    text = {
        "flat": ("proste cięcie i klej", "a plain cut and glue"),
        "bio_wave_2d": ("fala ustawia części, a trzyma je klej", "the wave lines the parts up, glue holds them"),
        "cranial_suture": ("fala w dwóch kierunkach ustawia części, a trzyma je klej", "a wave in two directions lines the parts up, glue holds them"),
        "organic_dovetail": ("zaokrąglone zęby ustawiają części, a trzyma je klej", "rounded teeth line the parts up, glue holds them"),
        "scarf_wave": ("skos powiększa pole klejenia, a części trzyma klej", "the slant enlarges the glued area, glue holds the parts"),
        "voussoir_wedge": ("klin, bo docisk go domyka; dodaj klej, żeby nie wypadł", "a wedge, because pressure closes it; add glue so that it does not fall out"),
        "osteomorphic_tia": ("zazębienie osteomorficzne nie przesunie się na boki; na wyrwanie trzyma klej", "an osteomorphic interlock cannot shift sideways; glue holds it when pulled"),
        "tapered_dovetail": ("stożkowy ogon, bo podcięcie zaczepia części; wsuń z boku i sklej", "a tapered dovetail, because its undercut hooks the parts; slide in from the side and glue"),
        "branch_bayonet": ("bagnet, bo zaczepia części po wsunięciu i obrocie; sklej", "a bayonet, because it hooks the parts after a push and a turn; glue it"),
        "locking_suture": ("szew z zamkami, bo podcięcia zaczepiają części; wsuń z boku i sklej", "a locking suture, because its undercuts hook the parts; slide in from the side and glue"),
    }
    text = _grown_reason(style, site) if style in sp.GROWN else text[style]
    pl, en = f"{place_pl}: {text[0]}", f"{place_en}: {text[1]}"
    if style == "bio_wave_2d" and site.get("wave", {}).get("places", 1) > 2:
        n = site["wave"]["places"]
        pl, en = pl + f"; jedna fala biegnie przez {n} {'miejsca' if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else 'miejsc'} tego cięcia", en + f"; one wave runs through {n} places of this cut"
    if pins:
        pl, en = pl + f"; otwory na kołki: {pins}", en + f"; dowel holes: {pins}"
    if tried:
        s, r = tried[0]
        pl, en = pl + f" ({JOINTS[s]['pl']} odpada: {r['pl']})", en + f" ({JOINTS[s]['en']} was ruled out: {r['en']})"
    pl, en = pl + ".", en + "."
    if style in sp.GROWN and site.get("too_coarse"):
        pl += f" Gałąź jest za cienka na siatkę obliczeń, więc wymiary {'szwu' if style == 'grown_suture' else 'płatków'} wziąłem z samego kształtu."
        en += f" The branch is too thin for the grid of the calculation, so the size of the {'seam' if style == 'grown_suture' else 'petals'} comes from the shape alone."
    return two(pl, en)


def _relief(style: str, site: Dict[str, Any], nozzle: float) -> Optional[Dict[str, Any]]:
    """Unit relief f(s, t) of a field joint in the frame of the section, its amplitude and the grid step; None = plain plane."""
    L, T = site["spread"] if site.get("spread") else (site["long"], site["short"])
    if style == "flat":
        return None
    wave = site.get("wave")
    if style == "bio_wave_2d" and wave:                                # one wave for the whole cut, the same phase at every place
        at, span, cycles = float((site["centre"] - wave["from"]) @ wave["along"]), wave["span"], wave["cycles"]
        return {"f": lambda s, t: np.sin(wave["phase"] + 2.0 * math.pi * cycles * np.clip((s + at) / span, -0.5, 0.5)), "amp": wave["amp"], "step": float(np.clip(span / cycles / 16.0, 0.35, 2.6)),
                "slope_deg": round(math.degrees(math.atan(2.0 * math.pi * cycles / span * wave["amp"])), 1), "waves": cycles}
    n = int(np.clip(round(L / 45.0), 1, 8))
    two_pi = 2.0 * math.pi
    # cos: flat at both outer edges, so no sharp lip there.
    shapes: Dict[str, Callable[[np.ndarray, np.ndarray], np.ndarray]] = {
        "bio_wave_2d": lambda s, t: np.cos(two_pi * n * s / L),
        "cranial_suture": lambda s, t: 0.72 * np.cos(two_pi * n * s / L) * np.cos(math.pi * np.clip(t / T, -0.5, 0.5)) + 0.28 * np.sin(2.0 * two_pi * n * s / L) * np.sin(two_pi * np.clip(t / T, -0.5, 0.5)),
        "organic_dovetail": lambda s, t: np.tanh(2.1 * np.cos(two_pi * n * s / L)) / 0.97,
        "scarf_wave": lambda s, t: 0.8 * np.clip(2.0 * t / T, -1.3, 1.3) + 0.2 * np.cos(two_pi * n * s / L),
        "voussoir_wedge": lambda s, t: 1.0 - 2.0 * (np.sqrt((2.0 * s / L) ** 2 + 0.02) - 0.1414),
        "osteomorphic_tia": lambda s, t: np.sin(two_pi * n * s / L) * np.sin(math.pi * np.clip(t / T, -0.5, 0.5)),
    }
    want = {"bio_wave_2d": min(5.2, max(1.6, 0.055 * L)), "cranial_suture": min(4.5, max(1.6, 0.055 * L)), "organic_dovetail": min(4.0, max(1.6, 0.05 * L)),
            "scarf_wave": min(9.0, 0.35 * T), "voussoir_wedge": min(6.0, 0.22 * L)}
    if style == "osteomorphic_tia":
        n = int(np.clip(round(L / max(4.0 * site["thick"], 28.0)), 1, 10))
        want[style] = min(0.22 * site["thick"], 0.5 * site["thick"] - max(3.0 * nozzle, 1.6) + 0.35, 0.1 * L / n, 4.0)
    f = shapes[style]
    s, t = np.meshgrid(np.linspace(-0.5 * L, 0.5 * L, 40 * n + 1), np.linspace(-0.5 * T, 0.5 * T, 41), indexing="ij")
    w = f(s, t)
    gs, gt = np.gradient(w, s[:, 0], t[0])
    steep = float(np.max(np.hypot(gs, gt)))
    amp = min(want[style], SLOPE_MAX / max(steep, 1e-9))
    if amp < 0.45:
        return None
    return {"f": f, "amp": amp, "step": float(np.clip(L / n / 16.0, 0.35, 2.6)), "slope_deg": round(math.degrees(math.atan(steep * amp)), 1), "waves": n}


# --------------------------------------------------------------------------------------
# One cut
# --------------------------------------------------------------------------------------

def _coords(lo: float, hi: float, spans: Sequence[Tuple[float, float, float]], coarse: float = 9.0) -> np.ndarray:
    """Grid lines from lo to hi, as dense as the densest site that covers the place."""
    out, x = [lo], lo
    while x < hi:
        step = min([r for a, b, r in spans if a - coarse <= x <= b] + [coarse])
        x += step
        out.append(x)
    return np.asarray(out, dtype=np.float64) + 0.0137


class _Cut:
    """A cut plane across a cluster of bodies, with its sites. Geometry in the local frame of the cut."""

    def __init__(self, bodies: Sequence[mf.Manifold], axis: int, at: float, clearance: float, nozzle: float, rot: Optional[np.ndarray] = None, at_point: Optional[np.ndarray] = None) -> None:
        """`rot` and `at_point` (world): a cut in any direction, and only the branch at that point counts (`branch_cuts`)."""
        self.axis, self.at, self.g, self.nozzle = axis, float(at), float(clearance), float(nozzle)
        self.rot = _to_local(axis) if rot is None else rot
        self.wave_try = 0                                               # which of WAVES the waves of this cut use
        if at_point is not None:
            at_point = self.rot @ at_point
            self.at = float(at_point[2])
        self.bodies = [_apply(b, self.rot) for b in bodies]
        self.boxes = [sc.box(b) for b in self.bodies]
        self.lo, self.hi = np.min([b[:3] for b in self.boxes], 0), np.max([b[3:] for b in self.boxes], 0)
        comps, owner = [], []
        for k, b in enumerate(self.bodies):
            for c in b.slice(self.at).decompose():
                if float(c.area()) > 0.05:
                    comps.append(c)
                    owner.append(k)
        if at_point is not None and comps:
            own = branch_cuts.piece_at(comps, at_point[:2])
            k = next(i for i, c in enumerate(comps) if c is own)
            comps, owner = [comps[k]], [owner[k]]
        self.comps = comps
        if not comps:
            self.sites: List[Dict[str, Any]] = []
            return
        self.raster = _Raster(comps)
        delta = float(np.clip(0.25 * min(2.0 * float(c.area()) / max(_perimeter(c), 1e-6) for c in comps) * 2.0, 1.2, 4.0))
        above, below = [b.slice(self.at + delta) for b in self.bodies], [b.slice(self.at - delta) for b in self.bodies]
        self.sites = _describe_sites(comps, owner, self.raster, above, below, delta)
        for s in self.sites:
            self._lean(s)
            s.update({"style": "flat", "relief": None, "skip": 0.0, "slide": None, "crest": s["along"], "spread": None, "own_grad": s["grad"]})

    def _lean(self, s: Dict[str, Any]) -> None:
        """Seam square to the branch: slope of the seam plane in (u, v), limited so that wide sections do not swing far."""
        g = np.array(s["lean"], dtype=np.float64)
        e, f = s["along"], np.array([-s["along"][1], s["along"][0]])
        out = np.zeros(2)
        for d, width in ((e, s["long"]), (f, s["short"])):
            k = float(np.clip(g @ d, -TILT_MAX, TILT_MAX))
            if abs(k) < 0.12 or s["kind"] in ("lattice",):
                k = 0.0
            out += float(np.clip(k, -9.0 / (0.5 * width), 9.0 / (0.5 * width))) * d
        self._set_plane(s, -out)

    @staticmethod
    def _set_plane(s: Dict[str, Any], grad: np.ndarray) -> None:
        n = np.array([-grad[0], -grad[1], 1.0])
        s["grad"], s["normal"] = grad, n / np.linalg.norm(n)

    def centre3(self, s: Dict[str, Any]) -> np.ndarray:
        return np.array([*s["centre"], self.at])

    def height_at(self, s: Dict[str, Any], p: np.ndarray) -> float:
        h = float(s["grad"] @ (p - s["centre"]))
        if s["relief"]:
            q, a = p - s["centre"], s["crest"]
            h += s["relief"]["amp"] * float(s["relief"]["f"](q @ a, q @ np.array([-a[1], a[0]])))
        top = 9.0 + (s["relief"]["amp"] if s["relief"] else 0.0)          # the same limit as in `_field`
        return float(np.clip(h, -top, top)) + s["skip"]

    # -- the seam surface
    def _field(self) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        spans_u, spans_v = [], []
        for s in self.sites:
            b = s["comp"].bounds()
            r = s["relief"]["step"] if s["relief"] else (4.0 if np.any(s["grad"]) or s["skip"] else 9.0)
            r = min(r, max(0.5 * s["inscribed"], 0.8))
            spans_u.append((b[0] - 3.0, b[2] + 3.0, r))
            spans_v.append((b[1] - 3.0, b[3] + 3.0, r))
        us, vs = _coords(self.lo[0] - 14.0, self.hi[0] + 14.0, spans_u), _coords(self.lo[1] - 14.0, self.hi[1] + 14.0, spans_v)
        while len(us) * len(vs) > 260_000:                            # a very large cut: a coarser net, the same for both sides of the seam
            us, vs = np.append(us[:-1:2], us[-1]), np.append(vs[:-1:2], vs[-1])
        U, V = np.meshgrid(us, vs, indexing="ij")
        near, dist = self.raster.at(U, V)
        w = np.zeros_like(U)
        for k, s in enumerate(self.sites):
            m = near == k
            if not m.any() or not (np.any(s["grad"]) or s["relief"] or s["skip"]):
                continue
            du, dv = U[m] - s["centre"][0], V[m] - s["centre"][1]
            h = s["grad"][0] * du + s["grad"][1] * dv + s["skip"]
            if s["relief"]:
                a = s["crest"]
                h = h + s["relief"]["amp"] * s["relief"]["f"](du * a[0] + dv * a[1], -du * a[1] + dv * a[0])
            top = 9.0 + (s["relief"]["amp"] if s["relief"] else 0.0)
            full = 2.5 + 0.8 * top
            w[m] = (np.clip(h, -top, top) if not s["skip"] else h) * np.clip(1.0 - (dist[m] - full) / 4.0, 0.0, 1.0)
        gu, gv = np.gradient(w, us, vs)
        off = 0.5 * max(self.g, 0.02) * np.clip(np.sqrt(1.0 + gu ** 2 + gv ** 2), 1.0, 2.0)     # the gap is measured square to the seam
        return us, vs, w, off

    def _wave_way(self, ring: np.ndarray) -> np.ndarray:
        """Along the walls and plates, never through their thickness: there a wave would only sharpen the edges. Struts alone: along their row."""
        live = [s for s in self.sites if not s["skip"]]
        flat = [s for s in live if s["long"] > 1.8 * s["short"] and s["long"] > 25.0]
        if sum(s["area"] for s in flat) < 0.5 * sum(s["area"] for s in live):
            return _min_rect(ring)[2]
        m = sum(s["area"] * (s["long"] ** 2 - s["short"] ** 2) * np.outer(s["along"], s["along"]) for s in flat)
        return np.linalg.eigh(m)[1][:, 1]

    def set_wave(self, sites: Sequence[Dict[str, Any]], along: Optional[np.ndarray] = None) -> None:
        """One wave through all given places, as long as in 1.5 and a little higher on large cuts: it follows the longest side of the cut, or `along`."""
        ring = np.vstack([s["outer"] for s in self.sites if not s["skip"]])
        e = np.asarray(along, dtype=np.float64) if along is not None else self._wave_way(ring)
        q = ring @ e
        span, middle = max(float(np.ptp(q)), 1.0), 0.5 * float(q.max() + q.min()) * e
        cycles = max(1.5, min(4.0, round(max(span, 30.0) / 55.0 * 2.0) * 0.5))
        share, phase = WAVES[self.wave_try]
        amp = share * min(WAVE_MAX, max(1.6, 0.055 * span), SLOPE_MAX * span / (2.0 * cycles) / math.pi)
        for s in sites:
            s["wave"] = {"along": e, "from": middle, "span": span, "cycles": cycles, "amp": amp, "phase": phase, "places": len(sites)}
            s["crest"] = e

    def halves(self, grown: bool = False) -> Tuple[List[mf.Manifold], List[mf.Manifold]]:
        """Every body below and above the seam surface. `grown`: with the seams that grow from the branches, else those places are cut flat."""
        us, vs, w, off = self._field()
        depth = self.at - self.lo[2] + 25.0
        o, n, s, t = np.array([0.0, 0.0, self.at]), np.array([0.0, 0.0, 1.0]), np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0])
        lo = il._knife(o, n, s, t, us, vs, w - off, depth)
        hi = il._knife(o, n, s, t, us, vs, w + off, depth)
        low, high = [b ^ lo for b in self.bodies], [b - hi for b in self.bodies]
        for s in self.sites if grown else ():
            g = s.get("grown")
            if g:
                k = s["body"]
                low[k], high[k] = (low[k] + g["zone"]) - g["not_low"], (high[k] + g["zone"]) - g["not_up"]
        return low, high


def _join(shells: Sequence[mf.Manifold]) -> mf.Manifold:
    """One solid from shells that do not touch, cavities included (`Manifold.compose` drops inside-out shells)."""
    if len(shells) == 1:
        return shells[0]
    verts, tris, at = [], [], 0
    for m in shells:
        mesh = m.to_mesh()
        verts.append(np.asarray(mesh.vert_properties)[:, :3])
        tris.append(np.asarray(mesh.tri_verts, dtype=np.int64) + at)
        at += len(verts[-1])
    out = mf.Manifold(mf.Mesh(vert_properties=np.ascontiguousarray(np.vstack(verts), dtype=np.float32), tri_verts=np.ascontiguousarray(np.vstack(tris), dtype=np.uint32)))
    if out.status() != mf.Error.NoError or out.is_empty():
        raise RuntimeError("shells did not join")
    return out


def _islands(bodies: Sequence[mf.Manifold], origins: Sequence[int]) -> List[Dict[str, Any]]:
    """Separate pieces of every body, each with its own closed cavities (`decompose` returns those as loose, inside-out shells)."""
    out = []
    for b, o in zip(bodies, origins):
        shells = [(p, float(p.volume())) for p in b.decompose()]
        pieces = [[p] for p, v in shells if v > 1e-2]
        boxes, volumes = [sc.box(p[0]) for p in pieces], [v for _p, v in shells if v > 1e-2]
        outer = list(volumes)
        if not pieces:
            continue
        for cavity, v in shells:
            if v >= -1e-9:
                continue
            bb = sc.box(cavity)
            around = [i for i, q in enumerate(boxes) if np.all(q[:3] <= bb[:3]) and np.all(q[3:] >= bb[3:])]
            if len(around) > 1:
                p = sc.points_of(cavity)[0]
                around = [i for i in around if len(pieces[i][0].ray_cast(p.tolist(), (p + [977.0, 1311.0, 10007.0]).tolist())) % 2 == 1] or around
            if around:
                i = min(around, key=lambda k: outer[k])
                pieces[i].append(cavity)
                volumes[i] += v
        for shell, v in zip(pieces, volumes):
            try:
                whole = _join(shell)
            except RuntimeError:
                whole = b ^ shell[0]                                      # shells that do not join: by booleans, without the pieces lying inside
                for other in pieces:
                    if other is not shell and np.all(sc.box(other[0])[:3] >= sc.box(shell[0])[:3]) and np.all(sc.box(other[0])[3:] <= sc.box(shell[0])[3:]):
                        whole = whole - other[0]
            out.append({"man": whole, "origin": o, "volume": v})
    return out


def _holds_point(man: mf.Manifold, bb: np.ndarray, p: np.ndarray, r: float) -> bool:
    if np.any(p < bb[:3] - r) or np.any(p > bb[3:] + r):
        return False
    ball = mf.Manifold.sphere(r, 8).translate(p.tolist())
    return float((man ^ ball).volume()) > 0.35 * float(ball.volume())


# --------------------------------------------------------------------------------------
# Locks
# --------------------------------------------------------------------------------------

def _frame3(s: Dict[str, Any], direction2: np.ndarray, flip: bool) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(slide, across, normal) unit vectors on the seam plane of a site; `flip` turns the normal to the lower side."""
    n = s["normal"] if not flip else -s["normal"]
    d = np.array([direction2[0], direction2[1], float(s["grad"] @ direction2)])
    d = d / np.linalg.norm(d)
    return d, np.cross(n, d), n


def _lock_dovetail(cut: _Cut, s: Dict[str, Any], direction2: np.ndarray, flip: bool, room: float) -> Dict[str, Any]:
    d, across, n = _frame3(s, direction2, flip)
    origin = cut.centre3(s)
    ring = np.column_stack([s["outer"], [cut.at + float(s["grad"] @ (p - s["centre"])) for p in s["outer"]]]) - origin
    a, b = ring @ d, ring @ across
    sec = {"s_min": float(a.min()), "s_max": float(a.max()), "t_min": float(b.min()), "t_max": float(b.max())}
    dims = il.dovetail_dims(sec["s_max"] - sec["s_min"], min(sec["t_max"] - sec["t_min"], 1.5 * s["inscribed"]), room / 0.42, cut.g, cut.nozzle, flank_fit_mm=max(cut.g, 0.04))
    # The lock sits around the deepest place of the section, not around the middle of its box.
    mid = float((np.array([*s["probe"], cut.at + float(s["grad"] @ (s["probe"] - s["centre"]))]) - origin) @ across)
    half = 0.5 * (sec["t_max"] - sec["t_min"])
    sec.update({"t_min": mid - half, "t_max": mid + half})
    jt = {"origin": origin, "normal": n, "s_hat": d, "t_hat": across, "section": sec}
    g, floor = max(cut.g, 0.04), sec["s_min"] + dims["floor_mm"]
    hook = dims["undercut_mm"] - g / math.cos(math.radians(il.DOVETAIL_FLANK_DEG)) - g * math.tan(math.radians(il.DOVETAIL_FLANK_DEG))
    if hook < HOOK_MIN:
        raise ValueError("small")
    male = il._dovetail_solid(jt, dims, floor + g, sec["s_max"] + 2.0, 0.0, 0.0, 0.5 * g + 1.0)
    female = il._dovetail_solid(jt, dims, floor, sec["s_max"] + 4.0, g, g, 1.0)
    guard = il._dovetail_solid(jt, dims, floor + 0.3 * dims["slide_length_mm"], sec["s_max"] - 0.35 * (sec["s_max"] - sec["s_min"]), g + 0.9 * dims["wall_mm"], g + 0.9 * dims["wall_mm"], 0.0)
    return {"units": [(male, female, guard)], "move": -d, "twist": None, "depth_mm": round(dims["depth_mm"], 1), "undercut_mm": round(hook, 2),
            "clearance_mm": round(dims["flank_clearance_mm"], 3)}


def _lock_suture(cut: _Cut, s: Dict[str, Any], direction2: np.ndarray, flip: bool, room: float, scale: float = 1.0) -> Dict[str, Any]:
    """Round heads on narrower necks, straight along the slide: a jigsaw seam. Several heads along a wide section."""
    d, across, n = _frame3(s, direction2, flip)
    origin = cut.centre3(s)
    ring = np.column_stack([s["outer"], [cut.at + float(s["grad"] @ (p - s["centre"])) for p in s["outer"]]]) - origin
    a, b = ring @ d, ring @ across
    width, wall = float(b.max() - b.min()), max(3.0 * cut.nozzle, 1.6)
    g = max(cut.g, 0.04)
    radius = min(0.19 * width, 5.5, (room - 2.0) / 1.7) * scale
    if radius < 2.2:
        raise ValueError("small")
    heads = max(1, int(width // max(5.2 * radius, 24.0)))
    pitch = width / heads
    if pitch < 2.0 * (radius + g + wall):
        raise ValueError("small")
    up = 0.72 * radius                                                 # centre of the head below the seam; neck = 0.69 R
    neck = math.sqrt(radius ** 2 - up ** 2)
    hook = radius - max(neck + g, math.sqrt((radius + g) ** 2 - (up - 0.5 * g) ** 2))      # what is left of the undercut once the gap is taken
    if hook < HOOK_MIN:
        raise ValueError("small")
    lo, hi = float(a.min()) - 2.0, float(a.max()) + 2.0
    mat = np.column_stack([across, -n, np.cross(across, -n)])          # extrude along +-d, whichever keeps the frame right-handed
    sign = 1.0 if float(np.cross(across, -n) @ d) > 0 else -1.0
    below = mf.CrossSection.square([4.0 * width + 100.0, 200.0], True).translate([0.0, 100.0])

    def solid(profile: mf.CrossSection, z0: float, z1: float) -> mf.Manifold:
        z = (z0, z1) if sign > 0 else (-z1, -z0)
        return mf.Manifold.extrude(profile, z[1] - z[0]).translate([0.0, 0.0, z[0]]).transform(np.column_stack([mat, origin]).tolist())

    mid, part, units = 0.5 * (lo + hi), 0.22 * (hi - lo - 4.0), []
    for k in range(heads):
        x = float(b.min()) + (k + 0.5) * pitch
        stem = mf.CrossSection([[(x - neck, -0.5 * g - 1.0), (x + neck, -0.5 * g - 1.0), (x + neck, up), (x - neck, up)]])
        prof = mf.CrossSection.circle(radius, 48).translate([x, up]) + stem
        units.append((solid(prof, lo, hi), solid(prof.offset(g, mf.JoinType.Round, 2.0, 48), lo - 1.0, hi + 1.0),
                      solid(prof.offset(g + 0.9 * wall, mf.JoinType.Round, 2.0, 48) ^ below, mid - part, mid + part)))
    return {"units": units, "move": -d, "twist": None, "depth_mm": round(up + radius, 1), "undercut_mm": round(hook, 2), "clearance_mm": round(g, 3)}


def _lock_bayonet(cut: _Cut, s: Dict[str, Any], _direction2: np.ndarray, flip: bool, room: float) -> Dict[str, Any]:
    n = s["normal"] if not flip else -s["normal"]
    body = cut.bodies[s["body"]]
    jt = il._bayonet_joint(body, cut.centre3(s), n, cut.g, cut.nozzle, max_depth_mm=min(room, 24.0))
    off = float(np.linalg.norm(jt["origin"] - cut.centre3(s)))
    hook = jt["dims"]["lug_height_mm"] - 1.5 * max(cut.g, 0.04)
    if off > 0.15 * s["inscribed"] + 0.5 or hook < HOOK_MIN:
        raise ValueError("off axis")
    return {"units": [(jt["male"], jt["female"], jt["envelope"])], "move": -n,
            "twist": {"axis": (-n).tolist(), "axis_point_mm": jt["origin"].tolist(), "angle_deg": il.BAYONET_TWIST_DEG}, "depth_mm": round(jt["dims"]["stud_depth_mm"], 1),
            "undercut_mm": round(hook, 2), "clearance_mm": round(cut.g, 3)}


_LOCKS: Dict[str, Callable[..., Dict[str, Any]]] = {"tapered_dovetail": _lock_dovetail, "locking_suture": _lock_suture, "branch_bayonet": _lock_bayonet}


def _slides(cut: _Cut, s: Dict[str, Any], style: str, others: Sequence[Dict[str, Any]]) -> List[np.ndarray]:
    """In-plane directions from which a lock could be slid in, free ones first."""
    e = s["along"]
    f = np.array([-e[1], e[0]])
    if style == "branch_bayonet":
        return [e]
    if style == "locking_suture" and s["long"] > 1.35 * s["short"]:
        cand = [f, -f]                                                  # across the plate, never along it
    else:
        turns = [np.array([math.cos(a), math.sin(a)]) for a in np.arange(0, 2 * math.pi, math.pi / 4)]
        square = [turns[k] for k in (0, 4, 2, 6)]                       # along the axes of the model: "to the front", not "at a slant"
        cand = square + [f, -f, e, -e] + turns if s["long"] < 1.25 * s["short"] else [f, -f, e, -e] + turns
    reach = float(max(np.ptp(cut.lo[:2]), np.linalg.norm(cut.hi[:2] - cut.lo[:2])))

    def blocked(d: np.ndarray) -> float:
        track = mf.CrossSection.batch_hull([s["comp"], s["comp"].translate((d * reach).tolist())])
        return sum(float((track ^ o["comp"]).area()) for o in others)

    return sorted(cand, key=lambda d: round(blocked(d), 0))              # stable: straight across the section before slanted ways


# --------------------------------------------------------------------------------------
# The splitter
# --------------------------------------------------------------------------------------

class SiteSplitter:
    def __init__(self, bed_mm: Sequence[float], clearance_mm: Optional[float] = None, nozzle_mm: float = 0.4, mode: str = "auto", styles: Sequence[str] = (),
                 allow_substitute: bool = False, field: Optional[Dict[str, Any]] = None, stress: Optional[Tuple[np.ndarray, np.ndarray]] = None,
                 nodes_mm: Optional[np.ndarray] = None, max_parts: int = 36, progress: Optional[Callable[[str], None]] = None, swell: bool = False, hidden: bool = False) -> None:
        self.bed = [float(b) for b in bed_mm]
        self.usable = [max(18.0, b - 8.0) for b in self.bed]
        self.asked = None if clearance_mm is None else float(clearance_mm)      # None: every joint takes the gap that suits it
        self.g, self.nozzle, self.mode, self.styles = GAP_FIELD if self.asked is None else self.asked, float(nozzle_mm), mode, list(styles)
        self.allow_substitute, self.field, self.stress = allow_substitute, field, stress
        self.nodes = nodes_mm if nodes_mm is not None and len(nodes_mm) else None
        self.max_parts, self.progress = int(max_parts), progress
        self.seams: List[Dict[str, Any]] = []
        self.cuts: List[Dict[str, Any]] = []
        self.locks: List[np.ndarray] = []                              # world boxes of finished locks: later cuts stay away
        self.refusals: List[Dict[str, Any]] = []
        self.notes: List[Dict[str, Any]] = []
        self.used: Dict[str, int] = {}
        self.parts: List[mf.Manifold] = []
        self.origin_of: List[int] = []
        self.entangled: List[List[int]] = []
        self.removed = 0.0                                              # material taken by gaps and locks, exactly
        self.work = 0                                                  # triangles pushed through trial cuts: a limit that does not depend on the speed of the computer
        self.places: List[Dict[str, Any]] = []                         # cuts across branches that the user pointed at
        self.glue_at: List[np.ndarray] = []                            # joints that caught during assembly in an earlier attempt: no petals there
        self.avoid: List[Tuple[str, float]] = []                       # places that gave a knife edge in an earlier attempt
        self.swell, self.hidden = bool(swell), bool(hidden)
        self.model: Optional[mf.Manifold] = None                       # the whole body: what was parted off earlier must not get the sepals of a later joint
        self.swollen: List[mf.Manifold] = []                           # what the swellings added, in the world: only when the user asked for them

    def gap(self, style: str, site: Optional[Dict[str, Any]] = None) -> float:
        if site is not None and site.get("click") and style in sp.wc.CLICKS:
            return sp.wc.SEAT                                             # the wedge closes its own gap
        return default_gap(style) if self.asked is None else self.asked

    def look(self, s: Dict[str, Any], style: str, turned: bool = False) -> None:
        """Visible or hidden at this place: hidden only when asked for and possible; else the site remembers why its seam shows."""
        why_not = (s.get("no_quiet", {}).get(style) or sp.hide_fits(style, s, self.nozzle)) if s.get("wants_hidden", self.hidden) else None
        if turned and why_not is None and s.get("wants_hidden", self.hidden):
            why_not = two("kilka gałęzi wkręca się tu razem ukosem, a schowane płatki przebiłyby skórę", "several branches are turned in together here at a slant, and hidden petals would come out through the skin")
        s["quiet"], s["shows"] = bool(s.get("wants_hidden", self.hidden)) and why_not is None, why_not
        s["click"], s["no_click"] = False, None
        if style == "grown_smooth":
            s["quiet"], s["shows"] = False, None                         # already one line on the skin: there is nothing to hide
        if style in sp.wc.CLICKS and not s["quiet"] and s["kind"] != "tube":
            s["no_click"] = s.get("no_wedge", {}).get(style) or sp.click_fits(style, s)
            s["click"] = s["no_click"] is None
            if style == "grown_smooth" and not s["click"]:
                s["quiet"] = sp.hide_fits("grown_calyx", s, self.nozzle) is None and "grown_smooth" not in s.get("no_quiet", {})
            s["extra_room"] = max(0.0, (self.asked or 0.0) - 0.20)       # a printer known to be tight asks for more room than the 0.20 of the test print

    # ---- does it fit
    def fits(self, man: mf.Manifold) -> bool:
        return sc.place_on_bed(sc.points_of(man), self.bed, slack=2.0) is not None

    # ---- where to cut
    def _score(self, bodies: Sequence[mf.Manifold], axis: int, c: float, world: np.ndarray) -> Optional[Tuple[float, Dict[str, Any]]]:
        """How bad is this place for a cut: forks, sudden changes, grazing, slivers, stress peaks. Lower is better."""
        delta = 5.0
        here = [b.slice(c) for b in bodies]
        area = sum(float(x.area()) for x in here)
        if area < 1.0:
            return None
        lo, hi = [b.slice(c - delta) for b in bodies], [b.slice(c + delta) for b in bodies]
        comps = [q for x in here for q in x.decompose() if float(q.area()) > 0.05]
        if not comps:
            return None
        n0, nl, nh = len(comps), sum(len(x.decompose()) for x in lo), sum(len(x.decompose()) for x in hi)
        per = [_perimeter(q) for q in comps]
        al, ah = sum(float(x.area()) for x in lo), sum(float(x.area()) for x in hi)
        jump = min(2.0, abs(ah - al) / area)
        graze = sum(float((a ^ (a - b)).area()) + float((b - a).area()) for a, b in zip(lo, hi)) / (2.0 * delta * max(sum(per), 1e-6))
        thin = [4.0 * float(q.area()) / max(p, 1e-6) for q, p in zip(comps, per)]           # diameter of a strut, twice the thickness of a plate
        tiny = sum(1 for t in thin if t < 5.0) / n0
        crumbs = sum(1 for q in comps if float(q.area()) < 12.0) / n0
        score = 0.7 * jump + 0.5 * min(3.0, (abs(nl - n0) + abs(nh - n0)) / n0) + 1.4 * max(0.0, graze - 0.35) + 0.5 * tiny + 0.9 * crumbs + 0.015 * n0
        info: Dict[str, Any] = {"sites": n0, "jump": round(jump, 2), "lean": round(graze, 2)}
        if self.stress is not None:
            pts, val = self.stress
            near = np.abs(pts[:, axis] - c) < 5.0
            if int(near.sum()) >= 4:
                box_ok = near & np.all((pts >= world[:3] - 3.0) & (pts <= world[3:] + 3.0), 1)
                if int(box_ok.sum()) >= 4:
                    s = float(val[box_ok].mean() + 0.45 * np.percentile(val[box_ok], 90))
                    info["stress"] = round(s, 3)
                    score += 0.8 * s
        if self.nodes is not None:
            near = (np.abs(self.nodes[:, axis] - c) < 9.0) & np.all((self.nodes >= world[:3] - 3.0) & (self.nodes <= world[3:] + 3.0), 1)
            share = float(near.sum()) / max(1.0, float(n0))
            info["forks_near"] = int(near.sum())
            score += 0.5 * min(1.5, share)
        score += sum(0.9 for a, at in self.avoid if a == "XYZ"[axis] and abs(at - c) < 6.0)
        for b in self.locks:
            if b[axis] - 1.0 < c < b[axis + 3] + 1.0 and sc.boxes_meet(b, world):
                score += 2.5
                info["crosses_lock"] = True
        return score, info

    def candidates(self, bodies: Sequence[mf.Manifold], world: np.ndarray, only: Optional[Tuple[int, float, float]] = None) -> List[Dict[str, Any]]:
        """Places for the next cut, best first."""
        ext = world[3:] - world[:3]
        windows: List[Tuple[int, float, float, float]] = []
        if only is not None:
            windows.append((only[0], only[1], only[2], 0.0))
        else:
            over = [a for a in range(3) if ext[a] > self.usable[a]]
            if not over:
                over = [int(np.argmax(ext / np.asarray(self.usable)))]
            for a in over:
                k = max(2, int(math.ceil(ext[a] / self.usable[a])))
                rank = 0.12 * sorted(over, key=lambda q: -ext[q] / self.usable[q]).index(a)
                for extra in (0, 1):
                    kk = k + extra
                    for m in range(1, kk):
                        lo, hi = world[a + 3] - self.usable[a] * (kk - m), world[a] + self.usable[a] * m
                        lo, hi = max(lo, world[a] + 12.0), min(hi, world[a + 3] - 12.0)
                        if hi - lo > 0.5:
                            windows.append((a, lo, hi, rank + 0.45 * extra + 0.10 * abs(kk - 2 * m)))
        found: Dict[Tuple[int, int], Dict[str, Any]] = {}
        local: Dict[int, List[mf.Manifold]] = {}
        for a, lo, hi, base in windows:
            loc = local.setdefault(a, [_apply(b, _to_local(a)) for b in bodies])
            count = int(np.clip((hi - lo) / 3.5, 1, 26)) + 1
            for c in np.linspace(lo, hi, count) if hi - lo > 1.0 else [0.5 * (lo + hi)]:
                key = (a, int(round(float(c) * 2)))
                r = self._score(loc, a, float(c), world) if key not in found else None
                if r is None:
                    continue
                middle = 0.5 * (world[a] + world[a + 3])
                score = r[0] + base + 0.2 * abs(c - middle) / max(ext[a], 1.0)
                found[key] = {"axis": a, "at": float(c), "score": score, **r[1]}
        ranked = sorted(found.values(), key=lambda q: q["score"])
        picked: List[Dict[str, Any]] = []
        for q in ranked:                                                # spread: no point in trying five neighbours
            if all(p["axis"] != q["axis"] or abs(p["at"] - q["at"]) > 6.0 for p in picked):
                picked.append(q)
            if len(picked) == 9:
                break
        for q in picked:                                                # what is still to be cut after this one
            n = np.eye(3)[q["axis"]].tolist()
            halves = [p for b in bodies for half in b.split_by_plane(n, q["at"]) for p in half.decompose() if float(p.volume()) > SLIVER_MM3]
            q["parts_ahead"] = sum(self._estimate(p) for p in halves)
            q["score"] += PEEL * sum(self._peeled(p, q["axis"], q["at"]) for p in halves)
        least = min((q["parts_ahead"] for q in picked), default=0)
        for q in picked:
            q["rank"] = q["score"] + 0.4 * (q["parts_ahead"] - least)
        return sorted(picked, key=lambda q: q["rank"])

    @staticmethod
    def _peeled(man: mf.Manifold, axis: int, at: float) -> bool:
        """Is this piece a slice peeled off along a branch or a wall, and not a length cut across it: a thin layer whose whole broad side is the cut."""
        bb = sc.box(man)
        ext = bb[3:] - bb[:3]
        depth = float(ext[axis])
        if depth > 0.4 * float(np.delete(ext, axis).max()):
            return False
        inner = at + 0.02 * (1.0 if bb[axis] + bb[axis + 3] > 2.0 * at else -1.0)
        face = _apply(man, _to_local(axis)).slice(inner)
        area = float(face.area())
        if depth > 5.0 * area / max(_perimeter(face), 1e-6):             # deeper than two and a half walls: part of a shell, not a layer
            return False
        return area > 0.6 * float(man.volume()) / max(depth, 1e-6)

    def _estimate(self, man: mf.Manifold) -> int:
        bb = sc.box(man)
        ext = bb[3:] - bb[:3]
        if np.all(ext <= np.asarray(self.usable) + 6.0) or (float(ext.max()) < 1.45 * max(self.bed) and sc.place_on_bed(sc.points_of(man), self.bed, slack=6.0, every=4) is not None):
            return 1
        return max(2, int(np.prod(np.ceil(ext / np.asarray(self.usable)))))

    # ---- cutting
    def split(self, bodies: List[Dict[str, Any]], only: Optional[List[Tuple[int, float, float]]] = None, bed_cuts: bool = True) -> Dict[str, Any]:
        """Recursively divide a cluster of bodies [{man, origin}]. Returns {"parts": ids, "steps": moves}."""
        if not only and (not bed_cuts or all(self.fits(b["man"]) for b in bodies)):
            return self._leaves(bodies)
        world = np.concatenate([np.min([sc.box(b["man"])[:3] for b in bodies], 0), np.max([sc.box(b["man"])[3:] for b in bodies], 0)])
        window, later = None, []
        if only:
            mid = 0 if len(only[0]) > 3 else len(only) // 2              # cuts planned one after another keep their order
            window, later = only[mid], only[:mid] + only[mid + 1:]
        if len(self.parts) + 2 > self.max_parts:
            self._too_many()
        report_progress(f"Cięcie {len(self.cuts) + 1}: szukam miejsca i dobieram łączenia…", f"Cut {len(self.cuts) + 1}: looking for a place and choosing the joints…")
        tries = self.candidates([b["man"] for b in bodies], world, window)
        if window is not None and len(window) > 3:
            tries = [{**q, "planned": window[3]} for q in tries]
        # Drafts first: places, joints and motions on flat halves. Seams that grow from the branches are cut only at the place that wins.
        drafts: List[Dict[str, Any]] = []
        last: Optional[Dict[str, Any]] = None
        waiting, done_, finals = list(enumerate(tries)), [], 0
        while waiting or any(r["ok"] and all(r is not q for q in done_) for r in drafts):
            while waiting:
                k, q = waiting.pop(0)
                res = self._cut(bodies, q, world, draft=True)
                res["badness"] += 1.0 * (q["rank"] - tries[0]["rank"])    # a nicer seam is not worth a worse place or one more part
                drafts.append(res)
                self.work += sum(b["man"].num_tri() for b in bodies)
                left = [r for r in drafts if r["ok"] and all(r is not d for d in done_)]
                open_ = [r["badness"] + r["fork"] for r in left]
                if open_ and (min(open_) < 0.3 or (k >= (2 if min(left, key=lambda r: r["badness"] + r["fork"])["fork"] else 1) and min(open_) < 0.85) or (k >= 3 and min(open_) < 3) or self.work > WORK_LIMIT):    # good, or good enough
                    break
            left = [r for r in drafts if r["ok"] and all(r is not d for d in done_)]
            if not left:
                break
            ready = sorted(left, key=lambda r: r["badness"])
            turned = [r for r in ready if r["turned"]]
            if ready[0]["fork"] and turned and turned[0]["badness"] < ready[0]["badness"] + ready[0]["fork"]:      # a place next to a fork gives way only to one where the branches can be turned in
                ready = turned
            done_.append(ready[0])
            finals += 1
            res = self._settle(ready[0]["ctx"], draft=False)
            if last is None or (res["ok"], -res.get("thin", 0)) > (last["ok"], -last.get("thin", 0)):
                last = res
            if last["ok"] and (not last["thin"] or finals >= 3):           # thin edges: see whether the next place does better
                break
        if not drafts:
            if window is not None:                                       # the asked-for plane misses this piece
                return self.split(bodies, later, bed_cuts)
            raise SplitRefused("Nie znalazłem miejsca na cięcie tej bryły.", "No place was found to cut this body.")
        last = last or min(drafts, key=lambda r: r["badness"])
        if not last["ok"]:
            raise SplitRefused(last["pl"], last["en"], last.get("code", "cannot_cut"), last.get("suggest"))
        for r in drafts:                                                 # places and packs point at one another: without this the solids of all drafts stay in memory
            if r.get("cut") is not last["cut"] and r.get("cut") is not None:
                for s in r["cut"].sites:
                    s.clear()
                r["cut"].bodies = []
            r.pop("ctx", None)
        drafts.clear()
        return self._commit(last, later, bed_cuts)

    def _too_many(self) -> None:
        raise SplitRefused(f"Podział dałby więcej niż {self.max_parts} części. Zmniejsz model albo wybierz większy stół.", f"The split would give more than {self.max_parts} parts. Scale the model down or choose a larger bed.", "too_many_parts")

    def _leaves(self, bodies: List[Dict[str, Any]]) -> Dict[str, Any]:
        ids = []
        if len(self.parts) + len(bodies) > self.max_parts:
            self._too_many()
        for b in bodies:
            self.parts.append(b["man"])
            self.origin_of.append(b["origin"])
            ids.append(len(self.parts))
        steps: List[Dict[str, Any]] = []
        if len(ids) > 1:                                                 # separate bodies of the model lying in one another
            plan, stuck = sc.find_plan([self.parts[i - 1] for i in ids])
            steps = [{"moving": [ids[k - 1] for k in m["moving"]], "fixed": [ids[k - 1] for k in m["fixed"]], "direction": m["direction"], "twist": None, "loose": True} for m in plan]
            for group in stuck:
                self.entangled.append([ids[k - 1] for k in group])
        return {"parts": ids, "steps": steps}

    def _commit(self, res: Dict[str, Any], later: List[Tuple[int, float, float]], bed_cuts: bool) -> Dict[str, Any]:
        cut: _Cut = res["cut"]
        back = cut.rot.T
        self.removed += res["gone"]
        self.swollen += [_apply(m, back) for m in res.get("swollen", [])]
        span = np.concatenate([np.min([sc.box(b["man"])[:3] for c in res["clusters"] for b in c["bodies"]], 0), np.max([sc.box(b["man"])[3:] for c in res["clusters"] for b in c["bodies"]], 0)])
        for seam in self.seams:                                          # a later cut may have to run through an earlier lock
            bb = seam.get("lock_box")
            if bb is not None and bb[cut.axis] - 6.0 < cut.at < bb[cut.axis + 3] + 6.0 and sc.boxes_meet(bb, span):
                seam["crossed"] = True
        first = len(self.seams)
        waves = [s["wave"] for s in cut.sites if not s["skip"] and s["style"] == "bio_wave_2d"]
        for s in cut.sites:
            if s["skip"]:
                continue
            s["wave"]["places"] = sum(1 for w in waves if abs(float(w["along"] @ s["wave"]["along"])) > 0.999 and w["amp"] == s["wave"]["amp"] and w["span"] == s["wave"]["span"])      # places on the very same wave
            self.used[s["style"]] = self.used.get(s["style"], 0) + 1
            p = s["probe"]
            grown = s.get("grown")
            h = cut.at + cut.height_at(s, p)
            lift = 0.5 * self.g + min(1.0, 0.25 * s["inscribed"])
            lock = s.get("lock")
            k = next(i for i, x in enumerate(cut.sites) if x is s)
            grid = cut.raster.inside(k, max(3.0, s["long"] / 7.0))[:60] if s["long"] > 12.0 else np.zeros((0, 2))
            grid3 = [(cut.at + cut.height_at(s, q), q) for q in grid]
            spots = [(back @ np.array([*q, cut.at + cut.height_at(s, q)]), d) for q, d in s["spots"]]
            ends = [(back @ np.array([*q, z - lift]), back @ np.array([*q, z + lift])) for z, q in grid3]
            sides = back @ np.array([*p, h - lift]), back @ np.array([*p, h + lift])
            centre, normal = back @ np.array([*s["centre"], cut.at]), back @ s["normal"]
            extra: Dict[str, Any] = {}
            if grown:
                sides = back @ grown["below"], back @ grown["above"]
                spots, ends, centre, normal = [(back @ q, 0.0) for q in grown["skin"]], [sides], back @ grown["centre"], back @ grown["axis"]
                bb = sc.box(_apply(grown["not_low"], back))
                lock = {"box": np.concatenate([bb[:3] + sp.gs.PAD, bb[3:] - sp.gs.PAD])}
                seam = s["spot"]["seam"]
                extra = {"grown": {"height_mm": round(seam.span[1] - seam.span[0] - 3.0, 1), **({"petals": seam.n} if hasattr(seam, "n") else {"lobes": seam.lobes, "neck_mm": round(seam.neck, 1)}),
                                   **({"added_cm3": round(grown["added_mm3"] / 1000.0, 2)} if grown.get("added_mm3") else {}), "shifted_mm": s["spot"]["off"], **click_facts(s)}, **({"row": row_of(s["spot"], back)} if s["click"] else {})}
            self.seams.append({
                "style": s["style"], "kind": s["kind"], "load": s["load"], "size_mm": [round(s["long"], 1), round(s["thick"] if s["kind"] in ("plate", "tube", "shell") else s["short"], 1)],
                "center_mm": centre, "normal": normal, "tried": s["tried"], "site": s, "spots": spots, "cut": len(self.cuts) + 1, "gap_mm": self.gap(s["style"], s), "hidden": bool(s["quiet"]), "shows": s["shows"],
                "grid": ends, "side_a": sides[0], "side_b": sides[1], "ball": min(0.4, 0.15 * s["inscribed"]),
                "slope_deg": s["relief"]["slope_deg"] if s["relief"] else 0.0, "lean_deg": round(math.degrees(math.atan(float(np.linalg.norm(s["grad"])))), 1),
                **({"lock": {k: v for k, v in lock.items() if k in ("depth_mm", "undercut_mm", "heads", "clearance_mm")}} if lock and not grown else {}), **({"lock_box": lock["box"]} if lock else {}), **extra,
            })
            if lock:
                self.locks.append(lock["box"])
            for heavy in ("crop", "known", "pack", "grown", "swell", "group"):
                s.pop(heavy, None)
        self.cuts.append({"axis": "XYZ"[cut.axis], "at_mm": round(cut.at, 2), "seams": list(range(first + 1, len(self.seams) + 1)), **{k: v for k, v in res["place"].items() if k not in ("axis", "at", "planned")}})
        if self.progress:
            self.progress(f"{len(self.cuts)}")
        cut.bodies = []
        res.pop("ctx", None)
        res.pop("pieces", None)
        done: Dict[int, Dict[str, Any]] = {}
        for k, cl in enumerate(res["clusters"]):
            done[k] = self.split(cl["bodies"], [w for w in later if self._crosses(cl["bodies"], w)], bed_cuts)
        live = [s for s in cut.sites if not s["skip"]]
        for s, seam in zip(live, self.seams[first:first + len(live)]):
            seam["among"] = [done[res["home"][i]]["parts"] for i in s["pair"]]
        steps: List[Dict[str, Any]] = []
        mounted: List[int] = []
        for mv in res["order"]:
            sub = done[mv["cluster"]]
            steps += sub["steps"]
            if mounted:
                steps.append({"moving": sorted(sub["parts"]), "fixed": sorted(mounted), "direction": (back @ mv["direction"]).tolist(),
                              "twist": None if mv["twist"] is None else {"axis": (back @ np.asarray(mv["twist"]["axis"])).tolist(), "axis_point_mm": (back @ np.asarray(mv["twist"]["axis_point_mm"])).tolist(),
                                                                          "angle_deg": mv["twist"]["angle_deg"]},
                              **({"motion": sp.in_world(mv["motion"], back)} if mv.get("motion") else {})})
            mounted += sub["parts"]
        return {"parts": mounted, "steps": steps}

    @staticmethod
    def _crosses(bodies: List[Dict[str, Any]], w: Tuple[int, float, float]) -> bool:
        lo, hi = min(sc.box(b["man"])[w[0]] for b in bodies), max(sc.box(b["man"])[w[0] + 3] for b in bodies)
        if len(w) > 3:                                                   # a planned cut belongs to the piece that holds its places
            return any(branch_cuts._holds(b["man"], np.asarray(p["point"])) for p in w[3] for b in bodies)
        edge = 1.0 if w[1] == w[2] else 6.0                              # a plane asked for by the user may run close to the end
        return lo + edge < 0.5 * (w[1] + w[2]) < hi - edge

    def _cut(self, bodies: List[Dict[str, Any]], place: Dict[str, Any], world: np.ndarray, draft: bool = False) -> Dict[str, Any]:
        """One cut with joints at every site; {"ok": False, ...} says why it cannot be made here. A draft leaves the grown seams flat: `_settle` can go on from it."""
        cut = _Cut([b["man"] for b in bodies], place["axis"], place["at"], self.g, self.nozzle)
        origins = [b["origin"] for b in bodies]
        if not cut.sites:
            return {"ok": False, "grows": False, "badness": 99, "pl": "Cięcie nie trafia w materiał.", "en": "The cut misses the material."}
        # 1. plain cut first: what falls apart, which sites join which pieces
        state = None
        for _round in range(4):
            state = self._pieces(cut, origins)
            crumbs = [p for p in state["pieces"] if p["volume"] < SLIVER_MM3]
            moved = False
            for c in crumbs:                                             # a crumb cut off by grazing: lead the seam around it
                for k in c["sites"]:
                    s = cut.sites[k]
                    if s["skip"] == 0.0:
                        b = sc.box(c["man"])
                        s["skip"] = (b[2] - cut.at - 1.0) if c["side"] == 0 else (b[5] - cut.at + 1.0)
                        s["skip"] = float(np.clip(s["skip"], -14.0, 14.0))
                        moved = True
            if not moved:
                break
        assert state is not None
        if crumbs:
            return {"ok": False, "grows": False, "badness": 50 + len(crumbs), "code": "crumbs", "pl": "Każde cięcie w tym miejscu odłupuje drobne okruchy. Zmień liczbę modułów, płaszczyznę cięcia albo skalę.", "en": "Every cut at this place chips off small crumbs. Change the number of modules, the plane of the cut or the scale."}
        live = [s for s in cut.sites if not s["skip"]]
        if not live or not state["pieces"] or len({p["side"] for p in state["pieces"]}) < 2:
            return {"ok": False, "grows": False, "badness": 60, "code": "not_divided", "pl": "Cięcie nie rozdziela bryły.", "en": "The cut does not divide the body."}
        # 2. sites: load, how many of them join the same pair of pieces
        pairs: Dict[Tuple[int, int], List[int]] = {}
        thin_ones = sum(1 for s in live if s["inscribed"] < 5.4)
        for k, s in enumerate(cut.sites):
            if s["skip"]:
                continue
            if s.get("pair") is None:
                return {"ok": False, "grows": False, "badness": 40, "code": "unclear_site", "pl": "Przekrój w tym miejscu jest zbyt poszarpany. Zmień liczbę modułów, płaszczyznę cięcia albo skalę.", "en": "The section is too ragged at this place. Change the number of modules, the plane of the cut or the scale."}
            pairs.setdefault(s["pair"], []).append(k)
            self._load_site(cut, k, s)
            own = [p for p in place.get("planned", ()) if p["joint"] != "auto" and float(np.linalg.norm(cut.rot @ p["point"] - cut.centre3(s))) < 0.5 * s["long"] + 2.0]
            s["own_joint"] = own[0]["joint"] if own else None
            s["tried"], s["among_small"], s["spot"], s["grown"], s["swell"] = [], thin_ones >= 3, None, None, None
            s["room"] = self._room(cut, state["pieces"], s)
        # 3. places that go together in one move, choice of joints
        packs = self._packs(cut, state, live)
        cut.set_wave(live)
        given = dict(self.used)
        for s in live:
            s["single"], s["group"] = len(pairs[s["pair"]]) == 1, pairs[s["pair"]]
            s["full"] = self._queue(s, given)
            if not s["alone"] and any(q in sp.GROWN for q in s["full"]):      # one move for all of them: the older locks bring a way in of their own
                s["full"] = [q for q in s["full"] if JOINTS[q]["family"] != "key"] or s["full"]
            if any(float(np.linalg.norm(cut.rot @ p - cut.centre3(s))) < 25.0 for p in self.glue_at):
                s["full"] = [q for q in s["full"] if q not in sp.GROWN] or ["bio_wave_2d", "flat"]
                s["no_wedge"] = {q: two("z płatkami w tym miejscu sąsiednie części zahaczałyby przy składaniu", "with petals in this place the neighbouring parts would catch during assembly") for q in sp.wc.CLICKS}
            s["queue"] = self._start(s)
            first = next((q for q in s["queue"] if joint_fits(q, s, s["single"], self.nozzle) is None), None)
            if first:
                given[first] = given.get(first, 0) + 1
        return self._settle({"cut": cut, "origins": origins, "state": state, "live": live, "pairs": pairs, "packs": packs, "place": place, "twins": self._twins(live)}, draft)

    def _room(self, cut: _Cut, pieces: Sequence[Dict[str, Any]], s: Dict[str, Any]) -> Tuple[float, float]:
        """How far a seam may reach below and above the cut before the part it belongs to grows taller than the bed and needs one more cut. Only for parts
        that will be cut again anyway: one that fits as it is may also lie down, and that is looked at on the real part."""
        room = [math.inf, math.inf]
        for i, side in zip(s["pair"], (1, 0)):                            # petals of the lower part reach up, those of the upper one down
            tall = float(pieces[i]["box"][5] - pieces[i]["box"][2])
            if "whole" not in pieces[i]:                                  # does the part fit as it is: asked once, not at every place
                pieces[i]["whole"] = tall > self.usable[cut.axis] + 6.0 or self.fits(_apply(pieces[i]["man"], cut.rot.T))
            if not pieces[i]["whole"]:      # the last few millimetres of the bed are kept as a reserve
                room[side] = max(0.0, self.usable[cut.axis] - tall)
        return room[0], room[1]

    def _load_site(self, cut: _Cut, k: int, s: Dict[str, Any]) -> None:
        pts = cut.raster.inside(k, max(0.6, s["inscribed"] / 8.0))
        pts3 = np.column_stack([pts, np.full(len(pts), cut.at)]) @ cut.rot
        normal = cut.rot.T @ s["normal"]
        s["load"], s["traction_mpa"] = _site_load(self.field, pts3, normal)
        cells = sp.cells_across(self.field, normal, s["inscribed"])
        s["load_sure"], s["too_coarse"] = cells is None or cells >= 2.0, cells is not None and cells < 4.0
        s["forces"] = sp.forces(self.field, pts3, normal, s["inscribed"], cut.rot[0], cut.rot[1])
        s["perimeter"] = max(_perimeter(mf.CrossSection([s["outer"]])), 1e-6)
        s["pull_line"] = sp.pull_line(self.field, pts3, normal, cut.rot.T @ np.array([*s["along"], 0.0]), cut.rot.T @ cut.centre3(s), s["long"]) if s["long"] > 60.0 else None

    @staticmethod
    def _roots(pieces: Sequence[Dict[str, Any]]) -> List[int]:
        """Pieces of different original bodies that lie in one another travel together: number of the group of every piece."""
        group = list(range(len(pieces)))

        def root(i: int) -> int:
            while group[i] != i:
                i = group[i]
            return i

        for i in range(len(pieces)):
            for j in range(i + 1, len(pieces)):
                p, q = pieces[i], pieces[j]
                if p["side"] == q["side"] and p["origin"] != q["origin"] and sc.boxes_meet(p["box"], q["box"]):
                    group[root(j)] = root(i)
        return [root(i) for i in range(len(pieces))]

    def _packs(self, cut: _Cut, state: Dict[str, Any], live: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Which places close in the same move, in the order in which the pieces will be put on; every such pack has the ways in it may use, best first."""
        pieces = state["pieces"]
        root = self._roots(pieces)
        order = sorted(set(root), key=lambda r: -sum(p["volume"] for p, q in zip(pieces, root) if q == r))
        mounted, waiting, packs, seen = {order[0]}, order[1:], [], set()
        while waiting:
            got = None
            for w in waiting:
                touching = [k for k, s in enumerate(cut.sites) if not s["skip"] and k not in seen and {root[s["pair"][0]], root[s["pair"][1]]} <= mounted | {w} and w in (root[s["pair"][0]], root[s["pair"][1]])]
                if touching:
                    got = (w, touching)
                    break
            if got is None:
                got = (waiting[0], [])
            mounted.add(got[0])
            waiting.remove(got[0])
            seen |= set(got[1])
            if got[1]:
                packs.append({"sites": [cut.sites[k] for k in got[1]], "index": got[1]})
        rest = [k for k, s in enumerate(cut.sites) if not s["skip"] and k not in seen]
        packs += [{"sites": [cut.sites[k]], "index": [k]} for k in rest]
        reach = float(np.linalg.norm(cut.hi[:2] - cut.lo[:2]))
        for p in packs:
            for s in p["sites"]:
                s["bundle"], s["pack"], s["alone"] = p["index"], p, len(p["index"]) == 1
            others = [x for x in live if all(x is not s for s in p["sites"])]
            turn = sp.common_turn(p["sites"]) if self.mode == "auto" or "grown_bud" in self.styles else None      # the legs of a stand: one large bud
            p["ways"] = [{"kind": "own"}] if len(p["index"]) == 1 else sp.ways(p["sites"], others, reach, lambda s, way: self._has_place(cut, s, way)) if self.mode != "manual" or "grown_suture" in self.styles else [{"kind": "up"}]
            if turn:
                p["ways"].insert(0, turn)
            if len(p["index"]) > 1 and (self.mode == "auto" or "grown_calyx" in self.styles) and all(self._can_hide(s) for s in p["sites"]):
                p["ways"] = [{"kind": "up"}]                                # hidden petals go straight in: turned round a common axis they would lean out through the skin, a suture would show
        return packs

    def _can_hide(self, s: Dict[str, Any]) -> bool:
        return bool(s.get("wants_hidden", self.hidden)) and sp.grown_fits("grown_calyx", s, False) is None and sp.hide_fits("grown_calyx", s, self.nozzle) is None

    @staticmethod
    def _start(s: Dict[str, Any]) -> List[str]:
        """What a place tries first with the present way in of its pack."""
        return ["grown_bud"] if s["pack"]["ways"][0]["kind"] == "screw" else list(s["full"])

    def _has_place(self, cut: _Cut, s: Dict[str, Any], way: Dict[str, Any]) -> bool:
        try:
            sp.set_seam(cut.bodies[s["body"]], s, cut.centre3(s), "grown_suture", way, self.locks, cut.rot)
            return True
        except sp.NoPlace:
            return False

    @staticmethod
    def _twins(live: Sequence[Dict[str, Any]]) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
        """Pairs of places of one cut with the same section, like the left and the right leg: they should look the same."""
        out: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        live = [s for s in live if s["alone"]]
        if len(live) > 40:
            return out
        for i, a in enumerate(live):
            for b in live[i + 1:]:
                if a["kind"] == b["kind"] and a["alone"] == b["alone"] and all(abs(a[k] - b[k]) < 0.10 * max(a[k], b[k]) for k in ("long", "short", "area")):
                    out.append((a, b))
        return out

    def _next_way(self, cut: _Cut, pack: Dict[str, Any], built: bool = False) -> None:
        """Another common way in for the whole pack; every place chooses its joint anew."""
        old = pack["ways"].pop(0)
        if built and old["kind"] == "side" and len(pack["ways"]) > 1:                               # real seams from the side have failed once: straight up now, every other side would cost as much again
            pack["ways"] = pack["ways"][-1:]
        cut.set_wave(pack["sites"])
        for s in pack["sites"]:
            s.update({"queue": self._start(s), "tried": [], "chosen": False, "spot": None, "grown": None, "swell": None, "variants": None, "lock": None, "relief": None, "spread": None})
            cut._set_plane(s, s["own_grad"])

    def _other_wave(self, cut: _Cut, live: Sequence[Dict[str, Any]]) -> bool:
        """The same wave shifted or lower, for the whole cut at once, so that it still runs on from place to place. False when all of them were tried."""
        waves = [s for s in live if s["style"] == "bio_wave_2d"]
        if cut.wave_try + 1 >= len(WAVES) or any(s["slide"] is not None for s in waves):
            return False
        cut.wave_try += 1
        for s in waves:
            cut.set_wave([s], s["wave"]["along"])
            s["relief"] = _relief("bio_wave_2d", s, self.nozzle)
        return True

    def _settle(self, ctx: Dict[str, Any], draft: bool) -> Dict[str, Any]:
        """Choose, build, check; a joint that fails goes to the next choice."""
        cut, live, place = ctx["cut"], ctx["live"], ctx["place"]
        base = ctx.setdefault("base", list(cut.bodies))
        for _round in range(40):
            for s in live:
                self._take(s, cut)
            again = False
            for p in ctx["packs"]:
                way, held = p["ways"][0]["kind"], "grown_suture" if p["ways"][0]["kind"] == "side" else "grown_bud"
                if len(p["ways"]) > 1 and way in ("side", "screw") and (any(s["style"] is None for s in p["sites"]) or not any(s["style"] == held for s in p["sites"])):
                    self._next_way(cut, p, built=not draft)
                    again = True
            if again:
                continue
            if self.mode == "auto":
                ahead: List[Dict[str, Any]] = []
                for a, b in ctx["twins"]:
                    if a["style"] is not None and a["style"] == b["style"] and a["quiet"] != b["quiet"]:      # both legs hidden or both visible
                        q = a if a["quiet"] else b
                        self._show(q, q["style"])
                        q.update({"chosen": False, "spot": None, "grown": None, "swell": None})
                        again = True
                        continue
                    if a["style"] is None or b["style"] is None or a["style"] == b["style"] or a["style"] not in b["full"] or b["style"] not in a["full"] or a["full"] != b["full"]:
                        continue                                          # other forces, other joints: then they may differ
                    lead = a if a["full"].index(a["style"]) < a["full"].index(b["style"]) else b
                    if lead["style"] in sp.GROWN and all(lead is not q for q in ahead):
                        ahead.append(lead)
                for s in ahead:
                    self._drop(s, two("bliźniacze miejsce po drugiej stronie go nie zmieści, a obie strony mają wyglądać tak samo", "its twin on the other side has no room for it, and both sides should look the same"))
                    again = True
                if again:
                    continue
            missing = [s for s in live if s["style"] is None]
            if missing:
                return {**self._refuse(cut, live, place), "grows": False}
            for ks in ctx["pairs"].values():
                group = [cut.sites[k] for k in ks]
                if len(ks) > 1 and any(s["style"] == "locking_suture" or s["slide"] is not None for s in group):
                    self._align(cut, group)
            fresh = [s for s in live if s["spot"] and s["grown"] is None] if not draft else []
            if not draft and (self.swell or any(s["click"] for s in live) or any(a is not b for a, b in zip(cut.bodies, base))):      # every round: a joint that gave way takes its swelling with it, the last one too
                for s in fresh:
                    if not self.swell and not s["click"]:
                        continue
                    try:
                        s["swell"] = self._clear(sp.swell(base[s["body"]], s["spot"]), cut, ctx, base)
                    except (sp.NoPlace, sp.gs.CannotGrow):
                        s["swell"] = None                                  # `grow` below meets the same trouble and says so
                for k, b in enumerate(base):
                    more = [s["swell"] for s in live if s["swell"] is not None and s["body"] == k]
                    cut.bodies[k] = mf.Manifold.batch_boolean([b, *more], mf.OpType.Add) if more else b
            if fresh:
                for s in fresh:
                    try:
                        plane = np.column_stack([s["outer"], [cut.at + float(s["grad"] @ (p - s["centre"])) for p in s["outer"]]])
                        s["grown"] = sp.grow(cut.bodies[s["body"]], s, plane, s["spot"], self.gap(s["style"], s))
                        s["grown"]["added_mm3"] = float((s["swell"] - base[s["body"]]).volume()) if s["swell"] is not None else 0.0
                    except sp.Longer as exc:
                        need = s.setdefault("need", {})
                        if s["style"] in need:
                            if not self._smaller(s):
                                self._drop(s, exc.why)
                        else:                                            # its real length is known now: look for a longer simple stretch of the branch
                            need[s["style"]] = s["spot"]["half"]
                            s.update({"chosen": False, "spot": None, "grown": None, "swell": None})
                        again = True
                    except (sp.NoPlace, sp.gs.CannotGrow, RuntimeError) as exc:
                        if s["click"]:
                            self.no_wedge(s, exc.why if isinstance(exc, sp.NoPlace) else two("w tym miejscu przekrój jest zbyt nieregularny", "the section is too irregular here"))
                            again = True
                            continue
                        self._drop(s, exc.why if isinstance(exc, sp.NoPlace) else two("w tym miejscu przekrój jest zbyt nieregularny", "the section is too irregular here"))
                        again = True
                if again:
                    continue
                sp._give_back()
            built = self._build(cut, ctx["origins"], ctx["state"], live, draft)
            if built["ok"]:
                thin = [] if draft else self._thin(cut, live, built)      # walls are measured on the real seams only
                shown = [s for s in thin if s["spot"] and s["spot"].get("quiet")]
                for s in shown:                                          # measured on the real part: the same joint, now with its petals outside
                    s.setdefault("no_quiet", {})[s["style"]] = two("ścianki schowanych płatków wyszłyby tu za cienkie", "the walls of hidden petals would come out too thin here")
                    s.update({"chosen": False, "spot": None, "grown": None, "swell": None})
                if shown:
                    continue
                clicks = [s for s in thin if s["click"]]
                for s in clicks:
                    self.no_wedge(s, two("brzegi działek wyszłyby tu za cienkie", "the edges of the sepals would come out too thin here"))
                if clicks:
                    continue
                turned = [p for p in ctx["packs"] if len(p["ways"]) > 1 and p["ways"][0]["kind"] == "screw" and any(s is q for s in thin for q in p["sites"])]
                for p in turned:
                    self._next_way(cut, p, built=True)
                if turned:
                    continue
                if any([self._smaller(s) for s in thin]):                # small lobes first: that is still the same joint
                    continue
                worse = [s for s in thin if len(s["queue"]) > 1 and s["queue"][0] != "flat"] if self.mode != "manual" or self.allow_substitute else []
                if not worse:
                    plain = sum(1 for s in live if self.mode == "auto" and s["full"][0] in sp.GROWN and s["style"] not in sp.GROWN)
                    forks = sum(1 for s in live if self._near_fork(s))
                    return {**built, "place": place, "cut": cut, "ctx": ctx, "grows": any(s["spot"] for s in live), "thin": len(thin), "badness": len(thin) + 3 * self._locked_inside(built) + MODE_HINT * plain / len(live), "fork": FORK_HINT * forks / len(live), "turned": any(s["style"] in ("grown_bud", "grown_liana") for s in live),
                            "swollen": [s["swell"] - base[s["body"]] for s in live if s["swell"] is not None]}
                waves = [s for s in worse if s["style"] == "bio_wave_2d"]
                if waves and self._other_wave(cut, live):
                    worse = [s for s in worse if all(s is not q for q in waves)]
                for s in worse:
                    self._drop(s, two("brzegi szwu wyszłyby za cienkie", "the edges of the seam would come out too thin"))
                continue
            blame = [cut.sites[k] for k in built.get("sites", [])]
            grown = [s for s in blame if s["style"] in sp.GROWN]
            if grown:
                turned = [p for p in ctx["packs"] if len(p["ways"]) > 1 and built.get("code") == "blocked" and any(s is q for s in grown for q in p["sites"])]
                for p in turned:
                    self._next_way(cut, p, built=not draft)
                for s in grown if not turned else ():
                    if built.get("code") == "too_big" and s["spot"]["off"] * built.get("taller", 1.0) > 0.0:      # closer to the cut the part may still fit
                        s.update({"stay": abs(s["spot"]["off"]) - 0.1, "chosen": False, "spot": None, "grown": None, "swell": None})
                    elif s["click"]:
                        self.no_wedge(s, two(built["why"]["pl"], built["why"]["en"]))
                    elif not self._smaller(s):
                        self._drop(s, two(built["why"]["pl"], built["why"]["en"]))
                continue
            if built.get("code") in ("ragged", "material_lost") and any(s["style"] == "bio_wave_2d" for s in blame) and self._other_wave(cut, live):
                continue
            blame = [s for s in blame if JOINTS[s["style"]]["family"] == "key" or s["style"] not in ("flat", "bio_wave_2d")] or [s for s in blame if s["style"] != "flat"]
            if not blame:
                return {"ok": False, "grows": False, "badness": 30, "code": built.get("code", "blocked"), "pl": built["pl"], "en": built["en"]}
            shared = next((s for s in blame if s["slide"] is not None), None)
            if shared is not None:                                       # several places at once: another common direction, else no locks here
                group = [cut.sites[k] for k in shared["group"]]
                shared["ways"].pop(0)
                if not shared["ways"]:
                    for s in [q for q in group if JOINTS[q["style"]]["family"] == "key"]:
                        self._drop(s, two(built["why"]["pl"], built["why"]["en"]))
                continue
            for s in blame:
                self._drop(s, two(built["why"]["pl"], built["why"]["en"]))
        return {"ok": False, "grows": False, "badness": 35, "code": "blocked", "pl": "W tym miejscu żadne łączenie nie przechodzi kontroli. Spróbuj trybu Auto, innej liczby modułów albo skali.", "en": "No joint passes the check at this place. Try Auto, another number of modules or another scale."}

    def _clear(self, more: Optional[mf.Manifold], cut: _Cut, ctx: Dict[str, Any], base: Sequence[mf.Manifold]) -> Optional[mf.Manifold]:
        """Sepals at the end of a wall that an earlier cut has parted stop there: beyond it lies another part."""
        if more is None or self.model is None or not self.cuts:
            return more
        if "others" not in ctx:
            rest = _apply(self.model, cut.rot) - mf.Manifold.batch_boolean(list(base), mf.OpType.Add)
            keep = [p for p in rest.decompose() if float(p.volume()) > 200.0]
            ctx["others"] = mf.Manifold.batch_boolean(keep, mf.OpType.Add) if keep else None
        if ctx["others"] is None:
            return more
        bb = sc.box(more)
        near = ctx["others"] ^ mf.Manifold.cube((bb[3:] - bb[:3] + 2.0).tolist()).translate((bb[:3] - 1.0).tolist())
        wide = mf.Manifold.batch_boolean([near.translate(v) for v in ((0.0, 0.0, 0.0), *(tuple(0.5 * sign * (k == a) for k in range(3)) for a in range(3) for sign in (1.0, -1.0)))], mf.OpType.Add)      # with room to slide past
        left = [p for p in (more - wide).decompose() if float(p.volume()) > 1.0]
        return max(left, key=lambda p: float(p.volume())) if left else None

    def _near_fork(self, s: Dict[str, Any]) -> bool:
        """A branch thick and round enough to be turned in, that got another joint only because this very place has no room for it."""
        wanted = [q for q, _why in s["tried"] if q in ("grown_bud", "grown_liana")]
        return s["alone"] and s["style"] not in ("grown_bud", "grown_liana") and any(joint_fits(q, s, s["single"], self.nozzle) is None for q in wanted)

    def _thin(self, cut: _Cut, live: List[Dict[str, Any]], built: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Glued seams with edges thinner than two passes of the nozzle where the body itself is thicker."""
        cache: Dict[int, Any] = {}
        out = []
        for s in live:
            s["thin_edge"] = None
            if s.get("lock"):
                continue
            ends = [built["pieces"][i]["man"] for i in s["pair"]]
            c = s["centre"]
            r = 0.5 * float(np.hypot(s["long"], s["short"])) + 9.0
            region = mf.Manifold.cube([2.0 * r, 2.0 * r, 2.0 * 24.0], True).translate([float(c[0]), float(c[1]), cut.at])
            if s["grown"]:
                bb = sc.box(s["grown"]["not_low"])
                bb = bb + np.array([0.0, 0.0, -8.0, 0.0, 0.0, 8.0])        # further than walls are measured, else the end of this very box would pass for a thin wall
                region = mf.Manifold.cube((bb[3:] - bb[:3]).tolist()).translate(bb[:3].tolist())
            ends = [e ^ region for e in ends]
            if any(e.is_empty() for e in ends):
                continue
            tm = [sc.to_trimesh(e) for e in ends]
            touch = sc.contact(*tm, ends[1], count=3500)
            if touch is None:
                continue
            whole = cache.setdefault(s["body"], cut.bodies[s["body"]])
            walls = [sc.wall_near(e, t, touch["points"], whole, radius=7.0, count=600) for e, t in zip(ends, tm)]
            least = 0.95 if not (s["spot"] and s["spot"].get("quiet")) else max(0.95, 2.6 * self.nozzle)
            if any(w and w["p1_mm"] < least and w["p1_mm"] < 0.75 * w["before_p1_mm"] for w in walls) or any(sc.new_thin_spots(e, t, touch["points"], whole) > 2 for e, t in zip(ends, tm)):
                out.append(s)
                least_wall = min((w for w in walls if w), key=lambda w: w["p1_mm"], default=None)      # remembered: when nothing better may be put here, the user has to hear of it
                s["thin_edge"] = {"wall_mm": None if least_wall is None else round(float(least_wall["p1_mm"]), 2)}
        return out

    def _locked_inside(self, built: Dict[str, Any]) -> int:
        """Separate bodies of the model that would stay shut inside a finished part."""
        n = 0
        for c in built["clusters"]:
            if len(c["bodies"]) > 1 and all(self.fits(b["man"]) for b in c["bodies"]):
                n += len(sc.find_plan([b["man"] for b in c["bodies"]])[1])
        return n

    def _align(self, cut: _Cut, group: List[Dict[str, Any]]) -> None:
        """Parts that meet in several places slide in one common direction: locks and wave crests of all those seams follow it."""
        locks = [s for s in group if s["style"] == "locking_suture"]
        ways = next((s["ways"] for s in locks if s.get("ways")), None)
        if locks and ways is None:
            others = [x for x in cut.sites if all(x is not s for s in group)]
            seen: List[np.ndarray] = []
            for s in locks:
                for d in _slides(cut, s, "locking_suture", others)[:3]:
                    if all(float(d @ q) < 0.95 for q in seen):
                        seen.append(d)
            ways = seen[:4]
        fixed = ("osteomorphic_tia", "cranial_suture", "scarf_wave")          # these seams do not slide sideways
        if ways and any(s["queue"][0] in fixed for s in group) and not (self.mode == "auto" or self.allow_substitute or "bio_wave_2d" in self.styles):
            ways = []
        for s in group:
            d = ways[0] if locks and ways else None
            old, s["style"] = s["slide"], s["queue"][0]
            s["slide"], s["ways"] = d, ways
            if d is None:
                cut.set_wave([s])
                s.update({"crest": s["wave"]["along"] if s["style"] == "bio_wave_2d" else s["along"], "spread": None})
                cut._set_plane(s, s["own_grad"])
            else:
                across = np.array([d[1], -d[0]])
                cut.set_wave([s], across)
                ring = s["outer"] - s["centre"]
                s.update({"crest": across, "spread": (float(np.ptp(ring @ across)), float(np.ptp(ring @ d)))})
                cut._set_plane(s, s["own_grad"] - float(s["own_grad"] @ d) * d)
                if s["style"] in fixed:
                    s["style"] = "bio_wave_2d"
            if JOINTS[s["style"]]["family"] == "field" and (d is not None or old is not None):
                s["relief"] = _relief(s["style"], s, 0.4)
            s["variants"] = None

    # ---- which joint
    def _queue(self, s: Dict[str, Any], given: Dict[str, int]) -> List[str]:
        if s.get("own_joint"):                                           # picked by hand for this very place
            return [s["own_joint"]] + ([q for q in auto_order(s) if q != s["own_joint"] and JOINTS[q]["family"] == "field"] if self.allow_substitute else [])
        if self.mode == "auto":
            return auto_order(s)
        if self.mode == "manual":
            return [self.styles[0]] + ([q for q in auto_order(s) if q != self.styles[0] and JOINTS[q]["family"] == "field"] if self.allow_substitute else [])
        good = auto_order(s)                                             # mix: among the marked ones, the best suited; ties go to the least used
        ranked = sorted(self.styles, key=lambda q: (good.index(q) if q in good else 6) + 1.6 * given.get(q, 0) / max(1.0, 0.5 + sum(given.values()) / max(1, len(self.styles))))
        return ranked + ([q for q in ("bio_wave_2d", "flat") if q not in ranked] if self.allow_substitute else [])

    def _take(self, s: Dict[str, Any], cut: _Cut) -> None:
        if s.get("chosen"):
            return
        way = s["pack"]["ways"][0]
        while s["queue"]:
            style = s["queue"][0]
            field = JOINTS[style]["family"] == "field"
            bad = joint_fits(style, s, s["single"], self.nozzle) if way["kind"] != "screw" else sp.grown_fits(style, s, True)
            if bad is None and way["kind"] == "side" and style in sp.GROWN:
                bad = sp.side_fits(s, way["direction"]) if style == "grown_suture" else two("te części wchodzą jednym ruchem z boku", "these parts go in with one move from the side")
            if bad is None and way["kind"] == "side" and style in ("osteomorphic_tia", "cranial_suture", "scarf_wave"):
                bad = two("ten szew nie przesunie się w bok razem z pozostałymi", "this seam cannot slide sideways together with the others")
            if bad is None and way["kind"] == "up" and style == "grown_suture":
                bad = two("te części łączą się w kilku miejscach i nie ma wspólnego kierunku z boku", "these parts meet in several places and there is no common way in from the side")
            if bad is not None and style in s.get("no_wedge", {}):       # the wedge was tried here and gave way: that is the reason a person should read
                bad = s["no_wedge"][style]
            spot = None
            self.look(s, style, way["kind"] == "screw")
            if bad is None and style in sp.GROWN:
                for _look in range(3):
                    try:
                        spot = sp.set_seam(cut.bodies[s["body"]], s, cut.centre3(s), style, way, self.locks, cut.rot)
                        break
                    except sp.NoPlace as exc:
                        bad = exc.why
                    if s["click"]:                                       # sepals need a longer straight stretch: the older calyx may still have room
                        self.no_wedge(s, bad)
                        self.look(s, style, way["kind"] == "screw")
                        if joint_fits(style, s, s["single"], self.nozzle) is not None:      # the older calyx does not go into every section the wedge goes into; the reason is the one of the wedge
                            break
                        bad = None
                        continue
                    if not s["quiet"]:
                        break
                    self._show(s, style)                                 # hidden petals are a little longer: visible ones may still have room
                    bad = None
            if bad is None:
                s.update({"style": style, "chosen": True, "spot": spot, "grown": None, "swell": None, "variants": None, "lock": None, "relief": None, "slide": None})
                if way["kind"] == "side":                                # everything in this pack has to let the others slide past
                    d = way["direction"][:2]
                    across, ring = np.array([d[1], -d[0]]), s["outer"] - s["centre"]
                    cut.set_wave([s], across)
                    s.update({"crest": across, "spread": (float(np.ptp(ring @ across)), float(np.ptp(ring @ d)))})
                    cut._set_plane(s, s["own_grad"] - float(s["own_grad"] @ d) * d)
                else:
                    s["crest"] = s["wave"]["along"] if style == "bio_wave_2d" else s["along"]
                s["relief"] = _relief(style, s, self.nozzle) if field else None
                if field and s["relief"] is None and style != "flat":
                    self._drop(s, two("przekrój jest za mały na ten kształt", "the section is too small for this shape"))
                    continue
                return
            s["tried"].append((style, bad))
            s["queue"].pop(0)
        s["style"] = None

    def _show(self, s: Dict[str, Any], style: str) -> None:
        s.setdefault("no_quiet", {})[style] = two("schowane płatki nie mieszczą się w tym miejscu", "hidden petals have no room in this place")
        self.look(s, style)

    @staticmethod
    def no_wedge(s: Dict[str, Any], reason: Dict[str, str]) -> None:
        """This place gets the calyx for glue after all."""
        style = s["style"] if s.get("chosen") and s["style"] in sp.wc.CLICKS else s["queue"][0] if s.get("queue") else s["style"]
        s.setdefault("no_wedge", {})[style] = reason
        s.get("need", {}).pop(style, None)
        s.update({"known": {}, "chosen": False, "spot": None, "grown": None, "swell": None})

    @staticmethod
    def _smaller(s: Dict[str, Any]) -> bool:
        """The same suture with a row of small lobes, once, before the joint gives way to another."""
        if s["style"] != "grown_suture" or s.get("even") or not (s.get("spot") or {}).get("uneven"):
            return False
        s.get("need", {}).pop("grown_suture", None)
        s.update({"even": True, "known": {}, "chosen": False, "spot": None, "grown": None, "swell": None})
        return True

    @staticmethod
    def _drop(s: Dict[str, Any], reason: Dict[str, str]) -> None:
        s["tried"].append((s["queue"].pop(0), reason))
        s.update({"chosen": False, "variants": None, "lock": None, "relief": None, "spot": None, "grown": None, "swell": None})

    def _refuse(self, cut: _Cut, live: List[Dict[str, Any]], place: Dict[str, Any]) -> Dict[str, Any]:
        bad = [s for s in live if s["style"] is None]
        style, reason = bad[0]["tried"][-1] if self.mode == "manual" else bad[0]["tried"][0]
        name = JOINTS[self.styles[0]]
        head_pl = f"„{name['pl'][0].upper() + name['pl'][1:]}” nie pasuje" if self.mode == "manual" else "Żadne z zaznaczonych łączeń nie pasuje"
        head_en = f"“{name['en'][0].upper() + name['en'][1:]}” does not suit" if self.mode == "manual" else "None of the marked joints suits"
        ruled = {q for q, _r in bad[0]["tried"]}
        prop = next((q for q in auto_order(bad[0]) if q not in ruled and joint_fits(q, bad[0], bad[0]["single"], self.nozzle) is None and JOINTS[q]["family"] == "field"), "flat")
        share = 100.0 * len(bad) / len(live)
        pl = (f"{head_pl} w {len(bad)} z {len(live)} miejsc tego cięcia: {reason['pl']}. Proponuję tryb Auto albo w tych miejscach „{JOINTS[prop]['pl']}” z klejem.")
        en = (f"{head_en} {len(bad)} of {len(live)} places of this cut: {reason['en']}. Use Auto, or a “{JOINTS[prop]['en']}” with glue in those places.")
        if style == "condyle_tendon":
            pl = f"{head_pl}: {reason['pl']}. Wybierz „Jeden styl na całą bryłę” albo Auto."
            en = f"{head_en} here: {reason['en']}. Choose “One style for the whole body” or Auto."
        return {"ok": False, "badness": 10 + share / 10.0, "code": "joint_does_not_fit", "pl": pl, "en": en,
                "suggest": {"split_mode": "auto", "or": {"allow_substitute": True, "style": prop}}}

    # ---- pieces and joints of one cut
    def _pieces(self, cut: _Cut, origins: List[int], grown: bool = False) -> Dict[str, Any]:
        low, high = cut.halves(grown)
        pieces = [{**p, "side": side} for side, half in enumerate((low, high)) for p in _islands(half, origins)]
        for p in pieces:
            p["box"], p["sites"] = sc.box(p["man"]), []
        for k, s in enumerate(cut.sites):
            if s["skip"]:
                s["pair"] = None
                continue
            r = min(0.4, 0.15 * s["inscribed"])
            ends: List[Optional[int]] = [None, None]
            if grown and s.get("grown"):
                for side, pt in enumerate((s["grown"]["below"], s["grown"]["above"])):
                    ends[side] = next((i for i, p in enumerate(pieces) if p["side"] == side and p["origin"] == origins[s["body"]] and _holds_point(p["man"], p["box"], pt, r)), None)
                s["pair"] = tuple(ends) if None not in ends else None
                for i in ends:
                    if i is not None:
                        pieces[i]["sites"].append(k)
                continue
            for q in [s["probe"], *(p for p, _d in s["spots"]), *cut.raster.inside(k, max(2.0, s["long"] / 6.0))[:40]]:      # a leaning seam may meet a bubble where the flat section was solid
                h, ends = cut.at + cut.height_at(s, q), []
                for side in (0, 1):
                    pt = np.array([*q, h + (1 if side else -1) * (0.5 * self.g + 0.15 + 1.2 * r)])
                    ends.append(next((i for i, p in enumerate(pieces) if p["side"] == side and p["origin"] == origins[s["body"]] and _holds_point(p["man"], p["box"], pt, r)), None))
                if None not in ends:
                    s["probe"] = q
                    break
            s["pair"] = tuple(ends) if None not in ends else None
            for i in ends:
                if i is not None:
                    pieces[i]["sites"].append(k)
        # Specks below 1 mm³ that belong to no site (mesh dust, a hair of material) are left out and booked in `gone`.
        keep = [i for i, p in enumerate(pieces) if p["volume"] >= 1.0 or p["sites"]]
        gone = sum(float(b.volume()) for b in cut.bodies) - sum(pieces[i]["volume"] for i in keep)
        if len(keep) < len(pieces):
            new = {old: k for k, old in enumerate(keep)}
            for s in cut.sites:
                if s["pair"] is not None:
                    s["pair"] = (new[s["pair"][0]], new[s["pair"][1]])
            pieces = [pieces[i] for i in keep]
        return {"pieces": pieces, "gone": gone}

    def _build(self, cut: _Cut, origins: List[int], plain: Dict[str, Any], live: List[Dict[str, Any]], draft: bool = False) -> Dict[str, Any]:
        """Relief and locks into the solids, then mounting. On failure names the sites to blame."""
        state = self._pieces(cut, origins, grown=not draft)
        pieces = state["pieces"]
        # The gap has a known size: anything well beyond it is material lost by accident, and such a cut is not used.
        allowed = 60.0 + 2.4 * max(self.g, 0.02) * sum(s["area"] for s in cut.sites) + sum(1.1 * s["grown"]["gap_mm3"] for s in live if s["grown"])
        if state["gone"] > allowed:
            return {"ok": False, "sites": [k for k, s in enumerate(cut.sites) if not s["skip"]], "code": "material_lost", "pl": "Cięcie gubi materiał.", "en": "The cut loses material.",
                    "why": two("cięcie gubiłoby materiał", "the cut would lose material")}
        if len(pieces) != len(plain["pieces"]) or any(s["pair"] is None for s in live):
            broken = [k for k, s in enumerate(cut.sites) if not s["skip"] and (s["pair"] is None or s["relief"] or s["grown"])]
            if any(cut.sites[k]["pair"] is None and cut.sites[k]["grown"] for k in broken):      # one seam that surely failed: no need to give up the others
                broken = [k for k in broken if cut.sites[k]["pair"] is None]
            return {"ok": False, "sites": broken, "code": "ragged", "pl": "Kształt szwu odłupuje kawałki.", "en": "The shape of the seam chips pieces off.",
                    "why": two("kształt szwu odłupywałby kawałki", "the shape of the seam would chip pieces off")}
        # clusters: pieces of different original bodies that lie in one another travel together
        roots = self._roots(pieces)
        root = roots.__getitem__
        if not draft:
            for k, s in enumerate(cut.sites):                            # petals reach further than a flat cut: the part must still fit the bed
                if not s.get("grown"):
                    continue
                for i, there in zip(s["pair"], (s["grown"]["below"], s["grown"]["above"])):
                    now = _apply(pieces[i]["man"], cut.rot.T)
                    if not self.fits(now):
                        was = next((p for p in plain["pieces"] if p["side"] == pieces[i]["side"] and k in p["sites"]), None)
                        before = None if was is None else _apply(was["man"], cut.rot.T)
                        if before is not None and (self.fits(before) or self.places == [] and self._estimate(now) > self._estimate(before)):      # petals that make a part taller than the bed would call for one more cut
                            sign = 1.0 if pieces[i]["side"] == 0 else -1.0      # petals of the lower part reach up, those of the upper one down
                            far = max((q for q in pieces[i]["sites"] if cut.sites[q].get("grown")), key=lambda q: sign * cut.sites[q]["spot"]["off"])      # the one that made it taller
                            return {"ok": False, "sites": [far if sign * cut.sites[far]["spot"]["off"] > 0.0 else k], "taller": sign, "code": "too_big", "pl": "Część przestałaby mieścić się na stole.", "en": "The part would no longer fit the bed.",
                                    "why": two("z tym szwem część przestałaby mieścić się na stole", "with this seam the part would no longer fit the bed")}
        for s in live:                                                   # locks one by one, each with its own trials
            if JOINTS[s["style"]]["family"] != "key":
                continue
            k = next(i for i, x in enumerate(cut.sites) if x is s)
            others = [x for x in cut.sites if x is not s]
            err = self._lock(cut, s, pieces, others, root)
            if err is not None:
                return {"ok": False, "sites": [k], "code": "lock", "pl": err["pl"], "en": err["en"], "why": err}
        ids = sorted({root(i) for i in range(len(pieces))}, key=lambda r: -sum(pieces[i]["volume"] for i in range(len(pieces)) if root(i) == r))
        clusters = [{"bodies": [pieces[i] for i in range(len(pieces)) if root(i) == r], "key": r} for r in ids]
        index = {c["key"]: k for k, c in enumerate(clusters)}
        order: List[Dict[str, Any]] = [{"cluster": 0, "direction": None, "twist": None}]
        mounted, waiting = [0], list(range(1, len(clusters)))
        patient = True
        while waiting:
            step = None
            hopeless: List[int] = []
            for w in waiting:
                touching = [s for s in live if {index[root(s["pair"][0])], index[root(s["pair"][1])]} & set(mounted) and w in (index[root(s["pair"][0])], index[root(s["pair"][1])])]
                loose = not touching
                if loose and patient and len(waiting) > 1 and any(s for s in live if w in (index[root(s["pair"][0])], index[root(s["pair"][1])])):
                    continue                                             # it will have a neighbour later
                side = clusters[w]["bodies"][0]["side"]
                fixed = [b["man"] for m in mounted for b in clusters[m]["bodies"]]
                moving = [b["man"] for b in clusters[w]["bodies"]]
                keyed, grown = [s for s in touching if s.get("lock")], [s for s in touching if s.get("grown") and not draft]
                trials: List[Tuple[Any, Any, Any]] = []
                if grown:
                    motion = sp.joint_motion([s["spot"] for s in grown], side == 1) if not keyed else None
                    trials = [(np.asarray(motion["direction"]), None, motion)] if motion else []
                elif keyed:
                    s = keyed[0]
                    carrier = index[root(s["pair"][1 if not s["lock"]["flip"] else 0])]
                    move = np.asarray(s["lock"]["move"]) * (1.0 if carrier == w else -1.0)
                    tw = s["lock"]["twist"]
                    if tw is not None and carrier != w:
                        tw = {**tw, "axis": (-np.asarray(tw["axis"])).tolist()}
                    trials = [(move, tw, None)]
                else:
                    up = 1.0 if side == 0 else -1.0
                    trials = [(up * np.array([0.0, 0.0, 1.0]), None, None)]
                    trials += [(up * s["normal"], None, None) for s in touching[:3] if np.any(s["grad"])]
                    if loose:
                        trials += [(v, None, None) for v in sc.AXES]
                for d, tw, motion in trials:                              # the field of a grown seam never falls along its way (`rises`); the finished parts are swept closely at the end
                    if sc.move_in(moving, fixed, d, tw, coarse=6.0 if draft else 1.5, motion=motion, fine=None)["ok"]:      # as densely as the final check: a small bump was once passed over
                        step = {"cluster": w, "direction": d, "twist": tw, "motion": motion}
                        break
                if step:
                    break
                hopeless += [k for k, s in enumerate(cut.sites) if any(s is t for t in touching)]
            if step is None and patient:                                 # an independent pair: set its first piece in place, the rest follows
                patient = False
                continue
            patient = True
            if step is None:
                return {"ok": False, "sites": hopeless or [k for k, s in enumerate(cut.sites) if not s["skip"]], "code": "blocked", "pl": "Tych części nie da się złożyć prostym ruchem. Spróbuj innej liczby modułów albo płaszczyzny cięcia.",
                        "en": "These parts cannot be put together with a straight move. Try another number of modules or another plane.", "why": two("części zahaczałyby o siebie przy składaniu", "the parts would catch on each other during assembly")}
            order.append(step)
            mounted.append(step["cluster"])
            waiting.remove(step["cluster"])
        back = cut.rot.T
        for c in clusters:
            c["bodies"] = [{"man": _apply(b["man"], back), "origin": b["origin"]} for b in c["bodies"]]
        return {"ok": True, "clusters": clusters, "order": order, "pieces": pieces, "home": {i: index[root(i)] for i in range(len(pieces))}, "gone": state["gone"] + sum(s["lock"]["void_mm3"] for s in live if s.get("lock"))}

    def _lock(self, cut: _Cut, s: Dict[str, Any], pieces: List[Dict[str, Any]], others: List[Dict[str, Any]], root: Callable[[int], int]) -> Optional[Dict[str, str]]:
        """Carve the lock of one site: tail from the material of the other side. Tries directions and which side carries it."""
        low, high = s["pair"]
        reason = two("w tym miejscu jest za mało materiału na zamek", "there is too little material for a lock at this place")
        if s["variants"] is None:
            s["variants"] = [(d, flip, {}) for d in ([s["slide"]] if s["slide"] is not None else _slides(cut, s, s["style"], others)[:4]) for flip in (False, True)]
            if s["style"] == "locking_suture":                           # smaller heads get by with less material
                s["variants"] += [(d, flip, {"scale": 0.66}) for d, flip, _more in s["variants"]]
        while s["variants"]:
            direction, flip, more = variant = s["variants"].pop(0)
            tail, sock = (high, low) if not flip else (low, high)
            b = pieces[sock]["box"]
            room = 0.42 * ((cut.at - b[2]) if sock == low else (b[5] - cut.at))
            try:
                lock = _LOCKS[s["style"]](cut, s, direction, flip, max(1.0, room), **more)
            except (ValueError, RuntimeError):
                continue
            body = cut.bodies[s["body"]]
            good = [(m, f) for m, f, guard in lock.pop("units") if il._missing_fraction(body, guard) <= 0.035]
            if not good:
                continue
            male, female = (mf.Manifold.batch_boolean([u[k] for u in good], mf.OpType.Add) for k in (0, 1))
            tail_new, sock_new = pieces[tail]["man"] + (male ^ body), pieces[sock]["man"] - female
            if len(sc.solids(sock_new, 1.0)) != 1 or len(sc.solids(tail_new, 1.0)) != 1:
                continue
            tail_new, sock_new = il._float32_clean(tail_new)[0], il._float32_clean(sock_new)[0]
            if float((tail_new ^ sock_new).volume()) > 0.2:
                continue
            fits = [self.fits(_apply(m, cut.rot.T)) for m in (pieces[tail]["man"], tail_new)]
            if fits[0] and not fits[1]:
                reason = two("z tym zamkiem część przestałaby mieścić się na stole", "with this lock the part would no longer fit the bed")
                continue
            if not sc.move_in([tail_new], [sock_new], lock["move"], lock["twist"], coarse=6.0)["ok"]:
                reason = two("zamka nie da się wsunąć, bo coś stoi na drodze", "the lock cannot be slid in, something is in the way")
                continue
            tm = [sc.to_trimesh(m) for m in (tail_new, sock_new)]
            touch = sc.contact(*tm, sock_new)
            if touch is not None:
                walls = [sc.wall_near(m, t, touch["points"], body, count=700) for m, t in zip((tail_new, sock_new), tm)]
                if any(w and w["p1_mm"] < 1.0 and w["p1_mm"] < 0.8 * w["before_p1_mm"] for w in walls):
                    reason = two("ścianka przy zamku wyszłaby cieńsza niż 1 mm", "the wall at the lock would be thinner than 1 mm")
                    continue
            void = float(pieces[tail]["man"].volume()) + float(pieces[sock]["man"].volume()) - float(tail_new.volume()) - float(sock_new.volume())
            box = sc.box(_apply(female ^ body, cut.rot.T))
            s["variants"].insert(0, variant)                             # the next round may have to build this one again
            pieces[tail].update({"man": tail_new, "box": sc.box(tail_new)})
            pieces[sock].update({"man": sock_new, "box": sc.box(sock_new)})
            s["lock"] = {**lock, "flip": flip, "void_mm3": void, "box": box, **({"heads": len(good)} if s["style"] == "locking_suture" else {})}
            return None
        return reason


def _part_at(parts: Sequence[mf.Manifold], ids: Sequence[int], point: np.ndarray, r: float) -> int:
    """Which of the parts `ids` lies at the point, or nearest to it."""
    if len(ids) == 1:
        return ids[0]
    for radius in (r, 1.5, 4.0, 9.0, 20.0, 45.0):
        ball = mf.Manifold.sphere(radius, 12).translate(np.asarray(point).tolist())
        bb = sc.box(ball)
        got = [(float((parts[i - 1] ^ ball).volume()) if sc.boxes_meet(bb, sc.box(parts[i - 1])) else 0.0, -i) for i in ids]
        if max(got)[0] > 0.05 * float(ball.volume()):
            return -max(got)[1]
    return min(ids, key=lambda i: float(np.linalg.norm(sc.box(parts[i - 1]).reshape(2, 3).mean(0) - point)))


# --------------------------------------------------------------------------------------
# Dowels and numbers on the finished parts
# --------------------------------------------------------------------------------------

def add_dowels(parts: List[mf.Manifold], seams: List[Dict[str, Any]], direction_of: Callable[[int, int], Optional[np.ndarray]], radius: float, depth: float, clearance: float, wall: float) -> int:
    """Holes for loose pins across glued seams, along the way the parts go together, only where a full wall stays around."""
    total = 0
    for seam in seams:
        seam["pins"], seam["holes"] = 0, []
        if seam["style"] not in ("flat", "bio_wave_2d", "cranial_suture", "organic_dovetail"):
            continue
        want = 2 if max(seam["size_mm"]) > 45.0 else 1
        for p, deep in seam["spots"]:
            if seam["pins"] >= want:
                break
            if deep < radius + wall:
                continue
            a, b = (_part_at(parts, ids, p + sgn * (0.5 * clearance + 0.6) * seam["normal"], 0.4) - 1 for ids, sgn in zip(seam["among"], (-1.0, 1.0)))
            d = direction_of(a + 1, b + 1)
            if d is None or a == b:
                continue
            full = (radius + wall) / math.cos(math.pi / 32)
            rest = il._rod(p - (depth + wall) * d, p + (depth + wall) * d, full, 32) - parts[a] - parts[b]
            if float(rest.volume()) > 1.4 * clearance * math.pi * full ** 2 + 0.5:
                continue
            if float((rest - il._rod(p - 3.6 * d, p + 3.6 * d, 1.5 * full, 24)).volume()) > 0.1:          # beyond the gap itself nothing may be missing
                continue
            pin = il._rod(p - depth * d, p + depth * d, radius, 32)
            na, nb = parts[a] - pin, parts[b] - pin
            if len(sc.solids(na, 1.0)) != 1 or len(sc.solids(nb, 1.0)) != 1 or not _wall_round_pin(na, nb, p, d, radius, depth, 0.85 * wall):
                continue
            parts[a], parts[b] = na, nb
            seam["pins"] += 1
            seam["holes"].append((p, d))
            total += 1
    return total


DOT_R, DOT_DEEP, MOST_DOTS = 1.25, 0.8, 5      # mm; the same number of dots on both parts of a pair


def add_dots(parts: List[mf.Manifold], seams: List[Dict[str, Any]]) -> float:
    """Dots on the skin beside every joint that clicks: as many on one part as on the other. They say which parts belong together, and since these joints go in
    one position only, the dots of a pair stand in one line along the branch. Returns what was taken away, mm3."""
    taken, pair = 0.0, 0
    for seam in seams:
        spot = seam["site"].get("spot") if seam["site"].get("click") else None
        if spot is None:
            continue
        pair += 1
        seam["dots"] = 0
        many = (pair - 1) % MOST_DOTS + 1
        q, axis = np.asarray(seam["center_mm"], dtype=np.float64), np.asarray(seam["normal"], dtype=np.float64)
        front = np.array([0.0, -1.0, 0.0]) if abs(axis[1]) < 0.9 else np.array([0.0, 0.0, 1.0])
        front = front - float(front @ axis) * axis
        front /= np.linalg.norm(front)
        if seam.get("row") is not None and seam["site"]["long"] > 1.5 * seam["site"]["short"]:      # on the broad side, where there is room
            broad = np.cross(axis, seam["row"])
            if float(np.linalg.norm(broad)) > 0.5:
                front = broad / np.linalg.norm(broad) * (1.0 if float(broad @ front) >= 0.0 else -1.0)
        side = np.cross(axis, front)
        r = 0.5 * float(np.mean(seam["size_mm"]))
        span, done = spot["seam"].span, []
        for ids, z in zip(seam["among"], (span[0] - 1.6, span[1] + 3.0)):
            k = _part_at(parts, ids, q + z * axis, 0.4) - 1
            balls = []
            if not seam["grown"].get("shape") == "round":                # a wall has no angle round its middle: a row of parallel looks at its skin instead
                far = 0.5 * float(max(seam["size_mm"])) + 12.0
                hits = [next(iter(parts[k].ray_cast((q + z * axis + (i - 0.5 * (many - 1)) * 3.6 * side + far * front).tolist(), (q + z * axis + (i - 0.5 * (many - 1)) * 3.6 * side).tolist())), None) for i in range(many)]
                balls = [mf.Manifold.sphere(DOT_R, 20).translate((np.asarray(h.position) + (DOT_R - DOT_DEEP) * np.asarray(h.normal)).tolist()) for h in hits if h is not None and float(np.dot(h.normal, front)) > 0.6]
            for i in range(many) if not balls else ():
                a = (i - 0.5 * (many - 1)) * 3.6 / max(r, 4.0)
                out = math.cos(a) * front + math.sin(a) * side
                hit = parts[k].ray_cast((q + z * axis + (r + 9.0) * out).tolist(), (q + z * axis).tolist())
                if hit and float(np.dot(hit[0].normal, out)) > 0.6:
                    balls.append(mf.Manifold.sphere(DOT_R, 20).translate((np.asarray(hit[0].position) + (DOT_R - DOT_DEEP) * out).tolist()))
            if len(balls) == many:
                marked = parts[k] - mf.Manifold.batch_boolean(balls, mf.OpType.Add)
                if len(sc.solids(marked, 1.0)) == 1:
                    done.append((k, marked))
        if len(done) == 2 and done[0][0] != done[1][0]:
            for k, marked in done:
                taken += float(parts[k].volume()) - float(marked.volume())
                parts[k] = marked
            seam["dots"] = many
    return taken


def _wall_round_pin(a: mf.Manifold, b: mf.Manifold, p: np.ndarray, d: np.ndarray, radius: float, depth: float, wall: float) -> bool:
    """Is there a full wall all round the hole and behind its ends: pores and openings close by are found with short rays."""
    e = np.cross(d, [0.0, 0.0, 1.0] if abs(d[2]) < 0.9 else [1.0, 0.0, 0.0])
    e /= np.linalg.norm(e)
    f = np.cross(d, e)
    for t in (*np.linspace(1.8, depth - 0.3, 5), *-np.linspace(1.8, depth - 0.3, 5)):
        for ang in np.linspace(0.0, 2.0 * math.pi, 16, endpoint=False):
            out = math.cos(ang) * e + math.sin(ang) * f
            q = p + t * d + (radius + 0.03) * out
            if any(m.ray_cast(q.tolist(), (q + wall * out).tolist()) for m in (a, b)):
                return False
    for sign in (1.0, -1.0):
        for r, ang in [(0.0, 0.0), *((0.7 * radius, k * math.pi / 3.0) for k in range(6))]:
            q = p + sign * (depth + 0.03) * d + r * (math.cos(ang) * e + math.sin(ang) * f)
            if any(m.ray_cast(q.tolist(), (q + sign * wall * d).tolist()) for m in (a, b)):
                return False
    return True


def engrave_number(man: mf.Manifold, label: str, away: np.ndarray, nozzle: float, seed: int = 3) -> Tuple[mf.Manifold, Dict[str, Any]]:
    """Cut the part number into the flattest quiet place of the skin; the part stays as it is when there is none."""
    from scipy.spatial import cKDTree

    tm = sc.to_trimesh(man)
    if len(tm.faces) == 0 or float(tm.area) <= 0.0:
        return man, {"label": label, "engraved": False}
    p, n, _f = sc._sample(tm, tm.bounds[0] - 1.0, tm.bounds[1] + 1.0, 1600, np.random.default_rng(seed))
    if len(p) < 9:
        return man, {"label": label, "engraved": False}
    tree = cKDTree(p)
    near = tree.query(p, k=min(9, len(p)))[1]
    even = np.einsum("ikj,ij->ik", n[near], n).min(1)
    ok = even > 0.9
    if len(away):
        ok &= cKDTree(away).query(p)[0] > 11.0
    order = np.nonzero(ok)[0]
    order = order[np.argsort(-even[order], kind="stable")][:60]
    runs, w_px, h_px = il._label_runs(label)
    depth = max(0.4, 1.5 * nozzle)
    for pixel in (1.3, 1.0, 0.75):
        hw, hh = 0.5 * w_px * pixel + 0.4, 0.5 * h_px * pixel + 0.4
        for i in order:
            nf = n[i]
            up = np.array([0.0, 0.0, 1.0]) if abs(nf[2]) < 0.9 else np.array([0.0, 1.0, 0.0])
            v = up - float(up @ nf) * nf
            v /= np.linalg.norm(v)
            u = np.cross(v, nf)
            good = True
            for a, b in ((0, 0), (-1, -1), (-1, 1), (1, -1), (1, 1), (1, 0), (-1, 0), (0, 1), (0, -1)):
                q = p[i] + a * hw * u + b * hh * v
                hit = man.ray_cast((q + 1.5 * nf).tolist(), (q - 12.0 * nf).tolist())
                if not hit or abs(float((np.asarray(hit[0].position) - q) @ nf)) > 0.3 or (len(hit) > 1 and float(np.linalg.norm(np.asarray(hit[1].position) - np.asarray(hit[0].position))) < depth + 1.2):
                    good = False
                    break
            if not good:
                continue
            boxes = [mf.Manifold.cube([ln * pixel + 0.02, pixel + 0.02, depth + 1.0], True).translate([x * pixel, y * pixel, 0.5 * (1.0 - depth)]) for x, y, ln in runs]
            carved = man - mf.Manifold.batch_boolean(boxes, mf.OpType.Add).transform(np.column_stack([u, v, nf, p[i]]).tolist())
            if carved.status() != mf.Error.NoError or len(sc.solids(carved, 0.5)) != 1:
                continue
            under = mf.Manifold.batch_boolean([mf.Manifold.cube([ln * pixel + 0.8, pixel + 0.8, depth + 0.45], True).translate([x * pixel, y * pixel, -0.35 - 0.5 * (depth + 0.45)]) for x, y, ln in runs], mf.OpType.Add)
            if float((under.transform(np.column_stack([u, v, nf, p[i]]).tolist()) - man).volume()) > 0.02:      # at least 0.8 mm stays under the digits
                continue
            return carved, {"label": label, "engraved": True, "cut_mm3": round(float(man.volume()) - float(carved.volume()), 2), "position_mm": [round(float(x), 2) for x in p[i]], "normal": [round(float(x), 4) for x in nf], "height_mm": round(h_px * pixel, 1)}
    return man, {"label": label, "engraved": False}


# --------------------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------------------

def split_by_sites(man: mf.Manifold, bed_mm: Sequence[float], *, mode: str = "auto", styles: Sequence[str] = (), allow_substitute: bool = False, clearance_mm: Optional[float] = None,
                   nozzle_mm: float = 0.4, field: Optional[Dict[str, Any]] = None, stress: Optional[Tuple[np.ndarray, np.ndarray]] = None, nodes_mm: Optional[Sequence[Sequence[float]]] = None,
                   dowels: bool = True, dowel_radius_mm: float = 2.1, dowel_depth_mm: float = 8.0, numbers: bool = True, target_modules: Optional[int] = None,
                   plane: Optional[Tuple[int, float]] = None, max_parts: int = 36, check: bool = True, progress: Optional[Callable[[str], None]] = None, swell: bool = False, hidden: bool = False, places: Optional[Sequence[Any]] = None) -> Dict[str, Any]:
    """Split a body for the printer. Returns parts, seams (with a reason each), the assembly plan and the independent check.

    `target_modules`: at least that many slices along the longest side even when the model fits; `plane`: one cut asked for by the user.
    `places`: cuts across single branches, [{point_mm, joint, clearance_mm, slide_direction}] (`branch_cuts`); the program then makes no other cuts. `swell`: thicken the branches a little round the seams.
    `hidden`: petals of buds, lianas and calyxes stay inside the branch and one calm line shows outside; where that cannot be done the seam stays visible and says why.
    `clearance_mm`: one gap for every seam; without it each joint takes its own (`default_gap`).
    Raises SplitRefused when the split cannot be made as asked.
    """
    if mode not in MODES:
        raise SplitRefused(f"Nieznany tryb podziału: {mode}. Dozwolone: {', '.join(MODES)}.", f"Unknown split mode: {mode}. Allowed: {', '.join(MODES)}.", "bad_request")
    names = list(dict.fromkeys(str(s) for s in styles))
    unknown = [s for s in names if s not in JOINTS]
    if unknown:
        raise SplitRefused(f"Nieznane łączenie: {', '.join(unknown)}. Dozwolone: {', '.join(JOINTS)}.", f"Unknown joint: {', '.join(unknown)}. Allowed: {', '.join(JOINTS)}.", "bad_request")
    if mode == "manual" and len(names) != 1:
        raise SplitRefused("W trybie „Wybieram sam” wskaż jedno łączenie.", "In “I choose” mode pick one joint.", "bad_request")
    if mode == "mix" and len(names) < 2:
        raise SplitRefused("W trybie „Mix” zaznacz co najmniej dwa łączenia.", "In “Mix” mode mark at least two joints.", "bad_request")
    try:
        nodes = np.asarray(nodes_mm, dtype=np.float64) if nodes_mm is not None and len(nodes_mm) else None
        plane = None if plane is None else (int(plane[0]), float(plane[1]))
        target_modules = None if target_modules is None else int(target_modules)
    except (TypeError, ValueError, OverflowError, IndexError) as exc:
        raise SplitRefused("Nieprawidłowe ustawienia podziału: sprawdź płaszczyznę, liczbę modułów i punkty rozgałęzień.", "Wrong settings of the split: check the plane, the number of modules and the forks.", "bad_request") from exc
    size, bed = sc.box(man), np.asarray(bed_mm, dtype=np.float64)
    good = bed.shape == (3,) and np.isfinite(bed).all() and bed.min() >= 20.0 and (clearance_mm is None or 0.0 <= clearance_mm <= 2.0) and 0.1 <= nozzle_mm <= 2.0 and (nodes is None or (nodes.ndim == 2 and nodes.shape[1] == 3 and np.isfinite(nodes).all()))
    good = good and (plane is None or (plane[0] in (0, 1, 2) and math.isfinite(plane[1]))) and (target_modules is None or (int(target_modules) == target_modules and 2 <= target_modules <= max_parts))
    if not good:
        raise SplitRefused("Nieprawidłowe ustawienia podziału: sprawdź stół, luz, dyszę, płaszczyznę i liczbę modułów.", "Wrong settings of the split: check the bed, the gap, the nozzle, the plane and the number of modules.", "bad_request")
    if float(np.abs(size).max()) > 100_000.0:
        raise SplitRefused("Model ma ponad 100 m albo leży tak daleko od środka układu, że luz szwów zniknąłby w zaokrągleniach. Sprawdź jednostki.",
                           "The model is over 100 m or lies so far from the origin that the gap of the seams would vanish in rounding. Check the units.", "too_large")
    chosen = branch_cuts.read_places(places)
    if chosen and (plane is not None or target_modules is not None):
        raise SplitRefused("Wskazane gałęzie nie łączą się z płaszczyzną cięcia ani z liczbą modułów. Wybierz jedno.", "Cuts across chosen branches do not go together with a plane or a number of modules. Choose one.", "bad_request")
    avoid, tried, best, work, told, found = [], [], None, 0, None, None
    if mode == "manual" and names[0] in sp.wc.CLICKS and not chosen and plane is None and target_modules is None and not hidden:
        found, told, upright = _by_branches(man, bed_mm, (clearance_mm, nozzle_mm, mode, names, allow_substitute, field, stress, nodes, max_parts, progress, swell, hidden), (dowels, dowel_radius_mm, dowel_depth_mm, numbers, check))
        if upright:
            return found
    for _attempt in range(3):
        eng = SiteSplitter(bed_mm, clearance_mm, nozzle_mm, mode, names, allow_substitute, field, stress, nodes, max_parts, progress, swell, hidden)
        eng.avoid, eng.places = list(avoid), chosen
        try:
            out = _split_once(eng, man, bed_mm, target_modules, plane, dowels, dowel_radius_mm, dowel_depth_mm, numbers, check)
        except SplitRefused as exc:
            if best is None:
                other = _next_layout(man, bed_mm, (clearance_mm, nozzle_mm, mode, names, allow_substitute, field, stress, nodes, max_parts, progress, swell, hidden), (dowels, dowel_radius_mm, dowel_depth_mm, numbers, check), chosen, exc.pl, exc.en)
                if other is not None:
                    return other
                if found is not None:
                    return found
                if told is None:
                    raise
                raise SplitRefused(f"{exc.pl} {told['pl']}", f"{exc.en} {told['en']}", exc.code, exc.suggest) from exc
            break
        work += eng.work
        report = out["check"]
        thin = [r for r in report["remarks"] if r["code"] == "thin_wall"] if report else []
        cost = (len(report["problems"]) if report else 0, len(thin))
        if best is None or cost < best[0]:
            best, tried = (cost, out), list(avoid)
        # Two seams that meet at a sharp angle leave a knife edge: move the later of the two cuts and look again.
        fresh = []
        for r in thin:
            near = [s["cut"] for s in eng.seams if set(s["parts"]) & set(r["parts"])]
            if near and r.get("at_mm"):                                  # of the two cuts that run by the thin place itself
                there = np.asarray(r["at_mm"], dtype=np.float64)
                far = {k: min(float(np.linalg.norm(np.asarray(q) - there)) for s in eng.seams if s["cut"] == k for q in (s["center_mm"], s["side_a"], *(e[0] for e in s["grid"]), *(q for q, _d in s["spots"]))) for k in set(near)}
                near = sorted(far, key=lambda k: far[k])[:2]
            if near:
                c = eng.cuts[max(near) - 1]
                if (c["axis"], c["at_mm"]) not in avoid + fresh:
                    fresh.append((c["axis"], c["at_mm"]))
        if cost == (0, 0) or not fresh or plane is not None or chosen or work > WORK_LIMIT:
            break
        avoid += fresh
    assert best is not None
    if found is not None and (best[0][0] or any(not s["site"].get("click") for s in best[1]["seams"]) or not (best[1]["layout"] or {"ok": True})["ok"]):
        return found
    caught = _caught(best[1]) if best[0][0] and allow_substitute else []
    if caught:                                                           # the same places once more, with glue where the petals were in the way
        report_progress("Przy składaniu coś by zahaczało. Zmieniam to łączenie na klejone i dzielę jeszcze raz…", "Something would catch during assembly. Changing that joint to a glued one and dividing once more…")
        eng = SiteSplitter(bed_mm, clearance_mm, nozzle_mm, mode, names, allow_substitute, field, stress, nodes, max_parts, progress, swell, hidden)
        eng.avoid, eng.places, eng.glue_at = list(tried), chosen, caught
        try:
            out = _split_once(eng, man, bed_mm, target_modules, plane, dowels, dowel_radius_mm, dowel_depth_mm, numbers, check)
            if len(out["check"]["problems"]) < best[0][0]:
                best = ((len(out["check"]["problems"]), 0), out)
        except SplitRefused:
            pass
    if chosen and best[0][0]:
        bad = best[1]["check"]["problems"]
        other = _next_layout(man, bed_mm, (clearance_mm, nozzle_mm, mode, names, allow_substitute, field, stress, nodes, max_parts, progress, swell, hidden), (dowels, dowel_radius_mm, dowel_depth_mm, numbers, check), chosen, bad[0]["pl"], bad[0]["en"])
        if other is not None:
            return other
    if told is not None and any(not s["site"].get("click") for s in best[1]["seams"]):
        best[1]["not_by_branches"] = told
    return best[1]


def _caught(out: Dict[str, Any]) -> List[np.ndarray]:
    """Middles of the joints with petals that stand in the way where the check found parts catching: those between the two groups, and those inside either group that lie right at the seam between them."""
    got: List[np.ndarray] = []
    for p in out["check"]["problems"]:
        step = next((st for st in out["steps"] if p["code"] == "blocked" and sorted(st["moving"]) == sorted(p.get("parts") or [])), None)
        if step is None:
            continue
        m, f = set(step["moving"]), set(step["fixed"])
        between = [s for s in out["seams"] if any(a in m and b in f or a in f and b in m for a, b in s["pairs"])]
        ends = np.array([q for s in between for q in (s["center_mm"], s["side_a"], s["side_b"], *(e for ends in s["grid"] for e in ends))], dtype=np.float64).reshape(-1, 3)
        for s in out["seams"]:
            if s["style"] not in sp.GROWN or s.get("lock_box") is None:
                continue
            box_, own = np.asarray(s["lock_box"]), set(s["parts"])
            near = bool(len(ends)) and bool(np.any(np.all((ends > box_[:3] - 20.0) & (ends < box_[3:] + 20.0), axis=1)))
            if any(s is q for q in between) or (own <= m or own <= f) and near:
                got.append(np.asarray(s["center_mm"], dtype=np.float64))
    return got


def _next_layout(man: mf.Manifold, bed_mm: Sequence[float], how: Tuple[Any, ...], rest: Tuple[Any, ...], chosen: Sequence[Dict[str, Any]], pl: str, en: str) -> Optional[Dict[str, Any]]:
    """The places came from a proposal and the parts do not go together, or do not fit the bed: the next proposal that passes the check, with a word about it in "instead". None when no other one does,
    or when a person chose the places: then the answer stays as asked, and the check says what is wrong."""
    from biotopo.print3d.split_proposals import instead_of

    _clearance, nozzle, mode, names, substitute, field = how[:6]
    if mode != "manual" or not substitute or not chosen:
        return None
    for places in instead_of(chosen, man, bed_mm, names[0], field, nozzle):
        eng = SiteSplitter(bed_mm, *how)
        eng.places = branch_cuts.read_places(places)
        report_progress("Ten układ nie przeszedł kontroli. Biorę następny…", "This layout did not pass the check. Taking the next one…")
        try:
            out = _split_once(eng, man, bed_mm, None, None, *rest)
        except SplitRefused:
            continue
        if out["check"] is None or out["check"]["ok"]:
            out["instead"] = two(f"Wybrany układ cięć nie przeszedł kontroli ({pl.rstrip('.')}), więc program podzielił bryłę według następnej propozycji.", f"The chosen layout of cuts did not pass the check ({en.rstrip('.')}), so the program divided the body by the next proposal.")
            return out
    return None


def _by_branches(man: mf.Manifold, bed_mm: Sequence[float], how: Tuple[Any, ...], rest: Tuple[Any, ...]) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, str]], bool]:
    """A joint that clicks was asked for and nobody said where: cuts across single branches, where it can click. (split, None, True) with every part printed upright, (split, None, False) when that cannot be,
    (None, why the model cannot be parted like that, False), and nothing at all when there is nothing to part. The planes that the other joints use run through whatever they meet, and there most of these joints would need glue."""
    from biotopo.print3d import click_places

    told, lying, none_upright = None, None, False
    for upright, room in [(True, r) for r in click_places.ROOM] + [(False, click_places.ROOM[0])]:      # best with every joint printed upright; else at least parts that fit and click
        if upright and none_upright:
            continue
        eng = SiteSplitter(bed_mm, *how)
        if len(_islands([man], [0])) != 1 or eng.fits(man):
            return None, None, False
        style = eng.styles[0]
        try:
            got = click_places.plan(eng, man, style, room, upright)
        except (ComputationCancelled, OutOfTime):
            raise
        except (ValueError, RuntimeError):                               # the other way of dividing still works
            logging.getLogger(__name__).warning("Places for joints that click were not found", exc_info=True)
            return None, None, False
        if got["left"] is not None:
            told, none_upright = told or got["left"], True               # more room to spare would not help either
            continue
        eng.places = [{"point": p["point"], "axis": p["axis"], "joint": style, "gap": None, "hidden": None, "slide": None, "chosen_by": "program"} for p in got["places"]]
        try:
            out = _split_once(eng, man, bed_mm, None, None, *rest)
        except SplitRefused as exc:
            told = told or two(exc.pl, exc.en)
            continue
        if not all(s["site"].get("click") for s in out["seams"]) or (out["check"] is not None and not out["check"]["ok"]):
            bad = (out["check"] or {}).get("problems") or []
            told = told or (two(" ".join(p["pl"] for p in bad), " ".join(p["en"] for p in bad)) if bad else None)
            continue
        if upright and (out["layout"] is None or out["layout"]["ok"]):
            return out, None, True
        lying = lying or out
    if lying is not None and told is not None:
        lying["not_upright"] = told
    return lying, None if lying is not None else told, False


def _limbs_then_planes(eng: SiteSplitter, man: mf.Manifold) -> Dict[str, Any]:
    """Places without a number are cuts across single branches, made first; the numbered ones are planes through the piece that holds them then. Returns {"parts", "steps"} like `SiteSplitter.split`."""
    places = eng.places
    eng.places = [p for p in places if p.get("cut") is None]
    got = branch_cuts.cut_branches(eng, man, eng.places)
    eng.places = places
    eng.locks += [np.asarray(s["lock_box"]) for s in eng.seams if s.get("lock_box") is not None]
    plans = branch_cuts.planned(man, [p for p in places if p.get("cut") is not None])
    became: Dict[int, List[int]] = {}
    steps: List[Dict[str, Any]] = []
    made = len(eng.cuts)
    for i in got["parts"]:
        body = [{"man": eng.parts[i - 1], "origin": 0}]
        mine = [w for w in plans if eng._crosses(body, w)]
        if mine:
            sub = eng.split(body, mine, bed_cuts=False)
            became[i] = sub["parts"]
            steps += sub["steps"]
    if len(eng.cuts) - made < len(plans):
        raise SplitRefused("Jedno z cięć niczego nie dzieli. Przesuń je albo usuń.", "One of the cuts divides nothing. Move it or remove it.", "not_divided")
    # The parts that were cut again leave the list, and everything that named them names their pieces.
    keep = [i for i in range(1, len(eng.parts) + 1) if i not in became]
    new = {old: k for k, old in enumerate(keep, start=1)}
    ids = lambda old: [new[q] for i in old for q in became.get(i, [i])]      # noqa: E731
    eng.parts, eng.origin_of = [eng.parts[i - 1] for i in keep], [eng.origin_of[i - 1] for i in keep]
    for s in eng.seams:
        s["among"] = [ids(side) for side in s["among"]]
    steps = [{**st, "moving": sorted(ids(st["moving"])), "fixed": sorted(ids(st["fixed"]))} for st in [*steps, *got["steps"]]]
    return {"parts": ids(got["parts"]), "steps": steps}


def _without_crumbs(man: mf.Manifold) -> mf.Manifold:
    """The part without grains under half a cubic millimetre that came loose from a ragged edge when the mesh was simplified."""
    if len(sc.solids(man)) < 2:
        return man
    shells = [(p, float(p.volume())) for p in man.decompose()]
    grains = [(sc.box(p), v) for p, v in shells if 0.0 <= v <= 0.5]
    inside = lambda p: any(abs(float(p.volume())) <= v and np.all(sc.box(p)[:3] >= g[:3]) and np.all(sc.box(p)[3:] <= g[3:]) for g, v in grains)      # noqa: E731  a cavity goes with its grain
    keep = [p for p, v in shells if v > 0.5 or (v < 0.0 and not inside(p))]
    if not grains or not any(v > 0.5 for _p, v in shells):
        return man
    try:
        return _join(keep)
    except RuntimeError:
        return man


def _necks(parts: Sequence[mf.Manifold], seams: Sequence[Dict[str, Any]], nozzle: float) -> List[Dict[str, Any]]:
    """Thin necks beside the seams of the finished parts, the thinnest first; one place is named once."""
    found: List[Dict[str, Any]] = []
    for k, s in enumerate(seams, start=1):
        if s["kind"] not in ("rod", "block"):
            continue
        for part, start, sign in zip(s["parts"], (s["side_a"], s["side_b"]), (-1.0, 1.0)):
            got = sc.narrow_neck(parts[part - 1], start, sign * np.asarray(s["normal"]), nozzle)
            if got:
                found.append({"part": int(part), "seam": k, **got})
    out: List[Dict[str, Any]] = []
    for n in sorted(found, key=lambda q: q["diameter_mm"]):
        if all(n["part"] != q["part"] or float(np.linalg.norm(np.subtract(n["at_mm"], q["at_mm"]))) > 6.0 for q in out):
            out.append(n)
    return out


def _split_once(eng: SiteSplitter, man: mf.Manifold, bed_mm: Sequence[float], target_modules: Optional[int], plane: Optional[Tuple[int, float]], dowels: bool, dowel_radius_mm: float, dowel_depth_mm: float,
                numbers: bool, check: bool) -> Dict[str, Any]:
    clearance_mm, nozzle_mm = eng.g, eng.nozzle
    start = [{"man": p["man"], "origin": k} for k, p in enumerate(sorted(_islands([man], [0]), key=lambda q: -q["volume"]))]
    dust = [b for b in start if float(b["man"].volume()) < 1.0]
    start = [b for b in start if float(b["man"].volume()) >= 1.0]
    if not start:
        raise SplitRefused("Bryła jest pusta.", "The body is empty.", "bad_request")
    ext = sc.box(man)
    windows: Optional[List[Tuple[int, float, float]]] = None
    if plane is not None:
        a, c = int(plane[0]), float(plane[1])
        if not ext[a] + 2.0 < c < ext[a + 3] - 2.0:
            raise SplitRefused(f"Cięcie {'XYZ'[a]} = {pl_mm(c, 1)} mm leży poza modelem ({pl_mm(ext[a], 1)} do {pl_mm(ext[a + 3], 1)} mm).",
                               f"The cut {'XYZ'[a]} = {c:.1f} mm lies outside the model ({ext[a]:.1f} to {ext[a + 3]:.1f} mm).", "bad_request")
        windows = [(a, c, c)]
    elif target_modules:
        a = int(np.argmax(ext[3:] - ext[:3]))
        step = (ext[a + 3] - ext[a]) / int(target_modules)
        windows = [(a, ext[a] + k * step - 0.22 * step, ext[a] + k * step + 0.22 * step) for k in range(1, int(target_modules))]
    # Separate bodies that lie in one another are cut together; the others go their own way.
    clusters: List[List[Dict[str, Any]]] = []
    for b in start:
        bb = sc.box(b["man"])
        hit = [cl for cl in clusters if any(sc.boxes_meet(bb, sc.box(q["man"])) for q in cl)]
        joined = [b] + [q for cl in hit for q in cl]
        clusters = [cl for cl in clusters if not any(cl is h for h in hit)] + [joined]
    steps: List[Dict[str, Any]] = []
    if eng.places and len(start) == 1 and any(p.get("cut") is None for p in eng.places) and any(p.get("cut") is not None for p in eng.places):
        eng.model = man
        done = [_limbs_then_planes(eng, start[0]["man"])]
    elif eng.places and any(p.get("cut") is not None for p in eng.places):
        eng.model = man
        plans = branch_cuts.planned(start[0]["man"], eng.places)
        done = [eng.split(cl, [w for w in plans if eng._crosses(cl, w)], bed_cuts=False) for cl in clusters]
        if len(eng.cuts) < len(plans):
            raise SplitRefused("Jedno z cięć niczego nie dzieli. Przesuń je albo usuń.", "One of the cuts divides nothing. Move it or remove it.", "not_divided")
    elif eng.places:
        if len(start) > 1:
            raise SplitRefused("Model składa się z kilku osobnych brył. Cięcie wskazanej gałęzi działa na jednej bryle.", "The model consists of several separate bodies. A cut across a chosen branch works on one body.", "bad_request")
        done = [branch_cuts.cut_branches(eng, start[0]["man"], eng.places)]
    else:
        eng.model = man
        done = [eng.split(cl, [w for w in windows or [] if eng._crosses(cl, w)], bed_cuts=plane is None) for cl in clusters]
    for d in done:
        steps += d["steps"]
    if len(done) > 1:                                                     # bodies of the model that never touched
        whole = [_join([eng.parts[i - 1] for i in d["parts"]]) for d in done]
        plan, stuck = sc.find_plan(whole)
        for m in plan:
            steps.append({"moving": sorted(i for k in m["moving"] for i in done[k - 1]["parts"]), "fixed": sorted(i for k in m["fixed"] for i in done[k - 1]["parts"]), "direction": m["direction"], "twist": None, "loose": True})
        for g in stuck:
            eng.entangled.append(sorted(i for k in g for i in done[k - 1]["parts"]))
    parts = eng.parts
    if plane is not None and not eng.cuts:
        raise SplitRefused("Wskazane cięcie nie dzieli modelu. Przesuń je.", "The requested cut does not divide the model. Move it.", "cannot_cut")
    for s in eng.seams:
        s["parts"] = [_part_at(parts, ids, s[k], s["ball"]) for ids, k in zip(s["among"], ("side_a", "side_b"))]
        met = {tuple(s["parts"])}                                         # a seam divided by later cuts joins more than one pair
        if len(s["among"][0]) > 1 or len(s["among"][1]) > 1:
            met |= {tuple(_part_at(parts, ids, q, s["ball"]) for ids, q in zip(s["among"], ends)) for ends in s["grid"]}
        s["pairs"] = [list(m) for m in sorted(met)]

    def direction_of(a: int, b: int) -> Optional[np.ndarray]:
        for st in steps:
            m, f = set(st["moving"]), set(st["fixed"])
            if (a in m and b in f) or (b in m and a in f):
                return None if st["twist"] or (st.get("motion") or {}).get("kind", "straight") != "straight" else np.asarray(st["direction"], dtype=np.float64)
        return None

    report_progress(f"Części: {len(parts)}. Układam je na stole i numeruję…", f"Parts: {len(parts)}. Laying them on the bed and numbering…")
    before = sum(float(p.volume()) for p in parts)
    pins = add_dowels(parts, eng.seams, direction_of, dowel_radius_mm, dowel_depth_mm, max(clearance_mm, 0.02), max(1.2, 3.0 * nozzle_mm)) if dowels and len(parts) > 1 else 0
    drilled = before - sum(float(p.volume()) for p in parts)
    drilled += add_dots(parts, eng.seams)
    marks: List[Dict[str, Any]] = [{"label": str(i + 1), "engraved": False} for i in range(len(parts))]
    if numbers and len(parts) > 1:
        for i in range(len(parts)):
            near = [s for s in eng.seams if any(i + 1 in m for m in s["pairs"])]
            away = [np.asarray(s[k]) for s in near for k in ("side_a", "side_b")] + [q for s in near for q, _d in s["spots"]] + [q for s in near for ends in s["grid"] for q in ends]
            parts[i], marks[i] = engrave_number(parts[i], str(i + 1), np.asarray(away).reshape(-1, 3), nozzle_mm)
    layout, eased, bevelled = None, 0.0, []
    if len(parts) > 1:                                                    # which side goes down is known now: edges of the seams on the bed get a small bevel
        clicks: Dict[int, List[Tuple[int, np.ndarray]]] = {}
        for k, s in enumerate(eng.seams, start=1):
            if s["site"].get("click"):
                for part, sign in zip(s["parts"], (1.0, -1.0)):
                    clicks.setdefault(int(part), []).append((k, sign * np.asarray(s["normal"], dtype=np.float64), sign < 0.0))
        layout = lay_out(parts, bed_mm, joints=clicks)
        parts, eased, bevelled = bed_edges.ease(parts, layout, sorted({tuple(m) for s in eng.seams for m in s["pairs"]}), max([clearance_mm, *(s["gap_mm"] for s in eng.seams)]))
    # The seams were cut on a fine grid; a printer cannot follow triangles that close together. 0.01 mm off the surface is all this may cost, less with a tight gap.
    tight = min([clearance_mm, *(s["gap_mm"] for s in eng.seams)])
    light = min(LIGHT_MM, 0.1 * max(tight, 0.02))
    parts = [il._strip_zero_volume_components(il._float32_clean(il._float32_clean(p.simplify(light), 6e-4)[0])[0])[0] for p in parts]      # plates are written with four decimals: closer corners would fall together
    parts = [_without_crumbs(p) for p in parts]
    lost = sum(float(b["man"].volume()) for b in dust)
    planned = lost + eng.removed + drilled + eased + sum(m.get("cut_mm3", 0.0) for m in marks)
    added = 0.0
    if eng.swollen:                                                       # the swellings were asked for: they belong to the model from now on
        fat = mf.Manifold.batch_boolean([man, *eng.swollen], mf.OpType.Add)
        added, man = float(fat.volume()) - float(man.volume()), fat
    asked: Dict[Any, set] = {}
    for s in eng.seams:
        for m in s["pairs"]:
            asked.setdefault(frozenset(m), set()).update((s["gap_mm"], sp.wc.RESERVE + 0.5) if s["site"].get("click") else (s["gap_mm"],))      # a wedge touches with its flanks and stays away from the floor
    report_progress(f"Części: {len(parts)}. Sprawdzam, czy dadzą się złożyć…", f"Parts: {len(parts)}. Checking that they go together…")
    report = sc.check_split(man, parts, bed_mm, clearance_mm, steps, eng.entangled, expected_kerf_mm3=planned, joined=[m for s in eng.seams for m in s["pairs"]],
                             gaps={k: (min(v), max(v)) for k, v in asked.items()}) if check else None
    necks = _necks(parts, eng.seams, nozzle_mm)
    return {"layout": layout, "bevelled": bevelled, "necks": necks, "parts": parts, "seams": eng.seams, "steps": steps, "cuts": eng.cuts, "pins": pins, "marks": marks, "entangled": eng.entangled, "dust_mm3": lost, "added_mm3": added, "swell_asked": eng.swell, "check": report, "refusals": eng.refusals}

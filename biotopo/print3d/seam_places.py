"""A grown seam in a real place: where along the branch, in which frame, how large, which way the parts go together.

`site_split` finds the places of a cut and decides which joint to try; here the seam of `grown_seams` is set on the branch itself. The frame
follows the axis of the branch, not the plane of the cut, and the seam may move a little along the branch to stay away from a fork.
Coordinates: the local frame of the cut (u, v, h). All lengths in mm.
"""

from __future__ import annotations

import ctypes
import math
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np
from biotopo.engine.cancel import check_cancelled, report_progress

from biotopo.print3d import grown_seams as gs
from biotopo.print3d import wedge_calyx as wc
from biotopo.print3d import wedge_field as wf

GROWN = ("grown_bud", "grown_liana", "grown_calyx", "grown_smooth", "grown_suture")


def plain(style: str) -> str:
    """The older joint that stands in for a smooth one where the wedge has no room."""
    return "grown_calyx" if style == "grown_smooth" else style


SCALES = (1.0, 0.78, 0.60)                                    # of the petals of `wedge_field`
SHIFTS = (0.0, 5.0, -5.0, 10.0, -10.0, 15.0, -15.0)          # along the branch, looking for a straight stretch without a fork
ROUND = 1.3                                                  # a turned seam looks along the branch for a section no longer than this against its width: on a flat one its petals come out thin and lie almost level
APART_MPA = 0.05                                             # above this the section is pulled apart somewhere


def two(pl: str, en: str) -> Dict[str, str]:
    return {"pl": pl, "en": en}


def _mm(x: float, digits: int = 0) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


class NoPlace(ValueError):
    """The seam does not fit here; the reason in both languages."""

    def __init__(self, pl: str, en: str) -> None:
        super().__init__(pl)
        self.why = two(pl, en)


class Longer(NoPlace):
    """The seam came out longer than foreseen and the branch is not simple all along it: worth another try a little further along the branch."""


# --------------------------------------------------------------------------------------
# By size and kind of the place, before anything is built
# --------------------------------------------------------------------------------------

def grown_fits(style: str, site: Dict[str, Any], alone: bool) -> Optional[Dict[str, str]]:
    """None when the seam suits the place by size and shape, else the reason."""
    if style in wc.CLICKS and not site.get("quiet") and style not in site.get("no_wedge", {}) and click_fits(style, site) is None:
        return None
    style = plain(style)
    kind, d, t = site["kind"], site["inscribed"], site["thick"]
    round_enough = site["long"] <= 1.75 * site["short"]
    if kind in ("shell", "lattice"):
        return two("w cienkiej ściance albo ażurze płatki nie mają się czego trzymać; jedna wspólna fala idzie tam przez całe cięcie", "petals have nothing to hold on to in a thin wall or openwork; one common wave runs through the whole cut there")
    if kind == "tube":
        if style != "grown_calyx":
            return two("rura jest w środku pusta; pasuje do niej tylko korona", "a tube is empty inside; only a crown suits it")
        if site["short"] < 20.0 or t < 2.0 or not round_enough or site.get("solidity", 1.0) > 0.9:
            return two(f"korona potrzebuje rury od 20 mm ze ścianką od 2 mm, tu jest {_mm(site['short'])} mm i {_mm(t, 1)} mm", f"a crown needs a tube of at least 20 mm with a wall of at least 2 mm, here it is {site['short']:.0f} mm and {t:.1f} mm")
        return None
    if style in ("grown_bud", "grown_liana"):
        if not round_enough:
            return two("wkręca się, więc potrzebuje mniej więcej okrągłego przekroju", "it is turned in, so it needs a roughly round section")
        if d < 9.8:
            return two(f"gałąź ma {_mm(d, 1)} mm, a skręcone płatki potrzebują co najmniej 10 mm", f"the branch is {d:.1f} mm and twisted petals need at least 10 mm")
        if d > 46.0:
            return two(f"gałąź ma {_mm(d)} mm; tak długich skręconych płatków nie da się wygodnie wkręcić", f"the branch is {d:.0f} mm; twisted petals this long cannot be turned in comfortably")
        if not alone:
            return two("te części łączą się w kilku miejscach naraz, więc nie da się ich wkręcić", "these parts meet in several places at once, so they cannot be turned in")
        return None
    if style == "grown_calyx":
        if not round_enough:
            return two("przekrój jest za bardzo płaski na płatki dookoła", "the section is too flat for petals all round")
        if d < 5.4:
            return two(f"gałąź ma {_mm(d, 1)} mm; poniżej 5,5 mm płatki wychodzą cieńsze niż ścieżka drukarki", f"the branch is {d:.1f} mm; below 5.5 mm petals come out thinner than a line of the printer")
        if d > 62.0:
            return two("przekrój jest za gruby na płatki; pasuje do niego szew pancerza", "the section is too thick for petals; a shell suture suits it")
        return None
    if site["long"] < 21.0 and kind == "plate":
        return two(f"płyta ma tu {_mm(site['long'])} mm szerokości; szyjka płatka wyszłaby za wąska", f"the plate is {site['long']:.0f} mm wide here; the neck of a lobe would come out too narrow")
    if min(t, site["short"]) < (5.8 if kind == "plate" else 11.8):
        need = "6" if kind == "plate" else "12"
        return two(f"grubość wynosi {_mm(min(t, site['short']), 1)} mm, a szew pancerza potrzebuje tu co najmniej {need} mm", f"the thickness is {min(t, site['short']):.1f} mm and a shell suture needs at least {need} mm here")
    return None


def hide_fits(style: str, site: Dict[str, Any], nozzle: float) -> Optional[Dict[str, str]]:
    """None when this seam can be hidden inside the branch, else the reason why it stays visible. The limit follows from its thinnest wall, not from a fixed size."""
    if style == "grown_suture":
        return two("szew pancerza wchodzi z boku, więc jego linia musi wyjść na skórę", "a shell suture goes in from the side, so its line has to come out at the skin")
    if style not in gs.HIDDEN:
        return two("fala i płaskie cięcie idą przez całą ściankę, nie ma pod czym ich schować", "a wave or a plain cut runs through the whole wall, there is nothing to hide it under")
    if site["kind"] == "tube":
        return two("ścianka rury jest za cienka, żeby schować w niej płatki", "the wall of a tube is too thin to hide petals in")
    wall, need = gs.HIDDEN_WALL * site["inscribed"], 3.0 * nozzle
    if wall < need:
        d, least = math.floor(10.0 * site["inscribed"]) / 10.0, math.ceil(10.0 * need / gs.HIDDEN_WALL) / 10.0
        return two(f"gałąź ma {_mm(d, 1)} mm, a schowane płatki przy dyszy {_mm(nozzle, 1)} mm potrzebują co najmniej {_mm(least, 1)} mm, inaczej ich ścianki wyjdą za cienkie",
                   f"the branch is {d:.1f} mm and hidden petals need at least {least:.1f} mm with a {nozzle:.1f} mm nozzle, otherwise their walls come out too thin")
    return None


def proven_shape(style: str, site: Dict[str, Any]) -> bool:
    """A single, roughly round branch of the sizes that were printed: it keeps the very joint that held (`wedge_calyx`). Everything else gets petals drawn for its own section (`wedge_field`)."""
    smooth = 2.0 * wc.INSET if style == "grown_smooth" else 0.0
    return site["kind"] in ("rod", "block") and wc.SMALLEST + smooth <= site["inscribed"] <= wc.LARGEST + smooth and site["long"] <= wc.ROUNDEST * site["short"]


def least_wall(style: str, site: Dict[str, Any]) -> float:
    """The thinnest section a joint that clicks goes into: a round rod has to hold six petals side by side (14 mm is the thinnest that was printed; at 12 mm they no longer fit), a wall only a row of them."""
    return (wc.SMALLEST if site["long"] <= 1.6 * site["short"] else wf.THIN) + (2.0 * wc.INSET if style == "grown_smooth" else 0.0)


def click_fits(style: str, site: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """None when a calyx or a smooth joint in this place may be the one that clicks (`wedge_calyx`, `wedge_field`), else the reason why it stays the older one, for glue."""
    if site["kind"] == "tube":
        return two("gałąź jest w środku pusta, a płatki klina potrzebują pełnego materiału", "the branch is hollow, and the petals of the wedge need solid material")
    if site["kind"] == "lattice":
        return two("to ażur, a płatki klina potrzebują pełnego materiału", "this is openwork, and the petals of the wedge need solid material")
    wall, least = min(site.get("thick", site["inscribed"]), site["inscribed"]), least_wall(style, site)
    if wall < least - 0.2:
        return two(f"grubość wynosi tu {_mm(wall, 1)} mm, a płatki klina mieszczą się od ok. {_mm(least)} mm", f"the thickness is {wall:.1f} mm here, and the petals of the wedge fit from about {least:.0f} mm")
    press = pressure(site)
    if press is not None and press * site["area"] > wc.press_limit_n(wedge_area(style, site)):
        most = press_limit(style, site)
        return two(f"siła ściska tu gałąź mocniej, niż klin zniesie z zapasem (ok. {most} N), i rozparłaby gniazdo", f"the force presses the branch here harder than the wedge can take with a margin (about {most} N), and it would drive the socket apart")
    return None


def click_help(style: str, site: Dict[str, Any]) -> Dict[str, str]:
    """What to change in the design so that a joint clicks in this place; goes with every reason of `click_fits` and `NoPlace`."""
    least = math.ceil(least_wall(style, site))
    if site["kind"] in ("tube", "lattice"):
        return two(f"daj tu pełny materiał o grubości co najmniej {least} mm na odcinku ok. 50 mm", f"make it solid here, at least {least} mm thick, over about 50 mm")
    if min(site.get("thick", site["inscribed"]), site["inscribed"]) < least - 0.2:
        return two(f"pogrub to miejsce do co najmniej {least} mm na odcinku ok. 50 mm", f"make this place at least {least} mm thick over about 50 mm")
    press = pressure(site)
    if press is not None and press * site["area"] > wc.press_limit_n(wedge_area(style, site)):
        return two("pogrub gałąź albo przenieś szew tam, gdzie siła ściska ją mniej", "make the branch thicker or move the seam where the force presses it less")
    side = 17 if proven_shape(style, site) else 24
    return two(f"odsuń rozwidlenie albo zakręt: szew potrzebuje prostego odcinka o równej grubości, ok. {side} mm w każdą stronę", f"move the fork or the bend away: the seam needs a straight stretch of even thickness, about {side} mm to each side")


CANNOT = {
    "splits": ("żeby je wcisnąć, trzeba by siły, która rozparłaby gniazdo", "to push it in would take a force that splits the socket"),
    "thin": ("przekrój jest tu za cienki na płatki", "the section is too thin for petals here"),
    "little flank": ("na boki klina zostałoby tu za mało miejsca", "too little room would be left for the flanks of the wedge here"),
    "two positions": ("para pasowałaby tu w dwóch ustawieniach", "the pair would fit in two positions here"),
    "no petals": ("przekrój nie mieści tu płatków dookoła", "the section has no room for petals all round here"),
    "branch ends": ("gałąź kończy się zaraz za szwem", "the branch ends right behind the seam"),
    "the body still holds together elsewhere": ("na tak dużym przekroju płatki nie rozdzieliły części czysto", "on a section this large the petals did not part the pieces cleanly"),
    "no petals at the skin": ("przekrój nie mieści tu płatków dookoła", "the section has no room for petals all round here"),
}


def wedge_area(style: str, site: Dict[str, Any]) -> float:
    """Section of the core that carries the wedge: in a smooth joint the sepals take their share of the branch."""
    return float(site["area"]) * ((1.0 - 2.0 * wc.INSET / max(site["inscribed"], 4.0 * wc.INSET)) ** 2 if style == "grown_smooth" else 1.0)


def press_limit(style: str, site: Dict[str, Any]) -> int:
    """Pressure along the branch in newtons, rounded down to five."""
    return int(5.0 * math.floor(wc.press_limit_n(wedge_area(style, site)) / 5.0))


def pressure(site: Dict[str, Any]) -> Optional[float]:
    """Mean pressure along the branch in MPa, 0 when it is pulled; None when nobody knows."""
    load = site.get("forces")
    mean = load["pull_mpa"] if load is not None else site.get("traction_mpa")
    return None if mean is None else max(0.0, -float(mean))


# --------------------------------------------------------------------------------------
# Forces in the section
# --------------------------------------------------------------------------------------

def cells_across(field: Optional[Dict[str, Any]], normal: np.ndarray, d: float) -> Optional[float]:
    """How many cells of the calculation lie across a branch of diameter `d`; None without a field."""
    if not field:
        return None
    b = np.asarray(field["bounds"], dtype=np.float64)
    cell = (b[:, 1] - b[:, 0]) / np.asarray(field["grid"])
    return d / max(float((cell * np.sqrt(np.clip(1.0 - np.asarray(normal) ** 2, 0.0, 1.0))).max()), 1e-9)


def forces(field: Optional[Dict[str, Any]], pts: np.ndarray, normal: np.ndarray, d: float, u: np.ndarray, v: np.ndarray) -> Optional[Dict[str, Any]]:
    """Pull and bending in one section from the full stress tensor: only when the grid has at least four cells across the branch, else None.

    `pts` spread evenly over the section, `normal` along the branch, `u`, `v` two directions in the section (all in the world).
    """
    if not field or not field.get("frames") or not len(pts):
        return None
    if (cells_across(field, normal, d) or 0.0) < 4.0:
        return None
    b, grid = np.asarray(field["bounds"], dtype=np.float64), np.asarray(field["grid"])
    rel = (pts - b[:, 0]) / (b[:, 1] - b[:, 0])
    ok = np.all((rel >= 0.0) & (rel < 1.0), 1)
    if int(ok.sum()) < 8:
        return None
    i, j, k = np.floor(rel[ok] * grid).astype(int).T
    q = np.einsum("nij,j->ni", field["dirs"][i, j, k], normal) ** 2
    pull = field["s1"][i, j, k] * q[:, 0] + field["s2"][i, j, k] * q[:, 1] + field["s3"][i, j, k] * q[:, 2]
    p = pts[ok] - pts[ok].mean(0)
    a = np.column_stack([p @ u, p @ v])
    n = float(pull.mean())
    slope, *_rest = np.linalg.lstsq(np.column_stack([a, np.ones(len(a))]), pull, rcond=None)
    bend = float(np.abs(a @ slope[:2]).max())                            # at the edge of the real section: a wide plate bends far from its middle
    return {"pull_mpa": round(n, 3), "bend_mpa": round(bend, 3), "apart": bool(n + bend > APART_MPA), "towards": math.atan2(float(slope[1]), float(slope[0])) if bend > 0.2 * abs(n) + 1e-6 else None}


def pull_line(field: Optional[Dict[str, Any]], pts: np.ndarray, normal: np.ndarray, along: np.ndarray, centre: np.ndarray, width: float) -> Optional[Tuple[float, float]]:
    """(middle, slope per mm) of the pull along a wide section, a straight line as in a bent beam. The grid has to be fine against the width, not against the wall,
    so a wide plate has an answer where `forces` has none. None when unknown or next to nothing."""
    if not field or len(pts) < 30:
        return None
    b, grid = np.asarray(field["bounds"], dtype=np.float64), np.asarray(field["grid"])
    cell = (b[:, 1] - b[:, 0]) / grid
    if width < 8.0 * float((cell * np.abs(along)).max()):
        return None
    rel = (pts - b[:, 0]) / (b[:, 1] - b[:, 0])
    ok = np.all((rel >= 0.0) & (rel < 1.0), 1)
    if int(ok.sum()) < 30:
        return None
    i, j, k = np.floor(rel[ok] * grid).astype(int).T
    s1, s2, s3, d = field["s1"][i, j, k], field["s2"][i, j, k], field["s3"][i, j, k], field["dirs"][i, j, k]
    if field.get("frames"):
        q = np.einsum("nij,j->ni", d, normal) ** 2
        pull = s1 * q[:, 0] + s2 * q[:, 1] + s3 * q[:, 2]
    else:
        pull = np.where(np.abs(s1) >= np.abs(s3), s1, s3) * (d @ normal) ** 2
    solid = field["vm"][field["vm"] > 0.0]
    if not solid.size or float(np.percentile(np.abs(pull), 90)) < 0.04 * float(np.percentile(solid, 95)):
        return None
    slope, middle = np.polyfit((pts[ok] - centre) @ along, pull, 1)
    return float(middle), float(slope)


# --------------------------------------------------------------------------------------
# The frame of the seam on the branch
# --------------------------------------------------------------------------------------

def _crop(body: mf.Manifold, at: np.ndarray, r: float) -> mf.Manifold:
    return body ^ mf.Manifold.cube([2.0 * r] * 3, True).translate(np.asarray(at, dtype=np.float64).tolist())


def _nearest(man: mf.Manifold, z: float, near: np.ndarray) -> Optional[Tuple[mf.CrossSection, np.ndarray, float]]:
    """(outline, its middle, area) of the piece of the section nearest to `near`."""
    best = None
    comps = man.slice(float(z)).decompose()
    if len(comps) > 1:
        dot = mf.CrossSection.circle(0.4, 12).translate([float(v) for v in near])
        comps = [q for q in comps if float((q ^ dot).area()) > 0.2 * float(dot.area())] or comps
    for q in comps:
        area = float(q.area())
        if area < 2.0:
            continue
        loops = [np.asarray(p, dtype=np.float64) for p in q.to_polygons() if len(p) > 2]
        ring = max(loops, key=lambda p: abs(float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1)))))
        nxt = np.roll(ring, -1, 0)
        cr = ring[:, 0] * nxt[:, 1] - nxt[:, 0] * ring[:, 1]
        c = ((ring + nxt) * cr[:, None]).sum(0) / (3.0 * cr.sum()) if abs(cr.sum()) > 1e-9 else ring.mean(0)
        far = float(np.linalg.norm(c - near))
        if best is None or far < best[0]:
            best = (far, q, c, area)
    return None if best is None else best[1:]


def _seat(body: mf.Manifold, q: np.ndarray, z: np.ndarray, r: float, x: Optional[np.ndarray], follow: bool, side: Optional[np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    """Point and direction moved onto the axis of the branch. `side`: a direction the axis must stay square to (a common way in from the side)."""
    check_cancelled()
    for _k in range(4 if follow else 1):
        if side is not None:
            z = z - float(z @ side) * side
            if float(np.linalg.norm(z)) < 0.35:
                raise NoPlace("kierunek wsuwania biegnie wzdłuż gałęzi, a ten szew wchodzi z boku", "the way in runs along the branch and this seam goes in from the side")
            z = z / np.linalg.norm(z)
        m = gs.frame(q, z, x)
        loc = body.transform(m.tolist())
        got = [_nearest(loc, h, np.zeros(2)) for h in ((-r, 0.0, r) if follow else (0.0,))]
        if any(g is None for g in got):
            raise NoPlace("gałąź jest w tym miejscu za krótka", "the branch is too short here")
        back = m[:, :3].T
        mid = got[1] if follow else got[0]
        q = q + back @ np.array([*mid[1], 0.0])
        if not follow:
            break
        step = back @ np.array([*(got[2][1] - got[0][1]), 2.0 * r])
        new = step / np.linalg.norm(step)
        if float(new @ z) > 0.99999 and np.linalg.norm(mid[1]) < 0.05:
            break
        z = new
    if side is not None:
        z = z - float(z @ side) * side
        z = z / np.linalg.norm(z)
    return q, z


def _stretch(loc: mf.Manifold, sec: gs.Section, z0: float, z1: float, petals: bool, hollow: bool) -> Optional[Dict[str, str]]:
    """Is the branch between z0 and z1 one simple stretch: no fork, no hole, no sudden change, no sharp bend."""
    grown = mf.CrossSection([sec.outline]).offset(1.0)
    lo, hi = sec.outline.min(0) - gs.pad_of(sec) + 0.7, sec.outline.max(0) + gs.pad_of(sec) - 0.7
    full = abs(float(mf.CrossSection([sec.outline]).area()))
    for z in np.linspace(z0, z1, max(5, int(math.ceil((z1 - z0) / 4.0)) + 1)):
        near = _nearest(loc, z, sec.centre)
        if near is None:
            return two("szew sięgałby poza koniec gałęzi", "the seam would reach beyond the end of the branch")
        comp, c, area = near
        b = np.asarray(comp.bounds(), dtype=np.float64)
        if np.any(b[:2] < lo) or np.any(b[2:] > hi):
            return two("gałąź rozchodzi się za blisko szwu", "the branch spreads too close to the seam")
        if hollow and len(comp.to_polygons()) < 2:
            return two("rura jest w tym miejscu zamknięta", "the tube is closed here")
        filled = sum(abs(float(mf.CrossSection([p]).area())) for p in comp.to_polygons()[:1]) if not hollow else area
        if not hollow and area < 0.94 * filled:
            return two("w tym miejscu jest otwór", "there is a hole in this place")
        ratio = area / max(sec.area, 1e-9)
        if not 0.55 < ratio < 1.8:
            return two("gałąź za szybko zmienia grubość", "the branch changes its thickness too fast")
        if petals and float(np.linalg.norm(c - _nearest(loc, 0.0, sec.centre)[1])) > 0.20 * sec.d + 0.4:
            return two("gałąź jest w tym miejscu za mocno wygięta", "the branch bends too much here")
        others = [q for q in (loc.slice(float(z)) ^ grown).decompose() if float(q.area()) > 0.06 * full]
        if len(others) > 1:
            return two("rozwidlenie jest za blisko szwu", "a fork is too close to the seam")
    return None


def _build(style: str, sec: gs.Section, way: Dict[str, Any], kind: str, towards: Optional[np.ndarray], pull: Optional[float], about: Optional[np.ndarray] = None, line: Any = None, quiet: bool = False, least: int = 0) -> Any:
    style = plain(style)
    if quiet:
        return gs.hidden(sec, style, pull, way.get("lead") if way["kind"] == "screw" else None, about)
    if style == "grown_calyx":
        return gs.crown(sec) if kind == "tube" else gs.calyx(sec, pull)
    if way["kind"] == "screw":
        return gs.together_bud(sec, about, way["lead"])
    if style in ("grown_bud", "grown_liana"):
        n = 2 if style == "grown_liana" else int(np.clip(round(sec.perimeter / 23.0), 3, 5))
        return gs.Petals(sec, n, (0.70 if n == 2 else 0.56 if n == 3 else 0.50) * sec.d, lead=gs.LEAD * (sec.d if sec.long <= ROUND * sec.short else 0.5 * (sec.d + sec.long)), phase=(pull or 0.0) + math.pi / n)      # on an oval the twist is measured further out, else its petals would lie flat
    return gs.suture(sec, towards=towards, together=way["kind"] == "side", plate=kind == "plate", pull=line, least=least)


def _half(style: str, site: Dict[str, Any]) -> float:
    """How far the seam reaches along the branch to each side, known before it is built."""
    d, kind = site["inscribed"], site["kind"]
    if style in site.get("need", {}):
        return site["need"][style]
    if site.get("click") and style in wc.CLICKS:
        if not proven_shape(style, site):
            return 1.20 * wf.tallest(min(d, site["thick"])) * site.get("scale", 1.0) + 7.6
        return 14.8 + 0.06 * d                                            # sepals and the way the wedge may still go: a little more on a thick branch
    style = plain(style)
    if site.get("quiet") and style in gs.HIDDEN:
        return (gs.HIDDEN[style][1] + gs.HIDDEN_DOME) * d + 1.5
    if style == "grown_calyx":
        return (0.20 * site["short"] if kind == "tube" else (0.56 if d < 10.0 else 0.50) * d) + 1.5
    if style == "grown_bud":
        return (0.56 if round(site.get("perimeter", 3.0 * 23.0) / 23.0) <= 3 else 0.50) * d + 1.5
    if style == "grown_liana":
        return 0.70 * d + 1.5
    head = float(np.clip(1.6 * d, 7.0, 16.0)) if kind == "plate" else min(0.38 * site["long"], max(9.0, 1.1 * min(d, 14.0)))
    if int(round((site["long"] - 0.30 * head) / (2.05 * head))) > gs.MOST_LOBES and not site.get("even"):
        return 0.30 * site["long"] / gs.few_lobes(site["long"], d) + 2.0
    return 0.86 * head + (0.0 if kind == "plate" else 0.05 * d)


def set_seam(body: mf.Manifold, site: Dict[str, Any], centre: np.ndarray, style: str, way: Dict[str, Any], taken: Sequence[np.ndarray] = (), rot: Optional[np.ndarray] = None,
             towards: Optional[np.ndarray] = None, shifts: Sequence[float] = SHIFTS) -> Dict[str, Any]:
    """`_set_seam`; a joint drawn for its own section comes lower where the straight stretch is short."""
    if not (site.get("click") and style in wc.CLICKS) or proven_shape(style, site):
        return _set_seam(body, site, centre, style, way, taken, rot, towards, shifts)
    for scale in SCALES:
        site["scale"] = scale
        try:
            return _set_seam(body, site, centre, style, way, taken, rot, towards, shifts)
        except NoPlace:
            if scale == SCALES[-1]:
                raise
    raise AssertionError


def _set_seam(body: mf.Manifold, site: Dict[str, Any], centre: np.ndarray, style: str, way: Dict[str, Any], taken: Sequence[np.ndarray] = (), rot: Optional[np.ndarray] = None,
             towards: Optional[np.ndarray] = None, shifts: Sequence[float] = SHIFTS) -> Dict[str, Any]:
    """A place for the seam `style` on this branch, or `NoPlace`. Nothing is cut and the seam itself is not built yet: `grow` does that.

    `way`: {"kind": "own"} the seam brings its own motion; {"kind": "side", "direction": d} a straight slide shared with other places;
    {"kind": "up"} straight along the normal of the cut, shared too; {"kind": "screw", "point": (u, v), "lead": mm} turned in together round a common axis. `taken`: world boxes of finished seams, `rot`: world -> cut.
    `towards`: the way in of a suture asked for by the user, in the frame of the cut.
    """
    check_cancelled()
    d, kind = site["inscribed"], site["kind"]
    outer = d if kind != "tube" else site["short"]
    side = np.asarray(way["direction"], dtype=np.float64) if way["kind"] == "side" else None
    up = way["kind"] in ("up", "screw")
    lean = np.array([*site["lean"], 1.0])
    slim = kind in ("rod", "tube") and site["long"] <= 2.2 * site["short"]      # a thick block has no axis of its own to follow
    z = np.array([0.0, 0.0, 1.0]) if up else (lean / np.linalg.norm(lean) if slim and float(np.linalg.norm(site["lean"])) < 2.0 else np.asarray(site["normal"], dtype=np.float64))
    if towards is not None:                                            # a wish of the user: the branch direction has to be square to it
        side = np.asarray(towards, dtype=np.float64)
        side = side / np.linalg.norm(side)
    half = _half(style, site)
    petals = style != "grown_suture"
    key = (petals, up, None if side is None else tuple(np.round(side, 3)))
    known = site.setdefault("known", {})
    if key in known and known[key][0] <= half + 0.1:                    # the same stretch has been found too short already
        raise NoPlace(known[key][1]["pl"], known[key][1]["en"])
    if side is not None and towards is None and slim:                   # no straight stretch at all: no direction will help
        for k, (short, why_not) in known.items():
            if k[2] is None and not k[1] and k[0] == petals and short <= half + 0.1:
                raise NoPlace(why_not["pl"], why_not["en"])
    if "crop" not in site:
        site["crop"] = _crop(body, centre, 0.75 * float(np.hypot(site["long"], site["short"])) + 0.75 * outer + 42.0)
    crop, reason, shape = site["crop"], None, True
    turned, best = style in ("grown_bud", "grown_liana") and not up, None
    for off in shifts:
        below, above = site.get("room", (math.inf, math.inf))
        if abs(off) > site.get("stay", math.inf) or half - off - 1.0 > below or half + off - 1.0 > above:      # the part would outgrow the bed
            continue
        try:
            q, axis = _seat(crop, np.asarray(centre, dtype=np.float64) + off * z, z, 0.40 * outer, side, slim and not up, side)
            if float(axis[2]) < 0.45:
                raise NoPlace("gałąź biegnie prawie wzdłuż płaszczyzny cięcia", "the branch runs almost along the plane of the cut")
            m = gs.frame(q, axis, side)
            loc = crop.transform(m.tolist())
            sec = gs.section_at(loc, 0.0, step=0.5 if d < 14.0 else 0.9)
            if site.get("click") and style in wc.CLICKS and not proven_shape(style, site):
                sec.more = wf.MORE
            if min(sec.d, sec.short) < 0.8 * min(outer, site["short"]):
                raise NoPlace("gałąź jest tu cieńsza niż w miejscu cięcia", "the branch is thinner here than at the cut")
            if not 0.6 < sec.area / max(site["area"], 1e-9) < 1.5:
                raise NoPlace("w poprzek gałęzi przekrój jest tu zupełnie inny niż w płaszczyźnie cięcia", "across the branch the section is quite different here from the one in the plane of the cut")
            bad = _stretch(loc, sec, -half - 1.0, half + 1.0, petals, kind == "tube")
            if bad:
                raise NoPlace(bad["pl"], bad["en"])
            pull = None
            load = site.get("forces")
            if load and load.get("towards") is not None:                # the same direction seen in the frame of the seam
                e = m[:, :3] @ np.array([math.cos(load["towards"]), math.sin(load["towards"]), 0.0])
                pull = math.atan2(e[1], e[0])
            slide = np.array([1.0, 0.0]) if side is not None else np.array([math.cos(pull), math.sin(pull)]) if pull is not None and slim else None
            if rot is not None and len(taken):
                world = _world_box(m, sec, half, rot)
                if any(np.all(world[:3] < t[3:]) and np.all(t[:3] < world[3:]) for t in taken):
                    shape = False
                    raise NoPlace("zaraz obok jest inny szew", "another seam is right next to it")
            about = (m[:, :3] @ np.array([*way["point"], 0.0]) + m[:, 3])[:2] if way["kind"] == "screw" else None
            spot = {"m": m, "seam": None, "style": style, "way": way, "least": -1 if site.get("even") else 0, "quiet": bool(site.get("quiet")) and plain(style) in gs.HIDDEN, "click": bool(site.get("click")) and style in wc.CLICKS, "own_shape": not proven_shape(style, site), "scale": site.get("scale", 1.0), "room": float(site.get("extra_room", 0.0)), "about": about, "line": _line_in(m, site), "off": off, "kind": kind, "slide": slide, "pull": pull, "half": half, "wide": 0.75 * float(np.hypot(site["long"], site["short"])) + 60.0}
            oval = sec.long / max(sec.short, 1e-6)
            if not turned or oval <= ROUND:
                return spot
            if best is None or oval < best[0] - 0.08:
                best = (oval, spot)
        except NoPlace as exc:
            reason = reason or exc.why
        except gs.CannotGrow:
            reason = reason or two("w tym miejscu przekrój jest zbyt nieregularny", "the section is too irregular here")
    if best is not None:
        return best[1]
    if reason is None:
        raise NoPlace("z płatkami w tym miejscu część nie zmieściłaby się na stole", "with petals in this place the part would not fit the bed")
    if shape and len(shifts) == len(SHIFTS):                             # the branch itself has no room; a neighbouring seam may matter less next time
        known[key] = (half, reason)
    raise NoPlace(reason["pl"], reason["en"])


def _line_in(m: np.ndarray, site: Dict[str, Any]) -> Any:
    """The pull along a wide place as a function of points of the seam: 1 where it is pulled most, 0.5 where nothing happens, 0 where it is pressed as much."""
    if site.get("pull_line") is None:
        return None
    middle, slope = site["pull_line"]
    e, c = m[:2, :3] @ np.array([*site["along"], 0.0]), (m[:, :3] @ np.array([*site["centre"], 0.0]) + m[:, 3])[:2]
    most = max(abs(middle + sign * slope * 0.5 * site["long"]) for sign in (-1.0, 1.0))
    return lambda p: 0.5 + 0.5 * (middle + slope * ((np.asarray(p) - c) @ e)) / max(most, 1e-12)


def make_seam(body: mf.Manifold, spot: Dict[str, Any]) -> None:
    """The seam itself, on the exact section of the place."""
    back = gs.inverse(spot["m"])
    loc = _crop(body, back[:, 3], spot["wide"]).transform(spot["m"].tolist())
    sec = gs.section_at(loc, 0.0)
    if spot.get("own_shape") and spot.get("click"):
        sec.more = wf.MORE
    if spot.get("click"):
        bad = _stretch(loc, sec, -spot["half"] - 1.0, spot["half"] + 1.0, True, False)
        if bad:
            raise NoPlace(bad["pl"], bad["en"])
        try:
            if spot.get("own_shape"):
                for scale in [q for q in SCALES if q <= spot["scale"] + 1e-6]:      # lower petals bend less with the branch
                    try:
                        _soft_joint(loc, sec, spot, scale)
                        return
                    except gs.CannotGrow as exc:
                        if str(exc) != "bent" or scale == SCALES[-1]:
                            raise
            spot["seam"], spot["added"] = wc.build(loc, sec, spot["room"], smooth=spot["style"] == "grown_smooth")
        except gs.CannotGrow as exc:
            if str(exc) in CANNOT:
                raise NoPlace(*CANNOT[str(exc)]) from exc
            if str(exc) != "bent":                                       # the truth, not the most frequent reason
                raise NoPlace("programowi nie udało się ułożyć płatków w tym przekroju", "the program did not manage to lay petals in this section") from exc
            raise NoPlace("gałąź jest w tym miejscu za mocno wygięta albo za szybko zmienia grubość, a działki zsuwają się prosto", "the branch bends or changes its thickness too much here, and sepals slide straight") from exc
        return
    seam = _build(spot["style"], sec, spot["way"], spot["kind"], spot["slide"], spot["pull"], spot.get("about"), spot.get("line"), bool(spot.get("quiet")), spot.get("least", 0))
    def too_long(q: Any) -> Optional[Dict[str, str]]:                    # longer than foreseen: is the branch still simple there
        if q.span[1] <= spot["half"] + 2.0 and q.span[0] >= -spot["half"] - 2.0:
            return None
        return _stretch(loc, sec, q.span[0] - 1.0, q.span[1] + 1.0, spot["style"] != "grown_suture", spot["kind"] == "tube")

    spot["uneven"] = bool(getattr(seam, "uneven", False))
    bad = too_long(seam)
    while bad and spot["style"] == "grown_suture" and seam.uneven and seam.lobes < seam.most:      # one lobe more makes all of them lower
        seam = _build(spot["style"], sec, spot["way"], spot["kind"], spot["slide"], spot["pull"], None, spot.get("line"), False, seam.lobes + 1)
        bad = too_long(seam)
    if bad:
        spot["half"] = max(-seam.span[0], seam.span[1])
        raise Longer(bad["pl"], bad["en"])
    spot["seam"] = seam


LONG_S = 60.0                                                # seconds for the layouts of one joint; then the best one so far stays
SOFTER = 1.3                                                 # how much rounder, when the finished joint measured worse than the round calyx


def _give_back() -> None:
    """Hand the memory of bodies that are gone back to the system. The C library on Linux keeps it, some 400 MB after every joint, and a stool with six joints once filled 4 GB (2027-01-01)."""
    if not sys.platform.startswith("linux"):
        return
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (AttributeError, OSError):                                    # another C library: it has no such call
        pass


def _soft_joint(loc: mf.Manifold, sec: gs.Section, spot: Dict[str, Any], scale: float) -> None:
    """Build the joint, cut it, measure its surface, and take the next layout of petals or round it further until it is as good as the round calyx of 27 mm; the best try stays, with its measure in `spot["soft"]`."""
    from biotopo.print3d import seam_softness

    best, smooth, done, began = None, spot["style"] == "grown_smooth", 0, time.monotonic()
    if not spot.get("measure", True):
        spot["seam"], spot["added"] = wf.build(loc, sec, spot["room"], smooth, scale, 1.0, spot["pull"])
        return
    tries: List[Tuple[float, Any]] = [(1.0, None)]
    while tries:
        more, known = tries.pop(0)
        report_progress(f"Dopasowuję płatki do przekroju {sec.long:.0f}×{sec.short:.0f} mm, próba {done + 1}…", f"Fitting petals to the section of {sec.long:.0f}×{sec.short:.0f} mm, try {done + 1}…")
        try:
            seam, added = wf.build(loc, sec, spot["room"], smooth, scale, more, spot["pull"], known)
            up, low = gs.cut(loc if added is None else loc + added, seam, wc.SEAT)
            got = {**seam_softness.measure(up, low, seam), **seam_softness.details(up, low, seam), **({} if added is None else {"step": max(0.0, seam_softness.ledge(loc, loc + added, seam))})}
        except gs.CannotGrow:
            if best is None and not tries:
                raise
            continue
        up = low = None
        _give_back()
        short = seam_softness.shortfall(got)
        worse = sum(short.values())
        if best is None:                                                 # the first one: now the other layouts are known, and how the same one looks rounder
            tries = [(1.0, q) for q in seam.ranked[1:3]] + [(SOFTER, seam.chosen)] + [(1.0, q) for q in seam.ranked[3:]]
        if best is None or worse < best[0]:
            best = (worse, seam, added, {**got, **({"short": short} if short else {})})
        done += 1
        if worse == 0.0 or done >= 3 and best[0] < 0.3 or time.monotonic() - began > LONG_S:                  # a hair's breadth short of it after three layouts: another one is not worth the wait
            break
    if wf.push_n(best[1].areas["flanks"]) > wc.press_limit_n(100.0 * best[1].areas["cut"]):
        raise gs.CannotGrow("splits")                                    # what has to be pushed harder than the socket bears is no joint that clicks
    spot["seam"], spot["added"], spot["soft"] = best[1], best[2], {**best[3], "ok": best[0] == 0.0}


def _world_box(m: np.ndarray, sec: gs.Section, half: float, rot: np.ndarray) -> np.ndarray:
    lo, hi = np.array([*sec.outline.min(0), -half]), np.array([*sec.outline.max(0), half])
    corners = np.array([[(lo, hi)[i][0], (lo, hi)[j][1], (lo, hi)[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)])
    back = gs.inverse(m)
    p = (corners @ back[:, :3].T + back[:, 3]) @ rot
    return np.concatenate([p.min(0), p.max(0)])


# --------------------------------------------------------------------------------------
# Into the solids
# --------------------------------------------------------------------------------------

def grow(body: mf.Manifold, site: Dict[str, Any], plane: np.ndarray, spot: Dict[str, Any], clearance: float) -> Dict[str, Any]:
    """Tools of the seam in the frame of the cut. `plane`: points of the flat cut on the skin of the branch; the tool has to reach over them,
    because the seam may lie a little higher or lower."""
    if spot["seam"] is None:
        make_seam(body, spot)
    m, seam = spot["m"], spot["seam"]
    sec = seam.sec
    low = float(gs.rises(seam))
    if low < -2e-3:
        raise NoPlace("na tym przekroju kształt szwu zahaczałby przy składaniu", "on this section the shape of the seam would catch during assembly")
    flat = plane @ m[:, :3].T + m[:, 3]
    h = flat[:, 2]
    pad = gs.pad_of(sec) - 0.5
    if np.any(flat[:, :2].min(0) < sec.outline.min(0) - pad) or np.any(flat[:, :2].max(0) > sec.outline.max(0) + pad):
        raise NoPlace("gałąź odchodzi w bok między cięciem a szwem", "the branch runs off to the side between the cut and the seam")
    reach = (min(seam.span[0], float(h.min())) - 2.0, max(seam.span[1], float(h.max())) + 2.0)
    r = 0.5 * float(np.hypot(sec.long, sec.short)) + 14.0 + max(-reach[0], reach[1])
    back = gs.inverse(m)
    loc = _crop(body, back[:, 3], 1.8 * r).transform(m.tolist())
    wall = site["thick"] if site["kind"] == "tube" else 10.0
    t = gs.tools(loc, seam, clearance, lip=min(gs.LIP, 0.22 * wall), reach=reach)
    into = back.tolist()
    # The branch in the box is taken from the body itself, in its own frame: its skin is then the same to the last bit and joins the flat halves without slivers.
    room = t.room ^ mf.Manifold.cube([4000.0, 4000.0, t.hi[2] - t.lo[2] - 2.0], True).translate([0.0, 0.0, 0.5 * (t.hi[2] + t.lo[2])])
    zone = body ^ room.transform(into)
    not_up, not_low = t.not_up.transform(into), t.not_low.transform(into)
    lost = float(zone.volume()) - float((zone - not_up).volume()) - float((zone - not_low).volume())
    at = lambda man: np.asarray(man.bounding_box(), dtype=np.float64).reshape(2, 3).mean(0)      # noqa: E731
    pts = []
    for mark in (t.probe_low, t.probe_up):                               # the deepest place of the branch just beyond the seam
        z = float(at(mark)[2])
        comps = mark.slice(z).decompose()
        s = gs.Section(max(comps, key=lambda q: float(q.area())), 0.5, 2.0) if site["kind"] != "tube" else None
        if s is not None:
            p = np.array([*s.centre, z])
        else:                                                            # in the wall of a tube
            loops = [np.asarray(q, dtype=np.float64) for q in comps[0].to_polygons()]
            ring = max(loops, key=lambda q: float(np.ptp(q[:, 0])))
            inner = min(loops, key=lambda q: float(np.ptp(q[:, 0])))
            a = ring[0]
            p = np.array([*(0.5 * (a + inner[int(np.argmin(np.linalg.norm(inner - a, axis=1)))])), z])
        pts.append(back[:, :3] @ p + back[:, 3])
    ring3 = np.vstack([np.column_stack([sec.outline[:: max(1, len(sec.outline) // 16)], np.full(len(sec.outline[:: max(1, len(sec.outline) // 16)]), z)]) for z in (seam.span[0], 0.0, seam.span[1])])
    return {"not_up": not_up, "not_low": not_low, "zone": zone, "gap_mm3": max(0.0, lost), "below": pts[0], "above": pts[1],
            "skin": ring3 @ back[:, :3].T + back[:, 3], "alone_in_box": t.alone, "centre": back[:, 3] + back[:, :3] @ np.array([*sec.centre, 0.0]), "axis": back[:, 2]}


def swell(body: mf.Manifold, spot: Dict[str, Any]) -> Optional[mf.Manifold]:
    """What the swelling round the seam adds to the branch, in the frame of the cut; None where there is no room or no reason for it."""
    if spot["seam"] is None:
        make_seam(body, spot)
    m, seam = spot["m"], spot["seam"]
    back = gs.inverse(m)
    if spot.get("click"):                                                # the sepals are part of the joint, nobody has to ask for them
        return spot["added"].transform(back.tolist()) if spot["added"] is not None else None
    if spot["kind"] != "rod" or seam.sec.d < 10.0:
        return None
    r = 3.2 * seam.sec.d + seam.span[1] + 20.0
    loc = _crop(body, back[:, 3], r).transform(m.tolist())
    span = 1.4 * seam.sec.d
    zs = np.linspace(seam.span[0] - span, seam.span[1] + span, 7)
    base = _nearest(loc, 0.0, seam.sec.centre)
    for z in zs:                                                         # another branch close by, or the end of this one
        got = _nearest(loc, float(z), seam.sec.centre)
        if got is None or not 0.5 < got[2] / base[2] < 2.0:
            return None
        if len([q for q in (loc.slice(float(z)) ^ mf.CrossSection([seam.sec.outline]).offset(5.0)).decompose() if float(q.area()) > 2.0]) > 1:
            return None
    try:
        more = gs.flare(loc, seam, float(np.clip(0.07 * seam.sec.d, 1.0, 1.8)))
    except gs.CannotGrow:
        return None
    return more.transform(back.tolist())


# --------------------------------------------------------------------------------------
# Several places with one way in
# --------------------------------------------------------------------------------------

def ways(sites: Sequence[Dict[str, Any]], others: Sequence[Dict[str, Any]], reach: float, fits: Any = None) -> List[Dict[str, Any]]:
    """Common ways for parts that meet in several places: from the side (best first), then straight along the normal of the cut.

    From the side only where no place has to pass over another one: lobes stand out above the cut and would hit the neighbour.
    `fits(site, way)`: is there a place for a suture on this branch; asked once for a direction that is free.
    """
    cand: List[np.ndarray] = []
    for s in sorted(sites, key=lambda q: -q["area"]):
        if grown_fits("grown_suture", s, False) is not None:
            continue
        f = np.array([-s["along"][1], s["along"][0]])
        slim = s["long"] <= 1.6 * s["short"]
        for a in np.radians((0, 180, 90, 270, 30, 210, 60, 240, 120, 300, 150, 330) if slim else (0, 180, 15, 195, -15, 165)):
            e = np.array([f[0] * math.cos(a) - f[1] * math.sin(a), f[0] * math.sin(a) + f[1] * math.cos(a)])
            if all(float(e @ c) < 0.97 for c in cand):
                cand.append(e)
    every = [*sites, *others]
    rough = {id(s): s["comp"].offset(1.0).simplify(0.4) for s in every}

    def free(e: np.ndarray) -> bool:
        for s in sites:
            track = mf.CrossSection.batch_hull([rough[id(s)], rough[id(s)].translate((-e * reach).tolist())])
            if any(float((track ^ rough[id(o)]).area()) > 2.0 for o in every if o is not s):
                return False
        return True

    def served(e: np.ndarray) -> float:
        """Area of the places that can take a suture with this way in."""
        return sum(s["area"] for s in sites if side_fits(s, e) is None)

    if not cand:
        return [{"kind": "up"}]
    good = sorted((e for e in cand if served(e) > 0.0), key=lambda e: -round(served(e), 0))
    picked, asked, missed = [], False, 0
    for e in good:
        if missed == 4:                                                 # four free directions without a single place: a fifth will not help
            break
        if free(e):
            way = {"kind": "side", "direction": np.array([e[0], e[1], 0.0])}
            if fits is not None and not asked:                         # first in the natural frame of every branch, whatever the direction
                asked = True
                for s in sites:
                    if grown_fits("grown_suture", s, False) is None and s["long"] <= 2.2 * s["short"]:
                        fits(s, {"kind": "own"})
            if fits is not None and not any(side_fits(s, e) is None and fits(s, way) for s in sites):
                missed += 1
                continue
            picked.append(way)
            if len(picked) == 3:
                break
    return picked + [{"kind": "up"}]


def common_turn(sites: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Round branches that stand about an axis, like the legs of a stand, can be turned in together: {"kind": "screw", ...} or None."""
    if not 2 <= len(sites) <= 6 or any(grown_fits("grown_bud", s, True) is not None for s in sites):
        return None
    at = np.array([s["centre"] for s in sites])
    middle = 0.5 * (at.max(0) + at.min(0)) if len(sites) == 2 else _round_centre(at)
    far = np.linalg.norm(at - middle, axis=1)
    d = max(s["inscribed"] for s in sites)
    if float(far.min()) < 0.45 * float(far.max()) or float(far.min()) < 0.8 * d or float(far.max()) > 5.0 * d:      # a branch in the middle would only spin; far out the turn is lost
        return None
    return {"kind": "screw", "point": middle, "lead": 2.0 * math.pi * float(far.max()) / gs.COMMON_LEAN}


def _round_centre(at: np.ndarray) -> np.ndarray:
    """Middle of the circle that passes closest to the points; the plain middle when they lie nearly in a row."""
    mean = at.mean(0)
    p = at - mean
    a = np.column_stack([2.0 * p, np.ones(len(p))])
    if np.linalg.svd(p, compute_uv=False)[-1] < 0.25 * np.linalg.svd(p, compute_uv=False)[0]:
        return mean
    c = np.linalg.lstsq(a, (p ** 2).sum(1), rcond=None)[0][:2]
    return mean + c if float(np.linalg.norm(c)) < 0.6 * float(np.linalg.norm(p, axis=1).max()) else mean


def side_fits(site: Dict[str, Any], e: np.ndarray) -> Optional[Dict[str, str]]:
    """Can a suture in this place be slid in along `e` (in the plane of the cut)."""
    bad = grown_fits("grown_suture", site, False)
    if bad:
        return bad
    across = np.array([-site["along"][1], site["along"][0]])
    if site["long"] > 1.6 * site["short"] and abs(float(across @ e[:2])) < 0.88:
        return two("wspólny kierunek wsuwania biegnie tu wzdłuż płyty, a nie w poprzek", "the common way in runs along the plate here and not across it")
    return None


def joint_motion(seams: Sequence[Dict[str, Any]], upper_moves: bool) -> Optional[Dict[str, Any]]:
    """One motion for all given seams, in the frame of the cut; None when they do not share one."""
    got = [{**s["seam"].motion.described(s["m"], upper_moves), **({"from_side": True} if s["style"] == "grown_suture" else {})} for s in seams]
    if len(got) == 1:
        return got[0]
    if all(g["kind"] == "screw" for g in got):                            # one turn round a common axis
        one = max(got, key=lambda g: g["reach_mm"])
        same = all(abs(g["lead_mm"] - one["lead_mm"]) < 1e-6 and float(np.dot(g["axis"], one["axis"])) > 0.999995 and
                   float(np.linalg.norm(np.cross(np.asarray(g["axis_point_mm"]) - one["axis_point_mm"], one["axis"]))) < 0.01 for g in got)
        travel = max(g["travel_mm"] for g in got)
        return {**one, "travel_mm": travel, "turn_deg": round(360.0 * travel / one["lead_mm"], 0)} if same else None
    if any(g["kind"] != "straight" for g in got) or any(float(np.dot(got[0]["direction"], g["direction"])) < 0.999995 for g in got):
        return None
    return {"kind": "straight", "direction": got[0]["direction"], "travel_mm": max(g["travel_mm"] for g in got), "reach_mm": max(g["reach_mm"] for g in got), "seats_mm": [g["seat_mm"] for g in got],
            **({"from_side": True} if any(g.get("from_side") for g in got) else {})}


def in_world(motion: Dict[str, Any], back: np.ndarray) -> Dict[str, Any]:
    """The motion in the frame of the model (`back`: cut -> world, a rotation)."""
    out = dict(motion)
    for k in ("direction", "axis", "axis_point_mm", "seat_mm"):
        if k in out:
            out[k] = [round(float(x), 6) for x in back @ np.asarray(out[k], dtype=np.float64)]
    if "seats_mm" in out:
        out["seats_mm"] = [[round(float(x), 4) for x in back @ np.asarray(q, dtype=np.float64)] for q in out["seats_mm"]]
    return out


"""Will the grid show this form? Plates and bars thinner than its cells come out with holes, openwork on a coarse grid comes out frayed.

`finish_notices` says it with the cure as a ready patch; `smooth_unless_asked` gives large forms from an AI a smooth,
continuous skin like that of a bone, unless openwork was asked for or the grid can really show it.
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from biotopo.models import BionicSpec, OrganicStroke
from biotopo.notices import below, names, notice, pl_num

logger = logging.getLogger(__name__)

PLATE_CELLS, BAR_CELLS = 1.5, 1.8                                 # thinnest plate and bar that come out whole
TORN_PLATE, TORN_BAR, TORN_BAR_ROUGH = 1.15, 1.25, 1.75           # below that they come out in pieces: a plate of 1.0 cell lost half of itself, of 1.15 nothing; a bar of 1.2 cells had gaps, tips of 1.33 none (1.56 and 1.8 without `even_smoothing`)
CORE_CELLS = 6.0                                                 # a hollow inside needs two cells of wall, two of room and two of wall
HOLLOW_CORES = ("avian_pneumatic", "hollow_shell", "trabecular_bone", "tpms_minimal", "cellular_spinodoid", "micro_truss", "fgm_field", "fractal_vascular")
FRAYED_FACE = 0.25                                               # thin members with this much of the visible surface: the whole form looks frayed, so the inside is filled; below it a notice names them
OPENWORK_CELLS, FRAYED_CELLS = 8.0, 4.0                          # a member that carries a pattern well; below the second number it frays
_HOLLOW_ASKED = re.compile(r"pust(y|a|e|ą|ego|ym)\b|wydr[aą][zż]|hollow|beleczk|trabecul|gyroid|giroid|tpms|spinodo", re.I)
_ASKED = re.compile(r"a[zż]ur|openwork|lattice|gyroid|giroid|voronoi|krat(a|owni)|plaster miodu|honeycomb|perforow|perforat|membran|schwarz|tpms|siatkow|mesh pattern|dziurkow", re.I)


def thickness_of(st: OrganicStroke) -> Optional[Tuple[float, float]]:
    """(thinnest measure in mm, cells needed) of a stroke, None when it has none."""
    if st.kind == "cutout":
        return None
    if st.kind in ("shell", "wall"):
        t = (st.shell_data if st.kind == "shell" else st.wall_data) or {}
        v = t.get("thickness_mm") or st.thickness_start
        return (float(v), PLATE_CELLS) if v else None
    if st.kind == "plate":
        own = [v for v in (st.thickness_start, st.thickness_end) if v is not None]
        return (float(min(own)) if own else 2.0 * min(st.radius_start, st.radius_end) * st.flatten_z, PLATE_CELLS)
    if st.kind == "ring":
        return 2.0 * float(st.radius_end) * min(1.0, st.flatten_y, st.flatten_z), BAR_CELLS
    own = [v for v in (st.thickness_start, st.thickness_end, st.width_start, st.width_end) if v is not None]
    return (float(min(own)) if own else 2.0 * min(st.radius_start, st.radius_end) * min(1.0, st.flatten_y, st.flatten_z), BAR_CELLS)


def too_thin(spec: BionicSpec, voxel_mm: float) -> List[Tuple[OrganicStroke, float, float]]:
    """(stroke, its thickness, thickness needed on this grid)."""
    from biotopo.engine.thin_skin import thin_sheets

    if thin_sheets(spec):                                             # such a building is drawn without this grid, at its real thickness
        return []
    out = []
    for st in spec.strokes:
        t = thickness_of(st)
        if t is not None and t[0] < t[1] * voxel_mm * 0.999:
            out.append((st, t[0], t[1] * voxel_mm))
    return out


def _real(mm: float, scale: float) -> str:
    v = mm * scale
    return f"{v:.0f}" if v >= 10.0 else f"{v:.2g}"


def whole_on_the_grid(spec: BionicSpec) -> Tuple[BionicSpec, Optional[Tuple[str, str]]]:
    """Plates and bars that this grid would tear to pieces, raised to the thinnest that comes out whole, and one sentence that says so.

    Only for forms that cannot take the way of thin sheets (`thin_skin.thin_sheets`, there every thickness is real). The project itself
    changes, so the mass and the check are those of the thicker part. What is only a little too thin stays and is told by `finish_notices`."""
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    if openwork(spec) or spec.external_body is not None or spec.optimizer.method == "force_form" or not spec.strokes:
        return spec, None
    first, out = {st.name: thickness_of(st) for st in spec.strokes}, spec
    for _ in range(4):                                                # thicker parts can make the grid a little coarser
        cell = float(estimate_solver_voxel_mm(out))
        bar = TORN_BAR if getattr(out.bionic, "even_smoothing", False) else TORN_BAR_ROUGH
        torn = {st.name: need for st, t, need in too_thin(out, cell) if t < (TORN_PLATE if need < 0.5 * (PLATE_CELLS + BAR_CELLS) * cell else bar) * cell}
        if not torn:
            break
        out = out.model_copy(deep=True)
        out.strokes = [OrganicStroke.model_validate(_thicker(st, torn[st.name])) if st.name in torn else st for st in out.strokes]
    grown = [st for st in out.strokes if first[st.name] is not None and thickness_of(st)[0] > first[st.name][0] * 1.001]
    if not grown:
        return spec, None
    scale = max(1.0, float(getattr(spec.loads, "model_scale", 1.0) or 1.0))
    most = max(grown, key=lambda st: thickness_of(st)[0] / first[st.name][0])
    a, b = _real(first[most.name][0], scale), _real(thickness_of(most)[0], scale)
    return out, (f"Program pogrubił części, które siatka porwałaby na strzępy: {names(st.name for st in grown)}, najbardziej „{most.name.replace('_', ' ')}” z {pl_num(a)} do {pl_num(b)} mm{' w prawdziwej wielkości' if scale > 1.0 else ''}; masa i wytrzymałość są liczone dla tej grubości.",
                 f"The program thickened the parts that the grid would tear to pieces: {names(st.name for st in grown)}, most of all “{most.name.replace('_', ' ')}” from {a} to {b} mm{' in real size' if scale > 1.0 else ''}; the mass and the strength are computed for this thickness.")


def openwork(spec: BionicSpec) -> bool:
    b = spec.bionic
    return b.construction_mode != "solid_shell" and b.bio_pattern != "solid"


def _face(st: OrganicStroke, t: float) -> float:
    """Visible surface of a member in mm2, about: what shows holes when the inside breaks through."""
    if st.kind in ("shell", "wall"):
        d = (st.shell_data if st.kind == "shell" else st.wall_data) or {}
        g = d.get("grid") or {}
        if d.get("z_mid_mm") and g.get("h_mm"):
            return 2.0 * float(g["h_mm"]) ** 2 * sum(v is not None for row in d["z_mid_mm"] for v in row)
    if len(st.points) < 2:
        return math.pi ** 2 * 2.0 * st.radius_start * t if st.kind == "ring" else 4.0 * math.pi * st.radius_start ** 2
    along = float(np.linalg.norm(np.diff(np.asarray(st.points, float), axis=0), axis=1).sum())
    if st.kind == "plate":
        w = [v for v in (st.width_start, st.width_end) if v is not None]
        return 2.0 * along * (float(np.mean(w)) if w else st.flatten_y * (st.radius_start + st.radius_end))
    return math.pi * along * (st.radius_start + st.radius_end)


def thin_for_core(spec: BionicSpec, voxel_mm: float) -> Tuple[List[OrganicStroke], float]:
    """Members too thin for the hollow or cellular inside that is set (its rooms break through the skin and leave holes), and their
    share of the visible surface. Every member is judged by its own thickness: a usual one says nothing about the others."""
    if spec.bionic.internal_core_mode not in HOLLOW_CORES:
        return [], 0.0
    have = [(st, q[0]) for st in spec.strokes if (q := thickness_of(st)) is not None]
    thin = [(st, t) for st, t in have if t < CORE_CELLS * voxel_mm]
    total = sum(_face(st, t) for st, t in have)
    return [st for st, _t in thin], sum(_face(st, t) for st, t in thin) / max(total, 1e-9)


def core_too_fine(spec: BionicSpec, voxel_mm: float) -> bool:
    return bool(thin_for_core(spec, voxel_mm)[0])


def inside_volumes(spec: BionicSpec, voxel_mm: float) -> Optional[Tuple[float, float]]:
    """(volume with the inside as set, volume when it is filled) in cm3, from the members on a grid; None when it cannot be told."""
    from biotopo.engine.bionic_sdf import _apply_internal_core_architecture
    from biotopo.engine.topo_solver import build_spatial_sculpt_bionics_sdf, evaluate_strokes_sdf

    try:
        c, b = np.asarray(spec.bounding_box_center_mm or (0.0, 0.0, 0.0), float), np.asarray(spec.bounding_box_mm, float)
        cell = max(voxel_mm, float(np.prod(b) / 1.5e6) ** (1.0 / 3.0))
        xs, ys, zs = (np.arange(c[i] - 0.5 * b[i] - cell, c[i] + 0.5 * b[i] + 1.5 * cell, cell, dtype=np.float32) for i in range(3))
        X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
        full = np.asarray(evaluate_strokes_sdf(X, Y, Z, list(spec.strokes), voxel_mm=voxel_mm, spec=spec), dtype=np.float32)
        if spec.bionic.archetype == "organic_sculpt":                               # with the members the program adds: they can weigh a third of the form
            none = np.zeros_like(full)
            full = build_spatial_sculpt_bionics_sdf(spec, X, Y, Z, voxel_mm, none, none, full)
        g = spec.bionic                                                             # the wall as the generator picks it (without the print profile)
        wall = float(g.hollow_wall_mm) if float(g.hollow_wall_mm or 0.0) > 0.05 else (float(g.cortical_shell_mm) if float(g.cortical_shell_mm or 0.0) > 0.05 else max(1.2, 3.0 * float(g.nozzle_mm)))
        core = _apply_internal_core_architecture(spec, full.copy(), xs, ys, zs, X, Y, Z, voxel_mm, tuple(float(v) for v in b), core_mode=spec.bionic.internal_core_mode, enforce_print_limits=False, eff_wall_mm=wall,
                                                 orig_bio_pattern="solid", orig_patterns_mix=[], orig_porosity=float(spec.bionic.trabecular_porosity), rho_fem=None, vm_highres=None, principal_dir_field=None)[0]
        a, f = (float(np.count_nonzero(q < 0.0)) * cell ** 3 * 1e-3 for q in (core, full))
    except (ValueError, TypeError, AttributeError, IndexError, KeyError, MemoryError):
        return None
    return (a, f) if 0.0 < a <= f else None


def _mass_words(spec: BionicSpec, voxel_mm: float) -> Tuple[str, str]:
    """Mass with the hollow inside and mass when it is filled. The finished body differs from the grid of `inside_volumes`: filled it has
    0.85-0.93 of that volume, hollow 0.53-0.92 (roofs of two thicknesses on legs of two thicknesses, three inside structures, with and
    without the members the program adds), so the hollow one is given as a range."""
    from biotopo.materials import get_material

    v = inside_volumes(spec, voxel_mm)
    if v is None:
        return "", ""
    rho = float(get_material(spec.material).density_kg_m3) * 1e-3 * float(getattr(spec.loads, "model_scale", 1.0) or 1.0) ** 3
    full = 0.89 * v[1]
    low = 0.55 * v[0]
    top = max(low, min(0.92 * v[0], 0.95 * full))
    size, unit = (1.0, "g") if full * rho < 1000.0 else ((1e3, "kg") if full * rho < 1e6 else (1e6, "t"))
    a, b, c = (f"{round(q, 1 - math.floor(math.log10(q))):g}" for q in (low * rho / size, top * rho / size, full * rho / size))
    return (f" Masa (szacunek): z pustym wnętrzem ok. {pl_num(a)}–{pl_num(b)} {unit}, z pełnym ok. {pl_num(c)} {unit}.",
            f" Mass (an estimate): about {a}–{b} {unit} with the hollow inside, about {c} {unit} filled.")


def _member(spec: BionicSpec) -> Optional[float]:
    """Thickness of a usual member: half of the plates and limbs are thinner."""
    t = sorted(q[0] for q in (thickness_of(st) for st in spec.strokes) if q is not None)
    return t[len(t) // 2] if t else None


def _finer(spec: BionicSpec) -> Optional[Tuple[Dict[str, Any], float]]:
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    if spec.bionic.voxel_size_mm:
        return None
    best = spec.model_copy(deep=True)
    best.bionic.mesh_quality, best.bionic.hardware_profile = "ultra", "high_end_workstation"
    return {"bionic": {"mesh_quality": "ultra", "hardware_profile": "high_end_workstation"}}, float(estimate_solver_voxel_mm(best))


RIB_TOUCHES, RIB_WAVERS = 1.3, 0.5                                 # how far the axis of a rib may run from the skin, in its own radii


def settled_ribs(spec: BionicSpec) -> List[OrganicStroke]:
    """Ribs of a shell drawn with too few points for its waves, laid on the shell; empty when all of them lie well.

    Straight pieces between the points cut through the waves: the rib shows now above and now below the skin, and an opening
    leaves its loose ends hanging. Only a rib that touches the shell all along counts; an arch or a leg that leaves it is a member of its own.
    """
    from scipy.ndimage import distance_transform_edt, map_coordinates

    out: List[OrganicStroke] = []
    for shell in (st for st in spec.strokes if st.kind == "shell" and isinstance(st.shell_data, dict)):
        g, raw, t = shell.shell_data.get("grid") or {}, shell.shell_data.get("z_mid_mm"), thickness_of(shell)
        if not raw or not {"x0_mm", "y0_mm", "h_mm"} <= set(g) or t is None:
            continue
        z = np.array([[np.nan if v is None else float(v) for v in row] for row in raw], dtype=np.float64)
        ok, h = np.isfinite(z), float(g["h_mm"])
        if min(z.shape) < 2 or not ok.any():
            continue
        z = z[tuple(distance_transform_edt(~ok, return_indices=True)[1])]
        gx, gy = np.gradient(z, h)
        lean = 1.0 / np.sqrt(1.0 + gx * gx + gy * gy)
        for st in spec.strokes:
            if st.kind != "spine" or len(st.points) < 3 or any(st.name == q.name for q in out):
                continue
            p = np.asarray(st.points, dtype=np.float64)
            along = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(p[:, :2], axis=0), axis=1))])
            if along[-1] < 4.0 * h or np.any(np.diff(along) <= 1e-9):
                continue
            s = np.linspace(0.0, along[-1], max(9, min(61, int(math.ceil(along[-1] / h)) + 1)))
            q = np.stack([np.interp(s, along, p[:, k]) for k in range(3)], axis=1)
            at = [(q[:, 0] - float(g["x0_mm"])) / h, (q[:, 1] - float(g["y0_mm"])) / h]
            if any(np.any((a < -0.51) | (a > n - 0.49)) for a, n in zip(at, z.shape)) or not np.all(map_coordinates(ok.astype(np.float64), at, order=1, mode="nearest") > 0.4):
                continue
            skin = map_coordinates(z, at, order=1, mode="nearest")
            off = q[:, 2] - skin
            r = np.interp(s, [0.0, along[-1]], [st.radius_start, st.radius_end]) * min(1.0, st.flatten_z)
            gap = off * map_coordinates(lean, at, order=1, mode="nearest")
            even = off[0] + (off[-1] - off[0]) * s / along[-1]
            if np.all(np.abs(gap) <= RIB_TOUCHES * r + 0.5 * t[0]) and np.max(np.abs(off - even) / r) > RIB_WAVERS:
                new = st.model_copy(deep=True)
                new.points = [(round(float(x), 3), round(float(y), 3), round(float(v), 3)) for x, y, v in zip(q[:, 0], q[:, 1], skin + even)]
                out.append(new)
    return out


def finish_notices(spec: BionicSpec, voxel_mm: float) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    loose = settled_ribs(spec)
    if loose:
        note = notice(
            "ribs_off_the_shell",
            f"Żebra nie leżą na powłoce: {names(st.name for st in loose)}. Mają za mało punktów na jej fale, więc raz wystają nad nią, a raz pod nią, a otwory zostawiają z nich wiszące końce.",
            f"Ribs do not lie on the shell: {names(st.name for st in loose)}. They have too few points for its waves, so they show now above and now below it, and openings leave loose ends hanging.")
        out.append({**note, "fix": {"pl": "Połóż żebra na powłoce", "en": "Lay the ribs on the shell", "patch": {"upsert_strokes": [st.model_dump(mode="json", exclude_none=True) for st in loose]}}})
    thin = too_thin(spec, voxel_mm)
    if thin:
        worst = min(thin, key=lambda q: q[1] / q[2])
        need = max(q[2] / q[1] for q in thin)
        finer = _finer(spec)
        if finer is not None and finer[1] * need <= voxel_mm * 1.001:
            fix = {"pl": "Zagęść siatkę", "en": "Refine the grid", "patch": finer[0]}
            cure = ("zagęść siatkę (`mesh_quality: ultra`)", "refine the grid (`mesh_quality: ultra`)")
        else:
            fix = {"pl": "Pogrub cienkie części", "en": "Thicken the thin parts", "patch": {"upsert_strokes": [_thicker(st, h) for st, _t, h in thin]}}
            cure = (f"pogrub je do co najmniej {pl_num(f'{worst[2]:.2g}')} mm albo zmniejsz model", f"make them at least {worst[2]:.2g} mm thick or make the model smaller")
        note = notice(
            "thinner_than_grid",
            f"Cieńsze niż pozwala siatka (oczko {pl_num(f'{voxel_mm:.2g}')} mm): {names(st.name for st, _t, _h in thin)}. Najcieńsza część ma {pl_num(below(worst[1], float(f'{worst[2]:.2g}')))} mm. Wyjdą dziurawe albo poszarpane: {cure[0]}.",
            f"Thinner than the grid can show (cell {voxel_mm:.2g} mm): {names(st.name for st, _t, _h in thin)}. The thinnest part measures {below(worst[1], float(f'{worst[2]:.2g}'))} mm. They come out with holes or ragged: {cure[1]}.")
        out.append({**note, "fix": fix})
    member = _member(spec)
    if openwork(spec) and member is not None and member < FRAYED_CELLS * voxel_mm:
        b = spec.bionic
        note = notice(
            "openwork_too_fine",
            f"Wzór `{b.bio_pattern}` w trybie `{b.construction_mode}` jest drobny jak na tę siatkę: typowa część ma {pl_num(f'{member / voxel_mm:.1f}')} oczka, a potrzeba ok. {OPENWORK_CELLS:.0f}. Brzegi i pnie mogą wyjść poszarpane. "
            "Gładka, ciągła bryła będzie lepsza; ażur zostaw tam, gdzie ma powód i jest gruby.",
            f"The pattern `{b.bio_pattern}` in the mode `{b.construction_mode}` is very fine for this grid: a usual part is {member / voxel_mm:.1f} cells thick, about {OPENWORK_CELLS:.0f} are needed. Edges and stems may come out frayed. "
            "A smooth, continuous body will be better; keep openwork where it has a reason and is thick.", level="info")
        out.append({**note, "fix": {"pl": "Wygładź formę", "en": "Make it smooth", "patch": SMOOTH}})
    narrow, _share = thin_for_core(spec, voxel_mm)
    if narrow:
        core, least = spec.bionic.internal_core_mode, min(thickness_of(st)[0] for st in narrow) / voxel_mm
        mass = _mass_words(spec, voxel_mm)
        note = notice(
            "core_too_fine",
            f"Wnętrze `{core}` nie mieści się w cienkich częściach: {names(st.name for st in narrow)}. Najcieńsza ma {pl_num(f'{least:.1f}')} oczka siatki, a potrzeba {CORE_CELLS:.0f}. Pustki mogą przebić skórę i zrobić dziury. Pogrub je albo wypełnij wnętrze całej bryły.{mass[0]}",
            f"The inside `{core}` does not fit in thin parts: {names(st.name for st in narrow)}. The thinnest is {least:.1f} grid cells thick, {CORE_CELLS:.0f} are needed. The rooms may break through the skin and leave holes. Make them thicker or fill the inside of the whole body.{mass[1]}", level="info")
        out.append({**note, "fix": {"pl": "Wypełnij wnętrze", "en": "Fill the inside", "patch": {"bionic": {"internal_core_mode": "monolithic_solid", "internal_core_modes_mix": []}}}})
    return out


SMOOTH: Dict[str, Any] = {"bionic": {"bio_pattern": "solid", "construction_mode": "solid_shell", "internal_core_mode": "monolithic_solid"}}


def _thicker(st: OrganicStroke, need: float) -> Dict[str, Any]:
    d = st.model_dump(mode="json", exclude_none=True)
    need = math.ceil(need * 106.0) / 100.0                                             # a little more: a thicker part also makes the grid a little coarser
    if st.kind in ("shell", "wall"):
        d[f"{st.kind}_data"] = {**d[f"{st.kind}_data"], "thickness_mm": need}
    elif st.kind == "plate" and st.thickness_start is None and st.thickness_end is None:
        d["thickness_start"] = d["thickness_end"] = need
        wide = 2.0 * st.flatten_y
        d.setdefault("width_start", round(wide * st.radius_start, 3))
        d.setdefault("width_end", round(wide * st.radius_end, 3))
    elif any(getattr(st, k) is not None for k in ("thickness_start", "thickness_end", "width_start", "width_end")):
        for k in ("thickness_start", "thickness_end", "width_start", "width_end"):
            if d.get(k) is not None:
                d[k] = max(d[k], need)
    elif st.kind == "ring":
        d["radius_end"] = round(0.5 * need / min(1.0, st.flatten_y, st.flatten_z), 3)
    else:
        k = 0.5 * need / min(1.0, st.flatten_y, st.flatten_z)
        d["radius_start"], d["radius_end"] = round(max(st.radius_start, k), 3), round(max(st.radius_end, k), 3)
    return d


FULL_IMAGINATION = 0.71                                           # from here the prompt asks the AI for its boldest form (`router.format_design_preferences_prompt`)


def left_alone(chosen: Optional[Dict[str, Any]]) -> bool:
    """The user asked for full imagination: the program computes the form and tells the truth about it, but does not straighten, smooth or slim it by itself."""
    try:
        return float((chosen or {}).get("bionic_flair") or 0.0) >= FULL_IMAGINATION
    except (TypeError, ValueError):
        return False


def mend_ai_form(spec: BionicSpec, request: str = "", chosen: Optional[Dict[str, Any]] = None) -> Tuple[BionicSpec, Optional[Tuple[str, str]]]:
    """Everything the program mends in a form from an AI, with one sentence for each correction."""
    from biotopo.engine import flowing, wall_plates

    spec, said = smooth_unless_asked(spec, request, chosen)
    all_said = [said]
    ribs = [] if left_alone(chosen) else settled_ribs(spec)
    if ribs:
        spec = spec.model_copy(deep=True)
        laid = {st.name: st for st in ribs}
        spec.strokes = [laid.get(st.name, st) if st.kind == "spine" else st for st in spec.strokes]
        all_said.append((f"Program położył na powłoce żebra, które wystawały z niej na falach: {names(laid)}.", f"The program laid on the shell the ribs that stuck out of its waves: {names(laid)}."))
    try:                                                             # workmanship, not the idea: also with full imagination
        spec, notes = flowing.refine(spec, wall_plates.straight_asked(request))
        all_said.append(flowing.in_one_sentence(notes))
    except (ValueError, IndexError, ZeroDivisionError, np.linalg.LinAlgError):
        logger.warning("The workmanship of the form was not mended", exc_info=True)
    spec, said = whole_on_the_grid(spec)                             # also with full imagination: nobody imagined shreds
    all_said.append(said)
    told = [q for q in all_said if q is not None]
    return spec, (" ".join(q[0] for q in told), " ".join(q[1] for q in told)) if told else None


def smooth_unless_asked(spec: BionicSpec, request: str = "", chosen: Optional[Dict[str, Any]] = None) -> Tuple[BionicSpec, Optional[Tuple[str, str]]]:
    """A form from an AI that the grid cannot show is mended: too fine openwork becomes a smooth body, a hollow inside in too thin parts is
    filled. What the request names or the user chose on the screen stays as it is (then only a notice speaks)."""
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    chosen = chosen or {}
    member = _member(spec)
    if member is None:
        return spec, None
    free = not left_alone(chosen) and not _ASKED.search(request or "") and not any(chosen.get(k) for k in ("bio_pattern", "construction_mode", "bio_patterns_mix", "construction_modes_mix"))
    if free and openwork(spec) and member < OPENWORK_CELLS * float(estimate_solver_voxel_mm(spec)):
        was = f"{spec.bionic.bio_pattern} + {spec.bionic.construction_mode}"
        out = spec.model_copy(deep=True)
        for k, v in SMOOTH["bionic"].items():
            setattr(out.bionic, k, v)
        out.bionic.mesh_quality = "ultra"
        return out, (f"Program wygładził formę: ażur `{was}` był za drobny dla siatki i wyszedłby poszarpany. Chcesz ażuru? Napisz to w poleceniu albo wybierz wzór.",
                     f"The program made the form smooth: the openwork `{was}` was too fine for the grid and would come out frayed. If you want openwork, say so in the request or choose a pattern.")
    own_core = chosen.get("internal_core_modes_mix") or chosen.get("internal_core_mode") not in (None, "", "auto")
    if not own_core and not _HOLLOW_ASKED.search(request or "") and thin_for_core(spec, cell := float(estimate_solver_voxel_mm(spec)))[1] > FRAYED_FACE:
        was, mass = spec.bionic.internal_core_mode, _mass_words(spec, cell)
        thin_names = names(st.name for st in thin_for_core(spec, cell)[0])
        out = spec.model_copy(deep=True)
        out.bionic.internal_core_mode, out.bionic.internal_core_modes_mix = "monolithic_solid", []
        return out, (f"Program wypełnił wnętrze: struktura `{was}` nie mieści się w cienkich częściach ({thin_names}) i przebiłaby skórę.{mass[0]} Chcesz pustego wnętrza? Napisz to w poleceniu albo wybierz strukturę wnętrza.",
                     f"The program filled the inside: the structure `{was}` does not fit in thin parts ({thin_names}) and would break through the skin.{mass[1]} If you want a hollow inside, say so in the request or choose the inner structure.")
    return spec, None

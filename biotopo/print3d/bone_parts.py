"""The spongy middle (`bone_core`) for a whole set of parts: files to print, numbers and what to tell the person who prints them."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np
import trimesh

from biotopo.engine.cancel import report_progress
from biotopo.engine.precision import manifold_to_trimesh
from biotopo.print3d.bone_core import Core, grow, section_svg

SECTION = "inside_section.svg"
WHY = {      # why a part stays full
    "too_small": ("za mała", "too small"), "too_thin": ("za cienka na skórę i beleczki", "too thin for a skin and trabeculae"),
    "only_joints": ("grubsza tylko przy łączeniach i śrubach, a tam ma być pełno", "thicker only at joints and screws, where it has to be full"),
    "little_gain": ("ubyłoby mniej niż 3% masy", "it would lose less than 3% of its mass"), "no_way_out": ("nie ma gdzie zrobić otworów odpływowych", "no place for drain holes"), "not_on_bed": ("nie mieści się na stole", "it does not fit the bed"),
}

GUESS = {    # why the shape had to do instead of the calculated stresses
    "none": ("dla tej bryły nie ma policzonych naprężeń", "no stresses were calculated for this body"), "coarse": ("siatka obliczeń jest dla nich za rzadka", "the grid of the calculation is too coarse for them"),
    "elsewhere": ("policzone naprężenia ich nie obejmują", "the calculated stresses do not cover them"),
}


@dataclass(frozen=True)
class BoneJob:
    """What the splitter needs to make the middles: the choice of the user and what the program knows about the body."""

    core: Core = Core()
    stress: Optional[Dict[str, Any]] = None                # normalised field (`interlocking.load_field_data`)
    checked: bool = False                                  # the field comes from the check of the finished body, not from the optimiser
    holes: Sequence[Dict[str, Any]] = field(default_factory=tuple)      # screw holes {center, axis, radius, height}
    technology: str = "fdm"
    density_g_cm3: float = 1.24
    material: str = "PLA"


class Printed:
    """A finished part kept as two plain arrays: with its hollows a solid of the geometry library takes tens of times more memory."""

    def __init__(self, man: mf.Manifold) -> None:
        m = man.to_mesh()
        self.vert_properties = np.array(m.vert_properties, dtype=np.float32)[:, :3]
        self.tri_verts = np.array(m.tri_verts, dtype=np.uint32)

    def to_mesh(self) -> "Printed":
        return self


def part_edges(tm: trimesh.Trimesh, step: float = 0.01) -> trimesh.Trimesh:
    """Two hollows may touch along an edge. In an STL, which knows places only, four walls would meet there and the file would not count as closed:
    such places are moved a hair into the hollows, so that a little material comes between them."""
    tm = trimesh.Trimesh(vertices=np.asarray(tm.vertices, dtype=np.float32).astype(np.float64), faces=np.asarray(tm.faces), process=False)
    rng = np.random.default_rng(1)
    for turn in range(8):
        at = np.asarray(tm.vertices, dtype=np.float32)
        _u, same = np.unique(at, axis=0, return_inverse=True)
        same = np.asarray(same).ravel()
        e = np.sort(same[tm.faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)], axis=1)
        _e, which, count = np.unique(e, axis=0, return_inverse=True, return_counts=True)
        bad = (count != 2)[np.asarray(which).ravel()]
        if not bad.any():
            break
        ids = np.unique(tm.faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)[bad])
        n = np.asarray(tm.vertex_normals)[ids]
        moved = at.astype(np.float64)
        moved[ids] += step * (turn + 1) * n + 0.1 * step * turn * rng.normal(size=n.shape)      # normals point out of the material, into the hollow
        tm = trimesh.Trimesh(vertices=moved, faces=tm.faces, process=False)
    return tm


def make(parts: Sequence[mf.Manifold], rows: List[Dict[str, Any]], layout: Dict[str, Any], files: Sequence[Path], job: BoneJob, nozzle: float) -> Tuple[List[Printed], Dict[str, Any], str]:
    """(parts to print, report, picture of a cut). The STL files are written again, lying as on the plate; the shapes for the screen stay beside them, solid and in place."""
    turn = {p["part_id"]: np.asarray(p["matrix"], dtype=np.float64) for q in layout["plates"] for p in q["parts"]}
    out: List[Printed] = []
    told: List[Dict[str, Any]] = []
    picture, most = "", 0.0
    fresh = uuid.uuid4().hex[:8]
    for k, (man, row, path) in enumerate(zip(parts, rows, files, strict=True)):
        i = int(row["index"])
        report_progress(f"Środek jak w kości: część {k + 1} z {len(parts)}…", f"A middle like in a bone: part {k + 1} of {len(parts)}…")
        if i in turn:
            got, rep = grow(man, turn[i], neighbours=[p for j, p in enumerate(parts) if j != k], holes=job.holes, field=job.stress, core=job.core, nozzle=nozzle, technology=job.technology)
        else:
            vol = round(float(man.volume()) / 1000.0, 3)
            got, rep = man, {"hollow": False, "volume_full_cm3": vol, "volume_cm3": vol, "lighter_pct": 0.0, "stress": None, "why_not": "not_on_bed"}
        rep = {"part": i, **rep, "mass_g": round(rep["volume_cm3"] * job.density_g_cm3, 1), "mass_full_g": round(rep["volume_full_cm3"] * job.density_g_cm3, 1)}
        if rep["why_not"]:
            rep["why"] = dict(zip(("pl", "en"), WHY[rep["why_not"]]))
        out.append(Printed(got))
        if rep["volume_full_cm3"] - rep["volume_cm3"] > most:
            most, picture, shown_part = rep["volume_full_cm3"] - rep["volume_cm3"], section_svg(got, turn[i]), i
        told.append(rep)
        tm = manifold_to_trimesh(got)
        if i in turn:
            tm.apply_transform(np.vstack([turn[i], [0.0, 0.0, 0.0, 1.0]]))
            tm.apply_translation([0.0, 0.0, -float(tm.bounds[0][2])])
        shown = path.with_name(f"in_place_{i:02d}.stl")
        manifold_to_trimesh(man).export(str(shown))
        if rep["hollow"]:
            tm = part_edges(tm)
        tm.export(str(path))
        tight = bool(trimesh.load(str(path), force="mesh").is_watertight)      # the file as a slicer reads it, not the body in memory
        row.update(volume_full_cm3=round(rep["volume_full_cm3"], 2), volume_cm3=round(rep["volume_cm3"], 2), faces=int(len(tm.faces)), is_watertight=tight,
                   url=f"/outputs/split_parts/{path.name}?v={fresh}", in_place_url=f"/outputs/split_parts/{shown.name}?v={fresh}", bone_core=rep)
    vol, full = (sum(r[q] for r in told) for q in ("volume_cm3", "volume_full_cm3"))
    spongy = [r for r in told if r["hollow"]]
    report: Dict[str, Any] = {
        "strength": job.core.strength, "technology": job.technology, "material": job.material, "infill_pct": 100, "parts_spongy": len(spongy), "parts_full": len(told) - len(spongy),
        "mass_g": round(vol * job.density_g_cm3, 1), "mass_full_g": round(full * job.density_g_cm3, 1), "lighter_pct": round(100.0 * (1.0 - vol / full), 1) if full else 0.0,
        "stress": {q: sum(1 for r in spongy if (r["stress"]["source"] == "check") == (q == "calculated")) for q in ("calculated", "shape")}, "stress_from": "final_check" if job.checked else "optimiser" if job.stress else None,
        "closed_hollows": sum(r.get("closed_hollows") or 0 for r in spongy), "drains": sum(len(r.get("drains") or []) for r in spongy), "parts": told, "strength_tested": False,
    }
    if picture:
        files[0].with_name(SECTION).write_text(picture, encoding="utf-8")
        report.update(section_url=f"/outputs/split_parts/{SECTION}?v={fresh}", section_part=shown_part)
    report["notices"] = notices(report)
    return out, report, picture


def _list(ids: Sequence[int], limit: int = 12) -> str:
    return ", ".join(map(str, ids[:limit])) + (" …" if len(ids) > limit else "")


def notices(rep: Dict[str, Any]) -> List[Dict[str, str]]:
    comma = lambda s: re.sub(r"(\d)\.(\d)", r"\1,\2", s)      # noqa: E731
    out: List[Dict[str, str]] = []
    n, all_ = rep["parts_spongy"], rep["parts_spongy"] + rep["parts_full"]
    if n:
        a, b, c = rep["mass_g"], rep["mass_full_g"], rep["lighter_pct"]
        out.append({"code": "bone_core", "pl": comma(f"Środek jak w kości ma {n} z {all_} części. Razem {a:.0f} g zamiast {b:.0f} g ({rep['material']}), o {c:.0f}% lżej niż pełne."),
                    "en": f"{n} of {all_} parts have a middle like in a bone. Together {a:.0f} g instead of {b:.0f} g ({rep['material']}), {c:.0f}% lighter than full ones."})
        out.append(dict(PRINT[rep["technology"] if rep["technology"] in PRINT else "fdm"], code="bone_core_print"))
        if rep["technology"] == "fdm":                                     # measured in a slicer: Creality K1, 0.2 mm layers, 7 bodies
            out.append({"code": "bone_core_time", "pl": "Druk potrwa dłużej niż druk pełnej części: w próbach krojenia zwykle o 30–55%, bo głowica rysuje wiele krótkich ścianek. Zysk to mniejsza masa, a nie krótszy czas.",
                        "en": "Printing takes longer than for a full part: usually 30–55% longer in slicing trials, because the nozzle draws many short walls. The gain is a smaller mass, not a shorter time."})
        if rep["technology"] == "fdm" and rep["closed_hollows"]:
            out.append({"code": "closed_hollows", "pl": "Pustki są zamknięte. Przy druku z drutu to nie szkodzi. Żywica albo proszek zostałyby w środku: do takiego druku wybierz najpierw drukarkę żywiczną albo proszkową, a program zrobi otwory odpływowe.",
                        "en": "The hollows are closed. That does no harm when printing with filament. Resin or powder would stay inside: for such a print first choose a resin or powder printer and the program will make drain holes."})
        old = [r["part"] for r in rep["parts"] if r["hollow"] and r.get("closed_before")]
        if old and rep["technology"] != "fdm":
            out.append({"code": "closed_hollows", "pl": f"W częściach {_list(old)} były już zamknięte pustki, zanim program zrobił środek. Program ich nie otwiera: żywica albo proszek zostanie w nich.", "en": f"Parts {_list(old)} had closed hollows before the program made the middle. The program does not open them: resin or powder will stay inside."})
        if rep["drains"]:
            wide = next(r["drain_mm"] for r in rep["parts"] if r.get("drain_mm"))
            what = ("żywica wypłynęła", "resin") if rep["technology"] == "sla" else ("proszek się wysypał", "powder")
            out.append({"code": "drain_holes", "pl": comma(f"Części mają razem {rep['drains']} otwory odpływowe o średnicy {wide} mm, z dala od łączeń, żeby {what[0]}. Oczyść przez nie środek przed składaniem. Z drobnych oczek może nie wyjść wszystko.") if rep["drains"] < 5 else comma(f"Części mają razem {rep['drains']} otworów odpływowych o średnicy {wide} mm, z dala od łączeń, żeby {what[0]}. Oczyść przez nie środek przed składaniem. Z drobnych oczek może nie wyjść wszystko."),
                        "en": f"The parts have {rep['drains']} drain holes {wide} mm wide, away from the joints, to let the {what[1]} out. Clean the inside through them before assembly. Small pores may not empty completely."})
        guessed, sure = rep["stress"]["shape"], rep["stress"]["calculated"]
        if guessed:
            reasons = [r["stress"]["reason"] for r in rep["parts"] if r["hollow"] and r["stress"]["source"] == "shape"]
            told = [GUESS[q] for q in GUESS if q in reasons]
            advice = ("", "") if "none" not in reasons else (" Policz najpierw kontrolę gotowej bryły.", " Run the check of the finished body first.")
            out.append({"code": "bone_core_guess", "pl": f"W {guessed} z {n} części gęstość środka pochodzi z kształtu (cienkie miejsca i okolice skóry gęstsze), a nie z obliczeń: {' albo '.join(q[0] for q in told)}." + advice[0],
                        "en": f"In {guessed} of {n} parts the density of the middle comes from the shape (thin places and the neighbourhood of the skin are denser), not from a calculation: {' or '.join(q[1] for q in told)}." + advice[1]})
        if sure:
            src = ("z kontroli gotowej bryły", "the check of the finished body") if rep["stress_from"] == "final_check" else ("z obliczeń, które kształtowały bryłę", "the calculation that shaped the body")
            out.append({"code": "bone_core_stress", "pl": f"W {sure} z {n} części gęstość środka pochodzi {src[0]}.", "en": f"In {sure} of {n} parts the density of the middle follows {src[1]}."})
        out.append({"code": "bone_core_untested", "pl": "Tego środka nikt jeszcze nie złamał w próbie. Lżejsza część jest słabsza od pełnej albo co najwyżej tak samo mocna; o ile, nie wiadomo.",
                    "en": "Nobody has broken such a middle in a test yet. A lighter part is weaker than a full one or at best just as strong; by how much is not known."})
    full = [r for r in rep["parts"] if not r["hollow"]]
    if full:
        by: Dict[str, List[int]] = {}
        for r in full:
            by.setdefault(r["why_not"], []).append(r["part"])
        pl, en = ("; ".join(f"{_list(ids)} ({WHY[w][q]})" for w, ids in by.items()) for q in (0, 1))
        out.append({"code": "bone_core_full", "pl": f"Pełne zostają części: {pl}. Je też drukuj ze 100% wypełnienia." if n else f"Żadna część nie dostała środka jak w kości: {pl}. Wszystkie zostały pełne; drukuj je ze 100% wypełnienia.",
                    "en": f"These parts stay full: {en}. Print them with 100% infill too." if n else f"No part got a middle like in a bone: {en}. All of them stay full; print them with 100% infill."})
    return out


PRINT = {
    "fdm": {"pl": "Drukuj ze 100% wypełnienia. Pustki są już w pliku, a slicer z rzadszym wypełnieniem zostawiłby puste także te miejsca, które mają być pełne: szyjki i okolice łączeń. Nie obracaj części: pustki zamykają się u góry łukiem i nie potrzebują podpór tylko w ułożeniu z pliku. W slicerze włącz podpory najwyżej od stołu, nie w środku części.",
            "en": "Print with 100% infill. The hollows are already in the file, and a slicer with a sparser infill would also leave empty the places that have to be full: necks and the surroundings of joints. Do not turn the parts: the hollows close with an arch at the top and need no supports only as they lie in the file. In the slicer allow supports from the bed only, not inside the part."},
    "sla": {"pl": "Drukuj jako pełne, bez drążenia (hollow) w slicerze: pustki są już w pliku, w ułożeniu, w którym ich sklepienia trzymają się same.",
            "en": "Print it as solid, without hollowing in the slicer: the hollows are already in the file, and their vaults hold themselves only as the part lies there."},
    "sls": {"pl": "Drukuj jako pełne, bez drążenia w programie drukarki: pustki są już w pliku. Ułożenie dowolne.", "en": "Print it as solid, without hollowing in the software of the printer: the hollows are already in the file. Any orientation will do."},
}

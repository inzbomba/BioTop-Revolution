"""DfAM & 3D Printing Analyzer for Biomimetic Structures with Material Database Integration."""

from __future__ import annotations
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import trimesh

from biotopo.materials import MATERIALS, get_material
from biotopo.models import BionicSpec
from biotopo.print3d.splitter import get_printer_profile


def _compute_nozzle_min_wall_target(spec: BionicSpec, print_mat_id: str) -> Tuple[float, float]:
    nozzle_mm = float(max(0.15, min(2.0, getattr(spec.bionic, "nozzle_mm", 0.4))))
    explicit_min = getattr(spec.bionic, "min_wall_mm", None)
    if explicit_min is not None:
        return round(nozzle_mm, 2), round(float(explicit_min), 2)
    mid = str(print_mat_id).lower()
    if any(tok in mid for tok in ("cf", "gf", "carbon", "wood")):
        target = max(nozzle_mm * 4.0, 1.6)
    elif mid in ("ti64", "alsi10mg", "ss316l", "pa12_sls", "resin_tough"):
        target = max(0.8, nozzle_mm * 2.0)
    elif mid in ("concrete_3dp", "concrete", "reinforced_concrete", "geopolymer"):
        target = max(nozzle_mm * 3.0, 12.0)
    else:
        target = max(nozzle_mm * 3.0, 1.2)
    return round(nozzle_mm, 2), round(target, 2)


def _footprint_fits_bed(fu: float, fv: float, bed_x: float, bed_y: float) -> bool:
    """Check whether a 2D footprint (fu x fv) fits inside (bed_x x bed_y) under 0..90 deg Z rotation."""
    if (fu <= bed_x and fv <= bed_y) or (fv <= bed_x and fu <= bed_y):
        return True
    for deg in range(5, 90, 5):
        rad = math.radians(deg)
        c, s = abs(math.cos(rad)), abs(math.sin(rad))
        if (fu * c + fv * s) <= bed_x and (fu * s + fv * c) <= bed_y:
            return True
    return False


def analyze_3d_printability(
    mesh: trimesh.Trimesh,
    spec: BionicSpec,
    solver_meta: Optional[Dict[str, Any]] = None,
    workspace_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Evaluate manifoldness, mass in selected material, cost, overhangs, DfAM walls, and print orientation."""
    struct_mat = get_material(spec.material)
    print_mat = get_material(spec.print_material)
    profile = get_printer_profile(spec.bionic.printer_profile, workspace_dir=workspace_dir)
    design_scope = str(getattr(spec.bionic, "design_scope", "conceptual") or "conceptual")
    print_structure_mode = str(getattr(spec.bionic, "print_structure_mode", "auto") or "auto")
    fw_enabled = bool(getattr(getattr(spec.bionic, "formwork", None), "enabled", False))
    dfam_enforced = (design_scope == "print_3d") or fw_enabled

    if len(mesh.faces) == 0 or len(mesh.vertices) == 0:
        vol_mm3 = 0.0
    elif mesh.is_watertight:
        vol_mm3 = abs(float(mesh.volume))
    else:
        vol_mm3 = 0.0
        try:
            wt_comps = [c for c in mesh.split(only_watertight=True) if len(c.faces) >= 4]
            if wt_comps:
                vol_mm3 = sum(abs(float(c.volume)) for c in wt_comps)
        except Exception:
            vol_mm3 = 0.0
        if vol_mm3 <= 1e-3:
            try:
                repaired = mesh.copy()
                trimesh.repair.fill_holes(repaired)
                if repaired.is_watertight:
                    vol_mm3 = abs(float(repaired.volume))
            except Exception:
                pass
        if vol_mm3 <= 1e-3:
            try:
                hull_vol = float(mesh.convex_hull.volume)
                raw_vol = abs(float(mesh.volume))
                vol_mm3 = raw_vol if (1e-3 < raw_vol <= hull_vol * 1.05) else hull_vol * 0.42
            except Exception:
                vol_mm3 = 0.0

    vol_cm3 = vol_mm3 / 1000.0
    area_cm2 = float(mesh.area) / 100.0 if len(mesh.faces) > 0 else 0.0

    bx, by, bz = spec.bounding_box_mm
    envelope_cm3 = (bx * by * bz) / 1000.0
    conventional_cad_cm3 = envelope_cm3 * 0.48
    mass_reduction_vs_block_pct = max(0.0, min(96.0, (1.0 - (vol_cm3 / max(envelope_cm3, 1e-3))) * 100.0))
    mass_reduction_vs_cad_pct = max(
        0.0, min(92.0, (1.0 - (vol_cm3 / max(conventional_cad_cm3, 1e-3))) * 100.0)
    )

    if len(mesh.faces) > 0 and len(mesh.vertices) > 0:
        normals = mesh.face_normals
        areas = mesh.area_faces
        centers = mesh.triangles_center
        bmin, bmax = mesh.bounds
        total_area = float(np.sum(areas)) + 1e-6
        plate_tol = 0.35

        # Overhang threshold from selected print material / printer profile (max_overhang_deg is angle from vertical: 0=wall, 90=ceiling)
        overhang_deg = float(getattr(print_mat, "max_overhang_deg", 45.0))
        if profile and profile.get("max_overhang_deg") is not None:
            prof_deg = float(profile.get("max_overhang_deg"))
            if profile.get("technology") == "sls":
                overhang_deg = max(overhang_deg, prof_deg)
            elif profile.get("technology") == "sla" or profile.get("category") == "custom":
                overhang_deg = prof_deg
        sin_thresh = -1.01 if overhang_deg >= 89.5 else -float(np.sin(np.radians(max(0.0, overhang_deg))))

        # Exclude faces resting directly on each orientation's build plate (within 0.35 mm of plate plane)
        overhang_z_pct = float(np.sum(areas[(normals[:, 2] < sin_thresh) & (centers[:, 2] > float(bmin[2]) + plate_tol)]) / total_area) * 100.0
        overhang_neg_z_pct = float(np.sum(areas[(-normals[:, 2] < sin_thresh) & (centers[:, 2] < float(bmax[2]) - plate_tol)]) / total_area) * 100.0
        overhang_y_pct = float(np.sum(areas[(normals[:, 1] < sin_thresh) & (centers[:, 1] > float(bmin[1]) + plate_tol)]) / total_area) * 100.0
        overhang_neg_y_pct = float(np.sum(areas[(-normals[:, 1] < sin_thresh) & (centers[:, 1] < float(bmax[1]) - plate_tol)]) / total_area) * 100.0
        overhang_x_pct = float(np.sum(areas[(normals[:, 0] < sin_thresh) & (centers[:, 0] > float(bmin[0]) + plate_tol)]) / total_area) * 100.0
        overhang_neg_x_pct = float(np.sum(areas[(-normals[:, 0] < sin_thresh) & (centers[:, 0] < float(bmax[0]) - plate_tol)]) / total_area) * 100.0
        ext = [float(v) for v in mesh.extents]
    else:
        overhang_z_pct = overhang_neg_z_pct = overhang_y_pct = overhang_neg_y_pct = overhang_x_pct = overhang_neg_x_pct = 0.0
        ext = [0.0, 0.0, 0.0]

    bed_x, bed_y, bed_z = [float(b) for b in spec.bionic.printer_bed_mm]
    orientations: List[Tuple[str, float, Tuple[float, float, float]]] = [
        ("Z (Standard)", overhang_z_pct, (ext[0], ext[1], ext[2])),
        ("Z (Odwrócony -Z)", overhang_neg_z_pct, (ext[0], ext[1], ext[2])),
        ("Y (Na boku +Y)", overhang_y_pct, (ext[0], ext[2], ext[1])),
        ("Y (Na boku -Y)", overhang_neg_y_pct, (ext[0], ext[2], ext[1])),
        ("X (Na boku +X)", overhang_x_pct, (ext[1], ext[2], ext[0])),
        ("X (Na boku -X)", overhang_neg_x_pct, (ext[1], ext[2], ext[0])),
    ]
    best_axis_map = {lbl: pct for lbl, pct, _dims in orientations}
    fitting_full = [lbl for lbl, _pct, (fu, fv, hw) in orientations if hw <= bed_z and _footprint_fits_bed(fu, fv, bed_x, bed_y)]
    fitting_z = [lbl for lbl, _pct, (_fu, _fv, hw) in orientations if hw <= bed_z]

    bed_orientation_warning: str | None = None
    if fitting_full:
        recommended_orientation = min(fitting_full, key=lambda o: best_axis_map[o])
    elif fitting_z:
        recommended_orientation = min(fitting_z, key=lambda o: best_axis_map[o])
        bed_orientation_warning = (
            f"Uwaga: model ({ext[0]:.1f}×{ext[1]:.1f}×{ext[2]:.1f} mm) w orientacji '{recommended_orientation}' "
            f"przekracza pole robocze ({bed_x:.0f}×{bed_y:.0f}×{bed_z:.0f} mm) — wymagany podział w Etapie 4."
        )
    else:
        recommended_orientation = min(best_axis_map, key=best_axis_map.get)  # type: ignore[arg-type]
        bed_orientation_warning = (
            f"Uwaga: model ({ext[0]:.1f}×{ext[1]:.1f}×{ext[2]:.1f} mm) przekracza wysokość Z stołu "
            f"({bed_x:.0f}×{bed_y:.0f}×{bed_z:.0f} mm) — wymagany podział w Etapie 4."
        )
    min_overhang_pct = best_axis_map[recommended_orientation]

    flow_mm3_s = float(profile["sustained_flow_mm3_s"]) if profile else 12.0
    overhead = 1.0 if print_mat.process in ("SLS", "SLA", "DMLS") else 1.28
    est_print_minutes = max(8, int(round(((vol_mm3 * overhead) / max(flow_mm3_s, 1.0)) / 60.0)))

    if not dfam_enforced:
        compat = (
            "Tryb Koncepcyjny (Swobodna Fizyka) — brak narzuconych ograniczeń stołu, dyszy i metody wytwarzania"
        )
        bed_orientation_warning = None
    elif profile:
        p_name = profile["name"]
        if print_mat.process in ("DMLS", "SLM", "3DCP", "SLA", "SLS"):
            compat = (
                f"{p_name}: profil {profile.get('technology', 'fdm').upper()} (komora {'zamknięta' if profile['enclosed'] else 'otwarta'}) — "
                f"dla procesu {print_mat.process} wydruk na {p_name} sprawdzi się jako prototyp"
            )
        elif print_mat.id in ("asa", "pa_cf") and not profile["enclosed"]:
            compat = f"{p_name}: uwaga — otwarta komora może powodować skurcz ({print_mat.name}), zalecana K1 / obudowa"
        elif print_mat.id in ("asa", "pa_cf") and profile["enclosed"]:
            compat = f"{p_name}: pełna kompatybilność (komora zamknięta, dysza {profile['max_nozzle_c']}°C, stół {profile['max_bed_c']}°C)"
        else:
            compat = f"{p_name}: pełna kompatybilność ({print_mat.name}, High-Speed CoreXY)" if "K1" in p_name else f"{p_name}: gotowa do druku ({print_mat.name})"
    else:
        compat = f"Stół własny ({int(spec.bionic.printer_bed_mm[0])}×{int(spec.bionic.printer_bed_mm[1])}×{int(spec.bionic.printer_bed_mm[2])} mm)"
    if dfam_enforced and bed_orientation_warning:
        compat = f"{compat} | {bed_orientation_warning}"

    # Mass & cost in both structural material and print prototype material
    selected_mass_g = round(vol_cm3 * (struct_mat.density_kg_m3 / 1000.0), 1)
    selected_cost_pln = round((selected_mass_g / 1000.0) * struct_mat.cost_per_kg_pln, 2)
    print_mass_g = round(vol_cm3 * (print_mat.density_kg_m3 / 1000.0), 1)
    print_cost_pln = round((print_mass_g / 1000.0) * print_mat.cost_per_kg_pln, 2)

    mass_table: Dict[str, float] = {
        f"★ {struct_mat.name} ({struct_mat.process})": selected_mass_g,
        "PLA (1.24 g/cm³)": round(vol_cm3 * 1.24, 1),
        "PETG (1.27 g/cm³)": round(vol_cm3 * 1.27, 1),
        "PA12-CF Karbon (1.15 g/cm³)": round(vol_cm3 * 1.15, 1),
        "Aluminium AlSi10Mg (2.67 g/cm³)": round(vol_cm3 * 2.67, 1),
        "Tytan Ti6Al4V DMLS (4.43 g/cm³)": round(vol_cm3 * 4.43, 1),
        "Beton 3DCP (2.30 g/cm³)": round(vol_cm3 * 2.30, 1),
    }

    nozzle_mm, min_wall_target_mm = _compute_nozzle_min_wall_target(spec, print_mat.id)
    meta = solver_meta if isinstance(solver_meta, dict) else {}
    if meta.get("measured_min_wall_mm") is not None:
        measured_min_wall = float(meta["measured_min_wall_mm"])
        median_wall = float(meta["median_wall_mm"]) if meta.get("median_wall_mm") is not None else measured_min_wall
        meta_target = meta.get("min_wall_target_mm")
        if meta_target is None or abs(float(meta_target) - min_wall_target_mm) <= 0.05:
            thin_wall_pct = float(meta["thin_wall_pct"]) if meta.get("thin_wall_pct") is not None else 0.0
            wall_ok = bool(meta.get("wall_thickness_ok", thin_wall_pct <= 12.0))
        else:
            # Target threshold changed since cached Stage 3 EDT: re-evaluate against current target
            wall_ok = bool(measured_min_wall >= 0.78 * min_wall_target_mm and median_wall >= min_wall_target_mm)
            if measured_min_wall >= min_wall_target_mm:
                thin_wall_pct = 0.0
            elif median_wall < min_wall_target_mm:
                thin_wall_pct = 55.0
            else:
                thin_wall_pct = 20.0
        source_mode = "voxel_edt_3d"
    else:
        fallback_wall = float(getattr(spec.bionic, "hollow_wall_mm", 0.0) or 0.0)
        if fallback_wall <= 0.05:
            fallback_wall = float(getattr(spec.bionic, "cortical_shell_mm", 1.8))
        measured_min_wall = round(fallback_wall, 2)
        median_wall = round(fallback_wall * 1.25, 2)
        thin_wall_pct = 0.0 if fallback_wall >= min_wall_target_mm else 25.0
        wall_ok = bool(fallback_wall >= min_wall_target_mm)
        source_mode = "spec_estimate"

    if not dfam_enforced:
        if wall_ok:
            wall_status = "Info (tryb koncepcyjny: OK)"
            wall_rec = (
                f"Informacyjnie: min. grubość {measured_min_wall:.2f} mm spełnia próg {min_wall_target_mm:.2f} mm "
                f"(w Trybie Koncepcyjnym limit dyszy nie jest egzekwowany)."
            )
        else:
            wall_status = "Info (tryb koncepcyjny: cienkie ścianki, nie egzekwowane)"
            wall_rec = (
                f"Informacyjnie: {thin_wall_pct:.1f}% ścianek ma poniżej {min_wall_target_mm:.2f} mm "
                f"(p5={measured_min_wall:.2f} mm dla dyszy Ø{nozzle_mm:.2f} mm) — w Trybie Koncepcyjnym brak blokady."
            )
    elif wall_ok:
        wall_status = "OK (drukowalne)"
        wall_rec = (
            f"Min. grubość {measured_min_wall:.2f} mm spełnia próg {min_wall_target_mm:.2f} mm "
            f"dla dyszy Ø{nozzle_mm:.2f} mm ({print_mat.id.upper()})."
        )
    elif thin_wall_pct > 25.0 or measured_min_wall < 0.72 * min_wall_target_mm:
        wall_status = "Krytyczne (< min. obrysów)"
        wall_rec = (
            f"Aż {thin_wall_pct:.1f}% ścianek ma poniżej {min_wall_target_mm:.2f} mm (p5={measured_min_wall:.2f} mm) "
            f"przy dyszy Ø{nozzle_mm:.2f} mm — zwiększ `cortical_shell_mm`/promienie lub użyj mniejszej dyszy."
        )
    else:
        wall_status = "Ostrzeżenie (cienkie ścianki)"
        wall_rec = (
            f"{thin_wall_pct:.1f}% ścianek poniżej {min_wall_target_mm:.2f} mm (p5={measured_min_wall:.2f} mm) "
            f"dla dyszy Ø{nozzle_mm:.2f} mm."
        )

    wall_audit = {
        "nozzle_mm": nozzle_mm,
        "min_wall_target_mm": min_wall_target_mm,
        "measured_min_wall_mm": round(measured_min_wall, 2),
        "median_wall_mm": round(median_wall, 2),
        "thin_wall_pct": round(thin_wall_pct, 1),
        "wall_thickness_ok": wall_ok,
        "enforced": dfam_enforced,
        "status_label": wall_status,
        "recommendation": wall_rec,
        "source": source_mode,
    }

    perc_meta = meta.get("percolation_audit")
    is_powder_or_resin = print_mat.process in ("SLS", "SLA", "DMLS", "SLM")
    if isinstance(perc_meta, dict):
        trapped_pockets = int(perc_meta.get("trapped_pocket_count", 0))
        trapped_vol_cm3 = float(perc_meta.get("trapped_void_volume_cm3", 0.0))
        largest_pocket_cm3 = float(perc_meta.get("largest_pocket_cm3", 0.0))
        trapped_pct_solid = float(perc_meta.get("trapped_void_pct_of_solid", 0.0))
        void_percolating = bool(perc_meta.get("void_percolating", trapped_pockets == 0))
        perc_source = "voxel_percolation_3d"
        if is_powder_or_resin and trapped_pockets > 0 and trapped_vol_cm3 >= 0.02:
            drain_ok = False
        else:
            drain_ok = True

        if not dfam_enforced:
            if trapped_pockets > 0:
                perc_status = (
                    f"Info (tryb koncepcyjny: zamknięte komory: {trapped_pockets}, {trapped_vol_cm3:.2f} cm³"
                    + (", wymagałyby drenażu w SLA/SLS)" if is_powder_or_resin else ")")
                )
                perc_rec = "Informacyjnie: w Trybie Koncepcyjnym zamknięte komory nie podlegają limitom drenażu SLA/SLS."
            else:
                perc_status = "OK (otwarte kanały / pełna perkolacja)"
                perc_rec = ""
        elif is_powder_or_resin:
            if not drain_ok:
                perc_status = (
                    f"Krytyczne (uwięziony proszek/żywica: {trapped_pockets} kieszeni, "
                    f"{trapped_vol_cm3:.2f} cm³)"
                )
                perc_rec = (
                    "Dodaj otwory drenażowe (keep-out) lub zwiększ porowatość / wybierz wzór "
                    "otwartokomórkowy (Gyroid, Schwarz D, Spinodoid, Voronoi)."
                )
            else:
                perc_status = "OK (pełna perkolacja — swobodny odpływ proszku/żywicy)"
                perc_rec = ""
        else:
            if trapped_pockets > 0:
                perc_status = f"Info (zamknięte komory: {trapped_pockets}, {trapped_vol_cm3:.2f} cm³)"
                perc_rec = "Dla FDM zamknięte komory są dopuszczalne, ale w SLS/SLA wymagałyby otworów drenażowych."
            else:
                perc_status = "OK (otwarte kanały / pełna perkolacja)"
                perc_rec = ""
    else:
        trapped_pockets = 0
        trapped_vol_cm3 = 0.0
        largest_pocket_cm3 = 0.0
        trapped_pct_solid = 0.0
        void_percolating = True
        drain_ok = True
        perc_source = "unavailable"
        perc_status = "Brak danych wokselowych"
        perc_rec = ""

    percolation_audit = {
        "trapped_pocket_count": trapped_pockets,
        "trapped_void_volume_cm3": round(trapped_vol_cm3, 4),
        "largest_pocket_cm3": round(largest_pocket_cm3, 4),
        "trapped_void_pct_of_solid": round(trapped_pct_solid, 2),
        "void_percolating": void_percolating,
        "drain_ok": drain_ok,
        "enforced": dfam_enforced,
        "requires_drainage": bool(dfam_enforced and is_powder_or_resin),
        "status_label": perc_status,
        "recommendation": perc_rec,
        "source": perc_source,
    }

    is_sls_process = bool((profile and profile.get("technology") == "sls") or print_mat.process == "SLS")
    if not dfam_enforced:
        supports_needed = "Tryb Koncepcyjny — Brak podpór (bez ograniczeń wytwarzania)"
    elif min_overhang_pct < 12.0 or is_sls_process:
        supports_needed = "Brak podpór (Samonośny dla wybranego procesu)"
    else:
        supports_needed = "Zalecane podpory drzewiaste (Organic Tree Supports)"

    fits_on_bed = bool(fitting_full)
    effective_core_mode = str(
        meta.get("effective_core_mode")
        or getattr(spec.bionic, "internal_core_mode", "auto")
        or "auto"
    )
    drain_enabled = bool(getattr(spec.bionic, "drain_holes_enabled", False))
    gap_items_pl: List[str] = []
    gap_items_en: List[str] = []

    if float(measured_min_wall) < float(min_wall_target_mm) * 0.98:
        gap_items_pl.append(
            f"Min. grubość {measured_min_wall:.2f} mm < {min_wall_target_mm:.2f} mm dla dyszy Ø{nozzle_mm:.2f} mm — w Druku 3D pogrubiamy ściankę lub przechodzimy na wypełnienie slicera."
        )
        gap_items_en.append(
            f"Min wall/strut {measured_min_wall:.2f} mm < {min_wall_target_mm:.2f} mm for Ø{nozzle_mm:.2f} mm nozzle — 3D print mode thickens walls or delegates infill to the slicer."
        )
    if trapped_pockets > 0:
        gap_items_pl.append(
            f"Wykryto {trapped_pockets} zamkniętych komór ({trapped_vol_cm3:.1f} cm³) — w SLA/SLS wymagają otworów drenażowych lub otwartego ażuru."
        )
        gap_items_en.append(
            f"Detected {trapped_pockets} closed interior cavities ({trapped_vol_cm3:.1f} cm³) — SLA/SLS printing requires drain holes or open lattice."
        )
    if float(min_overhang_pct) > 25.0:
        gap_items_pl.append(
            f"Zwisy >45° stanowią {min_overhang_pct:.1f}% powierzchni — druk 3D wymaga podpór lub reorientacji."
        )
        gap_items_en.append(
            f"Overhangs >45° cover {min_overhang_pct:.1f}% of surface — 3D printing needs tree supports or reorientation."
        )
    if not fits_on_bed:
        gap_items_pl.append(
            f"Gabaryt ({ext[0]:.0f}×{ext[1]:.0f}×{ext[2]:.0f} mm) przekracza stół ({bed_x:.0f}×{bed_y:.0f}×{bed_z:.0f} mm) — w Druku 3D wymagany podział bioniczny."
        )
        gap_items_en.append(
            f"Part size ({ext[0]:.0f}×{ext[1]:.0f}×{ext[2]:.0f} mm) exceeds bed ({bed_x:.0f}×{bed_y:.0f}×{bed_z:.0f} mm) — requires bionic bed splitting."
        )
    if effective_core_mode == "fgm_field" and not gap_items_pl:
        gap_items_pl.append(
            "Ciągły gradient FGM w pełnej rozdzielczości to preludium stwarzarek wielomateriałowych — w druku FDM przybliżamy go zmienną grubością beleczek."
        )
        gap_items_en.append(
            "Full-resolution FGM gradient targets future multi-material fabricators — FDM approximates it via graded strut thickness."
        )
    if effective_core_mode in ("avian_pneumatic", "fractal_vascular") and not drain_enabled and trapped_pockets == 0 and len(gap_items_pl) < 4:
        gap_items_pl.append(
            "Wewnętrzne przegrody / kanały naczyniowe są optymalne dla FDM (bez podpór wewnętrznych) lub wymagają drenażu w żywicy/proszku."
        )
        gap_items_en.append(
            "Internal septa / vascular channels suit FDM (closed internal cavities) or require drain holes in resin/powder."
        )

    has_gap = bool(
        float(measured_min_wall) < float(min_wall_target_mm) * 0.98
        or trapped_pockets > 0
        or float(min_overhang_pct) > 25.0
        or not fits_on_bed
        or (effective_core_mode in ("fgm_field", "avian_pneumatic", "fractal_vascular") and not drain_enabled)
    )
    if not gap_items_pl:
        gap_items_pl.append("Geometria mieści się w obecnych realiach wybranej drukarki 3D.")
        gap_items_en.append("Geometry already fits today's constraints of the selected 3D printer.")

    tech_gap = {
        "has_gap": has_gap,
        "active_core_mode": effective_core_mode,
        "measured_min_wall_mm": round(float(measured_min_wall), 2),
        "target_print_wall_mm": round(float(min_wall_target_mm), 2),
        "nozzle_mm": float(nozzle_mm),
        "trapped_pocket_count": int(trapped_pockets),
        "overhang_z_pct": round(float(min_overhang_pct), 1),
        "fits_on_bed": fits_on_bed,
        "items_pl": gap_items_pl[:4],
        "items_en": gap_items_en[:4],
    }

    return {
        "design_scope": design_scope,
        "print_structure_mode": print_structure_mode,
        "internal_core_mode": str(getattr(spec.bionic, "internal_core_mode", "auto") or "auto"),
        "effective_core_mode": effective_core_mode,
        "dfam_enforced": dfam_enforced,
        "is_watertight": bool(mesh.is_watertight),
        "volume_cm3": round(vol_cm3, 2),
        "surface_area_cm2": round(area_cm2, 1),
        "selected_material": struct_mat.model_dump(),
        "selected_mass_g": selected_mass_g,
        "selected_cost_pln": selected_cost_pln,
        "print_material": print_mat.model_dump(),
        "print_mass_g": print_mass_g,
        "print_cost_pln": print_cost_pln,
        "mass_estimates_g": mass_table,
        "mass_reduction_vs_envelope_pct": round(mass_reduction_vs_block_pct, 1),
        "mass_reduction_vs_traditional_cad_pct": round(mass_reduction_vs_cad_pct, 1),
        "overhang_z_pct": round(overhang_z_pct, 1),
        "best_orientation": recommended_orientation,
        "best_orientation_overhang_pct": round(min_overhang_pct, 1),
        "bed_orientation_warning": bed_orientation_warning,
        "supports_needed": supports_needed,
        "estimated_print_time_min": est_print_minutes,
        "printer_profile": profile,
        "printer_compatibility": compat,
        "recommended_layer_mm": 0.16 if spec.bionic.trabecular_scale_mm < 7.5 else 0.20,
        "nozzle_mm": nozzle_mm,
        "min_wall_target_mm": min_wall_target_mm,
        "measured_min_wall_mm": round(measured_min_wall, 2),
        "thin_wall_pct": round(thin_wall_pct, 1),
        "wall_thickness_ok": wall_ok,
        "wall_audit": wall_audit,
        "percolation_audit": percolation_audit,
        "trapped_pocket_count": trapped_pockets,
        "trapped_void_volume_cm3": round(trapped_vol_cm3, 4),
        "void_percolating": void_percolating,
        "drain_ok": drain_ok,
        "tech_gap": tech_gap,
    }

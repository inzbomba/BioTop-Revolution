"""Staged Iterative AI Design Loop (Architect -> Builder -> Validator -> FEM/SDF -> Multimodal Critic).

Implements a true multi-step "Generate -> Evaluate -> Improve -> Repeat" pipeline
with optional multi-agent role separation across providers/models (e.g. heavy
planning/vision critique on Claude Opus / Gemini Pro and fast drafting on
Sonnet / Flash / local Ollama), multimodal reference photos & video keyframes,
and deterministic 3D structural + DfAM verification.
"""

from __future__ import annotations

from contextlib import nullcontext
import json
import logging
import math
import re
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class DesignCancelledError(RuntimeError):
    """Raised when a running iterative AI design loop is cancelled by the user."""

import numpy as np

from biotopo.ai.design_knowledge import get_cards, guess_lang, look_block
from biotopo.ai import critic_list, imagination
from biotopo.engine import lightness, mending
from biotopo.engine.finish import mend_ai_form
from biotopo.engine.first_fit import _ORDER, status
from biotopo.engine.flowing import words_for_the_ai
from biotopo.engine.force_sketch import restore_plates, slim
from biotopo.ai.router import (
    AnswerStopped,
    AIRouter,
    NotWithoutAI,
    SYSTEM_PROMPT,
    priorities_text,
    apply_design_preferences,
    format_design_preferences_prompt,
)
from biotopo.ai.validator import format_validation_feedback, validate_bionic_spec
from biotopo.engine.bionic_sdf import generate_bionic_mesh
from biotopo.engine.memory_room import give_back
from biotopo.engine.stability import words as tipping_words
from biotopo.engine.genetic import crystallize_strokes_from_density_delta
from biotopo.engine.preview_renderer import render_multiview_sheet, render_stage1_blueprint
from biotopo.engine.topo_solver import (
    apply_effective_load_direction,
    build_fem_metrics,
    build_fem_preview_mesh,
    compute_fem_domain_bounds,
    is_architectural_or_room_spec,
    resolve_active_construction_modes,
    run_fem_analysis_and_optimization,
)
from biotopo.check_choice import is_checked
from biotopo.formwork_materials import REINFORCEMENTS
from biotopo.models import BionicSpec, OrganicStroke
from biotopo.engine.load_habits import FOR_THE_USER
from biotopo.plan_forces import settle as settle_forces
from biotopo.notices import collect_notices
from biotopo.print3d.analyzer import analyze_3d_printability
from biotopo.print3d.splitter import analyze_bed_fit


ARCHITECT_SYSTEM_PROMPT = (
    "Jesteś głównym Architektem Konstrukcji CAD/MES 3D w BioTop Studio.\n"
    "PARADYGMAT PIERWSZYCH ZASAD (ZERO-BIAS) & DUSZA PROJEKTU:\n"
    "- Motto: Preludium technologii przyszłości (zero ograniczeń technologii produkcji) w trybie `conceptual`; realia wytwarzania wyłącznie w trybie `print_3d`.\n"
    "- Projektuj od pierwszych zasad fizyki: którędy siły płyną do podłoża i jaka forma z tego wynika. Klocki, kąty proste i symetria z przyzwyczajenia to nawyk; prosta forma jest dobra, gdy wynika z sił, funkcji albo życzenia użytkownika.\n"
    "- Charakter formy (gładka, prosta, ażurowa, rozgałęziona) wynika ze słów użytkownika i z wybranych przez niego ustawień. Natura pomaga szukać rozwiązań, nie jest dogmatem.\n"
    "- Gdy zadanie wymaga lekkich rdzeni, dużych przekrojów lub kompozytów zalewowych (pianka PU, żywica + włókno "
    "węglowe/szklane, beton/UHPC), rozważ strukturę szalunkową/formę 3D (`bionic.formwork`).\n"
    "Zamiast od razu generować JSON, zaprojektuj ZWIĘZŁY, precyzyjny plan przestrzenny bryły w układzie:\n"
    "- ŚRODEK UKŁADU (0, 0, 0) leży W CENTRUM bounding_box_mm: "
    "x ∈ [-Ex/2, +Ex/2], y ∈ [-Ey/2, +Ey/2], z ∈ [-Ez/2, +Ez/2].\n"
    "- Np. podstawa obiektu dotyka spodu w okolicach z = -Ez/2, a góra sięga z = +Ez/2.\n"
    "- Upewnij się, że KAŻDA część składowa zachodzi na sąsiednią (wspólne punkty węzłowe lub strefa solid_body), "
    "aby powstała JEDNA spójna bryła (1 connected component) nadająca się do druku 3D.\n"
    "- Określ: (1) dokładny bounding_box_mm [X, Y, Z], (2) archetype (mechanical_bracket/botanical_column/"
    "bionic_architecture/organic_sculpt) oraz construction_mode (solid_shell/openwork_lattice/skeletal_truss/exoskeleton_ribs/"
    "double_skin/hyper_spatial/graded_cellular/geodesic_diagrid/ribbed_monocoque/tension_membrane/hybrid_mix/auto_supreme), "
    "(3) listę stref FunctionalZone z dokładnymi współrzędnymi center [x, y, z] i wymiarami (radius, hole_radius, height), "
    "- (4) listę krzywych OrganicStroke (spine: nogi, łuki, żebra; plate: płyty, siedziska, blaty; shell: powłoki; cutout: otwory). Krzywe łączą się płynnym przejściem, "
    "same strefy box i cylinder zostają doklejone. Rzecz stojąca ma współosiowe punkty styku z podłożem (`role: 'ground_contact'`, `radius` ~1.10–1.40× promienia dochodzącej podpory) na wspólnej dolnej płaszczyźnie Z.\n"
    "- (5) przekroje proporcjonalne do sił: grubiej tam, gdzie zbiera się obciążenie, z łagodnymi przejściami.\n"
    "- (6) TRYB PROJEKTOWANIA (`bionic.design_scope` i `bionic.print_structure_mode`):\n"
    "  * `design_scope == 'conceptual'`: Preludium technologii przyszłości — ZERO ograniczeń technologii produkcji (brak limitów stołu, dyszy, zwisów, CNC, odlewania ani szalunków). Wnętrze (pełne, puste albo komórkowe) dobierz do sił, grubości części i słów użytkownika.\n"
    "  * `design_scope == 'print_3d'`: JEDYNY tryb realiów produkcyjnych pod druk 3D/szalunek — ściśle respektuj `printer_profile`, `printer_bed_mm`, `nozzle_mm`, zwisy oraz wybrany `bionic.print_structure_mode`: "
    "`auto`, `solid_slicer` (lita skorupa zewnętrzna pod infill slicera), `bionic_infill` (ażur bioniczny w STL), `hollow_shell` (pusta skorupa o zadanej ściance), "
    "`formwork_fill` (szalunek/forma z otworem wlewowym i odpowietrznikami).\n"
    "Jeśli załączono zdjęcia lub klatki wideo referencyjne, odwzoruj ich proporcje, krzywizny i charakterystyczne otwory."
)

CRITIC_SYSTEM_PROMPT = (
    "Jesteś surowym Krytykiem Inżynierii 3D (CAD / MES / DfAM / Estetyka).\n"
    "Otrzymujesz: opis celu użytkownika, plan architektoniczny, aktualne metryki fizyczne i druku 3D, "
    "wyniki walidatora geometrycznego ORAZ 4-rzutowy render aktualnego modelu 3D (Iso / Front XZ / Side YZ / Top XY) "
    "wraz z opcjonalnymi zdjęciami/klatkami referencyjnymi.\n"
    "Legenda adnotacji siatki inżynierskiej na rzutach ortograficznych (skok siatki w mm podany jest w stopce):\n"
    "A = podpora/kotwa (zielone), L = obciążenie + strzałka siły (czerwone), K = wykluczenie/otwór (niebieskie), HS = hotspot naprężeń von Misesa.\n"
    "Oceń krytycznie:\n"
    "1. Czy sylwetka w 4 rzutach rzeczywiście przypomina żądany obiekt i materiały referencyjne?\n"
    "2. Czy są jakiekolwiek pływające/rozłączone wyspy (connected_components > 1), zapadnięte siatki, "
    "niedomknięte otwory, kolizje lub nieestetyczne bulwiaste 'kopyta' / dzwonowate zgrubienia na końcach smukłych podpór?\n"
    "3. Czy wytrzymałość (safety_factor) i wsporniki/obciążenia są poprawne? Zasady wytwarzania zależą od `bionic.design_scope`:\n"
    "   - Gdy `design_scope == 'conceptual'` (i `not bionic.formwork.enabled`): to Preludium technologii przyszłości (ZERO ograniczeń technologii produkcji) — oceniaj CZYSTĄ fizykę MES, sensowność wnętrza i geometrię; NIGDY nie karz za przekroczenie stołu drukarki (`printer_bed_mm`), średnicę dyszy (`nozzle_mm`), kąty zwisów ani brak szalunku/formy.\n"
    "   - Gdy `design_scope == 'print_3d'` (lub `bionic.formwork.enabled`): weryfikuj drukowalność (zwisy >45°, minimalna ścianka pod `nozzle_mm`, zmieszczenie lub podział na `printer_bed_mm` wg `printer_profile`) oraz zgodność z `bionic.print_structure_mode` (`solid_slicer`, `bionic_infill`, `hollow_shell`, `formwork_fill`).\n"
    "4. Czy forma wynika z sił oraz ze słów i ustawień użytkownika? Nie wymagaj gałęzi, żeber ani ażurów, o które nie prosił, i nie obniżaj oceny za prostą lub gładką formę, która wynika z sił, z funkcji albo z jego życzenia. Wadą jest część, która niczego nie niesie, i materiał bez powodu. Jeśli aktywny jest szalunek (`bionic.formwork.enabled` lub `print_structure_mode == 'formwork_fill'`), sprawdź szczelność powłoki, ciśnienie zalewu, egzotermię i średnicę wlewu/odpowietrzników.\n"
    "ZWRÓĆ WYŁĄCZNIE czysty obiekt JSON bez komentarzy Markdown:\n"
    '{"score_0_10": 7.5, "approved": false, "strengths": ["..."], "defects": ["..."], '
    '"concrete_fix_instructions": "Dokładna instrukcja co przesunąć, pogrubić, połączyć lub zmienić w BionicSpec w kolejnej iteracji."}'
)


def _safe_parse_critic_json(raw_text: str) -> Dict[str, Any]:
    """Parse JSON returned by multimodal critic with graceful fallback."""
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(cleaned[start : end + 1])
            if isinstance(obj, dict):
                raw_fixes = obj.get("concrete_fix_instructions")
                if isinstance(raw_fixes, list):
                    fix_str = "\n".join(str(x).strip() for x in raw_fixes if str(x).strip())
                else:
                    fix_str = str(raw_fixes or "").strip()
                form = obj.get(imagination.FORM_KEY)
                return {
                    **({imagination.FORM_KEY: max(0.0, min(10.0, float(form)))} if isinstance(form, (int, float)) and not isinstance(form, bool) else {}),
                    "score_0_10": float(obj.get("score_0_10", 6.0)),
                    "approved": bool(obj.get("approved", False)),
                    "strengths": [str(s) for s in (obj.get("strengths") or [])[:5]],
                    "defects": [str(d) for d in (obj.get("defects") or [])[:8]],
                    "concrete_fix_instructions": fix_str,
                    **critic_list.read(obj),
                    "raw": raw_text[:600],
                }
        except Exception:
            logger.warning("Failed to parse critic JSON response", exc_info=True)
    return {
        "score_0_10": 5.5,
        "approved": False,
        "strengths": [],
        "defects": ["Krytyk zwrócił odpowiedź opisową zamiast JSON"],
        "concrete_fix_instructions": raw_text.strip()[:900],
        "raw": raw_text[:600],
    }


def _deterministic_critic_baseline(
    spec: BionicSpec,
    validation: Dict[str, Any],
    solver_meta: Dict[str, Any],
    print_report: Dict[str, Any],
    bed_fit: Dict[str, Any],
    runtime_error: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute objective engineering score and hard defects from real geometry & FEM."""
    score = 9.0
    defects: List[str] = []
    strengths: List[str] = []
    fixes: List[str] = []

    if runtime_error:
        return {
            "score_0_10": 1.0,
            "approved": False,
            "strengths": [],
            "defects": [f"Błąd generacji bryły 3D: {runtime_error}"],
            "concrete_fix_instructions": (
                f"Generacja siatki nie powiodła się ({runtime_error}). "
                "Upewnij się, że w granicach bounding_box_mm [-Ex/2..+Ex/2, -Ey/2..+Ey/2, -Ez/2..+Ez/2] "
                "istnieje co najmniej jedna spójna objętość (solid_body / strokes o promieniu >= 2.5 mm / anchor+load)."
            ),
        }

    for err in validation.get("errors", []):
        score -= 2.5
        defects.append(f"Walidacja: {err}")
    for warn in validation.get("warnings", [])[:3]:
        score -= 0.4
        defects.append(f"Ostrzeżenie: {warn}")

    faces = int(solver_meta.get("faces") or 0)
    comps_raw = solver_meta.get("connected_components")
    comps = int(comps_raw) if comps_raw is not None else 1
    wt = bool(print_report.get("is_watertight", False))
    sf = float(solver_meta.get("safety_factor") or 0.0)
    target_sf = max(1.0, float(spec.optimizer.target_safety_factor or 2.0))
    checked = solver_meta.get("final_check")
    verdict = (checked.get("verdict") if isinstance(checked, dict) else None) or {}
    fails = verdict.get("status") == "fail"
    overhang = float(print_report.get("best_orientation_overhang_pct") or 0.0)
    fits = bool((bed_fit or {}).get("fits_on_bed", True))

    if faces < 150:
        score -= 4.5
        defects.append(f"Zbyt mało ścianek siatki ({faces}) — model zapadł się lub jest pusty.")
        fixes.append(
            "Zwiększ volume_fraction, promienie strokes (min. 2.5 mm) albo użyj archetype='organic_sculpt' z solid_body/strokes."
        )
    else:
        strengths.append(f"Siatka zawiera {faces} trójkątów")

    if comps == 0:
        score -= 4.0
        defects.append("Brak spójnych komponentów bryły (connected_components=0) — model jest pusty lub niepoprawny.")
        fixes.append("Sprawdź wymiary i minimalne promienie stref oraz krzywych strokes.")
    elif comps > 1:
        score -= 3.2
        defects.append(f"Bryła rozpadła się na {comps} rozłącznych wysp (connected_components={comps})!")
        fixes.append(
            "Połącz wszystkie wyspy wspólnymi strefami solid_body lub nachodzącymi na siebie profilami spine/plate o wspólnym punkcie węzłowym."
        )
    elif faces >= 150:
        strengths.append("Jednolita spójna bryła (1 komponent)")

    if not wt:
        score -= 1.8
        defects.append("Siatka nie jest w pełni szczelna (non-watertight).")
        fixes.append("Oddal wycięcia keep_out minimalnie od krawędzi ścianek lub zwiększ grubość detali.")
    elif faces >= 150:
        strengths.append("Siatka szczelna (watertight manifold)")

    kt = float(solver_meta.get("stress_concentration_kt") or solver_meta.get("fem_kt_ratio") or 1.0)
    hotspots = solver_meta.get("stress_hotspots_mm") or []

    if 0.0 < sf < min(1.15, target_sf * 0.65):
        score -= 2.4
        defects.append(f"Krytycznie niski współczynnik bezpieczeństwa MES SF={sf:.2f} (cel >={target_sf:.2f}).")
        fixes.append(
            "Zwiększ volume_fraction (+0.10), pogrub przekroje przy anchor/load lub zmień construction_mode na exoskeleton_ribs/solid_shell."
        )
    elif 0.0 < sf < target_sf:
        score -= 0.9
        defects.append(f"Niski zapas wytrzymałości MES SF={sf:.2f} (docelowo >={target_sf:.2f}).")
        fixes.append("Dodaj żebra wzmacniające lub zwiększ volume_fraction o ~0.06.")
    elif fails:                                                        # e.g. one overloaded place: the factor alone does not show it
        score -= 0.9
        defects.append(f"Kontrola gotowej bryły: {verdict.get('pl')}")
    elif sf >= target_sf:
        strengths.append(f"Wytrzymałość MES spełnia cel (SF={sf:.2f} >= {target_sf:.2f})")

    fc_rep = solver_meta.get("final_check")
    if isinstance(fc_rep, dict) and not fc_rep.get("error") and fc_rep.get("load_path_ok") is False:
        score -= 2.2
        defects.append("Weryfikacja final_check wykazała przerwaną ścieżkę sił w gotowej bryle (load_path_ok=False).")
        fixes.append("Zwiększ grubość ścianki/przekroje w węzłach nośnych i usuń zbyt głębokie wycięcia w strefach obciążonych.")

    if faces >= 150:
        if kt > 3.0:
            score -= min(1.8, (kt - 2.5) * 0.65)
            hs_str = ", ".join(str([round(float(c), 1) for c in h]) for h in hotspots[:2]) if hotspots else "węzłowe"
            defects.append(f"Wykryto koncentrację naprężeń (Kt={kt:.2f} > 3.0) w węzłach [{hs_str}].")
            fixes.append(
                f"Wykryto koncentrację naprężeń (Kt={kt:.2f}) w węzłach {hotspots} – dodaj bioniczne zastrzały łukowe 3D i powiększ wyoblenia węzłów."
            )
        elif kt > 2.35:
            score -= round((kt - 2.35) * 0.45, 2)
            fixes.append(
                f"Podwyższone spiętrzenie naprężeń (Kt={kt:.2f}) w węzłach {hotspots} – homogenizuj wyoblenia i zastrzały w kolejnych iteracjach."
            )
        else:
            score = min(10.0, score + 0.42)
            strengths.append(f"Równomierny rozkład naprężeń bionicznych (Kt={kt:.2f} <= 2.35)")

    thin_pct = float(print_report.get("thin_wall_pct") if print_report.get("thin_wall_pct") is not None else (solver_meta.get("thin_wall_pct") if solver_meta.get("thin_wall_pct") is not None else 0.0))
    wall_target = float(print_report.get("min_wall_target_mm") if print_report.get("min_wall_target_mm") is not None else (solver_meta.get("min_wall_target_mm") if solver_meta.get("min_wall_target_mm") is not None else 1.2))
    nozzle_mm = float(print_report.get("nozzle_mm") if print_report.get("nozzle_mm") is not None else (solver_meta.get("nozzle_mm") if solver_meta.get("nozzle_mm") is not None else getattr(spec.bionic, "nozzle_mm", 0.4)))
    measured_min_w = float(print_report.get("measured_min_wall_mm") if print_report.get("measured_min_wall_mm") is not None else (solver_meta.get("measured_min_wall_mm") if solver_meta.get("measured_min_wall_mm") is not None else wall_target))
    flair = float(getattr(spec.bionic, "bionic_flair", 0.55))
    active_modes = resolve_active_construction_modes(spec)

    if (
        faces >= 150
        and float(getattr(spec.bionic, "hollow_wall_mm", 0.0)) <= 0.05
        and (
            flair >= 0.70
            or any(
                m in ("openwork_lattice", "skeletal_truss", "geodesic_diagrid", "graded_cellular", "exoskeleton_ribs", "hyper_spatial")
                for m in active_modes
            )
        )
        and sf > max(28.0, target_sf * 14.0)
        and thin_pct < 5.0
    ):
        score -= 0.75
        defects.append(
            f"Bryła jest nadmiernie monolityczna / przewymiarowana (SF={sf:.1f} >> cel {target_sf:.1f}) kosztem lekkości."
        )
        fixes.append(
            "Odchudź lite płyty i przekroje (zmniejsz volume_fraction, spłaszczenie flatten_z płyt lub promienie w strefach niskich naprężeń), dodaj wycięcia (cutout/keep_out) w strefach martwych i oprzyj sztywność na hierarchii rozgałęzionych żeber/prętów."
        )

    gc_count = int(solver_meta.get("ground_contact_count") or 0)
    gc_area = float(solver_meta.get("ground_contact_area_mm2") or 0.0)
    gc_gap = float(solver_meta.get("ground_max_coplanar_gap_mm") or 0.0)
    gc_uplift = bool(solver_meta.get("ground_uplift_detected", False))
    gc_max_p = float(solver_meta.get("ground_max_pressure_mpa") or 0.0)
    if gc_count > 0:
        if gc_gap > 0.5:
            score -= 1.2
            defects.append(f"Nierówne podparcie na podłożu (różnica poziomów stóp {gc_gap:.1f} mm > 0.5 mm).")
            fixes.append("Wyrównaj punkty styku z podłożem (`ground_contact`) na wspólnej płaszczyźnie Z i włącz `flat_base_cut=True`.")
        if gc_area < max(18.0, 12.0 * gc_count):
            score -= 1.0
            defects.append(f"Zbyt małe pole styku z podłożem ({gc_area:.1f} mm²) — zaokrąglone lub punktowe końcówki nóg!")
            fixes.append("Powiększ promienie stref `ground_contact` i włącz `flat_base_cut=True`, aby uzyskać płaskie stopy rozkładające nacisk.")
        else:
            strengths.append(f"Płaskie stopy styku z podłożem ({gc_count} pkt, {gc_area:.0f} mm², max docisk {gc_max_p:.2f} MPa)")
        if spec.bionic.archetype == "organic_sculpt" and gc_area > 0.0:
            leg_radii = []
            for st in spec.strokes:
                if st.kind == "spine" and len(st.points) >= 2:
                    zs_st = [float(p[2]) for p in st.points]
                    if max(zs_st) - min(zs_st) >= 12.0:
                        r_low = float(st.radius_start) if st.points[0][2] <= st.points[-1][2] else float(st.radius_end)
                        leg_radii.append(r_low)
            if leg_radii:
                r_leg_ref = (
                    max(leg_radii)
                    if len(leg_radii) >= 2 and max(leg_radii) >= 1.22 * min(leg_radii)
                    else (sum(leg_radii) / len(leg_radii))
                )
                r_foot_avg = math.sqrt(gc_area / (gc_count * math.pi))
                foot_ratio = 2.25 if flair >= 0.70 else 2.05
                foot_add = 5.8 if flair >= 0.70 else 5.2
                if r_foot_avg > max(r_leg_ref * foot_ratio, r_leg_ref + foot_add):
                    score -= 0.8
                    defects.append(
                        f"Zbyt masywne, kopytowate stopy styku z podłożem względem podpór "
                        f"(r_stopy={r_foot_avg:.1f} mm vs r_podpory={r_leg_ref:.1f} mm)."
                    )
                    fixes.append(
                        f"Zmniejsz `ground_contact.radius` do ok. 1.2× promienia dochodzącej podpory (~{max(4.5, r_leg_ref * 1.2):.1f} mm), aby wyeliminować efekt kopyta."
                    )
        tip = checked.get("tipping") if isinstance(checked, dict) and not checked.get("error") else None
        standing = isinstance(tip, dict) or isinstance(checked, dict) and bool(checked.get("foundation"))
        if isinstance(tip, dict) and tip.get("ok") is False:         # the real sum over tipping; the rough one below glues the feet to the floor, so a leg that bends "pulls" although the thing stands firmly
            score -= 0.8
            defects.append(tipping_words(tip)[0])
        if gc_uplift and not standing:
            score -= 0.8
            defects.append("Wykryto odrywanie / ujemną reakcję na jednym z punktów styku z podłożem (ryzyko wywrotki).")
            fixes.append("Poszerz rozstaw nóg i stref `ground_contact` w kierunku działania siły poziomej.")

    design_scope = str(getattr(spec.bionic, "design_scope", "conceptual") or "conceptual")
    fw_enabled = bool(getattr(getattr(spec.bionic, "formwork", None), "enabled", False))
    dfam_enforced = (
        (design_scope == "print_3d")
        or fw_enabled
        or bool(print_report.get("dfam_enforced", False))
    )
    explicit_thin_report = ("thin_wall_pct" in print_report) and float(print_report.get("thin_wall_pct") or 0.0) > 25.0

    if dfam_enforced and overhang > 36.0:
        score -= 0.7
        defects.append(f"Dużo zwisów do druku ({overhang:.1f}% > 36%).")
        fixes.append("Rozważ łagodniejsze kąty (max_overhang_deg=45, enforce_overhang=true) lub płaską powierzchnię podparcia w Z=0.")

    if (dfam_enforced or explicit_thin_report) and thin_pct > 15.0:
        score -= min(2.0, thin_pct / 20.0)
        defects.append(
            f"Zbyt cienkie ścianki dla dyszy {nozzle_mm:.2f} mm: {thin_pct:.1f}% stref poniżej {wall_target:.2f} mm (p5={measured_min_w:.2f} mm)."
        )
        fixes.append(
            f"Zwiększ `cortical_shell_mm` (>= {wall_target:.1f} mm) / promienie prętów `OrganicStroke` lub zmień `nozzle_mm`."
        )
    elif dfam_enforced and thin_pct <= 12.0 and measured_min_w >= 0.78 * wall_target and faces >= 150:
        strengths.append(f"Grubość ścianek DfAM OK (p5={measured_min_w:.2f} mm >= {wall_target:.2f} mm dla dyszy {nozzle_mm:.2f} mm)")

    if dfam_enforced and not fits:
        score -= 0.5
        strengths.append("Wymiary przekraczają pojedynczy stół — Etap 4 automatycznie podzieli model na części")

    score = max(0.0, min(10.0, round(score, 2)))
    hard_fail = (
        bool(validation.get("errors"))
        or faces < 150
        or comps != 1
        or not wt
        or (0.0 < sf < target_sf)
        or fails
    )
    return {
        "score_0_10": score,
        "approved": (not hard_fail) and score >= 7.8,
        "strengths": strengths,
        "defects": defects,
        "concrete_fix_instructions": " ".join(fixes) if fixes else format_validation_feedback(validation),
    }


def _combine_critics(det: Dict[str, Any], llm_critic: Optional[Dict[str, Any]], free: bool = False) -> Dict[str, Any]:
    """Combine hard objective verification with visual/semantic LLM critique.

    `free`: the user asked for a bold form. The mark for the silhouette then weighs most and a margin that is too small does not cap it (the verdict
    of the check says so in its own words); a body that fell apart still loses. The advice for the next round comes from the critic alone.
    """
    if not llm_critic:
        return det
    hard_veto = not det["approved"] and any(
        "connected_components" in d or "Walidacja:" in d or "watertight" in d or "SF=" in d or "Kontrola gotowej bryły:" in d or "Błąd generacji" in d
        for d in det["defects"]
    )
    combined_score = round(0.45 * float(det["score_0_10"]) + 0.55 * float(llm_critic["score_0_10"]), 2)
    form = llm_critic.get(imagination.FORM_KEY)
    if free:
        combined_score = round(0.25 * float(det["score_0_10"]) + 0.25 * float(llm_critic["score_0_10"]) + 0.5 * float(llm_critic["score_0_10"] if form is None else form), 2)
        broken = any(k in d for d in det["defects"] for k in ("connected_components", "Walidacja:", "watertight", "Błąd generacji", "Zbyt mało ścianek"))
        if broken:
            combined_score = min(combined_score, float(det["score_0_10"]))
    if hard_veto and not free:
        combined_score = min(combined_score, float(det["score_0_10"]))

    seen = set()
    all_defects: List[str] = []
    for d in det["defects"] + llm_critic.get("defects", []):
        key = d.strip().lower()
        if key and key not in seen:
            seen.add(key)
            all_defects.append(d)

    all_strengths = det["strengths"][:] + [
        s for s in llm_critic.get("strengths", []) if s not in det["strengths"]
    ]
    clean_msg = "Specyfikacja BionicSpec przeszła walidację deterministyczną bez uwag krytycznych."
    fix_parts = [
        p
        for p in ("" if (free or critic_list.FIXES in llm_critic) and llm_critic.get("concrete_fix_instructions") else det.get("concrete_fix_instructions", ""), llm_critic.get("concrete_fix_instructions", ""))
        if p and p != clean_msg
    ]
    return {
        "score_0_10": combined_score,
        **({imagination.FORM_KEY: form} if form is not None else {}),
        "approved": (not hard_veto) and bool(det["approved"]) and bool(llm_critic.get("approved", False)),
        "strengths": all_strengths[:6],
        "defects": all_defects[:10],
        "concrete_fix_instructions": "\n".join(fix_parts).strip(),
        **{k: llm_critic[k] for k in (critic_list.FIXES, critic_list.REDRAW) if k in llm_critic},
    }


def _analyze_bed_fit_bbox(spec: BionicSpec) -> Dict[str, Any]:
    bx, by, bz = spec.bounding_box_mm
    bed = spec.bionic.printer_bed_mm
    overflow = [ax for ax, e, b in zip(("X", "Y", "Z"), (bx, by, bz), bed) if e > b]
    return {
        "fits_on_bed": len(overflow) == 0,
        "part_extents_mm": [round(bx, 1), round(by, 1), round(bz, 1)],
        "bed_mm": [round(bed[0], 1), round(bed[1], 1), round(bed[2], 1)],
        "overflow_axes": overflow,
    }


def _wants_final_body_check(spec: BionicSpec, stop_at_stage: int = 4) -> bool:
    if int(stop_at_stage) < 3:
        return False
    opt = getattr(spec, "optimizer", None)
    if opt is None:
        return False
    return (
        str(getattr(opt, "sf_source", "coarse") or "coarse") == "final_body"
        or str(getattr(opt, "final_check", "off") or "off") == "auto"
    )


def _apply_iter_final_check_sf(spec: BionicSpec, solver_meta: Dict[str, Any], fc: Dict[str, Any]) -> None:
    """Mirror app._apply_sf_source semantics inside the iterative AI loop."""
    solver_meta.setdefault("safety_factor_coarse", solver_meta.get("safety_factor"))
    from biotopo.engine.final_check import apply_final_verdict

    fc["safety_factor_coarse"] = solver_meta.get("safety_factor_coarse")
    wants_final = str(getattr(spec.optimizer, "sf_source", "coarse") or "coarse") == "final_body"
    solver_meta["sf_source_requested"] = "final_body" if wants_final else "coarse"
    if wants_final and fc.get("sf_p98") is not None and not fc.get("error"):
        solver_meta["safety_factor"] = float(fc["sf_p98"])
        solver_meta["sf_source"] = "final_body"
    elif wants_final:
        solver_meta["sf_source"] = "coarse"
        solver_meta["strength_target_met"] = False
    apply_final_verdict(solver_meta, fc)


CHARACTER_KEYS = ("bio_pattern", "bio_patterns_mix", "construction_mode", "construction_modes_mix")
LOOP_CHECK_ELEMENTS = 80_000                                          # the same quick grid for every iteration; a body close to the need gets the grid of the verdict (`check_of_a_round`)


def _judged(solver_meta: Dict[str, Any]) -> Dict[str, Any]:
    """`solver_meta` with the safety factor the loop judges by: of the finished body when it was checked, else the rough estimate.

    `optimizer.sf_source` is written by the AI; with 'coarse' in it an estimate of 99 used to win over a checked body.
    """
    if not is_checked(solver_meta):
        return solver_meta
    fc = solver_meta["final_check"]
    layers = fc.get("orthotropic") if fc.get("strength_criterion") == "tsai_wu" else None
    sf = layers.get("sf_tsai_wu_p98") if isinstance(layers, dict) else fc.get("sf_p98")
    return solver_meta if sf is None else {**solver_meta, "safety_factor": float(sf), "sf_source": "final_body"}


def _format_final_check_summary(solver_meta: Dict[str, Any]) -> str:
    fc = solver_meta.get("final_check")
    said = [n["pl"] for n in collect_notices(solver_meta, fc if isinstance(fc, dict) else None) if n["level"] == "warning" and n["code"] not in FOR_THE_USER]
    remarks = f", UWAGI PROGRAMU: {' '.join(said)}" if said else ""
    if not isinstance(fc, dict):
        return remarks
    if fc.get("error"):
        return f", FinalBody error: {fc['error']}{remarks}"
    verdict = fc.get("verdict") if isinstance(fc.get("verdict"), dict) else {}
    return (
        f", sf_source={solver_meta.get('sf_source', 'coarse')}"
        f", FinalBody SF(p98)={fc.get('sf_p98')}"
        f", coarse_SF={solver_meta.get('safety_factor_coarse')}"
        f", load_path_ok={fc.get('load_path_ok')}"
        + (f", WERDYKT GOTOWEJ BRYŁY: {verdict['pl']}" if verdict.get("pl") else "")
        + remarks
    )


def _evaluate_spec_geometry(
    spec: BionicSpec,
    work_dir: Path,
    preview_path: Path,
    eval_quality: str = "standard",
    save_fem_preview: bool = False,
    stop_at_stage: int = 4,
    final_check_max_elements: int = 80_000,
    check: bool = True,
    one_grid: bool = False,
) -> Tuple[Optional[Any], Dict[str, Any], Dict[str, Any], Dict[str, Any], Optional[Path], Optional[Any], Optional[str]]:
    """Run Stages 2-4 + optional final_check + 4-view software raster render safely for an iteration."""
    eval_spec = spec.model_copy(deep=True)
    if eval_quality in ("draft", "standard", "high", "ultra"):
        eval_spec.bionic.mesh_quality = eval_quality  # type: ignore[assignment]
    if one_grid:                                                     # a cell the AI wrote itself (up to 8 million of them) went past the usual grid of the rounds and filled the memory
        eval_spec.bionic.voxel_size_mm = None

    seconds: Dict[str, float] = {}
    clock = [time.perf_counter()]

    def lap(name: str) -> None:
        now = time.perf_counter()
        seconds[name], clock[0] = round(now - clock[0], 1), now

    try:
        fem_res, dims = run_fem_analysis_and_optimization(eval_spec)
        lap("forces")
        fem_metrics = build_fem_metrics(eval_spec, fem_res, *dims)
        if save_fem_preview:
            preview_mesh = build_fem_preview_mesh(fem_res, *dims, eval_spec)
            preview_mesh.export(str(Path(work_dir) / "latest_fem_preview.ply"))

        mesh, solver_meta = generate_bionic_mesh(
            eval_spec,
            work_dir,
            cached_fem=(fem_res, *dims),
        )
        solver_meta = {**fem_metrics, **solver_meta}
        lap("body")
        if check and _wants_final_body_check(eval_spec, stop_at_stage) and mesh is not None and len(getattr(mesh, "faces", ())) >= 150:
            try:
                from biotopo.engine.final_check import check_of_a_round

                fc = check_of_a_round(eval_spec, mesh, int(final_check_max_elements))
            except MemoryError:
                fc = {"error": "Za mało pamięci na sprawdzenie tej rundy.", "error_en": "Not enough memory to check this round."}
            except Exception as fc_exc:
                fc = {"error": f"{type(fc_exc).__name__}: {fc_exc}"}
            _apply_iter_final_check_sf(eval_spec, solver_meta, fc)
        lap("check")
        print_report = analyze_3d_printability(mesh, eval_spec, solver_meta=solver_meta)
        bed_fit = analyze_bed_fit(mesh, eval_spec.bionic.printer_bed_mm)
        print_report["bed_fit"] = bed_fit
        spec_eff = apply_effective_load_direction(eval_spec)
        render_multiview_sheet(
            mesh,
            preview_path,
            project_name=eval_spec.project_name,
            meta={**solver_meta, **print_report},
            zones=spec_eff.zones,
            strokes=spec_eff.strokes,
            annotate_engineering_grid=True,
        )
        lap("pictures")
        solver_meta["seconds"] = seconds
        return mesh, solver_meta, print_report, bed_fit, preview_path, (fem_res, dims), None
    except DesignCancelledError:
        raise
    except Exception as exc:
        try:
            render_stage1_blueprint(eval_spec, preview_path)
            rendered: Optional[Path] = preview_path
        except Exception:
            logger.warning("Failed to render Stage 1 blueprint fallback", exc_info=True)
            rendered = None
        return None, {"faces": 0, "connected_components": 0}, {}, _analyze_bed_fit_bbox(eval_spec), rendered, None, str(exc)


def _validation_ok(validation: Dict[str, Any]) -> bool:
    """Return True when deterministic validator reported no errors (supports both is_valid & ok keys)."""
    if "is_valid" in validation:
        return bool(validation["is_valid"])
    return bool(validation.get("ok", len(validation.get("errors") or []) == 0))


def _candidate_rank_key(item: Dict[str, Any]) -> Tuple[int, int, int, int, float]:
    val_ok = 1 if _validation_ok(item["validation"]) else 0
    faces_ok = 1 if int(item["solver_meta"].get("faces") or 0) >= 150 else 0
    comps_raw = item["solver_meta"].get("connected_components")
    single_comp = 1 if (int(comps_raw) if comps_raw is not None else 99) == 1 else 0
    wt = 1 if item["print_report"].get("is_watertight") else 0
    score = float(item["critic"].get("score_0_10") or 0.0)
    return (faces_ok, single_comp, val_ok, wt, score)


def _best_candidate(candidates: List[Dict[str, Any]], stop_at_stage: int = 4) -> Dict[str, Any]:
    """The best design so far. While the finished body is checked, one whose check broke does not win with one that was checked;
    when the user has switched the check off, all are compared alike."""
    checking = _wants_final_body_check(candidates[-1]["spec"], stop_at_stage)

    def key(item: Dict[str, Any]) -> Tuple[Any, ...]:
        *sound, score = _candidate_rank_key(item)
        return (*sound, checking and is_checked(item["solver_meta"]), score)

    best = candidates[0]
    for c in candidates[1:]:                                         # a corrected body was compared with the best one of its time (`critic_list.takes_place`)
        if c["stays"] if c.get("mended") is not None else _wins(best, c, key, checking):
            best = c
    return best


def _wins(old: Dict[str, Any], new: Dict[str, Any], key: Callable[[Dict[str, Any]], Tuple[Any, ...]], checking: bool) -> bool:
    """A design drawn anew against the best one so far: by its mark, but the first that meets the required strength wins also with a mark a little lower, and one that lost it never wins."""
    a, b = key(old), key(new)
    if checking and is_checked(old["solver_meta"]) and is_checked(new["solver_meta"]) and b[:-1] >= a[:-1]:
        fa, fb = old["solver_meta"]["final_check"], new["solver_meta"]["final_check"]
        if b[:-1] == a[:-1] and critic_list.meets(fa) and not critic_list.meets(fb):
            return False
        if critic_list.first_to_meet(fa, fb) and b[-1] > a[-1] - critic_list.MUCH_UGLIER:
            return True
    return b > a and not (checking and _worse_verdict(old, new))


def _worse_verdict(old: Dict[str, Any], new: Dict[str, Any]) -> bool:
    """Both were checked and the new one meets the requirements worse: then no mark for the looks makes it the best."""
    if not (is_checked(old["solver_meta"]) and is_checked(new["solver_meta"])) or _candidate_rank_key(new)[:4] > _candidate_rank_key(old)[:4]:
        return False
    return _ORDER.get(status(new["solver_meta"]["final_check"]), 0) < _ORDER.get(status(old["solver_meta"]["final_check"]), 0)


def _view(c: Dict[str, Any], looks: Optional[float]) -> Dict[str, Any]:
    """What `critic_list` compares of a round."""
    fc = c["solver_meta"].get("final_check")
    return {"fc": fc if isinstance(fc, dict) else {}, "volume": float(c.get("volume") or 0.0), "looks": looks, "whole": _candidate_rank_key(c)[:4]}


def _mend(base: Dict[str, Any], last: Dict[str, Any], words: str, former: Dict[str, Any]) -> Dict[str, Any]:
    """The list of the critic on the best body so far, by the program alone. When nothing of it can be done, the program slims and strengthens by its own rule (`rounds.plan`)."""
    from biotopo.engine import rounds
    from biotopo.engine.topo_solver import estimate_solver_voxel_mm

    spec, fc = base["spec"], base["solver_meta"].get("final_check")
    as_built = spec.model_copy(deep=True)                            # the rounds are built on the usual grid, also when the finished body gets a finer one
    if as_built.bionic.mesh_quality in ("high", "ultra"):
        as_built.bionic.mesh_quality = "standard"
    as_built.bionic.voxel_size_mm = None
    voxel, bounds = float(estimate_solver_voxel_mm(as_built)), base["mesh"].bounds if base.get("mesh") is not None else None
    keep = rounds.given_sizes(spec, words)
    source = last if last is base or last.get("mended") is not None else base      # a design drawn anew that did not win takes its list with it
    fixes = [] if source.get("list_used") else source["critic"].get(critic_list.FIXES) or []
    source["list_used"] = True
    got = mending.carry_out(spec, fixes, fc if isinstance(fc, dict) else None, voxel, bounds, keep, former, valid=lambda q: len(validate_bionic_spec(q)["errors"]))
    if got["done"] or bounds is None or not isinstance(fc, dict):
        return got
    try:
        own = rounds.plan(spec, fc, voxel, bounds, keep, slim=not spec.slimmed_to, volume_mm3=float(base.get("volume") or 0.0))
    except (RuntimeError, ValueError, MemoryError):                  # nothing is known about the thicknesses of this body
        own = None
    if own is None:
        return got
    new = {q["name"]: OrganicStroke.model_validate(q) for q in own["patch"].get("upsert_strokes") or []}
    out = spec.model_copy(deep=True)
    out.strokes = [new.get(st.name, st) for st in out.strokes]
    if (own["patch"].get("bionic") or {}).get("joint_blend_mm"):
        out.bionic.joint_blend_mm = own["patch"]["bionic"]["joint_blend_mm"]
    pl, en = rounds._change_words(own)
    was = {st.name: st.model_dump(mode="json") for st in spec.strokes if st.name in new}
    return {**got, "spec": out, "before": was, "done": [{"n": 0, "do": "own", "part": "", "parts": sorted(new), "why": "", "pl": f"program sam: {pl}", "en": f"the program itself: {en}"}]}


def _let_go(candidates: List[Dict[str, Any]], stop_at_stage: int = 4) -> None:
    """Only the best round keeps its body and its calculation in the memory; the others are needed as numbers."""
    best = _best_candidate(candidates, stop_at_stage)
    for c in candidates:
        if c is not best:
            c["mesh"] = c["fem_tuple"] = None


def _dist_pt_to_segment(p: Tuple[float, float, float], a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    ax, ay, az = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    denom = ax * ax + ay * ay + az * az
    if denom < 1e-6:
        return math.dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * ax + (p[1] - a[1]) * ay + (p[2] - a[2]) * az) / denom))
    proj = (a[0] + t * ax, a[1] + t * ay, a[2] + t * az)
    return math.dist(p, proj)


def _min_dist_point_to_stroke(pt: Tuple[float, float, float], stroke: OrganicStroke) -> float:
    pts = stroke.points or []
    if not pts:
        return float("inf")
    if len(pts) == 1 or stroke.kind == "ring":
        return max(0.0, math.dist(pt, pts[0]) - float(stroke.radius_start))
    best = float("inf")
    for i in range(len(pts) - 1):
        d = _dist_pt_to_segment(pt, pts[i], pts[i + 1])
        if d < best:
            best = d
    return best


def _clamp_point_to_bbox(
    pt: Tuple[float, float, float],
    bbox_mm: Tuple[float, float, float],
    margin_frac: float = 0.94,
) -> Tuple[float, float, float]:
    hx, hy, hz = [float(b) * 0.5 * margin_frac for b in bbox_mm]
    return (
        round(max(-hx, min(hx, float(pt[0]))), 2),
        round(max(-hy, min(hy, float(pt[1]))), 2),
        round(max(-hz, min(hz, float(pt[2]))), 2),
    )


def _point_near_void_obstacle(pt: Tuple[float, float, float], spec: BionicSpec, pad_mm: float = 4.0) -> bool:
    for z in spec.zones:
        if z.role in ("keep_out", "opening"):
            if math.dist(pt, z.center) < max(z.radius, getattr(z, "hole_radius", 0.0)) + pad_mm:
                return True
    for st in spec.strokes:
        if st.kind == "cutout" and _min_dist_point_to_stroke(pt, st) < max(st.radius_start, st.radius_end) + pad_mm:
            return True
    return False


def _deflect_waypoint(
    p0: Tuple[float, float, float],
    p1: Tuple[float, float, float],
    pm: Tuple[float, float, float],
    spec: BionicSpec,
) -> Tuple[float, float, float]:
    scale_ref = max(1.0, max(spec.bounding_box_mm) / 180.0)
    pad_obs = 4.0 * scale_ref
    if not _point_near_void_obstacle(pm, spec, pad_mm=pad_obs):
        return _clamp_point_to_bbox(pm, spec.bounding_box_mm)
    # Try subtle vertical / lateral shifts to detour around cutouts/keep_outs
    d_shift = round(14.0 * scale_ref, 2)
    for shift in ((0.0, 0.0, -d_shift), (0.0, 0.0, d_shift), (d_shift, 0.0, 0.0), (-d_shift, 0.0, 0.0), (0.0, d_shift, 0.0), (0.0, -d_shift, 0.0)):
        cand = (pm[0] + shift[0], pm[1] + shift[1], pm[2] + shift[2])
        if not _point_near_void_obstacle(cand, spec, pad_mm=pad_obs):
            return _clamp_point_to_bbox(cand, spec.bounding_box_mm)
    return _clamp_point_to_bbox(pm, spec.bounding_box_mm)


def apply_fem_guided_bionic_morphing(
    spec: BionicSpec,
    prev_meta: Dict[str, Any],
    next_iteration: int,
    keep_form: bool = False,
) -> Tuple[BionicSpec, List[str]]:
    """
    Autonomously evolve 3D geometry between iterations based on FEM Von Mises stress hotspots,
    dead zones, safety factor, and stress concentration factor Kt (Mattheck SKO morphogenesis).

    `keep_form`: the form was designed by an AI from the words of the user. Then only sections, blends and feet follow the stresses;
    no members are added and no pattern is switched on: the AI gets the same numbers and changes its form itself.
    """
    updated = spec.model_copy(deep=True)
    changes: List[str] = []
    if next_iteration < 2:
        return updated, changes
    drawn, look = len(updated.strokes), {k: getattr(updated.bionic, k) for k in ("bio_pattern", "bio_patterns_mix", "construction_mode", "trabecular_porosity")}

    hotspots = [tuple(float(v) for v in h[:3]) for h in (prev_meta.get("stress_hotspots_mm") or []) if len(h) >= 3]
    low_zones = [tuple(float(v) for v in z[:3]) for z in (prev_meta.get("low_stress_zones_mm") or []) if len(z) >= 3]
    sf = float(prev_meta.get("safety_factor") or 0.0)
    target_sf = float(updated.optimizer.target_safety_factor)
    kt = float(prev_meta.get("stress_concentration_kt") or prev_meta.get("fem_kt_ratio") or 1.0)
    is_hollow = float(getattr(updated.bionic, "hollow_wall_mm", 0.0)) > 0.05
    max_dim = max(updated.bounding_box_mm)
    scale_ref = max(1.0, max_dim / 180.0)
    prox_tol = max(28.0, max_dim * 0.16)

    bx, by, bz = updated.bounding_box_mm
    anchors = [z for z in updated.zones if z.role in ("anchor", "ground_contact")]
    loads = [z for z in updated.zones if z.role == "load"]
    need_reinforce = (0.0 < sf < target_sf * 1.15) or (kt > 3.0)
    is_organic_sculpt = updated.bionic.archetype == "organic_sculpt"
    fw = getattr(updated.bionic, "formwork", None)
    is_formwork = bool(fw is not None and fw.enabled)

    if is_formwork and fw is not None:
        # Formwork shells and removable molds require continuous sealed skin without porous bio_pattern perforation
        if updated.bionic.construction_mode != "solid_shell":
            updated.bionic.construction_mode = "solid_shell"
            changes.append("Szalunek: zachowano szczelny tryb solid_shell")
        if updated.bionic.bio_pattern != "solid":
            updated.bionic.bio_pattern = "solid"
            changes.append("Szalunek: zachowano gładki wzór solid dla szczelności formy")

        fwr = prev_meta.get("formwork_report") or {}
        if fwr.get("wall_pressure_ok") is False:
            rec_w = float(fwr.get("recommended_wall_mm") or fw.wall_mm)
            new_w = min(40.0, max(round(float(fw.wall_mm) * 1.18, 2), round(rec_w, 2)))
            if new_w > float(fw.wall_mm) + 0.05:
                fw.wall_mm = new_w
                changes.append(f"Szalunek: zwiększono grubość ścianki do {new_w} mm pod ciśnienie zalewu")
            if float(fwr.get("peak_pressure_kpa") or 0.0) >= 50.0 and not fw.internal_ties:
                fw.internal_ties = True
                changes.append("Szalunek: aktywowano wewnętrzne żebra spinające (anti-bulge)")

        if fwr.get("flowability_ok") is False:
            rec_pour = float(((fwr.get("composite") or {}).get("recommended_pour_mm")) or fw.pour_port_mm)
            new_pour = min(80.0, max(float(fw.pour_port_mm), round(rec_pour, 1)))
            if new_pour > float(fw.pour_port_mm) + 0.1:
                fw.pour_port_mm = new_pour
                changes.append(f"Szalunek: poszerzono wlew do Ø{new_pour} mm dla płynnego przepływu")

        if need_reinforce and fw.mode == "stay_in_place":
            if not fw.rebar_channels:
                fw.rebar_channels = True
                changes.append("Szalunek: dodano przelotowe kanały pod pręty zbrojeniowe")
            else:
                reinf_obj = REINFORCEMENTS.get(fw.reinforcement)
                if reinf_obj and reinf_obj.kind != "none":
                    new_pct = min(float(reinf_obj.max_vol_pct), round(float(fw.reinforcement_pct) + 3.0, 1))
                    if new_pct > float(fw.reinforcement_pct) + 0.1:
                        fw.reinforcement_pct = new_pct
                        changes.append(f"Szalunek: zwiększono udział zbrojenia do {new_pct}%")

    def _next_blend_radius(mult: float) -> float:
        if is_organic_sculpt:
            cur = float(updated.bionic.organic_blend_radius)
            nxt = cur * (1.04 if kt > 2.6 else 1.0)
            return min(round(5.2 * scale_ref, 2), max(round(3.5 * min(scale_ref, 2.0), 2), round(nxt, 2)))
        return min(250.0, round(updated.bionic.organic_blend_radius * mult, 2))

    if next_iteration == 2:
        # 1. SKO cross-section calibration: thicken near Von Mises hotspots only when SF is tight or Kt is high; slim over-engineered dead spines
        for idx, st in enumerate(updated.strokes):
            if st.kind not in ("spine", "plate"):
                continue
            d_hot = min((_min_dist_point_to_stroke(h, st) for h in hotspots), default=float("inf"))
            d_low = min((_min_dist_point_to_stroke(lz, st) for lz in low_zones), default=float("inf"))
            if d_hot < prox_tol and need_reinforce:
                r0_new = min(5000.0, round(st.radius_start * 1.07, 2))
                r1_new = min(5000.0, round(st.radius_end * 1.07, 2))
                fz_new = (
                    min(max(st.flatten_z, 0.088), round(st.flatten_z * 1.05, 3))
                    if st.kind == "plate"
                    else st.flatten_z
                )
                updated.strokes[idx] = st.model_copy(
                    update={"radius_start": r0_new, "radius_end": r1_new, "flatten_z": fz_new}
                )
                changes.append(f"SKO +{st.name} (+7% w hotspotach naprężeń)")
            elif (not is_hollow) and sf >= target_sf * 1.8 and st.kind == "spine" and d_hot >= prox_tol and min(st.radius_start, st.radius_end) > 4.2 * scale_ref:
                r0_new = max(3.6 * scale_ref, round(st.radius_start * 0.94, 2))
                r1_new = max(3.6 * scale_ref, round(st.radius_end * 0.94, 2))
                updated.strokes[idx] = st.model_copy(
                    update={"radius_start": r0_new, "radius_end": r1_new}
                )
                changes.append(f"SKO -{st.name} (-6% redukcja nadmiarowego przekroju przy SF={sf:.1f})")
            elif (not is_hollow) and d_low < prox_tol and min(st.radius_start, st.radius_end) > 3.6 * scale_ref and kt <= 2.8:
                r0_new = max(2.8 * scale_ref, round(st.radius_start * 0.92, 2))
                r1_new = max(2.8 * scale_ref, round(st.radius_end * 0.92, 2))
                fz_new = max(0.08, round(st.flatten_z * 0.92, 3)) if st.kind == "plate" else st.flatten_z
                updated.strokes[idx] = st.model_copy(
                    update={"radius_start": r0_new, "radius_end": r1_new, "flatten_z": fz_new}
                )
                changes.append(f"SKO -{st.name} (-8% w strefie niskiego naprężenia)")

        if is_hollow:
            if need_reinforce:
                updated.bionic.hollow_wall_mm = min(200.0, round(updated.bionic.hollow_wall_mm * 1.06, 2))
            updated.bionic.organic_blend_radius = _next_blend_radius(1.20)
            if (
                (not any(s.name.startswith("monocoque_brace_") for s in updated.strokes))
                and len(anchors) >= 2
                and not (len(updated.strokes) >= 10 and sf >= target_sf)
            ):
                cx_a = sum(a.center[0] for a in anchors) / len(anchors)
                cy_a = sum(a.center[1] for a in anchors) / len(anchors)
                anc_sorted = sorted(anchors, key=lambda a: math.atan2(a.center[1] - cy_a, a.center[0] - cx_a))
                added_mb = 0
                if len(anc_sorted) >= 4:
                    pairs = [(anc_sorted[0], anc_sorted[2]), (anc_sorted[1], anc_sorted[3])]
                    for bi, (a0, a1) in enumerate(pairs, start=1):
                        p0, p1 = a0.center, a1.center
                        mid_arch = _deflect_waypoint(
                            p0,
                            p1,
                            (0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]), min(-bz * 0.18, min(p0[2], p1[2]))),
                            updated,
                        )
                        updated.strokes.append(
                            OrganicStroke(
                                name=f"monocoque_brace_{bi}",
                                kind="spine",
                                points=[
                                    _clamp_point_to_bbox(p0, updated.bounding_box_mm),
                                    mid_arch,
                                    _clamp_point_to_bbox(p1, updated.bounding_box_mm),
                                ],
                                radius_start=round(5.2 * scale_ref, 2),
                                radius_end=round(4.8 * scale_ref, 2),
                            )
                        )
                        added_mb += 1
                    front_pair = sorted(anchors, key=lambda a: a.center[0], reverse=True)[:2]
                    p_f0, p_f1 = front_pair[0].center, front_pair[1].center
                    mid_f = _deflect_waypoint(
                        p_f0,
                        p_f1,
                        (0.5 * (p_f0[0] + p_f1[0]), 0.5 * (p_f1[1] + p_f0[1]), max(-bz * 0.45, min(bz * 0.45, -2.0 * scale_ref))),
                        updated,
                    )
                    updated.strokes.append(
                        OrganicStroke(
                            name="monocoque_brace_3",
                            kind="spine",
                            points=[
                                _clamp_point_to_bbox(p_f0, updated.bounding_box_mm),
                                mid_f,
                                _clamp_point_to_bbox(p_f1, updated.bounding_box_mm),
                            ],
                            radius_start=round(4.8 * scale_ref, 2),
                            radius_end=round(4.8 * scale_ref, 2),
                        )
                    )
                    added_mb += 1
                else:
                    p0, p1 = anc_sorted[0].center, anc_sorted[1].center
                    mid_b = _deflect_waypoint(p0, p1, (0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]), 0.0), updated)
                    updated.strokes.append(
                        OrganicStroke(
                            name="monocoque_brace_1",
                            kind="spine",
                            points=[
                                _clamp_point_to_bbox(p0, updated.bounding_box_mm),
                                mid_b,
                                _clamp_point_to_bbox(p1, updated.bounding_box_mm),
                            ],
                            radius_start=round(4.8 * scale_ref, 2),
                            radius_end=round(4.8 * scale_ref, 2),
                        )
                    )
                    added_mb += 1
                changes.append(f"Dodano {added_mb} przestrzenne żebra klatki monocoque (wall={updated.bionic.hollow_wall_mm} mm)")
            if updated.bionic.bio_pattern == "solid":
                updated.bionic.bio_pattern = "voronoi_truss"
                changes.append("Aktywowano wewnętrzne użebrowanie Voronoi 3D")

        else:
            updated.bionic.organic_blend_radius = _next_blend_radius(1.18)
            has_arches = any(
                any(k in s.name.lower() for k in ("bionic_arch_", "dendrite_", "luk_sklepieniowy", "sklepieni", "vault"))
                for s in updated.strokes
            )
            has_armrests = any(
                any(k in s.name.lower() for k in ("podlokietnik", "armrest", "buttress", "boczn"))
                for s in updated.strokes
            )
            if not has_arches:
                support_spines = [
                    s for s in updated.strokes
                    if s.kind == "spine" and len(s.points) >= 2
                    and (max(p[2] for p in s.points) - min(p[2] for p in s.points)) >= max(14.0, max_dim * 0.14)
                ]
                horiz_plates = [
                    s for s in updated.strokes
                    if s.kind == "plate" and len(s.points) >= 2
                    and max(
                        max(p[0] for p in s.points) - min(p[0] for p in s.points),
                        max(p[1] for p in s.points) - min(p[1] for p in s.points),
                    ) > (max(p[2] for p in s.points) - min(p[2] for p in s.points)) * 1.35
                ]

                new_arches: List[OrganicStroke] = []
                if len(support_spines) >= 2:
                    if horiz_plates:
                        pts_pl = horiz_plates[0].points
                        cx_h = sum(p[0] for p in pts_pl) / len(pts_pl)
                        cy_h = sum(p[1] for p in pts_pl) / len(pts_pl)
                        cz_h = (sum(p[2] for p in pts_pl) / len(pts_pl)) - max(8.0, horiz_plates[0].radius_start * horiz_plates[0].flatten_z * 1.8)
                        hub_vault = (cx_h, cy_h, cz_h)
                    elif loads:
                        hub_vault = (
                            sum(l.center[0] for l in loads) / len(loads),
                            sum(l.center[1] for l in loads) / len(loads),
                            sum(l.center[2] for l in loads) / len(loads) - 0.06 * max_dim,
                        )
                    else:
                        hub_vault = (0.0, 0.0, -0.06 * max_dim)

                    mids: List[Tuple[OrganicStroke, Tuple[float, float, float]]] = []
                    for sp in support_spines:
                        pts_s = sp.points
                        p_low = min(pts_s, key=lambda p: p[2])
                        p_high = max(pts_s, key=lambda p: p[2])
                        p_top = (
                            0.25 * p_low[0] + 0.75 * p_high[0],
                            0.25 * p_low[1] + 0.75 * p_high[1],
                            0.25 * p_low[2] + 0.75 * p_high[2],
                        )
                        mids.append((sp, p_top))

                    cx_m = sum(m[1][0] for m in mids) / len(mids)
                    cy_m = sum(m[1][1] for m in mids) / len(mids)
                    ordered_mids = sorted(mids, key=lambda item: math.atan2(item[1][1] - cy_m, item[1][0] - cx_m))

                    n_sup = len(ordered_mids)
                    pairs_x = (
                        [(ordered_mids[i], ordered_mids[i + n_sup // 2]) for i in range(min(2, n_sup // 2))]
                        if n_sup >= 4
                        else [(ordered_mids[0], ordered_mids[1])]
                    )
                    r_x = min(round(3.8 * scale_ref, 2), max(round(3.0 * scale_ref, 2), round(max_dim * 0.024, 2)))
                    for xi, ((_, pm_a), (_, pm_b)) in enumerate(pairs_x, start=1):
                        if math.dist(pm_a, pm_b) >= 14.0 * scale_ref:
                            hub_def = _deflect_waypoint(pm_a, pm_b, hub_vault, updated)
                            new_arches.append(
                                OrganicStroke(
                                    name=f"bionic_arch_X{xi}",
                                    kind="spine",
                                    points=[
                                        _clamp_point_to_bbox(pm_a, updated.bounding_box_mm),
                                        hub_def,
                                        _clamp_point_to_bbox(pm_b, updated.bounding_box_mm),
                                    ],
                                    radius_start=r_x,
                                    radius_end=round(max(2.8, r_x * 0.92), 2),
                                )
                            )

                    # Exterior flying-buttress arches if upper load or tall backrest plate exists and no armrests already present
                    upper_ys = [z.center[1] for z in loads if z.center[2] > 0.18 * max_dim]
                    for pl in updated.strokes:
                        if pl.kind == "plate" and pl.points and max(p[2] for p in pl.points) > 0.18 * max_dim:
                            upper_ys.extend([p[1] for p in pl.points if p[2] > 0.18 * max_dim])
                    if upper_ys and not has_armrests:
                        back_sign = 1.0 if (sum(upper_ys) / len(upper_ys)) >= 0.0 else -1.0
                        for bi, side in enumerate((-1.0, 1.0), start=1):
                            p_s0 = (side * 0.30 * bx, back_sign * 0.05 * by, -0.04 * bz)
                            p_s2 = (side * 0.20 * bx, back_sign * 0.28 * by, 0.24 * bz)
                            p_s1 = _deflect_waypoint(
                                p_s0,
                                p_s2,
                                (side * 0.34 * bx, back_sign * 0.22 * by, 0.12 * bz),
                                updated,
                            )
                            new_arches.append(
                                OrganicStroke(
                                    name=f"bionic_arch_buttress_{bi}",
                                    kind="spine",
                                    points=[
                                        _clamp_point_to_bbox(p_s0, updated.bounding_box_mm),
                                        p_s1,
                                        _clamp_point_to_bbox(p_s2, updated.bounding_box_mm),
                                    ],
                                    radius_start=round(5.0 * scale_ref, 2),
                                    radius_end=round(4.4 * scale_ref, 2),
                                )
                            )

                if new_arches:
                    updated.strokes.extend(new_arches)
                    changes.append(f"Dodano {len(new_arches)} przestrzenne łuki X-vault i przypory 3D (bionic_arch)")

            if updated.bionic.bio_pattern == "solid" and not is_formwork:
                updated.bionic.bio_pattern = "trabecular_bone" if updated.bionic.archetype == "mechanical_bracket" else "plant_venation"
                changes.append(f"Aktywowano bioniczny wzór 3D ({updated.bionic.bio_pattern})")

    else:
        # Iteration >= 3: Mattheck SKO homogenization, Kt reduction via root-flare gussets & fillet enlargement
        if hotspots and need_reinforce:
            thickened = 0
            for idx, st in enumerate(updated.strokes):
                if st.kind == "spine" and any(_min_dist_point_to_stroke(h, st) < prox_tol for h in hotspots):
                    updated.strokes[idx] = st.model_copy(
                        update={
                            "radius_start": min(5000.0, round(st.radius_start * 1.07, 2)),
                            "radius_end": min(5000.0, round(st.radius_end * 1.07, 2)),
                        }
                    )
                    thickened += 1
            if thickened > 0:
                changes.append(f"SKO pogrubienie {thickened} prętów w węzłach hotspotów (Kt={kt:.2f})")

        if is_hollow:
            # Preserve clean automotive A-surface while growing internal Y-gussets & thicker fillets only when needed
            updated.bionic.construction_mode = "solid_shell"
            if need_reinforce:
                updated.bionic.hollow_wall_mm = min(200.0, round(updated.bionic.hollow_wall_mm * 1.06, 2))
            if hotspots and not (len(updated.strokes) >= 10 and sf >= target_sf):
                existing_mg = [s for s in updated.strokes if s.name.startswith("monocoque_gusset_")]
                pillar_pts = [
                    p
                    for s in updated.strokes
                    if s.kind == "spine" and any(tag in s.name.lower() for tag in ("slupek", "luk", "zastrzal", "pillar"))
                    for p in (s.points[0], s.points[-1])
                ]
                if not pillar_pts:
                    pillar_pts = [
                        p for s in updated.strokes if s.kind == "spine" and s.points for p in (s.points[0], s.points[-1])
                    ]
                added_mg = 0
                for gi, hs in enumerate(hotspots[:2]):
                    already_near = any(_min_dist_point_to_stroke(hs, gs) < 12.0 * scale_ref for gs in existing_mg)
                    if already_near or not anchors or not pillar_pts:
                        continue
                    anc = min(anchors, key=lambda a: math.dist(a.center, hs))
                    p_pil = min(
                        [p for p in pillar_pts if math.dist(p, anc.center) >= 14.0 * scale_ref] or pillar_pts,
                        key=lambda p: math.dist(p, hs),
                    )
                    if math.dist(anc.center, p_pil) >= 14.0 * scale_ref:
                        pm_g = _deflect_waypoint(anc.center, p_pil, hs, updated)
                        updated.strokes.append(
                            OrganicStroke(
                                name=f"monocoque_gusset_{next_iteration}_{gi + 1}",
                                kind="spine",
                                points=[
                                    _clamp_point_to_bbox(anc.center, updated.bounding_box_mm),
                                    pm_g,
                                    _clamp_point_to_bbox(p_pil, updated.bounding_box_mm),
                                ],
                                radius_start=round(5.4 * scale_ref, 2),
                                radius_end=round(4.6 * scale_ref, 2),
                            )
                        )
                        added_mg += 1
                if added_mg > 0:
                    changes.append(f"Dodano {added_mg} wewnętrzne zastrzały Y zawieszenia/słupków (monocoque_gusset)")
        else:
            if hotspots and not (len(updated.strokes) >= 8 or sf >= target_sf):
                existing_gussets = [s for s in updated.strokes if s.name.startswith("bionic_gusset_")]
                zone_pts = [z.center for z in anchors + loads]
                cand_pts = zone_pts + [
                    p for s in updated.strokes if s.kind in ("spine", "plate") and s.points for p in (s.points[0], s.points[-1])
                ]
                added_g = 0
                for gi, hs in enumerate(hotspots[:2]):
                    already_near = any(_min_dist_point_to_stroke(hs, gs) < 12.0 * scale_ref for gs in existing_gussets)
                    if already_near or not zone_pts:
                        continue
                    p_zone = min(zone_pts, key=lambda p: math.dist(p, hs))
                    other_cands = [p for p in cand_pts if math.dist(p, p_zone) >= 14.0 * scale_ref]
                    if other_cands:
                        p_other = min(other_cands, key=lambda p: math.dist(p, hs))
                        r_xy = math.hypot(p_other[0], p_other[1]) or 1.0
                        p_flare = _clamp_point_to_bbox(
                            (
                                p_other[0] + (p_other[0] / r_xy) * (0.06 * max_dim),
                                p_other[1] + (p_other[1] / r_xy) * (0.06 * max_dim),
                                p_other[2],
                            ),
                            updated.bounding_box_mm,
                        )
                    else:
                        r_xy = math.hypot(hs[0], hs[1]) or 1.0
                        p_flare = _clamp_point_to_bbox(
                            (
                                hs[0] + (hs[0] / r_xy) * (0.12 * max_dim),
                                hs[1] + (hs[1] / r_xy) * (0.12 * max_dim),
                                hs[2] + 0.08 * max_dim,
                            ),
                            updated.bounding_box_mm,
                        )
                    if math.dist(p_zone, p_flare) >= 14.0 * scale_ref:
                        pm_g = _deflect_waypoint(p_zone, p_flare, hs, updated)
                        updated.strokes.append(
                            OrganicStroke(
                                name=f"bionic_gusset_{next_iteration}_{gi + 1}",
                                kind="spine",
                                points=[
                                    _clamp_point_to_bbox(p_zone, updated.bounding_box_mm),
                                    pm_g,
                                    p_flare,
                                ],
                                radius_start=round(5.8 * scale_ref, 2),
                                radius_end=round(4.5 * scale_ref, 2),
                            )
                        )
                        added_g += 1
                if added_g > 0:
                    changes.append(f"Dodano {added_g} zastrzały root-flare w węzłach hotspotów (bionic_gusset)")

            if updated.bionic.construction_mode != "solid_shell":
                updated.bionic.trabecular_porosity = round(
                    max(updated.bionic.trabecular_porosity, min(0.48, updated.bionic.trabecular_porosity + 0.04)), 2
                )
                changes.append(f"Otwarto głębsze okna korowe w strefach martwych (porosity={updated.bionic.trabecular_porosity})")

        updated.bionic.organic_blend_radius = _next_blend_radius(1.22)
        max_smooth = 8 if is_organic_sculpt else 24
        smooth_step = 1 if is_organic_sculpt else 2
        updated.bionic.smoothing_iterations = min(max_smooth, updated.bionic.smoothing_iterations + smooth_step)
        changes.append(f"Homogenizacja SKO (Kt={kt:.2f}): powiększono wyoblenia blend={updated.bionic.organic_blend_radius} mm")

        if 0.0 < sf < target_sf:
            updated.bionic.volume_fraction = min(0.85, round(updated.bionic.volume_fraction + 0.06, 2))
            updated.bionic.cortical_shell_mm = min(200.0, round(updated.bionic.cortical_shell_mm + 0.35 * scale_ref, 2))
            changes.append(f"Wzmocnienie krytycznych prętów pod SF={target_sf:.1f} (aktualnie SF={sf:.2f})")

    if keep_form and not is_formwork:
        updated.strokes = updated.strokes[:drawn]
        for k, v in look.items():
            setattr(updated.bionic, k, v)
        changes = [c for c in changes if not c.startswith(("Dodano", "Aktywowano", "Otwarto"))]

    # Ground contact SKO pad adaptation: widen heavily loaded or undersized ground_contact pads
    gc_contacts = list(prev_meta.get("ground_contacts") or [])
    if gc_contacts:
        gc_by_name = {c.get("name"): c for c in gc_contacts if isinstance(c, dict) and c.get("name")}
        max_share = max((float(c.get("load_share_pct", 0.0)) for c in gc_contacts), default=0.0)
        avg_share = 100.0 / max(len(gc_contacts), 1)
        pad_widened = 0
        for zi, z in enumerate(updated.zones):
            c_info = gc_by_name.get(z.name)
            if c_info and (z.role == "ground_contact" or z.role == "anchor"):
                area_c = float(c_info.get("contact_area_mm2", 0.0))
                share_c = float(c_info.get("load_share_pct", 0.0))
                if area_c < 28.0 or (max_share > avg_share * 1.65 and share_c >= max_share * 0.85):
                    max_gc_r = min(12.0 * scale_ref, max(float(z.radius), 5.0 * scale_ref * 1.38))
                    new_r = min(max_gc_r, round(max(float(z.radius) * 1.08, float(z.radius) + 0.5), 2))
                    if new_r > float(z.radius) + 0.05:
                        updated.zones[zi] = z.model_copy(update={"radius": new_r})
                        pad_widened += 1
        if pad_widened > 0:
            updated.bionic.flat_base_cut = True
            changes.append(f"Poszerzono {pad_widened} stopy styku z podłożem pod rozkład sił MES")

    if changes:
        note = f"[Iter {next_iteration} SKO/MES]: " + "; ".join(changes)
        updated.ai_reasoning = ((updated.ai_reasoning or "").strip() + "\n" + note).strip()

    return updated, changes


def _heuristic_refine_step(
    spec: BionicSpec,
    validation: Dict[str, Any],
    solver_meta: Dict[str, Any],
    print_report: Dict[str, Any],
    iteration: int,
    preserve_character: bool = False,
) -> Tuple[BionicSpec, str]:
    """Deterministic engineering self-correction + SKO/FEM geometric evolution when running offline heuristic mode."""
    updated = spec.model_copy(deep=True)
    changes: List[str] = []

    bx, by, bz = updated.bounding_box_mm
    hx, hy, hz = bx * 0.5, by * 0.5, bz * 0.5

    # Only center coordinates when validation indicates a domain/coordinate-frame issue
    # (valid bottom-centered [0..bz] specs are left intact).
    if not _validation_ok(validation):
        all_pts_z = (
            [z.center[2] for z in updated.zones if z.role not in ("keep_out", "opening")]
            + [p[2] for st in updated.strokes if st.kind != "cutout" for p in (st.points[:1] if st.kind == "ring" else st.points)]
        )
        if all_pts_z:
            all_pos_z = min(all_pts_z) >= -1.0 and max(all_pts_z) > hz + 2.0
            if all_pos_z:
                for z in updated.zones:
                    z.center = (
                        round(max(-hx, min(hx, z.center[0])), 2),
                        round(max(-hy, min(hy, z.center[1])), 2),
                        round(max(-hz, min(hz, z.center[2] - hz)), 2),
                    )
                for st in updated.strokes:
                    if st.kind == "ring" and len(st.points) >= 2:
                        p0 = st.points[0]
                        st.points = [(round(p0[0], 2), round(p0[1], 2), round(p0[2] - hz, 2)), st.points[1]]
                    else:
                        st.points = [(round(p[0], 2), round(p[1], 2), round(p[2] - hz, 2)) for p in st.points]
                changes.append(f"Wycentrowano współrzędne Z do układu [-{hz:.1f}..+{hz:.1f}]")

    comps_raw = solver_meta.get("connected_components")
    comps = int(comps_raw) if comps_raw is not None else 1
    faces = int(solver_meta.get("faces") or 0)
    sf = float(solver_meta.get("safety_factor") or 0.0)
    target_sf = max(1.0, float(updated.optimizer.target_safety_factor or 2.0))
    overhang = float(print_report.get("best_orientation_overhang_pct") or 0.0)

    if comps > 1 or faces < 150:
        if updated.bionic.construction_mode in ("openwork_lattice", "skeletal_truss", "double_skin", "hyper_spatial"):
            explicit_mode_keep = (
                updated.bionic.construction_mode in ("openwork_lattice", "hyper_spatial", "skeletal_truss")
                and comps <= 1
            )
            if preserve_character or (comps > 1 and iteration == 1) or explicit_mode_keep:
                updated.bionic.trabecular_porosity = max(0.18, round(updated.bionic.trabecular_porosity - 0.14, 2))
                updated.bionic.trabecular_scale_mm = min(40.0, round(updated.bionic.trabecular_scale_mm + 2.5, 1))
                updated.bionic.organic_blend_radius = min(22.0, round(updated.bionic.organic_blend_radius + 2.5, 2))
                changes.append(
                    f"Zachowano tryb {updated.bionic.construction_mode}; wzmocniono mostki prętów (por={updated.bionic.trabecular_porosity})"
                )
            else:
                updated.bionic.construction_mode = "exoskeleton_ribs"
                updated.bionic.organic_blend_radius = min(22.0, round(updated.bionic.organic_blend_radius + 2.5, 2))
                changes.append("Przełączono tryb ażurowy na żebra + zwiększono organic_blend_radius dla scalenia bryły")
        updated.bionic.volume_fraction = min(0.85, round(updated.bionic.volume_fraction + 0.12, 2))
        updated.bionic.cortical_shell_mm = min(14.0, round(updated.bionic.cortical_shell_mm + 0.7, 2))
        changes.append(f"Podniesiono volume_fraction={updated.bionic.volume_fraction}, shell={updated.bionic.cortical_shell_mm} mm")

    if 0.0 < sf < max(1.65, target_sf):
        updated.bionic.volume_fraction = min(0.85, round(updated.bionic.volume_fraction + 0.08, 2))
        updated.bionic.cortical_shell_mm = min(14.0, round(updated.bionic.cortical_shell_mm + 0.4, 2))
        changes.append(f"Wzmocniono konstrukcję (SF={sf:.2f} -> volume_fraction={updated.bionic.volume_fraction})")

    if overhang > 36.0 and not updated.bionic.flat_base_cut:
        updated.bionic.flat_base_cut = True
        updated.bionic.trabecular_porosity = max(0.2, round(updated.bionic.trabecular_porosity - 0.08, 2))
        changes.append("Włączono płaską podstawę (flat_base_cut=True) i zagęszczono użebrowanie przeciw zwisom")

    thin_pct = float(
        print_report.get("thin_wall_pct")
        if print_report.get("thin_wall_pct") is not None
        else (solver_meta.get("thin_wall_pct") if solver_meta.get("thin_wall_pct") is not None else 0.0)
    )
    wall_target = float(
        print_report.get("min_wall_target_mm")
        if print_report.get("min_wall_target_mm") is not None
        else (solver_meta.get("min_wall_target_mm") if solver_meta.get("min_wall_target_mm") is not None else 1.2)
    )
    if thin_pct > 15.0 and updated.bionic.cortical_shell_mm < wall_target:
        updated.bionic.cortical_shell_mm = min(14.0, round(max(updated.bionic.cortical_shell_mm + 0.4, wall_target), 2))
        changes.append(f"Pogrubiono ściankę korową pod dyszę DfAM (shell={updated.bionic.cortical_shell_mm} mm)")

    updated, morph_changes = apply_fem_guided_bionic_morphing(updated, solver_meta, next_iteration=iteration)
    changes.extend(morph_changes)

    if not changes:
        max_smooth = 8 if updated.bionic.archetype == "organic_sculpt" else 25
        updated.bionic.smoothing_iterations = min(max_smooth, updated.bionic.smoothing_iterations + 2)
        changes.append("Doprecyzowano wygładzanie przejść bionicznych (smoothing_iterations)")

    return updated, "; ".join(changes)


def _wait_for_antigravity_critic(
    router: AIRouter,
    *,
    user_prompt: str,
    spec: BionicSpec,
    critic_model: Optional[str],
    effort: str,
    iteration: int,
    max_iterations: int,
    rendered_path: Optional[Path],
    reference_images: List[str],
    metrics_summary: str,
    validation: Dict[str, Any],
    det_critic: Dict[str, Any],
    architect_plan: str,
    job_id: str,
    emit_progress: Callable[[str, int], None],
    cancel_check: Optional[Callable[[], bool]] = None,
    solver_meta: Optional[Dict[str, Any]] = None,
    timeout_sec: float = 900.0,
    poll_interval_sec: float = 0.5,
) -> Optional[Dict[str, Any]]:
    """Dispatch a critic_review task to Antigravity inbox and wait until completed."""
    task = router.dispatch_antigravity_task(
        user_prompt=user_prompt,
        model_name=critic_model or "pro",
        effort=effort,
        max_iterations=max_iterations,
        refine=True,
        current_spec=spec,
        reference_images=reference_images,
        current_render_path=str(rendered_path) if (rendered_path and rendered_path.is_file()) else None,
        critic_model=critic_model or "pro",
        critic_provider="antigravity_mcp",
        task_type="critic_review",
        critic_context={
            "job_id": job_id,
            "iteration": iteration,
            "max_iterations": max_iterations,
            "metrics_summary": metrics_summary,
            "validation": validation,
            "det_critic": det_critic,
            "architect_plan": architect_plan[:1200] if architect_plan else "",
            "sf_source": (solver_meta or {}).get("sf_source", "coarse"),
            "safety_factor": (solver_meta or {}).get("safety_factor"),
            "final_check": (solver_meta or {}).get("final_check"),
        },
    )
    task_id = task["task_id"]
    wait_msg = (
        f"Iteracja {iteration}/{max_iterations}: Oczekuję na Krytyka Antigravity ({task_id}) — "
        "napisz w czacie Antigravity: 'Oceń pending task w biotopo-studio'"
    )
    emit_progress(wait_msg, iteration)
    last_emit = time.monotonic()
    deadline = last_emit + timeout_sec
    while time.monotonic() < deadline:
        if cancel_check and cancel_check():
            raise DesignCancelledError("Anulowano przez użytkownika")
        now = time.monotonic()
        if now - last_emit >= 15.0:
            emit_progress(wait_msg, iteration)
            last_emit = now
        current = router.get_pending_task()
        if not current or current.get("task_id") != task_id:
            raise RuntimeError(f"Zadanie krytyka {task_id} zostało przerwane lub zastąpione.")
        status = str(current.get("status") or "").lower()
        if status == "completed":
            review = current.get("critic_review")
            if isinstance(review, dict) and review:
                return _safe_parse_critic_json(json.dumps(review, ensure_ascii=False))
            notes = str(current.get("completion_notes") or "").strip()
            if notes:
                return _safe_parse_critic_json(notes)
            return None
        if status in ("failed", "rejected", "cancelled"):
            notes = str(current.get("completion_notes") or status)
            raise RuntimeError(f"Krytyk Antigravity zakończył ze statusem {status}: {notes}")
        time.sleep(poll_interval_sec)
    raise RuntimeError(f"Przekroczono czas oczekiwania na Krytyka Antigravity ({int(timeout_sec)}s).")


def run_single_critic_evaluation(
    router: AIRouter,
    *,
    user_prompt: str,
    spec: BionicSpec,
    solver_meta: Dict[str, Any],
    print_report: Dict[str, Any],
    bed_fit: Dict[str, Any],
    rendered_path: Optional[Path],
    reference_image_paths: Optional[List[str]] = None,
    critic_provider: str = "claude_cli",
    critic_model: Optional[str] = None,
    effort: str = "high",
    design_preferences: Optional[Dict[str, Any]] = None,
    volume_mm3: float = 0.0,
) -> Dict[str, Any]:
    """Run a single multimodal + deterministic critique pass on the current model."""
    validation = validate_bionic_spec(spec)
    det_critic = _deterministic_critic_baseline(
        spec,
        validation,
        solver_meta,
        print_report,
        bed_fit,
    )
    metrics_summary = (
        f"design_scope={spec.bionic.design_scope}, print_structure_mode={spec.bionic.print_structure_mode}, "
        f"printer={spec.bionic.printer_profile}, nozzle={spec.bionic.nozzle_mm}mm, "
        f"faces={solver_meta.get('faces', 0)}, components={solver_meta.get('connected_components', 0)}, "
        f"watertight={print_report.get('is_watertight', False)}, "
        f"SF={solver_meta.get('safety_factor', 0.0):.2f} (target>={spec.optimizer.target_safety_factor:.2f}), "
        f"overhang={print_report.get('best_orientation_overhang_pct', 0.0):.1f}%, "
        f"fits_bed={bed_fit.get('fits_on_bed', True)}"
        f"{_format_final_check_summary(solver_meta)}"
    )
    refs = [p for p in (reference_image_paths or []) if Path(p).is_file()]
    critic_imgs = ([str(rendered_path)] if (rendered_path and rendered_path.is_file()) else []) + refs[:3]
    free = imagination.bold({"bionic_flair": spec.bionic.bionic_flair, **(design_preferences or {})})
    critic_user = (
        f"CEL PROJEKTU: {user_prompt}\n"
        f"{look_block(guess_lang(user_prompt))}\n"
        f"METRYKI INŻYNIERSKIE:\n{metrics_summary}\n"
        f"WALIDATOR:\n{format_validation_feedback(validation)}\n"
        f"SZCZEGÓŁY STREF/STROKES:\n{spec.model_dump_json()[:12000]}"
        + (f"\n\n{imagination.critic_words(guess_lang(user_prompt))}" if free else "")
    )
    llm_critic: Optional[Dict[str, Any]] = None
    warning: Optional[str] = None
    fc = solver_meta.get("final_check")
    critic_user += "\n\n" + critic_list.words(spec, fc, volume_mm3, (), guess_lang(user_prompt), user_prompt, last_round=True)
    try:
        critic_raw = router.call_model(
            prompt=critic_user,
            provider=critic_provider,
            model_name=critic_model,
            effort=effort,
            image_paths=critic_imgs,
            json_mode=True,
            system_prompt=CRITIC_SYSTEM_PROMPT,
            timeout_sec=110.0,
        )
        llm_critic = _safe_parse_critic_json(critic_raw)
    except Exception as exc:
        warning = f"Krytyk ({critic_provider}): {exc}"

    combined = _combine_critics(det_critic, llm_critic, free)
    return {
        "critic": combined,
        "deterministic_critic": det_critic,
        "llm_critic": llm_critic,
        "validation": validation,
        "metrics_summary": metrics_summary,
        "preview_path": str(rendered_path) if rendered_path else None,
        "critic_provider": critic_provider,
        "critic_model": critic_model,
        "warning": warning,
    }


def _copy_eval_artifacts_to_output(solver_meta_in: Dict[str, Any], output_dir: Path) -> Dict[str, Any]:
    """Copy STL, OBJ, and stress PLY from an iteration subdir into output_dir safely."""
    out_meta = dict(solver_meta_in)
    out_dir_res = Path(output_dir).resolve()
    orig_stl = out_meta.get("stl_path")
    for fname_key, dst_name in (("stl_path", "latest_bionic.stl"), ("obj_path", "latest_bionic.obj")):
        src = out_meta.get(fname_key)
        if src:
            src_p = Path(src)
            if src_p.is_file() and src_p.parent.resolve() != out_dir_res:
                dst = out_dir_res / dst_name
                dst.write_bytes(src_p.read_bytes())
                out_meta[fname_key] = str(dst)
    if orig_stl:
        src_ply = Path(orig_stl).parent / "latest_stress.ply"
        if src_ply.is_file() and src_ply.parent.resolve() != out_dir_res:
            (out_dir_res / "latest_stress.ply").write_bytes(src_ply.read_bytes())
    return out_meta


def _maybe_crystallize_on_stagnation_or_kt(
    spec: BionicSpec,
    candidates: List[Dict[str, Any]],
) -> BionicSpec:
    """Optionally crystallize load-bearing OrganicStroke bridges from FEM density on stagnation or Kt > 2.4."""
    if not candidates:
        return spec
    try:
        fw = getattr(spec.bionic, "formwork", None)
        if (fw is not None and fw.enabled) or str(getattr(spec.bionic, "print_structure_mode", "auto")) == "solid_slicer":
            return spec
        if is_architectural_or_room_spec(spec):
            return spec

        last_c = candidates[-1]
        prev_meta = last_c.get("solver_meta") or {}
        kt = float(prev_meta.get("stress_concentration_kt") or prev_meta.get("fem_kt_ratio") or 1.0)
        stagnated = (
            len(candidates) >= 2
            and float((last_c.get("critic") or {}).get("score_0_10") or 0.0)
            <= float((candidates[-2].get("critic") or {}).get("score_0_10") or 0.0) + 0.15
        )
        if not (stagnated or kt > 2.4):
            return spec

        fem_tuple = last_c.get("fem_tuple")
        if not isinstance(fem_tuple, (tuple, list)) or len(fem_tuple) != 2:
            return spec
        fem_res, dims = fem_tuple
        xphys = getattr(fem_res, "xphys", None)
        if xphys is None or not isinstance(dims, (tuple, list)) or len(dims) != 3:
            return spec
        nx, ny, nz = int(dims[0]), int(dims[1]), int(dims[2])
        if min(nx, ny, nz) < 3:
            return spec
        x_arr = np.asarray(xphys, dtype=np.float32)
        if x_arr.size != nx * ny * nz:
            return spec

        evolved_x3d = x_arr.reshape((nx, ny, nz))
        bounds_mm = (getattr(fem_res, "solver_stats", None) or {}).get("fem_bounds") or compute_fem_domain_bounds(spec)
        cryst_spec = crystallize_strokes_from_density_delta(spec, evolved_x3d, bounds_mm)
        added_n = len(cryst_spec.strokes) - len(spec.strokes)
        if added_n <= 0:
            return spec

        base_errs = len(validate_bionic_spec(spec).get("errors") or [])
        new_errs = len(validate_bionic_spec(cryst_spec).get("errors") or [])
        if new_errs > base_errs:
            return spec

        reason_tag = f"Kt={kt:.2f}" if kt > 2.4 else "stagnacja oceny"
        note = f"[Krystalizacja MES ({reason_tag})]: dodano {added_n} bioniczne zastrzały z gęstości 3D"
        cryst_spec.ai_reasoning = ((cryst_spec.ai_reasoning or "").strip() + "\n" + note).strip()
        return cryst_spec
    except Exception:
        logger.warning("FEM crystallization failed; returning original spec", exc_info=True)
        return spec


def run_iterative_design(
    router: AIRouter,
    user_prompt: str,
    output_dir: Path,
    job_id: str,
    provider: str = "heuristic_bionic",
    model_name: Optional[str] = None,
    effort: str = "high",
    max_iterations: int = 3,
    force_full_iterations: bool = True,
    refine_existing: bool = False,
    initial_spec: Optional[BionicSpec] = None,
    reference_image_paths: Optional[List[str]] = None,
    critic_provider: Optional[str] = None,
    critic_model: Optional[str] = None,
    critic_effort: Optional[str] = None,
    architect_provider: Optional[str] = None,
    architect_model: Optional[str] = None,
    stop_at_stage: int = 4,
    design_preferences: Optional[Dict[str, Any]] = None,
    on_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    on_iteration_complete: Optional[Callable[..., None]] = None,
    on_iteration_body: Optional[Callable[[Dict[str, Any], Dict[str, Any]], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], bool]] = None,
    steer_consumer: Optional[Callable[[], str]] = None,
    output_lock: Optional[Any] = None,
    settle_spec: Optional[Callable[[BionicSpec], Any]] = None,
    check_later: Optional[Callable[[BionicSpec], bool]] = None,
    final_dir: Optional[Path] = None,
    still_wanted: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """`check_later(spec)`: the caller checks the chosen body itself, fully and once; then it is not checked here a moment before.
    `final_dir`: where the files of the chosen body go, instead of straight among the results of the project. `still_wanted()`: false when the project
    has been changed by the user meanwhile; the fine body is then not built, the rounds are enough.

    Execute staged 'Character -> Architect -> Builder -> Validator -> Two-Scale FEM/SDF -> Critique -> Refine' loop."""
    max_iters = max(1, min(8, int(max_iterations)))
    output_dir = Path(output_dir)
    renders_dir = output_dir / "renders"
    renders_dir.mkdir(parents=True, exist_ok=True)
    eval_work_dir = output_dir / f"_iter_tmp_{job_id}"
    eval_work_dir.mkdir(parents=True, exist_ok=True)

    refs = [p for p in (reference_image_paths or []) if Path(p).is_file()]
    c_provider = (critic_provider or "").strip() or provider
    c_model = (critic_model or "").strip() or (model_name if c_provider == provider else None)
    c_effort = (critic_effort or "").strip() or effort                 # the critic may think longer or shorter than the one who builds
    a_provider = (architect_provider or "").strip() or provider
    a_model = (architect_model or "").strip() or (model_name if a_provider == provider else None)
    pref_block = format_design_preferences_prompt(design_preferences, user_prompt=user_prompt)
    preserve_char = bool((design_preferences or {}).get("preserve_character", bool(design_preferences)))      # the chosen settings, and the form of an AI, stay
    prefs = design_preferences or {}                                   # the offline engine keeps its first structure only in a correction or when somebody chose it
    keep_structure = bool(prefs["preserve_character"]) if "preserve_character" in prefs else refine_existing or any(prefs.get(k) for k in CHARACTER_KEYS)

    def _check_cancelled() -> None:
        if cancel_check and cancel_check():
            raise DesignCancelledError("Anulowano przez użytkownika")

    def emit_progress(step: str, current_iter: int) -> None:
        _check_cancelled()
        if on_progress:
            on_progress({"step": step, "current_iter": current_iter, "max_iterations": max_iters})

    def stand_in(why: Any) -> BionicSpec:
        """The AI gave nothing: a ready pattern when one fits these words, else the loop ends with the reason, not with the example bracket."""
        try:
            return router._synthesize_bionic_spec(user_prompt, None, design_preferences=design_preferences)
        except NotWithoutAI:
            raise RuntimeError(f"AI ({provider}) nie dało projektu, a bez niego program tej rzeczy nie umie. Nic się nie zmieniło. / The AI gave no design and without it the program cannot make this thing. Nothing has changed. ({why})") from None

    warnings: List[str] = []
    use_heuristic_only = provider == "heuristic_bionic"
    architect_plan: str = ""
    free = imagination.bold(design_preferences) and not use_heuristic_only      # the user wants a bold form: the program does not pull it back to the usual one
    lang = guess_lang(user_prompt)
    goes_on = bool(refine_existing and initial_spec)

    try:
        if not use_heuristic_only and (refs or (not goes_on and (max_iters > 1 or effort in ("high", "xhigh", "max")))):      # a form that is there already is its own plan: another one took five minutes and tied every round to it
            emit_progress(f"Etap 0: Architekt ({a_provider}) projektuje strukturę i wymiary...", 0)
            arch_user = (
                f"CEL PROJEKTU: {user_prompt}\n"
                f"{pref_block}"
                + (f"{imagination.first_words(lang)}\n" if free else "")
                + (
                    f"ISTNIEJĄCY MODEL DO MODYFIKACJI:\n{initial_spec.model_dump_json(indent=2)}\n"
                    if (refine_existing and initial_spec)
                    else ""
                )
                + (
                    f"Załączono {len(refs)} zdjęć/klatek referencyjnych — dokładnie odwzoruj ich geometrię i proporcje.\n"
                    if refs
                    else ""
                )
            )
            try:
                architect_plan = router.call_model(
                    prompt=arch_user,
                    provider=a_provider,
                    model_name=a_model,
                    effort=effort,
                    image_paths=refs,
                    system_prompt=ARCHITECT_SYSTEM_PROMPT,
                    timeout_sec=110.0,
                ).strip()
            except DesignCancelledError:
                raise
            except Exception as exc:
                err_msg = str(exc)
                if "ANTIGRAVITY_INBOX_ONLY" in err_msg:
                    raise
                warnings.append(f"Plan Architekta ({a_provider}) pominięty: {err_msg}")
            _check_cancelled()

        candidates: List[Dict[str, Any]] = []
        history: List[Dict[str, Any]] = []
        prev_spec: Optional[BionicSpec] = initial_spec.model_copy(deep=True) if (refine_existing and initial_spec) else None
        prev_preview_path: Optional[Path] = None
        prev_critic_feedback: str = ""
        memory: List[Dict[str, str]] = []                            # what the advice of the critic brought, round after round
        former: Dict[str, Any] = {}                                  # the parts as they were before the last change that stayed
        as_it_is = goes_on and not free and not use_heuristic_only and not refs and max_iters > 1      # a finished form is judged first and corrected then; it is a round too, so it cannot get lost
        prev_validation_text: str = ""
        prev_metrics_text: str = ""

        for it in range(1, max_iters + 1):
            _check_cancelled()
            # Pause & Steer gate: lets user pause between iterations and inject live guidance
            if pause_check is not None and pause_check():
                emit_progress(f"Wstrzymano przed iteracją {it}/{max_iters} — czekam na wznowienie lub wskazówkę...", it)
                while pause_check():
                    _check_cancelled()
                    time.sleep(0.25)
            steer_note = ""
            if steer_consumer is not None:
                steer_note = str(steer_consumer() or "").strip()
                if steer_note:
                    prev_critic_feedback = (
                        (prev_critic_feedback + "\n\n" if prev_critic_feedback else "")
                        + f"PRIORYTETOWA WSKAZÓWKA UŻYTKOWNIKA (Pause & Steer): {steer_note}"
                    )
                    emit_progress(f"Iteracja {it}/{max_iters}: zastosowano wskazówkę użytkownika...", it)
            t_iter = time.perf_counter()
            took: Dict[str, float] = {}                              # seconds of the round: AI, forces, body, check, pictures, critic
            builder_fallback_this_iter = False
            mended: Optional[Dict[str, Any]] = None                  # the list of the critic carried out by the program: no AI draws in this round
            base = _best_candidate(candidates, stop_at_stage) if candidates else None
            if base is not None and candidates[-1].get("mended") is not None and base is not candidates[-1]:      # the last correction did not stay, so everything goes on from the body before it
                prev_spec = base["spec"]
                prev_preview_path = Path(base["record"]["preview_path"]) if base["record"].get("preview_path") else None
            if base is not None and not use_heuristic_only and not steer_note and critic_list.FIXES in candidates[-1]["critic"] and not candidates[-1]["critic"].get(critic_list.REDRAW):
                emit_progress(f"Iteracja {it}/{max_iters}: Poprawki krytyka wykonuje program...", it)
                mended = _mend(base, candidates[-1], user_prompt, former)
                if not mended["done"]:
                    said = "Krytyk nie podał poprawki, którą da się wykonać, a program sam też nic nie znalazł, więc rundy skończyły się wcześniej."
                    warnings.append(said + "".join(f" {r['pl']}." for r in mended["skipped"][:4]))
                    break
            untouched = mended is not None or (as_it_is and it == 1)

            if untouched:
                spec = mended["spec"] if mended is not None else prev_spec.model_copy(deep=True)
            elif not use_heuristic_only:
                emit_progress(f"Iteracja {it}/{max_iters}: Konstruktor ({provider}) buduje/poprawia BionicSpec...", it)
                scope_guidance = (
                    "\nTRYB PROJEKTOWANIA (`bionic.design_scope` & `bionic.print_structure_mode`): "
                    "użyj `design_scope: 'conceptual'` jako Preludium technologii przyszłości (bez ograniczeń produkcji i szalunku), "
                    "albo `design_scope: 'print_3d'` jako JEDYNY tryb realiów dzisiejszego druku 3D z respektowaniem `printer_profile`, `printer_bed_mm`, `nozzle_mm` "
                    "oraz `print_structure_mode` (`auto` | `solid_slicer` | `bionic_infill` | `hollow_shell` | `formwork_fill`)."
                )
                if it == 1:
                    build_prompt = (
                        f"{SYSTEM_PROMPT}\n\n"
                        f"POLECENIE UŻYTKOWNIKA: {user_prompt}\n"
                        f"{pref_block}"
                        f"{scope_guidance}\n"
                        + (
                            f"\nPLAN ARCHITEKTA (trzymaj się dokładnie wymiarów, stref i spójności):\n{architect_plan}\n"
                            if architect_plan
                            else ""
                        )
                        + (f"\nAKTUALNY SPEC DO MODYFIKACJI:\n{prev_spec.model_dump_json(indent=2)}\n" if prev_spec else "")
                        + (f"\n{imagination.round_words(it, max_iters, lang) if goes_on else imagination.first_words(lang)}\n" if free else "")
                        + ("\nUWAGA: Analizuj dołączone zdjęcia/klatki wideo referencyjne." if refs else "")
                        + "\nZwróć WYŁĄCZNIE poprawny JSON BionicSpec."
                    )
                    imgs = refs
                else:
                    build_prompt = (
                        f"{SYSTEM_PROMPT}\n\n"
                        f"{get_cards(['pitfalls'])[0].text(guess_lang(user_prompt))}\n\n"
                        f"ITERACJA POPRAWKOWA {it}/{max_iters} DLA CELU: {user_prompt}\n"
                        f"{pref_block}"
                        f"{scope_guidance}\n"
                        + (f"\nPLAN ARCHITEKTA:\n{architect_plan}\n" if architect_plan else "")
                        + f"\nPOPRZEDNI JSON BionicSpec:\n{json.dumps(slim(prev_spec.model_dump(mode='json')), ensure_ascii=False, indent=1) if prev_spec else ''}\n"
                        + f"\nWYNIKI TESTU FIZYKI MES / SIATKI 3D / DRUKU:\n{prev_metrics_text}\n"
                        + f"\nRAPORT WALIDATORA:\n{prev_validation_text}\n"
                        + (f"\nCO WIDZI KRYTYK:\n{prev_critic_feedback}\n\n{imagination.round_words(it, max_iters, lang)}\n" if free else
                           f"\nKRYTYKA WIZUALNA I INŻYNIERSKA (popraw celowo 1–3 najważniejsze wady, a to, co dobre, zostaw bez zmian):\n{prev_critic_feedback}\n")
                        + "\nZwróć ZAKTUALIZOWANY, KOMPLETNY JSON BionicSpec (bez Markdown, w pełnym schemacie)."
                    )
                    imgs = ([str(prev_preview_path)] if (prev_preview_path and prev_preview_path.is_file()) else []) + refs[:3]

                try:
                    raw_json = router.call_model(
                        prompt=build_prompt,
                        provider=provider,
                        model_name=model_name,
                        effort=effort,
                        image_paths=imgs,
                        json_mode=True,
                        timeout_sec=150.0,
                    )
                    _check_cancelled()
                    given = prev_spec.model_dump(mode="json") if prev_spec is not None else None
                    if given:
                        raw_json = restore_plates(raw_json, given)
                    spec, parse_err = router.extract_json_spec_with_error(raw_json)
                    if spec is None:
                        emit_progress(f"Iteracja {it}/{max_iters}: Auto-naprawa składni JSON...", it)
                        repair_prompt = (
                            f"{SYSTEM_PROMPT}\nPopraw poniższy tekst tak, aby był w 100% poprawnym obiektem JSON BionicSpec.\n"
                            f"Błąd parsera: {parse_err}\nSurowa odpowiedź:\n{raw_json[:3200]}\nZwróć wyłącznie JSON:"
                        )
                        repaired_raw = router.call_model(
                            prompt=repair_prompt,
                            provider=provider,
                            model_name=model_name,
                            effort="medium",
                            json_mode=True,
                            timeout_sec=90.0,
                        )
                        _check_cancelled()
                        spec, parse_err2 = router.extract_json_spec_with_error(repaired_raw)
                        if spec is None:
                            warnings.append(f"Iteracja {it}: błąd JSON ({parse_err2}), użyto bezpiecznego wariantu bazowego.")
                            spec = (
                                prev_spec.model_copy(deep=True)
                                if prev_spec
                                else stand_in(parse_err2)
                            )
                            builder_fallback_this_iter = True
                except DesignCancelledError:
                    raise
                except Exception as exc:
                    if "ANTIGRAVITY_INBOX_ONLY" in str(exc):
                        raise
                    if isinstance(exc, AnswerStopped):                # the next round would ask for the same: the user decides
                        if not candidates:
                            raise
                        warnings.append(f"Runda {it}: {exc}. Zostaje najlepsza bryła z wcześniejszych rund.")
                        break
                    warnings.append(f"Iteracja {it} ({provider}) błąd: {exc}; fallback heurystyczny.")
                    builder_fallback_this_iter = True
                    if it > 1 and prev_spec is not None and candidates:
                        prev_c = candidates[-1]
                        spec, h_note = _heuristic_refine_step(
                            prev_spec,
                            prev_c["validation"],
                            _judged(prev_c["solver_meta"]),
                            prev_c["print_report"],
                            iteration=it,
                            preserve_character=preserve_char,
                        )
                        if prev_critic_feedback:
                            prev_critic_feedback = f"{prev_critic_feedback} | Heurystyka: {h_note}"
                    else:
                        spec = (
                            prev_spec.model_copy(deep=True)
                            if prev_spec
                            else stand_in(exc)
                        )
                spec, said = mend_ai_form(spec, user_prompt, design_preferences)
                if said is not None and said[0] not in warnings:
                    warnings.append(said[0])
            else:
                emit_progress(f"Iteracja {it}/{max_iters}: Silnik heurystyczny projektuje/optymalizuje model...", it)
                if it == 1 or prev_spec is None:
                    spec = (
                        prev_spec.model_copy(deep=True)
                        if prev_spec
                        else router._synthesize_bionic_spec(user_prompt, None, design_preferences=design_preferences)
                    )
                else:
                    prev_c = candidates[-1]
                    spec, h_note = _heuristic_refine_step(
                        prev_spec,
                        prev_c["validation"],
                        _judged(prev_c["solver_meta"]),
                        prev_c["print_report"],
                        iteration=it,
                        preserve_character=keep_structure,
                    )
                    if prev_critic_feedback:
                        prev_critic_feedback = f"{prev_critic_feedback} | Heurystyka: {h_note}"

            if (not untouched) and (not use_heuristic_only) and (not builder_fallback_this_iter) and it >= 2 and candidates and not free:
                # Deterministic SKO/FEM geometric boost on LLM outputs so stress paths & Kt always progress
                spec, _llm_morph = apply_fem_guided_bionic_morphing(spec, _judged(candidates[-1]["solver_meta"]), next_iteration=it, keep_form=True)

            if it >= 2 and candidates and (use_heuristic_only or builder_fallback_this_iter):
                spec = _maybe_crystallize_on_stagnation_or_kt(spec, candidates)

            if design_preferences and not untouched:
                if it == 1:
                    spec = apply_design_preferences(spec, design_preferences)
                else:
                    lock_keys = ["primary_load_mode", "primary_load_dir", "nozzle_mm"]
                    if design_preferences.get("apply_material", True):
                        lock_keys.extend(["material", "apply_material"])
                    if preserve_char:
                        lock_keys.extend([
                            "preserve_character",
                            "bio_pattern",
                            "bio_patterns_mix",
                            "construction_mode",
                            "construction_modes_mix",
                            "spatial_freedom",
                            "bionic_flair",
                            "target_safety_factor",
                        ])
                    locked_prefs = {k: design_preferences[k] for k in lock_keys if k in design_preferences}
                    if not design_preferences.get("apply_material", True):
                        locked_prefs["apply_material"] = False
                    if locked_prefs:
                        spec = apply_design_preferences(spec, locked_prefs)
                    if isinstance(design_preferences.get("printer_profile"), str):
                        spec.bionic.printer_profile = design_preferences["printer_profile"]

            validation = validate_bionic_spec(spec)
            in_the_air = "" if use_heuristic_only or builder_fallback_this_iter or untouched else words_for_the_ai(spec, lang)
            if (in_the_air or not _validation_ok(validation)) and (not use_heuristic_only) and (not builder_fallback_this_iter) and not untouched:
                emit_progress(f"Iteracja {it}/{max_iters}: Korekta błędów geometrycznych przed MES...", it)
                val_msg = "\n".join(q for q in ("" if _validation_ok(validation) else format_validation_feedback(validation), in_the_air) if q)
                fix_prompt = (
                    f"{SYSTEM_PROMPT}\nNAPRAW BŁĘDY WALIDATORA W PONIŻSZYM BionicSpec:\n{val_msg}\n\n"
                    f"AKTUALNY SPEC:\n{spec.model_dump_json(indent=2)}\n\n"
                    "Zwróć wyłącznie naprawiony JSON BionicSpec."
                )
                try:
                    fixed_raw = router.call_model(
                        prompt=fix_prompt,
                        provider=provider,
                        model_name=model_name,
                        effort=effort,
                        json_mode=True,
                        timeout_sec=110.0,
                    )
                    _check_cancelled()
                    fixed_spec, _ = router.extract_json_spec_with_error(fixed_raw)
                    if fixed_spec is not None:
                        fixed_spec, _said = mend_ai_form(fixed_spec, user_prompt, design_preferences)
                        v2 = validate_bionic_spec(fixed_spec)
                        if len(v2["errors"]) <= len(validation["errors"]):
                            spec = fixed_spec
                            validation = v2
                except DesignCancelledError:
                    raise
                except Exception:
                    logger.warning("Iterative validation retry failed", exc_info=True)

            ask = router.asker(provider, model_name) if not untouched and not use_heuristic_only and hasattr(router, "asker") else None
            spec = spec if untouched else settle_forces(spec, None if refine_existing else (design_preferences or {}).get("forces"), prev_spec, ask)
            if (design_preferences or {}).get("own_settings") and not untouched:       # "My settings": after every correction of the AI or of the program the user's values come back
                spec = apply_design_preferences(spec, design_preferences)
            if settle_spec is not None:
                settle_spec(spec)                                    # what the AI must not decide, e.g. whether the body is checked
            took["ai"] = round(time.perf_counter() - t_iter, 1)
            emit_progress(f"Iteracja {it}/{max_iters}: Symulacja MES 3D + Siatka SDF + Render 4 rzutów...", it)
            preview_name = f"job_{job_id}_iter_{it}.png"
            preview_path = renders_dir / preview_name
            eval_q = spec.bionic.mesh_quality
            if eval_q in ("high", "ultra"):                          # the rounds are compared on one grid; the fine one is only for the chosen body, at the end
                eval_q = "standard"

            iter_work_dir = eval_work_dir / f"iter_{it}"
            iter_work_dir.mkdir(parents=True, exist_ok=True)
            mesh, solver_meta, print_report, bed_fit, rendered_path, fem_tuple, geom_err = _evaluate_spec_geometry(
                spec,
                iter_work_dir,
                preview_path,
                eval_quality=eval_q,
                save_fem_preview=False,
                stop_at_stage=stop_at_stage,
                final_check_max_elements=LOOP_CHECK_ELEMENTS,
                one_grid=True,
            )
            _check_cancelled()

            took.update(solver_meta.pop("seconds", None) or {})
            judged = _judged(solver_meta)
            det_critic = _deterministic_critic_baseline(
                spec, validation, judged, print_report, bed_fit, runtime_error=geom_err
            )
            metrics_summary = (
                f"Nazwa: {spec.project_name}, BBox spec: {list(spec.bounding_box_mm)} mm, "
                f"DesignScope: {spec.bionic.design_scope}, PrintMode: {spec.bionic.print_structure_mode}, "
                f"Printer: {spec.bionic.printer_profile} {list(spec.bionic.printer_bed_mm)}mm (nozzle {spec.bionic.nozzle_mm}mm), "
                f"Archetype: {spec.bionic.archetype}, Tryb: {spec.bionic.construction_mode}, "
                f"Ścianki: {solver_meta.get('faces', 0)}, Komponenty spójne: {solver_meta.get('connected_components', '?')}, "
                f"Szczelność watertight: {print_report.get('is_watertight', False)}, "
                f"SF MES: {judged.get('safety_factor', 0.0)}, Max VM: {solver_meta.get('max_von_mises_mpa', 0.0)} MPa, "
                f"Koncentracja Kt: {solver_meta.get('stress_concentration_kt', 1.0)}, "
                f"Hotspots MM: {solver_meta.get('stress_hotspots_mm', [])}, "
                f"Max disp: {solver_meta.get('max_displacement_mm', 0.0)} mm, "
                f"Zwisy: {print_report.get('best_orientation_overhang_pct', 0.0)}%, "
                f"Mieści się na stole: {bed_fit.get('fits_on_bed', True)}"
                f"{_format_final_check_summary(judged)}"
            )

            volume = abs(float(getattr(mesh, "volume", 0.0) or 0.0)) if mesh is not None else 0.0
            made = {"solver_meta": solver_meta, "print_report": print_report, "validation": validation, "volume": volume, "critic": {}}
            before = _view(base, base["looks"]) if mended is not None else None
            by_numbers = critic_list.takes_place({**before, "looks": None}, _view(made, None)) if before else (True, "")

            llm_critic: Optional[Dict[str, Any]] = None
            should_call_critic = (not use_heuristic_only) and (it < max_iters or max_iters > 1)
            if should_call_critic:
                emit_progress(f"Iteracja {it}/{max_iters}: Krytyk ({c_provider}) ocenia render 4 rzutów i referencje...", it)
                critic_imgs = ([str(rendered_path)] if (rendered_path and rendered_path.is_file()) else []) + refs[:3]
                critic_user = (
                    f"CEL PROJEKTU: {user_prompt}\n"
                    f"{priorities_text((design_preferences or {}).get('priorities'), guess_lang(user_prompt))}{look_block(guess_lang(user_prompt))}\n"
                    + (f"PLAN ARCHITEKTA:\n{architect_plan[:1200]}\n" if architect_plan else "")
                    + f"ITERACJA: {it}/{max_iters}\n"
                    + f"METRYKI INŻYNIERSKIE:\n{metrics_summary}\n"
                    + f"WALIDATOR:\n{format_validation_feedback(validation)}\n"
                    + f"SZCZEGÓŁY STREF/STROKES:\n{spec.model_dump_json()[:12000]}"
                    + (f"\n\n{imagination.critic_words(lang)}" if free else "")
                    + lightness.words_for_the_ai(user_prompt, lang)
                    + "\n\n" + critic_list.words(spec, solver_meta.get("final_check"), volume, memory + ([critic_list.remember(it, mended["done"], mended["skipped"], before, _view(made, None), spec, *by_numbers)] if before and by_numbers[1] in critic_list.WORSE else
                                                   [critic_list.just_done(it, mended["done"], mended["skipped"], before, _view(made, None), spec)] if before else []),
                                                   lang, user_prompt, reverted=by_numbers[1] in critic_list.WORSE, last_round=it == max_iters, asked=as_it_is and it == 1)
                )
                t_critic = time.perf_counter()
                try:
                    critic_raw = router.call_model(
                        prompt=critic_user,
                        provider=c_provider,
                        model_name=c_model,
                        effort=c_effort,
                        image_paths=critic_imgs,
                        json_mode=True,
                        system_prompt=CRITIC_SYSTEM_PROMPT,
                        timeout_sec=110.0,
                    )
                    _check_cancelled()
                    llm_critic = _safe_parse_critic_json(critic_raw)
                except DesignCancelledError:
                    raise
                except Exception as exc:
                    if "ANTIGRAVITY_INBOX_ONLY" in str(exc):
                        try:
                            llm_critic = _wait_for_antigravity_critic(
                                router,
                                user_prompt=user_prompt,
                                spec=spec,
                                critic_model=c_model,
                                effort=c_effort,
                                iteration=it,
                                max_iterations=max_iters,
                                rendered_path=rendered_path,
                                reference_images=refs[:4],
                                metrics_summary=metrics_summary,
                                validation=validation,
                                det_critic=det_critic,
                                architect_plan=architect_plan,
                                job_id=job_id,
                                emit_progress=emit_progress,
                                cancel_check=cancel_check,
                                solver_meta=solver_meta,
                            )
                        except DesignCancelledError:
                            raise
                        except Exception as wait_exc:
                            warnings.append(f"Krytyk ({c_provider}) iteracja {it}: {wait_exc}")
                    else:
                        warnings.append(f"Krytyk ({c_provider}) iteracja {it}: {exc}")

                took["critic"] = round(time.perf_counter() - t_critic, 1)

            critic = _combine_critics(det_critic, llm_critic, free)
            looks = None if not llm_critic else float(llm_critic.get(imagination.FORM_KEY, llm_critic["score_0_10"]) if free else llm_critic["score_0_10"])
            stays, why = critic_list.takes_place(before, _view(made, looks)) if before else (True, "")
            if mended is not None:
                memory.append(critic_list.remember(it, mended["done"], mended["skipped"], before, _view(made, looks), spec, stays, why))
                former = mended["before"] if stays else former
            elif it > 1:
                former = {}

            iter_record = {
                "iteration": it,
                "score_0_10": critic["score_0_10"],
                "form_0_10": critic.get(imagination.FORM_KEY),
                "approved": critic["approved"],
                "validation_ok": _validation_ok(validation),
                "validation_errors": validation["errors"],
                "validation_warnings": validation["warnings"],
                "faces": int(solver_meta.get("faces") or 0),
                "connected_components": int(solver_meta.get("connected_components") or 0),
                "is_watertight": bool(print_report.get("is_watertight", False)),
                "safety_factor": float(judged.get("safety_factor") or 0.0),
                "sf_source": str(judged.get("sf_source") or "coarse"),
                "safety_factor_coarse": solver_meta.get("safety_factor_coarse"),
                "final_check_sf_p98": (
                    (solver_meta.get("final_check") or {}).get("sf_p98")
                    if isinstance(solver_meta.get("final_check"), dict)
                    else None
                ),
                "overhang_pct": float(print_report.get("best_orientation_overhang_pct") or 0.0),
                "preview_url": f"/outputs/renders/{preview_name}" if rendered_path else None,
                "preview_path": str(rendered_path) if rendered_path else None,
                "defects": critic["defects"],
                "strengths": critic["strengths"],
                "fix_instructions": critic["concrete_fix_instructions"],
                "fixes": critic.get(critic_list.FIXES) or [],
                "redraw": critic.get(critic_list.REDRAW),
                "mended": None if mended is None else {"done": mended["done"], "skipped": mended["skipped"], "stays": stays, "why": critic_list.why_words(stays, why, before, _view(made, looks))},
                "elapsed_sec": round(time.perf_counter() - t_iter, 2),
                "seconds": took,
            }
            history.append(iter_record)
            candidates.append(
                {
                    "spec": spec,
                    "mesh": mesh,
                    "solver_meta": solver_meta,
                    "print_report": print_report,
                    "bed_fit": bed_fit,
                    "validation": validation,
                    "critic": critic,
                    "record": iter_record,
                    "fem_tuple": fem_tuple,
                    "eval_quality": eval_q,
                    "volume": volume,
                    "looks": looks,
                    "mended": mended,
                    "stays": stays,
                }
            )

            _check_cancelled()
            if on_iteration_body is not None:                        # every round, also one that is not the best: the screen shows them all
                try:
                    on_iteration_body(iter_record, candidates[-1])
                except Exception:
                    logger.warning("The body of round %s was not kept", it, exc_info=True)
            if on_iteration_complete is not None:
                best_so_far = _best_candidate(candidates, stop_at_stage)
                iter_record["best_so_far_iteration"] = int(best_so_far["record"]["iteration"])
                on_iteration_complete(
                    iter_record,
                    best_so_far["spec"],
                    best_so_far["mesh"],
                    best_so_far["solver_meta"],
                    best_so_far["print_report"],
                    best_so_far["bed_fit"],
                    best_so_far.get("fem_tuple"),
                )

            _let_go(candidates, stop_at_stage)
            mesh = fem_tuple = solver_meta = None                    # the best one lives in `candidates`, every round on the disk of the caller
            give_back()
            prev_spec = spec
            prev_preview_path = rendered_path
            prev_validation_text = format_validation_feedback(validation)
            prev_metrics_text = metrics_summary
            prev_critic_feedback = (
                f"Ocena: {critic['score_0_10']}/10. "
                f"Wady: {'; '.join(critic['defects'])}. "
                f"Co poprawić teraz: {critic['concrete_fix_instructions']}"
                + (f" NARYSUJ OD NOWA: {critic[critic_list.REDRAW]}" if critic.get(critic_list.REDRAW) else "")
            )

            if (not force_full_iterations) and it >= 1 and critic["approved"] and critic["score_0_10"] >= 8.2:
                emit_progress(f"Zakończono wcześnie w iteracji {it}/{max_iters} (ocena {critic['score_0_10']}/10).", it)
                break

        best = _best_candidate(candidates, stop_at_stage)
        best_spec: BionicSpec = best["spec"]

        emit_progress(
            f"Finalizacja najlepszego modelu ({best_spec.project_name}, jakość {best_spec.bionic.mesh_quality})...",
            len(history),
        )
        final_preview_path = renders_dir / f"job_{job_id}_final.png"
        can_reuse_best = (
            best.get("mesh") is not None
            and best.get("fem_tuple") is not None
            and best.get("eval_quality") == best_spec.bionic.mesh_quality
            and not best_spec.bionic.voxel_size_mm
        )

        later = bool(check_later is not None and check_later(best_spec))
        lock_ctx = output_lock if output_lock is not None else nullcontext()
        if final_dir is not None:
            output_dir = Path(final_dir)
            output_dir.mkdir(parents=True, exist_ok=True)
        with lock_ctx:
            _check_cancelled()
            if still_wanted is not None and not still_wanted():
                final_mesh, final_solver_meta, final_fem_tuple = best["mesh"], dict(best["solver_meta"]), best.get("fem_tuple")
                final_print_report, final_bed_fit, final_rendered, final_err = dict(best["print_report"]), dict(best["bed_fit"]), None, None
            elif can_reuse_best:
                final_mesh = best["mesh"]
                final_solver_meta = _copy_eval_artifacts_to_output(best["solver_meta"], output_dir)
                final_print_report = dict(best["print_report"])
                final_bed_fit = dict(best["bed_fit"])
                final_fem_tuple = best["fem_tuple"]
                try:
                    fem_res, dims = final_fem_tuple
                    build_fem_preview_mesh(fem_res, *dims, best_spec).export(str(output_dir / "latest_fem_preview.ply"))
                except Exception:
                    logger.warning("Failed to export final FEM preview PLY", exc_info=True)
                best_prev = Path(best["record"]["preview_path"]) if best["record"].get("preview_path") else None
                if best_prev and best_prev.is_file():
                    final_preview_path.write_bytes(best_prev.read_bytes())
                    final_rendered = final_preview_path
                else:
                    final_rendered = None
                final_err = None
            else:
                (
                    final_mesh,
                    final_solver_meta,
                    final_print_report,
                    final_bed_fit,
                    final_rendered,
                    final_fem_tuple,
                    final_err,
                ) = _evaluate_spec_geometry(
                    best_spec,
                    output_dir,
                    final_preview_path,
                    eval_quality=best_spec.bionic.mesh_quality,
                    save_fem_preview=True,
                    stop_at_stage=stop_at_stage,
                    final_check_max_elements=200_000,
                    check=not later,
                )
                final_solver_meta.pop("seconds", None)

            if final_err and best["mesh"] is not None:
                final_mesh = best["mesh"]
                final_solver_meta = _copy_eval_artifacts_to_output(best["solver_meta"], output_dir)
                final_print_report = dict(best["print_report"])
                final_bed_fit = dict(best["bed_fit"])
                final_fem_tuple = best.get("fem_tuple")
                best_prev = Path(best["record"]["preview_path"]) if best["record"].get("preview_path") else None
                if best_prev and best_prev.is_file():
                    final_preview_path.write_bytes(best_prev.read_bytes())
                    final_rendered = final_preview_path
                else:
                    final_rendered = None
                warnings.append(
                    f"Finalna jakość {best_spec.bionic.mesh_quality} nie powiodła się ({final_err}); zachowano najlepszy wariant z pętli."
                )

        told, now = best["solver_meta"].get("final_check"), final_solver_meta.get("final_check")
        if critic_list.meets(told) and isinstance(now, dict) and not now.get("error") and not critic_list.meets(now):      # the finished body is built finer than those of the rounds
            a, b, goal = (f"{math.floor(v * float(now.get('target_safety_factor') or 2.0) * 100.0) / 100.0:.2f}".replace(".", ",") for v in (critic_list.factor(told), critic_list.factor(now), 1.0))
            warnings.append(f"W rundzie bryła miała zapas {a}, a zbudowana dokładniej ma w najsłabszym miejscu {b} przy wymaganym {goal}. Liczy się ten drugi wynik: użyj „Wzmocnij”.")
        return {
            "best_spec": best_spec,
            "best_iteration": int(best["record"]["iteration"]),
            "mesh": final_mesh,
            "solver_meta": final_solver_meta,
            "print_report": final_print_report,
            "bed_fit": final_bed_fit,
            "fem_tuple": final_fem_tuple,
            "final_preview_path": str(final_rendered) if final_rendered else None,
            "final_preview_url": f"/outputs/renders/{final_rendered.name}" if final_rendered else None,
            "architect_plan": architect_plan,
            "history": history,
            "warnings": warnings,
            "stop_at_stage": stop_at_stage,
            "provider_summary": f"{provider}:{model_name or 'default'} (iter={len(history)}/{max_iters}, effort={effort})",
        }
    finally:
        shutil.rmtree(eval_work_dir, ignore_errors=True)

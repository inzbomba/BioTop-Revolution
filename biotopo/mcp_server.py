"""Official MCP Server exposing BioTop Studio 4-Stage CAD/FEM/3D-Print & Iterative Agent Pipeline."""

from __future__ import annotations
import argparse
import base64
import functools
import hmac
import ipaddress
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import quote
import httpx
import anyio.from_thread
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from biotopo.ai import short_schema
from biotopo.ai.design_knowledge import CORE, get_cards, guess_lang, knowledge_full, knowledge_index, look_block, process_text, select_cards
from biotopo.ai.router import ANTIGRAVITY_MODELS, EFFORT_LEVELS, PRIORITIES, SYSTEM_PROMPT, clean_priorities, priorities_text
from biotopo.ai.validator import format_validation_feedback, validate_bionic_spec
from biotopo.materials import MATERIALS
from biotopo.models import BionicSpec, INTERNAL_CORE_MODES, PRESETS
from biotopo import check_choice
from biotopo.notices import collect_notices
from biotopo.print3d.splitter import PRINTER_PROFILES

STUDIO_URL = os.getenv("BIOTOPO_STUDIO_URL", "http://127.0.0.1:8080").rstrip("/")

# ToolAnnotations presets for MCP 2.0 clients (Google Antigravity / Anthropic Claude / etc.)
_ANN_READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
_ANN_ANALYZE = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
_ANN_MUTATE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
_ANN_MUTATE_IDEM = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
_ANN_LLM = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True)
_ANN_EXPORT = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

mcp = MCPServer(
    name="biotopo-studio",
    title="BIOTOP - Stwarzanie Organiczne (CAD & FEM 3D)",
    description=(
        "Sterowanie 4-etapowym studiem projektowania bionicznego, walidacją BionicSpec, "
        "podglądem 4-rzutowym PNG, pętlą iteracyjną i eksportem CAD z poziomu Antigravity."
    ),
    instructions=(
        "BioTop Studio (" + STUDIO_URL + ") ma generator, który rzeźbi formy z Twojego projektu, od uchwytu na śruby po dach: powłoki, żebra, pnie, gałęzie, otwory, zmienną grubość. Ty projektujesz, generator robi bryłę, program ją sprawdza. Oddajesz bryłę z generatora.\n"
        "1. `biotopo_get_design_knowledge(task=\"polecenie użytkownika\")`: to samo polecenie projektowe, które dostaje AI na ekranie programu, i metoda. Cele, które wymienił użytkownik (np. dużo światła), podaj w `priorities`; sam ich nie dopisuj.\n"
        "2. Opisz zadanie najpierw samymi siłami, bez nazwy rzeczy, bo nazwa podsuwa wzór z katalogu. Wyprowadź z nich całą formę, wróć do słów użytkownika, sprawdź, czy rzecz robi to, do czego służy, i napisz pełny projekt (BionicSpec: `bounding_box_mm`, `material`, `zones`, `strokes`, `bionic`, `loads`). Oddaj go do `biotopo_build_form(project=...)`: po 1–3 minutach masz obraz, uwagi i gotowy plik STL (`body_file`).\n"
        "3. OBEJRZYJ obraz: całość, łączenia, detal. Nazwij 1–3 konkretne wady i popraw tylko je: `biotopo_build_form(changes=...)`. Co najmniej jedna taka runda; pierwsza wersja bywa niedopracowana i właśnie poprawki robią z niej dobrą formę.\n"
        "Siły wpisz też słowami do `loads.forces`: [{id, label: {pl, en}, value, unit: 'kg'|'kg/m2'|'N'|'kPa', direction: 'down'|'up'|'side'|'any_side', why: {pl, en}, source: 'described' (liczba użytkownika) | 'assumed' (Twoje założenie), carried_by: [nazwy stref, płyt, `surface_loads` albo 'snow_kpa'/'wind_kpa']}]. Pchnięcie z każdej strony (`any_side`) niesie nie strefa, tylko cztery `load_cases`: `push_x+`, `push_x-`, `push_y+`, `push_y-` z `push_n` (N); wtedy `carried_by: []`. Kontrola porównuje wielkości: strefa o nazwie z listy, ale z mniejszą siłą, zatrzymuje werdykt „Wytrzyma”. Okno pokaże je użytkownikowi obok tego, co naprawdę policzono.\n"
        "4. SPRAWDŹ gotową bryłę: `biotopo_final_check`. Najpierw przychodzą naprężenia i ugięcia, potem zgrubne wyboczenie; resztę odda `biotopo_check_progress`. O wytrzymałości mówi tylko ten werdykt.\n"
        "5. ODDAJ plik `body_file` bez przeróbek. Jedna dobra forma z poprawkami wystarcza; trzy różne formy są potrzebne tylko do karty koncepcji (`biotopo_concept_start`) albo gdy użytkownik chce wybierać. Projekt zostaje w programie i użytkownik może go dalej zmieniać: wymiary, żebra, materiał, podział do druku. Bryła z własnego kodu to dla niego martwa siatka.\n"
        "Generator robi też rzeczy dokładne, więc nie są powodem do własnego kodu: płaski wierzch (`flat_top: true`), płaski spód (`flat_base_cut: true`), otwór na śrubę (strefa `anchor` z `hole_radius`), miejsce wolne (`keep_out`), wycięcie (`cutout`), wymiary w milimetrach, druk bez podpór (`design_scope: print_3d`).\n"
        "Prostopadłościan, belka i płyta z przyzwyczajenia to nawyk ze zwykłego CAD-a. Prosta forma jest dobra, gdy wynika z sił, z funkcji albo ze słów użytkownika. Charakteru (gładki, ażurowy, rozgałęziony) nie dodawaj od siebie.\n"
        "W każdej odpowiedzi przeczytaj `next_step` i `notices`: program pisze tam, co dalej, czego nie zrobił tak, jak kazano, i którym liczbom nie wierzyć. Przekaż to użytkownikowi. Uwaga z `fix` ma gotową zmianę (`fix.patch`): po zgodzie użytkownika podaj ją do `biotopo_patch_spec`; liczbę opisaną w `fix.ask` (np. siła pchnięcia z boku) może wybrać sam.\n"
        "Narzędzia pomocnicze: `biotopo_force_sketch` pokazuje drogi sił, gdy nie wiesz, którędy pójdą (pręty i płyty, to podgląd, nie projekt). `biotopo_check_body` sprawdza bryłę, którą użytkownik już ma. Schemat wszystkich pól: `biotopo_get_spec_schema`; zlecenia z ekranu: `biotopo_get_pending_task`; podział do druku: etap 4 z `split_mode=\"auto\"`; części wciskane bez kleju: etap 4 z `split_mode=\"manual\"`, `split_style=\"grown_calyx\"`, a już w projekcie podstawa mniejsza niż stół drukarki, miejsca łączeń od 14 mm grubości i ok. 50 mm prostego odcinka między rozwidleniami (najpewniejsza okrągła gałąź 19–27 mm); praca z kartą koncepcji dla klienta: `biotopo_concept_start`.\n"
        "EN: YOU DESIGN, THE GENERATOR MAKES THE BODY, THE PROGRAM CHECKS IT. 1. `biotopo_get_design_knowledge(task)`. 2. Describe the task by its forces first, without the name of the thing (a name suggests a catalogue pattern), derive the whole form, check against the words of the user that it does what it is for, and write the project; `biotopo_build_form(project=...)` returns a picture, notices and the STL (`body_file`). "
        "3. Look, name 1–3 concrete flaws, correct only those with `biotopo_build_form(changes=...)`, at least once. 4. `biotopo_final_check`. 5. Hand over `body_file` as it is. Flat tops, screw holes, free places and exact sizes are made by the generator too, so they are no reason for own code: such a body is a dead mesh to the user. "
        "Write the forces in words to `loads.forces` too (id, label, value, unit: 'kg'|'kg/m2'|'N'|'kPa', direction, why, source: 'described' = the user's number, 'assumed' = yours, carried_by). A push from any side (`any_side`) is carried by no zone but by four `load_cases`, `push_x+`, `push_x-`, `push_y+`, `push_y-` with `push_n` (N); its `carried_by` stays []. The check compares the sizes: a zone with a smaller force than the list says stops “Holds”. One good form with corrections is enough; three different forms are only for the concept card or when the user wants to choose. The window shows the forces beside what was really computed. "
        "Parts that push together without glue: stage 4 with `split_mode='manual'`, `split_style='grown_calyx'`; design for it from the start: a base smaller than the bed, at least 14 mm of thickness where it is joined, about 50 mm of straight length between forks (the surest is a round branch of 19–27 mm). `biotopo_force_sketch` is only a preview of the force paths; `biotopo_check_body` checks a body the user already has. Read `next_step` and `notices`; a notice with `fix` has a ready change (`fix.patch`) for `biotopo_patch_spec`, and the user may choose the number named in `fix.ask`."
    ),
)

_REMOTE = True                       # main() lifts it for stdio only: over HTTP the caller is not the owner of this disk
_MAX_FILE = 150 * 1024 * 1024


def _local_file(path: str, what: str) -> Path:
    """File named by the agent. Over stdio the agent runs as the same user; over HTTP only BIOTOPO_FILE_ROOTS are readable."""
    from biotopo.engine.external_body import resolve_allowed

    if _REMOTE:
        roots = [Path(p).expanduser().resolve() for p in os.getenv("BIOTOPO_FILE_ROOTS", "").split(os.pathsep) if p.strip()]
        return resolve_allowed(path, roots)
    p = Path(str(path)).expanduser()
    if not p.is_file():
        raise ValueError(f"Nie ma pliku {what}: {path} / File not found.")
    return p.resolve()


def _file_bytes(path: str, what: str) -> Tuple[str, bytes]:
    p = _local_file(path, what)
    if p.stat().st_size > _MAX_FILE:                      # refused before it fills the memory of this process
        raise ValueError(f"Plik {what} jest większy niż 150 MB: {p.name} / The file is larger than 150 MB.")
    return p.name, p.read_bytes()


def _api_form(path: str, data: Dict[str, Any], files: List[Any], timeout: float, tool_name: str) -> Dict[str, Any]:
    """POST multipart to the studio; a refused request comes back as {'error': ...} so that the agent can correct it."""
    headers = {"X-Biotopo-Client": "antigravity_mcp", "X-Biotopo-Tool": tool_name}
    if key := os.getenv("BIOTOPO_API_KEY", "").strip():
        headers["X-API-Key"] = key
    try:
        with httpx.Client(timeout=timeout, headers=headers) as client:
            resp = client.post(f"{STUDIO_URL}{path}", data=data, files=files or None)
    except httpx.TimeoutException as exc:
        raise RuntimeError(f"Przekroczono {int(timeout)} s. Podaj większe h_mm albo uprość siatkę. / Timed out: use a larger h_mm or a simpler mesh.") from exc
    except httpx.ConnectError as exc:
        raise RuntimeError(f"BioTop Studio nie odpowiada pod {STUDIO_URL}. Uruchom serwer. / BioTop Studio does not answer, start the server.") from exc
    if resp.status_code in (404, 409, 413, 422):
        try:
            return {"error": resp.json().get("detail")}
        except ValueError:
            return {"error": resp.text[:2000]}
    if resp.status_code >= 400:
        raise RuntimeError(f"Błąd BioTop Studio HTTP {resp.status_code}: {resp.text[:2000]}")
    return resp.json()


def _as_dict(value: Any, what: str) -> Dict[str, Any]:
    """Some clients send an object argument as JSON text."""
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip() else {}
        except json.JSONDecodeError as exc:
            raise ValueError(f"{what}: to nie jest poprawny JSON ({exc}). / {what} is not valid JSON.") from exc
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{what}: podaj obiekt, nie {type(value).__name__}. / Give an object.")
    return value


_START = {
    "pl": "Nowa rzecz: `biotopo_get_design_knowledge(task)` po polecenie projektowe, potem pełny projekt do `biotopo_build_form(project=...)`. Generator oddaje obraz i gotowy plik STL; poprawki idą przez `biotopo_build_form(changes=...)`. Płaskie wierzchy, otwory na śruby i dokładne wymiary też robi generator.",
    "en": "A new thing: `biotopo_get_design_knowledge(task)` for the design prompt, then the whole project to `biotopo_build_form(project=...)`. The generator returns a picture and the finished STL; corrections go through `biotopo_build_form(changes=...)`. Flat tops, screw holes and exact sizes are made by the generator too.",
}

_CHECK_KEYS = ("verdict", "sf_p98", "sf_max_excl", "target_safety_factor", "deflection", "tension", "loads", "load_cases", "envelope", "supports_missed", "not_modelled", "modal", "buckling",
               "self_weight", "hotspot_mm", "load_path_ok", "load_zones_missed", "loads_left_out", "cases_left_out", "forces_opposed", "forces_left_out", "forces_too_small", "own_weight_missing", "own_weight_left_out", "loose_parts", "loose_volume_pct", "h_mm", "elements", "elements_per_wall", "estimate", "step_times_s", "time_s", "in_file", "error", "error_en", "pending", "form", "tipping", "foundation")


def _short_check(fc: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return {k: fc[k] for k in _CHECK_KEYS if k in (fc or {})}


def _follow_check(wait_s: float, ctx: Optional[Context], tool_name: str, number: Optional[int] = None, whole: bool = False) -> Dict[str, Any]:
    """Waits for the running check at most `wait_s`, passing its progress to the client every few seconds."""
    end = time.monotonic() + max(0.0, min(1500.0, float(wait_s)))
    while True:
        left = end - time.monotonic()
        c = _api("GET", f"/api/check/progress?wait_s={max(0.0, min(4.0, left)):.1f}&id={int(number or 0)}", timeout=40.0, tool_name=tool_name)
        if ctx is not None:
            try:
                anyio.from_thread.run(ctx.report_progress, float(c.get("elapsed_s") or 0.0), None, f"{c.get('pl', '')} / {c.get('en', '')}")
            except Exception:                                        # a client that takes no progress still gets the result
                ctx = None
        if c["state"] not in ("running", "waiting") or time.monotonic() >= end:
            break
    fc = c.get("final_check") or c.get("partial")
    out: Dict[str, Any] = {"check_status": {"done": "completed", "error": "failed"}.get(c["state"], c["state"]), "check_id": c.get("id"), "elapsed_s": c.get("elapsed_s"), "check": dict(fc or {}) if whole else _short_check(fc)}
    if c["state"] == "gone":
        out["next_step"] = "Program nie pamięta już tej kontroli: uruchom ją jeszcze raz. / The program no longer remembers this check: run it again."
    if c["state"] in ("running", "waiting"):
        out.update(now=c.get("pl"), now_en=c.get("en"), pending=c.get("pending") or ["static"],
                   next_step="Kontrola liczy dalej. Wywołaj `biotopo_check_progress(check_id)` po resztę; `cancel: true` przerywa i zostawia gotowe naprężenia. / Still computing: call `biotopo_check_progress` for the rest.")
        if fc:
            out["preliminary"] = "To nie jest wynik: naprężenia i ugięcia są już policzone, ale reszta jeszcze się liczy i może zmienić ocenę. / This is not the result: stresses and deflections are computed, but the rest is still being computed and may change the verdict."
    return out


def _follow_split(wait_s: float, ctx: Optional[Context], tool_name: str, number: int) -> Dict[str, Any]:
    """Waits for a division at most `wait_s`. Finished: the state with the parts; refused: the same error as ever; still running: what it does now and how to ask again."""
    end = time.monotonic() + max(0.0, min(1500.0, float(wait_s)))
    while True:
        c = _api("GET", f"/api/split/progress?wait_s={max(0.0, min(4.0, end - time.monotonic())):.1f}&id={int(number or 0)}", timeout=40.0, tool_name=tool_name)
        if ctx is not None:
            try:
                anyio.from_thread.run(ctx.report_progress, float(c.get("elapsed_s") or 0.0), None, f"{c.get('pl', '')} / {c.get('en', '')}")
            except Exception:                                        # a client that takes no progress still gets the result
                ctx = None
        if c["state"] != "running" or time.monotonic() >= end:
            break
    about = {"split_id": c.get("id"), "elapsed_s": c.get("elapsed_s")}
    if c["state"] == "running":
        return {"split_status": "running", **about, "now": c.get("pl"), "now_en": c.get("en"), "steps": (c.get("steps") or [])[-4:],
                "next_step": f"Podział liczy się dalej w programie, nic nie przepadło. Wywołaj `biotopo_split_progress(split_id={c.get('id')})` po wynik. Nie zaczynaj go od nowa i nie zmieniaj w tym czasie projektu. / Still computing, nothing is lost: call `biotopo_split_progress(split_id={c.get('id')})` for the result; do not start again."}
    if c["state"] == "error":
        raise RuntimeError(f"Błąd BioTop Studio HTTP {c.get('http_status', 500)}: {json.dumps({'detail': c.get('error')}, ensure_ascii=False)}")
    if c["state"] != "done" or c.get("replaced"):
        told = {"cancelled": "Podział przerwano, bryła została bez zmian. / The division was stopped; the body stays as it was.", "done": "Te części zastąpił już nowszy podział albo nowa bryła. / A newer division or a new body has replaced these parts.",
                "idle": "Żaden podział nie był zaczęty. / No division has been started."}.get(c["state"], "Program nie pamięta już tego podziału: uruchom go jeszcze raz. / The program no longer remembers this division: run it again.")
        return {"split_status": "replaced" if c["state"] == "done" else c["state"], **about, "next_step": told}
    return {"split_status": "completed", **about, **_compact_state(_api("GET", "/api/state", timeout=60.0, tool_name=tool_name), include_spec=False)}


_register_tool = mcp.tool


def _tool(**options: Any) -> Any:
    """`mcp.tool` that lets the agent read why a call failed: the library shows only the text of a ToolError and hides the
    rest behind “Error executing tool”. The function itself stays as written, for direct callers."""

    def register(fn: Any) -> Any:
        @functools.wraps(fn)
        def run(*args: Any, **kwargs: Any) -> Any:
            try:
                return fn(*args, **kwargs)
            except (RuntimeError, ValueError, OSError) as exc:
                raise ToolError(str(exc) or type(exc).__name__) from exc

        _register_tool(**options)(run)
        return fn

    return register


mcp.tool = _tool  # type: ignore[method-assign]


def _api(
    method: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: float = 360.0,
    tool_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Call the live BioTop Studio FastAPI backend cleanly."""
    url = f"{STUDIO_URL}{path}"
    api_key = os.getenv("BIOTOPO_API_KEY", "").strip()
    headers: Dict[str, str] = {"X-Biotopo-Client": "antigravity_mcp"}
    if tool_name:
        headers["X-Biotopo-Tool"] = tool_name
    if api_key:
        headers["X-API-Key"] = api_key
    try:
        with httpx.Client(timeout=timeout, headers=headers) as client:
            if method == "GET":
                resp = client.get(url)
            else:
                resp = client.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()
    except httpx.TimeoutException as exc:
        raise RuntimeError(
            f"Przekroczono limit czasu ({int(timeout)}s) żądania {method} {path} do BioTop Studio — "
            "program może liczyć dalej. Zanim ponowisz, sprawdź `biotopo_get_state`. Długie prace wykonuj krok po kroku (`biotopo_run_stage(2)` -> `(3)` -> `(4)`). / The program may still be computing: look at `biotopo_get_state` before you repeat."
        ) from exc
    except httpx.ConnectError as exc:
        start_py_path = str(Path(__file__).resolve().parents[1] / "start.py")
        raise RuntimeError(
            f"BioTop Studio nie odpowiada pod {STUDIO_URL}. "
            f"Uruchom serwer poleceniem 'python {start_py_path} --host 127.0.0.1 --port 8080'."
        ) from exc
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(f"Błąd BioTop Studio HTTP {exc.response.status_code}: {exc.response.text}") from exc


def _compact_state(data: Dict[str, Any], include_spec: bool = False) -> Dict[str, Any]:
    """Summarize studio state cleanly without dumping huge catalogs."""
    spec = data.get("spec", {})
    sm = data.get("solver_meta", {})
    pr = data.get("print_report", {})
    sr = data.get("split_report")
    summary: Dict[str, Any] = {
        "studio_url": STUDIO_URL,
        "new_design": _START["pl"] + " / " + _START["en"],
        "state_version": data.get("state_version"),
        "project_name": spec.get("project_name"),
        "active_stage": data.get("active_stage"),
        "stage_status": data.get("stage_status"),
        "stage_timings_sec": data.get("stage_timings"),
        "last_provider": data.get("last_provider"),
        "bounding_box_mm": spec.get("bounding_box_mm"),
        "material": spec.get("material"),
        "engine": spec.get("engine", "classic"),
        "archetype": (spec.get("bionic") or {}).get("archetype"),
        "design_scope": (spec.get("bionic") or {}).get("design_scope"),
        "print_structure_mode": (spec.get("bionic") or {}).get("print_structure_mode"),
        "construction_mode": (spec.get("bionic") or {}).get("construction_mode"),
        "construction_modes_mix": (spec.get("bionic") or {}).get("construction_modes_mix") or [],
        "spatial_freedom": (spec.get("bionic") or {}).get("spatial_freedom"),
        "bionic_flair": (spec.get("bionic") or {}).get("bionic_flair"),
        "material_purpose": (spec.get("bionic") or {}).get("material_purpose"),
        "bio_pattern": (spec.get("bionic") or {}).get("bio_pattern"),
        "mesh_quality": (spec.get("bionic") or {}).get("mesh_quality"),
        "hollow_wall_mm": (spec.get("bionic") or {}).get("hollow_wall_mm"),
        "bed_fit": data.get("bed_fit"),
        "preview_render_path": data.get("preview_render_path"),
        # settings carried out differently than asked, or numbers not to be trusted: read these before judging the result
        "notices": data.get("notices") or [],
        # the forces in plain words, as the window lists them: `counted` is what the check really had, `extra` presses too but is not on the list
        "forces": data.get("forces"),
        "solver_meta": {
            k: sm.get(k)
            for k in (
                "grid_resolution",
                "voxel_size_mm",
                "faces",
                "connected_components",
                "compute_time_sec",
                "max_von_mises_mpa",
                "allowable_stress_mpa",
                "design_allowable_mpa",
                "strength_checked",
                "safety_factor",
                "safety_factor_coarse",
                "target_safety_factor",
                "strength_target_met",
                "verdict",
                "stress_utilization_pct",
                "stress_concentration_kt",
                "first_eigenfreq_hz",
                "buckling_load_factor",
                "stability_ok",
                "vascular_report",
                "stress_hotspots_mm",
                "low_stress_zones_mm",
                "genetic_report",
                "design_scope",
                "print_structure_mode",
                "adaptive_volfrac",
                "primary_load_mode",
                "primary_load_dir",
                "max_displacement_mm",
                "cad_precision_applied",
                "holes_cut",
                "portals_cut",
                "flat_base_trimmed",
                "hollow_shelled",
                "ground_contact_count",
                "ground_contact_area_mm2",
                "ground_contact_area_cm2",
                "ground_total_force_n",
                "ground_total_shear_n",
                "ground_max_pressure_mpa",
                "ground_load_balance_pct",
                "ground_max_coplanar_gap_mm",
                "ground_uplift_detected",
                "ground_contacts",
                "stroke_mode_hints_used",
                "nozzle_mm",
                "min_wall_target_mm",
                "measured_min_wall_mm",
                "thin_wall_pct",
                "wall_thickness_ok",
                "sdf_accel_backend",
                "engine_requested",
                "engine_used",
                "engine_fem_used",
                "engine_sdf_used",
                "engine_sdf_path",
                "engine_fallback_used",
                "engine_fallback_reason",
                "sf_source",
                "formwork_report",
                "stl_path",
                "obj_path",
            )
            if k in sm
        },
        "print_report": {
            k: pr.get(k)
            for k in (
                "is_watertight",
                "volume_cm3",
                "selected_mass_g",
                "selected_cost_pln",
                "best_orientation",
                "best_orientation_overhang_pct",
                "supports_needed",
                "estimated_print_time_min",
                "selected_printer",
                "nozzle_mm",
                "min_wall_target_mm",
                "measured_min_wall_mm",
                "thin_wall_pct",
                "wall_thickness_ok",
                "design_scope",
                "print_structure_mode",
                "dfam_enforced",
            )
            if k in pr
        },
    }
    if sr:
        summary["split_report"] = {
            "was_split": sr.get("was_split"),
            "parts_count": sr.get("parts_count", sr.get("part_count")),
            "split_style": sr.get("split_style"),
            "seam_clearance_mm": sr.get("seam_clearance_mm"),
            **({"seam_gaps": sr["seam_gaps"]} if sr.get("seam_gaps") else {}),
            "stress_guided_used": sr.get("stress_guided_used"),
            "zip_path": sr.get("zip_path"),
            **({k: sr[k] for k in ("split_mode", "styles_used", "notices", "problems") if sr.get(k)}),
            **({"seams": [{k: q.get(k) for k in ("seam", "parts", "style", "load", "why", "glue", "pins", "clearance_mm", "look", "visible_because", "grown", "dots")} for q in sr["seams"]]} if sr.get("seams") else {}),
            **({"assembly": [{k: q.get(k) for k in ("step", "moving", "fixed", "direction", "twist", "motion", "text", "ok")} for q in sr["assembly_plan"]]} if sr.get("assembly_plan") else {}),
            **({"assembly_verification": {k: sr["assembly_verification"].get(k) for k in ("ok", "codes", "insertion_ok", "all_watertight")}} if sr.get("assembly_verification") else {}),
            **({"plates": [{"plate": q["plate"], "parts": [p["part_id"] for p in q["parts"]], "height_mm": q["height_mm"], **({"on_stands": [p["part_id"] for p in q["parts"] if p.get("stand")]} if any(p.get("stand") for p in q["parts"]) else {})} for q in sr["bed_layout"]["plates"]], "not_on_any_plate": sr["bed_layout"]["not_placed"]} if sr.get("bed_layout") else {}),
            **({"bone_core": {k: v for k, v in sr["bone_core"].items() if k not in ("parts", "section_url")}} if sr.get("bone_core") else {}),
            **({"assembly_ready": sr["assembly_view"]["ready"], "assembly_why_not": None if sr["assembly_view"]["ready"] else sr["assembly_view"]["why"]} if sr.get("assembly_view") else {}),
            **({"assembly_manifest": sr.get("assembly_manifest")} if sr.get("assembly_manifest") and not sr.get("seams") else {}),
            "parts": [
                {
                    "name": p.get("name", p.get("part_name")),
                    "extents_mm": p.get("extents_mm", p.get("size_mm")),
                    "volume_cm3": p.get("volume_cm3"),
                    "is_watertight": p.get("is_watertight"),
                    **({"bone_core": {k: p["bone_core"].get(k) for k in ("hollow", "why_not", "mass_g", "mass_full_g", "lighter_pct", "drains")}} if p.get("bone_core") else {}),
                    **({"role": p.get("role")} if p.get("role") else {}),
                    **({"assembly_step": p.get("assembly_step")} if p.get("assembly_step") is not None else {}),
                }
                for p in sr.get("parts", [])
            ],
        }
    if include_spec:
        summary["spec"] = spec
    return summary


def _api_bytes(
    path: str,
    timeout: float = 60.0,
    tool_name: Optional[str] = None,
) -> bytes:
    """Fetch binary artifacts (e.g. STL/PLY) from the live BioTop Studio server."""
    url = path if str(path).startswith(("http://", "https://")) else f"{STUDIO_URL}{path}"
    api_key = os.getenv("BIOTOPO_API_KEY", "").strip()
    headers: Dict[str, str] = {"X-Biotopo-Client": "antigravity_mcp"}
    if tool_name:
        headers["X-Biotopo-Tool"] = tool_name
    if api_key:
        headers["X-API-Key"] = api_key
    try:
        with httpx.Client(timeout=timeout, headers=headers) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return resp.content
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(f"Błąd BioTop Studio HTTP {exc.response.status_code} dla {path}: {exc.response.text}") from exc
    except httpx.ConnectError as exc:
        raise RuntimeError(f"BioTop Studio nie odpowiada pod {STUDIO_URL}.") from exc


def _as_list(value: Any, what: str) -> List[Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip() else []
        except json.JSONDecodeError as exc:
            raise ValueError(f"{what}: to nie jest poprawny JSON ({exc}). / {what} is not valid JSON.") from exc
    if value is None:
        return []
    return [value] if isinstance(value, dict) else list(value)


def _sketch_brief(out: Dict[str, Any]) -> Dict[str, Any]:
    keep = ("name", "idea", "line", "mass_kg", "plate_thickness", "weakest_euler", "sketch_deflection", "tipping", "print", "notices", "files")
    return {"sketch_id": out["id"], "level": "sketch", "says": out["says"], "variants": [{"variant": n, **{k: v[k] for k in keep if v.get(k) is not None}, "limbs": len(v["limbs"])} for n, v in enumerate(out["variants"], 1)],
            "left_out": out["left_out"], "load_cases": out["load_cases"], "picture_path": out["picture_path"], "picture_url": f"{STUDIO_URL}{out['picture_url']}", "time_s": out["time_s"]}


def _edit_examples(out: Dict[str, Any], more: Any) -> Dict[str, Any]:
    """Corrections with the real limb numbers of the first variant: to copy and change, not to look up."""
    limbs, task = out["variants"][0]["limbs"], out["task"]
    if not limbs:
        return {}
    long_ = max(limbs, key=lambda q: float(q["length"]))
    thin = min(limbs, key=lambda q: float(q["diameter"]))
    step = float(f"{0.12 * float(out['variants'][0]['size_mm']) / {'mm': 1.0, 'cm': 10.0, 'm': 1000.0}[task.get('units', 'mm')]:.2g}")
    ex: Dict[str, Any] = {"tool": f"biotopo_edit_sketch(sketch_id=\"{out['id']}\", variant=1, edits=[...])",
                          "ramie przeszkadza dloni albo rzeczy / a limb is in the way": {"op": "move", "limb": long_["limb"], "point": "middle", "by": [step, 0, 0]},
                          "za cienkie / too thin": {"op": "thickness", "limbs": [thin["limb"]], "times": 1.4}, "niepotrzebne / not needed": {"op": "remove", "limbs": [thin["limb"]]}}
    tops = [s for s in task.get("surfaces", []) if not s.get("rim")]
    if tops:
        s = tops[0]
        ex["rzecz ma sie nie zsuwac / nothing may slide off"] = f"nowy szkic z `\"rim\"` (wysokosc rantu) w powierzchni / sketch again with a `rim` in the surface: {json.dumps({**{k: s[k] for k in ('name', 'x', 'y', 'z') if k in s}, 'rim': float(f'{0.1 * step:.2g}')}, ensure_ascii=False)}"
        y = s["y"][1]
        ex["porecz, haczyk, uchwyt / rail, hook, handle"] = {"op": "extra", "name": "uchwyt", "points": [[s["x"][0], y, s["z"]], [s["x"][0], y, s["z"] + step], [s["x"][1], y, s["z"] + step], [s["x"][1], y, s["z"]]], "diameter": float(f"{0.12 * step:.2g}")}
    return ex


@mcp.tool(annotations=_ANN_READ)
def biotopo_get_design_knowledge(task: str = "", card_ids: Optional[List[str]] = None, lang: Optional[str] = None, priorities: Optional[List[str]] = None) -> Dict[str, Any]:
    """KROK 1 każdego projektu: polecenie projektowe BioTop (to samo, które dostaje AI na ekranie), metoda „najpierw siły, potem kształt” i lista kart; treść karty dostaniesz przez `card_ids` (kość, rura, łuk, drzewo, powłoka, kręgi, styki, szew, ściana, pułapki, kryteria). STEP 1 of every design: the design prompt, the method and the list of cards (text by `card_ids`); lang 'pl' | 'en'.

    `priorities`: cele, które wymienił użytkownik: 'daylight' | 'water_snow_runoff' | 'easy_cleaning' | 'simple_smooth' | 'low_material'. Nie dopisuj ich sam. / goals the user named; do not add any yourself.
    `task`: opis zadania słowami użytkownika. `card_ids`: konkretne karty z listy `cards` zamiast doboru.
    """
    lg = "en" if str(lang or guess_lang(task)).lower().startswith("en") else "pl"
    if card_ids:
        try:
            text = "\n\n".join([CORE[lg]] + [c.text(lg, own_code=True) for c in get_cards(card_ids)])
        except KeyError as exc:
            return {"error": str(exc.args[0]), "cards": knowledge_index(lg)}
    else:
        text = CORE[lg]                                                # no card is pushed: one picked by a word would favour one form
    return {"lang": lg, "start_here": _START[lg], "priorities": clean_priorities(priorities), "goals": priorities_text(priorities, lg).strip(), "knowledge": text, "look": look_block(lg), "design_prompt": SYSTEM_PROMPT, "design_prompt_note": "To samo polecenie dostaje AI na ekranie programu. Projekt według niego oddaj do `biotopo_build_form(project=...)`. / The AI on the screen gets the same prompt; hand your project over to `biotopo_build_form(project=...)`.", "procedure": process_text(lg), "matching_cards": [c.id for c in select_cards(task)], "cards": knowledge_index(lg)}


def _built(data: Dict[str, Any], pre: Dict[str, Any]) -> List[Any]:
    """Picture of the grown body, its file and what to look at: the same answer for a new project and for a correction."""
    state = _compact_state(data)
    sm = data.get("solver_meta") or {}
    fc = sm.get("final_check")
    out: Dict[str, Any] = {
        "built_by": "generator BioTop", "body_mm": "STL w mm, układ projektu / STL in mm", "body_file": sm.get("stl_path"), "project_name": state.get("project_name"), "description": (data.get("spec") or {}).get("description"), "active_stage": state.get("active_stage"), "bounding_box_mm": state.get("bounding_box_mm"),
        "body": {k: sm.get(k) for k in ("connected_components", "voxel_size_mm", "self_weight_mass_kg", "measured_min_wall_mm", "safety_factor", "target_safety_factor") if sm.get(k) is not None},
        "check": _short_check(fc) if isinstance(fc, dict) else {k: v for k, v in check_choice.not_checked_notice().items() if k in ("pl", "en", "call")}, "validation_warnings": pre.get("warnings"),
        "notices": collect_notices(pre, {"notices": state["notices"]}), "look": look_block("pl"), "look_en": look_block("en"),
        "next_step": "Obejrzyj obraz i nazwij 1–3 konkretne wady: poszarpany brzeg, dziura w cienkiej płycie, luźna część, kanciaste łączenie. Popraw tylko je: `biotopo_build_form(changes={\"upsert_strokes\": [...], \"remove_strokes\": [...], \"bionic\": {...}})`, a dobre zostaw. Potem `biotopo_final_check` i oddaj plik `body_file` bez przeróbek. "
                     "/ Look, name 1–3 concrete flaws, correct only those with `changes`, keep the good. Then `biotopo_final_check`, and hand over `body_file` as it is.",
    }
    if not sm.get("stl_path") or int(state.get("active_stage") or 0) < 3:
        out["next_step"] = "Bryła jeszcze nie powstała: popraw błędy z `notices` i `validation_warnings` i wywołaj jeszcze raz. / There is no body yet: correct the errors and call again."
        return [json.dumps(out, ensure_ascii=False)]
    picture = [q for q in biotopo_render_preview(include_zones=False, annotate_engineering_grid=False) if isinstance(q, Image)]
    return [*picture, json.dumps(out, ensure_ascii=False)]


@mcp.tool(annotations=_ANN_MUTATE, structured_output=False)
def biotopo_build_form(project: Optional[Dict[str, Any] | str] = None, changes: Optional[Dict[str, Any] | str] = None) -> List[Any]:
    """KROK 2, główna droga: generator robi z Twojego projektu gotową bryłę. Oddaje obraz, uwagi i plik STL (`body_file`). Trwa zwykle 1–3 minuty. STEP 2, the main way: the generator makes the body from your project.

    project: pełny BionicSpec. Środek układu (0, 0, 0) leży w środku `bounding_box_mm`, z w górę, jednostki mm. Najczęstsze pola:
      project_name, description, bounding_box_mm [x, y, z], material, loads {snow_kpa, wind_kpa, model_scale, ...}, bionic {archetype, bio_pattern, construction_mode, organic_blend_radius, mesh_quality, flat_base_cut, design_scope, material_purpose (0 = oszczędnie, 1 = hojnie dla wygody i wyglądu; puste = jak zwykle)}
      strokes: krzywe, z których rośnie forma [{name, kind, points [[x, y, z], ...], radius_start, radius_end, flatten_y, flatten_z}]:
        kind 'plate' = powłoka, liść, półka, siedzisko (szerokość = 2·radius·flatten_y, grubość = 2·radius·flatten_z albo width_start/end i thickness_start/end; płaski wierzch: flat_top; punkty po łuku dają powłokę); 'spine' = żebro, pień, gałąź (inny promień na początku i końcu = zbieżność);
        'ring' = pierścień; 'cutout' = otwór, `applies_to` wskazuje, co wycina; 'wall' = ściana z otworami (`wall_data`)
      zones: [{name, role 'anchor' | 'ground_contact' | 'load' | 'keep_out' | 'solid_body', shape 'cylinder' | 'box' | 'sphere' | ..., center, radius, height, axis, hole_radius (otwór na śrubę), force_vector [x, y, z] w N}]
    changes: poprawka projektu, który jest w programie: {"upsert_strokes": [...], "remove_strokes": ["nazwa"], "upsert_zones": [...], "remove_zones": [...], "bionic": {...}}. Reszta zostaje bez zmian. / a correction of the open project.
    Pełny schemat pól: `biotopo_get_spec_schema`.
    """
    new, patch = _as_dict(project, "project"), _as_dict(changes, "changes")
    if bool(new) == bool(patch):
        raise ValueError("Podaj `project` (nowy projekt) albo `changes` (poprawka), nie oba naraz. / Give `project` or `changes`, not both.")
    label = "Projekt agenta (MCP)"
    if new:
        try:
            spec = BionicSpec.model_validate(new)
        except ValueError as exc:                                      # pydantic: which field and why, so the agent can put it right
            return [json.dumps({"error": str(exc)[:3000], "next_step": "Popraw wskazane pola i wywołaj jeszcze raz; schemat: `biotopo_get_spec_schema`. / Correct these fields and call again."}, ensure_ascii=False)]
        pre = validate_bionic_spec(spec)
        if not pre.get("ok", True):
            return [json.dumps({"error": pre["errors"], "warnings": pre["warnings"], "next_step": "Popraw błędy projektu i wywołaj jeszcze raz. / Correct the errors of the project and call again."}, ensure_ascii=False)]
        data = _api("POST", "/api/import_subscription_json", payload={"json_text": spec.model_dump_json(), "stop_at_stage": 3, "provider_label": label, "strict": True}, timeout=1800.0, tool_name="biotopo_build_form")
    else:
        data = _api("POST", "/api/ai/patch_spec", payload={"patch": patch, "stop_at_stage": 3, "provider_label": label}, timeout=1800.0, tool_name="biotopo_build_form")
        pre = validate_bionic_spec(BionicSpec.model_validate(data["spec"])) if isinstance(data.get("spec"), dict) else {}
    return _built(data, pre)


@mcp.tool(annotations=_ANN_MUTATE, structured_output=False)
def biotopo_force_sketch(
    name: str,
    surfaces: Optional[List[Dict[str, Any]] | Dict[str, Any] | str] = None,
    supports: Optional[List[Dict[str, Any]] | Dict[str, Any] | str] = None,
    loads: Optional[List[Dict[str, Any]] | Dict[str, Any] | str] = None,
    keep_out: Optional[List[Dict[str, Any]] | Dict[str, Any] | str] = None,
    material: str = "gl24h",
    units: str = "mm",
    more: Optional[Dict[str, Any] | str] = None,
) -> List[Any]:
    """Narzędzie pomocnicze: podgląd dróg sił. Pokazuje w kilkanaście sekund, którędy siły płyną od obciążeń do podpór (pręty i płaskie płyty). To podpowiedź, gdzie poprowadzić żebra i pnie, a nie projekt ani szkielet: formę projektujesz sam dla `biotopo_build_form`. A helper: preview of the force paths, a hint where ribs and stems should run; the form itself goes to `biotopo_build_form`.

    Podajesz tylko, co trzeba utrzymać i gdzie wolno się oprzeć; kształtu nie rysujesz. Z w górę, podłoga z = 0. Najprostsze wejście:
      surfaces=[{"name": "blat", "x": [-220, 220], "y": [-220, 220], "z": 500, "total_n": 600}]  (bez supports rzecz stoi na podłodze pod powierzchnią)
    surfaces: powierzchnie użytkowe, ich wierzch zostaje dokładnie tam: [{name, kind 'shelf'|'seat'|'table'|'roof'|'deck', x [od,do], y [od,do], z, kpa albo total_n, thickness, rise (wyniesienie dachu), rim (rant, który trzyma doniczkę lub narzędzie), rounding 0..1}].
    supports: [{name, box [[x0,x1],[y0,y1],[z0,z1]] (płaski) albo at+radius, kind 'fixed' (przykręcone, fundament)|'stands' (tylko stoi), on 'floor'|'wall_x-'|'wall_x+'|'wall_y-'|'wall_y+'|'ceiling',
      screws [{at [x,y,z], d}] = gniazdo, otwór i dojście śrubokręta}].
    loads: siły skupione [{name, at [x,y,z], force_n [x,y,z], either_way true = działa w obie strony}]. keep_out: miejsca wolne [{name, box}] albo [{name, at, radius, height, axis}] (`at` = środek, także wysokości; miejsce na rzecz stojącą na półce zaczyna się na wierzchu półki).
    more: wind_n, sideways (parcie z boku, domyślnie 0,1), space (gdzie forma może sięgać), target_safety_factor, min_thickness, printable true = druk 3D bez podpór (ramiona strome do stołu, płaski tył albo wierzch na stole), variants 1–4, principles ['tree','arch','bone','gesture','tendons'].
    Program sam sprawdza obciążenie na połowie i z każdego boku. Szkic nie zna powłok, łuków z płyty ani żeber: równowaga, zginanie ramy i wzór Eulera dla pojedynczych prętów; bez werdyktu o wytrzymałości.
    """
    task = {"name": name, "material": material, "units": units, **{k: v for k, v in (("surfaces", _as_list(surfaces, "surfaces")), ("supports", _as_list(supports, "supports")), ("loads", _as_list(loads, "loads")), ("keep_out", _as_list(keep_out, "keep_out"))) if v},
            **_as_dict(more, "more")}
    try:
        out = _api("POST", "/api/sketch", payload={"task": task}, timeout=300.0, tool_name="biotopo_force_sketch")
    except RuntimeError as exc:
        if "HTTP 422" not in str(exc):
            raise
        return [json.dumps({"error": str(exc).split("HTTP 422: ", 1)[-1], "next_step": "Popraw wskazane pole i wywołaj jeszcze raz. / Correct the named field and call again.",
                            "example": _api("GET", "/api/sketch/schema", timeout=15.0, tool_name="biotopo_force_sketch")["example"]}, ensure_ascii=False)]
    brief = _sketch_brief(out)
    brief["shown"] = out.get("shown")
    brief["edits_ready_to_use"] = _edit_examples(out, more)
    brief["next_step"] = ("Zobacz, którędy płyną siły i gdzie się zbierają. Potem zaprojektuj własną, pełną formę i oddaj ją do `biotopo_build_form(project=...)`. Nie przepisuj prętów szkicu jako projektu: szkic nie zna powłok, łuków ani żeber. Chcesz zobaczyć, jak siły popłyną po zmianie ramienia? `biotopo_edit_sketch`, przykłady w `edits_ready_to_use`. "
                          "/ See where the forces run and gather. Then design your own whole form along those paths and give it to `biotopo_build_form(project=...)`. Do not copy the bars of the sketch: it knows no shells, arches or ribs. To see how the forces run when a limb changes: `biotopo_edit_sketch`, examples in `edits_ready_to_use`.")
    return [Image(data=_api_bytes(out["picture_url"], tool_name="biotopo_force_sketch"), format="png"), json.dumps(brief, ensure_ascii=False)]


@mcp.tool(annotations=_ANN_MUTATE, structured_output=False)
def biotopo_use_sketch(sketch_id: str, variant: int = 1, how: str = "look", changes: Optional[Dict[str, Any] | str] = None, check: Optional[Dict[str, Any] | str] = None, wait_s: float = 45.0, ctx: Optional[Context] = None) -> List[Any]:
    """Narzędzie pomocnicze do podglądu dróg sił: obejrzyj szkic jeszcze raz albo policz go zgrubnie. Projekt do oddania idzie przez `biotopo_build_form`. A helper for the preview of the force paths; the design itself goes through `biotopo_build_form`.

    how 'look': obraz szkicu jeszcze raz.
    how 'check': bryła robocza ze szkicu i jej kontrola (naprężenia, ugięcia, zgrubne wyboczenie, przewrócenie), do porównania z Twoim projektem. `check` jak w `biotopo_check_body`.
    how 'grow': tylko gdy użytkownik chce właśnie formy ze szkicu: generator robi bryłę z samych prętów i płyt szkicu; `changes` to zmiany projektu. / Only when the user wants the sketch itself as the form.
    """
    if how == "look":
        out = _api("GET", f"/api/sketch/{quote(sketch_id, safe='')}", timeout=30.0, tool_name="biotopo_use_sketch")
        return [Image(data=_api_bytes(out["picture_url"], tool_name="biotopo_use_sketch"), format="png"), json.dumps(_sketch_brief(out), ensure_ascii=False)]
    if how == "check":
        res = _api("POST", f"/api/sketch/{quote(sketch_id, safe='')}/use", payload={"variant": int(variant), "how": "body", "check": {"background": not _as_dict(check, "check").get("estimate_only"), **_as_dict(check, "check")}}, timeout=1800.0, tool_name="biotopo_use_sketch")
        out = {"shown": res["shown"], "estimate": res.get("estimate"), "body": {k: res["body"][k] for k in ("size_mm", "volume_mm3", "closed", "pieces")}, "notices": res["notices"]}
        out["hand_over"] = {"pl": "To bryła podglądu dróg sił, z samych prętów i płyt (plik `shown.body`), a nie gotowy projekt. Do oddania zaprojektuj formę i zbuduj ją przez `biotopo_build_form`; liczby stąd służą do porównania.", "en": "This is a body of the preview, made of bars and plates only (file `shown.body`), not a finished design. Design the form and build it with `biotopo_build_form` to hand it over; these numbers are for comparison."}
        out["check_status"] = res["check_status"]
        if res["check_status"] == "running":
            out.update(_follow_check(wait_s, ctx, "biotopo_use_sketch", res.get("check_id")))
        elif res.get("final_check"):
            out["check"] = _short_check(res["final_check"])
        if out["check_status"] == "completed":
            out.setdefault("next_step", "Wytrzymuje z dużym zapasem? Odchudź. Nie wytrzymuje? Pogrub najsłabsze miejsce albo weź inny wariant. / Slim it down or strengthen the weakest spot.")
        return [json.dumps(out, ensure_ascii=False)]
    if how != "grow":
        raise ValueError("how: 'look', 'check' albo 'grow'.")
    res = _api("POST", f"/api/sketch/{quote(sketch_id, safe='')}/use", payload={"variant": int(variant), "how": "grow", "changes": _as_dict(changes, "changes")}, timeout=1200.0, tool_name="biotopo_use_sketch")
    state = _api("GET", "/api/state", timeout=30.0, tool_name="biotopo_use_sketch")
    text = {"grown": True, "status": res.get("status"), "state": _compact_state(state), "look": look_block("pl"), "look_en": look_block("en"),
            "next_step": "Obejrzyj obraz: nazwij 1–3 konkretne wady i popraw tylko je. Wada w układzie ramion: `biotopo_edit_sketch` na szkicu i jeszcze raz `biotopo_use_sketch`; w wykończeniu: `biotopo_patch_spec`, potem `biotopo_run_stage(3)`. Brakuje poręczy, oparcia, haczyka? Dodaj je w `biotopo_edit_sketch` (op: extra) albo jako krzywe do tej samej bryły (`upsert_strokes`: `spine` albo `ring`, w tych samych współrzędnych), "
                         "zamiast budować wszystko od nowa: wyrosną z formy z łagodnym przejściem. Na końcu `biotopo_final_check`. / Look, name 1–3 flaws, correct only those. A rail, a back or a hook is missing? Add it as strokes to this body (`upsert_strokes`) instead of rebuilding everything: it grows out of the form. Then check."}
    picture = [q for q in biotopo_render_preview(include_zones=False, annotate_engineering_grid=False) if isinstance(q, Image)]
    return [*picture, json.dumps(text, ensure_ascii=False)]


@mcp.tool(annotations=_ANN_MUTATE, structured_output=False)
def biotopo_edit_sketch(sketch_id: str, edits: List[Dict[str, Any]] | Dict[str, Any] | str, variant: int = 1) -> List[Any]:
    """Narzędzie pomocnicze: zmień podgląd dróg sił i zobacz, jak siły popłyną wtedy. Liczy się w kilka sekund. A helper: change the preview of the force paths and see how the forces run then.

    Numery ramion są na obrazie. `edits` to lista, wykonywana po kolei (jednostki zadania):
      {"op": "remove", "limbs": [5]}                                    usuń ramię
      {"op": "thickness", "limbs": [2, 3], "times": 1.3}                 pogrub (poniżej 1: odchudź, ale nie bardziej, niż pozwalają siły)
      {"op": "straight", "limbs": [4]}                                  wyprostuj
      {"op": "move", "limb": 4, "point": "middle", "by": [0, 0, -40]}     przesuń środek, początek ("from") albo koniec ("to"); zamiast by może być to: [x, y, z]
      {"op": "add", "points": [[0, 0, 300], [0, 120, 0]]}                nowe ramię, które niesie; końce łączą się z najbliższym ramieniem, płytą albo podporą
      {"op": "extra", "name": "poręcz", "points": [[...], [...]], "diameter": 40, "closed": false, "corners": false}
                                                                       poręcz, słupek, rant, haczyk, uchwyt: wyrasta z formy, ale szkic nie liczy na nim sił
    Podaj tylko to, co zmieniasz. Wynik to nowy szkic (nowe sketch_id, wariant 1, nowe numery ramion), poprawiasz dalej albo idziesz do `biotopo_use_sketch`.
    """
    try:
        out = _api("POST", f"/api/sketch/{quote(sketch_id, safe='')}/edit", payload={"variant": int(variant), "edits": _as_list(edits, "edits")}, timeout=300.0, tool_name="biotopo_edit_sketch")
    except RuntimeError as exc:
        if "HTTP 422" not in str(exc):
            raise
        return [json.dumps({"error": str(exc).split("HTTP 422: ", 1)[-1], "next_step": "Popraw wskazaną zmianę; szkic sprzed zmian dalej istnieje. / Correct the named change; the sketch before it still exists."}, ensure_ascii=False)]
    brief = _sketch_brief(out)
    brief["limb_list"] = [{k: v[k] for k in ("limb", "from", "to", "works", "diameter")} for v in out["variants"][0]["limbs"]]
    brief["shown"] = out.get("shown")
    brief["next_step"] = "Drogi sił policzone od nowa. Formę zaprojektuj wzdłuż nich sam i oddaj do `biotopo_build_form(project=...)`. / The force paths are solved again. Design the form along them yourself and give it to `biotopo_build_form(project=...)`."
    return [Image(data=_api_bytes(out["picture_url"], tool_name="biotopo_edit_sketch"), format="png"), json.dumps(brief, ensure_ascii=False)]


@mcp.tool(annotations=_ANN_READ)
def biotopo_get_spec_schema(part: Optional[str] = None) -> Dict[str, Any]:
    """Schemat projektu (BionicSpec) w skrócie: pola, wartości, materiały, drukarki i stan skrzynki zadań. Projekt według niego oddaj do `biotopo_build_form`.

    part: pełny opis jednej części, np. "strokes", "zones", "bionic", "loads", "optimizer", "FormworkSettings"; "guidelines" = polecenie projektowe (to samo oddaje `biotopo_get_design_knowledge`);
    "all" = wszystko naraz, ok. 100 tys. znaków, za dużo dla większości agentów. The project format in short; `part` gives the full schema of one piece.
    Generator robi też rzeczy użytkowe: płaską półkę (`plate` z `flat_top`), gniazda śrub (strefa `anchor` z `hole_radius`), płaski spód (`flat_base_cut`), wycięcia (`cutout`, `keep_out`) i druk (`design_scope: print_3d`).
    """
    wanted = str(part or "").strip()
    if wanted == "guidelines":
        return {"design_guidelines": SYSTEM_PROMPT}
    if wanted and wanted != "all":
        piece = short_schema.part(wanted)
        if piece is None:
            raise ValueError(f"Nie ma części „{wanted}”. Do wyboru: guidelines, all, {', '.join(short_schema.names())}. / There is no such part; choose one of these.")
        return {"part": wanted, "schema": piece}
    pending = None
    try:
        pending = _api("GET", "/api/ai/pending_task", timeout=10.0, tool_name="biotopo_get_spec_schema")
    except Exception:
        pending = None
    if wanted != "all":
        return {
            "start_here": _START,
            "how_to_read": "Pole: typ, zakres, wartość domyślna, opis. `part=\"strokes\"` daje pełny opis jednej części, `part=\"guidelines\"` polecenie projektowe. / Field: type, range, default, meaning; `part` gives one piece in full.",
            "schema": short_schema.short(),
            "materials": {k: f"{m.name}: E {m.E_mpa:g} MPa, R {m.yield_mpa:g} MPa, {m.density_kg_m3:g} kg/m3" for k, m in MATERIALS.items()},
            "printers": {k: " x ".join(f"{float(v):g}" for v in p["bed_mm"]) + " mm" for k, p in PRINTER_PROFILES.items() if p.get("bed_mm")},
            "presets": list(PRESETS),
            "design_knowledge_cards": {"tool": "biotopo_get_design_knowledge", "ids": [c["id"] for c in knowledge_index()]},
            "antigravity_pending_task": pending,
        }
    return {
        "start_here": _START,
        "design_guidelines": SYSTEM_PROMPT,
        "design_method": CORE["pl"],
        "design_knowledge_cards": {"tool": "biotopo_get_design_knowledge", "ids": [c["id"] for c in knowledge_index()]},
        "schema": BionicSpec.model_json_schema(),
        "materials": {
            k: {
                "name": m.name,
                "process": m.process,
                "E_mpa": m.E_mpa,
                "yield_mpa": m.yield_mpa,
                "density_kg_m3": m.density_kg_m3,
            }
            for k, m in MATERIALS.items()
        },
        "presets": {k: v.project_name for k, v in PRESETS.items()},
        "printer_presets": PRINTER_PROFILES,
        "zone_roles": ["anchor", "ground_contact", "load", "keep_out", "solid_body", "room_cavity", "opening"],
        "zone_shapes": ["cylinder", "sphere", "box", "dome", "ellipsoid", "polygon"],
        "stroke_kinds": ["spine", "plate", "ring", "cutout"],
        "construction_mode_options": [
            "solid_shell",
            "openwork_lattice",
            "skeletal_truss",
            "exoskeleton_ribs",
            "double_skin",
            "hyper_spatial",
            "graded_cellular",
            "geodesic_diagrid",
            "ribbed_monocoque",
            "tension_membrane",
            "auto_supreme",
            "hybrid_mix",
        ],
        "spatial_freedom_range": [0.0, 1.0],
        "bionic_flair_range": [0.0, 1.0],
        "material_purpose_range": [0.0, 1.0],
        "bio_pattern_options": [
            "solid",
            "plant_venation",
            "arboreal_canopy",
            "bamboo_nodes",
            "trabecular_bone",
            "voronoi_truss",
            "gyroid",
            "schwarz_p",
            "schwarz_d",
            "spinodoid",
            "auxetic",
            "honeycomb_diatom",
            "nautilus_spiral",
            "euplectella_glass",
            "bouligand_helicoid",
            "auto_supreme",
            "hybrid_mix",
        ],
        "optimizer_method_options": ["simp", "stress_constrained", "bone_remodeling", "sko_tree", "auto_supreme", "hybrid_mix", "force_form"],
        "primary_load_mode_options": ["auto", "custom"],
        "design_scope_options": ["conceptual", "print_3d"],
        "print_structure_mode_options": ["auto", "solid_slicer", "bionic_infill", "hollow_shell", "formwork_fill"],
        "internal_core_mode_options": list(INTERNAL_CORE_MODES),
        "design_scope_guide": {
            "conceptual": "Preludium technologii przyszłości (ZERO ograniczeń technologii produkcji): czysta fizyka MES i morfogeneza, struktury wewnętrzne (kość/TPMS/pusta powłoka/FGM) lub lity monolit na życzenie bez ograniczeń szalunku.",
            "print_3d": "Jedyny tryb realiów dzisiejszego wytwarzania (respektuje printer_profile, printer_bed_mm, nozzle_mm, zwisy oraz print_structure_mode).",
            "internal_core_mode": "Architektura wnętrza obiektu (dla trybu koncepcyjnego bez limitów produkcji oraz dla druku 3D przy bionic_infill): trabecular_bone, tpms_minimal, cellular_spinodoid, avian_pneumatic, hollow_shell, micro_truss, fgm_field, fractal_vascular, monolithic_solid.",
            "print_structure_mode": {
                "auto": "Dobór automatyczny z parametrów BionicSpec (formwork -> formwork_fill, hollow_wall_mm -> hollow_shell, itd.).",
                "solid_slicer": "Lity STL zewnętrzny przygotowany pod wypełnienie slicera.",
                "bionic_infill": "Ażur bioniczny w STL (opcjonalnie z zewnętrzną skórką przy enclosed_infill_shell=True).",
                "hollow_shell": "Pusta skorupa o zadanej grubości ścianki (z opcjonalnymi otworami drenażowymi).",
                "formwork_fill": "Drukowany szalunek/forma z otworem wlewowym i odpowietrznikami do zalewu kompozytem/pianką/betonem.",
            },
        },
        "mesh_quality_options": ["draft", "standard", "high", "ultra"],
        "antigravity_models": ANTIGRAVITY_MODELS,
        "effort_levels": EFFORT_LEVELS,
        "character_first_pipeline": (
            "Przepływ Character -> Two-Scale FEM -> 3D Mesh -> Print 3D: najpierw ustal `bionic.bio_pattern`, "
            "`bionic.construction_mode`, `bionic.spatial_freedom`, `optimizer.method`, `optimizer.target_safety_factor` i `loads.primary_load_mode`, "
            "a solver Hex8 MES użyje homogenizowanej sztywności i koncentracji naprężeń zanim wygeneruje gęstość i detal SDF."
        ),
        "antigravity_pending_task": pending,
    }


@mcp.tool(annotations=_ANN_READ)
def biotopo_get_state(include_full_spec: bool = True) -> Dict[str, Any]:
    """Pobiera aktualny stan projektu z działającego BioTop Studio (wymiary, etap, MES, komponenty spójne, druk 3D)."""
    data = _api("GET", "/api/state", timeout=30.0, tool_name="biotopo_get_state")
    return _compact_state(data, include_spec=include_full_spec)


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_get_pending_task(claim: bool = True) -> Dict[str, Any]:
    """Pobiera zadanie wysłane z UI BioTop Studio dla Antigravity (prompt, design_preferences, model, effort, max_iterations, ścieżki zdjęć/klatek)."""
    res = _api("GET", f"/api/ai/pending_task?claim={'true' if claim else 'false'}", timeout=15.0, tool_name="biotopo_get_pending_task")
    task = res.get("task")
    if not task or not res.get("has_pending", False):
        return {
            "has_pending": False,
            "last_task_id": task.get("task_id") if isinstance(task, dict) else None,
            "last_status": task.get("status") if isinstance(task, dict) else None,
            "message": "Brak oczekujących zadań w skrzynce Antigravity.",
        }
    task_type = str(task.get("task_type") or "design")
    critic_prov = str(task.get("critic_provider") or "antigravity_mcp")
    if task_type == "critic_review":
        hint = (
            "TRYB KRYTYKA (`task_type == 'critic_review'`): Pętla zewnętrznego Budowniczego (np. Claude) czeka na Twoją ocenę! "
            "1) Otwórz `task.current_render_path` oraz `task.reference_images` przez `read_file`. "
            "2) Przeanalizuj geometrię, proporcje, metryki z `task.critic_context` (SF, components, watertight, overhang). "
            "3) Wywołaj `biotopo_submit_critic_review(score_0_10=..., approved=..., defects=[...], strengths=[...], concrete_fix_instructions=[...], notes=...)`, "
            "aby natychmiast odblokować kolejną iterację Budowniczego."
        )
    elif critic_prov != "antigravity_mcp":
        hint = (
            f"TRYB MIESZANY (Budowniczy: Antigravity, Krytyk: {critic_prov}/{task.get('critic_model') or 'default'}): "
            "1) Respektuj `task.design_preferences` i obejrzyj `reference_images` przez `read_file`. "
            "2) Zbuduj/popraw model (`biotopo_apply_spec` / `biotopo_patch_spec` + `biotopo_run_stage(4)`). "
            f"3) Po każdej iteracji wywołaj `biotopo_critique_current_model(prompt=task.prompt, critic_provider='{critic_prov}', critic_model=task.critic_model)` "
            "i zastosuj zwrócone `concrete_fix_instructions`. "
            "4) Na końcu oznacz zadanie jako wykonane (`biotopo_complete_pending_task`)."
        )
    else:
        hint = (
            "1) Najpierw respektuj `task.design_preferences` (w tym `design_scope`, `print_structure_mode`, charakter `bio_pattern`, `construction_mode`, `spatial_freedom`, `optimizer_method`, `target_safety_factor`, kierunek obciążenia, wymiary) "
            "oraz obejrzyj `reference_images` przez read_file. "
            "2) W przypadku złożonej konstrukcji rozdziel pracę: podagent `pro` = Architekt + Krytyk Wizualny, `flash` = Budowniczy/Walidator. "
            "3) Zrealizuj co najmniej `max_iterations` cykli Wytwórz -> Render 4 rzutów (`biotopo_render_preview`) -> Oceń -> Popraw (`biotopo_patch_spec`/`biotopo_apply_spec`). "
            "4) Na końcu uruchom Etap 4 (`biotopo_run_stage(4)`) i oznacz zadanie jako wykonane (`biotopo_complete_pending_task`)."
        )
    return {
        "has_pending": res.get("has_pending", False),
        "task": task,
        "agent_workflow_hint": hint,
    }


@mcp.tool(annotations=_ANN_MUTATE_IDEM)
def biotopo_complete_pending_task(status: str = "completed", notes: str = "") -> Dict[str, Any]:
    """Oznacza oczekujące zadanie w skrzynce Antigravity jako ukończone (lub z uwagami)."""
    return _api(
        "POST",
        "/api/ai/complete_pending_task",
        payload={"status": status, "notes": notes},
        timeout=15.0,
        tool_name="biotopo_complete_pending_task",
    )


@mcp.tool(annotations=_ANN_MUTATE_IDEM)
def biotopo_submit_critic_review(
    score_0_10: float,
    approved: bool = False,
    defects: Optional[List[str]] = None,
    strengths: Optional[List[str]] = None,
    concrete_fix_instructions: Optional[List[str] | str] = None,
    notes: str = "",
    fixes: Optional[List[Dict[str, Any]]] = None,
    redraw: Optional[str] = None,
) -> Dict[str, Any]:
    """Zapisuje ustrukturyzowaną ocenę Krytyka Antigravity i odblokowuje oczekującą iterację Budowniczego (np. Claude).

    `fixes`: do 8 poprawek nazwanych części, które program wykona sam w sekundy, np. {"do":"slim","part":"kil","percent":30,"why":"…"}; `do`: slim, thicken, ends, move, remove, add, plate, opening, soften, undo.
    `redraw`: tylko gdy pomysł jest zły: jaką sylwetkę narysować od nowa."""
    if isinstance(concrete_fix_instructions, list):
        fixes_str = "\n".join(str(x).strip() for x in concrete_fix_instructions if str(x).strip())
    else:
        fixes_str = str(concrete_fix_instructions or "").strip()
    review = {
        "score_0_10": float(max(0.0, min(10.0, score_0_10))),
        "approved": bool(approved),
        "defects": list(defects or []),
        "strengths": list(strengths or []),
        "concrete_fix_instructions": fixes_str,
        **({"fixes": list(fixes)} if fixes is not None else {}),
        **({"redraw": redraw} if redraw else {}),
    }
    return _api(
        "POST",
        "/api/ai/complete_pending_task",
        payload={"status": "completed", "notes": notes, "critic_review": review},
        timeout=15.0,
        tool_name="biotopo_submit_critic_review",
    )


@mcp.tool(annotations=_ANN_LLM)
def biotopo_critique_current_model(
    prompt: str,
    critic_provider: str = "claude_cli",
    critic_model: Optional[str] = None,
    effort: str = "high",
    reference_ids: Optional[List[str]] = None,
    design_preferences: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Ocenia aktualny model w BioTop Studio za pomocą zewnętrznego Krytyka (np. claude_cli/opus, gemini_api, ollama_local)."""
    payload: Dict[str, Any] = {
        "prompt": prompt,
        "critic_provider": critic_provider,
        "critic_model": critic_model,
        "effort": effort,
        "reference_ids": list(reference_ids or []),
    }
    if design_preferences is not None:
        payload["design_preferences"] = design_preferences
    # server-side AI timeout is model/effort dependent (up to ~8-12 min for Opus/Fable high), see recommended_timeout_sec
    return _api("POST", "/api/ai/critique", payload=payload, timeout=780.0, tool_name="biotopo_critique_current_model")


@mcp.tool(annotations=_ANN_ANALYZE)
def biotopo_final_check(
    h_mm: Optional[float] = None,
    real_scale: Optional[bool] = None,
    self_weight: Optional[bool] = None,
    e_mode: Optional[str] = None,
    climate_loads: Optional[bool] = None,
    coating: Optional[Dict[str, Any]] = None,
    export_deformation_field: bool = False,
    orthotropic_print_axis: Optional[Any] = None,
    buckling_modes: int = 0,
    fatigue_cycles: Optional[Any] = None,
    buckling_target_factor: Optional[float] = None,
    fatigue_target_factor: Optional[float] = None,
    engine: Optional[str] = None,
    final_check_solver: Optional[str] = None,
    final_check_threads: Optional[Any] = None,
    precast_joints: Optional[Dict[str, Any]] = None,
    buckling: Optional[str] = None,
    modal: Optional[Any] = None,
    step_limit_s: Optional[float] = None,
    wait_s: float = 45.0,
    ctx: Optional[Context] = None,
) -> Dict[str, Any]:
    """Sprawdź gotową bryłę: MES na wokselach gotowej siatki (z wnętrzem), warunki brzegowe ze stref spec.

    Zwraca `final_check` (sf_p98 — ta sama miara co SF z optymalizacji, sf_max_excl — najsłabsze miejsce poza strefami
    podpór i sił, hotspot_mm, load_path_ok, loose_parts). Używaj przed oddaniem projektu: SF z optymalizacji bywa
    zawyżony na cienkich prętach i nie uwzględnia struktury wewnętrznej.
    buckling: 'concept' (zgrubnie, z przedziałem) | 'exact' (na siatce naprężeń, trwa dłużej) | 'off'. Najpierw gotowe są naprężenia; po `wait_s`
    narzędzie oddaje to, co jest, a resztę odda `biotopo_check_progress`. Stresses come first; the rest follows with `biotopo_check_progress`.
    """
    payload: Dict[str, Any] = {}
    if h_mm is not None:
        payload["h_mm"] = float(h_mm)
    if real_scale is not None:
        payload["real_scale"] = bool(real_scale)
    if self_weight is not None:
        payload["self_weight"] = bool(self_weight)
    if e_mode is not None:
        payload["e_mode"] = str(e_mode)
    if climate_loads is not None:
        payload["climate_loads"] = bool(climate_loads)
    if coating is not None:
        payload["coating"] = dict(coating)
    if export_deformation_field:
        payload["export_deformation_field"] = True
    if orthotropic_print_axis is not None:
        payload["orthotropic_print_axis"] = orthotropic_print_axis
    if buckling_modes is not None and int(buckling_modes) > 0:
        payload["buckling_modes"] = int(buckling_modes)
    if fatigue_cycles is not None:
        payload["fatigue_cycles"] = fatigue_cycles
    if buckling_target_factor is not None:
        payload["buckling_target_factor"] = float(buckling_target_factor)
    if fatigue_target_factor is not None:
        payload["fatigue_target_factor"] = float(fatigue_target_factor)
    if engine is not None:
        payload["engine"] = str(engine)
    if final_check_solver is not None:
        payload["final_check_solver"] = str(final_check_solver)
    if final_check_threads is not None:
        payload["final_check_threads"] = final_check_threads
    if precast_joints is not None:
        payload["precast_joints"] = dict(precast_joints)
    if buckling is not None:
        payload["buckling"] = str(buckling)
    if modal is not None:
        payload["modal"] = modal
    if step_limit_s is not None:
        payload["step_limit_s"] = float(step_limit_s)
    if coating is not None or export_deformation_field:                 # fields travel only with the answer itself
        return _api("POST", "/api/final_check", payload=payload, timeout=1800.0, tool_name="biotopo_final_check")
    started = _api("POST", "/api/final_check", payload={**payload, "background": True}, timeout=600.0, tool_name="biotopo_final_check")
    if started.get("status") != "started":
        return started
    res = _follow_check(wait_s, ctx, "biotopo_final_check", started.get("id"), whole=True)
    return {"status": {"completed": "ok", "failed": "error"}.get(res["check_status"], res["check_status"]), **{k: v for k, v in res.items() if k != "check"}, "final_check": res["check"], "estimate": started.get("estimate")}


@mcp.tool(annotations=_ANN_ANALYZE)
def biotopo_check_progress(check_id: Optional[int] = None, wait_s: float = 30.0, cancel: bool = False, ctx: Optional[Context] = None) -> Dict[str, Any]:
    """Postęp kontroli bryły: co program teraz liczy, ile to trwa i co już jest gotowe. Progress of the running check.

    Czeka najwyżej `wait_s`. Naprężenia i ugięcia pojawiają się w `check` pierwsze, wyboczenie i drgania później. cancel=true przerywa tę kontrolę; gotowe liczby zostają. check_id: numer z odpowiedzi, która ją zaczęła (bez niego: ostatnia).
    """
    if cancel:
        _api("POST", f"/api/check/cancel?id={int(check_id or 0)}", timeout=15.0, tool_name="biotopo_check_progress")
    res = _follow_check(wait_s, ctx, "biotopo_check_progress", check_id, whole=True)
    whole = res["check"]
    res["check"] = _short_check(whole)
    if res["check_status"] not in ("running", "waiting", "gone"):       # with the result come its notices, as in every other answer
        res["notices"] = collect_notices(whole)
    return res


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_strengthen(
    max_rounds: int = 5,
    keep: Optional[List[str]] = None,
    wait_s: float = 45.0,
    follow: bool = False,
    cancel: bool = False,
    ctx: Optional[Context] = None,
) -> Dict[str, Any]:
    """Program sam poprawia najsłabsze miejsca bryły w rundach: pogrubia je, odchudza części z dużym nadmiarem i liczy znowu. Rounds that strengthen the weakest places of the current body.

    Dla projektów z prętami i płytami. Zostaje najlepsza bryła, nigdy gorsza od początkowej; siły, układy obciążeń i wymagany zapas się nie zmieniają. Każda runda to budowa i pełna kontrola, więc całość trwa minuty.
    keep: części, których nie wolno ruszać (wymiary podane przez użytkownika wpisz tutaj). follow=true: tylko czekaj na trwające rundy. cancel=true: przerwij, zostaje najlepsza dotąd bryła.
    O wytrzymałości mówi tylko `verdict` w wierszu ostatniej zatrzymanej rundy; „incomplete” znaczy „Nierozstrzygnięte”.
    """
    if cancel:
        _api("POST", "/api/rounds/cancel", timeout=15.0, tool_name="biotopo_strengthen")
    elif not follow:
        _api("POST", "/api/rounds", payload={"max_rounds": int(max_rounds), "keep": list(keep or []), "background": True}, timeout=60.0, tool_name="biotopo_strengthen")
    end = time.monotonic() + max(0.0, min(1500.0, float(wait_s)))
    while True:
        c = _api("GET", f"/api/rounds/progress?wait_s={max(0.0, min(4.0, end - time.monotonic())):.1f}", timeout=40.0, tool_name="biotopo_strengthen")
        if ctx is not None:
            try:
                anyio.from_thread.run(ctx.report_progress, float(c.get("round") or 0), float(c.get("max_rounds") or max_rounds), f"{c.get('pl', '')} / {c.get('en', '')}")
            except Exception:                                        # a client that takes no progress still gets the result
                ctx = None
        if c["state"] != "running" or time.monotonic() >= end:
            break
    if c["state"] == "running":
        c["next_step"] = "Rundy trwają. Wywołaj `biotopo_strengthen(follow=true)` po resztę albo `cancel=true`. / Still running: call again with follow=true, or cancel=true."
    return c


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_check_body(
    file_path: str,
    setup: Dict[str, Any] | str,
    check: Optional[Dict[str, Any] | str] = None,
    parts_path: Optional[str] = None,
    wait_s: float = 45.0,
    compare: bool = True,
    ctx: Optional[Context] = None,
) -> Dict[str, Any]:
    """Narzędzie pomocnicze: sprawdza bryłę zrobioną poza programem (np. plik użytkownika) i pokazuje ją w oknie. Nowy projekt buduj generatorem: `biotopo_build_form`. A helper: checks a body made elsewhere, e.g. a file of the user; build a new design with `biotopo_build_form`.

    Obok dostajesz szkic z sił dla tych samych podpór i obciążeń oraz różnice (`force_sketch_beside`; compare=false wyłącza).

    file_path: STL, OBJ, GLB lub 3MF. Bryła musi być szczelna i jednym układem; program jej nie zmienia, naprawia tylko na polecenie (`repair`).
    setup (miejsca w jednostkach pliku, siły w N / places in file units, forces in N):
      units 'mm'|'cm'|'m'|'in' (wymagane), material (id z biotopo://materials, wymagane), scale, up_axis 'z'|'y', expected_size [x,y,z], repair ['union','fill_holes','fix_normals'],
      supports [{name, box [[x0,x1],[y0,y1],[z0,z1]] albo center+radius(+height+axis), fix 'xyz'|'z'|'yz'..., kind 'fixed'|'stands' (tylko stoi: program powie, czy się nie przewróci)}], loads [{..., force_n [x,y,z]}],
      surface_loads [{name, kpa albo total_n, x [od,do], y, z, permanent true = nawierzchnia, wyposażenie}], load_cases ['full','half_x-','side_y+', {...}],
      snow_kpa, wind_kpa, target_safety_factor, name, made_by, story {principle, load_path, strategy} (pokazywane na ekranie: skąd ta forma),
      elements [{at [x,y,z], name, move [x,y,z]}] do widoku rozstrzelonego.
    check: opcje kontroli, np. {"h_mm": 2, "modal": 3, "e_mode": "long"}; {"estimate_only": true} mówi tylko, ile to potrwa. parts_path: te same elementy jako osobne bryły, tylko do rozstrzelenia.
    Wyboczenie program liczy domyślnie zgrubnie, z przedziałem niepewności ({"buckling": "concept"}); {"buckling": "exact"} liczy je na siatce naprężeń i trwa dłużej, więc proś o nie dopiero przy wybranej formie.
    Naprężenia i ugięcia są gotowe pierwsze. Po `wait_s` sekundach narzędzie oddaje to, co jest (`check_status: running`), a resztę odda `biotopo_check_progress`.
    load_cases: 'full' wszędzie; 'half_x-'/'half_x+' tylko połowa; 'half_y-'/'side_y+' tylko bok; {"pattern": "point", "x":, "y":, "P": N w dół}.
    Zwraca werdykt, liczby, uwagi i miejsca w układzie Twojego pliku (`in_file`). `deflection.max_mm` to pełne przesunięcie; `max_displacement_mm` w `load_cases` to jego największa składowa. Zapas 99 znaczy „99 albo więcej”.
    Podpory trzymają bryłę. Przewrócenie program liczy tylko dla podpór `kind: "stands"`, przesunięcie podaje jako zapas tarcia (`tipping.slide_factor`). Tipping is checked only for supports that merely stand.
    """
    files = [("file", _file_bytes(file_path, "bryły"))] + ([("parts", _file_bytes(parts_path, "elementów"))] if parts_path else [])
    setup, options = _as_dict(setup, "setup"), _as_dict(check, "check")
    res = _api_form("/api/body/import", {"request": json.dumps(setup), "check": json.dumps({"background": not options.get("estimate_only"), **options})}, files, 1800.0, "biotopo_check_body")
    if "error" in res:
        if isinstance(res["error"], list):                # wrong fields: the schema helps; for any other reason it would only hide it
            try:
                res["setup_schema"] = _api("GET", "/api/body/schema", timeout=15.0, tool_name="biotopo_check_body")["schema"]
            except RuntimeError:
                pass
        return res
    body = {k: v for k, v in res["body"].items() if k != "notices"}
    out = {"status": res["status"], "check_status": res["check_status"], "body_source": res["body_source"], "body": body, "notices": res["notices"], "studio_url": STUDIO_URL}
    if res["check_status"] != "running":
        out.update({"estimate": res["estimate"]} if res["check_status"] == "estimated" else {"check": _short_check(res.get("final_check"))})
        return out
    out.update(_follow_check(wait_s, ctx, "biotopo_check_body", res.get("check_id")))
    try:
        out["notices"] = _api("GET", "/api/state", timeout=30.0, tool_name="biotopo_check_body").get("notices") or out["notices"]
    except RuntimeError:
        pass
    if out["check_status"] == "completed" and compare:
        try:
            beside = _api("POST", "/api/sketch/beside", payload={}, timeout=120.0, tool_name="biotopo_check_body")
        except RuntimeError as exc:
            beside = {"status": "not_possible", "pl": str(exc)}
        if beside["status"] != "is_a_sketch":
            out["force_sketch_beside"] = beside
        if beside["status"] == "ok":
            out["next_step"] = (f"Obok jest podgląd dróg sił dla tych samych obciążeń (`biotopo_use_sketch(\"{beside['sketch_id']}\", how=\"look\")`): porównaj, gdzie bryła idzie za siłami, a gdzie nie. "
                                "/ A preview of the force paths for the same loads is beside your body: compare where the body follows the forces and where it does not.")
    if (out.get("body_source") or {}).get("kind") == "agent":
        out["generator"] = {"pl": "Ta bryła nie powstała w generatorze, więc użytkownik nie może jej zmieniać. Jeśli to Twój projekt, zbuduj go przez `biotopo_build_form` i oddaj tamten plik.", "en": "This body was not made by the generator, so the user cannot change it. If it is your design, build it with `biotopo_build_form` and hand over that file."}
    return out


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_check_split(file_paths: List[str], setup: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Sprawdza podział na części zrobiony Twoim kodem tą samą kontrolą, co podziały BioTopu, i pokazuje go w oknie. Checks a split made by your own code.

    Program porównuje części z bryłą, która jest w nim otwarta (najpierw `biotopo_check_body` albo etap 3), i mierzy: szczelność, nachodzenie, prawdziwy luz, brakujący i dodany materiał, stół, składanie bez kolizji.
    file_paths: po jednym pliku STL/OBJ/GLB/3MF na część (albo jeden plik ze wszystkimi). Części leżą na swoich miejscach w modelu, w jego osiach.
    setup: units 'mm'|'cm'|'m'|'in', up_axis, clearance_mm (luz, z jakim robiłeś szwy), bed_mm [x,y,z], names, made_by,
      assembly [{part | parts, onto, direction [x,y,z] = kierunek ostatniego ruchu, twist {axis, axis_point_mm, angle_deg}, motion {kind: screw|arc, axis = oś wychodzenia, axis_point_mm, lead_mm|radius_mm, travel_mm} zamiast twist dla śruby i łuku}] w kolejności składania, każdy krok łączy dwa zespoły; bez tego program szuka kolejności sam (proste ruchy wzdłuż osi),
      seams [{parts: [a, b], joint, why}] do pokazania przy częściach.
    Niczego nie poprawia: `problems` to błędy, `remarks` to odchylenia, o których trzeba powiedzieć człowiekowi. Wytrzymałości szwów ta kontrola nie liczy. The check does not cover the strength of the seams.
    """
    files = [("files", _file_bytes(p, "części")) for p in file_paths]
    res = _api_form("/api/split/check", {"request": json.dumps(setup or {})}, files, 1800.0, "biotopo_check_split")
    if "error" in res:
        return res
    ver = res["verification"]
    return {"status": res["status"], "problems": res["problems"], "remarks": res["remarks"], "assembly": [{k: q.get(k) for k in ("step", "moving", "fixed", "direction", "twist", "motion", "text", "ok", "collision_mm3")} for q in res["assembly_plan"]],
            "gap_median_mm": ver["gap_median_mm"], "volume": ver["volume"], "pairs": ver["pairs"], "studio_url": STUDIO_URL,
            "parts": [{k: q.get(k) for k in ("index", "name", "extents_mm", "volume_cm3", "is_watertight", "fits_bed", "print_position")} for q in res["parts"]]}


@mcp.tool(annotations=_ANN_MUTATE, structured_output=False)
def biotopo_show_view(view: Dict[str, Any], capture: bool = True, wait_s: float = 20.0) -> List[Any]:
    """Ustawia widok w otwartym oknie BioTop i oddaje jego obraz. Sets the view in the open BioTop window and returns its picture.

    view: mode 'stress'|'active_mat'|'bone'|'xray'|'wireframe'; camera 'iso'|'front'|'side'|'top' albo direction [x,y,z] od bryły do widza; zoom;
    section 'x'|'y'|'z'|'off' + section_at 0..1; split true (kształt | naprężenia); scale_figure 'human'|'hand'|'off'; force_lines; exploded; zones.
    """
    res = _api("POST", "/api/view", payload={**view, "capture": bool(capture)}, timeout=30.0, tool_name="biotopo_show_view")
    if capture:
        end = time.monotonic() + max(1.0, min(90.0, wait_s))
        while (left := end - time.monotonic()) > 0:
            try:
                png = _api_bytes(f"/api/view/snapshot?id={res['view']['id']}", timeout=max(1.0, min(20.0, left)), tool_name="biotopo_show_view")
                return [Image(data=png, format="png"), json.dumps(res, ensure_ascii=False)]
            except RuntimeError as exc:
                if "HTTP 404" not in str(exc):             # 404 = not there yet; anything else is a real failure
                    raise
                time.sleep(1.0)
        res["picture"] = f"Brak obrazu: otwórz {STUDIO_URL} w przeglądarce. / No picture: open {STUDIO_URL} in a browser."
    return [json.dumps(res, ensure_ascii=False)]


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_concept_start(title: str | Dict[str, str], scope: str = "full", author: str = "") -> Dict[str, Any]:
    """Zaczyna procedurę projektową z bramkami, która kończy się kartą koncepcji. Starts the design procedure that ends with a concept card.

    title: tekst albo {"pl": ..., "en": ...}. scope: 'full' (obiekt, mebel, most: 6 kroków) albo 'simple' (uchwyt, wieszak: 3 kroki).
    Zwraca procedurę i pole `next`: co zrobić teraz i jaki dowód wysłać (`next.send` to schemat danych).
    """
    return _api("POST", "/api/concept/start", payload={"title": title, "scope": scope, "author": author}, timeout=30.0, tool_name="biotopo_concept_start")


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_concept_step(
    concept_id: str,
    step: str,
    data: Optional[Dict[str, Any]] = None,
    skip_reason: Optional[str | Dict[str, str]] = None,
    images: Optional[List[str]] = None,
    save_card_to: Optional[str] = None,
) -> Dict[str, Any]:
    """Przechodzi jedną bramkę procedury: forces → variants → choice → development → check → card. Passes one gate of the design procedure.

    data: dowód według `next.send`. Teksty podawaj jako {"pl": ..., "en": ...}, bo karta jest dwujęzyczna. images: ścieżki PNG/JPG/WebP; w danych wskazuj je nazwą pliku.
    skip_reason: jawne pominięcie kroku z powodem, który trafi na kartę. save_card_to: folder, w którym zapisać gotową kartę (HTML i JSON).
    Krok check bierze bryłę sprawdzoną ostatnio w programie (zobacz `checked` w odpowiedzi) i rysuje ją na karcie; tam są też klucze `biotop:...` do porównania.
    `passed: false` znaczy: przeczytaj `problems`, popraw i wyślij jeszcze raz.
    """
    names = [Path(str(i)).name for i in images or []]
    if len(names) > 12 or len(set(names)) < len(names):
        raise ValueError("Najwyżej 12 obrazów naraz i każdy o innej nazwie pliku: dane kroku wskazują je nazwą. / At most 12 pictures at a time, each with its own file name.")
    files = [("files", _file_bytes(i, "obrazu")) for i in images or []]
    form = {"step": step, "data": json.dumps(data or {}), "skip": "" if not skip_reason else (json.dumps(skip_reason) if isinstance(skip_reason, dict) else skip_reason)}
    res = _api_form(f"/api/concept/{quote(concept_id, safe='')}/step", form, files, 300.0, "biotopo_concept_step")
    if res.get("card"):
        res["card"]["open"] = f"{STUDIO_URL}{res['card']['url']}"
        if save_card_to and not _REMOTE:
            folder = Path(save_card_to).expanduser()
            folder.mkdir(parents=True, exist_ok=True)
            for fmt in ("html", "json"):
                out = folder / f"karta-koncepcji-{concept_id}.{fmt}"
                out.write_bytes(_api_bytes(f"{res['card']['url']}?format={fmt}", tool_name="biotopo_concept_step"))
                res["card"][f"saved_{fmt}"] = str(out)
    return res


@mcp.tool(annotations=_ANN_ANALYZE)
def biotopo_coating_audit(
    process: str = "electroplating",
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Uruchamia audyt powłokowy D10 (`electroplating`, `dip_coating`, `spray_skin`) na bieżącej siatce w BioTop Studio."""
    payload: Dict[str, Any] = {"process": str(process)}
    if params is not None:
        payload["params"] = dict(params)
    return _api("POST", "/api/coating/audit", payload=payload, timeout=300.0, tool_name="biotopo_coating_audit")


@mcp.tool(annotations=_ANN_READ)
def biotopo_list_references() -> Dict[str, Any]:
    """Zwraca listę wgranych zdjęć i wyekstrahowanych klatek wideo referencyjnych w BioTop Studio."""
    return _api("GET", "/api/ai/references", timeout=15.0, tool_name="biotopo_list_references")


@mcp.tool(annotations=_ANN_READ)
def biotopo_export_exchange_bundle(
    include_spec: bool = True,
    include_schema_summary: bool = False,
    render_preview: bool = False,
) -> Dict[str, Any]:
    """Eksportuje ustandaryzowany pakiet wymiany AI (`biotopo.ai_exchange.v1`) ze stanem, metrykami MES/DfAM, walidacją i referencjami."""
    qs = (
        f"include_spec={'true' if include_spec else 'false'}"
        f"&include_schema_summary={'true' if include_schema_summary else 'false'}"
        f"&render_preview={'true' if render_preview else 'false'}"
    )
    return _api("GET", f"/api/ai/exchange/bundle?{qs}", timeout=60.0, tool_name="biotopo_export_exchange_bundle")


@mcp.tool(annotations=_ANN_READ)
def biotopo_validate_spec(spec_json: Optional[Dict[str, Any] | str] = None) -> Dict[str, Any]:
    """Waliduje deterministycznie podany JSON BionicSpec (lub aktualny projekt w Studio, jeśli brak argumentu) przed uruchomieniem MES."""
    if spec_json is None:
        return _api("POST", "/api/ai/validate_spec", timeout=15.0, tool_name="biotopo_validate_spec")
    try:
        raw_obj = json.loads(spec_json) if isinstance(spec_json, str) else spec_json
    except json.JSONDecodeError as exc:
        msg = f"Niepoprawny JSON BionicSpec: {exc}"
        return {"is_valid": False, "errors": [msg], "warnings": [], "formatted": msg}
    try:
        return _api("POST", "/api/ai/validate_spec", payload={"spec": raw_obj}, timeout=15.0, tool_name="biotopo_validate_spec")
    except Exception:
        val = validate_bionic_spec(raw_obj)
        val["formatted"] = format_validation_feedback(val)
        return val


def _normalize_mcp_engine(engine: Optional[str]) -> Optional[str]:
    if engine is None:
        return None
    norm = str(engine).strip().lower()
    if norm not in ("classic", "v2"):
        raise ValueError("Nieznany silnik: dozwolone 'classic' albo 'v2'.")
    return norm


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_apply_spec(
    spec_json: Dict[str, Any] | str,
    stop_at_stage: int = 1,
    provider_label: str = "Antigravity MCP (Natywny Agent)",
    strict: bool = True,
    engine: Optional[str] = None,
) -> Dict[str, Any]:
    """Waliduje i wysyła pełny obiekt BionicSpec JSON do BioTop Studio, odświeżając podgląd 3D.

    Args:
        spec_json: Słownik lub tekst JSON zgodny ze schematem BionicSpec.
        stop_at_stage: 1 = szybki szkic koncepcyjny (zalecane najpierw dla kontroli wymiarów),
            2 = fizyka MES 3D, 3 = siatka HD + CAD, 4 = pełny rurociąg z analizą druku 3D.
        provider_label: Etykieta źródła wyświetlana w UI BioTop Studio.
        engine: Opcjonalne nadpisanie silnika obliczeniowego: `"classic"` lub `"v2"`.
    """
    try:
        raw_obj = json.loads(spec_json) if isinstance(spec_json, str) else spec_json
    except json.JSONDecodeError as exc:
        raise ValueError(f"Niepoprawny JSON BionicSpec: {exc}") from exc
    norm_eng = _normalize_mcp_engine(engine)
    if norm_eng is not None and isinstance(raw_obj, dict):
        raw_obj = dict(raw_obj)
        raw_obj["engine"] = norm_eng
    validated = BionicSpec.model_validate(raw_obj)
    pre_val = validate_bionic_spec(validated)
    stage = max(1, min(4, int(stop_at_stage)))
    data = _api(
        "POST",
        "/api/import_subscription_json",
        payload={
            "json_text": validated.model_dump_json(),
            "stop_at_stage": stage,
            "provider_label": provider_label,
            "strict": bool(strict),
        },
        tool_name="biotopo_apply_spec",
    )
    compact = _compact_state(data, include_spec=False)
    compact["preflight_validation"] = {
        "is_valid": pre_val.get("is_valid"),
        "errors": pre_val.get("errors"),
        "warnings": pre_val.get("warnings"),
        "notices": pre_val.get("notices"),
    }
    # the server gets the parsed spec, so only this side still knows the dropped field names
    compact["notices"] = collect_notices(pre_val, {"notices": compact["notices"]})
    return compact


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_patch_spec(
    patch_json: Dict[str, Any] | str,
    stop_at_stage: int = 1,
    provider_label: str = "Antigravity MCP (Korekta iteracyjna)",
    engine: Optional[str] = None,
) -> Dict[str, Any]:
    """Częściowa (chirurgiczna) aktualizacja aktywnego BionicSpec bez przepisywania całości.

    Obsługuje scalanie słowników oraz przyrostowe operacje na listach po nazwie (`name`):
    - `upsert_strokes`: lista krzywych `OrganicStroke` do dodania lub podmiany wg `name`,
    - `remove_strokes`: lista nazw krzywych do usunięcia,
    - `upsert_zones`: lista stref `FunctionalZone` do dodania lub podmiany wg `name`,
    - `remove_zones`: lista nazw stref do usunięcia.
    - `engine`: opcjonalne nadpisanie silnika obliczeniowego (`"classic"` lub `"v2"`).
    """
    try:
        patch_obj = json.loads(patch_json) if isinstance(patch_json, str) else patch_json
    except json.JSONDecodeError as exc:
        raise ValueError(f"Niepoprawny JSON patch_json: {exc}") from exc
    if not isinstance(patch_obj, dict):
        raise ValueError("patch_json musi być słownikiem / obiektem JSON.")
    norm_eng = _normalize_mcp_engine(engine)
    if norm_eng is not None:
        patch_obj = dict(patch_obj)
        patch_obj["engine"] = norm_eng
    stage = max(1, min(4, int(stop_at_stage)))
    data = _api(
        "POST",
        "/api/ai/patch_spec",
        payload={
            "patch": patch_obj,
            "stop_at_stage": stage,
            "provider_label": provider_label,
        },
        tool_name="biotopo_patch_spec",
    )
    compact = _compact_state(data, include_spec=False)
    if isinstance(data.get("spec"), dict):
        try:
            pre_val = validate_bionic_spec(BionicSpec.model_validate(data["spec"]))
            compact["preflight_validation"] = {
                "is_valid": pre_val.get("is_valid"),
                "errors": pre_val.get("errors"),
                "warnings": pre_val.get("warnings"),
            }
        except Exception:
            pass
    return compact


@mcp.tool(annotations=_ANN_MUTATE_IDEM, structured_output=False)
def biotopo_render_preview(
    include_zones: bool = True,
    annotate_engineering_grid: bool = True,
    lang: str = "pl",
) -> List[Any]:
    """Renderuje aktualny model 3D (lub szkic Etapu 1) w 4 rzutach: Iso 3D, Przód XZ, Bok YZ, Góra XY wraz z wymiarami i metrykami. `lang`: napisy na obrazie, "pl" albo "en".

    Zwraca bezpośrednio obraz PNG do oceny wzrokowej oraz dokładną ścieżkę pliku `preview_path` i statystyki.
    """
    res = _api(
        "POST",
        f"/api/preview_render?include_zones={'true' if include_zones else 'false'}"
        f"&annotate_engineering_grid={'true' if annotate_engineering_grid else 'false'}&lang={'en' if lang == 'en' else 'pl'}",
        timeout=60.0,
        tool_name="biotopo_render_preview",
    )
    res["look"] = look_block("pl")
    res["next_step"] = "Nazwij 1–3 konkretne wady tego obrazu i popraw tylko je, zachowując to, co dobre. / Name 1–3 concrete flaws of this picture and correct only those."
    preview_raw = res.get("preview_path")
    preview_path = Path(preview_raw) if preview_raw else None
    meta_json = json.dumps(res, ensure_ascii=False, indent=2)
    if preview_path and preview_path.is_file():
        return [Image(path=preview_path, format="png"), meta_json]
    preview_url = res.get("preview_url")
    if preview_url:
        full_url = preview_url if str(preview_url).startswith(("http://", "https://")) else f"{STUDIO_URL}{preview_url}"
        api_key = os.getenv("BIOTOPO_API_KEY", "").strip()
        headers = {"X-API-Key": api_key} if api_key else None
        try:
            with httpx.Client(timeout=30.0, headers=headers) as client:
                img_resp = client.get(full_url)
                img_resp.raise_for_status()
                return [Image(data=img_resp.content, format="png"), meta_json]
        except Exception as exc:
            res = {**res, "preview_download_error": str(exc)}
            meta_json = json.dumps(res, ensure_ascii=False, indent=2)
    return [meta_json]


@mcp.tool(annotations=_ANN_LLM)
def biotopo_run_iterative_job(
    prompt: str,
    provider: str = "claude_cli",
    model_name: Optional[str] = None,
    effort: str = "high",
    max_iterations: int = 3,
    force_full_iterations: bool = True,
    refine: bool = False,
    wait_for_completion: bool = True,
    wait: bool = True,
    critic_provider: Optional[str] = None,
    critic_model: Optional[str] = None,
    critic_effort: Optional[str] = None,
    architect_provider: Optional[str] = None,
    architect_model: Optional[str] = None,
    stop_at_stage: int = 4,
    design_preferences: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Uruchamia pętlę AI (Charakter -> Architekt -> Konstruktor -> Walidator -> MES -> Krytyk 4 rzutów) na wskazanym dostawcy w Studio."""
    job = _api(
        "POST",
        "/api/ai/start_job",
        payload={
            "prompt": prompt,
            "provider": provider,
            "model_name": model_name,
            "effort": effort,
            "max_iterations": max(1, min(8, int(max_iterations))),
            "force_full_iterations": bool(force_full_iterations),
            "refine": bool(refine),
            "stop_at_stage": max(1, min(4, int(stop_at_stage))),
            "critic_provider": critic_provider,
            "critic_model": critic_model,
            "critic_effort": critic_effort,
            "architect_provider": architect_provider,
            "architect_model": architect_model,
            "design_preferences": design_preferences,
        },
        timeout=30.0,
        tool_name="biotopo_run_iterative_job",
    )
    should_wait = bool(wait_for_completion and wait)
    if not should_wait or job.get("status") != "running":
        return job
    job_id = job["job_id"]
    deadline = time.time() + 900.0
    while time.time() < deadline:
        time.sleep(2.0)
        cur = _api("GET", f"/api/ai/job/{job_id}", timeout=15.0, tool_name="biotopo_run_iterative_job")
        if cur.get("status") != "running":
            return cur
    final_cur = _api("GET", f"/api/ai/job/{job_id}", timeout=15.0, tool_name="biotopo_run_iterative_job")
    if final_cur.get("status") == "running":
        final_cur["timed_out"] = True
        final_cur["timeout_message"] = (
            f"Przekroczono limit oczekiwania 900s dla zadania {job_id} — nadal działa w tle."
        )
    return final_cur


@mcp.tool(annotations=_ANN_READ)
def biotopo_get_job_status(job_id: str) -> Dict[str, Any]:
    """Pobiera aktualny status, postęp i historię iteracji zadania AI (`job_id`) uruchomionego w tle."""
    cleaned_id = str(job_id or "").strip()
    if not cleaned_id or "/" in cleaned_id or "\\" in cleaned_id or ".." in cleaned_id:
        raise ValueError("Niepoprawny identyfikator job_id.")
    return _api("GET", f"/api/ai/job/{cleaned_id}", timeout=15.0, tool_name="biotopo_get_job_status")


@mcp.tool(annotations=_ANN_MUTATE_IDEM)
def biotopo_load_preset(preset_id: str, stop_at_stage: int = 1) -> Dict[str, Any]:
    """Ładuje jeden z wbudowanych wzorców startowych i zatrzymuje na wybranym etapie (1..4)."""
    if preset_id not in PRESETS:
        raise ValueError(f"Nieznany preset '{preset_id}'. Dostępne: {list(PRESETS.keys())}")
    stage = max(1, min(4, int(stop_at_stage)))
    data = _api("POST", f"/api/preset/{preset_id}?stop_at_stage={stage}", tool_name="biotopo_load_preset")
    return _compact_state(data, include_spec=True)


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_scale_layout(
    target_size_mm: Optional[List[float]] = None,
    uniform_scale: Optional[float] = None,
    preserve_bolt_holes: bool = True,
) -> Dict[str, Any]:
    """Etap 1: Skaluje aktywny model (proporcjonalnie lub do wymiarów [X, Y, Z] mm) bez zmiany średnic śrub."""
    payload: Dict[str, Any] = {"preserve_bolt_holes": bool(preserve_bolt_holes)}
    if target_size_mm is not None:
        if len(target_size_mm) != 3:
            raise ValueError("target_size_mm musi mieć dokładnie 3 liczby: [X, Y, Z] w mm.")
        payload["target_size_mm"] = [float(v) for v in target_size_mm]
    if uniform_scale is not None:
        payload["uniform_scale"] = float(uniform_scale)
    data = _api("POST", "/api/stage/layout", payload=payload, timeout=30.0, tool_name="biotopo_scale_layout")
    return _compact_state(data, include_spec=False)


@mcp.tool(annotations=_ANN_MUTATE)
def biotopo_run_stage(
    stage: int,
    split_for_bed: bool = False,
    add_dowel_pins: bool = True,
    printer_profile: Optional[str] = None,
    split_style: str = "bio_wave_2d",
    seam_clearance_mm: Optional[float] = None,
    stress_guided: bool = True,
    split_trigger: str = "bed_overflow",
    target_modules: Optional[int] = None,
    grid_divisions: Optional[List[int]] = None,
    joinery_target: Optional[str] = None,
    wedge_angle_deg: Optional[float] = None,
    tendon_diameter_mm: float = 4.5,
    engine: Optional[str] = None,
    split_mode: Optional[str] = None,
    mix_styles: Optional[List[str]] = None,
    allow_substitute: bool = False,
    swell_seams: bool = False,
    seam_look: str = "visible",
    cut_places: Optional[List[Dict[str, Any]]] = None,
    bone_core: Optional[Union[bool, Dict[str, Any]]] = None,
    wait_s: float = 45.0,
    ctx: Optional[Context] = None,
) -> Dict[str, Any]:
    """Uruchamia wybrany etap rurociągu (1=Layout, 2=MES 3D, 3=Siatka HD + CAD, 4=DfAM/Podział pod stół).

    Podział liczy się w tle. Po `wait_s` dostajesz wynik albo `split_status: running` z numerem; wtedy pytaj `biotopo_split_progress(split_id)`, nie zaczynaj od nowa. To samo zlecenie wysłane drugi raz dołącza do trwającego.
    The split runs in the background: with `split_status: running` ask `biotopo_split_progress(split_id)` for the result, do not start again.

    Podział modelu większego niż stół (stage 4, `split_for_bed=True`): daj `split_mode="auto"`. Program tnie i łączy każdą gałąź osobno, przy każdym szwie mówi, dlaczego takie łączenie, i sprawdza składanie.
    "manual" = jedno łączenie (`split_style`) wszędzie, "mix" = kilka (`mix_styles`). Gdy łączenie nie pasuje, dostaniesz odmowę z propozycją; `allow_substitute=True` pozwala dać tam łączenie na klej dobrane przez program.
    Łączenia, które wyrastają z formy: `grown_bud` (pąk, wkręcany), `grown_liana` (dwa długie płatki), `grown_calyx` (Kielich: wciskany prosto do drugiego kliknięcia, bez kleju), `grown_smooth` (gładki kielich: to samo bez progu na skórze, tylko na życzenie), `grown_suture` (szew pancerza, z boku). Auto bierze je samo. Proste zamki (`tapered_dovetail`, `branch_bayonet`, `locking_suture`, `voussoir_wedge`) tylko na wyraźne życzenie.
    `seam_look="hidden"` chowa płatki pąka, liany i kielicha w gałęzi: na zewnątrz widać jedną spokojną linię, a zaczep jest słabszy. Tylko na życzenie. Gdzie gałąź jest za cienka albo łączenie idzie przez całą ściankę, szew zostaje widoczny z powodem w `visible_because`. Hides the petals inside, only when asked; where it cannot be done the seam stays visible and says why.
    Łączenie ustawia części i ułatwia składanie, a wiąże je klej: zalecaj sklejenie każdego łączenia na całej powierzchni; na sucho tylko do przymiarki i lekkich rzeczy. The joint lines the parts up, glue binds them: recommend glue over the whole face of every joint, dry assembly only for a trial fit and light things.
    WYJĄTEK, Kielich na klik: gdy `split_report.seams[].grown.clicks` jest true, powiedz człowiekowi: „Wciskaj do drugiego kliknięcia. Po pierwszym można jeszcze rozłączyć, po drugim trzyma na stałe.” Bez kleju, chyba że uwaga `joint_leans` albo `joint_down` wymienia to łączenie: wtedy może nie kliknąć i trzeba mieć klej. Prośba „podziel na części i połącz Kielichem” = `split_for_bed=True, split_mode="manual", split_style="grown_calyx", allow_substitute=True`. Pasuje w dowolnym pełnym przekroju od 9 mm (okrągły pręt od 14 mm, gładki o 4 mm więcej): gałąź, noga, belka, kilka gałęzi naraz. Cienkie blaty i płyty wychodzą zwykle na klej: nie obiecuj tam kliku. `grown.printed` false = policzone, jeszcze niewydrukowane: powiedz to i zaproponuj próbkę; `push_n` i `how_to_push` mówią, jak wciskać. Najpierw pokaż miejsca: `biotopo_propose_cuts`. Gdzie nie pasuje, `clicks` jest false, powód jest w `clicks_not_because`, a łączenie trzeba skleić. Nie obiecuj siły: nikt jej nie zmierzył. Klin nie lubi ściskania wzdłuż gałęzi, `press_limit_n` to zgrubny rachunek; nie polecaj go tam, gdzie ktoś staje.
    Do druku daj `plates/*.3mf` z paczki: części z Kielichem stoją tam łączeniem do góry, na odłamywanych podstawkach. Uwagę `joint_leans` (łączenie, które wyjdzie gorzej) przekaż wprost. For printing give `plates/*.3mf`: the joint stands upright there, on stands to snap off; pass the notice `joint_leans` on.
    EXCEPTION, the Calyx that clicks: when `grown.clicks` is true tell the person: “Push until the second click. After the first one it can still be taken apart, after the second one it holds for good.” No glue needed. Where it does not fit `clicks_not_because` says why and that joint needs glue. Promise no strength; do not use it where somebody stands on the branch (`press_limit_n` is a rough calculation).
    `cut_places` [{point_mm: [x,y,z], joint, clearance_mm, look, slide_direction}] tnie w poprzek wskazanych gałęzi zamiast całego modelu. Przy Kielichu zostaw puste: program sam szuka miejsc, w których zaskoczy. Zły punkt przesuwa na najbliższe dobre miejsce tej samej gałęzi (uwaga `place_moved`). Gdy się nie da, `clicks_if` i uwaga `clicks_need_shape` mówią, co zmienić w projekcie. Leave it empty for the Calyx: the program finds the places itself. `swell_seams=True` pogrubia gałęzie przy szwach i dodaje materiał.
    `seam_clearance_mm` podawaj tylko na życzenie: jeden luz dla wszystkich szwów. Bez niego bierze go kalibracja drukarki, a gdy jej nie ma: 0,10 mm w pąku, lianie, kielichu, koronie i szwie pancerza, 0,20 mm w fali i płaskim cięciu.
    0,10 mm pochodzi z jednej próby (PLA, szwy ok. 10 mm, pąk, liana, kielich i szew pancerza). Korony, fali i dużych szwów nie drukowano; przy innym materiale albo drukarce zaproponuj małą próbę. Nie obiecuj wytrzymałości ani tego, że trzymają bez kleju.
    Leave `seam_clearance_mm` out unless asked: the program picks 0.10 mm for joints that grow from the form (one PLA test print, seams about 10 mm) and 0.20 mm for waves and plain cuts. Do not promise strength or a hold without glue.
    `bone_core=True` daje częściom środek jak w kości: pusty tam, gdzie siły są małe, pełny przy łączeniach, śrubach i w cienkich szyjkach. Albo {strength: 0 (lżej)..1 (mocniej), cortical_shell_mm, trabecular_porosity, trabecular_scale_mm}. Tylko na życzenie; działa też bez podziału, gdy model mieści się na stole. Najlepiej po kontroli gotowej bryły, bo z niej bierze naprężenia.
    Powiedz wtedy użytkownikowi: drukować ze 100% wypełnienia i w ułożeniu z pliku. Podaj masę z `split_report.bone_core` i przeczytaj `notices`. Wytrzymałości nikt nie sprawdził próbą, więc jej nie obiecuj. Małe i cienkie części zostają pełne.
    `bone_core=True` gives the parts a middle like in a bone, only when asked. Print with 100% infill, lying as in the file; quote the mass, promise no strength: no such part has been broken in a test.
    Bez `split_mode` działa podział z 1.5: jeden styl na całą bryłę. Splitting a model larger than the bed: use `split_mode="auto"`.

    Args:
        engine: Opcjonalne przełączenie silnika obliczeniowego (`"classic"` lub `"v2"`) przed uruchomieniem etapu.
    """
    s = int(stage)
    if s not in (1, 2, 3, 4):
        raise ValueError("Parametr stage musi wynosić 1, 2, 3 lub 4.")
    norm_eng = _normalize_mcp_engine(engine)
    if norm_eng is not None:
        data = _api(
            "POST",
            "/api/ai/patch_spec",
            payload={
                "patch": {"engine": norm_eng},
                "stop_at_stage": s,
                "provider_label": "Antigravity MCP (engine switch)",
            },
            tool_name="biotopo_run_stage",
        )
        if s < 4:
            return _compact_state(data, include_spec=False)
    if s == 1:
        data = _api("POST", "/api/stage/layout", payload={}, tool_name="biotopo_run_stage")
    elif s == 2:
        data = _api("POST", "/api/stage/fem", tool_name="biotopo_run_stage")
    elif s == 3:
        data = _api("POST", "/api/stage/mesh", tool_name="biotopo_run_stage")
    elif s == 4:
        payload: Dict[str, Any] = {
            "split_for_bed": bool(split_for_bed),
            "add_dowel_pins": bool(add_dowel_pins),
            "split_style": split_style,
            **({} if seam_clearance_mm is None else {"seam_clearance_mm": float(seam_clearance_mm)}),
            "stress_guided": bool(stress_guided),
            "split_trigger": split_trigger,
            "tendon_diameter_mm": float(tendon_diameter_mm),
        }
        if split_mode is not None:
            payload.update(split_mode=split_mode, allow_substitute=bool(allow_substitute), **({"mix_styles": list(mix_styles)} if mix_styles else {}))
        if swell_seams:
            payload["swell_seams"] = True
        if seam_look != "visible":
            payload["seam_look"] = seam_look
        if cut_places:
            payload["cut_places"] = list(cut_places)
        if bone_core is not None and bone_core is not False:
            payload["bone_core"] = bone_core
        if printer_profile is not None:
            payload["printer_profile"] = printer_profile
        if target_modules is not None:
            payload["target_modules"] = int(target_modules)
        if grid_divisions is not None:
            payload["grid_divisions"] = [int(v) for v in grid_divisions]
        if joinery_target is not None:
            payload["joinery_target"] = joinery_target
        if wedge_angle_deg is not None:
            payload["wedge_angle_deg"] = float(wedge_angle_deg)
        data = _api("POST", "/api/stage/print_prep", payload={**payload, "background": True}, tool_name="biotopo_run_stage")
        if data.get("status") == "started":
            return _follow_split(wait_s, ctx, "biotopo_run_stage", int(data["id"]))
    else:
        raise ValueError("Parametr stage musi wynosić 1, 2, 3 lub 4.")
    return _compact_state(data, include_spec=False)


@mcp.tool(annotations=_ANN_ANALYZE, structured_output=False)
def biotopo_propose_cuts(printer_profile: Optional[str] = None, split_style: str = "grown_calyx") -> List[Any]:
    """Zanim podzielisz: gdzie program proponuje cięcia i dlaczego, z obrazem. Where the program would divide the body, with a picture, before anything is cut.

    Zwraca 1–3 układy (najmniej części, najładniej). Pokaż je człowiekowi albo wybierz pierwszy. Potem `biotopo_run_stage(4, split_for_bed=True, split_mode="manual", split_style=..., allow_substitute=True, cut_places=layouts[i].places)`.
    Miejsca możesz przesunąć, usunąć albo dodać: to lista punktów w mm. Show the layouts to the person or take the first; then divide with its `places` as `cut_places`.
    """
    payload = {"split_style": split_style, **({"printer_profile": printer_profile} if printer_profile else {})}
    out = _api("POST", "/api/split/proposals", payload=payload, timeout=600.0, tool_name="biotopo_propose_cuts")
    pictures = [Image(data=_api_bytes(q["picture_url"], tool_name="biotopo_propose_cuts"), format="png") for q in out["layouts"]]
    out["next_step"] = ("Bryła mieści się na stole w całości, nie trzeba jej dzielić. / The body fits the bed as it is." if out["fits"] else out["why"]["pl"] + " / " + out["why"]["en"] if not out["layouts"] else
                        "Obrazy są w kolejności układów. Podziel: `biotopo_run_stage(4, split_for_bed=True, split_mode=\"manual\", split_style=..., allow_substitute=True, cut_places=<places wybranego układu>)`. / Pictures come in the order of the layouts; divide with the `places` of the chosen one as `cut_places`.")
    return [*pictures, json.dumps(out, ensure_ascii=False)]


@mcp.tool(annotations=_ANN_ANALYZE)
def biotopo_split_progress(split_id: Optional[int] = None, wait_s: float = 45.0, cancel: bool = False, ctx: Optional[Context] = None) -> Dict[str, Any]:
    """Wynik albo postęp podziału na części zaczętego przez `biotopo_run_stage(4, split_for_bed=True)`. Result or progress of the running split.

    Czeka najwyżej `wait_s`. Gotowe: `split_status: completed` i części w `split_report`. Nadal liczy: co robi teraz; wywołaj jeszcze raz. split_id: numer z odpowiedzi, która go zaczęła (bez niego: ostatni). cancel=true przerywa, bryła zostaje.
    """
    if cancel:
        _api("POST", f"/api/split/cancel?id={int(split_id or 0)}", timeout=15.0, tool_name="biotopo_split_progress")
    return _follow_split(wait_s, ctx, "biotopo_split_progress", int(split_id or 0))


@mcp.tool(annotations=_ANN_EXPORT)
def biotopo_export_cad(
    target: str = "freecad",
    launch_gui: bool = False,
    step_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Eksportuje aktualny model do FreeCAD (.FCStd/.STEP), pełnej bryły STEP (`step_body`) lub Blendera (.blend) i opcjonalnie otwiera GUI."""
    t = target.strip().lower()
    if t == "freecad":
        return _api("POST", f"/api/open_freecad?launch_gui={'true' if launch_gui else 'false'}", tool_name="biotopo_export_cad")
    if t == "blender":
        return _api("POST", f"/api/open_blender?launch_gui={'true' if launch_gui else 'false'}", tool_name="biotopo_export_cad")
    if t == "step_body":
        url_path = "/api/download/step_body"
        raw_bytes = _api_bytes(url_path, timeout=240.0, tool_name="biotopo_export_cad")
        res: Dict[str, Any] = {
            "status": "ok",
            "url": f"{STUDIO_URL}{url_path}",
            "bytes": len(raw_bytes),
            "message": f"Wygenerowano plik STEP bryły (faceted, {len(raw_bytes)} B) pod {url_path}.",
        }
        if str(step_mode or "").strip().lower() == "smooth_nurbs":
            res["warning"] = "smooth_nurbs removed in 1.4.1"
        return res
    raise ValueError("Parametr target musi być 'freecad', 'blender' lub 'step_body'.")


@mcp.tool(annotations=_ANN_READ)
def biotopo_bench_list_tasks(category: Optional[str] = None) -> Dict[str, Any]:
    """Pobiera listę zadań benchmarkowych BioTop-Bench (D13), opcjonalnie przefiltrowaną po kategorii."""
    path = "/api/bench/tasks"
    if category is not None and str(category).strip():
        path = f"{path}?category={quote(str(category).strip())}"
    return _api("GET", path, timeout=15.0, tool_name="biotopo_bench_list_tasks")


@mcp.tool(annotations=_ANN_READ)
def biotopo_bench_get_task(task_id: str) -> Dict[str, Any]:
    """Pobiera definicję i kryteria oceny pojedynczego zadania BioTop-Bench (D13) o podanym `task_id`."""
    cleaned_id = str(task_id or "").strip()
    if not cleaned_id or "/" in cleaned_id or "\\" in cleaned_id or ".." in cleaned_id:
        raise ValueError("Niepoprawny identyfikator task_id.")
    return _api("GET", f"/api/bench/tasks/{quote(cleaned_id)}", timeout=15.0, tool_name="biotopo_bench_get_task")


@mcp.tool(annotations=_ANN_ANALYZE)
def biotopo_bench_evaluate(
    task_id: str,
    spec: Dict[str, Any],
    mesh_quality: str = "draft",
    run_final_body: bool = True,
) -> Dict[str, Any]:
    """Ocenia specyfikację BionicSpec dla zadania BioTop-Bench (D13) i zwraca wynik punktowy oraz bramki fizyczne."""
    cleaned_id = str(task_id or "").strip()
    if not cleaned_id or "/" in cleaned_id or "\\" in cleaned_id or ".." in cleaned_id:
        raise ValueError("Niepoprawny identyfikator task_id.")
    payload: Dict[str, Any] = {
        "task_id": cleaned_id,
        "spec": spec,
        "mesh_quality": str(mesh_quality or "draft"),
        "run_final_body": bool(run_final_body),
    }
    return _api("POST", "/api/bench/evaluate", payload=payload, timeout=180.0, tool_name="biotopo_bench_evaluate")


# ---------------------------------------------------------------------------
# MCP 2.0 Resources
# ---------------------------------------------------------------------------


@mcp.resource(
    "biotopo://state",
    name="biotopo_state",
    title="Aktualny stan BioTop Studio",
    description="Kompaktowy stan projektu: wymiary, etap, MES, komponenty spójne, druk 3D i split_report.",
    mime_type="application/json",
)
def resource_state() -> str:
    data = _api("GET", "/api/state", timeout=20.0, tool_name="resource:biotopo://state")
    return json.dumps(_compact_state(data, include_spec=False), ensure_ascii=False, indent=2)


@mcp.resource(
    "biotopo://metrics",
    name="biotopo_metrics",
    title="Metryki fizyczne i DfAM",
    description="Skoncentrowane metryki weryfikacji RLVR: SF, final_check, masa, szczelność, grubość ścianki, kanały Murraya.",
    mime_type="application/json",
)
def resource_metrics() -> str:
    data = _api("GET", "/api/state", timeout=20.0, tool_name="resource:biotopo://metrics")
    sm = data.get("solver_meta") or {}
    pr = data.get("print_report") or {}
    fc = data.get("final_check") or sm.get("final_check")
    payload = {
        "state_version": data.get("state_version"),
        "active_stage": data.get("active_stage"),
        "strength_checked": sm.get("strength_checked"),
        "safety_factor": sm.get("safety_factor"),
        "safety_factor_coarse": sm.get("safety_factor_coarse"),
        "target_safety_factor": sm.get("target_safety_factor"),
        "sf_source": sm.get("sf_source"),
        "verdict": sm.get("verdict"),
        "notices": data.get("notices") or [],
        "max_von_mises_mpa": sm.get("max_von_mises_mpa"),
        "max_displacement_mm": sm.get("max_displacement_mm"),
        "first_eigenfreq_hz": sm.get("first_eigenfreq_hz"),
        "buckling_load_factor": sm.get("buckling_load_factor"),
        "connected_components": sm.get("connected_components"),
        "faces": sm.get("faces"),
        "sdf_accel_backend": sm.get("sdf_accel_backend"),
        "is_watertight": pr.get("is_watertight"),
        "selected_mass_g": pr.get("selected_mass_g"),
        "measured_min_wall_mm": pr.get("measured_min_wall_mm"),
        "wall_thickness_ok": pr.get("wall_thickness_ok"),
        "supports_needed": pr.get("supports_needed"),
        "best_orientation_overhang_pct": pr.get("best_orientation_overhang_pct"),
        "final_check": fc,
        "formwork_report": data.get("formwork_report") or sm.get("formwork_report"),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.resource(
    "biotopo://spec",
    name="biotopo_spec",
    title="Aktywny BionicSpec JSON",
    description="Pełna aktualna specyfikacja BionicSpec aktywnego projektu w BioTop Studio.",
    mime_type="application/json",
)
def resource_spec() -> str:
    data = _api("GET", "/api/state", timeout=20.0, tool_name="resource:biotopo://spec")
    return json.dumps(data.get("spec") or {}, ensure_ascii=False, indent=2)


@mcp.resource(
    "biotopo://materials",
    name="biotopo_materials",
    title="Katalog materiałów fizycznych",
    description="Lista materiałów inżynierskich i druku 3D dostępnych w BIOTOP (E, granica plastyczności, gęstość).",
    mime_type="application/json",
)
def resource_materials() -> str:
    payload = {
        k: {
            "name": m.name,
            "process": m.process,
            "E_mpa": m.E_mpa,
            "yield_mpa": m.yield_mpa,
            "density_kg_m3": m.density_kg_m3,
        }
        for k, m in MATERIALS.items()
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.resource(
    "biotopo://design-knowledge",
    name="biotopo_design_knowledge",
    title="Design knowledge (EN) / Wiedza projektowa",
    description="Full design method and all cards in English; per task and in Polish: tool biotopo_get_design_knowledge.",
    mime_type="text/markdown",
)
def resource_design_knowledge() -> str:
    return knowledge_full("en")


@mcp.resource(
    "biotopo://presets",
    name="biotopo_presets",
    title="Katalog wzorców startowych",
    description="Wbudowane presety bioniczne gotowe do załadowania przez biotopo_load_preset.",
    mime_type="application/json",
)
def resource_presets() -> str:
    payload = {k: v.project_name for k, v in PRESETS.items()}
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.resource(
    "biotopo://stl",
    name="biotopo_stl",
    title="Aktualna siatka STL",
    description="Binarna siatka 3D ostatniego wygenerowanego modelu (latest_bionic.stl).",
    mime_type="model/stl",
)
def resource_stl() -> bytes:
    data = _api("GET", "/api/state", timeout=20.0, tool_name="resource:biotopo://stl")
    stl_url = data.get("stl_url")
    if stl_url:
        return _api_bytes(str(stl_url), timeout=60.0, tool_name="resource:biotopo://stl")
    stl_raw = (data.get("solver_meta") or {}).get("stl_path")
    if stl_raw and Path(stl_raw).is_file():
        return Path(stl_raw).read_bytes()
    raise RuntimeError("Brak wygenerowanej siatki STL — uruchom najpierw biotopo_run_stage(3).")


# ---------------------------------------------------------------------------
# MCP 2.0 Prompts
# ---------------------------------------------------------------------------


@mcp.prompt(
    name="zero_bias_architect",
    title="Zero-Bias Organic Architect",
    description="Szablon projektowania bionicznego z pierwszych zasad fizyki (Generate -> 4-View -> Vision Critic -> Refine).",
)
def prompt_zero_bias_architect(
    goal: str,
    scope: str = "conceptual",
    dimensions_mm: str = "180x120x100",
) -> str:
    return (
        f"Zaprojektuj bioniczny obiekt w BioTop Studio dla celu: **{goal}**.\n"
        f"- Tryb `bionic.design_scope`: `{scope}` (`conceptual` = czysta fizyka bez limitów produkcji; `print_3d` = audyt DfAM).\n"
        f"- Orientacyjne wymiary gabarytowe: `{dimensions_mm}` mm (układ ze środkiem w `(0,0,0)`).\n"
        "Przepływ obowiązkowy:\n"
        "1. Odczytaj zasób `biotopo://materials` oraz wywołaj `biotopo_get_spec_schema` i `biotopo_get_design_knowledge(task=cel)`: najpierw droga sił, potem kształt.\n"
        "2. Zwaliduj JSON przez `biotopo_validate_spec` i wgraj szkic `biotopo_apply_spec(stop_at_stage=1)`.\n"
        "3. Obejrzyj `biotopo_render_preview`, popraw proporcje przez `biotopo_patch_spec`.\n"
        "4. Uruchom kolejno `biotopo_run_stage(2)`, `biotopo_run_stage(3)`, `biotopo_run_stage(4)`.\n"
        "5. Sprawdź `biotopo_final_check()` i upewnij się, że `connected_components == 1`, `is_watertight == true`, a `sf_p98 >= target`.\n"
        "6. Wywołaj `biotopo_open_3d_viewer()` aby otworzyć interaktywny podgląd 3D z CT Scan i liniami Wolffa."
    )


@mcp.prompt(
    name="dfam_critic",
    title="DfAM & Structural Critic",
    description="Audyt gotowego modelu pod kątem druku 3D, `final_check`, grubości ścianek, zwisów i złączy.",
)
def prompt_dfam_critic(
    target_printer: str = "bambu_p1s",
    min_sf: float = 1.8,
) -> str:
    return (
        f"Przeprowadź rygorystyczny audyt DfAM i wytrzymałościowy bieżącego modelu pod drukarkę `{target_printer}` (min SF = `{min_sf}`).\n"
        "1. Odczytaj `biotopo://metrics` oraz uruchom `biotopo_final_check()`.\n"
        "2. Wyrenderuj 4 rzuty przez `biotopo_render_preview(include_zones=True)` i sprawdź hotspoty naprężeń.\n"
        "3. Oceń: `is_watertight`, `connected_components`, `measured_min_wall_mm`, `best_orientation_overhang_pct`, `supports_needed`.\n"
        "4. Jeśli model przekracza stół roboczy, podziel go: `biotopo_run_stage(4, split_for_bed=True, split_mode='auto')`.\n"
        "5. Zwróć listę konkretnych zaleceń `concrete_fix_instructions` do poprawy w `biotopo_patch_spec`."
    )


@mcp.prompt(
    name="keystone_bridge",
    title="Keystone Voussoir Arch Bridge",
    description="Szybki start dla 7-elementowego mostu łukowego ze zwornikiem Keystone.",
)
def prompt_keystone_bridge(
    span_mm: float = 360.0,
    load_n: float = 500.0,
) -> str:
    return (
        f"Stwórz modułowy bioniczny most łukowy o rozpiętości `{span_mm}` mm przenoszący obciążenie `{load_n}` N "
        "w trybie `print_3d` z podziałem samoklinującym `voussoir_wedge` (ze zwornikiem *Keystone*; kliny domyka docisk, przed drukiem docelowym zrób próbę).\n"
        "1. Przygotuj specyfikację z dwiema strefami `ground_contact` na końcach i strefą `load` w szczycie łuku.\n"
        "2. Ustaw `material: 'petg'` lub `'pla_plus'`, `optimizer.target_safety_factor: 2.2`, `bionic.design_scope: 'print_3d'`.\n"
        "3. Zbuduj model do Etapu 3, następnie uruchom `biotopo_run_stage(4, split_for_bed=True, split_style='voussoir_wedge', target_modules=7)`.\n"
        "4. Obejrzyj wynik w `biotopo_render_preview` i `biotopo_open_3d_viewer()`."
    )


VIEWER_APP_URI = "ui://biotopo/viewer.html"
VIEWER_HTML_PATH = Path(__file__).resolve().parent / "mcp_apps" / "viewer.html"
_VIEWER_MAX_STL_BYTES = 2_500_000

_VIEWER_TOOL_META: Dict[str, Any] = {
    "ui": {"resourceUri": VIEWER_APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "BIOTOP 3D", "hideFloatingComposer": True},
            {"type": "global", "title": "BIOTOP 3D Viewer"},
        ]
    },
}
_APP_ONLY_META: Dict[str, Any] = {"ui": {"visibility": ["app"]}}


def _viewer_payload_from_state(
    data: Dict[str, Any],
    *,
    view_mode: str = "solid",
    ct_axis: str = "z",
    ct_slice: float = 1.0,
    show_wolff: bool = True,
) -> Dict[str, Any]:
    spec = data.get("spec") or {}
    compact = _compact_state(data, include_spec=False)
    zones = [
        {
            "name": z.get("name"),
            "role": z.get("role"),
            "center_mm": z.get("center_mm"),
        }
        for z in (spec.get("zones") or [])[:24]
        if isinstance(z, dict)
    ]
    strokes = [
        {
            "name": s.get("name"),
            "kind": s.get("kind"),
            "points_mm": s.get("points_mm"),
        }
        for s in (spec.get("strokes") or [])[:16]
        if isinstance(s, dict)
    ]
    return {
        "project_name": compact.get("project_name") or "BIOTOP 3D Viewer",
        "state_version": compact.get("state_version"),
        "active_stage": compact.get("active_stage"),
        "view_mode": view_mode if view_mode in ("solid", "xray", "wire") else "solid",
        "ct_axis": ct_axis.lower() if ct_axis.lower() in ("x", "y", "z") else "z",
        "ct_slice": float(max(0.05, min(1.0, ct_slice))),
        "show_wolff": bool(show_wolff),
        "solver_meta": compact.get("solver_meta") or {},
        "print_report": compact.get("print_report") or {},
        "zones": zones,
        "strokes": strokes,
    }


@mcp.resource(
    VIEWER_APP_URI,
    name="biotopo_3d_viewer_app",
    title="BIOTOP 3D Viewer (MCP App)",
    description="Interaktywny widżet 3D WebGL (CT Scan, RTG Fresnela, linie Wolffa i strefy) w czacie MCP.",
    mime_type="text/html;profile=mcp-app",
    meta={
        "ui": {"prefersBorder": False},
        "com.google.antigravity/ui": {"scrollable": False},
    },
)
def resource_viewer_app() -> str:
    override = os.getenv("BIOTOPO_MCP_APP_HTML", "").strip()
    html_path = Path(override) if override else VIEWER_HTML_PATH
    if not html_path.is_file():
        raise FileNotFoundError(f"Brak pliku MCP App HTML: {html_path}")
    return html_path.read_text(encoding="utf-8")


@mcp.tool(
    title="BIOTOP 3D Viewer",
    annotations=_ANN_READ,
    meta=_VIEWER_TOOL_META,
)
def biotopo_open_3d_viewer(
    view_mode: str = "solid",
    ct_axis: str = "z",
    ct_slice: float = 1.0,
    show_wolff: bool = True,
) -> Dict[str, Any]:
    """Otwiera interaktywny podgląd 3D MCP App (CT Scan, RTG Fresnela, linie Wolffa i metryki MES) w czacie lub panelu bocznym."""
    try:
        data = _api("GET", "/api/state", timeout=15.0, tool_name="biotopo_open_3d_viewer")
        return _viewer_payload_from_state(
            data,
            view_mode=view_mode,
            ct_axis=ct_axis,
            ct_slice=ct_slice,
            show_wolff=show_wolff,
        )
    except Exception as exc:
        return {
            "project_name": "BIOTOP 3D Viewer",
            "view_mode": view_mode if view_mode in ("solid", "xray", "wire") else "solid",
            "ct_axis": ct_axis.lower() if ct_axis.lower() in ("x", "y", "z") else "z",
            "ct_slice": float(max(0.05, min(1.0, ct_slice))),
            "show_wolff": bool(show_wolff),
            "offline": True,
            "message": str(exc),
        }


@mcp.tool(
    title="Viewer: Fetch Live STL Mesh",
    annotations=_ANN_READ,
    meta=_APP_ONLY_META,
)
def biotopo_viewer_get_mesh() -> Dict[str, Any]:
    """Narzędzie wewnętrzne (tylko dla MCP App): pobiera aktywną siatkę STL (base64) i metryki bez obciążania kontekstu modelu."""
    data = _api("GET", "/api/state", timeout=20.0, tool_name="biotopo_viewer_get_mesh")
    payload = _viewer_payload_from_state(data)
    raw_bytes: Optional[bytes] = None
    stl_url = data.get("stl_url")
    if stl_url:
        try:
            raw_bytes = _api_bytes(str(stl_url), timeout=30.0, tool_name="biotopo_viewer_get_mesh")
        except Exception:
            raw_bytes = None
    if raw_bytes is None:
        stl_raw = (data.get("solver_meta") or {}).get("stl_path")
        if stl_raw and Path(stl_raw).is_file():
            raw_bytes = Path(stl_raw).read_bytes()
    if raw_bytes:
        if len(raw_bytes) <= _VIEWER_MAX_STL_BYTES:
            payload["stl_base64"] = base64.b64encode(raw_bytes).decode("ascii")
            payload["stl_bytes"] = len(raw_bytes)
            payload["is_truncated"] = False
        else:
            payload["stl_base64"] = None
            payload["stl_bytes"] = len(raw_bytes)
            payload["is_truncated"] = True
            payload["message"] = (
                f"Siatka STL ({len(raw_bytes) / 1_048_576:.1f} MB) przekracza limit podglądu inline "
                f"({_VIEWER_MAX_STL_BYTES / 1_048_576:.1f} MB)."
            )
    else:
        payload["stl_base64"] = None
        payload["message"] = "Brak wygenerowanej siatki STL — uruchom biotopo_run_stage(3)."
    return payload


# ---------------------------------------------------------------------------
# Streamable HTTP / Bearer Auth helpers
# ---------------------------------------------------------------------------


@mcp.custom_route("/health", methods=["GET"])
async def _health_route(request: Any) -> Any:
    from starlette.responses import JSONResponse

    return JSONResponse(
        {
            "status": "ok",
            "server": "biotopo-studio",
            "protocol": "mcp-2.0",
            "studio_url": STUDIO_URL,
            "auth_required": bool(os.getenv("BIOTOPO_MCP_TOKEN", "").strip()),
        }
    )


class _BearerAuthMiddleware:
    """Bearer token guard for both ways over the network: Streamable HTTP and SSE."""

    def __init__(self, app: Any, token: str, exempt_paths: tuple[str, ...] = ("/health",)) -> None:
        self.app = app
        self.token = token
        self.exempt_paths = exempt_paths

    async def __call__(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http":
            path = str(scope.get("path") or "")
            if path not in self.exempt_paths:
                headers = dict(scope.get("headers") or [])
                raw_auth = headers.get(b"authorization", b"").decode("latin1").strip()
                provided = raw_auth[7:].strip() if raw_auth.lower().startswith("bearer ") else ""
                if not provided or not hmac.compare_digest(provided, self.token):
                    body = json.dumps({"error": "unauthorized", "message": "Missing or invalid Bearer token."}).encode("utf-8")
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 401,
                            "headers": [
                                (b"content-type", b"application/json"),
                                (b"www-authenticate", b'Bearer realm="biotopo-mcp"'),
                            ],
                        }
                    )
                    await send({"type": "http.response.body", "body": body})
                    return
        await self.app(scope, receive, send)


def build_http_app(
    *,
    streamable_http_path: str = "/mcp",
    stateless_http: bool = False,
    host: str = "127.0.0.1",
    bearer_token: Optional[str] = None,
) -> Any:
    """Build the Starlette ASGI app for Streamable HTTP MCP (/mcp) with optional Bearer auth."""
    app = mcp.streamable_http_app(
        streamable_http_path=streamable_http_path,
        stateless_http=stateless_http,
        host=host,
    )
    return _guarded(app, bearer_token)


def build_sse_app(*, host: str = "127.0.0.1", bearer_token: Optional[str] = None) -> Any:
    """The older SSE way (/sse, /messages/) with the same guard as Streamable HTTP."""
    return _guarded(mcp.sse_app(host=host), bearer_token)


def _token(given: Optional[str] = None) -> str:
    return (given if given is not None else os.getenv("BIOTOPO_MCP_TOKEN", "")).strip()


def _guarded(app: Any, bearer_token: Optional[str] = None) -> Any:
    tok = _token(bearer_token)
    return _BearerAuthMiddleware(app, token=tok) if tok else app


def _only_this_computer(host: str) -> bool:
    name = host.strip().strip("[]").lower()
    if name == "localhost":
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:                                                 # "" and "0.0.0.0" listen everywhere, a name may point anywhere
        return False


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="BioTop Studio MCP 2.0 Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http", "sse"],
        default=os.getenv("BIOTOPO_MCP_TRANSPORT", "stdio"),
        help="Transport MCP (domyślnie: stdio; zdalnie: streamable-http).",
    )
    parser.add_argument("--host", default=os.getenv("BIOTOPO_MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("BIOTOPO_MCP_PORT", "8082")))
    parser.add_argument("--path", default=os.getenv("BIOTOPO_MCP_PATH", "/mcp"))
    parser.add_argument("--stateless", action="store_true", help="Tryb bezstanowy HTTP MCP.")
    args = parser.parse_args(argv)
    global _REMOTE
    _REMOTE = args.transport != "stdio"

    if _REMOTE:
        if not _only_this_computer(args.host) and not _token():
            raise SystemExit(
                f"Serwer MCP nie wystartował: adres {args.host!r} jest widoczny w sieci, a hasła nie ma. Ustaw BIOTOPO_MCP_TOKEN albo użyj --host 127.0.0.1.\n"
                f"The MCP server did not start: the address {args.host!r} can be reached from the network and there is no password. Set BIOTOPO_MCP_TOKEN or use --host 127.0.0.1."
            )
        import uvicorn

        if args.transport == "sse":
            asgi_app = build_sse_app(host=args.host)
        else:
            asgi_app = build_http_app(
                streamable_http_path=args.path,
                stateless_http=args.stateless,
                host=args.host,
            )
        uvicorn.run(asgi_app, host=args.host, port=args.port, log_level="info")
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

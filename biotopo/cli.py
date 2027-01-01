"""Remote Command-Line Interface for controlling BioTopo Studio (BIOTOP) over HTTP API."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from biotopo.client import BiotopoClient, BiotopoError


def _load_json_arg(raw: str) -> Dict[str, Any]:
    candidate = Path(raw)
    if candidate.is_file():
        data = json.loads(candidate.read_text(encoding="utf-8"))
    else:
        data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Oczekiwano obiektu JSON (słownika).")
    return data


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _print_pipeline_summary(data: Dict[str, Any]) -> None:
    spec = data.get("spec") or {}
    sm = data.get("solver_meta") or {}
    pr = data.get("print_report") or {}
    bf = data.get("bed_fit") or {}
    bionic = spec.get("bionic") or {}
    print(f"Projekt: {spec.get('project_name', data.get('project_name', '-'))}")
    print(f"Etap aktywny: {data.get('active_stage')} | Status: {data.get('stage_status')}")
    print(
        f"Gabaryt: {spec.get('bounding_box_mm')} mm | Materiał: {spec.get('material')} | "
        f"Wzorzec: {bionic.get('bio_pattern')} | Konstrukcja: {bionic.get('construction_mode')}"
    )
    if sm:
        print(
            f"MES 3D: SF={sm.get('safety_factor', '-')} (cel {sm.get('target_safety_factor', '-')}) | "
            f"Max VM={sm.get('max_von_mises_mpa', '-')} MPa | Trójkąty={sm.get('faces', '-')}"
        )
    if pr:
        print(
            f"Druk 3D: watertight={pr.get('is_watertight')} | Objętość={pr.get('volume_cm3', '-')} cm³ | "
            f"Masa={pr.get('selected_mass_g', '-')} g | Koszt={pr.get('selected_cost_pln', '-')} PLN"
        )
    if bf:
        print(f"Stół drukarki: mieści się={bf.get('fits_on_bed')} | Obrót Z={bf.get('recommended_rotation_z_deg', 0)}°")
    sr = data.get("split_report")
    if isinstance(sr, dict) and sr.get("was_split"):
        print(f"Podział stołu: {sr.get('parts_count', sr.get('part_count'))} części -> {sr.get('zip_path')}")
    prev = data.get("preview")
    prev_path = prev.get("preview_path") if isinstance(prev, dict) else data.get("preview_render_path")
    if prev_path:
        print(f"Podgląd 4-rzutowy PNG: {prev_path}")


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--url", default=argparse.SUPPRESS, help="Adres serwera BIOTOP (domyślnie BIOTOPO_STUDIO_URL lub http://127.0.0.1:8080)")
    common.add_argument("--api-key", default=argparse.SUPPRESS, help="Opcjonalny klucz API (lub zmienna BIOTOPO_API_KEY)")
    common.add_argument("--timeout", type=float, default=argparse.SUPPRESS, help="Limit czasu żądania HTTP w sekundach (domyślnie 360)")
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Wypisz czysty JSON zamiast podsumowania")

    parser = argparse.ArgumentParser(
        prog="biotopo-cli",
        description="Zdalny klient CLI do sterowania BioTopo Studio (BIOTOP) przez REST API.",
    )
    parser.add_argument("--url", default=None, help="Adres serwera BIOTOP (domyślnie BIOTOPO_STUDIO_URL lub http://127.0.0.1:8080)")
    parser.add_argument("--api-key", default=None, help="Opcjonalny klucz API (lub zmienna BIOTOPO_API_KEY)")
    parser.add_argument("--timeout", type=float, default=360.0, help="Limit czasu żądania HTTP w sekundach (domyślnie 360)")
    parser.add_argument("--json", action="store_true", default=False, help="Wypisz czysty JSON zamiast podsumowania")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("health", parents=[common], help="Sprawdź status serwera BIOTOP")
    sub.add_parser("activity", parents=[common], help="Pokaż dziennik aktywności i aktywne zadanie AI")
    sub.add_parser("state", parents=[common], help="Pobierz pełny stan studia")
    sub.add_parser("spec", parents=[common], help="Pobierz aktywny BionicSpec JSON")
    sub.add_parser("schema", parents=[common], help="Pobierz schemat JSON i dozwolone enumy")
    sub.add_parser("catalog", parents=[common], help="Pobierz katalog materiałów, drukarek i presetów")
    sub.add_parser("presets", parents=[common], help="Wypisz listę wbudowanych presetów")

    p_preset = sub.add_parser("preset", parents=[common], help="Załaduj preset startowy")
    p_preset.add_argument("preset_id", help="Identyfikator presetu (np. femur_cantilever, bionic_chair)")
    p_preset.add_argument("--stage", type=int, default=4, choices=[1, 2, 3, 4], help="Etap docelowy 1..4")

    p_val = sub.add_parser("validate", parents=[common], help="Zwaliduj plik JSON BionicSpec lub aktywny projekt")
    p_val.add_argument("spec_file", nargs="?", default=None, help="Ścieżka do pliku JSON BionicSpec")

    p_apply = sub.add_parser("apply", parents=[common], help="Wyślij pełny plik BionicSpec JSON do BIOTOP")
    p_apply.add_argument("spec_file", help="Ścieżka do pliku JSON BionicSpec")
    p_apply.add_argument("--stage", type=int, default=4, choices=[1, 2, 3, 4], help="Etap docelowy 1..4")

    p_patch = sub.add_parser("patch", parents=[common], help="Zastosuj częściową poprawkę JSON na aktywnym modelu")
    p_patch.add_argument("patch_json", help="Tekst JSON lub ścieżka do pliku JSON z poprawką")
    p_patch.add_argument("--stage", type=int, default=1, choices=[1, 2, 3, 4], help="Etap docelowy 1..4")

    p_scale = sub.add_parser("scale", parents=[common], help="Przeskaluj aktywny model (Etap 1)")
    p_scale.add_argument("--size", nargs=3, type=float, metavar=("X", "Y", "Z"), default=None, help="Docelowe wymiary [X Y Z] mm")
    p_scale.add_argument("--factor", type=float, default=None, help="Jednolity mnożnik skali")
    p_scale.add_argument("--no-keep-holes", action="store_true", help="Skaluj również średnice otworów śrubowych")

    p_stage = sub.add_parser("stage", parents=[common], help="Uruchom wybrany etap 1..4")
    p_stage.add_argument("stage_num", type=int, choices=[1, 2, 3, 4], help="Numer etapu (1..4)")
    p_stage.add_argument("--split", action="store_true", help="W Etapie 4 podziel model pod stół drukarki")
    p_stage.add_argument("--printer", default=None, help="Profil drukarki dla Etapu 4")
    p_stage.add_argument("--no-pins", action="store_true", help="Bez gniazd na kołki Ø4.2 mm przy podziale")

    p_fc = sub.add_parser("final-check", parents=[common], help="Sprawdź gotową bryłę (MES na wokselach gotowej siatki)")
    p_fc.add_argument("--h", type=float, default=None, help="Rozmiar woksela [mm] (domyślnie automatycznie)")

    p_run = sub.add_parser("run", parents=[common], help="Jednoetapowe wykonanie potoku (/api/pipeline/run)")
    p_run.add_argument("--spec", default=None, help="Plik JSON BionicSpec")
    p_run.add_argument("--preset", default=None, help="ID wbudowanego presetu")
    p_run.add_argument("--prompt", default=None, help="Prompt tekstowy do wygenerowania modelu")
    p_run.add_argument("--provider", default="heuristic_bionic", help="Dostawca AI dla --prompt")
    p_run.add_argument("--model", default=None, help="Nazwa modelu AI dla --prompt")
    p_run.add_argument("--effort", default="high", help="Poziom myślenia AI (low/medium/high/xhigh/max)")
    p_run.add_argument("--refine", action="store_true", help="Modyfikuj aktualny model zamiast zaczynać od zera")
    p_run.add_argument("--ref", dest="reference_ids", action="append", default=[], help="ID referencji obraz/wideo (można powtarzać)")
    p_run.add_argument("--patch", default=None, help="Częściowy JSON lub plik patcha")
    p_run.add_argument("--size", nargs=3, type=float, metavar=("X", "Y", "Z"), default=None, help="Docelowe wymiary [X Y Z] mm")
    p_run.add_argument("--factor", type=float, default=None, help="Jednolity mnożnik skali")
    p_run.add_argument("--no-keep-holes", action="store_true", help="Skaluj również średnice otworów śrubowych")
    p_run.add_argument("--stage", type=int, default=4, choices=[1, 2, 3, 4], help="Etap docelowy 1..4")
    p_run.add_argument("--printer", default=None, help="Profil drukarki 3D")
    p_run.add_argument("--split", action="store_true", help="Podziel model pod stół drukarki w Etapie 4")
    p_run.add_argument("--no-pins", action="store_true", help="Bez kołków ustalających przy podziale")
    p_run.add_argument("--preview", action="store_true", help="Wyrenderuj podgląd 4-rzutowy PNG")
    p_run.add_argument("--export-freecad", action="store_true", help="Zbuduj również .FCStd / .STEP")
    p_run.add_argument("--export-blender", action="store_true", help="Zbuduj również scenę .blend")

    p_gen = sub.add_parser("generate", parents=[common], help="Wygeneruj projekt z promptu AI")
    p_gen.add_argument("prompt", help="Opis konstrukcji po polsku lub angielsku")
    p_gen.add_argument("--provider", default="heuristic_bionic", help="Dostawca AI")
    p_gen.add_argument("--model", default=None, help="Nazwa modelu AI")
    p_gen.add_argument("--effort", default="high", help="Poziom myślenia (low/medium/high/xhigh/max)")
    p_gen.add_argument("--stage", type=int, default=4, choices=[1, 2, 3, 4], help="Etap docelowy 1..4")
    p_gen.add_argument("--refine", action="store_true", help="Modyfikuj aktualny model zamiast zaczynać od zera")
    p_gen.add_argument("--ref", dest="reference_ids", action="append", default=[], help="ID referencji obraz/wideo (można powtarzać)")

    p_job = sub.add_parser("job", parents=[common], help="Obsługa asynchronicznej pętli iteracyjnej AI")
    job_sub = p_job.add_subparsers(dest="job_cmd", required=True)
    pj_start = job_sub.add_parser("start", parents=[common], help="Uruchom pętlę AI w tle")
    pj_start.add_argument("prompt", help="Opis projektu")
    pj_start.add_argument("--provider", default="claude_cli", help="Dostawca AI")
    pj_start.add_argument("--model", default=None, help="Model AI")
    pj_start.add_argument("--effort", default="high", help="Poziom myślenia")
    pj_start.add_argument("--iterations", type=int, default=3, help="Liczba iteracji pętli (1..8)")
    pj_start.add_argument("--no-force-full", action="store_true", help="Zezwól na wcześniejsze zakończenie po spełnieniu norm")
    pj_start.add_argument("--stage", type=int, default=4, choices=[1, 2, 3, 4], help="Etap docelowy 1..4")
    pj_start.add_argument("--refine", action="store_true", help="Modyfikuj aktualny model zamiast zaczynać od zera")
    pj_start.add_argument("--ref", dest="reference_ids", action="append", default=[], help="ID referencji obraz/wideo (można powtarzać)")
    pj_start.add_argument("--critic-provider", default=None, help="Dostawca Krytyka AI")
    pj_start.add_argument("--critic-model", default=None, help="Model Krytyka AI")
    pj_start.add_argument("--critic-effort", default=None, help="Poziom myślenia Krytyka AI (bez podania: taki jak budowniczego)")
    pj_start.add_argument("--architect-provider", default=None, help="Dostawca Architekta AI")
    pj_start.add_argument("--architect-model", default=None, help="Model Architekta AI")
    pj_start.add_argument("--wait", action="store_true", help="Czekaj na zakończenie zadania")

    pj_status = job_sub.add_parser("status", parents=[common], help="Pobierz status zadania AI")
    pj_status.add_argument("job_id", help="ID zadania AI")

    pj_cancel = job_sub.add_parser("cancel", parents=[common], help="Anuluj uruchomione zadanie AI")
    pj_cancel.add_argument("job_id", help="ID zadania AI")

    p_up = sub.add_parser("upload-ref", parents=[common], help="Wyślij zdjęcie lub wideo referencyjne")
    p_up.add_argument("file_path", help="Ścieżka do obrazu lub filmu")

    p_prev = sub.add_parser("preview", parents=[common], help="Wyrenderuj podgląd 4-rzutowy PNG")
    p_prev.add_argument("--out", default=None, help="Zapisz PNG do wskazanego pliku")
    p_prev.add_argument("--no-zones", action="store_true", help="Ukryj nakładki stref brzegowych")

    p_dl = sub.add_parser("download", parents=[common], help="Pobierz wygenerowany plik CAD/3D")
    p_dl.add_argument("fmt", choices=["stl", "obj", "ply", "step", "blend", "split_zip"], help="Format pliku")
    p_dl.add_argument("dest_path", help="Docelowa ścieżka zapisu")

    p_exp = sub.add_parser("export", parents=[common], help="Eksportuj projekt do FreeCAD lub Blendera")
    p_exp.add_argument("target", choices=["freecad", "blender"], help="Narzędzie docelowe")
    p_exp.add_argument("--gui", action="store_true", help="Otwórz również okno GUI programu")

    p_proj = sub.add_parser("projects", parents=[common], help="Zarządzanie zapisanymi projektami")
    proj_sub = p_proj.add_subparsers(dest="proj_cmd", required=True)
    proj_sub.add_parser("list", parents=[common], help="Lista zapisanych projektów")
    pp_save = proj_sub.add_parser("save", parents=[common], help="Zapisz aktywny projekt")
    pp_save.add_argument("--name", default=None, help="Nazwa projektu")
    pp_open = proj_sub.add_parser("open", parents=[common], help="Otwórz zapisany projekt")
    pp_open.add_argument("project_id", help="ID zapisanego projektu")
    pp_del = proj_sub.add_parser("delete", parents=[common], help="Usuń zapisany projekt")
    pp_del.add_argument("project_id", help="ID zapisanego projektu")

    p_ex = sub.add_parser("exchange", parents=[common], help="Wymiana danych z zewnętrznymi asystentami AI (OpenClaw, agenty)")
    ex_sub = p_ex.add_subparsers(dest="exchange_cmd", required=True)
    ex_sub.add_parser("manifest", parents=[common], help="Pobierz manifest możliwości AI Exchange")

    pe_exp = ex_sub.add_parser("export", parents=[common], help="Eksportuj pakiet wymiany AI (.biotop-exchange.json)")
    pe_exp.add_argument("--out", default=None, help="Zapisz pakiet do wskazanego pliku JSON")
    pe_exp.add_argument("--preview", action="store_true", help="Wyrenderuj świeży podgląd 4-rzutowy PNG")
    pe_exp.add_argument("--base64", action="store_true", help="Osadź podgląd PNG jako base64 w pakiecie")
    pe_exp.add_argument("--with-schema", action="store_true", help="Dołącz skrót schematu i dozwolonych enumów")
    pe_exp.add_argument("--no-spec", action="store_true", help="Pomiń pełny obiekt spec w pakiecie")

    pe_imp = ex_sub.add_parser("import", parents=[common], help="Importuj model/patch/odpowiedź AI do Studio")
    pe_imp.add_argument("source", help="Ścieżka do pliku JSON/Markdown lub surowy tekst JSON")
    pe_imp.add_argument("--mode", default="auto", choices=["auto", "spec", "patch", "raw"], help="Tryb interpretacji danych wejściowych")
    pe_imp.add_argument("--assistant", default="openclaw", help="Nazwa asystenta AI (np. openclaw, claude, custom)")
    pe_imp.add_argument("--stage", type=int, default=4, choices=[1, 2, 3, 4], help="Etap docelowy 1..4")
    pe_imp.add_argument("--validate-only", action="store_true", help="Tylko walidacja bez zmiany aktywnego modelu")
    pe_imp.add_argument("--no-preview", action="store_true", help="Nie renderuj podglądu PNG po imporcie")
    pe_imp.add_argument("--complete-task", action="store_true", help="Zamknij również aktywne zadanie w skrzynce AI")
    pe_imp.add_argument("--notes", default="", help="Notatka przy zamknięciu zadania")

    pe_tg = ex_sub.add_parser("task-get", parents=[common], help="Odczytaj (lub przejmij) aktywne zadanie ze skrzynki AI")
    pe_tg.add_argument("--claim", action="store_true", help="Przejmij zadanie (status -> in_progress)")
    pe_tg.add_argument("--assistant", default="openclaw", help="Nazwa asystenta przejmującego zadanie")

    pe_td = ex_sub.add_parser("task-dispatch", parents=[common], help="Wyślij nowe zadanie do skrzynki AI")
    pe_td.add_argument("prompt", help="Treść zlecenia projektowego")
    pe_td.add_argument("--assistant", default="openclaw", help="Docelowy asystent AI (np. openclaw, antigravity, any)")
    pe_td.add_argument("--refine", action="store_true", help="Modyfikuj obecny model zamiast zaczynać od zera")
    pe_td.add_argument("--iterations", type=int, default=3, help="Sugerowana liczba iteracji (1..8)")

    pe_tc = ex_sub.add_parser("task-complete", parents=[common], help="Oznacz aktywne zadanie ze skrzynki jako ukończone")
    pe_tc.add_argument("--status", default="completed", choices=["completed", "cancelled", "failed"], help="Status końcowy")
    pe_tc.add_argument("--assistant", default="openclaw", help="Nazwa asystenta zamykającego zadanie")
    pe_tc.add_argument("--notes", default="", help="Podsumowanie wykonanej pracy")

    sub.add_parser("shutdown", parents=[common], help="Bezpiecznie zatrzymaj serwer BIOTOP")
    return parser


def _dispatch(args: argparse.Namespace, client: BiotopoClient) -> Any:
    cmd = args.command
    if cmd == "health":
        res = client.health()
        if not args.json:
            print(
                f"BIOTOP {res.get('version')} — status={res.get('status')} | "
                f"projekt={res.get('project_name')} | etap={res.get('active_stage')} | auth={res.get('auth_enabled')}"
            )
        return res
    if cmd == "activity":
        res = client.get_activity()
        if not args.json:
            op = res.get("active_operation")
            print(f"Aktywność v{res.get('activity_version')} | aktywna operacja: {op.get('msg') if op else 'brak'}")
            for entry in (res.get("activity_log") or [])[:10]:
                print(f"  [{entry.get('ts')}] ({entry.get('source')}) {entry.get('msg')}")
        return res
    if cmd == "state":
        res = client.get_state()
        if not args.json:
            _print_pipeline_summary(res)
        return res
    if cmd == "spec":
        res = client.get_spec()
        if not args.json:
            _print_json(res)
            return None
        return res
    if cmd == "schema":
        res = client.get_schema()
        if not args.json:
            _print_json(res)
            return None
        return res
    if cmd == "catalog":
        res = client.get_catalog()
        if not args.json:
            _print_json(res)
            return None
        return res
    if cmd == "presets":
        res = client.get_catalog().get("presets", {})
        if not args.json:
            for pid, info in res.items():
                print(f"- {pid}: {info.get('project_name')} ({info.get('bounding_box_mm')} mm, {info.get('material')})")
        return res
    if cmd == "preset":
        res = client.load_preset(args.preset_id, stop_at_stage=args.stage)
        if not args.json:
            _print_pipeline_summary(res)
        return res
    if cmd == "validate":
        spec_in = Path(args.spec_file) if args.spec_file else None
        res = client.validate_spec(spec_in)
        if not args.json:
            print(res.get("formatted") or f"is_valid={res.get('is_valid')}")
        return res
    if cmd == "apply":
        res = client.apply_spec(Path(args.spec_file), stop_at_stage=args.stage)
        if not args.json:
            _print_pipeline_summary(res)
        return res
    if cmd == "patch":
        patch_obj = _load_json_arg(args.patch_json)
        res = client.patch_spec(patch_obj, stop_at_stage=args.stage)
        if not args.json:
            _print_pipeline_summary(res)
        return res
    if cmd == "scale":
        if args.size is not None and args.factor is not None:
            raise ValueError("Podaj albo --size, albo --factor — nie oba naraz.")
        if args.size is None and args.factor is None:
            raise ValueError("Polecenie scale wymaga podania --size X Y Z lub --factor K.")
        res = client.run_layout(
            target_size_mm=args.size,
            uniform_scale=args.factor,
            preserve_bolt_holes=not args.no_keep_holes,
        )
        if not args.json:
            _print_pipeline_summary(res)
        return res
    if cmd == "stage":
        res = client.run_stage(
            args.stage_num,
            split_for_bed=args.split,
            add_dowel_pins=not args.no_pins,
            printer_profile=args.printer,
        )
        if not args.json:
            _print_pipeline_summary(res)
        return res
    if cmd == "final-check":
        res = client.final_check(h_mm=args.h)
        if not args.json:
            fc = res.get("final_check") or {}
            verdict = fc.get("verdict") or {}
            if verdict.get("pl"):
                print(f"{verdict.get('icon', '')} {verdict['pl']}")
            print(
                f"Gotowa bryła: zapas p98 {fc.get('sf_p98')} | p99.9 {fc.get('sf_p999')} | najgorszy punkt "
                f"{fc.get('sf_max_excl')} w {fc.get('hotspot_mm')} | szacunek {fc.get('safety_factor_coarse')} | "
                f"droga obciążenia {'OK' if fc.get('load_path_ok') else 'PRZERWANA'} | h {fc.get('h_mm')} mm | "
                f"{fc.get('time_s')} s" + (f" | BŁĄD: {fc['error']}" if fc.get("error") else "")
            )
        return res
    if cmd == "run":
        if args.size is not None and args.factor is not None:
            raise ValueError("Podaj albo --size, albo --factor — nie oba naraz.")
        patch_obj = _load_json_arg(args.patch) if args.patch else None
        spec_in = Path(args.spec) if args.spec else None
        res = client.run_pipeline(
            spec=spec_in,
            preset_id=args.preset,
            prompt=args.prompt,
            provider=args.provider,
            model_name=args.model,
            effort=args.effort,
            refine=args.refine,
            reference_ids=list(args.reference_ids),
            patch=patch_obj,
            target_size_mm=args.size,
            uniform_scale=args.factor,
            preserve_bolt_holes=not args.no_keep_holes,
            stop_at_stage=args.stage,
            printer_profile=args.printer,
            split_for_bed=args.split,
            add_dowel_pins=not args.no_pins,
            render_preview=args.preview,
            export_freecad=args.export_freecad,
            export_blender=args.export_blender,
        )
        if not args.json:
            _print_pipeline_summary(res)
        return res
    if cmd == "generate":
        res = client.generate_ai(
            args.prompt,
            provider=args.provider,
            model_name=args.model,
            effort=args.effort,
            refine=args.refine,
            stop_at_stage=args.stage,
            reference_ids=list(args.reference_ids),
        )
        if not args.json:
            _print_pipeline_summary(res)
        return res
    if cmd == "job":
        if args.job_cmd == "start":
            res = client.start_ai_job(
                args.prompt,
                provider=args.provider,
                model_name=args.model,
                effort=args.effort,
                max_iterations=args.iterations,
                force_full_iterations=not args.no_force_full,
                refine=args.refine,
                stop_at_stage=args.stage,
                reference_ids=list(args.reference_ids),
                critic_provider=args.critic_provider,
                critic_model=args.critic_model,
                critic_effort=args.critic_effort,
                architect_provider=args.architect_provider,
                architect_model=args.architect_model,
            )
            if args.wait and res.get("status") == "running":
                res = client.wait_for_ai_job(res["job_id"])
            if not args.json:
                print(f"Job {res.get('job_id')}: status={res.get('status')} | step={res.get('step')}")
            return res
        if args.job_cmd == "status":
            res = client.get_ai_job(args.job_id)
            if not args.json:
                print(f"Job {res.get('job_id')}: status={res.get('status')} ({res.get('current_iter')}/{res.get('max_iterations')}) | {res.get('step')}")
            return res
        if args.job_cmd == "cancel":
            res = client.cancel_ai_job(args.job_id)
            if not args.json:
                print(f"Job {res.get('job_id')}: status={res.get('status')}")
            return res
    if cmd == "upload-ref":
        res = client.upload_reference(args.file_path)
        if not args.json:
            print(f"Wgrano referencję id={res.get('id')} ({res.get('media_type')}), klatki={len(res.get('frame_paths') or [])}")
        return res
    if cmd == "preview":
        res = client.render_preview(include_zones=not args.no_zones, save_to=args.out)
        if not args.json:
            print(f"Podgląd PNG: {res.get('saved_to') or res.get('preview_path')}")
        return res
    if cmd == "download":
        saved = client.download_file(args.fmt, args.dest_path)
        res = {"downloaded": str(saved), "format": args.fmt, "bytes": saved.stat().st_size}
        if not args.json:
            print(f"Pobrano {args.fmt.upper()} -> {saved} ({res['bytes']} B)")
        return res
    if cmd == "export":
        res = client.export_freecad(launch_gui=args.gui) if args.target == "freecad" else client.export_blender(launch_gui=args.gui)
        if not args.json:
            print(f"Eksport {args.target}: {res}")
        return res
    if cmd == "projects":
        if args.proj_cmd == "list":
            items = client.list_projects()
            if not args.json:
                for it in items:
                    print(f"- {it.get('id')}: {it.get('name')} ({it.get('saved_at')})")
            return {"projects": items}
        if args.proj_cmd == "save":
            res = client.save_project(name=args.name)
            if not args.json:
                print(f"Zapisano projekt: {res.get('saved')} ({res.get('name')})")
            return res
        if args.proj_cmd == "open":
            res = client.open_project(args.project_id)
            if not args.json:
                _print_pipeline_summary(res)
            return res
        if args.proj_cmd == "delete":
            res = client.delete_project(args.project_id)
            if not args.json:
                print(f"Usunięto projekt: {res.get('deleted')}")
            return res
    if cmd == "exchange":
        if args.exchange_cmd == "manifest":
            res = client.get_exchange_manifest()
            if not args.json:
                print(f"Protokół: {res.get('protocol')} | Wersja: {res.get('app_version')} | Auth: {res.get('auth_enabled')}")
            return res
        if args.exchange_cmd == "export":
            res = client.export_exchange_bundle(
                include_spec=not args.no_spec,
                render_preview=args.preview,
                include_preview_base64=args.base64,
                include_schema_summary=args.with_schema,
                save_to=args.out,
            )
            if not args.json:
                proj = res.get("project") or {}
                print(f"Pakiet {res.get('protocol')}: {proj.get('project_name')} (Etap {proj.get('active_stage')})")
                if res.get("saved_to"):
                    print(f"Zapisano: {res['saved_to']}")
            return res
        if args.exchange_cmd == "import":
            src_path = Path(args.source)
            raw_str = src_path.read_text(encoding="utf-8") if src_path.is_file() else args.source
            spec_arg = None
            patch_arg = None
            raw_arg = None
            if args.mode == "raw":
                raw_arg = raw_str
            else:
                try:
                    parsed = json.loads(raw_str)
                except json.JSONDecodeError:
                    if args.mode in ("spec", "patch"):
                        raise
                    parsed = None
                if isinstance(parsed, dict):
                    if args.mode == "spec":
                        spec_arg = parsed.get("spec") if isinstance(parsed.get("spec"), dict) and "bounding_box_mm" not in parsed else parsed
                    elif args.mode == "patch":
                        patch_arg = parsed.get("patch") if isinstance(parsed.get("patch"), dict) else parsed
                    else:
                        if isinstance(parsed.get("spec"), dict) and "bounding_box_mm" in parsed["spec"]:
                            spec_arg = parsed["spec"]
                        elif "bounding_box_mm" in parsed and "zones" in parsed:
                            spec_arg = parsed
                        elif isinstance(parsed.get("patch"), dict):
                            patch_arg = parsed["patch"]
                        else:
                            patch_arg = parsed
                else:
                    raw_arg = raw_str
            res = client.import_exchange_bundle(
                spec=spec_arg,
                patch=patch_arg,
                raw_text=raw_arg,
                assistant_name=args.assistant,
                stop_at_stage=args.stage,
                validate_only=args.validate_only,
                render_preview=not args.no_preview,
                complete_pending_task=args.complete_task,
                notes=args.notes,
            )
            if not args.json:
                proj = res.get("project") or {}
                val = res.get("validation") or {}
                print(
                    f"AI Exchange ({res.get('assistant_name')} / {res.get('applied_mode')}): "
                    f"{proj.get('project_name') or res.get('candidate_project_name')} | valid={val.get('is_valid')}"
                )
            return res
        if args.exchange_cmd == "task-get":
            res = client.get_exchange_task(claim=args.claim, assistant=args.assistant)
            if not args.json:
                t = res.get("task") or {}
                if res.get("has_pending"):
                    print(f"Zadanie {t.get('task_id')} [{t.get('status')}] -> {t.get('target_assistant')}: {t.get('prompt')}")
                else:
                    print("Brak aktywnych zadań w skrzynce AI.")
            return res
        if args.exchange_cmd == "task-dispatch":
            res = client.dispatch_exchange_task(
                args.prompt,
                target_assistant=args.assistant,
                refine=args.refine,
                max_iterations=args.iterations,
            )
            if not args.json:
                t = res.get("task") or {}
                print(f"Wysłano zadanie {t.get('task_id')} dla {t.get('target_assistant')}")
            return res
        if args.exchange_cmd == "task-complete":
            res = client.complete_exchange_task(
                status=args.status,
                notes=args.notes,
                assistant_name=args.assistant,
            )
            if not args.json:
                t = res.get("task") or {}
                print(f"Zamknięto zadanie {t.get('task_id')}: status={t.get('status')}")
            return res
    if cmd == "shutdown":
        res = client.shutdown_server()
        if not args.json:
            print(res.get("message", "Serwer zatrzymany."))
        return res
    raise ValueError(f"Nieznane polecenie: {cmd}")


def main(argv: Optional[Sequence[str]] = None, *, client: Optional[BiotopoClient] = None) -> int:
    os.environ.setdefault("BIOTOP_GA_WORKERS", "4")
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    owns_client = client is None
    active_client = client or BiotopoClient(base_url=args.url, api_key=args.api_key, timeout=args.timeout)
    try:
        res = _dispatch(args, active_client)
        if args.json and res is not None:
            _print_json(res)
        return 0
    except (BiotopoError, ValueError, FileNotFoundError, json.JSONDecodeError) as exc:
        print(f"[Błąd BIOTOP CLI] {exc}", file=sys.stderr)
        return 1
    finally:
        if owns_client:
            active_client.close()


if __name__ == "__main__":
    raise SystemExit(main())

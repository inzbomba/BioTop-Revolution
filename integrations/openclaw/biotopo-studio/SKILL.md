---
name: biotopo-studio
description: Design, inspect, validate, optimize (Hex8 FEM), and export 3D printable bionic models, brackets, enclosures, furniture, and domes via BioTop Studio (BIOTOP) using the AI Exchange protocol (`biotopo.ai_exchange.v1`), CLI, REST API, or MCP.
metadata:
  author: "BIOTOP / BioTop Studio"
  version: "1.2.0"
  protocol: "biotopo.ai_exchange.v1"
  requires:
    bins: ["python3", "curl"]
---

# BioTop Studio (`biotopo-studio`) — Skill dla OpenClaw

Ten skill uczy asystenta **OpenClaw** dwukierunkowej wymiany danych z działającym serwerem **BioTop Studio (`http://127.0.0.1:8080`)**:
- pobierania aktualnego stanu projektu, metryk MES/DfAM, schematu i podglądu 4-rzutowego PNG (`biotopo.ai_exchange.v1`),
- odbierania zleceń ze współdzielonej skrzynki zadań (`workspace/ai_inbox/active_task.json`),
- walidacji i nakładania pełnych specyfikacji `BionicSpec` lub chirurgicznych patchy JSON,
- renderowania 4 rzutów PNG (także jako `base64` do wysłania na kanałach Telegram / WhatsApp / Slack) oraz eksportu STL / STEP / ZIP / FreeCAD / Blender.

---

## 0. Ty projektujesz, generator robi bryłę

1. Pobierz polecenie projektowe i zasady dla zadania (to samo dostaje AI na ekranie):
```bash
curl -fsS --get http://127.0.0.1:8080/api/ai/knowledge --data-urlencode 'task=polecenie użytkownika' -d prompt=1
```
2. Pomyśl, którędy siły płyną do podłoża, wyprowadź z tego całą formę i napisz pełny projekt `BionicSpec`. Charakter formy wynika ze słów użytkownika; cele, które wymienił (np. dużo światła), podaj w `design_preferences.priorities`. Zbuduj go generatorem: `./biotop_cli.sh exchange import model.json --assistant openclaw --stage 3 --json`.
3. Obejrzyj obraz, nazwij 1–3 konkretne wady i popraw tylko je (`patch`), co najmniej raz.
4. Sprawdź gotową bryłę (`POST /api/final_check`) i oddaj STL z generatora bez przeróbek. Nie buduj bryły własnym kodem: użytkownik nie mógłby jej zmieniać.

W MCP: `biotopo_get_design_knowledge`, `biotopo_build_form(project=…)`, poprawki `biotopo_build_form(changes=…)`, `biotopo_final_check`. `POST /api/sketch` (`biotopo_force_sketch`) to tylko podgląd dróg sił: pręty i płyty, bez powłok i żeber.

---

## 1. Sprawdzenie połączenia i autoryzacji

1. Sprawdź czy serwer działa:
   ```bash
   ./biotop_cli.sh health --json
   ```
   lub HTTP:
   ```bash
   curl -fsS http://127.0.0.1:8080/api/health
   ```
2. Jeśli serwer nie odpowiada (Connection refused), uruchom go w tle:
   ```bash
   python3 start.py --no-browser
   ```
3. Jeśli `auth_enabled` jest `true` lub API zwraca `401 Unauthorized`, wymagana jest zmienna środowiskowa `BIOTOPO_API_KEY` (nagłówek `X-API-Key` lub `Authorization: Bearer <klucz>`). Poproś użytkownika o ustawienie `BIOTOPO_API_KEY` — nigdy nie omijaj autoryzacji.
4. Opcjonalnie odkryj możliwości serwera przez `GET /llms.txt` lub `GET /api/ai/exchange/manifest`.

---

## 2. Krytyczne zasady geometrii `BionicSpec`

- **Jednostki:** milimetry (`mm`).
- **Układ współrzędnych:** środek `(0, 0, 0)` leży **ZAWSZE** w centrum `bounding_box_mm = [bx, by, bz]`.
- Każda współrzędna w `zones[].center` oraz `strokes[].points[]` musi mieścić się w:
  - `x ∈ [-bx/2, bx/2]`, `y ∈ [-by/2, by/2]`, `z ∈ [-bz/2, bz/2]`.
- Dobieraj najpierw **charakter bioniczny** (`bionic.bio_pattern`, 14 wzorców w tym `auto_supreme`, `hybrid_mix`, `trabecular_bone`, `plant_venation`, `gyroid`, `schwarz_p`, `bouligand_helicoid`, `euplectella_glass` itp.), **formę konstrukcyjną** (`bionic.construction_mode`, 12 trybów: `auto_supreme | hybrid_mix | solid_shell | openwork_lattice | skeletal_truss | exoskeleton_ribs | double_skin | hyper_spatial | graded_cellular | geodesic_diagrid | ribbed_monocoque | tension_membrane`), `bionic.spatial_freedom` (`0.0..1.0`), `bionic.bionic_flair` (`0.0..1.0`, domyślnie `0.55`) oraz opcjonalne `OrganicStroke.mode_hint` per krzywa.
- **Dusza Projektu (`bionic.design_scope`):** w trybie `conceptual` (domyślnym) obowiązuje zasada **Preludium technologii przyszłości (zero ograniczeń technologii produkcji)** — preferuj struktury wewnętrzne na wzór kości, TPMS lub pustą powłokę/rurę (a przy litym materiale jak beton/żelbet/metal ignoruj kwestię szalunku). Wyłącznie tryb `print_3d` wymusza dzisiejsze realia druku 3D i szalunków (`nozzle_mm`, `printer_bed_mm`, zwisy).
- Uwzględniaj **`bionic.nozzle_mm`** (`0.15..2.0`, domyślnie `0.4`) w trybie `print_3d` — walidator i Krytyk sprawdzają audyt ścianek 3D EDT (`print_report.wall_audit`).
- Zawsze wykonaj pre-flight `validate_only: true` zanim uruchomisz długie obliczenia MES (`stop_at_stage: 4`).

---

## 3. Przepływ wymiany danych (CLI i HTTP REST)

### A. Pobierz aktualny kontekst i pakiet wymiany
```bash
./biotop_cli.sh exchange export --preview --with-schema --out /tmp/biotop_bundle.json
```
Lub przez REST API (z osadzonym PNG w `base64`, idealnym do podglądu w czacie OpenClaw):
```bash
curl -fsS "http://127.0.0.1:8080/api/ai/exchange/bundle?include_spec=true&render_preview=true&include_preview_base64=true&include_schema_summary=true"
```

### B. Odbierz zadanie ze skrzynki UI (jeśli użytkownik wysłał zlecenie z BioTop Studio)
```bash
./biotop_cli.sh exchange task-get --claim --assistant openclaw --json
```
Jeśli `has_pending` jest `true`, przeczytaj `task.prompt`, `task.design_preferences`, `task.max_iterations` oraz obrazy z `task.reference_images`.

### C. Waliduj i zastosuj nowy model lub poprawkę (`Wytwórz → Oceń → Popraw`)
1. Zapisz odpowiedź JSON (`BionicSpec` albo obiekt patcha z `upsert_zones`, `upsert_strokes`, `bionic` itp.) do pliku, np. `/tmp/model_patch.json`.
2. **Pre-flight walidacji (bez zmian stanu):**
   ```bash
   ./biotop_cli.sh exchange import /tmp/model_patch.json --validate-only --assistant openclaw --json
   ```
3. **Etap 1 (szybki szkic kontrolny) lub Etap 4 (pełny MES + STL + DfAM):**
   ```bash
   ./biotop_cli.sh exchange import /tmp/model_patch.json --assistant openclaw --stage 4 --json
   ```
   Możesz też przesłać surowy tekst/Markdown z blokiem ````json ... ```` bezpośrednio przez `POST /api/ai/exchange/import` (`{"raw_text": "...", "assistant_name": "openclaw", "stop_at_stage": 4, "render_preview": true, "include_preview_base64": true}`).
4. **Obejrzyj rzut 4-widokowy PNG** (`preview.preview_path`) i sprawdź metryki w odpowiedzi:
   - `metrics.solver_meta.connected_components == 1`
   - `metrics.print_report.is_watertight == true`
   - `metrics.solver_meta.safety_factor >= target_safety_factor`
   - `metrics.bed_fit.fits_on_bed == true` (lub podziel pod stół z bionicznym podziałem: `POST /api/stage/print_prep` z `split_for_bed=true`, `split_mode="auto"`, `stress_guided=true`, albo `./biotop_cli.sh stage 4 --split --printer creality_k1`)
  - Do równoległego porównania do 3 koncepcji użyj Galerii Wariantów A/B/C: `POST /api/variants/generate` → `GET /api/variants/latest` → `POST /api/variants/select`.
5. **Jeśli realizowałeś zadanie ze skrzynki**, zamknij je przy ostatnim imporcie flagą `--complete-task --notes "..."` lub osobnym poleceniem:
   ```bash
   ./biotop_cli.sh exchange task-complete --assistant openclaw --notes "Gotowe: SF=2.4, watertight=true"
   ```

### D. Pobierz gotowe pliki 3D / CAD dla użytkownika
```bash
./biotop_cli.sh preview --out /tmp/rzuty_4x.png
./biotop_cli.sh download stl /tmp/model.stl
./biotop_cli.sh export freecad   # generuje .FCStd i .STEP
```

---

## 4. Alternatywnie: Serwer MCP (`biotopo-studio`)

Jeśli Twój klient OpenClaw ma podpięty serwer MCP z `integrations/openclaw/mcp-config.example.json`, używaj natywnych narzędzi MCP (39 narzędzi, najczęściej używane):
- Kontekst i schemat: `biotopo_get_spec_schema`, `biotopo_get_state`, `biotopo_export_exchange_bundle`, `biotopo_list_references`
- Skrzynka zadań i Krytyk: `biotopo_get_pending_task`, `biotopo_complete_pending_task`, `biotopo_submit_critic_review`, `biotopo_critique_current_model`
- Modelowanie i walidacja: `biotopo_load_preset`, `biotopo_scale_layout`, `biotopo_validate_spec`, `biotopo_apply_spec`, `biotopo_patch_spec`
- Rurociąg, podgląd i eksport: `biotopo_run_stage`, `biotopo_run_iterative_job`, `biotopo_render_preview`, `biotopo_export_cad`.

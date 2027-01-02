# Instrukcja Klienta API i Interfejsów Zewnętrznych — BIOTOP

**BIOTOP (BioTop Studio)** udostępnia kompletny zestaw interfejsów pozwalających dowolnemu zewnętrznemu programowi (skryptom Python, aplikacjom Node.js/TypeScript, pipeline'om CI/CD, skryptom powłoki Bash, środowiskom CAD takim jak FreeCAD i Blender oraz agentom MCP) na pełne, programowe sterowanie silnikiem projektowania zorientowanym na optymalność od pierwszych zasad (**Zero-Bias** — natura jako wzorzec przełamujący nawyki tradycyjnego CAD), solverem MES 3D, morfogenezą SKO, strukturami szalunkowymi/odlewniczymi (`Formwork`) oraz analizą druku 3D.

---

## Spis treści

1. [Przegląd dostępnych interfejsów](#1-przegląd-dostępnych-interfejsów)
2. [Uruchomienie serwera, uwierzytelnianie i CORS](#2-uruchomienie-serwera-uwierzytelnianie-i-cors)
3. [Interaktywna dokumentacja OpenAPI (`/docs`, `/redoc`)](#3-interaktywna-dokumentacja-openapi-docs-redoc)
4. [Pełna referencja HTTP REST API](#4-pełna-referencja-http-rest-api)
5. [Jednoetapowy potok automatyzacji: `POST /api/pipeline/run`](#5-jednoetapowy-potok-automatyzacji-post-apipipelinerun)
6. [Schemat danych `BionicSpec` i częściowe aktualizacje (`patch_spec`)](#6-schemat-danych-bionicspec-i-częściowe-aktualizacje-patch_spec)
7. [Oficjalny Python SDK (`biotopo.client.BiotopoClient`)](#7-oficjalny-python-sdk-biotopoclientbiotopoclient)
8. [Zdalny klient CLI (`./biotop_cli.sh` / `python -m biotopo.cli`)](#8-zdalny-klient-cli-biotop_clish--python--m-biotopocli)
9. [Serwer MCP (`biotopo-studio`) dla agentów AI](#9-serwer-mcp-biotopo-studio-dla-agentów-ai)
10. [Przykłady integracji (curl, Node.js, FreeCAD, Blender)](#10-przykłady-integracji-curl-nodejs-freecad-blender)

---

## 1. Przegląd dostępnych interfejsów

| Interfejs | Punkt wejścia | Kiedy używać |
| :--- | :--- | :--- |
| **HTTP REST + OpenAPI** | `http://127.0.0.1:8080/api/*` | Integracja z dowolnym językiem (C#, Rust, Go, Node.js, curl, n8n, aplikacje webowe). |
| **AI Exchange (`biotopo.ai_exchange.v1`)** | `/llms.txt`, `/api/ai/exchange/*` | Dwukierunkowa wymiana z asystentami AI (**OpenClaw**, boty, agenty, czaty WWW). Zobacz [Instrukcję Asystentów AI](INSTRUKCJA_ASYSTENTOW_AI.md). |
| **Python Client SDK** | `from biotopo import BiotopoClient` ([`biotopo/client.py`](../biotopo/client.py)) | Programy w Pythonie, skrypty parametryczne, testy, wtyczki. Wymaga wyłącznie biblioteki standardowej + `httpx`. |
| **Zdalny CLI** | `./biotop_cli.sh` lub `.venv/bin/python -m biotopo.cli` | Skrypty Bash/Makefile/CI, polecenia `exchange` dla OpenClaw oraz szybka obsługa z terminala (obsługuje flagę `--json`). |
| **Serwer MCP (`stdio`)** | `.venv/bin/python -m biotopo.mcp_server` | Bezpośrednie sterowanie przez agentów AI (np. Antigravity IDE, OpenClaw, Claude Desktop) z podglądem rzutów PNG. |
| **Tryb lokalny bez serwera** | `.venv/bin/python main.py --preset ...` / `--prompt ...` | Jednorazowa generacja z linii poleceń bez uruchamiania HTTP. |

---

## 2. Uruchomienie serwera, uwierzytelnianie i CORS

### Uruchomienie serwera dla programów zewnętrznych

Domyślnie serwer nasłuchuje lokalnie pod `http://127.0.0.1:8080`. Aby udostępnić API w sieci lokalnej lub na innym porcie:

```bash
./run_studio.sh --host 0.0.0.0 --port 8080
```

> **Uwaga o współbieżności:** Wszystkie operacje obliczeniowe (Etap 1–4) są serializowane po stronie serwera blokadą `PIPELINE_LOCK`, a każda zmiana stanu inkrementuje `state_version`. Zewnętrzni klienci mogą bezpiecznie wywoływać API bez ryzyka wyścigów danych. Po stronie serwera aktywny jest jeden współdzielony projekt (`STATE`), z możliwością zapisywania/wczytywania wielu projektów w `workspace/outputs/projects/`.

### Opcjonalne uwierzytelnianie kluczem API (`BIOTOPO_API_KEY`)

Domyślnie na `127.0.0.1` API nie wymaga klucza. Aby włączyć autoryzację (zalecane przy wystawieniu portu poza `localhost`):

```bash
export BIOTOPO_API_KEY="moj-tajny-klucz-api"
./run_studio.sh --host 0.0.0.0 --port 8080
```

Gdy `BIOTOPO_API_KEY` jest ustawione:
- **`GET /api/health`**, **`GET /help`**, **`GET /llms.txt`** oraz zasoby **`/static/*`** pozostają otwarte (`/api/health` zwraca `"auth_enabled": true`).
- Wszystkie pozostałe endpointy `/api/*`, a także `/outputs/*`, `/ai_references/*`, `/docs`, `/redoc` i `/openapi.json` wymagają podania klucza jednym z dwóch nagłówków:
  1. Nagłówek **`X-API-Key: moj-tajny-klucz-api`** (zalecane),
  2. Nagłówek **`Authorization: Bearer moj-tajny-klucz-api`**.
- Klucz w adresie (`?api_key=...`) od wersji 1.8.1 nie działa: zostawałby w historii przeglądarki i w logach. Plik pobierzesz tak: `curl -H "X-API-Key: moj-tajny-klucz-api" -O http://127.0.0.1:8080/outputs/latest_bionic.stl`.
- Brak lub błędny klucz zwraca kod **`401 Unauthorized`**.

### Nagłówki śledzenia klienta (`X-Biotopo-Client`, `X-Biotopo-Tool`)
Zewnętrzne agenty i wtyczki mogą opcjonalnie przekazywać nagłówki **`X-Biotopo-Client`** (np. `openclaw`, `antigravity_mcp`) oraz **`X-Biotopo-Tool`** (nazwa wywołanego narzędzia), co pozwala poprawnie przypisywać wpisy w dzienniku aktywności na żywo (`/api/activity` i Web UI).

### Konfiguracja CORS (`BIOTOPO_CORS_ORIGINS`)

Domyślnie serwer przyjmuje żądania przeglądarki tylko z własnego adresu (same-origin): UI Studio działa jak zwykle, a obca strona otwarta w przeglądarce nie odczyta API i nie wykona zapisu (POST/PUT/DELETE z obcym nagłówkiem `Origin` dostaje `403`). Skrypty, CLI, SDK i MCP nie wysyłają `Origin`, więc ich to nie dotyczy. Gdy własny frontend działa pod innym adresem, dopisz go:

```bash
export BIOTOPO_CORS_ORIGINS="http://localhost:3000,https://moj-cad.firma.local"
```

Dawne zachowanie (dowolna domena) to `BIOTOPO_CORS_ORIGINS="*"`, ale tylko razem z `BIOTOPO_API_KEY`.

### Adres serwera (`BIOTOPO_ALLOWED_HOSTS`)

Obca strona może skierować własną nazwę na `127.0.0.1` i udawać, że jest stroną programu. Dlatego program odpowiada bez ustawień tylko pod adresem IP (także z telefonu w sieci domowej, np. `http://192.168.1.20:8080`), pod `localhost`, nazwą bez kropki i nazwą domową (`komputer.local`, `.lan`, `.home.arpa`, `.internal`). Własną domenę trzeba dopisać:

```bash
export BIOTOPO_ALLOWED_HOSTS="cad.example.com,*.moja-siec.ts.net"
```

Inaczej odpowiedź to `403` z wyjaśnieniem i gotowym ustawieniem do wpisania. Kontroli nie ma, gdy ustawiono `BIOTOPO_API_KEY` albo działa publiczne demo (`BIOTOP_PUBLIC_DEMO=1`); domeny z `BIOTOPO_CORS_ORIGINS` też są dopuszczone.

---

## 3. Interaktywna dokumentacja OpenAPI (`/docs`, `/redoc`)

FastAPI generuje automatycznie pełną specyfikację **OpenAPI 3.x** na podstawie modeli Pydantic (`BionicSpec`, `PipelineRunRequest` itd.):

- **Swagger UI (testowanie z przeglądarki):** `http://127.0.0.1:8080/docs`
- **ReDoc:** `http://127.0.0.1:8080/redoc`
- **Surowy schemat JSON:** `http://127.0.0.1:8080/openapi.json`
- **Przeglądarka dokumentacji offline:** `http://127.0.0.1:8080/help`

---

## 4. Pełna referencja HTTP REST API

### A. Diagnostyka, schematy i katalogi

| Metoda i ścieżka | Opis |
| :--- | :--- |
| `GET /api/health` | Lekka sonda stanu (`status`, `version`, `state_version`, `active_stage`, `auth_enabled`, dostępność FreeCAD/Blender). Nie wymaga `X-API-Key`. |
| `GET /api/version` | Wersja stanu (`state_version`), aktywny etap (`1..4`), `project_name`, `activity_version`, `active_operation`, `pending_antigravity_task` oraz `active_ai_job`. |
| `GET /api/activity` | Dziennik aktywności backendu/MCP (`activity_log`, `activity_version`, `active_operation`), trwające zadanie AI oraz aktywny wpis skrzynki zadań. |
| `GET /api/schema` | Pełny `JSON Schema` modelu `BionicSpec`, reguła układu współrzędnych oraz listy wszystkich dopuszczalnych wartości enum (`bio_patterns`, `construction_modes` — wszystkie 12 trybów, `spatial_freedom_range`, `bionic_flair_range`, `nozzle_mm_options`, `split_styles`, `optimizer_methods`, `primary_load_modes`, `formwork_modes`, `zone_roles`, `zone_shapes`, `stroke_kinds`, `mesh_qualities`, `hardware_profiles`, `download_formats`). |
| `GET /api/catalog` | Słowniki materiałów (`materials`), materiałów zalewowych (`fill_materials` — 10 pozycji), zbrojeń (`reinforcements` — 9 pozycji), presetów (`presets` — 11 pozycji, w tym szalunki i formy), profili drukarek (`printer_presets`), presetów grawitacji i status dostawców AI. |
| `GET /api/state` | Pełny stan studia wraz ze wszystkimi metrykami, raportem druku, raportem szalunku (`solver_meta.formwork_report`), URL-ami plików, dziennikiem aktywności i katalogami (`materials`, `fill_materials`, `reinforcements`). |

### B. Specyfikacja `BionicSpec` i presety

| Metoda i ścieżka | Parametry / Body | Opis |
| :--- | :--- | :--- |
| `GET /api/spec` | — | Zwraca wyłącznie aktualny obiekt `BionicSpec` jako czysty JSON. |
| `POST /api/spec` | Body: `BionicSpec`; Query: `stop_at_stage=4`, `provider_label="External API"` | Podmienia aktywny projekt i przelicza potok do etapu `1..4`. |
| `POST /api/update_spec` | Body: `BionicSpec` | Inteligentna aktualizacja parametryczna — automatycznie wykorzystuje cache Etapu 2 (MES) i Etapu 3 (Siatka), jeśli hashe nie uległy zmianie. |
| `POST /api/ai/validate_spec` | Body (opcjonalne): `BionicSpec` lub `{"spec": ...}` | Deterministyczna walidacja geometrii, stref, połączeń i drukowalności przed uruchomieniem MES. |
| `POST /api/ai/patch_spec` | Body: `{"patch": {...}, "stop_at_stage": 1, "provider_label": "..."}` | Chirurgiczna aktualizacja aktywnego modelu (deep-merge + `upsert_zones`, `remove_zones`, `upsert_strokes`, `remove_strokes`). |
| `POST /api/preset/{preset_id}` | Query: `stop_at_stage=4` | Ładuje wbudowany preset i zatrzymuje się na etapie `1..4`. |
| `POST /api/import_subscription_json` | Body: `{"json_text": "...", "stop_at_stage": 4, "provider_label": "...", "strict": false}` | Parsuje JSON (również wyciągnięty z bloku Markdown) i ładuje do studia. **Uwaga:** domyślnie `strict=false` dla zachowania kompatybilności wstecznej ze starszymi plikami `.biotop.json`; w zautomatyzowanych botach podaj `"strict": true`, aby wymusić odrzucenie błędnej specyfikacji kodem **HTTP 422**. |
| `POST /api/architectural/tree_support` | Body (`TreeSupportRequest`, opcjonalne): `project_name`, `roof_size_xy_mm`, `roof_thickness_mm`, `roof_z_mm`, `trunk_bases_xy`, `branch_targets_per_tree`, `branch_split_ratio_z`, `surface_pressure_kpa`, `material_id`, `model_scale`, `target_safety_factor`, `flat_top_roof`, `scale_model_mode`, `apply_to_state`, `stop_at_stage` | Generator podpory drzewiastej z 3D równowagi sił (`tree_statics`): buduje `BionicSpec` dachu i rozgałęzień w równowadze statycznej, zwraca audyt statyki oraz opcjonalnie ładuje wynik do aktywnego stanu (`apply_to_state=true`). |
| `POST /api/architectural/shell_formfind` | Body (metry obiektu): `ellipse: [a, b]` albo `outline`, `crown_z` albo `n0`, `thickness`, `q_uniform`, `eyes` (otwory z łukiem), `soil`, `model_scale`; `apply_to_state: true` robi z formy bieżący projekt (powłoka, obrzeże, łuki otworów, podpory, obciążenie całe i na połowach), `stop_at_stage` 1–4 | Powłoka z równowagi sił: `summary`, `primitive`. `summary.flattest` to zapas na wyboczenie w najpłaszczejszym miejscu ze wzoru (domyślnie beton długotrwale, potrzeba co najmniej 3), `summary.notices` mówi, gdy jest za mały. |
| `POST /api/audit/geometry` | — | Szuka dziur, których nie ma w projekcie, w płytach, powłokach i ścianach: `ok`, zdanie `pl` i `en`, szczegóły w `plate_continuity`. |

### C. Sterowanie 4-etapowym potokiem i automatyzacja

| Metoda i ścieżka | Body | Opis |
| :--- | :--- | :--- |
| `POST /api/pipeline/run` | `PipelineRunRequest` | **Główny punkt wejścia dla zewnętrznych programów** (szczegóły w sekcji 5). |
| `POST /api/stage/layout` | `{"spec"?: ..., "target_size_mm"?: [X,Y,Z], "uniform_scale"?: float, "preserve_bolt_holes": true}` | Etap 1: aktualizacja wymiarów/szkicu i opcjonalne przeskalowanie z zachowaniem średnic otworów. |
| `POST /api/stage/fem` | `Optional[BionicSpec]` | Etap 2: obliczenia Hex8 MES 3D i wygenerowanie podglądu wokseli naprężeń (`latest_fem_preview.ply`). |
| `POST /api/stage/mesh` | `Optional[BionicSpec]` | Etap 3: generacja siatki HD SDF + wycięcia B-Rep `manifold3d` (automatycznie uruchamia Etap 2, jeśli cache nieaktualny). |
| `POST /api/stage/print_prep` | `PrintPrepRequest`: `{"spec"?: ..., "split_for_bed": false, "add_dowel_pins": true, "printer_profile"?: "creality_k1", "split_style": "bio_wave_2d", "seam_clearance_mm"?: float, "stress_guided": true, "custom_cut_axis"?: "x"\|"y"\|"z", "custom_cut_offset_mm"?: float, "custom_cut_points"?: [[x,y,z],...], "auto_lay_flat": true}` | Etap 4: wielo-kryterialna analiza DfAM (stabilność/przewrócenie, pole styku, preferencja `-Z`, lokalizacja podpór, audyt `wall_audit` 3D EDT dla `nozzle_mm`), sprawdzenie stołu oraz opcjonalny bioniczny podział bryły (w tym cięcie własną płaszczyzną przez `custom_cut_axis`/`custom_cut_offset_mm` lub 3 punkty `custom_cut_points` nawet gdy model mieści się na stole, z `auto_lay_flat` i gniazdami pod kołki Ø4.2 mm). |
| `design_preferences.priorities` | lista z: `daylight`, `water_snow_runoff`, `easy_cleaning`, `simple_smooth`, `low_material` | opcjonalne cele użytkownika w `POST /api/ai/generate` i `/api/ai/start_job`; w `POST /api/ai/auto_generate` i `/refine_model` pole `priorities`. Domyślnie żaden. Kształt dobiera AI, zapis w projekcie: `design_priorities` |
| `design_preferences` (pozostałe pola) | np. `bio_pattern`, `construction_mode`, `bionic_flair`, `material` + `apply_material` | podaj **tylko to, co użytkownik wybrał sam**: AI dostaje to jako ustawienia do zachowania. Pominięte pole = AI dobiera je z opisu. Program zapamiętuje wybór w projekcie (`design_choices`) |
| `POST /api/sketch` | `{task, show}`: podgląd dróg sił (pomocniczy); zwraca `id`, `picture_url`, `variants` z plikami i `check_setup`. Schemat i przykład: `GET /api/sketch/schema` |
| `POST /api/sketch/{id}/use` | `{variant, how: grow \| body, changes, check}`: na życzenie użytkownika: generator rozwija szkic albo powstaje bryła robocza i idzie do kontroli |
| `POST /api/sketch/{id}/edit` | `{variant, edits: [...]}`: celowana poprawka w kilka sekund, siły liczą się od nowa. `op`: `remove`, `thickness` (`times`), `straight` (po `limbs`: numery z obrazu), `move` (`limb`, `point`, `by` albo `to`), `add` (`points`, nowe ramię, które niesie), `extra` (`points`, `diameter`, `name`: poręcz, rant, haczyk, bez sił w szkicu). Wynik to nowy szkic z jednym wariantem |
| `POST /api/sketch/beside` | szkic dla tych samych podpór i obciążeń obok wczytanej bryły, z różnicami |
| `POST /api/split/proposals` | `{"printer_profile"?, "split_style"?: "grown_calyx"}` → 1–3 układy miejsc cięcia: `layouts[]: {key, name, why, parts, plates, chosen, picture_url, places[]}`. Niczego nie dzieli. `places` podaj jako `cut_places` |
| `GET /api/split/progress?id=…&wait_s=20` | podział zaczęty przez `POST /api/stage/print_prep` z `"background": true`: `state` (`running`, `done`, `error`, `cancelled`, `gone`), `pl`/`en` co robi teraz, `steps`, `elapsed_s`. Gotowe części są w `GET /api/state` (`split_report`). To samo zlecenie wysłane drugi raz dostaje ten sam numer. `POST /api/split/cancel?id=…` przerywa |
| `GET /api/check/progress` | co kontrola teraz liczy, `partial` z naprężeniami, gdy wyboczenie lub drgania jeszcze się liczą; `POST /api/pipeline/cancel` przerywa i je zostawia |
| `POST /api/split/check` | multipart: `files` (po jednym STL/OBJ/GLB/3MF na część albo jeden plik ze wszystkimi, na swoich miejscach w modelu) + `request` JSON (`units`, `clearance_mm`, `bed_mm`, `names`, `assembly`, `seams`, `made_by`) | Sprawdza podział z własnego kodu tą samą kontrolą, co podziały BioTopu: szczelność, nachodzenie, prawdziwy luz, brakujący i dodany materiał, stół, składanie bez kolizji. Pokazuje części w oknie. |
| `GET/POST /api/plate_stress_map` | Query lub Body (`PlateStressMapRequest`): `cut_skylights=false`, `stress_threshold_mpa` (`float \| null`), `max_area_pct=25.0`, `recalculate=false` | Generuje/zwraca mapę naprężeń Von Misesa płyty od góry (`latest_plate_stress_top.png`, `latest_plate_stress_grid.json`, `png_base64`, `low_stress_area_pct`); z `cut_skylights=true` i `recalculate=true` włącza i przelicza wycinanie świetlików w strefach niskich naprężeń. |

### C2. Własna bryła, widok i karta koncepcji (v1.6)

| Metoda i ścieżka | Treść | Opis |
| :--- | :--- | :--- |
| `POST /api/body/import` | multipart: `file` (STL, OBJ, GLB, 3MF) albo `path`, `request` = JSON, `check` = JSON opcji `/api/final_check` albo `off`, `parts` (opcjonalnie osobne elementy) | Sprawdza bryłę zbudowaną poza programem tą samą kontrolą gotowej bryły i z tym samym werdyktem. |
| `GET /api/body/schema` | – | Schemat pola `request`, limity rozmiaru, lista materiałów. |
| `POST /api/view` | `{"mode": "stress", "camera": "iso", "section": "y", "split": true, "scale_figure": "human", "force_lines": true, "exploded": true, "capture": true}` | Ustawia widok w otwartym oknie. `skipped` mówi, czego ta bryła nie może pokazać i dlaczego. |
| `GET /api/view/snapshot?id=N` | – | Obraz tego widoku (`capture: true`), gdy otwarte okno go przyśle. |
| `POST /api/concept/start` | `{"title": {"pl": "...", "en": "..."}, "scope": "full" \| "simple", "author": "..."}` | Zaczyna procedurę projektową z bramkami. |
| `POST /api/concept/{id}/step` | multipart: `step`, `data` = JSON, `files` = obrazy, `skip` = powód | Przechodzi jedną bramkę albo mówi, czego brakuje; `next.send` to schemat następnego dowodu. |
| `GET /api/concept/{id}/card` | `?format=html\|json` | Karta koncepcji: jeden plik HTML (PL i EN) i te same dane w JSON. |

```bash
curl -s http://127.0.0.1:8080/api/body/import -F file=@lawka.stl -F 'request={
  "units": "m", "material": "gl24h", "expected_size": [1.6, 0.4, 0.45],
  "supports": [{"name": "lewa", "box": [[0, 0.05], [0, 0.4], [0, 0.01]]}, {"name": "prawa", "box": [[1.55, 1.6], [0, 0.4], [0, 0.01]], "fix": "yz"}],
  "surface_loads": [{"name": "ludzie", "total_n": 3000}, {"name": "poduszki", "kpa": 0.1, "permanent": true}]}' -F 'check={"h_mm": 8}'
```

- **Program nie zgaduje jednostek.** Miejsca podajesz w jednostkach i osiach pliku, siły w niutonach, ciśnienia w kPa. `expected_size` zatrzymuje kontrolę, gdy rozmiar różni się o ponad 2%.
- **Program nie zmienia bryły po cichu.** Bryła musi być szczelna i nie może zachodzić na siebie. Naprawy (`union`, `fill_holes`, `fix_normals`) dzieją się tylko na polecenie w polu `repair`; `body.operations` wymienia wszystko, co zrobiono.
- **`surface_loads`** działa na wierzch bryły, w każdej kolumnie raz. `permanent: true` (nawierzchnia, wyposażenie) działa w każdym przypadku i dokłada masę do drgań. To samo pole jest w `BionicSpec` jako `loads.surface_loads`; optymalizacja go nie widzi.
- **Kruche materiały** (`tension` w raporcie): beton, gips i geopolimer dostają największe rozciąganie główne, jego miejsce i udział bryły ponad naprężeniem rysującym. Werdykt od tego nie zależy.
- **Ścieżki na serwerze** (`path`) są czytane tylko z folderu roboczego programu i z folderów w `BIOTOPO_FILE_ROOTS`.
- **`check_status`** mówi osobno, czy kontrola się udała: `completed`, `failed` albo `not_requested`. `status: "ok"` znaczy tylko, że bryłę da się sprawdzić.
- **`load_cases`**: `full` wszędzie, `half_x-` i `half_x+` połowa długości, `half_y-` i `side_y+` jeden bok, `{"pattern": "point", "x": 0, "y": 0, "P": 1500}` sama siła w dół, bez stref, płyt i śniegu (ciężar własny zostaje). Obciążenie, którego nie ma w całości i we własnym kierunku w żadnym przypadku, daje werdykt `incomplete` i wpis w `loads_left_out`.
- **Przewrócenia i przesunięcia kontrola nie widzi**, bo podpory trzymają bryłę. Zapas 99 znaczy „99 albo więcej”.
- **Krok `check`** bierze bryłę sprawdzoną ostatnio w programie. Pole `checked` mówi którą i podaje klucze `biotop:...` do porównania; karta pokazuje rysunek tej bryły zrobiony przez program.
- Sprężenia, styków, śrub i docisku program nie liczy: policz je sam i podaj na karcie jako `source: "agent"`.

### D. AI, zadania asynchroniczne, krytyk i media referencyjne

| Metoda i ścieżka | Body / Parametry | Opis |
| :--- | :--- | :--- |
| `POST /api/ai/generate` *(alias `/api/generate_ai`)* | `{"prompt": "...", "provider": "heuristic_bionic", "model_name": null, "effort": "high", "stop_at_stage": 4, "refine": false, "reference_ids": [], "design_preferences": {...}}` | Jednoetapowe generowanie/modyfikacja modelu z promptu. |
| `POST /api/ai/start_job` | `StartAIJobRequest` (`prompt`, `provider`, `model_name`, `effort`, `max_iterations`, `force_full_iterations`, `refine`, `stop_at_stage`, `reference_ids`, `critic_provider`, `critic_model`, `architect_provider`, `architect_model`, `design_preferences`) | Uruchamia asynchroniczną pętlę `Wytwórz → Oceń → Popraw` w tle i zwraca `job_id`. |
| `GET /api/ai/job/{job_id}` | — | Zwraca status (`running`, `completed`, `failed`, `cancelled`, `awaiting_antigravity`), postęp i historię iteracji. |
| `POST /api/ai/job/{job_id}/cancel` | — | Żąda przerwania działającego zadania AI. |
| `POST /api/ai/upload_reference` | Multipart `file` (max 80 MB) | Wgrywa zdjęcie lub wideo referencyjne (z filmów ekstrahowane są klatki). |
| `GET /api/ai/references` | — | Lista ostatnich wgranych materiałów referencyjnych i ich `frame_urls`. |
| `POST /api/ai/refine_model` | `RefineModelRequest`: `{"refine_prompt": "...", "provider": "heuristic_bionic", "model_name": null, "effort": "high", "base_version_id": null, "manual_overrides": {...}, "strict": false, "stop_at_stage": 4, "mesh_quality": null, "lang": "pl"}` | Celowana modyfikacja aktualnego modelu z zachowaniem kontekstu: `manual_overrides` przyjmuje zarówno płaskie klucze, jak i zagnieżdżone ścieżki obiektu `BionicSpec`. Zwraca `applied_manual_overrides`, `ignored_manual_overrides` oraz `diff` (z `stroke_changes` i `zone_changes`); przy `strict=true` nieobsługiwane klucze zwracają błąd **HTTP 422**. |
| `POST /api/ai/critique` | `{"prompt": "...", "critic_provider": "claude_cli", "critic_model": null, "effort": "high", "reference_ids": [], "design_preferences": {...}}` | Ocena aktualnego modelu 4-rzutowego przez wskazanego Krytyka AI. |
| `POST /api/subscription_packet` | `{"prompt": "...", "refine": false, "model_name": null, "effort": "high", "max_iterations": 3, "reference_ids": [], "design_preferences": {...}}` | Buduje gotowy pakiet promptu do ręcznej wymiany przez zewnętrzny czat LLM. |
| `POST /api/ai/dispatch_antigravity` | `AntigravityDispatchRequest` (`prompt`, `model_name`, `effort`, `max_iterations`, `force_full_iterations`, `refine`, `reference_ids`, `critic_provider`, `critic_model`, `design_preferences`, `target_assistant`) | Zapisuje zadanie w skrzynce `workspace/ai_inbox/active_task.json` i `.md`. |
| `GET /api/ai/pending_task` | Query: `claim=false`, `assistant=null` | Odczytuje bieżące zadanie ze skrzynki; `claim=true` przełącza status `pending` → `in_progress`. |
| `POST /api/ai/complete_pending_task` | `{"status": "completed", "notes": "...", "critic_review": {...}, "assistant_name": null}` | Zamyka aktywne zadanie w skrzynce lub przekazuje ocenę Krytyka (`critic_review`). |
| `GET /api/ai/assistant/providers` | — | Zwraca listę dostawców Konwersacyjnego Asystenta Parametrów wraz ze statusem dostępności i modelem rozliczeń (`subscription`, `local`, `paid_api`, `offline`). |
| `POST /api/ai/assistant/chat` | `{"messages": [...], "lang": "pl", "provider": "claude_cli", "model": null, "effort": "low", "current_params": {...}}` | Wykonuje turę rozmowy dobierającą parametry konstrukcji (odpowiedź od razu albo `pending`, z automatycznym fallbackiem do `heuristic_assistant`). |
| `GET /api/ai/assistant/poll/{request_id}` | Query: `lang="pl"` | Pobiera wynik tury, która zwróciła `pending`. |

### D2. Uniwersalna wymiana danych z asystentami AI (`biotopo.ai_exchange.v1`)

| Metoda i ścieżka | Parametry / Body | Opis |
| :--- | :--- | :--- |
| `GET /llms.txt` | — | Zwięzła wizytówka tekstowa dla agentów AI (zawsze otwarta bez klucza API). |
| `GET /api/ai/exchange/manifest` | — | Maszynowy manifest JSON (`protocol`, endpointy, CLI, MCP, OpenClaw skill). |
| `GET /api/ai/exchange/bundle` | Query: `include_spec=true`, `render_preview=false`, `include_preview_base64=false`, `include_schema_summary=false`, `include_references=true` | Eksportuje pełny pakiet wymiany (stan, metryki MES/DfAM, walidacja, linki pobierania, opcjonalnie `spec`, `schema_summary` i PNG w `base64`). |
| `POST /api/ai/exchange/import` | `{"spec"?: ..., "patch"?: ..., "raw_text"?: ..., "assistant_name": "openclaw", "stop_at_stage": 4, "validate_only": false, "render_preview": true, "include_preview_base64": false, "complete_pending_task": false, "task_status": "completed", "notes": "", "critic_review"?: ...}` | Importuje pełny `BionicSpec`, chirurgiczny `patch` lub surowy tekst z blokiem JSON Markdown; z `validate_only=true` sprawdza bez mutacji stanu. |
| `POST /api/ai/exchange/task` | `AIExchangeTaskRequest` (`prompt`, `target_assistant="any"`, ...) | Zleca zadanie dowolnemu asystentowi AI (np. `openclaw`, `antigravity`). |
| `GET /api/ai/exchange/task` | Query: `claim=false`, `assistant=null` | Pobiera i opcjonalnie przejmuje zadanie ze współdzielonej skrzynki. |
| `POST /api/ai/exchange/task/complete` | `CompleteTaskRequest` | Zamyka zadanie w skrzynce w imieniu asystenta (`assistant_name`). |

### E. Podgląd, projekty, eksport CAD i zarządzanie serwerem

| Metoda i ścieżka | Opis |
| :--- | :--- |
| `GET/POST /api/preview_render` | Renderuje planszę 4 rzutów (`view="sheet"`) lub pojedynczy widok HD (`1920×1080+`, także z przezroczystym tłem). Dla `POST` przyjmuje body JSON (oraz parametry query): `view` (`"sheet" \| "iso" \| "top" \| "front" \| "side" \| "bottom" \| "custom"`), `width`, `height`, `azimuth_deg`, `elevation_deg`, `show_stress` (`true`), `transparent_bg` (`false`), `show_axes` (`true`), `show_title` (`false`), `include_zones` (`true`). Zwraca `preview_url`, `preview_path`, a przy nierozpoznanych kluczach w body JSON dołącza tablicę `warnings`. |
| `GET /api/download/skeleton_json` | Eksportuje plik JSON w formacie `biotopo.skeleton.v1` (`latest_skeleton.json`) zawierający spróbkowane krzywe szkieletu oraz zgrupowane węzły konstrukcji. |
| `GET /api/projects` | Lista zapisanych projektów `.biotop.json`. |
| `POST /api/projects/save` | Zapisuje aktywny (lub podany w body) projekt: `{"name": "Moj_Projekt", "spec"?: {...}}`. |
| `POST /api/projects/{project_id}/open` | Wczytuje zapisany projekt i uruchamia potok do zapisanego etapu. |
| `DELETE /api/projects/{project_id}` | Usuwa zapisany projekt z dysku serwera. |
| `GET /api/project/export_bundle` | Paczka `.biotop.zip`: projekt, pliki STL i reszta. Bryła z pliku jest w środku (`bodies/`). Sam `.biotop.json` ma tylko jej odcisk. |
| `POST /api/project/import_bundle` | multipart `file`: otwiera paczkę `.biotop.zip`, także na innym komputerze. Zła paczka to `422`, a obecny projekt zostaje bez zmian. |
| `POST /api/open_freecad?launch_gui=true` | Generuje pliki `.FCStd` i `_interfaces.step` (domyślnie `launch_gui=true`; w automatyzacji podaj `?launch_gui=false`). |
| `POST /api/open_blender?launch_gui=true` | Generuje scenę `.blend` (domyślnie `launch_gui=true`; w automatyzacji podaj `?launch_gui=false`). |
| `GET /api/download/{fmt}` | Pobiera gotowy plik binarny. Dozwolone wartości `fmt`: **`stl`**, **`obj`**, **`ply`**, **`step`**, **`step_body`**, **`blend`**, **`split_zip`**, **`formwork_zip`** (paczka formy 2-częściowej: `mold_half_A.stl`, `mold_half_B.stl`, `cast_part_reference.stl`, `instrukcja_zalewania.txt`), **`skeleton_json`**, **`wolff_json`**, **`field_npz`**, **`organ_recipe_zip`**, **`calibration_coupons_stl`**. |
| `GET /api/docs/user-manual` / `GET /api/docs/api-guide` / `GET /api/docs/ai-assistants` | Zwraca treść Markdown wbudowanej dokumentacji; opcjonalny parametr query `?lang=pl\|en` wybiera wersję polską (domyślnie) lub angielską. |
| `POST /api/server/shutdown` | Bezpiecznie zamyka proces serwera BIOTOP (`SIGTERM`). |

### F. Galeria Wariantów A/B/C (izolowane porównanie koncepcji)

| Metoda i ścieżka | Body | Opis |
| :--- | :--- | :--- |
| `POST /api/variants/generate` | `{"spec"?: BionicSpec, "variants"?: [...], "mesh_quality": "draft", "resolution_preset": "local_fast"}` | Generuje maksymalnie 3 izolowane warianty A/B/C (osobne szybkie przebiegi MES + SDF + PNG + STL) bez nadpisywania aktywnego `STATE`. Artefakty zapisywane są w `workspace/outputs/variants/var_<id>/` z automatyczną rotacją na dysku do ostatnich 10 paczek (`MAX_VARIANT_BATCHES_ON_DISK = 10`). |
| `GET /api/variants/latest` | — | Zwraca ostatnią wygenerowaną paczkę wariantów (`batch_id`, `elapsed_s`, `variants` z metrykami i adresami `preview_url` / `stl_url`). |
| `POST /api/variants/select` | `{"batch_id": "var_...", "variant_id": "A", "run_hd": true, "target_quality": "high"}` | Ładuje wybrany wariant do aktywnego `STATE` i opcjonalnie przelicza go w docelowej jakości HD do Etapu 4 (`exact_cad_booleans=true`). |

---

## 5. Jednoetapowy potok automatyzacji: `POST /api/pipeline/run`

Jeśli zewnętrzna aplikacja chce wykonać cały proces (od wczytania/wygenerowania modelu, przez korektę i skalowanie, aż po wyliczenie MES, podział na stół, render 4 rzutów i eksport CAD) **jednym żądaniem HTTP**, użyj `POST /api/pipeline/run`.

### Pola żądania (`PipelineRunRequest`)

| Pole | Typ | Domyślnie | Opis |
| :--- | :--- | :--- | :--- |
| `spec` | `BionicSpec \| null` | `null` | Pełna specyfikacja startowa (ma najwyższy priorytet). |
| `preset_id` | `string \| null` | `null` | ID wbudowanego presetu (np. `"femur_cantilever"`). |
| `prompt` | `string \| null` | `null` | Tekstowy opis projektu, jeśli nie podano `spec` ani `preset_id`. Jeśli nie podasz żadnego z trzech, potok operuje na aktywnym projekcie w pamięci serwera. |
| `provider` | `string` | `"heuristic_bionic"` | Dostawca AI dla `prompt`. |
| `model_name` | `string \| null` | `null` | Konkretny identyfikator modelu AI dla `prompt`. |
| `effort` | `string` | `"high"` | Poziom myślenia AI (`"low" \| "medium" \| "high" \| "xhigh" \| "max"`). |
| `refine` | `bool` | `false` | Jeśli `true`, modyfikuje aktualny model zamiast budować od zera. |
| `reference_ids` | `string[]` | `[]` | Lista ID wgranych referencji foto/wideo. |
| `design_preferences` | `object \| null` | `null` | Preferencje konstrukcyjne przekazywane do routera AI. |
| `patch` | `object \| null` | `null` | Częściowa aktualizacja nakładana na bazowy `spec` (obsługuje też `upsert_zones`, `upsert_strokes`, `remove_zones`, `remove_strokes`). |
| `target_size_mm` | `[X, Y, Z] \| null` | `null` | Docelowe wymiary gabarytu w mm. |
| `uniform_scale` | `float \| null` | `null` | Jednolity mnożnik skali (alternatywa dla `target_size_mm`). |
| `preserve_bolt_holes` | `bool` | `true` | Zachowuje średnice otworów śrubowych podczas skalowania. |
| `stop_at_stage` | `int (1..4)` | `4` | Etap końcowy wykonania (`1`=Layout, `2`=MES, `3`=Siatka HD, `4`=DfAM/Podział). |
| `printer_profile` | `string \| null` | `null` | Profil drukarki (np. `"creality_k1"`, `"bambu_x1c"`, `"prusa_xl"`). |
| `split_for_bed` | `bool` | `false` | Czy automatycznie ciąć model na części pod stół drukarki w Etapie 4. |
| `add_dowel_pins` | `bool` | `true` | Czy wycinać gniazda pod kołki `Ø4.2 mm` podczas podziału. Co do nich włożyć, podaje `split_report.dowels` (liczba, średnica, długość, zmierzone w gotowych częściach), kroki składania i instrukcja. |
| `split_style` | `string` | `"bio_wave_2d"` | Styl szwu bionicznego podziału: `"grown_bud" \| "grown_liana" \| "grown_calyx" \| "grown_smooth" \| "grown_suture"` (these four only with `split_mode`) \| `"bio_wave_2d" \| "organic_dovetail" \| "cranial_suture" \| "scarf_wave" \| "flat" \| "voussoir_wedge" \| "osteomorphic_tia" \| "tapered_dovetail" \| "branch_bayonet" \| "condyle_tendon" \| "locking_suture"`. |
| `split_mode` | `string?` | `null` | 1.6: `"auto"` tnie i łączy każdą gałąź osobno i uzasadnia każdy szew; `"manual"` daje `split_style` wszędzie; `"mix"` rozdziela `mix_styles`. `null` zostawia podział z 1.5. Gdy łączenie nie pasuje: HTTP 422 z `{pl, en, code, suggest}`. |
| (result) `assembly_plan[].motion` | `object?` | – | Way in along a screw, an arc or straight from the side: `{kind: "screw"\|"arc"\|"straight", direction, axis, axis_point_mm, lead_mm\|radius_mm, travel_mm, seat_mm, reach_mm}`; the part leaves along `axis`, turning by the right-hand rule. `twist` stays for the bayonet. |
| `mix_styles` | `string[]?` | `null` | Łączenia dla `"mix"`, co najmniej dwa. |
| `allow_substitute` | `bool` | `false` | `manual` / `mix`: łączenie na klej dobrane przez program tam, gdzie wybrane nie pasuje, zamiast odmowy. Takie szwy mają `substituted: true`. Działa też dla łączenia wybranego w `cut_places`. |
| `swell_seams` | `bool` | `false` | Gałęzie trochę grubsze przy szwach; ile materiału doszło, mówi `notices` (`swollen`). Tylko `POST /api/stage/print_prep`. |
| `cut_places` | `object[]?` | `null` | Cięcia w poprzek wskazanych gałęzi zamiast cięć programu: `[{point_mm: [x,y,z], normal?: [x,y,z], joint?: "auto"\|"grown_bud"\|"grown_liana"\|"grown_calyx"\|"grown_smooth"\|"grown_suture"\|"bio_wave_2d"\|"flat", clearance_mm?, look?: "visible"\|"hidden", slide_direction?: [x,y,z]}]`. Gałąź trzymana z dwóch stron potrzebuje dwóch punktów. Gdy wybrano łączenie na klik, a punkt się nie nadaje, program bierze najbliższe dobre miejsce na tej samej gałęzi (`cut_diagnostics[].moved_mm`, `moved_to_mm`, uwaga `place_moved`). Tylko `POST /api/stage/print_prep`. |
| `allow_deviations` | `bool` | `false` | Bez `split_mode`, style samoklinujące: oddaj części także wtedy, gdy nie mieszczą się na stole, dochodzi ponad 5% materiału albo nie dają się złożyć. |
| `seam_clearance_mm` | `float? (0.0..0.6)` | `null` | Jeden luz dla wszystkich szwów [mm]. Bez niego: kalibracja drukarki, a gdy jej nie ma, `0.10` w łączeniach `grown_*` i `0.20` w pozostałych oraz w podziale jednym stylem. Raport podaje luz przy każdym szwie (`seams[].clearance_mm`) i razem (`seam_gaps`). `0.10` pochodzi z jednej próby: PLA, szwy ok. 10 mm. |
| `seam_look` | `"visible" \| "hidden"` | `"visible"` | `hidden`: płatki `grown_bud`, `grown_liana` i `grown_calyx` zostają w środku, na zewnątrz jedna spokojna linia, zaczep słabszy. Gdzie się nie da, szew zostaje widoczny, a powód jest w `seams[].visible_because`. Tylko `POST /api/stage/print_prep`. |
| `bone_core` | `bool \| object?` | `null` | Środek jak w kości w częściach do druku. `true` albo `{strength: 0..1 (0 lżej, 1 mocniej; 0.5), cortical_shell_mm?, trabecular_porosity? (0.1..0.8), trabecular_scale_mm?}`. Bez `split_for_bed` cała bryła zostaje jedną częścią. Druk ze 100% wypełnienia, w ułożeniu z pliku. Pliki STL leżą wtedy jak na stole, a `parts[].in_place_url` ma pełny kształt na miejscu w modelu. Masa, źródło naprężeń (`stress`), powody (`parts[].why`) i otwory odpływowe: `split_report.bone_core`. |
| `stress_guided` | `bool` | `true` | Czy przesuwać płaszczyznę cięcia w strefy niższych naprężeń MES (`latest_stress.ply`). |
| `render_preview` | `bool` | `false` | Czy wyrenderować planszę 4-rzutową PNG po zakończeniu. |
| `include_zones` | `bool` | `true` | Czy rysować strefy brzegowe na podglądzie 4-rzutowym. |
| `provider_label` | `string \| null` | `null` | Własna etykieta źródła wyświetlana w historii UI. |
| `export_freecad` | `bool` | `false` | Czy dodatkowo wyeksportować `.FCStd` i `.STEP`. |
| `export_blender` | `bool` | `false` | Czy dodatkowo wyeksportować `.blend`. |
| `include_full_state` | `bool` | `false` | Jeśli `true`, dołącza cały obiekt `_state_response()` w polu `state`. |

**Kielich na klik (v1.8.1).** `split_style: "grown_calyx"` albo `"grown_smooth"` (bez progu na skórze) z `split_mode: "manual"`: klin 4°, wciskany prosto. Wciskaj do drugiego kliknięcia. Po pierwszym można jeszcze rozłączyć, po drugim trzyma na stałe. Dowolny pełny przekrój od 9 mm (okrągły pręt od 14 mm, gładki o 4 mm więcej), także kilka gałęzi w jednym cięciu. Klika na gałęziach, nogach i grubszych belkach. Cienkie blaty i płyty wychodzą zwykle na klej; przy każdym szwie program mówi, dlaczego. Okrągłe ok. 19–27 mm wydrukowano, inne są policzone. Odpowiedź w `split_report.seams[]`: `glue` (`drop` = na sucho, kropla przy dużej sile; `full` = sklej całość), `dots` (kropki pary), `grown: {clicks, clicks_not_because, clicks_if, shape, printed, push_n, how_to_push, glue_cm2, glue_times, deeper_mm, press_limit_n}`. Droga krok po kroku: [`INSTRUKCJA_ASYSTENTOW_AI.md`](INSTRUKCJA_ASYSTENTOW_AI.md), „Podziel na części i połącz Kielichem”.

### Struktura odpowiedzi
```json
{
  "status": "ok",
  "project_name": "Moj_Wspornik",
  "state_version": 12,
  "active_stage": 4,
  "stage_status": {"layout": "ready", "fem": "ready", "mesh": "ready", "print_prep": "ready"},
  "stage_timings": {"layout": 0.01, "fem": 2.1, "mesh": 6.4, "print_prep": 0.4},
  "validation": {"ok": true, "is_valid": true, "errors": [], "warnings": [], "metrics": {...}, "formatted": "...", "notices": []},
  "notices": [{"code": "voxel_size_raised", "level": "warning", "pl": "...", "en": "..."}],
  "solver_meta": {"safety_factor": 2.41, "max_von_mises_mpa": 18.2, "faces": 42180, "...": "..."},
  "print_report": {
    "is_watertight": true,
    "volume_cm3": 24.5,
    "selected_mass_g": 28.2,
    "nozzle_mm": 0.4,
    "min_wall_target_mm": 1.2,
    "measured_min_wall_mm": 1.65,
    "thin_wall_pct": 0.0,
    "wall_thickness_ok": true,
    "wall_audit": {
      "nozzle_mm": 0.4,
      "min_wall_target_mm": 1.2,
      "measured_min_wall_mm": 1.65,
      "median_wall_mm": 2.4,
      "thin_wall_pct": 0.0,
      "wall_thickness_ok": true,
      "status_label": "OK (drukowalne)",
      "source": "voxel_edt_3d"
    },
    "...": "..."
  },
  "bed_fit": {
    "fits_on_bed": true,
    "fits_without_rotation": true,
    "recommended_rotation_z_deg": 0.0,
    "recommended_rotation_xyz_deg": [0.0, 0.0, 0.0],
    "...": "..."
  },
  "split_report": {
    "parts_count": 2,
    "split_style": "bio_wave_2d",
    "seam_clearance_mm": 0.2,
    "stress_guided_used": true,
    "cut_diagnostics": [
      {"axis": "X", "nominal_mm": 0.0, "chosen_mm": -6.5, "shift_mm": -6.5, "stress_guided_applied": true}
    ],
    "zip_url": "/outputs/latest_split_parts.zip",
    "parts": ["..."]
  },
  "preview": {"preview_path": "...", "preview_url": "/outputs/renders/preview_latest.png?v=...", "is_blueprint": false},
  "exports": {},
  "downloads": {
    "stl": "/api/download/stl",
    "obj": "/api/download/obj",
    "ply": "/api/download/ply",
    "step": "/api/download/step",
    "blend": "/api/download/blend",
    "split_zip": null
  },
  "spec": { "...": "..." }
}
```

**`notices`: przeczytaj, zanim zaufasz wynikowi.** Każdy wpis `{code, level, pl, en}` mówi, co program zrobił inaczej, niż kazał spec (`level: "warning"`), albo co warto wiedzieć (`"info"`). Pochodzą z walidatora, gotowej bryły, jej sprawdzenia i podziału na prefabrykaty; zwracają je `/api/state`, `/api/pipeline/run`, `/api/ai/validate_spec`, `/api/final_check` i narzędzia MCP. Uwaga nigdy nie zmienia werdyktu. Częste kody: `unknown_fields`, `cutout_removed_nothing`, `keep_out_removed_nothing`, `voxel_size_raised`, `plate_thickness_differs`, `deflection_over_limit` (powyżej L/250), `half_load_not_checked` (policzono tylko pełne obciążenie; `fix` dokłada połowy), `load_stays_for_months` (ciężar na miesiące), `hole_not_in_design` (dziura w płycie, powłoce albo ścianie, której nie ma w projekcie), `wall_under_three_elements`, `part_over_transport_size`, `part_falls_apart`, `precast_settings_unused`, `fenestration_beso_not_built`, `strength_not_checked`. Gdy sprawę rozstrzyga ponowna kontrola, wpis (i werdykt) ma też `call` z jej opcjami.

**Czy gotowa bryła jest sprawdzana?** Forma zrobiona albo poprawiona przez AI jest sprawdzana zaraz po zbudowaniu, bez względu na `optimizer.final_check` w jej JSON-ie. Zmienia to tylko użytkownik: `POST /api/final_check/config` `{"final_check": "off" | "auto"}`; wybór zapisuje się w projekcie (`optimizer.final_check_by_user`). Dopóki bryły nie sprawdzono, `solver_meta` ma `strength_checked: false`, nie ma `safety_factor`, a `strength_target_met` to `null`; zgrubny szacunek optymalizacji stoi w `safety_factor_coarse`. Uruchom `POST /api/final_check`. Zmienna `BIOTOPO_FINAL_CHECK=off` wyłącza automatyczną kontrolę na wolnym serwerze.

---

## 6. Schemat danych `BionicSpec` i częściowe aktualizacje (`patch_spec`)

### Układ współrzędnych (krytyczna zasada!)
- Jednostki to **milimetry modelu (`mm`)**.
- Początek układu **`(0, 0, 0)` leży zawsze w środku `bounding_box_mm = [bx, by, bz]`**.
- Wszystkie punkty stref i krzywych muszą mieścić się w granicach `x ∈ [-bx/2, bx/2]`, `y ∈ [-by/2, by/2]`, `z ∈ [-bz/2, bz/2]`.

### Główne pola `BionicSpec`

1. **`zones` (`FunctionalZone[]`)** — strefy funkcjonalne:
   - `role`: `"anchor"` (stała podpora), `"ground_contact"` (stopa styku z podłożem), `"load"` (strefa przyłożenia siły `force_vector: [Fx, Fy, Fz]` w N), `"keep_out"` (strefa bez materiału), `"solid_body"` (bryła pomocnicza), `"room_cavity"` (wnętrze w architekturze), `"opening"` (drzwi/okno/świetlik).
   - `shape`: `"cylinder"`, `"sphere"`, `"box"`, `"dome"`, `"ellipsoid"`.
   - Uwaga dla `box` / `dome` / `ellipsoid`: `radius` = połowa szerokości w osi `X`, `hole_radius` = połowa rozmiaru w osi `Y`, `height` = pełna wysokość w osi `Z` (`rounded_mm` zaokrągla krawędzie bryły `box`). Dla `cylinder`: `radius` = promień zewnętrzny, `hole_radius` = promień otworu pod śrubę (`0` = pełny walec), `axis` in `"x" | "y" | "z"`.
   - `add_solid_boss`: `Optional[bool]` (`null` = zachowanie domyślne; `false` = czyste obciążenie powierzchniowe dla `role == "load"` bez dodawania wystającego klocka).
   - `preserve_exact_thickness`: `bool` (`false` domyślnie) — dla `role == "solid_body"` zachowuje dokładną zadaną grubość bez organicznego pogrubiania i wygładzania.

2. **`strokes` (`OrganicStroke[]`)** — płynne krzywe 3D (szczególnie dla `organic_sculpt`):
   - `kind`: `"spine"` (gałąź/ramię/noga), `"plate"` (muszla/panel/blat o spłaszczeniu `flatten_z`), `"ring"` (pierścień/oczko/nadkole — `points: [[cx, cy, cz]]` lub `[[cx, cy, cz], [nx, ny, nz]]`), `"cutout"` (gładkie wycięcie).
   - `flat_top`: `bool` (`false` domyślnie) — dla `kind == "plate"` przycina górną powierzchnię dokładnie do płaskiej płaszczyzny bez falowania kapsuł ani wybrzuszeń od żeber.
   - `surface_pressure_kpa`: `float` (`0.0..5000.0`, domyślnie `0.0`) — rozłożone ciśnienie powierzchniowe `[kPa]` przykładane bezpośrednio do płyt `plate` bez tworzenia brył `boss`.
   - `mode_hint`: opcjonalne (`null` domyślnie) lokalne nadpisanie formy konstrukcyjnej dla strefy tej krzywej — jeden z 10 bazowych trybów (`"solid_shell" | "openwork_lattice" | "skeletal_truss" | "exoskeleton_ribs" | "double_skin" | "hyper_spatial" | "graded_cellular" | "geodesic_diagrid" | "ribbed_monocoque" | "tension_membrane"`), np. `"solid_shell"` dla siedziska, `"geodesic_diagrid"` dla oparcia, `"skeletal_truss"` dla nóg.

3. **`bionic` (`BionicParameters`)**:
   - `archetype`: `"mechanical_bracket" | "bionic_architecture" | "botanical_column" | "organic_sculpt"`
   - `construction_mode`: `"solid_shell" | "openwork_lattice" | "skeletal_truss" | "exoskeleton_ribs" | "double_skin" | "hyper_spatial" | "graded_cellular" | "geodesic_diagrid" | "ribbed_monocoque" | "tension_membrane" | "auto_supreme" | "hybrid_mix"`
   - `construction_modes_mix`: lista bazowych trybów konstrukcji do strefowego mieszania wg naprężeń MES i geometrii (dla `hybrid_mix` / `auto_supreme`)
   - `bio_pattern`: `"solid" | "plant_venation" | "arboreal_canopy" | "trabecular_bone" | "voronoi_truss" | "gyroid" | "schwarz_p" | "bamboo_nodes" | "honeycomb_diatom" | "nautilus_spiral" | "euplectella_glass" | "bouligand_helicoid" | "auto_supreme" | "hybrid_mix"`
   - `bio_patterns_mix`: lista wzorców przy `bio_pattern == "hybrid_mix"`
   - `spatial_freedom`: `0.0..1.0`
   - `bionic_flair`: `0.0..1.0` (domyślnie `0.55`; poziom ekspresji rzeźbiarskiej i fantazji architektonicznej AI: `0.0` = powściągliwy CAD, `1.0` = awangarda organiczna)
   - `material_purpose`: `0.0..1.0` albo `null` (domyślnie; `0.0` = oszczędnie, `0.5`/`null` = jak zwykle, `1.0` = hojnie dla wygody i wyglądu). Wysłane samo w poprawce (`{"bionic": {"material_purpose": 1}}`) przelicza grubości otwartego projektu; pole `purpose_base` prowadzi program, nie wpisuj go
   - `volume_fraction`: `0.05..0.90` (`force_form`: `0.01..0.90`)
   - `cortical_shell_mm`: `0.4..200.0`, `organic_blend_radius`: `1.5..250.0`, `smoothing_iterations`: `0..30`, `simp_iterations`: `5..80`
   - `trabecular_scale_mm`: `2.0..500.0`
   - `trabecular_porosity`: `0.0..0.85`
   - `mesh_quality`: `"draft" | "standard" | "high" | "ultra"`
   - `hardware_profile`: `"local_fast" | "local_rtx3060" | "high_end_workstation"`
   - `exact_cad_booleans`: `bool`, `flat_base_cut`: `bool`, `hollow_wall_mm`: `0.0..200.0`
   - `clip_to_bounding_box`: `bool` (`false` domyślnie) — twardo przycina końcową geometrię SDF do obrysu `bounding_box_mm`.
   - `scale_model_mode`: `bool` (`false` domyślnie) — tryb makiety automatycznie pogrubiający elementy cieńsze od minimum dyszy wraz z raportem wymiarów w skali `1:1`.
   - `fenestration_max_area_pct`: `0.0..75.0` (domyślnie `25.0`) — maksymalny procent powierzchni płyty wycinany przez świetliki / fenestrację.
   - `fenestration_stress_threshold_mpa`: `Optional[float]` (`null` domyślnie) — opcjonalny próg naprężeń Von Misesa `[MPa]`, poniżej którego w płycie wycinane są świetliki.
   - `nozzle_mm`: `0.15..2.0` (domyślnie `0.4`; średnica dyszy FDM dla twardego audytu minimalnej grubości ścianek DfAM 3D EDT)
   - `min_wall_mm`: `Optional[float]` (`0.4..20.0`, domyślnie `null`; jawny próg min. grubości ścianki — przy `null` wyliczany z `nozzle_mm` i `print_material`)
   - `printer_profile` / `printer_bed_mm`: `[X, Y, Z]`
   - `formwork` (`FormworkSettings`): opcjonalny moduł struktur szalunkowych i form odlewniczych (`enabled`: `bool`, `mode`: `"stay_in_place" | "peel_away" | "removable_mold" | "open_top"`, `fill_material`: np. `"epoxy_resin" | "pu_foam_structural" | "uhpc_concrete"`, `reinforcement`: np. `"chopped_carbon_fiber" | "basalt_fiber" | "carbon_rods" | "steel_rebar"`, `reinforcement_pct`: `0..55`, `wall_mm`, `auto_wall_thickness`, `dimension_reference`: `"outer" | "inner"`, `pour_axis`: `"+z" | "-z" | "+x" | "-x" | "+y" | "-y"`, `pour_port_mm`, `add_pour_funnel`, `vent_hole_mm`, `num_vents`, `auto_adjust_ports_for_flow`: `bool` — automatyczne poszerzanie wlewu i odpowietrzników pod reologię wypełnienia, `internal_ties`, `inner_grip`, `rebar_channels`, `rebar_diameter_mm`, `mold_style`: `"contoured" | "block"`, `mold_wall_mm`, `parting_clearance_mm`, `use_composite_in_fem`).

4. **`material` i `print_material`**: `"pla"`, `"petg"`, `"asa"`, `"pa_cf"`, `"tpu"`, `"resin_tough"`, `"pa12_sls"`, `"alsi10mg"`, `"ti64"`, `"ss316l"`, `"concrete_3dp"`, `"concrete"`, `"reinforced_concrete"`, `"gypsum"`, `"geopolymer"`, `"wood_composite"`.

5. **`loads` (`LoadSettings`)**: `gravity_g`, `gravity_dir`, `dynamic_factor`, `snow_kpa`, `wind_kpa`, `wind_dir_deg`, `load_combination` (`"simultaneous" | "separate"`), `primary_load_mode` (`"auto" | "custom"`), `primary_load_dir`, `model_scale`, `include_self_weight`, `self_weight_factor`, `live_load_mass_kg`, `gravity_scales_live_load`.

6. **`optimizer` (`OptimizerSettings`)**: `method` (`"simp" | "stress_constrained" | "bone_remodeling" | "sko_tree" | "auto_supreme" | "hybrid_mix" | "force_form"`), `methods_mix`, `max_iterations` (`10..200`), `penal` (`1.0..5.0`), `filter_radius_mm`, `rib_side` (`"outside" | "inside"`), `target_safety_factor` (`1.0..10.0`), `stress_limit_mpa`, `symmetry` (`List[Literal["x", "y", "z"]]` — opcjonalne osie symetrii lustrzanej nakładane na pola gęstości i wrażliwości podczas optymalizacji MES).

### Chirurgiczna poprawka przez `patch_spec` (lub `patch` w `/api/pipeline/run`)

Zamiast wysyłać od nowa całą listę stref/krzywych, możesz użyć kluczy `upsert_zones`, `remove_zones`, `upsert_strokes`, `remove_strokes` (dopasowanie po polu `name`):

```json
{
  "bionic": {"bio_pattern": "voronoi_truss", "mesh_quality": "standard"},
  "upsert_zones": [
    {"name": "ucho_obciazenia_M6", "force_vector": [0.0, 0.0, -450.0]}
  ],
  "remove_strokes": ["stare_zebro"]
}
```

> Bieżący schemat prosto z uruchomionego serwera zawsze sprawdzisz wywołując `GET /api/schema` lub `GET /api/catalog`.

---

## 7. Oficjalny Python SDK (`biotopo.client.BiotopoClient`)

Plik [`biotopo/client.py`](../biotopo/client.py) nie importuje ciężkich bibliotek obliczeniowych (`numpy`, `scipy`, `trimesh`) — wymaga jedynie Pythona 3 i `httpx`. Możesz go importować bezpośrednio z projektu albo skopiować jako pojedynczy moduł do zewnętrznej aplikacji.

### Wyjątki SDK
- `BiotopoError` (klasa bazowa)
- `BiotopoConnectionError` (brak połączenia z serwerem)
- `BiotopoTimeoutError` (przekroczony limit czasu żądania / zadania)
- `BiotopoAPIError` (błąd HTTP 4xx/5xx — posiada pola `.status_code`, `.detail`, `.response_text`)

### Szybki przykład użycia
```python
from biotopo import BiotopoClient, BiotopoAPIError

with BiotopoClient("http://127.0.0.1:8080", api_key=None) as client:
    print("Health:", client.health())

    # 1. Załaduj preset, przeskaluj do 160x50x80 mm i przelicz całość
    res = client.run_pipeline(
        preset_id="femur_cantilever",
        target_size_mm=(160.0, 50.0, 80.0),
        patch={"bionic": {"mesh_quality": "standard"}},
        stop_at_stage=4,
        render_preview=True,
    )
    print("SF:", res["solver_meta"]["safety_factor"])

    # 2. Pobierz pliki wynikowe
    client.download_file("stl", "wspornik.stl")
    client.render_preview(save_to="rzuty_4x.png")
```

### Zestawienie głównych metod `BiotopoClient`
- **Diagnostyka & Katalogi:** `health()`, `wait_until_ready()`, `get_version()`, `get_activity()`, `get_state()`, `get_spec()`, `get_schema()`, `get_catalog()`.
- **Specyfikacja:** `load_preset()`, `validate_spec()`, `apply_spec()`, `update_spec()`, `patch_spec()`.
- **Potok:** `run_layout()`, `run_fem()`, `run_mesh()`, `run_print_prep()`, `run_stage()`, `run_pipeline()`.
- **AI & Media:** `generate_ai()`, `start_ai_job()`, `get_ai_job()`, `wait_for_ai_job()`, `cancel_ai_job()`, `upload_reference()`, `list_references()`, `critique_current_model()`, `dispatch_antigravity()`, `get_pending_task(claim=..., assistant=...)`, `complete_pending_task()`.
- **AI Exchange (`biotopo.ai_exchange.v1`):** `get_exchange_manifest()`, `export_exchange_bundle()`, `import_exchange_bundle()`, `dispatch_exchange_task()`, `get_exchange_task()`, `complete_exchange_task()`.
- **Podgląd, Projekty, Eksport:** `render_preview(save_to=...)`, `list_projects()`, `save_project()`, `open_project()`, `delete_project()`, `export_freecad()`, `export_blender()`, `download_bytes(fmt)`, `download_file(fmt, dest_path)`, `shutdown_server()`.

Gotowe skrypty startowe znajdują się w [`examples/api_quickstart.py`](../examples/api_quickstart.py) oraz [`examples/api_custom_bracket.py`](../examples/api_custom_bracket.py).

---

## 8. Zdalny klient CLI (`./biotop_cli.sh` / `python -m biotopo.cli`)

Zdalny klient CLI pozwala obsługiwać działający serwer BIOTOP z terminala, skryptów powłoki oraz systemów CI/CD. Dodanie flagi `--json` zwraca czysty, parsowalny JSON na `stdout`.

```bash
# Sprawdzenie statusu i listy presetów
./biotop_cli.sh health
./biotop_cli.sh presets --json

# Walidacja własnego pliku BionicSpec
./biotop_cli.sh validate moj_spec.json

# Jednoetapowe wykonanie: preset + zmiana rozmiaru + render + eksport
./biotop_cli.sh run --preset femur_cantilever --size 160 50 80 --stage 4 --preview
./biotop_cli.sh download stl ./wynik.stl

# Etap 4 z podziałem pod stół drukarki i pobraniem paczki ZIP
./biotop_cli.sh stage 4 --printer bambu_x1c --split
./biotop_cli.sh download split_zip ./czesci.zip

# Asynchroniczne zadanie AI z oczekiwaniem na wynik
./biotop_cli.sh job start "Wspornik z PETG na 300 N" --provider heuristic_bionic --wait

# Wymiana danych z asystentami AI (OpenClaw / agenty zewnętrzne)
./biotop_cli.sh exchange manifest --json
./biotop_cli.sh exchange export --preview --with-schema --out ./pakiet.biotop-exchange.json
./biotop_cli.sh exchange import ./odpowiedz_ai.json --assistant openclaw --stage 4
./biotop_cli.sh exchange task-get --claim --assistant openclaw --json
./biotop_cli.sh exchange task-complete --assistant openclaw --notes "Zoptymalizowano"
./biotop_cli.sh activity

# Zmienne środowiskowe:
BIOTOPO_STUDIO_URL="http://127.0.0.1:8080" BIOTOPO_API_KEY="tajny" ./biotop_cli.sh spec --json
```

---

## 9. Serwer MCP (`biotopo-studio`) dla agentów AI

BIOTOP zawiera serwer **Model Context Protocol (`stdio`)** w [`biotopo/mcp_server.py`](../biotopo/mcp_server.py), który komunikuje się z uruchomionym backendem przez `BIOTOPO_STUDIO_URL` (domyślnie `http://127.0.0.1:8080`) i obsługuje `BIOTOPO_API_KEY`.

### Przykładowa konfiguracja klienta MCP (`mcpServers`)
```json
{
  "mcpServers": {
    "biotopo-studio": {
      "command": "<BIOTOPO_DIR>/.venv/bin/python",
      "args": ["-m", "biotopo.mcp_server"],
      "env": {
        "BIOTOPO_STUDIO_URL": "http://127.0.0.1:8080"
      }
    }
  }
}
```

### Dostępne narzędzia MCP (39 narzędzi, najczęściej używane)

0. `biotopo_build_form` — **główna droga**: pełny projekt (`project`) albo poprawka (`changes`) → generator → obraz, uwagi i plik STL. Przed nim `biotopo_get_design_knowledge(task)`, po nim `biotopo_final_check`; `biotopo_check_progress` śledzi albo przerywa kontrolę. Pomocniczo `biotopo_force_sketch`: podgląd dróg sił.
1. `biotopo_get_spec_schema` — schemat `BionicSpec` w skrócie, materiały, drukarki, presety i stan skrzynki zadań. `part="strokes"` (albo inna część) daje jej pełny schemat, `part="guidelines"` polecenie projektowe, `part="all"` całość (ok. 100 tys. znaków).
2. `biotopo_get_state` — zwięzły lub pełny stan projektu w Studio.
3. `biotopo_get_pending_task` — pobiera zlecenie wysłane z Web UI do Antigravity.
4. `biotopo_complete_pending_task` — oznacza zadanie ze skrzynki jako ukończone.
5. `biotopo_submit_critic_review` — zapisuje ustrukturyzowaną ocenę Krytyka (`score_0_10`, `approved`, `defects`, `concrete_fix_instructions`).
6. `biotopo_critique_current_model` — wywołuje zewnętrznego Krytyka na aktualnym modelu.
7. `biotopo_list_references` — lista wgranych zdjęć i klatek wideo.
8. `biotopo_export_exchange_bundle` — eksportuje ustandaryzowany pakiet wymiany AI (`biotopo.ai_exchange.v1`) ze stanem, metrykami, walidacją i referencjami.
9. `biotopo_validate_spec` — szybki pre-flight modelu JSON przed uruchomieniem MES.
10. `biotopo_apply_spec` — wysyła pełny `BionicSpec` i uruchamia etapy `1..stop_at_stage`.
11. `biotopo_patch_spec` — chirurgiczna modyfikacja aktywnego modelu (`upsert_strokes`, `upsert_zones`, itd.); zwraca dodatkowo `preflight_validation` (`is_valid`, `errors`, `warnings`).
12. `biotopo_render_preview` — renderuje obraz 4-rzutowy PNG i zwraca go bezpośrednio agentowi do analizy wizualnej.
13. `biotopo_run_iterative_job` — uruchamia pętlę `Wytwórz → Oceń → Popraw` na wybranym dostawcy w Studio.
14. `biotopo_load_preset` — ładuje wybrany preset do etapu `1..4`.
15. `biotopo_scale_layout` — skaluje model w Etapie 1 z zachowaniem średnic otworów śrubowych.
16. `biotopo_run_stage` — uruchamia wybrany etap `1..4`; dla `stage=4` obsługuje opcjonalny podział pod stół (`split_for_bed`, `add_dowel_pins`, `printer_profile`, `split_mode` = `"auto" | "manual" | "mix"`, `mix_styles`, `allow_substitute`, `split_style` = `"bio_wave_2d" | "organic_dovetail" | "cranial_suture" | "scarf_wave" | "flat"`, `seam_clearance_mm` (bez liczby dobiera program), `seam_look` = `"visible" | "hidden"`, `bone_core` = `true | {strength, ...}`, `stress_guided` = `True`).
17. `biotopo_export_cad` — eksportuje do FreeCAD (`.FCStd`/`.STEP`) lub Blendera (`.blend`).
18. `biotopo_get_design_knowledge` — metoda, procedura i karty wiedzy do zadania.
19. `biotopo_final_check` — kontrola gotowej bryły bieżącego modelu.
20. `biotopo_check_body` — ta sama kontrola dla bryły z własnego kodu (ścieżka pliku, podpory, siły).
21. `biotopo_show_view` — ustawia widok w otwartym oknie i oddaje jego obraz.
22. `biotopo_propose_cuts` — gdzie program podzieliłby bryłę i dlaczego, z obrazem, zanim cokolwiek podzieli.
22. `biotopo_split_progress` — wynik albo postęp podziału zaczętego przez `biotopo_run_stage(4, ...)`; `cancel=true` przerywa.
22. `biotopo_check_split` — sprawdza części podzielone Twoim kodem na tle otwartej bryły.
23. `biotopo_strengthen` — rundy, w których program sam pogrubia najsłabsze części, odchudza te z dużym nadmiarem i liczy znowu; zostaje najlepsza bryła (`POST /api/rounds`).
23. `biotopo_concept_start`, `biotopo_concept_step` — procedura projektowa z bramkami, zakończona kartą koncepcji.

---

## 10. Przykłady integracji (curl, Node.js, FreeCAD, Blender)

### Bash / `curl` (zobacz pełny skrypt: [`examples/api_client_curl.sh`](../examples/api_client_curl.sh))
```bash
# 1. Sprawdź serwer
curl -fsS http://127.0.0.1:8080/api/health

# 2. Uruchom potok i wyrenderuj 4 rzuty
curl -fsS -X POST http://127.0.0.1:8080/api/pipeline/run \
  -H "Content-Type: application/json" \
  -d '{"preset_id":"femur_cantilever","target_size_mm":[140,44,76],"stop_at_stage":4,"render_preview":true}'

# 3. Pobierz plik STL
curl -fsS http://127.0.0.1:8080/api/download/stl -o model.stl
```

### Node.js 18+ (`fetch`, bez zewnętrznych paczek — [`examples/api_client_node.mjs`](../examples/api_client_node.mjs))
```bash
node examples/api_client_node.mjs
```

### FreeCAD i Blender
- **FreeCAD:** Po uruchomieniu Studio automatycznie instaluje makro `~/.local/share/FreeCAD/Macro/BioTopo_Studio.FCMacro`, które pobiera bieżący STL przez `GET /api/state`. Z zewnątrz możesz też pobrać interfejsy B-Rep bezpośrednio przez `GET /api/download/step` lub `POST /api/open_freecad?launch_gui=false`.
- **Blender 4.2:** Bridge w [`biotopo/bridges/blender_bridge.py`](../biotopo/bridges/blender_bridge.py) tworzy gotową scenę `.blend` (`GET /api/download/blend`) oraz wbudowuje panel *BioTop AI* synchronizujący siatkę przez `GET /api/state`.

---

> Zobacz także: [Instrukcja Użytkownika Web UI](INSTRUKCJA_UZYTKOWNIKA.md) | [Instrukcja Asystentów AI i OpenClaw](INSTRUKCJA_ASYSTENTOW_AI.md) | [API Client Guide (EN)](API_CLIENT_GUIDE_EN.md) | [User Guide (EN)](USER_GUIDE_EN.md) | [AI Assistants (EN)](AI_ASSISTANTS_GUIDE_EN.md) | [Swagger UI (`/docs`)](/docs) | [Przykłady (`examples/`)](../examples/)

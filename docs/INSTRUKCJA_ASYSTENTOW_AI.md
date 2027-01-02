# Instrukcja Wymiany Danych z Asystentami AI — BIOTOP (`biotopo.ai_exchange.v1`)

**BIOTOP (BioTop Studio)** udostępnia ustandaryzowany, dwukierunkowy mechanizm wymiany danych z zewnętrznymi asystentami i agentami AI — w szczególności z **OpenClaw**, **Antigravity IDE**, **Claude Desktop / Claude Code**, **Cursor / Windsurf**, czatami WWW (**ChatGPT**, **Grok**, **Claude Web**) oraz własnymi botami i potokami automatyzacji (**n8n**, **Make**, skrypty CLI).

---

## Spis treści

1. [Architektura protokołu wymiany `biotopo.ai_exchange.v1`](#1-architektura-protokołu-wymiany-biotopoai_exchangev1)
2. [Integracja z OpenClaw (Skill + CLI + REST API + MCP)](#2-integracja-z-openclaw-skill--cli--rest-api--mcp)
3. [Integracja z Antigravity IDE (MCP `biotopo-studio` i tryb Krytyka)](#3-integracja-z-antigravity-ide-mcp-biotopo-studio-i-tryb-krytyka)
4. [Integracja z Claude Desktop / Claude Code / Cursor / Windsurf](#4-integracja-z-claude-desktop--claude-code--cursor--windsurf)
5. [Integracja z czatami WWW (ChatGPT / Grok / Claude Web)](#5-integracja-z-czatami-www-chatgpt--grok--claude-web)
6. [Współdzielona skrzynka zadań AI (`workspace/ai_inbox`)](#6-współdzielona-skrzynka-zadań-ai-workspaceai_inbox)
7. [Konwersacyjny Asystent Parametrów (`/api/ai/assistant/*`)](#7-konwersacyjny-asystent-parametrów-apiaiassistant)
8. [Referencja endpointów AI Exchange i nagłówków bezpieczeństwa](#8-referencja-endpointów-ai-exchange-i-nagłówków-bezpieczeństwa)

---

## 1. Architektura protokołu wymiany `biotopo.ai_exchange.v1`

Każdy asystent AI może połączyć się z działającym serwerem BioTop Studio (`http://127.0.0.1:8080`) na cztery równoważne sposoby:

1. **HTTP REST (`biotopo.ai_exchange.v1`):** ustandaryzowany pakiet JSON łączący stan projektu, pełny `BionicSpec`, metryki MES 3D i DfAM, raport walidacji, linki do plików STL/STEP/PLY/ZIP, opcjonalny rzut 4-widokowy PNG w `base64` oraz listę wgranych referencji.
2. **Zdalny CLI (`./biotop_cli.sh exchange ...`):** przyjazny dla agentów powłokowych (takich jak **OpenClaw** czy skrypty bash) z flagą `--json`.
3. **Serwer MCP (`stdio`):** `.venv/bin/python -m biotopo.mcp_server` (30 natywnych narzędzi wraz z obrazami PNG dla modeli multimodalnych).
4. **Automatyczne odkrywanie (`/llms.txt` i `/api/ai/exchange/manifest`):** punkty wejścia pozwalające agentom automatycznie poznać adresy endpointów, regułę układu współrzędnych i tryby importu.

> **Zasada krytyczna układu współrzędnych:**
> Jednostkami są zawsze **milimetry (`mm`)**, a środek układu **`(0, 0, 0)`** znajduje się zawsze w geometrycznym centrum `bounding_box_mm = [bx, by, bz]`. Wszystkie współrzędne `zones[].center` i `strokes[].points[]` muszą mieścić się w `[-bx/2..bx/2, -by/2..by/2, -bz/2..bz/2]`.

### Metadane wykonawcze dostawców (`AIRouter.get_status()` / `GET /api/catalog`)
Backend raportuje rzeczywisty tryb wykonania każdego dostawcy AI poprzez pola:
- **`execution_mode`**: `"direct_cli"` (aktywne CLI/SDK, np. `claude_cli`, `gemini_cli` lub `antigravity_mcp` przy wykrytym `agy`/SDK), `"ide_hint_only"` (skrzynka IDE `antigravity_mcp` bez bezpośredniego CLI/SDK), `"local_gpu"` (`ollama_local`), `"direct_api"` (ustawiony klucz API), `"missing_api_key"` (brak wymaganego klucza), `"offline_heuristic"` (`heuristic_bionic`) lub `"unavailable"`.
- **`execution_badge`**: czytelna etykieta statusu w UI (np. `"Wskazówka IDE"`, `"CLI aktywne"`, `"CLI/SDK aktywne"`, `"CLI + API Key"`, `"Brak klucza API"`).
- **`api_key_env`**: nazwa wymaganej zmiennej środowiskowej (`"GEMINI_API_KEY"`, `"ANTHROPIC_API_KEY"`, `"OPENAI_API_KEY"`) lub `null`.

### Dostęp lokalny i zdalny (LAN / VPN / VPS)
- Domyślnie serwer nasłuchuje lokalnie na `http://127.0.0.1:8080` (`./run_studio.sh`).
- Aby połączyć zewnętrznego agenta z innej maszyny, uruchom serwer z `--host 0.0.0.0 --port 8080` oraz ustaw zmienną środowiskową `BIOTOPO_API_KEY` (wymuszającą nagłówek `X-API-Key` lub `Authorization: Bearer <klucz>` na wszystkich endpointach `/api/*` poza `/api/health`).
- W agencie zdalnym ustaw `BIOTOPO_STUDIO_URL=http://<adres-serwera>:8080` i `BIOTOPO_API_KEY=<klucz>`.

### Dusza Projektu i tryby `design_scope` (`conceptual` vs `print_3d`)
> Pełny manifest: [`DUSZA_PROJEKTU.md`](DUSZA_PROJEKTU.md) (`/api/docs/soul`)
- **`conceptual` — Preludium technologii przyszłości (zero ograniczeń technologii produkcji):** nie narzucaj ograniczeń stołu drukarki, dyszy, zwisów, CNC, odlewania ani szalunków. Zamiast zbędnego monolitu preferuj **struktury wewnętrzne** (na wzór kości, TPMS, przegród ptasich lub ciągłego gradientu FGM) albo **pustą powłokę/rurę** (materia tylko po powierzchni). Jeśli użytkownik wyraźnie poprosi o lity materiał (beton, żelbet, metal), nadal ignoruj problemy typu *„jak zrobić szalunek”*.
- **`print_3d` — Jedyny tryb realiów produkcyjnych:** tu egzekwujemy profil i stół drukarki (`printer_bed_mm`), średnicę dyszy (`nozzle_mm`), audyt ścianek 3D EDT, zwisy, otwory drenażowe oraz realne szalunki (`Formwork`).

### Nowe parametry bioniczne i audyt DfAM w Walidatorze oraz Krytyku
- **`bionic.bionic_flair`** (`0.0..1.0`, domyślnie `0.55`): steruje rzeźbiarską ekspresją krzywych `OrganicStroke` oraz wytycznymi wyobraźni architektonicznej AI.
- **`bionic.material_purpose`** (`0.0..1.0` albo puste): po co materiał. `0` = oszczędnie, `1` = hojnie dla wygody i wyglądu. Wysłane samo w poprawce przelicza grubości otwartego projektu; nie zmienia sił ani wymaganego zapasu. Pola `purpose_base` nie wypełniaj.
- **`OrganicStroke.mode_hint` / `flat_top` / `surface_pressure_kpa`**: opcjonalne per-krzywa lokalne nadpisanie trybu konstrukcyjnego (`mode_hint`), idealnie płaskie połacie dachowe (`flat_top`) oraz rozłożone obciążenie powierzchniowe (`surface_pressure_kpa`) bez dodawania wystających klocków sił (`FunctionalZone.add_solid_boss=false`).
- **`bionic.scale_model_mode` / `clip_to_bounding_box` / fenestracja**: automatyczne pogrubianie makiet z raportem skali `1:1`, przycinanie do obrysu `bounding_box_mm` oraz wycinanie świetlików w płytach (`fenestration_max_area_pct`, `fenestration_stress_threshold_mpa`).
- **`bionic.nozzle_mm`** (`0.15..2.0`, domyślnie `0.4`) oraz **audyt ścianek 3D EDT**: zarówno pre-flight `validate_bionic_spec` (`/api/ai/validate_spec`), jak i pętla Krytyka (`/api/ai/critique`, `critic_context`) weryfikują `print_report.wall_audit` (`measured_min_wall_mm`, `min_wall_target_mm`, `thin_wall_pct`, `wall_thickness_ok`, `nozzle_mm`), a walidator dodatkowo ostrzega przed krzywymi cieńszymi niż `1.5×` rozmiar woksela.

---

## 2. Integracja z OpenClaw (Skill + CLI + REST API + MCP)

W repozytorium znajduje się gotowy pakiet integracyjny dla **OpenClaw** w katalogu [`integrations/openclaw/`](../integrations/openclaw/):
- [`integrations/openclaw/biotopo-studio/SKILL.md`](../integrations/openclaw/biotopo-studio/SKILL.md) — oficjalny skill uczący OpenClaw pełnej pętli `Wytwórz → Oceń → Popraw`,
- [`integrations/openclaw/install_openclaw_skill.sh`](../integrations/openclaw/install_openclaw_skill.sh) — skrypt instalujący skill w lokalnym OpenClaw,
- [`integrations/openclaw/mcp-config.example.json`](../integrations/openclaw/mcp-config.example.json) — opcjonalna konfiguracja MCP `biotopo-studio`.

### Krok 1: Zainstaluj skill `biotopo-studio` w OpenClaw (lub podepnij MCP)
```bash
./integrations/openclaw/install_openclaw_skill.sh --global --force
openclaw skills info biotopo-studio
openclaw gateway restart   # jeśli gateway działa w tle
```
Alternatywnie (lub równolegle) możesz podpiąć serwer **MCP (`stdio`)** z [`integrations/openclaw/mcp-config.example.json`](../integrations/openclaw/mcp-config.example.json), dzięki czemu OpenClaw zyska bezpośrednie narzędzia `biotopo_*` (w tym podgląd obrazów PNG). Jeśli serwer BIOTOP działa zdalnie lub z włączonym uwierzytelnianiem, ustaw w środowisku OpenClaw `BIOTOPO_STUDIO_URL` oraz `BIOTOPO_API_KEY`.

### Krok 2: Szybkie wykrywanie API przez OpenClaw
- `GET http://127.0.0.1:8080/llms.txt` — zwięzła mapa endpointów i zasad (otwarta bez klucza API),
- `GET http://127.0.0.1:8080/api/ai/exchange/manifest` — maszynowy manifest `biotopo.ai_exchange.v1`.

### Krok 3: Jak OpenClaw wymienia dane z BIOTOP
1. **Odczyt stanu i kontekstu (CLI lub HTTP):**
   ```bash
   ./biotop_cli.sh exchange export --preview --with-schema --out /tmp/biotop_bundle.json
   ```
   Lub bezpośrednio przez HTTP z rzutem 4-widokowym PNG w `base64` (gotowym do wysłania użytkownikowi na Telegramie, WhatsAppie lub Slacku):
   ```bash
   curl -fsS "http://127.0.0.1:8080/api/ai/exchange/bundle?include_spec=true&render_preview=true&include_preview_base64=true"
   ```
2. **Pre-flight walidacji bez zmiany stanu serwera:**
   ```bash
   ./biotop_cli.sh exchange import /tmp/propozycja.json --validate-only --assistant openclaw --json
   ```
3. **Zastosowanie pełnego modelu (`BionicSpec`) lub chirurgicznej poprawki (`patch`) i przeliczenie MES:**
   ```bash
   ./biotop_cli.sh exchange import /tmp/propozycja.json --assistant openclaw --stage 4 --json
   ```
4. **Odbiór i zamykanie zadań wysłanych z UI:**
   ```bash
   ./biotop_cli.sh exchange task-get --claim --assistant openclaw --json
   ./biotop_cli.sh exchange import /tmp/wynik.json --assistant openclaw --stage 4 --complete-task --notes "SF=2.3, watertight=true"
   ```
5. **Pobranie plików wynikowych dla użytkownika:**
   ```bash
   ./biotop_cli.sh preview --out /tmp/rzuty_4x.png
   ./biotop_cli.sh download stl /tmp/model.stl
   ```

---

## 3. Integracja z Antigravity IDE (MCP `biotopo-studio` i tryb Krytyka)

**Antigravity IDE** komunikuje się z BIOTOP przez natywny serwer MCP (`biotopo-studio`, 39 narzędzi).

### Pierwsze połączenie (raz):
1. Uruchom BioTop, otwórz **Kto tworzy** (napis „Zmień” obok nazwy AI) i przy **Antigravity** naciśnij **Podłącz**.
2. Naciśnij **Kopiuj wiadomość** i wklej ją w czacie Antigravity. Agent dopisze serwer MCP `biotopo-studio` do swojej konfiguracji.
3. W Antigravity odśwież listę: panel agenta → **…** → **MCP Servers** → **Manage MCP Servers**.

### Przepływ z UI BioTop Studio → Antigravity:
1. W zakładce **✨ AI Projektant** wybierz dostawcę **Antigravity IDE MCP** (`antigravity_mcp`), opisz konstrukcję i kliknij przycisk akcji — Studio zapisze zadanie w `workspace/ai_inbox/active_task.json` i `active_task.md`.
2. Agent w Antigravity pobiera zadanie przez `biotopo_get_pending_task()` (lub `biotopo_export_exchange_bundle()`), ogląda załączone zdjęcia/klatki wideo przez `read_file` i projektuje w pętli:
   - `biotopo_validate_spec` → `biotopo_apply_spec(stop_at_stage=1)` / `biotopo_patch_spec` → `biotopo_run_stage(4, split_for_bed=..., split_mode="auto", stress_guided=True)` → `biotopo_render_preview()` (inspekcja 4 rzutów PNG przez `read_file`).
3. Na koniec agent zamyka zlecenie przez `biotopo_complete_pending_task(status="completed", notes="...")`.

### Zewnętrzne porównanie koncepcji (Galeria Wariantów A/B/C):
Zewnętrzne skrypty i agenty mogą wywołać `POST /api/variants/generate` (do 3 izolowanych wariantów pod `workspace/outputs/variants/var_<id>/` z automatyczną rotacją do 10 paczek na dysku), pobrać wyniki przez `GET /api/variants/latest`, a następnie zatwierdzić zwycięski wariant przez `POST /api/variants/select` (`run_hd=true`) bez zaśmiecania aktywnego `STATE` w trakcie eksploracji.

### Tryb mieszany (zewnętrzny Budowniczy + Antigravity jako Krytyk):
Gdy jako Budowniczego wybierzesz np. `claude_cli` lub `gemini_api`, a jako **Rolę Krytyka** wskażesz **Antigravity Pro / Flash**, pętla w backendzie wyrenderuje 4 rzuty PNG i wystawi zadanie z `task_type == "critic_review"` oraz `critic_context`. Antigravity ocenia obraz i odblokowuje kolejną iterację narzędziem `biotopo_submit_critic_review(...)`.

---

### Zacznij tutaj: Ty projektujesz, generator robi bryłę (v1.6)

Agent dostaje to samo polecenie projektowe co AI na ekranie programu i oddaje bryłę z generatora.

1. `biotopo_get_design_knowledge(task="polecenie użytkownika")`: polecenie projektowe, metoda i zasady pasujące do zadania. REST: `GET /api/ai/knowledge?task=…&prompt=1`.
   Cele użytkownika są opcjonalne (`priorities`): `daylight`, `water_snow_runoff`, `easy_cleaning`, `simple_smooth`, `low_material`. Podawaj tylko te, które użytkownik wymienił albo zaznaczył; bez nich polecenie zostaje bez zmian.
2. Pomyśl, którędy siły płyną do podłoża, wyprowadź z tego całą formę i napisz pełny projekt. Charakter formy wynika ze słów użytkownika. `biotopo_build_form(project={…})` oddaje obraz, uwagi i plik STL (`body_file`). REST: `POST /api/ai/exchange/import` z `spec` i `stop_at_stage: 3`.
   Siły zapisz też słowami w `loads.forces`, np. `{"id": "F1", "label": {"pl": "Książki", "en": "Books"}, "value": 40, "unit": "kg", "direction": "down", "why": {"pl": "…", "en": "…"}, "source": "assumed", "carried_by": ["polka_load"]}`. `source`: `described` = liczba od użytkownika, `assumed` = Twoje założenie. Ten wpis sam niczego nie obciąża: siłę niesie strefa `load`, płyta z `surface_pressure_kpa`, `surface_loads` albo `snow_kpa`. Jednostki: `kg`, `kg/m2`, `N`, `kPa`. Pchnięcie z każdej strony (`direction: "any_side"`) ma `carried_by: []`, a niosą je cztery przypadki `push_x+`, `push_x-`, `push_y+`, `push_y-` z `push_n`. Przypadek `point` liczy samą siłę `P`, bez stref, płyt i śniegu. Okno i `forces` w stanie pokazują obok, co naprawdę policzono. Rzecz, która niczego nie dźwiga (wazon, rzeźba): `loads.carries_nothing: true` i bez wymyślonych sił; kontrola liczy wtedy ciężar własny i mówi o tym. Propozycję sił od AI programu daje `POST /api/ai/auto_plan` (`auto_plan.forces`).
3. Obejrzyj obraz: całość, łączenia, detal. Nazwij 1–3 konkretne wady i popraw tylko je: `biotopo_build_form(changes={"upsert_strokes": […], "remove_strokes": […], "bionic": {…}})`. Co najmniej jedna taka runda.
4. O wytrzymałości decyduje kontrola gotowej bryły: `biotopo_final_check`. Najpierw przychodzą naprężenia i ugięcia, potem zgrubne wyboczenie z przedziałem; resztę odda albo przerwie `biotopo_check_progress`. `buckling: "exact"` tylko wtedy, gdy jest potrzebne.
   `loads_left_out` w wyniku to obciążenia, których nie ma w całości w żadnym przypadku, a `forces_left_out` to siły z `loads.forces` bez miejsca w projekcie. Dopóki są, werdykt jest `incomplete`. Gdy podajesz `zones` w `load_cases`, wpisz tam też obciążone płyty, `surface_loads` i `snieg`. Uwaga `load_not_computed` ma w `fix.patch` brakujące przypadki; `listed_force_not_computed` ma `fix` (na wierzchu) i `skip` (wyłącz siłę; REST: `skip: true`).
   `forces_too_small` to siły z listy, dla których policzono wyraźnie mniej (ponad 10%), niż jest na liście, w innym kierunku, przy `any_side` nie z każdej strony, a przy `both: true` tylko w jedną stronę. Werdykt też jest wtedy `incomplete`, np. „na liście 500 kg, policzono 2 kg”. Liczy się największa siła działająca naraz: `value` × `times`, bez `dynamic_factor` większego od 1, kilka sił na jednym nośniku razem. Uwaga `listed_force_smaller` ma `fix` (ustaw siłę według listy) i `skip` (popraw listę według policzonego). Policzono więcej: nie blokuje, `forces` w stanie pokazuje obie liczby.
   `own_weight_missing`: ciężar własny jest wyłączony (`include_self_weight: false`, `gravity_g: 0`, `self_weight: 0` w każdym przypadku), a to ponad 5% policzonych sił. Werdykt jest `incomplete`; uwaga `own_weight_not_computed` ma w `fix` jego doliczenie. Nie wyłączaj ciężaru własnego, żeby przyspieszyć albo poprawić wynik.
   Uwagi `half_load_not_checked` i `side_push_not_checked` mówią, czego werdykt nie obejmuje. Gotowa zmiana jest w `fix.patch` (`biotopo_patch_spec`) i zachowuje dotychczasowe `load_cases`. REST: `POST /api/notices/fix` z `code`; siłę pchnięcia z `fix.ask` można zmienić polem `value` (N). Proponowane 10% ciężaru to przybliżenie, nie norma: powiedz to użytkownikowi.
5. Oddaj `body_file` bez przeróbek. Projekt zostaje w programie i użytkownik może go dalej zmieniać.

Generator robi też rzeczy dokładne: płaski wierzch (`flat_top`), płaski spód (`flat_base_cut`), otwór na śrubę (strefa `anchor` z `hole_radius`), miejsce wolne (`keep_out`), wycięcie (`cutout`) i wymiary w milimetrach. Płyta (`plate`) kończy się o pół grubości za skrajnymi punktami: deska 800 mm o grubości 18 mm ma punkty w -391 i 391.

### Podziel na części i połącz Kielichem (v1.8.1)

Człowiek mówi: „To jest większe niż moja drukarka. Podziel na części, które się wciska, bez kleju”.

1. **Przygotuj bryłę.** Projekt jest otwarty i ma etap 3 (`biotopo_build_form`) albo wczytaj cudzą bryłę (`biotopo_check_body`). Łączenie na klik działa na dowolnym pełnym przekroju od 9 mm grubości (okrągły pręt od 14 mm, gładki kielich o 4 mm więcej): gałąź, spłaszczony konar, noga, belka, kilka gałęzi w jednym cięciu. Cienkie blaty i płyty wychodzą zwykle na klej, więc nie obiecuj tam kliku: powód jest przy szwie w `clicks_not_because`. Kształt płatków dobiera program. Potrzebny jest prosty odcinek bez rozwidleń: ok. 17 mm w każdą stronę na okrągłej gałęzi, ok. 24 mm na innych przekrojach. Nie działa na rurze i ażurze.
2. **Pokaż, gdzie podzielić.** `biotopo_propose_cuts(printer_profile="creality_k1", split_style="grown_calyx")` oddaje 1–3 układy cięć z obrazem i powodem każdego miejsca, niczego nie dzieląc. Pokaż je człowiekowi albo weź pierwszy, a jego `places` podaj jako `cut_places` przy podziale. W oknie to samo jest w Studiu, dział „Druk”, „Gdzie podzielić”.
   **Podziel.** `biotopo_run_stage(4, split_for_bed=True, split_mode="manual", split_style="grown_calyx", allow_substitute=True, printer_profile="creality_k1")`. Bez progu na skórze: `split_style="grown_smooth"`. Miejsc nie musisz podawać: program sam szuka na gałęziach punktów, w których łączenie zaskoczy, a części zmieszczą się na stole. Gdy człowiek wskaże konkretne: `cut_places=[{"point_mm": [x, y, z], "joint": "grown_calyx"}]`; jeśli tam się nie da, program bierze najbliższe dobre miejsce na tej samej gałęzi i mówi o tym w uwadze `place_moved`.
   Podział liczy się w tle. Przy `split_status: running` pytaj `biotopo_split_progress(split_id)` po wynik; nie zaczynaj od nowa i nie zmieniaj w tym czasie projektu. Bez MCP: `POST /api/stage/print_prep` z `"background": true`, potem `GET /api/split/progress?id=…&wait_s=20`.
3. **Sprawdź** w `split_report`:
   - `assembly_verification.ok` jest `true`, każdy krok w `assembly` ma `ok: true`;
   - `seams[].grown.clicks`: `true` = wydrukowane pionowo klika dwa razy i trzyma bez kleju (łączenie wymienione w uwadze `joint_leans` albo `joint_down` może nie kliknąć: powiedz człowiekowi, żeby miał klej); `false` = powód w `clicks_not_because`, to łączenie trzeba skleić na całej powierzchni;
   - `seams[].grown.printed`: `true` tylko dla okrągłych gałęzi ok. 19–27 mm, których pary wydrukowano. Przy `false` powiedz wprost: „policzone, jeszcze niewydrukowane, najpierw wydrukuj próbkę samego szwu”;
   - `seams[].grown.push_n` i `how_to_push`: zgrubny szacunek siły wciskania i rada (ręce, ciężar ciała, ścisk stolarski; długi szew po kolei od jednego końca). Nikt tej siły nie mierzył. `glue_cm2` i `glue_times`: pole na klej i ile razy więcej niż przy płaskim cięciu;
   - `seams[].grown.press_limit_n`: zgrubny rachunek, ile wolno ścisnąć wzdłuż gałęzi; `notices`: przeczytaj wszystkie.
   Gdy gdzieś nie klika, popraw projekt tak, jak mówi `clicks_if` (np. „pogrub gałąź do co najmniej 14 mm”) albo uwaga `clicks_need_shape` (który kawałek jest za duży i co zmienić), i podziel jeszcze raz. Najczęściej pomaga grubszy przekrój, prosty odcinek przy szwie albo podstawa mniejsza od stołu. Najpewniejsza jest okrągła gałąź 19–27 mm, bo taką wydrukowano.
4. **Pokaż wynik.** Obraz części osobno: `biotopo_show_view({"exploded": true})` (okno programu musi być otwarte). Potem podaj liczbę części i stołów, kolejność z `assembly[].text` i ścieżkę `zip_path`. W paczce jest instrukcja PL i EN z obrazkiem każdego kroku.
5. **Powiedz człowiekowi:** ustaw kropki jedna nad drugą (`dots`, tyle samo na obu częściach), potem dosłownie: „Wciskaj do drugiego kliknięcia. Po pierwszym można jeszcze rozłączyć, po drugim trzyma na stałe.” Część siada do ok. 2 mm głębiej niż na obrazku. Przymierza się więc tylko do pierwszego kliknięcia. Najpierw wydrukuj jedną parę: 20% wypełnienia i 4 obrysy wystarczą do próby kliknięcia.

6. **Druk.** Daj człowiekowi pliki `plates/*.3mf` z paczki, nie gołe STL: części stoją tam łączeniem do góry, a pod gałęzią jest podstawka dodana przez program (kubek na czubku, podpórki wyżej, gdy gałąź jest smukła). Podpory slicera: „tylko ze stołu”. Po druku podstawkę się odłamuje. Uwaga `joint_leans` w `notices` mówi, które łączenie nie mogło stać pionowo i wyjdzie gorzej: przekaż ją wprost.

**Nie obiecuj:** siły nikt nie zmierzył; wydrukowano pary 14, 22 i ok. 25 mm z PLA na jednej drukarce. Klin źle znosi ściskanie wzdłuż gałęzi, więc nie proponuj go tam, gdzie ktoś staje albo siada.
**Zasada:** siła ma przechodzić dużą powierzchnią przez wiele warstw druku, nigdy przez cienki ząbek w jednej warstwie.

### Pomocnicze: podgląd dróg sił i kontrola obcej bryły (v1.6)

- `biotopo_force_sketch(name, surfaces=[…], supports=[…], loads=[…], keep_out=[…])` albo `POST /api/sketch` pokazuje w kilkanaście sekund, którędy płyną siły. Najprostsze wejście: `{"name": "blat", "x": [-220, 220], "y": [-220, 220], "z": 500, "total_n": 600}`. Szkic zna pręty i płaskie płyty, nie zna powłok, łuków ani żeber, więc jest podpowiedzią, a nie projektem ani szkieletem. `biotopo_edit_sketch` zmienia pojedyncze ramiona, `biotopo_use_sketch` pokazuje go ponownie albo liczy zgrubnie.
- `biotopo_check_body` sprawdza bryłę, którą użytkownik już ma: szczelność, jednostki, kawałki, a potem ta sama kontrola co dla brył z programu. „Nie wytrzyma” też jest wynikiem. Taka bryła jest dla programu gotową siatką: nie da się zmienić jej żeber ani wymiarów.
- `biotopo_concept_start` i `biotopo_concept_step` prowadzą przez kroki z dowodami i kończą kartą koncepcji dla klienta (PL i EN). Każda liczba ma oznaczenie: policzone w BioTopie, policzone przez agenta albo szacunek. Pominięty krok wymaga powodu.
- `biotopo_show_view` przygotowuje widok dla ludzi w oknie BioTopu: naprężenia, przekrój, sylwetkę człowieka, rozsunięte elementy.

## 4. Integracja z Claude Desktop / Claude Code / Cursor / Windsurf

Każdy klient obsługujący **MCP (`stdio`)** może podpiąć BIOTOP identycznym wpisem (gotowy szablon: [`integrations/openclaw/mcp-config.example.json`](../integrations/openclaw/mcp-config.example.json)):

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
Jeśli serwer ma włączone uwierzytelnianie (`BIOTOPO_API_KEY`), dopisz `"BIOTOPO_API_KEY": "twoj-klucz"` w sekcji `env`. Narzędzia agenta CLI (np. Claude Code) mogą również wywoływać bezpośrednio `./biotop_cli.sh exchange ...`.

---

## 5. Integracja z czatami WWW (ChatGPT / Grok / Claude Web)

Dla modeli używanych wyłącznie w przeglądarce (bez lokalnego dostępu do terminala ani MCP):
1. W zakładce **✨ AI Projektant** kliknij **`📋 Eksport / Import JSON (Czat Web / Ręczny)`**.
2. W otwartym oknie możesz:
   - kliknąć **`📋 Skopiuj Pakiet Promptu`** i wkleić gotowe instrukcje + schemat do czatu WWW, albo
   - kliknąć **`📦 Pobierz Pakiet AI (.biotop-exchange.json)`**, aby zapisać pełny pakiet `biotopo.ai_exchange.v1` (ze specyfikacją, metrykami MES/DfAM, walidacją i skrótem schematu) i załączyć go jako plik w czacie AI.
3. Odpowiedź AI (czysty JSON albo cały blok Markdown zawierający ````json ... ````) wklej w dolne pole okna i kliknij **`🚀 Zbuduj Model 3D z JSON`**.

---

## 6. Współdzielona skrzynka zadań AI (`workspace/ai_inbox`)

Wszystkie punkty wejścia (Web UI, `/api/ai/dispatch_antigravity`, `/api/ai/exchange/task`, MCP `biotopo_get_pending_task` oraz CLI `exchange task-get`) współdzielą atomowo blokowaną skrzynkę:
- `workspace/ai_inbox/active_task.json` — ustrukturyzowane zlecenie (`task_id`, `task_type`, `target_assistant`, `status`, `claimed_by`, `completed_by`, `design_preferences`, `reference_images`, `critic_review`),
- `workspace/ai_inbox/active_task.md` — czytelny pakiet promptu gotowy do przekazania dowolnemu modelowi.

Dzięki polom `target_assistant`, `claimed_by` i `completed_by` interfejs Web UI na żywo pokazuje w panelu aktywności, który asystent (`Antigravity`, `openclaw`, itd.) pobrał i zamknął zadanie.

---

## 7. Konwersacyjny Asystent Parametrów (`/api/ai/assistant/*`)

Oprócz projektowania pełnych brył `BionicSpec`, w Web UI funkcje konwersacyjnego doboru parametrów i szybkich komend 3D skonsolidowano w **MorfoPilot AI (`Ctrl+K`)** oraz **Dyrektorze Promptów** (poprzednia osobna karta `#assistCard` została usunięta z UI). Natomiast cały interfejs API Asystenta Parametrów pozostaje aktywny dla klientów zewnętrznych:

- **`GET /api/ai/assistant/providers`** — zwraca uporządkowaną listę dostawców wraz z oznaczeniem kosztów/rozliczeń (`subscription` dla `claude_cli` i `codex_cli`, `local` dla `ollama_local`, `paid_api` dla `gemini_api`/`claude_api`/`openai_api`, `offline` dla `heuristic_assistant`).
- **`POST /api/ai/assistant/chat`** — wysyła historię rozmowy (`messages`), język (`"pl"` / `"en"`), wybranego dostawcę (`provider`, `model`, `effort`) oraz aktualny stan suwaków (`current_params`). Gdy odpowiedź ma przyjść później, zwraca `{"ok": true, "pending": true, "request_id": "..."}`. W razie niedostępności dostawcy automatycznie przechodzi na lokalny tryb `heuristic_assistant`.
- **`GET /api/ai/assistant/poll/{request_id}?lang=pl|en`** — odpytuje o wynik tury, która zwróciła `pending`.

---

## 8. Referencja endpointów AI Exchange i nagłówków bezpieczeństwa

| Metoda i ścieżka | Opis |
| :--- | :--- |
| `GET /llms.txt` | Zwięzły opis tekstowy API i zasad dla agentów AI (zawsze otwarty bez `BIOTOPO_API_KEY`). |
| `GET /api/ai/knowledge?task=...&lang=pl` | Wiedza projektowa do zadania: metoda „najpierw siły, potem kształt” i najwyżej 3 pasujące karty. `cards=id,id` wybiera karty, `cards=all` zwraca całość. To samo daje narzędzie MCP `biotopo_get_design_knowledge`; źródło: `biotopo/ai/design_knowledge.py`. |
| `GET /api/ai/exchange/manifest` | Maszynowy manifest JSON (`protocol: "biotopo.ai_exchange.v1"`, endpointy, CLI, MCP, OpenClaw skill). |
| `GET /api/ai/exchange/bundle` | Eksport pakietu wymiany. Parametry query: `include_spec`, `render_preview`, `include_preview_base64`, `include_schema_summary`, `include_references`. |
| `POST /api/ai/exchange/import` | Import `spec`, `patch` lub `raw_text` (wyciąga JSON nawet z odpowiedzi Markdown). Obsługuje `assistant_name`, `stop_at_stage` (`1..4`), `validate_only`, `render_preview`, `include_preview_base64`, `complete_pending_task`, `task_status`, `notes`, `critic_review`. |
| `POST /api/import_subscription_json` | Import JSON z czatu WWW/subskrypcji (`json_text`, `stop_at_stage`, `strict=false`). **Uwaga:** domyślnie `strict=false` zapewnia zgodność wsteczną ze starszymi plikami `.biotop.json`; w zautomatyzowanych botach przekaż `"strict": true` (błąd walidacji zwróci **HTTP 422**). |
| `POST /api/ai/refine_model` | Celowana poprawa aktywnego modelu (`refine_prompt`, `manual_overrides`, `strict=false`). `manual_overrides` akceptuje zarówno płaskie klucze, jak i zagnieżdżone ścieżki `BionicSpec`; odpowiedź zawiera `applied_manual_overrides`, `ignored_manual_overrides` oraz `diff` (w tym `stroke_changes` i `zone_changes`). Z `strict=true` nieobsługiwane klucze zwracają **HTTP 422**. |
| `GET/POST /api/plate_stress_map` | Mapa naprężeń płyty od góry (`latest_plate_stress_top.png` + `latest_plate_stress_grid.json`) z opcją automatycznego wycinania świetlików (`cut_skylights`, `stress_threshold_mpa`, `max_area_pct`, `recalculate`). |
| `POST /api/architectural/tree_support` | Generator 3D podpory drzewiastej w równowadze sił (`tree_statics`) pod obciążony dach wraz z audytem statyki. |
| `GET /api/download/skeleton_json` | Eksport spróbkowanych krzywych i zgrupowanych węzłów szkieletu w formacie `biotopo.skeleton.v1` (`latest_skeleton.json`). |
| `GET/POST /api/preview_render` | Render planszy 4 rzutów lub pojedynczego widoku HD (`1920×1080+`, `transparent_bg=true`, `view`, `azimuth_deg`, `elevation_deg`, `show_stress`); dla `POST` przyjmuje body JSON i zwraca `warnings` dla nieznanych kluczy. |
| `POST /api/ai/exchange/task` | Wysłanie zlecenia do współdzielonej skrzynki AI (`target_assistant`: `"openclaw"`, `"antigravity"`, `"any"` itd.). |
| `GET /api/ai/exchange/task` | Odczyt aktywnego zadania (`?claim=true&assistant=openclaw` oznacza zadanie jako `in_progress`). |
| `POST /api/ai/exchange/task/complete` | Zamknięcie zadania w skrzynce AI (z opcjonalnym `critic_review` i `assistant_name`). |
| `GET /api/ai/assistant/providers` | Lista dostawców Konwersacyjnego Asystenta Parametrów. |
| `POST /api/ai/assistant/chat` | Tura konwersacyjnego doboru parametrów (odpowiedź od razu albo `pending`). |
| `GET /api/ai/assistant/poll/{request_id}` | Odczyt wyniku tury, która zwróciła `pending`. |
| `POST /api/variants/generate` / `GET /api/variants/latest` / `POST /api/variants/select` | Izolowane generowanie do 3 wariantów A/B/C (`workspace/outputs/variants/var_*`, rotacja do 10 paczek), podgląd metryk i wybór zwycięskiego wariantu do HD Etapu 4. |
| `POST /api/project/clear` | Resetuje aktywny model, siatkę, pamięć podręczną MES oraz warianty w bieżącej sesji. |
| `POST /api/ai/antigravity/launch` | Uruchamia nową konwersację Antigravity przez `ConversationService/CreateConversation` (wymaga `ANTIGRAVITY_LS_ADDRESS` i `ANTIGRAVITY_CSRF_TOKEN`). |
| `GET /api/docs/ai-assistants?lang=pl\|en&download=0\|1` | Zwraca niniejszą instrukcję w formacie Markdown; parametr `download=1` wymusza pobranie pliku (w UI `/help` dostępny przycisk **⬇️ Pobierz (.md)**). |

### Nagłówki śledzenia i uwierzytelniania
- **Autoryzacja (gdy ustawiono `BIOTOPO_API_KEY`):** `X-API-Key: <klucz>` lub `Authorization: Bearer <klucz>` (dotyczy wszystkich `/api/*` oprócz `/api/health`; `/llms.txt` i `/help` pozostają otwarte).
- **Atrybucja klienta w dzienniku aktywności:** `X-Biotopo-Client` (np. `openclaw`, `antigravity_mcp`) oraz `X-Biotopo-Tool`.

---

> Zobacz także: [Instrukcja Użytkownika Web UI](INSTRUKCJA_UZYTKOWNIKA.md) | [Instrukcja Klienta API](INSTRUKCJA_KLIENTA_API.md) | [AI Assistants Guide (EN)](AI_ASSISTANTS_GUIDE_EN.md) | [User Guide (EN)](USER_GUIDE_EN.md) | [API Guide (EN)](API_CLIENT_GUIDE_EN.md) | [Swagger UI (`/docs`)](/docs)

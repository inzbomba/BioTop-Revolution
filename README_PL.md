# BIOTOP — BioTop Studio (Stwarzanie Organiczne / Creating Instead of 3D Printing)

![BIOTOP Hero Showcase](docs/showcase/03_biotop_hero_banner.png)

> 🌐 **Język / Language:** 🇬🇧 **[English (`README.md`)](README.md)** · 🇵🇱 Polski (poniżej)
>
> **`v1.2.0`** | **`Python 3.10+`** | **`Hex8 MES · SGLD · Memetic GA/MAP-Elites`** | **`Wolff 3D · Murray SDF · Formwork · Reality Bridge`** | **Dual-License: [`PolyForm NC 1.0.0 / Commercial`](LICENSE)**
>
> 🌐 **[QuantumIdea.pl](https://quantumidea.pl)** · **[QuantumIdea.tech](https://quantumidea.tech)** · ✨ **[Dusza Projektu](docs/DUSZA_PROJEKTU.md)** · 📋 **[Changelog](CHANGELOG.md)** · 🤝 **[Contributing](CONTRIBUTING.md)** · 🔒 **[Security](SECURITY.md)**

Środowisko projektowania bionicznego, dwuskalowej optymalizacji topologicznej 3D (**Hex8 MES**), morfogenezy SKO prowadzonej naprężeniami oraz struktur szalunkowych/zalewowych (**Formwork**) z przygotowaniem do druku 3D (**DfAM**), bioluminescencyjnym interfejsem Web UI 3D, wieloagentowym wsparciem AI oraz pełnym zestawem interfejsów zewnętrznych (**HTTP REST/OpenAPI**, **Python SDK**, **Zdalny CLI**, **MCP**).

---

## ⬇️ Pobierz i zainstaluj (najnowsza wersja)

👉 **[Pobierz najnowszą wersję (`v1.2.0`)](https://github.com/inzbomba/BioTop-Revolution/releases/latest)**

> **Wskazówka — nie wiesz co pobrać?** Pomiń `Source code (zip/tar.gz)` na dole strony Releases — pobierz pojedynczy instalator dla swojego systemu z tabeli poniżej:

| System | Co pobrać (z Releases) | Jak zainstalować (1 krok) | Codzienne uruchamianie |
| :--- | :--- | :--- | :--- |
| **Windows** | `BioTopStudio-Setup-1.2.0.exe` *(zalecany instalator 1-klik)* | Kliknij dwukrotnie `.exe` i przejdź kreator (automatycznie zainstaluje Python 3.12 + `.venv` + skrót na Pulpicie). *Z ZIP/źródeł:* uruchom `install_windows.bat` (GUI) lub `install_windows_cli.bat` (terminal). | Skrót **BioTop Studio** na Pulpicie / w Menu Start lub `start_windows.bat` |
| **macOS** | `BioTopStudio-1.2.0-macos.dmg` | Otwórz `.dmg`, przeciągnij **BioTop Studio.app** do **Applications** i uruchom. *Ze źródeł:* `./install_mac_linux.sh`. | **BioTop Studio.app** lub `./start_mac_linux.sh` |
| **Linux** | `biotop-studio_1.2.0_all.deb` *(Ubuntu/Debian)* lub `BioTopStudio-1.2.0-linux.tar.gz` | `.deb`: `sudo apt install ./biotop-studio_*.deb` · `.tar.gz`: rozpakuj i uruchom `./install_mac_linux.sh`. | Menu aplikacji **BioTop Studio** lub `./start_mac_linux.sh` |

---

## Showcase — Morfogeneza & Linie Naprężeń Wolffa 3D

| Morfogeneza SGLD + Prawo Wolffa (Growth Timeline) | Obrót 360° & Strumienie Naprężeń Wolffa 3D |
| :---: | :---: |
| ![BIOTOP Morphogenesis Growth](docs/showcase/01_morphogenesis_growth.gif) | ![BIOTOP Wolff Streamlines Turntable](docs/showcase/02_wolff_turntable.gif) |
| *Iteracyjna ewolucja struktury nośnej z zapisem klatek wzrostu (`growth_frames`)* | *Główne linie rozciągania (amber) i ściskania (cyan) na geometrii bionicznej* |

> **🎬 3D Render Studio, Tryb Kino & Nagrywanie `.webm`:** Wbudowany viewport 3D oferuje **3D Render Studio** (proceduralne IBL Z-up, miękkie cienie `☀️ Cienie`, 15 profili PBR dla materiałów, 4 presety oświetlenia: `BioLab`, `Studio`, `Clay`, `Dramatic`, podgląd **🦴 RTG** i animowany **🔬 CT Scan**), **Tryb Kino** z telemetrią inżynierską oraz eksport **📸 Studio PNG** i automatyczne nagrywanie obrotu 360° **`biotop_showcase.webm`** (lokalne przechwytywania `*.webm` są ignorowane przez `.gitignore`, natomiast wyselekcjonowane materiały prezentacyjne znajdują się w [`docs/showcase/`](docs/showcase/)).

---

## 4 Filary Przełomowe (*Stwarzarka Organiczna*)

1. **Tryb Koncepcyjny Zero-Bias, 9 Rdzeni Wewnętrznych (`internal_core_mode`) & Asymetryczny MES:**
   - Ścisłe rozdzielenie czystej optymalizacji fizycznej (`conceptual` — bez ograniczeń stołu drukarki czy dyszy) od twardego audytu DfAM (`print_3d`), z wyborem **9 architektur struktury wewnętrznej** (rdzeń kostny/Wolff, TPMS, spinodoid/Voronoi, kość ptasia z przegrodami, pusta powłoka/rura, kratownica mikro, gradient FGM, sieć Murraya, lity monolit), metryką **Core Efficiency (Bone Index)**, alertem **Technology Gap**, inspekcją **🦴 RTG (X-Ray)** / **🔬 CT Scan** oraz obsługą asymetrii rozciąganie/ściskanie, częstości drgań własnych i wyboczenia.
2. **SGLD + Memetyczny Algorytm Genetyczny (`GA`) / Pareto / MAP-Elites:**
   - Wyjście z minimów lokalnych przez zakłócenia eksploracyjne (**SGLD** z **Cosine Annealing**, **Spatial Dropout** i powtarzalnym **Seed**) oraz ewolucyjne poszukiwanie nieoczywistych rodzin rozwiązań (front Pareto i archiwum różnorodności MAP-Elites).
3. **Linie Naprężeń Wolffa 3D, Oś Czasu Wzrostu & Kanały Naczyniowe Murraya:**
   - Śledzenie głównych trajektorii naprężeń w 3D (`trace_wolff_streamlines`) z animowanymi impulsami przepływu w WebGL, eksportem pól tensorowych `.biotop.field.npz` oraz hierarchicznymi kanałami wg prawa Murraya (`build_murray_vascular_sdf`).
4. **Formwork (Szalunki, Formy Otwarte & 2-Częściowe), Kompozytowy MES Skin+Core & Reality Bridge:**
   - Drukowane szalunki tracone, zrywalne, **jednoczęściowe formy otwarte (`open_top`)** z analizą podcięć i reologicznym poszerzaniem wlewu/odpowietrzników oraz formy ZIP z kalkulatorem kompozytu dla **14 materiałów zalewowych** (m.in. pianki PU, żywice 2K, betony/UHPC, **gips konstrukcyjny `gypsum`**) i **9 zbrojeń**.
   - Prawdziwy **dwumateriałowy wokselowy MES Hex8 (powłoka + rdzeń)** z efektywnym modułem Hashina-Sztrikmana i masą kompozytu `powłoka + rdzeń`, a także **Reality Bridge** z fizycznymi kuponami kalibracyjnymi `65×28×8 mm`.
5. **Architektura, Tryb Makiety (`scale_model_mode`) & Wielo-kryterialny Podział Druku:**
   - Idealnie płaskie dachy `plate` (`flat_top`), rozłożone ciśnienie `surface_pressure_kpa`, mapa naprężeń płyty ze świetlikami (`plate_stress_map`), generator podpór drzewiastych z równowagi sił (`tree_statics`), automatyczne pogrubianie makiet z raportem `1:1`, eksport krzywych/węzłów `skeleton.json`, rendery HD `1920×1080+` z przezroczystym tłem oraz wielo-kryterialna orientacja i cięcie własną płaszczyzną (`custom_cut_axis` / `custom_cut_points`).

---

## Paradygmat projektowania (Pierwsze Zasady — Zero-Bias) & Dusza Projektu

> **Motto przewodnie:** **Preludium technologii przyszłości (zero ograniczeń technologii produkcji)** — pełny manifest: [`docs/DUSZA_PROJEKTU.md`](docs/DUSZA_PROJEKTU.md)

BioTop Studio powstało wokół zmiany paradygmatu projektowania i wytwarzania: zamiast kierować się przyzwyczajeniami tradycyjnego CAD (ortogonalne klocki, zbędne monolity, symetria z nawyku), projektujemy od **pierwszych zasad fizyki** dokładnie to, co jest optymalne dla zadanych sił i warunków brzegowych (**Zero-Bias**). **Natura** jest tu wzorcem pozwalającym oderwać się od tradycyjnych schematów myślenia — dlatego zamiast zbędnych pełnych brył projektujemy przede wszystkim **struktury wewnętrzne** (jak w kościach, rdzeniach ptasich z przegrodami czy powierzchniach TPMS), opcjonalnie **pustą powłokę/rurę** (materia wyłącznie po powierzchni — np. technologia przyszłości formująca blachę falą lub polem) albo świadomy **lity monolit** (beton, żelbet, metal — bez martwienia się w trybie koncepcyjnym o szalunek). Dopiero osobny **Tryb Druku 3D / Szalunku** sprowadza model do dzisiejszych realiów produkcji.

---

## Geneza Koncepcyjna — QuantumIdea.pl & QuantumIdea.tech (Od Druku 3D do Stwarzania)

Idea **BIOTOP / BioTop Studio** (**Stwarzarka / Stwarzanie Organiczne**) wyrasta bezpośrednio z wieloletniej wizji opisanej na serwisach **[QuantumIdea.pl](https://quantumidea.pl)** oraz **[QuantumIdea.tech](https://quantumidea.tech)** — przejścia od tradycyjnego rysowania siatek CAD i ręcznego drukowania 3D ku autonomicznemu **stwarzaniu** obiektów na podstawie funkcji, fizyki i praw natury:

- 📜 [**„Ewolucja druku 3D: Stwarzarka — kolejny poziom abstrakcji procesu produkcji”** (QuantumIdea.pl, 2020)](https://quantumidea.pl/2020/02/04/ewolucja-druku-3d-stwarzarka-kolejny-poziomu-abstrakcji-procesu-produkcji/) — manifest odejścia od ręcznego modelowania brył na rzecz wyższego poziomu abstrakcji procesu wytwarzania (*Stwarzarki*).
- 🌱 [**„Dlaczego zacząłem?” — Topologia naturalna** (QuantumIdea.pl, 2020)](https://quantumidea.pl/2020/08/23/dlaczego-zaczalem/) — geneza poszukiwań naturalnej topologii i struktur inspirowanych organizmami żywymi.
- 🚀 [**„Creating Instead of 3D Printing”** (QuantumIdea.tech)](https://quantumidea.tech/2026/10/27/creating-instead-of-3d-printing/) — rozwinięcie koncepcji projektowania od pierwszych zasad fizyki, bioniki i inteligentnego wytwarzania zamiast zwykłego drukowania narzuconych kształtów.

---

## Tryb Koncepcyjny vs Druk 3D / Szalunek (`design_scope` & `print_structure_mode`)

BioTop Studio rozdziela swobodną optymalizację fizyczną od rygoru technologicznego wytwarzania przyrostowego poprzez pole `bionic.design_scope` oraz `bionic.print_structure_mode`:

- **`bionic.design_scope = "conceptual"` (Tryb Koncepcyjny — Preludium technologii przyszłości):**
  - **Zero ograniczeń technologii produkcji:** brak limitów stołu drukarki (`printer_bed_mm`), średnicy dyszy (`nozzle_mm`), kątów zwisów, CNC, odlewania czy szalunków.
  - Domyślnie dąży do struktur wewnętrznych (na wzór kości, TPMS, przegród ptasich lub ciągłego gradientu FGM) albo czystej pustej powłoki/rury (materia tylko po powierzchni). Jeśli użytkownik zażyczy sobie obiekt z litego materiału (beton, żelbet, metal), nadal ignorujemy bariery wytwórcze — **nie ograniczamy się problemem, jak zrobić szalunek**.
- **`bionic.design_scope = "print_3d"` (Tryb Druku 3D / Szalunku — Realia dzisiejszej produkcji):**
  - **Jedyny tryb**, w którym trzymamy się realnie dostępnych dziś technologii: audyt DfAM pod wybrany `printer_profile`, `printer_bed_mm`, `nozzle_mm` (wokselowy pomiar grubości ścianek 3D EDT), kontrolę zwisów oraz automatyczny bioniczny podział na części w Etapie 4.
  - Strategia geometrii sterowana przez **`bionic.print_structure_mode`**:
    - `auto` — automatyczny dobór strategii na podstawie parametrów `BionicSpec`,
    - `solid_slicer` — gładka, pełna bryła zewnętrzna STL przeznaczona pod wypełnienie slicera,
    - `bionic_infill` — rzeczywista struktura ażurowa / kratownica bioniczna w STL (z opcjonalną zewnętrzną skórką `enclosed_infill_shell`),
    - `hollow_shell` — pusta cienkościenna skorupa o zadanej grubości ścianki (z opcjonalnymi otworami drenażowymi SLA/SLS),
    - `formwork_fill` — drukowany szalunek tracony, zrywalny lub 2-częściowa forma odlewnicza z otworem wlewowym i odpowietrznikami do zalewu pianką PU, żywicą, klejem lub betonem/UHPC.

---

## Szybki start (Linux / macOS / Windows / Docker)

**100% lokalnie i bezpłatnie na start:** solver MES, generowanie bioniczne 3D, audyt DfAM, Formwork, Reality Bridge oraz Web UI 3D działają całkowicie offline bez kluczy API AI (klucze chmurowe są opcjonalne). Profil obliczeniowy **`auto`** automatycznie dopasowuje obciążenie do RAM i CPU Twojego komputera.

### 1. Uruchomienie Web UI (1 krok)

- **Windows (instalator z automatycznym Pythonem 3.12 + skrót na Pulpicie):**
  - Pierwsze uruchomienie (zalecane): kliknij dwukrotnie **`install_windows.bat`** (GUI) lub **`install_windows_cli.bat`** (instalator terminalowy) — instalator automatycznie wykryje lub doinstaluje kompatybilnego Pythona `3.10–3.13` (zalecany `3.12` z gotowymi paczkami binarnymi, bez naruszania Pythona 3.14/3.15 w systemie), utworzy `.venv`, zainstaluje zależności i opcjonalnie doda skrót **`BioTop Studio`** na Pulpicie.
  - Codzienne uruchamianie: kliknij dwukrotnie **`start_windows.bat`** (lub uruchom w PowerShell/cmd):
    ```bat
    install_windows.bat       :: instalator GUI (lub install_windows_cli.bat dla terminala)
    start_windows.bat
    ```
    *(Jeśli w systemie brakuje Pythona `3.10–3.13`, `start_windows.bat` sam uruchomi kreator instalacji.)*
- **macOS / Linux (z ikoną aplikacji i skrótem):**
  ```bash
  ./start_mac_linux.sh
  # lub dodanie samej ikony aplikacji / skrótu na Pulpicie (macOS .app / Linux .desktop):
  ./start_mac_linux.sh --install-desktop
  # lub bezpośrednio:
  python3 start.py
  ```
  *(Pierwsze uruchomienie automatycznie utworzy `.venv`, zainstaluje zależności i otworzy przeglądarkę. Diagnostyka sprzętu: `python3 start.py --doctor`. Aktualizacja przy zachowaniu `workspace/` i `.env`: `python3 start.py --update`.)*

- **Docker (Linux / macOS / Windows):**
  ```bash
  docker compose up --build
  ```

- **Alternatywnie ręcznie (Linux):**
  ```bash
  ./run_studio.sh --host 127.0.0.1 --port 8080
  ```

Po uruchomieniu otwórz:
- **Studio 3D:** `http://127.0.0.1:8080/`
- **Instrukcja offline (Web + API, PL / EN):** `http://127.0.0.1:8080/help`
- **Interaktywna dokumentacja API (Swagger / ReDoc):** `http://127.0.0.1:8080/docs` oraz `http://127.0.0.1:8080/redoc`

### 2. Sterowanie z zewnętrznych programów

#### Python SDK (`BiotopoClient`)
```python
from biotopo import BiotopoClient

with BiotopoClient("http://127.0.0.1:8080") as client:
    res = client.run_pipeline(
        preset_id="femur_cantilever",
        target_size_mm=(160.0, 50.0, 80.0),
        stop_at_stage=4,
        render_preview=True,
    )
    print("SF:", res["solver_meta"]["safety_factor"])
    client.download_file("stl", "wspornik.stl")
```

#### Zdalny CLI (`biotop_cli.sh`)
```bash
./biotop_cli.sh health
./biotop_cli.sh run --preset femur_cantilever --size 160 50 80 --stage 4 --preview
./biotop_cli.sh download stl ./wynik.stl
```

#### HTTP REST (`curl` / dowolny język)
```bash
curl -fsS http://127.0.0.1:8080/api/health
curl -fsS -X POST http://127.0.0.1:8080/api/pipeline/run \
  -H "Content-Type: application/json" \
  -d '{"preset_id":"femur_cantilever","stop_at_stage":4,"render_preview":true}'
```

---

## Dokumentacja, Media Kit i przykłady (PL / EN)

- 📖 **Instrukcja Użytkownika (Web UI):** [Polski (`INSTRUKCJA_UZYTKOWNIKA.md`)](docs/INSTRUKCJA_UZYTKOWNIKA.md) · [English (`USER_GUIDE_EN.md`)](docs/USER_GUIDE_EN.md) — opis 4-etapowego potoku, paradygmatu Zero-Bias, morfogenezy MES/SKO, 12 form konstrukcyjnych i 14 wzorców natury, **struktur szalunkowych i form 2-częściowych (`Formwork`)**, suwaka `bionic_flair`, Galerii Wariantów A/B/C, materiałów, Konwersacyjnego Asystenta Parametrów, pętli AI/Krytyka z uczciwym statusem modeli, widoku 3D, audytu ścianek pod dyszę FDM, bionicznego podziału pod stół drukarki i eksportu FreeCAD/Blender.
- 🤖 **Instrukcja Asystentów AI i OpenClaw (`biotopo.ai_exchange.v1`):** [Polski (`INSTRUKCJA_ASYSTENTOW_AI.md`)](docs/INSTRUKCJA_ASYSTENTOW_AI.md) · [English (`AI_ASSISTANTS_GUIDE_EN.md`)](docs/AI_ASSISTANTS_GUIDE_EN.md) — dwukierunkowa wymiana danych z **OpenClaw**, **Antigravity IDE**, **Claude**, czatami WWW, Asystentem Parametrów (w tym mostem Grok Bot) oraz automatyzacją botów (`/llms.txt`, `/api/ai/exchange/*`, `/api/ai/assistant/*`, `./biotop_cli.sh exchange`).
- 🔌 **Instrukcja Klienta API i Interfejsów Zewnętrznych:** [Polski (`INSTRUKCJA_KLIENTA_API.md`)](docs/INSTRUKCJA_KLIENTA_API.md) · [English (`API_CLIENT_GUIDE_EN.md`)](docs/API_CLIENT_GUIDE_EN.md) — pełna referencja REST API, schemat `BionicSpec`, Python SDK (`BiotopoClient`), Zdalny CLI, uwierzytelnianie `BIOTOPO_API_KEY`, CORS i serwer MCP.
- ✅ **Publikacja i bezpieczeństwo:** [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) · [`CHANGELOG.md`](CHANGELOG.md)
- 🦞 **Gotowa integracja OpenClaw ([`integrations/openclaw/`](integrations/openclaw/)):**
  ```bash
  ./integrations/openclaw/install_openclaw_skill.sh --global
  ./biotop_cli.sh exchange export --preview --out model.biotop-exchange.json
  ```
- 🧪 **Gotowe przykłady uruchomieniowe ([`examples/`](examples/)):**
  - [`examples/api_quickstart.py`](examples/api_quickstart.py) — pełny potok krok po kroku przez `BiotopoClient`
  - [`examples/api_custom_bracket.py`](examples/api_custom_bracket.py) — własna geometria `BionicSpec` + walidacja + `run_pipeline`
  - [`examples/api_client_curl.sh`](examples/api_client_curl.sh) — automatyzacja w Bash/`curl`
  - [`examples/api_client_node.mjs`](examples/api_client_node.mjs) — klient Node.js 18+ (`fetch`)

---

## Struktura projektu

- [`main.py`](main.py) — główny punkt wejścia serwera FastAPI i trybu headless CLI
- [`biotopo/web/app.py`](biotopo/web/app.py) — backend FastAPI, OpenAPI, middleware autoryzacji API, CORS i potok 4-etapowy
- [`biotopo/web/static/index.html`](biotopo/web/static/index.html) i [`biotopo/web/static/js/render_studio.js`](biotopo/web/static/js/render_studio.js) — interfejs Web UI 3D (Three.js + 3D Render Studio z IBL/cieniami/15 profilami PBR/4 presetami światła + X-Ray/CT Scan + Tryb Kino + Studio PNG + WebM)
- [`biotopo/web/static/help.html`](biotopo/web/static/help.html) — wbudowana przeglądarka dokumentacji offline (`/help`)
- [`biotopo/client.py`](biotopo/client.py) — lekki Python SDK (`BiotopoClient`)
- [`biotopo/cli.py`](biotopo/cli.py) i [`biotop_cli.sh`](biotop_cli.sh) — zdalny interfejs CLI
- [`biotopo/mcp_server.py`](biotopo/mcp_server.py) — serwer MCP (`biotopo-studio`) dla agentów AI
- [`biotopo/models.py`](biotopo/models.py) — modele Pydantic `BionicSpec`, `FormworkSettings` i 11 wbudowanych presetów (w tym szalunki i formy odlewnicze)
- [`biotopo/materials.py`](biotopo/materials.py) — baza materiałów konstrukcyjnych/druku (w tym `concrete`, `reinforced_concrete`, **`gypsum`**) i presetów grawitacji
- [`biotopo/formwork_materials.py`](biotopo/formwork_materials.py) — baza 14 materiałów zalewowych (pianki PU, żywice 2K, betony/UHPC, gips, silikon), 9 zbrojeń włóknistych/prętowych oraz kalkulator kompozytu, ciśnienia zalewu, reologii wlewu i egzotermii
- [`biotopo/ai/param_assistant.py`](biotopo/ai/param_assistant.py) — konwersacyjny Asystent Parametrów (multi-provider + most Grok Bot + fallback offline)
- [`biotopo/engine/`](biotopo/engine/) — solver Hex8 MES (w tym **dwumateriałowy `final_check` powłoka+rdzeń** oraz symetria optymalizatora), mechanizmy zakłóceń eksploracyjnych (**SGLD** z **Cosine Annealing**, **Spatial Dropout** i powtarzalnym **Seed**) oraz **Algorytm Genetyczny (GA)** / Pareto / MAP-Elites, linie naprężeń **Wolffa 3D** i oś czasu wzrostu (`wolff_fields.py`), kanały naczyniowe **Murraya** (`vascular.py`), generator podpory drzewiastej z równowagi sił (`tree_statics.py`), synteza SDF (12 form konstrukcyjnych, płaskie połacie `flat_top`, świetliki płyt, tryb makiety `scale_model_mode`, eksport `skeleton.json`, audyt grubości ścianek EDT), silnik szalunkowy/odlewniczy (`formwork.py`: szalunek tracony, zrywalny V-groove, forma 2-częściowa ZIP, jednoczęściowa forma otwarta `open_top` z raportem podcięć), precyzja B-Rep (`manifold3d`), render 4-rzutowy i jednowidokowy HD (`1920×1080+`, `transparent_bg`)
- [`biotopo/print3d/`](biotopo/print3d/) — analiza DfAM pod dyszę FDM, automatyczny obrót na stole, bioniczny podział druku (5 stylów szwów, luz montażowy, *Stress-Guided Cut*, kołki Ø4.2 mm) oraz **Reality Bridge** (`reality_bridge.py`: kupony kalibracyjne i kompensacja empiryczna)
- [`biotopo/bridges/`](biotopo/bridges/) — mosty FreeCAD 1.1 i Blender 4.2
- [`tests/`](tests/) — testy automatyczne (`pytest`)

---

## Inspiracje Naukowe i Twórcy (Scientific Lineage)

Algorytmy optymalizacji topologicznej, mechaniki materiałów, geometrii różniczkowej oraz form bionicznych w BioTop Studio wyrastają bezpośrednio z dorobku pionierów biomechaniki, matematyki, fizyki i architektury strukturalnej:

- **Julius Wolff** — *Prawo Wolffa* (adaptacja gęstości tkanki kostnej wzdłuż głównych trajektorii naprężeń).
- **Rik Huiskes** — matematyczne modelowanie przebudowy kości napędzanej gęstością energii odkształcenia (*strain-energy bone remodeling* z *lazy zone*).
- **Claus Mattheck** — metody *SKO (Soft Kill Option)* oraz *CAO (Computer Aided Optimization)* inspirowane wzrostem drzew i redukcją koncentracji naprężeń karbowych ($K_t$).
- **Cecil D. Murray** — *Prawo Murraya* rządzące optymalną hierarchią rozgałęzień i doborem średnic w układach transportowo-nośnych.
- **Martin P. Bendsøe & Ole Sigmund** — metoda *SIMP (Solid Isotropic Material with Penalization)* stanowiąca fundament współczesnej optymalizacji topologicznej MES.
- **Richard von Mises** — hipoteza wytrzymałościowa energii odkształcenia postaciowego (kryterium naprężeń redukowanych von Misesa w projektowaniu granicznym).
- **Yves Bouligand** — helikoidalne mikrostruktury kompozytowe (*Bouligand helicoid plywood*), zapewniające odporność na pękanie w pancerzach skorupiaków.
- **Alan Turing** — morfogeneza i samoorganizujące się wzorce reakcji-dyfuzji w strukturach biologicznych.
- **D'Arcy Wentworth Thompson** — klasyczne dzieło *On Growth and Form* łączące geometrię fizyczną z morfologią organizmów żywych.
- **Ernst Haeckel** — *Kunstformen der Natur* oraz mikroarchitektura krzemionkowych okrzemek i promienic (*Radiolaria*).
- **Antoni Gaudí** — naturalne łuki kateneralne i odwrócone modele funikularne pracujące na czyste ściskanie.
- **Frei Otto** — ultralekkie membrany napięte, powłoki antyklastyczne i optymalne sieci minimalne inspirowane błonami mydlanymi.
- **Santiago Calatrava** — biomorficzne szkielety inżynierskie, żebra przestrzenne i ekspresyjne ustroje prętowo-łukowe.
- **Neri Oxman** — *Material Ecology*, projektowanie gradientowe (*functionally graded materials*) oraz synteza struktur o zmiennej sztywności i porowatości.
- **Buckminster Fuller** — kopuły geodezyjne, sieci *diagrid* i maksymalna wytrzymałość przestrzenna przy minimalnej masie.
- **Alan Hugh Schoen** — odkrycie minimalnej powierzchni okresowej **Gyroid (TPMS)** o znakomitym stosunku wytrzymałości do gęstości.
- **Hermann Schwarz** — potrójnie okresowe powierzchnie minimalne **Schwarz P** oraz **Schwarz D** (*Diamond TPMS*).
- **Georgy Voronoi & Joseph Plateau** — teselacje Woronoja oraz prawa równowagi błon i pian komórkowych Plateau.
- **Gabriel Taubin** — wygładzanie siatek trójkątnych z zachowaniem objętości ($\lambda|\mu$ *Taubin smoothing*).
- **Oliver Heaviside** — gładka projekcja funkcji skokowej Heaviside'a do wyostrzania granic pól gęstości w filtracji topologicznej.

---

## Uruchamianie testów

```bash
PYTHONPATH=. .venv/bin/pytest tests/ -v
```

Więcej wskazówek dla kontrybutorów (konfiguracja `.venv`, wytyczne PR, ochrona trybu Zero-Bias) znajduje się w pliku [`CONTRIBUTING.md`](CONTRIBUTING.md).

---

## Licencja

**BIOTOP / BioTop Studio** jest udostępniane w modelu **podwójnej licencji (Dual-License)** — szczegóły w pliku [`LICENSE`](LICENSE):

- **Użytek niekomercyjny:** bezpłatny dla zastosowań niekomercyjnych, naukowych, akademickich, edukacyjnych oraz hobbystycznych na warunkach **PolyForm Noncommercial License 1.0.0**.
- **Użytek komercyjny:** każde wykorzystanie komercyjne, zarobkowe lub wdrożenie w podmiotach komercyjnych wymaga **uprzedniego pisemnego zezwolenia oraz indywidualnej licencji komercyjnej od autora**.

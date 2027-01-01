# BIOTOP — BioTop Studio (Stwarzanie Organiczne / Creating Instead of 3D Printing)

![BIOTOP Hero Showcase](docs/showcase/03_biotop_hero_banner.png)

> 🌐 **Język / Language:** 🇬🇧 **[English (`README.md`)](README.md)** · 🇵🇱 Polski (poniżej)
>
> **`v1.8.0`** | **`Python 3.10+`** | **`FFT RVE + Hex8 MES · Tsai-Wu · Wyboczenie · BioTop-Bench`** | **`wgpu/Numba · 37-Tool MCP 2.0 + 3D App`** | **Dual-License: [`PolyForm NC 1.0.0 / Commercial`](LICENSE)**
>
> 🌐 **[QuantumIdea.pl](https://quantumidea.pl)** · **[QuantumIdea.tech](https://quantumidea.tech)** · ✨ **[Dusza Projektu](docs/DUSZA_PROJEKTU.md)** · 📋 **[Changelog](CHANGELOG.md)** · 🤝 **[Contributing](CONTRIBUTING.md)** · 🔒 **[Security](SECURITY.md)**

Środowisko projektowania bionicznego, dwuskalowej optymalizacji topologicznej 3D (**Hex8 MES**), morfogenezy SKO prowadzonej naprężeniami oraz struktur szalunkowych/zalewowych (**Formwork**) z przygotowaniem do druku 3D (**DfAM**), bioluminescencyjnym interfejsem Web UI 3D, wieloagentowym wsparciem AI oraz pełnym zestawem interfejsów zewnętrznych (**HTTP REST/OpenAPI**, **Python SDK**, **Zdalny CLI**, **MCP**).

---

## 🌱 Nowość w 1.7: Atlas

![Atlas, pierwszy ekran](docs/showcase/07_atlas_start.jpg)

1. **Napisz, czego potrzebujesz**, np. „dach nad dwoma autami i śnieg”. AI proponuje siły, Ty je zatwierdzasz.
2. **Obejrzyj bryłę i zmień ją słowami**: „lżejsze oparcie”, „grubsze nogi z tyłu”.
3. **Kliknij „Policz”**: program sprawdza gotową bryłę i mówi „Wytrzyma”, „Nie wytrzyma” albo „Nierozstrzygnięte”, z powodem.
4. **Zabierz do druku**: STL, 3MF i podział na części, które się zazębiają.

**Bez kluczy i bez opłat za API:** wybierz „Mój czat”, skopiuj polecenie do ChatGPT, Gemini, Groka albo Claude i wklej odpowiedź. **Studio** ma wszystkie ustawienia w tym samym stylu, a dawny ekran zostaje w menu jako „Widok klasyczny”.

| Hala 20 × 40 m | Studio |
| :---: | :---: |
| ![Hala w Atlasie](docs/showcase/08_atlas_hall.jpg) | ![Studio w Atlasie](docs/showcase/09_atlas_studio.jpg) |

> Wynik kontroli to obliczenie sklejonej bryły z jednego materiału, a nie projekt budowlany. Duże budynki wychodzą dziś cięższe, niż trzeba: siatka nie pokazuje jeszcze cienkiego poszycia.

---

## ⬇️ Pobierz i zainstaluj (najnowsza wersja)

👉 **[Pobierz najnowszą wersję (`v1.8.0`)](https://github.com/inzbomba/BioTop-Revolution/releases/latest)**

Wolisz dawny program? **BioTop Classic 1.5.x** zostaje do pobrania: [wydanie v1.5.1](https://github.com/inzbomba/BioTop-Revolution/releases/tag/v1.5.1), gałąź [`classic-1.5`](https://github.com/inzbomba/BioTop-Revolution/tree/classic-1.5). Jego kontrola wytrzymałości jest mniej ostra niż w 1.8.

> **Wskazówka — nie wiesz co pobrać?** Pomiń `Source code (zip/tar.gz)` na dole strony Releases — pobierz pojedynczy instalator dla swojego systemu z tabeli poniżej:

| System | Co pobrać (z Releases) | Jak zainstalować (1 krok) | Codzienne uruchamianie |
| :--- | :--- | :--- | :--- |
| **Windows** | `BioTopStudio-Setup-1.8.0.exe` *(zalecany instalator 1-klik)* | Kliknij dwukrotnie `.exe` i przejdź kreator (automatycznie zainstaluje Python 3.12 + `.venv` + skrót na Pulpicie). *Z ZIP/źródeł:* uruchom `install_windows.bat` (GUI) lub `install_windows_cli.bat` (terminal). | Skrót **BioTop Studio** na Pulpicie / w Menu Start lub `start_windows.bat` |
| **macOS** | `BioTopStudio-1.8.0-macos.dmg` | Otwórz `.dmg`, przeciągnij **BioTop Studio.app** do **Applications** i uruchom. *Ze źródeł:* `./install_mac_linux.sh`. | **BioTop Studio.app** lub `./start_mac_linux.sh` |
| **Linux** | `biotop-studio_1.8.0_all.deb` *(Ubuntu/Debian)* lub `BioTopStudio-1.8.0-linux.tar.gz` | `.deb`: `sudo apt install ./biotop-studio_*.deb` · `.tar.gz`: rozpakuj i uruchom `./install_mac_linux.sh`. | Menu aplikacji **BioTop Studio** lub `./start_mac_linux.sh` |

---

## Showcase — Morfogeneza & Linie Naprężeń Wolffa 3D

| Morfogeneza SGLD + Prawo Wolffa (Growth Timeline) | Obrót 360° & Strumienie Naprężeń Wolffa 3D |
| :---: | :---: |
| ![BIOTOP Morphogenesis Growth](docs/showcase/01_morphogenesis_growth.gif) | ![BIOTOP Wolff Streamlines Turntable](docs/showcase/02_wolff_turntable.gif) |
| *Iteracyjna ewolucja struktury nośnej z zapisem klatek wzrostu (`growth_frames`)* | *Główne linie rozciągania (amber) i ściskania (cyan) na geometrii bionicznej* |

> **🎬 3D Render Studio („Żywa Stwarzarka”), Tryb Kino & Story Reel `.webm`:** Wbudowany viewport 3D oferuje **3D Render Studio** (proceduralne IBL Z-up, miękkie cienie `☀️ Cienie`, 15 profili PBR dla materiałów, 4 presety oświetlenia: `BioLab`, `Studio`, `Clay`, `Dramatic`, bioluminescencyjny shader **🦴 RTG Fresnela**, animowany **🔬 Skan CT z wypełnieniem przekroju *Stencil Cap***, animację **Żywa Morfogeneza**, **Oddychającą Konstrukcję** z ugięciem statycznym i 1. postacią drgań własnych, kurtynę porównawczą **Before / After 3D**, tryb **Click-on-Mesh**, **Tryb Kino** z telemetrią inżynierską oraz eksport **📸 Studio PNG** i reżysera klipów **1-Click Story Reel `.webm`** w formatach `16:9`, `9:16` i `1:1`; wyselekcjonowane materiały prezentacyjne znajdują się w [`docs/showcase/`](docs/showcase/)).

---

## Dlaczego BIOTOP? (Unikalne przewagi wobec Text-to-3D i klasycznego CAD)

| Wymiar | Generatory Text-to-3D AI (np. Meshy / Tripo) | Klasyczny CAD / CAE | **BIOTOP — BioTop Studio (`v1.8.0`)** |
| :--- | :--- | :--- | :--- |
| **Fundament geometrii** | Wyłącznie estetyczna, pusta skorupa bez fizyki | Ręczne rysowanie prymitywów lub drogie moduły *lattice* | **Synteza z pierwszych zasad fizyki:** dwuskalowy **FFT RVE + Hex8 MES** + wtórny **`final_check` 1:1** (wiatr, śnieg, termika, modalne Hz, powłoka+rdzeń) |
| **Interfejsy i wodoszczelność** | Często otwarte/wadliwe siatki bez tolerancji | Precyzyjny B-Rep, ale trudna organika | **Hybryda SDF + `manifold3d` B-Rep:** organiczne struktury + deterministyczne otwory śrubowe, gniazda i płaska baza (`is_watertight`) |
| **Wytwarzanie poza zwykłym drukiem** | Brak audytu DfAM i podziału funkcjonalnego | Wymaga osobnych narzędzi i pluginów | **`Splitter 2.0`** (części zazębiają się jak kości: każda gałąź cięta i łączona osobno, łączenie dobrane do miejsca, cięcie prowadzone naprężeniami, składanie sprawdzane komputerowo na kolizje), **`modular_mold`** (formy bez podcięć), **`Coated-Skeleton Fab`** (galwanizacja, błony kapilarne, natrysk) i **FGM `.3mf`** |
| **Pętla z rzeczywistością** | Brak kalibracji pod realny materiał/drukarkę | Ręczne tabele tolerancji | **Zamknięty `Reality Bridge`:** kupon `65×28×8 mm` → 5 współczynników kalibracji (skurcz, luzy, offset ścianek, nośność, zwisy) |
| **Prywatność i Agenci AI** | Chmura / brak weryfikacji fizycznej | Zamknięte licencje enterprise | **100% offline** (instalatory 1-klik + `wgpu`/Numba, sandbox VPS `BIOTOP_PUBLIC_DEMO=1` — wspólne projekty gości), **25-narzędziowy MCP 2.0 + 3D WebGL App** oraz **`BioTop-Bench` (25 zadań)** |

---

## Filary Przełomowe (*Stwarzarka Organiczna* — `v1.8.0`)

1. **Tryb Koncepcyjny Zero-Bias, 9 Rdzeni Wewnętrznych (`internal_core_mode`) & Dwuskalowa Fizyka (FFT RVE + `final_check` 1:1):**
   - Ścisłe rozdzielenie czystej optymalizacji fizycznej (`conceptual` — bez ograniczeń stołu drukarki czy dyszy) od twardego audytu DfAM (`print_3d`), z wyborem **9 architektur struktury wewnętrznej** (rdzeń kostny/Wolff, TPMS, spinodoid/Voronoi, kość ptasia z przegrodami, pusta powłoka/rura, kratownica mikro, gradient FGM, sieć Murraya, lity monolit), metryką **Core Efficiency (Bone Index)**, alertem **Technology Gap**, homogenizacją **FFT RVE** (tensor $6\times6$ `C_eff`), asymetrią rozciąganie/ściskanie oraz pełnoskalową weryfikacją **dwumateriałowego MES Hex8 (`final_check`)** (obciążenia klimatyczne, termika, analiza modalna Hz, **ortotropowy FDM Tsai-Wu**, **wyboczenie liniowe $K_G$**, **zmęczenie Goodmana**, powłoka+rdzeń).
2. **SGLD + Memetyczny Algorytm Genetyczny (`GA`) / Pareto / MAP-Elites:**
   - Wyjście z minimów lokalnych przez zakłócenia eksploracyjne (**SGLD** z **Cosine Annealing**, **Spatial Dropout** i powtarzalnym **Seed**) oraz ewolucyjne poszukiwanie nieoczywistych rodzin rozwiązań (front Pareto i archiwum różnorodności MAP-Elites).
3. **Linie Naprężeń Wolffa 3D, Żywa Morfogeneza & Kanały Naczyniowe Murraya:**
   - Śledzenie głównych trajektorii naprężeń w 3D (`trace_wolff_streamlines`) z animowanymi impulsami przepływu w WebGL, fazą organicznego wzrostu (`compute_organic_growth_phase`), shaderem **RTG Fresnela**, **CT Stencil Cap**, **Oddychającą Konstrukcją**, **Story Reel `.webm`**, eksportem pól tensorowych `.biotop.field.npz` oraz hierarchicznymi kanałami wg prawa Murraya (`build_murray_vascular_sdf`).
4. **Splitter 2.0 (`Interlocking`), `modular_mold`, `Coated-Skeleton Fab`, FGM `.3mf` & `Reality Bridge`:**
   - **`Splitter 2.0` (`interlocking.py`):** duży model staje się częściami, które łączą się tak, jak robi to natura: staw kłykciowy z kanałem na cięgno (`condyle_tendon`), kliny łuku zamknięte zwornikiem (`voussoir_wedge`), klocki osteomorficzne (`osteomorphic_tia`), stożkowy jaskółczy ogon (`tapered_dovetail`) i bagnet do gałęzi (`branch_bayonet`), a do tego szwy faliste, czaszkowe i skośne. Te same siły, z których wyrósł kształt, prowadzą podział: zależnie od stylu odsuwają cięcie od szczytów naprężeń albo ustawiają kąt złącza. Przy złączach zazębiających się program sprawdza, czy części wsuną się bez kolizji, i zapisuje kolejność składania (`assembly_manifest.json`). Najpierw wydrukuj małą próbkę, żeby dobrać luz do swojej drukarki.
   - **Formwork & `modular_mold`:** drukowane szalunki tracone, zrywalne, jednoczęściowe formy otwarte (`open_top`), formy 2-częściowe ZIP oraz **wielosektorowe formy samoklinujące bez podcięć (`modular_mold`)** z kalkulatorem dla **14 materiałów zalewowych** i **9 zbrojeń**.
   - **`Coated-Skeleton Fab`:** audyt i kompozytowy MES szkieletów pod **galwanizację Cu/Ni/Cr** (ekranowanie Faradaya), **kąpiel kapilarną** (*efekt skrzydła ważki* `dip_membrane_bridge`) oraz **natrysk (`spray_skin`)**.
   - **Eksport FGM `.3mf` i zamknięty `Reality Bridge`:** wielomateriałowe pakiety `.3mf` z modyfikatorami wypełnienia dla Bambu Studio / OrcaSlicer / PrusaSlicer oraz domknięta pętla 5 współczynników kalibracji z kuponu `65×28×8 mm`.
5. **Architektura, Studio 3D, `BioTop-Bench` & 25-Narzędziowy MCP 2.0:**
   - Kreatory statyki architektonicznej (`arch_statics`, `shell_formfinding`, `tree_statics`), idealnie płaskie dachy `plate` (`flat_top`), mapa naprężeń płyty ze świetlikami (`plate_stress_map`), tryb makiety (`scale_model_mode`), edycja stref **`Click-on-Mesh` 3D**, panel **Pause & Steer AI Deck**, **sandbox VPS (`BIOTOP_PUBLIC_DEMO=1` — uwaga: goście współdzielą projekty i pliki)**, **siatka pomiarowa dla Vision Critica**, **`BioTop-Bench` (benchmark 25 zadań fizyki 3D dla agentów AI)**, strumień **SSE (`/api/events`)** z anulowaniem obliczeń (`cancel_event`), przenośna akceleracja **`wgpu` + `numba` + Narrow-Band SDF** (niepodpięty prototyp R&D `Sparse Block SDF` / `Matrix-Free Hex8`) i **25-narzędziowy serwer MCP 2.0** (Streamable HTTP `/mcp`, Resources, Prompts i wbudowany **WebGL 3D Viewer MCP App**).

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
- 🤖 **Instrukcja Asystentów AI i OpenClaw (`biotopo.ai_exchange.v1`):** [Polski (`INSTRUKCJA_ASYSTENTOW_AI.md`)](docs/INSTRUKCJA_ASYSTENTOW_AI.md) · [English (`AI_ASSISTANTS_GUIDE_EN.md`)](docs/AI_ASSISTANTS_GUIDE_EN.md) — dwukierunkowa wymiana danych z **OpenClaw**, **Antigravity IDE**, **Claude**, czatami WWW, Asystentem Parametrów oraz automatyzacją botów (`/llms.txt`, `/api/ai/exchange/*`, `/api/ai/assistant/*`, `./biotop_cli.sh exchange`).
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
- [`biotopo/mcp_server.py`](biotopo/mcp_server.py) — serwer MCP (`biotopo-studio`, **20 narzędzi** w tym `biotopo_final_check` i `biotopo_coating_audit`) dla agentów AI
- [`biotopo/models.py`](biotopo/models.py) — modele Pydantic `BionicSpec`, `FormworkSettings` i 11 wbudowanych presetów (w tym szalunki i formy odlewnicze)
- [`biotopo/materials.py`](biotopo/materials.py) — baza materiałów konstrukcyjnych/druku (w tym `concrete`, `reinforced_concrete`, **`gypsum`**) i presetów grawitacji
- [`biotopo/formwork_materials.py`](biotopo/formwork_materials.py) — baza 14 materiałów zalewowych (pianki PU, żywice 2K, betony/UHPC, gips, silikon), 9 zbrojeń włóknistych/prętowych oraz kalkulator kompozytu, ciśnienia zalewu, reologii wlewu i egzotermii
- [`biotopo/ai/param_assistant.py`](biotopo/ai/param_assistant.py) — konwersacyjny Asystent Parametrów (multi-provider + fallback offline)
- [`biotopo/engine/`](biotopo/engine/) — dwuskalowa homogenizacja **FFT RVE** (`fft_homogenization.py`), solver Hex8 MES (w tym **dwumateriałowy `final_check` powłoka+rdzeń**, obciążenia klimatyczne/termiczne/modalne i symetria optymalizatora), **SGLD** + **GA / Pareto / MAP-Elites**, linie **Wolffa 3D** i faza wzrostu (`wolff_fields.py`), kanały **Murraya** (`vascular.py`), kreatory statyki (`arch_statics.py`, `shell_formfinding.py`, `tree_statics.py`), synteza SDF, silnik szalunkowy i formy wielosektorowe (`formwork.py`, `modular_mold.py`), szkielety powlekane (`coated_skeleton.py`), przenośna akceleracja **`compute_backend.py` / `narrow_band_sdf.py` / `gpu_kernels_wgpu.py`**, precyzja B-Rep (`manifold3d`) i render 4-rzutowy
- [`biotopo/print3d/`](biotopo/print3d/) — analiza DfAM pod dyszę FDM, automatyczny obrót na stole, **`Splitter 2.0` (`interlocking.py`: 5 rodzin zazębiających się złączy bionicznych + `assembly_manifest.json`)**, eksport wielomateriałowy **FGM `.3mf` (`export_3mf.py`)** oraz domknięty **Reality Bridge** (`reality_bridge.py`: kupony kalibracyjne i 5 współczynników kompensacji empirycznej)
- [`biotopo/bridges/`](biotopo/bridges/) — mosty FreeCAD 1.1 i Blender 4.2
- [`tests/`](tests/) — testy automatyczne (`pytest`)

---

## Inspiracje Naukowe i Twórcy (Scientific Lineage)

Algorytmy optymalizacji topologicznej, mechaniki materiałów, geometrii różniczkowej oraz form bionicznych w BioTop Studio wyrastają bezpośrednio z dorobku pionierów biomechaniki, matematyki, fizyki i architektury strukturalnej:

- **Julius Wolff** — *Prawo Wolffa* (adaptacja gęstości tkanki kostnej wzdłuż głównych trajektorii naprężeń).
- **Rik Huiskes** — matematyczne modelowanie przebudowy kości napędzanej gęstością energii odkształcenia (*strain-energy bone remodeling* z *lazy zone*).
- **Claus Mattheck** — metody *SKO (Soft Kill Option)*, która naśladuje przebudowę kości, oraz *CAO (Computer Aided Optimization)*, która naśladuje wzrost drzew i łagodzi naprężenia w karbach ($K_t$).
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

# Instrukcja Użytkownika — BIOTOP (BioTop Studio)

**BIOTOP — Stwarzanie Organiczne** to środowisko inżynierskiego projektowania bionicznego, optymalizacji topologicznej 3D metodą elementów skończonych (**Hex8 MES**) oraz przygotowania do druku 3D (**DfAM**). Łączy generowanie geometrii przez AI (modele lokalne, CLI, API oraz integrację MCP z Antigravity), fizykę opartą o wzorce natury i eksport CAD/3D (STL, OBJ, PLY, STEP, FreeCAD, Blender).

---

## Spis treści

1. [Wymagania i uruchamianie aplikacji](#1-wymagania-i-uruchamianie-aplikacji)
2. [Koncepcja 4-etapowego potoku i strategia *Charakter Najpierw*](#2-koncepcja-4-etapowego-potoku-i-strategia-charakter-najpierw)
3. [Przegląd interfejsu Web UI](#3-przegląd-interfejsu-web-ui)
4. [Zakładka 1: ✨ AI Projektant, Charakter, Presety i Pętla Krytyka](#4-zakładka-1--ai-projektant-charakter-presety-i-pętla-krytyka)
5. [Zakładka 2: 🌍 Materiał & Siły](#5-zakładka-2--materiał--siły)
6. [Zakładka 3: 🧬 Bionika & Siatka](#6-zakładka-3--bionika--siatka)
7. [Geneza Koncepcyjna (`QuantumIdea.pl` & `QuantumIdea.tech`), zakładka 💡 Idea & Wzorce, Eksploracja Neuronowa i GA](#7-geneza-koncepcyjna-quantumideapl--quantumideatech-zakładka--idea--wzorce-eksploracja-neuronowa-i-ga)
8. [Centralny Widok 3D i narzędzia inspekcji](#8-centralny-widok-3d-i-narzędzia-inspekcji)
9. [Prawy panel analityczny (MES, DfAM, Stół drukarki, Strefy)](#9-prawy-panel-analityczny-mes-dfam-stół-drukarki-strefy)
10. [Zapisywanie projektów, eksport i integracja FreeCAD / Blender](#10-zapisywanie-projektów-eksport-i-integracja-freecad--blender)
11. [Praktyczne scenariusze pracy krok po kroku](#11-praktyczne-scenariusze-pracy-krok-po-kroku)
12. [Rozwiązywanie problemów (FAQ)](#12-rozwiązywanie-problemów-faq)

---

## 1. Wymagania i uruchamianie aplikacji

### Wymagania systemowe
- **System operacyjny:** Linux, macOS lub Windows (Python 3.10+, zalecane 3.11–3.12, albo Docker).
- **Opcjonalne narzędzia zewnętrzne:**
  - **FreeCAD 1.1 (`freecad` / `freecadcmd`)** — do eksportu plików `.FCStd` i `.STEP` oraz uruchamiania okna CAD.
  - **Blender 4.2 (`blender`)** — do eksportu sceny `.blend` i podglądu w Blenderze.
  - **Ollama** (`127.0.0.1:11434`) lub **Claude Code CLI** (`claude`) — do lokalnego albo abonamentowego projektowania AI bez podawania kluczy API w kodzie.
  - **Zmienne środowiskowe dla płatnych API AI (opcjonalne):** `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `XAI_API_KEY`. Najprościej wpisać klucz w programie: **Kto tworzy** → **Podłącz**.

### Sposoby uruchamiania i zamykania

1. **Uniwersalny starter (Windows / macOS / Linux / Docker):**
   ```bash
   # Windows:
   install_windows.bat   # pierwsze uruchomienie (auto-Python 3.12 + .venv + skrót)
   start_windows.bat     # codzienne uruchamianie

   # macOS / Linux:
   ./start_mac_linux.sh
   # lub:
   python3 start.py
   python3 start.py --doctor   # diagnostyka RAM/CPU i wykrytego profilu
   python3 start.py --update   # aktualizacja z zachowaniem workspace/ i .env

   # Docker:
   docker compose up --build
   ```
   Plik logów i dane projektów zapisywane są w `workspace/`.

2. **Bezpośrednio w terminalu (`run_studio.sh` lub `main.py`):**
   ```bash
   ./run_studio.sh --host 127.0.0.1 --port 8080
   ```
   Po uruchomieniu otwórz w przeglądarce adres **`http://127.0.0.1:8080`**.

3. **Tryb bezokienkowy (CLI generatora w `main.py`):**
   ```bash
   .venv/bin/python main.py --preset femur_cantilever --export-cad
   .venv/bin/python main.py --prompt "Wspornik z PETG na 250 N" --provider heuristic_bionic
   ```

4. **Zamykanie aplikacji z poziomu przeglądarki:**
   Kliknij czerwony przycisk **`⏻`** w prawym górnym rogu nagłówka — wyśle żądanie bezpiecznego zamknięcia serwera (`POST /api/server/shutdown`).

---

## 2. Koncepcja 4-etapowego potoku i strategia *Charakter Najpierw*

Każdy projekt w BIOTOP przechodzi przez **4 rozdzielone etapy obliczeniowe**:

| Etap | Nazwa w UI | Co robi system | Czas / przeznaczenie |
| :--- | :--- | :--- | :--- |
| **Etap 1** | **1. Koncept & Wymiary** | Tworzy natychmiastowy szkic domeny (`bounding_box_mm`), stref mocowania/sił (`zones`) i krzywych organicznych (`strokes`) oraz szacuje mieszczący się stół drukarki. | Ułamki sekundy. Idealny do szybkiej kontroli proporcji i gabarytów przed długimi obliczeniami. |
| **Etap 2** | **2. Fizyka MES 3D** | Uruchamia dwuskalowy solver **Hex8 MES** + optymalizację topologiczną z uwzględnieniem homogenizowanej sztywności wybranego wzorca bionicznego i generuje wokselowy podgląd naprężeń (`latest_fem_preview.ply`). | Sekundy. Pozwala ocenić współczynnik bezpieczeństwa `SF` i ścieżki sił. |
| **Etap 3** | **3. Siatka HD & CAD** | Tworzy wygładzoną siatkę 3D (Tight-AABB SDF + wygładzanie Taubina) i nakłada dokładne wycięcia B-Rep CAD (`manifold3d`: otwory pod śruby, płaska podstawa, wydrążenie skorupy). | Od kilku do kilkudziesięciu sekund w zależności od jakości (`draft`..`ultra`). |
| **Etap 4** | **4. Druk 3D & Podział** | Analizuje drukowalność **DfAM** (wodoszczelność, masa, objętość, koszt w PLN, najlepsza orientacja na stole, nawisy, podpory, czas druku, wokselowy audyt grubości ścianek EDT pod dyszę FDM) oraz opcjonalnie tnie model szwami bionicznymi (lub płasko) z luzem montażowym, omijaniem szczytów naprężeń MES i gniazdami pod kołki `Ø4.2 mm`. | Sekundy. Gotowe pliki `.stl` / `.zip` do slicera. |

> **Ważne:** Serwer cache'uje wyniki Etapu 2 (MES) i Etapu 3 (Siatka). Jeśli zmienisz wyłącznie profil drukarki, średnicę dyszy lub wymiary stołu w Etapie 4, siatka i MES **nie są przeliczane ponownie** — aktualizacja trwa ułamek sekundy.

### Strategia *Charakter Najpierw (Character-First Two-Scale FEM)*
W przeciwieństwie do klasycznych programów, które najpierw liczą jednolity blok, a dopiero na końcu dodają teksturę, w BIOTOP najpierw wybierasz **charakter bioniczny** (np. *Kość gąbczasta*, *Voronoi 3D*, *Gyroid*) oraz **formę konstrukcyjną** (np. *Powłoka Pełna*, *Ażurowa*, *Geodezyjna Powłoka Diagrid*, *Monokok Żebrowany*, *Membrana Napięta*, *Hiper-Przestrzenna 3D* lub strefowy miks form). Solver MES już na Etapie 2 uwzględnia efektywną sztywność i koncentrację naprężeń danej mikrostruktury, a między iteracjami AI działa **morfogeneza SKO prowadzona MES** (pogrubianie węzłów o wysokim $K_t$, odchudzanie stref martwych, dodawanie łuków i zastrzałów).

### Paradygmat Pierwszych Zasad (Zero-Bias) & Dusza Projektu
BIOTOP powstał wokół zmiany paradygmatu projektowania i wytwarzania: zamiast powielać przyzwyczajenia tradycyjnego CAD (ortogonalne klocki, zbędne monolity, symetria z nawyku), dążymy od **pierwszych zasad fizyki** do konstrukcji maksymalnie optymalnej (**Zero-Bias**). **Natura** jest tu wzorcem pozwalającym oderwać się od tradycyjnych schematów myślenia.

> **Dusza Projektu — Preludium technologii przyszłości (zero ograniczeń technologii produkcji):**
> - **🌌 Tryb Koncepcyjny (`design_scope = "conceptual"`):** odrzucamy **wszelkie** ograniczenia dzisiejszych technologii wytwarzania. Zamiast pełnych bloków projektujemy **struktury wewnętrzne** na wzór kości (warstwa korowa + beleczki Wolffa), powierzchnie minimalne TPMS, rdzenie ptasie z przegrodami lub **pustą powłokę/rurę** (materia wyłącznie na powierzchni, jak przy modelowaniu blachy falą lub polem). Gdy użytkownik zażyczy sobie obiekt z litego materiału (beton, żelbet, metal), nadal nie ograniczamy się problemami produkcyjnymi typu *„jak zrobić szalunek”*.
> - **🖨️ Tryb Druku 3D / Szalunek (`design_scope = "print_3d"`):** to **jedyny tryb**, w którym trzymamy się realnych dzisiejszych metod produkcji (stół, dysza, min. ścianka 3D EDT, zwisy, wypełnienie slicera, ażur STL, drenaż oraz realne szalunki i formy `Formwork`).
> - **Sterowanie wnętrzem (`bionic.internal_core_mode`) & podgląd:** w zakładce **🖨️ Wytwarzanie** (zarówno w trybie Koncepcyjnym, jak i przy `bionic_infill` w Druku 3D zamiast kratki slicera) wybierzesz architekturę wnętrza, sprawdzisz **Efektywność Rdzenia (Indeks Kości)**, baner **Luki Technologicznej** oraz prześwietlisz bryłę w widoku **🦴 RTG** lub animowanym **🔬 Skan CT**.
> - Pełny manifest i katalog 9 struktur wewnętrznych: [`DUSZA_PROJEKTU.md`](DUSZA_PROJEKTU.md) (dostępny też w `/help?doc=soul`).

---

## 3. Przegląd interfejsu Web UI

Interfejs składa się z **5 głównych obszarów**:

1. **Nagłówek (`<header>`):**
   - Logo **BIOTOP** i podtytuł systemu.
   - Przełącznik języka **`PL`** / **`EN`**.
   - Przełącznik motywu ciemny **`🌙`** / jasny **`☀️`**.
   - **`📁 Projekty`** — otwiera Menedżer Projektów (`.biotop.json`).
   - **`⚙️ FreeCAD 1.1`** i **`🎨 Blender 4.2`** — eksportuje projekt i otwiera w zewnętrznym programie 3D.
   - Szybkie pobieranie: **`⬇️ STL (Druk 3D)`**, **`⬇️ STEP (Gniazda)`**, **`🎨 PLY (Naprężenia)`**.
   - **`📖 Instrukcja`** (otwiera wbudowaną dokumentację `/help` z obsługą przełącznika języka **PL** / **EN** zsynchronizowanego z interfejsem) oraz **`🔌 API`** (otwiera dokumentację Swagger `/docs`).
   - **`⏻`** — bezpieczne zamknięcie serwera BIOTOP.

2. **Pasek Etapów (Stepper Bar):**
   - Przyciski etapów `1` → `2` → `3` → `4` z kolorowymi kropkami statusu (gotowy / nieaktualny / oczekujący).
   - **`🔄 Auto-przebudowa`** — przełącza automatyczne przeliczanie po przesunięciu suwaków vs tryb ręczny (pojawia się przycisk **`⚡ Przebuduj teraz`**).
   - **`Tryb Krok-po-Kroku`** — po załadowaniu presetu lub wygenerowaniu z AI zatrzymuje się na **Etapie 1**, abyś mógł najpierw sprawdzić i skorygować wymiary przed uruchomieniem MES.
   - **`▶ Następny Etap`** — przechodzi do kolejnego niepoliczonego etapu.
   - **`⚡ Auto 1→4`** — przelicza od razu cały potok do Etapu 4.

3. **Lewy panel boczny** z zakładkami: **✨ AI Projektant**, **🌍 Materiał & Siły**, **🧬 Bionika & Siatka**, **🖨️ Wytwarzanie** (przełącznik `🌌 Koncepcyjny` vs `🖨️ Druk 3D / Szalunek`, profile drukarek, strategie struktury STL i `Formwork`) oraz **💡 Idea & Wzorce**.
4. **Centralny Widok 3D** (płótno WebGL Three.js z paskiem narzędzi i legendą).
5. **Prawy panel analityczny** (Aktywność Live, MES 3D, DfAM, Stół drukarki i podział, masa w innych materiałach, lista stref brzegowych).

---

## 4. Zakładka 1: ✨ AI Projektant, Charakter, Presety i Pętla Krytyka

### Krok 1: Charakter Konstrukcji (AI + MES)
- **Charakter bioniczny (wzór natury) — 14 opcji:**
  - `auto_supreme` (`🌟 Auto-Fuzja Natury`) — adaptacyjne połączenie najlepszych strategii.
  - `hybrid_mix` (`☑️ Własny Miks Strategii`) — mieszanka wybranych poniżej checkboxów.
  - `trabecular_bone` (`🦴 Kość Gąbczasta / Trabekularna + Kora`)
  - `plant_venation` (`🌿 Rośliny: Unerwienie Liścia (Victoria amazonica)`)
  - `arboreal_canopy` (`🌳 Rośliny: Kolumny Drzewiaste & Korzenie`)
  - `bamboo_nodes` (`🎋 Rośliny: Łodyga Bambusa (Węzły & Fibonacciego)`)
  - `honeycomb_diatom` (`🐝 Plastry Miodu & Okrzemki`)
  - `nautilus_spiral` (`🐚 Muszla Nautilusa`)
  - `euplectella_glass` (`🧽 Gąbka Szklana Euplectella`)
  - `bouligand_helicoid` (`🦞 Skorupa Bouliganda`)
  - `voronoi_truss` (`🧬 Voronoi 3D / Sieć Otwarta`)
  - `gyroid` (`🦋 Powierzchnia Minimalna Gyroid (TPMS)`)
  - `schwarz_p` (`🪸 Komórkowa Schwarz-P (TPMS)`)
  - `solid` (`🥚 Gładka Forma`)
- **Forma konstrukcyjna (`construction_mode`) — 12 opcji (10 trybów bazowych + 2 tryby fuzji):**
  - `auto_supreme` (`🌟 Auto-Fuzja Form`) — adaptacyjne strefowe połączenie form konstrukcyjnych wg naprężeń MES i geometrii.
  - `hybrid_mix` (`☑️ Własny Miks Form`) — własna mieszanka zaznaczonych checkboxów w panelu **`☑️ Miksuj formy konstrukcyjne`** (`construction_modes_mix`).
  - `solid_shell` (`🧱 Powłoka Pełna`) — kora + wypełnienie (lub wydrążona skorupa przy `hollow_wall_mm > 0`).
  - `openwork_lattice` (`🕸️ Ażurowa / Otwarta Sieć`) — otwarta na wylot kratownica Voronoi / Gyroid / Schwarz-P.
  - `skeletal_truss` (`🦴 Szkieletowa Kratownica 3D`) — zastrzały i przestrzenna kratownica prętowa 3D (diagrid).
  - `exoskeleton_ribs` (`🐚 Egzoszkielet`) — wydrążona bryła z wyraźnymi żebrami zewnętrznymi.
  - `double_skin` (`🛡️ Podwójna Powłoka Sandwich 3D`) — perforowana skóra zewnętrzna (okna) + wewnętrzny rdzeń kratownicowy.
  - `hyper_spatial` (`🌌 Hiper-Przestrzenna 3D`) — odważne formy wychodzące poza obrys z latającymi przyporami.
  - `graded_cellular` (`🫧 Komórkowa Gradientowa (FGM)`) — płynne przejście od pełnej kory w strefach wysokich naprężeń do lekkich komórek w strefach odciążonych.
  - `geodesic_diagrid` (`🔷 Geodezyjna Powłoka Diagrid (Fuller / Nervi)`) — 3-kierunkowa siatka geodezyjna (`0°/+60°/-60°`) z ażurowymi oknami.
  - `ribbed_monocoque` (`🪶 Monokok Żebrowany (Isogrid / Gładkie A + Żebra B)`) — gładka ergonomiczna powierzchnia użytkowa (A-surface) oraz głębokie żebra izogrid/Nervi po stronie rewersowej (B-surface).
  - `tension_membrane` (`🕸️ Membrana Napięta & Łuki (Frei Otto / Gaudí)`) — nośne łuki kateneralne podpierające cienką napiętą membranę.
  - **Strefowe nadpisanie per element (`OrganicStroke.mode_hint`):** każda krzywa organiczna (`spine`, `plate`, `ring`) w specyfikacji JSON/AI może mieć opcjonalne pole `mode_hint` nadpisujące lokalnie formę konstrukcyjną (np. siedzisko jako `solid_shell`, oparcie jako `geodesic_diagrid` lub `ribbed_monocoque`, nogi jako `skeletal_truss`), z płynnym przejściem w SDF.
- **Ekspansja Przestrzenna 3D (`0%`–`100%`)** oraz przycisk **`🌌 Wymuś Przestrzenną 3D`**: pozwala konstrukcji wyjść śmiałymi łukami i przyporami poza klasyczny obrys.
- **Ekspresja Bioniczna / Fantazja AI (`bionic_flair` `0%`–`100%`, domyślnie `55%`):** zsynchronizowany suwak w Zakładce 1 (`leadBionicFlair`) i Zakładce 3 (`rngBionicFlair`) sterujący zarówno dyrektywami wyobraźni dla AI, jak i głębokością rzeźbiarskiego reliefu B-surface oraz falowania łuków w SDF (z ochroną gładkości powierzchni A-surface):
- **Po co materiał (`bionic.material_purpose`, `0`–`1`, domyślnie puste):** `0` = oszczędnie: program odchudza do wymaganego zapasu z małą rezerwą. `0,5` albo puste = jak zwykle. `1` = hojnie: nic nie odchudza, daje pełniejsze gałęzie, miękkie naroża oraz grubsze i zaokrąglone siedzisko czy blat. Suwak nie zmienia sił ani wymaganego zapasu. Na gotowej bryle liczy zawsze od pierwotnego projektu, więc powrót na starą wartość daje starą bryłę.
  - `≤ 30%` — **`CAD`**: powściągliwy styl inżynierski, czyste i stonowane linie bez zbędnych ozdobników.
  - `31%–70%` — **`Rzeźbiarska`**: zbalansowana wyrazista bionika (16–22 krzywe organiczne, wyraźne łuki i żebra B-surface).
  - `≥ 71%` — **`Awangarda`**: odważna rzeźba organiczna w stylu Gaudí / Calatrava / Neri Oxman (20–28 krzywych i pogłębiony relief strukturalny).
- **Auto-dobierz metodę MES do charakteru**: automatycznie dopasowuje algorytm optymalizacji do wybranego wzorca i formy.
- **Przebudowa Post-Factum**: przycisk **`🔄 Przebuduj Obecny Model w Tym Charakterze`** przelicza aktualną geometrię w nowo wybranym wzorcu bez pisania nowego promptu.

### Siły na karcie „Decyzje AI”
Po kliknięciu **🧠 Decyzje AI** karta pokazuje też listę **Siły**: co naciska, ile i skąd ta liczba. Znacznik mówi, czy wartość jest **z Twojego opisu**, czy to **założenie AI**.

- Każdą siłę możesz wyłączyć, zmienić jej wartość albo dodać własną (ciężar w kg albo pchnięcie z boku w N; przy niutonach program podaje, ile to mniej więcej kilogramów).
- Twoje liczby program zachowuje dokładnie. Założenia AI są tylko podpowiedzią i nie narzucają kształtu.
- **Pchnięcie z boku** to 10% ciężaru, który rzecz niesie. To przybliżenie, nie norma, więc możesz wpisać własną wartość.
- Ciężar, śnieg albo wiatr przesunięty ręcznie w zakładce **Fizyka** zastępuje tę samą siłę na liście. Nic nie liczy się dwa razy.
- Po budowie lista mówi, co naprawdę **policzono**. Gdy to coś innego niż propozycja, widzisz obie liczby.
- Rzecz, która niczego nie dźwiga (wazon, rzeźba), ma pustą listę, a kontrola liczy tylko jej ciężar własny i tak to nazywa. Bez AI program bierze tylko liczby z opisu, a gdy ich nie ma, pyta, co to ma utrzymać.
- Jeśli klikniesz **Stwórz** bez podglądu, program dobierze siły sam i pokaże je po budowie. Gdy zmienisz opis, dobierze je od nowa.

Tę samą listę dostaniesz w MorfoPilocie, gdy zapytasz „Jakie siły?”, „Zaproponuj siły” albo „Co to ma wytrzymać?”. Przycisk **✅ Użyj tych sił** przenosi ją na kartę.

### 🧬 MorfoPilot AI & Asystent parametrów (`/api/ai/assistant/*`)
Rozmowa i szybki dobór parametrów konstrukcji zostały skonsolidowane w oknie **🧬 MorfoPilot AI (`Ctrl+K`)** oraz **Dyrektorze Promptów** w zakładce **✨ AI Projektant** (poprzednia osobna karta asystenta `#assistCard` została usunięta z UI). Możesz tam wydawać polecenia w języku naturalnym (dobór `bounding_box_mm`, materiału, `bio_pattern`, `construction_mode`, obciążeń, współczynnika `SF`, jakości siatki, `nozzle_mm` i `flat_base_cut`) oraz uruchamiać diagnostykę MES/DfAM. Endpointy API konwersacyjnego asystenta parametrów (`/api/ai/assistant/providers`, `/api/ai/assistant/chat`, `/api/ai/assistant/poll/{request_id}` z obsługą `claude_cli`, `codex_cli`, `ollama_local` oraz `heuristic_assistant`) pozostają w pełni aktywne dla klientów zewnętrznych.

### Opisz co chcesz zaprojektować (Silnik AI)
- **Silnik AI:**
  - **Antigravity IDE MCP** (`antigravity_mcp`) — wysyła zadanie do skrzynki MCP `biotopo-studio`, aby agenty w Antigravity zaprojektowały model i obejrzały rzuty 3D.
  - **Claude Code CLI** (`claude_cli`), **Lokalny Ollama** (`ollama_local`), **Google Gemini API** (`gemini_api`), **Claude API** (`claude_api`), **OpenAI API** (`openai_api`), **Gemini CLI** (`gemini_cli`).
  - **Natychmiastowy Syntezator Bioniczny** (`heuristic_bionic`) — działa w 100% offline i błyskawicznie bez zewnętrznych modeli LLM.
- **Model AI, Myślenie / Effort oraz uczciwe statusy wykonania:**
  - Poziomy wysiłku: `low`, `medium`, `high`, `xhigh`, `max` oraz pole na własne ID modelu.
  - Każda opcja modelu oraz dynamiczne banery informacyjne (`#aiProviderNote`, `#aiCriticNote`) pokazują **rzeczywisty tryb wykonania** na serwerze:
    - **`[Wskazówka IDE]`** — przy `Antigravity IDE MCP` wybrana nazwa modelu trafia do `workspace/ai_inbox/active_task.json` jako preferencja/wskazówka, a zadanie wykonuje model aktywny w oknie Antigravity IDE (wraz z podagentami `pro`/`flash`). Bezpośrednie wywołanie API wymaga przełączenia silnika na `OpenAI API`, `Claude API` lub `Claude Code CLI`.
    - **`[Subagenty IDE]`** — dla trybu `auto_hybrid` w `Antigravity IDE MCP`: praca jest dzielona między aktywnego agenta głównego oraz podagentów `pro` (Architekt/Krytyk) i `flash` (Budowniczy).
    - **`[Aktywne API]`** — klucz API (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`) jest wykryty i wywołania idą bezpośrednio do API dostawcy.
    - **`[Brak klucza API]`** — brak wymaganej zmiennej środowiskowej klucza w procesie serwera; baner ostrzegawczy wskazuje dokładnie, jakiej zmiennej brakuje.
    - **`[CLI]`** (lub **`[CLI/SDK]`** / **`[CLI + API Key]`**) — wywołanie bezpośrednio przez lokalne narzędzie CLI (`claude -p` lub `gemini`).
    - **`[Lokalny GPU]`** — model uruchomiony lokalnie w **Ollama** (`127.0.0.1:11434`) bez kosztów API.
- **Przykładowe prompty** (klikalne chipy): *Ażurowy Voronoi*, *Drapaczka*, *Dom bioniczny*, *Szkielet Ti64*.
- **Zdjęcia & Wideo Referencyjne:**
  - Przeciągnij obrazki lub pliki wideo na pole upuszczania, kliknij je albo wklej zrzut ekranu ze schowka (**`Ctrl+V`**) — limit pliku do **80 MB**.
  - Z filmów system automatycznie wydobywa klatki referencyjne, które mogą być analizowane przez multimodalne modele AI (Vision).
- **Praca etapowa w pętli (`Wytwórz → Oceń → Popraw`):**
  - Liczba iteracji: od `1` do `8` (domyślnie `3`).
  - Opcja *Wymuś pełne N iteracji* wymusza dalsze ulepszanie, nawet gdy bazowe normy wytrzymałościowe zostały już spełnione.
  - **Rola Krytyka (Multi-Agent):** pozwala przypisać osobny model do oceny wyrenderowanych 4 rzutów PNG (np. Antigravity Pro/Flash, Claude Opus/Sonnet/Haiku, Gemini, OpenAI, Ollama Vision lub Heurystyka offline), również z czytelną informacją o trybie wykonania (`Wskazówka IDE` / `CLI` / `Aktywne API` / `Brak klucza`).
  - W trakcie pracy pojawia się pasek postępu, przycisk **`⛔ Anuluj`** oraz galeria miniaturek każdej iteracji (kliknięcie otwiera powiększony podgląd 4 rzutów w Lightboxie).
- **Przyciski akcji AI i Galeria Wariantów:**
  - **`✨ Nowy Projekt AI`** *(gdy wybrano `Antigravity IDE MCP`: **`🤖 Wyślij Zadanie do Antigravity MCP`**)* — tworzy nowy projekt od zera na wybranym silniku AI lub wysyła zadanie do skrzynki MCP (`workspace/ai_inbox/active_task.json`).
  - **`🔧 Zmień Obecny`** — modyfikuje aktualnie otwarty model zgodnie z nowym poleceniem.
  - **`🎨 Warianty A/B/C`** — otwiera okno **Galerii Wariantów Konstrukcyjnych A / B / C**. Kliknięcie **`⚡ Generuj 3 Warianty (Szybki Draft)`** generuje w izolowanym katalogu (`workspace/outputs/variants/var_*/`, bez nadpisywania bieżącego modelu `STATE` ani `latest_bionic.stl`, z automatyczną rotacją 10 ostatnich paczek na dysku) trzy kontrastowe koncepcje (np. *Monokok Żebrowany*, *Geodezyjna Powłoka Diagrid / Kratownica*, *Auto-Supreme Hybryda 3D*), liczy dla każdej osobny **Hex8 MES**, audyt DfAM i 4-widokowy render PNG oraz wyświetla tabelę porównawczą (`Masa`, `SF`, `Max VM`, `Nawisy`, `Czas`, `Koszt`, `Cienkie %`, `Bryły`). Jednym kliknięciem **`🚀 Wybierz i przelicz w HD`** aktywujesz najlepszy wariant w pełnej jakości HD (Etap 1→4 z wycięciami B-Rep), a przycisk **`📋 Spec`** wczytuje samą specyfikację bez ciężkich obliczeń HD.
  - **`📋 Eksport / Import JSON`** — otwiera okno **Most Wymiany AI (OpenClaw / Czat Web / JSON)**, w którym skopiujesz gotowy pakiet promptu, pobierzesz pełny pakiet **`📦 Pobierz Pakiet AI (.biotop-exchange.json)`** albo wkleisz zwrócony przez dowolny czat/asystenta JSON `BionicSpec`.

### Wymiana danych z zewnętrznymi asystentami AI (OpenClaw, Antigravity, Claude, Czat Web)
Poza wbudowanymi silnikami w UI możesz połączyć BIOTOP z zewnętrznymi agentami (np. **OpenClaw** przez skill `integrations/openclaw/biotopo-studio/SKILL.md`, **Antigravity IDE** przez MCP `biotopo-studio`, **Claude Code** czy czaty WWW). Szczegółowa instrukcja krok po kroku znajduje się w zakładce **`🤖 Asystenci AI`** w Centrum Dokumentacji (`/help?doc=ai` / [`INSTRUKCJA_ASYSTENTOW_AI.md`](INSTRUKCJA_ASYSTENTOW_AI.md)).

### Etap 1: Wymiary & Gabaryty (mm) oraz Presety
- Pola **`X (mm)`**, **`Y (mm)`**, **`Z (mm)`** oraz szybkie mnożniki **`×0.5`**, **`×1.5`**, **`×2.0`**, **`×3.0`**.
- Checkbox **`Zachowaj średnice otworów (M4–M10)`** — przy skalowaniu gabarytów nie zmienia średnicy otworów pod śruby.
- Przycisk **`📐 Zastosuj Wymiary & Pokaż Szkic (Etap 1)`**.
- **9 wbudowanych presetów startowych** *(8 przycisków szybkiego wyboru w zakładce + `bionic_car_body` dostępny przez API/CLI/katalog oraz syntezator AI)*:
  1. `bionic_chair` — Fotel / Krzesło Bioniczne (`140×128×188 mm`)
  2. `openwork_voronoi_cantilever` — Wspornik Ażurowy Voronoi 3D (`200 mm`)
  3. `bionic_back_scratcher` — Drapaczka Bioniczna (`220 mm`)
  4. `bionic_house_1p_bath` — Dom Bioniczny 1P + Łazienka (Beton 3DCP, Śnieg & Wiatr, skala `1:50`)
  5. `victoria_leaf_pavilion` — Kolumna Roślinna SKO (Liść Wiktorii & Drzewo)
  6. `femur_cantilever` — Wspornik Szyjka Kości Udowej (Prawo Wolffa)
  7. `arboreal_drone_mount` — Uchwyt Drona 4× M4 (PA12-CF, przeciążenia `6g`)
  8. `gyroid_aero_bridge` — Most Łukowy Gyroid TPMS (PA12 SLS)
  9. `bionic_car_body` — Karoseria Bioniczna Monocoque (`196×92×76 mm`, skala 1:18)

---

## 5. Zakładka 2: 🌍 Materiał & Siły

### Baza 13 materiałów konstrukcyjnych i do druku 3D
Wybór materiału zmienia jednocześnie moduł Younga `E`, gęstość, granicę plastyczności `yield`, współczynnik anizotropii międzywarstwowej `z_strength_factor`, minimalną grubość detalu i szacunkowy koszt:

| ID | Materiał | Proces | E [MPa] | Wytrzymałość [MPa] | Min. detal [mm] |
| :--- | :--- | :--- | ---: | ---: | ---: |
| `pla` | PLA | FDM | 3 500 | 50 | 1.2 |
| `petg` | PETG | FDM | 2 100 | 45 | 1.2 |
| `asa` | ASA / ABS | FDM | 2 200 | 40 | 1.2 |
| `pa_cf` | PA12-CF (nylon + włókno węglowe) | FDM | 7 500 | 85 | 1.6 |
| `tpu` | TPU 95A (elastyczny) | FDM | 26 | 8 | 1.6 |
| `resin_tough` | Żywica Tough | SLA | 2 700 | 55 | 0.6 |
| `pa12_sls` | PA12 (proszek) | SLS | 1 700 | 48 | 0.8 |
| `alsi10mg` | Aluminium AlSi10Mg | DMLS | 70 000 | 230 | 0.6 |
| `ti64` | Tytan Ti6Al4V | DMLS | 110 000 | 880 | 0.5 |
| `ss316l` | Stal 316L | DMLS | 193 000 | 470 | 0.5 |
| `concrete_3dp` | Beton drukowany 3D | 3DCP | 30 000 | 3.0 *(rozciąganie)* | 40.0 |
| `concrete` | Beton konstrukcyjny C30/37 | Szalunek / Odlew | 33 000 | 3.0 *(rozciąganie)* | 15.0 |
| `reinforced_concrete` | Żelbet C35/45 + B500 | Szalunek / Prefabrykat | 36 000 | 25.0 | 35.0 |
| `gypsum` | Gips konstrukcyjny / alfa-gips | Szalunek / Odlew | 8 500 | 4.5 *(rozciąganie)* | 6.0 |
| `geopolymer` | Geopolimer / glina stabilizowana | 3DCP | 12 000 | 1.5 *(rozciąganie)* | 40.0 |
| `wood_composite` | Kompozyt drzewny (WPC) | FDM-LFAM | 4 000 | 25 | 6.0 |

### Grawitacja, przeciążenia i obciążenia zewnętrzne
- **Presety grawitacji:** `🌍 1g` (Ziemia `1.0`), `🔴 Mars` (`0.38`), `🌙 Księżyc` (`0.165`), `🛰️ 0g` (orbita) oraz suwak `0.0–5.0 g`.
- **Przeciążenie dynamiczne:** `0.5–10.0×` (np. manewry drona lub udar).
- **Uwzględnij ciężar własny konstrukcji** + **Mnożnik skali ciężaru własnego** (`0.5–50.0×`).
- **Ciężar użytkowy (`0–200 kg`, presety `80 kg`, `110 kg`, `25 kg`, `0 kg`)** zsynchronizowany z suwakiem **Siły roboczej (`0–5000 N`)** oraz opcją skalowania grawitacją (`F = m · g`).
- **Kierunek głównego obciążenia:** `Auto (AI / wg presetu)`, kierunki osiowe (`-Z`, `+Z`, `+X`, `-X`, `+Y`, `-Y`), `Ukośnie 45°` lub **`🎯 Wektor własny [dx, dy, dz]`**.
- **Obciążenia środowiskowe (architektura):** Śnieg `[kPa]` (`0–5.0`), Wiatr `[kPa]` (`0–3.0`), Kierunek wiatru (`0°–360°`).

---

## 6. Zakładka 3: 🧬 Bionika & Siatka

- **Prawo optymalizacji topologicznej (`optimizer.method`):**
  - `auto_supreme` — Auto-Fuzja MES (adaptacyjne połączenie wszystkich 4 praw).
  - `hybrid_mix` — własna mieszanka zaznaczonych praw MES.
  - `simp` — klasyczna minimalizacja podatności (SIMP / OC).
  - `stress_constrained` — optymalizacja pod limit naprężeń Von Misesa (`≤ σ_dop`).
  - `bone_remodeling` — prawo Wolffa (przebudowa tkanki kostnej według energii odkształcenia).
  - `sko_tree` — metoda SKO (Soft Kill Option) Matthecka: naśladuje przebudowę kości, czyli materiał znika tam, gdzie prawie nie pracuje. Wzrost drzewa opisuje inna jego metoda, CAO.
  - `force_form` — **forma z sił**: jedna lita część w gabarycie, najsztywniejsza przy zadanej masie. Każda siła liczy się osobno, a rządzi najgorsza. Wystarczą strefy `anchor` (podpory), `load` (siły) i ewentualnie `keep_out` oraz `solid_body`; krzywe nie są potrzebne. Podpora w kształcie `box` to ściana, której forma może się trzymać, gdzie chce; `cylinder` to stopa albo oko śruby. `volume_fraction` oznacza tu objętość części do objętości gabarytu i może być mała (od 0,01), `filter_radius_mm` to najmniejsza grubość, a `mesh_quality` ustala gęstość siatki i czas. Wzory, puste wnętrze, szalunek, śnieg i wiatr nie wpływają na kształt; program o tym mówi, a śnieg i wiatr liczy kontrola gotowej bryły. Uchwyty, gniazda i stopy wyrastają razem z formą: strefa mówi, gdzie coś ma być, a nie jaki to klocek. Dokładne zostają otwory, płaskie miejsce pod podkładkę przy każdym otworze i spód stopy na podporze. Gdy część musi mieć dokładnie podany kształt, bo do czegoś pasuje, włącz w strefie `preserve_exact_thickness`: program jej nie zmieni i napisze, że krawędzie zostały ostre.
- **Docelowa wytrzymałość (`min. SF`):** suwak `1.0–6.0×` (na bieżąco wyświetla wyliczone naprężenie dopuszczalne `σ_dop`).
- **Parametry geometrii bionicznej (zsynchronizowane z Zakładką 1):**
  - *Typ Konstrukcji* (12 trybów + checkboxy **`☑️ Miksuj formy konstrukcyjne`**), *Swoboda Przestrzenna 3D* (`0%–100%`) i *Ekspresja Bioniczna / Fantazja AI* (`0%–100%`, `rngBionicFlair`).
  - *Docelowa Frakcja Objętości* (`0.14–0.75` w suwaku; schemat dopuszcza `0.05–0.9`).
  - *Grubość Ścianki / Prętów* (`0.8–5.0 mm` w suwaku).
  - *Głębokość Faktury / Porowatość* (`0–75%`).
  - *Skala Komórek / Nerwów* (`4.5–18.0 mm`).
- **Jakość Siatki (Etap 3):**
  - `draft` — `⚡ Szkic / Szybki (380k wokseli)`
  - `standard` — `⚖️ Standardowy (1.1M wokseli)`
  - `high` — `💎 Wysoka Jakość HD (2.3M wokseli)`
  - `ultra` — `🔬 Ultra HD / Duże Detale (3.8M wokseli)`
- **Profil Sprzętowy:** `Szybki Podgląd`, `Optymalny RTX 3060 / 26GB RAM`, `Stacja Robocza HD`.
- **Dokładne wycięcia B-Rep CAD (`manifold3d`)** — ostre krawędzie otworów, gniazd i płaskich powierzchni bazowych.
- **Dokładna grubość brył `solid_body` (`preserve_exact_thickness`) i płaska podstawa (`flat_base_cut`):** strefy `solid_body` z `preserve_exact_thickness=true` zachowują zadaną grubość bez organicznego pogrubiania i wygładzania, a `flat_base_cut` przycina podstawę dokładnie do płaszczyzny `Z = Zmin` z raportem ewentualnego przesunięcia.
- **Symetria optymalizatora (`optimizer.symmetry`):** pozwala wymusić lustrzaną symetrię pól gęstości i wrażliwości w trakcie obliczeń MES względem wybranych osi (`["x"]`, `["y"]`, `["z"]`).
- **Tryb makiety architektonicznej (`scale_model_mode`), płaskie dachy (`flat_top`), ciśnienie powierzchniowe i świetliki:**
  - **`scale_model_mode`:** automatycznie pogrubia elementy cieńsze niż minimum wynikające ze średnicy dyszy drukarki, jednocześnie raportując przeliczone wymiary w skali `1:1`.
  - **Płaskie dachy (`OrganicStroke.flat_top`):** dla krzywych `kind="plate"` odcina górną powierzchnię do idealnie płaskiej połaci bez falowania kapsuł ani wybrzuszeń od żeber.
  - **Ciśnienie powierzchniowe i przycięcie obrysu:** obciążenie `surface_pressure_kpa` nakłada rozłożony nacisk bezpośrednio na płyty bez tworzenia wystających klocków sił (`add_solid_boss=False`), a `clip_to_bounding_box` twardo przycina wynikową geometrię do gabarytu `bounding_box_mm`.
  - **Mapa naprężeń płyty i świetliki:** widok top-down naprężeń płyty pozwala automatycznie wycinać świetliki w strefach o niskim naprężeniu (`fenestration_max_area_pct`, `fenestration_stress_threshold_mpa`).
  - **Podpora drzewiasta z równowagi sił (`tree_statics`):** dedykowany generator tworzy 3D rozgałęzione kolumny drzewiaste spełniające równowagę sił pod dachem o zadanym ciśnieniu.
- **🧪 Szalunki & Odlewy (Formwork)** — przełącza model z litego wydruku na **strukturę szalunkową lub formę odlewniczą** do wypełnienia materiałami płynnymi i zbrojeniem:
  - **Tryby (`mode`):** `stay_in_place` (szalunek tracony będący powłoką kompozytu), `peel_away` (jednorazowa skorupa z zewnętrzną bruzdą rozłamową V-groove), `removable_mold` (rozbieralna forma 2-częściowa z zamkami kołkowymi i paczką `.ZIP`) oraz **`open_top`** (jednoczęściowa forma otwarta od góry do prostego zalewania i wyjmowania odlewu).
  - **Analiza rozformowania i reologia:** system oblicza raport podcięć (pole powierzchni oraz kąt utrudniający wyjęcie z formy), umieszcza odpowietrzniki we wszystkich lokalnych szczytach sufitu zamkniętych kieszeni i potrafi automatycznie poszerzyć króciec wlewowy oraz odpowietrzniki pod lepkość materiału (`auto_adjust_ports_for_flow`).
  - **Materiały zalewowe i zbrojenie:** pełna baza **14 materiałów zalewowych** (m.in. pianki PU, żywice 2K, betony SCC/UHPC, geopolimer, gips polimerowy oraz **gips konstrukcyjny `gypsum`**; `concrete.min_feature_mm` wynosi `15.0 mm`) oraz **9 opcji zbrojenia** (`chopped_*`, pręty CFRP/GFRP/stal B500).
  - **Króćce i wzmocnienia:** automatyczny kierunek zalewania (`+Z..-Y`), kołnierz lejowy wlewu (`Pour Funnel`), odpowietrzniki w górnych kieszeniach, wewnętrzne żebra kotwiące i spinające (anti-bulge) oraz sprzężenie właściwości kompozytu z MES.
- **Szybkie akcje na dole karty:** **`✨ Tylko Bryła (Etap 3)`** (wykorzystuje istniejące wyniki MES z cache) oraz **`🔄 Pełny MES → STL`**.

---

## 7. Geneza Koncepcyjna (`QuantumIdea.pl` & `QuantumIdea.tech`), zakładka 💡 Idea & Wzorce, Eksploracja Neuronowa i GA

### Geneza Koncepcyjna — Od Druku 3D do Stwarzarki (`QuantumIdea.pl` & `QuantumIdea.tech`)
Projekt **BIOTOP (BioTop Studio — Stwarzanie Organiczne)** realizuje wieloletnią koncepcję opisaną na serwisach **[QuantumIdea.pl](https://quantumidea.pl)** oraz **[QuantumIdea.tech](https://quantumidea.tech)**, której celem jest podniesienie procesu wytwarzania na wyższy poziom abstrakcji — od ręcznego modelowania i prostego druku 3D ku autonomicznemu **stwarzaniu** struktur optymalnych pod względem fizyki, funkcji i natury:

- 📜 [**„Ewolucja druku 3D: Stwarzarka — kolejny poziom abstrakcji procesu produkcji”** (QuantumIdea.pl, 2020)](https://quantumidea.pl/2020/02/04/ewolucja-druku-3d-stwarzarka-kolejny-poziomu-abstrakcji-procesu-produkcji/) — wizja *Stwarzarki*, w której użytkownik określa cel, obciążenia i wymagania, a system sam wyprowadza optymalną formę gotową do wytworzenia.
- 🌱 [**„Dlaczego zacząłem?” — Topologia naturalna** (QuantumIdea.pl, 2020)](https://quantumidea.pl/2020/08/23/dlaczego-zaczalem/) — uzasadnienie zwrotu ku topologii naturalnej oraz odejścia od ortogonalnych przyzwyczajeń tradycyjnego CAD.
- 🚀 [**„Creating Instead of 3D Printing”** (QuantumIdea.tech)](https://quantumidea.tech/2026/10/27/creating-instead-of-3d-printing/) — współczesne ujęcie paradygmatu *Zero-Bias*: projektowanie od pierwszych zasad fizyki i bioniki zamiast powielania narzuconych brył.

### Zakładka 💡 Idea & Wzorce
Zakładka **💡 Idea & Wzorce** gromadzi w jednym miejscu tło filozofii *Zero-Bias* („Stwarzarka”), przegląd inspiracji biologicznych i strukturalnych oraz narzędzia sterowania **eksploracją poszukiwawczą** w solverze — tak, aby konstruktor mógł świadomie przechodzić od deterministycznego minimum lokalnego do nowych, nieoczywistych rodzin topologii.

### Parametry Eksploracji Neuronowej (SGLD, Cosine Annealing, Spatial Dropout, Seed)
Aby solver MES / optymalizacji topologicznej nie wpadał w symetryczne lub schematyczne minima lokalne, silnik wprowadza kontrolowane zakłócenia eksploracyjne inspirowane uczeniem głębokim (**SGLD — *Stochastic Gradient Langevin Dynamics***):

- **SGLD (Zakłócenia eksploracyjne):** dodaje kontrolowany szum stochastyczny do aktualizacji pól gęstości i wrażliwości w trakcie iteracji optymalizacji, umożliwiając przeskoczenie barier energetycznych i odkrycie alternatywnych ścieżek przenoszenia obciążeń.
- **Cosine Annealing:** harmonogram wygaszania amplitudy zakłóceń według krzywej cosinusowej — na wczesnych iteracjach eksploracja jest szeroka (odkrywanie odważnych łuków i rozgałęzień), a pod koniec amplituda spada łagodnie do zera, co gwarantuje czyste i stabilne wyostrzenie nośnej bryły.
- **Spatial Dropout:** stochastyczne wygaszanie losowych podobszarów przestrzennych w trakcie kroków eksploracyjnych; zmusza konstrukcję do wykształcenia nadmiarowych, wielościeżkowych mostków i kratownic (jak w kości gąbczastej) zamiast polegania na jednym trywialnym pręcie.
- **Seed (Ziarno losowości):** wartość całkowita sterująca generatorem liczb pseudolosowych — ten sam `Seed` zapewnia **100% powtarzalności** wyników inżynierskich, a zmiana `Seed` pozwala wygenerować zupełnie nowy, alternatywny wariant morfologiczny przy tych samych warunkach brzegowych.

### Algorytm Genetyczny (GA)
Obok optymalizacji gradientowej i zakłóceń SGLD, **Algorytm Genetyczny (GA)** prowadzi ewolucyjne przeszukiwanie przestrzeni rozwiązań (populacja kandydatów oceniana przez **Hex8 MES** i metryki **DfAM**, selekcja najlepszych osobników, krzyżowanie oraz mutacje parametrów strukturalnych). Pozwala to łączyć zalety różnych rodzin form bionicznych i odkrywać globalnie korzystne układy nośne tam, gdzie pojedynczy przebieg deterministyczny zatrzymuje się w lokalnym optimum.

---

## 8. Centralny Widok 3D i narzędzia inspekcji

### Nawigacja myszą (OrbitControls)
- **Lewy przycisk myszy + ruch:** obrót kamery wokół modelu.
- **Kółko myszy:** przybliżanie i oddalanie.
- **Prawy przycisk myszy + ruch** (lub `Shift` + lewy): przesuwanie widoku (pan).

### Pasek narzędzi nad podglądem 3D
- **Tryby renderowania materiału:**
  - **`🔥 Mapa Naprężeń MES`** — koloruje siatkę według naprężeń Von Misesa (`0 MPa` → `Max`, zgodnie z legendą w prawym dolnym rogu).
  - **`🎨 Materiał`** — wygląd zbliżony do wybranego materiału (np. PLA, karbon PA12-CF, tytan, beton).
  - **`🦴 Kość`** — jasny widok strukturalny inspirowany kością gąbczastą.
  - **`🕸️ Siatka`** — tryb wireframe pokazujący gęstość trójkątów.
- **Przełączniki nakładek:**
  - **`🎯 Strefy`** — włącza/wyłącza wizualizację stref brzegowych:
    - zielony = Podpora / Uchwyt (`anchor`),
    - cyjan = Styk z podłożem (`ground_contact`),
    - pomarańczowy = Siła Zewnętrzna (`load`).
  - **`🖨️ Stół 3D`** — pokazuje obrys komory roboczej wybranej drukarki 3D.
  - **`🧩 Rozstrzelone`** — rozsuwa części po podziale w Etapie 4, aby obejrzeć powierzchnie podziału i kołki.
  - **`🎥 Centruj`** — dopasowuje kamerę do całego modelu.
- **Narzędzie przekroju (`Przekrój`):** wybierz oś (`Poziomy Z`, `Pionowy Y`, `Pionowy X`) i przesuwaj suwak lub kliknij **`✂️ Półwidok`**, aby zajrzeć do wnętrza struktury (np. gyroida, kości gąbczastej albo pustej skorupy).

---

## 9. Prawy panel analityczny (MES, DfAM, Stół drukarki, Strefy)

1. **Aktywność Programu (Live):** bieżący status pracy, ostatnie komunikaty i historia zdarzeń.
2. **Wytrzymałość MES 3D:**
   - Odznaka **`SF = ...`** (zielona, gdy osiągnięto docelowy współczynnik bezpieczeństwa).
   - Kafelki: **Naprężenie Von Misesa [MPa]**, **Dopuszczalne Materiału [MPa]**, **Ugięcie Maksymalne [mm]**, **Energia Odkształcenia [mJ]**.
   - Rozdzielczość siatki MES, liczba iteracji, liczba trójkątów STL i czas obliczeń.
   - **Dwumateriałowy MES powłoka+rdzeń i masa kompozytu:** weryfikacja końcowa `final_check` wykonuje prawdziwą dwumateriałową analizę wokselową Hex8 MES, rozróżniając zewnętrzną powłokę od zamkniętych kieszeni rdzenia z wykorzystaniem efektywnego modułu Hashina-Sztrikmana ograniczonego granicą Voigta (dla `monolithic_solid` lub przy braku kieszeni automatycznie stosowany jest tryb czystej powłoki). Masa kompozytowa w `analyzer.py` sumuje powłokę i rdzeń, a rdzenie niepianowe (np. betonowe lub żywiczne) nie są już przymusowo klasyfikowane jako `structural_foam`. Dodano też ostrzeżenie wiarygodności MES dla prętów cieńszych niż 3 elementy siatki oraz dokładne `self_weight_mass_kg` z wysokiej rozdzielczości objętości SDF.
   - **„Wytrzyma” obejmuje wszystkie siły projektu.** Gdy jakiegoś obciążenia nie ma w całości w żadnym policzonym przypadku, werdykt brzmi „Nierozstrzygnięte” i podaje nazwę oraz wielkość. Przycisk **Policz też pominięte obciążenie** dopisuje przypadki: to, co leży stale (książki, śnieg), razem z dotychczasowymi, a ciężar, który działa zamiast innych, osobno. Dotychczasowe przypadki zostają.
   - **Siła z listy bez miejsca w projekcie** też zatrzymuje „Wytrzyma”. Możesz kliknąć **Połóż na wierzchu i policz**, napisać w poprawce, gdzie działa, albo **Pomiń tę siłę**. Siła, którą wyłączysz, niczego nie blokuje.
   - **Liczy się też wielkość.** Gdy lista mówi 500 kg, a policzono 2 kg, werdykt brzmi „Nierozstrzygnięte: na liście 500 kg, policzono 2 kg”. Tak samo, gdy siłę policzono w innym kierunku albo pchnięcie „z każdej strony” tylko z niektórych stron. **Ustaw siłę według listy i policz** poprawia projekt, a **Popraw listę według policzonego** poprawia listę. Zaokrąglenia do ok. 10% nie zatrzymują werdyktu, policzenie większej siły też nie; karta pokazuje wtedy obie liczby.
   - **Ciężar własny też się liczy.** Gdy jest wyłączony, a stanowi ponad 5% policzonych sił, werdykt brzmi „Nierozstrzygnięte: nie policzono ciężaru własnego” i podaje, ile rzecz waży. Przycisk **Dolicz ciężar własny** to poprawia. O mniejszym mówi mała uwaga.
   - **Stopy bez śrub.** Gdy nogi rozpychają stopy mocniej, niż utrzyma tarcie, program liczy rzecz jeszcze raz na stopach, które mogą się przesunąć. Jeśli rozpór przejmuje ściąg albo sztywne połączenia, uwaga mówi, że śruby nie są potrzebne. Jeśli nie, mówi, o ile spada zapas i jak daleko rozjeżdżają się stopy.
   - **Uwagi programu po kontroli** mówią też, czego wynik nie obejmuje: że policzono tylko pełne obciążenie, a nie połowę (przycisk **Policz też połowę obciążenia**), że nikt rzeczy nie pchnął z boku (możesz zmienić proponowaną siłę i kliknąć **Policz też pchnięcie z boku**; dotychczasowe przypadki zostają), że ciężar ma zostać na miesiące, oraz że w dachu, powłoce albo ścianie jest dziura, której nie ma w projekcie.
   - Sekcja **🦶 Styk z podłożem** (widoczna dla mebli i obiektów ze strefami `ground_contact`): powierzchnia styku, nacisk maksymalny, zbalansowanie obciążenia na stopy oraz ostrzeżenie o ewentualnym oderwaniu (uplift).
3. **Druk 3D (DfAM):**
   - Odznaka **`Manifold OK`** (`is_watertight == true` oznacza bryłę wodoszczelną gotową do slicera).
   - Redukcja masy względem pełnej bryły, masa detalu [g], objętość [cm³], szacowany koszt materiału [zł].
   - Zalecana orientacja na stole, procent nawisów granicznych, informacja o potrzebie podpór i szacowany czas druku.
   - **Wokselowy audyt grubości ścianek (`Ścianki (Dysza)`):** bezpośredni pomiar 3D EDT (*Euclidean Distance Transform*) minimalnej grubości ścianek i prętów (percentyl 5%, mediana oraz procent zbyt cienkich ścianek `thin_wall_pct %`) przed ekstrakcją siatki, porównany z progiem wynikającym z wybranej dyszy FDM i materiału (przekazywany także Krytykowi AI).
4. **Stół Drukarki & Podział (Etap 4):**
   - 7 wbudowanych profili drukarek:
     - `creality_k1` (`220×220×250 mm`), `creality_k1_max` (`300×300×300 mm`),
     - `bambu_x1c` (`256×256×256 mm`), `bambu_a1_mini` (`180×180×180 mm`),
     - `prusa_mk4` (`250×210×220 mm`), `voron_300` (`300×300×340 mm`),
     - `prusa_xl` (`360×360×360 mm`),
     - oraz **`Własny rozmiar stołu...`** (ręczne `Stół X / Y / Z`).
   - **Wybór dyszy FDM (`nozzle_mm`):** `0.25`, `0.40`, `0.60`, `0.80 mm` — steruje twardym audytem minimalnej grubości ścianek w panelu DfAM.
   - **Wielo-kryterialna orientacja druku na stole:** system ocenia kandydatów orientacji według stabilności i ryzyka przewrócenia, pola styku ze stołem, preferencji układania dachem w dół (`-Z`) oraz lokalizacji śladów po podporach, a w widoku 3D obraca siatkę komory roboczej stołu (**`🖨️ Stół 3D`**) dokładnie pod zalecaną orientację modelu.
   - **Bioniczny Moduł Dzielenia Druku (`manifold3d`) i cięcie własną płaszczyzną:** jeśli model przekracza pole robocze — albo gdy świadomie chcesz podzielić również bryłę mieszczącą się na stole za pomocą własnej osi (`custom_cut_axis`, `custom_cut_offset_mm`) lub 3 punktów (`custom_cut_points`) z automatycznym ułożeniem na płasko (`auto_lay_flat`) — wybierz:
     - **Łączenie części (1.6):** program tnie i łączy **każdą gałąź osobno**, z dala od rozgałęzień i największych naprężeń.
       - `Auto` (domyślnie): do każdego miejsca dobiera łączenie i jednym zdaniem mówi dlaczego. Gałęzie dostają szew, który z nich wyrasta: pąk, lianę, kielich albo szew pancerza. Przez ażur i cienkie ścianki biegnie jedna wspólna fala. Rura dostaje koronę, a jej środek zostaje pusty.
       - `Wybieram sam`: jedno łączenie wszędzie. Gdy gdzieś nie pasuje, program mówi dlaczego i proponuje inne; bez Twojej zgody niczego nie podmienia.
       - `Mix`: zaznaczasz kilka łączeń, program rozdziela je po szwach. Jeden szew ma jedno łączenie.
       - `Jeden styl na całą bryłę`: podział jak w 1.5, dobry dla prostych belek, łuków ze zwornikiem i szalunków. Gdy część byłaby większa niż stół, doszłoby ponad 5% materiału albo części nie dałoby się złożyć, program odmawia i mówi dlaczego.
       - Po podziale pod listą części są **szwy z uzasadnieniem** i **kolejność składania** sprawdzona na kolizje. To kontrola geometrii, nie wytrzymałości.
       - Pasek pod sceną przełącza widok: **`Części`** (rozsunięte), **`Stoły`** (części tak, jak idą do druku, stół po stole), **`Składanie`** (suwak, dalej, wstecz, odtwarzanie; przy każdym kroku jedno zdanie) i **`Cały model`**. Kroki pojawiają się tylko wtedy, gdy program ma kolejność sprawdzoną na kolizje; inaczej mówi, czego brakuje.
       - **Kliknij część** na scenie albo na liście: zobaczysz jej numer, wymiary, stół, sąsiadów, rodzaj łączenia i powód.
       - **`Naprężenia`** pokazują na częściach naprężenia całej, niepodzielonej bryły. Łączeń program nie liczy.
     - **Rodzaje łączeń (`split_style`):**
       - **wyrastają z formy** (szew jest jedną powierzchnią, bez doklejonego zamka):
         - `grown_bud` (pąk, od 10 mm): skręcone płatki, wkręcasz w prawo o ok. 1/3 obrotu; zaczepia przy ciągnięciu. Gdy kilka nóg stoi wokół jednej osi, program wkręca je razem, krótkim ruchem (ok. 30°);
         - `grown_liana` (liana, od 10 mm): dwa długie skręcone płatki, wkręcasz tak samo;
         - `grown_calyx` (Kielich; gałąź, noga albo belka: okrągły pręt od 14 mm, inny pełny przekrój od 9 mm): wciskaj do drugiego kliknięcia. Po pierwszym można jeszcze rozłączyć, po drugim trzyma na stałe. Działki obejmują gałąź, więc jest tam grubsza. Nie stawaj na tak złączonej gałęzi. Kształt płatków program dobiera do przekroju. Wydrukowano okrągłe gałęzie ok. 19–27 mm; inne kształty są policzone, więc najpierw wydrukuj próbkę samego szwu. Przy szwie program podaje, jak mocno i czym wciskać. Klika na gałęziach, nogach i grubszych belkach. Cienkie blaty i płyty wychodzą zwykle na klej; przy każdym szwie program mówi, dlaczego. W rurze od 20 mm ze ścianką od 2 mm to korona, też na klej;
         - `grown_smooth` (gładki kielich, od 13 mm, okrągły pręt od 18 mm): ten sam klin, skóra bez progu, zostaje jedna linia. Też wciskaj do drugiego kliknięcia: po pierwszym można jeszcze rozłączyć, po drugim trzyma na stałe;
         - `grown_suture` (szew pancerza, pręt od 12 mm, płyta od 6 mm): wsuwasz z boku do oporu; zaczepia. Na szerokim miejscu ma kilka dużych, nierównych płatków: większe tam, gdzie ścianka jest grubsza i coś ją ciągnie, spokojniejsze tam, gdzie części są dociskane;
       - **klasyczne, proste zamki** (tylko gdy je wybierzesz): `tapered_dovetail` (stożkowy jaskółczy ogon, od 16 mm), `branch_bayonet` (bagnet, pręt od 10 mm), `locking_suture` (szew z zamkami, ścianka od 4 mm).;
       - **do ściskania i płyt, na klej:** `voussoir_wedge` (klin, też klasyczny), `osteomorphic_tia` (zazębienie osteomorficzne);
       - **ustawiają części, trzyma klej:**
       - `bio_wave_2d` (`Fala bioniczna`, domyślna w API bez `split_mode`: jedna fala przez całe cięcie, 2.5D, utrzymujący płaski styk ze stołem bez potrzeby podpór pod szew),
       - `organic_dovetail` (`Zaokrąglone zęby`: ustawiają części; mimo nazwy w API nie mają podcięcia, więc nie zaczepiają),
       - `cranial_suture` (`Fala czaszkowa 3D`: ustawia części w dwóch kierunkach, bez podcięcia),
       - `scarf_wave` (`Skośny szew falisty`: większa powierzchnia klejenia; kąt zależy od grubości: ok. 34° przy 10 mm, 13° przy 30 mm, 4° przy 100 mm),
       - `flat` (`➖ Płaskie cięcie CAD`: klasyczne cięcie płaszczyzną).
     - **`Wskaż gałąź do przecięcia`:** klikasz gałąź na modelu, a program tnie dokładnie w poprzek niej, także ukośnie. Przy każdym miejscu możesz ustawić łączenie, własny luz i kierunek wsuwania. Program nie robi wtedy innych cięć. Gałąź, która trzyma się modelu z dwóch stron, potrzebuje dwóch miejsc.
     - **`Zgrubienie przy szwie`:** domyślnie wyłączone. Gałąź grubieje przy szwie jak nasada kości; program podaje, ile materiału doszło.
     - **Projekt pamięta podział:** łączenia, luzy, miejsca i kierunki. Części nie są zapisywane; po otwarciu projektu naciśnij „Podziel”, a program policzy je od nowa.
     - **`Wygląd szwów`:** widoczne (domyślnie) albo schowane. W schowanych płatki pąka, liany i kielicha zostają w środku, a na zewnątrz widać jedną spokojną linię. Zaczepiają wtedy słabiej. Wygląd można też ustawić dla jednej wskazanej gałęzi. Cienka gałąź (przy dyszy 0,4 mm poniżej ok. 14 mm), szew pancerza, korona, fala i płaskie cięcie zostają widoczne, a program podaje powód.
     - **Klej:** łączenie ustawia części i ułatwia składanie, a wiąże je klej. Sklej każde łączenie na całej powierzchni styku. Na sucho składaj do przymiarki albo gdy rzecz jest lekka.
     - **Cienka szyjka obok łączenia:** gdy gałąź tuż za szwem mocno się zwęża, program mówi gdzie, jaka jest tam średnica i do jakiej ją pogrubić. Dopiero potem radzi, ile dać obrysów albo że w tym miejscu potrzebne jest pełne wypełnienie. Sam niczego nie pogrubia.
     - **Krawędzie na stole:** krawędzie szwów, które w druku leżą na stole, dostają fazkę 0,4 mm. Przed składaniem i tak usuń z nich resztki obrzeża (brim).
     - **`Środek jak w kości`:** domyślnie wyłączony. Program sam robi w częściach ażurowy środek: gęsty tam, gdzie siły są duże, rzadszy tam, gdzie małe, a pełny przy łączeniach, śrubach i w cienkich szyjkach. Działa też bez podziału, gdy model mieści się na stole. Suwak `lżej / mocniej` wystarcza; grubość skóry, udział pustego i wielkość oczek są pod `Więcej`. Część jest lżejsza od pełnej, ale drukuje się dłużej: w próbach krojenia zwykle o 30–55%.
       - **Drukuj ze 100% wypełnienia**, w ułożeniu z pliku. Pustki są już w bryle. Slicer z rzadszym wypełnieniem zostawiłby puste także to, co ma być pełne; w próbnym wydruku pękła właśnie szyjka, w której slicer nic nie wstawił.
       - Najpierw policz kontrolę gotowej bryły. Gdy siatka obliczeń jest dla części za rzadka albo jej nie ma, gęstość pochodzi z samego kształtu i wynik to mówi.
       - Druk z drutu: pustki są zamknięte i to nie szkodzi. Przy drukarce żywicznej albo proszkowej program robi otwory odpływowe, a oczka są większe.
       - Wynik podaje masę obok masy pełnej części. Małe i cienkie części zostają pełne, z powodem. Wytrzymałości takiego środka nikt jeszcze nie sprawdził próbą.
     - **Czego nie wiadomo:** wydrukowano jedną małą próbę (pąk, liana, kielich i szew pancerza, PLA, szwy ok. 10 mm). Korony, fali, szwów schowanych i dużych łączeń jeszcze nie, a wytrzymałości łączeń program nie liczy. Złóż najpierw na sucho.
     - **`Luz w szwach dobiera program`** (domyślnie włączone): 0,10 mm w pąku, lianie, kielichu, koronie i szwie pancerza, 0,20 mm w fali i płaskim cięciu. Kalibracja drukarki ma pierwszeństwo, a Twoja liczba jest najważniejsza: odznacz pole i ustaw suwak `Luz montażowy szwu` (`0.00–0.50 mm`). Liczba 0,10 pochodzi z jednej próby na PLA ze szwami ok. 10 mm. Dla innej drukarki, materiału albo dużo większych szwów najpierw wydrukuj małą próbę. Podział „Jeden styl na całą bryłę” ma 0,20 mm.
     - **`🎯 Unikaj szczytów naprężeń MES (Stress-Guided Cut)`:** domyślnie włączone; skanuje bezpieczne okno `±16%` wokół nominalnej płaszczyzny cięcia (z zachowaniem limitu stołu), odczytując naprężenia Von Misesa z `latest_stress.ply`, aby przenieść szew poza czerwone strefy koncentracji naprężeń.
     - **`Gniazda pod kołki Ø4.2 mm przy podziale`:** wycina gniazda pod kołek 4 mm tam, gdzie wokół otworu zostaje co najmniej 1,2 mm ścianki.
   - Kliknij **`✂️ Podziel na Części Pod Stół (Etap 4)`**, a po podziale pobierz **`📦 Pobierz paczkę: części, stoły, instrukcja`** lub pojedyncze pliki STL. W paczce są: części w STL na miejscach w modelu, gotowe stoły `plates/*.3mf`, manifest oraz instrukcja składania po polsku i angielsku z obrazem każdego kroku. Instrukcja to jeden plik HTML, który da się wydrukować bez sieci.
5. **🧪 Szalunek & Dozowanie (gdy aktywny jest Formwork):** pokazuje obliczoną objętość zalewu (ml / cm³), dokładne dozowanie masowe matrycy i włókna (g), koszt całkowity (PLN), szczytowe ciśnienie hydrostatyczne/rozprężania (kPa), ostrzeżenie termiczne (egzotermia zalewu vs HDT materiału powłoki), instrukcję zalewania krok po kroku oraz przycisk **`📦 Pobierz Formę 2-Częściową (ZIP)`** dla trybu `removable_mold`.
6. **Masa w innych materiałach:** szybkie porównanie ciężaru tej samej bryły w różnych materiałach z bazy.
7. **Strefy Brzegowe & Elementy:** czytelne zestawienie wszystkich kotew, stref styku, sił, wycięć (`keep_out`) i krzywych organicznych.

---

## 10. Zapisywanie projektów, eksport i integracja FreeCAD / Blender

- **Menedżer Projektów (`📁 Projekty`):**
  - **Zapis na serwerze:** wpisz nazwę i kliknij **`💾 Zapisz obecny`** — projekt trafia do `workspace/outputs/projects/<id>.biotop.json` i pojawia się na liście zapisanych projektów do późniejszego otwarcia lub usunięcia.
  - **Eksport / Import lokalny:** pobierz plik `.biotop.json` na dysk albo wczytaj zapisany plik `.json`/`.biotop.json`.
- **Bryła z pliku (v1.6):** `📁 Projekty` → **`📥 Wczytaj bryłę (STL, OBJ, GLB, 3MF)`**. Wybierz jednostki (program ich nie zgaduje), skalę i materiał. Karta **Bryła z pliku** po prawej pozwala:
  - przeczytać, co program zrobił z plikiem, jakie są wymiary, masa i liczba kawałków;
  - ustawić podpory (`Pod oboma końcami`, `Cały spód`, zakresami w mm albo przez `📍 Klik 3D`), siły i obciążenie wierzchu (kPa, także stałe);
  - nacisnąć **`🧪 Sprawdź bryłę`**: ta sama kontrola i ten sam werdykt co dla brył zrobionych w programie. Kolory naprężeń, podział widoku i linie sił pochodzą wtedy z tej kontroli, a legenda to mówi.
  - Narzędzia, które potrzebują danych generatora (oś wzrostu, warianty, zmiana wymiarów), są wyszarzone, a powód jest w dymku. Drugi plik z osobnymi elementami włącza rozstrzelenie.
  - Projekt pamięta bryłę i jej ostatnią kontrolę, więc otwiera się od razu z kolorami.
- **Pobieranie plików 3D i renderów z nagłówka:**
  - **`⬇️ STL (Druk 3D)`** — główna siatka do slicera (Cura, OrcaSlicer, PrusaSlicer, Bambu Studio).
  - **`⬇️ STEP (strefy montażowe)` / `⬇️ STEP (cała bryła)`** — eksport interfejsów oraz całej bryły CAD przez most FreeCAD. Gdy FreeCAD nie jest zainstalowany w systemie, pozycje eksportu STEP i przycisk FreeCAD w menu wyświetlają wyraźny wskaźnik niedostępności.
  - **`🎨 PLY (Naprężenia)`** — siatka z kolorami wierzchołków mapy naprężeń Von Misesa.
  - **`skeleton.json` i rendery prezentacyjne HD:** oprócz klasycznej planszy 4-rzutowej możesz pobrać strukturę krzywych i węzłów (`skeleton.json`) oraz generować jednowidokowe rendery `1920×1080+` z przezroczystym tłem (`transparent_bg`).
- **FreeCAD 1.1 & Blender 4.2:**
  - Kliknięcie **`⚙️ FreeCAD 1.1`** generuje pliki `.FCStd` i `_interfaces.step` i otwiera je we FreeCADzie (dodatkowo instalowane jest makro `BioTopo_Studio.FCMacro` w `~/.local/share/FreeCAD/Macro/`).
  - Kliknięcie **`🎨 Blender 4.2`** buduje scenę `.blend` i otwiera ją w Blenderze (wbudowany dodatek do synchronizacji na żywo z `http://127.0.0.1:8080`).

---

## 11. Praktyczne scenariusze pracy krok po kroku

### Scenariusz A: Szybki wspornik pod własne wymiary i śruby
1. Zaznacz **`Tryb Krok-po-Kroku`** na górnym pasku.
2. W zakładce **✨ AI Projektant** kliknij preset **`🦴 Wspornik Szyjka Kości Udowej`** — model zatrzyma się na Etapie 1.
3. W sekcji **Etap 1: Wymiary & Gabaryty** wpisz np. `X=160`, `Y=44`, `Z=85`, zostaw zaznaczone **`Zachowaj średnice otworów (M4–M10)`** i kliknij **`📐 Zastosuj Wymiary & Pokaż Szkic (Etap 1)`**.
4. Przejdź do zakładki **🌍 Materiał & Siły**, wybierz materiał np. `PA12-CF` i ustaw siłę roboczą.
5. Kliknij **`⚡ Auto 1→4`**, obejrzyj **Mapę Naprężeń MES** i pobierz **`⬇️ STL (Druk 3D)`**.

### Scenariusz B: Projektowanie nowego obiektu z użyciem AI i zdjęć referencyjnych
1. W zakładce **✨ AI Projektant** wybierz najpierw **Charakter bioniczny** (np. *Voronoi 3D*) i **Formę konstrukcyjną** (np. *Ażurowa / Otwarta Sieć*).
2. Wybierz silnik AI (np. `Antigravity IDE MCP`, `Claude Code CLI`, `Lokalny Ollama` lub `Natychmiastowy Syntezator Bioniczny`).
3. Przeciągnij szkic/zdjęcie na strefę referencji lub wklej je przez `Ctrl+V`.
4. Wpisz opis przedmiotu, ustaw `3` iteracje pętli oraz rolę Krytyka i kliknij **`✨ Nowy Projekt AI`** (lub **`🤖 Wyślij Nowy do Antigravity`** przy wybranym `Antigravity IDE MCP`).
5. Po zakończeniu przejrzyj miniaturki iteracji i sprawdź przekrój **`✂️ Półwidok`** w podglądzie 3D.

### Scenariusz C: Wydruk dużego modelu na małej drukarce (np. 360 mm na stole 220×220 mm)
1. Wygeneruj model do Etapu 3 i sprawdź w panelu **Druk 3D (DfAM)** audyt **`Ścianki (Dysza)`** dla wybranej dyszy (np. `0.40 mm`).
2. W prawym panelu **Stół Drukarki & Podział (Etap 4)** wybierz np. `Creality K1 (220×220×250)`. Jeśli model mieści się po przekątnej, pojawi się odznaka **`Mieści się (obrót 45°)`**.
3. Jeśli model wymaga podziału, zostaw **`Auto`** (program dobierze łączenie do każdego miejsca) albo wybierz łączenie sam, zostaw **`Luz w szwach dobiera program`** oraz **`🎯 Unikaj szczytów naprężeń MES (Stress-Guided Cut)`** oraz **`Gniazda pod kołki Ø4.2 mm przy podziale`** i kliknij **`✂️ Podziel na Części Pod Stół (Etap 4)`**.
4. Włącz **`🧩 Rozstrzelone`** na pasku podglądu 3D, aby obejrzeć podział, a następnie kliknij **`📦 Pobierz paczkę: części, stoły, instrukcja`**.

### Scenariusz D: Szalunek tracony lub 2-częściowa forma pod kompozyt / beton UHPC
1. Wybierz preset **`🧪 Szalunek Belka Epoksyd + CF`** lub włącz **`🧪 Szalunki & Odlewy (Formwork)`** w zakładce **🧬 Bionika & Siatka**.
2. Dobierz tryb (`stay_in_place` dla szalunku traconego, `peel_away` dla skorupy zrywalnej albo `removable_mold` dla formy 2-częściowej), materiał zalewowy (np. żywica epoksydowa, pianka PU lub beton UHPC) oraz zbrojenie (np. `12%` ciętego włókna węglowego i kanały pod pręty CFRP `Ø6 mm`).
3. Przelicz model do Etapu 3 — w prawym panelu **🧪 Szalunek & Dozowanie** sprawdź dokładną gramaturę matrycy i włókna, ciśnienie zalewu i ostrzeżenie termiczne (w razie potrzeby zmień powłokę z PLA na PETG/ASA/PA-CF).
4. W trybie `removable_mold` pobierz **`📦 Pobierz Formę 2-Częściową (ZIP)`** (`mold_half_A.stl`, `mold_half_B.stl`, `cast_part_reference.stl` i `instrukcja_zalewania.txt`).

---

## 12. Rozwiązywanie problemów (FAQ)

- **Strona `http://127.0.0.1:8080` nie otwiera się:**
  Sprawdź diagnostykę w terminalu `python3 start.py --doctor` i zajrzyj do logów `workspace/biotop.log`. W razie potrzeby uruchom ponownie `python3 start.py`.
- **Obliczenia Etapu 3 trwają długo:**
  W zakładce **🧬 Bionika & Siatka** przełącz *Jakość Siatki* na **`draft` (Szkic / Szybki)** podczas eksperymentów, a na **`high`** lub **`ultra`** przełącz dopiero przed finalnym eksportem STL.
- **Brak przycisku lub błąd eksportu `STEP` / `FreeCAD` / `Blender`:**
  Upewnij się, że binaria `freecad` / `freecadcmd` oraz `blender` są zainstalowane w systemie i dostępne w `PATH` lub `~/.local/bin`.
- **Model ma kilka rozłącznych części (`connected_components > 1`) lub ostrzeżenie o wodoszczelności:**
  Zwiększ `volume_fraction` (Frakcję Objętości) lub `organic_blend_radius`, albo przełącz tryb konstrukcji na `solid_shell`.
- **Wybrany silnik AI jest oznaczony jako niedostępny:**
  Sprawdź czy działa lokalna Ollama (`127.0.0.1:11434`), czy `claude` znajduje się w `~/.local/bin`, lub czy ustawiono zmienne `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`. W trybie offline zawsze działa **Natychmiastowy Syntezator Bioniczny (`heuristic_bionic`)**.

---

> Zobacz także: [Instrukcja Klienta API i Interfejsów Zewnętrznych](INSTRUKCJA_KLIENTA_API.md) | [Instrukcja Asystentów AI i OpenClaw](INSTRUKCJA_ASYSTENTOW_AI.md) | [English Docs: User Guide](USER_GUIDE_EN.md) | [API Guide (EN)](API_CLIENT_GUIDE_EN.md) | [AI Assistants (EN)](AI_ASSISTANTS_GUIDE_EN.md) | [Interaktywny Swagger API (`/docs`)](/docs)

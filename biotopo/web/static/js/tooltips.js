/**
 * Bilingual (PL/EN) Quick Tooltips Engine for BioTop Studio.
 * - Renders in a fixed body-level layer so scrollable sidebars never clip tooltips.
 * - Reads window.currentLang dynamically at display time.
 * - Migrates native [title] attributes to avoid duplicate browser popups.
 */

const STORAGE_KEY = 'biotop_tooltips';

export const TOOLTIP_CATALOG = [
  // Header & Global Controls
  {
    selector: '#btnLangPl, #btnLangEn',
    title: ['Język interfejsu', 'Interface Language'],
    desc: [
      'Przełącza cały interfejs, komunikaty Asystenta AI i szybkie podpowiedzi między polskim a angielskim.',
      'Switches the entire UI, AI Assistant messages, and quick tooltips between Polish and English.',
    ],
  },
  {
    selector: '#btnThemeDark, #btnThemeLight',
    title: ['Motyw kolorystyczny', 'Color Theme'],
    desc: [
      'Zmienia wygląd studia między ciemnym trybem inżynierskim a jasnym motywem dziennym.',
      'Toggles the studio appearance between dark engineering mode and light daylight theme.',
    ],
  },
  {
    selector: '#btnToggleTooltips',
    title: ['Szybkie podpowiedzi', 'Quick Tooltips'],
    desc: [
      'Włącza lub wyłącza kontekstowe dymki z opisem funkcji przy najechaniu kursorem lub fokusie.',
      'Enables or disables contextual tooltips describing Studio functions on hover or keyboard focus.',
    ],
    tip: ['Kliknij, aby przełączyć stan podpowiedzi.', 'Click to toggle tooltips on/off.'],
  },
  {
    selector: 'button[onclick*="openInFreeCAD"]',
    title: ['Otwórz w FreeCAD 1.1', 'Open in FreeCAD 1.1'],
    desc: [
      'Eksportuje aktualną bryłę CAD/STEP i gniazda montażowe bezpośrednio do lokalnego FreeCAD-a.',
      'Exports the current CAD/STEP body and mounting sockets directly into local FreeCAD.',
    ],
  },
  {
    selector: 'button[onclick*="openInBlender"]',
    title: ['Otwórz w Blender 4.2', 'Open in Blender 4.2'],
    desc: [
      'Wysyła aktualną siatkę 3D z kolorami naprężeń do lokalnego Blendera do renderu lub rzeźby.',
      'Sends the active 3D mesh with stress vertex colors into local Blender for rendering or sculpting.',
    ],
  },
  {
    selector: 'a[href="/api/download/stl"]',
    title: ['Pobierz STL (Druk 3D)', 'Download STL (3D Print)'],
    desc: [
      'Pobiera gotową, szczelną siatkę STL zoptymalizowaną pod slicer (z wybranym ażurem lub szalunkiem).',
      'Downloads the watertight STL mesh ready for your slicer (with selected infill or formwork).',
    ],
  },
  {
    selector: 'a[href="/api/download/step"]',
    title: ['Pobierz STEP (CAD)', 'Download STEP (CAD)'],
    desc: [
      'Eksportuje dokładne interfejsy, otwory i gniazda montażowe jako parametryczny plik CAD STEP (bez bryły — całą bryłę daje „STEP (cała bryła)”).',
      'Exports exact interfaces, bolt holes, and mounting sockets as a parametric STEP CAD file (no body — use “STEP (whole body)”).',
    ],
  },
  {
    selector: '#btnFinalCheck',
    title: ['Sprawdź gotową bryłę', 'Check the finished body'],
    desc: [
      'Liczy MES jeszcze raz, na drobnych wokselach gotowej bryły (z wnętrzem), z tymi samymi podporami, siłami i materiałem. SF z optymalizacji to szacunek na zgrubnej siatce: bywa zawyżony na cienkich prętach i nie widzi struktury wewnętrznej. Trwa od kilku sekund (małe części) do ok. 4 min (meble).',
      'Re-runs FEM on fine voxels of the finished body (incl. internal core) with the same supports, loads and material. The optimiser SF is a coarse-grid estimate: it can be optimistic on thin members and ignores the internal core. Takes seconds (small parts) to ~4 min (furniture).',
    ],
  },
  {
    selector: '#chkFinalCheckAuto, label[for="chkFinalCheckAuto"]',
    title: ['Sprawdzaj po każdym przeliczeniu', 'Check after every rebuild'],
    desc: [
      'Po każdym zbudowaniu bryły automatycznie liczy „gotową bryłę” (opcja zapisywana w projekcie). Wydłuża przeliczenie o kilka sekund do kilku minut. Warianty i ewolucja nadal używają szybkiego szacunku.',
      'Automatically runs the finished-body check after every mesh build (saved in the project). Adds seconds to a few minutes. Variants and evolution still use the fast estimate.',
    ],
  },
  {
    selector: 'a[href="/api/download/step_body"]',
    title: ['Pobierz STEP całej bryły', 'Download STEP of the whole body'],
    desc: [
      'Cała bryła jako bryła STEP (fasetowana z siatki, przy dużych modelach uproszczona do ok. 20 tys. trójkątów). Eksport trwa 20–60 s.',
      'The whole body as a faceted STEP solid (from the mesh, decimated to ~20k triangles for large models). Export takes 20–60 s.',
    ],
  },
  {
    selector: 'a[href="/api/download/ply"]',
    title: ['Pobierz PLY (Mapa naprężeń)', 'Download PLY (Stress Map)'],
    desc: [
      'Pobiera siatkę z zapisanymi kolorami wierzchołków (mapa naprężeń Von Misesa i gęstości).',
      'Downloads the mesh with vertex colors encoding Von Mises stress and density fields.',
    ],
  },
  {
    selector: 'a[href="/help"]',
    title: ['Instrukcja Offline', 'Offline User Guide'],
    desc: [
      'Otwiera wbudowany podręcznik użytkownika, poradnik API i instrukcję współpracy z asystentami AI.',
      'Opens the built-in user manual, API guide, and AI assistant workflow documentation.',
    ],
  },
  {
    selector: '#btnShutdownServer',
    title: ['Zamknij serwer BIOTOP', 'Shut Down BIOTOP Server'],
    desc: [
      'Bezpiecznie zapisuje stan i zatrzymuje lokalny serwer BioTop Studio.',
      'Safely persists state and stops the local BioTop Studio server process.',
    ],
  },

  // Project & Scope Bar
  {
    selector: '#btnOpenProjects',
    title: ['Menedżer projektów', 'Project Manager'],
    desc: [
      'Otwiera listę zapisanych projektów, import paczek .biotop.zip/.json oraz przełączanie wersji roboczych.',
      'Opens saved projects, .biotop.zip/.json bundle import, and workspace switching.',
    ],
  },
  {
    selector: 'button[onclick*="saveCurrentProject"]',
    title: ['Zapisz projekt', 'Save Project'],
    desc: [
      'Zapisuje bieżącą specyfikację, parametry fizyczne i notatki w aktywnym projekcie.',
      'Saves the current specification, physics settings, and metadata to the active project.',
    ],
    shortcut: 'Ctrl+S',
  },
  {
    selector: 'button[onclick*="saveProjectAs"]',
    title: ['Zapisz jako kopię', 'Save As New Copy'],
    desc: [
      'Tworzy nowy projekt na bazie obecnego stanu bez nadpisywania oryginału.',
      'Creates a new project copy from the current state without overwriting the original.',
    ],
    shortcut: 'Ctrl+Shift+S',
  },
  {
    selector: 'button[onclick*="exportProjectBundleZip"]',
    title: ['Eksport paczki .biotop.zip', 'Export .biotop.zip Bundle'],
    desc: [
      'Pakuje specyfikację JSON, siatkę STL/PLY, podglądy oraz raporty MES do jednego archiwum ZIP.',
      'Bundles the JSON spec, STL/PLY mesh, previews, and FEM reports into a single ZIP archive.',
    ],
  },
  {
    selector: '#btnUndoSpec',
    title: ['Cofnij zmianę specyfikacji', 'Undo Spec Change'],
    desc: [
      'Przywraca poprzedni stan parametrów i geometrii z lokalnego stosu historii.',
      'Restores the previous parameter and geometry state from the local undo stack.',
    ],
    shortcut: 'Ctrl+Z',
  },
  {
    selector: '#btnRedoSpec',
    title: ['Ponów zmianę specyfikacji', 'Redo Spec Change'],
    desc: [
      'Przywraca cofniętą zmianę parametrów lub geometrii.',
      'Reapplies a previously undone parameter or geometry change.',
    ],
    shortcut: 'Ctrl+Y',
  },
  {
    selector: '#btnScopeConceptual',
    title: ['Tryb Koncepcyjny (Preludium Technologii Przyszłości)', 'Conceptual Mode (Prelude to Future Tech)'],
    desc: [
      'Zero ograniczeń technologii produkcji: bez limitów stołu, dyszy, zwisów czy szalunków. Tworzy struktury wewnętrzne (kość, TPMS), pustą powłokę lub swobodny monolit bez problemu szalunku.',
      'Zero manufacturing constraints: no bed, nozzle, overhang, or formwork limits. Creates internal structures (bone, TPMS), hollow shells, or formwork-free solid monoliths.',
    ],
  },
  {
    selector: '#btnScopePrint3d',
    title: ['Tryb Druk 3D / Szalunek (Realia Produkcji)', '3D Print / Formwork Mode (Production Reality)'],
    desc: [
      'Jedyny tryb trzymający się dzisiejszych metod wytwarzania: kontrola wymiarów stołu, audyt grubości ścianek, ażur STL, realny szalunek i dzielenie na części.',
      'The only mode adhering to today’s manufacturing realities: build-plate checks, wall-thickness audit, STL infill, real formwork, and bed splitting.',
    ],
  },
  {
    selector: '#conceptualModeInfo',
    title: ['Preludium Technologii Przyszłości', 'Prelude to Future Technologies'],
    desc: [
      'Odrzucamy tu ograniczenia dzisiejszego druku, CNC i szalunków, badając struktury wewnętrzne (kość, TPMS), pustą powłokę (jak rura) lub lity monolit bez barier wykonawczych.',
      'Rejects today’s printing, CNC, and formwork limits to explore bone-like interiors, hollow surface-only shells, or unconstrained solid monoliths.',
    ],
  },
  {
    selector: '#conceptualReportCard',
    title: ['Diagnostyka Formy Koncepcyjnej', 'Conceptual Form Diagnostics'],
    desc: [
      'Weryfikuje czystą fizykę MES i strukturę wewnętrzną bez kar za zwisy, dyszę czy wykonalność szalunku.',
      'Verifies pure FEM physics and internal structure without penalties for overhangs, nozzle width, or formwork feasibility.',
    ],
  },

  // Pipeline Stepper
  {
    selector: '#stepPill1',
    title: ['Etap 1: Koncept & Wymiary', 'Stage 1: Concept & Size'],
    desc: [
      'Ustawia gabaryty zewnętrzne, strefy obciążeń/podpór i prymitywy szkicu bionicznego (bez pełnego MES).',
      'Prepares bounding box, load/support zones, and bionic sketch primitives (fast, no full FEM).',
    ],
  },
  {
    selector: '#stepPill2',
    title: ['Etap 2: Fizyka MES 3D', 'Stage 2: 3D FEM Physics'],
    desc: [
      'Uruchamia trójwymiarową analizę naprężeń i optymalizację topologii (SIMP, SKO, przebudowa kości).',
      'Runs 3D Finite Element stress analysis and topology optimization (SIMP, SKO, bone remodeling).',
    ],
  },
  {
    selector: '#stepPill3',
    title: ['Etap 3: Siatka HD & CAD', 'Stage 3: HD Mesh & CAD'],
    desc: [
      'Generuje gładką powierzchnię SDF, wzory bioniczne, kanały naczyniowe oraz dokładne interfejsy CAD.',
      'Generates the smooth SDF surface, bionic patterns, vascular channels, and exact CAD interfaces.',
    ],
  },
  {
    selector: '#stepPill4',
    title: ['Etap 4: Druk 3D & Podział', 'Stage 4: 3D Print & Split'],
    desc: [
      'Wykona audyt DfAM (zwisy, grubość ścianek), przygotuje szalunek oraz podział pod stół drukarki.',
      'Runs DfAM printability checks (overhangs, wall thickness), formwork, and build-plate splitting.',
    ],
  },
  {
    selector: '#btnRebuildMode',
    title: ['Tryb przeliczania (Auto / Na żądanie)', 'Rebuild Mode (Auto / On-Demand)'],
    desc: [
      'W trybie Auto każda zmiana suwaka odświeża model automatycznie; Na żądanie pozwala zmienić wiele naraz.',
      'Auto mode rebuilds on every slider change; On-Demand lets you batch multiple parameter edits first.',
    ],
  },
  {
    selector: '#btnApplyChangesNow',
    title: ['Przelicz zmiany teraz', 'Apply Changes Now'],
    desc: [
      'Natychmiast uruchamia przeliczenie modelu dla oczekujących zmian parametrów.',
      'Immediately triggers model recomputation for pending parameter edits.',
    ],
  },
  {
    selector: '#chkStepByStep',
    title: ['Tryb Krok-po-Kroku', 'Step-by-Step Mode'],
    desc: [
      'Zatrzymuje potok po każdym etapie, abyś mógł obejrzeć wynik pośredni przed przejściem dalej.',
      'Pauses the pipeline after each stage so you can inspect intermediate results before continuing.',
    ],
  },
  {
    selector: '#btnNextStage',
    title: ['Następny etap potoku', 'Run Next Stage'],
    desc: [
      'Przechodzi dokładnie o jeden etap dalej (np. z Etapu 2 MES do Etapu 3 Siatki HD).',
      'Advances the pipeline by one stage (e.g. from Stage 2 FEM to Stage 3 HD Mesh).',
    ],
  },
  {
    selector: 'button[onclick*="runFullPipeline"]',
    title: ['Pełny potok Auto 1→4', 'Full Pipeline Auto 1→4'],
    desc: [
      'Wykonuje kompletny proces od bryły bazowej, przez fizykę MES i morfogenezę, aż po audyt druku 3D.',
      'Executes the entire workflow from layout through 3D FEM and morphogenesis to 3D print checks.',
    ],
  },

  // Tab 1: Concept & AI + Parameter Assistant
  {
    selector: '#inpDimX, #inpDimY, #inpDimZ',
    title: ['Wymiary gabarytowe X / Y / Z [mm]', 'Bounding Box X / Y / Z [mm]'],
    desc: [
      'Określa maksymalną przestrzeń roboczą obiektu w milimetrach (szerokość X, głębokość Y, wysokość Z).',
      'Defines the outer design envelope in millimeters (width X, depth Y, height Z).',
    ],
  },
  {
    selector: '#chkKeepBolts',
    title: ['Zachowaj średnice śrub przy skalowaniu', 'Preserve Bolt Diameters on Scale'],
    desc: [
      'Przy zmianie rozmiaru bryły utrzymuje stałe wymiary otworów montażowych (np. M5/M6) zamiast je rozciągać.',
      'Keeps mounting hole diameters constant (e.g. M5/M6) when rescaling overall part dimensions.',
    ],
  },
  {
    selector: '#assistSummary',
    title: ['Asystent Parametrów (AI)', 'Parameter Assistant (AI)'],
    desc: [
      'Rozmowa krok-po-kroku: opisz cel, wymiary, materiał lub obciążenie, a asystent dobierze parametry formularza.',
      'Conversational helper: describe purpose, size, load, or material and it fills matching form parameters.',
    ],
    tip: ['Możesz dołączyć zdjęcia referencyjne i zobaczyć tabelę zmian przed zastosowaniem.', 'Supports attached reference photos and previews a parameter diff before applying.'],
  },
  {
    selector: '#assistProviderSelect, #assistModelSelect, #assistEffortSelect',
    title: ['Silnik i poziom analizy Asystenta', 'Assistant Engine & Effort'],
    desc: [
      'Wybiera model AI (lub szybki tryb regułowy offline) używany przez okienko rozmowy o parametrach.',
      'Selects the AI provider/model (or offline rule engine) used by the parameter chat assistant.',
    ],
  },
  {
    selector: '#assistApplyBtn',
    title: ['Zastosuj zaznaczone parametry', 'Apply Selected Parameters'],
    desc: [
      'Wpisuje zaznaczone w tabeli propozycje Asystenta do kontrolek formularza i odświeża model.',
      'Writes the checked parameter suggestions into Studio controls and schedules a model update.',
    ],
  },
  {
    selector: '#assistApplyRunBtn',
    title: ['Zastosuj i generuj z AI', 'Apply & Generate with AI'],
    desc: [
      'Jednym kliknięciem stosuje parametry z tabeli, przenosi wygenerowany opis do promptu i uruchamia projektowanie AI.',
      'One-click workflow: applies suggested parameters, fills the main prompt, and starts AI generation.',
    ],
  },
  {
    selector: '#assistUndoBtn',
    title: ['Cofnij parametry Asystenta', 'Undo Assistant Parameters'],
    desc: [
      'Przywraca wartości kontrolek sprzed ostatniego kliknięcia „Zastosuj parametry”.',
      'Reverts UI controls to their values prior to the last applied Assistant patch.',
    ],
  },
  {
    selector: '#assistUsePromptBtn',
    title: ['Wstaw opis do głównego promptu', 'Insert Description into Prompt'],
    desc: [
      'Kopiuje doprecyzowany przez Asystenta opis inżynierski bezpośrednio do pola „Opisz co chcesz zaprojektować”.',
      'Copies the refined engineering brief from the Assistant into the main AI prompt input.',
    ],
  },
  {
    selector: '#aiProviderSelect, #aiModelSelect, #aiEffortSelect',
    title: ['Główny silnik projektowy AI', 'Main AI Design Engine'],
    desc: [
      'Wybiera dostawcę AI (Claude, Gemini, OpenAI, lokalna Ollama, Antigravity MCP lub tryb heurystyczny) oraz głębię rozumowania.',
      'Selects the AI provider (Claude, Gemini, OpenAI, local Ollama, Antigravity MCP, or heuristic) and reasoning effort.',
    ],
  },
  {
    selector: '#refDropZone',
    title: ['Referencje foto i wideo', 'Photo & Video References'],
    desc: [
      'Przeciągnij zdjęcia, szkice lub krótkie wideo (Ctrl+V też działa) — multimodalne AI oraz Krytyk użyją ich jako inspiracji.',
      'Drop images, sketches, or short videos (Ctrl+V works too) so multimodal AI and Critic inspect them.',
    ],
  },
  {
    selector: '#chkIterativeMode',
    title: ['Pętla: Wytwórz → Oceń → Popraw', 'Loop: Build → Critique → Refine'],
    desc: [
      'Uruchamia wieloetapowego agenta, który po każdej iteracji robi MES, render 4-rzutowy i poprawia projekt wg uwag Krytyka.',
      'Runs the multi-step agent that performs FEM, 4-view renders, and critic-guided refinements across iterations.',
    ],
  },
  {
    selector: '#rngAiIters',
    title: ['Maksymalna liczba iteracji AI', 'Maximum AI Iterations'],
    desc: [
      'Określa ile cykli Wytwórz → Oceń → Popraw wykona agent (więcej iteracji = wyższa jakość kosztem czasu).',
      'Sets how many Build → Critique → Refine cycles the agent runs (higher = better quality, longer runtime).',
    ],
  },
  {
    selector: '#chkForceFullIters',
    title: ['Wymuś pełne N iteracji', 'Force Full N Iterations'],
    desc: [
      'Zapobiega wcześniejszemu zatrzymaniu pętli po osiągnięciu wysokiej oceny, by dopracować detale.',
      'Prevents early stopping when the score threshold is reached so the agent keeps polishing details.',
    ],
  },
  {
    selector: '#aiCriticSelect',
    title: ['Rola Krytyka (Multi-Agent)', 'Critic Role (Multi-Agent)'],
    desc: [
      'Pozwala wyznaczyć osobny model (np. inny dostawca) do obiektywnej oceny rzutów 3D i metryk MES.',
      'Assigns a dedicated model (optionally a different provider) to audit 3D renders and FEM metrics.',
    ],
  },
  {
    selector: '#btnAiNew',
    title: ['Nowy Projekt AI', 'New AI Design'],
    desc: [
      'Tworzy zupełnie nową geometrię i strategię bioniczną na podstawie promptu, referencji i ustawień charakteru.',
      'Generates a fresh geometry and bionic strategy from your prompt, references, and character preferences.',
    ],
  },
  {
    selector: '#btnAiRefine',
    title: ['Zmień obecny model (AI Refine)', 'Refine Current Model (AI)'],
    desc: [
      'Modyfikuje aktualnie załadowaną konstrukcję wg nowej instrukcji, zachowując jej główne strefy i wymiary.',
      'Modifies the currently loaded design according to your instruction while preserving core zones.',
    ],
  },
  {
    selector: '#btnCritiqueCurrent',
    title: ['Oceń obecny model (Krytyk 4-rzutowy)', 'Critique Current Model (4-View)'],
    desc: [
      'Renderuje 4 rzuty 3D obecnej bryły i uruchamia audyt Krytyka (ocena 0–10, wady, zalety i instrukcja poprawy).',
      'Renders 4 orthographic/iso views of the active model and runs a Critic audit (0–10 score, defects, fix tips).',
    ],
  },
  {
    selector: 'button[onclick*="openVariantsModal"]',
    title: ['Galeria Wariantów A/B/C', 'A/B/C Variants Gallery'],
    desc: [
      'Generuje równolegle 3 odmienne koncepcje konstrukcyjne (lub Top-3 ewolucji genetycznej) do porównania i krzyżowania.',
      'Generates 3 distinct structural concepts (or Genetic Top-3) side-by-side for comparison and breeding.',
    ],
  },
  {
    selector: 'button[onclick*="openSubscriptionModal"]',
    title: ['Eksport / Import JSON (AI Exchange)', 'Export / Import JSON (AI Exchange)'],
    desc: [
      'Generuje gotowy pakiet promptu do wklejenia w czacie zewnętrznego AI (ChatGPT, Claude, Grok) i wczytuje zwrotny JSON.',
      'Builds a ready prompt packet for external AI web chats and imports the returned JSON spec.',
    ],
  },

  // Tab 2: Physics
  {
    selector: '#materialSelect',
    title: ['Materiał konstrukcyjny', 'Structural Material'],
    desc: [
      'Ustala moduł Younga, granicę plastyczności, gęstość i parametry druku dla obliczeń MES oraz masy.',
      'Sets Young’s modulus, yield strength, density, and print properties for FEM and mass estimation.',
    ],
  },
  {
    selector: '#rngGrav',
    title: ['Przyspieszenie grawitacyjne [g]', 'Gravity Acceleration [g]'],
    desc: [
      'Skaluje obciążenie własne i ciężar masy użytkowej (np. 1g Ziemia, 0.38g Mars, 0.16g Księżyc, >1g przeciążenia).',
      'Scales self-weight and live-load gravity (e.g. 1g Earth, 0.38g Mars, 0.16g Moon, or high-g maneuvers).',
    ],
  },
  {
    selector: '#rngDyn',
    title: ['Współczynnik dynamiczny (udary)', 'Dynamic Load Factor'],
    desc: [
      'Mnożnik uwzględniający drgania, uderzenia i nagłe hamowanie/przyspieszenie podczas pracy części.',
      'Multiplier accounting for vibration, impact shocks, and sudden acceleration during operation.',
    ],
  },
  {
    selector: '#chkSelfWeight',
    title: ['Uwzględnij ciężar własny w MES', 'Include Self-Weight in FEM'],
    desc: [
      'Dodaje masę samej konstrukcji do równań MES — kluczowe dla dużych rozpiętości, betonu i architektury.',
      'Adds structural self-weight to the FEM load vector — essential for long spans, concrete, and architecture.',
    ],
  },
  {
    selector: '#rngSelfWeightFactor',
    title: ['Mnożnik ciężaru własnego', 'Self-Weight Multiplier'],
    desc: [
      'Pozwala symulować dodatkowy balast lub zwiększony udział masy własnej w obliczeniach wytrzymałościowych.',
      'Scales the self-weight contribution to simulate extra dead load or conservative safety margins.',
    ],
  },
  {
    selector: '#rngLiveMassKg',
    title: ['Masa użytkowa [kg]', 'Live Load Mass [kg]'],
    desc: [
      'Określa masę spoczywającą na konstrukcji (np. ciężar ciała na krześle); przelicza się na siłę w niutonach.',
      'Specifies payload mass supported by the part (e.g. user weight on a chair); syncs with force in Newtons.',
    ],
  },
  {
    selector: '#rngForce',
    title: ['Siła robocza [N]', 'Working Force [N]'],
    desc: [
      'Bezpośrednie obciążenie w niutonach przykładane do stref Load w solverze MES 3D.',
      'Direct force magnitude in Newtons applied to Load zones in the 3D FEM solver.',
    ],
  },
  {
    selector: '#chkGravLiveLoad',
    title: ['Skaluj masę użytkową przez g', 'Scale Live Load by Gravity'],
    desc: [
      'Gdy aktywne, masa użytkowa [kg] zmienia swoją siłę nacisku wraz z grawitacją [g] i współczynnikiem dynamicznym.',
      'When enabled, live load mass [kg] scales its force with gravity [g] and dynamic factor.',
    ],
  },
  {
    selector: '#primaryLoadDirSelect',
    title: ['Kierunek głównego obciążenia', 'Primary Load Direction'],
    desc: [
      'Wymusza kierunek działania siły głównej lub pozostawia tryb Auto wynikający ze stref obciążenia.',
      'Overrides the primary load vector or leaves Auto mode derived from defined load zones.',
    ],
  },
  {
    selector: '#rngSnow, #rngWind, #rngWindDir',
    title: ['Obciążenia środowiskowe (Śnieg / Wiatr)', 'Environmental Loads (Snow / Wind)'],
    desc: [
      'Symuluje parcie śniegu na rzut poziomy [kPa] oraz napór wiatru [kPa] z wybranego azymutu [°].',
      'Applies snow pressure [kPa] on roof projections and lateral wind pressure [kPa] from the chosen azimuth.',
    ],
  },

  // Tab 3: Morphology & FEM
  {
    selector: '#optMethod',
    title: ['Prawo optymalizacji MES', 'FEM Optimization Law'],
    desc: [
      'Wybiera algorytm doboru materiału: Auto-Supreme, SIMP, SKO (wzrost drzew), przebudowę kości lub miks strefowy.',
      'Chooses material distribution law: Auto-Supreme, SIMP, SKO tree growth, bone remodeling, or zonal mix.',
    ],
  },
  {
    selector: '#rngSafetyFactor',
    title: ['Docelowy współczynnik bezpieczeństwa (SF)', 'Target Safety Factor (SF)'],
    desc: [
      'Minimalny zapas wytrzymałości (naprężenie dopuszczalne / maks. Von Mises). Wyższe SF daje grubsze i cięższe żebra.',
      'Required strength margin (allowable / max Von Mises stress). Higher SF yields thicker, stiffer struts.',
    ],
  },
  {
    selector: '#constructionMode',
    title: ['Forma konstrukcyjna', 'Structural Form'],
    desc: [
      'Definiuje makro-architekturę bryły: skorupa pełna, ażur, kratownica, egzoszkielet, podwójna skóra lub Hiper-3D.',
      'Defines macro-architecture: solid shell, openwork lattice, truss, exoskeleton, double skin, or Hyper-3D.',
    ],
  },
  {
    selector: '#bioPattern',
    title: ['Wzór bioniczny (Mikrostruktura)', 'Bionic Pattern (Microstructure)'],
    desc: [
      'Organiczny wzór wypełnienia: Voronoi, żyłkowanie liścia, kość beleczkowa, gyroid, bambus, łódzik lub gąbka szklana.',
      'Organic pattern: Voronoi, leaf venation, trabecular bone, gyroid, bamboo nodes, nautilus, or glass sponge.',
    ],
  },
  {
    selector: '#rngSpatialFreedom',
    title: ['Ekspansja przestrzenna 3D', '3D Spatial Freedom'],
    desc: [
      'Pozwala żebrom wychodzić łukami i przyporami poza prosty obrys bryły, budując przestrzenną kratownicę.',
      'Lets arches and buttresses expand out of the tight bounding box into true 3D spatial trusses.',
    ],
  },
  {
    selector: '#rngBionicFlair',
    title: ['Ekspresja bioniczna (Flair)', 'Bionic Expression (Flair)'],
    desc: [
      'Steruje intensywnością perforacji, organicznych krzywizn i rzeźbiarskiego charakteru geometrii.',
      'Controls the intensity of organic perforations, curvature, and sculptural bionic character.',
    ],
  },
  {
    selector: '#chkAutoOptByChar',
    title: ['Auto-dobór prawa MES do wzoru', 'Auto-Match FEM Law to Pattern'],
    desc: [
      'Automatycznie paruje wybrany wzór bioniczny z najlepiej pasującym algorytmem (np. Liść → SKO, Kość → Bone).',
      'Automatically pairs your chosen bionic pattern with the best-matching FEM algorithm.',
    ],
  },
  {
    selector: '.btn-auto-supreme',
    title: ['Tryb Auto-Supreme', 'Auto-Supreme Mode'],
    desc: [
      'Przekazuje pełną decyzję silnikowi — sam dobierze optymalny miks praw MES, form i wzorów w różnych strefach.',
      'Delegates full morphological synthesis so the engine picks optimal FEM laws and patterns per zone.',
    ],
  },
  {
    selector: 'button[onclick*="activateHyperSpatialMode"]',
    title: ['Przestrzenna forma Hiper-3D', 'Hyper-3D Spatial Form'],
    desc: [
      'Natychmiast włącza maksymalną ekspansję 3D, przypory łukowe i wysoką ekspresję bioniczną.',
      'Instantly enables maximum 3D spatial freedom, buttress arches, and high bionic expression.',
    ],
  },
  {
    selector: '#rngVf',
    title: ['Frakcja objętości (VF)', 'Volume Fraction (VF)'],
    desc: [
      'Docelowy udział materiału względem pełnego prostopadłościanu — im mniejszy, tym lżejsza i bardziej ażurowa bryła.',
      'Target material ratio relative to the full design box — lower values produce lighter, more open structures.',
    ],
  },
  {
    selector: '#rngCortical',
    title: ['Grubość kory zewnętrznej [mm]', 'Cortical Shell Thickness [mm]'],
    desc: [
      'Grubość gładkiej warstwy zewnętrznej (jak zbita kora kości) wokół porowatego wnętrza.',
      'Thickness of the dense outer skin (like cortical bone) wrapping the porous interior.',
    ],
  },
  {
    selector: '#rngPorosity',
    title: ['Porowatość wewnętrzna', 'Internal Porosity'],
    desc: [
      'Określa stopień rozrzedzenia komórek bionicznych w słabiej obciążonych partiach modelu.',
      'Controls void ratio of bionic cells in lower-stress regions of the structure.',
    ],
  },
  {
    selector: '#rngScale',
    title: ['Skala komórek wzoru [mm]', 'Pattern Cell Scale [mm]'],
    desc: [
      'Rozmiar pojedynczego oczka Voronoi, gyroidu lub beleczki kostnej w milimetrach.',
      'Characteristic size of a single Voronoi cell, gyroid period, or trabecula in millimeters.',
    ],
  },
  {
    selector: '#meshQuality, #hwProfile',
    title: ['Jakość siatki HD i profil sprzętowy', 'HD Mesh Quality & Hardware Profile'],
    desc: [
      'Draft daje podgląd w sekundy; High/Ultra zwiększa gęstość wokseli SDF dla gładkich detali i małych oczek.',
      'Draft previews in seconds; High/Ultra increases SDF voxel resolution for crisp fine details.',
    ],
  },
  {
    selector: '#chkExactCad',
    title: ['Dokładne gniazda CAD (Bool)', 'Exact CAD Sockets (Boolean)'],
    desc: [
      'Wycina lub dokleja precyzyjne powierzchnie styków, otwory pod śruby i płaskie podkładki montażowe.',
      'Applies exact boolean mating faces, bolt holes, and flat mounting pads onto the organic mesh.',
    ],
  },
  {
    selector: '#chkFlatBase',
    title: ['Płaska podstawa (Pod stół 3D)', 'Flat Base Cut (3D Print Bed)'],
    desc: [
      'Spłaszcza spód bryły w osi Z, zapewniając stabilne przyleganie do stołu drukarki lub podłoża.',
      'Flattens the bottom Z plane for stable build-plate adhesion or ground contact.',
    ],
  },
  {
    selector: '#chkWolffAlign',
    title: ['Orientacja wg Prawa Wolffa', 'Wolff Stress-Aligned Cells'],
    desc: [
      'Obraca lokalne kierunki żeber i komórek zgodnie z głównymi wektorami naprężeń MES z Etapu 2.',
      'Aligns local struts and cells with principal FEM stress trajectories computed in Stage 2.',
    ],
  },
  {
    selector: '#chkMurrayVascular',
    title: ['Kanały naczyniowe (Prawo Murraya)', 'Murray-Law Vascular Channels'],
    desc: [
      'Drąży wewnątrz bryły rozgałęzioną sieć kanałów o proporcjach średnic wg prawa Murraya (d³ = Σ dᵢ³).',
      'Carves an internal branching vascular network obeying Murray’s law diameter scaling (d³ = Σ dᵢ³).',
    ],
  },
  {
    selector: '#rngPerturbStrength, #rngSpatialDropout, #inpRandomSeed',
    title: ['Eksploracja stochastyczna SGLD i Seed', 'SGLD Stochastic Exploration & Seed'],
    desc: [
      'Kontrolowany szum i losowe tłumienie wokseli pozwalają odkrywać alternatywne gałęzie kratownicy przy różnych ziarnach.',
      'Controlled noise and spatial dropout discover alternative load paths across different random seeds.',
    ],
  },
  {
    selector: '#chkGeneticEnabled, #btnRunGenetic',
    title: ['Ewolucja Genetyczna (NSGA-II + MAP-Elites)', 'Memetic Genetic Evolution'],
    desc: [
      'Krzyżuje i mutuje populację topologii, szukając najlepszego kompromisu między sztywnością, masą i bioniką.',
      'Breeds and mutates topology populations to optimize stiffness, mass, and bionic form simultaneously.',
    ],
  },

  // Tab 4: Manufacturing & Formwork
  {
    selector: '#bedPresetSelect, #nozzleSelect',
    title: ['Profil drukarki i średnica dyszy', 'Printer Profile & Nozzle Diameter'],
    desc: [
      'Ustala wymiary stołu roboczego oraz minimalną bezpieczną grubość ścianki druku (wielokrotność ścieżki dyszy).',
      'Sets build-volume dimensions and minimum printable wall thickness derived from nozzle diameter.',
    ],
  },
  {
    selector: '.structure-card[data-structure-mode="solid_slicer"]',
    title: ['Pełna bryła dla Slicera', 'Solid Mesh for Slicer'],
    desc: [
      'Eksportuje pełną objętość zewnętrzną — wypełnieniem (gyroid/kratka) zarządza slicer np. Bambu Studio lub PrusaSlicer.',
      'Exports a solid outer volume so your slicer controls infill percentage and pattern.',
    ],
  },
  {
    selector: '.structure-card[data-structure-mode="bionic_infill"]',
    title: ['Ażur bioniczny w STL', 'Bionic Infill in STL'],
    desc: [
      'Wypala strukturę komórkową bezpośrednio w geometrii STL, dostosowaną gęstością do mapy naprężeń MES.',
      'Bakes stress-adaptive bionic lattice cells directly into the exported STL geometry.',
    ],
  },
  {
    selector: '.structure-card[data-structure-mode="hollow_shell"]',
    title: ['Pusta skorupa + otwory spustowe', 'Hollow Shell + Drain Holes'],
    desc: [
      'Tworzy wydrążoną skorupę o zadanej ściance (idealne do żywic SLA/MSLA lub lekkich odlewów) z otworami odpływowymi.',
      'Creates a thin-walled hollow shell with drain ports — ideal for resin SLA/MSLA or lightweight castings.',
    ],
  },
  {
    selector: '.structure-card[data-structure-mode="formwork_fill"]',
    title: ['Szalunek + Zalew (Pianka PU / Beton / Żywica)', 'Formwork + Cast Fill (PU / Concrete / Resin)'],
    desc: [
      'Drukuje zewnętrzną formę (tracony szalunek lub rozbieralną) z króćcem zalewowym, odpowietrznikami i analizą ciśnienia.',
      'Prints an outer stay-in-place or removable mold with pour port, air vents, and hydrostatic pressure analysis.',
    ],
  },
  {
    selector: '#fwMode, #fwFillMaterial, #fwReinforcement, #fwApplicatorPreset',
    title: ['Konfiguracja szalunku i zalewu', 'Formwork & Cast Configuration'],
    desc: [
      'Dobiera materiał rdzenia (pianka PU, beton, geopolymer, żywica), zbrojenie włóknem oraz średnicę króćca pod dyszę/pistolet.',
      'Configures core fill material (PU foam, concrete, geopolymer, resin), reinforcement, and applicator nozzle port.',
    ],
  },
  {
    selector: '#splitStyleSelect, #inpSeamClearance, #chkStressGuided, #chkDowelPins',
    title: ['Podział na części pod stół drukarki', 'Bed Split & Joinery'],
    desc: [
      'Dzieli zbyt duży model na segmenty mieszczące się na stole z zamkami (jaskółczy ogon, kołki) i omijaniem stref wysokich naprężeń.',
      'Splits oversized models to fit your print bed with puzzle/dowel joints routed away from peak stress zones.',
    ],
  },
  {
    selector: '#btnDlFieldNpz, #btnDlWolffJson, #btnDlOrganRecipeZip',
    title: ['Organ Recipe & Reality Bridge', 'Organ Recipe & Reality Bridge'],
    desc: [
      'Eksportuje surowe pola 3D (.npz), tensory Wolffa (.json) lub kompletny przepis odtworzenia organu.',
      'Exports raw 3D fields (.npz), Wolff stress tensors (.json), or the full reproducible organ recipe bundle.',
    ],
  },
  {
    selector: '#btnDownloadCalCoupons, #btnSubmitRealityCal',
    title: ['Kalibracja suwmiarką (Reality Bridge)', 'Caliper Calibration (Reality Bridge)'],
    desc: [
      'Pozwala wydrukować kupony testowe, zmierzyć rzeczywistą ściankę/skurcz i skorygować solver pod Twoją drukarkę.',
      'Lets you print calibration coupons, enter caliper measurements, and tune the solver for your real printer.',
    ],
  },

  // 3D Viewport Toolbar
  {
    selector: '#btnModeStress',
    title: ['Widok mapy naprężeń MES', 'FEM Stress Map View'],
    desc: [
      'Koloruje model od niebieskiego (niskie naprężenia) po czerwony (koncentracje naprężeń Von Misesa).',
      'Colors the mesh from blue (low stress) to red (peak Von Mises stress concentrations).',
    ],
  },
  {
    selector: '#btnModeMat',
    title: ['Widok materiału', 'Material Appearance View'],
    desc: [
      'Wyświetla bryłę w naturalnym kolorze wybranego tworzywa, metalu, betonu lub kompozytu.',
      'Renders the model using the physical color and finish of the selected material.',
    ],
  },
  {
    selector: '#btnModeBone',
    title: ['Widok kości bionicznej', 'Bionic Bone View'],
    desc: [
      'Matowy, kontrastowy odcień kości ułatwiający ocenę krzywizn, otworów i gładkości przejść.',
      'Matte ivory bone shader optimized for inspecting organic curvature, fillets, and transitions.',
    ],
  },
  {
    selector: '#btnModeWire',
    title: ['Siatka trójkątów (Wireframe)', 'Triangle Wireframe View'],
    desc: [
      'Pokazuje topologię trójkątów wygenerowanej siatki STL oraz gęstość podziału powierzchni.',
      'Reveals the underlying triangle tessellation and local mesh resolution of the STL.',
    ],
  },
  {
    selector: '#btnModeXray',
    title: ['Podgląd RTG (X-Ray)', 'X-Ray Translucent View'],
    desc: [
      'Prześwietla zewnętrzną warstwę korową, odsłaniając wewnętrzne beleczki kostne, przegrody ptasie, TPMS i kanały.',
      'Renders a translucent cortex so trabecular bone struts, avian septa, TPMS, and channels inside are visible.',
    ],
  },
  {
    selector: '#btnCtScan',
    title: ['Animowany Skan CT', 'Animated CT Slice Scan'],
    desc: [
      'Płynnie przesuwa płaszczyznę przekroju przez całą bryłę jak tomograf komputerowy.',
      'Smoothly sweeps the section plane across the entire part like a CT scanner.',
    ],
  },
  {
    selector: '#conceptualCoreSelect',
    title: ['Struktura wewnętrzna (Morfologia)', 'Internal Structure (Morphology)'],
    desc: [
      'Wybiera architekturę wnętrza (rdzeń kostny, TPMS, przegrody ptasie, pustą powłokę/rurę, FGM lub lity monolit) bezpośrednio w Morfologii — zarówno w trybie Koncepcyjnym, jak i w bionicznej strukturze wypełnienia Druku 3D.',
      'Selects internal core architecture (bone core, TPMS, avian septa, hollow shell/tube, FGM, or solid monolith) directly in Morphology — both for Conceptual mode and 3D Print bionic infill.',
    ],
  },
  {
    selector: '#rngCoreExpansion',
    title: ['Ekspansja Struktur Wewnętrznych (Gąbczastość)', 'Internal Core Expansion (Sponginess)'],
    desc: [
      'Pogrubia przekrój obiektu na zewnątrz, wypełniając powiększone wnętrze silnie napowietrzoną, gąbczastą strukturą (jak w kościach ptaków). Zwiększa moment bezwładności i sztywność zginania przy niskiej masie.',
      'Inflates the part cross-section outward while filling the expanded interior with a highly aerated spongy/pneumatic core (like bird bones), boosting bending inertia and stiffness-to-weight ratio.',
    ],
  },
  {
    selector: '#coreExpansionMode',
    title: ['Tryb Ekspansji Rdzenia', 'Core Expansion Mode'],
    desc: [
      'Adaptacyjna MES: pogrubia mocniej strefy wysokich naprężeń i wyboczenia, chroniąc gniazda montażowe. Izomasowa: dąży do stałej masy, zamieniając lity materiał w szerszy, bardziej napowietrzony przekrój. Równomierna: jednolite pogrubienie całej bryły.',
      'Stress-Adaptive: thickens high-stress/buckling regions while protecting mounting interfaces. Iso-Mass: keeps mass near-constant while maximizing cross-section inertia. Uniform: even pneumatic inflation everywhere.',
    ],
  },
  {
    selector: '#rngAvianReinforcement',
    title: ['Wzmocnienie Ptasim Rdzeniem (Przegrody)', 'Avian Core Reinforcement (Septa)'],
    desc: [
      'Zwiększa rolę pneumatycznego rdzenia kości ptasiej: dokłada ukośne przegrody antywyboczeniowe i komory powietrzne wewnątrz dowolnej wybranej architektury wnętrza.',
      'Boosts the role of the pneumatic bird-bone core by adding diagonal anti-buckling septa and air chambers inside any selected internal core architecture.',
    ],
  },
  {
    selector: '#chkEpiphysisGradient',
    title: ['Gradient Epifiza–Trzon (Anatomia Kości)', 'Epiphysis–Diaphysis Bone Gradient'],
    desc: [
      'Automatycznie zagęszcza gąbkę beleczkową przy nasadach i gniazdach montażowych (epifiza), płynnie przechodząc w lekki, niemal pusty pneumatyczny trzon z przegrodami w środku rozpiętości (diafiza).',
      'Automatically densifies cancellous bone sponge near mounting joints (epiphysis) while transitioning into an ultra-light pneumatic shaft with anti-buckling septa mid-span (diaphysis).',
    ],
  },
  {
    selector: '#chkAnisoExpansion',
    title: ['Kierunkowa Ekspansja Zginania (Owal / Dwuteownik)', 'Directional Bending-Plane Expansion'],
    desc: [
      'Zamiast pogrubiać równomiernie we wszystkich osiach, rozbudowuje przekrój głównie w płaszczyźnie działania głównej siły — tworząc smukły biomechaniczny profil owalny/dwuteowy o wyższej sztywności.',
      'Instead of isotropic thickening, inflates the cross-section preferentially along the primary load plane — forming a sleek oval/I-beam biomechanical profile with higher bending stiffness.',
    ],
  },
  {
    selector: '#coreFillMaterialSelect',
    title: ['Kompozyt Powłoka + Rdzeń (np. Metal + Piana)', 'Composite Skin + Core Pairing'],
    desc: [
      'Pozwala połączyć sztywną powłokę zewnętrzną (np. Aluminium, Stal, Tytan, PETG) z lekkim rdzeniem pianowym — istniejącym (PU, piana zbrojona włóknem, Alporas) lub koncepcyjnym przyszłości (Piana Metaliczna CMF, Aerożel Grafenowy, NiTi).',
      'Pairs a stiff outer skin (e.g. Aluminum, Steel, Titanium, PETG) with a lightweight foam core — existing industrial (PU, fiber-reinforced foam, Alporas) or futuristic conceptual (Composite Metal Foam CMF, Graphene Aerogel, NiTi).',
    ],
  },
  {
    selector: '#bionicAdvancedPanel',
    title: ['Organiczność & Zaawansowana Bionika (1–6)', 'Organicity & Advanced Bionics (1–6)'],
    desc: [
      'Zestaw 6 narzędzi podnoszących organiczność i biomechanikę: Bio-Fillet Matthecka, hierarchia wieloskalowa Makro+Mezo, żebra po liniach sił głównych, domain warping/tropizm, fenestracje z rantem oraz tryb dwumateriałowy Mięsień+Kość (2× STL).',
      'Six advanced organic & biomechanical tools: Mattheck Bio-Fillet, Macro+Meso multiscale hierarchy, principal stress streamline ribs, organic domain warping/tropism, rimmed fenestrations, and dual-material Muscle+Bone (2× STL).',
    ],
  },
  {
    selector: '#printInfillCoreSelect',
    title: ['Struktura wypełnienia STL (Druk 3D)', 'STL Infill Architecture (3D Print)'],
    desc: [
      'Wypala wybraną strukturę bioniczno-fizyczną bezpośrednio w STL pod dyszę drukarki, zamiast generycznej kratki ze slicera.',
      'Bakes the chosen bionic-physical core directly into the STL under nozzle rules instead of generic slicer infill.',
    ],
  },
  {
    selector: '#coreEfficiencyBox',
    title: ['Efektywność Rdzenia (Indeks Kości)', 'Core Efficiency (Bone Index)'],
    desc: [
      'Porównuje masę oraz sztywność zginania aktualnej struktury wewnętrznej względem pełnego litego monolitu.',
      'Compares mass saving and retained bending stiffness of the current core against a full solid monolith.',
    ],
  },
  {
    selector: '#techGapBanner',
    title: ['Luka Technologiczna (Koncepcja → Dziś)', 'Technology Gap (Concept → Today)'],
    desc: [
      'Wskazuje, co w idealnym modelu koncepcyjnym wymaga adaptacji pod dzisiejszą drukarkę 3D (grubość dyszy, drenaż, zwisy, stół).',
      'Explains which features of the ideal conceptual form require adaptation for today’s 3D printer (nozzle, drainage, overhangs, bed).',
    ],
  },
  {
    selector: '#btnToggleZones',
    title: ['Pokaż strefy obciążeń i podpór', 'Toggle Load & Support Zones'],
    desc: [
      'Włącza/wyłącza wizualizację 3D stref utwierdzenia (zielone), sił (czerwone) i wektorów obciążenia.',
      'Shows or hides 3D markers for fixed supports, applied forces, and load vectors.',
    ],
  },
  {
    selector: '#btnToggleBed',
    title: ['Obrys stołu drukarki 3D', '3D Printer Bed Wireframe'],
    desc: [
      'Wyświetla klatkę objętości roboczej wybranej drukarki wokół modelu.',
      'Displays the active printer build-volume bounding box around your model.',
    ],
  },
  {
    selector: '#btnExplodeSplit',
    title: ['Widok rozstrzelony podziału', 'Exploded Split View'],
    desc: [
      'Rozsuwa w widoku 3D segmenty podzielonego modelu, aby obejrzeć zamki i powierzchnie klejenia.',
      'Separates split parts in 3D view so you can inspect seams, dovetails, and alignment pins.',
    ],
  },
  {
    selector: '#btnToggleWolff',
    title: ['Linie naprężeń Wolffa 3D', '3D Wolff Stress Trajectories'],
    desc: [
      'Nakłada trójwymiarowe linie głównych kierunków rozciągania i ściskania w strukturze.',
      'Overlays 3D principal tension and compression trajectories inside the structure.',
    ],
  },
  {
    selector: '#btnToggleGizmos3D',
    title: ['Interaktywne gizma stref 3D', 'Interactive 3D Zone Gizmos'],
    desc: [
      'Pozwala chwytać i przesuwać punkty podpór/obciążeń bezpośrednio na scenie 3D.',
      'Lets you click and drag support/load zone handles directly in the 3D viewport.',
    ],
  },
  {
    selector: '#btnToggleGrowthTimeline',
    title: ['Oś czasu morfogenezy', 'Morphogenesis Growth Timeline'],
    desc: [
      'Odtwarza animację wzrostu i kształtowania się topologii od pustego pola do finalnej formy.',
      'Replays the topological growth animation from initial envelope to final organic form.',
    ],
  },
  {
    selector: '#btnToggleShowcase',
    title: ['Obrotnica prezentacyjna', 'Turntable Showcase'],
    desc: [
      'Uruchamia płynny obrót kamery wokół gotowego okazu w celu prezentacji 360°.',
      'Starts a smooth 360° turntable camera orbit around your specimen.',
    ],
  },
  {
    selector: '#btnSpecimenReport',
    title: ['Karta okazu (Raport)', 'Specimen Report Card'],
    desc: [
      'Generuje zwięzłą kartę techniczną okazu z wymiarami, masą, SF i parametrami bioniki.',
      'Opens a summary technical card with dimensions, mass, safety factor, and bionic traits.',
    ],
  },
  {
    selector: 'button[onclick*="fitCameraToMesh"]',
    title: ['Wycentruj kamerę', 'Center Camera'],
    desc: [
      'Dopasowuje przybliżenie i punkt obrotu kamery tak, aby cały model mieścił się w oknie.',
      'Resets zoom and camera target so the entire model fits cleanly inside the viewport.',
    ],
  },
  {
    selector: '#btnClearModel',
    title: ['Wyczyść scenę i model', 'Clear Scene & Model'],
    desc: [
      'Usuwa bieżącą geometrię ze sceny i przygotowuje czyste stanowisko do nowego projektu.',
      'Clears the current geometry from the viewport and resets to an empty workspace.',
    ],
  },
  {
    selector: '#clipAxisSelect, #clipSlider, #btnHalfClip',
    title: ['Przekrój dynamiczny 3D', 'Dynamic 3D Section Clip'],
    desc: [
      'Przecina bryłę w osi X/Y/Z, pozwalając zajrzeć do wnętrza ażuru, kanałów naczyniowych i szalunku.',
      'Slices the model along X/Y/Z to inspect internal lattice, vascular channels, and formwork.',
    ],
  },
  // Prompt-First Auto-Director, Web Chat Mode & Dockable Refinement Bar
  {
    selector: '#chkAutoDirectorMode',
    title: ['Auto-Parametry (ze słowa)', 'Auto-Parameters (from prompt)'],
    desc: [
      'Automatycznie dobiera wszystkie parametry konstrukcyjne, wymiary, materiał oraz autofuzję strategii natury na podstawie samego głównego promptu.',
      'Automatically infers all engineering parameters, size, material, and nature strategy autofusion from your main prompt alone.',
    ],
  },
  {
    selector: '#btnModeAutoApi, #btnModeWebChat',
    title: ['Tryb pracy AI (Auto/API vs Czat Web)', 'AI Workflow Mode (Auto/API vs Web Chat)'],
    desc: [
      'Przełącza między automatycznym silnikiem lokalnym/API a pracą ręczną w zwykłym oknie czatu ChatGPT / Gemini / Grok bez kluczy API.',
      'Switches between automatic local/API generation and manual copy-paste workflow in regular ChatGPT / Gemini / Grok web chats (zero API keys).',
    ],
  },
  {
    selector: '#btnToggleWizardMode',
    title: ['Kreator 3-krokowy / Widok Ekspercki', '3-Step Wizard / Expert View'],
    desc: [
      'Przełącza między prowadzonym kreatorem 3 kroków (Słowo → Strategie & AI → Model & Poprawki) a zwartym widokiem roboczym.',
      'Switches between the guided 3-step wizard (Prompt → Strategies & AI → Model & Refinements) and compact expert workspace.',
    ],
  },
  {
    selector: '#btnAutoGenerate, #btnPreviewAutoPlan',
    title: ['Stwórz ze słowa / Decyzje AI', 'Create from Prompt / AI Decisions'],
    desc: [
      '„Decyzje AI” pokazuje proponowane strategie i parametry przed budową; „Stwórz z Auto-Parametrami” od razu generuje model 3D.',
      '"AI Decisions" previews strategy fusion & parameters; "Create with Auto-Params" builds the 3D model immediately.',
    ],
    tip: ['Skrót w polu promptu: Ctrl+Enter.', 'Shortcut in prompt box: Ctrl+Enter.'],
  },
  {
    selector: '#aiDecisionsCard, #strategyFusionBar',
    title: ['Decyzje AI i Autofuzja Strategii', 'AI Decisions & Strategy Autofusion'],
    desc: [
      'Wizualizuje udział procentowy zasad natury i matematyki (np. Kość + Gyroid + Unerwienie) oraz pozwala nadpisać dowolny parametr bez psucia reszty auto.',
      'Visualizes the weighted blend of nature and math strategies and lets you override any parameter without breaking remaining auto settings.',
    ],
  },
  {
    selector: '#webChatModePanel, #btnWebChatCopyPacket, #webChatUniversalInput',
    title: ['Zintegrowany Tryb Zwykłego Czatu AI', 'Unified Web Chat Mode'],
    desc: [
      'Obsługuje nowe modele 3D (JSON), celowane poprawki v1→v2 oraz generowanie i import obrazów (Ctrl+V) bezpośrednio z ChatGPT, Gemini lub Grok.',
      'Supports new 3D models (JSON), targeted v1→v2 refinements, and 2D image generation/import (Ctrl+V) via ChatGPT, Gemini, or Grok.',
    ],
  },
  {
    selector: '#refinementDockCard, #btnRefDockBottom, #btnRefDockSide, #btnRefDockFloat, #btnRefDockMin',
    title: ['Prompt Poprawek (dokowany i pływający)', 'Refinement Bar (Dockable & Floating)'],
    desc: [
      'Celowane poprawki zachowują pełny kontekst modelu, parametrów i historii wersji v1→v2→v3. Możesz zadokować pasek na dole, w panelu bocznym, odpiąć jako okno lub zminimalizować.',
      'Targeted refinements preserve full model, parameter, and v1→v2→v3 history context. Dock at the bottom, right sidebar, float/resize freely, or minimize.',
    ],
  },
  {
    selector: '#moreAiToolsDetails',
    title: ['Więcej narzędzi AI', 'More AI Tools'],
    desc: [
      'Rozwija dodatkowe narzędzia eksperckie: Pełna pętla AI, Galeria Wariantów A/B/C, Krytyk 4-rzutowy, Eksport JSON oraz podłączenie agenta MCP.',
      'Expands extra expert tools: Full AI Loop, A/B/C Variants Gallery, 4-View Critic, JSON Export, and MCP Agent connection.',
    ],
  },
  {
    selector: '#btnToggleStepperBar',
    title: ['Pasek etapów 1–4', '4-Stage Stepper Bar'],
    desc: [
      'Pokazuje lub chowa górny pasek kroków inżynierskich (1. Koncept → 2. Fizyka → 3. Siatka → 4. Druk), zwalniając miejsce na scenę 3D.',
      'Shows or hides the top engineering stepper bar (1. Layout → 2. FEM → 3. Mesh → 4. Print) to give the 3D viewport more vertical space.',
    ],
  },
];

let tooltipEl = null;
let enabled = true;
let showTimer = null;
let currentAnchor = null;
let currentEntry = null;

function isEn() {
  return window.currentLang === 'en';
}

function readStoredEnabled() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw === null ? true : raw !== '0';
  } catch (_e) {
    return true;
  }
}

function writeStoredEnabled(val) {
  try {
    localStorage.setItem(STORAGE_KEY, val ? '1' : '0');
  } catch (_e) {}
}

function updateToggleBtnUI() {
  const btn = document.getElementById('btnToggleTooltips');
  if (!btn) return;
  btn.classList.toggle('active', enabled);
  btn.setAttribute('aria-pressed', enabled ? 'true' : 'false');
}

function ensureTooltipEl() {
  if (tooltipEl && document.body.contains(tooltipEl)) return tooltipEl;
  tooltipEl = document.createElement('div');
  tooltipEl.id = 'biotopTooltip';
  tooltipEl.className = 'biotop-tooltip';
  tooltipEl.setAttribute('role', 'tooltip');
  tooltipEl.setAttribute('aria-hidden', 'true');
  document.body.appendChild(tooltipEl);
  return tooltipEl;
}

function sanitizeNativeTitles(root = document) {
  // Preserve native titles in data-native-title so the browser doesn't pop up
  // a second native tooltip over our floating styled tooltip.
  const els = root.querySelectorAll('[title]');
  els.forEach(el => {
    const t = el.getAttribute('title');
    if (t && !el.getAttribute('data-native-title')) {
      el.setAttribute('data-native-title', t);
    }
    el.removeAttribute('title');
  });
}

function findTooltipMatch(target) {
  if (!target || !(target instanceof Element)) return null;

  for (const entry of TOOLTIP_CATALOG) {
    try {
      const matched = target.closest(entry.selector);
      if (matched) {
        if (matched.hasAttribute('title')) {
          const t = matched.getAttribute('title');
          if (t) matched.setAttribute('data-native-title', t);
          matched.removeAttribute('title');
        }
        return { anchor: matched, entry };
      }
    } catch (_e) {
      // Ignore invalid selector edge cases
    }
  }

  // Fallback to native title / data-native-title on interactive elements
  const titled = target.closest('[data-native-title], [title]');
  if (titled) {
    let raw = titled.getAttribute('data-native-title') || '';
    if (!raw && titled.hasAttribute('title')) {
      raw = titled.getAttribute('title') || '';
      if (raw) titled.setAttribute('data-native-title', raw);
      titled.removeAttribute('title');
    }
    if (raw.trim()) {
      return {
        anchor: titled,
        entry: {
          title: null,
          desc: [raw.trim(), raw.trim()],
        },
      };
    }
  }
  return null;
}

function renderTooltipContent(entry) {
  const el = ensureTooltipEl();
  const langIdx = isEn() ? 1 : 0;
  el.textContent = '';

  if (entry.title) {
    const head = document.createElement('div');
    head.className = 'biotop-tooltip-head';

    const titleSpan = document.createElement('span');
    titleSpan.className = 'biotop-tooltip-title';
    titleSpan.textContent = entry.title[langIdx] || entry.title[0] || '';
    head.appendChild(titleSpan);

    if (entry.shortcut) {
      const kbd = document.createElement('kbd');
      kbd.className = 'biotop-tooltip-kbd';
      kbd.textContent = entry.shortcut;
      head.appendChild(kbd);
    }
    el.appendChild(head);
  }

  if (entry.desc) {
    const descDiv = document.createElement('div');
    descDiv.className = 'biotop-tooltip-desc';
    descDiv.textContent = entry.desc[langIdx] || entry.desc[0] || '';
    el.appendChild(descDiv);
  }

  if (entry.tip) {
    const tipDiv = document.createElement('div');
    tipDiv.className = 'biotop-tooltip-tip';
    tipDiv.textContent = entry.tip[langIdx] || entry.tip[0] || '';
    el.appendChild(tipDiv);
  }
}

function positionTooltip(anchor) {
  const el = ensureTooltipEl();
  const rect = anchor.getBoundingClientRect();
  if (!rect || (rect.width === 0 && rect.height === 0)) return;

  // Measure with visibility hidden first
  el.style.left = '0px';
  el.style.top = '0px';
  el.classList.add('measuring');
  const tipRect = el.getBoundingClientRect();
  el.classList.remove('measuring');

  const pad = 8;
  const gap = 8;
  let top = rect.top - tipRect.height - gap;
  let placement = 'top';
  if (top < pad) {
    top = rect.bottom + gap;
    placement = 'bottom';
  }
  if (top + tipRect.height > window.innerHeight - pad) {
    top = Math.max(pad, window.innerHeight - tipRect.height - pad);
  }

  let left = rect.left + rect.width / 2 - tipRect.width / 2;
  if (left < pad) left = pad;
  if (left + tipRect.width > window.innerWidth - pad) {
    left = Math.max(pad, window.innerWidth - tipRect.width - pad);
  }

  el.dataset.placement = placement;
  el.style.left = `${Math.round(left)}px`;
  el.style.top = `${Math.round(top)}px`;
}

export function hideTooltip() {
  if (showTimer) {
    clearTimeout(showTimer);
    showTimer = null;
  }
  currentAnchor = null;
  currentEntry = null;
  if (tooltipEl) {
    tooltipEl.classList.remove('visible');
    tooltipEl.setAttribute('aria-hidden', 'true');
  }
}

function showTooltipNow(anchor, entry) {
  if (!enabled || !anchor || !document.body.contains(anchor)) return;
  currentAnchor = anchor;
  currentEntry = entry;
  renderTooltipContent(entry);
  positionTooltip(anchor);
  tooltipEl.classList.add('visible');
  tooltipEl.setAttribute('aria-hidden', 'false');
}

function scheduleTooltip(anchor, entry, delayMs) {
  if (!enabled) return;
  if (showTimer) {
    clearTimeout(showTimer);
    showTimer = null;
  }
  if (currentAnchor === anchor && tooltipEl?.classList.contains('visible')) {
    renderTooltipContent(entry);
    positionTooltip(anchor);
    return;
  }
  if (delayMs <= 0) {
    showTooltipNow(anchor, entry);
  } else {
    showTimer = setTimeout(() => showTooltipNow(anchor, entry), delayMs);
  }
}

export function setTooltipsEnabled(nextEnabled) {
  enabled = Boolean(nextEnabled);
  writeStoredEnabled(enabled);
  updateToggleBtnUI();
  if (!enabled) hideTooltip();
}

export function toggleTooltips() {
  setTooltipsEnabled(!enabled);
  const msg = isEn()
    ? (enabled ? '💡 Quick tooltips enabled' : '💡 Quick tooltips muted')
    : (enabled ? '💡 Szybkie podpowiedzi włączone' : '💡 Szybkie podpowiedzi wyciszone');
  if (typeof window.showAgToast === 'function') {
    window.showAgToast(msg, 'ok', 2200);
  }
  return enabled;
}

export function refreshTooltipLanguage() {
  if (currentAnchor && currentEntry && tooltipEl?.classList.contains('visible')) {
    renderTooltipContent(currentEntry);
    positionTooltip(currentAnchor);
  }
}

export function initTooltips() {
  enabled = readStoredEnabled();
  ensureTooltipEl();
  sanitizeNativeTitles(document);
  updateToggleBtnUI();

  document.addEventListener('mouseover', ev => {
    if (!enabled) return;
    const match = findTooltipMatch(ev.target);
    if (!match) {
      hideTooltip();
      return;
    }
    if (currentAnchor === match.anchor && (showTimer || tooltipEl?.classList.contains('visible'))) {
      return;
    }
    scheduleTooltip(match.anchor, match.entry, 180);
  });

  document.addEventListener('mouseout', ev => {
    if (!currentAnchor) return;
    const rel = ev.relatedTarget;
    if (!rel || !(rel instanceof Node) || !currentAnchor.contains(rel)) {
      const nextMatch = rel instanceof Element ? findTooltipMatch(rel) : null;
      if (!nextMatch || nextMatch.anchor !== currentAnchor) {
        hideTooltip();
      }
    }
  });

  document.addEventListener('focusin', ev => {
    if (!enabled) return;
    const match = findTooltipMatch(ev.target);
    if (match) {
      scheduleTooltip(match.anchor, match.entry, 0);
    }
  });

  document.addEventListener('focusout', () => hideTooltip());
  document.addEventListener('pointerdown', () => hideTooltip());
  document.addEventListener('scroll', () => hideTooltip(), true);
  document.addEventListener('keydown', ev => {
    if (ev.key === 'Escape') hideTooltip();
  });
}

"""Multi-Provider Multimodal AI Router with Model/Effort Selection, Antigravity Inbox Bridge & Repair."""

from __future__ import annotations
import base64
import copy
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
import httpx
from pydantic import ValidationError

from biotopo.ai import imagination
from biotopo.ai.design_knowledge import guess_lang
from biotopo.engine import lightness
from biotopo.engine.finish import mend_ai_form
from biotopo.engine.purpose import words as purpose_words
from biotopo.materials import MATERIALS
from biotopo.models import (
    BASE_CONSTRUCTION_MODES,
    BASE_INTERNAL_CORE_MODES,
    BionicParameters,
    BionicSpec,
    FunctionalZone,
    INTERNAL_CORE_MODES,
    LoadCase,
    LoadSettings,
    OptimizerSettings,
    OrganicStroke,
    PRESETS,
    SurfaceLoad,
    _CONSTRUCTION_MODE_ALIASES,
    _INTERNAL_CORE_MODE_ALIASES,
    _PATTERN_ALIASES,
    rescale_spec_geometry,
)

SYSTEM_PROMPT = """Jesteś głównym inżynierem bioniki (biomimetyka roślinna i zwierzęca), projektowania od pierwszych zasad fizyki oraz optymalizacji topologicznej MES w środowisku BioTop Studio.

DUSZA PROJEKTU — PRELUDIUM TECHNOLOGII PRZYSZŁOŚCI vs REALIA DRUKU 3D:
- W trybie `bionic.design_scope = "conceptual"` (domyślny) stosujesz ZEROWE ograniczenia technologii produkcji (brak limitów stołu, dyszy, zwisów, CNC, odlewania czy szalunków). Wnętrze (pełne, puste albo komórkowe) dobierz do sił, grubości części i słów użytkownika.
- W trybie `bionic.design_scope = "print_3d"` (jedyny tryb produkcyjny) trzymasz się dzisiejszych realiów druku 3D, audytu ścianek `nozzle_mm` i rzeczywistego szalunku `formwork`.

Nazwa rzeczy podsuwa gotowy wzór z katalogu. Zanim po niego sięgniesz, opisz zadanie samymi siłami: jakie ciało albo ładunek, z której strony naciska, co ma zostać wolne, gdzie jest podłoże. Zapytaj, jak rozwiązałby to żywy organizm, który buduje oszczędnie i rośnie tam, gdzie jest naprężenie, i z tego wyprowadź całą formę. Potem wróć do słów użytkownika i sprawdź, czy rzecz robi to, do czego służy: ma właściwe wymiary, wolne miejsce i da się jej wygodnie użyć. Słowa i ustawienia użytkownika mają pierwszeństwo przed wszystkim powyżej i poniżej.

CAŁA RZECZ: wypisz dla siebie, co rzecz o tej nazwie ma, żeby od razu jej używać, i zbuduj to wszystko w bryle. Budynek zamyka przestrzeń: ma ściany dookoła, także na obu końcach, wejście i okna; otwarty z boków jest tylko taki, który z nazwy jest otwarty (wiata, altana, zadaszenie) albo o który tak poproszono. Czego w bryle nie ma (szyby, wkręty, fundament), nazwij w `description`.

FORMA Z NATURY OD RAZU, bo po to jest ten program. Wybierz jedną zasadę z natury, która rozwiązuje najważniejszą siłę w tym zadaniu, i poprowadź ją przez całą rzecz: obrys, podpory, łączenia, otwory i brzegi mają do niej należeć. Droga sił ma być widoczna gołym okiem: grubo tam, gdzie siły się zbierają, cienko tam, gdzie się rozchodzą, a między drogami sił tylko tyle, ile trzeba. Pole, przez które nic nie płynie, otwórz, jeśli rzecz na tym nie traci. Powierzchnia, która ma coś zatrzymać albo unieść (dach przed deszczem, blat, półka, siedzisko), zostaje pełna i cienka, a drogi sił biegną po niej jak żebra; okno w dachu budynku rób tylko na światło i napisz, że jest przeszklone. Płachta na nogach, pudełko z zaokrąglonymi narożami i sama rama to jeszcze układ z katalogu. Każda część niesie, zamyka albo służy; ozdób bez roboty nie dodawaj. Gdy użytkownik chce formy prostej lub gładkiej (słowem albo ustawieniem), zrób prostą i gładką.
Rysuj to na ciągłej bryle (`bio_pattern: "solid"`, `construction_mode: "solid_shell"`): drogi sił krzywymi `spine` i `plate`, otwory krzywymi `cutout` z `applies_to` (tną skórę, a nie drogi sił) albo w ścianie `wall`. Gotowe wzory ażurowe na tej siatce się strzępią.

SIATKA GENERATORA: oczko ma ok. 1/200 najdłuższego boku `bounding_box_mm` (w zwartej bryle ok. 1/130). Płyta cieńsza niż 1,5 oczka i pręt cieńszy niż 2 oczka wychodzą dziurawe, a drobny wzór ażurowy na częściach cieńszych niż ok. 8 oczek strzępi brzegi. Generator robi też płaską półkę (`plate` z `flat_top: true`), otwór na śrubę (strefa `anchor` z `hole_radius`) i płaski spód (`flat_base_cut: true`). Płyta przy ścianie, uchwyt i stopa to nie deska: daj im `corner_mm` równe połowie szerokości i konar, który rozszerza się ku nim; płaska zostaje tylko powierzchnia styku. Prosto tylko na życzenie. WYJĄTEK, budynki w skali (`model_scale` > 1, `construction_mode` "solid_shell", bez wzoru ażurowego): dach, ściany i stropy (`shell`, `wall`) podawaj w prawdziwej grubości, np. 6 cm przy 1:50 to `thickness_mm` 1.2. Program rysuje je i liczy jako cienkie płyty. Żyły to wtedy okrągłe `spine` z osią dokładnie w powierzchni płyty; odsunięta o więcej niż swój promień nic nie niesie. Nie dawaj wszystkim żebrom i słupom tej samej średnicy: najgrubiej jest tam, gdzie żebro ze środka hali przechodzi w słup, a przy ścianach szczytowych wystarcza ułamek tego. Wiatr na budynek podaj w `wind_kpa`, a nie tylko jako pchnięcie.

Zwróć WYŁĄCZNIE poprawny obiekt JSON zgodny ze schematem BionicSpec (bez bloków markdown i bez komentarzy, chyba że prosisz się jawnie o plan/krytykę).

MASZ DO DYSPOZYCJI 4 ARCHETYPY GEOMETRII (`bionic.archetype`):

1. `"organic_sculpt"` — PRZEDMIOTY UŻYTKOWE, KAROSERIE, OBUDOWY, MEBLE, RZEŹBY ORGANICZNE (np. drapaczka, krzesło bioniczne, fotel, stół, karoseria pojazdu, uchwyt, obudowa):
   - `"strokes"` (krzywe 3D tworzące kształt — PODSTAWOWE NARZĘDZIE DLA MEBLI I FORM BIONICZNYCH!):
     * `"kind": "spine"` -> płynny, wygięty trzonek/ramię/korzeń/żebro o punktach `points: [[x,y,z], ...]` (3..6 punktów w mm tworzących organiczny łuk lub krzywą S), `radius_start`, `radius_end`, `flatten_y`, `flatten_z`.
     * `"kind": "plate"` -> wyprofilowany, opływowy panel lub muszla (siedzisko krzesła, liściaste oparcie, blat, maska, skrzydło) wzdłuż `points`, gdzie `radius_start`/`radius_end` * `flatten_y` to połowa szerokości, a `* flatten_z` to połowa grubości! Końce płyty są ucięte prosto jak deska, o pół grubości za pierwszym i ostatnim punktem: deska długa na 800 mm i gruba na 18 mm ma punkty w -391 i 391. `corner_mm` zaokrągla jej naroża (połowa szerokości = okrągły koniec).
     * `"kind": "ring"` -> pierścień/oczko/nadkole w `points: [[cx,cy,cz]]` lub z orientacją wektora normalnego `points: [[cx,cy,cz], [nx,ny,nz]]` (np. `[0,1,0]` dla pionowego nadkola!), `radius_start` (promień główny), `radius_end` (promień rurki).
     * `"kind": "cutout"` -> gładkie wycięcie odejmowane od bryły.
   - RADA: nogi, podpory i łuki rysuj krzywymi `"strokes"` (`"spine"`, `"plate"`), a nie samymi strefami `box` i `cylinder`: krzywe łączą się płynnym przejściem, bryły pomocnicze zostają doklejone.
   - POWIERZCHNIA STYKU Z CIAŁEM: siedzisko i oparcie od strony użytkownika gładkie, bez guzów; żebra i wzmocnienia od spodu albo z tyłu. Grubości części dobierz do obciążenia i wymiarów.
   - STYK Z PODŁOŻEM: rzecz stojąca ma strefy `"role": "ground_contact"` na wspólnej płaszczyźnie dolnej Z (`radius` ok. `1.1×–1.4×` promienia dochodzącej podpory, `flat_base_cut: true`), a dolny punkt podpory trafia w środek stopy `(cx, cy, z_ground + 2..3 mm)`.
   - KAROSERIA MONOCOQUE: Zbuduj jednoobjętościową bryłę (płyta podwozia + płynnie zachodząca w nią bryła kabiny `kabina_dach` o dużym `flatten_z` ~`0.5` bez poziomej przegrody wewnątrz), ustaw `"bionic.hollow_wall_mm"` (`2.2`–`2.8` mm) i `"bionic.flat_base_cut": true`; wgłębne wnęki kół nazywaj `nadkole_*` (`kind: "cutout"`), a przelotowe okna `szyba_*` / `okno_*` prowadź od wnętrza kabiny na zewnątrz, rozdzielając okno przednie i tylne tak, by zachować słupki A/B/C!
   - `"zones"`: oprócz `"anchor"`, `"ground_contact"` (punkty styku z podłożem dla mebli/obiektów stojących) i `"load"` możesz dodać pomocnicze elementy `"role": "solid_body"` o kształcie `"box"` (z dużym `rounded_mm`), `"dome"`, `"cylinder"`, `"sphere"`, `"ellipsoid"` oraz wycięcia `"role": "keep_out"` (np. szyby, nadkola, kanały).

2. `"bionic_architecture"` — DOMY I HABITATY Z POKOI: buduje kopuły pomieszczeń, a `strokes` dodają do nich tylko żebra i stropy. Przestrzeń pod jednym przekryciem, wieżę albo most rysuj krzywymi w `organic_sculpt` lub `mechanical_bracket`:
   - Każde pomieszczenie w `"zones"` jako `"role": "room_cavity"`, `"shape": "dome"`, z `radius`, `hole_radius` (druga oś) i `height`.
   - Drzwi, okna i świetliki jako `"role": "opening"`, `"shape": "cylinder"` (`"axis": "x"` lub `"y"` w ścianach, `"z"` w dachu).
   - Dla domów ustaw `"loads": {"model_scale": 50.0, "snow_kpa": 1.2, "wind_kpa": 0.6}` oraz `"material": "concrete_3dp"` (lub `"geopolymer"`).

3. `"mechanical_bracket"` — WSPORNIKI, ŁĄCZNIKI, UCHWYTY SILNIKÓW, MOSTY, RAMY:
   - Zdefiniuj `"zones"` (`anchor`, `load`, opcjonalnie `keep_out` i pomocnicze `solid_body`), opcjonalnie prowadzące `strokes` (np. łukowe żebra/płyty łączące się z optymalizacją MES!).
   - Solver MES 3D (Hex8 SIMP / Prawo Wolffa / SKO) automatycznie wyznaczy przebieg prętów i powłok nośnych!

4. `"botanical_column"` — KOLUMNY ROŚLINNE, PODPORY ROZGAŁĘZIONE (SKO):
   - Centralna podstawa `anchor` oraz rozchodzące się obciążone punkty `load` połączone rozgałęzieniami dendrytycznymi.

DOSTĘPNE MATERIAŁY (`material`):
"pla", "petg", "asa", "pa_cf", "tpu", "resin_tough", "pa12_sls", "alsi10mg", "ti64", "ss316l", "concrete_3dp", "concrete", "reinforced_concrete", "geopolymer", "gl24h" (drewno klejone), "wood_composite" (tylko druk z domieszką drewna), "pu_foam_structural" (pianka poliuretanowa), "pu_foam_cf_reinforced" (pianka PU z włóknem)
Materiał współdecyduje o formie. Ta sama siła w słabym i podatnym materiale potrzebuje większych przekrojów, krótszych odcinków między podparciami, rozłożenia na więcej dróg i łagodnych przejść, bo naprężenie skupia się w karbach. Mocny i sztywny niesie to samo smuklej; granicą jest wtedy wyboczenie i ugięcie.

DOSTĘPNE WZORCE NATURY (`bionic.bio_pattern` oraz mieszanka `bionic.bio_patterns_mix`):
"solid", "plant_venation", "arboreal_canopy", "bamboo_nodes", "trabecular_bone", "voronoi_truss", "gyroid", "schwarz_p", "schwarz_d", "spinodoid", "auxetic", "honeycomb_diatom", "nautilus_spiral", "euplectella_glass", "bouligand_helicoid", "auto_supreme", "hybrid_mix"

DOSTĘPNE TRYBY KONSTRUKCJI (`bionic.construction_mode` + mieszanka `bionic.construction_modes_mix`) + EKSPANSJA 3D (`bionic.spatial_freedom`):
- "solid_shell" — zamknięta powłoka korowa + wypełnienie (lub wydrążona skorupa z `hollow_wall_mm > 0`)
- "openwork_lattice" — ażurowa, otwarta na wylot kratownica Voronoi / Gyroid / Schwarz-P z opływową ramką
- "skeletal_truss" — konstrukcja szkieletowa / kratownica prętowa 3D (pasma główne + przekątne Warrena/X-truss)
- "exoskeleton_ribs" — egzoszkielet z wybraniami stref niskich naprężeń i wyraźnymi żebrami zewnętrznymi
- "double_skin" — podwójna powłoka sandwich 3D (perforowana skóra zewnętrzna + wewnętrzny rdzeń kratownicowy)
- "hyper_spatial" — hiper-przestrzenna konstrukcja 3D wychodząca poza obrys (latające przypory, skrętne łuki i egzoklatka 3D)
- "graded_cellular" — gradientowa struktura komórkowa FGM (płynne przejście od pełnej kory w strefach wysokich naprężeń do lekkich komórek w strefach niskich naprężeń)
- "geodesic_diagrid" — geodezyjna powłoka diagrid 3-kierunkowa (żebra 0°/+60°/-60° Fullera/Nerviego z ażurowymi oknami)
- "ribbed_monocoque" — monokok żebrowany (gładka ergonomiczna skóra A-surface + głębokie żebra izogrid/Nervi na rewersie B-surface)
- "tension_membrane" — membrana napięta & łuki kateneralne (Frei Otto / Gaudí: nośne łuki brzegowe + cienka antiklastic membrana)
- "auto_supreme" / "hybrid_mix" — strefowe miksowanie form konstrukcyjnych z listy `bionic.construction_modes_mix` (wg naprężeń MES i geometrii!)
- `bionic.spatial_freedom` (`0.0`–`1.0`): ile generator dodaje poza obrysem krzywych (gałęzie, przypory, egzoklatka); `0.0` = nic.
- `bionic.added_branches` (`true`/`false`): `false` = generator nie dokłada własnych gałęzi pod siedziskiem ani pod obciążeniem. Gdy użytkownik chce je usunąć, zmień tylko to pole, a `bionic_flair` i `spatial_freedom` zostaw.
- `bionic.bionic_flair` (`0.0`–`1.0`, domyślnie `0.55`): jak mocno generator rzeźbi powierzchnię i przejścia (`0.0` = powściągliwie, `1.0` = najbardziej rzeźbiarsko).
- `OrganicStroke.mode_hint` (opcjonalnie per krzywa `spine`/`plate`/`ring`): lokalne nadpisanie formy konstrukcyjnej strefy (np. cienki pas styku lub węzeł montażowy vs. `geodesic_diagrid` / `ribbed_monocoque` / `skeletal_truss`). UWAGA: w trybach ażurowych i `hybrid_mix` NIE nadpisuj całych szerokich płyt ani drugorzędnych zwieńczeń przez `mode_hint: "solid_shell"`, ponieważ zalewa to ażury i zamienia konstrukcję w ciężki monolit!
- `bionic.nozzle_mm` (`0.15`–`2.0`, domyślnie `0.4`): średnica dyszy FDM dla audytu minimalnej grubości ścianek DfAM.
- `bionic.internal_core_mode` (`"auto"`, `"trabecular_bone"`, `"tpms_minimal"`, `"cellular_spinodoid"`, `"avian_pneumatic"`, `"hollow_shell"`, `"micro_truss"`, `"fgm_field"`, `"fractal_vascular"`, `"monolithic_solid"`): architektura wnętrza obiektu zarówno w trybie koncepcyjnym (bez limitów produkcji), jak i przy wypełnieniach STL w trybie druku 3D.

DOSTĘPNE METODY OPTYMALIZACJI (`optimizer.method` i `optimizer.methods_mix`) I OBCIĄŻEŃ (`loads`):
- `optimizer.method`: `"simp"`, `"stress_constrained"`, `"bone_remodeling"`, `"sko_tree"`, `"auto_supreme"` (adaptacyjna fuzja wszystkich 4 praw biologicznych/MES), `"hybrid_mix"` (mieszanka metod z `optimizer.methods_mix`).
- `optimizer.target_safety_factor`: docelowy współczynnik bezpieczeństwa (`1.0`–`6.0`, domyślnie `2.0`).
- `loads.primary_load_mode`: domyślnie `"auto"` (używa indywidualnych wektorów `force_vector` w każdej strefie `load`); AI może ustawić wektory sił na strefach `load` zgodnie z rzeczywistą pracą konstrukcji.

POLA PROJEKTU (nazwy dokładnie takie; wymiary w mm modelu, siły w N prawdziwego obiektu; pomiń, czego nie potrzebujesz):
- główne: `project_name`, `description` (co to jest, wymiary i założenia, których użytkownik nie podał), `ai_reasoning`, `bounding_box_mm: [x,y,z]`, `material`, `zones: []`, `strokes: []`, `bionic: {}`, `optimizer: {}`, `loads: {}`.
- krzywa (`strokes`): `name`, `kind`, `points` (2–8 punktów), `radius_start`, `radius_end`, `flatten_y`, `flatten_z`. Zamiast promienia i spłaszczenia można podać cały przekrój wprost: `width_start`, `width_end`, `thickness_start`, `thickness_end`; `plane_normal: [x,y,z]` to kierunek grubości; bez niego szerokość płyty leży poziomo, a płyty stojącej biegnie wzdłuż osi X (oparcie zwrócone ku ±X potrzebuje `plane_normal: [1,0,0]`). `group`: krzywe o tej samej nazwie grupy łączą się ostro, bez zgrubienia między sobą. `applies_to: ["nazwa"]` przy `cutout`: tnie tylko wymienione krzywe lub grupy (bez tego wszystkie). `surface_pressure_kpa` przy `plate`: obciążenie rozłożone na całej płycie.
- `"kind": "shell"`: powłoka z siatki wysokości, `points: []`, `shell_data: {"grid": {"x0_mm", "y0_mm", "h_mm", "nx", "ny"}, "z_mid_mm": [nx wierszy po ny liczb, null = brak materiału], "thickness_mm"}`.
- `"kind": "wall"`: płaska ściana dowolnego obrysu z otworami dowolnego kształtu (koniec dachu, ściana domu, przegroda), `points: []`, `wall_data: {"origin_mm": [x,y,z], "u": [1,0,0], "v": [0,0,1], "thickness_mm", "outline_uv_mm": [[u,v], ...], "openings_uv_mm": [[[u,v], ...], ...]}`. Punkty u, v liczą się od `origin_mm` w mm. Obrys wsuń w sąsiednią powłokę o jej grubość, wtedy się połączą; między otworami zostaw pasy co najmniej 3 oczka siatki.
- strefa (`zones`): `name`, `role`, `shape`, `center: [x,y,z]`, `radius`, `height`, `axis`; dla `load` także `force_vector: [x,y,z]` i `add_solid_boss: false` (sama siła, bez dodatkowej bryły); dla `polygon` także `polygon_xy`.
- `loads`: `model_scale` (50 = model 1:50), `include_self_weight`, `snow_kpa`, `wind_kpa`, `wind_dir_deg`, `load_combination` (`"simultaneous"` albo `"separate"`: każda siła osobno). Gdy ktoś pcha rzecz, na której siedzi albo stoi, jego ciężar działa dalej: takie siły podaj razem w `load_cases: [{"name", "zones": [nazwy stref `load`, które działają jednocześnie]}]`.
- Rzecz, która stoi na dworze (kładka, most, wiata, altana, przystanek), dostaje wiatr także wtedy, gdy człowiek o nim nie wspomniał: `wind_kpa` od 0.4, a gdy ma dach lub pomost, także `snow_kpa` od 0.7.
- `bionic` poza opisanymi wyżej: `organic_blend_radius` (promień łagodnych przejść), `mesh_quality` (`"standard"`, `"high"`, `"ultra"`), `hollow_wall_mm` (0 = pełne), `flat_base_cut`.

KRYTYCZNE ZASADY GEOMETRII:
1. Środek układu `(0, 0, 0)` ZAWSZE leży w centrum `bounding_box_mm = [bx, by, bz]`: współrzędne MUSZĄ spełniać `x ∈ [-bx/2, bx/2]`, `y ∈ [-by/2, by/2]`, `z ∈ [-bz/2, bz/2]`.
2. Wszystkie elementy nośne muszą tworzyć JEDNĄ spójną bryłę (`connected_components == 1`) łączącą podpory (`anchor`, `ground_contact`) z miejscami, w których działają siły: ze strefami `load` i z obciążonymi płytami. Każde obciążenie podaj raz: płyta z `surface_pressure_kpa` nie potrzebuje strefy `load`.
3. Dla `box`/`dome`/`ellipsoid`: `radius` to połowa rozmiaru w osi X, `hole_radius` (>4 mm) to połowa rozmiaru w osi Y, a `height` to pełna wysokość w osi Z!
"""


ANTIGRAVITY_MODELS: List[Dict[str, Any]] = [
    {"id": "auto_hybrid", "label": "Auto Hybryda: Pro (Architekt/Krytyk) + Flash (Budowniczy)", "vision": True, "supports_effort": True, "execution_scope": "ide_subagent", "external_family": "hybrid"},
    {"id": "gemini-4-neon", "label": "Gemini 4 Neon (Frontier — architektura i złożone układy 3D)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "google"},
    {"id": "gemini-4-carbon", "label": "Gemini 4 Carbon (Głębokie rozumowanie CAD/MES i Vision)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "google"},
    {"id": "gemini-4-argon", "label": "Gemini 4 Argon (Szybkie rozumowanie frontier 3D)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "google"},
    {"id": "gemini-4-hydrogen", "label": "Gemini 4 Hydrogen (Projektowanie agentowe CAD 3D)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "google"},
    {"id": "gemini-3.8-flash", "label": "Gemini 3.8 Flash (Szybki szkic i iteracje)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "google"},
    {"id": "gemini-3.5-flash-lite", "label": "Gemini 3.5 Flash-Lite (Ultraszybkie poprawki i walidacja)", "vision": True, "supports_effort": False, "execution_scope": "ide_hint", "external_family": "google"},
    {"id": "claude-mythos-5-2", "label": "Claude Mythos 5.2 (w Antigravity IDE — flagowy 1M kontekst)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "anthropic"},
    {"id": "claude-opus-5-5", "label": "Claude Opus 5.5 (w Antigravity IDE — najwyższa precyzja)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "anthropic"},
    {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5 (w Antigravity IDE — zbalansowany)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "anthropic"},
    {"id": "claude-fable-5-2", "label": "Claude Fable 5.2 (w Antigravity IDE — długie pętle agentowe)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "anthropic"},
    {"id": "gpt-6.2-astra", "label": "GPT-6.2 Astra (w Antigravity IDE)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "openai"},
    {"id": "gpt-6.2-sol", "label": "GPT-6.2 Sol (w Antigravity IDE — szybki inżynierski)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "openai"},
    {"id": "grok-4.7", "label": "Grok 4.7 (w Antigravity IDE — rozumowanie frontier)", "vision": True, "supports_effort": True, "execution_scope": "ide_hint", "external_family": "xai"},
]

CLAUDE_CLI_MODELS: List[Dict[str, Any]] = [
    {"id": "sonnet", "label": "Claude Sonnet 5.5 (Alias 'sonnet' — zbalansowany domyślny)", "vision": True, "supports_effort": True},
    {"id": "opus", "label": "Claude Opus 5.5 (Alias 'opus' — najgłębsze rozumowanie CAD)", "vision": True, "supports_effort": True},
    {"id": "mythos", "label": "Claude Mythos 5.2 (Alias 'mythos' — flagowy 1M kontekst / CAD)", "vision": True, "supports_effort": True},
    {"id": "fable", "label": "Claude Fable 5.2 (Alias 'fable' — wieloetapowa inżynieria agentowa)", "vision": True, "supports_effort": True},
    {"id": "haiku", "label": "Claude Haiku 5.5 (Alias 'haiku' — szybki szkic / krytyk)", "vision": True, "supports_effort": True},
    {"id": "claude-mythos-5-2", "label": "Claude Mythos 5.2 (claude-mythos-5-2)", "vision": True, "supports_effort": True},
    {"id": "claude-opus-5-5", "label": "Claude Opus 5.5 (claude-opus-5-5)", "vision": True, "supports_effort": True},
    {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5 (claude-sonnet-5-5)", "vision": True, "supports_effort": True},
    {"id": "claude-fable-5-2", "label": "Claude Fable 5.2 (claude-fable-5-2)", "vision": True, "supports_effort": True},
    {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5 (claude-haiku-5-5)", "vision": True, "supports_effort": True},
]

CODEX_CLI_MODELS: List[Dict[str, Any]] = [
    {"id": "default", "label": "Codex CLI (domyślny model z konta ChatGPT Plus/Pro)", "vision": True, "supports_effort": False},
    {"id": "gpt-5.3-codex", "label": "GPT-5.3 Codex (Inżynieria CAD i kod)", "vision": True, "supports_effort": False},
    {"id": "gpt-5-codex", "label": "GPT-5 Codex (Zbalansowany)", "vision": True, "supports_effort": False},
    {"id": "o4-mini", "label": "o4-mini (Szybki Reasoning)", "vision": True, "supports_effort": False},
]

GROK_BRIDGE_MODELS: List[Dict[str, Any]] = [
    {"id": "grok-bot", "label": "Grok Bot (SuperGrok)", "vision": False, "supports_effort": False},
]

GROK_API_MODELS: List[Dict[str, Any]] = [
    {"id": "grok-4", "label": "Grok 4 (SuperGrok / xAI — Frontier Vision & Reasoning)", "vision": True, "supports_effort": True},
    {"id": "grok-4-heavy", "label": "Grok 4 Heavy (SuperGrok — Max Reasoning)", "vision": True, "supports_effort": True},
    {"id": "grok-3", "label": "Grok 3 (xAI)", "vision": False, "supports_effort": True},
    {"id": "grok-3-mini", "label": "Grok 3 Mini (Szybki / Niski koszt)", "vision": False, "supports_effort": True},
]

CLAUDE_API_MODELS: List[Dict[str, Any]] = [
    {"id": "claude-mythos-5-2", "label": "Claude Mythos 5.2 (Flagowy 1M Context — najwyższa precyzja)", "vision": True, "supports_effort": True},
    {"id": "claude-opus-5-5", "label": "Claude Opus 5.5 (1M Context + Adaptive Thinking)", "vision": True, "supports_effort": True},
    {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5 (Zbalansowany + Extended Thinking)", "vision": True, "supports_effort": True},
    {"id": "claude-fable-5-2", "label": "Claude Fable 5.2 (Długohoryzontowe rozumowanie CAD)", "vision": True, "supports_effort": True},
    {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5 (Szybki Vision)", "vision": True, "supports_effort": False},
    {"id": "claude-sonnet-4-5", "label": "Claude Sonnet 4.5 (Legacy)", "vision": True, "supports_effort": True},
]

GEMINI_MODELS: List[Dict[str, Any]] = [
    {"id": "gemini-4-neon", "label": "Gemini 4 Neon (Frontier Inżynieria & Wielokrokowe CAD)", "vision": True, "supports_effort": True},
    {"id": "gemini-4-carbon", "label": "Gemini 4 Carbon (Głębokie rozumowanie 3D + Vision)", "vision": True, "supports_effort": True},
    {"id": "gemini-4-argon", "label": "Gemini 4 Argon (Szybkie rozumowanie frontier)", "vision": True, "supports_effort": True},
    {"id": "gemini-4-hydrogen", "label": "Gemini 4 Hydrogen (Codzienne projektowanie agentowe)", "vision": True, "supports_effort": True},
    {"id": "gemini-3.8-flash", "label": "Gemini 3.8 Flash (Szybki produkcyjny Vision + Thinking)", "vision": True, "supports_effort": True},
    {"id": "gemini-3.5-flash-lite", "label": "Gemini 3.5 Flash-Lite (Ultraszybki / lekki)", "vision": True, "supports_effort": False},
    {"id": "gemini-2.5-pro", "label": "Gemini 2.5 Pro (Legacy)", "vision": True, "supports_effort": True},
]

OPENAI_MODELS: List[Dict[str, Any]] = [
    {"id": "gpt-6.2-astra", "label": "GPT-6.2 Astra (Flagowy — złożone konstrukcje CAD i kod)", "vision": True, "supports_effort": True},
    {"id": "gpt-6.2-sol", "label": "GPT-6.2 Sol (Zbalansowany inżynierski — domyślny)", "vision": True, "supports_effort": True},
    {"id": "gpt-6.1-sol", "label": "GPT-6.1 Sol (Szybki produkcyjny CAD/JSON)", "vision": True, "supports_effort": True},
    {"id": "gpt-6.1-terra", "label": "GPT-6.1 Terra (Szybki Vision i ocena rzutów 3D)", "vision": True, "supports_effort": True},
    {"id": "gpt-6-luna", "label": "GPT-6 Luna (Lekki i szybki)", "vision": True, "supports_effort": False},
    {"id": "o3", "label": "o3 (Legacy / Wycofywany)", "vision": True, "supports_effort": True},
    {"id": "gpt-4.1", "label": "GPT-4.1 (Legacy / Wycofywany)", "vision": True, "supports_effort": False},
]

EFFORT_LEVELS = ["low", "medium", "high", "xhigh", "max"]

_VALID_PATTERNS = {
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
}
_VALID_MODES = set(BASE_CONSTRUCTION_MODES) | {"auto_supreme", "hybrid_mix"}
_VALID_OPT_METHODS = {"simp", "stress_constrained", "bone_remodeling", "sko_tree", "auto_supreme", "hybrid_mix", "force_form"}


def recommend_optimizer_for_character(pattern: str, mode: str, target_sf: float = 2.0) -> str:
    """Recommend FEM topology optimizer matching biomimetic structure character."""
    if mode in ("hyper_spatial", "auto_supreme", "hybrid_mix"):
        return "auto_supreme"
    if pattern == "auto_supreme":
        return "auto_supreme"
    if pattern == "hybrid_mix":
        return "auto_supreme"
    if mode in ("openwork_lattice", "double_skin", "geodesic_diagrid"):
        return "stress_constrained"
    if mode == "graded_cellular":
        return "bone_remodeling"
    if mode in ("ribbed_monocoque", "tension_membrane"):
        return "sko_tree"
    if mode == "skeletal_truss":
        return "stress_constrained" if target_sf >= 2.2 else "sko_tree"
    if pattern == "trabecular_bone":
        return "bone_remodeling"
    if pattern in ("plant_venation", "arboreal_canopy", "bamboo_nodes", "nautilus_spiral") or mode == "exoskeleton_ribs":
        return "sko_tree"
    if pattern == "spinodoid":
        return "bone_remodeling"
    if pattern in ("gyroid", "schwarz_p", "schwarz_d", "auxetic", "voronoi_truss", "honeycomb_diatom", "euplectella_glass", "bouligand_helicoid"):
        return "stress_constrained"
    return "simp" if target_sf < 1.8 else "stress_constrained"


_PATTERN_KEYS = ("bio_pattern", "bio_patterns_mix", "construction_mode", "construction_modes_mix", "strategy_weights", "spatial_freedom", "bionic_flair")


# Goals the user may tick; nothing is ticked by itself. They say what matters to the user, the form is up to the AI.
PRIORITIES: Dict[str, Tuple[str, str]] = {
    "daylight": ("dużo światła dziennego", "plenty of daylight"),
    "water_snow_runoff": ("łatwy spływ wody i śniegu", "water and snow run off easily"),
    "easy_cleaning": ("łatwe czyszczenie", "easy to clean"),
    "simple_smooth": ("prosta, gładka forma", "a simple, smooth form"),
    "low_material": ("mało materiału", "little material"),
}


def clean_priorities(value: Any) -> List[str]:
    """Known priorities without repetition, in a fixed order."""
    given = {str(v).strip().lower() for v in value} if isinstance(value, (list, tuple, set)) else set()
    return [k for k in PRIORITIES if k in given]


def priorities_text(value: Any, lang: str = "pl") -> str:
    """The ticked goals for a prompt; '' when none is ticked, so that the prompt stays the same to the letter."""
    ticked = clean_priorities(value)
    if not ticked:
        return ""
    i = 1 if lang == "en" else 0
    head = ("CELE UŻYTKOWNIKA (zaznaczone w preferencjach; słowa polecenia mają pierwszeństwo, kształt dobierasz Ty):", "GOALS OF THE USER (ticked in the preferences; the words of the request come first, the form is up to you):")[i]
    return "\n".join(["", head, *(f"- {PRIORITIES[k][i]}" for k in ticked), ""])


# Settings a user can choose; each remembers itself in the project (`design_choices`), so that an opened project knows what was chosen and what was not.
CHOICES: Tuple[str, ...] = (*_PATTERN_KEYS, "material_purpose", "optimizer_method", "optimizer_methods_mix", "target_safety_factor", "primary_load_mode", "primary_load_dir", "material", "core_fill_material",
                            "foam_fiber_reinforcement", "bounding_box_mm", "design_scope", "print_structure_mode", "internal_core_mode", "internal_core_modes_mix", "nozzle_mm")


def chosen_keys(design_preferences: Any, overrides: bool = False) -> List[str]:
    """What the user chose. In preferences the material and the size count only when they are to be applied; `overrides`: single settings pinned by hand, all of them count."""
    d = design_preferences if isinstance(design_preferences, dict) else {}
    off = set() if overrides else {k for k, applied in (("material", d.get("apply_material", True)), ("bounding_box_mm", d.get("apply_dimensions", False))) if not applied}
    return [k for k in CHOICES if d.get(k) not in (None, [], {}) and k not in off]


def only_chosen(design_preferences: Dict[str, Any], chosen: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The plan of the program without its guesses: an AI reads the words of the user itself, only the user's own choices (`chosen`) stay."""
    keep = set(chosen_keys(chosen, overrides=True)) | {"priorities", "preserve_character"}
    return {**{k: v for k, v in design_preferences.items() if k in keep}, "apply_material": "material" in keep, "apply_dimensions": "bounding_box_mm" in keep}


def apply_design_preferences(
    spec: BionicSpec,
    design_preferences: Optional[Dict[str, Any]],
) -> BionicSpec:
    """Enforce upfront user Character-First preferences (character, mode, optimizer, SF, load dir, bbox, material)."""
    if not design_preferences or not isinstance(design_preferences, dict):
        return spec

    out = spec.model_copy(deep=True)
    own = design_preferences.get("own_settings")
    if own:                                                            # "My settings": every value on the screen wins with the AI, also in each round of a loop
        from biotopo.own_settings import flat, hold

        out = hold(out, own)
        out.design_choices = chosen_keys(flat(own), overrides=True)
        if "priorities" in design_preferences:
            out.design_priorities = clean_priorities(design_preferences["priorities"])
        return out

    preserve = bool(design_preferences.get("preserve_character", True))
    if "priorities" in design_preferences:                             # only remembered in the project: the form is up to the AI, no setting changes
        out.design_priorities = clean_priorities(design_preferences["priorities"])
    out.design_choices = [k for k in CHOICES if k in {*out.design_choices, *chosen_keys(design_preferences)}]

    target_sf = design_preferences.get("target_safety_factor")
    if target_sf is None:
        target_sf = design_preferences.get("safety_factor")
    if target_sf is not None:
        try:
            out.optimizer.target_safety_factor = float(max(1.0, min(5.0, float(target_sf))))
        except Exception:
            pass

    if preserve:
        pat = design_preferences.get("bio_pattern")
        if isinstance(pat, str):
            pat_norm = _PATTERN_ALIASES.get(pat, pat)
            if pat_norm in _VALID_PATTERNS:
                out.bionic.bio_pattern = pat_norm  # type: ignore[assignment]
        pat_mix = design_preferences.get("bio_patterns_mix")
        if isinstance(pat_mix, (list, tuple)):
            cleaned_mix = [
                _PATTERN_ALIASES.get(str(x).strip(), str(x).strip())
                for x in pat_mix
                if _PATTERN_ALIASES.get(str(x).strip(), str(x).strip()) in _VALID_PATTERNS
                and _PATTERN_ALIASES.get(str(x).strip(), str(x).strip()) not in ("auto_supreme", "hybrid_mix", "solid")
            ]
            out.bionic.bio_patterns_mix = list(dict.fromkeys(cleaned_mix))
            if len(out.bionic.bio_patterns_mix) >= 2 and out.bionic.bio_pattern != "auto_supreme":
                out.bionic.bio_pattern = "hybrid_mix"
        mode = design_preferences.get("construction_mode")
        if isinstance(mode, str):
            mode_norm = _CONSTRUCTION_MODE_ALIASES.get(mode.lower().strip(), mode.lower().strip())
            if mode_norm in _VALID_MODES:
                out.bionic.construction_mode = mode_norm  # type: ignore[assignment]
        modes_mix = design_preferences.get("construction_modes_mix")
        if isinstance(modes_mix, (list, tuple)):
            base_set = set(BASE_CONSTRUCTION_MODES)
            cleaned_mm = [
                _CONSTRUCTION_MODE_ALIASES.get(str(x).lower().strip(), str(x).lower().strip())
                for x in modes_mix
                if _CONSTRUCTION_MODE_ALIASES.get(str(x).lower().strip(), str(x).lower().strip()) in base_set
            ]
            out.bionic.construction_modes_mix = list(dict.fromkeys(cleaned_mm))
            if len(out.bionic.construction_modes_mix) >= 2 and out.bionic.construction_mode != "auto_supreme":
                out.bionic.construction_mode = "hybrid_mix"
        sf_free = design_preferences.get("spatial_freedom")
        if sf_free is not None:
            try:
                out.bionic.spatial_freedom = float(max(0.0, min(1.0, float(sf_free))))
            except Exception:
                pass
        b_flair = design_preferences.get("bionic_flair")
        if b_flair is not None:
            try:
                out.bionic.bionic_flair = float(max(0.0, min(1.0, float(b_flair))))
            except Exception:
                pass
        purpose = design_preferences.get("material_purpose")
        if purpose is not None:
            try:
                out.bionic.material_purpose = float(max(0.0, min(1.0, float(purpose))))
            except (TypeError, ValueError):
                pass
        nozzle_pref = design_preferences.get("nozzle_mm")
        if nozzle_pref is not None:
            try:
                out.bionic.nozzle_mm = float(max(0.15, min(2.0, float(nozzle_pref))))
            except Exception:
                pass
        scope_pref = design_preferences.get("design_scope")
        if isinstance(scope_pref, str) and scope_pref.strip() in ("conceptual", "print_3d"):
            out.bionic.design_scope = scope_pref.strip()  # type: ignore[assignment]
        psm_pref = design_preferences.get("print_structure_mode")
        if isinstance(psm_pref, str) and psm_pref.strip() in (
            "auto",
            "solid_slicer",
            "bionic_infill",
            "hollow_shell",
            "formwork_fill",
        ):
            psm_clean = psm_pref.strip()
            out.bionic.print_structure_mode = psm_clean  # type: ignore[assignment]
            if psm_clean == "formwork_fill":
                out.bionic.design_scope = "print_3d"
                out.bionic.formwork.enabled = True
            elif psm_clean != "auto":
                out.bionic.design_scope = "print_3d"
        if "min_wall_mm" in design_preferences:
            mw_pref = design_preferences.get("min_wall_mm")
            if mw_pref is None:
                out.bionic.min_wall_mm = None
            else:
                try:
                    out.bionic.min_wall_mm = float(max(0.4, min(20.0, float(mw_pref))))
                except Exception:
                    pass
        por = design_preferences.get("trabecular_porosity")
        if por is not None:
            try:
                out.bionic.trabecular_porosity = float(max(0.0, min(0.85, float(por))))
            except Exception:
                pass
        sc = design_preferences.get("trabecular_scale_mm")
        if sc is not None:
            try:
                out.bionic.trabecular_scale_mm = float(max(4.0, min(80.0, float(sc))))
            except Exception:
                pass
        strat_w = design_preferences.get("strategy_weights")
        if isinstance(strat_w, dict) and strat_w:
            cleaned_sw: Dict[str, float] = {}
            for k, v in strat_w.items():
                kn = _PATTERN_ALIASES.get(str(k).lower().strip(), str(k).lower().strip())
                if kn in _VALID_PATTERNS and kn not in ("auto_supreme", "hybrid_mix", "solid"):
                    try:
                        fv = float(v)
                        if fv > 0.0:
                            cleaned_sw[kn] = cleaned_sw.get(kn, 0.0) + fv
                    except Exception:
                        pass
            if cleaned_sw:
                tot = sum(cleaned_sw.values())
                norm_sw = {k: round(v / tot, 4) for k, v in cleaned_sw.items()}
                diff = round(1.0 - sum(norm_sw.values()), 4)
                if abs(diff) > 0.0:
                    mk = max(norm_sw, key=lambda x: norm_sw[x])
                    norm_sw[mk] = round(max(0.0001, norm_sw[mk] + diff), 4)
                out.bionic.strategy_weights = norm_sw
                if not out.bionic.bio_patterns_mix:
                    out.bionic.bio_patterns_mix = list(norm_sw.keys())
                    if len(out.bionic.bio_patterns_mix) >= 2 and out.bionic.bio_pattern != "auto_supreme":
                        out.bionic.bio_pattern = "hybrid_mix"
        icm = design_preferences.get("internal_core_mode")
        if isinstance(icm, str):
            icm_key = icm.lower().strip().replace("-", "_").replace(" ", "_")
            icm_norm = _INTERNAL_CORE_MODE_ALIASES.get(icm_key, icm_key)
            if icm_norm in INTERNAL_CORE_MODES or icm_norm == "hybrid_mix":
                out.bionic.internal_core_mode = icm_norm  # type: ignore[assignment]
        icm_mix = design_preferences.get("internal_core_modes_mix")
        if isinstance(icm_mix, list):
            valid_icm = set(BASE_INTERNAL_CORE_MODES)
            cleaned_icm: List[str] = []
            for item in icm_mix:
                k = str(item).lower().strip().replace("-", "_").replace(" ", "_")
                mapped = _INTERNAL_CORE_MODE_ALIASES.get(k, k)
                if mapped in valid_icm and mapped not in cleaned_icm:
                    cleaned_icm.append(mapped)
            out.bionic.internal_core_modes_mix = cleaned_icm
            if len(cleaned_icm) >= 2 and out.bionic.internal_core_mode in ("auto", "hybrid_mix"):
                out.bionic.internal_core_mode = "hybrid_mix"
        vf_pref = design_preferences.get("volume_fraction")
        if vf_pref is not None:
            try:
                out.bionic.volume_fraction = float(max(0.05, min(0.9, float(vf_pref))))
            except Exception:
                pass
        cs_pref = design_preferences.get("cortical_shell_mm")
        if cs_pref is not None:
            try:
                out.bionic.cortical_shell_mm = float(max(0.4, min(200.0, float(cs_pref))))
            except Exception:
                pass
        ob_pref = design_preferences.get("organic_blend_radius")
        if ob_pref is not None:
            try:
                out.bionic.organic_blend_radius = float(max(1.5, min(250.0, float(ob_pref))))
            except Exception:
                pass
        sm_pref = design_preferences.get("smoothing_iterations")
        if sm_pref is not None:
            try:
                out.bionic.smoothing_iterations = int(max(0, min(30, int(sm_pref))))
            except Exception:
                pass
        if "flat_base_cut" in design_preferences and design_preferences.get("flat_base_cut") is not None:
            out.bionic.flat_base_cut = bool(design_preferences.get("flat_base_cut"))
        mq_pref = design_preferences.get("mesh_quality")
        if isinstance(mq_pref, str) and mq_pref.strip() in ("draft", "standard", "high", "ultra"):
            out.bionic.mesh_quality = mq_pref.strip()  # type: ignore[assignment]
        if "wolff_field_align" in design_preferences and design_preferences.get("wolff_field_align") is not None:
            out.bionic.wolff_field_align = bool(design_preferences.get("wolff_field_align"))
        if "murray_vascular_channels" in design_preferences and design_preferences.get("murray_vascular_channels") is not None:
            out.bionic.murray_vascular_channels = bool(design_preferences.get("murray_vascular_channels"))

    opt_m = design_preferences.get("optimizer_method")
    if isinstance(opt_m, str):
        if opt_m == "auto":
            out.optimizer.method = recommend_optimizer_for_character(  # type: ignore[assignment]
                out.bionic.bio_pattern,
                out.bionic.construction_mode,
                out.optimizer.target_safety_factor,
            )
        elif opt_m in _VALID_OPT_METHODS:
            out.optimizer.method = opt_m  # type: ignore[assignment]
    opt_mix = design_preferences.get("optimizer_methods_mix") or design_preferences.get("methods_mix")
    if isinstance(opt_mix, (list, tuple)):
        cleaned_om = [
            str(x).strip()
            for x in opt_mix
            if str(x).strip() in ("simp", "stress_constrained", "bone_remodeling", "sko_tree")
        ]
        out.optimizer.methods_mix = list(dict.fromkeys(cleaned_om))
        if len(out.optimizer.methods_mix) >= 2 and out.optimizer.method != "auto_supreme":
            out.optimizer.method = "hybrid_mix"

    load_mode = design_preferences.get("primary_load_mode")
    if isinstance(load_mode, str) and load_mode in ("auto", "custom"):
        out.loads.primary_load_mode = load_mode  # type: ignore[assignment]
    load_dir = design_preferences.get("primary_load_dir")
    if isinstance(load_dir, (list, tuple)) and len(load_dir) == 3:
        try:
            vec = (float(load_dir[0]), float(load_dir[1]), float(load_dir[2]))
            if abs(vec[0]) + abs(vec[1]) + abs(vec[2]) > 1e-4:
                out.loads.primary_load_dir = vec
        except Exception:
            pass

    mat_id = design_preferences.get("material")
    if design_preferences.get("apply_material", True) and isinstance(mat_id, str) and mat_id in MATERIALS:
        out.material = mat_id
        out.print_material = mat_id

    bbox = design_preferences.get("bounding_box_mm")
    if isinstance(bbox, (list, tuple)) and len(bbox) == 3 and design_preferences.get("apply_dimensions", False):
        try:
            tb = (float(bbox[0]), float(bbox[1]), float(bbox[2]))
            if all(15.0 <= v <= 20000.0 for v in tb):
                cb = out.bounding_box_mm
                if any(abs(tb[i] - cb[i]) > 2.0 for i in range(3)):
                    out = rescale_spec_geometry(out, target_size_mm=tb, preserve_bolt_holes=True)
        except Exception:
            pass

    return out


def material_facts(material: Any) -> str:
    """The numbers of a chosen material that decide about sections, so that the form follows from it and not from its name."""
    m = MATERIALS.get(material) if isinstance(material, str) else None
    return "" if m is None else f" ({m.name}: sztywność E = {m.E_mpa:g} MPa, wytrzymałość {m.yield_mpa:g} MPa, gęstość {m.density_kg_m3:g} kg/m³; przekroje i rozstaw podparć dobierz do tych liczb)"


def format_design_preferences_prompt(
    design_preferences: Optional[Dict[str, Any]],
    user_prompt: str = "",
) -> str:
    """Format Character-First user preferences into an unambiguous instruction block for AI architects/builders."""
    light = lightness.words_for_the_ai(user_prompt, guess_lang(user_prompt))
    if not design_preferences or not isinstance(design_preferences, dict):
        return light
    from biotopo.plan_forces import for_the_designer

    goals = light + priorities_text(design_preferences.get("priorities"), guess_lang(user_prompt)) + for_the_designer(design_preferences.get("forces"))
    lines: List[str] = []
    if design_preferences.get("bio_pattern"):
        lines.append(f"- Wzór bioniczny `bionic.bio_pattern`: `{design_preferences['bio_pattern']}`")
    if design_preferences.get("bio_patterns_mix"):
        lines.append(f"- Mieszanka wzorców bionicznych `bionic.bio_patterns_mix`: `{design_preferences['bio_patterns_mix']}`")
    if design_preferences.get("construction_mode"):
        lines.append(f"- Tryb konstrukcji `bionic.construction_mode`: `{design_preferences['construction_mode']}`")
    if design_preferences.get("construction_modes_mix"):
        lines.append(f"- Mieszanka form konstrukcyjnych `bionic.construction_modes_mix`: `{design_preferences['construction_modes_mix']}`")
    if design_preferences.get("spatial_freedom") is not None and float(design_preferences.get("spatial_freedom") or 0.0) > 0.01:
        sf_val = float(design_preferences["spatial_freedom"])
        flair_hint = float(design_preferences.get("bionic_flair") if design_preferences.get("bionic_flair") is not None else 0.55)
        lines.append(f"- Poziom ekspansji przestrzennej `bionic.spatial_freedom`: `{sf_val:.2f}`")
        if sf_val >= 0.30 or (sf_val >= 0.15 and flair_hint >= 0.75) or design_preferences.get("construction_mode") == "hyper_spatial":
            lines.append(
                "- TRYB WYMUSZONEJ STRUKTURY PRZESTRZENNEJ 3D (POZA STANDARDEM): przełam klasyczne sylwetki (np. proste 4 pionowe słupki/nogi, płaskie płyty lub symetryczne klatki). "
                "Zaprojektuj niekonwencjonalny, trójwymiarowy ustrój z zewnętrznymi łukami oporowymi (flying buttresses), "
                "skrętno-diagonalnymi kratownicami przestrzennymi, wielopłaszczyznowymi zastrzałami lub pętlą ciągłą (loop frame), "
                "zachowując 1 spójną bryłę, czystą strefę funkcjonalną A-Surface oraz prześwity."
            )
    elif design_preferences.get("construction_mode") == "hyper_spatial":
        lines.append(
            "- TRYB HIPER-PRZESTRZENNY (`hyper_spatial`): zaprojektuj śmiałą, trójwymiarową egzoklatkę i latające przypory wykraczające poza klasyczny obrys, "
            "z zachowaniem 1 spójnej bryły i czystej strefy kontaktu użytkownika."
        )
    if design_preferences.get("bionic_flair") is not None:
        try:
            fl_val = float(design_preferences["bionic_flair"])
        except (TypeError, ValueError):
            fl_val = 0.55
        fl_val = max(0.0, min(1.0, fl_val))
        lines.append(f"- Poziom ekspresji bionicznej `bionic.bionic_flair`: `{fl_val:.2f}`")
        if fl_val <= 0.30:
            lines.append(
                "- STYL POWŚCIĄGLIWY CAD (`bionic_flair <= 0.30`): czyste, stonowane, funkcjonalne linie bez zbędnych ozdobników rzeźbiarskich."
            )
        elif fl_val >= 0.71:
            lines.append(
                "- TRYB AWANGARDY ORGANICZNEJ (`bionic_flair >= 0.71` — styl Gaudí / Calatrava / Neri Oxman): "
                "przełam zachowawcze, ortogonalne i symetryczne schematy (ZAKAZ banalnych 4 równych słupków narożnych, płaskich klocowatych płyt czy doklejanych osobnych brył)! "
                "Zastosuj uniwersalną hierarchię rozgałęzień wg przepływu sił (Prawo Murraya / dendryty / korzenie / kość beleczkowa): główne ścieżki obciążeń buduj jako wyraźnie "
                "masywniejszy rdzeń/pień lub asymetryczną podporę główną rozgałęziającą się kaskadowo "
                "na smuklejsze gałęzie stabilizujące ze zbieżnością przekroju `radius_start -> radius_end`. "
                "Zapewnij ciągłość topologiczną jednego organizmu (wszystkie wysięgniki, uchwyty czy zwieńczenia wyrastają płynnie z głównych krzywych nośnych), "
                "utrzymuj 20–28 płynnych krzywych `OrganicStroke` (`spine` + `plate` + `cutout`), cienką strefę interfejsu funkcjonalnego A-surface oraz maksymalne otwarcie stref niskich naprężeń "
                "na ażury, żebra B-surface i wycięcia (`cutout`/`keep_out`), BEZ zalewania bryły przez `mode_hint: \"solid_shell\"`."
            )
        else:
            lines.append(
                "- STYL RZEŹBIARSKIEJ BIONIKI (`bionic_flair 0.31–0.70`): wyraziste łuki nośne, rozgałęzienia organiczne i czytelne żebra unerwienia B-surface (16–22 krzywe `OrganicStroke`)."
            )
    if purpose_words(design_preferences.get("material_purpose")):
        lines.append(purpose_words(design_preferences["material_purpose"]))
    if design_preferences.get("optimizer_method"):
        lines.append(f"- Algorytm MES `optimizer.method`: `{design_preferences['optimizer_method']}`")
    if design_preferences.get("optimizer_methods_mix") or design_preferences.get("methods_mix"):
        lines.append(
            f"- Mieszanka metod MES `optimizer.methods_mix`: `{design_preferences.get('optimizer_methods_mix') or design_preferences.get('methods_mix')}`"
        )
    if design_preferences.get("target_safety_factor") is not None:
        lines.append(f"- Docelowy współczynnik bezpieczeństwa `optimizer.target_safety_factor`: `{design_preferences['target_safety_factor']}`")
    if design_preferences.get("primary_load_mode"):
        lines.append(
            f"- Tryb głównego obciążenia `loads.primary_load_mode`: `{design_preferences['primary_load_mode']}`"
            + (f", kierunek `primary_load_dir`: {design_preferences.get('primary_load_dir')}" if design_preferences.get("primary_load_dir") else "")
        )
    if design_preferences.get("apply_material", True) and design_preferences.get("material"):
        lines.append(f"- Materiał `material`: `{design_preferences['material']}`{material_facts(design_preferences['material'])}")
    if design_preferences.get("design_scope"):
        scope_val = design_preferences["design_scope"]
        scope_desc = (
            "bez ograniczeń produkcji i szalunku"
            if scope_val == "conceptual"
            else "realia produkcji: stół, dysza, zwisy, szalunki"
        )
        lines.append(f"- Zakres projektowania `bionic.design_scope`: `{scope_val}` ({scope_desc})")
    if design_preferences.get("print_structure_mode"):
        lines.append(f"- Strategia druku 3D `bionic.print_structure_mode`: `{design_preferences['print_structure_mode']}`")
    if design_preferences.get("internal_core_mode") and design_preferences.get("internal_core_mode") != "auto":
        lines.append(f"- Struktura wnętrza `bionic.internal_core_mode`: `{design_preferences['internal_core_mode']}`")
    if design_preferences.get("apply_dimensions", False) and design_preferences.get("bounding_box_mm"):
        lines.append(f"- Gabaryt bazowy `bounding_box_mm`: {design_preferences['bounding_box_mm']} mm")
    if not lines:
        return goals
    return "\n".join([f"{goals}\nUSTAWIENIA WYBRANE PRZEZ UŻYTKOWNIKA (zachowaj je; całą resztę dobierasz Ty):", *lines, ""])


def normalize_chat_spec_dict(data: Any) -> Tuple[Any, List[str]]:
    """Tolerant unpacking of BionicSpec JSON pasted back from an ordinary AI chat.

    Chat models often return a valid object in a slightly different shape: everything nested in `bionic`,
    `name` instead of `project_name`, a `{"spec": {...}}` wrapper, bionic-only keys (e.g. `archetype`) at the
    top level, or `volume_fraction` just outside the schema range. Returns (normalized_copy, notes).
    """
    notes: List[str] = []
    if not isinstance(data, dict):
        return data, notes
    d: Dict[str, Any] = dict(data)
    for wrap in ("spec", "BionicSpec", "bionic_spec", "current_spec"):
        inner = d.get(wrap)
        if isinstance(inner, dict) and not d.get("zones") and not d.get("strokes") and (inner.get("zones") or inner.get("strokes") or inner.get("bionic")):
            d = dict(inner)
            notes.append(f"rozpakowano obiekt `{wrap}`")
            break
    loads = d.get("loads")
    if isinstance(loads, dict) and isinstance(loads.get("surface_loads"), list):
        fixed = []
        for a in loads["surface_loads"]:
            if isinstance(a, dict) and a.get("kpa") is None and a.get("total_n") is None:
                was = next((k for k in ("pressure_kpa", "surface_pressure_kpa", "load_kpa") if isinstance(a.get(k), (int, float))), None)
                if was:
                    a = {**{k: v for k, v in a.items() if k != was}, "kpa": a[was]}
                    notes.append(f"`surface_loads.{was}` to `kpa`")
            fixed.append(a)
        d["loads"] = {**loads, "surface_loads": fixed}
    top_fields = set(BionicSpec.model_fields)
    bionic_fields = set(BionicParameters.model_fields)
    bion = d.get("bionic")
    if isinstance(bion, dict):
        bion = dict(bion)
        moved = []
        for key in list(bion.keys()):
            if key in top_fields and key not in bionic_fields and key != "bionic":
                if key not in d or d.get(key) in (None, [], {}):
                    d[key] = bion.pop(key)
                    moved.append(key)
                else:
                    bion.pop(key)
        if moved:
            notes.append("przeniesiono z `bionic` na poziom główny: " + ", ".join(moved))
        d["bionic"] = bion
    else:
        bion = {}
    moved_in = []
    for key in list(d.keys()):
        if key in bionic_fields and key not in top_fields:
            if key not in bion:
                bion[key] = d[key]
                moved_in.append(key)
            d.pop(key)
    if moved_in:
        d["bionic"] = bion
        notes.append("przeniesiono do `bionic`: " + ", ".join(moved_in))
    if "project_name" not in d and isinstance(d.get("name"), str):
        d["project_name"] = d.pop("name")
        notes.append("`name` → `project_name`")
    for junk in ("version", "$schema", "schema"):
        if junk in d and junk not in top_fields:
            d.pop(junk)
    b = d.get("bionic")
    if isinstance(b, dict) and isinstance(b.get("volume_fraction"), (int, float)):
        vf = float(b["volume_fraction"])
        if vf < 0.05:
            b["volume_fraction"] = 0.05
            notes.append(f"volume_fraction {vf} < 0,05 → 0,05 (minimum schematu; solver i tak liczy od 0,14)")
        elif vf > 0.9:
            b["volume_fraction"] = 0.9
            notes.append(f"volume_fraction {vf} > 0,9 → 0,9")
    return d, notes


_NUM = r"(\d+(?:[.,]\d+)?)"


def _f(x: str) -> float:
    return float(x.replace(",", "."))


def apply_prompt_numbers(spec: BionicSpec, prompt: str, rebuild_bracket: bool = False) -> Tuple[BionicSpec, List[str]]:
    """Offline synthesizer: honour explicit numbers from the prompt (force, material, wall-bracket geometry).

    - force: "150 N", "1.5 kN", "15 kg" -> total load magnitude (direction of existing load zones kept);
    - material keyword matching a MATERIALS id (pla, petg, asa, ...);
    - wall bracket (rebuild_bracket=True): bolt spacing ("rozstaw 80 mm"), lever arm ("170 mm od ściany"),
      shelf depth ("półka głęboka 200 mm") and bolt size ("M5") rebuild the two anchors and the load zone.
    """
    import re as _re

    import numpy as np

    from biotopo.materials import MATERIALS as _MATS

    notes: List[str] = []
    low = (prompt or "").lower()
    sp = spec.model_copy(deep=True)

    force_n: Optional[float] = None
    m = _re.search(_NUM + r"\s*kn\b", low)
    if m:
        force_n = _f(m.group(1)) * 1000.0
    else:
        m = _re.search(_NUM + r"\s*n\b", low)
        if m:
            force_n = _f(m.group(1))
        else:
            m = _re.search(_NUM + r"\s*kg\b", low)
            if m:
                force_n = _f(m.group(1)) * 9.81
    if force_n is not None and not (0.5 <= force_n <= 5.0e6):
        force_n = None

    for mid in sorted(_MATS.keys(), key=len, reverse=True):
        if _re.search(r"\b" + _re.escape(mid.replace("_", " ")) + r"\b", low) or _re.search(r"\b" + _re.escape(mid) + r"\b", low):
            if sp.material != mid:
                sp.material = mid
                notes.append(f"materiał z opisu: {mid}")
            try:
                sp.print_material = mid
            except Exception:
                pass
            break

    if rebuild_bracket:
        spacing = arm = depth = None
        m = _re.search(r"rozstaw\w*\s+(?:\w+\s+){0,2}" + _NUM + r"\s*mm", low) or _re.search(r"spacing\D{0,12}" + _NUM + r"\s*mm", low)
        if m:
            spacing = _f(m.group(1))
        m = _re.search(_NUM + r"\s*mm\s+od\s+ścian", low) or _re.search(_NUM + r"\s*mm\s+from\s+the\s+wall", low) \
            or _re.search(r"(?:wysi[eę]g\w*|rami[eę]\w*|odleg\w*)\s+(?:\w+\s+){0,2}" + _NUM + r"\s*mm", low)
        if m:
            arm = _f(m.group(1))
        m = _re.search(r"g[łl][eę]bok\w*\s+(?:na\s+)?" + _NUM + r"\s*mm", low) or _re.search(r"depth\D{0,12}" + _NUM + r"\s*mm", low)
        if m:
            depth = _f(m.group(1))
        m = _re.search(r"\bm(\d{1,2})\b", low)
        bolt_matched = m is not None
        bolt_r = (float(m.group(1)) / 2.0 + 0.2) if m else 2.7
        if spacing or arm or depth:
            spacing = spacing or 50.0
            arm = arm or max(40.0, (depth or 110.0) * 0.8)
            bx = max(arm + 30.0, depth or 0.0)
            bz = spacing + 40.0
            by = max(30.0, float(sp.bounding_box_mm[1]))
            x_wall = -bx / 2.0 + 8.0
            x_load = min(x_wall + arm, bx / 2.0 - 9.0)
            sp.bounding_box_mm = (bx, by, bz)  # type: ignore[assignment]
            anchors = [z for z in sp.zones if z.role == "anchor"]
            loads = [z for z in sp.zones if z.role == "load"]
            others = [z for z in sp.zones if z.role not in ("anchor", "load")]
            new_zones = []
            for i, zz in enumerate([+1, -1]):
                a = (anchors[i] if i < len(anchors) else anchors[0]).model_copy(deep=True) if anchors else None
                if a is None:
                    break
                a.center = (x_wall, 0.0, zz * spacing / 2.0)
                a.hole_radius = bolt_r
                a.radius = max(float(a.radius), bolt_r + 2.5)
                new_zones.append(a)
            if loads:
                ld = loads[0].model_copy(deep=True)
                ld.center = (x_load, 0.0, spacing / 2.0)
                new_zones.append(ld)
            sp.zones = new_zones + others
            notes.append(f"wspornik z opisu: rozstaw {spacing:.0f} mm, ramię {x_load - x_wall:.0f} mm, gabaryt {bx:.0f}×{by:.0f}×{bz:.0f} mm")
        elif bolt_matched:
            updated_bolts = 0
            for z in sp.zones:
                if z.role == "anchor":
                    z.hole_radius = bolt_r
                    z.radius = max(float(z.radius), bolt_r + 2.5)
                    updated_bolts += 1
            if updated_bolts:
                notes.append(f"śruba z opisu: M{m.group(1)} (otwór r={bolt_r:.1f} mm)")

    if force_n is not None:
        loads = [z for z in sp.zones if z.role == "load"]
        if loads:
            tot = sum(float(np.linalg.norm(z.force_vector)) for z in loads) or 1.0
            for z in loads:
                v = np.asarray(z.force_vector, dtype=float)
                n = float(np.linalg.norm(v))
                d = v / n if n > 1e-9 else np.array([0.0, 0.0, -1.0])
                share = (n / tot) if tot > 0 else 1.0 / len(loads)
                z.force_vector = tuple(float(c) for c in d * force_n * share)  # type: ignore[assignment]
            notes.append(f"siła z opisu: {force_n:.0f} N")
    return sp, notes

_LOOP = re.compile(r"\nKONFIGURACJA PRACY ITERACYJNEJ:.*?(?=\nZADANIE PROJEKTOWE UŻYTKOWNIKA:)", re.S)


@lru_cache(maxsize=1)
def field_card() -> str:
    """The fields of the project with their kinds, read from the models themselves: an AI without the source of the program must not guess names."""
    def kind(a: Any) -> str:
        words = str(a).replace("typing.", "").replace("NoneType", "None")
        return re.sub(r"<class '(?:[\w.]*\.)?(\w+)'>|biotopo\.models\.", lambda m: m.group(1) or "", words)

    rows = []
    for name, model in (("zones[]", FunctionalZone), ("strokes[]", OrganicStroke), ("loads", LoadSettings), ("loads.load_cases[]", LoadCase), ("loads.surface_loads[]", SurfaceLoad)):
        rows.append(f"{name}: " + ", ".join(f"{k} {kind(f.annotation)}" for k, f in model.model_fields.items()))
    return "\n".join(rows)


def alone(prompt: str) -> str:
    """The command for an AI that answers once and has no tools: no loop, no agents of others, and the names of the fields instead of the source."""
    if "ZADANIE PROJEKTOWE UŻYTKOWNIKA:" not in prompt:
        return prompt
    card = (
        "\nJAK ODDAĆ PROJEKT: jedna odpowiedź, sam JSON. Nie masz narzędzi, plików ani powłoki; nie pisz skryptów i nie udawaj ich wywołań. "
        "Nie licz siatek ani współrzędnych co do milimetra: program sam zbuduje bryłę i ją policzy. Przy śmiałej formie sam niczego nie pogrubi, więc grubość dobierz z zapasem: "
        "dla każdej głównej siły jeden zgrubny rachunek zginania w najgorszym miejscu (pień przy ziemi, nasada wysięgu, środek przęsła) z wymaganym zapasem pomnożonym przez 1,5, bo w rozwidleniu i wewnętrznym łuku naprężenie rośnie.\n"
        "POLA (dokładnie te nazwy; pomijaj to, co ma zostać domyślne):\n" + field_card() + "\n"
        "`surface_loads`: podaj `kpa` albo `total_n`, nigdy oba; miejsce przez `x_mm`, `y_mm`, `z_mm`.\n"
    )
    return _LOOP.sub("", prompt).replace("\nZADANIE PROJEKTOWE UŻYTKOWNIKA:", card + "\nZADANIE PROJEKTOWE UŻYTKOWNIKA:", 1).replace(" (lub wykonaj bezpośrednio w BioTop MCP)", "")


_LIMITS = {"greater_than_equal": "ge", "less_than_equal": "le"}


def pull_into_range(data: Any, exc: ValidationError) -> Tuple[Any, List[str]]:
    """One number of the workmanship a little outside its range must not cost a whole design (a bridge fell on a blend of 1.0 mm where 1.5 is the least).

    Only when every error is a number of `bionic` or `strokes` past an inclusive limit; sizes, forces, supports and materials are never moved. Returns the
    data and what was moved; nothing moved: an empty list."""
    out, said = copy.deepcopy(data), []
    for e in exc.errors():
        loc, key = e.get("loc") or (), _LIMITS.get(e.get("type"))
        limit = (e.get("ctx") or {}).get(key) if key else None
        if limit is None or not loc or loc[0] not in ("bionic", "strokes") or isinstance(e.get("input"), str):
            return data, []
        at = out
        try:
            for k in loc[:-1]:
                at = at[k]
            was, at[loc[-1]] = at[loc[-1]], limit
        except (KeyError, IndexError, TypeError):
            return data, []
        said.append(f"{'.'.join(str(k) for k in loc)}: {was} → {limit}")
    return out, said


def recommended_timeout_sec(provider: str, model_name: Optional[str] = None, effort: str = "high") -> float:
    """Per-provider/model/effort AI call timeout [s].

    Strong reasoning models (Opus/Fable/Mythos on high effort) routinely need 2-6 min for a full BionicSpec;
    a flat 80-120 s limit silently replaced them with the offline synthesizer. Env BIOTOPO_AI_TIMEOUT_S sets this value (used by call_model as the minimum: full for high+ effort, half otherwise).
    """
    env = os.getenv("BIOTOPO_AI_TIMEOUT_S", "").strip()
    if env:
        try:
            return max(10.0, float(env))
        except ValueError:
            pass
    prov = (provider or "").strip().lower()
    model = (model_name or "").strip().lower()
    eff = (effort or "high").strip().lower()
    deep = eff in ("xhigh", "max")
    if prov in ("claude_cli", "claude_api"):
        if any(k in model for k in ("opus", "fable", "mythos")):
            return {"low": 180.0, "medium": 900.0, "high": 900.0}.get(eff, 1200.0 if deep else 900.0)          # a house of 60 members took 454 s; past the limit the user gets a template instead of the design
        if "haiku" in model:
            return 150.0 if not deep else 240.0
        return {"low": 150.0, "medium": 300.0, "high": 300.0}.get(eff, 420.0 if deep else 300.0)  # sonnet / default; medium is what a calm form gets by itself, so it waits as long as high
    if prov == "ollama_local":
        big = any(k in model for k in ("14b", "32b", "70b"))
        return 480.0 if big else 300.0
    if prov in ("gemini_api", "openai_api", "gemini_cli", "grok_api"):
        return 300.0 if deep else 180.0
    if prov in ("codex_cli", "grok_bridge"):
        return 300.0 if deep else 180.0
    if prov == "antigravity_mcp":
        return 300.0
    return 120.0

_PAID_KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY")
_SIGNED_IN: Dict[Tuple[str, str], Tuple[float, Optional[bool]]] = {}       # (provider, program) -> when it was asked, what it said


class NotWithoutAI(ValueError):
    """Without an AI the program has a few ready patterns; a thing that is none of them used to come out as the example bracket with the words of the user under it."""

    pl = ("Bez AI program nie umie zaprojektować tej rzeczy: ma tylko kilka gotowych wzorów (np. wspornik, uchwyt, stojak, lampa, wazon, krzesło, altana). Nic się nie zmieniło. "
          "Podłącz AI albo wybierz w Atlasie „Mój czat”: program przygotuje polecenie do zwykłego czatu, a Ty wkleisz jego odpowiedź.")
    en = ("Without an AI the program cannot design this thing: it has only a few ready patterns (e.g. a bracket, a holder, a stand, a lamp, a vase, a chair, a gazebo). Nothing has changed. "
          "Connect an AI or choose “My chat” in the Atlas: the program prepares the request for an ordinary chat and you paste its answer.")

    def __init__(self) -> None:
        super().__init__(f"{self.pl} / {self.en}")


# the example bracket is a fair answer only to these words
_BRACKET = re.compile(r"wsporni|podpor|podpór|konsol|półk|polk|ramię|ramie|hak\b|wieszak|kość|kosc|kości|kosci|udow|trabekul|wolff|bracket|cantilever|support|shelf|hook|hanger|\bbone|femur|\barm\b", re.I)


class AnswerStopped(RuntimeError):
    """The provider of the AI cut its own answer off (a safety filter, often a false alarm). There is nothing to repair: what came is not a
    design, and asking again for the same by itself would only cost the user minutes. He hears it and decides."""

    def __init__(self, why: str = "") -> None:
        super().__init__("Dostawca AI przerwał odpowiedź" + (f" ({why})" if why else ""))


_CUT_OFF = {"refusal", "content_filter", "safety", "prohibited_content", "blocklist", "recitation", "spii"}


def _not_cut_off(reason: Any, details: Any = None) -> None:
    """Raises `AnswerStopped` when the provider says that it stopped the answer itself."""
    if str(reason or "").strip().lower() in _CUT_OFF:
        raise AnswerStopped(str((details or {}).get("category") or reason) if isinstance(details, dict) else str(reason))


def _has_json(text: str) -> bool:
    try:
        return isinstance(json.loads(text[text.index("{"): text.rindex("}") + 1]), dict)
    except ValueError:
        return False


def claude_answer(out: str) -> str:
    """The text of `claude -p --output-format=json`. Text that is no such report (an older program) goes on as it is.

    After the filter stopped an answer, Claude Code asks the model once more by itself and ends normally, with a few words instead of a design
    (1 January 2027: two stops, then "I cannot create the same content again"). Only `safety_stops` tells; without it the program tried to repair these words.
    """
    try:
        said = json.loads(out.strip().splitlines()[-1] if out.strip() else "")
    except ValueError:
        return out
    if isinstance(said, list):                                            # with --verbose: all the messages, the report is the last one
        said = next((q for q in reversed(said) if isinstance(q, dict) and q.get("type") == "result"), None)
    if not isinstance(said, dict) or said.get("type") != "result":
        return out
    text = str(said.get("result") or "")
    _not_cut_off(said.get("stop_reason"), said.get("stop_details"))
    if int(said.get("safety_stops") or 0) > 0 and not _has_json(text):
        raise AnswerStopped("safety_stops")
    if said.get("is_error"):
        raise RuntimeError(text or str(said.get("subtype") or "Claude Code: błąd"))
    return text


def _format_provider_error(exc: Exception) -> str:
    """Format LLM/CLI errors concisely without dumping full SYSTEM_PROMPT command args or the key in the address of a request."""
    if isinstance(exc, subprocess.TimeoutExpired):                    # its own text is the whole command, and the time would be cut off
        return f"przekroczony czas odpowiedzi ({float(exc.timeout):.0f} s)"
    if isinstance(exc, httpx.TimeoutException):
        return "przekroczony czas odpowiedzi"
    return _without_keys(_provider_error_text(exc))


def _without_keys(text: str) -> str:
    text = re.sub(r"(?i)([?&](?:key|api_key|token|access_token)=)[^&\s'\"]+", r"\1***", text)
    text = re.sub(r"(?i)\bbearer\s+[\w.~+/=-]+", "Bearer ***", text)
    return re.sub(r"\b(?:sk-|xai-|AIza)[\w-]{8,}", "***", text)


def _provider_error_text(exc: Exception) -> str:
    if isinstance(exc, subprocess.CalledProcessError):
        err_tail = (getattr(exc, "stderr", None) or getattr(exc, "output", None) or "").strip()
        if err_tail:
            err_tail = err_tail.splitlines()[-1][:160]
            return f"CLI kod {exc.returncode}: {err_tail}"
        return f"CLI zakończyło się kodem {exc.returncode}"
    msg = str(exc or "").strip()
    if len(msg) > 180:
        return msg[:177] + "..."
    return msg or type(exc).__name__


class AIRouter:
    """Routes design prompts & multimodal review across Antigravity Bridge, Claude CLI/API, Gemini, OpenAI, Ollama & Synthesizer."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.inbox_dir = workspace_dir / "workspace" / "ai_inbox"
        self.inbox_dir.mkdir(parents=True, exist_ok=True)
        self.active_task_path = self.inbox_dir / "active_task.json"
        self._task_lock = threading.RLock()
        self.gemini_bin: Optional[str] = None
        self.claude_bin: Optional[str] = None
        self.codex_bin: Optional[str] = None
        self.ollama_bin: Optional[str] = None
        self.agy_bin: Optional[str] = None
        self.refresh_binaries()

    def refresh_binaries(self) -> None:
        """Re-scan local CLI binaries across PATH and common Linux/macOS/Windows install folders."""
        home = Path.home()
        appdata = Path(os.getenv("APPDATA", "")) if os.getenv("APPDATA") else None
        localappdata = Path(os.getenv("LOCALAPPDATA", "")) if os.getenv("LOCALAPPDATA") else None

        gemini_extra = [str(home / ".npm-global" / "bin" / "gemini"), "/usr/local/bin/gemini"]
        claude_extra = [str(home / ".local" / "bin" / "claude"), "/usr/local/bin/claude"]
        codex_extra = [
            str(home / ".npm-global" / "bin" / "codex"),
            str(home / ".local" / "bin" / "codex"),
            "/usr/local/bin/codex",
        ]
        agy_extra = [str(home / ".local" / "bin" / "agy"), "/usr/local/bin/agy"]
        ollama_extra = ["/usr/local/bin/ollama", "/usr/bin/ollama"]

        if appdata:
            gemini_extra.append(str(appdata / "npm" / "gemini.cmd"))
            codex_extra.append(str(appdata / "npm" / "codex.cmd"))
            claude_extra.append(str(appdata / "npm" / "claude.cmd"))
        if localappdata:
            claude_extra.append(str(localappdata / "Programs" / "claude" / "claude.exe"))
            ollama_extra.append(str(localappdata / "Programs" / "Ollama" / "ollama.exe"))
        claude_extra.append(str(home / ".local" / "bin" / "claude.exe"))

        self.gemini_bin = self._find_bin("gemini", gemini_extra)
        self.claude_bin = self._find_bin("claude", claude_extra)
        self.codex_bin = self._find_bin("codex", codex_extra)
        self.ollama_bin = self._find_bin("ollama", ollama_extra)
        self.agy_bin = self._find_bin("agy", agy_extra)

    @staticmethod
    def _find_bin(name: str, extra_paths: List[str]) -> Optional[str]:
        found = shutil.which(name)
        if found:
            return found
        for p in extra_paths:
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p
        return None

    @staticmethod
    def _has_antigravity_sdk() -> bool:
        try:
            __import__("google.antigravity")
            return True
        except Exception:
            return False

    def _is_gemini_api_or_vertex(self) -> bool:
        """Allow Gemini CLI only with developer API/Vertex credentials (avoid consumer OAuth ToS issues)."""
        return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_GENAI_USE_VERTEXAI"))

    @staticmethod
    def _is_vision_ollama(model_name: str) -> bool:
        ml = model_name.lower()
        return any(k in ml for k in ("vl", "vision", "llava", "minicpm", "gemma3", "pixtral", "moondream", "qwen2.5vl", "qwen3-vl"))

    def get_status(self) -> Dict[str, Any]:
        """Return available AI providers with full model catalogs, vision flags, and effort options."""
        self.refresh_binaries()
        ollama_raw: List[str] = []
        try:
            resp = httpx.get("http://127.0.0.1:11434/api/tags", timeout=1.5)
            if resp.status_code == 200:
                ollama_raw = [
                    m["name"]
                    for m in resp.json().get("models", [])
                    if not any(
                        k in str(m.get("name") or "").lower()
                        for k in ("embed", "bge-", "nomic-embed", "mxbai", "arctic-embed", "all-minilm")
                    )
                ]
        except Exception:
            pass

        preferred_ollama = [
            "qwen2.5:14b-instruct-q4_K_M",
            "SpeakLeash/bielik-11b-v3.0-instruct:Q4_K_M",
            "qwen3:8b",
            "qwen2.5-coder:7b-instruct-q4_K_M",
            "qwen3:4b-instruct-2507-q4_K_M",
            "SpeakLeash/bielik-4.5b-v3.0-instruct:Q8_0",
        ]
        default_ollama = next((m for m in preferred_ollama if m in ollama_raw), ollama_raw[0] if ollama_raw else "")
        ollama_models = [
            {
                "id": m,
                "label": f"{m}{' [Vision]' if self._is_vision_ollama(m) else ''}",
                "vision": self._is_vision_ollama(m),
                "supports_effort": True,
            }
            for m in ollama_raw
        ]

        anthropic_key = bool(os.getenv("ANTHROPIC_API_KEY"))
        gemini_key = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_GENAI_USE_VERTEXAI"))
        openai_key = bool(os.getenv("OPENAI_API_KEY"))
        xai_key = bool(os.getenv("XAI_API_KEY"))
        claude_cli_ready = self.claude_bin is not None
        codex_cli_ready = self.codex_bin is not None
        gemini_cli_api_ready = self.gemini_bin is not None and self._is_gemini_api_or_vertex()
        agy_direct = (self.agy_bin is not None) or self._has_antigravity_sdk()

        grok_st: Dict[str, Any] = {"available": False, "level": "unknown", "binary": None, "bridge_dir": "", "note_pl": ""}
        try:
            from biotopo.ai.param_assistant import grok_bridge_status

            grok_st = grok_bridge_status()
        except Exception:
            pass
        grok_bridge_ready = bool(grok_st.get("available"))

        pending_task = self.get_pending_task()
        pending_summary = None
        last_summary = None
        if pending_task:
            raw_prompt = str(pending_task.get("prompt") or "").strip()
            short_prompt = (raw_prompt[:137] + "...") if len(raw_prompt) > 140 else raw_prompt
            st_val = pending_task.get("status")
            if st_val in ("pending", "in_progress"):
                pending_summary = {
                    "task_id": pending_task.get("task_id"),
                    "status": st_val,
                    "task_type": pending_task.get("task_type") or "design",
                    "refine": bool(pending_task.get("refine")),
                    "prompt": short_prompt,
                    "target_model": pending_task.get("target_model"),
                    "effort": pending_task.get("effort"),
                    "max_iterations": pending_task.get("max_iterations"),
                    "created_at": pending_task.get("created_at"),
                    "created_epoch": pending_task.get("created_epoch"),
                    "claimed_at": pending_task.get("claimed_at"),
                    "claimed_epoch": pending_task.get("claimed_epoch"),
                    "reference_count": int(
                        pending_task.get("reference_count")
                        if pending_task.get("reference_count") is not None
                        else len(pending_task.get("reference_images") or [])
                    ),
                    "inbox_file": "workspace/ai_inbox/active_task.json",
                }
            elif st_val in ("completed", "cancelled", "failed"):
                last_summary = {
                    "task_id": pending_task.get("task_id"),
                    "status": st_val,
                    "refine": bool(pending_task.get("refine")),
                    "prompt": short_prompt,
                    "completed_at": pending_task.get("completed_at"),
                    "completed_epoch": pending_task.get("completed_epoch"),
                    "completion_notes": str(pending_task.get("completion_notes") or "").strip(),
                    "completed_by": pending_task.get("completed_by") or pending_task.get("claimed_by") or "Antigravity",
                }

        providers = [
            {
                "id": "antigravity_mcp",
                "name": (
                    "Antigravity IDE / SDK + MCP (Wybór modelu, podagenci i rzut 3D)"
                    if agy_direct
                    else "Antigravity IDE MCP (Skrzynka Zadań + Podagenci Pro/Flash + Rzut 3D)"
                ),
                "available": True,
                "direct_cli_available": agy_direct,
                "models": ANTIGRAVITY_MODELS,
                "default_model": "auto_hybrid",
                "efforts": EFFORT_LEVELS,
                "supports_vision": True,
                "supports_custom_model": True,
                "inbox_path": str(self.inbox_dir),
                "tier": "antigravity",
                "execution_mode": "direct_cli" if agy_direct else "ide_hint_only",
                "execution_badge": "CLI/SDK aktywne" if agy_direct else "Wskazówka IDE",
                "api_key_env": None,
                "notes": (
                    "Wysyła zadanie (prompt, zdjęcia/klatki wideo, docelowy model Antigravity, effort i liczbę iteracji) "
                    "do skrzynki MCP `biotopo-studio` lub bezpośrednio do `agy`/SDK, jeśli jest w PATH."
                ),
            },
            {
                "id": "claude_cli",
                "name": (
                    "Claude Code CLI ('claude -p' + wybór --model i --effort)"
                    if claude_cli_ready
                    else "Claude Code CLI (nie znaleziono 'claude')"
                ),
                "available": claude_cli_ready,
                "binary": self.claude_bin,
                "models": CLAUDE_CLI_MODELS,
                "default_model": "sonnet",
                "efforts": EFFORT_LEVELS,
                "supports_vision": True,
                "supports_custom_model": True,
                "tier": "subscription",
                "execution_mode": "direct_cli" if claude_cli_ready else "unavailable",
                "execution_badge": "CLI aktywne" if claude_cli_ready else "Brak CLI",
                "api_key_env": None,
                "notes": "Korzysta z aktywnego abonamentu Claude (logowanie: `claude login`)." if claude_cli_ready else "Zainstaluj Claude Code i uruchom `claude login`.",
            },
            {
                "id": "codex_cli",
                "name": (
                    "OpenAI Codex CLI ('codex exec' — Abonament ChatGPT Plus/Pro)"
                    if codex_cli_ready
                    else "OpenAI Codex CLI (nie znaleziono 'codex' — abonament ChatGPT)"
                ),
                "available": codex_cli_ready,
                "binary": self.codex_bin,
                "models": CODEX_CLI_MODELS,
                "default_model": "default",
                "efforts": [],
                "supports_vision": True,
                "supports_custom_model": True,
                "tier": "subscription",
                "execution_mode": "direct_cli" if codex_cli_ready else "unavailable",
                "execution_badge": "CLI aktywne" if codex_cli_ready else "Brak CLI",
                "api_key_env": None,
                "notes": (
                    "Korzysta z abonamentu ChatGPT Plus/Pro przez `codex exec` (logowanie: `codex login`)."
                    if codex_cli_ready
                    else "Zainstaluj `npm i -g @openai/codex` i zaloguj się abonamentem komendą `codex login`."
                ),
            },
            {
                "id": "grok_bridge",
                "name": (
                    f"Grok Bot (SuperGrok, limit: {grok_st.get('level', 'ok')})"
                    if grok_bridge_ready
                    else "Grok Bot (SuperGrok) — nieaktywny"
                ),
                "available": grok_bridge_ready,
                "binary": grok_st.get("binary"),
                "models": GROK_BRIDGE_MODELS,
                "default_model": "grok-bot",
                "efforts": [],
                "supports_vision": False,
                "supports_custom_model": False,
                "tier": "subscription",
                "execution_mode": "bridge" if grok_bridge_ready else "unavailable",
                "execution_badge": "Most aktywny" if grok_bridge_ready else "Brak mostu",
                "api_key_env": None,
                "notes": str(grok_st.get("note_pl") or "Wymaga katalogu mostu (GROK_BRIDGE_DIR) i CLI `grok_bridge_cli`."),
            },
            {
                "id": "ollama_local",
                "name": "Lokalny Ollama (offline — 0 zł)",
                "available": len(ollama_models) > 0,
                "models": ollama_models,
                "default_model": default_ollama,
                "efforts": ["low", "medium", "high", "xhigh"],
                "supports_vision": any(m["vision"] for m in ollama_models),
                "supports_custom_model": True,
                "tier": "local_gpu",
                "execution_mode": "local_gpu" if len(ollama_models) > 0 else "unavailable",
                "execution_badge": "Lokalny GPU" if len(ollama_models) > 0 else "Brak modeli",
                "api_key_env": None,
            },
            {
                "id": "grok_api",
                "name": "SuperGrok / xAI API (XAI_API_KEY — Grok 4 + Vision)",
                "available": xai_key,
                "models": GROK_API_MODELS,
                "default_model": os.getenv("XAI_MODEL", "grok-4"),
                "efforts": ["low", "medium", "high", "xhigh"],
                "supports_vision": True,
                "supports_custom_model": True,
                "tier": "paid_api",
                "execution_mode": "direct_api" if xai_key else "missing_api_key",
                "execution_badge": "Aktywne API" if xai_key else "Brak klucza API",
                "api_key_env": "XAI_API_KEY",
            },
            {
                "id": "gemini_api",
                "name": "Google Gemini API (GEMINI_API_KEY — Vision + Thinking)",
                "available": gemini_key,
                "models": GEMINI_MODELS,
                "default_model": os.getenv("GEMINI_MODEL", "gemini-4-carbon"),
                "efforts": EFFORT_LEVELS,
                "supports_vision": True,
                "supports_custom_model": True,
                "tier": "paid_api",
                "execution_mode": "direct_api" if gemini_key else "missing_api_key",
                "execution_badge": "Aktywne API" if gemini_key else "Brak klucza API",
                "api_key_env": "GEMINI_API_KEY",
            },
            {
                "id": "claude_api",
                "name": "Claude Anthropic API (ANTHROPIC_API_KEY — Vision + Thinking)",
                "available": anthropic_key,
                "models": CLAUDE_API_MODELS,
                "default_model": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"),
                "efforts": EFFORT_LEVELS,
                "supports_vision": True,
                "supports_custom_model": True,
                "tier": "paid_api",
                "execution_mode": "direct_api" if anthropic_key else "missing_api_key",
                "execution_badge": "Aktywne API" if anthropic_key else "Brak klucza API",
                "api_key_env": "ANTHROPIC_API_KEY",
            },
            {
                "id": "openai_api",
                "name": "OpenAI API (OPENAI_API_KEY — GPT-6.2 Astra / Sol)",
                "available": openai_key,
                "models": OPENAI_MODELS,
                "default_model": os.getenv("OPENAI_MODEL", "gpt-6.2-sol"),
                "efforts": ["low", "medium", "high", "xhigh"],
                "supports_vision": True,
                "supports_custom_model": True,
                "tier": "paid_api",
                "execution_mode": "direct_api" if openai_key else "missing_api_key",
                "execution_badge": "Aktywne API" if openai_key else "Brak klucza API",
                "api_key_env": "OPENAI_API_KEY",
            },
            {
                "id": "gemini_cli",
                "name": (
                    "Gemini CLI (tylko GEMINI_API_KEY / Vertex + flaga -m)"
                    if gemini_cli_api_ready
                    else "Gemini CLI (wyłączone dla OAuth — użyj Antigravity MCP lub GEMINI_API_KEY)"
                ),
                "available": gemini_cli_api_ready,
                "binary": self.gemini_bin,
                "models": GEMINI_MODELS,
                "default_model": "gemini-3.8-flash",
                "efforts": ["low", "medium", "high"],
                "supports_vision": False,
                "supports_custom_model": True,
                "tier": "paid_api",
                "execution_mode": "direct_cli" if gemini_cli_api_ready else "unavailable",
                "execution_badge": "CLI + API Key" if gemini_cli_api_ready else "Wyłączone",
                "api_key_env": "GEMINI_API_KEY",
            },
            {
                "id": "heuristic_bionic",
                "name": "Natychmiastowy Syntezator Bioniczny (Offline / Szablonowy)",
                "available": True,
                "models": [{"id": "rule_v2", "label": "Regułowy Syntezator Bioniczny v2", "vision": False, "supports_effort": False}],
                "default_model": "rule_v2",
                "efforts": [],
                "supports_vision": False,
                "supports_custom_model": False,
                "tier": "instant",
                "execution_mode": "offline_heuristic",
                "execution_badge": "Offline",
                "api_key_env": None,
            },
        ]

        if not grok_st.get("binary"):                                      # a private road of one computer: nobody else hears of it
            providers = [p for p in providers if p["id"] != "grok_bridge"]
        default_provider = (
            "claude_cli"
            if claude_cli_ready
            else (
                "codex_cli"
                if codex_cli_ready
                else (
                    "grok_bridge"
                    if grok_bridge_ready
                    else (
                        "ollama_local"
                        if ollama_models
                        else ("gemini_api" if gemini_key else ("claude_api" if anthropic_key else ("grok_api" if xai_key else "antigravity_mcp")))
                    )
                )
            )
        )
        return {
            "providers": providers,
            "default_provider": default_provider,
            "efforts": EFFORT_LEVELS,
            "pending_antigravity_task": pending_summary,
            "last_antigravity_task": last_summary,
        }

    @staticmethod
    def _normalize_provider(provider: str) -> str:
        raw = (provider or "").strip()
        aliases = {
            "heuristic": "heuristic_bionic",                            # the classic Studio and the variants ask under this name
            "subscription_bridge": "antigravity_mcp",
            "codex": "codex_cli",
            "openai_codex": "codex_cli",
            "grokbot": "grok_bridge",
            "grok_bot": "grok_bridge",
            "xai": "grok_api",
            "xai_api": "grok_api",
            "supergrok": "grok_api",
            "cloud_api_fallback": "gemini_api" if os.getenv("GEMINI_API_KEY") else (
                "claude_api" if os.getenv("ANTHROPIC_API_KEY") else (
                    "openai_api" if os.getenv("OPENAI_API_KEY") else (
                        "grok_api" if os.getenv("XAI_API_KEY") else "gemini_api"
                    )
                )
            ),
        }
        return aliases.get(raw, raw)

    @staticmethod
    def _atomic_write_text(path: Path, text: str) -> None:
        tmp_path = path.with_suffix(path.suffix + f".tmp.{os.getpid()}.{threading.get_ident()}")
        tmp_path.write_text(text, encoding="utf-8")
        os.replace(tmp_path, path)

    def dispatch_antigravity_task(
        self,
        user_prompt: str,
        model_name: Optional[str] = "auto_hybrid",
        effort: str = "xhigh",
        max_iterations: int = 3,
        force_full_iterations: bool = True,
        refine: bool = False,
        current_spec: Optional[BionicSpec] = None,
        reference_images: Optional[List[str]] = None,
        current_render_path: Optional[str] = None,
        critic_model: Optional[str] = None,
        critic_provider: Optional[str] = None,
        design_preferences: Optional[Dict[str, Any]] = None,
        task_type: str = "design",
        critic_context: Optional[Dict[str, Any]] = None,
        target_assistant: str = "antigravity",
    ) -> Dict[str, Any]:
        """Persist a rich task packet for Antigravity IDE / external AI assistants (OpenClaw, etc.)."""
        task_id = f"ag_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        target_name = str(target_assistant or "antigravity").strip() or "antigravity"
        packet_text = self.build_subscription_prompt_packet(
            user_prompt=user_prompt,
            current_spec=current_spec if refine else None,
            refine=refine,
            target_model=model_name,
            effort=effort,
            max_iterations=max_iterations,
            reference_images=reference_images,
            current_render_path=current_render_path,
            design_preferences=design_preferences,
        )
        task_payload = {
            "task_id": task_id,
            "task_type": task_type,
            "target_assistant": target_name,
            "status": "pending",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "created_epoch": time.time(),
            "prompt": user_prompt,
            "refine": refine,
            "target_model": model_name or "auto_hybrid",
            "critic_provider": critic_provider or "antigravity_mcp",
            "critic_model": critic_model or model_name or "auto_hybrid",
            "effort": effort,
            "max_iterations": int(max(1, min(8, max_iterations))),
            "force_full_iterations": bool(force_full_iterations),
            "design_preferences": dict(design_preferences) if design_preferences else None,
            "reference_images": list(reference_images or []),
            "reference_count": len(reference_images or []),
            "current_render_path": current_render_path,
            "current_spec": current_spec.model_dump() if ((refine or task_type == "critic_review") and current_spec is not None) else None,
            "critic_context": dict(critic_context) if critic_context else None,
            "prompt_packet": packet_text,
        }
        with self._task_lock:
            self._atomic_write_text(self.active_task_path, json.dumps(task_payload, indent=2, ensure_ascii=False))
            self._atomic_write_text(self.inbox_dir / "active_task.md", packet_text)
        return task_payload

    def get_pending_task(self) -> Optional[Dict[str, Any]]:
        with self._task_lock:
            if not self.active_task_path.exists():
                return None
            try:
                return json.loads(self.active_task_path.read_text(encoding="utf-8"))
            except Exception:
                return None

    def claim_pending_task(self, assistant_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Marks a 'pending' inbox task as 'in_progress' when picked up by an AI assistant."""
        with self._task_lock:
            task = self.get_pending_task()
            if not task:
                return None
            if task.get("status") == "pending":
                task["status"] = "in_progress"
                task["claimed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                task["claimed_epoch"] = time.time()
                if assistant_name and str(assistant_name).strip():
                    task["claimed_by"] = str(assistant_name).strip()
                self._atomic_write_text(self.active_task_path, json.dumps(task, indent=2, ensure_ascii=False))
            return task

    def complete_pending_task(
        self,
        status: str = "completed",
        notes: str = "",
        critic_review: Optional[Dict[str, Any]] = None,
        assistant_name: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._task_lock:
            task = self.get_pending_task()
            if not task:
                return None
            task["status"] = status
            task["completed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            task["completed_epoch"] = time.time()
            if assistant_name and str(assistant_name).strip():
                task["completed_by"] = str(assistant_name).strip()
            if notes:
                task["completion_notes"] = notes
            if critic_review is not None:
                task["critic_review"] = dict(critic_review)
            self._atomic_write_text(self.active_task_path, json.dumps(task, indent=2, ensure_ascii=False))
            return task

    def build_subscription_prompt_packet(
        self,
        user_prompt: str,
        current_spec: Optional[BionicSpec] = None,
        refine: bool = False,
        target_model: Optional[str] = None,
        effort: str = "high",
        max_iterations: int = 3,
        reference_images: Optional[List[str]] = None,
        current_render_path: Optional[str] = None,
        design_preferences: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Create a self-contained multimodal + iterative prompt packet for Antigravity, Claude, or Web Chats."""
        ctx = ""
        if refine and current_spec is not None:
            ctx = (
                f"\nTRYB MODYFIKACJI istniejącego projektu. ZACHOWAJ bezwzględnie tożsamość obiektu "
                f"(`project_name`, `bounding_box_mm`, `material`, `zones`, `strokes` oraz obciążenia), "
                f"chyba że użytkownik wyraźnie poprosi o ich zmianę — NIGDY nie podmieniaj modelu na inny obiekt lub preset.\n"
                f"Aktualny JSON `BionicSpec`:\n"
                f"{current_spec.model_dump_json(indent=2)}\n"
            )
        else:
            ctx = "\nTRYB NOWEGO PROJEKTU: zaprojektuj geometrię całkowicie od zera.\n"
            if imagination.bold(design_preferences):
                ctx += f"\n{imagination.first_words(guess_lang(user_prompt))}\n"

        pref_note = format_design_preferences_prompt(design_preferences, user_prompt=user_prompt)

        media_note = ""
        if reference_images or current_render_path:
            lines = ["\nPLIKI WIZUALNE DO ANALIZY (otwórz narzędziem do podglądu obrazów / vision):"]
            for idx, p in enumerate(reference_images or [], 1):
                lines.append(f"- Referencja użytkownika #{idx}: {p}")
            if current_render_path:
                lines.append(f"- Aktualny rzut 3D (4 widoki): {current_render_path}")
            media_note = "\n".join(lines) + "\n"

        workflow_note = (
            f"\nKONFIGURACJA PRACY ITERACYJNEJ:\n"
            f"- Docelowy model / strategia: {target_model or 'auto_hybrid'} | Poziom myślenia: {effort} | Liczba iteracji: {max_iterations}\n"
            f"- Jeśli pracujesz w Antigravity z MCP `biotopo-studio`: użyj podagentów (`pro` jako Architekt/Krytyk wizualny i `flash` do wywołań `biotopo_validate_spec` / `biotopo_run_stage`), "
            f"po każdym etapie wywołuj `biotopo_render_preview()`, oceniaj rzuty Przód/Bok/Góra/Izometria i poprawiaj model przez `biotopo_patch_spec` aż do osiągnięcia kryteriów!\n"
        )

        return (
            f"{SYSTEM_PROMPT}\n"
            f"{pref_note}"
            f"{ctx}"
            f"{media_note}"
            f"{workflow_note}\n"
            f"ZADANIE PROJEKTOWE UŻYTKOWNIKA:\n{user_prompt}\n\n"
            f"Odpowiedz wyłącznie czystym kodem JSON zgodnym ze schematem BionicSpec (lub wykonaj bezpośrednio w BioTop MCP)."
        )

    def prepare_subscription_packet(
        self,
        user_prompt: str,
        current_spec: Optional[BionicSpec] = None,
        refine: bool = False,
    ) -> str:
        """Backwards-compatible alias for `build_subscription_prompt_packet`."""
        return self.build_subscription_prompt_packet(user_prompt, current_spec=current_spec, refine=refine)

    @staticmethod
    def _encode_image_b64(path_str: str, max_dim: int = 896) -> Optional[Tuple[str, str]]:
        """Load local image as compact RGB PNG base64 for multimodal LLM APIs."""
        try:
            from io import BytesIO
            from PIL import Image

            p = Path(path_str)
            if not p.exists():
                return None
            with Image.open(p) as img:
                rgb = img.convert("RGB")
                if max(rgb.size) > max_dim:
                    rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                buf = BytesIO()
                rgb.save(buf, format="PNG", optimize=True)
                return "image/png", base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception:
            return None

    def call_model(
        self,
        prompt: str,
        provider: str,
        model_name: Optional[str] = None,
        effort: str = "high",
        image_paths: Optional[List[str]] = None,
        json_mode: bool = False,
        system_prompt: Optional[str] = None,
        timeout_sec: float = 120.0,
    ) -> str:
        """Unified completion dispatcher supporting model choice, effort/thinking & multimodal image paths."""
        norm_prov = self._normalize_provider(provider)
        eff = effort if effort in EFFORT_LEVELS else "high"
        # Callers pass short legacy limits (60-150 s); strong models need longer, see recommended_timeout_sec().
        # Full floor for high/xhigh/max effort; short repair/helper calls (low/medium) get half of it.
        _rec = recommended_timeout_sec(norm_prov, model_name, eff)
        timeout_sec = max(float(timeout_sec), _rec if eff in ("high", "xhigh", "max") else 0.5 * _rec)
        full_prompt = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        imgs = [p for p in (image_paths or []) if p and Path(p).exists()]

        if norm_prov == "ollama_local":
            model = model_name or "qwen3:4b-instruct-2507-q4_K_M"
            return self._call_ollama(full_prompt, model, effort=eff, image_paths=imgs, json_mode=json_mode, timeout_sec=timeout_sec)

        if norm_prov == "claude_cli":
            if not self.claude_bin:
                self.refresh_binaries()
            if not self.claude_bin:
                raise RuntimeError("Nie znaleziono binarnego pliku `claude`.")
            model = (model_name or "sonnet").strip()
            # The AI designs, it does not walk the disk: without tools it answers at once; with them it read the source of the program for 10-15 minutes.
            cmd = [self.claude_bin, "-p", "--tools=Read" if imgs else "--tools=", "--strict-mcp-config", "--output-format=json"]       # as JSON, because the plain text does not say that a filter cut it off
            if model and model != "default":
                cmd.extend(["--model", model])
            if eff in ("low", "medium", "high", "xhigh", "max"):
                cmd.extend(["--effort", eff])
            if system_prompt:
                cmd.extend(["--append-system-prompt", system_prompt])
            if imgs:
                raw_dirs = list(dict.fromkeys(str(Path(p).resolve().parent) for p in imgs))
                render_dirs = [d for d in raw_dirs if "renders" in Path(d).parts or "outputs" in Path(d).parts]
                other_dirs = [d for d in raw_dirs if d not in render_dirs]
                for d in render_dirs + other_dirs:
                    cmd.extend(["--add-dir", d])
                cmd.extend(["--allowedTools", "Read"])
                img_list = "\n".join(f"- {Path(p).resolve()}" for p in imgs)
                prompt_with_imgs = (
                    f"MASZ ZAŁĄCZONE OBRAZY/KLATKI REFERENCYJNE ORAZ/LUB PODGLĄDY 3D NA DYSKU — PRZECZYTAJ JE NARZĘDZIEM Read ZANIM ODPOWIESZ:\n"
                    f"{img_list}\n\n{prompt}"
                )
            else:
                prompt_with_imgs = prompt
            prompt_with_imgs = alone(prompt_with_imgs)
            try:
                return claude_answer(self._call_cli(cmd, timeout_sec=max(90.0, timeout_sec), stdin_text=prompt_with_imgs))
            except RuntimeError as exc:
                if "unknown option" not in str(exc) and "argument missing" not in str(exc):
                    raise
                old = cmd[:2] + cmd[5:]                    # an older Claude Code without these switches
                return self._call_cli(old, timeout_sec=max(90.0, timeout_sec), stdin_text=prompt_with_imgs)

        if norm_prov == "codex_cli":
            if not self.codex_bin:
                self.refresh_binaries()
            if not self.codex_bin:
                raise RuntimeError(
                    "Nie znaleziono OpenAI Codex CLI (`codex`). Zainstaluj `npm i -g @openai/codex` i zaloguj się abonamentem `codex login`."
                )
            return self._call_codex_cli(full_prompt, model=model_name, image_paths=imgs, timeout_sec=max(90.0, timeout_sec))

        if norm_prov == "grok_bridge":
            return self._call_grok_bridge(full_prompt, timeout_sec=max(90.0, timeout_sec))

        if norm_prov == "grok_api":
            model = model_name or os.getenv("XAI_MODEL", "grok-4")
            return self._call_grok_api(prompt, system_prompt=system_prompt, model=model, effort=eff, image_paths=imgs, json_mode=json_mode, timeout_sec=timeout_sec)

        if norm_prov == "claude_api":
            model = model_name or os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
            return self._call_anthropic_api(full_prompt, model=model, effort=eff, image_paths=imgs, timeout_sec=timeout_sec)

        if norm_prov == "gemini_api":
            model = model_name or os.getenv("GEMINI_MODEL", "gemini-4-carbon")
            return self._call_gemini_api(full_prompt, model=model, effort=eff, image_paths=imgs, json_mode=json_mode, timeout_sec=timeout_sec)

        if norm_prov == "openai_api":
            model = model_name or os.getenv("OPENAI_MODEL", "gpt-6.2-sol")
            return self._call_openai_api(prompt, system_prompt=system_prompt, model=model, effort=eff, image_paths=imgs, json_mode=json_mode, timeout_sec=timeout_sec)

        if norm_prov == "gemini_cli":
            if not self.gemini_bin or not self._is_gemini_api_or_vertex():
                raise RuntimeError(
                    "Gemini CLI przez OAuth konsumenckie jest wyłączone ze względu na regulamin Google. "
                    "Użyj Antigravity MCP, Claude Code CLI, Ollama lub ustaw GEMINI_API_KEY."
                )
            model = model_name or "gemini-3.8-flash"
            cmd = [self.gemini_bin]
            if model:
                cmd.extend(["-m", model])
            cmd.extend(["-p", full_prompt])
            return self._call_cli(cmd, timeout_sec=max(90.0, timeout_sec))

        if norm_prov == "antigravity_mcp":
            if self._has_antigravity_sdk():
                return self._call_antigravity_sdk(prompt, system_prompt=system_prompt, model_name=model_name)
            if self.agy_bin:
                cmd = [self.agy_bin]
                if model_name and model_name != "auto_hybrid":
                    cmd.extend(["--model", model_name])
                if eff in ("low", "medium", "high", "max"):
                    cmd.extend(["--effort", eff])
                cmd.extend(["-p", full_prompt])
                return self._call_cli(cmd, timeout_sec=max(120.0, timeout_sec))
            raise RuntimeError("ANTIGRAVITY_INBOX_ONLY")

        raise RuntimeError(f"Nieznany dostawca AI: {provider}")

    def force_task(self, user_prompt: str, provider: str, model_name: Optional[str] = None) -> Optional[Any]:
        """What a request has to hold, where it may rest and what stays free, listed by the model; None when there are no loads (a vase, a sculpture)."""
        from biotopo.engine.force_sketch import SketchTask, read_task, task_prompt

        raw = self.call_model(prompt=task_prompt(user_prompt), provider=provider, model_name=model_name, effort="low", json_mode=True, timeout_sec=recommended_timeout_sec(provider, model_name, "low"))
        data = read_task(raw)
        return SketchTask.model_validate(data) if data.get("surfaces") or data.get("loads") else None

    def generate_spec(
        self,
        user_prompt: str,
        provider: str = "heuristic_bionic",
        model_name: Optional[str] = None,
        current_spec: Optional[BionicSpec] = None,
        refine: bool = False,
        effort: str = "high",
        image_paths: Optional[List[str]] = None,
        design_preferences: Optional[Dict[str, Any]] = None,
    ) -> Tuple[BionicSpec, str, Optional[str]]:
        """Generate or refine a BionicSpec; `design_preferences["forces"]` (see `plan_forces`) end up in a new project whoever designed it."""
        from biotopo.plan_forces import settle

        spec, used, warning = self._generate_spec(user_prompt, provider, model_name, current_spec, refine, effort, image_paths, design_preferences)
        before = current_spec if refine else None
        return settle(spec, None if before is not None else (design_preferences or {}).get("forces"), before, self.asker(provider, model_name)), used, warning

    def asker(self, provider: str, model_name: Optional[str]) -> Optional[Callable[[str], str]]:
        """A short question to the same model with a JSON answer; None when there is no model to ask."""
        norm = self._normalize_provider(provider)
        if norm in ("heuristic_bionic", "antigravity_mcp"):
            return None
        return lambda prompt: self.call_model(prompt=prompt, provider=norm, model_name=model_name, effort="low", json_mode=True, timeout_sec=recommended_timeout_sec(norm, model_name, "low"))

    def _generate_spec(
        self,
        user_prompt: str,
        provider: str = "heuristic_bionic",
        model_name: Optional[str] = None,
        current_spec: Optional[BionicSpec] = None,
        refine: bool = False,
        effort: str = "high",
        image_paths: Optional[List[str]] = None,
        design_preferences: Optional[Dict[str, Any]] = None,
    ) -> Tuple[BionicSpec, str, Optional[str]]:
        """One answer of the model, with automatic JSON-repair retry before fallback."""
        norm_prov = self._normalize_provider(provider)
        if norm_prov == "heuristic_bionic":
            spec = self._synthesize_bionic_spec(
                user_prompt,
                current_spec if refine else None,
                design_preferences=design_preferences,
            )
            return spec, "Syntezator Bioniczny (Offline)", None

        if refine and current_spec is not None and current_spec.design_priorities and "priorities" not in (design_preferences or {}):
            design_preferences = {**(design_preferences or {}), "priorities": list(current_spec.design_priorities)}
        full_prompt = self.build_subscription_prompt_packet(
            user_prompt,
            current_spec,
            refine=refine,
            target_model=model_name,
            effort=effort,
            reference_images=image_paths,
            design_preferences=design_preferences,
        )
        raw_text: Optional[str] = None
        used_label = f"{norm_prov}:{model_name or 'default'} ({effort})"
        warning_msg: Optional[str] = None

        def ask(how: str) -> str:
            return self.call_model(prompt=full_prompt, provider=norm_prov, model_name=model_name, effort=how, image_paths=image_paths, json_mode=True, timeout_sec=recommended_timeout_sec(norm_prov, model_name, how))

        try:
            try:
                raw_text = ask(effort)
            except subprocess.TimeoutExpired:
                if effort not in ("high", "xhigh", "max"):
                    raise
                raw_text = ask("medium")                   # long thinking did not end: a design thought out for less time instead of none
                used_label = f"{norm_prov}:{model_name or 'default'} (medium)"
        except Exception as exc:
            if str(exc) == "ANTIGRAVITY_INBOX_ONLY":
                task = self.dispatch_antigravity_task(
                    user_prompt=user_prompt,
                    model_name=model_name,
                    effort=effort,
                    refine=refine,
                    current_spec=current_spec,
                    reference_images=image_paths,
                    design_preferences=design_preferences,
                )
                spec = (
                    current_spec.model_copy(deep=True)
                    if (refine and current_spec)
                    else self._synthesize_bionic_spec(user_prompt, None, design_preferences=design_preferences, any_thing=True)
                )
                spec = apply_design_preferences(spec, design_preferences)
                warn = (
                    f"Zadanie '{task['task_id']}' zapisane w skrzynce Antigravity MCP ({task['target_model']}, effort={effort}). "
                    f"Aby wykonał je natywny agent Antigravity, napisz w czacie Antigravity: "
                    f"'Pobierz i wykonaj pending task z biotopo-studio'."
                )
                return spec, f"Antigravity Inbox ({task['target_model']})", warn
            warning_msg = (
                f"⛔ To NIE jest wynik modelu {model_name or norm_prov}: model nie odpowiedział "
                f"(limit {recommended_timeout_sec(norm_prov, model_name, effort):.0f} s albo błąd), wstawiono szablon offline. "
                f"Szczegóły: {_format_provider_error(exc)}"
            )
            used_label = f"{norm_prov} -> Syntezator"

        if raw_text and raw_text.strip():
            parsed, err = self.extract_json_spec_with_error(raw_text)
            if parsed is not None:
                parsed.design_priorities = list(current_spec.design_priorities) if refine and current_spec is not None else []       # the user's choice, never the model's
                parsed.design_choices = list(current_spec.design_choices) if refine and current_spec is not None else []
                out, said = mend_ai_form(apply_design_preferences(parsed, design_preferences), user_prompt, design_preferences)
                return out, used_label, None if said is None else said[0]

            # One focused self-repair attempt instead of throwing away the LLM's work!
            try:
                repair_prompt = (
                    f"Poprzednia odpowiedź JSON miała błąd walidacji BionicSpec:\n{err}\n\n"
                    f"Popraw ją i zwróć WYŁĄCZNIE poprawny obiekt JSON (pamiętaj o środku układu (0,0,0) i strefach). "
                    f"Zmień tylko to, co wskazuje błąd. Cała poprzednia odpowiedź:\n{raw_text[:120000]}"
                )
                repaired_raw = self.call_model(
                    prompt=repair_prompt,
                    provider=norm_prov,
                    model_name=model_name,
                    effort="medium",
                    json_mode=True,
                    timeout_sec=max(90.0, 0.5 * recommended_timeout_sec(norm_prov, model_name, effort)),
                )
                parsed2, err2 = self.extract_json_spec_with_error(repaired_raw)
                if parsed2 is not None:
                    return (
                        mend_ai_form(apply_design_preferences(parsed2, design_preferences), user_prompt, design_preferences)[0],
                        used_label,
                        "JSON naprawiony automatycznie w drugim przebiegu.",
                    )
                err = err2
            except Exception:
                pass

            warning_msg = f"⛔ To NIE jest wynik modelu {model_name or norm_prov}: odpowiedź nie dała się wczytać jako BionicSpec, wstawiono szablon offline. Szczegóły: {err}"
            used_label = f"{norm_prov} -> Syntezator"
        elif warning_msg is None:
            warning_msg = f"⛔ To NIE jest wynik modelu {model_name or norm_prov}: pusta odpowiedź, wstawiono szablon offline."
            used_label = f"{norm_prov} -> Syntezator"

        spec = self._synthesize_bionic_spec(
            user_prompt,
            current_spec if refine else None,
            design_preferences=design_preferences,
            any_thing=True,                                       # the warning says that this is not the answer of the model
        )
        return spec, used_label, warning_msg

    def _call_antigravity_sdk(self, prompt: str, system_prompt: Optional[str] = None, model_name: Optional[str] = None) -> str:
        """Invoke installed google.antigravity Python SDK cleanly when present."""
        import asyncio
        from google.antigravity import Agent, LocalAgentConfig

        async def _run() -> str:
            kwargs: Dict[str, Any] = {
                "system_instructions": system_prompt or SYSTEM_PROMPT,
            }
            if model_name and model_name not in ("auto_hybrid", "default"):
                kwargs["model"] = model_name
            cfg = LocalAgentConfig(**kwargs)
            chunks: List[str] = []
            async with Agent(cfg) as agent:
                resp = await agent.chat(prompt)
                async for tok in resp:
                    chunks.append(str(tok))
            return "".join(chunks)

        return asyncio.run(_run())

    def _call_ollama(
        self,
        prompt: str,
        model: str,
        effort: str = "high",
        image_paths: Optional[List[str]] = None,
        json_mode: bool = False,
        timeout_sec: float = 120.0,
    ) -> str:
        num_predict = 2400 if effort == "low" else (4096 if effort == "medium" else 8192)
        num_ctx = 8192 if effort in ("low", "medium") else 16384
        payload: Dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.2, "num_predict": num_predict, "num_ctx": num_ctx},
        }
        if json_mode:
            payload["format"] = "json"
        if image_paths and self._is_vision_ollama(model):
            encoded = [self._encode_image_b64(p) for p in image_paths[:4]]
            b64_list = [e[1] for e in encoded if e is not None]
            if b64_list:
                payload["images"] = b64_list

        resp = httpx.post(
            "http://127.0.0.1:11434/api/generate",
            json=payload,
            timeout=max(timeout_sec, 95.0 if effort in ("high", "xhigh", "max") else 65.0),
        )
        resp.raise_for_status()
        return resp.json().get("response", "")

    def signed_in(self, provider: str, fresh: bool = False) -> Optional[bool]:
        """Whether the program of a subscription is signed in; None: it does not say. Asks the program itself (no model is called) and passes on only yes or no."""
        binary = {"claude_cli": self.claude_bin, "codex_cli": self.codex_bin}.get(provider)
        if not binary:
            return None
        at, known = _SIGNED_IN.get((provider, binary), (0.0, None))
        if not fresh and at and time.monotonic() - at < 60:
            return known
        said: Optional[bool] = None
        env = {k: v for k, v in os.environ.items() if k not in _PAID_KEYS}                  # a paid key is not an account
        try:
            r = subprocess.run([binary, *(("auth", "status") if provider == "claude_cli" else ("login", "status"))], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8, env={**env, "NO_COLOR": "1"})
            if provider == "claude_cli":
                told = json.loads(r.stdout).get("loggedIn")
                said = told if isinstance(told, bool) else None
            else:
                words = f"{r.stdout} {r.stderr}".lower()
                said = False if "not logged in" in words else True if r.returncode == 0 and "logged in" in words else None
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            said = None
        _SIGNED_IN[(provider, binary)] = (time.monotonic(), said)
        return said

    def _cli_env(self, binary: str) -> Dict[str, str]:
        """Claude Code and Codex work on the account of the user: a key saved for the API would quietly make them charge for tokens."""
        env = {**os.environ, "NO_COLOR": "1"}
        for provider, own, key in (("claude_cli", self.claude_bin, "ANTHROPIC_API_KEY"), ("codex_cli", self.codex_bin, "OPENAI_API_KEY")):
            if own and binary == own and env.get(key) and self.signed_in(provider):
                env.pop(key)
        return env

    def _call_cli(self, cmd: List[str], timeout_sec: float = 120.0, stdin_text: Optional[str] = None) -> str:
        with tempfile.TemporaryDirectory(prefix="biotop_ai_") as empty:       # nothing of the program or of the user lies there
            proc = subprocess.run(
                cmd,
                input=stdin_text,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                env=self._cli_env(cmd[0]),
                cwd=empty,
            )
        if proc.returncode != 0:
            claude_answer(proc.stdout)                                     # a report with its own reason comes before the bare code
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip()[:400] or f"CLI exit code {proc.returncode}")
        return proc.stdout

    def _call_anthropic_api(
        self,
        prompt: str,
        model: Optional[str] = None,
        effort: str = "high",
        image_paths: Optional[List[str]] = None,
        timeout_sec: float = 90.0,
    ) -> str:
        anthropic_key = os.getenv("ANTHROPIC_API_KEY")
        if not anthropic_key:
            raise RuntimeError("Brak zmiennej środowiskowej ANTHROPIC_API_KEY.")
        chosen_model = model or os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")

        content_blocks: List[Dict[str, Any]] = []
        for p in (image_paths or [])[:4]:
            enc = self._encode_image_b64(p)
            if enc:
                mime, b64 = enc
                content_blocks.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}})
        content_blocks.append({"type": "text", "text": prompt})

        think_budgets = {"high": 4096, "xhigh": 8192, "max": 12288}
        body: Dict[str, Any] = {
            "model": chosen_model,
            "max_tokens": 8192,
            "temperature": 0.2,
            "messages": [{"role": "user", "content": content_blocks}],
        }
        if effort in think_budgets and ("haiku" not in chosen_model.lower()):
            budget = think_budgets[effort]
            body["max_tokens"] = budget + 6144
            body["temperature"] = 1.0
            body["thinking"] = {"type": "enabled", "budget_tokens": budget}

        headers = {
            "x-api-key": anthropic_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        resp = httpx.post("https://api.anthropic.com/v1/messages", headers=headers, json=body, timeout=timeout_sec)
        if resp.status_code == 400 and "thinking" in body:
            body.pop("thinking", None)
            body["temperature"] = 0.2
            body["max_tokens"] = 6144
            resp = httpx.post("https://api.anthropic.com/v1/messages", headers=headers, json=body, timeout=timeout_sec)
        resp.raise_for_status()
        _not_cut_off(resp.json().get("stop_reason"), resp.json().get("stop_details"))
        blocks = resp.json().get("content", [])
        return "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")

    def _call_gemini_api(
        self,
        prompt: str,
        model: Optional[str] = None,
        effort: str = "high",
        image_paths: Optional[List[str]] = None,
        json_mode: bool = False,
        timeout_sec: float = 90.0,
    ) -> str:
        gemini_key = os.getenv("GEMINI_API_KEY")
        if not gemini_key:
            raise RuntimeError("Brak zmiennej środowiskowej GEMINI_API_KEY.")
        chosen_model = model or os.getenv("GEMINI_MODEL", "gemini-4-carbon")
        parts: List[Dict[str, Any]] = []
        for p in (image_paths or [])[:4]:
            enc = self._encode_image_b64(p)
            if enc:
                mime, b64 = enc
                parts.append({"inlineData": {"mimeType": mime, "data": b64}})
        parts.append({"text": prompt})

        gen_cfg: Dict[str, Any] = {"temperature": 0.25, "maxOutputTokens": 8192}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        if "2.5" in chosen_model or "3." in chosen_model or "4" in chosen_model:
            tb = {"low": 0, "medium": 2048, "high": 6144, "xhigh": 12288, "max": 16384}.get(effort, 4096)
            if tb > 0:
                gen_cfg["thinkingConfig"] = {"thinkingBudget": tb}

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{chosen_model}:generateContent"
        headers = {"x-goog-api-key": gemini_key, "Content-Type": "application/json"}
        resp = httpx.post(url, headers=headers, json={"contents": [{"parts": parts}], "generationConfig": gen_cfg}, timeout=timeout_sec)
        if resp.status_code == 400 and "thinkingConfig" in gen_cfg:
            gen_cfg.pop("thinkingConfig", None)
            resp = httpx.post(url, headers=headers, json={"contents": [{"parts": parts}], "generationConfig": gen_cfg}, timeout=timeout_sec)
        resp.raise_for_status()
        cands = resp.json().get("candidates", [])
        _not_cut_off((resp.json().get("promptFeedback") or {}).get("blockReason") or (cands[0].get("finishReason") if cands else None))
        if not cands:
            raise RuntimeError("Gemini API zwróciło pustą listę kandydatów.")
        res_parts = cands[0].get("content", {}).get("parts", [])
        return "".join(p.get("text", "") for p in res_parts if isinstance(p, dict) and not p.get("thought"))

    def _call_openai_api(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        model: Optional[str] = None,
        effort: str = "high",
        image_paths: Optional[List[str]] = None,
        json_mode: bool = False,
        timeout_sec: float = 90.0,
    ) -> str:
        openai_key = os.getenv("OPENAI_API_KEY")
        if not openai_key:
            raise RuntimeError("Brak zmiennej środowiskowej OPENAI_API_KEY.")
        chosen_model = model or os.getenv("OPENAI_MODEL", "gpt-6.2-sol")
        user_content: Any
        if image_paths:
            blocks: List[Dict[str, Any]] = []
            for p in image_paths[:4]:
                enc = self._encode_image_b64(p)
                if enc:
                    mime, b64 = enc
                    blocks.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
            blocks.append({"type": "text", "text": prompt})
            user_content = blocks
        else:
            user_content = prompt

        messages: List[Dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_content})

        body: Dict[str, Any] = {"model": chosen_model, "messages": messages}
        is_reasoning = chosen_model.startswith(("o1", "o3", "o4", "gpt-6.2", "gpt-6.1"))
        if is_reasoning:
            body["reasoning_effort"] = "high" if effort in ("high", "xhigh", "max") else effort
            if json_mode and chosen_model.startswith("gpt-6"):
                body["response_format"] = {"type": "json_object"}
        else:
            body["temperature"] = 0.2
            if json_mode:
                body["response_format"] = {"type": "json_object"}

        headers = {"Authorization": f"Bearer {openai_key}", "Content-Type": "application/json"}
        resp = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers=headers,
            json=body,
            timeout=timeout_sec,
        )
        if resp.status_code == 400 and "reasoning_effort" in body:
            body.pop("reasoning_effort", None)
            body["temperature"] = 0.2
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers=headers,
                json=body,
                timeout=timeout_sec,
            )
        resp.raise_for_status()
        choice = resp.json()["choices"][0]
        _not_cut_off("content_filter" if choice["message"].get("refusal") else choice.get("finish_reason"))
        return choice["message"]["content"]

    def _call_codex_cli(
        self,
        prompt: str,
        model: Optional[str] = None,
        image_paths: Optional[List[str]] = None,
        timeout_sec: float = 180.0,
    ) -> str:
        """Run OpenAI Codex CLI (`codex exec`) non-interactively using ChatGPT subscription auth."""
        if not self.codex_bin:
            raise RuntimeError("Nie znaleziono binarki `codex`.")
        chosen_model = (model or "").strip()
        with tempfile.NamedTemporaryFile(prefix="biotop_codex_", suffix=".txt", delete=False) as tf:
            out_path = tf.name
        try:
            cmd = [self.codex_bin, "exec", "--skip-git-repo-check", "-o", out_path]
            if chosen_model and chosen_model != "default":
                cmd.extend(["--model", chosen_model])
            for img in (image_paths or [])[:4]:
                cmd.extend(["-i", img])
            cmd.append("-")
            stdout = self._call_cli(cmd, timeout_sec=timeout_sec, stdin_text=prompt)
            try:
                out_text = Path(out_path).read_text(encoding="utf-8").strip()
                if out_text:
                    return out_text
            except OSError:
                pass
            return stdout
        finally:
            try:
                Path(out_path).unlink(missing_ok=True)
            except OSError:
                pass

    def _call_grok_bridge(self, prompt: str, timeout_sec: float = 180.0) -> str:
        """Submit a task to the Grok Bot file bridge (`grok_bridge_cli bridge send`) and poll outbox/archive."""
        from biotopo.ai.param_assistant import (
            _bridge_dir,
            _find_grok_result_file,
            extract_json_object,
            grok_bridge_status,
        )

        st = grok_bridge_status()
        if not st.get("available") or not st.get("binary"):
            raise RuntimeError(str(st.get("note_pl") or "Most Grok Bot jest niedostępny."))

        proc = subprocess.run(
            [
                st["binary"],
                "bridge",
                "send",
                prompt,
                "--details",
                json.dumps({"source": "biotopo_router"}, ensure_ascii=False),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            err = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
            raise RuntimeError(f"grok_bridge_cli bridge send failed: {err}")

        parsed = extract_json_object(proc.stdout)
        req_id = str((parsed or {}).get("id") or "").strip()
        if not req_id:
            raise RuntimeError(f"Nie udało się odczytać ID zlecenia z grok_bridge_cli: {proc.stdout[:200]}")

        bdir = _bridge_dir()
        deadline = time.monotonic() + max(30.0, float(timeout_sec))
        while time.monotonic() < deadline:
            res_file = _find_grok_result_file(bdir, req_id)
            if res_file is not None:
                data = json.loads(res_file.read_text(encoding="utf-8"))
                status = str(data.get("status") or "").lower()
                if status in ("error", "blocked"):
                    raise RuntimeError(str(data.get("error") or data.get("summary") or f"Grok Bot status: {status}"))
                raw_result = data.get("result")
                if isinstance(raw_result, dict):
                    return json.dumps(raw_result, ensure_ascii=False)
                if isinstance(raw_result, str) and raw_result.strip():
                    return raw_result
                fallback = str(data.get("summary") or data.get("note") or "").strip()
                if fallback:
                    return fallback
                raise RuntimeError("Grok Bot zwrócił pustą odpowiedź.")
            time.sleep(1.0)
        raise RuntimeError(f"Przekroczono limit czasu oczekiwania na odpowiedź Grok Bot ({int(timeout_sec)} s).")

    def _call_grok_api(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        model: Optional[str] = None,
        effort: str = "high",
        image_paths: Optional[List[str]] = None,
        json_mode: bool = False,
        timeout_sec: float = 120.0,
    ) -> str:
        """Call SuperGrok / xAI OpenAI-compatible API endpoint using XAI_API_KEY."""
        xai_key = os.getenv("XAI_API_KEY")
        if not xai_key:
            raise RuntimeError("Brak zmiennej środowiskowej XAI_API_KEY.")
        chosen_model = model or os.getenv("XAI_MODEL", "grok-4")
        base_url = os.getenv("XAI_BASE_URL", "https://api.x.ai/v1/chat/completions").strip() or "https://api.x.ai/v1/chat/completions"

        user_content: Any
        if image_paths:
            blocks: List[Dict[str, Any]] = []
            for p in image_paths[:4]:
                enc = self._encode_image_b64(p)
                if enc:
                    mime, b64 = enc
                    blocks.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
            blocks.append({"type": "text", "text": prompt})
            user_content = blocks
        else:
            user_content = prompt

        messages: List[Dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_content})

        body: Dict[str, Any] = {"model": chosen_model, "messages": messages, "temperature": 0.2}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if "mini" in chosen_model or "3" in chosen_model or "4" in chosen_model:
            if effort in ("low", "medium", "high"):
                body["reasoning_effort"] = effort

        headers = {"Authorization": f"Bearer {xai_key}", "Content-Type": "application/json"}
        resp = httpx.post(base_url, headers=headers, json=body, timeout=timeout_sec)
        if resp.status_code == 400 and "reasoning_effort" in body:
            body.pop("reasoning_effort", None)
            resp = httpx.post(base_url, headers=headers, json=body, timeout=timeout_sec)
        resp.raise_for_status()
        choice = resp.json()["choices"][0]
        _not_cut_off("content_filter" if choice["message"].get("refusal") else choice.get("finish_reason"))
        return choice["message"]["content"]

    @staticmethod
    def extract_json_spec_with_error(text: str) -> Tuple[Optional[BionicSpec], Optional[str]]:
        """Extract and validate BionicSpec JSON from LLM output, returning error message on failure."""
        cleaned = (text or "").strip()
        if not cleaned:
            return None, "Niepoprawna składnia JSON: pusta odpowiedź modelu."

        candidates = [
            blk.strip()
            for blk in re.findall(r"```(?:json)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
            if blk.strip()
        ]
        if not candidates:
            candidates = [cleaned]

        decoder = json.JSONDecoder()

        def _try_candidate(raw_str: str) -> Tuple[Optional[BionicSpec], Optional[str]]:
            objs: List[Any] = []
            syntax_err: Optional[str] = None
            try:
                objs.append(json.loads(raw_str))
            except Exception as exc:
                err_msg = f"Niepoprawna składnia JSON: {exc}"
                open_n, close_n = raw_str.count("{"), raw_str.count("}")
                if open_n > close_n:
                    err_msg += f" — JSON wygląda na ucięty (brakuje {open_n - close_n} nawiasów zamykających `}}`); poproś czat o całą odpowiedź"
                syntax_err = err_msg
                pos = 0
                while True:
                    idx = raw_str.find("{", pos)
                    if idx == -1:
                        break
                    try:
                        obj, end_idx = decoder.raw_decode(raw_str, idx)
                        if isinstance(obj, dict):
                            objs.append(obj)
                        pos = max(idx + 1, end_idx)
                    except Exception:
                        pos = idx + 1
                if not objs:
                    return None, err_msg

            local_err: Optional[str] = None
            for data in objs:
                try:
                    data, _norm_notes = normalize_chat_spec_dict(data)
                    try:
                        spec = BionicSpec.model_validate(data)
                    except ValidationError as exc:
                        data, near = pull_into_range(data, exc)
                        if not near:
                            raise
                        spec = BionicSpec.model_validate(data)
                        _norm_notes = [*_norm_notes, *near]
                    if _norm_notes:
                        note = "Import z czatu: " + "; ".join(_norm_notes)
                        spec.ai_reasoning = (f"{spec.ai_reasoning} | {note}" if spec.ai_reasoning else note)
                    if len(spec.zones) < 1 and len(spec.strokes) < 1:
                        local_err = "Specyfikacja nie zawiera ani jednej strefy (`zones`), ani jednej krzywej (`strokes`)."
                        continue
                    return spec, None
                except Exception as exc:
                    local_err = f"Błąd walidacji Pydantic BionicSpec: {exc}"
            if syntax_err:
                return None, syntax_err if not local_err else f"{syntax_err}. Fragmenty: {local_err}"
            return None, local_err

        last_err: Optional[str] = None
        for cand in reversed(candidates):
            spec, err = _try_candidate(cand)
            if spec is not None:
                return spec, None
            if err:
                last_err = err

        if candidates != [cleaned]:
            spec, err = _try_candidate(cleaned)
            if spec is not None:
                return spec, None
            if err and not last_err:
                last_err = err

        return None, last_err or "Nie znaleziono obiektu JSON BionicSpec."

    @staticmethod
    def extract_json_spec(text: str) -> Optional[BionicSpec]:
        spec, _err = AIRouter.extract_json_spec_with_error(text)
        return spec

    def _synthesize_bionic_spec(
        self,
        prompt: str,
        current_spec: Optional[BionicSpec] = None,
        design_preferences: Optional[Dict[str, Any]] = None,
        any_thing: bool = False,
    ) -> BionicSpec:
        """Rule-based biomimetic parser supporting Character-First prefs, stress/SF keywords & 3D presets.

        A new thing that no pattern fits raises `NotWithoutAI`; `any_thing`: a stand-in that the caller itself calls a stand-in."""
        p_low = prompt.lower()
        has_existing_geometry = current_spec is not None and bool(current_spec.zones or current_spec.strokes)

        if has_existing_geometry:
            base = current_spec.model_copy(deep=True)
        elif any(k in p_low for k in ["wazon", "kielich", "vase", "chalice", "vessel", "flakon", "puchar"]):
            base = BionicSpec(
                project_name="Bioniczny Wazon / Kielich",
                description="Bioniczny wazon kielichowy o falującym profilu i lekkiej strukturze wewnętrznej.",
                bounding_box_mm=(96.0, 96.0, 160.0),
                zones=[
                    FunctionalZone(
                        name="base_foot",
                        role="ground_contact",
                        shape="cylinder",
                        center=(0.0, 0.0, -72.0),
                        radius=30.0,
                        height=14.0,
                        axis="z",
                    ),
                    FunctionalZone(
                        name="rim_crown",
                        role="load",
                        shape="cylinder",
                        center=(0.0, 0.0, 70.0),
                        radius=36.0,
                        height=12.0,
                        axis="z",
                        force_vector=(0.0, 0.0, -45.0),
                    ),
                    FunctionalZone(
                        name="interior_cavity",
                        role="keep_out",
                        shape="cylinder",
                        center=(0.0, 0.0, -4.0),
                        radius=20.0,
                        height=100.0,
                        axis="z",
                    ),
                ],
                strokes=[
                    OrganicStroke(
                        name="vessel_rib_1",
                        kind="spine",
                        points=[(28.0, 0.0, -68.0), (38.0, 6.0, -20.0), (24.0, 4.0, 26.0), (36.0, 0.0, 70.0)],
                        radius_start=6.5,
                        radius_end=5.0,
                    ),
                    OrganicStroke(
                        name="vessel_rib_2",
                        kind="spine",
                        points=[(-28.0, 0.0, -68.0), (-38.0, -6.0, -20.0), (-24.0, -4.0, 26.0), (-36.0, 0.0, 70.0)],
                        radius_start=6.5,
                        radius_end=5.0,
                    ),
                    OrganicStroke(
                        name="vessel_rib_3",
                        kind="spine",
                        points=[(0.0, 28.0, -68.0), (-6.0, 38.0, -20.0), (4.0, 24.0, 26.0), (0.0, 36.0, 70.0)],
                        radius_start=6.5,
                        radius_end=5.0,
                    ),
                    OrganicStroke(
                        name="vessel_rib_4",
                        kind="spine",
                        points=[(0.0, -28.0, -68.0), (6.0, -38.0, -20.0), (-4.0, -24.0, 26.0), (0.0, -36.0, 70.0)],
                        radius_start=6.5,
                        radius_end=5.0,
                    ),
                    OrganicStroke(
                        name="vessel_waist_ring",
                        kind="ring",
                        points=[(25.0, 0.0, 24.0), (0.0, 25.0, 24.0), (-25.0, 0.0, 24.0), (0.0, -25.0, 24.0), (25.0, 0.0, 24.0)],
                        radius_start=5.5,
                        radius_end=5.5,
                    ),
                ],
                bionic=BionicParameters(
                    archetype="organic_sculpt",
                    construction_mode="exoskeleton_ribs",
                    bio_pattern="nautilus_spiral",
                    spatial_freedom=0.45,
                    bionic_flair=0.72,
                    volume_fraction=0.34,
                    cortical_shell_mm=2.4,
                    trabecular_scale_mm=8.5,
                    trabecular_porosity=0.45,
                    organic_blend_radius=9.0,
                    flat_base_cut=True,
                ),
                material="pla",
                print_material="pla",
                loads=LoadSettings(include_self_weight=True, live_load_mass_kg=0.5),
                optimizer=OptimizerSettings(method="sko_tree", target_safety_factor=2.0),
            )
        elif any(k in p_low for k in ["podstawk", "uchwyt", "telefon", "holder", "cradle", "phone stand", "coaster"]):
            base = BionicSpec(
                project_name="Geometryczna Podstawka / Uchwyt",
                description="Ergonomiczna podstawka / uchwyt z płaską podstawą i żebrowanym wspornikiem.",
                bounding_box_mm=(105.0, 90.0, 115.0),
                zones=[
                    FunctionalZone(
                        name="desk_base",
                        role="ground_contact",
                        shape="box",
                        center=(0.0, 0.0, -50.0),
                        radius=40.0,
                        height=14.0,
                        axis="z",
                    ),
                    FunctionalZone(
                        name="cradle_rest",
                        role="load",
                        shape="box",
                        center=(0.0, 18.0, 22.0),
                        radius=26.0,
                        height=16.0,
                        axis="y",
                        force_vector=(0.0, -25.0, -60.0),
                    ),
                ],
                strokes=[
                    OrganicStroke(
                        name="cradle_spine_left",
                        kind="spine",
                        points=[(-24.0, -18.0, -48.0), (-20.0, 4.0, -10.0), (-18.0, 18.0, 38.0)],
                        radius_start=7.5,
                        radius_end=6.0,
                    ),
                    OrganicStroke(
                        name="cradle_spine_right",
                        kind="spine",
                        points=[(24.0, -18.0, -48.0), (20.0, 4.0, -10.0), (18.0, 18.0, 38.0)],
                        radius_start=7.5,
                        radius_end=6.0,
                    ),
                    OrganicStroke(
                        name="front_lip",
                        kind="spine",
                        points=[(-28.0, 24.0, -44.0), (0.0, 28.0, -42.0), (28.0, 24.0, -44.0)],
                        radius_start=6.0,
                        radius_end=6.0,
                    ),
                ],
                bionic=BionicParameters(
                    archetype="mechanical_bracket",
                    construction_mode="openwork_lattice",
                    bio_pattern="voronoi_truss",
                    spatial_freedom=0.25,
                    bionic_flair=0.45,
                    volume_fraction=0.32,
                    cortical_shell_mm=2.2,
                    trabecular_scale_mm=8.0,
                    trabecular_porosity=0.42,
                    organic_blend_radius=7.5,
                    flat_base_cut=True,
                    design_scope="print_3d",
                    print_structure_mode="bionic_infill",
                ),
                material="petg",
                print_material="petg",
                loads=LoadSettings(include_self_weight=True, live_load_mass_kg=0.6),
                optimizer=OptimizerSettings(method="stress_constrained", target_safety_factor=2.2),
            )
        elif any(k in p_low for k in ["słuchawk", "sluchawk", "stojak", "headphone", "stand", "drapacz"]):
            base = PRESETS["bionic_headphone_stand"].model_copy(deep=True)
        elif any(k in p_low for k in ["bombk", "ozdob", "choink", "kocio", "bauble", "ornament"]):
            base = PRESETS["bionic_bauble_kociorozek"].model_copy(deep=True)
        elif any(k in p_low for k in ["lamp", "abażur", "abazur", "koral", "świecznik", "lantern", "osłon", "oslon", "klosz", "shade", "diffuser"]):
            base = PRESETS["bionic_coral_lamp"].model_copy(deep=True)
            base.bionic.flat_base_cut = True
        elif any(k in p_low for k in ["krzesł", "krzesl", "fotel", "chair", "taboret", "siedzisk", "mebel", "ławka", "lawka", "stół", "stol", "stolik", "table"]):
            base = PRESETS["bionic_chair"].model_copy(deep=True)
        elif any(k in p_low for k in ["altan", "pawilon", "pavilion", "gazebo", "pergola", "wiata", "zadaszen"]):
            base = PRESETS["bionic_gazebo_5p"].model_copy(deep=True)
        elif any(k in p_low for k in ["dom", "house", "pokój", "pokoj", "łazien", "lazien", "salon", "mieszk", "kopuł", "schron", "budyn"]):
            base = PRESETS["bionic_house_1p_bath"].model_copy(deep=True)
            if any(k in p_low for k in ["2 pok", "dwa pok", "sypialn", "kuchni"]):
                base.bounding_box_mm = (164.0, 118.0, 70.0)
                base.zones.append(
                    FunctionalZone(
                        name="sypialnia_bedroom",
                        role="room_cavity",
                        shape="dome",
                        center=(18.0, -28.0, -5.0),
                        radius=26.0,
                        hole_radius=24.0,
                        height=44.0,
                        axis="z",
                    )
                )
                base.zones.append(
                    FunctionalZone(
                        name="przejscie_sypialnia",
                        role="opening",
                        shape="cylinder",
                        center=(-2.0, -16.0, -14.0),
                        radius=10.0,
                        hole_radius=10.0,
                        height=28.0,
                        axis="x",
                    )
                )
        elif any(k in p_low for k in ["dron", "pająk", "quad", "silnik"]) or re.search(r"\b(?:4x|cztery\s+silnik\w*)\b", p_low):
            base = PRESETS["arboreal_drone_mount"].model_copy(deep=True)
        elif any(k in p_low for k in ["gyroid", "most", "symetrycz", "skrzyd", "motyl", "tpms"]) and not re.search(r"mostek|mostk", p_low):       # a stem of a bicycle or a bridge of a guitar is no bridge
            base = PRESETS["gyroid_aero_bridge"].model_copy(deep=True)
        elif current_spec is None and not any_thing and not _BRACKET.search(p_low):
            raise NotWithoutAI()
        else:
            base = (current_spec or PRESETS["femur_cantilever"]).model_copy(deep=True)

        matched_pattern: Optional[str] = None
        if any(k in p_low for k in ["auto-supreme", "auto supreme", "wszystko co najlepsze", "najlepsze ze wszystkich"]):
            matched_pattern = "auto_supreme"
        elif any(k in p_low for k in ["mieszan", "hybryd", "mix"]):
            matched_pattern = "hybrid_mix"
        elif any(k in p_low for k in ["plaster miodu", "okrzemk", "honeycomb", "diatom"]):
            matched_pattern = "honeycomb_diatom"
        elif any(k in p_low for k in ["nautilus", "spirala", "spiral"]):
            matched_pattern = "nautilus_spiral"
        elif any(k in p_low for k in ["euplectella", "gąbk", "gabk", "koszyk wenery", "szklist"]):
            matched_pattern = "euplectella_glass"
        elif any(k in p_low for k in ["bouligand", "helikoid", "rawk", "mantis"]):
            matched_pattern = "bouligand_helicoid"
        elif any(k in p_low for k in ["voronoi", "komórkow", "gąbczast"]):
            matched_pattern = "voronoi_truss"
        elif any(k in p_low for k in ["liść", "lisc", "wiktori", "unerwien", "żyłk", "roślin", "roslin"]):
            matched_pattern = "plant_venation"
        elif any(k in p_low for k in ["bambus", "łodyg", "lodyg", "traw", "fibonacc"]):
            matched_pattern = "bamboo_nodes"
        elif any(k in p_low for k in ["drzew", "korze", "gałą", "konar", "dendryt"]):
            matched_pattern = "arboreal_canopy"
        elif any(k in p_low for k in ["spinod", "gauss"]):
            matched_pattern = "spinodoid"
        elif any(k in p_low for k in ["aukset", "auxetic", "poisson", "ujemny"]):
            matched_pattern = "auxetic"
        elif any(k in p_low for k in ["schwarz d", "schwarz_d", "diament", "diamond"]):
            matched_pattern = "schwarz_d"
        elif any(k in p_low for k in ["gyroid", "tpms", "minimaln"]):
            matched_pattern = "gyroid"
        elif any(k in p_low for k in ["schwarz", "komórk"]):
            matched_pattern = "schwarz_p"
        elif any(k in p_low for k in ["kość", "kosc", "trabekul", "udow", "wolff"]):
            matched_pattern = "trabecular_bone"

        if matched_pattern == "auto_supreme":
            base.bionic.bio_pattern = "auto_supreme"
            base.optimizer.method = "auto_supreme"
        elif matched_pattern == "hybrid_mix":
            base.bionic.bio_pattern = "hybrid_mix"
        elif matched_pattern is not None:
            if has_existing_geometry and base.bionic.strategy_weights:
                weights = {
                    str(k): max(0.0, float(v))
                    for k, v in base.bionic.strategy_weights.items()
                    if float(v) > 0
                }
                weights[matched_pattern] = weights.get(matched_pattern, 0.0) + 0.25
                total_w = sum(weights.values())
                if total_w > 0:
                    weights = {k: round(v / total_w, 4) for k, v in weights.items()}
                base.bionic.strategy_weights = weights
                mix = list(dict.fromkeys([*(base.bionic.bio_patterns_mix or []), *weights.keys()]))
                base.bionic.bio_patterns_mix = mix
                if len(mix) >= 2 and base.bionic.bio_pattern != "auto_supreme":
                    base.bionic.bio_pattern = "hybrid_mix"
                else:
                    base.bionic.bio_pattern = matched_pattern
            else:
                base.bionic.bio_pattern = matched_pattern

        if any(k in p_low for k in ["hiper", "hyper", "poza obrys", "wykracz", "awangar", "futuryst"]):
            base.bionic.construction_mode = "hyper_spatial"
            base.bionic.spatial_freedom = max(float(getattr(base.bionic, "spatial_freedom", 0.0)), 0.85)
        elif any(k in p_low for k in ["geodezyjn", "geodesic", "diagrid", "fuller"]):
            base.bionic.construction_mode = "geodesic_diagrid"
        elif any(k in p_low for k in ["gradientow", "graded", "fgm", "komórkow", "komorkow"]):
            base.bionic.construction_mode = "graded_cellular"
        elif any(k in p_low for k in ["monokok", "monocoque", "isogrid", "nervi"]):
            base.bionic.construction_mode = "ribbed_monocoque"
        elif any(k in p_low for k in ["membran", "tension", "katener", "catenary", "gaudi", "frei otto"]):
            base.bionic.construction_mode = "tension_membrane"
        elif any(k in p_low for k in ["podwójn", "podwojn", "double skin", "double_skin", "sandwich", "dwuwarstw"]):
            base.bionic.construction_mode = "double_skin"
        elif any(k in p_low for k in ["szkielet", "kratownic", "truss", "pręt", "pret", "zastrza", "spaceframe", "ramow"]):
            base.bionic.construction_mode = "skeletal_truss"
        elif any(k in p_low for k in ["ażur", "azur", "ażurow", "azurow", "perfor", "otwart", "siatkow", "lattice", "openwork", "voronoi"]):
            base.bionic.construction_mode = "openwork_lattice"
        elif any(k in p_low for k in ["egzoszkielet", "żebrow", "zebrow", "exoskeleton"]):
            base.bionic.construction_mode = "exoskeleton_ribs"

        if any(k in p_low for k in ["przestrzenn", "spatial", "niekonwencjonaln", "nieszablon", "wykracz", "odważn", "odwazn"]):
            base.bionic.spatial_freedom = max(float(getattr(base.bionic, "spatial_freedom", 0.0)), 0.78)
        if any(k in p_low for k in ["fantazj", "polot", "awangar", "rzeźbiar", "rzezbiar", "gaudi", "calatrava", "oxman", "ekspresyjn"]):
            base.bionic.bionic_flair = max(float(getattr(base.bionic, "bionic_flair", 0.55)), 0.88)
        elif any(k in p_low for k in ["minimalist", "klasyczn", "stonowan", "prosty cad"]):
            base.bionic.bionic_flair = min(float(getattr(base.bionic, "bionic_flair", 0.55)), 0.22)

        if base.bionic.hollow_wall_mm > 0 and base.bionic.construction_mode in ("openwork_lattice", "skeletal_truss", "hyper_spatial"):
            base.bionic.hollow_wall_mm = 0.0

        if base.optimizer.method != "auto_supreme":
            if any(k in p_low for k in ["napręż", "naprez", "wytrzyma", "stress", "bezpiecz", "sf ", "mocny", "heavy"]):
                base.optimizer.method = "stress_constrained"
            elif base.bionic.bio_pattern == "trabecular_bone" and base.optimizer.method == "simp":
                base.optimizer.method = "bone_remodeling"
            elif base.bionic.bio_pattern in ("plant_venation", "arboreal_canopy", "bamboo_nodes", "nautilus_spiral") and base.optimizer.method == "simp":
                base.optimizer.method = "sko_tree"

        m_sf = re.search(r"(?:\bsf\b|wsp[oó][łl]czynnik(?:\s+bezpiecze[nń]stwa)?)\s*[=:]?\s*(\d+(?:\.\d+)?)", p_low)
        if m_sf:
            base.optimizer.target_safety_factor = float(max(1.0, min(5.0, float(m_sf.group(1)))))

        if any(k in p_low for k in ["boczny", "z boku", "poziom", "w osi x", "x+"]):
            base.loads.primary_load_mode = "custom"
            base.loads.primary_load_dir = (1.0, 0.0, -0.25)
        elif any(k in p_low for k in ["ukośn", "ukosn", "pod kątem", "pod katem", "diagonal"]):
            base.loads.primary_load_mode = "custom"
            base.loads.primary_load_dir = (0.65, 0.0, -0.76)

        if any(k in p_low for k in ["tytan", "ti64"]):
            base.material = base.print_material = "ti64"
        elif any(k in p_low for k in ["alumin", "alu"]):
            base.material = base.print_material = "alsi10mg"
        elif any(k in p_low for k in ["karbon", "węgl", "wegl", "pa12-cf"]):
            base.material = base.print_material = "pa_cf"
        elif any(k in p_low for k in ["żelbet", "zelbet", "beton zbroj", "reinforced concrete"]):
            base.material = "reinforced_concrete"
            if base.bionic.archetype != "bionic_architecture" or base.loads.model_scale <= 1.5:
                base.print_material = "reinforced_concrete"
        elif any(k in p_low for k in ["3dcp", "drukow"]) and any(k in p_low for k in ["beton", "concrete"]):
            base.material = "concrete_3dp"
            if base.bionic.archetype != "bionic_architecture" or base.loads.model_scale <= 1.5:
                base.print_material = "concrete_3dp"
        elif any(k in p_low for k in ["beton", "concrete"]):
            base.material = "concrete"
            if base.bionic.archetype != "bionic_architecture" or base.loads.model_scale <= 1.5:
                base.print_material = "concrete"
        elif any(k in p_low for k in ["petg"]):
            base.material = base.print_material = "petg"
        elif any(k in p_low for k in ["tpu", "elastycz", "gum"]):
            base.material = base.print_material = "tpu"

        if any(k in p_low for k in ["k1 max", "k1max"]):
            base.bionic.printer_profile = "creality_k1_max"
            base.bionic.printer_bed_mm = (300.0, 300.0, 300.0)
        elif any(k in p_low for k in ["creality k1", "k1c", "k1 se", "na k1"]):
            base.bionic.printer_profile = "creality_k1"
            base.bionic.printer_bed_mm = (220.0, 220.0, 250.0)
        elif any(k in p_low for k in ["bambu x1c", "x1c", "p1s"]):
            base.bionic.printer_profile = "bambu_x1c"
            base.bionic.printer_bed_mm = (256.0, 256.0, 256.0)

        m_triple = re.search(r"(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)\s*(mm|cm)?", p_low)
        if m_triple:
            unit = 10.0 if m_triple.group(4) == "cm" else 1.0
            tx, ty, tz = float(m_triple.group(1)) * unit, float(m_triple.group(2)) * unit, float(m_triple.group(3)) * unit
            base = rescale_spec_geometry(base, target_size_mm=(max(20.0, tx), max(20.0, ty), max(20.0, tz)), preserve_bolt_holes=True)
        else:
            m_single = re.search(r"(\d+(?:\.\d+)?)\s*(mm|cm)\b", p_low)
            if m_single:
                dim_mm = float(m_single.group(1)) * (10.0 if m_single.group(2) == "cm" else 1.0)
                cur_max = max(base.bounding_box_mm)
                if 25.0 <= dim_mm <= 1200.0 and cur_max > 1.0:
                    base = rescale_spec_geometry(base, uniform_factor=dim_mm / cur_max, preserve_bolt_holes=True)
            elif any(k in p_low for k in ["duży", "duzy", "duże", "duze", "wielki", "masywny"]):
                base = rescale_spec_geometry(base, uniform_factor=2.2, preserve_bolt_holes=True)

        if not has_existing_geometry:
            is_bracket = base.project_name == PRESETS["femur_cantilever"].project_name and any(
                k in p_low for k in ("wspornik", "bracket", "półk", "polk", "shelf", "konsol")
            )
            base, _num_notes = apply_prompt_numbers(base, prompt, rebuild_bracket=is_bracket)
            if _num_notes:
                base.ai_reasoning = ((base.ai_reasoning or "") + " | Offline: " + "; ".join(_num_notes)).strip(" |")
        if not has_existing_geometry or not (base.description or "").strip():
            base.description = f"Projekt bioniczny AI: {prompt.strip()}"
        if design_preferences:
            base = apply_design_preferences(base, design_preferences)
        return base

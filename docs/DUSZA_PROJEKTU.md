# Dusza Projektu — BioTop Studio (Stwarzanie Organiczne)

> **Motto przewodnie:** **Preludium technologii przyszłości (zero ograniczeń technologii produkcji)**

---

## 1. Po co istnieje BioTop Studio?

Tradycyjny CAD uczy projektowania pod ograniczenia wczorajszych i dzisiejszych maszyn: płaskich płyt pod frezarkę, pełnych bloków z przyzwyczajenia, symetrii ułatwiającej rysowanie oraz grubych ścianek pod dyszę drukarki 3D.

**BioTop Studio** (należące do nurtu **Stwarzarki / Stwarzania Organicznego** zapoczątkowanego na [QuantumIdea.pl](https://quantumidea.pl) i [QuantumIdea.tech](https://quantumidea.tech)) odwraca ten porządek w duchu **Pierwszych Zasad (Zero-Bias)**:

1. Najpierw badamy **czystą fizykę** — siły, naprężenia, stateczność, drgania oraz naturalną morfologię struktur optymalnych matematycznie i bionicznie.
2. Dopiero w osobnym, świadomym trybie demonstratora pytamy: *„jaką część tej idealnej formy potrafimy zrealizować dzisiejszym drukiem 3D albo szalunkiem?”*.

---

## 2. Dwa ściśle rozdzielone światy (`design_scope`)

### 🌌 Tryb Koncepcyjny (`design_scope = "conceptual"`) — *Preludium technologii przyszłości*

> **Preludium technologii przyszłości (zero ograniczeń technologii produkcji).**

W trybie koncepcyjnym **odrzucamy wszelkie ograniczenia dzisiejszych technologii wytwarzania**:
- nie istnieją limity stołu drukarki 3D, średnicy dyszy FDM, minimalnej grubości ścianki pod druk, kątów nawisu ani konieczności odpylania czy drenażu zamkniętych komór,
- nie ograniczają nas reguły CNC, odlewnictwa, kątów rozformowania, podcięć ani montażu szalunków.

**Jak projektujemy wnętrze obiektu w tym trybie?**
- **Struktury wewnętrzne zamiast zbędnych monolitów:** tak jak w kościach i organizmach żywych, ciężar oraz naprężenia przenosi inteligentna architektura wewnętrzna (np. warstwa korowa + beleczki Wolffa, powierzchnie minimalne TPMS, rdzeń ptasi z przegrodami czy ciągły gradient gęstości). Osiągnięcie takich form w skali makro i mikro może wymagać technologii produkcji jeszcze dziś niedostępnych — i właśnie dlatego stanowi to **preludium pod technologie jutra**.
- **Pusta powłoka / rura (`hollow_shell`):** pełnoprawna strategia, w której materia występuje wyłącznie po powierzchni zewnętrznej (jak rura lub skorupa — np. w technologii przyszłości, gdzie pole lub fala modeluje blachę czy membranę bez spawów i formy).
- **Lity monolit na życzenie (`monolithic_solid`):** jeżeli użytkownik świadomie zażyczy sobie strukturę z litego materiału (beton, żelbet, metal, kamień), otrzymuje lity przekrój — ale **nadal w trybie koncepcyjnym nie ograniczamy się problemami produkcyjnymi** (takimi jak *„jak zrobić szalunek”*, jak wyjąć element z formy albo jak wygiąć pręt na budowie). Dla żelbetu możemy myśleć o zbrojeniu 3D podążającym dokładnie za liniami rozciągania Wolffa.

### 🖨️ Tryb Druku 3D / Szalunek (`design_scope = "print_3d"`) — *Dzisiejszy Demonstrator (Realia Produkcyjne)*

To **jedyny tryb**, w którym trzymamy się aktualnie dostępnych metod i realiów wytwarzania:
- obowiązują profile drukarek i wymiary stołu (`printer_bed_mm`), średnica dyszy (`nozzle_mm`), twardy audyt grubości ścianek 3D EDT, kąty zwisów oraz dzielenie modelu pod stół z bionicznym szwem,
- wybieramy konkretną strategię wykonalną dzisiaj:
  - `solid_slicer` — szczelna bryła pod wypełnienie slicera (np. kratka, gyroid w slicerze),
  - `bionic_infill` — drukowalny ażur bioniczny bezpośrednio w STL (z otworami drenażowymi, gdy ma zamkniętą skórkę),
  - `hollow_shell` — pusta skorupa o zadanej liczbie obrysów z otworami spustowymi,
  - `formwork_fill` — realny szalunek tracony/zrywalny lub forma 2-częściowa z lejkiem wlewowym i odpowietrznikami.

---

## 3. Katalog struktur wewnętrznych BioTop (mapa ewolucji silnika)

W miejsce domyślnego „pełnego klocka” BioTop klasyfikuje i rozwija dziewięć fundamentalnych architektur wnętrza:

| Klucz | Nazwa | Idea fizyczna i biologiczna |
| :--- | :--- | :--- |
| `trabecular_bone` | **Rdzeń kostny / beleczkowy** | Zwarta warstwa korowa (*cortex*) grubiejąca w strefach zginania i kotwień + anizotropowe beleczki Wolffa zorientowane wzdłuż głównych trajektorii naprężeń. |
| `tpms_minimal` | **Powierzchnie minimalne TPMS** | Gyroid, Schwarz-P, Schwarz-D, Neovius, I-WP, Lidinoid — powierzchnie o zerowej krzywiźnie średniej, gładko rozkładające naprężenia wieloosiowe i strumienie ciepła. |
| `cellular_spinodoid` | **Spinodoid & piana komórkowa / Voronoi 3D** | Nieperiodyczne, wolne od wad symetrii mikrostruktury (spinodoidy, piany Plateau) o płynnym przejściu anizotropii. |
| `avian_pneumatic` | **Rdzeń ptasi / pneumatyczny z przegrodami** | Ultracienka powłoka z wewnętrznymi przegrodami (*septa*) i zastrzałami na wzór kości ptaka lub pędu bambusa — maksymalna odporność na wyboczenie przy minimalnej masie. |
| `hollow_shell` | **Pusta powłoka / rura** | Materia wyłącznie na obrysie powierzchni (np. technologia przyszłości: fala/pole modelujące blachę lub membranę); wysoki moment bezwładności przy minimalnym zużyciu materiału. |
| `micro_truss` | **Mikrokratownice strukturalne** | Octet-Truss, Kagome, Iso-Truss oraz struktury auksetyczne (ujemny współczynnik Poissona) — zdominowane czystym rozciąganiem/ściskaniem prętów. |
| `fgm_field` | **Ciągły gradient funkcjonalny (FGM / Organ Recipe)** | Ciągłe pole 3D gęstości, sztywności i orientacji włókien (bez ostrych granic między „ścianką” a „rdzeniem”) gotowe dla przyszłych stwarzarek wielomateriałowych. |
| `fractal_vascular` | **Hierarchia fraktalna i naczyniowa** | Wieloskalowe rozgałęzienia nośne połączone z kanałami wg prawa Murraya ($r_0^3 = r_1^3 + r_2^3$) dla chłodzenia, przepływu płynów lub prowadzenia energii. |
| `monolithic_solid` | **Lity monolit (swobodny)** | Świadomy wybór pełnej materii (beton, żelbet, metal, kamień) — w trybie koncepcyjnym bez żadnych ograniczeń szalunku czy rozformowania. |

---

## 4. Zasada dla użytkowników i asystentów AI (MorfoPilot, MCP, OpenClaw)

- **W trybie `conceptual`:** nigdy nie odrzucaj formy ani struktury wewnętrznej dlatego, że *„nie da się tego wydrukować bez podpór”*, *„nie da się wyjąć z formy”*, *„nie wiadomo jak zrobić szalunek”* albo *„dysza jest za gruba”*. Oceniaj wyłącznie fizykę, stosunek sztywności do masy, ciągłość ścieżek sił i adekwatność wybranej struktury (rdzeń kostny, pusta powłoka lub świadomy lity monolit).
- **W trybie `print_3d`:** egzekwuj twarde realia dzisiejszej produkcji (stół, dysza, min. ścianka, zwisy, otwory technologiczne, realny szalunek).

> 🌐 Geneza idei: [„Ewolucja druku 3D: Stwarzarka” (2020)](https://quantumidea.pl/2020/02/04/ewolucja-druku-3d-stwarzarka-kolejny-poziomu-abstrakcji-procesu-produkcji/) · [„Dlaczego zacząłem?” (2020)](https://quantumidea.pl/2020/08/23/dlaczego-zaczalem/) · [„Creating Instead of 3D Printing”](https://quantumidea.tech/2026/10/27/creating-instead-of-3d-printing/)

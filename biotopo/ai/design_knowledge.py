"""Design knowledge for any AI that works with BioTop: the single source for the built-in AI, MCP and /llms.txt.

`CORE` is the method (forces first, shape second). `PROCESS` is the order of work with a proof demanded at each step; the
gates themselves are in `biotopo.ai.concept_process`. `CARDS` are short topic notes: when to use a natural principle, when
not to, the formula that gives its shape, and what the program really does about it. A prompt gets the core and only
the cards that match the task (`knowledge_block`), so the size stays bounded whatever the number of cards.

Rules for editing: PL and EN say the same; every `program` line must be true for the current code; a biological
statement without a checked source carries "(?)" and never serves as an argument.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

CORE: Dict[str, str] = {
    "pl": (
        "METODA PROJEKTOWANIA: najpierw siły, potem forma, na końcu maszyna.\n"
        "1. Nazwa rzeczy podsuwa gotowy wzór z katalogu. Zacznij bez niej, od sił: co trzeba utrzymać, z której strony naciska, gdzie wolno się oprzeć i co ma zostać wolne.\n"
        "2. Zapytaj, jak rozwiązałby to żywy organizm, który buduje oszczędnie, i wyprowadź z tego całą formę dla generatora. Potem wróć do słów użytkownika: czy rzecz robi to, do czego służy, i czy jest cała, gotowa do użycia? Jego słowa i ustawienia mają pierwszeństwo.\n"
        "3. Jedna zasada z natury biegnie przez całość i pokazuje drogę sił: grubo, gdzie się zbierają, cienko, gdzie się rozchodzą. Prostopadłościan, belka i płyta z przyzwyczajenia to nawyk ze zwykłego CAD-a. Prosta forma jest dobra, gdy ma powód: siły, funkcja, powierzchnia styku, prośba użytkownika.\n"
        "4. Sprawdź obciążenie na połowie, z boku i skupione: zwykle one decydują. Rozpór i rozciąganie muszą się gdzieś zamknąć (ściąg, pierścień, podpora).\n"
        "5. Wzór z natury bierz na nazwaną siłę lub problem. Część cieńsza niż oczko siatki wychodzi dziurawa.\n"
        "6. Obejrzyj obraz całości, łączeń i detalu. Nazwij 1–3 konkretne wady, popraw tylko je, zachowaj to, co dobre. Co najmniej jedna taka runda.\n"
        "7. Powiedz, w czym projekt wygrywa i jakie ma wady. O wytrzymałości mówi tylko kontrola gotowej bryły (final_check): cytuj jej werdykt.\n"
        "Przykłady z natury to inspiracja, nie dowód; (?) znaczy: źródło niepotwierdzone, nie podawaj jako faktu."
    ),
    "en": (
        "DESIGN METHOD: forces first, then form, the machine last.\n"
        "1. The name of a thing suggests a ready pattern from a catalogue. Start without it, from the forces: what must be held, from which side it presses, where it may rest and what stays free.\n"
        "2. Ask how a living organism, which builds sparingly, would solve it and derive the whole form for the generator from that. Then return to the words of the user: does the thing do what it is for, and is it whole, ready to use? The words and settings of the user come first.\n"
        "3. One principle from nature runs through the whole and shows the way of the forces: thick where they gather, thin where they part. A box, a beam and a plate drawn without thinking are habits of ordinary CAD. A simple form is good when it has a reason: the forces, the function, a contact face, a request of the user.\n"
        "4. Check half, side and point loads: they usually govern. Thrust and tension must close somewhere (a tie, a ring, a support).\n"
        "5. Take a pattern from nature for a named force or problem. A part thinner than the grid cell comes out with holes.\n"
        "6. Look at a picture of the whole, of the joints and of a detail. Name 1–3 concrete flaws, correct only those, keep what is good. At least one such round.\n"
        "7. Say where the design wins and what its drawbacks are. Only the finished-body check (final_check) speaks about strength: quote its verdict.\n"
        "Examples from nature are inspiration, not proof; (?) means the source is not confirmed, do not state it as a fact."
    ),
}

# Five questions about a picture, asked for the whole, for every joint and for a detail from close up; then what usually goes wrong and the cure.
LOOK: Tuple[Tuple[str, str], ...] = (
    ("Skąd ten kształt: umiesz pokazać siłę, przepływ albo funkcję, z której wynika?", "Where does this shape come from: can you point to the force, flow or function behind it?"),
    ("Czy to forma, o którą prosił użytkownik: jego słowa, poprawki i wybrane ustawienia?", "Is this the form the user asked for: the words, the corrections and the chosen settings?"),
    ("Czy to jedna rzecz: części łączą się łagodnie, nic nie wisi i nic nie jest doklejone?", "Is it one thing: do the parts join gently, with nothing hanging and nothing stuck on?"),
    ("Czy każde żebro, gałąź i otwór coś robi, czy tylko zdobi? Prosta forma, która działa, nie jest wadą.", "Does every rib, branch and opening do some work, or does it only decorate? A simple form that works is not a flaw."),
    ("Czy liczby są prawdziwe i czy mówisz, czego nie sprawdzono?", "Are the numbers true, and do you say what was not checked?"),
)
FLAWS: Tuple[Tuple[Tuple[str, str], Tuple[str, str]], ...] = (
    (("dziury lub szczeliny w płycie albo skórze", "holes or gaps in a plate or skin"), ("jest cieńsza niż oczko siatki: pogrub ją albo zagęść siatkę (`mesh_quality: ultra`, mniejszy model)", "it is thinner than the grid cell: make it thicker or refine the grid (`mesh_quality: ultra`, a smaller model)")),
    (("poszarpany brzeg, postrzępione pnie", "ragged edge, frayed stems"), ("drobny wzór na zbyt rzadkiej siatce: pogrub części albo daj `bio_pattern: solid` i `construction_mode: solid_shell`, a otwory i żebra narysuj krzywymi `cutout` i `spine`", "a fine pattern on too coarse a grid: thicken the parts or use `bio_pattern: solid` and `construction_mode: solid_shell` and draw openings and ribs as `cutout` and `spine` strokes")),
    (("kłąb prętów", "a tangle of bars"), ("za dużo ramion: zostaw te, które niosą", "too many limbs: keep those that carry")),
    (("patyki pod płytą", "sticks under a slab"), ("brakuje przejść: zwiększ `organic_blend_radius` i rozszerz ramię przy płycie", "transitions are missing: raise `organic_blend_radius` and widen the limb at the plate")),
    (("bulwa na stopie lub w węźle", "a lump at a foot or joint"), ("strefa podpory jest za duża: zmniejsz ją do ok. 1,3 promienia ramienia", "the support zone is too large: reduce it to about 1.3 of the limb radius")),
    (("kanciaste łączenie w gładkiej bryle", "a boxy joint in a smooth body"), ("łączenie ma wyrastać z formy: ten sam przekrój i łagodne przejście, płaska zostaje tylko powierzchnia styku", "a joint grows out of the form: the same section and a gentle transition, only the contact face stays flat")),
)


def look_block(lang: str = "pl") -> str:
    """What to ask the picture and how to correct the usual flaws; the same text for the critic in the program and for a connected agent."""
    i = 1 if _lang(lang) == "en" else 0
    head = ("OBEJRZYJ I POPRAW (osobno całość, każde łączenie i detal z bliska)", "LOOK AND CORRECT (the whole, every joint and a detail from close up, each on its own)")[i]
    todo = ("Potem nazwij 1–3 konkretne wady i popraw tylko je. Typowe wady i lek:", "Then name 1–3 concrete flaws and correct only those. Usual flaws and their cure:")[i]
    return "\n".join([head] + [f"{n}. {q[i]}" for n, q in enumerate(LOOK, 1)] + [todo] + [f"- {f[i]}: {c[i]}." for f, c in FLAWS])


@dataclass(frozen=True)
class Card:
    id: str
    keys: str                      # regex on the task text, lower case and without Polish diacritics (PL and EN)
    title: Tuple[str, str]
    use: Tuple[str, str]
    avoid: Tuple[str, str]
    shape: Tuple[str, str]
    program: Tuple[str, str]
    nature: Tuple[str, str] = ("", "")
    check: Tuple[str, str] = ("", "")                            # own calculation outside the program: formula, trap, quick check

    def text(self, lang: str = "pl", own_code: bool = False) -> str:
        """`own_code`: the reader can calculate outside the program (MCP, API), so the formulas and traps for that are worth their length."""
        i = 1 if lang == "en" else 0
        names = (("Kiedy", "When"), ("Kiedy nie", "When not"), ("Kształt", "Shape"), ("Policz sam", "Compute yourself"), ("W programie", "In the program"), ("Natura", "Nature"))
        rows = [f"{n[i]}: {v[i]}" for n, v in zip(names, (self.use, self.avoid, self.shape, self.check if own_code else ("", ""), self.program, self.nature)) if v[i]]
        return f"[{self.title[i]}]\n" + "\n".join(rows)


CARDS: Tuple[Card, ...] = (
    Card(
        "bone", r"ko[sś][cćt]|beleczk|trabecul|\bbones?\b|femur|wspornik|bracket|\bhak|\bhook|cantilever|wysi[eę]g",
        ("Kość: kora i beleczki", "Bone: cortex and trabeculae"),
        ("krótki, gruby element zginany z różnych stron: wspornik, węzeł, głowica.", "a short, thick member bent from several directions: bracket, node, head."),
        ("pręt pracujący stale w jednym kierunku (lepsza rura lub pełny pręt); beleczki cieńsze niż 3 elementy MES lub 2 ścieżki dyszy.",
         "a member always loaded one way (a tube or a solid bar is better); trabeculae thinner than 3 FEM elements or 2 nozzle lines."),
        ("kora tam, gdzie zginanie jest największe; beleczki wzdłuż obu rodzin naprężeń głównych, krzyżują się pod kątem ok. 90°; przekrój wg M/W, łagodne przejścia w węzłach.",
         "cortex where bending is largest; trabeculae along both families of principal stress, crossing at about 90°; section from M/W, smooth transitions at nodes."),
        ("`optimizer.method: bone_remodeling`, `internal_core_mode: trabecular_bone` albo `bio_pattern: trabecular_bone`.",
         "`optimizer.method: bone_remodeling`, `internal_core_mode: trabecular_bone` or `bio_pattern: trabecular_bone`."),
        ("beleczki układają się podobnie do kierunków naprężeń (prawo Wolffa) (?).", "trabeculae roughly follow the stress directions (Wolff's law) (?)."),
        ("siła z boku często decyduje: dwie rozpory zbiegające się jak V w jednym węźle były 2,2 raza sztywniejsze niż trapez. Rozciągany pas prowadź prosto do śruby, nie przez zginanie płytki. Płytkę na śrubach w jednej linii licz podpartą tylko przy śrubach, bo od ściany się odchyla. Kąt rozwidlenia wypełnij łagodnym trójkątem, a rozciąganą gałąź prowadź prosto: łuk się prostuje i zgina.",
         "a side force often governs: two struts meeting like a V in one node were 2.2 times stiffer than a trapezoid. Lead a tension band straight to the screw, not through bending of the base plate. Treat a plate on screws in one line as held only at the screws, because it lifts off the wall. Fill the angle of a fork with a gentle triangle and keep a limb in tension straight: a curved one straightens and bends."),
    ),
    Card(
        "tube", r"\brur|\btub(e|ular)|bamb|skr[eę]ca|torsi|maszt|\bmast\b|s[lł]up|\bpole\b|\bram[aey]\b|\bframe|d[zź]wigar|girder|\bstem\b|[lł]odyg",
        ("Rura z beleczkami", "Tube with trabeculae"),
        ("długi element ściskany, skręcany albo zginany w różnych płaszczyznach.", "a long member in compression, torsion or bending in several planes."),
        ("siła skupiona na cienkiej ściance bez żebra; przekrój otwarty przy skręcaniu.", "a point load on a thin wall without a rib; an open section in torsion."),
        ("przekrój zamknięty, materiał daleko od osi; przepona albo beleczki tylko pod siłami skupionymi i co kilka średnic przeciw spłaszczeniu; w węźle pełniej.",
         "a closed section with material far from the axis; diaphragms or trabeculae only under point loads and every few diameters against ovalling; more solid at nodes."),
        ("`internal_core_mode: hollow_shell` albo `avian_pneumatic`, `bio_pattern: bamboo_nodes`; pusta bryła do druku potrzebuje otworów.",
         "`internal_core_mode: hollow_shell` or `avian_pneumatic`, `bio_pattern: bamboo_nodes`; a hollow print needs drain holes."),
        ("kości ptaków i łodygi mają puste wnętrze z usztywnieniami (?).", "bird bones and stems are hollow with internal bracing (?)."),
    ),
    Card(
        "arch", r"\b[lł]uk(?!s)|\barch(es|ed)?\b|\bmost(u|y|em|ek|ow\w*)?\b|k[lł]adk|bridge|sklepie|vault|prz[eę]s[lł]|\bspan",
        ("Łuk i kładka", "Arch and footbridge"),
        ("duże, głównie stałe obciążenie i podpory, które przejmą rozpór.", "a large, mostly permanent load and supports that can take the thrust."),
        ("słabe podpory bez ściągu; mała strzałka (rozpór rośnie jak 1/f); obciążenie głównie ruchome bez usztywnienia.",
         "weak supports without a tie; a low rise (thrust grows as 1/f); mostly moving load without stiffening."),
        ("q równomierne: z = f·(1−(2x/L)²), rozpór H = q·L²/(8f), zwykle f = L/8…L/5. Tłum na połowie daje moment ok. q·L²/64: przejmuje go sztywny pomost albo krata między pomostem a łukiem. Ściąg H łączy wezgłowia; jedna podpora przesuwna usuwa naprężenia od temperatury.",
         "uniform q: z = f·(1−(2x/L)²), thrust H = q·L²/(8f), usually f = L/8…L/5. A crowd on half the span gives a moment of about q·L²/64, taken by a stiff deck or a lattice between deck and arch. A tie carrying H joins the springings; one sliding support removes thermal stress."),
        ("generator osi i kraty: `POST /api/architectural/arch_support` (przekroje potem dobierz sam). W samym JSON podaj punkty osi jako `spine`, pomost jako `plate` z `surface_pressure_kpa`, przesuw jako `fixed_dofs`. W final_check: `load_cases` `half_x-`/`half_x+`, `temperature_uniform_k`, `modal`.",
         "axis and lattice generator: `POST /api/architectural/arch_support` (then size the sections yourself). In plain JSON give the axis points as `spine`, the deck as `plate` with `surface_pressure_kpa`, sliding as `fixed_dofs`. In final_check: `load_cases` `half_x-`/`half_x+`, `temperature_uniform_k`, `modal`."),
        check=("z kładki 24 m: sam łuk przy tłumie na połowie miał 5–9 MPa rozciągania, dlatego dostał kratę. Z pierwszych „bezpiecznych” przekrojów dało się odjąć 40% betonu w dwóch krokach, po każdym z nowym liczeniem. Największe rozciąganie dał mróz (−25 K); przegub w wezgłowiu tego nie leczy. Ściąg nie uniesie własnego ciężaru: wieszaki co ok. 4 m. Porównuj razem z przyczółkami: rozpór podwoił ich beton. Drgania od kroków: pion poza 1,25–2,3 Hz, poziom poza 0,5–1,2 Hz.",
               "from a 24 m footbridge: the bare arch had 5–9 MPa of tension with a crowd on one half, so it got a lattice. The first “safe” sections could lose 40% of the concrete in two steps, each followed by a new analysis. Frost (−25 K) gave the largest tension; a hinge at the springing does not cure it. A tie cannot carry its own weight: hangers about every 4 m. Compare including the abutments: the thrust doubled their concrete. Vibration from steps: vertical outside 1.25–2.3 Hz, horizontal outside 0.5–1.2 Hz."),
    ),
    Card(
        "tree", r"drzew|\btree|ga[lł][eę]z|branch|konar|kolumn|column",
        ("Drzewo pod płytą lub dachem", "Tree under a slab or roof"),
        ("szeroka płyta na jednej lub kilku podporach.", "a wide slab on one or a few supports."),
        ("gałęzie płaskie, poniżej ok. 25° od poziomu (rozpór rośnie jak 1/tan α); smukłe gałęzie bez sprawdzenia wyboczenia.",
         "flat branches, below about 25° from horizontal (thrust grows as 1/tan α); slender branches without a buckling check."),
        ("konar na wypadkowej sił swoich gałęzi: kierunek ∑(T−N)/(Tz−Nz) przy równych reakcjach; H = V/tan α zamyka pierścień żeber w płycie: N = H/(2·sin(π/n)).",
         "each limb lies on the resultant of its branches: direction ∑(T−N)/(Tz−Nz) for equal reactions; H = V/tan α closes in a ring of ribs in the slab: N = H/(2·sin(π/n))."),
        ("`POST /api/architectural/tree_support` liczy węzły z sił. W samym JSON: archetyp `botanical_column` albo `strokes` `spine` ze zbieżnością.",
         "`POST /api/architectural/tree_support` computes the nodes from the forces. In plain JSON: archetype `botanical_column` or tapered `spine` `strokes`."),
        check=("końce gałęzi dostają 0,7–1,3 średniej siły, więc licz najbardziej obciążoną. Połowa obciążenia zgina pień, a pełne go tylko ściska. Sprawdź przebicie płyty nad końcem gałęzi: żebra rozchodzące się jak korzenie obniżyły jego wytężenie z 65 do 14%. Samo pogrubienie tych żeber dało mało (7% naprężenia). Miejsce dla ludzi pod gałęziami wyznacz przed węzłami.",
               "branch tips get 0.7–1.3 of the mean force, so size the most loaded one. Half of the load bends the trunk, the full load only presses it. Check punching of the slab above a branch tip: ribs spreading like roots cut its use from 65 to 14%. Only thickening these ribs gave little (7% of the stress). Set the room for people under the branches before the nodes."),
    ),
    Card(
        "shell", r"pow[lł]ok|skorup|\bshells?\b|kopu[lł]|\bdomes?\b|muszl|czasz|membran",
        ("Powłoka z równowagi", "Shell from equilibrium"),
        ("obciążenie rozłożone i ciągłe podparcie brzegu.", "a distributed load and a continuously supported edge."),
        ("duża siła skupiona; płaskie strefy; otwór bez łuku na brzegu.", "a large point load; flat zones; an opening without an edge arch."),
        ("sieć o stałej sile n: n·∇²z = −q; brzeg i otwór dostają łuk oraz ściąg lub pierścień. Wyboczenie w najbardziej płaskim miejscu: p ≈ 0,2·2E/√(3(1−ν²))·(t/R)² (współczynnik 0,2 na imperfekcje).",
         "a net of constant force n: n·∇²z = −q; edges and openings get an arch plus a tie or ring. Buckling at the flattest spot: p ≈ 0.2·2E/√(3(1−ν²))·(t/R)² (0.2 covers imperfections)."),
        ("`POST /api/architectural/shell_formfind` daje siatkę wysokości; w spec krzywa `kind: shell` z `shell_data`.",
         "`POST /api/architectural/shell_formfind` returns the height grid; in the spec use a `kind: shell` stroke with `shell_data`."),
        check=("wyboczenie licz zaraz po znalezieniu formy, w tym samym miejscu krzywiznę i obciążenie (`flattest` w odpowiedzi programu; potrzeba co najmniej 3): małe ugięcie przed nim nie ostrzega. Łuk nad otworem wklęsły w rzucie jest ściskany, wypukły rozciągany (5 zamiast 9 MPa); każdy otwór ma swój ściąg w podłodze. Szczyt otworu trzymaj wyraźnie niżej niż szczyt powłoki: trzy wysokie otwory obniżyły zapas z 23 do 3. Duży ciężar robi obok siebie płaskie miejsca: postaw go na żebrach. Żebra wzdłuż ściskania rysuj dopiero na ostatecznej formie.",
               "check buckling right after form-finding, with curvature and load taken at the same place (`flattest` in the answer of the program; at least 3 is needed): a small deflection does not warn of it. An arch over an opening that is concave in plan is compressed, a convex one is in tension (5 instead of 9 MPa); every opening has its own tie in the floor. Keep the top of an opening well below the top of the shell: three tall openings cut the factor from 23 to 3. A heavy weight makes flat places beside itself: stand it on ribs. Draw ribs along the compression only on the final form."),
    ),
    Card(
        "vertebrae", r"kr[eę]g|vertebr|spine-like|prefab|precast|segment|modu[lł]ow|modular|schod|stair",
        ("Kręgi z wyrostkami na cięgnie", "Vertebrae with processes on a tendon"),
        ("wiele podobnych elementów, transport w częściach, powtarzalna forma.", "many similar elements, transport in parts, one reusable mould."),
        ("brak cięgna lub miejsca na kotwy; utrata jednej liny otwierałaby styk; jeden mały element.",
         "no tendon or no room for anchorages; the loss of one cable would open a joint; a single small part."),
        ("cięgno po wykresie momentu: e(x) = M(x)/P, dla q równomiernego parabola, P = q·L²/(8e). Styk prostokątny jest cały ściśnięty, gdy mimośród ≤ h/6. Wyrostek to ramię siły: odsuwa cięgno od osi. Sprawdź też stan bez obciążenia i po utracie liny.",
         "the tendon follows the moment diagram: e(x) = M(x)/P, a parabola for uniform q, P = q·L²/(8e). A rectangular joint stays fully compressed while the eccentricity is ≤ h/6. A process is a lever arm: it holds the tendon away from the axis. Also check the unloaded state and the loss of one cable."),
        ("`split_style: condyle_tendon` tnie bryłę na 2–15 części z ciągłym kanałem. Siły naciągu program nie dobiera, a final_check liczy bryłę jak jednolitą: docisk styków policz osobno.",
         "`split_style: condyle_tendon` cuts the body into 2–15 parts with a continuous duct. The program does not size the cable force, and final_check treats the body as one piece: compute the joint compression separately."),
        ("wyrostki kręgów są dźwigniami dla mięśni i więzadeł (?).", "vertebral processes act as levers for muscles and ligaments (?)."),
        ("największy wyrostek daj tam, gdzie moment jest największy (środek przęsła). Prawa połowa jako lewa obrócona o 180°, a nie lustro: 8 kręgów kładki 24 m wyszło z 4 form. Najtrudniejszy jest skrajny krąg: rozwidlenie cięgna rozrywa go siłą P·sin(kąta).",
         "put the largest process where the moment is largest (mid-span). Make the right half the left one turned by 180°, not mirrored: 8 vertebrae of a 24 m footbridge came from 4 moulds. The end vertebra is the hardest: a forking tendon pulls it apart with P·sin(angle)."),
    ),
    Card(
        "tendons", r"\blin[aęy]?\b|\blinami\b|spr[eę][zż]|prestress|post-?tension|ci[eę]gn|tendon|\bcables?\b|strand",
        ("Liny sprężające", "Prestressing tendons"),
        ("beton lub inny kruchy materiał, który inaczej byłby rozciągany; element składany z części.", "concrete or another brittle material that would otherwise be in tension; an object assembled from parts."),
        ("mały element jednoczęściowy; brak dostępu do kotew; nikt nie będzie sprawdzał siły po latach.", "a small one-piece part; no access to the anchorages; nobody will check the force years later."),
        ("tor po wykresie momentu, bez załamań. Siła w linie to stałe obciążenie: na łuku działa N/m = P/R w stronę środka krzywizny, na końcach P w kotwach; suma tych sił i momentów musi wyjść zero.",
         "the path follows the moment diagram without kinks. A tendon is a constant load: in a curve it pushes with P/R per metre towards the centre of curvature, at the ends with P at the anchorages; these forces and moments must sum to zero."),
        ("program lin nie liczy. Sprawdź nim bryłę bez lin (ugięcie, drgania, rozciąganie), a układ z linami policz własnym MES i podaj w karcie koncepcji jako „policzone przez agenta”.",
         "the program does not analyse tendons. Use it for the body without them (deflection, vibration, tension) and compute the prestressed state in your own FEM; give it in the concept card as computed by the agent."),
        check=("docisk styku C = P − M/z, z = ramię sił. Osobno: pełne obciążenie z zapasem, brak obciążenia, połowa, utrata 2 lin, naciąg. Straty licz, nie zakładaj: w kładce E2.1 przyjęto 15%, a wyszło 21–22%. Tam 12 lin otwierało styk po utracie dwóch, dopiero 14 go zamykało, a 16 podnosiło już nacisk ponad miarę.",
               "joint compression C = P − M/z, z = lever arm. Check separately: full factored load, no load, half load, loss of 2 strands, stressing. Compute the losses, do not assume them: footbridge E2.1 assumed 15% and got 21–22%. There 12 strands let the joint open after losing two, 14 kept it closed, and 16 pushed the contact pressure too far."),
    ),
    Card(
        "joints", r"k[lł]yk|condyl|siod[lł]o(?!w. r)|saddle|\bstaw(y|u|ow|em)?\b|przegub|hinge|\bjoint|styk[ióu]?\b|[lł][aą]czeni|z[lł][aą]cz|connect|dziel|podzia|split",
        ("Styki: kłykieć i siodło", "Joints: condyle and saddle"),
        ("kula: obrót w każdą stronę; siodło: obrót w dwóch osiach i blokada przesuwu; oba znoszą błąd kąta lepiej niż płaskie czoło.",
         "ball: rotation every way; saddle: rotation about two axes with shift blocked; both tolerate an angle error better than a flat face."),
        ("styk rozciągany bez cięgna lub śrub; brak dokładnej formy: przesunięcie czół szkodzi siodłu bardziej niż błąd kąta. Przy idealnym wykonaniu płaskie czoło ma mniejszy nacisk.",
         "a joint in tension without a tendon or bolts; no accurate mould: a sideways offset hurts a saddle more than an angle error. With perfect workmanship a flat face has lower contact pressure."),
        ("lico prostopadle do ściskania, łagodna krzywizna, promienie obu czół prawie równe; cięgno przez środek; sprawdź nacisk i rozłupywanie głowicy.",
         "face perpendicular to the compression, gentle curvature, nearly equal radii on both faces; tendon through the centre; check contact pressure and splitting of the head."),
        ("`condyle_tendon` robi kulę albo siodło wokół kanału (rodzaj wybiera z pola naprężeń), `voussoir_wedge` klin z siodłowym licem. Nacisku kontaktowego program nie liczy. Styki eksperymentalnego podziału prefabrykatów traktuj jak płaskie.",
         "`condyle_tendon` makes a ball or a saddle around the duct (chosen from the stress field), `voussoir_wedge` a wedge with a saddle face. Contact pressure is not computed. Treat the joints of the experimental precast splitter as flat."),
        ("siodłowe stawy ma nasada kciuka i szyja ptaków (?).", "the base of the thumb and bird necks have saddle joints (?)."),
        ("czoło x = c·y·z (oś skręcona o 45°) pasuje do samego siebie po obrocie, więc wystarcza jedna wkładka formy. W kładce E2 (c = 1,25 1/m) siodło zniosło klin ok. 2 mrad, a płaskie czoło 0,4 mrad. Przesunięcie w bok nadal groźne: przy 1,5 mm nacisk był na granicy. Sztywniejsza przekładka podnosi szczyt nacisku.",
         "a face x = c·y·z (axes turned by 45°) fits itself after rotation, so one mould insert is enough. In footbridge E2 (c = 1.25 1/m) the saddle took a wedge error of about 2 mrad, a flat face 0.4 mrad. A sideways offset stays dangerous: at 1.5 mm the pressure was at its limit. A stiffer pad raises the peak pressure."),
    ),
    Card(
        "seam", r"\bsz(ew|wy|wu|wem)\b|\bseam|suture|ma[lł][zż]|\bclam|je[zż]ow|urchin|[lł]usk|po[lł][oó]w[ek]|two halves|p[lł]yt(y|ek) (sk|pow)",
        ("Szew małża i płyty jeżowca", "Clam seam and sea-urchin plates"),
        ("dwie skorupy lub wiele płyt, które mają pracować razem na ścinanie.", "two shells or many plates that must act together in shear."),
        ("szew bez docisku: fala sama się nie zaciska, potrzebne są śruby lub cięgno; zginanie w poprzek krawędzi płyt.",
         "a seam without clamping: a wave does not tighten itself, it needs bolts or a tendon; bending across plate edges."),
        ("fala przenosi przesuw bokami zębów, więc jej zbocza ustaw w poprzek siły ścinającej; ściana przy szwie grubsza; w węźle spotykają się trzy płyty, nie cztery; podkładka miękka na styku, zęby na dużą siłę.",
         "the flanks of the teeth carry the slip, so set them across the shear force; thicken the wall at the seam; let three plates meet at a node, not four; a soft pad at the contact, teeth for the large force."),
        ("podział do druku (etap 4, tryb Auto) daje jedną falę przez całe cięcie, a w płytach od 6 mm szew pancerza `grown_suture`, wsuwany z boku i zaczepiający. Nie ma gotowego szwu wzdłuż zakrzywionej krawędzi dwóch skorup ze śrubami i podkładką: narysuj go albo zrób poza programem.",
         "the split for printing (stage 4, tryb Auto) gives one wave through the whole cut, and in plates from 6 mm a shell suture `grown_suture` that slides in from the side and hooks. There is no ready seam along the curved edge of two shells with bolts and a pad: draw it or make it elsewhere."),
        ("zęby zawiasu małży blokują przesuw, a płyty jeżowca łączą się krawędziami (?).", "clam hinge teeth block slip, and sea-urchin plates join along their edges (?)."),
        ("fala z = A·cos(2πx/λ) ma największe nachylenie tan θ = 2πA/λ. Przesuw na docisk, który przenosi bez poślizgu: (t + μ)/(1 − t·μ), gdzie t ≈ 0,8·tan θ, a μ to tarcie z zapasem. Kładka G: A = 13 cm, λ = 1,48 m, więc 29°; na folii wychodzi 0,68, a potrzeba było 0,39. Miękka podkładka zabrała śrubom do 72% naciągu, sztywna zaprawa na folii poniżej 1%. Śruby gęściej przy podporach, bo tam przesuw jest największy.",
         "a wave z = A·cos(2πx/λ) has the steepest slope tan θ = 2πA/λ. Slip force per clamping force it carries without sliding: (t + μ)/(1 − t·μ), with t ≈ 0.8·tan θ and μ the friction with a margin. Footbridge G: A = 13 cm, λ = 1.48 m, so 29°; on a foil this gives 0.68 against 0.39 needed. A soft pad took up to 72% of the bolt preload, stiff grout on a foil less than 1%. Put bolts closer near the supports, where the slip force is largest."),
    ),
    Card(
        "slits", r"szczelin|\bslit(s|ted)?\b|\bgills?\b|skrzel|wachlarz|\bfan of|str[aą]k|\bseed ?pod",
        ("Wachlarz szczelin i okno z sił", "Fan of slits and a window from forces"),
        ("wysoka ściana lub muszla niosąca jak belka, która ma dać światło i widok.", "a tall wall or shell acting as a beam that should give light and views."),
        ("ściana ściskana na całej powierzchni; otwory przy podporze bez pogrubienia brzegu.", "a wall in compression all over; openings near a support without a thicker rim."),
        ("ścinanie belki jest zerowe w środku i największe przy podporach: duże okno w środku, ku podporom coraz węższe i krótsze szczeliny, przy samej podporze ściana pełna. Szczelina leży wzdłuż ściskania; między szczelinami zostają pasma, brzeg jest pogrubiony, końce okrągłe.",
         "beam shear is zero at mid-span and largest at the supports: a large window in the middle, narrower and shorter slits towards the supports, a solid wall at the support itself. A slit lies along the compression; bands stay between slits, rims are thicker, ends are round."),
        ("układ wskaże `POST /api/fenestration/beso` na płaskiej ścianie; na zakrzywioną przenieś go sam. Potem `final_check` z `load_cases` `half_x-` i `side_y+`.",
         "`POST /api/fenestration/beso` suggests the layout on a flat wall; transfer it to a curved one yourself. Then `final_check` with `load_cases` `half_x-` and `side_y+`."),
        ("łupina strąka jest cienka i otwiera się tam, gdzie mało pracuje (?).", "a pod is thin and opens where it works little (?)."),
        ("pasma między szczelinami bywają rozciągane: policz σ1, nie tylko naprężenie zastępcze. W kładce F-2 cięgno w każdym paśmie zmniejszyło udział ścian powyżej 3,8 MPa z 4,3 do 2,1%, ale dołożyło sił pod kotwami. Największe naprężenie siedzi w narożu między oknem a pierwszą szczeliną.",
         "bands between slits may be in tension: compute σ1, not only the equivalent stress. In footbridge F-2 a tendon in every band cut the share of wall above 3.8 MPa from 4.3 to 2.1%, but added force under the anchorages. The highest stress sits in the corner between the window and the first slit."),
    ),
    Card(
        "elements", r"element|monta[zż]|assembl|transport|prefab|precast|d[zź]wig(?!ar)|\bcranes?\b|sk[lł]adan|rozbieral|dismant|dziel|podzia|split",
        ("Podział na elementy i montaż", "Elements and assembly"),
        ("obiekt większy niż forma, samochód lub dźwig albo taki, który ma się dać rozebrać.", "an object larger than the mould, lorry or crane, or one that has to be taken apart."),
        ("mała rzecz drukowana lub odlewana w całości.", "a small thing printed or cast in one go."),
        ("tnij tam, gdzie siła przez cięcie jest mała, i prostopadle do ściskania; szwy dwóch warstw przesuń względem siebie. Element ma być jednym kawałkiem i wychodzić z formy; dąż do jednej formy na wiele sztuk.",
         "cut where the force across the cut is small, and square to the compression; stagger the seams of two layers. An element must be one piece and leave its mould; aim for one mould used many times."),
        ("`final_check` liczy złożoną bryłę jak jednolitą. Osobne elementy podaj przy wczytaniu bryły jako `parts`: zobaczysz je rozsunięte, ale nie będą liczone. Podział pod stół drukarki to osobne narzędzie.",
         "`final_check` treats the assembled body as one piece. Give separate elements as `parts` when importing the body: you see them exploded, but they are not analysed. Splitting for a printer bed is a separate tool."),
        check=("masa = objętość × gęstość; moment dźwigu = masa × wysięg. Element po cięciu przez okno bywa dwoma kawałkami: policz je. Każdy etap montażu to osobny układ: w kładce G krytyczny był pierwszy naciąg samej dolnej skorupy, więc naciąg i opuszczanie szły na zmianę.",
               "mass = volume × density; crane moment = mass × reach. An element cut through a window may be two pieces: count them. Every stage of assembly is a structure of its own: in footbridge G the critical one was the first stressing of the lower shell alone, so stressing and lowering went in turns."),
    ),
    Card(
        "wall", r"[sś]cian[aeęy] (no[sś]|z ok|z otw)|elewac|fa[cç]ade|\bwindows?\b|okn[aoi]|otwor[yów]* w [sś]cian|a[zż]ur|openwork|li[sś][cć]|\bleaf|venation|tarcz",
        ("Ściana z otworami jak liść", "Wall with openings, like a leaf"),
        ("tarcza obciążona w swojej płaszczyźnie, w której otwory i tak są potrzebne.", "a wall loaded in its plane that needs openings anyway."),
        ("ściana parta z boku bez żeber; otwory tylko dla ozdoby w miejscu dużych sił.", "a wall pushed sideways without ribs; decorative openings where forces are large."),
        ("zostaw żyły wzdłuż ściskania i rozciągania, zaokrąglij naroża, nad otworem łuk; zadaj udział materiału, nie udział okien.",
         "keep veins along compression and tension, round the corners, put an arch over each opening; set the share of material, not the share of windows."),
        ("`POST /api/fenestration/beso` liczy otwory w tarczy; w spec krzywa `kind: wall` z `wall_data`.",
         "`POST /api/fenestration/beso` computes openings in a wall; in the spec use a `kind: wall` stroke with `wall_data`."),
        check=("cel „40% okien” dał ścianę o 49% cięższą od zwykłej, bo reszta prawie nie pracowała; cel 30% materiału wyrównał wynik. Otwór ponad ok. 4 m² podziel drugą żyłą wzdłuż sił. Szczelinę węższą niż ok. 0,35 m zamknij, bo szyby nie osadzisz. Nad wejściem łuk eliptyczny styczny do boków: naroże prostokąta albo paraboli podniosło szczyt naprężenia o ok. 20%. Udział okien mierz na gotowej bryle: przejścia między żyłami go zmniejszają.",
               "a goal of “40% windows” gave a wall 49% heavier than an ordinary one, because the rest hardly worked; a goal of 30% material made them equal. Divide an opening above about 4 m² with a second vein along the forces. Close a slit narrower than about 0.35 m, no pane fits there. Over an entrance use an elliptic arch tangent to the sides: the corner of a rectangle or parabola raised the peak stress by about 20%. Measure the share of windows on the finished body: the transitions between veins reduce it."),
    ),
    Card(
        "standing", r"krzes|fotel|\bsto[lł](u|em|y|ek|ik\w*)?\b|taboret|\bsof[aęy]\b|[lł][aą]wk|rega[lł]|stoja[ck]|\bmebl|\bchair|\bstool|\btable\b|\bbench\b|shelving|furniture|\bdesk|biurk|\bstand\b",
        ("Rzecz, która stoi i ktoś się o nią opiera", "A thing that stands and is leaned on"),
        ("stoi luzem na podłodze i nosi człowieka albo ciężar przy krawędzi.", "it stands loose on the floor and carries a person or a weight near its edge."),
        ("rzecz przykręcona do ściany lub podłogi.", "a thing bolted to a wall or a floor."),
        ("obrys stóp ma sięgać dalej niż miejsce, w którym ktoś naciska. Dwie podpory w jednej linii przewracają się na bok. Stopa niewiele szersza od podpory, inaczej wychodzi talerz.",
         "the outline of the feet reaches further than the place where somebody presses. Two supports in one line fall over sideways. A foot is only a little wider than its support, or it turns into a disc."),
        ("stopy to strefy `ground_contact`; final_check liczy przewrócenie i poślizg (`floor_friction`). Siadanie na brzegu i pchnięcie z boku podaj w `load_cases` razem z ciężarem, który wtedy działa dalej.",
         "feet are `ground_contact` zones; final_check computes tipping and sliding (`floor_friction`). Give sitting on the edge and a push from the side in `load_cases`, together with the weight that goes on acting then."),
        check=("przewrócenie: ciężar × odległość od krawędzi stóp musi przewyższać siłę × jej ramię. Stół na dwóch słupach ze stopami ±70 mm przewracał się; stopy sięgające ±390 mm utrzymały 1 kN na krawędzi blatu. Większa wersja tej samej rzeczy (k razy) przy tej samej sile: naprężenie spada jak k², masa rośnie jak k³.",
               "tipping: weight × distance from the edge of the feet must exceed the force × its lever arm. A table on two posts with feet of ±70 mm fell over; feet reaching ±390 mm held 1 kN at the edge of the top. A larger version of the same thing (k times) under the same force: the stress falls as k², the mass grows as k³."),
    ),
    Card(
        "print", r"\bdruk|\bwydruk|\bprint(ed|er|ing)?\b|filament|\bpla\b|\bpetg\b|dysz|nozzle|makiet|scale model",
        ("Druk 3D i makieta", "3D print and scale model"),
        ("rzecz albo makieta z drukarki.", "a thing or a scale model from a printer."),
        ("koncepcja, której nie ograniczają dzisiejsze maszyny.", "a concept that is not limited by the machines of today."),
        ("ułóż ją tak, żeby rozciąganie biegło wzdłuż warstw: ten sam wspornik na boku niósł w obliczeniach 2 razy więcej niż na płasko. Cienki słupek drukowany na stojąco pęka między warstwami: pogrub go albo drukuj pełny. Makieta: ścianka od 1,2 mm, pręt od 2 mm, pogrubione w projekcie, a nie w pliku STL.",
         "lay it so that tension runs along the layers: the same bracket on its side carried in the analysis twice as much as flat. A thin post printed upright breaks between the layers: thicken it or print it solid. Scale model: walls from 1.2 mm, bars from 2 mm, thickened in the design and not in the STL file."),
        ("`design_scope: print_3d` pilnuje stołu, dyszy i zwisów, a raport druku porównuje sześć ustawień. Wytrzymałość jest już obniżona o słabsze warstwy; dokładniej liczy `orthotropic_print_axis` w final_check. Luz łączeń wyrastających z formy: 0,10 mm.",
         "`design_scope: print_3d` watches the bed, nozzle and overhangs, and the print report compares six positions. The strength is already lowered for the weaker layers; `orthotropic_print_axis` in final_check is more exact. Gap of joints that grow out of the form: 0.10 mm."),
        check=("ciężar, który wisi miesiącami: licz ok. 40% krótkotrwałej wytrzymałości plastiku (przybliżona reguła). Mała próbka ma względnie grubsze ścianki, więc nie przeliczaj jej wprost na duży obiekt. Próba niszcząca: co najmniej 3 sztuki z tym samym profilem; pęknięcie wzdłuż warstwy mówi o druku, nie o kształcie.",
               "a weight that hangs for months: count on about 40% of the short-time strength of plastic (a rule of thumb). A small sample has relatively thicker walls, so do not scale it directly to a large object. Breaking test: at least 3 pieces with the same profile; a crack along a layer tells about the print, not about the shape."),
    ),
    Card(
        "people", r"\bdom(u|em|ek|ku|y)?\b|\bhouse|budyn|building|mieszka|dwelling|\bpok[oó]j|\brooms?\b|\bhal[aięy]\b|\bhall\b|pi[eę]tr|schod|\bstairs?\b",
        ("Miejsce dla ludzi i światło", "Room for people and light"),
        ("obiekt, w którym się chodzi, mieszka albo pracuje.", "a building where people walk, live or work."),
        ("przedmiot; dach, pod który nikt nie wchodzi.", "an object; a roof nobody walks under."),
        ("najpierw wyznacz przejścia, drzwi i wolną wysokość nad każdym stopniem, dopiero potem podpory i gałęzie: w budynku na jednym drzewie to schody, a nie siły, ustaliły wysokość rozgałęzień. Otwory dawaj tam, gdzie materiał mało pracuje. W pokoju mieszkalnym okna to w Polsce co najmniej 1/8 podłogi.",
         "first set the passages, doors and the free height over every step, only then supports and branches: in a building on one tree the stairs, not the forces, set the height of the forks. Put openings where the material works little. In a living room windows make at least 1/8 of the floor (Polish rule)."),
        ("wolne miejsce podaj jako strefy `keep_out`, zanim narysujesz podpory. `POST /api/architectural/tree_support` przyjmuje `clearance_zones` i omija je gałęziami.",
         "give the free room as `keep_out` zones before you draw the supports. `POST /api/architectural/tree_support` takes `clearance_zones` and leads the branches around them."),
        check=("schody: 2 × wysokość + głębokość stopnia = 60–65 cm. Porównanie ze zwykłym budynkiem jest uczciwe, gdy oba mają to samo: po doliczeniu ściany fundamentowej różnica betonu zmieniła się z +16 na +1,6%. Zysk drzewa bywa w wolnej podłodze, nie w betonie (−29% wobec ścian nośnych, +14% wobec płyty na 12 słupach).",
               "stairs: 2 × rise + tread = 60–65 cm. A comparison with an ordinary building is fair when both have the same parts: with the foundation wall counted the difference in concrete changed from +16 to +1.6%. The gain of a tree may be the free floor, not the concrete (−29% against bearing walls, +14% against a slab on 12 columns)."),
    ),
    Card(
        "pitfalls", r"wytrzyma|no[sś]no|obci[aą][zż]|\bloads?\b|strength|\bsafety|\bkg\b|\bkn\b|\bkpa\b|stress|napr[eę][zż]|final_check|sprawd[zź]",
        ("Pułapki przy liczeniu", "Pitfalls when checking"),
        ("zawsze, gdy podajesz liczby.", "whenever you give numbers."),
        ("", ""),
        ("najcieńszy pręt lub płyta ≥ 3 elementy MES; strefy `load` i podpory kładź na pełnym materiale, nie w otworze; małe strefy, bo same dokładają materiał i sztywność.",
         "thinnest bar or plate ≥ 3 FEM elements; put `load` and support zones on solid material, not in a hole; keep them small, they add material and stiffness."),
        ("`surface_pressure_kpa` na płycie to ciśnienie × jej rzut, zachodzące płyty liczą się raz: nie dubluj go strefą `load`; ta płyta sama jest miejscem siły, które bryła łączy z podporami. Przypadek `point` liczy samą siłę `P`, bez płyt i stref. Przy `model_scale` > 1 siły i kPa podawaj dla obiektu, wymiary dla modelu. Wiele podpór `xyz` daje fałszywe naprężenia od temperatury. final_check nie zna sprężenia, kontaktu ani rys w betonie.",
         "`surface_pressure_kpa` on a plate is pressure × its plan area and overlapping plates count once: do not repeat it with a `load` zone; the plate itself is the loaded place the body joins to the supports. A `point` case has the force `P` alone, without plates and zones. With `model_scale` > 1 give forces and kPa for the real object, dimensions for the model. Many `xyz` supports cause false thermal stress. final_check knows no prestress, contact or concrete cracking."),
    ),
    Card(
        "criteria", r"por[oó]wn|wariant|compar|\bvariant|koncepc|concept|ocen|evaluat|architekt|architect|budyn|building",
        ("Kryteria wartości", "Value criteria"),
        ("wybór wariantu i ocena projektu.", "choosing a variant and judging a design."),
        ("ranking według jednej liczby, np. samej masy.", "ranking by one number, such as mass alone."),
        ("oceń równorzędnie: materiał i wytrzymałość; wykonanie, transport, demontaż; proces; oryginalność; zalety z kształtu; użyteczność; wygląd na obrazie; środowisko i koszt życia. Porównaj z rozwiązaniem klasycznym z tym samym zadaniem i podaj też, gdzie klasyk wygrywa. Powiedz, czy to projekt na dziś, czy koncepcja przyszłości.",
         "judge side by side: material and strength; fabrication, transport, dismantling; process; originality; benefits of the shape; use; looks in a picture; environment and life-cycle cost. Compare with a conventional solution for the same task and say where it wins. State whether this is for today or a concept for the future."),
        ("", ""),
    ),
)

@dataclass(frozen=True)
class Step:
    """One step of the work and the proof its gate looks at (the gate: `biotopo.ai.concept_process`)."""

    id: str
    title: Tuple[str, str]
    do: Tuple[str, str]
    proof: Tuple[str, str]
    simple: bool = False                                         # also in the short procedure for simple things


PROCESS: Tuple[Step, ...] = (
    Step("forces", ("Siły i warunki", "Forces and conditions"),
         ("Wypisz obciążenia i podpory, policz reakcje, opisz drogę sił i najgorsze układy. Powiedz, w czym projekt ma wygrać.",
          "List loads and supports, compute reactions, describe the load path and the worst arrangements. Say where the design should win."),
         ("siły i reakcje w niutonach: program sprawdza, czy się równoważą", "forces and reactions in newtons: the program checks that they balance"), True),
    Step("variants", ("Co najmniej trzy różne formy", "At least three different forms"),
         ("Zaprojektuj formy o różnej zasadzie, a nie trzy rozmiary jednej, i zbuduj je generatorem. Podgląd dróg sił może podpowiedzieć następną. Prosta belka może być jedną z nich tylko jako punkt odniesienia.",
          "Design forms with different principles, not three sizes of one, and build them with the generator. The preview of the force paths may suggest another. A plain beam may be one of them only as a reference."),
         ("obraz i co najmniej jedna policzona liczba dla każdej; obrazy muszą się różnić", "a picture and at least one computed number for each; the pictures must differ")),
    Step("choice", ("Wybór", "Choice"),
         ("Oceń każdą formę we wszystkich kolumnach wartości, wygląd z obrazu. Napisz, dlaczego odpadły pozostałe.",
          "Judge each form in every value column, looks from the picture. Write why the others were rejected."),
         ("oceny 1–5 w ośmiu kolumnach dla każdej formy i powód odrzucenia", "marks 1–5 in eight columns for every form and the reason for each rejection")),
    Step("development", ("Rozwinięcie", "Development"),
         ("Elementy, styki i kolejność montażu. Jeśli rzecz jest w jednym kawałku, powiedz to i idź dalej.",
          "Elements, joints and the order of assembly. If the thing is one piece, say so and move on."),
         ("lista elementów z masą i wymiarami: program porównuje sumę mas z bryłą", "a list of elements with mass and size: the program compares the total mass with the body")),
    Step("check", ("Kontrola bryły", "Check of the body"),
         ("Zbuduj bryłę generatorem programu i uruchom kontrolę. Wynik „nie wytrzyma” też jest wynikiem: popraw formę albo pokaż go uczciwie.",
          "Build the body with the generator of the program and run the check. “Does not hold” is a result, too: improve the form or show it honestly."),
         ("wynik kontroli zapisany przez program dla tej bryły i tych obciążeń", "the result recorded by the program for this body and these loads"), True),
    Step("card", ("Karta koncepcji", "Concept card"),
         ("Idea jednym zdaniem, porównanie ze zwykłym rozwiązaniem i jego założenia, ryzyka, lista dla projektanta.",
          "The idea in one sentence, a comparison with the ordinary solution and its assumptions, risks, the list for the engineer."),
         ("liczby z podanym źródłem; różnice liczy program", "numbers with their source; the program computes the differences"), True),
)

CRITERIA: Tuple[Tuple[str, Tuple[str, str]], ...] = (
    ("material", ("materiał i wytrzymałość", "material and strength")), ("fabrication", ("wykonanie, transport, demontaż", "fabrication, transport, dismantling")),
    ("process", ("proces projektowy", "design process")), ("originality", ("oryginalność", "originality")), ("shape", ("zalety z kształtu", "benefits of the shape")),
    ("use", ("użyteczność", "use")), ("looks", ("wygląd", "looks")), ("environment", ("środowisko i koszt życia", "environment and life-cycle cost")),
)


def process_text(lang: str = "pl", scope: str = "full") -> str:
    """The procedure as text: long for objects, short (three steps) for a hook or a holder."""
    i = 1 if _lang(lang) == "en" else 0
    steps = [s for s in PROCESS if scope != "simple" or s.simple]
    head = (("KOLEJNOŚĆ PRACY (krótka, dla prostej rzeczy)", "ORDER OF WORK (short, for a simple thing)") if scope == "simple" else
            ("KOLEJNOŚĆ PRACY (pełna: karta koncepcji i wybór z kilku form; zwykłe zlecenie to jedna forma i co najmniej jedna runda poprawek)", "ORDER OF WORK (full: a concept card and a choice between forms; an ordinary task is one form and at least one round of corrections)"))[i]
    rows = [f"{n}. {s.title[i]}. {s.do[i]} {('Dowód', 'Proof')[i]}: {s.proof[i]}." for n, s in enumerate(steps, 1)]
    tail = ("Krok wolno pominąć, ale tylko jawnie, z powodem: powód trafia na kartę koncepcji. Program sprawdza dowody, nie zapewnienia.",
            "A step may be skipped, but only openly, with a reason: the reason goes on the concept card. The program checks proofs, not assurances.")[i]
    return "\n".join([head, *rows, tail])


_BY_ID: Dict[str, Card] = {c.id: c for c in CARDS}
MAX_CARDS = 3


def _lang(lang: Optional[str]) -> str:
    return "en" if str(lang or "pl").lower().startswith("en") else "pl"


def _fold(text: str) -> str:
    """Lower case without Polish diacritics, because people often type without them."""
    return str(text or "").lower().translate(str.maketrans("ąćęłńóśźż", "acelnoszz"))


_KEYS = {c.id: re.compile(_fold(c.keys)) for c in CARDS}


def guess_lang(text: str) -> str:
    """'pl' when the text has Polish letters or common Polish words, else 'en' (empty text: 'pl')."""
    t = str(text or "").lower()
    if not t.strip() or re.search(r"[ąćęłńóśźż]", t):
        return "pl"
    return "pl" if re.search(r"\b(na|ze|dla|oraz|jak|zaprojektuj|zrob|krzeslo|uchwyt|wspornik|kladka|stojak|stol|hak|belka)\b", t) else "en"


def select_cards(task: str, spec: Any = None, max_cards: int = MAX_CARDS) -> List[Card]:
    """Cards that match the task text (and, for an existing design, its loads), best match first."""
    text = _fold(task)
    if guess_lang(task) == "en":
        text = re.sub(r"\bmost\b", " ", text)       # English "most", not the Polish word for a bridge
    scored = []
    for order, card in enumerate(CARDS):
        hits = {m.group(0) for m in _KEYS[card.id].finditer(text)}
        score = float(len(hits))
        if card.id == "pitfalls":
            score = min(score, 1.0) * 0.5          # general advice gives way to a matching structural principle
            if spec is not None and any(float(getattr(s, "surface_pressure_kpa", 0.0) or 0.0) > 0.0 for s in getattr(spec, "strokes", ()) or ()):
                score = max(score, 0.5)
        elif card.id == "criteria":
            score = min(score, 1.0) * 0.4
        if score > 0.0:
            scored.append((-score, order, card))
    return [c for _s, _o, c in sorted(scored, key=lambda r: r[:2])[: max(0, int(max_cards))]]


def get_cards(ids: Sequence[str]) -> List[Card]:
    unknown = [i for i in ids if i not in _BY_ID]
    if unknown:
        raise KeyError(f"unknown knowledge card: {', '.join(unknown)}; available: {', '.join(_BY_ID)}")
    return [_BY_ID[i] for i in ids]


def knowledge_block(task: str = "", spec: Any = None, lang: Optional[str] = None, max_cards: int = MAX_CARDS, own_code: bool = False) -> str:
    """Core method plus the cards for this task, ready to paste into a prompt."""
    lg = _lang(lang) if lang else guess_lang(task)
    parts = [CORE[lg]] + [c.text(lg, own_code) for c in select_cards(task, spec, max_cards)]
    return "\n\n".join(parts) + "\n"


def knowledge_index(lang: str = "pl") -> List[Dict[str, str]]:
    i = 1 if _lang(lang) == "en" else 0
    return [{"id": c.id, "title": c.title[i], "when": c.use[i]} for c in CARDS]


def knowledge_full(lang: str = "pl") -> str:
    lg = _lang(lang)
    return "\n\n".join([CORE[lg], look_block(lg), process_text(lg)] + [c.text(lg, own_code=True) for c in CARDS]) + "\n"

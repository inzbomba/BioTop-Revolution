/** People and laws of nature. Facts checked on 2026-12-23; the sources are with the mock-up of 1.7. */
import { L, en, esc } from './core.js';

const image = (name) => `<img src="/static/atlas/img/wz-${name}.webp" alt="" loading="lazy">`;
export const GROUPS = [['Żywe ciało i wzrost', 'Living bodies and growth', 'p-arboreal_canopy'], ['Łuki, powłoki, mosty', 'Arches, shells, bridges', 'b-tension_membrane'], ['Matematyka natury', 'The maths of nature', 'p-nautilus_spiral'], ['Komputer, który szuka kształtu', 'The computer that searches for shape', 'p-spinodoid']];
/** id: [group, name, years, PL, EN, picture, pattern of the program to use] */
const PEOPLE = {
  wolff: [0, 'Julius Wolff', '1836–1902', 'Kość gęstnieje tam, gdzie pracuje, a ubywa jej tam, gdzie nie ma obciążenia.', 'Bone grows denser where it works and thins out where it carries nothing.', 'kosc', 'trabecular_bone'],
  roux: [0, 'Wilhelm Roux', '1850–1924', 'Badał, jak kości i ścięgna dopasowują budowę do pracy, którą wykonują.', 'He studied how bones and tendons adapt their build to the work they do.', 'kosc', 'trabecular_bone'],
  culmann: [0, 'Karl Culmann, Georg Hermann von Meyer', '1821–1881, 1815–1892', 'Anatom narysował beleczki w kości udowej. Inżynier rozpoznał w nich linie sił zakrzywionego dźwigu.', 'An anatomist drew the struts in a thigh bone. An engineer recognised the force lines of a curved crane.', 'kosc', 'trabecular_bone'],
  thompson: [0, 'D’Arcy Wentworth Thompson', '1860–1948', 'W książce „On Growth and Form” (1917) opisał kształty zwierząt i roślin językiem sił i matematyki.', 'In “On Growth and Form” (1917) he described the shapes of animals and plants through forces and maths.', 'nautilus', 'nautilus_spiral'],
  mattheck: [0, 'Claus Mattheck', ['ur. 1947', 'b. 1947'], 'Zauważył, że drzewo dokłada drewna tam, gdzie jest najbardziej obciążone. Uczy tego konstruktorów.', 'He noticed that a tree adds wood where it is loaded most, and teaches engineers to do the same.', 'lisc', 'plant_venation'],
  gaudi: [1, 'Antoni Gaudí', '1852–1926', 'Wieszał model ze sznurków i ciężarków. Odwrócony do góry nogami pokazywał łuki, które są tylko ściskane.', 'He hung a model of strings and weights. Turned upside down, it showed arches that are only pressed.', 'korzenie', 'arboreal_canopy'],
  otto: [1, 'Frei Otto', '1925–2015', 'Szukał lekkich dachów w błonach i sieciach. Tak powstał dach stadionu olimpijskiego w Monachium (1972).', 'He looked for light roofs in membranes and nets, such as the 1972 Olympic stadium roof in Munich.', 'voronoi', 'voronoi_truss'],
  fuller: [1, 'Buckminster Fuller', '1895–1983', 'Kopuła z trójkątów: duży ciężar dzieli się na wiele krótkich prętów.', 'A dome of triangles: a large load is shared by many short bars.', 'okrzemka', 'honeycomb_diatom'],
  nervi: [1, 'Pier Luigi Nervi', '1891–1979', 'Projektował cienkie żelbetowe dachy i stropy, w których żebra prowadzą siły do podpór.', 'He designed thin concrete roofs and floors whose ribs lead the forces to the supports.', 'lisc', 'plant_venation'],
  candela: [1, 'Félix Candela', '1910–1997', 'Budował cienkie żelbetowe łupiny. Wygięte w dwie strony są sztywne bez grubych belek.', 'He built thin concrete shells. Curved both ways, they are stiff without heavy beams.', 'nautilus', 'nautilus_spiral'],
  calatrava: [1, 'Santiago Calatrava', ['ur. 1951', 'b. 1951'], 'Jego mosty i dworce przypominają żywe organizmy: żebra, skrzydła, kręgosłupy.', 'His bridges and stations resemble living things: ribs, wings, spines.', 'bambus', 'bamboo_nodes'],
  schwarz: [2, 'Hermann Amandus Schwarz', '1843–1921', 'Opisał gładkie powierzchnie, które powtarzają się w przestrzeni we wszystkich kierunkach.', 'He described smooth surfaces that repeat through space in every direction.', 'schwarzp', 'schwarz_p'],
  schoen: [2, 'Alan Schoen', '1924–2023', 'Odkrył gyroid, powierzchnię bez ani jednej prostej linii. Podobna jest w łuskach skrzydeł motyli.', 'He discovered the gyroid, a surface without a single straight line. Butterfly wing scales have a similar one.', 'gyroid', 'gyroid'],
  voronoy: [2, 'Georgy Voronoy', '1868–1908', 'Podział przestrzeni na komórki: każdy punkt należy do najbliższego środka. Przypomina to pianę.', 'Space divided into cells: each point belongs to its nearest centre. It resembles foam.', 'voronoi', 'voronoi_truss'],
  turing: [2, 'Alan Turing', '1912–1954', 'W 1952 roku opisał, jak dwie mieszające się substancje mogą same ułożyć się w pasy i plamy.', 'In 1952 he described how two mingling substances can arrange themselves into stripes and spots.', 'spinodoid', 'spinodoid'],
  haeckel: [2, 'Ernst Haeckel', '1834–1919', 'Rysował szkielety morskich stworzeń. Tablice zebrał w „Kunstformen der Natur”.', 'He drew the skeletons of sea creatures and gathered the plates in “Kunstformen der Natur”.', 'euplectella', 'euplectella_glass'],
  mandelbrot: [2, 'Benoit Mandelbrot', '1924–2010', 'Nazwał fraktalami kształty, w których część przypomina całość, jak gałąź i drzewo.', 'He gave the name fractal to shapes whose parts resemble the whole, like a branch and its tree.', 'korzenie', 'arboreal_canopy'],
  bouligand: [2, 'Yves Bouligand', '', 'Od jego nazwiska pochodzi nazwa budowy pancerza kraba: warstwy włókien, każda trochę obrócona.', 'A crab shell’s build is named after him: layers of fibres, each one slightly turned.', 'bouligand', 'bouligand_helicoid'],
  bendsoe: [3, 'Martin Bendsøe, Noboru Kikuchi', '1988', 'Opisali, jak komputer może sam rozłożyć materiał w bryle. Na tym opiera się dzisiejsza optymalizacja kształtu.', 'They described how a computer can place the material by itself. Today’s shape optimisation builds on it.', 'kosc', 'trabecular_bone'],
  sigmund: [3, 'Ole Sigmund', ['ur. 1966', 'b. 1966'], 'Rozwija optymalizację kształtu. Razem z Bendsøe napisał jej podstawowy podręcznik (2003).', 'He develops shape optimisation. With Bendsøe he wrote its standard textbook (2003).', 'auksetyk', 'auxetic'],
  holland: [3, 'John Holland, Max Welling, Yee Whye Teh', '1975, 2011', 'Holland przeniósł dobór naturalny do programów. Welling i Teh dodali do szukania odrobinę losowego szumu.', 'Holland brought natural selection into software. Welling and Teh added a little random noise to the search.', 'samo', ''],
};

export function person(id) {
  const p = PEOPLE[id];
  if (!p) return null;
  const [group, name, years, pl, english, picture, pattern] = p;
  return { id, group, name, years: Array.isArray(years) ? years[en() ? 1 : 0] : years, text: en() ? english : pl, pattern, image: picture === 'samo' ? '' : image(picture) };
}
export const people = (group) => Object.keys(PEOPLE).map(person).filter((p) => p.group === group);

/** Texts on the pages of QuantumIdea: [title, one sentence, address, picture], each in the language of the screen. */
const TEXTS = [
  [['Stwarzanie zamiast drukowania 3D', 'Creating Instead of 3D Printing'], ['Materiał jest tylko tam, gdzie płyną siły. Druk to etap, nie cel.', 'Material only where the forces flow. Printing is a stage, not the goal.'], ['https://quantumidea.pl/2020/02/04/ewolucja-druku-3d-stwarzarka-kolejny-poziomu-abstrakcji-procesu-produkcji/', 'https://quantumidea.tech/2026/10/27/creating-instead-of-3d-printing/'], 'kosc'],
  [['Stwarzarka organiczna', 'The Organic Creator: How to Grow a Chair'], ['Po co ścinać las na krzesła, skoro krzesło mogłoby wyrosnąć?', 'Why cut down a forest for chairs if a chair could simply grow?'], ['https://quantumidea.pl/2019/08/08/stwarzarka-organiczna/', 'https://quantumidea.tech/2026/12/09/organic-creator-grow-a-chair/'], 'korzenie'],
  [['V rewolucja przemysłowa', 'The Fifth Industrial Revolution'], ['Podajesz cel, nie rysunek. I dlaczego kąt prosty przegrywa.', 'You state the goal, not the drawing. And why the right angle loses.'], ['https://quantumidea.pl/2026/10/23/piata-rewolucja-przemyslowa/', 'https://quantumidea.tech/2026/10/23/fifth-industrial-revolution/'], 'gyroid'],
  [['Matematyka materialna', 'Material Mathematics'], ['A gdyby liczby wprost stawały się przedmiotami?', 'What if numbers turned directly into objects?'], ['https://quantumidea.pl/2020/05/16/matematyka-materialna/', 'https://quantumidea.tech/2026/12/09/material-mathematics/'], 'nautilus'],
  [['Wszystko jest informacją', 'Everything Is Information'], ['Glony, piorun, drzewo: jedna zasada rozgałęzienia.', 'Algae, lightning, trees: one rule of branching.'], ['https://quantumidea.pl/2020/06/07/wszystko-jest-informacja-informacja-jest-wszystkim/', 'https://quantumidea.tech/2026/10/28/everything-is-information/'], 'lisc'],
  [['Fabrykowalny szalunek tekstylny', 'Fabricable Fabric Formwork'], ['Łuk łańcuchowy i płynne drzewo: beton bez prostych desek.', 'The catenary arch and a liquid tree: concrete without straight boards.'], ['https://quantumidea.pl/2020/09/23/fabrykowalny-szalunek-tekstylny/', 'https://quantumidea.tech/2020/09/23/fabricable-fabric-formwork/'], 'bambus'],
  [['Dlaczego zacząłem?', 'Why I started?'], ['Opowiada Michał Baran, jubiler, który szuka innej techniki.', 'Told by Michał Baran, a jeweller in search of another technique.'], ['https://quantumidea.pl/2020/08/23/dlaczego-zaczalem/', 'https://quantumidea.tech/2020/08/23/why-i-started/'], 'okrzemka'],
  [['Wysokociśnieniowa pianka zbrojona', 'High pressure reinforced foam'], ['Dlaczego beton lubi ściskanie, a stal rozciąganie. I co lżejszego.', 'Why concrete likes pressing and steel likes pulling. And something lighter.'], ['https://quantumidea.pl/2020/09/16/wysokocisnieniowa-pianka-zbrojona-kompozyt-jak-zelbet/', 'https://quantumidea.tech/2020/09/16/high-pressure-composite-foam/'], 'voronoi'],
];
export const texts = () => TEXTS.map(([title, about, url, picture]) => `<a class="text-card" href="${L(...url)}" target="_blank" rel="noopener">${image(picture)}<span><b>${esc(L(...title))}</b><small>${esc(L(...about))}</small></span></a>`).join('');

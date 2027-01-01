/** Studio, bionics and structure: patterns from nature, builds and what is inside, one of each or a mix; how much material, and how alive the body is. */
import { L, acts, changes, say, set, st, toast } from './core.js';
import { post } from './api.js';
import { work } from './program.js';
import { FOLLOW, amount, flip, group, inReal, note, openLab, partOf, pick, put, slider, value } from './settings.js';
import { icon } from './icons.js';
import { cutaway } from './insides.js';

/** [id, picture, PL, EN, sentence PL, sentence EN] */
export const PATTERNS = [
  ['trabecular_bone', 'kosc', 'Kość', 'Bone', 'Beleczki jak w kości, gęstsze tam, gdzie siły są większe.', 'Struts as in a bone, denser where the forces are larger.'], ['gyroid', 'gyroid', 'Gyroid', 'Gyroid', 'Gładka fala bez prostych linii, tak samo mocna w każdą stronę.', 'A smooth wave without straight lines, equally strong every way.'],
  ['voronoi_truss', 'voronoi', 'Voronoi', 'Voronoi', 'Komórki jak w pianie: lekko i dużo prześwitów.', 'Cells as in foam: light, with many openings.'], ['plant_venation', 'lisc', 'Liść', 'Leaf', 'Żyłki rozchodzą się od podpory jak w liściu.', 'Veins spread from the support as in a leaf.'],
  ['bamboo_nodes', 'bambus', 'Bambus', 'Bamboo', 'Komory z przegrodami jak w łodydze.', 'Chambers with partitions as in a stem.'], ['euplectella_glass', 'euplectella', 'Euplectella', 'Euplectella', 'Krata ze skosami jak w szklanej gąbce.', 'A lattice with diagonals, as in a glass sponge.'],
  ['nautilus_spiral', 'nautilus', 'Nautilus', 'Nautilus', 'Komory i skręt jak w muszli.', 'Chambers and a twist as in a shell.'], ['honeycomb_diatom', 'okrzemka', 'Okrzemka', 'Diatom', 'Sześciokąty: najwięcej pola przy najkrótszych ściankach.', 'Hexagons: the most area for the shortest walls.'],
  ['solid', 'gladka', 'Gładka', 'Smooth', 'Bez wzoru: czysta, gładka forma.', 'No pattern: a clean, smooth form.'], ['arboreal_canopy', 'korzenie', 'Korzenie', 'Roots', 'Rozgałęzienia jak konary i korzenie, które zbierają ciężar.', 'Branching like boughs and roots that gather the load.'],
  ['bouligand_helicoid', 'bouligand', 'Pancerz kraba', 'Crab shell', 'Warstwy, każda trochę obrócona. W przyrodzie dobrze znosi uderzenia.', 'Layers, each one slightly turned. In nature it takes blows well.'], ['schwarz_p', 'schwarzp', 'Schwarz P', 'Schwarz P', 'Okrągłe przejścia na wylot w trzech kierunkach.', 'Round passages right through in three directions.'],
  ['schwarz_d', 'schwarzd', 'Schwarz D', 'Schwarz D', 'Splątane kanały jak w sieci diamentu, w płycie sztywniejsze niż Schwarz P.', 'Tangled channels as in a diamond, in a plate stiffer than Schwarz P.'], ['spinodoid', 'spinodoid', 'Spinodoid', 'Spinodoid', 'Nieregularne fale, jak wzory, które układają się same.', 'Irregular waves, like patterns that arrange themselves.'],
  ['auxetic', 'auksetyk', 'Auksetyk', 'Auxetic', 'Ściśnięty robi się węższy, a nie grubszy. Dobrze tłumi.', 'Pressed, it gets narrower instead of thicker. It dampens well.'],
];
export const BUILDS = [
  ['solid_shell', 'Pełna', 'Solid', 'Zamknięta, gładka bryła.', 'A closed, smooth body.'], ['openwork_lattice', 'Ażur', 'Openwork', 'Otwarta na wylot, z ramką dookoła.', 'Open right through, with a rim round it.'],
  ['skeletal_truss', 'Kratownica', 'Truss', 'Same pręty: pasy i skosy.', 'Only bars: chords and diagonals.'], ['exoskeleton_ribs', 'Żebra na zewnątrz', 'Ribs outside', 'Cienka ścianka, a na niej żebra tam, gdzie płyną siły.', 'A thin wall with ribs on it where the forces run.'],
  ['double_skin', 'Dwie ścianki', 'Two skins', 'Dwie cienkie skóry i kratka między nimi: sztywno i lekko.', 'Two thin skins with a lattice between them: stiff and light.'], ['ribbed_monocoque', 'Skorupa z żebrami', 'Ribbed shell', 'Od przodu gładko, od tyłu głębokie żebra. Za drobna dla cienkich płyt.', 'Smooth in front, deep ribs behind. Too fine for thin plates.'],
  ['graded_cellular', 'Coraz luźniej', 'Ever looser', 'Od pełnej przy siłach do luźnych komórek tam, gdzie spokojnie.', 'From full at the forces to loose cells where it is calm.'], ['geodesic_diagrid', 'Siatka z trójkątów', 'Net of triangles', 'Żebra w trzech kierunkach, jak w kopule.', 'Ribs in three directions, as in a dome.'],
  ['tension_membrane', 'Błona i łuki', 'Skin and arches', 'Mocne łuki na brzegach, a między nimi cienka napięta błona.', 'Strong arches at the edges and a thin stretched skin between them.'], ['hyper_spatial', 'Poza obrysem', 'Beyond the outline', 'Skręcone łuki i przypory wychodzą poza zadany kształt.', 'Twisted arches and buttresses leave the given shape.'],
];
const LAWS = [['simp', 'sztywność', 'stiffness', 'Jak najmniej się ugina przy tej samej ilości materiału.', 'It bends as little as possible for the same material.'], ['stress_constrained', 'równe naprężenia', 'even stresses', 'Dokłada materiału tam, gdzie zapas jest za mały.', 'It adds material where the margin is too small.'],
  ['bone_remodeling', 'jak kość', 'like bone', 'Gęstnieje tam, gdzie pracuje, i ubywa tam, gdzie odpoczywa.', 'It grows dense where it works and thins out where it rests.'], ['sko_tree', 'jak drzewo', 'like a tree', 'Wycina to, co prawie nie pracuje, i zaokrągla karby.', 'It cuts away what hardly works and rounds the notches.'],
  ['force_form', 'forma z sił', 'form from forces', 'Każda siła osobno, rządzi najgorsza. Lita, gładka część, najsztywniejsza przy zadanej masie.', 'Every force on its own, the worst one leads. A solid, smooth part, the stiffest for its mass.']];
/** The words of this department for the codes of the project. */
export const buildName = (id) => { const b = BUILDS.find((q) => q[0] === id); return b ? L(b[1], b[2]) : L('Mieszanka budów', 'A mix of builds'); };
export const patternName = (id) => { const p = PATTERNS.find((q) => q[0] === id); return p ? L(p[2], p[3]) : L('kilka wzorów', 'several patterns'); };
/** [id, PL, EN, sentence PL, sentence EN]; the pictures are cuts through a body (insides.js). */
const INSIDE = [['trabecular_bone', 'Beleczki', 'Struts', 'Jak w kości: gęściej tam, gdzie siły są większe.', 'As in a bone: denser where the forces are larger.'], ['tpms_minimal', 'Fale', 'Waves', 'Gładkie fale, tak samo mocne w każdą stronę.', 'Smooth waves, equally strong every way.'], ['cellular_spinodoid', 'Piana', 'Foam', 'Nieregularne komórki: lekko i dobrze tłumi.', 'Irregular cells: light, and it dampens well.'],
  ['avian_pneumatic', 'Przegrody', 'Partitions', 'Jak kość ptaka: pusto, a w środku kilka ścianek.', 'As the bone of a bird: hollow, with a few walls inside.'], ['hollow_shell', 'Pusto', 'Hollow', 'Sama skorupa, w środku nic. Najlżej.', 'Only the shell, nothing inside. The lightest.'], ['micro_truss', 'Kratownica', 'Truss', 'Drobne trójkąty z cienkich prętów.', 'Small triangles of thin bars.'],
  ['fgm_field', 'Coraz luźniej', 'Ever looser', 'Płynnie od gęstego przy siłach do luźnego tam, gdzie spokojnie.', 'Smoothly from dense at the forces to loose where it is calm.'], ['fractal_vascular', 'Kanały', 'Channels', 'Pełno, a w środku rozgałęzione kanały.', 'Solid, with branching channels inside.'], ['structural_foam', 'Drobna piana', 'Fine foam', 'Równa, drobna piana konstrukcyjna.', 'An even, fine structural foam.'],
  ['fiber_reinforced_foam', 'Piana z włóknami', 'Foam with fibres', 'Drobna piana, a w niej mocne włókna.', 'A fine foam with strong fibres in it.'], ['monolithic_solid', 'Pełno', 'Solid', 'Lity materiał, bez pustych miejsc. Najcięższe.', 'Full material without voids. The heaviest.']];

// ---------------------------------------------------------------- one or several: the project keeps the word hybrid_mix and a list beside it
const MIXED = { 'bionic.bio_pattern': 'bionic.bio_patterns_mix', 'bionic.construction_mode': 'bionic.construction_modes_mix', 'optimizer.method': 'optimizer.methods_mix', 'bionic.internal_core_mode': 'bionic.internal_core_modes_mix' };
FOLLOW['bionic.bio_pattern'] = (p) => (p === 'hybrid_mix' ? { 'bionic.bio_patterns_mix': [], 'bionic.strategy_weights': {} } : { 'bionic.bio_patterns_mix': [], 'bionic.strategy_weights': {} });
for (const [path, list] of Object.entries(MIXED)) FOLLOW[path] ||= () => ({ [list]: [] });
export const many = (path) => value(path) === 'hybrid_mix' || Boolean(openLab().mixing?.[path]);
export const chosen = (path) => (value(path) === 'hybrid_mix' ? value(MIXED[path]) || [] : [null, 'auto_supreme', 'auto'].includes(value(path)) ? [] : [value(path)]);
export const shares = () => { const list = chosen('bionic.bio_pattern'), w = value('bionic.strategy_weights') || {}, total = list.reduce((t, id) => t + (w[id] || 0), 0); return Object.fromEntries(list.map((id) => [id, total > 0 ? (w[id] || 0) / total : 1 / list.length])); };
const even = (list) => Object.fromEntries(list.map((id) => [id, Number((1 / list.length).toFixed(4))]));
const ALONE = new Set(['force_form']);                                // a road of its own: it cannot be a share of a mix
function mixIn(path, id) {
  const list = chosen(path).filter((q) => !ALONE.has(q)), next = list.includes(id) ? list.filter((q) => q !== id) : [...list, id];
  if (!next.length) return;
  if (next.length === 1) { put(path, next[0]); return; }
  put(path, 'hybrid_mix');
  put(MIXED[path], next);
  if (path === 'bionic.bio_pattern') put('bionic.strategy_weights', even(next));
  partOf(path, [MIXED[path], 'bionic.strategy_weights'].slice(0, path === 'bionic.bio_pattern' ? 2 : 1));
}
/** How much a pattern carries and what it gives the eye: measured on samples, kept in data/patterns.json. */
export function worth(list) {
  const known = list.filter((id) => st.patterns?.patterns[id]);
  if (!known.length) return '';
  const one = (id) => { const p = st.patterns.patterns[id]; return `<div><dt>${L('Siły', 'Forces')}</dt><dd>${say(p.carries)}</dd></div><div><dt>${L('Oko', 'Eye')}</dt><dd>${say(p.eye)}</dd></div><div><dt>${L('Gdzie', 'Where')}</dt><dd>${say(p.where)}</dd></div>`; };
  return `<dl class="worth${known.length > 1 ? ' names' : ''}">${known.length === 1 ? one(known[0]) : known.map((id) => `<div><dt>${patternName(id)}</dt><dd>${say(st.patterns.patterns[id].carries)}</dd></div>`).join('')}</dl><details data-keep="worth"><summary>${L('Skąd to wiemy', 'How we know')}</summary><p class="quiet">${say(st.patterns.about)}${value('bionic.construction_mode') === 'solid_shell' && !known.includes('solid') ? ` ${L('Przy budowie „Pełna” wzór bywa tylko płytkim rysunkiem na powierzchni.', 'With the build “Solid” a pattern is often only a shallow drawing on the surface.')}` : ''}</p></details>`;
}
const how = (path, auto) => `<div class="pair">${[['one', L('Jeden', 'One')], ['many', L('Kilka naraz', 'Several')], ['auto', L('Program dobierze', 'The program picks')]].map(([k, t]) => `<button data-act="mixing|${path}|${k}|${auto}" aria-pressed="${k === (value(path) === auto ? 'auto' : many(path) ? 'many' : 'one')}">${t}</button>`).join('')}</div>`;
const about = (list, path, several, auto) => { if (value(path) === null) return note(L('Nic nie wybierasz: dobierze AI.', 'You choose nothing: the AI does.')); if (many(path)) return note(several); const on = list.find((q) => q[0] === value(path)); return note(on ? L(on.at(-2), on.at(-1)) : auto); };
const tile = (path, id, on, inside) => `<button data-act="${many(path) ? 'lab-mix' : 'lab-set'}|${path}|${id}" aria-pressed="${on}">${inside}</button>`;

const buildTiles = () => { const path = 'bionic.construction_mode', list = chosen(path); return `${how(path, 'auto_supreme')}<div class="icons">${BUILDS.map(([id, pl, e]) => tile(path, id, list.includes(id), `${icon(`b-${id}`, 'big')}<span>${L(pl, e)}</span>`)).join('')}</div>${about(BUILDS, path, L('Mocniejsza budowa trafi tam, gdzie siły są duże, lżejsza tam, gdzie spokojnie.', 'The stronger build goes where the forces are high, the lighter one where it is calm.'), L('Program miesza budowy według sił.', 'The program mixes the builds by the forces.'))}`; };
/** What is inside, as tiles with a cut through the body. */
const insideTiles = (sentence) => { const path = 'bionic.internal_core_mode', on = chosen(path), one = !many(path) && INSIDE.find((q) => q[0] === on[0]); return `<div class="wordy"><b>${L('Wnętrze', 'Inside')}</b>${how(path, 'auto')}<div class="cells three-in insides">${INSIDE.map(([id, pl, e, about, aboutEn]) => `<button data-act="${many(path) ? 'lab-mix' : 'lab-set'}|${path}|${id}" aria-pressed="${on.includes(id)}" title="${L(about, aboutEn)}">${cutaway(id)}<span>${L(pl, e)}</span></button>`).join('')}</div>${one ? `<p>${L(one[3], one[4])}</p>` : ''}${note(sentence)}</div>`; };
const words = (path, list, name, auto, sentence) => { const on = chosen(path); return `<div class="wordy"><b>${name}</b>${how(path, auto)}${many(path) ? `<div class="chips">${list.filter(([id]) => !ALONE.has(id)).map(([id, pl, e]) => `<button data-act="lab-mix|${path}|${id}" aria-pressed="${on.includes(id)}">${L(pl, e)}</button>`).join('')}</div>` : value(path) === auto ? '' : `<select data-in="lab-pick|${path}" data-key="lab-${path}" aria-label="${name}">${list.map(([id, pl, e]) => `<option value="${id}"${value(path) === id ? ' selected' : ''}>${L(pl, e)}</option>`).join('')}</select>`}${note(sentence)}</div>`; };
/** The tail of a slider (range, unit, sentence, scale) for a length of the model. */
const realSlider = (range, about) => { const [r, unit, { scale = 1 }] = inReal(range); return [r, unit, about, scale]; };
const pct = (path, pic, name, sentence) => slider(path, pic, name, [0, 100, 5], '%', sentence, 100);

const fromFile = () => !st.fresh && Boolean(st.program.spec.external_body);
/** What is needed now and then, under the panel “pattern and build”. */
export const bionicsMore = () => (fromFile() ? '' : `${chosen('bionic.bio_pattern').length ? group('p-trabecular_bone', L('O tym wzorze', 'About this pattern'), `${about(PATTERNS, 'bionic.bio_pattern', L('Każdy wzór dostanie miejsca, w których najlepiej pracuje.', 'Each pattern gets the places where it works best.'), '')}${worth(chosen('bionic.bio_pattern'))}`) : ''}${group('b-exoskeleton_ribs', L('Budowa: jedna albo kilka', 'Build: one or several'), buildTiles())}${furtherSets()}`);

/** A smooth body drawn with bars and plates has the thickness of its parts; the four sliders of the amount would do nothing there. */
/** Drawn with bars and plates, not grown between supports and forces (biotopo/alive.py: drawn). */
export const drawn = () => { const parts = st.fresh ? [] : (st.program?.spec?.strokes || []).filter((q) => q.kind !== 'cutout'); return parts.length >= 3 || parts.some((q) => ['shell', 'wall', 'plate', 'ring'].includes(q.kind)); };
export const drawnSmooth = () => drawn() && value('bionic.bio_pattern') === 'solid' && !many('bionic.bio_pattern') && value('optimizer.method') !== 'force_form';
function furtherSets() { return `${group('xray', L('Co jest w środku', 'What is inside'), `${insideTiles(L('Widać je po przecięciu. Przy „Do druku dziś” trafi do pliku tylko wtedy, gdy wybierzesz „Kość w środku” w dziale Druk.', 'You see it when the body is cut. With “To print today” it goes into the file only if you choose “Bone inside” under Printing.'))}
      ${pct('bionic.internal_core_expansion', 'apart', L('Grubiej, ale luźniej w środku', 'Thicker, but looser inside'), L('Bryła puchnie, a środek robi się lżejszy, jak w kości ptaka. Grubsza trudniej się wygina.', 'The body swells and its inside gets lighter, as in the bone of a bird. A thicker one is harder to bend.'))}
      ${value('bionic.internal_core_expansion') > 0 ? `${pick('bionic.core_expansion_mode', L('Gdzie puchnie', 'Where it swells'), [['stress_adaptive', 'tam, gdzie są siły', 'where the forces are'], ['iso_mass', 'wszędzie, przy tej samej masie', 'everywhere, with the same mass'], ['uniform', 'wszędzie po równo', 'everywhere evenly']])}${flip('bionic.anisotropic_bending_expansion', L('Tylko w stronę, w którą się gnie', 'Only the way it bends'), L('Przekrój robi się owalny, jak belka postawiona na sztorc.', 'The section becomes oval, like a beam set on edge.'))}` : ''}
      ${pct('bionic.avian_core_reinforcement', 'p-bamboo_nodes', L('Przegrody w pustym środku', 'Partitions in a hollow inside'), L('Skośne ścianki jak w kości ptaka: cienka rura się nie zapadnie.', 'Slanted walls as in the bone of a bird: a thin tube does not cave in.'))}
      ${flip('bionic.epiphysis_diaphysis_gradient', L('Gęściej przy końcach', 'Denser at the ends'), L('Jak w kości: gąbka przy podporach i śrubach, lekki trzon pośrodku.', 'As in a bone: sponge at supports and screws, a light shaft between them.'))}`)}
    ${group('growth', L('Gałęzie i kierunek wzoru', 'Branches and the way of the pattern'), `${pct('bionic.organic_warp_strength', 'smoother', L('Nierówność jak w naturze', 'Uneven as in nature'), L('Wzór przestaje się powtarzać co do milimetra.', 'The pattern stops repeating to the millimetre.'))}${flip('bionic.added_branches', L('Program może dodać własne gałęzie', 'The program may add branches of its own'), L('Wyłączone: zostają tylko te z projektu.', 'Off: only those of the design stay.'))}${flip('bionic.wolff_field_align', L('Wzór układa się wzdłuż sił', 'The pattern follows the forces'), L('Jak beleczki w kości. Wyłączone: wzór leży równo.', 'Like the struts of a bone. Off: the pattern lies straight.'))}`)}
    ${group('cell', L('Kanały i drugi materiał', 'Channels and a second material'), `${flip('bionic.murray_vascular_channels', L('Kanały w środku jak żyły', 'Channels inside like veins'), L('Na wodę, powietrze albo kable. Rozgałęziają się coraz cieniej.', 'For water, air or cables. They branch ever thinner.'))}${value('bionic.murray_vascular_channels') ? slider('bionic.vascular_root_mm', 'cell', L('Grubość głównego kanału', 'Size of the main channel'), ...realSlider([1.2, 30, 0.2], L('Promień na wejściu, dalej kanały są cieńsze.', 'The radius at the entrance; further on the channels are thinner.'))) : ''}
      ${flip('bionic.tensegrity_dual_material', L('Kość i ścięgna: dwa pliki', 'Bone and tendons: two files'), L('Twardy materiał tam, gdzie ściska, elastyczny tam, gdzie ciągnie. Dla drukarki na dwa materiały.', 'A hard material where it is pressed, a flexible one where it is pulled. For a printer with two materials.'))}${!st.fresh && st.program.spec.bionic.tensegrity_dual_material ? `<button class="second" data-act="file|tensegrity_zip">${icon('parts-zip')}${L('Pobierz dwa pliki', 'Download the two files')}</button>` : ''}`)}
    ${group('mesh', L('Dokładność bryły', 'Precision of the body'), `${pick('bionic.mesh_quality', L('Gładkość', 'Smoothness'), [['draft', 'szkic, najszybciej', 'draft, the quickest'], ['standard', 'zwykła', 'standard'], ['high', 'wysoka', 'high'], ['ultra', 'najwyższa, najdłużej', 'the highest, the longest']], L('Wyższa pokazuje drobniejszy wzór i trwa dłużej.', 'A higher one shows a finer pattern and takes longer.'))}${slider('bionic.organic_blend_radius', 'smoother', L('Łagodność przejść', 'Softness of the joins'), ...realSlider([1.5, 60, 0.5], L('Im więcej, tym szerzej części zlewają się ze sobą.', 'The more, the wider the parts flow into one another.')))}
      ${flip('bionic.exact_cad_booleans', L('Ostre otwory i krawędzie', 'Sharp holes and edges'), L('Otwory na śruby wychodzą co do dziesiątki milimetra.', 'Screw holes come out to a tenth of a millimetre.'))}${flip('bionic.flat_base_cut', L('Płaski spód', 'A flat underside'), L('Stoi równo na podłodze i na stole drukarki.', 'It stands level on the floor and on the bed of the printer.'))}`)}
    ${group('p-spinodoid', L('Jak program szuka kształtu', 'How the program looks for the shape'), `${words('optimizer.method', LAWS, L('Czego szuka', 'What it looks for'), 'auto_supreme', (() => { const l = LAWS.find((q) => q[0] === value('optimizer.method')); return l ? L(l[3], l[4]) : L('Kilka zasad naraz, każda tam, gdzie pasuje.', 'Several rules at once, each where it fits.'); })())}
      ${amount('optimizer.random_seed', L('Numer próby', 'Number of the attempt'), '', [0, 999999, 1], L('Inny numer daje trochę inny kształt. Ten sam numer powtarza go dokładnie.', 'Another number gives a slightly different shape. The same number repeats it exactly.'))}<button class="link" data-act="seed">${icon('spin')}${L('Wylosuj inny numer', 'Draw another number')}</button>
      ${slider('optimizer.perturbation_strength', 'wind', L('Ile przypadku na początku', 'How much chance at the start'), [0, 40, 2], '%', L('Trochę szumu pomaga znaleźć lepszą drogę dla sił.', 'A little noise helps to find a better way for the forces.'), 100)}${slider('optimizer.spatial_dropout_rate', 'holes', L('Ile miejsc zakryć na próbę', 'How many places to cover for a trial'), [0, 30, 2], '%', L('Program musi wtedy poszukać innej drogi.', 'The program then has to look for another way.'), 100)}`)}
    ${group('p-honeycomb_diatom', L('Dobór naturalny', 'Natural selection'), `${note(L('Program tworzy kilka brył, krzyżuje najlepsze i powtarza. Trwa kilka minut. Dostajesz zwycięzcę.', 'The program makes several bodies, crosses the best ones and repeats. It takes a few minutes. You get the winner.'))}${amount('optimizer.ga_population_size', L('Ile brył w pokoleniu', 'Bodies in a generation'), '', [4, 16, 1])}${amount('optimizer.ga_generations', L('Ile pokoleń', 'Generations'), '', [1, 10, 1])}${slider('optimizer.ga_mutation_rate', 'imagination', L('Jak bardzo dzieci różnią się od rodziców', 'How much children differ from their parents'), [5, 80, 5], '%', '', 100)}
      ${flip('optimizer.genetic_enabled', L('Przy każdej budowie', 'At every build'), L('Każda budowa potrwa wtedy wiele razy dłużej.', 'Every build then takes many times longer.'))}${st.fresh ? '' : `<button class="second" data-act="evolve">${icon('growth')}${L('Uruchom raz', 'Run it once')}</button>`}`)}`; }

inputsShare();
function inputsShare() {
  changes['lab-share'] = (v, e) => {
    const id = e.dataset.in.split('|')[1], w = shares(), mine = Math.min(0.95, Math.max(0.05, Number(v) / 100)), rest = Object.keys(w).filter((k) => k !== id), total = rest.reduce((t, k) => t + w[k], 0) || 1;
    const next = Object.fromEntries(rest.map((k) => [k, Number(((w[k] / total) * (1 - mine)).toFixed(4))]));
    next[id] = Number((1 - Object.values(next).reduce((t, x) => t + x, 0)).toFixed(4));      // together exactly one
    put('bionic.strategy_weights', next);
    partOf('bionic.bio_pattern', !st.fresh && value('bionic.bio_pattern') === st.program.spec.bionic.bio_pattern ? [] : ['bionic.strategy_weights']);
    set({});
  };
}
Object.assign(acts, {
  'lab-all': () => { openLab().all = !openLab().all; set({}); },
  'lab-mix': (a) => { mixIn(...a.split('|')); set({}); },
  mixing: (a) => {
    const [path, k, auto] = a.split('|'), lab = openLab(), list = chosen(path), first = { 'bionic.bio_pattern': 'trabecular_bone', 'bionic.construction_mode': 'solid_shell', 'optimizer.method': 'simp', 'bionic.internal_core_mode': 'trabecular_bone' }[path];
    lab.mixing = { ...lab.mixing, [path]: k === 'many' };
    if (k === 'auto') put(path, auto); else if (k === 'one' && (list.length !== 1 || value(path) === 'hybrid_mix')) put(path, list[0] || first); else if (k === 'many' && !list.length) put(path, first);
    set({});
  },
  seed: () => { put('optimizer.random_seed', Math.floor(Math.random() * 1e6)); set({}); },
  evolve: () => work('rebuild', () => post('/api/evolve', { population_size: value('optimizer.ga_population_size'), generations: value('optimizer.ga_generations'), mutation_rate: value('optimizer.ga_mutation_rate'), stop_at_stage: 4 }), { title: L('Dobór naturalny', 'Natural selection') }).catch((e) => toast(e.message, 9000)),
});

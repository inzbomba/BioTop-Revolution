/** Studio, printing and joints: the printer, how the body is divided, how the parts hold together, what is in the file, and the calibration. */
import { L, acts, changes, en, esc, inputs, num, set, st, toast } from './core.js';
import { post, remove } from './api.js';
import { split } from './program.js';
import { divided, partsSentence, printerName, printerSelect, report, showParts } from './parts.js';
import { STORES, FOLLOW, all, amount, before, choice, flip, group, note, openLab, pick, put, slider, unsent, value } from './settings.js';
import { POINTED, pointButton } from './places.js';
import { icon } from './icons.js';

// ---------------------------------------------------------------- the request of a division (POST /api/stage/print_prep), under the names it has there
const GROWN = ['grown_bud', 'grown_liana', 'grown_calyx', 'grown_suture', 'bio_wave_2d'];
/** What the project remembers of its last division; a division without a mode was one style for the whole body. */
STORES.split = () => {
  const s = st.program?.split_settings;
  return { split_mode: s ? s.split_mode || 'whole' : 'auto', split_style: 'bio_wave_2d', mix_styles: GROWN, seam_clearance_mm: null, stress_guided: true, add_dowel_pins: true, split_trigger: 'bed_overflow', target_modules: 5, swell_seams: false, seam_look: 'visible', bone_core: null, cut_places: [], custom_cut_axis: null, custom_cut_offset_mm: 0, joinery_target: 'direct_print', ...Object.fromEntries(Object.entries(s || {}).filter(([k, v]) => k !== 'split_mode' && v !== null)) };
};
const ONE_PIECE_STYLES = ['voussoir_wedge', 'osteomorphic_tia', 'condyle_tendon', 'tapered_dovetail', 'branch_bayonet'];
const v = (k) => value(`split.${k}`);
export const splitWaiting = () => Object.keys(openLab().split || {}).length + (st.printer ? 1 : 0);
/** Only what the chosen way of joining uses; `substitute`: the program may put a glued joint of its choice where the wanted one does not fit. */
export function splitRequest(substitute = false) {
  const mode = v('split_mode'), whole = mode === 'whole', out = { split_for_bed: true, split_style: whole || mode === 'manual' ? v('split_style') : 'bio_wave_2d', add_dowel_pins: v('add_dowel_pins'), stress_guided: v('stress_guided'), split_trigger: v('split_trigger') };
  if (v('seam_clearance_mm') !== null) out.seam_clearance_mm = v('seam_clearance_mm');
  if (!whole) { out.split_mode = mode; out.allow_substitute = substitute; if (v('swell_seams')) out.swell_seams = true; if (v('seam_look') === 'hidden') out.seam_look = 'hidden'; }
  if (mode === 'mix') out.mix_styles = v('mix_styles');
  if (['auto', 'manual'].includes(mode) && v('cut_places').length) out.cut_places = v('cut_places').map(({ point_mm, normal, cut, joint, clearance_mm, look, slide_direction }) => JSON.parse(JSON.stringify({ point_mm, normal, cut, joint, clearance_mm, look, slide_direction })));
  if (v('bone_core')) out.bone_core = v('bone_core');
  if (v('split_trigger') === 'intentional_modular') out.target_modules = v('target_modules');
  if (whole && ONE_PIECE_STYLES.includes(out.split_style)) out.joinery_target = v('joinery_target');
  if (v('custom_cut_axis')) { out.custom_cut_axis = v('custom_cut_axis'); out.custom_cut_offset_mm = v('custom_cut_offset_mm') || 0; }
  if (st.printer) out.printer_profile = st.printer;
  return out;
}

/** Divides the body as set here and shows the parts; a refusal stays under the button, with a way out when there is one. */
export async function divide(substitute = false) {
  const lab = openLab();
  if (v('split_mode') === 'mix' && v('mix_styles').length < 2) { lab.refused = { text: L('Zaznacz co najmniej dwa łączenia.', 'Mark at least two joints.') }; set({}); return; }
  lab.refused = null;
  const sent = { ...lab.split }, printer = st.printer, known = pointable() && v('cut_places').some((p) => p.glued);      // a place shown as „for glue” has been accepted with the layout
  const r = await split(splitRequest(substitute || known), (e) => { lab.refused = { text: e.message, substitute: Boolean(e.detail?.suggest?.or?.allow_substitute) && !substitute }; });
  if (!r) { set({}); return; }
  Object.assign(lab, { split: unsent(lab.split, sent), room: 'print' });
  Object.assign(st, { printer: st.printer === printer ? null : st.printer, how: 'apart', at: 0 });
  if (divided()) { st.layer = 'parts'; await showParts(); } else toast(report()?.bone_core ? L('Bryła została w jednym kawałku. Co wyszło w środku, jest na górze działu.', 'The body stays in one piece. What came out inside is at the top of the department.') : L('Cała bryła mieści się na stole, więc została w jednym kawałku. Części dostaniesz, gdy wskażesz miejsce cięcia albo wybierzesz podział na zadaną liczbę części.', 'The whole body fits the bed, so it stays in one piece. You get parts when you point at a place to cut or ask for a number of parts.'), 9000);
  set({});
}

// ---------------------------------------------------------------- joints
const JOINTS = {
  grown_bud: ['Pąk', 'Bud', 'Skręcone płatki. Wkręcasz do oporu, trzyma też przy ciągnięciu. Gałąź od 10 mm.', 'Twisted petals. You turn them until they stop; they also hold when pulled. A branch from 10 mm.'],
  grown_liana: ['Liana', 'Liana', 'Dwa długie pędy owinięte wokół siebie. Wkręcasz do oporu. Gałąź od 10 mm.', 'Two long shoots wound round each other. You turn them until they stop. A branch from 10 mm.'],
  grown_calyx: ['Kielich', 'Calyx', 'Wciskaj do drugiego kliknięcia. Po pierwszym można jeszcze rozłączyć, po drugim trzyma na stałe. Klika na gałęziach, nogach i grubszych belkach. Cienkie blaty i płyty wychodzą zwykle na klej, a program mówi dlaczego.', 'Push until the second click. After the first one it can still be taken apart, after the second one it holds for good. It clicks on branches, legs and thicker beams. Thin boards and plates usually end up glued, and the program says why.'],
  grown_smooth: ['Gładki kielich', 'Smooth calyx', 'Wciskaj do drugiego kliknięcia. Po pierwszym można jeszcze rozłączyć, po drugim trzyma na stałe. Skóra bez progu. Gałęzie, nogi i belki od 13 mm, okrągłe od 18 mm.', 'Push until the second click. After the first one it can still be taken apart, after the second one it holds for good. No step on the skin. Branches, legs and beams from 13 mm, round ones from 18 mm.'],
  grown_suture: ['Szew pancerza', 'Shell suture', 'Wsuwasz z boku, aż zaczepi. Dobry do płyt od 6 mm.', 'You slide it in from the side until it hooks. Good for plates from 6 mm.'],
  bio_wave_2d: ['Fala', 'Wave', 'Jedna fala przez całe cięcie. Ustawia części, trzyma je klej. Pasuje prawie wszędzie.', 'One wave through the whole cut. It lines the parts up, glue holds them. Fits almost anywhere.'],
  flat: ['Płaskie', 'Flat', 'Równe cięcie na klej. Najprostsze do oszlifowania.', 'A plain cut for glue. The easiest to sand.'],
};
const CLASSIC = [['osteomorphic_tia', 'Zazębienie do miejsc ściskanych', 'Interlock for pressed places'], ['tapered_dovetail', 'Jaskółczy ogon (od 16 mm)', 'Dovetail (from 16 mm)'], ['branch_bayonet', 'Bagnet: wsuń i obróć (od 10 mm)', 'Bayonet: push and turn (from 10 mm)'], ['locking_suture', 'Szew z zamkami (ścianka od 4 mm)', 'Suture with locks (wall from 4 mm)'], ['voussoir_wedge', 'Klin, jak w kamiennym łuku', 'Wedge, as in a stone arch'], ['organic_dovetail', 'Zaokrąglone zęby', 'Rounded teeth'], ['cranial_suture', 'Fala jak na czaszce', 'Wave as on a skull'], ['scarf_wave', 'Skośny szew falisty', 'Slanted wavy seam'], ['condyle_tendon', 'Kłykieć z cięgnem', 'Knuckle with a tendon']];
const picture = (id) => `<i class="joint" style="--joint:url('/static/icons/joints/${id === 'flat' ? 'bio_wave_2d' : id}.svg')"${id === 'flat' ? ' data-flat' : ''}></i>`;
export const jointWord = (id) => { const j = JOINTS[id] || CLASSIC.find((c) => c[0] === id)?.slice(1); return j ? L(j[0], j[1]) : L('program wybierze', 'the program picks'); };
const jointTiles = () => Object.entries(JOINTS).map(([id, [pl, e, p, q]]) => [id, picture(id), pl, e, p, q]);
function joints() {
  const mode = v('split_mode'), mix = v('mix_styles');
  if (mode === 'mix') return `<div class="icons">${jointTiles().filter(([id]) => id !== 'flat').map(([id, pic, pl, e]) => `<button data-act="joint-mix|${id}" aria-pressed="${mix.includes(id)}">${pic}<span>${L(pl, e)}</span></button>`).join('')}</div>${note(L(`Zaznaczone: ${mix.length}. Program rozda je po szwach, każdy szew dostanie jedno.`, `Marked: ${mix.length}. The program shares them out, one joint to a seam.`))}`;
  if (mode === 'manual') return `${choice('split.split_style', jointTiles())}${pick('split.split_style', L('Inne łączenie', 'Another joint'), [...(JOINTS[v('split_style')] ? [[v('split_style'), '–', '–']] : []), ...CLASSIC.filter(([id]) => id !== 'condyle_tendon')])}`;
  if (mode === 'whole') return `${pick('split.split_style', L('Łączenie', 'Joint'), [['bio_wave_2d', 'Fala', 'Wave'], ['flat', 'Płaskie', 'Flat'], ...CLASSIC.filter(([id]) => id !== 'locking_suture')])}${ONE_PIECE_STYLES.includes(v('split_style')) ? pick('split.joinery_target', L('Do czego', 'What for'), [['direct_print', 'Gotowe części', 'Finished parts'], ['segmented_formwork', 'Szalunek z kawałków', 'Formwork in pieces']], L('Szalunek dostaje miejsce na uszczelkę.', 'Formwork gets room for a gasket.')) : ''}`;
  return '';
}

// ---------------------------------------------------------------- what came of the division
const say = (o) => esc((en() ? o?.en : o?.pl) || '');
function coreView(r) {
  const core = r.bone_core?.section_url, notes = r.notices || [];
  return `${core ? `<figure class="core"><img src="${esc(core)}" alt="" loading="lazy"><figcaption class="quiet">${L('Przekrój: pusto tam, gdzie siły są małe.', 'A section: empty where the forces are small.')}</figcaption></figure>` : ''}${notes.length ? `<details data-keep="split-notes"><summary>${L(`Uwagi do części (${notes.length})`, `Notes on the parts (${notes.length})`)}</summary>${notes.map((n) => `<p class="quiet">${say(n)}</p>`).join('')}</details>` : ''}`;
}
function result() {
  const r = report();
  if (!divided()) return r?.bone_core ? group('p-trabecular_bone', r.bone_core.parts_spongy ? L('Bryła z kością w środku', 'The body with bone inside') : L('Bryła została pełna', 'The body stays full'), `${coreView(r)}<button class="second" data-act="file|split_zip">${icon('stl')}${L('Pobierz ją', 'Download it')}</button>`) : '';
  const ways = [['whole', L('Całość', 'Whole')], ['apart', L('Osobno', 'Apart')], ['beds', L('Na stołach', 'On the beds')]], now = st.layer === 'beds' ? 'beds' : st.layer === 'parts' ? st.how || 'apart' : 'form';
  const seams = r.seams || [];
  return group('apart', L('Gotowe części', 'The finished parts'), `<p>${partsSentence()}</p><div class="pair">${ways.map(([k, t]) => `<button data-act="lab-parts|${k}" aria-pressed="${now === k}">${t}</button>`).join('')}</div>
    <div class="row"><button class="second" data-act="lab-assemble">${icon('assemble')}${L('Składanie krok po kroku', 'Assembly step by step')}</button><button class="second" data-act="file|split_zip">${icon('parts-zip')}${L('Pobierz części', 'Download the parts')}</button></div>
    ${coreView(r)}
    ${seams.length ? `<details data-keep="seams"><summary>${L(`Dlaczego takie szwy (${seams.length})`, `Why these seams (${seams.length})`)}</summary><ul class="seams">${seams.map((s) => `<li><b>${L('Części', 'Parts')} ${esc(s.parts.join(L(' i ', ' and ')))}: ${say(s.name)}</b><p class="quiet">${say(s.why)}${s.visible_because ? ` ${L('Szew widać, bo', 'The seam shows, because')} ${say(s.visible_because)}.` : ''}</p></li>`).join('')}</ul></details>` : ''}`);
}
const refused = () => { const r = openLab().refused; return r ? `<div class="said-back" role="alert"><p class="warn">${esc(r.text)}</p>${r.substitute ? `<button class="second" data-act="lab-divide|1">${L('Daj tam łączenie na klej, które pasuje', 'Put a glued joint that fits there')}</button>` : ''}</div>` : ''; };

// ---------------------------------------------------------------- where the program would cut, before anything is cut
const pointable = () => ['auto', 'manual'].includes(v('split_mode'));
/** Asks for the layouts and puts the first one on the body; places set by hand stay. */
export async function proposeCuts(byHand = false) {
  const lab = openLab(), style = v('split_mode') === 'manual' && GROWN.concat('grown_smooth').includes(v('split_style')) ? v('split_style') : 'bio_wave_2d';
  if (!pointable() || lab.proposing || v('split_trigger') !== 'bed_overflow' || (!byHand && v('cut_places').some((p) => !p.why))) return;
  lab.proposing = true; lab.proposals = null; set({});
  try {
    lab.proposals = await post('/api/split/proposals', { split_style: style, ...(st.printer ? { printer_profile: st.printer } : {}) });
    const first = lab.proposals.layouts.find((q) => q.chosen);
    if (first) takeLayout(first.key); else if (!byHand) put('split.cut_places', []);
  } catch (e) { lab.proposals = null; if (byHand) toast(e.message, 8000); }
  lab.proposing = false; set({});
}
const takeLayout = (key) => {
  const lab = openLab(), q = lab.proposals?.layouts.find((x) => x.key === key);
  if (!q) return;
  put('split.cut_places', q.places.map((p) => ({ point_mm: p.point_mm, normal: p.normal, ...(p.cut === undefined ? {} : { cut: p.cut }), joint: 'auto', why: p.why, glued: p.clicks === false })));
  Object.assign(lab, { layout: key, cutPlace: null });
};
function proposed() {
  const lab = openLab(), got = lab.proposals;
  if (!pointable()) return '';
  if (lab.proposing) return note(L('Szukam dobrych miejsc podziału…', 'Looking for good places to divide…'));
  const ask = `<div class="row"><button class="second" data-act="cut-propose">${icon('cut')}${got ? L('Zaproponuj od nowa', 'Propose again') : L('Pokaż, gdzie podzielić', 'Show where to divide')}</button></div>`;
  if (!got) return ask;
  if (got.fits) return note(L('Cała bryła mieści się na stole, nie trzeba jej dzielić.', 'The whole body fits the bed; there is no need to divide it.'));
  if (!got.layouts.length) return `${note(say(got.why))}${ask}`;
  return `<div class="layouts" role="group" aria-label="${L('Układy cięć', 'Layouts of cuts')}">${got.layouts.map((q) => `<button data-act="cut-layout|${q.key}" aria-pressed="${lab.layout === q.key}"><img src="${esc(q.picture_url)}" alt="" loading="lazy"><b>${say(q.name)}</b><span>${say(q.why)}</span></button>`).join('')}</div>${ask}`;
}
const changedPrinter = changes.printer;
changes.printer = (x) => { changedPrinter(x); if (openLab().room === 'print') proposeCuts(); };

// ---------------------------------------------------------------- places to cut
const SLIDES = [[null, 'sama', 'by itself'], [[0, 0, -1], 'z góry', 'from above'], [[0, 0, 1], 'z dołu', 'from below'], [[1, 0, 0], 'od lewej', 'from the left'], [[-1, 0, 0], 'od prawej', 'from the right'], [[0, 1, 0], 'od przodu', 'from the front'], [[0, -1, 0], 'od tyłu', 'from the back']];
/** A place of the program lies on a cut with a number: the whole cut moves along, its other places keep their branches. A place of its own simply goes where it was put. */
POINTED['cut-move'] = ({ at }) => {
  const list = v('cut_places'), i = openLab().cutPlace, old = list[i];
  const by = old.cut === undefined ? 0 : old.normal.reduce((s, n, k) => s + n * (at[k] - old.point_mm[k]), 0);
  put('split.cut_places', list.map((p, j) => {
    if (old.cut !== undefined) { if (p.cut !== old.cut) return p; const { why, glued, ...rest } = p; return { ...rest, point_mm: p.point_mm.map((x, k) => Math.round((x + by * old.normal[k]) * 10) / 10) }; }
    if (j !== i) return p;
    const { why, glued, normal, ...rest } = p; return { ...rest, point_mm: at };
  }));
  openLab().layout = null;
};
POINTED.cut = ({ at }) => { openLab().layout = null; put('split.cut_places', [...v('cut_places'), { point_mm: at, joint: 'auto' }]); openLab().cutPlace = v('cut_places').length - 1; };
const option = (id, text, on) => `<option value="${esc(id)}"${on ? ' selected' : ''}>${text}</option>`;
function cuts() {
  const list = v('cut_places'), open = openLab().cutPlace;
  if (!['auto', 'manual'].includes(v('split_mode'))) return note(L('Miejsca wskazuje się przy „Samo” i „Ręcznie”.', 'Places are pointed at with “By itself” and “By hand”.'));
  return `${list.length ? `<ul class="places">${list.map((p, i) => `<li class="${open === i ? 'open' : ''}"><button data-act="cut-open|${i}" aria-expanded="${open === i}"><i>${i + 1}</i><b>${L('Cięcie', 'Cut')} ${i + 1}</b><span>${jointWord(p.joint)}</span></button>${open !== i ? '' : `<div class="place-edit">${p.why ? `<p class="quiet">${say(p.why)}</p>` : ''}
    <div class="row">${pointButton('cut-move', L('Przesuń: wskaż nowe miejsce', 'Move: point at a new place'), 'cut')}</div>
    <label><span>${L('Łączenie', 'Joint')}</span><select data-in="cut|${i}|joint" data-key="cut-${i}-joint">${option('auto', jointWord('auto'), p.joint === 'auto')}${Object.keys(JOINTS).map((id) => option(id, jointWord(id), p.joint === id)).join('')}</select></label>
    <label><span>${L('Luz', 'Gap')}</span><input type="number" inputmode="decimal" min="0.05" max="0.6" step="0.01" value="${p.clearance_mm ?? ''}" placeholder="${L('jak reszta', 'like the rest')}" data-in="cut|${i}|clearance_mm" data-key="cut-${i}-gap"><i>mm</i></label>
    <label><span>${L('Szew', 'Seam')}</span><select data-in="cut|${i}|look" data-key="cut-${i}-look">${[['', L('jak reszta', 'like the rest')], ['visible', L('widoczny', 'visible')], ['hidden', L('schowany', 'hidden')]].map(([id, t]) => option(id, t, (p.look || '') === id)).join('')}</select></label>
    <label><span>${L('Wsuwasz', 'Slides in')}</span><select data-in="cut|${i}|slide" data-key="cut-${i}-slide">${SLIDES.map(([d, pl, e]) => option(JSON.stringify(d), L(pl, e), JSON.stringify(p.slide_direction ?? null) === JSON.stringify(d))).join('')}</select></label>
    <button class="link" data-act="cut-drop|${i}">${icon('delete')}${L('Usuń to cięcie', 'Remove this cut')}</button></div>`}</li>`).join('')}</ul>` : note(L('Program tnie tam, gdzie siły są małe. Możesz sam wskazać gałąź, w poprzek której ma przejść cięcie. Gałąź trzymana z dwóch stron potrzebuje dwóch cięć.', 'The program cuts where the forces are small. You can point at the branch the cut should cross. A branch held on both sides needs two cuts.'))}<div class="row">${pointButton('cut', L('Wskaż miejsce cięcia', 'Point where to cut'), 'cut')}</div>`;
}
export const cutPins = () => v('cut_places').map((p, i) => `<div class="pin" data-pin-at="${p.point_mm.join(',')}"><button data-act="cut-open|${i}" aria-pressed="${openLab().cutPlace === i}" aria-label="${L('Cięcie', 'Cut')} ${i + 1}">${i + 1}</button></div>`).join('');

// ---------------------------------------------------------------- what is in the file, the printer, the calibration
const INSIDE = [['solid_slicer', 'fill', 'Pełna', 'Full', 'W pliku jest pełna bryła. Ile ma być w środku, ustawisz w programie drukarki.', 'The file holds a full body. You set how much is inside in the slicer.'],
  ['bionic_infill', 'p-trabecular_bone', 'Kość w środku', 'Bone inside', 'Gładka skórka, a w środku beleczki, gęstsze tam, gdzie bryła mocniej pracuje. Drukuj ze 100% wypełnienia.', 'A smooth skin with struts inside, denser where the body works harder. Print with 100% infill.'],
  ['hollow_shell', 'wall', 'Pusta skorupa', 'Empty shell', 'Sama ścianka, w środku nic. Lekko i szybko, ale słabiej.', 'Only the wall, nothing inside. Light and quick, but weaker.']];
FOLLOW['bionic.design_scope'] = (s) => (s === 'conceptual' ? { 'bionic.print_structure_mode': 'auto', 'bionic.formwork.enabled': false } : { 'bionic.print_structure_mode': 'solid_slicer' });
FOLLOW['bionic.print_structure_mode'] = (m) => (m === 'formwork_fill' ? { 'bionic.design_scope': 'print_3d', 'bionic.formwork.enabled': true } : m === 'auto' ? { 'bionic.formwork.enabled': false, 'bionic.hollow_wall_mm': 0 }
  : { 'bionic.design_scope': 'print_3d', 'bionic.formwork.enabled': false, 'bionic.hollow_wall_mm': m === 'hollow_shell' ? Math.max(1.2, st.program.spec.bionic.hollow_wall_mm || st.program.spec.bionic.cortical_shell_mm) : 0 });
FOLLOW['bionic.hollow_wall_mm'] = (w) => (w > 0 ? { 'bionic.cortical_shell_mm': w, 'bionic.wall_perimeters': null } : {});
const inside = () => { const m = value('bionic.print_structure_mode'); return m === 'auto' ? 'solid_slicer' : m; };
function insideSettings() {
  const m = inside(), open = ['bionic_infill', 'hollow_shell'].includes(m);
  return `${choiceOf('bionic.print_structure_mode', INSIDE, m)}${m === 'formwork_fill' ? note(L('Teraz w pliku jest forma do odlewania. Ustawisz ją w dziale „Formy”.', 'The file holds a casting mould now. It is set in the “Moulds” department.')) : ''}
    ${open ? `${pick('bionic.wall_perimeters', L('Ścianka', 'Wall'), [[null, 'w milimetrach, niżej', 'in millimetres, below'], [2, '2 obrysy dyszy', '2 lines of the nozzle'], [3, '3 obrysy', '3 lines'], [4, '4 obrysy', '4 lines'], [6, '6 obrysów', '6 lines']], L('Całe obrysy drukują się czyściej niż grubość wpisana w milimetrach.', 'Whole lines print cleaner than a thickness typed in millimetres.'))}
      ${value('bionic.wall_perimeters') ? '' : slider(m === 'hollow_shell' ? 'bionic.hollow_wall_mm' : 'bionic.cortical_shell_mm', 'wall', L('Grubość ścianki', 'Thickness of the wall'), [0.8, 10, 0.1], 'mm', L('Grubsza jest mocniejsza i cięższa.', 'A thicker one is stronger and heavier.'))}
      ${m === 'bionic_infill' ? flip('bionic.enclosed_infill_shell', L('Gładka skórka na wierzchu', 'A smooth skin outside'), L('Wyłączone: beleczki widać z zewnątrz.', 'Off: the struts show from outside.')) : ''}
      ${flip('bionic.drain_holes_enabled', L('Otwory, którymi wyleci proszek albo żywica', 'Holes for powder or resin to run out'), L('Potrzebne przy druku z proszku i żywicy, zbędne przy drucie.', 'Needed when printing from powder or resin, not from filament.'))}
      ${value('bionic.drain_holes_enabled') ? `${amount('bionic.num_drain_holes', L('Ile otworów', 'How many'), '', [1, 6, 1])}${amount('bionic.drain_hole_diameter_mm', L('Średnica', 'Diameter'), 'mm', [1.5, 25, 0.5])}` : ''}` : ''}`;
}
const choiceOf = (path, list, shown) => choice(path, list).replace(`data-act="lab-set|${path}|${shown}" aria-pressed="false"`, `data-act="lab-set|${path}|${shown}" aria-pressed="true"`);

STORES.own_printer = () => ({ name: '', x: 220, y: 220, z: 250 });
STORES.cal = () => ({ wall: null, span: null, gap: null, overhang: null, strength: null });
const chosenPrinter = () => st.printer || st.program.spec.bionic.printer_profile;
function ownPrinter() {
  const id = chosenPrinter(), own = st.program.printer_presets?.[id]?.category === 'custom';
  return `<label class="line"><span><b>${L('Nazwa', 'Name')}</b></span><input type="text" maxlength="60" value="${esc(value('own_printer.name'))}" placeholder="${L('np. moja drukarka', 'e.g. my printer')}" data-in="own-printer-name" data-key="own-printer-name"></label>
    <div class="xyz">${[['x', L('Szer.', 'Width')], ['y', L('Głęb.', 'Depth')], ['z', L('Wys.', 'Height')]].map(([k, t]) => `<label><span>${t}</span><input type="number" min="50" max="3000" step="10" value="${value(`own_printer.${k}`)}" data-in="lab-amount|own_printer.${k}" data-scale="1" data-key="own-printer-${k}"></label>`).join('')}</div>${note(L('Wymiary stołu w milimetrach. Drukarka trafi na listę i zostanie w programie.', 'The bed in millimetres. The printer goes on the list and stays in the program.'))}
    <div class="row"><button class="second" data-act="printer-save">${icon('save')}${L('Zapisz drukarkę', 'Save the printer')}</button>${own ? `<button class="second warn" data-act="printer-drop">${icon('delete')}${L('Usuń', 'Remove')}: ${esc(printerName(id))}</button>` : ''}</div>`;
}
const nominalWall = () => { const b = st.program.spec.bionic; return Math.max(2 * b.nozzle_mm, Math.min(6, b.cortical_shell_mm)); };      // the fin of the test print, as generate_calibration_coupons_mesh makes it
function calibration() {
  const c = st.program.printer_presets?.[chosenPrinter()]?.reality_calibration, empty = L('nie mierzono', 'not measured'), blank = '–';
  return `${note(L('Wydrukuj małą płytkę, zmierz ją suwmiarką i wpisz wyniki. Program poprawi grubości, luzy i zapas pod tę jedną drukarkę. Działa przy „Do druku dziś”.', 'Print a small plate, measure it with calipers and enter the results. The program corrects thicknesses, gaps and the margin for this one printer. It works with “To print today”.'))}
    <button class="second" data-act="coupons">${icon('stl')}${L('Pobierz płytkę próbną (STL)', 'Download the test plate (STL)')}</button>
    ${amount('cal.wall', L('Grubsze żebro', 'The thicker fin'), 'mm', [0.2, 40, 0.01], L(`Miało mieć ${num(nominalWall(), 2)} mm.`, `It was meant to be ${num(nominalWall(), 2)} mm.`), blank)}
    ${amount('cal.span', L('Od języczka do języczka', 'From tab to tab'), 'mm', [5, 500, 0.01], L('Miało być 60 mm, po zewnętrznej.', 'It was meant to be 60 mm, outside to outside.'), blank)}
    ${pick('cal.gap', L('W które gniazdo wchodzi kostka', 'Which socket the cube goes into'), [[null, empty, empty], [0.1, 'pierwsze, 0,10 mm', 'the first, 0.10 mm'], [0.2, 'drugie, 0,20 mm', 'the second, 0.20 mm'], [0.3, 'trzecie, 0,30 mm', 'the third, 0.30 mm']], L('Z lekkim oporem, bez stukania. To będzie luz w szwach.', 'With a little resistance, without knocking. This becomes the gap in the seams.'))}
    ${pick('cal.overhang', L('Najbardziej pochyły schodek, który wyszedł czysto', 'The most sloping step that came out clean'), [[null, empty, empty], [35, '35°', '35°'], [45, '45°', '45°'], [55, '55°', '55°']], L('Od niego zależy, gdzie potrzebne są podpory.', 'It decides where supports are needed.'))}
    ${amount('cal.strength', L('Wytrzymałość druku', 'Strength of the print'), '×', [0.25, 2, 0.05], L('1 = jak w tabeli materiału. Mniej, gdy warstwy łatwo się rozrywają.', '1 = as in the table of the material. Less when the layers tear easily.'), blank)}
    <button class="second" data-act="calibrate" ${Object.values(openLab().cal || {}).some((x) => x !== null) ? '' : 'disabled'}>${icon('save')}${L('Zapisz pomiary', 'Save the measurements')}: ${esc(printerName(chosenPrinter()))}</button>
    ${c ? `<p class="quiet">${L('Zapisane dla tej drukarki:', 'Saved for this printer:')} ${[L(`ścianka ${num(c.calibrated_wall_offset_mm, 2)} mm`, `wall ${num(c.calibrated_wall_offset_mm, 2)} mm`), c.calibrated_seam_clearance_mm == null ? L('luzu nie mierzono', 'gap not measured') : L(`luz ${num(c.calibrated_seam_clearance_mm, 2)} mm`, `gap ${num(c.calibrated_seam_clearance_mm, 2)} mm`), L(`skurcz ${num(c.xy_shrinkage_comp_pct, 2)}%`, `shrinkage ${num(c.xy_shrinkage_comp_pct, 2)}%`), L(`wytrzymałość ${num(c.measured_strength_factor, 2)}×`, `strength ${num(c.measured_strength_factor, 2)}×`)].join(', ')}.</p>` : ''}`;
}

// ---------------------------------------------------------------- the room
const HOW = [['auto', 'p-plant_venation', 'Samo', 'By itself', 'Program dobiera łączenie do miejsca i mówi dlaczego. Części wiąże klej.', 'The program fits a joint to each place and says why. Glue binds the parts.'],
  ['manual', 'describe', 'Ręcznie', 'By hand', 'Jedno łączenie wszędzie. Gdzie nie pasuje, program powie dlaczego.', 'One joint everywhere. Where it does not fit, the program says why.'],
  ['mix', 'assemble', 'Mieszanka', 'A mix', 'Kilka Twoich ulubionych łączeń, rozdanych po szwach.', 'A few of your favourite joints, shared out over the seams.'],
  ['whole', 'section', 'Na wprost', 'Straight', 'Proste cięcia przez całą bryłę. Dobre na belki, łuki i szalunki.', 'Straight cuts through the whole body. Good for beams, arches and formwork.']];
const core = () => v('bone_core');
export const printRoom = () => `${result()}
  ${group('bed', L('Drukarka i podział', 'Printer and division'), `${printerSelect()}${choice('split.split_mode', HOW)}${joints()}`)}
  ${pointable() && v('split_trigger') === 'bed_overflow' ? group('place', L('Gdzie podzielić', 'Where to divide'), `${proposed()}${cuts()}`) : ''}
  ${group('cut', L('Podział', 'Division'), `<button class="main" data-act="lab-divide|">${icon('cut')}${divided() ? L('Podziel od nowa', 'Divide again') : L('Podziel na części', 'Divide into parts')}</button>${refused()}`)}
  ${group('p-trabecular_bone', L('Środek jak w kości', 'A middle like in a bone'), `${flip('split.bone_core', L('Opróżnij środek części', 'Empty the middle of the parts'), L('Pusto tam, gdzie siły są małe, pełno przy szwach i śrubach. Lżej i mniej materiału. Drukuj ze 100% wypełnienia.', 'Empty where the forces are small, full at seams and screws. Lighter, less material. Print with 100% infill.'))}${core() ? slider('split.bone_core.strength', 'margin', L('Lżej czy mocniej', 'Lighter or stronger'), [0, 100, 5], '%', L('0% to najcieńsza skórka i najwięcej pustego, 100% odwrotnie.', '0% is the thinnest skin and the most empty space, 100% the opposite.'), 100) : ''}`)}
  ${all(() => `${group('wall', L('Szwy', 'Seams'), `${choice('split.seam_look', [['visible', 'view-front', 'Widoczne', 'Visible', 'Płatki łączenia widać na skórze jak szew.', 'The petals of the joint show on the skin like a seam.'], ['hidden', 'fill', 'Schowane', 'Hidden', 'Na zewnątrz jedna spokojna linia, płatki są w środku. Trzyma słabiej, więc sklej.', 'One calm line outside, the petals are inside. It holds less, so glue it.']])}
      ${flip('split.gap_auto', L('Luz dobiera program', 'The program picks the gap'), L('Bierze go z kalibracji drukarki, a bez niej 0,10 mm w płatkach i 0,20 mm w fali.', 'From the calibration of the printer, and without it 0.10 mm in petals and 0.20 mm in a wave.'), v('seam_clearance_mm') === null)}${v('seam_clearance_mm') === null ? '' : slider('split.seam_clearance_mm', 'cell', L('Luz w szwie', 'Gap in the seam'), [0, 0.6, 0.01], 'mm', L('Za ciasno: części nie wejdą. Za luźno: klej ma więcej do wypełnienia.', 'Too tight: the parts do not go in. Too loose: more for the glue to fill.'))}
      ${flip('split.swell_seams', L('Zgrubienie przy szwie', 'Thicker at the seam'), L('Jak nasada kości. Więcej miejsca na łączenie, trochę więcej materiału.', 'Like the end of a bone. More room for the joint, a little more material.'))}${flip('split.stress_guided', L('Szwy z dala od największych sił', 'Seams away from the highest forces'), L('Wyłącz, gdy ważniejszy jest równy podział.', 'Turn it off when an even division matters more.'))}${flip('split.add_dowel_pins', L('Gniazda na kołki 4,2 mm', 'Sockets for 4.2 mm dowels'), L('Tam, gdzie się zmieszczą: łatwiej trafić częścią w część.', 'Where they fit: easier to line the parts up.'))}`)}
    ${group('place', L('Inne cięcia', 'Other cuts'), `${pick('split.split_trigger', L('Kiedy dzielić', 'When to divide'), [['bed_overflow', 'gdy za duża na stół', 'too large for the bed'], ['intentional_modular', 'zawsze, na tyle części', 'always, into so many']])}${v('split_trigger') === 'intentional_modular' ? amount('split.target_modules', L('Ile części', 'How many parts'), '', [2, 15, 1]) : ''}
      ${pick('split.custom_cut_axis', L('Jedno równe cięcie', 'One straight cut'), [[null, 'nie', 'no'], ['x', 'w poprzek długości (X)', 'across the length (X)'], ['y', 'w poprzek głębokości (Y)', 'across the depth (Y)'], ['z', 'poziomo (Z)', 'level (Z)']])}${v('custom_cut_axis') ? amount('split.custom_cut_offset_mm', L('Położenie cięcia', 'Place of the cut'), 'mm', [-5000, 5000, 1], L('Liczone od środka bryły.', 'Counted from the middle of the body.')) : ''}`)}
    ${core() ? group('p-trabecular_bone', L('Środek jak w kości: liczby', 'A middle like in a bone: numbers'), `${note(L('Puste pole: program dobiera sam.', 'An empty field: the program chooses.'))}${amount('split.bone_core.cortical_shell_mm', L('Skórka', 'Skin'), 'mm', [0.8, 20, 0.2], L('Grubsza jest mocniejsza.', 'Thicker is stronger.'), 'auto')}${amount('split.bone_core.trabecular_porosity', L('Pustego najwyżej', 'Empty at most'), '%', [10, 80, 5], L('Tyle powietrza tam, gdzie siły są najmniejsze.', 'So much air where the forces are smallest.'), 'auto', 100)}${amount('split.bone_core.trabecular_scale_mm', L('Wielkość oczek', 'Size of the cells'), 'mm', [2, 60, 0.5], L('Drobne drukują się dłużej.', 'Small ones take longer to print.'), 'auto')}`) : ''}
    ${group('stl', L('Co jest w pliku całej bryły', 'What the file of the whole body holds'), insideSettings())}
    ${group('nozzle', L('Dysza', 'Nozzle'), choice('bionic.nozzle_mm', [[0.25, 'nozzle', '0,25 mm', '0.25 mm'], [0.4, 'nozzle', '0,4 mm', '0.4 mm'], [0.6, 'nozzle', '0,6 mm', '0.6 mm'], [0.8, 'nozzle', '0,8 mm', '0.8 mm']], L('Grubsza drukuje szybciej, ale nie zrobi cienkich ścianek.', 'A thicker one prints faster but cannot make thin walls.')))}
    ${group('printable', L('Kalibracja drukarki', 'Calibration of the printer'), calibration())}${group('bed', L('Dodaj swoją drukarkę', 'Add your printer'), ownPrinter())}`)}`;

// ---------------------------------------------------------------- what the buttons do
inputs['own-printer-name'] = (x) => { put('own_printer.name', x); };
changes.cut = (x, e) => {
  const [i, k] = e.dataset.in.split('|').slice(1), n = Number(String(x).replace(',', '.'));
  put('split.cut_places', v('cut_places').map((p, j) => {
    if (j !== Number(i)) return p;
    const q = { ...p };
    if (k === 'joint') q.joint = x;
    if (k === 'look') { if (x) q.look = x; else delete q.look; }
    if (k === 'slide') { const d = JSON.parse(x); if (d) q.slide_direction = d; else delete q.slide_direction; }
    if (k === 'clearance_mm') { if (x !== '' && Number.isFinite(n)) q.clearance_mm = Math.min(0.6, Math.max(0.05, n)); else delete q.clearance_mm; }
    return q;
  }));
  set({});
};
const flipOwn = acts['lab-flip'];
Object.assign(acts, {
  'lab-flip': (path) => {
    if (path === 'split.gap_auto') put('split.seam_clearance_mm', v('seam_clearance_mm') === null ? 0.1 : null);
    else if (path === 'split.bone_core') put(path, core() ? null : before(path) || { strength: 0.5 });
    else { flipOwn(path); return; }
    set({});
  },
  'joint-mix': (id) => { const l = v('mix_styles'); put('split.mix_styles', l.includes(id) ? l.filter((q) => q !== id) : [...l, id]); set({}); },
  'cut-open': (i) => { openLab().cutPlace = openLab().cutPlace === Number(i) ? null : Number(i); set({}); },
  'cut-drop': (i) => { const list = v('cut_places'), old = list[Number(i)]; put('split.cut_places', list.filter((p, j) => j !== Number(i) && (old.cut === undefined || p.cut !== old.cut))); Object.assign(openLab(), { cutPlace: null, layout: null }); set({}); },
  'cut-show': () => { acts.lab('print'); proposeCuts(true); },
  'cut-propose': () => { proposeCuts(true); },
  'cut-layout': (key) => { takeLayout(key); set({}); },
  'lab-parts': (k) => { Object.assign(st, { layer: k === 'beds' ? 'beds' : 'parts', how: k === 'beds' ? 'apart' : k }); set({}); showParts(); },
  'lab-assemble': () => { acts.lab('0'); acts.layer('parts'); acts.how('steps'); },
  coupons: () => acts.file(`calibration_coupons_stl?profile_id=${encodeURIComponent(chosenPrinter())}`),
  calibrate: async () => {
    const c = openLab().cal || {}, body = { nominal_wall_mm: nominalWall(), nominal_span_mm: 60, ...(c.wall ? { measured_wall_mm: c.wall } : {}), ...(c.span ? { measured_span_mm: c.span } : {}), ...(c.gap ? { best_seam_clearance_mm: c.gap } : {}), ...(c.overhang ? { max_clean_overhang_deg: c.overhang } : {}), ...(c.strength ? { measured_strength_factor: c.strength } : {}) };
    try { const r = await post(`/api/printer_profiles/${encodeURIComponent(chosenPrinter())}/calibrate`, body); st.program.printer_presets = r.printer_presets; openLab().cal = {}; toast(L('Zapisane. Zadziała przy następnej budowie i podziale.', 'Saved. It works from the next build and division on.')); } catch (e) { toast(e.message, 8000); }
    set({});
  },
  'printer-save': async () => {
    const p = { name: value('own_printer.name').trim(), bed_mm: ['x', 'y', 'z'].map((k) => value(`own_printer.${k}`)), default_nozzle_mm: value('bionic.nozzle_mm'), technology: 'fdm' };
    if (!p.name) { toast(L('Nazwij drukarkę.', 'Give the printer a name.')); return; }
    try { const r = await post('/api/printer_profiles', p); st.program.printer_presets = r.printer_presets; st.printer = r.profile.id; openLab().own_printer = {}; toast(L(`Drukarka jest na liście: ${p.name}`, `The printer is on the list: ${p.name}`)); } catch (e) { toast(e.message, 8000); }
    set({});
  },
  'printer-drop': async () => {
    const id = chosenPrinter();
    try { const r = await remove(`/api/printer_profiles/${encodeURIComponent(id)}`); st.program.printer_presets = r.printer_presets; st.printer = id === st.program.spec.bionic.printer_profile ? 'generic_fdm' : null; } catch (e) { toast(e.message, 8000); }
    set({});
  },
});

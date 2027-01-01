/**
 * The Studio on one screen: what it is made of and what it carries on the left, how it is built on the right, the thing itself in the middle and under it the field of words.
 * The same for a new thing and for a finished body. What is needed now and then unfolds under a panel; the rarer departments are the tabs at the top (lab.js).
 */
import { L, $, acts, changes, en, esc, modelScale, num, phone, say, set, st, toast, weight } from './core.js';
import { loadName } from './program.js';
import { addRow } from './forces.js';
import { materialName, span, together } from './body.js';
import { atHand, shelf } from './stuff.js';
import { PATTERNS, BUILDS, buildName, chosen, drawn, drawnSmooth, many, shares, bionicsMore } from './room_bionics.js';
import { forcesMore } from './room_forces.js';
import { autoValue } from './alive.js';
import { flairNow } from './imagination.js';
import { corners } from './purpose.js';
import { recipes, sets } from './recipes.js';
import { all, before, inReal, line, openLab, put, same, untouch, value } from './settings.js';
import { icon, mark } from './icons.js';
import { factorText } from '/static/js/status_texts.js';
import { unitWord } from '/static/js/plan_forces.js';
import { autoSwitch } from './lab.js';
import { margins, notes, toneIcon, verdict } from './verdict.js';

/** Up to this width there is room for one panel at a time; it slides over the body. */
export const narrow = () => innerWidth <= 1180;
const fromFile = () => !st.fresh && Boolean(st.program.spec.external_body);
const head = (name, small = '') => `<h2>${name}${small ? `<small>${small}</small>` : ''}</h2>`;
/** In a new thing a number nobody has moved is not a number yet: the AI chooses it. */
const free = (path) => (st.fresh && !(path in st.lab.patch) ? { kind: 'auto', word: () => L('dobierze AI', 'the AI chooses') } : {});
const none = (v) => (v > 0 ? null : L('brak', 'none'));

// ---------------------------------------------------------------- at the top
export const TABS = () => [['make', L('Tworzenie', 'Create')], ['print', L('Druk i łączenia', 'Printing and joints')], ['mould', L('Formy do odlewania', 'Casting moulds')], ['view', L('Widok i film', 'View and film')], ['idea', L('Idea', 'Idea')]];
export function header(on) {
  const later = st.fresh ? ` aria-disabled="true" title="${L('Najpierw stwórz bryłę.', 'First create a body.')}"` : '';
  return `<header class="studio-head" data-takes="t"><button class="logo" data-act="home" aria-label="${L('BioTop, na początek', 'BioTop, to the start')}">${mark}<span>BioTop</span></button><nav class="tabs" data-scroll="tabs" aria-label="${L('Działy', 'Departments')}">${TABS().map(([id, name]) => `<button data-act="room|${id}" aria-pressed="${id === on}"${id === 'make' ? '' : later}>${name}</button>`).join('')}</nav></header>`;
}

// ---------------------------------------------------------------- on the left: material, size, forces, weather, place
const SIZE = () => [L('szerokość', 'width'), L('głębokość', 'depth'), L('wysokość', 'height')];
function size() {
  if (fromFile()) return '';
  if (st.fresh) {
    const n = st.fresh.size.filter(Boolean).length;
    return `${head(L('Wymiary', 'Size'), n === 3 ? 'cm' : n ? `<span class="warn">${L('wpisz trzy albo żadnego', 'all three or none')}</span>` : L('puste dobierze AI', 'left empty, the AI decides'))}<div class="sizes">${SIZE().map((t, i) => `<label><small>${t}</small><input type="number" inputmode="decimal" min="2" max="5000" step="any" value="${esc(st.fresh.size[i])}" placeholder="–" data-in="new-size|${i}" data-key="new-size-${i}"></label>`).join('')}</div>`;
  }
  const model = modelScale(), s = span().map((v) => v * model), k = value('@scale'), metres = Math.max(...s) * k >= 3000, unit = metres ? 1000 : 10;
  return `${head(L('Wymiary', 'Size'), `${metres ? 'm' : 'cm'}, ${model > 1 ? L(`projekt jest modelem 1:${num(model)}`, `the project is a 1:${num(model)} model`) : L('zmiana skaluje całość', 'a change scales the whole')}`)}<div class="sizes">${SIZE().map((t, i) => `<label><small>${t}</small><input type="number" inputmode="decimal" min="0.1" step="any" value="${s[i] ? Number(((s[i] * k) / unit).toFixed(metres ? 2 : 1)) : ''}" data-in="lab-size|${i}|${unit}" data-key="lab-size-${i}"></label>`).join('')}</div>`;
}
/** The list of forces that this screen changes: of a new thing, or of the project, where it waits like every other setting. */
const forceItems = () => (st.fresh ? st.fresh.items : value('@forces'));
function forces() {
  const items = forceItems(), extra = st.fresh ? [] : together((st.program.forces?.extra || []).filter((q) => q.acts !== false && !['Śnieg', 'Wiatr'].includes(q.label?.pl))), asked = st.view === 'forces' || st.view === 'work';
  if (asked && st.fresh) return `${head(L('Siły', 'Forces'))}<p class="quiet">${st.view === 'work' ? L('Bryła rośnie do tych sił.', 'The body grows for these forces.') : L('Sprawdź je pośrodku.', 'Check them in the middle.')}</p>`;
  const rows = items.map((q) => { const name = say(q.label), off = q.on === false; return `<div class="force${off ? ' off' : ''}"><button class="dot" role="switch" aria-checked="${!off}" data-act="force-on|${esc(q.id)}" aria-label="${L('Uwzględnij', 'Include')}: ${esc(name)}"></button><span title="${esc(name)}">${esc(name)}</span><label>${(q.times || 1) > 1 ? `${q.times} × ` : ''}<input type="number" min="0" step="any" inputmode="decimal" data-in="force|${esc(q.id)}" data-id="${esc(q.id)}" data-key="force-${esc(q.id)}" value="${esc(q.value)}" ${off ? 'disabled' : ''} aria-label="${esc(name)}">${esc(unitWord(q.unit))}</label></div>`; }).join('');
  const fixed = extra.map((q) => `<div class="force"><span title="${esc(loadName(q))}">${esc(loadName(q))}</span><b>${num(q.value, 1)} ${esc(unitWord(q.unit))}</b></div>`).join('');
  return `${head(L('Siły', 'Forces'), items.length ? L('do zmiany', 'yours to change') : st.fresh ? L('puste znajdzie AI w opisie', 'left empty, the AI finds them') : '')}${rows || fixed ? `<div class="force-list">${rows}${fixed}</div>` : ''}${fromFile() ? '' : st.lab.adding ? addRow() : `<button class="link more" data-act="lab-adding">${L('Dodaj siłę', 'Add a force')}</button>`}`;
}
/** Snow and wind of a building come from the description; where they come from is said beside the name. */
const weather = (path) => { const v = value(path), mine = (st.program.spec.design_choices || []).includes(path.split('.')[1]) || !same(v, before(path)); return !st.fresh && v > 0 && !mine ? `<em>${L('dobrane', 'chosen for you')}</em>` : st.fresh && !(v > 0) ? `<em>${L('dla budynku dobierze AI', 'for a building the AI decides')}</em>` : ''; };
const PLACES = () => [[1, L('Ziemia', 'Earth')], [0.38, 'Mars'], [0.165, L('Księżyc', 'Moon')]];
const chip = (path, v, name) => `<button data-act="lab-set|${path}|${v}" aria-pressed="${same(value(path), v)}">${name}</button>`;

export function left() {
  if (openLab().shelf) return shelf();
  const g = value('loads.gravity_g');
  return `${head(L('Materiał', 'Material'), value('material') ? esc(materialName(value('material'))) : L('nic nie wybierasz: dobierze AI', 'choose nothing: the AI does'))}${atHand()}${size()}${forces()}
    <div class="rails">${line('loads.snow_kpa', L('Śnieg', 'Snow'), [0, 5, 0.1], 'kPa', { word: none, more: weather('loads.snow_kpa') })}${line('loads.wind_kpa', L('Wiatr', 'Wind'), [0, 3, 0.1], 'kPa', { word: none, more: weather('loads.wind_kpa') })}${line('optimizer.target_safety_factor', L('Wymagany zapas', 'Required margin'), [1, 6, 0.1], '×', free('optimizer.target_safety_factor'))}</div>
    <div class="duo"><div>${head(L('Gdzie to stoi', 'Where it stands'))}<div class="chips">${PLACES().map(([v, n]) => chip('loads.gravity_g', v, n)).join('')}${PLACES().some(([v]) => same(v, g)) || g == null ? '' : `<span class="quiet">${num(g, 2)} g</span>`}</div></div>
    <div>${head(L('Do czego', 'What for'))}<div class="chips">${chip('bionic.design_scope', 'conceptual', L('Bez ograniczeń', 'No limits'))}${chip('bionic.design_scope', 'print_3d', L('Do druku dziś', 'To print today'))}</div></div></div>
    ${st.fresh ? '' : all(forcesMore, 'forces', L('Podpory, układy sił, liczenie', 'Supports, sets of loads, calculating'))}`;
}

// ---------------------------------------------------------------- on the right: pattern, build, amount, how alive
function patterns() {
  const path = 'bionic.bio_pattern', list = chosen(path), several = many(path), auto = value(path) === 'auto_supreme', shown = st.lab.all ? PATTERNS : PATTERNS.slice(0, 7).concat(PATTERNS.filter((p) => p[0] === 'solid' || p[0] === 'arboreal_canopy')).filter((p) => p[0] !== 'euplectella_glass'), extra = PATTERNS.filter((p) => list.includes(p[0]) && !shown.includes(p)), w = shares();
  const how = [['one', L('jeden', 'one')], ['many', L('kilka', 'several')], ['auto', L('dowolny', 'any'), L('Program łączy kilka, każdy tam, gdzie najlepiej pracuje', 'The program joins several, each where it works best')]];
  return `<h2>${L('Wzór natury', 'Pattern from nature')}<span class="how" role="group">${how.map(([k, t, why = '']) => `<button title="${why}" data-act="mixing|${path}|${k}|auto_supreme" aria-pressed="${value(path) !== null && k === (auto ? 'auto' : several ? 'many' : 'one')}">${t}</button>`).join('')}</span></h2>
    <div class="cells four-in">${[...shown, ...extra].map(([id, pic, pl, e, about, aboutEn]) => `<button data-act="${several ? 'lab-mix' : 'lab-set'}|${path}|${id}" aria-pressed="${list.includes(id)}" title="${L(about, aboutEn)}"><img src="/static/atlas/img/wz-${pic}.webp" alt="" loading="lazy"><span>${L(pl, e)}</span></button>`).join('')}</div>
    <button class="link more" data-act="lab-all">${st.lab.all ? L('Mniej', 'Fewer') : L('Wszystkie 15', 'All 15')}</button>${value(path) === null ? `<span class="quiet aside">${L('nic nie wybierasz: dobierze AI', 'choose nothing: the AI does')}</span>` : auto ? `<span class="quiet aside">${L('program łączy kilka, każdy tam, gdzie najlepiej pracuje', 'the program joins several, each where it works best')}</span>` : ''}
    ${list.length > 1 ? `<div class="rails shares">${list.map((id) => { const p = PATTERNS.find((q) => q[0] === id); return `<label class="rail"><span>${p ? L(p[2], p[3]) : id}</span><b><i data-shown="share-${id}">${num(w[id] * 100)}</i>%</b><input type="range" min="5" max="95" step="5" value="${Math.round(w[id] * 100)}" data-in="lab-share|${id}" data-path="share-${id}" data-scale="1" data-key="lab-share-${id}"></label>`; }).join('')}</div>` : ''}`;
}
function build() {
  const path = 'bionic.construction_mode', v = value(path), about = BUILDS.find((b) => b[0] === v), list = [...(v === null ? [['null', L('dobierze AI', 'the AI chooses')]] : []), ...BUILDS.map((b) => [b[0], L(b[1], b[2])]), ['auto_supreme', L('program dobierze', 'the program picks')], ...(v === 'hybrid_mix' ? [['hybrid_mix', buildName(v)]] : [])];
  const amounts = drawnSmooth() ? `<p class="quiet">${L('Gładka bryła z prętów i płyt: każda część ma swoją grubość. Zmienisz ją słowami, np. „grubsze nogi”.', 'A smooth body of bars and plates: each part has its own thickness. Change it in words, e.g. “thicker legs”.')}</p>`
    : `<div class="rails">${line('bionic.volume_fraction', L('Wypełnienie', 'Filling'), [value('optimizer.method') === 'force_form' ? 2 : 8, 75, 1], '%', { scale: 100, ...free('bionic.volume_fraction') })}${line('bionic.cortical_shell_mm', L('Grubość ścianek i prętów', 'Thickness of walls and bars'), ...inReal([0.8, 20, 0.2], free('bionic.cortical_shell_mm')))}${line('bionic.trabecular_porosity', L('Ile dziurek', 'How many holes'), [0, 80, 1], '%', { scale: 100, ...free('bionic.trabecular_porosity') })}${line('bionic.trabecular_scale_mm', L('Wielkość dziurek', 'Size of the holes'), ...inReal([3, 40, 0.5], free('bionic.trabecular_scale_mm')))}</div>`;
  return `<label class="pick-line"><h2>${L('Budowa', 'Build')}</h2><select data-in="lab-pick|${path}" data-key="lab-${path}" title="${about ? L(about[3], about[4]) : ''}">${list.map(([id, t]) => `<option value="${id}"${String(v) === id ? ' selected' : ''}>${t}</option>`).join('')}</select></label>${amounts}${corners()}`;
}
const ALIVE = () => [['bionic.stress_streamline_ribs', L('Żebra wzdłuż sił', 'Ribs along the forces')], ['bionic.bionic_fenestration', L('Otwory, gdzie nic nie dźwiga', 'Openings where nothing is carried')], ['bionic.spatial_freedom', L('Gałęzie poza obrysem', 'Branches beyond the outline'), L('Program sam ich nie dodaje: w próbach oplatały rzecz jak klatka.', 'The program does not add them: in trials they wrapped the thing like a cage.')], ['bionic.multiscale_hierarchy', L('Drobne żebra między dużymi', 'Small ribs between large ones')], ['bionic.mattheck_bio_fillet', L('Miękkie nasady gałęzi', 'Soft roots of branches')]];
/** The program could not cut a single window in this body: then the slider says so instead of a number. */
const noWindows = () => !st.fresh && (st.program.notices || []).some((n) => n.code === 'fenestration_skipped') && same(value('bionic.bionic_fenestration'), before('bionic.bionic_fenestration'));
/** In a body drawn with bars and plates the five settings stay at zero by themselves (measured: biotopo/alive.py). */
export const drawnBody = () => !st.fresh && drawn();
export const isAuto = (path) => { const f = flairNow(); return st.fresh ? !(path in st.lab.patch) : same(value(path), autoValue(path, f)) && !drawnBody(); };
function alive() {
  const bars = drawnBody();
  return `${head(L('Żebra, otwory, gałęzie', 'Ribs, openings, branches'), bars ? L('tu ich nie ma', 'none here') : ALIVE().some(([p]) => isAuto(p) && value(p) > 0) || st.fresh ? L('im śmielsza forma, tym więcej', 'the bolder the form, the more') : L('ustawione przez Ciebie', 'set by you'))}<div class="rails">${ALIVE().map(([path, name, why]) => {
    const v = value(path), auto = bars ? same(v, 0) : isAuto(path), lost = path.endsWith('fenestration') && v > 0 && noWindows();
    return line(path, why ? `<span title="${why}">${name}</span>` : name, [0, 100, 5], '%', { scale: 100, kind: auto ? 'auto' : '', word: lost ? () => L('tu nie ma gdzie', 'no room for them here') : auto ? (q) => (q > 0 ? L(`dobrane: ${num(q)}%`, `chosen: ${num(q)}%`) : L('brak', 'none')) : null, more: auto ? '' : `<button class="back-to" data-act="lab-samo|${path}" title="${L('Niech dobierze program', 'Let the program decide')}">${L('cofnij', 'undo')}</button>` });
  }).join('')}</div>${bars ? `<p class="quiet">${L('Ta rzecz jest z prętów i płyt. Żebra i otwory zwykle psują takie formy, więc program ich nie dodaje. Możesz dodać je sam.', 'This thing is made of bars and plates. Ribs and openings usually spoil such forms, so the program adds none. You can add them yourself.')}</p>` : st.fresh ? `<p class="quiet">${L('Jeśli AI złoży rzecz z prętów i płyt, tych dodatków nie będzie, chyba że je tu ustawisz.', 'If the AI makes the thing of bars and plates, there will be none of these, unless you set them here.')}</p>` : ''}`;
}
export const right = () => (st.program.sketch && !st.fresh ? `${head(L('To jeszcze szkic', 'Still a sketch'))}<p class="quiet">${L('Wzór, budowę i zestawy wybierzesz, gdy powstanie z niego forma.', 'Pattern, build and sets are chosen once a form is made of it.')}</p>` : fromFile() ? `${head(L('Bryła z pliku', 'A body from a file'))}<p class="quiet">${L('Jej kształtu program nie zmienia. Możesz ją policzyć i podzielić do druku.', 'The program does not change its shape. You can calculate it and divide it for printing.')}</p>`
  : `${patterns()}${build()}${alive()}${head(L('Gotowe zestawy', 'Ready sets'))}${sets()}${recipes()}${all(() => `${st.fresh ? '' : autoSwitch()}${bionicsMore()}`, 'bionics', L('Wnętrze, kanały, dokładność', 'The inside, channels, precision'))}`);

// ---------------------------------------------------------------- beside the body: the result, and the ways of looking
const LEFT = { buckling: ['wyboczenie', 'buckling'], modal: ['drgania', 'vibration'], weakest_place: ['bliższe spojrzenie na najsłabsze miejsce', 'a closer look at the weakest place'] };
/** While the check runs: what it knows already, and that it is not the result yet. Never a green sign and never “holds”; “does not hold” only when the rest cannot take it back. */
function early(waits) {
  const { partial: p, pending } = st.busy.first, bad = p?.verdict?.status === 'fail', d = p?.deflection?.max_mm, m = p ? margins(p) : null, need = Number(p?.target_safety_factor ?? 2);
  const foot = `<span class="quiet"><span data-left></span></span><button class="link" data-act="stop">${L('Pomiń kontrolę', 'Skip the check')}</button>`;
  if (waits) return `<div class="result sheet first" aria-live="polite">${toneIcon('warn')}<div><b>${L('Zmienione', 'Changed')}</b><span>${L('Ta kontrola dotyczy bryły sprzed zmiany.', 'This check is of the body from before the change.')}</span></div></div>`;
  if (!p) return `<div class="result sheet first" aria-live="polite"><i class="pulse"></i><div><b>${L('Sprawdzam, czy wytrzyma', 'Checking whether it holds')}</b><span>${L('Możesz już oglądać i zmieniać.', 'You can look round and change it already.')}</span>${foot}</div></div>`;
  const left = pending.map((k) => LEFT[k] && L(...LEFT[k])).filter(Boolean).join(', ');
  return `<div class="result sheet first" aria-live="polite">${bad ? toneIcon('bad') : '<i class="pulse"></i>'}<div><b>${bad ? L('Nie wytrzyma', 'Does not hold') : L('Wstępnie, jeszcze sprawdzam', 'Preliminary, still checking')}</b><span>${L(`najsłabsze miejsce ${factorText(m.spot, en())} (trzeba ${num(need, 1)})`, `weakest place ${factorText(m.spot, en())} (${num(need, 1)} needed)`)}</span>${d != null ? `<span>${L(`ugięcie ${num(d, d < 1 ? 2 : 1)} mm`, `bends ${num(d, d < 1 ? 2 : 1)} mm`)}</span>` : ''}<span class="live">${bad ? L('Reszta kontroli tego nie zmieni.', 'The rest of the check will not change it.') : L(`Zostało: ${left}.`, `Left: ${left}.`)}</span>${foot}</div></div>`;
}
export function result(waits) {
  if (st.fresh || !st.program.stl_url) return '';
  const v = verdict(), sm = st.program.solver_meta || {}, fc = sm.final_check, m = v.known && fc && !fc.error ? margins(fc) : null, need = Number(fc?.target_safety_factor ?? 2), d = fc?.deflection?.max_mm, n = notes().length;
  const grams = Number(st.program.print_report?.selected_mass_g);
  const facts = [grams > 0 ? weight(grams * modelScale() ** 3) : '', d != null ? L(`ugięcie ${num(d, d < 1 ? 2 : 1)} mm`, `bends ${num(d, d < 1 ? 2 : 1)} mm`) : ''].filter(Boolean).join(', ');
  if (st.guest) return `<div class="result sheet">${toneIcon('warn')}<div><b>${L('Kształt tej rundy', 'The shape of this round')}</b><span>${L('Czy wytrzyma, program sprawdzi po wybraniu rundy.', 'Whether it holds, the program checks once the round is chosen.')}</span></div></div>`;          // the result of the project belongs to another body
  if (st.busy) return early(waits);
  if (v.stopped && !waits) return `<button class="result sheet" data-act="card|verdict">${toneIcon('warn')}<div><b>${v.title}</b><span>${v.text}</span></div></button>`;
  if (waits) return `<button class="result sheet" data-act="card|verdict">${toneIcon('warn')}<div><b>${L('Zmienione', 'Changed')}</b><span>${L('Poprzedni wynik już nie obowiązuje.', 'The former result no longer holds.')}</span></div></button>`;
  return `<button class="result sheet" data-act="card|verdict" aria-label="${L('Wynik i uwagi programu', 'The result and the notes of the program')}">${toneIcon(v.tone)}<div><b>${esc(v.title.replace(/ ·.*/, ''))}</b>${m ? `<span>${L(`najsłabsze miejsce ${factorText(m.spot, en())} (trzeba ${num(need, 1)})`, `weakest place ${factorText(m.spot, en())} (${num(need, 1)} needed)`)}</span>` : ''}${facts ? `<span>${facts}</span>` : ''}${n ? `<span class="live">${L(`uwagi programu: ${n}`, `notes of the program: ${n}`)}</span>` : ''}</div></button>`;
}
const MODES = () => [['alive', L('Żywa', 'Alive'), L('Siły płyną przez bryłę, a przez nią lekko widać naprężenia.', 'The forces flow through the body and the stresses show faintly in it.')], ['form', L('Sama forma', 'Only the form'), ''], ['forces', L('Siły', 'Forces'), ''], ['stress', L('Naprężenia', 'Stresses'), ''], ['flex', L('Ugięcie', 'Flex'), L('Jak bryła ugina się pod ciężarem względem cienia spoczynku.', 'How the body bends under load against its resting shadow.')]];
export function ways(details, off) {
  if (st.fresh || !st.program.stl_url) return '';
  const plain = st.layer === 'form' && !Object.keys(st.effects).some((k) => k !== 'spin'), blocked = { stress: off('stress'), flex: off('flex') };
  const look = (id, name) => `<button data-act="look|${id}" aria-pressed="${Boolean(st.effects[id])}"${off(id) ? ` aria-disabled="true" title="${esc(off(id))}"` : ''}>${name}</button>`;
  return `<div class="see${st.mode === 'flex' ? ' short' : ''}" role="group" aria-label="${L('Jak patrzeć', 'How to look')}"><div class="modes" role="group">${MODES().map(([k, name, about]) => `<button data-act="mode|${k}" aria-pressed="${plain && st.mode === k}"${blocked[k] ? ` aria-disabled="true" title="${esc(blocked[k])}"` : about ? ` title="${about}"` : ''}>${name}</button>`).join('')}</div>${st.program.spec.external_body ? '' : `<button data-act="touch-open" title="${L('Pogrub, odchudź albo złagodź jedno miejsce. Możesz też po prostu dotknąć bryły.', 'Make one place thicker, slimmer or softer. You can also just touch the body.')}">${L('Dotyk', 'Touch')}</button>`}${look('cut', L('Przekrój', 'Section'))}${look('xray', L('Rentgen', 'X-ray'))}<button data-act="camera|under">${L('Od spodu', 'From below')}</button><button data-act="camera|angle">${L('Cała', 'Whole')}</button><button data-act="figure|${st.figure === 'person' ? '' : 'person'}" aria-pressed="${st.figure === 'person'}">${L('Człowiek', 'A person')}</button>${details ? `<div class="see-more sheet">${details}</div>` : ''}</div>`;
}
/** On a small screen the panels wait behind two buttons. */
export const sideButtons = () => (narrow() ? `<div class="side-buttons"><button class="second" data-act="side|l" aria-pressed="${st.side === 'l'}">${icon('lab-forces')}${phone() ? L('Materiał, siły', 'Material, forces') : L('Materiał, wymiary, siły', 'Material, size, forces')}</button><button class="second" data-act="side|r" aria-pressed="${st.side === 'r'}">${icon('lab-bionics')}${phone() ? L('Wzór, budowa', 'Pattern, build') : L('Wzór, budowa, zestawy', 'Pattern, build, sets')}</button></div>` : '');
export function sides() {
  const one = (side, html, name) => (narrow() && st.side !== side ? '' : `<section class="side ${side === 'l' ? 'left' : 'right'} sheet${st.busy && st.fresh ? ' resting' : ''}"${st.busy && st.fresh ? ' inert' : ''} data-takes="${narrow() ? '' : side}" data-scroll="side-${side}" aria-label="${name}">${narrow() ? `<button class="round shut" data-act="side|" aria-label="${L('Zwiń', 'Close')}">${icon('close')}</button>` : ''}${html}</section>`);
  return one('l', left(), L('Materiał i siły', 'Material and forces')) + one('r', right(), L('Wzór i budowa', 'Pattern and build'));
}

Object.assign(acts, {
  side: (k) => { st.side = st.side === k ? null : k || null; set({}); },
  'lab-adding': () => { st.lab.adding = true; set({}); $('[data-key=add-name]')?.focus({ preventScroll: true }); },
  'lab-samo': (path) => { if (st.fresh) untouch(path); else put(path, drawnBody() ? 0 : autoValue(path, flairNow())); set({}); },
});
changes['lab-size'] = (v, e) => {
  const [i, unit] = e.dataset.in.split('|').slice(1).map(Number), n = Number(String(v).replace(',', '.')) * unit, k = n / (span()[i] * modelScale());
  if (!(k >= 0.1 && k <= 10)) { toast(L('Rozmiar może się zmienić najwyżej dziesięć razy.', 'The size may change at most ten times.')); set({}); return; }
  put('@scale', Math.round(k * 1000) / 1000);
  set({});
};

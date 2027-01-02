/** The body and its line of force: load at the top, layers as vertebrae, ground at the bottom. Labels point at the body, a card opens beside it. */
import { L, $, acts, changes, esc, inputs, length, modelScale, num, phone, set, st, toast, view } from './core.js';
import { ai, change, loadName, projectName, rebuild } from './program.js';
import { addRow, forceRows } from './forces.js';
import { icon, mark } from './icons.js';
import { nameOf } from './names.js';
import { placesCard } from './filebody.js';
import { placePins, pointed } from './places.js';
import { chatCard, forgetChat, openChat } from './chat.js';
import { flexHud, legend } from './inside.js';
import { bedsCard, divided, partCard, partsBar, partsSentence, report, showParts, splitCard } from './parts.js';
import { saveCard, takeCard } from './take.js';
import { estimate, notes, toneIcon, verdict, verdictCard } from './verdict.js';
import { whyBlock } from './why.js';
import { grow } from './start.js';
import { comparable } from './compare.js';
import { figures, figureTag } from './room_view.js';
import { followSketch, onSketch, sketchCard, sketchNext } from './sketch.js';
import { narrow } from './studio.js';
import { markPlant } from './garden.js';
import { openLab } from './settings.js';
import { touchBlock, useTouch } from './touch.js';
import { toEnglish } from '/static/js/labels.js';
import { unitWord } from '/static/js/plan_forces.js';

let scene;
export const useBody = (s) => {
  scene = s;
  useTouch(s);
  s.afterFrame = leaders;
  s.onPick = (hit) => {
    if (st.busy || pointed(hit) || (st.view === 'lab' && (openLab().room !== 'make' || narrow() && st.side))) return;
    if (st.view === 'start') { if (hit?.model) document.querySelector(`[data-pin-model="${hit.model}"] button`)?.click(); return; }
    if (!['body', 'lab'].includes(st.view)) return;
    if (hit?.model?.startsWith('garden-')) { markPlant(hit.model.slice(7)); return; }
    if (scene.plot) return;
    if (hit?.part) { acts.part(hit.part); return; }
    if (['parts', 'beds'].includes(st.layer) && divided()) { if (st.card === 'part') acts.card(''); return; }
    if (!hit) { if (st.card) acts.card(''); else if (st.view === 'lab' && st.side) acts.side(''); return; }
    if (st.layer === 'form' && !st.tray && !spec().external_body && !st.place && !Object.keys(st.effects).some((k) => k !== 'spin')) { st.spot = hit.at; set({ card: 'spot', spotWords: '' }); }
  };
};
const spec = () => st.program.spec;
export const materialName = (id) => { const n = st.program.materials?.[id]?.name || id; return (st.lang === 'en' ? toEnglish(n) : n).split(' (')[0].replace(/^[^\p{L}\d]+/u, ''); };
const LAYERS = () => [['form', L('Forma', 'Form'), 'size'], ['forces', L('Siły', 'Forces'), 'stress'], ['parts', L('Szwy', 'Seams'), 'apart'], ['beds', L('Stół', 'Bed'), 'bed']];
/** One load that a sketch laid in several places (“top 1.1”, “top 1.2” …) is one load again (atlas_why.py does the same). */
export function together(extra) {
  const out = new Map();
  for (const q of extra) { const stem = Object.fromEntries(Object.entries(q.label).map(([k, v]) => [k, String(v).replace(/[\s_]+\d+(\.\d+)+$/, '')])), key = stem.pl === q.label.pl ? q : `${stem.pl}|${q.unit}|${q.direction}`, was = out.get(key); out.set(key, { ...q, label: stem, value: (was?.value || 0) + q.value }); }
  return [...out.values()];
}
const mainForce = () => { const f = st.program.forces || {}, l = (f.items || []).filter((q) => q.on !== false && !q.instead); return l.find((q) => q.source !== 'assumed') || l[0] || together((f.extra || []).filter((q) => q.acts !== false))[0]; };
export const span = () => { const b = scene?.models.body?.box; return b ? [b.max.x - b.min.x, b.max.y - b.min.y, b.max.z - b.min.z] : [0, 0, 0]; };

// ---------------------------------------------------------------- labels with a line to the body
function labels() {
  const m = scene.models.body;
  if (!m || scene.now !== m || st.card || st.tray || st.place || st.busy) return [];
  const [w, d, h] = span(), long = Math.max(w, d) > 1.6 * h, v = verdict(), n = notes().length, hot = st.why?.places?.find((p) => p.id === 'spot')?.at || (m.middle ||= m.nearest([m.center.x, m.box.min.y, m.center.z]));
  const holds = ['holds', hot, `${toneIcon(v.tone)}${esc(v.title.replace(/ ·.*/, ''))}`, n ? L(`${n} ${n === 1 ? 'uwaga' : n < 5 ? 'uwagi' : 'uwag'} programu`, `${n} program note${n === 1 ? '' : 's'}`) : v.known ? L('Zobacz wynik', 'See the result') : L('Policzyć?', 'Calculate?'), 'verdict'];
  if (st.layer === 'forces') return [holds];
  if (st.layer !== 'form') return [];
  m.spots ||= { size: m.nearest(long ? (w >= d ? [m.box.max.x, m.center.y, m.center.z] : [m.center.x, m.box.min.y, m.center.z]) : [m.center.x, m.center.y, m.box.max.z]), low: m.nearest([m.center.x + 0.2 * w, m.center.y - 0.2 * d, m.box.min.z + 0.12 * h]) };
  const top = long ? Math.max(w, d) : h, k = modelScale();
  return [['size', m.spots.size, `${long ? L('Długość', 'Length') : L('Wysokość', 'Height')} ${length(top * k)}`, k > 1 ? L(`Model 1:${num(k)}, tu ${length(top)}`, `A 1:${num(k)} model, here ${length(top)}`) : L('Zmień rozmiar i siły', 'Change the size and forces'), 'size'], holds,
    ['material', m.spots.low, esc(materialName(spec().material)), L('Materiał', 'Material'), 'size']];
}

/** Lines from the labels to their places; on a phone the label is a number on the body. */
function leaders() {
  const all = document.querySelectorAll('.label');
  if (!all.length) return;
  const list = labels().map((l) => ({ id: l[0], at: scene.onScreen(l[1]) })).sort((a, b) => a.at[1] - b.at[1]);
  if (phone()) { for (const { id, at } of list) { const e = document.querySelector(`.label[data-label="${id}"]`); if (e) e.style.transform = `translate(${at[0]}px, ${at[1]}px)`; } return; }
  const rows = list.map((l) => ({ ...l, e: document.querySelector(`.label[data-label="${l.id}"]`) })).filter((l) => l.e).map((l) => ({ ...l, h: l.e.offsetHeight }));
  let y = 118;                                                    // from the top down no label covers the one above, then from the bottom up none leaves the free field
  for (const r of rows) { r.top = Math.max(y, r.at[1] - r.h / 2 - 20); y = r.top + r.h + 14; }
  let floor = innerHeight - 170;
  for (const r of [...rows].reverse()) { r.top = Math.min(r.top, floor - r.h); floor = r.top - 14; }
  for (const { id, at, e, h, top } of rows) {
    const left = innerWidth - 28 - 236, mid = top + h / 2, bend = Math.min(left - 14, at[0] + Math.max(40, (left - at[0]) * 0.55));
    e.style.transform = `translateY(${top}px)`;
    const [line, dot] = document.querySelectorAll(`.leaders [data-label="${id}"]`);
    line?.setAttribute('d', `M${at[0]} ${at[1]}C${bend} ${at[1]} ${bend} ${mid} ${left - 6} ${mid}`);
    dot?.setAttribute('cx', at[0]);
    dot?.setAttribute('cy', at[1]);
  }
}

// ---------------------------------------------------------------- cards
/** Size, material and forces wait here until the user builds the body again. */
function sizing() { st.sizing ||= { scale: 1, material: spec().material, items: structuredClone(st.program.forces?.items || []) }; return st.sizing; }
const sizingChanged = () => { const s = sizing(); return s.scale !== 1 || s.material !== spec().material || JSON.stringify(s.items) !== JSON.stringify(st.program.forces?.items || []); };
const trueSize = (scale) => span().map((v) => length(v * scale * modelScale())).join(' × ');
function sizeCard() {
  const s = sizing(), [w, d, h] = span(), file = Boolean(spec().external_body), extra = together((st.program.forces?.extra || []).filter((q) => q.acts !== false));
  return `<h2>${L('Rozmiar, materiał, siły', 'Size, material, forces')}</h2>
    ${file ? `<p class="quiet">${L('Ta bryła pochodzi z pliku, więc jej rozmiar ustawia się przy wczytaniu.', 'This body comes from a file, so its size is set when it is loaded.')}</p>` : `<label class="slider"><span>${L('Rozmiar', 'Size')}</span><b data-size>${trueSize(s.scale)}</b><input type="range" min="0.5" max="2" step="0.05" value="${s.scale}" data-in="scale" data-key="scale"></label>${modelScale() > 1 ? `<p class="quiet">${L(`Projekt jest modelem 1:${num(modelScale())}, w pliku ma`, `The project is a 1:${num(modelScale())} model, in the file it is`)} <span data-model>${[w, d, h].map((v) => length(v * s.scale)).join(' × ')}</span>.</p>` : ''}`}
    <label class="field"><span>${L('Materiał', 'Material')}</span><select data-in="material" data-key="material">${Object.keys(st.program.materials || {}).map((id) => `<option value="${esc(id)}"${id === s.material ? ' selected' : ''}>${esc(materialName(id))}</option>`).join('')}</select></label>
    ${s.items.length ? forceRows(s.items) : extra.length ? `<ul class="forces plain">${extra.map((q) => `<li><b>${esc(loadName(q))}</b><span>${num(q.value, 1)} ${esc(unitWord(q.unit))}</span></li>`).join('')}</ul>` : ''}${file ? `<button class="second" data-act="card|places">${icon('place')}${L('Podpory i siły', 'Supports and forces')}</button>` : addRow()}
    <div class="wordy"><b>${L('Dla skali', 'For scale')}</b>${figures()}</div>
    <button class="main" data-act="rebuild" ${sizingChanged() ? '' : 'disabled'}>${L('Zbuduj od nowa', 'Build again')}</button><p class="quiet">${L('Po zmianie program policzy siły i wytrzymałość jeszcze raz.', 'After a change the program calculates the forces and strength again.')}</p>`;
}

/** The member of the project nearest to a spot: its name tells the AI where the user is pointing. */
function memberAt([x, y, z]) {
  let best = null, near = Infinity;
  for (const s of spec().strokes || []) for (let i = 0; i < s.points.length; i += 1) {
    const a = s.points[i], b = s.points[i + 1] || a, ab = [0, 1, 2].map((k) => b[k] - a[k]), len = ab.reduce((t, v) => t + v * v, 0) || 1, u = Math.max(0, Math.min(1, ((x - a[0]) * ab[0] + (y - a[1]) * ab[1] + (z - a[2]) * ab[2]) / len));
    const dist = Math.hypot(x - a[0] - u * ab[0], y - a[1] - u * ab[1], z - a[2] - u * ab[2]) - Math.max(s.radius_start, s.radius_end);
    if (dist < near) { near = dist; best = s.name; }
  }
  return best;
}
const SPOT = () => [L('Grubiej', 'Thicker'), L('Cieniej', 'Thinner'), L('Gładko', 'Smooth'), L('Zostaw pusto', 'Leave it empty')];
const spotCard = () => `<h2>${L('Dotyk Ogrodnika', 'Gardener’s Touch')}</h2>${touchBlock()}<div class="touch-ai"><small class="quiet">${L('Albo opisz słowami:', 'Or describe in words:')}</small><div class="row"><input type="text" data-in="spotWords" data-key="spotWords" data-enter="spot|" value="${esc(st.spotWords || '')}" placeholder="${L('np. tu trzymam ręką', 'e.g. I hold it here')}" aria-label="${L('Uwaga do miejsca', 'Note for this place')}"><button class="second" data-act="spot|">${L('Zmień', 'Change')}</button></div><div class="chips">${SPOT().map((t) => `<button data-act="spot|${t}">${t}</button>`).join('')}</div>${ai() ? '' : `<p class="quiet">${L('Zrobi to zwykły czat: dostaniesz polecenie do wklejenia.', 'An ordinary chat will do it: you get a command to paste.')}</p>`}</div>`;
export const CARDS = { size: sizeCard, verdict: verdictCard, take: takeCard, save: saveCard, split: splitCard, part: partCard, beds: bedsCard, spot: spotCard, sketch: () => sketchCard(), chat: () => chatCard(), places: () => placesCard() };

/** The chosen build was too fine for this form and the body crumbled; the smooth build shows what was designed. */
export const crumbled = () => { const n = (st.program.notices || []).find((q) => q.code === 'islands_removed'), count = Number(/\d+/.exec(n?.pl || '')?.[0]); return count >= 40 && spec().bionic.construction_mode !== 'solid_shell'; };
const crumbs = () => (crumbled() && st.layer === 'form' && !st.busy && !st.card && !st.tray && !st.place ? `<div class="crumbs" data-takes="t"><p><b>${L('Bryła się wykruszyła.', 'The body has crumbled.')}</b> ${L(`Budowa „${nameOf(spec().bionic.construction_mode, false)}” jest za drobna dla tej formy.`, `The build “${nameOf(spec().bionic.construction_mode, true)}” is too fine for this form.`)}</p><button class="second" data-act="smooth">${icon('smoother')}${L('Zbuduj gładko', 'Build it smooth')}</button></div>` : '');

/** Full imagination that does not hold yet: the truth and the way to mend it stand on the screen, the form waits as it is. */
const bold = () => { const n = (st.program.notices || []).find((q) => q.code === 'form_left_alone'); return n && !crumbled() && st.layer === 'form' && !st.busy && !st.card && !st.tray && !st.place ? `<div class="crumbs" data-takes="t"><p><b>${esc(verdict().title)}.</b> ${L('Forma została taka, jaką narysowało AI.', 'The form stays as the AI drew it.')}</p><button class="second" data-act="strengthen">${icon('stress')}${L('Wzmocnij', 'Strengthen')}</button></div>` : ''; };

// ---------------------------------------------------------------- the screen
/** Windows have panes in the picture and nowhere else. */
export const glazed = () => Boolean(scene?.models.body?.glass);
const glassWord = () => (glazed() && st.layer === 'form' ? L('Szyby są tylko na obrazie, w bryle ich nie ma.', 'The glass is only in the picture, not in the body.') : '');
/** On a phone the labels are numbers on the body; here is what they mean. */
const pinKey = (tags) => (phone() && tags.length && st.layer === 'form' ? `<ol class="pin-key">${tags.map((t, i) => `<li><button data-act="card|${t[4]}"><i>${i + 1}</i>${{ size: t[2].replace(/^\S+ /, ''), holds: L('Wytrzymałość', 'Strength'), material: t[3] }[t[0]]}</button></li>`).join('')}</ol>` : '');
const title = (name) => `<h1 title="${esc(name)}"${name.length > 26 ? ' class="long"' : ''}>${esc(name)}</h1>`;
const sentence = () => ({ form: /^szkic-/.test(spec().external_body?.file_name || '') ? L('Szkic z sił: tędy ciężar może iść do ziemi.', 'A sketch from forces: ways for the load to reach the ground.') : spec().external_body ? L('Bryła z pliku: BioTop ją liczy i dzieli, kształtu nie zmienia.', 'A body from a file: BioTop calculates and divides it, and does not change its shape.') : phone() ? '' : `<button class="link" data-act="touch-open">${L('Dotknij miejsca, które ma być inne.', 'Touch the place that should be different.')}</button>`, forces: L('Tędy ciężar schodzi do ziemi.', 'This is how the load reaches the ground.') })[st.layer] ?? partsSentence();
/** What the program understands without an AI (auto_director.py). */
const SIMPLE = () => [[L('Lżej', 'Lighter'), 'lighter'], [L('Grubiej', 'Thicker'), 'thicker'], [L('Gładziej', 'Smoother'), 'smoother'], [L('Bardziej organicznie', 'More organic'), 'alive', L('Organicznie', 'Organic')]];

function bar() {
  if (st.busy || ['split', 'chat', 'places'].includes(st.card)) return '';
  if (['parts', 'beds'].includes(st.layer)) return `<div class="bar">${partsBar()}</div>`;
  if (onSketch()) return st.layer === 'form' && !st.card ? sketchNext() : '';
  if (spec().external_body) return `<div class="bar"><button class="second" data-act="card|places">${icon('place')}${L('Podpory i siły', 'Supports and forces')}</button></div>`;
  const chips = `<div class="chips">${SIMPLE().map(([t, pic, short]) => `<button data-act="change|${t}" aria-label="${t}">${icon(pic)}${(phone() && short) || t}</button>`).join('')}</div>`;
  return `<div class="bar ask-change"><div class="row"><textarea rows="1" data-in="change" data-key="change" data-enter="change|" placeholder="${phone() ? L('Co zmienić?', 'What to change?') : L('Co zmienić? np. lżejsze oparcie', 'What to change? e.g. a lighter back')}" aria-label="${L('Co zmienić', 'What to change')}">${esc(st.change)}</textarea><button class="main" data-act="change|">${L('Zmień', 'Change')}</button></div>${ai() ? '' : chips}</div>`;
}

/** What stands at the foot of the screen, one above the other, so that nothing covers anything: the scale of colours, on a phone the way to print, the field for a change. */
function foot(card) {
  if (phone() && (card || st.tray || st.place)) return '';
  const rows = [st.effects.flex && (!st.tray || st.busy) ? flexHud() : st.layer === 'forces' && !st.tray && !st.busy && st.stress?.source ? legend() : '', phone() && !st.busy && !onSketch() ? `<div class="corner">${st.guest ? '' : `<button class="second verdict-chip" data-act="card|verdict">${toneIcon(verdict().tone)}${esc(verdict().title.replace(/ ·.*/, ''))}</button>`}${takeButton()}</div>` : '', bar()].join('');
  return rows ? `<div class="foot" data-takes="b">${rows}</div>` : '';
}
const takeButton = () => `<button class="main" data-act="card|take">${L('Zabierz do druku', 'Take it to print')}</button>`;

/** A card beside the body, the same in the Atlas and in the Studio. */
export function openCard() {
  const card = !st.busy && st.card && CARDS[st.card];
  if (!card) return '';
  const isSpot = st.card === 'spot' && st.spot && st.spot.length === 3;
  const pin = isSpot ? `<div class="pin here touch-pin" data-pin-at="${st.spot.join(',')}" aria-hidden="true"><b></b></div>` : '';
  let pos = '';
  if (isSpot && !phone() && typeof innerWidth !== 'undefined' && typeof innerHeight !== 'undefined') {
    const pt = scene?.onScreen?.(st.spot), b = scene?.models?.body?.box;
    if (pt && b && Number.isFinite(pt[0]) && Number.isFinite(pt[1])) {
      const w = Math.min(386, innerWidth - 32), xs = [0, 1, 2, 3, 4, 5, 6, 7].map((i) => scene.onScreen([i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z])[0]), after = Math.max(...xs) + 14, before = Math.min(...xs) - w - 14;
      const beside = after + w <= innerWidth - 12 ? after : before >= 12 ? before : pt[0] > innerWidth * 0.56 ? pt[0] - w - 28 : pt[0] + 28;          // beside the body, so that the touched place stays in sight
      const left = Math.max(12, Math.min(innerWidth - w - 12, beside));
      const top = Math.max(78, Math.min(innerHeight - 500, pt[1] - 110));
      pos = ` style="left:${Math.round(left)}px;right:auto;top:${Math.round(top)}px;bottom:auto;max-height:${Math.round(innerHeight - top - 14)}px"`;
    }
  }
  return `${pin}<section class="card sheet ${phone() ? 'bottom' : 'right'} of-${st.card}"${pos} data-takes="${phone() ? 'b' : st.view === 'lab' ? '' : 'r'}" data-scroll="card-${st.card}" aria-live="polite">${card()}<button class="round shut" data-act="card|" aria-label="${L('Zamknij', 'Close')}">${icon('close')}</button></section>`;
}

view(() => {
  if (st.view !== 'body' || !st.program) return '';
  const q = mainForce(), tags = labels(), card = !st.busy && st.card && CARDS[st.card];
  return `<header class="head" data-takes="${phone() ? 't' : ''}"><button class="logo" data-act="home" aria-label="${L('BioTop, na początek', 'BioTop, to the start')}">${mark}BioTop</button>${title(projectName())}${st.place || st.tray ? '<p></p>' : `<p>${sentence()}</p>${pinKey(tags)}${glassWord() ? `<p class="aside">${glassWord()}</p>` : ''}`}${st.tray ? '' : whyBlock()}${comparable() && !st.tray && !st.place && !st.busy && st.layer === 'form' ? `<button class="link" data-act="compare">${icon('parts-zip')}${L('Porównaj z poprzednią', 'Compare with the former')}</button>` : ''}</header>${figureTag()}
    <nav class="spine" data-takes="${phone() ? 'b' : 'l'}" aria-label="${L('Warstwy', 'Layers')}">${q ? `<button class="load" data-act="card|size"><i></i><span><b>${(q.times || 1) > 1 ? `${q.times} × ` : ''}${num(q.value, 1)} ${esc(unitWord(q.unit))}</b><small>${esc(loadName(q))}</small></span></button>` : ''}
      ${LAYERS().map(([k, name, pic]) => `<button data-act="layer|${k}" aria-pressed="${st.layer === k && !st.place}"><i></i>${icon(pic, 'big')}<span>${name}</span></button>`).join('')}
      <button class="look" data-act="tray" aria-expanded="${st.tray}" aria-pressed="${Boolean(Object.keys(st.effects).length)}"><i></i>${icon('xray', 'big')}<span>${phone() ? L('W środku', 'Inside') : L('Co jest<br>w środku?', 'What is<br>inside?')}</span></button>
      <svg class="ground" viewBox="0 0 52 18" aria-hidden="true"><path d="M4 3h44M10 3l-6 10M19 3l-6 10M28 3l-6 10M37 3l-6 10M46 3l-6 10"/></svg></nav>
    <svg class="leaders" aria-hidden="true">${tags.map((t) => `<path data-label="${t[0]}"/><circle data-label="${t[0]}" r="4"/>`).join('')}</svg>
    ${tags.map((t, i) => `<button class="label" data-label="${t[0]}" data-n="${i + 1}" data-act="card|${t[4]}"><b>${t[2]}</b><span>${t[3]}</span></button>`).join('')}${tags.length && !phone() ? '<i class="room" data-takes="r"></i>' : ''}
    ${['parts', 'beds'].includes(st.layer) && divided() && st.how !== 'whole' && st.how !== 'steps' && !st.busy ? report().parts.map((p) => `<div class="pin" data-pin-part="${p.index}"><button data-act="part|${p.index}" aria-pressed="${st.part === p.index}" aria-label="${L('Część', 'Part')} ${p.index}">${p.index}</button></div>`).join('') : ''}
    ${card && st.card === 'places' ? placePins() : ''}
    ${openCard()}
    ${crumbs()}${bold()}
    ${foot(card)}
    ${card || st.busy || st.place || phone() || onSketch() ? '' : `<div class="corner">${takeButton()}</div>`}`;
}, () => { const t = $('.ask-change textarea'); if (t) grow(t); if (st.view === 'body') leaders(); followSketch(); });

inputs.change = (v, e) => { st.change = v; grow(e); };
inputs.spotWords = (v) => { st.spotWords = v; };
inputs.scale = (v) => { sizing().scale = Number(v); const e = $('[data-size]'), [w, d, h] = span(); if (e) e.textContent = trueSize(sizing().scale); const t = $('[data-model]'); if (t) t.textContent = [w, d, h].map((q) => length(q * sizing().scale)).join(' × '); };
changes.scale = () => set({});
changes.material = (v) => { sizing().material = v; set({}); };

Object.assign(acts, {
  layer: (k) => {
    Object.assign(st, { layer: k, card: null, tray: false, place: null, effects: {}, part: null, run: null, how: 'apart', at: 0, menu: false });
    scene.focus(null);
    scene.setEffects({});
    if (k === 'forces' && !phone()) st.card = 'verdict';
    if (['parts', 'beds'].includes(k)) showParts(); else scene.setLayer(k);
    set({});
    if (k === 'forces') estimate(() => set({}));
  },
  card: (k) => {
    if (st.card === 'part') { st.part = null; scene.pick(null); }
    if (st.card === 'chat') forgetChat();
    if (k === 'size') st.sizing = null;
    st.pointing = null;
    Object.assign(st, { tray: false, place: null });
    if (k === 'verdict') { estimate(() => set({})); if (st.layer !== 'forces') { st.layer = 'forces'; scene.setEffects({}); scene.setLayer('forces'); } }
    if (!k && st.view === 'lab' && st.layer === 'forces') { st.layer = 'form'; scene.setLayer('form'); }          // the colours came with the card and go with it
    set({ card: k || null });
  },
  change: (words) => {
    const said = (words || st.change).trim();
    if (!said) { toast(L('Napisz, co zmienić.', 'Write what to change.')); return; }
    if (!ai() && !words && !SIMPLE().some(([t]) => t.toLowerCase() === said.toLowerCase())) { openChat('change', said); return; }             // a simple word the program understands by itself
    change(said).then((r) => { if (r) set({ change: '' }); });
  },
  spot: (words) => {
    const said = (words || st.spotWords || '').trim(), at = st.spot.map((v) => Math.round(v)), name = memberAt(st.spot);
    if (!said) { toast(L('Napisz, co tu zmienić.', 'Write what to change here.')); return; }
    (ai() ? change : (w) => openChat('change', w))(L(`Zmień tylko to miejsce: x=${at[0]}, y=${at[1]}, z=${at[2]} mm${name ? ` (element „${name}”)` : ''}. ${said}`, `Change only this place: x=${at[0]}, y=${at[1]}, z=${at[2]} mm${name ? ` (member “${name}”)` : ''}. ${said}`));
  },
  rebuild: () => {
    const s = sizing(), what = {};
    if (s.material !== spec().material) what.patch = { material: s.material, print_material: s.material };
    if (s.scale !== 1) what.uniform_scale = s.scale;
    if (JSON.stringify(s.items) !== JSON.stringify(st.program.forces?.items || [])) what.forces = s.items;
    st.sizing = null;
    return rebuild(what, L('Buduję od nowa', 'Building again'));
  },
  smooth: () => rebuild({ patch: { bionic: { construction_mode: 'solid_shell' } } }, L('Buduję gładko', 'Building it smooth')),
  escape: () => { if (st.cinema) acts.cinema(); else if (st.pointing) set({ pointing: null }); else if (st.menu) set({ menu: false }); else if (st.drawer) acts.drawer(''); else if (st.place) acts.place(''); else if (st.card) acts.card(''); else if (st.tray) acts.tray(); else if (st.view === 'lab' && st.side) acts.side(''); else if (st.view === 'lab' && openLab().room !== 'make') acts.room('make'); },
});

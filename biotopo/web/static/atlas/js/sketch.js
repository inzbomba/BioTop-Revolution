/** A sketch from forces: a sentence or four numbers in, the ways of the forces out as rods and plates. Any of them can be grown into a body. */
import { L, acts, changes, esc, inputs, num, recall, remember, say, set, st, toast } from './core.js';
import { get, post } from './api.js';
import { ai, designer, effort, hasBody, projectName, work } from './program.js';
import { answerNow, chair, question } from './asking.js';
import { word } from './alive.js';
import { BOLD } from './imagination.js';
import { icon } from './icons.js';

const NUMBERS = () => [['length', L('długość', 'length'), 120, 'cm'], ['width', L('szerokość', 'width'), 60, 'cm'], ['height', L('wysokość', 'height'), 45, 'cm'], ['load', L('udźwig', 'load'), 80, 'kg']];
const n = (k) => st.sketchNumbers?.[k] ?? NUMBERS().find((q) => q[0] === k)[2];

/** In the drawer of the start: what to draw. */
export const sketchForm = () => `<p>${L('Dla ciekawych: zobacz drogi sił, zanim powstanie forma. Potem zrobisz z nich formę jednym przyciskiem.', 'For the curious: see the ways of the forces before the form is made. Then one button makes a form of them.')}</p><p class="quiet">${L('Jeśli chcesz od razu gotową rzecz, użyj „Stwórz”.', 'If you want a finished thing at once, use “Create”.')}</p>
  ${ai() ? `<label class="wish"><span>${L('Opisz rzecz jednym zdaniem', 'Describe the thing in one sentence')}</span><textarea rows="2" data-in="sketch-words" data-key="sketch-words" placeholder="${L('np. ławka dla dwóch osób, 140 cm', 'e.g. a bench for two, 140 cm')}">${esc(st.sketchWords ?? st.prompt)}</textarea></label><button class="main" data-act="sketch-words">${L('Narysuj z opisu', 'Draw from the words')}</button><h3>${L('Albo bez AI: blat na nogach', 'Or without an AI: a top on legs')}</h3>` : `<h3>${L('Blat na nogach, bez AI', 'A top on legs, without an AI')}</h3>`}
  <div class="size-row four">${NUMBERS().map(([k, name, , unit]) => `<label><span>${name}</span><span class="number"><input type="number" inputmode="decimal" min="1" max="3000" step="any" value="${esc(n(k))}" data-in="sketch-number|${k}" data-key="sketch-${k}"><i>${unit}</i></span></label>`).join('')}</div>
  <button class="${ai() ? 'second' : 'main'}" data-act="sketch-numbers">${L('Narysuj z liczb', 'Draw from the numbers')}</button>`;

/** Whether the body on the screen is a sketch: a step on the way, not a finished form. The program keeps its number with the project (`sketch: {id, variant}`). */
export const onSketch = () => Boolean(st.program?.sketch) && hasBody();
/** The sketch itself, fetched when the page does not have it: after a refresh, a return from the start or an old project. */
let fetching = null;
export async function followSketch() {
  const q = st.program?.sketch;
  if (!q?.id || st.sketch?.id === q.id || fetching === q.id) return;
  fetching = q.id;
  const s = await get(`/api/sketch/${encodeURIComponent(q.id)}`).catch(() => null);
  if (s && st.program?.sketch?.id === q.id) { st.sketch = s; set({}); }
  setTimeout(() => { fetching = null; }, s ? 0 : 5000);
}
const sketch = () => (st.program?.sketch?.id && st.sketch?.id === st.program.sketch.id ? st.sketch : null);
const shown = () => st.program?.sketch?.variant || 1;
const boldness = () => st.sketchFlair ?? recall('flair') ?? 0.55;
const boldWord = (f) => `${word(f)}<i>, ${num(f * 100)}%</i>`, boldAbout = (f) => L(...(f >= BOLD ? ['Jak rzeźba: szkic to tylko podpowiedź.', 'Like a sculpture: the sketch is only a hint.'] : f > 0.3 ? ['Żywa forma, która idzie za szkicem.', 'A living form that follows the sketch.'] : ['Prosta, spokojna forma blisko szkicu.', 'A plain, calm form close to the sketch.']));

/** What to do with a sketch: stands on the screen as long as the sketch does. */
export function sketchNext() {
  const s = sketch(), v = s?.variants[shown() - 1], many = s?.variants.length || 0, falls = v?.notices?.find((n) => n.code === 'tips_from_corner'), f = boldness(), able = Boolean(ai()) && Boolean(st.program.sketch.id);
  return `<section class="sketch-next sheet" aria-label="${L('Szkic: co dalej?', 'The sketch: what next?')}"><p><b>${L('To szkic: pokazuje, którędy ciężar idzie do ziemi.', 'This is a sketch: it shows how the load reaches the ground.')}</b> ${L('Co dalej?', 'What next?')}</p>
    ${falls ? `<p class="warn">${esc(say(falls))}</p>` : ''}${st.program.sketch.id ? '' : `<p class="warn">${L('Pliki tego szkicu zostały usunięte. Narysuj go jeszcze raz albo opisz rzecz i użyj „Stwórz”.', 'The files of this sketch have been removed. Draw it again, or describe the thing and use “Create”.')}</p>`}
    ${able ? `<div class="questions">${question({ id: 'sketch-flair', name: L('Jak śmiała forma?', 'How bold a form?'), ends: [L('spokojna', 'calm'), L('szalona', 'wild')], value: f, said: boldWord(f), about: boldAbout(f), picture: chair(f, 0.35) })}</div>` : ''}
    ${s ? `<div class="row">${able ? `<button class="main" data-act="sketch-form">${icon('growth')}${L('Zrób z tego formę', 'Make a form of it')}</button>` : ''}<button class="${able ? 'second' : 'main'}" data-act="sketch-grow|${shown()}" title="${L('Program pogrubia drogi sił w gładką bryłę.', 'The program thickens the ways of the forces into a smooth body.')}">${L('Bryła bez AI', 'A body without the AI')}</button>${many > 1 ? `<button class="second" data-act="sketch-show|${(shown() % many) + 1}">${L(`Inny wariant (${shown()} z ${many})`, `Another variant (${shown()} of ${many})`)}</button>` : ''}<button class="link" data-act="card|sketch">${L('Zobacz drogi sił', 'See the ways of the forces')}</button></div>` : ''}
    ${able || !st.program.sketch.id ? '' : `<p class="quiet">${L('Z podłączonym AI powstanie z tego prawdziwa forma.', 'With a connected AI this becomes a real form.')} <button class="link" data-act="drawer|ai">${L('Podłącz AI', 'Connect an AI')}</button></p>`}</section>`;
}
/** Beside the sketch, when asked for: the picture of the ways of the forces and what each variant is. */
export function sketchCard() {
  const s = sketch();
  if (!s) return '';
  return `<h2>${L('Drogi sił', 'The ways of the forces')}</h2><a href="${esc(s.picture_url)}" target="_blank" rel="noopener"><img class="from-chat" src="${esc(s.picture_url)}" alt="${L('Warianty szkicu', 'Variants of the sketch')}"></a>
    <ul class="sketches">${s.variants.map((v, i) => `<li><b>${esc(say(v.name))}</b><p>${esc(say(v.idea))}.</p><p class="quiet">${esc(say(v.line))}</p>${i + 1 === shown() ? `<p class="quiet">${L('Teraz na ekranie.', 'On the screen now.')}</p>` : `<button class="second" data-act="sketch-show|${i + 1}">${L('Pokaż', 'Show')}</button>`}</li>`).join('')}</ul>`;
}

const now = () => get('/api/state');
async function draw(ask, title) {
  st.drawer = null;
  const r = await work('sketch', async () => { const s = await ask(); if (!s.shown) await post(`/api/sketch/${encodeURIComponent(s.id)}/use`, { variant: 1, how: 'body', check: { estimate_only: true } }); st.sketch = s; return now(); }, { title, other: true }).catch(() => null);
  if (r) set({ card: null });
}
/** The AI draws a living form on the sketch: its supports, loads and free places stay (the program tells it, app.py: _sketch_brief). When it gives nothing, the sketch is still there. */
function makeForm() {
  const s = sketch(), f = boldness(), words = String(s.words || s.task.name || projectName()).trim();
  st.flair = f;                                                      // the model and the time of thinking go by it; the sketch itself has none
  const body = { prompt: words, sketch_id: s.id, sketch_variant: shown(), ...designer(), effort: effort(), priorities: st.goals || [], manual_overrides: { bionic_flair: f }, alive: true, real_size: true, lang: st.lang, stop_at_stage: 4, keep_project: true };
  return work('change', () => post('/api/ai/auto_generate', body), { title: words, made: words, again: makeForm }).catch(() => null);
}
inputs['sketch-flair'] = (v) => { const f = Number(v) / 100; answerNow('sketch-flair', boldWord(f), boldAbout(f), chair(f, 0.35)); };
changes['sketch-flair'] = (v) => { st.sketchFlair = Number(v) / 100; remember({ flair: st.sketchFlair }); set({}); };
inputs['sketch-words'] = (v) => { st.sketchWords = v; };
changes['sketch-number'] = (v, e) => { st.sketchNumbers = { ...st.sketchNumbers, [e.dataset.in.split('|')[1]]: Number(String(v).replace(',', '.')) }; };
Object.assign(acts, {
  'sketch-words': () => { const words = String(st.sketchWords ?? st.prompt).trim(); if (!words) { toast(L('Napisz najpierw, co ma powstać.', 'First write what is to be made.')); return; } draw(() => post('/api/sketch/from_text', { prompt: words, ...designer() }), words); },
  'sketch-numbers': () => {
    const [l, w, h, kg] = ['length', 'width', 'height', 'load'].map(n);
    if (![l, w, h, kg].every((q) => q > 0)) { toast(L('Podaj cztery liczby większe od zera.', 'Give four numbers greater than zero.')); return; }
    draw(() => post('/api/sketch', { task: { name: L(`Blat ${num(l)} × ${num(w)} cm na ${num(kg)} kg`, `A top ${num(l)} × ${num(w)} cm for ${num(kg)} kg`), lang: st.lang, units: 'cm', surfaces: [{ name: 'blat', kind: 'table', x: [-l / 2, l / 2], y: [-w / 2, w / 2], z: h, total_n: kg * 9.81 }] } }), L(`Blat ${num(l)} × ${num(w)} cm, ${num(kg)} kg`, `A top ${num(l)} × ${num(w)} cm, ${num(kg)} kg`));
  },
  'sketch-show': async (i) => { const r = await work('sketch', async () => { await post(`/api/sketch/${encodeURIComponent(st.sketch.id)}/use`, { variant: Number(i), how: 'body', check: { estimate_only: true } }); return now(); }, { title: say(st.sketch.variants[i - 1].name) }).catch(() => null); if (r) set({ card: null }); },
  'sketch-form': makeForm,
  'sketch-grow': (i) => work('rebuild', async () => { await post(`/api/sketch/${encodeURIComponent(st.sketch.id)}/use`, { variant: Number(i), how: 'grow' }); return now(); }, { title: L('Szkic rośnie w bryłę', 'The sketch grows into a body'), made: L('bryła ze szkicu', 'a body of the sketch') }).catch(() => {}),
});

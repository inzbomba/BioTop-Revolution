/** The Garden: four varieties of the thing on the screen grow one after another; a touch marks one, a touch on two gives the next generation, the tree brings any of them back. No AI, and the body of now is never lost. */
import { L, $, acts, esc, modelScale, phone, say, set, st, toast, view, weight } from './core.js';
import { binary, get, post } from './api.js';
import { materialColor, work } from './program.js';
import { openLab } from './settings.js';
import { icon } from './icons.js';

let scene;
export const useGarden = (s) => { scene = s; };
/** `told`: the last answer of GET /api/garden; `generation`: the one that stands on the scene; `marks`: numbers of the touched plants. */
const g = { told: null, generation: 1, litter: null, marks: [], young: new Set(), loading: new Set(), asked: false, timer: 0 };
const plants = () => g.told?.plants || [];
const plant = (n) => plants().find((p) => p.n === Number(n));
const id = (n) => `garden-${n}`;
const NAMES = { root: ['Twoja rzecz', 'Your thing'], kept: ['Twoja, zmieniona', 'Yours, changed'], slender: ['Smukła', 'Slender'], strong: ['Mocna', 'Strong'], open: ['Ażurowa', 'Openwork'], bold: ['Śmiała', 'Bold'] };
/** A name in words: the four characters, and for children how near they are to which parent. */
export function nameOfPlant(p) {
  if (NAMES[p.kind]) return L(...NAMES[p.kind]);
  const [a, b] = p.parents;
  return { first: L(`Bliżej ${a}`, `Closer to ${a}`), second: L(`Bliżej ${b}`, `Closer to ${b}`), middle: L('Pół na pół', 'Half and half'), jump: L('Z niespodzianką', 'With a surprise') }[p.kind] || String(p.n);
}
/** The plants that stand side by side: one litter, the children of the same parents. */
const litterOf = (p) => plants().filter((q) => q.generation > 0 && q.kind !== 'kept' && sowing(q) === sowing(p));
/** Plants come in fours: which four this one belongs to. */
const sowing = (p) => { const young = plants().filter((q) => q.generation > 0 && q.kind !== 'kept'); return Math.floor(young.indexOf(p) / 4); };
const shown = () => { const one = plant(g.litter); return !one ? [] : ['root', 'kept'].includes(one.kind) ? [one] : litterOf(one); };
const open = () => st.view === 'lab' && !st.fresh && !st.busy && !st.card && openLab().room === 'make' && openLab().say === 'variants' && !st.program?.spec?.external_body;
/** Does the garden stand on the scene now? Then the panels at the sides and the result of the other body step aside. */
export const gardenOpen = () => open() && shown().length > 0;

// ---------------------------------------------------------------- the program and the scene
const newest = () => plants().filter((p) => p.generation > 0 && p.kind !== 'kept').at(-1)?.n ?? null;
function heard(told, look = false) {
  const other = told.id !== g.told?.id;
  g.told = told;
  if (other) { for (const k of Object.keys(scene.models)) if (k.startsWith('garden-')) scene.remove(k); g.young.clear(); g.marks = []; g.litter = null; }
  if (other || look || !plant(g.litter)) g.litter = newest();
  g.marks = g.marks.filter((n) => plant(n));
  clearTimeout(g.timer);
  if (told.growing) g.timer = setTimeout(follow, 1500);
}
async function follow() {
  const told = await get('/api/garden').catch(() => null), before = JSON.stringify(g.told);
  if (!told) { g.timer = setTimeout(follow, 4000); return; }
  for (const p of told.plants) if (p.state === 'ready' && plant(p.n)?.state !== 'ready') g.young.add(id(p.n));
  heard(told);
  if (JSON.stringify(told) !== before && open()) set({});
}
async function load(p) {
  const key = id(p.n), of = g.told.id;
  if (scene.models[key] || g.loading.has(key)) return;
  g.loading.add(key);
  const data = await binary(`/api/garden/${of}/${p.n}/body`).catch(() => null);
  g.loading.delete(key);
  if (!data || g.told?.id !== of) return;
  data.color = materialColor(data.material);
  scene.add(key, data).group.visible = false;
  if (open()) sync(true);
}
/** Runs after every drawing: the scene shows the bed of the garden, or the body again. */
function sync(anew = false) {
  if (!scene?.showPlot) return;
  if (open() && !g.asked) { g.asked = true; get('/api/garden').then((told) => { heard(told); if (open()) set({}); }).catch(() => { g.asked = false; }); }
  if (!open()) g.asked = false;
  if (!gardenOpen()) {
    if (scene.plot && !st.busy) { scene.plot = null; if (scene.models.body) scene.show('body', {}); if (st.view === 'lab') scene.setMode?.(st.mode); }
    return;
  }
  const list = shown();
  for (const p of list) if (['ready', 'kept'].includes(p.state)) load(p);
  const want = list.map((p) => (scene.models[id(p.n)] ? id(p.n) : null));
  scene.marked = g.marks.map(id);
  if (anew || !scene.plot || String(want) !== String(scene.plot)) {
    const young = want.filter((k) => g.young.delete(k));
    scene.showPlot(want, young);
    for (const k of Object.keys(scene.models)) if (k.startsWith('garden-') && !want.includes(k)) scene.remove(k);          // four at most stay in the memory
  } else scene.touch(6);
}
view(() => '', () => { sync(); vines(); });

// ---------------------------------------------------------------- what stands under every plant
const sketchy = () => L('szkic, wytrzymałość niesprawdzona', 'a sketch, strength not checked');
function tag(p) {
  const mass = Number.isFinite(p.mass_g) ? weight(p.mass_g * modelScale() ** 3) : '';
  if (p.state === 'growing') return `<b>${esc(nameOfPlant(p))}</b><span class="working"><i class="pulse"></i>${L('rośnie', 'growing')}</span>`;
  if (p.state === 'waiting') return `<b>${esc(nameOfPlant(p))}</b><span>${L('czeka na swoją kolej', 'waits for its turn')}</span>`;
  if (p.state === 'stopped') return `<b>${esc(nameOfPlant(p))}</b><span>${L('nie wyrosła, zatrzymano', 'not grown, stopped')}</span>`;
  if (p.state === 'withered') return `<b>${esc(nameOfPlant(p))}</b><span>${esc(say(p.why))}</span>`;
  const checked = p.kind === 'root' || p.kind === 'kept';
  return `<b>${p.n ? `${p.n}. ` : ''}${esc(nameOfPlant(p))}</b><span>${mass}${checked ? '' : `<br>${sketchy()}`}</span>${p.alike !== null && p.alike !== undefined ? `<em>${L(`prawie taka jak ${p.alike || 'Twoja'}`, `almost the same as ${p.alike || 'yours'}`)}</em>` : ''}`;
}
const grown = (p) => ['ready', 'kept'].includes(p.state);
export const gardenTags = () => (gardenOpen() ? `<div class="beds">${shown().map((p, i) => `<div class="bed" data-pin-bed="${i}">${grown(p) ? `<button data-act="garden-mark|${p.n}" aria-pressed="${g.marks.includes(p.n)}">${tag(p)}</button>` : `<p>${tag(p)}</p>`}</div>`).join('')}</div>` : '');

// ---------------------------------------------------------------- the panel: what to do now, and the tree
const small = (p) => `<button class="leaf" data-act="garden-go|${p.n}" data-n="${p.n}" aria-pressed="${g.marks.includes(p.n)}"${shown().includes(p) ? ' data-here="1"' : ''} title="${esc(nameOfPlant(p))}"${grown(p) ? '' : ' disabled'}>${grown(p) ? `<img src="/api/garden/${g.told.id}/${p.n}/picture.png" alt="">` : `<i class="${p.state === 'growing' ? 'pulse' : 'seed'}"></i>`}<span>${p.n === g.told.on_screen ? L('na ekranie', 'on the screen') : p.n || L('Twoja', 'yours')}</span></button>`;
function tree() {
  const young = plants().filter((p) => p.generation > 0 && p.kind !== 'kept'), last = Math.max(0, ...young.map((p) => p.generation)), litters = {};
  for (const p of young) (litters[`${p.generation}|${sowing(p)}`] ||= []).push(p);
  const first = plants().filter((p) => ['root', 'kept'].includes(p.kind));
  return `<div class="tree" data-scroll="tree" role="group" aria-label="${L('Drzewko pokoleń', 'Tree of generations')}"><svg class="vines" aria-hidden="true"></svg><div class="age">${first.map((p) => `<div class="litter one">${small(p)}</div>`).join('')}</div>${Array.from({ length: last }, (_, i) => `<div class="age">${Object.entries(litters).filter(([k]) => k.startsWith(`${i + 1}|`)).map(([, list]) => `<div class="litter" data-parents="${list[0].parents}">${list.map(small).join('')}</div>`).join('')}</div>`).join('')}</div>`;
}
/** Vines from the parents to their children. */
function vines() {
  const box = $('.tree'), svg = $('.tree .vines');
  if (!box?.getBoundingClientRect || !svg?.setAttribute || !box.scrollWidth) return;
  const o = box.getBoundingClientRect(), at = (e) => { const r = e.getBoundingClientRect(); return [r.left - o.left + box.scrollLeft, r.top - o.top + box.scrollTop, r.width, r.height]; }, lines = [];
  for (const e of box.querySelectorAll('.litter[data-parents]')) {
    const [x, y, , h] = at(e);
    for (const n of e.dataset.parents.split(',')) { const p = box.querySelector(`[data-n="${n}"]`); if (!p) continue; const [a, b, w, k] = at(p), x0 = a + w - 4, y0 = b + k / 2, y1 = y + h / 2; lines.push(`<path d="M${x0} ${y0}C${x0 + 26} ${y0} ${x - 24} ${y1} ${x + 2} ${y1}"/>`); }
  }
  svg.setAttribute('width', box.scrollWidth); svg.setAttribute('height', box.scrollHeight);
  svg.innerHTML = lines.join('');
  box.onscroll = () => { if (box.isConnected) g.left = box.scrollLeft; };                // every drawing makes the tree anew: it stays where the user left it
  if (g.seen === g.litter) box.scrollLeft = g.left || 0;
  else { g.seen = g.litter; const here = box.querySelector('[data-here]')?.closest('.litter'); if (here) { const [x, y, w, h] = at(here); box.scrollLeft = g.left = Math.max(0, x + w - box.clientWidth + 12); box.scrollTop = Math.max(0, y + h - box.clientHeight + 8); } }          // the litter on the scene is in sight in the tree too
}
function now() {
  const list = plants(), up = list.find((p) => p.state === 'growing'), left = list.filter((p) => ['waiting', 'growing'].includes(p.state)).length, one = plant(g.marks[0]);
  const stop = left ? `<button class="second" data-act="garden-stop">${icon('close')}${L('Zatrzymaj', 'Stop')}</button>` : '';
  if (one) return `<div class="garden-now"><p aria-live="polite"><b>${one.n ? `${one.n}. ` : ''}${esc(nameOfPlant(one))}.</b> ${one.kind === 'kept' ? L('Możesz do niej wrócić.', 'You can go back to it.') : L('Dotknij drugiej, a urodzą im się cztery młode.', 'Touch another one and four young ones will be born to them.')}</p>${stop}<button class="main" data-act="garden-take|${one.n}">${['root', 'kept'].includes(one.kind) ? L('Wróć do tej', 'Go back to this one') : L('Weź tę i sprawdź', 'Take this one and check it')}</button></div>`;
  const words = left ? `<span class="working"><i class="pulse"></i>${up ? L(`Rośnie ${nameOfPlant(up).toLowerCase()}. Zostało: ${left}.`, `Growing: ${nameOfPlant(up).toLowerCase()}. Left: ${left}.`) : L('Zaraz wyrosną.', 'They will grow in a moment.')}</span>` : L('Dotknij dwóch, a urodzi się następne pokolenie. Jedną możesz wziąć.', 'Touch two and the next generation is born. One you can take.');
  return `<div class="garden-now"><p aria-live="polite">${words}</p>${stop}${left ? '' : `<button class="second" data-act="garden-sow">${icon('growth')}${sowWord()}</button>`}</div>`;
}
const sowWord = () => (g.told?.on_screen > 0 ? L('Wysiej z tej na ekranie', 'Sow from the one on the screen') : g.told?.id && g.told.on_screen === null ? L('Nowy ogród z tej bryły', 'A new garden from this body') : L('Wysiej cztery inne', 'Sow four others'));
export function garden() {
  if (!g.told) return `<p class="quiet">${L('Zaglądam do ogrodu.', 'Looking into the garden.')}</p>`;
  if (!g.told.id) return `<div class="garden-now"><p>${L('Z tej rzeczy wyrosną cztery inne: smukła, mocna, ażurowa i śmiała. Te same siły i podpory, bez AI. Twoja bryła zostaje.', 'Four others will grow from this thing: slender, strong, openwork and bold. The same forces and supports, no AI. Your body stays.')}</p><button class="main" data-act="garden-sow">${icon('growth')}${L('Wysiej cztery odmiany', 'Sow four varieties')}</button></div>`;
  return `${now()}${tree()}`;
}

// ---------------------------------------------------------------- what a touch does
const asked = async (request) => { try { const told = await request(); return told; } catch (e) { toast(e.message, 9000); if (e.status === 409) { heard(await get('/api/garden').catch(() => g.told)); set({}); } return null; } };
/** A touch on a plant of the scene. */
export function markPlant(n) {
  const p = plant(n);
  if (!p || !grown(p)) return;
  if (g.marks.includes(p.n)) { g.marks = g.marks.filter((q) => q !== p.n); set({}); return; }
  const other = plant(g.marks[0]);
  if (!other || p.kind === 'kept' || other.kind === 'kept') { g.marks = [p.n]; set({}); return; }
  g.marks = [other.n, p.n];
  set({});
  asked(() => post('/api/garden/cross', { garden: g.told.id, a: other.n, b: p.n })).then((told) => { g.marks = []; if (told) heard(told, true); set({}); });
}
Object.assign(acts, {
  'garden-sow': async () => {
    if (g.sowing) return;
    g.sowing = true;
    const other = !g.told?.id || g.told.on_screen === null, seed = 1 + plants().length;
    const told = await asked(() => post('/api/garden/sow', { seen: st.program.stl_url, seed: other ? 1 : seed }));
    g.sowing = false;
    if (told) { g.marks = []; heard(told, true); }
    set({});
  },
  'garden-mark': (n) => markPlant(n),
  /** In the tree a touch looks at that plant and its siblings; it starts nothing. */
  'garden-go': (n) => { const p = plant(n); if (!p) return; g.litter = p.n; g.marks = [p.n]; set({}); },
  'garden-stop': async () => { const told = await asked(() => post('/api/garden/stop')); if (told) heard(told); set({}); },
  'garden-take': async (n) => {
    const p = plant(n), name = nameOfPlant(p), back = ['root', 'kept'].includes(p.kind);
    const r = await work(back ? 'check' : 'rebuild', () => post('/api/garden/take', { garden: g.told.id, plant: p.n }), { title: back ? L('Wracam do tej bryły', 'Going back to this body') : L(`Buduję i sprawdzam: ${name}`, `Building and checking: ${name}`), made: name }).catch(() => null);
    if (!r) return;
    g.marks = [];
    heard(r.garden);
    openLab().say = 'words';                                        // the body and its result are looked at, not the bed
    st.card = null;
    st.layer = 'form';
    scene.setLayer?.('form');
    set({});
  },
});

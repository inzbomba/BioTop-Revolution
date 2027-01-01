/** Places on the body: what it stands on, what presses it, what has to stay empty. Pointed at on the body itself; numbers only for those who want them. The same block serves a body from a file and the Studio. */
import { L, acts, changes, esc, modelScale, num, phone, set, st, toast } from './core.js';
import { group, note, put, value } from './settings.js';
import { icon } from './icons.js';
import { known } from './program.js';

const G = 9.81;
let scene;
export const usePlaces = (s) => { scene = s; };
const spec = () => st.program.spec;
const fromFile = () => Boolean(spec().external_body);
export const zones = () => value('zones') || [];
const areas = () => value('loads.surface_loads') || [];
const SUPPORT = ['anchor', 'ground_contact'];
const roles = () => ({ anchor: L('przymocowane', 'fixed'), ground_contact: L('stoi', 'stands'), load: L('siła', 'force'), keep_out: L('ma zostać puste', 'stays empty'), membrane: L('cienka błona', 'thin skin'), solid_body: L('dodany kawałek', 'added piece'), room_cavity: L('pokój', 'room'), opening: L('otwór', 'opening') });
const plain = (name) => known(String(name || '').replaceAll('_', ' '));
const WAYS = () => [['down', [0, 0, -1], L('w dół', 'down')], ['up', [0, 0, 1], L('w górę', 'up')], ['x+', [1, 0, 0], L('w prawo', 'to the right')], ['x-', [-1, 0, 0], L('w lewo', 'to the left')], ['y+', [0, 1, 0], L('do tyłu', 'to the back')], ['y-', [0, -1, 0], L('do przodu', 'to the front')]];
const size = (v) => Math.hypot(...(v || [0, 0, 0]));
const wayOf = (v) => { const n = size(v) || 1; return WAYS().find(([, d]) => d.every((q, i) => Math.abs(q - v[i] / n) < 0.02)) || ['own', null, L('na skos', 'at an angle')]; };
const force = (z) => { const n = size(z.force_vector), way = wayOf(z.force_vector || [0, 0, -1]); return way[0] === 'down' ? `${num(n / G, n < 98 ? 1 : 0)} kg ${way[2]}` : `${num(n)} N ${way[2]}`; };
const short = (z) => (z.role === 'load' ? force(z) : roles()[z.role] || z.role);
/** Measures of the body on the screen in mm: [[x0, x1], [y0, y1], [z0, z1]]. */
const bounds = () => { const b = scene.models.body?.box; return b ? ['x', 'y', 'z'].map((k) => [b.min[k], b.max[k]]) : spec().bounding_box_mm.map((v, i) => { const c = (spec().bounding_box_center_mm || [0, 0, 0])[i]; return [c - v / 2, c + v / 2]; }); };
/** Places of a building are given in metres of the building, of a thing in millimetres. */
const far = () => (modelScale() > 1 ? modelScale() / 1000 : 1), farUnit = () => (modelScale() > 1 ? 'm' : 'mm'), shown = (v) => Number((v * far()).toFixed(modelScale() > 1 ? 2 : 1));
const round = (v) => Math.round(v * 10) / 10;
const freeName = (base) => { const used = new Set([...zones(), ...areas()].map((q) => q.name)); let i = 1; while (used.has(`${base} ${i}`)) i += 1; return `${base} ${i}`; };
const box = (name, role, range, more = {}) => { const half = range.map(([a, b]) => Math.max(0.3, (b - a) / 2)); return { name, role, shape: 'box', center: range.map(([a, b]) => round((a + b) / 2)), radius: half[0], hole_radius: half[1], height: 2 * half[2], axis: 'z', add_solid_boss: false, force_vector: [0, 0, 0], ...more }; };

// ---------------------------------------------------------------- pointing at the body
/** what is being pointed at: {name of a handler}; the handler gets {at, normal}. */
export const POINTED = {};
export function pointed(hit) {
  const what = st.pointing;
  if (!what) return false;
  if (!hit?.at) { set({ pointing: null }); return true; }
  st.pointing = null;
  POINTED[what]?.({ at: hit.at.map(round), normal: hit.normal || [0, 0, 1] });
  set({});
  return true;
}
export const pointButton = (what, text, pic = 'place') => `<button class="second" data-act="point|${what}" aria-pressed="${st.pointing === what}">${icon(st.pointing === what ? 'close' : pic)}${st.pointing === what ? L('Dotknij miejsca na bryle…', 'Touch a place on the body…') : text}</button>`;

function add(role, { at, normal }) {
  const b = bounds(), big = Math.max(...b.map(([lo, hi]) => hi - lo)), n = [L('Podpora', 'Support'), L('Siła', 'Force'), L('Puste', 'Empty')][role === 'load' ? 1 : role === 'keep_out' ? 2 : 0], name = freeName(n);
  let z;
  if (fromFile()) { const s = big * 0.015; z = box(name, role, at.map((v) => [v - s, v + s]), role === 'load' ? {} : { fixed_dofs: 'xyz' }); } else {
    const r = round(Math.min(Math.max(big * 0.035, 4), 400)), axis = ['x', 'y', 'z'][normal.map(Math.abs).indexOf(Math.max(...normal.map(Math.abs)))];
    z = { name, role, shape: role === 'keep_out' ? 'sphere' : 'cylinder', center: at, radius: r, hole_radius: 0, height: round(r * 1.2), axis, force_vector: [0, 0, 0], ...(role === 'load' ? { add_solid_boss: false } : {}) };
  }
  if (role === 'load') z.force_vector = [0, 0, -98.1];                        // ten kilograms, to be changed at once in the open row
  put('zones', [...zones(), z]);
  st.lab.place = `zone-${zones().length - 1}`;
}
for (const role of ['anchor', 'load', 'keep_out']) POINTED[role] = (hit) => add(role, hit);

// ---------------------------------------------------------------- rows
const field = (id, name, v, step, unit) => `<label><span>${name}</span><input type="number" inputmode="decimal" step="${step}" value="${v}" data-in="place|${id}" data-key="place-${id}"><i>${unit}</i></label>`;
function editing(z, i) {
  const way = wayOf(z.force_vector || [0, 0, -1]), n = size(z.force_vector), kg = way[0] === 'down', support = SUPPORT.includes(z.role);
  return `<div class="place-edit">${z.role === 'load' ? `${field(`${i}|force`, L('Ile', 'How much'), round(kg ? n / G : n), 'any', kg ? 'kg' : 'N')}<label><span>${L('Dokąd', 'Which way')}</span><select data-in="place|${i}|way" data-key="place-${i}-way">${[...WAYS(), ...(way[0] === 'own' ? [way] : [])].map(([id, , t]) => `<option value="${id}"${id === way[0] ? ' selected' : ''}>${t}</option>`).join('')}</select></label>` : ''}
    ${support ? `<label><span>${L('Jak trzyma', 'How it holds')}</span><select data-in="place|${i}|role" data-key="place-${i}-role">${[['anchor', L('przymocowane na stałe', 'fixed for good')], ['ground_contact', L('tylko stoi na podłodze', 'only stands on the floor')]].map(([id, t]) => `<option value="${id}"${id === z.role ? ' selected' : ''}>${t}</option>`).join('')}</select></label>` : ''}
    <div class="xyz">${['X', 'Y', 'Z'].map((a, k) => field(`${i}|${k}`, a, shown(z.center[k]), 'any', farUnit())).join('')}</div>${field(`${i}|size`, L('Promień', 'Radius'), shown(z.radius), 'any', farUnit())}
    <button class="link" data-act="place-drop|${i}">${icon('delete')}${L('Usuń to miejsce', 'Remove this place')}</button></div>`;
}
const row = (id, n, name, about, body) => { const open = st.lab.place === id; return `<li class="${open ? 'open' : ''}"><button data-act="place-open|${id}" aria-expanded="${open}"><i>${n}</i><b>${esc(plain(name))}</b><span>${esc(about)}</span></button>${open ? body : ''}</li>`; };
const list = (role) => { const rows = zones().map((z, i) => [z, i]).filter(([z]) => role(z.role)); return rows.map(([z, i]) => row(`zone-${i}`, i + 1, z.name, short(z), editing(z, i))).join(''); };
const top = () => areas().map((a, i) => { const kg = a.total_n != null; return row(`area-${i}`, '↓', a.name, kg ? `${num(a.total_n / G, 1)} kg ${L('na wierzchu', 'on top')}` : `${num((a.kpa * 1000) / G)} kg/m²`, `<div class="place-edit">${field(`area|${i}`, L('Ile', 'How much'), round(kg ? a.total_n / G : (a.kpa * 1000) / G), 'any', kg ? 'kg' : 'kg/m²')}<button class="link" data-act="area-drop|${i}">${icon('delete')}${L('Usuń ten ciężar', 'Remove this weight')}</button></div>`); }).join('');
const listed = (html, none) => (html ? `<ul class="places">${html}</ul>` : note(none));

/** Supports, forces and empty places with their buttons. */
export function placesBlock() {
  const support = (r) => SUPPORT.includes(r), other = (r) => !support(r) && r !== 'load', file = fromFile();
  return `${group('earth', L('Na czym stoi', 'What it stands on'), `${listed(list(support), L('Jeszcze na niczym. Bez podpory nie da się policzyć, czy wytrzyma.', 'Nothing yet. Without a support nobody can tell whether it holds.'))}<div class="row">${pointButton('anchor', L('Wskaż podporę', 'Point at a support'))}${file ? `<button class="second" data-act="stand|bottom">${L('Cały spód', 'The whole underside')}</button><button class="second" data-act="stand|ends">${L('Oba końce', 'Both ends')}</button>` : ''}</div>`)}
    ${group('weight', L('Co naciska', 'What presses'), `${listed(list((r) => r === 'load') + top(), L('Jeszcze nic.', 'Nothing yet.'))}<div class="row">${pointButton('load', L('Wskaż miejsce siły', 'Point where a force acts'), 'weight')}<button class="second" data-act="lay">${icon('more')}${L('Ciężar na wierzchu', 'A weight on top')}</button></div>`)}
    ${file ? '' : group('empty', L('Co ma zostać puste', 'What stays empty'), `${listed(list(other), L('Tu bryła nie urośnie: miejsce na rękę, kabel albo śrubokręt.', 'The body will not grow here: room for a hand, a cable or a screwdriver.'))}<div class="row">${pointButton('keep_out', L('Wskaż puste miejsce', 'Point at an empty place'), 'empty')}</div>`)}`;
}
/** Numbers on the body beside the rows of the list. */
export const placePins = () => zones().map((z, i) => `<div class="pin" data-pin-at="${z.center.join(',')}"><button data-act="place-open|zone-${i}" aria-pressed="${st.lab.place === `zone-${i}`}" aria-label="${esc(plain(z.name))}">${i + 1}</button></div>`).join('');

// ---------------------------------------------------------------- what the rows do
const change = (i, patch) => { put('zones', zones().map((z, k) => (k === i ? { ...z, ...patch } : z))); set({}); };
changes.place = (v, e) => {
  if (v === '') { set({}); return; }                                // an emptied field is not a zero: the former number comes back
  const [a, b] = e.dataset.in.split('|').slice(1), n = Number(String(v).replace(',', '.')), i = Number(a);
  if (a === 'area') { if (n >= 0) { put('loads.surface_loads', areas().map((q, k) => (k !== Number(b) ? q : q.total_n != null ? { ...q, total_n: round(n * G) } : { ...q, kpa: (n * G) / 1000 }))); set({}); } return; }
  const z = zones()[i];
  if (b === 'role') { change(i, { role: v }); return; }
  if (b === 'way') { const to = WAYS().find(([id]) => id === v), f = size(z.force_vector); if (to) change(i, { force_vector: to[1].map((q) => round(q * f)) }); return; }
  if (!Number.isFinite(n)) return;
  if (b === 'force') { const now = size(z.force_vector), d = now ? z.force_vector.map((q) => q / now) : [0, 0, -1], f = wayOf(z.force_vector || [0, 0, -1])[0] === 'down' ? n * G : n; if (n >= 0) change(i, { force_vector: d.map((q) => round(q * f)) }); return; }
  if (b === 'size') { if (n > 0) { const r = n / far(), k = r / z.radius; change(i, z.shape === 'box' ? { radius: r, hole_radius: z.hole_radius * k, height: z.height * k } : { radius: r }); } return; }
  change(i, { center: z.center.map((q, k) => (k === Number(b) ? n / far() : q)) });
};
Object.assign(acts, {
  point: (what) => { const on = st.pointing !== what; st.pointing = on ? what : null; if (on) { scene.setEffects({}); st.effects = {}; if (scene.layer !== 'form') { st.layer = 'form'; scene.setLayer('form'); } toast(phone() ? L('Dotknij miejsca na bryle.', 'Touch a place on the body.') : L('Dotknij miejsca na bryle. Możesz ją najpierw obrócić.', 'Touch a place on the body. You can turn it first.'), 3500); } set({}); },
  'place-open': (id) => { st.lab.place = st.lab.place === id ? null : id; set({}); },
  'place-drop': (i) => { put('zones', zones().filter((_z, k) => k !== Number(i))); st.lab.place = null; set({}); },
  'area-drop': (i) => { put('loads.surface_loads', areas().filter((_z, k) => k !== Number(i))); st.lab.place = null; set({}); },
  lay: () => { put('loads.surface_loads', [...areas(), { name: freeName(L('Ciężar', 'Weight')), kpa: null, total_n: 98.1, x_mm: null, y_mm: null, z_mm: null, permanent: false }]); st.lab.place = `area-${areas().length - 1}`; set({}); },
  stand: (how) => {
    const [x, y, z] = bounds(), h = Math.max((z[1] - z[0]) * 0.01, 0.6), w = Math.max((x[1] - x[0]) * 0.02, 0.6), rest = zones().filter((q) => !SUPPORT.includes(q.role));
    const p = scene.models.body.whole.geometry.attributes.position.array, low = (a, b) => { let m = Infinity; for (let i = 0; i < p.length; i += 3) if (p[i] >= a && p[i] <= b && p[i + 2] < m) m = p[i + 2]; return Number.isFinite(m) ? m : z[0]; };      // the end of an arch lies higher than its feet
    const end = (name, a, b, fix) => box(name, 'anchor', [[a, b], y, [low(a, b), low(a, b) + h]], { fixed_dofs: fix });
    put('zones', [...(how === 'bottom' ? [box(L('Spód', 'Underside'), 'anchor', [x, y, [z[0], z[0] + h]], { fixed_dofs: 'xyz' })] : [end(L('Koniec A', 'End A'), x[0], x[0] + w, 'xyz'), end(L('Koniec B', 'End B'), x[1] - w, x[1], 'yz')]), ...rest]);
    set({});
  },
});

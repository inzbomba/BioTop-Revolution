/** Two versions side by side, in one scale, with their numbers. The last bodies seen in this window are kept in it. */
import { L, acts, changes, en, esc, modelScale, num, set, sizes, st, view, weight } from './core.js';
import { post } from './api.js';
import { projectName, take, work } from './program.js';
import { icon } from './icons.js';
import { margins, verdict } from './verdict.js';
import { materialName } from './body.js';
import { nameOf } from './names.js';
import { paramLabel } from '/static/js/ai_copilot.js';
import { factorText } from '/static/js/status_texts.js';
import { picture } from './rounds.js';

const MOST = 6;
let scene, serial = 0;
export const useCompare = (s) => { scene = s; };
export const seen = [];
/** Volume of the body in mm³ from its own surface, so that both versions are weighed in the same way. */
function volume({ blocks, size }) {
  const a = blocks?.position, f = blocks?.index, k = size / 65534;
  if (!a || !f) return 0;
  let v = 0;
  for (let i = 0; i < f.length; i += 3) { const p = 3 * f[i], q = 3 * f[i + 1], r = 3 * f[i + 2]; v += a[p] * (a[q + 1] * a[r + 2] - a[q + 2] * a[r + 1]) - a[p + 1] * (a[q] * a[r + 2] - a[q + 2] * a[r]) + a[p + 2] * (a[q] * a[r + 1] - a[q + 1] * a[r]); }
  return (Math.abs(v) / 6) * k ** 3;
}
/** Called with every body that comes to the screen; the same body after its check takes the place of the one before it. */
export function keepBody(mark, data) {
  const p = st.program, sm = p.solver_meta || {}, fc = sm.final_check && !sm.final_check.error ? sm.final_check : null, v = verdict(), m = fc && margins(fc), url = p.stl_url, at = seen.findIndex((q) => q.url === url);
  const k = modelScale(p.spec), grams = ((volume(data) * (p.materials?.[p.spec.material]?.density_kg_m3 || 0)) / 1e6) * k ** 3 || null, size = [0, 1, 2].map((c) => { let lo = Infinity, hi = -Infinity; const a = data.blocks?.position; if (!a) return 0; for (let i = c; i < a.length; i += 3) { if (a[i] < lo) lo = a[i]; if (a[i] > hi) hi = a[i]; } return ((hi - lo) / 65534) * data.size * k; });
  const row = { url, mark, data, spec: p.spec, project: p.active_project_id, name: projectName(), made: st.madeBy || '', tone: v.tone, title: v.title, whole: m?.whole, spot: m?.spot, bends: fc?.deflection?.max_mm, grams, size };
  if (at >= 0) seen[at] = { ...row, n: seen[at].n, made: seen[at].made }; else { serial += 1; seen.push({ ...row, n: serial }); }
  if (seen.length > MOST) seen.shift();
  const mine = seen.find((q) => q.url === url);
  if (scene?.portrait && mine && !mine.thumb) setTimeout(() => picture().then((p) => { if (st.program.stl_url === url && !st.busy && scene.now?.id === 'body') { mine.thumb = p; set({}); } }), 400);
}
export const comparable = () => seen.length > 1;

const label = (q) => `${q.n}. ${q.made || q.name}`;
/** [name, what is shown, number for the comparison, which is better: 1 more, -1 less] */
const ROWS = () => [
  [L('Czy wytrzyma', 'Does it hold'), (q) => esc(q.title.replace(/ ·.*/, ''))], [L('Zapas całej bryły', 'Margin of the whole body'), (q) => (Number.isFinite(q.whole) ? `${factorText(q.whole, en())}×` : '–'), (q) => q.whole, 1], [L('W najsłabszym miejscu', 'In the weakest place'), (q) => (Number.isFinite(q.spot) ? `${factorText(q.spot, en())}×` : '–'), (q) => q.spot, 1],
  [L('Waży', 'Weighs'), (q) => weight(q.grams), (q) => q.grams, -1], [L('Ugnie się o', 'Bends by'), (q) => (Number.isFinite(q.bends) ? `${num(q.bends, q.bends < 1 ? 2 : 1)} mm` : '–'), (q) => q.bends, -1], [L('Wymiary', 'Size'), (q) => sizes(q.size)], [L('Materiał', 'Material'), (q) => esc(materialName(q.spec.material))],
];
/** The same words as in the Studio. */
const WORDS = {
  bio_pattern: ['Wzór', 'Pattern'], construction_mode: ['Budowa', 'Build'], bionic_flair: ['Śmiałość formy', 'Boldness of the form'], volume_fraction: ['Wypełnienie', 'Filling'], cortical_shell_mm: ['Grubość ścianek, mm', 'Thickness of walls, mm'], trabecular_porosity: ['Dziurkowatość', 'Openness'],
  trabecular_scale_mm: ['Wielkość dziurek, mm', 'Size of the holes, mm'], organic_warp_strength: ['Nierówność jak w naturze', 'Uneven as in nature'], mattheck_bio_fillet: ['Łagodne nasady', 'Soft roots'], stress_streamline_ribs: ['Żebra wzdłuż sił', 'Ribs along the forces'], multiscale_hierarchy: ['Drobne żebra', 'Small ribs'],
  bionic_fenestration: ['Okna', 'Windows'], internal_core_expansion: ['Luźniej w środku', 'Looser inside'], spatial_freedom: ['Poza obrysem', 'Beyond the outline'], internal_core_mode: ['Wnętrze', 'Inside'], mesh_quality: ['Gładkość', 'Smoothness'], target_safety_factor: ['Wymagany zapas', 'Required margin'],
  method: ['Czego szuka', 'What it looks for'], snow_kpa: ['Śnieg, kPa', 'Snow, kPa'], wind_kpa: ['Wiatr, kPa', 'Wind, kPa'], gravity_g: ['Ciążenie, g', 'Gravity, g'],
};
/** Settings that differ. */
function different([a, b]) {
  if (a.spec.external_body || b.spec.external_body) return [];
  const out = [], show = (v) => (typeof v === 'number' ? num(v, 2) : typeof v === 'boolean' ? (v ? L('tak', 'yes') : L('nie', 'no')) : nameOf(v, en()).replaceAll('_', ' '));
  for (const part of ['bionic', 'optimizer', 'loads']) for (const [k, v] of Object.entries(b.spec[part] || {})) { const w = a.spec[part]?.[k]; if (['number', 'string', 'boolean'].includes(typeof v) && ['number', 'string', 'boolean'].includes(typeof w) && v !== w && !/final_check|profile|smoothing|blend|seed|by_user/.test(k)) out.push([WORDS[k] ? L(...WORDS[k]) : paramLabel(k, en()), show(w), show(v)]); }
  return out.slice(0, 6);
}
function pair() { const p = st.pair.map((n) => seen.find((q) => q.n === n)); return p[0] && p[1] ? p : seen.slice(-2); }
const pick = (q, i) => `<select data-in="pair|${i}" data-key="pair-${i}" aria-label="${i ? L('Prawa wersja', 'The version on the right') : L('Lewa wersja', 'The version on the left')}">${seen.map((s) => `<option value="${s.n}"${s.n === q.n ? ' selected' : ''}>${esc(label(s).slice(0, 60))}</option>`).join('')}</select>`;

view(() => {
  if (st.view !== 'compare' || !comparable()) return '';
  const two = pair(), now = st.program.stl_url, diff = different(two);
  return `<header class="head" data-takes="t"><button class="link" data-act="compare-end">${icon('back')}${L('Wróć do bryły', 'Back to the body')}</button><h1>${L('Dwie wersje', 'Two versions')}</h1><p>${L('Obie w tej samej skali.', 'Both in the same scale.')}</p></header>
    <section class="versus sheet bottom" data-takes="b" data-scroll="versus"><table><thead><tr><th></th>${two.map((q, i) => `<th>${pick(q, i)}${q.url === now ? `<span class="quiet">${L('Ta jest teraz', 'This is the present one')}</span>` : `<button class="second" data-act="pair-take|${q.n}">${L('Weź tę', 'Take this one')}</button>`}</th>`).join('')}</tr></thead><tbody>
      ${ROWS().map(([name, show, n, way]) => { const v = n ? two.map(n) : [], best = n && v.every(Number.isFinite) && Math.abs(v[0] - v[1]) > 0.01 * Math.abs(v[0]) ? ((v[1] - v[0]) * way > 0 ? 1 : 0) : -1; return `<tr><th>${name}</th>${two.map((q, i) => `<td${i === best ? ' class="better"' : ''}>${show(q)}</td>`).join('')}</tr>`; }).join('')}
      ${diff.map(([name, a, b]) => `<tr class="set-row"><th>${esc(name)}</th><td>${esc(a)}</td><td>${esc(b)}</td></tr>`).join('')}</tbody></table></section>`;
});

function show() {
  const two = pair();
  two.forEach((q, i) => { const m = scene.add(`pair${i}`, q.data); m.tint(scene.day); });
  scene.showPair(['pair0', 'pair1']);
}
function leave() { scene.gallery = null; scene.remove('pair0'); scene.remove('pair1'); st.view = 'body'; }
Object.assign(acts, {
  compare: () => { if (!comparable()) return; Object.assign(st, { card: null, tray: false, place: null, menu: false, layer: 'form', effects: {} }); st.pair = seen.slice(-2).map((q) => q.n); set({ view: 'compare' }); show(); },
  'compare-end': async () => { leave(); scene.show('body'); set({}); await take(st.program, { keep: true }); },
  'pair-take': async (n) => {
    const q = seen.find((s) => s.n === Number(n));
    if (st.view === 'compare') { leave(); scene.show('body'); }
    await work('rebuild', () => post('/api/pipeline/run', { spec: q.spec, stop_at_stage: 4, strict: false, include_full_state: true, provider_label: 'Atlas' }), { title: L(`Wracam do wersji ${q.n}`, `Going back to version ${q.n}`) }).catch(() => {});
  },
});
changes.pair = (v, e) => { const i = Number(e.dataset.in.split('|')[1]), other = pair()[1 - i].n; st.pair = i ? [other, Number(v)] : [Number(v), other]; set({}); show(); };

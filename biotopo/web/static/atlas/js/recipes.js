/** Ready sets of settings, seeds of ideas and the user's own recipes, kept by the program. */
import { L, acts, esc, inputs, set, st, toast } from './core.js';
import { get, post, remove } from './api.js';
import { openLab, put, same, untouch, value, waiting } from './settings.js';
import { icon } from './icons.js';

const B = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [`bionic.${k}`, v]));
const SETS = () => [
  ['avian', L('Ptasia kość', 'Bird bone'), L('Cienka ścianka, pusty środek ze skośnymi przegrodami.', 'A thin wall, a hollow inside with slanted partitions.'), B({ internal_core_mode: 'avian_pneumatic', internal_core_expansion: 0.55, core_expansion_mode: 'iso_mass', avian_core_reinforcement: 0.65, epiphysis_diaphysis_gradient: true, anisotropic_bending_expansion: true, trabecular_porosity: 0.6 })],
  ['hyper', L('Hiper-3D', 'Hyper-3D'), L('Skręcone łuki i przypory wychodzą poza obrys.', 'Twisted arches and buttresses leave the outline.'), B({ construction_mode: 'hyper_spatial', spatial_freedom: 0.85 })],
  ['fusion', L('Autofuzja', 'Autofusion'), L('Program sam łączy wzory, budowy i sposoby szukania kształtu.', 'The program joins patterns, builds and ways of finding the shape by itself.'), { ...B({ bio_pattern: 'auto_supreme', construction_mode: 'auto_supreme' }), 'optimizer.method': 'auto_supreme' }],
  ['organic', L('Żebra i okna', 'Ribs and windows'), L('Żebra wzdłuż sił, drobniejsze między nimi, okna tam, gdzie spokojnie.', 'Ribs along the forces, smaller ones between them, windows where it is calm.'), B({ mattheck_bio_fillet: 0.7, multiscale_hierarchy: 0.6, stress_streamline_ribs: 0.65, organic_warp_strength: 0.45, bionic_fenestration: 0.45, epiphysis_diaphysis_gradient: true })],
];
const on = (list) => Object.entries(list).every(([p, v]) => same(value(p), v));
export const sets = () => `<div class="chips">${SETS().map(([id, name, about, list]) => `<button data-act="ready|${id}" aria-pressed="${on(list)}" title="${about}">${name}</button>`).join('')}<button data-act="recipes" aria-expanded="${Boolean(st.lab.recipes)}">${L('Moje przepisy', 'My recipes')}</button></div>`;

/** The names a recipe keeps -> where the setting lives. */
const WHERE = { material: 'material', target_safety_factor: 'optimizer.target_safety_factor', optimizer_method: 'optimizer.method' };
const KEEPS = ['bio_pattern', 'bio_patterns_mix', 'construction_mode', 'construction_modes_mix', 'design_scope', 'bionic_flair', 'volume_fraction', 'cortical_shell_mm', 'trabecular_porosity', 'trabecular_scale_mm', 'stress_streamline_ribs', 'bionic_fenestration', 'spatial_freedom', 'multiscale_hierarchy', 'mattheck_bio_fillet', 'organic_warp_strength', 'internal_core_mode', 'internal_core_expansion', 'avian_core_reinforcement'];
const place = (k) => WHERE[k] || `bionic.${k}`;
export async function learn() { if (st.recipes || st.learning) return; st.learning = true; const r = await get('/api/recipes').catch(() => null); st.learning = false; if (r) { st.recipes = r; set({}); } }
export function recipes() {
  if (!st.lab.recipes) return '';
  const list = st.recipes?.recipes || [];
  return `<div class="recipes">${list.length ? `<ul>${list.map((r) => `<li><button class="link" data-act="recipe|${esc(r.id)}">${esc(r.name)}</button><button class="round" data-act="recipe-drop|${esc(r.id)}" aria-label="${L('Usuń', 'Delete')}: ${esc(r.name)}">${icon('delete')}</button></li>`).join('')}</ul>` : `<p class="quiet">${L('Zapisz obecne ustawienia, a wrócisz do nich przy każdej rzeczy.', 'Save the present settings and use them again for any thing.')}</p>`}
    <div class="row"><input type="text" maxlength="60" data-in="recipe-name" data-key="recipe-name" data-enter="recipe-save" value="${esc(st.recipeName || '')}" placeholder="${L('Nazwa przepisu', 'Name of the recipe')}" aria-label="${L('Nazwa przepisu', 'Name of the recipe')}"><button class="second" data-act="recipe-save">${L('Zapisz', 'Save')}</button></div></div>`;
}
/** Words that start an idea, under an empty field. */
export function seeds() {
  const list = st.recipes?.seeds || [], clean = (t) => String(t || '').replace(/^[^\p{L}\d]+/u, '').replace(' + TPMS', '').replace('Wspornik Wolffa', 'Wspornik jak kość').replace('Wolff Bracket', 'Bracket like a bone');
  return list.length ? `<div class="chips seeds">${list.map((s) => `<button data-act="seed-word|${esc(s.id)}">${esc(clean(L(s.title_pl, s.title_en)).split(' / ')[0])}</button>`).join('')}</div>` : '';
}

inputs['recipe-name'] = (v) => { st.recipeName = v; };
Object.assign(acts, {
  ready: (id) => { const list = SETS().find((s) => s[0] === id)[3], was = on(list); for (const [p, v] of Object.entries(list)) { if (!was) put(p, v); else if (p in waiting()) untouch(p); } if (was && on(list)) toast(L('To już jest w projekcie. Zmień poszczególne ustawienia.', 'The project has it already. Change the single settings.')); set({}); },
  recipes: () => { const lab = openLab(); lab.recipes = !lab.recipes; learn(); set({}); },
  recipe: (id) => {
    const r = st.recipes.recipes.find((q) => q.id === id), p = r?.params || {};
    if (p.bio_pattern) put('bionic.bio_pattern', p.bio_pattern);        // the pattern first: what it leads would wipe the mix
    if (p.construction_mode) put('bionic.construction_mode', p.construction_mode);
    for (const [k, v] of Object.entries(p)) if (v !== null && v !== undefined && !['bio_pattern', 'construction_mode', 'strategy_weights'].includes(k) && (KEEPS.includes(k) || WHERE[k])) { if (k === 'bionic_flair') acts.flair(v); else if (!(Array.isArray(v) && p.bio_pattern !== 'hybrid_mix')) put(place(k), v); }
    if (p.bio_pattern === 'hybrid_mix' && p.strategy_weights) put('bionic.strategy_weights', p.strategy_weights);
    toast(L(`Ustawione według przepisu: ${r.name}`, `Set by the recipe: ${r.name}`));
    set({});
  },
  'recipe-save': async () => {
    const name = (st.recipeName || '').trim();
    if (!name) { toast(L('Nadaj przepisowi nazwę.', 'Give the recipe a name.')); return; }
    const params = Object.fromEntries([...KEEPS, ...Object.keys(WHERE)].map((k) => [k, k === 'bionic_flair' && st.fresh ? st.flair : value(place(k))]).filter(([, v]) => v !== null && v !== undefined)), w = value('bionic.strategy_weights');
    try { const r = await post('/api/recipes', { name, prompt: st.prompt || '', params, ...(w && Object.keys(w).length ? { strategy_weights: w } : {}) }); st.recipes = { ...st.recipes, recipes: r.recipes }; st.recipeName = ''; toast(L(`Zapisane: ${name}`, `Saved: ${name}`)); } catch (e) { toast(e.message, 8000); }
    set({});
  },
  'recipe-drop': async (id) => { try { const r = await remove(`/api/recipes/${encodeURIComponent(id)}`); st.recipes = { ...st.recipes, recipes: r.recipes }; } catch (e) { toast(e.message); } set({}); },
  'seed-word': (id) => { const s = st.recipes.seeds.find((q) => q.id === id); st.prompt = L(s.prompt_pl, s.prompt_en); set({}); document.querySelector('[data-key=prompt]')?.focus({ preventScroll: true }); },
});

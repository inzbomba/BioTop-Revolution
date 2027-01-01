/** A new thing: what the Studio shows before there is a body. What is set here stays the user's; the rest the AI chooses. */
import { L, changes, esc, num, set, st, toast } from './core.js';
import { materialName } from './body.js';
import { growing } from './growing.js';
import { learn } from './recipes.js';
import { buildName, patternName, PATTERNS } from './room_bionics.js';
import { put, untouch, value } from './settings.js';

/** What the controls show before anything is set; `null`: the AI chooses. Numbers are those of an ordinary project and go nowhere until touched. */
const BLANK = () => ({
  material: null, bounding_box_mm: null, engine: 'classic', zones: [], strokes: [],
  bionic: { design_scope: 'conceptual', bio_pattern: null, bio_patterns_mix: [], strategy_weights: {}, construction_mode: null, construction_modes_mix: [], volume_fraction: 0.35, cortical_shell_mm: 4, trabecular_porosity: 0.42, trabecular_scale_mm: 14, mattheck_bio_fillet: 0, joint_blend_mm: null, material_purpose: null, organic_warp_strength: 0,
    internal_core_mode: 'auto', internal_core_modes_mix: [], internal_core_expansion: 0, core_expansion_mode: 'stress_adaptive', avian_core_reinforcement: 0, stress_streamline_ribs: 0, multiscale_hierarchy: 0, bionic_fenestration: 0, spatial_freedom: 0, added_branches: true, wolff_field_align: true,
    murray_vascular_channels: false, vascular_root_mm: 4, tensegrity_dual_material: false, mesh_quality: 'standard', organic_blend_radius: 6, exact_cad_booleans: true, flat_base_cut: false },
  optimizer: { method: 'auto_supreme', methods_mix: [], target_safety_factor: 2, random_seed: 42, perturbation_strength: 0.15, spatial_dropout_rate: 0.1, ga_population_size: 6, ga_generations: 3, ga_mutation_rate: 0.25, genetic_enabled: false },
  loads: { snow_kpa: 0, wind_kpa: 0, gravity_g: 1 },
});
/** A new thing is being prepared; what was set before in it stays. */
export function prepareFresh() {
  if (!st.fresh) st.fresh = { spec: BLANK(), items: [], lab: st.lab, size: ['', '', ''] };
  if (st.lab === st.fresh.lab) st.lab = { room: 'make', patch: {}, led: {}, split: {}, open: {}, people: 0, all: false };
}
export function openFresh() {
  prepareFresh();
  set({ view: 'new', forces: null, card: null, drawer: null, menu: false, side: null });
  learn();
}

/** Where the body will be: the pattern that was chosen, and what is left to the AI. */
export function inspiration() {
  if (st.view !== 'new' || st.busy) return '';
  const v = value('bionic.bio_pattern'), one = PATTERNS.find((p) => p[0] === v), c = chosenSoFar();
  return `<aside class="fresh">${one ? `<img src="/static/atlas/img/wz-${one[1]}.webp" alt="">` : growing(0.5)}<p>${one ? `<b>${patternName(v)}.</b> ${L(one[4], one[5])}` : L('Tu wyrośnie bryła.', 'The body will grow here.')}</p>${c.set.length ? `<p class="quiet">${L('Twoje', 'Yours')}: ${c.set.map(([t, w]) => `${t.toLowerCase()} ${esc(w)}`).join(', ')}.</p>` : ''}${c.left.length ? `<p class="quiet">${L('Dobierze AI', 'The AI chooses')}: ${c.left.join(', ')}.</p>` : ''}</aside>`;
}
/** [name, what is chosen] of everything set so far; what is left goes to the AI. */
function chosenSoFar() {
  const v = value, size = v('bounding_box_mm'), rows = [[L('Wzór', 'Pattern'), v('bionic.bio_pattern') && (v('bionic.bio_pattern') === 'auto_supreme' ? L('dobierze program', 'picked by the program') : patternName(v('bionic.bio_pattern')).toLowerCase())], [L('Budowa', 'Build'), v('bionic.construction_mode') && buildName(v('bionic.construction_mode')).toLowerCase()],
    [L('Materiał', 'Material'), v('material') && materialName(v('material'))], [L('Wymiary', 'Size'), size && `${size.map((q) => num(q / 10, 1)).join(' × ')} cm`], [L('Siły', 'Forces'), st.fresh.items.filter((q) => q.on !== false).map((q) => `${num(q.value, 1)} ${q.unit}`).join(', ')]];
  return { set: rows.filter((r) => r[1]), left: rows.filter((r) => !r[1]).map((r) => r[0].toLowerCase()) };
}
changes['new-size'] = (v, e) => {
  const n = Number(String(v).replace(',', '.'));
  if (v !== '' && !(n >= 2 && n <= 5000)) toast(L('Wymiar od 2 cm do 50 m.', 'A size from 2 cm to 50 m.'));
  st.fresh.size[Number(e.dataset.in.split('|')[1])] = n >= 2 && n <= 5000 ? n : '';
  if (st.fresh.size.every(Boolean)) put('bounding_box_mm', st.fresh.size.map((q) => Math.round(q * 100) / 10)); else untouch('bounding_box_mm');
  set({});
};

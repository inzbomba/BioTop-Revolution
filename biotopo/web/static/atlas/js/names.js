/** Codes of the program in the words of its lists, the same as on the full screen (tests/test_v17_atlas.py compares them). */
import { paramLabel } from '/static/js/ai_copilot.js';
import { plainCases } from '/static/js/status_texts.js';

const NAMES = {
  auto_supreme: ['Auto-Fuzja MES', 'Auto-Fusion FEM'],
  hybrid_mix: ['Własny Miks Praw MES', 'Custom FEM Law Mix'],
  simp: ['SIMP', 'SIMP'],
  stress_constrained: ['Optymalizacja wg naprężeń', 'Stress-Constrained'],
  bone_remodeling: ['Prawo Wolffa', 'Wolff’s Law'],
  sko_tree: ['SKO Matthecka', 'Mattheck SKO'],
  force_form: ['Forma z sił', 'Form from forces'],
  voronoi_truss: ['Voronoi 3D', 'Voronoi 3D'],
  plant_venation: ['Rośliny: Unerwienie Liścia', 'Plants: Leaf Venation'],
  arboreal_canopy: ['Rośliny: Kolumny Drzewiaste & Korzenie', 'Plants: Arboreal Canopy & Roots'],
  bamboo_nodes: ['Rośliny: Łodyga Bambusa', 'Plants: Bamboo Stem'],
  honeycomb_diatom: ['Plastry Miodu & Okrzemki', 'Honeycomb & Diatoms'],
  nautilus_spiral: ['Muszla Nautilusa', 'Nautilus Shell'],
  euplectella_glass: ['Gąbka Szklana Euplectella', 'Euplectella Glass Sponge'],
  bouligand_helicoid: ['Skorupa Bouliganda', 'Bouligand Cuticle'],
  trabecular_bone: ['Kość Gąbczasta', 'Trabecular'],
  gyroid: ['Powierzchnia Minimalna Gyroid', 'Gyroid Minimal Surface'],
  schwarz_p: ['Komórkowa Schwarz-P', 'Cellular Schwarz-P'],
  schwarz_d: ['Schwarz-D Diament', 'Schwarz-D Diamond'],
  spinodoid: ['Spinodoid', 'Spinodoid'],
  auxetic: ['Auksetyk', 'Auxetic'],
  solid: ['Gładka Forma', 'Smooth Form'],
  solid_shell: ['Powłoka Pełna', 'Solid Shell'],
  openwork_lattice: ['Ażurowa', 'Openwork'],
  skeletal_truss: ['Szkieletowa Kratownica 3D', 'Skeletal 3D Truss'],
  exoskeleton_ribs: ['Egzoszkielet', 'Exoskeleton'],
  double_skin: ['Podwójna Powłoka Sandwich 3D', 'Double-Skin 3D Sandwich'],
  hyper_spatial: ['Hiper-Przestrzenna 3D', 'Hyper-Spatial 3D'],
  graded_cellular: ['Komórkowa Gradientowa', 'Graded Cellular'],
  geodesic_diagrid: ['Geodezyjna Powłoka Diagrid', 'Geodesic Diagrid Shell'],
  ribbed_monocoque: ['Monokok Żebrowany', 'Ribbed Monocoque'],
  tension_membrane: ['Membrana Napięta & Łuki', 'Tensioned Membrane & Arches'],
  auto: ['Auto', 'Auto'],
  tpms_minimal: ['Powierzchnie minimalne TPMS', 'TPMS minimal surfaces'],
  cellular_spinodoid: ['Spinodoid & Piana Voronoi 3D', 'Spinodoid & 3D Voronoi foam'],
  avian_pneumatic: ['Rdzeń ptasi', 'Avian'],
  hollow_shell: ['Pusta powłoka', 'Hollow shell'],
  micro_truss: ['Mikrokratownice strukturalne', 'Structural micro-trusses'],
  fgm_field: ['Ciągły gradient funkcjonalny', 'Continuous functional gradient'],
  fractal_vascular: ['Hierarchia fraktalno-naczyniowa', 'Fractal & Murray vascular hierarchy'],
  structural_foam: ['Piana strukturalna', 'Structural'],
  fiber_reinforced_foam: ['Piana zbrojona włóknami', 'Fiber-reinforced foam'],
  monolithic_solid: ['Lity monolit', 'Solid monolith'],
};

export const nameOf = (code, en) => NAMES[code]?.[en ? 1 : 0] || String(code ?? '-');

/** A note of the program without the names that only agents need: the same sentence as on the full screen. */
export function plainNote(text, en) {
  const named = (code) => { const word = NAMES[code] ? nameOf(code, en) : paramLabel(code, en); return en ? `“${word}”` : `„${word}”`; };
  return plainCases(text, en).replace(/`(?:bionic\.|optimizer\.|loads\.)?([a-z_]+)`|\bbionic\.([a-z_]+)/g, (_all, a, b) => named(a || b));
}

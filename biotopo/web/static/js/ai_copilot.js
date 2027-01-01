/**
 * BioTop AI Studio Copilot Controller:
 * - Global Ctrl+K / Cmd+K Omni-Command Bar (openOmniBar, closeOmniBar, runOmniCommand)
 * - Validated Studio Action Executor with automatic Undo Snapshot before mutations
 * - Viewport 3D JPEG Snapshot Capture (<=768px width, 0.72 quality) for Vision AI
 * - Contextual 1-Click Diagnostics (SF, buckling, thin wall, trapped powder/resin, health)
 * - Web Speech API Voice Input (PL/EN) & Persistent Designer Memory (/api/ai/assistant/memory)
 */

const TAB_ALIASES = {
  tabai: 'tabAI',
  ai: 'tabAI',
  prompt: 'tabAI',
  tabphysics: 'tabPhysics',
  physics: 'tabPhysics',
  fem: 'tabPhysics',
  mes: 'tabPhysics',
  tabbionic: 'tabBionic',
  bionic: 'tabBionic',
  morpho: 'tabBionic',
  tabmanufacturing: 'tabManufacturing',
  manufacturing: 'tabManufacturing',
  print: 'tabManufacturing',
  print3d: 'tabManufacturing',
  print_3d: 'tabManufacturing',
  tabinspiration: 'tabInspiration',
  inspiration: 'tabInspiration',
  inspirations: 'tabInspiration',
};

const VALID_TABS = new Set([
  'tabAI',
  'tabPhysics',
  'tabBionic',
  'tabManufacturing',
  'tabInspiration',
]);

const CAMERA_ALIASES = {
  iso: 'iso',
  isometric: 'iso',
  front: 'front',
  xz: 'front',
  side: 'side',
  yz: 'side',
  right: 'side',
  top: 'top',
  xy: 'top',
  fit: 'fit',
  reset: 'fit',
};

const DOWNLOAD_URLS = {
  stl: '/api/download/stl',
  step: '/api/download/step',
  stp: '/api/download/step',
  obj: '/api/download/obj',
  ply: '/api/download/ply',
  blend: '/api/download/blend',
  field_npz: '/api/download/field_npz',
  npz: '/api/download/field_npz',
  wolff_json: '/api/download/wolff_json',
  wolff: '/api/download/wolff_json',
  organ_recipe_zip: '/api/download/organ_recipe_zip',
  organ_recipe: '/api/download/organ_recipe_zip',
  calibration_coupons_stl: '/api/download/calibration_coupons_stl',
  coupons: '/api/download/calibration_coupons_stl',
  split_zip: '/api/download/split_zip',
  formwork_zip: '/api/download/formwork_zip',
  formwork: '/api/download/formwork_zip',
};

const INSPIRATION_PRESETS = {
  wolff: ['trabecular_bone', 'exoskeleton_ribs', 'bone_remodeling', 'Julius Wolff'],
  roux: ['trabecular_bone', 'double_skin', 'bone_remodeling', 'Wilhelm Roux'],
  culmann: ['trabecular_bone', 'skeletal_truss', 'stress_constrained', 'Culmann & von Meyer'],
  thompson: ['nautilus_spiral', 'ribbed_monocoque', 'sko_tree', "D'Arcy Thompson"],
  mattheck: ['plant_venation', 'ribbed_monocoque', 'sko_tree', 'Claus Mattheck'],
  gaudi: ['arboreal_canopy', 'skeletal_truss', 'sko_tree', 'Antoni Gaudí'],
  otto: ['voronoi_truss', 'tension_membrane', 'simp', 'Frei Otto'],
  fuller: ['honeycomb_diatom', 'geodesic_diagrid', 'stress_constrained', 'Buckminster Fuller'],
  nervi: ['plant_venation', 'ribbed_monocoque', 'stress_constrained', 'Pier Luigi Nervi'],
  candela: ['nautilus_spiral', 'double_skin', 'simp', 'Félix Candela'],
  calatrava: ['bamboo_nodes', 'exoskeleton_ribs', 'sko_tree', 'Santiago Calatrava'],
  schwarz: ['schwarz_p', 'openwork_lattice', 'simp', 'Hermann Schwarz'],
  gyroid: ['gyroid', 'openwork_lattice', 'bone_remodeling', 'Alan Schoen'],
  schoen: ['gyroid', 'openwork_lattice', 'bone_remodeling', 'Alan Schoen'],
  voronoi: ['voronoi_truss', 'graded_cellular', 'bone_remodeling', 'Georgy Voronoy'],
  turing: ['spinodoid', 'hyper_spatial', 'bone_remodeling', 'Alan Turing'],
  haeckel: ['euplectella_glass', 'geodesic_diagrid', 'stress_constrained', 'Ernst Haeckel'],
  mandelbrot: ['arboreal_canopy', 'hyper_spatial', 'sko_tree', 'Benoit Mandelbrot'],
  bouligand: ['bouligand_helicoid', 'double_skin', 'stress_constrained', 'Yves Bouligand'],
  bendsoe: ['trabecular_bone', 'solid_shell', 'simp', 'Bendsøe & Kikuchi'],
  sigmund: ['auxetic', 'graded_cellular', 'simp', 'Ole Sigmund'],
  holland: ['auto_supreme', 'auto_supreme', 'stress_constrained', 'Holland & Welling (GA+SGLD)'],
};

const ACTION_TYPE_ALIASES = {
  set_tab: 'set_tab',
  switch_tab: 'set_tab',
  set_design_scope: 'set_design_scope',
  design_scope: 'set_design_scope',
  run_stage: 'run_stage',
  stage: 'run_stage',
  run_genetic: 'run_genetic',
  run_genetic_evolution: 'run_genetic',
  evolve: 'run_genetic',
  open_variants: 'open_variants',
  open_variants_modal: 'open_variants',
  variants: 'open_variants',
  toggle_wolff: 'toggle_wolff',
  toggle_wolff_lines: 'toggle_wolff',
  wolff: 'toggle_wolff',
  toggle_gizmos: 'toggle_gizmos',
  toggle_gizmos_3d: 'toggle_gizmos',
  gizmos: 'toggle_gizmos',
  toggle_growth_timeline: 'toggle_growth_timeline',
  growth_timeline: 'toggle_growth_timeline',
  toggle_cinema: 'toggle_cinema',
  toggle_cinema_mode: 'toggle_cinema',
  cinema: 'toggle_cinema',
  toggle_showcase: 'toggle_showcase',
  toggle_showcase_specimen: 'toggle_showcase',
  showcase: 'toggle_showcase',
  toggle_half_cutaway: 'toggle_half_cutaway',
  toggle_cutaway: 'toggle_half_cutaway',
  cutaway: 'toggle_half_cutaway',
  toggle_xray: 'toggle_xray',
  xray: 'toggle_xray',
  rtg: 'toggle_xray',
  toggle_ct_scan: 'toggle_ct_scan',
  ct_scan: 'toggle_ct_scan',
  ct: 'toggle_ct_scan',
  set_camera: 'set_camera',
  set_camera_preset: 'set_camera',
  camera: 'set_camera',
  record_video: 'record_video',
  record_showcase_video: 'record_video',
  open_specimen_report: 'open_specimen_report',
  specimen_report: 'open_specimen_report',
  apply_inspiration: 'apply_inspiration',
  apply_inspiration_preset: 'apply_inspiration',
  inspiration: 'apply_inspiration',
  export_download: 'export_download',
  download: 'export_download',
  export: 'export_download',
  save_project: 'save_project',
  save: 'save_project',
};

const SPEC_MUTATING_ACTIONS = new Set([
  'set_design_scope',
  'run_stage',
  'run_genetic',
  'apply_inspiration',
]);

const SAFE_AUTO_EXEC_ACTIONS = new Set([
  'set_tab',
  'set_design_scope',
  'toggle_wolff',
  'toggle_gizmos',
  'toggle_growth_timeline',
  'toggle_cinema',
  'toggle_showcase',
  'toggle_half_cutaway',
  'toggle_xray',
  'toggle_ct_scan',
  'set_camera',
  'open_variants',
  'open_specimen_report',
  'apply_inspiration',
  'export_download',
  'save_project',
]);

const PARAM_LABELS_PL = {
  bounding_box_mm: 'Gabaryt [mm]',
  material: 'Materiał',
  bio_pattern: 'Wzorzec bio',
  construction_mode: 'Konstrukcja',
  spatial_freedom: 'Swoboda 3D',
  bionic_flair: 'Ekspresja bioniczna',
  optimizer_method: 'Optymalizator',
  target_safety_factor: 'Cel SF',
  gravity_g: 'Grawitacja [g]',
  dynamic_factor: 'Wsp. dynamiczny',
  force_n: 'Siła [N]',
  live_load_mass_kg: 'Masa użytkowa [kg]',
  snow_kpa: 'Śnieg [kPa]',
  wind_kpa: 'Wiatr [kPa]',
  wind_dir_deg: 'Kierunek wiatru [°]',
  primary_load_dir: 'Kierunek siły',
  volume_fraction: 'Udział objętości',
  cortical_shell_mm: 'Powłoka korowa [mm]',
  trabecular_porosity: 'Porowatość',
  trabecular_scale_mm: 'Skala porów [mm]',
  mesh_quality: 'Jakość siatki',
  nozzle_mm: 'Dysza [mm]',
  design_scope: 'Tryb pracy',
  print_structure_mode: 'Strategia druku',
  internal_core_mode: 'Struktura wnętrza',
  flat_base_cut: 'Płaska podstawa',
  perturbation_strength: 'Siła perturbacji',
  spatial_dropout_rate: 'Dropout przestrzenny',
  random_seed: 'Ziarno (seed)',
  genetic_enabled: 'Algorytm GA',
  ga_population_size: 'Populacja GA',
  ga_generations: 'Pokolenia GA',
  ga_mutation_rate: 'Mutacja GA',
  wolff_field_align: 'Wyrównanie Wolffa',
  murray_vascular_channels: 'Kanały Murraya',
  vascular_root_mm: 'Kanał główny [mm]',
  printer_profile: 'Profil drukarki',
};

const PARAM_LABELS_EN = {
  bounding_box_mm: 'Envelope [mm]',
  material: 'Material',
  bio_pattern: 'Bio Pattern',
  construction_mode: 'Structure',
  spatial_freedom: '3D Freedom',
  bionic_flair: 'Bionic Flair',
  optimizer_method: 'Optimizer',
  target_safety_factor: 'Target SF',
  gravity_g: 'Gravity [g]',
  dynamic_factor: 'Dynamic Factor',
  force_n: 'Force [N]',
  live_load_mass_kg: 'Live Load [kg]',
  snow_kpa: 'Snow [kPa]',
  wind_kpa: 'Wind [kPa]',
  wind_dir_deg: 'Wind Dir [°]',
  primary_load_dir: 'Load Dir',
  volume_fraction: 'Volume Fraction',
  cortical_shell_mm: 'Cortical Shell [mm]',
  trabecular_porosity: 'Porosity',
  trabecular_scale_mm: 'Pore Scale [mm]',
  mesh_quality: 'Mesh Quality',
  nozzle_mm: 'Nozzle [mm]',
  design_scope: 'Design Scope',
  print_structure_mode: 'Print Strategy',
  internal_core_mode: 'Internal Core',
  flat_base_cut: 'Flat Base',
  perturbation_strength: 'Perturbation',
  spatial_dropout_rate: 'Spatial Dropout',
  random_seed: 'Random Seed',
  genetic_enabled: 'GA Enabled',
  ga_population_size: 'GA Population',
  ga_generations: 'GA Generations',
  ga_mutation_rate: 'GA Mutation',
  wolff_field_align: 'Wolff Alignment',
  murray_vascular_channels: 'Murray Vascular',
  vascular_root_mm: 'Vascular Root [mm]',
  printer_profile: 'Printer Profile',
};

const RESULT_LABELS = {
  clip_to_bounding_box: ['Przytnij do gabarytu', 'Clip to the bounding box'], added_branches: ['dołożone gałęzie', 'added branches'], voxel_size_mm: ['oczko siatki [mm]', 'grid cell [mm]'],
  safety_factor: ['zapas (szacunek)', 'safety factor (estimate)'], max_von_mises_mpa: ['największe naprężenie [MPa]', 'highest stress [MPa]'], max_displacement_mm: ['ugięcie [mm]', 'deflection [mm]'],
  mass_g: ['masa [g]', 'mass [g]'], selected_mass_g: ['masa [g]', 'mass [g]'], volume_cm3: ['objętość [cm³]', 'volume [cm³]'], faces: ['trójkąty siatki', 'mesh triangles'], smoothing_iterations: ['wygładzanie', 'smoothing'], organic_blend_radius: ['promień przejść [mm]', 'blend radius [mm]'],
  strokes: ['ramiona i płyty', 'limbs and plates'], zones: ['strefy', 'zones'],
};

/** A parameter or a result in the words of the page. */
export function paramLabel(key, isEn) {
  const own = RESULT_LABELS[key];
  return own ? own[isEn ? 1 : 0] : (isEn ? PARAM_LABELS_EN : PARAM_LABELS_PL)[key] || String(key).replaceAll('_', ' ');
}

function defaultEscapeHtml(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function isEnglish() {
  return typeof window !== 'undefined' && window.currentLang === 'en';
}

function parseOptionalBool(val) {
  if (typeof val === 'boolean') return val;
  if (typeof val === 'string') {
    const low = val.trim().toLowerCase();
    if (['true', 'on', '1', 'yes', 'show', 'enable'].includes(low)) return true;
    if (['false', 'off', '0', 'no', 'hide', 'disable'].includes(low)) return false;
  }
  return undefined;
}

function formatParamValue(key, val, en) {
  if (val === undefined || val === null || val === '') return '—';
  if (key === 'bounding_box_mm' && Array.isArray(val)) return val.join('×');
  if (typeof val === 'boolean') return val ? (en ? 'Yes' : 'Tak') : (en ? 'No' : 'Nie');
  return String(val);
}

function paramValuesEqual(key, a, b) {
  if (key === 'bounding_box_mm' && Array.isArray(a) && Array.isArray(b)) {
    return a.length === 3 && b.length === 3 && a.every((v, i) => Math.abs(Number(v) - Number(b[i])) < 0.05);
  }
  if (typeof a === 'boolean' || typeof b === 'boolean') {
    return Boolean(a) === Boolean(b);
  }
  if (typeof a === 'number' || typeof b === 'number') {
    const na = Number(a);
    const nb = Number(b);
    if (!Number.isNaN(na) && !Number.isNaN(nb)) return Math.abs(na - nb) < 1e-4;
  }
  return String(a) === String(b);
}

function normalizeActionObject(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const rawType = String(raw.type || raw.action || raw.name || '').trim().toLowerCase();
  const canonicalType = ACTION_TYPE_ALIASES[rawType];
  if (!canonicalType) return null;

  const nested = (raw.args && typeof raw.args === 'object')
    ? raw.args
    : ((raw.params && typeof raw.params === 'object')
      ? raw.params
      : ((raw.payload && typeof raw.payload === 'object') ? raw.payload : {}));

  const merged = { ...nested };
  for (const [k, v] of Object.entries(raw)) {
    if (!['type', 'action', 'name', 'args', 'params', 'payload'].includes(k) && merged[k] === undefined) {
      merged[k] = v;
    }
  }

  return {
    type: canonicalType,
    label: typeof raw.label === 'string' ? raw.label.trim() : '',
    safe: raw.safe === true,
    args: merged,
  };
}

function describeActionChip(normAction, en) {
  if (normAction.label) return normAction.label;
  const a = normAction.args || {};
  switch (normAction.type) {
    case 'set_tab': {
      const t = a.tab || a.tab_id || a.value || '';
      return en ? `🧭 Open tab ${t}` : `🧭 Otwórz zakładkę ${t}`;
    }
    case 'set_design_scope': {
      const sc = String(a.scope || a.value || 'conceptual');
      if (sc === 'print_3d') return en ? '🖨️ 3D Print Mode' : '🖨️ Tryb Druku 3D';
      return en ? '🌌 Conceptual Mode' : '🌌 Tryb Koncepcyjny';
    }
    case 'run_stage': {
      const st = a.stage ?? a.stage_num ?? a.value ?? 3;
      return en ? `▶ Run Stage ${st}` : `▶ Uruchom Etap ${st}`;
    }
    case 'run_genetic':
      return en ? '🧬 Run Genetic Evolution' : '🧬 Uruchom Ewolucję GA';
    case 'open_variants':
      return en ? '🎨 Variants A/B/C' : '🎨 Galeria Wariantów';
    case 'toggle_wolff':
      return en ? '🦴 Wolff Stress Lines' : '🦴 Linie Wolffa 3D';
    case 'toggle_gizmos':
      return en ? '🎯 3D Physics Gizmos' : '🎯 Gizma 3D';
    case 'toggle_growth_timeline':
      return en ? '🌱 Growth Timeline' : '🌱 Oś Wzrostu 3D';
    case 'toggle_cinema':
      return en ? '🎬 Cinema Mode' : '🎬 Tryb Kino';
    case 'toggle_showcase':
      return en ? '🌀 Turntable Showcase' : '🌀 Obrót Pokazowy';
    case 'toggle_half_cutaway':
      return en ? '✂️ Half Cutaway' : '✂️ Przekrój 3D';
    case 'toggle_xray':
      return en ? '🦴 X-Ray View' : '🦴 Podgląd RTG';
    case 'toggle_ct_scan':
      return en ? '🔬 CT Scan' : '🔬 Skan CT';
    case 'set_camera': {
      const v = String(a.view || a.preset || a.value || 'iso').toUpperCase();
      return en ? `📷 Camera: ${v}` : `📷 Kamera: ${v}`;
    }
    case 'record_video':
      return en ? '🎥 Record Video' : '🎥 Nagraj Wideo';
    case 'open_specimen_report':
      return en ? '📄 Specimen Report' : '📄 Raport Okazu';
    case 'apply_inspiration': {
      const lbl = a.label || a.preset || a.bio_pattern || a.pattern || 'preset';
      return en ? `⚡ Inspiration: ${lbl}` : `⚡ Wzorzec: ${lbl}`;
    }
    case 'export_download': {
      const fmt = String(a.format || a.target || a.fmt || 'stl').toUpperCase();
      return en ? `⬇️ Export ${fmt}` : `⬇️ Eksport ${fmt}`;
    }
    case 'save_project':
      return en ? '💾 Save Project' : '💾 Zapisz Projekt';
    default:
      return normAction.type;
  }
}

export function createAiCopilotController(ctx = {}) {
  const getCurrentState = () => (typeof ctx.getCurrentState === 'function' ? ctx.getCurrentState() : null);
  const getRenderer = () => (typeof ctx.getRenderer === 'function' ? ctx.getRenderer() : null);
  const getScene = () => (typeof ctx.getScene === 'function' ? ctx.getScene() : null);
  const getCamera = () => (typeof ctx.getCamera === 'function' ? ctx.getCamera() : null);
  const escapeHtml = typeof ctx.escapeHtml === 'function' ? ctx.escapeHtml : defaultEscapeHtml;

  const apiFetch = typeof ctx.apiFetch === 'function'
    ? ctx.apiFetch
    : (url, opts) => fetch(url, opts);

  const postJson = typeof ctx.postJson === 'function'
    ? ctx.postJson
    : async (url, payload, fallbackErr = 'Request error') => {
      const res = await apiFetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: payload !== undefined ? JSON.stringify(payload) : undefined,
      });
      if (!res.ok) {
        let msg = '';
        try {
          const j = await res.json();
          msg = j?.detail || JSON.stringify(j);
        } catch (_e) {
          msg = await res.text();
        }
        throw new Error(`${fallbackErr}: ${msg || res.status}`);
      }
      return res.json();
    };

  const notify = (msg, variant = 'ok', durationMs = 4500) => {
    if (typeof ctx.showAgToast === 'function') {
      ctx.showAgToast(msg, variant, durationMs);
    }
  };

  const safeRenderOnce = () => {
    try {
      if (typeof ctx.renderOnce === 'function') {
        ctx.renderOnce();
        return true;
      }
      const r = getRenderer();
      const s = getScene();
      const c = getCamera();
      if (r && s && c && typeof r.render === 'function') {
        r.render(s, c);
        return true;
      }
    } catch (_e) {
      // Ignore WebGL render errors in headless contexts
    }
    return false;
  };

  const safePushUndoSnapshot = () => {
    try {
      if (typeof ctx.pushUndoSnapshot === 'function') {
        ctx.pushUndoSnapshot();
        return true;
      }
    } catch (_e) {
      // Non-fatal
    }
    return false;
  };

  const triggerDownload = (url, filename = '') => {
    if (!url || typeof url !== 'string') return false;
    if (!url.startsWith('/api/download/')) return false;
    if (typeof ctx.executeDownloadUrl === 'function') {
      ctx.executeDownloadUrl(url, filename);
      return true;
    }
    const a = document.createElement('a');
    a.href = url;
    if (filename) a.download = filename;
    else a.setAttribute('download', '');
    document.body.appendChild(a);
    a.click();
    a.remove();
    return true;
  };

  let isBusy = false;
  let lastResponse = null;
  let lastPendingParams = null;
  let lastPendingDesignPrompt = '';
  let lastActions = [];
  let cachedMemory = null;
  let memoryLoadedOnce = false;
  let speechRecognition = null;
  let voiceListening = false;
  const commandHistory = [];
  let historyCursor = -1;

  function gatherCurrentParams() {
    if (typeof ctx.gatherAssistCurrentParams === 'function') {
      return ctx.gatherAssistCurrentParams() || {};
    }
    if (typeof window !== 'undefined' && typeof window.gatherAssistCurrentParams === 'function') {
      return window.gatherAssistCurrentParams() || {};
    }
    return {};
  }

  function gatherExtendedDiagnostics() {
    const base = (typeof ctx.gatherAssistCurrentDiagnostics === 'function'
      ? ctx.gatherAssistCurrentDiagnostics()
      : {}) || {};
    const out = { ...base };
    const st = getCurrentState();
    if (!st) return out;

    const sm = st.solver_meta || {};
    const pr = st.print_report || {};
    const wa = pr.wall_audit || {};
    const pa = pr.percolation_audit || {};
    const bf = st.bed_fit || {};
    const spec = st.spec || {};

    if (sm.safety_factor !== undefined) out.safety_factor = sm.safety_factor;
    if (sm.max_von_mises_mpa !== undefined) out.max_von_mises_mpa = sm.max_von_mises_mpa;
    if (sm.allowable_stress_mpa !== undefined) out.allowable_stress_mpa = sm.allowable_stress_mpa;
    if (sm.first_eigenfreq_hz !== undefined) out.first_eigenfreq_hz = sm.first_eigenfreq_hz;
    if (sm.buckling_load_factor !== undefined) out.buckling_load_factor = sm.buckling_load_factor;
    if (sm.stability_ok !== undefined) out.stability_ok = sm.stability_ok;
    if (sm.stress_concentration_kt !== undefined) out.stress_concentration_kt = sm.stress_concentration_kt;
    if (sm.vascular_report !== undefined) out.vascular_report = sm.vascular_report;
    else if (sm.vascular_summary !== undefined) out.vascular_report = sm.vascular_summary;

    if (pr.dfam_enforced !== undefined) out.dfam_enforced = Boolean(pr.dfam_enforced);
    if (wa.thin_wall_pct !== undefined) out.thin_wall_pct = wa.thin_wall_pct;
    if (wa.wall_thickness_ok !== undefined) out.wall_thickness_ok = wa.wall_thickness_ok;
    if (wa.measured_min_wall_mm !== undefined) out.measured_min_wall_mm = wa.measured_min_wall_mm;
    if (wa.min_wall_target_mm !== undefined) out.min_wall_target_mm = wa.min_wall_target_mm;

    if (pa.drain_ok !== undefined) out.drain_ok = pa.drain_ok;
    if (pa.void_percolating !== undefined) out.void_percolating = pa.void_percolating;
    if (pa.trapped_pocket_count !== undefined) out.trapped_pocket_count = pa.trapped_pocket_count;
    if (pa.trapped_void_volume_cm3 !== undefined) out.trapped_void_volume_cm3 = pa.trapped_void_volume_cm3;

    if (bf.fits_on_bed !== undefined) out.bed_fits = bf.fits_on_bed;
    if (pr.best_orientation_overhang_pct !== undefined) out.overhang_pct = pr.best_orientation_overhang_pct;
    if (pr.is_watertight !== undefined) out.watertight = pr.is_watertight;

    const targetSf = spec?.loads?.safety_factor;
    if (targetSf !== undefined) out.target_safety_factor = targetSf;

    const paretoVariants = st.variants_batch?.variants || st.pareto_variants;
    if (Array.isArray(paretoVariants)) out.pareto_count = paretoVariants.length;

    return out;
  }

  // =========================================================================
  // (3) VIEWPORT 3D SNAPSHOT (<= 768px width, JPEG 0.72)
  // =========================================================================

  function captureViewportSnapshotBase64(options = {}) {
    try {
      safeRenderOnce();
      const src = document.getElementById('viewport3d') || getRenderer()?.domElement;
      if (!src || !src.width || !src.height) return null;

      const maxWidth = Number(options.maxWidth) > 0 ? Number(options.maxWidth) : 768;
      const quality = typeof options.quality === 'number'
        ? Math.max(0.1, Math.min(0.98, options.quality))
        : 0.72;

      const scale = src.width > maxWidth ? (maxWidth / src.width) : 1;
      const tw = Math.max(1, Math.round(src.width * scale));
      const th = Math.max(1, Math.round(src.height * scale));

      const offscreen = document.createElement('canvas');
      offscreen.width = tw;
      offscreen.height = th;
      const ctx2d = offscreen.getContext('2d');
      if (!ctx2d) return null;

      ctx2d.fillStyle = '#080d11';
      ctx2d.fillRect(0, 0, tw, th);
      ctx2d.imageSmoothingEnabled = true;
      ctx2d.imageSmoothingQuality = 'high';
      ctx2d.drawImage(src, 0, 0, src.width, src.height, 0, 0, tw, th);

      const dataUrl = offscreen.toDataURL('image/jpeg', quality);
      if (!dataUrl || !dataUrl.startsWith('data:image/jpeg;base64,')) {
        return null;
      }
      return dataUrl;
    } catch (_e) {
      return null;
    }
  }

  // =========================================================================
  // (2) STUDIO ACTION EXECUTOR (validated against window.* + auto Undo)
  // =========================================================================

  function isCutawayCurrentlyActive() {
    const sl = document.getElementById('clipSlider');
    if (!sl) return false;
    const maxVal = parseFloat(sl.max);
    const curVal = parseFloat(sl.value);
    if (!Number.isFinite(maxVal) || !Number.isFinite(curVal)) return false;
    return curVal < maxVal - 1.0;
  }

  async function executeSingleAction(rawAction, options = {}) {
    const norm = normalizeActionObject(rawAction);
    if (!norm) {
      return { ok: false, skipped: true, reason: 'unrecognized_action' };
    }

    const skipUndo = options.skipUndo === true;
    if (!skipUndo && SPEC_MUTATING_ACTIONS.has(norm.type)) {
      safePushUndoSnapshot();
    }

    const a = norm.args || {};
    const en = isEnglish();

    try {
      switch (norm.type) {
        case 'set_tab': {
          const rawTab = String(a.tab || a.tab_id || a.value || '').trim();
          const tabId = VALID_TABS.has(rawTab)
            ? rawTab
            : TAB_ALIASES[rawTab.toLowerCase()];
          if (!tabId || typeof window.switchTab !== 'function') {
            return { ok: false, type: norm.type, reason: 'invalid_tab_or_handler' };
          }
          window.switchTab(tabId);
          return { ok: true, type: norm.type, detail: tabId };
        }

        case 'set_design_scope': {
          const rawScope = String(a.scope || a.value || 'conceptual').trim().toLowerCase();
          const scope = (rawScope === 'print_3d' || rawScope === 'print' || rawScope === '3d_print')
            ? 'print_3d'
            : 'conceptual';
          if (typeof window.setDesignScope !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          window.setDesignScope(scope, true);
          return { ok: true, type: norm.type, detail: scope };
        }

        case 'run_stage': {
          const stageNum = parseInt(a.stage ?? a.stage_num ?? a.value, 10);
          if (!Number.isInteger(stageNum) || stageNum < 1 || stageNum > 4 || typeof window.runStage !== 'function') {
            return { ok: false, type: norm.type, reason: 'invalid_stage_or_handler' };
          }
          await window.runStage(stageNum, true);
          return { ok: true, type: norm.type, detail: `stage_${stageNum}` };
        }

        case 'run_genetic': {
          if (typeof window.runGeneticEvolutionNow !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          await window.runGeneticEvolutionNow();
          return { ok: true, type: norm.type };
        }

        case 'open_variants': {
          if (typeof window.openVariantsModal !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          await window.openVariantsModal();
          return { ok: true, type: norm.type };
        }

        case 'toggle_wolff': {
          if (typeof window.toggleWolffLines !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          const force = parseOptionalBool(a.state ?? a.enabled ?? a.force ?? a.value);
          await window.toggleWolffLines(force);
          return { ok: true, type: norm.type, detail: force };
        }

        case 'toggle_gizmos': {
          if (typeof window.toggleGizmos3D !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          const force = parseOptionalBool(a.state ?? a.enabled ?? a.force ?? a.value);
          window.toggleGizmos3D(force);
          return { ok: true, type: norm.type, detail: force };
        }

        case 'toggle_growth_timeline': {
          if (typeof window.toggleGrowthTimeline !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          const force = parseOptionalBool(a.state ?? a.enabled ?? a.force ?? a.value);
          await window.toggleGrowthTimeline(force);
          return { ok: true, type: norm.type, detail: force };
        }

        case 'toggle_cinema': {
          if (typeof window.toggleCinemaMode !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          const force = parseOptionalBool(a.state ?? a.enabled ?? a.force ?? a.value);
          window.toggleCinemaMode(force);
          return { ok: true, type: norm.type, detail: force };
        }

        case 'toggle_showcase': {
          if (typeof window.toggleShowcaseSpecimen !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          const force = parseOptionalBool(a.state ?? a.enabled ?? a.force ?? a.value);
          window.toggleShowcaseSpecimen(force);
          return { ok: true, type: norm.type, detail: force };
        }

        case 'toggle_half_cutaway': {
          if (typeof window.toggleHalfCutaway !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          const force = parseOptionalBool(a.state ?? a.enabled ?? a.force ?? a.value);
          if (force === undefined || isCutawayCurrentlyActive() !== force) {
            window.toggleHalfCutaway();
          }
          return { ok: true, type: norm.type, detail: force };
        }

        case 'toggle_xray': {
          if (typeof window.setMaterialMode !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          const force = parseOptionalBool(a.state ?? a.enabled ?? a.force ?? a.value);
          const isXrayNow = Boolean(document.getElementById('btnModeXray')?.classList.contains('btn-active'));
          const nextXray = force === undefined ? !isXrayNow : force;
          window.setMaterialMode(nextXray ? 'xray' : 'stress');
          return { ok: true, type: norm.type, detail: nextXray };
        }

        case 'toggle_ct_scan': {
          if (typeof window.toggleCtScan !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          const force = parseOptionalBool(a.state ?? a.enabled ?? a.force ?? a.value);
          window.toggleCtScan(force);
          return { ok: true, type: norm.type, detail: force };
        }

        case 'set_camera': {
          const rawView = String(a.view || a.preset || a.value || 'iso').trim().toLowerCase();
          const view = CAMERA_ALIASES[rawView] || 'iso';
          if (view === 'fit') {
            if (typeof window.fitCameraToMesh === 'function') {
              window.fitCameraToMesh();
              return { ok: true, type: norm.type, detail: 'fit' };
            }
          }
          if (typeof window.setCameraPreset !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          window.setCameraPreset(view === 'fit' ? 'iso' : view);
          return { ok: true, type: norm.type, detail: view };
        }

        case 'record_video': {
          if (typeof window.recordShowcaseVideo !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          await window.recordShowcaseVideo();
          return { ok: true, type: norm.type };
        }

        case 'open_specimen_report': {
          if (typeof window.openSpecimenReport !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          await window.openSpecimenReport();
          return { ok: true, type: norm.type };
        }

        case 'apply_inspiration': {
          if (typeof window.applyInspirationPreset !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          const presetKey = String(a.preset || a.inspiration || a.value || '').trim().toLowerCase();
          const tuple = INSPIRATION_PRESETS[presetKey];
          const bioPattern = a.bio_pattern || a.pattern || (tuple ? tuple[0] : '');
          const constructionMode = a.construction_mode || a.mode || (tuple ? tuple[1] : '');
          const optMethod = a.optimizer_method || a.opt_method || (tuple ? tuple[2] : '');
          const label = a.label || (tuple ? tuple[3] : presetKey);
          if (!bioPattern && !constructionMode && !optMethod) {
            return { ok: false, type: norm.type, reason: 'unknown_inspiration_preset' };
          }
          window.applyInspirationPreset(bioPattern, constructionMode, optMethod, label);
          return { ok: true, type: norm.type, detail: label || bioPattern };
        }

        case 'save_project': {
          if (typeof window.saveCurrentProject !== 'function') {
            return { ok: false, type: norm.type, reason: 'missing_handler' };
          }
          await window.saveCurrentProject();
          return { ok: true, type: norm.type };
        }

        case 'export_download': {
          const fmtRaw = String(a.format || a.target || a.fmt || a.value || '').trim().toLowerCase();
          if (fmtRaw === 'project_zip' && typeof window.exportProjectBundleZip === 'function') {
            await window.exportProjectBundleZip();
            return { ok: true, type: norm.type, detail: 'project_zip' };
          }
          if (fmtRaw === 'project_json' && typeof window.exportProjectJsonFile === 'function') {
            await window.exportProjectJsonFile();
            return { ok: true, type: norm.type, detail: 'project_json' };
          }
          let url = DOWNLOAD_URLS[fmtRaw] || '';
          if (!url && typeof a.url === 'string' && a.url.startsWith('/api/download/')) {
            url = a.url;
          }
          if (!url) {
            return { ok: false, type: norm.type, reason: 'unsupported_download_format' };
          }
          const ok = triggerDownload(url, a.filename || '');
          if (ok) {
            notify(
              en ? `⬇️ Downloading ${fmtRaw || url}...` : `⬇️ Pobieranie ${fmtRaw || url}...`,
              'ok',
              3200
            );
          }
          return { ok, type: norm.type, detail: url };
        }

        default:
          return { ok: false, skipped: true, reason: 'unhandled_action' };
      }
    } catch (err) {
      notify(
        `${en ? 'MorfoPilot action failed' : 'Błąd akcji MorfoPilot AI'}: ${err?.message || err}`,
        'err',
        4500
      );
      return { ok: false, type: norm.type, error: String(err?.message || err) };
    }
  }

  async function executeStudioActions(actions, options = {}) {
    if (!Array.isArray(actions) || actions.length === 0) {
      return { executed: 0, failed: 0, results: [] };
    }

    const normalized = actions
      .map(normalizeActionObject)
      .filter(Boolean);

    if (normalized.length === 0) {
      return { executed: 0, failed: 0, results: [] };
    }

    const hasMutation = normalized.some((act) => SPEC_MUTATING_ACTIONS.has(act.type));
    if (hasMutation) {
      safePushUndoSnapshot();
    }

    const results = [];
    let executed = 0;
    let failed = 0;

    for (const act of normalized) {
      const res = await executeSingleAction(act, { ...options, skipUndo: true });
      results.push({ action: act, ...res });
      if (res.ok) executed += 1;
      else if (!res.skipped) failed += 1;
    }

    if (executed > 0 && !options.silent) {
      const en = isEnglish();
      notify(
        en
          ? `⚡ Executed ${executed} Studio action${executed > 1 ? 's' : ''}`
          : `⚡ Wykonano ${executed} ${executed === 1 ? 'akcję' : 'akcje/akcji'} Studio`,
        failed > 0 ? 'warn' : 'ok',
        3400
      );
    }

    return { executed, failed, results };
  }

  // =========================================================================
  // (1) OMNI-COMMAND BAR UI, HOTKEYS & API CALLS
  // =========================================================================

  function isOmniBarOpen() {
    const modal = document.getElementById('copilotOmniModal');
    if (!modal) return false;
    const styleDisplay = modal.style.display;
    if (styleDisplay === 'flex' || styleDisplay === 'block') return true;
    if (styleDisplay === 'none') return false;
    return modal.classList.contains('open');
  }

  function setStatusText(text, variant = 'muted') {
    const el = document.getElementById('copilotOmniStatus');
    if (!el) return;
    el.textContent = text;
    el.dataset.variant = variant;
  }

  function applyPendingParams(customParams = null) {
    const params = (customParams && typeof customParams === 'object')
      ? customParams
      : lastPendingParams;
    if (!params || typeof params !== 'object' || Object.keys(params).length === 0) {
      return false;
    }

    safePushUndoSnapshot();

    const applyFn = typeof ctx.applyAssistParamsObj === 'function'
      ? ctx.applyAssistParamsObj
      : (typeof window !== 'undefined' && typeof window.applyAssistParamsObj === 'function'
        ? window.applyAssistParamsObj
        : null);

    if (!applyFn) {
      notify(
        isEnglish() ? '⚠️ Parameter applier is unavailable.' : '⚠️ Brak funkcji nakładania parametrów.',
        'warn'
      );
      return false;
    }

    applyFn(params);
    const count = Object.keys(params).length;
    notify(
      isEnglish()
        ? `✅ Applied ${count} AI parameter${count > 1 ? 's' : ''} (Ctrl+Z to undo)`
        : `✅ Zastosowano ${count} parametrów AI (Ctrl+Z aby cofnąć)`,
      'ok',
      4200
    );
    return true;
  }

  function renderParamsSection(paramsObj, designPrompt = '', forces = null) {
    const paramsEl = document.getElementById('copilotOmniParams');
    if (!paramsEl) return;

    const entries = (paramsObj && typeof paramsObj === 'object') ? Object.entries(paramsObj) : [];
    if (entries.length === 0 && !designPrompt && !forces) {
      paramsEl.innerHTML = '';
      paramsEl.style.display = 'none';
      return;
    }

    const en = isEnglish();
    const cur = gatherCurrentParams();
    const labels = en ? PARAM_LABELS_EN : PARAM_LABELS_PL;

    paramsEl.innerHTML = '';
    paramsEl.style.display = 'flex';

    if (entries.length > 0) {
      const pillsWrap = document.createElement('div');
      pillsWrap.className = 'copilot-param-pills';

      for (const [key, val] of entries) {
        const pill = document.createElement('span');
        const changed = !paramValuesEqual(key, cur[key], val);
        pill.className = `copilot-param-pill${changed ? ' changed' : ''}`;
        const lbl = labels[key] || key;
        const oldStr = formatParamValue(key, cur[key], en);
        const newStr = formatParamValue(key, val, en);
        pill.innerHTML = changed
          ? `<strong>${escapeHtml(lbl)}:</strong> <span class="copilot-pill-old">${escapeHtml(oldStr)}</span> → <span class="copilot-pill-new">${escapeHtml(newStr)}</span>`
          : `<strong>${escapeHtml(lbl)}:</strong> <span>${escapeHtml(newStr)}</span>`;
        pillsWrap.appendChild(pill);
      }
      paramsEl.appendChild(pillsWrap);
    }

    const btnRow = document.createElement('div');
    btnRow.className = 'copilot-param-actions';

    if (entries.length > 0 || forces) {
      const btnApply = document.createElement('button');
      btnApply.type = 'button';
      btnApply.className = 'btn btn-primary btn-sm';
      btnApply.dataset.copilotApplyParams = '1';
      btnApply.textContent = forces ? (en ? '✅ Use these forces' : '✅ Użyj tych sił') : (en ? '✅ Apply parameters' : '✅ Zastosuj parametry');
      btnApply.addEventListener('click', () => {
        if (forces && ctx.useForces?.(forces)) {
          btnApply.textContent = en ? '✓ They are on the “AI decisions” card' : '✓ Są na karcie „Decyzje AI”';
          btnApply.disabled = true;
          if (!entries.length) return;
        }
        if (applyPendingParams(paramsObj)) {
          btnApply.textContent = en ? '✓ Applied (Ctrl+Z undo)' : '✓ Zastosowano (Ctrl+Z cofa)';
          btnApply.disabled = true;
        }
      });
      btnRow.appendChild(btnApply);
    }

    if (designPrompt) {
      const btnPrompt = document.createElement('button');
      btnPrompt.type = 'button';
      btnPrompt.className = 'btn btn-sm';
      btnPrompt.textContent = en ? '📝 Insert into AI prompt' : '📝 Wstaw opis do promptu';
      btnPrompt.addEventListener('click', () => {
        const inp = document.getElementById('aiPromptInput');
        if (inp) {
          inp.value = designPrompt;
          inp.focus();
        }
        notify(
          en ? '📝 Design prompt inserted.' : '📝 Wstawiono opis projektu do promptu.',
          'ok',
          3000
        );
      });
      btnRow.appendChild(btnPrompt);
    }

    paramsEl.appendChild(btnRow);
  }

  function renderActionsSection(rawActions, autoExecutedIndexes = new Set()) {
    const actionsEl = document.getElementById('copilotOmniActions');
    if (!actionsEl) return;

    const normalized = Array.isArray(rawActions)
      ? rawActions.map(normalizeActionObject).filter(Boolean)
      : [];

    if (normalized.length === 0) {
      actionsEl.innerHTML = '';
      actionsEl.style.display = 'none';
      return;
    }

    const en = isEnglish();
    actionsEl.innerHTML = '';
    actionsEl.style.display = 'flex';

    const chipButtons = [];

    normalized.forEach((act, idx) => {
      const chip = document.createElement('button');
      chip.type = 'button';
      const alreadyDone = autoExecutedIndexes.has(idx);
      chip.className = `btn btn-sm copilot-action-chip${alreadyDone ? ' btn-active done' : ''}`;
      chip.dataset.actionType = act.type;
      const baseLabel = describeActionChip(act, en);
      chip.textContent = alreadyDone ? `✓ ${baseLabel}` : baseLabel;

      chip.addEventListener('click', async () => {
        chip.disabled = true;
        const res = await executeSingleAction(act);
        chip.disabled = false;
        if (res.ok) {
          chip.classList.add('btn-active', 'done');
          chip.textContent = `✓ ${baseLabel}`;
        }
      });

      chipButtons.push({ chip, act, baseLabel });
      actionsEl.appendChild(chip);
    });

    const btnExecAll = document.createElement('button');
    btnExecAll.type = 'button';
    btnExecAll.className = 'btn btn-primary btn-sm copilot-exec-all-btn';
    btnExecAll.dataset.copilotExecAll = '1';
    btnExecAll.textContent = en ? '▶ Run all' : '▶ Wykonaj wszystkie';
    btnExecAll.addEventListener('click', async () => {
      btnExecAll.disabled = true;
      const summary = await executeStudioActions(normalized);
      btnExecAll.disabled = false;
      summary.results.forEach((r, i) => {
        if (r.ok && chipButtons[i]) {
          chipButtons[i].chip.classList.add('btn-active', 'done');
          chipButtons[i].chip.textContent = `✓ ${chipButtons[i].baseLabel}`;
        }
      });
    });
    actionsEl.appendChild(btnExecAll);
  }

  function renderReplySection(data, elapsedMs) {
    const replyEl = document.getElementById('copilotOmniReply');
    if (!replyEl) return;

    const en = isEnglish();
    const replyText = String(data?.reply || (en ? 'Ready.' : 'Gotowe.'));
    const warnText = data?.warning ? String(data.warning) : '';
    const questions = Array.isArray(data?.questions) ? data.questions.filter(Boolean) : [];
    const instantLocal = data?.instant_local === true;
    const used = data?.used || {};

    let metaLine = '';
    if (instantLocal) {
      metaLine = en
        ? `⚡ Instant Studio Command (${elapsedMs} ms)`
        : `⚡ Lokalna komenda Studio (${elapsedMs} ms)`;
    } else if (used.provider) {
      const modelStr = used.model ? ` / ${used.model}` : '';
      metaLine = `🤖 ${used.provider}${modelStr} (${elapsedMs} ms)`;
    } else {
      metaLine = `${elapsedMs} ms`;
    }

    setStatusText(metaLine, instantLocal ? 'instant' : 'ai');

    replyEl.innerHTML = '';
    replyEl.style.display = 'flex';

    const mainDiv = document.createElement('div');
    mainDiv.className = 'copilot-reply-text';
    mainDiv.innerHTML = escapeHtml(replyText).replace(/\n/g, '<br>');
    replyEl.appendChild(mainDiv);

    if (warnText) {
      const warnDiv = document.createElement('div');
      warnDiv.className = 'copilot-reply-warn';
      warnDiv.textContent = `⚠️ ${warnText}`;
      replyEl.appendChild(warnDiv);
    }

    if (questions.length > 0) {
      const qWrap = document.createElement('div');
      qWrap.className = 'copilot-reply-questions';
      questions.forEach((q) => {
        const qBtn = document.createElement('button');
        qBtn.type = 'button';
        qBtn.className = 'btn btn-sm copilot-question-chip';
        qBtn.textContent = `❓ ${String(q)}`;
        qBtn.addEventListener('click', () => {
          const inp = document.getElementById('copilotOmniInput');
          if (inp) {
            inp.value = String(q);
            inp.focus();
          }
        });
        qWrap.appendChild(qBtn);
      });
      replyEl.appendChild(qWrap);
    }
  }

  function bindOmniInputControls() {
    const inp = document.getElementById('copilotOmniInput');
    if (inp && !inp.dataset.copilotBound) {
      inp.dataset.copilotBound = '1';
      inp.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' && !ev.shiftKey) {
          ev.preventDefault();
          runOmniCommand();
        } else if (ev.key === 'ArrowUp' && commandHistory.length > 0) {
          if (historyCursor < commandHistory.length - 1) {
            historyCursor += 1;
            inp.value = commandHistory[commandHistory.length - 1 - historyCursor];
          }
        } else if (ev.key === 'ArrowDown' && historyCursor >= 0) {
          historyCursor -= 1;
          inp.value = historyCursor >= 0
            ? commandHistory[commandHistory.length - 1 - historyCursor]
            : '';
        }
      });
    }
  }

  function openOmniBar(prefillText = null) {
    const modal = document.getElementById('copilotOmniModal');
    if (!modal) return false;

    modal.style.display = 'flex';
    modal.classList.add('open');
    modal.setAttribute('aria-hidden', 'false');
    bindOmniInputControls();

    const inp = document.getElementById('copilotOmniInput');
    if (inp) {
      if (typeof prefillText === 'string') {
        inp.value = prefillText;
      }
      setTimeout(() => {
        inp.focus();
        if (typeof inp.select === 'function' && inp.value) {
          inp.select();
        }
      }, 20);
    }

    if (!memoryLoadedOnce) {
      memoryLoadedOnce = true;
      loadDesignerMemory().catch(() => {});
    }

    return true;
  }

  function closeOmniBar() {
    const modal = document.getElementById('copilotOmniModal');
    if (!modal) return false;
    modal.style.display = 'none';
    modal.classList.remove('open');
    modal.setAttribute('aria-hidden', 'true');
    if (voiceListening) {
      stopVoiceRecognition();
    }
    return true;
  }

  async function runOmniCommand(promptOverride = null, options = {}) {
    const en = isEnglish();
    const inp = document.getElementById('copilotOmniInput');
    const text = String(promptOverride !== null ? promptOverride : (inp?.value || '')).trim();

    if (!text) {
      notify(
        en ? '💬 Type a Studio command or question first.' : '💬 Wpisz polecenie lub pytanie dla MorfoPilot AI.',
        'warn',
        3000
      );
      inp?.focus();
      return null;
    }

    if (isBusy) return null;
    isBusy = true;

    if (inp && promptOverride !== null) {
      inp.value = text;
    }

    if (commandHistory[commandHistory.length - 1] !== text) {
      commandHistory.push(text);
      if (commandHistory.length > 30) commandHistory.shift();
    }
    historyCursor = -1;

    const sendBtn = document.getElementById('copilotOmniSendBtn');
    if (sendBtn) sendBtn.disabled = true;
    setStatusText(en ? '⏳ Thinking...' : '⏳ Analizuję polecenie...', 'loading');

    const startedAt = typeof performance !== 'undefined' ? performance.now() : Date.now();

    try {
      const visionChecked = options.includeVision === true
        || Boolean(document.getElementById('chkCopilotVision')?.checked);

      let snapshotB64 = null;
      if (visionChecked) {
        snapshotB64 = captureViewportSnapshotBase64();
        const previewImg = document.getElementById('copilotOmniVisionPreview');
        if (previewImg) {
          if (snapshotB64) {
            previewImg.src = snapshotB64;
            previewImg.style.display = 'block';
          } else {
            previewImg.style.display = 'none';
          }
        }
      }

      const providerSel = document.getElementById('copilotProviderSelect')
        || document.getElementById('assistProviderSelect');
      const modelSel = document.getElementById('copilotModelSelect')
        || document.getElementById('assistModelSelect');

      const payload = {
        text,
        lang: en ? 'en' : 'pl',
        provider: providerSel?.value || 'heuristic_assistant',
        model: modelSel?.value || null,
        current_params: gatherCurrentParams(),
        current_diagnostics: gatherExtendedDiagnostics(),
        viewport_snapshot_base64: snapshotB64,
        allow_llm_fallback: options.allowLlmFallback !== false,
        description: document.getElementById('aiPromptInput')?.value.trim() || '',
        forces: ctx.shownForces?.() || null,
      };

      let data = await postJson(
        '/api/ai/assistant/command',
        payload,
        en ? 'MorfoPilot command failed' : 'Błąd polecenia MorfoPilot AI'
      );

      if (data?.pending === true && data?.request_id) {
        const reqId = encodeURIComponent(String(data.request_id));
        const langParam = en ? 'en' : 'pl';
        const pollDeadline = Date.now() + 90000;
        setStatusText(
          en ? '⏳ Grok Bot is working (bridge)...' : '⏳ Grok Bot pracuje przez most (1–2 min)...',
          'busy'
        );
        while (Date.now() < pollDeadline) {
          await new Promise(resolve => setTimeout(resolve, 1500));
          const pollResp = await apiFetch(`/api/ai/assistant/poll/${reqId}?lang=${langParam}`);
          if (!pollResp.ok) {
            const errTxt = await pollResp.text().catch(() => String(pollResp.status));
            throw new Error(en ? `Grok Bot poll failed: ${errTxt}` : `Błąd odczytu mostu Grok Bot: ${errTxt}`);
          }
          const polled = await pollResp.json();
          if (polled && polled.pending === false) {
            data = polled;
            break;
          }
        }
        if (data?.pending === true) {
          throw new Error(
            en
              ? 'Timed out waiting for Grok Bot bridge reply (90 s).'
              : 'Przekroczono czas oczekiwania na odpowiedź z mostu Grok Bot (90 s).'
          );
        }
      }

      const elapsedMs = Math.max(
        1,
        Math.round((typeof performance !== 'undefined' ? performance.now() : Date.now()) - startedAt)
      );

      lastResponse = data;
      lastPendingParams = (data?.params && typeof data.params === 'object' && Object.keys(data.params).length > 0)
        ? data.params
        : null;
      lastPendingDesignPrompt = typeof data?.design_prompt === 'string' ? data.design_prompt : '';
      lastActions = Array.isArray(data?.actions) ? data.actions : [];

      renderReplySection(data, elapsedMs);
      renderParamsSection(lastPendingParams, lastPendingDesignPrompt, data?.forces || null);

      const autoExecChecked = Boolean(document.getElementById('chkCopilotAutoExec')?.checked);
      const autoExecutedIndexes = new Set();

      if (data?.instant_local === true && autoExecChecked && lastActions.length > 0) {
        const normalizedAll = lastActions.map(normalizeActionObject);
        const safeBatch = [];
        const safeIdxMap = [];
        normalizedAll.forEach((act, idx) => {
          if (act && (SAFE_AUTO_EXEC_ACTIONS.has(act.type) || act.safe === true)) {
            safeBatch.push(act);
            safeIdxMap.push(idx);
          }
        });

        if (safeBatch.length > 0) {
          const execSummary = await executeStudioActions(safeBatch, { auto: true });
          execSummary.results.forEach((r, i) => {
            if (r.ok) autoExecutedIndexes.add(safeIdxMap[i]);
          });
        }
      }

      renderActionsSection(lastActions, autoExecutedIndexes);
      return data;
    } catch (err) {
      const msg = err?.message || String(err);
      setStatusText(`❌ ${msg}`, 'error');
      const replyEl = document.getElementById('copilotOmniReply');
      if (replyEl) {
        replyEl.style.display = 'flex';
        replyEl.innerHTML = `<div class="copilot-reply-warn">❌ ${escapeHtml(msg)}</div>`;
      }
      notify(`❌ ${msg}`, 'err', 5000);
      return null;
    } finally {
      isBusy = false;
      if (sendBtn) sendBtn.disabled = false;
    }
  }

  // =========================================================================
  // (4) CONTEXTUAL 1-CLICK DIAGNOSTICS
  // =========================================================================

  function buildDiagnosticPrompt(focusTopic = '') {
    const en = isEnglish();
    const diag = gatherExtendedDiagnostics();
    const params = gatherCurrentParams();
    const topic = String(focusTopic || '').trim().toLowerCase();

    const sf = Number(diag.safety_factor);
    const targetSf = Number(diag.target_safety_factor ?? params.target_safety_factor ?? 2.0);
    const buck = Number(diag.buckling_load_factor);
    const thinPct = Number(diag.thin_wall_pct);
    const minWall = Number(diag.measured_min_wall_mm);
    const targetWall = Number(diag.min_wall_target_mm);
    const trappedCnt = Number(diag.trapped_pocket_count);
    const trappedVol = Number(diag.trapped_void_volume_cm3);

    const isPrint3d = String(params.design_scope || diag.design_scope || 'conceptual') === 'print_3d';
    const hasLowSf = Number.isFinite(sf) && Number.isFinite(targetSf) && sf < targetSf;
    const hasBucklingRisk = diag.stability_ok === false || (Number.isFinite(buck) && buck < 1.25);
    const hasThinWall = isPrint3d && (diag.wall_thickness_ok === false || (Number.isFinite(thinPct) && thinPct > 10));
    const hasDrainIssue = isPrint3d && (diag.drain_ok === false || (Number.isFinite(trappedCnt) && trappedCnt > 0 && diag.void_percolating === false));

    let effectiveTopic = topic;
    if (!effectiveTopic || effectiveTopic === 'auto') {
      if (hasLowSf) effectiveTopic = 'sf';
      else if (hasBucklingRisk) effectiveTopic = 'buckling';
      else if (hasThinWall) effectiveTopic = 'thin_wall';
      else if (hasDrainIssue) effectiveTopic = 'drain';
      else effectiveTopic = 'health';
    }

    const metricsBits = [];
    if (Number.isFinite(sf)) metricsBits.push(`SF=${sf.toFixed(2)} (cel/target ${targetSf.toFixed(2)})`);
    if (Number.isFinite(buck)) metricsBits.push(`buckling=${buck.toFixed(2)}`);
    if (diag.first_eigenfreq_hz !== undefined && diag.first_eigenfreq_hz !== null) {
      metricsBits.push(`f1=${diag.first_eigenfreq_hz}Hz`);
    }
    if (Number.isFinite(minWall)) {
      metricsBits.push(`min_wall=${minWall}mm/${Number.isFinite(targetWall) ? targetWall : '?'}mm (thin=${Number.isFinite(thinPct) ? thinPct : 0}%)`);
    }
    if (Number.isFinite(trappedCnt) && trappedCnt > 0) {
      metricsBits.push(`trapped_pockets=${trappedCnt} (${Number.isFinite(trappedVol) ? trappedVol : 0} cm3)`);
    }
    if (diag.bed_fits === false) metricsBits.push('bed_fits=false');

    const metricSummary = metricsBits.length > 0 ? ` [${metricsBits.join(', ')}]` : '';

    if (effectiveTopic === 'sf' || effectiveTopic === 'safety' || effectiveTopic === 'strength') {
      return en
        ? `Diagnose low Safety Factor (SF < target)${metricSummary}. Inspect the 3D viewport snapshot and FEM diagnostics, explain the weak region, and propose concrete parameter fixes (volume_fraction, cortical_shell_mm, material, or wolff_field_align) plus Studio actions.`
        : `Zdiagnozuj niski współczynnik bezpieczeństwa (SF poniżej celu)${metricSummary}. Oceń zrzut widoku 3D i metryki MES, wskaż najsłabszy obszar i zaproponuj konkretne poprawki parametrów (volume_fraction, cortical_shell_mm, materiał, wyrównanie Wolffa) oraz akcje Studio.`;
    }

    if (effectiveTopic === 'buckling' || effectiveTopic === 'stability') {
      return en
        ? `Diagnose structural buckling / stability risk${metricSummary}. Inspect the 3D geometry and modal/buckling diagnostics, explain where slender struts may buckle, and propose parameter changes (ribs/double_skin, cortical_shell_mm, volume_fraction, bionic pattern) to stabilize the structure.`
        : `Zdiagnozuj ryzyko wyboczenia i utraty stateczności${metricSummary}. Oceń widok 3D i diagnostykę wyboczenia, wskaż smukłe obszary i zaproponuj konkretne parametry wzmacniające sztywność (żebra/double_skin, grubość powłoki, volume_fraction, wzorzec bioniczny).`;
    }

    if (effectiveTopic === 'thin_wall' || effectiveTopic === 'wall' || effectiveTopic === 'walls') {
      return en
        ? `Diagnose thin wall printability warnings${metricSummary}. Inspect the 3D snapshot and wall audit, and suggest concrete parameter fixes (cortical_shell_mm, trabecular_scale_mm, nozzle_mm, or print_structure_mode) to eliminate unprintable thin walls.`
        : `Zdiagnozuj problem cienkich ścianek${metricSummary}. Oceń zrzut 3D i audyt ścianek oraz zaproponuj konkretne poprawki parametrów (cortical_shell_mm, trabecular_scale_mm, dysza lub strategia druku), aby wyeliminować zbyt cienkie elementy.`;
    }

    if (effectiveTopic === 'drain' || effectiveTopic === 'percolation' || effectiveTopic === 'trapped' || effectiveTopic === 'powder' || effectiveTopic === 'resin') {
      return en
        ? `Diagnose trapped powder / resin pockets and drainage issues${metricSummary}. Inspect the 3D snapshot and percolation audit, and recommend parameter fixes (murray_vascular_channels, trabecular_porosity, hollow_shell/openwork_lattice, drain strategy) to open percolation.`
        : `Zdiagnozuj uwięziony proszek/żywicę i problem drenażu wewnętrznych komór${metricSummary}. Oceń zrzut 3D i audyt perkolacji oraz zaproponuj poprawki (kanały naczyniowe Murraya, porowatość, siatka ażurowa / drenaż), aby udrożnić odpływ.`;
    }

    if (!isPrint3d) {
      return en
        ? `Run a conceptual pure-physics & internal-structure check (zero manufacturing/formwork constraints) on the current 3D model${metricSummary}. Evaluate the viewport snapshot, SF, buckling, Wolff alignment, and internal structure suitability (bone-like core, hollow shell, or deliberate solid monolith), then suggest the top 2-3 high-impact improvements.`
        : `Przeprowadź diagnostykę czystej fizyki i struktury wewnętrznej w trybie koncepcyjnym (preludium technologii przyszłości, zero ograniczeń produkcji/szalunku)${metricSummary}. Oceń zrzut widoku 3D, SF, wyboczenie, zgodność z polem Wolffa i sensowność wnętrza (kość/TPMS, pusta powłoka lub świadomy monolit), a następnie zaproponuj 2-3 najskuteczniejsze poprawki.`;
    }

    return en
      ? `Run a full structural & morphogenesis health check on the current 3D model${metricSummary}. Evaluate the viewport snapshot, SF, buckling, thin walls, drainage, and bionic aesthetics, then suggest the top 2-3 high-impact parameter improvements and Studio actions.`
      : `Przeprowadź pełną diagnostykę wytrzymałościową i morfogenezy obecnego modelu 3D${metricSummary}. Oceń zrzut widoku 3D, SF, wyboczenie, grubość ścianek, drenaż i estetykę bioniczną, a następnie zaproponuj 2-3 najskuteczniejsze poprawki parametrów i akcje Studio.`;
  }

  async function diagnoseCurrentModel(focusTopic = '') {
    const query = buildDiagnosticPrompt(focusTopic);
    openOmniBar(query);
    const chkVision = document.getElementById('chkCopilotVision');
    if (chkVision) chkVision.checked = true;
    return runOmniCommand(query, { includeVision: true });
  }

  // =========================================================================
  // (5A) VOICE INPUT (Web Speech API, PL/EN with fallback toast)
  // =========================================================================

  function updateVoiceButtonUI(listening) {
    const btn = document.getElementById('copilotOmniVoiceBtn');
    if (!btn) return;
    btn.classList.toggle('btn-active', listening);
    btn.classList.toggle('listening', listening);
    btn.setAttribute('aria-pressed', listening ? 'true' : 'false');
  }

  function stopVoiceRecognition() {
    voiceListening = false;
    updateVoiceButtonUI(false);
    if (speechRecognition) {
      try {
        speechRecognition.stop();
      } catch (_e) {
        // Already stopped
      }
    }
  }

  function toggleVoiceCommand() {
    const en = isEnglish();
    const SpeechRec = typeof window !== 'undefined'
      ? (window.SpeechRecognition || window.webkitSpeechRecognition)
      : null;

    if (!SpeechRec) {
      notify(
        en
          ? '⚠️ Voice input (Web Speech API) is not supported in this browser.'
          : '⚠️ Sterowanie głosem (Web Speech API) nie jest obsługiwane w tej przeglądarce.',
        'warn',
        4500
      );
      return false;
    }

    if (voiceListening) {
      stopVoiceRecognition();
      setStatusText(en ? '🎙️ Voice input stopped.' : '🎙️ Zatrzymano nasłuchiwanie.', 'muted');
      return false;
    }

    if (!isOmniBarOpen()) {
      openOmniBar();
    }

    try {
      const rec = new SpeechRec();
      rec.lang = en ? 'en-US' : 'pl-PL';
      rec.interimResults = true;
      rec.continuous = false;
      rec.maxAlternatives = 1;

      let finalTranscript = '';

      rec.onstart = () => {
        voiceListening = true;
        updateVoiceButtonUI(true);
        setStatusText(
          en ? '🎙️ Listening (en-US)... speak a command' : '🎙️ Nasłuchiwanie (pl-PL)... powiedz polecenie',
          'listening'
        );
      };

      rec.onresult = (event) => {
        let interim = '';
        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          const res = event.results[i];
          const text = res?.[0]?.transcript || '';
          if (res.isFinal) finalTranscript += text;
          else interim += text;
        }
        const combined = (finalTranscript || interim).trim();
        const inp = document.getElementById('copilotOmniInput');
        if (inp && combined) {
          inp.value = combined;
        }
      };

      rec.onerror = (event) => {
        const errCode = event?.error || 'unknown';
        if (errCode !== 'aborted') {
          notify(
            en
              ? `🎙️ Voice recognition error: ${errCode}`
              : `🎙️ Błąd rozpoznawania mowy: ${errCode}`,
            'warn',
            4000
          );
        }
      };

      rec.onend = () => {
        voiceListening = false;
        updateVoiceButtonUI(false);
        const spoken = finalTranscript.trim();
        if (spoken) {
          runOmniCommand(spoken);
        } else {
          setStatusText(en ? '🎙️ No speech detected.' : '🎙️ Nie wykryto mowy.', 'muted');
        }
      };

      speechRecognition = rec;
      rec.start();
      return true;
    } catch (err) {
      voiceListening = false;
      updateVoiceButtonUI(false);
      notify(
        `${en ? '🎙️ Failed to start voice input' : '🎙️ Nie udało się uruchomić mikrofonu'}: ${err?.message || err}`,
        'err',
        4500
      );
      return false;
    }
  }

  // =========================================================================
  // (5B) DESIGNER MEMORY (GET/POST /api/ai/assistant/memory)
  // =========================================================================

  function syncMemoryToDom(mem) {
    if (!mem || typeof mem !== 'object') return;
    const setVal = (id, val) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.value = (val === null || val === undefined) ? '' : String(val);
    };
    setVal('copilotMemScope', mem.preferred_scope ?? '');
    setVal('copilotMemPrinter', mem.preferred_printer ?? '');
    setVal('copilotMemMaterial', mem.preferred_material ?? '');
    setVal('copilotMemPattern', mem.preferred_pattern ?? '');
    setVal('copilotMemSf', mem.preferred_sf ?? '');
    setVal('copilotMemNotes', mem.notes ?? '');
  }

  function readMemoryFromDom() {
    const readVal = (id) => {
      const el = document.getElementById(id);
      return el ? String(el.value || '').trim() : '';
    };
    const sfRaw = readVal('copilotMemSf');
    const sfParsed = sfRaw !== '' ? parseFloat(sfRaw) : null;
    return {
      preferred_scope: readVal('copilotMemScope'),
      preferred_printer: readVal('copilotMemPrinter'),
      preferred_material: readVal('copilotMemMaterial'),
      preferred_pattern: readVal('copilotMemPattern'),
      preferred_sf: (sfParsed !== null && Number.isFinite(sfParsed)) ? sfParsed : null,
      notes: readVal('copilotMemNotes'),
    };
  }

  async function loadDesignerMemory() {
    const en = isEnglish();
    try {
      const res = await apiFetch('/api/ai/assistant/memory');
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = await res.json();
      const mem = (data && typeof data.memory === 'object' && data.memory !== null)
        ? data.memory
        : (data && typeof data === 'object' ? data : {});
      cachedMemory = mem;
      syncMemoryToDom(mem);
      const statusEl = document.getElementById('copilotMemStatus');
      if (statusEl) {
        statusEl.textContent = en ? 'Memory synced' : 'Pamięć wczytana';
      }
      return mem;
    } catch (err) {
      const statusEl = document.getElementById('copilotMemStatus');
      if (statusEl) {
        statusEl.textContent = en ? 'Memory offline' : 'Brak połączenia z pamięcią';
      }
      return null;
    }
  }

  async function saveDesignerMemory(overrideData = null) {
    const en = isEnglish();
    const domData = readMemoryFromDom();
    const payload = (overrideData && typeof overrideData === 'object')
      ? { ...domData, ...overrideData }
      : domData;

    try {
      const data = await postJson(
        '/api/ai/assistant/memory',
        payload,
        en ? 'Failed to save designer memory' : 'Błąd zapisu pamięci projektanta'
      );
      const saved = (data && typeof data.memory === 'object' && data.memory !== null)
        ? data.memory
        : (data && typeof data === 'object' ? data : payload);
      cachedMemory = saved;
      syncMemoryToDom(saved);
      const statusEl = document.getElementById('copilotMemStatus');
      if (statusEl) {
        statusEl.textContent = en ? 'Saved ✓' : 'Zapisano ✓';
      }
      notify(
        en ? '💾 Designer memory saved' : '💾 Zapisano pamięć projektanta',
        'ok',
        3200
      );
      return saved;
    } catch (err) {
      const msg = err?.message || String(err);
      notify(`❌ ${msg}`, 'err', 4500);
      return null;
    }
  }

  // =========================================================================
  // GLOBAL KEYBOARD LISTENER (Ctrl+K / Cmd+K & Escape)
  // =========================================================================

  function onGlobalKeyDown(ev) {
    const key = (ev.key || '').toLowerCase();
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && key === 'k') {
      ev.preventDefault();
      ev.stopPropagation();
      if (isOmniBarOpen()) {
        closeOmniBar();
      } else {
        openOmniBar();
      }
      return;
    }

    if (key === 'escape' && isOmniBarOpen()) {
      ev.preventDefault();
      ev.stopPropagation();
      closeOmniBar();
    }
  }

  if (typeof document !== 'undefined') {
    if (typeof window !== 'undefined' && typeof window.__biotopCopilotKeyHandler === 'function') {
      document.removeEventListener('keydown', window.__biotopCopilotKeyHandler);
    }
    document.addEventListener('keydown', onGlobalKeyDown);
    if (typeof window !== 'undefined') {
      window.__biotopCopilotKeyHandler = onGlobalKeyDown;
    }
  }

  function destroy() {
    if (voiceListening) stopVoiceRecognition();
    if (typeof document !== 'undefined') {
      document.removeEventListener('keydown', onGlobalKeyDown);
    }
    if (typeof window !== 'undefined' && window.__biotopCopilotKeyHandler === onGlobalKeyDown) {
      delete window.__biotopCopilotKeyHandler;
    }
  }

  return {
    openOmniBar,
    closeOmniBar,
    isOmniBarOpen,
    runOmniCommand,
    executeStudioActions,
    executeSingleAction,
    applyPendingParams,
    captureViewportSnapshotBase64,
    diagnoseCurrentModel,
    toggleVoiceCommand,
    isVoiceListening: () => voiceListening,
    loadDesignerMemory,
    saveDesignerMemory,
    getDesignerMemory: () => cachedMemory,
    getLastResponse: () => lastResponse,
    destroy,
  };
}

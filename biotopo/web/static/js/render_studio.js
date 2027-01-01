/**
 * BioTop Studio — Lightweight High-Impact 3D Rendering Module
 *
 * Provides procedural Z-up Studio IBL (PMREMGenerator), PCFSoftShadowMap
 * real-time shadows with a scale-adaptive shadow-catcher ground plane,
 * material-aware PBR profiles for all 15 BioTop materials, 4 curated
 * studio lighting presets, smooth camera transitions, and Studio PNG export.
 */

const PRESET_STORAGE_KEY = 'biotop_render_preset';
const SHADOWS_STORAGE_KEY = 'biotop_render_shadows';
const BACKDROP_STORAGE_KEY = 'biotop_render_backdrop';

export const RENDER_BACKDROPS = {
  auto: { id: 'auto', scenic: true },
  christmas_room: { id: 'christmas_room', scenic: true },
  garden_outdoor: { id: 'garden_outdoor', scenic: true },
  modern_interior: { id: 'modern_interior', scenic: true },
  engineering_lab: { id: 'engineering_lab', scenic: true },
  art_gallery: { id: 'art_gallery', scenic: true },
  studio_dark: { id: 'studio_dark', scenic: false },
  studio_light: { id: 'studio_light', scenic: false },
  custom_image: { id: 'custom_image', scenic: false },
};

export function detectBackdropFromContext({
  projectName = '',
  description = '',
  prompt = '',
  archetype = '',
} = {}) {
  const hay = `${projectName} ${description} ${prompt} ${archetype}`
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '');

  if (/(bombk|choink|swiet|gwiazdk|christmas|ornament|holiday|xmas|bauble|kocioroz)/.test(hay)) {
    return 'christmas_room';
  }
  if (/(altan|pergol|ogrod|park|pawilon|dom\b|house|gazebo|garden|outdoor|bench|lawk|architektur|bridge|most)/.test(hay)) {
    return 'garden_outdoor';
  }
  if (/(krzes|fotel|lamp|stolik|biurk|sluchawk|pokoj|salon|chair|furniture|desk|headphone|interior|room|stool|table|meble)/.test(hay)) {
    return 'modern_interior';
  }
  if (/(wspornik|dron|silnik|ramie|lotnic|mechanik|bracket|drone|engine|aerospace|cantilever|truss|robot|femur|gear)/.test(hay)) {
    return 'engineering_lab';
  }
  if (/(rzez|statu|wazon|sztuk|sculpt|vase|art|gallery|museum|organic_sculpt)/.test(hay)) {
    return 'art_gallery';
  }
  return 'studio_dark';
}

export const RENDER_PRESETS = {
  biolab: {
    id: 'biolab',
    exposure: 1.08,
    envIntensity: 1.0,
    hemi: { sky: 0xeef6ff, groundDark: 0x0b1f1c, groundLight: 0xc2d1c8, intensity: 0.62 },
    key: { color: 0xfffaf2, intensity: 1.65 },
    rim: { color: 0x38bdf8, intensity: 0.95 },
    fill: { color: 0x10b981, intensity: 0.48 },
    shadowOpacityDark: 0.36,
    shadowOpacityLight: 0.22,
    floorTintDark: 'rgba(16, 185, 129, 0.10)',
    floorTintLight: 'rgba(15, 118, 110, 0.08)',
    ibl: {
      ceiling: [0xf4fbff, 2.2],
      keyPanel: [0xfff6e8, 2.8],
      rimPanel: [0x38bdf8, 1.9],
      fillPanel: [0x10b981, 0.9],
      floor: [0x091618, 0.35],
      ambient: [0x14262b, 0.55],
    },
  },
  studio: {
    id: 'studio',
    exposure: 1.12,
    envIntensity: 1.15,
    hemi: { sky: 0xffffff, groundDark: 0x1c252c, groundLight: 0xd8e2dc, intensity: 0.72 },
    key: { color: 0xffffff, intensity: 1.72 },
    rim: { color: 0xdbeafe, intensity: 0.92 },
    fill: { color: 0xfef3c7, intensity: 0.44 },
    shadowOpacityDark: 0.34,
    shadowOpacityLight: 0.24,
    floorTintDark: 'rgba(226, 232, 240, 0.09)',
    floorTintLight: 'rgba(100, 116, 139, 0.09)',
    ibl: {
      ceiling: [0xffffff, 2.6],
      keyPanel: [0xfffdf8, 3.0],
      rimPanel: [0xe0f2fe, 2.1],
      fillPanel: [0xfef9c3, 1.0],
      floor: [0x182026, 0.45],
      ambient: [0x232d35, 0.65],
    },
  },
  clay: {
    id: 'clay',
    exposure: 1.04,
    envIntensity: 0.78,
    hemi: { sky: 0xf8fafc, groundDark: 0x1e2428, groundLight: 0xd1d5db, intensity: 0.85 },
    key: { color: 0xfff4e6, intensity: 1.48 },
    rim: { color: 0xcbd5e1, intensity: 0.68 },
    fill: { color: 0xe2e8f0, intensity: 0.42 },
    shadowOpacityDark: 0.32,
    shadowOpacityLight: 0.20,
    floorTintDark: 'rgba(203, 213, 225, 0.07)',
    floorTintLight: 'rgba(71, 85, 105, 0.07)',
    ibl: {
      ceiling: [0xf8fafc, 1.9],
      keyPanel: [0xfff5e8, 2.1],
      rimPanel: [0xe2e8f0, 1.4],
      fillPanel: [0xcbd5e1, 0.9],
      floor: [0x1f2428, 0.5],
      ambient: [0x2a3137, 0.7],
    },
  },
  dramatic: {
    id: 'dramatic',
    exposure: 1.16,
    envIntensity: 1.12,
    hemi: { sky: 0xc7e2ff, groundDark: 0x050a0e, groundLight: 0x94a3b8, intensity: 0.32 },
    key: { color: 0xfff7ed, intensity: 2.25 },
    rim: { color: 0x38bdf8, intensity: 1.38 },
    fill: { color: 0x0ea5e9, intensity: 0.25 },
    shadowOpacityDark: 0.48,
    shadowOpacityLight: 0.30,
    floorTintDark: 'rgba(56, 189, 248, 0.11)',
    floorTintLight: 'rgba(14, 116, 144, 0.09)',
    ibl: {
      ceiling: [0xe0f2fe, 1.6],
      keyPanel: [0xfff3e0, 3.6],
      rimPanel: [0x38bdf8, 2.8],
      fillPanel: [0x0f172a, 0.35],
      floor: [0x04080b, 0.15],
      ambient: [0x09131a, 0.3],
    },
  },
};

export const MATERIAL_PBR_PROFILES = {
  pla: {
    metalness: 0.02,
    roughness: 0.38,
    clearcoat: 0.18,
    clearcoatRoughness: 0.32,
    sheen: 0.0,
    sheenRoughness: 0.6,
    envMapIntensity: 0.9,
  },
  petg: {
    metalness: 0.02,
    roughness: 0.24,
    clearcoat: 0.55,
    clearcoatRoughness: 0.18,
    sheen: 0.0,
    sheenRoughness: 0.5,
    envMapIntensity: 1.05,
  },
  asa: {
    metalness: 0.02,
    roughness: 0.34,
    clearcoat: 0.25,
    clearcoatRoughness: 0.28,
    sheen: 0.0,
    sheenRoughness: 0.5,
    envMapIntensity: 0.92,
  },
  pa_cf: {
    metalness: 0.14,
    roughness: 0.44,
    clearcoat: 0.12,
    clearcoatRoughness: 0.42,
    sheen: 0.28,
    sheenRoughness: 0.48,
    envMapIntensity: 1.05,
  },
  tpu: {
    metalness: 0.0,
    roughness: 0.56,
    clearcoat: 0.14,
    clearcoatRoughness: 0.45,
    sheen: 0.42,
    sheenRoughness: 0.52,
    envMapIntensity: 0.8,
  },
  resin_tough: {
    metalness: 0.02,
    roughness: 0.18,
    clearcoat: 0.72,
    clearcoatRoughness: 0.14,
    sheen: 0.0,
    sheenRoughness: 0.4,
    envMapIntensity: 1.15,
  },
  pa12_sls: {
    metalness: 0.02,
    roughness: 0.68,
    clearcoat: 0.0,
    clearcoatRoughness: 0.6,
    sheen: 0.22,
    sheenRoughness: 0.72,
    envMapIntensity: 0.72,
  },
  alsi10mg: {
    metalness: 0.88,
    roughness: 0.28,
    clearcoat: 0.1,
    clearcoatRoughness: 0.25,
    sheen: 0.0,
    sheenRoughness: 0.4,
    envMapIntensity: 1.35,
  },
  ti64: {
    metalness: 0.92,
    roughness: 0.26,
    clearcoat: 0.08,
    clearcoatRoughness: 0.22,
    sheen: 0.0,
    sheenRoughness: 0.4,
    envMapIntensity: 1.4,
  },
  ss316l: {
    metalness: 0.94,
    roughness: 0.20,
    clearcoat: 0.12,
    clearcoatRoughness: 0.16,
    sheen: 0.0,
    sheenRoughness: 0.4,
    envMapIntensity: 1.45,
  },
  concrete_3dp: {
    metalness: 0.0,
    roughness: 0.86,
    clearcoat: 0.0,
    clearcoatRoughness: 0.8,
    sheen: 0.06,
    sheenRoughness: 0.9,
    envMapIntensity: 0.55,
  },
  concrete: {
    metalness: 0.0,
    roughness: 0.84,
    clearcoat: 0.0,
    clearcoatRoughness: 0.8,
    sheen: 0.05,
    sheenRoughness: 0.9,
    envMapIntensity: 0.55,
  },
  reinforced_concrete: {
    metalness: 0.08,
    roughness: 0.78,
    clearcoat: 0.0,
    clearcoatRoughness: 0.75,
    sheen: 0.06,
    sheenRoughness: 0.85,
    envMapIntensity: 0.62,
  },
  gypsum: {
    metalness: 0.0,
    roughness: 0.72,
    clearcoat: 0.04,
    clearcoatRoughness: 0.75,
    sheen: 0.05,
    sheenRoughness: 0.85,
    envMapIntensity: 0.72,
  },
  geopolymer: {
    metalness: 0.0,
    roughness: 0.88,
    clearcoat: 0.0,
    clearcoatRoughness: 0.85,
    sheen: 0.1,
    sheenRoughness: 0.88,
    envMapIntensity: 0.52,
  },
  wood_composite: {
    metalness: 0.0,
    roughness: 0.74,
    clearcoat: 0.04,
    clearcoatRoughness: 0.65,
    sheen: 0.18,
    sheenRoughness: 0.72,
    envMapIntensity: 0.65,
  },
  gl24h: {
    metalness: 0.0,
    roughness: 0.68,
    clearcoat: 0.08,
    clearcoatRoughness: 0.55,
    sheen: 0.14,
    sheenRoughness: 0.7,
    envMapIntensity: 0.68,
  },  // v1.0.6 foam cores and advanced materials
  pu_foam_structural: {
    metalness: 0.0,
    roughness: 0.86,
    clearcoat: 0.0,
    clearcoatRoughness: 0.8,
    sheen: 0.22,
    sheenRoughness: 0.9,
    envMapIntensity: 0.5,
  },
  pu_foam_cf_reinforced: {
    metalness: 0.06,
    roughness: 0.7,
    clearcoat: 0.06,
    clearcoatRoughness: 0.6,
    sheen: 0.18,
    sheenRoughness: 0.8,
    envMapIntensity: 0.6,
  },
  syntactic_foam_epoxy: {
    metalness: 0.02,
    roughness: 0.62,
    clearcoat: 0.12,
    clearcoatRoughness: 0.5,
    sheen: 0.1,
    sheenRoughness: 0.7,
    envMapIntensity: 0.65,
  },
  al_foam_closed_cell: {
    metalness: 0.82,
    roughness: 0.58,
    clearcoat: 0.04,
    clearcoatRoughness: 0.5,
    sheen: 0.0,
    sheenRoughness: 0.6,
    envMapIntensity: 0.95,
  },
  cmf_steel_foam: {
    metalness: 0.85,
    roughness: 0.52,
    clearcoat: 0.05,
    clearcoatRoughness: 0.45,
    sheen: 0.0,
    sheenRoughness: 0.6,
    envMapIntensity: 1.0,
  },
  cmf_titanium_foam: {
    metalness: 0.8,
    roughness: 0.5,
    clearcoat: 0.06,
    clearcoatRoughness: 0.42,
    sheen: 0.0,
    sheenRoughness: 0.6,
    envMapIntensity: 1.0,
  },
  graphene_aerogel_foam: {
    metalness: 0.12,
    roughness: 0.92,
    clearcoat: 0.0,
    clearcoatRoughness: 0.85,
    sheen: 0.35,
    sheenRoughness: 0.9,
    envMapIntensity: 0.45,
  },
  niti_shape_memory_foam: {
    metalness: 0.78,
    roughness: 0.42,
    clearcoat: 0.1,
    clearcoatRoughness: 0.35,
    sheen: 0.0,
    sheenRoughness: 0.5,
    envMapIntensity: 1.05,
  },
  bulk_metallic_glass: {
    metalness: 0.95,
    roughness: 0.12,
    clearcoat: 0.6,
    clearcoatRoughness: 0.08,
    sheen: 0.0,
    sheenRoughness: 0.4,
    envMapIntensity: 1.2,
  },
  cnt_buckypaper_composite: {
    metalness: 0.2,
    roughness: 0.55,
    clearcoat: 0.15,
    clearcoatRoughness: 0.45,
    sheen: 0.25,
    sheenRoughness: 0.7,
    envMapIntensity: 0.7,
  },
  diamond_nanothread_matrix: {
    metalness: 0.1,
    roughness: 0.18,
    clearcoat: 0.7,
    clearcoatRoughness: 0.1,
    sheen: 0.0,
    sheenRoughness: 0.4,
    envMapIntensity: 1.25,
  },
  spider_silk_biocomposite: {
    metalness: 0.0,
    roughness: 0.4,
    clearcoat: 0.25,
    clearcoatRoughness: 0.35,
    sheen: 0.55,
    sheenRoughness: 0.45,
    envMapIntensity: 0.85,
  },
  self_healing_bionic_ceramic: {
    metalness: 0.02,
    roughness: 0.45,
    clearcoat: 0.35,
    clearcoatRoughness: 0.3,
    sheen: 0.05,
    sheenRoughness: 0.6,
    envMapIntensity: 0.85,
  },
  mycelium_bio_concrete_living: {
    metalness: 0.0,
    roughness: 0.9,
    clearcoat: 0.0,
    clearcoatRoughness: 0.85,
    sheen: 0.3,
    sheenRoughness: 0.9,
    envMapIntensity: 0.5,
  },
  auxetic_metamaterial_alloy: {
    metalness: 0.88,
    roughness: 0.36,
    clearcoat: 0.12,
    clearcoatRoughness: 0.3,
    sheen: 0.0,
    sheenRoughness: 0.5,
    envMapIntensity: 1.1,
  },
};

const PROCESS_FALLBACKS = {
  DMLS: MATERIAL_PBR_PROFILES.ti64,
  SLA: MATERIAL_PBR_PROFILES.resin_tough,
  SLS: MATERIAL_PBR_PROFILES.pa12_sls,
  '3DCP': MATERIAL_PBR_PROFILES.concrete_3dp,
  'FDM-LFAM': MATERIAL_PBR_PROFILES.wood_composite,
  FDM: MATERIAL_PBR_PROFILES.pla,
};

const DEFAULT_PBR_PROFILE = {
  metalness: 0.12,
  roughness: 0.36,
  clearcoat: 0.15,
  clearcoatRoughness: 0.32,
  sheen: 0.0,
  sheenRoughness: 0.5,
  envMapIntensity: 0.95,
};

export function getMaterialPbrProfile(matId, process = '') {
  const key = String(matId || '').toLowerCase().trim();
  if (key && MATERIAL_PBR_PROFILES[key]) {
    return { ...MATERIAL_PBR_PROFILES[key] };
  }
  const proc = String(process || '').toUpperCase().trim();
  if (proc && PROCESS_FALLBACKS[proc]) {
    return { ...PROCESS_FALLBACKS[proc] };
  }
  return { ...DEFAULT_PBR_PROFILE };
}

function readStoredPreset() {
  try {
    const val = localStorage.getItem(PRESET_STORAGE_KEY);
    return val && RENDER_PRESETS[val] ? val : 'biolab';
  } catch (_e) {
    return 'biolab';
  }
}

function readStoredShadows() {
  try {
    const val = localStorage.getItem(SHADOWS_STORAGE_KEY);
    if (val === 'false' || val === '0') return false;
    return true;
  } catch (_e) {
    return true;
  }
}

function readStoredBackdrop() {
  try {
    const val = localStorage.getItem(BACKDROP_STORAGE_KEY);
    return val && RENDER_BACKDROPS[val] ? val : 'auto';
  } catch (_e) {
    return 'auto';
  }
}

function drawBokehSpot(ctx, x, y, r, colorRgba) {
  const g = ctx.createRadialGradient(x, y, 0, x, y, r);
  g.addColorStop(0.0, colorRgba);
  g.addColorStop(0.45, colorRgba.replace(/[\d.]+\)\s*$/, '0.35)'));
  g.addColorStop(1.0, 'rgba(0, 0, 0, 0)');
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
  ctx.fill();
}

function buildProceduralBackdropTexture(THREE, backdropId) {
  const W = 1024;
  const H = 512;
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;

  const paintVertical = (stops) => {
    const g = ctx.createLinearGradient(0, 0, 0, H);
    for (const [stop, col] of stops) g.addColorStop(stop, col);
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, W, H);
  };

  ctx.save();
  if ('filter' in ctx) ctx.filter = 'blur(3px)';

  if (backdropId === 'christmas_room') {
    paintVertical([
      [0.0, '#13241c'],
      [0.32, '#1c3529'],
      [0.54, '#241c18'],
      [0.72, '#342218'],
      [1.0, '#18100c'],
    ]);
    // Cozy warm tree glow on one side & fireplace glow on the other
    drawBokehSpot(ctx, W * 0.28, H * 0.44, 150, 'rgba(251, 191, 36, 0.48)');
    drawBokehSpot(ctx, W * 0.72, H * 0.48, 165, 'rgba(245, 158, 11, 0.36)');
    drawBokehSpot(ctx, W * 0.50, H * 0.25, 140, 'rgba(254, 243, 199, 0.22)');
    const lights = [
      [0.14, 0.38, 18, 'rgba(253, 224, 71, 0.85)'],
      [0.21, 0.46, 24, 'rgba(248, 113, 113, 0.75)'],
      [0.26, 0.33, 20, 'rgba(251, 191, 36, 0.88)'],
      [0.33, 0.49, 26, 'rgba(253, 224, 71, 0.82)'],
      [0.39, 0.41, 17, 'rgba(52, 211, 153, 0.65)'],
      [0.64, 0.44, 22, 'rgba(251, 191, 36, 0.78)'],
      [0.70, 0.36, 19, 'rgba(248, 113, 113, 0.72)'],
      [0.78, 0.46, 25, 'rgba(253, 224, 71, 0.85)'],
      [0.86, 0.39, 18, 'rgba(251, 191, 36, 0.76)'],
      [0.92, 0.48, 21, 'rgba(248, 113, 113, 0.68)'],
    ];
    for (const [fx, fy, r, col] of lights) {
      drawBokehSpot(ctx, W * fx, H * fy, r, col);
    }
  } else if (backdropId === 'garden_outdoor') {
    paintVertical([
      [0.0, '#4f86c6'],
      [0.34, '#8ec5e8'],
      [0.50, '#d8ecdc'],
      [0.56, '#4d7c4a'],
      [0.76, '#355c35'],
      [1.0, '#223823'],
    ]);
    drawBokehSpot(ctx, W * 0.25, H * 0.24, 170, 'rgba(255, 250, 224, 0.72)');
    // Soft tree & hedge silhouettes along the horizon
    for (let i = 0; i < 16; i += 1) {
      const cx = (i + 0.5) * (W / 16);
      const r = 46 + (i % 3) * 18;
      drawBokehSpot(ctx, cx, H * 0.49, r, i % 2 === 0 ? 'rgba(34, 84, 48, 0.72)' : 'rgba(56, 112, 62, 0.65)');
    }
  } else if (backdropId === 'modern_interior') {
    paintVertical([
      [0.0, '#d8dee4'],
      [0.26, '#c8cfd6'],
      [0.54, '#aeb6bf'],
      [0.64, '#7d6854'],
      [1.0, '#46382b'],
    ]);
    // Soft sunlit window panels and warm interior bounce
    ctx.fillStyle = 'rgba(255, 251, 240, 0.58)';
    ctx.fillRect(W * 0.18, H * 0.16, W * 0.14, H * 0.34);
    ctx.fillRect(W * 0.66, H * 0.19, W * 0.10, H * 0.30);
    drawBokehSpot(ctx, W * 0.25, H * 0.32, 175, 'rgba(255, 248, 232, 0.52)');
    drawBokehSpot(ctx, W * 0.71, H * 0.35, 140, 'rgba(254, 243, 199, 0.38)');
  } else if (backdropId === 'engineering_lab') {
    paintVertical([
      [0.0, '#101c26'],
      [0.35, '#192936'],
      [0.52, '#223646'],
      [0.68, '#141f29'],
      [1.0, '#0a1016'],
    ]);
    drawBokehSpot(ctx, W * 0.24, H * 0.28, 165, 'rgba(186, 230, 253, 0.45)');
    drawBokehSpot(ctx, W * 0.74, H * 0.32, 160, 'rgba(56, 189, 248, 0.35)');
    drawBokehSpot(ctx, W * 0.50, H * 0.12, 190, 'rgba(240, 249, 255, 0.32)');
  } else {
    // art_gallery
    paintVertical([
      [0.0, '#2a2b2f'],
      [0.32, '#3d3e44'],
      [0.55, '#52525a'],
      [0.70, '#36353a'],
      [1.0, '#1d1d21'],
    ]);
    drawBokehSpot(ctx, W * 0.50, H * 0.18, 190, 'rgba(255, 247, 237, 0.50)');
    drawBokehSpot(ctx, W * 0.22, H * 0.36, 145, 'rgba(254, 243, 199, 0.28)');
    drawBokehSpot(ctx, W * 0.78, H * 0.36, 145, 'rgba(226, 232, 240, 0.26)');
  }
  ctx.restore();

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.mapping = THREE.EquirectangularReflectionMapping;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.needsUpdate = true;
  return tex;
}

function buildEnvironmentFromEquirectTexture(THREE, renderer, eqTex) {
  const envScene = new THREE.Scene();
  const sphere = new THREE.Mesh(
    new THREE.SphereGeometry(20, 32, 16),
    new THREE.MeshBasicMaterial({ map: eqTex, side: THREE.BackSide })
  );
  sphere.rotation.x = Math.PI / 2;
  envScene.add(sphere);

  const pmrem = new THREE.PMREMGenerator(renderer);
  pmrem.compileEquirectangularShader();
  const target = pmrem.fromScene(envScene, 0.04);
  sphere.geometry.dispose();
  sphere.material.dispose();
  pmrem.dispose();
  return target;
}

function createFloorGlowTexture(THREE, tintCss) {
  const size = 256;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const half = size / 2;
    const grad = ctx.createRadialGradient(half, half, 4, half, half, half);
    grad.addColorStop(0.0, tintCss);
    grad.addColorStop(0.45, tintCss.replace(/[\d.]+\)\s*$/, '0.04)'));
    grad.addColorStop(1.0, 'rgba(0, 0, 0, 0)');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, size, size);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

function buildProceduralStudioEnvironment(THREE, renderer, preset) {
  const envScene = new THREE.Scene();
  envScene.background = new THREE.Color(preset.ibl.ambient[0]).multiplyScalar(preset.ibl.ambient[1]);

  const addPanel = (pos, size, colorHex, intensity) => {
    const geom = new THREE.PlaneGeometry(size[0], size[1]);
    const color = new THREE.Color(colorHex).multiplyScalar(intensity);
    const mat = new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide });
    const mesh = new THREE.Mesh(geom, mat);
    mesh.position.set(pos[0], pos[1], pos[2]);
    mesh.lookAt(0, 0, 0);
    envScene.add(mesh);
  };

  // Z-up studio softbox enclosure around origin
  addPanel([0, 0, 12], [18, 18], preset.ibl.ceiling[0], preset.ibl.ceiling[1]);
  addPanel([11, -10, 8], [13, 10], preset.ibl.keyPanel[0], preset.ibl.keyPanel[1]);
  addPanel([-11, 10, 6], [12, 9], preset.ibl.rimPanel[0], preset.ibl.rimPanel[1]);
  addPanel([4, 12, -5], [14, 8], preset.ibl.fillPanel[0], preset.ibl.fillPanel[1]);
  addPanel([0, 0, -11], [24, 24], preset.ibl.floor[0], preset.ibl.floor[1]);

  const pmrem = new THREE.PMREMGenerator(renderer);
  pmrem.compileEquirectangularShader();
  const renderTarget = pmrem.fromScene(envScene, 0.04);

  envScene.traverse((obj) => {
    if (obj.geometry) obj.geometry.dispose();
    if (obj.material) obj.material.dispose();
  });
  pmrem.dispose();

  return renderTarget;
}

export function createRenderStudio({ THREE, renderer, scene, camera, controls, onBackdropChange = null }) {
  let activePresetId = readStoredPreset();
  let activeBackdropMode = readStoredBackdrop();
  let resolvedBackdropId = 'studio_dark';
  let shadowsEnabled = readStoredShadows();
  let activeTheme = 'dark';
  let envRenderTarget = null;
  let backdropTex = null;
  let customBackdropDataUrl = '';
  let customBackdropImg = null;
  let lastContextInfo = {};
  let camAnim = null;

  const lastBounds = {
    center: new THREE.Vector3(0, 0, 0),
    maxDim: 240,
    floorZ: -35,
  };

  // Z-up 360° sky-dome for procedural scenic backdrops
  const backdropDomeMat = new THREE.MeshBasicMaterial({
    color: 0xffffff,
    side: THREE.BackSide,
    depthWrite: false,
    depthTest: false,
    fog: false,
    toneMapped: false,
  });
  const backdropDome = new THREE.Mesh(new THREE.SphereGeometry(3200, 48, 24), backdropDomeMat);
  backdropDome.rotation.x = Math.PI / 2;
  backdropDome.renderOrder = -1000;
  backdropDome.raycast = () => {};
  backdropDome.castShadow = false;
  backdropDome.receiveShadow = false;
  backdropDome.visible = false;
  scene.add(backdropDome);

  // Enable soft shadows cleanly on the shared WebGLRenderer
  renderer.shadowMap.enabled = shadowsEnabled;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.shadowMap.autoUpdate = true;

  // Studio 3-point + hemisphere light rig (Z-up)
  const hemiLight = new THREE.HemisphereLight(0xeef6ff, 0x0b1f1c, 0.62);
  scene.add(hemiLight);

  const keyLight = new THREE.DirectionalLight(0xfffaf2, 1.65);
  keyLight.position.set(240, -250, 310);
  keyLight.castShadow = shadowsEnabled;
  keyLight.shadow.mapSize.set(2048, 2048);
  keyLight.shadow.bias = -0.0004;
  keyLight.shadow.normalBias = 0.6;
  keyLight.shadow.radius = 3;
  scene.add(keyLight);
  scene.add(keyLight.target);

  const rimLight = new THREE.DirectionalLight(0x38bdf8, 0.95);
  rimLight.position.set(-240, 220, 180);
  scene.add(rimLight);

  const fillLight = new THREE.DirectionalLight(0x10b981, 0.48);
  fillLight.position.set(80, 190, -190);
  scene.add(fillLight);

  // Z-up XY shadow-catcher plane (PlaneGeometry lies in XY by default, normal +Z)
  const shadowMat = new THREE.ShadowMaterial({
    color: 0x000000,
    opacity: 0.36,
    transparent: true,
    depthWrite: false,
  });
  const groundShadowMesh = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), shadowMat);
  groundShadowMesh.receiveShadow = true;
  groundShadowMesh.castShadow = false;
  groundShadowMesh.renderOrder = -1;
  groundShadowMesh.visible = shadowsEnabled;
  scene.add(groundShadowMesh);

  // Subtle radial floor studio halo beneath the shadow catcher
  const floorDiscMat = new THREE.MeshBasicMaterial({
    map: createFloorGlowTexture(THREE, RENDER_PRESETS[activePresetId].floorTintDark),
    transparent: true,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
  const floorDiscMesh = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), floorDiscMat);
  floorDiscMesh.renderOrder = -2;
  scene.add(floorDiscMesh);

  function cancelCameraAnimation() {
    camAnim = null;
  }

  if (controls && typeof controls.addEventListener === 'function') {
    controls.addEventListener('start', cancelCameraAnimation);
  }

  function updateFloorDiscTexture() {
    const preset = RENDER_PRESETS[activePresetId] || RENDER_PRESETS.biolab;
    const tint = activeTheme === 'light' ? preset.floorTintLight : preset.floorTintDark;
    const oldMap = floorDiscMat.map;
    floorDiscMat.map = createFloorGlowTexture(THREE, tint);
    floorDiscMat.needsUpdate = true;
    if (oldMap) oldMap.dispose();
  }

  function syncBounds(box, floorZ) {
    const center = new THREE.Vector3(0, 0, 0);
    const size = new THREE.Vector3(160, 120, 80);
    if (box && typeof box.isEmpty === 'function' && !box.isEmpty()) {
      box.getCenter(center);
      box.getSize(size);
    }
    const maxDim = Math.max(size.x, size.y, size.z, 25);
    const resolvedFloorZ = Number.isFinite(floorZ) ? floorZ : (box ? box.min.z - 2.0 : lastBounds.floorZ);

    lastBounds.center.copy(center);
    lastBounds.maxDim = maxDim;
    lastBounds.floorZ = resolvedFloorZ;

    const dist = Math.max(240, maxDim * 2.2);
    keyLight.position.set(
      center.x + dist * 0.62,
      center.y - dist * 0.68,
      center.z + dist * 0.85
    );
    keyLight.target.position.copy(center);
    keyLight.target.updateMatrixWorld();

    const half = Math.max(40, maxDim * 0.95);
    keyLight.shadow.camera.left = -half;
    keyLight.shadow.camera.right = half;
    keyLight.shadow.camera.top = half;
    keyLight.shadow.camera.bottom = -half;
    keyLight.shadow.camera.near = Math.max(1, dist - maxDim * 1.8);
    keyLight.shadow.camera.far = dist + maxDim * 2.8;
    keyLight.shadow.camera.updateProjectionMatrix();
    keyLight.shadow.normalBias = Math.max(0.05, maxDim * 0.0025);

    rimLight.position.set(
      center.x - dist * 0.68,
      center.y + dist * 0.62,
      center.z + dist * 0.52
    );
    fillLight.position.set(
      center.x + dist * 0.35,
      center.y + dist * 0.72,
      center.z - dist * 0.58
    );

    const floorSpan = Math.max(400, maxDim * 3.5);
    groundShadowMesh.scale.set(floorSpan, floorSpan, 1);
    groundShadowMesh.position.set(center.x, center.y, resolvedFloorZ);

    floorDiscMesh.scale.set(floorSpan, floorSpan, 1);
    floorDiscMesh.position.set(center.x, center.y, resolvedFloorZ - 0.15);
  }

  function applyPreset(presetId) {
    const id = RENDER_PRESETS[presetId] ? presetId : 'biolab';
    activePresetId = id;
    try { localStorage.setItem(PRESET_STORAGE_KEY, id); } catch (_e) {}

    const preset = RENDER_PRESETS[id];
    renderer.toneMappingExposure = preset.exposure;

    hemiLight.color.setHex(preset.hemi.sky);
    hemiLight.groundColor.setHex(activeTheme === 'light' ? preset.hemi.groundLight : preset.hemi.groundDark);
    hemiLight.intensity = preset.hemi.intensity;

    keyLight.color.setHex(preset.key.color);
    keyLight.intensity = preset.key.intensity;

    rimLight.color.setHex(preset.rim.color);
    rimLight.intensity = preset.rim.intensity;

    fillLight.color.setHex(preset.fill.color);
    fillLight.intensity = preset.fill.intensity;

    shadowMat.opacity = activeTheme === 'light' ? preset.shadowOpacityLight : preset.shadowOpacityDark;
    updateFloorDiscTexture();

    const nextEnvTarget = (backdropDome.visible && backdropTex)
      ? buildEnvironmentFromEquirectTexture(THREE, renderer, backdropTex)
      : buildProceduralStudioEnvironment(THREE, renderer, preset);
    scene.environment = nextEnvTarget.texture;
    if (envRenderTarget) envRenderTarget.dispose();
    envRenderTarget = nextEnvTarget;

    return id;
  }

  function refreshBackdrop() {
    const mode = activeBackdropMode;
    let targetId = mode;
    if (mode === 'auto') {
      targetId = 'engineering_lab';                                  // the calm navy blue for every project; rooms and gardens are there to be chosen
    }
    if (targetId === 'custom_image' && !customBackdropImg) {
      targetId = activeTheme === 'light' ? 'studio_light' : 'studio_dark';
    }
    resolvedBackdropId = targetId;

    if (backdropTex) {
      backdropTex.dispose();
      backdropTex = null;
    }

    if (targetId === 'custom_image' && customBackdropImg) {
      backdropDomeMat.map = null;
      backdropDome.visible = false;
      const preset = RENDER_PRESETS[activePresetId] || RENDER_PRESETS.biolab;
      const nextEnvTarget = buildProceduralStudioEnvironment(THREE, renderer, preset);
      scene.environment = nextEnvTarget.texture;
      if (envRenderTarget) envRenderTarget.dispose();
      envRenderTarget = nextEnvTarget;
    } else if (
      targetId === 'christmas_room' ||
      targetId === 'garden_outdoor' ||
      targetId === 'modern_interior' ||
      targetId === 'engineering_lab' ||
      targetId === 'art_gallery'
    ) {
      backdropTex = buildProceduralBackdropTexture(THREE, targetId);
      backdropDomeMat.map = backdropTex;
      backdropDomeMat.needsUpdate = true;
      backdropDome.visible = true;
      backdropDome.position.copy(camera.position);

      const nextEnvTarget = buildEnvironmentFromEquirectTexture(THREE, renderer, backdropTex);
      scene.environment = nextEnvTarget.texture;
      if (envRenderTarget) envRenderTarget.dispose();
      envRenderTarget = nextEnvTarget;
    } else {
      backdropDomeMat.map = null;
      backdropDome.visible = false;
      const preset = RENDER_PRESETS[activePresetId] || RENDER_PRESETS.biolab;
      const nextEnvTarget = buildProceduralStudioEnvironment(THREE, renderer, preset);
      scene.environment = nextEnvTarget.texture;
      if (envRenderTarget) envRenderTarget.dispose();
      envRenderTarget = nextEnvTarget;
    }

    if (typeof onBackdropChange === 'function') {
      onBackdropChange({
        mode: activeBackdropMode,
        resolved: resolvedBackdropId,
        customUrl: targetId === 'custom_image' ? customBackdropDataUrl : '',
      });
    }
    return resolvedBackdropId;
  }

  function setBackdrop(backdropId, contextInfo = null) {
    if (contextInfo && typeof contextInfo === 'object') {
      lastContextInfo = { ...contextInfo };
    }
    const mode = RENDER_BACKDROPS[backdropId] ? backdropId : 'auto';
    activeBackdropMode = mode;
    if (mode !== 'custom_image') {
      try { localStorage.setItem(BACKDROP_STORAGE_KEY, mode); } catch (_e) {}
    }
    return refreshBackdrop();
  }

  function syncContext(contextInfo = {}) {
    lastContextInfo = { ...contextInfo };
    if (activeBackdropMode === 'auto') {
      return refreshBackdrop();
    }
    return resolvedBackdropId;
  }

  function setCustomBackdropUrl(dataUrl) {
    return new Promise((resolve, reject) => {
      if (!dataUrl) {
        reject(new Error('Empty backdrop URL'));
        return;
      }
      const img = new Image();
      img.onload = () => {
        customBackdropImg = img;
        customBackdropDataUrl = String(dataUrl);
        activeBackdropMode = 'custom_image';
        const resolved = refreshBackdrop();
        resolve(resolved);
      };
      img.onerror = () => reject(new Error('Failed to load backdrop image'));
      img.src = String(dataUrl);
    });
  }

  function setShadowsEnabled(enabled) {
    shadowsEnabled = Boolean(enabled);
    try { localStorage.setItem(SHADOWS_STORAGE_KEY, shadowsEnabled ? 'true' : 'false'); } catch (_e) {}
    renderer.shadowMap.enabled = shadowsEnabled;
    keyLight.castShadow = shadowsEnabled;
    groundShadowMesh.visible = shadowsEnabled;
    renderer.shadowMap.needsUpdate = true;
    return shadowsEnabled;
  }

  function applyTheme(theme) {
    activeTheme = theme === 'light' ? 'light' : 'dark';
    const preset = RENDER_PRESETS[activePresetId] || RENDER_PRESETS.biolab;
    hemiLight.groundColor.setHex(activeTheme === 'light' ? preset.hemi.groundLight : preset.hemi.groundDark);
    shadowMat.opacity = activeTheme === 'light' ? preset.shadowOpacityLight : preset.shadowOpacityDark;
    updateFloorDiscTexture();
    if (activeBackdropMode === 'auto') {
      refreshBackdrop();
    }
  }

  function buildMaterial({
    viewMode = 'stress',
    useStress = false,
    colorHex = 0xe7dfd3,
    materialId = '',
    materialProcess = '',
    clipPlane = null,
  } = {}) {
    const preset = RENDER_PRESETS[activePresetId] || RENDER_PRESETS.biolab;
    const clippingPlanes = clipPlane ? [clipPlane] : [];

    if (useStress) {
      return new THREE.MeshStandardMaterial({
        vertexColors: true,
        roughness: 0.46,
        metalness: 0.04,
        envMapIntensity: 0.45 * preset.envIntensity,
        side: THREE.DoubleSide,
        clippingPlanes,
      });
    }

    if (viewMode === 'xray') {
      return new THREE.MeshPhysicalMaterial({
        color: 0x38bdf8,
        emissive: 0x0c4a6e,
        emissiveIntensity: 0.32,
        roughness: 0.18,
        metalness: 0.05,
        clearcoat: 0.6,
        clearcoatRoughness: 0.18,
        envMapIntensity: 0.9 * preset.envIntensity,
        transparent: true,
        opacity: 0.26,
        depthWrite: false,
        side: THREE.DoubleSide,
        clippingPlanes,
      });
    }

    if (viewMode === 'bone') {
      return new THREE.MeshPhysicalMaterial({
        color: 0xebe3d5,
        roughness: 0.34,
        metalness: 0.02,
        clearcoat: 0.22,
        clearcoatRoughness: 0.35,
        sheen: 0.30,
        sheenRoughness: 0.55,
        sheenColor: new THREE.Color(0xfff5e6),
        envMapIntensity: 0.85 * preset.envIntensity,
        side: THREE.DoubleSide,
        clippingPlanes,
      });
    }

    if (viewMode === 'wireframe') {
      return new THREE.MeshStandardMaterial({
        color: 0x10b981,
        roughness: 0.35,
        metalness: 0.15,
        wireframe: true,
        side: THREE.DoubleSide,
        clippingPlanes,
      });
    }

    const pbr = getMaterialPbrProfile(materialId, materialProcess);
    return new THREE.MeshPhysicalMaterial({
      color: colorHex,
      metalness: pbr.metalness,
      roughness: pbr.roughness,
      clearcoat: pbr.clearcoat,
      clearcoatRoughness: pbr.clearcoatRoughness,
      sheen: pbr.sheen,
      sheenRoughness: pbr.sheenRoughness,
      sheenColor: new THREE.Color(colorHex).lerp(new THREE.Color(0xffffff), 0.35),
      envMapIntensity: pbr.envMapIntensity * preset.envIntensity,
      side: THREE.DoubleSide,
      clippingPlanes,
    });
  }

  function animateCameraTo(targetPos, targetLookAt, durationMs = 360) {
    if (!targetPos || !targetLookAt) return;
    if (!Number.isFinite(durationMs) || durationMs <= 0) {
      cancelCameraAnimation();
      camera.position.copy(targetPos);
      controls.target.copy(targetLookAt);
      controls.update();
      return;
    }
    camAnim = {
      startMs: performance.now(),
      durationMs,
      fromPos: camera.position.clone(),
      toPos: targetPos.clone(),
      fromTarget: controls.target.clone(),
      toTarget: targetLookAt.clone(),
    };
  }

  function tick(nowMs = performance.now()) {
    if (backdropDome.visible) {
      backdropDome.position.copy(camera.position);
    }
    if (!camAnim) return;
    const elapsed = Math.max(0, nowMs - camAnim.startMs);
    const t = Math.min(1, elapsed / camAnim.durationMs);
    const eased = 1 - Math.pow(1 - t, 3);
    camera.position.lerpVectors(camAnim.fromPos, camAnim.toPos, eased);
    controls.target.lerpVectors(camAnim.fromTarget, camAnim.toTarget, eased);
    if (t >= 1) {
      camAnim = null;
    }
  }

  function drawBackdropTo2D(ctx, width, height, { theme = activeTheme } = {}) {
    if (!ctx || width <= 0 || height <= 0) return;

    if (resolvedBackdropId === 'custom_image' && customBackdropImg && customBackdropImg.width > 0) {
      const iw = customBackdropImg.width;
      const ih = customBackdropImg.height;
      const scale = Math.max(width / iw, height / ih);
      const dw = iw * scale;
      const dh = ih * scale;
      ctx.drawImage(customBackdropImg, (width - dw) * 0.5, (height - dh) * 0.5, dw, dh);
      return;
    }

    const isLight = resolvedBackdropId === 'studio_light' || (resolvedBackdropId !== 'studio_dark' && theme === 'light');
    const cx = width * 0.5;
    const cy = height * 0.42;
    const rad = Math.max(width, height) * 0.72;
    const bgGrad = ctx.createRadialGradient(cx, cy, 0, cx, cy, rad);
    if (isLight) {
      bgGrad.addColorStop(0.0, '#e8efea');
      bgGrad.addColorStop(0.64, '#d4e0d8');
      bgGrad.addColorStop(1.0, '#c2d1c8');
    } else {
      bgGrad.addColorStop(0.0, '#13282a');
      bgGrad.addColorStop(0.62, '#091216');
      bgGrad.addColorStop(1.0, '#060a0d');
    }
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, width, height);

    if (!backdropDome.visible) {
      const halo = ctx.createRadialGradient(cx, height * 0.45, 0, cx, height * 0.45, rad * 0.58);
      halo.addColorStop(0.0, isLight ? 'rgba(5, 150, 105, 0.12)' : 'rgba(16, 185, 129, 0.14)');
      halo.addColorStop(1.0, 'rgba(0, 0, 0, 0)');
      ctx.fillStyle = halo;
      ctx.fillRect(0, 0, width, height);
    }
  }

  /** The view as a canvas, with the backdrop; `draw` replaces the plain render (e.g. the split curtain). */
  function composeStudioCanvas({ theme = activeTheme, draw = null } = {}) {
    if (backdropDome.visible) {
      backdropDome.position.copy(camera.position);
    }
    if (draw) draw();
    else renderer.render(scene, camera);
    const src = renderer.domElement;
    if (!src || src.width === 0 || src.height === 0) return null;

    const out = document.createElement('canvas');
    out.width = src.width;
    out.height = src.height;
    const ctx = out.getContext('2d');
    if (!ctx) return null;

    drawBackdropTo2D(ctx, out.width, out.height, { theme });
    ctx.drawImage(src, 0, 0);
    return out;
  }

  function captureStudioPng({ filename = 'biotop_render.png', theme = activeTheme } = {}) {
    const out = composeStudioCanvas({ theme });
    if (!out) return false;
    const dataUrl = out.toDataURL('image/png');
    const a = document.createElement('a');
    a.href = dataUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    return true;
  }

  function getState() {
    return {
      preset: activePresetId,
      backdropMode: activeBackdropMode,
      resolvedBackdrop: resolvedBackdropId,
      shadowsEnabled,
      theme: activeTheme,
    };
  }

  function dispose() {
    cancelCameraAnimation();
    if (controls && typeof controls.removeEventListener === 'function') {
      controls.removeEventListener('start', cancelCameraAnimation);
    }
    if (envRenderTarget) {
      envRenderTarget.dispose();
      envRenderTarget = null;
    }
    if (backdropTex) {
      backdropTex.dispose();
      backdropTex = null;
    }
    backdropDome.geometry.dispose();
    backdropDomeMat.dispose();
    groundShadowMesh.geometry.dispose();
    shadowMat.dispose();
    floorDiscMesh.geometry.dispose();
    if (floorDiscMat.map) floorDiscMat.map.dispose();
    floorDiscMat.dispose();
  }

  // Initialize preset, backdrop, and bounds on creation
  applyPreset(activePresetId);
  refreshBackdrop();
  syncBounds(null, -35);

  return {
    applyPreset,
    setBackdrop,
    syncContext,
    setCustomBackdropUrl,
    drawBackdropTo2D,
    setShadowsEnabled,
    applyTheme,
    syncBounds,
    buildMaterial,
    animateCameraTo,
    cancelCameraAnimation,
    tick,
    captureStudioPng,
    composeStudioCanvas,
    getState,
    dispose,
  };
}

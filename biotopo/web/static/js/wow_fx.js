/**
 * BioTop Studio — WOW Visual Effects & Project Soul Controller (Wave 1)
 *
 * Implements configurable "Smart Auto-Default + User Override" visual upgrades:
 * 1. Dual-World Visual Identity (`conceptual` Cosmos BioLab vs `print_3d` Calibrated Lab)
 * 2. True Bioluminescent Fresnel X-Ray GLSL Shader (additive optical density + clipPlane)
 * 3. Laser CT Scan Stencil Buffer Cross-Section Cap + Glowing Scan Frame
 * 4. Holographic Scale Reference Silhouette (Auto: Human 1.75m / Hand / M6 Bolt / mm Ruler)
 * 5. Live 3D Before/After Split Curtain (WebGL Scissor Dual-Pass: CAD Block / PBR / Stress / X-Ray)
 * 6. Visual Nature Pattern SVG Atlas + Creator / Engineer Lab UI Density Toggle
 */

const STORAGE_KEY = 'biotop_wow_fx_v1';

export const WOW_FX_DEFAULTS = Object.freeze({
  worldThemeMode: 'auto',       // 'auto' | 'cosmos_biolab' | 'lab_print3d' | 'studio_clean' | 'scenic'
  showGridMode: 'auto',         // 'auto' | 'on' | 'off'
  xrayOpacity: 0.58,            // 0.15 .. 0.95
  xrayAutoWolff: true,          // auto-overlay Wolff streamlines inside X-Ray
  ctStencilCap: true,           // filled stencil cross-section cap on clipPlane
  ctEdgeStyle: 'bio_laser',     // 'bio_laser' | 'core_contrast' | 'cad_clean'
  ctScanSpeed: 1.0,             // 0.4 .. 2.5
  scaleRefMode: 'auto',         // 'auto' | 'off' | 'human' | 'hand' | 'bolt_m6' | 'ruler'
  compareEnabled: false,        // live 3D split curtain
  compareLeftMode: 'active_mat', // 'active_mat' | 'bone' | 'stress' | 'xray'
  compareRightMode: 'stress',   // 'active_mat' | 'xray' | 'stress' | 'bone' | 'wireframe'
  compareSplit: 0.50,           // 0.08 .. 0.92
  bioGlowIntensity: 0.70,       // 0.0 .. 1.0 (0 = crisp CAD mode)
  uiDensityMode: 'creator',     // 'creator' | 'engineer'
});

export const NATURE_ATLAS_PATTERNS = Object.freeze([
  {
    id: 'trabecular_bone',
    label_pl: 'Kość Wolffa',
    label_en: 'Wolff Bone',
    hint_pl: 'Kora + anizotropowe beleczki wzdłuż naprężeń',
    hint_en: 'Cortex + anisotropic trabeculae along stress lines',
    svg: '<svg viewBox="0 0 36 36" fill="none"><circle cx="18" cy="18" r="14" stroke="currentColor" stroke-width="2" opacity="0.85"/><path d="M9 12C14 14 22 14 27 12M8 18C14 19 22 19 28 18M9 24C14 22 22 22 27 24M14 6C15 14 15 22 14 30M22 6C21 14 21 22 22 30" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" opacity="0.7"/></svg>',
  },
  {
    id: 'gyroid',
    label_pl: 'Gyroid TPMS',
    label_en: 'Gyroid TPMS',
    hint_pl: 'Powierzchnia minimalna o zerowej krzywiźnie średniej',
    hint_en: 'Minimal surface with zero mean curvature',
    svg: '<svg viewBox="0 0 36 36" fill="none"><path d="M5 13C10 5 16 5 18 13C20 21 26 21 31 13M5 23C10 15 16 15 18 23C20 31 26 31 31 23" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="11" cy="18" r="2.2" fill="currentColor" opacity="0.6"/><circle cx="25" cy="18" r="2.2" fill="currentColor" opacity="0.6"/></svg>',
  },
  {
    id: 'voronoi_truss',
    label_pl: 'Voronoi 3D',
    label_en: 'Voronoi 3D',
    hint_pl: 'Otwarta komórkowa sieć przestrzenna',
    hint_en: 'Open cellular spatial truss network',
    svg: '<svg viewBox="0 0 36 36" fill="none"><path d="M18 4L29 11L26 26L11 29L6 15Z" stroke="currentColor" stroke-width="1.7"/><path d="M18 4L17 17L29 11M17 17L26 26M17 17L11 29M17 17L6 15" stroke="currentColor" stroke-width="1.5" opacity="0.8"/><circle cx="17" cy="17" r="2.3" fill="currentColor"/></svg>',
  },
  {
    id: 'plant_venation',
    label_pl: 'Liść Wiktorii',
    label_en: 'Victoria Leaf',
    hint_pl: 'Rozgałęzione żebra promieniowe jak u nenufaru',
    hint_en: 'Radial branching ribs inspired by water lily',
    svg: '<svg viewBox="0 0 36 36" fill="none"><path d="M18 32V6M18 24L8 16M18 24L28 16M18 16L10 9M18 16L26 9M13 20L9 23M23 20L27 23" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  },
  {
    id: 'bamboo_nodes',
    label_pl: 'Bambus',
    label_en: 'Bamboo',
    hint_pl: 'Przegrody anty-wyboczeniowe wzdłuż osi',
    hint_en: 'Anti-buckling nodal diaphragms along axis',
    svg: '<svg viewBox="0 0 36 36" fill="none"><rect x="11" y="4" width="14" height="28" rx="4" stroke="currentColor" stroke-width="1.8"/><path d="M9 13H27M9 23H27" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><path d="M15 4V32M21 4V32" stroke="currentColor" stroke-width="1" opacity="0.45"/></svg>',
  },
  {
    id: 'euplectella_glass',
    label_pl: 'Euplectella',
    label_en: 'Euplectella',
    hint_pl: 'Kratownica głębinowej gąbki szklanej',
    hint_en: 'Deep-sea glass sponge hierarchical lattice',
    svg: '<svg viewBox="0 0 36 36" fill="none"><path d="M8 6V30M18 6V30M28 6V30M6 10H30M6 18H30M6 26H30" stroke="currentColor" stroke-width="1.4" opacity="0.7"/><path d="M8 10L28 26M28 10L8 26" stroke="currentColor" stroke-width="1.7"/></svg>',
  },
  {
    id: 'nautilus_spiral',
    label_pl: 'Nautilus φ',
    label_en: 'Nautilus φ',
    hint_pl: 'Spirala logarytmiczna i komory ciśnieniowe',
    hint_en: 'Logarithmic spiral with pressure chambers',
    svg: '<svg viewBox="0 0 36 36" fill="none"><path d="M18 18C18 15 21 14 23 16C26 19 24 25 19 26C12 27 8 20 10 13C12 6 21 4 28 9C31 12 32 16 31 20" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>',
  },
  {
    id: 'honeycomb_diatom',
    label_pl: 'Okrzemka',
    label_en: 'Diatom',
    hint_pl: 'Heksagonalny plaster miodu o max sztywności',
    hint_en: 'Hexagonal honeycomb for peak stiffness-to-weight',
    svg: '<svg viewBox="0 0 36 36" fill="none"><polygon points="18,6 25,10 25,18 18,22 11,18 11,10" stroke="currentColor" stroke-width="1.6"/><polygon points="11,18 18,22 18,30 11,34 4,30 4,22" stroke="currentColor" stroke-width="1.4" opacity="0.75"/><polygon points="25,18 32,22 32,30 25,34 18,30 18,22" stroke="currentColor" stroke-width="1.4" opacity="0.75"/></svg>',
  },
]);

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function loadSettings() {
  const out = { ...WOW_FX_DEFAULTS };
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object') {
        for (const k of Object.keys(WOW_FX_DEFAULTS)) {
          if (parsed[k] !== undefined) out[k] = parsed[k];
        }
      }
    }
  } catch (_e) {}
  // The bounding-box "CAD block" side was removed in v1.5.1: it showed only overall size, not a comparable part.
  if (out.compareLeftMode === 'bbox_cad') {
    out.compareLeftMode = WOW_FX_DEFAULTS.compareLeftMode;
    out.compareRightMode = WOW_FX_DEFAULTS.compareRightMode;
    out.compareEnabled = false;
  }
  out.xrayOpacity = clamp(Number(out.xrayOpacity) || WOW_FX_DEFAULTS.xrayOpacity, 0.15, 0.95);
  out.ctScanSpeed = clamp(Number(out.ctScanSpeed) || WOW_FX_DEFAULTS.ctScanSpeed, 0.4, 2.5);
  out.compareSplit = clamp(Number(out.compareSplit) || WOW_FX_DEFAULTS.compareSplit, 0.08, 0.92);
  out.bioGlowIntensity = clamp(Number(out.bioGlowIntensity ?? WOW_FX_DEFAULTS.bioGlowIntensity), 0.0, 1.0);
  return out;
}

function saveSettings(s) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(s));
  } catch (_e) {}
}

/**
 * True Bioluminescent Fresnel X-Ray ShaderMaterial with live clipPlane support.
 */
export function createBioluminescentXrayMaterial(THREE, {
  clipPlane = null,
  opacity = 0.58,
  glowIntensity = 0.70,
} = {}) {
  const cp = clipPlane
    ? new THREE.Vector4(clipPlane.normal.x, clipPlane.normal.y, clipPlane.normal.z, clipPlane.constant)
    : new THREE.Vector4(0, 0, -1, 1e6);

  const mat = new THREE.ShaderMaterial({
    uniforms: {
      uCoreColor: { value: new THREE.Color(0x0c4a6e) },
      uRimColor: { value: new THREE.Color(0x38bdf8) },
      uBioAccent: { value: new THREE.Color(0x10b981) },
      uOpacity: { value: clamp(opacity, 0.15, 0.95) },
      uGlow: { value: clamp(glowIntensity, 0.0, 1.0) },
      uTime: { value: 0.0 },
      uClipPlane: { value: cp },
    },
    vertexShader: `
      varying vec3 vNormalView;
      varying vec3 vViewPos;
      varying vec3 vWorldPos;
      void main() {
        vec4 worldPos = modelMatrix * vec4(position, 1.0);
        vWorldPos = worldPos.xyz;
        vec4 mvPos = viewMatrix * worldPos;
        vViewPos = -mvPos.xyz;
        vNormalView = normalize(normalMatrix * normal);
        gl_Position = projectionMatrix * mvPos;
      }
    `,
    fragmentShader: `
      uniform vec3 uCoreColor;
      uniform vec3 uRimColor;
      uniform vec3 uBioAccent;
      uniform float uOpacity;
      uniform float uGlow;
      uniform float uTime;
      uniform vec4 uClipPlane;
      varying vec3 vNormalView;
      varying vec3 vViewPos;
      varying vec3 vWorldPos;
      void main() {
        float clipDist = dot(vWorldPos, uClipPlane.xyz) + uClipPlane.w;
        if (clipDist < 0.0) discard;

        vec3 n = normalize(vNormalView);
        vec3 v = normalize(vViewPos);
        float ndotv = abs(dot(n, v));
        float fresnel = pow(1.0 - clamp(ndotv, 0.0, 1.0), 2.15);
        float pulse = 0.92 + 0.08 * sin(uTime * 1.8 + vWorldPos.z * 0.08);
        float rimBoost = mix(0.45, 1.35, uGlow);

        vec3 col = mix(uCoreColor, uRimColor, fresnel * 0.85);
        col = mix(col, uBioAccent, pow(fresnel, 3.0) * 0.55 * uGlow);
        col *= pulse * rimBoost;

        float cutHighlight = (1.0 - smoothstep(0.0, 2.2, clipDist)) * uGlow;
        col += uBioAccent * cutHighlight * 0.9;

        float alpha = clamp((0.08 + fresnel * 0.72) * uOpacity + cutHighlight * 0.45, 0.03, 0.95);
        gl_FragColor = vec4(col, alpha);
      }
    `,
    transparent: true,
    depthWrite: false,
    side: THREE.DoubleSide,
    blending: THREE.AdditiveBlending,
  });
  mat.userData.isWowXray = true;
  return mat;
}

/**
 * Create a clean sprite label texture for holographic scale silhouettes.
 */
function createHudLabelSprite(THREE, text, colorHex = '#38bdf8') {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 64;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = 'rgba(8, 15, 22, 0.74)';
    ctx.strokeStyle = colorHex;
    ctx.lineWidth = 2.5;
    const r = 12;
    ctx.beginPath();
    ctx.moveTo(10 + r, 10);
    ctx.lineTo(246 - r, 10);
    ctx.quadraticCurveTo(246, 10, 246, 10 + r);
    ctx.lineTo(246, 54 - r);
    ctx.quadraticCurveTo(246, 54, 246 - r, 54);
    ctx.lineTo(10 + r, 54);
    ctx.quadraticCurveTo(10, 54, 10, 54 - r);
    ctx.lineTo(10, 10 + r);
    ctx.quadraticCurveTo(10, 10, 10 + r, 10);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = '#e2f8f5';
    ctx.font = '600 24px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 128, 33);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false });
  return new THREE.Sprite(mat);
}

function disposeGroup(group) {
  if (!group) return;
  while (group.children.length > 0) {
    const obj = group.children[0];
    group.remove(obj);
    obj.traverse((child) => {
      if (child.geometry && !child.userData?.sharedGeometry) {
        child.geometry.dispose();
      }
      if (child.material) {
        const mats = Array.isArray(child.material) ? child.material : [child.material];
        for (const m of mats) {
          if (m.map && m.map.isTexture) m.map.dispose();
          if (typeof m.dispose === 'function') m.dispose();
        }
      }
    });
  }
}

export function createWowFxController({
  THREE,
  renderer,
  scene,
  camera,
  controls,
  clipPlane,
  renderStudio,
  getMainMesh,
  getGridHelper,
  getDesignScope,
  getCurrentState,
  getViewMode,
  getActiveMaterialContext,
  setBedBoxVisible,
  setMaterialMode,
  toggleCtScan,
  toggleHalfCutaway,
  toggleWolffLines,
  isWolffVisible,
  onSettingsChanged,
} = {}) {
  const settings = loadSettings();
  let lastScope = 'conceptual';
  let lastBox = null;
  let lastModelScale = 1.0;

  const ctCapGroup = new THREE.Group();
  ctCapGroup.name = 'wowCtStencilCapGroup';
  ctCapGroup.visible = false;
  scene.add(ctCapGroup);

  const scaleRefGroup = new THREE.Group();
  scaleRefGroup.name = 'wowScaleReferenceGroup';
  scaleRefGroup.visible = false;
  scene.add(scaleRefGroup);


  let ctSourceMesh = null;
  let ctBackMesh = null;
  let ctFrontMesh = null;
  let ctCapPlaneMesh = null;
  let ctLaserRing = null;
  let ctCapMaterial = null;
  let ctCapActive = false;

  // One cached material per compare mode, so two different sides do not rebuild shaders every frame.
  const compareOverrideMats = new Map();
  let curtainBound = false;

  const _planeOrigin = new THREE.Vector3();
  const _planeNormal = new THREE.Vector3();
  const _zAxis = new THREE.Vector3(0, 0, 1);
  const _quat = new THREE.Quaternion();
  const _boxCenter = new THREE.Vector3();
  const _boxSize = new THREE.Vector3();

  // =========================================================================
  // 1. DUAL-WORLD VISUAL IDENTITY (AUTO + USER OVERRIDE)
  // =========================================================================
  function resolveWorldIdentity(scope = lastScope) {
    if (settings.worldThemeMode === 'cosmos_biolab') return 'cosmos_biolab';
    if (settings.worldThemeMode === 'lab_print3d') return 'lab_print3d';
    if (settings.worldThemeMode === 'studio_clean') return 'studio_clean';
    if (settings.worldThemeMode === 'scenic') return 'scenic';
    return scope === 'print_3d' ? 'lab_print3d' : 'cosmos_biolab';
  }

  function applyWorldIdentity(scope = null, { userTriggered = false } = {}) {
    if (scope) lastScope = scope === 'print_3d' ? 'print_3d' : 'conceptual';
    else if (typeof getDesignScope === 'function') lastScope = getDesignScope() === 'print_3d' ? 'print_3d' : 'conceptual';

    const resolved = resolveWorldIdentity(lastScope);
    const wrap = document.querySelector('.viewport-wrap');
    if (wrap) {
      wrap.classList.remove('world-cosmos-biolab', 'world-lab-print3d', 'world-studio-clean', 'world-scenic');
      wrap.classList.add(`world-${resolved.replace(/_/g, '-')}`);
      wrap.style.setProperty('--wow-glow', String(settings.bioGlowIntensity));
    }

    const badge = document.getElementById('wowWorldBadge');
    if (badge) {
      const isEn = window.currentLang === 'en';
      const isAuto = settings.worldThemeMode === 'auto';
      const labels = {
        cosmos_biolab: isEn ? '🌌 Conceptual • BioLab Void' : '🌌 Koncepcyjny • Próżnia BioLab',
        lab_print3d: isEn ? '🖨️ 3D Print • Calibrated Lab' : '🖨️ Druk 3D • Laboratorium',
        studio_clean: isEn ? '📸 Clean Studio' : '📸 Czyste Studio',
        scenic: isEn ? '🖼️ Scenic Backdrop' : '🖼️ Sceneria Kontekstowa',
      };
      badge.textContent = labels[resolved] + (isAuto ? '' : (isEn ? ' (Manual)' : ' (Ręczny)'));
      badge.dataset.world = resolved;
    }

    const grid = typeof getGridHelper === 'function' ? getGridHelper() : null;
    if (grid) {
      if (settings.showGridMode === 'on') grid.visible = true;
      else if (settings.showGridMode === 'off') grid.visible = false;
      else grid.visible = (resolved !== 'studio_clean');
    }

    if (renderStudio) {
      if (userTriggered && settings.worldThemeMode !== 'auto') {
        if (resolved === 'cosmos_biolab') {
          renderStudio.setBackdrop?.('studio_dark');
          renderStudio.applyPreset?.('biolab');
        } else if (resolved === 'lab_print3d') {
          renderStudio.setBackdrop?.('engineering_lab');
          renderStudio.applyPreset?.('studio');
        } else if (resolved === 'studio_clean') {
          renderStudio.setBackdrop?.(window.currentTheme === 'light' ? 'studio_light' : 'studio_dark');
          renderStudio.applyPreset?.('studio');
        } else if (resolved === 'scenic') {
          renderStudio.setBackdrop?.('auto');
        }
      } else if (userTriggered || settings.worldThemeMode !== 'scenic') {
        const rs = renderStudio.getState();
        if (resolved === 'cosmos_biolab' && rs.backdropMode === 'auto') {
          if (rs.preset !== 'biolab' && rs.preset !== 'dramatic') {
            renderStudio.applyPreset('biolab');
          }
        } else if (resolved === 'lab_print3d' && rs.backdropMode === 'auto') {
          if (rs.preset === 'dramatic') {
            renderStudio.applyPreset('studio');
          }
        }
      }
    }

    if (settings.worldThemeMode === 'auto' && typeof setBedBoxVisible === 'function' && userTriggered) {
      setBedBoxVisible(lastScope === 'print_3d');
    }

    return resolved;
  }

  // =========================================================================
  // 2. UI DENSITY MODE (CREATOR vs ENGINEER LAB)
  // =========================================================================
  function applyUiDensityMode(mode = settings.uiDensityMode) {
    const m = mode === 'engineer' ? 'engineer' : 'creator';
    settings.uiDensityMode = m;
    document.body.classList.toggle('ui-mode-creator', m === 'creator');
    document.body.classList.toggle('ui-mode-engineer', m === 'engineer');
    document.getElementById('btnUiCreator')?.classList.toggle('active', m === 'creator');
    document.getElementById('btnUiEngineer')?.classList.toggle('active', m === 'engineer');
    saveSettings(settings);
  }

  // =========================================================================
  // 3. CT SCAN STENCIL BUFFER CROSS-SECTION CAP + LASER FRAME
  // =========================================================================
  function buildCtCapShaderMaterial() {
    return new THREE.ShaderMaterial({
      uniforms: {
        uTime: { value: 0.0 },
        uGlow: { value: settings.bioGlowIntensity },
        uStyle: { value: settings.ctEdgeStyle === 'cad_clean' ? 2 : (settings.ctEdgeStyle === 'core_contrast' ? 1 : 0) },
      },
      vertexShader: `
        varying vec2 vUv;
        varying vec3 vWorldPos;
        void main() {
          vUv = uv;
          vec4 wp = modelMatrix * vec4(position, 1.0);
          vWorldPos = wp.xyz;
          gl_Position = projectionMatrix * viewMatrix * wp;
        }
      `,
      fragmentShader: `
        uniform float uTime;
        uniform float uGlow;
        uniform int uStyle;
        varying vec2 vUv;
        varying vec3 vWorldPos;
        void main() {
          float hatch = 0.5 + 0.5 * sin((vWorldPos.x + vWorldPos.y + vWorldPos.z) * 1.4);
          float scan = 0.88 + 0.12 * sin(vWorldPos.x * 0.25 + vWorldPos.y * 0.25 - uTime * 3.0);

          vec3 col;
          if (uStyle == 2) {
            col = mix(vec3(0.24, 0.30, 0.36), vec3(0.32, 0.40, 0.48), hatch * 0.35);
          } else if (uStyle == 1) {
            col = mix(vec3(0.06, 0.38, 0.46), vec3(0.95, 0.62, 0.08), hatch * 0.45) * scan;
          } else {
            vec3 base = vec3(0.04, 0.28, 0.30);
            vec3 laser = vec3(0.06, 0.78, 0.58);
            col = mix(base, laser, 0.32 + 0.28 * hatch * max(0.25, uGlow)) * scan;
          }
          gl_FragColor = vec4(col, 0.96);
        }
      `,
      side: THREE.DoubleSide,
      stencilWrite: true,
      stencilRef: 0,
      stencilFunc: THREE.NotEqualStencilFunc,
      stencilFail: THREE.ReplaceStencilOp,
      stencilZFail: THREE.ReplaceStencilOp,
      stencilZPass: THREE.ReplaceStencilOp,
    });
  }

  function rebuildCtStencilCap(mesh) {
    disposeGroup(ctCapGroup);
    ctSourceMesh = null;
    ctBackMesh = null;
    ctFrontMesh = null;
    ctCapPlaneMesh = null;
    ctLaserRing = null;
    ctCapMaterial = null;

    if (!mesh || !mesh.geometry || !clipPlane) {
      ctCapGroup.visible = false;
      return;
    }

    ctSourceMesh = mesh;
    const sharedGeo = mesh.geometry;

    const baseStencilOpts = {
      depthWrite: false,
      depthTest: false,
      colorWrite: false,
      stencilWrite: true,
      stencilFunc: THREE.AlwaysStencilFunc,
      clippingPlanes: [clipPlane],
    };

    const backMat = new THREE.MeshBasicMaterial({
      ...baseStencilOpts,
      side: THREE.BackSide,
      stencilFail: THREE.IncrementWrapStencilOp,
      stencilZFail: THREE.IncrementWrapStencilOp,
      stencilZPass: THREE.IncrementWrapStencilOp,
    });
    const frontMat = new THREE.MeshBasicMaterial({
      ...baseStencilOpts,
      side: THREE.FrontSide,
      stencilFail: THREE.DecrementWrapStencilOp,
      stencilZFail: THREE.DecrementWrapStencilOp,
      stencilZPass: THREE.DecrementWrapStencilOp,
    });

    ctBackMesh = new THREE.Mesh(sharedGeo, backMat);
    ctBackMesh.userData.sharedGeometry = true;
    ctBackMesh.renderOrder = 2;

    ctFrontMesh = new THREE.Mesh(sharedGeo, frontMat);
    ctFrontMesh.userData.sharedGeometry = true;
    ctFrontMesh.renderOrder = 2;

    ctCapMaterial = buildCtCapShaderMaterial();
    const planeGeo = new THREE.PlaneGeometry(1, 1);
    ctCapPlaneMesh = new THREE.Mesh(planeGeo, ctCapMaterial);
    ctCapPlaneMesh.renderOrder = 3;
    ctCapPlaneMesh.onAfterRender = (r) => {
      r.clearStencil();
    };

    const ringGeo = new THREE.EdgesGeometry(new THREE.PlaneGeometry(1, 1));
    const ringMat = new THREE.LineBasicMaterial({
      color: settings.ctEdgeStyle === 'core_contrast' ? 0xf59e0b : (settings.ctEdgeStyle === 'cad_clean' ? 0x94a3b8 : 0x10b981),
      transparent: true,
      opacity: clamp(0.25 + 0.55 * settings.bioGlowIntensity, 0.15, 0.85),
    });
    ctLaserRing = new THREE.LineSegments(ringGeo, ringMat);
    ctLaserRing.renderOrder = 4;

    ctCapGroup.add(ctBackMesh);
    ctCapGroup.add(ctFrontMesh);
    ctCapGroup.add(ctCapPlaneMesh);
    ctCapGroup.add(ctLaserRing);

    syncCtCapTransform();
  }

  function isClipCuttingBox(box) {
    if (!clipPlane || !box || box.isEmpty()) return false;
    let hasPos = false;
    let hasNeg = false;
    const xs = [box.min.x, box.max.x];
    const ys = [box.min.y, box.max.y];
    const zs = [box.min.z, box.max.z];
    for (let i = 0; i < 2; i++) {
      for (let j = 0; j < 2; j++) {
        for (let k = 0; k < 2; k++) {
          const d = clipPlane.normal.x * xs[i] + clipPlane.normal.y * ys[j] + clipPlane.normal.z * zs[k] + clipPlane.constant;
          if (d > 0.25) hasPos = true;
          if (d < -0.25) hasNeg = true;
        }
      }
    }
    return hasPos && hasNeg;
  }

  function syncCtCapTransform() {
    const mesh = typeof getMainMesh === 'function' ? getMainMesh() : null;
    const vm = typeof getViewMode === 'function' ? getViewMode() : 'stress';
    if (!settings.ctStencilCap || !mesh || !mesh.visible || vm === 'wireframe' || vm === 'xray') {
      ctCapGroup.visible = false;
      ctCapActive = false;
      return;
    }

    if (ctSourceMesh !== mesh) {
      rebuildCtStencilCap(mesh);
    }
    if (!ctCapPlaneMesh) return;

    const box = lastBox || new THREE.Box3().setFromObject(mesh);
    const cutting = isClipCuttingBox(box);
    ctCapActive = cutting;
    ctCapGroup.visible = cutting;
    if (!cutting) return;

    box.getCenter(_boxCenter);
    box.getSize(_boxSize);
    const span = Math.max(_boxSize.x, _boxSize.y, _boxSize.z, 20) * 1.18;

    _planeNormal.copy(clipPlane.normal).normalize();
    const distFromCenter = _planeNormal.dot(_boxCenter) + clipPlane.constant;
    _planeOrigin.copy(_boxCenter).addScaledVector(_planeNormal, -distFromCenter);

    _quat.setFromUnitVectors(_zAxis, _planeNormal);

    ctCapPlaneMesh.position.copy(_planeOrigin);
    ctCapPlaneMesh.quaternion.copy(_quat);
    ctCapPlaneMesh.scale.set(span, span, 1);

    if (ctLaserRing) {
      ctLaserRing.position.copy(_planeOrigin);
      ctLaserRing.quaternion.copy(_quat);
      ctLaserRing.scale.set(span, span, 1);
      ctLaserRing.visible = settings.bioGlowIntensity > 0.05 || settings.ctEdgeStyle === 'cad_clean';
    }
  }

  // =========================================================================
  // 4. HOLOGRAPHIC SCALE REFERENCE SILHOUETTE (HUMAN / HAND / M6 BOLT / RULER)
  // =========================================================================
  function resolveScaleRefType(box, modelScale = 1.0) {
    if (settings.scaleRefMode !== 'auto') return settings.scaleRefMode;
    if (!box || box.isEmpty()) return 'off';
    const sz = new THREE.Vector3();
    box.getSize(sz);
    const realMaxMm = Math.max(sz.x, sz.y, sz.z) * Math.max(1.0, Number(modelScale) || 1.0);
    if (modelScale > 1.05 || realMaxMm >= 850) return 'human';
    if (realMaxMm >= 95) return 'hand';
    return 'bolt_m6';
  }

  function buildHumanSilhouette(heightMm) {
    const g = new THREE.Group();
    const s = heightMm / 175.0;
    const shape = new THREE.Shape();
    shape.moveTo(-12 * s, 0);
    shape.lineTo(-9 * s, 82 * s);
    shape.lineTo(-22 * s, 86 * s);
    shape.lineTo(-26 * s, 132 * s);
    shape.lineTo(-14 * s, 146 * s);
    shape.lineTo(-7 * s, 148 * s);
    shape.lineTo(-8 * s, 166 * s);
    shape.absarc(0, 166 * s, 9 * s, Math.PI, 0, true);
    shape.lineTo(7 * s, 148 * s);
    shape.lineTo(14 * s, 146 * s);
    shape.lineTo(26 * s, 132 * s);
    shape.lineTo(22 * s, 86 * s);
    shape.lineTo(9 * s, 82 * s);
    shape.lineTo(12 * s, 0);
    shape.lineTo(3 * s, 0);
    shape.lineTo(2 * s, 72 * s);
    shape.lineTo(-2 * s, 72 * s);
    shape.lineTo(-3 * s, 0);
    shape.closePath();

    const geo = new THREE.ShapeGeometry(shape);
    geo.rotateX(Math.PI / 2);
    const fillMat = new THREE.MeshBasicMaterial({
      color: 0x7dd3fc,
      transparent: true,
      opacity: 0.62,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    const edgeGeo = new THREE.EdgesGeometry(geo);
    const edgeMat = new THREE.LineBasicMaterial({
      color: 0xe0f2fe,
      transparent: true,
      opacity: 0.95,
    });
    g.add(new THREE.Mesh(geo, fillMat));
    g.add(new THREE.LineSegments(edgeGeo, edgeMat));

    const label = createHudLabelSprite(THREE, '1.75 m', '#38bdf8');
    label.position.set(0, 0, heightMm + Math.max(8, heightMm * 0.08));
    label.scale.set(heightMm * 0.62, heightMm * 0.155, 1);
    g.add(label);
    return g;
  }

  function buildHandSilhouette(heightMm) {
    const g = new THREE.Group();
    const s = heightMm / 185.0;
    const shape = new THREE.Shape();
    shape.moveTo(-28 * s, 0);
    shape.lineTo(-34 * s, 70 * s);
    shape.lineTo(-56 * s, 108 * s);
    shape.lineTo(-42 * s, 118 * s);
    shape.lineTo(-26 * s, 96 * s);
    shape.lineTo(-26 * s, 168 * s);
    shape.lineTo(-14 * s, 170 * s);
    shape.lineTo(-10 * s, 108 * s);
    shape.lineTo(-6 * s, 185 * s);
    shape.lineTo(8 * s, 185 * s);
    shape.lineTo(10 * s, 108 * s);
    shape.lineTo(16 * s, 172 * s);
    shape.lineTo(28 * s, 168 * s);
    shape.lineTo(26 * s, 104 * s);
    shape.lineTo(36 * s, 142 * s);
    shape.lineTo(46 * s, 136 * s);
    shape.lineTo(36 * s, 68 * s);
    shape.lineTo(24 * s, 0);
    shape.closePath();

    const geo = new THREE.ShapeGeometry(shape);
    geo.rotateX(Math.PI / 2);
    const fillMat = new THREE.MeshBasicMaterial({
      color: 0x10b981,
      transparent: true,
      opacity: 0.14,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    const edgeGeo = new THREE.EdgesGeometry(geo);
    const edgeMat = new THREE.LineBasicMaterial({ color: 0x10b981, transparent: true, opacity: 0.78 });
    g.add(new THREE.Mesh(geo, fillMat));
    g.add(new THREE.LineSegments(edgeGeo, edgeMat));

    const label = createHudLabelSprite(THREE, '185 mm', '#10b981');
    label.position.set(0, 0, heightMm + Math.max(8, heightMm * 0.10));
    label.scale.set(heightMm * 0.42, heightMm * 0.105, 1);
    g.add(label);
    return g;
  }

  function buildBoltM6(modelScale = 1.0) {
    const g = new THREE.Group();
    const inv = 1.0 / Math.max(1.0, modelScale);
    const headGeo = new THREE.CylinderGeometry(5.5 * inv, 5.5 * inv, 4.0 * inv, 6);
    headGeo.rotateX(Math.PI / 2);
    headGeo.translate(0, 0, 2.0 * inv);
    const shaftGeo = new THREE.CylinderGeometry(3.0 * inv, 3.0 * inv, 26.0 * inv, 16);
    shaftGeo.rotateX(Math.PI / 2);
    shaftGeo.translate(0, 0, 17.0 * inv);
    const mat = new THREE.MeshBasicMaterial({
      color: 0xf59e0b,
      transparent: true,
      opacity: 0.25,
      depthWrite: false,
    });
    const edgeMat = new THREE.LineBasicMaterial({ color: 0xf59e0b, transparent: true, opacity: 0.85 });
    g.add(new THREE.Mesh(headGeo, mat));
    g.add(new THREE.LineSegments(new THREE.EdgesGeometry(headGeo), edgeMat));
    g.add(new THREE.Mesh(shaftGeo, mat));
    g.add(new THREE.LineSegments(new THREE.EdgesGeometry(shaftGeo), edgeMat));

    const label = createHudLabelSprite(THREE, 'M6 × 30 mm', '#f59e0b');
    label.position.set(0, 0, 36 * inv);
    label.scale.set(28 * inv, 7 * inv, 1);
    g.add(label);
    return g;
  }

  function buildRulerBar(spanMm, modelScale = 1.0) {
    const g = new THREE.Group();
    const realSpan = spanMm * Math.max(1.0, modelScale);
    const targetReal = realSpan >= 2000 ? 1000 : (realSpan >= 400 ? 200 : (realSpan >= 100 ? 100 : 50));
    const lenModel = targetReal / Math.max(1.0, modelScale);
    const tickH = Math.max(2.5, lenModel * 0.055);

    const pts = [
      new THREE.Vector3(0, 0, 0),
      new THREE.Vector3(lenModel, 0, 0),
    ];
    for (let i = 0; i <= 10; i++) {
      const x = (lenModel * i) / 10;
      const h = (i === 0 || i === 5 || i === 10) ? tickH * 1.6 : tickH;
      pts.push(new THREE.Vector3(x, 0, 0), new THREE.Vector3(x, 0, h));
    }
    const geo = new THREE.BufferGeometry().setFromPoints(pts);
    const mat = new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.85 });
    g.add(new THREE.LineSegments(geo, mat));

    const labelTxt = targetReal >= 1000 ? `${(targetReal / 1000).toFixed(1)} m` : `${targetReal} mm`;
    const label = createHudLabelSprite(THREE, labelTxt, '#38bdf8');
    label.position.set(lenModel * 0.5, 0, tickH * 3.4);
    label.scale.set(Math.max(22, lenModel * 0.42), Math.max(5.5, lenModel * 0.105), 1);
    g.add(label);
    return g;
  }

  function syncScaleReference(box = lastBox, modelScale = lastModelScale) {
    disposeGroup(scaleRefGroup);
    if (!box || box.isEmpty()) {
      scaleRefGroup.visible = false;
      return;
    }
    lastBox = box.clone();
    lastModelScale = Math.max(1.0, Number(modelScale) || 1.0);

    const refType = resolveScaleRefType(lastBox, lastModelScale);
    if (refType === 'off') {
      scaleRefGroup.visible = false;
      return;
    }

    lastBox.getSize(_boxSize);
    lastBox.getCenter(_boxCenter);
    const maxDim = Math.max(_boxSize.x, _boxSize.y, _boxSize.z, 20);
    const margin = Math.max(14, maxDim * 0.18);

    let obj = null;
    if (refType === 'human') {
      const humanHeightModel = 1750.0 / lastModelScale;
      obj = buildHumanSilhouette(humanHeightModel);
      // beside the body, not somewhere behind it: a long thing gets the person in front of its nearer end
      if (_boxSize.x > 3 * humanHeightModel) obj.position.set(lastBox.max.x - 0.16 * _boxSize.x, lastBox.min.y - 0.45 * humanHeightModel, lastBox.min.z);
      else obj.position.set(lastBox.max.x + 0.4 * humanHeightModel, _boxCenter.y, lastBox.min.z);
    } else if (refType === 'hand') {
      const handHeightModel = 185.0 / lastModelScale;
      obj = buildHandSilhouette(handHeightModel);
      obj.position.set(lastBox.max.x + margin, _boxCenter.y, lastBox.min.z);
    } else if (refType === 'bolt_m6') {
      obj = buildBoltM6(lastModelScale);
      obj.position.set(lastBox.max.x + margin * 0.65, _boxCenter.y, lastBox.min.z);
    } else if (refType === 'ruler') {
      obj = buildRulerBar(_boxSize.x, lastModelScale);
      obj.position.set(lastBox.min.x, lastBox.min.y - margin * 0.8, lastBox.min.z);
    }

    if (obj) {
      scaleRefGroup.add(obj);
      scaleRefGroup.visible = true;
    } else {
      scaleRefGroup.visible = false;
    }
  }

  // =========================================================================
  // 5. LIVE 3D BEFORE / AFTER COMPARE CURTAIN (SCISSOR DUAL-PASS)
  // =========================================================================
  function getCompareMaterialFor(mode) {
    const ctx = typeof getActiveMaterialContext === 'function' ? getActiveMaterialContext() : {};
    const key = `${ctx.colorHex || 0}|${ctx.materialId || ''}|${settings.xrayOpacity}|${settings.bioGlowIntensity}|${Boolean(ctx.hasVertexColors)}`;
    const cached = compareOverrideMats.get(mode);
    if (cached && cached.key === key) return cached.mat;
    if (cached) cached.mat.dispose();
    let compareOverrideMat = null;

    if (mode === 'xray') {
      compareOverrideMat = createBioluminescentXrayMaterial(THREE, {
        clipPlane,
        opacity: settings.xrayOpacity,
        glowIntensity: settings.bioGlowIntensity,
      });
    } else if (mode === 'wireframe') {
      compareOverrideMat = new THREE.MeshStandardMaterial({
        color: 0x10b981,
        wireframe: true,
        roughness: 0.35,
        metalness: 0.15,
        clippingPlanes: clipPlane ? [clipPlane] : [],
      });
    } else if (renderStudio) {
      compareOverrideMat = renderStudio.buildMaterial({
        viewMode: mode === 'stress' ? 'stress' : mode,
        useStress: mode === 'stress' && Boolean(ctx.hasVertexColors),
        colorHex: ctx.colorHex ?? 0xe7dfd3,
        materialId: ctx.materialId || '',
        materialProcess: ctx.materialProcess || '',
        clipPlane,
      });
    } else {
      compareOverrideMat = new THREE.MeshStandardMaterial({
        color: ctx.colorHex ?? 0xe7dfd3,
        roughness: 0.4,
        metalness: 0.1,
        clippingPlanes: clipPlane ? [clipPlane] : [],
      });
    }
    compareOverrideMats.set(mode, { key, mat: compareOverrideMat });
    return compareOverrideMat;
  }

  function updateCompareCurtainOverlay() {
    const overlay = document.getElementById('wowCompareCurtain');
    if (!overlay) return;
    overlay.style.display = settings.compareEnabled ? 'block' : 'none';
    const pct = (settings.compareSplit * 100).toFixed(2);
    const divider = document.getElementById('wowCompareDivider');
    if (divider) divider.style.left = `${pct}%`;

    const isEn = window.currentLang === 'en';
    const modeNames = {
      active_mat: isEn ? '🎨 PBR Material' : '🎨 Materiał PBR',
      bone: isEn ? '🦴 Cortical Bone' : '🦴 Kość Korowa',
      stress: isEn ? '🔥 FEM Stress' : '🔥 Naprężenia MES',
      xray: isEn ? '🦴 Bio X-Ray' : '🦴 RTG Bio',
      wireframe: isEn ? '🕸️ Wireframe' : '🕸️ Siatka',
    };
    const st = typeof getCurrentState === 'function' ? getCurrentState() : null;
    const redPct = st?.print_report?.mass_reduction_pct ?? st?.solver_meta?.mass_reduction_pct;
    const sfVal = st?.solver_meta?.safety_factor;
    const kpiSuffix = (Number.isFinite(Number(redPct)) && Number(redPct) > 0)
      ? ` • -${Math.round(Number(redPct))}% ${isEn ? 'mass' : 'masy'}`
      : (Number.isFinite(Number(sfVal)) ? ` • SF ${Number(sfVal).toFixed(2)}` : '');

    const leftTag = document.getElementById('wowCompareTagLeft');
    const rightTag = document.getElementById('wowCompareTagRight');
    if (leftTag) leftTag.textContent = modeNames[settings.compareLeftMode] || settings.compareLeftMode;
    if (rightTag) rightTag.textContent = (modeNames[settings.compareRightMode] || settings.compareRightMode) + kpiSuffix;

    document.getElementById('btnToggleCompareCurtain')?.classList.toggle('btn-active', settings.compareEnabled);
  }

  function bindCompareCurtainDrag() {
    if (curtainBound) return;
    const handle = document.getElementById('wowCompareHandle');
    const wrap = document.querySelector('.viewport-wrap');
    if (!handle || !wrap) return;
    curtainBound = true;

    let dragging = false;
    const updateFromClientX = (clientX) => {
      const rect = wrap.getBoundingClientRect();
      if (rect.width <= 0) return;
      settings.compareSplit = clamp((clientX - rect.left) / rect.width, 0.08, 0.92);
      updateCompareCurtainOverlay();
    };

    handle.addEventListener('pointerdown', (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      dragging = true;
      handle.setPointerCapture?.(ev.pointerId);
      if (controls) controls.enabled = false;
    });
    window.addEventListener('pointermove', (ev) => {
      if (!dragging) return;
      updateFromClientX(ev.clientX);
    });
    window.addEventListener('pointerup', () => {
      if (!dragging) return;
      dragging = false;
      if (controls) controls.enabled = true;
      saveSettings(settings);
    });
  }

  function renderFrame() {
    if (!settings.compareEnabled) {
      renderer.setScissorTest(false);
      renderer.render(scene, camera);
      return;
    }

    const size = new THREE.Vector2();
    renderer.getSize(size);
    const w = Math.max(1, Math.floor(size.x));
    const h = Math.max(1, Math.floor(size.y));
    const splitX = Math.max(1, Math.min(w - 1, Math.round(w * settings.compareSplit)));

    const mesh = typeof getMainMesh === 'function' ? getMainMesh() : null;
    const origMat = mesh ? mesh.material : null;
    const origVis = mesh ? mesh.visible : false;
    const origCtVis = ctCapGroup.visible;

    renderer.setScissorTest(true);

    // LEFT PASS
    renderer.setScissor(0, 0, splitX, h);
    if (mesh && origVis) {
      mesh.visible = true;
      mesh.material = getCompareMaterialFor(settings.compareLeftMode);
      ctCapGroup.visible = origCtVis && settings.compareLeftMode !== 'xray' && settings.compareLeftMode !== 'wireframe';
    }
    renderer.render(scene, camera);

    // RIGHT PASS
    renderer.setScissor(splitX, 0, w - splitX, h);
    if (mesh && origVis) {
      mesh.visible = true;
      if (settings.compareRightMode === (typeof getViewMode === 'function' ? getViewMode() : '')) {
        mesh.material = origMat;
      } else {
        mesh.material = getCompareMaterialFor(settings.compareRightMode);
      }
      ctCapGroup.visible = origCtVis && settings.compareRightMode !== 'xray' && settings.compareRightMode !== 'wireframe';
    }
    renderer.render(scene, camera);

    if (mesh) {
      mesh.material = origMat;
      mesh.visible = origVis;
    }
    ctCapGroup.visible = origCtVis;
    renderer.setScissorTest(false);
  }

  // =========================================================================
  // 6. VISUAL NATURE PATTERN SVG ATLAS
  // =========================================================================
  function renderNatureAtlas(activePatternId = '') {
    const host = document.getElementById('wowNatureAtlasGrid');
    if (!host) return;
    const isEn = window.currentLang === 'en';
    const cur = activePatternId || document.getElementById('leadBioPattern')?.value || document.getElementById('bioPattern')?.value || 'trabecular_bone';
    host.innerHTML = NATURE_ATLAS_PATTERNS.map((p) => {
      const lbl = isEn ? p.label_en : p.label_pl;
      const hint = isEn ? p.hint_en : p.hint_pl;
      const active = p.id === cur ? ' active' : '';
      return `<button type="button" class="wow-atlas-tile${active}" data-pattern-id="${p.id}" title="${hint}" onclick="selectNatureAtlasPattern('${p.id}')">
        <span class="wow-atlas-ico" aria-hidden="true">${p.svg}</span>
        <span class="wow-atlas-lbl">${lbl}</span>
      </button>`;
    }).join('');
  }

  // =========================================================================
  // 7. PER-FRAME TICK & PUBLIC API
  // =========================================================================
  function tick(nowSec = performance.now() * 0.001) {
    const mesh = typeof getMainMesh === 'function' ? getMainMesh() : null;
    if (mesh && mesh.material && mesh.material.userData?.isWowXray) {
      const u = mesh.material.uniforms;
      u.uTime.value = nowSec;
      u.uOpacity.value = settings.xrayOpacity;
      u.uGlow.value = settings.bioGlowIntensity;
      if (clipPlane) {
        u.uClipPlane.value.set(clipPlane.normal.x, clipPlane.normal.y, clipPlane.normal.z, clipPlane.constant);
      }
    }
    const compareXrayMat = compareOverrideMats.get('xray')?.mat;
    if (compareXrayMat && compareXrayMat.userData?.isWowXray) {
      const u = compareXrayMat.uniforms;
      u.uTime.value = nowSec;
      u.uOpacity.value = settings.xrayOpacity;
      u.uGlow.value = settings.bioGlowIntensity;
      if (clipPlane) {
        u.uClipPlane.value.set(clipPlane.normal.x, clipPlane.normal.y, clipPlane.normal.z, clipPlane.constant);
      }
    }
    if (ctCapActive && ctCapMaterial) {
      ctCapMaterial.uniforms.uTime.value = nowSec;
      ctCapMaterial.uniforms.uGlow.value = settings.bioGlowIntensity;
    }
    if (breathingState.enabled && breathingState.mesh && breathingState.disp) {
      const geo = breathingState.mesh.geometry;
      const posAttr = geo?.attributes?.position;
      const orig = breathingState.mesh.userData?._origPositions;
      if (posAttr && orig && breathingState.disp.length === orig.length) {
        const freq = breathingState.mode === 'mode1' ? Math.max(0.4, Math.min(2.5, (breathingState.f1Hz || 1.0) * 0.02)) : 0.65;
        const amp = Math.sin(nowSec * Math.PI * 2 * freq) * breathingState.scale;
        const arr = posAttr.array;
        const d = breathingState.disp;
        for (let i = 0; i < arr.length; i++) arr[i] = orig[i] + d[i] * amp;
        posAttr.needsUpdate = true;
      }
    }
  }

  // =========================================================================
  // 8. WOW WAVE 2: D10 SCALAR MAPS, BREATHING DEFORMATION & D8/D9 CHOREOGRAPHY
  // =========================================================================
  const breathingState = {
    enabled: false,
    mesh: null,
    disp: null,
    mode: 'static',
    scale: 10.0,
    f1Hz: 1.0,
  };

  function decodeFloat32B64(encObj) {
    if (!encObj || typeof encObj !== 'object' || !encObj.b64) return null;
    const bin = atob(encObj.b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    if ((encObj.dtype || 'float32').includes('float32')) {
      return new Float32Array(bytes.buffer);
    }
    return null;
  }

  function applyVertexScalarMap(mesh, valuesFloat32, mode = 'coating_thickness') {
    const geo = mesh?.geometry;
    const pos = geo?.attributes?.position;
    if (!geo || !pos || !valuesFloat32 || valuesFloat32.length < pos.count) return false;
    const colors = new Float32Array(pos.count * 3);
    for (let i = 0; i < pos.count; i++) {
      const v = valuesFloat32[i];
      let r = 0.75, g = 0.78, b = 0.82;
      if (mode === 'coating_thickness') {
        const ratio = clamp(v, 0.0, 2.0);
        if (ratio < 1.0) {
          const t = ratio;
          r = 0.12 + 0.83 * t;
          g = 0.42 + 0.53 * t;
          b = 0.96;
        } else {
          const t = ratio - 1.0;
          r = 0.95;
          g = 0.95 - 0.55 * t;
          b = 0.95 - 0.82 * t;
        }
      } else if (mode === 'spray_visibility') {
        const vis = clamp(v, 0.0, 1.0);
        if (vis < 0.2) { r = 0.92; g = 0.18; b = 0.22; }
        else if (vis < 0.6) {
          const t = (vis - 0.2) / 0.4;
          r = 0.94 - 0.05 * t; g = 0.55 + 0.28 * t; b = 0.16;
        } else {
          const t = (vis - 0.6) / 0.4;
          r = 0.12 * (1 - t) + 0.06 * t; g = 0.72 + 0.2 * t; b = 0.50 + 0.2 * t;
        }
      } else if (mode === 'r_min') {
        if (v < 0) { r = 0.52; g = 0.55; b = 0.59; }
        else if (v < 1.5) { r = 0.95; g = 0.28; b = 0.18; }
        else { r = 0.22; g = 0.76; b = 0.62; }
      }
      colors[i * 3] = r;
      colors[i * 3 + 1] = g;
      colors[i * 3 + 2] = b;
    }
    geo.setAttribute('color', new THREE.BufferAttribute(colors, 3));
    if (mesh.material) {
      mesh.material.vertexColors = true;
      mesh.material.needsUpdate = true;
    }
    return true;
  }

  function setBreathingDeformation(mesh, fieldObj, opts = {}) {
    const enabled = opts.enabled !== false;
    if (!enabled) {
      if (breathingState.mesh?.userData?._origPositions) {
        const pos = breathingState.mesh.geometry?.attributes?.position;
        if (pos) {
          pos.array.set(breathingState.mesh.userData._origPositions);
          pos.needsUpdate = true;
        }
      }
      breathingState.enabled = false;
      breathingState.mesh = null;
      breathingState.disp = null;
      return false;
    }
    const pos = mesh?.geometry?.attributes?.position;
    if (!mesh || !pos || !fieldObj) return false;
    if (!mesh.userData._origPositions || mesh.userData._origPositions.length !== pos.array.length) {
      mesh.userData._origPositions = new Float32Array(pos.array);
    }
    const mode = opts.mode === 'mode1' ? 'mode1' : 'static';
    const rawEnc = mode === 'mode1' ? (fieldObj.mode1_disp_norm || fieldObj.u_static_mm) : fieldObj.u_static_mm;
    const disp = rawEnc instanceof Float32Array ? rawEnc : decodeFloat32B64(rawEnc);
    if (!disp || disp.length !== pos.array.length) return false;
    breathingState.enabled = true;
    breathingState.mesh = mesh;
    breathingState.disp = disp;
    breathingState.mode = mode;
    breathingState.scale = Number(opts.scale) || (mode === 'mode1' ? 4.0 : 25.0);
    breathingState.f1Hz = Number(fieldObj.f1_hz) || 1.0;
    return true;
  }

  function setAssemblyProgress(progress01, manifest, partObjectsMap = null) {
    const p = clamp(Number(progress01) || 0, 0, 1);
    const items = Array.isArray(manifest?.pieces) ? manifest.pieces
      : (Array.isArray(manifest?.parts) ? manifest.parts : []);
    if (!items.length || !partObjectsMap) return 0;
    let updated = 0;
    const n = items.length;
    for (let i = 0; i < n; i++) {
      const it = items[i];
      const candidates = [it.piece_id, it.part_id, it.stl_filename, it.filename, it.index];
      let obj = null;
      for (const k of candidates) {
        if (k !== null && k !== undefined && k !== '' && partObjectsMap[k]) {
          obj = partObjectsMap[k];
          break;
        }
      }
      if (!obj) continue;
      if (!obj.userData._restPos) obj.userData._restPos = obj.position.clone();
      let pv = [0, 0, 1];
      if (Array.isArray(it.pull_vector) && it.pull_vector.length >= 3) {
        pv = [Number(it.pull_vector[0]) || 0, Number(it.pull_vector[1]) || 0, Number(it.pull_vector[2]) || 0];
      } else if (Array.isArray(it.insertion_vector) && it.insertion_vector.length >= 3) {
        const iv = [
          -(Number(it.insertion_vector[0]) || 0),
          -(Number(it.insertion_vector[1]) || 0),
          -(Number(it.insertion_vector[2]) || 0),
        ];
        if (iv[0] * iv[0] + iv[1] * iv[1] + iv[2] * iv[2] > 1e-8) pv = iv;
      }
      const dist = Number(it.pull_distance_mm ?? it.recommended_explode_mm) || 40;
      let stepIdx;
      if (it.demold_step != null) {
        stepIdx = Math.max(0, Number(it.demold_step) - 1);
      } else if (it.assembly_step != null) {
        // D8 Keystone has last assembly_step=N -> lifts first on explode (0->1) and drops last on close (1->0)
        stepIdx = Math.max(0, n - Number(it.assembly_step));
      } else {
        stepIdx = Math.max(0, (Number(it.step ?? (i + 1)) - 1));
      }
      const localP = clamp((p * n) - stepIdx, 0, 1);
      obj.position.set(
        obj.userData._restPos.x + pv[0] * dist * localP,
        obj.userData._restPos.y + pv[1] * dist * localP,
        obj.userData._restPos.z + pv[2] * dist * localP,
      );
      if (it.twist_lock && typeof it.twist_lock.angle_deg === 'number') {
        obj.rotation.z = (it.twist_lock.angle_deg * Math.PI / 180) * localP;
      }
      if (it.role === 'keystone_collar' || it.role === 'keystone' || it.is_keystone) {
        if (obj.material?.emissive) {
          obj.material.emissive.setHex(0xd97706);
          obj.material.emissiveIntensity = (localP > 0.01 && localP < 0.35) ? 0.65 : 0.25;
        }
      }
      updated += 1;
    }
    if (Array.isArray(partObjectsMap.__tendonMeshes)) {
      for (const tm of partObjectsMap.__tendonMeshes) {
        if (tm?.material) {
          if ('emissiveIntensity' in tm.material) tm.material.emissiveIntensity = 0.65 + 1.15 * (1 - p);
          tm.material.opacity = 0.45 + 0.50 * (1 - p);
        }
      }
    }
    return updated;
  }

  function setMorphogenesisPhase(mesh, phaseFloat32, progress01 = 1.0) {
    const geo = mesh?.geometry;
    const pos = geo?.attributes?.position;
    if (!geo || !pos || !phaseFloat32 || phaseFloat32.length < pos.count) return false;
    const p = clamp(Number(progress01) || 0, 0, 1);
    const colors = new Float32Array(pos.count * 3);
    const band = 0.08;
    for (let i = 0; i < pos.count; i++) {
      const gp = phaseFloat32[i];
      if (gp <= p - band) {
        // Grown mature bio-tissue (warm bone / ivory)
        colors[i * 3] = 0.85; colors[i * 3 + 1] = 0.87; colors[i * 3 + 2] = 0.82;
      } else if (gp <= p + band * 0.5) {
        // Active morphogenesis front (bioluminescent emerald/cyan glow)
        colors[i * 3] = 0.12; colors[i * 3 + 1] = 0.94; colors[i * 3 + 2] = 0.78;
      } else {
        // Future un-grown scaffold (dim blueprint slate)
        colors[i * 3] = 0.14; colors[i * 3 + 1] = 0.20; colors[i * 3 + 2] = 0.28;
      }
    }
    geo.setAttribute('color', new THREE.BufferAttribute(colors, 3));
    if (mesh.material) {
      mesh.material.vertexColors = true;
      mesh.material.needsUpdate = true;
    }
    return true;
  }

  function recordStoryReel(canvas, opts = {}) {
    if (!canvas || typeof canvas.captureStream !== 'function' || typeof MediaRecorder === 'undefined') {
      return Promise.reject(new Error('Ta przeglądarka nie obsługuje nagrywania strumienia Canvas (.webm).'));
    }
    const durationMs = Math.max(2000, Math.min(20000, Math.round((Number(opts.durationSec) || 6) * 1000)));
    const stream = canvas.captureStream(30);
    const mime = MediaRecorder.isTypeSupported('video/webm;codecs=vp9')
      ? 'video/webm;codecs=vp9'
      : 'video/webm';
    const rec = new MediaRecorder(stream, { mimeType: mime });
    const chunks = [];
    return new Promise((resolve, reject) => {
      rec.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) chunks.push(ev.data); };
      rec.onerror = (ev) => reject(ev.error || new Error('Błąd MediaRecorder.'));
      rec.onstop = () => {
        const blob = new Blob(chunks, { type: mime });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = opts.filename || `biotop_story_reel_${String(opts.aspect || '16x9').replace(':', 'x')}.webm`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 4000);
        resolve({ bytes: blob.size, mime, durationMs });
      };
      rec.start();
      setTimeout(() => { try { rec.stop(); } catch (_e) {} }, durationMs);
    });
  }

  function syncUIControls() {
    const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = String(v); };
    const setChk = (id, v) => { const el = document.getElementById(id); if (el) el.checked = Boolean(v); };
    setVal('wowWorldThemeSelect', settings.worldThemeMode);
    setVal('wowScaleRefSelect', settings.scaleRefMode);
    const scaleBtn = document.getElementById('btnToggleScaleRef');
    if (scaleBtn) {
      scaleBtn.classList.toggle('btn-active', settings.scaleRefMode !== 'off');
      scaleBtn.setAttribute('aria-pressed', String(settings.scaleRefMode !== 'off'));
    }
    setVal('wowCtEdgeSelect', settings.ctEdgeStyle);
    setVal('wowCompareLeftSelect', settings.compareLeftMode);
    setVal('wowCompareRightSelect', settings.compareRightMode);
    setVal('wowXrayOpacityRange', Math.round(settings.xrayOpacity * 100));
    setVal('wowBioGlowRange', Math.round(settings.bioGlowIntensity * 100));
    setVal('wowCtSpeedRange', settings.ctScanSpeed.toFixed(1));
    setChk('chkWowCtStencil', settings.ctStencilCap);
    setChk('chkWowXrayWolff', settings.xrayAutoWolff);
    setChk('chkWowCompare', settings.compareEnabled);
    const lblGlow = document.getElementById('lblWowBioGlow');
    if (lblGlow) lblGlow.textContent = `${Math.round(settings.bioGlowIntensity * 100)}%`;
    const lblXray = document.getElementById('lblWowXrayOpacity');
    if (lblXray) lblXray.textContent = `${Math.round(settings.xrayOpacity * 100)}%`;
    const lblSpd = document.getElementById('lblWowCtSpeed');
    if (lblSpd) lblSpd.textContent = `${settings.ctScanSpeed.toFixed(1)}×`;
    updateCompareCurtainOverlay();
    applyUiDensityMode(settings.uiDensityMode);
  }

  function updateSettings(patch = {}) {
    if (!patch || typeof patch !== 'object') return getSettings();
    let needCtRebuild = false;
    let needScaleRebuild = false;
    let needWorldRefresh = false;

    for (const [k, v] of Object.entries(patch)) {
      if (!(k in WOW_FX_DEFAULTS)) continue;
      if (k === 'xrayOpacity') settings[k] = clamp(Number(v), 0.15, 0.95);
      else if (k === 'ctScanSpeed') settings[k] = clamp(Number(v), 0.4, 2.5);
      else if (k === 'compareSplit') settings[k] = clamp(Number(v), 0.08, 0.92);
      else if (k === 'bioGlowIntensity') { settings[k] = clamp(Number(v), 0.0, 1.0); needWorldRefresh = true; }
      else if (k === 'ctStencilCap' || k === 'xrayAutoWolff' || k === 'compareEnabled') settings[k] = Boolean(v);
      else settings[k] = String(v);

      if (k === 'ctEdgeStyle' || k === 'ctStencilCap') needCtRebuild = true;
      if (k === 'scaleRefMode') needScaleRebuild = true;
      if (k === 'worldThemeMode' || k === 'showGridMode') needWorldRefresh = true;
    }

    saveSettings(settings);
    if (needWorldRefresh) applyWorldIdentity(lastScope, { userTriggered: true });
    if (patch.xrayOpacity !== undefined && typeof getViewMode === 'function' && getViewMode() !== 'xray' && typeof setMaterialMode === 'function') {
      setMaterialMode('xray');
    }
    if (needCtRebuild) {
      const m = typeof getMainMesh === 'function' ? getMainMesh() : null;
      rebuildCtStencilCap(m);
      syncCtCapTransform();
      if ((patch.ctEdgeStyle !== undefined || patch.ctStencilCap === true) && settings.ctStencilCap && !ctCapActive && typeof toggleHalfCutaway === 'function') {
        toggleHalfCutaway();
        syncCtCapTransform();
      }
    }
    if (needScaleRebuild) syncScaleReference(lastBox, lastModelScale);
    if (patch.uiDensityMode !== undefined) applyUiDensityMode(settings.uiDensityMode);

    syncUIControls();
    if (typeof onSettingsChanged === 'function') onSettingsChanged(getSettings());
    return getSettings();
  }

  function applyWowPreset(presetId) {
    const id = String(presetId || '');
    if (id === 'bio_xray') {
      if (typeof toggleCtScan === 'function') toggleCtScan(false);
      settings.compareEnabled = false;
      settings.worldThemeMode = 'cosmos_biolab';
      saveSettings(settings);
      applyWorldIdentity(lastScope, { userTriggered: true });
      if (typeof setMaterialMode === 'function') setMaterialMode('xray');
      if (typeof toggleWolffLines === 'function') toggleWolffLines(true);
    } else if (id === 'ct_scan') {
      settings.compareEnabled = false;
      settings.ctStencilCap = true;
      saveSettings(settings);
      const vm = typeof getViewMode === 'function' ? getViewMode() : 'stress';
      if ((vm === 'xray' || vm === 'wireframe') && typeof setMaterialMode === 'function') {
        setMaterialMode('active_mat');
      }
      const m = typeof getMainMesh === 'function' ? getMainMesh() : null;
      rebuildCtStencilCap(m);
      syncCtCapTransform();
      if (typeof toggleCtScan === 'function') toggleCtScan(true);
    } else if (id === 'compare_cad') {
      if (typeof toggleCtScan === 'function') toggleCtScan(false);
      settings.compareLeftMode = 'active_mat';
      settings.compareRightMode = 'stress';
      settings.compareSplit = 0.5;
      settings.compareEnabled = true;
      saveSettings(settings);
    } else if (id === 'studio_pbr') {
      if (typeof toggleCtScan === 'function') toggleCtScan(false);
      settings.compareEnabled = false;
      settings.scaleRefMode = 'auto';
      settings.worldThemeMode = 'studio_clean';
      saveSettings(settings);
      applyWorldIdentity(lastScope, { userTriggered: true });
      if (typeof setMaterialMode === 'function') setMaterialMode('active_mat');
      syncScaleReference(lastBox, lastModelScale);
    }
    syncUIControls();
    if (typeof onSettingsChanged === 'function') onSettingsChanged(getSettings());
    return getSettings();
  }

  function resetToAuto() {
    Object.assign(settings, WOW_FX_DEFAULTS);
    saveSettings(settings);
    applyWorldIdentity(lastScope, { userTriggered: true });
    const m = typeof getMainMesh === 'function' ? getMainMesh() : null;
    rebuildCtStencilCap(m);
    syncCtCapTransform();
    syncScaleReference(lastBox, lastModelScale);
    syncUIControls();
    if (typeof onSettingsChanged === 'function') onSettingsChanged(getSettings());
    return getSettings();
  }

  function onMeshChanged(mesh, box, modelScale = 1.0) {
    if (box && !box.isEmpty()) {
      lastBox = box.clone();
    }
    lastModelScale = Math.max(1.0, Number(modelScale) || 1.0);
    rebuildCtStencilCap(mesh);
    syncCtCapTransform();
    syncScaleReference(lastBox, lastModelScale);
    updateCompareCurtainOverlay();
  }

  function onViewModeChanged(mode) {
    syncCtCapTransform();
    if (mode === 'xray' && settings.xrayAutoWolff && typeof isWolffVisible === 'function' && !isWolffVisible() && typeof toggleWolffLines === 'function') {
      toggleWolffLines(true);
    }
  }

  function getSettings() {
    return { ...settings };
  }

  function init() {
    bindCompareCurtainDrag();
    syncUIControls();
    applyWorldIdentity(lastScope, { userTriggered: false });
    renderNatureAtlas();
  }

  return {
    init,
    getSettings,
    updateSettings,
    applyWowPreset,
    resetToAuto,
    applyWorldIdentity,
    applyUiDensityMode,
    buildXrayMaterial: () => createBioluminescentXrayMaterial(THREE, {
      clipPlane,
      opacity: settings.xrayOpacity,
      glowIntensity: settings.bioGlowIntensity,
    }),
    onMeshChanged,
    onViewModeChanged,
    syncCtCapTransform,
    syncScaleReference,
    renderNatureAtlas,
    updateCompareCurtainOverlay,
    decodeFloat32B64,
    applyVertexScalarMap,
    setBreathingDeformation,
    setAssemblyProgress,
    setMorphogenesisPhase,
    recordStoryReel,
    renderFrame,
    tick,
  };
}

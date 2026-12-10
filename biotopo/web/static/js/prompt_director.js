// Prompt-First Auto-Director, 3-Step Wizard, Nature Strategy Autofusion, Refinement Dock, Version Timeline & Recipes

function esc(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

const DEFAULT_STRATEGY_META = {
  trabecular_bone: { label_pl: 'Kość gąbczasta (Wolff)', label_en: 'Trabecular Bone (Wolff)', axis: 'organic', color: '#10b981' },
  plant_venation: { label_pl: 'Unerwienie roślinne', label_en: 'Plant Venation', axis: 'organic', color: '#22c55e' },
  arboreal_canopy: { label_pl: 'Korona drzewa (SKO)', label_en: 'Arboreal Canopy (SKO)', axis: 'organic', color: '#84cc16' },
  bamboo_nodes: { label_pl: 'Węzły bambusa', label_en: 'Bamboo Nodes', axis: 'organic', color: '#14b8a6' },
  voronoi_truss: { label_pl: 'Kratownica Woronoja', label_en: 'Voronoi Lattice', axis: 'mathematical', color: '#0ea5e9' },
  gyroid: { label_pl: 'Gyroid (TPMS)', label_en: 'Gyroid (TPMS)', axis: 'mathematical', color: '#38bdf8' },
  schwarz_p: { label_pl: 'Schwarz P (TPMS)', label_en: 'Schwarz P (TPMS)', axis: 'mathematical', color: '#6366f1' },
  schwarz_d: { label_pl: 'Schwarz D Diament', label_en: 'Schwarz D Diamond', axis: 'mathematical', color: '#8b5cf6' },
  spinodoid: { label_pl: 'Spinodoida Gaussa', label_en: 'Gaussian Spinodoid', axis: 'mathematical', color: '#a855f7' },
  auxetic: { label_pl: 'Auksetyk', label_en: 'Auxetic Lattice', axis: 'mathematical', color: '#ec4899' },
  honeycomb_diatom: { label_pl: 'Plaster miodu', label_en: 'Honeycomb / Diatom', axis: 'structural', color: '#f59e0b' },
  nautilus_spiral: { label_pl: 'Spirala Nautilusa (φ)', label_en: 'Nautilus Spiral (φ)', axis: 'organic', color: '#06b6d4' },
  euplectella_glass: { label_pl: 'Szkielet Euplectella', label_en: 'Euplectella Lattice', axis: 'structural', color: '#2dd4bf' },
  bouligand_helicoid: { label_pl: 'Helikoida Bouliganda', label_en: 'Bouligand Helicoid', axis: 'structural', color: '#f97316' },
  solid: { label_pl: 'Monolit lity', label_en: 'Monolithic Solid', axis: 'structural', color: '#64748b' },
};

const QUICK_REFINE_CHIPS = [
  {
    id: 'organic',
    pl: '🌿 Wzmocnij strukturę organiczną',
    en: '🌿 Boost organic nature',
    text_pl: 'Wzmocnij strukturę organiczną, sploty roślinne i płynność kształtów',
    text_en: 'Strengthen organic structure, plant venation and fluid bionic curves',
  },
  {
    id: 'math',
    pl: '🔷 Więcej charakteru matematycznego',
    en: '🔷 Boost mathematical TPMS/Voronoi',
    text_pl: 'Zwiększ charakter matematyczny: więcej Gyroid TPMS i kratownicy Voronoi',
    text_en: 'Increase mathematical character with stronger Gyroid TPMS and Voronoi lattice',
  },
  {
    id: 'smooth',
    pl: '🌊 Wygładź przejścia',
    en: '🌊 Smooth transitions',
    text_pl: 'Wygładź przejścia, zaokrąglenia i połączenia SDF między strefami',
    text_en: 'Smooth transitions, fillets and organic SDF blends between zones',
  },
  {
    id: 'details',
    pl: '🔬 Popraw proporcje i detale',
    en: '🔬 Refine proportions & details',
    text_pl: 'Popraw proporcje i zagęść drobny detal struktury wewnętrznej',
    text_en: 'Refine proportions and sharpen fine internal structural details',
  },
  {
    id: 'print3d',
    pl: '🖨️ Popraw drukowalność 3D (DfAM)',
    en: '🖨️ Improve 3D printability (DfAM)',
    text_pl: 'Popraw drukowalność 3D (DfAM): płaska podstawa i grubsze ścianki',
    text_en: 'Improve 3D printability (DfAM): flat base and thicker printable walls',
  },
  {
    id: 'light',
    pl: '🪶 Lżejsza i bardziej ażurowa',
    en: '🪶 Lighter & more openwork',
    text_pl: 'Uczyń konstrukcję lżejszą i bardziej ażurową',
    text_en: 'Make the structure lighter and more openwork',
  },
];

export function createPromptDirectorController(deps) {
  const {
    apiFetch,
    applyStateToUI,
    showLoading,
    hideLoading,
    getActiveProvider,
    getActiveModel,
    getLang,
    getSelectedRefIds,
    uploadReferenceFile,
    captureViewportPngDataUrl,
    showToast,
  } = deps;

  let autoMode = true;
  let wizardMode = false;
  let wizardStep = 1; // 1 | 2 | 3
  let aiWorkflowMode = 'auto_api'; // 'auto_api' | 'webchat'
  let wcTaskType = 'new_3d'; // 'new_3d' | 'refine_3d' | 'image_2d'
  let stepperPinnedOpen = false;
  let refineExpanded = false;
  let refineDockPrefs = { mode: 'bottom', left: null, top: null, width: null };
  try {
    const rawPrefs = localStorage.getItem('biotop_refine_dock_prefs');
    if (rawPrefs) refineDockPrefs = { ...refineDockPrefs, ...JSON.parse(rawPrefs) };
  } catch (_e) {}
  let manualOverrides = {};
  let currentAutoPlan = null;
  let strategyCatalog = { ...DEFAULT_STRATEGY_META };
  let seeds = [];
  let savedRecipes = [];
  let versions = [];
  let currentVersionId = null;
  let lastDiff = null;
  let generationStages = [];
  let chatImgMode = 'concept'; // 'concept' | 'render_3d'
  let chatImgStyle = 'studio_pbr';
  let chatImgStylesCatalog = {
    studio_pbr: { label_pl: '📸 Render Studio PBR', label_en: '📸 Studio PBR Render' },
    orthographic_3view: { label_pl: '📐 Rzut inżynierski 3-widokowy', label_en: '📐 3-View Engineering Sheet' },
    lifestyle_photo: { label_pl: '🌿 Fotografia w otoczeniu', label_en: '🌿 Lifestyle Environment' },
    bionic_cutaway: { label_pl: '🦴 Przekrój RTG / wnętrze', label_en: '🦴 Bionic Cutaway / X-Ray' },
  };
  let chatTargets = {
    chatgpt: 'https://chatgpt.com/',
    gemini: 'https://gemini.google.com/app',
    grok: 'https://grok.com/',
  };

  const isEn = () => (typeof getLang === 'function' ? getLang() === 'en' : window.currentLang === 'en');

  function setStatusPill(elId, text) {
    const el = document.getElementById(elId);
    if (el) el.textContent = text;
  }

  function saveDockPrefs() {
    try {
      localStorage.setItem('biotop_refine_dock_prefs', JSON.stringify(refineDockPrefs));
    } catch (_e) {}
  }

  function renderModeControls() {
    const autoChk = document.getElementById('chkAutoDirectorMode');
    if (autoChk) autoChk.checked = autoMode;
    const btnWiz = document.getElementById('btnToggleWizardMode');
    const wizBar = document.getElementById('wizardStepperWrap');
    const en = isEn();
    if (btnWiz) {
      btnWiz.classList.toggle('active', wizardMode);
      btnWiz.textContent = wizardMode
        ? (en ? '⚙️ Expert View' : '⚙️ Widok Ekspercki')
        : (en ? '🧭 3-Step Wizard' : '🧭 Kreator 3-krokowy');
    }
    if (wizBar) {
      wizBar.style.display = wizardMode ? 'flex' : 'none';
      wizBar.querySelectorAll('.wiz-step-pill').forEach(btn => {
        const st = Number(btn.dataset.step || 1);
        btn.classList.toggle('active', st === wizardStep);
        btn.classList.toggle('done', st < wizardStep);
      });
    }

    // 2-mode switcher: Auto / API vs Regular Web Chat
    const isWc = aiWorkflowMode === 'webchat';
    document.getElementById('btnModeAutoApi')?.classList.toggle('active', !isWc);
    document.getElementById('btnModeWebChat')?.classList.toggle('active', isWc);
    document.getElementById('tabAI')?.classList.toggle('webchat-mode-active', isWc);
    const wcPanel = document.getElementById('webChatModePanel');
    if (wcPanel) wcPanel.style.display = isWc ? 'flex' : 'none';
    document.querySelectorAll('.api-only-control, .api-only-control button').forEach(el => {
      if (el.tagName === 'BUTTON') el.disabled = isWc;
    });
    renderWebChatControls();

    // Compact stepper in Auto mode unless pinned open
    const shouldHideStepper = autoMode && !stepperPinnedOpen;
    document.body.classList.toggle('compact-stepper', shouldHideStepper);
    const btnStp = document.getElementById('btnToggleStepperBar');
    if (btnStp) {
      btnStp.classList.toggle('active', !shouldHideStepper);
      btnStp.textContent = en ? '🪜 Stages 1–4' : '🪜 Etapy 1–4';
    }

    // Highlight / dim sections softly in wizard mode so user stays focused
    const heroCard = document.getElementById('mainPromptHeroCard');
    const decCard = document.getElementById('aiDecisionsCard');
    const refDock = document.getElementById('refinementDockCard');
    if (heroCard) heroCard.classList.toggle('wiz-focus', wizardMode && wizardStep === 1);
    if (decCard) decCard.classList.toggle('wiz-focus', wizardMode && wizardStep === 2);
    if (refDock) refDock.classList.toggle('wiz-focus', wizardMode && wizardStep === 3);
  }

  function renderWebChatControls() {
    document.getElementById('btnWcTypeNew3d')?.classList.toggle('active', wcTaskType === 'new_3d');
    document.getElementById('btnWcTypeRefine3d')?.classList.toggle('active', wcTaskType === 'refine_3d');
    document.getElementById('btnWcTypeImage')?.classList.toggle('active', wcTaskType === 'image_2d');

    const imgTools = document.getElementById('webChatImageTools');
    if (imgTools) imgTools.style.display = wcTaskType === 'image_2d' ? 'flex' : 'none';

    document.getElementById('btnWcImgConcept')?.classList.toggle('active', chatImgMode === 'concept');
    document.getElementById('btnWcImgRender3d')?.classList.toggle('active', chatImgMode === 'render_3d');
    const copy3dRow = document.getElementById('webChat3dCopyRow');
    if (copy3dRow) copy3dRow.style.display = chatImgMode === 'render_3d' ? 'flex' : 'none';

    const wcChips = document.getElementById('webChatStyleChips');
    if (wcChips) {
      const en = isEn();
      wcChips.innerHTML = Object.entries(chatImgStylesCatalog).map(([sid, meta]) => {
        const lbl = en ? (meta.label_en || sid) : (meta.label_pl || sid);
        return `<button type="button" class="chat-img-style-chip ${sid === chatImgStyle ? 'active' : ''}" data-wc-style="${esc(sid)}">${esc(lbl)}</button>`;
      }).join('');
      wcChips.querySelectorAll('[data-wc-style]').forEach(btn => {
        btn.addEventListener('click', () => {
          chatImgStyle = btn.dataset.wcStyle || 'studio_pbr';
          renderWebChatControls();
        });
      });
    }
  }

  function renderGenerationStages(stagesList = null) {
    const list = Array.isArray(stagesList) && stagesList.length ? stagesList : generationStages;
    const el = document.getElementById('generationStagesStrip');
    if (!el) return;
    if (!list || list.length === 0) {
      el.style.display = 'none';
      return;
    }
    el.style.display = 'grid';
    const en = isEn();
    el.innerHTML = list.map((st, idx) => {
      const lbl = en ? (st.label_en || st.id) : (st.label_pl || st.id);
      const status = st.status || 'pending';
      const icon = status === 'done' ? '✓' : (status === 'active' ? '◌' : `${idx + 1}`);
      return `<div class="gen-stage-pill ${esc(status)}"><span class="gen-stage-dot">${icon}</span><span>${esc(lbl)}</span></div>`;
    }).join('');
  }

  function computeStrategyBalance(weights) {
    const entries = Object.entries(weights || {}).filter(([, v]) => Number(v) > 0);
    let org = 0;
    let math = 0;
    let struct = 0;
    let total = 0;
    for (const [k, rawW] of entries) {
      const w = Number(rawW) || 0;
      total += w;
      const meta = strategyCatalog[k] || DEFAULT_STRATEGY_META[k] || {};
      const axis = meta.axis || 'structural';
      if (axis === 'organic') org += w;
      else if (axis === 'mathematical') math += w;
      else struct += w;
    }
    if (total <= 0) {
      return { organic: 0, mathematical: 0, structural: 0 };
    }
    return {
      organic: Math.round((org / total) * 1000) / 1000,
      mathematical: Math.round((math / total) * 1000) / 1000,
      structural: Math.round((struct / total) * 1000) / 1000,
    };
  }

  function resolveWeightsFromBionic(b) {
    const pat = b?.bio_pattern || 'trabecular_bone';
    const mix = Array.isArray(b?.bio_patterns_mix) ? b.bio_patterns_mix.filter(Boolean) : [];
    const rawW = (b?.strategy_weights && typeof b.strategy_weights === 'object') ? b.strategy_weights : {};
    const posEntries = Object.entries(rawW).filter(([, v]) => Number(v) > 0);
    const normalizeMap = (entries) => {
      const sum = entries.reduce((acc, [, v]) => acc + Number(v || 0), 0) || 1;
      const out = {};
      for (const [k, v] of entries) {
        out[k] = Math.round((Number(v) / sum) * 1000) / 1000;
      }
      return out;
    };

    if (pat === 'hybrid_mix') {
      if (mix.length > 0) {
        if (posEntries.length === mix.length && mix.every(k => Number(rawW[k]) > 0)) {
          return normalizeMap(mix.map(k => [k, rawW[k]]));
        }
        return normalizeMap(mix.map(k => [k, 1]));
      }
      if (posEntries.length > 0) {
        return normalizeMap(posEntries);
      }
      return { trabecular_bone: 0.5, gyroid: 0.5 };
    }
    if (pat === 'auto_supreme') {
      if (posEntries.length >= 2) {
        return normalizeMap(posEntries);
      }
      if (mix.length >= 2) {
        return normalizeMap(mix.map(k => [k, 1]));
      }
      return { trabecular_bone: 0.4, gyroid: 0.35, plant_venation: 0.25 };
    }
    return { [pat]: 1.0 };
  }

  function ensureEditablePlan() {
    if (!currentAutoPlan) {
      currentAutoPlan = buildPlanFromCurrentSpec() || {
        strategy_weights: { trabecular_bone: 1.0 },
        balance: { organic: 1, mathematical: 0, structural: 0 },
        manual_keys: Object.keys(manualOverrides || {}),
        params: {},
      };
    }
    if (!currentAutoPlan.params || typeof currentAutoPlan.params !== 'object') {
      currentAutoPlan.params = {};
    }
    return currentAutoPlan;
  }

  function renderDecisionsCard(plan = currentAutoPlan, opts = {}) {
    const card = document.getElementById('aiDecisionsCard');
    if (!card) return;
    const en = isEn();
    const effective = plan || buildPlanFromCurrentSpec();
    if (!effective) {
      card.style.display = 'none';
      return;
    }
    card.style.display = 'flex';

    const weights = effective.strategy_weights || {};
    const barEl = document.getElementById('strategyFusionBar');
    const pillsEl = document.getElementById('strategyFusionPills');
    const entries = Object.entries(weights);

    if (barEl) {
      barEl.innerHTML = entries.map(([k, w]) => {
        const meta = strategyCatalog[k] || DEFAULT_STRATEGY_META[k] || { color: '#10b981', label_pl: k, label_en: k };
        const pct = Math.max(4, Math.round(Number(w) * 100));
        const lbl = en ? meta.label_en : meta.label_pl;
        return `<div class="fusion-seg" style="width:${pct}%; background:${esc(meta.color || '#10b981')};" title="${esc(lbl)}: ${pct}%"></div>`;
      }).join('');
    }
    if (pillsEl) {
      pillsEl.innerHTML = entries.map(([k, w]) => {
        const meta = strategyCatalog[k] || DEFAULT_STRATEGY_META[k] || { color: '#10b981', label_pl: k, label_en: k, axis: 'structural' };
        const pct = Math.round(Number(w) * 100);
        const lbl = en ? meta.label_en : meta.label_pl;
        return `<span class="fusion-pill" style="border-color:${esc(meta.color || '#10b981')};">
          <span class="fusion-dot" style="background:${esc(meta.color || '#10b981')}"></span>
          <span>${esc(lbl)}</span>
          <strong>${pct}%</strong>
        </span>`;
      }).join('');
    }

    const p = effective.params || {};
    const manualSet = new Set(effective.manual_keys || Object.keys(manualOverrides || {}));
    const chipsEl = document.getElementById('aiDecisionParamChips');
    if (chipsEl) {
      const dims = Array.isArray(p.bounding_box_mm) ? p.bounding_box_mm.map(x => Math.round(x)).join('×') + ' mm' : '-';
      const items = [
        { key: 'material', lbl: en ? 'Material' : 'Materiał', val: String(p.material || 'pla').toUpperCase() },
        { key: 'bounding_box_mm', lbl: en ? 'Size' : 'Wymiary', val: dims },
        { key: 'design_scope', lbl: en ? 'Scope' : 'Tryb', val: p.design_scope === 'print_3d' ? (en ? '3D Print' : 'Druk 3D') : (en ? 'Conceptual' : 'Koncepcyjny') },
        { key: 'construction_mode', lbl: en ? 'Form' : 'Forma', val: p.construction_mode || '-' },
        { key: 'bionic_flair', lbl: en ? 'Flair' : 'Polot', val: Number(p.bionic_flair ?? 0.55).toFixed(2) },
        { key: 'target_safety_factor', lbl: 'SF', val: Number(p.target_safety_factor ?? 2.0).toFixed(1) },
      ];
      chipsEl.innerHTML = items.map(it => {
        const isMan = manualSet.has(it.key);
        const badge = isMan ? (en ? 'MANUAL' : 'RĘCZNE') : 'AUTO';
        return `<div class="ai-param-chip ${isMan ? 'is-manual' : 'is-auto'}">
          <span class="ai-param-lbl">${esc(it.lbl)}</span>
          <strong class="ai-param-val">${esc(it.val)}</strong>
          <span class="ai-param-tag">${badge}</span>
        </div>`;
      }).join('');
    }

    const ratEl = document.getElementById('aiDecisionRationale');
    if (ratEl) {
      ratEl.textContent = en ? (effective.rationale_en || effective.rationale || '') : (effective.rationale_pl || effective.rationale || '');
    }

    const balEl = document.getElementById('aiBalanceLabel');
    if (balEl) {
      const balance = entries.length > 0
        ? computeStrategyBalance(weights)
        : (effective.balance || { organic: 0, mathematical: 0, structural: 0 });
      const orgPct = Math.round((balance.organic || 0) * 100);
      const mathPct = Math.round((balance.mathematical || 0) * 100);
      const structPct = Math.round((balance.structural || 0) * 100);
      if (structPct > 0) {
        balEl.textContent = en
          ? `Organic ${orgPct}% · Mathematical ${mathPct}% · Structural ${structPct}%`
          : `Organiczność ${orgPct}% · Matematyka ${mathPct}% · Strukturalne ${structPct}%`;
      } else {
        balEl.textContent = en
          ? `Organic ${orgPct}% · Mathematical ${mathPct}%`
          : `Organiczność ${orgPct}% · Matematyka ${mathPct}%`;
      }
    }

    syncOverrideInputs(effective, opts);
  }

  function buildPlanFromCurrentSpec(specOverride = null) {
    const spec = specOverride || (window.getCurrentStudioSpec ? window.getCurrentStudioSpec() : null);
    if (!spec) return null;
    const b = spec.bionic || {};
    const opt = spec.optimizer || {};
    const weights = resolveWeightsFromBionic(b);
    return {
      strategy_weights: weights,
      balance: computeStrategyBalance(weights),
      manual_keys: Object.keys(manualOverrides || {}),
      params: {
        bounding_box_mm: spec.bounding_box_mm || [120, 80, 80],
        material: spec.material || 'pla',
        design_scope: b.design_scope || 'conceptual',
        construction_mode: b.construction_mode || 'solid_shell',
        bionic_flair: b.bionic_flair ?? 0.55,
        target_safety_factor: opt.target_safety_factor ?? 2.0,
      },
      rationale_pl: spec.ai_reasoning || 'Bieżąca konfiguracja modelu.',
      rationale_en: spec.ai_reasoning || 'Current model configuration.',
    };
  }

  function syncOverrideInputs(plan, opts = {}) {
    const p = plan?.params || {};
    const matEl = document.getElementById('ovMaterialSelect');
    if (matEl && p.material) matEl.value = p.material;
    const scopeEl = document.getElementById('ovScopeSelect');
    if (scopeEl && p.design_scope) scopeEl.value = p.design_scope;
    const flairEl = document.getElementById('ovFlairRange');
    const flairVal = document.getElementById('ovFlairVal');
    if (flairEl && p.bionic_flair !== undefined) {
      flairEl.value = p.bionic_flair;
      if (flairVal) flairVal.textContent = Number(p.bionic_flair).toFixed(2);
    }
    const sfEl = document.getElementById('ovSfRange');
    const sfVal = document.getElementById('ovSfVal');
    if (sfEl && p.target_safety_factor !== undefined) {
      sfEl.value = p.target_safety_factor;
      if (sfVal) sfVal.textContent = Number(p.target_safety_factor).toFixed(1);
    }

    const weightSlidersEl = document.getElementById('ovStrategySliders');
    if (weightSlidersEl && plan?.strategy_weights) {
      const weightEntries = Object.entries(plan.strategy_weights);
      const existingInputs = Array.from(weightSlidersEl.querySelectorAll('.ov-strat-slider'));
      const keysMatch = opts.preserveSliders
        && existingInputs.length === weightEntries.length
        && weightEntries.every(([k], idx) => existingInputs[idx]?.dataset?.strategy === k);

      if (keysMatch) {
        for (const inp of existingInputs) {
          const k = inp.dataset.strategy;
          const pct = Math.round(Number(plan.strategy_weights[k] || 0) * 100);
          if (document.activeElement !== inp) {
            inp.value = pct;
          }
          const strongEl = inp.parentElement?.querySelector('strong');
          if (strongEl) strongEl.textContent = `${pct}%`;
        }
        return;
      }

      const en = isEn();
      weightSlidersEl.innerHTML = weightEntries.map(([k, w]) => {
        const meta = strategyCatalog[k] || DEFAULT_STRATEGY_META[k] || { label_pl: k, label_en: k };
        const pct = Math.round(Number(w) * 100);
        return `<div class="ov-weight-row">
          <span>${esc(en ? meta.label_en : meta.label_pl)}</span>
          <input type="range" class="ov-strat-slider" data-strategy="${esc(k)}" min="5" max="90" value="${pct}" />
          <strong>${pct}%</strong>
        </div>`;
      }).join('');
      weightSlidersEl.querySelectorAll('.ov-strat-slider').forEach(inp => {
        inp.addEventListener('input', (e) => {
          const st = e.target.dataset.strategy;
          const activePlan = ensureEditablePlan();
          const nextW = { ...(activePlan?.strategy_weights || plan?.strategy_weights || {}) };
          nextW[st] = Number(e.target.value) / 100;
          // Normalize locally without touching other auto params
          const sum = Object.values(nextW).reduce((a, b) => a + Number(b || 0), 0) || 1;
          Object.keys(nextW).forEach(k => { nextW[k] = Math.round((nextW[k] / sum) * 1000) / 1000; });
          const nextBalance = computeStrategyBalance(nextW);
          manualOverrides.strategy_weights = nextW;
          currentAutoPlan = {
            ...activePlan,
            strategy_weights: nextW,
            balance: nextBalance,
            params: { ...activePlan.params, strategy_weights: nextW },
            manual_keys: Array.from(new Set([...(activePlan.manual_keys || []), 'strategy_weights'])),
          };
          renderDecisionsCard(currentAutoPlan, { preserveSliders: true });
        });
      });
    }
  }

  function renderSeedsAndRecipes() {
    const seedsWrap = document.getElementById('inspirationSeedsWrap');
    const en = isEn();
    if (seedsWrap && Array.isArray(seeds) && seeds.length) {
      seedsWrap.innerHTML = seeds.map(s => {
        const title = en ? s.title_en : s.title_pl;
        return `<button type="button" class="seed-chip" data-seed-id="${esc(s.id)}">${esc(title)}</button>`;
      }).join('');
      seedsWrap.querySelectorAll('.seed-chip').forEach(btn => {
        btn.addEventListener('click', () => {
          const found = seeds.find(x => x.id === btn.dataset.seedId);
          if (!found) return;
          const promptEl = document.getElementById('aiPromptInput');
          if (promptEl) {
            promptEl.value = en ? found.prompt_en : found.prompt_pl;
            promptEl.focus();
          }
          manualOverrides = {};
          previewAutoPlan();
        });
      });
    }

    const recList = document.getElementById('savedRecipesList');
    if (recList) {
      if (!savedRecipes.length) {
        recList.innerHTML = `<span class="muted-note">${en ? 'No saved recipes yet.' : 'Brak zapisanych własnych receptur.'}</span>`;
      } else {
        recList.innerHTML = savedRecipes.map(r => `
          <div class="recipe-pill">
            <button type="button" class="recipe-apply-btn" data-recipe-id="${esc(r.id)}">🧪 ${esc(r.name)}</button>
            <button type="button" class="recipe-del-btn" data-recipe-del="${esc(r.id)}" title="Delete">✕</button>
          </div>
        `).join('');
        recList.querySelectorAll('.recipe-apply-btn').forEach(btn => {
          btn.addEventListener('click', () => {
            const rec = savedRecipes.find(x => x.id === btn.dataset.recipeId);
            if (!rec) return;
            const promptEl = document.getElementById('aiPromptInput');
            if (promptEl && rec.prompt) promptEl.value = rec.prompt;
            manualOverrides = { ...(rec.params || {}), strategy_weights: rec.strategy_weights || {} };
            previewAutoPlan();
          });
        });
        recList.querySelectorAll('.recipe-del-btn').forEach(btn => {
          btn.addEventListener('click', async () => {
            const resp = await apiFetch(`/api/recipes/${encodeURIComponent(btn.dataset.recipeDel)}`, { method: 'DELETE' });
            if (resp.ok) {
              const d = await resp.json();
              savedRecipes = d.recipes || [];
              renderSeedsAndRecipes();
            }
          });
        });
      }
    }
  }

  function applyRefinementDockPlacement() {
    const dock = document.getElementById('refinementDockCard');
    const pill = document.getElementById('btnShowRefinementPill');
    const overlayBottom = document.getElementById('viewportOverlayBottom');
    const sideSlot = document.getElementById('sideRefinementSlot');
    if (!dock || !overlayBottom) return;

    const hasModelVersions = versions.length > 0;
    const mode = refineDockPrefs.mode || 'bottom';

    // Hide full dock before 1st generation unless user explicitly opened/docked it
    const isHidden = (!hasModelVersions && mode === 'bottom') || mode === 'min';
    if (isHidden) {
      dock.style.display = 'none';
      if (pill) {
        pill.style.display = 'inline-flex';
        pill.textContent = currentVersionId
          ? `🛠️ ${isEn() ? 'Refine' : 'Poprawki'} (${currentVersionId})`
          : `🛠️ ${isEn() ? 'Refinements' : 'Poprawki'}`;
      }
      return;
    }

    if (pill) pill.style.display = 'none';
    dock.style.display = 'flex';
    dock.classList.remove('dock-side', 'dock-float', 'compact');

    document.getElementById('btnRefDockBottom')?.classList.toggle('active', mode === 'bottom');
    document.getElementById('btnRefDockSide')?.classList.toggle('active', mode === 'side');
    document.getElementById('btnRefDockFloat')?.classList.toggle('active', mode === 'float');
    document.getElementById('btnRefDockMin')?.classList.toggle('active', mode === 'min');

    if (mode === 'side' && sideSlot) {
      if (dock.parentElement !== sideSlot) sideSlot.appendChild(dock);
      dock.classList.add('dock-side');
      dock.style.left = '';
      dock.style.top = '';
      dock.style.width = '';
    } else if (mode === 'float') {
      if (dock.parentElement !== document.body) document.body.appendChild(dock);
      dock.classList.add('dock-float');
      dock.style.left = refineDockPrefs.left || 'calc(50% - 270px)';
      dock.style.top = refineDockPrefs.top || 'auto';
      if (!refineDockPrefs.top) dock.style.bottom = '24px';
      else dock.style.bottom = 'auto';
      if (refineDockPrefs.width) dock.style.width = refineDockPrefs.width;
    } else {
      const bottomRow = overlayBottom.querySelector('.viewport-bottom-row');
      if (dock.parentElement !== overlayBottom) {
        if (bottomRow) overlayBottom.insertBefore(dock, bottomRow);
        else overlayBottom.appendChild(dock);
      }
      dock.classList.add('compact');
      dock.style.left = '';
      dock.style.top = '';
      dock.style.bottom = '';
      dock.style.width = '';
    }

    const expBody = document.getElementById('refinementExpandBody');
    const expBtn = document.getElementById('btnToggleRefineExpand');
    const showExpand = refineExpanded || mode === 'side';
    if (expBody) expBody.style.display = showExpand ? 'flex' : 'none';
    if (expBtn) expBtn.textContent = showExpand ? '▾' : '▴';
  }

  function renderRefinementDock() {
    const dock = document.getElementById('refinementDockCard');
    if (!dock) return;
    const en = isEn();

    applyRefinementDockPlacement();

    const chipsEl = document.getElementById('refineQuickChips');
    if (chipsEl) {
      chipsEl.innerHTML = QUICK_REFINE_CHIPS.map(c =>
        `<button type="button" class="refine-chip" data-chip-id="${esc(c.id)}">${esc(en ? c.en : c.pl)}</button>`
      ).join('');
      chipsEl.querySelectorAll('.refine-chip').forEach(btn => {
        btn.addEventListener('click', () => {
          const found = QUICK_REFINE_CHIPS.find(x => x.id === btn.dataset.chipId);
          const inp = document.getElementById('refinePromptInput');
          if (found && inp) {
            const txt = en ? found.text_en : found.text_pl;
            inp.value = inp.value.trim() ? `${inp.value.trim()}; ${txt}` : txt;
            inp.focus();
          }
        });
      });
    }

    const verBadge = document.getElementById('refineActiveVersionBadge');
    if (verBadge) {
      verBadge.textContent = currentVersionId || (en ? 'active' : 'model');
    }

    const timelineEl = document.getElementById('versionTimelineBar');
    if (timelineEl) {
      if (!versions.length) {
        timelineEl.innerHTML = `<span class="muted-note">${en ? 'Versions (v1 → v2...) appear here after generation.' : 'Oś wersji (v1 → v2...) pojawi się po wygenerowaniu modelu.'}</span>`;
      } else {
        timelineEl.innerHTML = versions.map(v => {
          const active = v.version_id === currentVersionId;
          const sf = v.metrics?.safety_factor != null ? `SF ${Number(v.metrics.safety_factor).toFixed(1)}` : '';
          return `<button type="button" class="ver-pill ${active ? 'active' : ''}" data-vid="${esc(v.version_id)}" title="${esc(v.prompt || '')}">
            <strong>${esc(v.version_id)}</strong>
            ${v.parent_version_id ? `<span class="ver-parent">←${esc(v.parent_version_id)}</span>` : ''}
            ${sf ? `<span class="ver-sf">${esc(sf)}</span>` : ''}
          </button>`;
        }).join('');
        timelineEl.querySelectorAll('.ver-pill').forEach(btn => {
          btn.addEventListener('click', () => selectVersion(btn.dataset.vid));
        });
      }
    }

    const btnRevert = document.getElementById('btnRevertVersion');
    const btnBranch = document.getElementById('btnBranchVersion');
    const btnCompare = document.getElementById('btnCompareVersions');
    const curVer = versions.find(v => v.version_id === currentVersionId);
    if (btnRevert) btnRevert.disabled = !(curVer && curVer.parent_version_id);
    if (btnBranch) btnBranch.disabled = !curVer;
    if (btnCompare) btnCompare.disabled = versions.length < 2;

    renderDiffBox(lastDiff);
  }

  function renderDiffBox(diffObj) {
    const box = document.getElementById('refinementDiffBox');
    if (!box) return;
    if (!diffObj || (!diffObj.param_changes?.length && !diffObj.strategy_weight_changes?.length && !diffObj.metric_changes?.length)) {
      box.style.display = 'none';
      return;
    }
    const en = isEn();
    box.style.display = 'flex';
    const summary = en ? (diffObj.summary_en || 'Changes applied') : (diffObj.summary_pl || 'Zastosowane zmiany');
    const items = [];
    for (const sc of (diffObj.strategy_weight_changes || [])) {
      const meta = strategyCatalog[sc.strategy] || DEFAULT_STRATEGY_META[sc.strategy] || { label_pl: sc.strategy, label_en: sc.strategy };
      const lbl = en ? meta.label_en : meta.label_pl;
      const sign = sc.delta >= 0 ? '+' : '';
      items.push(`<span class="diff-pill diff-strat">${esc(lbl)}: ${Math.round(sc.old * 100)}% → ${Math.round(sc.new * 100)}% (${sign}${Math.round(sc.delta * 100)}%)</span>`);
    }
    for (const pc of (diffObj.param_changes || []).slice(0, 8)) {
      const oldS = Array.isArray(pc.old) ? pc.old.join(',') : String(pc.old);
      const newS = Array.isArray(pc.new) ? pc.new.join(',') : String(pc.new);
      items.push(`<span class="diff-pill diff-param"><strong>${esc(pc.field)}</strong>: ${esc(oldS)} → ${esc(newS)}</span>`);
    }
    for (const mc of (diffObj.metric_changes || []).slice(0, 4)) {
      const sign = mc.delta >= 0 ? '+' : '';
      items.push(`<span class="diff-pill diff-metric">${esc(mc.metric)}: ${esc(mc.old)} → ${esc(mc.new)} (${sign}${esc(mc.delta)})</span>`);
    }
    box.innerHTML = `<div class="diff-header">📊 ${esc(summary)}</div><div class="diff-pills-wrap">${items.join('')}</div>`;
  }

  async function previewAutoPlan() {
    const promptEl = document.getElementById('aiPromptInput');
    const prompt = promptEl?.value.trim() || '';
    if (!prompt) return;
    const provider = getActiveProvider ? getActiveProvider() : 'heuristic_bionic';
    const model_name = getActiveModel ? getActiveModel() : null;
    setStatusPill('aiDecisionsStatusPill', isEn() ? 'Analyzing...' : 'Analizuję...');
    try {
      const resp = await apiFetch('/api/ai/auto_plan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt,
          provider,
          model_name,
          manual_overrides: manualOverrides,
          lang: isEn() ? 'en' : 'pl',
        }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (data.strategy_catalog) strategyCatalog = { ...DEFAULT_STRATEGY_META, ...data.strategy_catalog };
      currentAutoPlan = data.auto_plan;
      generationStages = data.generation_stages || [];
      setStatusPill('aiDecisionsStatusPill', isEn() ? 'AI Ready' : 'AI Gotowe');
      renderDecisionsCard(currentAutoPlan);
      renderGenerationStages(generationStages);
      if (wizardMode && wizardStep === 1) {
        wizardStep = 2;
        renderModeControls();
      }
    } catch (err) {
      setStatusPill('aiDecisionsStatusPill', isEn() ? 'Fallback' : 'Tryb lokalny');
      showToast?.(err.message || 'Auto-plan failed');
    }
  }

  async function runAutoGenerate() {
    const promptEl = document.getElementById('aiPromptInput');
    const prompt = promptEl?.value.trim() || '';
    if (!prompt) {
      alert(isEn() ? 'Enter a main prompt describing what you want to create.' : 'Wpisz główny prompt opisujący, co chcesz stworzyć.');
      return;
    }
    const provider = getActiveProvider ? getActiveProvider() : 'heuristic_bionic';
    const model_name = getActiveModel ? getActiveModel() : null;

    generationStages = [
      { id: 'analyze_word', label_pl: 'Analiza słowa', label_en: 'Analyzing prompt', status: 'active' },
      { id: 'autofusion_strategies', label_pl: 'Dobór i autofuzja strategii natury', label_en: 'Nature strategy autofusion', status: 'pending' },
      { id: 'compute_params', label_pl: 'Obliczenie parametrów', label_en: 'Computing parameters', status: 'pending' },
      { id: 'build_geometry', label_pl: 'Budowa geometrii', label_en: 'Building 3D geometry', status: 'pending' },
    ];
    renderGenerationStages(generationStages);
    showLoading(isEn() ? 'Creating from prompt (Auto-Director)...' : 'Stwarzanie ze słowa (Auto-Reżyser)...');

    try {
      const resp = await apiFetch('/api/ai/auto_generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt,
          provider,
          model_name,
          manual_overrides: manualOverrides,
          auto_plan: currentAutoPlan,
          reference_ids: getSelectedRefIds ? getSelectedRefIds() : [],
          stop_at_stage: 4,
          lang: isEn() ? 'en' : 'pl',
        }),
      });
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.detail || `HTTP ${resp.status}`);
      }
      const data = await resp.json();
      if (data.auto_plan) currentAutoPlan = data.auto_plan;
      if (data.generation_stages) generationStages = data.generation_stages;
      lastDiff = data.version_entry?.diff_from_parent || null;
      applyStateToUI(data, true);
      if (wizardMode) {
        wizardStep = 3;
        renderModeControls();
      }
      const refineEl = document.getElementById('refinePromptInput');
      if (refineEl) refineEl.placeholder = isEn() ? 'Describe a targeted refinement for this model...' : 'Opisz celowaną poprawkę dla tego modelu (np. więcej matematyki, wygładź przejścia)...';
    } catch (err) {
      alert(err.message || 'Generation error');
    } finally {
      hideLoading();
    }
  }

  async function runTargetedRefinement() {
    const inp = document.getElementById('refinePromptInput');
    const refine_prompt = inp?.value.trim() || '';
    if (!refine_prompt) {
      alert(isEn() ? 'Describe what you want to refine in the current model.' : 'Opisz, co chcesz poprawić w bieżącym modelu.');
      return;
    }
    const provider = getActiveProvider ? getActiveProvider() : 'heuristic_bionic';
    const model_name = getActiveModel ? getActiveModel() : null;
    showLoading(isEn() ? 'Applying targeted refinement...' : 'Wprowadzanie celowanej poprawki...');
    try {
      const resp = await apiFetch('/api/ai/refine_model', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          refine_prompt,
          provider,
          model_name,
          base_version_id: currentVersionId,
          manual_overrides: manualOverrides,
          stop_at_stage: 4,
          lang: isEn() ? 'en' : 'pl',
        }),
      });
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.detail || `HTTP ${resp.status}`);
      }
      const data = await resp.json();
      lastDiff = data.diff || data.version_entry?.diff_from_parent || null;
      if (lastDiff) refineExpanded = true;
      if (data.generation_stages) generationStages = data.generation_stages;
      applyStateToUI(data, false);
      if (inp) inp.value = '';
    } catch (err) {
      alert(err.message || 'Refinement error');
    } finally {
      hideLoading();
    }
  }

  async function selectVersion(versionId) {
    if (!versionId) return;
    showLoading(isEn() ? `Restoring ${versionId}...` : `Przywracanie wersji ${versionId}...`);
    try {
      const resp = await apiFetch(`/api/versions/${encodeURIComponent(versionId)}/select`, { method: 'POST' });
      if (resp.ok) {
        const data = await resp.json();
        const verObj = (data.versions || []).find(v => v.version_id === versionId);
        lastDiff = verObj?.diff_from_parent || null;
        applyStateToUI(data, false);
      }
    } finally {
      hideLoading();
    }
  }

  async function revertToParent() {
    const curVer = versions.find(v => v.version_id === currentVersionId);
    if (curVer?.parent_version_id) {
      await selectVersion(curVer.parent_version_id);
    }
  }

  async function branchFromCurrent() {
    if (!currentVersionId) return;
    showLoading(isEn() ? `Branching from ${currentVersionId}...` : `Rozgałęzianie z ${currentVersionId}...`);
    try {
      const resp = await apiFetch(`/api/versions/${encodeURIComponent(currentVersionId)}/branch`, { method: 'POST' });
      if (resp.ok) {
        const data = await resp.json();
        lastDiff = data.version_entry?.diff_from_parent || null;
        applyStateToUI(data, false);
      }
    } finally {
      hideLoading();
    }
  }

  async function compareLatestVersions() {
    if (versions.length < 2) return;
    const curIdx = versions.findIndex(v => v.version_id === currentVersionId);
    const toVer = versions[curIdx >= 0 ? curIdx : versions.length - 1];
    const fromId = toVer.parent_version_id || versions[Math.max(0, (curIdx >= 0 ? curIdx : versions.length - 1) - 1)].version_id;
    const resp = await apiFetch(`/api/versions/compare?from_version=${encodeURIComponent(fromId)}&to_version=${encodeURIComponent(toVer.version_id)}`);
    if (resp.ok) {
      const data = await resp.json();
      lastDiff = data.diff;
      refineExpanded = true;
      applyRefinementDockPlacement();
      renderDiffBox(lastDiff);
    }
  }

  async function saveCurrentRecipe() {
    const en = isEn();
    const defaultName = (document.getElementById('aiPromptInput')?.value || '').trim().slice(0, 36) || (en ? 'My Bionic Fusion' : 'Moja fuzja bioniczna');
    const name = window.prompt(en ? 'Recipe name:' : 'Nazwa receptury / fuzji:', defaultName);
    if (!name || !name.trim()) return;
    const resp = await apiFetch('/api/recipes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: name.trim(),
        prompt: document.getElementById('aiPromptInput')?.value.trim() || '',
        strategy_weights: currentAutoPlan?.strategy_weights || undefined,
        params: currentAutoPlan?.params || undefined,
      }),
    });
    if (resp.ok) {
      const data = await resp.json();
      savedRecipes = data.recipes || [];
      renderSeedsAndRecipes();
      showToast?.(en ? '💾 Recipe saved!' : '💾 Receptura zapisana!');
    }
  }

  function startFreshProjectPrompt() {
    manualOverrides = {};
    currentAutoPlan = null;
    lastDiff = null;
    if (wizardMode) {
      wizardStep = 1;
      renderModeControls();
    }
    const promptEl = document.getElementById('aiPromptInput');
    if (promptEl) {
      promptEl.value = '';
      promptEl.focus();
      promptEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }

  function wireDomEvents() {
    document.getElementById('chkAutoDirectorMode')?.addEventListener('change', (e) => {
      autoMode = Boolean(e.target.checked);
      renderModeControls();
      setTimeout(() => window.dispatchEvent(new Event('resize')), 60);
    });

    document.getElementById('btnModeAutoApi')?.addEventListener('click', () => {
      aiWorkflowMode = 'auto_api';
      renderModeControls();
    });

    document.getElementById('btnModeWebChat')?.addEventListener('click', () => {
      aiWorkflowMode = 'webchat';
      renderModeControls();
    });

    document.getElementById('btnToggleStepperBar')?.addEventListener('click', () => {
      stepperPinnedOpen = !document.body.classList.contains('compact-stepper') ? false : true;
      renderModeControls();
      setTimeout(() => window.dispatchEvent(new Event('resize')), 60);
    });

    document.getElementById('btnToggleWizardMode')?.addEventListener('click', () => {
      wizardMode = !wizardMode;
      renderModeControls();
    });

    // Refinement dock controls: expand, bottom, side, float, minimize, and restore pill
    document.getElementById('btnToggleRefineExpand')?.addEventListener('click', () => {
      refineExpanded = !refineExpanded;
      applyRefinementDockPlacement();
    });
    document.getElementById('btnRefDockBottom')?.addEventListener('click', () => {
      refineDockPrefs.mode = 'bottom';
      saveDockPrefs();
      applyRefinementDockPlacement();
    });
    document.getElementById('btnRefDockSide')?.addEventListener('click', () => {
      refineDockPrefs.mode = 'side';
      saveDockPrefs();
      applyRefinementDockPlacement();
    });
    document.getElementById('btnRefDockFloat')?.addEventListener('click', () => {
      refineDockPrefs.mode = 'float';
      saveDockPrefs();
      applyRefinementDockPlacement();
    });
    document.getElementById('btnRefDockMin')?.addEventListener('click', () => {
      refineDockPrefs.mode = 'min';
      saveDockPrefs();
      applyRefinementDockPlacement();
    });
    document.getElementById('btnShowRefinementPill')?.addEventListener('click', () => {
      refineDockPrefs.mode = 'bottom';
      saveDockPrefs();
      applyRefinementDockPlacement();
      document.getElementById('refinePromptInput')?.focus();
    });

    // Dragging support for floating Refinement Dock
    const dragHandle = document.getElementById('refinementDockDragHandle');
    const dockCard = document.getElementById('refinementDockCard');
    if (dragHandle && dockCard) {
      let dragging = false;
      let startX = 0;
      let startY = 0;
      let startLeft = 0;
      let startTop = 0;
      dragHandle.addEventListener('mousedown', (e) => {
        if (refineDockPrefs.mode !== 'float') return;
        if (e.target.closest('button, input, select, textarea')) return;
        dragging = true;
        const rect = dockCard.getBoundingClientRect();
        startX = e.clientX;
        startY = e.clientY;
        startLeft = rect.left;
        startTop = rect.top;
        dockCard.style.bottom = 'auto';
        e.preventDefault();
      });
      window.addEventListener('mousemove', (e) => {
        if (!dragging) return;
        const nx = Math.max(8, Math.min(window.innerWidth - 180, startLeft + (e.clientX - startX)));
        const ny = Math.max(8, Math.min(window.innerHeight - 70, startTop + (e.clientY - startY)));
        dockCard.style.left = `${nx}px`;
        dockCard.style.top = `${ny}px`;
      });
      window.addEventListener('mouseup', () => {
        if (!dragging) return;
        dragging = false;
        refineDockPrefs.left = dockCard.style.left;
        refineDockPrefs.top = dockCard.style.top;
        refineDockPrefs.width = dockCard.style.width || null;
        saveDockPrefs();
      });
    }

    // Unified Web Chat Mode handlers
    document.getElementById('btnWcTypeNew3d')?.addEventListener('click', () => {
      wcTaskType = 'new_3d';
      renderWebChatControls();
    });
    document.getElementById('btnWcTypeRefine3d')?.addEventListener('click', () => {
      wcTaskType = 'refine_3d';
      renderWebChatControls();
    });
    document.getElementById('btnWcTypeImage')?.addEventListener('click', () => {
      wcTaskType = 'image_2d';
      renderWebChatControls();
    });
    document.getElementById('btnWcImgConcept')?.addEventListener('click', () => {
      chatImgMode = 'concept';
      renderWebChatControls();
    });
    document.getElementById('btnWcImgRender3d')?.addEventListener('click', () => {
      chatImgMode = 'render_3d';
      renderWebChatControls();
    });
    document.getElementById('btnWcCopy3dPng')?.addEventListener('click', copy3dPngToClipboard);
    document.getElementById('btnWcDownload3dPng')?.addEventListener('click', download3dPngSnapshot);
    document.getElementById('btnWebChatCopyPacket')?.addEventListener('click', () => copyUnifiedWebChatPacket(null));
    document.getElementById('btnWcOpenChatGpt')?.addEventListener('click', () => copyUnifiedWebChatPacket('chatgpt'));
    document.getElementById('btnWcOpenGemini')?.addEventListener('click', () => copyUnifiedWebChatPacket('gemini'));
    document.getElementById('btnWcOpenGrok')?.addEventListener('click', () => copyUnifiedWebChatPacket('grok'));

    const wcFileInp = document.getElementById('webChatFileInput');
    const wcTextInp = document.getElementById('webChatUniversalInput');
    document.getElementById('btnWebChatPickFile')?.addEventListener('click', () => wcFileInp?.click());
    wcFileInp?.addEventListener('change', () => {
      const f = wcFileInp.files?.[0];
      if (f) handleUnifiedWebChatImageFile(f);
    });
    wcTextInp?.addEventListener('paste', (e) => {
      const items = e.clipboardData?.items || [];
      for (const it of items) {
        if (it.type && it.type.startsWith('image/')) {
          const f = it.getAsFile();
          if (f) {
            e.preventDefault();
            handleUnifiedWebChatImageFile(f);
            break;
          }
        }
      }
    });
    document.getElementById('btnWebChatApplyReply')?.addEventListener('click', applyUnifiedWebChatReply);

    document.querySelectorAll('.wiz-step-pill').forEach(btn => {
      btn.addEventListener('click', () => {
        wizardStep = Number(btn.dataset.step || 1);
        renderModeControls();
      });
    });

    document.getElementById('btnPreviewAutoPlan')?.addEventListener('click', previewAutoPlan);
    document.getElementById('btnAutoGenerate')?.addEventListener('click', runAutoGenerate);
    document.getElementById('btnCardAutoGenerate')?.addEventListener('click', runAutoGenerate);
    document.getElementById('btnSaveRecipe')?.addEventListener('click', saveCurrentRecipe);
    document.getElementById('btnApplyRefinement')?.addEventListener('click', runTargetedRefinement);
    document.getElementById('btnRevertVersion')?.addEventListener('click', revertToParent);
    document.getElementById('btnBranchVersion')?.addEventListener('click', branchFromCurrent);
    document.getElementById('btnCompareVersions')?.addEventListener('click', compareLatestVersions);
    document.getElementById('btnRefineStartNew')?.addEventListener('click', startFreshProjectPrompt);

    document.getElementById('btnResetAutoOverrides')?.addEventListener('click', () => {
      manualOverrides = {};
      previewAutoPlan();
    });

    document.getElementById('ovMaterialSelect')?.addEventListener('change', (e) => {
      manualOverrides.material = e.target.value;
      const activePlan = ensureEditablePlan();
      activePlan.params.material = e.target.value;
      activePlan.manual_keys = Array.from(new Set([...(activePlan.manual_keys || []), 'material']));
      renderDecisionsCard(currentAutoPlan);
    });

    document.getElementById('ovScopeSelect')?.addEventListener('change', (e) => {
      manualOverrides.design_scope = e.target.value;
      const activePlan = ensureEditablePlan();
      activePlan.params.design_scope = e.target.value;
      activePlan.manual_keys = Array.from(new Set([...(activePlan.manual_keys || []), 'design_scope']));
      renderDecisionsCard(currentAutoPlan);
    });

    document.getElementById('ovFlairRange')?.addEventListener('input', (e) => {
      const val = Number(e.target.value);
      manualOverrides.bionic_flair = val;
      const activePlan = ensureEditablePlan();
      activePlan.params.bionic_flair = val;
      activePlan.manual_keys = Array.from(new Set([...(activePlan.manual_keys || []), 'bionic_flair']));
      renderDecisionsCard(currentAutoPlan);
    });

    document.getElementById('ovSfRange')?.addEventListener('input', (e) => {
      const val = Number(e.target.value);
      manualOverrides.target_safety_factor = val;
      const activePlan = ensureEditablePlan();
      activePlan.params.target_safety_factor = val;
      activePlan.manual_keys = Array.from(new Set([...(activePlan.manual_keys || []), 'target_safety_factor']));
      renderDecisionsCard(currentAutoPlan);
    });

    document.getElementById('aiPromptInput')?.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        if (autoMode) runAutoGenerate();
        else window.generateWithAI?.(false);
      }
    });

    document.getElementById('refinePromptInput')?.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        runTargetedRefinement();
      }
    });

    document.getElementById('btnChatImgModeConcept')?.addEventListener('click', () => {
      chatImgMode = 'concept';
      refreshChatImagePrompt();
    });
    document.getElementById('btnChatImgModeRender3d')?.addEventListener('click', () => {
      chatImgMode = 'render_3d';
      refreshChatImagePrompt();
    });
    document.getElementById('chatImgAspectSelect')?.addEventListener('change', refreshChatImagePrompt);
    document.getElementById('btnCopyChatImagePrompt')?.addEventListener('click', () => copyChatImagePromptText(true));
    document.getElementById('btnOpenChatGptImg')?.addEventListener('click', () => openWebChatWithPrompt('chatgpt'));
    document.getElementById('btnOpenGeminiImg')?.addEventListener('click', () => openWebChatWithPrompt('gemini'));
    document.getElementById('btnOpenGrokImg')?.addEventListener('click', () => openWebChatWithPrompt('grok'));
    document.getElementById('btnCopy3dPngToClipboard')?.addEventListener('click', copy3dPngToClipboard);
    document.getElementById('btnDownload3dPng')?.addEventListener('click', download3dPngSnapshot);

    const importZone = document.getElementById('chatImgImportZone');
    const fileInput = document.getElementById('chatImgFileInput');
    if (importZone && fileInput) {
      importZone.addEventListener('click', (e) => {
        if (e.target.closest('button')) return;
        fileInput.click();
      });
      importZone.addEventListener('dragover', (e) => {
        e.preventDefault();
      });
      importZone.addEventListener('drop', (e) => {
        e.preventDefault();
        const f = e.dataTransfer?.files?.[0];
        if (f) handleImportedChatImageFile(f);
      });
      fileInput.addEventListener('change', () => {
        const f = fileInput.files?.[0];
        if (f) handleImportedChatImageFile(f);
      });
      importZone.addEventListener('paste', (e) => {
        const items = e.clipboardData?.items || [];
        for (const it of items) {
          if (it.type && it.type.startsWith('image/')) {
            const f = it.getAsFile();
            if (f) {
              e.preventDefault();
              handleImportedChatImageFile(f);
              break;
            }
          }
        }
      });
    }
    document.getElementById('btnUseImportedImgFor3d')?.addEventListener('click', async () => {
      closeChatImageModal();
      await runAutoGenerate();
    });
  }

  function renderChatImageStyleChips() {
    const chipsWrap = document.getElementById('chatImgStyleChips');
    if (!chipsWrap) return;
    const en = isEn();
    chipsWrap.innerHTML = Object.entries(chatImgStylesCatalog).map(([sid, meta]) => {
      const lbl = en ? (meta.label_en || sid) : (meta.label_pl || sid);
      return `<button type="button" class="chat-img-style-chip ${sid === chatImgStyle ? 'active' : ''}" data-style-id="${esc(sid)}">${esc(lbl)}</button>`;
    }).join('');
    chipsWrap.querySelectorAll('.chat-img-style-chip').forEach(btn => {
      btn.addEventListener('click', () => {
        chatImgStyle = btn.dataset.styleId || 'studio_pbr';
        refreshChatImagePrompt();
      });
    });
  }

  async function refreshChatImagePrompt() {
    const en = isEn();
    document.getElementById('btnChatImgModeConcept')?.classList.toggle('active', chatImgMode === 'concept');
    document.getElementById('btnChatImgModeRender3d')?.classList.toggle('active', chatImgMode === 'render_3d');
    const tools3d = document.getElementById('chatImg3dTools');
    if (tools3d) tools3d.style.display = chatImgMode === 'render_3d' ? 'flex' : 'none';
    renderChatImageStyleChips();

    const prompt = document.getElementById('aiPromptInput')?.value.trim() || '';
    const aspect_ratio = document.getElementById('chatImgAspectSelect')?.value || '16:9';
    try {
      const resp = await apiFetch('/api/ai/chat_image_prompt', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt,
          mode: chatImgMode,
          style: chatImgStyle,
          aspect_ratio,
          include_current_spec: true,
          lang: en ? 'en' : 'pl',
        }),
      });
      if (resp.ok) {
        const data = await resp.json();
        if (data.styles) chatImgStylesCatalog = data.styles;
        if (data.chat_targets) {
          Object.entries(data.chat_targets).forEach(([k, v]) => {
            if (v?.url) chatTargets[k] = v.url;
          });
        }
        renderChatImageStyleChips();
        const box = document.getElementById('chatImagePromptBox');
        if (box) box.value = data.prompt_text || '';
        const instr = document.getElementById('chatImgInstructions');
        if (instr) instr.textContent = data.instructions || '';
      }
    } catch (_e) {}
  }

  async function copyChatImagePromptText(notify = true) {
    const box = document.getElementById('chatImagePromptBox');
    const txt = box?.value || '';
    if (!txt) return;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(txt);
      } else {
        box.select();
        document.execCommand('copy');
      }
      if (notify) showToast?.(isEn() ? '📋 Image prompt copied!' : '📋 Prompt obrazu skopiowany!');
    } catch (_e) {}
  }

  async function openWebChatWithPrompt(targetKey) {
    await copyChatImagePromptText(true);
    const url = chatTargets[targetKey] || 'https://chatgpt.com/';
    window.open(url, '_blank', 'noopener');
  }

  async function copy3dPngToClipboard() {
    const dataUrl = captureViewportPngDataUrl ? captureViewportPngDataUrl() : null;
    if (!dataUrl) {
      showToast?.(isEn() ? 'No 3D image available yet.' : 'Brak widoku 3D do skopiowania.');
      return;
    }
    try {
      const blob = await (await fetch(dataUrl)).blob();
      if (navigator.clipboard && window.ClipboardItem) {
        await navigator.clipboard.write([new window.ClipboardItem({ 'image/png': blob })]);
        showToast?.(isEn() ? '📋 3D PNG copied! Paste in chat (Ctrl+V).' : '📋 Obraz 3D skopiowany! Wklej w czacie (Ctrl+V).');
        return;
      }
    } catch (_e) {}
    download3dPngSnapshot();
  }

  function download3dPngSnapshot() {
    const dataUrl = captureViewportPngDataUrl ? captureViewportPngDataUrl() : null;
    if (!dataUrl) return;
    const a = document.createElement('a');
    a.href = dataUrl;
    a.download = `biotop_${currentVersionId || 'model'}_3d.png`;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  async function handleImportedChatImageFile(file) {
    if (!file) return;
    const prevWrap = document.getElementById('chatImgImportedPreviewWrap');
    const prevImg = document.getElementById('chatImgImportedPreview');
    const prevName = document.getElementById('chatImgImportedName');
    const reader = new FileReader();
    reader.onload = () => {
      if (prevImg) prevImg.src = reader.result;
      if (prevWrap) prevWrap.style.display = 'flex';
      if (prevName) prevName.textContent = file.name || 'chat-image.png';
    };
    reader.readAsDataURL(file);
    if (typeof uploadReferenceFile === 'function') {
      await uploadReferenceFile(file);
      showToast?.(isEn() ? '✅ Image attached as 3D reference!' : '✅ Obraz dodany jako referencja 3D!');
    }
  }

  async function copyUnifiedWebChatPacket(openTargetKey = null) {
    const en = isEn();
    const prompt = document.getElementById('aiPromptInput')?.value.trim() || '';
    let textToCopy = '';
    if (wcTaskType === 'image_2d') {
      const resp = await apiFetch('/api/ai/chat_image_prompt', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt,
          mode: chatImgMode,
          style: chatImgStyle,
          aspect_ratio: '16:9',
          include_current_spec: true,
          lang: en ? 'en' : 'pl',
        }),
      });
      if (resp.ok) {
        const d = await resp.json();
        textToCopy = d.prompt_text || '';
      }
    } else {
      const isRef = wcTaskType === 'refine_3d';
      const resp = await apiFetch('/api/subscription_packet', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt: prompt || (isRef ? 'Popraw aktualny model zachowując geometrię i proporcje.' : 'Zaprojektuj bioniczny obiekt 3D'),
          refine: isRef,
          effort: 'high',
          max_iterations: 1,
          reference_ids: getSelectedRefIds ? getSelectedRefIds() : [],
        }),
      });
      if (resp.ok) {
        const d = await resp.json();
        textToCopy = d.prompt_packet || '';
      }
    }
    if (textToCopy) {
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(textToCopy);
        }
      } catch (_e) {}
      showToast?.(en ? '📋 Web Chat packet copied!' : '📋 Pakiet dla czatu AI skopiowany!');
    }
    if (openTargetKey) {
      window.open(chatTargets[openTargetKey] || 'https://chatgpt.com/', '_blank', 'noopener');
    }
  }

  async function handleUnifiedWebChatImageFile(file) {
    if (!file) return;
    const prevWrap = document.getElementById('webChatImgPreviewWrap');
    const prevImg = document.getElementById('webChatImgPreview');
    const reader = new FileReader();
    reader.onload = () => {
      if (prevImg) prevImg.src = reader.result;
      if (prevWrap) prevWrap.style.display = 'flex';
    };
    reader.readAsDataURL(file);
    if (typeof uploadReferenceFile === 'function') {
      await uploadReferenceFile(file);
      showToast?.(isEn() ? '✅ Image attached as 3D reference!' : '✅ Obraz z czatu dodany jako referencja 3D!');
    }
  }

  async function applyUnifiedWebChatReply() {
    const en = isEn();
    const txt = document.getElementById('webChatUniversalInput')?.value.trim() || '';
    if (!txt) {
      const refs = getSelectedRefIds ? getSelectedRefIds() : [];
      if (refs.length > 0) {
        await runAutoGenerate();
        return;
      }
      alert(en ? 'Paste JSON or an image from your AI chat first.' : 'Najpierw wklej odpowiedź JSON lub obrazek z czatu AI.');
      return;
    }
    const isRef = wcTaskType === 'refine_3d';
    showLoading(en ? 'Building 3D model from Web Chat reply...' : 'Budowanie modelu 3D z odpowiedzi Czatu AI...');
    try {
      const resp = await apiFetch('/api/import_subscription_json', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          json_text: txt,
          stop_at_stage: 4,
          provider_label: isRef ? 'Web Chat (Refinement)' : 'Web Chat (JSON)',
          as_refinement: isRef,
          prompt_note: document.getElementById('aiPromptInput')?.value.trim() || '',
        }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${resp.status}`);
      }
      const data = await resp.json();
      if (data.diff) {
        lastDiff = data.diff;
        refineExpanded = true;
      }
      applyStateToUI(data, !isRef);
      document.getElementById('webChatUniversalInput').value = '';
    } catch (err) {
      alert(err.message || 'JSON import error');
    } finally {
      hideLoading();
    }
  }

  function openChatImageModal(initialMode = 'concept') {
    chatImgMode = initialMode === 'render_3d' ? 'render_3d' : 'concept';
    const modal = document.getElementById('chatImageModal');
    if (modal) modal.style.display = 'flex';
    refreshChatImagePrompt();
  }

  function closeChatImageModal() {
    const modal = document.getElementById('chatImageModal');
    if (modal) modal.style.display = 'none';
  }

  window.openChatImageModal = openChatImageModal;
  window.closeChatImageModal = closeChatImageModal;

  async function loadRecipesAndSeeds() {
    try {
      const resp = await apiFetch('/api/recipes');
      if (resp.ok) {
        const data = await resp.json();
        seeds = data.seeds || [];
        savedRecipes = data.recipes || [];
        if (data.strategy_catalog) strategyCatalog = { ...DEFAULT_STRATEGY_META, ...data.strategy_catalog };
        renderSeedsAndRecipes();
      }
    } catch (_e) {}
  }

  function syncFromState(data) {
    if (!data) return;
    if (Array.isArray(data.versions)) versions = data.versions;
    if (data.current_version_id !== undefined) currentVersionId = data.current_version_id;
    if (Object.prototype.hasOwnProperty.call(data, 'last_auto_plan')) {
      currentAutoPlan = data.last_auto_plan || null;
    }
    if (Array.isArray(data.generation_stages) && data.generation_stages.length) {
      generationStages = data.generation_stages;
    }
    const ovMat = document.getElementById('ovMaterialSelect');
    if (ovMat && data.materials && ovMat.options.length === 0) {
      Object.entries(data.materials).forEach(([id, m]) => {
        const opt = document.createElement('option');
        opt.value = id;
        opt.textContent = m.name || id;
        ovMat.appendChild(opt);
      });
    }
    setStatusPill('aiDecisionsStatusPill', currentAutoPlan ? 'Auto' : (isEn() ? 'Current' : 'Bieżące'));
    renderModeControls();
    renderDecisionsCard(currentAutoPlan);
    renderGenerationStages(generationStages);
    renderRefinementDock();
  }

  function syncFromLiveControls() {
    currentAutoPlan = null;
    const liveSpec = window.getLiveStudioSpec ? window.getLiveStudioSpec() : null;
    setStatusPill('aiDecisionsStatusPill', isEn() ? 'Manual' : 'Ręczne');
    renderDecisionsCard(buildPlanFromCurrentSpec(liveSpec));
  }

  function refreshLanguage() {
    renderModeControls();
    renderDecisionsCard(currentAutoPlan);
    renderGenerationStages(generationStages);
    renderSeedsAndRecipes();
    renderRefinementDock();
  }

  wireDomEvents();
  loadRecipesAndSeeds();
  renderModeControls();
  renderRefinementDock();

  return {
    syncFromState,
    syncFromLiveControls,
    refreshLanguage,
    previewAutoPlan,
    runAutoGenerate,
    runTargetedRefinement,
    openChatImageModal,
    closeChatImageModal,
  };
}

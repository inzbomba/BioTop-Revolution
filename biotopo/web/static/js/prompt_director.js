// Prompt-First Auto-Director, 3-Step Wizard, Nature Strategy Autofusion, Refinement Dock, Version Timeline & Recipes

import { paramLabel } from './ai_copilot.js?v=20261231a';
import { added, changed, listHtml } from './plan_forces.js';
import { factorText, finalVerdict, massText, ownMass } from './status_texts.js';

/** What the server says about an error, in the language of the page; never an object or a bare code when there are words. */
function errorWords(detail, status) {
  const en = window.currentLang === 'en';
  if (Array.isArray(detail)) return detail.map((d) => d.msg || d.problem || '').filter(Boolean).join('; ') || `HTTP ${status}`;
  if (detail && typeof detail === 'object') return (en ? detail.en : detail.pl) || detail.message || `HTTP ${status}`;
  return detail || `HTTP ${status}`;
}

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

const WIZARD_BALANCE_PRESETS = {
  organic: { trabecular_bone: 0.55, plant_venation: 0.45 },
  hybrid: { trabecular_bone: 0.5, gyroid: 0.5 },
  math: { gyroid: 0.6, voronoi_truss: 0.4 },
  openwork: { voronoi_truss: 0.55, euplectella_glass: 0.45 },
};

const QUICK_PICKER_STRATEGIES = [
  'trabecular_bone',
  'plant_venation',
  'nautilus_spiral',
  'gyroid',
  'voronoi_truss',
  'schwarz_p',
  'honeycomb_diatom',
  'auxetic',
  'euplectella_glass',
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
    getPhysicsByHand,
  } = deps;

  const MODE = 'biotop_create_mode';                                  // 'own': the user's settings, 'auto': the AI picks them; remembered between visits
  let autoMode = (() => { try { return localStorage.getItem(MODE) !== 'own'; } catch (_e) { return true; } })();
  const keepMode = () => { try { localStorage.setItem(MODE, autoMode ? 'auto' : 'own'); } catch (_e) { /* works without memory too */ } };
  /** What the user set, for the server: in "My settings" everything on the tabs, else only what was pinned. */
  const wishes = () => (autoMode ? { manual_overrides: { ...manualOverrides, ...(getPhysicsByHand ? getPhysicsByHand() : {}) } } : { manual_overrides: window.getOwnSettings?.() || {}, own_settings: true });
  let wizardMode = false;
  try {
    wizardMode = localStorage.getItem('biotop_wizard_mode') === '1';
  } catch (_e) {}
  let wizardStep = 1; // 1 | 2 | 3
  let lastAutoPlannedPrompt = '';
  let lastStateData = null;
  let isAnalyzingPlan = false;
  let wizardStep3DockRequested = false;
  let aiWorkflowMode = 'auto_api'; // 'auto_api' | 'webchat'
  let wcTaskType = 'new_3d'; // 'new_3d' | 'refine_3d' | 'image_2d'
  let stepperPinnedOpen = false;
  let refineExpanded = false;
  let refineManuallyOpened = false;

  function hasActiveObject() {
    if (versions.length > 0) return true;
    const spec = lastStateData?.spec || window.getCurrentStudioSpec?.();
    if (!spec) return false;
    const zones = Array.isArray(spec.zones) ? spec.zones.length : 0;
    const strokes = Array.isArray(spec.strokes) ? spec.strokes.length : 0;
    return zones > 0 || strokes > 0 || Boolean(lastStateData?.stl_url);
  }
  let refineDockPrefs = { mode: window.innerWidth <= 640 ? 'min' : 'bottom', left: null, top: null, width: null };      // on a phone the open bar would cover the body
  try {
    const rawPrefs = localStorage.getItem('biotop_refine_dock_prefs');
    if (rawPrefs) refineDockPrefs = { ...refineDockPrefs, ...JSON.parse(rawPrefs) };
  } catch (_e) {}
  let manualOverrides = {};
  let currentAutoPlan = null;
  let forces = null; // {items, extra, checked, say, prompt, mine}: the list on the card; `mine`: not built yet, so a new state does not replace it
  let forcesOf = ''; // the project the list belongs to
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

  function refreshWizardMeta() {
    const en = isEn();
    const mainProv = document.getElementById('aiProviderSelect');
    const wizProv = document.getElementById('wizStep1ProviderSelect');
    if (mainProv && wizProv) {
      const sig = Array.from(mainProv.options).map(o => `${o.value}:${o.textContent}`).join('|');
      if (wizProv.dataset.provSig !== sig) {
        wizProv.dataset.provSig = sig;
        wizProv.innerHTML = '';
        Array.from(mainProv.options).forEach(o => {
          const opt = document.createElement('option');
          opt.value = o.value;
          opt.textContent = o.textContent;
          wizProv.appendChild(opt);
        });
      }
      if (mainProv.value) wizProv.value = mainProv.value;
    }

    const refBadge = document.getElementById('wizRefCountBadge');
    if (refBadge) {
      const cnt = getSelectedRefIds ? getSelectedRefIds().length : 0;
      refBadge.textContent = cnt > 0 ? `(${cnt})` : '';
    }
    const addRefBtn = document.getElementById('btnWizAddRef');
    if (addRefBtn) {
      const cnt = getSelectedRefIds ? getSelectedRefIds().length : 0;
      const lbl = en ? '📷 Reference' : '📷 Referencja';
      addRefBtn.innerHTML = `${lbl} <span id="wizRefCountBadge">${cnt > 0 ? `(${cnt})` : ''}</span>`;
    }
  }

  function renderModeControls() {
    const en = isEn();
    const autoChk = document.getElementById('chkAutoDirectorMode');
    if (autoChk) autoChk.checked = autoMode;
    document.getElementById('btnCreateModeAuto')?.classList.toggle('active', autoMode);
    document.getElementById('btnCreateModeManual')?.classList.toggle('active', !autoMode);
    const btnAuto = document.getElementById('btnCreateModeAuto');
    if (btnAuto) btnAuto.textContent = en ? '✨ AI Auto-Params' : '✨ AI Auto-Parametry';
    const btnMan = document.getElementById('btnCreateModeManual');
    if (btnMan) btnMan.textContent = en ? '🎛️ My Settings' : '🎛️ Moje Ustawienia';
    const btnWc = document.getElementById('btnModeWebChat');
    if (btnWc) btnWc.textContent = en ? '💬 Web AI Chat' : '💬 Zwykły Czat AI';

    const btnWiz = document.getElementById('btnToggleWizardMode');
    const wizBar = document.getElementById('wizardStepperWrap');
    if (btnWiz) {
      btnWiz.classList.toggle('active', wizardMode);
      btnWiz.textContent = wizardMode
        ? (en ? '⚙️ Expert View' : '⚙️ Widok Ekspercki')
        : (en ? '🧭 3-Step Wizard' : '🧭 Kreator 3-krokowy');
    }
    if (wizBar) {
      wizBar.style.display = wizardMode ? 'flex' : 'none';
      const stepLabels = en
        ? { 1: '1. Prompt', 2: '2. Strategies & AI', 3: '3. Model & Refine' }
        : { 1: '1. Słowo', 2: '2. Strategie & AI', 3: '3. Model & Poprawki' };
      wizBar.querySelectorAll('.wiz-step-pill').forEach(btn => {
        const st = Number(btn.dataset.step || 1);
        btn.classList.toggle('active', st === wizardStep);
        btn.classList.toggle('done', st < wizardStep);
        if (stepLabels[st]) btn.textContent = stepLabels[st];
      });
    }

    const tabAi = document.getElementById('tabAI');
    if (tabAi) {
      tabAi.classList.toggle('wizard-active', wizardMode);
      tabAi.classList.toggle('wizard-step-1', wizardMode && wizardStep === 1);
      tabAi.classList.toggle('wizard-step-2', wizardMode && wizardStep === 2);
      tabAi.classList.toggle('wizard-step-3', wizardMode && wizardStep === 3);
    }

    const subEl = document.getElementById('promptHeroSubtitle');
    if (subEl) {
      subEl.textContent = autoMode
        ? (en
          ? 'Describe the object or bio-math metaphor — AI automatically picks the nature strategy fusion and parameters (unless pinned below).'
          : 'Opisz obiekt, funkcję lub metaforę natury i matematyki — AI automatycznie dobierze autofuzję strategii oraz komplet parametrów.')
        : (en
          ? 'Manual Settings mode: AI creates 3D geometry strictly respecting your Physics, Morphology & Manufacturing tabs.'
          : 'Tryb Moich Ustawień: generator użyje dokładnie Twoich ustawień materiału, strategii, rdzenia i wymiarów z zakładek.');
    }

    const genBtn = document.getElementById('btnAutoGenerate');
    if (genBtn) {
      genBtn.classList.toggle('btn-primary', autoMode || wizardMode);
      genBtn.classList.toggle('btn-manual-create', !autoMode && !wizardMode);
      if (wizardMode) {
        genBtn.textContent = en ? '⚡ Quick 1-Click Generate' : '⚡ Generuj od razu (1-klik)';
      } else if (autoMode) {
        genBtn.innerHTML = en
          ? '✨ Create with AI (Auto-Params) <span class="kbd-hint">Ctrl+↵</span>'
          : '✨ Stwórz z AI (Auto-Parametry) <span class="kbd-hint">Ctrl+↵</span>';
      } else {
        genBtn.innerHTML = en
          ? '🎛️ Create with My Settings <span class="kbd-hint">Ctrl+↵</span>'
          : '🎛️ Stwórz z Moich Ustawień <span class="kbd-hint">Ctrl+↵</span>';
      }
    }

    const previewBtn = document.getElementById('btnPreviewAutoPlan');
    if (previewBtn) {
      previewBtn.textContent = autoMode
        ? (en ? '🧠 AI Decisions' : '🧠 Decyzje AI')
        : (en ? '🔄 Recalculate Current' : '🔄 Przelicz obecny');
    }
    renderCreateModeSummary();

    const isWc = aiWorkflowMode === 'webchat';
    const navBar = document.getElementById('wizardStepNavBar');
    if (navBar) {
      navBar.style.display = wizardMode ? 'flex' : 'none';
      const hintEl = document.getElementById('wizardStepHint');
      if (hintEl) {
        if (wizardStep === 1) {
          hintEl.textContent = en
            ? 'Step 1/3: Describe what you want to create, then review AI strategies or jump straight to 3D.'
            : 'Krok 1/3: Opisz co chcesz stworzyć, a następnie przejdź do doboru strategii AI.';
        } else if (wizardStep === 2) {
          hintEl.textContent = isWc
            ? (en ? 'Step 2/3: Tune strategies, then copy the enriched prompt into your web chat.' : 'Krok 2/3: Dopasuj strategie, a następnie skopiuj wzbogacony prompt do Czatu AI.')
            : (en ? 'Step 2/3: Tune nature strategies & key parameters, then build the 3D model.' : 'Krok 2/3: Dopasuj strategie natury i parametry, a potem zbuduj model 3D.');
        } else {
          hintEl.textContent = en
            ? 'Step 3/3: Inspect metrics & interior (X-Ray/CT), refine or export STL/STEP.'
            : 'Krok 3/3: Sprawdź metryki i wnętrze (RTG/CT), wprowadź poprawki lub eksportuj STL/STEP.';
        }
      }
      const btnPrev = document.getElementById('btnWizPrev');
      if (btnPrev) {
        btnPrev.style.display = wizardStep > 1 ? 'inline-flex' : 'none';
        btnPrev.textContent = wizardStep === 2
          ? (en ? '← 1. Prompt' : '← 1. Słowo')
          : (en ? '← 2. Strategies & AI' : '← 2. Strategie & AI');
      }
      const btnNext = document.getElementById('btnWizNext');
      if (btnNext) {
        btnNext.style.display = wizardStep < 3 ? 'inline-flex' : 'none';
        if (wizardStep === 1) {
          btnNext.textContent = en ? 'Next: Pick AI Strategies →' : 'Dalej: 2. Strategie & AI →';
        } else if (wizardStep === 2) {
          btnNext.textContent = isWc
            ? (en ? '📋 Copy Prompt with Strategies →' : '📋 Kopiuj prompt ze strategiami →')
            : (en ? '🚀 Build 3D Model →' : '🚀 Zbuduj model 3D →');
        }
      }
      const btnSkip3 = document.getElementById('btnWizSkipToStep3');
      if (btnSkip3) {
        const hasModel = hasActiveObject();
        btnSkip3.style.display = (wizardStep === 2 && !isWc && hasModel) ? 'inline-flex' : 'none';
        btnSkip3.textContent = en ? '3D View →' : 'Podgląd 3D →';
      }
    }

    const promptBanner = document.getElementById('wizStep2PromptBanner');
    const promptQuote = document.getElementById('wizStep2PromptQuote');
    const rawPrompt = document.getElementById('aiPromptInput')?.value.trim() || '';
    if (promptBanner && promptQuote) {
      const showBanner = wizardMode && wizardStep === 2 && rawPrompt.length > 0;
      promptBanner.style.display = showBanner ? 'flex' : 'none';
      if (showBanner) {
        promptQuote.textContent = rawPrompt.length > 72 ? `${rawPrompt.slice(0, 70)}…` : rawPrompt;
        promptQuote.title = rawPrompt;
      }
    }
    const loadingRow = document.getElementById('wizStep2LoadingRow');
    if (loadingRow) {
      loadingRow.style.display = (wizardMode && wizardStep === 2 && isAnalyzingPlan) ? 'block' : 'none';
      loadingRow.textContent = en
        ? '⏳ Analyzing prompt and selecting nature strategies...'
        : '⏳ Analizuję prompt i dobieram strategie natury...';
    }

    const step3Card = document.getElementById('wizardStep3Card');
    if (step3Card) {
      const titleEl = document.getElementById('wizStep3Title');
      if (titleEl) {
        titleEl.textContent = en ? '🛠️ Step 3: 3D Model & Targeted Refinements' : '🛠️ Krok 3: Model 3D & Celowane Poprawki';
      }
      const badgeEl = document.getElementById('wizStep3VersionBadge');
      if (badgeEl) {
        badgeEl.textContent = currentVersionId || (hasActiveObject()
          ? (en ? 'Current model' : 'Bieżący model')
          : (en ? 'No versions yet' : 'Brak wersji'));
      }

      const st = lastStateData;
      const spec = st?.spec || window.getCurrentStudioSpec?.();
      const checked = finalVerdict(st?.solver_meta) ? st.solver_meta.final_check.sf_p98 : null;             // only the check of the finished body gives this number
      const mass = ownMass(st?.solver_meta, st?.print_report, Boolean(spec?.external_body));
      const coreVal = st?.solver_meta?.effective_core_mode || spec?.bionic?.internal_core_mode || '-';
      const boneIdx = st?.solver_meta?.core_efficiency?.bone_efficiency_index;
      const massSave = st?.solver_meta?.core_efficiency?.mass_saving_vs_monolith_pct;

      const elSf = document.getElementById('wizMetSf');
      const elMass = document.getElementById('wizMetMass');
      const elCore = document.getElementById('wizMetCore');
      const elBone = document.getElementById('wizMetBoneIdx');
      if (elSf) { elSf.textContent = checked === null ? (en ? 'not checked' : 'nie sprawdzono') : `${factorText(checked, en)}×`; }
      if (elMass) elMass.textContent = mass ? massText(mass.kg, en) : '-';
      if (elCore) {
        elCore.textContent = window.nameOfChoice(coreVal, 'conceptualCoreSelect');
        elCore.title = elCore.textContent;
      }
      if (elBone) {
        elBone.textContent = boneIdx != null
          ? `${boneIdx}×${massSave > 0 ? ` (-${massSave}%)` : ''}`
          : '-';
      }

      const sumEl = document.getElementById('wizStep3Summary');
      if (sumEl) {
        sumEl.textContent = en
          ? 'Inspect the 3D result, use a quick chip or describe a refinement without starting from scratch.'
          : 'Sprawdź wynik 3D, użyj szybkiego chipa lub opisz poprawkę bez zaczynania od zera.';
      }
      const refInp = document.getElementById('wizStep3RefineInput');
      if (refInp) {
        refInp.placeholder = en ? 'Describe model refinement (Enter)...' : 'Opisz poprawkę modelu (Enter)...';
      }
      const applyRefBtn = document.getElementById('btnWizApplyRefine');
      if (applyRefBtn) applyRefBtn.textContent = en ? '✨ Refine' : '✨ Popraw';

      const curVer = versions.find(v => v.version_id === currentVersionId);
      const revBtn = document.getElementById('btnWizRevertVer');
      if (revBtn) {
        revBtn.disabled = !(curVer && curVer.parent_version_id);
        revBtn.textContent = en ? '↩️ Undo' : '↩️ Cofnij';
      }
      const cmpBtn = document.getElementById('btnWizCompareVer');
      if (cmpBtn) {
        cmpBtn.disabled = versions.length < 2;
        cmpBtn.textContent = en ? '📊 Compare' : '📊 Porównaj';
      }

      const openDockBtn = document.getElementById('btnWizOpenRefineDock');
      if (openDockBtn) {
        openDockBtn.textContent = en ? '🛠️ Scene dock' : '🛠️ Pasek na scenie';
      }
      const critBtn = document.getElementById('btnWizRunCritique');
      if (critBtn) {
        critBtn.textContent = en ? '🧐 3D Critique' : '🧐 Krytyk 3D';
      }
      const newBtn = document.getElementById('btnWizStartNew');
      if (newBtn) {
        newBtn.textContent = en ? '✨ Start fresh' : '✨ Nowy od zera';
      }
      const wizChipsEl = document.getElementById('wizStep3QuickChips');
      if (wizChipsEl) {
        wizChipsEl.innerHTML = QUICK_REFINE_CHIPS.map(c =>
          `<button type="button" class="refine-chip" data-wiz-chip-id="${esc(c.id)}">${esc(en ? c.en : c.pl)}</button>`
        ).join('');
        wizChipsEl.querySelectorAll('[data-wiz-chip-id]').forEach(btn => {
          btn.addEventListener('click', () => {
            const found = QUICK_REFINE_CHIPS.find(x => x.id === btn.dataset.wizChipId);
            if (!found) return;
            const txt = en ? found.text_en : found.text_pl;
            const inp = document.getElementById('refinePromptInput');
            if (inp) inp.value = txt;
            const wizInp = document.getElementById('wizStep3RefineInput');
            if (wizInp) wizInp.value = txt;
            runTargetedRefinement();
          });
        });
      }
    }

    refreshWizardMeta();

    // 2-mode switcher: Auto / API vs Regular Web Chat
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

    // Highlight active section in wizard mode
    const heroCard = document.getElementById('mainPromptHeroCard');
    const decCard = document.getElementById('aiDecisionsCard');
    const refDock = document.getElementById('refinementDockCard');
    if (heroCard) heroCard.classList.toggle('wiz-focus', wizardMode && wizardStep === 1);
    if (decCard) decCard.classList.toggle('wiz-focus', wizardMode && wizardStep === 2);
    if (refDock) refDock.classList.toggle('wiz-focus', wizardMode && wizardStep === 3);
    if (step3Card) step3Card.classList.toggle('wiz-focus', wizardMode && wizardStep === 3);

    applyRefinementDockPlacement();
  }

  function goToWizardStep(step, opts = {}) {
    wizardStep = Math.max(1, Math.min(3, Number(step) || 1));
    if (wizardStep !== 3) {
      wizardStep3DockRequested = false;
    }
    renderModeControls();
    const tabAi = document.getElementById('tabAI');
    if (tabAi) tabAi.scrollTop = 0;

    if (wizardMode && wizardStep === 2) {
      renderDecisionsCard(currentAutoPlan);
      if (!opts.skipAutoPreview && aiWorkflowMode !== 'webchat') {
        const prompt = document.getElementById('aiPromptInput')?.value.trim() || '';
        if (prompt && prompt !== lastAutoPlannedPrompt) {
          previewAutoPlan();
        }
      }
    } else if (wizardMode && wizardStep === 3) {
      renderRefinementDock();
    }
  }

  function renderWebChatControls() {
    document.getElementById('btnWcTypeNew3d')?.classList.toggle('active', wcTaskType === 'new_3d');
    document.getElementById('btnWcTypeRefine3d')?.classList.toggle('active', wcTaskType === 'refine_3d');
    document.getElementById('btnWcTypeImage')?.classList.toggle('active', wcTaskType === 'image_2d');

    const refWrap = document.getElementById('webChatRefineWrap');
    if (refWrap) refWrap.style.display = wcTaskType === 'refine_3d' ? 'flex' : 'none';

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

  function applyManualStrategyWeights(rawWeights) {
    const entries = Object.entries(rawWeights || {}).filter(([, v]) => Number(v) > 0);
    if (!entries.length) return;
    const sum = entries.reduce((acc, [, v]) => acc + Number(v), 0) || 1;
    const nextW = {};
    for (const [k, v] of entries) {
      nextW[k] = Math.round((Number(v) / sum) * 1000) / 1000;
    }
    const nextBalance = computeStrategyBalance(nextW);
    manualOverrides.strategy_weights = nextW;
    const activePlan = ensureEditablePlan();
    currentAutoPlan = {
      ...activePlan,
      strategy_weights: nextW,
      balance: nextBalance,
      params: { ...activePlan.params, strategy_weights: nextW },
      manual_keys: Array.from(new Set([...(activePlan.manual_keys || []), 'strategy_weights'])),
    };
    renderDecisionsCard(currentAutoPlan);
  }

  function renderDecisionsCard(plan = currentAutoPlan, opts = {}) {
    const card = document.getElementById('aiDecisionsCard');
    if (!card) return;
    const en = isEn();
    let effective = plan || buildPlanFromCurrentSpec();
    if (!effective) {
      if (wizardMode && wizardStep === 2) {
        effective = {
          strategy_weights: { trabecular_bone: 0.5, gyroid: 0.5 },
          balance: { organic: 0.5, mathematical: 0.5, structural: 0 },
          manual_keys: Object.keys(manualOverrides || {}),
          params: {
            bounding_box_mm: [120, 80, 80],
            material: 'pla',
            design_scope: 'conceptual',
            construction_mode: 'solid_shell',
            bionic_flair: 0.55,
            target_safety_factor: 2.0,
          },
          rationale_pl: 'Wpisz opis w Kroku 1 (Słowo) i kliknij „Decyzje AI” albo dostosuj parametry ręcznie poniżej.',
          rationale_en: 'Enter a prompt in Step 1 and click "AI Decisions", or tune parameters manually below.',
        };
      } else {
        card.style.display = 'none';
        return;
      }
    }
    card.style.display = 'flex';
    if (!opts.preserveSliders) renderForces();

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

    const pickerEl = document.getElementById('wizStrategyChipPicker');
    if (pickerEl) {
      pickerEl.innerHTML = QUICK_PICKER_STRATEGIES.map(k => {
        const meta = strategyCatalog[k] || DEFAULT_STRATEGY_META[k] || { label_pl: k, label_en: k };
        const isActive = Number(weights[k] || 0) > 0;
        const lbl = en ? meta.label_en : meta.label_pl;
        return `<button type="button" class="wiz-strat-chip ${isActive ? 'active' : ''}" data-pick-strategy="${esc(k)}">${isActive ? '✓ ' : '+ '}${esc(lbl)}</button>`;
      }).join('');
      pickerEl.querySelectorAll('[data-pick-strategy]').forEach(btn => {
        btn.addEventListener('click', () => {
          const st = btn.dataset.pickStrategy;
          if (!st) return;
          const activePlan = ensureEditablePlan();
          const nextW = { ...(activePlan?.strategy_weights || weights || {}) };
          if (Number(nextW[st] || 0) > 0) {
            const activeKeys = Object.keys(nextW).filter(k => Number(nextW[k]) > 0);
            if (activeKeys.length <= 1) return;
            delete nextW[st];
          } else {
            nextW[st] = 0.25;
          }
          applyManualStrategyWeights(nextW);
        });
      });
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
        { key: 'construction_mode', lbl: en ? 'Form' : 'Forma', val: p.construction_mode ? window.nameOfChoice(p.construction_mode, 'constructionMode') : '-' },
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

  // The list of forces: proposed, changed by the user, and after the build what was really computed.
  const promptNow = () => document.getElementById('aiPromptInput')?.value.trim() || '';
  const otherWords = () => Boolean(forces?.prompt && promptNow() && forces.prompt.trim() !== promptNow());

  function renderForces() {
    const box = document.getElementById('aiForcesList');
    if (!box) return;
    const en = isEn();
    const note = otherWords() ? (en ? 'The description has changed: the forces will be chosen anew. A change below keeps this list.' : 'Opis się zmienił: siły zostaną dobrane od nowa. Zmiana poniżej zachowa tę listę.') : '';
    box.innerHTML = listHtml(forces || { items: [], say: { pl: 'Kliknij „Decyzje AI”, a program zaproponuje siły, albo dodaj własną.', en: 'Click “AI Decisions” and the program proposes the forces, or add your own.' } }, en, esc, note);
    const set = (items) => { forces = { ...(forces || {}), items, prompt: promptNow() || forces?.prompt || '', mine: true }; renderForces(); };
    box.querySelectorAll('[data-force]').forEach((row) => {
      const [on, value] = row.querySelectorAll('input');
      on.addEventListener('change', () => set(changed(forces.items, row.dataset.force, { on: on.checked })));
      value.addEventListener('change', () => { if (Number(value.value) >= 0 && value.value !== '') set(changed(forces.items, row.dataset.force, { value: Number(value.value) })); });
    });
    const add = () => {
      const value = Number(document.getElementById('pfValue').value);
      if (!(value > 0)) { document.getElementById('pfValue').focus(); return; }
      set(added(forces?.items || [], document.getElementById('pfName').value.trim(), value, document.getElementById('pfUnit').value));
    };
    document.getElementById('pfAdd').addEventListener('click', add);
    document.getElementById('pfValue').addEventListener('keydown', (e) => { if (e.key === 'Enter') add(); });
  }

  /** A list from the plan or from MorfoPilot: the next "Create" uses it. */
  function useForces(list) {
    if (!list || !Array.isArray(list.items)) return false;
    forces = { ...list, prompt: list.prompt || promptNow(), mine: true };
    renderForces();
    return true;
  }

  /** "Create" with the user's own settings and without a preview: the forces are asked for all the same. */
  async function askForces(provider, model) {
    if (forcesForRequest() || !promptNow() || provider === 'heuristic_bionic') return;
    try {
      const res = await apiFetch('/api/ai/assistant/command', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: isEn() ? 'What forces?' : 'Jakie siły?', lang: isEn() ? 'en' : 'pl', provider, model, description: promptNow() }),
      });
      if (res.ok) useForces((await res.json()).forces);
    } catch (_e) { /* without a list the designer reads the description itself */ }
  }

  /** The list for a request, or null when it belongs to another description. */
  const forcesForRequest = () => (forces?.items && !otherWords() && (forces.prompt || forces.mine) ? { items: forces.items.map(({ counted, state, ...q }) => q), say: forces.say || null, prompt: forces.prompt || promptNow() } : null);

  function syncForces(data) {
    const project = `${data.current_version_id || ''}|${data.active_project_id || ''}|${data.spec?.project_name || ''}`;
    if (!data.forces || (forces?.mine && project === forcesOf && !data.version_entry)) return;
    forcesOf = project;
    const planned = data.last_auto_plan?.forces;
    forces = { ...data.forces, say: data.forces.extra?.length ? null : planned?.say || null, prompt: planned?.prompt || '' };
    renderForces();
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
        internal_core_mode: b.internal_core_mode || 'auto',
        bionic_flair: b.bionic_flair ?? 0.55,
        target_safety_factor: opt.target_safety_factor ?? 2.0,
      },
      rationale_pl: spec.ai_reasoning || 'Bieżąca konfiguracja modelu.',
      rationale_en: spec.ai_reasoning || 'Current model configuration.',
    };
  }

  const PIN_LABELS = {
    material: { pl: 'Materiał', en: 'Material' },
    core_fill_material: { pl: 'Wypełnienie rdzenia', en: 'Core fill' },
    foam_fiber_reinforcement: { pl: 'Włókna rdzenia', en: 'Core fibers' },
    design_scope: { pl: 'Tryb projektu', en: 'Scope' },
    bionic_flair: { pl: 'Ekspresja bioniczna', en: 'Bionic flair' },
    target_safety_factor: { pl: 'Współczynnik SF', en: 'Safety factor' },
    internal_core_mode: { pl: 'Rdzeń wewn.', en: 'Internal core' },
    internal_core_modes_mix: { pl: 'Miks rdzeni', en: 'Core mix' },
    construction_mode: { pl: 'Tryb ścianki', en: 'Wall mode' },
    construction_modes_mix: { pl: 'Miks trybów', en: 'Wall mix' },
    bio_pattern: { pl: 'Strategia natury', en: 'Bio pattern' },
    bio_patterns_mix: { pl: 'Miks strategii', en: 'Bio mix' },
    bounding_box_mm: { pl: 'Wymiary (mm)', en: 'Dimensions (mm)' },
    strategy_weights: { pl: 'Proporcje fuzji', en: 'Fusion weights' },
    spatial_freedom: { pl: 'Wyjście poza obrys', en: 'Spatial freedom' },
    optimizer_method: { pl: 'Metoda optymalizacji', en: 'Optimizer' },
    optimizer_methods_mix: { pl: 'Miks metod', en: 'Optimizer mix' },
    primary_load_mode: { pl: 'Obciążenie główne', en: 'Main load' },
    primary_load_dir: { pl: 'Kierunek obciążenia', en: 'Load direction' },
    nozzle_mm: { pl: 'Dysza', en: 'Nozzle' },
    print_structure_mode: { pl: 'Struktura druku', en: 'Print structure' },
  };

  function formatPinnedValue(key, val) {
    if (key === 'bounding_box_mm' && Array.isArray(val)) {
      return `${Math.round(val[0] || 0)}×${Math.round(val[1] || 0)}×${Math.round(val[2] || 0)}`;
    }
    if (Array.isArray(val)) return `${val.length} poz.`;
    if (key === 'strategy_weights' && val && typeof val === 'object') {
      return Object.entries(val).slice(0, 2).map(([k, v]) => `${k.replace(/_/g, ' ')} ${Math.round(Number(v) * 100)}%`).join(' + ');
    }
    if (typeof val === 'number') return Number.isInteger(val) ? String(val) : val.toFixed(2);
    return String(val ?? '');
  }

  function renderCreateModeSummary() {
    const strip = document.getElementById('createModeSummaryStrip');
    const txtEl = document.getElementById('createModeSummaryText');
    const btnClear = document.getElementById('btnClearPinnedOverrides');
    if (!strip || !txtEl) return;
    const en = isEn();
    const pinKeys = Object.keys(manualOverrides || {}).filter(k => manualOverrides[k] !== undefined);

    strip.classList.toggle('is-manual', !autoMode);
    if (autoMode) {
      if (pinKeys.length > 0) {
        const labels = pinKeys.slice(0, 3).map(k => (en ? PIN_LABELS[k]?.en : PIN_LABELS[k]?.pl) || k);
        const extra = pinKeys.length > 3 ? ` +${pinKeys.length - 3}` : '';
        txtEl.textContent = en
          ? `✨ AI Auto-Params + 📌 pinned: ${labels.join(', ')}${extra}`
          : `✨ AI Auto-Parametry + 📌 przypięte: ${labels.join(', ')}${extra}`;
      } else {
        txtEl.textContent = en
          ? '✨ AI automatically selects nature strategies, material & dimensions from your prompt'
          : '✨ AI dobierze strategię natury, materiał i wymiary z Twojego opisu';
      }
      if (btnClear) btnClear.style.display = pinKeys.length > 0 ? 'inline-flex' : 'none';
    } else {
      const own = window.getOwnSettings?.() || {}, mat = document.getElementById('materialSelect')?.selectedOptions?.[0]?.textContent?.split(/ [([]/)[0]?.trim() || own.material;
      const some = own.bounding_box_mm ? `${own.bounding_box_mm.map((v) => Math.round(v)).join(' × ')} mm, ${mat}, ${en ? 'imagination' : 'fantazja'} ${Math.round((own.bionic?.bionic_flair ?? 0.55) * 100)}%` : '';
      txtEl.textContent = en
        ? `🎛️ The AI draws only the shape. All settings from the tabs stay yours${some ? `: ${some}, and the rest` : ''}`
        : `🎛️ AI rysuje tylko kształt. Zostają wszystkie Twoje ustawienia z zakładek${some ? `: ${some} i pozostałe` : ''}`;
      if (btnClear) btnClear.style.display = 'none';
    }
  }

  function renderPinnedChips() {
    const el = document.getElementById('ovPinnedList');
    if (!el) return;
    const en = isEn();
    const entries = Object.entries(manualOverrides || {}).filter(([, v]) => v !== undefined && v !== null);
    if (!entries.length) {
      el.innerHTML = `<span class="ov-pinned-empty">${en
        ? 'No pinned manual overrides yet. Editing Material, Strategy, Core or Dimensions in the tabs pins them automatically.'
        : 'Brak przypiętych wyjątków — edycja materiału, strategii, rdzenia lub wymiarów w zakładkach automatycznie przypnie tu parametr.'}</span>`;
      return;
    }
    el.innerHTML = entries.map(([k, v]) => {
      const lbl = (en ? PIN_LABELS[k]?.en : PIN_LABELS[k]?.pl) || k;
      const valStr = formatPinnedValue(k, v);
      return `<span class="ov-pin-chip" title="${esc(lbl)}: ${esc(valStr)}">
        <span>📌 <strong>${esc(lbl)}:</strong> ${esc(valStr)}</span>
        <button type="button" data-unpin-key="${esc(k)}" aria-label="Unpin ${esc(lbl)}">✕</button>
      </span>`;
    }).join('');
    el.querySelectorAll('[data-unpin-key]').forEach(btn => {
      btn.addEventListener('click', () => {
        unpinManualOverride(btn.dataset.unpinKey);
      });
    });
  }

  function pinManualOverride(key, value, opts = {}) {
    if (!key) return;
    if (value === undefined || value === null) {
      delete manualOverrides[key];
    } else {
      manualOverrides[key] = value;
    }
    const activePlan = ensureEditablePlan();
    if (value !== undefined && value !== null) {
      activePlan.params[key] = value;
      activePlan.manual_keys = Array.from(new Set([...(activePlan.manual_keys || []), key]));
    }
    renderPinnedChips();
    renderCreateModeSummary();
    if (!opts.skipDecisionRender) {
      renderDecisionsCard(currentAutoPlan, { preserveSliders: true });
    }
  }

  function unpinManualOverride(key) {
    if (!key) return;
    delete manualOverrides[key];
    if (currentAutoPlan && Array.isArray(currentAutoPlan.manual_keys)) {
      currentAutoPlan.manual_keys = currentAutoPlan.manual_keys.filter(k => k !== key);
    }
    renderPinnedChips();
    renderCreateModeSummary();
    if (autoMode && document.getElementById('aiPromptInput')?.value.trim()) {
      previewAutoPlan();
    } else {
      renderDecisionsCard(currentAutoPlan, { preserveSliders: true });
    }
  }

  function clearPinnedOverrides(opts = {}) {
    manualOverrides = {};
    if (currentAutoPlan && Array.isArray(currentAutoPlan.manual_keys)) {
      currentAutoPlan.manual_keys = [];
    }
    renderPinnedChips();
    renderCreateModeSummary();
    if (opts.preview && document.getElementById('aiPromptInput')?.value.trim()) {
      previewAutoPlan();
    } else {
      renderDecisionsCard(currentAutoPlan, { preserveSliders: true });
    }
  }

  function handlePrimaryCreateAction() {
    if (autoMode) {
      runAutoGenerate();
    } else {
      window.generateWithAI?.(false);
    }
  }

  function syncOverrideInputs(plan, opts = {}) {
    renderPinnedChips();
    renderCreateModeSummary();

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

    const hasObject = hasActiveObject();
    const mode = refineDockPrefs.mode || 'bottom';

    // Show dock whenever an object is loaded (or user opened it), unless minimized
    const forceWizardStep3 = wizardMode && wizardStep === 3 && wizardStep3DockRequested && mode !== 'min';
    const isHidden = (!hasObject && !refineManuallyOpened && mode === 'bottom' && !forceWizardStep3) || mode === 'min';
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

    const refineInp = document.getElementById('refinePromptInput');
    if (refineInp) {
      refineInp.placeholder = en
        ? 'Targeted model refinement (Ctrl+Enter)...'
        : 'Celowana poprawka modelu (Ctrl+Enter)...';
    }

    const verBadge = document.getElementById('refineActiveVersionBadge');
    if (verBadge) {
      verBadge.textContent = currentVersionId || 'model';
    }

    const timelineEl = document.getElementById('versionTimelineBar');
    if (timelineEl) {
      if (!versions.length) {
        timelineEl.innerHTML = hasActiveObject()
          ? `<span class="muted-note">${en ? 'First refinement will save baseline v1 and new v2.' : 'Pierwsza poprawka zapisze bazową wersję v1 oraz nową v2.'}</span>`
          : `<span class="muted-note">${en ? 'Versions (v1 → v2...) appear here after generation.' : 'Oś wersji (v1 → v2...) pojawi się po wygenerowaniu modelu.'}</span>`;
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
      const words = (v) => (Array.isArray(v) ? (v.some((q) => q && typeof q === 'object') ? String(v.length) : v.join(' × ')) : v === true ? (en ? 'yes' : 'tak') : v === false ? (en ? 'no' : 'nie') : v === null || v === undefined ? '-' : window.nameOfChoice ? window.nameOfChoice(v) : String(v));
      const oldS = words(pc.old), newS = words(pc.new);
      items.push(`<span class="diff-pill diff-param"><strong>${esc(paramLabel(pc.field, en))}</strong>: ${esc(oldS)} → ${esc(newS)}</span>`);
    }
    for (const mc of (diffObj.metric_changes || []).slice(0, 4)) {
      const sign = mc.delta >= 0 ? '+' : '';
      items.push(`<span class="diff-pill diff-metric">${esc(paramLabel(mc.metric, en))}: ${esc(mc.old)} → ${esc(mc.new)} (${sign}${esc(mc.delta)})</span>`);
    }
    box.innerHTML = `<div class="diff-header">📊 ${esc(summary)}</div><div class="diff-pills-wrap">${items.join('')}</div>`;
  }

  async function previewAutoPlan() {
    const promptEl = document.getElementById('aiPromptInput');
    const prompt = promptEl?.value.trim() || '';
    if (!prompt) return;
    const provider = getActiveProvider ? getActiveProvider() : 'heuristic_bionic';
    const model_name = getActiveModel ? getActiveModel() : null;
    isAnalyzingPlan = true;
    setStatusPill('aiDecisionsStatusPill', isEn() ? 'Analyzing...' : 'Analizuję...');
    renderModeControls();
    try {
      const resp = await apiFetch('/api/ai/auto_plan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt,
          provider,
          model_name,
          ...wishes(),
          lang: isEn() ? 'en' : 'pl',
        }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (data.strategy_catalog) strategyCatalog = { ...DEFAULT_STRATEGY_META, ...data.strategy_catalog };
      currentAutoPlan = data.auto_plan;
      useForces(data.auto_plan.forces);
      lastAutoPlannedPrompt = prompt;
      generationStages = data.generation_stages || [];
      setStatusPill('aiDecisionsStatusPill', isEn() ? 'AI Ready' : 'AI Gotowe');
      renderDecisionsCard(currentAutoPlan);
      renderGenerationStages(generationStages);
      if (wizardMode && wizardStep === 1) {
        goToWizardStep(2, { skipAutoPreview: true });
      }
    } catch (err) {
      setStatusPill('aiDecisionsStatusPill', isEn() ? 'Fallback' : 'Tryb lokalny');
      showToast?.(err.message || 'Auto-plan failed');
    } finally {
      isAnalyzingPlan = false;
      renderModeControls();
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
    if (window.aiReady && !window.aiReady(provider)) return;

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
          ...wishes(),
          priorities: window.getPriorities ? window.getPriorities() : [],
          auto_plan: { ...(currentAutoPlan || {}), forces: forcesForRequest() },
          reference_ids: getSelectedRefIds ? getSelectedRefIds() : [],
          stop_at_stage: 4,
          lang: isEn() ? 'en' : 'pl',
        }),
      });
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errorWords(errData.detail, resp.status));
      }
      const data = await resp.json();
      if (data.auto_plan) currentAutoPlan = data.auto_plan;
      lastAutoPlannedPrompt = prompt;
      if (data.generation_stages) generationStages = data.generation_stages;
      lastDiff = data.version_entry?.diff_from_parent || null;
      applyStateToUI(data, true);
      if (wizardMode) {
        goToWizardStep(3);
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
    if (aiWorkflowMode === 'webchat') {
      const wcRefInp = document.getElementById('webChatRefineInput');
      if (wcRefInp) wcRefInp.value = refine_prompt;
      wcTaskType = 'refine_3d';
      renderWebChatControls();
      await copyUnifiedWebChatPacket(null);
      const wcUni = document.getElementById('webChatUniversalInput');
      if (wcUni) {
        wcUni.scrollIntoView({ behavior: 'smooth', block: 'center' });
        wcUni.focus();
      }
      return;
    }
    const provider = getActiveProvider ? getActiveProvider() : 'heuristic_bionic';
    if (provider === 'antigravity_mcp' && typeof window.dispatchToAntigravity === 'function') {
      const mainInp = document.getElementById('aiPromptInput');
      if (mainInp) mainInp.value = refine_prompt;
      await window.dispatchToAntigravity(true);
      return;
    }
    const model_name = getActiveModel ? getActiveModel() : null;
    if (window.aiReady && !window.aiReady(provider)) return;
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
          priorities: window.getPriorities ? window.getPriorities() : [],
          ...(autoMode ? { manual_overrides: manualOverrides } : wishes()),
          stop_at_stage: 4,
          lang: isEn() ? 'en' : 'pl',
        }),
      });
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errorWords(errData.detail, resp.status));
      }
      const data = await resp.json();
      lastDiff = data.diff || data.version_entry?.diff_from_parent || null;
      if (lastDiff) refineExpanded = true;
      if (data.generation_stages) generationStages = data.generation_stages;
      applyStateToUI(data, false);
      if (data.ai_warning && !data.ai_fallback) window.sayToast?.(`⚠️ ${data.ai_warning}`, 'warn', 10000);
      if (inp) inp.value = '';
      const wizInp = document.getElementById('wizStep3RefineInput');
      if (wizInp) wizInp.value = '';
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
    lastAutoPlannedPrompt = '';
    lastDiff = null;
    if (wizardMode) {
      goToWizardStep(1);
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
      keepMode();
      renderModeControls();
      setTimeout(() => window.dispatchEvent(new Event('resize')), 60);
    });

    document.getElementById('btnCreateModeAuto')?.addEventListener('click', () => {
      autoMode = true;
      keepMode();
      renderModeControls();
      setTimeout(() => window.dispatchEvent(new Event('resize')), 60);
    });

    document.getElementById('btnCreateModeManual')?.addEventListener('click', () => {
      autoMode = false;
      keepMode();
      renderModeControls();
      syncFromLiveControls();
      setTimeout(() => window.dispatchEvent(new Event('resize')), 60);
    });

    document.getElementById('btnClearPinnedOverrides')?.addEventListener('click', () => {
      clearPinnedOverrides({ preview: autoMode });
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
      try {
        localStorage.setItem('biotop_wizard_mode', wizardMode ? '1' : '0');
      } catch (_e) {}
      if (wizardMode) {
        goToWizardStep(wizardStep, { skipAutoPreview: false });
      } else {
        wizardStep3DockRequested = false;
        renderModeControls();
        renderDecisionsCard(currentAutoPlan);
      }
    });

    // Refinement dock controls: expand, bottom, side, float, minimize, and restore pill
    document.getElementById('btnToggleRefineExpand')?.addEventListener('click', () => {
      refineExpanded = !refineExpanded;
      applyRefinementDockPlacement();
    });
    document.getElementById('btnRefDockBottom')?.addEventListener('click', () => {
      refineManuallyOpened = true;
      refineDockPrefs.mode = 'bottom';
      saveDockPrefs();
      applyRefinementDockPlacement();
    });
    document.getElementById('btnRefDockSide')?.addEventListener('click', () => {
      refineManuallyOpened = true;
      refineDockPrefs.mode = 'side';
      saveDockPrefs();
      applyRefinementDockPlacement();
    });
    document.getElementById('btnRefDockFloat')?.addEventListener('click', () => {
      refineManuallyOpened = true;
      refineDockPrefs.mode = 'float';
      saveDockPrefs();
      applyRefinementDockPlacement();
    });
    document.getElementById('btnRefDockMin')?.addEventListener('click', () => {
      refineManuallyOpened = false;
      refineDockPrefs.mode = 'min';
      saveDockPrefs();
      applyRefinementDockPlacement();
    });
    document.getElementById('btnShowRefinementPill')?.addEventListener('click', () => {
      refineManuallyOpened = true;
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
    document.querySelectorAll('[data-wc-refine]').forEach(btn => {
      btn.addEventListener('click', () => {
        const refInp = document.getElementById('webChatRefineInput');
        if (refInp) {
          refInp.value = btn.getAttribute('data-wc-refine') || '';
          refInp.focus();
        }
      });
    });

    document.querySelectorAll('.wiz-step-pill').forEach(btn => {
      btn.addEventListener('click', () => {
        goToWizardStep(Number(btn.dataset.step || 1));
      });
    });
    document.getElementById('btnWizPrev')?.addEventListener('click', () => {
      goToWizardStep(wizardStep - 1);
    });
    document.getElementById('btnWizNext')?.addEventListener('click', () => {
      if (wizardStep === 1) {
        goToWizardStep(2);
      } else if (wizardStep === 2) {
        if (aiWorkflowMode === 'webchat') {
          copyUnifiedWebChatPacket(null, { includeStrategies: true });
        } else {
          const prompt = document.getElementById('aiPromptInput')?.value.trim() || '';
          if (prompt) {
            runAutoGenerate();
          } else {
            goToWizardStep(3);
          }
        }
      }
    });
    document.getElementById('btnWizSkipToStep3')?.addEventListener('click', () => {
      goToWizardStep(3);
    });
    document.getElementById('btnWizEditPrompt')?.addEventListener('click', () => {
      goToWizardStep(1);
      document.getElementById('aiPromptInput')?.focus();
    });
    document.getElementById('wizStep1ProviderSelect')?.addEventListener('change', (e) => {
      const mainProv = document.getElementById('aiProviderSelect');
      if (mainProv) {
        mainProv.value = e.target.value;
        window.onProviderChange?.();
      }
    });
    document.getElementById('btnWizAddRef')?.addEventListener('click', () => {
      document.getElementById('refFileInput')?.click();
    });
    document.querySelectorAll('[data-wiz-preset]').forEach(btn => {
      btn.addEventListener('click', () => {
        const key = btn.dataset.wizPreset;
        if (key && WIZARD_BALANCE_PRESETS[key]) {
          applyManualStrategyWeights({ ...WIZARD_BALANCE_PRESETS[key] });
        }
      });
    });
    document.getElementById('btnWizApplyRefine')?.addEventListener('click', () => {
      const wizInp = document.getElementById('wizStep3RefineInput');
      const mainInp = document.getElementById('refinePromptInput');
      if (wizInp && mainInp && wizInp.value.trim()) {
        mainInp.value = wizInp.value.trim();
      }
      runTargetedRefinement();
    });
    document.getElementById('wizStep3RefineInput')?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        document.getElementById('btnWizApplyRefine')?.click();
      }
    });
    document.getElementById('btnWizRevertVer')?.addEventListener('click', revertToParent);
    document.getElementById('btnWizCompareVer')?.addEventListener('click', compareLatestVersions);
    document.getElementById('btnWizOpenRefineDock')?.addEventListener('click', () => {
      wizardStep3DockRequested = true;
      refineManuallyOpened = true;
      if (refineDockPrefs.mode === 'min') {
        refineDockPrefs.mode = 'bottom';
        saveDockPrefs();
      }
      refineExpanded = true;
      applyRefinementDockPlacement();
      document.getElementById('refinePromptInput')?.focus();
    });
    document.getElementById('btnWizRunCritique')?.addEventListener('click', () => {
      window.runCurrentModelCritique?.();
    });
    document.getElementById('btnWizStartNew')?.addEventListener('click', startFreshProjectPrompt);

    document.getElementById('btnPreviewAutoPlan')?.addEventListener('click', () => {
      if (autoMode) {
        previewAutoPlan();
      } else {
        syncFromLiveControls();
        window.applyChangesNow?.();
      }
    });
    document.getElementById('btnAutoGenerate')?.addEventListener('click', handlePrimaryCreateAction);
    document.getElementById('btnCardAutoGenerate')?.addEventListener('click', runAutoGenerate);
    document.getElementById('btnSaveRecipe')?.addEventListener('click', saveCurrentRecipe);
    document.getElementById('btnApplyRefinement')?.addEventListener('click', runTargetedRefinement);
    document.getElementById('btnRevertVersion')?.addEventListener('click', revertToParent);
    document.getElementById('btnBranchVersion')?.addEventListener('click', branchFromCurrent);
    document.getElementById('btnCompareVersions')?.addEventListener('click', compareLatestVersions);
    document.getElementById('btnRefineStartNew')?.addEventListener('click', startFreshProjectPrompt);

    document.getElementById('btnResetAutoOverrides')?.addEventListener('click', () => {
      clearPinnedOverrides({ preview: true });
    });

    document.getElementById('aiPromptInput')?.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        handlePrimaryCreateAction();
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

  async function copyUnifiedWebChatPacket(openTargetKey = null, opts = {}) {
    const en = isEn();
    let prompt = '';
    if (wcTaskType === 'refine_3d') {
      prompt =
        document.getElementById('webChatRefineInput')?.value.trim()
        || document.getElementById('refinePromptInput')?.value.trim()
        || document.getElementById('aiPromptInput')?.value.trim()
        || '';
    } else {
      prompt = document.getElementById('aiPromptInput')?.value.trim() || '';
    }
    if (opts.includeStrategies) {
      const effPlan = currentAutoPlan || buildPlanFromCurrentSpec();
      if (effPlan) {
        const wStr = Object.entries(effPlan.strategy_weights || {})
          .map(([k, w]) => `${k}=${Math.round(Number(w) * 100)}%`)
          .join(', ');
        const p = effPlan.params || {};
        const dims = Array.isArray(p.bounding_box_mm) ? p.bounding_box_mm.join('x') : '120x80x80';
        const stratNote = en
          ? `[Target strategies: ${wStr}; material=${p.material || 'pla'}; scope=${p.design_scope || 'conceptual'}; internal_core=${p.internal_core_mode || 'auto'}; dimensions_mm=${dims}]`
          : `[Docelowe strategie: ${wStr}; materiał=${p.material || 'pla'}; tryb=${p.design_scope || 'conceptual'}; struktura_wew=${p.internal_core_mode || 'auto'}; wymiary_mm=${dims}]`;
        prompt = prompt ? `${prompt}\n${stratNote}` : stratNote;
      }
    }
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
          ...(autoMode ? {} : { design_preferences: window.getDesignPreferences?.(isRef) }),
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
      const flowHint = document.getElementById('webChatFlowHint');
      if (flowHint) {
        flowHint.style.display = 'block';
        flowHint.textContent = en
          ? '✅ Packet copied! Paste it into ChatGPT / Gemini / Grok (Ctrl+V), then paste the AI reply JSON below and click 🚀 Apply.'
          : '✅ Pakiet skopiowany! Wklej go w okno czatu (Ctrl+V), a potem wklej poniżej otrzymany JSON i kliknij 🚀 Zastosuj odpowiedź z czatu.';
      }
      document.getElementById('webChatUniversalInput')?.focus();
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
    const promptNote = isRef
      ? (document.getElementById('webChatRefineInput')?.value.trim() || document.getElementById('aiPromptInput')?.value.trim() || '')
      : (document.getElementById('aiPromptInput')?.value.trim() || '');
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
          prompt_note: promptNote,
          strict: true,
          ...(autoMode ? {} : { own_settings: window.getOwnSettings?.() }),
        }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        if (resp.status === 422 && err.detail && err.detail.validation && typeof window.showInvalidSpecOverride === 'function') {
          window.showInvalidSpecOverride(
            {
              endpoint: '/api/import_subscription_json',
              payload: {
                json_text: txt,
                stop_at_stage: 4,
                provider_label: isRef ? 'Web Chat (Refinement)' : 'Web Chat (JSON)',
                as_refinement: isRef,
                prompt_note: promptNote,
                strict: false,
                ...(autoMode ? {} : { own_settings: window.getOwnSettings?.() }),
              },
              refitCamera: !isRef,
              onApplied: (d) => {
                if (d?.diff) {
                  lastDiff = d.diff;
                  refineExpanded = true;
                }
                const inp = document.getElementById('webChatUniversalInput');
                if (inp) inp.value = '';
              },
            },
            err.detail.validation
          );
          return;
        }
        const msg = (err.detail && typeof err.detail === 'object') ? (err.detail.message || JSON.stringify(err.detail)) : (err.detail || `HTTP ${resp.status}`);
        throw new Error(msg);
      }
      const data = await resp.json();
      if (data.diff) {
        lastDiff = data.diff;
        refineExpanded = true;
      }
      applyStateToUI(data, !isRef);
      document.getElementById('webChatUniversalInput').value = '';
      if (isRef) {
        const wcRefInp = document.getElementById('webChatRefineInput');
        if (wcRefInp) wcRefInp.value = '';
      }
      const flowHint = document.getElementById('webChatFlowHint');
      if (flowHint) flowHint.style.display = 'none';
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
    lastStateData = data;
    if (Array.isArray(data.versions)) versions = data.versions;
    if (!versions.length) lastDiff = null;                 // another project: the last change belongs to the previous one
    if (data.current_version_id !== undefined) currentVersionId = data.current_version_id;
    if (data.auto_plan && typeof data.auto_plan === 'object') {
      currentAutoPlan = data.auto_plan;
    } else if (Object.prototype.hasOwnProperty.call(data, 'last_auto_plan')) {
      currentAutoPlan = data.last_auto_plan || null;
    }
    if (Array.isArray(data.generation_stages) && data.generation_stages.length) {
      generationStages = data.generation_stages;
    }
    syncForces(data);
    setStatusPill('aiDecisionsStatusPill', currentAutoPlan ? 'Auto' : (isEn() ? 'Current' : 'Bieżące'));
    renderModeControls();
    renderDecisionsCard(currentAutoPlan);
    renderGenerationStages(generationStages);
    renderRefinementDock();
    renderCreateModeSummary();
  }

  function syncFromLiveControls() {
    currentAutoPlan = null;
    const liveSpec = window.getLiveStudioSpec ? window.getLiveStudioSpec() : null;
    setStatusPill('aiDecisionsStatusPill', isEn() ? 'Manual' : 'Ręczne');
    renderDecisionsCard(buildPlanFromCurrentSpec(liveSpec));
    renderCreateModeSummary();
  }

  const PILL_WORDS = [['Bieżące', 'Current'], ['Ręczne', 'Manual'], ['AI Gotowe', 'AI Ready'], ['Tryb lokalny', 'Fallback'], ['Analizuję...', 'Analyzing...']];

  function refreshLanguage() {
    const pill = document.getElementById('aiDecisionsStatusPill'), words = PILL_WORDS.find((pair) => pair.includes(pill?.textContent.trim()));
    if (words) pill.textContent = words[isEn() ? 1 : 0];
    const show = document.getElementById('btnShowRefinementPill');
    if (show) show.textContent = isEn() ? '🛠️ Refinements' : '🛠️ Poprawki';
    renderModeControls();
    renderDecisionsCard(currentAutoPlan);
    renderGenerationStages(generationStages);
    renderSeedsAndRecipes();
    renderRefinementDock();
    renderCreateModeSummary();
  }

  wireDomEvents();
  document.getElementById('aiPromptInput')?.addEventListener('change', renderForces);
  loadRecipesAndSeeds();
  renderModeControls();
  renderRefinementDock();

  return {
    syncFromState,
    syncFromLiveControls,
    refreshLanguage,
    refreshWizardMeta,
    previewAutoPlan,
    runAutoGenerate,
    runTargetedRefinement,
    openChatImageModal,
    closeChatImageModal,
    pinManualOverride,
    unpinManualOverride,
    clearPinnedOverrides,
    useForces,
    askForces,
    shownForces: () => (forces?.mine ? forcesForRequest() : null),
    getForces: () => { const list = forcesForRequest()?.items?.length ? forcesForRequest().items : null; if (forces) forces.mine = false; return list; },      // the project that comes back brings its own list
    getManualOverrides: () => ({ ...manualOverrides }),
    setManualOverrides: (saved) => { manualOverrides = { ...(saved || {}) }; renderPinnedChips(); renderCreateModeSummary(); },
    setAutoMode: (enabled) => { autoMode = Boolean(enabled); renderModeControls(); },
    isAutoMode: () => autoMode,
  };
}

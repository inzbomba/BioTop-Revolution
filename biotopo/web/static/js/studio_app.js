import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import { PLYLoader } from 'three/addons/loaders/PLYLoader.js';
import { createHistoryManager } from './history.js?v=20261231a';
import { createProjectManager } from './projects.js?v=20261231a';
import { createExternalBodyController } from './external_body.js';
import { createForceSketch } from './force_sketch.js';
import { SLIDERS, bodySpec, keepUnmoved } from './body_spec.js';
import { aboutKg } from './plan_forces.js';
import { verdictTone, bedLine, finalVerdict as finalBodyVerdict, loadBudget, ownMass, splitOnBed, strengthStatus, aboutDesign, factorText, massText, plainCases, stageText } from './status_texts.js';
import { createLabelKeeper, toEnglish } from './labels.js';
import { createSplitView, poseFor } from './split_view.js';
import { coreOfPart, partName, stressNote, views as splitViews } from './split_logic.js';
import { createSplitPanel } from './split_panel.js';
import { createManufacturingController } from './manufacturing.js?v=20261231a';
import { createMorphoLabController } from './morpho_lab.js?v=20261231a';
import { createAiCopilotController, paramLabel } from './ai_copilot.js?v=20261231a';
import { initTooltips, toggleTooltips, refreshTooltipLanguage } from './tooltips.js?v=20261231a';
import { createRenderStudio } from './render_studio.js?v=20261231a';
import { createPromptDirectorController } from './prompt_director.js?v=20261231a';
import { createWowFxController } from './wow_fx.js?v=20261231a';

let scene, camera, renderer, controls, mainMesh, femPreviewMesh;
let interfacesGroup, bedGroup, splitGroup, clipPlane, gridHelper, renderStudio, wowFx;
let currentState = null;
let currentAiStatus = null;
let selectedRefIds = [];
const uploadedRefsMap = new Map();
let showInterfaces = true;
let showBedBox = false;
let splitExplode = false;
let splitPanel = null;          // joints, branches to cut and remembered settings (split_panel.js)
let cameraFitted = false;       // the program put the camera there and nobody moved it since: it may be corrected when the bars change their size
let splitView = null;           // parts, plates and steps of a divided model (split_view.js)
let partPaint = 'parts';        // colours of the parts of a divided model: 'parts' or 'stress'
let shownSplit = '';
let viewMode = 'stress';  // 'stress' | 'active_mat' | 'bone' | 'wireframe'
let activeColorHex = 0xe7dfd3;
let activeMaterialId = '';
let activeMaterialProcess = '';
let rebuildTimer = null;
let userEditedDims = false;
let userEditedMaterial = false;
let meshLoadToken = 0;
let lastSeenStateVersion = null;
let lastSeenActivityVersion = null;
let lastSeenActiveOpSig = '';
let lastSeenMcpSig = '';
let lastAgTaskId = null;
let lastAgAutoCopied = null;
let dismissedAgTaskId = null;
let agActiveTaskEpoch = null;
let agElapsedTimer = null;
window.latestMcpStatus = null;
let isBusyAction = false;
let isPollInFlight = false;

function escapeHtml(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function safeUrl(raw) {
  const s = String(raw || '').trim();
  if (!s) return '';
  if (s.startsWith('/') && !s.startsWith('//')) return s;
  if (s.startsWith('http://') || s.startsWith('https://')) return s;
  return '';
}

function safeCssColor(raw, fallback = '#38bdf8') {
  const s = String(raw || '').trim();
  if (/^#[0-9a-fA-F]{3,8}$/.test(s) || /^[a-zA-Z]{3,20}$/.test(s)) return s;
  return fallback;
}

function getStoredApiKey() {
  try {
    return sessionStorage.getItem('biotop_api_key') || '';
  } catch (_e) {
    return '';
  }
}

function withApiHeaders(extra = {}) {
  const headers = { ...extra };
  const k = getStoredApiKey();
  if (k) headers['X-API-Key'] = k;
  return headers;
}

function configureLoaderAuth(loader) {
  const k = getStoredApiKey();
  if (k && loader && typeof loader.setRequestHeader === 'function') {
    loader.setRequestHeader({ 'X-API-Key': k });
  }
  return loader;
}

let apiAuthPrompted = false;
async function apiFetch(url, options = {}) {
  const opts = { ...options, headers: withApiHeaders(options.headers || {}) };
  let res = await fetch(url, opts);
  if (res.status === 401 && !apiAuthPrompted) {
    apiAuthPrompted = true;
    const entered = window.prompt('Serwer BIOTOP wymaga klucza API (BIOTOPO_API_KEY):', getStoredApiKey());
    if (entered && entered.trim()) {
      try { sessionStorage.setItem('biotop_api_key', entered.trim()); } catch (_e) {}
      apiAuthPrompted = false;
      const retryOpts = { ...options, headers: withApiHeaders(options.headers || {}) };
      res = await fetch(url, retryOpts);
    }
  }
  return res;
}

function disposeGroupChildren(group) {
  if (!group) return;
  while (group.children.length > 0) {
    const obj = group.children[0];
    group.remove(obj);
    obj.traverse(child => {
      if (child.geometry) child.geometry.dispose();
      if (child.material) {
        if (Array.isArray(child.material)) child.material.forEach(m => m.dispose());
        else child.material.dispose();
      }
    });
  }
}

function getGridColors() {
  const isLight = document.documentElement.getAttribute('data-theme') === 'light';
  return isLight ? [0x88a397, 0xb2c5bc] : [0x1f4940, 0x132b28];
}

function ensureGridSize(maxDim, floorZ) {
  const targetSpan = Math.max(240, Math.ceil((maxDim * 1.8) / 50) * 50);
  const divisions = Math.max(16, Math.min(48, Math.round(targetSpan / 15)));
  const themeNow = document.documentElement.getAttribute('data-theme') || 'dark';
  if (!gridHelper || gridHelper.userData.span !== targetSpan || gridHelper.userData.theme !== themeNow) {
    const prevZ = gridHelper ? gridHelper.position.z : floorZ;
    if (gridHelper) {
      scene.remove(gridHelper);
      if (gridHelper.geometry) gridHelper.geometry.dispose();
      if (Array.isArray(gridHelper.material)) gridHelper.material.forEach(m => m.dispose());
      else if (gridHelper.material) gridHelper.material.dispose();
    }
    const [c1, c2] = getGridColors();
    gridHelper = new THREE.GridHelper(targetSpan, divisions, c1, c2);
    gridHelper.rotation.x = Math.PI / 2;
    gridHelper.userData.span = targetSpan;
    gridHelper.userData.theme = themeNow;
    gridHelper.position.z = floorZ !== undefined ? floorZ : prevZ;
    scene.add(gridHelper);
  } else if (floorZ !== undefined) {
    gridHelper.position.z = floorZ;
  }
}

function _detectInitialLang() {
  const stored = (localStorage.getItem('biotop_lang') || '').toLowerCase();
  if (stored === 'pl' || stored === 'en') return stored;
  const nav = (
    (Array.isArray(navigator.languages) && navigator.languages[0]) ||
    navigator.language ||
    'en'
  ).toLowerCase();
  return nav.startsWith('pl') ? 'pl' : 'en';
}

window.currentLang = _detectInitialLang();
// the new view has three backgrounds (wazka, wodorost, rosa), this screen a dark and a light one; both remember one choice
const _atlasMemory = () => { try { return JSON.parse(localStorage.getItem('biotop-atlas') || '{}'); } catch { return {}; } };
window.currentTheme = { day: 'light', dusk: 'dark', night: 'dark', rosa: 'light', wazka: 'dark', wodorost: 'dark' }[_atlasMemory().theme] || localStorage.getItem('biotop_theme') || 'dark';

window.applyTheme = (theme) => {
  const t = theme === 'light' ? 'light' : 'dark';
  window.currentTheme = t;
  localStorage.setItem('biotop_theme', t);
  const atlas = _atlasMemory(), dark = ['night', 'wodorost'].includes(atlas.theme) ? 'wodorost' : 'wazka';
  localStorage.setItem('biotop-atlas', JSON.stringify({ ...atlas, theme: t === 'light' ? 'rosa' : dark }));
  document.documentElement.setAttribute('data-theme', t);
  document.getElementById('btnThemeDark')?.classList.toggle('active', t === 'dark');
  document.getElementById('btnThemeLight')?.classList.toggle('active', t === 'light');
  if (scene && gridHelper) {
    ensureGridSize(gridHelper.userData.span / 1.8 || 240, gridHelper.position.z);
  }
  if (renderStudio) {
    renderStudio.applyTheme(t);
  }
};

const I18N_KEY_MAP = {
  brandSub: ['Widok klasyczny', 'Classic view'],
  dlStl: ['⬇️ STL', '⬇️ STL'],
  dlStep: ['⬇️ STEP (strefy montażowe)', '⬇️ STEP (mounting interfaces)'],
  dlStepBody: ['⬇️ STEP (cała bryła)', '⬇️ STEP (whole body)'],
  dlStepBodyShort: ['⬇️ STEP bryła', '⬇️ STEP body'],
  fcBtn: ['🧪 Sprawdź gotową bryłę', '🧪 Check finished body'],
  fcAuto: ['sprawdzaj po każdym przeliczeniu', 'check after every rebuild'],
  fcPrintAxisIso: ['Izotropowy — domyślny', 'Isotropic — default'],
  fcPrintAxisZ: ['Oś druku Z', 'Print axis Z'],
  fcPrintAxisX: ['Oś druku X', 'Print axis X'],
  fcPrintAxisY: ['Oś druku Y', 'Print axis Y'],
  fcBucklingOpt: ['Dokładne liczenie wyboczenia', 'Exact buckling calculation'],
  fcFatigueNone: ['Bez zmęczenia', 'No fatigue'],
  fcFatigue1e4: ['10⁴ cykli', '10⁴ cycles'],
  fcFatigue1e5: ['10⁵ cykli', '10⁵ cycles'],
  fcFatigue1e6: ['10⁶ cykli', '10⁶ cycles'],
  previewSheetBtn: ['📐 Podgląd 4 rzutów', '📐 4-View Sheet'],
  previewGridLbl: ['Siatka pomiarowa i strefy', 'Engineering grid & zones'],
  dlPly: ['🎨 PLY', '🎨 PLY'],
  dlFieldNpzMenu: ['🧲 .biotop.field.npz', '🧲 .biotop.field.npz'],
  dlSkeletonJson: ['🕸️ Szkielet 3D (skeleton.json)', '🕸️ 3D Skeleton (skeleton.json)'],
  dlOrganRecipeZipMenu: ['🧬 Przepis na Organ ZIP', '🧬 Organ Recipe ZIP'],
  menuExportBtn: ['⬇️ Eksport & Mosty ▾', '⬇️ Export & Bridges ▾'],
  menuMoreBtn: ['🌐 Projekt & Pomoc ▾', '🌐 Project & Help ▾'],
  onboardingTourBtn: ['✨ Przewodnik', '✨ Guide'],
  modeStressShort: ['🔥 MES', '🔥 FEM'],
  modeMatShort: ['🎨 Mat', '🎨 Mat'],
  modeBoneShort: ['🦴 Kość', '🦴 Bone'],
  modeWireShort: ['🕸️ Siatka', '🕸️ Wire'],
  modeXrayShort: ['🦴 RTG', '🦴 X-Ray'],
  renderShadowsShort: ['☀️ Cienie', '☀️ Shadows'],
  modeZonesShort: ['🎯 Strefy', '🎯 Zones'],
  modeBedShort: ['🖨️ Stół 3D', '🖨️ 3D Bed'],
  modeExplodeShort: ['🧩 Rozstrzelone', '🧩 Exploded'],
  cutawayLbl: ['Przekrój:', 'Section:'],
  dockCreationHdr: ['Bionika', 'Bionics'],
  dockStudioHdr: ['Studio', 'Studio'],
  dockWolff: ['Wolff', 'Wolff'],
  dockGizmos: ['Gizma', 'Gizmos'],
  dockGrowth: ['Wzrost', 'Growth'],
  dockShowcase: ['Obrót', 'Spin'],
  dockReport: ['Karta', 'Card'],
  dockCinema: ['Kino', 'Cinema'],
  dockRecord: ['HD Wideo', 'HD Video'],
  dockSnapshot: ['PNG', 'PNG'],
  guideNew: ['nowe', 'new'],
  onboardingTitle: ['✨ Przewodnik po BioTop Studio — Co nowego', '✨ BioTop Studio Guide — What’s New'],
  onboardingIntro: [
    'Wypróbuj 4 kluczowe funkcje Stwarzarki Organicznej na żywo jednym kliknięciem — przewodnik zamknie się na chwilę, by pokazać efekt w scenie 3D.',
    'Try 4 key Organic Creation features live in one click — the guide closes briefly to show each effect directly in the 3D scene.'
  ],
  onbStep1Title: ['🌌 Tryb Koncepcyjny', '🌌 Conceptual Mode'],
  onbStep1Desc: [
    'Preludium technologii przyszłości (zero ograniczeń produkcji): badaj czystą fizykę i struktury wewnętrzne jak kość, pustą powłokę lub swobodny monolit bez szalunku.',
    'Prelude to future technologies (zero manufacturing constraints): explore pure physics, bone-like internal structures, hollow shells, or formwork-free monoliths.'
  ],
  onbStep1Btn: ['▶ Aktywuj Tryb Koncepcyjny', '▶ Activate Conceptual Mode'],
  onbStep2Title: ['🦴 Linie Wolffa 3D', '🦴 3D Wolff Lines'],
  onbStep2Desc: [
    'Zobacz 3D trajektorie głównych naprężeń (rozciąganie / ściskanie), wzdłuż których układają się beleczki kostne.',
    'Inspect 3D principal stress trajectories (tension / compression) along which trabecular bone aligns.'
  ],
  onbStep2Btn: ['▶ Pokaż Linie Wolffa [W]', '▶ Show Wolff Lines [W]'],
  onbStep3Title: ['🌱 Wzrost 0 → 100%', '🌱 Growth 0 → 100%'],
  onbStep3Desc: [
    'Odtwórz animowaną oś czasu morfogenezy i zobacz, jak materiał narasta wokół ścieżek obciążenia w kolejnych iteracjach.',
    'Play the morphogenesis timeline animation and watch material grow along load paths over iterations.'
  ],
  onbStep3Btn: ['▶ Odtwórz Wzrost 3D [T]', '▶ Play 3D Growth [T]'],
  onbStep4Title: ['🎬 Tryb Kino & HUD', '🎬 Cinema Mode & HUD'],
  onbStep4Desc: [
    'Ukryj panele robocze, zostawiając czystą scenę 3D z pływającą kartą metryk SF, redukcji masy i f₁.',
    'Hide side panels to showcase the clean 3D viewport with a floating SF, mass reduction, and f₁ HUD.'
  ],
  onbStep4Btn: ['▶ Włącz Tryb Kino [C]', '▶ Enable Cinema Mode [C]'],
  onbShortcutsLbl: ['⌨️ Skróty 3D:', '⌨️ 3D Shortcuts:'],
  onbHideChk: ['Nie pokazuj automatycznie banera powitalnego', 'Do not show welcome banner automatically'],
  onbDoneBtn: ['Gotowe', 'Done'],
  stage1: ['1. Koncept & Wymiary', '1. Concept & Size'],
  stage2: ['2. Fizyka MES 3D', '2. 3D FEM Physics'],
  stage3: ['3. Siatka HD & CAD', '3. HD Mesh & CAD'],
  stage4: ['4. Druk 3D & Podział', '4. 3D Print & Split'],
  stepByStep: ['Tryb Krok-po-Kroku', 'Step-by-Step Mode'],
  nextStage: ['▶ Następny Etap', '▶ Next Stage'],
  auto14: ['⚡ Auto 1→4', '⚡ Auto 1→4'],
  tabAi: ['✨ Koncept & AI', '✨ Concept & AI'],
  tabPhysics: ['🌍 Fizyka', '🌍 Physics'],
  tabBionic: ['🧬 Morfologia', '🧬 Morphology'],
  tabManufacturing: ['🖨️ Wytwarzanie', '🖨️ Manufacturing'],
  tabInspiration: ['💡 Idea', '💡 Idea'],
  projectsBtn: ['📁 Otwórz / Projekty', '📁 Open / Projects'],
  newProjectBtn: ['✨ Nowy', '✨ New'],
  examplesBtn: ['🪑 Przykłady', '🪑 Examples'],
  stopCheckBtn: ['⛔ Przerwij', '⛔ Stop'],
  saveBtn: ['💾 Zapisz', '💾 Save'],
  saveAsBtn: ['Zapisz jako', 'Save as'],
  designScopeLbl: ['Cel projektowania:', 'Design scope:'],
  scopeConceptual: ['🌌 Tryb Koncepcyjny', '🌌 Conceptual Mode'],
  scopePrint3d: ['🖨️ Druk 3D / Szalunek', '🖨️ 3D Print / Formwork'],
  conceptBannerTitle: ['🌌 Tryb Koncepcyjny — Preludium technologii przyszłości', '🌌 Conceptual Mode — Prelude to Future Technologies'],
  conceptBannerDesc: [
    'Zero ograniczeń technologii produkcji (bez dyszy, stołu, zwisów, CNC ani szalunku). Tworzymy optymalne fizycznie struktury wewnętrzne (jak kość), pustą powłokę (jak rura) lub lity monolit (beton, żelbet, metal — bez problemu szalunku). Jedynie tryb Druku 3D trzyma się dzisiejszych realiów wytwarzania.',
    'Zero manufacturing constraints (no nozzle, bed, overhang, CNC, or formwork limits). We synthesize physically optimal bone-like internal structures, hollow surface-only shells, or solid monoliths (concrete, rebar, metal — without formwork worries). Only 3D Print mode obeys today’s production realities.'
  ],
  conceptSoulLink: ['✨ Dusza Projektu', '✨ Project Soul'],
  conceptualCoreLbl: ['Struktura Wewnętrzna (Architektura Rdzenia):', 'Internal Structure (Core Architecture):'],
  conceptGoMorphCore: ['🧬 Struktura wewnętrzna (Morfologia)', '🧬 Internal Structure (Morphology)'],
  techGapTitle: ['🌉 Luka Technologiczna (Koncepcja → Dziś)', '🌉 Technology Gap (Concept → Today)'],
  printInfillCoreLbl: ['Struktura wypełnienia w STL (zamiast kratki slicera):', 'STL Infill Architecture (instead of slicer grid):'],
  coreEffModeLbl: ['Architektura wnętrza:', 'Interior architecture:'],
  coreEffMassLbl: ['Oszczędność masy vs monolit:', 'Mass saving vs monolith:'],
  coreEffStiffLbl: ['Zachowana sztywność zginania:', 'Retained bending stiffness:'],
  coreEffIdxLbl: ['Indeks Kości (Efektywność):', 'Bone Index (Efficiency):'],
  btnQuickXray: ['🦴 Podgląd RTG', '🦴 X-Ray View'],
  btnQuickCt: ['🔬 Skan CT', '🔬 CT Scan'],
  dfamCoreEffLbl: ['Efektywność rdzenia:', 'Core efficiency:'],
  fwMoldTitle: ['Parametry Formy 2-Częściowej', '2-Part Mold Parameters'],
  inspGenesisTitle: ['🌐 Geneza Koncepcyjna: QuantumIdea', '🌐 Conceptual Genesis: QuantumIdea'],
  inspGenesisPill: ['Od Druku 3D do Stwarzania', 'From 3D Printing to Creation'],
  inspGenesisDesc: [
    'BIOTOP realizuje wizję opisywaną od 2020 roku: przejście od mechanicznego „drukowania” warstw ku „stwarzaniu” form przez fizykę i prawa biologii. Tryb Koncepcyjny to preludium technologii przyszłości (zero ograniczeń produkcji — struktury wewnętrzne jak kość, pusta powłoka lub swobodny monolit bez szalunku), a wyłącznie Tryb Druku 3D trzyma się dzisiejszych realiów wytwarzania.',
    'BIOTOP implements the vision described since 2020: moving from mechanical layer "printing" toward "creating" forms through physics and biology. Conceptual Mode is a prelude to future technologies (zero manufacturing constraints — bone-like internal structures, hollow shells, or formwork-free monoliths), while 3D Print mode alone enforces today’s production realities.'
  ],
  inspPioneersTitle: ['🏛️ Ludzie & Prawa Natury w BIOTOP (21 Wzorców)', '🏛️ Pioneers & Nature Laws in BIOTOP (21 Presets)'],
  inspClickUsePill: ['Kliknij ⚡ Użyj', 'Click ⚡ Use'],
  inspSearchPlaceholder: [
    '🔍 Szukaj naukowca, architekta lub prawa (np. Gaudí, Gyroid, SGLD)...',
    '🔍 Search scientist, architect, or law (e.g. Gaudí, Gyroid, SGLD)...'
  ],
  inspGroup1: ['1. Prawa Biomechaniki i Wzrostu Biologicznego', '1. Laws of Biomechanics & Biological Growth'],
  inspGroup2: ['2. Architektura Bioniczna, Łuki i Powłoki Minimalne', '2. Bionic Architecture, Arches & Minimal Shells'],
  inspGroup3: ['3. Matematyka Natury, TPMS i Mikrostruktury', '3. Mathematics of Nature, TPMS & Microstructures'],
  inspGroup4: ['4. Optymalizacja Topologiczna, Ewolucja i AI', '4. Topology Optimization, Evolution & AI'],
  conceptReportNoLimits: ['Bez limitów', 'No limits'],
  conceptReportDesc: [
    'Preludium technologii przyszłości: zero ograniczeń produkcji (druk 3D, odlew, szalunek, skrawanie). Ocena czystej fizyki formy i jej struktury wewnętrznej.',
    'Prelude to future technologies: zero manufacturing constraints (3D print, casting, formwork, machining). Evaluates pure form physics and internal architecture.'
  ],
  fwReportTitle: ['🧪 Szalunek & Dozowanie', '🧪 Formwork & Casting'],
  fwCavityVolLbl: ['Objętość zalewu', 'Cavity Volume'],
  fwFillMassDefaultLbl: ['Wsad', 'Fill Mass'],
  fwPeakPressLbl: ['Ciśnienie szczytowe', 'Peak Pressure'],
  fwTotalCostLbl: ['Koszt szalunek+zalew', 'Formwork + Fill Cost'],
  fwCompPropsLbl: ['Kompozyt rdzenia:', 'Core composite:'],
  fwThermalWallLbl: ['Ścianka / Egzotermia:', 'Wall / Exotherm:'],
  fwPortsSummaryLbl: ['Króćce & Kanały:', 'Ports & Channels:'],
  fwDownloadZipBtn: ['📦 Pobierz Formę 2-Częściową (ZIP)', '📦 Download 2-Part Mold (ZIP)'],
  projectNamePlaceholder: ['Nazwa projektu...', 'Project name...'],
  projectSearchPlaceholder: ['🔍 Filtruj zapisane projekty po nazwie, materiale lub wzorcu...', '🔍 Filter saved projects by name, material, or pattern...'],
  subJsonPlaceholder: ['Wklej odpowiedź JSON...', 'Paste JSON response...'],
  aiCustomModelPlaceholder: ['Własne ID modelu (opcjonalnie)', 'Custom model ID (optional)'],
  aiCustomCriticPlaceholder: ['np. claude_cli::fable', 'e.g. claude_cli::fable'],
  helpBtn: ['📖 Instrukcja', '📖 Manual'],
  activityTitle: ['Aktywność Programu (Live)', 'Program Activity (Live)'],
  projectsModalTitle: ['Manager Projektów BIOTOP (.biotop.json)', 'BIOTOP Project Manager (.biotop.json)'],
  saveProjectBtn: ['💾 Zapisz obecny', '💾 Save current'],
  exportJsonBtn: ['⬇️ Eksportuj plik .biotop.json', '⬇️ Export .biotop.json'],
  importBodyBtn: ['📥 Wczytaj bryłę (STL, OBJ, GLB, 3MF)', '📥 Import a body (STL, OBJ, GLB, 3MF)'],
  importJsonBtn: ['⬆️ Wczytaj z dysku (.json, .zip)', '⬆️ Load from disk (.json, .zip)'],
  savedProjectsListLbl: ['Zapisane projekty na serwerze:', 'Saved projects on server:'],
  variantsModalTitle: ['🎨 Galeria Wariantów Konstrukcyjnych A / B / C', '🎨 Structural Variants Gallery A / B / C'],
  genVariantsBtn: ['⚡ Generuj 3 Warianty (Szybki Draft)', '⚡ Generate 3 Variants (Fast Draft)'],
  clearModelBtn: ['🧹 Wyczyść model', '🧹 Clear model'],
  variantsFromPromptLbl: ['🆕 Nowy z promptu', '🆕 New from prompt'],
  variantsModalIntro: [
    'Porównaj 3 odrębne strategie konstrukcyjne (Monokok, Diagrid/Kratownica, Auto-Supreme) na szybkim podglądzie Draft, zanim uruchomisz pełny HD.',
    'Compare 3 distinct structural strategies (Monocoque, Diagrid/Truss, Auto-Supreme) in fast Draft preview before running full HD.'
  ],
  badgeNew: ['✨ NOWOŚĆ', '✨ NEW'],
  matCardTitle: ['Materiał & Kompozyt', 'Material & Composite'],
  morfoSpotlightTitle: ['MorfoPilot AI — Konsultant & Edytor Sceny', 'MorfoPilot AI — Consultant & Scene Editor'],
  morfoSpotlightSub: [
    'Rozmawiaj o fizyce, diagnozuj MES/DfAM lub podaj dowolne polecenie (np. zmień materiał, odchudź, sprawdź druk 3D).',
    'Discuss physics, diagnose FEM/DfAM, or type any command (e.g. switch material, lighten, check 3D print).'
  ],
  morfoSpotlightPlaceholder: [
    'Polecenie dla MorfoPilota (Enter), np. zmień materiał na Ti64...',
    'Command for MorfoPilot (Enter), e.g. switch material to Ti64...'
  ],
  morfoSpotlightOpen: ['Otwórz Copilot (Ctrl+K)', 'Open Copilot (Ctrl+K)'],
  morfoChipDiag: ['🔬 Diagnoza MES', '🔬 FEM Diagnosis'],
  morfoChipPrint: ['🖨️ Ocena Druku 3D', '🖨️ 3D Print Audit'],
  morfoChipGa: ['🧬 Pomysł GA', '🧬 GA Ideas'],
  chkExactCadLbl: ['Dokładne wycięcia B-Rep CAD (manifold3d)', 'Exact B-Rep CAD booleans (manifold3d)'],
  chkFlatBaseLbl: ['Płaska podstawa (Z = Zmin)', 'Flat base cut (Z = Zmin)'],
  chkWolffAlignLbl: ['Wyrównaj mikrostrukturę do linii Wolffa', 'Align microstructure to Wolff stress lines'],
  chkMurrayVascularLbl: ['Kanały naczyniowe Murraya (r₀³ = r₁³ + r₂³)', "Murray's Law vascular channels (r₀³ = r₁³ + r₂³)"],
  vascularRootLbl: ['Średnica pnia naczyniowego [mm]', 'Vascular root diameter [mm]'],
  gaCardTitle: [
    '🧠 Eksploracja Neuronowa & Genetyka (SGLD + GA • NSGA-II Pareto & MAP-Elites)',
    '🧠 Neural Exploration & Genetics (SGLD + GA • NSGA-II Pareto & MAP-Elites)'
  ],
  gaStatusPill: ['Stochastyczny MES', 'Stochastic FEM'],
  gaCardDesc: [
    'Kontrolowane zakłócenia (Cosine Annealing + Spatial Dropout) oraz wielokryterialna ewolucja NSGA-II Pareto + MAP-Elites eksplorują różnorodne nisze topologii.',
    'Controlled perturbations (Cosine Annealing + Spatial Dropout) and multi-objective NSGA-II Pareto + MAP-Elites explore diverse topology niches.'
  ],
  organRecipeTitle: ['🧬 Przepis na Organ & „Reality Bridge”', '🧬 Organ Recipe & “Reality Bridge”'],
  organRecipeDesc: [
    'Eksportuj ciągłe pole 3D, trajektorie naprężeń Wolffa oraz wielomateriałowy pakiet Organ Recipe — albo skalibruj profil drukarki płytką próbek 3-w-1.',
    'Export the continuous 3D density field, Wolff stress trajectories, and multi-material Organ Recipe bundle — or calibrate your printer with the 3-in-1 coupon plate.'
  ],
  dlFieldNpz: ['🧲 Pole 3D (.npz)', '🧲 3D Field (.npz)'],
  dlWolffJson: ['🦴 Linie Wolffa (.json)', '🦴 Wolff Lines (.json)'],
  dlOrganRecipeZip: ['🧬 Przepis na Organ (.zip)', '🧬 Organ Recipe (.zip)'],
  dlCalCouponsBtn: ['📐 Pobierz Próbki 3-w-1 (STL)', '📐 Download 3-in-1 Coupons (STL)'],
  calInputsTitle: ['Kalibracja pomiarowa suwmiarką', 'Caliper measurement calibration'],
  calMeasuredWallLbl: ['Ścianka zmierzona [mm]', 'Measured wall [mm]'],
  calNominalWallLbl: ['Ścianka nominalna [mm]', 'Nominal wall [mm]'],
  calMeasuredSpanLbl: ['Rozpiętość zmierzona [mm]', 'Measured span [mm]'],
  calNominalSpanLbl: ['Rozpiętość nominalna [mm]', 'Nominal span [mm]'],
  seamGapNote: ['0,10 mm w płatkach i szwie pancerza, 0,20 mm w fali i płaskim cięciu. Kalibracja drukarki ma pierwszeństwo. 0,10 pasowało w jednej próbie: PLA, szwy ok. 10 mm. Dla innej drukarki lub materiału najpierw wydrukuj małą próbę.', '0.10 mm in petals and shell sutures, 0.20 mm in waves and plain cuts. A printer calibration comes first. 0.10 fitted in one test print: PLA, seams of about 10 mm. For another printer or material print a small sample first.'],
  boneCoreLbl: ['Środek jak w kości', 'A middle like in a bone'],
  boneLighter: ['lżej', 'lighter'],
  boneStronger: ['mocniej', 'stronger'],
  boneCoreNote: ['Pusto tam, gdzie siły są małe; pełno przy łączeniach, śrubach i w cienkich szyjkach. Drukuj ze 100% wypełnienia, bo pustki są już w pliku. Małe i cienkie części zostają pełne.', 'Hollow where the forces are small; full at joints, screws and in thin necks. Print with 100% infill, because the hollows are already in the file. Small and thin parts stay full.'],
  boneMore: ['Więcej', 'More'],
  boneSkin: ['Skóra [mm]', 'Skin [mm]'],
  bonePores: ['Pustego do [%]', 'Hollow up to [%]'],
  boneMesh: ['Oczka [mm]', 'Pores [mm]'],
  boneMoreNote: ['Puste pole: program dobiera do grubości części i dyszy. Suwaki wnętrza bryły z generatora kształtują całą bryłę przed podziałem; te działają tylko na gotowe części do druku.', 'An empty field: the program picks by the thickness of the part and the nozzle. The sliders for the inside of a generated body shape the whole body before the split; these work only on the finished parts for printing.'],
  seamLookNote: ['Dotyczy pąka, liany i kielicha. Zaczepiają wtedy słabiej, więc sklej je. Gdzie gałąź jest za cienka, szew zostaje widoczny i program poda powód.', 'For the bud, the liana and the calyx. They hook less then, so glue them. Where a branch is too thin, the seam stays visible and the program says why.'],
  notMeasuredPh: ['nie mierzono', 'not measured'],
  calSeamFitLbl: ['Najlepszy luz szwu [mm]', 'Best seam clearance [mm]'],
  calOverhangMaxLbl: ['Czysty nawis maks. [°]', 'Max clean overhang [°]'],
  calStrengthFactorLbl: ['Współczynnik wytrzymałości Z', 'Z strength factor'],
  calSubmitBtn: ['📏 Kalibruj profil', '📏 Calibrate profile'],
  btnWolffLines: ['🦴 Linie Wolffa', '🦴 Wolff Lines'],
  btnGizmos3D: ['🎛️ Gizma 3D', '🎛️ 3D Gizmos'],
  btnGrowthTimeline: ['🌱 Wzrost 3D', '🌱 Growth 3D'],
  btnShowcase: ['🔄 Obrotówka', '🔄 Turntable'],
  btnSpecimenReport: ['📜 Karta Okazu', '📜 Specimen Card'],
  cinemaBtn: ['🎬 Tryb Kino', '🎬 Cinema Mode'],
  recordVideoBtn: ['🎥 Nagraj HD Wideo', '🎥 Record HD Video'],
  cinemaExitBtn: ['✕ Wyjdź (Esc)', '✕ Exit (Esc)'],
  growthScrubberLbl: ['Morfogeneza', 'Morphogenesis'],
  femEigenfreqLbl: ['Drgania własne f₁ [Hz]', 'Eigenfrequency f₁ [Hz]'],
  femBucklingLbl: ['Wyboczenie λ_crit', 'Buckling λ_crit'],
  btnBreedSelected: ['🧬 Krzyżuj 2 Wybrane', '🧬 Breed 2 Selected'],
  copilotOpenBtn: ['🧬 MorfoPilot AI', '🧬 MorfoPilot AI'],
  copilotModalTitle: ['🧬 BioTop MorfoPilot AI', '🧬 BioTop MorfoPilot AI'],
  copilotInputPlaceholder: [
    "Wpisz polecenie Studio lub pytanie, np. 'pokaż linie Wolffa i tryb kino', 'druk 3D Creality K1'...",
    "Type a Studio command or question, e.g. 'show Wolff lines and cinema mode', '3D print Creality K1'...",
  ],
  copilotSendBtn: ['▶ Wykonaj', '▶ Run'],
  copilotVisionLbl: ['👁️ Widok 3D', '👁️ 3D View'],
  copilotAutoExecLbl: ['⚡ Auto-akcje', '⚡ Auto-actions'],
  copilotProviderLbl: ['Model AI:', 'AI model:'],
  copilotChipWolff: ['🦴 Wolff + Kino', '🦴 Wolff + Cinema'],
  copilotChipPrint: ['🖨️ Druk 3D Creality K1', '🖨️ 3D Print Creality K1'],
  copilotChipGa: ['🧬 Ewolucja GA', '🧬 GA Evolution'],
  copilotChipDiag: ['🩺 Zdiagnozuj i napraw', '🩺 Diagnose & Fix'],
  copilotStatusIdle: [
    'Gotowy — wpisz lokalną komendę lub zapytanie AI (↑/↓ historia, Esc zamyka)',
    'Ready — type a local Studio command or AI query (↑/↓ history, Esc closes)',
  ],
  copilotMemTitle: ['🧠 Pamięć Projektanta', '🧠 Designer Memory'],
  copilotMemScopeLbl: ['Preferowany tryb', 'Preferred scope'],
  copilotMemPrinterLbl: ['Preferowana drukarka', 'Preferred printer'],
  copilotMemMaterialLbl: ['Preferowany materiał', 'Preferred material'],
  copilotMemPatternLbl: ['Preferowany wzorzec bio', 'Preferred bio pattern'],
  copilotMemSfLbl: ['Domyślny cel SF', 'Default target SF'],
  copilotMemNotesLbl: ['Notatki i reguły projektowe', 'Design notes & rules'],
  copilotMemSaveBtn: ['💾 Zapisz pamięć', '💾 Save memory'],
  modeWebChatBtn: ['💬 Zwykły Czat AI', '💬 Web AI Chat'],
  mainPromptHeroTitle: ['🌱 Stwarzanie ze słowa (Główny Prompt)', '🌱 Create from Words (Main Prompt)'],
  providerBadgeAutoDir: ['Auto-Reżyser', 'Auto-Director'],
  wcHeadNote: [
    '💬 Praca przez zwykłe okno czatu (bez kluczy API). Tryby API są wygaszone.',
    '💬 Works with a regular web AI chat (no API keys). API controls are disabled.',
  ],
  wcTypeNew3d: ['🆕 Nowy 3D', '🆕 New 3D'],
  wcTypeRefine3d: ['🔧 Poprawka v1→v2', '🔧 Refine v1→v2'],
  wcTypeImage: ['🖼️ Obraz / Render', '🖼️ Image / Render'],
  wcImgConcept: ['🎨 Koncept 2D → 3D', '🎨 2D Concept → 3D'],
  wcImgRender3d: ['📸 Render 3D', '📸 3D Render'],
  wcCopy3dPng: ['📋 Kopiuj obraz 3D', '📋 Copy 3D image'],
  wcDownload3dPng: ['⬇️ Pobierz PNG 3D', '⬇️ Download 3D PNG'],
  wcCopyPacket: ['📋 Kopiuj pakiet dla czatu', '📋 Copy chat packet'],
  wcUniversalPlaceholder: [
    'Wklej odpowiedź z czatu: JSON modelu/poprawki LUB obrazek (Ctrl+V) albo kliknij poniżej aby wybrać plik...',
    'Paste chat reply: model/refinement JSON OR image (Ctrl+V), or click below to pick a file...',
  ],
  wcImgPreviewLbl: ['Obraz dołączony jako referencja 3D', 'Image attached as 3D reference'],
  wcPickFile: ['🖼️ Wczytaj obraz', '🖼️ Load image'],
  wcApplyReply: ['🚀 Zastosuj odpowiedź z czatu', '🚀 Apply chat reply'],
  seedsLabel: ['Ziarna inspiracji (bioniczno-matematyczne):', 'Inspiration seeds (bionic-mathematical):'],
  recipesLabel: ['Zapisane receptury / fuzje:', 'Saved recipes / fusions:'],
  prioritiesSummary: ['Priorytety (opcjonalnie)', 'Priorities (optional)'],
  moreAiToolsSummary: [
    '🧰 Więcej narzędzi AI (Warianty, Krytyk, Pętla, Obraz, JSON)',
    '🧰 More AI Tools (Variants, Critic, Loop, Image, JSON)',
  ],
  btnAiNewLoop: ['⚙️ Pełna Pętla AI', '⚙️ Full AI Loop'],
  btnOpenChatImage: ['🖼️ Obraz z Czatu AI', '🖼️ Image from AI Chat'],
  critiqueBtn: ['🧐 Krytyk 4-rzutowy', '🧐 4-View Critic'],
  aiDecisionsTitle: ['🧬 Decyzje AI & Autofuzja Strategii Natury', '🧬 AI Decisions & Nature Strategy Autofusion'],
  btnWizEdit: ['✏️ Zmień', '✏️ Edit'],
  editInBionicsBtn: ['🎛️ Edytuj w Bionice', '🎛️ Edit in Morphology'],
  wizPresetOrganic: ['🌿 Organiczne', '🌿 Organic'],
  wizPresetHybrid: ['⚖️ Hybryda 50/50', '⚖️ Hybrid 50/50'],
  wizPresetMath: ['🔷 Matematyczne', '🔷 Mathematical'],
  wizPresetOpenwork: ['🪶 Ażurowe', '🪶 Openwork'],
  aiOverridesSummary: [
    '🎚️ Proporcje autofuzji strategii & Przypięte parametry',
    '🎚️ Strategy Autofusion Weights & Pinned Parameters',
  ],
  ovWeightsTitle: ['Proporcje autofuzji strategii natury:', 'Nature strategy autofusion weights:'],
  resetAutoOverridesBtn: ['↺ Przywróć pełne Auto', '↺ Restore full Auto'],
  btnCardAutoGen: ['🚀 Generuj z tym planem', '🚀 Generate with this plan'],
  btnSaveRecipe: ['💾 Zapisz recepturę', '💾 Save recipe'],
  wizMetMassLbl: ['Masa', 'Mass'],
  wizMetCoreLbl: ['Rdzeń', 'Core'],
  wizMetBoneIdxLbl: ['Indeks Kości', 'Bone Index'],
  dimStage1Title: ['📐 Etap 1: Wymiary & Gabaryty (mm)', '📐 Stage 1: Dimensions & Bounds (mm)'],
  advTechSummary: [
    '⚙️ Parametry szczegółowe (silnik AI, referencje, pętla, presety)',
    '⚙️ Advanced parameters (AI engine, references, loop, presets)',
  ],
  advAiLoopTitle: ['Silnik AI & Tryb Pętli', 'AI Engine & Loop Mode'],
  advAiEngineLbl: [
    'Silnik AI (Abonamenty, Antigravity MCP lub lokalny):',
    'AI Engine (Subscriptions, Antigravity MCP, or local):',
  ],
  advRefsLbl: ['Zdjęcia & Wideo Referencyjne:', 'Reference Photos & Video:'],
  advForceFullItersLbl: ['Wymuś pełne N iteracji', 'Force full N iterations'],
  advCriticSameOpt: ['Ten sam model co Budowniczy / Automatyczny', 'Same model as Builder / Automatic'],
  cancelBtn: ['⛔ Anuluj', '⛔ Cancel'],
  matCatAll: ['Wszystkie', 'All'],
  matCatIndustrial: ['🏭 Przemysł / 3D', '🏭 Industrial / 3D'],
  matCatFoam: ['🧽 Piany', '🧽 Foams'],
  matCatFuture: ['🚀 Przyszłościowe', '🚀 Future Tech'],
  matStructMono: ['🧱 Monomateriał', '🧱 Monomaterial'],
  matStructComposite: ['🧪 Powłoka + Rdzeń', '🧪 Skin + Core'],
  matStructFormwork: ['🏗️ Szalunek / Odlew', '🏗️ Formwork / Cast'],
  coreFillMatLbl: [
    '🧪 Materiał rdzenia (piany / żywice / Future Tech):',
    '🧪 Core fill material (foams / resins / Future Tech):',
  ],
  coreFillSameOpt: ['Ten sam co powłoka zewnętrzna (monomateriał)', 'Same as outer skin (monomaterial)'],
  coreOptFoam: ['🧽 Piany strukturalne / metaliczne', '🧽 Structural / metallic foams'],
  coreOptFuture: ['🚀 Materiały przyszłości (TRL 2–5)', '🚀 Future materials (TRL 2–5)'],
  coreFillFutureBadge: [
    '🚀 MATERIAŁ PRZYSZŁOŚCI (KONCEPCYJNY) — rdzeń z technologii przyszłości (TRL 2–5)',
    '🚀 FUTURE MATERIAL (CONCEPTUAL) — future-tech core (TRL 2–5)',
  ],
  foamFiberReinfLbl: [
    '🧵 Zbrojenie Włóknami w Rdzeniu (CF/GF/CNT)',
    '🧵 Core Fiber Reinforcement (CF/GF/CNT)',
  ],
  fwConfigBtn: [
    '⚙️ Konfiguruj szalunek, wypełnienie i otwory →',
    '⚙️ Configure formwork, fill & ports →',
  ],
  bionicCoreMatShortcutMono: ['🧪 Materiał rdzenia: Monomateriał', '🧪 Core material: Monomaterial'],
  changeMaterialLinkBtn: ['Zmień materiał →', 'Change material →'],
  bionicAdvSummary: ['🌿 Organiczność & Zaawansowana Bionika (1–6)', '🌿 Organicity & Advanced Bionics (1–6)'],
  bioFilletLbl: ['1. 🌿 Bio-Fillet Matthecka (Węzły / Root Flare)', '1. 🌿 Mattheck Bio-Fillet (Nodes / Root Flare)'],
  bioMultiscaleLbl: ['2. 🧬 Hierarchia Wieloskalowa (Makro + Mezo)', '2. 🧬 Multiscale Hierarchy (Macro + Meso)'],
  bioStreamlineRibsLbl: ['3. ⚡ Żebra po Liniach Sił Głównych (Nervi)', '3. ⚡ Principal Force Streamline Ribs (Nervi)'],
  bioOrganicWarpLbl: ['4. 🌊 Organiczny Domain Warping & Tropizm', '4. 🌊 Organic Domain Warping & Tropism'],
  bioFenestrationLbl: ['5. 🪟 Bioniczne Fenestracje (Okna z Rantem)', '5. 🪟 Bionic Fenestrations (Rimmed Windows)'],
  bioTensegrityLbl: ['6. 🦴💪 Dwumateriałowy Mięsień+Kość (Tensegrity 2× STL)', '6. 🦴💪 Dual-Material Muscle+Bone (Tensegrity 2× STL)'],
  bioFullOrganicBtn: ['🌿 Pełna Organiczność', '🌿 Full Organicity'],
  bioMetalFoamBtn: ['🛡️ Metal + Piana CMF', '🛡️ Metal + CMF Foam'],
  bioDownloadTensZipBtn: ['📦 Pobierz 2× STL (Kość + Ścięgna TPU)', '📦 Download 2× STL (Bone + TPU Tendons)'],
  refineDockTitle: ['🛠️ Poprawki', '🛠️ Refinements'],
  refinePromptPlaceholder: ['Celowana poprawka modelu (Ctrl+Enter)...', 'Targeted model refinement (Ctrl+Enter)...'],
  refineApplyBtn: ['✨ Popraw', '✨ Refine'],
  refineVisualizeBtn: ['🖼️ Wizualizuj w Czacie', '🖼️ Visualize in Chat'],
  refineCompareBtn: ['📊 Porównaj przed/po', '📊 Compare before/after'],
  refineUndoBtn: ['↩️ Cofnij', '↩️ Undo'],
  refineBranchBtn: ['🌿 Rozgałęź', '🌿 Branch'],
  refineStartNewBtn: ['✨ Nowy od zera', '✨ Start fresh'],
  diagnoseFemAiBtn: ['🤖 Zdiagnozuj z AI', '🤖 Diagnose with AI'],
  diagnoseDfamAiBtn: ['🤖 Napraw DfAM z AI', '🤖 Fix DfAM with AI'],
  aiConnectBtn: ['🤖 Połącz AI', '🤖 Connect AI'],
  aiIntegrationMenuBtn: ['🤖 Integracja AI Agenta (MCP / llms.txt)', '🤖 AI Agent Integration (MCP / llms.txt)'],
  aiConnectTabBtn: ['🤖 Podłącz AI Agenta (Ścieżka / Prompt / MCP)', '🤖 Connect AI Agent (Path / Prompt / MCP)'],
  welcomeAiConnect: ['🤖 Połącz AI Agenta', '🤖 Connect AI Agent'],
  aiIntTitle: ['🤖 Połącz BioTop Studio ze swoim Agentem AI', '🤖 Connect BioTop Studio to Your AI Agent'],
  aiIntCloseBtn: ['✕ Zamknij', '✕ Close'],
  aiIntIntro: [
    'Wystarczy krok 1: skopiuj prompt i wklej go w czacie swojego agenta (Antigravity, Claude Code, Cursor, OpenClaw). Agent sam dopisze połączenie MCP i sprawdzi, czy działa. Pozostałe pola są do ręcznej konfiguracji.',
    'Step 1 is enough: copy the prompt and paste it into your agent chat (Antigravity, Claude Code, Cursor, OpenClaw). The agent adds the MCP connection itself and checks that it works. The other fields are for manual setup.',
  ],
  aiIntPromptLbl: ['1. Wklej to w czacie agenta AI:', '1. Paste this into your AI agent chat:'],
  aiIntCopyPromptBtn: ['📋 Kopiuj prompt', '📋 Copy prompt'],
  aiIntGuidePathLbl: ['2. Ścieżka do pliku instrukcji na dysku (do podania agentowi):', '2. Local guide file path (to pass to your agent):'],
  aiIntCopyPathBtn: ['📋 Kopiuj ścieżkę', '📋 Copy path'],
  aiIntOpenGuideBtn: ['📖 Otwórz', '📖 Open'],
  aiIntLlmsLbl: ['3. Adres /llms.txt (dla agentów z dostępem HTTP):', '3. /llms.txt URL (for HTTP-capable agents):'],
  aiIntCopyUrlBtn: ['📋 Kopiuj URL', '📋 Copy URL'],
  aiIntMcpLbl: ['4. Konfiguracja serwera MCP (biotopo-studio):', '4. MCP server configuration (biotopo-studio):'],
  aiIntMcpHint: [
    'Ręcznie w Antigravity: panel agenta → „…” → MCP Servers → Manage MCP Servers → View raw config. Wklej wpis „biotopo-studio” obok istniejących serwerów, zapisz i odśwież listę. BioTop musi być włączony.',
    'Manual setup in Antigravity: agent panel → “…” → MCP Servers → Manage MCP Servers → View raw config. Paste the “biotopo-studio” entry next to existing servers, save and refresh the list. BioTop must be running.',
  ],
  aiIntCopyMcpBtn: ['📋 Kopiuj JSON MCP', '📋 Copy MCP JSON'],
  aiBackdropBtn: ['✨ AI Tło', '✨ AI Backdrop'],
  engineSelectLbl: ['Silnik obliczeniowy (Classic / v2):', 'Compute engine (Classic / v2):'],
  engineShortLbl: ['⚙️ Silnik MES', '⚙️ FEM Engine'],
  engineBtnClassic: ['Classic', 'Classic'],
  engineBtnV2: ['v2 (beta)', 'v2 (beta)'],
  engineOptClassic: ['Classic (domyślny)', 'Classic (default)'],
  engineOptV2: ['v2 (beta)', 'v2 (beta)'],
  fcSolverLbl: ['Solver kontroli końcowej:', 'Final check solver:'],
  fcSolverOptAuto: ['Auto (Voxel-MG)', 'Auto (Voxel-MG)'],
  fcSolverOptMg: ['Voxel-MG', 'Voxel-MG'],
  fcSolverOptAmg: ['AMG-CG (klasyczny)', 'AMG-CG (classic)'],
  fcSolverOptDirect: ['Direct (SuperLU)', 'Direct (SuperLU)'],
  atlasBtn: ['← Nowy widok', '← New view'],
  atlasBtnTitle: ['Ten sam projekt w nowym, prostszym widoku', 'The same project in the new, simpler view'],
  aiModelsBtn: ['⚙️ Modele AI', '⚙️ AI Models'],
  aiModelsBtnTitle: [
    'Konfiguruj modele AI, abonamenty (Claude, ChatGPT) i klucze API',
    'Configure AI models, subscriptions (Claude, ChatGPT) and API keys',
  ],
  aiModelsQuickTitle: [
    'Konfiguruj modele AI, abonamentowe CLI/mosty i klucze API',
    'Configure AI models, subscription CLI/bridges and API keys',
  ],
  aiEngineShortTitle: ['Silnik AI', 'AI Engine'],
  morfoAiEngineTitle: ['Silnik AI dla MorfoPilot AI', 'AI Engine for MorfoPilot AI'],
  aiSettingsModalTitle: [
    '⚙️ Modele AI, Abonamenty CLI i Klucze API',
    '⚙️ AI Models, CLI Subscriptions & API Keys',
  ],
  aiRefreshBtn: ['🔄 Odśwież', '🔄 Refresh'],
  aiRefreshTitle: ['Sprawdź jeszcze raz, które AI działają', 'Check again which AIs work'],
  aiCloseBtn: ['✕ Zamknij', '✕ Close'],
  aiSaveRefreshBtn: ['💾 Zapisz do .env i odśwież silniki', '💾 Save to .env & refresh engines'],
  aiSetSubHead: ['💳 Twoje konta i modele lokalne (bez opłat za tokeny API)', '💳 Your accounts and local models (no API token fees)'],
  aiSetSubText: [
    'Tu wybierasz, z czego korzysta BioTop. Wystarczy jedna pozycja, resztę możesz pominąć.',
    'Choose what BioTop can use. One item is enough, you can skip the rest.',
  ],
  aiSetKeysHead: ['🔑 Klucze API (opcjonalnie, płatne za tokeny, zapis do .env)', '🔑 API keys (optional, paid per token, saved to .env)'],
  aiSetEnvLbl: ['Plik konfiguracji na tym komputerze:', 'Configuration file on this computer:'],
  aiSetEnvHint: ['Zostaw pole puste, aby nie zmieniać istniejącego klucza, albo kliknij ✕, aby go usunąć.', 'Leave a field empty to keep the current key, or click ✕ to remove it.'],
  aiSetBridgeLbl: ['Katalog mostu Grok Bot', 'Grok Bot bridge folder'],
  aiSetKeyClear: ['Usuń klucz z .env', 'Remove the key from .env'],
  aiSetBridgeClear: ['Przywróć domyślny', 'Restore default'],
  aiSetTestBtn: ['🔌 Testuj połączenie', '🔌 Test connection'],
  aiSetFooterLbl: ['🔌 REST API i MCP na tym komputerze:', '🔌 REST API and MCP on this computer:'],
};

const I18N_TEXT_PAIRS = [
  ['🌌 Granatowe', '🌌 Navy blue'],
  ['🎄 Święta', '🎄 Christmas'],
  ['🌿 Ogród', '🌿 Garden'],
  ['🛋️ Pokój', '🛋️ Room'],
  ['🔬 Laboratorium', '🔬 Lab'],
  ['🏛️ Galeria', '🏛️ Gallery'],
  ['🌑 Studio Ciemne', '🌑 Dark Studio'],
  ['☀️ Studio Jasne', '☀️ Light Studio'],
  ['🖼️ Własne / AI', '🖼️ Custom / AI'],
  ['Krok 1: Charakter Konstrukcji (AI + MES)', 'Step 1: Structural Character (AI + FEM)'],
  ['Charakter bioniczny (wzór natury):', 'Bionic character (nature pattern):'],
  ['Forma konstrukcyjna:', 'Structural form:'],
  ['Ekspansja Przestrzenna 3D (Poza Standardem):', '3D Spatial Expansion (Beyond Standard):'],
  ['Swoboda Przestrzenna 3D (Poza Obrysem)', '3D Spatial Freedom (Beyond Envelope)'],
  ['Ekspresja Bioniczna / Fantazja AI:', 'Bionic Expression / AI Flair:'],
  ['Ekspresja Bioniczna / Fantazja AI', 'Bionic Expression / AI Flair'],
  ['🌌 Wymuś Przestrzenną 3D (Przełam Standardowy Obrys)', '🌌 Force 3D Spatial Structure (Break Standard Envelope)'],
  ['Auto-dobierz metodę MES do charakteru', 'Auto-select FEM method by character'],
  ['🌟 Auto: Weź wszystko co najlepsze (MES + Fuzja Strategii)', '🌟 Auto: Best-of-All (FEM + Strategy Fusion)'],
  ['☑️ Miksuj formy konstrukcyjne', '☑️ Mix structural forms'],
  ['☑️ Miksuj prawa MES', '☑️ Mix FEM laws'],
  ['☑️ Miksuj wzory natury', '☑️ Mix nature patterns'],
  ['☑️ Miksuj strategie natury', '☑️ Mix nature strategies'],
  ['Wyczyść', 'Clear'],
  ['Docelowa wytrzymałość (min. SF):', 'Target strength (min. SF):'],
  ['🧱 Powłoka Pełna', '🧱 Solid Shell'],
  ['🕸️ Ażurowa Sieć', '🕸️ Openwork Lattice'],
  ['🦴 Kratownica 3D', '🦴 3D Truss'],
  ['🐚 Egzoszkielet', '🐚 Exoskeleton'],
  ['🛡️ Sandwich 3D', '🛡️ 3D Sandwich'],
  ['🌌 Hiper-3D', '🌌 Hyper-3D'],
  ['🫧 FGM Gradient', '🫧 FGM Gradient'],
  ['🔷 Geodezyjna', '🔷 Geodesic'],
  ['🪶 Monokok Isogrid', '🪶 Isogrid Monocoque'],
  ['🕸️ Membrana', '🕸️ Membrane'],
  ['🛡️ Von Mises ≤ σ', '🛡️ Von Mises ≤ σ'],
  ['🦴 Prawo Wolffa', '🦴 Wolff’s Law'],
  ['🌳 SKO Mattheck', '🌳 Mattheck SKO'],
  ['⚙️ SIMP Sztywność', '⚙️ SIMP Stiffness'],
  ['🦴 Kość Wolffa', '🦴 Wolff Bone'],
  ['🌿 Liść SKO', '🌿 SKO Leaf'],
  ['🌳 Korzenie', '🌳 Roots'],
  ['🎋 Bambus', '🎋 Bamboo'],
  ['🐝 Okrzemki Hex', '🐝 Hex Diatom'],
  ['🐚 Nautilus', '🐚 Nautilus'],
  ['🧽 Euplectella', '🧽 Euplectella'],
  ['🦞 Bouligand', '🦞 Bouligand'],
  ['🧬 Voronoi 3D', '🧬 Voronoi 3D'],
  ['🦋 Gyroid', '🦋 Gyroid'],
  ['🪸 Schwarz-P', '🪸 Schwarz-P'],
  ['🔄 Przebuduj Obecny Model w Tym Charakterze (Post-Factum MES + 3D)', '🔄 Rebuild Current Model in This Character (Post-Factum FEM + 3D)'],
  ['Opisz co chcesz zaprojektować', 'Describe what you want to design'],
  ['Silnik AI (Abonamenty, Antigravity MCP lub lokalna karta):', 'AI Engine (Subscriptions, Antigravity MCP or local GPU):'],
  ['Model AI:', 'AI Model:'],
  ['Myślenie / Effort:', 'Thinking / Effort:'],
  ['Zdjęcia & Wideo Referencyjne (Bionika, Szkice, Rzuty):', 'Reference Photos & Video (Bionics, Sketches, Views):'],
  ['📷 Przeciągnij zdjęcia/wideo, kliknij lub wklej (Ctrl+V)', '📷 Drag images/video, click or paste (Ctrl+V)'],
  ['Ostatnie referencje:', 'Recent references:'],
  ['🔄 Praca etapowa w pętli (Wytwórz → Oceń → Popraw)', '🔄 Iterative design loop (Build → Critique → Refine)'],
  ['Liczba iteracji pętli:', 'Loop iterations:'],
  ['Wymuś pełne N iteracji (głęboka korekta nawet po spełnieniu bazowych norm)', 'Force full N iterations (deep refinement even after passing baseline)'],
  ['Rola Krytyka (Multi-Agent):', 'Critic Role (Multi-Agent):'],
  ['🤖 Wyślij Zadanie do Antigravity MCP', '🤖 Send Task to Antigravity MCP'],
  ['✨ Nowy Projekt AI', '✨ New AI Project'],
  ['🔧 Zmień Obecny', '🔧 Refine Current'],
  ['🎨 Warianty A/B/C', '🎨 Variants A/B/C'],
  ['📋 Eksport / Import JSON', '📋 Export / Import JSON'],
  ['🔗 Użyj SuperGrok / Antigravity / Czat Web (Kopiuj-Wklej JSON)', '🔗 Use SuperGrok / Antigravity / Web Chat (Copy-Paste JSON)'],
  ['Pętla Projektowa: Wytwórz → Oceń → Popraw', 'Design Loop: Build → Critique → Refine'],
  ['Etap 1: Wymiary & Gabaryty (mm)', 'Stage 1: Dimensions & Bounds (mm)'],
  ['Zachowaj średnice otworów (M4–M10)', 'Preserve hole diameters (M4–M10)'],
  ['📐 Zastosuj Wymiary & Pokaż Szkic (Etap 1)', '📐 Apply Dimensions & Show Sketch (Stage 1)'],
  ['Szybkie Wzorce Startowe (Presety)', 'Quick Starter Presets'],
  ['Materiał Konstrukcyjny (MES + Druk 3D)', 'Structural Material (FEM + 3D Print)'],
  ['Grawitacja i Ciężar Własny', 'Gravity & Self-Weight'],
  ['Przyspieszenie grawitacyjne', 'Gravitational acceleration'],
  ['Przeciążenie dynamiczne (Manewry / Udary)', 'Dynamic overload factor (Shock / Maneuver)'],
  ['Ciężar Użytkowy i Obciążenia Zewnętrzne', 'Live Load & External Forces'],
  ['Siła robocza / nacisk główny [N]', 'Working force / primary load [N]'],
  ['Kierunek głównego obciążenia', 'Primary load direction'],
  ['Śnieg [kPa]', 'Snow [kPa]'],
  ['Wiatr [kPa]', 'Wind [kPa]'],
  ['Kierunek wiatru', 'Wind direction'],
  ['Auto-przeliczanie suwaków', 'Auto-rebuild on slider change'],
  ['⚡ Przelicz MES 3D', '⚡ Run 3D FEM'],
  ['Algorytm MES & Wzorzec Natury', 'FEM Algorithm & Nature Pattern'],
  ['Algorytm MES & Morfologia Bioniczna', 'FEM Algorithm & Bionic Morphology'],
  ['🌟 Auto-Fuzja', '🌟 Auto-Fusion'],
  ['🥚 Gładka', '🥚 Smooth'],
  ['🛡️ Von Mises ≤ σ', '🛡️ Von Mises ≤ σ'],
  ['🌳 SKO Mattheck', '🌳 Mattheck SKO'],
  ['⚙️ SIMP', '⚙️ SIMP'],
  ['🧱 Pełna', '🧱 Solid'],
  ['🕸️ Ażur', '🕸️ Lattice'],
  ['🦴 Kratownica', '🦴 Truss'],
  ['🛡️ Sandwich', '🛡️ Sandwich'],
  ['🌌 Hiper-3D', '🌌 Hyper-3D'],
  ['🫧 FGM', '🫧 FGM'],
  ['🔷 Diagrid', '🔷 Diagrid'],
  ['🪶 Monokok', '🪶 Monocoque'],
  ['🕸️ Membrana', '🕸️ Membrane'],
  ['🦴 Kość', '🦴 Bone'],
  ['🐝 Hex', '🐝 Hex'],
  ['✴️ Auksetyk', '✴️ Auxetic'],
  ['🦴 Rdzeń kostny', '🦴 Bone core'],
  ['🌀 TPMS', '🌀 TPMS'],
  ['🫧 Spinodoid/Voronoi', '🫧 Spinodoid/Voronoi'],
  ['🪶 Ptasi/Przegrody', '🪶 Avian/Septa'],
  ['⭕ Pusta powłoka', '⭕ Hollow shell'],
  ['🔺 Mikrokratownica', '🔺 Micro-truss'],
  ['🧬 Gradient FGM', '🧬 FGM Gradient'],
  ['🌿 Naczynia Murraya', '🌿 Murray Vessels'],
  ['🧽 Piana / CMF', '🧽 Foam / CMF'],
  ['🧵 Piana zbrojona', '🧵 Fiber Foam'],
  ['🪨 Monolit', '🪨 Monolith'],
  ['Typ Konstrukcji (Forma Przestrzenna):', 'Construction Type (Spatial Form):'],
  ['Mikrostruktura (Wzór Natury / TPMS):', 'Microstructure (Nature Pattern / TPMS):'],
  ['🌟 Auto-Fuzja Form (Optymalna Hybryda)', '🌟 Auto-Fusion Forms (Optimal Hybrid)'],
  ['🕸️ Ażurowa / Otwarta Sieć', '🕸️ Openwork / Porous Lattice'],
  ['🦴 Szkieletowa Kratownica 3D', '🦴 Skeletal 3D Truss'],
  ['🐚 Egzoszkielet (Wydrążona + Żebra)', '🐚 Exoskeleton (Hollow + Outer Ribs)'],
  ['🛡️ Podwójna Powłoka Sandwich 3D', '🛡️ Double-Skin 3D Sandwich'],
  ['🌌 Hiper-Przestrzenna 3D (Poza Obrysem)', '🌌 Hyper-Spatial 3D (Beyond Envelope)'],
  ['🫧 Komórkowa Gradientowa (FGM)', '🫧 Graded Cellular (FGM)'],
  ['🔷 Geodezyjna Powłoka Diagrid', '🔷 Geodesic Diagrid Shell'],
  ['🪶 Monokok Żebrowany (Isogrid)', '🪶 Ribbed Monocoque (Isogrid)'],
  ['🕸️ Membrana Napięta & Łuki (Frei Otto / Gaudí)', '🕸️ Tensioned Membrane & Arches (Frei Otto / Gaudí)'],
  ['🌿 Rośliny: Unerwienie Liścia (Victoria)', '🌿 Plants: Leaf Venation (Victoria)'],
  ['🎋 Rośliny: Łodyga Bambusa (Fibonacciego)', '🎋 Plants: Bamboo Stem (Fibonacci)'],
  ['🐝 Plastry Miodu & Okrzemki', '🐝 Honeycomb & Diatoms'],
  ['🧽 Gąbka Szklana Euplectella', '🧽 Euplectella Glass Sponge'],
  ['🦞 Skorupa Bouliganda (Helikoidalna)', '🦞 Bouligand Cuticle (Helicoidal)'],
  ['🦴 Kość Gąbczasta / Trabekularna', '🦴 Trabecular / Cancellous Bone'],
  ['💎 Schwarz-D Diament (TPMS)', '💎 Schwarz-D Diamond (TPMS)'],
  ['〰️ Spinodoid (Anizotropowy)', '〰️ Spinodoid (Anisotropic)'],
  ['✴️ Auksetyk (Ujemny Poisson)', '✴️ Auxetic (Negative Poisson)'],
  ['🥚 Gładka Forma (Bez faktury)', '🥚 Smooth Form (No texture)'],
  ['🧽 Piana strukturalna / metaliczna (PU / Alporas / CMF)', '🧽 Structural / metallic foam (PU / Alporas / CMF)'],
  ['🧵 Piana zbrojona włóknami (CF / GF / CNT)', '🧵 Fiber-reinforced foam (CF / GF / CNT)'],
  ['🧽 Piana strukturalna / metaliczna (PU / CMF)', '🧽 Structural / metallic foam (PU / CMF)'],
  ['🫧 Ekspansja Struktur Wewnętrznych (Gąbczastość)', '🫧 Internal Structure Expansion (Pneumatic)'],
  ['Tryb Ekspansji Rdzenia:', 'Core Expansion Mode:'],
  ['🎯 Adaptacyjna MES (Naprężenia + ochrona gniazd)', '🎯 FEM Adaptive (Stress + socket protection)'],
  ['⚖️ Izomasowa (Stała masa, maks. moment bezwładności)', '⚖️ Iso-Mass (Constant mass, max moment of inertia)'],
  ['🫧 Równomierna (Pełne pogrubienie pneumatyczne)', '🫧 Uniform (Full pneumatic thickening)'],
  ['🪶 Wzmocnienie Ptasim Rdzeniem (Przegrody)', '🪶 Avian Core Reinforcement (Septa)'],
  ['🦴 Gradient Epifiza–Trzon (gęste nasady → pneumatyczny trzon)', '🦴 Epiphysis–Diaphysis Gradient (dense ends → pneumatic shaft)'],
  ['📐 Kierunkowa ekspansja zginania (przekrój owalny / dwuteowy)', '📐 Anisotropic bending expansion (oval / I-beam section)'],
  ['🌟 Auto-Fuzja Strategii', '🌟 Auto-Fusion Strategies'],
  ['🪶 Ptasia Kość', '🪶 Avian Bone'],
  ['Parametry Geometrii & Siatki HD', 'Geometry & HD Mesh Parameters'],
  ['Jakość Siatki (Etap 3):', 'Mesh Quality (Stage 3):'],
  ['Szum wczesnej eksploracji (SGLD)', 'Early exploration noise (SGLD)'],
  ['Spatial Dropout (losowe tłumienie wokseli)', 'Spatial Dropout (random voxel damping)'],
  ['Ziarno eksploracji (Seed):', 'Exploration Seed:'],
  ['🎲 Losuj seed', '🎲 Random seed'],
  ['🧬 Włącz Algorytm Genetyczny (Memetic GA)', '🧬 Enable Genetic Algorithm (Memetic GA)'],
  ['Populacja:', 'Population:'],
  ['Pokolenia:', 'Generations:'],
  ['Mutacja adaptacyjna (GA)', 'Adaptive mutation (GA)'],
  ['🧬 Uruchom Ewolucję Genetyczną (GA + SGLD)', '🧬 Run Genetic Evolution (GA + SGLD)'],
  ['🌙 Księżyc', '🌙 Moon'],
  ['Przeciążenie dynamiczne', 'Dynamic overload factor'],
  ['Uwzględnij ciężar własny konstrukcji', 'Include structural self-weight'],
  ['Mnożnik skali ciężaru własnego', 'Self-weight scale multiplier'],
  ['Ciężar użytkowy (Masa)', 'Live load (Mass)'],
  ['Skaluj ciężar użytkowy z grawitacją (F = m·g)', 'Scale live load with gravity (F = m·g)'],
  ['Luz montażowy szwu', 'Seam mounting clearance'],
  ['Wygląd szwów:', 'Look of the seams:'],
  ['Widoczne: płatki widać na skórze', 'Visible: petals show on the skin'],
  ['Schowane: płatki w środku, na zewnątrz jedna linia', 'Hidden: petals inside, one line outside'],
  ['Wyzwalacz:', 'When to split:'],
  ['Liczba modułów:', 'Number of modules:'],
  ['Własne cięcie (oś):', 'Cut of your own (axis):'],
  ['Offset cięcia (mm):', 'Position of the cut (mm):'],
  ['Gdy przekroczy stół', 'When it outgrows the bed'],
  ['Celowy podział modułowy', 'Into modules on purpose'],
  ['Oś X', 'X axis'],
  ['Oś Y', 'Y axis'],
  ['Oś Z', 'Z axis'],
  ['Luz w szwach dobiera program', 'The program picks the gap in the seams'],
  ['Piana PU Strukturalna (80 kg/m³)', 'Structural PU Foam (80 kg/m³)'],
  ['Piana PU zbrojona Włóknem Węglowym', 'Carbon-Fiber Reinforced PU Foam'],
  ['Piana Syntaktyczna Epoksyd-Mikrosfery', 'Syntactic Epoxy-Microsphere Foam'],
  ['Piana Aluminiowa Alporas (420 kg/m³)', 'Alporas Aluminum Foam (420 kg/m³)'],
  ['Żywica Epoksydowa Odlewnicza', 'Casting Epoxy Resin'],
  ['🚀 CMF Kompozytowa Piana Stalowa (TRL 4)', '🚀 CMF Composite Steel Foam (TRL 4)'],
  ['🚀 CMF Kompozytowa Piana Tytanowa (TRL 3)', '🚀 CMF Composite Titanium Foam (TRL 3)'],
  ['🚀 Aerożel Grafenowo-Polimerowy (TRL 2)', '🚀 Graphene-Polymer Aerogel (TRL 2)'],
  ['🚀 NiTi Nitinol Piana Pamięci Kształtu (TRL 3)', '🚀 NiTi Nitinol Shape-Memory Foam (TRL 3)'],
  ['🚀 Szkło Metaliczne BMG (TRL 4)', '🚀 Bulk Metallic Glass BMG (TRL 4)'],
  ['🚀 Nanorurki Węglowe CNT Buckypaper (TRL 3)', '🚀 CNT Buckypaper Composite (TRL 3)'],
  ['🚀 Ceramika Bioniczna Samonaprawcza (TRL 3)', '🚀 Self-Healing Bionic Ceramic (TRL 3)'],
  ['Prawo optymalizacji topologicznej:', 'Topology optimization law:'],
  ['Typ Konstrukcji (Pełna / Ażurowa / Szkieletowa / Hiper-3D):', 'Construction Type (Solid / Openwork / Skeletal / Hyper-3D):'],
  ['Mikrostruktura (Voronoi / Rośliny / Kości / TPMS):', 'Microstructure (Voronoi / Plants / Bone / TPMS):'],
  ['Docelowa Frakcja Objętości', 'Target Volume Fraction'],
  ['Grubość Ścianki / Prętów [mm]', 'Wall / Strut Thickness [mm]'],
  ['Głębokość Faktury / Porowatość', 'Texture Depth / Porosity'],
  ['Skala Komórek / Nerwów [mm]', 'Cell / Venation Scale [mm]'],
  ['Jakość Siatki (Etap 3 — Woksele / Precyzja):', 'Mesh Quality (Stage 3 — Voxels / Precision):'],
  ['Profil Sprzętowy:', 'Hardware Profile:'],
  ['Dokładne wycięcia B-Rep CAD (manifold3d)', 'Exact B-Rep CAD booleans (manifold3d)'],
  ['Płaska podstawa pod druk 3D (Z = Zmin)', 'Flat 3D-print base (Z = Zmin)'],
  ['✨ Tylko Bryła (Etap 3)', '✨ Mesh Only (Stage 3)'],
  ['🔄 Pełny MES → STL', '🔄 Full FEM → STL'],
  ['Wymiary Domeny (mm)', 'Domain Bounds (mm)'],
  ['🔥 Mapa Naprężeń MES', '🔥 FEM Stress Map'],
  ['🎨 Materiał', '🎨 Material'],
  ['🦴 Kość', '🦴 Bone'],
  ['🕸️ Siatka', '🕸️ Wireframe'],
  ['🎯 Strefy', '🎯 Zones'],
  ['🖨️ Stół 3D', '🖨️ 3D Bed'],
  ['🧩 Rozstrzelone', '🧩 Exploded'],
  ['🎥 Centruj', '🎥 Fit View'],
  ['Przekrój:', 'Section:'],
  ['✂️ Półwidok', '✂️ Half-Cut'],
  ['Naprężenia Von Misesa (MES)', 'Von Mises Stress (FEM)'],
  ['Legenda', 'Legend'],
  ['Podpora / Uchwyt', 'Anchor / Support'],
  ['Styk z podłożem', 'Ground Contact'],
  ['Siła Zewnętrzna', 'External Load'],
  ['Wytrzymałość MES 3D', '3D FEM Strength'],
  ['Naprężenie Von Misesa', 'Von Mises Stress'],
  ['Dopuszczalne Materiału', 'Material Allowable'],
  ['Ugięcie Maksymalne', 'Max Displacement'],
  ['Energia Odkształcenia', 'Strain Energy'],
  ['Druk 3D (DfAM)', '3D Printing (DfAM)'],
  ['Redukcja masy', 'Mass Reduction'],
  ['Masa detalu', 'Part Mass'],
  ['Objętość', 'Volume'],
  ['Szacowany koszt', 'Est. Cost'],
  ['Orientacja na stole:', 'Bed orientation:'],
  ['Nawisy graniczne:', 'Max overhangs:'],
  ['Podpory:', 'Supports:'],
  ['Szacowany czas druku:', 'Est. print time:'],
  ['Ścianki (Dysza):', 'Walls (Nozzle):'],
  ['Stół Drukarki & Podział (Etap 4)', 'Printer Bed & Splitting (Stage 4)'],
  ['Drukarka 3D / Preset stołu:', '3D Printer / Bed Preset:'],
  ['Dysza FDM (Audyt grubości ścianek DfAM):', 'FDM Nozzle (DfAM Wall Audit):'],
  ['0.25 mm (Precyzyjna / min. ~1.2 mm)', '0.25 mm (Precision / min. ~1.2 mm)'],
  ['0.40 mm (Standard / min. ~1.2–1.6 mm)', '0.40 mm (Standard / min. ~1.2–1.6 mm)'],
  ['0.60 mm (Wysoki przepływ / PA-CF min. 2.4 mm)', '0.60 mm (High flow / PA-CF min. 2.4 mm)'],
  ['0.80 mm (Szybki LFAM / min. 2.4–3.2 mm)', '0.80 mm (Fast LFAM / min. 2.4–3.2 mm)'],
  ['Stół X', 'Bed X'],
  ['Stół Y', 'Bed Y'],
  ['Stół Z', 'Bed Z'],
  ['Luz montażowy szwu (Clearance)', 'Seam mounting clearance'],
  ['🎯 Unikaj szczytów naprężeń MES (Stress-Guided Cut)', '🎯 Avoid FEM stress peaks (Stress-Guided Cut)'],
  ['Gniazda pod kołki Ø4.2 mm przy podziale', 'Dowel pin sockets Ø4.2 mm on split'],
  ['✂️ Podziel na Części Pod Stół (Etap 4)', '✂️ Split to Fit Bed (Stage 4)'],
  ['📦 Pobierz paczkę: części, stoły, instrukcja', '📦 Download the package: parts, plates, guide'],
  ['Masa w innych materiałach', 'Mass in other materials'],
  ['Strefy Brzegowe & Elementy', 'Boundary Zones & Elements'],
  ['Most Abonamentowy AI (SuperGrok / Antigravity / Claude Web)', 'AI Subscription Bridge (SuperGrok / Antigravity / Claude Web)'],
  ['Most Wymiany AI (OpenClaw / Czat Web / JSON)', 'AI Exchange Bridge (OpenClaw / Web Chat / JSON)'],
  ['📦 Pobierz Pakiet AI (.biotop-exchange.json)', '📦 Download AI Bundle (.biotop-exchange.json)'],
  ['✕ Zamknij', '✕ Close'],
  ['📋 Skopiuj Pakiet Promptu', '📋 Copy Prompt Packet'],
  ['🚀 Zbuduj Model 3D z JSON', '🚀 Build 3D Model from JSON'],
  ['Rzut 4-widokowy 3D (Podgląd Krytyka)', '4-View 3D Render (Critic Preview)'],
  // Options & Presets
  ['🌟 Auto-Fuzja Natury (Best-of-All Hybryda)', '🌟 Auto-Fusion Nature (Best-of-All Hybrid)'],
  ['☑️ Własny Miks Strategii (Zaznaczone ☑)', '☑️ Custom Strategy Mix (Checked ☑)'],
  ['🐝 Plastry Miodu & Okrzemki (Hex Heurystyka)', '🐝 Honeycomb & Diatoms (Hex Heuristic)'],
  ['🐚 Muszla Nautilusa (Spirala Logarytmiczna)', '🐚 Nautilus Shell (Logarithmic Spiral)'],
  ['🧽 Gąbka Szklana Euplectella (Siatka + Ukośne)', '🧽 Euplectella Glass Sponge (Grid + Diagonals)'],
  ['🦞 Skorupa Bouliganda (Helikoidalne Pasma)', '🦞 Bouligand Cuticle (Helicoidal Plies)'],
  ['🌟 Auto-Fuzja MES (Stress + Wolff + SKO + SIMP)', '🌟 Auto-Fusion FEM (Stress + Wolff + SKO + SIMP)'],
  ['☑️ Własny Miks Praw MES (Zaznaczone ☑)', '☑️ Custom FEM Law Mix (Checked ☑)'],
  ['🦴 Kość Gąbczasta / Trabekularna + Kora', '🦴 Trabecular Bone + Cortical Shell'],
  ['🌿 Rośliny: Unerwienie Liścia (Victoria amazonica)', '🌿 Plants: Leaf Venation (Victoria amazonica)'],
  ['🌳 Rośliny: Kolumny Drzewiaste & Korzenie', '🌳 Plants: Arboreal Canopy & Roots'],
  ['🎋 Rośliny: Łodyga Bambusa (Węzły & Fibonacciego)', '🎋 Plants: Bamboo Nodes & Phyllotaxis'],
  ['🧬 Voronoi 3D / Sieć Otwarta (Ażurowa)', '🧬 Voronoi 3D / Openwork Lattice'],
  ['🦋 Powierzchnia Minimalna Gyroid (TPMS)', '🦋 Gyroid Minimal Surface (TPMS)'],
  ['🪸 Komórkowa Schwarz-P (TPMS)', '🪸 Cellular Schwarz-P (TPMS)'],
  ['🥚 Gładka Forma (Bez faktury wewnętrznej)', '🥚 Smooth Form (No internal texture)'],
  ['🌟 Auto-Fuzja Form (Optymalna Hybryda Konstrukcyjna)', '🌟 Auto-Fusion Forms (Optimal Structural Hybrid)'],
  ['☑️ Własny Miks Form (Zaznaczone ☑)', '☑️ Custom Form Mix (Checked ☑)'],
  ['🧱 Powłoka Pełna (Kora + Wypełnienie)', '🧱 Solid Shell (Cortex + Infill)'],
  ['🕸️ Ażurowa / Otwarta Sieć (Voronoi / Gyroid / Kratka)', '🕸️ Openwork / Porous Lattice (Voronoi / Gyroid)'],
  ['🦴 Szkieletowa Kratownica 3D (Zastrzały & Diagrid)', '🦴 Skeletal 3D Truss (Struts & Diagrid)'],
  ['🐚 Egzoszkielet (Wydrążona + Żebra Zewnętrzne)', '🐚 Exoskeleton (Hollow + Outer Ribs)'],
  ['🛡️ Podwójna Powłoka Sandwich 3D (Okna + Rdzeń)', '🛡️ Double-Skin 3D Sandwich (Windows + Core)'],
  ['🌌 Hiper-Przestrzenna 3D (Poza Obrysem / Latające Przypory)', '🌌 Hyper-Spatial 3D (Flying Buttresses & Exo-Cage)'],
  ['🫧 Komórkowa Gradientowa (FGM / Kość Gąbczasta)', '🫧 Graded Cellular (FGM / Trabecular Density)'],
  ['🔷 Geodezyjna Powłoka Diagrid (Fuller / Nervi)', '🔷 Geodesic Diagrid Shell (Fuller / Nervi)'],
  ['🪶 Monokok Żebrowany (Isogrid / Gładkie A + Żebra B)', '🪶 Ribbed Monocoque (Isogrid / Smooth A + Ribs B)'],
  ['🕸️ Membrana Napięta & Łuki (Frei Otto / Gaudí)', '🕸️ Tensioned Membrane & Arches (Frei Otto / Gaudí)'],
  ['🪑 Fotel / Krzesło Bioniczne (Muszla & Korzenie 140×128×188 mm)', '🪑 Bionic Chair / Armchair (Shell & Roots 140×128×188 mm)'],
  ['🕸️ Wspornik Ażurowy Voronoi 3D (Otwarta Kratownica 200 mm)', '🕸️ Openwork Voronoi 3D Bracket (200 mm)'],
  ['🖐️ Drapaczka Bioniczna (Bambus & Pazury 220 mm)', '🖐️ Bionic Back Scratcher (Bamboo & Claws 220 mm)'],
  ['🏡 Dom Bioniczny 1P + Łazienka (Beton 3DCP, Śnieg & Wiatr)', '🏡 Bionic House 1R + Bath (3DCP Concrete, Snow & Wind)'],
  ['🌿 Kolumna Roślinna SKO (Liść Wiktorii & Drzewo)', '🌿 Plant SKO Column (Victoria Leaf & Tree)'],
  ['🦴 Wspornik Szyjka Kości Udowej (Prawo Wolffa)', '🦴 Femoral Neck Bracket (Wolff’s Law)'],
  ['🌳 Uchwyt Drona 4x M4 (Karbon PA12-CF, 6g)', '🌳 Drone Mount 4x M4 (Carbon PA12-CF, 6g)'],
  ['🦋 Most Łukowy Gyroid TPMS (PA12 SLS)', '🦋 Gyroid TPMS Arch Bridge (PA12 SLS)'],
  ['⚙️ SIMP (Minimalizacja podatności / Klasyczny MES)', '⚙️ SIMP (Compliance Minimization / Classic FEM)'],
  ['🛡️ Optymalizacja wg naprężeń (Von Mises ≤ σ_dop)', '🛡️ Stress-Constrained (Von Mises ≤ σ_allow)'],
  ['🦴 Prawo Wolffa (Przebudowa kości wg energii)', '🦴 Wolff’s Law (Strain-Energy Bone Remodeling)'],
  ['🦴 SKO Matthecka (jak przebudowa kości)', '🦴 Mattheck SKO (as bone remodels)'],
  ['🌱 Drogi sił', '🌱 Force paths'],
  ['Zaznaczone trafiają do AI jako Twoje cele. Kształt dobiera AI, a słowa polecenia są ważniejsze.', 'Ticked ones go to the AI as your goals. The form is up to the AI, and the words of the request matter more.'],
  ['Dużo światła', 'Plenty of light'],
  ['Spływ wody i śniegu', 'Water and snow run off'],
  ['Łatwe czyszczenie', 'Easy to clean'],
  ['Prosta, gładka forma', 'Simple, smooth form'],
  ['Mało materiału', 'Little material'],
  ['Pokazuje, którędy siły płyną do podłoża. Pomoc przy projektowaniu, nie gotowa forma', 'Shows how the forces reach the ground. Help for designing, not a finished form'],
  ['⚡ Szkic / Szybki (380k wokseli)', '⚡ Draft / Fast (380k voxels)'],
  ['⚖️ Standardowy (1.1M wokseli)', '⚖️ Standard (1.1M voxels)'],
  ['💎 Wysoka Jakość HD (2.3M wokseli)', '💎 High Quality HD (2.3M voxels)'],
  ['🔬 Ultra HD / Duże Detale (3.8M wokseli)', '🔬 Ultra HD / Fine Detail (3.8M voxels)'],
  ['Auto (dopasuj do RAM/CPU)', 'Auto (adapt to RAM/CPU)'],
  ['Lekki / Laptop (8 GB RAM)', 'Light / Laptop (8 GB RAM)'],
  ['Zbalansowany (16 GB RAM)', 'Balanced (16 GB RAM)'],
  ['Stacja Robocza HD (24 GB+ RAM)', 'HD Workstation (24 GB+ RAM)'],
  ['Poziomy Z', 'Horizontal Z'],
  ['Pionowy Y', 'Vertical Y'],
  ['Pionowy X', 'Vertical X'],
  ['🤖 Auto (AI / wg presetu)', '🤖 Auto (AI / preset)'],
  ['⬇ W dół (-Z, grawitacja)', '⬇ Down (-Z, gravity)'],
  ['⬆ W górę (+Z, unoszenie)', '⬆ Up (+Z, lift)'],
  ['➡ Poziomo (+X)', '➡ Horizontal (+X)'],
  ['⬅ Poziomo (-X)', '⬅ Horizontal (-X)'],
  ['↗ Poprzecznie (+Y)', '↗ Lateral (+Y)'],
  ['↙ Poprzecznie (-Y)', '↙ Lateral (-Y)'],
  ['↘ Ukośnie 45° (+X, -Z)', '↘ Diagonal 45° (+X, -Z)'],
  ['🎯 Wektor własny [dx, dy, dz]', '🎯 Custom vector [dx, dy, dz]'],
  // Project bar & Conceptual report & Tab AI extras
  ['✨ Nowy', '✨ New'],
  ['💾 Zapisz', '💾 Save'],
  ['Zapisz jako', 'Save as'],
  ['📑 Zapisz jako', '📑 Save as'],
  ['🌌 Tryb Koncepcyjny', '🌌 Conceptual Mode'],
  ['🖨️ Druk 3D / Szalunek', '🖨️ 3D Print / Formwork'],
  ['Aktywna Morfologia & Strategia', 'Active Morphology & Strategy'],
  ['🧬 Zmień', '🧬 Change'],
  ['Stół OK', 'Bed OK'],
  ['🌌 Analiza Formy Koncepcyjnej', '🌌 Conceptual Form Analysis'],
  ['🖨️ Sprawdź wykonalność w Druku 3D', '🖨️ Check 3D Print Feasibility'],
  // Manufacturing tab
  ['Tryb Wytwarzania', 'Manufacturing Mode'],
  ['🌌 Koncepcyjny', '🌌 Conceptual'],
  ['🖨️ Aktywuj Druk 3D jako demonstrator', '🖨️ Activate 3D Print as Demonstrator'],
  ['A. Profil Drukarki & Dysza', 'A. Printer Profile & Nozzle'],
  ['Drukarka (Uniwersalna / Markowa / Własna):', 'Printer (Universal / Brand / Custom):'],
  ['Dysza / Precyzja (mm):', 'Nozzle / Precision (mm):'],
  ['0.25 mm (Precyzyjna / min. ~1.0–1.2 mm)', '0.25 mm (Precision / min. ~1.0–1.2 mm)'],
  ['0.40 mm (Standard / Creality K1 / Generic)', '0.40 mm (Standard / Creality K1 / Generic)'],
  ['0.60 mm (Wysoki przepływ / PA-CF)', '0.60 mm (High flow / PA-CF)'],
  ['0.80 mm (Szybki druk / LFAM)', '0.80 mm (Fast print / LFAM)'],
  ['B. Strategia Struktury STL / Szalunku', 'B. STL / Formwork Structure Strategy'],
  ['🧱 Czysty STL pod Slicer', '🧱 Solid STL for Slicer'],
  ['Pełna szczelna bryła zewnętrzna — wypełnienie i obrysy daje slicer drukarki.', 'Watertight outer solid — infill and perimeters are generated by the slicer.'],
  ['🕸️ Bioniczny Ażur w STL', '🕸️ Bionic Infill in STL'],
  ['Gyroid / Voronoi / Kość w STL, zagęszczane w strefach naprężeń MES.', 'Gyroid / Voronoi / Bone in STL, densified in high-stress FEM zones.'],
  ['🥚 Pusta Skorupa (Shell)', '🥚 Hollow Shell'],
  ['Wydrążona ścianka z litymi tulejami na śruby i opcjonalnym drenażem.', 'Hollow wall with solid bolt bosses and optional drain holes.'],
  ['🧪 Szalunek / Forma', '🧪 Formwork / Mold'],
  ['Skorupa lub forma 2-cz. pod piankę PU, klej 2K, żywicę lub beton.', 'Shell or 2-part mold for PU foam, 2K epoxy, resin, or concrete.'],
  ['Zewnętrzna gładka skórka + ażurowy rdzeń (odznacz = otwarty ażur)', 'Outer smooth skin + porous core (uncheck = open lattice)'],
  ['🌟 Auto (Wg wzorca bionicznego i konstrukcji)', '🌟 Auto (From bionic pattern & construction)'],
  ['🦴 Rdzeń kostny / beleczkowy (kora + Wolffa)', '🦴 Trabecular / bone core (cortex + Wolff)'],
  ['🌀 Powierzchnie minimalne TPMS (Gyroid/Schwarz/Neovius)', '🌀 TPMS minimal surfaces (Gyroid/Schwarz/Neovius)'],
  ['🫧 Spinodoid & Piana Voronoi 3D', '🫧 Spinodoid & 3D Voronoi foam'],
  ['🪶 Rdzeń ptasi / pneumatyczny z przegrodami', '🪶 Avian / pneumatic core with septa'],
  ['⭕ Pusta powłoka / rura (materia tylko po powierzchni)', '⭕ Hollow shell / tube (surface-only matter)'],
  ['🔺 Mikrokratownice strukturalne (Octet / Auxetic)', '🔺 Structural micro-trusses (Octet / Auxetic)'],
  ['🧬 Ciągły gradient funkcjonalny (FGM)', '🧬 Continuous functional gradient (FGM)'],
  ['🌿 Hierarchia fraktalno-naczyniowa (Murray)', '🌿 Fractal & Murray vascular hierarchy'],
  ['🪨 Lity monolit (beton, żelbet, metal — bez szalunku)', '🪨 Solid monolith (concrete, rebar, metal — no formwork)'],
  ['🌟 Auto (Wg wzorca bionicznego)', '🌟 Auto (From bionic pattern)'],
  ['🦴 Rdzeń kostny (Wolff)', '🦴 Trabecular bone (Wolff)'],
  ['🌀 TPMS (Gyroid / Schwarz / Neovius)', '🌀 TPMS (Gyroid / Schwarz / Neovius)'],
  ['🪶 Rdzeń ptasi z przegrodami', '🪶 Avian core with septa'],
  ['🔺 Mikrokratownice (Octet / Auxetic)', '🔺 Micro-trusses (Octet / Auxetic)'],
  ['🧬 Gradient FGM wg naprężeń MES', '🧬 FEM-stress FGM gradient'],
  ['🌿 Rdzeń + kanały naczyniowe Murraya', '🌿 Core + Murray vascular channels'],
  ['Grubość ścianki (mm lub obrysy dyszy):', 'Wall thickness (mm or nozzle perimeters):'],
  ['2 obrysy', '2 walls'],
  ['3 obrysy', '3 walls'],
  ['4 obrysy', '4 walls'],
  ['Otwory technologiczne / drenażowe (SLS / SLA / odgazowanie)', 'Technological / drain holes (SLS / SLA / degassing)'],
  ['Średnica (Ø mm):', 'Diameter (Ø mm):'],
  ['Liczba otworów:', 'Hole count:'],
  ['🧪 Szalunek & Otwory Technologiczne', '🧪 Formwork & Technological Ports'],
  ['Aktywny', 'Active'],
  ['Tryb Szalunku / Formy:', 'Formwork / Mold Mode:'],
  ['Szalunek tracony (powłoka zostaje na stałe)', 'Stay-in-place formwork (shell remains permanent)'],
  ['Szalunek zrywalny (bruzda V-groove)', 'Peel-away formwork (V-groove score)'],
  ['Forma rozbieralna 2-częściowa (odlew + kołki)', '2-part removable mold (casting + alignment pins)'],
  ['Materiał wypełnienia (pianka PU / klej / żywica / beton):', 'Fill material (PU foam / adhesive / resin / concrete):'],
  ['Zbrojenie:', 'Reinforcement:'],
  ['Udział zbrojenia (% obj.):', 'Reinforcement share (% vol.):'],
  ['Profil otworu pod aplikator wypełnienia:', 'Fill applicator port preset:'],
  ['Własna średnica (ręcznie)', 'Custom diameter (manual)'],
  ['🔫 Pistolet do pianki PU (Ø9.0 mm)', '🔫 PU Foam Gun (Ø9.0 mm)'],
  ['🥤 Słomka do pianki PU (Ø6.5 mm)', '🥤 PU Foam Straw (Ø6.5 mm)'],
  ['💉 Strzykawka / końcówka kleju 2K (Ø5.0 mm)', '💉 2K Adhesive Syringe Nozzle (Ø5.0 mm)'],
  ['🧴 Dysza kartusza (Ø8.0 mm)', '🧴 Cartridge Cone Nozzle (Ø8.0 mm)'],
  ['⏳ Lejek zalewowy (≥ Ø14.0 mm)', '⏳ Pouring Funnel (≥ Ø14.0 mm)'],
  ['Ścianka szalunku (mm):', 'Formwork wall (mm):'],
  ['Odniesienie wymiaru:', 'Dimension reference:'],
  ['◫ Kształt / siły', '◫ Shape / stress'],
  ['Sylwetka skali:', 'Scale silhouette:'],
  ['Podziel widok (kurtyna)', 'Split view (curtain)'],
  ['Zewnętrzny (CAD)', 'Outer (CAD)'],
  ['Wewnętrzny (rdzeń)', 'Inner (core)'],
  ['Kierunek zalewania:', 'Pour direction:'],
  ['Z góry (+Z)', 'Top (+Z)'],
  ['Z dołu (-Z)', 'Bottom (-Z)'],
  ['Z boku (+X)', 'Side (+X)'],
  ['Z boku (-X)', 'Side (-X)'],
  ['Z przodu (+Y)', 'Front (+Y)'],
  ['Z tyłu (-Y)', 'Back (-Y)'],
  ['Otwór aplikacyjny (Ø mm):', 'Pour port (Ø mm):'],
  ['Odpowietrznik (Ø mm):', 'Vent hole (Ø mm):'],
  ['Liczba odpowietrzników:', 'Vent count:'],
  ['Auto-grubość ścianki wg ciśnienia', 'Auto-wall thickness by pressure'],
  ['Kołnierz lejowy wlewu (Pour Funnel)', 'Pour funnel collar'],
  ['Wewnętrzne ściągi (anti-bulge dla piany)', 'Internal ties (anti-bulge for foam)'],
  ['Wewnętrzne kotwienie żeberkowe (adhezja)', 'Internal grip ribs (adhesion)'],
  ['Kanały na pręty (CFRP/stal)', 'Rebar channels (CFRP/steel)'],
  ['Sprzężenie kompozytu w MES', 'Composite coupling in FEM'],
  ['Styl:', 'Style:'],
  ['Profilowana', 'Contoured'],
  ['Blokowa', 'Block'],
  ['Ścianka:', 'Wall:'],
  ['Luz:', 'Clearance:'],
  ['C. Podział pod Stół Drukarki (Etap 4)', 'C. Printer Bed Splitting (Stage 4)'],
  ['Łączenie części:', 'Joining the parts:'],
  ['Auto: program dobiera do każdego miejsca', 'Auto: the program picks for every place'],
  ['Wybieram sam: jedno łączenie wszędzie', 'I choose: one joint everywhere'],
  ['Mix: kilka moich ulubionych', 'Mix: a few of my favourites'],
  ['Jeden styl na całą bryłę (łuki, szalunki)', 'One style for the whole body (arches, formwork)'],
  ['Rodzaj łączenia:', 'Joint:'],
  ['Pasują prawie wszędzie, na klej', 'Fit almost anywhere, glued'],
  ['Wyrastają z formy', 'Grow from the form'],
  ['Pąk: wkręcany, zaczepia (od 10 mm)', 'Twisted bud: turned in, hooks (from 10 mm)'],
  ['Liana: dwa długie skręcone płatki (od 10 mm)', 'Liana: two long twisted petals (from 10 mm)'],
  ['Kielich: wciskaj do drugiego kliknięcia (od 9 mm)', 'Calyx: push until the second click (from 9 mm)'],
  ['Gładki kielich: klika, skóra bez progu (od 13 mm)', 'Smooth calyx: clicks, no step on the skin (from 13 mm)'],
  ['Szew pancerza: wsuwany z boku, zaczepia (płyta od 6 mm)', 'Shell suture: slides in from the side, hooks (a plate from 6 mm)'],
  ['Klasyczne: proste zamki z poprzednich wersji', 'Classic: plain locks of the earlier versions'],
  ['Pąk', 'Twisted bud'],
  ['Liana', 'Liana'],
  ['Kielich', 'Calyx'],
  ['Gładki kielich', 'Smooth calyx'],
  ['Szew pancerza', 'Shell suture'],
  ['Zgrubienie przy szwie, jak nasada kości (dodaje trochę materiału)', 'A swelling at the seam, like the end of a bone (adds a little material)'],
  ['Do miejsc ściskanych i płyt', 'For pressed places and plates'],
  ['Pozostałe, na klej', 'Others, glued'],
  ['Fala bioniczna: jedna przez całe cięcie', 'Bionic wave: one through the whole cut'],
  ['Płaskie cięcie', 'Flat cut'],
  ['Stożkowy jaskółczy ogon (od 16 mm)', 'Tapered dovetail (from 16 mm)'],
  ['Bagnet: wsuń i obróć (od 10 mm)', 'Bayonet: push and turn (from 10 mm)'],
  ['Szew z zamkami (ścianka od 4 mm)', 'Locking suture (wall from 4 mm)'],
    ['Zazębienie osteomorficzne', 'Osteomorphic interlock'],
  ['Zaokrąglone zęby (ustawiają, nie zaczepiają)', 'Rounded teeth (line up, do not hook)'],
  ['Fala czaszkowa 3D (ustawia, nie zaczepia)', '3D cranial wave (lines up, does not hook)'],
  ['Skośny szew falisty', 'Slanted wavy seam'],
  ['Kłykieć z cięgnem (tylko na całą bryłę)', 'Condyle with a tendon (whole body only)'],
  ['Zaznacz co najmniej dwa:', 'Mark at least two:'],
  ['Stożkowy ogon', 'Tapered dovetail'],
  ['Bagnet', 'Bayonet'],
  ['Szew z zamkami', 'Locking suture'],
  ['Klin', 'Wedge'],
  ['Osteomorficzne', 'Osteomorphic'],
  ['Fala bioniczna', 'Bionic wave'],
  ['Zaokrąglone zęby', 'Rounded teeth'],
  ['Fala czaszkowa', 'Cranial wave'],
  ['Do czego podział:', 'What the split is for:'],
  ['🖨️ Wydruk gotowych części', '🖨️ Printing finished parts'],
  ['Gniazda pod kołki Ø4.2 mm', 'Dowel pin sockets Ø4.2 mm'],
  // Formwork report card
  ['🧪 Szalunek & Dozowanie', '🧪 Formwork & Casting'],
  ['Objętość zalewu', 'Cavity Volume'],
  ['Wsad', 'Fill Mass'],
  ['Ciśnienie szczytowe', 'Peak Pressure'],
  ['Koszt szalunek+zalew', 'Formwork + Fill Cost'],
  ['Kompozyt rdzenia:', 'Core composite:'],
  ['Ścianka / Egzotermia:', 'Wall / Exotherm:'],
  ['Króćce & Kanały:', 'Ports & Channels:'],
  ['📦 Pobierz Formę 2-Częściową (ZIP)', '📦 Download 2-Part Mold (ZIP)'],
  // Inspiration tab
  ['⚡ Użyj wzorca', '⚡ Use preset'],
  ['✨ Dusza Projektu — Preludium Technologii Przyszłości', '✨ Project Soul — Prelude to Future Technologies'],
  ['Manifest BioTop: struktury wewnętrzne (kość, TPMS, pusta powłoka/rura) i swobodny monolit bez ograniczeń szalunku vs realia Druku 3D.', 'BioTop Manifesto: internal structures (bone, TPMS, hollow shell/tube) and formwork-free monoliths vs 3D Print realities.'],
  ['🌐 QuantumIdea.pl — Polska baza idei & projektów', '🌐 QuantumIdea.pl — Polish Ideas & Projects Hub'],
  ['Artykuły źródłowe o technologiach wytwarzania, sztucznej inteligencji i filozofii projektowania.', 'Source articles on manufacturing technologies, artificial intelligence, and design philosophy.'],
  ['🌐 QuantumIdea.tech — International Engineering Blog', '🌐 QuantumIdea.tech — International Engineering Blog'],
  ['Koncepcje morfogenezy inżynierskiej, optymalizacji i ewolucji wytwarzania po angielsku.', 'Engineering morphogenesis, optimization, and manufacturing evolution concepts in English.'],
  ['📄 „Ewolucja druku 3D: Stwarzarka — kolejny poziom abstrakcji procesu produkcji” (2020)', '📄 "Evolution of 3D Printing: Stwarzarka — Next Abstraction Level of Manufacturing" (2020)'],
  ['Oryginalna koncepcja odejścia od sztywnych ścieżek G-code ku generowaniu form dla procesów przyszłości.', 'Original concept moving away from rigid G-code toolpaths toward generating forms for future processes.'],
  ['🧭 „Dlaczego zacząłem?” — Manifest QuantumIdea.pl (2020)', '🧭 "Why Did I Start?" — QuantumIdea.pl Manifesto (2020)'],
  ['Geneza poszukiwań nowej syntezy natury, matematyki i inżynierii.', 'Origins of the quest for a new synthesis of nature, mathematics, and engineering.'],
  ['🚀 „Creating Instead of 3D Printing” — QuantumIdea.tech', '🚀 "Creating Instead of 3D Printing" — QuantumIdea.tech'],
  ['Dlaczego projektowanie powinno wynikać z fizyki obciążeń, a druk 3D jest tylko jednym ze sposobów materializacji.', 'Why design should emerge from load physics, while 3D printing is just one way of materializing it.'],
  ['1. Prawa Biomechaniki i Wzrostu Biologicznego', '1. Laws of Biomechanics & Biological Growth'],
  ['Prawo Wolffa — przebudowa beleczek kostnych', 'Wolff’s Law — Trabecular Bone Remodeling'],
  ['Tkanka kostna dokłada masę dokładnie wzdłuż trajektorii naprężeń głównych i redukuje ją tam, gdzie siły nie płyną.', 'Bone tissue deposits mass precisely along principal stress trajectories and resorbs where loads do not flow.'],
  ['Adaptacja funkcjonalna i samoregulacja tkanek', 'Functional Adaptation & Tissue Self-Regulation'],
  ['Pionier mechaniki rozwojowej: każda komórka struktury dostosowuje gęstość do lokalnych bodźców mechanicznych.', 'Pioneer of developmental mechanics: every structural cell adapts its density to local mechanical stimuli.'],
  ['Trajektorie głównych naprężeń (Dźwig Culmanna)', 'Principal Stress Trajectories (Culmann’s Crane)'],
  ['Odkrycie, że układ beleczek w głowie kości udowej pokrywa się z wykresami naprężeń w zakrzywionym dźwigu.', 'Discovery that trabecular arches in the femoral head align with principal stress diagrams of a curved crane.'],
  ['„On Growth and Form” — fizyczne prawa formy', '"On Growth and Form" — Physical Laws of Form'],
  ['Matematyczno-fizyczna teoria morfogenezy pokazująca, jak siły fizyczne rzeźbią spirale muszli i sieci komórkowe.', 'Mathematical-physical theory of morphogenesis showing how physical forces sculpt shell spirals and cellular nets.'],
  ['Metoda SKO & Aksjomat Stałego Naprężenia', 'SKO Method & Axiom of Constant Stress'],
  ['Biomechanika drzew i gałęzi: eliminacja karbów koncentracji naprężeń przez organiczne łuki i zgrubienia.', 'Tree and branch biomechanics: eliminating stress concentration notches via organic fillets and growth rings.'],
  ['2. Architektura Bioniczna, Łuki i Powłoki Minimalne', '2. Bionic Architecture, Arches & Minimal Shells'],
  ['Odwrócone modele łańcuchowe (Catenary)', 'Inverted Catenary Hanging Models'],
  ['Czyste ściskanie bez momentów zginających oraz rozgałęzione kolumny inspirowane koronami drzew.', 'Pure compression without bending moments and branching columns inspired by tree canopies.'],
  ['Struktury lekkie, błony mydlane i sieci', 'Lightweight Structures, Soap Films & Nets'],
  ['Poszukiwanie form minimalnej energii powierzchniowej oraz bionicznych sieci cięgnowych i pawilonów.', 'Form-finding via minimal surface energy, bionic cable-net structures, and tensile pavilions.'],
  ['Kopuły geodezyjne & Tensegrity', 'Geodesic Domes & Tensegrity'],
  ['Synergetyczna geometria dzieląca powłokę na trójkątne i heksagonalne siatki o skrajnej lekkości.', 'Synergetic geometry subdividing shells into triangular and hexagonal grids of extreme lightness.'],
  ['Izostatyczne użebrowanie powłok', 'Isostatic Shell Ribbing'],
  ['Ożebrowanie stropów dokładnie wzdłuż linii sił głównych — piękno wynikające z czystej statyki.', 'Ribbing floor slabs precisely along principal force lines — beauty emerging directly from statics.'],
  ['Cienkościenne łupiny hypar', 'Thin-Shell Hypar Vaults'],
  ['Krzywizna dwukierunkowa nadająca cienkiej skorupie gigantyczną sztywność bez masywnych słupów.', 'Double curvature giving thin shells immense stiffness without heavy columns.'],
  ['Zoomorficzne kręgosłupy konstrukcyjne', 'Zoomorphic Structural Spines'],
  ['Dynamiczne, asymetryczne mosty i zadaszenia przenoszące ruchome obciążenia jak kręgi i żebra.', 'Dynamic asymmetric bridges and canopies carrying moving loads like vertebrae and ribs.'],
  ['3. Matematyka Natury, TPMS i Mikrostruktury', '3. Mathematics of Nature, TPMS & Microstructures'],
  ['Okresowe powierzchnie minimalne (Schwarz-P / D)', 'Triply Periodic Minimal Surfaces (Schwarz-P / D)'],
  ['Gładkie struktury trójokresowe o zerowej średniej krzywiźnie — brak ostrych krawędzi, naturalny przepływ sił.', 'Smooth triply periodic structures of zero mean curvature — no sharp edges, natural force flow.'],
  ['Powierzchnia minimalna Gyroid (NASA)', 'Gyroid Minimal Surface (NASA)'],
  ['Słynna bezwęzłowa struktura minimalna występująca naturalnie m.in. w łuskach skrzydeł motyli i kościach.', 'Famous node-free minimal surface occurring naturally in butterfly wing scales and trabecular bone.'],
  ['Diagramy i kratownice Voronoia', 'Voronoi Diagrams & Space Lattices'],
  ['Naturalna komórowa parcelacja przestrzeni spotykana w skorupach żółwi, piance kostnej i ważkach.', 'Natural cellular space partitioning seen in turtle shells, bone foam, and dragonfly wings.'],
  ['Chemiczne podstawy morfogenezy (Reakcja-Dyfuzja)', 'Chemical Basis of Morphogenesis (Reaction-Diffusion)'],
  ['Samoorganizujące się sieci spinodalne i falowe z prostych równań lokalnej aktywacji i inhibicji.', 'Self-organizing spinodal and wave networks from local activation-inhibition equations.'],
  ['„Kunstformen der Natur” — Radiolaria & Euplectella', '"Kunstformen der Natur" — Radiolaria & Euplectella'],
  ['Mikroarchitektura krzemionkowych gąbek głębinowych i promienic inspirująca kratownice o ukośnym ożebrowaniu.', 'Microarchitecture of deep-sea silica sponges and radiolarians inspiring diagonally braced lattices.'],
  ['Geometria Fraktalna Natury', 'Fractal Geometry of Nature'],
  ['Wieloskalowa samopodobna hierarchia od pnia po drobne gałązki efektywnie transportująca obciążenia.', 'Multi-scale self-similar hierarchy from trunk to twigs efficiently transporting structural loads.'],
  ['Helikoidalne kompozyty chitynowe (Struktura Bouliganda)', 'Helicoidal Chitin Composites (Bouligand Structure)'],
  ['Skręcane warstwowo włókna pancerzy skorupiaków zatrzymujące pęknięcia pod dowolnym kątem udaru.', 'Helicoidally twisted fiber plies in crustacean shells arresting crack propagation at any impact angle.'],
  ['4. Optymalizacja Topologiczna, Ewolucja i AI', '4. Topology Optimization, Evolution & AI'],
  ['Metoda Homogenizacji & SIMP', 'Homogenization Method & SIMP'],
  ['Fundament komputerowej optymalizacji topologicznej: potęgowa penalizacja gęstości w siatce MES 3D.', 'Foundation of computational topology optimization: power-law density penalization on a 3D FEM mesh.'],
  ['Filtry czułości, projekcja Heaviside & metamateriały', 'Sensitivity Filters, Heaviside Projection & Metamaterials'],
  ['Stabilizacja numeryczna zapobiegająca szachownicy oraz projektowanie struktur auksetycznych o ujemnym ν.', 'Numerical stabilization preventing checkerboards and designing auxetic metamaterials with negative ν.'],
  ['Algorytmy Genetyczne (GA) & Stochastyczna Dynamika Langevina (SGLD)', 'Genetic Algorithms (GA) & Stochastic Gradient Langevin Dynamics (SGLD)'],
  ['Krzyżowanie populacji 3D z wyżarzaniem szumu i dropoutem na starcie — eksploracja nowych topologii zamiast utknięcia w pierwszym minimum.', '3D population crossover with noise annealing and initial dropout — exploring new topologies instead of getting stuck in local minima.'],
];

/** A choice in the words of its list ("solid_shell" → "Powłoka Pełna"), so that a code never stands on the screen. */
window.nameOfChoice = (code, listId) => {
  const lists = listId ? [listId] : ['optMethod', 'bioPattern', 'constructionMode', 'conceptualCoreSelect'];
  const option = lists.flatMap((id) => [...(document.getElementById(id)?.options || [])]).find((o) => o.value === code);
  return option ? option.textContent.replace(/^[^\p{L}]+/u, '').replace(/\s*[(/].*$/, '').trim() : String(code ?? '-');
};

function nameInspirations() {
  for (const el of document.querySelectorAll('.inspiration-badge')) {
    el.dataset.codes ||= el.textContent;
    el.textContent = el.dataset.codes.split(' • ').map((code) => window.nameOfChoice(code)).join(' • ');
  }
}

// Lists from the server and the few texts without a key (labels.js). Boxes of the browser are not a part of the page, so they are translated here.
const labelKeeper = createLabelKeeper({ isEn: () => window.currentLang === 'en' });
const translateLabel = (text) => (window.currentLang === 'en' ? toEnglish(text) : String(text ?? ''));
for (const box of ['alert', 'confirm']) {
  const native = window[box].bind(window);
  window[box] = (text) => native(translateLabel(text));
}

window.setLanguage = (lang) => {
  const l = lang === 'en' ? 'en' : 'pl';
  window.currentLang = l;
  localStorage.setItem('biotop_lang', l);
  if (l === 'pl') labelKeeper.back();
  document.documentElement.lang = l;
  document.title = l === 'en'
    ? 'BIOTOP — Organic Creation (AI, Biomimetics & 3D FEM)'
    : 'BIOTOP — Stwarzanie Organiczne (AI, Bionika & MES 3D)';
  document.getElementById('btnLangPl')?.classList.toggle('active', l === 'pl');
  document.getElementById('btnLangEn')?.classList.toggle('active', l === 'en');

  document.querySelectorAll('[data-i18n]').forEach(el => {
    const key = el.getAttribute('data-i18n');
    const pair = I18N_KEY_MAP[key];
    if (pair) el.textContent = l === 'en' ? pair[1] : pair[0];
  });
  if (typeof window.syncNewFeatureBadges === 'function') {
    window.syncNewFeatureBadges();
  }
  if (document.getElementById('aiIntegrationModal')?.style.display === 'flex') {
    refreshAiIntegrationModalFields();
  }
  if (document.getElementById('aiSettingsModal')?.style.display === 'flex' && _aiSettingsCache) {
    _renderAiSettingsPayload(_aiSettingsCache);
  }

  document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
    const key = el.getAttribute('data-i18n-placeholder');
    const pair = I18N_KEY_MAP[key];
    if (pair) el.placeholder = l === 'en' ? pair[1] : pair[0];
  });
  document.querySelectorAll('[data-i18n-label]').forEach(el => {
    const key = el.getAttribute('data-i18n-label');
    const pair = I18N_KEY_MAP[key];
    if (pair) el.label = l === 'en' ? pair[1] : pair[0];
  });
  document.querySelectorAll('[data-i18n-title]').forEach(el => {
    const key = el.getAttribute('data-i18n-title');
    const pair = I18N_KEY_MAP[key];
    if (pair) el.title = l === 'en' ? pair[1] : pair[0];
  });

  const pairMap = new Map();
  for (const [plStr, enStr] of I18N_TEXT_PAIRS) {
    pairMap.set(plStr, l === 'en' ? enStr : plStr);
    pairMap.set(enStr, l === 'en' ? enStr : plStr);
  }

  document.querySelectorAll('.card-title > span, label > span, button, a.btn, option, .legend-box span, .legend-box strong, .metric-lbl, .chip, .viewport-toolbar > span, .bio-mix-chip > span, .structure-card-title, .structure-card-desc, .inspiration-group-title, .inspiration-law, .inspiration-desc, .quantum-link-title, .quantum-link-sub').forEach(el => {
    if (el.children.length === 0) {
      const txt = (el.textContent || '').trim();
      if (pairMap.has(txt)) {
        el.textContent = pairMap.get(txt);
      }
    }
  });
  document.querySelectorAll('optgroup').forEach(el => { if (pairMap.has(el.label)) el.label = pairMap.get(el.label); });
  window.onSplitModeChanged?.();

  // Handle labels/divs/spans that contain mixed checkbox/dot/badge + text node
  document.querySelectorAll('label, label > span, .bio-mix-header > span, .legend-box > div, .legend-body > div, .sidebar-right strong').forEach(el => {
    for (const node of el.childNodes) {
      if (node.nodeType === Node.TEXT_NODE) {
        const raw = (node.textContent || '').trim();
        if (raw && pairMap.has(raw)) {
          const lead = node.textContent.match(/^\s*/)[0];
          const trail = node.textContent.match(/\s*$/)[0];
          node.textContent = lead + pairMap.get(raw) + trail;
        }
      }
    }
  });

  nameInspirations();

  // Refresh status pills & stepper text
  const livePill = document.getElementById('liveStatusPill');
  if (livePill) {
    const curTxt = livePill.innerText.trim();
    if (curTxt === 'Gotowy' || curTxt === 'Ready') livePill.innerText = l === 'en' ? 'Ready' : 'Gotowy';
    else if (curTxt === 'W toku' || curTxt === 'Running') livePill.innerText = l === 'en' ? 'Running' : 'W toku';
    else if (curTxt === 'Przerwano' || curTxt === 'Cancelled') livePill.innerText = l === 'en' ? 'Cancelled' : 'Przerwano';
    else if (curTxt === 'Błąd' || curTxt === 'Error') livePill.innerText = l === 'en' ? 'Error' : 'Błąd';
  }
  const liveTxt = document.getElementById('liveStatusText');
  if (liveTxt) {
    const curMsg = liveTxt.innerText.trim();
    if (curMsg === 'Oczekiwanie na polecenie...' || curMsg === 'Waiting for command...') {
      liveTxt.innerText = l === 'en' ? 'Waiting for command...' : 'Oczekiwanie na polecenie...';
    }
  }
  const provBadge = document.getElementById('providerBadge');
  if (provBadge) {
    if (currentState) provBadge.title = provBadge.innerText = originWords(currentState.last_provider);
  }
  if (currentState) {
    syncEngineSwitchUI(currentState.spec?.engine || document.getElementById('engineSelect')?.value || 'classic');
    renderEngineFallbackBadges(currentState.solver_meta || {});
    updateStepperUI(currentState);
    if (currentState.materials) populateCoreFillMaterialSelect(currentState.materials, currentState.fill_materials);
    syncBedUI(currentState.spec, currentState.bed_fit, currentState.split_report, currentState.print_report);
    splitView?.draw();
    splitView?.show();
    splitPanel?.draw();
    renderAbout(currentState);
    renderSizes(currentState.spec);
    renderPresetCatalog(currentState);
    renderZonesList(currentState.spec);
    renderCoreEfficiencyUI(currentState.solver_meta);
    _populateCopilotProviderSelect();
    renderStrength(currentState);
    window.updateLoadBudgetPreview?.(currentState.solver_meta);
    syncStressLegend();
    const pr = currentState.print_report || {};
    const wtPill = document.getElementById('watertightBadge');
    if (wtPill) {
      wtPill.innerText = pr.volume_cm3
        ? (pr.is_watertight ? (l === 'en' ? 'Closed mesh' : 'Siatka szczelna') : (l === 'en' ? 'Check Mesh' : 'Sprawdź Siatkę'))
        : (l === 'en' ? 'Pending' : 'Oczekuje');
    }
    const wallEl = document.getElementById('mWallAudit');
    const wa = pr.wall_audit || {};
    if (wallEl && wa.measured_min_wall_mm !== undefined) {
      wallEl.innerText = l === 'en'
        ? `min ${wa.measured_min_wall_mm} mm / target ${wa.min_wall_target_mm} mm (Ø${wa.nozzle_mm} mm, thin ${wa.thin_wall_pct}%) • ${wa.status_label || ''}`
        : `min ${wa.measured_min_wall_mm} mm / cel ${wa.min_wall_target_mm} mm (Ø${wa.nozzle_mm} mm, cienkie ${wa.thin_wall_pct}%) • ${wa.status_label || ''}`;
    }
    const percEl = document.getElementById('mPercolationAudit');
    const pa = pr.percolation_audit || {};
    if (percEl && pa.status_label) {
      percEl.innerText = l === 'en'
        ? (pa.void_percolating ? `Open percolation (0 trapped pockets)` : `${pa.trapped_pocket_count} trapped pocket(s), ${pa.trapped_void_volume_cm3} cm³ • ${pa.drain_ok ? 'OK (FDM)' : 'Blocked drain!'}`)
        : pa.status_label;
    }
  } else {
    const sm1 = document.getElementById('stageMeta1');
    if (sm1 && (sm1.innerText.trim() === 'Szkic' || sm1.innerText.trim() === 'Sketch')) {
      sm1.innerText = l === 'en' ? 'Sketch' : 'Szkic';
    }
    const wtPill = document.getElementById('watertightBadge');
    if (wtPill && (wtPill.innerText.trim() === 'Oczekuje' || wtPill.innerText.trim() === 'Pending')) {
      wtPill.innerText = l === 'en' ? 'Pending' : 'Oczekuje';
    }
    const bfBadge = document.getElementById('bedFitBadge');
    if (bfBadge && (bfBadge.innerText.trim() === 'Mieści się' || bfBadge.innerText.trim() === 'Fits bed')) {
      bfBadge.innerText = l === 'en' ? 'Fits bed' : 'Mieści się';
    }
  }

  const promptInp = document.getElementById('aiPromptInput');
  if (promptInp) {
    promptInp.placeholder = l === 'en'
      ? 'Describe any object or structure, e.g.:\n• Ergonomic bionic chair with root legs & leaf-veined seat\n• Titanium bracket for 500 N under 2g gravity\n• Openwork Voronoi lattice shelf'
      : 'Wpisz dowolny przedmiot lub konstrukcję, np.:\n• Ergonomiczna drapaczka do pleców z oczkiem do zawieszenia\n• Bioniczna podstawka pod telefon z motywem liścia\n• Dom bioniczny 2 pokoje + łazienka z betonu 3D\n• Wspornik tytanowy na 500 N pod grawitacją 2g';
  }

  if (typeof window.updateHomogenHint === 'function') {
    window.updateHomogenHint(
      document.getElementById('bioPattern')?.value,
      document.getElementById('constructionMode')?.value,
      document.getElementById('optMethod')?.value,
    );
  }
  if (typeof window.formatFlairBadge === 'function') {
    const rawFl = document.getElementById('rngBionicFlair')?.value;
    const flVal = (rawFl !== undefined && rawFl !== '' && Number.isFinite(parseFloat(rawFl))) ? parseFloat(rawFl) : 0.55;
    const badgeFl = window.formatFlairBadge(flVal);
    const elBFl = document.getElementById('valBionicFlair');
    if (elBFl) elBFl.innerText = badgeFl;
  }
  if (typeof manufacturingCtrl !== 'undefined' && manufacturingCtrl && currentState?.printer_presets) {
    manufacturingCtrl.renderPrinterSelectOptions(
      currentState.printer_presets,
      document.getElementById('bedPresetSelect')?.value || currentState.spec?.bionic?.printer_profile
    );
  }
  if (typeof renderFormworkReportCard === 'function' && currentState?.solver_meta?.formwork_report) {
    renderFormworkReportCard(currentState.solver_meta.formwork_report);
  }
  if (typeof updateConceptMorphSummary === 'function') {
    updateConceptMorphSummary(currentState?.spec || null);
  }
  if (typeof window.updateRebuildModeUI === 'function') {
    window.updateRebuildModeUI();
  }
  if (typeof window.refreshAllMultiSelectLabels === 'function') {
    window.refreshAllMultiSelectLabels();
  }
  if (typeof window.syncMaterialUnifiedUI === 'function') {
    window.syncMaterialUnifiedUI();
  }
  if (typeof window.syncBionicCorticalPrintNote === 'function') {
    window.syncBionicCorticalPrintNote();
  }
  if (typeof window.onCriticSelectChange === 'function') {
    window.onCriticSelectChange();
  }
  if (typeof window.updateProviderModelNote === 'function' && currentAiStatus?.providers) {
    const pId = document.getElementById('aiProviderSelect')?.value;
    const p = currentAiStatus.providers.find(x => x.id === pId);
    if (p) window.updateProviderModelNote(p, document.getElementById('aiModelSelect')?.value || p.default_model);
  }
  if (typeof window.syncExternalCadToolsAvailability === 'function') {
    window.syncExternalCadToolsAvailability(window.latestTools || currentState?.tools);
  }
  if (lastCriticResult) {
    _renderCriticResultCard(lastCriticResult);
  }
  renderActivityList();
  const newest = window.activityEntries?.[0];                              // headline, verdict and notices follow the language at once
  if (newest) setLiveStatusPill(newest.state || 'ready', newest);
  else if (currentState?.spec) setLiveStatusPill('ready', readyLine(currentState));
  if (currentState) {
    renderFinalCheck(currentState.solver_meta || {});
    renderNotices(currentState.notices);
  }
  if (typeof manufacturingCtrl !== 'undefined' && manufacturingCtrl && typeof manufacturingCtrl.refreshLanguage === 'function') {
    manufacturingCtrl.refreshLanguage();
  }
  refreshTooltipLanguage();
  if (typeof renderVariantsGallery === 'function' && lastVariantsBatch) {
    renderVariantsGallery(lastVariantsBatch);
  }
  const genParetoEl = document.getElementById('geneticParetoChart');
  const genPf = currentState?.solver_meta?.genetic_report?.pareto_front;
  if (genParetoEl && Array.isArray(genPf) && genPf.length > 0 && typeof renderParetoSvgChart === 'function') {
    const targetSf = Number(currentState?.spec?.bionic?.target_safety_factor ?? document.getElementById('rngSafetyFactor')?.value ?? 2.0);
    renderParetoSvgChart(genParetoEl, genPf, targetSf, { mini: true, sourceKey: 'mini' });
  }
  if (typeof updateCinemaHud === 'function') {
    updateCinemaHud();
  }
  if (typeof promptDirector !== 'undefined' && promptDirector) {
    promptDirector.refreshLanguage();
  }
  if (typeof externalBody !== 'undefined') externalBody.render();
  if (typeof forceSketch !== 'undefined') forceSketch.render();
  if (typeof wowFx !== 'undefined' && wowFx) {
    wowFx.renderNatureAtlas();
    wowFx.applyWorldIdentity();
    wowFx.updateCompareCurtainOverlay();
  }
  labelKeeper.fill();
};

function init3D() {
  const canvas = document.getElementById('viewport3d');
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, stencil: true });
  renderer.setClearColor(0x000000, 0);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.08;
  renderer.localClippingEnabled = true;

  scene = new THREE.Scene();
  const initW = Math.max(1, canvas.clientWidth || 1);
  const initH = Math.max(1, canvas.clientHeight || 1);
  camera = new THREE.PerspectiveCamera(42, initW / initH, 0.5, 16000);
  camera.position.set(160, -190, 125);
  camera.up.set(0, 0, 1);

  controls = new OrbitControls(camera, renderer.domElement);
  controls.addEventListener('start', () => { cameraFitted = false; });
  const bars = new ResizeObserver(() => { onResize(); reframe(); });
  for (const el of [document.querySelector('.viewport-wrap'), document.getElementById('viewportOverlayBottom'), document.querySelector('.viewport-overlay-top')]) if (el) bars.observe(el);
  controls.enableDamping = true;
  let _clickGhostMesh = null;
  function _ensureClickGhost() {
    if (_clickGhostMesh || !scene) return _clickGhostMesh;
    const g = new THREE.Group();
    const dot = new THREE.Mesh(
      new THREE.SphereGeometry(2.2, 12, 12),
      new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.72, depthTest: false })
    );
    const arrow = new THREE.ArrowHelper(new THREE.Vector3(0, 0, 1), new THREE.Vector3(0, 0, 0), 16, 0x22d3ee, 4.5, 3.2);
    g.add(dot);
    g.add(arrow);
    g.userData.arrow = arrow;
    g.visible = false;
    scene.add(g);
    _clickGhostMesh = g;
    return g;
  }
  function _hitNormalToAxis(hit) {
    if (!hit || !hit.face || !hit.face.normal) return { normal: [0, 0, 1], axis: 'z' };
    const n = hit.face.normal.clone();
    const nMat = new THREE.Matrix3().getNormalMatrix(hit.object.matrixWorld);
    n.applyMatrix3(nMat).normalize();
    const ax = Math.abs(n.x), ay = Math.abs(n.y), az = Math.abs(n.z);
    const axis = (ax >= ay && ax >= az) ? 'x' : ((ay >= ax && ay >= az) ? 'y' : 'z');
    return {
      normal: [Math.round(n.x * 1000) / 1000, Math.round(n.y * 1000) / 1000, Math.round(n.z * 1000) / 1000],
      axis,
    };
  }
  renderer.domElement.addEventListener('pointermove', (ev) => {
    const ghost = _clickGhostMesh || (_clickOnMeshActive ? _ensureClickGhost() : null);
    if (!ghost) return;
    if (!_clickOnMeshActive || !mainMesh || !camera || !renderer) {
      ghost.visible = false;
      return;
    }
    const rect = renderer.domElement.getBoundingClientRect();
    const mouse = new THREE.Vector2(
      ((ev.clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1,
      -((ev.clientY - rect.top) / Math.max(1, rect.height)) * 2 + 1
    );
    const rc = new THREE.Raycaster();
    rc.setFromCamera(mouse, camera);
    const hits = rc.intersectObject(mainMesh, true);
    if (!hits || !hits.length) { ghost.visible = false; return; }
    const hit = hits[0];
    const info = _hitNormalToAxis(hit);
    ghost.position.copy(hit.point);
    ghost.userData.arrow.setDirection(new THREE.Vector3(info.normal[0], info.normal[1], info.normal[2]).normalize());
    ghost.visible = true;
  });
  renderer.domElement.addEventListener('click', (ev) => {
    if (!_clickOnMeshActive || !mainMesh || !camera || !renderer) return;
    const rect = renderer.domElement.getBoundingClientRect();
    const mouse = new THREE.Vector2(
      ((ev.clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1,
      -((ev.clientY - rect.top) / Math.max(1, rect.height)) * 2 + 1
    );
    const rc = new THREE.Raycaster();
    rc.setFromCamera(mouse, camera);
    const hits = rc.intersectObject(mainMesh, true);
    if (!hits || !hits.length) return;
    const hit = hits[0];
    const pt = hit.point;
    const nInfo = _hitNormalToAxis(hit);
    if (_clickGhostMesh) _clickGhostMesh.visible = false;
    handleClickOnMeshHit([
      Math.round(pt.x * 10) / 10,
      Math.round(pt.y * 10) / 10,
      Math.round(pt.z * 10) / 10,
    ], nInfo);
  });

  splitPanel = createSplitPanel({
    THREE, scene, canvas: renderer.domElement, camera: () => camera, body: () => mainMesh, isEn: () => window.currentLang === 'en', escape: escapeHtml,
    showWhole: () => { if (splitView.mode !== 'whole') splitView.setMode('whole'); }, wholeShown: () => !splitView || splitView.mode === 'whole', busy: () => _clickOnMeshActive,
  });
  splitView = createSplitView({
    THREE, scene, camera, controls, get group() { return splitGroup; }, canvas: renderer.domElement, bar: document.getElementById('splitBar'), escape: escapeHtml,
    report: () => currentState?.split_report, isEn: () => window.currentLang === 'en', clickTaken: () => _clickOnMeshActive || splitPanel.pointing, freeArea: freeViewportArea, framed: box => syncViewportBounds(box),
    animateCamera: (position, target, ms) => renderStudio.animateCameraTo(position, target, matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : ms),
    canStress: () => (currentState?.split_report?.parts || []).every(p => p.stress_url), stressed: () => partPaint === 'stress',
    onPaint: (stress) => { partPaint = stress ? 'stress' : 'parts'; loadActiveView(currentState, false); splitView.draw(); },
    onMode: onSplitViewMode,
  });

  renderStudio = createRenderStudio({
    THREE,
    renderer,
    scene,
    camera,
    controls,
    onBackdropChange: ({ mode, customUrl }) => {
      const bSel = document.getElementById('renderBackdropSelect');
      if (bSel) bSel.value = mode || 'auto';
      const layer = document.getElementById('viewportBackdropLayer');
      if (layer) {
        if (customUrl) {
          layer.style.backgroundImage = `url("${customUrl}")`;
          layer.style.display = 'block';
        } else {
          layer.style.backgroundImage = '';
          layer.style.display = 'none';
        }
      }
    },
  });
  renderStudio.applyTheme(window.currentTheme || 'dark');
  const rsState = renderStudio.getState();
  const presetSel = document.getElementById('renderPresetSelect');
  if (presetSel) presetSel.value = rsState.preset;
  const backdropSel = document.getElementById('renderBackdropSelect');
  if (backdropSel) backdropSel.value = rsState.backdropMode || 'auto';
  const shadowBtn = document.getElementById('btnToggleShadows');
  if (shadowBtn) shadowBtn.classList.toggle('btn-active', Boolean(rsState.shadowsEnabled));

  ensureGridSize(240, -35);

  clipPlane = new THREE.Plane(new THREE.Vector3(0, 0, -1), 150);
  interfacesGroup = new THREE.Group();
  bedGroup = new THREE.Group();
  splitGroup = new THREE.Group();
  scene.add(interfacesGroup);
  scene.add(bedGroup);
  scene.add(splitGroup);

  wowFx = createWowFxController({
    THREE,
    renderer,
    scene,
    camera,
    controls,
    clipPlane,
    renderStudio,
    getMainMesh: () => mainMesh,
    getGridHelper: () => gridHelper,
    getDesignScope: () => (typeof manufacturingCtrl !== 'undefined' && manufacturingCtrl ? manufacturingCtrl.getDesignScope() : 'conceptual'),
    getCurrentState: () => currentState,
    getViewMode: () => viewMode,
    getActiveMaterialContext: () => ({
      colorHex: activeColorHex,
      materialId: activeMaterialId,
      materialProcess: activeMaterialProcess,
      hasVertexColors: Boolean(mainMesh?.geometry?.attributes?.color),
    }),
    setBedBoxVisible: (v) => window.setBedBoxVisible?.(v),
    setMaterialMode: (m) => window.setMaterialMode?.(m),
    toggleCtScan: (force) => window.toggleCtScan?.(force),
    toggleHalfCutaway: () => window.toggleHalfCutaway?.(),
    toggleWolffLines: (force) => window.toggleWolffLines?.(force),
    isWolffVisible: () => Boolean(typeof morphoLab !== 'undefined' && morphoLab?.isWolffVisible?.()),
    onSettingsChanged: () => {
      if (viewMode === 'xray' && mainMesh) {
        mainMesh.material?.dispose();
        mainMesh.material = buildMainMaterial(false);
      }
      // the curtain needs the mesh with stress colours, also when the window shows the material
      if (mainMesh && !splitExplode && currentState && mainMesh.userData?.url !== activeMeshFile(currentState).url) loadActiveMesh(currentState, false);
    },
  });
  wowFx.init();
  window.syncNewFeatureBadges?.();
  startSseVersionStream();

  initDropZoneAndPaste();
  window.addEventListener('resize', onResize);
  onResize();
  animate();
}

function onResize() {
  const wrap = document.querySelector('.viewport-wrap');
  if (!wrap || wrap.clientWidth <= 0 || wrap.clientHeight <= 0) return;
  renderer.setSize(wrap.clientWidth, wrap.clientHeight);
  camera.aspect = wrap.clientWidth / wrap.clientHeight;
  camera.updateProjectionMatrix();
}

function animate() {
  requestAnimationFrame(animate);
  const nowSec = performance.now() * 0.001;
  if (renderStudio && typeof renderStudio.tick === 'function') {
    renderStudio.tick(nowSec * 1000);
  }
  if (morphoLab && typeof morphoLab.tick === 'function') {
    morphoLab.tick(nowSec);
  }
  if (wowFx && typeof wowFx.tick === 'function') {
    wowFx.tick(nowSec);
  }
  controls.update();
  if (wowFx && typeof wowFx.renderFrame === 'function') {
    wowFx.renderFrame();
  } else {
    renderer.render(scene, camera);
  }
}

// Middle of the scene that no bar covers, in pixels, and how far it lies from the middle of the picture (right and down are positive).
function freeViewportArea() {
  const c = renderer.domElement.getBoundingClientRect();
  const edge = (sel, side, fallback) => { const r = document.querySelector(sel)?.getBoundingClientRect(); return r && r.height > 0 ? r[side] : fallback; };
  const top = Math.min(edge('.viewport-overlay-top', 'bottom', c.top), c.top + c.height * 0.4), dock = edge('.viewport-side-dock', 'left', c.right);
  // whatever stands at the bottom covers the body: the refinement bar, the description and the legend, the bar of the split, the growth bar
  const low = ['#refinementDockCard:not(.dock-float)', '.viewport-bottom-row', '#splitBar', '#growthTimelineBar'].map(sel => edge(`.viewport-overlay-bottom ${sel}`, 'top', c.bottom)).filter(y => y > c.top);
  const right = dock > c.left + c.width * 0.6 ? dock : c.right, bottom = Math.max(Math.min(c.bottom, ...low) - 6, top + c.height * 0.25);
  return { width: c.width, height: c.height, freeWidth: right - c.left, freeHeight: bottom - top, shiftX: (c.left + right) / 2 - (c.left + c.right) / 2, shiftY: (top + bottom) / 2 - (c.top + c.bottom) / 2 };
}

function getActiveBox() {
  const own = splitView?.box();              // plates and steps know how much room they need
  if (own) return own;
  const box = new THREE.Box3();
  const targetObj =
    (splitGroup && splitGroup.visible && splitGroup.children.length > 0) ? splitGroup :
    (mainMesh && mainMesh.visible) ? mainMesh :
    (femPreviewMesh && femPreviewMesh.visible) ? femPreviewMesh :
    (interfacesGroup && interfacesGroup.children.length > 0) ? interfacesGroup : null;
  if (targetObj) box.setFromObject(targetObj);
  if (box.isEmpty() && currentState?.spec?.bounding_box_mm) {
    const [bx, by, bz] = currentState.spec.bounding_box_mm;
    box.set(new THREE.Vector3(-bx / 2, -by / 2, -bz / 2), new THREE.Vector3(bx / 2, by / 2, bz / 2));
  }
  return box;
}

function syncViewportBounds(refBox = null) {
  const box = refBox || getActiveBox();
  if (box.isEmpty()) return;
  const center = new THREE.Vector3();
  const size = new THREE.Vector3();
  box.getCenter(center);
  box.getSize(size);

  const maxDim = Math.max(size.x, size.y, size.z, 25);
  // near must grow with the scene: at 2 mm the depth buffer of a 27 m bridge resolves only ~50 mm, so the inside of a 90 mm wall shows through as dots
  camera.near = Math.max(0.25, maxDim * 0.002);
  camera.far = Math.max(12000, maxDim * 30);
  camera.updateProjectionMatrix();
  if (controls) controls.maxDistance = Math.max(6000, maxDim * 12);

  ensureGridSize(maxDim, box.min.z - 2.0);
  if (renderStudio) renderStudio.syncBounds(box, box.min.z - 2.0);
  renderBedBox(currentState?.spec, box);
  if (wowFx) {
    wowFx.syncScaleReference(box, currentState?.spec?.loads?.model_scale || 1.0);
    wowFx.syncCtCapTransform();
  }

  const clipSlider = document.getElementById('clipSlider');
  if (clipSlider) {
    const axisMid = -clipPlane.normal.dot(center);
    const halfBound = Math.ceil(maxDim * 0.75);
    const minSlider = Math.floor(axisMid - halfBound);
    const maxSlider = Math.ceil(axisMid + halfBound);
    const btn = document.getElementById('btnHalfClip');
    const cutawayActive = Boolean(btn && btn.classList.contains('btn-active'));
    clipSlider.min = minSlider;
    clipSlider.max = maxSlider;
    if (!cutawayActive) {
      clipSlider.value = maxSlider;
      clipPlane.constant = maxSlider + Math.max(20, maxDim * 0.25);
    }
  }
}

/** The bars around the picture have another size: the body that the program framed stays whole. The side it is seen from does not change. */
function reframe() {
  if (!cameraFitted || !controls || splitView?.mode !== 'whole') return;
  const box = getActiveBox();
  if (box.isEmpty()) return;
  const pose = poseFor(THREE, box, camera.position.clone().sub(controls.target), camera.fov, freeViewportArea());
  renderStudio?.cancelCameraAnimation();
  camera.position.copy(pose.position);
  controls.target.copy(pose.target);
  controls.update();
}

window.fitCameraToMesh = (instant = false) => {
  if (splitView?.refit(instant ? 0 : 360)) return;      // it knows which part of the scene its bar covers
  const box = getActiveBox();
  if (box.isEmpty()) return;
  camera.up.set(0, 0, 1);
  const { position: nextPos, target: center } = poseFor(THREE, box, new THREE.Vector3(0.72, -0.92, 0.65), camera.fov, freeViewportArea());
  cameraFitted = true;
  if (renderStudio && !instant) {
    renderStudio.animateCameraTo(nextPos, center, 360);
  } else {
    if (renderStudio) renderStudio.cancelCameraAnimation();
    controls.target.copy(center);
    camera.position.copy(nextPos);
    controls.update();
  }

  document.querySelectorAll('.camera-nav-btn[data-cam-view]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.camView === 'iso');
  });

  syncViewportBounds(box);
};

window.setCameraPreset = (view, instant = false) => {
  const v = String(view || 'iso').toLowerCase();
  const box = getActiveBox();
  const center = new THREE.Vector3(0, 0, 0);
  const size = new THREE.Vector3(150, 100, 62);
  if (!box.isEmpty()) {
    box.getCenter(center);
    box.getSize(size);
  }
  const sides = { top: [0, -0.002, 1], front: [0, -1, 0], side: [1, 0, 0] };      // the tiny -Y offset avoids gimbal lock when looking straight down with Z up
  camera.up.set(0, 0, 1);
  const around = box.isEmpty() ? new THREE.Box3().setFromCenterAndSize(center, size) : box;
  const { position: nextPos, target } = poseFor(THREE, around, new THREE.Vector3(...(sides[v] || [0.72, -0.92, 0.65])), camera.fov, freeViewportArea());
  cameraFitted = true;
  if (renderStudio && !instant) {
    renderStudio.animateCameraTo(nextPos, target, 360);
  } else {
    if (renderStudio) renderStudio.cancelCameraAnimation();
    camera.position.copy(nextPos);
    controls.target.copy(target);
    controls.update();
  }

  document.querySelectorAll('.camera-nav-btn[data-cam-view]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.camView === v);
  });

  if (!box.isEmpty()) syncViewportBounds(box);
};

function renderBedBox(spec, refBox = null) {
  disposeGroupChildren(bedGroup);
  if (splitView && splitView.mode !== 'whole') return;                       // the whole model against the bed says nothing about its parts; the plates bring their own bed
  if (!spec?.bionic?.printer_bed_mm) return;
  const [bx, by, bz] = spec.bionic.printer_bed_mm;
  const box = refBox || getActiveBox();
  const center = new THREE.Vector3();
  let minZ = -spec.bounding_box_mm[2] / 2;
  if (!box.isEmpty()) {
    box.getCenter(center);
    minZ = box.min.z;
  }

  const bedFit = currentState?.bed_fit;
  const fits = bedFit ? bedFit.fits_on_bed : true;
  const edgeCol = fits ? 0x38bdf8 : 0xf59e0b;

  const boxGeo = new THREE.BoxGeometry(bx, by, bz);
  const edgesGeo = new THREE.EdgesGeometry(boxGeo);
  boxGeo.dispose();
  const edgesMat = new THREE.LineBasicMaterial({ color: edgeCol, transparent: true, opacity: 0.7 });
  const wire = new THREE.LineSegments(edgesGeo, edgesMat);
  wire.position.set(0, 0, bz * 0.5);

  const plateGeo = new THREE.PlaneGeometry(bx, by);
  const plateMat = new THREE.MeshBasicMaterial({
    color: edgeCol,
    transparent: true,
    opacity: 0.08,
    side: THREE.DoubleSide,
    depthWrite: false,
  });
  const plate = new THREE.Mesh(plateGeo, plateMat);
  plate.position.set(0, 0, -0.15);

  const bedPivot = new THREE.Group();
  bedPivot.position.set(center.x, center.y, minZ);
  bedPivot.add(wire);
  bedPivot.add(plate);

  if (fits && bedFit) {
    const rotXYZ = Array.isArray(bedFit.recommended_rotation_xyz_deg) && bedFit.recommended_rotation_xyz_deg.length === 3
      ? bedFit.recommended_rotation_xyz_deg.map(v => Number(v) || 0)
      : [0, 0, Number(bedFit.recommended_rotation_z_deg || 0)];
    if (Math.abs(rotXYZ[0]) < 0.5 && Math.abs(rotXYZ[1]) < 0.5 && Math.abs(rotXYZ[2]) > 0.5) {
      bedPivot.rotation.z = THREE.MathUtils.degToRad(-rotXYZ[2]);
    } else if (rotXYZ.some(v => Math.abs(v) > 0.5)) {
      const euler = new THREE.Euler(
        THREE.MathUtils.degToRad(rotXYZ[0]),
        THREE.MathUtils.degToRad(rotXYZ[1]),
        THREE.MathUtils.degToRad(rotXYZ[2]),
        'XYZ'
      );
      const q = new THREE.Quaternion().setFromEuler(euler).invert();
      bedPivot.quaternion.copy(q);
      const halfZ = (box.isEmpty() ? (spec.bounding_box_mm[2] || 0) * 0.5 : (box.max.z - box.min.z) * 0.5);
      bedPivot.position.set(center.x, center.y, center.z);
      wire.position.set(0, 0, bz * 0.5 - halfZ);
      plate.position.set(0, 0, -halfZ - 0.15);
    }
  }
  bedGroup.add(bedPivot);

  bedGroup.visible = showBedBox;
}

function createZoneThreeMesh(z, color, isBlueprint) {
  let geom;
  const h = Math.max(z.height || 8, 2);
  const r = Math.max(z.radius || 6, 1.5);
  // polygon: vertices are absolute mm in the plane across `axis` ([x, y] for z, [x, z] for y, [y, z] for x)
  const isPolygon = z.shape === 'polygon' && Array.isArray(z.polygon_xy) && z.polygon_xy.length >= 3;
  if (isPolygon) {
    const outline = new THREE.Shape(z.polygon_xy.map(p => new THREE.Vector2(p[0], p[1])));
    geom = new THREE.ExtrudeGeometry(outline, { depth: h, bevelEnabled: false });
    geom.translate(0, 0, -h * 0.5);
    const [ex, ey, ez] = [new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1)];
    if (z.axis === 'y') geom.applyMatrix4(new THREE.Matrix4().makeBasis(ex, ez, ey.clone().negate()));
    if (z.axis === 'x') geom.applyMatrix4(new THREE.Matrix4().makeBasis(ey, ez, ex));
  } else if (z.shape === 'sphere') {
    geom = new THREE.SphereGeometry(r, 18, 12);
  } else if (z.shape === 'ellipsoid') {
    const ry = Math.max(z.hole_radius > 0 ? z.hole_radius : r, 1.5);
    const rz = Math.max(h * 0.5, 1.5);
    geom = new THREE.SphereGeometry(1, 20, 14);
    geom.scale(r, ry, rz);
  } else if (z.shape === 'dome') {
    const ry = Math.max(z.hole_radius || r, r * 0.5);
    geom = new THREE.SphereGeometry(1, 20, 12, 0, Math.PI * 2, 0, Math.PI * 0.5);
    geom.rotateX(Math.PI / 2);
    geom.scale(r, ry, h);
  } else if (z.shape === 'box') {
    geom = new THREE.BoxGeometry(r * 2, (z.hole_radius > 0 ? z.hole_radius * 2 : r * 2), h);
  } else {
    geom = new THREE.CylinderGeometry(r, r, h, 24);
    if (z.axis === 'z') geom.rotateX(Math.PI / 2);
    if (z.axis === 'x') geom.rotateZ(Math.PI / 2);
  }
  const isCavity = z.role === 'room_cavity' || z.role === 'opening';
  const isSolid = z.role === 'solid_body';
  const mat = new THREE.MeshBasicMaterial({
    color,
    wireframe: !isBlueprint || isCavity,
    transparent: true,
    opacity: isBlueprint ? (isCavity ? 0.16 : (isSolid ? 0.48 : 0.42)) : (isSolid ? 0.45 : 0.36),
    depthWrite: false,
  });
  const mesh = new THREE.Mesh(geom, mat);
  if (z.shape === 'dome') {
    mesh.position.set(z.center[0], z.center[1], z.center[2] - h * 0.5);
  } else if (isPolygon) {
    const k = { x: 0, y: 1, z: 2 }[z.axis || 'z'];
    mesh.position.setComponent(k, z.center[k]);
  } else {
    mesh.position.set(z.center[0], z.center[1], z.center[2]);
  }
  return mesh;
}

function renderFunctionalZones(spec, isBlueprint = false) {
  disposeGroupChildren(interfacesGroup);

  // Bounding domain wireframe
  if (spec.bounding_box_mm) {
    const [bx, by, bz] = spec.bounding_box_mm;
    const envGeo = new THREE.BoxGeometry(bx, by, bz);
    const edgesGeo = new THREE.EdgesGeometry(envGeo);
    envGeo.dispose();
    const envMat = new THREE.LineBasicMaterial({
      color: isBlueprint ? 0x60a5fa : 0x334155,
      transparent: true,
      opacity: isBlueprint ? 0.55 : 0.25,
    });
    const env = new THREE.LineSegments(edgesGeo, envMat);
    if (Array.isArray(spec.bounding_box_center_mm)) env.position.set(...spec.bounding_box_center_mm);
    interfacesGroup.add(env);
  }

  const maxDom = Math.max(...(spec.bounding_box_mm || [160, 120, 80]), 40);

  const gcMap = {};
  for (const c of (currentState?.solver_meta?.ground_contacts || [])) {
    if (c && c.name) gcMap[c.name] = c;
  }

  for (const z of (spec.zones || [])) {
    if (!isBlueprint && (z.role === 'room_cavity' || z.role === 'opening')) continue;
    let color = 0x10b981;
    if (z.role === 'ground_contact') color = 0x06b6d4;
    else if (z.role === 'load') color = 0xf59e0b;
    else if (z.role === 'keep_out') color = 0xef4444;
    else if (z.role === 'room_cavity') color = 0x38bdf8;
    else if (z.role === 'opening') color = 0xa78bfa;
    else if (z.role === 'solid_body') color = 0x14b8a6;

    interfacesGroup.add(createZoneThreeMesh(z, color, isBlueprint));

    if (z.role === 'ground_contact' || gcMap[z.name]) {
      const gc = gcMap[z.name];
      const zFloor = (gc && Array.isArray(gc.center) && gc.center.length >= 3)
        ? gc.center[2]
        : (z.center[2] - (z.height || 5) * 0.5);
      const padR = Math.max((gc && gc.radius_mm) || (z.radius || 6) * 1.48, 5.0);
      const ringGeo = new THREE.RingGeometry(padR * 0.68, padR, 32);
      const ringMat = new THREE.MeshBasicMaterial({ color: 0x22d3ee, side: THREE.DoubleSide, transparent: true, opacity: 0.85 });
      const ringMesh = new THREE.Mesh(ringGeo, ringMat);
      ringMesh.position.set(z.center[0], z.center[1], zFloor - 0.15);
      interfacesGroup.add(ringMesh);

      const padDiscGeo = new THREE.CircleGeometry(padR * 0.68, 28);
      const padDiscMat = new THREE.MeshBasicMaterial({ color: 0x06b6d4, side: THREE.DoubleSide, transparent: true, opacity: 0.24 });
      const padDisc = new THREE.Mesh(padDiscGeo, padDiscMat);
      padDisc.position.set(z.center[0], z.center[1], zFloor - 0.18);
      interfacesGroup.add(padDisc);

      const rv = (gc && Array.isArray(gc.reaction_n)) ? gc.reaction_n : [0, 0, 1];
      const rVec = new THREE.Vector3(rv[0], rv[1], rv[2]);
      const rLen = rVec.length();
      const dir = rLen > 1e-3 ? rVec.clone().normalize() : new THREE.Vector3(0, 0, 1);
      const share = gc ? (gc.load_share_pct ?? 25) : 25;
      const arrowLen = Math.max(12, maxDom * (0.08 + 0.002 * share));
      const origin = new THREE.Vector3(z.center[0], z.center[1], zFloor);
      interfacesGroup.add(new THREE.ArrowHelper(dir, origin, arrowLen, 0x22d3ee, arrowLen * 0.30, arrowLen * 0.18));
    }

    if (z.role === 'load') {
      const vecSrc = (spec?.loads?.primary_load_mode === 'custom' && Array.isArray(spec?.loads?.primary_load_dir))
        ? spec.loads.primary_load_dir
        : z.force_vector;
      if (vecSrc) {
        const fv = new THREE.Vector3(vecSrc[0], vecSrc[1], vecSrc[2]);
        const fLen = fv.length();
        if (fLen > 1e-3) {
          const dir = fv.clone().normalize();
          const arrowLen = Math.max(18, maxDom * 0.28);
          const origin = new THREE.Vector3(z.center[0], z.center[1], z.center[2]).sub(dir.clone().multiplyScalar(arrowLen * 0.9));
          const arrow = new THREE.ArrowHelper(dir, origin, arrowLen, 0xfbbf24, arrowLen * 0.28, arrowLen * 0.16);
          interfacesGroup.add(arrow);
        }
      }
    }
  }

  if (isBlueprint) {
    for (const st of (spec.strokes || [])) {
      const col = st.kind === 'cutout'
        ? 0xf43f5e
        : (st.kind === 'ring'
          ? 0x38bdf8
          : (st.kind === 'plate' ? 0x06b6d4 : 0x2dd4bf));
      if (st.kind === 'ring' && st.points && st.points.length >= 1) {
        const tg = new THREE.TorusGeometry(st.radius_start || 15, st.radius_end || 3, 12, 32);
        const tm = new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.65, wireframe: false });
        const ring = new THREE.Mesh(tg, tm);
        ring.position.set(st.points[0][0], st.points[0][1], st.points[0][2]);
        if (st.points.length >= 2) {
          const n = new THREE.Vector3(...st.points[1]).normalize();
          if (n.lengthSq() > 0.1) ring.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), n);
        }
        interfacesGroup.add(ring);
      } else if (st.points && st.points.length >= 2) {
        const rawPts = st.points.map(p => new THREE.Vector3(p[0], p[1], p[2]));
        const pts = [rawPts[0]];
        for (let i = 1; i < rawPts.length; i++) {
          if (rawPts[i].distanceToSquared(pts[pts.length - 1]) > 1e-6) {
            pts.push(rawPts[i]);
          }
        }
        const explicitDim = (key, f, fallback) => {
          const a = st[`${key}_start`] ?? st[`${key}_end`];
          const b = st[`${key}_end`] ?? st[`${key}_start`];
          return a === undefined || a === null ? fallback : a + (b - a) * f;
        };
        const hasSection = ['width_start', 'width_end', 'thickness_start', 'thickness_end'].some(k => st[k] !== undefined && st[k] !== null);
        if (pts.length >= 2 && hasSection) {
          // explicit width / thickness: draw exactly these sizes, not the radius
          const secMat = new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.5 });
          for (let i = 0; i < pts.length - 1; i++) {
            const f = (i + 0.5) / (pts.length - 1);
            const rad = (st.radius_start || 4) + ((st.radius_end || 3) - (st.radius_start || 4)) * f;
            const dir = pts[i + 1].clone().sub(pts[i]);
            const len = dir.length();
            dir.normalize();
            let v = new THREE.Vector3(...(st.plane_normal || [0, 0, 1]));
            v.addScaledVector(dir, -v.dot(dir));
            if (v.length() < 1e-3) v = new THREE.Vector3(1, 0, 0).addScaledVector(dir, -dir.x);
            v.normalize();
            const u = new THREE.Vector3().crossVectors(v, dir);
            const box = new THREE.BoxGeometry(explicitDim('width', f, 2 * rad * (st.flatten_y ?? 1)), explicitDim('thickness', f, 2 * rad * (st.flatten_z ?? 1)), len);
            const seg = new THREE.Mesh(box, secMat);
            seg.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(u, v, dir));
            seg.position.copy(pts[i]).add(pts[i + 1]).multiplyScalar(0.5);
            interfacesGroup.add(seg);
          }
        } else if (pts.length >= 2) {
          const curve = new THREE.CatmullRomCurve3(pts);
          const avgR = Math.max(1.0, ((st.radius_start || 4) + (st.radius_end || 3)) * 0.5);
          const tubeGeo = new THREE.TubeGeometry(curve, 24, avgR, 12, false);
          if (st.kind === 'plate' || (st.flatten_y !== undefined && st.flatten_y !== 1.0) || (st.flatten_z !== undefined && st.flatten_z !== 1.0)) {
            const fy = (st.flatten_y !== undefined) ? st.flatten_y : 1.0;
            const fz = (st.flatten_z !== undefined) ? (st.kind === 'plate' && st.flatten_z === 1.0 ? 0.32 : st.flatten_z) : (st.kind === 'plate' ? 0.32 : 1.0);
            tubeGeo.computeBoundingBox();
            const tc = new THREE.Vector3();
            if (tubeGeo.boundingBox) tubeGeo.boundingBox.getCenter(tc);
            tubeGeo.translate(-tc.x, -tc.y, -tc.z);
            tubeGeo.scale(1.0, fy, fz);
            tubeGeo.translate(tc.x, tc.y, tc.z);
          }
          const tubeMat = new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.58 });
          interfacesGroup.add(new THREE.Mesh(tubeGeo, tubeMat));
        }
      }
    }
  }

  interfacesGroup.visible = isBlueprint || (showInterfaces && !splitExplode);
}

function disposeMainMesh() {
  if (mainMesh) {
    scene.remove(mainMesh);
    if (mainMesh.geometry) mainMesh.geometry.dispose();
    if (Array.isArray(mainMesh.material)) mainMesh.material.forEach(m => m.dispose());
    else if (mainMesh.material) mainMesh.material.dispose();
    mainMesh = null;
  }
}

function disposeFemPreviewMesh() {
  if (femPreviewMesh) {
    scene.remove(femPreviewMesh);
    if (femPreviewMesh.geometry) femPreviewMesh.geometry.dispose();
    if (Array.isArray(femPreviewMesh.material)) femPreviewMesh.material.forEach(m => m.dispose());
    else if (femPreviewMesh.material) femPreviewMesh.material.dispose();
    femPreviewMesh = null;
  }
}

function clearSingleMeshes() {
  meshLoadToken += 1;
  if (mainMesh) mainMesh.visible = false;
  if (femPreviewMesh) femPreviewMesh.visible = false;
  splitView?.setMeshes([]);
  disposeGroupChildren(splitGroup);
  splitGroup.visible = false;
  window._loadedAssemblyPartsMap = null;
}

function buildMainMaterial(useStress) {
  if (viewMode === 'xray' && wowFx) {
    return wowFx.buildXrayMaterial();
  }
  if (renderStudio) {
    return renderStudio.buildMaterial({
      viewMode,
      useStress,
      colorHex: activeColorHex,
      materialId: activeMaterialId,
      materialProcess: activeMaterialProcess,
      clipPlane,
    });
  }
  if (useStress) {
    return new THREE.MeshStandardMaterial({
      vertexColors: true,
      roughness: 0.42,
      metalness: 0.05,
      side: THREE.DoubleSide,
      clippingPlanes: [clipPlane],
    });
  }
  let col = activeColorHex;
  let metal = 0.15, rough = 0.35, wire = false;
  if (viewMode === 'xray') {
    return new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0c4a6e,
      emissiveIntensity: 0.35,
      roughness: 0.25,
      metalness: 0.05,
      transparent: true,
      opacity: 0.28,
      depthWrite: false,
      side: THREE.DoubleSide,
      clippingPlanes: [clipPlane],
    });
  }
  if (viewMode === 'bone') { col = 0xe7dfd3; metal = 0.08; rough = 0.36; }
  else if (viewMode === 'wireframe') { col = 0x10b981; wire = true; }
  return new THREE.MeshStandardMaterial({
    color: col,
    roughness: rough,
    metalness: metal,
    wireframe: wire,
    side: THREE.DoubleSide,
    clippingPlanes: [clipPlane],
  });
}

// File of the shown mesh: the one with stress colours when this mode or a side of the split curtain needs them.
function activeMeshFile(data) {
  const cmp = wowFx?.getSettings?.() || {};
  const wanted = viewMode === 'stress' || (cmp.compareEnabled && (cmp.compareLeftMode === 'stress' || cmp.compareRightMode === 'stress'));
  return wanted && data?.stress_ply_url ? { url: data.stress_ply_url, ply: true } : { url: data?.stl_url, ply: false };
}

function loadActiveMesh(data, refitAfterLoad = false) {
  const myToken = ++meshLoadToken;
  const useStress = viewMode === 'stress' && data.stress_ply_url;
  const { url, ply } = activeMeshFile(data);
  if (!url) {
    if (mainMesh) {
      scene.remove(mainMesh);
      if (mainMesh.geometry) mainMesh.geometry.dispose();
      if (mainMesh.material) mainMesh.material.dispose();
      mainMesh = null;
    }
    syncViewportBounds();
    return;
  }
  const loader = configureLoaderAuth(ply ? new PLYLoader() : new STLLoader());

  const pr = data.print_report || {};
  const matColorStr = (pr.selected_material && pr.selected_material.color_hex) ? pr.selected_material.color_hex : '#e7dfd3';
  activeColorHex = new THREE.Color(safeCssColor(matColorStr, '#e7dfd3')).getHex();
  activeMaterialId = pr.selected_material?.id || data.spec?.material || currentState?.spec?.material || data.spec?.bionic?.material_id || '';
  activeMaterialProcess = pr.selected_material?.process || '';
  const castsShadow = (viewMode !== 'wireframe' && viewMode !== 'xray');

  if (mainMesh && mainMesh.userData && mainMesh.userData.url === url && mainMesh.geometry) {
    if (mainMesh.material) mainMesh.material.dispose();
    mainMesh.material = buildMainMaterial(useStress);
    mainMesh.castShadow = castsShadow;
    mainMesh.receiveShadow = castsShadow;
    mainMesh.visible = true;
    if (refitAfterLoad) fitCameraToMesh();
    else syncViewportBounds();
    if (wowFx) wowFx.onMeshChanged(mainMesh, getActiveBox(), data?.spec?.loads?.model_scale || 1.0);
    return;
  }

  loader.load(
    url,
    (geometry) => {
      if (myToken !== meshLoadToken) {
        geometry.dispose();
        return;
      }
      if (!geometry.attributes.normal) geometry.computeVertexNormals();
      const isFirstLoad = !mainMesh;
      if (mainMesh) {
        scene.remove(mainMesh);
        mainMesh.geometry.dispose();
        mainMesh.material.dispose();
      }
      const mat = buildMainMaterial(useStress);
      mainMesh = new THREE.Mesh(geometry, mat);
      mainMesh.userData.url = url;
      mainMesh.castShadow = castsShadow;
      mainMesh.receiveShadow = castsShadow;
      mainMesh.visible = true;
      scene.add(mainMesh);
      if (isFirstLoad || refitAfterLoad) fitCameraToMesh(isFirstLoad);
      else syncViewportBounds();
      if (wowFx) wowFx.onMeshChanged(mainMesh, getActiveBox(), data?.spec?.loads?.model_scale || 1.0);
    },
    undefined,
    (err) => {
      console.warn('Mesh load failed:', url, err);
    }
  );
}

function loadFemPreviewMesh(data, refitAfterLoad = false) {
  const myToken = ++meshLoadToken;
  const url = data.fem_preview_url;
  if (!url) return;
  if (femPreviewMesh && femPreviewMesh.userData && femPreviewMesh.userData.url === url && femPreviewMesh.geometry) {
    if (femPreviewMesh.material) femPreviewMesh.material.wireframe = (viewMode === 'wireframe');
    femPreviewMesh.visible = true;
    if (refitAfterLoad) fitCameraToMesh();
    else syncViewportBounds();
    return;
  }
  const loader = configureLoaderAuth(new PLYLoader());
  loader.load(
    url,
    (geometry) => {
      if (myToken !== meshLoadToken) {
        geometry.dispose();
        return;
      }
      if (!geometry.attributes.normal) geometry.computeVertexNormals();
      if (femPreviewMesh) {
        scene.remove(femPreviewMesh);
        femPreviewMesh.geometry.dispose();
        femPreviewMesh.material.dispose();
      }
      const mat = new THREE.MeshStandardMaterial({
        vertexColors: true,
        roughness: 0.55,
        metalness: 0.05,
        flatShading: true,
        side: THREE.DoubleSide,
        clippingPlanes: [clipPlane],
        wireframe: (viewMode === 'wireframe'),
      });
      femPreviewMesh = new THREE.Mesh(geometry, mat);
      femPreviewMesh.userData.url = url;
      femPreviewMesh.castShadow = (viewMode !== 'wireframe');
      femPreviewMesh.receiveShadow = (viewMode !== 'wireframe');
      femPreviewMesh.visible = true;
      scene.add(femPreviewMesh);
      if (refitAfterLoad) fitCameraToMesh();
      else syncViewportBounds();
    },
    undefined,
    (err) => {
      console.warn('FEM preview load failed:', url, err);
    }
  );
}

function loadSplitParts(splitReport, refitAfterLoad = false) {
  const myToken = ++meshLoadToken;
  disposeGroupChildren(splitGroup);
  splitGroup.visible = true;
  const parts = splitReport?.parts || [];
  if (!parts.length) {
    window._loadedAssemblyPartsMap = null;
    return;
  }

  const manifest = currentState?.solver_meta?.formwork_report?.demolding_sequence
    || splitReport?.assembly_manifest
    || null;
  const partsMap = { __tendonMeshes: [], __partMeshes: [] };
  window._loadedAssemblyPartsMap = partsMap;

  if (Array.isArray(manifest?.tendon_paths_mm)) {
    const tendonRadius = Math.max(0.8, Number(manifest.tendon_radius_mm) || 1.8);
    for (const path of manifest.tendon_paths_mm) {
      if (!Array.isArray(path) || path.length < 2) continue;
      const pts = path
        .filter((pt) => Array.isArray(pt) && pt.length >= 3)
        .map((pt) => new THREE.Vector3(Number(pt[0]) || 0, Number(pt[1]) || 0, Number(pt[2]) || 0));
      if (pts.length < 2) continue;
      const curve = new THREE.CatmullRomCurve3(pts, false, 'catmullrom', 0.2);
      const tubularSegments = Math.max(24, pts.length * 10);
      const tubeGeo = new THREE.TubeGeometry(curve, tubularSegments, tendonRadius, 12, false);
      const tubeMat = new THREE.MeshStandardMaterial({
        color: 0x34d399,
        emissive: 0x10b981,
        emissiveIntensity: 1.3,
        roughness: 0.25,
        metalness: 0.2,
        transparent: true,
        opacity: 0.92,
        clippingPlanes: [clipPlane],
      });
      const tendonMesh = new THREE.Mesh(tubeGeo, tubeMat);
      tendonMesh.userData.isTendon = true;
      splitGroup.add(tendonMesh);
      partsMap.__tendonMeshes.push(tendonMesh);

      const anchorGeo = new THREE.SphereGeometry(tendonRadius * 1.45, 12, 12);
      const anchorMat = new THREE.MeshStandardMaterial({
        color: 0xf59e0b,
        emissive: 0xd97706,
        emissiveIntensity: 0.65,
        roughness: 0.3,
        metalness: 0.4,
        clippingPlanes: [clipPlane],
      });
      for (const endPt of [pts[0], pts[pts.length - 1]]) {
        const anchorMesh = new THREE.Mesh(anchorGeo, anchorMat);
        anchorMesh.position.copy(endPt);
        anchorMesh.userData.isTendonAnchor = true;
        splitGroup.add(anchorMesh);
      }
    }
  }

  const avgCenter = new THREE.Vector3();
  for (const p of parts) {
    const c = p.center_mm || [0, 0, 0];
    avgCenter.add(new THREE.Vector3(c[0], c[1], c[2]));
  }
  avgCenter.divideScalar(parts.length);

  const bbox = currentState?.spec?.bounding_box_mm || [160, 120, 80];
  const maxDim = Math.max(bbox[0] || 0, bbox[1] || 0, bbox[2] || 0, 40);
  const explodeOffset = Math.max(22, maxDim * 0.08);

  const stlLoader = configureLoaderAuth(new STLLoader());
  const divided = splitViews(splitReport).parts > 0;                        // a split, not separate elements of an imported body
  const loaded = [];
  let settled = 0;
  const finishPart = () => {
    settled += 1;
    if (settled === parts.length) {
      if (divided) splitView.setMeshes(loaded);
      if (manifest && wowFx) {
        const sliderEl = document.getElementById('wowAssemblySlider');
        const lblEl = document.getElementById('lblWowAssembly');
        let pct = sliderEl ? (Number(sliderEl.value) || 0) : 0;
        if (pct <= 0 && splitExplode) {
          pct = 65;
          if (sliderEl) sliderEl.value = '65';
          if (lblEl) lblEl.textContent = '65%';
        }
        wowFx.setAssemblyProgress(pct / 100, manifest, partsMap);
      } else {
        // the slider shows where the parts really are: 71% x 1.4 = the full offset set below
        const sliderEl = document.getElementById('wowAssemblySlider');
        if (sliderEl && Number(sliderEl.value) <= 0) sliderEl.value = '71';
        window.onWowAssemblySlider(sliderEl ? sliderEl.value : 71);
      }
      if (refitAfterLoad) fitCameraToMesh();
      else syncViewportBounds();
      if (divided) splitView.show();                                         // numbers stand where the parts have just been put
    }
  };
  for (const p of parts) {
    const stressed = (divided ? partPaint : viewMode) === 'stress' && parts.every((q) => q.stress_url);
    (stressed ? configureLoaderAuth(new PLYLoader()) : stlLoader).load(
      stressed ? p.stress_url : (p.in_place_url || p.url),
      (geom) => {
        if (myToken !== meshLoadToken) {
          geom.dispose();
          return;
        }
        if (divided && geom.index) { const flat = geom.toNonIndexed(); geom.dispose(); geom = flat; }      // edges of a cut stay sharp
        if (!geom.attributes.normal) geom.computeVertexNormals();
        const mat = new THREE.MeshStandardMaterial({
          color: new THREE.Color(stressed ? 0xffffff : safeCssColor(p.color_hex, '#38bdf8')),
          vertexColors: Boolean(stressed),
          roughness: 0.38,
          metalness: 0.08,
          side: THREE.DoubleSide,
          clippingPlanes: [clipPlane],
        });
        const mesh = new THREE.Mesh(geom, mat);
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        const pc = p.center_mm || [0, 0, 0];
        const dir = new THREE.Vector3(pc[0] - avgCenter.x, pc[1] - avgCenter.y, pc[2] - avgCenter.z);
        if (dir.lengthSq() > 1e-4) dir.normalize();
        mesh.userData._restPos = new THREE.Vector3(0, 0, 0);
        mesh.userData._radialOffsetVec = Array.isArray(p.explode_mm) ? new THREE.Vector3(...p.explode_mm) : dir.clone().multiplyScalar(explodeOffset);
        if (!manifest) {
          mesh.position.copy(mesh.userData._radialOffsetVec);
        }
        for (const k of [p.index, p.index != null ? String(p.index) : null, p.part_id, p.piece_id, p.filename, p.stl_filename, p.name]) {
          if (k !== null && k !== undefined && k !== '') partsMap[k] = mesh;
        }
        partsMap.__partMeshes.push(mesh);
        loaded.push({ id: p.index, mesh });
        splitGroup.add(mesh);
        finishPart();
      },
      undefined,
      (err) => {
        if (myToken !== meshLoadToken) return;
        console.warn('Split part load failed:', p.url, err);
        finishPart();
      }
    );
  }
}

// The stress scale is on the screen only when the colours are stresses; split parts have their own colours.
function syncStressLegend(data = currentState) {
  const parts = data?.split_report?.parts || [];
  const partsShown = splitExplode && parts.length > 1, divided = splitViews(data?.split_report).parts > 0;
  const coloured = (partsShown && divided ? partPaint : viewMode) === 'stress' && (!partsShown || parts.every(p => p.stress_url));
  const isEn = window.currentLang === 'en';
  document.getElementById('stressLegendWrap').style.display = coloured ? 'block' : 'none';
  document.getElementById('btnModeStress')?.classList.toggle('btn-active', viewMode === 'stress' && (coloured || !partsShown));
  const note = document.getElementById('partColoursNote');
  if (note) {
    const text = partsShown && coloured && divided ? stressNote(isEn) : partsShown && !coloured ? (isEn ? 'Colours mark the parts, not stresses.' : 'Kolory oznaczają części, nie naprężenia.') : '';
    note.style.display = text ? 'block' : 'none';
    note.textContent = text;
  }
}

function loadActiveView(data, refitCamera = false) {
  syncStressLegend(data);
  const stage = data.active_stage || 4;
  const spec = data.spec;
  clearSingleMeshes();

  if (stage === 1) {
    disposeMainMesh();
    disposeFemPreviewMesh();
    renderFunctionalZones(spec, true);
    if (refitCamera) setTimeout(() => fitCameraToMesh(), 60);
    else renderBedBox(spec);
    return;
  }

  if (stage === 2 && data.fem_preview_url) {
    disposeMainMesh();
    renderFunctionalZones(spec, false);
    loadFemPreviewMesh(data, refitCamera);
    return;
  }

  disposeFemPreviewMesh();
  renderFunctionalZones(spec, false);
  const hasMultiSplit = Boolean(data.split_report?.parts && data.split_report.parts.length > 1);
  if (stage >= 3 && splitExplode && hasMultiSplit) {
    disposeMainMesh();
    loadSplitParts(data.split_report, refitCamera);
  } else {
    loadActiveMesh(data, refitCamera);
  }
}

window.setMaterialMode = (mode) => {
  viewMode = mode;
  partPaint = mode === 'stress' ? 'stress' : 'parts';
  splitView?.draw();
  document.getElementById('btnModeStress').classList.toggle('btn-active', mode === 'stress');
  document.getElementById('btnModeMat').classList.toggle('btn-active', mode === 'active_mat');
  document.getElementById('btnModeBone').classList.toggle('btn-active', mode === 'bone');
  document.getElementById('btnModeWire').classList.toggle('btn-active', mode === 'wireframe');
  document.getElementById('btnModeXray')?.classList.toggle('btn-active', mode === 'xray');
  syncStressLegend();
  if (femPreviewMesh && femPreviewMesh.material) {
    femPreviewMesh.material.wireframe = (mode === 'wireframe');
    femPreviewMesh.castShadow = (mode !== 'wireframe');
    femPreviewMesh.receiveShadow = (mode !== 'wireframe');
  }
  if (currentState && (currentState.active_stage || 4) >= 2) {
    loadActiveView(currentState, false);
  }
  if (wowFx) wowFx.onViewModeChanged(mode);
};

window.setRenderPreset = (presetId) => {
  if (!renderStudio) return;
  const resolved = renderStudio.applyPreset(presetId);
  const sel = document.getElementById('renderPresetSelect');
  if (sel) sel.value = resolved;
  if (currentState && (currentState.active_stage || 4) >= 2) {
    if (mainMesh && mainMesh.visible) {
      const useStress = viewMode === 'stress' && Boolean(currentState.stress_ply_url);
      if (mainMesh.material) mainMesh.material.dispose();
      mainMesh.material = buildMainMaterial(useStress);
    }
  }
};

function _currentBackdropContext() {
  const spec = currentState?.spec || {};
  const promptEl = document.getElementById('aiPromptInput') || document.getElementById('aiPrompt');
  return {
    projectName: spec.project_name || '',
    description: spec.description || '',
    prompt: promptEl ? promptEl.value || '' : '',
    archetype: spec.bionic?.archetype || '',
  };
}

window.setRenderBackdrop = (backdropId) => {
  if (!renderStudio) return;
  renderStudio.setBackdrop(backdropId, _currentBackdropContext());
};

window.onCustomBackdropFile = (ev) => {
  const isEn = window.currentLang === 'en';
  const file = ev?.target?.files?.[0];
  if (!file || !renderStudio) return;
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      await renderStudio.setCustomBackdropUrl(String(reader.result || ''));
      showAgToast(isEn ? '🖼️ Custom backdrop applied.' : '🖼️ Zastosowano własne tło sceny.', 'ok', 3000);
    } catch (_e) {
      showAgToast(isEn ? '⚠️ Failed to load image backdrop.' : '⚠️ Nie udało się wczytać zdjęcia tła.', 'warn', 3500);
    }
  };
  reader.readAsDataURL(file);
  if (ev?.target) ev.target.value = '';
};

window.generateAiBackdrop = async () => {
  const isEn = window.currentLang === 'en';
  const btn = document.getElementById('btnGenerateAiBackdrop');
  const ctx = _currentBackdropContext();
  if (!ctx.prompt && !ctx.projectName) {
    showAgToast(
      isEn ? '⚠️ Enter a prompt or load a project first.' : '⚠️ Wpisz najpierw prompt lub otwórz projekt.',
      'warn',
      3500
    );
    return false;
  }
  if (btn) btn.disabled = true;
  showAgToast(
    isEn ? '✨ Generating AI backdrop for your scene...' : '✨ Generowanie fotorealistycznego tła AI...',
    'ok',
    8000
  );
  try {
    const resp = await apiFetch('/api/render/generate-backdrop', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        prompt: ctx.prompt,
        project_name: ctx.projectName,
        context_hint: `${ctx.description} ${ctx.archetype}`.trim(),
        lang: window.currentLang || 'pl',
      }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || !data.data_url) {
      const msg = data.detail || (isEn ? 'AI backdrop generation failed.' : 'Nie udało się wygenerować tła AI.');
      showAgToast(`⚠️ ${msg}`, 'warn', 5500);
      return false;
    }
    if (renderStudio) {
      await renderStudio.setCustomBackdropUrl(data.data_url);
    }
    showAgToast(
      isEn ? `✅ AI backdrop ready (${data.provider || 'AI'})` : `✅ Wygenerowano tło AI (${data.provider || 'AI'})`,
      'ok',
      4000
    );
    return true;
  } catch (err) {
    showAgToast(`⚠️ ${err?.message || err}`, 'warn', 5000);
    return false;
  } finally {
    if (btn) btn.disabled = false;
  }
};

window.toggleRenderShadows = () => {
  if (!renderStudio) return;
  const cur = Boolean(renderStudio.getState().shadowsEnabled);
  const next = renderStudio.setShadowsEnabled(!cur);
  const btn = document.getElementById('btnToggleShadows');
  if (btn) btn.classList.toggle('btn-active', next);
};

window.captureStudioRenderPng = () => {
  const isEn = window.currentLang === 'en';
  if (!renderStudio) {
    showAgToast(isEn ? '⚠️ 3D Studio renderer is not ready yet.' : '⚠️ Renderer studia 3D nie jest jeszcze gotowy.', 'warn', 3500);
    return false;
  }
  const rawName = String(currentState?.spec?.project_name || 'biotop_render').trim();
  const safeBase = rawName.replace(/[^a-zA-Z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'biotop_render';
  const filename = `${safeBase}_render.png`;
  const ok = renderStudio.captureStudioPng({ filename, theme: window.currentTheme || 'dark' });
  if (ok) {
    showAgToast(
      isEn ? `📸 Saved studio render ${filename}` : `📸 Zapisano render studia ${filename}`,
      'ok',
      4000
    );
  } else {
    showAgToast(isEn ? '⚠️ Could not capture viewport PNG.' : '⚠️ Nie udało się zapisać zrzutu PNG.', 'warn', 3500);
  }
  return ok;
};

window.toggleXrayMode = (forceState = null) => {
  const next = (forceState === true || forceState === false) ? forceState : (viewMode !== 'xray');
  window.setMaterialMode(next ? 'xray' : 'stress');
};

window.toggleInterfaces = () => {
  showInterfaces = !showInterfaces;
  const btn = document.getElementById('btnToggleZones');
  if (btn) btn.classList.toggle('btn-active', showInterfaces);
  if ((currentState?.active_stage || 4) === 1) interfacesGroup.visible = true;
  else interfacesGroup.visible = showInterfaces && !splitExplode;
};

window.setBedBoxVisible = (visible) => {
  showBedBox = Boolean(visible);
  const btn = document.getElementById('btnToggleBed');
  if (btn) btn.classList.toggle('btn-active', showBedBox);
  renderBedBox(currentState?.spec);
};

window.toggleBedBox = () => {
  window.setBedBoxVisible(!showBedBox);
};

// The scene changes between the whole model and its parts; plates and steps are ways of placing the parts.
function onSplitViewMode(mode) {
  const parts = mode !== 'whole';
  splitPanel?.draw();
  if (parts !== splitExplode) {
    splitExplode = parts;
    if (parts) partPaint = 'parts';
    document.getElementById('btnExplodeSplit')?.classList.toggle('btn-active', parts);
    if (currentState) loadActiveView(currentState, true);
  } else if (mode === 'apart') setTimeout(() => window.fitCameraToMesh(), 0);
  if ((currentState?.active_stage || 4) !== 1) interfacesGroup.visible = showInterfaces && !splitExplode;
  setTimeout(() => syncViewportBounds(), 0);
}

function syncSplitView(data) {
  const rep = data?.split_report, key = splitViews(rep).parts ? rep.parts.map(p => p.url).join('|') : '';
  if (key === shownSplit) return;
  shownSplit = key;
  partPaint = 'parts';
  splitView.reset(key && splitExplode ? 'apart' : 'whole');
}

window.openSplitView = (mode) => {
  splitView.setMode(mode);
  document.getElementById('viewport3d')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
};
window.pickSplitPart = (id) => {
  if (splitView.mode === 'whole') splitView.setMode('apart');
  splitView.pick(Number(id));                // waits for the parts when they are only being loaded
};
window.splitViewState = () => splitView.state();

window.toggleSplitExplode = () => {
  if (splitViews(currentState?.split_report).parts) {
    splitView.setMode(splitView.mode === 'whole' ? 'apart' : 'whole');
    return;
  }
  splitExplode = !splitExplode;
  document.getElementById('btnExplodeSplit').classList.toggle('btn-active', splitExplode);
  if (currentState) loadActiveView(currentState, true);
};

window.updateClipAxis = (axis) => {
  if (axis === 'z') clipPlane.normal.set(0, 0, -1);
  else if (axis === 'y') clipPlane.normal.set(0, 1, 0);
  else clipPlane.normal.set(-1, 0, 0);
  syncViewportBounds();
  const btn = document.getElementById('btnHalfClip');
  if (btn && btn.classList.contains('btn-active')) {
    const box = getActiveBox();
    const center = new THREE.Vector3();
    if (!box.isEmpty()) box.getCenter(center);
    const axisMid = Math.round(-clipPlane.normal.dot(center));
    const sl = document.getElementById('clipSlider');
    if (sl) sl.value = axisMid;
    clipPlane.constant = axisMid;
  }
  if (wowFx) wowFx.syncCtCapTransform();
};

let ctScanActive = false;
let ctScanRafId = null;
let ctScanPhase = 0;

function stopCtScan(resetToOpen = false) {
  if (ctScanRafId !== null) {
    cancelAnimationFrame(ctScanRafId);
    ctScanRafId = null;
  }
  ctScanActive = false;
  document.getElementById('btnCtScan')?.classList.remove('btn-active');
  if (resetToOpen) {
    const sl = document.getElementById('clipSlider');
    if (sl) {
      const maxVal = parseFloat(sl.max) || 120;
      sl.value = maxVal;
      clipPlane.constant = maxVal + 20;
      document.getElementById('btnHalfClip')?.classList.remove('btn-active');
    }
    if (wowFx) wowFx.syncCtCapTransform();
  }
}

window.toggleCtScan = (forceState = null) => {
  const next = (forceState === true || forceState === false) ? forceState : !ctScanActive;
  if (!next) {
    stopCtScan(true);
    return;
  }
  stopCtScan(false);
  ctScanActive = true;
  ctScanPhase = 0;
  document.getElementById('btnCtScan')?.classList.add('btn-active');
  let lastTs = performance.now();
  const tick = (now) => {
    if (!ctScanActive) return;
    const dt = Math.min(0.05, Math.max(0.001, (now - lastTs) / 1000));
    lastTs = now;
    const speed = wowFx?.getSettings?.().ctScanSpeed || 1.0;
    ctScanPhase += dt * 1.15 * speed;
    const sl = document.getElementById('clipSlider');
    if (sl) {
      const minVal = parseFloat(sl.min) ?? -120;
      const maxVal = parseFloat(sl.max) ?? 120;
      const t = 0.5 * (1 + Math.cos(ctScanPhase));
      const val = minVal + (maxVal - minVal) * t;
      sl.value = Math.round(val);
      clipPlane.constant = val;
      document.getElementById('btnHalfClip')?.classList.toggle('btn-active', val < maxVal - 0.5);
    }
    if (wowFx) wowFx.syncCtCapTransform();
    ctScanRafId = requestAnimationFrame(tick);
  };
  ctScanRafId = requestAnimationFrame(tick);
};

window.updateClipping = (val) => {
  if (ctScanActive) stopCtScan(false);
  clipPlane.constant = parseFloat(val);
  const sl = document.getElementById('clipSlider');
  const btn = document.getElementById('btnHalfClip');
  if (sl && btn) {
    const maxVal = parseFloat(sl.max) || 120;
    btn.classList.toggle('btn-active', parseFloat(val) < maxVal - 0.5);
  }
  if (wowFx) wowFx.syncCtCapTransform();
};

window.toggleHalfCutaway = () => {
  if (ctScanActive) stopCtScan(false);
  const sl = document.getElementById('clipSlider');
  if (!sl) return;
  const box = getActiveBox();
  const center = new THREE.Vector3();
  if (!box.isEmpty()) box.getCenter(center);
  const axisMid = -clipPlane.normal.dot(center);
  const maxVal = parseFloat(sl.max) || (axisMid + 120);
  const minVal = parseFloat(sl.min) || (axisMid - 120);
  const cur = parseFloat(sl.value);
  const tol = Math.max(1.0, (maxVal - minVal) * 0.02);
  const target = (Math.abs(cur - axisMid) < tol) ? maxVal : Math.round(axisMid);
  sl.value = target;
  window.updateClipping(target);
  if (target >= maxVal - 0.5) {
    clipPlane.constant = maxVal + Math.max(20, (maxVal - axisMid) * 0.35);
  }
  if (wowFx) wowFx.syncCtCapTransform();
};

window.onPrimaryLoadDirChange = () => {
  const sel = document.getElementById('primaryLoadDirSelect');
  const wrap = document.getElementById('primaryLoadCustomWrap');
  if (!sel) return;
  const val = sel.value;
  if (wrap) {
    wrap.style.display = (val === 'custom') ? 'flex' : 'none';
  }
  if (val !== 'auto' && val !== 'custom') {
    const parts = val.split(',').map(Number);
    if (parts.length === 3 && !parts.some(isNaN)) {
      const [dx, dy, dz] = parts;
      const ix = document.getElementById('loadDirX');
      const iy = document.getElementById('loadDirY');
      const iz = document.getElementById('loadDirZ');
      if (ix) ix.value = dx;
      if (iy) iy.value = dy;
      if (iz) iz.value = dz;
    }
  }
};

function notifyPromptDirectorControlsChanged(pinKey = null, pinVal = null) {
  if (typeof promptDirector === 'undefined' || !promptDirector) return;
  if (pinKey && typeof promptDirector.pinManualOverride === 'function') {
    promptDirector.pinManualOverride(pinKey, pinVal, { skipDecisionRender: !promptDirector.isAutoMode?.() });
  }
  if (!promptDirector.isAutoMode?.() && typeof promptDirector.syncFromLiveControls === 'function') {
    promptDirector.syncFromLiveControls();
  }
}

window.onSafetySliderInput = () => {
  const sl = document.getElementById('rngSafetyFactor');
  const valEl = document.getElementById('valSafetyFactor');
  const badgeEl = document.getElementById('strengthGoalBadge');
  let v = 2.0;
  if (sl && valEl) {
    v = parseFloat(sl.value) || 2.0;
    valEl.innerText = `${v.toFixed(2).replace(/0$/, '')}×`;
    if (badgeEl && currentState) {
      const mat = currentState.material_info || (currentState.materials && currentState.materials[document.getElementById('materialSelect')?.value || 'pla']);
      const baseMpa = currentState.solver_meta?.allowable_stress_mpa ?? mat?.allowable_mpa ?? (mat?.yield_mpa ? mat.yield_mpa * (mat.z_strength_factor || 0.6) : undefined);
      if (baseMpa) {
        badgeEl.innerText = `σ_dop = ${(Math.round((baseMpa / v) * 10) / 10)} MPa`;
      }
    }
  }
  notifyPromptDirectorControlsChanged('target_safety_factor', v);
};

window.switchTab = (tabId, btnEl) => {
  document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(el => el.classList.remove('active'));
  const targetContent = document.getElementById(tabId);
  if (targetContent) targetContent.classList.add('active');
  if (btnEl) {
    btnEl.classList.add('active');
  } else {
    const matchBtn = Array.from(document.querySelectorAll('.tab-btn')).find(b =>
      b.getAttribute('onclick')?.includes(`'${tabId}'`)
    );
    if (matchBtn) matchBtn.classList.add('active');
  }
};

window.useSamplePrompt = (text) => {
  document.getElementById('aiPromptInput').value = text;
};

window.activeJobId = null;
window.activeJobCancelled = false;
window.activeFetchController = null;
window.activityEntries = [];

const ACTIVITY_FALLBACK_EN = [
  ['Sprawdzanie gotowej bryły...', 'Checking finished solid body...'],
  ['🧪 Sprawdzanie gotowej bryły (MES na wokselach)...', '🧪 Checking finished solid body (voxel FEM)...'],
  ['🧹 Wyczyszczono pole modelu — gotowe pod nowy projekt / szybki draft', '🧹 Model cleared — ready for new project / fast draft'],
  ['📐 Etap 1: aktualizacja układu i wymiarów...', '📐 Stage 1: updating layout and dimensions...'],
  ['🔬 Etap 2: obliczenia MES 3D i topologii...', '🔬 Stage 2: 3D FEM & topology optimization...'],
  ['✅ Etap 2 (MES 3D) ukończony', '✅ Stage 2 (3D FEM) complete'],
  ['🕸️ Etap 3: generowanie siatki HD bionicznej...', '🕸️ Stage 3: generating HD bionic mesh...'],
  ['✅ Etap 3 (Siatka HD) ukończony', '✅ Stage 3 (HD Mesh) complete'],
  ['🖨️ Etap 4: analiza druku 3D (DfAM)...', '🖨️ Stage 4: 3D print analysis (DfAM)...'],
  ['✅ Etap 4 (Druk 3D / DfAM) ukończony', '✅ Stage 4 (3D Print / DfAM) complete'],
  ['📸 Renderowanie podglądu 4 rzutów...', '📸 Rendering 4-view preview...'],
  ['📸 Wyrenderowano podgląd 4 rzutów', '📸 Rendered 4-view preview'],
  ['🎨 Eksport projektu do Blendera (.blend)...', '🎨 Exporting project to Blender (.blend)...'],
  ['✅ Wyeksportowano scenę Blendera (.blend)', '✅ Exported Blender scene (.blend)'],
  ['📐 Eksport projektu do FreeCAD (.FCStd/.STEP)...', '📐 Exporting project to FreeCAD (.FCStd/.STEP)...'],
  ['✅ Wyeksportowano projekt FreeCAD (.FCStd/.STEP)', '✅ Exported FreeCAD project (.FCStd/.STEP)'],
  ['🤖 Antigravity odczytał aktualny stan projektu', '🤖 Antigravity read current project state'],
  ['⛔ Anulowano zadanie AI', '⛔ AI task cancelled'],
];

function translateActivityMessage(entry) {
  if (!entry) return '';
  const raw = typeof entry === 'string' ? entry : (entry.msg || '');
  if (window.currentLang !== 'en') return raw;
  if (typeof entry === 'object' && entry.message_en) return entry.message_en;
  if (typeof entry === 'object' && entry.msg_en) return entry.msg_en;
  for (const [pl, en] of ACTIVITY_FALLBACK_EN) {
    if (raw === pl) return en;
  }
  let out = raw;
  out = out
    .replace(/^✅ Gotowa bryła: zapas ([^ ]+) \(szacunek ([^)]+)\), najgorszy punkt ([^,]+), ([\d.]+) s/, '✅ Finished body: SF $1 (est. $2), worst point $3, $4 s')
    .replace(/^⚠️ Sprawdzenie gotowej bryły: /, '⚠️ Final body check: ')
    .replace(/^📦 Ładowanie wzorca '([^']+)' \(do Etapu (\d+)\)\.\.\./, "📦 Loading preset '$1' (to Stage $2)...")
    .replace(/^✅ Załadowano wzorzec '([^']+)' \(Etap (\d+)\)/, "✅ Loaded preset '$1' (Stage $2)")
    .replace(/^❌ Błąd ładowania wzorca '([^']+)': /, "❌ Error loading preset '$1': ")
    .replace(/^✅ Etap 1 ukończony — /, '✅ Stage 1 complete — ')
    .replace(/^❌ Błąd Etapu (\d+)[^:]*: /, '❌ Stage $1 error: ')
    .replace(/^🧬 Ewolucja genetyczna \(([^)]+)\)\.\.\./, '🧬 Genetic evolution ($1)...')
    .replace(/^✅ Ewolucja genetyczna ukończona /, '✅ Genetic evolution complete ')
    .replace(/^❌ Błąd ewolucji genetycznej: /, '❌ Genetic evolution error: ')
    .replace(/^🔧 ([^:]+): korekta modelu \(Etap (\d+)\)\.\.\./, '🔧 $1: refining model (Stage $2)...')
    .replace(/^✅ Zaktualizowano model '([^']+)' \(Etap (\d+)\)/, "✅ Updated model '$1' (Stage $2)")
    .replace(/^🧐 Krytyk \(([^)]+)\) ocenia model\.\.\./, '🧐 Critic ($1) evaluating model...')
    .replace(/^🧐 Ocena Krytyka ukończona/, '🧐 Critic evaluation complete')
    .replace(/^❌ Błąd oceny Krytyka: /, '❌ Critic evaluation error: ')
    .replace(/^🤖 Wysłano zadanie do /, '🤖 Dispatched task to ')
    .replace(/^🤖 (.+) pobrał zadanie ([^ ]+) i tworzy model\.\.\./, '🤖 $1 claimed task $2 and is building the model...')
    .replace(/^([⛔✅]) (.+) zakończył zadanie ([^ ]+)/, '$1 $2 finished task $3')
    .replace(/^Gotowy — (.+) \(Etap (\d+)\)/, 'Ready — $1 (Stage $2)');
  return out;
}

function renderActivityList() {
  const listEl = document.getElementById('activityLogList');
  if (!listEl) return;
  listEl.innerHTML = window.activityEntries
    .map(e => {
      const badge = e.source === 'antigravity_mcp' ? '<span style="color:#38bdf8;font-weight:700;">[AGY]</span> ' : '';
      return `<div><span style="color:var(--accent);">${escapeHtml(e.ts)}</span> ${badge}• ${escapeHtml(translateActivityMessage(e))}</div>`;
    })
    .join('');
}

function setLiveStatusPill(state = 'info', msg = '') {
  const textEl = document.getElementById('liveStatusText');
  const pillEl = document.getElementById('liveStatusPill');
  const isEn = window.currentLang === 'en';
  if (textEl && msg) textEl.innerText = translateActivityMessage(msg);
  if (pillEl) {
    if (state === 'running') {
      pillEl.innerText = isEn ? 'Running' : 'W toku';
      pillEl.style.background = 'rgba(14, 165, 233, 0.2)';
      pillEl.style.color = '#38bdf8';
    } else if (state === 'cancelled' || state === 'warn') {
      pillEl.innerText = isEn ? 'Cancelled' : 'Przerwano';
      pillEl.style.background = 'rgba(245, 158, 11, 0.22)';
      pillEl.style.color = '#fbbf24';
    } else if (state === 'error') {
      pillEl.innerText = isEn ? 'Error' : 'Błąd';
      pillEl.style.background = 'rgba(239, 68, 68, 0.22)';
      pillEl.style.color = '#f87171';
    } else {
      pillEl.innerText = isEn ? 'Ready' : 'Gotowy';
      pillEl.style.background = 'var(--accent-soft)';
      pillEl.style.color = 'var(--accent)';
    }
  }
}

window.logActivity = (msg, state = 'info', source = 'browser') => {
  const now = new Date();
  const ts = now.toTimeString().slice(0, 8);
  setLiveStatusPill(state, msg);
  if (msg) {
    const last = window.activityEntries[0];
    if (!last || last.msg !== msg) {
      window.activityEntries.unshift({ ts, msg, state, source });
      if (window.activityEntries.length > 30) window.activityEntries.pop();
      renderActivityList();
    }
  }
};

window.syncBackendActivity = (data) => {
  if (!data) return;
  if (data.activity_version !== undefined && data.activity_version !== null) {
    lastSeenActivityVersion = data.activity_version;
  }
  const backendLog = Array.isArray(data.activity_log) ? data.activity_log : null;
  if (backendLog && backendLog.length > 0) {
    const seen = new Set();
    const merged = [];
    for (const item of backendLog) {
      if (!item || !item.msg) continue;
      const key = `${item.ts}|${item.msg}`;
      if (!seen.has(key)) {
        seen.add(key);
        merged.push({
          ts: item.ts || '',
          msg: item.msg,
          message_en: item.message_en || item.msg_en || '',
          state: item.state || 'info',
          source: item.source || 'studio',
        });
      }
    }
    window.activityEntries = merged.slice(0, 30);
    renderActivityList();
  }
  const op = data.active_operation;
  showCheck(op);
  if (op && op.msg) {
    setLiveStatusPill('running', op);
  } else if (!isBusyAction) {
    if (backendLog && backendLog.length > 0) {
      const latest = backendLog[0];
      const st = latest.state === 'running' ? 'ready' : (latest.state || 'ready');
      setLiveStatusPill(st, latest);
    } else if (data.spec?.project_name) {
      setLiveStatusPill('ready', readyLine(data));
    }
  }
};

/** What the check of the finished body computes now, next to its button, with the way out; also when an agent or a rebuild started it. */
function showCheck(op) {
  const row = document.getElementById('checkLive'), on = Boolean(op && op.msg && op.source === 'fem' && op.msg.startsWith('🧪'));
  if (!row) return;
  row.style.display = on ? 'flex' : 'none';
  if (on) document.getElementById('checkStep').textContent = translateActivityMessage(op).replace(/^🧪\s*(?:[„“].*?[”]:\s*)?/, '');
  else document.getElementById('btnStopCheck').disabled = false;
}

window.stopCheck = async () => {
  const button = document.getElementById('btnStopCheck'), isEn = window.currentLang === 'en';
  button.disabled = true;                                   // one request is enough; what is already computed stays
  window.checkStopped = true;
  try {
    const res = await apiFetch('/api/check/cancel', { method: 'POST' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
  } catch (e) {
    button.disabled = false;
    window.checkStopped = false;
    showAgToast(isEn ? `The check was not stopped: ${e.message}` : `Kontroli nie udało się przerwać: ${e.message}`, 'warn', 5000);
  }
};

function showLoading(msg, subMsg = '') {
  isBusyAction = true;
  document.getElementById('loadingMsg').innerText = msg;
  const subEl = document.getElementById('loadingSubMsg');
  if (subEl) subEl.innerText = subMsg || '';
  document.getElementById('loadingSpinner').style.display = 'flex';
  if (window.innerWidth <= 980) document.querySelector('.viewport-wrap')?.scrollIntoView({ block: 'start', behavior: 'smooth' });      // one column: the work and its result are far below the button
  window.logActivity(subMsg ? `${msg} (${subMsg})` : msg, 'running');
}
// kept in Polish in the log, like every entry of the server; translateActivityMessage gives the English
const readyLine = (state) => `Gotowy — ${state?.spec?.project_name || 'BIOTOP'} (Etap ${state?.active_stage || currentState?.active_stage || 1})`;

function hideLoading() {
  isBusyAction = false;
  window.activeFetchController = null;
  document.getElementById('loadingSpinner').style.display = 'none';
  const subEl = document.getElementById('loadingSubMsg');
  if (subEl) subEl.innerText = '';
  if (!window.activeJobCancelled && !lastAgTaskId && !(currentState && currentState.active_operation)) {
    window.logActivity(readyLine(currentState), 'ready');
  }
}

window.cancelActiveProcess = async () => {
  window.activeJobCancelled = true;
  if (window.activeFetchController) {
    try { window.activeFetchController.abort(); } catch (_e) {}
    window.activeFetchController = null;
  }
  if (window.activeJobId) {
    const jid = window.activeJobId;
    window.activeJobId = null;
    try {
      await apiFetch(`/api/ai/job/${encodeURIComponent(jid)}/cancel`, { method: 'POST' });
    } catch (_e) {}
  } else {
    let ok = false;
    try { ok = (await apiFetch('/api/pipeline/cancel', { method: 'POST' })).ok; } catch (_e) { /* said below */ }
    if (!ok) {
      hideLoading();
      window.logActivity(window.currentLang === 'en' ? 'The program did not accept the cancellation: the computation may still be running.' : 'Program nie przyjął przerwania: obliczenia mogą nadal trwać.', 'error');
      return;
    }
  }
  hideLoading();
  const cancelMsg = window.currentLang === 'en' ? 'Process cancelled by user' : 'Proces anulowany przez użytkownika';
  window.logActivity(cancelMsg, 'cancelled');
  const pill = document.getElementById('aiJobStatusPill');
  if (pill) {
    pill.innerText = window.currentLang === 'en' ? 'Cancelled' : 'Anulowano';
    pill.style.background = 'rgba(245, 158, 11, 0.22)';
    pill.style.color = '#fbbf24';
  }
  const cancelBtn = document.getElementById('btnCancelAiJob');
  if (cancelBtn) cancelBtn.style.display = 'none';
  const stepEl = document.getElementById('aiJobStep');
  if (stepEl) stepEl.innerText = cancelMsg;
  const rBox = document.getElementById('aiReasoningBox');
  if (rBox) rBox.innerText = window.currentLang === 'en' ? '⛔ Process cancelled by user.' : '⛔ Proces anulowany przez użytkownika.';
};

function renderSizes(spec) {
  const box = document.getElementById('bboxInfo'), size = spec?.bounding_box_mm;
  if (!box || !size) return;
  const curves = (spec.strokes || []).length, scale = spec.loads?.model_scale || 1;
  box.innerText = window.currentLang === 'en'
    ? `Size of the model: ${size.join(' × ')} mm | Scale 1:${scale} | Organic curves: ${curves}`
    : `Wymiary modelu: ${size.join(' × ')} mm | Skala 1:${scale} | Krzywe organiczne: ${curves}`;
}

/** The list of examples lives in "Advanced parameters": the button only leads to it, from any tab, the wizard or a folded panel. */
window.openExamples = () => {
  window.toggleSidebarPanel('left', false);
  window.switchTab('tabAI');
  const block = document.getElementById('examplesBlock'), details = document.getElementById('advancedTechParamsDetails');
  if (!block || !details) return;
  details.open = true;
  if (!block.offsetParent) document.getElementById('btnToggleWizardMode')?.click();                 // the first steps of the wizard hide the advanced parameters
  requestAnimationFrame(() => {
    block.scrollIntoView({ block: 'start', behavior: 'smooth' });
    block.focus({ preventScroll: true });
  });
};

/** The strip under the picture: name, material, mass, what it is, and what to do next. */
function renderAbout(data) {
  const box = document.getElementById('aiReasoningBox'), spec = data?.spec;
  if (!box || !spec) return;
  const isEn = window.currentLang === 'en', sm = data.solver_meta || {};
  const mass = data.active_stage >= 3 ? ownMass(sm, data.print_report, Boolean(spec.external_body)) : null, gravity = Number(spec.loads?.gravity_g ?? 1);
  if (!(spec.zones || []).length && !(spec.strokes || []).length && !spec.external_body) {
    box.innerHTML = `<button type="button" class="btn btn-sm" onclick="openExamples()">${isEn ? '🪑 Examples' : '🪑 Przykłady'}</button> <strong>${isEn ? '🌱 Empty project.' : '🌱 Pusty projekt.'}</strong> ${isEn
      ? 'Pick a ready example or describe the thing in the “Concept & AI” tab.'
      : 'Wybierz gotowy przykład albo opisz rzecz w zakładce „Koncept & AI”.'}`;
    return;
  }
  const facts = [sm.material_name || data.materials?.[spec.material]?.name || spec.material, mass && massText(mass.kg, isEn), gravity !== 1 && (isEn ? `gravity ${gravity}×` : `ciążenie ${String(gravity).replace('.', ',')}×`)].filter(Boolean).map(translateLabel);
  box.innerHTML = `<strong>🧬 ${escapeHtml(spec.project_name)}</strong> (${escapeHtml(facts.join(', '))})<br/> ${aboutDesign(spec).map((text) => escapeHtml(translateLabel(text))).join('<br/> ')}<br/> ` +
    `<span style="color:var(--highlight-blue);">${escapeHtml(stageText(data.active_stage || 4, spec.bionic?.design_scope === 'print_3d', isEn))}</span>`;
}

function updateMaterialSpecBar(mat) {
  if (!mat) return;
  const isEn = window.currentLang === 'en';
  const futureBadge = mat.is_future_material
    ? `<div style="display:inline-flex; align-items:center; gap:5px; margin-bottom:4px; padding:2px 7px; border-radius:999px; font-size:0.68rem; font-weight:800; letter-spacing:0.03em; color:#e9d5ff; background:linear-gradient(90deg, rgba(147,51,234,0.45), rgba(14,165,233,0.40)); border:1px solid rgba(192,132,252,0.55);">` +
      `🚀 ${isEn ? 'FUTURE MATERIAL' : 'MATERIAŁ PRZYSZŁOŚCI'}${mat.future_horizon ? ' • ' + escapeHtml(mat.future_horizon) : ''}</div><br/>`
    : '';
  document.getElementById('matSpecInfo').innerHTML =
    futureBadge +
    `<strong>${escapeHtml(mat.name)}</strong> (${escapeHtml(mat.process)}) — E = <strong>${(mat.E_mpa/1000).toFixed(2)} GPa</strong> | ` +
    `Re = <strong>${escapeHtml(mat.yield_mpa)} MPa</strong> | ρ = <strong>${escapeHtml(mat.density_kg_m3)} kg/m³</strong>` +
    (mat.note ? `<br/><span style="color:var(--text-soft);">ℹ️ ${escapeHtml(mat.note)}</span>` : '');
}

let activeMatCategoryFilter = 'all';

function _matchesMaterialCategory(mId, mObj, cat) {
  if (!cat || cat === 'all') return true;
  const isFoam = mObj?.process === 'FOAM' || String(mId).includes('foam') || String(mId).includes('aerogel');
  const isFuture = Boolean(mObj?.is_future_material);
  if (cat === 'future') return isFuture;
  if (cat === 'foam') return isFoam;
  if (cat === 'industrial') return !isFuture && !isFoam;
  return true;
}

function populatePrimaryMaterialSelect(materialsDict, preserveVal = null) {
  const matSel = document.getElementById('materialSelect');
  if (!matSel || !materialsDict) return;
  const isEn = window.currentLang === 'en';
  const curVal = preserveVal || matSel.value || currentState?.spec?.material || 'pla';
  if (activeMatCategoryFilter !== 'all' && curVal && materialsDict[curVal] && !_matchesMaterialCategory(curVal, materialsDict[curVal], activeMatCategoryFilter)) {
    activeMatCategoryFilter = 'all';
    document.querySelectorAll('.mat-cat-pill').forEach(b => b.classList.toggle('active', b.dataset.matCat === 'all'));
  }

  matSel.innerHTML = '';
  const grpExisting = document.createElement('optgroup');
  grpExisting.label = isEn ? '🏭 Existing Materials (3D Print / Metal / Concrete / Foams)' : '🏭 Materiały istniejące (Druk 3D / Metal / Beton / Piany)';
  const grpFuture = document.createElement('optgroup');
  grpFuture.label = isEn ? '🚀 FUTURE MATERIALS (Conceptual / Future Tech)' : '🚀 MATERIAŁY PRZYSZŁOŚCI (Koncepcyjne / Future Tech)';
  let hasExisting = false;
  let hasFuture = false;
  for (const [mId, mObj] of Object.entries(materialsDict)) {
    if (!_matchesMaterialCategory(mId, mObj, activeMatCategoryFilter)) continue;
    const optEl = document.createElement('option');
    optEl.value = mId;
    optEl.textContent = `${mObj.name} [${mObj.process} | E=${(mObj.E_mpa / 1000).toFixed(1)} GPa]`;
    if (mObj.is_future_material) {
      grpFuture.appendChild(optEl);
      hasFuture = true;
    } else {
      grpExisting.appendChild(optEl);
      hasExisting = true;
    }
  }
  if (hasExisting) matSel.appendChild(grpExisting);
  if (hasFuture) matSel.appendChild(grpFuture);
  if (curVal && Array.from(matSel.options).some(o => o.value === curVal)) {
    matSel.value = curVal;
  } else if (matSel.options.length > 0) {
    matSel.selectedIndex = 0;
  }
  const activeObj = materialsDict[matSel.value];
  if (activeObj) updateMaterialSpecBar(activeObj);
}

function populateCoreFillMaterialSelect(materialsDict, fillMaterialsDict = null, preserveVal = null) {
  const coreSel = document.getElementById('coreFillMaterialSelect');
  if (!coreSel) return;
  const isEn = window.currentLang === 'en';
  const curVal = preserveVal || coreSel.value || currentState?.spec?.bionic?.core_fill_material || 'same';
  const sig = JSON.stringify([Object.keys(materialsDict || {}), Object.keys(fillMaterialsDict || {}), isEn ? 'en' : 'pl']);
  if (coreSel.dataset.coreSig !== sig) {
    coreSel.dataset.coreSig = sig;
    coreSel.innerHTML = '';
    const sameOpt = document.createElement('option');
    sameOpt.value = 'same';
    sameOpt.textContent = isEn ? 'Same as outer skin (monomaterial)' : 'Ten sam co powłoka zewnętrzna (monomateriał)';
    coreSel.appendChild(sameOpt);

    const grpFoams = document.createElement('optgroup');
    grpFoams.label = isEn ? '🧽 Structural & Metal Foams' : '🧽 Piany strukturalne / metaliczne';
    const grpResins = document.createElement('optgroup');
    grpResins.label = isEn ? '🧪 Cast Resins / Composite Matrices' : '🧪 Żywice / Kompozyty odlewnicze';
    const grpFuture = document.createElement('optgroup');
    grpFuture.label = isEn ? '🚀 Future Tech Cores (TRL 2–5)' : '🚀 Materiały przyszłości (TRL 2–5)';

    const seenIds = new Set(['same']);
    for (const [mId, mObj] of Object.entries(materialsDict || {})) {
      const isFoam = mObj.process === 'FOAM' || String(mId).includes('foam') || String(mId).includes('aerogel');
      if (!isFoam && !mObj.is_future_material && !['pla', 'petg', 'pa12_cf', 'tpu_95a'].includes(mId)) continue;
      seenIds.add(mId);
      const opt = document.createElement('option');
      opt.value = mId;
      opt.textContent = `${mObj.name} [${(mObj.E_mpa / 1000).toFixed(2)} GPa · ${mObj.density_kg_m3} kg/m³]`;
      if (mObj.is_future_material) grpFuture.appendChild(opt);
      else if (isFoam) grpFoams.appendChild(opt);
      else grpResins.appendChild(opt);
    }
    for (const [fId, fObj] of Object.entries(fillMaterialsDict || { epoxy_resin: { name: 'Żywica Epoksydowa', E_mpa: 3100, density_kg_m3: 1150 } })) {
      if (seenIds.has(fId)) continue;
      seenIds.add(fId);
      const opt = document.createElement('option');
      opt.value = fId;
      opt.textContent = `${fObj.name || fId} [${((fObj.E_mpa || 0) / 1000).toFixed(2)} GPa · ${fObj.density_kg_m3 || '-'} kg/m³]`;
      grpResins.appendChild(opt);
    }
    if (grpFoams.children.length) coreSel.appendChild(grpFoams);
    if (grpResins.children.length) coreSel.appendChild(grpResins);
    if (grpFuture.children.length) coreSel.appendChild(grpFuture);
  }
  if (curVal && !Array.from(coreSel.options).some(o => o.value === curVal)) {
    const extraOpt = document.createElement('option');
    extraOpt.value = curVal;
    extraOpt.textContent = materialsDict?.[curVal]?.name || curVal;
    coreSel.appendChild(extraOpt);
  }
  coreSel.value = curVal || 'same';
}

window.setMaterialCategoryFilter = (cat) => {
  activeMatCategoryFilter = cat || 'all';
  document.querySelectorAll('.mat-cat-pill').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.matCat === activeMatCategoryFilter);
  });
  if (currentState?.materials) {
    const prev = document.getElementById('materialSelect')?.value;
    const matSel = document.getElementById('materialSelect');
    if (matSel) {
      matSel.innerHTML = '';
      const isEn = window.currentLang === 'en';
      const grpExisting = document.createElement('optgroup');
      grpExisting.label = isEn ? '🏭 Existing Materials' : '🏭 Materiały istniejące';
      const grpFuture = document.createElement('optgroup');
      grpFuture.label = isEn ? '🚀 Future Materials' : '🚀 Materiały przyszłości';
      let hasExisting = false;
      let hasFuture = false;
      for (const [mId, mObj] of Object.entries(currentState.materials)) {
        if (!_matchesMaterialCategory(mId, mObj, activeMatCategoryFilter)) continue;
        const optEl = document.createElement('option');
        optEl.value = mId;
        optEl.textContent = `${mObj.name} [${mObj.process} | E=${(mObj.E_mpa / 1000).toFixed(1)} GPa]`;
        if (mObj.is_future_material) {
          grpFuture.appendChild(optEl);
          hasFuture = true;
        } else {
          grpExisting.appendChild(optEl);
          hasExisting = true;
        }
      }
      if (hasExisting) matSel.appendChild(grpExisting);
      if (hasFuture) matSel.appendChild(grpFuture);
      if (prev && Array.from(matSel.options).some(o => o.value === prev)) {
        matSel.value = prev;
      } else if (matSel.options.length > 0) {
        matSel.selectedIndex = 0;
        window.onMaterialChanged();
        return;
      }
      if (currentState.materials[matSel.value]) updateMaterialSpecBar(currentState.materials[matSel.value]);
    }
  }
  window.refreshActiveFemMaterialBanner();
};

window.setMaterialStructureMode = (mode) => {
  const m = mode || 'mono';
  const chkFw = document.getElementById('chkFormworkEnabled');
  const coreSel = document.getElementById('coreFillMaterialSelect');
  const fibEl = document.getElementById('rngFoamFiber');
  const fibValEl = document.getElementById('valFoamFiber');
  if (m === 'mono') {
    if (chkFw && chkFw.checked) {
      chkFw.checked = false;
      if (typeof window.onFormworkChanged === 'function') window.onFormworkChanged(false);
    }
    if (coreSel) coreSel.value = 'same';
    if (fibEl) fibEl.value = '0';
    if (fibValEl) fibValEl.innerText = '0%';
    notifyPromptDirectorControlsChanged('core_fill_material', 'same');
  } else if (m === 'composite') {
    if (chkFw && chkFw.checked) {
      chkFw.checked = false;
      if (typeof window.onFormworkChanged === 'function') window.onFormworkChanged(false);
    }
    if (coreSel && (!coreSel.value || coreSel.value === 'same')) {
      coreSel.value = 'pu_foam_structural';
      notifyPromptDirectorControlsChanged('core_fill_material', coreSel.value);
    }
  } else if (m === 'formwork') {
    if (chkFw) chkFw.checked = true;
    if (typeof window.onFormworkChanged === 'function') window.onFormworkChanged(false);
  }
  window.syncMaterialUnifiedUI();
  window.scheduleRebuild(false);
};

window.refreshActiveFemMaterialBanner = (stateOverride = null) => {
  const st = stateOverride || currentState || {};
  const isEn = window.currentLang === 'en';
  const eff = st.effective_fem_material;
  const matId = document.getElementById('materialSelect')?.value || st.spec?.material || 'pla';
  const coreId = document.getElementById('coreFillMaterialSelect')?.value || st.spec?.bionic?.core_fill_material || 'same';
  const chkFw = !!document.getElementById('chkFormworkEnabled')?.checked;
  const fwFillId = document.getElementById('fwFillMaterial')?.value || st.spec?.bionic?.formwork?.fill_material || 'epoxy_resin';
  const uiMatchesState = Boolean(
    eff && eff.mode &&
    matId === (st.spec?.material || 'pla') &&
    coreId === (st.spec?.bionic?.core_fill_material || 'same') &&
    chkFw === Boolean(st.spec?.bionic?.formwork?.enabled) &&
    (!chkFw || fwFillId === (st.spec?.bionic?.formwork?.fill_material || 'epoxy_resin'))
  );
  const useEffMode = Boolean(eff && eff.mode && (stateOverride || uiMatchesState || !st.spec));
  const effMode = useEffMode
    ? eff.mode
    : (chkFw ? 'formwork' : (coreId && coreId !== 'same' ? 'composite_skin_core' : 'mono'));

  let labelText = '';
  let pillText = '';
  if (effMode === 'formwork') {
    const shellId = (useEffMode && eff?.shell_material_id) ? eff.shell_material_id : matId;
    const fillId = (useEffMode && eff?.core_material_id) ? eff.core_material_id : fwFillId;
    const shellName = st.materials?.[shellId]?.name || eff?.shell_material_name || shellId;
    const fillName = st.fill_materials?.[fillId]?.name || eff?.core_material_name || fillId;
    const extraE = (useEffMode && eff?.E_mpa)
      ? ` · E_ef≈${(Number(eff.E_mpa) / 1000).toFixed(2)} GPa`
      : '';
    labelText = `🏗️ ${escapeHtml(shellName)} + ${escapeHtml(fillName)} (${isEn ? 'Formwork composite' : 'Kompozyt szalunkowy'})${escapeHtml(extraE)}`;
    pillText = `🏗️ ${shellName} + ${fillName}`;
  } else if (effMode === 'composite_skin_core') {
    const shellId = (useEffMode && eff?.shell_material_id) ? eff.shell_material_id : matId;
    const cId = (useEffMode && eff?.core_material_id) ? eff.core_material_id : coreId;
    const shellName = st.materials?.[shellId]?.name || eff?.shell_material_name || shellId;
    const coreName = st.materials?.[cId]?.name || st.fill_materials?.[cId]?.name || eff?.core_material_name || cId;
    const extraE = (useEffMode && eff?.E_mpa)
      ? ` · E_ef≈${(Number(eff.E_mpa) / 1000).toFixed(2)} GPa`
      : '';
    labelText = `🧪 ${escapeHtml(shellName)} + ${escapeHtml(coreName)}${escapeHtml(extraE)}`;
    pillText = `🧪 ${shellName} + ${coreName}`;
  } else if (useEffMode && eff && eff.E_mpa) {
    const effLbl = (isEn ? eff.label_en : eff.label_pl) || eff.effective_name || matId;
    labelText = `🧱 ${escapeHtml(effLbl)} · E=${(Number(eff.E_mpa) / 1000).toFixed(2)} GPa · σ_y=${eff.yield_mpa ?? '-'} MPa`;
    pillText = `🧪 ${eff.effective_name || st.materials?.[eff.effective_id || matId]?.name || matId}`;
  } else {
    const matName = st.materials?.[matId]?.name || matId;
    labelText = `🧱 ${escapeHtml(matName)} (${isEn ? 'Monomaterial' : 'Monomateriał'})`;
    pillText = `🧪 ${matName}`;
  }

  const banner = document.getElementById('activeFemMaterialBanner');
  if (banner) {
    banner.innerHTML = `${isEn ? 'Active in FEM' : 'Aktywny w MES'}: <strong>${labelText}</strong>`;
  }
  const rightPill = document.getElementById('rightFemMaterialPill');
  if (rightPill) {
    rightPill.textContent = pillText.replace(' ', isEn ? ' Material: ' : ' Materiał: ');
  }
};

window.syncMaterialUnifiedUI = () => {
  const isEn = window.currentLang === 'en';
  const chkFw = Boolean(document.getElementById('chkFormworkEnabled')?.checked);
  const coreVal = document.getElementById('coreFillMaterialSelect')?.value || 'same';
  const fibVal = parseFloat(document.getElementById('rngFoamFiber')?.value || '0') || 0;
  const activeStruct = chkFw ? 'formwork' : ((coreVal !== 'same' || fibVal > 0.01) ? 'composite' : 'mono');

  document.querySelectorAll('#matStructureSwitcher .mat-struct-pill').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.matStruct === activeStruct);
  });

  const badge = document.getElementById('matModeBadge');
  if (badge) {
    const badges = {
      mono: isEn ? 'Monomaterial' : 'Monomateriał',
      composite: isEn ? 'Skin + Core' : 'Powłoka + Rdzeń',
      formwork: isEn ? 'Formwork' : 'Szalunek',
    };
    badge.textContent = badges[activeStruct];
  }

  const lblPrimary = document.getElementById('lblPrimaryMaterialSelect');
  if (lblPrimary) {
    if (activeStruct === 'composite') {
      lblPrimary.textContent = isEn ? 'Outer skin / shell material:' : 'Materiał powłoki zewnętrznej (Skóra):';
    } else if (activeStruct === 'formwork') {
      lblPrimary.textContent = isEn ? 'Formwork shell material:' : 'Materiał powłoki szalunku:';
    } else {
      lblPrimary.textContent = isEn ? 'Primary material (or outer skin):' : 'Materiał główny (lub powłoka zewnętrzna):';
    }
  }

  const coreWrap = document.getElementById('coreCompositeWrap');
  if (coreWrap) coreWrap.style.display = activeStruct === 'composite' ? 'flex' : 'none';
  const fwSummaryWrap = document.getElementById('formworkMatSummaryWrap');
  if (fwSummaryWrap) fwSummaryWrap.style.display = activeStruct === 'formwork' ? 'flex' : 'none';
  const fwSummaryTxt = document.getElementById('formworkMatSummaryText');
  if (fwSummaryTxt && activeStruct === 'formwork') {
    const fillId = document.getElementById('fwFillMaterial')?.value || 'epoxy_resin';
    const reinfId = document.getElementById('fwReinforcement')?.value || 'none';
    const fillName = currentState?.fill_materials?.[fillId]?.name || fillId;
    const reinfName = currentState?.reinforcements?.[reinfId]?.name || reinfId;
    const pct = document.getElementById('fwReinfPct')?.value ?? 10;
    fwSummaryTxt.innerHTML = isEn
      ? `Active formwork cast: <strong>${escapeHtml(fillName)}</strong>${reinfId !== 'none' ? ` + ${escapeHtml(reinfName)} (${pct}%)` : ''}.`
      : `Aktywny zalew szalunku: <strong>${escapeHtml(fillName)}</strong>${reinfId !== 'none' ? ` + ${escapeHtml(reinfName)} (${pct}%)` : ''}.`;
  }
  window.updateCoreFillFutureBadge();
  window.refreshActiveFemMaterialBanner();
};

window.updateCoreFillFutureBadge = () => {
  const sel = document.getElementById('coreFillMaterialSelect');
  const badge = document.getElementById('coreFillFutureBadge');
  if (!sel || !badge) return;
  const val = sel.value || 'same';
  const matObj = currentState?.materials?.[val];
  const isFuture = Boolean(
    matObj?.is_future_material ||
    ['cmf_steel_foam', 'cmf_titanium_foam', 'graphene_aerogel_foam', 'niti_shape_memory_foam',
     'bulk_metallic_glass', 'cnt_buckypaper_composite', 'diamond_nanothread_matrix',
     'spider_silk_biocomposite', 'self_healing_bionic_ceramic', 'mycelium_bio_concrete_living',
     'auxetic_metamaterial_alloy'].includes(val)
  );
  badge.style.display = isFuture ? '' : 'none';
};

window.onCoreFillMaterialChanged = () => {
  const val = document.getElementById('coreFillMaterialSelect')?.value || 'same';
  window.syncMaterialUnifiedUI();
  notifyPromptDirectorControlsChanged('core_fill_material', val);
  scheduleRebuild();
};

function updateStepperUI(data) {
  const active = data.active_stage || 1;
  const st = data.stage_status || {};
  const tm = data.stage_timings || {};
  const stageKeys = ['layout', 'fem', 'mesh', 'print_prep'];
  const isEn = window.currentLang === 'en';

  for (let i = 1; i <= 4; i++) {
    const pill = document.getElementById(`stepPill${i}`);
    const meta = document.getElementById(`stageMeta${i}`);
    const key = stageKeys[i - 1];
    const status = st[key] || 'pending';
    pill.classList.remove('active', 'ready', 'stale', 'pending');
    pill.classList.add(status);
    if (i === active) pill.classList.add('active');

    if (status === 'stale') meta.innerText = isEn ? 'Stale' : 'Nieakt.';
    else if (tm[key] !== undefined) meta.innerText = `${tm[key]}s`;
    else meta.innerText = status === 'ready' ? 'OK' : (isEn ? 'Pending' : 'Czeka');
  }

  const nextBtn = document.getElementById('btnNextStage');
  if (nextBtn) {
    const labels = isEn ? {
      1: '▶ Stage 2: 3D FEM',
      2: '▶ Stage 3: HD Mesh',
      3: '▶ Stage 4: Print & Split',
      4: '✅ Stage 4 Active',
    } : {
      1: '▶ Etap 2: Fizyka MES',
      2: '▶ Etap 3: Siatka HD',
      3: '▶ Etap 4: Druk & Podział',
      4: '✅ Etap 4 Aktywny',
    };
    nextBtn.innerText = labels[active] || (isEn ? '▶ Next Stage' : '▶ Następny Etap');
    nextBtn.disabled = (active >= 4);
  }
}

function updateBedFitBadgesAndInfo(spec, bedFit, pr) {
  const bed = spec?.bionic?.printer_bed_mm || [220, 220, 250];
  const ext = bedFit?.part_extents_mm || spec.bounding_box_mm || [0, 0, 0];
  const overflow = [];
  ['X', 'Y', 'Z'].forEach((ax, idx) => {
    if ((ext[idx] || 0) > (bed[idx] || 220)) overflow.push(ax);
  });
  const fits = bedFit && bedFit.overflow_axes && !bedFit._clientRecomputed
    ? bedFit.fits_on_bed
    : (overflow.length === 0);
  const ov = (bedFit && !bedFit._clientRecomputed) ? (bedFit.overflow_axes || []) : overflow;
  const rotZ = Number(bedFit?.recommended_rotation_z_deg || 0);
  const rotXYZ = Array.isArray(bedFit?.recommended_rotation_xyz_deg) && bedFit.recommended_rotation_xyz_deg.length === 3
    ? bedFit.recommended_rotation_xyz_deg.map(v => Number(v) || 0)
    : [0, 0, rotZ];
  const hasXYRot = Math.abs(rotXYZ[0]) > 0.5 || Math.abs(rotXYZ[1]) > 0.5;
  const hasZRot = Math.abs(rotXYZ[2]) > 0.5 || Math.abs(rotZ) > 0.5;
  const hasRot = fits && (hasXYRot || hasZRot);

  const badge = document.getElementById('bedFitBadge');
  const mini = document.getElementById('bedFitMiniBadge');
  const isEn = window.currentLang === 'en';
  let txt;
  const isUnconstrained = Boolean(bedFit?.conceptual_unconstrained);
  const divided = splitOnBed(currentState?.split_report);
  const settled = fits || Boolean(divided && !divided.misfits.length);
  if (divided) {
    txt = isEn ? `Divided: ${divided.parts} parts` : `Podzielony: ${divided.parts} cz.`;
  } else if (fits) {
    if (hasXYRot) {
      const rotStr = rotXYZ.map(v => `${Math.round(v)}°`).join('/');
      txt = isEn ? `Fits (rot ${rotStr})` : `Mieści się (${rotStr})`;
    } else if (hasZRot) {
      const deg = Math.round(rotXYZ[2] || rotZ);
      txt = isEn ? `Fits (rot ${deg}°)` : `Mieści się (obrót ${deg}°)`;
    } else {
      txt = isEn ? 'Fits bed' : 'Mieści się';
    }
  } else if (isUnconstrained) {
    txt = isEn ? `Exceeds bed (${ov.join(',')}) · info` : `Poza stołem (${ov.join(',')}) · info`;
  } else {
    txt = isEn ? `Too large (${ov.join(',')})` : `Za duży (${ov.join(',')})`;
  }
  for (const el of [badge, mini]) {
    if (!el) continue;
    el.innerText = txt;
    el.title = isUnconstrained && !settled
      ? (isEn ? 'Conceptual mode: bed size shown for information only (not enforced).' : 'Tryb Koncepcyjny: przekroczenie stołu pokazane tylko informacyjnie (bez limitu).')
      : txt;
    el.style.background = settled
      ? 'rgba(16, 185, 129, 0.18)'
      : (isUnconstrained ? 'rgba(148, 163, 184, 0.16)' : 'rgba(245, 158, 11, 0.25)');
    el.style.color = settled
      ? 'var(--ok-text)'
      : (isUnconstrained ? 'var(--muted)' : 'var(--warn-text)');
  }
  const rotExt = (hasRot && Array.isArray(bedFit?.rotated_extents_mm) && bedFit.rotated_extents_mm.length === 3)
    ? (isEn ? ` → rot: ${bedFit.rotated_extents_mm.join(' × ')} mm` : ` → po obrocie: ${bedFit.rotated_extents_mm.join(' × ')} mm`)
    : '';
  document.getElementById('bedFitDetails').innerText =
    `Model: ${ext.join(' × ')} mm${rotExt} | ${isEn ? 'Bed' : 'Stół'}: ${bed.join(' × ')} mm` +
    (bedFit?.estimated_from_bbox ? (isEn ? ' (Stage 1 bbox estimate)' : ' (szacunek z bryły Etapu 1)') : '');

  const pid = spec?.bionic?.printer_profile || 'creality_k1';
  const prof = currentState?.printer_presets?.[pid];
  const infoEl = document.getElementById('printerSpecInfo');
  const line = bedLine(pr, currentState?.split_report, isEn);
  const lineHtml = line ? `<div style="margin-top:3px; color:var(${line.tone === 'ok' ? '--ok-text' : '--warn-text'});">${escapeHtml(line.text)}</div>` : '';
  if (pr?.printer_compatibility && (pr?.printer_profile?.id === pid || pid === 'custom' && !pr?.printer_profile)) {
    const about = String(pr.printer_compatibility).replace(` | ${pr.bed_orientation_warning}`, '');      // the warning is a line of its own, in the language of the screen
    infoEl.innerHTML = `🖨️ ${escapeHtml(isEn && prof ? prof.name : about)}${lineHtml}`;
  } else if (prof) {
    infoEl.innerHTML = `<strong>${escapeHtml(prof.name)}</strong> — ${escapeHtml(prof.note)}${lineHtml}`;
  } else {
    infoEl.innerHTML = `${isEn ? 'Own bed' : 'Stół własny'}: ${Math.round(bed[0])}×${Math.round(bed[1])}×${Math.round(bed[2])} mm${lineHtml}`;
  }
}

function syncBedUI(spec, bedFit, splitReport, pr = null) {
  const bed = spec?.bionic?.printer_bed_mm || [220, 220, 250];
  document.getElementById('bedX').value = Math.round(bed[0]);
  document.getElementById('bedY').value = Math.round(bed[1]);
  document.getElementById('bedZ').value = Math.round(bed[2]);

  const sel = document.getElementById('bedPresetSelect');
  const nozSel = document.getElementById('nozzleSelect');
  if (nozSel) {
    const nozVal = String(spec?.bionic?.nozzle_mm ?? 0.4);
    if (Array.from(nozSel.options).some(o => Math.abs(parseFloat(o.value) - parseFloat(nozVal)) < 0.02)) {
      const matchOpt = Array.from(nozSel.options).find(o => Math.abs(parseFloat(o.value) - parseFloat(nozVal)) < 0.02);
      if (matchOpt) nozSel.value = matchOpt.value;
    }
  }
  let pid = spec?.bionic?.printer_profile || 'creality_k1';
  const presets = currentState?.printer_presets || {};
  if (!Array.from(sel.options).some(o => o.value === pid)) {
    const matched = Object.values(presets).find(p =>
      Math.round(p.bed_mm[0]) === Math.round(bed[0]) &&
      Math.round(p.bed_mm[1]) === Math.round(bed[1]) &&
      Math.round(p.bed_mm[2]) === Math.round(bed[2])
    );
    pid = matched ? matched.id : 'custom';
  }
  sel.value = pid;

  updateBedFitBadgesAndInfo(spec, bedFit, pr);

  const zipBtn = document.getElementById('btnDownloadSplitZip');
  const expBtn = document.getElementById('btnExplodeSplit');
  const listEl = document.getElementById('splitPartsList');
  listEl.innerHTML = '';

  const parts = splitReport?.parts || [];
  const isEn = window.currentLang === 'en';
  if (parts.length > 1) {
    zipBtn.style.display = 'inline-flex';
    expBtn.style.display = 'inline-flex';
    const own = splitReport?.seam_gaps?.text, clr = Number(splitReport?.seam_clearance_mm ?? 0.2).toFixed(2);
    const gapPl = own?.pl || `${clr.replace('.', ',')} mm`, gapEn = own?.en || `${clr} mm`;
    const modeLbl = { auto: ['Auto', 'Auto'], manual: ['Wybieram sam', 'I choose'], mix: ['Mix', 'Mix'], external: ['Podział spoza programu', 'Split made outside'] }[splitReport?.split_mode];
    const styleLbl = !splitReport?.split_style ? '' : (isEn
      ? `${modeLbl ? modeLbl[1] : splitStyleName(splitReport.split_style)}, gap ${gapEn}`
      : `${modeLbl ? modeLbl[0] : splitStyleName(splitReport.split_style)}, luz ${gapPl}`);
    const sgNote = !splitReport?.stress_guided_used ? '' : splitReport?.split_mode
      ? (isEn ? ' • cuts keep away from stress peaks' : ' • cięcia z dala od szczytów naprężeń')
      : (isEn ? ' • 🎯 shifted away from FEM stress peak' : ' • 🎯 przesunięto poza szczyt MES');
    if (styleLbl) {
      listEl.innerHTML = `<div style="font-size:0.7rem; color:var(--highlight-blue); margin-bottom:2px;">${escapeHtml(styleLbl + sgNote)}</div>`;
    }
    const can = splitViews(splitReport, isEn);
    if (can.parts) {
      listEl.innerHTML += `<div class="split-row"><button type="button" class="btn btn-sm" onclick="openSplitView('plates')"${can.plates ? '' : ' disabled'}>${isEn ? `Plates (${can.plates})` : `Stoły (${can.plates})`}</button>`
        + `<button type="button" class="btn btn-sm" onclick="openSplitView('steps')">${isEn ? 'Put it together' : 'Złóż krok po kroku'}</button></div>`
        + (can.whyNoSteps ? `<div style="font-size:0.73rem; line-height:1.4; color:var(--warn-text);">${escapeHtml(can.whyNoSteps)}</div>` : '');
    }
    for (const p of parts) {
      const partUrl = safeUrl(p.url);
      const partColor = safeCssColor(p.color_hex, '#38bdf8');
      const extTxt = Array.isArray(p.extents_mm) ? p.extents_mm.join('×') : '';
      const dispName = can.parts ? partName(splitReport, p.index, isEn) : String(p.name || '');
      listEl.innerHTML += `<div class="split-part-row" style="border-left-color:${partColor};">
        <div>
          ${can.parts ? `<button type="button" class="split-link" onclick="pickSplitPart(${Number(p.index)})">${escapeHtml(dispName)}</button>` : `<strong>${escapeHtml(dispName)}</strong>`} (${escapeHtml(extTxt)} mm)
          <span style="color:var(--muted);">• ${escapeHtml(p.volume_cm3)} cm³ ${p.is_watertight ? '✓' : '⚠️'}${p.bone_core ? ` • ${escapeHtml(coreOfPart(p, isEn))}` : ''}</span>
        </div>
        <a class="btn btn-sm" style="padding:2px 6px;" href="${escapeHtml(partUrl)}" download>STL</a>
      </div>`;
    }
    listEl.innerHTML += splitDetailsHtml(splitReport, isEn);
  } else {
    zipBtn.style.display = 'none';
    expBtn.style.display = 'none';
    if (splitExplode) {
      splitExplode = false;
      expBtn.classList.remove('btn-active');
    }
    if (splitReport && splitReport.status === 'too_many_parts') {
      listEl.innerHTML = `<div style="font-size:0.72rem; color:var(--warn-text);">⚠️ ${escapeHtml(splitReport.error || splitReport.message || (isEn ? 'Too many parts for selected bed — enlarge bed or scale down model.' : 'Zbyt wiele części dla podanego stołu — powiększ stół lub zmniejsz model.'))}</div>`;
    } else if (splitReport && parts.length === 1) {
      listEl.innerHTML = `<div style="font-size:0.72rem; color:var(--ok-text);">${isEn ? '✓ Model fits completely on the printer bed (1 part).' : '✓ Model mieści się w całości na stole (1 część).'}</div>`;
      if (splitReport.bone_core) {
        zipBtn.style.display = 'inline-flex';
        listEl.innerHTML += splitDetailsHtml(splitReport, isEn);
      }
    }
  }
}

window.formatFlairBadge = (val) => {
  const f = Math.max(0, Math.min(1, parseFloat(val ?? 0.55) || 0));
  const pct = Math.round(f * 100);
  const isEn = window.currentLang === 'en';
  if (f <= 0.30) return isEn ? `${pct}% • CAD` : `${pct}% • CAD`;
  if (f >= 0.71) return isEn ? `${pct}% • Avant-Garde` : `${pct}% • Awangarda`;
  return isEn ? `${pct}% • Sculptural` : `${pct}% • Rzeźbiarska`;
};

function getMorphologyLabelMaps(isEn) {
  const patMap = isEn ? {
    auto_supreme: 'Auto-Supreme Nature Fusion • Multi-Scale Best-of-All',
    hybrid_mix: 'Custom Biomimetic Mix • Checked ☑ Blend',
    trabecular_bone: 'Trabecular Bone • Wolff’s Law',
    plant_venation: 'Leaf Venation • Mattheck SKO',
    arboreal_canopy: 'Arboreal Structure • Constant-Stress Axiom',
    bamboo_nodes: 'Bamboo Nodes • Stress-Constrained',
    honeycomb_diatom: 'Honeycomb & Diatom • Hex Shear & Compression',
    nautilus_spiral: 'Nautilus Spiral • Logarithmic Torsion Flow',
    euplectella_glass: 'Euplectella Glass Sponge • Grid + Diagonal Bracing',
    bouligand_helicoid: 'Bouligand Helicoid • Crack-Arresting Plies',
    voronoi_truss: 'Voronoi 3D Lattice • Von Mises Criterion',
    gyroid: 'Gyroid TPMS Surface • Isotropic Stress Flow',
    schwarz_p: 'Cellular TPMS Schwarz-P • High Compressive Stiffness',
    schwarz_d: 'Schwarz Diamond TPMS • Shear Stiffness & Overhang-Free',
    spinodoid: 'Anisotropic Spinodoid • Seamless Load-Aligned Gaussian Field',
    auxetic: '3D Auxetic Lattice • Negative Poisson Ratio & Impact Absorption',
    solid: 'Solid Shell • SIMP Compliance Minimization',
  } : {
    auto_supreme: 'Auto-Fuzja Natury • Wieloskalowa hybryda najlepszych wzorów',
    hybrid_mix: 'Własny Miks Strategii • Mieszanka zaznaczonych ☑',
    trabecular_bone: 'Kość gąbczasta • Prawo Wolffa',
    plant_venation: 'Unerwienie liścia • SKO Matthecka',
    arboreal_canopy: 'Struktura drzewiasta • Aksjomat stałego naprężenia',
    bamboo_nodes: 'Węzły bambusa • Ograniczenia naprężeń',
    honeycomb_diatom: 'Plastry miodu i Okrzemki • Sześciokątna stabilność',
    nautilus_spiral: 'Muszla Nautilusa • Logarytmiczna spirala skrętna',
    euplectella_glass: 'Gąbka Euplectella • Kratownica + zastrzały ukośne',
    bouligand_helicoid: 'Skorupa Bouliganda • Pasma helikoidalne przeciw pękaniu',
    voronoi_truss: 'Kratownica Voronoi 3D • Kryterium Von Misesa',
    gyroid: 'Powierzchnia TPMS Gyroid • Izotropowy przepływ naprężeń',
    schwarz_p: 'Komórkowa TPMS Schwarz-P • Wysoka sztywność ściskana',
    schwarz_d: 'TPMS Schwarz-D Diament • Wytrzymałość na ścinanie bez podpór',
    spinodoid: 'Spinodoid • Anizotropowe pole Gaussa wzdłuż naprężeń',
    auxetic: 'Auksetyk 3D • Ujemny współczynnik Poissona i pochłanianie energii',
    solid: 'Lita powłoka • Minimalizacja podatności SIMP',
  };
  const optMap = isEn ? {
    auto_supreme: 'Auto-Supreme FEM (Stress + Wolff + SKO + SIMP)',
    hybrid_mix: 'Custom FEM Mix (Checked ☑)',
    simp: 'SIMP (Classic FEM)',
    stress_constrained: 'Stress-Constrained (Von Mises)',
    bone_remodeling: 'Wolff’s Law',
    sko_tree: 'Mattheck SKO (as bone remodels)',
    force_form: 'Form from forces (stiffest solid part)',
  } : {
    auto_supreme: 'Auto-Fuzja MES (Stress + Wolff + SKO + SIMP)',
    hybrid_mix: 'Własny Miks Praw MES (Zaznaczone ☑)',
    simp: 'SIMP (Klasyczny MES)',
    stress_constrained: 'Optymalizacja naprężeniowa (Von Mises)',
    bone_remodeling: 'Prawo Wolffa',
    sko_tree: 'SKO Matthecka (jak przebudowa kości)',
    force_form: 'Forma z sił (najsztywniejsza lita część)',
  };
  const modeMap = isEn ? {
    auto_supreme: 'Auto-Fusion Forms',
    hybrid_mix: 'Mixed Forms',
    solid_shell: 'Solid Shell',
    openwork_lattice: 'Openwork Lattice',
    skeletal_truss: '3D Skeletal Truss',
    exoskeleton_ribs: 'Exoskeleton Ribs',
    double_skin: 'Double-Skin Sandwich',
    hyper_spatial: 'Hyper-Spatial 3D',
    graded_cellular: 'Graded Cellular (FGM)',
    geodesic_diagrid: 'Geodesic Diagrid',
    ribbed_monocoque: 'Ribbed Monocoque',
    tension_membrane: 'Tension Membrane',
  } : {
    auto_supreme: 'Auto-Fuzja Form',
    hybrid_mix: 'Miks Form',
    solid_shell: 'Powłoka Pełna',
    openwork_lattice: 'Ażurowa Sieć',
    skeletal_truss: 'Kratownica 3D',
    exoskeleton_ribs: 'Egzoszkielet',
    double_skin: 'Sandwich 3D',
    hyper_spatial: 'Hiper-3D',
    graded_cellular: 'FGM Gradientowa',
    geodesic_diagrid: 'Geodezyjna Diagrid',
    ribbed_monocoque: 'Monokok Żebrowany',
    tension_membrane: 'Membrana Napięta',
  };
  return { patMap, optMap, modeMap };
}

window.syncCharacterControls = (_source = 'bionic') => {
  const bioPat = document.getElementById('bioPattern');
  const bioMode = document.getElementById('constructionMode');
  const bioSp = document.getElementById('rngSpatialFreedom');
  const bioFl = document.getElementById('rngBionicFlair');

  const spVal = parseFloat(bioSp?.value || '0') || 0;
  const pctText = Math.round(spVal * 100) + '%';
  const elBSp = document.getElementById('valSpatial');
  if (elBSp) elBSp.innerText = pctText;

  const rawFl = bioFl?.value;
  const flVal = rawFl !== undefined && rawFl !== '' ? parseFloat(rawFl) : 0.55;
  const flBadge = window.formatFlairBadge(Number.isFinite(flVal) ? flVal : 0.55);
  const elBFl = document.getElementById('valBionicFlair');
  if (elBFl) elBFl.innerText = flBadge;

  const pat = bioPat?.value || 'trabecular_bone';
  const mode = bioMode?.value || 'solid_shell';
  const optSelect = document.getElementById('optMethod');
  window.updateHomogenHint(pat, mode, optSelect?.value);
  updateConceptMorphSummary();
};

window.onSpatialFreedomInput = (source = 'bionic') => {
  window.syncCharacterControls(source);
};

window.onBionicFlairInput = (source = 'bionic') => {
  window.syncCharacterControls(source);
  const raw = document.getElementById('rngBionicFlair')?.value;
  const val = raw !== undefined && raw !== '' ? parseFloat(raw) : 0.55;
  notifyPromptDirectorControlsChanged('bionic_flair', Number.isFinite(val) ? val : 0.55);
};

window.onCoreExpansionInput = () => {
  const el = document.getElementById('rngCoreExpansion');
  const v = Math.max(0, Math.min(1, parseFloat(el?.value || '0') || 0));
  const badge = document.getElementById('valCoreExpansion');
  if (badge) {
    const pct = Math.round(v * 100);
    badge.innerText = pct > 0 ? `${pct}% • Gąbczasta` : '0%';
  }
  notifyPromptDirectorControlsChanged();
};

window.onAvianReinforcementInput = () => {
  const el = document.getElementById('rngAvianReinforcement');
  const v = Math.max(0, Math.min(1, parseFloat(el?.value || '0') || 0));
  const badge = document.getElementById('valAvianReinforcement');
  if (badge) {
    badge.innerText = `${Math.round(v * 100)}%`;
  }
  notifyPromptDirectorControlsChanged();
};

window.activateAvianPneumaticPreset = () => {
  if (typeof window.setInternalCoreMode === 'function') {
    window.setInternalCoreMode('avian_pneumatic');
  } else {
    const coreSel = document.getElementById('conceptualCoreSelect');
    if (coreSel) coreSel.value = 'avian_pneumatic';
  }
  const elExp = document.getElementById('rngCoreExpansion');
  const elMode = document.getElementById('coreExpansionMode');
  const elAv = document.getElementById('rngAvianReinforcement');
  const elEpi = document.getElementById('chkEpiphysisGradient');
  const elAniso = document.getElementById('chkAnisoExpansion');
  const elPor = document.getElementById('rngPorosity');
  if (elExp) elExp.value = '0.55';
  if (elMode) elMode.value = 'iso_mass';
  if (elAv) elAv.value = '0.65';
  if (elEpi) elEpi.checked = true;
  if (elAniso) elAniso.checked = true;
  if (elPor) {
    elPor.value = '0.60';
    const valPor = document.getElementById('valPorosity');
    if (valPor) valPor.innerText = '60%';
  }
  window.onCoreExpansionInput();
  window.onAvianReinforcementInput();
  updateConceptMorphSummary();
  notifyPromptDirectorControlsChanged();
  window.scheduleRebuild(false);
};

window.activateOrganicBionicPreset = () => {
  const setRng = (id, valId, val) => {
    const el = document.getElementById(id);
    if (el) el.value = String(val);
    const vEl = document.getElementById(valId);
    if (vEl) vEl.innerText = `${Math.round(val * 100)}%`;
  };
  setRng('rngBioFillet', 'valBioFillet', 0.70);
  setRng('rngMultiscale', 'valMultiscale', 0.60);
  setRng('rngStreamlineRibs', 'valStreamlineRibs', 0.65);
  setRng('rngOrganicWarp', 'valOrganicWarp', 0.45);
  setRng('rngFenestration', 'valFenestration', 0.45);
  const elEpi = document.getElementById('chkEpiphysisGradient');
  if (elEpi) elEpi.checked = true;
  notifyPromptDirectorControlsChanged();
  window.scheduleRebuild(false);
};

window.activateMetalFoamCompositePreset = () => {
  const matSel = document.getElementById('materialSelect');
  if (matSel) matSel.value = 'alsi10mg';
  if (typeof window.setInternalCoreMode === 'function') {
    window.setInternalCoreMode('fiber_reinforced_foam');
  }
  const coreMatSel = document.getElementById('coreFillMaterialSelect');
  if (coreMatSel) coreMatSel.value = 'cmf_steel_foam';
  if (typeof window.updateCoreFillFutureBadge === 'function') window.updateCoreFillFutureBadge();
  const elFib = document.getElementById('rngFoamFiber');
  if (elFib) elFib.value = '0.65';
  const valFib = document.getElementById('valFoamFiber');
  if (valFib) valFib.innerText = '65%';
  const elExp = document.getElementById('rngCoreExpansion');
  if (elExp) elExp.value = '0.45';
  if (typeof window.onCoreExpansionInput === 'function') window.onCoreExpansionInput();
  if (typeof window.syncMaterialUnifiedUI === 'function') window.syncMaterialUnifiedUI();
  notifyPromptDirectorControlsChanged('core_fill_material', 'cmf_steel_foam');
  window.scheduleRebuild(false);
};

window.activateHyperSpatialMode = () => {
  const bioMode = document.getElementById('constructionMode');
  const bioSp = document.getElementById('rngSpatialFreedom');
  if (bioMode) bioMode.value = 'hyper_spatial';
  if (bioSp) bioSp.value = '0.85';
  const elBSp = document.getElementById('valSpatial');
  if (elBSp) elBSp.innerText = '85%';
  const pat = document.getElementById('bioPattern')?.value || 'auto_supreme';
  const optSelect = document.getElementById('optMethod');
  window.updateHomogenHint(pat, 'hyper_spatial', optSelect?.value);
  updateConceptMorphSummary();
  window.rememberChoice('construction_mode', 'spatial_freedom');
  window.scheduleRebuild(false);
};

window.updateHomogenHint = (pat, mode, optMethod) => {
  const fill = document.getElementById('rngVf');
  if (fill) [fill.min, fill.step] = optMethod === 'force_form' ? ['0.02', '0.01'] : ['0.14', '0.02'];   // only the form from forces holds together with so little material
  const hintEl = document.getElementById('leadHomogenHint');
  if (!hintEl) return;
  const isEn = window.currentLang === 'en';
  const { patMap, optMap, modeMap } = getMorphologyLabelMaps(isEn);
  const checkedPats = window.getSelectedBioPatternsMix ? window.getSelectedBioPatternsMix() : [];
  const checkedOpts = window.getSelectedOptMethodsMix ? window.getSelectedOptMethodsMix() : [];
  const checkedModes = window.getSelectedConstructionModesMix ? window.getSelectedConstructionModesMix() : [];
  let pText = patMap[pat] || pat || (isEn ? 'Trabecular Bone' : 'Kość gąbczasta');
  if (pat === 'hybrid_mix' && checkedPats.length > 0) {
    pText = `${pText} (${checkedPats.length})`;
  }
  let modeText = modeMap[mode] || mode || 'solid_shell';
  if (mode === 'hybrid_mix' && checkedModes.length > 0) {
    modeText = `${modeText} (${checkedModes.length})`;
  }
  let mText = optMap[optMethod] || optMethod || 'Auto';
  if (optMethod === 'hybrid_mix' && checkedOpts.length > 0) {
    mText = `${mText} (${checkedOpts.length})`;
  }
  const spVal = parseFloat(document.getElementById('rngSpatialFreedom')?.value || '0') || 0;
  const spTxt = (mode === 'hyper_spatial' || checkedModes.includes('hyper_spatial') || spVal > 0.05)
    ? (isEn ? ` | 3D Spatial: ${Math.round(Math.max(spVal, mode === 'hyper_spatial' ? 0.85 : (checkedModes.includes('hyper_spatial') ? 0.68 : 0)) * 100)}%` : ` | Ekspansja 3D: +${Math.round(Math.max(spVal, mode === 'hyper_spatial' ? 0.85 : (checkedModes.includes('hyper_spatial') ? 0.68 : 0)) * 100)}%`)
    : '';
  const rawFlH = document.getElementById('rngBionicFlair')?.value;
  const flValH = rawFlH !== undefined && rawFlH !== '' ? parseFloat(rawFlH) : 0.55;
  const flPctH = Math.round((Number.isFinite(flValH) ? flValH : 0.55) * 100);
  const flTxt = isEn ? ` | Flair: ${flPctH}%` : ` | Fantazja: ${flPctH}%`;
  hintEl.innerText = isEn
    ? `Homogenization: ${pText} • ${modeText} [FEM: ${mText}]${spTxt}${flTxt}`
    : `Homogenizacja: ${pText} • ${modeText} [MES: ${mText}]${spTxt}${flTxt}`;
  updateConceptMorphSummary();
};

window.getSelectedBioPatternsMix = () => {
  const seen = new Set();
  document.querySelectorAll('.chk-bio-mix:checked').forEach(el => {
    if (el.dataset && el.dataset.pattern) seen.add(el.dataset.pattern);
  });
  return Array.from(seen);
};

window.getSelectedConstructionModesMix = () => {
  const seen = new Set();
  document.querySelectorAll('.chk-mode-mix:checked').forEach(el => {
    if (el.dataset && el.dataset.mode) seen.add(el.dataset.mode);
  });
  return Array.from(seen);
};

window.getSelectedOptMethodsMix = () => {
  const seen = new Set();
  document.querySelectorAll('.chk-opt-mix:checked').forEach(el => {
    if (el.dataset && el.dataset.opt) seen.add(el.dataset.opt);
  });
  return Array.from(seen);
};

window.getSelectedCoreModesMix = () => {
  const seen = new Set();
  document.querySelectorAll('.chk-core-mix:checked').forEach(el => {
    if (el.dataset && el.dataset.core) seen.add(el.dataset.core);
  });
  return Array.from(seen);
};

window.toggleMultiSelectMenu = (group, ev) => {
  if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
  const targetWrap = document.querySelector(`.bio-multiselect[data-ms-group="${group}"]`);
  if (!targetWrap) return;
  const willOpen = !targetWrap.classList.contains('open');
  document.querySelectorAll('.bio-multiselect.open').forEach(el => {
    if (el !== targetWrap) el.classList.remove('open');
  });
  if (typeof window.closeAllHeaderMenus === 'function') window.closeAllHeaderMenus();
  document.querySelectorAll('.vp-popover-wrap.open').forEach(el => {
    el.classList.remove('open');
    el.querySelector('button')?.setAttribute('aria-expanded', 'false');
  });
  targetWrap.classList.toggle('open', willOpen);
};

window.setMultiSelectAuto = (group) => {
  if (group === 'opt') {
    document.querySelectorAll('.chk-opt-mix').forEach(el => { el.checked = false; });
    document.querySelectorAll('.opt-mix-count').forEach(el => { el.innerText = '(0)'; });
    const optSel = document.getElementById('optMethod');
    if (optSel) optSel.value = 'auto_supreme';
    window.onCharacterChanged('bionic');
  } else if (group === 'mode') {
    document.querySelectorAll('.chk-mode-mix').forEach(el => { el.checked = false; });
    document.querySelectorAll('.mode-mix-count').forEach(el => { el.innerText = '(0)'; });
    const modeSel = document.getElementById('constructionMode');
    if (modeSel) modeSel.value = 'auto_supreme';
    window.onCharacterChanged('bionic');
  } else if (group === 'bio') {
    document.querySelectorAll('.chk-bio-mix').forEach(el => { el.checked = false; });
    document.querySelectorAll('.bio-mix-count').forEach(el => { el.innerText = '(0)'; });
    const bioSel = document.getElementById('bioPattern');
    if (bioSel) bioSel.value = 'auto_supreme';
    window.onCharacterChanged('bionic');
  } else if (group === 'core') {
    document.querySelectorAll('.chk-core-mix').forEach(el => { el.checked = false; });
    document.querySelectorAll('.core-mix-count').forEach(el => { el.innerText = '(0)'; });
    if (typeof window.setInternalCoreMode === 'function') {
      window.setInternalCoreMode('auto', true, false);
    }
  }
  const own = { opt: ['optimizer_method'], mode: ['construction_mode'], bio: ['bio_pattern'], core: ['internal_core_mode'] }[group];
  if (own) window.rememberChoice(...own);
  window.refreshAllMultiSelectLabels();
  document.querySelectorAll('.bio-multiselect.open').forEach(el => el.classList.remove('open'));
};

window.setBioPatternSolid = () => {
  document.querySelectorAll('.chk-bio-mix').forEach(el => { el.checked = false; });
  document.querySelectorAll('.bio-mix-count').forEach(el => { el.innerText = '(0)'; });
  const bioSel = document.getElementById('bioPattern');
  if (bioSel) bioSel.value = 'solid';
  window.onCharacterChanged('bionic');
  window.rememberChoice('bio_pattern');
  window.refreshAllMultiSelectLabels();
  document.querySelector(`.bio-multiselect[data-ms-group="bio"]`)?.classList.remove('open');
};

window.refreshAllMultiSelectLabels = () => {
  const isEn = window.currentLang === 'en';
  const updateOne = (group, labelId, chkSelector, selectId, autoTextPl, autoTextEn) => {
    const lbl = document.getElementById(labelId);
    if (!lbl) return;
    const checked = Array.from(document.querySelectorAll(`${chkSelector}:checked`));
    if (checked.length >= 2) {
      lbl.textContent = isEn ? `☑️ Mix (${checked.length} selected)` : `☑️ Miks (${checked.length} zazn.)`;
      return;
    }
    if (checked.length === 1) {
      const spanTxt = checked[0].closest('label')?.querySelector('span')?.textContent?.trim();
      lbl.textContent = spanTxt || checked[0].value || '';
      return;
    }
    const sel = document.getElementById(selectId);
    if (sel && sel.selectedIndex >= 0) {
      const optTxt = sel.options[sel.selectedIndex]?.textContent?.trim();
      lbl.textContent = optTxt || (isEn ? autoTextEn : autoTextPl);
    } else {
      lbl.textContent = isEn ? autoTextEn : autoTextPl;
    }
  };
  updateOne('opt', 'msLabelOpt', '.chk-opt-mix', 'optMethod', '🌟 Auto-Fuzja MES', '🌟 Auto-Fusion FEM');
  updateOne('mode', 'msLabelMode', '.chk-mode-mix', 'constructionMode', '🌟 Auto-Fuzja Form', '🌟 Auto-Fusion Forms');
  updateOne('bio', 'msLabelBio', '.chk-bio-mix', 'bioPattern', '🌟 Auto-Fuzja Natury', '🌟 Auto-Fusion Nature');
  updateOne('core', 'msLabelCore', '.chk-core-mix', 'conceptualCoreSelect', '🌟 Auto (Wg wzorca)', '🌟 Auto (By pattern)');
};

window.syncBionicCorticalPrintNote = () => {
  const noteEl = document.getElementById('bionicCorticalPrintNote');
  if (!noteEl) return;
  const scope = (typeof manufacturingCtrl !== 'undefined' && manufacturingCtrl)
    ? manufacturingCtrl.getDesignScope()
    : 'conceptual';
  if (scope !== 'print_3d') {
    noteEl.style.display = 'none';
    noteEl.textContent = '';
    return;
  }
  const nozzle = parseFloat(document.getElementById('nozzleSelect')?.value) || 0.4;
  const ctrlPerims = (typeof manufacturingCtrl !== 'undefined' && manufacturingCtrl?.getWallPerimeters
    ? manufacturingCtrl.getWallPerimeters()
    : parseInt(document.querySelector('.btn-perim.btn-active')?.dataset?.perim || '3', 10));
  const perims = Math.max(1, parseInt(ctrlPerims ?? (document.querySelector('.btn-perim.btn-active')?.dataset?.perim || '3'), 10) || 3);
  const minPrintWall = (nozzle * perims).toFixed(2).replace(/\.00$/, '');
  const isEn = window.currentLang === 'en';
  noteEl.style.display = 'inline';
  noteEl.textContent = isEn
    ? `(3D Print min: ${perims}×Ø${nozzle}=${minPrintWall} mm)`
    : `(Druk 3D min: ${perims}×Ø${nozzle}=${minPrintWall} mm)`;
};

window.syncMixCheckboxesUI = (patternsMix = null, methodsMix = null, modesMix = null, coreMix = null) => {
  if (patternsMix !== null) {
    const patSet = new Set(Array.isArray(patternsMix) ? patternsMix : []);
    document.querySelectorAll('.chk-bio-mix').forEach(el => {
      el.checked = patSet.has(el.dataset.pattern);
    });
    document.querySelectorAll('.bio-mix-count').forEach(el => {
      el.innerText = `(${patSet.size})`;
    });
  }
  if (methodsMix !== null) {
    const optSet = new Set(Array.isArray(methodsMix) ? methodsMix : []);
    document.querySelectorAll('.chk-opt-mix').forEach(el => {
      el.checked = optSet.has(el.dataset.opt);
    });
    document.querySelectorAll('.opt-mix-count').forEach(el => {
      el.innerText = `(${optSet.size})`;
    });
  }
  if (modesMix !== null) {
    const modeSet = new Set(Array.isArray(modesMix) ? modesMix : []);
    document.querySelectorAll('.chk-mode-mix').forEach(el => {
      el.checked = modeSet.has(el.dataset.mode);
    });
    document.querySelectorAll('.mode-mix-count').forEach(el => {
      el.innerText = `(${modeSet.size})`;
    });
  }
  if (coreMix !== null) {
    const coreSet = new Set(Array.isArray(coreMix) ? coreMix : []);
    document.querySelectorAll('.chk-core-mix').forEach(el => {
      el.checked = coreSet.has(el.dataset.core);
    });
    document.querySelectorAll('.core-mix-count').forEach(el => {
      el.innerText = `(${coreSet.size})`;
    });
  }
  window.refreshAllMultiSelectLabels();
};

window._autoRecommendOptMethod = (pat, mode) => {
  if (window.getSelectedOptMethodsMix && window.getSelectedOptMethodsMix().length >= 2) {
    return 'hybrid_mix';
  }
  if (pat === 'auto_supreme' || pat === 'hybrid_mix' || mode === 'auto_supreme' || mode === 'hybrid_mix' || mode === 'hyper_spatial') {
    return 'auto_supreme';
  }
  if (mode === 'openwork_lattice' || mode === 'double_skin' || mode === 'geodesic_diagrid') {
    return 'stress_constrained';
  }
  if (mode === 'graded_cellular') {
    return 'bone_remodeling';
  }
  if (mode === 'ribbed_monocoque' || mode === 'tension_membrane' || mode === 'exoskeleton_ribs') {
    return 'sko_tree';
  }
  if (pat === 'trabecular_bone' || pat === 'bouligand_helicoid' || pat === 'spinodoid') {
    return 'bone_remodeling';
  }
  if (pat === 'arboreal_canopy' || pat === 'plant_venation' || pat === 'nautilus_spiral') {
    return 'sko_tree';
  }
  if (
    pat === 'voronoi_truss' ||
    pat === 'gyroid' ||
    pat === 'schwarz_p' ||
    pat === 'schwarz_d' ||
    pat === 'auxetic' ||
    pat === 'bamboo_nodes' ||
    pat === 'honeycomb_diatom' ||
    pat === 'euplectella_glass'
  ) {
    return 'stress_constrained';
  }
  if (pat === 'solid') return 'simp';
  return 'auto_supreme';
};

window.onMixCheckboxesChanged = (changedEl) => {
  if (changedEl && changedEl.dataset && changedEl.dataset.pattern) {
    document.querySelectorAll('.chk-bio-mix').forEach(el => {
      if (el.dataset.pattern === changedEl.dataset.pattern) {
        el.checked = changedEl.checked;
      }
    });
  }
  const mix = window.getSelectedBioPatternsMix();
  document.querySelectorAll('.bio-mix-count').forEach(el => {
    el.innerText = `(${mix.length})`;
  });
  const bioPat = document.getElementById('bioPattern');
  let targetPat = bioPat?.value || 'trabecular_bone';
  if (mix.length >= 2) {
    targetPat = 'hybrid_mix';
  } else if (mix.length === 1) {
    targetPat = mix[0];
  } else if (targetPat === 'hybrid_mix') {
    targetPat = 'trabecular_bone';
  }
  if (bioPat) bioPat.value = targetPat;
  const mode = document.getElementById('constructionMode')?.value || 'solid_shell';
  const optSelect = document.getElementById('optMethod');
  if (document.getElementById('chkAutoOptByChar')?.checked && optSelect) {
    optSelect.value = window._autoRecommendOptMethod(targetPat, mode);
  }
  window.updateHomogenHint(targetPat, mode, optSelect?.value);
  window.refreshAllMultiSelectLabels();
  notifyPromptDirectorControlsChanged('bio_pattern', targetPat);
  notifyPromptDirectorControlsChanged('bio_patterns_mix', mix);
  window.scheduleRebuild(false);
};

window.clearBioMixCheckboxes = (triggerRebuild = true) => {
  document.querySelectorAll('.chk-bio-mix').forEach(el => { el.checked = false; });
  document.querySelectorAll('.bio-mix-count').forEach(el => { el.innerText = '(0)'; });
  const bioPat = document.getElementById('bioPattern');
  if (triggerRebuild && bioPat?.value === 'hybrid_mix') {
    bioPat.value = 'trabecular_bone';
  }
  const pat = bioPat?.value || 'trabecular_bone';
  const mode = document.getElementById('constructionMode')?.value || 'solid_shell';
  window.updateHomogenHint(pat, mode, document.getElementById('optMethod')?.value);
  window.refreshAllMultiSelectLabels();
  if (triggerRebuild) {
    notifyPromptDirectorControlsChanged('bio_patterns_mix', []);
    window.scheduleRebuild(false);
  }
};

window.onModeMixCheckboxesChanged = (changedEl) => {
  if (changedEl && changedEl.dataset && changedEl.dataset.mode) {
    document.querySelectorAll('.chk-mode-mix').forEach(el => {
      if (el.dataset.mode === changedEl.dataset.mode) {
        el.checked = changedEl.checked;
      }
    });
  }
  const mix = window.getSelectedConstructionModesMix();
  document.querySelectorAll('.mode-mix-count').forEach(el => {
    el.innerText = `(${mix.length})`;
  });
  const bioMode = document.getElementById('constructionMode');
  let targetMode = bioMode?.value || 'solid_shell';
  if (mix.length >= 2) {
    targetMode = 'hybrid_mix';
  } else if (mix.length === 1) {
    targetMode = mix[0];
  } else if (targetMode === 'hybrid_mix') {
    targetMode = 'solid_shell';
  }
  if (bioMode) bioMode.value = targetMode;
  const pat = document.getElementById('bioPattern')?.value || 'trabecular_bone';
  const optSelect = document.getElementById('optMethod');
  if (document.getElementById('chkAutoOptByChar')?.checked && optSelect) {
    optSelect.value = window._autoRecommendOptMethod(pat, targetMode);
  }
  window.updateHomogenHint(pat, targetMode, optSelect?.value);
  window.refreshAllMultiSelectLabels();
  notifyPromptDirectorControlsChanged('construction_mode', targetMode);
  window.scheduleRebuild(false);
};

window.clearModeMixCheckboxes = (triggerRebuild = true) => {
  document.querySelectorAll('.chk-mode-mix').forEach(el => { el.checked = false; });
  document.querySelectorAll('.mode-mix-count').forEach(el => { el.innerText = '(0)'; });
  const bioMode = document.getElementById('constructionMode');
  if (triggerRebuild && bioMode?.value === 'hybrid_mix') {
    bioMode.value = 'solid_shell';
  }
  const pat = document.getElementById('bioPattern')?.value || 'trabecular_bone';
  const mode = bioMode?.value || 'solid_shell';
  window.updateHomogenHint(pat, mode, document.getElementById('optMethod')?.value);
  window.refreshAllMultiSelectLabels();
  if (triggerRebuild) window.scheduleRebuild(false);
};

window.onOptMixCheckboxesChanged = (changedEl) => {
  if (changedEl && changedEl.dataset && changedEl.dataset.opt) {
    document.querySelectorAll('.chk-opt-mix').forEach(el => {
      if (el.dataset.opt === changedEl.dataset.opt) {
        el.checked = changedEl.checked;
      }
    });
  }
  const mix = window.getSelectedOptMethodsMix();
  document.querySelectorAll('.opt-mix-count').forEach(el => {
    el.innerText = `(${mix.length})`;
  });
  const optSelect = document.getElementById('optMethod');
  if (optSelect) {
    if (mix.length >= 2) {
      optSelect.value = 'hybrid_mix';
    } else if (mix.length === 1) {
      optSelect.value = mix[0];
    } else if (optSelect.value === 'hybrid_mix') {
      optSelect.value = 'auto_supreme';
    }
  }
  const pat = document.getElementById('bioPattern')?.value || 'trabecular_bone';
  const mode = document.getElementById('constructionMode')?.value || 'solid_shell';
  window.updateHomogenHint(pat, mode, optSelect?.value);
  window.refreshAllMultiSelectLabels();
  window.scheduleRebuild(false);
};

window.clearOptMixCheckboxes = (triggerRebuild = true) => {
  document.querySelectorAll('.chk-opt-mix').forEach(el => { el.checked = false; });
  document.querySelectorAll('.opt-mix-count').forEach(el => { el.innerText = '(0)'; });
  const optSelect = document.getElementById('optMethod');
  if (triggerRebuild && optSelect?.value === 'hybrid_mix') {
    optSelect.value = 'auto_supreme';
  }
  const pat = document.getElementById('bioPattern')?.value || 'trabecular_bone';
  const mode = document.getElementById('constructionMode')?.value || 'solid_shell';
  window.updateHomogenHint(pat, mode, optSelect?.value);
  window.refreshAllMultiSelectLabels();
  if (triggerRebuild) window.scheduleRebuild(false);
};

window.onCoreMixCheckboxesChanged = (changedEl) => {
  if (changedEl && changedEl.dataset && changedEl.dataset.core) {
    document.querySelectorAll('.chk-core-mix').forEach(el => {
      if (el.dataset.core === changedEl.dataset.core) {
        el.checked = changedEl.checked;
      }
    });
  }
  const mix = window.getSelectedCoreModesMix();
  document.querySelectorAll('.core-mix-count').forEach(el => {
    el.innerText = `(${mix.length})`;
  });
  const cur = manufacturingCtrl.getInternalCoreMode ? manufacturingCtrl.getInternalCoreMode() : 'auto';
  let targetCore = cur;
  if (mix.length >= 2) {
    targetCore = 'hybrid_mix';
  } else if (mix.length === 1) {
    targetCore = mix[0];
  } else if (targetCore === 'hybrid_mix') {
    targetCore = 'auto';
  }
  manufacturingCtrl.setInternalCoreMode(targetCore, false, true);
  window.refreshAllMultiSelectLabels();
  window.refreshConceptMorphSummary();
  notifyPromptDirectorControlsChanged('internal_core_mode', targetCore);
  window.scheduleRebuild(false);
};

window.clearCoreMixCheckboxes = (triggerRebuild = true) => {
  document.querySelectorAll('.chk-core-mix').forEach(el => { el.checked = false; });
  document.querySelectorAll('.core-mix-count').forEach(el => { el.innerText = '(0)'; });
  const cur = manufacturingCtrl.getInternalCoreMode ? manufacturingCtrl.getInternalCoreMode() : 'auto';
  if (triggerRebuild && cur === 'hybrid_mix') {
    manufacturingCtrl.setInternalCoreMode('auto', false, true);
  }
  window.refreshAllMultiSelectLabels();
  window.refreshConceptMorphSummary();
  if (triggerRebuild) window.scheduleRebuild(false);
};

window.activateAutoSupremeStrategy = () => {
  const bioPat = document.getElementById('bioPattern');
  const bioMode = document.getElementById('constructionMode');
  const optSelect = document.getElementById('optMethod');
  if (bioPat) bioPat.value = 'auto_supreme';
  if (bioMode) bioMode.value = 'auto_supreme';
  if (optSelect) optSelect.value = 'auto_supreme';
  window.syncMixCheckboxesUI([], [], []);
  window.updateHomogenHint('auto_supreme', 'auto_supreme', 'auto_supreme');
  window.rememberChoice('bio_pattern', 'construction_mode', 'optimizer_method');
  window.scheduleRebuild(false);
};

window.onCharacterChanged = (source = 'bionic') => {
  window.syncCharacterControls(source);
  const bioPat = document.getElementById('bioPattern');
  const bioMode = document.getElementById('constructionMode');
  const pat = bioPat?.value || 'trabecular_bone';
  const mode = bioMode?.value || 'solid_shell';
  const chkAuto = document.getElementById('chkAutoOptByChar')?.checked;
  const optSelect = document.getElementById('optMethod');

  if (pat !== 'hybrid_mix' && pat !== 'auto_supreme') {
    window.syncMixCheckboxesUI([], window.getSelectedOptMethodsMix(), null);
  }
  if (mode !== 'hybrid_mix' && mode !== 'auto_supreme') {
    window.syncMixCheckboxesUI(window.getSelectedBioPatternsMix(), window.getSelectedOptMethodsMix(), []);
  }

  if (chkAuto && optSelect) {
    optSelect.value = window._autoRecommendOptMethod(pat, mode);
  }
  window.updateHomogenHint(pat, mode, optSelect?.value);
  window.refreshAllMultiSelectLabels();
  const was = currentState?.spec?.bionic || {};                                  // only the one that changed is a choice, not the one standing beside it
  notifyPromptDirectorControlsChanged(pat !== was.bio_pattern ? 'bio_pattern' : null, pat);
  notifyPromptDirectorControlsChanged(mode !== was.construction_mode ? 'construction_mode' : null, mode);
  if (wowFx) wowFx.renderNatureAtlas(pat);
  window.scheduleRebuild(false);
};

window.onDimensionsInputChange = () => {
  userEditedDims = true;
  const dx = Math.max(20, parseFloat(document.getElementById('inpDimX')?.value) || 160);
  const dy = Math.max(20, parseFloat(document.getElementById('inpDimY')?.value) || 120);
  const dz = Math.max(20, parseFloat(document.getElementById('inpDimZ')?.value) || 80);
  if (currentState && currentState.spec) {
    const loads = currentState.spec.loads || {};
    const bboxEl = document.getElementById('bboxInfo');
    if (bboxEl) {
      bboxEl.innerText = `Wymiary modelu: ${dx} × ${dy} × ${dz} mm | Skala: 1:${loads.model_scale || 1} | Krzywe organiczne: ${(currentState.spec.strokes || []).length}`;
    }
  }
  notifyPromptDirectorControlsChanged('bounding_box_mm', [dx, dy, dz]);
};

window.getPriorities = () => [...document.querySelectorAll('#priorityRow input:checked')].map((el) => el.value);

function showPriorities(saved) {
  const on = new Set(saved || []);
  document.querySelectorAll('#priorityRow input').forEach((el) => { el.checked = on.has(el.value); });
  const box = document.getElementById('priorityDetails');
  if (box && on.size) box.open = true;
}

// Settings the user chose: the same pins that the panel shows as 📌. A control nobody touched is only a default and never goes to an AI.
const CHOICE_CONTROLS = {
  bioPattern: ['bio_pattern'], constructionMode: ['construction_mode'], rngSpatialFreedom: ['spatial_freedom'], rngBionicFlair: ['bionic_flair'], optMethod: ['optimizer_method'],
  rngSafetyFactor: ['target_safety_factor'], primaryLoadDirSelect: ['primary_load_mode', 'primary_load_dir'], loadDirX: ['primary_load_mode', 'primary_load_dir'], loadDirY: ['primary_load_mode', 'primary_load_dir'],
  loadDirZ: ['primary_load_mode', 'primary_load_dir'], nozzleSelect: ['nozzle_mm'], conceptualCoreSelect: ['internal_core_mode'], rngFoamFiber: ['foam_fiber_reinforcement'],
};
const CHOICE_BOXES = { 'chk-bio-mix': ['bio_pattern', 'bio_patterns_mix'], 'chk-mode-mix': ['construction_mode', 'construction_modes_mix'], 'chk-opt-mix': ['optimizer_method', 'optimizer_methods_mix'], 'chk-core-mix': ['internal_core_mode', 'internal_core_modes_mix'] };

window.rememberChoice = (...keys) => {
  if (typeof promptDirector === 'undefined' || !promptDirector?.pinManualOverride) return;
  const now = readAllControls();
  for (const key of keys) promptDirector.pinManualOverride(key, now[key], { skipDecisionRender: true });
};

for (const kind of ['input', 'change']) {
  document.addEventListener(kind, (ev) => {
    const box = Object.keys(CHOICE_BOXES).find((c) => ev.target?.classList?.contains(c));
    const keys = CHOICE_CONTROLS[ev.target?.id] || CHOICE_BOXES[box];
    if (keys) window.rememberChoice(...keys);                                  // bubbling: the handlers of the control itself have already run
  });
}

// What a saved project remembers as chosen, with the values it was built with.
function showChoices(spec) {
  if (typeof promptDirector === 'undefined' || !promptDirector?.setManualOverrides) return;
  const from = { ...(spec.bionic || {}), ...(spec.loads || {}), material: spec.material, bounding_box_mm: spec.bounding_box_mm, target_safety_factor: spec.optimizer?.target_safety_factor, optimizer_method: spec.optimizer?.method, optimizer_methods_mix: spec.optimizer?.methods_mix };
  promptDirector.setManualOverrides(Object.fromEntries((spec.design_choices || []).filter((k) => from[k] !== undefined && from[k] !== null).map((k) => [k, from[k]])));
}

// Weight, snow and wind that the user moved in the Physics tab since the last build: they go before the same forces on the list.
function physicsByHand() {
  const moved = (id) => { const el = document.getElementById(id); return el?.dataset.touched ? Number(el.value) : 0; };
  const kg = moved('rngForce') ? moved('rngForce') / 9.81 : moved('rngLiveMassKg');
  return Object.fromEntries(Object.entries({ live_load_mass_kg: Math.min(5000, Math.round(kg * 10) / 10), snow_kpa: moved('rngSnow'), wind_kpa: moved('rngWind') }).filter(([, v]) => v > 0));
}

const CHARACTER_KEYS = ['bio_pattern', 'bio_patterns_mix', 'construction_mode', 'construction_modes_mix'];

// "My settings": everything the tabs show belongs to the user; the AI draws only the shape. The server puts these values back after its answer.
const OWN = {
  bionic: ['bio_pattern', 'bio_patterns_mix', 'strategy_weights', 'construction_mode', 'construction_modes_mix', 'spatial_freedom', 'bionic_flair', 'volume_fraction', 'cortical_shell_mm', 'trabecular_porosity', 'trabecular_scale_mm',
    'internal_core_mode', 'internal_core_modes_mix', 'internal_core_expansion', 'core_expansion_mode', 'avian_core_reinforcement', 'epiphysis_diaphysis_gradient', 'anisotropic_bending_expansion', 'core_fill_material', 'foam_fiber_reinforcement',
    'mattheck_bio_fillet', 'multiscale_hierarchy', 'stress_streamline_ribs', 'organic_warp_strength', 'bionic_fenestration', 'tensegrity_dual_material', 'mesh_quality', 'hardware_profile', 'exact_cad_booleans', 'flat_base_cut', 'wolff_field_align',
    'murray_vascular_channels', 'vascular_root_mm', 'nozzle_mm', 'printer_profile', 'printer_bed_mm', 'design_scope', 'print_structure_mode', 'formwork'],
  optimizer: ['method', 'methods_mix', 'target_safety_factor', 'perturbation_strength', 'spatial_dropout_rate', 'random_seed', 'genetic_enabled', 'ga_population_size', 'ga_generations', 'ga_mutation_rate'],
  loads: ['gravity_g', 'dynamic_factor', 'include_self_weight', 'self_weight_factor', 'gravity_scales_live_load', 'wind_dir_deg', 'snow_kpa', 'wind_kpa', 'primary_load_mode', 'primary_load_dir'],
};
window.getOwnSettings = () => {
  if (!currentState?.spec) return {};
  const spec = buildSpecFromControls(true), all = readAllControls(), pick = (o, keys) => Object.fromEntries(keys.filter((k) => o?.[k] !== undefined && o[k] !== null).map((k) => [k, o[k]]));
  const weight = physicsByHand().live_load_mass_kg;                            // a weight of the former thing is not a wish for the next one; a weight just set is
  return { material: all.material, bounding_box_mm: all.bounding_box_mm, engine: spec.engine, bionic: pick(spec.bionic, OWN.bionic), optimizer: pick(spec.optimizer, OWN.optimizer), loads: { ...pick(spec.loads, OWN.loads), ...(weight ? { live_load_mass_kg: weight } : {}) } };
};

function getDesignPreferencesFromControls(refine = false) {
  const all = readAllControls();
  if (promptDirector?.isAutoMode?.() === false) {
    const list = refine ? null : promptDirector.getForces?.();
    return { ...all, priorities: window.getPriorities(), apply_material: true, apply_dimensions: true, preserve_character: true, own_settings: window.getOwnSettings(), ...(list ? { forces: list } : {}) };
  }
  const pins = promptDirector?.getManualOverrides?.() || {};
  const chosen = new Set(Object.keys(pins));
  const useMaterial = userEditedMaterial || (chosen.has('material') && !refine);
  const useSize = userEditedDims || (chosen.has('bounding_box_mm') && !refine);          // a correction may change the size it was built with
  const out = { priorities: window.getPriorities(), apply_material: useMaterial, apply_dimensions: useSize };
  if (refine || CHARACTER_KEYS.some((k) => chosen.has(k))) out.preserve_character = true;          // a new design has no character to keep until somebody chooses one
  for (const key of chosen) out[key] = key in all ? all[key] : pins[key];
  const forces = refine ? null : promptDirector?.getForces?.();
  if (forces) out.forces = forces;
  if (useMaterial) out.material = all.material; else delete out.material;
  if (useSize) out.bounding_box_mm = all.bounding_box_mm; else delete out.bounding_box_mm;
  return out;
}

function readAllControls() {
  const bio_pattern = document.getElementById('bioPattern')?.value || 'trabecular_bone';
  const construction_mode = document.getElementById('constructionMode')?.value || 'solid_shell';
  const spatial_freedom = parseFloat(document.getElementById('rngSpatialFreedom')?.value || '0') || 0.0;
  const rawFl = document.getElementById('rngBionicFlair')?.value;
  const bionic_flair = (rawFl !== undefined && rawFl !== '' && Number.isFinite(parseFloat(rawFl))) ? parseFloat(rawFl) : 0.55;
  const optimizer_method = document.getElementById('optMethod')?.value || 'bone_remodeling';
  const target_safety_factor = parseFloat(document.getElementById('rngSafetyFactor')?.value) || 2.0;

  const pldSel = document.getElementById('primaryLoadDirSelect');
  const pldVal = pldSel ? pldSel.value : 'auto';
  const primary_load_mode = (pldVal === 'auto') ? 'auto' : 'custom';
  let primary_load_dir = [0, 0, -1];
  if (pldVal !== 'auto' && pldVal !== 'custom') {
    const parts = pldVal.split(',').map(Number);
    if (parts.length === 3 && !parts.some(isNaN)) primary_load_dir = parts;
  } else if (pldVal === 'custom') {
    const lx = parseFloat(document.getElementById('loadDirX')?.value) || 0;
    const ly = parseFloat(document.getElementById('loadDirY')?.value) || 0;
    const lz = parseFloat(document.getElementById('loadDirZ')?.value) || 0;
    const len = Math.hypot(lx, ly, lz);
    if (len > 1e-4) {
      primary_load_dir = [
        Math.round((lx / len) * 1000) / 1000,
        Math.round((ly / len) * 1000) / 1000,
        Math.round((lz / len) * 1000) / 1000,
      ];
    }
  }

  const material = document.getElementById('materialSelect')?.value || 'pla';
  const dimX = Math.max(20, parseFloat(document.getElementById('inpDimX')?.value) || 160);
  const dimY = Math.max(20, parseFloat(document.getElementById('inpDimY')?.value) || 120);
  const dimZ = Math.max(20, parseFloat(document.getElementById('inpDimZ')?.value) || 80);

  return {
    bio_pattern,
    bio_patterns_mix: window.getSelectedBioPatternsMix ? window.getSelectedBioPatternsMix() : [],
    construction_mode,
    construction_modes_mix: window.getSelectedConstructionModesMix ? window.getSelectedConstructionModesMix() : [],
    spatial_freedom,
    bionic_flair,
    optimizer_method,
    optimizer_methods_mix: window.getSelectedOptMethodsMix ? window.getSelectedOptMethodsMix() : [],
    target_safety_factor,
    primary_load_mode,
    primary_load_dir,
    material,
    core_fill_material: document.getElementById('coreFillMaterialSelect')?.value || 'same',
    foam_fiber_reinforcement: parseFloat(document.getElementById('rngFoamFiber')?.value || '0') || 0,
    bounding_box_mm: [dimX, dimY, dimZ],
    design_scope: manufacturingCtrl.getDesignScope(),
    print_structure_mode: manufacturingCtrl.getPrintMode(),
    internal_core_mode: manufacturingCtrl.getInternalCoreMode(),
    internal_core_modes_mix: window.getSelectedCoreModesMix ? window.getSelectedCoreModesMix() : [],
    nozzle_mm: parseFloat(document.getElementById('nozzleSelect')?.value) || 0.4,
  };
}

window.onFormworkChanged = (triggerRebuild = false) => {
  const enabled = !!document.getElementById('chkFormworkEnabled')?.checked;
  const body = document.getElementById('formworkControlsBody');
  if (body) body.style.display = enabled ? 'flex' : 'none';
  const mode = document.getElementById('fwMode')?.value || 'stay_in_place';
  const moldGrp = document.getElementById('fwMoldGroup');
  if (moldGrp) moldGrp.style.display = (enabled && (mode === 'removable_mold' || mode === 'open_top' || mode === 'modular_mold')) ? 'flex' : 'none';
  const modGrp = document.getElementById('fwModularGroup');
  if (modGrp) modGrp.style.display = (enabled && mode === 'modular_mold') ? 'flex' : 'none';

  const hintEl = document.getElementById('fwMaterialHint');
  if (hintEl && currentState) {
    const fillId = document.getElementById('fwFillMaterial')?.value || 'epoxy_resin';
    const reinfId = document.getElementById('fwReinforcement')?.value || 'none';
    const fill = (currentState.fill_materials || {})[fillId];
    const reinf = (currentState.reinforcements || {})[reinfId];
    const parts = [];
    if (fill) {
      parts.push(`<b>${escapeHtml(fill.name)}</b>: E=${fill.E_mpa} MPa, ρ=${fill.density_kg_m3} kg/m³, egzotermia ~${fill.exotherm_c}°C` +
        (fill.expansion_pressure_kpa > 0 ? `, rozprężanie ${fill.expansion_pressure_kpa} kPa` : ''));
    }
    if (reinf && reinf.kind !== 'none') {
      parts.push(`Zbrojenie: ${escapeHtml(reinf.name)} (E=${Math.round(reinf.E_fiber_mpa / 1000)} GPa)`);
    }
    hintEl.innerHTML = parts.join('<br/>') || 'Wybierz materiał zalewowy oraz zbrojenie.';
  }
  if (typeof window.syncMaterialUnifiedUI === 'function') {
    window.syncMaterialUnifiedUI();
  }
  if (triggerRebuild && typeof window.scheduleRebuild === 'function') {
    window.scheduleRebuild(false);
  }
};

function buildSpecFromControls(skipDimensionRescale = false) {
  const fromFile = Boolean(currentState?.spec?.external_body);
  if (fromFile) skipDimensionRescale = true;      // the size comes from the file
  const spec = structuredClone(currentState.spec);
  spec.design_choices = Object.keys(promptDirector?.getManualOverrides?.() || {});
  const selectedMat = document.getElementById('materialSelect').value;
  if (selectedMat && selectedMat !== spec.material) {
    spec.material = selectedMat;
    spec.print_material = selectedMat;
  } else if (!spec.material && selectedMat) {
    spec.material = selectedMat;
  }

  // Synchronize dimensions input & rescale geometry if changed by > 0.5 mm
  const nx = Math.max(20, parseFloat(document.getElementById('inpDimX')?.value) || 160);
  const ny = Math.max(20, parseFloat(document.getElementById('inpDimY')?.value) || 120);
  const nz = Math.max(20, parseFloat(document.getElementById('inpDimZ')?.value) || 80);
  const curBB = spec.bounding_box_mm || [160, 120, 80];
  const preserveBolts = document.getElementById('chkKeepBolts')?.checked ?? true;

  const diffX = Math.abs(nx - curBB[0]);
  const diffY = Math.abs(ny - curBB[1]);
  const diffZ = Math.abs(nz - curBB[2]);

  if (!skipDimensionRescale && (diffX > 0.5 || diffY > 0.5 || diffZ > 0.5)) {
    const sx = Math.max(0.05, nx / Math.max(curBB[0], 1.0));
    const sy = Math.max(0.05, ny / Math.max(curBB[1], 1.0));
    const sz = Math.max(0.05, nz / Math.max(curBB[2], 1.0));
    const s_iso = Math.cbrt(sx * sy * sz);

    spec.bounding_box_mm = [Math.round(nx * 10) / 10, Math.round(ny * 10) / 10, Math.round(nz * 10) / 10];

    if (Array.isArray(spec.zones)) {
      spec.zones = spec.zones.map(z => {
        const r_scale = z.axis === 'x' ? sy : (z.axis === 'y' ? sx : 0.5 * (sx + sy));
        const h_scale = z.axis === 'x' ? sx : (z.axis === 'y' ? sy : sz);
        const isBoxLike = z.shape === 'box' || z.shape === 'dome' || z.shape === 'ellipsoid';
        const keepBolt = preserveBolts && z.shape === 'cylinder' && (z.role === 'anchor' || z.role === 'ground_contact' || z.role === 'load') && (z.hole_radius || 0) > 0.2;
        const newHr = keepBolt ? (z.hole_radius || 0) : ((z.hole_radius || 0) * (isBoxLike ? sy : r_scale));

        return {
          ...z,
          center: [
            Math.round(z.center[0] * sx * 100) / 100,
            Math.round(z.center[1] * sy * 100) / 100,
            Math.round(z.center[2] * sz * 100) / 100,
          ],
          radius: Math.round((z.radius || 0) * (isBoxLike ? sx : r_scale) * 100) / 100,
          hole_radius: Math.round(newHr * 100) / 100,
          height: Math.round((z.height || 0) * h_scale * 100) / 100,
          rounded_mm: (z.rounded_mm && z.rounded_mm > 0) ? Math.round(Math.min(2000.0, z.rounded_mm * s_iso) * 100) / 100 : 0.0,
          ...(Array.isArray(z.polygon_xy) ? {
            polygon_xy: z.polygon_xy.map(p => [
              Math.round(p[0] * (z.axis === 'x' ? sy : sx) * 1000) / 1000,
              Math.round(p[1] * (z.axis === 'x' || z.axis === 'y' ? sz : sy) * 1000) / 1000,
            ]),
          } : {}),
        };
      });
    }

    if (Array.isArray(spec.strokes)) {
      spec.strokes = spec.strokes.map(st => {
        let pts;
        if (st.kind === 'ring' && (st.points || []).length >= 2) {
          pts = [
            [
              Math.round(st.points[0][0] * sx * 100) / 100,
              Math.round(st.points[0][1] * sy * 100) / 100,
              Math.round(st.points[0][2] * sz * 100) / 100,
            ],
            st.points[1],
          ];
        } else {
          pts = (st.points || []).map(p => [
            Math.round(p[0] * sx * 100) / 100,
            Math.round(p[1] * sy * 100) / 100,
            Math.round(p[2] * sz * 100) / 100,
          ]);
        }
        return {
          ...st,
          points: pts,
          radius_start: Math.round(Math.min(5000.0, Math.max(0.6, (st.radius_start || 2.0) * s_iso)) * 100) / 100,
          radius_end: Math.round(Math.min(5000.0, Math.max(0.4, (st.radius_end || 2.0) * s_iso)) * 100) / 100,
          ...scaledSection(st, sx, sy, sz),
        };
      });
    }
  }

  spec.loads = spec.loads || {};
  spec.loads.gravity_g = parseFloat(document.getElementById('rngGrav').value);
  spec.loads.dynamic_factor = parseFloat(document.getElementById('rngDyn').value);
  spec.loads.include_self_weight = document.getElementById('chkSelfWeight')?.checked !== false;
  spec.loads.self_weight_factor = parseFloat(document.getElementById('rngSelfWeightFactor')?.value) || 1.0;
  spec.loads.gravity_scales_live_load = document.getElementById('chkGravLiveLoad')?.checked !== false;
  spec.loads.snow_kpa = parseFloat(document.getElementById('rngSnow').value);
  spec.loads.wind_kpa = parseFloat(document.getElementById('rngWind').value);
  spec.loads.wind_dir_deg = parseFloat(document.getElementById('rngWindDir').value);

  const pldSel = document.getElementById('primaryLoadDirSelect');
  const pldVal = pldSel ? pldSel.value : 'auto';
  spec.loads.primary_load_mode = (pldVal === 'auto') ? 'auto' : 'custom';

  let parsedDir = [0, 0, -1];
  if (pldVal !== 'auto' && pldVal !== 'custom') {
    const parts = pldVal.split(',').map(Number);
    if (parts.length === 3 && !parts.some(isNaN)) {
      parsedDir = parts;
    }
  } else {
    const lx = parseFloat(document.getElementById('loadDirX')?.value) || 0;
    const ly = parseFloat(document.getElementById('loadDirY')?.value) || 0;
    const lz = parseFloat(document.getElementById('loadDirZ')?.value) || 0;
    const len = Math.hypot(lx, ly, lz);
    if (len > 1e-4) {
      parsedDir = [
        Math.round((lx / len) * 1000) / 1000,
        Math.round((ly / len) * 1000) / 1000,
        Math.round((lz / len) * 1000) / 1000,
      ];
    } else {
      parsedDir = [0, 0, -1];
    }
  }
  spec.loads.primary_load_dir = parsedDir;

  const fMag = parseFloat(document.getElementById('rngForce').value) || 0;
  const liveKg = parseFloat(document.getElementById('rngLiveMassKg')?.value);
  const loadZonesList = (spec.zones || []).filter(z => z.role === 'load');
  const loadZonesCount = loadZonesList.length;
  window._savedLoadVectors = window._savedLoadVectors || {};
  let prevMaxForce = 0;
  for (const z of loadZonesList) {
    if (z.force_vector) {
      const fn = Math.hypot(z.force_vector[0], z.force_vector[1], z.force_vector[2]);
      if (fn > prevMaxForce) prevMaxForce = fn;
    }
  }
  if (prevMaxForce > 1e-3) {
    for (const z of loadZonesList) {
      if (z.force_vector) window._savedLoadVectors[`${spec.project_name}:${z.name}`] = [...z.force_vector];
    }
  } else if (fMag > 1e-3) {
    let savedMax = 0;
    for (const z of loadZonesList) {
      const sv = window._savedLoadVectors[`${spec.project_name}:${z.name}`];
      if (sv) {
        const fn = Math.hypot(sv[0], sv[1], sv[2]);
        if (fn > savedMax) savedMax = fn;
      }
    }
    if (savedMax > 1e-3) {
      prevMaxForce = savedMax;
      for (const z of loadZonesList) {
        const sv = window._savedLoadVectors[`${spec.project_name}:${z.name}`];
        if (sv) z.force_vector = [...sv];
      }
    }
  }
  const forceLeftAlone = prevMaxForce > 1e-3 && !sliderMoved('rngForce', prevMaxForce) && spec.loads.primary_load_mode === (currentState.spec.loads?.primary_load_mode || 'auto')
    && (spec.loads.primary_load_mode !== 'custom' || JSON.stringify(spec.loads.primary_load_dir) === JSON.stringify(currentState.spec.loads?.primary_load_dir));
  const forceScale = prevMaxForce > 1e-3 ? (fMag / prevMaxForce) : 1.0;

  for (const z of forceLeftAlone ? [] : loadZonesList) {                 // the numbers of the project stay when nobody touched them
    const curVec = z.force_vector || [0, 0, -1];
    const curMag = Math.hypot(curVec[0], curVec[1], curVec[2]);
    const targetMag = prevMaxForce > 1e-3 ? (curMag * forceScale) : fMag;
    if (spec.loads.primary_load_mode === 'custom' && spec.loads.primary_load_dir) {
      const dirSrc = spec.loads.primary_load_dir;
      const dNorm = Math.hypot(dirSrc[0], dirSrc[1], dirSrc[2]) || 1.0;
      z.force_vector = [
        Math.round((dirSrc[0] / dNorm) * targetMag * 10) / 10,
        Math.round((dirSrc[1] / dNorm) * targetMag * 10) / 10,
        Math.round((dirSrc[2] / dNorm) * targetMag * 10) / 10,
      ];
    } else if (curMag > 1e-3) {
      z.force_vector = [
        Math.round((curVec[0] / curMag) * targetMag * 10) / 10,
        Math.round((curVec[1] / curMag) * targetMag * 10) / 10,
        Math.round((curVec[2] / curMag) * targetMag * 10) / 10,
      ];
    } else {
      z.force_vector = [0.0, 0.0, -Math.round(targetMag * 10) / 10];
    }
  }

  if (loadZonesCount > 0) {
    spec.loads.live_load_mass_kg = fMag <= 1e-3 ? 0.0 : null;
  } else {
    spec.loads.live_load_mass_kg = isNaN(liveKg) || (!liveKg && currentState.spec.loads?.live_load_mass_kg == null && !document.getElementById('rngLiveMassKg')?.dataset.touched) ? null : Math.round(liveKg * 10) / 10;
  }

  if (fMag > 0 && loadZonesCount === 0) {
    spec.zones = spec.zones || [];
    const [bx, by, bz] = spec.bounding_box_mm || [160, 120, 80];
    const dirSrc = parsedDir || [0, 0, -1];
    const dNorm = Math.hypot(dirSrc[0], dirSrc[1], dirSrc[2]) || 1.0;
    spec.zones.push({
      name: 'obciazenie_robocze',
      role: 'load',
      shape: 'cylinder',
      center: [0.0, 0.0, Math.round(bz * 0.22 * 10) / 10],
      radius: Math.max(6.0, Math.round(Math.min(bx, by) * 0.12 * 10) / 10),
      hole_radius: 0.0,
      height: Math.max(4.0, Math.round(bz * 0.06 * 10) / 10),
      axis: 'z',
      rounded_mm: 2.0,
      force_vector: [
        Math.round((dirSrc[0] / dNorm) * fMag * 10) / 10,
        Math.round((dirSrc[1] / dNorm) * fMag * 10) / 10,
        Math.round((dirSrc[2] / dNorm) * fMag * 10) / 10,
      ],
    });
  }

  spec.engine = (document.getElementById('engineSelect')?.value === 'v2') ? 'v2' : 'classic';
  spec.optimizer = spec.optimizer || {};
  spec.optimizer.method = document.getElementById('optMethod').value;
  spec.optimizer.methods_mix = window.getSelectedOptMethodsMix ? window.getSelectedOptMethodsMix() : [];
  spec.optimizer.target_safety_factor = parseFloat(document.getElementById('rngSafetyFactor')?.value) || 2.0;
  // Final-body check (option B): 'auto' = voxel FEM on the finished mesh after every rebuild.
  spec.optimizer.final_check = document.getElementById('chkFinalCheckAuto')?.checked ? 'auto' : 'off';
  const fcSolverEl = document.getElementById('finalCheckSolverSelect');
  if (fcSolverEl && fcSolverEl.value) spec.optimizer.final_check_solver = fcSolverEl.value;
  const rawPert = parseFloat(document.getElementById('rngPerturbStrength')?.value);
  spec.optimizer.perturbation_strength = Number.isFinite(rawPert) ? rawPert : 0.15;
  const rawDrop = parseFloat(document.getElementById('rngSpatialDropout')?.value);
  spec.optimizer.spatial_dropout_rate = Number.isFinite(rawDrop) ? rawDrop : 0.10;
  const rawSeed = parseInt(document.getElementById('inpRandomSeed')?.value ?? '42', 10);
  spec.optimizer.random_seed = Number.isFinite(rawSeed) && rawSeed >= 0 ? rawSeed : 42;
  spec.optimizer.genetic_enabled = Boolean(document.getElementById('chkGeneticEnabled')?.checked);
  const rawPop = parseInt(document.getElementById('inpGaPop')?.value ?? '6', 10);
  spec.optimizer.ga_population_size = Number.isFinite(rawPop) ? Math.max(4, Math.min(16, rawPop)) : 6;
  const rawGen = parseInt(document.getElementById('inpGaGen')?.value ?? '3', 10);
  spec.optimizer.ga_generations = Number.isFinite(rawGen) ? Math.max(1, Math.min(10, rawGen)) : 3;
  const rawMut = parseFloat(document.getElementById('rngGaMut')?.value);
  spec.optimizer.ga_mutation_rate = Number.isFinite(rawMut) ? Math.max(0.05, Math.min(0.8, rawMut)) : 0.25;

  spec.bionic = spec.bionic || {};
  spec.bionic.construction_mode = document.getElementById('constructionMode')?.value || 'solid_shell';
  spec.bionic.construction_modes_mix = window.getSelectedConstructionModesMix ? window.getSelectedConstructionModesMix() : [];
  spec.bionic.spatial_freedom = parseFloat(document.getElementById('rngSpatialFreedom')?.value || '0') || 0.0;
  const rawCoreExp = parseFloat(document.getElementById('rngCoreExpansion')?.value || '0');
  spec.bionic.internal_core_expansion = Number.isFinite(rawCoreExp) ? Math.max(0.0, Math.min(1.0, rawCoreExp)) : 0.0;
  spec.bionic.core_expansion_mode = document.getElementById('coreExpansionMode')?.value || 'stress_adaptive';
  const rawAvReinf = parseFloat(document.getElementById('rngAvianReinforcement')?.value || '0');
  spec.bionic.avian_core_reinforcement = Number.isFinite(rawAvReinf) ? Math.max(0.0, Math.min(1.0, rawAvReinf)) : 0.0;
  spec.bionic.epiphysis_diaphysis_gradient = Boolean(document.getElementById('chkEpiphysisGradient')?.checked);
  spec.bionic.anisotropic_bending_expansion = Boolean(document.getElementById('chkAnisoExpansion')?.checked);
  spec.bionic.core_fill_material = document.getElementById('coreFillMaterialSelect')?.value || 'same';
  const read01 = (id) => {
    const v = parseFloat(document.getElementById(id)?.value || '0');
    return Number.isFinite(v) ? Math.max(0.0, Math.min(1.0, v)) : 0.0;
  };
  spec.bionic.foam_fiber_reinforcement = read01('rngFoamFiber');
  spec.bionic.mattheck_bio_fillet = read01('rngBioFillet');
  spec.bionic.multiscale_hierarchy = read01('rngMultiscale');
  spec.bionic.stress_streamline_ribs = read01('rngStreamlineRibs');
  spec.bionic.organic_warp_strength = read01('rngOrganicWarp');
  spec.bionic.bionic_fenestration = read01('rngFenestration');
  spec.bionic.tensegrity_dual_material = Boolean(document.getElementById('chkTensegrityDual')?.checked);
  const rawFlSpec = document.getElementById('rngBionicFlair')?.value;
  spec.bionic.bionic_flair = (rawFlSpec !== undefined && rawFlSpec !== '' && Number.isFinite(parseFloat(rawFlSpec))) ? parseFloat(rawFlSpec) : 0.55;
  spec.bionic.bio_pattern = document.getElementById('bioPattern')?.value || 'trabecular_bone';
  spec.bionic.bio_patterns_mix = window.getSelectedBioPatternsMix ? window.getSelectedBioPatternsMix() : [];
  {
    const existingSw = (spec.bionic.strategy_weights && typeof spec.bionic.strategy_weights === 'object')
      ? spec.bionic.strategy_weights
      : {};
    const posEntries = Object.entries(existingSw).filter(([, v]) => Number(v) > 0);
    const normalizeEntries = (entries) => {
      const sum = entries.reduce((acc, [, v]) => acc + Number(v || 0), 0) || 1;
      const out = {};
      for (const [k, v] of entries) {
        out[k] = Math.round((Number(v) / sum) * 1000) / 1000;
      }
      return out;
    };
    const mix = spec.bionic.bio_patterns_mix;
    if (spec.bionic.bio_pattern === 'hybrid_mix') {
      if (mix.length > 0) {
        if (posEntries.length === mix.length && mix.every(k => Number(existingSw[k]) > 0)) {
          spec.bionic.strategy_weights = normalizeEntries(mix.map(k => [k, existingSw[k]]));
        } else {
          spec.bionic.strategy_weights = normalizeEntries(mix.map(k => [k, 1]));
        }
      }
    } else if (spec.bionic.bio_pattern === 'auto_supreme') {
      if (posEntries.length >= 2) {
        spec.bionic.strategy_weights = normalizeEntries(posEntries);
      } else if (mix.length >= 2) {
        spec.bionic.strategy_weights = normalizeEntries(mix.map(k => [k, 1]));
      } else {
        spec.bionic.strategy_weights = {};
      }
    } else {
      const before = currentState.spec.bionic || {};                        // an empty table of a single pattern means the same; filling it in would rebuild the mesh
      if (before.bio_pattern !== spec.bionic.bio_pattern || Object.keys(before.strategy_weights || {}).length) spec.bionic.strategy_weights = { [spec.bionic.bio_pattern]: 1.0 };
    }
  }
  spec.bionic.volume_fraction = parseFloat(document.getElementById('rngVf').value);
  spec.bionic.cortical_shell_mm = parseFloat(document.getElementById('rngCortical').value);
  spec.bionic.trabecular_porosity = parseFloat(document.getElementById('rngPorosity').value);
  spec.bionic.trabecular_scale_mm = parseFloat(document.getElementById('rngScale').value);
  spec.bionic.mesh_quality = document.getElementById('meshQuality').value;
  spec.bionic.hardware_profile = document.getElementById('hwProfile').value;
  spec.bionic.exact_cad_booleans = document.getElementById('chkExactCad').checked;
  spec.bionic.flat_base_cut = document.getElementById('chkFlatBase').checked;
  spec.bionic.wolff_field_align = document.getElementById('chkWolffAlign')?.checked !== false;
  spec.bionic.murray_vascular_channels = Boolean(document.getElementById('chkMurrayVascular')?.checked);
  const rawVascRoot = parseFloat(document.getElementById('rngVascularRoot')?.value);
  spec.bionic.vascular_root_mm = Number.isFinite(rawVascRoot) ? Math.max(1.2, Math.min(30.0, rawVascRoot)) : 4.0;
  const nozSel = document.getElementById('nozzleSelect');
  spec.bionic.nozzle_mm = nozSel ? (parseFloat(nozSel.value) || 0.4) : (spec.bionic.nozzle_mm || 0.4);
  spec.bionic.printer_profile = document.getElementById('bedPresetSelect').value || 'creality_k1';
  spec.bionic.printer_bed_mm = [
    Math.max(50, parseFloat(document.getElementById('bedX').value) || 220),
    Math.max(50, parseFloat(document.getElementById('bedY').value) || 220),
    Math.max(50, parseFloat(document.getElementById('bedZ').value) || 250),
  ];
  spec.bionic.formwork = {
    ...(spec.bionic.formwork || {}),
    enabled: !!document.getElementById('chkFormworkEnabled')?.checked,
    mode: document.getElementById('fwMode')?.value || 'stay_in_place',
    fill_material: document.getElementById('fwFillMaterial')?.value || 'epoxy_resin',
    reinforcement: document.getElementById('fwReinforcement')?.value || 'chopped_carbon_fiber',
    reinforcement_pct: parseFloat(document.getElementById('fwReinfPct')?.value ?? '10') || 0,
    wall_mm: Math.max(0.8, parseFloat(document.getElementById('fwWallMm')?.value) || 2.4),
    auto_wall_thickness: !!document.getElementById('chkFwAutoWall')?.checked,
    dimension_reference: document.getElementById('fwDimensionRef')?.value || 'outer',
    pour_axis: document.getElementById('fwPourAxis')?.value || '+z',
    pour_port_mm: Math.max(4, parseFloat(document.getElementById('fwPourPortMm')?.value) || 14),
    add_pour_funnel: !!document.getElementById('chkFwFunnel')?.checked,
    vent_hole_mm: Math.max(1.5, parseFloat(document.getElementById('fwVentMm')?.value) || 4),
    num_vents: Math.max(0, parseInt(document.getElementById('fwNumVents')?.value ?? '2', 10) || 0),
    internal_ties: !!document.getElementById('chkFwInternalTies')?.checked,
    inner_grip: !!document.getElementById('chkFwInnerGrip')?.checked,
    rebar_channels: !!document.getElementById('chkFwRebarChannels')?.checked,
    rebar_diameter_mm: Math.max(2, parseFloat(document.getElementById('fwRebarDiaMm')?.value) || 6),
    mold_style: document.getElementById('fwMoldStyle')?.value || 'contoured',
    mold_wall_mm: Math.max(3, parseFloat(document.getElementById('fwMoldWallMm')?.value) || 8),
    parting_clearance_mm: Math.max(0, parseFloat(document.getElementById('fwPartingClearance')?.value ?? '0.25') || 0),
    use_composite_in_fem: !!document.getElementById('chkFwCompositeFem')?.checked,
    applicator_preset: document.getElementById('fwApplicatorPreset')?.value || 'custom',
    target_mold_pieces: (() => {
      const raw = document.getElementById('fwTargetMoldPieces')?.value;
      const n = raw !== undefined && raw !== '' ? parseInt(raw, 10) : NaN;
      return Number.isFinite(n) && n >= 2 ? n : null;
    })(),
    mold_draft_deg: Math.max(0, parseFloat(document.getElementById('fwMoldDraftDeg')?.value ?? '1.5') || 0),
    modular_collar_taper_deg: Math.max(2, parseFloat(document.getElementById('fwCollarTaperDeg')?.value ?? '6.0') || 6.0),
    modular_core_plugs: document.getElementById('chkFwModularCorePlugs') ? !!document.getElementById('chkFwModularCorePlugs').checked : true,
    modular_collar: document.getElementById('chkFwModularCollar') ? !!document.getElementById('chkFwModularCollar').checked : true,
    modular_locks: document.getElementById('chkFwModularLocks') ? !!document.getElementById('chkFwModularLocks').checked : true,
    modular_tongue: document.getElementById('chkFwModularTongue') ? !!document.getElementById('chkFwModularTongue').checked : true,
  };
  if (typeof manufacturingCtrl !== 'undefined' && manufacturingCtrl) {
    manufacturingCtrl.applyToSpec(spec);
  }
  const moved = movedSliders(currentState.spec);
  return fromFile ? bodySpec(currentState.spec, spec, moved) : keepUnmoved(currentState.spec, spec, moved);
}

// Sliders that stand somewhere else than the number of the project puts them.
const sliderMoved = (id, value) => {
  const el = document.getElementById(id);
  if (!el || value === undefined || value === null) return false;
  if (el.dataset.touched) return Math.abs(Number(el.value) - Number(value)) > 1e-9;      // the user chose this position, even if it looks like the old one
  const shown = el.cloneNode();
  shown.value = value;
  return shown.value !== el.value;
};
document.addEventListener('input', ev => { if (ev.target?.type === 'range') ev.target.dataset.touched = '1'; });
function movedSliders(spec) {
  return Object.entries(SLIDERS).filter(([path, id]) => { const [group, key] = path.split('.'); return sliderMoved(id, spec[group]?.[key]); }).map(([path]) => path);
}

function renderPresetCatalog(data) {
  const wrap = document.getElementById('presetCatalogContainer');
  if (!wrap) return;
  const meta = data?.preset_meta || {};
  const presets = data?.presets || {};
  const keys = Object.keys(presets);
  if (keys.length === 0) return;

  const sig = keys.join('|') + ':' + (window.currentLang || 'pl');
  if (wrap.dataset.presetSig === sig) return;
  wrap.dataset.presetSig = sig;

  const isEn = window.currentLang === 'en';
  const catOrder = [
    { id: 'mechanics', label: isEn ? '⚙️ Mechanics & Aerospace' : '⚙️ Mechanika & Lotnictwo' },
    { id: 'sculpt', label: isEn ? '🧬 Ergonomics & Sculpt' : '🧬 Ergonomia & Rzeźba' },
    { id: 'architecture', label: isEn ? '🏛️ Bionic Architecture' : '🏛️ Architektura Bioniczna' },
    { id: 'formwork', label: isEn ? '🧪 Formwork & Casting' : '🧪 Szalunki & Formy Zalewowe' },
  ];

  const grouped = new Map();
  for (const c of catOrder) grouped.set(c.id, []);
  for (const pid of keys) {
    const info = meta[pid] || {};
    const cat = grouped.has(info.category) ? info.category : 'mechanics';
    grouped.get(cat).push({ pid, info, fallbackName: presets[pid] });
  }

  let html = '';
  for (const c of catOrder) {
    const list = grouped.get(c.id) || [];
    if (list.length === 0) continue;
    html += `<div class="preset-cat-title">${escapeHtml(c.label)}</div><div class="preset-pills">`;
    for (const item of list) {
      const icon = item.info.icon || '🧬';
      const lbl = (isEn ? item.info.label_en : item.info.label_pl) || item.fallbackName || item.pid;
      html += `<button class="btn" onclick="loadPreset('${escapeHtml(item.pid)}')">${escapeHtml(icon)} ${escapeHtml(lbl)}</button>`;
    }
    html += `</div>`;
  }
  wrap.innerHTML = html;
}

/** Notes and steps of a mould in the language of the screen; an older report has them in Polish only. */
const saidIn = (fwr, what, isEn) => (Array.isArray(fwr[`${what}_said`]) ? fwr[`${what}_said`].map((t) => (isEn ? t.en : t.pl)) : (Array.isArray(fwr[what]) ? fwr[what] : []));

function renderFormworkReportCard(fwr) {
  const fwCard = document.getElementById('formworkReportCard');
  if (!fwCard) return;
  const isEn = window.currentLang === 'en';
  if (fwr && fwr.enabled) {
    fwCard.style.display = 'block';
    const okAll = fwr.wall_pressure_ok && fwr.thermal_ok && fwr.flowability_ok;
    const fwBadge = document.getElementById('fwStatusBadge');
    if (fwBadge) {
      fwBadge.innerText = okAll
        ? (isEn ? 'Casting OK' : 'Odlew OK')
        : (isEn ? 'Check Notes' : 'Sprawdź uwagi');
      fwBadge.style.background = okAll ? 'rgba(16,185,129,0.2)' : 'rgba(245,158,11,0.25)';
      fwBadge.style.color = okAll ? 'var(--ok-text)' : 'var(--warn-text)';
    }
    document.getElementById('fwCavityVol').innerText = `${fwr.cavity_volume_ml ?? '-'} ml`;
    document.getElementById('fwFillMass').innerText = `${fwr.fill_mass_g ?? '-'} g`;
    document.getElementById('fwFillMassLbl').innerText = fwr.reinforcement_mass_g > 0
      ? (isEn ? `Fill (${fwr.matrix_mass_g}g + ${fwr.reinforcement_mass_g}g reinf.)` : `Wsad (${fwr.matrix_mass_g}g + ${fwr.reinforcement_mass_g}g zbr.)`)
      : (isEn ? `Fill (${fwr.fill_name_en || fwr.fill_name || 'cast'})` : `Wsad (${fwr.fill_name || 'zalew'})`);
    document.getElementById('fwPeakPress').innerText = `${fwr.peak_pressure_kpa ?? '-'} kPa`;
    document.getElementById('fwTotalCost').innerText = `${fwr.total_cost_pln ?? '-'} ${isEn ? 'PLN' : 'zł'}`;
    const comp = fwr.composite || {};
    document.getElementById('fwCompProps').innerText =
      `E=${comp.E_mpa ?? '-'} MPa | σ=${comp.yield_mpa ?? '-'} MPa | ρ=${comp.density_kg_m3 ?? '-'} kg/m³`;
    document.getElementById('fwThermalWall').innerText = isEn
      ? `${fwr.effective_wall_mm} mm (rec. ${fwr.recommended_wall_mm} mm) • ${fwr.exotherm_c}°C vs HDT ${fwr.shell_hdt_c}°C`
      : `${fwr.effective_wall_mm} mm (zalec. ${fwr.recommended_wall_mm} mm) • ${fwr.exotherm_c}°C vs HDT ${fwr.shell_hdt_c}°C`;
    document.getElementById('fwPortsSummary').innerText = isEn
      ? `Pour ports: ${fwr.pour_ports_count} | Vents: ${fwr.vents_count} | Rebar channels: ${fwr.rebar_channels_count}`
      : `Wlewy: ${fwr.pour_ports_count} | Odpowietrzniki: ${fwr.vents_count} | Kanały prętów: ${fwr.rebar_channels_count}`;
    const warnBox = document.getElementById('fwWarningsBox');
    if (warnBox) {
      const ws = saidIn(fwr, 'warnings', isEn);
      if (ws.length > 0) {
        warnBox.style.display = 'block';
        warnBox.innerHTML = ws.map(w => `⚠ ${escapeHtml(w)}`).join('<br/>');
      } else {
        warnBox.style.display = 'none';
      }
    }
    const stepsBox = document.getElementById('fwStepsBox');
    if (stepsBox) {
      stepsBox.innerHTML = saidIn(fwr, 'casting_steps', isEn).map(s => `<div>${escapeHtml(s)}</div>`).join('');
    }
    const btnZip = document.getElementById('btnDownloadFormworkZip');
    if (btnZip) btnZip.style.display = fwr.mold_zip_available ? 'flex' : 'none';
  } else {
    fwCard.style.display = 'none';
  }
}

function updateConceptMorphSummary(spec = null) {
  const box = document.getElementById('conceptMorphSummaryText');
  if (!box) return;
  const isEn = window.currentLang === 'en';
  const b = spec?.bionic || {};
  const opt = spec?.optimizer || {};

  const modeKey = b.construction_mode || document.getElementById('constructionMode')?.value || 'solid_shell';
  const patKey = b.bio_pattern || document.getElementById('bioPattern')?.value || 'trabecular_bone';
  const optKey = opt.method || document.getElementById('optMethod')?.value || 'simp';

  const rawFl = spec ? b.bionic_flair : document.getElementById('rngBionicFlair')?.value;
  const flairNum = (rawFl !== undefined && rawFl !== '' && Number.isFinite(parseFloat(rawFl))) ? parseFloat(rawFl) : 0.55;
  const flairPct = Math.round(Math.max(0, Math.min(1, flairNum)) * 100);

  const scopeVal = b.design_scope
    || (typeof manufacturingCtrl !== 'undefined' && manufacturingCtrl ? manufacturingCtrl.getDesignScope() : null)
    || currentState?.spec?.bionic?.design_scope
    || 'conceptual';
  const printModeVal = b.print_structure_mode
    || (typeof manufacturingCtrl !== 'undefined' && manufacturingCtrl ? manufacturingCtrl.getPrintMode() : null)
    || currentState?.spec?.bionic?.print_structure_mode
    || 'auto';
  const coreModeVal = b.internal_core_mode
    || (typeof manufacturingCtrl !== 'undefined' && manufacturingCtrl ? manufacturingCtrl.getInternalCoreMode() : null)
    || currentState?.spec?.bionic?.internal_core_mode
    || 'auto';

  const { patMap, optMap, modeMap } = getMorphologyLabelMaps(isEn);
  const checkedPats = window.getSelectedBioPatternsMix ? window.getSelectedBioPatternsMix() : [];
  const checkedModes = window.getSelectedConstructionModesMix ? window.getSelectedConstructionModesMix() : [];
  const checkedOpts = window.getSelectedOptMethodsMix ? window.getSelectedOptMethodsMix() : [];

  let modeLbl = modeMap[modeKey] || modeKey;
  if (modeKey === 'hybrid_mix' && checkedModes.length > 0) modeLbl = `${modeLbl} (${checkedModes.length})`;
  let patLbl = patMap[patKey] || patKey;
  if (patKey === 'hybrid_mix' && checkedPats.length > 0) patLbl = `${patLbl} (${checkedPats.length})`;
  let optLbl = optMap[optKey] || optKey;
  if (optKey === 'hybrid_mix' && checkedOpts.length > 0) optLbl = `${optLbl} (${checkedOpts.length})`;

  const scopeLbl = scopeVal === 'print_3d'
    ? (printModeVal === 'formwork_fill'
      ? (isEn ? '🧪 3D Print (Formwork)' : '🧪 Druk 3D (Szalunek)')
      : (isEn ? '🖨️ 3D Print' : '🖨️ Druk 3D'))
    : (isEn ? '🌌 Conceptual (Free Physics)' : '🌌 Koncepcyjny (Swobodna fizyka)');

  const checkedCores = window.getSelectedCoreModesMix ? window.getSelectedCoreModesMix() : [];
  let coreSuffix = '';
  if (coreModeVal && coreModeVal !== 'auto') {
    if (coreModeVal === 'hybrid_mix') {
      const cnt = checkedCores.length || (Array.isArray(b.internal_core_modes_mix) ? b.internal_core_modes_mix.length : 0);
      const mixLbl = isEn ? 'Core mix' : 'Miks rdzeni';
      coreSuffix = cnt > 0 ? ` · ${mixLbl} (${cnt})` : ` · ${mixLbl}`;
    } else {
      coreSuffix = ` · ${coreModeVal}`;
    }
  }
  box.innerHTML = isEn
    ? `<strong>${escapeHtml(modeLbl)}</strong> • ${escapeHtml(patLbl)} • FEM: ${escapeHtml(optLbl)} • Expression: ${flairPct}%<br/><span style="color:var(--muted);">Scope: ${escapeHtml(scopeLbl)}${escapeHtml(coreSuffix)}</span>`
    : `<strong>${escapeHtml(modeLbl)}</strong> • ${escapeHtml(patLbl)} • MES: ${escapeHtml(optLbl)} • Ekspresja: ${flairPct}%<br/><span style="color:var(--muted);">Tryb: ${escapeHtml(scopeLbl)}${escapeHtml(coreSuffix)}</span>`;
}

window.refreshConceptMorphSummary = () => {
  updateConceptMorphSummary(null);
  notifyPromptDirectorControlsChanged();
};

function syncMurrayVascularUI() {
  const chk = document.getElementById('chkMurrayVascular');
  const wrap = document.getElementById('vascularRootWrap');
  if (wrap) {
    wrap.style.opacity = chk?.checked ? '1' : '0.62';
  }
}

function syncGrowthTimelineBarUI(visible) {
  const bar = document.getElementById('growthTimelineBar');
  if (bar) {
    bar.style.display = visible ? 'flex' : 'none';
  }
}

function syncRealityCalibrationStatus(data, spec) {
  const lbl = document.getElementById('lblRealityCalStatus');
  if (!lbl) return;
  const presets = data?.printer_presets || currentState?.printer_presets || {};
  const pid = document.getElementById('bedPresetSelect')?.value || spec?.bionic?.printer_profile || 'creality_k1';
  const cal = presets?.[pid]?.reality_calibration;
  const isEn = window.currentLang === 'en';
  if (cal && typeof cal === 'object') {
    const wallOff = cal.calibrated_wall_offset_mm ?? 0;
    const seamClr = cal.calibrated_seam_clearance_mm == null ? (isEn ? 'gap not measured' : 'luzu nie mierzono') : (isEn ? `seam ${cal.calibrated_seam_clearance_mm} mm` : `luz ${cal.calibrated_seam_clearance_mm} mm`);
    const shrinkPct = cal.xy_shrinkage_comp_pct ?? 0;
    lbl.textContent = isEn
      ? `Calibrated (${pid}): wall offset ${wallOff} mm • ${seamClr} • XY comp ${shrinkPct}%`
      : `Skalibrowano (${pid}): korekta ścianki ${wallOff} mm • ${seamClr} • skurcz XY ${shrinkPct}%`;
  } else {
    lbl.textContent = '';
  }
}

function renderZonesList(spec) {
  const zList = document.getElementById('zonesList');
  if (!zList || !spec) return;
  const zoneRows = (spec.zones || []).map((z, idx) => {
    const badgeColor = z.role === 'anchor' ? '#10b981' : (z.role === 'ground_contact' ? '#06b6d4' : (z.role === 'load' ? '#f59e0b' : (z.role === 'room_cavity' ? '#3b82f6' : (z.role === 'solid_body' ? '#14b8a6' : (z.role === 'opening' ? '#a78bfa' : (z.role === 'membrane' ? '#38bdf8' : '#ef4444'))))));
    const centerStr = (z.center || []).map(v => Math.round(v * 10) / 10).join(', ');
    const isEditing = _editingZoneIdx === idx;
    const editorHtml = isEditing
      ? `<div style="display:grid; grid-template-columns:1fr 1fr 1fr; gap:3px; margin-top:4px;">
          <input type="number" step="1" id="editZoneX_${idx}" value="${Number(z.center?.[0] ?? 0)}" title="X mm" />
          <input type="number" step="1" id="editZoneY_${idx}" value="${Number(z.center?.[1] ?? 0)}" title="Y mm" />
          <input type="number" step="1" id="editZoneZ_${idx}" value="${Number(z.center?.[2] ?? 0)}" title="Z mm" />
          <input type="number" step="0.5" min="1" id="editZoneR_${idx}" value="${Number(z.radius ?? 8)}" title="Promień mm" />
          <input type="number" step="0.5" min="1" id="editZoneH_${idx}" value="${Number(z.height ?? 10)}" title="Wysokość mm" />
          <select id="editZoneRole_${idx}" title="Rola">
            ${['anchor','ground_contact','load','keep_out','solid_body','membrane'].map(r => `<option value="${r}" ${z.role === r ? 'selected' : ''}>${zoneRole(r)}</option>`).join('')}
          </select>
        </div>
        <div style="display:flex; gap:4px; margin-top:4px;">
          <button type="button" class="btn btn-primary btn-sm" onclick="applyEditedZone(${idx})">✓ Zastosuj</button>
          <button type="button" class="btn btn-sm" onclick="cancelEditZone()">Anuluj</button>
        </div>`
      : '';
    return `<div class="zone-row" style="border-left:3px solid ${badgeColor};">
      <div class="zone-row-head">
        <span>${escapeHtml(z.name)}</span>
        <span style="display:flex; align-items:center; gap:3px;">
          <span style="font-size:0.65rem; color:var(--muted);">${escapeHtml(zoneRole(z.role))}</span>
          <button type="button" class="btn btn-sm" style="padding:1px 4px; font-size:0.65rem;" onclick="startEditZone(${idx})" title="Edytuj">✏️</button>
          <button type="button" class="btn btn-sm" style="padding:1px 4px; font-size:0.65rem;" onclick="deleteZoneByIndex(${idx})" title="Usuń">🗑️</button>
        </span>
      </div>
      <div class="zone-row-meta">[${centerStr}] • r=${Math.round((z.radius || 0) * 10) / 10} mm</div>
      ${editorHtml}
    </div>`;
  });
  const strokes = spec.strokes || [];
  let strokeHtml = '';
  if (strokes.length > 0) {
    const counts = {};
    for (const st of strokes) {
      const k = st.kind || 'spine';
      counts[k] = (counts[k] || 0) + 1;
    }
    const summaryParts = Object.entries(counts).map(([k, n]) => `${escapeHtml(k)}:${n}`).join(', ');
    const strokeRows = strokes.map((st, idx) => {
      const stColor = st.kind === 'cutout' ? '#f43f5e' : (st.kind === 'ring' ? '#38bdf8' : (st.kind === 'plate' ? '#06b6d4' : '#2dd4bf'));
      const stName = st.name || `${st.kind || 'stroke'}#${idx + 1}`;
      const rs = Math.round((st.radius_start || 0) * 10) / 10;
      const re = Math.round((st.radius_end || 0) * 10) / 10;
      const nPts = (st.points || []).length;
      return `<div class="zone-row" style="border-left:3px solid ${stColor}; padding:3px 6px;">
        <div class="zone-row-head">
          <span>${escapeHtml(stName)}</span>
          <span style="font-size:0.65rem; color:var(--muted);">${escapeHtml((st.kind || 'spine').toUpperCase())}</span>
        </div>
        <div class="zone-row-meta">r=${rs}→${re} mm • ${nPts} pkt${st.role ? ' • ' + escapeHtml(st.role) : ''}</div>
      </div>`;
    }).join('');
    const openAttr = strokes.length <= 8 ? ' open' : '';
    strokeHtml = `<details class="stroke-summary-details"${openAttr}>
      <summary>Krzywe / Elementy (${strokes.length}): ${summaryParts}</summary>
      <div class="stroke-summary-list">${strokeRows}</div>
    </details>`;
  }
  zList.innerHTML = zoneRows.join('') + strokeHtml;
}

function renderCoreEfficiencyUI(solverMeta) {
  const eff = solverMeta?.core_efficiency;
  const isEn = window.currentLang === 'en';
  const modeNames = isEn
    ? {
        trabecular_bone: 'Trabecular Bone (Wolff)',
        tpms_minimal: 'TPMS Minimal Surface',
        cellular_spinodoid: 'Spinodoid / Voronoi Foam',
        avian_pneumatic: 'Avian Septa Core',
        hollow_shell: 'Hollow Shell / Tube',
        micro_truss: 'Structural Micro-Truss',
        fgm_field: 'Continuous FGM Gradient',
        fractal_vascular: 'Fractal Murray Vascular',
        structural_foam: 'Structural / Metal Foam',
        fiber_reinforced_foam: 'Fiber-Reinforced Foam',
        monolithic_solid: 'Solid Monolith',
        hybrid_mix: 'Spatial Core Mix',
      }
    : {
        trabecular_bone: 'Rdzeń kostny (Wolff)',
        tpms_minimal: 'Powierzchnia TPMS',
        cellular_spinodoid: 'Spinodoid / Piana Voronoi',
        avian_pneumatic: 'Rdzeń ptasi z przegrodami',
        hollow_shell: 'Pusta powłoka / rura',
        micro_truss: 'Mikrokratownica',
        fgm_field: 'Ciągły gradient FGM',
        fractal_vascular: 'Fraktalno-naczyniowy (Murray)',
        structural_foam: 'Piana strukturalna / metaliczna (CMF)',
        fiber_reinforced_foam: 'Piana zbrojona włóknami',
        monolithic_solid: 'Lity monolit',
        hybrid_mix: 'Miks struktur wewnętrznych',
      };
  const mEl = document.getElementById('coreEffMode');
  const sEl = document.getElementById('coreEffMassSave');
  const kEl = document.getElementById('coreEffStiffness');
  const iEl = document.getElementById('coreEffIndex');
  const dEl = document.getElementById('dfamCoreEffVal');
  const expRow = document.getElementById('coreEffExpansionRow');
  const expVal = document.getElementById('coreEffExpansionVal');
  const buckRow = document.getElementById('coreEffBucklingRow');
  const buckVal = document.getElementById('coreEffBucklingVal');
  if (!eff) {
    if (mEl) mEl.textContent = '-';
    if (sEl) sEl.textContent = '-';
    if (kEl) kEl.textContent = '-';
    if (iEl) iEl.textContent = '-';
    if (dEl) dEl.textContent = '-';
    if (expRow) expRow.style.display = 'none';
    if (buckRow) buckRow.style.display = 'none';
    return;
  }
  let cName = modeNames[eff.core_mode] || eff.core_mode || '-';
  const mixCount = (eff.core_modes_mix || solverMeta?.internal_core_modes_mix || []).length;
  if (eff.core_mode === 'hybrid_mix' && mixCount > 0) {
    cName = `${cName} (${mixCount})`;
  }
  const saveTxt = eff.mass_saving_vs_monolith_pct > 0 ? `-${eff.mass_saving_vs_monolith_pct}%` : '0%';
  const stiffTxt = `${eff.retained_bending_stiffness_pct}%`;
  const idxTxt = `${eff.bone_efficiency_index}×${eff.wolff_aligned ? ' (Wolff)' : ''}`;
  if (mEl) mEl.textContent = cName;
  if (sEl) sEl.textContent = saveTxt;
  if (kEl) kEl.textContent = stiffTxt;
  if (iEl) iEl.textContent = idxTxt;
  if (expRow && expVal) {
    const expMm = Number(eff.section_expansion_mm || 0);
    const airPct = Number(eff.core_air_fraction_pct || 0);
    const inertiaX = Number(eff.inertia_gain_factor || 1);
    if (expMm > 0.05 || airPct > 5) {
      const parts = [];
      if (expMm > 0.05) parts.push(`+${expMm.toFixed(1)} mm`);
      if (airPct > 0.5) parts.push(isEn ? `${airPct}% air` : `${airPct}% powietrza`);
      if (inertiaX > 1.02) parts.push(`${inertiaX}× I`);
      expVal.textContent = parts.join(' • ');
      expRow.style.display = '';
    } else {
      expRow.style.display = 'none';
    }
  }
  if (buckRow && buckVal) {
    const tr = Number(eff.shell_t_over_r || 0);
    const risk = String(eff.buckling_risk || 'low');
    if (tr > 0 && eff.core_mode !== 'monolithic_solid') {
      const riskLabel = isEn
        ? (risk === 'high' ? 'HIGH (add avian septa!)' : risk === 'moderate' ? 'MODERATE' : 'SAFE')
        : (risk === 'high' ? 'WYSOKIE (zwiększ przegrody!)' : risk === 'moderate' ? 'UMIARKOWANE' : 'BEZPIECZNE');
      buckVal.textContent = `t/R=${tr.toFixed(2)} • ${riskLabel}`;
      buckVal.style.color = risk === 'high' ? '#f87171' : (risk === 'moderate' ? '#fbbf24' : '#34d399');
      buckRow.style.display = '';
    } else {
      buckRow.style.display = 'none';
    }
  }
  const compRow = document.getElementById('coreEffCompositeRow');
  const compVal = document.getElementById('coreEffCompositeVal');
  const comp = eff.composite_skin_core || solverMeta?.composite_skin_core;
  if (compRow && compVal) {
    if (comp) {
      const tierTag = comp.core_material_tier === 'future_conceptual'
        ? (isEn ? '🚀 [FUTURE MATERIAL] ' : '🚀 [MATERIAŁ PRZYSZŁOŚCI] ')
        : '';
      compVal.textContent = isEn
        ? `${tierTag}${comp.total_composite_mass_g} g (-${comp.mass_saving_vs_monolith_skin_pct}% vs solid skin) • ${comp.specific_stiffness_gain_x}× spec. stiffness`
        : `${tierTag}${comp.total_composite_mass_g} g (-${comp.mass_saving_vs_monolith_skin_pct}% vs lita powłoka) • ${comp.specific_stiffness_gain_x}× sztyw. wł.`;
      compRow.style.display = '';
    } else {
      compRow.style.display = 'none';
    }
  }
  const tensRow = document.getElementById('coreEffTensegrityRow');
  const tensVal = document.getElementById('coreEffTensegrityVal');
  const btnTensZip = document.getElementById('btnDownloadTensegrityZip');
  const tens = solverMeta?.tensegrity_report;
  if (tensRow && tensVal) {
    if (tens && tens.enabled) {
      tensVal.textContent = isEn
        ? `Bone ${tens.skeleton_volume_pct}% / TPU Tendons ${tens.tendon_volume_pct}%`
        : `Kość ${tens.skeleton_volume_pct}% / Ścięgna TPU ${tens.tendon_volume_pct}%`;
      tensRow.style.display = '';
      if (btnTensZip) btnTensZip.style.display = tens.zip_available ? '' : 'none';
    } else {
      tensRow.style.display = 'none';
      if (btnTensZip) btnTensZip.style.display = 'none';
    }
  }
  if (dEl) {
    dEl.textContent = isEn
      ? `${cName}: ${saveTxt} mass / ${stiffTxt} stiffness (${eff.bone_efficiency_index}×)`
      : `${cName}: ${saveTxt} masy / ${stiffTxt} sztywności (${eff.bone_efficiency_index}×)`;
  }
}

window.syncQuickProviderSelect = function syncQuickProviderSelect() {
  const mainProv = document.getElementById('aiProviderSelect');
  const wizProv = document.getElementById('wizStep1ProviderSelect');
  if (!mainProv || !wizProv) return;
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
};

window.refreshAiProvidersUI = (aiStatus) => {
  if (!aiStatus) return;
  currentAiStatus = aiStatus;
  const provSel = document.getElementById('aiProviderSelect');
  if (!provSel) return;
  const providers = aiStatus.providers || [];
  const aiSig = JSON.stringify(
    providers.map(p => [
      p.id,
      Boolean(p.available),
      p.default_model || '',
      p.execution_mode || '',
      (p.models || []).map(m => (typeof m === 'object' ? `${m.id}:${m.label || ''}` : m)),
    ])
  );
  if (provSel.dataset.aiSig !== aiSig) {
    provSel.dataset.aiSig = aiSig;
    const prevVal = provSel.value;
    provSel.innerHTML = '';
    const validProvIds = new Set(providers.map(p => p.id));
    const defProv = (prevVal && validProvIds.has(prevVal)) ? prevVal : aiStatus.default_provider;
    for (const p of providers) {
      const optEl = document.createElement('option');
      optEl.value = p.id;
      optEl.textContent = (p.available ? '🟢 ' : '⚠️ ') + p.name;
      if (p.id === defProv) optEl.selected = true;
      provSel.appendChild(optEl);
    }
    window.onProviderChange();
  }
  if (typeof window.syncQuickProviderSelect === 'function') window.syncQuickProviderSelect();
  syncCriticSelectFromStatus(aiStatus);
};

function applyStateToUI(data, refitCamera = false) {
  currentState = data;
  document.querySelectorAll('input[type="range"][data-touched]').forEach(el => { delete el.dataset.touched; });
  userEditedDims = false;
  userEditedMaterial = false;
  window.hasPendingParamChanges = false;
  if (typeof window.updateRebuildModeUI === 'function') window.updateRebuildModeUI();
  if (data.state_version !== undefined) lastSeenStateVersion = data.state_version;
  const spec = data.spec;
  if (refitCamera) showChoices(spec);
  if (refitCamera) showPriorities(spec.design_priorities);                 // a new or opened project; polling must not undo a fresh tick
  const b = spec.bionic || {};
  const loads = spec.loads || {};
  const opt = spec.optimizer || {};
  const pr = data.print_report || {};
  const sm = data.solver_meta || {};

  const matSel = document.getElementById('materialSelect');
  if (data.materials) {
    populatePrimaryMaterialSelect(data.materials, spec.material || 'pla');
  } else {
    matSel.value = spec.material || 'pla';
  }
  if (data.materials && data.materials[matSel.value]) updateMaterialSpecBar(data.materials[matSel.value]);

  if (data.ai_status) {
    window.refreshAiProvidersUI(data.ai_status);
  }

  if (data.tools && typeof window.syncExternalCadToolsAvailability === 'function') {
    window.syncExternalCadToolsAvailability(data.tools);
  }

  if (data.mcp_status) {
    window.latestMcpStatus = data.mcp_status;
  }
  renderAntigravityTaskUI(
    data.ai_status?.pending_antigravity_task || null,
    data.ai_warning || null,
    data.active_operation || null,
    {
      mcpStatus: data.mcp_status || window.latestMcpStatus,
      lastTask: data.ai_status?.last_antigravity_task || data.last_antigravity_task || null,
      activityLog: data.activity_log || null,
      aiFallback: Boolean(data.ai_fallback),
    }
  );
  if (typeof window.renderSpecValidationBanner === 'function') {
    window.renderSpecValidationBanner(data);
  }
  if (document.getElementById('aiProviderSelect')?.value === 'antigravity_mcp') {
    const agProv = currentAiStatus?.providers?.find(x => x.id === 'antigravity_mcp');
    if (agProv) window.updateProviderModelNote(agProv, document.getElementById('aiModelSelect')?.value || '');
  }
  if (renderStudio && typeof renderStudio.syncContext === 'function') {
    const promptEl = document.getElementById('aiPromptInput') || document.getElementById('aiPrompt');
    renderStudio.syncContext({
      projectName: spec.project_name || '',
      description: spec.description || '',
      prompt: promptEl ? promptEl.value || '' : '',
      archetype: spec.bionic?.archetype || '',
    });
  }
  if (wowFx) {
    const wowScope = spec?.bionic?.design_scope
      || (typeof manufacturingCtrl !== 'undefined' && manufacturingCtrl ? manufacturingCtrl.getDesignScope() : 'conceptual');
    wowFx.applyWorldIdentity(wowScope, { userTriggered: false });
    wowFx.renderNatureAtlas(spec?.bionic?.bio_pattern || '');
    wowFx.updateCompareCurtainOverlay();
  }

  window.syncBackendActivity(data);
  if (data.active_ai_job && !window.activeJobId) {
    renderJobState(data.active_ai_job);
  }

  // Sync Etap 1 dimensions inputs
  const bb = spec.bounding_box_mm || [160, 120, 80];
  document.getElementById('inpDimX').value = Math.round(bb[0] * 10) / 10;
  document.getElementById('inpDimY').value = Math.round(bb[1] * 10) / 10;
  document.getElementById('inpDimZ').value = Math.round(bb[2] * 10) / 10;

  const gVal = loads.gravity_g !== undefined ? loads.gravity_g : 1.0;
  document.getElementById('rngGrav').value = gVal;
  document.getElementById('valGrav').innerText = `${gVal.toFixed(2)} g (${(gVal*9.81).toFixed(1)} m/s²)`;
  document.getElementById('gravBadge').innerText = `${gVal.toFixed(2)} g`;

  const dynVal = loads.dynamic_factor !== undefined ? loads.dynamic_factor : 1.0;
  document.getElementById('rngDyn').value = dynVal;
  document.getElementById('valDyn').innerText = `${dynVal}×`;

  const incSw = loads.include_self_weight !== false;
  const chkSw = document.getElementById('chkSelfWeight');
  if (chkSw) chkSw.checked = incSw;

  const swFac = loads.self_weight_factor !== undefined ? loads.self_weight_factor : 1.0;
  const rngSwf = document.getElementById('rngSelfWeightFactor');
  if (rngSwf) rngSwf.value = swFac;
  const valSwf = document.getElementById('valSelfWeightFactor');
  if (valSwf) valSwf.innerText = `${Number(swFac).toFixed(1)}×`;

  const chkGll = document.getElementById('chkGravLiveLoad');
  if (chkGll) chkGll.checked = loads.gravity_scales_live_load !== false;

  document.getElementById('rngSnow').value = loads.snow_kpa || 0.0;
  document.getElementById('valSnow').innerText = loads.snow_kpa || 0.0;
  document.getElementById('rngWind').value = loads.wind_kpa || 0.0;
  document.getElementById('valWind').innerText = loads.wind_kpa || 0.0;
  document.getElementById('rngWindDir').value = loads.wind_dir_deg || 0;
  document.getElementById('valWindDir').innerText = `${loads.wind_dir_deg || 0}°`;

  let maxForce = 0;
  for (const z of (spec.zones || [])) {
    if (z.role === 'load' && z.force_vector) {
      const fn = Math.round(Math.hypot(z.force_vector[0], z.force_vector[1], z.force_vector[2]));
      if (fn > maxForce) maxForce = fn;
    }
  }
  document.getElementById('rngForce').value = maxForce;
  document.getElementById('valForce').innerText = `${maxForce} N`;

  const liveKgUi = (loads.live_load_mass_kg !== null && loads.live_load_mass_kg !== undefined)
    ? Number(loads.live_load_mass_kg)
    : (Math.round((maxForce / 9.81) * 10) / 10);
  const rngLmk = document.getElementById('rngLiveMassKg');
  if (rngLmk) rngLmk.value = Math.min(200, Math.max(0, Math.round(liveKgUi)));
  const valLmk = document.getElementById('valLiveMassKg');
  if (valLmk) valLmk.innerText = `${liveKgUi.toFixed(1)} kg`;
  if (window.updateLoadBudgetPreview) window.updateLoadBudgetPreview(sm);

  // Sync Primary Load Mode & Direction
  const pldMode = loads.primary_load_mode || 'auto';
  const pldDir = Array.isArray(loads.primary_load_dir) && loads.primary_load_dir.length === 3
    ? loads.primary_load_dir
    : [0, 0, -1];
  const pldSel = document.getElementById('primaryLoadDirSelect');
  const pldWrap = document.getElementById('primaryLoadCustomWrap');
  const inX = document.getElementById('loadDirX');
  const inY = document.getElementById('loadDirY');
  const inZ = document.getElementById('loadDirZ');

  if (inX) inX.value = pldDir[0];
  if (inY) inY.value = pldDir[1];
  if (inZ) inZ.value = pldDir[2];

  if (pldSel) {
    if (pldMode === 'auto') {
      pldSel.value = 'auto';
    } else {
      const knownPresets = [
        { val: '0,0,-1', vec: [0, 0, -1] },
        { val: '0,0,1', vec: [0, 0, 1] },
        { val: '1,0,0', vec: [1, 0, 0] },
        { val: '-1,0,0', vec: [-1, 0, 0] },
        { val: '0,1,0', vec: [0, 1, 0] },
        { val: '0,-1,0', vec: [0, -1, 0] },
        { val: '0.707,0,-0.707', vec: [0.707, 0, -0.707] },
      ];
      const matched = knownPresets.find(kp =>
        Math.abs(kp.vec[0] - pldDir[0]) <= 0.03 &&
        Math.abs(kp.vec[1] - pldDir[1]) <= 0.03 &&
        Math.abs(kp.vec[2] - pldDir[2]) <= 0.03
      );
      pldSel.value = matched ? matched.val : 'custom';
    }
  }
  if (pldWrap && pldSel) {
    pldWrap.style.display = (pldSel.value === 'custom') ? 'flex' : 'none';
  }

  const engineVal = (spec.engine === 'v2') ? 'v2' : 'classic';
  const engineEl = document.getElementById('engineSelect');
  if (engineEl) engineEl.value = engineVal;
  syncEngineSwitchUI(engineVal);
  document.getElementById('optMethod').value = opt.method || 'simp';
  const fcAutoEl = document.getElementById('chkFinalCheckAuto');
  if (fcAutoEl) fcAutoEl.checked = (opt.final_check === 'auto');
  const fcSolverEl = document.getElementById('finalCheckSolverSelect');
  if (fcSolverEl) fcSolverEl.value = opt.final_check_solver || 'auto';
  const targetSf = opt.target_safety_factor ?? 2.0;
  const rngSf = document.getElementById('rngSafetyFactor');
  if (rngSf) rngSf.value = targetSf;
  const valSf = document.getElementById('valSafetyFactor');
  if (valSf) valSf.innerText = `${targetSf.toFixed(2).replace(/0$/, '')}×`;

  const pertVal = Number.isFinite(Number(opt.perturbation_strength)) ? Number(opt.perturbation_strength) : 0.15;
  const elPert = document.getElementById('rngPerturbStrength');
  const elValPert = document.getElementById('valPerturbStrength');
  if (elPert) elPert.value = pertVal;
  if (elValPert) elValPert.innerText = `${Math.round(pertVal * 100)}%`;

  const dropVal = Number.isFinite(Number(opt.spatial_dropout_rate)) ? Number(opt.spatial_dropout_rate) : 0.10;
  const elDrop = document.getElementById('rngSpatialDropout');
  const elValDrop = document.getElementById('valSpatialDropout');
  if (elDrop) elDrop.value = dropVal;
  if (elValDrop) elValDrop.innerText = `${Math.round(dropVal * 100)}%`;

  const seedVal = Number.isFinite(Number(opt.random_seed)) ? Number(opt.random_seed) : 42;
  const elSeed = document.getElementById('inpRandomSeed');
  if (elSeed) elSeed.value = seedVal;

  const chkGa = document.getElementById('chkGeneticEnabled');
  if (chkGa) chkGa.checked = Boolean(opt.genetic_enabled);
  const elPop = document.getElementById('inpGaPop');
  if (elPop) elPop.value = opt.ga_population_size ?? 6;
  const elGen = document.getElementById('inpGaGen');
  if (elGen) elGen.value = opt.ga_generations ?? 3;
  const mutVal = Number.isFinite(Number(opt.ga_mutation_rate)) ? Number(opt.ga_mutation_rate) : 0.25;
  const elMut = document.getElementById('rngGaMut');
  const elValMut = document.getElementById('valGaMut');
  if (elMut) elMut.value = mutVal;
  if (elValMut) elValMut.innerText = `${Math.round(mutVal * 100)}%`;

  const curMatKey = spec.material || 'pla';
  const curMat = (data.material_info) || (data.materials && data.materials[curMatKey]) || (currentState?.material_info) || (currentState?.materials && currentState?.materials[curMatKey]);
  const matAllow = sm.allowable_stress_mpa ?? curMat?.allowable_mpa ?? (curMat?.yield_mpa ? curMat.yield_mpa * (curMat.z_strength_factor || 0.6) : undefined);
  const baseAllowable = sm.design_allowable_mpa ?? (
    matAllow ? Math.round((matAllow / targetSf) * 10) / 10 : undefined
  );
  const strBadge = document.getElementById('strengthGoalBadge');
  if (strBadge) {
    strBadge.innerText = (baseAllowable !== undefined) ? `σ_dop = ${baseAllowable} MPa` : 'σ_dop = -';
  }
  const bPat = b.bio_pattern || 'trabecular_bone';
  const bMode = b.construction_mode || 'solid_shell';
  const bSp = Math.max(0, Math.min(1, parseFloat(b.spatial_freedom ?? 0) || 0));
  const rawBFl = b.bionic_flair ?? 0.55;
  const bFl = Math.max(0, Math.min(1, Number.isFinite(parseFloat(rawBFl)) ? parseFloat(rawBFl) : 0.55));
  const elBioPat = document.getElementById('bioPattern');
  const elBioMode = document.getElementById('constructionMode');
  const elBioSp = document.getElementById('rngSpatialFreedom');
  const elBioFl = document.getElementById('rngBionicFlair');
  const elCoreExp = document.getElementById('rngCoreExpansion');
  const elCoreExpMode = document.getElementById('coreExpansionMode');
  const elAvReinf = document.getElementById('rngAvianReinforcement');
  if (elBioPat) elBioPat.value = bPat;
  if (elBioMode) elBioMode.value = bMode;
  if (elBioSp) elBioSp.value = bSp;
  if (elBioFl) elBioFl.value = bFl;
  const bCoreExp = Math.max(0, Math.min(1, parseFloat(b.internal_core_expansion ?? 0) || 0));
  const bAvReinf = Math.max(0, Math.min(1, parseFloat(b.avian_core_reinforcement ?? 0) || 0));
  if (elCoreExp) elCoreExp.value = bCoreExp;
  if (elCoreExpMode) elCoreExpMode.value = b.core_expansion_mode || 'stress_adaptive';
  if (elAvReinf) elAvReinf.value = bAvReinf;
  const elVCoreExp = document.getElementById('valCoreExpansion');
  if (elVCoreExp) {
    const cPct = Math.round(bCoreExp * 100);
    elVCoreExp.innerText = cPct > 0 ? `${cPct}% • Gąbczasta` : '0%';
  }
  const elVAvReinf = document.getElementById('valAvianReinforcement');
  if (elVAvReinf) elVAvReinf.innerText = `${Math.round(bAvReinf * 100)}%`;
  const elEpi = document.getElementById('chkEpiphysisGradient');
  if (elEpi) elEpi.checked = Boolean(b.epiphysis_diaphysis_gradient);
  const elAniso = document.getElementById('chkAnisoExpansion');
  if (elAniso) elAniso.checked = Boolean(b.anisotropic_bending_expansion);
  if (data.materials) {
    populateCoreFillMaterialSelect(data.materials, data.fill_materials, b.core_fill_material || 'same');
  }
  const elCoreMat = document.getElementById('coreFillMaterialSelect');
  if (elCoreMat) elCoreMat.value = b.core_fill_material || 'same';
  if (typeof window.updateCoreFillFutureBadge === 'function') window.updateCoreFillFutureBadge();
  const syncRngPct = (id, valId, rawVal) => {
    const nv = Math.max(0, Math.min(1, parseFloat(rawVal ?? 0) || 0));
    const el = document.getElementById(id);
    if (el) el.value = nv;
    const vEl = document.getElementById(valId);
    if (vEl) vEl.innerText = `${Math.round(nv * 100)}%`;
  };
  syncRngPct('rngFoamFiber', 'valFoamFiber', b.foam_fiber_reinforcement);
  syncRngPct('rngBioFillet', 'valBioFillet', b.mattheck_bio_fillet);
  syncRngPct('rngMultiscale', 'valMultiscale', b.multiscale_hierarchy);
  syncRngPct('rngStreamlineRibs', 'valStreamlineRibs', b.stress_streamline_ribs);
  syncRngPct('rngOrganicWarp', 'valOrganicWarp', b.organic_warp_strength);
  syncRngPct('rngFenestration', 'valFenestration', b.bionic_fenestration);
  const elTens = document.getElementById('chkTensegrityDual');
  if (elTens) elTens.checked = Boolean(b.tensegrity_dual_material);
  const pctSp = Math.round(bSp * 100) + '%';
  const elVSp = document.getElementById('valSpatial');
  if (elVSp) elVSp.innerText = pctSp;
  const badgeFl = window.formatFlairBadge ? window.formatFlairBadge(bFl) : `${Math.round(bFl * 100)}%`;
  const elVFl = document.getElementById('valBionicFlair');
  if (elVFl) elVFl.innerText = badgeFl;
  if (window.syncMixCheckboxesUI) {
    window.syncMixCheckboxesUI(
      b.bio_patterns_mix || [],
      opt.methods_mix || [],
      b.construction_modes_mix || [],
      b.internal_core_modes_mix || []
    );
  }
  window.updateHomogenHint(bPat, bMode, opt.method || 'simp');

  document.getElementById('rngVf').value = b.volume_fraction;
  document.getElementById('valVf').innerText = b.volume_fraction;
  document.getElementById('rngCortical').value = b.cortical_shell_mm;
  document.getElementById('valCortical').innerText = b.cortical_shell_mm + ' mm';
  document.getElementById('rngPorosity').value = b.trabecular_porosity;
  document.getElementById('valPorosity').innerText = Math.round(b.trabecular_porosity * 100) + '%';
  document.getElementById('rngScale').value = b.trabecular_scale_mm;
  document.getElementById('valScale').innerText = b.trabecular_scale_mm + ' mm';
  document.getElementById('meshQuality').value = b.mesh_quality || 'standard';
  document.getElementById('hwProfile').value = b.hardware_profile || 'auto';
  document.getElementById('chkExactCad').checked = b.exact_cad_booleans !== false;
  document.getElementById('chkFlatBase').checked = b.flat_base_cut !== false;
  const chkWolff = document.getElementById('chkWolffAlign');
  if (chkWolff) chkWolff.checked = b.wolff_field_align !== false;
  const chkVasc = document.getElementById('chkMurrayVascular');
  if (chkVasc) chkVasc.checked = Boolean(b.murray_vascular_channels);
  const vascRoot = Number.isFinite(Number(b.vascular_root_mm)) ? Number(b.vascular_root_mm) : 4.0;
  const rngVasc = document.getElementById('rngVascularRoot');
  const valVasc = document.getElementById('valVascularRoot');
  if (rngVasc) rngVasc.value = vascRoot;
  if (valVasc) valVasc.innerText = `${vascRoot.toFixed(1)} mm`;
  syncMurrayVascularUI();

  // Sync Formwork catalogs & controls
  const fillSel = document.getElementById('fwFillMaterial');
  if (fillSel && data.fill_materials) {
    const curFill = (b.formwork && b.formwork.fill_material) || fillSel.value || 'epoxy_resin';
    fillSel.innerHTML = Object.values(data.fill_materials)
      .map(f => `<option value="${escapeHtml(f.id)}">${escapeHtml(f.name)}</option>`)
      .join('');
    fillSel.value = data.fill_materials[curFill] ? curFill : 'epoxy_resin';
  }
  const reinfSel = document.getElementById('fwReinforcement');
  if (reinfSel && data.reinforcements) {
    const curReinf = (b.formwork && b.formwork.reinforcement) || reinfSel.value || 'chopped_carbon_fiber';
    reinfSel.innerHTML = Object.values(data.reinforcements)
      .map(r => `<option value="${escapeHtml(r.id)}">${escapeHtml(r.name)}</option>`)
      .join('');
    reinfSel.value = data.reinforcements[curReinf] ? curReinf : 'none';
  }
  const coatMatSel = document.getElementById('coatMaterialSelect');
  if (coatMatSel && data.coating_materials) {
    const curCoatMat = (b.coating && b.coating.material) || coatMatSel.value || 'cu_acid_electroplated';
    coatMatSel.innerHTML = Object.values(data.coating_materials)
      .map(c => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)}</option>`)
      .join('');
    coatMatSel.value = data.coating_materials[curCoatMat] ? curCoatMat : 'cu_acid_electroplated';
  }
  const fw = b.formwork || {};
  const chkFw = document.getElementById('chkFormworkEnabled');
  if (chkFw) chkFw.checked = !!fw.enabled;
  if (document.getElementById('fwMode')) document.getElementById('fwMode').value = fw.mode || 'stay_in_place';
  if (document.getElementById('fwReinfPct')) {
    const pct = fw.reinforcement_pct !== undefined ? fw.reinforcement_pct : 10;
    document.getElementById('fwReinfPct').value = pct;
    document.getElementById('valFwReinfPct').innerText = `${pct}%`;
  }
  if (document.getElementById('fwWallMm')) document.getElementById('fwWallMm').value = fw.wall_mm ?? 2.4;
  if (document.getElementById('chkFwAutoWall')) document.getElementById('chkFwAutoWall').checked = fw.auto_wall_thickness !== false;
  if (document.getElementById('fwDimensionRef')) document.getElementById('fwDimensionRef').value = fw.dimension_reference || 'outer';
  if (document.getElementById('fwPourAxis')) document.getElementById('fwPourAxis').value = fw.pour_axis || '+z';
  if (document.getElementById('fwPourPortMm')) document.getElementById('fwPourPortMm').value = fw.pour_port_mm ?? 14;
  if (document.getElementById('chkFwFunnel')) document.getElementById('chkFwFunnel').checked = fw.add_pour_funnel !== false;
  if (document.getElementById('fwVentMm')) document.getElementById('fwVentMm').value = fw.vent_hole_mm ?? 4;
  if (document.getElementById('fwNumVents')) document.getElementById('fwNumVents').value = fw.num_vents ?? 2;
  if (document.getElementById('chkFwInternalTies')) document.getElementById('chkFwInternalTies').checked = !!fw.internal_ties;
  if (document.getElementById('chkFwInnerGrip')) document.getElementById('chkFwInnerGrip').checked = fw.inner_grip !== false;
  if (document.getElementById('chkFwRebarChannels')) document.getElementById('chkFwRebarChannels').checked = !!fw.rebar_channels;
  if (document.getElementById('fwRebarDiaMm')) document.getElementById('fwRebarDiaMm').value = fw.rebar_diameter_mm ?? 6;
  if (document.getElementById('chkFwCompositeFem')) document.getElementById('chkFwCompositeFem').checked = fw.use_composite_in_fem !== false;
  if (document.getElementById('fwMoldStyle')) document.getElementById('fwMoldStyle').value = fw.mold_style || 'contoured';
  if (document.getElementById('fwMoldWallMm')) document.getElementById('fwMoldWallMm').value = fw.mold_wall_mm ?? 8;
  if (document.getElementById('fwPartingClearance')) document.getElementById('fwPartingClearance').value = fw.parting_clearance_mm ?? 0.25;
  if (document.getElementById('fwTargetMoldPieces')) document.getElementById('fwTargetMoldPieces').value = fw.target_mold_pieces ?? '';
  if (document.getElementById('fwMoldDraftDeg')) document.getElementById('fwMoldDraftDeg').value = fw.mold_draft_deg ?? 1.5;
  if (document.getElementById('fwCollarTaperDeg')) document.getElementById('fwCollarTaperDeg').value = fw.modular_collar_taper_deg ?? 6.0;
  if (document.getElementById('chkFwModularCorePlugs')) document.getElementById('chkFwModularCorePlugs').checked = fw.modular_core_plugs !== false;
  if (document.getElementById('chkFwModularCollar')) document.getElementById('chkFwModularCollar').checked = fw.modular_collar !== false;
  if (document.getElementById('chkFwModularLocks')) document.getElementById('chkFwModularLocks').checked = fw.modular_locks !== false;
  if (document.getElementById('chkFwModularTongue')) document.getElementById('chkFwModularTongue').checked = fw.modular_tongue !== false;
  if (typeof window.onFormworkChanged === 'function') window.onFormworkChanged(false);

  renderSizes(spec);

  const isEn = window.currentLang === 'en';
  const provBadge = document.getElementById('providerBadge');
  if (provBadge) {
    provBadge.innerText = originWords(data.last_provider);
    provBadge.title = provBadge.innerText;
  }
  renderAbout(data);

  renderEngineFallbackBadges(sm);
  const strength = renderStrength(data);
  document.getElementById('femVmStress').innerText = sm.max_von_mises_mpa !== undefined ? `≈ ${sm.max_von_mises_mpa} MPa` : '- MPa';
  document.getElementById('stressMaxLbl').innerText = `${sm.max_von_mises_mpa ?? '?'} MPa`;
  document.getElementById('femAllowable').innerText = sm.allowable_stress_mpa !== undefined ? `${sm.allowable_stress_mpa} MPa` : '- MPa';
  const dispSuffix = (loads.model_scale && loads.model_scale > 1) ? ` (1:${loads.model_scale})` : '';
  const dispEl = document.getElementById('femDisp');
  if (dispEl) {
    dispEl.innerText = sm.max_displacement_mm !== undefined ? `≈ ${sm.max_displacement_mm} mm${dispSuffix}` : '- mm';
    if (sm.disp_scale_note || (loads.model_scale && loads.model_scale > 1)) {
      dispEl.title = sm.disp_scale_note || `Przemieszczenie w skali obliczeniowej 1:${loads.model_scale}`;
    }
    // the finished-body check is finer than the optimiser estimate: never show two different deflections
    const bend = sm.final_check && !sm.final_check.error && sm.final_check.deflection;
    if (bend && Number.isFinite(Number(bend.max_mm))) {
      dispEl.innerText = `${Number(bend.max_mm)} mm`;
      dispEl.title = window.currentLang === 'en'
        ? `Finished body, real size. Optimiser estimate: ${sm.max_displacement_mm ?? '-'} mm`
        : `Gotowa bryła, wymiar rzeczywisty. Szacunek optymalizacji: ${sm.max_displacement_mm ?? '-'} mm`;
    }
  }
  document.getElementById('femCompliance').innerText = sm.compliance_mJ !== undefined ? `≈ ${sm.compliance_mJ} mJ` : '- mJ';
  const eigenEl = document.getElementById('femEigenfreq');
  if (eigenEl) {
    eigenEl.innerText = (sm.first_eigenfreq_hz !== undefined && sm.first_eigenfreq_hz !== null)
      ? `≈ ${sm.first_eigenfreq_hz} Hz`
      : '- Hz';
  }
  const buckEl = document.getElementById('femBuckling');
  if (buckEl) {
    const buckVal = sm.buckling_load_factor;
    if (buckVal !== undefined && buckVal !== null) {
      buckEl.innerText = `≈ ${buckVal}×`;
      buckEl.style.color = (sm.stability_ok === false || Number(buckVal) < 1.25) ? 'var(--warn-text)' : 'var(--ok-text)';
    } else {
      buckEl.innerText = '-';
      buckEl.style.color = 'var(--text)';
    }
  }
  renderFinalCheck(sm);
  renderNotices(data.notices);
  document.getElementById('sFemGrid').innerText = (sm.fem_grid || []).join('×') || '-';
  document.getElementById('sFemIter').innerText = sm.fem_iterations ?? '-';
  const voxSuffix = sm.voxel_size_mm ? ` (${sm.voxel_size_mm} mm)` : '';
  document.getElementById('sGrid').innerText = ((sm.grid_resolution || []).join('×') || '-') + voxSuffix;
  document.getElementById('sFaces').innerText = (sm.faces || 0).toLocaleString();
  document.getElementById('sTime').innerText = sm.compute_time_sec !== undefined ? `${sm.compute_time_sec} s` : '-';

  const gcBox = document.getElementById('groundContactBox');
  if (gcBox) {
    const gcs = Array.isArray(sm.ground_contacts) ? sm.ground_contacts : [];
    if (gcs.length > 0) {
      gcBox.style.display = 'block';
      const bal = sm.ground_load_balance_pct ?? 0;
      document.getElementById('gcBalanceBadge').innerText = sm.ground_uplift_detected ? `${isEn ? '⚠ Lifts off!' : '⚠ Odrywanie!'}` : `${isEn ? 'Balance' : 'Balans'}: ${bal}%`;
      document.getElementById('gcBalanceBadge').style.color = sm.ground_uplift_detected ? 'var(--err-text)' : 'var(--ok-text)';
      document.getElementById('gcSummaryLine').innerHTML =
        `Pole: <strong>${sm.ground_contact_area_cm2 ?? '-'} cm²</strong> (${sm.ground_contact_area_mm2 ?? '-'} mm²) | ` +
        `Siła: <strong>${sm.ground_total_force_n ?? '-'} N</strong> | ` +
        `Max docisk: <strong>${sm.ground_max_pressure_mpa ?? '-'} MPa</strong>` +
        `<br/>Ciężar własny: <strong>${sm.self_weight_force_n ?? '-'} N</strong> (${sm.self_weight_mass_kg ?? '-'} kg) | ` +
        `Użytkowy: <strong>${sm.live_load_force_n ?? '-'} N</strong> (${sm.live_load_mass_kg ?? '-'} kg)` +
        (sm.ground_max_coplanar_gap_mm > 0.1 ? ` | ⚠ Luz: ${sm.ground_max_coplanar_gap_mm} mm` : '');
      const gcList = document.getElementById('gcList');
      gcList.innerHTML = gcs.map(c => {
        const share = Number(c.load_share_pct || 0);
        const barW = Math.max(2, Math.min(100, share));
        return `<div style="background:var(--card-elevated); border:1px solid var(--border-soft); border-radius:6px; padding:4px 6px; color:var(--text);">
          <div style="display:flex; justify-content:space-between;">
            <span style="color:var(--text); font-weight:600;">${escapeHtml(c.name)}</span>
            <span style="color:var(--blue); font-weight:600;">${c.normal_force_n} N (${share.toFixed(1)}%)</span>
          </div>
          <div style="height:4px; background:var(--border-soft); border-radius:2px; margin:3px 0;">
            <div style="width:${barW}%; height:100%; background:var(--blue); border-radius:2px;"></div>
          </div>
          <div style="display:flex; justify-content:space-between; color:var(--muted); font-size:0.67rem;">
            <span>Pole: ${c.contact_area_mm2} mm²</span>
            <span>Docisk: ${c.bearing_pressure_mpa} | σ_k: ${c.contact_stress_mpa ?? c.bearing_pressure_mpa} MPa</span>
          </div>
        </div>`;
      }).join('');
    } else {
      gcBox.style.display = 'none';
    }
  }

  const gaBox = document.getElementById('geneticReportBox');
  if (gaBox) {
    const gr = sm.genetic_report;
    if (gr && typeof gr === 'object' && (gr.best_fitness !== undefined || Array.isArray(gr.pareto_front))) {
      const imp = Number(gr.improvement_pct || 0);
      const impStr = (imp >= 0 ? '+' : '') + imp.toFixed(1) + '%';
      const elapsed = Number(gr.elapsed_sec ?? gr.elapsed_s ?? 0);
      const paretoFront = Array.isArray(gr.pareto_front) ? gr.pareto_front : [];
      const nichesFilled = gr.map_elites_niches_filled ?? 0;
      const paretoHtml = paretoFront.length > 0
        ? `<div class="genetic-report-row" style="margin-top:2px;">` +
          `<span>${isEn ? 'NSGA-II Pareto front' : 'Front NSGA-II Pareto'}: <strong>${paretoFront.length}</strong></span>` +
          `<span>MAP-Elites: <strong>${nichesFilled} ${isEn ? 'niches' : 'nisz'}</strong></span></div>` +
          `<div id="geneticParetoChart" class="pareto-chart-wrap pareto-chart-mini"></div>` +
          `<div class="pareto-list">${paretoFront.slice(0, 4).map(p =>
            `<div class="pareto-item">` +
            `<span><strong>${escapeHtml(p.optimizer_method || '-')}</strong> • ${escapeHtml(p.bio_pattern || '-')}</span>` +
            `<span>SF=${escapeHtml(p.safety_factor ?? '-')} • VF=${escapeHtml(p.vf_used ?? '-')} • F=${escapeHtml(p.fitness ?? '-')}</span>` +
            `</div>`
          ).join('')}</div>`
        : (nichesFilled > 0
          ? `<div class="genetic-report-row"><span>MAP-Elites:</span><span><strong>${nichesFilled} ${isEn ? 'niches' : 'nisz'}</strong></span></div>`
          : '');
      gaBox.style.display = 'flex';
      gaBox.innerHTML =
        `<div style="display:flex; justify-content:space-between; align-items:center;">` +
        `<strong style="color:var(--ok-text);">🧬 Ewolucja Genetyczna (GA + SGLD • NSGA-II)</strong>` +
        `<span style="color:var(--accent); font-weight:700;">${escapeHtml(impStr)} vs bazy</span></div>` +
        `<div class="genetic-report-row"><span>Najlepszy fitness: <strong>${Number(gr.best_fitness ?? 0).toFixed(2)}</strong> (baza ${Number(gr.baseline_fitness || 0).toFixed(2)})</span><span>${gr.generations ?? '-'} pok. × ${gr.population_size ?? '-'} os.</span></div>` +
        `<div class="genetic-report-row"><span>Zwycięzca: <strong>${escapeHtml(gr.winner_method || '-')}</strong> • ${escapeHtml(gr.winner_bio_pattern || '-')}</span><span>${elapsed.toFixed(1)} s</span></div>` +
        paretoHtml;
      if (paretoFront.length > 0 && typeof renderParetoSvgChart === 'function') {
        const targetSf = Number(sm.target_safety_factor ?? currentState?.spec?.bionic?.target_safety_factor ?? document.getElementById('rngSafetyFactor')?.value ?? 2.0);
        renderParetoSvgChart(document.getElementById('geneticParetoChart'), paretoFront, targetSf, { mini: true, sourceKey: 'mini' });
      }
    } else {
      gaBox.style.display = 'none';
    }
  }

  const vascBox = document.getElementById('vascularReportBox');
  if (vascBox) {
    const vr = sm.vascular_report || sm.vascular_summary;
    if (vr && typeof vr === 'object' && vr.enabled !== false) {
      vascBox.style.display = 'flex';
      const trunkR = vr.trunk_radius_mm ?? '-';
      const branchR = vr.branch_radius_mm ?? '-';
      const branches = vr.branch_count ?? '-';
      const volCm3 = vr.channel_volume_cm3 ?? '-';
      const ratio = vr.murray_ratio ?? 0.7937;
      vascBox.innerHTML =
        `<div style="display:flex; justify-content:space-between; align-items:center;">` +
        `<strong style="color:var(--info-text);">🩸 ${isEn ? "Murray's Law Vascular Network" : 'Sieć Naczyniowa Prawa Murraya'}</strong>` +
        `<span style="color:var(--accent); font-weight:700;">r₁/r₀ = ${escapeHtml(ratio)}</span></div>` +
        `<div class="genetic-report-row"><span>${isEn ? 'Trunk / branch r' : 'Promień pień / odn.'}: <strong>${escapeHtml(trunkR)} → ${escapeHtml(branchR)} mm</strong></span><span>${escapeHtml(branches)} ${isEn ? 'branches' : 'gałęzi'}</span></div>` +
        `<div class="genetic-report-row"><span>${isEn ? 'Carved volume' : 'Objętość kanałów'}: <strong>${escapeHtml(volCm3)} cm³</strong></span><span>${isEn ? 'Ports' : 'Porty'}: <strong>${escapeHtml(vr.port_count ?? '-')}</strong></span></div>`;
    } else {
      vascBox.style.display = 'none';
    }
  }

  renderFormworkReportCard(sm.formwork_report);

  const wtPill = document.getElementById('watertightBadge');
  if (wtPill) {
    wtPill.innerText = pr.volume_cm3
      ? (pr.is_watertight ? (isEn ? 'Closed mesh' : 'Siatka szczelna') : (isEn ? 'Check Mesh' : 'Sprawdź Siatkę'))
      : (isEn ? 'Pending' : 'Oczekuje');
  }
  document.getElementById('mRedBlock').innerText = pr.mass_reduction_vs_envelope_pct !== undefined ? `-${pr.mass_reduction_vs_envelope_pct}%` : '-';
  document.getElementById('mSelectedMass').innerText = pr.selected_mass_g !== undefined ? `${pr.selected_mass_g} g` : '- g';
  document.getElementById('mSelectedMatLbl').innerText = `Masa (${(pr.selected_material || {}).name || spec.material})`;
  document.getElementById('mVolume').innerText = pr.volume_cm3 !== undefined ? `${pr.volume_cm3} cm³` : '- cm³';
  document.getElementById('mCost').innerText = `${pr.selected_cost_pln ?? '-'} ${window.currentLang === 'en' ? 'PLN' : 'zł'}`;
  document.getElementById('mOrient').innerText = pr.best_orientation || '-';
  document.getElementById('mOverhang').innerText = pr.best_orientation_overhang_pct !== undefined ? `${pr.best_orientation_overhang_pct}%` : '-';
  document.getElementById('mSupports').innerText = pr.supports_needed || '-';
  const ptMin = pr.estimated_print_time_min;
  const pName = pr.printer_profile?.name || '';
  document.getElementById('mPrintTime').innerText =
    ptMin !== undefined ? `~${ptMin >= 60 ? Math.floor(ptMin/60) + ' h ' + (ptMin%60) + ' min' : ptMin + ' min'}${pName ? ' (' + pName + ')' : ''}` : '-';
  const dfamEnforced = pr.dfam_enforced !== false;
  const wallEl = document.getElementById('mWallAudit');
  if (wallEl) {
    const wa = pr.wall_audit || {};
    const isEn = window.currentLang === 'en';
    if (wa.measured_min_wall_mm !== undefined) {
      wallEl.innerText = isEn
        ? `min ${wa.measured_min_wall_mm} mm / target ${wa.min_wall_target_mm} mm (Ø${wa.nozzle_mm} mm, thin ${wa.thin_wall_pct}%) • ${wa.status_label || ''}`
        : `min ${wa.measured_min_wall_mm} mm / cel ${wa.min_wall_target_mm} mm (Ø${wa.nozzle_mm} mm, cienkie ${wa.thin_wall_pct}%) • ${wa.status_label || ''}`;
      wallEl.style.color = wa.wall_thickness_ok
        ? 'var(--ok-text)'
        : (!dfamEnforced ? 'var(--muted)' : ((wa.thin_wall_pct || 0) > 25 ? 'var(--err-text)' : 'var(--warn-text)'));
      wallEl.title = wa.recommendation || '';
    } else {
      wallEl.innerText = '-';
      wallEl.style.color = 'var(--muted)';
    }
  }
  const percEl = document.getElementById('mPercolationAudit');
  if (percEl) {
    const pa = pr.percolation_audit || {};
    const isEn = window.currentLang === 'en';
    if (pa.status_label) {
      percEl.innerText = isEn
        ? (pa.void_percolating ? `Open percolation (0 trapped pockets)` : `${pa.trapped_pocket_count} trapped pocket(s), ${pa.trapped_void_volume_cm3} cm³ • ${pa.drain_ok ? 'OK (FDM)' : (dfamEnforced ? 'Blocked drain!' : 'Info (conceptual)')}`)
        : pa.status_label;
      percEl.style.color = (!pa.drain_ok)
        ? (dfamEnforced ? 'var(--err-text)' : 'var(--muted)')
        : (pa.void_percolating ? 'var(--ok-text)' : 'var(--warn-text)');
      percEl.title = pa.recommendation || '';
    } else {
      percEl.innerText = '-';
      percEl.style.color = 'var(--muted)';
      percEl.title = '';
    }
  }

  const femAiAlert = (
    strength.tone === 'bad'
    || sm.stability_ok === false
    || (sm.buckling_load_factor !== undefined && sm.buckling_load_factor !== null && Number(sm.buckling_load_factor) < 1.25)
  );
  document.getElementById('btnDiagnoseFemAI')?.classList.toggle('btn-ai-alert', Boolean(femAiAlert));

  const waAlert = pr.wall_audit || {};
  const paAlert = pr.percolation_audit || {};
  const dfamAiAlert = Boolean(
    dfamEnforced && (
      waAlert.wall_thickness_ok === false
      || paAlert.drain_ok === false
    )
  );
  document.getElementById('btnDiagnoseDfamAI')?.classList.toggle('btn-ai-alert', Boolean(dfamAiAlert));

  const massDiv = document.getElementById('massList');
  massDiv.innerHTML = Object.entries(pr.mass_estimates_g || {})
    .map(([matName, grams]) => `<div style="display:flex; justify-content:space-between;"><span>${escapeHtml(matName)}:</span><strong>${grams} g</strong></div>`)
    .join('');

  renderZonesList(spec);

  updateStepperUI(data);
  if (typeof manufacturingCtrl !== 'undefined' && manufacturingCtrl) {
    manufacturingCtrl.syncFromSpec(spec, data);
  }
  if (typeof window.syncMaterialUnifiedUI === 'function') {
    window.syncMaterialUnifiedUI();
  }
  if (typeof window.refreshActiveFemMaterialBanner === 'function') {
    window.refreshActiveFemMaterialBanner(data);
  }
  if (typeof window.syncBionicCorticalPrintNote === 'function') {
    window.syncBionicCorticalPrintNote();
  }
  if (typeof window.refreshAllMultiSelectLabels === 'function') {
    window.refreshAllMultiSelectLabels();
  }
  renderCoreEfficiencyUI(sm);
  syncBedUI(spec, data.bed_fit, data.split_report, pr);
  syncRealityCalibrationStatus(data, spec);
  renderPresetCatalog(data);
  updateConceptMorphSummary(spec);
  if (typeof projectMgr !== 'undefined' && projectMgr) {
    projectMgr.syncFromState(data);
  }
  if (typeof historyMgr !== 'undefined' && historyMgr && !historyMgr.isRestoring()) {
    historyMgr.push(spec);
  }
  syncSplitView(data);
  loadActiveView(data, refitCamera);
  splitView.draw();
  externalBody.sync(data);
  if (typeof morphoLab !== 'undefined' && morphoLab) {
    morphoLab.syncFromState(data);
    syncGrowthTimelineBarUI(morphoLab.isGrowthVisible());
  }
  if (typeof updateCinemaHud === 'function') {
    updateCinemaHud();
  }
  if (typeof promptDirector !== 'undefined' && promptDirector) {
    promptDirector.syncFromState(data);
  }

  // Sync references from server
  if (data.references && Array.isArray(data.references)) {
    for (const r of data.references) {
      uploadedRefsMap.set(r.id, r);
    }
    renderRecentReferences(data.references);
  }

  // Sync AI last history
  if (data.ai_last_history && Array.isArray(data.ai_last_history) && data.ai_last_history.length > 0) {
    const jobPanel = document.getElementById('aiJobPanel');
    if (jobPanel) jobPanel.style.display = 'flex';
    renderHistoryList(data.ai_last_history);
    const last = data.ai_last_history[data.ai_last_history.length - 1];
    const stepEl = document.getElementById('aiJobStep');
    if (stepEl) stepEl.innerText = `Ostatnia iteracja #${last.iteration} (ocena ${last.score_0_10 ?? '-'}/10)`;
    const iterCountEl = document.getElementById('aiJobIterCount');
    if (iterCountEl) iterCountEl.innerText = `${data.ai_last_history.length} iter.`;
    const progEl = document.getElementById('aiJobProgressBar');
    if (progEl) progEl.style.width = '100%';
    const statusPill = document.getElementById('aiJobStatusPill');
    if (statusPill) statusPill.innerText = 'Zsynchronizowano';
  }
}

/** This screen sends the whole project, so it says which one it was made from: a newer one in the program is not written over (409). */
const updateSpecUrl = () => `/api/update_spec${currentState?.project_mark ? `?seen=${encodeURIComponent(currentState.project_mark)}` : ''}`;
async function showNewestState() {
  const res = await apiFetch('/api/state');
  if (res.ok) applyStateToUI(await res.json(), false);
}

async function postJson(url, payload, fallbackErr, options = {}) {
  const controller = new AbortController();
  window.activeFetchController = controller;
  try {
    const res = await apiFetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: payload !== undefined ? JSON.stringify(payload) : undefined,
      signal: controller.signal,
    });
    if (!res.ok) {
      const rawText = await res.text();
      let parsed = null;
      try { parsed = JSON.parse(rawText); } catch (_e) {}
      const detail = parsed && parsed.detail !== undefined ? parsed.detail : rawText;
      const msg = (detail && typeof detail === 'object')
        ? (detail.message || (window.currentLang === 'en' ? detail.en : detail.pl) || JSON.stringify(detail))
        : String(detail || `HTTP ${res.status}`);
      const errObj = new Error(msg);
      errObj.status = res.status;
      errObj.detail = detail;
      if (!options?.silent) {
        alert(`${fallbackErr}: ${msg}`);
      }
      throw errObj;
    }
    return await res.json();
  } catch (e) {
    if (e && e.name === 'AbortError') {
      window.logActivity(window.currentLang === 'en' ? 'Request cancelled' : 'Przerwano żądanie', 'cancelled');
    }
    throw e;
  } finally {
    if (window.activeFetchController === controller) {
      window.activeFetchController = null;
    }
  }
}

function getSelectedModelName() {
  const custom = document.getElementById('aiCustomModelInput')?.value?.trim();
  if (custom) return custom;
  return document.getElementById('aiModelSelect')?.value || document.getElementById('ollamaModelSelect')?.value || '';
}

function getSelectedEffort() {
  const effWrap = document.getElementById('aiEffortWrap');
  const effSel = document.getElementById('aiEffortSelect');
  if (effWrap && effWrap.style.display !== 'none' && effSel && effSel.value) {
    return effSel.value;
  }
  return undefined;
}

function getSelectedCriticSpec() {
  const cVal = document.getElementById('aiCriticSelect')?.value;
  if (!cVal || cVal === 'same') {
    return { critic_provider: undefined, critic_model: undefined };
  }
  if (cVal === 'custom') {
    const raw = (document.getElementById('aiCustomCriticInput')?.value || '').trim();
    if (!raw) return { critic_provider: undefined, critic_model: undefined };
    if (raw.includes('::')) {
      const [cp, cm] = raw.split('::');
      return { critic_provider: cp.trim() || undefined, critic_model: cm.trim() || undefined };
    }
    return {
      critic_provider: document.getElementById('aiProviderSelect')?.value || undefined,
      critic_model: raw,
    };
  }
  const parts = cVal.split('::');
  const cp = parts[0] || undefined;
  const cmRaw = parts[1] || '';
  return {
    critic_provider: cp,
    critic_model: (cmRaw && cmRaw !== 'default') ? cmRaw : undefined,
  };
}

function syncCriticSelectFromStatus(aiStatus) {
  const cSel = document.getElementById('aiCriticSelect');
  if (!cSel || !aiStatus || !Array.isArray(aiStatus.providers)) return;
  const providers = aiStatus.providers;
  const sig = JSON.stringify(
    providers.map(p => [
      p.id,
      Boolean(p.available),
      (p.models || []).map(m => (typeof m === 'object' ? `${m.id}:${m.label || ''}` : m)),
    ])
  );
  if (cSel.dataset.criticSig === sig) return;
  cSel.dataset.criticSig = sig;
  const prevVal = cSel.value || 'same';
  cSel.innerHTML = '';

  const sameOpt = document.createElement('option');
  sameOpt.value = 'same';
  sameOpt.textContent = 'Ten sam model co Budowniczy / Automatyczny';
  cSel.appendChild(sameOpt);

  const agProv = providers.find(p => p.id === 'antigravity_mcp');
  const agGroup = document.createElement('optgroup');
  agGroup.label = `${agProv?.available ? '🟢' : '⚠️'} Antigravity (Subagenty & Modele MCP)`;
  const agSubagents = [
    ['antigravity_mcp::pro', 'Krytyk: Antigravity Subagent Pro [Aktywny subagent IDE]'],
    ['antigravity_mcp::flash', 'Krytyk: Antigravity Subagent Flash [Aktywny subagent IDE]'],
    ['antigravity_mcp::flash_lite', 'Krytyk: Antigravity Subagent Flash-Lite [Aktywny subagent IDE]'],
    ['antigravity_mcp::inherit', 'Krytyk: Antigravity Aktywny Model (Inherit) [Aktywny subagent IDE]'],
  ];
  for (const [val, lbl] of agSubagents) {
    const o = document.createElement('option');
    o.value = val;
    o.textContent = lbl;
    agGroup.appendChild(o);
  }
  const agDirect = Boolean(agProv?.direct_cli_available);
  for (const m of (agProv?.models || [])) {
    const mId = typeof m === 'object' ? m.id : m;
    if (!mId || mId === 'auto_hybrid') continue;
    const mLbl = typeof m === 'object' ? (m.label || mId) : mId;
    const tag = agDirect ? '[CLI/SDK aktywne]' : '[Wskazówka IDE]';
    const o = document.createElement('option');
    o.value = `antigravity_mcp::${mId}`;
    o.textContent = `Krytyk: ${mLbl} ${tag}`;
    agGroup.appendChild(o);
  }
  cSel.appendChild(agGroup);

  const orderedIds = ['claude_cli', 'codex_cli', 'grok_bridge', 'grok_api', 'claude_api', 'gemini_api', 'gemini_cli', 'openai_api', 'ollama_local', 'heuristic_bionic'];
  const groupLabels = {
    claude_cli: 'Anthropic Claude (CLI)',
    codex_cli: 'OpenAI Codex (CLI — Abonament)',
    grok_bridge: 'Grok Bot — SuperGrok (Most)',
    grok_api: 'SuperGrok / xAI (API)',
    claude_api: 'Anthropic Claude (API)',
    gemini_api: 'Google Gemini (API)',
    gemini_cli: 'Google Gemini (CLI)',
    openai_api: 'OpenAI (API)',
    ollama_local: 'Lokalny Ollama (GPU / Offline)',
    heuristic_bionic: 'Heurystyka Bioniczna & MES (Offline)',
  };
  for (const pid of orderedIds) {
    const prov = providers.find(p => p.id === pid);
    if (!prov) continue;
    if (pid === 'gemini_cli' && !prov.available) continue;
    const grp = document.createElement('optgroup');
    const badgeTxt = prov.execution_badge ? ` — ${prov.execution_badge}` : '';
    grp.label = `${prov.available ? '🟢' : '🔒'} ${groupLabels[pid] || prov.name}${badgeTxt}`;
    if (pid === 'ollama_local') {
      const defO = document.createElement('option');
      defO.value = 'ollama_local::default';
      defO.textContent = `Krytyk: Ollama Domyślny (${prov.default_model || 'brak lokalnych modeli'})`;
      grp.appendChild(defO);
    }
    for (const m of (prov.models || [])) {
      const mId = typeof m === 'object' ? m.id : m;
      const mLbl = typeof m === 'object' ? (m.label || mId) : mId;
      const mBadge = prov.available ? '' : ` [${prov.execution_badge || 'Niedostępny'}]`;
      const o = document.createElement('option');
      o.value = `${pid}::${mId}`;
      o.textContent = `Krytyk: ${mLbl}${mBadge}`;
      grp.appendChild(o);
    }
    cSel.appendChild(grp);
  }

  const customOpt = document.createElement('option');
  customOpt.value = 'custom';
  customOpt.textContent = '✏️ Własny provider::model Krytyka...';
  cSel.appendChild(customOpt);

  const validVals = new Set(Array.from(cSel.options).map(o => o.value));
  cSel.value = validVals.has(prevVal) ? prevVal : 'same';
  window.onCriticSelectChange();
}

window.onCriticSelectChange = () => {
  const cSel = document.getElementById('aiCriticSelect');
  const customInp = document.getElementById('aiCustomCriticInput');
  const criticNote = document.getElementById('aiCriticNote');
  if (!cSel || !customInp) return;
  customInp.style.display = (cSel.value === 'custom') ? 'block' : 'none';
  if (!criticNote) return;

  const cVal = cSel.value || 'same';
  if (cVal === 'same' || cVal === 'custom') {
    criticNote.style.display = 'none';
    return;
  }
  const isEn = window.currentLang === 'en';
  const [cp, cm] = cVal.split('::');
  const prov = currentAiStatus?.providers?.find(x => x.id === cp);
  if (cp === 'antigravity_mcp') {
    if (!prov?.direct_cli_available && !['pro', 'flash', 'flash_lite', 'inherit'].includes(cm)) {
      criticNote.style.display = 'block';
      criticNote.innerHTML = isEn
        ? `ℹ️ <strong>IDE Critic Hint:</strong> <code>${escapeHtml(cm)}</code> is saved to <code>active_task.json</code>. If it is not the active main model in Antigravity IDE, the review will be run by the active IDE model or <code>pro</code>/<code>flash</code> subagent.`
        : `ℹ️ <strong>Wskazówka IDE dla Krytyka:</strong> <code>${escapeHtml(cm)}</code> zostanie zapisany do <code>active_task.json</code>. Jeśli nie jest wybrany jako model główny w Antigravity IDE, recenzję wykona aktywny model IDE lub podagent <code>pro</code>/<code>flash</code>.`;
      return;
    }
    criticNote.style.display = 'none';
    return;
  }
  if (prov && !prov.available) {
    const keyHint = prov.api_key_env
      ? (isEn ? ` (requires env var <code>${escapeHtml(prov.api_key_env)}</code>)` : ` (wymaga zmiennej <code>${escapeHtml(prov.api_key_env)}</code>)`)
      : '';
    criticNote.style.display = 'block';
    criticNote.innerHTML = isEn
      ? `⚠️ <strong>${escapeHtml(prov.execution_badge || 'Unavailable')}</strong>${keyHint} — this Critic has no active key/CLI on the server; the loop will fall back to an available engine or manual mode.`
      : `⚠️ <strong>${escapeHtml(prov.execution_badge || 'Niedostępny')}</strong>${keyHint} — ten Krytyk nie ma aktywnego klucza/CLI w środowisku serwera; w pętli nastąpi fallback do dostępnego silnika lub trybu ręcznego.`;
    return;
  }
  criticNote.style.display = 'none';
};

window.updateProviderModelNote = (p, selectedModelId) => {
  const noteEl = document.getElementById('aiProviderNote');
  if (!noteEl || !p) return;
  const isEn = window.currentLang === 'en';
  const models = p.models || [];
  const mObj = models.find(m => (typeof m === 'object' ? m.id : m) === selectedModelId);
  const execScope = (mObj && typeof mObj === 'object') ? mObj.execution_scope : undefined;

  if (p.id === 'antigravity_mcp') {
    const mcpPill = typeof formatMcpPillHtml === 'function' ? formatMcpPillHtml(window.latestMcpStatus) : '';
    let hintLine = '';
    if (!p.direct_cli_available && execScope === 'ide_hint' && selectedModelId) {
      hintLine = isEn
        ? `<div style="margin-top:4px; font-size:0.68rem; color:var(--muted);">ℹ️ Preference <code>${escapeHtml(selectedModelId)}</code> is saved to the task; execution uses the active Antigravity IDE model &amp; subagents.</div>`
        : `<div style="margin-top:4px; font-size:0.68rem; color:var(--muted);">ℹ️ Preferencja <code>${escapeHtml(selectedModelId)}</code> trafi do zadania; wykona je aktywny model w Antigravity IDE i podagenty.</div>`;
    }
    noteEl.style.display = 'block';
    noteEl.innerHTML = isEn
      ? `<div style="display:flex; justify-content:space-between; align-items:center; gap:6px; flex-wrap:wrap;">` +
        `<span><strong>Antigravity MCP</strong> — click <em>Send New / Refine</em>, then paste the copied command in Antigravity chat.</span>` +
        `${mcpPill}</div>${hintLine}`
      : `<div style="display:flex; justify-content:space-between; align-items:center; gap:6px; flex-wrap:wrap;">` +
        `<span><strong>Antigravity MCP</strong> — kliknij <em>Wyślij Nowy / Korektę</em>, a następnie wklej skopiowane polecenie w czacie Antigravity.</span>` +
        `${mcpPill}</div>${hintLine}`;
    return;
  }

  if (p.execution_mode === 'missing_api_key' || !p.available) {
    const keyMsg = p.api_key_env
      ? (isEn
        ? `Missing environment variable <code>${escapeHtml(p.api_key_env)}</code> in server process.`
        : `Brak zmiennej środowiskowej <code>${escapeHtml(p.api_key_env)}</code> w procesie serwera.`)
      : (p.notes
        ? escapeHtml(p.notes)
        : (isEn ? `Engine is currently unavailable in server environment.` : `Silnik nie jest obecnie dostępny w środowisku serwera.`));
    const cfgLabel = isEn ? '⚙️ Configure CLI / API Keys' : '⚙️ Skonfiguruj CLI / Klucze';
    noteEl.style.display = 'block';
    noteEl.innerHTML =
      `<div style="display:flex; justify-content:space-between; align-items:center; gap:6px; flex-wrap:wrap;">` +
      `<span style="color:var(--warn-text);">⚠️ <strong>${escapeHtml(p.execution_badge || (isEn ? 'Unavailable' : 'Niedostępny'))}:</strong> ${keyMsg}</span>` +
      `<button type="button" class="btn btn-sm" onclick="openAiSettingsModal()">${cfgLabel}</button></div>`;
    return;
  }

  if (p.notes) {
    noteEl.style.display = 'block';
    noteEl.innerHTML = `✅ <strong>${escapeHtml(p.execution_badge || (isEn ? 'Active' : 'Aktywny'))}</strong> • 💡 ${escapeHtml(p.notes)}`;
  } else if (p.supports_vision) {
    noteEl.style.display = 'block';
    noteEl.innerHTML = isEn
      ? `✅ <strong>${escapeHtml(p.execution_badge || 'Active')}</strong> • 👁️ Engine supports reference photo &amp; view analysis (Vision).`
      : `✅ <strong>${escapeHtml(p.execution_badge || 'Aktywny')}</strong> • 👁️ Silnik wspiera analizę zdjęć i rzutów bionicznych (Vision).`;
  } else {
    noteEl.style.display = 'none';
  }
};

window.onProviderChange = () => {
  const pId = document.getElementById('aiProviderSelect')?.value;
  const p = currentAiStatus?.providers?.find(x => x.id === pId);
  const mSel = document.getElementById('aiModelSelect');
  const effSel = document.getElementById('aiEffortSelect');
  const effWrap = document.getElementById('aiEffortWrap');
  const customInput = document.getElementById('aiCustomModelInput');
  const ollamaSel = document.getElementById('ollamaModelSelect');
  const btnNew = document.getElementById('btnAiNew');
  const btnRefine = document.getElementById('btnAiRefine');

  if (!p) return;

  const prevModel = mSel ? mSel.value : '';
  if (mSel) mSel.innerHTML = '';
  if (ollamaSel) ollamaSel.innerHTML = '';
  const models = p.models || [];
  const validModelIds = new Set(models.map(m => (typeof m === 'object' ? m.id : m)));
  const desiredModel = (prevModel && validModelIds.has(prevModel)) ? prevModel : p.default_model;
  for (const m of models) {
    const mId = typeof m === 'object' ? m.id : m;
    const rawLabel = typeof m === 'object' ? (m.label || m.id) : m;
    const mScope = typeof m === 'object' ? m.execution_scope : undefined;
    let scopeTag = '';
    if (p.id === 'antigravity_mcp') {
      if (p.direct_cli_available) scopeTag = ' [CLI/SDK]';
      else if (mScope === 'ide_subagent') scopeTag = ' [Subagenty IDE]';
      else scopeTag = ' [Wskazówka IDE]';
    } else if (p.execution_mode === 'direct_api') {
      scopeTag = ' [Aktywne API]';
    } else if (p.execution_mode === 'missing_api_key') {
      scopeTag = ' [Brak klucza API]';
    } else if (p.execution_mode === 'direct_cli') {
      scopeTag = ' [CLI]';
    } else if (p.execution_mode === 'local_gpu') {
      scopeTag = ' [Lokalny GPU]';
    }
    const mLabel = `${rawLabel}${scopeTag}`;
    const opt = document.createElement('option');
    opt.value = mId;
    opt.textContent = mLabel;
    if (mId === desiredModel) {
      opt.selected = true;
    }
    if (mSel) mSel.appendChild(opt);

    if (ollamaSel) {
      const oOpt = document.createElement('option');
      oOpt.value = mId;
      oOpt.textContent = mLabel;
      if (mId === desiredModel) oOpt.selected = true;
      ollamaSel.appendChild(oOpt);
    }
  }
  if (mSel && !mSel.value && mSel.options.length > 0) {
    mSel.selectedIndex = 0;
  }

  const efforts = p.efforts || [];
  if (effSel) effSel.innerHTML = '';
  if (efforts.length > 0 && effWrap && effSel) {
    effWrap.style.display = 'block';
    for (const eff of efforts) {
      const opt = document.createElement('option');
      opt.value = eff;
      opt.textContent = eff.toUpperCase();
      if (eff === 'high' || (efforts.length === 1 && eff === efforts[0])) {
        opt.selected = true;
      }
      effSel.appendChild(opt);
    }
    if (!effSel.value && effSel.options.length > 0) {
      effSel.selectedIndex = Math.min(2, effSel.options.length - 1);
    }
  } else if (effWrap) {
    effWrap.style.display = 'none';
  }

  if (customInput) {
    if (p.supports_custom_model) {
      customInput.style.display = 'block';
    } else {
      customInput.style.display = 'none';
      customInput.value = '';
    }
  }

  window.updateProviderModelNote(p, mSel?.value || desiredModel);

  if (btnNew && btnRefine) {
    if (p.id === 'antigravity_mcp') {
      if (p.direct_cli_available) {
        btnNew.textContent = '🤖 Nowy Model (Antigravity)';
        btnRefine.textContent = '🔧 Zmień Obecny (Antigravity)';
      } else {
        btnNew.textContent = '🤖 Wyślij + Kopiuj (Nowy)';
        btnRefine.textContent = '🔧 Wyślij + Kopiuj (Korekta)';
      }
    } else {
      btnNew.textContent = '✨ Nowy Projekt AI';
      btnRefine.textContent = '🔧 Zmień Obecny';
    }
  }
  if (typeof window.syncQuickProviderSelect === 'function') window.syncQuickProviderSelect();
  if (typeof promptDirector !== 'undefined' && promptDirector && typeof promptDirector.refreshWizardMeta === 'function') {
    promptDirector.refreshWizardMeta();
  }
};

window.onModelChange = () => {
  const mSel = document.getElementById('aiModelSelect');
  const ollamaSel = document.getElementById('ollamaModelSelect');
  if (mSel && ollamaSel) {
    ollamaSel.value = mSel.value;
  }
  const pId = document.getElementById('aiProviderSelect')?.value;
  const p = currentAiStatus?.providers?.find(x => x.id === pId);
  if (p) window.updateProviderModelNote(p, mSel?.value || '');
};

window.onIterativeModeToggle = () => {
  const isChecked = document.getElementById('chkIterativeMode')?.checked;
  const wrap = document.getElementById('iterOptionsWrap');
  if (wrap) wrap.style.display = isChecked ? 'flex' : 'none';
};

async function uploadReferenceFile(file) {
  const formData = new FormData();
  formData.append('file', file);
  showLoading(`Wysyłanie referencji ${file.name}...`);
  try {
    const res = await apiFetch('/api/ai/upload_reference', {
      method: 'POST',
      body: formData,
    });
    if (!res.ok) {
      const err = await res.text();
      alert(`Błąd wysyłania referencji: ${err}`);
      return;
    }
    const item = await res.json();
    uploadedRefsMap.set(item.id, item);
    if (!selectedRefIds.includes(item.id)) {
      selectedRefIds.push(item.id);
    }
    renderSelectedRefThumbnails();
    renderRecentReferences();
  } catch (err) {
    alert(`Błąd uploadu: ${err.message}`);
  } finally {
    hideLoading();
  }
}

function renderSelectedRefThumbnails() {
  const wrap = document.getElementById('refThumbWrap');
  if (!wrap) return;
  if (typeof promptDirector !== 'undefined' && promptDirector && typeof promptDirector.refreshWizardMeta === 'function') {
    promptDirector.refreshWizardMeta();
  }
  if (!wrap.dataset.boundClick) {
    wrap.dataset.boundClick = '1';
    wrap.addEventListener('click', (e) => {
      const rmBtn = e.target.closest('[data-remove-ref]');
      if (rmBtn) {
        window.removeReference(rmBtn.dataset.removeRef);
        return;
      }
      const imgEl = e.target.closest('[data-lightbox-url]');
      if (imgEl && imgEl.dataset.lightboxUrl) {
        openPreviewLightbox(imgEl.dataset.lightboxUrl, imgEl.dataset.lightboxTitle || 'Referencja');
      }
    });
  }
  wrap.innerHTML = '';
  if (selectedRefIds.length === 0) return;

  selectedRefIds.forEach(id => {
    const item = uploadedRefsMap.get(id);
    if (!item) return;

    const chip = document.createElement('div');
    chip.style.cssText = 'background:var(--chip-bg); border:1px solid var(--chip-border); color:var(--text); border-radius:6px; padding:3px 6px; display:inline-flex; align-items:center; gap:6px; font-size:0.71rem;';

    let framesHtml = '';
    const frames = item.frame_urls || [];
    if (frames.length > 0) {
      const shown = frames.slice(0, 4);
      framesHtml = `<div style="display:flex; gap:2px;">` +
        shown.map(u => {
          const sUrl = safeUrl(u);
          return `<img src="${escapeHtml(sUrl)}" data-lightbox-url="${escapeHtml(sUrl)}" data-lightbox-title="${escapeHtml(item.filename || 'Referencja')}" style="width:26px; height:26px; object-fit:cover; border-radius:3px; cursor:pointer;" title="Powiększ klatkę" />`;
        }).join('') +
        `</div>`;
    }

    const typeBadge = item.media_type === 'video' ? '🎬' : '📷';
    const nameLabel = item.filename && item.filename.length > 14 ? item.filename.slice(0, 12) + '…' : (item.filename || 'plik');

    chip.innerHTML = `
      ${framesHtml}
      <span>${typeBadge} ${escapeHtml(nameLabel)}</span>
      <button style="background:none; border:none; color:#f87171; cursor:pointer; font-size:0.85rem; padding:0 2px;" title="Usuń" data-remove-ref="${escapeHtml(id)}">×</button>
    `;
    wrap.appendChild(chip);
  });
}

window.removeReference = (id) => {
  selectedRefIds = selectedRefIds.filter(x => x !== id);
  renderSelectedRefThumbnails();
  renderRecentReferences();
};

function renderRecentReferences(recentList) {
  const wrap = document.getElementById('recentRefsWrap');
  const listEl = document.getElementById('recentRefsList');
  if (!wrap || !listEl) return;
  const list = recentList || Array.from(uploadedRefsMap.values());
  const unattached = list.filter(r => !selectedRefIds.includes(r.id)).slice(0, 6);
  if (unattached.length === 0) {
    wrap.style.display = 'none';
    return;
  }
  wrap.style.display = 'block';
  listEl.innerHTML = '';
  unattached.forEach(r => {
    const pill = document.createElement('span');
    pill.className = 'chip';
    const thumbUrl = (r.frame_urls && r.frame_urls[0]) ? safeUrl(r.frame_urls[0]) : '';
    const thumb = thumbUrl ? `<img src="${escapeHtml(thumbUrl)}" style="width:14px; height:14px; border-radius:2px; vertical-align:middle; margin-right:3px;" />` : '';
    const name = r.filename && r.filename.length > 12 ? r.filename.slice(0, 10) + '…' : (r.filename || 'ref');
    pill.innerHTML = `${thumb}+ ${escapeHtml(name)}`;
    pill.onclick = () => {
      uploadedRefsMap.set(r.id, r);
      selectedRefIds.push(r.id);
      renderSelectedRefThumbnails();
      renderRecentReferences();
    };
    listEl.appendChild(pill);
  });
}

function initDropZoneAndPaste() {
  const dropZone = document.getElementById('refDropZone');
  const fileInput = document.getElementById('refFileInput');
  if (!dropZone || !fileInput) return;

  dropZone.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', async (e) => {
    const files = Array.from(e.target.files || []);
    for (const f of files) {
      await uploadReferenceFile(f);
    }
    fileInput.value = '';
  });

  dropZone.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropZone.classList.add('drag-over');
  });
  dropZone.addEventListener('dragleave', () => {
    dropZone.classList.remove('drag-over');
  });
  dropZone.addEventListener('drop', async (e) => {
    e.preventDefault();
    dropZone.classList.remove('drag-over');
    const files = Array.from(e.dataTransfer.files || []);
    for (const f of files) {
      await uploadReferenceFile(f);
    }
  });

  window.addEventListener('paste', async (e) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    for (const item of items) {
      if (item.kind === 'file') {
        const file = item.getAsFile();
        if (file && (file.type.startsWith('image/') || file.type.startsWith('video/'))) {
          e.preventDefault();
          await uploadReferenceFile(file);
        }
      }
    }
  });

  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (typeof window.closeAllHeaderMenus === 'function') window.closeAllHeaderMenus();
      if (document.body.classList.contains('cinema-mode') && typeof window.toggleCinemaMode === 'function') {
        window.toggleCinemaMode(false);
      }
      if (typeof window.closeOnboardingTour === 'function') window.closeOnboardingTour(false);
      if (typeof window.closeCopilotOmniBar === 'function') window.closeCopilotOmniBar();
      closePreviewLightbox();
      closeSubscriptionModal();
      closeVariantsModal();
      closeProjectsModal();
      externalBody.closeDialog();
      window.closeAiSettingsModal();
      window.closeAiIntegrationModal();
      window.closeChatImageModal();
      return;
    }

    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const tgt = e.target;
    const tag = tgt?.tagName ? tgt.tagName.toUpperCase() : '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || tgt?.isContentEditable) return;

    const modalOpen = Array.from(document.querySelectorAll('.modal-backdrop')).some(
      (m) => m.style.display === 'flex'
    );
    if (modalOpen) return;

    const key = (e.key || '').toLowerCase();
    if (key === 'f') {
      window.fitCameraToMesh?.();
    } else if (key === '0') {
      window.setCameraPreset?.('iso');
    } else if (key === '1') {
      window.setCameraPreset?.('front');
    } else if (key === '2') {
      window.setCameraPreset?.('side');
    } else if (key === '3') {
      window.setCameraPreset?.('top');
    } else if (key === 'w') {
      window.toggleWolffLines?.();
    } else if (key === 'g') {
      window.toggleGizmos3D?.();
    } else if (key === 't') {
      window.toggleGrowthTimeline?.();
    } else if (key === 'x') {
      window.toggleHalfCutaway?.();
    } else if (key === 'c') {
      window.toggleCinemaMode?.();
    } else if (e.code === 'Space' || e.key === ' ') {
      e.preventDefault();
      window.toggleShowcaseSpecimen?.();
    } else if (e.key === '[') {
      window.toggleSidebarPanel?.('left');
    } else if (e.key === ']') {
      window.toggleSidebarPanel?.('right');
    }
  });
}

window.openPreviewLightbox = (imgUrl, title = 'Rzut 4-widokowy 3D') => {
  const modal = document.getElementById('previewLightboxModal');
  const img = document.getElementById('previewLightboxImg');
  const titleEl = document.getElementById('previewLightboxTitle');
  if (!modal || !img) return;
  img.src = imgUrl;
  if (titleEl) titleEl.innerText = title;
  modal.style.display = 'flex';
};

window.closePreviewLightbox = () => {
  const modal = document.getElementById('previewLightboxModal');
  const img = document.getElementById('previewLightboxImg');
  if (modal) modal.style.display = 'none';
  if (img) img.src = '';
};

function renderHistoryList(history) {
  const listEl = document.getElementById('aiJobHistoryList');
  if (!listEl) return;
  if (!listEl.dataset.boundClick) {
    listEl.dataset.boundClick = '1';
    listEl.addEventListener('click', (e) => {
      const imgEl = e.target.closest('[data-lightbox-url]');
      if (imgEl && imgEl.dataset.lightboxUrl) {
        openPreviewLightbox(imgEl.dataset.lightboxUrl, imgEl.dataset.lightboxTitle || 'Podgląd');
      }
    });
  }
  listEl.innerHTML = '';
  if (!history || history.length === 0) return;

  history.forEach((rec) => {
    const score = rec.score_0_10 !== undefined ? Number(rec.score_0_10).toFixed(1) : '-';
    const scoreColor = rec.score_0_10 >= 7.5 ? '#10b981' : (rec.score_0_10 >= 5 ? '#f59e0b' : '#ef4444');
    const sf = rec.safety_factor !== undefined ? `${Number(rec.safety_factor).toFixed(2)}×` : '-';
    const comp = rec.connected_components ?? 1;
    const wt = rec.is_watertight ? 'TAK' : 'NIE';
    const wtColor = rec.is_watertight ? '#10b981' : '#ef4444';

    const card = document.createElement('div');
    card.className = 'history-card-item';

    let thumbHtml = '';
    const prevUrl = safeUrl(rec.preview_url);
    if (prevUrl) {
      const prevTitle = `Iteracja #${rec.iteration} (Ocena: ${score}/10)`;
      thumbHtml = `<img src="${escapeHtml(prevUrl)}" data-lightbox-url="${escapeHtml(prevUrl)}" data-lightbox-title="${escapeHtml(prevTitle)}" style="width:68px; height:50px; object-fit:cover; border-radius:4px; border:1px solid #334155; cursor:pointer;" title="Kliknij, aby powiększyć rzut 4-widokowy" />`;
    }

    let defectsHtml = '';
    if (rec.defects && rec.defects.length > 0) {
      defectsHtml = `<div style="color:var(--err-text); font-size:0.69rem;"><strong>Korekty:</strong> ${escapeHtml(rec.defects.slice(0, 2).join('; '))}</div>`;
    } else if (rec.strengths && rec.strengths.length > 0) {
      defectsHtml = `<div style="color:var(--ok-text); font-size:0.69rem;"><strong>Mocne strony:</strong> ${escapeHtml(rec.strengths.slice(0, 2).join('; '))}</div>`;
    }

    card.innerHTML = `
      <div style="display:flex; justify-content:space-between; align-items:center;">
        <span style="font-weight:700; color:var(--text);">Iteracja #${escapeHtml(rec.iteration)}</span>
        <span style="background:${scoreColor}22; color:${scoreColor}; border:1px solid ${scoreColor}44; padding:1px 6px; border-radius:4px; font-weight:700;">Ocena: ${escapeHtml(score)}/10</span>
      </div>
      <div style="display:flex; gap:8px; align-items:center;">
        ${thumbHtml}
        <div style="display:flex; flex-direction:column; gap:2px; flex:1;">
          <div style="color:var(--muted); font-size:0.70rem;">
            SF: <strong style="color:var(--text);">${escapeHtml(sf)}</strong> |
            WT: <strong style="color:${wtColor};">${wt}</strong> |
            Części: <strong style="color:var(--text);">${escapeHtml(comp)}</strong>
          </div>
          ${defectsHtml}
        </div>
      </div>
    `;
    listEl.appendChild(card);
  });
}

function renderJobState(job) {
  const jobPanel = document.getElementById('aiJobPanel');
  if (jobPanel) jobPanel.style.display = 'flex';
  const stepEl = document.getElementById('aiJobStep');
  if (stepEl) stepEl.innerText = job.step || '';
  const cur = job.current_iter || 0;
  const max = job.max_iterations || 3;
  const countEl = document.getElementById('aiJobIterCount');
  if (countEl) countEl.innerText = `${cur}/${max}`;
  const pct = Math.min(100, Math.round((cur / max) * 100));
  const progEl = document.getElementById('aiJobProgressBar');
  if (progEl) progEl.style.width = `${Math.max(5, pct)}%`;

  const pill = document.getElementById('aiJobStatusPill');
  if (pill) {
    if (job.status === 'completed') {
      pill.innerText = 'Ukończono';
      pill.style.background = 'rgba(16, 185, 129, 0.2)';
      pill.style.color = '#34d399';
    } else if (job.status === 'failed') {
      pill.innerText = 'Błąd';
      pill.style.background = 'rgba(239, 68, 68, 0.25)';
      pill.style.color = '#f87171';
    } else if (job.status === 'awaiting_antigravity') {
      pill.innerText = 'Antigravity MCP';
      pill.style.background = 'rgba(56, 189, 248, 0.25)';
      pill.style.color = '#38bdf8';
    } else {
      pill.innerText = `Iteracja ${cur}`;
      pill.style.background = 'rgba(245, 158, 11, 0.2)';
      pill.style.color = '#fde68a';
    }
  }

  syncJobButtons(job);
  renderHistoryList(job.history || []);
}

/** Only the buttons that can do something now: pause a running loop, resume a paused one, bring back the best version of a finished one. */
function syncJobButtons(job) {
  const running = job.status === 'running', paused = running && Boolean(job.paused);
  const show = (id, on, how = 'inline-flex') => { const el = document.getElementById(id); if (el) el.style.display = on ? how : 'none'; };
  show('btnPauseAiJob', running && !paused);
  show('btnResumeAiJob', paused);
  show('aiSteerRow', paused, 'flex');
  show('btnRestoreBestAiJob', !running && Number.isFinite(job.best_iteration));
}

/** One order to the loop shown in the panel; what the server refuses is said aloud. */
async function orderAiJob(what, body) {
  const id = window.shownAiJobId, isEn = window.currentLang === 'en';
  if (!id) return null;
  try {
    const res = await apiFetch(`/api/ai/job/${encodeURIComponent(id)}/${what}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
    const data = await res.json().catch(() => ({}));
    if (res.ok) return data;
    showAgToast(translateLabel(data.detail || `HTTP ${res.status}`), 'warn', 5000);
  } catch (e) {
    showAgToast(`${isEn ? 'No connection with the program' : 'Brak połączenia z programem'}: ${e.message}`, 'warn', 5000);
  }
  return null;
}

async function runAiJobLoop(jobParams) {
  jobParams.design_preferences = jobParams.design_preferences || getDesignPreferencesFromControls();
  const jobPanel = document.getElementById('aiJobPanel');
  if (jobPanel) jobPanel.style.display = 'flex';
  const pill = document.getElementById('aiJobStatusPill');
  if (pill) {
    pill.innerText = 'Uruchamianie...';
    pill.style.background = 'rgba(245, 158, 11, 0.2)';
    pill.style.color = '#fde68a';
  }
  const stepEl = document.getElementById('aiJobStep');
  if (stepEl) stepEl.innerText = 'Inicjalizacja pętli projektowej...';
  const progEl = document.getElementById('aiJobProgressBar');
  if (progEl) progEl.style.width = '5%';
  const countEl = document.getElementById('aiJobIterCount');
  if (countEl) countEl.innerText = `0/${jobParams.max_iterations}`;
  const listEl = document.getElementById('aiJobHistoryList');
  if (listEl) listEl.innerHTML = '';

  showLoading(`Pętla AI (${jobParams.provider}): Etap Wytwórz → Oceń → Popraw...`);
  let job;
  try {
    job = await postJson('/api/ai/start_job', jobParams, 'Błąd startu zadania AI');
  } catch (_err) {
    hideLoading();
    return;
  }

  if (job.status === 'awaiting_antigravity') {
    hideLoading();
    if (jobPanel) jobPanel.style.display = 'none';
    const copiedOk = await copyTextToClipboard('Wykonaj pending task w biotopo-studio');
    lastAgAutoCopied = copiedOk;
    renderAntigravityTaskUI(job.task || null, null, null, {
      autoCopied: copiedOk,
      mcpStatus: window.latestMcpStatus,
    });
    return;
  }

  window.activeJobId = job.job_id;
  window.shownAiJobId = job.job_id;                // the panel shows this job also when it is over: "Best" works then too
  window.activeJobCancelled = false;
  const cancelBtn = document.getElementById('btnCancelAiJob');
  if (cancelBtn) cancelBtn.style.display = 'inline-flex';
  // Non-blocking progress: let the user orbit and inspect live intermediate meshes while iterations run
  hideLoading();
  if (jobPanel && typeof jobPanel.scrollIntoView === 'function') {
    jobPanel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
  let errCount = 0;
  const pollJob = async () => {
    if (window.activeJobCancelled) return;
    try {
      const res = await apiFetch(`/api/ai/job/${encodeURIComponent(job.job_id)}`);
      if (!res.ok) {
        errCount += 1;
        console.warn(`Błąd odpytywania zadania AI HTTP ${res.status} (${errCount}/5)`);
        if (errCount < 5) {
          setTimeout(pollJob, 1500);
        } else {
          hideLoading();
          renderCompactWarningBanner(`Błąd połączenia z serwerem AI (HTTP ${res.status}). Przerwano odpytywanie po 5 próbach.`);
          const stepEl = document.getElementById('aiJobStep');
          if (stepEl) stepEl.innerText = 'Przerwano: błąd połączenia z serwerem';
          const pill = document.getElementById('aiJobStatusPill');
          if (pill) {
            pill.innerText = 'Błąd';
            pill.style.background = 'rgba(239, 68, 68, 0.25)';
            pill.style.color = '#f87171';
          }
        }
        return;
      }
      errCount = 0;
      const currentJob = await res.json();
      renderJobState(currentJob);
      const subEl = document.getElementById('loadingSubMsg');
      if (subEl && currentJob.step) {
        const stepTxt = `[${currentJob.current_iter || 0}/${currentJob.max_iterations || 1}] ${currentJob.step}`;
        subEl.innerText = stepTxt;
        window.logActivity(stepTxt, currentJob.status === 'running' ? 'running' : 'ready');
      }

      if (currentJob.status === 'running' && !window.activeJobCancelled) {
        setTimeout(pollJob, 1000);
      } else {
        window.activeJobId = null;
        const cancelBtn = document.getElementById('btnCancelAiJob');
        if (cancelBtn) cancelBtn.style.display = 'none';
        hideLoading();
        const stRes = await apiFetch('/api/state');
        if (stRes.ok) {
          const stData = await stRes.json();
          applyStateToUI(stData, !jobParams.refine);
        }
      }
    } catch (e) {
      errCount += 1;
      console.warn(`Błąd odpytywania zadania AI: ${e} (${errCount}/5)`);
      if (errCount < 5) {
        setTimeout(pollJob, 1500);
      } else {
        hideLoading();
        renderCompactWarningBanner(`Błąd sieci podczas zadania AI (${e.message || e}). Przerwano odpytywanie po 5 próbach.`);
        const stepEl = document.getElementById('aiJobStep');
        if (stepEl) stepEl.innerText = 'Przerwano: usterka sieci';
        const pill = document.getElementById('aiJobStatusPill');
        if (pill) {
          pill.innerText = 'Błąd sieci';
          pill.style.background = 'rgba(239, 68, 68, 0.25)';
          pill.style.color = '#f87171';
        }
      }
    }
  };

  setTimeout(pollJob, 1000);
}

const AG_CHAT_COMMAND = 'Wykonaj pending task w biotopo-studio';
let agToastTimer = null;

// what the zones are called on the screen; the names in the file and in the API do not change
const ZONE_ROLES = { anchor: ['podpora', 'support'], ground_contact: ['styk z podłożem', 'ground contact'], load: ['siła', 'force'], keep_out: ['puste miejsce', 'kept empty'], solid_body: ['pełna bryła', 'solid'], membrane: ['membrana', 'membrane'] };
const zoneRole = (role) => ZONE_ROLES[role]?.[window.currentLang === 'en' ? 1 : 0] || String(role || '');

window.sayToast = (...args) => showAgToast(...args);

function showAgToast(message, variant = 'ok', durationMs = 5000) {
  const el = document.getElementById('agToast');
  if (!el) return;
  if (agToastTimer) {
    clearTimeout(agToastTimer);
    agToastTimer = null;
  }
  el.className = `ag-toast${variant === 'warn' ? ' ag-toast-warn' : (variant === 'err' ? ' ag-toast-err' : '')}`;
  el.textContent = message;
  void el.offsetWidth;
  el.classList.add('show');
  if (durationMs > 0) {
    agToastTimer = setTimeout(() => {
      el.classList.remove('show');
    }, durationMs);
  }
}

async function copyTextToClipboard(text) {
  const val = String(text || '');
  if (!val) return false;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(val);
      return true;
    }
  } catch (_e) {}
  try {
    const ta = document.createElement('textarea');
    ta.value = val;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    ta.style.top = '0';
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return Boolean(ok);
  } catch (_e2) {
    return false;
  }
}

function copyTextImmediately(text) {
  // Must be invoked synchronously inside click handler before any network await
  return copyTextToClipboard(text);
}

function formatElapsedSec(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  if (m > 0) return `${m}m ${String(r).padStart(2, '0')}s`;
  return `${r}s`;
}

function formatMcpPillHtml(mcpStatus) {
  const isEn = window.currentLang === 'en';
  if (mcpStatus && mcpStatus.connected) {
    const ago = mcpStatus.last_seen_ago_s;
    const agoTxt = (ago !== null && ago !== undefined)
      ? (ago < 5 ? (isEn ? 'now' : 'teraz') : `${formatElapsedSec(ago)} ${isEn ? 'ago' : 'temu'}`)
      : (mcpStatus.last_seen_at || '');
    const toolTxt = mcpStatus.last_tool ? ` • ${escapeHtml(mcpStatus.last_tool)}` : '';
    const cntTxt = mcpStatus.call_count ? ` (${mcpStatus.call_count})` : '';
    return `<span class="ag-mcp-pill ag-mcp-on" title="${escapeHtml((mcpStatus.last_tool || 'MCP') + ' @ ' + (mcpStatus.last_seen_at || ''))}">🟢 MCP ${isEn ? 'online' : 'aktywne'} • ${escapeHtml(agoTxt)}${toolTxt}${cntTxt}</span>`;
  }
  return `<span class="ag-mcp-pill ag-mcp-idle" title="${isEn ? 'No MCP calls received by this server session yet' : 'Serwer nie odebrał jeszcze żadnego wywołania z Antigravity MCP w tej sesji'}">⚪ MCP ${isEn ? 'waiting for 1st call' : 'czeka na 1. sygnał'}</span>`;
}

function stopAgElapsedTimer() {
  if (agElapsedTimer) {
    clearInterval(agElapsedTimer);
    agElapsedTimer = null;
  }
}

function startAgElapsedTimer(epochSec) {
  stopAgElapsedTimer();
  if (!epochSec) return;
  agActiveTaskEpoch = Number(epochSec);
  const updateTick = () => {
    const el = document.querySelector('#antigravityTaskCard [data-ag-elapsed]');
    if (!el || !agActiveTaskEpoch) {
      stopAgElapsedTimer();
      return;
    }
    const diff = Math.max(0, (Date.now() / 1000) - agActiveTaskEpoch);
    el.textContent = formatElapsedSec(diff);
  };
  updateTick();
  agElapsedTimer = setInterval(updateTick, 1000);
}

window.copyAntigravityCommand = async (btnEl) => {
  const copied = await copyTextToClipboard(AG_CHAT_COMMAND);
  lastAgAutoCopied = copied;
  const isEn = window.currentLang === 'en';
  const copyLine = document.getElementById('agCopyStatusLine');
  if (copyLine) {
    if (copied) {
      copyLine.innerHTML = isEn
        ? '✅ Copied! Switch to Antigravity chat and press <kbd class="ag-kbd">Ctrl</kbd> + <kbd class="ag-kbd">V</kbd> → <kbd class="ag-kbd">Enter</kbd>'
        : '✅ Skopiowano do schowka! Przełącz się do okna Antigravity i naciśnij <kbd class="ag-kbd">Ctrl</kbd> + <kbd class="ag-kbd">V</kbd> → <kbd class="ag-kbd">Enter</kbd>';
    } else {
      copyLine.innerHTML = isEn
        ? '⚠️ <span style="color:var(--warn-text);">Browser blocked clipboard — click the command box below and press <kbd class="ag-kbd">Ctrl</kbd> + <kbd class="ag-kbd">C</kbd></span>'
        : '⚠️ <span style="color:var(--warn-text);">Przeglądarka zablokowała schowek — kliknij polecenie poniżej i użyj <kbd class="ag-kbd">Ctrl</kbd> + <kbd class="ag-kbd">C</kbd></span>';
    }
  }
  if (btnEl) {
    const orig = btnEl.dataset.origText || btnEl.textContent;
    btnEl.dataset.origText = orig;
    if (copied) {
      btnEl.classList.add('is-copied');
      btnEl.textContent = isEn ? '✅ Copied! Paste (Ctrl+V) in Antigravity' : '✅ Skopiowano! Wklej (Ctrl+V) w Antigravity';
    } else {
      btnEl.textContent = isEn ? '⚠️ Copy manually below' : '⚠️ Skopiuj ręcznie poniżej';
    }
    setTimeout(() => { btnEl.textContent = orig; }, 2600);
  }
  if (copied) {
    showAgToast(
      isEn ? '📋 Copied! Press Ctrl+V → Enter in Antigravity chat' : '📋 Skopiowano! Wklej (Ctrl+V → Enter) w czacie Antigravity',
      'ok',
      4000
    );
  } else {
    showAgToast(
      isEn ? '⚠️ Clipboard blocked — copy command manually from card' : '⚠️ Schowek zablokowany — skopiuj polecenie ręcznie z karty',
      'warn',
      4500
    );
  }
};

window.launchAntigravityDirect = async (btnEl) => {
  const isEn = window.currentLang === 'en';
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.dataset.origText = btnEl.dataset.origText || btnEl.textContent;
    btnEl.textContent = isEn ? '⏳ Launching Antigravity...' : '⏳ Uruchamiam Antigravity...';
  }
  try {
    const res = await apiFetch('/api/ai/antigravity/launch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const errJson = await res.json();
        if (errJson && errJson.detail) detail = String(errJson.detail);
      } catch (_parseErr) {
        try { detail = (await res.text()) || detail; } catch (_tErr) {}
      }
      await window.copyAntigravityCommand(null);
      showAgToast(
        isEn
          ? `⚠️ Direct launch unavailable (${detail}). Command copied — press Ctrl+V → Enter in Antigravity chat.`
          : `⚠️ Nie udało się uruchomić bezpośrednio (${detail}). Polecenie skopiowano — wklej Ctrl+V → Enter w czacie Antigravity.`,
        'warn',
        7000
      );
      return;
    }
    showAgToast(
      isEn ? '🚀 Launched new Antigravity chat!' : '🚀 Uruchomiono czat Antigravity!',
      'ok',
      4500
    );
    await window.refreshAntigravityStatus();
  } catch (err) {
    await window.copyAntigravityCommand(null);
    showAgToast(
      isEn
        ? `⚠️ Direct launch failed (${err?.message || err}). Command copied to clipboard.`
        : `⚠️ Błąd bezpośredniego uruchomienia (${err?.message || err}). Polecenie skopiowano do schowka.`,
      'warn',
      6500
    );
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      if (btnEl.dataset.origText) btnEl.textContent = btnEl.dataset.origText;
    }
  }
};

window.copyAntigravityPacket = async (btnEl) => {
  let copied = false;
  try {
    const res = await apiFetch('/api/ai/pending_task');
    if (res.ok) {
      const d = await res.json();
      const pkt = d?.task?.prompt_packet;
      if (pkt) {
        copied = await copyTextToClipboard(pkt);
      }
    }
  } catch (_e) {}
  if (btnEl) {
    const orig = btnEl.dataset.origText || btnEl.textContent;
    btnEl.dataset.origText = orig;
    btnEl.textContent = copied ? '✓ Skopiowano pełny pakiet!' : '⚠️ Brak pakietu';
    setTimeout(() => { btnEl.textContent = orig; }, 2200);
  }
};

window.refreshAntigravityStatus = async (btnEl) => {
  if (btnEl) btnEl.disabled = true;
  try {
    const actRes = await apiFetch('/api/activity');
    if (actRes.ok) {
      const actData = await actRes.json();
      if (actData.mcp_status) window.latestMcpStatus = actData.mcp_status;
      window.syncBackendActivity(actData);
      renderAntigravityTaskUI(
        actData.pending_antigravity_task || null,
        currentState?.ai_warning || null,
        actData.active_operation || null,
        {
          mcpStatus: actData.mcp_status || window.latestMcpStatus,
          lastTask: actData.last_antigravity_task || null,
          activityLog: actData.activity_log || null,
        }
      );
    }
    if (btnEl) {
      const orig = btnEl.dataset.origText || btnEl.textContent;
      btnEl.dataset.origText = orig;
      btnEl.textContent = '✓ Odświeżono';
      setTimeout(() => { btnEl.textContent = orig; }, 1600);
    }
  } catch (_e) {
  } finally {
    if (btnEl) btnEl.disabled = false;
  }
};

window.dismissAntigravityCompleted = () => {
  if (window._lastRenderedAgDoneId) {
    dismissedAgTaskId = window._lastRenderedAgDoneId;
  }
  lastAgTaskId = null;
  const cardEl = document.getElementById('antigravityTaskCard');
  if (cardEl) {
    cardEl.style.display = 'none';
    cardEl.innerHTML = '';
  }
};

window.cancelAntigravityTask = async () => {
  try {
    await postJson('/api/ai/complete_pending_task', {
      status: 'cancelled',
      notes: 'Anulowano w UI',
    }, 'Błąd anulowania zadania');
  } catch (_e) {
    return;
  }
  lastAgTaskId = null;
  lastAgAutoCopied = null;
  stopAgElapsedTimer();
  try {
    const actRes = await apiFetch('/api/activity');
    if (actRes.ok) {
      const actData = await actRes.json();
      if (actData.mcp_status) window.latestMcpStatus = actData.mcp_status;
      window.syncBackendActivity(actData);
      renderAntigravityTaskUI(
        actData.pending_antigravity_task || null,
        null,
        actData.active_operation || null,
        {
          mcpStatus: actData.mcp_status || window.latestMcpStatus,
          lastTask: actData.last_antigravity_task || null,
          activityLog: actData.activity_log || null,
        }
      );
      return;
    }
  } catch (_e2) {}
  renderAntigravityTaskUI(null, null, null);
};

function buildAgStepperHtml(activeStep) {
  const isEn = window.currentLang === 'en';
  const labels = isEn
    ? ['1. Sent', '2. Paste in chat', activeStep === 3 ? '3. Building' : '3. Done']
    : ['1. Wysłano', '2. Wklej w czacie', activeStep === 3 ? '3. Buduje' : '3. Gotowe'];
  return `<div class="ag-stepper">` +
    labels.map((lbl, idx) => {
      const stepNum = idx + 1;
      let cls = 'ag-step';
      let icon = '';
      if (stepNum < activeStep || activeStep >= 4) {
        cls += ' is-done';
        icon = '✓ ';
      } else if (stepNum === activeStep) {
        cls += ' is-active';
        icon = '● ';
      }
      return `<div class="${cls}">${icon}${escapeHtml(lbl)}</div>`;
    }).join('') +
    `</div>`;
}

/** The AI chosen in the list, as the page names it: "OpenAI Codex CLI". */
function providerName(id) {
  const p = (currentAiStatus?.providers || []).find((q) => q.id === id);
  return translateLabel(p?.name || p?.label || id).replace(/^[^\p{L}]+/u, '').replace(/\s*[(—].*$/, '').trim() || String(id || 'AI');
}

/** Before a design or a refinement: an AI that is not connected cannot answer, and a template in its place would only wipe out the project. */
window.aiReady = (id) => {
  const p = (currentAiStatus?.providers || []).find((q) => q.id === id);
  if (!p || p.available !== false) return true;
  const isEn = window.currentLang === 'en', name = providerName(id);
  const text = isEn
    ? `“${name}” is not connected yet, so nothing was changed. Choose another AI from the list or connect this one in “AI Models”.`
    : `„${name}” nie jest jeszcze podłączone, więc nic się nie zmieniło. Wybierz inne AI z listy albo podłącz to w oknie „Modele AI”.`;
  renderCompactWarningBanner(text);
  showAgToast(`⚠️ ${text}`, 'warn', 9000);
  return false;
};

/** What the pill next to the prompt says about the origin of the design. */
function originWords(label) {
  const isEn = window.currentLang === 'en', raw = String(label || '').trim(), L = (pl, en) => (isEn ? en : pl);
  const version = raw.match(/^version:v?(\d+)/i);
  if (!raw || /^(gotowy|ready|clean)$/i.test(raw)) return L('Gotowy', 'Ready');
  if (/^preset:/i.test(raw)) return L('Przykład', 'Example');
  if (/^agent$/i.test(raw)) return L('Z zewnątrz', 'From outside');               // a file or an agent
  if (version) return `${L('Wersja', 'Version')} ${version[1]}`;
  if (/-> ?syntezator|heuristic|auto-director/i.test(raw)) return L('Szablon bez AI', 'Template, no AI');
  const by = raw.match(/^([a-z_]+)(?::([\w.-]+))?/i), known = by && (currentAiStatus?.providers || []).some((q) => q.id === by[1]);
  if (known) return `AI: ${providerName(by[1])}${by[2] ? `, ${by[2]}` : ''}`;
  return translateLabel(raw);
}

let bannerSaid = '';

function renderCompactWarningBanner(text, forceFallback = false) {
  const warnEl = document.getElementById('aiWarningBanner');
  if (!warnEl) return;
  let clean = String(text || '').trim();
  if (clean && forceFallback) {                            // an AI was asked and did not answer: first in plain words, the technical part under "Details"
    const who = providerName(String(currentState?.last_provider || '').split(' -> ')[0]);
    const said = window.currentLang === 'en'
      ? `⛔ This is not the work of AI. “${who}” did not answer, so a simple automaton of the program did it. Try again, choose another AI or check “AI Models”.`
      : `⛔ To nie jest praca AI. „${who}” nie odpowiedziało, więc zrobił to prosty automat programu. Spróbuj jeszcze raz, wybierz inne AI albo zajrzyj do okna „Modele AI”.`;
    if (bannerSaid !== clean) showAgToast(said, 'warn', 9000);
    bannerSaid = clean;
    clean = `${said}\n\n${clean}`;
  }
  if (!clean) {
    warnEl.style.display = 'none';
    warnEl.innerHTML = '';
    return;
  }
  const first = clean.split('\n')[0], isLong = clean.length > 260 || first !== clean;
  const summary = first.length > 260 ? first.slice(0, 258) + '…' : first;
  const isEn = window.currentLang === 'en';
  const detailsHtml = isLong
    ? `<details class="warn-details"><summary>${isEn ? 'Details' : 'Szczegóły'}</summary><pre>${escapeHtml(clean)}</pre></details>`
    : '';
  // Model fallback (router prefix "⛔" or state.ai_fallback): the shown geometry is NOT from the selected AI model.
  const isFallback = Boolean(forceFallback) || clean.includes('⛔');
  warnEl.style.display = 'flex';
  warnEl.classList.toggle('warn-fallback', isFallback);
  warnEl.innerHTML = `
    <div class="warn-banner-top">
      <span class="warn-banner-summary">${isFallback ? '' : '⚠️ '}${escapeHtml(summary)}</span>
      <button type="button" class="warn-dismiss-btn" title="${isEn ? 'Dismiss' : 'Zamknij'}" onclick="document.getElementById('aiWarningBanner').style.display='none'">✕</button>
    </div>
    ${detailsHtml}
  `;
}

function renderAntigravityTaskUI(pt, fallbackWarn = null, activeOp = null, extra = {}) {
  const warnEl = document.getElementById('aiWarningBanner');
  const cardEl = document.getElementById('antigravityTaskCard');
  const badge = document.getElementById('providerBadge');
  const isEn = window.currentLang === 'en';

  if (extra && extra.mcpStatus) {
    window.latestMcpStatus = extra.mcpStatus;
  }
  const mcpStatus = (extra && extra.mcpStatus) || window.latestMcpStatus;
  const lastTask = (extra && extra.lastTask) || null;
  const mcpPillHtml = formatMcpPillHtml(mcpStatus);

  // Keep #aiWarningBanner strictly for real warnings/errors
  renderCompactWarningBanner(fallbackWarn || '', Boolean(extra && extra.aiFallback));

  if (!cardEl) return;

  if (pt && pt.status === 'pending') {
    lastAgTaskId = pt.task_id || 'pending';
    dismissedAgTaskId = null;
    if (extra && typeof extra.autoCopied === 'boolean') {
      lastAgAutoCopied = extra.autoCopied;
    }
    const modeTxt = pt.refine ? (isEn ? 'Refine' : 'Korekta') : (isEn ? 'New model' : 'Nowy model');
    const maxIters = pt.max_iterations || 3;
    const refCount = Number(pt.reference_count || 0);
    const autoLineHtml = lastAgAutoCopied === true
      ? `<div id="agCopyStatusLine" class="ag-kbd-hint">${isEn
          ? '✅ Copied to clipboard! Switch to Antigravity chat and press <kbd class="ag-kbd">Ctrl</kbd> + <kbd class="ag-kbd">V</kbd> → <kbd class="ag-kbd">Enter</kbd>'
          : '✅ Skopiowano do schowka! Przełącz się do okna Antigravity i naciśnij <kbd class="ag-kbd">Ctrl</kbd> + <kbd class="ag-kbd">V</kbd> → <kbd class="ag-kbd">Enter</kbd>'}</div>`
      : `<div id="agCopyStatusLine" class="ag-kbd-hint">${isEn
          ? 'Click the button below, then in Antigravity chat press <kbd class="ag-kbd">Ctrl</kbd> + <kbd class="ag-kbd">V</kbd> → <kbd class="ag-kbd">Enter</kbd>'
          : 'Kliknij przycisk poniżej, a potem w czacie Antigravity naciśnij <kbd class="ag-kbd">Ctrl</kbd> + <kbd class="ag-kbd">V</kbd> → <kbd class="ag-kbd">Enter</kbd>'}</div>`;

    const directLaunchHtml = mcpStatus?.direct_launch_available
      ? `<button type="button" class="btn btn-primary ag-launch-btn-direct" onclick="launchAntigravityDirect(this)">🚀 ${isEn ? 'Launch Antigravity chat (1-click)' : 'Uruchom czat Antigravity (1-klik)'}</button>`
      : '';

    const copyBtnLabel = lastAgAutoCopied === true
      ? (isEn ? '📋 Copy command again' : '📋 Skopiuj polecenie ponownie')
      : (isEn ? '📋 Copy command for Antigravity' : '📋 Kopiuj polecenie dla Antigravity');

    cardEl.className = 'ag-task-card ag-state-pending';
    cardEl.style.display = 'flex';
    cardEl.innerHTML =
      `<div class="ag-header">` +
        `<span class="ag-title">⏳ ${isEn ? 'Ready to run in Antigravity' : 'Gotowe do uruchomienia w Antigravity'}</span>` +
        `<div style="display:flex; align-items:center; gap:5px; flex-wrap:wrap;">` +
          `<span class="ag-meta-chip" data-ag-elapsed title="${isEn ? 'Waiting time' : 'Czas oczekiwania'}">0s</span>` +
          `${mcpPillHtml}` +
        `</div>` +
      `</div>` +
      buildAgStepperHtml(2) +
      directLaunchHtml +
      `<div class="ag-launch-box">` +
        autoLineHtml +
        `<button type="button" id="btnCopyAgCmd" class="ag-copy-btn-main${lastAgAutoCopied === true ? ' is-copied' : ''}" onclick="copyAntigravityCommand(this)">${copyBtnLabel}</button>` +
        `<div class="ag-cmd-pill" onclick="copyAntigravityCommand(document.getElementById('btnCopyAgCmd'))" title="${isEn ? 'Click to copy command' : 'Kliknij, aby skopiować polecenie'}">` +
          `<code class="ag-cmd-code">${escapeHtml(AG_CHAT_COMMAND)}</code>` +
          `<span style="font-size:0.66rem; color:var(--muted); flex-shrink:0;">${isEn ? 'click' : 'kliknij'}</span>` +
        `</div>` +
      `</div>` +
      (pt.prompt ? `<div style="font-size:0.71rem; color:var(--muted); border-left:2px solid var(--border); padding-left:7px;">„${escapeHtml(pt.prompt)}”</div>` : '') +
      `<details class="ag-details">` +
        `<summary>⚙️ ${isEn ? 'Details & options (Model, ID, Full packet)' : 'Szczegóły i opcje (Model, ID, Pełny pakiet)'}</summary>` +
        `<div class="ag-details-body">` +
          `<div class="ag-meta-row">` +
            `<span class="ag-meta-chip">${escapeHtml(modeTxt)}</span>` +
            `<span class="ag-meta-chip">ID: <code>${escapeHtml(pt.task_id || '')}</code></span>` +
            (pt.target_model ? `<span class="ag-meta-chip">Model: ${escapeHtml(pt.target_model)}</span>` : '') +
            (pt.effort ? `<span class="ag-meta-chip">Effort: ${escapeHtml(String(pt.effort).toUpperCase())}</span>` : '') +
            `<span class="ag-meta-chip">${escapeHtml(maxIters)} iter.</span>` +
            (refCount > 0 ? `<span class="ag-meta-chip">📷 ${refCount} ref.</span>` : '') +
          `</div>` +
          `<div><button type="button" class="btn btn-sm" onclick="copyAntigravityPacket(this)">📄 ${isEn ? 'Copy full packet (without MCP)' : 'Kopiuj pełny pakiet (bez MCP)'}</button></div>` +
        `</div>` +
      `</details>` +
      `<div class="ag-actions">` +
        `<button type="button" class="btn btn-sm" onclick="refreshAntigravityStatus(this)">🔄 ${isEn ? 'Check status' : 'Sprawdź status'}</button>` +
        `<button type="button" class="btn btn-sm" style="border-color:var(--red); color:var(--red); margin-left:auto;" onclick="cancelAntigravityTask()">⛔ ${isEn ? 'Cancel' : 'Anuluj'}</button>` +
      `</div>`;
    if (badge) badge.innerText = isEn ? 'Waiting for paste' : 'Czeka na wklejenie';
    startAgElapsedTimer(pt.created_epoch || (Date.now() / 1000));
    return;
  }

  if (pt && pt.status === 'in_progress') {
    lastAgTaskId = pt.task_id || 'in_progress';
    dismissedAgTaskId = null;
    const maxIters = pt.max_iterations || 3;
    const sourceLog = Array.isArray(extra?.activityLog) ? extra.activityLog : window.activityEntries;
    const agLogs = (sourceLog || [])
      .filter(e => e && (e.source === 'antigravity_mcp' || String(e.msg || '').toLowerCase().includes('antigravity')))
      .slice(0, 3);
    const miniLogHtml = agLogs.length > 0
      ? `<div class="ag-mini-log">${agLogs.map(e => `<div><span style="color:var(--accent);">${escapeHtml(e.ts || '')}</span> • ${escapeHtml(e.msg || '')}</div>`).join('')}</div>`
      : `<div class="ag-mini-log"><div>${isEn ? 'Waiting for first MCP tool step from Antigravity...' : 'Oczekiwanie na pierwsze wywołanie narzędzia MCP z Antigravity...'}</div></div>`;
    const activeStepTxt = (activeOp && activeOp.msg)
      ? activeOp.msg
      : (isEn ? 'Antigravity claimed the task and is building/evaluating the 3D model...' : 'Antigravity odebrał zadanie i buduje/ocenia model 3D...');

    cardEl.className = 'ag-task-card ag-state-working';
    cardEl.style.display = 'flex';
    cardEl.innerHTML =
      `<div class="ag-header">` +
        `<span class="ag-title"><span class="ag-pulse-dot"></span> ${isEn ? 'Antigravity is working on your model' : 'Antigravity pracuje nad modelem'}</span>` +
        `<div style="display:flex; align-items:center; gap:5px; flex-wrap:wrap;">` +
          `<span class="ag-meta-chip" data-ag-elapsed title="${isEn ? 'Working time' : 'Czas pracy'}">0s</span>` +
          `${mcpPillHtml}` +
        `</div>` +
      `</div>` +
      buildAgStepperHtml(3) +
      `<div style="font-size:0.73rem; font-weight:600; color:var(--highlight-blue);">${escapeHtml(activeStepTxt)}</div>` +
      miniLogHtml +
      `<div class="ag-meta-row">` +
        `<span class="ag-meta-chip">ID: <code>${escapeHtml(pt.task_id || '')}</code></span>` +
        (pt.claimed_at ? `<span class="ag-meta-chip">${isEn ? 'Claimed' : 'Odebrano'}: ${escapeHtml(pt.claimed_at)}</span>` : '') +
        `<span class="ag-meta-chip">${escapeHtml(maxIters)} iter.</span>` +
      `</div>` +
      `<div class="ag-actions">` +
        `<button type="button" class="btn btn-sm" onclick="refreshAntigravityStatus(this)">🔄 ${isEn ? 'Refresh' : 'Sprawdź status'}</button>` +
        `<button type="button" class="btn btn-sm" style="border-color:var(--red); color:var(--red); margin-left:auto;" onclick="cancelAntigravityTask()">⛔ ${isEn ? 'Stop / Cancel' : 'Zakończ / Anuluj'}</button>` +
      `</div>`;
    if (badge) badge.innerText = isEn ? 'Antigravity working...' : 'Antigravity pracuje...';
    startAgElapsedTimer(pt.claimed_epoch || pt.created_epoch || (Date.now() / 1000));
    return;
  }

  stopAgElapsedTimer();
  const transitionedFromActive = Boolean(lastAgTaskId);
  if (lastAgTaskId) {
    lastAgTaskId = null;
    if (badge) badge.innerText = isEn ? 'Ready' : 'Gotowy';
  }

  const showDoneCard = Boolean(
    lastTask &&
    lastTask.task_id &&
    lastTask.task_id !== dismissedAgTaskId &&
    (lastTask.status === 'completed' || (transitionedFromActive && lastTask.status === 'cancelled'))
  );
  if (showDoneCard) {
    window._lastRenderedAgDoneId = lastTask.task_id;
    const isCancelled = lastTask.status === 'cancelled';
    cardEl.className = `ag-task-card ${isCancelled ? 'ag-state-cancelled' : 'ag-state-done'}`;
    cardEl.style.display = 'flex';
    cardEl.innerHTML =
      `<div class="ag-header">` +
        `<span class="ag-title">${isCancelled ? '⛔' : '✅'} ${isCancelled ? (isEn ? 'Task cancelled' : 'Zadanie anulowane') : (isEn ? 'Antigravity finished the task!' : 'Antigravity zakończył zadanie!')}</span>` +
        `<div style="display:flex; align-items:center; gap:5px;">` +
          `${mcpPillHtml}` +
          `<button type="button" class="btn btn-sm" style="padding:1px 6px;" onclick="dismissAntigravityCompleted()" title="${isEn ? 'Close' : 'Zamknij'}">✕</button>` +
        `</div>` +
      `</div>` +
      (isCancelled ? '' : buildAgStepperHtml(4)) +
      (lastTask.completion_notes
        ? `<div style="font-size:0.72rem; color:var(--text-soft);">${escapeHtml(lastTask.completion_notes)}</div>`
        : '') +
      `<div class="ag-meta-row">` +
        `<span class="ag-meta-chip">ID: <code>${escapeHtml(lastTask.task_id)}</code></span>` +
        (lastTask.completed_at ? `<span class="ag-meta-chip">${escapeHtml(lastTask.completed_at)}</span>` : '') +
        (lastTask.completed_by ? `<span class="ag-meta-chip">${escapeHtml(lastTask.completed_by)}</span>` : '') +
      `</div>`;
    return;
  }

  cardEl.style.display = 'none';
  cardEl.innerHTML = '';
}

window.dispatchToAntigravity = async (refine = false) => {
  const prompt = document.getElementById('aiPromptInput')?.value.trim();
  if (!prompt) {
    alert('Wpisz opis tego, co chcesz zaprojektować!');
    return;
  }
  const isEn = window.currentLang === 'en';
  // Copy synchronously inside click gesture before any network await
  const copyPromise = copyTextImmediately(AG_CHAT_COMMAND);
  const isRefine = Boolean(refine);
  const model_name = getSelectedModelName() || 'auto_hybrid';
  const effort = getSelectedEffort() || 'xhigh';
  const max_iterations = parseInt(document.getElementById('rngAiIters')?.value || '3', 10);
  const force_full_iterations = document.getElementById('chkForceFullIters')?.checked ?? true;
  const { critic_provider, critic_model } = getSelectedCriticSpec();
  const design_preferences = getDesignPreferencesFromControls(isRefine);

  showLoading('Zapisywanie zadania w skrzynce Antigravity MCP...');
  try {
    const res = await postJson('/api/ai/dispatch_antigravity', {
      prompt,
      model_name,
      effort,
      max_iterations,
      force_full_iterations,
      refine: isRefine,
      reference_ids: selectedRefIds,
      critic_provider,
      critic_model,
      design_preferences,
    }, 'Błąd wysyłania do Antigravity');

    window.hasPendingParamChanges = false;
    if (typeof window.updateRebuildModeUI === 'function') window.updateRebuildModeUI();
    if (res.state_version !== undefined) lastSeenStateVersion = res.state_version;
    if (res.mcp_status) window.latestMcpStatus = res.mcp_status;

    const copiedOk = await copyPromise;
    lastAgAutoCopied = copiedOk;
    dismissedAgTaskId = null;

    renderAntigravityTaskUI(res.task || null, null, null, {
      autoCopied: copiedOk,
      mcpStatus: res.mcp_status || window.latestMcpStatus,
    });

    const cardEl = document.getElementById('antigravityTaskCard');
    if (cardEl && cardEl.style.display !== 'none') {
      cardEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    if (copiedOk) {
      showAgToast(
        isEn ? '📋 Saved & copied! Press Ctrl+V → Enter in Antigravity chat' : '📋 Zapisano i skopiowano! Wklej (Ctrl+V → Enter) w czacie Antigravity',
        'ok',
        5500
      );
    } else {
      showAgToast(
        isEn ? '💾 Saved! Click "Copy command" in the card below' : '💾 Zapisano zadanie! Kliknij „Kopiuj polecenie” na karcie poniżej',
        'warn',
        5500
      );
    }

    window.logActivity(
      `📤 Wysłano zadanie ${res.task?.task_id || ''} do skrzynki Antigravity MCP — wklej polecenie w czacie`,
      'info',
      'studio'
    );

    try {
      const actRes = await apiFetch('/api/activity');
      if (actRes.ok) {
        const actData = await actRes.json();
        if (actData.mcp_status) window.latestMcpStatus = actData.mcp_status;
        window.syncBackendActivity(actData);
      }
    } catch (_eAct) {}
  } finally {
    hideLoading();
  }
};

window.onMaterialChanged = () => {
  userEditedMaterial = true;
  const mId = document.getElementById('materialSelect').value;
  if (currentState && currentState.materials && currentState.materials[mId]) {
    updateMaterialSpecBar(currentState.materials[mId]);
  }
  if (typeof window.syncMaterialUnifiedUI === 'function') window.syncMaterialUnifiedUI();
  notifyPromptDirectorControlsChanged('material', mId);
  scheduleRebuild();
};

window.onMeshQualityChanged = () => {
  const q = document.getElementById('meshQuality').value;
  const hwEl = document.getElementById('hwProfile');
  if (hwEl && hwEl.value !== 'auto') {
    if (q === 'draft') hwEl.value = 'local_fast';
    else if (q === 'ultra') hwEl.value = 'high_end_workstation';
    else hwEl.value = 'local_rtx3060';
  }
  scheduleRebuild();
};

const FALLBACK_BEDS = {
  creality_k1: [220, 220, 250],
  creality_k1_max: [300, 300, 300],
  bambu_x1c: [256, 256, 256],
  bambu_a1_mini: [180, 180, 180],
  prusa_mk4: [250, 210, 220],
  voron_300: [300, 300, 340],
  prusa_xl: [360, 360, 360],
};

function refreshLiveBedState(profileId) {
  if (!currentState) return;
  const bed = [
    Math.max(50, parseFloat(document.getElementById('bedX').value) || 220),
    Math.max(50, parseFloat(document.getElementById('bedY').value) || 220),
    Math.max(50, parseFloat(document.getElementById('bedZ').value) || 250),
  ];
  currentState.spec.bionic.printer_profile = profileId;
  currentState.spec.bionic.printer_bed_mm = bed;
  const ext = currentState.bed_fit?.part_extents_mm || currentState.spec.bounding_box_mm || [0, 0, 0];
  const ov = ['X', 'Y', 'Z'].filter((_ax, i) => (ext[i] || 0) > bed[i]);
  currentState.bed_fit = {
    ...(currentState.bed_fit || {}),
    fits_on_bed: ov.length === 0,
    overflow_axes: ov,
    bed_mm: bed,
    recommended_rotation_z_deg: 0.0,
    recommended_rotation_xyz_deg: [0.0, 0.0, 0.0],
    rotated_extents_mm: ext,
    _clientRecomputed: true,
  };
  updateBedFitBadgesAndInfo(currentState.spec, currentState.bed_fit, currentState.print_report);
  showBedBox = true;
  document.getElementById('btnToggleBed').classList.add('btn-active');
  renderBedBox(currentState.spec);
}

async function runStage4PrintOnly() {
  if (!currentState) return;
  const spec = buildSpecFromControls(true);
  const isStage4Stale = (currentState.active_stage || 1) < 3;
  if (isStage4Stale) {
    showLoading('Etap 4: Przeliczanie podziału stołu / generowanie bryły...');
  }
  try {
    const data = await postJson('/api/stage/print_prep', {
      spec,
      split_for_bed: false,
      printer_profile: document.getElementById('bedPresetSelect')?.value,
    }, 'Błąd analizy stołu');
    applyStateToUI(data, false);
  } catch (e) {
    console.warn('Błąd print_prep przy zmianie stołu:', e);
  } finally {
    if (isStage4Stale) hideLoading();
  }
}

window.onBedPresetChanged = async () => {
  const val = document.getElementById('bedPresetSelect').value;
  if (val !== 'custom') {
    const bed = currentState?.printer_presets?.[val]?.bed_mm || FALLBACK_BEDS[val];
    if (bed) {
      document.getElementById('bedX').value = bed[0];
      document.getElementById('bedY').value = bed[1];
      document.getElementById('bedZ').value = bed[2];
    }
  }
  refreshLiveBedState(val);
  await runStage4PrintOnly();
};

window.onNozzleChanged = async () => {
  const wallEl = document.getElementById('mWallAudit');
  if (wallEl) {
    wallEl.innerText = window.currentLang === 'en' ? 'Auditing walls...' : 'Audyt ścianek...';
    wallEl.style.color = 'var(--muted)';
  }
  const percEl = document.getElementById('mPercolationAudit');
  if (percEl) {
    percEl.innerText = window.currentLang === 'en' ? 'Auditing drainage...' : 'Audyt perkolacji...';
    percEl.style.color = 'var(--muted)';
  }
  await runStage4PrintOnly();
};

let bedSyncTimer = null;
window.onCustomBedChanged = () => {
  const bx = Math.max(50, parseFloat(document.getElementById('bedX').value) || 220);
  const by = Math.max(50, parseFloat(document.getElementById('bedY').value) || 220);
  const bz = Math.max(50, parseFloat(document.getElementById('bedZ').value) || 250);
  const sel = document.getElementById('bedPresetSelect');
  const curId = sel.value;
  const presets = currentState?.printer_presets || {};
  const curBed = presets[curId]?.bed_mm || FALLBACK_BEDS[curId];
  if (!curBed || curBed[0] !== bx || curBed[1] !== by || curBed[2] !== bz) {
    sel.value = 'custom';
  }
  refreshLiveBedState(sel.value);
  clearTimeout(bedSyncTimer);
  bedSyncTimer = setTimeout(() => { runStage4PrintOnly(); }, 450);
};

window.setGravityPreset = (g) => {
  document.getElementById('rngGrav').value = g;
  document.getElementById('valGrav').innerText = `${g.toFixed(2)} g (${(g*9.81).toFixed(1)} m/s²)`;
  document.getElementById('gravBadge').innerText = `${g.toFixed(2)} g`;
  window.updateLoadBudgetPreview();
  scheduleRebuild();
};

window.setLiveMassPreset = (kg) => {
  const rngM = document.getElementById('rngLiveMassKg');
  if (rngM) rngM.value = kg;
  window.syncLiveMassToForce(kg);
  scheduleRebuild();
};

window.syncLiveMassToForce = (kgVal) => {
  const kg = Math.max(0, parseFloat(kgVal) || 0);
  const valM = document.getElementById('valLiveMassKg');
  if (valM) valM.innerText = `${kg.toFixed(1)} kg`;
  const fN = Math.round((kg * 9.81) / 5) * 5;
  const rngF = document.getElementById('rngForce');
  const valF = document.getElementById('valForce');
  if (rngF) rngF.value = Math.min(5000, fN);
  if (valF) valF.innerText = `${fN} N`;
  window.updateLoadBudgetPreview();
};

window.syncForceToLiveMass = (fVal) => {
  const fN = Math.max(0, parseFloat(fVal) || 0);
  const valF = document.getElementById('valForce');
  if (valF) valF.innerText = `${fN} N`;
  const kg = Math.round((fN / 9.81) * 10) / 10;
  const rngM = document.getElementById('rngLiveMassKg');
  const valM = document.getElementById('valLiveMassKg');
  if (rngM) rngM.value = Math.min(200, Math.round(kg));
  if (valM) valM.innerText = `${kg.toFixed(1)} kg`;
  window.updateLoadBudgetPreview();
};

const maxLoadForce = spec => Math.max(0, ...(spec?.zones || []).filter(z => z.role === 'load' && z.force_vector).map(z => Math.hypot(...z.force_vector)));

window.updateLoadBudgetPreview = (sm = null) => {
  const bar = document.getElementById('loadBudgetSummaryBar');
  if (!bar) return;
  const own = currentState?.spec?.loads || {};             // a slider with steps shows about the number of the project: the project counts until the user moves it
  const g = sliderMoved('rngGrav', own.gravity_g) || own.gravity_g === undefined ? parseFloat(document.getElementById('rngGrav')?.value) || 0 : own.gravity_g;
  const dyn = sliderMoved('rngDyn', own.dynamic_factor) || own.dynamic_factor === undefined ? parseFloat(document.getElementById('rngDyn')?.value) || 1 : own.dynamic_factor;
  const incSw = document.getElementById('chkSelfWeight')?.checked !== false;
  const swFac = sliderMoved('rngSelfWeightFactor', own.self_weight_factor) || own.self_weight_factor === undefined ? parseFloat(document.getElementById('rngSelfWeightFactor')?.value) || 1 : own.self_weight_factor;
  const scaleLive = document.getElementById('chkGravLiveLoad')?.checked !== false;
  const projectForce = maxLoadForce(currentState?.spec);
  const fBase = projectForce > 0 && !sliderMoved('rngForce', projectForce) ? projectForce : parseFloat(document.getElementById('rngForce')?.value) || 0;
  const solvedLive = Boolean(sm && sm.live_load_force_n !== undefined && !sliderMoved('rngForce', projectForce) && sm.gravity_g === g && sm.dynamic_factor === dyn && sm.gravity_scales_live_load === scaleLive);
  const liveForce = solvedLive ? Number(sm.live_load_force_n) : (fBase * (scaleLive ? g : 1.0) * dyn);
  const liveMass = solvedLive && sm.live_load_mass_kg !== undefined ? Number(sm.live_load_mass_kg) : (Math.round((fBase / 9.81) * 10) / 10);      // of the same force, not of the slider
  const isEn = window.currentLang === 'en';
  const meta = sm || currentState?.solver_meta;
  const fromFile = Boolean(currentState?.spec?.external_body);
  const mass = ownMass(meta, currentState?.print_report, fromFile);
  const solved = mass?.source === 'loads' && sm && sm.gravity_g === g && sm.dynamic_factor === dyn && sm.include_self_weight === incSw && sm.self_weight_factor === swFac;
  const { rows, note } = loadBudget({
    mass, fromFile, includeOwn: incSw, factor: g * dyn * swFac, liveForce, liveMass,
    ownForce: solved ? sm.self_weight_force_n : undefined, totalForce: solved && sm.gravity_scales_live_load === scaleLive ? sm.total_vertical_load_n : undefined,
  }, isEn);
  const tone = { text: '--text', muted: '--muted', warn: '--warn-text', cyan: '--cyan-text' };
  bar.innerHTML = rows.map(r => `${escapeHtml(r.label)}: <strong style="color:var(${tone[r.tone]});">${escapeHtml(r.value)}</strong>`).join('<br/>')
    + (note ? `<br/>${escapeHtml(note)}` : '');
};

window.autoRebuildEnabled = localStorage.getItem('biotop_auto_rebuild') !== 'false';
window.hasPendingParamChanges = false;

window.updateRebuildModeUI = () => {
  const auto = Boolean(window.autoRebuildEnabled);
  const isEn = window.currentLang === 'en';
  const chk = document.getElementById('chkAutoRebuild');
  if (chk) chk.checked = auto;
  const btnMode = document.getElementById('btnRebuildMode');
  if (btnMode) {
    btnMode.classList.toggle('btn-active', auto);
    btnMode.style.borderColor = auto ? 'var(--accent)' : 'var(--amber)';
    btnMode.style.color = auto ? 'var(--accent)' : 'var(--amber)';
    btnMode.innerText = auto
      ? (isEn ? '🔄 Auto-rebuild' : '🔄 Auto-przebudowa')
      : (isEn ? '✋ On-demand' : '✋ Na żądanie');
  }
  const btnNow = document.getElementById('btnApplyChangesNow');
  if (btnNow) {
    btnNow.style.display = auto ? 'none' : 'inline-flex';
    btnNow.innerText = window.hasPendingParamChanges
      ? (isEn ? '⚡ Rebuild now •' : '⚡ Przebuduj teraz •')
      : (isEn ? '⚡ Rebuild now' : '⚡ Przebuduj teraz');
    btnNow.style.boxShadow = window.hasPendingParamChanges ? '0 0 12px var(--accent-glow)' : 'none';
  }
};

window.setAutoRebuild = (enabled) => {
  window.autoRebuildEnabled = Boolean(enabled);
  localStorage.setItem('biotop_auto_rebuild', window.autoRebuildEnabled ? 'true' : 'false');
  if (window.autoRebuildEnabled && window.hasPendingParamChanges) {
    window.hasPendingParamChanges = false;
    window.updateRebuildModeUI();
    triggerParametricRebuild();
    return;
  }
  window.updateRebuildModeUI();
};

window.toggleAutoRebuildMode = () => {
  window.setAutoRebuild(!window.autoRebuildEnabled);
};

window.scheduleRebuild = (force = false) => {
  window.lastParamChange = Date.now();
  if (typeof projectMgr !== 'undefined' && projectMgr) {
    projectMgr.markDirty(true);
  }
  if (!force && !window.autoRebuildEnabled) {
    window.hasPendingParamChanges = true;
    window.updateRebuildModeUI();
    window.logActivity(
      window.currentLang === 'en'
        ? 'Parameters modified (On-demand mode — click "Rebuild now")'
        : 'Zmieniono parametry (tryb Na żądanie — kliknij „Przebuduj teraz”)',
      'info'
    );
    return;
  }
  window.hasPendingParamChanges = false;
  window.updateRebuildModeUI();
  clearTimeout(rebuildTimer);
  rebuildTimer = setTimeout(() => triggerParametricRebuild(), 450);
};

window.runStage = async (stageNum, syncSpec = true) => {
  if (!currentState) return;
  if (stageNum === 1) window.switchTab('tabAI');
  else if (stageNum === 2) window.switchTab('tabPhysics');
  else if (stageNum === 3) window.switchTab('tabBionic');
  else if (stageNum === 4) window.switchTab('tabManufacturing');

  const spec = syncSpec ? buildSpecFromControls() : currentState.spec;
  const msgMap = {
    1: 'Etap 1: Aktualizacja szkicu koncepcyjnego i gabarytów...',
    2: 'Etap 2: Obliczanie pola naprężeń MES 3D (Hex8)...',
    3: 'Etap 3: Generowanie siatki HD + precyzyjne operacje CAD B-Rep...',
    4: 'Etap 4: Analiza druku 3D DfAM i dopasowanie stołu...',
  };
  showLoading(msgMap[stageNum] || 'Przetwarzanie etapu...');
  try {
    let data;
    if (stageNum === 1) data = await postJson('/api/stage/layout', { spec }, 'Błąd Etapu 1');
    else if (stageNum === 2) data = await postJson('/api/stage/fem', spec, 'Błąd Etapu 2');
    else if (stageNum === 3) data = await postJson('/api/stage/mesh', spec, 'Błąd Etapu 3');
    else data = await postJson('/api/stage/print_prep', { spec, split_for_bed: false }, 'Błąd Etapu 4');
    applyStateToUI(data, stageNum <= 2);
  } finally {
    hideLoading();
  }
};

// New width / thickness / plane_normal after stretching space by (sx, sy, sz); same rule as models.py: _scaled_section.
function scaledSection(st, sx, sy, sz) {
  const keys = ['width_start', 'width_end', 'thickness_start', 'thickness_end'].filter(k => st[k] !== undefined && st[k] !== null);
  const out = {};
  const s = [sx, sy, sz];
  const pts = st.points || [];
  const n = st.plane_normal || [0, 0, 1];
  let t = [1, 0, 0];
  for (let i = pts.length - 1; i > 0; i--) {
    const d = pts[i].map((c, k) => c - pts[0][k]);
    const len = Math.hypot(...d);
    if (len > 1e-6) { t = d.map(c => c / len); break; }
  }
  const nt = n[0] * t[0] + n[1] * t[1] + n[2] * t[2];
  let v = n.map((c, k) => c - nt * t[k]);
  const vLen = Math.hypot(...v);
  let kw = Math.cbrt(sx * sy * sz);
  let kt = kw;
  if (vLen >= 1e-4 * Math.max(Math.hypot(...n), 1e-9)) {
    v = v.map(c => c / vLen);
    const u = [v[1] * t[2] - v[2] * t[1], v[2] * t[0] - v[0] * t[2], v[0] * t[1] - v[1] * t[0]];
    kw = Math.hypot(...u.map((c, k) => c * s[k]));
    kt = 1 / Math.max(Math.hypot(...v.map((c, k) => c / s[k])), 1e-9);
  }
  for (const k of keys) out[k] = Math.round(st[k] * (k.startsWith('width') ? kw : kt) * 1000) / 1000;
  if (st.plane_normal && !(sx === sy && sy === sz)) {
    const turned = st.plane_normal.map((c, k) => c / s[k]);
    const size = Math.hypot(...turned);
    if (size > 1e-9) out.plane_normal = turned.map(c => Math.round((c / size) * 1e6) / 1e6);
  }
  return out;
}

// The one verdict of the finished-body check (built in engine/final_check.py: build_verdict); null when there is none.
// Badge, advice and the words about estimates; called again when the language changes.
function renderStrength(data) {
  const sm = data?.solver_meta || {}, isEn = window.currentLang === 'en', targetSf = Number(data?.spec?.optimizer?.target_safety_factor ?? sm.target_safety_factor ?? 2.0);
  const strength = strengthStatus(sm, { target: targetSf, hasBody: Boolean(data.stl_url) }, isEn);
  const fcBox = document.getElementById('finalCheckBox');
  if (fcBox) fcBox.classList.toggle('fc-creator-alert', Boolean(strength.advice || finalBodyVerdict(sm)));
  const adviceEl = document.getElementById('strengthAdvice');
  if (adviceEl) { adviceEl.textContent = strength.advice; adviceEl.style.display = strength.advice ? 'block' : 'none'; }
  document.getElementById('femTiles')?.classList.toggle('is-estimate', strength.estimate);
  const estimateEl = document.getElementById('estimateNote');
  if (estimateEl) {
    estimateEl.style.display = strength.estimate ? 'block' : 'none';
    estimateEl.textContent = finalBodyVerdict(sm)
      ? (isEn ? '≈ is an estimate from the quick calculation. The result above is the one that counts.' : 'Znak ≈ to szacunek z szybkiego liczenia. Liczy się wynik wyżej.')
      : (isEn ? '≈ is an estimate from the quick calculation. It does not tell whether this holds.' : 'Znak ≈ to szacunek z szybkiego liczenia. Nie mówi, czy to wytrzyma.');
  }
  const sfBadge = document.getElementById('safetyBadge');
  if (sfBadge) {
    const finalVerdict = finalBodyVerdict(sm);
    const tone = { ok: ['rgba(16, 185, 129, 0.2)', 'var(--ok-text)'], bad: ['rgba(239, 68, 68, 0.25)', 'var(--err-text)'], warn: ['rgba(245, 158, 11, 0.22)', 'var(--warn-text)'], muted: ['rgba(148, 163, 184, 0.15)', 'var(--muted)'] }[strength.tone];
    sfBadge.title = finalVerdict ? (isEn ? finalVerdict.en : finalVerdict.pl) : strength.advice;
    sfBadge.innerText = strength.badge;
    [sfBadge.style.background, sfBadge.style.color] = tone;
  }
  return strength;
}

// Notes are written for agents too, with the names of the settings in backticks; a person reads the names of the lists and sliders.
function plainNotice(text, isEn) {
  const named = (code) => {
    const choice = window.nameOfChoice(code), word = choice !== code ? choice : paramLabel(code, isEn);
    return isEn ? `“${word}”` : `„${word}”`;
  };
  return plainCases(text, isEn).replace(/`(?:bionic\.|optimizer\.|loads\.)?([a-z_]+)`|\bbionic\.([a-z_]+)/g, (_all, a, b) => named(a || b));
}

// What the program did differently than asked, or cannot judge (biotopo/notices.py); the same list goes to the API and MCP.
function renderNotices(list) {
  const box = document.getElementById('programNotices');
  if (!box) return;
  const isEn = window.currentLang === 'en';
  // the verdict box just below already says the deflection sentence, and the badge above says that nobody checked the strength
  const all = (Array.isArray(list) ? list : []).filter(n => n && n.pl && n.en && !['deflection_over_limit', 'strength_not_checked'].includes(n.code));
  if (!all.length) {
    box.style.display = 'none';
    box.innerHTML = '';
    return;
  }
  const warnings = all.filter(n => n.level !== 'info').length;
  const title = isEn ? `Program notes (${all.length})` : `Uwagi programu (${all.length})`;
  const ask = (a) => (a ? ` <label class="pn-ask">${escapeHtml(isEn ? a.en : a.pl)}: <input type="number" min="0" step="any" value="${escapeHtml(String(a.value))}" /> ${escapeHtml(a.unit)}${a.unit === 'N' ? ` <span class="pn-kg">${aboutKg(a.value, isEn)}</span>` : ''}</label>` : '');
  const button = (n) => n.fix && n.fix.patch
    ? `${ask(n.fix.ask)} <button type="button" class="btn btn-sm pn-fix" data-code="${escapeHtml(n.code)}">${escapeHtml(isEn ? n.fix.en : n.fix.pl)}</button>` : '';
  const skip = (n) => (n.skip ? ` <button type="button" class="btn btn-sm pn-fix" data-code="${escapeHtml(n.code)}" data-skip="1">${escapeHtml(isEn ? n.skip.en : n.skip.pl)}</button>` : '');
  const rows = all.map(n => `<li class="${n.level === 'info' ? 'pn-info' : 'pn-warn'}">${escapeHtml(plainNotice(isEn ? n.en : n.pl, isEn))}${button(n)}${skip(n)}</li>`).join('');
  box.style.display = 'block';
  box.innerHTML = `<details${warnings ? ' open' : ''}><summary>${warnings ? '⚠️' : 'ℹ️'} ${title}</summary><ul>${rows}</ul></details>`;
  box.querySelectorAll('.pn-fix').forEach(b => b.addEventListener('click', () => applyNoticeFix(b)));
  box.querySelectorAll('.pn-ask input').forEach(i => i.addEventListener('input', () => { const kg = i.parentElement.querySelector('.pn-kg'); if (kg) kg.textContent = aboutKg(i.value, isEn); }));
}

// The correction that the program itself proposes beside a note: one click, then the body is built again.
async function applyNoticeFix(button) {
  const isEn = window.currentLang === 'en';
  const own = button.closest('li')?.querySelector('.pn-ask input');
  button.disabled = true;
  showLoading(isEn ? 'Applying the correction and building the body again…' : 'Wprowadzam poprawkę i buduję bryłę od nowa…');
  try {
    const res = await apiFetch('/api/notices/fix', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: button.dataset.code, state_version: currentState?.state_version ?? null, value: own ? Number(own.value) : null, skip: button.dataset.skip === '1' }) });
    const data = await res.json();
    if (!res.ok) throw new Error((data.detail && (isEn ? data.detail.en : data.detail.pl)) || `HTTP ${res.status}`);
    applyStateToUI(data);
  } catch (e) {
    window.logActivity(String(e.message || e), 'error');
    button.disabled = false;
  } finally {
    hideLoading();
  }
}

// --- Final-body check ("Sprawdź gotową bryłę"): voxel FEM on the finished mesh incl. internal core --------------
function renderFinalCheck(sm) {
  const box = document.getElementById('finalCheckResult');
  if (!box) return;
  const fc = sm && sm.final_check;
  const isEn = window.currentLang === 'en';
  if (!fc) {
    box.style.display = 'none';
    box.innerHTML = '';
    return;
  }
  box.style.display = 'block';
  if (fc.error) {
    box.className = 'fc-result fc-warn';
    box.innerHTML = `⚠️ ${escapeHtml((fc.verdict && (isEn ? fc.verdict.en : fc.verdict.pl)) || fc.error)}`;
    return;
  }
  const target = Number(fc.target_safety_factor ?? sm.target_safety_factor ?? 2.0);
  const verdict = fc.verdict || (fc.meets_target
    ? { status: 'pass', icon: '✅', pl: 'Wytrzyma.', en: 'Holds.' }
    : { status: 'incomplete', icon: '⚠️', pl: 'Nierozstrzygnięte: uruchom sprawdzenie ponownie.', en: 'Undecided: run the check again.' });
  const coarse = fc.safety_factor_coarse ?? sm.safety_factor_coarse;
  const f2 = (v) => (factorText(v, isEn) === '-' ? '-' : `${factorText(v, isEn)}×`);
  const goal = (v) => `${isEn ? v.toFixed(1) : v.toFixed(1).replace('.', ',')}×`;
  const whole = fc.exact?.sf_p98 ?? fc.sf_p98, first = fc.exact?.sf_max_excl ?? fc.sf_max_excl;
  const weakest = Number.isFinite(fc.spot?.factor) && fc.spot.factor < first ? fc.spot.factor : first;                 // the closer look decides, as in the verdict and the notes
  const hs = Array.isArray(fc.hotspot_mm) ? fc.hotspot_mm.map(v => Number(v).toFixed(0)).join(', ') : '-';
  box.className = 'fc-result fc-' + verdictTone(verdict);
  const L = isEn
    ? { title: 'Finished body', est: 'optimiser estimate', worst: 'weakest spot', at: 'at', path: 'load path', ok: 'OK', broken: 'BROKEN', loose: 'loose parts', src: 'SF source: finished body' }
    : { title: 'Gotowa bryła', est: 'szacunek optymalizacji', worst: 'najsłabsze miejsce', at: 'w', path: 'droga obciążenia', ok: 'OK', broken: 'PRZERWANA', loose: 'luźne kawałki', src: 'SF z gotowej bryły' };
  const scaleInfo = (fc.scale && fc.scale.real_scale)
    ? (() => {
        const massVal = Number(fc.real_mass_kg);
        const massStr = Number.isFinite(massVal)
          ? (massVal >= 1000 ? `${(massVal / 1000).toFixed(1)} t` : `${massVal.toFixed(1)} kg`)
          : '';
        const hReal = fc.scale.h_real_mm != null ? ` • h ${escapeHtml(fc.scale.h_real_mm)} mm` : '';
        return `<div class="fc-muted">${isEn ? 'real object' : 'obiekt'} 1:${escapeHtml(fc.scale.model_scale)}${massStr ? ` • ${massStr}` : ''}${hReal}</div>`;
      })()
    : '';
  const fmtForce = (n) => {
    const val = Number(n);
    if (!Number.isFinite(val)) return '-';
    return Math.abs(val) >= 1000 ? `${(val / 1000).toFixed(1)} kN` : `${val.toFixed(0)} N`;
  };
  const climateParts = [];
  if (fc.climate && fc.climate.snow) {
    climateParts.push(`${isEn ? 'snow' : 'śnieg'} ${fmtForce(fc.climate.snow.force_n)}`);
  }
  if (fc.climate && fc.climate.wind) {
    const wf = fc.climate.wind.force_n_plus ?? fc.climate.wind.force_n_minus;
    climateParts.push(`${isEn ? 'wind' : 'wiatr'} ±${fmtForce(wf)}`);
  }
  const climateInfo = climateParts.length
    ? `<div class="fc-muted">${isEn ? 'climate' : 'klimat'}: ${escapeHtml(climateParts.join(' • '))}</div>`
    : '';
  const supportDofsInfo = Array.isArray(fc.support_dofs) && fc.support_dofs.length
    ? `<div class="fc-muted">${isEn ? 'bearings' : 'łożyska'}: ${fc.support_dofs.map(s => `${escapeHtml(s.zone)} [${escapeHtml(s.fixed_dofs)}]`).join(', ')}</div>`
    : '';
  const eModeInfo = (fc.e_mode && fc.e_mode.applied && fc.e_mode.applied !== 'short')
    ? `<div class="fc-muted">E (${escapeHtml(fc.e_mode.applied)}): ${escapeHtml(fc.e_mode.E_used_mpa)} MPa</div>`
    : '';
  let coatingInfo = '';
  if (fc.coating && typeof fc.coating === 'object') {
    const ct = fc.coating;
    const outPct = Number(ct.wrinkling_points_out_of_range_pct ?? 0);
    const wrinkText = ct.wrinkling_sf !== undefined && ct.wrinkling_sf !== null
      ? ` • ${isEn ? 'wrinkling' : 'pofałdowanie'} ${f2(ct.wrinkling_sf)}` +
        (outPct > 0
          ? ` (${isEn ? 'in range' : 'w zakresie'}: ${f2(ct.wrinkling_sf_in_range)}, ${outPct.toFixed(0)}% ${isEn ? 'out of Allen range' : 'poza zakresem Allena'})`
          : '')
      : '';
    const coatMassG = Number(ct.coating_mass_g);
    const totalMassNote = (fc.scale && fc.scale.real_scale && Number.isFinite(Number(fc.real_mass_kg)) && Number.isFinite(coatMassG))
      ? ` • ${isEn ? 'total mass' : 'masa całkowita'}: ${(Number(fc.real_mass_kg) + coatMassG / 1000).toFixed(2)} kg`
      : (Number.isFinite(coatMassG) ? ` • ${coatMassG.toFixed(1)} g` : '');
    const coatWarn = Array.isArray(ct.warnings) && ct.warnings.length
      ? `<div class="fc-muted">⚠️ ${escapeHtml(ct.warnings.join(' | '))}</div>`
      : '';
    coatingInfo =
      `<div class="fc-muted">${isEn ? 'Coating' : 'Powłoka'}: SF <strong>${f2(ct.sf_coating)}</strong>` +
      (ct.tau_interface_max_mpa != null ? ` • τ<sub>max</sub> ${Number(ct.tau_interface_max_mpa).toFixed(2)} MPa` : '') +
      (ct.delamination_ok === false ? ' ❌ delamination' : (ct.delamination_ok === true ? ' ✅' : '')) +
      wrinkText + totalMassNote + `</div>` + coatWarn;
  }
  const vmRefNote = fc.strength_criterion === 'tsai_wu' ? ' <span class="fc-muted">(ref.)</span>' : '';
  let orthotropicInfo = '';
  if (fc.orthotropic && typeof fc.orthotropic === 'object') {
    const ort = fc.orthotropic;
    if (ort.error) {
      orthotropicInfo = `<div class="fc-muted">⚠️ ${isEn ? 'Orthotropic' : 'Ortotropia'}: ${escapeHtml(ort.error)}</div>`;
    } else {
      const delamRisk = ort.delamination_risk_pct !== undefined && ort.delamination_risk_pct !== null
        ? ` • ${isEn ? 'delamination risk' : 'ryzyko delaminacji'} ${Number(ort.delamination_risk_pct).toFixed(1)}%`
        : '';
      const ortIcon = ort.ok === false ? '❌' : (ort.ok === true ? '✅' : 'ℹ️');
      orthotropicInfo =
        `<div class="fc-muted">${ortIcon} Tsai-Wu: <strong>${f2(ort.sf_tsai_wu_p98)}</strong> / ${goal(target)}` +
        (ort.sf_tsai_wu_max_excl != null ? ` (min ${f2(ort.sf_tsai_wu_max_excl)})` : '') +
        `${delamRisk}</div>`;
    }
  }
  let bucklingInfo = '';
  if (fc.buckling && typeof fc.buckling === 'object') {
    const bk = fc.buckling;
    const bkTarget = Number(bk.target ?? target);
    const bkIcon = bk.ok === true ? '✅' : (bk.ok === false ? '❌' : '⚠️');
    const lamStr = bk.lambda_crit !== undefined && bk.lambda_crit !== null && Number.isFinite(Number(bk.lambda_crit))
      ? f2(bk.lambda_crit)
      : (isEn ? 'inconclusive' : 'nierozstrzygnięte');
    const sure = Array.isArray(bk.range) && Number.isFinite(bk.range[0]) ? f2(bk.range[0]) : null;
    const vague = bk.ok == null && Array.isArray(bk.range) && !(bk.range[0] > 0 && bk.range[1] <= 10 * bk.range[0]) && !(bk.range[0] >= bkTarget);      // the range says nothing
    const bkWarn = vague ? (isEn ? ', not settled' : ', nie rozstrzyga') : bk.ok == null && sure ? (isEn ? `, for certain only ${sure}` : `, na pewno tylko ${sure}`) : bk.error || bk.warning ? ` (${escapeHtml(bk.error || bk.warning)})` : '';
    bucklingInfo =
      `<div class="fc-muted">${bkIcon} ${isEn ? 'Buckling' : 'Wyboczenie'} λ<sub>crit</sub>: ` +
      `<strong>${lamStr}</strong> / ${goal(bkTarget)}${bkWarn}</div>`;
  }
  let fatigueInfo = '';
  if (fc.fatigue && typeof fc.fatigue === 'object') {
    const ft = fc.fatigue;
    const ftSf = ft.sf_goodman_p98 ?? fc.fatigue_sf_p98;
    const ftTarget = Number(ft.target ?? target);
    const ftIcon = ft.ok === true ? '✅' : (ft.ok === false ? '❌' : 'ℹ️');
    const cyc = Number(ft.n_cycles);
    const cycStr = Number.isFinite(cyc) && cyc > 0
      ? (cyc >= 1e6 ? `${(cyc / 1e6).toFixed(0)}M` : (cyc >= 1e3 ? `${(cyc / 1e3).toFixed(0)}k` : String(cyc)))
      : '';
    fatigueInfo =
      `<div class="fc-muted">${ftIcon} ${isEn ? 'Fatigue' : 'Zmęczenie'}${cycStr ? ` (${cycStr})` : ''}: ` +
      `SF <strong>${f2(ftSf)}</strong> / ${goal(ftTarget)}</div>`;
  }
  box.innerHTML =
    `<div class="fc-main">${escapeHtml(verdict.icon)} <strong>${escapeHtml(plainCases(isEn ? verdict.en : verdict.pl, isEn))}</strong></div>` +
    (verdict.call?.options?.buckling === 'exact' ? `<button type="button" class="btn btn-sm" style="margin-top:5px;" onclick="runFinalCheck({ buckling: 'exact' })">${isEn ? 'Calculate buckling exactly' : 'Policz wyboczenie dokładnie'}</button>` : '') +
    (Number(verdict.call?.options?.h_mm) > 0 ? `<button type="button" class="btn btn-sm" style="margin-top:5px;" onclick="runFinalCheck({ h_mm: ${Number(verdict.call.options.h_mm)} })">${isEn ? 'Calculate on a finer grid' : 'Policz na gęstszej siatce'}</button>` : '') +
    `<div>${L.title}: <strong>${f2(whole)}</strong>${vmRefNote} / ${goal(target)} ` +
    `<span class="fc-muted">(${L.est} ${f2(coarse)})</span></div>` +
    `<div>${L.worst}: <strong>${f2(weakest)}</strong> ${L.at} [${escapeHtml(hs)}] mm</div>` +
    `<div>${L.path}: <strong>${fc.load_path_ok ? L.ok : L.broken}</strong>` +
    (fc.loose_parts ? ` • ${L.loose}: <strong>${escapeHtml(String(fc.loose_parts))}</strong>` : '') + `</div>` +
    scaleInfo +
    climateInfo +
    supportDofsInfo +
    eModeInfo +
    coatingInfo +
    orthotropicInfo +
    bucklingInfo +
    fatigueInfo +
    (Array.isArray(fc.not_modelled) && fc.not_modelled.length ? `<div>⚠️ ${isEn ? 'not modelled' : 'nie uwzględniono'}: ${escapeHtml(fc.not_modelled.join(', '))}</div>` : '') +
    (fc.support_warning ? `<div>⚠️ ${escapeHtml(fc.support_warning)}</div>` : '') +
    (fc.warning ? `<div>⚠️ ${escapeHtml(fc.warning)}</div>` : '') +
    (Array.isArray(fc.load_cases) && fc.load_cases.length > 1
      ? `<div class="fc-muted">${isEn ? 'load cases' : 'przypadki'}: ` +
        fc.load_cases.map(c => `${escapeHtml(plainCases(c.name, isEn))} ${f2(c.sf_p98)}${c.name === fc.governing_case ? ' ◀' : ''}`).join(' • ') + `</div>`
      : '') +
    `<div class="fc-muted">h ${escapeHtml(fc.h_mm)} mm • ${escapeHtml(fc.elements)} el. • ${escapeHtml(fc.time_s)} s` +
    (sm.sf_source === 'final_body' ? ` • ${L.src}` : '') + `</div>`;
}

// D10 contract: ok=False always takes precedence; ok=None is 'unassessed' (grey/yellow, NEVER green).
// Warning codes must be read from checks.windows_reliability.code, never parsed from warning text.
window.classifyCoatingAuditStatus = function classifyCoatingAuditStatus(audit) {
  const isEn = window.currentLang === 'en';
  const relCode = audit?.checks?.windows_reliability?.code || null;
  if (!audit || typeof audit !== 'object') {
    return { level: 'unassessed', label: isEn ? 'Not assessed' : 'Nieocenione', color: 'var(--warn-text, #f59e0b)', code: null };
  }
  if (audit.ok === false) {
    return { level: 'bad', label: isEn ? 'Failed' : 'Niezgodny', color: 'var(--bad-text, #ef4444)', code: relCode };
  }
  if (audit.ok === null || audit.ok === undefined) {
    return {
      level: 'unassessed',
      label: relCode === 'WINDOWS_OFF_AXIS'
        ? (isEn ? 'Not assessed (off-axis)' : 'Nieocenione (ukośne ścianki)')
        : (isEn ? 'Not assessed' : 'Nieocenione'),
      color: 'var(--warn-text, #f59e0b)',
      code: relCode,
    };
  }
  if (audit.resolution_ok === false) {
    return { level: 'warn', label: isEn ? 'Passed (coarse grid)' : 'OK (zgrubna siatka)', color: 'var(--warn-text, #f59e0b)', code: relCode };
  }
  return { level: 'ok', label: isEn ? 'Passed' : 'Zgodny', color: 'var(--ok-text, #10b981)', code: relCode };
};

// Automatic per-release NEW badges: synced from /api/health (major.minor match keeps 1.4.0 badges on 1.4.x).
window.BIOTOP_CURRENT_FEATURE_RELEASE = '1.6.0';
window.syncNewFeatureBadges = function syncNewFeatureBadges(releaseTag = window.BIOTOP_CURRENT_FEATURE_RELEASE) {
  const isEn = window.currentLang === 'en';
  const activeTag = String(releaseTag || '').trim();
  const activeMinor = activeTag.split('.').slice(0, 2).join('.');
  document.querySelectorAll('[data-new-in]').forEach((el) => {
    el.querySelectorAll('.new-feature-badge[data-auto-badge="1"]').forEach((b) => b.remove());
    const itemTag = String(el.getAttribute('data-new-in') || '').trim();
    const itemMinor = itemTag.split('.').slice(0, 2).join('.');
    if (activeTag && (itemTag === activeTag || (activeMinor && itemMinor === activeMinor))) {
      const badge = document.createElement('span');
      badge.className = 'new-feature-badge';
      badge.setAttribute('data-auto-badge', '1');
      badge.title = isEn ? `New in v${itemTag}` : `Nowość w wersji ${itemTag}`;
      badge.textContent = isEn ? '✨ NEW' : '✨ NOWOŚĆ';
      el.appendChild(badge);
    }
  });
};

let _lastCoatingAuditPayload = null;
let _lastDeformationField = null;
let _breathingActive = false;

window.onCoatingProcessChanged = function onCoatingProcessChanged() {
  const proc = document.getElementById('coatProcessSelect')?.value || 'electroplating';
  const dipWrap = document.getElementById('coatDipModeWrap');
  if (dipWrap) dipWrap.style.display = proc === 'dip_coating' ? 'block' : 'none';
};

window.runCoatingAuditFromUI = async function runCoatingAuditFromUI() {
  const box = document.getElementById('coatingAuditResult');
  const proc = document.getElementById('coatProcessSelect')?.value || 'electroplating';
  const matId = document.getElementById('coatMaterialSelect')?.value || 'cu_acid_electroplated';
  const tNom = Math.max(0.005, parseFloat(document.getElementById('coatThicknessMm')?.value) || 0.05);
  const dipMode = document.getElementById('coatDipModeSelect')?.value || 'dip_strut_coat';
  const params = { material: matId, t_nom_mm: tNom };
  if (proc === 'dip_coating') params.dip_mode = dipMode;
  if (box) { box.style.display = 'block'; box.innerHTML = '⏳ Audyt powłoki w toku...'; }
  try {
    const resp = await apiFetch('/api/coating/audit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ process: proc, params }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    _lastCoatingAuditPayload = data;
    const st = window.classifyCoatingAuditStatus(data);
    const warns = Array.isArray(data.warnings) && data.warnings.length
      ? `<div style="color:var(--warn-text, #f59e0b); margin-top:4px;">⚠️ ${escapeHtml(data.warnings.slice(0, 3).join(' | '))}</div>`
      : '';
    const mapBtns = [];
    if (data.maps?.vertex?.coating_thickness_ratio) {
      mapBtns.push('<button type="button" class="btn btn-sm" onclick="applyLastCoatingMap(\'coating_thickness\')">🗺️ Grubość Faradaya</button>');
    }
    if (data.maps?.vertex?.spray_visibility_ratio) {
      mapBtns.push('<button type="button" class="btn btn-sm" onclick="applyLastCoatingMap(\'spray_visibility\')">🎯 Cień natrysku</button>');
    }
    if (data.maps?.vertex?.r_min_mm) {
      mapBtns.push('<button type="button" class="btn btn-sm" onclick="applyLastCoatingMap(\'r_min\')">📐 Mapa R_min</button>');
    }
    if (box) {
      box.style.display = 'block';
      box.innerHTML =
        `<div style="font-weight:700; color:${st.color};">${escapeHtml(st.label)}` +
        (st.code ? ` <code>${escapeHtml(st.code)}</code>` : '') +
        ` • ${escapeHtml(String(data.time_s ?? '-'))} s</div>` +
        warns +
        (mapBtns.length ? `<div style="display:flex; flex-wrap:wrap; gap:4px; margin-top:6px;">${mapBtns.join('')}</div>` : '');
    }
  } catch (err) {
    if (box) { box.style.display = 'block'; box.innerHTML = `❌ ${escapeHtml(err.message || String(err))}`; }
  }
};

window.applyLastCoatingMap = function applyLastCoatingMap(mode) {
  if (!_lastCoatingAuditPayload || !wowFx || !mainMesh) return;
  const vmap = _lastCoatingAuditPayload.maps?.vertex || {};
  const enc = mode === 'spray_visibility' ? vmap.spray_visibility_ratio
    : (mode === 'r_min' ? vmap.r_min_mm : vmap.coating_thickness_ratio);
  const arr = wowFx.decodeFloat32B64(enc);
  if (arr) wowFx.applyVertexScalarMap(mainMesh, arr, mode);
};

window.applyCoatingModifierFromUI = async function applyCoatingModifierFromUI(modifier) {
  const box = document.getElementById('coatingAuditResult');
  if (box) { box.style.display = 'block'; box.innerHTML = `⏳ Stosuję ${escapeHtml(modifier)}...`; }
  try {
    const resp = await apiFetch('/api/coating/apply', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ modifier, params: {} }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    const bodyWarn = (data.bodies_after !== undefined && data.bodies_before !== undefined && data.bodies_after !== data.bodies_before)
      ? `<div style="color:var(--bad-text, #ef4444); margin-top:4px;">⚠️ Uwaga: liczba brył zmieniła się z ${data.bodies_before} na ${data.bodies_after}!</div>`
      : '';
    if (box) {
      box.innerHTML = `<div>✅ Zastosowano <strong>${escapeHtml(modifier)}</strong></div>${bodyWarn}` +
        (data.warning ? `<div style="color:var(--warn-text, #f59e0b);">⚠️ ${escapeHtml(data.warning)}</div>` : '');
    }
    if (typeof loadActiveView === 'function') await loadActiveView(true);
  } catch (err) {
    if (box) { box.style.display = 'block'; box.innerHTML = `❌ ${escapeHtml(err.message || String(err))}`; }
  }
};

function getFinalCheckExtraOptions() {
  const opts = {};
  const printAxis = document.getElementById('selFcPrintAxis')?.value || '';
  if (printAxis) opts.orthotropic_print_axis = printAxis;
  if (document.getElementById('chkFcBuckling')?.checked) Object.assign(opts, { buckling_modes: 3, buckling: 'exact' });
  const fatVal = document.getElementById('selFcFatigue')?.value || '';
  if (fatVal && Number.isFinite(Number(fatVal)) && Number(fatVal) > 0) {
    opts.fatigue_cycles = Number(fatVal);
  }
  return opts;
}

window.runFinalCheckWithCoatingAndDeformation = async function runFinalCheckWithCoatingAndDeformation() {
  const box = document.getElementById('coatingAuditResult');
  const proc = document.getElementById('coatProcessSelect')?.value || 'electroplating';
  const matId = document.getElementById('coatMaterialSelect')?.value || 'cu_acid_electroplated';
  const tNom = Math.max(0.005, parseFloat(document.getElementById('coatThicknessMm')?.value) || 0.05);
  if (box) { box.style.display = 'block'; box.innerHTML = '⏳ MES z powłoką + pole deformacji...'; }
  try {
    const resp = await apiFetch('/api/final_check', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        coating: { material_id: matId, process: proc, t_nom_mm: tNom },
        export_deformation_field: true,
        ...getFinalCheckExtraOptions(),
      }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    const fc = data.final_check || {};
    _lastDeformationField = fc.deformation_field || null;
    if (data.state && typeof applyStateToUI === 'function') applyStateToUI(data.state);
    if (box) {
      box.style.display = 'block';
      box.innerHTML = `<div>✅ MES powłoki gotowy • SF powłoki: <strong>${fc.coating?.sf_coating ?? '-'}</strong></div>` +
        (_lastDeformationField ? '<button type="button" class="btn btn-sm" style="margin-top:6px;" onclick="toggleBreathingDeformation()">🫁 Pokaż/Ukryj Oddychającą Konstrukcję</button>' : '');
    }
  } catch (err) {
    if (box) { box.style.display = 'block'; box.innerHTML = `❌ ${escapeHtml(err.message || String(err))}`; }
  }
};

window.toggleBreathingDeformation = function toggleBreathingDeformation() {
  if (!wowFx || !mainMesh) return;
  _breathingActive = !_breathingActive;
  if (!_breathingActive || !_lastDeformationField) {
    _breathingActive = false;
    wowFx.setBreathingDeformation(mainMesh, null, { enabled: false });
    return;
  }
  wowFx.setBreathingDeformation(mainMesh, _lastDeformationField, { mode: 'static', scale: 25, enabled: true });
};

let _fetchStateInFlight = null;
let _fetchStateQueued = false;
async function fetchState(refitCamera = false, opts = {}) {
  const force = Boolean(opts && opts.force);
  if (!force && isBusyAction) return null;
  if (_fetchStateInFlight) {
    _fetchStateQueued = true;
    return _fetchStateInFlight;
  }
  _fetchStateInFlight = (async () => {
    try {
      const stRes = await apiFetch('/api/state');
      if (!stRes.ok) return null;
      const stData = await stRes.json();
      if (!force && isBusyAction) return stData;
      const sameProject = currentState?.spec?.project_name === stData.spec?.project_name;
      if (
        !force &&
        window.hasPendingParamChanges &&
        !window.autoRebuildEnabled &&
        sameProject &&
        !stData.active_operation &&
        stData.active_stage === currentState?.active_stage
      ) {
        if (stData.state_version !== undefined) lastSeenStateVersion = stData.state_version;
        return stData;
      }
      applyStateToUI(stData, Boolean(refitCamera) || !sameProject);
      return stData;
    } catch (_e) {
      return null;
    } finally {
      _fetchStateInFlight = null;
      if (_fetchStateQueued) {
        _fetchStateQueued = false;
        setTimeout(() => {
          if (!isBusyAction) fetchState(false);
        }, 120);
      }
    }
  })();
  return _fetchStateInFlight;
}
window.fetchState = fetchState;

let _sseSource = null;
function startSseVersionStream() {
  if (typeof EventSource === 'undefined' || _sseSource) return;
  try {
    _sseSource = new EventSource('/api/events');
    _sseSource.addEventListener('version', (ev) => {
      try {
        const msg = JSON.parse(ev.data || '{}');
        const seenVer = lastSeenStateVersion ?? currentState?.state_version ?? 0;
        if (typeof msg.state_version === 'number' && msg.state_version > seenVer) {
          fetchState(false);
        }
      } catch (_e) {}
    });
    _sseSource.onerror = () => {
      try { _sseSource?.close(); } catch (_e) {}
      _sseSource = null;
    };
  } catch (_e) {
    _sseSource = null;
  }
}

// --- Editable zones & Click-on-Mesh raycaster (Tor A2) ---
let _editingZoneIdx = -1;
let _clickOnMeshActive = false;

window.startEditZone = function startEditZone(idx) {
  _editingZoneIdx = idx;
  if (currentState?.spec) renderZonesList(currentState.spec);
};
window.cancelEditZone = function cancelEditZone() {
  _editingZoneIdx = -1;
  if (currentState?.spec) renderZonesList(currentState.spec);
};
window.applyEditedZone = function applyEditedZone(idx) {
  if (!currentState?.spec?.zones?.[idx]) return;
  const z = currentState.spec.zones[idx];
  z.center = [
    parseFloat(document.getElementById(`editZoneX_${idx}`)?.value) || 0,
    parseFloat(document.getElementById(`editZoneY_${idx}`)?.value) || 0,
    parseFloat(document.getElementById(`editZoneZ_${idx}`)?.value) || 0,
  ];
  z.radius = Math.max(1, parseFloat(document.getElementById(`editZoneR_${idx}`)?.value) || z.radius || 8);
  z.height = Math.max(1, parseFloat(document.getElementById(`editZoneH_${idx}`)?.value) || z.height || 10);
  const roleSel = document.getElementById(`editZoneRole_${idx}`)?.value;
  if (roleSel) z.role = roleSel;
  _editingZoneIdx = -1;
  renderZonesList(currentState.spec);
  if (typeof window.scheduleRebuild === 'function') window.scheduleRebuild(false);
};
window.deleteZoneByIndex = function deleteZoneByIndex(idx) {
  if (!currentState?.spec?.zones) return;
  currentState.spec.zones.splice(idx, 1);
  _editingZoneIdx = -1;
  renderZonesList(currentState.spec);
  if (typeof window.scheduleRebuild === 'function') window.scheduleRebuild(false);
};
window.addNewZoneInline = function addNewZoneInline() {
  if (!currentState?.spec) return;
  if (!Array.isArray(currentState.spec.zones)) currentState.spec.zones = [];
  const role = document.getElementById('clickOnMeshRoleSelect')?.value || 'anchor';
  const n = currentState.spec.zones.length + 1;
  currentState.spec.zones.push({
    name: `${role}_${n}`,
    role,
    shape: 'cylinder',
    center: [0, 0, 0],
    radius: 8,
    hole_radius: 0,
    height: 10,
    axis: 'z',
    force_vector: role === 'load' ? [0, 0, -250] : [0, 0, 0],
  });
  _editingZoneIdx = currentState.spec.zones.length - 1;
  renderZonesList(currentState.spec);
};
window.toggleClickOnMeshMode = function toggleClickOnMeshMode() {
  _clickOnMeshActive = !_clickOnMeshActive;
  const btn = document.getElementById('btnClickOnMeshZone');
  if (btn) btn.classList.toggle('btn-active', _clickOnMeshActive);
};
function handleClickOnMeshHit(pt, normalInfo = null) {
  const role = document.getElementById('clickOnMeshRoleSelect')?.value || 'anchor';
  const axis = (normalInfo && normalInfo.axis) ? normalInfo.axis : 'z';
  const nVec = (normalInfo && Array.isArray(normalInfo.normal)) ? normalInfo.normal : [0, 0, 1];
  if (role === 'custom_cut') {
    const axEl = document.getElementById('customCutAxisSelect');
    const offEl = document.getElementById('inpCustomCutOffsetMm');
    const axIdx = axis === 'x' ? 0 : (axis === 'y' ? 1 : 2);
    if (axEl) axEl.value = axis;
    if (offEl) offEl.value = String(pt[axIdx]);
    _clickOnMeshActive = false;
    document.getElementById('btnClickOnMeshZone')?.classList.remove('btn-active');
    return;
  }
  if (!currentState?.spec) return;
  if (externalBody.addFromClick(pt, role, nVec)) return;
  if (!Array.isArray(currentState.spec.zones)) currentState.spec.zones = [];
  const n = currentState.spec.zones.length + 1;
  // Orient load force inward along negative surface normal when clicking a face
  const forceVec = role === 'load'
    ? [Math.round(-nVec[0] * 250), Math.round(-nVec[1] * 250), Math.round(-nVec[2] * 250)]
    : [0, 0, 0];
  currentState.spec.zones.push({
    name: `${role}_${n}`,
    role,
    shape: 'cylinder',
    center: pt,
    radius: 8,
    hole_radius: 0,
    height: 10,
    axis,
    force_vector: forceVec,
  });
  renderZonesList(currentState.spec);
  if (typeof showAgToast === 'function') {
    showAgToast(`Dodano strefę ${role}_${n} (oś ${axis.toUpperCase()} po normalnej)`, 'ok', 2800);
  }
  if (typeof window.scheduleRebuild === 'function') window.scheduleRebuild(false);
}

// --- S3: AI Connection Test, Vision Warning, Pause & Steer, Best-So-Far & 2D Annotator ---
window.updateAiVisionWarning = function updateAiVisionWarning(providerMeta) {
  const banner = document.getElementById('aiVisionWarnBanner');
  if (!banner) return;
  const noVision = providerMeta && providerMeta.supports_vision === false;
  banner.style.display = noVision ? 'block' : 'none';
  if (noVision) {
    banner.textContent = `⚠️ Wybrany silnik (${providerMeta.id || 'AI'}) nie obsługuje obrazów (Vision) — krytyk 4 rzutów użyje wyłącznie metryk liczbowych.`;
  }
};

// Auto-update Vision warning banner whenever provider selector changes
if (typeof document !== 'undefined') {
  const _bindVisionWarn = () => {
    ['aiProviderSelect', 'quickProviderSelect'].forEach((selId) => {
      const el = document.getElementById(selId);
      if (!el || el.dataset.visionWarnBound) return;
      el.dataset.visionWarnBound = '1';
      el.addEventListener('change', () => {
        const prov = el.value;
        const st = (typeof aiProvidersStatus !== 'undefined' && aiProvidersStatus && aiProvidersStatus[prov])
          || (currentState && currentState.ai_status && currentState.ai_status[prov])
          || null;
        if (st) window.updateAiVisionWarning({ id: prov, supports_vision: st.supports_vision });
      });
    });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', _bindVisionWarn);
  else setTimeout(_bindVisionWarn, 0);
}

window.testAiConnectionFromSettings = async function testAiConnectionFromSettings() {
  const isEn = window.currentLang === 'en';
  const sel = document.getElementById('aiProviderSelect') || document.getElementById('quickProviderSelect');
  const prov = sel?.value || 'claude_cli';
  const out = document.getElementById('aiConnectionTestResult');
  if (out) { out.style.display = 'inline-block'; out.textContent = isEn ? `⏳ Testing ${prov}…` : `⏳ Testuję ${prov}…`; }
  try {
    const r = await apiFetch('/api/ai/test_connection', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ provider: prov }),
    });
    const d = await r.json();
    if (out) out.textContent = d.message || (d.ok ? 'OK' : (isEn ? 'Error' : 'Błąd'));
    window.updateAiVisionWarning({ id: prov, supports_vision: d.supports_vision });
    if (typeof showAgToast === 'function') showAgToast(d.message || prov, d.ok ? 'ok' : 'warn', 4000);
  } catch (e) {
    if (out) out.textContent = `❌ ${isEn ? 'Test failed' : 'Błąd testu'}: ${e.message}`;
  }
};

window.pauseActiveAiJob = async function pauseActiveAiJob() {
  const job = await orderAiJob('pause');
  if (!job) return;
  syncJobButtons(job);
  showAgToast(job.paused ? 'Wstrzymano pętlę — dopisz wskazówkę lub wznów' : translateLabel('Pętla już się skończyła'), 'warn', 3500);
};

window.resumeActiveAiJob = async function resumeActiveAiJob() {
  const job = await orderAiJob('resume');
  if (job) syncJobButtons(job);
};

window.steerActiveAiJob = async function steerActiveAiJob() {
  const inp = document.getElementById('inpAiSteer');
  const txt = (inp?.value || '').trim();
  if (!txt) { inp?.focus(); return; }
  const job = await orderAiJob('steer', { instruction: txt, resume: true });
  if (!job) return;
  if (inp) inp.value = '';
  syncJobButtons({ ...job, status: 'running' });
  showAgToast('Wysłano wskazówkę do kolejnej iteracji', 'ok', 3200);
};

window.restoreBestAiJob = async function restoreBestAiJob() {
  const isEn = window.currentLang === 'en';
  const job = await orderAiJob('restore_best');
  if (!job) return;
  await fetchState(true);
  await triggerParametricRebuild();                       // the server keeps the recipe of that version, the body has to be made again
  showAgToast(isEn ? `Best version is back (iteration ${job.best_iteration || '?'})` : `Przywrócono najlepszą wersję (iteracja ${job.best_iteration || '?'})`, 'ok', 3500);
};

window.openRefAnnotatorModal = function openRefAnnotatorModal() {
  let modal = document.getElementById('refAnnotatorModal');
  if (!modal) {
    modal = document.createElement('div');
    modal.id = 'refAnnotatorModal';
    modal.style.cssText = 'position:fixed;inset:0;z-index:9999;background:rgba(5,9,18,0.78);display:flex;align-items:center;justify-content:center;';
    modal.innerHTML = `
      <div style="background:#0f172a;border:1px solid #334155;border-radius:12px;padding:14px;width:min(680px,95vw);color:#e2e8f0;font-family:system-ui,sans-serif;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <strong>🎨 Szkicownik Adnotacji 2D (dla modelu Vision)</strong>
          <button type="button" id="btnCloseAnnotator" class="btn btn-sm">✕</button>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
          <button type="button" data-ann-color="#22c55e" class="btn btn-sm ann-col-btn">🟢 Kotwienie (anchor)</button>
          <button type="button" data-ann-color="#ef4444" class="btn btn-sm ann-col-btn">🔴 Siła (load)</button>
          <button type="button" data-ann-color="#3b82f6" class="btn btn-sm ann-col-btn">🔵 Strefa keep_out</button>
          <button type="button" id="btnAnnClear" class="btn btn-sm">Wyczyść</button>
          <button type="button" id="btnAnnApplyPrompt" class="btn btn-primary btn-sm" style="margin-left:auto;">Dopisz legendę do promptu</button>
        </div>
        <canvas id="refAnnotatorCanvas" width="640" height="360" style="width:100%;height:auto;background:#090d16;border:1px solid #334155;border-radius:8px;cursor:crosshair;touch-action:none;"></canvas>
      </div>`;
    document.body.appendChild(modal);
    let drawColor = '#22c55e', drawing = false;
    const cv = modal.querySelector('#refAnnotatorCanvas');
    const cctx = cv.getContext('2d');
    const counts = { '#22c55e': 0, '#ef4444': 0, '#3b82f6': 0 };
    modal.querySelectorAll('.ann-col-btn').forEach(btn => {
      btn.onclick = () => { drawColor = btn.dataset.annColor; };
    });
    const ptOf = (e) => {
      const r = cv.getBoundingClientRect();
      return [(e.clientX - r.left) * (cv.width / r.width), (e.clientY - r.top) * (cv.height / r.height)];
    };
    cv.addEventListener('pointerdown', (e) => {
      drawing = true;
      counts[drawColor] = (counts[drawColor] || 0) + 1;
      const [x, y] = ptOf(e);
      cctx.strokeStyle = drawColor;
      cctx.lineWidth = 4;
      cctx.lineCap = 'round';
      cctx.beginPath();
      cctx.moveTo(x, y);
    });
    cv.addEventListener('pointermove', (e) => {
      if (!drawing) return;
      const [x, y] = ptOf(e);
      cctx.lineTo(x, y);
      cctx.stroke();
    });
    window.addEventListener('pointerup', () => { drawing = false; });
    modal.querySelector('#btnAnnClear').onclick = () => {
      cctx.clearRect(0, 0, cv.width, cv.height);
      counts['#22c55e'] = 0; counts['#ef4444'] = 0; counts['#3b82f6'] = 0;
    };
    modal.querySelector('#btnCloseAnnotator').onclick = () => { modal.style.display = 'none'; };
    modal.querySelector('#btnAnnApplyPrompt').onclick = () => {
      const pEl = document.getElementById('aiPromptInput');
      if (pEl) {
        const note = `\n[Adnotacje 2D: zielone=${counts['#22c55e']} (kotwienia anchor), czerwone=${counts['#ef4444']} (wektory sił load), niebieskie=${counts['#3b82f6']} (keep_out)]`;
        pEl.value = (pEl.value || '') + note;
      }
      modal.style.display = 'none';
      if (typeof showAgToast === 'function') showAgToast('Dodano legendę adnotacji 2D do promptu', 'ok', 2800);
    };
  }
  modal.style.display = 'flex';
};

window.toggleTensegrityDualPreview = function toggleTensegrityDualPreview(forceOn = null) {
  const map = window._loadedAssemblyPartsMap;
  if (!map || !Array.isArray(map.__tendonMeshes)) {
    if (typeof showAgToast === 'function') showAgToast('Brak ścieżek cięgien TPU w aktywnym modelu', 'warn', 2800);
    return false;
  }
  const next = forceOn !== null ? !!forceOn : !(window._tensegrityGhostOn);
  window._tensegrityGhostOn = next;
  map.__tendonMeshes.forEach(m => {
    if (m && m.material) {
      m.visible = true;
      m.material.transparent = true;
      m.material.opacity = next ? 0.85 : 0.35;
      m.material.needsUpdate = true;
    }
  });
  return next;
};

// --- Architectural statics creators & geometry audit UI (Tor A2) ---
window.runArchCreatorFromUI = async function runArchCreatorFromUI(kind) {
  const box = document.getElementById('archCreatorResult');
  const map = {
    arch: ['/api/architectural/arch_support', {}],
    // a roof of 10 × 8.4 m, 3.4 m high, with one entrance; sizes in metres of the real object
    shell: ['/api/architectural/shell_formfind', { ellipse: [5, 4.2], crown_z: 3.4, thickness: 0.15, q_uniform: 1, eyes: [{ name: 'wejscie', center_xy: [0, -4.2], facing_deg: -90, width: 3, rise: 2.1, depth: 1.4 }], apply_to_state: true, stop_at_stage: 3 }],
    tree: ['/api/architectural/tree_support', {}],
  };
  const entry = map[kind];
  if (!entry) return;
  if (box) { box.style.display = 'block'; box.textContent = window.currentLang === 'en' ? '⏳ Looking for the form from the forces…' : '⏳ Szukam formy z sił…'; }
  try {
    const resp = await fetch(entry[0], {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(entry[1]),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    if (data.state && typeof applyStateToUI === 'function') applyStateToUI(data.state);
    else if (typeof fetchState === 'function') await fetchState();
    const isEn = window.currentLang === 'en', flat = data.summary?.flattest;
    const notes = (data.summary?.notices || []).map(n => ` ⚠️ ${isEn ? n.en : n.pl}`).join('');
    if (box && kind === 'shell') {
      box.textContent = (isEn ? '✅ Shell from equilibrium is the current project: 10 × 8.4 m, 3.4 m high, one entrance.' : '✅ Powłoka z równowagi sił jest bieżącym projektem: 10 × 8,4 m, wysokość 3,4 m, jedno wejście.')
        + (flat ? (isEn ? ` Factor against buckling at the flattest place, from the formula: about ${flat.factor.toFixed(1)}.` : ` Zapas na wyboczenie w najpłaszczejszym miejscu, ze wzoru: ok. ${flat.factor.toFixed(1).replace('.', ',')}.`) : '') + notes;
    } else if (box) box.textContent = kind === 'arch' ? (isEn ? '✅ The footbridge on an arch is the current project.' : '✅ Kładka na łuku jest bieżącym projektem.') : (isEn ? '✅ The roof on tree columns is the current project.' : '✅ Dach na kolumnach-drzewach jest bieżącym projektem.');
  } catch (err) {
    if (box) { box.style.display = 'block'; box.innerHTML = `❌ ${escapeHtml(err.message || String(err))}`; }
  }
};
window.runGeometryAuditFromUI = async function runGeometryAuditFromUI() {
  const box = document.getElementById('archCreatorResult');
  const isEn = window.currentLang === 'en';
  if (box) { box.style.display = 'block'; box.textContent = isEn ? '⏳ Looking for holes…' : '⏳ Szukam dziur…'; }
  try {
    const resp = await apiFetch('/api/audit/geometry', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    if (box) box.textContent = `${data.ok ? '✅' : '⚠️'} ${isEn ? data.en : data.pl}`;
  } catch (err) {
    if (box) { box.style.display = 'block'; box.innerHTML = `❌ ${escapeHtml(err.message || String(err))}`; }
  }
};
window.runPlateStressMapFromUI = async function runPlateStressMapFromUI() {
  const box = document.getElementById('archCreatorResult');
  if (box) { box.style.display = 'block'; box.innerHTML = '⏳ Mapa naprężeń płyty...'; }
  try {
    const resp = await apiFetch('/api/plate_stress_map');
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    if (box) box.innerHTML = `🗺️ Mapa gotowa` + (data.png_url ? ` • <a href="${escapeHtml(data.png_url)}" target="_blank">Otwórz PNG</a>` : '');
  } catch (err) {
    if (box) { box.style.display = 'block'; box.innerHTML = `❌ ${escapeHtml(err.message || String(err))}`; }
  }
};

// --- WOW Wave 2: Living Morphogenesis, D8/D9 Assembly Slider & Story Reel (.webm) ---
let _morphoAnimHandle = null;
window.playLivingMorphogenesis = async function playLivingMorphogenesis() {
  if (!wowFx || !mainMesh) return;
  if (_morphoAnimHandle) { cancelAnimationFrame(_morphoAnimHandle); _morphoAnimHandle = null; }
  try {
    const resp = await apiFetch('/api/morpho/growth_phase');
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    const phase = wowFx.decodeFloat32B64(data.growth_phase);
    if (!phase) return;
    const t0 = performance.now();
    const dur = 4200;
    const step = (now) => {
      const p = Math.min(1, (now - t0) / dur);
      wowFx.setMorphogenesisPhase(mainMesh, phase, p);
      if (p < 1) _morphoAnimHandle = requestAnimationFrame(step);
      else _morphoAnimHandle = null;
    };
    _morphoAnimHandle = requestAnimationFrame(step);
  } catch (_e) {}
};
window.recordWowStoryReel = async function recordWowStoryReel() {
  if (!wowFx || !renderer?.domElement) return;
  const aspect = document.getElementById('wowReelAspectSelect')?.value || '16:9';
  const btn = document.getElementById('btnWowStoryReel');
  if (btn) btn.textContent = '⏺ 6s...';
  try {
    await wowFx.recordStoryReel(renderer.domElement, { aspect, durationSec: 6 });
  } catch (err) {
    alert(err.message || String(err));
  } finally {
    if (btn) btn.textContent = '🎬 .webm';
  }
};
window.onWowAssemblySlider = function onWowAssemblySlider(val) {
  if (splitView?.posed) splitView.setMode('apart');
  const pct = Math.max(0, Math.min(100, Number(val) || 0));
  const lbl = document.getElementById('lblWowAssembly');
  if (lbl) lbl.textContent = `${pct}%`;
  const manifest = currentState?.solver_meta?.formwork_report?.demolding_sequence
    || currentState?.split_report?.assembly_manifest
    || null;
  if (
    currentState?.split_report?.parts?.length > 1
    && (!window._loadedAssemblyPartsMap || splitGroup.children.length === 0)
  ) {
    splitExplode = true;
    document.getElementById('btnExplodeSplit')?.classList.add('btn-active');
    if (mainMesh) mainMesh.visible = false;
    loadSplitParts(currentState.split_report, false);
    return;
  }
  if (wowFx && manifest && window._loadedAssemblyPartsMap) {
    wowFx.setAssemblyProgress(pct / 100, manifest, window._loadedAssemblyPartsMap);
  } else if (window._loadedAssemblyPartsMap?.__partMeshes?.length) {
    const scale = (pct / 100) * 1.4;
    for (const m of window._loadedAssemblyPartsMap.__partMeshes) {
      const rv = m.userData?._radialOffsetVec;
      const rest = m.userData?._restPos;
      if (rv && rest) {
        m.position.set(
          rest.x + rv.x * scale,
          rest.y + rv.y * scale,
          rest.z + rv.z * scale,
        );
      }
    }
  }
};

let _pendingInvalidImport = null;

function _renderSpecValidationUi(val, opts = {}) {
  const banner = document.getElementById('specValidationBanner');
  if (!banner) return;
  const errs = Array.isArray(val?.errors) ? val.errors : [];
  if (!errs.length) {
    banner.style.display = 'none';
    banner.innerHTML = '';
    _pendingInvalidImport = null;
    return;
  }
  const isEn = window.currentLang === 'en';
  const title = isEn
    ? '⚠️ Specification has validation errors — FEM results may be invalid:'
    : '⚠️ Specyfikacja zawiera błędy walidacji — wyniki MES mogą być niewiarygodne:';
  const btnLbl = isEn ? '⚠️ Compute despite errors' : '⚠️ Licz mimo błędów';
  const itemsHtml = errs.slice(0, 5).map(e => `<li>${escapeHtml(e)}</li>`).join('');
  banner.style.display = 'flex';
  banner.innerHTML =
    `<div class="svb-head"><span>${title}</span>` +
    `<button type="button" class="warn-dismiss-btn" title="${isEn ? 'Dismiss' : 'Zamknij'}" onclick="document.getElementById('specValidationBanner').style.display='none'">✕</button></div>` +
    `<ul>${itemsHtml}</ul>` +
    `<div class="svb-actions">` +
    `<button type="button" id="btnForceComputeInvalid" class="btn btn-sm" onclick="forceComputeDespiteValidationErrors()">${btnLbl}</button>` +
    `</div>`;
  if (opts.pendingImport) {
    _pendingInvalidImport = opts.pendingImport;
  }
}

window.renderSpecValidationBanner = (data) => {
  if (data && data.result_flag === 'invalid_spec' && data.validation && Array.isArray(data.validation.errors) && data.validation.errors.length) {
    _renderSpecValidationUi(data.validation);
  } else if (!_pendingInvalidImport) {
    _renderSpecValidationUi(null);
  }
};

window.showInvalidSpecOverride = (pendingImport, validation) => {
  _renderSpecValidationUi(validation, { pendingImport });
};

window.forceComputeDespiteValidationErrors = async () => {
  const isEn = window.currentLang === 'en';
  if (_pendingInvalidImport) {
    const pending = _pendingInvalidImport;
    _pendingInvalidImport = null;
    showLoading(isEn ? 'Computing despite validation errors...' : 'Liczenie mimo błędów walidacji...');
    try {
      const data = await postJson(pending.endpoint || '/api/import_subscription_json', pending.payload, isEn ? 'Import error' : 'Błąd importu');
      applyStateToUI(data, Boolean(pending.refitCamera));
      if (typeof pending.onApplied === 'function') pending.onApplied(data);
    } finally {
      hideLoading();
    }
    return;
  }
  await window.triggerParametricRebuild();
};

function syncEngineSwitchUI(engine) {
  const norm = (engine === 'v2') ? 'v2' : 'classic';
  const isEn = window.currentLang === 'en';
  document.querySelectorAll('.engine-switch-btn[data-engine]').forEach((btn) => {
    const active = btn.getAttribute('data-engine') === norm;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
  });
  const hint = norm === 'v2'
    ? (isEn
      ? 'v2 (beta): faster for beams, frames, trusses; lower RAM only when v2 also computes the mesh (solid_slicer outer body uses v2 even for gyroid/schwarz_d/voronoi infill; formwork_fill, hollow_shell / hollow_wall_mm, and geometric TPMS / organic patterns fall back to Classic mesh).'
      : 'v2 (beta): szybszy dla belek, ram i kratownic; mniej RAM tylko wtedy, gdy siatkę też liczy v2 (w solid_slicer bryła zewnętrzna idzie na v2 nawet przy gyroid/schwarz_d/voronoi; szalunek formwork_fill, skorupa hollow_shell / hollow_wall_mm oraz geometryczne TPMS i wzory organiczne wracają siatką na Classic).')
    : (isEn
      ? 'Classic: proven default for all shapes and 3D printing export.'
      : 'Classic: sprawdzony domyślny dla wszystkich kształtów i eksportu do druku 3D.');
  document.querySelectorAll('[data-engine-hint]').forEach((el) => {
    el.textContent = hint;
  });
}
window.syncEngineSwitchUI = syncEngineSwitchUI;

window.setComputeEngine = (engine) => {
  const norm = (engine === 'v2') ? 'v2' : 'classic';
  const el = document.getElementById('engineSelect');
  const prev = el ? el.value : 'classic';
  if (el) el.value = norm;
  syncEngineSwitchUI(norm);
  if (prev !== norm) scheduleRebuild();
};

function renderEngineFallbackBadges(sm) {
  const isEn = window.currentLang === 'en';
  const femUsed = sm?.engine_fem_used || '';
  const sdfUsed = sm?.engine_sdf_used || '';
  const hasEngineInfo = Boolean(sm && (femUsed || sdfUsed || sm.engine_used));
  const statusEl = document.getElementById('rightEngineComputedStatus');
  if (statusEl) {
    if (hasEngineInfo) {
      let computedTxt = '';
      if (femUsed === 'v2' && sdfUsed === 'v2') {
        computedTxt = isEn
          ? 'Computed: v2 (MG + sparse SDF)'
          : 'Policzono: v2 (MG + siatka blokowa)';
      } else if (femUsed === 'v2' && sdfUsed !== 'v2') {
        computedTxt = isEn
          ? 'Computed: FEM v2 + Classic mesh'
          : 'Policzono: MES v2 + siatka Classic';
      } else if (femUsed !== 'v2' && sdfUsed === 'v2') {
        computedTxt = isEn
          ? 'Computed: Classic FEM + sparse SDF'
          : 'Policzono: MES Classic + siatka blokowa';
      } else {
        computedTxt = isEn ? 'Computed: Classic' : 'Policzono: Classic';
      }
      statusEl.textContent = computedTxt;
      statusEl.style.display = 'block';
    } else {
      statusEl.textContent = '';
      statusEl.style.display = 'none';
    }
  }
  const show = Boolean(sm && sm.engine_requested === 'v2' && sm.engine_fallback_used);
  const partialSdfFallback = Boolean(show && femUsed === 'v2' && sdfUsed !== 'v2');
  const reason = isEn
    ? (sm?.engine_fallback_reason_en || sm?.engine_fallback_reason || '')
    : (sm?.engine_fallback_reason || '');
  const label = show
    ? (partialSdfFallback
      ? (isEn
        ? (reason ? `FEM v2, Classic mesh — ${reason}` : 'FEM v2, Classic mesh')
        : (reason ? `MES v2, siatka Classic — ${reason}` : 'MES v2, siatka Classic'))
      : (isEn
        ? (reason ? `computed with Classic engine — ${reason}` : 'computed with Classic engine')
        : (reason ? `policzone silnikiem Classic — ${reason}` : 'policzone silnikiem Classic')))
    : '';
  ['engineFallbackBadge', 'rightEngineFallbackBadge'].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    if (show) {
      el.textContent = label;
      el.style.display = id === 'rightEngineFallbackBadge' ? 'inline-block' : 'inline-flex';
    } else {
      el.textContent = '';
      el.style.display = 'none';
    }
  });
}

window.onToggleFinalCheckAuto = async (checked) => {
  const mode = checked ? 'auto' : 'off';
  if (currentState?.spec?.optimizer) {
    currentState.spec.optimizer.final_check = mode;
    currentState.spec.optimizer.final_check_by_user = true;
  }
  try {
    const res = await postJson('/api/final_check/config', { final_check: mode }, 'Błąd zapisu opcji sprawdzania gotowej bryły', { silent: true });
    if (res && res.state_version !== undefined && typeof lastSeenStateVersion === 'number') {
      lastSeenStateVersion = res.state_version;
    }
  } catch (err) {
    console.warn('onToggleFinalCheckAuto failed:', err);
  }
};

window.runFinalCheck = async (more = {}) => {
  const btn = document.getElementById('btnFinalCheck');
  const isEn = window.currentLang === 'en';
  if (btn) { btn.disabled = true; btn.dataset.label = btn.innerText; btn.innerText = isEn ? '⏳ Checking…' : '⏳ Liczę…'; }
  window.checkStopped = false;
  try {
    const data = await postJson('/api/final_check', { ...getFinalCheckExtraOptions(), ...more }, isEn ? 'Final-body check failed' : 'Błąd sprawdzania gotowej bryły', { silent: true });
    if (data && data.state) applyStateToUI(data.state, false);
  } catch (e) {
    if (!window.checkStopped && e?.name !== 'AbortError') alert(`${isEn ? 'The check failed' : 'Kontrola się nie udała'}: ${e.message || e}`);
  } finally {
    showCheck(null);
    if (btn) { btn.disabled = false; btn.innerText = btn.dataset.label || '🧪 Sprawdź gotową bryłę'; }
  }
};

window.renderFourViewPreview = async () => {
  const btn = document.getElementById('btnRenderPreviewSheet');
  const isEn = window.currentLang === 'en';
  const useGrid = Boolean(document.getElementById('chkPreviewGrid')?.checked);
  const url = useGrid
    ? `/api/preview_render?annotate_engineering_grid=true&lang=${isEn ? 'en' : 'pl'}`
    : `/api/preview_render?lang=${isEn ? 'en' : 'pl'}`;
  if (btn) {
    btn.disabled = true;
    btn.dataset.label = btn.innerText;
    btn.innerText = isEn ? '⏳ Rendering…' : '⏳ Renderuję…';
  }
  try {
    const resp = await apiFetch(url, { method: 'POST' });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    const imgUrl = safeUrl(data.preview_url);
    if (imgUrl) {
      const title = useGrid
        ? (isEn ? '4-View Engineering Sheet (Grid & Zones)' : 'Rzut 4-widokowy (Siatka pomiarowa i strefy)')
        : (isEn ? '4-View 3D Preview' : 'Rzut 4-widokowy 3D');
      openPreviewLightbox(imgUrl, title);
    }
    return data;
  } catch (err) {
    showAgToast(`❌ ${err?.message || err}`, 'err', 4500);
    return null;
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerText = btn.dataset.label || (isEn ? '📐 4-View Sheet' : '📐 Podgląd 4 rzutów');
    }
  }
};

window.runNextStage = async () => {
  if (!currentState) return;
  const cur = currentState.active_stage || 1;
  if (cur >= 4) return;
  const target = Math.min(4, cur + 1);
  await runStage(target, true);
};

window.runFullPipeline = async () => {
  await triggerParametricRebuild();
};

window.applyDimensionsStage1 = async () => {
  if (!currentState) return;
  const dx = Math.max(20, parseFloat(document.getElementById('inpDimX').value) || 160);
  const dy = Math.max(20, parseFloat(document.getElementById('inpDimY').value) || 120);
  const dz = Math.max(20, parseFloat(document.getElementById('inpDimZ').value) || 80);
  const preserve = document.getElementById('chkKeepBolts').checked;
  showLoading(`Etap 1: Skalowanie projektu do ${dx}×${dy}×${dz} mm...`);
  try {
    const spec = buildSpecFromControls(true);
    const data = await postJson('/api/stage/layout', {
      spec,
      target_size_mm: [dx, dy, dz],
      preserve_bolt_holes: preserve,
    }, 'Błąd skalowania');
    applyStateToUI(data, true);
  } finally {
    hideLoading();
  }
};

window.rescaleByFactor = async (factor) => {
  if (!currentState) return;
  const preserve = document.getElementById('chkKeepBolts').checked;
  showLoading(`Etap 1: Mnożenie wymiarów ×${factor}...`);
  try {
    const spec = buildSpecFromControls(true);
    const data = await postJson('/api/stage/layout', {
      spec,
      uniform_scale: factor,
      preserve_bolt_holes: preserve,
    }, 'Błąd skalowania');
    applyStateToUI(data, true);
  } finally {
    hideLoading();
  }
};

function splitStyleName(id) {
  const opt = document.querySelector(`#splitStyleSelect option[value="${id}"]`);
  return (opt?.textContent || id || '').replace(/^[^\p{L}]+/u, '').replace(/\s*\(.*\)$/, '');
}

// Why each seam is as it is, how to put the parts together and what the program wants the user to know.
function splitDetailsHtml(rep, isEn) {
  const L = o => escapeHtml(String((isEn ? o?.en : o?.pl) ?? ''));
  const line = (head, text) => `<div style="margin:3px 0; line-height:1.4;"><strong>${head}</strong> ${text}</div>`;
  const block = (title, body, open) => `<details class="split-details"${open ? ' open' : ''} style="font-size:0.73rem; margin-top:4px;"><summary style="cursor:pointer;">${title}</summary>${body}</details>`;
  const seams = Array.isArray(rep?.seams) ? rep.seams : [];
  const steps = Array.isArray(rep?.assembly_plan) ? rep.assembly_plan : [];
  const bad = rep?.assembly_verification?.ok === false;
  const inside = rep?.bone_core?.section_url ? `<figure style="margin:6px 0;"><img src="${escapeHtml(safeUrl(rep.bone_core.section_url))}" alt="" style="display:block; max-width:100%; max-height:260px; margin:0 auto;" /><figcaption style="font-size:0.7rem; color:var(--muted); text-align:center;">${isEn ? `Cut through part ${Number(rep.bone_core.section_part)}` : `Przekrój części ${Number(rep.bone_core.section_part)}`}</figcaption></figure>` : '';
  const ofCore = n => /^(bone_core|closed_hollows|drain_holes)/.test(n.code || ''), all = rep?.notices || [], core = all.filter(ofCore), first = core.filter(n => n.code === 'bone_core' || n.code === 'bone_core_print' || n.code === 'bone_core_time' || core.length === 1);
  let html = all.filter(n => !ofCore(n)).map(n => `<div style="font-size:0.73rem; line-height:1.4; color:var(--warn-text);">${L(n)}</div>`).join('');
  if (core.length) html += `<div style="font-size:0.73rem; line-height:1.4; margin-top:4px;">${first.map(n => `<div>${L(n)}</div>`).join('')}</div>${inside}`;
  if (core.length > first.length) html += block(isEn ? 'What is known about this middle' : 'Co wiadomo o tym środku', core.filter(n => !first.includes(n)).map(n => `<div style="margin:3px 0; line-height:1.4;">${L(n)}</div>`).join(''), false);
  if (!bad && steps.length) html += `<div style="font-size:0.73rem; color:var(--ok-text);">${isEn ? 'Every part fits the bed and goes into place without a collision (geometry check).' : 'Każda część mieści się na stole i wchodzi na miejsce bez kolizji (kontrola geometrii).'}</div>`;
  if (seams.length) {
    html += block(isEn ? `Seams (${seams.length}): why this joint` : `Szwy (${seams.length}): dlaczego takie łączenie`,
      seams.map(q => line(`${isEn ? 'Parts' : 'Części'} ${escapeHtml(q.parts.join(isEn ? ' and ' : ' i '))}:`, L(q.why) || L(q.name))).join(''), seams.length <= 6);
  }
  if (steps.length) html += block(isEn ? `Assembly (${steps.length} steps)` : `Składanie (kroki: ${steps.length})`, steps.map(q => line(`${q.step}.`, `${L(q.text)}${q.ok === false ? ' ⚠️' : ''}`)).join(''), false);
  return html;
}

const SPLIT_HINTS = {
  auto: ['Gałęzie dostają szew, który z nich wyrasta: pąk, lianę, kielich albo szew pancerza. Przez ażur i cienkie ścianki biegnie jedna wspólna fala. Przy każdym szwie program napisze dlaczego. Łączenie ustawia części, a wiąże je klej.',
    'Branches get a seam that grows from them: a bud, a liana, a calyx or a shell suture. One common wave runs through openwork and thin walls. At every seam the program says why. The joint lines the parts up, glue binds them.'],
  manual: ['Gdy łączenie gdzieś nie pasuje, program powie dlaczego i zaproponuje inne.', 'Where the joint does not fit, the program says why and proposes another.'],
  mix: ['Program rozdzieli zaznaczone łączenia po szwach. Jeden szew ma jedno łączenie.', 'The program shares the marked joints out over the seams. One seam has one joint.'],
  whole: ['Tnie całą bryłę w poprzek, jak w wersji 1.5. Dobre na proste belki, łuki ze zwornikiem i szalunki.', 'Cuts across the whole body, as in version 1.5. Good for straight beams, arches with a keystone and formwork.'],
};

window.onSplitModeChanged = () => {
  const mode = document.getElementById('splitModeSelect')?.value || 'auto';
  const show = (id, on) => { const el = document.getElementById(id); if (el) el.style.display = on ? '' : 'none'; };
  show('splitStyleRow', mode === 'manual' || mode === 'whole');
  show('splitMixRow', mode === 'mix');
  show('joineryTargetRow', mode === 'whole');
  show('splitPlacesRow', mode !== 'whole' && mode !== 'mix');
  show('swellSeamsRow', mode !== 'whole');
  show('seamLookRow', mode !== 'whole');
  const sel = document.getElementById('splitStyleSelect');
  for (const opt of sel?.options || []) opt.disabled = (mode === 'whole' && (opt.value === 'locking_suture' || opt.value.startsWith('grown_'))) || (mode === 'manual' && opt.value === 'condyle_tendon');
  if (sel?.selectedOptions[0]?.disabled) sel.value = 'bio_wave_2d';
  splitPanel?.draw();
  const hint = document.getElementById('splitModeHint');
  if (hint) hint.textContent = SPLIT_HINTS[mode][window.currentLang === 'en' ? 1 : 0];
};

function showSplitMessage(text) {
  const el = document.getElementById('splitMessage');
  if (!el) return;
  el.textContent = text || '';
  el.style.display = text ? '' : 'none';
}

/** A project has been opened: its split comes back as settings, not as parts. */
window.restoreSplitSettings = (settings) => {
  if (!settings || typeof settings !== 'object') { splitPanel?.clear(); window.onSplitModeChanged(); showSplitMessage(''); return; }
  const text = splitPanel.apply(settings);
  window.onSplitModeChanged();
  showSplitMessage(text);
};

window.rememberedSplit = () => splitPanel?.remembered() || null;

window.runSplitForBed = async (allowSubstitute = false) => {
  if (!currentState) return;
  const isEn = window.currentLang === 'en';
  const splitMode = document.getElementById('splitModeSelect')?.value || 'auto';
  const mixStyles = Array.from(document.querySelectorAll('.split-mix:checked')).map(el => el.value);
  showSplitMessage('');
  if (splitMode === 'mix' && mixStyles.length < 2) {
    showSplitMessage(isEn ? 'Mark at least two joints.' : 'Zaznacz co najmniej dwa łączenia.');
    return;
  }
  const spec = buildSpecFromControls();
  const pins = document.getElementById('chkDowelPins').checked;
  const splitStyle = document.getElementById('splitStyleSelect')?.value || 'bio_wave_2d';
  const rawClearance = parseFloat(document.getElementById('inpSeamClearance')?.value ?? '');
  const seamClearance = document.getElementById('chkSeamGapAuto')?.checked === false && Number.isFinite(rawClearance) ? rawClearance : null;      // null: nobody chose, the program does
  const stressGuided = document.getElementById('chkStressGuided')?.checked !== false;
  const splitTrigger = document.getElementById('splitTriggerSelect')?.value || 'bed_overflow';
  const rawMods = parseInt(document.getElementById('inpTargetModules')?.value || '5', 10);
  const targetModules = (splitTrigger === 'intentional_modular' && Number.isFinite(rawMods)) ? Math.max(2, Math.min(15, rawMods)) : null;
  const d8Styles = new Set(['voussoir_wedge', 'osteomorphic_tia', 'condyle_tendon', 'tapered_dovetail', 'branch_bayonet']);
  const joineryTarget = splitMode === 'whole' && d8Styles.has(splitStyle) ? (document.getElementById('joineryTargetSelect')?.value || 'direct_print') : null;
  showLoading(isEn ? 'Stage 4: dividing the model and checking the assembly...' : 'Etap 4: dzielę model i sprawdzam składanie...');
  let retry = false;
  try {
    const payload = {
      spec,
      split_for_bed: true,
      add_dowel_pins: pins,
      split_style: splitStyle,
      ...(seamClearance === null ? {} : { seam_clearance_mm: seamClearance }),
      stress_guided: stressGuided,
      split_trigger: splitTrigger,
    };
    if (splitMode !== 'whole') {
      payload.split_mode = splitMode;
      payload.allow_substitute = allowSubstitute === true;
      if (splitMode === 'mix') payload.mix_styles = mixStyles;
      if (splitMode !== 'manual') payload.split_style = 'bio_wave_2d';
    }
    Object.assign(payload, splitPanel?.extra(splitMode));
    if (targetModules !== null) payload.target_modules = targetModules;
    if (joineryTarget !== null) payload.joinery_target = joineryTarget;
    const ccAxis = document.getElementById('customCutAxisSelect')?.value || '';
    const ccOffRaw = document.getElementById('inpCustomCutOffsetMm')?.value;
    if (ccAxis) {
      payload.custom_cut_axis = ccAxis;
      const offNum = ccOffRaw !== undefined && ccOffRaw !== '' ? parseFloat(ccOffRaw) : 0;
      if (Number.isFinite(offNum)) payload.custom_cut_offset_mm = offNum;
    }
    const data = await postJson('/api/stage/print_prep', payload, 'Błąd podziału modelu', { silent: true });
    showBedBox = true;
    document.getElementById('btnToggleBed').classList.add('btn-active');
    if (data.split_report?.parts?.length > 1) {
      splitExplode = true;
      document.getElementById('btnExplodeSplit').classList.add('btn-active');
    }
    applyStateToUI(data, true);
    if ((data.split_report?.parts?.length || 0) < 2) {
      showSplitMessage(isEn
        ? 'The whole body fits the bed, so the program left it in one piece. If you want parts, point at a branch to cut or set a smaller bed.'
        : 'Cała bryła mieści się na stole, więc program zostawił ją w jednym kawałku. Jeśli chcesz części, wskaż gałąź do przecięcia albo ustaw mniejszy stół.');
    }
  } catch (err) {
    if (err?.name === 'AbortError') return;
    showSplitMessage(err?.message || String(err));
    retry = Boolean(err?.detail?.suggest?.or?.allow_substitute) && !allowSubstitute;
  } finally {
    hideLoading();
  }
  if (retry && confirm(`${document.getElementById('splitMessage')?.textContent}\n\n${isEn ? 'Let the program use a glued joint of its choice in those places?' : 'Dać w tych miejscach łączenie na klej dobrane przez program?'}`)) {
    await window.runSplitForBed(true);
  }
};

window.loadPreset = async (presetId) => {
  const stopStage = document.getElementById('chkStepByStep').checked ? 1 : 4;
  showLoading(stopStage === 1 ? 'Etap 1: Ładowanie szkicu presetu...' : 'Generowanie presetu + pełny rurociąg 1→4...');
  try {
    if (typeof promptDirector !== 'undefined' && promptDirector?.clearPinnedOverrides) {
      promptDirector.clearPinnedOverrides({ preview: false });
    }
    const data = await postJson(`/api/preset/${encodeURIComponent(presetId)}?stop_at_stage=${stopStage}`, undefined, 'Błąd ładowania presetu');
    applyStateToUI(data, true);
  } finally {
    hideLoading();
  }
};

window.generateWithAI = async (refine) => {
  clearTimeout(rebuildTimer);
  const prompt = document.getElementById('aiPromptInput')?.value.trim();
  if (!prompt) {
    alert('Wpisz opis tego, co chcesz zaprojektować!');
    return;
  }
  const provider = document.getElementById('aiProviderSelect')?.value;
  const model_name = getSelectedModelName();
  const effort = getSelectedEffort();
  const stop_at_stage = document.getElementById('chkStepByStep')?.checked ? 1 : 4;
  const isIterative = document.getElementById('chkIterativeMode')?.checked;
  if (provider === 'antigravity_mcp') {
    return window.dispatchToAntigravity(refine);
  }
  if (!window.aiReady(provider)) return undefined;
  if (!refine) {
    showLoading(window.currentLang === 'en' ? 'Choosing the forces…' : 'Dobieram siły…');
    try { await promptDirector.askForces(provider, model_name); } finally { hideLoading(); }
  }
  const design_preferences = getDesignPreferencesFromControls(Boolean(refine));

  if (isIterative) {
    const max_iterations = parseInt(document.getElementById('rngAiIters')?.value || '3', 10);
    const force_full_iterations = document.getElementById('chkForceFullIters')?.checked ?? true;
    const { critic_provider, critic_model } = getSelectedCriticSpec();
    return runAiJobLoop({
      prompt,
      provider,
      model_name,
      effort,
      max_iterations,
      force_full_iterations,
      refine,
      stop_at_stage,
      reference_ids: selectedRefIds,
      critic_provider,
      critic_model,
      design_preferences,
    });
  }

  showLoading(refine ? `Modyfikacja modelu przez ${provider}...` : `Projektowanie przez ${provider}...`);
  try {
    const data = await postJson('/api/generate_ai', {
      prompt,
      provider,
      model_name,
      effort,
      refine,
      stop_at_stage,
      reference_ids: selectedRefIds,
      design_preferences,
    }, 'Błąd AI');
    applyStateToUI(data, !refine);
  } finally {
    hideLoading();
  }
};

let rebuildInFlight = false;
let pendingRebuild = false;
let rebuildSeq = 0;

window.triggerParametricRebuild = async () => {
  clearTimeout(rebuildTimer);
  window.hasPendingParamChanges = false;
  window.updateRebuildModeUI();
  if (!currentState) return;
  if (rebuildInFlight) {
    pendingRebuild = true;
    return;
  }
  rebuildInFlight = true;
  const mySeq = ++rebuildSeq;
  const spec = buildSpecFromControls();
  showLoading('Przeliczanie rurociągu (MES 3D + Siatka HD B-Rep + DfAM)...');
  try {
    const data = await postJson(updateSpecUrl(), spec, 'Błąd przeliczania');
    if (mySeq === rebuildSeq) {
      applyStateToUI(data, false);
    }
  } catch (err) {
    console.error('Błąd triggerParametricRebuild:', err);
    if (err?.status === 409) await showNewestState();
  } finally {
    rebuildInFlight = false;
    hideLoading();
    if (pendingRebuild) {
      pendingRebuild = false;
      window.triggerParametricRebuild();
    }
  }
};

window.openInBlender = async () => {
  showLoading('Budowanie sceny .blend i uruchamianie Blendera 4.2...');
  try {
    const res = await apiFetch('/api/open_blender', { method: 'POST' });
    const d = await res.json().catch(() => ({}));
    if (!res.ok || d.status === 'error' || d.status === 'unavailable' || d.gui?.status === 'error') {
      const msg = d.message || d.detail || d.gui?.message || d.gui?.error || 'Nie udało się uruchomić Blendera 4.2 (sprawdź czy aplikacja jest zainstalowana w systemie).';
      renderCompactWarningBanner(`Blender: ${msg}`);
      alert(`Blender: ${msg}`);
    }
  } catch (err) {
    alert(`Błąd Blendera: ${err.message || err}`);
  } finally {
    hideLoading();
  }
};

window.latestTools = null;

window.syncExternalCadToolsAvailability = (tools = null) => {
  if (tools && typeof tools === 'object') {
    window.latestTools = { ...(window.latestTools || {}), ...tools };
  }
  const effTools = tools || window.latestTools || currentState?.tools || null;
  const fcAvail = effTools ? effTools.freecad_available !== false : true;
  const isEn = window.currentLang === 'en';
  const unavailLabel = isEn ? '(no FreeCAD)' : '(brak FreeCAD)';
  const unavailTitle = isEn
    ? 'FreeCAD 1.1 is not installed on this server — STEP / .FCStd export is unavailable.'
    : 'FreeCAD 1.1 nie jest zainstalowany na tym serwerze — eksport STEP / .FCStd jest niedostępny.';

  const targets = document.querySelectorAll(
    'a[href="/api/download/step"], a[href="/api/download/step_body"], .header-menu-freecad'
  );
  targets.forEach((el) => {
    if (!el.dataset.fcClickBound) {
      el.dataset.fcClickBound = '1';
      el.addEventListener(
        'click',
        (ev) => {
          const curTools = window.latestTools || currentState?.tools || {};
          if (curTools.freecad_available === false) {
            ev.preventDefault();
            ev.stopImmediatePropagation();
            ev.stopPropagation();
            window.closeAllHeaderMenus?.();
            const enNow = window.currentLang === 'en';
            showAgToast(
              enNow
                ? '⚠️ FreeCAD 1.1 is not installed on this server — STEP / .FCStd export is unavailable.'
                : '⚠️ FreeCAD 1.1 nie jest zainstalowany na tym serwerze — eksport STEP / .FCStd jest niedostępny.',
              'warn',
              5500
            );
          }
        },
        true
      );
    }

    el.classList.toggle('menu-item-unavailable', !fcAvail);
    if (!fcAvail) {
      el.setAttribute('aria-disabled', 'true');
      el.title = unavailTitle;
      let tag = el.querySelector('.cad-unavail-tag');
      if (!tag) {
        tag = document.createElement('span');
        tag.className = 'cad-unavail-tag';
        el.appendChild(tag);
      }
      tag.textContent = unavailLabel;
    } else {
      el.removeAttribute('aria-disabled');
      if (el.title === unavailTitle) el.removeAttribute('title');
      el.querySelector('.cad-unavail-tag')?.remove();
    }
  });
};

window.openInFreeCAD = async () => {
  const curTools = window.latestTools || currentState?.tools || {};
  if (curTools.freecad_available === false) {
    const isEn = window.currentLang === 'en';
    showAgToast(
      isEn
        ? '⚠️ FreeCAD 1.1 is not installed on this server — STEP / .FCStd export is unavailable.'
        : '⚠️ FreeCAD 1.1 nie jest zainstalowany na tym serwerze — eksport STEP / .FCStd jest niedostępny.',
      'warn',
      5500
    );
    return;
  }
  showLoading('Generowanie projektu FreeCAD (.FCStd / .STEP)...');
  try {
    const res = await apiFetch('/api/open_freecad', { method: 'POST' });
    const d = await res.json().catch(() => ({}));
    if (!res.ok || d.status === 'error' || d.status === 'unavailable' || d.gui?.status === 'error') {
      const msg = d.message || d.detail || d.gui?.message || d.gui?.error || 'Nie udało się uruchomić FreeCAD 1.1 (sprawdź czy pakiet freecad jest zainstalowany).';
      renderCompactWarningBanner(`FreeCAD: ${msg}`);
      alert(`FreeCAD: ${msg}`);
    }
  } catch (err) {
    alert(`Błąd FreeCAD: ${err.message || err}`);
  } finally {
    hideLoading();
  }
};

function captureViewportThumbnail() {
  try {
    if (!renderer || !scene || !camera) return null;
    renderer.render(scene, camera);
    const src = renderer.domElement;
    if (!src || src.width === 0 || src.height === 0) return null;
    const tw = 240;
    const th = 180;
    const tmp = document.createElement('canvas');
    tmp.width = tw;
    tmp.height = th;
    const ctx = tmp.getContext('2d');
    if (!ctx) return null;
    ctx.fillStyle = '#080d11';
    ctx.fillRect(0, 0, tw, th);
    const sw = src.width;
    const sh = src.height;
    const targetRatio = tw / th;
    const srcRatio = sw / sh;
    let sx = 0;
    let sy = 0;
    let cropW = sw;
    let cropH = sh;
    if (srcRatio > targetRatio) {
      cropW = sh * targetRatio;
      sx = (sw - cropW) / 2;
    } else if (srcRatio < targetRatio) {
      cropH = sw / targetRatio;
      sy = (sh - cropH) / 2;
    }
    ctx.drawImage(src, sx, sy, cropW, cropH, 0, 0, tw, th);
    return tmp.toDataURL('image/png');
  } catch (_e) {
    return null;
  }
}

const historyMgr = createHistoryManager({
  maxDepth: 25,
  onRestoreSpec: async (restoredSpec) => {
    if (!currentState) return;
    showLoading(window.currentLang === 'en' ? 'Restoring snapshot...' : 'Przywracanie wersji ze stosu Cofnij/Ponów...');
    try {
      const data = await postJson(updateSpecUrl(), restoredSpec, 'Błąd przywracania wersji');
      applyStateToUI(data, false);
    } catch (err) {
      if (err?.status !== 409) throw err;
      await showNewestState();
    } finally {
      hideLoading();
    }
  },
});

const forceSketch = createForceSketch({
  apiFetch, applyState: applyStateToUI, showLoading, hideLoading, escapeHtml,
  toast: (msg, kind, ms) => showAgToast(msg, kind, ms),
  cancel: () => window.cancelActiveProcess(),
  provider: () => ({ provider: document.getElementById('aiProviderSelect')?.value || 'claude_cli', model_name: document.getElementById('aiModelSelect')?.value || null }),
});

const externalBody = createExternalBodyController({
  apiFetch,
  getState: () => currentState,
  applyStateToUI,
  escapeHtml,
  showLoading,
  hideLoading,
  toast: (msg, kind, ms) => showAgToast(msg, kind, ms),
  view: {
    apply: (v, done) => applyRequestedView(v, 0, done),
    lowestPoint: (x0, x1) => {
      const pos = mainMesh?.geometry?.attributes?.position;
      const idx = mainMesh?.geometry?.index;
      const n = idx ? idx.count : (pos?.count || 0);
      const at = (i) => (idx ? idx.getX(i) : i);
      let low = null;
      const take = (z) => { if (low === null || z < low) low = z; };
      for (let i = 0; i < n; i += 1) {                                    // edges, not only corners: a long flat triangle has none in the strip
        const a = at(i);
        const b = at(i % 3 === 2 ? i - 2 : i + 1);
        const xa = pos.getX(a);
        const xb = pos.getX(b);
        if (xa >= x0 && xa <= x1) take(pos.getZ(a));
        for (const x of [x0, x1]) if ((xa - x) * (xb - x) < 0) take(pos.getZ(a) + ((pos.getZ(b) - pos.getZ(a)) * (x - xa)) / (xb - xa));
      }
      return low;
    },
  },
});
window.openExternalBodyDialog = () => externalBody.openDialog();

async function sendViewSnapshot(id) {
  const out = renderStudio?.composeStudioCanvas({ theme: window.currentTheme || 'dark', draw: () => (wowFx?.renderFrame ? wowFx.renderFrame() : renderer.render(scene, camera)) });
  if (!out) return;
  try {
    await apiFetch('/api/view/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id, image: out.toDataURL('image/png') }) });
  } catch (_e) { /* the agent gets "no picture" */ }
}

// A view prepared by an agent (POST /api/view): only the named settings change, once per request.
let requestedViewId = 0;
function applyRequestedView(v, tries = 0, done = () => {}) {
  if (tries === 0) requestedViewId = v.id;
  else if (requestedViewId !== v.id) return;                               // a newer request took over
  if (tries === 0) {                                                       // everything that loads other files goes first
    if (v.split !== undefined) wowFx?.updateSettings({ compareEnabled: v.split });
    if (v.exploded !== undefined && v.exploded !== splitExplode) window.toggleSplitExplode();
  }
  const wantsMode = v.mode && v.mode !== viewMode;
  if (wantsMode) window.setMaterialMode(v.mode);
  const { url } = activeMeshFile(currentState);
  const parts = splitExplode ? (currentState?.split_report?.parts || []).length : 0;
  const waiting = wantsMode || (parts > 1 ? splitGroup.children.length < parts : (!mainMesh || (url && mainMesh.userData?.url !== url)));
  if (waiting && tries >= 600) { done(false); return; }                    // a minute without the body: no picture of the previous one
  if (waiting) {
    setTimeout(() => applyRequestedView({ ...v, mode: undefined }, tries + 1, done), 100);
    return;
  }
  if (v.zones !== undefined && v.zones !== showInterfaces) window.toggleInterfaces();
  if (v.scale_figure) window.updateWowFxSetting('scaleRefMode', v.scale_figure);
  if (v.force_lines !== undefined) window.toggleWolffLines(v.force_lines);
  const box = getActiveBox();
  if (box.isEmpty()) { done(false); return; }
  if (v.section === 'off') {
    stopCtScan(true);
    document.getElementById('btnHalfClip')?.classList.remove('btn-active');
    syncViewportBounds(box);
  } else if (v.section) {
    stopCtScan(false);
    const axSel = document.getElementById('clipAxisSelect');
    if (axSel) axSel.value = v.section;
    window.updateClipAxis(v.section);
    const at = box.min[v.section] + (box.max[v.section] - box.min[v.section]) * (v.section_at ?? 0.5);
    const c = -clipPlane.normal[v.section] * at;
    const sl = document.getElementById('clipSlider');
    if (sl) sl.value = String(c);
    window.updateClipping(c);
  }
  if (v.capture) setTimeout(() => { if (requestedViewId === v.id) sendViewSnapshot(v.id); }, 1300);      // lines and shadows settle first
  done(true);
  if (v.camera || v.direction || v.zoom) {
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    const named = { iso: [0.72, -0.92, 0.65], front: [0, -1, 0], side: [1, 0, 0], top: [0, -0.002, 1] };
    const dir = v.direction || v.camera ? new THREE.Vector3(...(v.direction || named[v.camera])).normalize() : camera.position.clone().sub(controls.target).normalize();
    // distance from the size seen in this direction, so that a long bridge fills the window
    const right = new THREE.Vector3(0, 0, 1).cross(dir);
    if (right.lengthSq() < 1e-6) right.set(1, 0, 0);
    right.normalize();
    const up = dir.clone().cross(right);
    const span = (a) => Math.abs(a.x) * size.x + Math.abs(a.y) * size.y + Math.abs(a.z) * size.z;
    const t = Math.tan((camera.fov * Math.PI) / 360);
    const dist = Math.max(span(up) / 2 / t, span(right) / 2 / t / Math.max(camera.aspect, 0.2)) * 1.12 / (v.zoom || 1) + span(dir) / 2;    // zoom never takes the camera inside the body
    if (renderStudio) renderStudio.cancelCameraAnimation();
    cameraFitted = false;
    camera.up.set(0, 0, 1);
    camera.position.copy(center).addScaledVector(dir, dist);
    controls.target.copy(center);
    controls.update();
  }
}

const projectMgr = createProjectManager({
  apiFetch,
  postJson,
  getCurrentState: () => currentState,
  buildSpecFromControls,
  applyStateToUI,
  captureThumbnail: captureViewportThumbnail,
  logActivity: (...args) => window.logActivity(...args),
  showLoading,
  hideLoading,
  escapeHtml,
});

const manufacturingCtrl = createManufacturingController({
  apiFetch,
  getCurrentState: () => currentState,
  scheduleRebuild: (...args) => window.scheduleRebuild(...args),
  refreshLiveBedState: (pid) => typeof refreshLiveBedState === 'function' && refreshLiveBedState(pid),
  runStage4PrintOnly: () => typeof runStage4PrintOnly === 'function' && runStage4PrintOnly(),
  setBedBoxVisible: (v) => window.setBedBoxVisible(v),
  logActivity: (...args) => window.logActivity(...args),
  escapeHtml,
});

const morphoLab = createMorphoLabController({
  getScene: () => scene,
  getCamera: () => camera,
  getRenderer: () => renderer,
  getControls: () => controls,
  getCurrentState: () => currentState,
  escapeHtml,
  apiFetch,
  postJson,
  showAgToast,
  showLoading,
  hideLoading,
  buildSpecFromControls,
  applyStateToUI,
  refreshVariants: (data) => renderVariantsGallery(data?.batch || data),
  onZonesMutated: (mutatedSpec) => {
    if (currentState && mutatedSpec) {
      currentState.spec = mutatedSpec;
    }
    const activeSpec = currentState?.spec || mutatedSpec;
    if (activeSpec) {
      renderZonesList(activeSpec);
      renderFunctionalZones(activeSpec, (currentState?.active_stage || 4) === 1);
      updateConceptMorphSummary(activeSpec);
    }
    if (typeof projectMgr !== 'undefined' && projectMgr) {
      projectMgr.markDirty(true);
    }
    if (typeof window.scheduleRebuild === 'function') {
      window.scheduleRebuild(false);
    }
  },
});

window.toggleWolffLines = (forceState) => (forceState !== false && externalBody.blocked('wolff') ? false : morphoLab.toggleWolffLines(forceState));
window.toggleGizmos3D = (forceState) => morphoLab.toggleGizmos3D(forceState);
window.toggleGrowthTimeline = async (forceState) => {
  if (forceState !== false && externalBody.blocked('growth')) return;
  const vis = await morphoLab.toggleGrowthTimeline(forceState);
  syncGrowthTimelineBarUI(vis);
  return vis;
};
window.scrubGrowthFrame = (val) => morphoLab.scrubGrowthFrame(val);
window.playPauseGrowth = async () => {
  const playing = await morphoLab.playPauseGrowth();
  syncGrowthTimelineBarUI(morphoLab.isGrowthVisible());
  return playing;
};
window.toggleShowcaseSpecimen = (forceState) => {
  const active = morphoLab.toggleShowcaseSpecimen(forceState);
  document.getElementById('btnToggleShowcase')?.classList.toggle('btn-active', active);
  return active;
};
window.openSpecimenReport = () => morphoLab.openSpecimenReport();

function updateCinemaHud() {
  const isEn = window.currentLang === 'en';
  const titleEl = document.getElementById('cinemaProjectTitle');
  const statsEl = document.getElementById('cinemaStatsLine');
  const projName = currentState?.spec?.project_name
    || document.getElementById('activeProjectLabel')?.textContent?.trim()
    || (isEn ? 'New project' : 'Nowy projekt');
  if (titleEl) titleEl.textContent = projName;
  if (statsEl) {
    const sm = currentState?.solver_meta || {};
    const pr = currentState?.print_report || {};
    const finalVerdict = finalBodyVerdict(sm);
    const sfUnreliable = sm.strength_checked === false || (Boolean(sm.coarse_sf_unreliable) && sm.sf_source !== 'final_body');
    const sfVal = finalVerdict
      ? `${factorText(sm.final_check.exact?.sf_p98 ?? sm.final_check.sf_p98, isEn)}× (${isEn ? finalVerdict.label_en : finalVerdict.label_pl})`
      : sfUnreliable
      ? (isEn ? 'not checked' : 'nie sprawdzono')
      : ((sm.safety_factor !== undefined && sm.safety_factor !== null && !Number.isNaN(Number(sm.safety_factor)))
        ? `${Number(sm.safety_factor).toFixed(2)}×`
        : '-');
    const massRed = (pr.mass_reduction_vs_envelope_pct !== undefined && pr.mass_reduction_vs_envelope_pct !== null)
      ? `-${pr.mass_reduction_vs_envelope_pct}%`
      : '-';
    const eigenStr = (sm.first_eigenfreq_hz !== undefined && sm.first_eigenfreq_hz !== null)
      ? `${sm.first_eigenfreq_hz} Hz`
      : '-';
    statsEl.textContent = isEn
      ? `SF: ${sfVal} • Mass reduction: ${massRed} • f₁: ${eigenStr}`
      : `SF: ${sfVal} • Redukcja masy: ${massRed} • f₁: ${eigenStr}`;
  }
}

window.toggleCinemaMode = (forceState) => {
  const next = typeof forceState === 'boolean'
    ? forceState
    : !document.body.classList.contains('cinema-mode');
  document.body.classList.toggle('cinema-mode', next);
  document.getElementById('btnCinemaMode')?.classList.toggle('btn-active', next);
  const hud = document.getElementById('cinemaHudOverlay');
  if (hud) hud.setAttribute('aria-hidden', next ? 'false' : 'true');
  updateCinemaHud();
  onResize();
  if (typeof requestAnimationFrame === 'function') {
    requestAnimationFrame(() => onResize());
  }
  return next;
};

let showcaseRecordingActive = false;

window.recordShowcaseVideo = async () => {
  const isEn = window.currentLang === 'en';
  if (showcaseRecordingActive) {
    showAgToast(
      isEn ? '🎥 Recording already in progress...' : '🎥 Nagrywanie już trwa...',
      'warn',
      2500
    );
    return false;
  }

  const canvas = renderer?.domElement || document.getElementById('viewport3d');
  if (!canvas || typeof HTMLCanvasElement.prototype.captureStream !== 'function' || typeof MediaRecorder === 'undefined') {
    showAgToast(
      isEn
        ? '⚠️ Browser does not support HD canvas recording (MediaRecorder/captureStream).'
        : '⚠️ Przeglądarka nie obsługuje nagrywania HD z canvas (MediaRecorder/captureStream).',
      'warn',
      4500
    );
    return false;
  }

  const mimeCandidates = [
    'video/webm;codecs=vp9',
    'video/webm;codecs=vp8',
    'video/webm',
  ];
  const mimeType = typeof MediaRecorder.isTypeSupported === 'function'
    ? (mimeCandidates.find((m) => MediaRecorder.isTypeSupported(m)) || '')
    : '';

  const recBtn = document.getElementById('btnRecordVideo');
  const prevAutoRotate = Boolean(controls?.autoRotate);
  const prevEnableDamping = controls ? controls.enableDamping : true;
  const prevPixelRatio = renderer ? renderer.getPixelRatio() : 1;
  const startPos = camera ? camera.position.clone() : null;
  const startTarget = controls ? controls.target.clone() : new THREE.Vector3(0, 0, 0);

  let stream = null;
  let rafId = 0;
  showcaseRecordingActive = true;
  if (recBtn) recBtn.classList.add('btn-active');

  const _triggerBlobDownload = (blob, filename) => {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  };

  try {
    // Ensure crisp supersampled WebGL rendering for HD video
    if (renderer) {
      renderer.setPixelRatio(Math.min(Math.max(window.devicePixelRatio || 1, 2), 2));
      renderer.render(scene, camera);
    }

    const srcW = Math.max(640, canvas.width || 1280);
    const srcH = Math.max(360, canvas.height || 720);
    const scale = Math.min(1, 1920 / srcW, 1080 / srcH);
    const outW = Math.max(640, Math.floor((srcW * scale) / 2) * 2);
    const outH = Math.max(360, Math.floor((srcH * scale) / 2) * 2);

    const compCanvas = document.createElement('canvas');
    compCanvas.width = outW;
    compCanvas.height = outH;
    const compCtx = compCanvas.getContext('2d');
    if (!compCtx) {
      throw new Error('2D composite canvas unavailable');
    }

    stream = compCanvas.captureStream(60);
    const recOpts = mimeType
      ? { mimeType, videoBitsPerSecond: 14_000_000 }
      : { videoBitsPerSecond: 14_000_000 };
    let recorder;
    try {
      recorder = new MediaRecorder(stream, recOpts);
    } catch (_optErr) {
      recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
    }

    const chunks = [];
    recorder.ondataavailable = (ev) => {
      if (ev?.data && ev.data.size > 0) {
        chunks.push(ev.data);
      }
    };

    const stoppedPromise = new Promise((resolve, reject) => {
      recorder.onstop = () => resolve();
      recorder.onerror = (ev) => reject(ev?.error || new Error('MediaRecorder error'));
    });

    if (controls) {
      controls.autoRotate = false;
      controls.enableDamping = false;
    }

    showAgToast(
      isEn
        ? `🎥 Recording HD 360° showcase (${outW}×${outH}, 60fps, 14 Mbps)...`
        : `🎥 Nagrywanie HD 360° (${outW}×${outH}, 60fps, 14 Mbps)...`,
      'ok',
      8500
    );

    const durationMs = 7500;
    const zAxis = new THREE.Vector3(0, 0, 1);
    const startOffset = startPos ? startPos.clone().sub(startTarget) : new THREE.Vector3(160, -190, 125);
    const themeNow = window.currentTheme || 'dark';

    const drawCompositeFrame = (nowMs) => {
      if (renderStudio && typeof renderStudio.tick === 'function') {
        renderStudio.tick(nowMs);
      }
      if (renderer && scene && camera) {
        renderer.render(scene, camera);
      }
      if (renderStudio && typeof renderStudio.drawBackdropTo2D === 'function') {
        renderStudio.drawBackdropTo2D(compCtx, outW, outH, { theme: themeNow });
      } else {
        compCtx.fillStyle = themeNow === 'light' ? '#d4e0d8' : '#091216';
        compCtx.fillRect(0, 0, outW, outH);
      }
      compCtx.drawImage(canvas, 0, 0, outW, outH);
    };

    drawCompositeFrame(performance.now());
    recorder.start(250);

    await new Promise((resolve) => {
      const startMs = performance.now();
      const step = (now) => {
        const t = Math.min(1, Math.max(0, (now - startMs) / durationMs));
        if (camera && controls) {
          const rotOffset = startOffset.clone().applyAxisAngle(zAxis, t * Math.PI * 2);
          camera.position.copy(startTarget).add(rotOffset);
          controls.target.copy(startTarget);
          controls.update();
        }
        drawCompositeFrame(now);
        if (t < 1) {
          rafId = requestAnimationFrame(step);
        } else {
          setTimeout(() => {
            if (recorder.state !== 'inactive') {
              recorder.stop();
            }
            resolve();
          }, 120);
        }
      };
      rafId = requestAnimationFrame(step);
    });
    await stoppedPromise;

    const webmBlob = new Blob(chunks, { type: mimeType || 'video/webm' });
    if (webmBlob.size === 0) {
      showAgToast(
        isEn ? '⚠️ Recorded video was empty.' : '⚠️ Nagrane wideo było puste.',
        'warn',
        4000
      );
      return false;
    }

    const tools = currentState?.tools || {};
    if (tools.ffmpeg_available) {
      showAgToast(
        isEn ? '🎬 Encoding universal H.264 .mp4 (HD)...' : '🎬 Konwersja do uniwersalnego .mp4 (H.264 HD)...',
        'ok',
        10000
      );
      try {
        const fd = new FormData();
        fd.append('file', webmBlob, 'biotop_showcase.webm');
        const convResp = await apiFetch('/api/render/convert-mp4', {
          method: 'POST',
          body: fd,
        });
        if (convResp.ok) {
          const mp4Blob = await convResp.blob();
          if (mp4Blob && mp4Blob.size > 0) {
            _triggerBlobDownload(mp4Blob, 'biotop_showcase.mp4');
            showAgToast(
              isEn ? '✅ Saved HD biotop_showcase.mp4' : '✅ Pobrano HD biotop_showcase.mp4',
              'ok',
              4500
            );
            return true;
          }
        }
      } catch (_convErr) {
        // Fall through to HD WebM download
      }
    }

    _triggerBlobDownload(webmBlob, 'biotop_showcase.webm');
    const hint = tools.ffmpeg_install_hint || 'sudo apt install ffmpeg';
    if (!tools.ffmpeg_available) {
      showAgToast(
        isEn
          ? `✅ Saved HD biotop_showcase.webm. Tip: install ffmpeg (${hint}) for automatic .mp4 export!`
          : `✅ Pobrano HD biotop_showcase.webm. Wskazówka: zainstaluj ffmpeg (${hint}), aby automatycznie zapisywać .mp4!`,
        'ok',
        7000
      );
    } else {
      showAgToast(
        isEn ? '✅ Saved HD biotop_showcase.webm' : '✅ Pobrano HD biotop_showcase.webm',
        'ok',
        4500
      );
    }
    return true;
  } catch (err) {
    showAgToast(
      `${isEn ? '⚠️ Recording failed' : '⚠️ Błąd nagrywania'}: ${err?.message || err}`,
      'warn',
      4500
    );
    return false;
  } finally {
    if (rafId) cancelAnimationFrame(rafId);
    if (camera && startPos && controls) {
      camera.position.copy(startPos);
      controls.target.copy(startTarget);
      controls.update();
    }
    if (renderer) {
      renderer.setPixelRatio(prevPixelRatio);
    }
    if (controls) {
      controls.autoRotate = prevAutoRotate;
      controls.enableDamping = prevEnableDamping;
    }
    if (stream && typeof stream.getTracks === 'function') {
      stream.getTracks().forEach((t) => {
        try { t.stop(); } catch (_e) {}
      });
    }
    if (recBtn) recBtn.classList.remove('btn-active');
    showcaseRecordingActive = false;
  }
};
window.onBreedSelectionChange = () => {
  const cnt = morphoLab.onBreedSelectionChange();
  const btn = document.getElementById('btnBreedSelected');
  if (btn) {
    btn.disabled = cnt !== 2;
    btn.dataset.selectedCount = String(cnt);
  }
  return cnt;
};
window.breedSelectedVariants = async () => {
  const btn = document.getElementById('btnBreedSelected');
  if (btn) btn.disabled = true;
  try {
    return await morphoLab.breedSelectedVariants();
  } finally {
    window.onBreedSelectionChange();
  }
};
window.downloadCalibrationCoupons = () => morphoLab.downloadCalibrationCoupons();
window.submitRealityCalibration = (override) => morphoLab.submitRealityCalibration(override);
window.onMurrayVascularToggle = () => {
  syncMurrayVascularUI();
  if (typeof window.scheduleRebuild === 'function') window.scheduleRebuild();
};

window.undoSpecChange = () => historyMgr.undo();
window.redoSpecChange = () => historyMgr.redo();
window.setDesignScope = (scope, trig = true) => {
  manufacturingCtrl.setDesignScope(scope, trig);
  if (trig) window.rememberChoice('design_scope');
  if (typeof window.syncQuickProviderSelect === 'function') window.syncQuickProviderSelect();
  if (wowFx) wowFx.applyWorldIdentity(scope, { userTriggered: true });
  if (typeof promptDirector !== 'undefined' && promptDirector && typeof promptDirector.refreshWizardMeta === 'function') {
    promptDirector.refreshWizardMeta();
  }
};
window.onWowDesignScopeChanged = (scope) => {
  if (wowFx) wowFx.applyWorldIdentity(scope, { userTriggered: true });
};
window.updateWowFxSetting = (key, val) => wowFx?.updateSettings({ [key]: val });
window.applyWowPreset = (presetId) => wowFx?.applyWowPreset?.(presetId);
window.resetWowFxToAuto = () => wowFx?.resetToAuto();
window.toggleCompareCurtain = (force = null) => {
  if (!wowFx) return;
  const cur = wowFx.getSettings().compareEnabled;
  wowFx.updateSettings({ compareEnabled: force === null ? !cur : Boolean(force) });
};
window.toggleScaleRef = () => {
  if (!wowFx) return;
  const off = wowFx.getSettings().scaleRefMode === 'off';
  wowFx.updateSettings({ scaleRefMode: off ? 'auto' : 'off' });
};
window.setUiDensityMode = (mode) => wowFx?.applyUiDensityMode(mode);
window.selectNatureAtlasPattern = (patternId) => {
  const sel = document.getElementById('bioPattern');
  if (sel) {
    sel.value = patternId;
    if (typeof window.onCharacterChanged === 'function') window.onCharacterChanged('bionic');
  }
  wowFx?.renderNatureAtlas(patternId);
};
window.setPrintStructureMode = (mode, trig = true) => {
  manufacturingCtrl.setPrintStructureMode(mode, trig);
  if (trig) window.rememberChoice('design_scope', 'print_structure_mode');
};
window.setInternalCoreMode = (mode, trig = true, preserveMixCheckboxes = false) => {
  manufacturingCtrl.setInternalCoreMode(mode, trig, preserveMixCheckboxes);
  if (trig) window.rememberChoice('internal_core_mode');
};
window.applyPerimetersPreset = (cnt) => manufacturingCtrl.applyPerimetersPreset(cnt);
window.onPrintWallManualChange = () => manufacturingCtrl.onPrintWallManualChange();
window.onApplicatorPresetChanged = () => manufacturingCtrl.onApplicatorPresetChanged();
window.saveCustomPrinterProfile = () => manufacturingCtrl.saveCustomPrinterProfile();
window.deleteCustomPrinterProfile = () => manufacturingCtrl.deleteCustomPrinterProfile();

window.openProjectsModal = () => projectMgr.openProjectsModal();
window.closeProjectsModal = () => projectMgr.closeProjectsModal();
window.refreshProjectsList = () => projectMgr.refreshProjectsList();
window.saveCurrentProject = () => projectMgr.saveCurrentProject(false);
window.saveProjectAs = () => projectMgr.saveCurrentProject(true);
window.openSavedProject = (id) => projectMgr.openSavedProject(id);
window.deleteSavedProject = (id) => projectMgr.deleteSavedProject(id);
window.exportProjectJsonFile = () => projectMgr.exportProjectJsonFile();
window.exportProjectBundleZip = () => projectMgr.exportBundleZip();
window.importProjectJsonFile = (input) => projectMgr.importProjectJsonFile(input);

window.shutdownBiotopServer = async () => {
  const isEn = window.currentLang === 'en';
  const ok = confirm(isEn
    ? 'Close BioTop Studio? Unsaved changes and running calculations will be lost.'
    : 'Zamknąć BioTop Studio? Niezapisane zmiany i trwające obliczenia przepadną.');
  if (!ok) return;
  try {
    const res = await apiFetch('/api/server/shutdown', { method: 'POST' });
    if (!res.ok) {
      showAgToast(isEn ? `❌ BioTop could not be closed (${res.status})` : `❌ Nie udało się zamknąć BioTopu (${res.status})`, 'err');
      return;
    }
  } catch (_e) { /* the server may be gone before it answers */ }
  _showStoppedScreen(isEn);
};

// The browser only lets a page close a tab that it opened itself, so when close() is ignored the whole view,
// including the 3D model, is replaced with a clear "closed" screen and every timer and render loop is stopped.
function _showStoppedScreen(isEn) {
  window.requestAnimationFrame = () => 0;
  for (let id = Number(setTimeout(() => {}, 0)); id > 0; id -= 1) {
    clearTimeout(id);
    clearInterval(id);
  }
  document.title = isEn ? 'BioTop Studio is closed' : 'BioTop Studio zamknięty';
  const box = document.createElement('main');
  box.id = 'biotopStoppedScreen';
  box.setAttribute('role', 'status');
  box.style.cssText = 'position:fixed; inset:0; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:14px; padding:24px; text-align:center;';
  const icon = document.createElement('img');
  icon.src = document.querySelector('link[rel~="icon"]')?.href || '';
  icon.alt = '';
  icon.width = 72;
  const title = document.createElement('h1');
  title.style.cssText = 'margin:0; font-size:1.6rem;';
  title.textContent = document.title;
  const text = document.createElement('p');
  text.style.cssText = 'margin:0; max-width:34rem; line-height:1.5;';
  text.textContent = isEn
    ? 'You can close this tab. To work again, start BioTop Studio with its icon.'
    : 'Możesz zamknąć tę kartę. Aby wrócić do pracy, uruchom BioTop Studio jego ikoną.';
  box.append(icon, title, text);
  icon.addEventListener('error', () => icon.remove());
  document.body.replaceChildren(box);
  window.close();
}

window.openSubscriptionModal = async (refine = undefined) => {
  const prompt = document.getElementById('aiPromptInput')?.value.trim() || 'Zaprojektuj lekki wspornik bioniczny';
  const model_name = getSelectedModelName();
  const effort = getSelectedEffort() || 'high';
  const max_iterations = parseInt(document.getElementById('rngAiIters')?.value || '3', 10);
  const reference_ids = selectedRefIds;
  const isRefine = (refine !== undefined) ? Boolean(refine) : Boolean(currentState && (currentState.active_stage || 1) >= 2);
  const design_preferences = getDesignPreferencesFromControls(isRefine);

  showLoading('Generowanie pakietu promptu abonamentowego...');
  try {
    const data = await postJson('/api/subscription_packet', {
      prompt,
      refine: isRefine,
      model_name,
      effort,
      max_iterations,
      reference_ids,
      design_preferences,
    }, 'Błąd pakietu AI');
    document.getElementById('subPromptPacket').value = data.prompt_packet;
    document.getElementById('subModal').style.display = 'flex';
  } finally {
    hideLoading();
  }
};

window.closeSubscriptionModal = () => {
  document.getElementById('subModal').style.display = 'none';
};

const ownForImport = () => (promptDirector.isAutoMode() ? {} : { own_settings: window.getOwnSettings() });

window.copyPacket = () => {
  navigator.clipboard.writeText(document.getElementById('subPromptPacket').value);
};

window.downloadAiExchangeBundle = async () => {
  showLoading('Eksportowanie pakietu wymiany AI...');
  try {
    const resp = await apiFetch('/api/ai/exchange/bundle?include_spec=true&include_schema_summary=true&render_preview=true');
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const bundle = await resp.json();
    const rawName = (bundle.project && bundle.project.project_name) || 'projekt';
    const safeName = String(rawName).replace(/[^a-zA-Z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'projekt';
    const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${safeName}.biotop-exchange.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    window.logActivity(`📦 Pobrano pakiet AI Exchange (${safeName}.biotop-exchange.json)`, 'ready');
  } catch (err) {
    alert(`Błąd eksportu pakietu AI: ${err.message || err}`);
  } finally {
    hideLoading();
  }
};

window.importSubscriptionJson = async () => {
  const json_text = document.getElementById('subJsonReply').value.trim();
  if (!json_text) return;
  closeSubscriptionModal();
  const stop_at_stage = document.getElementById('chkStepByStep').checked ? 1 : 4;
  showLoading('Budowanie modelu 3D z odpowiedzi abonamentowej...');
  try {
    const data = await postJson('/api/import_subscription_json', { json_text, stop_at_stage, strict: true, ...ownForImport() }, 'Błąd formatu JSON', { silent: true });
    _pendingInvalidImport = null;
    applyStateToUI(data, true);
  } catch (err) {
    if (err && err.status === 422 && err.detail && err.detail.validation) {
      window.showInvalidSpecOverride(
        { endpoint: '/api/import_subscription_json', payload: { json_text, stop_at_stage, strict: false, ...ownForImport() }, refitCamera: true },
        err.detail.validation
      );
      return;
    }
    alert(`Błąd formatu JSON: ${err?.message || err}`);
  } finally {
    hideLoading();
  }
};

let pollTimer = null;
async function pollExternalSync() {
  if (document.hidden || isPollInFlight) return;
  isPollInFlight = true;
  try {
    const res = await apiFetch('/api/version');
    if (!res.ok) return;
    const ver = await res.json();

    const opSig = ver.active_operation ? JSON.stringify(ver.active_operation) : '';
    if (opSig !== lastSeenActiveOpSig) {
      lastSeenActiveOpSig = opSig;
      if (ver.active_operation && ver.active_operation.msg) {
        const now = (window.currentLang === 'en' && ver.active_operation.message_en) || ver.active_operation.msg;
        setLiveStatusPill('running', now);
        const sub = document.getElementById('loadingSubMsg');
        if (isBusyAction && sub) sub.innerText = now;
      }
    }

    const stateChanged =
      lastSeenStateVersion !== null &&
      ver.state_version !== undefined &&
      ver.state_version !== lastSeenStateVersion;
    const activityChanged =
      ver.activity_version !== undefined &&
      ver.activity_version !== lastSeenActivityVersion;
    const mcpSig = ver.mcp_status ? JSON.stringify([ver.mcp_status.connected, ver.mcp_status.call_count, ver.mcp_status.last_tool]) : '';
    const mcpChanged = Boolean(mcpSig && mcpSig !== lastSeenMcpSig);
    if (mcpSig) lastSeenMcpSig = mcpSig;
    if (ver.mcp_status) {
      window.latestMcpStatus = ver.mcp_status;
      if (mcpChanged && document.getElementById('aiProviderSelect')?.value === 'antigravity_mcp') {
        const agProv = currentAiStatus?.providers?.find(x => x.id === 'antigravity_mcp');
        if (agProv) window.updateProviderModelNote(agProv, document.getElementById('aiModelSelect')?.value || '');
      }
    }

    if (stateChanged && !isBusyAction) {
      const stRes = await apiFetch('/api/state');
      if (stRes.ok) {
        const stData = await stRes.json();
        if (!isBusyAction) {
          const sameProject = currentState?.spec?.project_name === stData.spec?.project_name;
          if (
            window.hasPendingParamChanges &&
            !window.autoRebuildEnabled &&
            sameProject &&
            !ver.active_operation &&
            stData.active_stage === currentState?.active_stage
          ) {
            if (stData.state_version !== undefined) lastSeenStateVersion = stData.state_version;
          } else {
            applyStateToUI(stData, !sameProject);
            return;
          }
        }
      }
    }

    if (stateChanged || activityChanged || mcpChanged) {
      const actRes = await apiFetch('/api/activity');
      if (actRes.ok) {
        const actData = await actRes.json();
        if (actData.mcp_status) window.latestMcpStatus = actData.mcp_status;
        window.syncBackendActivity(actData);
        renderAntigravityTaskUI(
          actData.pending_antigravity_task || null,
          currentState?.ai_warning || null,
          actData.active_operation || null,
          {
            mcpStatus: actData.mcp_status || ver.mcp_status || window.latestMcpStatus,
            lastTask: actData.last_antigravity_task || ver.last_antigravity_task || null,
            activityLog: actData.activity_log || null,
          }
        );
        if (actData.active_ai_job && !window.activeJobId) {
          renderJobState(actData.active_ai_job);
        }
      }
    }
  } catch (_e) {
    // Ignore transient network polling glitches
  } finally {
    isPollInFlight = false;
  }
}

function scheduleNextPoll() {
  pollTimer = setTimeout(async () => {
    await pollExternalSync();
    scheduleNextPoll();
  }, 1000);
}

// =========================================================================
// COPILOT PROVIDERS, CRITIC & PARAMETER BATCH HELPERS
// =========================================================================
const CRITIC_I18N = {
  critiqueBtn: ['🧐 Krytyk 4-rzutowy', '🧐 4-View Critic'],
  critiqueRunning: ['🧐 Krytyk analizuje 4 rzuty 3D...', '🧐 Critic analyzing 4-view renders...'],
  critiqueApproved: ['✅ Zatwierdzono', '✅ Approved'],
  critiqueNeedsWork: ['⚠️ Wymaga poprawek', '⚠️ Needs refinement'],
  critiqueStrengths: ['Zalety:', 'Strengths:'],
  critiqueDefects: ['Wady / uwagi:', 'Defects / issues:'],
  critiqueFixBtn: ['🔧 Popraw wg krytyka', '🔧 Refine using critic feedback'],
  appliedLog: ['✅ Zastosowano parametry AI', '✅ Applied AI parameters'],
};

const ASSIST_PARAM_LABELS = {
  bounding_box_mm: ['Wymiary X×Y×Z [mm]', 'Size X×Y×Z [mm]'],
  material: ['Materiał', 'Material'],
  bio_pattern: ['Wzór bioniczny', 'Bionic pattern'],
  construction_mode: ['Forma konstrukcyjna', 'Structural form'],
  spatial_freedom: ['Ekspansja 3D', '3D spatial freedom'],
  internal_core_expansion: ['Ekspansja struktur wewn.', 'Internal core expansion'],
  core_expansion_mode: ['Tryb ekspansji rdzenia', 'Core expansion mode'],
  avian_core_reinforcement: ['Wzmocnienie ptasim rdzeniem', 'Avian core reinforcement'],
  epiphysis_diaphysis_gradient: ['Gradient Epifiza–Trzon', 'Epiphysis-diaphysis gradient'],
  anisotropic_bending_expansion: ['Kierunkowa ekspansja zginania', 'Anisotropic bending expansion'],
  bionic_flair: ['Ekspresja bioniczna', 'Bionic flair'],
  material_purpose: ['Po co materiał (0 oszczędnie, 1 hojnie)', 'What the material is for (0 sparing, 1 generous)'],
  optimizer_method: ['Algorytm MES', 'FEM method'],
  target_safety_factor: ['Współczynnik SF', 'Safety factor SF'],
  gravity_g: ['Grawitacja [g]', 'Gravity [g]'],
  dynamic_factor: ['Przeciążenie dyn.', 'Dynamic factor'],
  force_n: ['Siła robocza [N]', 'Working force [N]'],
  live_load_mass_kg: ['Masa użytkowa [kg]', 'Live load mass [kg]'],
  snow_kpa: ['Śnieg [kPa]', 'Snow [kPa]'],
  wind_kpa: ['Wiatr [kPa]', 'Wind [kPa]'],
  wind_dir_deg: ['Kierunek wiatru [°]', 'Wind direction [°]'],
  primary_load_dir: ['Kierunek obciążenia', 'Load direction'],
  volume_fraction: ['Frakcja objętości', 'Volume fraction'],
  cortical_shell_mm: ['Grubość ścianki [mm]', 'Shell thickness [mm]'],
  trabecular_porosity: ['Porowatość', 'Porosity'],
  trabecular_scale_mm: ['Skala komórek [mm]', 'Cell scale [mm]'],
  mesh_quality: ['Jakość siatki', 'Mesh quality'],
  nozzle_mm: ['Dysza [mm]', 'Nozzle [mm]'],
  design_scope: ['Tryb projektu', 'Design scope'],
  print_structure_mode: ['Strategia druku 3D', '3D print strategy'],
  internal_core_mode: ['Struktura wnętrza', 'Internal core'],
  flat_base_cut: ['Płaska podstawa 3D', 'Flat 3D base cut'],
  perturbation_strength: ['Eksploracja SGLD', 'SGLD exploration'],
  spatial_dropout_rate: ['Dropout przestrzenny', 'Spatial dropout'],
  random_seed: ['Ziarno losowe (Seed)', 'Random seed'],
  genetic_enabled: ['Algorytm genetyczny', 'Genetic algorithm'],
  ga_population_size: ['Populacja GA', 'GA population'],
  ga_generations: ['Pokolenia GA', 'GA generations'],
  ga_mutation_rate: ['Mutacja GA', 'GA mutation'],
  wolff_field_align: ['Wyrównanie Wolffa', 'Wolff field alignment'],
  murray_vascular_channels: ['Kanały Murraya', 'Murray vascular channels'],
  vascular_root_mm: ['Pień naczyniowy [mm]', 'Vascular root [mm]'],
  printer_profile: ['Profil drukarki', 'Printer profile'],
  mattheck_bio_fillet: ['Bio-Fillet Matthecka', 'Mattheck bio-fillet'],
  multiscale_hierarchy: ['Hierarchia wieloskalowa', 'Multiscale hierarchy'],
  stress_streamline_ribs: ['Żebra wzdłuż naprężeń', 'Stress streamline ribs'],
  organic_warp_strength: ['Organiczne wygięcie', 'Organic warp'],
  bionic_fenestration: ['Okna bioniczne', 'Bionic fenestration'],
  tensegrity_dual_material: ['Mięsień + Kość (2 materiały)', 'Muscle + Bone (dual material)'],
  foam_fiber_reinforcement: ['Zbrojenie piany włóknem', 'Foam fiber reinforcement'],
};

function assistT(key) {
  const pair = CRITIC_I18N[key];
  if (!pair) return key;
  return window.currentLang === 'en' ? pair[1] : pair[0];
}

let assistProvidersData = null;
let lastCriticResult = null;

function gatherAssistCurrentDiagnostics() {
  if (!currentState) return {};
  const sm = currentState.solver_meta || {};
  const pr = currentState.print_report || {};
  const wa = pr.wall_audit || {};
  const pa = pr.percolation_audit || {};
  const bf = currentState.bed_fit || {};
  const out = {};
  if (sm.safety_factor !== undefined) out.safety_factor = sm.safety_factor;
  if (sm.max_von_mises_mpa !== undefined) out.max_von_mises_mpa = sm.max_von_mises_mpa;
  if (sm.allowable_stress_mpa !== undefined) out.allowable_stress_mpa = sm.allowable_stress_mpa;
  if (sm.faces !== undefined) out.faces = sm.faces;
  if (sm.first_eigenfreq_hz !== undefined) out.first_eigenfreq_hz = sm.first_eigenfreq_hz;
  if (sm.buckling_load_factor !== undefined) out.buckling_load_factor = sm.buckling_load_factor;
  if (sm.stability_ok !== undefined) out.stability_ok = sm.stability_ok;
  if (sm.stress_concentration_kt !== undefined) out.stress_concentration_kt = sm.stress_concentration_kt;
  if (sm.vascular_report !== undefined) out.vascular_report = sm.vascular_report;
  else if (sm.vascular_summary !== undefined) out.vascular_report = sm.vascular_summary;
  if (pr.dfam_enforced !== undefined) out.dfam_enforced = Boolean(pr.dfam_enforced);
  if (wa.thin_wall_pct !== undefined) out.thin_wall_pct = wa.thin_wall_pct;
  if (wa.wall_thickness_ok !== undefined) out.wall_thickness_ok = wa.wall_thickness_ok;
  if (pa.drain_ok !== undefined) out.drain_ok = pa.drain_ok;
  if (bf.fits_on_bed !== undefined) out.bed_fits = bf.fits_on_bed;
  if (pr.best_orientation_overhang_pct !== undefined) out.overhang_pct = pr.best_orientation_overhang_pct;
  if (pr.is_watertight !== undefined) out.watertight = pr.is_watertight;
  const paretoArr = sm.genetic_report?.pareto_front
    || currentState.variants_batch?.variants
    || currentState.pareto_variants;
  if (Array.isArray(paretoArr)) out.pareto_count = paretoArr.length;
  return out;
}

function _appendAssistBubble(role, text, metaText = '', warnText = '') {
  const log = document.getElementById('assistLog');
  if (!log) return;
  const box = document.createElement('div');
  box.className = `assist-msg ${role === 'user' ? 'user' : 'assistant'}`;
  const main = document.createElement('div');
  main.textContent = text;
  box.appendChild(main);
  if (warnText) {
    const w = document.createElement('div');
    w.className = 'assist-msg-warn';
    w.textContent = warnText;
    box.appendChild(w);
  }
  if (metaText) {
    const m = document.createElement('div');
    m.className = 'assist-msg-meta';
    m.textContent = metaText;
    box.appendChild(m);
  }
  log.appendChild(box);
  log.scrollTop = log.scrollHeight;
}

function _renderAssistLogFromMessages() {
  const log = document.getElementById('assistLog');
  if (!log) return;
  log.innerHTML = '';
  if (assistMessages.length === 0) {
    _appendAssistBubble('assistant', assistT('welcome'));
    return;
  }
  for (const m of assistMessages) {
    _appendAssistBubble(m.role, m.content, m.meta || '', m.warning || '');
  }
}

function _formatAssistVal(key, val) {
  if (val === undefined || val === null || val === '') return '—';
  if (key === 'bounding_box_mm' && Array.isArray(val)) return val.join('×');
  if (
    typeof val === 'boolean'
    || key === 'flat_base_cut'
    || key === 'genetic_enabled'
    || key === 'wolff_field_align'
    || key === 'murray_vascular_channels'
  ) {
    return val ? assistT('yes') : assistT('no');
  }
  return String(val);
}

function _valuesEqual(key, a, b) {
  if (key === 'bounding_box_mm' && Array.isArray(a) && Array.isArray(b)) {
    return a.length === 3 && b.length === 3 && a.every((v, i) => Math.abs(Number(v) - Number(b[i])) < 0.05);
  }
  if (typeof a === 'number' || typeof b === 'number') {
    const na = Number(a);
    const nb = Number(b);
    if (!Number.isNaN(na) && !Number.isNaN(nb)) return Math.abs(na - nb) < 1e-4;
  }
  return Boolean(a) === Boolean(b) && typeof a === 'boolean' ? true : String(a) === String(b);
}

window.gatherAssistCurrentParams = () => {
  const num = (id, def = 0) => {
    const v = parseFloat(document.getElementById(id)?.value);
    return Number.isFinite(v) ? v : def;
  };
  return {
    bounding_box_mm: [num('inpDimX', 160), num('inpDimY', 120), num('inpDimZ', 80)],
    material: document.getElementById('materialSelect')?.value || 'pla',
    bio_pattern: document.getElementById('bioPattern')?.value || 'trabecular_bone',
    construction_mode: document.getElementById('constructionMode')?.value || 'solid_shell',
    spatial_freedom: num('rngSpatialFreedom', 0),
    internal_core_expansion: num('rngCoreExpansion', 0),
    core_expansion_mode: document.getElementById('coreExpansionMode')?.value || 'stress_adaptive',
    avian_core_reinforcement: num('rngAvianReinforcement', 0),
    epiphysis_diaphysis_gradient: Boolean(document.getElementById('chkEpiphysisGradient')?.checked),
    anisotropic_bending_expansion: Boolean(document.getElementById('chkAnisoExpansion')?.checked),
    bionic_flair: num('rngBionicFlair', 0.55),
    material_purpose: currentState?.spec?.bionic?.material_purpose ?? 0.5,
    optimizer_method: document.getElementById('optMethod')?.value || 'auto_supreme',
    target_safety_factor: num('rngSafetyFactor', 2.0),
    gravity_g: num('rngGrav', 1.0),
    dynamic_factor: num('rngDyn', 1.0),
    force_n: num('rngForce', 250),
    live_load_mass_kg: num('rngLiveMassKg', 25),
    snow_kpa: num('rngSnow', 0),
    wind_kpa: num('rngWind', 0),
    wind_dir_deg: num('rngWindDir', 0),
    primary_load_dir: document.getElementById('primaryLoadDirSelect')?.value || 'auto',
    volume_fraction: num('rngVf', 0.35),
    cortical_shell_mm: num('rngCortical', 2.0),
    trabecular_porosity: num('rngPorosity', 0.42),
    trabecular_scale_mm: num('rngScale', 8.5),
    mesh_quality: document.getElementById('meshQuality')?.value || 'standard',
    nozzle_mm: num('nozzleSelect', 0.4),
    design_scope: manufacturingCtrl.getDesignScope(),
    print_structure_mode: manufacturingCtrl.getPrintMode(),
    internal_core_mode: manufacturingCtrl.getInternalCoreMode(),
    flat_base_cut: Boolean(document.getElementById('chkFlatBase')?.checked),
    perturbation_strength: num('rngPerturbStrength', 0.15),
    spatial_dropout_rate: num('rngSpatialDropout', 0.10),
    random_seed: Math.round(num('inpRandomSeed', 42)),
    genetic_enabled: Boolean(document.getElementById('chkGeneticEnabled')?.checked),
    ga_population_size: Math.round(num('inpGaPop', 6)),
    ga_generations: Math.round(num('inpGaGen', 3)),
    ga_mutation_rate: num('rngGaMut', 0.25),
    wolff_field_align: Boolean(document.getElementById('chkWolffAlign')?.checked),
    murray_vascular_channels: Boolean(document.getElementById('chkMurrayVascular')?.checked),
    vascular_root_mm: num('rngVascularRoot', 4.0),
    printer_profile: document.getElementById('bedPresetSelect')?.value || currentState?.spec?.bionic?.printer_profile || 'creality_k1',
    mattheck_bio_fillet: num('rngBioFillet', 0),
    multiscale_hierarchy: num('rngMultiscale', 0),
    stress_streamline_ribs: num('rngStreamlineRibs', 0),
    organic_warp_strength: num('rngOrganicWarp', 0),
    bionic_fenestration: num('rngFenestration', 0),
    tensegrity_dual_material: Boolean(document.getElementById('chkTensegrityDual')?.checked),
    foam_fiber_reinforcement: num('rngFoamFiber', 0),
  };
};

function _syncCopilotModelSelect(providerObj) {
  const mSel = document.getElementById('copilotModelSelect');
  if (!mSel || !providerObj) return;
  const models = providerObj.models || [];
  if (!models.length) {
    mSel.innerHTML = '';
    mSel.style.display = 'none';
    return;
  }
  const savedModel = localStorage.getItem(`biotop_assist_model_${providerObj.id}`) || localStorage.getItem('biotop_assist_model');
  const validIds = new Set(models.map(m => (typeof m === 'object' ? m.id : m)));
  const wantModel = (savedModel && validIds.has(savedModel)) ? savedModel : (providerObj.default_model || '');
  mSel.innerHTML = '';
  for (const m of models) {
    const mId = typeof m === 'object' ? m.id : m;
    const mLbl = typeof m === 'object' ? (m.label || m.id) : m;
    const opt = document.createElement('option');
    opt.value = mId;
    opt.textContent = mLbl;
    if (mId === wantModel) opt.selected = true;
    mSel.appendChild(opt);
  }
  if (!mSel.value && mSel.options.length > 0) mSel.selectedIndex = 0;
  mSel.style.display = 'inline-block';
}

function _syncCopilotProviderNote(providerObj) {
  const noteEl = document.getElementById('copilotProviderNote');
  if (!noteEl) return;
  if (!providerObj) {
    noteEl.style.display = 'none';
    return;
  }
  const isEn = window.currentLang === 'en';
  const note = isEn ? (providerObj.note_en || '') : (providerObj.note_pl || '');
  if (!note) {
    noteEl.style.display = 'none';
    return;
  }
  noteEl.style.display = 'block';
  noteEl.textContent = (providerObj.available ? '🟢 ' : '⚠️ ') + note;
}

function _populateCopilotProviderSelect() {
  if (!assistProvidersData) return;
  const providers = assistProvidersData.providers || [];
  const dst = document.getElementById('copilotProviderSelect');
  const spotDst = document.getElementById('morfoSpotlightProviderSelect');
  if (!dst && !spotDst) return;
  const savedProv = localStorage.getItem('biotop_assist_provider');
  const currentVal = dst?.value || spotDst?.value || savedProv || assistProvidersData.default_provider || 'claude_cli';
  const isEn = window.currentLang === 'en';

  let chosen = null;
  for (const p of providers) {
    if (p.id === currentVal && p.available) chosen = p.id;
  }
  if (!chosen) {
    const fallback = providers.find(p => p.available);
    chosen = fallback ? fallback.id : 'heuristic_assistant';
  }

  for (const sel of [dst, spotDst]) {
    if (!sel) continue;
    sel.innerHTML = '';
    for (const p of providers) {
      const opt = document.createElement('option');
      opt.value = p.id;
      const baseLbl = isEn ? (p.label_en || p.id) : (p.label_pl || p.id);
      opt.textContent = p.available ? baseLbl : `⚠️ ${baseLbl}`;
      opt.disabled = !p.available;
      sel.appendChild(opt);
    }
    sel.value = chosen;
  }
  const activeProv = providers.find(x => x.id === chosen);
  if (activeProv) {
    _syncCopilotModelSelect(activeProv);
    _syncCopilotProviderNote(activeProv);
  }
}

window.onCopilotProviderChange = () => {
  const copSel = document.getElementById('copilotProviderSelect');
  const spotSel = document.getElementById('morfoSpotlightProviderSelect');
  if (!copSel) return;
  if (spotSel && spotSel.value !== copSel.value) spotSel.value = copSel.value;
  const p = (assistProvidersData?.providers || []).find(x => x.id === copSel.value);
  if (p) {
    localStorage.setItem('biotop_assist_provider', p.id);
    _syncCopilotModelSelect(p);
    _syncCopilotProviderNote(p);
  }
};

window.onMorfoSpotlightProviderChange = () => {
  const spotSel = document.getElementById('morfoSpotlightProviderSelect');
  const copSel = document.getElementById('copilotProviderSelect');
  if (!spotSel) return;
  if (copSel) copSel.value = spotSel.value;
  window.onCopilotProviderChange();
};

window.onCopilotModelChange = () => {
  const pId = document.getElementById('copilotProviderSelect')?.value;
  const mVal = document.getElementById('copilotModelSelect')?.value;
  if (pId && mVal) {
    localStorage.setItem('biotop_assist_model', mVal);
    localStorage.setItem(`biotop_assist_model_${pId}`, mVal);
  }
};

window.refreshAssistantProviders = async () => {
  try {
    const resp = await apiFetch('/api/ai/assistant/providers');
    if (resp.ok) {
      assistProvidersData = await resp.json();
      _populateCopilotProviderSelect();
    }
  } catch (_e) {
    // Keep silent if providers endpoint unreachable
  }
};

window.initAssistant = async () => {
  await window.refreshAssistantProviders();
  if (typeof aiCopilot !== 'undefined' && aiCopilot) {
    aiCopilot.loadDesignerMemory().catch(() => {});
  }
};

function _clearAssistHighlights() {
  document.querySelectorAll('.assist-changed').forEach(el => el.classList.remove('assist-changed'));
}

function _applyControlValuesBatch(patchObj, highlight = true) {
  _clearAssistHighlights();
  const mark = (id) => {
    if (!highlight) return;
    const el = document.getElementById(id);
    if (el) el.classList.add('assist-changed');
  };

  if (Array.isArray(patchObj.bounding_box_mm) && patchObj.bounding_box_mm.length === 3) {
    const [bx, by, bz] = patchObj.bounding_box_mm;
    const ix = document.getElementById('inpDimX');
    const iy = document.getElementById('inpDimY');
    const iz = document.getElementById('inpDimZ');
    if (ix) { ix.value = bx; mark('inpDimX'); }
    if (iy) { iy.value = by; mark('inpDimY'); }
    if (iz) { iz.value = bz; mark('inpDimZ'); }
    window.onDimensionsInputChange();
  }

  if (patchObj.material !== undefined) {
    const mSel = document.getElementById('materialSelect');
    if (mSel) {
      mSel.value = patchObj.material;
      userEditedMaterial = true;
      if (currentState?.materials?.[mSel.value]) updateMaterialSpecBar(currentState.materials[mSel.value]);
      mark('materialSelect');
    }
  }

  const charChanged = (
    patchObj.bio_pattern !== undefined ||
    patchObj.construction_mode !== undefined ||
    patchObj.spatial_freedom !== undefined ||
    patchObj.bionic_flair !== undefined
  );
  if (patchObj.bio_pattern !== undefined) {
    const bp = document.getElementById('bioPattern');
    if (bp) { bp.value = patchObj.bio_pattern; mark('bioPattern'); }
  }
  if (patchObj.construction_mode !== undefined) {
    const bm = document.getElementById('constructionMode');
    if (bm) { bm.value = patchObj.construction_mode; mark('constructionMode'); }
  }
  if (patchObj.spatial_freedom !== undefined) {
    const bsf = document.getElementById('rngSpatialFreedom');
    if (bsf) { bsf.value = patchObj.spatial_freedom; mark('rngSpatialFreedom'); }
  }
  if (patchObj.internal_core_expansion !== undefined) {
    const bce = document.getElementById('rngCoreExpansion');
    if (bce) { bce.value = patchObj.internal_core_expansion; mark('rngCoreExpansion'); }
    if (typeof window.onCoreExpansionInput === 'function') window.onCoreExpansionInput();
  }
  if (patchObj.core_expansion_mode !== undefined) {
    const bcem = document.getElementById('coreExpansionMode');
    if (bcem) { bcem.value = patchObj.core_expansion_mode; mark('coreExpansionMode'); }
  }
  if (patchObj.avian_core_reinforcement !== undefined) {
    const bav = document.getElementById('rngAvianReinforcement');
    if (bav) { bav.value = patchObj.avian_core_reinforcement; mark('rngAvianReinforcement'); }
    if (typeof window.onAvianReinforcementInput === 'function') window.onAvianReinforcementInput();
  }
  if (patchObj.epiphysis_diaphysis_gradient !== undefined) {
    const bepi = document.getElementById('chkEpiphysisGradient');
    if (bepi) { bepi.checked = Boolean(patchObj.epiphysis_diaphysis_gradient); mark('chkEpiphysisGradient'); }
  }
  if (patchObj.anisotropic_bending_expansion !== undefined) {
    const bani = document.getElementById('chkAnisoExpansion');
    if (bani) { bani.checked = Boolean(patchObj.anisotropic_bending_expansion); mark('chkAnisoExpansion'); }
  }
  const patchRngMap = [
    ['foam_fiber_reinforcement', 'rngFoamFiber', 'valFoamFiber'],
    ['mattheck_bio_fillet', 'rngBioFillet', 'valBioFillet'],
    ['multiscale_hierarchy', 'rngMultiscale', 'valMultiscale'],
    ['stress_streamline_ribs', 'rngStreamlineRibs', 'valStreamlineRibs'],
    ['organic_warp_strength', 'rngOrganicWarp', 'valOrganicWarp'],
    ['bionic_fenestration', 'rngFenestration', 'valFenestration'],
  ];
  for (const [key, rId, vId] of patchRngMap) {
    if (patchObj[key] !== undefined) {
      const el = document.getElementById(rId);
      if (el) { el.value = patchObj[key]; mark(rId); }
      const vEl = document.getElementById(vId);
      if (vEl) vEl.innerText = `${Math.round(Number(patchObj[key] || 0) * 100)}%`;
    }
  }
  if (patchObj.tensegrity_dual_material !== undefined) {
    const bt = document.getElementById('chkTensegrityDual');
    if (bt) { bt.checked = Boolean(patchObj.tensegrity_dual_material); mark('chkTensegrityDual'); }
  }
  if (patchObj.bionic_flair !== undefined) {
    const bfl = document.getElementById('rngBionicFlair');
    if (bfl) { bfl.value = patchObj.bionic_flair; mark('rngBionicFlair'); }
  }
  if (charChanged && typeof window.syncCharacterControls === 'function') {
    window.syncCharacterControls('bionic');
  }

  if (patchObj.optimizer_method !== undefined) {
    const oSel = document.getElementById('optMethod');
    if (oSel) { oSel.value = patchObj.optimizer_method; mark('optMethod'); }
  }
  if (charChanged && typeof window.updateHomogenHint === 'function') {
    window.updateHomogenHint(
      document.getElementById('bioPattern')?.value,
      document.getElementById('constructionMode')?.value,
      document.getElementById('optMethod')?.value,
    );
  }

  if (patchObj.target_safety_factor !== undefined) {
    const sl = document.getElementById('rngSafetyFactor');
    if (sl) {
      sl.value = patchObj.target_safety_factor;
      window.onSafetySliderInput();
      mark('rngSafetyFactor');
    }
  }

  if (patchObj.gravity_g !== undefined) {
    const gEl = document.getElementById('rngGrav');
    const gVal = parseFloat(patchObj.gravity_g);
    if (gEl && Number.isFinite(gVal)) {
      gEl.value = gVal;
      const vEl = document.getElementById('valGrav');
      const bEl = document.getElementById('gravBadge');
      if (vEl) vEl.innerText = `${gVal.toFixed(2)} g (${(gVal * 9.81).toFixed(1)} m/s²)`;
      if (bEl) bEl.innerText = `${gVal.toFixed(2)} g`;
      mark('rngGrav');
    }
  }

  if (patchObj.dynamic_factor !== undefined) {
    const dEl = document.getElementById('rngDyn');
    if (dEl) {
      dEl.value = patchObj.dynamic_factor;
      const vEl = document.getElementById('valDyn');
      if (vEl) vEl.innerText = `${patchObj.dynamic_factor}×`;
      mark('rngDyn');
    }
  }

  const hasKg = patchObj.live_load_mass_kg !== undefined;
  const hasFn = patchObj.force_n !== undefined;
  if (hasKg && !hasFn) {
    const mEl = document.getElementById('rngLiveMassKg');
    if (mEl) {
      mEl.value = patchObj.live_load_mass_kg;
      window.syncLiveMassToForce(patchObj.live_load_mass_kg);
      mark('rngLiveMassKg');
      mark('rngForce');
    }
  } else if (hasFn && !hasKg) {
    const fEl = document.getElementById('rngForce');
    if (fEl) {
      fEl.value = patchObj.force_n;
      window.syncForceToLiveMass(patchObj.force_n);
      mark('rngForce');
      mark('rngLiveMassKg');
    }
  } else if (hasKg && hasFn) {
    const mEl = document.getElementById('rngLiveMassKg');
    const fEl = document.getElementById('rngForce');
    const vmEl = document.getElementById('valLiveMassKg');
    const vfEl = document.getElementById('valForce');
    if (mEl) { mEl.value = patchObj.live_load_mass_kg; mark('rngLiveMassKg'); }
    if (fEl) { fEl.value = patchObj.force_n; mark('rngForce'); }
    if (vmEl) vmEl.innerText = `${Number(patchObj.live_load_mass_kg).toFixed(1)} kg`;
    if (vfEl) vfEl.innerText = `${patchObj.force_n} N`;
  }

  if (patchObj.primary_load_dir !== undefined) {
    const pSel = document.getElementById('primaryLoadDirSelect');
    if (pSel) {
      pSel.value = patchObj.primary_load_dir;
      window.onPrimaryLoadDirChange();
      mark('primaryLoadDirSelect');
    }
  }

  if (patchObj.snow_kpa !== undefined) {
    const sEl = document.getElementById('rngSnow');
    if (sEl) {
      sEl.value = patchObj.snow_kpa;
      const vEl = document.getElementById('valSnow');
      if (vEl) vEl.innerText = String(patchObj.snow_kpa);
      mark('rngSnow');
    }
  }
  if (patchObj.wind_kpa !== undefined) {
    const wEl = document.getElementById('rngWind');
    if (wEl) {
      wEl.value = patchObj.wind_kpa;
      const vEl = document.getElementById('valWind');
      if (vEl) vEl.innerText = String(patchObj.wind_kpa);
      mark('rngWind');
    }
  }
  if (patchObj.wind_dir_deg !== undefined) {
    const wdEl = document.getElementById('rngWindDir');
    if (wdEl) {
      wdEl.value = patchObj.wind_dir_deg;
      const vEl = document.getElementById('valWindDir');
      if (vEl) vEl.innerText = `${patchObj.wind_dir_deg}°`;
      mark('rngWindDir');
    }
  }

  if (patchObj.volume_fraction !== undefined) {
    const vfEl = document.getElementById('rngVf');
    if (vfEl) {
      vfEl.value = patchObj.volume_fraction;
      const vEl = document.getElementById('valVf');
      if (vEl) vEl.innerText = String(patchObj.volume_fraction);
      mark('rngVf');
    }
  }
  if (patchObj.cortical_shell_mm !== undefined) {
    const cEl = document.getElementById('rngCortical');
    if (cEl) {
      cEl.value = patchObj.cortical_shell_mm;
      const vEl = document.getElementById('valCortical');
      if (vEl) vEl.innerText = `${patchObj.cortical_shell_mm} mm`;
      mark('rngCortical');
    }
  }
  if (patchObj.trabecular_porosity !== undefined) {
    const pEl = document.getElementById('rngPorosity');
    if (pEl) {
      pEl.value = patchObj.trabecular_porosity;
      const vEl = document.getElementById('valPorosity');
      if (vEl) vEl.innerText = `${Math.round(Number(patchObj.trabecular_porosity) * 100)}%`;
      mark('rngPorosity');
    }
  }
  if (patchObj.trabecular_scale_mm !== undefined) {
    const scEl = document.getElementById('rngScale');
    if (scEl) {
      scEl.value = patchObj.trabecular_scale_mm;
      const vEl = document.getElementById('valScale');
      if (vEl) vEl.innerText = `${patchObj.trabecular_scale_mm} mm`;
      mark('rngScale');
    }
  }

  if (patchObj.mesh_quality !== undefined) {
    const mq = document.getElementById('meshQuality');
    const hw = document.getElementById('hwProfile');
    if (mq) {
      mq.value = patchObj.mesh_quality;
      if (hw && hw.value !== 'auto') {
        if (patchObj.mesh_quality === 'draft') hw.value = 'local_fast';
        else if (patchObj.mesh_quality === 'ultra') hw.value = 'high_end_workstation';
        else hw.value = 'local_rtx3060';
      }
      mark('meshQuality');
    }
  }

  if (patchObj.flat_base_cut !== undefined) {
    const fb = document.getElementById('chkFlatBase');
    if (fb) {
      fb.checked = Boolean(patchObj.flat_base_cut);
      mark('chkFlatBase');
    }
  }

  if (patchObj.nozzle_mm !== undefined) {
    const nz = document.getElementById('nozzleSelect');
    if (nz) {
      const targetStr = String(patchObj.nozzle_mm);
      const hasOpt = Array.from(nz.options).some(o => Math.abs(parseFloat(o.value) - Number(patchObj.nozzle_mm)) < 0.01);
      if (hasOpt) {
        const matchOpt = Array.from(nz.options).find(o => Math.abs(parseFloat(o.value) - Number(patchObj.nozzle_mm)) < 0.01);
        nz.value = matchOpt ? matchOpt.value : targetStr;
      } else {
        const opt = document.createElement('option');
        opt.value = targetStr;
        opt.textContent = `${targetStr} mm`;
        nz.appendChild(opt);
        nz.value = targetStr;
      }
      if (typeof manufacturingCtrl.onPrintWallManualChange === 'function') {
        manufacturingCtrl.onPrintWallManualChange();
      }
      mark('nozzleSelect');
    }
  }

  if (patchObj.design_scope !== undefined) {
    manufacturingCtrl.setDesignScope(patchObj.design_scope, false);
    mark(patchObj.design_scope === 'print_3d' ? 'btnScopePrint3d' : 'btnScopeConceptual');
  }

  if (patchObj.print_structure_mode !== undefined) {
    manufacturingCtrl.setPrintStructureMode(patchObj.print_structure_mode, false);
    mark('print3dSettingsWrap');
  }

  if (patchObj.internal_core_mode !== undefined) {
    manufacturingCtrl.setInternalCoreMode(patchObj.internal_core_mode, false);
    mark('conceptualCoreSelect');
    mark('printInfillCoreSelect');
  }

  if (patchObj.perturbation_strength !== undefined) {
    const ps = document.getElementById('rngPerturbStrength');
    if (ps) {
      ps.value = patchObj.perturbation_strength;
      const lbl = document.getElementById('valPerturbStrength');
      if (lbl) lbl.innerText = `${Math.round(Number(patchObj.perturbation_strength) * 100)}%`;
      mark('rngPerturbStrength');
    }
  }

  if (patchObj.spatial_dropout_rate !== undefined) {
    const sd = document.getElementById('rngSpatialDropout');
    if (sd) {
      sd.value = patchObj.spatial_dropout_rate;
      const lbl = document.getElementById('valSpatialDropout');
      if (lbl) lbl.innerText = `${Math.round(Number(patchObj.spatial_dropout_rate) * 100)}%`;
      mark('rngSpatialDropout');
    }
  }

  if (patchObj.random_seed !== undefined) {
    const rs = document.getElementById('inpRandomSeed');
    if (rs) {
      rs.value = Math.round(Number(patchObj.random_seed));
      mark('inpRandomSeed');
    }
  }

  if (patchObj.genetic_enabled !== undefined) {
    const ge = document.getElementById('chkGeneticEnabled');
    if (ge) {
      ge.checked = Boolean(patchObj.genetic_enabled);
      mark('chkGeneticEnabled');
    }
  }

  if (patchObj.ga_population_size !== undefined) {
    const gp = document.getElementById('inpGaPop');
    if (gp) {
      gp.value = Math.round(Number(patchObj.ga_population_size));
      mark('inpGaPop');
    }
  }

  if (patchObj.ga_generations !== undefined) {
    const gg = document.getElementById('inpGaGen');
    if (gg) {
      gg.value = Math.round(Number(patchObj.ga_generations));
      mark('inpGaGen');
    }
  }

  if (patchObj.ga_mutation_rate !== undefined) {
    const gm = document.getElementById('rngGaMut');
    if (gm) {
      gm.value = patchObj.ga_mutation_rate;
      const lbl = document.getElementById('valGaMut');
      if (lbl) lbl.innerText = `${Math.round(Number(patchObj.ga_mutation_rate) * 100)}%`;
      mark('rngGaMut');
    }
  }

  if (patchObj.wolff_field_align !== undefined) {
    const waEl = document.getElementById('chkWolffAlign');
    if (waEl) {
      waEl.checked = Boolean(patchObj.wolff_field_align);
      mark('chkWolffAlign');
    }
  }

  if (patchObj.murray_vascular_channels !== undefined) {
    const mvEl = document.getElementById('chkMurrayVascular');
    if (mvEl) {
      mvEl.checked = Boolean(patchObj.murray_vascular_channels);
      syncMurrayVascularUI();
      mark('chkMurrayVascular');
    }
  }

  if (patchObj.vascular_root_mm !== undefined) {
    const vrEl = document.getElementById('rngVascularRoot');
    const vrVal = parseFloat(patchObj.vascular_root_mm);
    if (vrEl && Number.isFinite(vrVal)) {
      vrEl.value = vrVal;
      const lbl = document.getElementById('valVascularRoot');
      if (lbl) lbl.innerText = `${vrVal.toFixed(1)} mm`;
      mark('rngVascularRoot');
    }
  }

  if (patchObj.printer_profile !== undefined && patchObj.printer_profile) {
    const bpSel = document.getElementById('bedPresetSelect');
    const pid = String(patchObj.printer_profile);
    if (bpSel) {
      if (Array.from(bpSel.options).some((o) => o.value === pid)) {
        bpSel.value = pid;
      } else {
        const opt = document.createElement('option');
        opt.value = pid;
        opt.textContent = pid;
        bpSel.appendChild(opt);
        bpSel.value = pid;
      }
      if (pid !== 'custom') {
        const bed = currentState?.printer_presets?.[pid]?.bed_mm || FALLBACK_BEDS[pid];
        if (bed) {
          const bx = document.getElementById('bedX');
          const by = document.getElementById('bedY');
          const bz = document.getElementById('bedZ');
          if (bx) bx.value = bed[0];
          if (by) by.value = bed[1];
          if (bz) bz.value = bed[2];
        }
      }
      if (typeof refreshLiveBedState === 'function') refreshLiveBedState(pid);
      mark('bedPresetSelect');
    }
  }

  if (typeof window.updateLoadBudgetPreview === 'function') {
    window.updateLoadBudgetPreview();
  }
}

function pushCopilotUndoSnapshot() {
  if (typeof historyMgr !== 'undefined' && historyMgr && !historyMgr.isRestoring() && currentState?.spec) {
    try {
      historyMgr.push(buildSpecFromControls(true));
    } catch (_e) {
      historyMgr.push(currentState.spec);
    }
  }
}

function applyAssistParamsObj(paramsObj) {
  if (!paramsObj || typeof paramsObj !== 'object' || Object.keys(paramsObj).length === 0) return false;
  _applyControlValuesBatch(paramsObj, true);
  window.logActivity(`${assistT('appliedLog')} (${Object.keys(paramsObj).length})`, 'info');
  window.scheduleRebuild(false);
  return true;
}

window.applyAssistParamsObj = applyAssistParamsObj;

function _renderCriticResultCard(res) {
  const card = document.getElementById('aiCritiqueResultCard');
  if (!card) return;
  if (!res || !res.critic) {
    card.style.display = 'none';
    card.innerHTML = '';
    return;
  }
  const c = res.critic;
  const score = Number(c.score_0_10 ?? 0);
  const approved = Boolean(c.approved);
  const badgeColor = approved ? 'var(--ok-text)' : (score >= 6.0 ? 'var(--warn-text)' : 'var(--err-text)');
  const statusLbl = approved ? assistT('critiqueApproved') : assistT('critiqueNeedsWork');
  const strengths = Array.isArray(c.strengths) ? c.strengths.filter(Boolean).slice(0, 4) : [];
  const defects = Array.isArray(c.defects) ? c.defects.filter(Boolean).slice(0, 5) : [];
  const warnHtml = res.warning
    ? `<div style="font-size:0.69rem; color:var(--warn-text);">⚠️ ${escapeHtml(res.warning)}</div>`
    : '';
  const strengthsHtml = strengths.length
    ? `<div><div style="font-weight:700; color:var(--ok-text);">${escapeHtml(assistT('critiqueStrengths'))}</div><ul class="ai-critique-list">${strengths.map(s => `<li>${escapeHtml(s)}</li>`).join('')}</ul></div>`
    : '';
  const defectsHtml = defects.length
    ? `<div><div style="font-weight:700; color:var(--warn-text);">${escapeHtml(assistT('critiqueDefects'))}</div><ul class="ai-critique-list">${defects.map(d => `<li>${escapeHtml(d)}</li>`).join('')}</ul></div>`
    : '';
  const fixTxt = String(c.fix_instructions || defects.join('; ') || '').trim();
  const fixBtnHtml = fixTxt
    ? `<button type="button" class="btn btn-sm" style="justify-content:center; border-color:var(--accent); color:var(--accent);" onclick="applyCriticFixInstructions()">${escapeHtml(assistT('critiqueFixBtn'))}</button>`
    : '';

  card.style.display = 'flex';
  card.innerHTML = `
    <div class="ai-critique-head">
      <span style="color:${badgeColor};">${escapeHtml(statusLbl)}</span>
      <span class="status-pill" style="color:${badgeColor};">${score.toFixed(1)} / 10</span>
    </div>
    ${warnHtml}
    ${strengthsHtml}
    ${defectsHtml}
    ${fixBtnHtml}
  `;
}

window.runCurrentModelCritique = async () => {
  const btn = document.getElementById('btnCritiqueCurrent');
  const isEn = window.currentLang === 'en';
  const promptTxt = (document.getElementById('aiPromptInput')?.value || '').trim()
    || (currentState?.spec?.name || (isEn ? 'Current BioTop model' : 'Aktualny model BioTop'));
  const { critic_provider, critic_model } = getSelectedCriticSpec();
  const fallbackProv = document.getElementById('aiProviderSelect')?.value || 'claude_cli';
  const effectiveProv = critic_provider || (fallbackProv === 'antigravity_mcp' ? 'claude_cli' : fallbackProv);
  const effectiveModel = critic_provider ? critic_model : (getSelectedModelName() || undefined);

  if (btn) {
    btn.disabled = true;
    btn.textContent = assistT('critiqueRunning');
  }
  try {
    const res = await postJson('/api/ai/critique', {
      prompt: promptTxt,
      critic_provider: effectiveProv,
      critic_model: effectiveModel,
      effort: getSelectedEffort() || 'high',
      reference_ids: Array.isArray(selectedRefIds) ? selectedRefIds : [],
      design_preferences: getDesignPreferencesFromControls(true),
    }, isEn ? 'Critic evaluation failed' : 'Błąd oceny Krytyka');
    lastCriticResult = res;
    _renderCriticResultCard(res);
  } catch (err) {
    showAgToast(`❌ ${err?.message || err}`, 'err');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = assistT('critiqueBtn');
    }
  }
};

window.applyCriticFixInstructions = () => {
  const c = lastCriticResult?.critic;
  if (!c) return;
  const fix = String(c.fix_instructions || (Array.isArray(c.defects) ? c.defects.join('; ') : '') || '').trim();
  if (!fix) return;
  const inp = document.getElementById('aiPromptInput');
  if (inp) {
    inp.value = fix;
    inp.focus();
  }
  window.generateWithAI(true);
};

// =========================================================================
// AI STUDIO COPILOT CONTROLLER (Ctrl+K Omni-Bar, Actions, Vision, Memory)
// =========================================================================
function executeDownloadUrl(url, filename = '') {
  if (!url || typeof url !== 'string' || !url.startsWith('/api/download/')) return false;
  const a = document.createElement('a');
  a.href = url;
  if (filename) a.download = filename;
  else a.setAttribute('download', '');
  document.body.appendChild(a);
  a.click();
  a.remove();
  return true;
}

const aiCopilot = createAiCopilotController({
  getCurrentState: () => currentState,
  getRenderer: () => renderer,
  getScene: () => scene,
  getCamera: () => camera,
  // Used by ai_copilot.js captureViewportSnapshotBase64() -> viewport_snapshot_base64
  renderOnce: () => {
    if (controls && renderer && scene && camera) {
      controls.update();
      renderer.render(scene, camera);
    }
  },
  pushUndoSnapshot: pushCopilotUndoSnapshot,
  gatherAssistCurrentParams: () => window.gatherAssistCurrentParams(),
  gatherAssistCurrentDiagnostics: () => gatherAssistCurrentDiagnostics(),
  applyAssistParamsObj,
  useForces: (forces) => promptDirector.useForces(forces),
  shownForces: () => promptDirector.shownForces(),
  executeDownloadUrl,
  apiFetch,
  postJson,
  showAgToast,
  escapeHtml,
});

window.openCopilotOmniBar = (prefillText = null) => {
  if (typeof window.closeAllHeaderMenus === 'function') window.closeAllHeaderMenus();
  return aiCopilot.openOmniBar(prefillText);
};
window.runMorfoSpotlightCommand = () => {
  const inp = document.getElementById('morfoSpotlightInput');
  const cmd = (inp?.value || '').trim();
  if (!cmd) {
    window.openCopilotOmniBar();
    return;
  }
  aiCopilot.openOmniBar(cmd);
  if (inp) inp.value = '';
  return aiCopilot.runOmniCommand(cmd);
};
window.closeCopilotOmniBar = () => aiCopilot.closeOmniBar();
window.runCopilotOmniCommand = (promptOverride = null, options = {}) => aiCopilot.runOmniCommand(promptOverride, options);
window.executeCopilotActions = (actions, options = {}) => aiCopilot.executeStudioActions(actions ?? [], options);
window.applyCopilotPendingParams = (customParams = null) => aiCopilot.applyPendingParams(customParams);
window.diagnoseModelWithAI = (focusTopic = '') => {
  const topic = String(focusTopic || '').trim().toLowerCase();
  let resolved = topic;
  if (topic === 'fem') {
    const sm = currentState?.solver_meta || {};
    const targetSf = Number(currentState?.spec?.optimizer?.target_safety_factor ?? document.getElementById('rngSafetyFactor')?.value ?? 2.0);
    const sf = Number(sm.safety_factor);
    const buck = Number(sm.buckling_load_factor);
    if (Number.isFinite(sf) && sf < targetSf) resolved = 'sf';
    else if (sm.stability_ok === false || (Number.isFinite(buck) && buck < 1.25)) resolved = 'buckling';
    else resolved = 'sf';
  } else if (topic === 'dfam') {
    const pr = currentState?.print_report || {};
    const wa = pr.wall_audit || {};
    const pa = pr.percolation_audit || {};
    const dfamEnforced = pr.dfam_enforced !== false;
    if (dfamEnforced && (wa.wall_thickness_ok === false || (Number.isFinite(Number(wa.thin_wall_pct)) && Number(wa.thin_wall_pct) > 10))) resolved = 'thin_wall';
    else if (dfamEnforced && (pa.drain_ok === false || (Number(pa.trapped_pocket_count) > 0 && pa.void_percolating === false))) resolved = 'drain';
    else resolved = 'thin_wall';
  }
  return aiCopilot.diagnoseCurrentModel(resolved);
};
window.toggleCopilotVoice = () => aiCopilot.toggleVoiceCommand();
window.saveCopilotMemory = (overrideData = null) => aiCopilot.saveDesignerMemory(overrideData);

let currentVariantBatchId = null;
let lastVariantsBatch = null;
const _paretoChartStore = {};

function _lerpColorHex(t) {
  const u = Math.max(0, Math.min(1, t));
  // Emerald #10b981 (16, 185, 129) -> Amber #f59e0b (245, 158, 11)
  const r = Math.round(16 + (245 - 16) * u);
  const g = Math.round(185 + (158 - 185) * u);
  const b = Math.round(129 + (11 - 129) * u);
  return `rgb(${r},${g},${b})`;
}

function renderParetoSvgChart(containerEl, paretoPoints, targetSf, options = {}) {
  if (!containerEl) return;
  const raw = Array.isArray(paretoPoints) ? paretoPoints : [];
  const isEn = window.currentLang === 'en';
  const mini = Boolean(options.mini);
  const sourceKey = options.sourceKey || (mini ? 'mini' : 'modal');

  const pts = raw
    .map((p, idx) => {
      const vfVal = Number(p.vf_used ?? p.vf);
      const massVal = Number(p.mass_g ?? p.metrics?.mass_g);
      const hasVf = Number.isFinite(vfVal) && vfVal > 0;
      const xVal = hasVf ? vfVal : (Number.isFinite(massVal) ? massVal : NaN);
      const yVal = Number(p.safety_factor ?? p.metrics?.safety_factor);
      const ktVal = Number(p.kt_ratio ?? p.kt ?? 1.25);
      return {
        idx,
        raw: p,
        x: xVal,
        y: yVal,
        xKind: hasVf ? 'vf' : 'mass',
        kt: Number.isFinite(ktVal) ? ktVal : 1.25,
        label: p.label || p.bio_pattern || p.optimizer_method || `#${idx + 1}`,
        method: p.optimizer_method || p.construction_mode || '-',
        bio_pattern: p.bio_pattern || '',
        optimizer_method: p.optimizer_method || '',
        fitness: p.fitness,
        variant_id: p.variant_id || p.id || null,
      };
    })
    .filter((pt) => Number.isFinite(pt.x) && Number.isFinite(pt.y));

  if (!pts.length) {
    containerEl.style.display = 'none';
    containerEl.innerHTML = '';
    _paretoChartStore[sourceKey] = [];
    return;
  }

  _paretoChartStore[sourceKey] = pts;
  containerEl.style.display = 'flex';

  const useMassX = pts.every((pt) => pt.xKind === 'mass');
  const W = mini ? 330 : 540;
  const H = mini ? 148 : 196;
  const padL = mini ? 38 : 44;
  const padR = 16;
  const padT = 14;
  const padB = mini ? 28 : 32;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const xs = pts.map((p) => p.x);
  const ys = pts.map((p) => p.y);
  const tgtSf = Number(targetSf);
  if (Number.isFinite(tgtSf) && tgtSf > 0) ys.push(tgtSf);

  let minX = Math.min(...xs);
  let maxX = Math.max(...xs);
  if (Math.abs(maxX - minX) < 1e-6) {
    minX = Math.max(0, minX * 0.85 - (useMassX ? 5 : 0.04));
    maxX = maxX * 1.15 + (useMassX ? 5 : 0.04);
  } else {
    const padX = (maxX - minX) * 0.12;
    minX = Math.max(0, minX - padX);
    maxX = maxX + padX;
  }

  let minY = Math.min(...ys);
  let maxY = Math.max(...ys);
  if (Math.abs(maxY - minY) < 1e-6) {
    minY = Math.max(0, minY * 0.8 - 0.25);
    maxY = maxY * 1.2 + 0.25;
  } else {
    const padY = (maxY - minY) * 0.15;
    minY = Math.max(0, minY - padY);
    maxY = maxY + padY;
  }

  const sx = (val) => padL + ((val - minX) / Math.max(1e-9, maxX - minX)) * plotW;
  const sy = (val) => padT + plotH - ((val - minY) / Math.max(1e-9, maxY - minY)) * plotH;

  const yTicks = [minY, (minY + maxY) * 0.5, maxY];
  const xTicks = [minX, (minX + maxX) * 0.5, maxX];

  const sortedLinePts = [...pts]
    .sort((a, b) => a.x - b.x)
    .map((pt) => `${sx(pt.x).toFixed(1)},${sy(pt.y).toFixed(1)}`)
    .join(' ');

  const targetLineHtml = (Number.isFinite(tgtSf) && tgtSf >= minY && tgtSf <= maxY)
    ? `<line x1="${padL}" y1="${sy(tgtSf).toFixed(1)}" x2="${W - padR}" y2="${sy(tgtSf).toFixed(1)}" stroke="#f59e0b" stroke-width="1.2" stroke-dasharray="4 3" stroke-opacity="0.85" />` +
      `<text x="${W - padR - 2}" y="${Math.max(padT + 9, sy(tgtSf) - 3).toFixed(1)}" text-anchor="end" fill="#fbbf24" font-size="9" font-weight="700">min SF ${tgtSf.toFixed(1)}×</text>`
    : '';

  const gridHtml = yTicks.map((yv) => {
    const yy = sy(yv).toFixed(1);
    return `<line x1="${padL}" y1="${yy}" x2="${W - padR}" y2="${yy}" stroke="var(--border-soft)" stroke-width="0.8" />` +
      `<text x="${padL - 5}" y="${Number(yy) + 3}" text-anchor="end" fill="var(--muted)" font-size="9">${yv.toFixed(1)}</text>`;
  }).join('') +
  xTicks.map((xv) => {
    const xx = sx(xv).toFixed(1);
    const lbl = useMassX ? `${Math.round(xv)}g` : xv.toFixed(2);
    return `<line x1="${xx}" y1="${padT}" x2="${xx}" y2="${padT + plotH}" stroke="var(--border-soft)" stroke-width="0.8" />` +
      `<text x="${xx}" y="${padT + plotH + 12}" text-anchor="middle" fill="var(--muted)" font-size="9">${lbl}</text>`;
  }).join('');

  const dotsHtml = pts.map((pt, localIdx) => {
    const cx = sx(pt.x).toFixed(1);
    const cy = sy(pt.y).toFixed(1);
    const ktNorm = Math.max(0, Math.min(1, (pt.kt - 1.0) / 1.5));
    const fill = _lerpColorHex(ktNorm);
    const xLbl = useMassX ? `${pt.x.toFixed(1)} g` : `VF ${pt.x.toFixed(3)}`;
    const tip = `${pt.label} • ${pt.method} • ${xLbl} • SF ${pt.y.toFixed(2)}× • Kt ${pt.kt.toFixed(2)}`;
    const radius = mini ? 4.6 : 5.6;
    return `<circle class="pareto-pt" cx="${cx}" cy="${cy}" r="${radius}" fill="${fill}" stroke="var(--card-bg)" stroke-width="1.4" tabindex="0" role="button" data-pareto-source="${escapeHtml(sourceKey)}" data-pareto-idx="${localIdx}" onclick="onParetoPointClick(${localIdx}, '${escapeHtml(sourceKey)}')" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();onParetoPointClick(${localIdx},'${escapeHtml(sourceKey)}');}" aria-label="${escapeHtml(tip)}"><title>${escapeHtml(tip)}</title></circle>`;
  }).join('');

  const xAxisTitle = useMassX
    ? (isEn ? 'Mass [g]' : 'Masa [g]')
    : (isEn ? 'Volume Fraction (VF)' : 'Masa / VF');
  const titleTxt = isEn
    ? 'Pareto Frontier (Mass/VF vs Safety Factor)'
    : 'Front Pareto (Masa/VF vs Bezpieczeństwo SF)';
  const readoutId = `paretoReadout_${sourceKey}`;

  containerEl.innerHTML =
    `<div class="pareto-chart-header">` +
      `<span>📈 ${escapeHtml(titleTxt)}</span>` +
      `<span class="pareto-legend-row"><span>K<sub>t</sub> 1.0</span><span class="pareto-kt-bar"></span><span>2.5+</span></span>` +
    `</div>` +
    `<svg class="pareto-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${escapeHtml(titleTxt)}">` +
      gridHtml +
      `<line x1="${padL}" y1="${padT}" x2="${padL}" y2="${padT + plotH}" stroke="var(--border)" stroke-width="1.1" />` +
      `<line x1="${padL}" y1="${padT + plotH}" x2="${W - padR}" y2="${padT + plotH}" stroke="var(--border)" stroke-width="1.1" />` +
      targetLineHtml +
      (pts.length > 1 ? `<polyline points="${sortedLinePts}" fill="none" stroke="var(--accent)" stroke-width="1.4" stroke-opacity="0.55" />` : '') +
      dotsHtml +
      `<text x="${padL + plotW / 2}" y="${H - 4}" text-anchor="middle" fill="var(--text-soft)" font-size="9.5" font-weight="600">${escapeHtml(xAxisTitle)}</text>` +
      `<text x="11" y="${padT + plotH / 2}" text-anchor="middle" fill="var(--text-soft)" font-size="9.5" font-weight="600" transform="rotate(-90 11 ${padT + plotH / 2})">SF [×]</text>` +
    `</svg>` +
    `<div id="${readoutId}" class="pareto-hover-readout">${isEn ? 'Click a point to inspect or apply strategy.' : 'Kliknij punkt na wykresie, aby podejrzeć lub wybrać strategię.'}</div>`;

  containerEl.querySelectorAll('.pareto-pt').forEach((circle) => {
    circle.addEventListener('mouseenter', () => {
      const idx = Number(circle.dataset.paretoIdx);
      const pt = _paretoChartStore[sourceKey]?.[idx];
      const rd = document.getElementById(readoutId);
      if (pt && rd) {
        const xStr = pt.xKind === 'mass' ? `${pt.x.toFixed(1)} g` : `VF=${pt.x.toFixed(3)}`;
        rd.textContent = `${pt.label} (${pt.method}) • ${xStr} • SF=${pt.y.toFixed(2)}× • Kt=${pt.kt.toFixed(2)}`;
      }
    });
  });
}

window.onParetoPointClick = (idx, sourceKey = 'modal') => {
  const pts = _paretoChartStore[sourceKey] || _paretoChartStore.modal || _paretoChartStore.mini || [];
  const pt = pts[idx];
  if (!pt) return;
  const isEn = window.currentLang === 'en';

  document.querySelectorAll(`.pareto-pt[data-pareto-source="${sourceKey}"]`).forEach((el) => {
    el.classList.toggle('is-selected', Number(el.dataset.paretoIdx) === Number(idx));
  });

  const rd = document.getElementById(`paretoReadout_${sourceKey}`);
  const xStr = pt.xKind === 'mass' ? `${pt.x.toFixed(1)} g` : `VF=${pt.x.toFixed(3)}`;
  if (rd) {
    rd.textContent = `✓ ${pt.label} (${pt.method}) • ${xStr} • SF=${pt.y.toFixed(2)}× • Kt=${pt.kt.toFixed(2)}`;
  }

  if (pt.variant_id) {
    const cardBtn = document.querySelector(`#variantsGalleryGrid [data-var-select="${pt.variant_id}"]`);
    const card = cardBtn?.closest('.variants-card');
    if (card) {
      document.querySelectorAll('#variantsGalleryGrid .variants-card').forEach((c) => {
        c.style.outline = '';
      });
      card.style.outline = '2px solid var(--accent)';
      card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
    showAgToast(
      isEn ? `🎯 Highlighted variant: ${pt.label} (SF ${pt.y.toFixed(2)}×)` : `🎯 Wskazano wariant: ${pt.label} (SF ${pt.y.toFixed(2)}×)`
    );
    return;
  }

  const elBio = document.getElementById('bioPattern');
  const elOpt = document.getElementById('optMethod');
  let changed = false;
  if (elBio && pt.bio_pattern && Array.from(elBio.options).some((o) => o.value === pt.bio_pattern)) {
    elBio.value = pt.bio_pattern;
    changed = true;
  }
  if (elOpt && pt.optimizer_method && Array.from(elOpt.options).some((o) => o.value === pt.optimizer_method)) {
    elOpt.value = pt.optimizer_method;
    changed = true;
  }
  if (changed && typeof window.updateHomogenHint === 'function') {
    window.updateHomogenHint(elBio?.value, document.getElementById('constructionMode')?.value, elOpt?.value);
  }
  showAgToast(
    isEn
      ? `🎯 Applied Pareto point: ${pt.label} (${pt.method}, SF ${pt.y.toFixed(2)}×)`
      : `🎯 Zastosowano punkt Pareto: ${pt.label} (${pt.method}, SF ${pt.y.toFixed(2)}×)`
  );
};

function renderVariantsGallery(batch) {
  lastVariantsBatch = batch || null;
  const grid = document.getElementById('variantsGalleryGrid');
  const statusEl = document.getElementById('variantsModalStatus');
  const paretoEl = document.getElementById('variantsParetoChart');
  if (!grid) return;
  const isEn = window.currentLang === 'en';
  const items = batch?.variants || [];
  currentVariantBatchId = batch?.batch_id || null;
  grid.dataset.batchId = currentVariantBatchId || '';
  if (!items.length) {
    if (paretoEl) {
      paretoEl.style.display = 'none';
      paretoEl.innerHTML = '';
    }
    grid.innerHTML = `<div style="grid-column:1 / -1; text-align:center; padding:18px; color:var(--muted); border:1px dashed var(--border); border-radius:8px;">${
      isEn
        ? 'Click “⚡ Generate 3 Variants (Fast Draft)” to compare 3 A/B/C concepts without overwriting your current model.'
        : 'Kliknij „⚡ Generuj 3 Warianty (Szybki Draft)”, aby porównać 3 koncepcje A/B/C bez nadpisywania obecnego modelu.'
    }</div>`;
    if (typeof window.onBreedSelectionChange === 'function') window.onBreedSelectionChange();
    return;
  }
  if (paretoEl) {
    const grPf = Array.isArray(batch?.genetic_report?.pareto_front) ? batch.genetic_report.pareto_front : [];
    const targetSf = Number(currentState?.spec?.bionic?.target_safety_factor ?? document.getElementById('rngSafetyFactor')?.value ?? 2.0);
    const chartPts = grPf.length > 0
      ? grPf
      : items.map((v) => ({
          variant_id: v.id,
          label: v.label,
          optimizer_method: v.construction_mode,
          bio_pattern: v.bio_pattern,
          mass_g: v.metrics?.mass_g,
          vf_used: v.metrics?.vf_used,
          safety_factor: v.metrics?.safety_factor,
          kt_ratio: v.metrics?.kt_ratio ?? 1.3,
        }));
    renderParetoSvgChart(paretoEl, chartPts, targetSf, { mini: false, sourceKey: 'modal' });
  }
  if (statusEl && batch.elapsed_s !== undefined) {
    statusEl.style.color = 'var(--muted)';
    statusEl.innerText = isEn
      ? `Generated 3 variants in ${batch.elapsed_s} s (Batch: ${batch.batch_id}). Click “Select & run HD” to activate the best one.`
      : `Wygenerowano 3 warianty w ${batch.elapsed_s} s (Batch: ${batch.batch_id}). Kliknij „Wybierz i przelicz w HD”, aby aktywować najlepszy.`;
  }
  grid.innerHTML = items.map(v => {
    const m = v.metrics || {};
    const sfCol = (m.safety_factor || 0) >= 1.8 ? 'var(--ok-text)' : 'var(--warn-text)';
    const wtCol = m.wall_thickness_ok ? 'var(--ok-text)' : 'var(--warn-text)';
    const pUrl = safeUrl(v.preview_url);
    const flairPct = Math.round((v.bionic_flair ?? 0.55) * 100);
    return `<div class="variants-card">
      <div class="breed-card-head">
        <div style="font-weight:700; font-size:0.82rem; color:var(--text);">${escapeHtml(v.label)}</div>
        <label class="breed-check-label" title="${isEn ? 'Select 2 variants to breed' : 'Zaznacz 2 warianty do krzyżowania'}">
          <input type="checkbox" class="chk-breed-variant" value="${escapeHtml(v.id)}" data-variant-id="${escapeHtml(v.id)}" data-batch-id="${escapeHtml(currentVariantBatchId || '')}" onchange="onBreedSelectionChange()" />
          <span>${isEn ? 'Breed' : 'Krzyżuj'}</span>
        </label>
      </div>
      <div style="font-size:0.69rem; color:var(--muted);">${escapeHtml(window.nameOfChoice(v.construction_mode, 'constructionMode'))} • ${escapeHtml(window.nameOfChoice(v.bio_pattern, 'bioPattern'))} • ${isEn ? 'flair' : 'polot'} ${flairPct}%</div>
      <a href="${escapeHtml(pUrl)}" target="_blank" rel="noopener">
        <img src="${escapeHtml(pUrl)}" alt="${escapeHtml(v.label)}" style="width:100%; border-radius:6px; border:1px solid var(--border-soft); cursor:pointer;" />
      </a>
      <div class="variants-metrics">
        <span>${isEn ? 'Mass' : 'Masa'}: <strong>${escapeHtml(m.mass_g ?? '-')} g</strong> (-${escapeHtml(m.mass_reduction_pct ?? 0)}%)</span>
        <span style="color:${sfCol};">SF: <strong>${escapeHtml(m.safety_factor ?? '-')}</strong></span>
        <span>Max VM: <strong>${escapeHtml(m.max_vm_mpa ?? '-')} MPa</strong></span>
        <span>${isEn ? 'Overhang' : 'Nawisy'}: <strong>${escapeHtml(m.overhang_pct ?? '-')}%</strong></span>
        <span>${isEn ? 'Time' : 'Czas'}: <strong>${escapeHtml(m.print_time_min ?? '-')} min</strong></span>
        <span>${isEn ? 'Cost' : 'Koszt'}: <strong>${escapeHtml(m.cost_pln ?? '-')} ${isEn ? 'PLN' : 'zł'}</strong></span>
        <span style="color:${wtCol};">${isEn ? 'Thin' : 'Cienkie'}: <strong>${escapeHtml(m.thin_wall_pct ?? 0)}%</strong></span>
        <span>${isEn ? 'Parts' : 'Bryły'}: <strong>${escapeHtml(m.connected_components ?? '-')}</strong></span>
      </div>
      <div style="display:flex; gap:5px; margin-top:auto;">
        <button type="button" class="btn btn-primary btn-sm" style="flex:1; justify-content:center;" data-var-select="${escapeHtml(v.id)}" data-var-hd="1">${isEn ? '🚀 Select & run HD' : '🚀 Wybierz i przelicz w HD'}</button>
        <button type="button" class="btn btn-sm" title="${isEn ? 'Load spec without HD mesh' : 'Wczytaj bez liczenia HD'}" data-var-select="${escapeHtml(v.id)}" data-var-hd="0">📋 Spec</button>
      </div>
    </div>`;
  }).join('');
  if (!grid.dataset.boundVariantClick) {
    grid.dataset.boundVariantClick = '1';
    grid.addEventListener('click', (ev) => {
      const btn = ev.target.closest('[data-var-select]');
      if (!btn || !currentVariantBatchId) return;
      window.selectVariant(currentVariantBatchId, btn.dataset.varSelect, btn.dataset.varHd === '1');
    });
  }
  if (typeof window.onBreedSelectionChange === 'function') window.onBreedSelectionChange();
}

window.clearProjectModel = async () => {
  const isEn = window.currentLang === 'en';
  try {
    const data = await postJson('/api/project/clear', undefined, isEn ? 'Error clearing model' : 'Błąd czyszczenia modelu');
    historyMgr.clear();
    projectMgr.setActiveProject(null, null);
    if (typeof morphoLab !== 'undefined' && morphoLab) {
      morphoLab.dispose();
      syncGrowthTimelineBarUI(false);
      document.getElementById('btnToggleShowcase')?.classList.remove('btn-active');
    }
    if (typeof promptDirector !== 'undefined' && promptDirector?.clearPinnedOverrides) {
      promptDirector.clearPinnedOverrides({ preview: false });
    }
    applyStateToUI(data, false);
    renderVariantsGallery(null);
    const chk = document.getElementById('chkVariantsFromPrompt');
    const promptVal = (document.getElementById('aiPromptInput')?.value || '').trim();
    if (chk) chk.checked = Boolean(promptVal);
  } catch (err) {
    alert(`${isEn ? 'Failed to clear model' : 'Nie udało się wyczyścić modelu'}: ${err?.message || err}`);
  }
};

window.openVariantsModal = async () => {
  document.getElementById('variantsModal').style.display = 'flex';
  const hasGeom = Boolean((currentState?.spec?.zones || []).length || (currentState?.spec?.strokes || []).length);
  const promptTxt = (document.getElementById('aiPromptInput')?.value || '').trim();
  const chk = document.getElementById('chkVariantsFromPrompt');
  if (chk && !hasGeom && promptTxt) {
    chk.checked = true;
  }
  try {
    const res = await apiFetch('/api/variants/latest');
    if (res.ok) {
      const batch = await res.json();
      renderVariantsGallery(batch);
      if ((!batch.variants || batch.variants.length === 0) && (hasGeom || promptTxt)) {
        await window.generateVariantsGallery();
      }
      return;
    }
  } catch (_e) {}
  renderVariantsGallery(null);
};

window.closeVariantsModal = () => {
  document.getElementById('variantsModal').style.display = 'none';
};

window.generateVariantsGallery = async (useGenetic = false) => {
  const btn = document.getElementById('btnGenVariants');
  const btnGa = document.getElementById('btnGenGeneticVariants');
  const statusEl = document.getElementById('variantsModalStatus');
  const isEn = window.currentLang === 'en';
  const fromPrompt = Boolean(document.getElementById('chkVariantsFromPrompt')?.checked);
  const promptTxt = (document.getElementById('aiPromptInput')?.value || '').trim();
  const hasGeom = Boolean((currentState?.spec?.zones || []).length || (currentState?.spec?.strokes || []).length);

  if ((fromPrompt || !hasGeom) && !promptTxt) {
    if (statusEl) {
      statusEl.style.color = 'var(--err-text)';
      statusEl.innerText = isEn
        ? '⚠️ Model is empty — enter a new project description in the prompt first.'
        : '⚠️ Pole modelu jest puste — wpisz najpierw opis nowego projektu w polu promptu.';
    }
    return;
  }

  if (btn) btn.disabled = true;
  if (btnGa) btnGa.disabled = true;
  if (statusEl) {
    statusEl.style.color = 'var(--muted)';
    statusEl.innerText = useGenetic
      ? (isEn
        ? '🧬 Running Memetic Genetic Algorithm + SGLD and rendering Top-3 champions...'
        : '🧬 Trwa ewolucja genetyczna (GA + SGLD) i render Top-3 zwycięzców...')
      : (isEn
        ? '⏳ Generating 3 A/B/C variants (Draft + FEM + 4-view PNG)...'
        : '⏳ Generowanie 3 wariantów A/B/C (Draft + MES + 4-widokowy PNG)...');
  }
  try {
    const usePromptFresh = fromPrompt || !hasGeom;
    const spec = (!usePromptFresh && currentState?.spec) ? buildSpecFromControls(true) : undefined;
    const payload = {
      spec,
      mesh_quality: 'draft',
      resolution_preset: 'local_fast',
      use_genetic: Boolean(useGenetic),
      from_prompt: usePromptFresh,
      prompt: promptTxt || undefined,
    };
    if (usePromptFresh) {
      const prov = document.getElementById('aiProviderSelect')?.value;
      payload.provider = (prov && prov !== 'antigravity_mcp') ? prov : 'heuristic';
      payload.model_name = typeof getSelectedModelName === 'function' ? getSelectedModelName() : undefined;
      payload.effort = typeof getSelectedEffort === 'function' ? getSelectedEffort() : undefined;
      payload.reference_ids = Array.isArray(selectedRefIds) ? selectedRefIds : [];
    }
    const data = await postJson('/api/variants/generate', payload, isEn ? 'Variant generation error' : 'Błąd generacji wariantów');
    renderVariantsGallery(data);
    if (useGenetic && data.genetic_report && statusEl) {
      const gr = data.genetic_report;
      const elapsed = Number(gr.elapsed_sec ?? gr.elapsed_s ?? 0);
      const evals = gr.evaluations_count ?? gr.total_evaluations ?? 0;
      statusEl.style.color = 'var(--ok-text)';
      statusEl.innerText = isEn
        ? `🧬 Evolution finished (${evals} evals in ${elapsed.toFixed(1)}s): best fitness ${Number(gr.best_fitness).toFixed(2)} (${gr.improvement_pct >= 0 ? '+' : ''}${gr.improvement_pct}% vs baseline).`
        : `🧬 Ewolucja ukończona (${evals} ewaluacji w ${elapsed.toFixed(1)}s): najlepszy fitness ${Number(gr.best_fitness).toFixed(2)} (${gr.improvement_pct >= 0 ? '+' : ''}${gr.improvement_pct}% vs baza).`;
    }
  } catch (err) {
    if (statusEl) {
      statusEl.style.color = 'var(--err-text)';
      statusEl.innerText = `❌ ${isEn ? 'Variant generation failed' : 'Błąd generacji wariantów'}: ${err?.message || err}`;
    }
  } finally {
    if (btn) btn.disabled = false;
    if (btnGa) btnGa.disabled = false;
  }
};

window.generateGeneticVariantsGallery = () => window.generateVariantsGallery(true);

window.randomizeTopoSeed = () => {
  const newSeed = Math.floor(Math.random() * 900000) + 100;
  const el = document.getElementById('inpRandomSeed');
  if (el) el.value = newSeed;
  const chkPert = document.getElementById('rngPerturbStrength');
  if (chkPert && parseFloat(chkPert.value) <= 0.01) {
    chkPert.value = 0.15;
    const lbl = document.getElementById('valPerturbStrength');
    if (lbl) lbl.innerText = '15%';
  }
  showAgToast(`🎲 Nowe ziarno eksploracji: ${newSeed}`);
  if (typeof window.scheduleRebuild === 'function') window.scheduleRebuild();
};

window.runGeneticEvolutionNow = async () => {
  const isEn = window.currentLang === 'en';
  const hasGeom = Boolean((currentState?.spec?.zones || []).length || (currentState?.spec?.strokes || []).length);
  if (!hasGeom) {
    showAgToast(isEn ? '⚠️ Load or generate a model first.' : '⚠️ Najpierw wczytaj lub wygeneruj model.', 'warn');
    return;
  }
  const chkGa = document.getElementById('chkGeneticEnabled');
  if (chkGa) chkGa.checked = true;
  const spec = buildSpecFromControls(true);
  const pop = spec.optimizer?.ga_population_size || 6;
  const gen = spec.optimizer?.ga_generations || 3;
  const mut = spec.optimizer?.ga_mutation_rate || 0.25;
  showLoading(
    isEn ? `Running Memetic Genetic Evolution (${pop}×${gen})...` : `Trwa Ewolucja Genetyczna GA + SGLD (${pop} os. × ${gen} pok.)...`,
    isEn ? 'Crossing 3D density fields and FEM laws...' : 'Krzyżowanie pól 3D, praw MES i mutacji...'
  );
  try {
    const data = await postJson('/api/evolve', {
      spec,
      population_size: pop,
      generations: gen,
      mutation_rate: mut,
      stop_at_stage: 3,
    }, isEn ? 'Genetic evolution failed' : 'Błąd ewolucji genetycznej');
    applyStateToUI(data, false);
    const gr = data?.solver_meta?.genetic_report;
    if (gr) {
      showAgToast(`🧬 GA zakończony! Fitness ${Number(gr.best_fitness).toFixed(2)} (${gr.improvement_pct >= 0 ? '+' : ''}${gr.improvement_pct}%)`);
    }
  } catch (err) {
    alert(`${isEn ? 'Genetic evolution failed' : 'Błąd ewolucji genetycznej'}: ${err?.message || err}`);
  } finally {
    hideLoading();
  }
};

window.filterInspirationsList = (query) => {
  const wrap = document.getElementById('inspirationsListWrap');
  if (!wrap) return;
  const q = String(query || '').trim().toLowerCase();
  wrap.querySelectorAll('.inspiration-card').forEach(card => {
    const hay = `${card.dataset.inspirationSearch || ''} ${card.textContent || ''}`.toLowerCase();
    card.style.display = (!q || hay.includes(q)) ? 'flex' : 'none';
  });
};

window.applyInspirationPreset = (bioPattern, constructionMode, optMethod, label = '') => {
  const isEn = window.currentLang === 'en';
  const elBioPat = document.getElementById('bioPattern');
  const elMode = document.getElementById('constructionMode');
  const elOpt = document.getElementById('optMethod');
  if (elBioPat && bioPattern) elBioPat.value = bioPattern;
  if (elMode && constructionMode) elMode.value = constructionMode;
  if (elOpt && optMethod) elOpt.value = optMethod;
  if (typeof window.updateHomogenHint === 'function') {
    window.updateHomogenHint(bioPattern, constructionMode, optMethod);
  }
  showAgToast(
    isEn
      ? `⚡ Applied ${label || bioPattern} (${optMethod} • ${constructionMode} • ${bioPattern})`
      : `⚡ Zastosowano wzorzec: ${label || bioPattern} (${optMethod} • ${constructionMode} • ${bioPattern})`
  );
  if (typeof window.scheduleRebuild === 'function') window.scheduleRebuild();
};

window.selectVariant = async (batchId, variantId, runHd = true) => {
  const isEn = window.currentLang === 'en';
  window.closeVariantsModal();
  showLoading(runHd
    ? (isEn ? `Computing variant ${variantId} in HD (Stage 1→4)...` : `Przeliczanie wariantu ${variantId} w HD (Etap 1→4)...`)
    : (isEn ? `Loading variant ${variantId} spec...` : `Wczytywanie specyfikacji wariantu ${variantId}...`));
  try {
    const data = await postJson('/api/variants/select', {
      batch_id: batchId,
      variant_id: variantId,
      run_hd: Boolean(runHd),
      target_quality: document.getElementById('meshQuality')?.value || 'high',
    }, isEn ? 'Variant selection error' : 'Błąd wyboru wariantu');
    applyStateToUI(data, true);
  } finally {
    hideLoading();
  }
};

// =========================================================================
// HEADER DROPDOWNS, SIDEBAR/REASONING COLLAPSE & INTERACTIVE ONBOARDING
// =========================================================================
window.closeAllHeaderMenus = () => {
  document.querySelectorAll('.header-dropdown-menu.open').forEach((menu) => {
    menu.classList.remove('open');
    const trigger = menu.parentElement?.querySelector('.header-dropdown-trigger');
    if (trigger) trigger.setAttribute('aria-expanded', 'false');
  });
};

window.closeAllFloatingPopovers = () => {
  window.closeAllHeaderMenus();
  document.querySelectorAll('.bio-multiselect.open').forEach((el) => el.classList.remove('open'));
  document.querySelectorAll('.vp-popover-wrap.open').forEach((el) => {
    el.classList.remove('open');
    const trig = el.querySelector('button');
    if (trig) trig.setAttribute('aria-expanded', 'false');
  });
};

window.toggleViewportPopover = (popoverId, ev) => {
  if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
  const pop = document.getElementById(popoverId);
  const wrap = pop?.closest('.vp-popover-wrap');
  if (!wrap) return;
  const willOpen = !wrap.classList.contains('open');
  window.closeAllFloatingPopovers();
  if (willOpen) {
    wrap.classList.add('open');
    const trig = wrap.querySelector('button');
    if (trig) trig.setAttribute('aria-expanded', 'true');
  }
};

window.toggleHeaderMenu = (menuId, ev) => {
  if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
  const menu = document.getElementById(menuId);
  if (!menu) return;
  const willOpen = !menu.classList.contains('open');
  window.closeAllFloatingPopovers();
  if (willOpen) {
    menu.classList.add('open');
    const trigger = menu.parentElement?.querySelector('.header-dropdown-trigger');
    if (trigger) trigger.setAttribute('aria-expanded', 'true');
  }
};

document.addEventListener('click', (e) => {
  if (!e.target?.closest?.('.header-dropdown')) {
    window.closeAllHeaderMenus();
  }
  if (!e.target?.closest?.('.bio-multiselect')) {
    document.querySelectorAll('.bio-multiselect.open').forEach((el) => el.classList.remove('open'));
  }
  if (!e.target?.closest?.('.vp-popover-wrap')) {
    document.querySelectorAll('.vp-popover-wrap.open').forEach((el) => {
      el.classList.remove('open');
      el.querySelector('button')?.setAttribute('aria-expanded', 'false');
    });
  }
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    window.closeAllFloatingPopovers();
  }
});

window.toggleSidebarPanel = (side, forceCollapsed) => {
  const isRight = side === 'right';
  const cls = isRight ? 'right-collapsed' : 'left-collapsed';
  const nextCollapsed = typeof forceCollapsed === 'boolean'
    ? forceCollapsed
    : !document.body.classList.contains(cls);
  document.body.classList.toggle(cls, nextCollapsed);

  const btn = document.getElementById(isRight ? 'btnToggleRightSidebar' : 'btnToggleLeftSidebar');
  if (btn) {
    btn.classList.toggle('btn-active', !nextCollapsed);
    btn.setAttribute('aria-pressed', nextCollapsed ? 'false' : 'true');
  }

  onResize();
  if (typeof requestAnimationFrame === 'function') {
    requestAnimationFrame(() => onResize());
  }
  setTimeout(() => onResize(), 240);
  return nextCollapsed;
};

window.toggleReasoningBox = (forceCollapsed) => {
  const shell = document.getElementById('reasoningShell');
  const box = document.getElementById('aiReasoningBox');
  const btn = document.getElementById('btnToggleReasoning');
  if (!shell) return false;
  const nextCollapsed = typeof forceCollapsed === 'boolean'
    ? forceCollapsed
    : !shell.classList.contains('collapsed');
  shell.classList.toggle('collapsed', nextCollapsed);
  if (box) box.classList.toggle('collapsed', nextCollapsed);
  if (btn) btn.setAttribute('aria-expanded', nextCollapsed ? 'false' : 'true');
  return nextCollapsed;
};

const LEGEND_COLLAPSED_KEY = 'biotop_legend_collapsed';

window.toggleLegendBox = (forceCollapsed) => {
  const box = document.getElementById('legendBox');
  const btn = document.getElementById('btnToggleLegend');
  if (!box) return false;
  const nextCollapsed = typeof forceCollapsed === 'boolean'
    ? forceCollapsed
    : !box.classList.contains('collapsed');
  box.classList.toggle('collapsed', nextCollapsed);
  if (btn) btn.setAttribute('aria-expanded', nextCollapsed ? 'false' : 'true');
  try {
    localStorage.setItem(LEGEND_COLLAPSED_KEY, nextCollapsed ? '1' : '0');
  } catch (_e) {}
  return nextCollapsed;
};

function initLegendUI() {
  let choice = null;
  try {
    choice = localStorage.getItem(LEGEND_COLLAPSED_KEY);
  } catch (_e) {}
  if (choice === '1') window.toggleLegendBox(true);
  else if (choice === null && window.innerWidth <= 640) document.getElementById('legendBox')?.classList.add('collapsed');      // a phone has no room for it next to the body
}

const ONBOARDING_SEEN_KEY = 'biotop_onboarding_v1_seen';

// News do not cover the scene: a small mark on the Guide button says that there is something to see.
function showGuideDot(on) {
  const dot = document.getElementById('guideNewDot');
  if (dot) dot.style.display = on ? 'inline-block' : 'none';
}

function initOnboardingUI() {
  let seen = false;
  try {
    seen = localStorage.getItem(ONBOARDING_SEEN_KEY) === '1';
  } catch (_e) {}
  showGuideDot(!seen);
  const chk = document.getElementById('chkHideOnboarding');
  if (chk) chk.checked = seen;
}

window.markGuideSeen = () => {
  try { localStorage.setItem(ONBOARDING_SEEN_KEY, '1'); } catch (_e) {}
  showGuideDot(false);
  const chk = document.getElementById('chkHideOnboarding');
  if (chk) chk.checked = true;
};

window.onHideOnboardingChange = (checked) => {
  const val = Boolean(checked);
  try { localStorage.setItem(ONBOARDING_SEEN_KEY, val ? '1' : '0'); } catch (_e) {}
  if (val) showGuideDot(false);
};

window.openOnboardingTour = () => {
  window.closeAllHeaderMenus();
  const modal = document.getElementById('onboardingModal');
  if (!modal) return;
  const chk = document.getElementById('chkHideOnboarding');
  if (chk) {
    try { chk.checked = localStorage.getItem(ONBOARDING_SEEN_KEY) === '1'; } catch (_e) {}
  }
  modal.style.display = 'flex';
  try { localStorage.setItem(ONBOARDING_SEEN_KEY, '1'); } catch (_e) {}
  showGuideDot(false);
};

window.closeOnboardingTour = (markSeen = false) => {
  const modal = document.getElementById('onboardingModal');
  if (modal) modal.style.display = 'none';
  if (markSeen) {
    window.markGuideSeen();
  }
};

window.runOnboardingAction = async (step) => {
  const isEn = window.currentLang === 'en';
  window.closeOnboardingTour(false);
  const s = Number(step);
  if (s === 1) {
    window.setDesignScope?.('conceptual', true);
    const bioTabBtn = document.querySelector('.tab-btn[onclick*="tabBionic"]');
    window.switchTab?.('tabBionic', bioTabBtn);
    showAgToast(
      isEn
        ? '🌌 Conceptual Mode active — pure physics & bionic morphogenesis without bed limits.'
        : '🌌 Tryb Koncepcyjny aktywny — czysta fizyka i morfogeneza bez limitów stołu.'
    );
  } else if (s === 2) {
    await window.toggleWolffLines?.(true);
    showAgToast(
      isEn
        ? '🦴 3D Wolff stress trajectories enabled (shortcut: W).'
        : '🦴 Linie naprężeń Wolffa 3D włączone (skrót: W).'
    );
  } else if (s === 3) {
    if (typeof morphoLab !== 'undefined' && morphoLab && !morphoLab.isGrowthVisible()) {
      await window.playPauseGrowth?.();
    } else {
      await window.toggleGrowthTimeline?.(true);
    }
    showAgToast(
      isEn
        ? '🌱 Morphogenesis growth timeline 0→100% active (shortcut: T).'
        : '🌱 Oś czasu morfogenezy 0→100% aktywna (skrót: T).'
    );
  } else if (s === 4) {
    window.toggleCinemaMode?.(true);
    showAgToast(
      isEn
        ? '🎬 Cinema Mode active — press Esc or C to exit.'
        : '🎬 Tryb Kino aktywny — naciśnij Esc lub C, aby wyjść.'
    );
  }
};

let _aiIntegrationCache = null;

function refreshAiIntegrationModalFields() {
  const isEn = window.currentLang === 'en';
  const origin = window.location.origin;
  const info = _aiIntegrationCache || {
    studio_url: origin,
    llms_txt_url: `${origin}/llms.txt`,
    ai_guide_url_pl: `${origin}/help?doc=ai&lang=pl`,
    ai_guide_url_en: `${origin}/help?doc=ai&lang=en`,
    ai_guide_path_pl: 'docs/INSTRUKCJA_ASYSTENTOW_AI.md',
    ai_guide_path_en: 'docs/AI_ASSISTANTS_GUIDE_EN.md',
    mcp_config: {
      mcpServers: {
        'biotopo-studio': {
          command: 'python',
          args: ['-m', 'biotopo.mcp_server'],
          env: { BIOTOPO_STUDIO_URL: origin },
        },
      },
    },
    agent_prompt_pl: `Połącz się z lokalnym BioTop Studio (${origin}). Przeczytaj instrukcję z ${origin}/llms.txt i użyj serwera MCP 'biotopo-studio' lub /api/ai/exchange/*.`,
    agent_prompt_en: `Connect to local BioTop Studio (${origin}). Read ${origin}/llms.txt and use the 'biotopo-studio' MCP server or /api/ai/exchange/*.`,
  };
  const promptEl = document.getElementById('aiIntPromptBox');
  const pathEl = document.getElementById('aiIntGuidePathInput');
  const llmsEl = document.getElementById('aiIntLlmsUrlInput');
  const mcpEl = document.getElementById('aiIntMcpBox');
  const openLink = document.getElementById('aiIntOpenGuideLink');
  if (promptEl) promptEl.value = isEn ? info.agent_prompt_en : info.agent_prompt_pl;
  if (pathEl) pathEl.value = isEn ? info.ai_guide_path_en : info.ai_guide_path_pl;
  if (llmsEl) llmsEl.value = info.llms_txt_url || `${origin}/llms.txt`;
  if (mcpEl) mcpEl.value = JSON.stringify(info.mcp_config, null, 2);
  if (openLink) openLink.href = isEn ? (info.ai_guide_url_en || '/help?doc=ai&lang=en') : (info.ai_guide_url_pl || '/help?doc=ai&lang=pl');
}

window.openAiIntegrationModal = async () => {
  window.closeAllHeaderMenus?.();
  const modal = document.getElementById('aiIntegrationModal');
  if (!modal) return;
  refreshAiIntegrationModalFields();
  modal.style.display = 'flex';
  try {
    const resp = await apiFetch('/api/ai/integration-info');
    if (resp.ok) {
      _aiIntegrationCache = await resp.json();
      refreshAiIntegrationModalFields();
    }
  } catch (_e) {}
};

window.closeAiIntegrationModal = () => {
  const modal = document.getElementById('aiIntegrationModal');
  if (modal) modal.style.display = 'none';
};

const _AI_SETTINGS_KEY_FIELDS = [
  'XAI_API_KEY',
  'GEMINI_API_KEY',
  'ANTHROPIC_API_KEY',
  'OPENAI_API_KEY',
  'GROK_BRIDGE_DIR',
];

let _aiSettingsCache = null;

function _renderAiSettingsPayload(data) {
  if (!data) return;
  const isEn = window.currentLang === 'en';
  const subList = document.getElementById('aiSettingsSubList');
  _aiSettingsCache = data;
  if (subList) {
    subList.innerHTML = '';
    for (const eng of (data.subscription_engines || [])) {
      if (eng.optional_hidden) continue;
      const card = document.createElement('div');
      card.className = `ai-settings-sub-card${eng.available ? ' is-ready' : ''}`;
      const badgeCls = eng.available ? 'ai-settings-status-pill ok' : 'ai-settings-status-pill';
      const hint = isEn ? (eng.hint_en || eng.hint_pl || '') : (eng.hint_pl || '');
      const copyLabel = isEn ? 'Copy' : 'Kopiuj';
      card.innerHTML =
        `<div class="ai-settings-sub-top">` +
        `<span>${eng.available ? '🟢' : '⚪'} ${escapeHtml(eng.title || eng.id)}</span>` +
        `<span class="${badgeCls}">${escapeHtml((isEn ? eng.badge_en : eng.badge) || eng.badge || '')}</span>` +
        `</div>` +
        `<div class="ai-settings-sub-hint">${escapeHtml(hint)}</div>` +
        (eng.binary ? `<div class="ai-settings-sub-hint" style="font-family:monospace;">${escapeHtml(eng.binary)}</div>` : '') +
        (eng.login_cmd
          ? `<div class="ai-settings-sub-cmd"><code>${escapeHtml(eng.login_cmd)}</code>` +
            `<button type="button" class="btn btn-sm" data-copy-cmd="${escapeHtml(eng.login_cmd)}">${copyLabel}</button></div>`
          : '') +
        (eng.action === 'connect_agent'
          ? `<button type="button" class="btn btn-sm${eng.available ? '' : ' btn-primary'}" data-connect-agent>` +
            `${isEn ? '🤖 Connect Antigravity' : '🤖 Połącz Antigravity'}</button>`
          : '');
      card.querySelector('[data-connect-agent]')?.addEventListener('click', () => {
        window.closeAiSettingsModal();
        window.openAiIntegrationModal();
      });
      const copyBtn = card.querySelector('[data-copy-cmd]');
      if (copyBtn) {
        copyBtn.addEventListener('click', async () => {
          const cmdTxt = copyBtn.getAttribute('data-copy-cmd') || '';
          try {
            await navigator.clipboard.writeText(cmdTxt);
            showAgToast(isEn ? `📋 Copied: ${cmdTxt}` : `📋 Skopiowano: ${cmdTxt}`);
          } catch (_e) {}
        });
      }
      subList.appendChild(card);
    }
  }

  const bridgeRow = document.getElementById('aiSettingsBridgeRow');
  if (bridgeRow) {
    const bridge = (data.subscription_engines || []).find((e) => e.id === 'grok_bridge');
    bridgeRow.style.display = bridge ? '' : 'none';
  }

  const envEl = document.getElementById('aiSettingsEnvPath');
  if (envEl && data.env_file_path) envEl.textContent = data.env_file_path;

  const keysMap = data.api_keys || {};
  for (const keyName of _AI_SETTINGS_KEY_FIELDS) {
    const info = keysMap[keyName] || {};
    const statEl = document.getElementById(`keyStat_${keyName}`);
    const inpEl = document.getElementById(`inpKey_${keyName}`);
    if (statEl) {
      statEl.className = `ai-settings-status-pill${info.configured ? ' ok' : ''}`;
      if (info.configured) {
        statEl.textContent = info.secret
          ? `${isEn ? 'Configured' : 'Zapisany'} (${info.masked || '***'})`
          : (info.masked || (isEn ? 'Configured' : 'Ustawiony'));
      } else {
        statEl.textContent = keyName === 'GROK_BRIDGE_DIR'
          ? (isEn ? 'Default (~/bridge)' : 'Domyślny (~/bridge)')
          : (isEn ? 'Missing' : 'Brak');
      }
    }
    if (inpEl) {
      inpEl.value = (!info.secret && info.configured) ? (info.masked || '') : '';
      if (info.secret && info.configured) {
        inpEl.placeholder = `${info.masked || '••••'} (${isEn ? 'leave blank to keep' : 'zostaw puste aby zachować'})`;
      }
    }
  }
}

window.refreshAiSettingsModal = async () => {
  const isEn = window.currentLang === 'en';
  try {
    const resp = await apiFetch('/api/ai/settings');
    if (!resp.ok) throw new Error(await resp.text());
    const data = await resp.json();
    _renderAiSettingsPayload(data);
    if (data.ai_status) window.refreshAiProvidersUI?.(data.ai_status);
    if (data.assistant_providers) {
      assistProvidersData = data.assistant_providers;
      _populateCopilotProviderSelect();
    }
    return data;
  } catch (err) {
    showAgToast(`❌ ${isEn ? 'Failed to load AI settings' : 'Błąd odczytu ustawień AI'}: ${err?.message || err}`, 'err');
    return null;
  }
};

window.openAiSettingsModal = async () => {
  window.closeAllHeaderMenus?.();
  const modal = document.getElementById('aiSettingsModal');
  if (!modal) return;
  modal.style.display = 'flex';
  await window.refreshAiSettingsModal();
};

window.closeAiSettingsModal = () => {
  const modal = document.getElementById('aiSettingsModal');
  if (modal) modal.style.display = 'none';
};

window.saveAiSettingsKeys = async () => {
  const isEn = window.currentLang === 'en';
  const keys = {};
  for (const keyName of _AI_SETTINGS_KEY_FIELDS) {
    const inp = document.getElementById(`inpKey_${keyName}`);
    if (!inp) continue;
    const val = inp.value.trim();
    if (val) keys[keyName] = val;
  }
  const btn = document.getElementById('btnSaveAiSettingsKeys');
  if (btn) btn.disabled = true;
  try {
    const resp = await apiFetch('/api/ai/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ keys }),
    });
    if (!resp.ok) throw new Error(await resp.text());
    const res = await resp.json();
    _renderAiSettingsPayload(res);
    if (res.ai_status) window.refreshAiProvidersUI?.(res.ai_status);
    if (res.assistant_providers) {
      assistProvidersData = res.assistant_providers;
      _populateCopilotProviderSelect();
    }
    showAgToast(isEn ? '✅ Saved to .env and refreshed AI models!' : '✅ Zapisano w .env i odświeżono modele AI!');
  } catch (err) {
    showAgToast(`❌ ${isEn ? 'Save error' : 'Błąd zapisu'}: ${err?.message || err}`, 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
};

window.clearAiSettingsKey = async (keyName) => {
  const isEn = window.currentLang === 'en';
  try {
    const resp = await apiFetch('/api/ai/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ keys: { [keyName]: '' } }),
    });
    if (!resp.ok) throw new Error(await resp.text());
    const res = await resp.json();
    _renderAiSettingsPayload(res);
    if (res.ai_status) window.refreshAiProvidersUI?.(res.ai_status);
    if (res.assistant_providers) {
      assistProvidersData = res.assistant_providers;
      _populateCopilotProviderSelect();
    }
    showAgToast(isEn ? `🗑️ Removed ${keyName}` : `🗑️ Usunięto ${keyName} z .env`);
  } catch (err) {
    showAgToast(`❌ ${err?.message || err}`, 'err');
  }
};

window.copyAiIntegrationField = async (elId) => {
  const isEn = window.currentLang === 'en';
  const el = document.getElementById(elId);
  if (!el) return;
  const text = String(el.value || el.textContent || '');
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      el.select();
      document.execCommand('copy');
    }
    showAgToast(isEn ? '📋 Copied to clipboard!' : '📋 Skopiowano do schowka!');
  } catch (_e) {
    el.select();
    document.execCommand('copy');
    showAgToast(isEn ? '📋 Copied to clipboard!' : '📋 Skopiowano do schowka!');
  }
};

window.getCurrentStudioSpec = () => currentState?.spec || null;
window.getDesignPreferences = (refine) => getDesignPreferencesFromControls(refine);
window.getLiveStudioSpec = () => (currentState?.spec ? buildSpecFromControls() : null);
const promptDirector = createPromptDirectorController({
  apiFetch,
  applyStateToUI,
  showLoading,
  hideLoading,
  getActiveProvider: () => document.getElementById('aiProviderSelect')?.value || 'heuristic_bionic',
  getActiveModel: () => (typeof getSelectedModelName === 'function' ? getSelectedModelName() : null),
  getLang: () => window.currentLang || 'pl',
  getSelectedRefIds: () => (Array.isArray(selectedRefIds) ? selectedRefIds : []),
  getPhysicsByHand: physicsByHand,
  uploadReferenceFile,
  captureViewportPngDataUrl: () => {
    try {
      const c = document.getElementById('viewport3d');
      if (renderer && scene && camera) renderer.render(scene, camera);
      return c ? c.toDataURL('image/png') : null;
    } catch (_e) {
      return null;
    }
  },
  showToast: (msg) => {
    if (typeof showAgToast === 'function') showAgToast(msg);
  },
});
window.openChatImageModal = (mode) => promptDirector.openChatImageModal(mode);
window.closeChatImageModal = () => promptDirector.closeChatImageModal();

window.toggleTooltips = toggleTooltips;
window.applyTheme(window.currentTheme);
window.setLanguage(window.currentLang);
window.updateRebuildModeUI();
initLegendUI();
initOnboardingUI();
initTooltips();
init3D();
initAssistant();
apiFetch('/api/state').then(r => (r.ok ? r.json() : null)).then(d => { if (d) applyStateToUI(d, true); });
apiFetch('/api/health').then(r => (r.ok ? r.json() : null)).then(h => {
  const verEl = document.getElementById('appVersionBadge');
  if (verEl && h) {
    const label = h.version_info?.display || (h.version ? `v${h.version}` : '');
    if (label) verEl.textContent = label;
    if (h.version_info?.tooltip) verEl.title = h.version_info.tooltip;
  }
  if (h?.version) {
    window.BIOTOP_CURRENT_FEATURE_RELEASE = String(h.version);
    window.syncNewFeatureBadges?.(h.version);
  }
  if (h?.tools && typeof window.syncExternalCadToolsAvailability === 'function') {
    window.syncExternalCadToolsAvailability(h.tools);
  }
}).catch(() => {});
scheduleNextPoll();
if (new URLSearchParams(location.search).get('ai') === '1') window.openAiSettingsModal();      // the Atlas sends here to connect an AI

// ---- between this view and the new one: the same project, and nothing that was typed or set gets lost on the way
{
  const words = document.getElementById('aiPromptInput'), btn = document.getElementById('btnAtlas');
  try { const kept = JSON.parse(sessionStorage.getItem('biotop-words') || 'null'); if (kept && words && !words.value.trim()) words.value = kept; } catch { /* nothing was kept */ }
  btn?.addEventListener('click', (e) => {
    try { sessionStorage.setItem('biotop-words', JSON.stringify(words?.value || '')); } catch { /* the project is safe anyway */ }
    const waits = window.hasPendingParamChanges || Date.now() - (window.lastParamChange || 0) < 600;          // set, but not sent to the program yet
    if (!waits) return;
    e.preventDefault();
    const en = window.currentLang === 'en';
    if (window.hasPendingParamChanges && !confirm(en ? 'You have changes that are not built yet. OK: build them and go to the new view. Cancel: stay here.' : 'Masz zmiany, których program jeszcze nie zbudował. OK: zbuduj je i przejdź do nowego widoku. Anuluj: zostań tutaj.')) return;
    window.hasPendingParamChanges = false;
    clearTimeout(rebuildTimer);
    triggerParametricRebuild();                                       // the program finishes it by itself; the new view shows how far it is
    setTimeout(() => { location.href = btn.href; }, 500);
  });
}

/**
 * Manufacturing & Design Scope Controller:
 * - Conceptual Mode (zero manufacturing limits) vs 3D Print / Formwork Mode
 * - Universal & brand printer profiles + custom user profiles
 * - 4 structure strategies: solid_slicer, bionic_infill, hollow_shell, formwork_fill
 * - Perimeter-based wall calculator & applicator presets
 */

export const APPLICATOR_PORT_MM = {
  custom: null,
  funnel_pour: 14.0,
  pu_foam_straw: 6.5,
  pu_foam_gun: 9.0,
  glue_syringe_nozzle: 5.0,
  cartridge_cone: 8.0,
};

export function createManufacturingController({
  apiFetch,
  getCurrentState,
  scheduleRebuild,
  refreshLiveBedState,
  runStage4PrintOnly,
  setBedBoxVisible,
  logActivity,
  escapeHtml,
}) {
  let currentDesignScope = 'conceptual';
  let currentPrintMode = 'auto';
  let currentInternalCoreMode = 'auto';
  let currentWallPerimeters = null;
  let lastTransitionFromConceptual = false;

  const CORE_HINT_PL = {
    auto: 'Automatycznie dopasowuje strukturę wnętrza do wybranego wzorca bionicznego i konstrukcji.',
    trabecular_bone: 'Warstwa korowa + beleczki Wolffa ułożone wzdłuż głównych trajektorii naprężeń (jak w kości udowej).',
    tpms_minimal: 'Powierzchnie minimalne TPMS (Gyroid / Schwarz / Neovius) o zerowej krzywiźnie średniej.',
    cellular_spinodoid: 'Nieperiodyczne mikrostruktury spinodoidalne / Voronoi 3D o płynnej anizotropii.',
    avian_pneumatic: 'Cienka powłoka + poprzeczne przegrody (septa) przeciw wyboczeniu na wzór kości ptaka.',
    hollow_shell: 'Materia wyłącznie po powierzchni (jak rura / skorupa — np. technologia przyszłości: fala modelująca blachę).',
    micro_truss: 'Przestrzenne mikrokratownice Octet-Truss / Auxetic zdominowane czystym rozciąganiem.',
    fgm_field: 'Ciągły gradient funkcjonalny (FGM): grubsza kora i gęstszy rdzeń w strefach naprężeń MES.',
    fractal_vascular: 'Rdzeń beleczkowy połączony z rozgałęzionymi kanałami wewnętrznymi wg prawa Murraya.',
    structural_foam: 'Piana strukturalna lub metaliczna (PU / Alporas / CMF) o gęstości modulowanej naprężeniami.',
    fiber_reinforced_foam: 'Piana strukturalna zbrojona włóknami kierunkowymi (CF / GF / CNT) w strefach obciążeń.',
    monolithic_solid: 'Świadomy lity monolit (beton, żelbet, metal) — w trybie koncepcyjnym bez ograniczeń szalunku czy formy!',
    hybrid_mix: 'Strefowy miks zaznaczonych struktur wewnętrznych (płynne łączenie wg naprężeń MES).',
  };
  const CORE_HINT_EN = {
    auto: 'Automatically matches interior architecture to the active bionic pattern and construction mode.',
    trabecular_bone: 'Cortical shell + Wolff trabeculae aligned along principal FEM stress trajectories.',
    tpms_minimal: 'Zero-mean-curvature TPMS minimal surfaces (Gyroid / Schwarz / Neovius).',
    cellular_spinodoid: 'Non-periodic spinodoid / 3D Voronoi cellular foam with smooth anisotropy.',
    avian_pneumatic: 'Thin outer shell + angled internal anti-buckling septa inspired by bird bones.',
    hollow_shell: 'Matter solely along the surface boundary (tube/shell — e.g., future wave/field sheet forming).',
    micro_truss: 'Stretching-dominated Octet-Truss / Auxetic structural micro-lattices.',
    fgm_field: 'Continuous Functionally Graded Material (FGM): thicker cortex & denser core at FEM stress peaks.',
    fractal_vascular: 'Trabecular core integrated with Murray’s Law bifurcating internal channels.',
    structural_foam: 'Structural or metallic foam (PU / Alporas / CMF) modulated by FEM stress intensity.',
    fiber_reinforced_foam: 'Directional fiber-reinforced foam (CF / GF / CNT) aligned with primary load paths.',
    monolithic_solid: 'Deliberate solid monolith (concrete, rebar, metal) — free from formwork limits in Conceptual mode!',
    hybrid_mix: 'Spatial blend of the checked internal core architectures modulated by FEM stress.',
  };

  function updateCoreSelectUI() {
    const isEn = window.currentLang === 'en';
    const hints = isEn ? CORE_HINT_EN : CORE_HINT_PL;
    const cSel = document.getElementById('conceptualCoreSelect');
    if (cSel) cSel.value = currentInternalCoreMode;
    const cHint = document.getElementById('conceptualCoreHint');
    if (cHint) {
      let hintTxt = hints[currentInternalCoreMode] || hints.auto;
      if (currentInternalCoreMode === 'hybrid_mix') {
        const mix = window.getSelectedCoreModesMix ? window.getSelectedCoreModesMix() : [];
        if (mix.length > 0) {
          hintTxt += isEn
            ? ` Active mix: ${mix.length} structures.`
            : ` Aktywny miks: ${mix.length} struktury.`;
        }
      }
      if (currentDesignScope === 'print_3d') {
        if (currentPrintMode === 'auto' || currentPrintMode === 'solid_slicer') {
          hintTxt += isEn
            ? ' 3D Print mode: "Clean STL for Slicer" delegates infill to the slicer — choose "Bionic Infill in STL" in Manufacturing to bake this structure into the STL.'
            : ' Tryb Druku 3D: „Czysty STL pod Slicer” deleguje wypełnienie do slicera — wybierz „Bioniczny Ażur w STL” w zakładce Wytwarzanie, aby wypalić tę strukturę w STL.';
        } else if (currentPrintMode === 'bionic_infill') {
          hintTxt += isEn
            ? ' Baked into STL under nozzle-width (DfAM) rules.'
            : ' Wypalane w STL z uwzględnieniem grubości dyszy (DfAM).';
        }
      }
      cHint.textContent = hintTxt;
    }

    const pSel = document.getElementById('printInfillCoreSelect');
    if (pSel) {
      const pVal = (currentInternalCoreMode === 'hollow_shell' || currentInternalCoreMode === 'monolithic_solid')
        ? 'auto'
        : currentInternalCoreMode;
      pSel.value = pVal;
    }
    const pHint = document.getElementById('printInfillCoreHint');
    if (pHint) {
      pHint.textContent = isEn
        ? 'Bakes the chosen architecture into the STL under nozzle-width rules instead of generic slicer grid infill.'
        : 'Wypala wybraną strukturę wprost w STL pod grubość dyszy, zamiast losowej kratki ze slicera.';
    }
    if (typeof window.refreshAllMultiSelectLabels === 'function') {
      window.refreshAllMultiSelectLabels();
    }
  }

  function renderTechGapNotice(printReport, solverMeta) {
    const banner = document.getElementById('techGapBanner');
    const list = document.getElementById('techGapList');
    if (!banner || !list) return;
    if (currentDesignScope !== 'print_3d') {
      banner.style.display = 'none';
      return;
    }
    const gap = printReport?.tech_gap;
    const isEn = window.currentLang === 'en';
    if (!gap || (!gap.has_gap && !lastTransitionFromConceptual)) {
      banner.style.display = 'none';
      return;
    }
    const items = isEn ? (gap.items_en || []) : (gap.items_pl || []);
    if (!items.length) {
      banner.style.display = 'none';
      return;
    }
    list.innerHTML = items.map(txt => `<li>${escapeHtml(txt)}</li>`).join('');
    banner.style.display = 'flex';
  }

  function computeWallFromPerimeters(nozzleMm, perimeters) {
    const nz = Math.max(0.15, Math.min(2.0, parseFloat(nozzleMm) || 0.4));
    const cnt = Math.max(1, Math.min(12, parseInt(perimeters, 10) || 3));
    return Math.round(cnt * nz * 1.04 * 100) / 100;
  }

  function updateScopeVisibilityUI() {
    const isPrint = currentDesignScope === 'print_3d';

    document.querySelectorAll('.scope-opt').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.scope === currentDesignScope);
    });

    const conceptBox = document.getElementById('conceptualModeInfo');
    const conceptInfoCard = document.getElementById('conceptualModeInfoCard');
    const mfgPill = document.getElementById('mfgScopeStatusPill');
    const conceptCoreCard = document.getElementById('conceptualCoreCard');
    const printWrap = document.getElementById('print3dSettingsWrap');
    if (conceptInfoCard) conceptInfoCard.style.display = isPrint ? 'none' : 'flex';
    if (conceptBox) conceptBox.style.display = isPrint ? 'none' : 'flex';
    if (mfgPill) mfgPill.textContent = isPrint ? (window.currentLang === 'en' ? '3D Print' : 'Druk 3D') : (window.currentLang === 'en' ? 'Conceptual' : 'Koncepcyjny');
    if (conceptCoreCard) conceptCoreCard.style.display = 'flex';
    if (printWrap) printWrap.style.display = isPrint ? 'flex' : 'none';
    updateCoreSelectUI();
    if (typeof window.syncMaterialUnifiedUI === 'function') window.syncMaterialUnifiedUI();

    const step4 = document.getElementById('stepPill4');
    if (step4) {
      step4.classList.toggle('optional-conceptual', !isPrint);
    }

    const dfamCard = document.getElementById('dfamReportCard');
    const conceptReportCard = document.getElementById('conceptualReportCard');
    if (dfamCard) dfamCard.style.display = isPrint ? 'flex' : 'none';
    if (conceptReportCard) conceptReportCard.style.display = isPrint ? 'none' : 'flex';

    const bedBtn = document.getElementById('btnToggleBed');
    if (bedBtn) {
      bedBtn.style.opacity = isPrint ? '1' : '0.55';
    }
    if (!isPrint && typeof setBedBoxVisible === 'function') {
      setBedBoxVisible(false);
    }
  }

  function updateStructureModeCardsUI() {
    const effectiveMode = currentPrintMode === 'auto' ? 'solid_slicer' : currentPrintMode;
    document.querySelectorAll('.structure-card').forEach(card => {
      const m = card.dataset.structureMode;
      card.classList.toggle('active', m === currentPrintMode || (currentPrintMode === 'auto' && m === 'solid_slicer'));
    });

    const infillWrap = document.getElementById('infillOptionsWrap');
    const wallWrap = document.getElementById('wallThicknessWrap');
    const drainWrap = document.getElementById('drainHolesWrap');
    const fwBody = document.getElementById('formworkControlsBody');
    const fwWrap = document.getElementById('formworkSectionWrap');

    const showInfill = effectiveMode === 'bionic_infill';
    const showWall = effectiveMode === 'hollow_shell' || effectiveMode === 'bionic_infill';
    const showDrain = effectiveMode === 'hollow_shell' || effectiveMode === 'bionic_infill';
    const showFormwork = effectiveMode === 'formwork_fill';

    if (infillWrap) infillWrap.style.display = showInfill ? 'flex' : 'none';
    if (wallWrap) wallWrap.style.display = showWall ? 'flex' : 'none';
    if (drainWrap) drainWrap.style.display = showDrain ? 'flex' : 'none';
    if (fwWrap) fwWrap.style.display = showFormwork ? 'flex' : 'none';
    if (fwBody && showFormwork) fwBody.style.display = 'flex';
    updateCoreSelectUI();
  }

  function setDesignScope(scope, triggerRebuild = true) {
    const prevScope = currentDesignScope;
    currentDesignScope = scope === 'print_3d' ? 'print_3d' : 'conceptual';
    if (prevScope === 'conceptual' && currentDesignScope === 'print_3d') {
      lastTransitionFromConceptual = true;
    } else if (currentDesignScope === 'conceptual') {
      lastTransitionFromConceptual = false;
      const chkFw = document.getElementById('chkFormworkEnabled');
      if (chkFw && chkFw.checked) {
        chkFw.checked = false;
      }
      if (currentPrintMode === 'formwork_fill') {
        currentPrintMode = 'auto';
      }
      if (typeof window.onFormworkChanged === 'function') {
        window.onFormworkChanged(false);
      }
    }
    if (currentDesignScope === 'print_3d' && currentPrintMode === 'auto') {
      currentPrintMode = 'solid_slicer';
    }
    updateScopeVisibilityUI();
    updateStructureModeCardsUI();
    if (typeof window.syncBionicCorticalPrintNote === 'function') {
      window.syncBionicCorticalPrintNote();
    }
    const st = typeof getCurrentState === 'function' ? getCurrentState() : null;
    renderTechGapNotice(st?.print_report, st?.solver_meta);
    if (currentDesignScope === 'print_3d' && typeof setBedBoxVisible === 'function') {
      setBedBoxVisible(true);
    }
    if (typeof window.onWowDesignScopeChanged === 'function') {
      window.onWowDesignScopeChanged(currentDesignScope);
    }
    if (triggerRebuild && typeof scheduleRebuild === 'function') {
      scheduleRebuild(false);
    }
    if (typeof window.refreshConceptMorphSummary === 'function') {
      window.refreshConceptMorphSummary();
    }
  }

  function setInternalCoreMode(mode, triggerRebuild = true, preserveMixCheckboxes = false) {
    currentInternalCoreMode = mode || 'auto';
    if (!preserveMixCheckboxes && currentInternalCoreMode !== 'hybrid_mix' && currentInternalCoreMode !== 'auto') {
      if (typeof window.syncMixCheckboxesUI === 'function') {
        window.syncMixCheckboxesUI(null, null, null, []);
      }
    }
    updateCoreSelectUI();
    if (triggerRebuild && typeof scheduleRebuild === 'function') {
      scheduleRebuild(false);
    }
    if (typeof window.refreshConceptMorphSummary === 'function') {
      window.refreshConceptMorphSummary();
    }
  }

  function setPrintStructureMode(mode, triggerRebuild = true) {
    currentPrintMode = mode || 'solid_slicer';
    if (currentDesignScope !== 'print_3d') {
      currentDesignScope = 'print_3d';
      updateScopeVisibilityUI();
    }
    const chkFw = document.getElementById('chkFormworkEnabled');
    if (chkFw) {
      chkFw.checked = (currentPrintMode === 'formwork_fill');
    }
    updateStructureModeCardsUI();
    if (typeof window.onFormworkChanged === 'function') {
      window.onFormworkChanged(false);
    }
    if (triggerRebuild && typeof scheduleRebuild === 'function') {
      scheduleRebuild(false);
    }
    if (typeof window.refreshConceptMorphSummary === 'function') {
      window.refreshConceptMorphSummary();
    }
  }

  function applyPerimetersPreset(perimeters) {
    const cnt = Math.max(1, Math.min(12, parseInt(perimeters, 10) || 3));
    currentWallPerimeters = cnt;
    const nozVal = parseFloat(document.getElementById('nozzleSelect')?.value || '0.4') || 0.4;
    const wallMm = computeWallFromPerimeters(nozVal, cnt);
    const inpWall = document.getElementById('inpPrintWallMm');
    if (inpWall) inpWall.value = wallMm.toFixed(2);
    const fwWall = document.getElementById('fwWallMm');
    if (fwWall && currentPrintMode === 'formwork_fill') fwWall.value = wallMm.toFixed(2);

    document.querySelectorAll('.btn-perim').forEach(b => {
      b.classList.toggle('btn-active', parseInt(b.dataset.perim, 10) === cnt);
    });
    window.syncBionicCorticalPrintNote?.();
    if (typeof scheduleRebuild === 'function') scheduleRebuild(false);
  }

  function onPrintWallManualChange() {
    currentWallPerimeters = null;
    document.querySelectorAll('.btn-perim').forEach(b => b.classList.remove('btn-active'));
    if (typeof window.syncBionicCorticalPrintNote === 'function') {
      window.syncBionicCorticalPrintNote();
    }
    if (typeof scheduleRebuild === 'function') scheduleRebuild(false);
  }

  function onApplicatorPresetChanged() {
    const sel = document.getElementById('fwApplicatorPreset');
    const portInp = document.getElementById('fwPourPortMm');
    if (!sel || !portInp) return;
    const val = sel.value || 'custom';
    const mapped = APPLICATOR_PORT_MM[val];
    if (mapped) {
      portInp.value = mapped;
    }
    if (typeof window.onFormworkChanged === 'function') {
      window.onFormworkChanged(true);
    }
  }

  function renderPrinterSelectOptions(printerPresets, selectedId) {
    const sel = document.getElementById('bedPresetSelect');
    if (!sel || !printerPresets) return;
    const isEn = window.currentLang === 'en';
    const entries = Object.values(printerPresets);
    const sig = JSON.stringify({
      lang: isEn ? 'en' : 'pl',
      entries: entries.map(p => [p.id, p.name, p.bed_mm, p.category]),
    });
    if (sel.dataset.profSig === sig) {
      if (selectedId && Array.from(sel.options).some(o => o.value === selectedId)) {
        sel.value = selectedId;
      }
      return;
    }
    sel.dataset.profSig = sig;
    sel.innerHTML = '';

    const groups = isEn ? [
      { key: 'universal', label: '🌍 Universal (FDM / MSLA / SLS)' },
      { key: 'brand', label: '🏭 Popular Printers (Creality K1, Bambu, Prusa, Voron)' },
      { key: 'custom', label: '⭐ Custom User Profiles' },
    ] : [
      { key: 'universal', label: '🌍 Uniwersalne (FDM / MSLA / SLS)' },
      { key: 'brand', label: '🏭 Popularne Drukarki (Creality K1, Bambu, Prusa, Voron)' },
      { key: 'custom', label: '⭐ Własne Profile Użytkownika' },
    ];

    for (const grp of groups) {
      const items = entries.filter(p => (p.category || 'brand') === grp.key);
      if (items.length === 0) continue;
      const og = document.createElement('optgroup');
      og.label = grp.label;
      for (const p of items) {
        const opt = document.createElement('option');
        opt.value = p.id;
        const b = Array.isArray(p.bed_mm) ? p.bed_mm.map(v => Math.round(v)).join('×') : '';
        opt.textContent = `${p.name} (${b} mm)`;
        og.appendChild(opt);
      }
      sel.appendChild(og);
    }

    const customOpt = document.createElement('option');
    customOpt.value = 'custom';
    customOpt.textContent = isEn ? '✏️ Custom bed size (Ad-hoc)...' : '✏️ Własny rozmiar stołu (Ad-hoc)...';
    sel.appendChild(customOpt);

    if (selectedId && Array.from(sel.options).some(o => o.value === selectedId)) {
      sel.value = selectedId;
    }
    const delBtn = document.getElementById('btnDeleteCustomPrinter');
    if (delBtn) {
      const selProf = printerPresets[sel.value];
      delBtn.style.display = (selProf && selProf.category === 'custom') ? 'inline-flex' : 'none';
    }
  }

  async function saveCustomPrinterProfile() {
    const isEn = window.currentLang === 'en';
    const bx = Math.max(50, parseFloat(document.getElementById('bedX')?.value) || 220);
    const by = Math.max(50, parseFloat(document.getElementById('bedY')?.value) || 220);
    const bz = Math.max(50, parseFloat(document.getElementById('bedZ')?.value) || 250);
    const noz = parseFloat(document.getElementById('nozzleSelect')?.value || '0.4') || 0.4;
    const defaultName = isEn
      ? `My Printer ${Math.round(bx)}×${Math.round(by)}×${Math.round(bz)}`
      : `Moja Drukarka ${Math.round(bx)}×${Math.round(by)}×${Math.round(bz)}`;
    const name = window.prompt(
      isEn ? 'Enter new printer profile name:' : 'Podaj nazwę nowego profilu drukarki:',
      defaultName
    );
    if (!name || !name.trim()) return;
    try {
      const res = await apiFetch('/api/printer_profiles', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: name.trim(),
          bed_mm: [bx, by, bz],
          default_nozzle_mm: noz,
          technology: 'fdm',
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || (isEn ? 'Failed to save profile' : 'Błąd zapisu profilu'));
      const st = getCurrentState();
      if (st) st.printer_presets = data.printer_presets;
      renderPrinterSelectOptions(data.printer_presets, data.profile.id);
      if (typeof refreshLiveBedState === 'function') refreshLiveBedState(data.profile.id);
      if (typeof runStage4PrintOnly === 'function') await runStage4PrintOnly();
      logActivity(
        isEn ? `Saved printer profile: ${data.profile.name}` : `Zapisano profil drukarki: ${data.profile.name}`,
        'ready'
      );
    } catch (e) {
      alert(`${isEn ? 'Failed to save profile' : 'Nie udało się zapisać profilu'}: ${e.message || e}`);
    }
  }

  async function deleteCustomPrinterProfile() {
    const isEn = window.currentLang === 'en';
    const sel = document.getElementById('bedPresetSelect');
    const pid = sel?.value;
    if (!pid || pid === 'custom') return;
    try {
      const res = await apiFetch(`/api/printer_profiles/${encodeURIComponent(pid)}`, { method: 'DELETE' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || (isEn ? 'Failed to delete profile' : 'Błąd usuwania profilu'));
      const st = getCurrentState();
      if (st) st.printer_presets = data.printer_presets;
      renderPrinterSelectOptions(data.printer_presets, 'generic_fdm');
      if (typeof refreshLiveBedState === 'function') refreshLiveBedState('generic_fdm');
      logActivity(isEn ? 'Deleted custom printer profile' : 'Usunięto własny profil drukarki', 'ready');
    } catch (e) {
      alert(`${isEn ? 'Delete error' : 'Błąd usuwania'}: ${e.message || e}`);
    }
  }

  function syncFromSpec(spec, data) {
    const b = spec?.bionic || {};
    currentDesignScope = b.design_scope === 'print_3d' || b.formwork?.enabled ? 'print_3d' : 'conceptual';
    currentPrintMode = b.print_structure_mode || (b.formwork?.enabled ? 'formwork_fill' : 'auto');
    currentInternalCoreMode = b.internal_core_mode || 'auto';
    currentWallPerimeters = b.wall_perimeters || null;
    if (typeof window.syncMixCheckboxesUI === 'function') {
      window.syncMixCheckboxesUI(null, null, null, b.internal_core_modes_mix || []);
    }

    if (data?.printer_presets) {
      renderPrinterSelectOptions(data.printer_presets, b.printer_profile || 'creality_k1');
    }

    const inpWall = document.getElementById('inpPrintWallMm');
    if (inpWall) {
      const effWall = b.wall_perimeters
        ? computeWallFromPerimeters(b.nozzle_mm || 0.4, b.wall_perimeters)
        : (b.hollow_wall_mm > 0.05 ? b.hollow_wall_mm : (b.cortical_shell_mm || 1.6));
      inpWall.value = Number(effWall).toFixed(2);
    }

    document.querySelectorAll('.btn-perim').forEach(btn => {
      btn.classList.toggle('btn-active', Number(currentWallPerimeters) === parseInt(btn.dataset.perim, 10));
    });

    const chkEnc = document.getElementById('chkEnclosedInfill');
    if (chkEnc) chkEnc.checked = b.enclosed_infill_shell !== false;

    const chkDrain = document.getElementById('chkDrainHoles');
    if (chkDrain) chkDrain.checked = Boolean(b.drain_holes_enabled);
    const inpDrainDia = document.getElementById('inpDrainHoleDia');
    if (inpDrainDia) inpDrainDia.value = b.drain_hole_diameter_mm ?? 3.5;
    const inpDrainNum = document.getElementById('inpDrainHoleCount');
    if (inpDrainNum) inpDrainNum.value = b.num_drain_holes ?? 2;

    const appSel = document.getElementById('fwApplicatorPreset');
    if (appSel) appSel.value = b.formwork?.applicator_preset || 'custom';

    const delBtn = document.getElementById('btnDeleteCustomPrinter');
    const sel = document.getElementById('bedPresetSelect');
    if (delBtn && sel && data?.printer_presets) {
      const prof = data.printer_presets[sel.value];
      delBtn.style.display = (prof && prof.category === 'custom') ? 'inline-flex' : 'none';
    }

    updateScopeVisibilityUI();
    updateStructureModeCardsUI();
    if (typeof window.syncBionicCorticalPrintNote === 'function') {
      window.syncBionicCorticalPrintNote();
    }
    renderTechGapNotice(data?.print_report, data?.solver_meta);
  }

  function applyToSpec(spec) {
    spec.bionic = spec.bionic || {};
    spec.bionic.design_scope = currentDesignScope;
    spec.bionic.print_structure_mode = currentDesignScope === 'conceptual' ? 'auto' : currentPrintMode;
    spec.bionic.internal_core_mode = currentInternalCoreMode || 'auto';
    spec.bionic.internal_core_modes_mix = window.getSelectedCoreModesMix ? window.getSelectedCoreModesMix() : [];
    spec.bionic.wall_perimeters = currentWallPerimeters;
    spec.bionic.enclosed_infill_shell = document.getElementById('chkEnclosedInfill')?.checked !== false;
    spec.bionic.drain_holes_enabled = Boolean(document.getElementById('chkDrainHoles')?.checked);
    spec.bionic.drain_hole_diameter_mm = Math.max(1.5, parseFloat(document.getElementById('inpDrainHoleDia')?.value) || 3.5);
    spec.bionic.num_drain_holes = Math.max(1, Math.min(6, parseInt(document.getElementById('inpDrainHoleCount')?.value || '2', 10)));

    const printWallVal = parseFloat(document.getElementById('inpPrintWallMm')?.value);
    if (currentDesignScope === 'print_3d' && (currentPrintMode === 'hollow_shell' || currentPrintMode === 'bionic_infill') && Number.isFinite(printWallVal) && printWallVal >= 0.4) {
      spec.bionic.hollow_wall_mm = currentPrintMode === 'hollow_shell' ? printWallVal : 0.0;
      spec.bionic.cortical_shell_mm = Math.max(0.4, printWallVal);
    }

    if (spec.bionic.formwork) {
      spec.bionic.formwork.applicator_preset = document.getElementById('fwApplicatorPreset')?.value || 'custom';
      if (currentDesignScope === 'print_3d' && currentPrintMode === 'formwork_fill') {
        spec.bionic.formwork.enabled = true;
      }
    }
  }

  return {
    setDesignScope,
    setPrintStructureMode,
    setInternalCoreMode,
    renderTechGapNotice,
    applyPerimetersPreset,
    onPrintWallManualChange,
    onApplicatorPresetChanged,
    renderPrinterSelectOptions,
    saveCustomPrinterProfile,
    deleteCustomPrinterProfile,
    syncFromSpec,
    applyToSpec,
    getDesignScope: () => currentDesignScope,
    getPrintMode: () => currentPrintMode,
    getInternalCoreMode: () => currentInternalCoreMode,
    getWallPerimeters: () => currentWallPerimeters,
    refreshLanguage: () => {
      updateScopeVisibilityUI();
    },
  };
}

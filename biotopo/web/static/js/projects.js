/**
 * Active Project Manager: Open, Save (overwrite), Save As, Thumbnails, .biotop.zip Export.
 */

/** Text of an error from the server: plain, or in both languages. */
export function wordsOf(detail, isEn) {
  if (detail && typeof detail === 'object') return String((isEn ? detail.en : detail.pl) || detail.message || JSON.stringify(detail));
  return detail ? String(detail) : '';
}

/** A project file holds only the fingerprint of an imported body. */
export function noBodyInside(isEn) {
  return isEn
    ? 'This .biotop.json file does not contain the body from a file, only its fingerprint. To open the project on another computer, take the .biotop.zip package: the body is inside.'
    : 'Ten plik .biotop.json nie zawiera bryły z pliku, tylko jej odcisk. Żeby otworzyć projekt na innym komputerze, weź paczkę .biotop.zip: bryła jest w środku.';
}

export function createProjectManager({
  apiFetch,
  postJson,
  getCurrentState,
  buildSpecFromControls,
  applyStateToUI,
  captureThumbnail,
  logActivity,
  showLoading,
  hideLoading,
  escapeHtml,
}) {
  let activeProjectId = null;
  let activeProjectName = null;
  let isDirty = false;
  let cachedProjects = [];

  const state = () => getCurrentState();

  function updateProjectBarUI() {
    const state = getCurrentState();
    const specName = state?.spec?.project_name || 'Nowy projekt';
    const labelEl = document.getElementById('activeProjectLabel');
    const dotEl = document.getElementById('projDirtyDot');
    if (labelEl) {
      const name = activeProjectName || specName;
      labelEl.innerText = name === 'Nowy projekt' && window.currentLang === 'en' ? 'New project' : name;      // the name the program gives, not the user
      labelEl.title = activeProjectId ? `ID: ${activeProjectId}` : 'Niezapisany projekt roboczy';
    }
    if (dotEl) {
      dotEl.style.display = isDirty ? 'inline' : 'none';
    }
  }

  function syncFromState(data) {
    if (!data) return;
    if (data.active_project_id !== undefined) {
      activeProjectId = data.active_project_id || null;
    }
    if (data.active_project_name !== undefined) {
      activeProjectName = data.active_project_name || null;
    }
    if (!activeProjectName && data.spec?.project_name) {
      activeProjectName = data.spec.project_name;
    }
    isDirty = false;
    updateProjectBarUI();
  }

  function markDirty(flag = true) {
    isDirty = Boolean(flag);
    updateProjectBarUI();
  }

  function setActiveProject(id, name) {
    activeProjectId = id || null;
    activeProjectName = name || null;
    isDirty = false;
    updateProjectBarUI();
  }

  async function saveCurrentProject(asNew = false, explicitName = null) {
    const state = getCurrentState();
    const modalInp = document.getElementById('inpProjectName');
    const curSpecName = state?.spec?.project_name || 'Projekt_BIOTOP';
    let targetName = (explicitName !== null ? explicitName : (modalInp?.value || '')).trim();

    if (asNew && !explicitName) {
      const promptLbl = window.currentLang === 'en'
        ? 'Save project copy as:'
        : 'Zapisz projekt jako nową kopię (nazwa):';
      const entered = window.prompt(promptLbl, targetName || `${curSpecName}_kopia`);
      if (entered === null) return false;
      targetName = entered.trim() || curSpecName;
    } else if (!targetName) {
      targetName = activeProjectName || curSpecName;
    }

    const isEn = window.currentLang === 'en';
    logActivity(isEn ? `Saving project ${targetName}...` : `Zapisywanie projektu ${targetName}...`, 'running');
    try {
      const specPayload = state?.spec ? buildSpecFromControls(true) : undefined;
      if (specPayload) specPayload.project_name = targetName;
      const thumb = typeof captureThumbnail === 'function' ? captureThumbnail() : null;
      const res = await apiFetch('/api/projects/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          split: state?.split_settings || window.rememberedSplit?.() || undefined,
          name: targetName,
          spec: specPayload,
          project_id: asNew ? null : activeProjectId,
          overwrite: !asNew && Boolean(activeProjectId),              // without a number a saved project of the same name would be written over
          thumbnail_data_url: thumb,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Save error');
      activeProjectId = data.saved;
      activeProjectName = data.name;
      isDirty = false;
      if (state?.spec) state.spec.project_name = data.name;
      if (modalInp) modalInp.value = data.name;
      updateProjectBarUI();
      logActivity(isEn ? `Saved project: ${data.name}` : `Zapisano projekt: ${data.name}`, 'ready');
      if (document.getElementById('projectsModal')?.style.display === 'flex') {
        await refreshProjectsList();
      }
      return true;
    } catch (e) {
      logActivity(`Błąd zapisu: ${e.message || e}`, 'error');
      return false;
    }
  }

  function renderProjectsCards(items) {
    const listEl = document.getElementById('savedProjectsList');
    if (!listEl) return;
    const isEn = window.currentLang === 'en';
    const q = (document.getElementById('inpProjectSearch')?.value || '').trim().toLowerCase();
    const filtered = q
      ? items.filter(p => `${p.name} ${p.material} ${p.bio_pattern} ${p.design_scope || ''}`.toLowerCase().includes(q))
      : items;

    if (filtered.length === 0) {
      listEl.innerHTML = `<div style="font-size:0.75rem; color:var(--muted); padding:12px; border:1px dashed var(--border); border-radius:8px; text-align:center;">${
        items.length === 0
          ? (isEn ? 'No saved projects yet.' : 'Brak zapisanych projektów.')
          : (isEn ? 'No matching projects.' : 'Brak projektów pasujących do filtra.')
      }</div>`;
      return;
    }

    listEl.innerHTML = filtered.map(p => {
      const b = Array.isArray(p.bounds_mm) ? p.bounds_mm.map(v => Math.round(v)).join('×') : '-';
      const scopeTag = p.design_scope === 'print_3d' ? (isEn ? '🖨️ 3D print' : '🖨️ Druk 3D') : (isEn ? '🌌 Concept' : '🌌 Koncepcja');
      const isActive = activeProjectId && p.id === activeProjectId;
      const thumbHtml = p.thumbnail_url
        ? `<img class="project-card-thumb" src="${escapeHtml(p.thumbnail_url)}?t=${encodeURIComponent(p.saved_at || '')}" alt="${escapeHtml(p.name)}" />`
        : `<div class="project-card-thumb-empty">🧬</div>`;
      return `<div class="project-card-row" style="${isActive ? 'border-color:var(--accent);' : ''}">
        <div style="display:flex; gap:10px; align-items:center; min-width:0; flex:1;">
          ${thumbHtml}
          <div style="min-width:0;">
            <div style="font-weight:700; font-size:0.8rem; color:var(--text); overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">
              ${escapeHtml(p.name)} ${isActive ? `<span class="status-pill" style="font-size:0.62rem; margin-left:4px;">${isEn ? 'Open now' : 'Otwarty'}</span>` : ''}
            </div>
            <div style="font-size:0.68rem; color:var(--muted);">${escapeHtml(p.saved_at || '')} • ${scopeTag} • ${escapeHtml(window.nameOfChoice ? window.nameOfChoice(p.bio_pattern, 'bioPattern') : p.bio_pattern)}</div>
            <div style="font-size:0.67rem; color:var(--text-soft);">${escapeHtml(b)} mm • ${escapeHtml(state()?.materials?.[p.material]?.name || p.material)}</div>
          </div>
        </div>
        <div style="display:flex; gap:5px; flex-shrink:0;">
          <button class="btn btn-primary btn-sm" data-open-project="${escapeHtml(p.id)}">${isEn ? '📂 Open' : '📂 Otwórz'}</button>
          <button class="btn btn-sm" style="border-color:var(--red); color:var(--red);" data-delete-project="${escapeHtml(p.id)}">🗑️</button>
        </div>
      </div>`;
    }).join('');
  }

  async function refreshProjectsList() {
    const listEl = document.getElementById('savedProjectsList');
    if (!listEl) return;
    if (!listEl.dataset.boundClick) {
      listEl.dataset.boundClick = '1';
      listEl.addEventListener('click', (e) => {
        const openBtn = e.target.closest('[data-open-project]');
        if (openBtn) {
          openSavedProject(openBtn.dataset.openProject);
          return;
        }
        const delBtn = e.target.closest('[data-delete-project]');
        if (delBtn) {
          deleteSavedProject(delBtn.dataset.deleteProject);
        }
      });
    }
    const searchEl = document.getElementById('inpProjectSearch');
    if (searchEl && !searchEl.dataset.boundSearch) {
      searchEl.dataset.boundSearch = '1';
      searchEl.addEventListener('input', () => renderProjectsCards(cachedProjects));
    }

    const isEn = window.currentLang === 'en';
    listEl.innerHTML = `<div style="font-size:0.74rem; color:var(--muted);">${isEn ? 'Loading projects...' : 'Ładowanie projektów...'}</div>`;
    try {
      const res = await apiFetch('/api/projects');
      const data = await res.json();
      cachedProjects = data.projects || [];
      renderProjectsCards(cachedProjects);
    } catch (e) {
      listEl.innerHTML = `<div style="color:var(--red); font-size:0.74rem;">${escapeHtml(e.message || e)}</div>`;
    }
  }

  async function openProjectsModal() {
    const state = getCurrentState();
    const inp = document.getElementById('inpProjectName');
    if (inp) inp.value = activeProjectName || state?.spec?.project_name || 'Projekt_BIOTOP';
    const modal = document.getElementById('projectsModal');
    if (modal) modal.style.display = 'flex';
    await refreshProjectsList();
  }

  function closeProjectsModal() {
    const modal = document.getElementById('projectsModal');
    if (modal) modal.style.display = 'none';
  }

  async function openSavedProject(projectId) {
    closeProjectsModal();
    const isEn = window.currentLang === 'en';
    showLoading(isEn ? 'Opening saved project...' : 'Otwieranie zapisanego projektu...');
    try {
      const res = await apiFetch(`/api/projects/${encodeURIComponent(projectId)}/open`, { method: 'POST' });
      const data = await res.json();
      if (!res.ok) throw new Error(wordsOf(data.detail, isEn) || 'Open error');
      activeProjectId = data.active_project_id || projectId;
      activeProjectName = data.active_project_name || data.spec?.project_name || null;
      isDirty = false;
      applyStateToUI(data, true);
      window.restoreSplitSettings?.(data.split_settings);
      updateProjectBarUI();
      logActivity(isEn ? `Opened project: ${data.spec?.project_name}` : `Otwarto projekt: ${data.spec?.project_name}`, 'ready');
    } catch (e) {
      const said = `${isEn ? 'The project was not opened' : 'Nie otwarto projektu'}: ${e.message || e}`;
      logActivity(said, 'error');
      alert(said);
    } finally {
      hideLoading();
    }
  }

  async function deleteSavedProject(projectId) {
    try {
      await apiFetch(`/api/projects/${encodeURIComponent(projectId)}`, { method: 'DELETE' });
      if (activeProjectId === projectId) {
        activeProjectId = null;
        activeProjectName = null;
      }
      logActivity(window.currentLang === 'en' ? 'Deleted project' : 'Usunięto zapisany projekt', 'ready');
      await refreshProjectsList();
      updateProjectBarUI();
    } catch (_e) {}
  }

  function exportProjectJsonFile() {
    const state = getCurrentState();
    if (!state?.spec) return;
    const payload = {
      name: state.spec.project_name || 'BIOTOP_Project',
      saved_at: new Date().toISOString(),
      active_stage: state.active_stage || 4,
      spec: state.spec,
      ...((state.split_settings || window.rememberedSplit?.()) ? { split: state.split_settings || window.rememberedSplit() } : {}),
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${payload.name}.biotop.json`;
    a.click();
    URL.revokeObjectURL(a.href);
    const isEn = window.currentLang === 'en';
    logActivity(isEn ? `Exported ${a.download}` : `Wyeksportowano ${a.download}`, 'ready');
    if (state.spec.external_body) alert(noBodyInside(isEn));
  }

  function exportBundleZip() {
    window.location.href = '/api/project/export_bundle';
    logActivity(window.currentLang === 'en' ? 'Downloading .biotop.zip bundle...' : 'Pobieranie paczki .biotop.zip...', 'ready');
  }

  async function importProjectBundle(file) {
    const isEn = window.currentLang === 'en';
    closeProjectsModal();
    showLoading(isEn ? 'Opening the package...' : 'Otwieranie paczki...');
    try {
      const form = new FormData();
      form.append('file', file);
      const res = await apiFetch('/api/project/import_bundle', { method: 'POST', body: form });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(wordsOf(data.detail, isEn) || `HTTP ${res.status}`);
      activeProjectId = null;
      activeProjectName = data.spec?.project_name || null;
      isDirty = false;
      applyStateToUI(data, true);
      updateProjectBarUI();
    } catch (e) {
      alert(e.message || String(e));
    } finally {
      hideLoading();
    }
  }

  async function importProjectJsonFile(input) {
    const file = input?.files?.[0];
    if (!file) return;
    if (/\.zip$/i.test(file.name)) { await importProjectBundle(file); input.value = ''; return; }
    try {
      const txt = await file.text();
      const parsed = (() => { try { return JSON.parse(txt); } catch (_e) { return null; } })();
      if (!parsed || typeof parsed !== 'object' || !(parsed.spec || parsed.zones || parsed.strokes || parsed.bounding_box_mm)) {
        const isBody = /\.(stl|obj|glb|3mf)$/i.test(file.name);
        throw new Error(window.currentLang === 'en'
          ? `“${file.name}” is not a BioTop project. A project is a .biotop.json or .biotop.zip file.${isBody ? ' A body from another program is opened with “Import a body”.' : ''}`
          : `„${file.name}” to nie jest projekt BioTopu. Projekt to plik .biotop.json albo .biotop.zip.${isBody ? ' Bryłę z innego programu otwiera przycisk „Wczytaj bryłę”.' : ''}`);
      }
      const specObj = parsed.spec ? parsed.spec : parsed;
      closeProjectsModal();
      showLoading(window.currentLang === 'en' ? 'Importing project...' : 'Importowanie projektu z pliku...');
      const data = await postJson('/api/import_subscription_json', {
        json_text: JSON.stringify(specObj),
        stop_at_stage: parsed.active_stage || 4,
        provider_label: `Plik: ${file.name}`,
        from_file: true,
      }, 'Błąd importu pliku projektu');
      activeProjectId = null;
      activeProjectName = data.spec?.project_name || null;
      isDirty = false;
      applyStateToUI(data, true);
      window.restoreSplitSettings?.(parsed.spec ? parsed.split : null);
      updateProjectBarUI();
    } catch (e) {
      alert(e.message || String(e));
    } finally {
      hideLoading();
      input.value = '';
    }
  }

  function bindHotkeys() {
    if (window.__biotopProjectHotkeysBound) return;
    window.__biotopProjectHotkeysBound = true;
    document.addEventListener('keydown', (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && (ev.key || '').toLowerCase() === 's') {
        ev.preventDefault();
        saveCurrentProject(ev.shiftKey);
      }
    });
  }

  bindHotkeys();

  return {
    syncFromState,
    markDirty,
    setActiveProject,
    updateProjectBarUI,
    saveCurrentProject,
    openProjectsModal,
    closeProjectsModal,
    refreshProjectsList,
    openSavedProject,
    deleteSavedProject,
    exportProjectJsonFile,
    exportBundleZip,
    importProjectJsonFile,
    getActiveProjectId: () => activeProjectId,
  };
}

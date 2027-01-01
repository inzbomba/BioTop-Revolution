/**
 * A body that was not grown here: import from a file, supports and loads by hand, the check, and the view an agent asks for.
 *
 * Places are in program coordinates: millimetres, Z up, the same numbers that "Klik 3D" gives.
 */

import { plainCases, verdictTone } from './status_texts.js';

const T = {
  title: ['Bryła z pliku', 'Body from a file'],
  importTitle: ['Wczytaj bryłę zbudowaną poza programem', 'Import a body built outside the program'],
  file: ['Plik (STL, OBJ, GLB, 3MF)', 'File (STL, OBJ, GLB, 3MF)'],
  parts: ['Osobne elementy do rozstrzelenia (opcjonalnie)', 'Separate elements for the exploded view (optional)'],
  units: ['Jednostki w pliku', 'Units in the file'],
  pick: ['wybierz', 'choose'],
  scale: ['Skala (rzeczywiste ÷ w pliku)', 'Scale (real ÷ file)'],
  up: ['Oś do góry', 'Up axis'],
  material: ['Materiał', 'Material'],
  author: ['Autor bryły', 'Made by'],
  repairs: ['Dozwolone naprawy (każda będzie opisana)', 'Allowed repairs (each one is reported)'],
  union: ['połącz zachodzące części', 'join overlapping parts'],
  fill_holes: ['zaklej małe dziury', 'close small holes'],
  fix_normals: ['odwróć źle zwrócone trójkąty', 'turn wrong triangles'],
  load: ['Wczytaj', 'Import'],
  loading: ['Wczytuję i sprawdzam bryłę…', 'Reading and examining the body…'],
  checking: ['Liczę bryłę…', 'Checking the body…'],
  badScale: ['Skala ma być liczbą większą od zera, np. 50 dla modelu 1:50.', 'The scale must be a number greater than zero, e.g. 50 for a 1:50 model.'],
  badNumber: ['Popraw liczby: każde pole ma zawierać jedną liczbę.', 'Correct the numbers: every field must hold one number.'],
  badBox: ['Zakres ma być [od, do] i mieć co najmniej 0,5 mm:', 'A range must be [from, to] and at least 0.5 mm long:'],
  noFix: ['Podpora nic nie trzyma. Zaznacz co najmniej jedną oś albo usuń ją:', 'The support holds nothing. Tick at least one axis or remove it:'],
  halfRange: ['Podaj obie granice zakresu albo zostaw oba pola puste:', 'Give both limits of the range or leave both fields empty:'],
  shaped: ['Kształt tej strefy podał autor bryły (nie jest prostopadłościanem). Aby ją zmienić, usuń ją i dodaj nową.', 'The author of the body gave this zone its shape (not a box). To change it, remove it and add a new one.'],
  endsHow: ['Dwa pasy po 2% długości: A trzyma X, Y, Z, a B trzyma Y, Z. Szeroki pas hamuje też obrót końca.', 'Two strips of 2% of the length: A holds X, Y, Z and B holds Y, Z. A wide strip also restrains the rotation of the end.'],
  oldVerdict: ['Wynik dotyczy zapisanych wcześniej podpór i obciążeń.', 'This result is for the supports and loads saved before.'],
  notComputed: ['nie policzono', 'not computed'],
  needUnits: ['Wybierz plik i jednostki. Program ich nie zgaduje.', 'Choose a file and its units. The program does not guess them.'],
  size: ['Wymiary', 'Size'],
  volume: ['Objętość i masa', 'Volume and mass'],
  pieces: ['Kawałki', 'Pieces'],
  tight: ['Szczelna', 'Closed'],
  yes: ['tak', 'yes'],
  no: ['nie', 'no'],
  changes: ['Co program zrobił z plikiem', 'What the program did with the file'],
  supports: ['Podpory', 'Supports'],
  forces: ['Siły', 'Forces'],
  areas: ['Obciążenie wierzchu', 'Loads on the top'],
  add: ['Dodaj', 'Add'],
  bothEnds: ['Pod oboma końcami (oś X)', 'Under both ends (X axis)'],
  bottom: ['Cały spód', 'Whole underside'],
  remove: ['Usuń', 'Remove'],
  holds: ['trzyma w osiach', 'holds along'],
  permanent: ['stałe (nawierzchnia, wyposażenie)', 'permanent (paving, equipment)'],
  apply: ['Zapisz podpory i obciążenia', 'Save supports and loads'],
  check: ['Sprawdź bryłę', 'Check the body'],
  unsaved: ['Są niezapisane zmiany. Zapisz je przed kontrolą.', 'There are unsaved changes. Save them before the check.'],
  nothing: ['Dodaj co najmniej jedną podporę i jedno obciążenie.', 'Add at least one support and one load.'],
  hint: ['Zakresy [od, do] w mm, oś Z do góry. Puste pole przy wierzchu znaczy: cała bryła.', 'Ranges [from, to] in mm, Z up. An empty field on the top means the whole body.'],
  stressEst: ['szacunek z optymalizacji', 'optimiser estimate'],
  stressNone: ['brak: najpierw sprawdź bryłę', 'none yet: check the body first'],
  story: ['Skąd ta forma', 'Where this form comes from'],
  principle: ['Zasada z natury', 'Principle from nature'],
  load_path: ['Droga sił', 'Load path'],
  strategy: ['Strategia', 'Strategy'],
  storyBy: ['opis autora bryły', 'described by the author of the body'],
  cardLink: ['Karta koncepcji', 'Concept card'],
  another: ['Wczytaj inną', 'Import another'],
};

// tool key from the server -> controls that would otherwise show nothing or somebody else's result
const TOOL_CONTROLS = {
  stress: ['btnModeStress', 'btnToggleCompareCurtain', 'btnWowPresetCompare'],
  wolff: ['btnToggleWolff', 'btnWowPresetBioXray'],
  explode: ['btnExplodeSplit', 'wowAssemblySlider'],
  growth: ['btnToggleGrowthTimeline', 'btnWowMorphoPlay'],
  generator: ['btnGenVariants', 'btnGenGeneticVariants', 'btnRunGenetic', 'inpDimX', 'inpDimY', 'inpDimZ', 'btnRunCoatingFem'],
};

export function createExternalBodyController({ apiFetch, getState, applyStateToUI, escapeHtml, showLoading, hideLoading, toast, view }) {
  const tr = (k) => (T[k] ? T[k][window.currentLang === 'en' ? 1 : 0] : k);
  const say = (o) => (o ? ((window.currentLang === 'en' ? o.en : o.pl) || o.pl || o.en || '') : '');
  const byId = (id) => document.getElementById(id);
  let draft = null;                 // {key, supports, forces, areas, dirty}
  let doneView = null;

  // the whole field must be a number: "1:10" or "2e" is not silently read as 1 or 2; spaces between thousands are fine
  const num = (v) => { const t = String(v ?? '').trim().replace(/(\d)[ \u00a0\u202f](?=\d{3}(\D|$))/g, '$1').replace(',', '.'); return /^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(t) ? Number(t) : NaN; };
  const loc = (v, digits) => Number(v).toLocaleString(window.currentLang === 'en' ? 'en-GB' : 'pl-PL', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const r1 = (v) => Math.round(v * 10) / 10;

  async function errorText(res) {
    let d = null;
    try { d = (await res.json()).detail; } catch (_e) { /* not JSON */ }
    if (Array.isArray(d)) return d.map((e) => `${e.field || (e.loc || []).join('.')}: ${e.problem || e.msg}`).join('; ');
    if (d && typeof d === 'object') return say(d) || JSON.stringify(d);
    return d || `HTTP ${res.status}`;
  }

  // ------------------------------------------------------------------ import dialog
  function openDialog() {
    window.closeProjectsModal?.();
    const st = getState() || {};
    const mats = Object.entries(st.materials || {});
    const cur = st.spec?.material;
    byId('externalBodyDialog').innerHTML = `
      <div class="card-title"><span>📥 ${tr('importTitle')}</span><button type="button" class="btn btn-sm" data-act="close">✕</button></div>
      <label class="eb-field"><span>${tr('file')}</span><input type="file" id="ebFile" accept=".stl,.obj,.glb,.3mf" /></label>
      <label class="eb-field"><span>${tr('parts')}</span><input type="file" id="ebParts" accept=".stl,.obj,.glb,.3mf" /></label>
      <div class="eb-grid">
        <label class="eb-field"><span>${tr('units')}</span><select id="ebUnits"><option value="">${tr('pick')}</option>${['mm', 'cm', 'm', 'in'].map((u) => `<option>${u}</option>`).join('')}</select></label>
        <label class="eb-field"><span>${tr('scale')}</span><input type="text" inputmode="decimal" id="ebScale" value="1" /></label>
        <label class="eb-field"><span>${tr('up')}</span><select id="ebUp"><option value="z">Z</option><option value="y">Y</option></select></label>
      </div>
      <div class="eb-grid">
        <label class="eb-field"><span>${tr('material')}</span><select id="ebMaterial">${mats.map(([k, m]) => `<option value="${escapeHtml(k)}"${k === cur ? ' selected' : ''}>${escapeHtml(m.name)}</option>`).join('')}</select></label>
        <label class="eb-field"><span>${tr('author')}</span><input type="text" id="ebAuthor" maxlength="80" /></label>
      </div>
      <details class="eb-field"><summary>${tr('repairs')}</summary>${['union', 'fill_holes', 'fix_normals'].map((r) => `<label class="chk-inline"><input type="checkbox" data-repair="${r}" /> <span>${tr(r)}</span></label>`).join('')}</details>
      <div id="ebError" class="fc-result fc-warn" style="display:none;"></div>
      <button type="button" class="btn btn-primary" data-act="import">${tr('load')}</button>`;
    byId('externalBodyModal').style.display = 'flex';
  }

  function closeDialog() { byId('externalBodyModal').style.display = 'none'; }

  async function importFile() {
    const box = byId('ebError');
    box.style.display = 'none';
    const fail = (msg) => { box.style.display = 'block'; box.textContent = `⚠️ ${msg}`; };
    const file = byId('ebFile').files[0];
    const units = byId('ebUnits').value;
    if (!file || !units) { fail(tr('needUnits')); return; }
    if (!(num(byId('ebScale').value) > 0)) { fail(tr('badScale')); return; }
    const request = {
      units, scale: num(byId('ebScale').value), up_axis: byId('ebUp').value, origin: 'person', material: byId('ebMaterial').value, made_by: byId('ebAuthor').value.trim(),
      name: file.name.replace(/\.[^.]+$/, '').slice(0, 80) || 'Bryla', repair: [...document.querySelectorAll('#externalBodyDialog [data-repair]:checked')].map((c) => c.dataset.repair),
    };
    const form = new FormData();
    form.append('request', JSON.stringify(request));
    form.append('check', 'off');
    form.append('file', file);
    if (byId('ebParts').files[0]) form.append('parts', byId('ebParts').files[0]);
    showLoading(tr('loading'));
    try {
      const res = await apiFetch('/api/body/import', { method: 'POST', body: form });
      if (!res.ok) { fail(await errorText(res)); return; }
      const data = await res.json();
      draft = null;
      closeDialog();
      applyStateToUI(data.state, true);
    } catch (err) {
      fail(err?.message || String(err));
    } finally {
      hideLoading();
    }
  }

  // ------------------------------------------------------------------ supports and loads of the shown body
  function zoneBox(z) {
    const c = z.center || [0, 0, 0];
    const half = z.shape === 'box' ? [z.radius, z.hole_radius > 0.2 ? z.hole_radius : z.radius, z.height / 2]
      : z.shape === 'sphere' ? [z.radius, z.radius, z.radius]
        : ['x', 'y', 'z'].map((a) => (a === (z.axis || 'z') ? z.height / 2 : z.radius));
    return c.map((v, i) => [r1(v - half[i]), r1(v + half[i])]);
  }

  function readDraft(spec) {
    const body = spec.external_body.body_id;
    const key = `${body}|${JSON.stringify([spec.zones, spec.loads?.surface_loads])}`;
    if (draft && draft.body === body && (draft.key === key || draft.dirty)) return draft;      // edits never move to another body
    const zones = spec.zones || [];
    draft = {
      key, body, dirty: false,
      supports: zones.filter((z) => ['anchor', 'ground_contact'].includes(z.role)).map((z) => ({ name: z.name, box: zoneBox(z), fix: z.fixed_dofs || 'xyz', src: z, was: JSON.stringify(zoneBox(z)) })),
      forces: zones.filter((z) => z.role === 'load').map((z) => ({ name: z.name, box: zoneBox(z), force: [...(z.force_vector || [0, 0, 0])], src: z, was: JSON.stringify(zoneBox(z)) })),
      areas: (spec.loads?.surface_loads || []).map((a) => structuredClone(a)),
    };
    return draft;
  }

  const inp = (path, val, title = '', locked = false) => `<input type="text" inputmode="decimal" data-path="${path}" value="${val === null || val === undefined || Number.isNaN(val) ? '' : escapeHtml(String(val))}" title="${escapeHtml(locked ? tr('shaped') : title)}" aria-label="${escapeHtml(title || path)}"${locked ? ' disabled' : ''} />`;
  const boxRow = (path, row) => ['X', 'Y', 'Z'].map((ax, i) => { const q = Boolean(row.src && row.src.shape !== 'box'); return `<span class="eb-ax">${ax}</span>${inp(`${path}.${i}.0`, row.box?.[i]?.[0], `${ax} min [mm]`, q)}${inp(`${path}.${i}.1`, row.box?.[i]?.[1], `${ax} max [mm]`, q)}`; }).join('');
  const rowHead = (kind, i, name) => `<div class="zone-row-head"><span>${escapeHtml(name)}</span><button type="button" class="btn btn-sm" data-act="del" data-kind="${kind}" data-i="${i}" title="${tr('remove')}" aria-label="${tr('remove')}">🗑️</button></div>`;

  function render() {
    const st = getState();
    const card = byId('externalBodyCard');
    if (!card) return;
    const ext = st?.spec?.external_body;
    applyAvailability(st);
    renderLegend(st);
    renderCardLink(st);
    if (!ext) { card.style.display = 'none'; card.innerHTML = ''; draft = null; return; }
    const d = readDraft(st.spec);
    const sm = st.solver_meta || {};
    const bb = st.spec.bounding_box_mm;
    const big = Math.max(...bb) >= 2000;
    const size = bb.map((v) => (big ? loc(v / 1000, 2) : loc(v, 1))).join(' × ') + (big ? ' m' : ' mm');
    const vol = ext.volume_mm3 >= 1e8 ? `${loc(ext.volume_mm3 / 1e9, 2)} m³` : `${loc(ext.volume_mm3 / 1000, 1)} cm³`;
    const mass = !Number.isFinite(sm.mass_kg) ? tr('notComputed') : sm.mass_kg >= 1000 ? `${loc(sm.mass_kg / 1000, 1)} t` : `${loc(sm.mass_kg, 2)} kg`;
    const src = st.body_source || {};
    card.style.display = 'flex';
    card.innerHTML = `
      <div class="card-title"><span>📥 ${tr('title')}</span><span class="status-pill">${escapeHtml(src.made_by || ext.file_name)}</span></div>
      <div class="eb-label">${escapeHtml(say(src))}</div>
      ${storyHtml(ext.story)}
      <div class="eb-facts">
        <div>${tr('size')}: <strong>${escapeHtml(size)}</strong></div><div>${tr('volume')}: <strong>${escapeHtml(vol)}, ${escapeHtml(mass)}</strong></div>
        <div>${tr('pieces')}: <strong>${escapeHtml(ext.pieces)}</strong> • ${tr('tight')}: <strong>${sm.is_watertight === undefined ? '-' : tr(sm.is_watertight ? 'yes' : 'no')}</strong></div>
      </div>
      ${(ext.problems || []).map((p) => `<div class="fc-result fc-warn">⚠️ ${escapeHtml(plainCases(say(p)))}</div>`).join('')}
      ${(ext.operations || []).length ? `<details><summary>${tr('changes')} (${ext.operations.length})</summary><ul class="eb-list">${ext.operations.map((o) => `<li>${escapeHtml(say(o))}</li>`).join('')}</ul></details>` : ''}
      <details open><summary>${tr('supports')} (${d.supports.length})</summary>
        ${d.supports.map((s, i) => `<div class="zone-row" style="border-left:3px solid #10b981;">${rowHead('supports', i, s.name)}<div class="eb-box">${boxRow(`supports.${i}.box`, s)}</div>
          <div>${tr('holds')}: ${['x', 'y', 'z'].map((a) => `<label class="chk-inline"><input type="checkbox" data-fix="${i}" value="${a}"${s.fix.includes(a) ? ' checked' : ''} /> <span>${a.toUpperCase()}</span></label>`).join(' ')}</div></div>`).join('')}
        <div class="eb-actions"><button type="button" class="btn btn-sm" data-act="ends" title="${tr('endsHow')}">${tr('bothEnds')}</button><button type="button" class="btn btn-sm" data-act="bottom">${tr('bottom')}</button><button type="button" class="btn btn-sm" data-act="add" data-kind="supports">➕ ${tr('add')}</button></div>
      </details>
      <details open><summary>${tr('areas')} (${d.areas.length})</summary>
        ${d.areas.map((a, i) => `<div class="zone-row" style="border-left:3px solid #f59e0b;">${rowHead('areas', i, a.name)}
          <div class="eb-box"><span class="eb-ax">${a.total_n != null ? 'N' : 'kPa'}</span>${inp(`areas.${i}.${a.total_n != null ? 'total_n' : 'kpa'}`, a.total_n != null ? a.total_n : a.kpa, a.total_n != null ? 'N' : 'kPa')}<span></span>${['X', 'Y'].map((ax) => `<span class="eb-ax">${ax}</span>${inp(`areas.${i}.${ax.toLowerCase()}_mm.0`, a[`${ax.toLowerCase()}_mm`]?.[0], `${ax} min [mm]`)}${inp(`areas.${i}.${ax.toLowerCase()}_mm.1`, a[`${ax.toLowerCase()}_mm`]?.[1], `${ax} max [mm]`)}`).join('')}</div>
          <label class="chk-inline"><input type="checkbox" data-perm="${i}"${a.permanent ? ' checked' : ''} /> <span>${tr('permanent')}</span></label></div>`).join('')}
        <div class="eb-actions"><button type="button" class="btn btn-sm" data-act="add" data-kind="areas">➕ ${tr('add')}</button></div>
      </details>
      <details${d.forces.length ? ' open' : ''}><summary>${tr('forces')} (${d.forces.length})</summary>
        ${d.forces.map((s, i) => `<div class="zone-row" style="border-left:3px solid #f59e0b;">${rowHead('forces', i, s.name)}<div class="eb-box">${boxRow(`forces.${i}.box`, s)}</div>
          <div class="eb-box">${['Fx', 'Fy', 'Fz'].map((f, k) => `<span class="eb-ax">${f}</span>${inp(`forces.${i}.force.${k}`, s.force[k], `${f} [N]`)}`).join('')}</div></div>`).join('')}
        <div class="eb-actions"><button type="button" class="btn btn-sm" data-act="add" data-kind="forces">➕ ${tr('add')}</button></div>
      </details>
      <div class="fc-muted">${tr('hint')}</div>
      <div id="ebCardMsg" class="fc-result fc-warn" style="display:none;"></div>
      <div class="eb-actions"><button type="button" class="btn btn-sm" data-act="save" id="ebSave"${d.dirty ? '' : ' disabled'}>💾 ${tr('apply')}</button>
        <button type="button" class="btn btn-primary btn-sm" data-act="check" id="ebCheck">🧪 ${tr('check')}</button>
        <button type="button" class="btn btn-sm" data-act="open">📥 ${tr('another')}</button></div>
      <div id="ebVerdict"></div>`;
    const v = sm.final_check?.verdict;
    if (v) byId('ebVerdict').innerHTML = `<div class="fc-result fc-${verdictTone(v)}">${escapeHtml(v.icon)} <strong>${escapeHtml(plainCases(say(v), window.currentLang === 'en'))}</strong></div>`;
    markOldVerdict();
  }

  // edited but not saved yet: the verdict on the card belongs to the earlier supports and loads
  function markOldVerdict() {
    const box = byId('ebVerdict');
    if (!box?.firstElementChild || !draft?.dirty || box.querySelector('.eb-old')) return;
    box.firstElementChild.className = 'fc-result';
    box.insertAdjacentHTML('afterbegin', `<div class="fc-muted eb-old">${tr('oldVerdict')}</div>`);
  }

  function storyHtml(story) {
    const text = (v) => (v && typeof v === 'object' ? (say(v) || v.pl || v.en || '') : (v || ''));
    const rows = story ? ['principle', 'load_path', 'strategy'].filter((k) => text(story[k])).map((k) => `<div><strong>${tr(k)}:</strong> ${escapeHtml(text(story[k]))}</div>`) : [];
    return rows.length ? `<details open class="eb-story"><summary>${tr('story')} <span class="fc-muted">(${tr('storyBy')})</span></summary>${rows.join('')}</details>` : '';
  }

  function message(text) {
    const box = byId('ebCardMsg');
    if (!box) return;
    box.style.display = text ? 'block' : 'none';
    box.textContent = text ? `⚠️ ${text}` : '';
  }

  function change(fn, redraw = true) {
    if (!draft) return;
    fn(draft);
    draft.dirty = true;
    if (redraw) render();
    else { const b = byId('ebSave'); if (b) b.disabled = false; markOldVerdict(); }
  }

  function bounds() {
    const s = getState().spec;
    const c = s.bounding_box_center_mm || [0, 0, 0];
    return s.bounding_box_mm.map((v, i) => [c[i] - v / 2, c[i] + v / 2]);
  }

  const freeName = (base) => { const used = new Set([...draft.supports, ...draft.forces, ...draft.areas].map((q) => q.name)); let i = 1; while (used.has(`${base} ${i}`)) i += 1; return `${base} ${i}`; };

  function addRow(kind) {
    const b = bounds();
    const mid = b.map(([lo, hi]) => (lo + hi) / 2);
    const small = Math.max(...b.map(([lo, hi]) => hi - lo)) * 0.03;
    const around = (p) => p.map((v) => [r1(v - small), r1(v + small)]);
    change((d) => {
      if (kind === 'supports') d.supports.push({ name: freeName(tr('supports')), box: around([mid[0], mid[1], b[2][0]]), fix: 'xyz' });
      if (kind === 'forces') d.forces.push({ name: freeName(tr('forces')), box: around([mid[0], mid[1], b[2][1]]), force: [0, 0, -100] });
      if (kind === 'areas') d.areas.push({ name: freeName(tr('areas')), kpa: 1, total_n: null, x_mm: null, y_mm: null, z_mm: null, permanent: false });
    });
  }

  function quickSupports(kind) {
    const [x, y, z] = bounds();
    const w = Math.max((x[1] - x[0]) * 0.02, 0.6);
    const h = Math.max((z[1] - z[0]) * 0.01, 0.6);                        // a strip thinner than 0.5 mm would be refused at saving
    // the underside at an end may lie much higher than the lowest point of the body (a deep middle, an arch)
    const under = (x0, x1) => { const low = view.lowestPoint(x0, x1); const zz = low === null ? z[0] : low; return [r1(zz), r1(zz + h)]; };
    const full = (r) => [r1(r[0]), r1(r[1])];
    change((d) => {
      d.supports = kind === 'bottom' ? [{ name: tr('bottom'), box: [full(x), full(y), [r1(z[0]), r1(z[0] + h)]], fix: 'xyz' }] : [
        { name: 'A', box: [[r1(x[0]), r1(x[0] + w)], full(y), under(x[0], x[0] + w)], fix: 'xyz' },
        { name: 'B', box: [[r1(x[1] - w), r1(x[1])], full(y), under(x[1] - w, x[1])], fix: 'yz' }];
    });
  }

  function toZone(row, role) {
    // a zone the agent gave (e.g. a cylinder) stays as it was unless its place was edited here
    const src = row.src && row.was === JSON.stringify(row.box) ? row.src : null;
    const half = row.box.map(([a, b]) => (b - a) / 2);                  // save() has checked that from < to
    return {
      ...(src || { name: row.name, shape: 'box', center: row.box.map(([a, b]) => (a + b) / 2), radius: half[0], hole_radius: half[1], height: 2 * half[2], axis: 'z', add_solid_boss: false }),
      role: row.src?.role || role,
      ...(role === 'load' ? { force_vector: row.force } : { fixed_dofs: row.fix, force_vector: [0, 0, 0] }),
    };
  }

  async function save() {
    const d = draft;
    const empty = (v) => v === null || v === undefined;
    const stop = (key, name = '') => { message(name ? `${tr(key)} ${name}` : tr(key)); return false; };
    const boxes = [...d.supports, ...d.forces];
    const ranges = d.areas.flatMap((a) => [a.x_mm, a.y_mm].filter(Boolean).map((r) => ({ r, name: a.name })));
    if (boxes.some((s) => s.box.some((r) => r.some((v) => !Number.isFinite(v)))) || d.forces.some((f) => f.force.some((v) => !Number.isFinite(v)))
      || d.areas.some((a) => !Number.isFinite(a.total_n ?? a.kpa)) || ranges.some(({ r }) => r.some((v) => Number.isNaN(v)))) return stop('badNumber');
    const thin = boxes.find((s) => !(s.src && s.was === JSON.stringify(s.box)) && s.box.some(([a, b]) => !(b - a >= 0.5)));
    if (thin) return stop('badBox', thin.name);
    const loose = d.supports.find((s) => !s.fix);
    if (loose) return stop('noFix', loose.name);
    const half = ranges.find(({ r }) => empty(r[0]) !== empty(r[1]));
    if (half) return stop('halfRange', half.name);
    const turned = ranges.find(({ r }) => !empty(r[0]) && !(r[1] - r[0] >= 0.5));
    if (turned) return stop('badBox', turned.name);
    const spec = structuredClone(getState().spec);
    const mine = ['anchor', 'ground_contact', 'load'];
    spec.zones = [...d.supports.map((s) => toZone(s, 'anchor')), ...d.forces.map((f) => toZone(f, 'load')), ...(spec.zones || []).filter((z) => !mine.includes(z.role))];
    const range = (r) => (Array.isArray(r) && !empty(r[0]) ? [r[0], r[1]] : null);
    spec.loads.surface_loads = d.areas.map((a) => ({ name: a.name, kpa: a.total_n != null ? null : a.kpa, total_n: a.total_n ?? null, x_mm: range(a.x_mm), y_mm: range(a.y_mm), z_mm: a.z_mm || null, permanent: Boolean(a.permanent) }));
    const fields = [...byId('externalBodyCard').querySelectorAll('input, button')].filter((el) => !el.disabled);
    fields.forEach((el) => { el.disabled = true; });                     // nothing typed during the save may get lost
    try {
      const seen = getState().project_mark;                                // a newer project in the program is not written over
      const res = await apiFetch(`/api/update_spec${seen ? `?seen=${encodeURIComponent(seen)}` : ''}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(spec) });
      if (!res.ok) { fields.forEach((el) => { el.disabled = false; }); message(await errorText(res)); return false; }
      const fresh = await res.json();
      draft = null;
      applyStateToUI(fresh, false);
      return true;
    } catch (err) {
      fields.forEach((el) => { el.disabled = false; });
      message(err?.message || String(err));
      return false;
    }
  }

  async function check() {
    if (draft?.dirty && !(await save())) return;
    const spec = getState().spec;
    const loaded = (spec.zones || []).some((z) => z.role === 'load') || (spec.loads?.surface_loads || []).length || spec.loads?.snow_kpa > 0 || spec.loads?.wind_kpa > 0;
    if (!(spec.zones || []).some((z) => ['anchor', 'ground_contact'].includes(z.role)) || !loaded) { message(tr('nothing')); return; }
    showLoading(tr('checking'));
    try { await window.runFinalCheck(); } finally { hideLoading(); }
  }

  // "Klik 3D" on an imported body adds a support or a force of a sensible size, instead of an 8 mm bolt
  function addFromClick(point, role, normal) {
    if (!getState()?.spec?.external_body || !['anchor', 'load'].includes(role)) return false;
    readDraft(getState().spec);
    const small = Math.max(...bounds().map(([lo, hi]) => hi - lo)) * 0.015;
    const box = point.map((v) => [r1(v - small), r1(v + small)]);
    change((d) => (role === 'anchor' ? d.supports.push({ name: freeName(tr('supports')), box, fix: 'xyz' })
      : d.forces.push({ name: freeName(tr('forces')), box, force: normal.map((n) => Math.round(-n * 100)) })));
    return true;
  }

  // ------------------------------------------------------------------ what this body cannot show, and whose stresses are on the screen
  const saved = new Map();
  function applyAvailability(st) {
    const off = st?.unavailable_tools || {};
    for (const [tool, ids] of Object.entries(TOOL_CONTROLS)) {
      for (const id of ids) {
        const el = byId(id);
        if (!el) continue;
        if (off[tool]) {
          if (!saved.has(id)) saved.set(id, { title: el.getAttribute('title'), display: el.style.display });
          el.disabled = true;
          el.classList.add('eb-off');
          el.title = say(off[tool]);
          if (id === 'btnExplodeSplit') el.style.display = 'inline-flex';
        } else if (saved.has(id)) {
          const old = saved.get(id);
          saved.delete(id);
          el.disabled = false;
          el.classList.remove('eb-off');
          if (old.title === null) el.removeAttribute('title'); else el.title = old.title;
          if (id === 'btnExplodeSplit') el.style.display = (st?.split_report?.parts || []).length > 1 ? 'inline-flex' : 'none';
        }
      }
    }
  }

  function blocked(tool) {
    const why = getState()?.unavailable_tools?.[tool];
    if (why) toast(`ℹ️ ${say(why)}`, 'warn', 5000);
    return Boolean(why);
  }

  function renderLegend(st) {
    const el = byId('stressSourceLbl');
    if (!el || !st) return;
    const sv = st.solver_meta?.stress_view;
    el.textContent = sv ? say(sv) : (st.unavailable_tools?.stress ? tr('stressNone') : tr('stressEst'));
    const max = byId('stressMaxLbl');
    if (max && sv) max.innerText = `≥ ${window.currentLang === 'en' ? sv.red_mpa : String(sv.red_mpa).replace('.', ',')} MPa`;
    else if (max && st.unavailable_tools?.stress) max.innerText = '-';
  }

  function renderCardLink(st) {
    const box = byId('conceptCardLink');
    if (!box) return;
    const c = st?.concept_card;
    box.style.display = c ? 'block' : 'none';
    if (c) box.innerHTML = `<a class="btn btn-sm" href="${escapeHtml(c.url)}" target="_blank" rel="noopener">📄 ${tr('cardLink')}: ${escapeHtml(say(c.title) || c.title.pl || c.title.en)}</a>`;
  }

  // ------------------------------------------------------------------ view asked for by an agent
  function syncView(st) {
    const v = st?.view_request;
    const mark = v ? JSON.stringify(v) : '';
    if (!v || mark === doneView) return;
    doneView = mark;
    try {                                       // a page reload must not undo what the user changed since
      if (sessionStorage.getItem('biotop_view_done') === mark) return;
    } catch (_e) { /* private mode */ }
    view.apply(v, (ok) => {
      if (!ok) { if (doneView === mark) doneView = null; return; }        // the body was not ready: the next state tries again
      try { sessionStorage.setItem('biotop_view_done', mark); } catch (_e) { /* private mode */ }
    });
  }

  function onClick(ev) {
    const el = ev.target.closest('[data-act]');
    if (!el) return;
    const act = el.dataset.act;
    if (act === 'close') closeDialog();
    else if (act === 'import') importFile();
    else if (act === 'open') openDialog();
    else if (act === 'add') addRow(el.dataset.kind);
    else if (act === 'ends' || act === 'bottom') quickSupports(act);
    else if (act === 'del') change((d) => d[el.dataset.kind].splice(Number(el.dataset.i), 1));
    else if (act === 'save') save();
    else if (act === 'check') check();
  }

  function onInput(ev) {
    const t = ev.target;
    if (t.dataset.path) {
      const keys = t.dataset.path.split('.');
      const val = t.value.trim() === '' ? null : num(t.value);
      change((d) => {
        let o = d;
        for (let i = 0; i < keys.length - 1; i += 1) { if (o[keys[i]] === null || o[keys[i]] === undefined) o[keys[i]] = [null, null]; o = o[keys[i]]; }
        o[keys[keys.length - 1]] = val;
      }, false);
    } else if (t.dataset.fix !== undefined) {
      change((d) => { const s = d.supports[Number(t.dataset.fix)]; const on = new Set(s.fix); if (t.checked) on.add(t.value); else on.delete(t.value); s.fix = ['x', 'y', 'z'].filter((a) => on.has(a)).join(''); }, false);
    } else if (t.dataset.perm !== undefined) {
      change((d) => { d.areas[Number(t.dataset.perm)].permanent = t.checked; }, false);
    }
  }

  byId('externalBodyModal')?.addEventListener('click', (ev) => { if (ev.target.id === 'externalBodyModal') closeDialog(); else onClick(ev); });
  byId('externalBodyCard')?.addEventListener('click', onClick);
  byId('externalBodyCard')?.addEventListener('input', onInput);

  return { openDialog, closeDialog, render, sync: (st) => { render(); syncView(st); }, addFromClick, blocked };
}

/**
 * Settings of the split: pictures of the joints, cuts across branches the user points at, and the settings a project remembers.
 *
 * It reads and writes the form in the card „C. Podział pod Stół Drukarki” and knows nothing about the rest of the page.
 * `host`: { THREE, scene, canvas, camera(), body(): the mesh of the whole model, isEn(), escape(text), showWhole(), busy(): another tool takes the clicks }
 */
const two = (isEn, pl, en) => (isEn ? en : pl);

export const JOINTS = {
  auto: ['program wybiera', 'the program picks'], grown_bud: ['pąk', 'twisted bud'], grown_liana: ['liana', 'liana'], grown_calyx: ['kielich', 'calyx'], grown_smooth: ['gładki kielich', 'smooth calyx'], grown_suture: ['szew pancerza', 'shell suture'],
  bio_wave_2d: ['fala', 'wave'], flat: ['płaskie cięcie', 'flat cut'],
};
const MIX_START = ['grown_bud', 'grown_liana', 'grown_calyx', 'grown_suture', 'bio_wave_2d'];
export const DRAWN = new Set(['grown_bud', 'grown_liana', 'grown_calyx', 'grown_smooth', 'grown_suture', 'bio_wave_2d']);
const ABOUT = {
  grown_bud: ['Skręcone płatki wchodzą w siebie jak w pąku. Wkręć w prawo, do oporu. Zaczepia przy ciągnięciu; wiąże klej. Od 10 mm.', 'Twisted petals close into one another like a bud. Turn right until it stops. It hooks when pulled; glue binds it. From 10 mm.'],
  grown_liana: ['Dwa długie płatki owijają się wokół siebie jak pędy. Wkręć w prawo, do oporu. Zaczepia przy ciągnięciu; wiąże klej. Od 10 mm.', 'Two long petals wind round each other like shoots. Turn right until it stops. It hooks when pulled; glue binds it. From 10 mm.'],
  grown_calyx: ['Wciskaj do drugiego kliknięcia. Po pierwszym można jeszcze rozłączyć, po drugim trzyma na stałe. Działki obejmują gałąź, więc przy łączeniu jest grubsza. Klika na gałęziach, nogach i grubszych belkach. Cienkie blaty i płyty wychodzą zwykle na klej, a program mówi dlaczego.', 'Push until the second click. After the first one it can still be taken apart, after the second one it holds for good. The sepals hold the branch, so it is thicker at the joint. It clicks on branches, legs and thicker beams. Thin boards and plates usually end up glued, and the program says why.'],
  grown_smooth: ['Wciskaj do drugiego kliknięcia. Po pierwszym można jeszcze rozłączyć, po drugim trzyma na stałe. Skóra bez progu, zostaje jedna linia. Gałęzie, nogi i belki od 13 mm, okrągłe od 18 mm.', 'Push until the second click. After the first one it can still be taken apart, after the second one it holds for good. No step on the skin, one line stays. Branches, legs and beams from 13 mm, round ones from 18 mm.'],
  grown_suture: ['Wsuń z boku, aż się zatrzyma. Zaczepia; wiąże klej. Pręt od 12 mm, płyta od 6 mm.', 'Slide in from the side until it stops. It hooks; glue binds it. A strut from 12 mm, a plate from 6 mm.'],
  bio_wave_2d: ['Jedna fala przez całe cięcie. Ustawia części, a trzyma je klej. Pasuje prawie wszędzie.', 'One wave through the whole cut. It lines the parts up, glue holds them. Fits almost anywhere.'],
};

export const jointIcon = id => (DRAWN.has(id) ? `<span class="joint-icon" style="--joint:url('/static/icons/joints/${id}.svg')" aria-hidden="true"></span>` : '');

/** What a file says about places, made safe: numbers are numbers, joints are known, the rest is dropped. */
export function cleanPlaces(raw) {
  const three = v => Array.isArray(v) && v.length === 3 && v.every(q => Number.isFinite(q) && Math.abs(q) < 1e5) ? v.map(Number) : null, out = [];
  for (const p of Array.isArray(raw) ? raw.slice(0, 24) : []) {
    const at = three(p?.point_mm), way = three(p?.slide_direction), gap = Number(p?.clearance_mm);
    if (!at) continue;
    out.push({ point_mm: at, joint: Object.hasOwn(JOINTS, p.joint) ? p.joint : 'auto', ...(p.clearance_mm != null && gap >= 0.05 && gap <= 0.6 ? { clearance_mm: gap } : {}), ...(['visible', 'hidden'].includes(p.look) ? { look: p.look } : {}), ...(way && Math.hypot(...way) > 1e-6 ? { slide_direction: way } : {}) });
  }
  return out;
}

const CORE_RANGE = { strength: [0, 1], cortical_shell_mm: [0.8, 20], trabecular_porosity: [0.1, 0.8], trabecular_scale_mm: [2, 60] };

/** The middle of the parts as a file gives it: null when it is off, else only known numbers in their ranges. */
export function cleanCore(raw) {
  if (raw === true) return {};
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  return Object.fromEntries(Object.entries(CORE_RANGE).filter(([k, [lo, hi]]) => Number.isFinite(raw[k]) && raw[k] >= lo && raw[k] <= hi).map(([k]) => [k, raw[k]]));
}

/** Settings of a split in the words of the API → values of the form. Pure: returns [[element id, value | checked]], the marked joints and the pointed places. */
export function formOf(settings) {
  const s = settings || {}, places = cleanPlaces(s.cut_places), mode = ['auto', 'manual', 'mix'].includes(s.split_mode) ? s.split_mode : places.length ? 'auto' : 'whole', out = [['splitModeSelect', mode]];
  if (s.joinery_target) out.push(['joineryTargetSelect', s.joinery_target]);
  if (s.split_style && mode !== 'auto' && mode !== 'mix') out.push(['splitStyleSelect', s.split_style]);
  out.push(['chkSeamGapAuto', !Number.isFinite(s.seam_clearance_mm)]);                 // a project without a number leaves the choice to the program
  out.push(['inpSeamClearance', Number.isFinite(s.seam_clearance_mm) ? Number(s.seam_clearance_mm) : 0.1]);      // nothing of the previous project stays on the slider
  out.push(['chkDowelPins', s.add_dowel_pins !== false], ['chkStressGuided', s.stress_guided !== false], ['chkSwellSeams', s.swell_seams === true], ['seamLookSelect', s.seam_look === 'hidden' ? 'hidden' : 'visible'], ['splitTriggerSelect', s.split_trigger || 'bed_overflow']);
  if (s.target_modules) out.push(['inpTargetModules', s.target_modules]);
  const b = cleanCore(s.bone_core), own = v => (v === undefined ? '' : v);
  out.push(['chkBoneCore', b !== null], ['rngBoneStrength', b?.strength ?? 0.5], ['inpBoneCortical', own(b?.cortical_shell_mm)], ['inpBonePorosity', b?.trabecular_porosity === undefined ? '' : Math.round(b.trabecular_porosity * 100)], ['inpBoneScale', own(b?.trabecular_scale_mm)]);
  out.push(['customCutAxisSelect', s.custom_cut_axis || ''], ['inpCustomCutOffsetMm', s.custom_cut_offset_mm ?? '']);
  return { fields: out, mix: mode === 'mix' ? (Array.isArray(s.mix_styles) ? s.mix_styles : []).filter(q => typeof q === 'string') : null, places };
}

export function rememberedText(settings, isEn) {
  const s = settings || {}, places = cleanPlaces(s.cut_places).length, own = Number.isFinite(s.seam_clearance_mm), gap = own ? `${s.seam_clearance_mm.toFixed(2)} mm` : '';
  const look = s.seam_look === 'hidden' ? two(isEn, ', szwy schowane', ', hidden seams') : '';
  const core = cleanCore(s.bone_core) ? two(isEn, ', środek jak w kości', ', a middle like in a bone') : '';
  const mode = { auto: 'Auto', manual: two(isEn, 'jedno łączenie', 'one joint'), mix: 'Mix' }[s.split_mode] || two(isEn, 'jeden styl na całą bryłę', 'one style for the whole body');
  const what = places ? two(isEn, `${mode}, wskazane gałęzie: ${places}`, `${mode}, branches pointed at: ${places}`) + look + core : mode + look + core;
  return two(isEn, `Projekt pamięta podział (${what}, ${own ? `luz ${gap.replace('.', ',')}` : 'luz dobiera program'}). Naciśnij „Podziel”, a program policzy go od nowa.`, `The project remembers its split (${what}, ${own ? `gap ${gap}` : 'the program picks the gap'}). Press “Split” and the program will calculate it again.`);
}

export function createSplitPanel(host) {
  const $ = id => document.getElementById(id), isEn = () => host.isEn(), marks = new host.THREE.Group();
  let places = [], pointing = false, down = null, remembered = null;
  const allowed = () => ['auto', 'manual'].includes($('splitModeSelect')?.value || 'auto');      // the modes in which the list of places is on the screen
  marks.name = 'splitPlaces';
  host.scene.add(marks);

  function about() {
    const id = $('splitStyleSelect')?.value, box = $('splitJointAbout');
    if (!box) return;
    const text = ABOUT[id];
    box.innerHTML = text ? `${jointIcon(id)}<span>${host.escape(text[isEn() ? 1 : 0])}</span>` : '';
    box.style.display = text ? 'flex' : 'none';
  }

  // -------------------------------------------------------------- branches pointed at
  function draw() {
    const box = $('splitPlacesList'), btn = $('btnPointBranch'), en = isEn();
    if (btn) {
      btn.classList.toggle('btn-active', pointing);
      btn.setAttribute('aria-pressed', String(pointing));
      btn.textContent = pointing ? two(en, 'Kliknij gałąź na modelu…', 'Click a branch of the model…') : two(en, 'Wskaż gałąź do przecięcia', 'Point at a branch to cut');
    }
    if (box) {
      box.innerHTML = places.map((p, i) => `<div class="split-place" data-i="${i}"><b>${i + 1}</b>
        <select data-k="joint" aria-label="${two(en, 'Łączenie', 'Joint')}">${Object.entries(JOINTS).map(([id, n]) => `<option value="${id}"${(p.joint || 'auto') === id ? ' selected' : ''}>${host.escape(n[en ? 1 : 0])}</option>`).join('')}</select>
        <input data-k="clearance_mm" type="number" min="0.05" max="0.6" step="0.01" value="${Number.isFinite(p.clearance_mm) ? p.clearance_mm : ''}" placeholder="${two(en, 'luz mm', 'gap mm')}" aria-label="${two(en, 'Luz w tym miejscu, mm', 'Gap in this place, mm')}" />
        <select data-k="look" aria-label="${two(en, 'Wygląd szwu', 'Look of the seam')}">${LOOKS.map(([v, pl, e]) => `<option value="${v}"${(p.look || '') === v ? ' selected' : ''}>${two(en, pl, e)}</option>`).join('')}</select>
        <select data-k="slide" aria-label="${two(en, 'Kierunek wsuwania', 'Way in')}">${SLIDES.map(([v, pl, e]) => `<option value="${v}"${same(p.slide_direction, v) ? ' selected' : ''}>${two(en, pl, e)}</option>`).join('')}</select>
        <button type="button" data-k="drop" aria-label="${two(en, 'Usuń to miejsce', 'Remove this place')}">×</button></div>`).join('');
      box.style.display = places.length ? '' : 'none';
    }
    marks.visible = allowed() && host.wholeShown();
    for (const m of [...marks.children]) { marks.remove(m); m.geometry.dispose(); m.material.dispose(); }
    const T = host.THREE, body = host.body(), size = body ? new T.Box3().setFromObject(body).getSize(new T.Vector3()).length() : 200;
    for (const p of places) {
      const m = new T.Mesh(new T.SphereGeometry(size * 0.012, 20, 14), new T.MeshBasicMaterial({ color: 0x12a978, depthTest: false, transparent: true, opacity: 0.85 }));
      m.position.fromArray(p.point_mm);
      m.renderOrder = 35;
      marks.add(m);
    }
  }

  const LOOKS = [['', 'wygląd: jak reszta', 'look: like the rest'], ['visible', 'widoczny', 'visible'], ['hidden', 'schowany', 'hidden']];
  const SLIDES = [['', 'kierunek: auto', 'way in: auto'], ['0,0,-1', 'z góry', 'from above'], ['0,0,1', 'z dołu', 'from below'], ['1,0,0', 'od lewej', 'from the left'], ['-1,0,0', 'od prawej', 'from the right'], ['0,1,0', 'od przodu', 'from the front'], ['0,-1,0', 'od tyłu', 'from the back']];
  const same = (d, v) => (d ? d.join(',') : '') === v;

  function point(on) {
    pointing = Boolean(on);
    if (on) host.showWhole();
    host.canvas.style.cursor = pointing ? 'crosshair' : '';
    draw();
  }

  host.canvas.addEventListener('pointerdown', ev => { down = [ev.clientX, ev.clientY]; });
  host.canvas.addEventListener('click', ev => {
    if (!pointing || host.busy() || (down && Math.hypot(ev.clientX - down[0], ev.clientY - down[1]) > 5)) return;
    const body = host.body(), r = host.canvas.getBoundingClientRect(), ray = new host.THREE.Raycaster();
    if (!body) return;
    ray.setFromCamera(new host.THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, 1 - ((ev.clientY - r.top) / r.height) * 2), host.camera());
    const hit = ray.intersectObject(body, true)[0];
    if (!hit) return;
    places.push({ point_mm: hit.point.toArray().map(v => Math.round(v * 10) / 10), joint: 'auto' });
    point(false);
  });

  const list = $('splitPlacesList');
  list?.addEventListener('change', ev => {
    const p = places[Number(ev.target.closest('[data-i]')?.dataset.i)], k = ev.target.dataset.k;
    if (!p) return;
    if (k === 'joint') p.joint = ev.target.value;
    if (k === 'look') { if (ev.target.value) p.look = ev.target.value; else delete p.look; }
    if (k === 'clearance_mm') { const v = parseFloat(ev.target.value); if (Number.isFinite(v)) p.clearance_mm = Math.min(0.6, Math.max(0.05, v)); else delete p.clearance_mm; }
    if (k === 'slide') { if (ev.target.value) p.slide_direction = ev.target.value.split(',').map(Number); else delete p.slide_direction; }
  });
  list?.addEventListener('click', ev => {
    if (ev.target.dataset.k !== 'drop') return;
    places.splice(Number(ev.target.closest('[data-i]').dataset.i), 1);
    draw();
  });
  $('btnPointBranch')?.addEventListener('click', () => point(!pointing));
  $('splitStyleSelect')?.addEventListener('change', about);

  /** The slider shows only when somebody wants a gap of their own. */
  function showGap() {
    const own = $('chkSeamGapAuto')?.checked === false;
    if ($('seamGapOwn')) $('seamGapOwn').style.display = own ? '' : 'none';
    if ($('seamGapNote')) $('seamGapNote').style.display = own ? 'none' : '';
  }
  $('chkSeamGapAuto')?.addEventListener('change', showGap);
  showGap();
  function showLook() { if ($('seamLookNote')) $('seamLookNote').style.display = $('seamLookSelect')?.value === 'hidden' ? '' : 'none'; }
  $('seamLookSelect')?.addEventListener('change', showLook);
  showLook();

  function showCore() { if ($('boneCoreOwn')) $('boneCoreOwn').style.display = $('chkBoneCore')?.checked ? 'flex' : 'none'; }
  $('chkBoneCore')?.addEventListener('change', showCore);
  showCore();

  /** What the user chose for the middle of the parts; an empty field leaves the choice to the program. */
  function core() {
    if (!$('chkBoneCore')?.checked) return {};
    const own = (id, k, by) => { const v = parseFloat($(id)?.value), [lo, hi] = CORE_RANGE[k]; return Number.isFinite(v) ? { [k]: Math.min(hi, Math.max(lo, v * by)) } : {}; };
    return { bone_core: { strength: 0.5, ...own('rngBoneStrength', 'strength', 1), ...own('inpBoneCortical', 'cortical_shell_mm', 1), ...own('inpBonePorosity', 'trabecular_porosity', 0.01), ...own('inpBoneScale', 'trabecular_scale_mm', 1) } };
  }

  /** The part of a request that this panel adds. */
  function extra(mode) {
    if (mode === 'whole') return core();
    return { ...core(), ...($('chkSwellSeams')?.checked ? { swell_seams: true } : {}), ...($('seamLookSelect')?.value === 'hidden' ? { seam_look: 'hidden' } : {}), ...(places.length && allowed() ? { cut_places: places.map(p => ({ ...p })) } : {}) };
  }

  /** Settings remembered by a project → the form; the parts themselves are not kept, the split is calculated again. */
  function apply(settings) {
    const f = formOf(settings);
    for (const [id, v] of f.fields) {
      const el = $(id);
      if (!el) continue;
      if (typeof v === 'boolean') { el.checked = v; if (id === 'chkSeamGapAuto') showGap(); if (id === 'chkBoneCore') showCore(); }
      else { el.value = String(v); if (id === 'inpSeamClearance') el.dispatchEvent(new Event('input')); if (id === 'seamLookSelect') showLook(); }
    }
    if (f.mix) {
      const grid = document.querySelector('#splitMixRow > div'), known = new Set([...document.querySelectorAll('.split-mix')].map(el => el.value));
      for (const id of f.mix) {                                            // a classic joint from an older project or another program: shown, so that it can be unmarked
        const opt = [...($('splitStyleSelect')?.options || [])].find(o => o.value === id);
        if (known.has(id) || !opt || !grid) continue;
        const row = document.createElement('label'), box = document.createElement('input'), text = document.createElement('span');
        Object.assign(box, { type: 'checkbox', className: 'split-mix', value: id });
        text.textContent = opt.textContent.replace(/[:(].*$/, '').trim();
        row.style.cssText = 'margin:0; gap:6px; align-items:center; justify-content:flex-start; cursor:pointer;';
        row.append(box, text);
        grid.append(row);
      }
      for (const el of document.querySelectorAll('.split-mix')) el.checked = f.mix.includes(el.value);
    }
    places = f.places;
    remembered = settings;
    point(false);
    about();
    return rememberedText(settings, isEn());
  }

  /** A project without a split: the form goes back to what the program starts with, nothing of the previous project stays. */
  function clear() {
    apply({ split_mode: 'auto' });
    for (const el of document.querySelectorAll('.split-mix')) el.checked = MIX_START.includes(el.value);
    remembered = null;
  }

  for (const el of document.querySelectorAll('[data-joint]')) el.insertAdjacentHTML('afterbegin', jointIcon(el.dataset.joint));
  draw();
  about();
  return { extra, apply, draw: () => { if (pointing && !allowed()) point(false); else draw(); about(); }, clear, remembered: () => remembered, get pointing() { return pointing; }, get places() { return places; } };
}

/**
 * Preview of the force paths, opened by the user: a sentence or four numbers in, a picture out. The design itself comes from the AI prompt.
 */

const T = {
  title: ['🌱 Podgląd dróg sił', '🌱 Preview of the force paths'],
  lead: ['Pokazuje, którędy siły płyną do podłoża, jako pręty i płyty. To pomoc przy projektowaniu, nie gotowa forma: powłoki, żebra i otwory zaprojektujesz poleceniem „Stwórz z AI”.', 'Shows how the forces reach the ground, as bars and plates. It helps you design, it is not a finished form: shells, ribs and openings come from “Create with AI”.'],
  words: ['Opisz rzecz jednym zdaniem', 'Describe the thing in one sentence'],
  wordsHint: ['np. „Ławka dla dwóch osób do ogrodu, 140 cm”. Siły i wymiary odczyta wybrane AI, drogi sił policzy program.', 'e.g. “A garden bench for two, 140 cm”. The chosen AI reads the forces and sizes, the program computes the paths.'],
  fromWords: ['Narysuj z opisu', 'Draw from the words'],
  numbers: ['Albo bez AI: blat na podłodze', 'Or without AI: a top on the floor'],
  length: ['Długość (cm)', 'Length (cm)'], width: ['Szerokość (cm)', 'Width (cm)'], height: ['Wysokość (cm)', 'Height (cm)'], load: ['Udźwig (kg)', 'Load (kg)'],
  fromNumbers: ['Narysuj z liczb', 'Draw from the numbers'],
  busy: ['Liczę drogi sił…', 'Computing the paths of the forces…'], growing: ['Generator rozwija szkic…', 'The generator grows the sketch…'], checking: ['Sprawdzam bryłę…', 'Checking the body…'],
  show: ['Pokaż w oknie', 'Show in the window'], grow: ['Rozwiń ten szkic', 'Grow this sketch'], check: ['Sprawdź wytrzymałość', 'Check the strength'],
  close: ['Zamknij', 'Close'], cancel: ['Przerwij', 'Stop'], bad: ['Podaj cztery liczby większe od zera.', 'Give four numbers greater than zero.'], empty: ['Napisz najpierw, co ma powstać.', 'First write what is to be made.'],
};

export function createForceSketch({ apiFetch, applyState, showLoading, hideLoading, toast, escapeHtml, provider, cancel }) {
  const byId = (id) => document.getElementById(id);
  const en = () => window.currentLang === 'en';
  const tr = (k) => T[k][en() ? 1 : 0];
  const say = (o) => (o ? (en() ? o.en : o.pl) || o.pl || '' : '');
  let sketch = null;
  let before = null;
  let stopped = false;
  const numbers = { fsLength: '120', fsWidth: '60', fsHeight: '45', fsLoad: '80' };

  async function send(url, body) {
    const res = await apiFetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const d = data.detail;
      throw new Error(Array.isArray(d) ? d.map((q) => `${q.field}: ${q.problem}`).join('; ') : say(d) || String(d || `HTTP ${res.status}`));
    }
    return data;
  }

  // this window covers the picture and its "Cancel", so it says by itself what is going on and how to stop it
  function busy(message) {
    const row = byId('fsBusy');
    if (row) { row.style.display = message ? 'flex' : 'none'; row.querySelector('span').textContent = message ? `⏳ ${message}` : ''; }
    document.querySelectorAll('#forceSketchDialog [data-fs]').forEach((b) => { if (!['close', 'cancel'].includes(b.dataset.fs)) b.disabled = Boolean(message); });
  }

  async function work(message, fn) {
    showLoading(message);
    busy(message);
    stopped = false;
    try { return await fn(); } catch (e) { if (!stopped) toast(`⚠️ ${e.message || e}`, 'warn', 9000); return null; } finally { hideLoading(); busy(''); }
  }

  async function refresh() {
    const res = await apiFetch('/api/state');
    if (res.ok) applyState(await res.json(), true);
  }

  async function draw(message, url, body) {
    const out = await work(message, () => send(url, body));
    if (!out) return;
    sketch = out;
    render();
    await refresh();
  }

  function fromWords() {
    const text = byId('fsWords').value.trim();
    if (!text) { toast(tr('empty'), 'warn'); return; }
    draw(tr('busy'), '/api/sketch/from_text', { prompt: text, ...provider() });
  }

  function fromNumbers() {
    const v = ['fsLength', 'fsWidth', 'fsHeight', 'fsLoad'].map((id) => Number(String(byId(id).value).replace(',', '.')));
    if (v.some((q) => !(q > 0))) { toast(tr('bad'), 'warn'); return; }
    const [l, w, h, kg] = v;
    draw(tr('busy'), '/api/sketch', { task: { name: en() ? 'Table top' : 'Blat', lang: en() ? 'en' : 'pl', units: 'cm', surfaces: [{ name: 'blat', kind: 'table', x: [-l / 2, l / 2], y: [-w / 2, w / 2], z: h, total_n: kg * 9.81 }] } });
  }

  async function use(variant, how) {
    if (!sketch) return;
    const text = how === 'grow' ? tr('growing') : tr('checking');
    const body = how === 'show' ? { variant, how: 'body', check: { estimate_only: true } } : how === 'check' ? { variant, how: 'body', check: { background: true } } : { variant, how: 'grow' };
    const out = await work(text, () => send(`/api/sketch/${sketch.id}/use`, body));
    if (!out) return;
    await refresh();
    if (how !== 'show') close();
  }

  function render() {
    const box = byId('forceSketchDialog');
    const words = byId('fsWords') ? byId('fsWords').value : (byId('aiPromptInput')?.value || '');
    Object.keys(numbers).forEach((id) => { if (byId(id)) numbers[id] = byId(id).value; });
    const field = (id, key) => `<label style="display:block; flex:1; min-width:110px; font-size:0.78rem;">${tr(key)}<input id="${id}" type="text" inputmode="decimal" value="${escapeHtml(numbers[id])}" style="display:block; width:100%; margin-top:4px;"></label>`;
    const cards = !sketch ? '' : sketch.variants.map((v, i) => `
      <div class="fs-variant" style="border-top:1px solid var(--border, #334); padding:8px 0; display:flex; gap:10px; flex-wrap:wrap; align-items:center;">
        <div style="flex:1; min-width:220px;"><strong>${escapeHtml(say(v.name))}</strong><div style="font-size:0.8rem;">${escapeHtml(say(v.idea))}.</div>
          <div style="font-size:0.76rem; opacity:0.8;">${escapeHtml(say(v.line))}</div>${(v.notices || []).map((n) => `<div style="font-size:0.76rem; color:var(--warn-text);">${escapeHtml(say(n))}</div>`).join('')}</div>
        <button type="button" class="btn btn-sm" data-fs="show" data-n="${i + 1}">${tr('show')}</button>
        <button type="button" class="btn btn-sm" data-fs="check" data-n="${i + 1}">${tr('check')}</button>
        <button type="button" class="btn btn-sm" data-fs="grow" data-n="${i + 1}">${tr('grow')}</button>
      </div>`).join('');
    box.setAttribute('aria-label', tr('title'));
    box.innerHTML = `
      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;"><h3 style="margin:0;">${tr('title')}</h3><button type="button" class="btn btn-sm" data-fs="close">${tr('close')}</button></div>
      <p style="margin:6px 0 10px; font-size:0.85rem;">${tr('lead')}</p>
      <div id="fsBusy" role="status" style="display:none; align-items:center; gap:10px; margin:0 0 10px; font-size:0.85rem;"><span></span><button type="button" class="btn btn-sm" data-fs="cancel">${tr('cancel')}</button></div>
      <label style="display:block; font-size:0.8rem;">${tr('words')}<textarea id="fsWords" rows="2" style="display:block; width:100%; margin-top:4px;">${escapeHtml(words)}</textarea></label>
      <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin:6px 0 10px;"><button type="button" class="btn btn-primary btn-sm" data-fs="words">${tr('fromWords')}</button><span style="font-size:0.76rem; opacity:0.8; flex:1; min-width:220px;">${tr('wordsHint')}</span></div>
      <details${sketch ? '' : ' open'}><summary style="font-size:0.8rem; cursor:pointer;">${tr('numbers')}</summary>
        <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:flex-end; margin-top:6px;">${field('fsLength', 'length')}${field('fsWidth', 'width')}${field('fsHeight', 'height')}${field('fsLoad', 'load')}
        <button type="button" class="btn btn-sm" data-fs="numbers">${tr('fromNumbers')}</button></div></details>
      ${sketch ? `<img src="${escapeHtml(sketch.picture_url)}" alt="${escapeHtml(tr('title'))}" style="width:100%; border-radius:8px; margin-top:10px;">${cards}<p style="font-size:0.78rem; margin:8px 0 0;">${escapeHtml(say(sketch.says))}</p>` : ''}`;
  }

  function open() {
    before = document.activeElement;
    sketch = null;
    byId('forceSketchDialog').innerHTML = '';
    render();
    byId('forceSketchModal').style.display = 'flex';
    byId('fsWords').focus();
  }

  function close() {
    byId('forceSketchModal').style.display = 'none';
    if (before && before.focus) before.focus();
  }

  byId('forceSketchModal')?.addEventListener('click', (ev) => {
    if (ev.target.id === 'forceSketchModal') { close(); return; }
    const el = ev.target.closest('[data-fs]');
    if (!el) return;
    const act = el.dataset.fs;
    if (act === 'close') close();
    else if (act === 'cancel') { stopped = true; cancel?.(); }
    else if (act === 'words') fromWords();
    else if (act === 'numbers') fromNumbers();
    else use(Number(el.dataset.n), act);
  });
  byId('forceSketchModal')?.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') close(); });
  byId('btnForceSketch')?.addEventListener('click', open);

  return { open, close, render: () => { if (byId('forceSketchModal')?.style.display === 'flex') render(); } };
}

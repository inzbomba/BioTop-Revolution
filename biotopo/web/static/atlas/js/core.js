/** What every screen of the Atlas shares: its state, the two languages, drawing and the actions behind the buttons. */
const MEMORY = 'biotop-atlas';
/** The three backgrounds: a dragonfly, seaweed, dew. */
export const THEMES = ['wazka', 'wodorost', 'rosa'];
const remembered = (() => { try { return JSON.parse(localStorage.getItem(MEMORY) || '{}'); } catch { return {}; } })();
const asked = new URLSearchParams(location.search);
const LANG = 'biotop_lang';                                        // shared with the full screen
const spoken = (() => { try { return localStorage.getItem(LANG); } catch { return null; } })();

/** `program`: the last answer of GET /api/state; `view`: start | forces | work | body | lab. The rest belongs to single screens. */
export const st = {
  lang: [asked.get('lang'), spoken, navigator.language?.startsWith('pl') ? 'pl' : 'en'].find((l) => ['pl', 'en'].includes(l)),
  theme: THEMES.includes(remembered.theme) ? remembered.theme : { night: 'wodorost', day: 'rosa' }[remembered.theme] || 'wazka',
  ai: remembered.ai || null, model: remembered.model || null, effort: ['low', 'medium', 'high'].includes(remembered.effort) ? remembered.effort : null, flair: remembered.flair >= 0 && remembered.flair <= 1 ? remembered.flair : 0.55, auto: remembered.auto !== false, mode: ['alive', 'form', 'forces', 'stress', 'flex'].includes(remembered.mode) ? remembered.mode : 'alive',
  view: 'start', program: null, busy: null, prompt: '', change: '', forces: null, layer: 'form', card: null, tray: false, effects: {}, place: null, menu: false, drawer: null,
};
export const en = () => st.lang === 'en';
export const L = (pl, english) => (en() ? english : pl);
export const quoted = (text) => L(`„${text}”`, `“${text}”`);
/** A text of the server in both languages. */
export const say = (o) => (typeof o === 'string' ? o : (en() ? o?.en : o?.pl) || o?.pl || o?.en || '');
export const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
export const num = (v, digits = 0) => Number(v).toLocaleString(en() ? 'en-GB' : 'pl-PL', { maximumFractionDigits: digits });
export const phone = () => innerWidth <= 760;
export const $ = (q) => document.querySelector(q);

export function length(mm) { return mm >= 3000 ? `${num(mm / 1000, 1)} m` : mm >= 100 ? `${num(mm / 10, mm < 200 ? 1 : 0)} cm` : `${num(mm, mm < 10 ? 1 : 0)} mm`; }
/** 50 for a 1:50 model of a building, 1 for a thing drawn in its own size. The project keeps the lengths of the model; people think of the building. */
export const modelScale = (spec = st.fresh ? null : st.program?.spec) => Math.max(1, Number(spec?.loads?.model_scale) || 1);
/** Grams as people say them: g, kg, tonnes. */
export const weight = (g) => (!Number.isFinite(g) ? '–' : g >= 1e6 ? `${num(g / 1e6, g < 1e8 ? 1 : 0)} t` : g >= 1000 ? `${num(g / 1000, g < 1e5 ? 1 : 0)} kg` : `${num(g)} g`);
export function sizes(list) { const top = Math.max(...list), [k, unit, d] = top >= 3000 ? [1000, 'm', 1] : top >= 100 ? [10, 'cm', 0] : [1, 'mm', 0]; return `${list.map((v) => num(v / k, d)).join('\u00a0×\u00a0')}\u00a0${unit}`; }

export function remember(more = {}) {
  Object.assign(remembered, { theme: st.theme, ai: st.ai, model: st.model, effort: st.effort, auto: st.auto, mode: st.mode }, more);
  try { localStorage.setItem(MEMORY, JSON.stringify(remembered)); localStorage.setItem(LANG, st.lang); } catch { /* without memory everything still works */ }
}
export const recall = (key) => remembered[key];

// ---------------------------------------------------------------- actions: <button data-act="name|value">
export const acts = {};
export const inputs = {};                                          // <input data-in="name">: (value, element) while typing
export const changes = {};                                         // the same when the user is done
const views = [];
/** A piece of the screen: `draw()` gives its HTML or '' ; `after()` runs when the page is up to date. */
export function view(draw, after) { views.push({ draw, after }); }

let ui, drawn = '';
export function render() {
  ui ||= $('#ui');
  const root = document.documentElement, was = document.activeElement, key = was?.dataset?.key, act = was?.dataset?.act;
  const caret = key && 'selectionStart' in was && was.type !== 'range' && was.type !== 'number' ? [was.selectionStart, was.selectionEnd] : null, scrolled = {};
  root.lang = st.lang;
  root.dataset.theme = st.theme;
  document.body.dataset.view = st.view;
  document.body.classList.toggle('with-tray', Boolean(st.tray));
  document.body.classList.toggle('with-place', Boolean(st.place));
  document.body.classList.toggle('with-card', Boolean(st.card));
  document.body.classList.toggle('with-drawer', Boolean(st.drawer));
  for (const e of ui.querySelectorAll('[data-scroll]')) scrolled[e.dataset.scroll] = e.scrollTop;
  const folds = Object.fromEntries([...ui.querySelectorAll('details[data-keep]')].map((e) => [e.dataset.keep, e.open]));
  ui.innerHTML = drawn = views.map((v) => v.draw() || '').join('');
  for (const e of ui.querySelectorAll('details[data-keep]')) if (e.dataset.keep in folds) e.open = folds[e.dataset.keep];
  for (const e of ui.querySelectorAll('[data-scroll]')) if (scrolled[e.dataset.scroll]) e.scrollTop = scrolled[e.dataset.scroll];
  if (key || act) {
    const e = ui.querySelector(key ? `[data-key="${CSS.escape(key)}"]` : `[data-act="${CSS.escape(act)}"]`);
    e?.focus({ preventScroll: true });
    if (e && caret) try { e.setSelectionRange(...caret); } catch { /* a field without a caret */ }
  }
  for (const e of ui.querySelectorAll('input[type=range]')) rail(e);
  for (const v of views) v.after?.();
}
let pressed = false;
globalThis.addEventListener?.('pointerdown', () => { pressed = true; }, true);
for (const end of ['pointerup', 'pointercancel', 'blur']) globalThis.addEventListener?.(end, () => { setTimeout(() => { pressed = false; }, 0); }, true);
/** The same as `render`, for a clock that ticks while people work: only what has changed is put anew, so a click, a pulled slider, an open list and a text half written stay. */
export function refresh() {
  if (!ui || !globalThis.HTMLTemplateElement) { render(); return; }
  if (pressed) return;                                             // the next tick will do
  const html = views.map((v) => v.draw() || '').join('');
  if (html === drawn) return;
  const page = (text) => { const t = document.createElement('template'); t.innerHTML = text; return t.content; }, before = page(drawn), now = page(html);
  const alike = (a, b) => a.nodeType === b.nodeType && a.nodeName === b.nodeName && (a.nodeType !== 1 || a.cloneNode(false).isEqualNode(b.cloneNode(false)));
  const patch = (live, a, b) => {
    const L0 = [...live.childNodes], A = [...a.childNodes], B = [...b.childNodes];
    if (L0.length !== A.length || A.length !== B.length) { live.replaceChildren(...B); return; }
    B.forEach((n, i) => {
      if (A[i].isEqualNode(n)) return;
      if (n.nodeType === 1 && alike(A[i], n)) patch(L0[i], A[i], n); else L0[i].replaceWith(n);
    });
  };
  patch(ui, before, now);
  drawn = html;
  for (const e of ui.querySelectorAll('input[type=range]')) rail(e);
  for (const v of views) v.after?.();
}
/** How much of the rail is filled. */
export const rail = (e) => { const lo = Number(e.min || 0), hi = Number(e.max || 100); e.style.setProperty('--v', `${(100 * Math.min(1, Math.max(0, (Number(e.value) - lo) / (hi - lo || 1)))).toFixed(1)}%`); };

export function set(patch) { Object.assign(st, patch); render(); }

let fading;
export function toast(text, ms = 5000) {
  const e = $('#toast');
  e.textContent = text;
  e.classList.add('on');
  clearTimeout(fading);
  fading = setTimeout(() => e.classList.remove('on'), ms);
}

/** What was said in the other language would stay there after a change of it. */
export const hush = () => { clearTimeout(fading); $('#toast').classList.remove('on'); };

export function listen() {
  const run = (table, name, ...rest) => { const [k, ...v] = name.split('|'); return table[k]?.(v.join('|'), ...rest); };
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-act]');
    if (b) { if (b.getAttribute('aria-disabled') === 'true') { if (b.title) toast(b.title); return; } run(acts, b.dataset.act, b); return; }
    if (st.menu && !e.target.closest('.menu')) set({ menu: false });
  });
  document.addEventListener('input', (e) => { if (e.target.type === 'range') rail(e.target); const k = e.target.dataset?.in; if (k) inputs[k.split('|')[0]]?.(e.target.value, e.target); });
  document.addEventListener('change', (e) => { const k = e.target.dataset?.in; if (k) (changes[k.split('|')[0]])?.(e.target.value, e.target); });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && e.target.dataset?.enter) { e.preventDefault(); run(acts, e.target.dataset.enter, e.target); }
    if (e.key === 'Escape') acts.escape?.();
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); acts.save?.(''); }
  });
}

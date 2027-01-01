/**
 * Settings of the Studio: where their values live, and the few kinds of controls they are shown with.
 *
 * A path says where a value belongs. "bionic.bio_pattern" is a field of the project; it waits in `st.lab.patch` until the body is built.
 * A path that starts with a name from STORES ("split.seam_look") belongs to a request of its own: the division, the check, a calibration.
 */
import { L, acts, changes, esc, inputs, modelScale, num, set, st } from './core.js';
import { icon } from './icons.js';
import { AUTO, autoValue } from './alive.js';

// ---------------------------------------------------------------- where the values live
const dig = (o, keys) => keys.reduce((q, k) => q?.[k], o);
export const same = (a, b) => (typeof a === 'number' && typeof b === 'number' ? Math.abs(a - b) < 1e-6 : JSON.stringify(a ?? null) === JSON.stringify(b ?? null));
/** name: values to start from. Rooms fill it in: `STORES.split = () => ({…})`. */
export const STORES = {};
/** path: (value) => other paths that have to change with it. */
export const FOLLOW = {};

/** The Studio's own state. What waits belongs to the project on the screen: another project starts with nothing waiting; the same one after a change, also by an agent, keeps it. */
export function openLab() {
  if (st.fresh) return st.lab;                                        // a new thing: nothing of the project on the screen belongs to it
  const name = st.program?.spec?.project_name, body = st.program?.stl_url, lab = (st.lab ||= { room: 'bionics', patch: {}, split: {}, open: {}, people: 0, all: false, project: name, of: body });
  if (st.busy) return lab;
  if (lab.project !== name) { Object.assign(lab, { patch: {}, led: {}, split: {}, refused: null, critique: null, variants: null, parents: null, place: null, cutPlace: null, project: name, of: body }); st.printer = null; }
  if (lab.of !== body) Object.assign(lab, { refused: null, critique: null, of: body });
  return lab;
}
/** After a build the changes that were sent are in the project; what was changed meanwhile, and what waits for the next division, still waits. */
export function built(waited) {
  const lab = st.lab;
  lab.patch = unsent(lab.patch, waited.patch);
}
export const unsent = (now, sent) => Object.fromEntries(Object.entries(now || {}).filter(([k, v]) => !(k in sent) || !same(v, sent[k])));
export const waitedNow = () => ({ patch: { ...waiting() }, split: { ...openLab().split } });
export const waiting = () => openLab().patch;
const store = (path) => { const [name, ...keys] = path.split('.'); return STORES[name] ? { name, keys } : null; };
/** Two changes that are no fields of the project: `@scale`, how many times larger the whole thing gets, and `@forces`, its list of forces. */
const ASIDE = { '@scale': () => 1, '@forces': () => st.program.forces?.items || [] };
/** What waits, as POST /api/atlas/rebuild takes it. */
export function asRequest(flat) { const { '@scale': k, '@forces': f, ...rest } = flat; return { patch: nested(rest), ...(k ? { uniform_scale: k } : {}), ...(f ? { forces: f } : {}) }; }
/** What the project (or the last request) says, without the changes that wait. */
export function before(path) { if (ASIDE[path]) return ASIDE[path](); const s = store(path); return s ? dig(STORES[s.name](), s.keys) : dig(st.fresh ? st.fresh.spec : st.program.spec, path.split('.')); }
export function value(path) {
  const s = store(path);
  if (!s) return path in waiting() ? waiting()[path] : st.fresh && AUTO[path] ? autoValue(path, st.flair) : before(path);
  const own = openLab()[s.name] || {}, [top, ...rest] = s.keys;
  return top in own ? dig(own[top], rest) : before(path);
}

/** Puts values under their paths; one that is back where it was no longer waits, and neither does what followed it. */
export function put(path, v) {
  const s = store(path), lab = openLab();
  if (s) {
    const [top, ...rest] = s.keys, own = { ...lab[s.name] };
    if (rest.length) { own[top] = structuredClone(value(`${s.name}.${top}`)) || {}; const last = rest.pop(), o = rest.reduce((q, k) => (q[k] ||= {}), own[top]); if (v === null) delete o[last]; else o[last] = v; } else own[top] = v;
    if (same(own[top], before(`${s.name}.${top}`))) delete own[top];
    lab[s.name] = own;
    return;
  }
  const next = { ...lab.patch }, led = { ...lab.led }, back = !st.fresh && same(v, before(path));      // in a new thing every setting that was touched is a wish
  for (const k of Object.keys(led)) if (led[k] === path) { delete next[k]; delete led[k]; }
  delete led[path];
  if (back) delete next[path]; else next[path] = v;
  for (const [k, w] of Object.entries(back ? {} : FOLLOW[path]?.(v) || {})) { if (same(w, before(k))) delete next[k]; else next[k] = w; if (k in next) led[k] = path; else delete led[k]; }
  Object.assign(lab, { patch: next, led });
}
/** In a new thing a second touch takes the choice back: the AI chooses again. */
export function untouch(path) {
  const lab = openLab();
  for (const k of [path, ...Object.keys(lab.led || {}).filter((q) => lab.led[q] === path)]) { delete lab.patch[k]; delete lab.led?.[k]; }
}
/** These changes belong to one choice of the user and are counted with it. */
export const partOf = (path, list) => { for (const k of list) if (k in waiting()) st.lab.led = { ...st.lab.led, [k]: path }; };
/** How many settings the user changed; what only follows another one is not counted. */
export const waitingCount = () => { const keys = Object.keys(waiting()), led = st.lab.led || {}; return keys.filter((k) => !keys.includes(led[k])).length; };
/** {"bionic.bio_pattern": "gyroid"} -> {bionic: {bio_pattern: "gyroid"}}, as the program takes it. */
export const nested = (flat) => { const out = {}; for (const [path, v] of Object.entries(flat)) { const keys = path.split('.'), last = keys.pop(); let o = out; for (const k of keys) o = o[k] ||= {}; o[last] = v; } return out; };

// ---------------------------------------------------------------- controls: a name, the control, one sentence about what changes in the thing
export const note = (text) => (text ? `<p class="quiet">${text}</p>` : '');
export const group = (pic, name, body, about = '') => `<section class="set"><h3>${icon(pic)}${name}</h3>${note(about)}${body}</section>`;
/** Everything that is needed now and then waits under one line. */
export function all(body, room = openLab().room, text = '') {
  const on = Boolean(openLab().open[room]);
  return `<section class="set all"><button class="fold" data-act="lab-fold|${room}" aria-expanded="${on}">${icon(on ? 'fold-up' : 'fold-down')}${text || L('Wszystkie ustawienia', 'All settings')}</button></section>${on ? body() : ''}`;
}
const code = (v) => esc(typeof v === 'string' ? v : JSON.stringify(v));
/** `list` = [[value, picture, PL, EN, sentence PL, sentence EN]…]; under the tiles stands the sentence of the chosen one. */
export function choice(path, list, about = '') {
  const v = value(path), on = list.find((q) => same(q[0], v));
  return `<div class="icons ${{ 2: 'two', 4: 'four' }[list.length] || ''}">${list.map(([id, pic, pl, e]) => `<button data-act="lab-set|${path}|${code(id)}" aria-pressed="${id === on?.[0]}">${pic.startsWith('<') ? pic : icon(pic, 'big')}<span>${L(pl, e)}</span></button>`).join('')}</div>${note(on?.[4] ? L(on[4], on[5]) : about)}`;
}
/** `scale`: what is stored × scale = what is shown. */
export function slider(path, pic, name, [min, max, step], unit, about = '', scale = 1) {
  const v = Number(value(path) ?? 0) * scale;
  return `<label class="slider">${icon(pic)}<span>${name}</span><b><i data-shown="${path}">${num(v, 2)}</i>${unit ? ` ${unit}` : ''}</b><input type="range" min="${v < min ? Math.floor(v) : min}" max="${v > max ? Math.ceil(v) : max}" step="${step}" value="${v}" data-in="lab-slide|${path}" data-path="${path}" data-scale="${scale}" data-key="lab-${path}">${about ? `<small class="wide">${about}</small>` : ''}</label>`;
}
/** Range, unit and scale of a length kept in millimetres of the model: a building shows it in centimetres of the building. */
export const inReal = ([lo, hi, step], more = {}) => { const k = modelScale() / 10; return k > 0.1 ? [[clean(lo * k), clean(hi * k), clean(step * k)], 'cm', { ...more, scale: k }] : [[lo, hi, step], 'mm', more]; };
/** The same in one line, for the screen that shows everything at once. `word(v)`: a word instead of the number, e.g. “none”. */
export function line(path, name, [min, max, step], unit, { scale = 1, word = null, more = '', kind = '' } = {}) {
  const v = Number(value(path) ?? 0) * scale, said = word?.(v), out = said ? `<span class="quietly">${said}</span>` : `<b><i data-shown="${path}">${num(v, 2)}</i>${unit === '%' || unit === '×' ? unit : unit ? ` ${unit}` : ''}</b>`;
  return `<label class="rail ${kind}"><span>${name}${more}</span>${out}<input type="range" min="${v < min ? Math.floor(v) : min}" max="${v > max ? Math.ceil(v) : max}" step="${step}" value="${v}" data-in="lab-slide|${path}" data-path="${path}" data-scale="${scale}" data-key="lab-${path}" aria-label="${name.replace(/<[^>]+>/g, '')}"></label>`;
}
/** `on`: when what is switched is not a value of its own. */
export const flip = (path, name, about = '', on = Boolean(value(path))) => `<button class="flip" role="switch" aria-checked="${on}" data-act="lab-flip|${path}"><i class="switch"></i><span><b>${name}</b>${about ? `<small>${about}</small>` : ''}</span></button>`;
/** `list` = [[value, PL, EN]…] or [[value, name]…]. */
export const pick = (path, name, list, about = '') => `<label class="line${list.some(([, pl, e]) => (e ? L(pl, e) : pl).length > 24) ? ' deep' : ''}"><span><b>${name}</b>${about ? `<small>${about}</small>` : ''}</span><select data-in="lab-pick|${path}" data-key="lab-${path}">${list.map(([id, pl, e]) => `<option value="${code(id)}"${same(id, value(path)) ? ' selected' : ''}>${e ? L(pl, e) : pl}</option>`).join('')}</select></label>`;
/** A number to type; `empty` = what stands in an empty field, which leaves the choice to the program. */
export const amount = (path, name, unit, [min, max, step], about = '', empty = '', scale = 1) => { const v = value(path); return `<label class="line"><span><b>${name}</b>${about ? `<small>${about}</small>` : ''}</span><span class="number"><input type="number" inputmode="decimal" min="${min}" max="${max}" step="${step}" value="${v === null || v === undefined ? '' : Number((v * scale).toFixed(3))}" placeholder="${empty}" data-in="lab-amount|${path}" data-scale="${scale}" ${empty ? 'data-empty="1"' : ''} data-key="lab-${path}">${unit ? `<i>${unit}</i>` : ''}</span></label>`; };

const decode = (text) => { try { return JSON.parse(text); } catch { return text; } };
const clean = (v) => Number(Number(v).toFixed(4));
Object.assign(acts, {
  'lab-set': (a) => {
    const [path, ...rest] = a.split('|'), v = decode(rest.join('|'));
    if (st.fresh && same(v, value(path))) untouch(path); else put(path, v);
    set({});
  },
  'lab-flip': (path) => { put(path, !value(path)); set({}); },
  'lab-fold': (id) => { const { room, open } = openLab(), k = id || room; open[k] = !open[k]; set({}); },
});
inputs['lab-slide'] = (v, e) => { for (const s of document.querySelectorAll(`[data-shown="${e.dataset.path}"]`)) s.textContent = num(v, 2); };
changes['lab-slide'] = (v, e) => { put(e.dataset.path, clean(Number(v) / Number(e.dataset.scale))); set({}); };
changes['lab-pick'] = (v, e) => { put(e.dataset.in.split('|')[1], decode(v)); set({}); };
changes['lab-amount'] = (v, e) => {
  const path = e.dataset.in.split('|')[1], n = Number(String(v).replace(',', '.'));
  if (v === '' && e.dataset.empty) put(path, null);
  else if (v !== '' && Number.isFinite(n)) put(path, clean(Math.min(Number(e.max), Math.max(Number(e.min), n)) / Number(e.dataset.scale)));
  set({});
};

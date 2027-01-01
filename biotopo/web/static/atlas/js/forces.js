/** The forces before anything is built: what the AI found in the description, for the user to approve, change or add to. */
import { L, acts, changes, en, esc, inputs, num, say, set, st, toast } from './core.js';
import { put as wait, value } from './settings.js';
import { create, stopPlanning } from './program.js';
import { home } from './start.js';
import { icon } from './icons.js';
import { aboutKg, added, changed, sourceWord, unitWord } from '/static/js/plan_forces.js';

const G = 9.81;
export const newtons = (q) => q.value * (q.times || 1) * (q.unit === 'N' ? 1 : q.unit === 'kg/m2' ? G * (q.area_m2 || 1) : q.unit === 'kPa' ? 1000 : G);
/** A load on every square metre says little: the whole of it, in kilograms on this surface. */
export function wholeWeight(q) {
  if (q.unit !== 'kg/m2' || !q.area_m2) return '';
  const kg = q.value * q.area_m2;
  return L(`Razem ok. ${num(kg, kg < 10 ? 1 : 0)} kg na ${num(q.area_m2, 2)} m².`, `About ${num(kg, kg < 10 ? 1 : 0)} kg in all, on ${num(q.area_m2, 2)} m².`);
}
const arrow = (q, top) => {
  const k = 0.35 + 0.65 * Math.sqrt(newtons(q) / top), w = 7 * k, h = 46 * k + 8, turn = { up: 180, side: -90, any_side: -90 }[q.direction] || 0;
  const one = `<path d="M${30 - w / 2} ${30 - h / 2}h${w}v${h * 0.52}h${w * 0.95}L30 ${30 + h / 2}L${30 - w * 1.45} ${30 - h / 2 + h * 0.52}h${w * 0.95}z" transform="rotate(${turn} 30 30)"/>`;
  return `<svg class="force-arrow" viewBox="0 0 60 60" aria-hidden="true">${one}</svg>`;
};

/** Rows of the list; the same on the first screen of forces and in the card beside the body. */
export function forceRows(items) {
  const top = Math.max(...items.map(newtons), 1);
  return `<ul class="forces">${items.map((q) => {
    const off = q.on === false, name = say(q.label), notes = [wholeWeight(q), q.unit === 'N' ? aboutKg(q.value * (q.times || 1), en()).replace(/^./, (c) => c.toUpperCase()) + '.' : '', say(q.why), q.instead ? L('Zamiast pozostałych ciężarów, nie razem z nimi.', 'Instead of the other weights, not together with them.') : ''].filter((t) => t && t !== '.');
    return `<li class="${off ? 'off' : ''}">${arrow(q, top)}<div><b>${esc(name)}</b><p class="quiet">${notes.map(esc).join(' ')} <em>${esc(sourceWord(q.source, en()))}</em></p></div>
      <label class="amount">${(q.times || 1) > 1 ? `${q.times} × ` : ''}<input type="number" min="0" step="any" inputmode="decimal" data-in="force|${esc(q.id)}" data-id="${esc(q.id)}" data-key="force-${esc(q.id)}" value="${esc(q.value)}" ${off ? 'disabled' : ''} aria-label="${esc(name)}"><span>${esc(unitWord(q.unit))}</span></label>
      <button class="switch" role="switch" aria-checked="${!off}" data-act="force-on|${esc(q.id)}" aria-label="${L('Uwzględnij', 'Include')}: ${esc(name)}"></button></li>`;
  }).join('')}</ul>`;
}
export const addRow = () => `<div class="add-force"><input type="text" maxlength="60" data-key="add-name" data-in="add-name" value="${esc(st.addName || '')}" placeholder="${L('Co jeszcze? np. dziecko na brzegu', 'What else? e.g. a child on the edge')}" aria-label="${L('Nazwa siły', 'Name of the force')}"><input type="number" min="0" step="any" inputmode="decimal" data-key="add-value" data-in="add-value" data-enter="force-add" value="${esc(st.addValue || '')}" placeholder="${L('ile', 'how much')}" aria-label="${L('Wartość', 'Value')}"><select data-in="add-unit" data-key="add-unit" aria-label="${L('Rodzaj', 'Kind')}"><option value="kg"${st.addUnit === 'N' ? '' : ' selected'}>${L('kg w dół', 'kg down')}</option><option value="N"${st.addUnit === 'N' ? ' selected' : ''}>${L('N z boku', 'N from the side')}</option></select><button class="second" data-act="force-add">${icon('more')}${L('Dodaj', 'Add')}</button></div>`;

const items = () => (st.forces ? st.forces.items : st.fresh ? st.fresh.items : st.view === 'lab' ? value('@forces') : st.sizing?.items) || [];
const put = (list) => { if (st.forces) st.forces.items = list; else if (st.fresh) st.fresh.items = list; else if (st.view === 'lab') wait('@forces', list); else if (st.sizing) st.sizing.items = list; set({}); };
changes.force = (v, e) => { const x = Number(String(v).replace(',', '.')); if (x >= 0) put(changed(items(), e.dataset.id, { value: x })); };
inputs['add-name'] = (v) => { st.addName = v; };
inputs['add-value'] = (v) => { st.addValue = v; };
changes['add-unit'] = (v) => { st.addUnit = v; };
Object.assign(acts, {
  'force-on': (id) => put(changed(items(), id, { on: items().find((q) => q.id === id)?.on === false })),
  'force-add': () => {
    const v = Number(String(st.addValue || '').replace(',', '.'));
    if (!(v > 0)) { toast(L('Podaj, ile to waży albo jak mocno pcha.', 'Say how much it weighs or how hard it pushes.')); return; }
    const list = added(items(), (st.addName || '').trim(), v, st.addUnit || 'kg');
    Object.assign(st, { addName: '', addValue: '' });
    if (st.lab) st.lab.adding = false;
    put(list);
  },
  build: () => create(),
  'stop-plan': () => { stopPlanning(); acts.edit(); },
  edit: () => { st.asking = false; st.forces = null; if (st.fresh) { set({ view: 'new' }); return; } home(); document.querySelector('.ask textarea')?.focus(); },
});

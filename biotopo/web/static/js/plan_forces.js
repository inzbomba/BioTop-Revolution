/**
 * The forces of a design as a list for people: what the AI proposes, what the user changed, what was really computed.
 *
 * One list for the "AI decisions" card and for MorfoPilot. The rows come from the server (biotopo/plan_forces.py).
 */

const G = 9.81;
const ARROW = { down: '↓', up: '↑', side: '→', any_side: '↔' };
const num = (v, en) => (en ? String(v) : String(v).replace('.', ','));
const word = (w, en) => (w ? (en ? w.en : w.pl) || w.pl || w.en || '' : '');
const digits = (v, n) => Number(Number(v).toPrecision(n));

/** Newtons in the unit everybody knows. */
export function aboutKg(newtons, en = false) {
  const kg = Number(newtons) / G;
  return Number.isFinite(kg) && kg > 0 ? (en ? `about ${digits(kg, 2)} kg` : `ok. ${num(digits(kg, 2), false)} kg`) : '';
}

export const unitWord = (unit) => (unit === 'kg/m2' ? 'kg/m²' : unit);

export function sourceWord(source, en) {
  return { described: en ? 'from your description' : 'z Twojego opisu', assumed: en ? 'assumed by the AI' : 'założenie AI', user: en ? 'your value' : 'Twoja wartość' }[source] || '';
}

/** The push that is 10% of the weight follows the weights of the list; `rule`: its row as the server gave it. */
export function followRule(items) {
  const down = items.filter((q) => q.on !== false && q.direction === 'down');
  if (!down.length || down.some((q) => q.unit !== 'kg')) return items;
  const weight = Math.max(down.filter((q) => !q.instead).reduce((sum, q) => sum + q.value * (q.times || 1), 0), ...down.filter((q) => q.instead).map((q) => q.value));
  return items.map((q) => (q.id === 'side' && q.source === 'assumed' && String(q.why?.pl || '').startsWith('10%') ? { ...q, value: digits(0.1 * weight * G, 2) } : q));
}

/** A change of one row makes its value the user's own. */
export function changed(items, id, change) {
  return followRule(items.map((q) => {
    if (q.id !== id) return q;
    const own = 'value' in change ? { source: 'user', why: { pl: '', en: '' } } : {};
    return { ...q, ...change, ...own, counted: undefined, state: undefined };
  }));
}

export function added(items, name, value, unit) {
  let n = 1;
  while (items.some((q) => q.id === `U${n}`)) n += 1;
  const label = name || (unit === 'N' ? 'Pchnięcie z boku' : 'Ciężar'), en = name || (unit === 'N' ? 'Push from the side' : 'Weight');
  return followRule([...items, { id: `U${n}`, label: { pl: label, en }, value, unit, times: 1, direction: unit === 'N' ? 'any_side' : 'down', why: { pl: '', en: '' }, source: 'user', on: true }]);
}

/** What the check really had, when it is not the number of the list. */
export function countedWords(row, checked, en) {
  const c = row.counted;
  if (!c || row.on === false) return '';
  const value = `${num(c.value, en)} ${unitWord(c.unit)}`;
  if (row.state === 'missing') return checked ? (en ? 'not computed' : 'nie policzono') : (en ? 'not in the project' : 'nie ma jej w projekcie');
  if (c.only) return en ? `computed only towards ${c.only.join(', ')}` : `policzono tylko w kierunku ${c.only.join(', ')}`;
  if (c.one_way) return en ? 'computed only one way' : 'policzono tylko w jedną stronę';
  if (row.state === 'differs') return checked ? (en ? `computed: ${value}` : `policzono: ${value}`) : (en ? `in the project: ${value}` : `w projekcie: ${value}`);
  if (c.unit !== row.unit) return checked ? (en ? `computed ${value} in total` : `policzono razem ${value}`) : '';
  return checked ? (en ? 'computed' : 'policzono') : '';
}

/** One row as text, for MorfoPilot. */
export function rowText(q, en) {
  const times = (q.times || 1) > 1 ? `${q.times} × ` : '';
  return `${word(q.label, en)}: ${times}${num(q.value, en)} ${unitWord(q.unit)} ${ARROW[q.direction] || ''}`;
}

/** HTML of the list. `view`: {items, extra, checked, say}; `esc` escapes text. */
export function listHtml(view, en, esc, note = '') {
  const items = view.items || [], extra = view.extra || [];
  const rows = items.map((q) => {
    const name = word(q.label, en), why = word(q.why, en), told = countedWords(q, view.checked, en), off = q.on === false;
    return `<li class="pf-row${off ? ' is-off' : ''}" data-force="${esc(q.id)}">
      <label class="pf-name"><input type="checkbox"${off ? '' : ' checked'} aria-label="${esc(`${en ? 'Include' : 'Uwzględnij'}: ${name}`)}" /> <span>${esc(name)}</span></label>
      <span class="pf-value">${(q.times || 1) > 1 ? `${q.times} × ` : ''}<input type="number" min="0" step="any" value="${esc(q.value)}"${off ? ' disabled' : ''} aria-label="${esc(name)}" /> ${esc(unitWord(q.unit))} <span aria-hidden="true">${ARROW[q.direction] || ''}</span></span>
      <span class="pf-tag pf-${esc(q.source)}">${esc(sourceWord(q.source, en))}</span>
      <small>${[why, q.unit === 'N' && !/\bkg\b/.test(why) ? aboutKg(q.value, en) : '', q.instead ? (en ? 'Instead of the other weights, not together with them' : 'Zamiast pozostałych ciężarów, nie razem z nimi') : ''].filter(Boolean).map(esc).join(' • ')}${told ? ` <em class="pf-${esc(q.state)}">${esc(told)}</em>` : ''}</small>
    </li>`;
  }).join('');
  const also = (list, head, cls = '') => (list.length ? `<div class="pf-extra${cls}">${head}: ${list.map((q) => esc(rowText(q, en))).join(', ')}</div>` : '');
  const more = also(extra.filter((q) => q.acts !== false), view.checked ? (en ? 'Also computed' : 'Policzono też') : (en ? 'Also in the project' : 'W projekcie jest też'))
    + also(extra.filter((q) => q.acts === false), en ? 'In the project, but not computed in any load case' : 'W projekcie, ale nie policzono w żadnym przypadku', ' pf-warn');
  const say = !items.length && view.say ? `<div class="pf-say">${esc(word(view.say, en))}</div>` : '';
  return `<div class="pf-title">${en ? 'Forces' : 'Siły'}</div>${note ? `<div class="pf-say">${esc(note)}</div>` : ''}${say}${rows ? `<ul>${rows}</ul>` : ''}${more}
    <div class="pf-add"><input type="text" id="pfName" maxlength="60" placeholder="${en ? 'What else? e.g. a child on the edge' : 'Co jeszcze? np. dziecko na brzegu'}" aria-label="${en ? 'Name of the force' : 'Nazwa siły'}" />
      <input type="number" id="pfValue" min="0" step="any" placeholder="${en ? 'how much' : 'ile'}" aria-label="${en ? 'Value' : 'Wartość'}" />
      <select id="pfUnit" aria-label="${en ? 'Kind' : 'Rodzaj'}"><option value="kg">${en ? 'kg down' : 'kg w dół'}</option><option value="N">${en ? 'N from the side' : 'N z boku'}</option></select>
      <button type="button" class="btn btn-sm" id="pfAdd">${en ? '+ Add' : '+ Dodaj'}</button></div>`;
}

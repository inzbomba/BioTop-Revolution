/** Does it hold? The one verdict of the program and its notes, word for word as on the full screen (status_texts.js, notices.py). */
import { L, acts, en, esc, inputs, num, say, st } from './core.js';
import { post } from './api.js';
import { check, fixNote, hasBody, known, strengthen } from './program.js';
import { plainNote } from './names.js';
import { icon } from './icons.js';
import { aboutKg } from '/static/js/plan_forces.js';
import { factorText, finalVerdict, plainCases, strengthStatus, verdictTone } from '/static/js/status_texts.js';
import { time } from './work.js';

const SAID_ELSEWHERE = ['deflection_over_limit', 'strength_not_checked'];      // the verdict itself says it
export const notes = () => (st.program?.notices || []).filter((n) => n?.pl && n?.en && !SAID_ELSEWHERE.includes(n.code));

/** {tone: ok | bad | warn, title, text, holds: also with a condition, condition}: the same source as the badge of the full screen. */
export function verdict() {
  const sm = st.program.solver_meta || {}, fc = sm.final_check, v = finalVerdict(sm), tone = verdictTone(v);
  if (fc?.stopped && v?.status === 'incomplete') return { tone: 'warn', title: L('Kontrola przerwana', 'The check was stopped'), text: L('Nie wiadomo, czy wytrzyma. Policz jeszcze raz.', 'It is not known whether it holds. Calculate again.'), stopped: true };      // what was ready before is not the result
  if (v) return { tone, title: en() ? v.label_en : v.label_pl, text: known(plainCases(en() ? v.en : v.pl, en())), call: v.call?.options, known: true, holds: v.status === 'pass', condition: v.condition || '' };
  if (fc?.error) return { tone: 'warn', title: L('Kontrola się nie udała', 'The check failed'), text: (en() ? fc.verdict?.en || fc.error_en : fc.verdict?.pl) || fc.error };
  const s = strengthStatus(sm, { target: st.program.spec.optimizer?.target_safety_factor ?? 2, hasBody: hasBody() }, en());
  return { tone: 'warn', title: s.badge, text: s.advice.replace(/\s*[^.]*:\s*$/, '') };
}
/** {whole, spot}: the margins that the verdict speaks of; with the layers of a print they come from another rule. */
export function margins(fc) {
  const o = fc.strength_criterion === 'tsai_wu' && !fc.orthotropic?.error ? fc.orthotropic : null, first = o?.exact?.sf_tsai_wu_max_excl ?? o?.sf_tsai_wu_max_excl ?? fc.exact?.sf_max_excl ?? fc.sf_max_excl;
  return { whole: o?.exact?.sf_tsai_wu_p98 ?? o?.sf_tsai_wu_p98 ?? fc.exact?.sf_p98 ?? fc.sf_p98, spot: Number.isFinite(fc.spot?.factor) && fc.spot.factor < first ? fc.spot.factor : first, layers: Boolean(o) };
}
export const toneIcon = (tone) => `<i class="tone ${tone}">${icon({ ok: 'yes', bad: 'no' }[tone] || 'unknown')}</i>`;

function noteHtml(n) {
  const a = n.fix?.ask, ask = a ? `<label class="ask-value">${esc(say(a))}: <input type="number" min="0" step="any" inputmode="decimal" data-key="ask-${esc(n.code)}" data-in="ask" data-code="${esc(n.code)}" value="${esc(st.asks?.[n.code] ?? a.value)}"> ${esc(a.unit)}${a.unit === 'N' ? ` <span>${aboutKg(st.asks?.[n.code] ?? a.value, en())}</span>` : ''}</label>` : '';
  const act = (o, skip) => (o && (o.patch || skip) ? `<button class="second" data-act="fix|${esc(n.code)}|${skip ? 1 : ''}">${esc(say(o))}</button>` : '');
  return `<li class="${n.level === 'info' ? '' : 'loud'}"><p>${esc(known(plainNote(en() ? n.en : n.pl, en())))}</p>${ask}${n.fix || n.skip ? `<div class="row">${act(n.fix, false)}${act(n.skip, true)}</div>` : ''}</li>`;
}

/** The program can correct a body of rods and plates by itself; a body from a file or grown straight from forces has none. */
export const canStrengthen = () => { const s = st.program.spec; return !s.external_body && s.optimizer?.method !== 'force_form' && (s.strokes || []).some((q) => q.kind === 'spine' || q.kind === 'plate'); };
function roundsHtml(r) {
  if (!r?.rounds?.length) return '';
  const rows = r.rounds.slice(1).map((q) => `<li class="${q.kept ? '' : 'loud'}"><p>${esc(known(say(q.said)))}</p></li>`).join('');
  return `<p>${esc(known(say(r.said)))}</p>${rows ? `<details class="notes"><summary>${L(`Co zmieniono (${r.rounds.length - 1})`, `What was changed (${r.rounds.length - 1})`)}</summary><ul>${rows}</ul></details>` : ''}`;
}

export function verdictCard() {
  const v = verdict(), sm = st.program.solver_meta || {}, fc = sm.final_check, list = notes(), loud = list.filter((n) => n.level !== 'info').length;
  const finer = Number(v.call?.h_mm) > 0, target = Number(fc?.target_safety_factor ?? sm.target_safety_factor ?? 2);
  return `<header class="verdict">${toneIcon(v.tone)}<h2>${esc(v.title)}</h2></header><p>${esc(v.text)}</p>
    ${v.known ? `<dl class="numbers"><div><dt>${L('Zapas', 'Margin')}</dt><dd>${factorText(margins(fc).whole, en())}×</dd><small>${L(`wymagany ${num(target, 1)}×`, `required ${num(target, 1)}×`)}</small></div></dl>` : `<p class="quiet">${st.estimate ? L(`Policzenie potrwa ok. ${time(st.estimate)}.`, `Calculating will take about ${time(st.estimate)}.`) : ''}</p>`}
    ${v.call?.buckling === 'exact' ? `<button class="second" data-act="check|exact">${L('Policz wyboczenie dokładnie', 'Calculate buckling exactly')}</button>` : ''}${finer ? `<button class="second" data-act="check|${Number(v.call.h_mm)}">${L('Policz na gęstszej siatce', 'Calculate on a finer grid')}</button>` : ''}
    ${v.known && v.holds && canStrengthen() && margins(fc).spot >= 3 * target ? `<button class="second" data-act="strengthen">${L('Odchudź części z dużym nadmiarem', 'Slim the parts with much to spare')}</button>` : ''}${v.known && !v.holds && canStrengthen() ? `<button class="main" data-act="strengthen">${L('Wzmocnij najsłabsze miejsca', 'Strengthen the weakest places')}</button><p class="quiet">${L('Program sam pogrubi słabe części, odchudzi te z dużym nadmiarem i policzy znowu, najwyżej 5 razy. Zostaje najlepsza bryła.', 'The program makes weak parts thicker, slims those with much to spare and computes again, at most 5 times. The best body stays.')}</p>` : ''}
    ${roundsHtml(sm.rounds)}
    ${v.known ? '' : `<button class="main" data-act="check|">${L('Policz', 'Calculate')}</button>`}
    ${list.length ? `<details class="notes" ${loud || st.notesOpen ? 'open' : ''}><summary>${L(`Uwagi programu (${list.length})`, `Program notes (${list.length})`)}</summary><ul>${list.map(noteHtml).join('')}</ul></details>` : ''}
    ${v.known ? `<button class="link" data-act="check|">${icon('calculate')}${L('Policz jeszcze raz', 'Calculate again')}</button>` : ''}`;
}

/** How long the check of this body would take; asked once for every body. */
export async function estimate(redraw) {
  const mark = st.program.stl_url;
  if (st.program.solver_meta?.final_check || st.estimated === mark) return;
  st.estimated = mark;
  st.estimate = null;
  const r = await post('/api/final_check', { estimate_only: true, buckling: 'concept' }).catch(() => null), s = r?.estimate?.total_s ?? r?.estimate?.time_s;
  if (Number(s) > 0) { st.estimate = Number(s); redraw(); }
}

inputs.ask = (v, e) => { st.asks = { ...st.asks, [e.dataset.code]: v }; const kg = e.parentElement.querySelector('span'); if (kg) kg.textContent = aboutKg(v, en()); };
Object.assign(acts, {
  strengthen: () => strengthen(),
  check: (how) => check(how === 'exact' ? { buckling: 'exact' } : Number(how) > 0 ? { h_mm: Number(how) } : {}),
  fix: (v) => {
    const [code, skip] = v.split('|'), n = notes().find((q) => q.code === code), own = st.asks?.[code];
    return fixNote({ code, skip: Boolean(skip), value: !skip && n.fix?.ask ? Number(own ?? n.fix.ask.value) : null }, say(skip ? n.skip : n.fix));
  },
});

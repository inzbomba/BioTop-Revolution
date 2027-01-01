/**
 * MorfoPilot: one thing worth doing now, said shortly, with buttons that do it. It speaks only from what the program knows: its verdict, its notes, what is set.
 * One can write to it too: simple commands work without an AI (commands.js, then /api/ai/assistant/command), with a connected AI it answers questions as well.
 */
import { L, acts, en, esc, inputs, num, phone, say, set, st, toast } from './core.js';
import { get, post } from './api.js';
import { ai, checking, designer, known } from './program.js';
import { flairNow } from './imagination.js';
import { plainNote } from './names.js';
import { openLab, put, value } from './settings.js';
import { canStrengthen, margins, notes, verdict } from './verdict.js';
import { crumbled } from './body.js';
import { obeySimple } from './commands.js';
import { icon } from './icons.js';

const button = (act, text) => [act, text];
/** [what it says, its buttons]; the first that fits is said. */
function now() {
  if (st.fresh) {
    if (!st.prompt.trim()) return [L('Napisz jednym zdaniem, co to ma być. Resztę możesz zostawić.', 'Write in one sentence what it is to be. The rest can stay as it is.'), []];
    if (!st.fresh.items.length) return [L('Siły AI znajdzie w opisie i pokaże Ci do sprawdzenia, zanim zacznie budować.', 'The AI finds the forces in the description and shows them to you before it starts to build.'), []];
    return [L('Siły już są, więc po „Stwórz” AI od razu projektuje.', 'The forces are there, so after “Create” the AI designs at once.'), []];
  }
  const file = Boolean(st.program.spec.external_body), v = verdict(), fc = st.program.solver_meta?.final_check, m = v.known && fc && !fc.error ? margins(fc) : null, need = Number(fc?.target_safety_factor ?? 2), list = notes(), bold = flairNow() >= 0.71;
  const change = (pl, e) => button(`change|${L(pl, e)}`, L(pl, e)), other = button('say-tab|variants', L('Inna droga', 'Another way')), mould = file ? [] : [change('Gładziej', 'Smoother'), other];
  if (crumbled()) return [L('bryła się wykruszyła: ta budowa jest dla niej za drobna.', 'the body has crumbled: this build is too fine for it.'), [button('smooth', L('Zbuduj gładko', 'Build it smooth')), other]];
  if (checking()) return [L('sprawdzam, czy wytrzyma. Możesz już oglądać albo napisać, co zmienić: wtedy przerwę tę kontrolę.', 'I am checking whether it holds. You can look round already, or say what to change: then I stop this check.'), []];
  if (!v.known) return [L('nie wiem jeszcze, czy to wytrzyma.', 'I do not know yet whether it holds.'), [button('lab-check', L('Policz', 'Calculate')), ...mould]];
  if (v.condition === 'feet_fixed') return [L('wytrzyma, gdy przykręcisz stopy albo połączysz je ściągiem. Gdy tylko stoi, stopy mogą się rozjechać.', 'it holds once the feet are bolted down or joined with a tie. When it only stands, they can spread.'), [button('card|verdict', L('Dlaczego', 'Why')), ...mould]];
  if (!v.holds && canStrengthen()) return [`${m && m.spot < need ? L(`najsłabsze miejsce ma zapas ${num(m.spot, 1)}, trzeba ${num(need, 1)}.`, `the weakest place has a margin of ${num(m.spot, 1)}, ${num(need, 1)} is needed.`) : L('kontrola ma zastrzeżenia.', 'the check has objections.')}${bold ? ` ${L('Forma została taka, jak ją narysowano.', 'The form stays as it was drawn.')}` : ''}`, [button('strengthen', L('Wzmocnij', 'Strengthen')), button('card|verdict', L('Dlaczego', 'Why'))]];
  const loud = list.find((n) => n.level !== 'info' && n.fix?.patch && !n.fix.ask);
  if (loud) return [short(plainNote(en() ? loud.en : loud.pl, en())), [button(`fix|${loud.code}|`, esc(say(loud.fix))), button('card|verdict', L('Wszystkie uwagi', 'All the notes'))]];
  if (st.program.spec.bionic.design_scope === 'print_3d' && st.program.bed_fit?.fits_on_bed === false && !(st.program.split_report?.parts?.length > 1)) return [L('nie mieści się na stole drukarki.', 'it does not fit the bed of the printer.'), [button('room|print', L('Podziel na części', 'Divide into parts')), ...mould]];
  if (m && canStrengthen() && m.spot >= 3 * need) return [L(`nawet najsłabsze miejsce jest ${num(m.spot / need, m.spot / need < 10 ? 1 : 0)} razy mocniejsze, niż trzeba.`, `even the weakest place is ${num(m.spot / need, m.spot / need < 10 ? 1 : 0)} times stronger than needed.`), [button('strengthen', L('Odchudź', 'Slim it')), ...mould]];
  return [m ? L(`wytrzyma, najsłabsze miejsce ma zapas ${num(m.spot, 1)}.`, `it holds, the weakest place has a margin of ${num(m.spot, 1)}.`) : esc(v.title), file ? [] : [change('Lżej', 'Lighter'), ...mould]];
}
const short = (t) => { const s = known(t).replace(/(\w)_(?=\w)/g, '$1 ').split(/(?<=[.!?])\s/)[0]; return esc(s.length > 150 ? `${s.slice(0, 147)}…` : s); };

export function pilot() {
  const lab = openLab(), said = lab.pilot, [text, list] = now(), hint = phone() ? L('Zapytaj o wynik albo o drobną zmianę', 'Ask about the result or a small change') : L('np. „gdzie pęknie?”', 'e.g. “where will it break?”');
  if (st.fresh) return `<p class="advice" aria-live="polite">${text}</p>`;             // one field is enough before there is a body to talk about
  const line = said?.busy ? L('myślę…', 'thinking…') : said?.text ? esc(said.text) : text;
  return `<div class="pilot" aria-live="polite"><p><b title="MorfoPilot">${L('Pomocnik', 'Helper')}:</b> <span>${line}</span>${said?.text && !said.busy ? `<button class="round tiny" data-act="pilot-quiet" aria-label="${L('Zamknij odpowiedź', 'Close the answer')}">${icon('close')}</button>` : ''}</p>
    <div class="chips">${said?.text || !list.length ? '' : list.map(([act, t]) => `<button data-act="${esc(act)}">${t}</button>`).join('')}</div>
    <div class="to-helper"><p>${st.program.spec.external_body ? L('Zapytaj o wynik albo poproś o drobną zmianę.', 'Ask about the result, or for a small change.') : L('Zapytaj o wynik albo poproś o drobną zmianę ustawień. Kształt przerabia „Zmień” u góry.', 'Ask about the result, or for a small change of the settings. “Change” above works on the shape.')}</p><label class="ask-pilot"><input type="text" data-in="pilot" data-key="pilot" data-enter="pilot-send" value="${esc(st.pilotAsk || '')}" placeholder="${hint}" aria-label="${L('Pytanie do pomocnika', 'A question to the helper')}"><button class="round tiny" data-act="pilot-send" aria-label="${L('Wyślij', 'Send')}">${icon('next')}</button></label></div></div>`;
}

// ---------------------------------------------------------------- what it was asked
/** A name from its answer -> the setting it means; the forces have a list of their own. */
function pathOf(key) {
  const flat = { optimizer_method: 'optimizer.method', optimizer_methods_mix: 'optimizer.methods_mix', material: 'material' }[key];
  if (flat) return flat;
  const s = st.program.spec;
  return ['bionic', 'optimizer', 'loads'].map((part) => (key in (s[part] || {}) ? `${part}.${key}` : null)).find(Boolean) || null;
}
const FORCES = ['force_n', 'live_load_mass_kg'];
function obey(r) {
  const left = [], p = r.params || {};
  for (const [k, v] of Object.entries(p)) {
    if (k === 'bionic_flair') { acts.flair(v); continue; }
    if (k === 'bounding_box_mm' && st.fresh) { st.fresh.size = v.map((q) => q / 10); put('bounding_box_mm', v); continue; }
    const path = pathOf(k);
    if (FORCES.includes(k) || k === 'bounding_box_mm') left.push(k); else if (path && v !== null) put(path, v);
  }
  const DO = {
    set_camera: (a) => acts.camera({ iso: 'angle', front: 'front', side: 'side', top: 'top' }[a.view] || 'angle'), toggle_xray: () => acts.look('xray'), toggle_half_cutaway: () => acts.look('cut'), toggle_ct_scan: () => { acts.look('cut'); acts['cut-play'](); },
    toggle_wolff: () => acts.mode('forces'), toggle_growth_timeline: () => acts.look('growth'), toggle_cinema: () => acts.cinema(), toggle_showcase: () => acts.cinema(), record_video: () => acts.room('view'), run_genetic: () => acts.evolve(), open_variants: () => acts['say-tab']('variants'),
    open_specimen_report: () => window.open('/api/specimen_report', '_blank', 'noopener'), save_project: () => acts.save(''), run_stage: () => acts['lab-check'](), export_download: (a) => acts.file(a.format),
  };
  if (!st.fresh) for (const a of r.actions || []) DO[a.type]?.(a);
  if (r.design_prompt) { if (st.fresh) st.prompt = r.design_prompt; else st.change = r.design_prompt; }
  return left.length ? ` ${L('Siły i wymiary zmienisz w panelu po lewej.', 'Forces and sizes are changed in the panel on the left.')}` : '';
}
/** Grok answers through a folder: its answer is asked for until it comes. */
async function waitFor(r) {
  let q = r;
  for (let i = 0; q.pending && i < 90; i += 1) { await new Promise((ok) => setTimeout(ok, 2000)); q = await get(`/api/ai/assistant/poll/${encodeURIComponent(r.request_id)}?lang=${st.lang}`); }
  return q;
}
inputs.pilot = (v) => { st.pilotAsk = v; };
Object.assign(acts, {
  'pilot-quiet': () => { openLab().pilot = null; set({}); },
  'pilot-send': async () => {
    const text = (st.pilotAsk || '').trim(), lab = openLab(), engine = ai(), d = designer();
    if (!text || lab.pilot?.busy) return;
    const did = obeySimple(text);
    if (did) { lab.pilot = { text: `${L('Zrobione', 'Done')}: ${did.join(', ')}.` }; st.pilotAsk = ''; set({}); return; }
    lab.pilot = { busy: true };
    set({});
    try {
      const v = st.fresh ? null : verdict(), r = await post('/api/ai/assistant/command', { text, lang: st.lang, provider: engine ? d.provider : 'heuristic_assistant', model: engine ? d.model_name : null, allow_llm_fallback: Boolean(engine), description: st.prompt || '',
        current_params: Object.fromEntries(['bio_pattern', 'construction_mode', 'volume_fraction', 'cortical_shell_mm', 'trabecular_porosity', 'bionic_flair'].map((k) => [k, value(`bionic.${k}`)]).filter(([, q]) => q !== null && q !== undefined)), current_diagnostics: v ? { verdict: v.title, text: v.text } : {} }).then(waitFor);
      const more = obey(r), told = r.used === 'local_studio_parser:no_match' ? L('Tego bez podłączonego AI nie zrozumiem. Umiem proste polecenia, np. „pokaż linie sił”, „drewno”, „śmiałość 80%”, „zapas 3”.', 'Without a connected AI I do not understand this. I know simple commands, e.g. “show the force lines”, “wood”, “boldness 80%”, “margin 3”.') : String(r.reply || '').replace(/[*_`#]+/g, '').trim() || L('Zrobione.', 'Done.');
      lab.pilot = { text: told + more };
      st.pilotAsk = '';
    } catch (e) { lab.pilot = null; toast(e.message, 8000); }
    set({});
  },
});

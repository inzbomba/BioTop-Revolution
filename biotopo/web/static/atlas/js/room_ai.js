/** Studio, who makes it: which AI, what matters to you, a critic, and a loop that corrects the body round after round. */
import { L, acts, changes, esc, inputs, modelScale, num, recall, remember, say, set, st, toast, weight } from './core.js';
import { get, post } from './api.js';
import { ai, aiKey, aiName, aiTime, change, designer, effort, effortByItself, keepAiTime, listed, modelNow, modelsOf, projectName, providers, shownRound, take, work } from './program.js';
import { pictureOf, showRound } from './rounds.js';
import { openChat } from './chat.js';
import { group, line, note, openLab, slider, value, STORES, flip } from './settings.js';
import { flairNow } from './imagination.js';
import { icon } from './icons.js';
import { time } from './work.js';

// ---------------------------------------------------------------- what matters to the user: goes with every command to the AI, saved with the project
const GOALS = [['daylight', 'Dużo światła', 'Plenty of light'], ['water_snow_runoff', 'Woda i śnieg spływają', 'Water and snow run off'], ['easy_cleaning', 'Łatwo wyczyścić', 'Easy to clean'], ['simple_smooth', 'Prosta i gładka', 'Simple and smooth'], ['low_material', 'Mało materiału', 'Little material']];
export const goals = () => st.goals ?? st.program?.spec?.design_priorities ?? [];
export const goalChips = () => `<div class="chips goals">${GOALS.map(([id, pl, e]) => `<button data-act="goal|${id}" aria-pressed="${goals().includes(id)}">${L(pl, e)}</button>`).join('')}</div>`;

STORES.loop = () => ({ rounds: 3, all: true, own: true });
const o = (k) => value(`loop.${k}`);
/** Something of this department at work: {what, since}. It does not touch the project on the screen, so the Studio stays open. */
const busy = () => openLab().making;
const clock = (text) => `<p class="working" aria-live="polite"><i class="pulse"></i>${text} <span data-clock="${busy()?.since || Date.now()}"></span></p>`;
async function making(what, request) {
  const lab = openLab();
  if (lab.making || st.busy) return null;
  lab.making = { what, since: Date.now() };
  const body = st.program.stl_url;
  set({});
  try { const r = await request(); return what === 'critic' && st.program.stl_url !== body ? null : r; } catch (e) { toast(e.message, 9000); return null; } finally { lab.making = null; set({}); }
}

// ---------------------------------------------------------------- the critic and the loop
/** Who judges is remembered like who creates: `st.critic` = "provider|model", null = the AI that creates. When it is not connected any more, the one that creates judges too. */
st.critic ??= recall('critic') || null;
st.criticEffort ??= recall('criticEffort') || null;
/** Until the critic has a time of his own: what the user chose for the one who creates, otherwise long. */
const criticByItself = () => st.effort || 'high';
const criticEffort = () => st.criticEffort || criticByItself();
const chosenCritic = () => { const [id, model] = String(st.critic || '').split('|'), p = providers().find((q) => q.id === id && q.available); return p && (p.models || []).some((m) => m.id === model) ? { critic_provider: id, critic_model: model } : null; };
const howLong = (name, now) => `<select data-in="${name}" data-key="${name}" aria-label="${L('Jak długo myśli krytyk', 'How long the critic thinks')}">${[['', `${LONG()[criticByItself()]} (${L('dobrane', 'chosen')})`], ...Object.entries(LONG())].map(([id, t]) => `<option value="${id}"${id === now ? ' selected' : ''}>${t}</option>`).join('')}</select>`;
/** Which model corrects the body as a critic, and how long it thinks: next to who creates, in one place. */
function criticPick() {
  const now = chosenCritic(), mine = ai(), own = listed(mine, modelNow(mine))?.label.split(' (')[0];
  const groups = providers().filter((p) => p.available).map((p) => [p, modelsOf(p).filter((m) => m.vision !== false)]).filter(([, l]) => l.length);
  const judge = now ? providers().find((p) => p.id === now.critic_provider)?.models.find((m) => m.id === now.critic_model) : listed(mine, modelNow(mine));
  return `<label class="line deep"><span><b>${L('Kto ocenia', 'Who judges')}</b><small>${L('Ogląda bryłę i podaje poprawki. Inny model widzi to, czego nie widzi autor.', 'It looks at the body and gives corrections. Another model sees what the author does not.')}</small></span><select data-in="critic-who" data-key="critic-who"><option value="">${L('to samo AI', 'the same AI')}${own ? ` (${esc(own)})` : ''}</option>${groups.map(([p, l]) => `<optgroup label="${esc(aiName(p.id))}">${l.map((m) => `<option value="${esc(`${p.id}|${m.id}`)}"${now?.critic_provider === p.id && now.critic_model === m.id ? ' selected' : ''}>${esc(m.label.split(' (')[0])}</option>`).join('')}</optgroup>`).join('')}</select></label>
    <label class="line deep"><span><b>${L('Jak długo myśli krytyk', 'How long the critic thinks')}</b><small>${L('Osobno od tego, kto tworzy.', 'Apart from the one who creates.')}</small></span>${judge?.supports_effort === false ? `<small>${L('ten model sam decyduje', 'this model decides itself')}</small>` : howLong('critic-effort', st.criticEffort || '')}</label>`;
}
/** What each correction would do, and which cannot be done: asked of the program, which knows the parts. */
async function askFixes() {
  const lab = openLab(), q = lab.critique, list = q?.critic?.fixes || [], body = st.program.stl_url;
  if (!list.length) return;
  const r = await post('/api/ai/mend', { fixes: list, try_only: true, seen: body }).catch(() => null);
  if (openLab().critique === q && st.program.stl_url === body) { q.rows = r?.rows || null; set({}); }
}
const fixList = (r) => { const list = r.critic?.fixes || [], rows = r.rows; if (!list.length) return '';
  if (!rows) return `<p class="working" aria-live="polite"><i class="pulse"></i>${L('Sprawdzam, które poprawki da się wykonać.', 'Checking which corrections can be done.')}</p>`;
  const able = rows.filter((q) => q.possible);
  return `<p><b>${L('Poprawki, które program zrobi sam', 'Corrections the program can make itself')}</b></p><ul class="plainlist fixes">${rows.map((q) => `<li>${esc(say(q))}${q.possible && q.why ? `<small>${esc(q.why)}</small>` : ''}${q.possible ? ` <button class="second" data-act="mend|${q.n}" aria-label="${esc(L(`Wykonaj: ${q.pl}`, `Do it: ${q.en}`))}">${L('Wykonaj', 'Do it')}</button>` : ''}</li>`).join('')}</ul>${able.length > 1 ? `<button class="main" data-act="mend|all">${L(`Wykonaj wszystkie (${able.length})`, `Do all of them (${able.length})`)}</button>` : ''}`; };
function critic() {
  if (!ai()) return note(L('Krytyk potrzebuje podłączonego AI. W zwykłym czacie możesz poprosić o ocenę: dołącz tam zdjęcie bryły.', 'The critic needs a connected AI. In an ordinary chat you can ask for an opinion: attach a picture of the body there.'));
  const r = openLab().critique, q = r?.critic, list = (title, l) => (l?.length ? `<p><b>${title}</b></p><ul class="plainlist">${l.slice(0, 5).map((t) => `<li>${esc(t)}</li>`).join('')}</ul>` : '');
  return `${busy()?.what === 'critic' ? clock(L('Krytyk ogląda bryłę z czterech stron.', 'The critic looks at the body from four sides.')) : `<button class="second" data-act="critic">${icon('lab-view')}${L('Poproś o ocenę', 'Ask for an opinion')}</button>`}
    ${q ? `<div class="opinion"><p class="score"><b>${num(q.score_0_10 ?? 0, 1)}</b> ${L('na 10', 'out of 10')}. ${q.approved ? L('Krytyk nie ma większych zastrzeżeń.', 'The critic has no major objections.') : L('Krytyk widzi, co poprawić.', 'The critic sees what to correct.')}</p>${list(L('Dobrze', 'Good'), (q.strengths || []).slice(0, 3))}${list(L('Do poprawy', 'To correct'), q.defects)}${q.redraw ? `<p><b>${L('Krytyk radzi narysować od nowa', 'The critic advises to draw it anew')}</b> ${esc(q.redraw)}</p><button class="second" data-act="critic-redraw">${L('Narysuj od nowa', 'Draw it anew')}</button>` : ''}${fixList(r)}${r.warning ? `<p class="warn">${esc(r.warning)}</p>` : ''}${fixes() && !q.fixes?.length && !q.redraw ? `<button class="main" data-act="critic-fix">${L('Popraw według tej oceny', 'Correct it by this opinion')}</button>` : ''}</div>` : ''}`;
}
const fixes = () => { const q = openLab().critique?.critic; return String(q?.fix_instructions || q?.concrete_fix_instructions || (q?.defects || []).join('; ') || '').trim(); };

/** What stands under the field when the thing is to be developed further: how many rounds, and in the middle of them a pause, a hint and the end. */
function loop() {
  const j = openLab().job, running = j?.status === 'running';
  if (running) return `<p class="working" aria-live="polite"><i class="pulse"></i><span>${j.paused ? L('Wstrzymane. Możesz dać wskazówkę.', 'Paused. You can give a hint.') : esc(stepText(j))}</span></p>
    <div class="row"><input type="text" data-in="loop-hint" data-key="loop-hint" data-enter="loop-hint" value="${esc(st.loopHint || '')}" placeholder="${L('Wskazówka w trakcie, np. korzenie niżej', 'A hint on the way, e.g. lower roots')}" aria-label="${L('Wskazówka dla AI', 'A hint for the AI')}"><button class="second" data-act="loop-hint">${L('Podpowiedz', 'Give the hint')}</button>${j.paused ? `<button class="second" data-act="loop-order|resume">${icon('play')}${L('Dalej', 'Go on')}</button>` : `<button class="second" data-act="loop-order|pause">${L('Pauza', 'Pause')}</button>`}<button class="second" data-act="loop-order|cancel">${icon('close')}${L('Zakończ', 'Stop')}</button></div>`;
  const over = j ? `<p class="quiet">${j.status === 'completed' && j.kept_yours ? yours() : j.status === 'completed' ? L(`Gotowe. Najwyżej oceniona była runda ${j.best_iteration}. Możesz wrócić do każdej.`, `Done. Round ${j.best_iteration} was judged best. You can go back to any of them.`) : j.status === 'interrupted' ? L('Program zatrzymał się w trakcie. Te rundy ocalały, możesz wrócić do każdej.', 'The program stopped on the way. These rounds survived, you can go back to any of them.') : j.status === 'failed' ? `<span class="warn">${esc(j.error || L('Pętla się nie udała.', 'The loop failed.'))}</span>` : L('Zakończone na Twoje życzenie. Zostaje najlepsza dotąd bryła.', 'Stopped as you asked. The best body so far stays.')}</p>` : '';
  return `<div class="rails">${line('loop.rounds', L('Ile rund', 'How many rounds'), [1, 8, 1], '')}</div>${over}${flip('loop.all', L('Zawsze wszystkie rundy', 'Always all the rounds'), L('Wyłączone: koniec, gdy krytyk jest zadowolony.', 'Off: it ends when the critic is satisfied.'))}`;
}
const rounds = (j) => (j.history?.length ? `<ol class="rounds">${j.history.map((h) => { const s = h.critic?.score_0_10 ?? h.score_0_10 ?? h.score; return `<li${h.iteration === j.best_iteration ? ' class="best"' : ''}>${h.preview_url ? `<a href="${esc(h.preview_url)}" target="_blank" rel="noopener"><img src="${esc(h.preview_url)}" alt="" loading="lazy"></a>` : ''}<span><b>${L('Runda', 'Round')} ${h.iteration}</b>${Number.isFinite(s) ? `<small>${num(s, 1)} ${L('na 10', 'out of 10')}</small>` : ''}</span></li>`; }).join('')}</ol>` : '');
/** What the loop does now, in plain words and both languages; its own words are for engineers. */
const DOES = [[/wykonuje program/i, 'program wykonuje poprawki krytyka', 'the program makes the corrections of the critic'], [/Architekt/i, 'AI planuje całość', 'the AI plans the whole'], [/Konstruktor|Silnik heurystyczny/i, 'AI rysuje następną formę', 'the AI draws the next form'], [/Symulacja/i, 'program liczy siły i buduje bryłę', 'the program calculates the forces and builds the body'], [/Krytyk/i, 'krytyk ogląda bryłę z czterech stron', 'the critic looks at the body from four sides'], [/wskazówk/i, 'AI bierze Twoją wskazówkę', 'the AI takes your hint'], [/Korekta|naprawa/i, 'AI poprawia błędy w projekcie', 'the AI mends errors in the design'], [/Finaliz/i, 'wykańczam najlepszą bryłę', 'finishing the best body'], [/Sprawdzam/i, 'sprawdzam, czy wytrzyma', 'checking whether it holds']];
const stepText = (j) => { const q = DOES.find(([r]) => r.test(j.step || '')); return L(`Runda ${Math.max(1, j.current_iter || 1)} z ${j.max_iterations}`, `Round ${Math.max(1, j.current_iter || 1)} of ${j.max_iterations}`) + (q ? `: ${L(q[1], q[2])}.` : '.'); };

/** One line for the main screen: how long it thinks and who judges, so that nobody has to look for it. */
export const howItWorks = () => { const now = chosenCritic(), judge = now && providers().find((p) => p.id === now.critic_provider)?.models.find((m) => m.id === now.critic_model); return `${L('Myśli', 'Thinks')} ${LONG()[effort()]}, ${L('ocenia', 'judged by')} ${judge ? esc(judge.label.split(' (')[0]) : L('ten sam model', 'the same model')}`; };
const LONG = () => ({ low: L('krótko', 'briefly'), medium: L('średnio', 'medium'), high: L('długo', 'long') });
/** How long the AI thinks, who judges and how long the critic thinks: right under the list of who creates (drawer.js). */
export const aiWork = () => ai() ? group('all', L('Jak AI pracuje', 'How the AI works'), `<label class="line deep"><span><b>${L('Jak długo myśli', 'How long it thinks')}</b><small>${L('Dłużej: lepsze pomysły, wolniejsza odpowiedź. Program wybiera długo przy śmiałej formie.', 'Longer: better ideas, a slower answer. The program picks long for a bold form.')}</small></span><select data-in="effort" data-key="effort">${[['', `${LONG()[effortByItself()]} (${L('dobrane', 'chosen')})`], ...Object.entries(LONG())].map(([id, t]) => `<option value="${id}"${id === (st.effort || '') ? ' selected' : ''}>${t}</option>`).join('')}</select></label>${thinkingTime()}${criticPick()}`) : '';
/** What matters to the user: goes with every command, whoever creates. */
export const aiWishes = () => group('alive', L('Na czym Ci zależy', 'What matters to you'), `${goalChips()}${note(L('Zaznaczone idą do AI z każdym poleceniem. Kształt dobiera AI.', 'What is marked goes to the AI with every command. The AI chooses the shape.'))}`);
export { critic, loop, rounds, effort, goalChips as chipsOfGoals };

// ---------------------------------------------------------------- what the buttons do
inputs['loop-wish'] = (v) => { st.loopWish = v; };
inputs['loop-hint'] = (v) => { st.loopHint = v; };
changes['critic-who'] = (v) => { st.critic = v || null; remember({ critic: st.critic }); set({}); };
changes['critic-effort'] = (v) => { st.criticEffort = v || null; remember({ criticEffort: st.criticEffort }); set({}); };
changes.effort = (v) => { st.effort = v || null; remember(); set({}); };
/** What was measured on this computer with this AI and this time of thinking; nothing measured, nothing said. */
function thinkingTime() {
  const row = [['create', 'nowa rzecz', 'a new thing'], ['change', 'zmiana', 'a change'], ['round', 'runda', 'a round']].map(([k, pl, e]) => [aiTime(k), L(pl, e)]).filter(([t]) => t);
  return row.length ? `<p class="quiet" data-thinking>${L('Ostatnio na tym komputerze', 'Lately on this computer')}: ${row.map(([t, w]) => `${w} ${L('ok.', 'about')} ${time(t)}`).join(', ')}.</p>` : '';
}
const order = async (what, body) => { const j = openLab().job; try { Object.assign(j, await post(`/api/ai/job/${encodeURIComponent(j.job_id)}/${what}`, body || {})); set({}); return true; } catch (e) { toast(e.message, 8000); return false; } };
/** One sentence for a project changed by the user in the middle of a loop. */
const yours = () => L('Zmieniłeś projekt w trakcie, więc została Twoja wersja. Rundy czekają na pasku, możesz wrócić do każdej.', 'You changed the project meanwhile, so your version stayed. The rounds wait in the strip, you can go back to any of them.');
/** Follows the loop until it ends; the body on the screen is the best one so far. */
/** What the critic said about the last round has not been done yet: when that round is the one on the screen, its corrections wait as buttons in “Opinion”. */
function lastWord(j) {
  const h = (j.history || []).at(-1);
  if (j.status !== 'completed' || !h?.fixes?.length || h.iteration !== j.best_iteration) return;
  openLab().critique = { critic: { score_0_10: h.score_0_10, approved: h.approved, strengths: h.strengths, defects: h.defects, fixes: h.fixes, redraw: h.redraw } };
  askFixes();
}
async function follow() {
  const lab = openLab(), id = lab.job.job_id;
  const key = aiKey('round');
  let seen = 0, told = false, timed = (lab.job.history || []).length;
  while (lab.job?.job_id === id && lab.job.status === 'running') {
    await new Promise((r) => setTimeout(r, 2000));
    const j = await get(`/api/ai/job/${encodeURIComponent(id)}`).catch(() => null);
    if (!j) continue;                                               // lost.js says what happened and ends this when the program has started anew
    lab.job = j;
    for (const h of (j.history || []).slice(timed)) keepAiTime('round', h.elapsed_sec, key);
    timed = Math.max(timed, (j.history || []).length);
    const rounds = (j.history || []).filter((h) => h.has_body);
    if (j.kept_yours) {                                              // the body of the user stands on the scene and no round covers it
      seen = rounds.length;
      if (!told) { told = true; toast(yours(), 9000); }
      if (lab.round) { lab.round = null; if (st.guest) await take(null, { keep: true }).catch(() => {}); Object.assign(openLab(), { job: j, round: null }); }
    }
    if (rounds.length > seen) { seen = rounds.length; await showRound(rounds.at(-1).iteration); if (j.status !== 'running' && rounds.at(-1).iteration !== j.best_iteration) await new Promise((r) => setTimeout(r, 2500)); }          // also the last one is seen, before the best comes back
    if (j.status !== 'running' && !j.kept_yours) { shownRound(); lab.round = j.best_iteration; await take(null, { keep: true, grow: true }).catch(() => {}); openLab().job = j; openLab().round = j.best_iteration; if (j.best_iteration) pictureOf(j.best_iteration); lastWord(j); }
    if (st.view === 'lab' && !st.busy) set({});
  }
}
export const followLoop = follow;
Object.assign(acts, {
  goal: (id) => { const l = goals(); st.goals = l.includes(id) ? l.filter((g) => g !== id) : [...l, id]; set({}); },
  'lab-chat': () => openChat('change', ''),
  critic: async () => { const p = ai(), r = await making('critic', () => post('/api/ai/critique', { prompt: st.program.spec.description || projectName(), ...(chosenCritic() || { critic_provider: p.id, critic_model: designer().model_name }), effort: criticEffort(), design_preferences: { priorities: goals() } })); if (r) { openLab().critique = r; set({}); askFixes(); } },
  'critic-redraw': () => { const words = openLab().critique?.critic?.redraw; if (words) change(words).then((r) => { if (r) { openLab().critique = null; set({}); } }); },
  mend: async (n) => {
    const lab = openLab(), was = lab.critique, list = was?.critic?.fixes || [], rows = was?.rows || [];
    const now = rows.filter((q) => q.possible && (n === 'all' || q.n === Number(n))).map((q) => q.n);
    if (!now.length) return;
    const r = await work('rebuild', () => post('/api/ai/mend', { fixes: now.map((i) => list[i]), seen: st.program.stl_url }), { title: n === 'all' ? L('Poprawki krytyka', 'Corrections of the critic') : say(rows.find((q) => q.n === now[0])) }).catch(() => null);
    if (!r) return;
    toast([say(r.mended?.said), ...(r.mended?.skipped || []).map((q) => `${say(q)}.`)].join(' '), 9000);
    const left = list.filter((_q, i) => !now.includes(i));
    openLab().critique = left.length ? { ...was, rows: null, critic: { ...was.critic, fixes: left } } : null;                     // the rest still waits, and the program looks at it again on the new body
    set({});
    askFixes();
  },
  'critic-fix': () => { const words = fixes(); change(words).then((r) => { if (r) { openLab().critique = null; set({}); } }); },
  'loop-start': async () => {
    const bold = flairNow() >= 0.71, wish = (st.change || st.loopWish || '').trim() || L('Rozwijaj tę formę dalej.', 'Develop this form further.'), d = designer();
    try { openLab().job = await post('/api/ai/start_job', { prompt: bold ? `${wish} ${L('Forma prowadzi: możesz ją śmiało zmienić, nie prostuj jej.', 'The form leads: change it boldly, do not straighten it.')}` : wish, provider: d.provider, model_name: d.model_name, effort: effort(), refine: true, max_iterations: o('rounds'), force_full_iterations: o('all'), ...(chosenCritic() || {}), critic_effort: criticEffort(), design_preferences: { priorities: goals(), preserve_character: true, bionic_flair: flairNow() } }); } catch (e) { toast(e.message, 9000); return; }
    set({});
    follow();
  },
  'loop-order': async (what) => { await order(what); if (what === 'resume') set({}); },
  'loop-hint': async () => { const t = (st.loopHint || '').trim(); if (!t) return; if (!await order('steer', { instruction: t, resume: true })) return; if (st.loopHint.trim() === t) st.loopHint = ''; toast(L('AI weźmie to pod uwagę w następnej rundzie.', 'The AI takes it into account in the next round.')); set({}); },
  'loop-best': () => work('rebuild', async () => { await post(`/api/ai/job/${encodeURIComponent(openLab().job.job_id)}/restore_best`); return post('/api/pipeline/run', { stop_at_stage: 4, strict: false, include_full_state: true, provider_label: 'Atlas' }); }, { title: L('Wracam do najlepszej rundy', 'Going back to the best round') }).catch(() => {}),
});

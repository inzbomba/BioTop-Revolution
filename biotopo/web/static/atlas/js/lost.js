/** The program does not answer: says so in plain words, waits for it and, when it is back, offers what it had kept on the disk. */
import { L, acts, esc, num, quoted, recall, remember, say, set, st, toast, view } from './core.js';
import { get, watchLine } from './api.js';
import { icon } from './icons.js';
import { openLab } from './settings.js';
import { change, create, showBody, shownRound } from './program.js';

const AFTER = 6000;                                                // silence shorter than this is a phone waking up, not a stopped program
let since = 0, probing = false;
const answered = (j) => recall('rounds-seen') === j.job_id;         // the user has already said what to do with them
const rounds = (j) => (j?.history || []).filter((h) => h.has_body);

/** Which run of the program answers; the loop that another run left unfinished. */
async function kept() { const r = await get('/api/atlas/rounds/kept').catch(() => null); if (r) st.boot ||= r.boot; return r; }
export async function firstLookForRounds() { const r = await kept(); if (r?.job?.status === 'interrupted' && rounds(r.job).length && !answered(r.job) && !st.program?.active_operation) set({ saved: r.job }); }

/** Every answer and every silence of the program comes here (api.js). */
watchLine((heard) => {
  if (st.closed) return;
  if (heard) { if (!st.gone) since = 0; return; }
  since ||= Date.now();
  if (!probing) probe();
});
async function probe() {
  probing = true;
  while (since) {
    await new Promise((r) => setTimeout(r, 1500));
    const r = await kept();
    if (r) { await back(r); break; }
    if (!st.gone && Date.now() - since > AFTER) set({ gone: { job: openLab().job?.status === 'running' ? openLab().job : null, busy: Boolean(st.busy) } });
  }
  probing = false;
}
/** The program answers again: either the same one, and nothing was lost, or a new one. */
async function back(r) {
  const was = st.gone, same = r.boot === st.boot;
  since = 0;
  if (same) { if (was) { set({ gone: null }); toast(L('Program znowu odpowiada. Nic nie przepadło.', 'The program answers again. Nothing was lost.')); } return; }
  st.boot = r.boot;
  const lab = openLab(), job = r.job?.status === 'interrupted' && rounds(r.job).length ? r.job : null;
  if (lab.job?.status === 'running') lab.job = null;               // whoever follows it stops
  st.program = await get('/api/state').catch(() => st.program);
  set({ gone: null, saved: job });
  if (!job) toast(L('Program uruchomił się od nowa. Niezapisana praca przepadła, zapisane projekty są w menu.', 'The program has started anew. Unsaved work is lost, saved projects are in the menu.'), 9000);
}

const list = (j) => rounds(j).map((h) => num(h.iteration)).join(', ');
function gone() {
  const { job } = st.gone, n = rounds(job).length;
  return `<div class="shade"></div><section class="lost sheet" role="alertdialog" aria-labelledby="lost-title"><h2 id="lost-title">${icon('unknown', 'big')}${L('Program się zatrzymał', 'The program has stopped')}</h2>
    <p>${L('BioTop nie odpowiada od kilku sekund. Mógł się zamknąć, na przykład z braku pamięci.', 'BioTop has not answered for several seconds. It may have closed, for example for lack of memory.')}</p>
    <p>${job ? n ? L(`Zapisane na dysku: ${n === 1 ? 'runda' : 'rundy'} ${list(job)}. Runda, która się liczyła, przepadła.`, `Kept on the disk: round${n > 1 ? 's' : ''} ${list(job)}. The round that was being calculated is lost.`) : L('Żadna runda jeszcze się nie skończyła, więc nie ma czego odzyskać.', 'No round had ended yet, so there is nothing to recover.') : L('Zapisane projekty są bezpieczne. To, co właśnie się liczyło, trzeba będzie powtórzyć.', 'Saved projects are safe. What was being calculated will have to be repeated.')}</p>
    <p><b>${L('Uruchom BioTop jego ikoną. Ta strona połączy się sama.', 'Start BioTop with its icon. This page will connect by itself.')}</b></p>
    <p class="working" aria-live="polite"><i class="pulse"></i><span>${L('Czekam na program.', 'Waiting for the program.')}</span></p></section>`;
}
function saved() {
  const j = st.saved, n = rounds(j).length;
  return `<div class="shade"></div><section class="lost sheet" role="dialog" aria-labelledby="lost-title"><h2 id="lost-title">${icon('save', 'big')}${L('Mam rundy sprzed przerwania', 'The rounds from before the break are here')}</h2>
    <p>${L('Program zatrzymał się, zanim skończył rozwijać formę', 'The program stopped before it had finished developing the form')}${j.project_name ? ` ${quoted(esc(j.project_name.replaceAll('_', ' ')))}` : ''}. ${n === 1 ? L(`Zachowała się runda ${list(j)} z ${j.max_iterations}.`, `Round ${list(j)} of ${j.max_iterations} was kept.`) : L(`Zachowały się rundy ${list(j)} z ${j.max_iterations}.`, `Rounds ${list(j)} of ${j.max_iterations} were kept.`)}</p>
    <div class="row"><button class="main" data-act="rounds-back">${L('Pokaż je', 'Show them')}</button><button class="second" data-act="rounds-leave">${L('Nie teraz', 'Not now')}</button></div></section>`;
}
/** The AI gave no design, or the body could not be built: the message waits for the user, who may have gone for a coffee. */
function failed() {
  const f = st.failed, made = f.kind === 'create';
  return `<div class="shade"></div><section class="lost sheet" role="alertdialog" aria-labelledby="lost-title"><h2 id="lost-title">${icon('unknown', 'big')}${f.cutOff ? L('Dostawca AI przerwał odpowiedź', 'The provider of the AI cut its answer off') : f.silent ? L('AI nie dało projektu', 'The AI gave no design') : made ? L('Nie udało się zbudować bryły', 'The body could not be built') : f.again ? L('Forma nie powstała', 'The form was not made') : L('Nie udało się zmienić bryły', 'The body could not be changed')}</h2>
    <p>${esc(f.cutOff ? L('Zatrzymał ją jego filtr bezpieczeństwa. Przy zwykłych projektach bywa to fałszywy alarm.', 'Its safety filter stopped it. With ordinary designs this can be a false alarm.') : f.why ? say(f.why) : f.said)}</p>
    <p>${made ? L('Twój opis i siły zostały. Nic nie trzeba wpisywać od nowa.', 'Your description and the forces are kept. Nothing has to be written again.') : f.again ? L('Szkic został i czeka.', 'The sketch is still there, waiting.') : L(`Bryła została taka, jaka była. Polecenie: ${quoted(esc(f.words))}.`, `The body stays as it was. The request: ${quoted(esc(f.words))}.`)}</p>
    <div class="row"><button class="main" data-act="failed-again">${L('Spróbuj jeszcze raz', 'Try once more')}</button>${f.cutOff ? `<button class="second" data-act="failed-ai">${L('Zmień AI', 'Change the AI')}</button>` : ''}<button class="second" data-act="failed-close">${L('Zamknij', 'Close')}</button></div></section>`;
}
view(() => (st.gone ? gone() : st.busy ? '' : st.failed ? failed() : st.saved ? saved() : ''));

Object.assign(acts, {
  'failed-close': () => set({ failed: null }),
  'failed-ai': () => { set({ failed: null }); acts.drawer('ai'); },         // the description and the forces wait behind it
  'failed-again': () => {
    const f = st.failed;
    st.failed = null;
    if (f.again) f.again(); else if (f.kind === 'create') { st.forces = f.forces; create(); } else change(f.words).then((r) => { if (r && st.change.trim() === f.words) set({ change: '' }); });
  },
  'rounds-leave': () => { remember({ 'rounds-seen': st.saved.job_id }); set({ saved: null }); },
  /** The best round comes into the Studio as after a loop: checked, with the strip of all the kept ones. */
  'rounds-back': async () => {
    const job = st.saved, best = rounds(job).find((h) => h.iteration === job.best_iteration) || rounds(job).at(-1);
    remember({ 'rounds-seen': job.job_id });
    Object.assign(st, { saved: null, fresh: null, view: 'lab' });
    shownRound();
    Object.assign(openLab(), { job, round: null, say: 'loop' });
    set({});
    await acts.round(best.iteration);
    if (st.guest) await showBody({ keep: true }).catch(() => {});
  },
});

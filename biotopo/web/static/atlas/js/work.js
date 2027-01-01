/** The program at work: which step it is in, how long it takes and how much is left, in plain words. */
import { L, acts, esc, num, quoted, say, st, view } from './core.js';
import { clock, known, stepName, stop } from './program.js';
import { icon, mark } from './icons.js';
import { stageWords } from './stage.js';

export function time(seconds) {
  const s = seconds < 60 ? Math.max(1, Math.round(seconds)) : seconds < 600 ? Math.round(seconds / 10) * 10 : Math.round(seconds / 60) * 60, rest = s % 60;
  return s < 60 ? `${num(s)} s` : `${num(Math.floor(s / 60))} min${rest ? ` ${rest} s` : ''}`;
}

function left() {
  if (st.busy.kind === 'rounds') return st.busy.rounds?.round ? L(`Runda ${st.busy.rounds.round} z najwyżej ${st.busy.rounds.max_rounds}.`, `Round ${st.busy.rounds.round} of at most ${st.busy.rounds.max_rounds}.`) : '';
  const c = clock();
  if (c.left === null) return L('Liczę to na tym komputerze pierwszy raz, więc nie wiem jeszcze, ile zostało.', 'This is the first time on this computer, so I cannot tell yet how much is left.');
  if (c.late) return L('Trwa dłużej niż poprzednio. Liczę dalej.', 'It takes longer than before. Still working.');
  return c.left < 6 ? L('Zaraz koniec.', 'Almost done.') : L(`Zostało ok. ${time(c.left)}, sądząc po poprzednich razach.`, `About ${time(c.left)} left, judging by the previous times.`);
}

/** What the check says about itself, without its sign and the name of the project. */
const detail = (b) => (b.kind === 'rounds' && b.rounds ? known(say({ pl: b.rounds.pl || '', en: b.rounds.en || '' })) : b.step === 'check' || b.step === 'split' ? known(b.said).replace(/^[^\p{L}„“]+/u, '').replace(/^[„“][^”]*”:\s*/, '') : '');

/** Every step can be stopped; what stays after it is said beforehand. */
function button(b) {
  const [word, wait] = b.kind === 'rounds' ? [L('Przerwij rundy', 'Stop the rounds'), L('Kończę. Zostaje najlepsza dotąd bryła.', 'Ending. The best body so far stays.')]
    : b.step === 'check' ? [b.kind === 'check' ? L('Przerwij kontrolę', 'Stop the check') : L('Pomiń kontrolę', 'Skip the check'), L('Kończę kontrolę. Bryła zostaje.', 'Ending the check. The body stays.')]
      : [L('Przerwij', 'Stop'), b.step === 'ai' ? L('Przerywam. Nic się nie zmieni.', 'Stopping. Nothing will change.') : L('Przerywam. Wraca to, co było przedtem.', 'Stopping. What was there before comes back.')];
  return b.stopping ? `<p class="quiet">${wait}</p>` : `<button class="second" data-act="stop">${icon('close')}${word}</button>`;
}

/** The work under way, for the middle of the Studio and for a strip over a body: what happens now, how long, how to stop it. */
export function progress() {
  const b = st.busy, at = Math.max(0, b.steps.indexOf(b.step)), last = b.kind === 'rounds' && b.rounds?.rounds?.length > 1 ? `<p class="said">${esc(known(say(b.rounds.rounds.at(-1).said)))}</p>` : '';
  return `<header><h2>${stepName(b.step, b.kind) || L('Pracuję', 'Working')}</h2><p class="quiet"><span data-left></span></p></header>${b.title ? `<p class="said">${['create', 'change'].includes(b.kind) ? quoted(esc(b.title)) : esc(b.title)}</p>` : ''}
    <ol class="stations">${b.steps.map((s, i) => `<li class="${i < at ? 'done' : i === at ? 'now' : ''}"><i></i><span>${stationName(s)}</span>${i < at && b.took[s] ? `<small>${time(b.took[s])}</small>` : ''}</li>`).join('')}</ol>
    <p class="stage-words" aria-live="polite">${stageWords()}${detail(b) ? ` ${esc(detail(b))}` : ''}</p>${last}<footer><p class="quiet">${L('Trwa już', 'So far')} <span data-clock="${b.since}"></span></p>${button(b)}</footer>`;
}
const stationName = (id) => ({ ai: 'AI', forces: L('drogi sił', 'ways of the forces'), form: L('bryła', 'the body'), check: L('kontrola', 'the check'), split: L('podział', 'dividing'), load: L('plik', 'the file'), sketch: L('szkic', 'the sketch') })[id];

view(() => {
  const b = st.busy;
  if (!b || ['lab', 'new', 'forces'].includes(st.view) || (st.view === 'work' && st.fresh)) return '';           // the Studio shows it in its own place
  if (st.view === 'work') return `<header class="head"><span class="logo">${mark}BioTop</span></header><section class="say sheet busy alone" data-takes="b">${progress()}</section>`;
  const last = b.kind === 'rounds' && b.rounds?.rounds?.length > 1 ? `<p class="said">${esc(known(say(b.rounds.rounds.at(-1).said)))}</p>` : '';
  return `<section class="strip sheet bottom" data-takes="b" aria-live="polite"><div><b>${stepName(b.step, b.kind) || L('Pracuję', 'Working')}</b><p class="quiet"><span data-left></span> ${esc(detail(b))}</p>${b.title && b.kind === 'change' ? `<p class="said">${quoted(esc(b.title))}</p>` : ''}${last}</div>${button(b)}<i class="beads" style="--share:${(b.steps.indexOf(b.step) + 0.6) / b.steps.length}"></i></section>`;
}, () => tick());

function tick() {
  for (const e of document.querySelectorAll('[data-clock]')) if (Number(e.dataset.clock)) e.textContent = time((Date.now() - Number(e.dataset.clock)) / 1000);
  if (st.busy) for (const e of document.querySelectorAll('[data-left]')) e.textContent = left();
}
setInterval(tick, 1000);
acts.stop = () => stop();

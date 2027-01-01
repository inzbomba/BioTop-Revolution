/** The Wordsmith: one field in the middle of the Studio. A new thing begins here, a finished one is changed here; the loop of corrections, the variants, the critic and MorfoPilot stand beside it. */
import { L, $, acts, esc, phone, quoted, say, set, st } from './core.js';
import { ai, aiName, checking, listed, modelNow } from './program.js';
import { forceRows, addRow } from './forces.js';
import { imagination } from './imagination.js';
import { critic, howItWorks, loop } from './room_ai.js';
import { garden } from './garden.js';
import { pilot } from './pilot.js';
import { purpose } from './purpose.js';
import { seeds } from './recipes.js';
import { openLab } from './settings.js';
import { thumbs } from './refs.js';
import { progress } from './work.js';
import { grow } from './start.js';
import { icon } from './icons.js';
import { onSketch, sketchNext } from './sketch.js';

/** Who creates, in a few words, with the way to change it. */
export function creator() {
  const p = ai(), model = p && listed(p, modelNow(p))?.label.split(' (')[0].replace(/^Claude /, '');
  return `<button class="creator" data-act="drawer|ai"><span class="wide">${L('Tworzy', 'Creates')}: </span>${p ? `${model ? `<span class="wide">${esc(aiName(p.id))}, </span>${esc(model)}` : esc(aiName(p.id))}` : L('Twój czat, bez kluczy', 'your chat, no keys')}.${p ? ` <span class="how-it-works">${howItWorks()}.</span>` : ''} <u>${L('Zmień', 'Change')}</u></button>`;
}
const refs = () => `<label class="round file" title="${L('Dodaj zdjęcie albo szkic jako wzór', 'Add a photo or a sketch as a model')}">${icon('photo')}<input type="file" accept="image/*" data-in="ref-file" aria-label="${L('Dodaj zdjęcie albo szkic jako wzór', 'Add a photo or a sketch as a model')}"></label>`;
const field = (name, act, text, hint, button, more = '') => `<div class="words"><textarea rows="${phone() ? 1 : 2}" data-in="${name}" data-key="${name}" data-enter="${act}" placeholder="${hint}" aria-label="${hint}">${esc(text)}</textarea>${more}<button class="main" data-act="${act}">${button}</button></div>`;
const top = (name, more = '') => `<header><h2>${name}</h2>${more}${creator()}</header>`;

function fresh() {
  return `${top(L('Słowotwórca', 'Wordsmith'))}${thumbs()}${st.refs.length && ai()?.supports_vision === false ? `<p class="quiet">${L('To AI nie widzi obrazów, przeczyta tylko opis.', 'This AI cannot see pictures, it reads only the description.')}</p>` : ''}
    ${field('prompt', 'plan', st.prompt, L('Co to ma być? np. krzesło, które wyrosło z jednego pnia', 'What is it to be? e.g. a chair grown from a single trunk'), ai() ? L('Stwórz', 'Create') : L('Dalej: polecenie', 'Next: the command'), refs())}${st.prompt.trim() ? '' : seeds()}<div class="questions">${imagination()}${purpose()}</div>${pilot()}`;
}
/** The forces that were found in the description: to approve, to change, to add to. */
function approve() {
  const f = st.forces;
  if (!f) return `${top(L('Szukam sił', 'Looking for the forces'))}<p class="lead">${quoted(esc(st.prompt))}</p><p class="working" aria-live="polite"><i class="pulse"></i><span>${L('AI czyta opis: co tu naciska, co pcha, na czym to stoi?', 'The AI reads the description: what presses here, what pushes, what does it stand on?')} <span data-clock="${st.asking || Date.now()}"></span></span></p><footer><button class="second" data-act="stop-plan">${icon('close')}${L('Przerwij', 'Stop')}</button></footer>`;
  return `${top(L('To ma unieść', 'It must carry this'))}<div class="scrolls" data-scroll="approve"><p class="lead">${f.items.length ? L('Najpierw siły, potem kształt. Popraw, co się nie zgadza.', 'Forces first, then form. Correct what is not right.') : esc(say(f.say) || L('Nie znam jeszcze sił. Co ma to utrzymać?', 'The forces are not known yet. What should it hold?'))}</p>${f.items.length ? forceRows(f.items) : ''}${addRow()}${f.notes ? `<p class="quiet">${esc(f.notes)}</p>` : ''}</div>
    <footer>${f.chat ? `<button class="second" data-act="chat-back">${icon('back')}${L('Wróć do czatu', 'Back to the chat')}</button>` : `<button class="second" data-act="edit">${icon('back')}${L('Zmień opis', 'Change the description')}</button>`}<button class="main" data-act="build">${L('Zgadza się, buduj', 'That is right, build')}</button></footer>`;
}
const TABS = () => [['words', L('Zmień', 'Change')], ['loop', L('Rozwijaj dalej', 'Develop further')], ['variants', L('Ogród', 'Garden')], ['critic', L('Ocena', 'Opinion')]];
function built() {
  const lab = openLab(), file = Boolean(st.program.spec.external_body), running = lab.job?.status === 'running', tab = file ? 'words' : running ? 'loop' : lab.say || 'words';
  if (onSketch()) return `${sketchNext()}${pilot()}`;
  if (file) return `${top(L('Bryła z pliku', 'A body from a file'))}<p class="quiet">${L('Jej kształt zostaje taki, jaki jest. Pomocnik pomoże ją policzyć i podzielić.', 'Its shape stays as it is. The helper helps to calculate and divide it.')}</p>${pilot()}`;
  const tabs = `<nav class="say-tabs">${TABS().map(([id, t]) => `<button data-act="say-tab|${id}" aria-pressed="${id === tab}" ${running && id !== 'loop' ? 'disabled' : ''}>${t}</button>`).join('')}</nav>`;
  if (tab === 'variants') return `${top(L('Słowotwórca', 'Wordsmith'), tabs)}<div class="scrolls" data-scroll="variants">${garden()}</div>`;
  if (tab === 'critic') return `${top(L('Słowotwórca', 'Wordsmith'), tabs)}<div class="scrolls" data-scroll="critic">${critic()}</div>`;
  if (tab === 'loop') return `${top(L('Słowotwórca', 'Wordsmith'), tabs)}${ai() ? `${running ? '' : field('change', 'loop-start', st.change, L('W którą stronę? Puste: AI samo rozwija formę', 'Which way? Left empty, the AI develops the form itself'), L('Rozwijaj', 'Develop'))}${loop()}${running ? '' : `<div class="questions">${imagination()}</div>`}` : `<p>${L('Do kolejnych rund potrzebne jest podłączone AI. W zwykłym czacie zmieniasz bryłę po jednym poleceniu.', 'More rounds need a connected AI. In an ordinary chat you change the body one command at a time.')}</p><button class="second" data-act="drawer|ai">${icon('key')}${L('Podłącz AI', 'Connect an AI')}</button>`}`;
  return `${top(L('Słowotwórca', 'Wordsmith'), tabs)}${field('change', 'change|', st.change, L('Co zmienić w kształcie? np. lżejsze oparcie, korzenie niżej', 'What to change in the shape? e.g. a lighter back, lower roots'), ai() ? L('Zmień', 'Change') : L('Dalej: polecenie', 'Next: the command'))}<div class="questions">${imagination()}${purpose()}</div>${pilot()}`;
}
export function sayPanel() {
  const works = st.busy && !checking(), body = works ? progress() : st.view === 'forces' ? approve() : st.fresh ? fresh() : built();
  return `<section class="say sheet${works ? ' busy' : ''}" aria-label="${L('Słowotwórca', 'Wordsmith')}">${body}</section>`;
}
export const growFields = () => { for (const t of document.querySelectorAll('.words textarea')) grow(t); };
Object.assign(acts, { 'say-tab': (id) => { openLab().say = id; set({}); if (id === 'loop' || id === 'words') $('[data-key=change]')?.focus({ preventScroll: true }); } });

/**
 * The Studio: which screen of it is open, and the body that follows its settings by itself.
 * The main screen is in studio.js and wordsmith.js, the rarer departments in room_*.js, the controls and the waiting changes in settings.js.
 */
import { L, acts, en, esc, phone, remember, set, st, toast, view } from './core.js';
import { buildTime, checking, materialColor, rebuild, stop } from './program.js';
import { time } from './work.js';
import { SITES } from './chrome.js';
import { GROUPS, people, person, texts } from './people.js';

import { built, group, asRequest, openLab, put, value, waitedNow, waiting, waitingCount } from './settings.js';
import { mouldRoom } from './room_mould.js';
import { figureTag, viewRoom } from './room_view.js';
import { askEstimate } from './room_forces.js';
import { header, result, sideButtons, sides, ways } from './studio.js';
import { growFields, sayPanel } from './wordsmith.js';
import { followProject } from './imagination.js';
import { details, flexLine, LOOKS, modeWords } from './inside.js';
import { openCard } from './body.js';
import { gardenOpen, gardenTags } from './garden.js';
import { strip } from './rounds.js';
import { showForces } from './stage.js';
import { inspiration } from './room_new.js';
import { placePins } from './places.js';
import { cutPins, divide, printRoom, splitWaiting } from './room_print.js';
import { icon } from './icons.js';

let scene, lookedAt = '';
export const useLab = (s) => { scene = s; };


const human = (p) => `<article class="human" id="person-${p.id}">${p.image || `<i>${icon('p-spinodoid', 'big')}</i>`}<div><h4>${esc(p.name)}</h4>${p.years ? `<small>${esc(p.years)}</small>` : ''}<p>${esc(p.text)}</p>${p.pattern ? `<button class="link" data-act="lab-use|${p.pattern}">${icon(`p-${p.pattern}`)}${L('Użyj wzorca', 'Use this pattern')}</button>` : ''}</div></article>`;

/** The rarer departments, each one a sheet on the right; “make” is the main screen (studio.js). */
const ROOMS = {
  print: ['lab-print', () => L('Druk i łączenia', 'Printing and joints'), () => L('Jak to zrobisz i jak złożysz.', 'How you make it and put it together.'), printRoom],
  mould: ['package', () => L('Formy do odlewania', 'Casting moulds'), () => L('Beton, żywica albo piana zamiast plastiku.', 'Concrete, resin or foam instead of plastic.'), mouldRoom],
  view: ['lab-view', () => L('Widok i film', 'View and film'), () => L('Obejrzyj bryłę i pokaż ją innym.', 'Look at the body and show it to others.'), viewRoom],
  idea: ['lab-idea', () => L('Idea', 'Idea'), () => L('Ludzie, prawa natury i teksty, z których to wyrosło.', 'The people, laws of nature and texts it grew from.'), () => `${person(st.why?.who) ? group('why', L('Kto tłumaczy tę bryłę', 'Who explains this body'), human(person(st.why.who))) : ''}${group('people', L('Ludzie i prawa natury', 'People and laws of nature'), `<div class="icons four">${GROUPS.map(([pl, e, pic], i) => `<button data-act="lab-people|${i}" aria-pressed="${openLab().people === i}">${icon(pic, 'big')}<span>${L(pl, e)}</span></button>`).join('')}</div>${people(openLab().people).map(human).join('')}`)}${group('manual', L('Teksty', 'Texts'), `<div class="text-cards">${texts()}</div><div class="row">${['www', 'video'].map((k) => `<a class="link" href="${SITES[k][en() ? 1 : 0][1]}" target="_blank" rel="noopener">${icon(k === 'www' ? 'site' : 'video')}${k === 'www' ? SITES.www[en() ? 1 : 0][0] : `YouTube: ${SITES.video[en() ? 1 : 0][0]}`}</a>`).join('')}</div>`)}`],
};
/** Names of departments from before 1.8, still used by links: where they live now. */
const FORMER = { bionics: ['r', 'words'], forces: ['l', 'words'], ai: [null, 'loop'] };


// ---------------------------------------------------------------- the body follows the settings by itself
const PAUSE = 900, SLOW = 60;                                       // ms of quiet after the last change; seconds from which a build is long
const auto = { timer: 0, seen: '', tried: '' };
const what = () => JSON.stringify(waiting());
/** A body that takes long is not built by itself until the user says so once. */
const undecided = () => st.auto && buildTime() > SLOW && !st.slowOk;
const alone = () => st.auto && !undecided() && st.view === 'lab' && !st.program?.spec.external_body && st.lab?.job?.status !== 'running';
/** Changes that no build has tried yet: they start one by themselves. */
const coming = () => alone() && waitingCount() > 0 && what() !== auto.tried;
/** Runs after every drawing: several quick changes make one build, a new change takes the place of the build under way. */
function follow() {
  if (!coming()) { clearTimeout(auto.timer); auto.seen = ''; return; }
  if (what() === auto.seen) return;
  auto.seen = what();
  clearTimeout(auto.timer);
  auto.timer = setTimeout(go, PAUSE);
}
async function go() {
  auto.seen = '';
  if (!coming()) return;
  if (st.busy) { if (st.busy.auto || checking()) stop({ replaced: true }); auto.timer = setTimeout(go, 300); return; }
  const waited = waitedNow();
  auto.tried = JSON.stringify(waited.patch);
  if (await rebuild(asRequest(waited.patch), L('Buduję z nowymi ustawieniami', 'Building with the new settings'), { auto: true, made: L('nowe ustawienia', 'new settings') })) { built(waited); auto.tried = ''; }
  set({});
}
/** Whether the body follows the settings by itself. */
export function autoSwitch() {
  if (st.program.spec.external_body) return '';
  return `<section class="set auto"><button class="flip" role="switch" aria-checked="${st.auto}" data-act="auto"><i class="switch"></i><span><b>${L('Buduj od razu po zmianie', 'Build right after a change')}</b><small>${st.auto ? L('Kilka szybkich zmian to jedna budowa.', 'Several quick changes make one build.') : L('Teraz budujesz przyciskiem „Zbuduj”.', 'Now you build with the button “Build”.')}</small></span></button></section>`;
}

const buildWord = () => { const n = waitingCount(), s = splitWaiting(); return n && s ? L('Zbuduj i podziel', 'Build and divide') : n ? L('Zbuduj', 'Build') : L('Podziel', 'Divide'); };
/** What waits, and that it builds itself: a narrow band over the field of words. */
function waitingBand() {
  const n = waitingCount() + splitWaiting(), long = buildTime();
  if (st.busy && !checking() || st.fresh || !n || coming()) return '';
  return `<div class="waiting-changes sheet"><p><b>${L(`Zmienione: ${n}.`, `Changed: ${n}.`)}</b> ${!waitingCount() ? L('Zadziałają przy podziale.', 'They work at the next division.') : undecided() ? `${L(`Budowa potrwa ok. ${time(long)}.`, `The build takes about ${time(long)}.`)} <button class="link" data-act="auto-keep">${L('Buduj zawsze od razu', 'Always build at once')}</button>` : L('Na ekranie jest bryła sprzed zmian.', 'The screen shows the body from before the changes.')}</p><button class="second" data-act="lab-drop">${L('Porzuć', 'Drop')}</button><button class="main" data-act="lab-build">${buildWord()}</button></div>`;
}
const looking = () => details() || modeWords();
const missing = (id) => LOOKS().find((l) => l[0] === id)?.[2] || '';

/** The main screen: the same for a new thing, for its forces, for the work and for the finished body. */
view(() => {
  const work = st.view === 'work' && st.fresh, fresh = ['new', 'forces'].includes(st.view) || work;
  if (!st.program || (st.view !== 'lab' && !fresh)) return '';
  const lab = openLab();
  followProject();
  if (st.view === 'lab' && !['make', ...Object.keys(ROOMS)].includes(lab.room)) lab.room = 'make';
  if (!fresh && gardenOpen()) return `${header('make')}${gardenTags()}<div class="middle" data-takes="b">${sayPanel()}</div>`;          // a bed of plants needs the whole width: the settings and the result belong to the body, not to them
  if (fresh || lab.room === 'make') return `${header('make')}${sides()}${st.busy && !checking() ? '' : `${result(waitingCount() > 0)}${ways(looking(), missing)}`}${figureTag()}${!st.fresh && !st.busy && st.layer === 'form' && lab.open.forces ? placePins() : ''}
    <div class="middle" data-takes="b">${st.busy && !checking() ? '' : strip()}${st.fresh ? '' : flexLine()}${waitingBand()}${sideButtons()}${sayPanel()}</div>${st.view === 'lab' ? openCard() : ''}${fresh ? inspiration() : ''}`;
  const [pic, name, about, body] = ROOMS[lab.room];
  return `${header(lab.room)}${figureTag()}${st.busy || st.layer !== 'form' ? '' : lab.room === 'print' ? cutPins() : ''}<div class="middle narrow" data-takes="${phone() ? '' : 'b'}">${st.busy && !checking() ? sayPanel() : `${strip()}${waitingBand()}`}</div>
    <section class="lab sheet ${phone() ? 'bottom' : 'right'}" data-takes="${phone() ? 'b' : 'r'}" data-scroll="lab-${lab.room}"><header>${icon(pic, 'big')}<div><h2>${name()}</h2><p class="quiet">${about()}</p></div></header>${lab.room === 'mould' ? autoSwitch() : ''}${body()}</section>`;
}, () => {
  follow();
  growFields();
  const forces = st.view === 'forces' && !st.busy && st.forces?.items, mark = forces ? JSON.stringify(forces) : '';
  if (forces && mark !== lookedAt) showForces(forces);            // the forces stand on the scene while they are being approved
  lookedAt = mark;
  if (st.view === 'lab' && scene?.models.body?.paint?.(materialColor(value('material')))) scene.touch(3);          // a chosen material shows at once, before the build
});

/** Shows the form again when a department showed something else (parts, stresses, a cut). */
function plainBody() {
  Object.assign(st, { layer: 'form', card: null, tray: false, place: null, menu: false, effects: {}, pointing: null });
  scene.focus(null);
  scene.setEffects({});
  scene.setLayer('form');
}
/** Builds what waits, then divides when a division waits or was asked for. True when the work was done. */
async function build(alsoDivide) {
  if (openLab().job?.status === 'running') { toast(L('Najpierw zakończ pętlę poprawek.', 'First stop the loop of corrections.')); return false; }
  const dividing = alsoDivide || splitWaiting() > 0, waited = waitedNow();
  if (waitingCount()) {
    if (!await rebuild(asRequest(waited.patch), L('Buduję z nowymi ustawieniami', 'Building with the new settings'), { made: L('nowe ustawienia', 'new settings') })) return false;            // what was set stays and can be corrected
    built(waited);
  }
  if (dividing) await divide(); else set({});
  return true;
}

const former = (id) => { const [side, tab] = FORMER[id]; st.side = side; st.lab.say = tab; };
Object.assign(acts, {
  lab: (v) => {
    const open = v !== '0', lab = openLab(), n = waitingCount() + splitWaiting();
    if (open) { lab.room = ROOMS[v] ? v : 'make'; if (FORMER[v]) former(v); }
    if (!open && n) toast(L(`Zmienione ustawienia (${n}) czekają w Studio na zbudowanie.`, `The changed settings (${n}) wait in the Studio to be built.`));
    st.view = open ? 'lab' : 'body';
    plainBody();
    set({});
  },
  room: (id) => {
    if (st.layer !== 'form' || Object.keys(st.effects).length || st.pointing || st.card) plainBody();
    const lab = openLab();
    lab.room = ROOMS[id] ? id : 'make';
    if (FORMER[id]) former(id);
    set({});
    document.querySelector?.(`.tabs [data-act="room|${lab.room}"]`)?.scrollIntoView?.({ inline: 'nearest', block: 'nearest' });
    if (id === 'forces' || id === 'make') askEstimate();
  },
  'lab-people': (i) => { openLab().people = Number(i); set({}); },
  'lab-use': (id) => { put('bionic.bio_pattern', id); set({}); },
  'lab-drop': () => { Object.assign(openLab(), { patch: {}, led: {}, split: {}, refused: null }); st.printer = null; set({}); },
  'lab-build': () => { auto.tried = what(); return build(false); },
  auto: () => { st.auto = !st.auto; auto.tried = ''; remember(); set({}); },
  'auto-keep': () => { st.slowOk = true; set({}); },
  'lab-divide': (substitute) => (waitingCount() ? build(true) : divide(Boolean(substitute))),
  'lab-layer': (k) => { st.layer = k; scene.setLayer(k); set({}); },
  person: (id) => { const p = person(id); acts.lab('idea'); openLab().people = p.group; set({}); document.getElementById(`person-${id}`)?.scrollIntoView({ block: 'center' }); },
  camera: (k) => scene.frame(true, { angle: scene.now.look, top: [0, 1.5], front: [0, 0.05], side: [Math.PI / 2, 0.05], under: [(scene.now.look?.[0] ?? 0.6), -0.75], all: null }[k]),
});

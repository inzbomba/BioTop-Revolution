/** The Atlas starts here: the scene, the state of the program, and the way in (opening, start, or straight to the body). */
import { $, acts, listen, recall, render, set, st, toast, view } from './core.js';
import { binary, get } from './api.js';
import { followOthers, hasBody, onFresh, take, untilIdle, useScene, work } from './program.js';
import { Scene } from './scene.js';
import { GALLERY, home, useGallery } from './start.js';
import './forces.js';
import './work.js';
import './chrome.js';
import './drawer.js';
import { openFresh } from './room_new.js';
import { useCompare } from './compare.js';
import './sketch.js';
import { useBody } from './body.js';
import { resumeChat, useChat } from './chat.js';
import { useInside } from './inside.js';
import { useLab } from './lab.js';
import { useParts } from './parts.js';
import { usePlaces } from './places.js';
import { answerView, firstLook, useAgentView } from './agentview.js';
import { useTake } from './take.js';
import { useStage } from './stage.js';
import { useRounds } from './rounds.js';
import { useGarden } from './garden.js';
import { useFilm } from './room_view.js';
import { useWhy } from './why.js';
import { play, wanted } from './opening.js';
import { startLiving } from './living.js';
import { firstLookForRounds } from './lost.js';
import { lookForEngines } from './connect.js';
import { comeBack } from './crossing.js';

/** The free field for the body: everything with data-takes="l|r|t|b" stands in its way from that side. */
function margins() {
  if (scene.opening || st.cinema || st.filming) return;
  const m = { l: 0, r: 0, t: 0, b: 0 };
  for (const e of document.querySelectorAll('[data-takes]')) {
    const r = e.getBoundingClientRect(), side = e.dataset.takes;
    if (!r.width || !r.height || e.parentElement.closest('.sheet')) continue;             // what scrolls inside a sheet takes nothing beyond it
    if (side === 'l') m.l = Math.max(m.l, r.right + 8);
    if (side === 'r') m.r = Math.max(m.r, innerWidth - r.left + 8);
    if (side === 't') m.t = Math.max(m.t, r.bottom + 6);
    if (side === 'b') m.b = Math.max(m.b, innerHeight - r.top + 14);
  }
  if (st.view === 'body' && st.layer === 'beds') m.t = Math.max(m.t, 62);                      // seen from above a tall body would reach the buttons at the top
  if (m.l + m.r > innerWidth - 120) m.l = m.r = 0;
  if (m.t + m.b > innerHeight - 120) m.t = Math.max(0, innerHeight - 120 - m.b);
  scene.setMargins(m);
}

function pins() {
  const list = [];
  for (const el of document.querySelectorAll('[data-pin-model]')) list.push({ el, model: el.dataset.pinModel });
  for (const el of document.querySelectorAll('[data-pin-part]')) list.push({ el, part: Number(el.dataset.pinPart) });
  for (const el of document.querySelectorAll('[data-pin-at]')) list.push({ el, at: el.dataset.pinAt.split(',').map(Number) });
  for (const el of document.querySelectorAll('[data-pin-bed]')) list.push({ el, bed: Number(el.dataset.pinBed) });
  const here = $('[data-pin-place]'), place = here && st.why?.places.find((q) => q.id === st.place);
  if (place) list.push({ el: here, at: place.at });
  scene.setPins(list);
}

const scene = new Scene($('#scene'));
if (new URLSearchParams(location.search).has('debug')) window.biotopScene = scene;
for (const use of [useScene, useGallery, useBody, useChat, useInside, useLab, useParts, usePlaces, useAgentView, useFilm, useTake, useWhy, useCompare, useStage, useRounds, useGarden]) use(scene);
view(() => '', () => { pins(); requestAnimationFrame(margins); });
acts.repaint = () => scene.background();
acts.opening = async () => { set({ menu: false }); await play(scene); if (st.view === 'body' && scene.models.body) { scene.show('body'); set({}); } else home(); };

async function start() {
  const chat = recall('chat');                                    // the way in clears it
  listen();
  document.documentElement.dataset.theme = st.theme;
  startLiving();
  scene.background();
  const bodies = Promise.all(Object.keys(GALLERY).map(async (k) => scene.add(k, await binary(`/static/atlas/data/${k}.bin`))));
  const program = get('/api/state').then((s) => { st.program = s; }).catch((e) => toast(e.message, 20000)), health = get('/api/health').then((h) => { st.version = h.version_info?.display || h.version; }).catch(() => {});
  if (wanted() && location.hash !== '#body') await play(scene);
  await Promise.all([bodies, program]);
  const where = location.hash === '#body' && st.program ? comeBack() : null;
  if (where === 'new') { scene.empty(); openFresh(); } else if (location.hash === '#body' && st.program && hasBody() && where !== 'start') { set({ view: where || 'body' }); await take(st.program, { grow: true }); set({}); } else { home(); scene.showGallery(st.gallery, true); }
  await Promise.all([health, get('/static/atlas/data/patterns.json').then((p) => { st.patterns = p; }).catch(() => {})]);
  if (st.program && !st.program.active_operation) resumeChat(chat);
  render();
  if (st.program?.active_operation) work('watch', untilIdle, { undoable: false }).catch(() => {});
  onFresh(answerView);
  followOthers();
  firstLook();
  firstLookForRounds();
  lookForEngines();
  let later;
  addEventListener('resize', () => { clearTimeout(later); later = setTimeout(() => { if (st.view === 'start') scene.showGallery(st.gallery, true); render(); }, 150); });
  document.body.dataset.ready = '1';
}
start();

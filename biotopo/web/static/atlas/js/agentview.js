/** The view an agent asks for (POST /api/view, the MCP tool biotopo_show_view): camera, cut and colours of the open window, and a picture of it sent back. */
import { set, st } from './core.js';
import { post } from './api.js';
import { hasBody, showBody } from './program.js';
import { showParts } from './parts.js';

const DONE = 'biotop_view_done', NAMED = { iso: [0.72, -0.92, 0.65], front: [0, -1, 0], side: [1, 0, 0], top: [0, -0.002, 1] };
let scene, last = '', again = 0;
export const useAgentView = (s) => { scene = s; };
/** From the body towards the viewer (mm, z up) to the two angles of the scene. */
const angles = ([x, y, z]) => [Math.atan2(x, -y), Math.asin(z / Math.hypot(x, y, z))];

function effects(v) {
  const e = { ...st.effects };
  if (v.mode) { for (const k of ['stress', 'xray', 'mesh', 'growth']) delete e[k]; if (v.mode === 'stress') e.stress = true; if (v.mode === 'xray') e.xray = true; if (v.mode === 'wireframe') e.mesh = true; }
  if (v.force_lines === true) e.lines = true;
  if (v.force_lines === false) delete e.lines;
  if (v.section === 'off') delete e.cut; else if (v.section) { e.cut = { axis: v.section }; delete e.growth; delete e.xray; }
  return e;
}

async function settle(ms) { const end = performance.now() + ms; do await new Promise((r) => setTimeout(r, 120)); while (!scene.still && performance.now() < end); }

/** A window that has just been opened does not repeat what an agent wanted before; only a picture that nobody has sent yet is still waited for. */
export async function firstLook() {
  const v = st.program?.view_request;
  if (v && !(v.capture && !await fetch(`/api/view/snapshot?id=${v.id}`).then((r) => r.ok).catch(() => true))) last = JSON.stringify(v);
  return answerView();
}

/** Called whenever the state of the program is fresh. Every request is answered once in a window. */
export async function answerView() {
  const v = st.program?.view_request, mark = v ? JSON.stringify(v) : '';
  if (!v || mark === last || !hasBody()) return;
  clearTimeout(again);
  if (st.busy) { again = setTimeout(answerView, 400); return; }     // the window is still watching the work before: ask again, nothing else will
  try { if (sessionStorage.getItem(DONE) === mark) return; } catch { /* a private window */ }
  const here = ['body', 'lab'].includes(st.view);
  if (!here && !v.capture) return;                                 // nobody looks at the body now: it can wait
  last = mark;
  const was = { gallery: scene.gallery, effects: st.effects };
  await showBody();
  if (!here) scene.show('body');
  if (v.exploded !== undefined && here) { st.layer = v.exploded ? 'parts' : 'form'; st.how = 'apart'; if (v.exploded) await showParts(); else scene.setLayer('form'); }
  const e = effects(v);
  scene.setEffects(e);
  if (v.section && v.section !== 'off') { scene.cutting = false; const at = v.section_at ?? 0.5; scene.cutAt = v.section === 'x' ? (scene.side.x > 0 ? 1 - at : at) : v.section === 'y' ? (scene.side.y > 0 ? at : 1 - at) : at; }
  if (v.camera || v.direction || v.zoom) scene.frame(here && !v.capture, v.direction || v.camera ? angles(v.direction || NAMED[v.camera]) : null, v.zoom || 1);
  if (here) { st.effects = e; set({}); }
  await settle(2500);
  if (v.capture && st.program.view_request?.id === v.id) await post('/api/view/snapshot', { id: v.id, image: scene.portrait(v.zoom || 1) }).catch((err) => console.info('Atlas:', err.message));
  if (!here && was.gallery) scene.showGallery(was.gallery, true);
  try { sessionStorage.setItem(DONE, mark); } catch { /* a private window */ }
}

/** The making as a sight: while the program works, the scene shows each of its states as soon as it has one. Forces, then the curves of the design, then the stresses, then the body. */
import { L, num, st } from './core.js';
import { binary, get } from './api.js';
import { Stage } from './stage3d.js';

let scene;
export const useStage = (s) => { scene = s; };
const LONG = 1300;                                                   // ms: shorter work changes the body without a performance

/** Before the design there are only the approved forces: they stand side by side, as large as they are. */
export function showForces(items) {
  const on = items.filter((q) => q.on !== false && q.value > 0);
  if (!on.length || !scene?.setStage || scene.models.body?.group?.visible) return;
  const pull = on.map((q) => q.value * (q.times || 1) * (q.unit === 'N' ? 1 : q.unit === 'kg/m2' ? 9.81 * (q.area_m2 || 1) : q.unit === 'kPa' ? 1000 : 9.81)), top = Math.max(...pull), wide = 150;
  scene.setStage?.(new Stage({ bounding_box_mm: [Math.max(400, on.length * wide), 200, 300] }, on.map((q, i) => {
    const side = ['side', 'any_side'].includes(q.direction), x = (i - (on.length - 1) / 2) * wide;
    return { at: side ? [x + 40, 0, 0] : [x, 0, q.direction === 'up' ? 60 : -40], way: side ? [1, 0, 0] : [0, 0, q.direction === 'up' ? 1 : -1], k: (0.5 + 0.5 * Math.sqrt(pull[i] / top)) * 2.4 };
  }), scene.day));
}

/** Asked every second while something is being built; `arrows(spec)`, `body()` come from program.js. */
export async function follow(b, { arrows, body, quiet }) {
  const live = await get(`/api/atlas/live?have=${b.seenSpec || ''}`).catch(() => null);
  if (!live || st.busy !== b) return;
  if (b.version === undefined) { b.version = live.version; b.bodyWas = live.body; b.fieldWas = live.field; if (b.kind !== 'create') b.seenSpec = live.spec_key; b.formerSpec = live.spec_key; return; }
  if (quiet || Date.now() - b.since < LONG) return;
  if (live.spec && live.spec_key !== b.formerSpec && (live.spec.strokes?.length || live.spec.zones?.length)) {
    b.seenSpec = live.spec_key;
    b.shown = 'curves';
    b.curves = (live.spec.strokes || []).filter((s) => s.kind !== 'cutout').length;
    scene.setStage(new Stage(live.spec, arrows(live.spec), scene.day), true);
    b.field = null;
  }
  if (live.field && live.field !== b.fieldWas && live.field !== b.field && !live.body) {
    b.field = live.field;
    const data = await binary('/api/atlas/live/field').catch(() => null);
    if (!data || st.busy !== b) return;
    if (!scene.staging) { const spec = (await get('/api/atlas/live').catch(() => null))?.spec; if (!spec || st.busy !== b) return; b.curves = spec.strokes?.length || 0; scene.setStage(new Stage(spec, arrows(spec), scene.day), true); }
    scene.staging.setField(data);
    scene.staging.onStep = () => { const e = document.querySelector('[data-stage]'); if (e) e.textContent = words(b); };
    b.shown = 'field';
  }
  if (live.body && live.body !== b.bodyWas && live.body !== b.body) {            // the check still runs, the body is here already
    b.body = live.body;
    await body();
    if (st.busy === b) b.shown = 'body';
  }
}
function words(b) {
  const m = scene?.staging?.moment;
  if (b.shown === 'body') return L('To już ta bryła. Trwa kontrola.', 'This is the body already. The check is under way.');
  if (b.shown === 'field' && m) return m.last ? L('Naprężenia po ostatnim kroku liczenia. Teraz narasta gładka bryła.', 'The stresses after the last step of the calculation. Now the smooth body grows.') : L(`Zapis z liczenia, krok ${num(m.now)} z ${num(m.of)}.`, `A record of the calculation, step ${num(m.now)} of ${num(m.of)}.`);
  if (b.shown === 'curves') return b.curves ? L(`Projekt: ${b.curves} krzywych i płyt. Strzałki to siły.`, `The design: ${b.curves} curves and plates. The arrows are the forces.`) : L('Podpory i siły. Kształt znajdzie samo liczenie.', 'Supports and forces. The calculation finds the shape.');
  return b.step === 'ai' && b.kind === 'create' ? L('Na razie są tylko siły. AI szuka do nich formy.', 'There are only forces so far. The AI looks for a form for them.') : '';
}
export const stageWords = () => (st.busy ? `<span data-stage>${words(st.busy)}</span>` : '');

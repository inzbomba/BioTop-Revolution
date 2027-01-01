/** Gardener's Touch (Dotyk Ogrodnika): direct 1-click organic sculpting at a touched 3D spot without AI. */
import { L, acts, esc, length, modelScale, render, say, set, st, toast } from './core.js';
import { get, post } from './api.js';
import { known, work } from './program.js';
import { openLab } from './settings.js';
import { factorText } from '/static/js/status_texts.js';

let scene = null;
export const useTouch = (s) => { scene = s; };

// ---------------------------------------------------------------- what the program knows about this very body: how many touches can be taken back, and which parts are twins
let about = { body: null, undo: 0, twins: [] }, asking = null;
const here = () => st.program?.stl_url || null;
/** Asked once for every body; another window may have touched or opened something since. */
export async function learn() {
  const body = here();
  if (!body || st.busy || about.body === body || asking === body) return;
  asking = body;
  const got = await get('/api/atlas/touch').catch(() => null);
  asking = null;
  if (got && got.body === here()) { about = got; if (st.card === 'spot' && !st.busy) render(); }
}
export const canUndoTouch = () => about.body === here() && about.undo > 0;
const twinsOf = (name) => (about.body === here() && about.twins.find((g) => g.includes(name))) || [name];

function strokeSizes(s, t) {
  const r0 = Number(s.radius_start || 0);
  const r1 = Number(s.radius_end || r0);
  if (s.kind === 'plate') {
    const th0 = Number(s.thickness_start || s.thickness_end || 2 * r0 * Number(s.flatten_z || 1));
    const th1 = Number(s.thickness_end || s.thickness_start || 2 * r1 * Number(s.flatten_z || 1));
    const w0 = Number(s.width_start || s.width_end || 2 * r0 * Number(s.flatten_y || 1));
    const w1 = Number(s.width_end || s.width_start || 2 * r1 * Number(s.flatten_y || 1));
    const th = (1 - t) * th0 + t * th1;
    const w = (1 - t) * w0 + t * w1;
    return [Math.max(th, 0.1), Math.max(w, th, 0.1)];
  }
  const r = (1 - t) * r0 + t * r1;
  const fy = Number(s.flatten_y || 1);
  const fz = Number(s.flatten_z || 1);
  const th = (s.thickness_start != null || s.thickness_end != null)
    ? (1 - t) * Number(s.thickness_start ?? s.thickness_end) + t * Number(s.thickness_end ?? s.thickness_start)
    : 2 * r * Math.min(fy, fz);
  const w = (s.width_start != null || s.width_end != null)
    ? (1 - t) * Number(s.width_start ?? s.width_end) + t * Number(s.width_end ?? s.width_start)
    : 2 * r * Math.max(fy, fz);
  return [Math.max(th, 0.1), Math.max(w, th, 0.1)];
}

function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
function sub(a, b) { return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]; }
function norm(a) { return Math.hypot(a[0], a[1], a[2]); }
function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }

function cleanPartName(name) {
  if (!name) return '';
  const stripped = String(name)
    .replace(/[_ ](l|p|r|[lpr][a-d]|lewy|lewa|lewe|prawy|prawa|prawe|left|right|\d+|\d*[a-d])$/i, '')
    .replace(/_/g, ' ')
    .trim();
  return known(stripped || name);
}

function placeWord(t) {
  if (t <= 0.3) return L('przy początku', 'near one end');
  if (t >= 0.7) return L('przy końcu', 'near the far end');
  return L('pośrodku', 'in the middle');
}

function distanceToStroke(s, q) {
  if (s.kind === 'shell' && s.shell_data) {
    const g = s.shell_data.grid || {};
    const zMid = s.shell_data.z_mid_mm;
    if (Array.isArray(zMid) && g.h_mm) {
      let best = Infinity;
      const x0 = Number(g.x0_mm || 0);
      const y0 = Number(g.y0_mm || 0);
      const h = Number(g.h_mm);
      for (let i = 0; i < zMid.length; i += 1) {
        const row = zMid[i] || [];
        for (let j = 0; j < row.length; j += 1) {
          const z = row[j];
          if (z == null) continue;
          const d = Math.hypot(x0 + i * h - q[0], y0 + j * h - q[1], Number(z) - q[2]);
          if (d < best) best = d;
        }
      }
      const th = Number(s.shell_data.thickness_mm || 0);
      return [Math.max(0, best - 0.5 * th), 0.5, th, Math.max(th, 10)];
    }
    return [Infinity, 0.5, 0, 10];
  }
  if (s.kind === 'wall' && s.wall_data) {
    const wd = s.wall_data;
    const o = wd.origin_mm || [0, 0, 0];
    const uRaw = wd.u || [1, 0, 0];
    const vRaw = wd.v || [0, 0, 1];
    const ul = norm(uRaw) || 1;
    const vl = norm(vRaw) || 1;
    const u = uRaw.map((c) => c / ul);
    const v = vRaw.map((c) => c / vl);
    const nRaw = cross(u, v);
    const nl = norm(nRaw) || 1;
    const n = nRaw.map((c) => c / nl);
    const off = sub(q, o);
    const th = Number(wd.thickness_mm || 0);
    return [Math.max(0, Math.abs(dot(off, n)) - 0.5 * th), 0.5, th, Math.max(th, 10)];
  }
  const pts = s.points || [];
  if (pts.length < 2) return [Infinity, 0.5, 0, 10];

  let total = 0;
  const lens = [];
  for (let i = 0; i < pts.length - 1; i += 1) {
    const l = norm(sub(pts[i + 1], pts[i]));
    lens.push(l);
    total += l;
  }
  if (total < 1e-6) return [Infinity, 0.5, 0, 10];

  if (s.kind === 'plate') {
    const nRaw = s.plane_normal || [0, 0, 1];
    const nl = norm(nRaw) || 1;
    const n = nRaw.map((c) => c / nl);
    let bestSkin = Infinity;
    let bestT = 0.5;
    let bestTh = 1;
    let bestW = 10;
    let acc = 0;
    for (let i = 0; i < pts.length - 1; i += 1) {
      const segLen = lens[i];
      if (segLen < 1e-6) continue;
      const seg = sub(pts[i + 1], pts[i]);
      const u = Math.max(0, Math.min(1, dot(sub(q, pts[i]), seg) / (segLen * segLen)));
      const t = Math.max(0, Math.min(1, (acc + u * segLen) / total));
      const [th, w] = strokeSizes(s, t);
      const c = [pts[i][0] + u * seg[0], pts[i][1] + u * seg[1], pts[i][2] + u * seg[2]];
      const off = sub(q, c);
      const nOff = Math.abs(dot(off, n));
      const tang = seg.map((v) => v / segLen);
      const lat = cross(n, tang);
      const latL = norm(lat);
      const latOff = latL > 1e-6 ? Math.abs(dot(off, lat.map((v) => v / latL))) : 0;
      const dN = Math.max(0, nOff - 0.5 * th);
      const dLat = Math.max(0, latOff - 0.5 * w);
      const skin = Math.hypot(dN, dLat);
      if (skin < bestSkin) { bestSkin = skin; bestT = t; bestTh = th; bestW = w; }
      acc += segLen;
    }
    return [bestSkin, bestT, bestTh, bestW];
  }

  let bestD = Infinity;
  let bestS = 0;
  let acc = 0;
  for (let i = 0; i < pts.length - 1; i += 1) {
    const segLen = lens[i];
    if (segLen < 1e-6) continue;
    const seg = sub(pts[i + 1], pts[i]);
    const u = Math.max(0, Math.min(1, dot(sub(q, pts[i]), seg) / (segLen * segLen)));
    const d = norm(sub(q, [pts[i][0] + u * seg[0], pts[i][1] + u * seg[1], pts[i][2] + u * seg[2]]));
    if (d < bestD) { bestD = d; bestS = acc + u * segLen; }
    acc += segLen;
  }
  const t = Math.max(0, Math.min(1, bestS / total));
  const [th, w] = strokeSizes(s, t);
  return [Math.max(0, bestD - 0.5 * w), t, th, w];
}

const partsOf = (spec) => (spec?.strokes || []).filter((s) => ['spine', 'plate', 'shell', 'wall'].includes(s.kind) && (s.kind === 'shell' || s.kind === 'wall' || (s.points || []).length > 1));

// ---------------------------------------------------------------- without a pointer: from part to part and along a part
/** One of every set of twins, in the order of the project. */
function stops() {
  const seen = new Set();
  return partsOf(st.program?.spec).filter((s) => ['spine', 'plate'].includes(s.kind) && !seen.has(s.name) && (twinsOf(s.name).forEach((n) => seen.add(n)), true));
}
/** A place on the skin of a part, `t` of the way along it. */
function placeOn(s, t) {
  const p = s.points, k = t * (p.length - 1), i = Math.min(p.length - 2, Math.floor(k)), u = k - i, at = [0, 1, 2].map((c) => p[i][c] + u * (p[i + 1][c] - p[i][c]));
  return scene?.models?.body?.nearest?.(at) || at;
}
const ALONG = [0.5, 0.88, 0.12];
const where = () => { const info = inspectSpot(st.program?.spec, null, st.spot), list = stops(); return { list, i: info.stroke ? list.findIndex((s) => twinsOf(s.name).includes(info.stroke.name)) : -1, info }; };
function go(step) {
  const { list, i } = where();
  if (!list.length) return;
  const next = list[(i < 0 ? 0 : i + step + list.length) % list.length];
  st.along = 0;
  st.spotPart = next.name;
  st.spot = placeOn(next, ALONG[0]);
  set({});
}
function along() {
  const { info } = where(), s = partsOf(st.program?.spec).find((q) => q.name === st.spotPart) || info.stroke;
  if (!s?.points?.length) return;
  st.along = ((st.along || 0) + 1) % ALONG.length;
  st.spot = placeOn(s, ALONG[st.along]);
  set({});
}
/** Opens the card without pointing: at the weakest place, or on the first part. */
function open() {
  if (st.busy || !here()) return;
  if (st.program.spec.external_body) { toast(L('Bryły z pliku nie można rzeźbić dotykiem.', 'A body loaded from a file cannot be sculpted by touch.')); return; }
  const hot = st.program.solver_meta?.final_check?.hotspot_mm, first = stops()[0];
  st.spot = hot?.length === 3 ? scene?.models?.body?.nearest?.(hot) || hot : first ? placeOn(first, 0.5) : null;
  if (!st.spot) { const m = scene?.models?.body; st.spot = m ? m.nearest([m.center.x, m.center.y, m.center.z]) : [0, 0, 0]; }
  st.along = 0;
  st.spotPart = null;
  set({ card: 'spot', spotWords: '' });
  document.querySelector('.touch-box button:not([disabled])')?.focus({ preventScroll: true });
}

/** Fast 0-ms client-side inspection of the touched spot. */
export function inspectSpot(spec, fc, atMm) {
  if (!spec || spec.external_body) {
    return { editable: false, canSoften: false, reason: 'external', stroke: null, twinsCount: 0, t: 0.5, thicknessMm: null, factor: null };
  }
  const parts = partsOf(spec);
  if (!parts.length) {
    return { editable: false, canSoften: true, reason: 'no_strokes', stroke: null, twinsCount: 0, t: 0.5, thicknessMm: null, factor: null };
  }
  if (!atMm || atMm.length !== 3) {
    return { editable: false, canSoften: true, reason: 'too_far', stroke: null, twinsCount: 0, t: 0.5, thicknessMm: null, factor: null };
  }
  let best = null;
  for (const s of parts) {
    const [skin, t, th, w] = distanceToStroke(s, atMm);
    if (!best || skin < best.skin) best = { s, skin, t, th, w };
  }
  if (!best || best.skin > Math.max(18, 0.45 * best.w)) {
    return { editable: false, canSoften: true, reason: 'too_far', stroke: null, twinsCount: 0, t: 0.5, thicknessMm: null, factor: null };
  }
  const twinsCount = twinsOf(best.s.name).length;
  const row = (fc?.parts || []).find((r) => r.part === best.s.name) || null;
  const factor = row && Number.isFinite(Number(row.factor)) ? Number(row.factor) : null;
  return {
    editable: true,
    canSoften: true,
    reason: null,
    stroke: best.s,
    name: cleanPartName(best.s.name),
    t: best.t,
    thicknessMm: best.th || null,
    twinsCount,
    factor,
  };
}

/** HTML block rendered inside `spotCard()` above the preserved text prompt field. */
export function touchBlock() {
  const spec = st.program?.spec;
  const fc = st.program?.solver_meta?.final_check;
  learn();
  const info = inspectSpot(spec, fc, st.spot);
  const undoOk = canUndoTouch();
  const twinsOn = st.touchTwins !== false;
  const k = modelScale();
  const facts = [];
  if (info.editable) {
    facts.push(esc(info.name));
    facts.push(placeWord(info.t));
    if (info.thicknessMm) facts.push(`${length(info.thicknessMm * k)}`);
    if (info.factor != null) {
      facts.push(info.factor >= 50 ? L('zapas ponad 50', 'margin over 50') : L(`zapas ${factorText(info.factor, false)}`, `margin ${factorText(info.factor, true)}`));
    }
  }
  const note = info.editable
    ? ''
    : info.reason === 'external'
      ? `<p class="quiet touch-note">${L('Bryły z pliku nie można rzeźbić dotykiem — jej kształt zostaje taki, jaki wczytałeś.', 'A body loaded from a file cannot be sculpted by touch — its shape stays as loaded.')}</p>`
      : info.reason === 'too_far'
        ? `<p class="quiet touch-note">${L('Ten punkt leży poza pojedynczą gałęzią lub płytą. Możesz złagodzić przejścia całej bryły.', 'This point lies outside a single branch or plate. You can still soften transitions across the whole body.')}</p>`
        : `<p class="quiet touch-note">${L('Ta bryła nie składa się z gałęzi ani płyt do bezpośredniego pogrubiania — możesz złagodzić przejścia.', 'This body is not made of touch-editable branches or plates — you can still soften its transitions.')}</p>`;

  const twinsRow = info.editable && info.twinsCount > 1
    ? `<button class="touch-twins" role="switch" aria-checked="${twinsOn}" data-act="touch-twins"><i></i><span>${L(`Razem z bliźniaczymi (${info.twinsCount})`, `With twin parts (${info.twinsCount})`)}</span></button>`
    : '';

  const n = where().list.length;
  const walk = n ? `<div class="touch-walk" role="group" aria-label="${L('Wybór miejsca bez wskazywania', 'Choosing a place without pointing')}"><button class="round" data-act="touch-go|-1" aria-label="${L('Poprzednia część', 'Previous part')}">‹</button><button class="link" data-act="touch-along">${L('Dalej wzdłuż części', 'Further along the part')}</button><button class="round" data-act="touch-go|1" aria-label="${L('Następna część', 'Next part')}">›</button></div>` : '';
  return `<div class="touch-box">
    ${facts.length ? `<div class="touch-facts">${facts.map((f, i) => (i === 0 ? `<b>${f}</b>` : `<span>${f}</span>`)).join('')}</div>` : ''}
    ${note}
    <div class="touch-actions">
      <button class="main touch-btn" data-act="touch|grow"${info.editable ? '' : ' disabled'}>${L('+ Dołóż tkanki', '+ Grow tissue')}</button>
      <button class="second touch-btn" data-act="touch|slim"${info.editable ? '' : ' disabled'}>${L('− Odchudź tu', '− Slim here')}</button>
      <button class="second touch-btn" data-act="touch|soften"${info.canSoften ? '' : ' disabled'}>${L('Łagodniejsze przejście', 'Softer joint')}</button>
      <button class="second touch-btn touch-undo" data-act="touch-undo"${undoOk ? '' : ' disabled'}>${L('↶ Cofnij dotyk', '↶ Undo touch')}</button>
    </div>
    ${twinsRow}${walk}
  </div>`;
}

function afterTouch(res) {
  const lab = openLab?.();
  if (lab?.patch) delete lab.patch['bionic.joint_blend_mm'];
  about = { ...about, body: null };
  if (st.spot && scene?.models?.body?.nearest) {
    st.spot = scene.models.body.nearest(st.spot);
  }
  st.card = 'spot';
  if (res?.touched) toast(say(res.touched), 5000);
  set({});
}

export async function runTouch(action) {
  if (!st.program?.spec) return null;
  const titleMap = {
    grow: L('Dokładam tkankę', 'Growing tissue'),
    slim: L('Odchudzam część', 'Slimming part'),
    soften: L('Łagodzę przejścia', 'Softening joints'),
  };
  const payload = {
    action,
    at_mm: st.spot ? st.spot.map(Number) : null,
    with_twins: st.touchTwins !== false,
    strength: Number(st.touchStrength || 1),
    seen: here(),
  };
  return work('rebuild', () => post('/api/atlas/touch', payload), {
    title: titleMap[action] || L('Zmieniam bryłę', 'Sculpting body'),
    made: L('Dotyk Ogrodnika', 'Gardener’s Touch'),
  }).then((res) => {
    afterTouch(res);
    return res;
  }).catch(() => null);                                             // `work` has said why
}

export async function undoTouch() {
  if (!canUndoTouch()) return null;
  return work('rebuild', () => post('/api/atlas/touch', {
    action: 'undo',
    seen: here(),
  }), {
    title: L('Cofam dotyk', 'Undoing touch'),
    made: L('Dotyk Ogrodnika', 'Gardener’s Touch'),
  }).then((res) => {
    afterTouch(res);
    return res;
  }).catch(() => null);                                             // `work` has said why
}

Object.assign(acts, {
  'touch-open': open,
  'touch-go': (step) => go(Number(step)),
  'touch-along': along,
  touch: (action) => runTouch(action),
  'touch-undo': () => undoTouch(),
  'touch-twins': () => { st.touchTwins = st.touchTwins === false; set({}); },
});

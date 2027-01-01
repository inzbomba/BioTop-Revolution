/**
 * The ground of every screen: thin membranes that drift slowly, like tissue under a microscope. A layer of its own under the scene, so that moving it never draws the body again.
 * It rests when nobody looks, when the user asked for less motion or switched it off, while the program calculates, and on a computer that finds it hard.
 */
import { L, acts, recall, remember, set, st } from './core.js';

const W = 1920, H = 1080, CELLS = 190, BEAT = 1000 / 12;               // it moves about a pixel a second: twelve pictures are enough
const HARD = 11;                                                     // ms for one picture, from which it stands still for good
const LOOK = { wazka: ['255,255,255', 0.075], wodorost: ['255,255,255', 0.075], rosa: ['38,110,132', 0.13] };
const calm = matchMedia('(prefers-reduced-motion: reduce)');
let canvas, pen, cells = [], near = [], nearAt = -9, last = 0, cost = 0, drawn = 0, weary = false, first = true;

function sow() {                                                     // fewer and larger cells in the middle, where the body stands
  let s = 77;
  const chance = () => (s = (s * 16807) % 2147483647) / 2147483647;
  for (let i = 0; cells.length < CELLS && i < 40000; i += 1) {
    const x = chance() * (W + 400) - 200, y = chance() * (H + 400) - 200, r = Math.min(1, Math.hypot((x - W / 2) / (W * 0.55), (y - H * 0.44) / (H * 0.6)));
    if (chance() < 0.2 + 0.8 * r * r && !cells.some((q) => Math.hypot(q.x - x, q.y - y) < 62 + 60 * (1 - r))) cells.push({ x, y, f: chance() * 6.28, g: chance() * 6.28, w: 0.5 + chance() * 0.6, r: 9 + chance() * 11, s: chance() });
  }
}
/** What is left of a polygon on this side of a line. */
function cut(poly, mx, my, nx, ny) {
  const out = [];
  for (let i = 0; i < poly.length; i += 1) {
    const a = poly[i], b = poly[(i + 1) % poly.length], da = (a[0] - mx) * nx + (a[1] - my) * ny, db = (b[0] - mx) * nx + (b[1] - my) * ny;
    if (da <= 0) out.push(a);
    if (da * db < 0) { const t = da / (da - db); out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]); }
  }
  return out;
}
function draw(t) {
  const [color, power] = LOOK[st.theme] || LOOK.wazka, k = Math.max(canvas.width / W, canvas.height / H), q = cells.map((e) => [e.x + e.r * Math.sin(t * 0.11 * e.w + e.f), e.y + e.r * Math.cos(t * 0.09 * e.w + e.g)]);
  if (t - nearAt > 4 || t < nearAt) { near = q.map((a, i) => q.map((b, j) => [(b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2, j]).filter((r) => r[1] !== i).sort((r, z) => r[0] - z[0]).slice(0, 16).map((r) => r[1])); nearAt = t; }
  pen.setTransform(1, 0, 0, 1, 0, 0);
  pen.clearRect(0, 0, canvas.width, canvas.height);
  pen.setTransform(k, 0, 0, k, (canvas.width - W * k) / 2, (canvas.height - H * k) / 2);
  pen.lineWidth = Math.max(1, 1 / k);
  for (let i = 0; i < q.length; i += 1) {
    const [ex, ey] = q[i], e = cells[i];
    let poly = [[-400, -400], [W + 400, -400], [W + 400, H + 400], [-400, H + 400]];
    for (const j of near[i]) { const dx = q[j][0] - ex, dy = q[j][1] - ey, l = Math.hypot(dx, dy); poly = cut(poly, ex + dx / 2 - (dx / l) * 2.2, ey + dy / 2 - (dy / l) * 2.2, dx, dy); if (poly.length < 3) break; }
    if (poly.length < 3) continue;
    pen.beginPath();
    poly.forEach((a, j) => { const b = poly[(j + 1) % poly.length], c = poly[(j + 2) % poly.length], mx = a[0] + (b[0] - a[0]) * 0.62, my = a[1] + (b[1] - a[1]) * 0.62; if (j) pen.lineTo(mx, my); else pen.moveTo(mx, my); pen.quadraticCurveTo(b[0], b[1], b[0] + (c[0] - b[0]) * 0.38, b[1] + (c[1] - b[1]) * 0.38); });
    pen.closePath();
    const breath = 0.5 + 0.5 * Math.sin(t * 0.23 + e.f * 2);
    pen.strokeStyle = `rgba(${color},${power * (0.55 + 0.45 * breath)})`;
    pen.stroke();
    if (e.s > 0.82) { pen.fillStyle = `rgba(${color},${power * 0.32 * breath})`; pen.fill(); }
  }
}

export const moving = () => recall('still') !== true;
/** The reason why it rests now; '' when it moves. */
export const resting = () => (!moving() ? 'off' : calm.matches ? 'calm' : document.hidden ? 'hidden' : weary ? 'weary' : st.busy || st.lab?.job?.status === 'running' ? 'busy' : '');
let clock = 0, mark = '';
function beat(now) {
  requestAnimationFrame(beat);
  if (now - last < BEAT) return;
  const dt = Math.min(0.25, (now - last) / 1000), want = `${st.theme} ${canvas.width} ${canvas.height}`;
  last = now;
  if (resting() && want === mark) return;
  if (!resting()) clock += dt;
  mark = want;
  const began = performance.now();
  draw(clock);
  cost += performance.now() - began;
  drawn += 1;
  if (drawn >= 30) { if (!first && cost / drawn > HARD) weary = true; first = false; cost = drawn = 0; }      // the first second belongs to the loading of the page
}
function fit() { const k = Math.min(devicePixelRatio || 1, 1.5); canvas.width = Math.round(innerWidth * k); canvas.height = Math.round(innerHeight * k); }
export function startLiving() {
  canvas = document.getElementById('ground');
  pen = canvas?.getContext?.('2d');
  if (!pen) return;
  sow();
  fit();
  addEventListener('resize', fit);
  requestAnimationFrame(beat);
}
/** The same ground for a photo or a film, where the layers under the scene do not reach. */
export const ground = () => canvas;
export const livingItem = (item) => item('living', 'alive', moving() ? L('Zatrzymaj tło', 'Stop the background') : L('Ożyw tło', 'Let the background move'));
acts.living = () => { remember({ still: moving() }); set({ menu: false }); };

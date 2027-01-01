/** The opening, eight seconds: a load settles, the forces look for the ground, a shape grows along them, for a moment we see through it.
    The body and its force lines come from the program (a footbridge of 26.7 m, checked). The order of growth is an illustration. */
import * as THREE from 'three';
import { CALM } from './materials.js';
import { L, recall, remember, toast } from './core.js';
import { binary } from './api.js';

const SECONDS = 7.9;
const between = (t, a, b) => Math.min(1, Math.max(0, (t - a) / (b - a)));
const soft = (x) => x * x * (3 - 2 * x);
export const wanted = () => { const q = new URLSearchParams(location.search).get('opening'); return !CALM && q !== '0' && (q === '1' || !recall('seen')); };

/** Plays once; resolves when it ends or is skipped. */
export async function play(scene) {
  if (CALM) { toast(L('Masz włączone ograniczenie ruchu, więc otwarcie się nie odtwarza.', 'Reduced motion is on, so the opening does not play.')); return; }
  remember({ seen: true });
  document.body.classList.add('in-opening');
  const page = document.createElement('div');
  page.id = 'opening';
  page.innerHTML = `<p><span>${L('Najpierw siła.', 'Force first.')}</span> <span>${L('Potem kształt.', 'Then form.')}</span></p><button>${L('Pomiń', 'Skip')}</button>`;
  document.body.append(page);
  let over;
  const done = new Promise((r) => { over = r; }), skip = () => over(), key = (e) => { if (!e.ctrlKey && !e.metaKey && !e.altKey && !/^(F\d|Shift)/.test(e.key)) { e.preventDefault(); over(); } };
  page.addEventListener('click', skip);
  addEventListener('keydown', key);
  scene.background(1);
  scene.empty();
  const data = await binary('/static/atlas/data/bridge.bin').catch(() => null);
  if (data) {
    const m = scene.add('bridge', data);
    m.setArrows(data.arrows);
    m.setLines(data.lines);
    scene.show('bridge');
    m.xrayMesh();
    m.tint(false);
    Object.assign(scene, { opening: film(scene, m, over) });
    await done;
    const last = scene.renderer.domElement.toDataURL('image/webp', 0.9), still = new Image();
    scene.opening = null;
    scene.controls.enabled = true;
    scene.floor.material.opacity = scene.day ? 0.13 : 0.24;
    scene.remove('bridge');
    still.src = last;
    still.id = 'fading';
    still.alt = '';
    document.body.append(still);
    setTimeout(() => still.classList.add('off'), 60);
    setTimeout(() => still.remove(), 1200);
  }
  removeEventListener('keydown', key);
  scene.background();
  page.classList.add('off');
  setTimeout(() => page.remove(), 600);
  document.body.classList.remove('in-opening');
}

function film(scene, m, over) {
  const tall = scene.W < scene.H, look = tall ? 1.16 : 0.62, arrows = m.arrows.children, n = arrows.length;
  scene.margins = { l: 0, r: 0, t: tall ? 60 : 30, b: tall ? 190 : 130 };
  scene.frame(false, [tall ? 1.16 : 0.5, tall ? 0.2 : 0.13]);
  const from = new THREE.Spherical().setFromVector3(scene.camera.position.clone().sub(scene.controls.target)), middle = scene.controls.target.clone(), radius = from.radius * (tall ? 1.16 : 1.03);
  scene.controls.enabled = false;
  m.lines.visible = m.xray.visible = true;
  m.clock.value = 0;
  let t = 0, night = 1;
  const began = performance.now();
  return { frame(dt) {
    t += Math.min(0.6, dt);                                       // a slow computer drops pictures, the opening stays short
    m.clock.value += Math.min(0.6, dt);
    // 1. the load settles: faster and faster, then softly to rest
    m.arrows.visible = true;
    m.arrowLook.opacity = between(t, 0.15, 0.6) * (1 - between(t, 5.6, 6.4));
    arrows.forEach((a, i) => { const late = 0.1 * Math.abs(i - (n - 1) / 2), x = between(t, 0.15 + late, 1.2 + late), up = x < 0.72 ? 1 - (x / 0.72) ** 2 * 0.94 : 0.06 * (1 - soft((x - 0.72) / 0.28)); a.position.copy(a.userData.tip).addScaledVector(a.userData.dir, -up * m.size * 0.1); a.visible = x > 0; });
    // 2. the lines set out for the supports  3. the shape grows along them from its feet
    m.front.value = soft(between(t, 1.25, 3.7)) * 1.14;
    const g = between(t, 2.7, 5.7), through = soft(between(t, 5.6, 6.15)) * (1 - soft(between(t, 6.6, 7.15))), look3 = m.whole.material;
    m.u.uFront.value = g <= 0 ? -1 : g >= 1 ? 2 : 1.2 * (0.35 * g + 0.65 * soft(g));
    scene.floor.material.opacity = 0.24 * between(t, 2.7, 4.2);
    // 4. for a moment we see through it
    look3.transparent = through > 0;
    look3.opacity = 1 - through;
    m.whole.visible = g > 0 && through < 0.99;
    m.xray.material.uniforms.uPower.value = through;
    const fade = 1 - soft(between(t, 6.7, 7.3));
    for (const l of Object.values(m.lineLook)) { l.solid.opacity = fade; l.through.opacity = 0.42 * fade; }
    if (t > 6.5 && night > 0) { night = 1 - soft(between(t, 6.5, SECONDS)); scene.background(night); }
    const round = look - (tall ? 0.5 : 0.95) * (1 - soft(between(t, -1.5, 8)));
    scene.camera.position.setFromSpherical(new THREE.Spherical(radius * (1.1 - 0.1 * soft(between(t, 0, 5.5))), from.phi, round)).add(middle);
    scene.camera.lookAt(middle);
    if (t >= SECONDS || performance.now() - began > 11000) over();
  } };
}

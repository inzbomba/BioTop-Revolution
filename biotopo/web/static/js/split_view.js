/**
 * Divided model in the scene: parts apart, plates, assembly step by step, one part picked with a click.
 *
 * What to show and what to say comes from split_logic.js. This file only moves meshes, draws the bar under the scene and
 * looks after the camera. `host` gives it the scene of the program: see `createSplitView`.
 */
import { assemblyMoment, IDENTITY, motionPose, partFacts, platePoses, plateText, stepAfter, views } from './split_logic.js';

const SECONDS_PER_STEP = 1.7, REST_BETWEEN_STEPS = 0.45;

const W = {
  apart: ['Części', 'Parts'], plates: ['Stoły', 'Plates'], steps: ['Składanie', 'Assembly'], whole: ['Cały model', 'Whole model'], stress: ['Naprężenia', 'Stresses'],
  back: ['Wstecz', 'Back'], next: ['Dalej', 'Next'], play: ['Odtwórz', 'Play'], pause: ['Pauza', 'Pause'], close: ['Zamknij', 'Close'],
  slider: ['Przebieg składania', 'Course of the assembly'], step: ['Krok', 'Step'], of: ['z', 'of'], seams: ['Łączy się z częścią', 'Joins part'], bar: ['Widok podziału', 'View of the split'],
  hint: ['Kliknij część, żeby zobaczyć, co to jest.', 'Click a part to see what it is.'],
};

/**
 * host: { THREE, scene, camera, controls, canvas, group, bar, report(), isEn(), escape(text), animateCamera(position, target, ms), freeArea(), onMode(mode), onPaint(stress), stressed(), clickTaken(), framed(box): the floor and the depth of view follow }
 */
/** Where the camera has to stand to show the whole box in the free part of the picture (between the bars), seen from the side `look`. */
export function poseFor(THREE, box, look, fov, area) {
  const dir = look.clone().normalize(), centre = box.getCenter(new THREE.Vector3());
  const right = new THREE.Vector3(0, 0, 1).cross(dir);
  if (right.lengthSq() < 1e-6) right.set(1, 0, 0);                                         // straight from above
  right.normalize();
  const up = dir.clone().cross(right).normalize(), perPx = (2 * Math.tan((fov * Math.PI) / 360)) / area.height;      // size of a pixel at distance 1
  const corners = Array.from({ length: 8 }, (_, i) => {
    const p = new THREE.Vector3(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z).sub(centre);
    return [p.dot(right), p.dot(up), p.dot(dir)];
  });
  // What stands closer looks bigger and moves further aside, so the picture of the box is measured: put in the middle of the free part, does it fit?
  const place = (dist) => {
    let x = 0, y = 0, l, r, b, t;
    const spread = (axis, at) => { const px = corners.map((c) => (c[axis] - at) / ((dist - c[2]) * perPx)); return [Math.min(...px), Math.max(...px)]; };
    for (let k = 0; k < 40; k += 1) {
      [l, r] = spread(0, x);
      [b, t] = spread(1, y);
      const dx = (l + r) / 2 - area.shiftX, dy = (b + t) / 2 + area.shiftY;
      if (Math.abs(dx) + Math.abs(dy) < 0.5) break;
      x += dx * perPx * (dist - reach);                                                    // the nearest corner moves the most: no step goes too far
      y += dy * perPx * (dist - reach);
    }
    return { dist, x, y, fits: r - l <= 0.92 * area.freeWidth && t - b <= 0.92 * area.freeHeight };
  };
  const reach = Math.max(...corners.map((c) => c[2])), size = Math.max(1, box.getSize(new THREE.Vector3()).length());
  let near = 0, far = size * 0.05, pose = place(reach + far);
  while (!pose.fits && far < size * 1e3) { near = far; far *= 1.6; pose = place(reach + far); }
  for (let k = 0; k < 8 && near > 0; k += 1) {
    const mid = place(reach + (near + far) / 2);
    if (mid.fits) { pose = mid; far = (near + far) / 2; } else near = (near + far) / 2;
  }
  const { dist, x, y } = pose;
  const target = centre.addScaledVector(right, x).addScaledVector(up, y);
  return { position: target.clone().addScaledVector(dir, dist), target };
}

export function createSplitView(host) {
  const { THREE } = host;
  const extras = new THREE.Group();                 // bed of a plate, arrow, numbers: never part of the model
  extras.name = 'splitExtras';
  host.scene.add(extras);
  let mode = 'whole', plate = 1, at = 0, picked = null, wanted = null, playing = false, run = 0, last = 0, restUntil = 0, framed = '', seenFrom = '', meshes = new Map();
  const labels = new Map();                         // id → {sprite, on}: one number per part, moved with it
  const w = key => W[key][host.isEn() ? 1 : 0];
  const report = () => host.report() || {};
  const complete = () => meshes.size > 0 && meshes.size === (report().parts || []).length;      // a part that failed to load: no poses
  const stepping = () => mode === 'steps' && complete() && views(report()).steps > 0;      // without a checked plan the parts stay where they are
  const posed = () => (mode === 'plates' && complete() && views(report()).plates > 0) || stepping();

  // -------------------------------------------------------------- meshes
  /** The program has loaded the parts: `list` = [{id, mesh}]. */
  function setMeshes(list) {
    meshes = new Map(list.map(q => [q.id, q.mesh]));
    for (const m of meshes.values()) { m.userData.own = m.material.color.clone(); m.geometry.computeBoundingBox(); }
    dropLabels();
    show();
    if (meshes.size) refresh();
    if (wanted !== null && meshes.size) { const id = wanted; wanted = null; pick(id); }
  }

  function place(mesh, matrix) {
    mesh.matrixAutoUpdate = false;
    mesh.matrix.fromArray(matrix);
    mesh.matrixWorldNeedsUpdate = true;
  }

  function show() {
    clearExtras();
    if (!meshes.size) return;
    if (posed()) {
      const rep = report();
      plate = Math.min(plate, Math.max(1, views(rep).plates));
      at = Math.min(at, views(rep).steps || at);
      const moment = stepping() ? assemblyMoment(rep, at, host.isEn()) : null;
      const poses = moment ? moment.poses : platePoses(rep, plate);
      for (const [id, m] of meshes) {
        m.visible = poses.has(id);
        if (m.visible) place(m, poses.get(id));
      }
      if (picked !== null && !meshes.get(picked).visible) { picked = null; card(); }         // its card goes with it
      if (moment && !moment.done) arrow(moment);
      if (mode === 'plates') bed(rep.bed_layout.bed_mm);
    } else {
      for (const m of meshes.values()) { m.visible = true; if (!m.matrixAutoUpdate) { m.matrixAutoUpdate = true; m.updateMatrix(); } }
    }
    host.group.updateMatrixWorld(true);
    paint();
    numbers();
  }

  function paint() {
    const moving = stepping() ? new Set(assemblyMoment(report(), at, false).moving) : null;
    const grey = new THREE.Color(0xc9cfcb);
    for (const [id, m] of meshes) {
      const c = m.material;
      if (!c.vertexColors) c.color.copy(m.userData.own).lerp(grey, moving && !moving.has(id) ? 0.62 : 0);
      if (c.emissive) { c.emissive.set(picked === id ? 0xffffff : 0x000000); c.emissiveIntensity = picked === id ? 0.22 : 0; }
    }
  }

  // -------------------------------------------------------------- things that are not the model
  function clearExtras() {
    for (const o of [...extras.children]) {
      if (o.isSprite) continue;
      extras.remove(o);
      o.traverse(q => { q.geometry?.dispose(); q.material?.map?.dispose(); q.material?.dispose(); });
    }
  }

  function bed([bw, bd]) {
    const top = new THREE.Mesh(new THREE.PlaneGeometry(bw, bd), new THREE.MeshStandardMaterial({ color: 0x39443f, roughness: 0.95, metalness: 0, side: THREE.DoubleSide }));
    top.position.z = -0.25;
    top.receiveShadow = true;
    const pts = [], raster = Math.max(bw, bd) > 400 ? 50 : 20;
    for (let x = -bw / 2; x <= bw / 2 + 0.01; x += raster) pts.push(x, -bd / 2, 0, x, bd / 2, 0);
    for (let y = -bd / 2; y <= bd / 2 + 0.01; y += raster) pts.push(-bw / 2, y, 0, bw / 2, y, 0);
    const lines = new THREE.LineSegments(new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(pts, 3)), new THREE.LineBasicMaterial({ color: 0x7d8c85, transparent: true, opacity: 0.55 }));
    lines.position.z = -0.1;
    extras.add(top, lines);
  }

  function arrow(moment) {
    const box = new THREE.Box3();
    for (const id of moment.moving) box.expandByObject(meshes.get(id));
    if (box.isEmpty()) return;
    const d = new THREE.Vector3(...moment.direction), size = box.getSize(new THREE.Vector3()), whole = boxOf([...moment.poses.keys()]).getSize(new THREE.Vector3()).length();
    const left = moment.left_mm;                    // zero while the part only turns
    if (moment.motion && left <= moment.motion.travel_mm * 1.6) { bow(moment, whole, size); return; }
    const length = Math.min(Math.max(left * 0.75, whole * 0.07), whole * 0.22), r = whole * 0.006;
    if (left < whole * 0.02) return;
    const front = 0.5 * (Math.abs(d.x) * size.x + Math.abs(d.y) * size.y + Math.abs(d.z) * size.z);
    const mat = new THREE.MeshBasicMaterial({ color: 0x12a978, depthTest: false, transparent: true, opacity: 0.95 });
    const shaft = new THREE.Mesh(new THREE.CylinderGeometry(r, r, length * 0.7, 16), mat), tip = new THREE.Mesh(new THREE.ConeGeometry(r * 3, length * 0.32, 20), mat.clone());
    shaft.position.y = length * 0.35;
    tip.position.y = length * 0.84;
    const g = new THREE.Group();
    g.add(shaft, tip);
    g.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), d);
    g.position.copy(box.getCenter(new THREE.Vector3())).addScaledVector(d, front + whole * 0.01);
    g.traverse(o => { o.renderOrder = 30; });
    extras.add(g);
  }

  /** The way of the seam itself: a ribbon round the axis for a screw, a bow for an arc, with its head at the seat. */
  function bow(moment, whole, size) {
    const m = moment.motion, screw = m.kind === 'screw', axis = new THREE.Vector3(...m.axis).normalize(), seat = new THREE.Vector3(...m.seat_mm), pts = [];
    const side = new THREE.Vector3().crossVectors(axis, Math.abs(axis.z) < 0.9 ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(1, 0, 0)).normalize(), front = new THREE.Vector3().crossVectors(axis, side);
    const r = whole * 0.007, ring = Math.max((m.reach_mm || 8) * 1.9, whole * 0.055), turn = screw ? (2 * Math.PI * m.travel_mm) / m.lead_mm : 0;
    for (let i = 0; i <= 40; i += 1) {
      const t = 1 - i / 40;
      if (screw) pts.push(seat.clone().addScaledVector(axis, m.travel_mm * (t + 0.15)).addScaledVector(side, ring * Math.cos(turn * t)).addScaledVector(front, ring * Math.sin(turn * t)));
      else pts.push(new THREE.Vector3(...m.seat_mm).applyMatrix4(new THREE.Matrix4().fromArray(motionPose(m, t * Math.max(m.travel_mm, whole * 0.12)))).add(new THREE.Vector3(...m.axis).multiplyScalar(ring)));
    }
    const mat = () => new THREE.MeshBasicMaterial({ color: 0x12a978, depthTest: false, transparent: true, opacity: 0.95 }), g = new THREE.Group();
    const tip = new THREE.Mesh(new THREE.ConeGeometry(r * 3, r * 8, 20), mat()), end = pts[pts.length - 1], way = end.clone().sub(pts[pts.length - 3]).normalize();
    tip.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), way);
    tip.position.copy(end).addScaledVector(way, r * 3);
    g.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 60, r, 10), mat()), tip);
    g.traverse(o => { o.renderOrder = 30; });
    extras.add(g);
  }

  function dropLabels() {
    for (const { sprite } of labels.values()) { extras.remove(sprite); sprite.material.map.dispose(); sprite.material.dispose(); }
    labels.clear();
  }

  function numberTexture(id, on) {
    const c = document.createElement('canvas'), text = String(id);
    c.width = c.height = 96;
    const g = c.getContext('2d');
    g.font = '700 54px system-ui, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.lineWidth = 12; g.lineJoin = 'round';
    g.strokeStyle = 'rgba(8,16,13,.85)'; g.strokeText(text, 48, 50); g.fillStyle = on ? '#7ff0c4' : '#fff'; g.fillText(text, 48, 50);
    return new THREE.CanvasTexture(c);
  }

  function numbers() {
    for (const [id, m] of meshes) {
      let l = labels.get(id);
      if (!l) {
        l = { on: false, sprite: new THREE.Sprite(new THREE.SpriteMaterial({ map: numberTexture(id, false), depthTest: false, sizeAttenuation: false, transparent: true })) };
        l.sprite.scale.setScalar(0.05);
        l.sprite.renderOrder = 40;
        labels.set(id, l);
        extras.add(l.sprite);
      }
      if (l.on !== (picked === id)) { l.on = picked === id; l.sprite.material.map.dispose(); l.sprite.material.map = numberTexture(id, l.on); }
      l.sprite.visible = mode !== 'whole' && m.visible;
      l.sprite.position.copy(m.geometry.boundingBox.getCenter(new THREE.Vector3()).applyMatrix4(m.matrixWorld));
    }
  }

  // -------------------------------------------------------------- camera
  function boxOf(ids) {
    const box = new THREE.Box3();
    host.group.updateMatrixWorld(true);
    for (const id of ids) { const m = meshes.get(id); if (m) box.union(m.geometry.boundingBox.clone().applyMatrix4(m.matrixWorld)); }
    return box;
  }

  /** Room taken by this view: the whole way of the current step or the whole plate. Null when the program frames the model itself. */
  function box() {
    if (!posed() || !meshes.size) return null;
    if (mode === 'plates') {
      const [bw, bd] = report().bed_layout.bed_mm, h = report().bed_layout.plates[plate - 1].height_mm;
      return new THREE.Box3(new THREE.Vector3(-bw / 2, -bd / 2, 0), new THREE.Vector3(bw / 2, bd / 2, Math.max(h, bw * 0.12)));
    }
    const k = assemblyMoment(report(), at, false).step, out = new THREE.Box3(), M = new THREE.Matrix4();
    for (const f of [1e-6, 0.7, 0.76, 0.82, 0.88, 0.94, 1]) {                          // the turn at the end may reach further than its ends
      for (const [id, pose] of assemblyMoment(report(), k - 1 + f, false).poses) out.union(meshes.get(id).geometry.boundingBox.clone().applyMatrix4(M.fromArray(pose)));
    }
    return out;
  }

  /** Put the box in the free part of the picture (between the bars), keeping the side the user looks from. */
  function frame(ms = 420) {
    const b = box() || (mode !== 'whole' && meshes.size ? boxOf([...meshes.keys()]) : null);
    if (!b) return false;
    const key = !posed() ? 'a' : mode === 'plates' ? `p${plate}` : `s${assemblyMoment(report(), at, false).step}`;
    if (framed === key) return true;
    const fresh = seenFrom !== key[0];
    seenFrom = key[0];
    framed = key;
    host.framed(b);
    const cam = host.camera;
    let look = cam.position.clone().sub(host.controls.target);
    if (fresh || look.lengthSq() < 1e-6) look = mode === 'plates' ? new THREE.Vector3(0.35, -1, 1.15) : new THREE.Vector3(0.72, -0.92, 0.6);
    const pose = poseFor(THREE, b, look, cam.fov, host.freeArea());
    host.animateCamera(pose.position, pose.target, ms);
    return true;
  }

  // -------------------------------------------------------------- playing
  function goTo(value) {
    at = value;
    show();
    frame();
    refresh();
  }

  function play(on) {
    const n = views(report()).steps;
    playing = Boolean(on) && mode === 'steps' && n > 0;
    if (playing && at >= n - 1e-6) at = 0;
    last = 0;
    restUntil = 0;
    draw();
    if (playing) { goTo(at); run += 1; const mine = run; requestAnimationFrame(now => tick(now, mine)); }
  }

  function tick(now, mine) {
    if (!playing || mine !== run) return;             // stopped, or started again since
    const n = views(report()).steps, dt = last ? Math.min(0.1, (now - last) / 1000) : 0;
    last = now;
    if (now >= restUntil) {
      const before = at, end = Math.floor(before + 1e-6) + 1;
      at = Math.min(n, before + dt / SECONDS_PER_STEP);
      if (at >= end - 1e-6) { at = end; restUntil = now + REST_BETWEEN_STEPS * 1000; }
      goTo(at);
      if (at >= n - 1e-6) { playing = false; draw(); return; }
    }
    requestAnimationFrame(next => tick(next, mine));
  }

  // -------------------------------------------------------------- the bar
  function button(act, label, { on = false, off = false, title = '' } = {}) {
    return `<button type="button" class="btn btn-sm${on ? ' btn-active' : ''}" data-do="${act}"${off ? ' disabled' : ''}${title ? ` title="${host.escape(title)}" aria-label="${host.escape(title)}"` : ''}>${label}</button>`;
  }

  function draw() {
    const rep = report(), can = views(rep, host.isEn()), el = host.bar;
    const visible = mode !== 'whole' && can.parts > 0;
    el.style.display = visible ? 'flex' : 'none';
    document.body.classList.toggle('split-view-on', visible);
    document.body.classList.toggle('split-view-stress', visible && host.stressed());
    if (!visible) { el.innerHTML = ''; return; }
    const tab = (key, off) => `<button type="button" role="tab" aria-selected="${mode === key}" class="split-tab" data-do="mode:${key}"${off ? ' disabled' : ''}>${w(key)}</button>`;
    let body = '';
    if (mode === 'plates' && can.plates) body = `<div class="split-row">${button('plate:-1', '‹', { off: plate <= 1, title: w('back') })}<div class="split-say" id="splitSay" aria-live="polite"></div>${button('plate:1', '›', { off: plate >= can.plates, title: w('next') })}</div>`;
    else if (mode === 'steps' && can.steps) {
      body = `<div class="split-row">${button('step:-1', '‹', { title: w('back') })}${button('play', playing ? '❚❚' : '▶', { title: playing ? w('pause') : w('play') })}`
        + `<input type="range" id="splitSlider" min="0" max="${can.steps}" step="0.01" value="${at}" aria-label="${w('slider')}">${button('step:1', '›', { title: w('next') })}<span class="split-count" id="splitCount"></span></div><div class="split-say" id="splitSay" aria-live="polite"></div>`;
    } else body = `<div class="split-say${mode === 'steps' ? ' split-warn' : ''}" id="splitSay"></div>`;
    el.innerHTML = `<div class="split-row split-head"><div class="split-tabs" role="tablist" aria-label="${w('bar')}">${tab('apart')}${tab('plates', !can.plates)}${tab('steps')}${tab('whole')}</div>${host.canStress() ? button('stress', w('stress'), { on: host.stressed() }) : ''}</div>${body}<div id="splitPartCard"></div>`;
    refresh();
    card();
  }

  /** Words and numbers that change while the slider moves. */
  function refresh() {
    const say = document.getElementById('splitSay'), rep = report(), isEn = host.isEn();
    if (!say) return;
    if (mode !== 'apart' && meshes.size && !complete()) {                                 // what is said must match what is seen
      const lost = (rep.parts || []).map(p => p.index).filter(id => !meshes.has(id)).join(', ');
      say.textContent = isEn ? `These parts did not load: ${lost}. Reload the page.` : `Nie wczytały się części: ${lost}. Odśwież stronę.`;
      return;
    }
    if (mode === 'plates' && views(rep).plates) say.textContent = plateText(rep, Math.min(plate, views(rep).plates), isEn);
    else if (mode === 'steps') {
      const can = views(rep, isEn);
      if (!can.steps) { say.textContent = can.whyNoSteps; return; }
      const m = assemblyMoment(rep, at, isEn), slider = document.getElementById('splitSlider');
      if (say.textContent !== m.text) say.textContent = m.text;
      document.getElementById('splitCount').textContent = `${w('step')} ${m.step} ${w('of')} ${m.of}`;
      if (slider && document.activeElement !== slider) slider.value = at;
      host.bar.querySelector('[data-do="step:-1"]').disabled = at <= 0;
      host.bar.querySelector('[data-do="step:1"]').disabled = at >= m.of;
    } else say.textContent = picked ? '' : w('hint');
  }

  function card() {
    const el = document.getElementById('splitPartCard');
    if (!el) return;
    const f = picked === null ? null : partFacts(report(), picked, host.isEn()), e = host.escape;
    el.innerHTML = !f ? '' : `<div class="split-part"><div class="split-part-head"><span class="split-swatch" style="background:${/^#[0-9a-f]{6}$/i.test(f.color || '') ? f.color : '#888'}"></span><strong>${e(f.name)}</strong>${button('unpick', '✕', { title: w('close') })}</div>`
      + `<div>${f.facts.map(e).join('. ')}.</div>${f.seams.map(s => `<div class="split-seam">${w('seams')} ${s.with.map(q => `<button type="button" class="split-link" data-do="pick:${q}">${q}</button>`).join(', ')}: ${e(s.title)}. ${e(s.why)}</div>`).join('')}</div>`;
  }

  host.bar.addEventListener('click', ev => {
    const act = ev.target.closest('[data-do]')?.dataset.do;
    if (!act) return;
    const [what, arg] = act.split(':');
    if (what === 'mode') setMode(arg);
    else if (what === 'plate') { plate += Number(arg); show(); draw(); frame(); }
    else if (what === 'step') { playing = false; draw(); goTo(stepAfter(at, Number(arg), views(report()).steps)); }
    else if (what === 'play') play(!playing);
    else if (what === 'stress') host.onPaint(!host.stressed());
    else if (what === 'pick') pick(Number(arg));
    else if (what === 'unpick') pick(null);
  });
  host.bar.addEventListener('input', ev => {
    if (ev.target.id !== 'splitSlider') return;
    if (playing) { playing = false; host.bar.querySelector('[data-do="play"]').textContent = '▶'; }
    goTo(Number(ev.target.value));
  });

  // -------------------------------------------------------------- picking
  function pick(id) {
    if (id !== null && !meshes.size && mode !== 'whole') { wanted = id; return; }          // the parts are still being loaded
    picked = id !== null && meshes.has(id) ? id : null;
    if (picked !== null && posed() && !meshes.get(picked).visible) {                       // it is somewhere else: go there
      if (mode === 'plates') {
        const where = report().bed_layout.plates.findIndex(q => q.parts.some(p => p.part_id === picked));
        if (where < 0) { const keep = picked; setMode('apart'); picked = keep; } else plate = where + 1;      // on no plate: it does not fit the bed
      } else { const s = report().assembly_view.steps.find(q => q.moving.includes(picked) || q.fixed.includes(picked)); if (s) at = s.step; }
    }
    show();
    draw();
    framed = '';                                                                          // the bar has another height now
    frame(260);
  }

  let down = null;
  host.canvas.addEventListener('pointerdown', ev => { down = [ev.clientX, ev.clientY]; });
  host.canvas.addEventListener('click', ev => {
    if (mode === 'whole' || !meshes.size || !views(report()).parts || host.clickTaken() || (down && Math.hypot(ev.clientX - down[0], ev.clientY - down[1]) > 5)) return;
    const r = host.canvas.getBoundingClientRect(), ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, 1 - ((ev.clientY - r.top) / r.height) * 2), host.camera);
    const hit = ray.intersectObjects([...meshes.values()].filter(m => m.visible), false)[0];
    pick(hit ? [...meshes].find(q => q[1] === hit.object)[0] : null);
  });

  // -------------------------------------------------------------- from the program
  function setMode(next) {
    playing = false;
    if (next === mode) { draw(); return; }
    mode = next;
    framed = '';
    seenFrom = '';
    host.onMode(mode);
    show();
    draw();
    frame(0);
  }

  /** New split or a new project: start from the first plate and the first step. */
  function reset(next) {
    mode = next;
    plate = 1;
    at = 0;
    picked = null;
    playing = false;
    framed = '';
    wanted = null;
    if (next === 'whole') { meshes = new Map(); clearExtras(); dropLabels(); }
    draw();
  }

  return { setMeshes, setMode, reset, pick, draw, box, show, refit: (ms = 420) => { framed = ''; return frame(ms); }, get mode() { return mode; }, get posed() { return posed(); }, state: () => ({ mode, plate, at, picked, playing }), goTo, play, identity: IDENTITY };
}

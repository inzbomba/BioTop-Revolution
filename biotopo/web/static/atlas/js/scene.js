/** The scene: one body or the gallery, its layers and effects, and the camera that keeps everything in the free part of the screen. */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { BONE, CALM } from './materials.js';
import { Model } from './model.js';
import { figure } from './figures.js';
import { ground } from './living.js';

const ease = (x) => x * x * (3 - 2 * x);
const follow = (dt, tau) => (CALM ? 1 : 1 - Math.exp(-dt / tau));
const direction = ([round, up]) => new THREE.Vector3(Math.sin(round) * Math.cos(up), Math.sin(up), Math.cos(round) * Math.cos(up));
const PLATE_GAP = 42, SUNS = 4;

/** Vertices that tell how large a body looks from anywhere: every so many, and the farthest one in each of 26 directions (the tip of a leg is easily missed). */
function outline(p) {
  const step = Math.max(1, Math.floor(p.count / 260)), a = p.array, out = [];
  for (let i = 0; i < p.count; i += step) out.push(i);
  for (let d = 0; d < 27; d += 1) {
    const x = (d % 3) - 1, y = (Math.floor(d / 3) % 3) - 1, z = Math.floor(d / 9) - 1;
    let best = 0, far = -Infinity;
    for (let i = 0; i < a.length; i += 3) { const q = x * a[i] + y * a[i + 1] + z * a[i + 2]; if (q > far) { far = q; best = i / 3; } }
    out.push(best);
  }
  return out;
}

// Five looks into every shadow map instead of seventeen: four suns together smooth the edge anyway, and a computer without a graphics card counts every one.
THREE.ShaderChunk.shadowmap_pars_fragment = THREE.ShaderChunk.shadowmap_pars_fragment.replace(/(#if defined\( SHADOWMAP_TYPE_PCF \))[\s\S]*?(#elif defined\( SHADOWMAP_TYPE_PCF_SOFT \))/, `$1
      vec2 soft = shadowRadius / shadowMapSize;
      shadow = ( texture2DCompare( shadowMap, shadowCoord.xy, shadowCoord.z )
        + texture2DCompare( shadowMap, shadowCoord.xy + soft * vec2( 0.9, 0.4 ), shadowCoord.z ) + texture2DCompare( shadowMap, shadowCoord.xy + soft * vec2( -0.4, 0.9 ), shadowCoord.z )
        + texture2DCompare( shadowMap, shadowCoord.xy + soft * vec2( -0.9, -0.4 ), shadowCoord.z ) + texture2DCompare( shadowMap, shadowCoord.xy + soft * vec2( 0.4, -0.9 ), shadowCoord.z ) ) / 5.0;
    $2`);

/** A shadow on the ground as the mean of all the suns; as it comes with the library, one covered sun would make it full. */
function floorShadow() {
  const m = new THREE.ShadowMaterial({ opacity: 0.2 });
  m.onBeforeCompile = (s) => { s.fragmentShader = s.fragmentShader.replace('#include <shadowmask_pars_fragment>', THREE.ShaderChunk.shadowmask_pars_fragment.replace('float shadow = 1.0;', 'float shadow = 0.0;').replaceAll('shadow *= receiveShadow', 'shadow += receiveShadow').replace('return shadow;', 'return shadow / float( NUM_DIR_LIGHT_SHADOWS );')); };
  return m;
}

export class Scene {
  constructor(host) {
    this.host = host;
    this.models = {};
    this.now = null;                                              // the body on the screen
    this.gallery = null;                                          // or ids of the gallery
    this.staging = null;                                          // or what there is before the body
    this.layer = 'form';                                          // form | forces | parts | beds | steps
    this.effects = {};
    this.mode = 'alive';                                           // how a finished body is seen: alive | form | forces | stress
    this.margins = { l: 0, r: 0, t: 0, b: 0 };
    this.shift = { l: 0, r: 0, t: 0, b: 0 };
    this.pins = [];
    this.apart = 0;
    this.dirty = 3;
    this.cutAt = 0.5;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    const r = this.renderer;
    r.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
    r.shadowMap.enabled = true;
    r.shadowMap.autoUpdate = false;
    r.shadowMap.type = THREE.PCFShadowMap;
    r.toneMapping = THREE.ACESFilmicToneMapping;
    r.toneMappingExposure = 1.12;
    r.localClippingEnabled = true;
    r.domElement.setAttribute('aria-hidden', 'true');
    host.appendChild(r.domElement);
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(30, 1, 0.1, 400);
    this.camera.position.set(14, 9, 20);
    this.controls = new OrbitControls(this.camera, r.domElement);
    Object.assign(this.controls, { enableDamping: !CALM, dampingFactor: 0.09, enablePan: false, autoRotateSpeed: 4, maxPolarAngle: 3.05 });
    this.controls.addEventListener('change', () => this.touch(2, false));
    this.controls.addEventListener('start', () => { this.flight = null; });
    this._light();
    this.ray = new THREE.Raycaster();
    this._pointer();
    new ResizeObserver(() => this.resize()).observe(host);
    this.resize();
    this.last = performance.now();
    const tick = (t) => { this._frame(t); requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  }

  /** Draw again. `cast`: something moved that throws a shadow; a turned camera or light running along the lines leaves the shadows as they are. */
  touch(frames = 2, cast = true) { this.dirty = Math.max(this.dirty, frames); if (cast) this.cast = Math.max(this.cast || 0, frames + 1); }

  _light() {
    // The sky is a wide source, not a point: four weak suns side by side, so that a shadow on the body fades instead of being cut as with a knife.
    this.suns = Array.from({ length: SUNS }, (_, i) => {
      const sun = new THREE.DirectionalLight('#fff6e8', 1.75 / SUNS);
      sun.castShadow = true;
      sun.shadow.mapSize.set(1024, 1024);
      Object.assign(sun.shadow, { bias: -0.002, normalBias: 0.08, radius: 5 });
      const round = (i * 2 * Math.PI) / SUNS + 0.4, wide = 0.2 + 0.16 * (i % 3);
      sun.userData.off = new THREE.Vector3(Math.cos(round) * wide, 0, Math.sin(round) * wide);
      return sun;
    });
    const back = new THREE.DirectionalLight('#bfe0ea', 0.85);
    back.position.set(-12, 6, -10);
    this.under = new THREE.DirectionalLight('#eaf4f6', 0);           // comes on when somebody looks from below: there the sun does not reach
    this.scene.add(this.under, this.under.target);
    this.floor = new THREE.Mesh(new THREE.PlaneGeometry(600, 600), floorShadow());
    this.floor.rotation.x = -Math.PI / 2;
    this.floor.receiveShadow = true;
    this.scene.add(new THREE.HemisphereLight('#f4f7f6', '#7f8a8c', 1.75), ...this.suns, ...this.suns.map((q) => q.target), back, this.floor);
  }

  /** The ground lies under the scene as a layer of its own (living.js); inside the scene it is drawn only for the opening, a photo and a film. `night`: 0…1, used by the opening. */
  background(night = 0) {
    if (!this.opening) { this.floor.material.opacity = this.day ? 0.13 : 0.24; this.now?.tint(this.day); this.staging?.tint(this.day); }
    this._paper(night > 0 || Boolean(this.opening) || this.staged, night);
    this.touch(3);
  }

  /** `on`: the ground is painted behind the body in the scene itself. Gives the way back. */
  _paper(on, night = 0) {
    this.scene.background?.dispose?.();
    this.scene.background = null;
    if (!on) return;
    const css = getComputedStyle(document.documentElement), c = document.createElement('canvas'), x = c.getContext('2d'), size = this.renderer.getDrawingBufferSize(new THREE.Vector2());
    const color = (name, dark) => `#${new THREE.Color(css.getPropertyValue(name).trim()).lerp(new THREE.Color(dark), night).getHexString()}`;
    const w = c.width = Math.min(2560, Math.max(64, size.x)), h = c.height = Math.max(64, Math.round((w * size.y) / size.x));
    const g = x.createRadialGradient(0, 0, 0, 0, 0, 0.78);
    g.addColorStop(0, color('--ground1', '#10252f'));
    g.addColorStop(1, color('--ground2', '#050d13'));
    x.setTransform(w * 0.707, 0, 0, h * 0.849, w / 2, h * 0.4);       // the same ellipse as the layer under the scene
    x.fillStyle = g;
    x.fillRect(-3, -3, 6, 6);
    x.setTransform(1, 0, 0, 1, 0, 0);
    const cells = ground();
    if (cells?.width) { const k = Math.max(w / cells.width, h / cells.height); x.globalAlpha = 1 - night; x.drawImage(cells, (w - cells.width * k) / 2, (h - cells.height * k) / 2, cells.width * k, cells.height * k); }
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    this.scene.background = t;
  }

  get day() { return document.documentElement.dataset.theme === 'rosa'; }

  resize() {
    if (this.staged) return;
    this.W = this.host.clientWidth || 1;
    this.H = this.host.clientHeight || 1;
    this.renderer.setSize(this.W, this.H, false);
    this.camera.aspect = this.W / this.H;
    this.camera.updateProjectionMatrix();
    if (this.now || this.gallery || this.staging) this.frame(false);
    this.touch(4);
  }

  // ------------------------------------------------------------------ what is shown
  /** `same`: the same body with new colours, so nothing fades: two equal surfaces in one place would show as spots. */
  add(id, data, { same = false } = {}) {
    if (this.now && this.now === this.models[id] && !CALM && !same) this._leave(this.models[id]); else this.models[id]?.dispose();
    const m = new Model(id, data);
    this.models[id] = m;
    this.scene.add(m.group);
    return m;
  }

  /** The former body gives way: it fades while the new one grows in its place. */
  _leave(m) {
    this.leaving?.m.dispose();
    const look = m.whole.material;
    Object.assign(look, { transparent: true, side: THREE.FrontSide, needsUpdate: true });
    m.whole.renderOrder = 2;
    m.whole.castShadow = false;
    for (const o of [m.glass, m.xray, m.wire, m.lines, m.arrows, m.stands, m.veil, m.figure, m.beds]) if (o) o.visible = false;
    this.leaving = { m, t: 0 };
  }

  /** What there is before the body (stage3d.js); null: the body has come. `over`: a former body steps back behind it. */
  setStage(stage, over = false) {
    this.staging?.dispose();
    this.staging = stage;
    if (!stage) { this.touch(4); return; }
    this.scene.add(stage.group);
    if (over && this.now) { this.now.group.visible = false; this.behind = this.now; }
    this.frame(true, this.now ? null : [0.62, 0.22]);
    this.touch(30);
  }

  /** The former body comes back when nothing came of the work. */
  endStage() { this.setStage(null); if (this.behind && this.behind === this.now) this.now.group.visible = true; this.behind = null; }

  remove(id) { if (this.now === this.models[id]) this.now = null; this.models[id]?.dispose(); delete this.models[id]; }

  _hideAll() { for (const m of Object.values(this.models)) m.group.visible = false; this.gallery = this.plot = null; }

  /** `grow`: the body grows from its supports in a second and a half. `keep`: the camera stays (the same thing after a change). */
  show(id, { grow = false, keep = false } = {}) {
    const m = this.models[id], from = this.now;
    this.setStage(null);
    this.behind = null;
    this._hideAll();
    this.setEffects({});
    this.now = m;
    m.group.visible = true;
    m.group.position.set(0, 0, 0);
    m.group.scale.setScalar(1);
    m.group.rotation.y = 0;
    this.focused = null;
    this.entry = grow && !CALM && m.growing ? 0 : null;
    m.u.uFront.value = this.entry === null ? 2 : -1;
    m.tint(this.day);
    this.setLayer('form', { look: keep && from ? null : m.look, jump: false });
  }

  /** Two bodies side by side in one true scale: the larger one fills its half, the other is as much smaller as it really is. */
  showPair(ids) {
    this.setEffects({});
    this._hideAll();
    this.now = null;
    this.focused = null;
    this.gallery = ids;
    this.layer = 'form';
    const pair = ids.map((id) => this.models[id]), top = Math.max(...pair.map((m) => m.size)), wide = pair.map((m) => { const s = m.box.getSize(new THREE.Vector3()); return (Math.hypot(s.x, s.y) / 2 / top) * 10; });
    pair.forEach((m, i) => {
      m.group.visible = m.whole.visible = true;
      if (m.glass) m.glass.visible = true;
      m.goal.stress = m.goal.grey = 0;
      m.u.uFront.value = 2;
      m.group.rotation.y = -0.5;
      m.group.scale.setScalar(m.size / top);
      m.group.position.set(i ? wide[1] + 0.5 : -wide[0] - 0.5, 0, 0);
    });
    this.frame(true, [0, 0.2]);
    this.touch(20);
  }

  /** `kind`: person | hand | null, beside the body; `k`: the scale of a model of a building. */
  setFigure(kind, k = 1) {
    const m = this.models.body;
    if (!m) return;
    if (m.figure) { m.figure.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); }); m.figure.removeFromParent(); m.figure = null; }
    if (kind) {
      const f = figure(kind, k), { height, half } = f.userData;
      f.position.set(m.box.max.x + half * 1.35, m.center.y, m.box.min.z);
      f.userData.top = [f.position.x, f.position.y, f.position.z + height];
      m.figure = f;
      m.axes.add(f);
    }
    if (this.now === m) this.frame(true);
    this.touch(20);
  }

  showGallery(ids, jump = false) {
    this.setStage(null);
    this.setEffects({});
    this._hideAll();
    this.now = null;
    this.focused = null;
    this.gallery = ids;
    this.layer = 'form';
    const tall = this.W < this.H * 0.9, places = [-15.4, -5.6, 4.8, 15.2];
    ids.forEach((id, i) => {
      const m = this.models[id];
      m.group.visible = m.whole.visible = true;
      if (m.glass) m.glass.visible = true;
      m.goal.stress = m.goal.grey = 0;
      m.group.scale.setScalar((m.data.gallery || 1) * 0.82);
      m.group.rotation.y = m.data.turn || 0;                          // each stands with its best side to the front
      m.group.position.set(tall ? ((i % 2) - 0.5) * 11 : places[i], 0, tall ? (Math.floor(i / 2) - 0.5) * 27 : 0);
    });
    this.frame(!jump, tall ? [0, 0.62] : [0, 0.2]);
    this.touch(4);
  }

  /** The bed of the garden: `list` = ids of bodies side by side in one true scale, null for a plant that has not grown yet. `young`: those that grow now before the eyes. */
  showPlot(list, young = []) {
    const same = this.plot && this.plot.length === list.length && !this.now;
    this.setStage(null);
    this.setEffects({});
    this._hideAll();
    this.now = null;
    this.focused = null;
    this.layer = 'form';
    this.plot = list;
    this.gallery = list.filter(Boolean);
    const tall = this.W < this.H * 0.9, cols = tall ? Math.min(2, list.length) : list.length, rows = Math.ceil(list.length / cols), top = Math.max(1e-6, ...this.gallery.map((id) => this.models[id].size));
    this.beds = list.map((_, i) => new THREE.Vector3(((i % cols) - (cols - 1) / 2) * (tall ? 17.5 : 12.5), 0, (Math.floor(i / cols) - (rows - 1) / 2) * 34));          // between the rows there is room for the tags
    list.forEach((id, i) => {
      if (!id) return;
      const m = this.models[id];
      m.group.visible = m.whole.visible = true;
      m.goal.stress = m.goal.grey = 0;
      m.group.rotation.y = -0.5;
      m.group.scale.setScalar(m.size / top);
      m.group.position.copy(this.beds[i]);
      m.tint(this.day);
      m.sprout = young.includes(id) && m.growing && !CALM ? 0 : null;
      m.u.uFront.value = m.sprout === 0 ? -1 : 2;
    });
    if (!same) this.frame(true, tall ? [0, 0.6] : [0, 0.17]);
    this.touch(20);
  }

  /** The gallery steps aside, also when there is no body yet: only the ground stays. */
  empty() { this.setEffects({}); this.setStage(null); this._hideAll(); this.now = null; this.touch(4); }

  setLayer(layer, { look, jump = false } = {}) {
    const m = this.now, before = this.layer;
    if (!m) return;
    this.layer = layer;
    if (layer !== 'parts' && layer !== 'steps') this.apart = 0;
    if (!['parts', 'beds', 'steps'].includes(layer)) m.setBeds([], null);
    this._goals();
    if (before !== layer || look) this.frame(!jump, look || (layer === 'beds' ? [0.1, 1.05] : before === 'beds' ? m.look : null));
    this.touch(30);
  }

  /** `mode`: alive (the forces flow through it), form (only the body), forces (lines and arrows), stress (the colours), flex (elastic breathing). */
  setMode(mode) { this.mode = mode; if (this.now) this._goals(); this.touch(30); }

  /** `plain`: the movement three times stronger, when the user asks for it. */
  setFlexPlain(plain, scale) { const m = this.now; if (!m?.flexing) return; m.setFlexScale(scale, plain); m.setFlexPhase(m.flexNow || 0.001, 0.4); this.touch(4, true); }

  setFlexHold(on) { this.flexHeld = Boolean(on); this.touch(4, true); }

  /** Effects show the whole body, so parts step aside while one is on. */
  get shownLayer() { return Object.keys(this.effects).some((k) => k !== 'spin') && ['parts', 'beds', 'steps'].includes(this.layer) ? 'form' : this.layer; }

  /** The whole body over the bed of the printer: the frame of the bed is seen through it, so that a body that is too large shows by how much. */
  standOnBed(bed) {
    const m = this.now, first = this.layer !== 'beds';
    m.setBeds([[m.center.x, m.center.y]], bed, true);
    this.layer = 'beds';
    this.apart = 0;
    this._goals();
    this.frame(true, first ? [0.5, 0.62] : null);
    this.touch(40);
  }

  _goals() {
    const m = this.now, layer = this.shownLayer, divided = Boolean(m.parts) && ['parts', 'beds', 'steps'].includes(layer);
    m.whole.visible = !divided && !this.effects.xray;
    m.glazed = m.whole.visible && layer === 'form' && !Object.keys(this.effects).some((k) => k !== 'spin');
    const plain = m.id === 'body' && layer === 'form' && !this.focused && !Object.keys(this.effects).some((k) => k !== 'spin'), alive = plain && this.mode === 'alive';
    const wantFlex = Boolean(m.flexing && ((plain && this.mode === 'flex') || this.effects.flex));
    if (this.flexing && !wantFlex) m.setFlexPhase?.(0, 0);
    this.flexing = wantFlex;
    if (m.ghost) { const g = m.ghostMesh?.(this.day); if (g) g.visible = wantFlex; }
    else if (wantFlex) { const g = m.ghostMesh?.(this.day); if (g) g.visible = true; }
    if (m.beacon) { const b = m.hotspotBeacon?.(); if (b) b.visible = wantFlex; }
    else if (wantFlex) { const b = m.hotspotBeacon?.(); if (b) b.visible = true; }
    this.flow = alive && m.flowing;                                // without a real result there are only the loads and where it stands
    this.pull = (plain && this.mode === 'forces') || (alive && !m.flowing);
    m.goal.stress = (layer === 'forces' && !Object.keys(this.effects).some((k) => k !== 'spin')) || this.effects.stress || (plain && this.mode === 'stress') ? 1 : (wantFlex && m.stressed) ? 0.55 : this.flow && m.stressed ? 0.3 : 0;
    m.clear?.(this.flow ? 0.95 : 1);
    m.u.uQuiet.value = (this.flow || wantFlex) ? 1 : 0;
    m.lineShare?.(...(this.flow ? [0.5, 0.2] : [1, 0.42]));
    m.quietLines?.(Boolean(this.flow), this.day);
    this.lined = Boolean(this.effects.lines || this.flow || (plain && this.mode === 'forces'));
    m.goal.grey = this.effects.mesh ? 0.9 : 0;
    for (const p of m.parts || []) {
      p.visible = divided && !p.userData.away;
      const g = p.material.userData.goal;
      g.grey = this.picked !== null && this.picked !== undefined && this.picked !== p.userData.id ? 0.82 : 0;
      g.glow = this.picked === p.userData.id ? 0.22 : 0;
    }
    if (m.beds) m.beds.visible = layer === 'beds';
  }

  pick(id) { this.picked = id; if (this.now) this._goals(); this.touch(20); }

  // ------------------------------------------------------------------ parts: apart, on the beds, step by step
  explode(k) {
    const m = this.now;
    this.layer = 'parts';
    this.apart = k;
    for (const p of m.parts) { p.userData.away = false; p.userData.to.p.copy(p.userData.home).sub(m.center).multiplyScalar(1 + 0.45 * k).add(m.center); p.userData.to.q.identity(); }
    this._goals();
    this.frame(true);
    this.touch(40);
  }

  /** `plates` = [{bed: [w, d], poses: Map(id -> 16 numbers)}], as `platePoses` of split_logic.js gives them. */
  layOnBeds(plates) {
    const m = this.now, n = plates.length, [w, d] = plates[0].bed, wide = this.W > this.H * 0.9 ? 1.7 : 0.7, z = m.box.min.z;
    let cols = 1;
    for (let c = 1; c <= n; c += 1) { const off = (q) => Math.abs(Math.log(q / Math.ceil(n / q) / wide)) + 0.16 * (q * Math.ceil(n / q) - n); if (off(c) < off(cols)) cols = c; }
    const rows = Math.ceil(n / cols), places = plates.map((_, i) => [m.center.x + ((i % cols) - (Math.min(cols, n) - 1) / 2) * (w + PLATE_GAP), m.center.y - (Math.floor(i / cols) - (rows - 1) / 2) * (d + PLATE_GAP)]);
    for (const p of m.parts) p.userData.away = true;
    plates.forEach(({ poses }, i) => { for (const [id, pose] of poses) this._send(m.parts.find((p) => p.userData.id === id), pose, [places[i][0], places[i][1], z]); });
    m.setBeds(places, [w, d]);
    this.places = places;
    const first = this.layer !== 'beds';
    this.layer = 'beds';
    this._goals();
    this.frame(true, first ? [0.1, 1.05] : null);
    this.touch(40);
  }

  /** `poses` of one moment of the assembly; parts without a pose are not there yet. */
  assemble(poses) {
    const m = this.now, first = this.layer !== 'steps';
    this.layer = 'steps';
    for (const p of m.parts) {
      const pose = poses.get(p.userData.id);
      p.userData.away = !pose;
      if (pose) { this._send(p, pose, [0, 0, 0]); if (!first) { p.position.copy(p.userData.to.p); p.quaternion.copy(p.userData.to.q); } }
    }
    this._goals();
    if (first) this.frame(true, m.look);
    this.touch(40);
  }

  _send(part, pose, [x, y, z]) {
    if (!part) return;
    const { to, home } = part.userData, s = new THREE.Vector3();
    new THREE.Matrix4().fromArray(pose).multiply(new THREE.Matrix4().makeTranslation(home.x, home.y, home.z)).decompose(to.p, to.q, s);
    to.p.add(new THREE.Vector3(x, y, z));
    part.userData.away = false;
  }

  // ------------------------------------------------------------------ look inside
  /** xray, lines, cut: {axis}, mesh, growth, spin, stress */
  setEffects(next) {
    const m = this.now, before = this.effects, e = { ...next };
    this.effects = e;
    if (!m) return;
    this.entry = null;
    m.u.uFront.value = 2;
    if (e.xray || e.growth) m.xrayMesh();
    if (e.mesh) m.wireMesh();
    if (m.xray) m.xray.visible = Boolean(e.xray || e.growth);
    if (m.wire) m.wire.visible = Boolean(e.mesh);
    const look = m.whole.material;
    if (e.cut) {
      if (before.cut?.axis !== e.cut.axis) { const k = this.camera.position.clone().sub(this.controls.target); this.side = { x: k.x >= 0 ? -1 : 1, y: k.z >= 0 ? -1 : 1 }; }
      if (!look.clippingPlanes) { look.clippingPlanes = [new THREE.Plane()]; look.clipShadows = true; look.needsUpdate = true; }
    } else if (look.clippingPlanes) { look.clippingPlanes = null; look.needsUpdate = true; }
    m.u.uCut.value = e.cut ? 1 : 0;
    m.tint(this.day);
    this._goals();
    this.touch(40);
  }

  // ------------------------------------------------------------------ camera
  setMargins(next, animate = true) {
    if (this.staged) return;
    if (['l', 'r', 't', 'b'].every((k) => Math.abs(next[k] - this.margins[k]) < 2)) return;
    this.margins = next;
    if (this.now || this.gallery || this.staging) this.frame(animate);
  }

  /** Look closely at a place of the body ({at, r} in mm), or back at the whole of it. */
  focus(place) {
    if (place === this.focused) return;
    const back = !place && this.focused;
    this.focused = place;
    if (place || back) this.frame(true, back ? this.now.look : this._sideOf(place));
  }

  /** The view from outside: from the middle of the body towards the place, a little from above. */
  _sideOf(place) {
    const v = new THREE.Vector3(...place.at).sub(this.now.center), flat = Math.hypot(v.x, v.y);
    return flat < 0.08 * this.now.size ? [this.now.look[0], 0.5] : [Math.atan2(v.x, -v.y), 0.22];
  }

  /** Points that have to fit in the picture: true vertices, not a box, so the body comes out larger. */
  _points() {
    const out = [], m = this.now;
    const sample = (mesh) => { const p = mesh.geometry.attributes.position; for (const i of (mesh.geometry.userData.outline ||= outline(p))) out.push(new THREE.Vector3().fromBufferAttribute(p, i).applyMatrix4(mesh.matrixWorld)); };
    if (this.gallery) {
      for (const id of this.gallery) { this.models[id].group.updateMatrixWorld(true); sample(this.models[id].whole); }
      for (const q of this.plot ? this.beds : []) out.push(new THREE.Vector3(q.x - 5.5, 0, q.z), new THREE.Vector3(q.x + 5.5, 9, q.z));      // the camera stands still while they grow
      const b = new THREE.Box3().setFromPoints(out);
      const low = this.W < this.H * 0.9 ? (this.plot ? -9.5 : -6.2) : -2.6;                // room for the captions
      return [...out, new THREE.Vector3(b.min.x, low, b.max.z), new THREE.Vector3(b.max.x, low, b.max.z)];
    }
    if (this.staging && !(m?.group.visible)) { this.staging.group.updateMatrixWorld(true); return this.staging.points(); }
    m.group.updateMatrixWorld(true);
    const world = (x, y, z) => out.push(new THREE.Vector3(x, y, z).applyMatrix4(m.axes.matrixWorld)), layer = this.shownLayer;
    if (this.focused) { const { at } = this.focused, r = 1.9 * this.focused.r; for (let i = 0; i < 8; i += 1) world(at[0] + (i & 1 ? r : -r), at[1] + (i & 2 ? r : -r), at[2] + (i & 4 ? r : -r)); return out; }
    if (m.parts && ['parts', 'beds'].includes(layer)) {
      for (const p of m.parts.filter((q) => !q.userData.away)) { const { to, half } = p.userData; for (let i = 0; i < 8; i += 1) { const v = new THREE.Vector3(i & 1 ? half.x : -half.x, i & 2 ? half.y : -half.y, i & 4 ? half.z : -half.z).applyQuaternion(to.q).add(to.p); world(v.x, v.y, v.z); } }
      return out;
    }
    sample(m.whole);
    if (m.figure?.visible) { const { position: q, userData: { height, half } } = m.figure; for (let i = 0; i < 8; i += 1) world(q.x + (i & 1 ? half : -half), q.y + (i & 2 ? half : -half), q.z + (i & 4 ? height : 0)); }
    if (layer === 'beds' && m.beds) for (let i = 0; i < 4; i += 1) world(m.center.x + (i & 1 ? 0.5 : -0.5) * m.beds.userData.bed[0], m.center.y + (i & 2 ? 0.5 : -0.5) * m.beds.userData.bed[1], m.box.min.z);
    if (layer === 'forces' || this.pull) for (const a of m.arrows?.children || []) { const v = a.userData.tip.clone().addScaledVector(a.userData.dir, -a.userData.reach); world(v.x, v.y, v.z); }
    return out;
  }

  /** `zoom`: 2 = twice as close as the whole body. */
  frame(animate = true, look = null, zoom = 1) {
    const points = this._points(), box = new THREE.Box3().setFromPoints(points);
    if (box.isEmpty()) return;
    const mid = box.getCenter(new THREE.Vector3()), g = this.margins, w = Math.max(80, this.W - g.l - g.r), h = Math.max(80, this.H - g.t - g.b);
    const dir = look ? direction(look) : (this.flight ? this.flight.dir.clone() : this.camera.position.clone().sub(this.controls.target)).normalize();
    const right = new THREE.Vector3(0, 1, 0).cross(dir).normalize(), up = dir.clone().cross(right), tan = Math.tan((this.camera.fov * Math.PI) / 360), v = new THREE.Vector3();
    const span = [1e9, -1e9, 1e9, -1e9];                          // the middle of the outline on the screen is the middle of the picture
    for (const p of points) { v.copy(p).sub(mid); const a = v.dot(right), b = v.dot(up); span[0] = Math.min(span[0], a); span[1] = Math.max(span[1], a); span[2] = Math.min(span[2], b); span[3] = Math.max(span[3], b); }
    mid.addScaledVector(right, (span[0] + span[1]) / 2).addScaledVector(up, (span[2] + span[3]) / 2);
    let far = 0.1;
    for (const p of points) { v.copy(p).sub(mid); const depth = v.dot(dir); far = Math.max(far, depth + Math.abs(v.dot(up)) / (tan * (h / this.H)), depth + Math.abs(v.dot(right)) / (tan * (w / this.H))); }
    far *= 1.06 / zoom;
    this._shade(new THREE.Box3().setFromPoints(points), far);
    if (!animate || CALM) {
      this.flight = null;
      this.camera.position.copy(mid).addScaledVector(dir, far);
      this.controls.target.copy(mid);
      this.shift = { ...g };
      this.camera.updateProjectionMatrix();
      this.controls.update();
    } else {
      const from = new THREE.Spherical().setFromVector3(this.camera.position.clone().sub(this.controls.target)), to = new THREE.Spherical().setFromVector3(dir.clone().multiplyScalar(far));
      if (to.theta - from.theta > Math.PI) to.theta -= 2 * Math.PI;
      if (to.theta - from.theta < -Math.PI) to.theta += 2 * Math.PI;
      this.flight = { t: 0, start: this.controls.target.clone(), mid, dir, from, to };
    }
    this.touch(6);
  }

  _shade(box, far) {
    const c = box.getCenter(new THREE.Vector3()), r = box.getSize(new THREE.Vector3()).length() / 2, R = Math.max(r, 5);          // close to a detail the light still covers the whole body
    this.camera.far = far + r * 6 + 100;
    this.camera.near = Math.max(0.05, far * 0.02);
    for (const sun of this.suns) {
      const s = sun.shadow.camera;
      s.left = s.bottom = -R * 1.25;
      s.right = s.top = R * 1.25;
      s.near = 0.1;
      s.far = R * 6 + 30;
      sun.target.position.copy(c);
      sun.position.copy(c).add(new THREE.Vector3(0.45, 1.05, 0.62).add(sun.userData.off).multiplyScalar(R * 2.2));
      s.updateProjectionMatrix();
    }
    this.cast = 4;
  }

  // ------------------------------------------------------------------ places on the screen
  /** `list` = [{el, at: [x, y, z] in mm, part?: id}] or {el, model: id} under a body of the gallery. */
  setPins(list) { this.pins = list; this.touch(3); }

  project(v) { const p = v.clone().project(this.camera); return [((p.x + 1) / 2) * this.W, ((1 - p.y) / 2) * this.H, p.z]; }

  /** A place of the body (mm) in pixels. */
  onScreen(at) { return this.now ? this.project(this.now.axes.localToWorld(new THREE.Vector3(...at))) : [0, 0, 2]; }

  _pinPlace(pin) {
    if (pin.bed !== undefined) return this.plot && this.beds[pin.bed] ? new THREE.Vector3(this.beds[pin.bed].x, -0.6, this.beds[pin.bed].z + 4) : null;
    if (pin.model) {
      const m = this.models[pin.model];
      if (!this.gallery || !m) return null;
      const b = new THREE.Box3().setFromObject(m.whole);
      return new THREE.Vector3((b.min.x + b.max.x) / 2, -0.7, m.group.position.z + 4.4);
    }
    if (!this.now) return null;
    const part = pin.part && this.now.parts?.find((p) => p.userData.id === pin.part);
    if (pin.part) return part?.visible ? part.getWorldPosition(new THREE.Vector3()) : null;
    return this.now.axes.localToWorld(new THREE.Vector3(...pin.at));
  }

  _placePins() {
    for (const pin of this.pins) {
      const v = this._pinPlace(pin), [x, y, z] = v ? this.project(v) : [0, 0, 2];
      pin.el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
      pin.el.style.visibility = z > 1 ? 'hidden' : 'visible';
    }
  }

  _pointer() {
    const el = this.renderer.domElement;
    let down = null, seen = 0;
    const fingers = new Set();                                    // two fingers turn and enlarge, they point at nothing
    el.addEventListener('pointerdown', (e) => { fingers.add(e.pointerId); down = fingers.size > 1 ? null : [e.clientX, e.clientY]; this.finishEntry(); });
    const up = (e) => { fingers.delete(e.pointerId); };
    el.addEventListener('pointercancel', (e) => { up(e); down = null; });
    el.addEventListener('pointerup', (e) => {
      up(e);
      const finger = e.pointerType === 'touch';
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > (finger ? 12 : 6)) return;
      down = null;
      this.onPick?.(this.hit(e.clientX, e.clientY) || (finger ? this._around(e.clientX, e.clientY) : null));
    });
    el.addEventListener('pointermove', (e) => {
      if (e.buttons || performance.now() - seen < 60) return;
      seen = performance.now();
      const h = this.hit(e.clientX, e.clientY);
      el.style.cursor = h ? 'pointer' : 'grab';
      if (this.lit !== (h?.model || null)) { this.lit = h?.model || null; this.touch(12); }
    });
  }

  /** A finger is wider than a thin branch: the nearest thing round it. */
  _around(x, y) {
    for (const r of [8, 16, 24]) for (let i = 0; i < 8; i += 1) { const h = this.hit(x + r * Math.cos(i * Math.PI / 4), y + r * Math.sin(i * Math.PI / 4)); if (h) return h; }
    return null;
  }

  /** What is under the pointer: {model} in the gallery, {part, at} on the body. */
  hit(x, y) {
    const b = this.renderer.domElement.getBoundingClientRect(), m = this.now;
    this.ray.setFromCamera(new THREE.Vector2(((x - b.left) / b.width) * 2 - 1, 1 - ((y - b.top) / b.height) * 2), this.camera);
    const targets = this.gallery ? this.gallery.map((id) => this.models[id].whole) : !m ? [] : m.whole.visible || this.effects.xray ? [m.whole] : (m.parts || []).filter((p) => p.visible);
    const h = this.ray.intersectObjects(targets, false)[0];
    if (!h) return null;
    if (this.gallery) return { model: this.gallery.find((id) => this.models[id].whole === h.object) };
    let at = m.axes.worldToLocal(h.point.clone()).toArray();
    if (m.flexNow > 0 && h.face && m.basePos && h.object === m.whole) {
      const p = m.whole.geometry.attributes.position.array;
      const bp = m.basePos;
      const { a, b: bi, c } = h.face;
      const va = new THREE.Vector3(p[a * 3], p[a * 3 + 1], p[a * 3 + 2]);
      const vb = new THREE.Vector3(p[bi * 3], p[bi * 3 + 1], p[bi * 3 + 2]);
      const vc = new THREE.Vector3(p[c * 3], p[c * 3 + 1], p[c * 3 + 2]);
      const bary = new THREE.Vector3();
      THREE.Triangle.getBarycoord(new THREE.Vector3(...at), va, vb, vc, bary);
      at = [
        bary.x * bp[a * 3] + bary.y * bp[bi * 3] + bary.z * bp[c * 3],
        bary.x * bp[a * 3 + 1] + bary.y * bp[bi * 3 + 1] + bary.z * bp[c * 3 + 1],
        bary.x * bp[a * 3 + 2] + bary.y * bp[bi * 3 + 2] + bary.z * bp[c * 3 + 2],
      ];
    }
    return { part: h.object.userData.id ?? null, at, normal: h.face?.normal.toArray() };
  }

  /** The lines of a body have come: the way it is seen may change. */
  refresh() { if (this.now) this._goals(); this.touch(20); }

  finishEntry() { if (this.entry !== null && this.entry !== undefined) { this.entry = 1; this.touch(3); } }

  picture(width = 480, height = 320) {
    const c = document.createElement('canvas'), src = this.renderer.domElement, k = Math.max(width / src.width, height / src.height), w = src.width * k, h = src.height * k;
    c.width = width;
    c.height = height;
    this._paper(true);
    this.renderer.render(this.scene, this.camera);
    this._paper(false);
    this.touch(2);
    c.getContext('2d').drawImage(src, (width - w) / 2, (height - h) / 2, w, h);
    return c.toDataURL('image/png');
  }

  /** A picture without the panels in mind: the body in the middle, from where the camera stands now. */
  portrait(zoom = 1, width = 1600, height = 1000) {
    const margins = this.margins, shift = { ...this.shift }, at = this.camera.position.clone(), target = this.controls.target.clone(), size = [this.W, this.H], ratio = this.renderer.getPixelRatio(), flight = this.flight, { near, far } = this.camera;
    this.margins = this.shift = { l: 0, r: 0, t: 0, b: 0 };
    [this.W, this.H] = [width, height];
    this.renderer.setPixelRatio(1);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.clearViewOffset();
    this.frame(false, null, zoom);
    this._paper(true);
    this.renderer.render(this.scene, this.camera);
    const out = this.renderer.domElement.toDataURL('image/png');
    this._paper(false);
    [this.W, this.H] = size;
    this.margins = margins;
    this.shift = shift;
    this.renderer.setPixelRatio(ratio);
    this.renderer.setSize(...size, false);
    this.camera.aspect = size[0] / size[1];
    this.camera.position.copy(at);
    this.controls.target.copy(target);
    Object.assign(this.camera, { near, far });
    this.controls.update();
    this.camera.updateProjectionMatrix();
    this.flight = flight;                                          // a camera on its way goes on: the picture was only a glance aside
    this.touch(4);
    return out;
  }

  /** Another size of the picture for as long as a film is made; gives the way back. */
  stage(width, height) {
    const was = { margins: this.margins, at: this.camera.position.clone(), target: this.controls.target.clone(), ratio: this.renderer.getPixelRatio() };
    this.setEffects({});
    if (this.layer !== 'form') this.setLayer('form');
    this.margins = { l: 0, r: 0, t: 0, b: 0 };
    this.shift = { ...this.margins };
    this.renderer.setPixelRatio(1);
    this.renderer.setSize(width, height, false);
    [this.W, this.H] = [width, height];
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.frame(false);
    this.staged = true;
    this._paper(true);
    return () => {
      this.staged = false;
      this._paper(false);
      this.film = null;
      this.setEffects({});
      this.renderer.setPixelRatio(was.ratio);
      this.margins = was.margins;
      this.resize();
      this.camera.position.copy(was.at);
      this.controls.target.copy(was.target);
      this.controls.update();
      this.frame(false);
    };
  }

  /** turn: once round; growth: from the supports, then round; cut: through the body and back. Resolves at the end. */
  play(what, seconds) {
    if (what === 'growth') { this.setEffects({ growth: true }); this.growing = false; this.grown = 0; }
    if (what === 'cut') { this.setEffects({ cut: { axis: 'x' } }); this.cutting = false; this.cutAt = 1; }
    return new Promise((done) => { this.film = { what, seconds, at: performance.now(), turn: 0, done }; this.touch(6); });
  }

  _film(t) {
    const f = this.film, k = Math.min(1, (t - f.at) / 1000 / f.seconds), grow = f.what === 'growth' ? 0.45 : 0;
    if (grow) this.grown = Math.min(1, k / grow);
    if (f.what === 'cut') this.cutAt = 0.57 + 0.43 * Math.cos(2 * Math.PI * k);          // some of the body always stays in the picture
    const turn = 2 * Math.PI * (f.what === 'cut' ? 0.12 * Math.sin(2 * Math.PI * k) : ease(Math.max(0, (k - grow) / (1 - grow)))), v = this.camera.position.clone().sub(this.controls.target).applyAxisAngle(new THREE.Vector3(0, 1, 0), turn - f.turn);
    f.turn = turn;
    this.camera.position.copy(this.controls.target).add(v);
    this.camera.lookAt(this.controls.target);
    this.touch(3);
    if (k >= 1) { this.film = null; f.done(); }
  }

  // ------------------------------------------------------------------ every frame
  _frame(t) {
    const dt = Math.min(0.2, (t - this.last) / 1000), real = (t - this.last) / 1000, m = this.now;
    let moving = false;
    this.last = t;
    const near = (a, b, tau) => { const n = a + (b - a) * follow(dt, tau); if (Math.abs(n - b) < 0.0008) return b; moving = true; return n; };
    if (this.flight) {
      const f = this.flight;
      f.t = Math.min(1, f.t + Math.min(0.2, real) / 0.95);            // a slow computer sees fewer pictures, not a longer way
      const k = 1 - (1 - f.t) ** 3.4, mix = (q) => f.from[q] + (f.to[q] - f.from[q]) * k;
      this.controls.target.lerpVectors(f.start, f.mid, k);
      this.camera.position.setFromSpherical(new THREE.Spherical(mix('radius'), mix('phi'), mix('theta'))).add(this.controls.target);
      this.camera.lookAt(this.controls.target);
      this.camera.updateProjectionMatrix();
      if (f.t >= 1) this.flight = null;
      moving = true;
    }
    if (this.film) this._film(t);
    this._below();
    for (const k of ['l', 'r', 't', 'b']) this.shift[k] = near(this.shift[k], this.margins[k], 0.16);
    this.camera.setViewOffset(this.W, this.H, -(this.shift.l - this.shift.r) / 2, -(this.shift.t - this.shift.b) / 2, this.W, this.H);
    const paint = (mesh) => { const { u, goal } = mesh.material.userData; u.uStress.value = near(u.uStress.value, goal.stress, 0.22); u.uGrey.value = near(u.uGrey.value, goal.grey, 0.12); u.uGlow.value = near(u.uGlow.value, goal.glow, 0.12); };
    if (this.staging && this.staging.tick(Math.min(0.2, real), this.H * this.renderer.getPixelRatio(), Math.tan((this.camera.fov * Math.PI) / 360))) moving = true;
    if (this.leaving) {
      const q = this.leaving;
      q.t = Math.min(1, q.t + Math.min(0.2, real) / 1.1);
      q.m.whole.material.opacity = (1 - q.t) ** 1.5;
      if (q.t >= 1) { q.m.dispose(); this.leaving = null; }
      moving = true;
    }
    if (m) {
      if (m.figure) { m.figure.visible = this.layer === 'form' && !this.focused; const v = this.camera.position.clone().sub(this.controls.target); m.figure.rotation.z = Math.atan2(v.x, v.z); }
      paint(m.whole);
      for (const p of m.parts || []) {
        paint(p);
        if (!p.visible) continue;
        const { to } = p.userData;
        if (p.position.distanceToSquared(to.p) > 0.02 || p.quaternion.angleTo(to.q) > 0.002) { const k = follow(dt, 0.2); p.position.lerp(to.p, k); p.quaternion.slerp(to.q, k); moving = true; } else { p.position.copy(to.p); p.quaternion.copy(to.q); }
      }
      if (m.arrows && !this.opening) { m.arrowLook.opacity = near(m.arrowLook.opacity, (this.layer === 'forces' || this.pull) && !this.focused ? 1 : 0, 0.16); m.arrows.visible = m.arrowLook.opacity > 0.01; if (m.stands) m.stands.visible = Boolean(this.pull) && m.arrows.visible; if (m.lines) m.lines.visible = Boolean(this.lined) && this.entry === null; }
      if (this.opening) { this.opening.frame(real); moving = true; } else if (this._effects(m, dt, real)) moving = true;
    } else for (const id of this.gallery || []) {
      const q = this.models[id];
      q.goal.glow = this.marked?.includes(id) ? 0.3 : this.lit === id ? 0.16 : 0;
      paint(q.whole);
      if (q.sprout !== null && q.sprout !== undefined) { q.sprout = Math.min(1, q.sprout + Math.min(0.2, real) / 2.2); q.u.uFront.value = q.sprout >= 1 ? 2 : 1.2 * ease(q.sprout); if (q.sprout >= 1) q.sprout = null; moving = true; }
    }
    this.controls.autoRotate = Boolean(this.effects.spin) && !this.flight;
    this.controls.maxPolarAngle = this.now ? 3.05 : 1.62;           // a body may be seen from below; in the gallery the names would lie on the bodies
    if (this.controls.enabled && !this.flight && !this.opening) this.controls.update(dt);
    if (m?.lines?.visible && !CALM && !this.opening && !this.tired && t - (this.beat || 0) > (this.flow ? 48 : 30)) {      // the light runs along the lines twenty times a second, a slow computer lets it rest
      const wait = t - (this.beat || t);
      this.beat = t;
      m.clock.value = t / 1000;
      this.slow = wait > 160 && wait < 2000 ? (this.slow || 0) + 1 : 0;
      if (this.slow > 8) this.tired = true;
      this.touch(1, false);
    }
    if (moving) this.touch(2);
    this.still = !moving && !this.flight;
    if (this.dirty > 0) { this.dirty -= 1; if (this.cast > 0) { this.cast -= 1; this.renderer.shadowMap.needsUpdate = true; } this.renderer.render(this.scene, this.camera); this._placePins(); this.afterFrame?.(); }
  }

  /** Seen from below, the body is lit from the side of the eye. */
  _below() {
    const way = this.camera.position.clone().sub(this.controls.target).normalize();
    this.under.intensity = 1.9 * Math.min(1, Math.max(0, -way.y * 2.2));
    if (!this.under.intensity) return;
    this.under.target.position.copy(this.controls.target);
    this.under.position.copy(this.controls.target).addScaledVector(way.add(new THREE.Vector3(0.35, 0, 0.2)), 10);
  }

  _effects(m, dt, real) {
    const e = this.effects;
    let moving = false;
    if (this.entry !== null && this.entry !== undefined) {
      this.entry = Math.min(1, this.entry + Math.min(0.2, real) / 1.5);
      m.u.uFront.value = this.entry >= 1 ? 2 : 1.2 * ease(this.entry);
      if (this.entry >= 1) this.entry = null;
      moving = true;
    } else if (e.growth) {
      if (this.growing) { this.grown = Math.min(1, (this.grown ?? 0) + dt / 4.5); if (this.grown >= 1) this.growing = false; this.onGrown?.(this.grown); moving = true; }
      m.u.uFront.value = (this.grown ?? 1) >= 1 ? 2 : 1.2 * this.grown;
    } else m.u.uFront.value = 2;
    if (m.glass) m.glass.visible = m.glazed && m.u.uFront.value > 1.2;      // glass comes when the walls are there
    if (m.xray?.visible) m.xray.material.uniforms.uPower.value = e.xray ? 1 : m.u.uFront.value > 1.2 ? 0 : 0.3;
    if (e.cut && m.whole.material.clippingPlanes) {
      if (this.cutting) { this.cutTime = (this.cutTime || 0) + dt * 0.9; this.cutAt = 0.5 + 0.5 * Math.cos(this.cutTime); this.onCut?.(this.cutAt); moving = true; }
      const s = m.scale, b = m.box, plane = m.whole.material.clippingPlanes[0], w = this.cutAt * 1.004 - 0.002, half = (k) => ((b.max[k] - b.min[k]) / 2) * s;
      if (e.cut.axis === 'z') plane.set(new THREE.Vector3(0, -1, 0), (b.max.z - b.min.z) * s * w);
      if (e.cut.axis === 'x') plane.set(new THREE.Vector3(this.side.x, 0, 0), half('x') * (2 * w - 1));
      if (e.cut.axis === 'y') plane.set(new THREE.Vector3(0, 0, this.side.y), half('y') * (2 * w - 1));
      m.u.uPlane.value.set(plane.normal.x, plane.normal.y, plane.normal.z, plane.constant);
    }
    if (this.flexing && m.flexing) {
      if (this.flexHeld || CALM) {
        if (m.flexNow !== 1) m.setFlexPhase(1, 0.4);
      } else {
        this.flexTime = (this.flexTime || 0) + dt;
        const k = 0.5 - 0.5 * Math.cos(this.flexTime * 0.95);          // one breath takes over six seconds
        const pulse = 0.5 + 0.5 * Math.sin(this.flexTime * 1.9);
        m.setFlexPhase(k, pulse);
        this.touch(1, false);
        moving = true;
      }
    }
    return moving;
  }
}

export { BONE, CALM, ease };

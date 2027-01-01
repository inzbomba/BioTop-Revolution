/** One body in the scene: its surface, parts, arrows of the forces, force lines and the drawing beside a detail. Sizes in mm, z up, as in the program. */
import * as THREE from 'three';
import { graphite, BONE, bodyMaterial, glassMaterial, lineMaterials, shadowMaterial, xrayMaterial } from './materials.js';

const TYPES = { int16: Int16Array, uint16: Uint16Array, uint32: Uint32Array, uint8: Uint8Array, float32: Float32Array };
/** Colours of parts: quiet, and told apart also side by side. */
const PART_COLORS = ['#d9a441', '#5b9aa8', '#c96f5b', '#8fae6b', '#9b84b8', '#e0c7a0', '#4f8f7b', '#d08aa0', '#7f97c9', '#b98a55'];
export const partColor = (i) => PART_COLORS[(i * 3) % PART_COLORS.length];
/** The colour of the material as the eye can still tell its shape: the blackest ones a little lighter. */
export function seen(hex) { const c = new THREE.Color(hex || BONE), q = {}; c.getHSL(q); return dark(c) ? c.setHSL(q.h, Math.min(q.s, 0.25), 0.065 + q.l * 0.2) : c; }
/** Graphite, carbon and other black stuffs: they live by the light along their edges, not by a lighter grey. */
export function dark(hex) { const q = {}; new THREE.Color(hex || BONE).getHSL(q); return q.l < 0.34; }
const V = (a) => new THREE.Vector3(...a);
const FEW = 13;                                                      // lines of each kind in the living view
/** Pulling and pressing: loud on a dark and on a bright ground, then the same in a whisper. */
const LINES = [['tension', '#dba06a', '#9a5526', '#ecd9bf', '#a88462'], ['compression', '#7cc0d6', '#1f6f86', '#cdeaf0', '#4f8ea1']];

/** The binary answer of the server (biotopo/web/atlas.py: pack) -> {…header, blocks: {name: typed array}}. */
export function unpack(buffer) {
  const size = new DataView(buffer).getUint32(0, true), head = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, size))), blocks = {};
  for (const [name, [type, at, count]] of Object.entries(head.blocks)) blocks[name] = new TYPES[type](buffer, 4 + size + at, count);
  return { ...head, blocks };
}

function geometry(data, position, index, stress, growth) {
  const n = position.length / 3, xyz = new Float32Array(position.length), g = new THREE.BufferGeometry();
  for (let i = 0; i < position.length; i += 1) xyz[i] = ((position[i] + 32767) / 65534) * data.size + data.lo[i % 3];
  g.setAttribute('position', new THREE.BufferAttribute(xyz, 3));
  g.setAttribute('stress', stress ? new THREE.BufferAttribute(stress, 1, true) : new THREE.BufferAttribute(new Float32Array(n), 1));
  g.setAttribute('growth', growth ? new THREE.BufferAttribute(growth, 1, true) : new THREE.BufferAttribute(new Float32Array(n), 1));
  g.setIndex(new THREE.BufferAttribute(index, 1));
  g.computeVertexNormals();
  g.computeBoundingBox();
  return g;
}

export class Model {
  /** `data`: see `unpack`; `data.look`: [angle round, angle up] of the first view. */
  constructor(id, data) {
    const { blocks: b } = data, g = geometry(data, b.position, b.index, b.stress, b.growth), box = g.boundingBox, c = box.getCenter(new THREE.Vector3());
    this.id = id;
    this.data = data;
    this.box = box;
    this.center = c;
    this.size = Math.max(...box.getSize(new THREE.Vector3()).toArray());
    this.scale = 10 / this.size;                                  // every body is ten units large in the scene
    this.look = data.look || [0.62, 0.26];
    this.growing = Boolean(b.growth);
    this.group = new THREE.Group();
    this.axes = new THREE.Group();                                // from mm and z up to the scene
    this.axes.rotation.x = -Math.PI / 2;
    this.axes.scale.setScalar(this.scale);
    this.axes.position.set(-c.x * this.scale, -box.min.z * this.scale, c.y * this.scale);
    this.group.add(this.axes);
    this.whole = new THREE.Mesh(g, bodyMaterial(seen(data.color), this.size, dark(data.color)));
    this.whole.castShadow = this.whole.receiveShadow = true;
    this.whole.customDepthMaterial = shadowMaterial(this.u);
    this.axes.add(this.whole);
    if (b.glass_position) {                                       // panes of the windows: only in the picture, never in the file
      this.glass = new THREE.Mesh(geometry(data, b.glass_position, b.glass_index), glassMaterial());
      this.glass.renderOrder = 1;
      this.axes.add(this.glass);
    }
    this.flexing = Boolean(b.disp && data.disp_max_mm > 0 && b.disp.length === g.attributes.position.array.length);
    this.flexNow = 0;
    this.flexMag = 1;
    this.flexAmpMm = 0;
    this.dispMaxMm = this.flexing ? Number(data.disp_max_mm) : 0;
    this.dispReportedMm = this.flexing ? Number(data.disp_reported_mm || data.disp_max_mm) : 0;
    this.hotspotMm = Array.isArray(data.hotspot_mm) && data.hotspot_mm.length === 3 ? data.hotspot_mm.map(Number) : null;
    this.hotspotDisp = null;
    this.basePos = this.flexing ? new Float32Array(g.attributes.position.array) : null;
    this.dispQ = this.flexing ? b.disp : null;
    this.ghost = null;
    this.beacon = null;
    if (this.flexing) this.setFlexScale(1);
    this.parts = null;
    this.group.visible = false;
  }

  /** How many times the true bending is enlarged for the eye: a whole number that is also said on the screen. A quiet movement, about 2% of the thing,
      so that wood does not look like rubber; `plain` (the user asked) shows it three times stronger. What bends more than that by itself is shown as it is. */
  setFlexScale(modelScale = 1, plain = false) {
    if (!this.flexing || !this.dispMaxMm) return;
    const ms = Math.max(1, Number(modelScale) || 1);
    const realSpanMm = this.size * ms;
    this.flexMag = Math.max(1, Math.min(2000, Math.round(((plain ? 0.06 : 0.02) * realSpanMm) / this.dispMaxMm)));
    this.flexAmpMm = (this.dispMaxMm / ms) * this.flexMag;
  }

  /** Translucent bone-sage resting silhouette sharing `basePos` & `index` (zero duplicate buffer). */
  ghostMesh(day = false) {
    if (!this.flexing || !this.basePos) return null;
    if (!this.ghost) {
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.BufferAttribute(this.basePos, 3));
      g.setIndex(this.whole.geometry.index);
      g.computeVertexNormals();
      const mat = new THREE.MeshStandardMaterial({
        color: day ? '#5d858c' : '#b8d4cf',
        transparent: true,
        opacity: day ? 0.18 : 0.17,
        depthWrite: false,
        roughness: 0.9,
        metalness: 0.0,
      });
      this.ghost = new THREE.Mesh(g, mat);
      this.ghost.visible = false;
      this.axes.add(this.ghost);
    } else {
      this.ghost.material.color.set(day ? '#5d858c' : '#b8d4cf');
      this.ghost.material.opacity = day ? 0.18 : 0.17;
    }
    return this.ghost;
  }

  /** Pulsing warm amber/terracotta beacon at `hotspot_mm` (weakest place). Zero purple. */
  hotspotBeacon() {
    if (!this.hotspotMm) return null;
    if (!this.beacon) {
      const grp = new THREE.Group();
      const r = Math.max(0.014 * this.size, 1.0);
      const core = new THREE.Mesh(
        new THREE.SphereGeometry(r, 18, 18),
        new THREE.MeshBasicMaterial({ color: '#e8a85c', depthTest: false, toneMapped: false })
      );
      const halo = new THREE.Mesh(
        new THREE.SphereGeometry(r * 2.1, 18, 18),
        new THREE.MeshBasicMaterial({ color: '#c85f4b', transparent: true, opacity: 0.42, depthTest: false, depthWrite: false, toneMapped: false })
      );
      core.renderOrder = 6;
      halo.renderOrder = 5;
      grp.add(halo, core);
      grp.userData = { halo };
      grp.visible = false;
      grp.position.set(this.hotspotMm[0], this.hotspotMm[1], this.hotspotMm[2]);
      if (this.basePos && this.dispQ) {
        let best = 0;
        let near = Infinity;
        const p = this.basePos;
        for (let i = 0; i < p.length; i += 3) {
          const d = (p[i] - this.hotspotMm[0]) ** 2 + (p[i + 1] - this.hotspotMm[1]) ** 2 + (p[i + 2] - this.hotspotMm[2]) ** 2;
          if (d < near) { near = d; best = i; }
        }
        this.hotspotDisp = [this.dispQ[best] / 32767, this.dispQ[best + 1] / 32767, this.dispQ[best + 2] / 32767];
      }
      this.beacon = grp;
      this.axes.add(grp);
    }
    return this.beacon;
  }

  /** Apply elastic deflection phase `k in [0, 1]` and weakest-spot pulse `pulse in [0, 1]`. */
  setFlexPhase(k, pulse = 0) {
    if (!this.flexing || !this.basePos || !this.dispQ) return;
    const clamped = Math.max(0, Math.min(1, Number(k) || 0));
    if (clamped === 0 && this.flexNow === 0) return;
    this.flexNow = clamped;
    const pos = this.whole.geometry.attributes.position.array;
    if (clamped === 0) {
      pos.set(this.basePos);
    } else {
      const s = (this.flexAmpMm * clamped) / 32767;
      const base = this.basePos;
      const dq = this.dispQ;
      for (let i = 0; i < pos.length; i += 1) pos[i] = base[i] + dq[i] * s;
    }
    this.whole.geometry.attributes.position.needsUpdate = true;       // the light stays as on the resting body: so small a movement does not turn it, and nothing flickers
    if (this.beacon && this.hotspotMm) {
      const hd = this.hotspotDisp || [0, 0, 0];
      const a = this.flexAmpMm * clamped;
      this.beacon.position.set(this.hotspotMm[0] + hd[0] * a, this.hotspotMm[1] + hd[1] * a, this.hotspotMm[2] + hd[2] * a);
      const halo = this.beacon.userData.halo;
      if (halo) {
        const sc = 0.88 + 0.55 * pulse;
        halo.scale.setScalar(sc);
        halo.material.opacity = 0.22 + 0.36 * (1 - pulse);
      }
    }
  }

  /** The vertex nearest to a place, so that a label points at the body and not at the air beside it. */
  nearest(at) {
    const p = this.whole.geometry.attributes.position.array;
    let best = 0, near = Infinity;
    for (let i = 0; i < p.length; i += 3) { const d = (p[i] - at[0]) ** 2 + (p[i + 1] - at[1]) ** 2 + (p[i + 2] - at[2]) ** 2; if (d < near) { near = d; best = i; } }
    return [p[best], p[best + 1], p[best + 2]];
  }

  paint(hex) { const c = seen(hex); if (this.whole.material.color.equals(c)) return false; this.whole.material.color.copy(c); graphite(this.whole.material, dark(hex)); return true; }

  get u() { return this.whole.material.userData.u; }
  get goal() { return this.whole.material.userData.goal; }

  dispose() {
    this.group.removeFromParent();
    this.group.traverse((o) => { o.geometry?.dispose(); for (const m of [o.material].flat()) m?.dispose(); });
  }

  /** Parts of the divided body; each mesh stands round its own middle, so that it can turn. */
  setParts(data) {
    this.dropParts();
    this.parts = data.parts.map(({ id }, i) => {
      const g = geometry(data, data.blocks[`position${id}`], data.blocks[`index${id}`]), c = g.boundingBox.getCenter(new THREE.Vector3());
      g.translate(-c.x, -c.y, -c.z);
      g.computeBoundingBox();
      const m = new THREE.Mesh(g, bodyMaterial(partColor(i), this.size));
      m.castShadow = m.receiveShadow = true;
      m.position.copy(c);
      m.visible = false;
      m.userData = { id, home: c, to: { p: c.clone(), q: new THREE.Quaternion() }, half: g.boundingBox.getSize(new THREE.Vector3()).multiplyScalar(0.5) };
      this.axes.add(m);
      return m;
    });
  }

  dropParts() {
    for (const m of this.parts || []) { m.removeFromParent(); m.geometry.dispose(); m.material.dispose(); }
    this.parts = null;
    this.setBeds([], null);
  }

  /** Beds of the printer under the plates: `places` = [[x, y]], `bed` = [width, depth]; `frame`: its edge is seen also through the body. */
  setBeds(places, bed, frame = false) {
    if (this.beds) { this.beds.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); }); this.beds.removeFromParent(); this.beds = null; }
    if (!places.length) return;
    const [w, d] = bed, z = this.box.min.z, raster = Math.max(w, d) > 400 ? 50 : 20, pts = [];
    for (let x = -w / 2; x <= w / 2 + 0.01; x += raster) pts.push(x, -d / 2, 0, x, d / 2, 0);
    for (let y = -d / 2; y <= d / 2 + 0.01; y += raster) pts.push(-w / 2, y, 0, w / 2, y, 0);
    const grid = new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(pts, 3)), slab = new THREE.BoxGeometry(w, d, 5);
    const slabLook = new THREE.MeshStandardMaterial({ color: '#46606c', roughness: 0.85 }), gridLook = new THREE.LineBasicMaterial({ color: '#b4d0d8', transparent: true, opacity: 0.4 });
    this.beds = new THREE.Group();
    this.beds.userData.bed = bed;
    for (const [x, y] of places) {
      const s = new THREE.Mesh(slab, slabLook), l = new THREE.LineSegments(grid, gridLook);
      s.position.set(x, y, z - 2.8);
      s.receiveShadow = true;
      l.position.set(x, y, z + 0.1);
      this.beds.add(s, l);
    }
    if (frame) {
      const wide = Math.max(0.006 * this.size, 0.012 * Math.max(w, d)), look = new THREE.MeshBasicMaterial({ color: '#8fd6de', transparent: true, opacity: 0.85, depthTest: false, toneMapped: false });
      for (const [x, y, a, c] of [[0, -d / 2, w + wide, wide], [0, d / 2, w + wide, wide], [-w / 2, 0, wide, d - wide], [w / 2, 0, wide, d - wide]]) {
        const edge = new THREE.Mesh(new THREE.PlaneGeometry(a, c), look);
        edge.position.set(places[0][0] + x, places[0][1] + y, z + 0.2);
        edge.renderOrder = 5;
        this.beds.add(edge);
      }
    }
    this.axes.add(this.beds);
  }

  /** `list` = [{at, way: direction, k: size 0…1}]; the tip rests on the skin of the body. */
  setArrows(list) {
    this.arrows?.removeFromParent();
    this.arrowLook ??= new THREE.MeshStandardMaterial({ color: '#bfe6ea', roughness: 0.4, emissive: '#5fb4c2', emissiveIntensity: 0.4, transparent: true, opacity: 0 });
    this.arrows = new THREE.Group();
    this.arrows.visible = false;
    const s = this.size, ray = new THREE.Raycaster();
    this.group.updateMatrixWorld(true);
    for (const { at, way, k } of list) {
      const dir = V(way).normalize(), tip = V(at), from = tip.clone().addScaledVector(dir, -1.5 * s), a = new THREE.Group();
      ray.set(this.axes.localToWorld(from.clone()), dir.clone().transformDirection(this.axes.matrixWorld));
      const hit = ray.intersectObject(this.whole, false)[0];
      if (hit) { const p = this.axes.worldToLocal(hit.point.clone()); if (p.distanceTo(tip) < 0.3 * s) tip.copy(p); }
      const long = 0.17 * s * k, shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.0055 * s * k, 0.0055 * s * k, long, 14), this.arrowLook), head = new THREE.Mesh(new THREE.ConeGeometry(0.019 * s * k, 0.05 * s * k, 22), this.arrowLook);
      head.position.y = -0.025 * s * k;
      shaft.position.y = -0.045 * s * k - long / 2;
      a.add(shaft, head);
      a.position.copy(tip);
      a.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
      a.userData = { tip: tip.clone(), dir, reach: 0.23 * s * k };
      this.arrows.add(a);
    }
    this.axes.add(this.arrows);
  }

  /** `lines` = [{mode: tension | compression, mpa, points, phase}]. Thickness follows the stress; pulling is a smooth sinew, pressing a row of vertebrae. */
  setLines(lines, real = false) {
    this.flowing = Boolean(real && lines?.length);                 // the lines come from the check of this very body, so the living view may show them
    this.lines?.removeFromParent();
    this.lines = null;
    if (!lines?.length) return;
    this.front ??= { value: 9 };
    this.clock ??= { value: 0 };
    const s = this.size, top = Math.max(...lines.map((l) => l.mpa), 1e-9), group = new THREE.Group();
    this.lineLook ??= { tension: lineMaterials(this.front, this.clock), compression: lineMaterials(this.front, this.clock) };
    for (const mode of ['tension', 'compression']) {
      const pressed = mode === 'compression', marks = [], out = { position: [], phase: [], way: [], weight: [] }, index = [];
      for (const l of lines.filter((q) => q.mode === mode && q.points.length > 2).sort((a, b) => b.mpa - a.mpa)) {      // the ones that carry most come first
        const curve = new THREE.CatmullRomCurve3(l.points.map(V), false, 'centripetal'), w = Math.sqrt(l.mpa / top), long = curve.getLength() / s;
        const n = Math.min(150, Math.max(12, Math.round(long * (pressed ? 260 : 110)))), tube = new THREE.TubeGeometry(curve, n, s * (0.0005 + 0.0021 * w), 7, false), at = tube.attributes.position.array, base = out.position.length / 3, mid = new THREE.Vector3();
        const phaseAt = (u) => { if (!l.phase) return 1 - u; const q = u * (l.phase.length - 1), i = Math.min(l.phase.length - 2, Math.floor(q)); return l.phase[i] + (l.phase[i + 1] - l.phase[i]) * (q - i); };
        for (let i = 0; i <= n; i += 1) {
          const u = i / n, end = Math.min(1, Math.min(u, 1 - u) * long * 26 + 0.25), bead = pressed ? 0.62 + 0.55 * Math.abs(Math.cos(Math.PI * u * long * 34)) : 1, f = phaseAt(curve.getUtoTmapping(u));
          curve.getPointAt(u, mid);
          for (let j = 0; j <= 7; j += 1) {
            const q = (i * 8 + j) * 3, r = end * bead;
            out.position.push(mid.x + (at[q] - mid.x) * r, mid.y + (at[q + 1] - mid.y) * r, mid.z + (at[q + 2] - mid.z) * r);
            out.phase.push(f); out.way.push(u * long); out.weight.push(w);
          }
        }
        for (const x of tube.index.array) index.push(x + base);
        marks.push(index.length);
        tube.dispose();
      }
      if (!index.length) continue;
      const g = new THREE.BufferGeometry();
      for (const [name, a] of Object.entries(out)) g.setAttribute(name, new THREE.Float32BufferAttribute(a, name === 'position' ? 3 : 1));
      g.setIndex(index);
      g.userData.marks = marks;
      g.computeVertexNormals();
      const front = new THREE.Mesh(g, this.lineLook[mode].solid), behind = new THREE.Mesh(g, this.lineLook[mode].through);
      front.renderOrder = 4;
      behind.renderOrder = 3;
      group.add(behind, front);
    }
    group.visible = false;
    this.lines = group;
    this.axes.add(group);
  }

  /** Where the thing stands: thin rings, shown with the arrows of the forces. `list` = [{at, r}]. */
  setSupports(list) {
    this.stands?.removeFromParent();
    this.arrowLook ??= new THREE.MeshStandardMaterial({ roughness: 0.4, emissiveIntensity: 0.4, transparent: true, opacity: 0 });
    this.stands = new THREE.Group();
    this.stands.visible = false;
    for (const { at, r } of list) { const ring = new THREE.Mesh(new THREE.TorusGeometry(Math.max(r, this.size * 0.012) * 1.15, this.size * 0.0022, 8, 40), this.arrowLook); ring.position.set(...at); this.stands.add(ring); }
    this.axes.add(this.stands);
  }

  /** Slightly clear: only the nearest surface is drawn, a touch of the ground comes through it. */
  clear(share) {
    const look = this.whole.material, on = share < 1;
    if (!this.veil && on) { this.veil = new THREE.Mesh(this.whole.geometry, new THREE.MeshBasicMaterial({ colorWrite: false, side: THREE.DoubleSide })); this.veil.renderOrder = -1; this.axes.add(this.veil); }
    if (this.veil) this.veil.visible = on;
    if (look.transparent !== on) { look.transparent = on; look.needsUpdate = true; }
    look.opacity = share;
  }

  /** How strongly the force lines show: `front` before the surface, `behind` through it. */
  lineShare(front, behind) { for (const l of Object.values(this.lineLook || {})) { l.solid.opacity = front; l.through.opacity = behind; } }

  /** `few`: only the lines that carry most, in quiet colours, so that the form is seen first. */
  quietLines(few, day) {
    this.few = few;
    for (const o of this.lines?.children || []) { const marks = o.geometry.userData.marks || []; o.geometry.setDrawRange(0, few && marks.length > FEW ? marks[FEW - 1] : Infinity); }
    for (const [mode, loud, loudDay, soft, softDay] of LINES) { const look = this.lineLook?.[mode], c = few ? (day ? softDay : soft) : day ? loudDay : loud; if (look) { look.solid.color.set(c); look.solid.emissive.set(c); look.through.color.set(c); } }
  }

  xrayMesh() {
    if (!this.xray) { this.xray = new THREE.Mesh(this.whole.geometry, xrayMaterial()); this.xray.renderOrder = 2; this.xray.visible = false; this.axes.add(this.xray); }
    return this.xray;
  }

  wireMesh() {
    if (!this.wire) { this.wire = new THREE.Mesh(this.whole.geometry, new THREE.MeshBasicMaterial({ wireframe: true, transparent: true, opacity: 0.4, toneMapped: false })); this.wire.visible = false; this.axes.add(this.wire); }
    return this.wire;
  }

  /** Colours of the things drawn over the body follow the background. */
  tint(day) {
    this.arrowLook?.color.set(day ? '#1f6f86' : '#bfe6ea');
    this.arrowLook?.emissive.set(day ? '#0b3440' : '#5fb4c2');
    if (this.xray) { const m = this.xray.material; m.uniforms.uColor.value.set(day ? '#2b5566' : '#cfeaf0'); m.uniforms.uDay.value = day ? 1 : 0; m.blending = day ? THREE.NormalBlending : THREE.AdditiveBlending; }
    this.wire?.material.color.set(day ? '#2f6478' : '#a9d3dc');
    this.quietLines(this.few, day);
  }
}

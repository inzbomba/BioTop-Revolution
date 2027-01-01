/** The stage: what the program has before there is a body. Arrows of the forces, the curves of the design, the field of the calculation cell by cell. Nothing is invented: every piece comes from the program. */
import * as THREE from 'three';
import { CALM, RAMP_GLSL } from './materials.js';

const V = (a) => new THREE.Vector3(...a);
const UP = new THREE.Vector3(0, 0, 1);

/** A band or a tube along a line: at every point its middle, the width and the thickness. */
function sweep(points, half, thick, normal, round) {
  const curve = points.length > 1 ? new THREE.CatmullRomCurve3(points, false, 'centripetal') : null;
  if (!curve) return null;
  const n = Math.min(64, Math.max(10, points.length * 9)), ring = round ? 9 : 4, pos = [], index = [], mid = new THREE.Vector3();
  for (let i = 0; i <= n; i += 1) {
    const u = i / n, t = curve.getTangentAt(u).normalize(), side = new THREE.Vector3().crossVectors(t, normal);
    if (side.lengthSq() < 1e-6) side.crossVectors(t, new THREE.Vector3(1, 0, 0));
    side.normalize();
    const over = new THREE.Vector3().crossVectors(side, t).normalize(), w = half[0] + (half[1] - half[0]) * u, h = thick[0] + (thick[1] - thick[0]) * u;
    curve.getPointAt(u, mid);
    for (let j = 0; j < ring; j += 1) {
      const a = round ? (2 * Math.PI * j) / ring : [0.5, 2.64, 3.64, 5.78][j], c = round ? Math.cos(a) : Math.sign(Math.cos(a)), s = round ? Math.sin(a) : Math.sign(Math.sin(a));
      const p = mid.clone().addScaledVector(side, c * w).addScaledVector(over, s * h);
      pos.push(p.x, p.y, p.z);
    }
  }
  for (let i = 0; i < n; i += 1) for (let j = 0; j < ring; j += 1) { const a = i * ring + j, b = i * ring + ((j + 1) % ring); index.push(a, b, a + ring, b, b + ring, a + ring); }
  const g = new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setIndex(index);
  g.computeVertexNormals();
  return { surface: g, line: new THREE.BufferGeometry().setFromPoints(curve.getPoints(n)) };
}
function shell(d) {                                                  // a roof given as heights over a grid
  const q = d?.grid, dx = q?.h_mm, z = d?.z_mid_mm;
  if (!dx || !z?.length) return null;
  const nx = z.length, ny = z[0].length, flat = z.flat();
  const pos = [], index = [];
  for (let i = 0; i < nx; i += 1) for (let j = 0; j < ny; j += 1) pos.push(q.x0_mm + i * dx, q.y0_mm + j * dx, flat[i * ny + j] ?? 0);
  for (let i = 0; i < nx - 1; i += 1) for (let j = 0; j < ny - 1; j += 1) { const a = i * ny + j, q4 = [a, a + 1, a + ny, a + ny + 1]; if (q4.every((k) => flat[k] !== null)) index.push(a, a + 1, a + ny, a + 1, a + ny + 1, a + ny); }          // where there is no roof the grid is empty
  const g = new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setIndex(index);
  g.computeVertexNormals();
  return { surface: g };
}
function wall(d) {
  const o = d?.outline_uv_mm;
  if (!o || !d.origin_mm) return null;
  const at = ([u, v]) => V(d.origin_mm).addScaledVector(V(d.u), u).addScaledVector(V(d.v), v), pts = o.map(at);
  return { line: new THREE.BufferGeometry().setFromPoints([...pts, pts[0]]) };
}
function limb(s) {
  const pts = s.points.map(V), w = [(s.width_start || 2 * s.radius_start) / 2, (s.width_end || 2 * s.radius_end) / 2], t = [(s.thickness_start || 2 * s.radius_start * s.flatten_z) / 2, (s.thickness_end || 2 * s.radius_end * s.flatten_z) / 2], n = s.plane_normal ? V(s.plane_normal).normalize() : UP;
  if (s.kind === 'cutout') return null;
  if (s.kind === 'shell') return shell(s.shell_data);
  if (s.kind === 'wall') return wall(s.wall_data);
  if (s.kind === 'ring') {
    if (!pts.length) return null;
    const g = new THREE.TorusGeometry(s.radius_start, s.radius_end, 8, 48);
    g.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(UP, pts[1] ? pts[1].clone().normalize() : UP));
    g.translate(pts[0].x, pts[0].y, pts[0].z);
    return { surface: g };
  }
  const flat = s.kind === 'plate' || w[0] > 2.2 * t[0];
  return sweep(pts, w, flat ? t : [s.radius_start, s.radius_end], n, !flat);
}

export class Stage {
  /** `spec`: the design (or {bounding_box_mm} when only the forces are known); `arrows`: [{at, way, k}]. */
  constructor(spec, arrows, day) {
    const [w, d, h] = spec.bounding_box_mm, [cx, cy, cz] = spec.bounding_box_center_mm || [0, 0, 0];
    this.box = new THREE.Box3(new THREE.Vector3(cx - w / 2, cy - d / 2, cz - h / 2), new THREE.Vector3(cx + w / 2, cy + d / 2, cz + h / 2));
    this.size = Math.max(w, d, h);
    this.scale = 10 / this.size;
    this.group = new THREE.Group();
    this.axes = new THREE.Group();
    this.axes.rotation.x = -Math.PI / 2;
    this.axes.scale.setScalar(this.scale);
    this.axes.position.set(-cx * this.scale, -this.box.min.z * this.scale, cy * this.scale);
    this.group.add(this.axes);
    this.skin = new THREE.MeshStandardMaterial({ roughness: 0.7, transparent: true, opacity: 0, side: THREE.DoubleSide, depthWrite: false });
    this.vein = new THREE.LineBasicMaterial({ transparent: true, opacity: 0, toneMapped: false });
    this.arrow = new THREE.MeshStandardMaterial({ roughness: 0.4, emissiveIntensity: 0.4, transparent: true, opacity: 0 });
    this.goal = { skin: 0.26, vein: 0.95, arrow: 1, cells: 0 };
    this.arrows = new THREE.Group();
    this.bones = new THREE.Group();
    for (const s of spec.strokes || []) {
      const g = limb(s);
      if (g?.surface) this.bones.add(new THREE.Mesh(g.surface, this.skin));
      if (g?.line) this.bones.add(new THREE.Line(g.line, this.vein));
    }
    for (const z of spec.zones || []) if (['anchor', 'ground_contact'].includes(z.role)) {       // where it stands
      const r = Math.max(z.radius || 0, this.size * 0.012), ring = new THREE.Mesh(new THREE.TorusGeometry(r * 1.15, this.size * 0.0022, 8, 40), this.arrow);
      ring.position.set(...z.center);
      this.bones.add(ring);
    }
    const ray = new THREE.Raycaster(), skins = this.bones.children.filter((o) => o.isMesh && o.material === this.skin);
    this.bones.updateMatrixWorld(true);
    for (const a of arrows) {                                      // a load that lies on whatever is under it comes down to it
      if (a.falls) { ray.set(V(a.at), new THREE.Vector3(0, 0, -1)); const hit = ray.intersectObjects(skins, false)[0]; if (hit) a.at = hit.point.toArray(); }
      this.arrows.add(this._arrow(a));
    }
    this.axes.add(this.bones, this.arrows);
    this.k = 0;
    this.tint(day);
  }

  _arrow({ at, way, k }) {
    const s = this.size, dir = V(way).normalize(), g = new THREE.Group(), long = 0.17 * s * k, shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.0055 * s * k, 0.0055 * s * k, long, 14), this.arrow), head = new THREE.Mesh(new THREE.ConeGeometry(0.019 * s * k, 0.05 * s * k, 22), this.arrow);
    head.position.y = -0.025 * s * k;
    shaft.position.y = -0.045 * s * k - long / 2;
    g.add(shaft, head);
    g.position.set(...at);
    g.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
    return g;
  }

  /** The field of the calculation: `data` as packed by /api/atlas/live/field. */
  setField(data) {
    const { blocks: b, frames } = data, n = b.position.length / 3, xyz = new Float32Array(b.position.length), g = new THREE.BufferGeometry();
    for (let i = 0; i < xyz.length; i += 1) xyz[i] = ((b.position[i] + 32767) / 65534) * data.size + data.lo[i % 3];
    g.setAttribute('position', new THREE.BufferAttribute(xyz, 3));
    g.setAttribute('stress', new THREE.BufferAttribute(b.stress, 1, true));
    g.setAttribute('was', new THREE.BufferAttribute(new Uint8Array(b.full0), 1, true));
    g.setAttribute('is', new THREE.BufferAttribute(new Uint8Array(b.full0), 1, true));
    this.cells?.removeFromParent();
    this.cells?.geometry.dispose();
    this.look ||= new THREE.ShaderMaterial({
      transparent: true, depthWrite: true,
      uniforms: { uK: { value: 0 }, uAll: { value: 0 }, uSize: { value: 1 } },
      vertexShader: `attribute float stress, was, is; uniform float uK, uSize; varying float vStress, vFull;
void main() { vStress = stress; vFull = mix(was, is, uK); vec4 p = modelViewMatrix * vec4(position, 1.0); gl_PointSize = uSize * (.35 + .75 * vFull) / -p.z; gl_Position = projectionMatrix * p; }`,
      fragmentShader: `varying float vStress, vFull; uniform float uAll;\n${RAMP_GLSL}
void main() { vec2 q = gl_PointCoord * 2.0 - 1.0; float r = dot(q, q); if (r > 1.0 || vFull < .12) discard;
  vec3 n = vec3(q.x, -q.y, sqrt(1.0 - r)); float light = .72 + .42 * max(0.0, dot(n, normalize(vec3(.4, .8, .6))));
  gl_FragColor = vec4(ramp(vStress) * light, uAll * smoothstep(.12, .45, vFull));
  #include <colorspace_fragment>
}`,
    });
    this.cells = new THREE.Points(g, this.look);
    this.field = { frames, count: n, blocks: b, at: 0, t: 0, cell: data.cell };
    this.goal.cells = 1;
    this.goal.skin = 0.07;
    this.goal.vein = 0.3;
    this.axes.add(this.cells);
  }

  /** The step of the calculation on the screen: {now, of}; null before there is a field. */
  get moment() { const f = this.field; return f ? { now: f.frames[f.at], of: f.frames.at(-1), last: f.at >= f.frames.length - 1 } : null; }

  _next(i) {
    const f = this.field, g = this.cells.geometry;
    g.attributes.was.array.set(g.attributes.is.array);
    g.attributes.is.array.set(f.blocks[`full${i}`]);
    g.attributes.was.needsUpdate = g.attributes.is.needsUpdate = true;
    f.at = i;
    f.t = 0;
  }

  /** `height`: of the picture in pixels, `tan`: of half the angle of the camera. True while something still moves. */
  tick(dt, height, tan) {
    const near = (a, b) => (CALM ? b : a + (b - a) * (1 - Math.exp(-dt / 0.35)));
    this.skin.opacity = near(this.skin.opacity, this.goal.skin);
    this.vein.opacity = near(this.vein.opacity, this.goal.vein);
    this.arrow.opacity = near(this.arrow.opacity, this.goal.arrow);
    if (this.field) {
      const f = this.field, u = this.look.uniforms;
      u.uAll.value = near(u.uAll.value, this.goal.cells);
      u.uSize.value = (f.cell * this.scale * 1.12 * height) / (2 * tan);
      f.t += dt;
      u.uK.value = CALM ? 1 : Math.min(1, f.t / 0.9);
      if (f.t > (CALM ? 0.4 : 1.15) && f.at < f.frames.length - 1) { this._next(f.at + 1); this.onStep?.(); }
      return f.at < f.frames.length - 1 || f.t < 1.6;
    }
    return this.arrow.opacity < 0.99;
  }

  points() { const { min: a, max: b } = this.box, out = []; for (let i = 0; i < 8; i += 1) out.push(new THREE.Vector3(i & 1 ? a.x : b.x, i & 2 ? a.y : b.y, i & 4 ? a.z : b.z).applyMatrix4(this.axes.matrixWorld)); return out; }

  tint(day) {
    this.skin.color.set(day ? '#5d8ea0' : '#a9dbe0');
    this.vein.color.set(day ? '#1f6f86' : '#cfeef2');
    this.arrow.color.set(day ? '#1f6f86' : '#bfe6ea');
    this.arrow.emissive.set(day ? '#0b3440' : '#5fb4c2');
  }

  dispose() { this.group.removeFromParent(); this.group.traverse((o) => o.geometry?.dispose()); for (const m of [this.skin, this.vein, this.arrow, this.look]) m?.dispose(); }
}

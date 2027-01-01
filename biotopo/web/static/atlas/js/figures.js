/** A person or a hand beside the body, in its true size, so that the eye knows how large the thing is. Soft outlines: living bodies have no corners. */
import * as THREE from 'three';

const mirror = (half) => [...half, ...half.slice(0, -1).reverse().map(([x, z]) => [-x, z])];
/** Outlines in mm, from the ground up. A person of 175 cm, a hand of 18.5 cm. */
const OUTLINE = {
  person: mirror([[0, 800], [22, 700], [30, 480], [42, 90], [36, 14], [92, 2], [140, 16], [112, 90], [126, 450], [160, 760], [168, 900], [142, 1080], [168, 1260], [182, 1310], [200, 1180], [214, 980], [212, 820], [226, 742], [252, 760], [262, 860], [262, 1000], [252, 1200], [238, 1360], [186, 1446], [78, 1482], [54, 1524], [88, 1590], [92, 1670], [62, 1732], [0, 1750]]),
  hand: [[-26, 0], [-29, 34], [-42, 58], [-66, 92], [-75, 108], [-66, 116], [-52, 104], [-39, 88], [-40, 118], [-43, 148], [-37, 166], [-28, 164], [-24, 144], [-21, 112], [-19, 146], [-15, 178], [-5, 185], [3, 176], [4, 146], [6, 112], [10, 142], [15, 168], [24, 172], [29, 158], [27, 132], [27, 104], [33, 124], [40, 142], [48, 139], [49, 122], [44, 92], [42, 56], [31, 26], [27, 0]],
};
export const HEIGHT = { person: 1750, hand: 185 };

/** The figure stands in the plane of the picture; the scene turns it towards the eye. `k`: 50 for a model 1:50. */
export function figure(kind, k = 1) {
  const curve = new THREE.CatmullRomCurve3(OUTLINE[kind].map(([x, z]) => new THREE.Vector3(x / k, z / k, 0)), true, 'centripetal'), points = curve.getPoints(260).map((p) => new THREE.Vector2(p.x, Math.max(0, p.y)));
  const fill = new THREE.ShapeGeometry(new THREE.Shape(points)), line = new THREE.BufferGeometry().setFromPoints([...points, points[0]].map((p) => new THREE.Vector3(p.x, p.y, 0))), g = new THREE.Group();
  fill.rotateX(Math.PI / 2);
  line.rotateX(Math.PI / 2);
  g.add(new THREE.Mesh(fill, new THREE.MeshBasicMaterial({ color: '#7fbfca', transparent: true, opacity: 0.34, side: THREE.DoubleSide, depthWrite: false, toneMapped: false })), new THREE.Line(line, new THREE.LineBasicMaterial({ color: '#7fbfca', toneMapped: false })));
  g.userData = { kind, height: HEIGHT[kind] / k, half: Math.max(...OUTLINE[kind].map(([x]) => Math.abs(x))) / k };
  return g;
}

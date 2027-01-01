/** Surfaces of the Atlas: the body (stress, growth, cut), x-ray, force lines. Colours: living matter under soft light, no neon. */
import * as THREE from 'three';

export const CALM = matchMedia('(prefers-reduced-motion: reduce)').matches;
export const BONE = '#e8e2d4';
/** From places that rest to places that work hard; the same steps are in the legend (atlas.css). */
const RAMP = [[0, '#3f86a0'], [0.3, '#7dbba6'], [0.55, '#e2d59c'], [0.78, '#da9a66'], [1, '#c25a4e']];

const vec = (hex) => { const c = new THREE.Color(hex); return `vec3(${c.r.toFixed(4)}, ${c.g.toFixed(4)}, ${c.b.toFixed(4)})`; };
export const RAMP_GLSL = `vec3 ramp(float t) {
  vec3 c = ${vec(RAMP[0][1])};
  ${RAMP.slice(1).map(([at, hex], i) => `c = mix(c, ${vec(hex)}, clamp((t - ${RAMP[i][0].toFixed(3)}) / ${(at - RAMP[i][0]).toFixed(3)}, 0.0, 1.0));`).join('\n  ')}
  return c;
}`;

/** The body. `userData.u`: uniforms; `userData.goal`: where the slow ones are heading. */
export function bodyMaterial(color, size, black = false) {
  const u = {
    uStress: { value: 0 }, uQuiet: { value: 0 }, uGrey: { value: 0 }, uGlow: { value: 0 },
    uFront: { value: 2 }, uThin: { value: size * 0.011 },             // growth: how far it has come, how much thinner a young shoot is
    uCut: { value: 0 }, uPlane: { value: new THREE.Vector4() }, uFlesh: { value: new THREE.Color('#9cc3c6').convertLinearToSRGB() },
    uGrain: { value: 1 / size }, uRim: { value: 0 },
  };
  const m = new THREE.MeshStandardMaterial({ color, roughness: 0.74, metalness: 0, side: THREE.DoubleSide });
  m.userData = { u, goal: { stress: 0, grey: 0, glow: 0 } };
  graphite(m, black);
  m.onBeforeCompile = (s) => {
    Object.assign(s.uniforms, u);
    s.vertexShader = s.vertexShader
      .replace('#include <common>', `#include <common>
attribute float stress; attribute float growth; uniform float uFront, uThin;
varying float vStress, vGrowth; varying vec3 vWorld, vOwn;`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
vStress = stress; vGrowth = growth; vOwn = position;
transformed -= objectNormal * uThin * smoothstep(uFront - .20, uFront, growth);
vWorld = (modelMatrix * vec4(transformed, 1.0)).xyz;`);
    s.fragmentShader = s.fragmentShader
      .replace('#include <common>', `#include <common>
varying float vStress, vGrowth; varying vec3 vWorld, vOwn;
uniform float uStress, uQuiet, uGrey, uGlow, uFront, uCut, uGrain, uRim; uniform vec4 uPlane; uniform vec3 uFlesh;
float grain(vec3 p) { return sin(p.x + 1.7 * sin(p.y * .7)) * sin(p.y * 1.1 + sin(p.z * .8)) * sin(p.z * .9 + 1.3 * sin(p.x * .6)); }
${RAMP_GLSL}`)
      .replace('#include <clipping_planes_fragment>', '#include <clipping_planes_fragment>\nif (vGrowth > uFront) discard;')
      .replace('#include <color_fragment>', `#include <color_fragment>
vec3 own = vOwn * uGrain;
diffuseColor.rgb *= 1.0 + grain(own * 9.0) * .06 + grain(own * vec3(60.0, 60.0, 14.0)) * .035;
diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.24, .50, .46), .62 * smoothstep(uFront - .16, uFront - .01, vGrowth)); // a young shoot, then bone
diffuseColor.rgb = mix(diffuseColor.rgb, ramp(vStress), uStress * mix(1.0, smoothstep(.38, .95, vStress), uQuiet));      // in the living view what rests keeps the colour of the material
diffuseColor.rgb = mix(diffuseColor.rgb, vec3(dot(diffuseColor.rgb, vec3(.3, .55, .15))) * .55, uGrey);`)
      .replace('#include <emissivemap_fragment>', '#include <emissivemap_fragment>\ntotalEmissiveRadiance += diffuseColor.rgb * uGlow;\nif (uRim > 0.0) { float edge = 1.0 - abs(dot(normal, normalize(vViewPosition))); totalEmissiveRadiance += vec3(.34, .52, .62) * uRim * (.012 + .42 * pow(edge, 6.0)) * (1.0 - uStress * smoothstep(.38, .95, vStress)); }')
      // where the body is cut, the far wall seen through the cut gets a flat colour of the inside, computed in the plane of the cut
      .replace('#include <dithering_fragment>', `#include <dithering_fragment>
if (uCut > .5 && !gl_FrontFacing) {
  vec3 d = normalize(vWorld - cameraPosition);
  vec3 q = cameraPosition + d * ((-uPlane.w - dot(cameraPosition, uPlane.xyz)) / dot(d, uPlane.xyz));
  float ring = smoothstep(.35, .65, abs(fract((q.x + q.y + q.z) * 3.2) - .5) * 2.0);
  gl_FragColor = vec4(uFlesh * mix(.93, 1.05, ring), 1.0);
}`);
  };
  m.customProgramCacheKey = () => 'atlas-body';
  return m;
}

/** A black stuff: smoother, with a soft cool light along its edges, so that it has depth on a dark ground and on a bright one. */
export function graphite(m, black) { m.roughness = black ? 0.55 : 0.74; m.userData.u.uRim.value = black ? 1 : 0; }

/** The shadow grows together with the body. */
export function shadowMaterial(u) {
  const m = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking, side: THREE.DoubleSide });
  m.onBeforeCompile = (s) => {
    Object.assign(s.uniforms, { uFront: u.uFront, uThin: u.uThin });
    s.vertexShader = `attribute float growth; uniform float uFront, uThin; varying float vGrowth;\n${s.vertexShader.replace('#include <begin_vertex>', `#include <begin_vertex>
vGrowth = growth; transformed -= normal * uThin * smoothstep(uFront - .20, uFront, growth);`)}`;
    s.fragmentShader = `uniform float uFront; varying float vGrowth;\n${s.fragmentShader.replace('#include <clipping_planes_fragment>', '#include <clipping_planes_fragment>\nif (vGrowth > uFront) discard;')}`;
  };
  return m;
}

/** A pane of a window: a quiet film of light, so that a closed wall looks closed. */
export const glassMaterial = () => new THREE.MeshStandardMaterial({ color: '#bcd8e0', roughness: 0.12, metalness: 0, transparent: true, opacity: 0.34, side: THREE.DoubleSide, depthWrite: false });

/** X-ray: edges stronger than the middle; light is added on a dark background, taken away on a bright one. */
export function xrayMaterial() {
  return new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, side: THREE.DoubleSide,
    uniforms: { uColor: { value: new THREE.Color() }, uPower: { value: 0 }, uDay: { value: 0 } },
    vertexShader: 'varying vec3 vN, vP; void main() { vec4 p = modelViewMatrix * vec4(position, 1.0); vP = -p.xyz; vN = normalMatrix * normal; gl_Position = projectionMatrix * p; }',
    fragmentShader: `varying vec3 vN, vP; uniform vec3 uColor; uniform float uPower, uDay;
void main() {
  float rim = pow(1.0 - abs(dot(normalize(vN), normalize(vP))), 1.7);
  gl_FragColor = vec4(uColor, (uDay > .5 ? .06 + .42 * rim : .045 + .40 * rim) * uPower);
}`,
  });
}

/** Force lines: full in front of the body, dimmed behind its surface. A wave of light runs from the load to the supports; its pace is a convention. */
export function lineMaterials(front, clock) {
  const flowing = (m) => {
    m.onBeforeCompile = (s) => {
      s.uniforms.uFront = front;
      s.uniforms.uClock = clock;
      s.vertexShader = `attribute float phase; attribute float way; attribute float weight; varying float vPhase, vWay, vWeight;\n${s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvPhase = 1.0 - phase; vWay = way; vWeight = weight;')}`;
      s.fragmentShader = `uniform float uFront, uClock; varying float vPhase, vWay, vWeight;\n${s.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>
if (vPhase > uFront) discard;
float wave = .5 + .5 * cos(6.2832 * (vWay * 1.6 - uClock * mix(.34, .15, vWeight)));
diffuseColor.rgb *= mix(.62, 1.22, pow(wave, 2.0));
diffuseColor.a *= smoothstep(uFront, uFront - .09, vPhase) * mix(.7, 1.0, vWeight);`)}`;
    };
    return m;
  };
  return {
    solid: flowing(new THREE.MeshStandardMaterial({ roughness: 0.6, emissiveIntensity: 0.32, transparent: true })),
    through: flowing(new THREE.MeshBasicMaterial({ toneMapped: false, transparent: true, opacity: 0.42, depthTest: false })),
  };
}

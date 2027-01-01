/** A slider that is a question: its name, the answer now, a small chair that shows what the answer does to a thing, a word at both ends of the rail and one sentence about the effect. */
import { $ } from './core.js';

const mix = (a, b, k) => a + (b - a) * k, clamp = (v) => Math.min(1, Math.max(0, v));
/** The chair from the front, calm and wild: every line is [from, two handles, to]. The same lines bend, so nothing jumps while the slider moves. */
const LINES = {
  left: [[18, 38, 18, 28, 18, 18, 18, 7], [20, 38, 9, 29, 21, 19, 11, 5]], right: [[46, 38, 46, 28, 46, 18, 46, 7], [44, 38, 56, 28, 43, 19, 54, 7]],
  top: [[18, 8, 27, 8, 37, 8, 46, 8], [14, 13, 24, 0, 39, 1, 51, 14]], slat: [[18, 21, 27, 21, 37, 21, 46, 21], [17, 24, 26, 17, 36, 28, 48, 20]],
  hindLeft: [[23, 42, 23, 47, 23, 52, 23, 57], [31, 42, 31, 50, 26, 53, 19, 55]], hindRight: [[41, 42, 41, 47, 41, 52, 41, 57], [33, 42, 33, 50, 39, 53, 46, 55]],
  frontLeft: [[17, 42, 16.7, 48, 16.4, 55, 16, 62], [31, 42, 32, 54, 20, 58, 5, 62]], frontRight: [[47, 42, 47.3, 48, 47.6, 55, 48, 62], [33, 42, 32, 54, 45, 57, 60, 62]],
};
/** They fill the back only when the form is bold. */
const TWIGS = [[32, 37, 31, 30, 34, 16, 32, 5], [32, 30, 27, 26, 24, 20, 21, 10], [32, 27, 37, 24, 41, 18, 43, 10]];
/** `bold` and `thick`: 0…1. */
export function chair(bold, thick) {
  const f = clamp(bold), w = mix(1.7, 6.2, clamp(thick)), n = (v) => v.toFixed(1), path = (p) => `M${n(p[0])} ${n(p[1])}C${p.slice(2).map(n).join(' ')}`, grown = clamp((f - 0.3) / 0.7), dip = mix(0, 4, f);
  const line = (p, width) => `<path d="${path(p)}" stroke-width="${n(width)}"/>`, lines = Object.entries(LINES).map(([id, [calm, wild]]) => line(calm.map((v, i) => mix(v, wild[i], f)), id.startsWith('hind') ? w * 0.8 : w)).join('');
  const twigs = grown > 0.03 ? TWIGS.map((p) => line(p.map((v, i) => mix(p[i % 2], v, grown)), Math.max(1.1, w * 0.6))).join('') : '', deep = mix(1.6, 5, clamp(thick));
  return `<svg class="tiny-chair" viewBox="0 0 64 66" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">${lines}${twigs}<path fill="currentColor" stroke-width="${n(deep)}" d="M20 36Q32 ${n(36 - dip * 0.3)} 44 36L50 41Q32 ${n(41 + dip)} 14 41Z"/></g></svg>`;
}
/** `ends`: the words at the two ends; `picture`: the chair of this answer; `auto`: nobody has answered yet. */
export const question = ({ id, name, ends, value, said, about, picture, auto = false, off = false, back = '' }) => `<label class="asking${auto ? ' auto' : ''}">
  <span class="shows" data-${id}-shows>${picture}</span><span class="name">${name}${back}</span><b class="answer" data-${id}>${said}</b>
  <input type="range" min="0" max="100" step="1" value="${Math.round(value * 100)}" data-in="${id}" data-key="${id}" ${off ? 'disabled' : ''} aria-label="${name} ${ends.join(' … ')}"><span class="ends"><span>${ends[0]}</span><span>${ends[1]}</span></span><small data-${id}-about>${about}</small></label>`;
/** While the slider moves the page is not drawn anew: only the answer, the sentence and the chair change. */
export function answerNow(id, said, about, picture) {
  for (const [q, html] of [[`[data-${id}]`, said], [`[data-${id}-about]`, about], [`[data-${id}-shows]`, picture]]) { const e = $(q); if (e) e.innerHTML = html; }
  $(`[data-in="${id}"]`)?.closest?.('.asking')?.classList.remove('auto');
}

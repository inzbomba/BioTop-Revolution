/** What is inside a body, drawn as a cut through it: the same bone-shaped slice every time, so that the difference between the fillings is seen at once. */
const OUT = 'M9 5C18 1.5 24 5.5 33 4.5S52 2 58 9c5 7 1.5 15 1 22 -.5 8-8 12-17 10.5C33 40 27 44 18 42.5 8 41 2.5 35 4 26 5 18.5 2 9 9 5Z';
const line = (d, w) => `<path d="${d}" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
const dots = (list, open = 0) => list.map(([x, y, r]) => `<circle cx="${x}" cy="${y}" r="${r}" ${open ? `fill="none" stroke="currentColor" stroke-width="${open}"` : 'fill="currentColor"'}/>`).join('');
const range = (n, f) => Array.from({ length: n }, (_, i) => f(i));
const wave = (y, k = 1) => `M-2 ${y}${range(5, (i) => `q3.5 ${(i % 2 ? 5 : -5) * k} 7 0t7 0`).join('')}`;
const grid = (step, f) => range(Math.ceil(66 / step), (i) => range(Math.ceil(46 / step), (j) => f(i * step + (j % 2) * step * 0.5, j * step * 0.9 + 2, i, j))).flat();
/** The holes of a full slice are drawn with the colour of the tile, everything else is the wall itself. */
const FILL = {
  trabecular_bone: () => line('M0 14l12-4 9 8 11-9 10 8 12-7 10 5M0 31l10-5 11 6 10-7 12 7 9-6 12 5M12 10l-2 16M21 18v14M32 9l-1 16M42 17l1 15M54 10l-2 16M10 26l-3 16M21 32l3 12M31 25l3 20M43 32l-2 12M52 26l5 14M32 9V0M12 10L9 0M54 10l2-10M21 18l10 7M42 17l10 9', 2.3),
  tpms_minimal: () => line([9, 18, 27, 36, 45].map((y) => wave(y)).join(''), 2.8),
  cellular_spinodoid: () => dots([[13, 14, 7], [28, 11, 6], [43, 14, 8], [57, 12, 5], [10, 30, 6.5], [23, 26, 6], [35, 28, 6.5], [50, 31, 7.5], [20, 39, 5], [35, 41, 5], [60, 25, 4], [4, 20, 3.5]], 2),
  avian_pneumatic: () => line('M16-2L24 48M34-2l-6 50M42-2l6 50', 2.6),
  hollow_shell: () => '',
  micro_truss: () => line(`${range(5, (i) => `M-2 ${3 + i * 10}H66`).join('')}${range(9, (i) => `M${i * 10 - 16} -7l30 60M${i * 10 - 16} 53l30 -60`).join('')}`, 1.1),
  fgm_field: () => dots(grid(5.2, (x, y) => [x.toFixed(1), y.toFixed(1), Math.max(0.35, 3.2 - x * 0.05).toFixed(2)])),
  fractal_vascular: () => `<rect x="-2" y="-2" width="70" height="50" fill="currentColor"/><g class="void">${line('M-2 24H18', 5)}${line('M18 24L31 14M18 24l13 9', 3.4)}${line('M31 14l12-7M31 14l13 4M31 33l13-5M31 33l12 7', 2.2)}${line('M43 7l12-2M43 7l12 4M44 18l12-2M44 18l12 4M44 28l12-1M44 28l12 4M43 40l12-3', 1.3)}</g>`,
  structural_foam: () => dots(grid(6.2, (x, y) => [x.toFixed(1), y.toFixed(1), 2.5]), 1.2),
  fiber_reinforced_foam: () => `<g opacity=".55">${dots(grid(7, (x, y) => [x.toFixed(1), y.toFixed(1), 2.3]), 1)}</g>${line('M4 38L26 6M16 44L40 5M30 45L54 8M44 44L62 17', 2.3)}`,
  monolithic_solid: () => '<rect x="-2" y="-2" width="70" height="50" fill="currentColor"/>',
};
export const insides = Object.keys(FILL);
/** `id`: the filling (`bionic.internal_core_mode`). The outer wall is the same in all of them. */
export const cutaway = (id) => (FILL[id] ? `<svg class="cutaway" viewBox="0 0 63 46" aria-hidden="true"><clipPath id="cut-${id}"><path d="${OUT}"/></clipPath><path class="hollow" d="${OUT}"/><g clip-path="url(#cut-${id})">${FILL[id]()}</g><path d="${OUT}" fill="none" stroke="currentColor" stroke-width="3"/></svg>` : '');

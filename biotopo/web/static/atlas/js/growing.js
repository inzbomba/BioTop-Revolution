/** Forces on their way to the ground; `share` 0…1: how much of the shape has grown along them. The same picture waits beside the list of forces. */
export function growing(share) {
  const roads = ['M200 40C200 120 200 150 200 200C200 260 130 300 110 400', 'M200 40C200 120 200 150 200 200C200 260 270 300 290 400', 'M200 40C200 130 198 220 200 400', 'M96 40C110 110 190 130 200 200', 'M304 40C290 110 210 130 200 200', 'M200 40C200 120 200 150 200 200C190 270 80 310 52 400', 'M200 40C200 120 200 150 200 200C210 270 320 310 348 400'];
  return `<svg class="growing" viewBox="0 0 400 440" aria-hidden="true">${roads.map((d, i) => `<path class="road" d="${d}"/><path class="flow" pathLength="1" style="stroke-dasharray:${share} 1;animation-delay:${i * -0.7}s;stroke-width:${i < 3 ? 13 : 8}" d="${d}"/><path class="run" pathLength="1" style="animation-delay:${i * -0.55}s" d="${d}"/>`).join('')}
    ${[[200, 1], [96, 0.7], [304, 0.7]].map(([x, k]) => `<path class="arrow" transform="translate(${x} 34) scale(${k})" d="M-5 -34h10v20h9L0 6L-14 -14h9z"/>`).join('')}<path class="floor" d="M30 402h340${Array.from({ length: 26 }, (_, i) => `M${44 + i * 13} 402l-9 14`).join('')}"/></svg>`;
}

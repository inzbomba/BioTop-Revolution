/** How alive the body is: five settings that follow the imagination until somebody moves them. The same numbers are in biotopo/alive.py (tests/test_v18_studio2.py compares them). */
import { L } from './core.js';

/** path: value at [calm 0, 0.30, 0.70, bold 1]; between them a straight line. */
export const AUTO = {
  'bionic.stress_streamline_ribs': [0, 0, 0.35, 0.6], 'bionic.bionic_fenestration': [0, 0, 0.25, 0.45], 'bionic.spatial_freedom': [0, 0, 0, 0],
  'bionic.multiscale_hierarchy': [0, 0, 0.25, 0.5], 'bionic.mattheck_bio_fillet': [0, 0.2, 0.4, 0.7],
};
const AT = [0, 0.3, 0.7, 1];
export function autoValue(path, flair) {
  const v = AUTO[path], f = Math.min(1, Math.max(0, Number(flair) || 0)), i = Math.max(1, AT.findIndex((x) => f <= x));
  return Math.round((v[i - 1] + ((v[i] - v[i - 1]) * (f - AT[i - 1])) / (AT[i] - AT[i - 1])) * 100) / 100;
}
export const word = (flair) => (flair >= 0.71 ? L('śmiała rzeźba', 'a bold sculpture') : flair > 0.3 ? L('żywo', 'lively') : L('spokojnie', 'calm'));

/** How bold the form may be: one slider from calm to a bold sculpture, one number for the program (`bionic.bionic_flair`). */
import { L, acts, changes, inputs, num, remember, set, st } from './core.js';
import { answerNow, chair, question } from './asking.js';
import { nested, put, value } from './settings.js';
import { AUTO, autoValue, word } from './alive.js';

/** From here on the form leads: the strongest model draws it and the program neither smooths nor slims it. */
export const BOLD = 0.71;
const built = () => st.view === 'lab' && !st.fresh;
/** Beside a finished body the slider is the one of its project, and the model that will change it goes by the same number (program.js: modelNow). */
export const followProject = () => { if (built()) st.flair = flairNow(); };
export const flairNow = () => (built() ? Number(value('bionic.bionic_flair') ?? st.flair) : st.flair);
const NAME = () => L('Jak śmiała forma?', 'How bold a form?');
const said = (f) => `${word(f)}<i>, ${num(f * 100)}%</i>`;
const about = (f) => (f >= BOLD ? L('Jak rzeźba: program jej nie poprawia, tylko sprawdza.', 'Like a sculpture: only checked, never corrected.')
  : f > 0.3 ? L('Wygięta i rozgałęziona tam, gdzie rzecz dźwiga.', 'Bent and branching where the thing carries.') : L('Proste, spokojne linie, bez ozdób.', 'Straight, calm lines, no ornament.'));
/** The chair of this question is as thick as the other question says, so that the two pictures are one thing. */
const picture = (f) => { const v = value('bionic.material_purpose'); return chair(f, v === null || v === undefined ? 0.35 : Number(v)); };
export const imagination = () => { const f = flairNow(); return question({ id: 'flair', name: NAME(), ends: [L('spokojna', 'calm'), L('szalona', 'wild')], value: f, said: said(f), about: about(f), picture: picture(f) }); };
/** What goes with every request for a new thing. */
export function wishes() {
  const mine = st.fresh ? nested(st.lab.patch) : {};                 // a start from settings: all that was set there stays the user's
  if (!Object.keys(mine).length) return { manual_overrides: { bionic_flair: st.flair } };
  return { manual_overrides: { ...mine, bionic: { ...mine.bionic, bionic_flair: st.flair } }, own_settings: true };
}
inputs.flair = (v) => { const f = Number(v) / 100; answerNow('flair', said(f), about(f), picture(f)); };
changes.flair = (v) => acts.flair(Number(v) / 100);
acts.flair = (v) => {
  const f = Math.min(1, Math.max(0, Number(v))), was = flairNow();
  if (built()) {                                                     // what followed the imagination so far still follows it
    for (const path of Object.keys(AUTO)) if (value(path) > 0 && Math.abs(value(path) - autoValue(path, was)) < 0.006) put(path, autoValue(path, f));
    put('bionic.bionic_flair', f);
  }
  st.flair = f;
  remember({ flair: f });
  set({});
};

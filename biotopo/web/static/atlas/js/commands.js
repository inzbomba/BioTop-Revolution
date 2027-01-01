/** What MorfoPilot understands by itself, in Polish and English: settings by their names on the screen, ways of looking, a few works. Anything else goes to the assistant of the program. */
import { L, acts, modelScale, num, st } from './core.js';
import { BUILDS, PATTERNS, buildName, patternName } from './room_bionics.js';
import { materialName } from './body.js';
import { GROUPS } from './stuff.js';
import { put } from './settings.js';

const plain = (t) => String(t).toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/ł/g, 'l');
/** Everyday names of materials -> the material; the names of the program work too. */
const STUFF = [[/\bpla\b/, 'pla'], [/\bpet-?g\b/, 'petg'], [/\b(asa|abs)\b/, 'asa'], [/\b(pa12-?cf|wlokno weglowe|wlokna weglowego|carbon fibre)\b/, 'pa_cf'], [/\b(tpu|gum\w*|rubber)\b/, 'tpu'], [/\bdrew\w*|\bwood\b/, 'gl24h'], [/\b(zelbet\w*|reinforced concrete)\b/, 'reinforced_concrete'], [/\bbeton\w*|\bconcrete\b/, 'concrete'], [/\bstal\w*|\bsteel\b/, 'ss316l'], [/\balumin\w*/, 'alsi10mg'], [/\btytan\w*|\btitanium\b/, 'ti64'], [/\b(gips\w*|plaster|gypsum)\b/, 'gypsum']];
/** `mm`: a length; it is given as people see it, in the size of the building, and kept in millimetres of the model. */
const number = (t, before, mm = false) => { const m = new RegExp(`(?:${before})\\D{0,18}?(\\d+(?:[.,]\\d+)?)\\s*(mm|cm|m)?\\b`).exec(t); if (!m) return null; const v = Number(m[1].replace(',', '.')); return mm ? (v * ({ mm: 1, cm: 10, m: 1000 }[m[2]] || (modelScale() > 1 ? 10 : 1))) / modelScale() : v; };
/** [words before the number, path, lowest, highest, stored × scale, unit, name PL, name EN] */
const NUMBERS = [
  ['zapas\\w*|margin', 'optimizer.target_safety_factor', 1, 6, 1, '×', 'zapas', 'margin'], ['snieg\\w*|snow', 'loads.snow_kpa', 0, 5, 1, ' kPa', 'śnieg', 'snow'], ['wiatr\\w*|wind', 'loads.wind_kpa', 0, 3, 1, ' kPa', 'wiatr', 'wind'],
  ['dziurkowat\\w*|ile dziurek|openness', 'bionic.trabecular_porosity', 0, 80, 100, '%', 'dziurkowatość', 'openness'], ['oczk\\w*|oczek|wielkosc dziurek|cells?', 'bionic.trabecular_scale_mm', 3, 40, 1, ' mm', 'oczka', 'cells'], ['scian\\w*|walls?', 'bionic.cortical_shell_mm', 0.8, 20, 1, ' mm', 'ścianki', 'walls'],
  ['wypelnien\\w*|filling|ile materialu|how much material', 'bionic.volume_fraction', 8, 75, 100, '%', 'wypełnienie', 'filling'], ['zebra|zeber|ribs', 'bionic.stress_streamline_ribs', 0, 100, 100, '%', 'żebra', 'ribs'], ['otwor\\w*|okna|okien|openings|windows', 'bionic.bionic_fenestration', 0, 100, 100, '%', 'otwory', 'openings'],
];
const LOOKS = [[/\b(lini\w* sil\w*|force lines)\b/, 'lines', 'linie sił', 'force lines'], [/\b(naprezen\w*|stresses|stress)\b/, 'stress', 'naprężenia', 'stresses'], [/\b(przekroj\w*|przetnij|section|cut)\b/, 'cut', 'przekrój', 'section'], [/\b(rentgen\w*|rtg|x-?ray)\b/, 'xray', 'rentgen', 'X-ray']];
const WORKS = [[/\b(policz|sprawdz|calculate|check)\b/, () => acts['lab-check'](), 'liczę', 'calculating'], [/\b(wzmocnij|strengthen)\b/, () => acts.strengthen(), 'wzmacniam najsłabsze miejsca', 'strengthening the weakest places'], [/\b(od spodu|z dolu|from below)\b/, () => acts.camera('under'), 'widok od spodu', 'the view from below'],
  [/\b(z gory|from above|from the top)\b/, () => acts.camera('top'), 'widok z góry', 'the view from above'], [/\b(czlowiek\w*|person)\b/, () => acts.figure('person'), 'człowiek dla skali', 'a person for scale'], [/\b(zapisz|save)\b/, () => acts.save(''), 'zapis', 'saving'], [/\b(wariant\w*|variants?)\b/, () => acts['say-tab']('variants'), 'warianty', 'variants'], [/\b(podziel|divide)\b/, () => acts.room('print'), 'podział na części', 'dividing into parts']];

/** Does what the sentence asks for; gives the names of what was done, or null when it knows none of it. */
export function obeySimple(sentence) {
  const t = plain(sentence), did = [], later = [], built = !st.fresh, spec = st.program.spec, file = built && Boolean(spec.external_body);
  const named = Object.keys(st.program.materials).filter((id) => GROUPS.some((g) => g[1][id])).find((id) => materialName(id).length > 4 && t.includes(plain(materialName(id)))), stuff = named || STUFF.find(([r]) => r.test(t))?.[1];
  if (stuff && st.program.materials[stuff]) { put('material', stuff); did.push(materialName(stuff)); }
  const flair = number(t, 'fantazj\\w*|smialos\\w*|imagination|boldness');
  if (flair !== null && flair <= 100 && !file) { later.push(() => acts.flair(flair / 100)); did.push(`${L('śmiałość formy', 'boldness of the form')} ${num(flair)}%`); }
  for (const [words, path, lo, hi, scale, unit, pl, e] of NUMBERS) {
    const mm = path.endsWith('_mm'), v = number(t, words, mm);
    if (v === null || v < lo || v > hi || (file && path.startsWith('bionic.'))) continue;
    put(path, Math.round((v / scale) * 1e4) / 1e4);
    did.push(`${L(pl, e)} ${mm && modelScale() > 1 ? `${num((v * modelScale()) / 10, 1)} cm` : `${num(v, 2)}${unit}`}`);
  }
  if (!file) {
    const wanted = /\b(wzor\w*|pattern)\b/.test(t) && PATTERNS.find((p) => t.includes(plain(p[2])) || t.includes(plain(p[3]))), build = /\b(budow\w*|build)\b/.test(t) && BUILDS.find((q) => t.includes(plain(q[1])) || t.includes(plain(q[2])));
    if (wanted) { put('bionic.bio_pattern', wanted[0]); did.push(`${L('wzór', 'pattern')}: ${patternName(wanted[0]).toLowerCase()}`); }
    if (build) { put('bionic.construction_mode', build[0]); did.push(`${L('budowa', 'build')}: ${buildName(build[0]).toLowerCase()}`); }
  }
  if (built) {
    for (const [r, id, pl, e] of LOOKS) if (r.test(t) && !(id === 'lines' && /zebr|ribs/.test(t))) { later.push(() => { if (id === 'lines' || id === 'stress') acts.mode({ lines: 'forces', stress: 'stress' }[id]); else if (!st.effects[id]) acts.look(id); }); did.push(L(pl, e)); }
    for (const [r, act, pl, e] of WORKS) if (r.test(t)) { later.push(act); did.push(L(pl, e)); }
  }
  for (const act of later) act();
  return did.length ? did : null;
}

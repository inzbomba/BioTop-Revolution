/** What the material is for: spare, only for strength, or generous, for use, comfort and beauty (`bionic.material_purpose`, 0…1; null: nobody has answered, so the program or the design decides). */
import { L, acts, changes, inputs, num, set, st } from './core.js';
import { answerNow, chair, question } from './asking.js';
import { flairNow } from './imagination.js';
import { drawn } from './room_bionics.js';
import { inReal, put, untouch, value } from './settings.js';

const PATH = 'bionic.material_purpose', BLEND = 'bionic.joint_blend_mm';
/** A program without this setting would drop it in silence, so then the slider says so and stays still. */
export const known = () => 'material_purpose' in (st.program?.spec?.bionic || {});
const word = (v) => (v < 0.34 ? L('lekko', 'light') : v < 0.67 ? L('średnio', 'medium') : L('grubo', 'thick'));
const about = (v) => (v === null ? (st.fresh ? L('Nie ruszaj, a program sam dobierze grubość.', 'Leave it, and the program decides how thick.') : L('Przesuń, żeby rzecz odchudzić albo pogrubić.', 'Move it to make the thing slimmer or thicker.'))
  : v < 0.34 ? L('Cienkie części, tylko tyle, ile trzeba, żeby wytrzymała.', 'Thin parts, only as much as it needs to hold.')
    : v < 0.67 ? L('Trochę grubiej, niż trzeba do wytrzymałości.', 'A little thicker than strength needs.') : L('Grube części, miękkie krawędzie pod ręką.', 'Thick parts, soft edges under the hand.'));
const now = () => { const v = value(PATH); return v === undefined || v === null ? null : Number(v); };
const said = (v) => (v === null ? (st.fresh ? L('dobierze program', 'program decides') : L('jak w projekcie', 'as designed')) : `${word(v)}<i>, ${num(v * 100)}%</i>`);
const picture = (v) => chair(flairNow(), v === null ? 0.35 : v);

export function purpose() {
  if (!st.fresh && st.program.spec.external_body) return '';
  const off = !known(), v = off ? null : now(), undo = v === null ? '' : `<button class="back-to" data-act="purpose-samo" title="${st.fresh ? L('Niech dobierze program', 'Let the program decide') : L('Wróć do grubości z projektu', 'Back to the thickness of the design')}">${L('cofnij', 'undo')}</button>`;
  return question({ id: 'purpose', name: L('Ile materiału?', 'How much material?'), ends: [L('lekko i oszczędnie', 'light and spare'), L('grubo i wygodnie', 'thick and comfortable')], value: v ?? 0.5, auto: v === null, off, back: undo, picture: picture(v),
    said: off ? L('jeszcze nie w tej wersji', 'not in this version yet') : said(v), about: off ? L('Suwak ożyje, gdy silnik pozna to ustawienie.', 'The slider comes alive when the engine knows this setting.') : about(v) });
}
/** How softly rods and plates run into each other; a body that grows from forces has no such joints. By itself it follows the slider above. */
export function corners() {
  if (!st.fresh && !drawn()) return '';
  const [[lo, hi, step], unit, { scale: k = 1 }] = inReal([0.5, 30, 0.5]), v = value(BLEND), auto = v === null || v === undefined;
  return `<label class="rail${auto ? ' auto' : ''}"><span>${L('Miękkość połączeń', 'Softness of joins')}${auto ? '' : `<button class="back-to" data-act="corners-samo" title="${L('Niech dobierze program', 'Let the program decide')}">${L('cofnij', 'undo')}</button>`}</span>${auto ? `<span class="quietly">${L('dobierze program', 'the program decides')}</span>` : `<b><i data-shown="${BLEND}">${num(v * k, 1)}</i> ${unit}</b>`}<input type="range" min="${lo}" max="${v * k > hi ? Math.ceil(v * k) : hi}" step="${step}" value="${(auto ? 4 : v) * k}" data-in="lab-slide|${BLEND}" data-path="${BLEND}" data-scale="${k}" data-key="lab-${BLEND}" title="${L('Mało: ostre styki. Dużo: części zlewają się miękko jak nasada gałęzi.', 'Little: sharp joins. Much: the parts flow together softly like the root of a branch.')}" aria-label="${L('Miękkość połączeń', 'Softness of joins')}"></label>`;
}
inputs.purpose = (v) => { const f = Number(v) / 100; answerNow('purpose', said(f), about(f), picture(f)); };
changes.purpose = (v) => { put(PATH, Number(v) / 100); set({}); };
const back = (path) => { if (st.fresh) untouch(path); else put(path, null); set({}); };
Object.assign(acts, { 'purpose-samo': () => back(PATH), 'corners-samo': () => back(BLEND) });

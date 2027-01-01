/** What is inside? Ways of looking at this body; each one shows only what the program really computed for it. */
import { L, acts, changes, esc, inputs, modelScale, num, phone, remember, say, set, st, view } from './core.js';
import { icon } from './icons.js';
import { checking } from './program.js';
import { CALM } from './materials.js';

let scene;
export const useInside = (s) => {
  scene = s;
  s.onCut = (v) => { const e = document.querySelector('[data-in=cut]'); if (e) e.value = v; };
  s.onGrown = (v) => { const e = document.querySelector('[data-in=grown]'); if (e) e.value = v; };
};

/** [id, name, why it cannot be shown now] */
export const LOOKS = () => {
  const m = scene?.models.body, lines = st.lines;
  return [
    ['stress', L('Naprężenia', 'Stresses'), st.stress?.source ? '' : L('Naprężenia pojawią się po „Policz”.', 'Stresses appear after “Calculate”.')],
    ['flex', L('Ugięcie', 'Flex'), m?.flexing ? '' : L('Ruch ugięcia pojawi się po „Policz”.', 'Elastic flex appears after “Calculate”.')],
    ['lines', L('Linie sił', 'Force lines'), !lines ? L('Program jeszcze prowadzi linie sił.', 'The program is still tracing the force lines.') : lines.lines?.length ? '' : say(lines.why)],
    ['xray', L('Rentgen', 'X-ray'), ''], ['cut', L('Przekrój', 'Section'), ''],
    ['growth', L('Wzrost', 'Growth'), m?.growing ? '' : L('Projekt nie mówi, gdzie są podpory i siły, więc nie ma kolejności wzrostu.', 'The project does not say where the supports and forces are, so there is no order of growth.')],
    ['mesh', L('Siatka', 'Mesh'), ''], ['spin', L('Obrót', 'Spin'), ''],
  ];
};
/** Effects that cannot be on together. */
const APART = { xray: ['mesh', 'cut', 'growth', 'stress', 'flex'], mesh: ['xray', 'growth', 'stress', 'flex'], cut: ['xray', 'growth', 'flex'], growth: ['xray', 'cut', 'mesh', 'stress', 'flex'], stress: ['xray', 'mesh', 'growth', 'flex'], flex: ['xray', 'mesh', 'cut', 'growth', 'stress'], lines: ['stress'] };

/** One line under the bending body: the true millimetres, how many times they are enlarged for the eye, and the warm mark of the weakest place. */
export const flexHud = () => {
  const m = scene?.models?.body;
  if (!m?.flexing) return '';
  const mm = m.dispReportedMm || m.dispMaxMm, mag = Math.max(1, Math.round(m.flexMag || 1)), held = Boolean(scene?.flexHeld), plain = Boolean(st.flexPlain);
  const size = mm < 1 ? 2 : 1, enlarged = mag > 1 ? L(`na ekranie ${num(mag)}× większe`, `${num(mag)}× larger on the screen`) : L('na ekranie tyle samo', 'the same on the screen');
  return `<div class="flex-hud" aria-live="polite"><p><b>${L(`Ugina się o ${num(mm, size)} mm`, `It bends by ${num(mm, size)} mm`)}</b>, ${enlarged}. <span class="flex-key"><i class="flex-dot" aria-hidden="true"></i>${L('najsłabsze miejsce', 'the weakest place')}</span></p><span class="flex-do"><button class="link" data-act="flex-hold" aria-pressed="${held}">${held ? L('Wznów ruch', 'Move again') : L('Zatrzymaj', 'Hold')}</button><button class="link" data-act="flex-plain" aria-pressed="${plain}">${plain ? L('Spokojniej', 'Calmer') : L('Wyraźniej', 'Stronger')}</button></span></div>`;
};
/** The same line for the Studio: over the field of words, where there is room for it at any width. */
export const flexLine = () => (st.mode === 'flex' && st.layer === 'form' && (!st.busy || checking()) && !Object.keys(st.effects).some((k) => k !== 'spin') ? flexHud() : '');

export const legend = () => `<div class="legend" role="img" aria-label="${L('Kolory: od miejsc, które odpoczywają, do miejsc, które pracują najmocniej', 'Colours: from places that rest to places that work hardest')}"><span>${L('lekko', 'light')}</span><i></i><span>${L('ciężko', 'heavy')}</span><small>${esc(say(st.stress))}</small></div>`;

const keyOfLines = () => `<div class="key"><span><svg viewBox="0 0 46 10" class="pull" aria-hidden="true"><path d="M1 5h44"/></svg>${L('rozciąganie', 'pulling')}</span><span><svg viewBox="0 0 46 10" class="press" aria-hidden="true">${[4, 13, 22, 31, 40].map((x) => `<ellipse cx="${x}" cy="5" rx="3.9" ry="3.6"/>`).join('')}</svg>${L('ściskanie', 'pressing')}</span></div><p>${L('Grubsza linia niesie więcej.', 'A thicker line carries more.')} ${st.lines?.source === 'final_check' ? L('Policzone na gotowej bryle.', 'Calculated on the finished body.') : L('Z szybkiego liczenia, dokładniejsze będą po „Policz”.', 'From the quick calculation; “Calculate” gives better ones.')}</p>`;
export function details() {
  const e = st.effects, out = [];
  if (e.stress) out.push(legend());
  if (e.flex) out.push(flexHud());
  if (e.lines) out.push(keyOfLines());
  if (e.cut) out.push(`<div class="slide"><button class="round" data-act="cut-play" aria-label="${L('Przesuwaj cięcie samo', 'Move the cut by itself')}">${icon('play')}</button><input type="range" min="0" max="1" step="0.005" value="${scene.cutAt}" data-in="cut" data-key="cut" aria-label="${L('Miejsce cięcia', 'Place of the cut')}"><select data-in="cut-axis" data-key="cut-axis" aria-label="${L('Kierunek cięcia', 'Direction of the cut')}">${[['x', L('z boku', 'from the side')], ['y', L('z przodu', 'from the front')], ['z', L('z góry', 'from above')]].map(([k, t]) => `<option value="${k}"${e.cut.axis === k ? ' selected' : ''}>${t}</option>`).join('')}</select></div>`);
  if (e.growth) out.push(`<div class="slide two"><button class="round" data-act="grow-play" aria-label="${L('Odtwórz wzrost', 'Play the growth')}">${icon('play')}</button><input type="range" min="0" max="1" step="0.005" value="${scene.grown ?? 1}" data-in="grown" data-key="grown" aria-label="${L('Etap wzrostu', 'Stage of growth')}"></div><p>${L('Od podpór do ciężaru. To kolejność dróg w bryle, nie film z obliczeń.', 'From the supports to the load. This is the order of the ways in the body, not a film of the calculation.')}</p>`);
  if (e.mesh) out.push(`<p>${L(`Z takich trójkątów składa się bryła: ${scene.models.body.data.all_faces.toLocaleString('pl-PL')}.`, `The body is made of such triangles: ${scene.models.body.data.all_faces.toLocaleString('en-GB')}.`)}</p>`);
  return out.join('');
}

export const lookTiles = () => `<div class="looks">${LOOKS().map(([id, name, not]) => `<button data-act="look|${id}" aria-pressed="${Boolean(st.effects[id])}"${not ? ` aria-disabled="true" title="${esc(not)}"` : ''}>${icon(id === 'cut' ? 'section' : id, 'big')}<span>${name}</span></button>`).join('')}</div>`;

view(() => {
  if (st.view !== 'body' || !st.tray || st.busy) return '';
  const missing = LOOKS().filter((l) => l[2] && !['spin'].includes(l[0])).map((l) => l[2]);
  return `<section class="tray sheet ${phone() ? 'bottom' : ''}" data-takes="${phone() ? 'b' : 'l'}" data-scroll="tray" aria-label="${L('Co jest w środku?', 'What is inside?')}"><header><h2>${L('Co jest w środku?', 'What is inside?')}</h2><button class="round" data-act="tray" aria-label="${L('Zwiń', 'Close')}">${icon('close')}</button></header>${lookTiles()}<div class="about" aria-live="polite">${details()}</div>${missing.length ? `<p class="missing">${[...new Set(missing)].map(esc).join('<br>')}</p>` : ''}${Object.keys(st.effects).length ? `<button class="link" data-act="look|">${L('Wyłącz wszystko', 'Turn everything off')}</button>` : ''}</section>`;
});

/** What the present way of seeing means, in a few words: the scale of colours, or which line pulls. */
export const modeWords = () => (Object.keys(st.effects).some((k) => k !== 'spin') || st.layer !== 'form' ? '' : st.mode === 'stress' && st.stress?.source ? legend() : st.mode === 'forces' && st.lines?.lines?.length ? keyOfLines() : '');
acts.mode = (k) => { st.mode = k; remember(); scene.cutting = false; st.effects = {}; if (st.layer !== 'form') { st.layer = 'form'; scene.setLayer('form'); } scene.setEffects({}); scene.setMode(k); set({}); };
const apply = (effects) => { st.effects = effects; scene.setEffects(effects); set({}); };
Object.assign(acts, {
  tray: () => { const open = !st.tray; Object.assign(st, { tray: open, card: null, place: null, menu: false }); scene.focus(null); set({}); },
  'flex-plain': () => { st.flexPlain = !st.flexPlain; scene.setFlexPlain?.(st.flexPlain, modelScale()); set({}); },
  'flex-hold': () => { scene.setFlexHold?.(!scene.flexHeld); set({}); },
  look: (id) => {
    if (!id) { apply({}); return; }
    const next = { ...st.effects };
    if (next[id]) delete next[id];
    else { for (const k of APART[id] || []) delete next[k]; next[id] = id === 'cut' ? { axis: 'x' } : true; }
    scene.cutting = false;
    if (id === 'cut') scene.cutAt = 0.5;
    if (id === 'growth') { scene.grown = CALM ? 0.6 : 0; scene.growing = !CALM; }
    apply(next);
  },
  'cut-play': () => { scene.cutting = !scene.cutting; scene.cutTime = Math.acos(2 * scene.cutAt - 1); scene.touch(3); },
  'grow-play': () => { scene.grown = 0; scene.growing = true; scene.touch(3); },
});
inputs.cut = (v) => { scene.cutting = false; scene.cutAt = Number(v); scene.touch(4); };
inputs.grown = (v) => { scene.growing = false; scene.grown = Number(v); scene.touch(4); };
changes['cut-axis'] = (v) => apply({ ...st.effects, cut: { axis: v } });

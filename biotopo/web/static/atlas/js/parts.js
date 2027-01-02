/** Parts and beds: the split of the program, shown apart, step by step and on the beds of the printer. What to say comes from split_logic.js. */
import { L, acts, changes, en, esc, inputs, num, phone, set, sizes, st, toast } from './core.js';
import { binary } from './api.js';
import { split } from './program.js';
import { icon } from './icons.js';
import { partColor } from './model.js';
import { assemblyMoment, partFacts, platePoses, plateText, stepAfter, views } from '/static/js/split_logic.js';

let scene, loaded = null;
export const useParts = (s) => { scene = s; };
export const report = () => st.program?.split_report;
export const divided = () => views(report()).parts > 1;
export const printers = () => Object.entries(st.program.printer_presets || {});
const GENERAL = { 'Uniwersalna Drukarka FDM': ['Inna drukarka', 'Another printer'], 'Uniwersalna FDM Duża': ['Inna duża drukarka', 'Another large printer'], 'Uniwersalna Żywiczna MSLA / SLA': ['Inna drukarka na żywicę', 'Another resin printer'], 'Uniwersalna Proszkowa SLS / MJF': ['Inna drukarka na proszek', 'Another powder printer'], 'Prusa XL / Duży Stół': ['Prusa XL, duży stół', 'Prusa XL, large bed'] };
export const printerName = (id) => { const name = (st.program.printer_presets?.[id]?.name || id).split(' (')[0]; return GENERAL[name] ? L(...GENERAL[name]) : name; };

/** Width and depth of the bed in mm: of the printer being picked, or of the one in the project. */
const bed = () => (st.program.printer_presets?.[st.printer]?.bed_mm || st.program.spec.bionic.printer_bed_mm).slice(0, 2);

/** Brings the meshes of the parts, once for every split. */
async function load() {
  const mark = JSON.stringify([report()?.zip_url, report()?.parts?.map((p) => p.url)]);      // the package keeps its name after another split, the parts do not
  if (loaded === mark && scene.now?.parts) return true;
  try { scene.now.setParts(await binary('/api/atlas/parts')); loaded = mark; return true; } catch (e) { toast(e.message); return false; }
}

/** Shows the divided body the way the layer asks for: seams (apart, whole, assembly) or beds. */
export async function showParts() {
  if (!divided()) { if (st.layer === 'beds') scene.standOnBed(bed()); else scene.setLayer('form'); return; }
  if (!await load() || !['parts', 'beds'].includes(st.layer)) return;
  scene.pick(st.part ?? null);
  const v = views(report());
  if (st.layer === 'beds' && v.plates) scene.layOnBeds(report().bed_layout.plates.map((p, i) => ({ bed: report().bed_layout.bed_mm, poses: platePoses(report(), i + 1) })));
  else if (st.how === 'steps' && v.steps) scene.assemble(assemblyMoment(report(), st.at || 0, en()).poses);
  else scene.explode(st.how === 'whole' ? 0 : 1);
}

export function partsSentence() {
  const fit = st.program.bed_fit, v = views(report());
  if (divided()) {
    if (st.layer === 'beds') return L(`Tyle z tego zrobisz już dziś. ${v.parts} części, wydruków: ${v.plates}.`, `This much you can make today. ${v.parts} parts, ${v.plates} print runs.`);
    const ok = report().assembly_verification?.ok !== false && v.steps;
    return `${L(`${v.parts} części.`, `${v.parts} parts.`)} ${ok ? L('Każda mieści się na stole i wchodzi na miejsce bez kolizji.', 'Each one fits the bed and goes into place without a collision.') : esc(v.whyNoSteps)}`;
  }
  if (st.layer === 'beds') return `${L(`Zielona ramka to stół drukarki, ${sizes(bed())}.`, `The green frame is the bed of the printer, ${sizes(bed())}.`)} ${fit?.fits_on_bed ? L('Cała bryła się na nim mieści.', 'The whole body fits on it.') : L('Bryła jest większa, więc podziel ją na części.', 'The body is larger, so divide it into parts.')}`;
  return fit?.fits_on_bed ? L('Cała bryła mieści się na stole.', 'The whole body fits the bed.') : L('Bryła jest większa niż stół. Podziel ją na części.', 'The body is larger than the bed. Divide it into parts.');
}

export function printerSelect() {
  const now = st.program.spec.bionic.printer_profile;
  return `<label class="field deep"><span>${L('Drukarka', 'Printer')}</span><select data-in="printer" data-key="printer">${printers().map(([id, p]) => `<option value="${esc(id)}"${id === (st.printer || now) ? ' selected' : ''}>${esc(printerName(id))}, ${p.bed_mm.map((v) => num(v / 10, 1)).join('×')} cm</option>`).join('')}</select></label>`;
}

export function splitCard() {
  const fits = st.program.bed_fit?.fits_on_bed && !st.printer;
  return `<h2>${divided() ? L('Inna drukarka?', 'Another printer?') : L('Podział na części', 'Dividing into parts')}</h2><p>${divided() ? L('Program podzieli bryłę od nowa, pod wybrany stół.', 'The program will divide the body again, for the bed you pick.') : L('Program prowadzi szwy z dala od największych sił. Łączenie dobiera do miejsca: pąk, liana, kielich albo fala. Części wiąże klej.', 'The program leads the seams away from the highest forces. The joint suits the place: a bud, a liana, a calyx or a wave. Glue binds the parts.')}</p>
    ${printerSelect()}${st.splitSaid ? `<p class="warn">${esc(st.splitSaid)}</p>` : ''}<button class="main" data-act="split" ${fits && !divided() ? 'disabled' : ''}>${icon('cut')}${L('Podziel', 'Divide')}</button>${fits ? '' : `<button class="second" data-act="cut-show">${icon('place')}${L('Najpierw pokaż, gdzie', 'First show where')}</button>`}${fits && !divided() ? `<p class="quiet">${L('Na ten stół wejdzie w jednym kawałku.', 'It fits this bed in one piece.')}</p>` : ''}`;
}

export function partCard() {
  const f = partFacts(report(), st.part, en()), i = report().parts.findIndex((p) => p.index === st.part);
  if (!f) return '';
  return `<h2><i class="swatch" style="background:${partColor(i)}"></i>${esc(f.name)}</h2><p class="quiet">${f.facts.map(esc).join('. ')}.</p><ul class="seams">${f.seams.map((s) => `<li><b>${L('Z częścią', 'With part')} ${s.with.join(', ')}: ${esc(s.title)}</b><p class="quiet">${esc(s.why)}</p></li>`).join('')}</ul>`;
}

/** The bar under the parts. */
export function partsBar() {
  const v = views(report());
  if (!divided()) return `<button class="main" data-act="card|split">${icon('cut')}${L('Podziel na części', 'Divide into parts')}</button>`;
  if (st.layer === 'beds') return `<button class="second" data-act="card|beds">${icon('bed')}${L('Co na którym stole', 'What is on which bed')}</button><button class="second" data-act="card|split">${esc(printerName(st.program.spec.bionic.printer_profile))}</button>`;
  if (st.how === 'steps') {
    const m = assemblyMoment(report(), st.at || 0, en());
    return `<div class="step"><button class="round" data-act="step|-1" ${st.at > 0 ? '' : 'disabled'} aria-label="${L('Wstecz', 'Back')}">${icon('back')}</button><input type="range" min="0" max="${v.steps}" step="0.02" value="${st.at || 0}" data-in="step" data-key="step" aria-label="${L('Przebieg składania', 'Course of the assembly')}"><button class="round" data-act="step|1" ${st.at >= v.steps ? 'disabled' : ''} aria-label="${L('Dalej', 'Next')}">${icon('next')}</button><p data-step>${m.step}/${v.steps}. ${esc(m.text)}</p></div><button class="round" data-act="how|apart" aria-label="${L('Zakończ składanie', 'Leave the assembly')}">${icon('close')}</button>`;
  }
  return `<div class="pair">${[['whole', L('Całość', 'Whole')], ['apart', L('Osobno', 'Apart')], ...(v.steps ? [['steps', L('Składanie', 'Assembly')]] : [])].map(([k, t]) => `<button data-act="how|${k}" aria-pressed="${(st.how || 'apart') === k}">${t}</button>`).join('')}</div>${phone() ? '' : `<button class="second" data-act="card|split">${L('Podziel inaczej', 'Divide differently')}</button>`}`;
}

export const bedsCard = () => `<h2>${L('Na stołach', 'On the beds')}</h2><ol class="beds">${report().bed_layout.plates.map((_p, i) => `<li>${esc(plateText(report(), i + 1, en()))}</li>`).join('')}</ol>`;

const play = (to) => {                                             // one step of the assembly, seen as a movement
  const from = st.at || 0, began = performance.now(), run = (st.run = Symbol('run'));
  const go = (t) => {
    if (st.run !== run) return;
    const k = Math.min(1, (t - began) / 1500);
    st.at = from + (to - from) * k;
    scene.assemble(assemblyMoment(report(), st.at, en()).poses);
    const e = document.querySelector('[data-in=step]');
    if (e) e.value = st.at;
    if (k < 1) requestAnimationFrame(go); else set({});
  };
  requestAnimationFrame(go);
};
Object.assign(acts, {
  how: (k) => { Object.assign(st, { how: k, at: 0, part: null, card: null, run: null }); set({}); showParts(); },
  step: (by) => play(stepAfter(st.at || 0, Number(by), views(report()).steps)),
  part: (id) => { st.part = Number(id) || null; scene.pick(st.part); set({ card: st.part ? 'part' : null }); },
  split: async () => {
    const pick = st.printer;
    st.splitSaid = '';
    const r = await split(pick ? { printer_profile: pick } : {});
    if (!r) { st.card = 'split'; set({}); return; }
    Object.assign(st, { printer: null, how: 'apart', at: 0, card: null });
    set({});
    if (!divided()) toast(L('Cała bryła mieści się na stole, więc program zostawił ją w jednym kawałku.', 'The whole body fits the bed, so the program left it in one piece.'), 7000);
    showParts();
  },
});
inputs.step = (v) => { st.run = null; st.at = Number(v); const m = assemblyMoment(report(), st.at, en()), e = document.querySelector('[data-step]'); scene.assemble(m.poses); if (e) e.textContent = `${m.step}/${m.of}. ${m.text}`; };
changes.step = () => set({});
changes.printer = (v) => { st.printer = v === st.program.spec.bionic.printer_profile ? null : v; set({}); if (st.view === 'body' && st.layer === 'beds' && !divided()) showParts(); };

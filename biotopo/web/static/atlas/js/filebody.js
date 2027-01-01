/** A body made in another program: a file, its units, what it stands on and what it carries. BioTop checks and divides it; its shape stays as it is. */
import { L, acts, changes, esc, inputs, num, set, sizes, st, toast } from './core.js';
import { send } from './api.js';
import { check, rebuild, work } from './program.js';
import { materialName } from './body.js';
import { built, asRequest, openLab, waitedNow, waitingCount } from './settings.js';
import { placesBlock, zones } from './places.js';
import { icon } from './icons.js';

const UNITS = () => [['mm', 'mm'], ['cm', 'cm'], ['m', L('metry', 'metres')], ['in', L('cale', 'inches')]];
const REPAIRS = () => [['union', L('Połącz części, które na siebie zachodzą', 'Join parts that overlap')], ['fill_holes', L('Zaklej małe dziury', 'Close small holes')], ['fix_normals', L('Odwróć źle zwrócone trójkąty', 'Turn wrong triangles')]];
const ask = () => (st.own ||= { file: null, units: 'mm', up: 'z', scale: '1', material: 'pla', repair: [], said: '', seen: null });
const MM = { mm: 1, cm: 10, m: 1000, in: 25.4 };
/** The size of the file in the chosen unit, before it is loaded: a wrong unit shows at once. */
function measured() {
  const q = ask(), k = MM[q.units] * Number(String(q.scale).replace(',', '.'));
  if (!q.file) return `<p class="quiet">${L('Najpierw wybierz plik.', 'Pick a file first.')}</p>`;
  if (!q.seen || !(k > 0)) return q.said ? '' : `<p class="quiet">${L('Mierzę bryłę…', 'Measuring the body…')}</p>`;
  const [x, y, z] = q.seen.size.map((v) => v * k), big = Math.max(x, y, z);
  return `<p data-measured><b>${L('Bryła będzie miała', 'The body will be')} ${sizes(q.up === 'y' ? [x, z, y] : [x, y, z])}.</b> <span class="quiet">${L(`Trójkątów: ${num(q.seen.triangles)}.`, `Triangles: ${num(q.seen.triangles)}.`)}</span></p>${big < 5 || big > 20000 ? `<p class="warn">${big < 5 ? L('To bardzo mało. Sprawdź jednostkę.', 'That is very small. Check the unit.') : L('To bardzo dużo. Sprawdź jednostkę.', 'That is very large. Check the unit.')}</p>` : ''}`;
}

/** The sheet that asks about the file. */
export const ownBody = () => {
  const q = ask();
  return `<p>${L('Bryła z innego programu: STL, 3MF, OBJ albo GLB. BioTop policzy, czy wytrzyma, i podzieli ją do druku. Kształtu nie zmieni.', 'A body from another program: STL, 3MF, OBJ or GLB. BioTop calculates whether it holds and divides it for printing. The shape stays as it is.')}</p>
    <label class="second file">${icon('open')}${q.file ? esc(q.file.name) : L('Wybierz plik', 'Pick a file')}<input type="file" accept=".stl,.3mf,.obj,.glb" data-in="own-file"></label>
    <div class="ask-units"><b>${L('W jakich jednostkach jest plik?', 'Which units is the file in?')}</b><div class="pair">${UNITS().map(([id, t]) => `<button data-act="own-units|${id}" aria-pressed="${q.units === id}">${t}</button>`).join('')}</div><p class="quiet">${L('Pliki do druku są prawie zawsze w milimetrach.', 'Files for printing are nearly always in millimetres.')}</p>${measured()}</div>
    <label class="field"><span>${L('Materiał', 'Material')}</span><select data-in="own-material" data-key="own-material">${Object.keys(st.program?.materials || {}).map((id) => `<option value="${esc(id)}"${id === q.material ? ' selected' : ''}>${esc(materialName(id))}</option>`).join('')}</select></label>
    <details><summary>${L('Gdy plik jest nietypowy', 'When the file is unusual')}</summary><div class="fields"><label><span>${L('Skala', 'Scale')}</span><input type="number" min="0" step="any" value="${esc(q.scale)}" data-in="own-scale" data-key="own-scale"></label><p class="quiet">${L('50 dla modelu 1:50.', '50 for a 1:50 model.')}</p><label><span>${L('Góra', 'Up')}</span><select data-in="own-up"><option value="z">Z</option><option value="y"${q.up === 'y' ? ' selected' : ''}>Y</option></select></label></div>${REPAIRS().map(([id, t]) => `<button class="flip" role="switch" aria-checked="${q.repair.includes(id)}" data-act="own-repair|${id}"><i class="switch"></i><span><b>${t}</b></span></button>`).join('')}</details>
    ${q.said ? `<p class="warn" role="alert">${esc(q.said)}</p>` : ''}<button class="main" data-act="own-load" ${q.file ? '' : 'disabled'}>${L('Wczytaj', 'Load')}</button>`;
};

/** Beside the loaded body: supports and forces, then the check. */
export const placesCard = () => { openLab(); return `<h2>${L('Na czym stoi, co niesie', 'What it stands on, what it carries')}</h2>${placesBlock()}<button class="main" data-act="own-check" ${zones().some((z) => ['anchor', 'ground_contact'].includes(z.role)) ? '' : 'disabled'}>${icon('calculate')}${L('Policz, czy wytrzyma', 'Calculate whether it holds')}</button>`; };

changes['own-file'] = async (_v, e) => {
  const q = ask(), file = e.files?.[0] || null, form = new FormData();
  Object.assign(q, { file, said: '', seen: null });
  set({});
  if (!file) return;
  form.append('file', file);
  let seen = null, said = '';
  try { seen = await send('/api/atlas/measure', form); } catch (err) { said = err.message; }
  if (st.own !== q || q.file !== file) return;                     // another file meanwhile
  Object.assign(q, { seen, said, ...(seen?.units ? { units: seen.units } : {}) });
  set({});
};
changes['own-material'] = (v) => { ask().material = v; };
changes['own-up'] = (v) => { ask().up = v; set({}); };
inputs['own-scale'] = (v) => { ask().scale = v; };
changes['own-scale'] = () => set({});
Object.assign(acts, {
  'own-units': (u) => { ask().units = u; set({}); },
  'own-repair': (id) => { const q = ask(); q.repair = q.repair.includes(id) ? q.repair.filter((r) => r !== id) : [...q.repair, id]; set({}); },
  'own-load': async () => {
    const q = ask(), scale = Number(String(q.scale).replace(',', '.')), form = new FormData();
    if (!(scale > 0)) { q.said = L('Skala ma być liczbą większą od zera.', 'The scale must be a number greater than zero.'); set({}); return; }
    form.append('request', JSON.stringify({ units: q.units, scale, up_axis: q.up, origin: 'person', material: q.material, name: q.file.name.replace(/\.[^.]+$/, '').slice(0, 80) || 'Bryla', repair: q.repair }));
    form.append('check', 'off');
    form.append('file', q.file);
    const r = await work('load', () => send('/api/body/import', form), { title: q.file.name, undoable: false, other: true }).catch((e) => { q.said = Array.isArray(e.detail) ? e.detail.map((d) => d.problem).join('; ') : e.message; set({ drawer: 'own' }); return null; });
    if (!r) return;
    st.own = null;
    set({ card: 'places' });
    const bad = st.program.spec.external_body?.problems?.[0];
    if (bad) toast(L(bad.pl, bad.en), 12000);
  },
  'own-check': async () => {
    const waited = waitedNow();
    if (waitingCount()) { if (!await rebuild(asRequest(waited.patch), L('Zapisuję podpory i siły', 'Saving the supports and forces'))) return; built(waited); }
    await check();
  },
});

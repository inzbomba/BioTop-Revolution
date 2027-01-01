/** Take it to print: files of the body and its parts, the package of the project, a picture, and saving. */
import { L, acts, esc, inputs, phone, set, st, toast } from './core.js';
import { Refused, download, post } from './api.js';
import { projectName } from './program.js';
import { divided } from './parts.js';
import { icon } from './icons.js';

let scene;
export const useTake = (s) => { scene = s; };
const FILES = () => [
  ['stl', 'stl', L('Cała bryła', 'Whole body'), L('STL, do programu drukarki', 'STL, for the slicer')],
  ...(divided() ? [['split_zip', 'parts-zip', L('Części do druku', 'Parts to print'), L('ZIP: każda część osobno i kolejność składania', 'ZIP: every part and the order of assembly')]] : []),
  ['3mf', '3mf', L('Bryła z ustawieniami', 'Body with settings'), L('3MF, gęściej tam, gdzie mocniej pracuje', '3MF, denser where it works harder')],
  ['step_body', 'step', L('Do programu CAD', 'For a CAD program'), 'STEP'],
];
const OTHERS = () => [
  ['obj', 'mesh', L('Do programów 3D', 'For 3D programs'), 'OBJ'],
  ['ply', 'stress', L('Bryła z kolorami naprężeń', 'Body with the colours of stresses'), 'PLY'],
  ['step', 'step', L('Projekt do FreeCAD', 'Project for FreeCAD'), 'STEP'],
  ['blend', 'beyond', L('Scena do Blendera', 'Scene for Blender'), 'BLEND'],
];
const missing = { step: 'freecad_available', step_body: 'freecad_available', blend: 'blender_available' };
const fileRow = ([id, pic, name, about]) => { const off = missing[id] && st.program.tools?.[missing[id]] === false; return `<button data-act="file|${id}" ${st.fetching || off ? 'disabled' : ''}>${icon(pic, 'big')}<span><b>${name}</b><small>${st.fetching === id ? L('Przygotowuję plik…', 'Preparing the file…') : off ? L(`${about}, wymaga programu ${id === 'blend' ? 'Blender' : 'FreeCAD'} na tym komputerze`, `${about}, needs ${id === 'blend' ? 'Blender' : 'FreeCAD'} on this computer`) : about}</small></span></button>`; };

export const takeCard = () => `<h2>${L('Zabierz do druku', 'Take it to print')}</h2><div class="files">${FILES().map(fileRow).join('')}</div><button class="link" data-act="other-files" aria-expanded="${Boolean(st.otherFiles)}">${icon(st.otherFiles ? 'fold-up' : 'fold-down')}${L('Inne pliki', 'Other files')}</button>${st.otherFiles ? `<div class="files">${OTHERS().map(fileRow).join('')}</div>` : ''}
  ${divided() ? '' : `<p class="quiet">${st.program.bed_fit?.fits_on_bed ? L('Mieści się na stole w jednym kawałku.', 'It fits the bed in one piece.') : `${L('Jest większa niż stół drukarki.', 'It is larger than the bed of the printer.')} <button class="link" data-act="layer|parts">${L('Podziel na części', 'Divide it into parts')}</button>`}</p>`}
  ${scene?.models.body?.glass ? `<p class="quiet">${L('Szyb z obrazu nie ma w żadnym pliku.', 'The glass in the picture is in none of the files.')}</p>` : ''}<div class="row takes">${`<button class="second" data-act="save|">${icon('save')}${phone() ? L('Zapisz', 'Save') : L('Zapisz projekt', 'Save the project')}</button><button class="second" data-act="package">${icon('package')}${phone() ? L('Paczka', 'Package') : L('Paczka projektu', 'Project package')}</button><button class="second" data-act="photo">${icon('photo')}${L('Zdjęcie', 'Picture')}</button>`}</div>`;

export const saveCard = () => `<h2>${L('Zapisz projekt', 'Save the project')}</h2><label class="field"><span>${L('Nazwa', 'Name')}</span><input type="text" maxlength="80" data-in="save-name" data-key="save-name" data-enter="save|now" value="${esc(st.saveName ?? projectName())}"></label><button class="main" data-act="save|now">${icon('save')}${L('Zapisz', 'Save')}</button>`;

async function fetchFile(id, url) {
  set({ fetching: id });
  try { const name = await download(url); toast(L(`Pobrane: ${name}`, `Downloaded: ${name}`)); } catch (e) { toast(e instanceof Refused || e.message ? e.message : String(e), 8000); }
  set({ fetching: null });
}

Object.assign(acts, {
  file: (id) => fetchFile(id, `/api/download/${id}`),
  'other-files': () => set({ otherFiles: !st.otherFiles }),
  package: () => fetchFile('package', '/api/project/export_bundle'),
  save: async (now) => {
    if (!['body', 'lab'].includes(st.view) || st.busy) return;
    if (!now) { Object.assign(st, { saveName: null, menu: false, tray: false, drawer: null }); if (st.lab) st.lab.room = 'make'; set({ card: 'save' }); document.querySelector('[data-in=save-name]')?.select(); return; }
    const name = String(st.saveName ?? projectName()).trim();
    if (!name) { toast(L('Nadaj projektowi nazwę.', 'Give the project a name.')); return; }
    try {
      const same = name === projectName();
      const r = await post('/api/projects/save', { name, project_id: same ? st.program.active_project_id : null, overwrite: Boolean(same && st.program.active_project_id),          // a new thing of the same name does not go over the saved one
        thumbnail_data_url: scene.picture(), split: st.program.split_settings || undefined });
      Object.assign(st.program, { active_project_id: r.saved, active_project_name: r.name });
      set({ card: null, projects: r.projects });
      toast(L(`Zapisane: ${r.name}`, `Saved: ${r.name}`));
    } catch (e) { toast(e.message, 8000); }
  },
});
inputs['save-name'] = (v) => { st.saveName = v; };

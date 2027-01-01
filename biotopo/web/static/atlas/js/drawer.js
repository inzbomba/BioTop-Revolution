/** Lists from the side: my projects, examples, versions of this project, the AI that works. */
import { L, acts, changes, esc, phone, say, set, st, toast, view } from './core.js';
import { get, post, remove, send } from './api.js';
import { openProject, work } from './program.js';
import { experts, lookForEngines, makers } from './connect.js';
import { aiWishes, aiWork } from './room_ai.js';
import { further, label } from './start.js';
import { ownBody } from './filebody.js';
import { stopFollowing } from './program.js';
import { icon } from './icons.js';
import { sketchForm } from './sketch.js';

const empty = (text) => `<p class="quiet">${text}</p>`;
const LISTS = {
  projects: () => [L('Moje projekty', 'My projects'), `${!st.projects ? empty(L('Szukam…', 'Looking…')) : st.projects.length ? `<ul class="projects">${st.projects.map((p) => `<li><button data-act="open|${esc(p.id)}">${p.thumbnail_url ? `<img src="${esc(p.thumbnail_url)}?t=${encodeURIComponent(p.saved_at)}" alt="" loading="lazy">` : `<i>${icon('examples', 'big')}</i>`}<span><b>${esc(p.name.replaceAll('_', ' '))}</b><small>${esc(p.saved_at.slice(0, 16))}</small></span></button>${st.dropping === p.id ? `<button class="second warn" data-act="drop|${esc(p.id)}">${L('Usunąć?', 'Delete?')}</button>` : `<button class="link drop-it" data-act="drop|${esc(p.id)}" aria-label="${L('Usuń', 'Delete')}: ${esc(p.name)}">${L('Usuń', 'Delete')}</button>`}</li>`).join('')}</ul>` : empty(L('Nie ma jeszcze zapisanych projektów. Zapiszesz bryłę w „Zabierz do druku”.', 'There are no saved projects yet. A body is saved in “Take it to print”.'))}
    <label class="second file">${icon('open')}${L('Otwórz plik projektu', 'Open a project file')}<input type="file" accept=".zip,.json" data-in="bundle"></label>`],
  examples: () => [L('Przykłady', 'Examples'), `<ul class="projects">${Object.keys(st.program?.preset_meta || {}).map((id) => `<li><button data-act="example|${esc(id)}"><span><b>${esc(say(label(id)))}</b><small>${esc({ mechanics: L('mechanika', 'mechanics'), sculpt: L('przedmioty', 'objects'), architecture: L('architektura', 'architecture'), formwork: L('formy do odlewania', 'casting moulds') }[st.program.preset_meta[id].category] || '')}</small></span>${icon('next')}</button></li>`).join('')}</ul>`],
  versions: () => [L('Wersje', 'Versions'), `<ol class="projects">${[...(st.program?.versions || [])].reverse().map((v) => `<li><button data-act="version|${esc(v.version_id)}" ${v.version_id === st.program.current_version_id ? 'aria-current="true"' : ''}><span><b>${esc(v.version_id.replace('v', ''))}. ${esc(v.prompt)}</b><small>${esc(v.created_at)}${v.aside ? ` · ${L('propozycja AI, jeszcze niezbudowana', 'a proposal of the AI, not built yet')}` : ''}</small></span></button></li>`).join('')}</ol>`],
  more: () => [L('Więcej', 'More'), `<div class="further">${further()}</div>`],
  sketch: () => [L('Szkic z sił', 'A sketch from forces'), sketchForm()],
  own: () => [L('Własna bryła', 'Your own body'), ownBody()],
  quit: () => [L('Zamknij program', 'Close the program'), `<p>${L('Zamknięcie karty nie zamyka BioTopu: działa dalej w tle i liczy.', 'Closing the tab does not close BioTop: it goes on in the background and keeps calculating.')}</p><p class="quiet">${L('Tu zamkniesz go naprawdę. Niezapisane zmiany i trwające liczenie przepadną.', 'Here you really close it. Unsaved changes and a running calculation will be lost.')}</p><button class="main" data-act="quit">${icon('close')}${L('Zamknij BioTop', 'Close BioTop')}</button>`],
  ai: () => [L('Kto tworzy', 'Who makes it'), `<p>${L('AI projektuje formę do sił. Liczy i sprawdza zawsze BioTop.', 'The AI designs a form for the forces. BioTop always does the calculating and checking.')}</p>${makers()}${st.program?.spec?.external_body ? '' : aiWork()}${makers(true)}${st.program?.spec?.external_body ? '' : aiWishes()}${st.engines ? experts() : ''}`],
};

view(() => {
  if (!st.drawer || !LISTS[st.drawer]) return '';
  const [title, body] = LISTS[st.drawer]();
  return `<div class="shade" data-act="drawer|"></div><section class="drawer sheet right" data-takes="${phone() ? '' : 'r'}" data-scroll="drawer-${st.drawer}" aria-label="${title}"><header><h2>${title}</h2><button class="round" data-act="drawer|" aria-label="${L('Zamknij', 'Close')}">${icon('close')}</button></header>${body}</section>`;
});

Object.assign(acts, {
  quit: async () => {
    try { await post('/api/server/shutdown'); } catch (e) { if (!e.offline) { toast(e.message, 8000); return; } }       // it may be gone before it answers
    st.closed = true;
    stopFollowing();
    document.title = L('BioTop jest zamknięty', 'BioTop is closed');
    document.body.innerHTML = `<main class="closed"><h1>${document.title}</h1><p>${L('Możesz zamknąć tę kartę. Aby wrócić do pracy, uruchom BioTop jego ikoną.', 'You can close this tab. To work again, start BioTop with its icon.')}</p></main>`;
  },
  drawer: async (k) => {
    set({ drawer: k || null, menu: false, dropping: null, engine: null, keySaid: null });
    if (k === 'ai') await lookForEngines();
    if (k === 'projects') { const r = await get('/api/projects').catch(() => null); set({ projects: r?.projects || [] }); }
  },
  open: (id) => { const p = st.projects.find((q) => q.id === id); return openProject(id, p?.name.replaceAll('_', ' ')); },
  drop: async (id) => {
    if (st.dropping !== id) { set({ dropping: id }); return; }
    const r = await remove(`/api/projects/${encodeURIComponent(id)}`).catch((e) => { toast(e.message); return null; });
    set({ dropping: null, projects: r?.projects || st.projects });
  },
  version: (id) => { const v = st.program.versions.find((q) => q.version_id === id); return work('rebuild', () => post(`/api/versions/${encodeURIComponent(id)}/select`), { title: v?.prompt || id }).catch(() => {}); },
});
changes.bundle = async (_v, e) => {
  const file = e.files?.[0];
  if (!file) return;
  const zip = /\.zip$/i.test(file.name), text = zip ? '' : await file.text();
  let parsed = null;
  if (!zip) try { parsed = JSON.parse(text); } catch { /* said below */ }
  if (!zip && !(parsed?.spec || parsed?.bounding_box_mm)) { toast(L(`„${file.name}” to nie jest projekt BioTopu. Projekt to plik .biotop.json albo .biotop.zip.`, `“${file.name}” is not a BioTop project. A project is a .biotop.json or .biotop.zip file.`), 8000); return; }
  const form = new FormData();
  form.append('file', file);
  work('rebuild', () => (zip ? send('/api/project/import_bundle', form) : post('/api/import_subscription_json', { json_text: JSON.stringify(parsed.spec || parsed), stop_at_stage: 4, provider_label: `Plik: ${file.name}`, from_file: true })), { title: file.name, undoable: false, other: true }).catch(() => {});
};

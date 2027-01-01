/** Pictures that show what the user has in mind: added from a file or the clipboard, kept by the program, sent along with the description. */
import { L, acts, changes, esc, set, st, toast } from './core.js';
import { send } from './api.js';
import { icon } from './icons.js';

st.refs = [];
/** Sends a picture to the program and returns {id, name, url}. */
export async function upload(file) {
  const form = new FormData();
  form.append('file', file, file.name || 'obraz.png');
  const r = await send('/api/ai/upload_reference', form);
  return { id: r.id, name: r.filename || file.name || '', url: r.frame_urls?.[0] || '' };
}
export async function addPicture(file) {
  if (!file) return null;
  if (!/^image\//.test(file.type || '')) { toast(L('To nie jest obraz. Wybierz plik JPG, PNG albo WebP.', 'This is not a picture. Pick a JPG, PNG or WebP file.')); return null; }
  try { const p = await upload(file); st.refs = [...st.refs.filter((q) => q.id !== p.id), p].slice(-4); set({}); return p; } catch (e) { toast(e.message, 8000); return null; }
}
export const thumbs = () => (st.refs.length ? `<div class="refs">${st.refs.map((p) => `<span><img src="${esc(p.url)}" alt="${esc(p.name)}"><button class="round" data-act="ref-drop|${esc(p.id)}" aria-label="${L('Usuń obraz', 'Remove the picture')}: ${esc(p.name)}">${icon('close')}</button></span>`).join('')}</div>` : '');
/** Pictures in the clipboard or dropped on the page. */
export const pictureIn = (data) => [...(data?.files || [])].find((f) => /^image\//.test(f.type)) || null;
acts['ref-drop'] = (id) => { st.refs = st.refs.filter((p) => p.id !== id); set({}); };
changes['ref-file'] = (_v, e) => { addPicture(e.files?.[0]); e.value = ''; };

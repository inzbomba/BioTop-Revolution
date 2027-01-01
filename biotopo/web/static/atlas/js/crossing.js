/** Two screens, one project: from the Atlas to the classic view and back. The project lives in the program; what is only typed or set on this page is kept for the way back. */
import { L, acts, recall, st } from './core.js';
import { openLab, waiting } from './settings.js';
import { icon } from './icons.js';

const KEPT = 'biotop-crossing', WORDS = 'biotop-words';              // sessionStorage: this tab only, gone with it
const read = (k) => { try { return JSON.parse(sessionStorage.getItem(k) || 'null'); } catch { return null; } };
const write = (k, v) => { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch { /* a browser that keeps nothing: the project is safe anyway */ } };

export const classicItem = () => `<button class="two-lines" data-act="classic">${icon('lab-ai')}<span>${L('Widok klasyczny', 'Classic view')}<small>${L('Wszystkie ustawienia w zakładkach, jak w tradycyjnych programach.', 'All the settings in tabs, as in traditional programs.')}</small></span></button>`;

export function leaveNote() {
  const lab = st.lab || {}, own = ({ room, say, patch, led, split }) => ({ room, say, patch, led, split });
  return { view: st.view, prompt: st.prompt, change: st.change, project: st.program?.spec?.project_name, lab: st.program && !st.fresh ? { ...own(openLab()), patch: { ...waiting() } } : null,
    fresh: st.fresh ? { spec: st.fresh.spec, items: st.fresh.items, size: st.fresh.size, lab: own(lab) } : null };
}
/** After the way back: `say` where to stand. What waited in the settings belongs to its project; another one that was opened meanwhile gets none of it. */
export function comeBack() {
  const q = read(KEPT), words = read(WORDS);
  try { sessionStorage.removeItem(KEPT); sessionStorage.removeItem(WORDS); } catch { /* nothing was kept */ }
  if (q) { st.prompt ||= q.prompt || ''; st.change ||= q.change || ''; }
  if (words) st.prompt = words;                                      // the description as it was left in the classic view
  if (!q) return null;
  if (q.fresh && ['new', 'forces'].includes(q.view)) {
    const lab = { room: 'make', patch: {}, led: {}, split: {}, open: {}, people: 0, all: false, ...q.fresh.lab };
    st.lab = null;
    st.fresh = { spec: q.fresh.spec, items: q.fresh.items, size: q.fresh.size, lab: null };
    st.lab = lab;
    st.flair = recall('flair') ?? st.flair;
    return 'new';
  }
  if (q.lab && q.project === st.program?.spec?.project_name) { const lab = openLab(); Object.assign(lab, q.lab, { patch: q.lab.patch || {}, led: q.lab.led || {}, split: q.lab.split || {} }); }
  return q.view === 'lab' ? 'lab' : q.view === 'start' ? 'start' : 'body';
}
acts.classic = () => { write(KEPT, leaveNote()); write(WORDS, st.prompt || ''); location.href = '/studio'; };

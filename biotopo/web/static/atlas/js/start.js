/** The first screen: what must it carry? Four bodies of the program, a field for one's own idea, projects and examples. */
import { L, $, acts, changes, esc, inputs, length, num, phone, recall, say, set, sizes, st, toast, view } from './core.js';
import { create, ai, example, isOwn, leaveFresh, planForces, projectName, take } from './program.js';
import { maker } from './chrome.js';
import { forgetChat, openChat } from './chat.js';
import { icon, mark } from './icons.js';
import { imagination } from './imagination.js';
import { openFresh, prepareFresh } from './room_new.js';
import { addPicture, pictureIn, thumbs } from './refs.js';

let scene;
/** Bodies of the gallery: [file, example of the program, PL, EN, true sizes in mm]. The files come from scripts/atlas_gallery.py. */
export const GALLERY = {
  chair: ['leaf_chair', 'Krzesło jak liść', 'Leaf chair', [463, 543, 846]], hall: ['hall_leaf_veins', 'Hala', 'Hall', [23800, 42600, 10250]],
  house: ['house_on_a_tree', 'Dom na drzewie', 'House on a tree', [13000, 11800, 10900]], lamp: ['bionic_coral_lamp', 'Lampa koralowa', 'Coral lamp', [119, 119, 184]],
};
/** On a phone two of them: four would lie on one another above the field. */
const onShow = () => (phone() ? ['chair', 'house'] : Object.keys(GALLERY));
st.gallery = onShow();

export function home() {
  forgetChat();
  leaveFresh();
  st.flair = recall('flair') ?? st.flair;                             // the imagination of the user, not of the last project
  st.gallery = onShow();
  Object.assign(st, { view: 'start', card: null, tray: false, menu: false, drawer: null, place: null, layer: 'form', effects: {}, forces: null, asking: false });
  scene.focus(null);
  scene.showGallery(st.gallery);
  set({});
}
export const useGallery = (s) => { scene = s; };

/** Other ways in; on a phone they wait behind one word. */
export const further = () => `<button class="link" data-act="drawer|projects">${L('Moje projekty', 'My projects')}</button><button class="link" data-act="drawer|examples">${L('Więcej przykładów', 'More examples')}</button><button class="link" data-act="drawer|own">${L('Własna bryła (STL, 3MF)', 'Your own body (STL, 3MF)')}</button><button class="link" data-act="drawer|sketch">${L('Dla ciekawych: szkic z sił', 'For the curious: a sketch from forces')}</button>`;
view(() => {
  if (st.view !== 'start') return '';
  const own = isOwn(), engine = ai();
  return `<header class="head" data-takes="t"><span class="logo">${mark}BioTop</span><h1>${L('Co ma unieść?', 'What must it carry?')}</h1><p>${L('Dotknij formy albo napisz o swojej.', 'Touch a form, or write about your own.')}</p></header>
    <div class="labels">${st.gallery.map((k) => `<div class="specimen" data-pin-model="${k}"><button data-act="example|${GALLERY[k][0]}|${k}"><b>${L(GALLERY[k][1], GALLERY[k][2])}</b><span>${sizes(GALLERY[k][3])}</span></button></div>`).join('')}</div>
    <div class="ask sheet bottom" data-takes="b">${maker()}${thumbs()}${st.refs.length && engine?.supports_vision === false ? `<p class="quiet">${L('To AI nie widzi obrazów, przeczyta tylko opis.', 'This AI cannot see pictures, it reads only the description.')}</p>` : ''}
      <div class="row"><textarea rows="1" data-in="prompt" data-key="prompt" data-enter="plan" placeholder="${phone() ? L('np. dach nad autem i śnieg', 'e.g. a carport, and snow') : L('np. dach nad dwoma autami i śnieg', 'e.g. a roof over two cars, and snow')}" aria-label="${L('Opis pomysłu', 'Describe your idea')}">${esc(st.prompt)}</textarea><label class="round file" title="${L('Dodaj zdjęcie albo szkic jako wzór', 'Add a photo or a sketch as a model')}">${icon('photo')}<input type="file" accept="image/*" data-in="ref-file" aria-label="${L('Dodaj zdjęcie albo szkic jako wzór', 'Add a photo or a sketch as a model')}"></label><button class="main" data-act="plan">${engine ? L('Stwórz', 'Create') : L('Dalej: polecenie', 'Next: the command')}</button></div>
      <div class="questions">${imagination()}</div>
      <div class="row under">${own ? `<button class="link" data-act="back">${icon('back')}${L('Wróć do: ', 'Back to: ')}${esc(projectName())}</button>` : ''}<button class="link" data-act="from-settings">${icon('all')}${L('Zacznij od ustawień', 'Start from settings')}</button>${phone() ? `<button class="link" data-act="drawer|more">${L('Więcej', 'More')}</button>` : further()}</div></div>`;
}, () => { const t = $('.ask textarea'); if (t) grow(t); });

export function grow(t) { t.style.height = 'auto'; t.style.height = `${Math.min(t.scrollHeight, 130)}px`; }
document.addEventListener('paste', (e) => { const f = ['start', 'new'].includes(st.view) && !st.drawer && pictureIn(e.clipboardData); if (f) { e.preventDefault(); addPicture(f); } });
inputs.prompt = (v, e) => { st.prompt = v; grow(e); };

Object.assign(acts, {
  home,
  back: async () => { set({ view: 'body', layer: 'form' }); scene.empty(); await take(st.program, { grow: true }); if (scene.models.body && scene.now?.id !== 'body') scene.show('body', { grow: true }); set({}); },
  example: (v) => { const [id, k] = v.split('|'); example(id, k ? L(GALLERY[k][1], GALLERY[k][2]) : say(label(id))); },
  'from-settings': () => { scene.empty(); openFresh(); },
  plan: async () => {
    const prompt = st.prompt.trim(), own = st.fresh?.items.filter((q) => q.on !== false) || [];
    if (!prompt) { toast(L('Napisz, co to ma być i co ma unieść.', 'Write what it is and what it must carry.')); $('[data-key=prompt]')?.focus(); return; }
    st.prompt = prompt;
    if (own.length && ai()) { scene.empty(); st.forces = { ask: false, plan: { params: { bionic_flair: st.flair }, prompt }, items: own }; create(); return; }      // the forces are known already
    if (!ai()) { openChat('create', own.length ? `${prompt.replace(/[.\s]+$/, '')}. ${L('Ma unieść', 'It must carry')}: ${own.map((q) => `${say(q.label)} ${num(q.value, 2)} ${q.unit === 'N' ? L('N z boku', 'N from the side') : 'kg'}`).join(', ')}.` : prompt, { image: st.refs.length > 0 }); return; }
    scene.empty();
    prepareFresh();
    set({ view: 'forces', forces: null, asking: Date.now() });
    const asked = st.asking;
    try {
      const r = await planForces(prompt);
      if (st.asking !== asked) return;
      set({ asking: false, forces: { plan: r.auto_plan, items: r.auto_plan.forces?.items || [], say: r.auto_plan.forces?.say, by: r.auto_plan.forces?.by } });
    } catch (e) { if (st.asking === asked) { toast(e.message, 8000); st.forces = null; set({ view: 'new', asking: false }); } }
  },
});

/** Examples of the program: {pl, en}. */
export const label = (id) => { const m = st.program?.preset_meta?.[id]; return { pl: m?.label_pl || id, en: m?.label_en || id }; };
export { changes, length, num };

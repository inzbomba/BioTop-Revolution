/** What stays round every screen: undo, language, background, Studio, the menu. */
import { L, THEMES, acts, changes, en, esc, hush, phone, recall, remember, set, st, view } from './core.js';
import { CHAT, ai, aiName, canUndo, chatName, choose, listed, modelsOf, providers, undo, modelNow } from './program.js';
import { icon } from './icons.js';
import { classicItem } from './crossing.js';
import { livingItem } from './living.js';

export const SITES = { www: [['quantumidea.pl', 'https://quantumidea.pl/'], ['quantumidea.tech', 'https://quantumidea.tech/']], video: [['QuantumIdeaPL', 'https://www.youtube.com/@QuantumIdeaPL'], ['quantum idea', 'https://www.youtube.com/channel/UCNN2Fg5Hvl7T9zakIuwwiOg']] };
const themeName = (t) => ({ wazka: L('Ważka', 'Dragonfly'), wodorost: L('Wodorost', 'Seaweed'), rosa: L('Rosa', 'Dew') })[t];

const site = (kind, name) => { const [text, url] = SITES[kind][en() ? 1 : 0]; return `<a href="${url}" target="_blank" rel="noopener">${icon(kind === 'www' ? 'site' : 'video')}${name || text}</a>`; };

function menu() {
  const item = (act, pic, text) => `<button data-act="${act}">${icon(pic)}${text}</button>`;
  return `<div class="menu"><button class="round" data-act="menu" aria-expanded="${st.menu}" aria-label="${L('Projekt i ustawienia', 'Project and settings')}">${icon('menu')}</button>${!st.menu ? '' : `<div class="drop sheet right">
    ${item('home', 'new', L('Nowy projekt', 'New project'))}${item('drawer|projects', 'projects', L('Moje projekty', 'My projects'))}${item('drawer|own', 'stl', L('Własna bryła (STL, 3MF)', 'Your own body (STL, 3MF)'))}${['body', 'lab'].includes(st.view) ? item('save|', 'save', L('Zapisz', 'Save')) : ''}
    ${st.view === 'lab' ? item('lab|0', 'why', L('Skąd ten kształt', 'Why this shape')) : ''}${(st.program?.versions || []).length > 1 ? item('drawer|versions', 'undo', L('Wersje', 'Versions')) : ''}
    ${classicItem()}<a href="/help?lang=${st.lang}" target="_blank">${icon('manual')}${L('Pomoc', 'Help')}</a>${livingItem(item)}${item('opening', 'play', L('Pokaż otwarcie jeszcze raz', 'Show the opening again'))}${item('drawer|quit', 'close', L('Zamknij program', 'Close the program'))}
    <hr>${site('www')}${site('video', 'YouTube')}<button class="only-phone" data-act="lang|${en() ? 'pl' : 'en'}">${en() ? 'Polski' : 'English'}</button><small>BioTop ${esc(st.version || '')}</small></div>`}</div>`;
}

view(() => {
  const quiet = st.view === 'work';
  return `<div class="top">
    ${['body', 'lab'].includes(st.view) && canUndo() ? `<button class="round undo" data-act="undo" ${st.busy ? 'disabled' : ''} aria-label="${L('Cofnij ostatnią zmianę', 'Undo the last change')}" title="${L('Cofnij ostatnią zmianę', 'Undo the last change')}">${icon('undo')}</button>` : ''}
    <div class="pair langs" role="group" aria-label="${L('Język', 'Language')}">${['pl', 'en'].map((l) => `<button data-act="lang|${l}" aria-pressed="${st.lang === l}">${l.toUpperCase()}</button>`).join('')}</div>
    <div class="pair themes" role="group" aria-label="${L('Tło', 'Background')}">${THEMES.map((t) => `<button data-act="theme|${t}" aria-pressed="${st.theme === t}" aria-label="${themeName(t)}" title="${themeName(t)}"><i class="${t}"></i></button>`).join('')}</div>
    <button class="round theme-one" data-act="theme|" aria-label="${L('Zmień tło, teraz', 'Change the background, now')}: ${themeName(st.theme)}"><i class="${st.theme}"></i></button>
    ${quiet ? '' : `${st.view === 'body' ? `<button class="second plain" data-act="lab|" title="${L('Wszystkie ustawienia tej bryły', 'Every setting of this body')}">${icon('all')}Studio</button>` : ''}${st.view === 'lab' && !st.busy ? `<button class="second plain" data-act="card|take" title="${L('Pliki, zapis, zdjęcie', 'Files, saving, a picture')}">${icon('open')}<span>${L('Zabierz', 'Take it')}</span></button>` : ''}`}
    ${menu()}</div>`;
});

Object.assign(acts, {
  lang: (l) => { st.lang = l; hush(); remember(); set({}); },
  theme: (t) => { st.theme = t || THEMES[(THEMES.indexOf(st.theme) + 1) % 3]; remember(); set({}); acts.repaint(); },
  maker: (who) => { if (who === 'ai' && (ai() || !providers().some((p) => p.available))) { acts.drawer('ai'); return; } choose(who === 'chat'); set({}); },
  menu: () => set({ menu: !st.menu }),
  undo: () => undo(),
});
changes.ai = (v) => { st.ai = v; st.model = null; remember(v === CHAT ? {} : { engine: v }); set({}); };

/** Who creates, asked before anything else: the AI in the program, or a chat the user has anyway. With the chat its three steps are told at once. */
export function maker() {
  const now = ai(), ready = providers().filter((p) => p.available), engine = now || ready.find((p) => p.id === recall('engine')) || ready[0];
  return `<div class="maker"><div class="makers" role="group" aria-label="${L('Kto tworzy', 'Who creates')}"><button data-act="maker|ai" aria-pressed="${Boolean(now)}">${icon('lab-ai')}<span><b>${L('AI w programie', 'AI in the program')}</b><small>${engine ? esc([aiName(engine.id), listed(engine, modelNow(engine))?.label.split(' (')[0].replace(/^Claude /, '')].filter(Boolean).join(', ')) : L('najpierw podłącz', 'connect it first')}</small></span></button><button data-act="maker|chat" aria-pressed="${!now}">${icon('chat')}<span><b>${L('Mój czat', 'My chat')}</b><small>${phone() ? L('bez kluczy', 'no keys') : L('ChatGPT, Gemini, Grok, Claude. Bez kluczy', 'ChatGPT, Gemini, Grok, Claude. No keys')}</small></span></button>${now && !phone() && st.drawer !== 'ai' ? `<button class="link" data-act="drawer|ai">${L('Zmień AI', 'Change the AI')}</button>` : ''}</div>
    ${now ? '' : `<ol class="three">${(phone() ? [L('Skopiuj', 'Copy'), L('Wklej w czacie', 'Paste in the chat'), L('Przynieś odpowiedź', 'Bring the answer')] : [L('Skopiujesz polecenie', 'Copy the command'), L('Wkleisz je w swoim czacie', 'Paste it in your chat'), L('Przyniesiesz odpowiedź', 'Bring the answer back')]).map((t) => `<li>${t}</li>`).join('')}</ol>`}</div>`;
}
changes.model = (v) => { st.model = v; remember(); set({}); };

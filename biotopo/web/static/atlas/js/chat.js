/** An ordinary chat instead of a connected AI: copy the command, paste it in the chat, paste the answer back. Three steps on one screen, and always one sentence about what to do now. */
import { L, $, acts, changes, esc, inputs, phone, quoted, remember, say, set, st, toast, view } from './core.js';
import { post } from './api.js';
import { buildFromChat, projectName } from './program.js';
import { canPaste, copyText } from './copy.js';
import { addPicture, pictureIn } from './refs.js';
import { wishes } from './imagination.js';
import { prepareFresh } from './room_new.js';
import { icon, mark } from './icons.js';

const CHATS = [['ChatGPT', 'https://chatgpt.com/'], ['Gemini', 'https://gemini.google.com/app'], ['Grok', 'https://grok.com/'], ['Claude', 'https://claude.ai/new']];
let scene;
export const useChat = (s) => { scene = s; };
const c = () => st.chat;
const isPicture = () => ['concept', 'picture'].includes(c()?.what);
/** What survives when a phone throws the page away while the user is in the chat. */
const keep = () => { const q = c(); remember({ chat: q ? { what: q.what, prompt: q.prompt, base: q.base, step: q.step, earlier: q.earlier, image: q.image, at: Date.now() } : null }); };

/** `what`: create | change | concept (a picture before the body) | picture (of the body on the screen). */
export async function openChat(what, prompt, more = {}) {
  const over = ['change', 'picture'].includes(what), own = Symbol('chat');
  st.chat = { what, prompt, step: 1, text: '', base: null, answer: '', earlier: [], said: null, byHand: false, image: false, picture: null, style: 'studio_pbr', ...more, own };
  set(over ? { view: st.view === 'lab' ? 'lab' : 'body', card: 'chat', tray: false, place: null, menu: false } : { view: 'chat', card: null, menu: false, drawer: null });
  if (over && st.lab) st.lab.room = 'make';
  if (!over) { st.prompt = prompt; scene.empty(); }
  keep();
  await command(own);
}

/** The command is fetched beforehand: a phone lets a page copy only right after a touch. */
async function command(own = c().own) {
  const q = c();
  try {
    const r = isPicture() ? await post('/api/ai/chat_image_prompt', { prompt: q.prompt, mode: q.what === 'picture' ? 'render_3d' : 'concept', style: q.style, include_current_spec: q.what === 'picture', lang: st.lang })
      : await post('/api/atlas/chat/ask', { what: q.what, prompt: q.prompt, lang: st.lang, image: Boolean(q.image), ...(q.what === 'create' ? wishes() : {}), priorities: st.goals || (q.what === 'change' ? st.program?.spec?.design_priorities : null) || [] });
    if (c()?.own !== own) return;
    Object.assign(q, { text: r.text || r.prompt_text, base: q.base || r.base || null, lang: st.lang, styles: r.styles });
  } catch (e) { if (c()?.own === own) q.said = { pl: e.message, en: e.message }; }
  set({});
}

/** Comes back to a chat that was going on when the page was closed. */
export function resumeChat(was) {
  if (!was || Date.now() - was.at > 6 * 3600e3 || !was.what) return false;
  openChat(was.what, was.prompt, { base: was.base, step: Math.max(2, was.step), earlier: was.earlier || [], image: was.image });
  return true;
}
export const forgetChat = () => { st.chat = null; keep(); };

// ---------------------------------------------------------------- the screen
const now = () => { const q = c(); if (q.busy) return L('Czytam odpowiedź…', 'Reading the answer…'); return [L('Teraz skopiuj polecenie.', 'Now copy the command.'), L('Teraz wklej je w swoim czacie i wyślij.', 'Now paste it in your chat and send it.'), isPicture() ? L('Gdy czat narysuje obraz, wklej go tutaj.', 'When the chat has drawn the picture, paste it here.') : q.earlier.length ? L('Teraz wklej dalszy ciąg odpowiedzi.', 'Now paste the rest of the answer.') : L('Gdy czat odpowie, skopiuj całą odpowiedź i wklej ją tutaj.', 'When the chat has replied, copy the whole answer and paste it here.')][q.step - 1]; };
const button = (main, act, pic, text, off = false) => `<button class="${main ? 'main' : 'second'}" data-act="${act}" ${off ? 'disabled' : ''}>${icon(pic)}${text}</button>`;

function copying() {
  const q = c(), kinds = Object.entries(q.styles || {});
  return `${isPicture() && kinds.length ? `<label class="field"><span>${L('Styl', 'Style')}</span><select data-in="chat-style" data-key="chat-style">${kinds.map(([id, m]) => `<option value="${esc(id)}"${id === q.style ? ' selected' : ''}>${esc(L(m.label_pl, m.label_en).replace(/^[^\p{L}\d]+/u, ''))}</option>`).join('')}</select></label>` : ''}
    <div class="row">${button(q.step === 1, 'chat-copy', 'copy', q.step === 1 ? L('Skopiuj polecenie', 'Copy the command') : L('Skopiuj jeszcze raz', 'Copy it again'), !q.text)}${q.what === 'picture' ? button(false, 'photo', 'photo', L('Zapisz zdjęcie bryły', 'Save a picture of the body')) : ''}</div>
    ${q.byHand ? `<p class="warn">${L('Schowek jest zablokowany. Tekst jest zaznaczony: skopiuj go ręcznie (Ctrl+C, a na telefonie przytrzymaj palec i wybierz „Kopiuj”).', 'The clipboard is locked. The text is selected: copy it by hand (Ctrl+C, or on a phone hold your finger on it and choose “Copy”).')}</p><textarea class="by-hand" readonly rows="5" data-key="chat-command">${esc(q.text)}</textarea><button class="link" data-act="chat-copied">${L('Skopiowane, dalej', 'Copied, go on')}</button>` : q.text ? `<details data-keep="chat-command"><summary>${L('Pokaż polecenie', 'Show the command')}</summary><textarea readonly rows="9" data-key="chat-shown" aria-label="${L('Polecenie do czatu', 'The command for the chat')}">${esc(q.text)}</textarea></details>` : ''}`;
}
const where = () => `<div class="chips">${CHATS.map(([name, url]) => `<a href="${url}" target="_blank" rel="noopener" data-act="chat-went">${name}${icon('out')}</a>`).join('')}</div>
  <p class="quiet">${c().what === 'picture' ? L('Razem z poleceniem dołącz zdjęcie bryły.', 'Attach the picture of the body to the command.') : c().image ? L('Dołącz do niego obraz, chyba że jest już w tej rozmowie.', 'Attach the picture to it, unless this chat already has it.') : L('Wystarczy darmowe okno. Może to być każdy inny czat.', 'The free version is enough. Any other chat will do too.')}</p>`;
const telling = () => { const s = c().said; return !s ? '' : `<div class="said-back" role="alert"><p class="warn">${esc(say(s))}</p>${s.tell ? `<p>${L('Napisz w czacie:', 'Write in the chat:')} <b>${esc(say(s.tell))}</b></p>${button(false, 'chat-tell', 'copy', L('Skopiuj to zdanie', 'Copy this sentence'))}` : ''}</div>`; };
function answering() {
  const q = c();
  if (isPicture()) return `${q.picture ? `<img class="from-chat" src="${esc(q.picture.url)}" alt="${L('Obraz z czatu', 'Picture from the chat')}">` : ''}<div class="row">${q.picture && q.what === 'concept' ? button(true, 'chat-body', 'next', L('Zrób z tego bryłę', 'Make a body of it')) : ''}${q.picture ? `<a class="second" href="${esc(q.picture.url)}" download target="_blank">${icon('open')}${L('Otwórz obraz', 'Open the picture')}</a>` : ''}<label class="second file">${icon('photo')}${q.picture ? L('Inny obraz', 'Another picture') : L('Wybierz obraz', 'Pick the picture')}<input type="file" accept="image/*" data-in="chat-picture"></label></div>${q.picture ? '' : `<p class="quiet">${L('Możesz go też wkleić klawiszami Ctrl+V.', 'You can also paste it with Ctrl+V.')}</p>`}`;
  return `${telling()}<textarea rows="${phone() ? 3 : 4}" data-in="chat-answer" data-key="chat-answer" spellcheck="false" placeholder="${q.earlier.length ? L('Dalszy ciąg odpowiedzi', 'The rest of the answer') : L('Odpowiedź z czatu', 'The answer from the chat')}" aria-label="${L('Odpowiedź z czatu', 'The answer from the chat')}">${esc(q.answer)}</textarea>
    <div class="row">${button(q.step === 3, 'chat-read', 'next', q.what === 'change' ? L('Zmień bryłę', 'Change the body') : L('Dalej: siły', 'Next: the forces'), q.busy)}${canPaste() ? button(false, 'chat-paste', 'paste', L('Wklej', 'Paste')) : ''}<label class="link file">${L('albo z pliku', 'or from a file')}<input type="file" accept=".json,.txt,.md,application/json,text/plain" data-in="chat-file"></label></div>
    ${q.earlier.length ? `<button class="link" data-act="chat-again">${L('Zacznij odpowiedź od nowa', 'Start the answer again')}</button>` : ''}`;
}
function steps() {
  const q = c(), names = [L('Polecenie', 'The command'), L('Twój czat', 'Your chat'), isPicture() ? L('Obraz z czatu', 'The picture from the chat') : L('Odpowiedź', 'The answer')];
  return `<p class="lead" aria-live="polite">${now()}</p><ol class="steps chat-steps">${[copying, where, answering].map((body, i) => `<li class="${i + 1 < q.step ? 'done' : i + 1 === q.step ? 'now' : ''}"><b>${i + 1}. ${names[i]}</b>${body()}</li>`).join('')}</ol>`;
}
const kinds = () => { const q = c(), two = ['create', 'concept'].includes(q.what) ? [['create', L('Bryła', 'Body')], ['concept', L('Najpierw obraz', 'A picture first')]] : [['change', L('Zmiana', 'Change')], ['picture', L('Obraz tej bryły', 'Picture of this body')]]; return `<div class="pair">${two.map(([k, t]) => `<button data-act="chat-kind|${k}" aria-pressed="${q.what === k}">${t}</button>`).join('')}</div>`; };

/** Beside the body: a change of it, or a picture of it. */
export const chatCard = () => (c() ? `<h2>${L('Zwykły czat', 'An ordinary chat')}</h2>${kinds()}${c().what === 'change' ? `<label class="wish"><span>${L('Co zmienić', 'What to change')}</span><textarea rows="2" data-in="chat-prompt" data-key="chat-prompt" placeholder="${L('np. lżejsze oparcie', 'e.g. a lighter back')}">${esc(c().prompt)}</textarea></label>` : ''}${steps()}` : '');

view(() => {
  if (st.view !== 'chat' || !c()) return '';
  return `<section class="plan chat" data-scroll="chat"><header><button class="logo" data-act="home" aria-label="${L('BioTop, na początek', 'BioTop, to the start')}">${mark}BioTop</button><h1>${L('Mój czat', 'My chat')}</h1><p class="said">${quoted(esc(c().prompt))}</p></header>${kinds()}${steps()}<footer><button class="second" data-act="chat-home">${icon('back')}${L('Zmień opis', 'Change the description')}</button></footer></section>`;
}, () => { const t = $('.by-hand'); if (t && c()?.select) { c().select = false; t.focus({ preventScroll: true }); t.select(); t.setSelectionRange(0, t.value.length); } if (c()?.scroll) { c().scroll = false; $('.chat-steps .now')?.scrollIntoView({ block: c().said ? 'start' : 'nearest' }); } if (c()?.text && c().lang !== st.lang && !c().asking) { c().asking = true; command().finally(() => { if (c()) c().asking = false; }); } });

// ---------------------------------------------------------------- what the buttons do
const step = (n) => { const q = c(), next = Math.max(q.step, n); q.scroll = next !== q.step || Boolean(q.said); q.step = next; keep(); set({}); };
async function read() {
  const q = c(), text = q.answer.trim(), gone = () => c() !== q;             // another chat or another command meanwhile: this answer has nobody to go to
  if (q.what === 'change' && !q.base) { toast(L('Najpierw skopiuj polecenie do tej zmiany.', 'First copy the command for this change.')); return; }
  q.busy = true;
  q.said = null;
  set({});
  try {
    const r = await post('/api/atlas/chat/read', { what: q.what, text, earlier: q.earlier, prompt: q.prompt, base: q.what === 'change' ? q.base : null });
    if (gone()) return;
    q.busy = false;
    const notes = r.notes.map(say).join(' ');
    if (q.what === 'change') { if (notes) toast(notes, 9000); await buildFromChat({ what: 'change', spec: r.spec, base: q.base, prompt: q.prompt }, q.prompt); return; }
    prepareFresh();
    set({ view: 'forces', forces: { chat: true, spec: r.spec, items: r.forces.items, say: r.forces.say, notes }, asking: false });
  } catch (e) {
    if (gone()) return;
    q.busy = false;
    q.said = e.detail?.pl ? e.detail : { pl: e.message, en: e.message };
    if (e.detail?.more) { q.earlier = [...q.earlier, text]; q.answer = ''; }
    if (e.detail?.code === 'other_project') { Object.assign(q, { base: null, step: 1, answer: '', earlier: [], text: '' }); keep(); set({}); command(); return; }      // the answer was for the former project
    step(3);
  }
}
const picture = async (file) => { const p = await addPicture(file); if (p && c()) { c().picture = p; step(3); } };

Object.assign(acts, {
  'chat-copy': async () => { const q = c(); if (await copyText(q.text)) { q.byHand = false; toast(L('Polecenie skopiowane.', 'The command is copied.')); step(2); } else { q.byHand = q.select = true; set({}); } },
  'chat-copied': () => { c().byHand = false; step(2); },
  'chat-went': () => { setTimeout(() => step(3), 400); },
  'chat-tell': async () => { toast(await copyText(say(c().said.tell)) ? L('Skopiowane. Wklej to w czacie.', 'Copied. Paste it in the chat.') : L('Schowek jest zablokowany, przepisz to zdanie.', 'The clipboard is locked, please retype the sentence.')); },
  'chat-paste': async () => { try { c().answer = await navigator.clipboard.readText(); step(3); if (c().answer.trim()) read(); } catch { toast(L('Przeglądarka nie dała dostępu do schowka. Wklej ręcznie w pole.', 'The browser did not let the page read the clipboard. Paste it into the field by hand.')); } },
  'chat-read': () => read(),
  'chat-again': () => { Object.assign(c(), { earlier: [], answer: '', said: null }); step(3); },
  'chat-kind': (k) => { if (c().what !== k) openChat(k, k === 'picture' ? projectName() : c().what === 'picture' ? '' : c().prompt); },
  'chat-body': () => openChat('create', c().prompt, { image: true }),
  'chat-home': () => { forgetChat(); acts.home(); $('.ask textarea')?.focus(); },
  'chat-back': () => { st.forces = null; set({ view: 'chat' }); },
});
inputs['chat-answer'] = (v) => { c().answer = v; };
inputs['chat-prompt'] = (v) => { c().prompt = v; };
changes['chat-prompt'] = (v) => { Object.assign(c(), { prompt: v.trim(), step: 1, text: '' }); keep(); if (v.trim()) command(); else set({}); };
changes['chat-style'] = (v) => { c().style = v; c().step = 1; command(); };
changes['chat-picture'] = (_v, e) => { picture(e.files?.[0]); e.value = ''; };
changes['chat-file'] = async (_v, e) => { const f = e.files?.[0]; if (f) { c().answer = await f.text(); step(3); read(); } };
document.addEventListener('paste', (e) => { const f = isPicture() && (st.view === 'chat' || st.card === 'chat') && pictureIn(e.clipboardData); if (f) { e.preventDefault(); picture(f); } });
document.addEventListener('visibilitychange', () => { if (!document.hidden && c()?.step === 2 && (st.view === 'chat' || st.card === 'chat')) step(3); });   // back from the chat

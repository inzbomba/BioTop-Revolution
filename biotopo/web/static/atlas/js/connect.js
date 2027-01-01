/** Who creates: everything that can design for BioTop, one card each, first what works on this computer. What is missing is connected here, in a few steps for people. */
import { L, acts, changes, esc, inputs, remember, set, st, toast, view } from './core.js';
import { get, post } from './api.js';
import { CHAT, ai, aiName, choose, listed, modelNow, modelsOf, providers } from './program.js';
import { copyText } from './copy.js';
import { icon } from './icons.js';

const link = (url, text) => `<a href="${url}" target="_blank" rel="noopener">${text}</a>`;
const copy = (what, text) => `<button class="second" data-act="engine-copy|${what}">${icon('copy')}${text}</button>`;
const code = (text) => `<button class="typed" data-act="engine-copy|=${text}" title="${L('Kopiuj', 'Copy')}"><code>${text}</code>${icon('copy')}</button>`;
/** id: [name, what one needs, the steps, those for a program that is there but not signed in]. */
const ENGINES = () => ({
  claude_cli: ['Claude Code', L('masz płatne konto Claude', 'you have a paid Claude account'),
    [`${link('https://code.claude.com/docs/en/setup', L('Zainstaluj Claude Code', 'Install Claude Code'))} ${L('ze strony Anthropic.', 'from the Anthropic site.')}`, L('Uruchom je raz i zaloguj się swoim kontem Claude.', 'Start it once and sign in with your Claude account.')],
    [`${L('Otwórz terminal i wpisz', 'Open a terminal and type')} ${code('claude auth login')}`, L('Zaloguj się w przeglądarce swoim kontem Claude.', 'Sign in with your Claude account in the browser.')]],
  codex_cli: ['ChatGPT (Codex)', L('masz ChatGPT Plus albo Pro', 'you have ChatGPT Plus or Pro'),
    [`${link('https://developers.openai.com/codex/cli', L('Zainstaluj Codex', 'Install Codex'))} ${L('ze strony OpenAI.', 'from the OpenAI site.')}`, L('Uruchom go raz i zaloguj się swoim kontem ChatGPT.', 'Start it once and sign in with your ChatGPT account.')],
    [`${L('Otwórz terminal i wpisz', 'Open a terminal and type')} ${code('codex login')}`, L('Zaloguj się w przeglądarce swoim kontem ChatGPT.', 'Sign in with your ChatGPT account in the browser.')]],
  antigravity_mcp: ['Antigravity', L('masz Antigravity od Google', 'you have Google Antigravity')],
  ollama_local: ['Ollama', L('darmowe, na tym komputerze, bez internetu', 'free, on this computer, without the internet'),
    [`${link('https://ollama.com/download', L('Zainstaluj Ollamę', 'Install Ollama'))}.`, `${L('Pobierz model: otwórz terminal i wpisz', 'Get a model: open a terminal and type')} ${code('ollama pull qwen3:8b')}`]],
});
/** The service, its key in the program, its AI, where the key comes from. */
const KEYS = () => ({
  claude_api: ['Claude', 'ANTHROPIC_API_KEY', 'platform.claude.com', 'https://platform.claude.com/settings/keys'], openai_api: ['ChatGPT', 'OPENAI_API_KEY', 'platform.openai.com', 'https://platform.openai.com/api-keys'],
  gemini_api: ['Gemini', 'GEMINI_API_KEY', 'aistudio.google.com', 'https://aistudio.google.com/apikey'], grok_api: ['Grok', 'XAI_API_KEY', 'console.x.ai', 'https://console.x.ai/team/default/api-keys'],
});
/** What was typed as a key lives only here and in the field: not in the state of the page, not in its HTML, not in the memory of the browser. */
let typed = '', info = null, asking = false;
const engine = (id) => st.engines?.subscription_engines?.find((e) => e.id === id);
const provider = (id) => providers().find((p) => p.id === id);
const forget = () => { typed = ''; };

/** [state in words, works?, its one button: [words, act]] */
function standing(id) {
  if (id === CHAT) return [L('działa', 'works'), true, null];
  if (id === 'antigravity_mcp') return engine(id)?.available ? [L('działa', 'works'), true, [L('Jak używać', 'How to use it'), `engine|${id}`]] : [L('niepodłączone', 'not connected'), false, [L('Podłącz', 'Connect'), `engine|${id}`]];
  if (KEYS()[id]) return provider(id)?.available ? [L('działa', 'works'), true, null] : [L('bez klucza', 'no key'), false, [L('Podłącz', 'Connect'), `engine|${id}`]];
  if (engine(id)?.signed_in === false) return [L('niezalogowane', 'not signed in'), false, [L('Podłącz', 'Connect'), `engine|${id}`]];
  if (provider(id)?.available) return [L('działa', 'works'), true, null];
  if (id === 'ollama_local' && engine(id)?.installed) return [L('brak modelu', 'no model'), false, [L('Podłącz', 'Connect'), `engine|${id}`]];
  return [L('nie ma programu', 'not installed'), false, [L('Jak zainstalować', 'How to install'), `engine|${id}`]];
}
const steps = (list) => `<ol class="do-it">${list.map((t) => `<li><span>${t}</span></li>`).join('')}</ol>`;
const again = () => `<button class="main" data-act="engine-check" ${asking ? 'disabled' : ''}>${asking ? L('Sprawdzam…', 'Checking…') : L('Gotowe, sprawdź', 'Done, check it')}</button>`;
function keyForm(id) {
  const [name, , where, url] = KEYS()[id], has = provider(id)?.available, said = st.keySaid, q = { refused: L(`${name} nie przyjmuje tego klucza. Sprawdź, czy jest skopiowany w całości i czy nie wygasł.`, `${name} does not accept this key. Check that all of it was copied and that it has not expired.`), not_a_key: L('To nie wygląda na klucz. Skopiuj go w całości, bez spacji.', 'This does not look like a key. Copy all of it, without spaces.'), unreachable: L('Nie udało się sprawdzić klucza, bo usługa nie odpowiada. Nie został zapisany.', 'The key could not be checked, because the service does not answer. It was not saved.') }[said];
  if (st.engines?.public_demo) return `<p>${L('To jest pokaz w sieci. Klucz podłączysz w BioTopie na swoim komputerze.', 'This is a demo on the web. Connect a key in BioTop on your own computer.')}</p>`;
  return `<p>${L('Klucz weźmiesz ze strony', 'The key comes from')} ${link(url, where)}. ${L('Płacisz tej firmie za każde użycie, osobno od abonamentu.', 'You pay that company for every use, apart from a subscription.')}</p>
    <label class="key-field"><span>${has ? L('Nowy klucz', 'A new key') : L('Klucz', 'The key')}</span><input type="password" data-in="api-key" data-key="api-key" data-enter="key-save|${id}" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="${L('wklej tutaj', 'paste it here')}"></label>
    ${q ? `<p class="warn" role="alert">${q}</p>` : ''}
    <div class="row"><button class="main" data-act="key-save|${id}" ${asking ? 'disabled' : ''}>${asking ? L('Sprawdzam…', 'Checking…') : L('Sprawdź i zapisz', 'Check and save')}</button>${said === 'unreachable' ? `<button class="second" data-act="key-save|${id}|unchecked">${L('Zapisz bez sprawdzania', 'Save it unchecked')}</button>` : ''}${has ? `<button class="second warn" data-act="key-drop|${id}">${st.dropping === id ? L('Na pewno usunąć?', 'Really remove?') : L('Usuń klucz', 'Remove the key')}</button>` : ''}</div>
    <p class="quiet">${L('Klucz zostaje na tym komputerze. BioTop nigdy go nie pokaże ani nie zapisze w projekcie.', 'The key stays on this computer. BioTop never shows it and never saves it in a project.')}</p>`;
}
function inside(id) {
  if (KEYS()[id]) return keyForm(id);
  if (id === 'antigravity_mcp') {
    const on = engine(id)?.available;
    return `${steps([`${L('Skopiuj wiadomość dla Antigravity.', 'Copy the message for Antigravity.')}${copy('agent', L('Kopiuj wiadomość', 'Copy the message'))}`, L('Wklej ją w czacie Antigravity. Agent sam podłączy BioTop i powie, co kliknąć.', 'Paste it in the chat of Antigravity. The agent connects BioTop and says what to click.'), L('Tam też pisz, co chcesz stworzyć. Bryła pokaże się tutaj.', 'Write there what you want to create. The body shows up here.')])}
      <p class="${on ? 'quiet' : 'working'}" aria-live="polite">${on ? L('Agent już używał BioTopu.', 'The agent has used BioTop already.') : `<i class="pulse"></i><span>${L('Czekam na pierwszy znak od Antigravity.', 'Waiting for the first sign from Antigravity.')}</span>`}</p>`;
  }
  const [, , install, login] = ENGINES()[id];
  return `${steps([...(engine(id)?.signed_in === false ? login : install), L('Wróć tutaj i sprawdź.', 'Come back here and check.')])}${again()}`;
}
function card(id, name, need) {
  const [state, works, button] = standing(id), used = (ai()?.id || CHAT) === id, open = st.engine === id, models = used && id !== CHAT ? modelsOf(ai()) : [], model = used ? listed(ai(), modelNow())?.id : null;
  const act = used ? `<b class="now">${L('tworzy teraz', 'creates now')}</b>` : button ? `<button class="second" data-act="${button[1]}" aria-expanded="${open}">${button[0]}</button>` : `<button class="second" data-act="engine-use|${id}" aria-label="${L('Użyj', 'Use')}: ${esc(name)}">${L('Użyj', 'Use')}</button>`;
  return `<li class="engine${works ? ' works' : ''}${used ? ' used' : ''}"><div class="whose"><p><b>${esc(name)}</b> <span class="state"><i></i>${state}</span></p><small>${need}</small></div>${act}
    ${models.length > 1 ? `<label class="which"><span>${L('Model', 'Model')}</span><select data-in="model" data-key="model">${models.map((m) => `<option value="${esc(m.id)}"${m.id === model ? ' selected' : ''}>${esc(m.label.split(' (')[0])}</option>`).join('')}</select></label>` : ''}
    ${KEYS()[id] && works ? `<button class="link" data-act="engine|${id}" aria-expanded="${open}">${L('Zmień albo usuń klucz', 'Change or remove the key')}</button>` : ''}${open ? `<div class="how-to">${inside(id)}</div>` : ''}</li>`;
}
/** For those who know what a terminal is: the only place with paths, commands and addresses. */
function experts() {
  const e = st.engines, path = (id, name, how) => (engine(id)?.binary ? `<li><b>${name}</b> <code>${esc(engine(id).binary)}</code> ${how}</li>` : '');
  return `<details data-keep="experts"><summary>${L('Dla znających się', 'For experts')}</summary><ul class="plainlist experts">${path('claude_cli', 'Claude Code', '<code>claude -p</code>')}${path('codex_cli', 'Codex', '<code>codex exec</code>')}${engine('grok_bridge')?.available ? path('grok_bridge', 'Grok Bot', '') : ''}
    ${e.public_demo ? '' : `<li><b>${L('Klucze', 'Keys')}</b> <code>${esc(e.env_file_path)}</code></li>`}<li><b>MCP</b> ${copy('mcp', L('Kopiuj konfigurację', 'Copy the configuration'))}</li><li>${link('/docs', 'Swagger API')}, ${link('/llms.txt', 'llms.txt')}, ${link(`/help?doc=ai&lang=${st.lang}`, L('instrukcja dla agentów', 'the guide for agents'))}</li></ul></details>`;
}
/** `rest`: those that have to be connected first; else the ones that work now, with the ordinary chat among them. */
export function makers(rest = false) {
  if (!st.engines) return rest ? '' : `<p class="working" aria-live="polite"><i class="pulse"></i><span>${L('Sprawdzam, co działa na tym komputerze.', 'Checking what works on this computer.')}</span></p>`;
  const all = [...Object.entries(ENGINES()).map(([id, [name, need]]) => [id, name, need]), ...(provider('grok_bridge')?.available ? [['grok_bridge', aiName('grok_bridge'), L('przez folder na tym komputerze', 'through a folder on this computer')]] : []), ...(ai()?.id === 'gemini_cli' ? [['gemini_cli', aiName('gemini_cli'), L('płatne za użycie', 'paid per use')]] : []),
    ...Object.entries(KEYS()).map(([id, [name]]) => [id, `${name}, ${L('klucz API', 'API key')}`, L('płatne za każde użycie', 'paid for every use')])];
  const works = all.filter(([id]) => standing(id)[1]), missing = all.filter(([id]) => !standing(id)[1]), chat = [CHAT, L('Dowolny czat', 'Any chat'), L('przeklejasz polecenie i odpowiedź, bez podłączania', 'you paste the command and the answer, nothing to connect')];
  if (!rest) return `<ul class="engines">${[...works, chat].map((c) => card(...c)).join('')}</ul>`;
  return missing.length ? `<details data-keep="engines-rest"${works.length ? '' : ' open'}><summary>${L('Inne, do podłączenia', 'Others, to connect')} (${missing.length})</summary><ul class="engines">${missing.map((c) => card(...c)).join('')}</ul></details>` : '';
}
export { experts };

/** Asks the program what works; `fresh`: also asks Claude Code and Codex anew whether they are signed in. */
export async function lookForEngines(fresh = false) {
  const r = await get(`/api/ai/settings${fresh ? '?fresh=true' : ''}`).catch(() => null);
  if (r) heard(r);
  return r;
}
function heard(r) { st.engines = r; if (st.program && r.ai_status) st.program.ai_status = r.ai_status; set({}); }
const agentCame = () => Boolean(engine('antigravity_mcp')?.available);
setInterval(async () => {
  if (st.drawer !== 'ai' || !st.engines || agentCame()) return;
  const v = await get('/api/version').catch(() => null);
  if (v?.mcp_status?.connected && !agentCame()) { await lookForEngines(); toast(L('Antigravity jest podłączone.', 'Antigravity is connected.')); }
}, 4000);
view(() => { if (st.drawer !== 'ai') forget(); return ''; }, () => { const e = document.querySelector('[data-key="api-key"]'); if (e && typed) e.value = typed; });       // the page is drawn anew around it

inputs['api-key'] = (v) => { typed = v; };
Object.assign(acts, {
  engine: async (id) => {
    forget();
    set({ engine: st.engine === id ? null : id, keySaid: null, dropping: null });
    if (id === 'antigravity_mcp') info ||= await get('/api/ai/integration-info').catch(() => null);          // ready before the button is pressed: a clipboard does not wait
  },
  'engine-use': (id) => { forget(); st.engine = null; if (id === CHAT) { choose(true); set({}); } else changes.ai(id); },
  'engine-check': async () => {
    const id = st.engine;
    asking = true;
    set({});
    const r = await lookForEngines(true);
    asking = false;
    if (r && standing(id)[1]) { st.engine = null; changes.ai(id); toast(L(`${ENGINES()[id][0]} działa i będzie tworzyć.`, `${ENGINES()[id][0]} works and will create.`)); return; }
    set({});
    toast(r ? L('Jeszcze nie widzę tego programu albo nie jest zalogowany.', 'The program is not seen yet, or it is not signed in.') : L('Program nie odpowiada.', 'The program does not answer.'), 7000);
  },
  'engine-copy': async (what) => {
    if (!what.startsWith('=')) info ||= await get('/api/ai/integration-info').catch(() => null);
    const text = what.startsWith('=') ? what.slice(1) : what === 'mcp' ? info?.mcp_config && JSON.stringify(info.mcp_config, null, 2) : info && L(info.agent_prompt_pl, info.agent_prompt_en);
    toast(text && await copyText(text) ? L('Skopiowane.', 'Copied.') : L('Nie udało się skopiować.', 'It could not be copied.'));
  },
  'key-save': async (v) => {
    const [id, unchecked] = v.split('|'), value = typed.trim();
    if (!value || asking) { if (!value) toast(L('Najpierw wklej klucz.', 'Paste the key first.')); return; }
    asking = true;
    set({ keySaid: null });
    try {
      const r = await post('/api/ai/connect_key', { name: KEYS()[id][1], value, unchecked: unchecked === 'unchecked' });
      asking = false;
      if (!r.ok) { set({ keySaid: r.reason }); return; }
      forget();
      Object.assign(st, { engine: null, keySaid: null });
      heard(r.settings);
      changes.ai(id);
      toast(r.reason === 'good' ? L('Klucz działa i jest zapisany.', 'The key works and is saved.') : L('Klucz jest zapisany, ale niesprawdzony.', 'The key is saved, but not checked.'));
    } catch (e) { asking = false; set({}); toast(e.message, 8000); }
  },
  'key-drop': async (id) => {
    if (st.dropping !== id) { set({ dropping: id }); return; }
    forget();
    try {
      const r = await post('/api/ai/settings', { keys: { [KEYS()[id][1]]: '' } });
      if (st.ai === id) { st.ai = null; remember({ engine: null }); }
      Object.assign(st, { dropping: null, engine: null, keySaid: null });
      heard(r);
      toast(L('Klucz usunięty z tego komputera.', 'The key is removed from this computer.'));
    } catch (e) { toast(e.message, 8000); }
  },
});

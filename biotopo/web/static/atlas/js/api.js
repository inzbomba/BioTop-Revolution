/** Talking to the program. Errors come out as sentences in the language of the screen. */
import { L, en, say } from './core.js';
import { toEnglish } from '/static/js/labels.js';
import { unpack } from './model.js';

const KEY = 'biotop_api_key';                                      // the same place in which the full screen keeps it
const head = (more) => { const k = sessionStorage.getItem(KEY); return k ? { ...more, 'X-API-Key': k } : more; };

/** One sentence of the program: {pl, en}, "po polsku / in English", or Polish alone, which the list of labels knows. */
function sentence(detail) {
  if (typeof detail !== 'string') return say(detail);
  const [pl, english] = detail.split(/ \/ (?=[A-Z])/);
  return en() ? english || toEnglish(detail) : pl;
}

export class Refused extends Error {
  constructor(status, detail) {
    super(sentence(detail) || detail?.message || L(`Program odmówił (${status}).`, `The program refused (${status}).`));
    this.status = status;
    this.detail = detail;
  }
}

let hear = () => {};
/** `f(true)` after every answer, also a refusal; `f(false)` when nobody answered. */
export const watchLine = (f) => { hear = f; };

async function call(url, options = {}, again = true) {
  let r;
  try { r = await fetch(url, { ...options, headers: head(options.headers || {}) }); } catch (e) { hear(false); throw Object.assign(new Error(L('Nie ma połączenia z programem.', 'There is no connection with the program.')), { offline: true, cause: e }); }
  hear(true);
  if (r.status === 401 && again) {
    const k = prompt(L('Program wymaga klucza dostępu (BIOTOPO_API_KEY):', 'The program needs an access key (BIOTOPO_API_KEY):'));
    if (k?.trim()) { sessionStorage.setItem(KEY, k.trim()); return call(url, options, false); }
  }
  if (!r.ok) throw new Refused(r.status, (await r.json().catch(() => ({}))).detail);
  return r;
}

export const get = async (url) => (await call(url)).json();
export const post = async (url, body = {}) => (await call(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })).json();
export const send = async (url, form) => (await call(url, { method: 'POST', body: form })).json();
export const remove = async (url) => (await call(url, { method: 'DELETE' })).json();
export const binary = async (url) => unpack(await (await call(url)).arrayBuffer());

/** A file to the disk of the user; the name comes from the server. */
export async function download(url) {
  const r = await call(url), name = /filename\*?=(?:utf-8'')?"?([^";]+)/i.exec(r.headers.get('content-disposition') || '')?.[1] || url.split('/').pop(), a = document.createElement('a');
  a.href = URL.createObjectURL(await r.blob());
  a.download = decodeURIComponent(name);
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  return a.download;
}

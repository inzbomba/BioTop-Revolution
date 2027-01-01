/** The strip of small pictures: every round of the loop, or the last bodies of this window. One touch brings any of them back. */
import { L, acts, esc, num, say, set, st, toast } from './core.js';
import { binary, post } from './api.js';
import { materialColor, shownRound, work } from './program.js';
import { seen } from './compare.js';
import { openLab } from './settings.js';

let scene;
export const useRounds = (s) => { scene = s; };
const KEEP = {};                                                     // job -> {round: picture}
/** A small picture of what is on the scene, once it has come to rest. */
export async function picture() {
  for (let i = 0; i < 40 && !(scene.still && !scene.leaving); i += 1) await new Promise((r) => setTimeout(r, 120));
  return scene.portrait?.(1, 208, 152) || '';
}

/** Shows the body of a round in place of the one before it, with a soft passage. */
export async function showRound(n) {
  const lab = openLab(), job = lab.job.job_id, data = await binary(`/api/atlas/round/${encodeURIComponent(job)}/${n}`).catch(() => null);
  if (!data || openLab().job?.job_id !== job) return false;
  data.color = materialColor(data.material);
  data.look = scene.models.body?.look;
  scene.add('body', data);
  scene.show('body', { grow: true, keep: true });
  shownRound();
  lab.round = n;
  set({});
  pictureOf(n);
  return true;
}
/** Keeps a small picture of the round that is on the scene. */
export function pictureOf(n) {
  const job = openLab().job?.job_id, pics = (KEEP[job] ||= {});
  if (!pics[n]) picture().then((p) => { if (openLab().job?.job_id === job && openLab().round === n) { pics[n] = p; set({}); } });
}

/** What the critic had corrected in this round, one line for each, and what could not be done. */
const corrected = (h) => { const m = h.mended, rows = [...(m?.done || []), ...(m?.skipped || [])]; return rows.length ? `<details class="notes"><summary>${L(`Poprawki tej rundy (${m.done.length})`, `Corrections of this round (${m.done.length})`)}</summary><ul class="plainlist">${rows.map((q) => `<li>${esc(say(q))}${q.why && !m.skipped.includes(q) ? `<small>${esc(q.why)}</small>` : ''}</li>`).join('')}</ul></details>` : ''; };
const cell = (act, on, best, pic, name, about) => `<button data-act="${act}" aria-pressed="${on}" title="${esc(about)}"><img src="${esc(pic)}" alt=""><span>${name}${best ? ` <em>${L('najlepsza', 'the best')}</em>` : ''}</span></button>`;
export function strip() {
  if (st.fresh || !st.program?.stl_url || ['parts', 'beds'].includes(st.layer)) return '';
  const lab = openLab(), j = lab.job, rounds = (j?.history || []).filter((h) => h.has_body);
  if (rounds.length) {
    const pics = KEEP[j.job_id] || {}, now = rounds.find((h) => h.iteration === lab.round) || rounds.at(-1), score = now.score_0_10;
    return `<section class="film-strip sheet" aria-label="${L('Rundy', 'Rounds')}"><p aria-live="polite">${j.kept_yours && !lab.round ? L('Rundy AI czekają. Na ekranie jest Twoja wersja.', 'The rounds of the AI wait. Your version is on the screen.') : `<b>${L('Runda', 'Round')} ${now.iteration}.</b> ${esc(say(now.said))}${Number.isFinite(score) ? ` <span class="quiet">${L('Krytyk', 'The critic')}: ${num(score, 1)}/10</span>` : ''}`}</p>${j.kept_yours && !lab.round ? '' : corrected(now)}<div class="frames">${rounds.map((h) => cell(`round|${h.iteration}`, h.iteration === lab.round, h.iteration === j.best_iteration, pics[h.iteration] || h.preview_url || '', h.iteration, say(h.said))).join('')}</div></section>`;
  }
  const list = seen.filter((q) => q.thumb);
  return list.length > 1 && !st.busy ? `<section class="film-strip sheet" aria-label="${L('Ostatnie bryły', 'The last bodies')}"><div class="frames">${list.map((q, i) => cell(`seen|${q.n}`, q.url === st.program.stl_url, false, q.thumb, i + 1, q.made || q.name)).join('')}</div></section>` : '';
}

Object.assign(acts, {
  round: async (n) => {
    const lab = openLab(), j = lab.job, k = Number(n);
    if (lab.round !== k && !await showRound(k)) { toast(L('Tej rundy program już nie pamięta.', 'The program does not remember this round any more.')); return; }
    if (j.status === 'running') { toast(L('Tak wyglądała ta runda. Wrócisz do niej, gdy pętla się skończy.', 'This is what the round looked like. You can go back to it when the loop ends.')); return; }
    const r = await work('check', () => post(`/api/atlas/round/${encodeURIComponent(j.job_id)}/${k}/take`), { title: L(`Wracam do rundy ${k}`, `Going back to round ${k}`) }).catch(() => null);
    if (r) { Object.assign(openLab(), { job: j, round: k }); st.madeBy = L(`runda ${k}`, `round ${k}`); st.layer = 'form'; scene.setLayer('form'); set({}); }
  },
  seen: (n) => { const q = seen.find((s) => s.n === Number(n)); if (q && q.url !== st.program.stl_url) { scene.add('body', q.data); scene.show('body', { grow: true, keep: true }); shownRound(); acts['pair-take'](n); } },
});

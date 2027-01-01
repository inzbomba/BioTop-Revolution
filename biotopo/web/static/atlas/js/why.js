/** Why this shape: force -> pattern from nature -> what came of it, always beside the body; then the places, one by one. */
import { L, acts, esc, phone, say, set, st, view } from './core.js';
import { icon } from './icons.js';
import { person } from './people.js';
import { known } from './program.js';

let scene;
export const useWhy = (s) => { scene = s; };
const places = () => st.why?.places || [];

export function whyBlock() {
  const w = st.why;
  if (!w || (!w.force && !w.body && !places().length)) return '';
  const head = `<h2>${icon('why')}${L('Skąd ten kształt?', 'Why this shape?')}</h2>`, n = places().length;
  if (st.place) return `<section class="why list" ${phone() ? '' : 'data-takes="l"'}>${head}<nav>${places().map((p, i) => `<button data-act="place|${p.id}" aria-pressed="${p.id === st.place}"><i>${i + 1}</i>${esc(say(p.name))}</button>`).join('')}</nav><button class="link" data-act="place|">${icon('back')}${L('Cała bryła', 'Whole body')}</button></section>`;
  const line = (kind, text) => (text ? `<li class="${kind}">${esc(say(text))}</li>` : '');
  return `<section class="why" ${phone() ? '' : 'data-takes="l"'}><button data-act="place|${places()[0]?.id || ''}" ${n ? '' : 'disabled'}>${head}<ol>${line('force', w.force)}${line('nature', w.nature)}${line('body', w.body)}</ol>${n ? `<span class="link">${L(`Zobacz ${n} ${n === 1 ? 'miejsce' : n < 5 ? 'miejsca' : 'miejsc'} na bryle`, `See ${n} place${n === 1 ? '' : 's'} on the body`)}${icon('next')}</span>` : ''}</button></section>`;
}

view(() => {
  const l = places(), i = l.findIndex((p) => p.id === st.place);
  if (st.view !== 'body' || i < 0) return '';
  const p = l[i], next = l[(i + 1) % l.length], prev = l[(i + l.length - 1) % l.length], who = person(p.who), row = (kind, name, text) => (text ? `<div class="${kind}"><dt>${name}</dt><dd>${esc(say(text))}</dd></div>` : '');
  return `<div class="pin here" data-pin-place><b>${i + 1}</b></div><section class="card place-card sheet ${phone() ? 'bottom' : 'right'}" data-takes="${phone() ? 'b' : 'r'}" data-scroll="place-${p.id}" aria-live="polite"><header><small>${L('Skąd ten kształt?', 'Why this shape?')} ${i + 1}/${l.length}</small><h2>${esc(say(p.name))}</h2></header><button class="round shut" data-act="place|" aria-label="${L('Wróć do całej bryły', 'Back to the whole body')}">${icon('close')}</button>
    <dl class="road">${row('force', L('Siła', 'Force'), p.force)}${row('nature', L('Natura', 'Nature'), p.nature)}${row('body', L('W tej bryle', 'In this body'), p.body)}</dl>
    <details><summary>${L('Skąd to wiem', 'How I know')}</summary><p class="quiet">${esc(say(p.how))}</p></details>
    ${who ? `<button class="who" data-act="person|${who.id}">${who.image}<span><b>${esc(who.name)}</b><small>${who.years ? `${esc(who.years)}. ` : ''}${esc(who.text)}</small></span></button>` : ''}
    ${i === l.length - 1 && st.why.said ? `<details><summary>${L('Zamysł autora projektu', 'What the author had in mind')}</summary><p class="quiet">${esc(known(st.why.said))}</p></details>` : ''}
    ${l.length > 1 ? `<footer><button class="round" data-act="place|${prev.id}" aria-label="${L('Poprzednie miejsce', 'Previous place')}">${icon('back')}</button><button class="second" data-act="place|${next.id}">${esc(say(next.name))}${icon('next')}</button></footer>` : ''}</section>`;
});

acts.place = (id) => {
  const p = places().find((q) => q.id === id) || null;
  Object.assign(st, { place: p?.id || null, card: null, tray: false, menu: false, effects: {}, layer: 'form' });
  if (scene.layer !== 'form') scene.setLayer('form');
  scene.setEffects(p?.id === 'spot' ? { stress: true } : {});
  scene.focus(p);
  set({});
};

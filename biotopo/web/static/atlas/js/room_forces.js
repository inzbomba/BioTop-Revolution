/** Studio, forces and materials: does it hold, what it stands on, what presses it, which loads together, and how it is calculated. */
import { L, acts, changes, en, esc, num, set, st, toast } from './core.js';
import { post } from './api.js';
import { check, known, rebuild } from './program.js';
import { materialName } from './body.js';
import { placesBlock } from './places.js';
import { FOLLOW, STORES, amount, built, flip, group, asRequest, note, openLab, pick, put, slider, value, waitedNow, waitingCount } from './settings.js';
import { estimate, margins, verdict } from './verdict.js';
import { icon } from './icons.js';
import { factorText, plainCases } from '/static/js/status_texts.js';

const G = 9.81;
FOLLOW.material = (m) => ({ print_material: m });
// ---------------------------------------------------------------- the check and its options (POST /api/final_check)
STORES.check = () => ({ axis: null, buckling: false, cycles: null, h_mm: null });
const c = (k) => value(`check.${k}`);
/** Under the names of the request; only what was chosen. */
export const checkRequest = () => ({ ...(c('axis') ? { orthotropic_print_axis: c('axis') } : {}), ...(c('buckling') ? { buckling_modes: 3, buckling: 'exact' } : {}), ...(c('cycles') ? { fatigue_cycles: c('cycles') } : {}), ...(c('h_mm') ? { h_mm: c('h_mm') } : {}) });

function numbers() {
  const fc = st.program.solver_meta?.final_check;
  if (!fc || fc.error) return '';
  const d = fc.deflection || {}, m = margins(fc), f = (x) => `${factorText(x, en())}×`, rows = [
    [m.layers ? L('Zapas całej bryły, z warstwami druku', 'Margin of the whole body, with the layers of the print') : L('Zapas całej bryły', 'Margin of the whole body'), f(m.whole)], [L('Zapas w najsłabszym miejscu', 'Margin in the weakest place'), f(m.spot)],
    ...(d.max_mm != null ? [[L('Najbardziej się ugnie o', 'It bends most by'), `${num(d.max_mm, d.max_mm < 1 ? 2 : 1)} mm`]] : []),
    ...(fc.fatigue && !fc.fatigue.error ? [[L(`Zapas po ${num(fc.fatigue.n_cycles)} obciążeniach`, `Margin after ${num(fc.fatigue.n_cycles)} loads`), f(fc.fatigue.sf_goodman_p98 ?? fc.fatigue_sf_p98)]] : []),
    ...(fc.buckling?.lambda_crit != null ? [[L('Wygnie się w bok przy obciążeniu', 'It buckles sideways at a load of'), f(fc.buckling.lambda_crit)]] : []),
  ], cases = fc.load_cases || [];
  return `<dl class="numbers small">${rows.map(([t, v]) => `<div><dt>${t}</dt><dd>${v}</dd></div>`).join('')}</dl>${cases.length > 1 ? `<details data-keep="cases"><summary>${L(`Każdy układ osobno (${cases.length})`, `Each set of loads (${cases.length})`)}</summary><dl class="numbers small">${cases.map((q) => `<div><dt>${esc(known(plainCases(q.name, en())))}${q.name === fc.governing_case ? ` <span class="warn">${L('najgorszy', 'the worst')}</span>` : ''}</dt><dd>${f(q.sf_p98)}</dd></div>`).join('')}</dl></details>` : ''}`;
}
/** The verdict itself stands beside the body (studio.js); here are the numbers behind it. */
const answer = () => (waitingCount() || !verdict().known ? '' : group('calculate', L('Wynik w liczbach', 'The result in numbers'), numbers()));

// ---------------------------------------------------------------- which loads act together
const HALVES = ['half_x-', 'half_x+', 'half_y-', 'side_y+'];
const PUSHES = ['push_x+', 'push_x-', 'push_y+', 'push_y-'];
const cases = () => value('loads.load_cases') || [];
const has = (list) => list.every((p) => cases().some((q) => q.pattern === p));
const pushed = () => cases().find((q) => q.pattern?.startsWith('push_'))?.push_n || 0;
/** With a list of sets only what is on it is calculated, so the whole load stays first; alone it means the same as no list. */
function keepWhole(list) { const rest = list.filter((q) => !(q.pattern === 'full' && !q.zones?.length && !q.reverse)); return rest.length ? [list.find((q) => !rest.includes(q)) || { name: 'full', pattern: 'full' }, ...rest] : []; }
const without = (list) => cases().filter((q) => !list.includes(q.pattern));
function together() {
  const usual = [...HALVES, ...PUSHES, 'full'], other = cases().map((q, i) => [q, i]).filter(([q]) => !usual.includes(q.pattern) || q.zones?.length || q.reverse), n = pushed();
  return `${flipAct('cases|halves', L('Także obciążona tylko połowa', 'Also only one half loaded'), L('Ktoś siada na brzegu, książki stoją po jednej stronie, śnieg leży z jednej strony dachu. Bywa gorsze niż całość.', 'Someone sits on the edge, books stand on one side, snow lies on one side of the roof. It can be worse than the whole load.'), has(HALVES))}
    ${flipAct('cases|push', L('Także pchnięcie z boku', 'Also a push from the side'), L('Program pchnie rzecz po kolei z czterech stron i sprawdzi, czy się nie przewróci i nie złamie.', 'The program pushes the thing from four sides in turn and checks that it neither tips over nor breaks.'), has(PUSHES))}
    ${n ? `<label class="line"><span><b>${L('Siła pchnięcia', 'Force of the push')}</b><small>${L(`To tyle, co ${num(n / G, 1)} kg.`, `As much as ${num(n / G, 1)} kg.`)}</small></span><span class="number"><input type="number" inputmode="decimal" min="1" max="100000" step="any" value="${n}" data-in="push-n" data-key="push-n"><i>N</i></span></label>` : ''}
    ${flip('loads.load_combination', L('Każda siła osobno', 'Each force on its own'), L('Gdy siły nigdy nie działają naraz. Wyłączone: wszystkie razem.', 'When the forces never act at once. Off: all of them together.'), value('loads.load_combination') === 'separate')}
    ${other.length ? `<ul class="places">${other.map(([q, i]) => `<li><button data-act="case-drop|${i}" aria-label="${L('Usuń układ', 'Remove the set')}: ${esc(q.name)}"><i>${icon('close')}</i><b>${esc(known(plainCases(q.name || q.pattern, en())))}</b><span>${esc((q.zones || []).map((n) => known(n.replaceAll('_', ' '))).join(', '))}</span></button></li>`).join('')}</ul>${note(L('Te układy ustawiło AI albo program. Dotknij, żeby usunąć.', 'These sets were made by the AI or the program. Touch one to remove it.'))}` : ''}`;
}
const flipAct = (act, name, about, on) => `<button class="flip" role="switch" aria-checked="${on}" data-act="${act}"><i class="switch"></i><span><b>${name}</b><small>${about}</small></span></button>`;

// ---------------------------------------------------------------- materials
const CORE = ['pu_foam_structural', 'pu_foam_cf_reinforced', 'syntactic_foam_epoxy', 'al_foam_closed_cell', 'epoxy_resin', 'cmf_steel_foam', 'cmf_titanium_foam', 'graphene_aerogel_foam', 'niti_shape_memory_foam', 'bulk_metallic_glass', 'cnt_buckypaper_composite', 'self_healing_bionic_ceramic'];

const fromFile = () => Boolean(st.program.spec.external_body);
/** What is needed now and then, under the panel “material and forces”. */
export const forcesMore = () => `${answer()}${placesBlock()}
  ${group('weight', L('Które obciążenia naraz', 'Which loads together'), together())}
    ${group('calculate', L('Jak dokładnie policzyć', 'How closely to calculate'), `${flipAct('lab-auto', L('Licz po każdej budowie', 'Calculate after every build'), L('Wyłączone: wynik dopiero po „Policz”, za to budowa trwa krócej.', 'Off: the result comes only after “Calculate”, but the build is shorter.'), st.program.spec.optimizer.final_check === 'auto')}
      ${pick('check.axis', L('Kierunek warstw druku', 'Direction of the layers'), [[null, 'nie uwzględniaj', 'leave out'], ['z', 'warstwy leżą poziomo', 'the layers lie level'], ['x', 'warstwy w poprzek długości', 'the layers cross the length'], ['y', 'warstwy w poprzek głębokości', 'the layers cross the depth']], L('Wydruk najłatwiej rozrywa się między warstwami.', 'A print tears most easily between its layers.'))}
      ${flip('check.buckling', L('Dokładnie: czy cienkie części się wygną', 'Closely: whether thin parts bow out'), L('Smukła noga może uciec w bok, zanim pęknie. Trwa kilka razy dłużej.', 'A slender leg can bow out before it breaks. It takes several times longer.'))}
      ${pick('check.cycles', L('Ile razy będzie obciążana', 'How many times it is loaded'), [[null, 'raz na jakiś czas', 'now and then'], [10000, '10 tysięcy razy', '10 thousand times'], [100000, '100 tysięcy razy', '100 thousand times'], [1000000, 'milion razy', 'a million times']], L('Materiał męczy się i pęka przy mniejszej sile.', 'A material grows tired and breaks at a smaller force.'))}
      ${amount('check.h_mm', L('Wielkość kostki, z której program składa bryłę', 'Size of the cubes the program builds the body of'), 'mm', [0.05, 2000, 0.1], L('Mniejsza: dokładniej i dłużej.', 'Smaller: closer and longer.'), 'auto')}
      <button class="second" data-act="lab-check">${icon('calculate')}${L('Policz z tymi ustawieniami', 'Calculate with these settings')}</button>`)}
    ${group('earth', L('Gdzie to stoi', 'Where it is'), `${slider('loads.gravity_g', 'weight', L('Inne ciążenie', 'Another gravity'), [0, 5, 0.05], 'g', L('1 g to Ziemia, 0 to nieważkość.', '1 g is the Earth, 0 is weightlessness.'))}
      ${flip('loads.gravity_scales_live_load', L('Ładunek też waży mniej albo więcej', 'The load weighs less or more too'), L('Wyłącz, gdy siła nie bierze się z ciężaru, np. ciągnie ją linka.', 'Turn it off when the force does not come from weight, e.g. a cable pulls.'))}
      ${slider('loads.dynamic_factor', 'push', L('Szarpnięcie', 'Jolt'), [0.5, 10, 0.5], '×', L('Ktoś siada z rozmachem albo rzecz jedzie: 2 oznacza siły dwa razy większe.', 'Someone sits down hard or the thing travels: 2 means forces twice as large.'))}`)}
    ${group('weight', L('Własny ciężar i podłoga', 'Own weight and the floor'), `${flip('loads.include_self_weight', L('Licz też własny ciężar', 'Count its own weight too'), L('Ważne przy betonie i dużych rzeczach.', 'It matters for concrete and large things.'))}${value('loads.include_self_weight') ? slider('loads.self_weight_factor', 'weight', L('Własny ciężar razy', 'Own weight times'), [0, 50, 0.5], '×', L('Więcej niż 1, gdy na rzeczy coś jeszcze zawiśnie, np. tynk.', 'More than 1 when something else hangs on it, e.g. plaster.')) : ''}
      ${slider('loads.floor_friction', 'earth', L('Jak trzyma się podłogi', 'How it grips the floor'), [0.05, 1, 0.05], '', L('0,3 to plastik na gładkiej podłodze, 0,5 gumowe nóżki. Od tego zależy, czy się przesunie.', '0.3 is plastic on a smooth floor, 0.5 rubber feet. It decides whether the thing slides.'))}
      ${slider('loads.wind_dir_deg', 'wind', L('Skąd wieje', 'Where the wind blows from'), [0, 360, 15], '°', L('Liczy się pod tym kątem i w poprzek, w obie strony.', 'Calculated at this angle and across it, both ways.'))}
      ${slider('loads.temperature_uniform_k', 'light', L('O ile stopni się ogrzeje', 'How many degrees it warms up'), [-60, 100, 5], '°C', L('Rozgrzana bryła chce urosnąć i napiera na podpory.', 'A heated body wants to grow and presses on its supports.'))}`)}
    ${fromFile() ? '' : group('material', L('Środek z innego materiału', 'Another material inside'), `${pick('bionic.core_fill_material', L('Inny materiał w środku', 'Another material inside'), [['same', 'ten sam', 'the same'], ...CORE.filter((id) => st.program.materials[id] || st.program.fill_materials?.[id]).map((id) => [id, esc(st.program.materials[id] ? materialName(id) : id)])], L('Mocna skórka, a w niej lekka piana.', 'A strong skin with light foam in it.'))}${slider('bionic.foam_fiber_reinforcement', 'lines', L('Włókna w pianie', 'Fibres in the foam'), [0, 100, 5], '%', L('Usztywniają pianę wzdłuż sił.', 'They stiffen the foam along the forces.'), 100)}`)}
    ${group('all', L('Silnik', 'Engine'), `${pick('engine', L('Szukanie kształtu', 'Search for the shape'), [['classic', 'sprawdzony (Classic)', 'proven (Classic)'], ['v2', 'nowy, próbny (v2)', 'new, on trial (v2)']], L('Nowy bywa szybszy, ale nie umie wszystkich kształtów. Wtedy program sam wraca do sprawdzonego.', 'The new one can be faster but does not know every shape. Then the program goes back to the proven one.'))}
      ${pick('optimizer.final_check_solver', L('Liczenie wytrzymałości', 'Calculating strength'), [['auto', 'program wybierze', 'the program picks'], ['mg', 'dla dużych brył', 'for large bodies'], ['amg', 'dawny sposób', 'the former way'], ['direct', 'wprost, dla małych brył', 'directly, for small bodies']], L('Wynik ten sam, różni się czas i pamięć.', 'The result is the same, the time and memory differ.'))}
      ${fromFile() ? '' : pick('bionic.hardware_profile', L('Ile sił dać temu komputerowi', 'How hard this computer may work'), [['auto', 'program wybierze', 'the program picks'], ['local_fast', 'mało: szybki podgląd', 'little: a quick preview'], ['local_rtx3060', 'średnio', 'medium'], ['high_end_workstation', 'dużo: mocna stacja', 'a lot: a strong workstation']], L('Więcej: gładsza bryła, dłuższe czekanie i więcej pamięci.', 'More: a smoother body, a longer wait and more memory.'))}`)}`;

const putCases = (list) => { put('loads.load_cases', keepWhole(list)); set({}); };
changes['push-n'] = (x) => { const n = Number(String(x).replace(',', '.')); if (n > 0) putCases(cases().map((q) => (q.pattern?.startsWith('push_') ? { ...q, push_n: n } : q))); };
/** 10% of the weight on the thing, the same rule as in the program (load_habits.push_size). */
const usualPush = () => { const down = (value('zones') || []).filter((z) => z.role === 'load').reduce((t, z) => t + Math.max(0, -z.force_vector[2]), 0) + (value('loads.surface_loads') || []).reduce((t, a) => t + (a.total_n || 0), 0); return Math.max(10, Math.round(down * 0.1)); };
const flipBefore = acts['lab-flip'];
Object.assign(acts, {
  'lab-flip': (path) => { if (path === 'loads.load_combination') { put(path, value(path) === 'separate' ? 'simultaneous' : 'separate'); set({}); } else flipBefore(path); },
  cases: (what) => { const list = what === 'halves' ? HALVES : PUSHES; putCases(has(list) ? without(list) : [...without(list), ...list.map((p) => ({ name: p, pattern: p, ...(what === 'push' ? { push_n: usualPush() } : {}) }))]); },
  'case-drop': (i) => putCases(cases().filter((_q, k) => k !== Number(i))),
  'lab-auto': async () => { try { const r = await post('/api/final_check/config', { final_check: st.program.spec.optimizer.final_check === 'auto' ? 'off' : 'auto' }); Object.assign(st.program.spec.optimizer, { final_check: r.final_check, final_check_by_user: true }); st.program.state_version = r.state_version; } catch (e) { toast(e.message, 8000); } set({}); },
  'lab-check': async () => {
    const waited = waitedNow();
    if (waitingCount()) { if (!await rebuild(asRequest(waited.patch), L('Buduję z nowymi ustawieniami', 'Building with the new settings'))) return; built(waited); }
    if (await check(checkRequest())) { st.card = null; openLab().room = 'make'; }
    set({});
  },
});
/** Asked for when the department opens: how long the check would take. */
export const askEstimate = () => { if (!waitingCount()) estimate(() => set({})); };

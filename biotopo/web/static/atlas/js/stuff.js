/** Every material of the program: six at hand, the rest by groups, each with one sentence. Those of tomorrow say that they are an assumption. */
import { L, $, acts, esc, inputs, set, st } from './core.js';
import { openLab, value } from './settings.js';
import { materialName } from './body.js';
import { icon } from './icons.js';

export const AT_HAND = ['pla', 'petg', 'pa_cf', 'gl24h', 'concrete', 'pu_foam_structural'];
const SHORT = { pa_cf: ['PA12-CF', 'PA12-CF'], gl24h: ['Drewno', 'Wood'], concrete: ['Beton', 'Concrete'], pu_foam_structural: ['Piana PU', 'PU foam'] };
/** [name of the group, its materials: id -> sentence PL, EN] */
export const GROUPS = [
  [['Do druku', 'For printing'], {
    pla: ['Sztywny i łatwy w druku. Mięknie koło 55 °C, więc nie do auta ani na słońce.', 'Stiff and easy to print. It softens at about 55 °C, so not for a car or full sun.'],
    petg: ['Znosi uderzenia i wilgoć. Dobry na rzeczy, które mają służyć.', 'It takes knocks and damp. Good for things that have to serve.'],
    asa: ['Na dwór: nie boi się słońca ani deszczu.', 'For outdoors: neither sun nor rain hurts it.'],
    pa_cf: ['Nylon z włóknem węglowym: bardzo sztywny, ale warstwy łatwiej się rozrywają.', 'Nylon with carbon fibre: very stiff, but its layers part more easily.'],
    tpu: ['Guma do druku: gnie się i tłumi.', 'Printable rubber: it bends and dampens.'],
    resin_tough: ['Żywica do drobnych, dokładnych części.', 'Resin for small, precise parts.'],
    pa12_sls: ['Nylon spiekany z proszku: bez podpór, więc zniesie najbardziej zawiłą formę.', 'Nylon sintered from powder: no supports, so the most intricate form will do.'],
    wood_composite: ['Drewno z tworzywem, do dużych wydruków.', 'Wood with plastic, for large prints.'],
  }],
  [['Budowlane', 'For building'], {
    concrete: ['Lubi ściskanie, pęka przy rozciąganiu. Wlewa się go w formę.', 'It likes pressing and cracks when pulled. It is poured into a mould.'],
    reinforced_concrete: ['Beton ze stalą w środku: ściskanie bierze beton, rozciąganie pręty.', 'Concrete with steel inside: concrete takes the pressing, bars the pulling.'],
    concrete_3dp: ['Beton kładziony dyszą, warstwa po warstwie. Ścianki od 4 cm.', 'Concrete laid by a nozzle, layer on layer. Walls from 4 cm.'],
    geopolymer: ['Jak glina i beton razem, z mniejszym śladem węglowym. Słaby w rozciąganiu.', 'Like clay and concrete together, with a smaller carbon footprint. Weak when pulled.'],
    gypsum: ['Do odlewów, makiet i wnętrz. Boi się wody.', 'For castings, models and interiors. Water harms it.'],
    gl24h: ['Drewno klejone: lekkie i sztywne, na meble i konstrukcje.', 'Glued timber: light and stiff, for furniture and structures.'],
  }],
  [['Metale', 'Metals'], {
    alsi10mg: ['Lekkie aluminium drukowane laserem.', 'Light aluminium printed by a laser.'],
    ss316l: ['Stal nierdzewna: mocna i ciężka.', 'Stainless steel: strong and heavy.'],
    ti64: ['Tytan: mocny jak stal, prawie o połowę lżejszy.', 'Titanium: strong as steel, nearly half as heavy.'],
  }],
  [['Piany', 'Foams'], {
    pu_foam_structural: ['Lekka, sztywna piana na środek i duże, spokojne bryły.', 'A light, stiff foam for the inside and for large, calm bodies.'],
    pu_foam_cf_reinforced: ['Ta sama piana z ciętym włóknem: kilka razy sztywniejsza.', 'The same foam with chopped fibre: several times stiffer.'],
    syntactic_foam_epoxy: ['Żywica z pustymi szklanymi kulkami, używana pod wodą i w lotnictwie.', 'Resin with hollow glass beads, used under water and in aircraft.'],
    al_foam_closed_cell: ['Spienione aluminium: nie pali się i pochłania uderzenia.', 'Foamed aluminium: it does not burn and it soaks up blows.'],
  }],
  [['Materiały jutra', 'Materials of tomorrow'], {
    cmf_steel_foam: ['Puste stalowe kulki w metalu: lżejsza od stali, tłumi uderzenia.', 'Hollow steel beads in metal: lighter than steel, it dampens blows.'],
    cmf_titanium_foam: ['To samo z tytanu, na lotnictwo i implanty.', 'The same of titanium, for aircraft and implants.'],
    graphene_aerogel_foam: ['Grafenowa piana, lżejsza niż drewno.', 'A graphene foam, lighter than wood.'],
    niti_shape_memory_foam: ['Zgnieciona wraca do swojego kształtu.', 'Crushed, it comes back to its shape.'],
    bulk_metallic_glass: ['Metal bez kryształów, sprężysty i twardy jak szkło.', 'A metal without crystals, springy and hard as glass.'],
    cnt_buckypaper_composite: ['Włókna z nanorurek: sztywniejsze od stali, dużo lżejsze.', 'Fibres of nanotubes: stiffer than steel, much lighter.'],
    diamond_nanothread_matrix: ['Diamentowe nici w elastycznej osnowie.', 'Diamond threads in a supple matrix.'],
    spider_silk_biocomposite: ['Jedwab pająka z chityną: lekki i bardzo udarny.', 'Spider silk with chitin: light and very tough.'],
    self_healing_bionic_ceramic: ['Ceramika jak masa perłowa, która sama zabliźnia rysy.', 'A ceramic like mother-of-pearl that heals its own cracks.'],
    mycelium_bio_concrete_living: ['Żywy beton z grzybnią, który sam zarasta pęknięcia.', 'Living concrete with mycelium that grows its cracks shut.'],
    auxetic_metamaterial_alloy: ['Uderzony gęstnieje w miejscu uderzenia, zamiast się rozchodzić.', 'Struck, it grows denser where it was hit instead of spreading.'],
  }],
];
const all = () => Object.keys(st.program.materials);
export const sentence = (id) => { const q = GROUPS.map((g) => g[1][id]).find(Boolean); return q ? L(...q) : ''; };
export const future = (id) => Boolean(st.program.materials[id]?.is_future_material);
const cell = (id) => `<i class="lump" style="--c:${esc(st.program.materials[id].color_hex)}"></i>`;
const plain = (t) => t.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/ł/g, 'l');

/** Six at hand; a chosen one that is not among them takes the last place. */
export function atHand() {
  const now = value('material'), list = AT_HAND.filter((id) => st.program.materials[id]), six = now && !list.includes(now) && st.program.materials[now] ? [...list.slice(0, 5), now] : list;
  return `<div class="cells three-in">${six.map((id) => `<button data-act="lab-set|material|${id}" aria-pressed="${now === id}">${cell(id)}<span>${SHORT[id] ? L(...SHORT[id]) : esc(materialName(id))}</span></button>`).join('')}</div>${now && future(now) ? `<p class="tomorrow">${icon('beyond')}${L('Materiał jutra: jego liczby to założenie na przyszłość.', 'A material of tomorrow: its numbers are an assumption about the future.')}</p>` : ''}
    <button class="link more" data-act="stuff|1">${L(`Wszystkie ${all().length}: metale, piany, materiały jutra`, `All ${all().length}: metals, foams, materials of tomorrow`)}</button>`;
}
/** The whole shelf, in place of the panel. */
export function shelf() {
  const now = value('material'), asked = plain(st.stuffAsked || ''), known = new Set(GROUPS.flatMap((g) => Object.keys(g[1]))), rest = all().filter((id) => !known.has(id));
  const fits = (id) => !asked || plain(`${materialName(id)} ${st.program.materials[id].name} ${sentence(id)}`).includes(asked);
  const groups = [...GROUPS.map(([name, list]) => [L(...name), Object.keys(list), name[1] === 'Materials of tomorrow']), ...(rest.length ? [[L('Inne', 'Others'), rest, false]] : [])].map(([name, ids, far]) => [name, ids.filter((id) => st.program.materials[id] && fits(id)), far]).filter((g) => g[1].length);
  return `<header class="over"><button class="round" data-act="stuff|" aria-label="${L('Wróć', 'Back')}">${icon('back')}</button><h2>${L('Materiały', 'Materials')}</h2></header>
    <input type="text" data-in="stuff-asked" data-key="stuff-asked" value="${esc(st.stuffAsked || '')}" placeholder="${L('Szukaj, np. drewno', 'Search, e.g. wood')}" aria-label="${L('Szukaj materiału', 'Search for a material')}">
    ${groups.map(([name, ids, far]) => `<h3>${name}</h3>${far ? `<p class="tomorrow">${icon('beyond')}${L('Założenie na przyszłość: tych materiałów dziś nie kupisz, a ich liczby pochodzą z badań i szacunków.', 'An assumption about the future: you cannot buy these today, and their numbers come from research and estimates.')}</p>` : ''}<ul class="shelf">${ids.map((id) => `<li><button data-act="lab-set|material|${id}" aria-pressed="${now === id}">${cell(id)}<span><b>${esc(materialName(id))}</b><small>${sentence(id)}</small></span></button></li>`).join('')}</ul>`).join('') || `<p class="quiet">${L('Nie ma takiego materiału.', 'There is no such material.')}</p>`}`;
}
acts.stuff = (open) => { openLab().shelf = Boolean(open); st.stuffAsked = ''; set({}); if (open) $('[data-key=stuff-asked]')?.focus({ preventScroll: true }); };
inputs['stuff-asked'] = (v) => { st.stuffAsked = v; set({}); };

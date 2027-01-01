/** Studio, view and picture: ways of looking, the camera, a photo, a film, the cinema, a section, and the data sheet of the thing. */
import { L, acts, esc, set, st, toast, view } from './core.js';
import { post } from './api.js';
import { projectName } from './program.js';
import { details, lookTiles } from './inside.js';
import { openChat } from './chat.js';
import { comparable } from './compare.js';
import { group, note, openLab } from './settings.js';
import { icon } from './icons.js';

let scene;
export const useFilm = (s) => { scene = s; };
const film = () => (openLab().film ||= { what: 'turn', shape: 'wide' });
const WHAT = [['turn', 'spin', 'Obrót', 'A turn', 'Bryła obraca się raz dookoła, 8 sekund.', 'The body turns once round, 8 seconds.'], ['growth', 'growth', 'Wzrost', 'Growth', 'Bryła wyrasta od podpór do ciężaru, potem się obraca. 10 sekund.', 'The body grows from the supports to the load, then turns. 10 seconds.'], ['cut', 'section', 'Przekrój', 'Section', 'Cięcie przechodzi przez bryłę i wraca. 8 sekund.', 'A cut travels through the body and back. 8 seconds.']];
const SHAPES = { wide: ['Poziomy', 'Wide', 1920, 1080], tall: ['Pionowy', 'Upright', 1080, 1920], square: ['Kwadrat', 'Square', 1080, 1080] };
const file = (ending) => `${projectName().replace(/\s+/g, '_') || 'BioTop'}${ending}`;
const save = (href, name) => { const a = document.createElement('a'); a.href = href; a.download = name; a.click(); };

/** A person or a hand beside the body. */
export const figures = () => `<div class="pair">${[['', L('Sama bryła', 'Only the body')], ['person', L('Człowiek', 'A person')], ['hand', L('Dłoń', 'A hand')]].map(([k, t]) => `<button data-act="figure|${k}" aria-pressed="${(st.figure || '') === k}">${t}</button>`).join('')}</div>`;
export const figureTag = () => { const f = scene?.models.body?.figure; return f && st.layer === 'form' && !st.place && !st.busy ? `<div class="figure-tag" data-pin-at="${f.userData.top.join(',')}"><span>${f.userData.kind === 'person' ? '175 cm' : '18 cm'}</span></div>` : ''; };

export const viewRoom = () => {
  const q = film(), what = WHAT.find((w) => w[0] === q.what), sheet = openLab().sheet, can = typeof MediaRecorder !== 'undefined', grows = scene?.models.body?.growing;
  return `${group('xray', L('Jak patrzeć', 'How to look'), `${lookTiles()}<div class="about">${details()}</div>${st.effects.cut ? `<button class="second" data-act="photo">${icon('photo')}${L('Zdjęcie przekroju', 'Picture of the section')}</button>` : ''}`)}
    ${group('view-angle', L('Kamera', 'Camera'), `<div class="icons">${[['angle', L('Ukośnie', 'Angled')], ['top', L('Z góry', 'Top')], ['front', L('Z przodu', 'Front')], ['side', L('Z boku', 'Side')], ['under', L('Od spodu', 'From below')], ['all', L('Cała bryła', 'Whole body')]].map(([k, t]) => `<button data-act="camera|${k}">${icon(`view-${k}`, 'big')}<span>${t}</span></button>`).join('')}</div>`)}
    ${group('size', L('Jak duże to jest', 'How large it is'), `${figures()}${note(L('Człowiek ma 175 cm, dłoń 18 cm. Stoją obok bryły w prawdziwej skali.', 'The person is 175 cm tall, the hand 18 cm. They stand beside the body in true scale.'))}${comparable() ? `<button class="second" data-act="compare">${icon('parts-zip')}${L('Porównaj dwie wersje', 'Compare two versions')}</button>` : note(L('Po pierwszej zmianie porównasz tu dwie wersje obok siebie.', 'After the first change you can compare two versions side by side here.'))}`)}
    ${group('photo', L('Zdjęcie i kino', 'Picture and cinema'), `<div class="row"><button class="second" data-act="photo">${icon('photo')}${L('Zrób zdjęcie', 'Take a picture')}</button><button class="second" data-act="cinema">${icon('play')}${L('Tryb kina', 'Cinema')}</button><button class="second" data-act="lab-picture">${icon('chat')}${L('Realistyczny obraz z czatu', 'A realistic picture from a chat')}</button></div>${note(L('Tryb kina: sama bryła na całym ekranie, powoli się obraca. Zdjęcie jest takie, jak patrzysz.', 'Cinema: only the body on the whole screen, turning slowly. The picture is as you look now.'))}`)}
    ${group('video', L('Film', 'Film'), can ? `<div class="icons">${WHAT.map(([id, pic, pl, e]) => `<button data-act="film-what|${id}" aria-pressed="${id === q.what}" ${id === 'growth' && !grows ? 'disabled' : ''}>${icon(pic, 'big')}<span>${L(pl, e)}</span></button>`).join('')}</div>${note(L(what[4], what[5]))}<div class="pair">${Object.entries(SHAPES).map(([id, [pl, e]]) => `<button data-act="film-shape|${id}" aria-pressed="${id === q.shape}">${L(pl, e)}</button>`).join('')}</div><button class="main" data-act="film">${icon('video')}${L('Nagraj', 'Record')}</button>` : note(L('Ta przeglądarka nie umie nagrywać filmów.', 'This browser cannot record films.')))}
    ${group('card', L('Dokumenty', 'Documents'), `<div class="row"><a class="second" href="/api/specimen_report" target="_blank" rel="noopener">${icon('card')}${L('Karta obiektu', 'Data sheet')}</a><button class="second" data-act="four-views">${icon('projects')}${L('Cztery widoki', 'Four views')}</button></div>${note(L('Karta: wymiary, materiał, siły i wynik na jednej stronie, do wydruku. Cztery widoki: rysunek z wymiarami.', 'The sheet: sizes, material, forces and the result on one page, for printing. Four views: a drawing with sizes.'))}${sheet ? `<figure class="core"><a href="${esc(sheet)}" target="_blank" rel="noopener"><img src="${esc(sheet)}" alt="${L('Cztery widoki bryły', 'Four views of the body')}"></a></figure>` : ''}`)}`;
};

// ---------------------------------------------------------------- the cinema and the film
view(() => (st.cinema ? `<button class="leave" data-act="cinema">${icon('close')}${L('Wyjdź', 'Leave')}</button><p class="title">${esc(projectName())}</p>` : st.filming ? `<p class="filming" aria-live="polite">${L('Nagrywam…', 'Recording…')}</p>` : ''), () => { document.body.classList.toggle('cinema', Boolean(st.cinema)); document.body.classList.toggle('filming', Boolean(st.filming)); });

/** Films the canvas itself and gives {blob, ending}; the program turns it into MP4 when it can. */
async function record(what, [, , width, height]) {
  const kinds = ['video/mp4;codecs=avc1', 'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'], type = kinds.find((k) => MediaRecorder.isTypeSupported(k)) || '', stop = scene.stage(width, height), seconds = what === 'growth' ? 10 : 8;
  try {
    const recorder = new MediaRecorder(scene.renderer.domElement.captureStream(30), { ...(type ? { mimeType: type } : {}), videoBitsPerSecond: 12e6 }), pieces = [];
    recorder.ondataavailable = (e) => { if (e.data.size) pieces.push(e.data); };
    const done = new Promise((r) => { recorder.onstop = r; });
    recorder.start(500);
    await scene.play(what, seconds);
    recorder.stop();
    await done;
    return { blob: new Blob(pieces, { type: recorder.mimeType }), ending: /mp4/.test(recorder.mimeType) ? '.mp4' : '.webm' };
  } finally { stop(); }
}
Object.assign(acts, {
  figure: (k) => { st.figure = k || null; scene.setFigure(st.figure, Math.max(1, Number(st.program.spec.loads?.model_scale) || 1)); set({}); },
  'film-what': (id) => { film().what = id; set({}); },
  'film-shape': (id) => { film().shape = id; set({}); },
  film: async () => {
    const q = film();
    st.effects = {};
    set({ filming: true });
    try {
      let { blob, ending } = await record(q.what, SHAPES[q.shape]);
      if (ending === '.webm' && st.program.tools?.ffmpeg_available) {
        const form = new FormData();
        form.append('file', blob, 'film.webm');
        const r = await fetch('/api/render/convert-mp4', { method: 'POST', body: form }).catch(() => null);
        if (r?.ok) { blob = await r.blob(); ending = '.mp4'; }
      }
      const url = URL.createObjectURL(blob);
      save(url, file(ending));
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      toast(L(`Film jest gotowy: ${file(ending)}`, `The film is ready: ${file(ending)}`));
    } catch (e) { toast(L(`Nie udało się nagrać filmu: ${e.message}`, `The film could not be recorded: ${e.message}`), 9000); }
    set({ filming: false });
  },
  cinema: () => {
    const on = !st.cinema;
    st.effects = on ? { ...st.effects, spin: true } : {};
    scene.setEffects(st.effects);
    set({ cinema: on, menu: false });
    if (on) document.documentElement.requestFullscreen?.().catch(() => {}); else if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {});
    scene.setMargins({ l: 0, r: 0, t: 0, b: on ? Math.round(innerHeight * 0.13) : 0 });
  },
  photo: () => save(scene.portrait(1, 1600, 1200), file('.png')),
  'lab-picture': () => { openLab().room = 'make'; openChat('picture', projectName()); },
  'four-views': async () => { try { const r = await post(`/api/preview_render?annotate_engineering_grid=true&lang=${st.lang}`); openLab().sheet = r.preview_url; } catch (e) { toast(e.message, 8000); } set({}); },
});
document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement && st.cinema) acts.cinema(); });

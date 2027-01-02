/** The program behind the screen: the current project, long work with its steps, and the body for the scene. */
import { L, en, modelScale, quoted, recall, refresh, remember, render, say, set, st, toast } from './core.js';
import { binary, get, post } from './api.js';
import { wishes } from './imagination.js';
import { keepBody } from './compare.js';
import { follow as stageOf, showForces } from './stage.js';
import { toEnglish } from '/static/js/labels.js';

let scene;
export const useScene = (s) => { scene = s; };

// ---------------------------------------------------------------- AI
const AI_NAMES = { claude_cli: 'Claude Code', codex_cli: 'ChatGPT Codex', grok_bridge: 'Grok Bot', ollama_local: 'Ollama', grok_api: 'Grok', gemini_api: 'Gemini', claude_api: 'Claude', openai_api: 'ChatGPT', gemini_cli: 'Gemini CLI' };
const NOT_A_DESIGNER = ['heuristic_bionic', 'antigravity_mcp'];   // a template of the program; an agent that comes by itself
/** An AI whose program is there but not signed in cannot work, so it counts as one that is not there (connect.js asks). */
const signedOut = (id) => st.engines?.subscription_engines?.some((e) => e.id === id && e.signed_in === false);
export const providers = () => (st.program?.ai_status?.providers || []).filter((p) => !NOT_A_DESIGNER.includes(p.id)).map((p) => (p.available && signedOut(p.id) ? { ...p, available: false } : p));
export const aiName = (id) => AI_NAMES[id] || id;
/** The program knows some models twice: by a short name and by a full one (“Claude Opus 5.5 (claude-opus-5-5)”). People see each once. */
export const modelsOf = (p) => { const head = (m) => m.label.split(' (')[0], list = p?.models || []; return list.filter((m, i) => !(m.label.endsWith(`(${m.id})`) && list.some((q, j) => j < i && head(q) === head(m)))); };
/** The entry of that list which stands for a model known under two names. */
export const listed = (p, id) => { const head = (m) => m?.label.split(' (')[0], one = p?.models?.find((m) => m.id === id); return modelsOf(p).find((m) => head(m) === head(one)) || null; };
/** Not a program but a road: the user carries the command and the answer between BioTop and any chat (chat.js). */
export const CHAT = 'chat';
export const chatName = () => L('Zwykły czat', 'An ordinary chat');
/** The connected AI that will do the work; null: an ordinary chat, chosen by the user or because nothing is connected. */
export function ai() {
  if (st.ai === CHAT) return null;
  const ready = providers().filter((p) => p.available), wanted = [st.ai, st.program?.ai_status?.default_provider];
  return wanted.map((id) => ready.find((p) => p.id === id)).find(Boolean) || ready[0] || null;
}
/** The model that will design. Full imagination goes to the strongest one unless the user chose a model: six trials of December 29th, a trunk with five roots 3 of 3 from Opus, four legs 3 of 3 from Sonnet. */
export const modelNow = (p = ai()) => { const has = (id) => (p?.models || []).some((m) => m.id === id); return has(st.model) ? st.model : st.flair >= 0.71 && has('opus') ? 'opus' : p?.default_model; };
/** How long the AI thinks: the choice of the user, else long. */
/** A bold form needs a long thought, a calm one comes out as well from a shorter one (the trial of 30.12); the choice of the user wins. */
export const effortByItself = () => (st.flair >= 0.71 ? 'high' : 'medium');
export const effort = () => st.effort || effortByItself();
/** How long the same AI, thinking for the same time, took lately on this computer: seconds of its last answers, newest first. */
export const aiKey = (kind, how = effort()) => { const d = designer(); return `${kind}|${d.provider}|${d.model_name || ''}|${how}`; };
export function keepAiTime(kind, seconds, key = aiKey(kind)) {
  if (!(seconds >= 1)) return;
  const all = { ...recall('aiTimes') };
  all[key] = [Math.round(seconds), ...(all[key] || [])].slice(0, 5);
  remember({ aiTimes: all });
}
/** The middle one of them, null when there is none: a guess is not shown as a measurement. */
export function aiTime(kind, how = effort()) { const t = [...(recall('aiTimes')?.[aiKey(kind, how)] || [])].sort((a, b) => a - b); return t.length ? t[Math.floor((t.length - 1) / 2)] : null; }
export const designer = () => { const p = ai(); return p ? { provider: p.id, model_name: modelNow(p) } : { provider: 'heuristic_bionic', model_name: null }; };

// ---------------------------------------------------------------- the project
export const hasBody = () => Boolean(st.program?.stl_url);
/** The example that the program builds for itself at the start is not a project of the user. */
export const isOwn = () => hasBody() && st.program.state_version !== st.program.startup_version;
const exampleOf = (p) => (p && !p.active_project_name ? Object.keys(p.presets || {}).find((id) => p.presets[id] === p.spec?.project_name) : undefined);
/** Names of places and sets of loads, and the thought behind an example of the program: their English is in labels.js. The words of the user stay as they are. */
export const known = (text) => (en() && exampleOf(st.program) ? toEnglish(String(text ?? '').replace(/“(\w+_\w+)”/g, (_all, name) => `“${toEnglish(name.replaceAll('_', ' '))}”`)) : String(text ?? ''));
export function projectName(p = st.program) {
  const m = p?.preset_meta?.[exampleOf(p)];
  return m ? L(m.label_pl, m.label_en) : String(p?.active_project_name || p?.spec?.project_name || '').replaceAll('_', ' ');
}
/** A load that only has the name of its zone ("LC1_seat_1300N") is not a word for people. */
export const loadName = (q) => (q.label.pl === q.label.en && /[_\d]/.test(q.label.pl) ? L('Ciężar w projekcie', 'Load in the project') : say(q.label));

let shown = null, loading = null;
/** Another body than the project's stands on the scene (a round of the loop): the next one is loaded again. */
export const shownRound = () => { shown = null; st.guest = true; };
const bodyMark = (p) => `${p?.stl_url || ''}|${p?.stress_ply_url || ''}`;

/** Forces of the project as arrows for the scene. */
function arrows(spec) {
  const out = [], add = (at, way, falls = false) => { const n = Math.hypot(...way); if (n > 0) out.push({ at, way, n, falls }); };
  for (const z of spec.zones || []) if (z.role === 'load') add(z.center, z.force_vector);
  for (const s of spec.strokes || []) {
    if (s.kind !== 'plate' || !(s.surface_pressure_kpa > 0) || s.points.length < 2) continue;
    const spots = s.points.length > 2 ? [0, 0.5, 1].map((u) => s.points[Math.round(u * (s.points.length - 1))]) : s.points;
    for (const p of spots) add(p, [0, 0, -s.surface_pressure_kpa * 100]);
  }
  const [bx, by, bz] = spec.bounding_box_mm;
  if (spec.loads?.snow_kpa > 0 && !out.length) for (const u of [0.15, 0.38, 0.62, 0.85]) add([bx >= by ? bx * (u - 0.5) : 0, bx >= by ? 0 : by * (u - 0.5), bz / 2], [0, 0, -300], true);        // snow lies along the ridge
  for (const s of spec.loads?.surface_loads || []) {
    const [x0, x1] = s.x_mm || [-bx / 2, bx / 2], [y0, y1] = s.y_mm || [-by / 2, by / 2], long = x1 - x0 >= y1 - y0;
    for (const u of [0.2, 0.5, 0.8]) add([long ? x0 + (x1 - x0) * u : (x0 + x1) / 2, long ? (y0 + y1) / 2 : y0 + (y1 - y0) * u, s.z_mm ? Math.max(...s.z_mm) : bz / 2], [0, 0, -300], true);
  }
  const top = Math.max(...out.map((a) => a.n), 1);
  return out.slice(0, 12).map((a) => ({ ...a, k: 0.55 + 0.45 * Math.sqrt(a.n / top) }));
}

/** A thing that hangs on a wall is looked at from the room, not from behind the wall. */
function lookAt(spec) {
  const held = (spec.zones || []).filter((z) => z.role === 'anchor'), [cx, cy] = spec.bounding_box_center_mm || [0, 0], half = Math.max(...spec.bounding_box_mm.slice(0, 2)) / 2;
  if (!held.length) return [0.62, 0.26];
  const [x, y] = [0, 1].map((k) => held.reduce((t, z) => t + z.center[k], 0) / held.length - [cx, cy][k]);
  return Math.hypot(x, y) < 0.2 * half && Math.abs(y) < 0.35 * spec.bounding_box_mm[1] ? [0.62, 0.26] : [Math.atan2(-x, y) + 0.6, 0.26];
}

export const materialColor = (id) => st.program?.materials?.[id]?.color_hex;
let early = null;                                                    // the body that already carries the stresses of its running check
/** Puts the body of the program into the scene; `grow`: a new one, `keep`: the same thing after a change. */
export async function showBody({ grow = false, keep = false } = {}) {
  const mark = bodyMark(st.program);
  if (!hasBody() || (mark === shown && scene.now?.id === 'body')) { scene.endStage?.(); return; }
  if (loading === mark) return;
  loading = mark;
  try {
    const data = await binary('/api/atlas/body');
    data.color = materialColor(st.program.spec.material);
    data.look = scene.models.body && keep ? scene.models.body.look : lookAt(st.program.spec);
    const model = scene.add('body', data, { same: early !== null && early === st.program.stl_url });
    early = null;
    model.setArrows(arrows(st.program.spec));
    model.setSupports?.((st.program.spec.zones || []).filter((z) => ['anchor', 'ground_contact'].includes(z.role)).map((z) => ({ at: z.center, r: z.radius || 0 })));
    model.stressed = data.stress?.source === 'final_check';
    model.setFlexScale?.(modelScale(st.program.spec), Boolean(st.flexPlain));
    if (st.mode === 'flex' && !model.flexing) st.mode = 'alive';
    if (scene.mode) scene.mode = st.mode;
    shown = mark;
    st.guest = false;
    keepBody(mark, data);
    scene.setFigure?.(st.figure, Math.max(1, Number(st.program.spec.loads?.model_scale) || 1));
    st.stress = data.stress;
    st.why = st.lines = null;
    scene.show('body', { grow, keep });
    if (st.layer === 'forces') scene.setLayer('forces');
    if (Object.keys(st.effects).length) scene.setEffects(st.effects);
    learnWhy(mark);
  } finally { loading = null; }
}

async function learnWhy(mark) {
  const [why, lines] = await Promise.all([get('/api/atlas/why').catch(() => null), get('/api/atlas/lines').catch(() => null)]);
  if (shown !== mark) return;
  st.why = why;
  st.lines = lines;
  scene.models.body?.setLines(lines?.lines, lines?.source === 'final_check');
  scene.refresh?.();
  if (!st.busy) render();
}

/** The state of the program, from an answer or asked for. */
export async function take(state, options) {
  st.program = state || await get('/api/state');
  if (['body', 'lab'].includes(st.view) || options) await showBody(options);
}

// ---------------------------------------------------------------- long work
const STEPS = { create: ['ai', 'forces', 'form', 'check'], change: ['ai', 'forces', 'form', 'check'], rebuild: ['forces', 'form', 'check'], check: ['check'], rounds: ['form', 'check'], split: ['split'], load: ['load'], sketch: ['sketch'], watch: ['forces', 'form', 'check'] };
export const stepName = (id, kind) => ({
  ai: st.busy?.anew ? L('AI rysuje formę na szkicu', 'The AI draws a form on the sketch') : kind === 'change' ? L('AI wprowadza zmianę', 'The AI makes the change') : L('AI szuka formy do tych sił', 'The AI looks for a form for these forces'),
  forces: L('Siły znajdują drogę do podpór', 'The forces find their way to the supports'), form: L('Wzdłuż sił narasta bryła', 'The body grows along the forces'),
  sketch: L('Rysuję drogi sił', 'Drawing the ways of the forces'), load: L('Czytam plik i oglądam bryłę', 'Reading the file and looking at the body'), check: L('Sprawdzam, czy to wytrzyma', 'Checking whether it holds'), split: L('Dzielę bryłę i sprawdzam składanie', 'Dividing the body and checking the assembly'),
})[id];
const stepOf = (op) => (!op ? null : op.step || (/^🧪/.test(op.msg) ? 'check' : /^(🖨️|✂️)/.test(op.msg) ? 'split' : null));
const paceKey = (kind, step) => (step === 'ai' ? `ai:${kind}` : step);

/** How long a step took before on this computer, in seconds; null when nobody knows. */
function pace(kind, step) {
  if (step === 'ai') return aiTime(kind);                            // another model or another time of thinking says nothing about this one
  const own = recall('pace')?.[paceKey(kind, step)] ?? st.program?.pace?.[step], t = st.program?.stage_timings || {};
  return own ?? ({ forces: t.fem, form: t.mesh, check: st.program?.solver_meta?.final_check?.time_s }[step] || null);
}

function enter(step) {
  const b = st.busy, now = Date.now();
  if (!b || !step || b.step === step || !b.steps.includes(step)) return;
  if (b.step) b.took[b.step] = (now - b.at) / 1000;
  b.step = step;
  b.at = now;
}

/** {elapsed, left}: seconds of the whole work; `left` is null when some step has never been measured. */
export function clock() {
  const b = st.busy, now = Date.now(), i = Math.max(0, b.steps.indexOf(b.step)), rest = b.steps.slice(i);
  const known = rest.map((s) => pace(b.kind, s));
  if (known.some((k) => k === null)) return { elapsed: (now - b.since) / 1000, left: null };
  const here = b.step ? (now - b.at) / 1000 : 0;
  return { elapsed: (now - b.since) / 1000, left: Math.max(0, known[0] - here) + known.slice(1).reduce((a, c) => a + c, 0), late: here > known[0] * 1.3 };
}

async function look() {
  const a = await get('/api/activity').catch(() => null);
  if (!a || !st.busy) return a;
  const op = a.active_operation, now = st.busy;
  enter(stepOf(op));
  if (st.busy.kind === 'rounds') { const r = await get('/api/rounds/progress').catch(() => null); if (r && st.busy) st.busy.rounds = r; if (!st.busy) return a; }
  if (now.kind !== 'split' && now.kind !== 'check') await stageOf(now, { arrows, body: showNew, quiet: now.auto && !['lab', 'body'].includes(st.view) }).catch((e) => console.info('Atlas:', e.message));
  if (st.busy !== now) return a;
  await firstLook(now);
  if (st.busy !== now) return a;
  st.busy.said = op ? say({ pl: op.msg, en: op.message_en }) : '';
  if (checking() && now.calm) refresh(); else render();
  now.calm = checking();                                             // the first picture of this state is drawn whole
  return a;
}

/** The new body, seen while its check still runs. */
async function showNew() {
  const b = st.busy, s = await get('/api/state').catch(() => null);
  if (!s?.stl_url || st.busy !== b) return;
  st.program = s;
  await showBody({ grow: true, keep: b.over });
}

/** Waits until the work of the program ends. A program that was started anew knows nothing of it: its example is not the answer. */
export async function untilIdle() {
  const mine = st.boot;
  for (;;) {
    await new Promise((r) => setTimeout(r, 1500));
    const now = await get('/api/atlas/rounds/kept').catch(() => null);
    if (!now) continue;
    if (mine && now.boot !== mine) throw new Error(L('Program uruchomił się od nowa, zanim skończył. Powtórz to polecenie.', 'The program started anew before it had finished. Give the command again.'));
    const a = await get('/api/activity').catch(() => null);
    if (a && !a.active_operation) return get('/api/state');
  }
}

/** The body is on the screen and only its check still runs: everything can be looked at and changed, and a change takes the place of the check. */
export const checking = () => Boolean(st.busy?.first && st.busy.step === 'check' && !st.busy.stopping);
const GIVES_WAY = ['create', 'change', 'rebuild', 'load', 'sketch'];
async function giveWay() {
  const b = st.busy;
  stop({ replaced: true });
  for (let i = 0; i < 1800 && st.busy === b; i += 1) await new Promise((r) => setTimeout(r, 100));
  return !st.busy;
}
/** What the check of this very body knows already. Another body, or a check that is over, gives nothing. */
async function firstLook(b) {
  if (b.step !== 'check' || !['create', 'change', 'rebuild', 'check', 'watch'].includes(b.kind)) { b.first = null; return; }
  const c = await get('/api/check/progress').catch(() => null);
  if (st.busy !== b) return;
  if (c?.state !== 'running' || !c.body) { b.first = null; return; }
  if (c.body !== st.program?.stl_url) { b.first = null; const s = await get('/api/state').catch(() => null); if (st.busy !== b || s?.stl_url !== c.body) return; st.program = s; }
  if (b.coloured !== c.id && (scene.now?.id !== 'body' || shown !== bodyMark(st.program))) { scene.endStage?.(); await showBody({ grow: !b.shown, keep: b.over }).catch(() => {}); if (st.busy !== b) return; }
  b.first = { id: c.id, body: c.body, at: Date.now(), partial: c.partial || null, pending: c.pending || [] };
  if (!b.open) openEarly(b);
  if (c.colours && b.coloured !== c.id) {
    b.coloured = c.id;
    const data = await binary(`/api/atlas/body?check=${c.id}`).catch(() => null);
    if (data && st.busy === b && b.first?.body === st.program.stl_url && b.step === 'check') putColours(data);
  }
}
/** A new thing stops being new as soon as its body is there: the panels show its own settings from then on. */
function openEarly(b) {
  b.open = true;
  if (b.kind === 'check') return;
  const studio = st.view === 'lab' || Boolean(st.fresh);
  if (st.fresh) leaveFresh();
  if (st.view !== 'lab') st.view = studio ? 'lab' : 'body';
  st.layer = 'form';
}
/** The same body with the stresses that are known so far; its place and the way it is seen stay. */
function putColours(data) {
  data.color = materialColor(st.program.spec.material);
  data.look = scene.models.body?.look;
  const model = scene.add('body', data, { same: true });
  model.setArrows(arrows(st.program.spec));
  model.setSupports?.((st.program.spec.zones || []).filter((z) => ['anchor', 'ground_contact'].includes(z.role)).map((z) => ({ at: z.center, r: z.radius || 0 })));
  model.stressed = true;
  model.setFlexScale?.(modelScale(st.program.spec), Boolean(st.flexPlain));
  st.stress = data.stress;
  scene.show('body', { grow: false, keep: true });
  early = st.program.stl_url;
  shown = null;                                                      // the finished check brings its own colours, whatever its address
}

const past = [];
export const canUndo = () => past.length > 0;
export const pastCount = () => past.length;

/**
 * One long request with its steps on the screen. `request` gives the new state of the program (or {state}).
 * The view of work covers the start; over a body it is a strip, so that the body stays in sight.
 */
/** `other`: another project comes in, so there is nothing to go back to and nothing of the former one waits. */
export async function work(kind, request, { title = '', undoable = true, other = false, auto = false, made = '', again: once = null } = {}) {
  if (st.busy && !(checking() && GIVES_WAY.includes(kind) && await giveWay())) return null;
  const before = undoable && isOwn() ? { spec: st.program.spec, project: st.program.active_project_id, name: st.program.active_project_name } : null, fresh = kind === 'create' || ['start', 'forces', 'new'].includes(st.view);
  st.failed = null;
  st.busy = { kind, title, steps: STEPS[kind], step: kind === 'create' || kind === 'change' ? 'ai' : STEPS[kind][0], at: Date.now(), since: Date.now(), took: {}, said: '', over: !fresh, auto, anew: Boolean(once), aiKey: aiKey(once ? 'create' : kind) };
  set({ card: null, tray: false, menu: false, drawer: null, place: null, effects: {}, view: fresh ? 'work' : st.view });
  scene.setEffects({});
  scene.focus(null);
  if (fresh) scene.empty();
  if (kind === 'create') showForces(st.forces?.items || []);
  const was = bodyMark(st.program), timer = setInterval(look, 1000);
  try {
    let answer;
    try { answer = await request(); } catch (e) { if (!e.offline) throw e; answer = await untilIdle(); if (kind === 'create' && bodyMark(answer) === was) throw new Error(L('Połączenie się zerwało, a nowej bryły nie ma.', 'The connection broke and there is no new body.')); }       // the phone fell asleep, the program did not
    enter('done');
    const b = st.busy;
    b.took[b.step] = (Date.now() - b.at) / 1000;
    if (b.took.ai) keepAiTime(kind, b.took.ai, b.aiKey);
    remember({ pace: { ...recall('pace'), ...Object.fromEntries(Object.entries(b.took).map(([s, t]) => [paceKey(kind, s), Math.round(t)])) } });
    if (other) past.length = 0;
    if (before && kind !== 'check' && kind !== 'split') { past.push(before); if (past.length > 12) past.shift(); }
    clearInterval(timer);
    st.busy = null;
    if (kind !== 'check' && kind !== 'split') st.madeBy = made || title.replace(/^[„“]|[”]$/g, '');
    if (st.lab && other) st.lab.project = null;                     // also when it has the same name
    if (!b.open || kind === 'check') st.layer = kind === 'check' ? 'forces' : kind === 'split' ? st.layer : 'form';        // whoever looks round already is not moved
    const studio = st.view === 'lab' || Boolean(st.fresh);         // a new thing stays in the Studio where it was made
    if (st.fresh) leaveFresh();
    st.view = studio ? 'lab' : 'body';
    if (kind === 'check' && !studio) st.card = 'verdict';
    await take(answer?.state || answer, { grow: !b.open && (fresh || kind !== 'check'), keep: b.open || !fresh });
    render();
    return answer;
  } catch (e) {
    clearInterval(timer);
    const again = st.busy?.replaced;                                   // a newer change waits already: nothing to say about this one
    const skipped = st.busy?.stopping && st.busy.step === 'check', old = was, open = st.busy?.open;
    st.busy = null;
    st.program = await get('/api/state').catch(() => st.program);
    if (!fresh) { scene.endStage?.(); if (hasBody() && bodyMark(st.program) !== shown) await showBody({ keep: true }).catch(() => {}); }
    if (skipped && hasBody() && (bodyMark(st.program) !== old || kind === 'check')) {                          // only the check was given up: the body is there
      if (before && kind !== 'check') past.push(before);
      st.view = st.view === 'lab' ? 'lab' : 'body';
      await take(st.program, { grow: kind !== 'check' && !open, keep: open || !fresh });
      render();
      return st.program;
    }
    const told = ['create', 'change'].includes(kind) && !open && !again && !stoppedByUser(e);
    if (told) st.failed = { kind, again: once, words: title, forces: st.forces, silent: e.detail?.code === 'ai_silent', cutOff: Boolean(e.detail?.cut_off), said: e.message, why: e.detail?.why || null };       // stays until the user closes it (lost.js)
    if (fresh && !open) { if (st.forces?.ask === false) st.forces = null; st.view = st.forces ? 'forces' : st.fresh ? 'new' : 'start'; if (st.view === 'start') scene.showGallery(st.gallery); }
    render();
    if (again || told) { /* the next build starts by itself, or the message is on the screen already */ } else if (!stoppedByUser(e)) toast(e.message, 9000); else toast(hasBody() ? L('Przerwane. Poprzednia bryła została.', 'Stopped. The former body stays.') : L('Przerwane.', 'Stopped.'));
    return Promise.reject(e);
  }
}
/** The user stopped it: an answer dropped after the AI (409) or a calculation cut short (499). */
const stoppedByUser = (e) => e.detail?.code === 'cancelled' || e.status === 499;
const quietly = (p, refused) => p.catch((e) => { console.info('Atlas:', e.message); refused?.(e); return null; });

export const create = () => (st.forces.chat ? buildFromChat({ what: 'create', spec: st.forces.spec, forces: st.forces.items, prompt: st.prompt }, st.prompt) : quietly(work('create', () => post('/api/ai/auto_generate', {
  prompt: st.prompt, ...designer(), effort: effort(), priorities: st.goals || [], reference_ids: st.refs.map((p) => p.id), ...wishes(), alive: true, real_size: true, lang: st.lang, stop_at_stage: 4, keep_project: true,
  auto_plan: { ...st.forces.plan, forces: { ...st.forces.plan.forces, prompt: st.prompt, items: st.forces.items } },
}), { title: st.prompt })).then((r) => { if (r) { leaveFresh(); st.forces = null; st.refs = []; } return r; }));

/** Builds what came back from an ordinary chat. */
export const buildFromChat = (body, words) => quietly(work('rebuild', () => post('/api/atlas/chat/build', { ...body, ...(body.what === 'create' ? { ...wishes(), alive: true, real_size: true } : {}), ...(st.goals ? { priorities: st.goals } : {}) }), { title: words ? quoted(words) : '', other: body.what === 'create' }).then((r) => { if (r) { leaveFresh(); st.forces = st.chat = null; remember({ chat: null }); } return r; }));

/** The new thing is built: the Studio shows it from now on. */
export function leaveFresh() { if (st.fresh) { st.lab = st.fresh.lab; st.fresh = null; if (st.lab) Object.assign(st.lab, { room: 'make', say: 'words' }); } }

/** Asks the AI which forces the described thing has to stand. */
export const planForces = (prompt) => post('/api/ai/auto_plan', { prompt, ...designer(), ...wishes(), lang: st.lang });

export const change = (words) => quietly(work('change', () => post('/api/ai/refine_model', { refine_prompt: words, ...designer(), effort: effort(), ...(st.goals ? { priorities: st.goals } : {}), lang: st.lang, stop_at_stage: 4, keep_project: true }), { title: words })
  .then((r) => { const said = r?.warning || r?.ai_warning; if (said) toast(said, 9000); return r; }));
export const example = (id, title) => quietly(work('rebuild', () => post(`/api/preset/${encodeURIComponent(id)}`), { title, undoable: false, other: true }));
export const openProject = (id, title) => quietly(work('rebuild', () => post(`/api/projects/${encodeURIComponent(id)}/open`), { title, undoable: false, other: true }));
/** How long this very body took to build and to check, in seconds; null: not known. The pace of other bodies says nothing about it. */
export function buildTime() { const t = st.program?.stage_timings || {}; return t.fem > 0 && t.mesh > 0 ? t.fem + t.mesh + (st.program.solver_meta?.final_check?.time_s || 0) : null; }
export const rebuild = (what, title, more = {}) => quietly(work('rebuild', () => post('/api/atlas/rebuild', { ...what, ...(what.forces ? designer() : {}) }), { title, ...more }));
export const fixNote = (body, title) => quietly(work('rebuild', () => post('/api/notices/fix', { ...body, state_version: st.program.state_version }), { title }));
export const check = (more = {}) => quietly(work('check', () => post('/api/final_check', more), { undoable: false }));
/** The program corrects the weakest places itself, round after round; one step back brings the body from before. */
export const strengthen = () => quietly(work('rounds', () => post('/api/rounds', {}), { title: L('Program wzmacnia najsłabsze miejsca', 'The program strengthens the weakest places') }).then((r) => { if (r) set({ card: 'verdict' }); return r; }));
/** `refused`: gets the error, when the program says why it cannot divide this way. */
export const split = (more = {}, refused = null) => quietly(work('split', () => post('/api/stage/print_prep', 'split_style' in more ? more : { split_for_bed: true, split_mode: 'auto', ...more }), { undoable: false }), refused);

export async function undo() {
  const was = past.pop();
  if (!was) return;
  const r = await quietly(work('rebuild', () => post('/api/pipeline/run', { spec: was.spec, stop_at_stage: 4, strict: false, include_full_state: true, provider_label: 'Atlas' }), { title: L('Wracam do poprzedniej bryły', 'Going back to the previous body'), undoable: false }));
  if (!r) past.push(was);
}

/** Stops the work at any step: before the body is ready the former one stays, in the check the new one stays without it. */
export async function stop({ replaced = false } = {}) {
  if (!st.busy || st.busy.stopping) return;
  st.busy.replaced = replaced;
  const { step, kind } = st.busy;
  st.busy.stopping = true;
  render();
  await post(kind === 'rounds' ? '/api/rounds/cancel' : step === 'check' ? `/api/check/cancel${replaced ? '?abandon=true' : ''}` : '/api/pipeline/cancel').catch((e) => toast(e.message));
}

/** "AI in the program" or "my chat": who draws the next form. */
export function choose(chat) { st.ai = chat ? CHAT : recall('engine') || providers().find((p) => p.available)?.id || null; remember(); }

/** The question about the forces is dropped too: its answer has nobody to go to. */
export const stopPlanning = () => post('/api/pipeline/cancel').catch(() => {});

/** Another screen or an agent works in the program: this one follows. */
let events, whenFresh = () => {};
/** `fn` runs whenever another window or an agent changed something. */
export const onFresh = (fn) => { whenFresh = fn; };
export const stopFollowing = () => events?.close();
/** What came while the window watched the work of an agent (a view it asked for right after) was passed over: look once more when the work is over. */
async function caughtUp() {
  const s = await get('/api/state').catch(() => null);
  if (!s || st.busy || s.active_operation) return;
  if (s.state_version > st.program.state_version) { await take(s, ['body', 'lab'].includes(st.view) ? { keep: true } : undefined).catch(() => {}); render(); }
  whenFresh();
}

export function followOthers() {
  if (typeof EventSource === 'undefined') return;
  events = new EventSource('/api/events');
  events.addEventListener('version', async (e) => {
    const said = JSON.parse(e.data);
    if (st.busy || !st.program) return;
    if (said.active_operation && stepOf(said.active_operation) && ['body', 'lab'].includes(st.view)) { quietly(work('watch', untilIdle, { undoable: false }).then(caughtUp)); return; }
    if (said.state_version > st.program.state_version && !said.active_operation) { await take(null, ['body', 'lab'].includes(st.view) ? { keep: true } : undefined).catch(() => {}); if (!st.busy) render(); whenFresh(); }
  });
}

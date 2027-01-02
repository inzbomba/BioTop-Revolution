/**
 * A divided model on the screen: plates, steps of assembly, one part. Logic only: numbers and words in, numbers and words
 * out, no page elements and no 3D library, so that another layout of the screen can use it as it is.
 *
 * `report` is `split_report` of the program: `bed_layout` (plates), `assembly_view` (checked steps), `seams`, `parts`.
 * Poses are 4 × 4 matrices written by columns, the way WebGL and three.js take them.
 */

const two = (isEn, pl, en) => (isEn ? en : pl);
const say = (o, isEn) => String((isEn ? o?.en : o?.pl) ?? '');
const mm = (v, isEn) => (Number.isInteger(v) ? String(v) : isEn ? v.toFixed(1) : v.toFixed(1).replace('.', ','));

export const IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];

export function partName(report, id, isEn) {
  const part = (report?.parts || []).find(p => p.index === id), raw = part?.own_name ? String(part.name || '').trim() : '';
  return !raw ? two(isEn, `Część ${id}`, `Part ${id}`) : raw;
}

/** One line about the middle of a part, '' when nobody asked for one: {mass with and without, or why it stayed full}. */
export function coreOfPart(part, isEn) {
  const b = part?.bone_core, g = v => mm(v >= 10 ? Math.round(v) : v, isEn);
  if (!b) return '';
  return b.hollow ? two(isEn, `środek jak w kości, ${g(b.mass_g)} g zamiast ${g(b.mass_full_g)} g`, `a middle like in a bone, ${g(b.mass_g)} g instead of ${g(b.mass_full_g)} g`)
    : two(isEn, `pełna, ${g(b.mass_full_g)} g: ${say(b.why, false)}`, `full, ${g(b.mass_full_g)} g: ${say(b.why, true)}`);
}

/** What can be shown for this split: {parts, plates, steps, whyNoSteps}. Separate elements of an imported body are not a split. */
export function views(report, isEn) {
  const parts = (report?.parts || []).length, ok = parts > 1 && !report.from_external_body, view = ok ? report.assembly_view : null;
  const steps = view?.ready && Array.isArray(view.steps) ? view.steps.length : 0;
  const why = !ok || steps ? '' : say(view?.why, isEn) || two(isEn, 'Nie ma sprawdzonej kolejności składania tych części.', 'There is no checked order of assembly for these parts.');
  return { parts: ok ? parts : 0, plates: ok ? report.bed_layout?.plates?.length || 0 : 0, steps, whyNoSteps: why };
}

// ---------------------------------------------------------------- plates
/** Pose of every part on plate `number`: Map(id → matrix); the middle of the bed is at 0, 0 and its surface at z = 0. */
export function platePoses(report, number) {
  const layout = report.bed_layout, plate = layout.plates[number - 1], [w, d] = layout.bed_mm, out = new Map();
  for (const p of plate.parts) {
    const m = p.matrix;
    out.set(p.part_id, [m[0][0], m[1][0], m[2][0], 0, m[0][1], m[1][1], m[2][1], 0, m[0][2], m[1][2], m[2][2], 0, m[0][3] - w / 2, m[1][3] - d / 2, m[2][3], 1]);
  }
  return out;
}

export function plateText(report, number, isEn) {
  const layout = report.bed_layout, plate = layout.plates[number - 1], ids = plate.parts.map(p => p.part_id), held = plate.parts.filter(p => p.supports).map(p => p.part_id);
  const own = id => { const n = partName(report, id, isEn); return n === two(isEn, `Część ${id}`, `Part ${id}`) ? String(id) : n; };
  let text = two(isEn, `Stół ${number} z ${layout.plates.length}. ${ids.length > 1 ? 'Części' : 'Część'} ${ids.map(own).join(', ')}, wysokość ${mm(plate.height_mm, false)} mm.`,
    `Plate ${number} of ${layout.plates.length}. ${ids.length > 1 ? 'Parts' : 'Part'} ${ids.map(own).join(', ')}, height ${mm(plate.height_mm, true)} mm.`);
  if (held.length && held.length === ids.length) text += two(isEn, ' Podpory się przydadzą.', ' Supports will help.');
  else if (held.length) text += two(isEn, ` Podpory przydadzą się pod: ${held.map(own).join(', ')}.`, ` Supports will help under: ${held.map(own).join(', ')}.`);
  const narrow = plate.parts.filter(p => p.narrow_base).map(p => p.part_id);
  if (narrow.length) text += two(isEn, ` Mały styk ze stołem: ${narrow.map(own).join(', ')}, dodaj w slicerze brim.`, ` Little contact with the bed: ${narrow.map(own).join(', ')}, add a brim in the slicer.`);
  if (layout.not_placed?.length) text += two(isEn, ` Na stole nie mieszczą się: ${layout.not_placed.map(own).join(', ')}.`, ` These do not fit the bed: ${layout.not_placed.map(own).join(', ')}.`);
  return text;
}

// ---------------------------------------------------------------- assembly
/** Matrix of a turn by `deg` round a line (the way the parts are turned in the check). */
export function turnMatrix(point, axis, deg) {
  const len = Math.hypot(...axis), [x, y, z] = axis.map(v => v / len), a = (deg * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a), t = 1 - c;
  const r = [[t * x * x + c, t * x * y - s * z, t * x * z + s * y], [t * x * y + s * z, t * y * y + c, t * y * z - s * x], [t * x * z - s * y, t * y * z + s * x, t * z * z + c]];
  const move = [0, 1, 2].map(i => point[i] - (r[i][0] * point[0] + r[i][1] * point[1] + r[i][2] * point[2]));
  return [r[0][0], r[1][0], r[2][0], 0, r[0][1], r[1][1], r[2][1], 0, r[0][2], r[1][2], r[2][2], 0, move[0], move[1], move[2], 1];
}

const unit = v => { const len = Math.hypot(...v) || 1; return v.map(c => c / len); };

/** Matrix (by columns) of a part backed off by `s` mm along its way in, the same as `pose` in split_check.py: first the screw or the arc, then straight. */
export function motionPose(motion, s) {
  const d = unit(motion.direction);
  if (motion.kind === 'straight') return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -s * d[0], -s * d[1], -s * d[2], 1];
  const on = Math.min(s, motion.travel_mm), k = unit(motion.axis);
  const angle = motion.kind === 'arc' ? on / motion.radius_mm : (2 * Math.PI * on) / motion.lead_mm;
  const m = turnMatrix(motion.axis_point_mm, k, (angle * 180) / Math.PI);
  if (motion.kind === 'screw') for (let i = 0; i < 3; i += 1) m[12 + i] += s * k[i];
  else if (s > on) for (let i = 0; i < 3; i += 1) m[12 + i] -= (s - on) * (m[i] * d[0] + m[4 + i] * d[1] + m[8 + i] * d[2]);
  return m;
}

const ease = f => (f < 0.5 ? 2 * f * f : 1 - 2 * (1 - f) * (1 - f));
const TURN_SHARE = 0.3;      // the last part of a step with a turn
const SEAM_SHARE = 0.55;     // a screw or an arc is short, but it is the part worth seeing: it gets more than half of the step

/**
 * Moment `at` of the assembly, 0 … number of steps. In step k the slider goes from k − 1 (the group stands apart) to k (it is home).
 * {step, done, poses: Map(id → matrix) of the parts that take part, moving: [ids], left_mm: way still to go, text}; parts missing from `poses` are not joined yet.
 */
export function assemblyMoment(report, at, isEn) {
  const steps = report.assembly_view.steps, t = Math.min(steps.length, Math.max(0, Number(at) || 0));
  const k = Math.min(steps.length, Math.max(1, Math.ceil(t))), s = steps[k - 1], f = t - (k - 1), poses = new Map();
  for (const id of s.fixed) poses.set(id, IDENTITY);
  const len = Math.hypot(...s.direction), d = s.direction.map(v => v / len);
  const own = s.motion && s.motion.kind !== 'straight' ? s.motion : null;
  if (own) {
    const near = Math.min(own.travel_mm, s.apart_mm), far = s.apart_mm - near, g = 1 - f;
    const left = g > SEAM_SHARE ? near + far * ease((g - SEAM_SHARE) / (1 - SEAM_SHARE)) : near * (g / SEAM_SHARE);
    const m = motionPose(own, left);
    for (const id of s.moving) poses.set(id, m);
    const at = own.seat_mm || own.axis_point_mm, where = q => { const w = motionPose(own, q); return [0, 1, 2].map(i => w[i] * at[0] + w[4 + i] * at[1] + w[8 + i] * at[2] + w[12 + i]); };
    const a = where(left + 0.5), b = where(left), way = a.map((v, i) => b[i] - v);           // where it is going right now, not only at the seat
    return { step: k, of: steps.length, done: f >= 1, poses, moving: [...s.moving], direction: unit(way), motion: own, left_mm: left, text: say(s.text, isEn) };
  }
  const slide = s.twist ? Math.min(1, f / (1 - TURN_SHARE)) : f, turned = s.twist ? Math.max(0, (f - (1 - TURN_SHARE)) / TURN_SHARE) : 1;
  const m = s.twist && turned < 1 ? turnMatrix(s.twist.axis_point_mm, s.twist.axis, -s.twist.angle_deg * (1 - ease(turned))) : [...IDENTITY];
  const back = s.apart_mm * (1 - ease(slide));
  for (let i = 0; i < 3; i += 1) m[12 + i] -= d[i] * back;
  for (const id of s.moving) poses.set(id, m);
  return { step: k, of: steps.length, done: f >= 1, poses, moving: [...s.moving], direction: d, left_mm: back, text: say(s.text, isEn) };
}

/** The slider after „next” (+1) and „back” (−1): always a finished step, or the start of the first one. */
export const stepAfter = (at, by, count) => Math.min(count, Math.max(0, by > 0 ? Math.floor(at + 1e-6) + 1 : Math.ceil(at - 1e-6) - 1));

// ---------------------------------------------------------------- one part
/** Everything the program knows about a part: {title, facts: [text], seams: [{with: [ids], title, why}]}. */
export function partFacts(report, id, isEn) {
  const p = (report.parts || []).find(q => q.index === id);
  if (!p) return null;
  const size = (p.extents_mm || []).map(v => mm(Number(v), isEn)).join(' × ');
  const facts = [two(isEn, `${size} mm w modelu, ${mm(Number(p.volume_cm3), false)} cm³`, `${size} mm in the model, ${mm(Number(p.volume_cm3), true)} cm³`)];
  const plate = report.bed_layout?.plates?.find(q => q.parts.some(r => r.part_id === id)), laid = plate?.parts.find(r => r.part_id === id);
  if (laid) {
    facts.push(two(isEn, `Stół ${plate.plate}, leży jako ${laid.size_mm.map(v => mm(v, false)).join(' × ')} mm${laid.supports ? ', z podporami' : ''}`,
      `Plate ${plate.plate}, lies as ${laid.size_mm.map(v => mm(v, true)).join(' × ')} mm${laid.supports ? ', with supports' : ''}`));
  } else if (report.bed_layout) facts.push(two(isEn, 'Nie mieści się na stole', 'Does not fit the bed'));
  if (p.bone_core) facts.push(coreOfPart(p, isEn).replace(/^./, c => c.toUpperCase()));
  const step = report.assembly_view?.ready && report.assembly_view.steps.find(s => s.moving.includes(id) || s.fixed.includes(id));
  if (step) facts.push(two(isEn, `Używana od kroku ${step.step}`, `First used in step ${step.step}`));
  if (p.number?.engraved === false) facts.push(two(isEn, 'Bez wygrawerowanego numeru, bo się nie zmieścił', 'No engraved number, there was no room for it'));
  const seams = (report.seams || []).filter(s => (s.pairs || [s.parts]).some(q => q.includes(id))).map(s => {
    const others = [...new Set((s.pairs || [s.parts]).filter(q => q.includes(id)).flat())].filter(q => q !== id).sort((a, b) => a - b);
    const how = !s.glue ? '' : s.glue === 'drop' ? two(isEn, 'klika dwa razy, bez kleju', 'clicks twice, no glue') : s.holds_when_pulled ? two(isEn, 'zaczepia, sklej', 'hooks in, glue it') : two(isEn, 'na klej', 'glued');
    const shows = s.visible_because ? two(isEn, ` Szew zostaje widoczny: ${say(s.visible_because, false)}.`, ` The seam stays visible: ${say(s.visible_because, true)}.`) : '';
    return { seam: s.seam, with: others, title: [say(s.name, isEn), s.look === 'hidden' ? two(isEn, 'schowany szew', 'hidden seam') : '', how].filter(Boolean).join(', '), why: say(s.why, isEn).replace(/^./, c => c.toUpperCase()) + shows };
  });
  return { id, name: partName(report, id, isEn), color: p.color_hex, facts, seams, neighbours: [...new Set(seams.flatMap(s => s.with))].sort((a, b) => a - b) };
}

/** Under the picture when the colours are stresses. */
export const stressNote = isEn => two(isEn, 'Naprężenia z całej, niepodzielonej bryły. Łączeń nie liczono.', 'Stresses of the whole, undivided body. The joints were not calculated.');

/**
 * What the screen says about numbers that may not exist yet: own weight, strength before the exact check, split on the bed.
 *
 * Pure functions (state in, words out), no page elements: every layout of the screen says the same thing.
 */

const num = (v, digits, isEn) => (isEn ? Number(v).toFixed(digits) : Number(v).toFixed(digits).replace('.', ','));

export function forceText(n, isEn) {
  const v = Number(n);
  return Math.abs(v) >= 10000 ? `${num(v / 1000, 1, isEn)} kN` : `${num(v, 1, isEn)} N`;
}

export function massText(kg, isEn) {
  const v = Number(kg);
  if (v >= 1000) return `${num(v / 1000, 1, isEn)} t`;
  return v < 1 ? `${num(v * 1000, 0, isEn)} g` : `${num(v, v < 10 ? 2 : 1, isEn)} kg`;
}

/** Mass of the body in kg and where it comes from, or null when nothing has computed it yet. Never a guess. */
export function ownMass(solverMeta, printReport, fromFile = false) {
  const positive = v => (v !== null && v !== undefined && Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v) : null);
  const measured = positive(solverMeta?.mass_kg);                          // volume of the finished body × density
  if (fromFile) return measured === null ? null : { kg: measured, source: 'body' };
  const loads = positive(solverMeta?.self_weight_mass_kg);
  if (loads !== null) return { kg: loads, source: 'loads' };
  if (measured !== null) return { kg: measured, source: 'body' };
  const grams = positive(printReport?.selected_mass_g);
  return grams === null ? null : { kg: grams / 1000, source: 'print' };
}

/** Lines of the load summary: [{label, value, tone}] and an optional note. Forces in N, masses in kg; `factor` = gravity × dynamics × weight
 *  factor from the sliders; `ownForce`, `totalForce`: the solver's own numbers when they belong to the same sliders. */
export function loadBudget({ mass, fromFile = false, includeOwn = true, factor = 1, liveForce = 0, liveMass = 0, ownForce, totalForce }, isEn) {
  const L = (pl, en) => (isEn ? en : pl);
  const own = !includeOwn ? 0 : mass ? ownForce ?? mass.kg * 9.81 * factor : null;
  const unknown = L('jeszcze nie policzono', 'not computed yet');
  const rows = [{
    label: L('Ciężar własny', 'Own weight'), tone: own === null ? 'muted' : 'text',
    value: !includeOwn ? L('pominięty', 'left out') : own === null ? unknown : `${forceText(own, isEn)} (${massText(mass.kg, isEn)})`,
  }];
  if (fromFile) {
    return { rows, note: L('Podpory i obciążenia tej bryły ustawiasz w karcie „Bryła z pliku”.', 'Supports and loads of this body are set in the “Body from a file” card.') };
  }
  rows.push({ label: L('Użytkowy', 'Live load'), tone: 'warn', value: `${forceText(liveForce, isEn)} (${massText(liveMass, isEn)})` });
  rows.push({
    label: L('Nacisk całkowity na podłoże', 'Total load on the ground'), tone: own === null ? 'muted' : 'cyan',
    value: own === null ? unknown : forceText(totalForce ?? own + liveForce, isEn),
  });
  return { rows, note: '' };
}

/** The finished-body check, when it has a result; an error is not a result. */
export function finalVerdict(solverMeta) {
  const v = solverMeta?.final_check?.verdict;
  const sf = solverMeta?.final_check?.sf_p98;
  return v && v.status && v.status !== 'error' && sf !== null && sf !== undefined && sf !== '' && Number.isFinite(Number(sf)) ? v : null;
}

/** The colour of a verdict. A pass with a condition (the feet have to be fixed) is never plain green. */
export const verdictTone = (v) => (v?.condition ? 'warn' : { pass: 'ok', fail: 'bad' }[v?.status] || 'warn');

/**
 * Does it hold? {badge, tone: ok | bad | warn | muted, advice, estimate}. `advice` says what to do next and stands next to the
 * button of the exact check; `estimate`: the numbers on the screen come from the quick calculation.
 */
export function strengthStatus(solverMeta, { target = 2, hasBody = false } = {}, isEn = false) {
  const L = (pl, en) => (isEn ? en : pl);
  const sm = solverMeta || {}, verdict = finalVerdict(sm), quick = Number(sm.safety_factor), hasQuick = sm.safety_factor !== null && sm.safety_factor !== undefined && Number.isFinite(quick);
  const estimate = sm.max_von_mises_mpa !== undefined || hasQuick;
  if (verdict) {
    return {
      badge: `${verdict.icon} ${isEn ? verdict.label_en : verdict.label_pl} · SF ${factorText(sm.final_check.exact?.sf_p98 ?? sm.final_check.sf_p98, isEn)} / ${num(target, 1, isEn)}×`,
      tone: verdictTone(verdict), advice: '', estimate,
    };
  }
  if (hasBody) {                                    // a finished body: an estimate must not stand here as if it were a result
    return {
      badge: L('Wytrzymałości nie sprawdzono', 'Strength not checked'), tone: 'warn', estimate,
      advice: L('Nie wiadomo, czy ta bryła wytrzyma. Sprawdź ją:', 'It is not known whether this body holds. Check it:'),
    };
  }
  if (sm.coarse_sf_unreliable && sm.sf_source !== 'final_body') {
    return {
      badge: L('Jeszcze nie wiadomo', 'Not known yet'), tone: 'warn', estimate,
      advice: L('Szybkie liczenie ma tu za rzadką siatkę, żeby ocenić, czy to wytrzyma. Zbuduj bryłę (Etap 3) i policz ją dokładnie.', 'The quick calculation has too coarse a mesh here to tell whether this holds. Build the body (Stage 3) and calculate it exactly.'),
    };
  }
  if (hasQuick) {
    return {
      badge: `SF ${quick >= 99 ? '> 99' : `≈ ${quick.toFixed(2)}`} / ${Number(target).toFixed(1)}× · ${L('szacunek', 'estimate')}`, tone: sm.strength_target_met !== false && quick >= target ? 'ok' : 'bad', estimate, advice: '',
    };
  }
  return { badge: L('Jeszcze nie policzono', 'Not calculated yet'), tone: 'muted', estimate, advice: '' };
}

/** After a split the bed is no longer a problem: {parts, misfits: [numbers], known} or null when the model is in one piece. */
export function splitOnBed(splitReport) {
  const parts = splitReport?.parts || [];
  if (parts.length < 2 || splitReport.from_external_body) return null;
  const layout = splitReport.bed_layout, places = splitReport.assembly_manifest?.print_positions || {};
  if (layout) {
    const over = (layout.plates || []).filter(p => p.check?.inside === false).flatMap(p => p.parts.map(q => q.part_id));
    return { parts: parts.length, known: true, misfits: [...(layout.not_placed || []), ...over].sort((a, b) => a - b) };
  }
  const where = p => (p.print_position !== undefined ? p.print_position : places[String(p.index)]);
  const known = parts.every(p => where(p) !== undefined);
  return { parts: parts.length, known, misfits: known ? parts.filter(p => !where(p)).map(p => p.index) : [] };
}

/** The frame above the list of parts: is there still something to do because of the bed? {text, tone} or null when it says nothing. */
export function bedLine(printReport, splitReport, isEn) {
  const L = (pl, en) => (isEn ? en : pl), split = splitOnBed(splitReport);
  if (split?.misfits.length) {
    return { tone: 'warn', text: L(`Podzielone: ${split.parts} części, ale na stole nie mieszczą się: ${split.misfits.join(', ')}.`, `Divided into ${split.parts} parts, but these do not fit the bed: ${split.misfits.join(', ')}.`) };
  }
  if (split) {
    return { tone: 'ok', text: split.known ? L(`Podzielone: ${split.parts} części, każda mieści się na stole.`, `Divided into ${split.parts} parts, each one fits the bed.`) : L(`Podzielone: ${split.parts} części.`, `Divided into ${split.parts} parts.`) };
  }
  if (printReport?.bed_orientation_warning) {
    return { tone: 'warn', text: L('Model jest większy niż stół. Podziel go niżej na części.', 'The model is larger than the bed. Divide it into parts below.') };
  }
  return null;
}

/** What the current stage gave and what to do next. Never says that the body holds or prints: that is said by the checks. */
export function stageText(stage, forPrint, isEn) {
  return {
    1: ['Etap 1, szkic: sprawdź wymiary i strefy, potem uruchom Etap 2.', 'Stage 1, sketch: check the sizes and zones, then run Stage 2.'],
    2: ['Etap 2, rozkład naprężeń: uruchom Etap 3, żeby dostać gładką bryłę.', 'Stage 2, stress field: run Stage 3 to get a smooth body.'],
    3: ['Etap 3: bryła jest gotowa.', 'Stage 3: the body is ready.'],
    4: forPrint ? ['Etap 4: bryła jest gotowa, uwagi do druku są po prawej.', 'Stage 4: the body is ready, the notes on printing are on the right.'] : ['Etap 4: bryła jest gotowa.', 'Stage 4: the body is ready.'],
  }[stage]?.[isEn ? 1 : 0] || '';
}

/** Safety factor as the verdict writes it: cut to two digits, never rounded up. */
export function factorText(value, isEn = false) {
  const v = Number(value);
  if (value === null || value === undefined || !Number.isFinite(v)) return '-';
  const cut = (Math.floor(v * 100 + 1e-9) / 100).toFixed(2);
  return isEn ? cut : cut.replace('.', ',');
}

/** Load cases that the program itself names (full, half_x+, side_y-) in plain words; names given by a person stay. What is said to agents in brackets, "(in the API: ...)", is left out. */
export function plainCases(text, isEn = false) {
  return String(text ?? '')
    .replace(/\s*\((?:w API|in the API): [^)]*\)/g, '')
    .replace(/\b(half|side|push)_([xyz])([+-])/g, (_all, kind, axis, sign) => `${{ half: isEn ? 'one half' : 'połowa', side: isEn ? 'sideways' : 'bok', push: isEn ? 'push towards' : 'pchnięcie w stronę' }[kind]} ${axis}${sign}`)
    .replace(/(^|[„“])full(?=$|[”“])/g, (_all, before) => before + (isEn ? 'whole load' : 'całe obciążenie'));
}

/** Texts about a design for the screen. The description carries the sizes the AI assumed (e.g. "bottles up to 87 mm"),
 *  so it is never hidden behind the reasoning. */
export function aboutDesign(spec) {
  return [...new Set([spec?.description, spec?.ai_reasoning].map((text) => String(text || '').trim()))].filter(Boolean);
}

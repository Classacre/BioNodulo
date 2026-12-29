// What a text typed into a parameter field means: a number, or several values.
// A field keeps the text the user typed; only text that is a number within the
// parameter's bounds is committed, and anything else gets a reason instead of
// turning into 0.
import type { InputSpec } from '../types';

export type NumberError = 'not-a-number' | 'below-min' | 'above-max' | 'not-integer' | 'too-large';

export type NumberCheck = { value: number | undefined } | { error: NumberError };

// Plain decimal notation with an optional exponent: "12", "-0.5", ".5", "1e3".
const NUMBER_TEXT = /^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i;
// Digits grouped in thousands by commas ("1,000", "12,500,000"): read as a
// decimal comma it would be a thousand times smaller than meant, so it is refused.
const THOUSANDS_TEXT = /^[+-]?[1-9]\d{0,2}(,\d{3})+$/;

/**
 * The text as plain decimal notation: a comma is a decimal point when it is
 * the only one ("0,5", as typed with a comma keyboard or keypad), unless the
 * text reads as thousands.
 */
function decimalText(text: string): string {
  if (text.includes('.') || text.indexOf(',') !== text.lastIndexOf(',') || THOUSANDS_TEXT.test(text)) return text;
  return text.replace(',', '.');
}

/** Empty text means "use the tool's default" and checks as no value. */
export function validateNumber(text: string, spec: Pick<InputSpec, 'type' | 'min' | 'max'>): NumberCheck {
  const trimmed = decimalText(text.trim());
  if (!trimmed) return { value: undefined };
  if (!NUMBER_TEXT.test(trimmed)) return { error: 'not-a-number' };
  const value = Number(trimmed);
  if (!Number.isFinite(value)) return { error: 'too-large' };
  if (spec.type === 'INT') {
    if (!Number.isInteger(value)) return { error: 'not-integer' };
    if (!Number.isSafeInteger(value)) return { error: 'too-large' };
  }
  if (typeof spec.min === 'number' && value < spec.min) return { error: 'below-min' };
  if (typeof spec.max === 'number' && value > spec.max) return { error: 'above-max' };
  return { value };
}

// A list of texts that somebody began to write as JSON. A pattern can start
// with a bracket and a quote too (["']), but not with a whole text in quotes.
const BEGUN_LIST = /^\s*\[\s*"[^"]*"\s*(,\s*"|$)/;

/** The JSON list a text is, or null; 'broken' for a list of texts that is not complete. */
export function listIn(text: string): unknown[] | 'broken' | null {
  if (!/^\s*\[/.test(text)) return null;
  try {
    return JSON.parse(text) as unknown[];
  } catch {
    return BEGUN_LIST.test(text) ? 'broken' : null;
  }
}

/**
 * What a text means for an input that takes several values: one value on each
 * line, or a JSON list. Anything else is one value and stays one, commas and
 * spaces included: some steps take such a text apart themselves, and for others
 * a comma belongs to the value (the samples of one comparison of MAGeCK).
 */
export function validateSeveral(text: string, spec: Pick<InputSpec, 'type' | 'min' | 'max'>): { value: unknown } | { error: NumberError | 'invalid-json' } {
  const list = listIn(text);
  if (list === 'broken') return { error: 'invalid-json' };
  // Where texts are asked for, "[12]" is a pattern and not a list of one number.
  const isList = list !== null && (spec.type !== 'STRING'
    || (list.every(item => ['string', 'number'].includes(typeof item)) && !(list.length === 1 && typeof list[0] === 'number')));
  const values = isList ? list : text.split('\n').map(line => line.trim()).filter(Boolean);
  const one = !isList && values.length < 2;
  if (spec.type !== 'INT' && spec.type !== 'FLOAT') return { value: !one ? values : text.includes('\n') ? values[0] ?? '' : text };
  if (one) return validateNumber(text, spec);
  const numbers: number[] = [];
  for (const value of values) {
    const check = validateNumber(String(value), spec);
    if ('error' in check) return check;
    if (check.value === undefined) return { error: 'not-a-number' };
    numbers.push(check.value);
  }
  return { value: numbers };
}

/**
 * The text a field for several values shows: a list one value on each line, or
 * as JSON where its lines would be read as something else (a value with a line
 * break, or a single one with a space or a comma, which a step may take apart).
 * Paths always stand on lines: their field reads a line as one path (typedPaths).
 */
export function severalText(value: unknown, asPaths = false): string {
  if (!Array.isArray(value)) return value === undefined || value === null ? '' : String(value);
  const texts = value.map(String);
  const lines = texts.join('\n');
  if (asPaths || texts.length === 0) return lines;
  const read = validateSeveral(lines, { type: 'STRING' });
  const same = 'value' in read && JSON.stringify([read.value].flat()) === JSON.stringify(texts);
  return same && !(texts.length === 1 && /[\s,]/.test(lines)) ? lines : JSON.stringify(value);
}

/** What stands in the place of a password that an export left out (features/workflow/withoutPasswords.ts). */
export const LEFT_OUT = '***';

/** Whether a value leaves a parameter empty: nothing, or text of blanks only. */
export function isBlankValue(value: unknown): boolean {
  return value === undefined || value === null || (typeof value === 'string' && value.trim() === '');
}

/**
 * The one rule for "this required parameter is unset": the tool needs it, no
 * link feeds it, and it has no value of its own or, where it has none, from
 * the catalogue's default (an empty default is none). The node body marks such
 * a field once it has been edited and left empty, as it shows a number's
 * error; the Workflow doctor (missing-<node>-<key>) and the engine's run check
 * (bionodulo/workflow/validation.py) decide the same question each in their
 * own way today.
 */
export function requiredParamUnset({ required, linked, value, spec }: {
  required: boolean;
  linked: boolean;
  /** The stored value, or the text being typed. */
  value: unknown;
  spec: Pick<InputSpec, 'default'>;
}): boolean {
  return required && !linked && isBlankValue(value ?? spec.default);
}

/** The digits after the point of a step (0.05 has 2), so stepping does not drift into 0.30000000000000004. */
function decimals(step: number): number {
  const [mantissa, exponent] = String(step).toLowerCase().split('e');
  const fraction = mantissa.split('.')[1]?.length ?? 0;
  return Math.max(0, fraction - Number(exponent ?? 0));
}

/** One step up or down from `from`, kept within the parameter's bounds. */
export function stepNumber(from: number, direction: 1 | -1, step: number, spec: Pick<InputSpec, 'min' | 'max'>): number {
  let next = Number((from + direction * step).toFixed(decimals(step)));
  if (typeof spec.min === 'number') next = Math.max(spec.min, next);
  if (typeof spec.max === 'number') next = Math.min(spec.max, next);
  return next;
}

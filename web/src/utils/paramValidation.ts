// What a number typed into a parameter field means. A field keeps the text the
// user typed; only text that is a number within the parameter's bounds is
// committed, and anything else gets a reason instead of turning into 0.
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

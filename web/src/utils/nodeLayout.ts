import type { InputSpec, NodeMetadata } from '../types';
import { gathersLinks } from './inputLinks';
import { getVisibleInputSpecs } from './nodeInputVisibility';
import { hexColor } from './typeColors';

// Node geometry shared by the canvas, snippet placement and workflow
// thumbnails (scripts/relayout_templates.py mirrors these values).
export const NODE_WIDTH = 220;
export const NODE_NOTE_WIDTH = 260;
export const NODE_HEADER_H = 32;
export const NODE_PIN_H = 22;
// The node body (.bio-widget in styles/canvas.css, styles/ux/node-body.css), as
// measured at 100 %: a parameter row with its label and a 22 px control, a line
// taller for each further value of a list; a text box under its label, one line tall and a line more for each further
// line of its text, up to eight; a file path with Browse under its label; and
// the padding above and below the fields. A linked parameter is a label and a
// "linked" pill on a shorter row.
export const NODE_FIELD_ROW_H = 24;
export const NODE_LINKED_ROW_H = 18;
export const NODE_TEXT_FIELD_H = 50;
export const NODE_TEXT_LINE_H = 18;
export const NODE_TEXT_MAX_LINES = 8;
export const NODE_FILE_FIELD_H = 46;
export const NODE_FIELDS_PAD = 10;
// Text on a node is 12 px Inter on 18 px lines. A text box wraps its text in
// 182 px (194 px less its padding), a note in 242 px (260 px less border and
// padding); a note's body has 6 px of padding above and below its text.
export const NODE_TEXT_BOX_TEXT_W = 182;
export const NODE_NOTE_TEXT_W = 242;
export const NODE_NOTE_PAD = 12;
// An average character of that font is 6.8 px wide and a space 3.3 px;
// rounded up, so that an estimate errs towards a taller node. A tab stops at
// every eighth space.
const TEXT_CHAR_W = 7;
const TEXT_SPACE_W = 3.5;
const TEXT_TAB_W = 8 * TEXT_SPACE_W;

/**
 * How many lines `text` takes when wrapped in `width` px the way a text box or
 * a note wraps it: at spaces and tabs, a word too long for a line moving to
 * the next one and broken there. An estimate from average character widths.
 */
export function wrappedLineCount(text: string, width: number): number {
  const perLine = Math.max(1, Math.floor(width / TEXT_CHAR_W));
  let lines = 0;
  for (const paragraph of text.split('\n')) {
    lines += 1;
    let used = 0;
    for (const word of paragraph.match(/[^ \t]+|[ \t]/g) ?? []) {
      if (word === '\t') used = (Math.floor(used / TEXT_TAB_W) + 1) * TEXT_TAB_W;
      else if (word === ' ') used += TEXT_SPACE_W;
      else if (used + word.length * TEXT_CHAR_W <= width) used += word.length * TEXT_CHAR_W;
      else {
        // The word starts a new line, and one too long for a line is broken.
        if (used > 0) lines += 1;
        const rest = (word.length - 1) % perLine + 1;
        lines += (word.length - rest) / perLine;
        used = rest * TEXT_CHAR_W;
      }
    }
  }
  return lines;
}

export interface WidgetEntry {
  key: string;
  spec: InputSpec;
}

export function isInteractiveWidgetSpec(spec: unknown): spec is InputSpec {
  const s = spec as InputSpec | null | undefined;
  if (!s) return false;
  // forceInput/link params are always ports, never on-node widgets.
  if (s.forceInput || s.link) return false;
  if (s.type === 'BOOLEAN') return true;
  if (Array.isArray(s.options) && s.options.length > 0) return true;
  if (s.type === 'INT' || s.type === 'FLOAT') return true;
  if (s.type === 'JSON') return true;
  if (s.type === 'STRING') return true;
  return false;
}

export function formatJsonWidgetValue(value: unknown): string {
  if (typeof value === 'string') return value;
  if (value === undefined) return '';
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return '';
  }
}

export function parseJsonWidgetValue(value: string): unknown {
  return JSON.parse(value);
}

export function parseNumericWidgetValue(value: string, type: string): number | undefined {
  if (!value.trim()) return undefined;
  const number = Number(value);
  if (!Number.isFinite(number)) return undefined;
  return type === 'INT' ? Math.round(number) : number;
}

/** A choice as a person reads it: the name the step gives it, with the stored value where that is another text. */
export function choiceText(spec: InputSpec | undefined, value: unknown): string {
  const text = String(value);
  const name = spec?.option_labels?.[text];
  if (!name || name === text) return text;
  return text ? `${name} (${text})` : name;
}

/**
 * The option a choice names, as the catalogue gives it: by its text, which the
 * browser hands over, or by the name the step gives it, in any case. A
 * parameter that is a number gets a number also where the catalogue writes its
 * options as text; the empty choice is no value.
 */
export function chosenValue(spec: InputSpec, text: string): string | number | undefined {
  const name = text.trim().toLowerCase();
  const chosen = spec.options?.find(option => String(option) === text)
    ?? spec.options?.find(option => [spec.option_labels?.[String(option)], spec.option_labels && choiceText(spec, option)]
      .some(given => given?.toLowerCase() === name));
  if (typeof chosen !== 'string' || (spec.type !== 'INT' && spec.type !== 'FLOAT')) return chosen;
  return parseNumericWidgetValue(chosen, spec.type) ?? chosen;
}

/** Whether the field of an input takes several typed values, one on each line (validateSeveral in utils/paramValidation.ts). */
export function takesLines(spec: InputSpec): boolean {
  return gathersLinks(spec) && !spec.options?.length && ['STRING', 'INT', 'FLOAT'].includes(spec.type);
}

/** The names a text gives for an input that takes several: what stands between its commas and lines. */
export function namesIn(text: string): string[] {
  return text.split(/[,\n]/).map(name => name.trim()).filter(Boolean);
}

/**
 * Input File is a source node: users must be able to type/paste its path even
 * though `file` remains a FILE port so workspace drops and graph links work.
 * Keep this exception narrow; ordinary FILE inputs should be supplied by an
 * upstream node rather than a competing stale text parameter.
 */
export function isInlineFileValueSpec(
  meta: NodeMetadata | null | undefined,
  key: string,
  spec: unknown,
): spec is InputSpec {
  const input = spec as InputSpec | null | undefined;
  return meta?.id === 'input_file' && key === 'file' && input?.type === 'FILE';
}

/**
 * A STRING param is treated as a colour when the backend marks it
 * (`display: 'color'`) or its key reads like a colour (e.g. `color`,
 * `up_color`, `border_colour`). Such params get a swatch + native colour
 * picker instead of a plain text box.
 */
export function isColorParam(key: string, spec: unknown): boolean {
  const s = spec as InputSpec | null | undefined;
  if (!s || s.type !== 'STRING' || s.forceInput) return false;
  if (Array.isArray(s.options) && s.options.length > 0) return false;
  if (s.display === 'color') return true;
  return /colou?r$/i.test(key);
}

/** Coerce a stored colour value (any form parseColor reads) into a `#rrggbb` the picker accepts. */
export function toHexColor(value: unknown): string {
  return hexColor(value) ?? '#4682b4'; // steelblue default
}

export function getInteractiveWidgetEntries(
  meta: NodeMetadata | null | undefined,
  params: Record<string, unknown> = {},
): WidgetEntry[] {
  const visibleInputs = getVisibleInputSpecs(meta, params);
  return Object.entries({ ...visibleInputs.required, ...visibleInputs.optional })
    .filter((entry): entry is [string, InputSpec] =>
      isInteractiveWidgetSpec(entry[1]) || isInlineFileValueSpec(meta, entry[0], entry[1]))
    .map(([key, spec]) => ({ key, spec }));
}

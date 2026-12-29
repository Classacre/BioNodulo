// The edits of a text as replacements of one place each, so that whatever was
// not touched stays as the file has it, and each can be taken back.

export interface Splice {
  at: number;
  removed: string;
  inserted: string;
}

interface Step extends Splice {
  /** When it was typed; what is typed without a pause is taken back together. */
  typedAt?: number;
}

export interface Edits {
  text: string;
  past: readonly Step[];
  future: readonly Step[];
}

const PAUSE = 1000;

export const applied = (text: string, { at, removed, inserted }: Splice): string => text.slice(0, at) + inserted + text.slice(at + removed.length);
const back = ({ at, removed, inserted }: Splice): Splice => ({ at, removed: inserted, inserted: removed });

/** A part of a text keeps the whole text in memory. A step holds only its own letters, or a hundred edits of 5 MB held 500. */
const ownLetters = (part: string): string => ` ${part}`.slice(1);

function together(last: Step | undefined, next: Step): Step | null {
  if (last?.typedAt === undefined || next.typedAt === undefined || next.typedAt - last.typedAt > PAUSE) return null;
  if (!last.removed && !next.removed && last.at + last.inserted.length === next.at && !next.inserted.includes('\n')) {
    return { ...next, at: last.at, inserted: last.inserted + next.inserted };
  }
  if (!last.inserted && !next.inserted && next.at + next.removed.length === last.at) return { ...next, removed: next.removed + last.removed };
  return null;
}

export function change({ text, past }: Edits, splice: Splice, typedAt?: number): Edits {
  const step: Step = { at: splice.at, removed: ownLetters(splice.removed), inserted: ownLetters(splice.inserted), typedAt };
  const joined = together(past[past.length - 1], step);
  return { text: applied(text, splice), past: joined ? [...past.slice(0, -1), joined] : [...past, step], future: [] };
}

export function undo({ text, past, future }: Edits): Edits {
  const step = past[past.length - 1];
  return step ? { text: applied(text, back(step)), past: past.slice(0, -1), future: [...future, step] } : { text, past, future };
}

export function redo({ text, past, future }: Edits): Edits {
  const step = future[future.length - 1];
  return step ? { text: applied(text, step), past: [...past, { ...step, typedAt: undefined }], future: future.slice(0, -1) } : { text, past, future };
}

/** The one place where two texts differ, null when they are the same. */
export function difference(before: string, after: string): Splice | null {
  if (before === after) return null;
  const shorter = Math.min(before.length, after.length);
  let at = 0;
  while (at < shorter && before.charCodeAt(at) === after.charCodeAt(at)) at += 1;
  let same = 0;
  while (same < shorter - at && before.charCodeAt(before.length - 1 - same) === after.charCodeAt(after.length - 1 - same)) same += 1;
  return { at, removed: before.slice(at, before.length - same), inserted: after.slice(at, after.length - same) };
}

/** A text field knows only one kind of line end, whatever the file has. */
export const inField = (text: string): string => (text.includes('\r') ? text.replace(/\r\n?/g, '\n') : text);

/** Where a place of the field lies in the text of the file, whose line ends can be two letters. */
export function placeInFile(text: string, place: number): number {
  let at = 0;
  for (let left = place; ;) {
    const pair = text.indexOf('\r\n', at);
    if (pair < 0 || pair - at >= left) return at + left;
    left -= pair - at + 1;
    at = pair + 2;
  }
}

/** The line end the text has nearest before a place, else the first behind it. */
export function lineEndAt(text: string, place: number): string {
  const before = place > 0 ? text.lastIndexOf('\n', place - 1) : -1;
  const at = before < 0 ? text.indexOf('\n') : before;
  if (at < 0) return text.includes('\r') ? '\r' : '\n';
  return text.charCodeAt(at - 1) === 13 ? '\r\n' : '\n';
}

/** What a change in the field is in the file: new lines get the line end their neighbours have. */
export function changeInFile(text: string, field: string, value: string): Splice | null {
  const changed = difference(field, value);
  if (!changed || field === text) return changed;
  const at = placeInFile(text, changed.at);
  return {
    at, removed: text.slice(at, placeInFile(text, changed.at + changed.removed.length)),
    inserted: changed.inserted.replace(/\n/g, lineEndAt(text, at)),
  };
}

export interface Selected { value: string; start: number; end: number }

/** Tab: `unit` at the caret, or before each chosen line; with `out` one unit less before each line. */
export function indented({ value, start, end }: Selected, unit: string, out: boolean): Selected {
  if (!out && !value.slice(start, end).includes('\n')) {
    return { value: value.slice(0, start) + unit + value.slice(end), start: start + unit.length, end: start + unit.length };
  }
  const from = value.lastIndexOf('\n', start - 1) + 1;
  // A selection that ends at the start of a line does not hold that line.
  const to = end > start && value[end - 1] === '\n' ? end - 1 : end;
  let first = 0;
  let all = 0;
  const lines = value.slice(from, to).split('\n').map((line, index) => {
    const blanks = /^(?:\t| {1,4})/.exec(line)?.[0].slice(0, unit === '\t' ? 4 : unit.length) ?? '';
    const next = out ? line.slice(blanks.length) : line && unit + line;
    if (index === 0) first = next.length - line.length;
    all += next.length - line.length;
    return next;
  });
  return { value: value.slice(0, from) + lines.join('\n') + value.slice(to), start: Math.max(from, start + first), end: Math.max(from, end + all) };
}

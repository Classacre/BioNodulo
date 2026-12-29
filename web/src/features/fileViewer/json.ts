// Reads JSON to show it. The result is the list of its formatted lines, each a
// place in the text, and never a value: JSON.parse would write 1.0 as 1 and
// lose the last digits of 12345678901234567890. It also says where and why a
// file is broken.

export type JsonKind = 'object' | 'array' | 'close' | 'string' | 'number' | 'boolean' | 'null';
const KINDS: JsonKind[] = ['object', 'array', 'close', 'string', 'number', 'boolean', 'null'];
const OBJECT = 0;
const ARRAY = 1;
const CLOSE = 2;

export type JsonFaultReason =
  | 'value' | 'name' | 'colon' | 'comma' | 'lastComma' | 'end' | 'text' | 'escape' | 'number' | 'extra';
export interface JsonFault { reason: JsonFaultReason; line: number; column: number }

/** The formatted lines of a file, one entry of each list for each line. */
export interface JsonLines {
  text: string;
  count: number;
  /** Lines at the top: one for a JSON file, one for each entry of a JSON Lines file. */
  roots: number;
  kind: Uint8Array;
  depth: Int32Array;
  /** The name in front of the value, with its quotes; -1 where there is none. */
  nameStart: Int32Array;
  nameEnd: Int32Array;
  /** The value; of an object or a list from its first to its last bracket. */
  start: Int32Array;
  end: Int32Array;
  /** The line that closes an object or a list; the line itself where nothing stands between. */
  close: Int32Array;
  /** Entries of an object or a list. */
  entries: Int32Array;
  /** The line of the object or list around it, -1 at the top. */
  parent: Int32Array;
  /** The place among the entries of `parent`, or among the lines at the top. */
  place: Int32Array;
  comma: Uint8Array;
}

/** Levels that are indented. A file can nest a hundred thousand lists, and no screen is that wide. */
export const MAX_INDENT = 60;

/** More lines than a browser can lay out one below the other. */
export const MAX_JSON_LINES = 900_000;

class Column {
  data = new Int32Array(1024);
  set(index: number, value: number): void {
    if (index >= this.data.length) {
      const larger = new Int32Array(this.data.length * 2);
      larger.set(this.data);
      this.data = larger;
    }
    this.data[index] = value;
  }
}

class Broken extends Error {
  constructor(readonly reason: JsonFaultReason, readonly at: number) { super(reason); }
}

const NUMBER = /-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/y;
// Python writes the last three, which are no JSON, where a value is no number.
const WORD = /true|false|null|NaN|-?Infinity/y;
const AFTER_VALUE = /[\s,\]}]|$/y;

/** Behind the text whose first quote stands at `at`. */
function textEnd(text: string, at: number): number {
  for (let next = at + 1; next < text.length; next += 1) {
    const code = text.charCodeAt(next);
    if (code === 34) return next + 1;
    if (code === 92) {
      next += 1;
      const escaped = text[next] ?? '';
      if (escaped === 'u' ? !/^[\da-f]{4}$/i.test(text.slice(next + 1, next + 5)) : !'"\\/bfnrt'.includes(escaped) || !escaped) {
        throw new Broken(next < text.length ? 'escape' : 'text', next < text.length ? next - 1 : at);
      }
    } else if (code < 32) throw new Broken('text', at);
  }
  throw new Broken('text', at);
}

/**
 * The formatted lines of `text`, what is wrong with it, or null when it has too
 * many. With `many` it holds one entry after the other (JSON Lines).
 */
export function readJson(text: string, many: boolean): JsonLines | { fault: JsonFault } | null {
  const [kind, depth, nameStart, nameEnd, start, end, close, entries, parent, place, comma] = Array.from({ length: 11 }, () => new Column());
  let count = 0;
  let roots = 0;
  let at = text.charCodeAt(0) === 0xfeff ? 1 : 0;
  const open: number[] = [];

  const skip = () => {
    for (let code = text.charCodeAt(at); code === 32 || code === 10 || code === 13 || code === 9; code = text.charCodeAt(at)) at += 1;
  };
  const add = (of: number, from: number, to: number, name: number, afterName: number) => {
    const line = count;
    const around = open.length ? open[open.length - 1] : -1;
    kind.set(line, of);
    depth.set(line, open.length);
    nameStart.set(line, name);
    nameEnd.set(line, afterName);
    start.set(line, from);
    end.set(line, to);
    close.set(line, line);
    entries.set(line, 0);
    parent.set(line, around);
    place.set(line, around < 0 ? roots : entries.data[around]);
    comma.set(line, 0);
    if (around < 0) roots += 1;
    else entries.data[around] += 1;
    count += 1;
    return line;
  };

  try {
    skip();
    if (at >= text.length) throw new Broken('end', at);
    while (at < text.length && count <= MAX_JSON_LINES) {
      // A name, inside an object.
      let name = -1;
      let afterName = -1;
      if (open.length && kind.data[open[open.length - 1]] === OBJECT) {
        if (text[at] !== '"') throw new Broken('name', at);
        name = at;
        at = afterName = textEnd(text, at);
        skip();
        if (text[at] !== ':') throw new Broken(at < text.length ? 'colon' : 'end', at);
        at += 1;
        skip();
      }
      // A value.
      const first = text[at];
      let line = count;
      if (first === '{' || first === '[') {
        line = add(first === '{' ? OBJECT : ARRAY, at, -1, name, afterName);
        at += 1;
        skip();
        if (text[at] !== (first === '{' ? '}' : ']')) {
          if (at >= text.length) throw new Broken('end', at);
          open.push(line);
          continue;
        }
        at += 1;
        end.set(line, at);
      } else if (first === '"') {
        const from = at;
        at = textEnd(text, at);
        add(3, from, at, name, afterName);
      } else {
        const from = at;
        WORD.lastIndex = NUMBER.lastIndex = at;
        const word = WORD.exec(text)?.[0];
        const value = word ?? NUMBER.exec(text)?.[0];
        if (value === undefined) throw new Broken(at < text.length ? (/[-+.\d]/.test(first) ? 'number' : 'value') : 'end', at);
        AFTER_VALUE.lastIndex = at + value.length;
        if (!AFTER_VALUE.test(text)) throw new Broken(word ? 'value' : 'number', at);
        at += value.length;
        add(word === undefined || /[NI]/.test(word) ? 4 : word === 'null' ? 6 : 5, from, at, name, afterName);
      }
      // What follows it: the end of what is around it, any number of times, then a comma.
      for (; ;) {
        const inside = open.length > 0;
        if (!inside && many) {
          const before = at;
          skip();
          if (at < text.length && !/[\r\n]/.test(text.slice(before, at))) throw new Broken('extra', at);
          break;
        }
        skip();
        if (!inside) {
          if (at < text.length) throw new Broken('extra', at);
          break;
        }
        const around = open[open.length - 1];
        const bracket = kind.data[around] === OBJECT ? '}' : ']';
        if (text[at] === ',') {
          comma.data[line] = 1;
          const from = at;
          at += 1;
          skip();
          if (text[at] === bracket) throw new Broken('lastComma', from);
          if (at >= text.length) throw new Broken('end', at);
          break;
        }
        if (text[at] !== bracket) throw new Broken(at < text.length ? 'comma' : 'end', at);
        at += 1;
        open.pop();
        end.data[around] = at;
        // The line of the bracket: beside the entries of what it closes, no entry itself.
        const siblings = open.length ? entries.data[open[open.length - 1]] : roots;
        const closing = add(CLOSE, at - 1, at, -1, -1);
        if (open.length) entries.data[open[open.length - 1]] = siblings;
        else roots = siblings;
        close.data[around] = closing;
        line = closing;
      }
    }
    if (open.length && count <= MAX_JSON_LINES) throw new Broken('end', at);
  } catch (error) {
    if (!(error instanceof Broken)) throw error;
    const before = text.slice(0, error.at).split(/\r\n|\r|\n/);
    return { fault: { reason: error.reason, line: before.length, column: before[before.length - 1].length + 1 } };
  }
  if (count > MAX_JSON_LINES) return null;
  return {
    text, count, roots, kind: Uint8Array.from(kind.data.subarray(0, count)), depth: depth.data, nameStart: nameStart.data, nameEnd: nameEnd.data,
    start: start.data, end: end.data, close: close.data, entries: entries.data, parent: parent.data, place: place.data,
    comma: Uint8Array.from(comma.data.subarray(0, count)),
  };
}

export const kindOf = (lines: JsonLines, line: number): JsonKind => KINDS[lines.kind[line]];
/** Whether the line can be folded: an object or a list that holds something. */
export const isFoldable = (lines: JsonLines, line: number): boolean => lines.close[line] !== line && lines.kind[line] !== CLOSE;

/** The lines that show while the lines in `folded` hide what they hold. */
export function shownLines(lines: JsonLines, folded: ReadonlySet<number>): Int32Array {
  const shown = new Int32Array(lines.count);
  let length = 0;
  for (let line = 0; line < lines.count; line += 1) {
    shown[length] = line;
    length += 1;
    if (folded.has(line)) line = lines.close[line];
  }
  return shown.subarray(0, length);
}

/** Every line that can be folded, from `depth` on. */
export function foldableLines(lines: JsonLines, depth: number): Set<number> {
  const found = new Set<number>();
  for (let line = 0; line < lines.count; line += 1) if (lines.depth[line] >= depth && isFoldable(lines, line)) found.add(line);
  return found;
}

/** The place of an entry as JSONPath writes it: $.samples[2]["read count"]. */
export function pathOf(lines: JsonLines, line: number): string {
  const parts: string[] = [];
  for (let at = line; at >= 0; at = lines.parent[at]) {
    const around = lines.parent[at];
    if (around < 0) parts.push(lines.roots > 1 ? `$[${lines.place[at]}]` : '$');
    else if (lines.kind[around] === ARRAY) parts.push(`[${lines.place[at]}]`);
    else {
      const name = lines.text.slice(lines.nameStart[at], lines.nameEnd[at]);
      parts.push(/^"[A-Za-z_]\w*"$/.test(name) ? `.${name.slice(1, -1)}` : `[${name}]`);
    }
  }
  return parts.reverse().join('');
}

/** The whole file with two spaces for each level, every value as the file writes it. */
export function formattedJson(lines: JsonLines, many: boolean): string {
  // An entry of a JSON Lines file has to stay on its line.
  if (many) return lines.text;
  const out: string[] = [];
  for (let line = 0; line < lines.count; line += 1) {
    const name = lines.nameStart[line] < 0 ? '' : `${lines.text.slice(lines.nameStart[line], lines.nameEnd[line])}: `;
    const kind = kindOf(lines, line);
    const value = isFoldable(lines, line) ? (kind === 'object' ? '{' : '[')
      : kind === 'object' ? '{}' : kind === 'array' ? '[]' : lines.text.slice(lines.start[line], lines.end[line]);
    out.push(`${'  '.repeat(Math.min(MAX_INDENT, lines.depth[line]))}${name}${value}${lines.comma[line] ? ',' : ''}`);
  }
  return `${out.join('\n')}\n`;
}

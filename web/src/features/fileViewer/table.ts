// Reads a table that is written as text: CSV, TSV and the tab-separated formats
// of genomics. A row stays a place in the text and is taken apart when it is
// drawn, sorted or searched, so a table of hundreds of thousands of rows opens
// at once, and what a row looks like in the file is never lost.

export interface Table {
  /** The text the rows are places in. */
  text: string;
  delimiter: string;
  /** Whether a quote at the start of a cell holds it together. */
  quoted: boolean;
  /** The "#" lines above the header, as they stand in the file. */
  comments: string[];
  /** The names of the columns; empty where the file gives none. */
  header: string[];
  /** Cells of the widest row, or of the header. */
  columns: number;
  rows: number;
  /** Where each row starts and ends in `text`, without its line end. */
  starts: Uint32Array;
  ends: Uint32Array;
}

/** Formats whose columns have a fixed meaning. They know no quotes: one in a GTF attribute is a character. */
const TAB_ONLY = new Set(['vcf', 'gff', 'gff3', 'gtf', 'bed']);
const GFF_COLUMNS = ['seqid', 'source', 'type', 'start', 'end', 'score', 'strand', 'phase', 'attributes'];
/** Formats without a line of names. */
const NAMED_COLUMNS: Record<string, string[]> = {
  gff: GFF_COLUMNS, gff3: GFF_COLUMNS, gtf: GFF_COLUMNS,
  bed: ['chrom', 'start', 'end', 'name', 'score', 'strand', 'thickStart', 'thickEnd', 'itemRgb', 'blockCount', 'blockSizes', 'blockStarts'],
};

const DELIMITERS = ['\t', ',', ';', '|'];
/** The part of a file its delimiter is read from. */
const SAMPLE_LENGTH = 128 * 1024;
const SAMPLE_ROWS = 100;

const QUOTE = 34;
const LINE_FEED = 10;
const CARRIAGE_RETURN = 13;

/**
 * Behind the quote that closes the cell starting at `at`, or -1 when it is no
 * quoted cell: a quote that nothing closes, or that closes in the middle of a
 * cell, is a character like any other.
 */
function quotedEnd(text: string, at: number, delimiter: number): number {
  for (let from = at + 1; ;) {
    const quote = text.indexOf('"', from);
    if (quote < 0) return -1;
    const next = text.charCodeAt(quote + 1);
    if (next === QUOTE) { from = quote + 2; continue; }
    return quote + 1 === text.length || next === delimiter || next === LINE_FEED || next === CARRIAGE_RETURN ? quote + 1 : -1;
  }
}

/** Where a cell stands in its row, with the quotes that hold it together if it is `held`. */
export interface CellPlace { from: number; to: number; held: boolean }

function placesIn(row: string, delimiter: string, quoted: boolean): CellPlace[] {
  const places: CellPlace[] = [];
  const code = delimiter.charCodeAt(0);
  for (let at = 0; ;) {
    const close = quoted && row.charCodeAt(at) === QUOTE ? quotedEnd(row, at, code) : -1;
    const next = close >= 0 ? close : row.indexOf(delimiter, at);
    const to = next < 0 ? row.length : next;
    places.push({ from: at, to, held: close >= 0 });
    if (to >= row.length) return places;
    at = to + 1;
  }
}

/** The cells of one row, given without its line end. */
function splitRow(row: string, delimiter: string, quoted: boolean): string[] {
  if (!quoted || !row.includes('"')) return row.split(delimiter);
  return placesIn(row, delimiter, quoted).map(({ from, to, held }) => (held ? row.slice(from + 1, to - 1).replace(/""/g, '"') : row.slice(from, to)));
}

export function rowText(table: Table, row: number): string {
  return table.text.slice(table.starts[row], table.ends[row]);
}

export function cellsOf(table: Table, row: number): string[] {
  return splitRow(rowText(table, row), table.delimiter, table.quoted);
}

/** Where the cells of a row stand in the text of the row. */
export function cellPlaces(table: Table, row: number): CellPlace[] {
  return placesIn(rowText(table, row), table.delimiter, table.quoted);
}

interface Rows { starts: number[]; ends: number[]; widths: number[]; widest: number }

function findRows(text: string, from: number, delimiter: string, quoted: boolean, limit = Infinity): Rows {
  const rows: Rows = { starts: [], ends: [], widths: [], widest: 0 };
  const code = delimiter.charCodeAt(0);
  // Files of old Macs end their lines with a carriage return alone.
  const lineEnd = text.includes('\n') ? LINE_FEED : CARRIAGE_RETURN;
  // Behind the last quote no cell can be a quoted one, so nothing looks for its end up to the end of the file.
  const lastQuote = quoted ? text.lastIndexOf('"') : -1;
  for (let at = from; at < text.length && rows.starts.length < limit; at += 1) {
    const start = at;
    let width = 1;
    for (; ; at += 1) {
      if (at < lastQuote && text.charCodeAt(at) === QUOTE) at = Math.max(at, quotedEnd(text, at, code));
      let character = text.charCodeAt(at);
      while (character !== code && character !== lineEnd && at < text.length) character = text.charCodeAt(at += 1);
      if (character !== code || at >= text.length) break;
      width += 1;
    }
    const end = at > start && text.charCodeAt(at - 1) === CARRIAGE_RETURN ? at - 1 : at;
    rows.starts.push(start);
    rows.ends.push(end);
    rows.widths.push(width);
    if (width > rows.widest) rows.widest = width;
  }
  return rows;
}

/** The delimiter under which the first rows have the same number of cells, whatever the file is called. */
function delimiterOf(text: string, from: number): string {
  let sample = text.slice(from, from + SAMPLE_LENGTH);
  // The part breaks off in the middle of a row.
  if (from + SAMPLE_LENGTH < text.length) sample = sample.slice(0, sample.lastIndexOf('\n') + 1) || sample;
  let best = ',';
  let bestScore = 0;
  for (const delimiter of DELIMITERS) {
    const found = findRows(sample, 0, delimiter, true, SAMPLE_ROWS);
    const [names, ...widths] = found.widths.filter((_, row) => found.ends[row] > found.starts[row]);
    if (!(names > 1)) continue;
    const seen = new Map<number, number>();
    for (const width of widths) seen.set(width, (seen.get(width) ?? 0) + 1);
    const [usual, count] = [...seen].sort((a, b) => b[1] - a[1])[0] ?? [names, 1];
    // A quote left over at the start of a cell says that the cell was taken apart: "a, b";c.
    const torn = found.starts.filter((start, row) => splitRow(sample.slice(start, found.ends[row]), delimiter, true).some(cell => cell.startsWith('"'))).length;
    const score = usual > 1 ? count / Math.max(1, widths.length) - (torn / found.starts.length) * 0.4 : 0;
    if (score > bestScore) { best = delimiter; bestScore = score; }
  }
  return best;
}

const isNumber = (cell: string) => /^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(cell.trim());

/**
 * The names in the last "#" line above the rows (`#CHROM`, `#OTU ID`), or null
 * when it is a remark. A sentence with a comma in it is no row of names.
 */
function namesInComment(line: string | undefined, delimiter: string, quoted: boolean, first: string[] | null): string[] | null {
  if (!line?.startsWith('#') || line.startsWith('##')) return null;
  const names = splitRow(line.replace(/^#\s*/, ''), delimiter, quoted);
  if (names.length < 2 || (first && first.length !== names.length)) return null;
  const isRow = delimiter === '\t' || !/^#\s/.test(line) || (first?.some(isNumber) && !names.some(isNumber));
  return isRow ? names : null;
}

/**
 * `name` decides only how the formats with fixed columns are read. `known`: the
 * delimiter, where a table that is being edited must not change it by an edit.
 */
export function readTable(text: string, name = '', known?: string): Table {
  const format = /\.([^.]+)$/.exec(name)?.[1].toLowerCase() ?? '';
  const tabOnly = TAB_ONLY.has(format);
  const comments: string[] = [];
  let from = text.charCodeAt(0) === 0xfeff ? 1 : 0;
  const preamble = format === 'bed' ? /(?:#|track\b|browser\b)[^\r\n]*(?:\r\n|\r|\n|$)|\r\n|\r|\n/y : /#[^\r\n]*(?:\r\n|\r|\n|$)|\r\n|\r|\n/y;
  for (; ;) {
    preamble.lastIndex = from;
    const line = from < text.length ? preamble.exec(text)?.[0] : undefined;
    if (!line) break;
    if (line.trim()) comments.push(line.replace(/[\r\n]+$/, ''));
    from += line.length;
  }

  const quoted = !tabOnly;
  const delimiter = tabOnly ? '\t' : known ?? (from < text.length ? delimiterOf(text, from) : '\t');
  const found = findRows(text, from, delimiter, quoted);
  // An empty line is no row, except where a row is a single cell and that one can be empty.
  const single = found.widest <= 1;
  let last = found.starts.length;
  while (last > 0 && found.ends[last - 1] === found.starts[last - 1]) last -= 1;
  const starts: number[] = [];
  const ends: number[] = [];
  const widths: number[] = [];
  for (let row = 0; row < last; row += 1) {
    if (!single && found.ends[row] === found.starts[row]) continue;
    starts.push(found.starts[row]);
    ends.push(found.ends[row]);
    widths.push(found.widths[row]);
  }

  const first = starts.length ? splitRow(text.slice(starts[0], ends[0]), delimiter, quoted) : null;
  let header = NAMED_COLUMNS[format]?.slice(0, found.widest) ?? namesInComment(comments[comments.length - 1], delimiter, quoted, first);
  if (header && !NAMED_COLUMNS[format]) comments.pop();
  if (!header) {
    header = first ?? [];
    starts.shift();
    ends.shift();
    widths.shift();
    // R writes the names of the rows as a column that has no name.
    if (widths.length > 0 && header.length > 0 && widths.slice(0, SAMPLE_ROWS).every(width => width === header!.length + 1)) header = ['', ...header];
  }
  return {
    text, delimiter, quoted, comments, header, columns: Math.max(header.length, found.widest), rows: starts.length,
    starts: Uint32Array.from(starts), ends: Uint32Array.from(ends),
  };
}

export interface ColumnLook {
  /** All values that are there are numbers. */
  numeric: boolean;
  /** Letters of the longest value of the rows looked at, and of the name. */
  letters: number;
}

/** What tools write for a value that is not there. */
const NO_VALUE = /^(?:|\.|-|na|n\/a|nan|null|none|inf|-inf)$/i;

/** How the columns look, by rows from the whole length of the table. */
export function lookAtColumns(table: Table): ColumnLook[] {
  const looks = Array.from({ length: table.columns }, (_, column) => ({ numeric: false, letters: table.header[column]?.length ?? 0, text: false }));
  const step = Math.max(1, table.rows / 200);
  for (let at = 0; at < table.rows; at += step) {
    cellsOf(table, Math.floor(at)).forEach((cell, column) => {
      const look = looks[column];
      look.letters = Math.max(look.letters, cell.length);
      if (NO_VALUE.test(cell.trim())) return;
      if (isNumber(cell)) look.numeric = true;
      else look.text = true;
    });
  }
  return looks.map(({ numeric, letters, text }) => ({ numeric: numeric && !text, letters }));
}

export interface Sorting { column: number; descending: boolean }

/** What a click on a header does: up, down, then the order of the file again. */
export function nextSorting(sorting: Sorting | null, column: number): Sorting | null {
  if (sorting?.column !== column) return { column, descending: false };
  return sorting.descending ? null : { column, descending: true };
}

/**
 * The rows in the order of one column: numbers by their value, before texts;
 * texts as a person counts (chr2 before chr10); rows without a value last in
 * both directions. Rows that are equal keep the order of the file.
 */
export function sortRows(table: Table, { column, descending }: Sorting): Uint32Array {
  const numbers = new Float64Array(table.rows);
  const texts = new Map<string, number>();
  const textOf: (string | undefined)[] = new Array(table.rows);
  const valued: number[] = [];
  const empty: number[] = [];
  for (let row = 0; row < table.rows; row += 1) {
    const cell = (cellsOf(table, row)[column] ?? '').trim();
    if (NO_VALUE.test(cell) && !/inf/i.test(cell)) { empty.push(row); continue; }
    valued.push(row);
    if (isNumber(cell)) numbers[row] = Number(cell);
    else if (/^-?inf$/i.test(cell)) numbers[row] = cell.startsWith('-') ? -Infinity : Infinity;
    else { textOf[row] = cell; texts.set(cell, 0); }
  }
  // Each text is compared once, not once for each row that has it, and by a key
  // that sorts as plain letters: a collator takes a second for 200,000 names.
  const keyed = [...texts.keys()].map(text => ({ text, key: text.normalize('NFD').toLowerCase().replace(/\d+/g, digits => digits.padStart(16, '0')) }));
  keyed.sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : a.text < b.text ? -1 : 1));
  keyed.forEach(({ text }, place) => texts.set(text, place));
  const places = new Float64Array(table.rows);
  for (const row of valued) if (textOf[row] !== undefined) places[row] = texts.get(textOf[row]!)! + 1;
  const sign = descending ? -1 : 1;
  valued.sort((a, b) => sign * (places[a] - places[b] || (numbers[a] === numbers[b] ? 0 : numbers[a] - numbers[b])) || a - b);
  return Uint32Array.from([...valued, ...empty]);
}

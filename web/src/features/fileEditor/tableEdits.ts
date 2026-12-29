// The edits of a table, each a change of one place in the text of the file. No
// other row is written again, so quotes, delimiters, line ends and remarks
// stay as they are. What an edit makes of the file is read again at once: one
// after which any other row would read differently is refused.
import { cellPlaces, cellsOf, readTable, type Table } from '../fileViewer/table';
import { applied, lineEndAt, type Splice } from './edits';

export type Refusal =
  /** The format has no way to write this value in a cell. */
  | 'value'
  /** Rows around the edit would be read differently, as with a quote that nothing closes. */
  | 'rows';
export type TableEdit = { splice: Splice; table: Table } | { refused: Refusal };

/** `held`: the cell stood in quotes before and keeps them. */
function written(table: Table, value: string, column: number, held: boolean): string | null {
  if (!table.quoted) return value.includes(table.delimiter) || /[\r\n]/.test(value) ? null : value;
  // A "#" at the start of a line would make a remark of the row, and an empty line is no row.
  const quotes = held || value.includes(table.delimiter) || /["\r\n]/.test(value)
    || (column === 0 && value.startsWith('#')) || (value === '' && table.columns === 1);
  return quotes ? `"${value.replace(/"/g, '""')}"` : value;
}

type Kind = 'cell' | 'added' | 'deleted';

/** `row`: the changed, added or deleted one. */
function checked(before: Table, name: string, splice: Splice, kind: Kind, row: number, cells?: string[]): TableEdit {
  const table = readTable(applied(before.text, splice), name, before.delimiter);
  const refused: TableEdit = { refused: 'rows' };
  if (table.header.join('\n') !== before.header.join('\n') || table.comments.length !== before.comments.length) return refused;
  const rows = before.rows + (kind === 'added' ? 1 : kind === 'deleted' ? -1 : 0);
  if (table.rows > rows) return refused;
  const moved = splice.inserted.length - splice.removed.length;
  for (let at = 0; at < rows; at += 1) {
    if (kind === 'added' && at === row) continue;
    const old = at < row || kind === 'cell' ? at : kind === 'added' ? at - 1 : at + 1;
    const start = before.starts[old];
    const end = before.ends[old];
    // Empty lines at the end of a table of one column are no rows any more.
    if (at >= table.rows) { if (start !== end) return refused; continue; }
    const behind = kind === 'cell' ? at > row : at >= row;
    if (table.starts[at] !== start + (behind ? moved : 0)) return refused;
    if (table.ends[at] !== end + (behind || (kind === 'cell' && at === row) ? moved : 0)) return refused;
  }
  if (cells && (row >= table.rows || cellsOf(table, row).join('\u0000') !== cells.join('\u0000'))) return refused;
  return { splice, table };
}

export function setCell(table: Table, name: string, row: number, column: number, value: string): TableEdit | null {
  const cells = cellsOf(table, row);
  if ((cells[column] ?? '') === value) return null;
  const places = cellPlaces(table, row);
  const place = places[column];
  const cell = written(table, value, column, place?.held ?? false);
  if (cell === null) return { refused: 'value' };
  const start = table.starts[row];
  const splice = place
    ? { at: start + place.from, removed: table.text.slice(start + place.from, start + place.to), inserted: cell }
    // The row is shorter than the table: it gets the cells up to this one.
    : { at: table.ends[row], removed: '', inserted: table.delimiter.repeat(column - places.length + 1) + cell };
  while (cells.length <= column) cells.push('');
  cells[column] = value;
  return checked(table, name, splice, 'cell', row, cells);
}

/** An empty row below `row`, or as the first of a table without any. */
export function addRow(table: Table, name: string, row: number | null): TableEdit {
  const { text } = table;
  const width = row === null ? table.columns : cellPlaces(table, row).length;
  const cells = Array.from({ length: Math.max(1, width) }, () => '');
  const line = cells.map((_, column) => (cells.length === 1 ? written(table, '', column, false) : '')).join(table.delimiter);
  const at = row === null ? text.length : table.ends[row];
  const lineEnd = lineEndAt(text, at);
  const own = row === null && (text === '' || /[\r\n]$/.test(text));
  return checked(table, name, { at, removed: '', inserted: own ? line + lineEnd : lineEnd + line }, 'added', row === null ? 0 : row + 1, cells);
}

export function deleteRow(table: Table, name: string, row: number): TableEdit {
  const { text } = table;
  let from = table.starts[row];
  let to = table.ends[row];
  if (to < text.length) to += text.startsWith('\r\n', to) ? 2 : 1;
  // The last line has no end of its own, and then the one before it has none either.
  else if (from > 0) from -= text.startsWith('\r\n', from - 2) ? 2 : 1;
  return checked(table, name, { at: from, removed: text.slice(from, to), inserted: '' }, 'deleted', row);
}

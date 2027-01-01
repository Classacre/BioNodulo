// The start of a table or a text as a step and the window for results show it.
// Not needed before a run has left something, so it loads with the first result.

import { cellsOf, readTable } from '../features/fileViewer/table';

export interface TablePreviewData {
  header: string[];
  rows: string[][];
  /** Cells of the widest row, or of the header. */
  columns: number;
  /** Total data rows in the text (excluding the header). */
  totalRows: number;
  truncated: boolean;
}

/** The first `maxRows` rows of a table, read by the rules of the window that shows the whole file, which are also of its `name`. */
export function parseDelimitedPreview(text: string, maxRows = 5, name = ''): TablePreviewData {
  const table = readTable(text, name);
  const trimmed = (cells: string[]) => cells.map(cell => cell.trim());
  const rows = Array.from({ length: Math.min(maxRows, table.rows) }, (_, row) => trimmed(cellsOf(table, row)));
  return { header: trimmed(table.header), rows, columns: table.columns, totalRows: table.rows, truncated: table.rows > rows.length };
}

/** What a step shows of a file: the first rows of a table, or the first lines of a text. */
export interface PreviewHead {
  /** The name of the file the page was made from; empty for the file itself. */
  title: string;
  table: Pick<TablePreviewData, 'header' | 'rows'> | null;
  lines: string[] | null;
  /** How many rows follow, null where that is not known, 0 where nothing follows. */
  more: number | null;
  /** How many columns stand to the right of those that are here; left out where there is none. */
  moreColumns?: number;
}

/** Columns a step draws. A table can have thousands, and each cell costs while the canvas moves. */
const MAX_COLUMNS = 12;
/** Letters of a cell. A sequence or a list in one cell can be as long as a file. */
const MAX_CELL_LETTERS = 80;
const MAX_LINE_LETTERS = 500;

const shownCells = (cells: string[]) => cells.slice(0, MAX_COLUMNS).map(cell => cell.slice(0, MAX_CELL_LETTERS));
const further = (columns: number) => (columns > MAX_COLUMNS ? { moreColumns: columns - MAX_COLUMNS } : {});

/** The start of a table file; `cut` when `text` is only a part of it. */
export function tableHead(text: string, cut: boolean, maxRows: number, name = ''): PreviewHead {
  // The last line of a part can break off in the middle. One that is longer than the part is all there is.
  const whole = cut ? text.lastIndexOf('\n') + 1 : text.length;
  const { header, rows, columns, totalRows } = parseDelimitedPreview(whole ? text.slice(0, whole) : text, maxRows, name);
  return {
    title: '', table: { header: shownCells(header), rows: rows.map(shownCells) }, lines: null, more: cut ? null : totalRows - rows.length,
    ...(whole > 0 && further(columns)),
  };
}

/** The start of a text file; `cut` as for a table. */
export function textHead(text: string, cut: boolean, maxLines: number): PreviewHead {
  const lines = text.split(/\r?\n/);
  if (!cut && lines[lines.length - 1] === '') lines.pop();
  // One line can be a whole file, as a JSON file without line breaks is.
  return { title: '', table: null, lines: lines.slice(0, maxLines).map(line => line.slice(0, MAX_LINE_LETTERS)), more: cut || lines.length > maxLines ? null : 0 };
}

/**
 * Whether a page has the form the engine gives its own, and no more: the name of the file as title and heading, at
 * most one note, and the table or the lines. A report of a tool can be called table.html too.
 */
function isOfTheEngine(page: Document): boolean {
  const [heading, ...rest] = page.body.children;
  if (heading?.tagName !== 'H1' || !page.title) return false;
  // As the browser gives the title.
  const said = (heading.textContent ?? '').trim().replace(/\s+/g, ' ');
  if (said !== page.title && !said.startsWith(`${page.title} - showing `)) return false;
  const [content, ...more] = rest[0]?.matches('p.note') ? rest.slice(1) : rest;
  return more.length === 0 && /^(TABLE|PRE)$/.test(content?.tagName ?? '');
}

/** The content of one of the engine's own pages, `cut` when `html` is only its start; null for a page that is not one of them. Nothing in it runs. */
export function readHeadPage(html: string, cut: boolean, maxRows: number, maxLines: number): PreviewHead | null {
  const page = new DOMParser().parseFromString(html, 'text/html');
  if (!isOfTheEngine(page)) return null;
  const note = [...page.querySelectorAll('h1, .note')].map(part => part.textContent).join(' ');
  const goesOn = cut || /showing first|truncated|not shown/.test(note);
  const cells = (row: Element) => [...row.querySelectorAll('th, td')].map(cell => cell.textContent?.trim() ?? '');
  const pre = page.querySelector('body > pre');
  if (pre) {
    const lines = (pre.textContent ?? '').split('\n');
    return { title: page.title, table: null, lines: lines.slice(0, maxLines).map(line => line.slice(0, MAX_LINE_LETTERS)), more: goesOn || lines.length > maxLines ? null : 0 };
  }
  const table = page.querySelector('body > table');
  if (!table) return null;
  const head = table.querySelector('thead tr');
  const header = head ? cells(head) : [];
  const all = [...table.querySelectorAll('tbody tr')];
  // The part can break off in the middle of its last row, or before the first one, among the names of the columns.
  const namesTorn = cut && all.pop() === undefined;
  const rows = all.slice(0, maxRows).map(cells);
  return {
    title: page.title,
    table: { header: shownCells(header), rows: rows.map(shownCells) },
    lines: null,
    more: goesOn ? null : Math.max(0, all.length - maxRows),
    ...(!namesTorn && further(Math.max(header.length, ...rows.map(row => row.length)))),
  };
}

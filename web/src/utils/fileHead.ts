// The start of a table or a text as a step and the window for results show it.
// Not needed before a run has left something, so it loads with the first result.

export interface TablePreviewData {
  header: string[];
  rows: string[][];
  /** Total data rows in the text (excluding the header). */
  totalRows: number;
  truncated: boolean;
}

/** The delimiter of a table, from its first line. */
function delimiterOf(line: string): string {
  if (line.includes('\t')) return '\t';
  return line.includes(';') && !line.includes(',') ? ';' : ',';
}

/**
 * The cells of a line, or of several where a quoted cell holds a line break.
 * A quote counts only at the start of a cell, as in the files spreadsheets write.
 */
function* delimitedRows(text: string, delimiter: string): Generator<string[]> {
  let row: string[] = [];
  let at = 0;
  while (at < text.length) {
    let cell = '';
    if (text[at] === '"') {
      const start = at;
      let closed = false;
      for (at += 1; at < text.length; at += 1) {
        if (text[at] === '"' && text[at += 1] !== '"') { closed = true; break; }
        cell += text[at];
      }
      // A quote that nothing closes is a character like any other.
      if (!closed) { cell = ''; at = start; }
    }
    let end = at;
    while (end < text.length && text[end] !== delimiter && text[end] !== '\n') end += 1;
    row.push((cell + text.slice(at, end)).trim());
    if (text[end] !== delimiter) {
      if (row.length > 1 || row[0]) yield row;
      row = [];
    } else if (end === text.length - 1) row.push('');
    at = end + 1;
  }
  if (row.length > 1 || row[0]) yield row;
}

/**
 * Parse the first `maxRows` data rows of a tsv/csv file. Delimiter is inferred
 * from the header line (tab wins over comma, a semicolon counts where there is
 * neither).
 */
export function parseDelimitedPreview(text: string, maxRows = 5): TablePreviewData {
  const first = /[^\r\n]*\S[^\r\n]*/.exec(text)?.[0] ?? '';
  let header: string[] | null = null;
  const rows: string[][] = [];
  let totalRows = 0;
  for (const row of delimitedRows(text, delimiterOf(first))) {
    if (!header) header = row;
    else if ((totalRows += 1) <= maxRows) rows.push(row);
  }
  return { header: header ?? [], rows, totalRows, truncated: totalRows > rows.length };
}

/** What a step shows of a file: the first rows of a table, or the first lines of a text. */
export interface PreviewHead {
  /** The name of the file the page was made from; empty for the file itself. */
  title: string;
  table: Pick<TablePreviewData, 'header' | 'rows'> | null;
  lines: string[] | null;
  /** How many rows follow, null where that is not known, 0 where nothing follows. */
  more: number | null;
}

/** The start of a table file; `cut` when `text` is only a part of it. */
export function tableHead(text: string, cut: boolean, maxRows: number): PreviewHead {
  // The last line of a part can break off in the middle.
  const { header, rows, totalRows } = parseDelimitedPreview(cut ? text.slice(0, text.lastIndexOf('\n') + 1) : text, maxRows);
  return { title: '', table: { header, rows }, lines: null, more: cut ? null : totalRows - rows.length };
}

/** The start of a text file; `cut` as for a table. */
export function textHead(text: string, cut: boolean, maxLines: number): PreviewHead {
  const lines = text.split(/\r?\n/);
  if (!cut && lines[lines.length - 1] === '') lines.pop();
  // One line can be a whole file, as a JSON file without line breaks is.
  return { title: '', table: null, lines: lines.slice(0, maxLines).map(line => line.slice(0, 500)), more: cut || lines.length > maxLines ? null : 0 };
}

/** The content of one of the engine's own pages; null for a page that is not one of them. Nothing in it runs. */
export function readHeadPage(html: string, maxRows: number, maxLines: number): PreviewHead | null {
  const page = new DOMParser().parseFromString(html, 'text/html');
  const note = [...page.querySelectorAll('h1, .note')].map(part => part.textContent).join(' ');
  const goesOn = /showing first|truncated|not shown/.test(note);
  const cells = (row: Element) => [...row.querySelectorAll('th, td')].map(cell => cell.textContent?.trim() ?? '');
  const pre = page.querySelector('body > pre');
  if (pre) {
    const lines = (pre.textContent ?? '').split('\n');
    return { title: page.title, table: null, lines: lines.slice(0, maxLines), more: goesOn || lines.length > maxLines ? null : 0 };
  }
  const table = page.querySelector('body > table');
  if (!table) return null;
  const head = table.querySelector('thead tr');
  const rows = [...table.querySelectorAll('tbody tr')].map(cells);
  return {
    title: page.title,
    table: { header: head ? cells(head) : [], rows: rows.slice(0, maxRows) },
    lines: null,
    more: goesOn ? null : Math.max(0, rows.length - maxRows),
  };
}

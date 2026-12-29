// A table of a file: its header stays in sight, a click on a name sorts, the
// edge of a name makes the column wider. Only the rows and columns in sight are
// drawn. How it reads the file is in table.ts.
import { useEffect, useMemo, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../../components/ui/Icon';
import { MAX_HITS, Marked, finder, type Finding } from './search';
import { cellsOf, lookAtColumns, nextSorting, rowText, sortRows, type Sorting, type Table } from './table';
import { useRowWindow } from './useRowWindow';
import '../../i18n/locales/en-surfaces/fileViewer';

const ROW_HEIGHT = 26;
/** More rows than a browser can lay out one below the other. */
export const MAX_TABLE_ROWS = 600_000;
/** Letters of a cell that are drawn; a sequence can be a million long. */
const CELL_LETTERS = { line: 500, wrapped: 5000 };
const LETTER_WIDTH = 7.4;
const WIDTH = { least: 48, first: 70, most: 380, widest: 2000 };
const COMMENTS_OPEN = 4;
const COMMENTS_SHOWN = 500;

export interface TableViewProps {
  name: string;
  table: Table;
  wrap: boolean;
  finding: Finding;
}

export default function TableView({ name, table, wrap, finding }: TableViewProps) {
  const { t, i18n } = useTranslation();
  const { query, current, onHits } = finding;
  const [sorting, setSorting] = useState<Sorting | null>(null);
  const looks = useMemo(() => lookAtColumns(table), [table]);
  const [wider, setWider] = useState<ReadonlyMap<number, number>>(new Map());
  const rows = Math.min(table.rows, MAX_TABLE_ROWS);
  const order = useMemo(() => (sorting ? sortRows(table, sorting) : null), [table, sorting]);
  const rowAt = (index: number) => order?.[index] ?? index;

  /** Where each column starts, and behind them the width of all. */
  const lefts = useMemo(() => {
    const next = [0];
    looks.forEach(({ letters }, column) => {
      const usual = Math.min(WIDTH.most, Math.max(WIDTH.first, Math.ceil(Math.max(letters, table.header[column]?.trim() ? 0 : 9) * LETTER_WIDTH) + 34));
      next.push(next[column] + (wider.get(column) ?? usual));
    });
    return next;
  }, [looks, wider, table]);
  const widthOf = (column: number) => lefts[column + 1] - lefts[column];

  const { scroller, onScroll, total, blocks, blockRef, reveal, left, width } = useRowWindow(rows, ROW_HEIGHT, wrap, `${changedWidths(wider)} ${sorting?.column} ${sorting?.descending}`);
  let first = 0;
  while (first < table.columns - 1 && lefts[first + 1] < left) first += 1;
  let last = first;
  while (last < table.columns && lefts[last] < left + width) last += 1;
  const columns = Array.from({ length: last - first }, (_, index) => first + index);
  const numberWidth = `${String(table.rows).length + 3}ch`;

  const hits = useMemo(() => {
    const find = finder(query);
    const found: { row: number; column: number }[] = [];
    if (!find) return found;
    for (let index = 0; index < rows && found.length < MAX_HITS; index += 1) {
      const row = order?.[index] ?? index;
      // Most rows are ruled out without taking them apart; a doubled quote reads otherwise in the file.
      if (!query.includes('"') && rowText(table, row).search(find) < 0) continue;
      cellsOf(table, row).forEach((cell, column) => { if (cell.search(find) >= 0) found.push({ row: index, column }); });
    }
    return found.slice(0, MAX_HITS);
  }, [query, table, order, rows]);
  useEffect(() => onHits(hits.length), [hits, onHits]);
  const hit = hits[current];
  useEffect(() => {
    if (!hit) return;
    const area = scroller.current;
    if (area && (lefts[hit.column] < area.scrollLeft || lefts[hit.column + 1] > area.scrollLeft + area.clientWidth - 60)) {
      area.scrollLeft = Math.max(0, lefts[hit.column] - 80);
    }
    reveal(hit.row);
    // Only another hit moves the table, not a column that becomes wider.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hit, reveal]);

  const resize = (column: number, to: number) => setWider(old => new Map(old).set(column, Math.min(WIDTH.widest, Math.max(WIDTH.least, Math.round(to)))));
  const startResize = (event: PointerEvent<HTMLElement>, column: number) => {
    event.preventDefault();
    const handle = event.currentTarget;
    const from = event.clientX;
    const before = widthOf(column);
    handle.setPointerCapture?.(event.pointerId);
    const move = (moved: globalThis.PointerEvent) => resize(column, before + moved.clientX - from);
    const stop = () => {
      handle.removeEventListener('pointermove', move);
      handle.removeEventListener('pointerup', stop);
      handle.removeEventListener('pointercancel', stop);
    };
    handle.addEventListener('pointermove', move);
    handle.addEventListener('pointerup', stop);
    handle.addEventListener('pointercancel', stop);
  };
  const resizeByKey = (event: KeyboardEvent, column: number) => {
    const by = event.key === 'ArrowRight' ? 16 : event.key === 'ArrowLeft' ? -16 : 0;
    if (!by) return;
    event.preventDefault();
    event.stopPropagation();
    resize(column, widthOf(column) + by);
  };

  const titleOf = (column: number) => table.header[column]?.trim() || t('fileViewer.column', { number: (column + 1).toLocaleString(i18n.language) });
  const letters = wrap ? CELL_LETTERS.wrapped : CELL_LETTERS.line;
  return (
    <>
      {table.comments.length > 0 && (
        <details className="file-table-comments" open={table.comments.length <= COMMENTS_OPEN}>
          <summary>{t('fileViewer.commentLines', { count: table.comments.length })}</summary>
          <pre tabIndex={0}>{table.comments.slice(0, COMMENTS_SHOWN).join('\n')}{table.comments.length > COMMENTS_SHOWN && '\n…'}</pre>
        </details>
      )}
      <div
        ref={scroller} className="file-table" data-wrap={wrap || undefined} role="table" aria-label={name} tabIndex={0} onScroll={onScroll}
        aria-rowcount={table.rows + 1} aria-colcount={table.columns}
      >
        <div className="file-table-head" role="row" aria-rowindex={1} style={{ width: `calc(${numberWidth} + ${lefts[table.columns]}px)` }}>
          <span className="file-table-number" style={{ width: numberWidth }} aria-hidden="true" />
          <span style={{ width: lefts[first] }} aria-hidden="true" />
          {columns.map(column => {
            const sorted = sorting?.column === column ? (sorting.descending ? 'descending' : 'ascending') : 'none';
            return (
              <div
                key={column} className="file-table-name" role="columnheader" aria-sort={sorted} aria-colindex={column + 1}
                data-numeric={looks[column].numeric || undefined} data-unnamed={!table.header[column]?.trim() || undefined} style={{ width: widthOf(column) }}
              >
                <button type="button" title={t('fileViewer.sortTitle', { column: titleOf(column) })} onClick={() => setSorting(nextSorting(sorting, column))}>
                  <span>{titleOf(column)}</span>
                  {sorted !== 'none' && <Icon name={sorted === 'ascending' ? 'chevronUp' : 'chevronDown'} size={11} />}
                </button>
                <span
                  className="file-table-edge" role="separator" aria-orientation="vertical" aria-label={t('fileViewer.width', { column: titleOf(column) })}
                  aria-valuenow={widthOf(column)} aria-valuemin={WIDTH.least} aria-valuemax={WIDTH.widest} tabIndex={0}
                  onPointerDown={event => startResize(event, column)} onKeyDown={event => resizeByKey(event, column)}
                />
              </div>
            );
          })}
        </div>
        <div role="presentation" style={{ position: 'relative', height: total, width: `calc(${numberWidth} + ${lefts[table.columns]}px)` }}>
          {blocks.map(block => (
            <div key={block.index} ref={blockRef} data-block={block.index} role="presentation" className="file-viewer-block" style={{ top: block.top }}>
              {Array.from({ length: block.to - block.from }, (_, at) => {
                const index = block.from + at;
                const row = rowAt(index);
                const cells = cellsOf(table, row);
                return (
                  <div key={row} className="file-table-row" role="row" aria-rowindex={index + 2} data-row={index}>
                    <span className="file-table-number" data-number={(row + 1).toLocaleString(i18n.language)} style={{ width: numberWidth }} aria-hidden="true" />
                    {first > 0 && <span style={{ width: lefts[first] }} aria-hidden="true" />}
                    {columns.map(column => {
                      const cell = cells[column] ?? '';
                      return (
                        <div
                          key={column} role="cell" aria-colindex={column + 1} className="file-table-cell" data-numeric={looks[column].numeric || undefined}
                          style={{ width: widthOf(column) }} title={!wrap && cell.length * LETTER_WIDTH > widthOf(column) - 20 ? cell.slice(0, 1000) : undefined}
                        >
                          <Marked text={cell.length > letters ? `${cell.slice(0, letters)}…` : cell} query={query} current={hit?.row === index && hit.column === column} />
                        </div>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </>
  );
}

/** Names the widths that were changed, for the rows whose height depends on them. */
function changedWidths(wider: ReadonlyMap<number, number>): string {
  return [...wider].join(';');
}

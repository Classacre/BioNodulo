// A table whose cells can be written in. The keys are those of a spreadsheet:
// arrows, Enter or F2 or a letter to write, Tab and Enter to go on, Delete.
import { useEffect, useRef, type KeyboardEvent, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import type { Finding } from '../fileViewer/search';
import { cellsOf, type Table } from '../fileViewer/table';
import TableView, { MAX_TABLE_ROWS, type Cell } from '../fileViewer/TableView';
import { inField } from './edits';
import '../../i18n/locales/en-surfaces/fileEditor';

/** What stands in the cell that is being written in. `value`: with the line ends of a field. */
export interface Draft extends Cell { value: string; refused?: string }

export interface TableEditorProps {
  name: string;
  table: Table;
  wrap: boolean;
  finding: Finding;
  active: Cell | null;
  draft: Draft | null;
  gridRef: RefObject<HTMLDivElement | null>;
  onActive: (cell: Cell) => void;
  onDraft: (draft: Draft | null) => void;
  /** Takes over what was written; false when the cell cannot hold it. */
  onCommit: () => boolean;
  onClear: (cell: Cell) => void;
}

const PAGE = 20;

export default function TableEditor({ name, table, wrap, finding, active, draft, gridRef, onActive, onDraft, onCommit, onClear }: TableEditorProps) {
  const { t } = useTranslation();
  const rows = Math.min(table.rows, MAX_TABLE_ROWS);
  const field = useRef<HTMLTextAreaElement>(null);
  const open = (cell: Cell, value = inField(cellsOf(table, cell.row)[cell.column] ?? '')) => { onActive(cell); onDraft({ ...cell, value }); };
  const go = ({ row, column }: Cell) => onActive({ row: Math.max(0, Math.min(rows - 1, row)), column: Math.max(0, Math.min(table.columns - 1, column)) });

  const isOpen = draft !== null;
  const wasOpen = useRef(isOpen);
  useEffect(() => {
    if (isOpen) {
      field.current?.focus({ preventScroll: true });
      field.current?.setSelectionRange(field.current.value.length, field.current.value.length);
      // The keys go back to the table, unless the person went somewhere else.
    } else if (wasOpen.current && (document.activeElement === document.body || document.activeElement === null)) gridRef.current?.focus({ preventScroll: true });
    wasOpen.current = isOpen;
  }, [isOpen, gridRef]);

  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    // The edge of a column has keys of its own.
    if (draft || event.target !== event.currentTarget || !rows) return;
    const cell = active ?? { row: 0, column: 0 };
    const command = event.ctrlKey || event.metaKey;
    const moves: Record<string, Cell | undefined> = {
      ArrowUp: { row: cell.row - 1, column: cell.column }, ArrowDown: { row: cell.row + 1, column: cell.column },
      ArrowLeft: { row: cell.row, column: cell.column - 1 }, ArrowRight: { row: cell.row, column: cell.column + 1 },
      PageUp: { row: cell.row - PAGE, column: cell.column }, PageDown: { row: cell.row + PAGE, column: cell.column },
      Home: { row: command ? 0 : cell.row, column: 0 }, End: { row: command ? rows - 1 : cell.row, column: table.columns - 1 },
    };
    const move = event.altKey ? undefined : moves[event.key];
    if (move) { event.preventDefault(); go(active ? move : cell); return; }
    if (command || event.altKey) return;
    if (event.key === 'Enter' || event.key === 'F2') { event.preventDefault(); open(cell); }
    else if (event.key === 'Delete' || event.key === 'Backspace') { event.preventDefault(); if (active) onClear(cell); }
    else if (event.key.length === 1 && active) { event.preventDefault(); open(cell, event.key); }
  };

  const onFieldKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    event.stopPropagation();
    if (!draft || event.nativeEvent.isComposing) return;
    const leave = (row: number, column: number) => {
      event.preventDefault();
      if (!onCommit()) return;
      gridRef.current?.focus({ preventScroll: true });
      go({ row: draft.row + row, column: draft.column + column });
    };
    if (event.key === 'Escape') { event.preventDefault(); onDraft(null); gridRef.current?.focus({ preventScroll: true }); }
    else if (event.key === 'Tab') leave(0, event.shiftKey ? -1 : 1);
    else if (event.key === 'Enter' && !event.altKey && !event.ctrlKey && !event.metaKey) leave(event.shiftKey ? -1 : 1, 0);
    else if (event.key === 'Enter' && event.altKey) {
      event.preventDefault();
      event.currentTarget.setRangeText('\n', event.currentTarget.selectionStart, event.currentTarget.selectionEnd, 'end');
      onDraft({ ...draft, value: event.currentTarget.value, refused: undefined });
    }
  };

  return (
    <TableView
      name={name} table={table} wrap={wrap} finding={finding}
      editing={{
        active, gridRef, onKeyDown,
        onChoose: cell => { if (draft?.row === cell.row && draft.column === cell.column) return; if (!draft || onCommit()) onActive(cell); },
        onOpen: cell => { if (!draft) open(cell); },
        field: draft && (
          <span className="file-cell-field">
            <textarea
              ref={field} value={draft.value} rows={Math.min(8, draft.value.split('\n').length)} spellCheck={false} aria-label={t('fileEditor.cell', { row: draft.row + 1, column: table.header[draft.column]?.trim() || draft.column + 1 })}
              aria-invalid={draft.refused ? true : undefined} onChange={event => onDraft({ ...draft, value: event.target.value, refused: undefined })}
              onKeyDown={onFieldKey} onBlur={() => { onCommit(); }} onDoubleClick={event => event.stopPropagation()}
            />
            {draft.refused && <span className="file-cell-refused" role="alert">{draft.refused}</span>}
          </span>
        ),
      }}
    />
  );
}

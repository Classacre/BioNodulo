// Edits a text file: a table cell by cell, any other text in a field. It keeps
// the text as the file has it and changes only the places a person changed.
// Where the file goes is the business of the target.
import { useDeferredValue, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError } from '../../api/client';
import { StorageUnreachableError } from '../../api/cloudFiles';
import Icon from '../../components/ui/Icon';
import { alertDialog, choiceDialog } from '../../state/dialogs';
import { toast } from '../../state/notifications';
import { readJson, type JsonFault } from '../fileViewer/json';
import MarkdownView, { MAX_PAGE_LETTERS } from '../fileViewer/MarkdownView';
import { useFinding } from '../fileViewer/search';
import { cellPlaces, cellsOf, readTable, type Table } from '../fileViewer/table';
import type { Cell } from '../fileViewer/TableView';
import { extensionOf, viewerKind } from '../fileViewer/viewerKind';
import { copyName, MAX_EDITED_BYTES } from './editable';
import { change, changeInFile, inField, redo, undo, type Edits, type Splice } from './edits';
import { bytesOf, openText, type OpenText } from './encoding';
import TableEditor, { type Draft } from './TableEditor';
import { addRow, deleteRow, setCell, type TableEdit } from './tableEdits';
import type { FileTarget } from './targets';
import TextField, { type TextFieldHandle } from './TextField';
import { useUnsavedMark } from './unsaved';
import type { Leave } from './useLeave';
import '../../i18n/locales/en-surfaces/fileEditor';
import '../../i18n/locales/en-surfaces/fileViewer';
import '../../styles/ux/file-editor.css';

export { openText };

type Bytes = Uint8Array<ArrayBuffer>;

export interface FileEditorProps {
  /** Its ending decides how it is edited. */
  name: string;
  opened: OpenText;
  /** The file `opened` was read from. */
  bytes: Bytes;
  target: FileTarget;
  leave: Leave;
  onSaved: (bytes: Bytes) => void;
  /** `copy`: where a copy lies that was saved last. */
  onClose: (copy?: string) => void;
}

/** What Tab puts in. A table that is edited as text needs the letter itself. */
const UNITS: Record<string, string> = {
  json: '  ', jsonl: '  ', ndjson: '  ', geojson: '  ', yaml: '  ', yml: '  ', md: '  ', markdown: '  ', r: '  ', py: '    ',
};
/** Texts of whole sentences; any other is easier to read with its lines as they are. */
const WRAPPED = new Set(['md', 'markdown', 'txt']);

/** How a save ended. `kept`: the person goes on editing. */
type Outcome = 'saved' | 'kept' | { copy: string };

function rowAt({ starts, rows }: Table, place: number): number {
  let first = 0;
  for (let last = rows; first < last - 1;) {
    const middle = (first + last) >> 1;
    if (starts[middle] <= place) first = middle;
    else last = middle;
  }
  return first;
}

export default function FileEditor({ name, opened, bytes, target, leave, onSaved, onClose }: FileEditorProps) {
  const { t, i18n } = useTranslation();
  const kind = viewerKind(name);
  const ending = extensionOf(name);
  const [edits, showEdits] = useState<Edits>({ text: opened.text, past: [], future: [] });
  const [draft, showDraft] = useState<Draft | null>(null);
  const [savedText, setSavedText] = useState(opened.text);
  // What a handler reads must be true in the moment it runs: one press can
  // take over a cell, add a row and save.
  const now = useRef({ edits, draft, savedText, charset: opened, bytes, busy: false });
  const setEdits = (next: Edits) => { now.current.edits = next; showEdits(next); setFault(null); };
  const setDraft = (next: Draft | null) => { now.current.draft = next; showDraft(next); };
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState<JsonFault | null>(null);
  const [wrap, setWrap] = useState({ table: false, text: WRAPPED.has(ending) });

  // A table is read again after each edit, but its delimiter stays what it was when the table was opened.
  const [reading] = useState({ text: '', delimiter: undefined as string | undefined, table: null as Table | null });
  const readAnew = () => { reading.table = null; reading.delimiter = undefined; };
  const tableOf = (text: string): Table => {
    if (!reading.table || reading.text !== text) {
      reading.table = readTable(text, name, reading.delimiter);
      reading.text = text;
      reading.delimiter = reading.table.delimiter;
    }
    return reading.table;
  };
  const [asTable, setAsTable] = useState(() => kind === 'table' && tableOf(opened.text).columns > 0);
  const table = asTable ? tableOf(edits.text) : null;
  const [active, setActive] = useState<Cell | null>(null);
  const [refused, setRefused] = useState('');

  const root = useRef<HTMLDivElement>(null);
  const grid = useRef<HTMLDivElement>(null);
  const field = useRef<TextFieldHandle>(null);
  const { finding, field: searchField } = useFinding(root, true);
  const shown = useMemo(() => inField(edits.text), [edits.text]);
  const page = useDeferredValue(shown);

  const draftDiffers = (one: Draft | null, text: string) => one !== null && one.value !== inField(cellsOf(tableOf(text), one.row)[one.column] ?? '');
  const isDirty = () => now.current.edits.text !== now.current.savedText || draftDiffers(now.current.draft, now.current.edits.text);
  const dirty = edits.text !== savedText || draftDiffers(draft, edits.text);
  useUnsavedMark(dirty);

  const take = (edit: TableEdit): boolean => {
    if ('refused' in edit) return false;
    // The table was read to check the edit; it need not be read twice.
    reading.text = edit.table.text;
    reading.table = edit.table;
    setEdits(change({ ...now.current.edits }, edit.splice));
    setRefused('');
    return true;
  };
  /** Puts what stands in the open cell into the text. Called twice for one cell when a key moves the focus. */
  const commit = (): boolean => {
    const { draft: one, edits: { text } } = now.current;
    if (!one) return true;
    const before = cellsOf(tableOf(text), one.row)[one.column] ?? '';
    const edit = one.value === inField(before) ? null
      : setCell(tableOf(text), name, one.row, one.column, before.includes('\r\n') ? one.value.replace(/\n/g, '\r\n') : one.value);
    if (edit && 'refused' in edit) {
      setDraft({ ...one, refused: t(`fileEditor.refused.${edit.refused}`) });
      return false;
    }
    setDraft(null);
    if (edit) take(edit);
    return true;
  };
  const clear = ({ row, column }: Cell) => {
    const edit = setCell(tableOf(now.current.edits.text), name, row, column, '');
    if (edit && !take(edit)) setRefused(t('fileEditor.refused.rows'));
  };
  const add = () => {
    if (!commit()) return;
    const old = tableOf(now.current.edits.text);
    const row = old.rows === 0 ? null : Math.min(active?.row ?? old.rows - 1, old.rows - 1);
    if (take(addRow(old, name, row))) setActive({ row: row === null ? 0 : row + 1, column: 0 });
    else setRefused(t('fileEditor.refused.rows'));
    grid.current?.focus({ preventScroll: true });
  };
  const remove = () => {
    if (!active || !commit()) return;
    const old = tableOf(now.current.edits.text);
    if (take(deleteRow(old, name, active.row))) setActive(old.rows > 1 ? { ...active, row: Math.min(active.row, old.rows - 2) } : null);
    else setRefused(t('fileEditor.refused.rows'));
    grid.current?.focus({ preventScroll: true });
  };

  // Once the text is drawn, the place of the edit that was taken back comes into sight.
  const [place, setPlace] = useState<{ at: number } | null>(null);
  useEffect(() => { if (place) field.current?.goTo(place.at); }, [place]);
  const showPlace = (text: string, at: number) => {
    if (!asTable) { setPlace({ at: inField(text.slice(0, at)).length }); return; }
    const read = tableOf(text);
    if (!read.rows) { setActive(null); return; }
    const row = rowAt(read, at);
    const column = cellPlaces(read, row).findIndex(cell => at - read.starts[row] <= cell.to);
    setActive({ row, column: Math.max(0, column) });
  };
  const step = (move: typeof undo, last: Splice | undefined, letters: 'removed' | 'inserted') => {
    if (!last) return;
    const next = move(now.current.edits);
    setEdits(next);
    setRefused('');
    showPlace(next.text, last.at + (asTable ? 0 : last[letters].length));
  };
  const takeBack = () => {
    if (!commit()) return;
    const { past } = now.current.edits;
    step(undo, past[past.length - 1], 'removed');
  };
  const doAgain = () => {
    if (!commit()) return;
    const { future } = now.current.edits;
    step(redo, future[future.length - 1], 'inserted');
  };

  const show = (as: 'table' | 'text') => {
    if (!commit()) return;
    // The text can have become another table.
    if (as === 'table') readAnew();
    setAsTable(as === 'table');
    setActive(null);
    setRefused('');
  };

  /** Takes over what the file holds now, without a way back to the edits before it. */
  const begin = (file: Bytes, text: OpenText) => {
    readAnew();
    now.current = { ...now.current, bytes: file, charset: text, savedText: text.text };
    setSavedText(text.text);
    setDraft(null);
    setActive(null);
    setEdits({ text: text.text, past: [], future: [] });
  };

  const messageOf = (error: unknown): string => {
    const detail = error instanceof ApiError ? (error.body as { detail?: unknown } | null)?.detail : undefined;
    if (typeof detail === 'string' && detail) return detail;
    if (error instanceof StorageUnreachableError) return t('fileEditor.noStorage');
    if (error instanceof TypeError) return t('errors.network');
    return error instanceof Error ? error.message : String(error);
  };

  /** The bytes to write, or null when the person wants to change something first. */
  const prepare = async (): Promise<{ file: Bytes; text: OpenText } | null> => {
    const { edits: { text }, charset } = now.current;
    if (kind === 'json' || kind === 'jsonLines') {
      const lines = readJson(text, kind === 'jsonLines');
      if (lines && 'fault' in lines) {
        const broken = lines.fault;
        const answer = await choiceDialog({
          title: t('fileEditor.broken.title'),
          message: t('fileEditor.broken.message', { line: broken.line, column: broken.column, reason: t(`fileViewer.fault.${broken.reason}`) }),
          choices: [{ value: 'save', label: t('fileEditor.broken.save') }, { value: 'fix', label: t('fileEditor.keepEditing'), primary: true }],
        });
        if (answer !== 'save') {
          setFault(broken);
          const line = inField(text).split('\n', broken.line - 1).reduce((sum, one) => sum + one.length + 1, 0);
          setPlace({ at: line + broken.column - 1 });
          return null;
        }
      }
    }
    let as = { ...charset, text };
    let file = bytesOf(as);
    if ('missing' in file) {
      const answer = await choiceDialog({
        title: t('fileEditor.encoding.title'), message: t('fileEditor.encoding.message', { letter: file.missing }),
        choices: [{ value: 'keep', label: t('fileEditor.keepEditing') }, { value: 'utf8', label: t('fileEditor.encoding.save'), primary: true }],
      });
      if (answer !== 'utf8') return null;
      as = { text, charset: 'utf-8', mark: false };
      file = bytesOf(as) as Bytes;
    }
    if (file.length > MAX_EDITED_BYTES) { await alertDialog(t('fileEditor.tooLarge')); return null; }
    return { file, text: as };
  };

  const saveCopy = async (file: Bytes): Promise<Outcome> => {
    try {
      return { copy: await target.copy(copyName(name), file) };
    } catch (error) {
      await alertDialog({ title: t('fileEditor.failed.title'), message: messageOf(error) });
      return 'kept';
    }
  };

  const saveHere = async (file: Bytes, text: OpenText): Promise<Outcome> => {
    const done = (): Outcome => {
      now.current = { ...now.current, bytes: file, charset: text, savedText: text.text };
      setSavedText(text.text);
      onSaved(file);
      return 'saved';
    };
    for (let before = now.current.bytes; ;) {
      try {
        const answer = await target.save!(file, before);
        if (answer === 'saved') return done();
        if (answer === 'gone') {
          const choice = await choiceDialog({
            title: t('fileEditor.gone.title'), message: t('fileEditor.gone.message', { name }),
            choices: [{ value: 'keep', label: t('fileEditor.keepEditing') }, { value: 'again', label: t('fileEditor.gone.save'), primary: true }],
          });
          if (choice !== 'again') return 'kept';
          const lies = await target.copy(name, file);
          return lies === name || lies.endsWith(`/${name}`) ? done() : { copy: lies };
        }
        const other = await target.read!();
        const choice = await choiceDialog({
          title: t('fileEditor.changed.title'), message: t('fileEditor.changed.message', { name }),
          choices: [
            { value: 'take', label: t('fileEditor.changed.take') }, { value: 'overwrite', label: t('fileEditor.changed.overwrite') },
            { value: 'copy', label: t('fileEditor.saveCopy'), primary: true },
          ],
        });
        if (choice === null) return 'kept';
        if (choice === 'copy') {
          const copied = await saveCopy(file);
          if (copied !== 'kept') onSaved(other);
          return copied;
        }
        if (choice === 'take') {
          const read = openText(other);
          onSaved(other);
          if (read) begin(other, read);
          else onClose();
          return 'kept';
        }
        before = other;
      } catch (error) {
        const choice = await choiceDialog({
          title: t('fileEditor.failed.title'), message: messageOf(error),
          choices: [{ value: 'copy', label: t('fileEditor.saveCopy') }, { value: 'keep', label: t('fileEditor.keepEditing'), primary: true }],
        });
        return choice === 'copy' ? saveCopy(file) : 'kept';
      }
    }
  };

  const save = async (): Promise<Outcome> => {
    if (now.current.busy || !commit()) return 'kept';
    now.current.busy = true;
    setBusy(true);
    try {
      const ready = await prepare();
      if (!ready) return 'kept';
      return target.copyOnly ? await saveCopy(ready.file) : await saveHere(ready.file, ready.text);
    } finally {
      now.current.busy = false;
      setBusy(false);
    }
  };
  const saveAndStay = async () => {
    if (!isDirty()) return;
    const outcome = await save();
    if (typeof outcome === 'object') onClose(outcome.copy);
  };

  const saveLabel = t(target.copyOnly ? 'fileEditor.saveCopy' : 'common.save');
  /** Asks before changes are lost. */
  const mayLeave = async (): Promise<boolean> => {
    if (!isDirty()) return true;
    const choice = await choiceDialog({
      title: t('fileEditor.unsaved.title'), message: t('fileEditor.unsaved.message', { name }),
      choices: [
        { value: 'discard', label: t('fileEditor.unsaved.discard') }, { value: 'keep', label: t('fileEditor.keepEditing') },
        { value: 'save', label: saveLabel, primary: true },
      ],
    });
    if (choice !== 'save') return choice === 'discard';
    const outcome = await save();
    if (typeof outcome === 'object') toast.success(t(target.copyOnly === 'cloud' ? 'fileEditor.copiedToCloud' : 'fileEditor.copiedTo', { place: outcome.copy }));
    // Letters typed while the file was written are not in it.
    return typeof outcome === 'object' || (outcome === 'saved' && !isDirty());
  };
  const stop = async () => { if (await mayLeave()) onClose(); };

  // The window and the keys always meet the editor as it was drawn last.
  const latest = useRef({ mayLeave, saveAndStay, takeBack, doAgain });
  useLayoutEffect(() => { latest.current = { mayLeave, saveAndStay, takeBack, doAgain }; });
  useLayoutEffect(() => {
    leave.current = () => latest.current.mayLeave();
    return () => { leave.current = null; };
  }, [leave]);
  useEffect(() => {
    const area = root.current?.closest<HTMLElement>('[role="dialog"]') ?? root.current;
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      const key = event.key.toLowerCase();
      if (key === 's' && !event.shiftKey) {
        // Not the browser's "save page", nor the workflow behind the window.
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat) void latest.current.saveAndStay();
      } else if ((key === 'z' || key === 'y') && !(event.target instanceof HTMLTextAreaElement || event.target instanceof HTMLInputElement)) {
        event.preventDefault();
        event.stopPropagation();
        if (key === 'y' || event.shiftKey) latest.current.doAgain(); else latest.current.takeBack();
      }
    };
    area?.addEventListener('keydown', onKey);
    return () => area?.removeEventListener('keydown', onKey);
  }, []);
  useEffect(() => { if (asTable) grid.current?.focus({ preventScroll: true }); }, [asTable]);

  const wrapOf = asTable ? 'table' : 'text';
  const number = (value: number) => value.toLocaleString(i18n.language);
  const note = refused || (table ? t('fileEditor.tableHint') : '');
  return (
    <div className="file-viewer file-editor" ref={root}>
      <div className="file-viewer-tools">
        <button type="button" className="btn btn-sm btn-primary" disabled={!dirty || busy} title={`${saveLabel} (Ctrl+S)`} onClick={() => { void saveAndStay(); }}>{saveLabel}</button>
        <button type="button" className="btn btn-sm" disabled={!edits.past.length && !draft} onClick={takeBack}>{t('common.undo')}</button>
        <button type="button" className="btn btn-sm" disabled={!edits.future.length} onClick={doAgain}>{t('fileEditor.redo')}</button>
        <button type="button" className="btn btn-sm" onClick={() => { void stop(); }}>{t(dirty ? 'common.cancel' : 'common.done')}</button>
        <span className="file-editor-line" aria-hidden="true" />
        {kind === 'table' && (
          <div className="file-viewer-switch" role="group" aria-label={t('fileViewer.view')}>
            <button type="button" aria-pressed={asTable} onClick={() => show('table')}>{t('fileViewer.formatted')}</button>
            <button type="button" aria-pressed={!asTable} onClick={() => show('text')}>{t('fileViewer.raw')}</button>
          </div>
        )}
        <button type="button" className="btn btn-sm" aria-pressed={wrap[wrapOf]} onClick={() => setWrap({ ...wrap, [wrapOf]: !wrap[wrapOf] })}>{t('fileViewer.wrap')}</button>
        {table && (
          <>
            <button type="button" className="btn btn-sm" onClick={add}><Icon name="plus" size={12} /> {t('fileEditor.addRow')}</button>
            <button type="button" className="btn btn-sm" disabled={!active} onClick={remove}><Icon name="trash" size={12} /> {t('fileEditor.deleteRow')}</button>
            {searchField}
          </>
        )}
      </div>
      {target.copyOnly && <p className="file-editor-why">{t(`fileEditor.copyOnly.${target.copyOnly}`)}</p>}
      {fault && (
        <p className="file-viewer-fault" role="alert">
          {t('fileEditor.broken.message', { line: number(fault.line), column: number(fault.column), reason: t(`fileViewer.fault.${fault.reason}`) })}
        </p>
      )}
      <div className="file-viewer-view" data-page={kind === 'markdown' || undefined}>
        {table ? (
          <TableEditor
            name={name} table={table} wrap={wrap.table} finding={finding} active={active} draft={draft} gridRef={grid}
            onActive={setActive} onDraft={setDraft} onCommit={commit} onClear={clear}
          />
        ) : (
          <TextField
            ref={field} name={name} hint={t('fileEditor.tabHint')} text={shown} wrap={wrap.text} unit={UNITS[ending] ?? '\t'} faultLine={fault?.line}
            onUndo={takeBack} onRedo={doAgain}
            onChange={value => {
              const splice = changeInFile(now.current.edits.text, inField(now.current.edits.text), value);
              if (splice) setEdits(change(now.current.edits, splice, Date.now()));
            }}
          />
        )}
        {kind === 'markdown' && page.length <= MAX_PAGE_LETTERS && <MarkdownView name={t('fileEditor.page', { name })} text={page} />}
      </div>
      {note && <p className="file-viewer-note" role={refused ? 'alert' : undefined} data-refused={refused ? '' : undefined}>{note}</p>}
    </div>
  );
}

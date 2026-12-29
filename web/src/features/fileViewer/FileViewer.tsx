// Shows the text of a file by its kind: a table, JSON or Markdown as what it
// is, anything else as text, and each of them also as the raw text. It knows
// nothing of where the file comes from: the windows that show it read it, keep
// the rules for rights and size, and have the button for the whole file.
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { copyText } from '../runs/runDetail';
import Icon from '../../components/ui/Icon';
import JsonView from './JsonView';
import MarkdownView, { MAX_PAGE_LETTERS } from './MarkdownView';
import RawView, { MAX_TEXT_LINES } from './RawView';
import TableView, { MAX_TABLE_ROWS } from './TableView';
import { foldableLines, formattedJson, readJson, type JsonFault, type JsonLines } from './json';
import { useFinding } from './search';
import { readTable, type Table } from './table';
import { viewerKind, type ViewerKind } from './viewerKind';
import '../../i18n/locales/en-surfaces/fileViewer';
import '../../styles/ux/file-viewer.css';

export interface FileViewerProps {
  /** Its ending decides the kind. */
  name: string;
  text: string;
  /** `text` is only the start of the file. */
  cut?: boolean;
  /** One more tool: the way to edit the file. */
  children?: ReactNode;
}

interface Form {
  kind: ViewerKind;
  table?: Table;
  lines?: JsonLines;
  /** Why a file of a kind that has a form is shown as text. */
  why?: 'tooLarge' | 'tooMany' | 'longPage' | 'broken';
  fault?: JsonFault;
}

function formOf(name: string, text: string, cut: boolean): Form {
  const kind = viewerKind(name);
  // The last line of a part breaks off in the middle.
  const whole = cut ? text.slice(0, text.lastIndexOf('\n') + 1) || text : text;
  if (kind === 'table') {
    const table = readTable(whole, name);
    return table.columns > 0 ? { kind, table } : { kind: 'text' };
  }
  if (kind === 'json' || kind === 'jsonLines') {
    // The start of a JSON file is no JSON.
    if (cut && kind === 'json') return { kind: 'text', why: 'tooLarge' };
    const lines = readJson(whole, kind === 'jsonLines');
    if (!lines) return { kind: 'text', why: 'tooMany' };
    return 'fault' in lines ? { kind: 'text', why: 'broken', fault: lines.fault } : { kind, lines };
  }
  if (kind === 'markdown') return text.length > MAX_PAGE_LETTERS ? { kind: 'text', why: 'longPage' } : { kind };
  return { kind: 'text' };
}

const NO_LINES: ReadonlySet<number> = new Set();
/** The entries of a JSON Lines file fold to a line each, a JSON file to the entries at its top. */
const foldAll = (lines: JsonLines) => foldableLines(lines, lines.roots > 1 ? 0 : 1);

export default function FileViewer({ name, text, cut = false, children }: FileViewerProps) {
  const { t, i18n } = useTranslation();
  const form = useMemo(() => formOf(name, text, cut), [name, text, cut]);
  const [raw, setRaw] = useState(false);
  const formatted = !raw && form.kind !== 'text';
  const [wraps, setWraps] = useState({ table: false, text: true });
  const wrapOf = form.kind === 'table' && formatted ? 'table' : 'text';
  const wrap = wraps[wrapOf];
  // A JSON Lines file begins with one line for each of its entries.
  const [folded, setFolded] = useState<ReadonlySet<number>>(() => (form.lines && form.lines.roots > 1 ? foldAll(form.lines) : NO_LINES));

  const rootRef = useRef<HTMLDivElement>(null);
  const search = useFinding(rootRef);
  const { finding } = search;
  const searches = !(formatted && form.kind === 'markdown');
  // The keys scroll at once: the view has the focus, not the first button of
  // the window. Nobody went there with the keyboard, so it has no ring yet.
  useEffect(() => {
    const view = rootRef.current?.querySelector<HTMLElement>('[data-view] > [tabindex="0"]');
    if (!view) return;
    view.dataset.quiet = '';
    view.addEventListener('blur', () => { delete view.dataset.quiet; }, { once: true });
    view.focus({ preventScroll: true });
  }, []);

  const copy = () => { void copyText(formatted && form.lines ? formattedJson(form.lines, form.kind === 'jsonLines') : text); };
  const number = (value: number) => value.toLocaleString(i18n.language);

  const notes: string[] = [];
  if (formatted && form.table) {
    const rows = Math.min(form.table.rows, MAX_TABLE_ROWS);
    notes.push(`${t('fileViewer.rows', { count: form.table.rows, shown: number(form.table.rows) })}, ${t('fileViewer.columns', { count: form.table.columns, shown: number(form.table.columns) })}`);
    if (cut) notes.push(t('fileViewer.startOnly'));
    else if (rows < form.table.rows) notes.push(t('fileViewer.rowsCut', { shown: number(rows) }));
  } else if (formatted && form.kind === 'jsonLines' && form.lines) {
    notes.push(t('fileViewer.entries', { count: form.lines.roots, shown: number(form.lines.roots) }));
    if (cut) notes.push(t('fileViewer.startOnly'));
  } else if (cut) notes.push(t('fileViewer.startOnly'));
  else if (!formatted && text.length > MAX_TEXT_LINES && text.split('\n', MAX_TEXT_LINES + 1).length > MAX_TEXT_LINES) notes.push(t('fileViewer.linesCut', { shown: number(MAX_TEXT_LINES) }));

  const fault = form.why === 'broken' ? form.fault : undefined;
  return (
    <div className="file-viewer" ref={rootRef}>
      <div className="file-viewer-tools">
        {form.kind !== 'text' && (
          <div className="file-viewer-switch" role="group" aria-label={t('fileViewer.view')}>
            <button type="button" aria-pressed={!raw} onClick={() => setRaw(false)}>{t('fileViewer.formatted')}</button>
            <button type="button" aria-pressed={raw} onClick={() => setRaw(true)}>{t('fileViewer.raw')}</button>
          </div>
        )}
        {searches && (
          <button type="button" className="btn btn-sm" aria-pressed={wrap} onClick={() => setWraps({ ...wraps, [wrapOf]: !wrap })}>{t('fileViewer.wrap')}</button>
        )}
        {formatted && form.lines && (
          <>
            <button type="button" className="btn btn-sm" onClick={() => setFolded(foldAll(form.lines!))}>{t('fileViewer.foldAll')}</button>
            <button type="button" className="btn btn-sm" onClick={() => setFolded(NO_LINES)}>{t('fileViewer.unfoldAll')}</button>
          </>
        )}
        <button type="button" className="btn btn-sm" onClick={copy}><Icon name="copy" size={12} /> {t('common.copy')}</button>
        {children}
        {searches && search.field}
      </div>
      {fault && (
        <p className="file-viewer-fault" role="alert">
          {t('fileViewer.broken', { line: number(fault.line), column: number(fault.column), reason: t(`fileViewer.fault.${fault.reason}`) })}
        </p>
      )}
      {(form.why === 'tooLarge' || form.why === 'tooMany' || form.why === 'longPage') && <p className="file-viewer-fault" role="status">{t(`fileViewer.${form.why}`)}</p>}
      <div className="file-viewer-view" data-view>
        {formatted && form.table && <TableView name={name} table={form.table} wrap={wrap} finding={finding} />}
        {formatted && form.lines && <JsonView name={name} lines={form.lines} wrap={wrap} finding={finding} folded={folded} onFold={setFolded} />}
        {formatted && form.kind === 'markdown' && <MarkdownView name={name} text={text} />}
        {!formatted && <RawView name={name} text={text} wrap={wrap} finding={finding} faultLine={fault?.line} />}
      </div>
      {notes.length > 0 && <p className="file-viewer-note">{notes.join('. ')}</p>}
    </div>
  );
}

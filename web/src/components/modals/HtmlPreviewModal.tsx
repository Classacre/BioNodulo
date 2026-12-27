import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { copyText } from '../../features/runs/runDetail';
import { parseDelimitedPreview, tableHead } from '../../utils/fileHead';
import { previewKindForPath } from '../../utils/nodePreview';
import ShowInFolderButton from '../layout/runs/ShowInFolderButton';
import Icon from '../ui/Icon';
import { FullscreenOverlay } from '../ui/FullscreenOverlay';
import { readFileStart, type FileStart } from './fileStart';
import type { HtmlPreviewState } from '../../state/lightboxAtoms';
import '../../i18n/locales/en-surfaces/htmlPreview';
import '../../styles/ux/file-preview.css';

interface HtmlPreviewModalProps extends HtmlPreviewState {
  onClose: () => void;
}

/** Rows and cells the window draws; a wide table gets fewer rows. */
const MAX_ROWS = 1000;
const MAX_CELLS = 40_000;

const isPage = (filename: string) => /\.html?$/i.test(filename);
const isPdf = (filename: string) => /\.pdf$/i.test(filename);

/**
 * A report in a sandboxed iframe **without** allow-same-origin, which puts it
 * on an opaque origin. That means the page cannot reach the parent DOM,
 * cookies, or localStorage even if a node generates malicious markup.
 * allow-scripts is kept on because most bioinformatics reports (MultiQC,
 * FastQC, plotly-based dashboards) need JS for tabs and interactive plots; if
 * you ever need to display untrusted HTML and don't want scripts, remove
 * allow-scripts entirely.
 */
function Page({ src, title }: { src: string; title: string }) {
  return <iframe className="file-preview-page" src={src} title={title} sandbox="allow-scripts" referrerPolicy="no-referrer" />;
}

function TableContents({ text, cut }: { text: string; cut: boolean }) {
  const { t, i18n } = useTranslation();
  const { table, more } = useMemo(() => {
    const { header } = parseDelimitedPreview(text, 0);
    return tableHead(text, cut, Math.min(MAX_ROWS, Math.max(1, Math.floor(MAX_CELLS / Math.max(1, header.length)))));
  }, [text, cut]);
  const { header, rows } = table!;
  const number = (value: number) => value.toLocaleString(i18n.language);
  return (
    <>
      <div className="file-preview-scroll" tabIndex={0}>
        <table className="file-preview-table">
          <thead><tr>{header.map((cell, index) => <th key={index} scope="col">{cell}</th>)}</tr></thead>
          <tbody>
            {rows.map((row, index) => <tr key={index}>{row.map((cell, column) => <td key={column}>{cell}</td>)}</tr>)}
          </tbody>
        </table>
      </div>
      <p className="file-preview-note">
        {more === 0 ? t('htmlPreview.rows', { count: rows.length, shown: number(rows.length) })
          : more === null ? t('htmlPreview.firstRows', { count: rows.length, shown: number(rows.length) })
            : t('htmlPreview.firstRowsOf', { count: rows.length, shown: number(rows.length), total: number(rows.length + more) })}
      </p>
    </>
  );
}

function TextContents({ text, cut }: { text: string; cut: boolean }) {
  const { t } = useTranslation();
  return (
    <>
      <pre className="file-preview-scroll file-preview-text" tabIndex={0}>{text}</pre>
      {cut && <p className="file-preview-note">{t('htmlPreview.firstPart')}</p>}
    </>
  );
}

/** Files are saved and opened by the engine, which cannot hand out these. */
const NOT_HANDED_OUT: ReadonlySet<FileStart['kind']> = new Set(['folder', 'gone', 'refused']);

/**
 * The window that shows a file of a run: a report as the page it is, a table
 * as a table, any other text as text. What cannot be shown here is said in a
 * sentence, with Save.
 */
export default function HtmlPreviewModal({ src, filename, title = filename, path, page, onClose }: HtmlPreviewModalProps) {
  const { t } = useTranslation();
  const asPage = isPage(filename);
  const [start, setStart] = useState<FileStart | null>(null);

  useEffect(() => {
    if (asPage || isPdf(filename)) return undefined;
    const controller = new AbortController();
    setStart(null);
    void readFileStart(src, controller.signal).then(read => { if (!controller.signal.aborted) setStart(read); });
    return () => controller.abort();
  }, [src, asPage, filename]);

  const openExternal = () => {
    window.open(src, '_blank', 'noopener,noreferrer');
  };

  const download = () => {
    const a = document.createElement('a');
    a.href = src;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  };

  const handedOut = !start || !NOT_HANDED_OUT.has(start.kind);
  // The path is where a file or folder can still be found that is not shown here.
  const place = path && (
    <div className="file-preview-place">
      <code>{path}</code>
      <button type="button" className="btn btn-sm" onClick={() => { void copyText(path); }}>
        <Icon name="copy" size={12} /> {t('htmlPreview.copyPath')}
      </button>
      <ShowInFolderButton path={path} />
    </div>
  );
  const sentence = (text: string, withPlace = false): ReactNode => (
    <div className="file-preview-sentence" role="status"><p>{text}</p>{withPlace && place}</div>
  );

  let contents: ReactNode;
  if (asPage) contents = <Page src={src} title={title} />;
  else if (isPdf(filename)) contents = sentence(t('htmlPreview.pdf'));
  else if (!start) contents = sentence(t('common.loading'));
  else {
    switch (start.kind) {
      case 'text':
        contents = previewKindForPath(filename) === 'table'
          ? <TableContents text={start.text} cut={start.cut} /> : <TextContents text={start.text} cut={start.cut} />;
        break;
      case 'empty': contents = sentence(t('htmlPreview.empty')); break;
      case 'folder': contents = sentence(t('htmlPreview.folder'), true); break;
      case 'binary': contents = sentence(t('htmlPreview.notText')); break;
      case 'failed': contents = sentence(t('htmlPreview.failed')); break;
      default: contents = page ? <Page src={page} title={title} />
        : sentence(t(start.kind === 'gone' ? 'htmlPreview.gone' : 'htmlPreview.refused'), true);
    }
  }

  return (
    <FullscreenOverlay label={title} onClose={onClose}>
      <div className="file-preview">
        <div className="file-preview-bar">
          <Icon name={start?.kind === 'folder' ? 'folder' : 'file'} size={14} />
          <strong title={path}>{title}</strong>
          {handedOut && (
            <>
              <button className="btn btn-sm btn-ghost" onClick={download} title={asPage ? t('htmlPreview.downloadHtml') : t('htmlPreview.saveFile')}>
                <Icon name="download" size={14} /> {t('common.save')}
              </button>
              <button className="btn btn-sm btn-ghost" onClick={openExternal} title={t('htmlPreview.openInNewTab')}>
                <Icon name="link" size={14} /> {t('common.open')}
              </button>
            </>
          )}
          <button className="btn btn-icon btn-sm" onClick={onClose} title={t('htmlPreview.closeEsc')} aria-label={t('htmlPreview.closeEsc')}>
            <Icon name="close" size={14} />
          </button>
        </div>
        {contents}
      </div>
    </FullscreenOverlay>
  );
}

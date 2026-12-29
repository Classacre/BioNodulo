import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { isTunnelGuest } from '../../auth/identity';
import EditableFile from '../../features/fileEditor/EditableFile';
import { workspaceTarget } from '../../features/fileEditor/targets';
import { useLeave } from '../../features/fileEditor/useLeave';
import { copyText } from '../../features/runs/runDetail';
import { getMcpRuntime } from '../../mcp/runtime';
import { cloudConfigAtom } from '../../state/appAtoms';
import { alertDialog } from '../../state/dialogs';
import ShowInFolderButton from '../layout/runs/ShowInFolderButton';
import Icon from '../ui/Icon';
import { FullscreenOverlay } from '../ui/FullscreenOverlay';
import { readFileStart, startOf, type FileStart } from './fileStart';
import type { HtmlPreviewState } from '../../state/lightboxAtoms';
import '../../i18n/locales/en-surfaces/htmlPreview';
import '../../i18n/locales/en-surfaces/workspace';
import '../../styles/ux/file-preview.css';

interface HtmlPreviewModalProps extends HtmlPreviewState {
  onClose: () => void;
}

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

/** Files are saved and opened by the engine, which cannot hand out these. */
const NOT_HANDED_OUT: ReadonlySet<FileStart['kind']> = new Set(['folder', 'gone', 'refused']);

/**
 * The window that shows a file of a run or of the workspace: a report as the
 * page it is, any other text by its kind (features/fileViewer). What cannot be
 * shown here is said in a sentence, with Download.
 */
export default function HtmlPreviewModal({ src, filename, title = filename, path, page, own, onClose }: HtmlPreviewModalProps) {
  const { t } = useTranslation();
  // The engine sends a file of the workspace for saving, not as a page in the
  // sandbox of its own that a report of a run gets: its text is shown.
  const asPage = isPage(filename) && !own;
  const asPdf = isPdf(filename) && !own;
  const [start, setStart] = useState<FileStart | null>(null);
  const [editing, setEditing] = useState(false);
  const { leave, close } = useLeave(onClose);
  // The workspace belongs to whoever sits at this computer, not to a guest of a shared session.
  const config = useAtomValue(cloudConfigAtom);
  const writes = Boolean(path) && !config?.editorMode && !isTunnelGuest(config) && !getMcpRuntime();
  const saving = own ? own.saving : 'copy';
  const target = useMemo(() => (writes && saving ? workspaceTarget(path!, saving === 'copy' ? 'run' : undefined) : null), [writes, saving, path]);

  useEffect(() => {
    if (asPage || asPdf) return undefined;
    const controller = new AbortController();
    setStart(null);
    void readFileStart(src, controller.signal).then(read => { if (!controller.signal.aborted) setStart(read); });
    return () => controller.abort();
  }, [src, asPage, asPdf]);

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
  else if (asPdf) contents = sentence(t('htmlPreview.pdf'));
  else if (!start) contents = sentence(t('common.loading'));
  else {
    switch (start.kind) {
      case 'text':
        contents = (
          <EditableFile
            key={src} name={filename} text={start.text} cut={start.cut} bytes={start.bytes} target={target} leave={leave}
            onSaved={bytes => setStart(startOf({ bytes, cut: false }))} onEditing={setEditing}
          />
        );
        break;
      case 'empty': contents = sentence(t('htmlPreview.empty')); break;
      case 'folder': contents = sentence(t('htmlPreview.folder'), true); break;
      case 'binary': contents = sentence(t('htmlPreview.notText')); break;
      case 'failed': contents = sentence(t('htmlPreview.failed')); break;
      default: contents = page ? <Page src={page} title={title} />
        : own ? sentence(t(start.kind === 'gone' ? 'htmlPreview.notThere' : 'htmlPreview.notOpened'))
          : sentence(t(start.kind === 'gone' ? 'htmlPreview.gone' : 'htmlPreview.refused'), true);
    }
  }

  return (
    <FullscreenOverlay label={title} onClose={close}>
      <div className="file-preview">
        <div className="file-preview-bar">
          <Icon name={start?.kind === 'folder' ? 'folder' : 'file'} size={14} />
          <strong title={path}>{title}</strong>
          {own?.onImport && !editing && start?.kind === 'text' && !start.cut && (
            <button className="btn btn-sm" onClick={() => { if (own.onImport!(start.text)) onClose(); else void alertDialog(t('workspace.invalidWorkflowJson')); }}>
              {t('workspace.loadAsWorkflow')}
            </button>
          )}
          {handedOut && (
            <button className="btn btn-sm btn-ghost" onClick={download}>
              <Icon name="download" size={14} /> {t('htmlPreview.download')}
            </button>
          )}
          {handedOut && !own && (
            <button className="btn btn-sm btn-ghost" onClick={openExternal} title={t('htmlPreview.openInNewTab')}>
              <Icon name="link" size={14} /> {t('common.open')}
            </button>
          )}
          <button className="btn btn-icon btn-sm" onClick={close} title={t('htmlPreview.closeEsc')} aria-label={t('htmlPreview.closeEsc')}>
            <Icon name="close" size={14} />
          </button>
        </div>
        {contents}
      </div>
    </FullscreenOverlay>
  );
}

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { useAtom, useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { call } from '../../api/website';
import { cloudConfigAtom } from '../../state/appAtoms';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import { cloudPreviewSelectionAtom, type CloudPreviewSelection } from '../../state/cloudPreview';
import { useCloudFilesOwner } from '../../features/cloudRuns/cloudFilesOwner';
import { downloadCloudFile, readCloudFile } from '../../features/cloudRuns/readCloudFile';
import { cloudPreviewScopeAtom, readCloudOutput } from '../../features/cloudRuns/readCloudOutput';
import EditableFile from '../../features/fileEditor/EditableFile';
import { cloudTarget } from '../../features/fileEditor/targets';
import { useLeave } from '../../features/fileEditor/useLeave';
import { CLOUD_PREVIEW_MAX_BYTES, cloudHtmlPreviewFallback, cloudPreviewKind, sandboxedCloudHtml } from '../../utils/cloudPreview';
import { openVerifiedCloudDownload } from '../../utils/cloudOutputDownload';
import { useOwnershipEpoch } from '../../state/ownership';
import Icon from '../ui/Icon';
import { FullscreenOverlay } from '../ui/FullscreenOverlay';
import { startOf } from './fileStart';
import type { RunOutputs } from '@bionodulo/contract';
import '../../i18n/locales/en-surfaces/cloudPreview';
import '../../styles/ux/file-preview.css';

interface Loaded { selection: CloudPreviewSelection; url?: string; page?: string; text?: string; cut?: boolean; bytes?: Uint8Array<ArrayBuffer>; error?: string }

/** A file of the cloud is never changed, so what the window shows stays true. */
const ignored = () => undefined;

/**
 * The window that shows a file of the cloud: a result of a run, read through
 * the website's checked preview, or a file from the list of the team's files.
 */
export default function CloudOutputPreviewModal() {
  const { t } = useTranslation();
  const [selection, setSelection] = useAtom(cloudPreviewSelectionAtom);
  const config = useAtomValue(cloudConfigAtom);
  const teamId = config?.team?.id;
  const hosted = Boolean(config?.editorMode);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const resultScope = useAtomValue(cloudPreviewScopeAtom);
  const { owner, allowed } = useCloudFilesOwner();
  // Results are shown to a member in the team; the list of files has its owner also in the desktop app.
  const scope = selection?.file ? (allowed ? owner : null) : resultScope;
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [downloadError, setDownloadError] = useState<{ selection: CloudPreviewSelection; message: string } | null>(null);
  const shown = selection && (selection.file ?? selection.output);
  const runId = selection?.file ? selection.file.runId : selection?.runId;
  const downloadEpoch = useOwnershipEpoch(JSON.stringify([scope, runId, shown?.key]), config?.user?.id ?? null, invite);
  const currentDownloadOwner = useRef<object | null>(downloadEpoch);
  currentDownloadOwner.current = downloadEpoch;
  const currentSelection = useRef(selection);
  currentSelection.current = selection?.scope === scope ? selection : null;
  useLayoutEffect(() => {
    currentSelection.current = selection?.scope === scope ? selection : null;
    currentDownloadOwner.current = downloadEpoch;
    return () => { currentSelection.current = null; currentDownloadOwner.current = null; };
  }, [downloadEpoch, scope, selection]);
  const active = selection !== null && selection.scope === scope && (Boolean(selection.file) || Boolean(teamId));

  useEffect(() => {
    if (!active || !selection) { setSelection(null); return undefined; }
    const controller = new AbortController();
    let cancelled = false;
    let objectUrl: string | undefined;
    const show = (what: Omit<Loaded, 'selection'>) => { if (!cancelled) setLoaded({ selection, ...what }); };
    setLoaded(null);
    setDownloadError(null);
    const { file } = selection;
    const kind = cloudPreviewKind(file ?? selection.output);
    // What a run left comes through the website, which shows these kinds and no more of a file.
    if (!file || file.source === 'output') {
      const size = (file ?? selection.output).size;
      const error = size > CLOUD_PREVIEW_MAX_BYTES ? t('cloudPreview.outputTooLarge') : kind === null ? t('cloudPreview.kindNotShown') : null;
      if (error) {
        show({ error });
        return () => controller.abort();
      }
    }
    const read = async () => {
      if (!file) return { blob: await readCloudOutput(selection.runId, selection.output, controller.signal, teamId!), cut: false };
      const { bytes, cut } = await readCloudFile(file, { hosted, whole: kind === 'image', signal: controller.signal });
      // An uploaded SVG is a picture only under its own type; in a picture nothing of it runs.
      return { blob: new Blob([bytes], kind === 'image' && /\.svg$/i.test(file.name) ? { type: 'image/svg+xml' } : {}), cut };
    };
    void read().then(async ({ blob, cut }) => {
      if (cancelled) return;
      if (kind === 'image') {
        if (cut) { show({ error: t('cloudPreview.fileTooLarge') }); return; }
        objectUrl = URL.createObjectURL(blob);
        show({ url: objectUrl });
      } else if (kind === 'html') {
        const page = await blob.text();
        const fallback = cloudHtmlPreviewFallback(page);
        show(fallback ? { error: fallback } : { page });
      } else {
        const start = startOf({ bytes: new Uint8Array(await blob.arrayBuffer()), cut });
        show(start.kind === 'text' ? { text: start.text, cut, bytes: start.bytes } : { error: t(start.kind === 'empty' ? 'cloudPreview.empty' : 'cloudPreview.notText') });
      }
    }).catch(error => show({ error: error instanceof Error ? error.message : t('cloudPreview.previewFailed') }));
    return () => { cancelled = true; controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [active, selection, setSelection, t, teamId, hosted]);

  const { leave, close } = useLeave(useCallback(() => setSelection(null), [setSelection]));

  if (!active || !selection || !shown) return null;
  const content = loaded?.selection === selection ? loaded : null;
  const download = async () => {
    setDownloadError(null);
    try {
      if (selection.file) { await downloadCloudFile(selection.file, hosted); return; }
      const { outputs } = await call<RunOutputs>(`/runs/${encodeURIComponent(selection.runId)}/outputs`);
      if (currentSelection.current !== selection || currentDownloadOwner.current !== downloadEpoch) return;
      const output = outputs.find(item => item.key === selection.output.key);
      if (!output?.url) throw new Error(t('cloudPreview.outputUnavailable'));
      if (output.size !== selection.output.size || output.sha256 !== selection.output.sha256) throw new Error(t('cloudPreview.outputChanged'));
      await openVerifiedCloudDownload(output);
    } catch (error) {
      if (currentSelection.current === selection && currentDownloadOwner.current === downloadEpoch) setDownloadError({ selection, message: error instanceof Error ? error.message : t('cloudPreview.downloadUnavailable') });
    }
  };
  let contents: ReactNode;
  if (!content) contents = <div className="file-preview-sentence" role="status"><p>{t('cloudPreview.loading')}</p></div>;
  else if (content.error) contents = <div className="file-preview-sentence" role="alert"><p>{content.error}</p></div>;
  else if (content.url) contents = <div className="file-preview-picture"><img src={content.url} alt={shown.name} /></div>;
  else if (content.page !== undefined) {
    contents = (
      <>
        <p className="file-preview-notice">{t('cloudPreview.htmlNotice')}</p>
        <iframe className="file-preview-page" title={shown.name} sandbox="" referrerPolicy="no-referrer" srcDoc={sandboxedCloudHtml(content.page)} />
      </>
    );
  } else {
    contents = (
      <EditableFile
        key={shown.key} name={shown.name} text={content.text ?? ''} cut={content.cut} bytes={content.bytes} target={allowed ? cloudTarget : null} leave={leave}
        onSaved={ignored}
      />
    );
  }
  return (
    <FullscreenOverlay label={selection.file ? t('cloudPreview.fileLabel', { name: shown.name }) : t('cloudPreview.dialogLabel')} onClose={close}>
      <section className="file-preview">
        <header className="file-preview-bar">
          <Icon name="file" size={14} />
          <strong title={shown.name}>{shown.name}</strong>
          {runId && <span className="file-preview-run">{t('cloudPreview.runLabel', { id: runId.slice(0, 8) })}</span>}
          <button className="btn btn-sm btn-ghost" onClick={() => { void download(); }}><Icon name="download" size={14} /> {t('cloudPreview.download')}</button>
          <button className="btn btn-icon btn-sm" title={t('cloudPreview.close')} aria-label={t('cloudPreview.closeLabel')} onClick={close}><Icon name="close" size={14} /></button>
        </header>
        {downloadError?.selection === selection && <p role="alert" className="file-preview-notice">{downloadError.message}</p>}
        {contents}
      </section>
    </FullscreenOverlay>
  );
}

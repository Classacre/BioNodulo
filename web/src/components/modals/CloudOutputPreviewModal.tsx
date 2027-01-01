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
import { CLOUD_START_MAX_BYTES, pictureAddress, readCloudStart, teamOf, type CloudStart } from '../../features/cloudRuns/readCloudStart';
import EditableFile from '../../features/fileEditor/EditableFile';
import { cloudTarget } from '../../features/fileEditor/targets';
import { useLeave } from '../../features/fileEditor/useLeave';
import { extensionOf } from '../../features/fileViewer/viewerKind';
import { resultKind } from '../../features/runFeedback/resultKind';
import { getMcpRuntime } from '../../mcp/runtime';
import { CLOUD_PREVIEW_MAX_BYTES, cloudHtmlPreviewFallback, cloudPreviewKind, sandboxedCloudHtml } from '../../utils/cloudPreview';
import { openVerifiedCloudDownload } from '../../utils/cloudOutputDownload';
import { useOwnershipEpoch } from '../../state/ownership';
import Icon from '../ui/Icon';
import { FullscreenOverlay } from '../ui/FullscreenOverlay';
import { startOf } from './fileStart';
import type { RunOutputs } from '@bionodulo/contract';
import '../../i18n/locales/en-surfaces/cloudPreview';
import '../../styles/ux/file-preview.css';

interface Loaded {
  selection: CloudPreviewSelection; url?: string; page?: string; text?: string; cut?: boolean; bytes?: Uint8Array<ArrayBuffer>;
  /** The text is not the file as it is: an AI app gets it without the credentials in it. */
  masked?: boolean; error?: string;
}

/** A file of the cloud is never changed, so what the window shows stays true. */
const ignored = () => undefined;

/** The start of a result as the window shows it; an error where it is no text. */
function startShown(start: CloudStart, t: (key: string) => string, inChat: boolean): Omit<Loaded, 'selection'> {
  if (start.kind === 'text') {
    const bytes = new TextEncoder().encode(start.text);
    // Only the file itself can be edited, byte for byte.
    return { text: start.text, cut: start.cut, masked: inChat, ...(!inChat && !start.cut && bytes.length === start.size && { bytes }) };
  }
  const address = start.kind === 'image' ? pictureAddress(start) : null;
  if (address) return { url: address };
  const reason = start.kind === 'none' ? start.reason : 'binary';
  return { error: t(reason === 'empty' ? 'cloudPreview.empty' : reason === 'too_large' ? 'cloudPreview.fileTooLarge' : 'cloudPreview.notText') };
}

/**
 * The window that shows a file of the cloud: a result of a run, read through
 * the website's checked preview, or a file from the list of the team's files.
 * Of a result that is larger than that preview gives, or of another kind, it
 * shows the start, and so for every text and picture in a chat, where no bytes
 * travel.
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
  const active = selection !== null && selection.scope === scope && (Boolean(selection.file) || Boolean(teamId) || !hosted);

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
    // What a run left comes through the website, which gives a small file of these kinds as a whole, and of any other text the start.
    const result = file?.source === 'output' ? file : file ? null : selection.output;
    const resultOf = file ? file.runId : selection.runId;
    if (result) {
      const tooLarge = result.size > CLOUD_PREVIEW_MAX_BYTES;
      const inChat = Boolean(getMcpRuntime());
      // Of a file without an ending only its first bytes say what it is; a BAM is not asked for.
      const noText = resultKind(result.name) === 'none' && extensionOf(result.name) !== '';
      const byStart = resultOf && kind !== 'html' && !noText && (inChat || (kind !== 'image' && (tooLarge || kind === null)));
      const error = noText ? t('cloudPreview.kindNotShown') : tooLarge ? t('cloudPreview.outputTooLarge') : kind === null ? t('cloudPreview.kindNotShown') : null;
      if (byStart) {
        void readCloudStart(resultOf, result.key, CLOUD_START_MAX_BYTES, controller.signal)
          // An older website has no such way.
          .then(start => show(start ? startShown(start, t, inChat) : { error: error ?? t('cloudPreview.previewFailed') }))
          .catch((reason: unknown) => show({ error: reason instanceof Error ? reason.message : t('cloudPreview.previewFailed') }));
        return () => { cancelled = true; controller.abort(); };
      }
      if (error) {
        show({ error });
        return () => controller.abort();
      }
    }
    const read = async () => {
      if (!file) return { blob: await readCloudOutput(selection.runId, selection.output, controller.signal, teamOf(selection.output.key)), cut: false };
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
  }, [active, selection, setSelection, t, hosted]);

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
        key={shown.key} name={shown.name} text={content.text ?? ''} cut={content.cut} bytes={content.bytes} target={allowed && !content.masked ? cloudTarget : null} leave={leave}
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

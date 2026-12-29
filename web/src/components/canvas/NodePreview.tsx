// Inline run-output preview rendered at the bottom of a node body. Images
// render inline (click opens the lightbox), a table shows its first rows and a
// text its first lines (fetched once per run/node, cached), any other page a
// chip that opens it. Only the node's LATEST run may supply a preview (see
// deriveLatestPreviews), so a running or failed rerun cannot be mistaken for
// evidence produced by an earlier successful run; one from before the last
// change to the workflow says so, and so does one that cannot be compared with it.
// The pictures of a cloud run stand in the same frame. A picture has its room
// before it is there, so that the steps below do not move when it comes.
import { memo, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { useTranslation } from 'react-i18next';
import { nodePreviewsAtom } from '../../state/nodePreviews';
import { cloudPreviewSelectionAtom } from '../../state/cloudPreview';
import { htmlPreviewStateAtom } from '../../state/lightboxAtoms';
import {
  cloudResultsAgeAtom, isTooLarge, picturesOf, useCloudPicture, useCloudResults, type CloudResults,
} from '../../features/cloudRuns/cloudPictures';
import { cloudPreviewScopeAtom } from '../../features/cloudRuns/readCloudOutput';
import { useOpenResult } from '../../features/runFeedback/openResult';
import { classifyOutput, fileName, nodeResultAtomFamily, stalePreviewsAtom } from '../../features/runFeedback/runResults';
import { uncheckedPreviewsAtom } from '../../features/runs/previewRecords';
import {
  isHeadPage,
  isRawText,
  previewKindForPath,
  previewUrl,
  samePreview,
  type NodePreviewRef,
} from '../../utils/nodePreview';
import type { CloudPreviewOutput } from '../../utils/cloudPreview';
import { formatBytes } from '../../utils/formatBytes';
import Icon from '../ui/Icon';
import { canvasLowDetailAtom } from './ZoomLod';
import '../../i18n/locales/en-surfaces/canvas';
import '../../i18n/locales/en-surfaces/runFeedback';

type Start = typeof import('./previewStart');

interface PreviewStart {
  src: string;
  /** Null for a page that is not one of the engine's own. */
  head: Awaited<ReturnType<Start['readPreviewStart']>>;
  /** Draws it; missing when it could not be read. */
  View?: Start['PreviewHeadView'];
}

/** The start of the preview's file; null while it is not there. */
function usePreviewStart(src: string, kind: 'table' | 'text' | 'page' | null): PreviewStart | null {
  const [start, setStart] = useState<PreviewStart | null>(null);
  useEffect(() => {
    if (!kind) return undefined;
    let cancelled = false;
    import('./previewStart').then(async ({ readPreviewStart, PreviewHeadView }) => {
      const head = await readPreviewStart(src, kind);
      if (!cancelled) setStart({ src, head, View: PreviewHeadView });
    }).catch(() => { if (!cancelled) setStart({ src, head: null }); });
    return () => { cancelled = true; };
  }, [src, kind]);
  // Another file's rows are not shown under this one's name.
  return start?.src === src ? start : null;
}

interface FrameProps {
  kind: string;
  name: string;
  path: string;
  stale: boolean;
  unchecked: boolean;
  collapsed: boolean;
  onCollapse: (collapsed: boolean) => void;
  onOpen: () => void;
  children: ReactNode;
}

/** The bar with the name, what it says of its age, and what it frames. */
function PreviewFrame({ kind, name, path, stale, unchecked, collapsed, onCollapse, onOpen, children }: FrameProps) {
  const { t } = useTranslation();
  return (
    <div className="bio-node-preview nodrag" data-preview-kind={kind} data-stale={stale || undefined} data-unchecked={unchecked || undefined}>
      <div className="bio-node-preview-bar">
        <button
          type="button"
          className="bio-node-preview-toggle nodrag"
          onClick={() => onCollapse(!collapsed)}
          title={collapsed ? t('canvas.previewExpand') : t('canvas.previewCollapse')}
          aria-expanded={!collapsed}
        >
          <span aria-hidden className={`bio-node-preview-chevron ${collapsed ? 'collapsed' : ''}`}>▾</span>
          <span className="bio-node-preview-name" title={path}>{name}</span>
        </button>
        {stale && <span className="bio-node-preview-stale" title={t('runFeedback.staleTitle')}>{t('runFeedback.staleTag')}</span>}
        {unchecked && <span className="bio-node-preview-stale" title={t('runFeedback.uncheckedTitle')}>{t('runFeedback.uncheckedTag')}</span>}
        <button
          type="button"
          className="bio-node-preview-open nodrag"
          title={t('canvas.previewOpen', { name })}
          aria-label={t('canvas.previewOpen', { name })}
          onClick={onOpen}
        >
          <Icon name="maximize" size={11} />
        </button>
      </div>
      {!collapsed && children}
    </div>
  );
}

/** Which of several pictures stands there: the first, until a person goes on, and again after another run. */
function usePictureAt(count: number, runId: string): [number, (at: number) => void] {
  const [chosen, setChosen] = useState({ runId, at: 0 });
  const at = chosen.runId === runId && chosen.at < count ? chosen.at : 0;
  return [at, next => setChosen({ runId, at: (next + count) % count })];
}

/** "1 of 3" between two arrows, under the pictures of a step that left several. */
function PicturePager({ at, count, onGo }: { at: number; count: number; onGo: (at: number) => void }) {
  const { t } = useTranslation();
  if (count < 2) return null;
  const arrow = (to: number, icon: string, label: string) => (
    <button type="button" className="bio-node-preview-open nodrag" aria-label={label} title={label} onClick={() => onGo(to)}>
      <Icon name={icon} size={12} />
    </button>
  );
  return (
    <div className="bio-node-preview-pager">
      {arrow(at - 1, 'chevronLeft', t('canvas.pictureEarlier'))}
      <span aria-live="polite">{t('canvas.picturePlace', { number: at + 1, count })}</span>
      {arrow(at + 1, 'chevronRight', t('canvas.pictureLater'))}
    </div>
  );
}

/** A sentence in the place of a picture, with what can be done about it. */
function NoPicture({ text, reason, action, onAct }: { text: string; reason?: string; action: string; onAct: () => void }) {
  return (
    <>
      <span className="bio-node-preview-note" title={reason || undefined}>{text}</span>
      <button type="button" className="bio-node-preview-chip nodrag" onClick={onAct}>{action}</button>
    </>
  );
}

/** The picture at `src`, or a line when it is none that can be drawn. Give it a key per picture. */
function Picture({ src, name, onOpen, onAgain }: { src: string; name: string; onOpen: () => void; onAgain?: () => void }) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);
  if (failed) {
    return (
      <NoPicture text={t('canvas.pictureFailed')} action={t('common.retry')}
        onAct={() => { setFailed(false); onAgain?.(); }} />
    );
  }
  return <img className="bio-node-preview-img nodrag" src={src} alt={name} decoding="async" onClick={onOpen} onError={() => setFailed(true)} />;
}

function NodePreviewBody({ preview, stale, unchecked }: { preview: NodePreviewRef; stale: boolean; unchecked: boolean }) {
  const { t } = useTranslation();
  const openResult = useOpenResult();
  const openPage = useSetAtom(htmlPreviewStateAtom);
  const { pictures = [] } = preview;
  const [at, goTo] = usePictureAt(pictures.length, preview.runId);
  const shown = pictures.length ? { ...preview, path: pictures[at] } : preview;
  const kind = previewKindForPath(shown.path);
  // Per-node collapse toggle (component state only — deliberately not
  // persisted). Open by default, except for what the engine shows of any file:
  // the first lines of raw data would make every step twice as tall.
  const [collapsed, setCollapsed] = useState(isRawText(shown.path));
  const headPage = isHeadPage(shown.path);
  const src = previewUrl(shown);
  const start = usePreviewStart(src, kind === 'table' ? 'table' : headPage ? 'page' : isRawText(shown.path) ? 'text' : null);
  const head = start?.head;
  const result = useAtomValue(nodeResultAtomFamily(preview.nodeId));
  // A page the engine made is called after the file it was made from.
  const filename = head?.title || fileName(shown.path);

  const open = () => {
    const outputs = result?.runId === preview.runId ? Object.values(result.outputs ?? {}) : [];
    const source = headPage ? outputs.find(value => classifyOutput(value) === 'path' && fileName(String(value)) === head?.title) : undefined;
    if (source) openResult({ ...shown, path: String(source) }, shown.path);
    else if (headPage) openPage({ src, title: filename, filename: fileName(shown.path), path: shown.path });
    else openResult(shown);
  };

  return (
    <PreviewFrame kind={kind} name={filename} path={shown.path} stale={stale} unchecked={unchecked}
      collapsed={collapsed} onCollapse={setCollapsed} onOpen={open}>
      {kind === 'image' && (
        <>
          <div className="bio-node-preview-picture"><Picture key={src} src={src} name={filename} onOpen={open} /></div>
          <PicturePager at={at} count={pictures.length} onGo={goTo} />
        </>
      )}
      {head && start?.View && <start.View head={head} />}
      {start && !start.View && <div className="bio-node-preview-footer">{t('canvas.previewLoadFailed')}</div>}
      {kind === 'other' && !head && (start ? start.View : !headPage && !isRawText(shown.path)) && (
        <button type="button" className="bio-node-preview-chip nodrag" onClick={open}>
          {t('canvas.previewAvailable')}
        </button>
      )}
    </PreviewFrame>
  );
}

/** Whether the element is on the canvas in sight, or nearly, and large enough to see something on it. */
function useNearSight(ref: { current: HTMLElement | null }): boolean {
  const lowDetail = useAtomValue(canvasLowDetailAtom);
  const [near, setNear] = useState(false);
  useEffect(() => {
    if (!ref.current) return undefined;
    // Without the observer nobody can tell: then all of them come, two at a time.
    if (typeof IntersectionObserver === 'undefined') {
      setNear(true);
      return undefined;
    }
    const observer = new IntersectionObserver(
      entries => setNear(entries[entries.length - 1].isIntersecting),
      { root: ref.current.closest('.react-flow'), rootMargin: '300px' },
    );
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [ref]);
  return near && !lowDetail;
}

function CloudPicture({ runId, output, onOpen }: { runId: string; output: CloudPreviewOutput; onOpen: () => void }) {
  const { t, i18n } = useTranslation();
  const place = useRef<HTMLDivElement>(null);
  const inSight = useNearSight(place);
  const { picture, want, again } = useCloudPicture(runId, output);
  const tooLarge = isTooLarge(output);
  useEffect(() => (inSight && !tooLarge ? want() : undefined), [inSight, tooLarge, want]);
  return (
    <div ref={place} className="bio-node-preview-picture">
      {tooLarge ? (
        <NoPicture text={t('canvas.pictureTooLarge', { size: formatBytes(output.size, t, i18n.language) })} action={t('common.open')} onAct={onOpen} />
      ) : !picture ? <span className="bio-node-preview-note">{t('common.loading')}</span>
        : picture.url ? <Picture src={picture.url} name={fileName(output.name)} onOpen={onOpen} onAgain={again} />
          : <NoPicture text={t('canvas.pictureFailed')} reason={picture.reason} action={t('common.retry')} onAct={again} />}
    </div>
  );
}

function CloudPictures({ nodeId, runId, pictures }: { nodeId: string; runId: string; pictures: CloudPreviewOutput[] }) {
  const scope = useAtomValue(cloudPreviewScopeAtom);
  const openPicture = useSetAtom(cloudPreviewSelectionAtom);
  const stale = useAtomValue(useMemo(() => selectAtom(cloudResultsAgeAtom, age => age.stale.has(nodeId)), [nodeId]));
  const unchecked = useAtomValue(useMemo(() => selectAtom(cloudResultsAgeAtom, age => age.unchecked?.has(nodeId) ?? true), [nodeId]));
  const [collapsed, setCollapsed] = useState(false);
  const [at, goTo] = usePictureAt(pictures.length, runId);
  const output = pictures[at];
  const open = () => { if (scope) openPicture({ runId, output, scope }); };
  return (
    <PreviewFrame kind="image" name={fileName(output.name)} path={output.name} stale={stale} unchecked={unchecked}
      collapsed={collapsed} onCollapse={setCollapsed} onOpen={open}>
      <CloudPicture key={output.key} runId={runId} output={output} onOpen={open} />
      <PicturePager at={at} count={pictures.length} onGo={goTo} />
    </PreviewFrame>
  );
}

function LocalPreview({ nodeId }: { nodeId: string }) {
  const preview = useAtomValue(useMemo(
    () => selectAtom(nodePreviewsAtom, previews => previews[nodeId], samePreview),
    [nodeId],
  ));
  const stale = useAtomValue(useMemo(() => selectAtom(stalePreviewsAtom, nodes => nodes.has(nodeId)), [nodeId]));
  const unchecked = useAtomValue(useMemo(() => selectAtom(uncheckedPreviewsAtom, nodes => nodes.has(nodeId)), [nodeId]));
  if (!preview) return null;
  return <NodePreviewBody preview={preview} stale={stale} unchecked={unchecked && !stale} />;
}

function NodePreview({ nodeId }: { nodeId: string }) {
  const cloud: CloudResults | null = useCloudResults(nodeId);
  const pictures = useMemo(() => picturesOf(cloud), [cloud]);
  return cloud && pictures.length
    ? <CloudPictures nodeId={nodeId} runId={cloud.runId} pictures={pictures} />
    : <LocalPreview nodeId={nodeId} />;
}

export default memo(NodePreview);

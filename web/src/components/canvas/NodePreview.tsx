// Inline run-output preview rendered at the bottom of a node body. Images
// render inline (click opens the lightbox), a table shows its first rows and a
// text its first lines (fetched once per run/node, cached), any other page a
// chip that opens it. Only the node's LATEST run may supply a preview (see
// deriveLatestPreviews), so a running or failed rerun cannot be mistaken for
// evidence produced by an earlier successful run; one from before the last
// change to the workflow says so.
import { memo, useEffect, useMemo, useState } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { useTranslation } from 'react-i18next';
import { nodePreviewsAtom } from '../../state/nodePreviews';
import { cloudNodeOutputsAtom, cloudPreviewSelectionAtom } from '../../state/cloudPreview';
import { cloudConfigAtom } from '../../state/appAtoms';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import { cloudLogStorageKey } from '../../hooks/cloud/useCloudLogStorage';
import { htmlPreviewStateAtom } from '../../state/lightboxAtoms';
import { useOpenResult } from '../../features/runFeedback/openResult';
import { classifyOutput, fileName, nodeResultAtomFamily, stalePreviewsAtom } from '../../features/runFeedback/runResults';
import type { CloudPreviewOutput } from '../../utils/cloudPreview';
import {
  isHeadPage,
  isRawText,
  previewKindForPath,
  previewUrl,
  samePreview,
  type NodePreviewRef,
} from '../../utils/nodePreview';
import Icon from '../ui/Icon';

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

function NodePreviewBody({ preview, stale }: { preview: NodePreviewRef; stale: boolean }) {
  const { t } = useTranslation();
  const openResult = useOpenResult();
  const openPage = useSetAtom(htmlPreviewStateAtom);
  const kind = previewKindForPath(preview.path);
  // Per-node collapse toggle (component state only — deliberately not
  // persisted). Open by default, except for what the engine shows of any file:
  // the first lines of raw data would make every step twice as tall.
  const [collapsed, setCollapsed] = useState(isRawText(preview.path));
  const headPage = isHeadPage(preview.path);
  const src = previewUrl(preview);
  const start = usePreviewStart(src, kind === 'table' ? 'table' : headPage ? 'page' : isRawText(preview.path) ? 'text' : null);
  const head = start?.head;
  const result = useAtomValue(nodeResultAtomFamily(preview.nodeId));
  // A page the engine made is called after the file it was made from.
  const filename = head?.title || fileName(preview.path);

  const open = () => {
    const outputs = result?.runId === preview.runId ? Object.values(result.outputs ?? {}) : [];
    const source = headPage ? outputs.find(value => classifyOutput(value) === 'path' && fileName(String(value)) === head?.title) : undefined;
    if (source) openResult({ ...preview, path: String(source) }, preview.path);
    else if (headPage) openPage({ src, title: filename, filename: fileName(preview.path), path: preview.path });
    else openResult(preview);
  };

  return (
    <div className="bio-node-preview nodrag" data-preview-kind={kind} data-stale={stale || undefined}>
      <div className="bio-node-preview-bar">
        <button
          type="button"
          className="bio-node-preview-toggle nodrag"
          onClick={() => setCollapsed(c => !c)}
          title={collapsed ? t('canvas.previewExpand') : t('canvas.previewCollapse')}
          aria-expanded={!collapsed}
        >
          <span aria-hidden className={`bio-node-preview-chevron ${collapsed ? 'collapsed' : ''}`}>▾</span>
          <span className="bio-node-preview-name" title={preview.path}>{filename}</span>
        </button>
        {stale && <span className="bio-node-preview-stale" title={t('runFeedback.staleTitle')}>{t('runFeedback.staleTag')}</span>}
        <button
          type="button"
          className="bio-node-preview-open nodrag"
          title={t('canvas.previewOpen', { name: filename })}
          aria-label={t('canvas.previewOpen', { name: filename })}
          onClick={open}
        >
          <Icon name="maximize" size={11} />
        </button>
      </div>
      {!collapsed && kind === 'image' && (
        <img className="bio-node-preview-img nodrag" src={src} alt={filename} onClick={open} />
      )}
      {!collapsed && head && start?.View && <start.View head={head} />}
      {!collapsed && start && !start.View && <div className="bio-node-preview-footer">{t('canvas.previewLoadFailed')}</div>}
      {!collapsed && kind === 'other' && !head && (start ? start.View : !headPage && !isRawText(preview.path)) && (
        <button type="button" className="bio-node-preview-chip nodrag" onClick={open}>
          {t('canvas.previewAvailable')}
        </button>
      )}
    </div>
  );
}

type CloudNodeOutputs = { runId: string; outputs: CloudPreviewOutput[] };

// Both maps are republished whole (every run update, every workflow edit),
// with fresh entry objects, so a node compares its own entry by content and
// re-renders only when that changed.
function sameCloudOutputs(a: CloudNodeOutputs | undefined, b: CloudNodeOutputs | undefined): boolean {
  if (a === b) return true;
  if (!a || !b || a.runId !== b.runId || a.outputs.length !== b.outputs.length) return false;
  return a.outputs.every((output, index) => JSON.stringify(output) === JSON.stringify(b.outputs[index]));
}

/** Header-sized picker preserves the template node geometry after cloud runs. */
export function CloudNodePreviewMenu({ nodeId }: { nodeId: string }) {
  const cloud = useAtomValue(useMemo(
    () => selectAtom(cloudNodeOutputsAtom, outputs => outputs[nodeId], sameCloudOutputs),
    [nodeId],
  ));
  const config = useAtomValue(cloudConfigAtom);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const openCloudPreview = useSetAtom(cloudPreviewSelectionAtom);
  const scope = !invite || invite.member ? cloudLogStorageKey(config?.user?.id, config?.team?.id) : null;
  if (!cloud || !scope) return null;
  return <select className="nodrag nopan" value="" aria-label={`Preview verified outputs for ${nodeId}`}
    title={`Verified outputs from run ${cloud.runId.slice(0, 8)}`}
    style={{ flex: '0 0 56px', width: 56, maxWidth: 56, height: 22, fontSize: 10, color: 'var(--text)', background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 4 }}
    onChange={event => {
      const output = cloud.outputs.find(candidate => candidate.key === event.target.value);
      if (output) openCloudPreview({ runId: cloud.runId, output, scope });
    }}>
    <option value="">View…</option>
    {cloud.outputs.map(output => <option key={output.key} value={output.key}>{output.name}</option>)}
  </select>;
}

function NodePreview({ nodeId }: { nodeId: string }) {
  const preview = useAtomValue(useMemo(
    () => selectAtom(nodePreviewsAtom, previews => previews[nodeId], samePreview),
    [nodeId],
  ));
  const stale = useAtomValue(useMemo(() => selectAtom(stalePreviewsAtom, nodes => nodes.has(nodeId)), [nodeId]));
  if (!preview) return null;
  return <NodePreviewBody preview={preview} stale={stale} />;
}

export default memo(NodePreview);

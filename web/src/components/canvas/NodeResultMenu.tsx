// The eye in the header of a step: a list of what the last run left on it, a
// picture first, after a run in the cloud as after one on this computer. Each
// opens where its kind is shown. Loaded with the results of a run
// (NodeResults.tsx), so a step has no eye before the workflow has run.
import { useMemo, useRef, useState, type KeyboardEvent, type SyntheticEvent } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { useTranslation } from 'react-i18next';
import { useCloudResults } from '../../features/cloudRuns/cloudPictures';
import { viewerKind, type ViewerKind } from '../../features/fileViewer/viewerKind';
import { cloudPreviewScopeAtom } from '../../features/cloudRuns/readCloudOutput';
import { useOpenResult } from '../../features/runFeedback/openResult';
import { classifyOutput, fileName, nodeResultAtomFamily, outputText, previewForOutput, samePath } from '../../features/runFeedback/runResults';
import { cloudPreviewSelectionAtom } from '../../state/cloudPreview';
import { nodePreviewsAtom } from '../../state/nodePreviews';
import { runsAtom } from '../../state/runs';
import { formatBytes } from '../../utils/formatBytes';
import { previewKindForPath, samePreview, type NodePreviewRef } from '../../utils/nodePreview';
import Icon, { icons } from '../ui/Icon';
import { Menu, type MenuItem } from '../ui/Menu';
import '../../i18n/locales/en-surfaces/canvas';

interface StepResult {
  key: string;
  /** The file behind the folder of its step; its last part is the name. */
  path: string;
  /** In bytes, where it is known. */
  size?: number;
  open: () => void;
}

const isPicture = ({ path }: StepResult) => previewKindForPath(path) === 'image';

/** The engine's page of the first lines of a file, which is a result itself or was one of an earlier step. */
const isMadeForAnyFile = (path: string) => /[\\/]_head_preview[\\/]/.test(path);

// The sign of JSON, from Lucide like the others. Only this list shows it, so it
// comes with the list and not at the start.
icons.braces = ({ size = 16 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M8 3H7a2 2 0 0 0-2 2v5a2 2 0 0 1-2 2 2 2 0 0 1 2 2v5a2 2 0 0 0 2 2h1" /><path d="M16 21h1a2 2 0 0 0 2-2v-5a2 2 0 0 1 2-2 2 2 0 0 1-2-2V5a2 2 0 0 0-2-2h-1" />
  </svg>
);

const KIND_ICONS: Record<ViewerKind, string> = { table: 'grid', json: 'braces', jsonLines: 'braces', markdown: 'menu', text: 'file' };

function iconOf(path: string): string {
  if (previewKindForPath(path) === 'image') return 'image';
  return /\.html?$/i.test(path) ? 'layout' : KIND_ICONS[viewerKind(path)];
}

/** Results of the same name (a loop, a step that writes folders) are told apart by the folder in front of it. */
function labelsOf(results: StepResult[]): string[] {
  const names = results.map(({ path }) => fileName(path));
  return results.map(({ path }, index) => (
    names.filter(name => name === names[index]).length > 1 ? path.split(/[\\/]/).filter(Boolean).slice(-2).join('/') : names[index]));
}

/** The files the last run on this computer left on the step: its outputs, and a plot or report it shows that is none of them. */
function useLocalResults(nodeId: string): StepResult[] {
  const result = useAtomValue(nodeResultAtomFamily(nodeId));
  const preview = useAtomValue(useMemo(() => selectAtom(nodePreviewsAtom, previews => previews[nodeId], samePreview), [nodeId]));
  const openResult = useOpenResult();
  const outputs = Object.values(result?.outputs ?? {}).filter(value => classifyOutput(value) === 'path').map(outputText);
  // A run of other steps leaves the preview to an earlier run: then that is what the step has.
  const same = preview !== undefined && preview.runId === result?.runId;
  const shown = same || outputs.length === 0 ? [
    ...preview?.pictures ?? [], preview?.path, same ? result?.previewPath : null,
  ].filter((path): path is string => Boolean(path) && !isMadeForAnyFile(path!)) : [];
  const paths: string[] = [];
  for (const path of [...outputs, ...shown]) if (!paths.some(known => samePath(known, path))) paths.push(path);
  const runId = outputs.length ? result?.runId : preview?.runId;
  if (!runId) return [];
  const step: Omit<NodePreviewRef, 'path'> = {
    runId, nodeId, pictures: preview?.pictures, retry: same || !preview ? result?.previewRetry : preview.retry,
  };
  return paths.map(path => ({
    key: path, path, open: () => openResult({ ...step, path }, previewForOutput(path, result?.previewPath ?? null, outputs)),
  }));
}

function useStepResults(nodeId: string): { runId?: string; results: StepResult[] } {
  const cloud = useCloudResults(nodeId);
  const scope = useAtomValue(cloudPreviewScopeAtom);
  const openCloudResult = useSetAtom(cloudPreviewSelectionAtom);
  const local = useLocalResults(nodeId);
  if (!cloud || !scope) return { results: local };
  return {
    results: cloud.outputs.map(output => ({
      key: output.key, path: output.key, size: output.size, open: () => openCloudResult({ runId: cloud.runId, output, scope }),
    })),
  };
}

/** The open list; only it reads the sizes, which are in the records of the runs. */
function ResultList({ results, label, anchorRef, onClose }: {
  results: StepResult[];
  label: string;
  anchorRef: { current: HTMLButtonElement | null };
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const sizes = useAtomValue(runsAtom).flatMap(run => Object.entries(run.file_sizes ?? {}));
  const sorted = [...results.filter(isPicture), ...results.filter(result => !isPicture(result))];
  const labels = labelsOf(sorted);
  const items = sorted.map(({ key, path, size, open }, index): MenuItem => {
    // What the record gives for a folder is not the size of what is in it.
    const bytes = size ?? (/\.\w+$/.test(path) ? sizes.find(([known]) => samePath(known, path))?.[1] : undefined);
    return {
      key, label: labels[index], icon: iconOf(path), onClick: open,
      hint: bytes === undefined ? undefined : formatBytes(bytes, t, i18n.language),
    };
  });
  return <Menu className="bio-results-menu" items={items} label={label} anchorRef={anchorRef} onClose={onClose} />;
}

// The list is drawn over the page but sits inside the step in the React tree,
// where its clicks and keys would select the step or move it. They end here.
const stop = (event: SyntheticEvent) => event.stopPropagation();

/** The keys that select or move a step. The eye keeps these; every other key on it is a shortcut of the editor. */
const STEP_KEYS = new Set(['Enter', ' ', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight']);

export default function NodeResultMenu({ nodeId, title }: { nodeId: string; title: string }) {
  const { t } = useTranslation();
  const { results } = useStepResults(nodeId);
  const [open, setOpen] = useState(false);
  const anchorRef = useRef<HTMLButtonElement>(null);
  if (results.length === 0) return null;
  const label = t('canvas.resultsOf', { node: title });
  const onKeyDown = (event: KeyboardEvent) => {
    const onEye = event.target === anchorRef.current;
    if (onEye && (event.ctrlKey || event.metaKey || event.altKey || !STEP_KEYS.has(event.key))) return;
    event.stopPropagation();
    if (!onEye || event.key !== 'ArrowDown') return;
    event.preventDefault();
    setOpen(true);
  };
  return (
    <span className="bio-node-eye-place" onClick={stop} onDoubleClick={stop} onMouseDown={stop} onPointerDown={stop} onContextMenu={stop} onKeyDown={onKeyDown}>
      <button
        ref={anchorRef}
        type="button"
        className="bio-node-eye nodrag nopan"
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        title={label}
        onClick={() => setOpen(now => !now)}
      >
        <Icon name="eye" size={12} />
        <Icon name="chevronDown" size={9} />
      </button>
      {open && <ResultList results={results} label={label} anchorRef={anchorRef} onClose={() => setOpen(false)} />}
    </span>
  );
}

// The eye in the header of a step: a list of what the last run left on it, in
// the order in which the step shows it, after a run in the cloud as after one
// on this computer. Each opens where its kind is shown. Loaded with the results
// of a run (NodeResults.tsx), so a step has no eye before the workflow has run.
import { useRef, useState, type KeyboardEvent, type ReactNode, type SyntheticEvent } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { viewerKind, type ViewerKind } from '../../features/fileViewer/viewerKind';
import type { ResultKind } from '../../features/runFeedback/resultKind';
import { samePath } from '../../features/runFeedback/runResults';
import { labelsOf, useStepResults, type StepResult } from '../../features/runFeedback/stepResults';
import { runsAtom } from '../../state/runs';
import { formatBytes } from '../../utils/formatBytes';
import Icon, { icons } from '../ui/Icon';
import { Menu, type MenuItem } from '../ui/Menu';
import '../../i18n/locales/en-surfaces/canvas';

// The sign of JSON, from Lucide like the others. Only this list shows it, so it
// comes with the list and not at the start.
icons.braces = ({ size = 16 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M8 3H7a2 2 0 0 0-2 2v5a2 2 0 0 1-2 2 2 2 0 0 1 2 2v5a2 2 0 0 0 2 2h1" /><path d="M16 21h1a2 2 0 0 0 2-2v-5a2 2 0 0 1 2-2 2 2 0 0 1-2-2V5a2 2 0 0 0-2-2h-1" />
  </svg>
);

const KIND_ICONS: Record<ViewerKind, string> = { table: 'grid', json: 'braces', jsonLines: 'braces', markdown: 'menu', text: 'file' };

function iconOf({ path, kind }: { path: string; kind: ResultKind }): string {
  if (kind === 'image') return 'image';
  return /\.html?$/i.test(path) ? 'layout' : KIND_ICONS[viewerKind(path)];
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
  const labels = labelsOf(results);
  const items = results.map((result, index): MenuItem => {
    const { key, path, size, open } = result;
    // What the record gives for a folder is not the size of what is in it.
    const bytes = size ?? (/\.\w+$/.test(path) ? sizes.find(([known]) => samePath(known, path))?.[1] : undefined);
    return {
      key, label: labels[index], icon: iconOf(result), onClick: () => open(),
      hint: bytes === undefined ? undefined : formatBytes(bytes, t, i18n.language),
    };
  });
  return <Menu className="bio-results-menu" items={items} label={label} anchorRef={anchorRef} onClose={onClose} />;
}

// The list is drawn over the page but sits inside the step in the React tree,
// where its clicks and keys would select the step or move it. They end here.
const stop = (event: SyntheticEvent) => event.stopPropagation();

/** The keys that select or move a step. The button keeps these; every other key on it is a shortcut of the editor. */
const STEP_KEYS = new Set(['Enter', ' ', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight']);

/** A button that opens the list: the eye, and "+2 more" under the names of the files. */
export function ResultListButton({ results, label, className, children }: {
  results: StepResult[];
  label: string;
  className: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const anchorRef = useRef<HTMLButtonElement>(null);
  const onKeyDown = (event: KeyboardEvent) => {
    const onButton = event.target === anchorRef.current;
    if (onButton && (event.ctrlKey || event.metaKey || event.altKey || !STEP_KEYS.has(event.key))) return;
    event.stopPropagation();
    if (!onButton || event.key !== 'ArrowDown') return;
    event.preventDefault();
    setOpen(true);
  };
  return (
    <span className="bio-node-eye-place" onClick={stop} onDoubleClick={stop} onMouseDown={stop} onPointerDown={stop} onContextMenu={stop} onKeyDown={onKeyDown}>
      <button
        ref={anchorRef}
        type="button"
        className={`${className} nodrag nopan`}
        aria-label={typeof children === 'string' ? undefined : label}
        aria-haspopup="menu"
        aria-expanded={open}
        title={label}
        onClick={() => setOpen(now => !now)}
      >
        {children}
      </button>
      {open && <ResultList results={results} label={label} anchorRef={anchorRef} onClose={() => setOpen(false)} />}
    </span>
  );
}

export default function NodeResultMenu({ nodeId, title }: { nodeId: string; title: string }) {
  const { t } = useTranslation();
  const results = useStepResults(nodeId)?.results.filter(({ standIn }) => !standIn) ?? [];
  if (results.length === 0) return null;
  return (
    <ResultListButton results={results} label={t('canvas.resultsOf', { node: title })} className="bio-node-eye">
      <Icon name="eye" size={12} />
      <Icon name="chevronDown" size={9} />
    </ResultListButton>
  );
}

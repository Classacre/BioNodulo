// Per-node log viewer: a floating, scrollable panel beside the node it belongs
// to, opened from the node's right-click menu or its "View log" button.
//
// The console shows every line for the whole workflow, which is the wrong grain
// when you are looking at one node that failed. This filters to that node, shows
// the newest run's lines (older runs stay behind a disclosure, never mixed in)
// and sits next to the node, so the node itself stays in view.

import { useEffect, useMemo, useRef } from 'react';
import { useAtomValue } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { useTranslation } from 'react-i18next';
import { logIndexAtom } from '../../state/logs';
import { nodeResultAtomFamily, outputText } from '../../features/runFeedback/runResults';
import Icon from '../ui/Icon';
import type { LogEntry } from '../../types';
import { formatClock } from '../../utils/runTime';
import { shortRunId } from '../../utils/runDisplay';

const NO_LINES: LogEntry[] = [];

// The index rebuilds every list on each buffer write; a list counts as
// unchanged when its length and both ends are the same entries, so lines of
// other nodes do not re-render the popover.
function sameLines(a: LogEntry[], b: LogEntry[]): boolean {
  return a.length === b.length && a[0] === b[0] && a[a.length - 1] === b[b.length - 1];
}

interface RunLines {
  runId: string;
  lines: LogEntry[];
  latest: number;
  order: number;
}

/**
 * A node's lines grouped by run, newest run first. Runs are ordered by their
 * latest line's time, not by arrival: history loaded at startup arrives after
 * live lines and newest run first. Arrival breaks ties.
 */
export function groupLinesByRun(lines: readonly LogEntry[]): RunLines[] {
  const groups = new Map<string, RunLines>();
  for (const line of lines) {
    const runId = line.run_id || '';
    const parsed = Date.parse(line.timestamp);
    const time = Number.isFinite(parsed) ? parsed : Number.NEGATIVE_INFINITY;
    const group = groups.get(runId);
    if (group) {
      group.lines.push(line);
      group.latest = Math.max(group.latest, time);
    } else {
      groups.set(runId, { runId, lines: [line], latest: time, order: groups.size });
    }
  }
  return [...groups.values()].sort((a, b) => {
    if (a.latest === b.latest) return b.order - a.order;
    return b.latest > a.latest ? 1 : -1;
  });
}

/** Where the node is on screen, in viewport pixels. */
export interface PopoverAnchor {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export interface NodeLogsPopoverProps {
  nodeId: string;
  /** Node title for the header; falls back to the id. */
  title?: string;
  /** The node's box on screen; the panel opens beside it. */
  anchor: PopoverAnchor;
  onClose: () => void;
}

/** Panel size, also used to keep it inside the viewport. */
const WIDTH = 460;
const MAX_HEIGHT = 320;
const MARGIN = 12;
const GAP = 10;

/**
 * Right of the node, or left of it when the right side has no room; inside the
 * viewport either way. Only a window narrower than node plus panel overlaps.
 */
export function popoverPosition(anchor: PopoverAnchor, viewport: { width: number; height: number }): { left: number; top: number } {
  const maxLeft = Math.max(MARGIN, viewport.width - WIDTH - MARGIN);
  let left: number;
  if (anchor.right + GAP + WIDTH <= viewport.width - MARGIN) left = anchor.right + GAP;
  else if (anchor.left - GAP - WIDTH >= MARGIN) left = anchor.left - GAP - WIDTH;
  else left = Math.min(Math.max(MARGIN, anchor.right + GAP), maxLeft);
  const top = Math.min(Math.max(MARGIN, anchor.top), Math.max(MARGIN, viewport.height - MAX_HEIGHT - MARGIN));
  return { left, top };
}

function LogLines({ lines, locale }: { lines: LogEntry[]; locale: string }) {
  return (
    <>
      {lines.map((entry, index) => (
        <div key={`${entry.timestamp}-${index}`} className={`node-logs-popover-line is-${entry.level}`}>
          <span className="node-logs-popover-time">{formatClock(entry.timestamp, locale)}</span>
          <span className="node-logs-popover-message">{entry.message}</span>
        </div>
      ))}
    </>
  );
}

export default function NodeLogsPopover({
  nodeId,
  title,
  anchor,
  onClose,
}: NodeLogsPopoverProps) {
  const { t, i18n } = useTranslation();
  const nodeLinesAtom = useMemo(
    () => selectAtom(logIndexAtom, index => index.byNode.get(nodeId) ?? NO_LINES, sameLines),
    [nodeId],
  );
  const nodeLogs = useAtomValue(nodeLinesAtom);
  const result = useAtomValue(nodeResultAtomFamily(nodeId));
  const [newest, ...earlier] = useMemo(() => groupLinesByRun(nodeLogs), [nodeLogs]);
  const newestLines = newest?.lines ?? NO_LINES;
  const bodyRef = useRef<HTMLDivElement>(null);

  // Follow the tail: a running node appends, and the interesting line is the
  // newest one. Scrolling up to read history still works -- this only fires
  // when a new line arrives.
  const newestLine = newestLines[newestLines.length - 1];
  useEffect(() => {
    const body = bodyRef.current;
    if (body) body.scrollTop = body.scrollHeight;
  }, [newestLine]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const { left, top } = popoverPosition(anchor, { width: window.innerWidth, height: window.innerHeight });
  const outputs = result?.outputs ? Object.entries(result.outputs) : [];

  return (
    <div
      className="node-logs-popover"
      style={{ left, top, width: WIDTH, maxHeight: MAX_HEIGHT }}
      role="dialog"
      aria-label={t('canvas.nodeLogs.title')}
      onMouseDown={event => event.stopPropagation()}
    >
      <header className="node-logs-popover-header">
        <span className="node-logs-popover-title">
          {title || nodeId}
        </span>
        <span className="node-logs-popover-count">
          {t('canvas.nodeLogs.count', { count: newestLines.length })}
        </span>
        <button
          type="button"
          className="btn btn-icon btn-sm"
          onClick={onClose}
          aria-label={t('common.close')}
          title={t('common.close')}
        >
          <Icon name="close" size={12} />
        </button>
      </header>

      <div className="node-logs-popover-body" ref={bodyRef}>
        {outputs.length > 0 && (
          <dl className="node-logs-popover-outputs" aria-label={t('canvas.nodeLogs.outputs')}>
            {outputs.map(([name, value]) => (
              <div key={name} className="node-logs-popover-output">
                <dt>{name}</dt>
                <dd>{outputText(value)}</dd>
              </div>
            ))}
          </dl>
        )}
        {nodeLogs.length === 0 ? (
          <p className="node-logs-popover-empty">
            {t('canvas.nodeLogs.empty')}
          </p>
        ) : (
          <>
            <LogLines lines={newestLines} locale={i18n.language} />
            {earlier.length > 0 && (
              <details className="node-logs-popover-earlier">
                <summary>{t('canvas.nodeLogs.earlierRuns', { count: earlier.length })}</summary>
                {earlier.map(group => (
                  <section key={group.runId} className="node-logs-popover-run">
                    <h4 className="node-logs-popover-run-title" title={group.runId}>
                      {shortRunId(group.runId)} · {formatClock(group.lines[0]?.timestamp, i18n.language)}
                    </h4>
                    <LogLines lines={group.lines} locale={i18n.language} />
                  </section>
                ))}
              </details>
            )}
          </>
        )}
      </div>
    </div>
  );
}

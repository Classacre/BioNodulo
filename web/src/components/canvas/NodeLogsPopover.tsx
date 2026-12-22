// Per-node log viewer: a floating, scrollable panel beside the node it belongs
// to, opened from the node's right-click menu or its "View log" button.
//
// The console shows every line for the whole workflow, which is the wrong grain
// when you are looking at one node that failed. This filters to that node, shows
// the newest run's lines (older runs stay behind a disclosure, never mixed in)
// and sits next to the node, so the node itself stays in view.

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useAtomValue } from 'jotai';
import { useStore } from '@xyflow/react';
import { selectAtom } from 'jotai/utils';
import { useTranslation } from 'react-i18next';
import { logIndexAtom } from '../../state/logs';
import { foreignRunIdsAtom } from '../../state/runs';
import { nodeResultAtomFamily, outputText } from '../../features/runFeedback/runResults';
import { ensureRunLog } from '../../features/runs/runLogs';
import Icon from '../ui/Icon';
import type { LogEntry } from '../../types';
import { formatClock } from '../../utils/runTime';
import { shortRunId } from '../../utils/runDisplay';
import { popoverPosition, type PopoverAnchor } from './popoverPlacement';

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

export interface NodeLogsPopoverProps {
  nodeId: string;
  /** Node title for the header; falls back to the id. */
  title?: string;
  /** The node's box on screen; the panel opens beside it. */
  anchor: PopoverAnchor;
  /** The part of the screen the panel may use; the whole window when absent. */
  area?: PopoverAnchor;
  onClose: () => void;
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
  area,
  onClose,
}: NodeLogsPopoverProps) {
  const { t, i18n } = useTranslation();
  const nodeLinesAtom = useMemo(
    () => selectAtom(logIndexAtom, index => index.byNode.get(nodeId) ?? NO_LINES, sameLines),
    [nodeId],
  );
  const nodeLogs = useAtomValue(nodeLinesAtom);
  const result = useAtomValue(nodeResultAtomFamily(nodeId));
  // Another open workflow can reuse this node id; its runs' lines are not this node's.
  const foreignRuns = useAtomValue(foreignRunIdsAtom);
  const [newest, ...earlier] = useMemo(
    () => groupLinesByRun(nodeLogs).filter(group => !foreignRuns.has(group.runId)),
    [nodeLogs, foreignRuns],
  );
  const newestLines = newest?.lines ?? NO_LINES;
  // The run may be from before the page was loaded, when only the newest run's log is read.
  const shownRunId = result?.runId;
  useEffect(() => {
    if (shownRunId) ensureRunLog(shownRunId);
  }, [shownRunId]);
  const bodyRef = useRef<HTMLDivElement>(null);

  // Follow the tail: a running node appends, and the interesting line is the
  // newest one. Scrolling up to read history still works -- this only fires
  // when a new line arrives.
  const newestLine = newestLines[newestLines.length - 1];
  useEffect(() => {
    const body = bodyRef.current;
    if (body) body.scrollTop = body.scrollHeight;
  }, [newestLine]);

  const placement = popoverPosition(anchor, area ?? { left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight });
  const outputs = result?.outputs ? Object.entries(result.outputs) : [];

  // Not marked as an overlay: it is not modal, so the editor's shortcuts keep
  // working while it is open. Escape closes it through canvas.exitSubgraph,
  // which closes an open log before it leaves a subgraph.
  return (
    <div
      className="node-logs-popover"
      style={placement}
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

function sameBox(a: PopoverAnchor | undefined, b: PopoverAnchor): boolean {
  return a !== undefined && a.left === b.left && a.top === b.top && a.right === b.right && a.bottom === b.bottom;
}

function boxOf(rect: DOMRect): PopoverAnchor {
  return { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom };
}

/**
 * The canvas minus the side panels docked over it, so the popover is not
 * hidden under the runs drawer or the library.
 */
function freeCanvasArea(canvas: HTMLElement): PopoverAnchor {
  const host = canvas.closest<HTMLElement>('.workflow-canvas-host');
  if (!host) return { left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight };
  const style = getComputedStyle(host);
  const inset = (name: string) => {
    const value = parseFloat(style.getPropertyValue(name));
    return Number.isFinite(value) && value > 0 ? value : 0;
  };
  const box = boxOf(host.getBoundingClientRect());
  return { ...box, left: box.left + inset('--left-panel-inset'), right: box.right - inset('--right-panel-inset') };
}

/** Where a node is on the screen and the part of the canvas a popover beside it may use. */
export interface NodeScreenBox {
  anchor: PopoverAnchor;
  area: PopoverAnchor;
}

/**
 * The box of node `nodeId` on the screen, for a popover beside it. It comes
 * from React Flow's store, not from the page: on a large level React Flow
 * unmounts the nodes that leave the view, and a popover stays open beside its
 * node while that node is merely off screen. It follows the view as it pans or
 * zooms and the node as it moves or changes size (a result block appearing
 * under a finished node); `onGone` is called when the node is no longer on
 * this canvas. Absolute positions, so a node inside a frame is found too.
 */
export function useNodeScreenBox(nodeId: string, onGone: () => void): NodeScreenBox | null {
  const transform = useStore(state => state.transform);
  const canvas = useStore(state => state.domNode);
  const position = useStore(state => state.nodeLookup.get(nodeId)?.internals.positionAbsolute);
  // A string, so the selector result only changes when the size does.
  const size = useStore(state => {
    const measured = state.nodeLookup.get(nodeId)?.measured;
    return measured ? `${measured.width ?? 0}x${measured.height ?? 0}` : '';
  });
  const [box, setBox] = useState<NodeScreenBox | null>(null);
  useLayoutEffect(() => {
    if (!position) {
      onGone();
      return;
    }
    if (!canvas) return;
    const [x, y, zoom] = transform;
    const [width, height] = size.split('x').map(Number);
    const origin = canvas.getBoundingClientRect();
    const left = origin.left + x + position.x * zoom;
    const top = origin.top + y + position.y * zoom;
    const anchor = { left, top, right: left + (width || 0) * zoom, bottom: top + (height || 0) * zoom };
    const area = freeCanvasArea(canvas);
    setBox(previous => (sameBox(previous?.anchor, anchor) && sameBox(previous?.area, area) ? previous : { anchor, area }));
  }, [nodeId, onGone, canvas, transform, position, size]);
  return box;
}

/** The log popover beside a node on the canvas; it closes when the node is no longer on this canvas. */
export function AnchoredNodeLogsPopover({ nodeId, title, onClose }: Omit<NodeLogsPopoverProps, 'anchor' | 'area'>) {
  const box = useNodeScreenBox(nodeId, onClose);
  return box
    ? <NodeLogsPopover nodeId={nodeId} title={title} anchor={box.anchor} area={box.area} onClose={onClose} />
    : null;
}

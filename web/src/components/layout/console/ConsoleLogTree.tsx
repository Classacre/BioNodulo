import { memo, useCallback, useEffect, useMemo, useState } from 'react';
import type { TFunction } from 'i18next';
import i18n from '../../../i18n';
import Icon from '../../ui/Icon';
import { copyText } from '../../../features/runs/runDetail';
import { loadRunLog, type StoredLogState } from '../../../features/runs/runLogs';
import type { NodeLogGroup, RunLogGroup } from '../../../state/logs';
import type { LogEntry, NodeStatus, ObjectInfo, RunRecord } from '../../../types';
import {
  nodeTitle, runDisplayStatus, runDurationMs, runStartTime, runStatusIcon, runStatusLabel, runTitle, type NodeNaming,
} from '../../../utils/runDisplay';
import { formatClock, formatDuration } from '../../../utils/runTime';
import '../../../i18n/locales/en-surfaces/console';

/** Newest lines shown for an open node before "Show earlier lines". */
const LOG_RENDER_CAP = 250;
/** Lines added per "Show earlier lines" click. */
const LOG_RENDER_STEP = 1000;
/** Lines shown across all open nodes before earlier lines need a click. */
const LOG_RENDER_BUDGET = 2000;

// Pixi installs start from the Issues panel; their output stays open so an
// error does not hide behind a collapsed group while it streams.
const PIXI_INSTALL_RUN = 'install-pixi';
const PIXI_INSTALL_NODE = `${PIXI_INSTALL_RUN}:host`;

// Log groups that belong to the app itself, not to a node of the workflow.
const NON_NODE_GROUPS: ReadonlySet<string> = new Set(['queue', 'engine', 'unknown']);

/** The nodes of the workflow a run group has lines for: the queue and engine steps are not nodes. */
export function workflowNodeCount(run: RunLogGroup): number {
  return run.nodes.filter(node => !NON_NODE_GROUPS.has(node.nodeId)).length;
}

function logFallbackLabel(t: TFunction, value: string): string {
  return value === 'unknown' ? t('console.unknownLogLabel') : value;
}

/**
 * The user's own expand and collapse choices. Groups nobody touched follow the
 * defaults: a node is open while it runs and when it failed.
 */
export interface LogTreeState {
  runChoices: ReadonlyMap<string, boolean>;
  nodeChoices: ReadonlyMap<string, boolean>;
  /** Extra lines the user asked to see, per `${runId}:${nodeId}`. */
  nodeExtra: ReadonlyMap<string, number>;
  setRunOpen: (runId: string, open: boolean) => void;
  setAllRunsOpen: (runIds: string[], open: boolean) => void;
  setNodeOpen: (key: string, open: boolean) => void;
  showEarlier: (key: string) => void;
}

export function useLogTreeState(): LogTreeState {
  const [runChoices, setRunChoices] = useState<ReadonlyMap<string, boolean>>(() => new Map());
  const [nodeChoices, setNodeChoices] = useState<ReadonlyMap<string, boolean>>(() => new Map());
  const [nodeExtra, setNodeExtra] = useState<ReadonlyMap<string, number>>(() => new Map());
  const setRunOpen = useCallback((runId: string, open: boolean) => {
    setRunChoices(previous => new Map(previous).set(runId, open));
  }, []);
  const setAllRunsOpen = useCallback((runIds: string[], open: boolean) => {
    setRunChoices(new Map(runIds.map(runId => [runId, open])));
  }, []);
  const setNodeOpen = useCallback((key: string, open: boolean) => {
    setNodeChoices(previous => new Map(previous).set(key, open));
  }, []);
  const showEarlier = useCallback((key: string) => {
    setNodeExtra(previous => new Map(previous).set(key, (previous.get(key) ?? 0) + LOG_RENDER_STEP));
  }, []);
  return useMemo(
    () => ({ runChoices, nodeChoices, nodeExtra, setRunOpen, setAllRunsOpen, setNodeOpen, showEarlier }),
    [runChoices, nodeChoices, nodeExtra, setRunOpen, setAllRunsOpen, setNodeOpen, showEarlier],
  );
}

/** The buffer's run groups, and an empty one for each run whose stored log is read when its group is opened. */
export function withStoredLogs(groups: readonly RunLogGroup[], storedRunIds: readonly string[]): RunLogGroup[] {
  const buffered = new Set(groups.map(group => group.runId));
  return [...groups, ...storedRunIds.filter(runId => !buffered.has(runId)).map(runId => ({ runId, lineCount: 0, nodes: [] }))];
}

/** What an open group says about its run's stored log while none of its lines are there. */
const STORED_LOG_NOTES: Partial<Record<StoredLogState, string>> = {
  loading: 'console.storedLogLoading', none: 'console.storedLogNone', failed: 'console.storedLogFailed',
};

/** The newest run is open unless the user closed it; the others are closed unless the user opened them. */
function runOpen(state: LogTreeState, runId: string, newestRunId: string | undefined): boolean {
  return state.runChoices.get(runId) ?? (runId === newestRunId || runId === PIXI_INSTALL_RUN);
}

function parsedTime(value: string | undefined): number | null {
  const parsed = Date.parse(value ?? '');
  return Number.isFinite(parsed) ? parsed : null;
}

/**
 * Run groups newest first: by the run's start (or end) time, else by the
 * time of the group's latest line. Lines arrive in no useful order: history
 * fetched at start lands after live lines. Of two groups with the same time,
 * the one whose lines came later goes first.
 */
export function orderRunGroups(groups: readonly RunLogGroup[], runs: readonly RunRecord[]): RunLogGroup[] {
  const records = new Map(runs.map(run => [run.run_id, run]));
  const keyed = groups.map((group, arrival) => {
    const record = records.get(group.runId);
    let time = record ? parsedTime(runStartTime(record) ?? undefined) : null;
    if (time === null) {
      for (const node of group.nodes) {
        for (const line of node.lines) {
          const lineTime = parsedTime(line.entry.timestamp);
          if (lineTime !== null && (time === null || lineTime > time)) time = lineTime;
        }
      }
    }
    return { group, arrival, time: time ?? Number.NEGATIVE_INFINITY };
  });
  keyed.sort((a, b) => (a.time === b.time ? b.arrival - a.arrival : b.time > a.time ? 1 : -1));
  return keyed.map(entry => entry.group);
}

/** The newest run group: it opens by itself, and the console follows it. */
export function newestRunGroupId(groups: readonly RunLogGroup[], runs: readonly RunRecord[]): string | undefined {
  return orderRunGroups(groups, runs)[0]?.runId;
}

function nodeOpen(state: LogTreeState, key: string, node: NodeLogGroup, status: NodeStatus['status'] | undefined): boolean {
  const choice = state.nodeChoices.get(key);
  if (choice !== undefined) return choice;
  if (key === PIXI_INSTALL_NODE) return true;
  if (status) return status === 'running' || status === 'pending' || status === 'error';
  // No run status (install jobs, engine and queue lines): judge by the lines.
  return !node.finished || node.failed;
}

const LogLine = memo(function LogLine({ entry, detail, nodeLabel, t }: {
  entry: LogEntry;
  detail?: string;
  nodeLabel: string;
  t: TFunction;
}) {
  const [expanded, setExpanded] = useState(false);
  const level = entry.level || 'info';
  const timestamp = typeof entry.timestamp === 'string' ? entry.timestamp : '';
  const rawNodeId = typeof entry.node_id === 'string' ? entry.node_id : 'unknown';
  const message = typeof entry.message === 'string' ? entry.message : '';
  const hasDetail = typeof detail === 'string' && detail.length > 0;

  return (
    <div className={`console-log-line ${level}`}>
      <div className="console-log-main">
        <span className="console-log-ts">[{formatClock(timestamp, i18n.language)}]</span>
        {/* The friendly title is shown; the raw id stays in the tooltip for debugging. */}
        <span className="console-log-node" title={rawNodeId !== nodeLabel ? rawNodeId : undefined}>[{nodeLabel}]</span>
        <span className="console-log-msg">{message}</span>
        {hasDetail && (
          <button
            className="console-log-toggle"
            onClick={() => setExpanded(v => !v)}
            title={expanded ? t('console.hideDetails') : t('console.showDetails')}
          >
            <Icon name={expanded ? 'chevronUp' : 'chevronDown'} size={10} />
          </button>
        )}
      </div>
      {expanded && hasDetail && (
        <pre className="console-log-detail">{detail}</pre>
      )}
    </div>
  );
});

interface ConsoleLogTreeProps {
  /** The run groups to show, in any order (withStoredLogs). */
  groups: readonly RunLogGroup[];
  solverCount: number;
  /** How much of each run's stored log is in the buffer. */
  storedLogs: ReadonlyMap<string, StoredLogState>;
  runs: RunRecord[];
  state: LogTreeState;
  showVerbose: boolean;
  /** Node titles and types of the open tabs; lines show a node's name instead of its id. */
  nodeNames?: ReadonlyMap<string, NodeNaming>;
  objectInfo?: ObjectInfo;
  /** The run whose output folder the console header shows. */
  selectedRunId?: string;
  onSelectRun?: (runId: string) => void;
  t: TFunction;
}

export default function ConsoleLogTree({
  groups, solverCount, storedLogs, runs, state, showVerbose, nodeNames, objectInfo, selectedRunId, onSelectRun, t,
}: ConsoleLogTreeProps) {
  const records = useMemo(() => new Map(runs.map(run => [run.run_id, run])), [runs]);
  const statusByRun = useMemo(() => new Map(runs.map(run => [
    run.run_id,
    new Map((run.node_statuses ?? []).map(node => [node.node_id, node])),
  ])), [runs]);
  const ordered = useMemo(() => orderRunGroups(groups, runs), [groups, runs]);
  const newestRunId = ordered[0]?.runId;

  // An open group without lines is a run from before the page was loaded: its log is read now.
  useEffect(() => {
    for (const run of ordered) {
      if (run.lineCount === 0 && !storedLogs.has(run.runId) && runOpen(state, run.runId, newestRunId)) void loadRunLog(run.runId);
    }
  }, [ordered, newestRunId, state, storedLogs]);
  const locale = i18n.language;

  // Share one line budget across the open nodes, newest groups first: the
  // console follows the bottom, and a run with many nodes must not mount tens
  // of thousands of lines.
  const allowance = useMemo(() => {
    const lines = new Map<string, number>();
    let remaining = LOG_RENDER_BUDGET;
    for (const run of ordered) {
      if (!runOpen(state, run.runId, newestRunId)) continue;
      const statuses = statusByRun.get(run.runId);
      // Within a run the latest nodes come last; they get their share first.
      for (let i = run.nodes.length - 1; i >= 0; i -= 1) {
        const node = run.nodes[i];
        const key = `${run.runId}:${node.nodeId}`;
        if (!nodeOpen(state, key, node, statuses?.get(node.nodeId)?.status)) continue;
        const take = Math.min(node.lines.length, LOG_RENDER_CAP, remaining);
        lines.set(key, take);
        remaining -= take;
      }
    }
    return lines;
  }, [ordered, newestRunId, state, statusByRun]);

  const nameOf = (runId: string, nodeId: string): string => {
    if (nodeId === 'unknown') return logFallbackLabel(t, nodeId);
    // A step inside a subgraph or a Sub-Workflow ("sub/plot"): the open tabs name only the step that holds it.
    const [holder, ...inside] = nodeId.split('/');
    const title = nodeTitle(holder, { naming: nodeNames?.get(holder), type: statusByRun.get(runId)?.get(holder)?.type, objectInfo });
    return [title, ...inside.map(id => nodeTitle(id, { objectInfo }))].join(' / ');
  };

  if (groups.length === 0 && solverCount === 0) {
    return <div className="console-empty">{t('console.emptyLogs')}</div>;
  }

  return (
    <>
      {ordered.map(run => {
        const isExpanded = runOpen(state, run.runId, newestRunId);
        const record = records.get(run.runId);
        const statuses = statusByRun.get(run.runId);
        const status = record ? runDisplayStatus(record) : null;
        const duration = record && status !== 'queued' && status !== 'running' ? runDurationMs(record) : null;
        const runLabel = record ? runTitle(record, t, locale) : logFallbackLabel(t, run.runId);
        const nodeCount = workflowNodeCount(run);
        const stored = storedLogs.get(run.runId) ?? 'loading';
        const note = run.lineCount === 0 ? STORED_LOG_NOTES[stored] : undefined;
        const summary = nodeCount > 0
          ? `${t('console.logGroupLines', { count: run.lineCount })}, ${t('console.logGroupNodes', { count: nodeCount })}`
          : t('console.logGroupLines', { count: run.lineCount });
        return (
          <div
            key={run.runId}
            className={`console-log-group${run.runId === selectedRunId ? ' is-selected' : ''}`}
            data-run-id={run.runId}
          >
            <div className="console-log-group-header">
              <button
                type="button"
                className="console-log-group-toggle"
                aria-expanded={isExpanded}
                onClick={() => {
                  state.setRunOpen(run.runId, !isExpanded);
                  onSelectRun?.(run.runId);
                }}
                title={run.runId}
              >
                <Icon name={isExpanded ? 'chevronDown' : 'chevronRight'} size={12} />
                {status && (
                  <span className={`console-log-group-status is-${status}`} role="img" aria-label={runStatusLabel(t, status)}>
                    <Icon name={runStatusIcon(status)} size={12} />
                  </span>
                )}
                <span className="console-log-group-title">{runLabel}</span>
                {duration !== null && <span className="console-log-group-duration">{formatDuration(duration, locale)}</span>}
                {run.lineCount > 0 && <span className="console-log-group-count">({summary})</span>}
              </button>
              {record && (
                <button
                  type="button"
                  className="btn btn-icon btn-xs console-log-copy-id"
                  aria-label={t('console.copyRunId')}
                  title={t('console.copyRunId')}
                  onClick={() => { void copyText(run.runId); }}
                >
                  <Icon name="copy" size={11} />
                </button>
              )}
            </div>
            {isExpanded && (
              <div className="console-log-group-body">
                {/* A log read whole can have left the buffer again, pushed out by newer lines. */}
                {(stored === 'part' || (stored === 'whole' && run.lineCount === 0)) && (
                  <button type="button" className="console-log-load-more" onClick={() => { void loadRunLog(run.runId); }}>
                    {t('console.storedLogEarlier')}
                  </button>
                )}
                {note && (
                  <p className="console-log-note" role="status">
                    {t(note)}
                    {stored === 'failed' && (
                      <button type="button" className="btn btn-sm" onClick={() => { void loadRunLog(run.runId); }}>{t('console.storedLogRetry')}</button>
                    )}
                  </p>
                )}
                {run.nodes.map(node => {
                  const nodeKey = `${run.runId}:${node.nodeId}`;
                  const isNodeExpanded = nodeOpen(state, nodeKey, node, statuses?.get(node.nodeId)?.status);
                  const title = nameOf(run.runId, node.nodeId);
                  // Always show the tail: the newest output is by far the most useful.
                  const shown = isNodeExpanded
                    ? Math.min(node.lines.length, (allowance.get(nodeKey) ?? 0) + (state.nodeExtra.get(nodeKey) ?? 0))
                    : 0;
                  const hidden = node.lines.length - shown;
                  return (
                    <div key={node.nodeId} className="console-log-node-group" data-log-node={nodeKey}>
                      <button
                        className="console-log-node-header"
                        onClick={() => state.setNodeOpen(nodeKey, !isNodeExpanded)}
                        title={isNodeExpanded ? t('console.collapseNode') : t('console.expandNode')}
                      >
                        <Icon name={isNodeExpanded ? 'chevronDown' : 'chevronRight'} size={10} />
                        <span className="console-log-node-title" title={title !== node.nodeId ? node.nodeId : undefined}>{title}</span>
                        <span className="console-log-node-count">({node.lines.length})</span>
                      </button>
                      {isNodeExpanded && (
                        <div className="console-log-node-body">
                          {hidden > 0 && (
                            <button
                              type="button"
                              className="console-log-load-more"
                              onClick={() => state.showEarlier(nodeKey)}
                            >
                              {t('console.showEarlierLines', { count: Math.min(LOG_RENDER_STEP, hidden), hidden })}
                            </button>
                          )}
                          {node.lines.slice(node.lines.length - shown).map(line => {
                            const rawNodeId = typeof line.entry.node_id === 'string' ? line.entry.node_id : 'unknown';
                            return (
                              <LogLine
                                key={line.key}
                                entry={line.entry}
                                detail={showVerbose ? line.detail : undefined}
                                nodeLabel={rawNodeId === node.nodeId ? title : nameOf(run.runId, rawNodeId)}
                                t={t}
                              />
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
      {!showVerbose && solverCount > 0 && (
        <div className="console-solver-note">
          {t('console.solverLinesHidden', { count: solverCount })}
        </div>
      )}
    </>
  );
}

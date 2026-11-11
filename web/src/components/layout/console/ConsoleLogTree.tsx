import { memo, useCallback, useMemo, useState } from 'react';
import type { TFunction } from 'i18next';
import i18n from '../../../i18n';
import Icon from '../../ui/Icon';
import type { LogIndex, NodeLogGroup } from '../../../state/logs';
import type { LogEntry, NodeStatus, RunRecord } from '../../../types';
import { formatClock } from '../../../utils/runTime';

/** Newest lines shown for an open node before "Show earlier lines". */
const LOG_RENDER_CAP = 250;
/** Lines added per "Show earlier lines" click. */
const LOG_RENDER_STEP = 1000;
/** Lines shown across all open nodes before earlier lines need a click. */
const LOG_RENDER_BUDGET = 2000;

// Pixi installs start from a banner; their output stays open so an error does
// not hide behind a collapsed group while it streams.
const PIXI_INSTALL_RUN = 'install-pixi';
const PIXI_INSTALL_NODE = `${PIXI_INSTALL_RUN}:host`;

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

function runOpen(state: LogTreeState, runId: string): boolean {
  return state.runChoices.get(runId) ?? runId === PIXI_INSTALL_RUN;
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
  index: LogIndex;
  runs: RunRecord[];
  state: LogTreeState;
  showVerbose: boolean;
  /** Node id to its title on the canvas; lines show the title instead of the id. */
  nodeIdToName?: ReadonlyMap<string, string>;
  t: TFunction;
}

export default function ConsoleLogTree({ index, runs, state, showVerbose, nodeIdToName, t }: ConsoleLogTreeProps) {
  const statusByRun = useMemo(() => new Map(runs.map(run => [
    run.run_id,
    new Map((run.node_statuses ?? []).map(node => [node.node_id, node.status])),
  ])), [runs]);

  // Share one line budget across the open nodes, newest groups first: the
  // console follows the bottom, and a run with many nodes must not mount tens
  // of thousands of lines.
  const allowance = useMemo(() => {
    const open: Array<{ key: string; length: number }> = [];
    for (const run of index.runs) {
      if (!runOpen(state, run.runId)) continue;
      const statuses = statusByRun.get(run.runId);
      for (const node of run.nodes) {
        const key = `${run.runId}:${node.nodeId}`;
        if (nodeOpen(state, key, node, statuses?.get(node.nodeId))) open.push({ key, length: node.lines.length });
      }
    }
    const lines = new Map<string, number>();
    let remaining = LOG_RENDER_BUDGET;
    for (let i = open.length - 1; i >= 0; i -= 1) {
      const take = Math.min(open[i].length, LOG_RENDER_CAP, remaining);
      lines.set(open[i].key, take);
      remaining -= take;
    }
    return lines;
  }, [index, state, statusByRun]);

  if (index.hostCount === 0 && index.solverCount === 0) {
    return <div className="console-empty">{t('console.emptyLogs')}</div>;
  }

  return (
    <>
      {index.runs.map(run => {
        const isExpanded = runOpen(state, run.runId);
        const runLabel = logFallbackLabel(t, run.runId);
        const statuses = statusByRun.get(run.runId);
        return (
          <div key={run.runId} className="console-log-group">
            <button
              className="console-log-group-header"
              onClick={() => state.setRunOpen(run.runId, !isExpanded)}
              title={isExpanded ? t('common.collapse') : t('common.expand')}
            >
              <Icon name={isExpanded ? 'chevronDown' : 'chevronRight'} size={12} />
              <span className="console-log-group-title" title={runLabel !== run.runId ? run.runId : undefined}>{runLabel}</span>
              <span className="console-log-group-count">
                ({t('console.logGroupCount', { lines: run.lineCount, nodes: run.nodes.length })})
              </span>
            </button>
            {isExpanded && (
              <div className="console-log-group-body">
                {run.nodes.map(node => {
                  const nodeKey = `${run.runId}:${node.nodeId}`;
                  const isNodeExpanded = nodeOpen(state, nodeKey, node, statuses?.get(node.nodeId));
                  const nodeTitle = nodeIdToName?.get(node.nodeId) ?? logFallbackLabel(t, node.nodeId);
                  // Always show the tail: the newest output is by far the most useful.
                  const shown = isNodeExpanded
                    ? Math.min(node.lines.length, (allowance.get(nodeKey) ?? 0) + (state.nodeExtra.get(nodeKey) ?? 0))
                    : 0;
                  const hidden = node.lines.length - shown;
                  return (
                    <div key={node.nodeId} className="console-log-node-group">
                      <button
                        className="console-log-node-header"
                        onClick={() => state.setNodeOpen(nodeKey, !isNodeExpanded)}
                        title={isNodeExpanded ? t('console.collapseNode') : t('console.expandNode')}
                      >
                        <Icon name={isNodeExpanded ? 'chevronDown' : 'chevronRight'} size={10} />
                        <span className="console-log-node-title" title={nodeTitle !== node.nodeId ? node.nodeId : undefined}>{nodeTitle}</span>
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
                                nodeLabel={nodeIdToName?.get(rawNodeId) ?? logFallbackLabel(t, rawNodeId)}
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
      {!showVerbose && index.solverCount > 0 && (
        <div className="console-solver-note">
          {t('console.solverLinesHidden', { count: index.solverCount })}
        </div>
      )}
    </>
  );
}

// Run records shared by the runs drawer, the console, the canvas and the run
// handlers. This module is the only writer; components select the slice they
// render, so a run update re-renders the views that show it and not the shell.

import { atom, getDefaultStore, useAtomValue, type Atom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import type { SetStateAction } from 'react';
import i18n from '../i18n';
import type { NodeStatus, RunRecord, Workflow } from '../types';
import { canProjectCloudRunOntoWorkflow } from '../utils/cloudRunStatus';
import { shortRunId } from '../utils/runDisplay';

type IncomingRun = Partial<RunRecord> & Pick<RunRecord, 'run_id'>;

function latestRunStatus<T extends string>(previous: T | undefined, incoming: T | undefined): T | undefined {
  const rank = (status: string) => status === 'pending' ? 0 : status === 'running' ? 1 : 2;
  return previous && incoming && rank(previous) > rank(incoming) ? previous : incoming ?? previous;
}

// Socket events can arrive before the HTTP submission response registers the
// run. Keep those updates and merge registration without resetting progress.
export function mergeRunRecord(previous: RunRecord | undefined, incoming: IncomingRun): RunRecord {
  const cloudRun = incoming.options?.cloud === true || previous?.options?.cloud === true
    || incoming.cloud_workflow_context !== undefined;
  const fallbackName = cloudRun
    ? i18n.t('console.cloudRunFallbackName', { id: shortRunId(incoming.run_id) }) : i18n.t('common.untitled');
  const replaceCloudPlan = incoming.cloud_workflow_context !== undefined && incoming.execution_plan !== undefined;
  const plan = replaceCloudPlan
    ? [...new Set(incoming.execution_plan)]
    : [...new Set([...(previous?.execution_plan ?? []), ...(incoming.execution_plan ?? [])])];
  const planIds = new Set(plan);
  const nodes = new Map((previous?.node_statuses ?? [])
    .filter(node => !replaceCloudPlan || planIds.has(node.node_id)).map(node => [node.node_id, node]));
  for (const node of incoming.node_statuses ?? []) {
    const existing = nodes.get(node.node_id);
    nodes.set(node.node_id, replaceCloudPlan ? node
      : { ...existing, ...node, status: latestRunStatus(existing?.status, node.status)! });
  }
  return {
    ...previous,
    ...incoming,
    run_id: incoming.run_id,
    workflow_name: incoming.workflow_name || previous?.workflow_name || fallbackName,
    status: latestRunStatus(previous?.status, incoming.status) ?? 'pending',
    node_statuses: [...nodes.values()],
    execution_plan: plan,
    node_outputs: { ...previous?.node_outputs, ...incoming.node_outputs },
    previews: { ...previous?.previews, ...incoming.previews },
    artifacts: { ...previous?.artifacts, ...incoming.artifacts },
    start_time: incoming.status === 'pending' && previous?.start_time
      ? previous.start_time : incoming.start_time ?? previous?.start_time,
  };
}

export function upsertRun(runs: RunRecord[], incoming: IncomingRun): RunRecord[] {
  const previous = runs.find(run => run.run_id === incoming.run_id);
  const merged = mergeRunRecord(previous, incoming);
  return previous
    ? runs.map(run => run.run_id === incoming.run_id ? merged : run)
    : [merged, ...runs];
}

export function isActiveRun(run: RunRecord): boolean {
  return run.status === 'pending' || run.status === 'running';
}

/** Newest first: registration prepends. */
export const runsAtom = atom<RunRecord[]>([]);

const store = getDefaultStore();

export function getRuns(): RunRecord[] {
  return store.get(runsAtom);
}

export function setRuns(update: SetStateAction<RunRecord[]>): void {
  store.set(runsAtom, update);
}

export function addRun(run: RunRecord): void {
  setRuns(previous => upsertRun(previous, run));
}

export function updateRun(runId: string, patch: Partial<RunRecord>): void {
  setRuns(previous => upsertRun(previous, { ...patch, run_id: runId }));
}

/** Record one node's status on a run the editor already knows. */
export function setNodeRunStatus(runId: string, nodeId: string, status: NodeStatus['status'], error?: string): void {
  setRuns(previous => previous.map(run => {
    if (run.run_id !== runId) return run;
    const existing = run.node_statuses.find(node => node.node_id === nodeId);
    const nodeStatus = { ...existing, node_id: nodeId, status, ...(error ? { error } : {}) };
    return {
      ...run,
      node_statuses: existing
        ? run.node_statuses.map(node => node.node_id === nodeId ? nodeStatus : node)
        : [...run.node_statuses, nodeStatus],
    };
  }));
}

/** Calls `listener` after every change of the run list, outside React. */
export function subscribeRuns(listener: () => void): () => void {
  return store.sub(runsAtom, listener);
}

export function useRuns(): RunRecord[] {
  return useAtomValue(runsAtom);
}

/** Changes only when a run enters or leaves the queue. */
export const queuedRunCountAtom = atom(get => get(runsAtom).filter(isActiveRun).length);

/** The newest run, re-published only when its id or status changes. */
export const latestRunAtom = selectAtom(
  runsAtom,
  runs => runs[0] as RunRecord | undefined,
  (a, b) => a?.run_id === b?.run_id && a?.status === b?.status,
);

/**
 * What decides which run the canvas shows: the open workflow, whether this is
 * the hosted editor, and the graph each cloud run of this session was
 * submitted from (keyed by run id).
 */
export interface CanvasRunScope {
  workflow: Workflow | null;
  editorMode: boolean;
  cloudSources: ReadonlyMap<string, string>;
}

export const canvasRunScopeAtom = atom<CanvasRunScope>({ workflow: null, editorMode: false, cloudSources: new Map() });

/**
 * The run whose node statuses the canvas paints: a cloud run submitted from
 * the unchanged open graph, or else the newest local run (never in the hosted
 * editor, which has no local runs).
 */
export const canvasRunAtom = atom<RunRecord | null>(get => {
  const { workflow, editorMode, cloudSources } = get(canvasRunScopeAtom);
  return get(runsAtom).find((run, index) => run.options?.cloud === true
    ? workflow !== null && canProjectCloudRunOntoWorkflow(run, workflow, cloudSources.get(run.run_id))
    : !editorMode && index === 0) ?? null;
});

function sameStatusMap(a: ReadonlyMap<string, NodeStatus['status']>, b: ReadonlyMap<string, NodeStatus['status']>): boolean {
  if (a.size !== b.size) return false;
  for (const [nodeId, status] of a) if (b.get(nodeId) !== status) return false;
  return true;
}

export const nodeStatusMapAtom = selectAtom(
  canvasRunAtom,
  (run): ReadonlyMap<string, NodeStatus['status']> => new Map((run?.node_statuses ?? []).map(node => [node.node_id, node.status])),
  sameStatusMap,
);

// One cached atom per node id, so every subscriber of a node shares it. Node
// ids are few and short-lived compared with the page, so the cache is not
// pruned.
function nodeFamily<T>(create: (nodeId: string) => Atom<T>): (nodeId: string) => Atom<T> {
  const atoms = new Map<string, Atom<T>>();
  return nodeId => {
    let cached = atoms.get(nodeId);
    if (!cached) {
      cached = create(nodeId);
      atoms.set(nodeId, cached);
    }
    return cached;
  };
}

function canvasNodeStatus(run: RunRecord | null, nodeId: string): NodeStatus | undefined {
  return run?.node_statuses.find(node => node.node_id === nodeId);
}

export const nodeStatusAtomFamily = nodeFamily(nodeId => selectAtom(
  canvasRunAtom,
  run => canvasNodeStatus(run, nodeId)?.status ?? null,
));

/** The failure reason of a node on the canvas run, or null. Nothing renders it yet. */
export const nodeErrorAtomFamily = nodeFamily(nodeId => selectAtom(
  canvasRunAtom,
  run => {
    const node = canvasNodeStatus(run, nodeId);
    return node?.status === 'error' && node.error ? node.error : null;
  },
));

export type ConnectionStatus = 'open' | 'reconnecting' | 'closed';

/** State of the backend event socket, written by api/events.ts. */
export const connectionStatusAtom = atom<ConnectionStatus>('closed');

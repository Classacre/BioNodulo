// Run records shared by the runs drawer, the console, the canvas and the run
// handlers. This module is the only writer; components select the slice they
// render, so a run update re-renders the views that show it and not the shell.

import { atom, getDefaultStore, useAtomValue, type Atom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import type { SetStateAction } from 'react';
import i18n from '../i18n';
import type { NodeOutputValue, NodeSkipReason, NodeStatus, RunRecord, Workflow } from '../types';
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
    // Which workflow the run belongs to does not change; an update that does
    // not know it keeps it.
    workflow_id: incoming.workflow_id || previous?.workflow_id,
    workflow_name: incoming.workflow_name || previous?.workflow_name || fallbackName,
    status: latestRunStatus(previous?.status, incoming.status) ?? 'pending',
    node_statuses: [...nodes.values()],
    execution_plan: plan,
    node_outputs: { ...previous?.node_outputs, ...incoming.node_outputs },
    previews: { ...previous?.previews, ...incoming.previews },
    ...(incoming.pictures && { pictures: { ...previous?.pictures, ...incoming.pictures } }),
    ...(incoming.preview_places && { preview_places: { ...previous?.preview_places, ...incoming.preview_places } }),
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

export function isActiveRun(run: Pick<RunRecord, 'status'>): boolean {
  return run.status === 'pending' || run.status === 'running';
}

/** Newest first: registration prepends. */
export const runsAtom = atom<RunRecord[]>([]);

/**
 * Finished runs read from the engine's store on request, because the engine no
 * longer lists them. The Runs panel shows them; the canvas and the node
 * previews do not read them, so they are not in runsAtom.
 */
export const olderRunsAtom = atom<RunRecord[]>([]);

const store = getDefaultStore();

export function getRuns(): RunRecord[] {
  return store.get(runsAtom);
}

/** Whether the run with this id ran on the website's workers; the local engine knows nothing of it. */
export function isCloudRun(runId: string): boolean {
  const run = getRuns().find(candidate => candidate.run_id === runId);
  return run?.options?.cloud === true || run?.cloud_workflow_context !== undefined;
}

export function setRuns(update: SetStateAction<RunRecord[]>): void {
  store.set(runsAtom, update);
}

/** Takes a run out of every list: the engine answered that it no longer has it. */
export function removeRun(runId: string): void {
  setRuns(previous => previous.filter(run => run.run_id !== runId));
  store.set(olderRunsAtom, previous => previous.filter(run => run.run_id !== runId));
}

// Clear history said it cleared. The older runs read this instead of taking a
// list that went empty for a cleared history: deleting the only listed run
// looked the same (features/runs/olderRuns.ts).
let historyClears = 0;

/** Counted up once per history the person cleared here. */
export function noteHistoryCleared(): void {
  historyClears += 1;
}

/** How often the history was cleared here; an answer read across a clear is dropped. */
export function historyClearCount(): number {
  return historyClears;
}

export function addRun(run: RunRecord): void {
  setRuns(previous => upsertRun(previous, run));
}

/**
 * Lists a run that began elsewhere at its place in time. The list is newest
 * first, and the canvas shows the first run it can: in front, an older run
 * found late would take it from the one the person has just started.
 */
export function addRunByStart(run: RunRecord): void {
  setRuns(previous => {
    const listed = upsertRun(previous, run);
    if (previous.some(known => known.run_id === run.run_id)) return listed;
    const [added, ...others] = listed;
    const began = Date.parse(run.start_time ?? '');
    const newer = others.findIndex(other => !(Date.parse(other.start_time ?? '') > began));
    const place = newer < 0 ? others.length : newer;
    return [...others.slice(0, place), added, ...others.slice(place)];
  });
}

export function updateRun(runId: string, patch: Partial<RunRecord>): void {
  setRuns(previous => upsertRun(previous, { ...patch, run_id: runId }));
}

/**
 * The step at `place` is tried again: what it and the steps inside it showed
 * is of the attempt that failed, and the engine deletes the files of that one.
 * A step that had finished in it is not run again and shows its preview anew.
 */
export function forgetPreviews(runId: string, place: string): void {
  setRuns(previous => previous.map(run => {
    if (run.run_id !== runId) return run;
    const previews = { ...run.previews };
    const pictures = { ...run.pictures };
    const retries = { ...run.preview_retries };
    for (const nodeId of Object.keys(previews)) {
      const at = run.preview_places?.[nodeId] ?? nodeId;
      if (at !== place && !at.startsWith(`${place}/`)) continue;
      delete previews[nodeId];
      delete pictures[nodeId];
      retries[nodeId] = (retries[nodeId] ?? 0) + 1;
    }
    return { ...run, previews, pictures, preview_retries: retries };
  }));
}

type NormalizedNodeStatus = Pick<NodeStatus, 'status'> & { skip_reason?: NodeSkipReason };

// The engine records a node as failed, muted, bypassed or skipped_cancelled in
// run metadata and history, while live events say error and skipped. Both are
// read through here so a live run and a reloaded run use the same words.
const NODE_STATUS_WORDS = new Map<string, NormalizedNodeStatus>([
  ['pending', { status: 'pending' }],
  ['running', { status: 'running' }],
  ['cached', { status: 'cached' }],
  ['completed', { status: 'completed' }],
  ['resumed', { status: 'completed' }],
  ['error', { status: 'error' }],
  ['failed', { status: 'error' }],
  ['skipped', { status: 'skipped' }],
  ['skipped_cancelled', { status: 'skipped', skip_reason: 'upstream-failed' }],
  ['cancelled', { status: 'skipped', skip_reason: 'cancelled' }],
  ['muted', { status: 'skipped', skip_reason: 'muted' }],
  ['bypassed', { status: 'skipped', skip_reason: 'bypassed' }],
]);

// node_skip events name why the node did not run.
const SKIP_REASONS = new Map<string, NodeSkipReason>([
  ['skipped_cancelled', 'upstream-failed'],
  ['inactive_branch', 'inactive-branch'],
  ['skip_downstream', 'inactive-branch'],
  ['muted', 'muted'],
  ['bypassed', 'bypassed'],
]);

/** A node status word from an event, the queue, history or run metadata; null when it is not a node status. */
export function normalizeNodeStatus(raw: unknown): NormalizedNodeStatus | null {
  return typeof raw === 'string' ? NODE_STATUS_WORDS.get(raw) ?? null : null;
}

/** The reason a node_skip event gives, in the editor's words. */
export function skipReasonFromEvent(reason: unknown): NodeSkipReason | undefined {
  return typeof reason === 'string' ? SKIP_REASONS.get(reason) : undefined;
}

/** Server node statuses with known words only, normalized; anything else is dropped. */
export function normalizeNodeStatuses(raw: unknown): NodeStatus[] {
  if (!Array.isArray(raw)) return [];
  const out: NodeStatus[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const node = item as Record<string, unknown>;
    const normalized = normalizeNodeStatus(node.status);
    if (typeof node.node_id !== 'string' || !normalized) continue;
    const entry: NodeStatus = { ...(node as unknown as NodeStatus), ...normalized, node_id: node.node_id };
    if (typeof entry.error !== 'string' || !entry.error) delete entry.error;
    out.push(entry);
  }
  return out;
}

/** Most outputs a run keeps per node, and the longest text it keeps per output. */
export const NODE_OUTPUT_MAX_KEYS = 12;
export const NODE_OUTPUT_MAX_CHARS = 2000;

/**
 * A bounded copy of one node's outputs, so a run record stays small however
 * much a tool returns: the first twelve ports, text cut at 2,000 characters,
 * lists and objects kept as their JSON text.
 */
export function capNodeOutputs(outputs: unknown): Record<string, NodeOutputValue> | null {
  if (!outputs || typeof outputs !== 'object' || Array.isArray(outputs)) return null;
  const capped: Record<string, NodeOutputValue> = {};
  for (const [name, value] of Object.entries(outputs).slice(0, NODE_OUTPUT_MAX_KEYS)) {
    if (value === null || typeof value === 'number' || typeof value === 'boolean') {
      capped[name] = value;
      continue;
    }
    let text: string;
    if (typeof value === 'string') text = value;
    else {
      try {
        text = JSON.stringify(value) ?? String(value);
      } catch {
        text = String(value);
      }
    }
    capped[name] = text.length > NODE_OUTPUT_MAX_CHARS ? text.slice(0, NODE_OUTPUT_MAX_CHARS) : text;
  }
  return capped;
}

/** What a node event adds to the node's status besides the status itself. */
export interface NodeRunDetails {
  error?: string;
  started_at?: string;
  ended_at?: string;
  skip_reason?: NodeSkipReason;
  outputs?: Record<string, NodeOutputValue>;
  /** A bypassed node: what it passed on, what it left empty, and why it passed nothing. */
  passed?: Record<string, string>;
  inactive_outputs?: string[];
  why_nothing_passed?: string;
  failed_inside?: NodeStatus['failed_inside'];
  attempt?: NodeStatus['attempt'];
}

/**
 * Record one node's status (and its times, reason and outputs) on a run the
 * editor already knows. A null status leaves the one the node has: the event
 * is older than what the run shows, and only completes it.
 */
export function setNodeRunStatus(
  runId: string,
  nodeId: string,
  status: NodeStatus['status'] | null,
  error?: string,
  details: Omit<NodeRunDetails, 'error'> = {},
): void {
  const { outputs, ...fields } = details;
  setRuns(previous => previous.map(run => {
    if (run.run_id !== runId) return run;
    const existing = run.node_statuses.find(node => node.node_id === nodeId);
    const shown = status ?? existing?.status;
    if (!shown) return run;
    // A step that starts anew or ended is at no further attempt.
    const { attempt, ...rest } = existing ?? {};
    const nodeStatus: NodeStatus = {
      ...rest, ...(attempt && status === null ? { attempt } : {}), node_id: nodeId, status: shown, ...(error ? { error } : {}),
    };
    for (const [key, value] of Object.entries(fields)) {
      if (value !== undefined) (nodeStatus as unknown as Record<string, unknown>)[key] = value;
    }
    return {
      ...run,
      node_statuses: existing
        ? run.node_statuses.map(node => node.node_id === nodeId ? nodeStatus : node)
        : [...run.node_statuses, nodeStatus],
      ...(outputs ? { node_outputs: { ...run.node_outputs, [nodeId]: outputs } } : {}),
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

/**
 * The newest run, re-published only when its id, its status or its workflow
 * changes (an event can list a run before its submit response names the
 * workflow).
 */
export const latestRunAtom = selectAtom(
  runsAtom,
  runs => runs[0] as RunRecord | undefined,
  (a, b) => a?.run_id === b?.run_id && a?.status === b?.status && a?.workflow_id === b?.workflow_id,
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
 * Whether a run is one of the workflow with this id. Node ids repeat across
 * workflows (a copied tab keeps them), so what a run left on a step is shown
 * only where this holds. A run that does not say which workflow it ran, as one
 * a program started may not, is of none.
 */
export function isRunOf(run: RunRecord, workflowId: string | undefined): boolean {
  return Boolean(workflowId) && run.workflow_id === workflowId;
}

/**
 * The run whose node statuses the canvas paints: the newest run of the open
 * workflow, or the one at work while newer ones wait (a batch, a run queued
 * behind another): a waiting run has nothing to paint. A cloud run counts when it was submitted from the unchanged open
 * graph; a local run when it was submitted from the open workflow (never in the
 * hosted editor, which has no local runs). A run whose workflow is unknown, or
 * another workflow's run, never replaces the open workflow's results, however
 * new it is: another tab, an agent or a collaborator may start runs on the
 * same engine.
 */
export const canvasRunAtom = atom<RunRecord | null>(get => {
  const { workflow, editorMode, cloudSources } = get(canvasRunScopeAtom);
  if (!workflow) return null;
  const runs = get(runsAtom);
  const ofWorkflow = (run: RunRecord) => (run.options?.cloud === true
    ? canProjectCloudRunOntoWorkflow(run, workflow, cloudSources.get(run.run_id))
    : !editorMode && isRunOf(run, workflow.id));
  const newest = runs.find(ofWorkflow) ?? null;
  return newest?.status === 'pending' ? runs.find(run => run.status === 'running' && ofWorkflow(run)) ?? newest : newest;
});

function sameIds(a: ReadonlySet<string>, b: ReadonlySet<string>): boolean {
  if (a.size !== b.size) return false;
  for (const id of a) if (!b.has(id)) return false;
  return true;
}

/** The runs of the open workflow (isRunOf), older ones too: a step's log shows the lines of these. */
export const openWorkflowRunIdsAtom = selectAtom(
  atom(get => ({ workflowId: get(canvasRunScopeAtom).workflow?.id, runs: [...get(runsAtom), ...get(olderRunsAtom)] })),
  ({ workflowId, runs }): ReadonlySet<string> => new Set(runs.filter(run => isRunOf(run, workflowId)).map(run => run.run_id)),
  sameIds,
);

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

// One cached atom per node id, so every subscriber of a node shares it. The
// atoms of nodes that no open tab holds any more are dropped when their tab
// closes (forgetNodeStatusAtoms).
const nodeStatusAtoms = new Map<string, Atom<NodeStatus['status'] | null>>();

// Read through the status map, which is built once per run update and only
// republished when some status changed, so a canvas of N nodes costs one map
// rather than N scans of the run's node list.
export function nodeStatusAtomFamily(nodeId: string): Atom<NodeStatus['status'] | null> {
  let cached = nodeStatusAtoms.get(nodeId);
  if (!cached) {
    cached = selectAtom(nodeStatusMapAtom, statuses => statuses.get(nodeId) ?? null);
    nodeStatusAtoms.set(nodeId, cached);
  }
  return cached;
}

/** Drops the cached status atoms of these nodes; a node shown again gets a fresh one. */
export function forgetNodeStatusAtoms(nodeIds: Iterable<string>): void {
  for (const nodeId of nodeIds) nodeStatusAtoms.delete(nodeId);
}

export type ConnectionStatus = 'open' | 'reconnecting' | 'closed';

/** State of the backend event socket, written by api/events.ts. */
export const connectionStatusAtom = atom<ConnectionStatus>('closed');

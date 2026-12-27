// What one run did, for the run detail in the Runs panel and the console
// header: the run record the editor keeps, completed by one request for the
// run's stored result (node times and reasons, what bypassed nodes passed on,
// the mute and bypass warnings, what a step went without, the workflow it ran
// and its output folder).

import { useEffect, useState, useSyncExternalStore } from 'react';
import type { TFunction } from 'i18next';
import { atom, getDefaultStore } from 'jotai';
import { ApiError, apiGet } from '../../api/client';
import i18n from '../../i18n';
import { setRunsDrawerOpen, showConsole } from '../layout/layoutActions';
import { failureReason, firstLine } from '../runFeedback/runResults';
import { toast } from '../../state/notifications';
import { capNodeOutputs, isActiveRun, normalizeNodeStatus, removeRun } from '../../state/runs';
import type { NodeOutputValue, NodeSkipReason, NodeStatus, RunRecord } from '../../types';
import type { NodeNaming } from '../../utils/runDisplay';

/** A node as the run's stored result recorded it. */
export interface StoredNode {
  status?: NodeStatus['status'];
  skipReason?: NodeSkipReason;
  type?: string;
  error?: string;
  /** Epoch milliseconds. */
  startedAt?: number;
  finishedAt?: number;
  passed?: Record<string, string>;
  emptyOutputs?: string[];
  whyNothingPassed?: string;
}

/** A muted or bypassed node that kept other nodes from running or from getting an input. */
export interface RunWarning {
  nodeId: string;
  cause: string;
  message: string;
  skippedNodes: string[];
  emptyOutputs: string[];
}

/** What a step ran without although a link into it stood for it, in the words of the engine. */
export interface MissingInput {
  /** The step on the canvas: for one inside a subgraph, the subgraph. */
  nodeId: string;
  message: string;
}

export interface StoredRunDetail {
  /** The folder on this computer the run wrote its outputs to. */
  runDir?: string;
  /** Node titles and types in the workflow the run was submitted with. */
  naming: ReadonlyMap<string, NodeNaming>;
  nodes: ReadonlyMap<string, StoredNode>;
  warnings: RunWarning[];
  missing: MissingInput[];
  /** Node ids in execution order. */
  plan: string[];
  /** Node id to output path, as on the run record. */
  previews: Record<string, string>;
  artifacts: Record<string, string>;
  /** What each node gave on each output. */
  outputs: Record<string, Record<string, NodeOutputValue>>;
}

type Raw = Record<string, unknown>;

const store = getDefaultStore();

function isRecord(value: unknown): value is Raw {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function text(value: unknown): string | undefined {
  return typeof value === 'string' && value ? value : undefined;
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : [];
}

function stringMap(value: unknown): Record<string, string> | undefined {
  if (!isRecord(value)) return undefined;
  const entries = Object.entries(value).filter((entry): entry is [string, string] => typeof entry[1] === 'string');
  return Object.fromEntries(entries);
}

function epochMs(seconds: unknown): number | undefined {
  return typeof seconds === 'number' && Number.isFinite(seconds) ? seconds * 1000 : undefined;
}

// The run log line of a bypassed node that passed nothing ends with the reason
// in parentheses; the stored note keeps only that line.
const NOTHING_PASSED = /passed nothing on \((.+)\)(?:;|$)/;

/** Read GET /api/runs/{id}. Anything missing or malformed is left out. */
export function parseRunDetail(raw: unknown): StoredRunDetail {
  const data = isRecord(raw) ? raw : {};
  const naming = new Map<string, NodeNaming>();
  const workflow = isRecord(data.workflow) ? data.workflow : {};
  for (const node of Array.isArray(workflow.nodes) ? workflow.nodes : []) {
    if (!isRecord(node) || typeof node.id !== 'string') continue;
    const ui = isRecord(node.ui) ? node.ui : {};
    naming.set(node.id, { title: text(ui.title), type: text(node.type) });
  }

  const result = isRecord(data.result) ? data.result : {};
  const metadata = isRecord(result.metadata) ? result.metadata : {};
  const nodeResults = isRecord(result.node_results) ? result.node_results : {};
  const nodes = new Map<string, StoredNode>();
  for (const [nodeId, info] of Object.entries(isRecord(metadata.nodes) ? metadata.nodes : {})) {
    if (!isRecord(info)) continue;
    const normalized = normalizeNodeStatus(info.status);
    const nodeResult = isRecord(nodeResults[nodeId]) ? nodeResults[nodeId] as Raw : {};
    nodes.set(nodeId, {
      status: normalized?.status,
      skipReason: normalized?.skip_reason,
      type: text(info.type),
      error: text(info.error),
      startedAt: epochMs(info.started_at),
      finishedAt: epochMs(info.finished_at),
      passed: stringMap(info.passed) ?? stringMap(nodeResult.passed),
      emptyOutputs: strings(nodeResult.inactive_outputs),
    });
  }
  for (const note of Array.isArray(metadata.bypassed) ? metadata.bypassed : []) {
    if (!isRecord(note) || typeof note.node_id !== 'string') continue;
    const stored = nodes.get(note.node_id) ?? {};
    const why = NOTHING_PASSED.exec(text(note.message) ?? '')?.[1];
    nodes.set(note.node_id, {
      ...stored,
      passed: stringMap(note.passed) ?? stored.passed,
      emptyOutputs: strings(note.empty_outputs).length > 0 ? strings(note.empty_outputs) : stored.emptyOutputs,
      ...(why ? { whyNothingPassed: why } : {}),
    });
  }

  const warnings: RunWarning[] = [];
  for (const warning of Array.isArray(metadata.warnings) ? metadata.warnings : []) {
    if (!isRecord(warning) || typeof warning.node_id !== 'string') continue;
    warnings.push({
      nodeId: warning.node_id,
      cause: text(warning.cause) ?? '',
      message: text(warning.message) ?? '',
      skippedNodes: strings(warning.skipped_nodes),
      emptyOutputs: strings(warning.empty_outputs),
    });
  }
  const missing: MissingInput[] = [];
  const addMissing = (nodeId: unknown, message: unknown) => {
    if (typeof nodeId === 'string' && typeof message === 'string' && message) missing.push({ nodeId, message });
  };
  for (const note of Array.isArray(metadata.links_without_a_value) ? metadata.links_without_a_value : []) {
    if (isRecord(note)) addMissing(note.node_id, note.message);
  }
  for (const note of Array.isArray(metadata.subgraph_notes) ? metadata.subgraph_notes : []) {
    if (isRecord(note) && note.missing === true) addMissing(note.host, note.message);
  }
  const outputs: StoredRunDetail['outputs'] = {};
  for (const [nodeId, nodeResult] of Object.entries(nodeResults)) {
    const kept = isRecord(nodeResult) ? capNodeOutputs(nodeResult.outputs) : null;
    if (kept) outputs[nodeId] = kept;
  }
  return {
    outputs, runDir: text(data.run_dir), naming, nodes, warnings, missing,
    plan: strings(data.execution_plan), previews: stringMap(data.previews) ?? {}, artifacts: stringMap(data.artifacts) ?? {},
  };
}

/** Cloud runs are not known to the local engine; their record is all there is. */
export function hasStoredDetail(run: RunRecord): boolean {
  return run.options?.cloud !== true;
}

// One request per run and status: what a run stored changes when it ends.
const MAX_CACHED = 100;
const cache = new Map<string, Promise<StoredRunDetail>>();
// The requests of `cache` that have answered.
const answered = new Set<string>();

function cacheKey(run: Pick<RunRecord, 'run_id' | 'status'>): string {
  return `${run.run_id}\n${run.status}`;
}

export function loadRunDetail(run: Pick<RunRecord, 'run_id' | 'status'>): Promise<StoredRunDetail> {
  const key = cacheKey(run);
  let request = cache.get(key);
  if (!request) {
    request = apiGet<unknown>(`/api/runs/${encodeURIComponent(run.run_id)}`).then(parseRunDetail);
    // A failed request is asked again next time instead of being remembered.
    request.then(
      () => { if (cache.get(key) === request) answered.add(key); },
      (err: unknown) => {
        if (cache.get(key) === request) cache.delete(key);
        // Deleted in another window, or taken by "Finished runs to keep": the
        // row goes instead of staying in a list where it cannot be opened.
        if (err instanceof ApiError && err.status === 404) {
          removeRun(run.run_id);
          toast.info(i18n.t('runDetail.runIsGone'));
        }
      },
    );
    cache.set(key, request);
    if (cache.size > MAX_CACHED) {
      const oldest = cache.keys().next().value as string;
      cache.delete(oldest);
      answered.delete(oldest);
    }
  }
  return request;
}

/** Whether the run's stored result has already been read, so showing it costs no request. */
export function hasLoadedRunDetail(run: Pick<RunRecord, 'run_id' | 'status'>): boolean {
  return answered.has(cacheKey(run));
}

/** For tests: forget every stored result. */
export function clearRunDetailCache(): void {
  cache.clear();
  answered.clear();
  retries.clear();
}

// How often each run's stored result has been asked for again. The row and the
// opened detail read the same answer, so Retry inside the detail makes the row
// ask again instead of waiting for the run to be opened once more. Kept beside
// the cache itself, not in an atom: every reader of a run must see the same
// count, whichever jotai store it renders in.
const retries = new Map<string, number>();
const retryListeners = new Set<() => void>();

function subscribeRetries(listener: () => void): () => void {
  retryListeners.add(listener);
  return () => { retryListeners.delete(listener); };
}

/** Forgets what the run stored and asks for it again, wherever it is shown. */
export function retryRunDetail(runId: string): void {
  const prefix = `${runId}\n`;
  for (const key of [...cache.keys()]) {
    if (!key.startsWith(prefix)) continue;
    cache.delete(key);
    answered.delete(key);
  }
  retries.set(runId, (retries.get(runId) ?? 0) + 1);
  for (const listener of retryListeners) listener();
}

export interface RunDetailState {
  detail: StoredRunDetail | null;
  failed: boolean;
  retry: () => void;
}

/** The run's stored result, requested while `enabled`; null until it arrives or for a cloud run. */
export function useRunDetail(run: RunRecord | null, enabled = true): RunDetailState {
  const [state, setState] = useState<{ key: string; detail: StoredRunDetail | null; failed: boolean }>({ key: '', detail: null, failed: false });
  const runId = run?.run_id ?? '';
  const attempt = useSyncExternalStore(subscribeRetries, () => retries.get(runId) ?? 0);
  const key = run && enabled && hasStoredDetail(run) ? cacheKey(run) : '';
  useEffect(() => {
    if (!key || !run) return;
    let current = true;
    loadRunDetail(run).then(
      detail => { if (current) setState({ key, detail, failed: false }); },
      () => { if (current) setState(previous => ({ key, detail: previous.key === key ? previous.detail : null, failed: true })); },
    );
    return () => { current = false; };
    // The key holds what the request depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, attempt]);
  // A finished run keeps showing what it stored while the request for its new status is out.
  const sameRun = run !== null && state.key.split('\n')[0] === run.run_id;
  return {
    detail: key && sameRun ? state.detail : null,
    failed: Boolean(key) && state.key === key && state.failed,
    retry: () => { if (run) retryRunDetail(run.run_id); },
  };
}

/** How a node of a run is shown: its status, or stopping for one still running in a stopped run. */
export type RunNodeState = NodeStatus['status'] | 'stopping' | 'notRun';

const NODE_STATE_KEYS: Record<RunNodeState, string> = {
  pending: 'runDetail.state.pending',
  running: 'runDetail.state.running',
  stopping: 'runDetail.state.stopping',
  cached: 'runDetail.state.cached',
  completed: 'runDetail.state.completed',
  error: 'runDetail.state.error',
  skipped: 'runDetail.state.skipped',
  notRun: 'runDetail.state.notRun',
};

/** The word for a node's state in a run, wherever a run's nodes are listed. */
export function runNodeStateLabel(t: TFunction, state: RunNodeState): string {
  return t(NODE_STATE_KEYS[state]);
}

const SKIP_KEYS: Record<NodeSkipReason, string> = {
  'upstream-failed': 'runDetail.skip.upstreamFailed',
  cancelled: 'runDetail.skip.cancelled',
  interrupted: 'runDetail.skip.interrupted',
  'inactive-branch': 'runDetail.skip.inactiveBranch',
  muted: 'runDetail.skip.muted',
  bypassed: 'runDetail.skip.bypassed',
};

/** Why a node was skipped, in words, wherever a run's nodes are listed. */
export function runSkipReasonLabel(t: TFunction, reason: NodeSkipReason): string {
  return t(SKIP_KEYS[reason]);
}

export interface RunDetailNode {
  nodeId: string;
  type?: string;
  state: RunNodeState;
  skipReason?: NodeSkipReason;
  durationMs: number | null;
  error?: string;
  passed?: Record<string, string>;
  emptyOutputs?: string[];
  whyNothingPassed?: string;
}

function span(startedAt: number | undefined, endedAt: number | undefined): number | null {
  return startedAt !== undefined && endedAt !== undefined && Number.isFinite(startedAt) && Number.isFinite(endedAt)
    && endedAt >= startedAt ? endedAt - startedAt : null;
}

/**
 * The run's nodes in execution order (the run's plan, or the stored one of a
 * run of which only the summary is listed, then any node it reported outside
 * it), each with what the editor saw live, completed by
 * what the run stored.
 */
export function runDetailNodes(run: RunRecord, stored?: StoredRunDetail | null): RunDetailNode[] {
  const live = new Map((run.node_statuses ?? []).map(node => [node.node_id, node]));
  const plan = run.execution_plan?.length ? run.execution_plan : stored?.plan ?? [];
  const order = [...new Set([...plan, ...live.keys(), ...(stored?.nodes.keys() ?? [])])];
  const active = isActiveRun(run);
  return order.map(nodeId => {
    const status = live.get(nodeId);
    const kept = stored?.nodes.get(nodeId);
    const seen = status?.status ?? kept?.status;
    // Stop ends the run at once; a node already running ends when the engine says so.
    const state: RunNodeState = seen === 'running' && !active ? 'stopping'
      : seen ?? (active ? 'pending' : 'notRun');
    const error = status?.error ?? kept?.error;
    return {
      nodeId,
      type: kept?.type ?? status?.type,
      state,
      skipReason: status?.skip_reason ?? kept?.skipReason,
      durationMs: span(Date.parse(status?.started_at ?? ''), Date.parse(status?.ended_at ?? ''))
        ?? span(kept?.startedAt, kept?.finishedAt),
      ...(error ? { error: failureReason(error) } : {}),
      ...(status?.passed ?? kept?.passed ? { passed: status?.passed ?? kept?.passed } : {}),
      ...((status?.inactive_outputs ?? kept?.emptyOutputs)?.length
        ? { emptyOutputs: status?.inactive_outputs ?? kept?.emptyOutputs } : {}),
      ...(status?.why_nothing_passed ?? kept?.whyNothingPassed
        ? { whyNothingPassed: status?.why_nothing_passed ?? kept?.whyNothingPassed } : {}),
    };
  });
}

/**
 * The node a failed run failed at and why, for the run's row, read like the
 * run's detail reads it (with what the run stored, when that is known); the
 * run's own error when no node failed. The reason is empty when the node left
 * no error text.
 */
export function runFailure(run: RunRecord, stored?: StoredRunDetail | null): { nodeId?: string; type?: string; reason: string } | null {
  const failed = runDetailNodes(run, stored).find(node => node.state === 'error');
  if (failed) return { nodeId: failed.nodeId, type: failed.type, reason: firstLine(failed.error ?? '') };
  return run.error ? { reason: firstLine(failureReason(run.error)) } : null;
}

/** Puts `value` on the clipboard and says whether that worked. */
export async function copyText(value: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(value);
    toast.success(i18n.t('runDetail.copied'), { duration: 2000 });
  } catch {
    toast.error(i18n.t('runDetail.copyFailed'));
  }
}

/** The run whose detail is open in the Runs panel. */
export const openRunIdAtom = atom<string | null>(null);

/** Where a run was started, where that is known; a saved chat from before this is 'unknown'. */
export type RunWhere = 'local' | 'cloud' | 'unknown';

/** A request to the Runs panel to bring one run into view, past whatever hides it. */
export interface RevealRunRequest {
  runId: string;
  seq: number;
  /** The local engine knows nothing of a cloud run, so it is not asked for one. */
  where: RunWhere;
}

export const revealRunAtom = atom<RevealRunRequest | null>(null);

/** Opens the Runs panel at this run's detail; every call is a new request, also for the run that is open. */
export function showRunInPanel(runId: string, where: RunWhere = 'local'): void {
  const previous = store.get(revealRunAtom);
  store.set(openRunIdAtom, runId);
  store.set(revealRunAtom, { runId, seq: (previous?.seq ?? 0) + 1, where });
  setRunsDrawerOpen(true);
}

/** A request to the console to open one run, and one node of it, and bring it into view. */
export interface ConsoleFocusRequest {
  runId: string;
  nodeId?: string;
  seq: number;
}

export const consoleFocusAtom = atom<ConsoleFocusRequest | null>(null);

/** Opens the console on this run's lines, or on one node's lines of it. */
export function showRunLog(runId: string, nodeId?: string): void {
  const previous = store.get(consoleFocusAtom);
  store.set(consoleFocusAtom, { runId, nodeId, seq: (previous?.seq ?? 0) + 1 });
  showConsole();
}

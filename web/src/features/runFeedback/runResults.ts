// What the last run left on each node: its status, reason, outputs and times,
// read from the run the canvas paints (state/runs canvasRunAtom). Each node
// subscribes to its own slice, so a run event re-renders only the nodes whose
// result changed and never the memoized node body.

import { atom, type Atom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { canvasRunAtom, canvasRunScopeAtom, isActiveRun } from '../../state/runs';
import type { NodeOutputValue, NodeSkipReason, NodeStatus, RunRecord, Workflow, WorkflowNode } from '../../types';

export type OutputKind = 'scalar' | 'path' | 'other';

const WINDOWS_ABSOLUTE = /^[A-Za-z]:[\\/]/;
const FILE_NAME = /[^\\/]\.[A-Za-z0-9]{1,10}$/;

/**
 * How a node output reads on the node: a short value, a file path (shown as a
 * chip with the file name), or something else. Paths are recognised by shape
 * because outputs arrive without their port types. Windows folder names often
 * hold spaces, so a drive or UNC path is a path as it is; text that starts
 * with a slash and holds a space ("/help me") reads as a sentence unless it
 * ends in a file name.
 */
export function classifyOutput(value: unknown): OutputKind {
  if (value === null || typeof value === 'number' || typeof value === 'boolean') return 'scalar';
  if (typeof value !== 'string') return 'other';
  if (value.length === 0 || value.length > 1024 || /[\r\n]/.test(value) || value.includes('://')) return 'scalar';
  if (!/[\\/]/.test(value)) return 'scalar';
  if (WINDOWS_ABSOLUTE.test(value) || value.startsWith('\\\\')) return 'path';
  if (value.startsWith('/') && !/\s/.test(value)) return 'path';
  return FILE_NAME.test(value) ? 'path' : 'scalar';
}

/** The last segment of a path, for a chip label. */
export function fileName(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() || path;
}

function comparablePath(path: string): string {
  const slashes = path.replace(/\\/g, '/').replace(/\/+$/, '');
  return WINDOWS_ABSOLUTE.test(slashes) ? slashes.toLowerCase() : slashes;
}

/** Whether two paths name the same file, whichever separators they are written with. */
export function samePath(a: string, b: string): boolean {
  return comparablePath(a) === comparablePath(b);
}

/**
 * The preview a file output of a node opens: the node's preview when it is
 * that file, or when this is the node's only file output (a node may preview
 * its one file through a view made from it). Otherwise none, so a chip never
 * opens the preview of another output.
 */
export function previewForOutput(path: string, preview: string | null, nodePaths: readonly string[]): string | null {
  if (!preview) return null;
  if (samePath(path, preview)) return preview;
  if (nodePaths.some(other => samePath(other, preview))) return null;
  return nodePaths.length === 1 ? preview : null;
}

/** The text a node output shows and copies. */
export function outputText(value: NodeOutputValue): string {
  return value === null ? 'null' : String(value);
}

const FAILURE_PREFIX = /^Execution failed for [^:\s]+: /;

/** A failure reason without the engine's "Execution failed for <node id>: " prefix. */
export function failureReason(error: string): string {
  return error.replace(FAILURE_PREFIX, '').trim();
}

/**
 * The subgraph nodes around the step an event is about, outermost first; empty
 * for a step on the canvas. `scoped_id` ("sub/loop@0003/align") separates them
 * exactly, and a part with an "@" is a pass of a loop or a try/catch. In
 * `subgraph_path` they are joined with dots, which a node id may hold too, so it
 * is read only when there is nothing else.
 */
export function subgraphPathOf(payload: Record<string, unknown>): string[] {
  const { scoped_id: scoped, subgraph_path: path } = payload;
  if (typeof scoped === 'string' && scoped) return scoped.split('/').slice(0, -1).filter(part => !part.includes('@'));
  return typeof path === 'string' ? path.split('.').filter(Boolean) : [];
}

/** The first non-empty line of a failure reason. */
export function firstLine(text: string): string {
  return text.split(/\r?\n/).map(line => line.trim()).find(Boolean) ?? '';
}

// Params objects are replaced, not mutated, when a node is edited, so a hash
// is computed once per params object.
const hashes = new WeakMap<object, string>();

function stableJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableJson).join(',')}]`;
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>;
    // A run's stored workflow went through JSON, which has no undefined.
    return `{${Object.keys(record).filter(key => record[key] !== undefined).sort().map(key => `${JSON.stringify(key)}:${stableJson(record[key])}`).join(',')}}`;
  }
  return JSON.stringify(value) ?? 'null';
}

/** A fingerprint of a node's parameters that does not depend on key order. */
export function nodeParamsHash(node: Pick<WorkflowNode, 'params'>): string {
  const params = node.params ?? {};
  let hash = hashes.get(params);
  if (hash === undefined) {
    hash = stableJson(params);
    hashes.set(params, hash);
  }
  return hash;
}

/** Parameter fingerprints of every node, stored on a run when it is submitted. */
export function workflowParamsHashes(workflow: Pick<Workflow, 'nodes'>): Record<string, string> {
  return Object.fromEntries(workflow.nodes.map(node => [node.id, nodeParamsHash(node)]));
}

export interface NodeResult {
  runId: string;
  status: NodeStatus['status'];
  /** Full reason without the engine prefix; null unless the node failed. */
  error: string | null;
  outputs: Record<string, NodeOutputValue> | null;
  previewPath: string | null;
  /** How often the step took its preview back in this run (RunRecord.preview_retries). */
  previewRetry?: number;
  startedAt: string | null;
  endedAt: string | null;
  cached: boolean;
  skipReason: NodeSkipReason | null;
  /** The node's parameters changed after the run was submitted. */
  stale: boolean;
  /** The node whose failure stopped the run, for a skipped node's explanation. */
  failedNodeId: string | null;
  /**
   * Still running in a run that was stopped: the engine lets a running node
   * finish, so it ends after its run did.
   */
  stopping: boolean;
  /** Running, and not for the first time: which attempt this is. */
  attempt?: NodeStatus['attempt'];
}

const currentParamsAtom = atom(get => {
  const workflow = get(canvasRunScopeAtom).workflow;
  return new Map((workflow?.nodes ?? []).map(node => [node.id, node.params ?? null] as const));
});

const resultSourceAtom = atom(get => ({ run: get(canvasRunAtom), params: get(currentParamsAtom) }));

function resultFor(
  run: RunRecord | null,
  params: ReadonlyMap<string, WorkflowNode['params'] | null>,
  nodeId: string,
): NodeResult | null {
  const node = run?.node_statuses.find(candidate => candidate.node_id === nodeId);
  if (!run || !node || node.status === 'pending') return null;
  const submitted = run.node_params_hash?.[nodeId];
  const current = params.get(nodeId);
  const stale = submitted !== undefined && current !== undefined
    && submitted !== nodeParamsHash({ params: current ?? {} });
  const failed = node.status === 'skipped' && node.skip_reason === 'upstream-failed'
    ? run.node_statuses.find(candidate => candidate.status === 'error')?.node_id ?? null
    : null;
  return {
    runId: run.run_id,
    status: node.status,
    error: node.status === 'error' && node.error ? failureReason(node.error) : null,
    outputs: run.node_outputs?.[nodeId] ?? null,
    previewPath: run.previews?.[nodeId] ?? null,
    previewRetry: run.preview_retries?.[nodeId],
    startedAt: node.started_at ?? null,
    endedAt: node.ended_at ?? null,
    cached: node.status === 'cached',
    skipReason: node.skip_reason ?? null,
    stale,
    failedNodeId: failed,
    stopping: node.status === 'running' && !isActiveRun(run),
    attempt: node.attempt,
  };
}

function sameResult(a: NodeResult | null, b: NodeResult | null): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  return a.runId === b.runId && a.status === b.status && a.error === b.error && a.outputs === b.outputs
    && a.previewPath === b.previewPath && a.previewRetry === b.previewRetry && a.startedAt === b.startedAt && a.endedAt === b.endedAt
    && a.skipReason === b.skipReason && a.stale === b.stale && a.failedNodeId === b.failedNodeId
    && a.stopping === b.stopping && a.attempt === b.attempt;
}

const resultAtoms = new Map<string, Atom<NodeResult | null>>();

/**
 * The result of one node in the run the canvas shows, or null when that run
 * did not reach the node. One shared atom per node id, dropped when no open
 * tab holds the node any more (forgetNodeResultAtoms).
 */
export function nodeResultAtomFamily(nodeId: string): Atom<NodeResult | null> {
  let cached = resultAtoms.get(nodeId);
  if (!cached) {
    cached = selectAtom(resultSourceAtom, ({ run, params }) => resultFor(run, params, nodeId), sameResult);
    resultAtoms.set(nodeId, cached);
  }
  return cached;
}

/** Drops the cached result atoms of these nodes; a node shown again gets a fresh one from the run list. */
export function forgetNodeResultAtoms(nodeIds: Iterable<string>): void {
  for (const nodeId of nodeIds) resultAtoms.delete(nodeId);
}

/** The node whose log popover is open; set by the node menu and by a node's "View log". */
export const nodeLogsTargetAtom = atom<string | null>(null);

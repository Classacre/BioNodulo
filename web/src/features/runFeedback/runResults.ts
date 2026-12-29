// What the last run left on each node: its status, reason, outputs and times,
// read from the run the canvas paints (state/runs canvasRunAtom). Each node
// subscribes to its own slice, so a run event re-renders only the nodes whose
// result changed and never the memoized node body.

import { atom, type Atom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { isFlagOn } from '../../components/canvas/model/nodeFlags';
import { nodePreviewsAtom } from '../../state/nodePreviews';
import { canvasRunAtom, canvasRunScopeAtom, isActiveRun, runsAtom } from '../../state/runs';
import type { NodeOutputValue, NodeSkipReason, NodeStatus, RunRecord, Workflow, WorkflowEdge, WorkflowNode } from '../../types';
import { isDrawingOnly } from '../../utils/drawingOnly';
import { withReadableLinksInside } from '../../utils/workflowEdges';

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

// The folders of a full path, up to the last separator. Not in an address, nor in "a/b" within a sentence.
const FOLDERS = /(?:\b[A-Za-z]:[\\/]|\\\\|(?<![\w:/.\\])\/)(?:[^\\/:*?"<>|\r\n]+[\\/]){2,}/g;

/** A message with the folders of long paths left out, so that a step, which shows its first lines, names the file. */
export function shortPaths(text: string): string {
  return text.replace(FOLDERS, folders => (folders.length > 24 ? `…${folders[folders.length - 1]}` : folders));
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

/**
 * The parameters of a node as far as a run uses them. Those of a subgraph hold
 * the workflow inside it, with the place, size, title and colour of each step:
 * of that only what its steps do and what reaches them counts, at every level.
 */
function usedParams(node: Pick<WorkflowNode, 'type' | 'params'>): Record<string, unknown> {
  const params = node.params ?? {};
  const held = node.type === 'subgraph' ? params.workflow as Partial<Workflow> | null | undefined : undefined;
  if (!Array.isArray(held?.nodes)) return params;
  const { nodes, edges, parameters } = withReadableLinksInside(held as Workflow);
  const all = nodes.filter(Boolean);
  const links = workflowLinksHashes({ nodes: all, edges: edges ?? [] });
  // A note or a frame has no link; a reroute stands between the links of two steps.
  const steps = Object.fromEntries(all.filter(step => links[step.id] || !isDrawingOnly(step))
    .map(step => [step.id, [step.type, usedParams(step), links[step.id]]]));
  return { ...params, workflow: { steps, parameters } };
}

/** A fingerprint of a node's parameters that does not depend on key order. */
export function nodeParamsHash(node: Pick<WorkflowNode, 'type' | 'params'>): string {
  const params = node.params ?? {};
  let hash = hashes.get(params);
  if (hash === undefined) {
    hash = stableJson(usedParams(node));
    hashes.set(params, hash);
  }
  return hash;
}

/** Parameter fingerprints of every node, stored on a run when it is submitted. */
export function workflowParamsHashes(workflow: Pick<Workflow, 'nodes'>): Record<string, string> {
  return Object.fromEntries(workflow.nodes.map(node => [node.id, nodeParamsHash(node)]));
}

/**
 * What reaches each node, stored on a run beside the parameters: the links
 * into it, and whether it was muted or bypassed, which changes what it hands on.
 * An input that gathers takes its values in the order of the list, so the links
 * into one input keep theirs. Ids are compared as text, as the engine does.
 */
export function workflowLinksHashes(workflow: Pick<Workflow, 'nodes' | 'edges'>): Record<string, string> {
  const into = new Map<string, WorkflowEdge[]>();
  for (const edge of workflow.edges) {
    const id = String(edge.to.node);
    const links = into.get(id);
    if (links) links.push(edge); else into.set(id, [edge]);
  }
  return Object.fromEntries(workflow.nodes.map(node => {
    const links = (into.get(String(node.id)) ?? [])
      .sort(({ to: a }, { to: b }) => (a.input < b.input ? -1 : a.input > b.input ? 1 : 0))
      .map(({ from, to }) => `${to.input}<${from.node}:${from.output}`);
    return [node.id, [isFlagOn(node, 'muted') ? 'muted' : isFlagOn(node, 'bypassed') ? 'bypassed' : '', ...links].join('\n')];
  }));
}

const NONE: ReadonlySet<string> = new Set();

/**
 * The nodes whose result in `run` was made before the last change: their
 * parameters or their links are others now, or those of a node before them.
 */
export function staleNodes(run: RunRecord | null | undefined, workflow: Workflow | null): ReadonlySet<string> {
  const { node_params_hash: params, node_links_hash: links } = run ?? {};
  if (!workflow || !(params || links)) return NONE;
  const linksNow = links ? workflowLinksHashes(workflow) : {};
  const stale = new Set<string>();
  const changed = workflow.nodes
    .filter(({ id, ...node }) => (params?.[id] !== undefined && params[id] !== nodeParamsHash(node))
      || (links?.[id] !== undefined && links[id] !== linksNow[id]))
    .map(node => node.id);
  if (changed.length === 0) return NONE;
  const behind = new Map<string, string[]>();
  for (const { from, to } of workflow.edges ?? []) {
    const next = behind.get(from.node);
    if (next) next.push(to.node); else behind.set(from.node, [to.node]);
  }
  for (let id = changed.pop(); id !== undefined; id = changed.pop()) {
    if (stale.has(id)) continue;
    stale.add(id);
    changed.push(...(behind.get(id) ?? []));
  }
  return stale;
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
  /** Made before the last change to the node or to one before it (staleNodes). */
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

const resultSourceAtom = atom(get => {
  const run = get(canvasRunAtom);
  return { run, stale: staleNodes(run, get(canvasRunScopeAtom).workflow) };
});

/** By node id: whether the preview drawn on it was made before the last change. */
export const stalePreviewsAtom = atom((get): ReadonlySet<string> => {
  const { workflow } = get(canvasRunScopeAtom);
  const runs = get(runsAtom);
  // A run of selected nodes leaves the previews of the others to an earlier run.
  const staleIn = new Map<string, ReadonlySet<string>>();
  const stale = new Set<string>();
  for (const [nodeId, { runId }] of Object.entries(get(nodePreviewsAtom))) {
    let nodes = staleIn.get(runId);
    if (!nodes) staleIn.set(runId, nodes = staleNodes(runs.find(run => run.run_id === runId), workflow));
    if (nodes.has(nodeId)) stale.add(nodeId);
  }
  return stale;
});

function resultFor(
  run: RunRecord | null,
  stale: ReadonlySet<string>,
  nodeId: string,
): NodeResult | null {
  const node = run?.node_statuses.find(candidate => candidate.node_id === nodeId);
  if (!run || !node || node.status === 'pending') return null;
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
    stale: stale.has(nodeId),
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
    cached = selectAtom(resultSourceAtom, ({ run, stale }) => resultFor(run, stale, nodeId), sameResult);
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

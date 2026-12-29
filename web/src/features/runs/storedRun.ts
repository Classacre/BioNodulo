// What the engine keeps of a run (GET /api/runs/{id}), read into the run store:
// when a run ends, when the queue was cleared, for the runs a snapshot of the
// queue no longer lists, and for the run the canvas shows after a reload.
// Loaded on first use, after the start.

import { getDefaultStore } from 'jotai';
import { ApiError, apiGet } from '../../api/client';
import { canvasRunAtom, capNodeOutputs, getRuns, isActiveRun, isCloudRun, normalizeNodeStatus, normalizeNodeStatuses, setRuns, updateRun } from '../../state/runs';
import { nodePreviewsAtom } from '../../state/nodePreviews';
import type { NodeOutputValue, NodeStatus, RunRecord } from '../../types';
import { runFeedback } from '../runFeedback/runFeedback';
import { runOutcome, type RunOutcome } from './bindRunEvents';
import { askedRecords, askForMissingAgain, completePreviewRuns, fingerprints, missingRecords, onlyFingerprints, picturesByNode, takeFingerprints } from './previewRecords';
import { loadRunLog, LOG_TAIL_LINES } from './runLogs';

type Stored = Record<string, unknown>;

const store = getDefaultStore();

/** How a step the editor saw running ended when the engine's record of the ended run leaves it out. */
const ENDED_WITH_RUN: Record<RunOutcome, Pick<NodeStatus, 'status' | 'skip_reason'>> = {
  completed: { status: 'completed' },
  error: { status: 'skipped' },
  cancelled: { status: 'skipped', skip_reason: 'cancelled' },
  interrupted: { status: 'skipped', skip_reason: 'interrupted' },
  gone: { status: 'skipped' },
};

function storedRunOf(runId: string): RunRecord | undefined {
  return getRuns().find(run => run.run_id === runId);
}

function serverTime(seconds: unknown): string | undefined {
  return typeof seconds === 'number' && Number.isFinite(seconds) ? new Date(seconds * 1000).toISOString() : undefined;
}

/** The node -> path map of a result's previews or artifacts. */
function pathsByNode(entries: unknown): Record<string, string> {
  const paths: Record<string, string> = {};
  for (const entry of (entries as Array<{ node_id?: string; path?: string }> | undefined) ?? []) {
    if (entry.node_id && entry.path) paths[entry.node_id] = entry.path;
  }
  return paths;
}

/** The size of each file the record lists. */
function sizesByPath(entries: unknown): Record<string, number> {
  const sizes: Record<string, number> = {};
  for (const { path, size } of (entries as Array<{ path?: string; size?: number }> | undefined) ?? []) {
    if (path && typeof size === 'number') sizes[path] = size;
  }
  return sizes;
}

/** The state of every step the record names; its detailed results win over its summary. */
function recordedNodes(data: Stored): { nodes: Map<string, NodeStatus>; outputs: Record<string, Record<string, NodeOutputValue>> } {
  const nodes = new Map(normalizeNodeStatuses(data.node_statuses).map(node => [node.node_id, node]));
  const outputs: Record<string, Record<string, NodeOutputValue>> = {};
  const results = (data.result as Stored | null | undefined)?.node_results;
  for (const [nodeId, raw] of Object.entries(results && typeof results === 'object' ? results : {})) {
    if (!raw || typeof raw !== 'object') continue;
    const node = raw as Stored;
    const normalized = normalizeNodeStatus(node.status);
    if (!normalized) continue;
    const { skip_reason: _previousReason, ...previous } = nodes.get(nodeId) ?? { node_id: nodeId };
    nodes.set(nodeId, { ...previous, ...normalized, ...(typeof node.error === 'string' ? { error: node.error } : {}) });
    const kept = capNodeOutputs(node.outputs);
    if (kept && Object.keys(kept).length > 0) outputs[nodeId] = kept;
  }
  return { nodes, outputs };
}

/**
 * Brings the run's record up to what the engine stored. A step the editor saw
 * running and the record of the ended run leaves out ended with the run; one
 * the record still calls running is finishing in a run that was stopped.
 */
function applyStoredRun(
  runId: string, data: Stored, status: RunRecord['status'], ended?: { outcome: RunOutcome; at: string },
): void {
  const { nodes, outputs } = recordedNodes(data);
  const before = storedRunOf(runId);
  if (ended) {
    for (const node of before?.node_statuses ?? []) {
      if (node.status !== 'running' || nodes.has(node.node_id)) continue;
      nodes.set(node.node_id, { ...node, ...ENDED_WITH_RUN[ended.outcome], ended_at: node.ended_at ?? ended.at });
    }
  }
  const result = data.result as Stored | null | undefined;
  onlyFingerprints.delete(runId);
  updateRun(runId, {
    status,
    ...(ended ? { end_time: ended.at } : {}),
    ...(typeof data.workflow_id === 'string' && data.workflow_id ? { workflow_id: data.workflow_id } : {}),
    node_statuses: [...nodes.values()],
    node_outputs: outputs,
    execution_plan: [...new Set([...(Array.isArray(data.execution_plan) ? data.execution_plan as string[] : []), ...nodes.keys()])],
    previews: pathsByNode(result?.previews),
    pictures: picturesByNode(result?.previews),
    artifacts: pathsByNode(result?.artifacts),
    file_sizes: sizesByPath(result?.artifacts),
    ...(before?.node_params_hash ? {} : fingerprints(data)),
  });
}

// Runs the socket was not there for while they ran: the console lacks lines
// of theirs, which their stored log has once they end.
const missedLines = new Set<string>();

/**
 * Asks the engine about one run and ends its message as the missed events
 * would have. A run seen only through its events has a message but no record
 * here; only its message is ended. `cleared`: the wait list was cleared, which
 * cancels the runs in it without an event of their own; they leave the list
 * and their messages end quietly, as in the editor that cleared it.
 */
export async function readRun(runId: string, { cleared = false } = {}): Promise<void> {
  let data: Stored | null;
  try {
    data = await apiGet<Stored | null>(`/api/runs/${encodeURIComponent(runId)}`);
  } catch (err) {
    // The engine no longer knows the run (its history was cleared, or it is
    // another engine now): close it without a message. Any other failure says
    // nothing about the run; the next snapshot asks again.
    if (!(err instanceof ApiError) || err.status !== 404) return;
    missedLines.delete(runId);
    const run = storedRunOf(runId);
    if (run) {
      // An end its events told stays; only a run without one is closed here.
      const now = new Date().toISOString();
      applyStoredRun(runId, {}, isActiveRun(run) ? 'cancelled' : run.status, { outcome: 'gone', at: isActiveRun(run) ? now : run.end_time ?? now });
    }
    runFeedback.onCleared([runId]);
    return;
  }
  if (!data) return;
  const ended = runOutcome(data.status);
  if (!ended) {
    if (storedRunOf(runId) && (data.status === 'running' || data.status === 'pending')) applyStoredRun(runId, data, data.status);
    return;
  }
  if (cleared && data.status === 'cancelled') {
    setRuns(previous => previous.filter(run => run.run_id !== runId));
    runFeedback.onCleared([runId]);
    return;
  }
  if (storedRunOf(runId)) {
    applyStoredRun(runId, data, ended.status, { outcome: ended.outcome, at: serverTime(data.finished_at) ?? new Date().toISOString() });
    // A run stopped while it waited never wrote a log.
    if (missedLines.delete(runId) && typeof data.started_at === 'number') void loadRunLog(runId, LOG_TAIL_LINES);
  }
  // Then let the stored run name the failed step.
  const error = (data.result as Stored | null | undefined)?.error;
  if (ended.status === 'error' && typeof error === 'string' && error) {
    runFeedback.onRunEvent('queue_error', { run_id: runId, error });
  } else {
    runFeedback.onRunEvent('queue_finish', { run_id: runId, status: data.status });
  }
  runFeedback.onSnapshot(runId);
}

/** The wait list was cleared, here or by another client. The engine names no runs: ask about each one that was waiting. */
export function readClearedQueue(): void {
  const runIds = new Set(getRuns()
    .filter(run => run.status === 'pending' && run.options?.cloud !== true)
    .map(run => run.run_id));
  for (const runId of runFeedback.unfinishedRunIds()) {
    if (runFeedback.phaseOf(runId) === 'queued' && !isCloudRun(runId)) runIds.add(runId);
  }
  for (const runId of runIds) void readRun(runId, { cleared: true });
}

/**
 * The run the canvas shows, when it was submitted before this page was
 * loaded: its outputs, and the parameters it ran with, are only in its
 * record. Nothing about it is news, so it raises no message.
 */
async function completeShownRun(): Promise<void> {
  const run = store.get(canvasRunAtom);
  if (!run || run.options?.cloud === true || askedRecords.get(run.run_id) === 'whole') return;
  const runId = run.run_id;
  if (run.node_params_hash && !onlyFingerprints.has(runId)) return;
  askedRecords.set(runId, 'whole');
  try {
    const data = await apiGet<Stored | null>(`/api/runs/${encodeURIComponent(runId)}`);
    // Deleted from the list while the answer was on its way.
    const now = storedRunOf(runId);
    if (!data || !now) return;
    // It started or ended meanwhile, and its end reads the record itself; what it was made with stays true.
    if (now.status === run.status) applyStoredRun(runId, data, now.status);
    else {
      missingRecords.add(runId);
      await takeFingerprints(runId, data);
    }
  } catch {
    // The statuses are there; the outputs stay unknown.
    missingRecords.add(runId);
  }
}

let watching = false;

/** Completes the run on the canvas, and those its previews come from, now and whenever others take their place. */
export function completeShownRuns(): void {
  askForMissingAgain();
  if (!watching) {
    store.sub(canvasRunAtom, () => { void completeShownRun(); });
    store.sub(nodePreviewsAtom, completePreviewRuns);
  }
  watching = true;
  void completeShownRun();
  completePreviewRuns();
}

/** Lets the message of a run the snapshot listed go on from where the run is now. */
function resumeMessage(run: RunRecord): void {
  const tell = (type: string, payload: Record<string, unknown> = {}) => runFeedback.onRunEvent(type, { run_id: run.run_id, ...payload });
  if (run.status === 'pending') tell('queue_submit');
  else if (run.status === 'cancelled') tell('queue_cancel');
  else if (run.status === 'running') {
    tell('queue_start', { started_at: run.start_time });
    const running = run.node_statuses.filter(node => node.status === 'running').pop();
    const position = running ? run.execution_plan.indexOf(running.node_id) + 1 : 0;
    if (running) {
      tell('node_start', {
        node_id: running.node_id, node_type: running.type,
        progress: position > 0 ? `${position}/${run.execution_plan.length}` : undefined,
      });
    }
  }
}

/**
 * After a snapshot of the queue. The messages of the runs it lists go on, in
 * start order: a waiting run's message counts the runs ahead of it. It says
 * nothing about the runs that ended before it was taken, so every run the
 * editor still follows and the snapshot does not list is read from the engine.
 */
export function followSnapshot(listed: ReadonlySet<string>): void {
  getRuns().filter(run => listed.has(run.run_id)).reverse().forEach(resumeMessage);
  const followed = new Set(runFeedback.unfinishedRunIds());
  for (const run of getRuns()) {
    if (isActiveRun(run) || run.node_statuses.some(node => node.status === 'running')) followed.add(run.run_id);
    if (run.status === 'running') missedLines.add(run.run_id);
  }
  for (const runId of followed) {
    if (isCloudRun(runId)) missedLines.delete(runId);
    else if (!listed.has(runId)) {
      missedLines.add(runId);
      void readRun(runId);
    }
  }
}

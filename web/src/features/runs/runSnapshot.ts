// The engine's snapshot of its queue: sent when the socket opens, and again
// after a drop and in place of a backlog this client was too slow to take. It
// is the authority on which runs wait and run, and on the steps of those runs.

import { isActiveRun, setRuns } from '../../state/runs';
import type { NodeStatus, RunRecord } from '../../types';
import { runRecordsFromQueueAndHistory } from './runActions';

let listed: ReadonlySet<string> = new Set();
let takenAt = NaN;

/**
 * Whether the last snapshot already contains this event: the socket is
 * subscribed a moment before the snapshot is taken, so what happened in
 * between is sent as well, after it.
 */
export function isInSnapshot(runId: string, timestamp: unknown): boolean {
  return listed.has(runId) && Date.parse(String(timestamp)) < takenAt;
}

const listOf = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

/** A step as the snapshot has it, with the times seen live when it is still in the state they belong to. */
function step(node: NodeStatus, seen: NodeStatus | undefined): NodeStatus {
  if (seen?.status === node.status) return { ...seen, ...node };
  return seen?.started_at ? { ...node, started_at: seen.started_at } : node;
}

function restored(known: RunRecord | undefined, run: RunRecord): RunRecord {
  // An end that is known already is newer than the snapshot.
  if (!known || !isActiveRun(known)) return known ?? run;
  const seen = new Map(known.node_statuses.map(node => [node.node_id, node]));
  return {
    ...known,
    workflow_id: run.workflow_id ?? known.workflow_id,
    status: run.status,
    start_time: run.start_time ?? known.start_time,
    // The editor's own plan of a selection is shorter than the engine's, which names every step.
    execution_plan: known.execution_plan.length > 0 ? known.execution_plan : run.execution_plan,
    node_statuses: run.node_statuses.map(node => step(node, seen.get(node.node_id))),
  };
}

/**
 * Replaces the waiting and running runs of the list, and the steps of those
 * runs, by the snapshot's; every other run stays. Resolves to the ids it
 * listed, or null for a backend without a queue.
 */
export function applySnapshot(data: Record<string, unknown>, untitledWorkflowName: string): ReadonlySet<string> | null {
  const queue = data.queue as Record<string, unknown> | null | undefined;
  if (!queue) return null;
  // Newest first, as the list is: the run that starts last leads.
  const inStartOrder = [...listOf(queue.running), ...listOf(queue.pending)];
  const runs = runRecordsFromQueueAndHistory({ pending: inStartOrder }, null, untitledWorkflowName).reverse();
  const ids = new Set(runs.map(run => run.run_id));
  listed = ids;
  takenAt = Date.parse(String(data.timestamp));
  setRuns(previous => {
    const known = new Map(previous.map(run => [run.run_id, run]));
    return [...runs.map(run => restored(known.get(run.run_id), run)), ...previous.filter(run => !ids.has(run.run_id))];
  });
  return ids;
}

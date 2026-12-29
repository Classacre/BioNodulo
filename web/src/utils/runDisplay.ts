// Words, titles and progress figures shown wherever a run is listed (the Runs
// panel, the console, the report picker, run registration fallbacks). One
// table names each run status, so a run reads the same everywhere.

import type { TFunction } from 'i18next';
import type { NodeStatus, ObjectInfo, RunRecord, Workflow } from '../types';
import { formatClock, formatDateClock } from './runTime';

/** How a run is described to people; the engine's own words differ (error, failed, interrupted). */
export type RunDisplayStatus = 'queued' | 'running' | 'finished' | 'failed' | 'cancelled' | 'interrupted' | 'dryRun';

const STATUS_LABEL_KEYS: Record<RunDisplayStatus, string> = {
  queued: 'console.status.queued',
  running: 'console.status.running',
  finished: 'console.status.finished',
  failed: 'console.status.failed',
  cancelled: 'console.status.cancelled',
  interrupted: 'console.status.interrupted',
  dryRun: 'console.status.dryRun',
};

const STATUS_ICONS: Record<RunDisplayStatus, string> = {
  queued: 'clock',
  running: 'spinner',
  finished: 'check',
  failed: 'warning',
  cancelled: 'stop',
  interrupted: 'stop',
  dryRun: 'eye',
};

/**
 * A run's status in the editor's words. A run the engine stopped because it
 * restarted is listed by the engine as cancelled once live and as interrupted
 * from history; its nodes say so either way.
 */
export function runDisplayStatus(run: Pick<RunRecord, 'status' | 'node_statuses'>): RunDisplayStatus {
  const status: string = run.status;
  switch (status) {
    case 'pending':
      return 'queued';
    case 'running':
      return 'running';
    case 'completed':
      return 'finished';
    case 'error':
    case 'failed':
      return 'failed';
    case 'dry_run':
      return 'dryRun';
    case 'interrupted':
      return 'interrupted';
    default:
      return (run.node_statuses ?? []).some(node => node.skip_reason === 'interrupted') ? 'interrupted' : 'cancelled';
  }
}

export function runStatusLabel(t: TFunction, status: RunDisplayStatus): string {
  return t(STATUS_LABEL_KEYS[status]);
}

export function runStatusIcon(status: RunDisplayStatus): string {
  return STATUS_ICONS[status];
}

export function shortRunId(runId: string): string {
  return runId.length > 12 ? `${runId.slice(0, 8)}...${runId.slice(-4)}` : runId;
}

/** When a run started (or, failing that, ended); null when it has neither time. */
export function runStartTime(run: Pick<RunRecord, 'start_time' | 'end_time'>): string | null {
  return run.start_time || run.end_time || null;
}

/** The time of day for a time today, the date and the time for any other day, in the locale's format. */
export function formatRunTime(timestamp: string, locale?: string, now = new Date()): string {
  const date = new Date(timestamp);
  const today = date.getFullYear() === now.getFullYear() && date.getMonth() === now.getMonth()
    && date.getDate() === now.getDate();
  return today ? formatClock(date, locale) : formatDateClock(date, locale);
}

/** '<workflow name> · <local time>', or the name alone for a run that has no time yet. */
export function runTitle(
  run: Pick<RunRecord, 'workflow_name' | 'start_time' | 'end_time'>,
  t: TFunction,
  locale?: string,
  now?: Date,
): string {
  const name = run.workflow_name || t('console.untitledWorkflow');
  const time = runStartTime(run);
  return time ? `${name} · ${formatRunTime(time, locale, now)}` : name;
}

/** How long a finished run took: the reported duration, else its start to its end. */
export function runDurationMs(run: Pick<RunRecord, 'duration_ms' | 'start_time' | 'end_time'>): number | null {
  if (typeof run.duration_ms === 'number' && Number.isFinite(run.duration_ms)) return run.duration_ms;
  const started = Date.parse(run.start_time ?? '');
  const ended = Date.parse(run.end_time ?? '');
  return Number.isFinite(started) && Number.isFinite(ended) && ended >= started ? ended - started : null;
}

/** A node as a run's workflow snapshot or an open tab describes it. */
export interface NodeNaming {
  title?: string;
  type?: string;
}

/**
 * The titles and types of every node of `workflows`, as text: equal for two
 * lists whose nodes are named the same, whatever else was edited. Read it back
 * with nodeNamingsOf.
 */
export function nodeNamingKey(workflows: readonly Pick<Workflow, 'nodes'>[]): string {
  const entries: Array<[string, NodeNaming]> = [];
  for (const wf of workflows) {
    for (const node of wf.nodes || []) {
      if (node.id) entries.push([node.id, { title: node.ui?.title?.trim() || undefined, type: node.type }]);
    }
  }
  return JSON.stringify(entries);
}

export function nodeNamingsOf(key: string): ReadonlyMap<string, NodeNaming> {
  return new Map(JSON.parse(key) as Array<[string, NodeNaming]>);
}

// Node ids are '<type>_<8 hex>' since nodes got short ids, '<type>_<timestamp>'
// before; both end in a suffix that names nothing.
const NODE_ID_SUFFIX = /_(?:[0-9a-f]{8}|\d+)$/i;

function spaced(id: string): string {
  return id.replace(/_+/g, ' ').trim() || id;
}

/**
 * What a node of a run is called: its own title in the run's workflow, else
 * the display name of its type, else its type id (or, without one, its node
 * id) without the numeric suffix and with spaces for underscores.
 */
export function nodeTitle(
  nodeId: string,
  { naming, type, objectInfo }: { naming?: NodeNaming; type?: string; objectInfo?: ObjectInfo } = {},
): string {
  const title = naming?.title?.trim();
  if (title) return title;
  const knownType = naming?.type || type;
  if (knownType) return objectInfo?.[knownType]?.display_name || spaced(knownType);
  const guessed = nodeId.replace(NODE_ID_SUFFIX, '');
  return objectInfo?.[guessed]?.display_name || spaced(guessed);
}

const COMPLETE_NODE_STATUSES = new Set<NodeStatus['status']>(['completed', 'cached', 'skipped']);

export interface RunProgress {
  total: number;
  completed: number;
  running: number;
  pending: number;
  failed: number;
  percent: number;
}

export function progressForRun(run: RunRecord): RunProgress {
  const statuses = Array.isArray(run.node_statuses) ? run.node_statuses : [];
  const total = Math.max(run.execution_plan?.length || 0, statuses.length);
  const completed = statuses.filter(node => COMPLETE_NODE_STATUSES.has(node.status)).length;
  const running = statuses.filter(node => node.status === 'running').length;
  const failed = statuses.filter(node => node.status === 'error').length;
  const pending = Math.max(0, total - completed - running - failed);

  let percent = total > 0 ? Math.round(((completed + running * 0.5) / total) * 100) : 0;
  if (run.status === 'completed') percent = 100;
  if (run.status === 'running' && total === 0) percent = 8;
  if (run.status === 'error' && total === 0) percent = 100;
  if (run.status === 'cancelled') percent = Math.max(percent, 5);

  return { total, completed, running, pending, failed, percent: Math.min(100, Math.max(0, percent)) };
}

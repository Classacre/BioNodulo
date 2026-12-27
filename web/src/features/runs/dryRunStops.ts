// The steps a run would stop at because the workflow's tools are not installed
// (Environment isolation set to Always), as the engine's dry run names them.
// Loaded when a dry run first finds such a step, not when the editor starts.

import i18n from '../../i18n';
import { appendLog } from '../../state/logs';
import { runFeedback } from '../runFeedback/runFeedback';
import '../../i18n/locales/en-surfaces/dryRunStops';
import '../../i18n/locales/en-surfaces/runFeedback';

/** Steps the message names before it only counts them. */
const NAMED_STEPS = 3;

/** What the engine's plan says of one step, as far as it is read here. */
interface PlannedStep {
  node_id: string;
  display_name?: unknown;
  /** The top-level subgraph the step is in, at whatever depth. */
  subgraph_path?: unknown;
  environment_missing: string;
}

export interface DryRunStops {
  /** For the message of the dry run: the first steps by name, then how many more. */
  message: string;
  /** For the console: every step by name. */
  all: string;
  /** The engine's sentence for each step, by its id in the plan. */
  reasons: Record<string, string>;
}

/** A step the run would not execute, or would replay from the cache, is not stopped. */
function wouldStop(node: unknown): node is PlannedStep {
  if (!node || typeof node !== 'object') return false;
  const { node_id, status, cache, environment_missing } = node as Partial<PlannedStep> & {
    status?: unknown; cache?: { hit?: unknown } | null;
  };
  return typeof node_id === 'string' && status === undefined && cache?.hit !== true
    && typeof environment_missing === 'string' && environment_missing !== '';
}

/** A step as the canvas names it; one inside a subgraph behind the subgraph's title. */
function stepName(step: PlannedStep): string {
  const displayName = typeof step.display_name === 'string' ? step.display_name : '';
  const group = typeof step.subgraph_path === 'string' ? step.subgraph_path : '';
  if (!group) return runFeedback.nodeTitle(step.node_id) || displayName || step.node_id;
  const inner = displayName || step.node_id.slice(step.node_id.lastIndexOf('/') + 1);
  return `${runFeedback.nodeTitle(group) || group} / ${inner}`;
}

/** The steps of a dry run's plan the run would stop at, in words; null when there are none. */
export function dryRunStops(nodes: unknown): DryRunStops | null {
  const steps = Array.isArray(nodes) ? nodes.filter(wouldStop) : [];
  if (steps.length === 0) return null;
  const names = steps.map(stepName);
  const say = (shown: string[]) => i18n.t('dryRunStops.message', { count: names.length, names: shown.join(', ') });
  const more = names.length - NAMED_STEPS;
  return {
    message: say(more > 0 ? [...names.slice(0, NAMED_STEPS), i18n.t('runFeedback.more', { count: more })] : names),
    all: say(names),
    reasons: Object.fromEntries(steps.map(step => [step.node_id, step.environment_missing])),
  };
}

/** Writes those steps to the console, and returns what the message of the dry run says about them. */
export function reportDryRunStops(runId: string, nodes: unknown): string | undefined {
  const stops = dryRunStops(nodes);
  if (!stops) return undefined;
  appendLog({
    run_id: runId,
    node_id: 'engine',
    level: 'warn',
    message: stops.all,
    detail: JSON.stringify(stops.reasons, null, 2),
    timestamp: new Date().toISOString(),
  });
  return stops.message;
}

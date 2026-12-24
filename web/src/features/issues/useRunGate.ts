// What a press of Run, Run selected, a sample sheet or Run on Cloud has to get
// past before anything is sent. An input that nothing fills stops every run:
// the press opens Issues, says how many problems to fix and makes the ports
// in question pulse once, and the run is not queued. Tools this computer lacks
// stop only a local run of the whole workflow, with one question: install them
// and run, run anyway (asked again only when the tools change or the page is
// reloaded), or not run. A cloud run, a dry run and a run of a selection or a
// sample sheet are not asked about tools. A run no one pressed (a queue mode
// running after an edit or a finished run) is refused without a word: nothing
// opens, nothing pulses and nothing is asked, since the person is busy editing;
// the top bar and the Issues count already say the workflow cannot run. A
// sample sheet is checked row by row in sheetGate.ts, loaded with the sheet.

import i18n from '../../i18n';
import { toast } from '../../state/notifications';
import type { ObjectInfo, ResolveReport, Workflow } from '../../types';
import { GATED_KINDS, recheckGraph, reportReady, type Issue } from './issuesStore';

/** The fixed id of the gate's message, so a second refused press updates it instead of stacking. */
export const RUN_GATE_TOAST_ID = 'run-gate';

/** What the gate needs to know about the press. */
export interface GatedRun {
  workflow: Workflow;
  /** Run selected: only these nodes, and those they read from, have to be ready. */
  targetNodes?: string[];
  /** 'auto' when a queue mode started the run rather than a press. */
  trigger?: 'auto';
}

/** The issues among `issues` that stop a run. */
export const gatedBlockers = (issues: Issue[]) => issues.filter(issue => GATED_KINDS.has(issue.kind) && issue.severity === 'blocker');

/** The node ids the run executes: the targets and every node upstream of them. */
export function upstreamOf(workflow: Workflow, targets: readonly string[]): Set<string> {
  const scope = new Set(targets);
  const queue = [...targets];
  while (queue.length > 0) {
    const nodeId = queue.pop() as string;
    for (const edge of workflow.edges) {
      if (edge.to.node === nodeId && !scope.has(edge.from.node)) {
        scope.add(edge.from.node);
        queue.push(edge.from.node);
      }
    }
  }
  return scope;
}

/** The blockers that stop this press; the open workflow's are published for the panel and the canvas. */
export function runBlockers(run: GatedRun, objectInfo: ObjectInfo): Issue[] {
  const own = gatedBlockers(recheckGraph(run.workflow, objectInfo));
  if (!run.targetNodes) return own;
  const scope = upstreamOf(run.workflow, run.targetNodes);
  // A node inside a subgraph runs when the subgraph does.
  return own.filter(issue => scope.has(issue.path?.[0] ?? issue.nodeId ?? ''));
}

/**
 * True when nothing stops the press. Otherwise Issues opens, a message says
 * how many problems there are, the ports that need a link pulse, and the
 * first blocker is brought into view when the canvas does not show it
 * (gateRefusal.ts, loaded when a press is first refused); a run no one
 * pressed is only refused.
 */
export async function passesIssueGate(run: GatedRun, objectInfo: ObjectInfo): Promise<boolean> {
  const blockers = runBlockers(run, objectInfo);
  if (blockers.length === 0) {
    toast.dismiss(RUN_GATE_TOAST_ID);
    return true;
  }
  if (run.trigger === 'auto') return false;
  (await import('./gateRefusal')).refuseAtBlockers(blockers, run.workflow, objectInfo);
  return false;
}

/** What the tools step needs from the editor. */
export interface ToolsGateHost {
  objectInfo: ObjectInfo;
  /** What the workflow needs installed on this computer; null when that could not be found out. */
  resolve: (workflow: Workflow) => Promise<ResolveReport | null>;
}

/**
 * True when a local run of `workflow` may be sent as far as its tools go: they
 * are installed, the person installed them now, or chose to run without them
 * (toolsGate.ts, loaded when tools are first missing). A run no one pressed
 * (`trigger` 'auto') asks nothing: it runs only when the person already chose
 * Run anyway, or installs first when the setting says so. Waiting for an
 * install ends, false, when `stopped` settles (Stop) or the person closes the
 * install's progress message; the install goes on.
 */
export async function confirmMissingTools(
  workflow: Workflow, host: ToolsGateHost, trigger?: 'auto', stopped?: Promise<unknown>,
): Promise<boolean> {
  const auto = trigger === 'auto';
  const report = await host.resolve(workflow);
  if (!report) {
    toast.error(i18n.t('resolveReport.checkFailed'));
    return false;
  }
  if (reportReady(report)) return true;
  return (await import('./toolsGate')).settleMissingTools(workflow, host, report, auto, stopped);
}

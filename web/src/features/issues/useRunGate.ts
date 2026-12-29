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
import type { NodeMetadata, ObjectInfo, ResolveReport, Workflow, WorkflowNode } from '../../types';
import { isCheckedNode, nodeTitleOf } from './graphChecks';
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

/** A step of a run whose program may be used for research that is not paid for. */
export interface NonCommercialStep {
  /** The node, with the path through subgraphs the editor shows. */
  nodeId: string;
  /** What the step is called on the canvas. */
  title: string;
  /** Why its program may not be paid for, as the end of "a program that ...". */
  reason: string;
}

/** How deep a subgraph is followed; the engine stops there too. */
const MAX_SUBGRAPH_DEPTH = 10;

/**
 * The steps of `workflow` whose program is licensed for research that is not
 * paid for (`non_commercial` of the catalogue entry), subgraphs included. A
 * step that does not take part in the run is left out, as it is everywhere
 * else.
 */
export function nonCommercialSteps(workflow: Workflow, objectInfo: ObjectInfo): NonCommercialStep[] {
  const found: NonCommercialStep[] = [];
  const visit = (nodes: WorkflowNode[] | undefined, prefix: string, depth: number): void => {
    for (const node of nodes ?? []) {
      const meta: NodeMetadata | null = objectInfo[node.type] ?? node.node_info ?? null;
      if (!isCheckedNode(node, meta)) continue;
      const inner = node.type === 'subgraph'
        ? (node.params?.workflow as { nodes?: WorkflowNode[] } | undefined)
        : undefined;
      if (inner?.nodes) {
        if (depth < MAX_SUBGRAPH_DEPTH) visit(inner.nodes, `${prefix}${node.id}/`, depth + 1);
        continue;
      }
      if (meta?.non_commercial) {
        found.push({ nodeId: `${prefix}${node.id}`, title: nodeTitleOf(node, meta), reason: meta.non_commercial });
      }
    }
  };
  visit(workflow.nodes, '', 0);
  return found;
}

/**
 * True when the cloud may run this workflow. A step whose program is licensed
 * for research that is not paid for stops a cloud run here, and one sentence
 * says which step and why (cloudRunTrouble.ts, loaded with the words); a local
 * run is not touched, since that licence is the person's own. The website
 * refuses the same submission, so this only saves the files their journey.
 */
export async function passesLicenseGate(run: GatedRun, objectInfo: ObjectInfo): Promise<boolean> {
  const steps = nonCommercialSteps(run.workflow, objectInfo);
  if (steps.length === 0) return true;
  if (run.trigger !== 'auto') (await import('../runs/cloudRunTrouble')).tellNonCommercialSteps(steps);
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

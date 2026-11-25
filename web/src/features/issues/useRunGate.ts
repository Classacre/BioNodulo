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
// sample sheet is checked row by row: an input that a column of the sheet
// leaves empty is named by its row and column, since Issues lists the open
// workflow's problems, not the sheet's.

import { getDefaultStore } from 'jotai';
import { environmentInstallAtom, installWorkflowEnvironment } from '../../hooks/workflow/useDependencyInstall';
import i18n from '../../i18n';
import { getSetting } from '../../settings/store';
import { toast } from '../../state/notifications';
import { runQuestionOpenAtom } from '../../state/runAtoms';
import type { ObjectInfo, ResolveReport, Workflow } from '../../types';
import { openPanel } from '../layout/layoutActions';
import { shellLayoutAtom } from '../layout/shellLayout';
import { activeModalAtom, openModal } from '../modals/modalRegistry';
import { checkGraph } from './graphChecks';
import { GATED_KINDS, issueSubgraphTitles, issueViewId, recheckGraph, reportReady, toolIssues, type Issue } from './issuesStore';
import { locateNode } from './locateNode';
import type { MissingToolsChoice } from './MissingToolsDialog';

const store = getDefaultStore();

/** The fixed id of the gate's message, so a second refused press updates it instead of stacking. */
export const RUN_GATE_TOAST_ID = 'run-gate';

/** A row of a sample sheet, as it will run. */
export interface GatedSample {
  workflow: Workflow;
  /** Its place among the sheet's rows, from 0. */
  rowIndex?: number;
  name?: string;
  /** The column of the sheet that set a node's parameter, by "<node id>::<parameter>". */
  columns?: Readonly<Record<string, string>>;
}

/** What the gate needs to know about the press. */
export interface GatedRun {
  workflow: Workflow;
  /** Run selected: only these nodes, and those they read from, have to be ready. */
  targetNodes?: string[];
  /** A sample sheet: each row's workflow is checked as it will run. */
  samples?: GatedSample[];
  /** 'auto' when a queue mode started the run rather than a press. */
  trigger?: 'auto';
}

const gated = (issues: Issue[]) => issues.filter(issue => GATED_KINDS.has(issue.kind) && issue.severity === 'blocker');

/** The node ids the run executes: the targets and every node upstream of them. */
function upstreamOf(workflow: Workflow, targets: readonly string[]): Set<string> {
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
  const own = gated(recheckGraph(run.workflow, objectInfo));
  if (run.samples) {
    const seen = new Map<string, Issue>();
    for (const sample of run.samples) for (const issue of gated(checkGraph(sample.workflow, objectInfo))) seen.set(issue.id, issue);
    return [...seen.values()];
  }
  if (!run.targetNodes) return own;
  const scope = upstreamOf(run.workflow, run.targetNodes);
  // A node inside a subgraph runs when the subgraph does.
  return own.filter(issue => scope.has(issue.path?.[0] ?? issue.nodeId ?? ''));
}

/** What stops one row of a sample sheet and is the sheet's to fix. */
export interface SheetRowProblem {
  /** The row's number in the sheet, from 1. */
  row: number;
  name: string;
  /** The column that left the input empty, when a column set it. */
  column?: string;
  issue: Issue;
}

/**
 * The blockers of a sample sheet's rows, split by who fixes them: an input a
 * column of the sheet sets, or that the open workflow fills and a row does
 * not, is the sheet's (by row, in sheet order); an input the workflow leaves
 * empty and no column sets is the workflow's, listed in Issues.
 */
export function sheetBlockers(samples: readonly GatedSample[], workflow: Workflow, objectInfo: ObjectInfo): {
  rows: SheetRowProblem[];
  workflow: Issue[];
} {
  const own = new Set(gated(checkGraph(workflow, objectInfo)).map(issue => issue.id));
  const rows: SheetRowProblem[] = [];
  const ofWorkflow = new Map<string, Issue>();
  samples.forEach((sample, index) => {
    for (const issue of gated(checkGraph(sample.workflow, objectInfo))) {
      const column = !issue.path?.length && issue.nodeId && issue.input ? sample.columns?.[`${issue.nodeId}::${issue.input}`] : undefined;
      if (column === undefined && own.has(issue.id)) ofWorkflow.set(issue.id, issue);
      else rows.push({ row: (sample.rowIndex ?? index) + 1, name: sample.name ?? sample.workflow.name, column, issue });
    }
  });
  return { rows, workflow: [...ofWorkflow.values()] };
}

/** One line that names a row's problem: the row, the column when one set the input, the node and the input. */
export function sheetProblemText(problem: SheetRowProblem): string {
  const values = {
    row: problem.row, name: problem.name, node: problem.issue.title,
    problem: i18n.t(problem.issue.message.key, problem.issue.message.values),
  };
  return problem.column === undefined
    ? i18n.t('issues.gate.sheetRow', values)
    : i18n.t('issues.gate.sheetCell', { ...values, column: problem.column });
}

/** Makes the ports that need a link pulse once, so the eye finds them. */
function pulseIssuePorts(): void {
  if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
  requestAnimationFrame(() => {
    for (const port of document.querySelectorAll<HTMLElement>('.bio-handle[data-issue]')) {
      if (typeof port.animate === 'function') {
        port.animate([{ scale: '1' }, { scale: '1.9' }, { scale: '1' }], { duration: 650, easing: 'ease-out' });
      }
    }
  });
}

/** How many frames the shell gets to lay out the opened panel (and the canvas to recentre in it) before the canvas is read. */
const LAYOUT_FRAMES = 4;

function afterFrames(count: number, then: () => void): void {
  if (count <= 0) then();
  else requestAnimationFrame(() => afterFrames(count - 1, then));
}

/** The part of the canvas no docked panel lies over, in the window's coordinates. */
function openCanvas(): DOMRect | null {
  const canvas = document.querySelector('.react-flow')?.getBoundingClientRect();
  if (!canvas) return null;
  const { left, right } = store.get(shellLayoutAtom).insets;
  return new DOMRect(canvas.left + left, canvas.top, Math.max(0, canvas.width - left - right), canvas.height);
}

/** Whether the issue's node, or the subgraph node that holds it on the level shown, lies wholly in the open canvas. */
function inSight(issue: Issue): boolean {
  const area = openCanvas();
  const path = issue.path ?? [];
  const viewIds = [issueViewId(issue), ...path.map((_, index) => path.slice(0, index + 1).join('.')).reverse()];
  const drawn = Array.from(document.querySelectorAll<HTMLElement>('.react-flow__node'));
  const element = viewIds.map(id => drawn.find(node => node.dataset.id === id)).find(found => found !== undefined);
  if (!area || !element) return false;
  const box = element.getBoundingClientRect();
  return box.width > 0 && box.left >= area.left && box.right <= area.right && box.top >= area.top && box.bottom <= area.bottom;
}

/**
 * Once Issues is open, brings the first blocker on screen when the canvas
 * left beside the panel does not show it (a narrow window, a graph wider
 * than the canvas): the person sees what the message is about.
 */
function revealFirstBlocker(issue: Issue | undefined): void {
  const nodeId = issue?.nodeId;
  if (!issue || !nodeId) return;
  afterFrames(LAYOUT_FRAMES, () => {
    if (!inSight(issue)) void locateNode({ nodeId, path: issue.path });
  });
}

/**
 * True when nothing stops the press. Otherwise Issues opens, a message says
 * how many problems there are, the ports that need a link pulse, and the
 * first blocker is brought into view when the canvas does not show it; a run
 * no one pressed is only refused.
 */
export function passesIssueGate(run: GatedRun, objectInfo: ObjectInfo): boolean {
  const blockers = runBlockers(run, objectInfo);
  if (blockers.length === 0) {
    toast.dismiss(RUN_GATE_TOAST_ID);
    return true;
  }
  if (run.trigger === 'auto') return false;
  if (run.samples) {
    const sheet = sheetBlockers(run.samples, run.workflow, objectInfo);
    if (sheet.workflow.length === 0) {
      toast.warning(i18n.t('issues.gate.sheetRows', { count: new Set(sheet.rows.map(problem => problem.row)).size }), {
        id: RUN_GATE_TOAST_ID, message: sheetSummary(sheet.rows),
      });
      return false;
    }
    blockers.splice(0, blockers.length, ...sheet.workflow);
  }
  openPanel('issues');
  // The message says what the first problem is and offers to show it.
  const first = blockers[0];
  const firstNode = first.nodeId;
  const lines = [blockerText(first, run.workflow, objectInfo)];
  if (blockers.length > 1) lines.push(i18n.t('issues.gate.more', { count: blockers.length - 1 }));
  toast.warning(i18n.t('issues.gate.fixToRun', { count: blockers.length }), {
    id: RUN_GATE_TOAST_ID,
    message: lines.join('\n'),
    actions: firstNode ? [{
      label: i18n.t('issues.locate'), dismiss: true,
      onClick: () => { void locateNode({ nodeId: firstNode, path: first.path }); },
    }] : undefined,
  });
  pulseIssuePorts();
  revealFirstBlocker(first);
  return false;
}

/** What the gate's message says of a blocker: where it is (a subgraph names itself), the node and the problem. */
function blockerText(issue: Issue, workflow: Workflow, objectInfo: ObjectInfo): string {
  const node = [...issueSubgraphTitles(issue, workflow, objectInfo), issue.title].join(' › ');
  return `${node}: ${i18n.t(issue.message.key, issue.message.values)}`;
}

/** The rows' problems, a line each, as many as a message has room for. */
export const SHEET_PROBLEMS_SHOWN = 3;

export function sheetSummary(rows: readonly SheetRowProblem[]): string {
  const lines = rows.slice(0, SHEET_PROBLEMS_SHOWN).map(sheetProblemText);
  if (rows.length > SHEET_PROBLEMS_SHOWN) lines.push(i18n.t('issues.gate.more', { count: rows.length - SHEET_PROBLEMS_SHOWN }));
  return lines.join('\n');
}

/** Workflows the person chose to run without their missing tools, until the page closes; by workflow and environment. */
const runAnyway = new Set<string>();
/** Workflows whose install on Run failed, by workflow and environment: a run no one pressed does not try it again. */
const installFailed = new Set<string>();

function choiceKey(workflow: Workflow, report: ResolveReport): string {
  return `${workflow.id ?? ''}\u0000${report.env_id ?? ''}`;
}

/** Asks the one question; Cancel when the dialog closes or another takes its place without an answer. */
function askMissingTools(tools: readonly string[], installable: boolean, environmentPresent: boolean): Promise<MissingToolsChoice> {
  return new Promise(resolve => {
    let settled = false;
    let opened = false;
    store.set(runQuestionOpenAtom, true);
    const settle = (choice: MissingToolsChoice) => {
      if (settled) return;
      settled = true;
      stop();
      store.set(runQuestionOpenAtom, false);
      resolve(choice);
    };
    const stop = store.sub(activeModalAtom, () => {
      const current = store.get(activeModalAtom);
      if (current?.id === 'missingTools') opened = true;
      else if (opened) settle('cancel');
    });
    openModal('missingTools', { tools, installable, environmentPresent, onChoice: settle });
  });
}

/** What the tools step needs from the editor. */
export interface ToolsGateHost {
  objectInfo: ObjectInfo;
  /** What the workflow needs installed on this computer; null when that could not be found out. */
  resolve: (workflow: Workflow) => Promise<ResolveReport | null>;
}

/**
 * True when a local run of `workflow` may be sent as far as its tools go: they
 * are installed, the person installed them now, or chose to run without them.
 * A run no one pressed (`trigger` 'auto') asks nothing: it runs only when the
 * person already chose Run anyway, or installs first when the setting says so.
 * Waiting for an install ends, false, when `stopped` settles (Stop) or the
 * person closes the install's progress message; the install goes on.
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
  const key = choiceKey(workflow, report);
  if (runAnyway.has(key)) return true;
  const issues = toolIssues(report, workflow, host.objectInfo);
  const tools = [...new Set(issues.map(issue => issue.title).filter(Boolean))];
  const installOnRun = getSetting('bionodulo.dependencies.installOnRun') && report.installable;
  if (auto && (!installOnRun || installFailed.has(key))) return false;
  const choice = installOnRun ? 'install' : await askMissingTools(tools, report.installable, Boolean(report.env_ready));
  if (choice === 'cancel') return false;
  if (choice === 'runAnyway') {
    runAnyway.add(key);
    return true;
  }
  const installed = await installWorkflowEnvironment(workflow, stopped);
  // The person stopped waiting while the install goes on: nothing failed.
  if (!installed && store.get(environmentInstallAtom)?.workflowId === (workflow.id ?? '')) return false;
  const after = installed ? await host.resolve(workflow) : null;
  if (after && reportReady(after)) {
    installFailed.delete(key);
    return true;
  }
  installFailed.add(key);
  if (!auto) openPanel('issues');
  return false;
}

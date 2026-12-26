// The part of the run gate for tools this computer lacks, loaded when a local
// run first finds some missing: the one question (install them and run, run
// anyway, or not run), the install a press waits for, and what the person
// chose, kept until the page closes.

import { getDefaultStore } from 'jotai';
import { environmentInstallAtom, installWorkflowEnvironment } from '../../hooks/workflow/useDependencyInstall';
import { getSetting } from '../../settings/store';
import { runQuestionOpenAtom } from '../../state/runAtoms';
import type { ResolveReport, Workflow } from '../../types';
import { openPanel } from '../layout/layoutActions';
import { activeModalAtom, openModal } from '../modals/modalRegistry';
import { reportReady, toolIssues } from './issuesStore';
import type { MissingToolsChoice } from './MissingToolsDialog';
import type { ToolsGateHost } from './useRunGate';

const store = getDefaultStore();

/** Workflows the person chose to run without their missing tools, until the page closes; by workflow and environment. */
const runAnyway = new Set<string>();
/** Workflows whose install on Run failed, by workflow and environment: a run no one pressed does not try it again. */
const installFailed = new Set<string>();

function choiceKey(workflow: Workflow, report: ResolveReport): string {
  return `${workflow.id ?? ''}\u0000${report.env_id ?? ''}`;
}

/** Asks the one question; Cancel when the dialog closes or another takes its place without an answer. */
function askMissingTools(tools: readonly string[], report: ResolveReport): Promise<MissingToolsChoice> {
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
    openModal('missingTools', {
      tools,
      installable: report.installable,
      environmentPresent: Boolean(report.env_ready),
      unproven: Boolean(report.own_platform),
      refused: report.refused_tools,
      onChoice: settle,
    });
  });
}

/** confirmMissingTools of useRunGate.ts for a report that is not ready. */
export async function settleMissingTools(
  workflow: Workflow, host: ToolsGateHost, report: ResolveReport, auto: boolean, stopped?: Promise<unknown>,
): Promise<boolean> {
  const key = choiceKey(workflow, report);
  if (runAnyway.has(key)) return true;
  const issues = toolIssues(report, workflow, host.objectInfo);
  const tools = [...new Set(issues.map(issue => issue.title).filter(Boolean))];
  const installOnRun = getSetting('bionodulo.dependencies.installOnRun') && report.installable;
  if (auto && (!installOnRun || installFailed.has(key))) return false;
  const choice = installOnRun ? 'install' : await askMissingTools(tools, report);
  if (choice === 'cancel') return false;
  if (choice === 'runAnyway') {
    runAnyway.add(key);
    return true;
  }
  const installed = await installWorkflowEnvironment(workflow, stopped);
  // The person stopped waiting while the install goes on: nothing failed.
  if (!installed && store.get(environmentInstallAtom)?.workflowId === (workflow.id ?? '')) return false;
  // Also after a failed install: Issues then shows what the solver refused.
  const after = await host.resolve(workflow);
  if (installed && after && reportReady(after)) {
    installFailed.delete(key);
    return true;
  }
  installFailed.add(key);
  if (!auto) openPanel('issues');
  return false;
}

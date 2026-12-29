import { getDefaultStore } from 'jotai';
import i18n from '../../i18n';
import { cancelRunQuestion, createCancelRunsHandler } from '../../features/runs/runActions';
import { environmentInstallAtom } from '../../hooks/workflow/useDependencyInstall';
import { ownRunIdsAtom } from '../../features/runs/runOwnership';
import { activeRunAtom, activeRunsOfWorkflow } from '../../features/runs/runProgress';
import { haltSubmission, runsLeftToSend } from '../../features/runs/runSubmission';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import { confirmDialog } from '../../state/dialogs';
import { runUploadingAtom } from '../../state/runAtoms';
import { canvasRunScopeAtom, getRuns, updateRun } from '../../state/runs';
import type { RunRecord } from '../../types';
import { canSubmitRun, getCommandContext, type CommandContext } from '../context';
import type { Command } from '../registry';

const store = getDefaultStore();

/** A run that has been going this long asks before it is stopped: stopping loses its work. */
export const CONFIRM_STOP_AFTER_MS = 60_000;

/**
 * A field of a node on the canvas (a parameter, a note's text). Run and Stop
 * take their keys there; elsewhere, in the assistant's chat or a search box,
 * Enter already does something else.
 */
export function isNodeField(field: HTMLElement): boolean {
  return field.closest('.react-flow__node') !== null;
}

/** A parameter field of the Inspector, which hands its value to the workflow when it is left, as a node's does. */
export function isInspectorField(field: HTMLElement): boolean {
  return field.closest('.right-dock[data-dock="inspector"]') !== null;
}

function focusedField(accept: (field: HTMLElement) => boolean): HTMLElement | null {
  const active = typeof document === 'undefined' ? null : document.activeElement;
  if (!(active instanceof HTMLElement) || !accept(active)) return null;
  const tag = active.tagName.toLowerCase();
  const editable = tag === 'input' || tag === 'textarea' || tag === 'select' || active.isContentEditable;
  return editable ? active : null;
}

/**
 * Blurs a field `accept` takes that is still being edited, which is when it
 * hands its value to the workflow, and resolves once the editor has rendered
 * that change. Null, at once, when no such field has the focus.
 */
export function commitFocusedField(accept: (field: HTMLElement) => boolean): Promise<void> | null {
  const field = focusedField(accept);
  if (!field) return null;
  field.blur();
  return new Promise(resolve => setTimeout(resolve, 0));
}

/**
 * Run the open workflow. A node field still being edited is committed first,
 * so the run submits what the person sees. Resolves to the ids of the runs
 * this press started.
 */
export async function runWorkflowCommittingFields(ctx: CommandContext): Promise<string[]> {
  const committing = commitFocusedField(isNodeField);
  if (!committing) return (await ctx.services.runWorkflow()) ?? [];
  await committing;
  const latest = getCommandContext();
  return latest && canSubmitRun(latest) ? (await latest.services.runWorkflow()) ?? [] : [];
}

function runningLong(run: RunRecord, now: number): boolean {
  const startedAt = run.start_time ? Date.parse(run.start_time) : NaN;
  return run.status === 'running' && Number.isFinite(startedAt) && now - startedAt > CONFIRM_STOP_AFTER_MS;
}

/** Waiting runs first, so none of them starts when a running one ends. */
function stopOrder(runs: RunRecord[]): RunRecord[] {
  return [...runs.filter(run => run.status !== 'running'), ...runs.filter(run => run.status === 'running')];
}

/**
 * Stop the open workflow: every run of it that this person started and that is
 * waiting or going, through the same action as the Runs panel's cancel button,
 * and the runs of a batch not sent yet. Someone else's run is cancelled in the
 * Runs panel only. Only a run that has been going for over a minute asks, and
 * it asks before anything is stopped, naming how many runs go: declining
 * leaves the whole batch as it was and lets it go on being sent. Once Stop
 * goes ahead no run of the batch is sent any more, and the runs admitted
 * meanwhile (while the question was open, or the one on its way) are
 * cancelled too. Stopping several runs gives one message that counts them.
 */
export async function stopActiveRun(now: number = Date.now()): Promise<void> {
  const active = store.get(activeRunAtom);
  if (!active?.workflow_id) {
    // No run yet: a press of the open workflow may still be waiting (for its tools, or for the upload of its files).
    const open = store.get(canvasRunScopeAtom).workflow?.id;
    if (open) haltSubmission(open);
    return;
  }
  const workflowId = active.workflow_id;
  const ownActive = () => activeRunsOfWorkflow(getRuns(), workflowId, store.get(ownRunIdsAtom));
  const runs = ownActive();
  // The runs of a batch are named after their place in it; the question and the message are about all of them.
  const workflowName = store.get(canvasRunScopeAtom).workflow?.name || active.workflow_name || active.run_id;
  const asking = runs.find(run => runningLong(run, now));
  if (asking) {
    const count = runs.length + runsLeftToSend(workflowId);
    const question = count > 1 ? {
      title: i18n.t('console.actions.cancelRunsTitle'),
      message: i18n.t('console.actions.cancelRunsMessage', { count, name: workflowName }),
      confirmLabel: i18n.t('console.actions.cancelRunsConfirm'),
      tone: 'danger' as const,
    } : cancelRunQuestion(asking);
    if (!await confirmDialog(question)) return;
  }
  const sent = haltSubmission(workflowId);
  const first = ownActive();
  const firstIds = new Set(first.map(run => run.run_id));
  const later = sent?.then(() => stopOrder(ownActive().filter(run => !firstIds.has(run.run_id))));
  await createCancelRunsHandler({ updateRun, workflowName })(stopOrder(first), later);
}

/** A press of Run on the open workflow is out with no run yet: it waits for its tools to be installed, or its files to be uploaded. */
function pressWaiting(ctx: CommandContext): boolean {
  const open = store.get(canvasRunScopeAtom).workflow?.id;
  return ctx.submittingRun && Boolean(open)
    && (store.get(environmentInstallAtom)?.workflowId === open || store.get(runUploadingAtom) === open);
}

export const RUN_CONTROL_COMMANDS: Command[] = [
  {
    id: 'run.stop',
    titleKey: 'commandPalette.commands.runs.stop',
    descriptionKey: 'commandPalette.commands.runs.stopDescription',
    group: COMMAND_GROUPS.Workflow,
    icon: 'stop',
    defaultBinding: 'Mod+Alt+Enter',
    allowInInputs: isNodeField,
    allowRepeat: false,
    // Read at the moment it is asked: the run list changes without the shell rendering.
    enabled: ctx => !ctx.readOnlyViewer && (store.get(activeRunAtom) !== null || pressWaiting(ctx)),
    run: () => stopActiveRun(),
  },
];

import { getDefaultStore } from 'jotai';
import type { TFunction } from 'i18next';
import i18n from '../../i18n';
import { createCancelRunHandler } from '../../features/runs/runActions';
import { ownRunIdsAtom } from '../../features/runs/runOwnership';
import { activeRunAtom, activeRunsOfWorkflow } from '../../features/runs/runProgress';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import { confirmDialog } from '../../state/dialogs';
import { getRuns, updateRun } from '../../state/runs';
import type { RunRecord } from '../../types';
import { makeConsoleActionCopy } from '../../utils/consoleActionCopy';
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

function focusedNodeField(): HTMLElement | null {
  const active = typeof document === 'undefined' ? null : document.activeElement;
  if (!(active instanceof HTMLElement) || !isNodeField(active)) return null;
  const tag = active.tagName.toLowerCase();
  const editable = tag === 'input' || tag === 'textarea' || tag === 'select' || active.isContentEditable;
  return editable ? active : null;
}

/**
 * Run the open workflow. A node field still being edited is blurred first,
 * which is when it hands its value to the workflow, and the run waits for the
 * editor to render that change so it submits what the person sees.
 */
export async function runWorkflowCommittingFields(ctx: CommandContext): Promise<void> {
  const field = focusedNodeField();
  if (!field) {
    await ctx.services.runWorkflow();
    return;
  }
  field.blur();
  await new Promise(resolve => setTimeout(resolve, 0));
  const latest = getCommandContext();
  if (latest && canSubmitRun(latest)) await latest.services.runWorkflow();
}

function runningLong(run: RunRecord, now: number): boolean {
  const startedAt = run.start_time ? Date.parse(run.start_time) : NaN;
  return run.status === 'running' && Number.isFinite(startedAt) && now - startedAt > CONFIRM_STOP_AFTER_MS;
}

/**
 * Stop the open workflow: every run of it that this person started and that is
 * waiting or going, through the same action as the Runs panel's cancel button.
 * Someone else's run is cancelled in the Runs panel only. The waiting runs go
 * first, so none of them starts when the running one ends. Only a run that has
 * been going for over a minute asks, and it asks before anything is cancelled:
 * declining leaves the whole batch as it was.
 */
export async function stopActiveRun(now: number = Date.now()): Promise<void> {
  const active = store.get(activeRunAtom);
  if (!active) return;
  const runs = activeRunsOfWorkflow(getRuns(), active.workflow_id, store.get(ownRunIdsAtom));
  const copy = makeConsoleActionCopy(i18n.t.bind(i18n) as TFunction);
  const asking = runs.find(run => runningLong(run, now));
  if (asking && !await confirmDialog(copy.cancelRunDialog(asking))) return;
  const cancel = createCancelRunHandler({ consoleActionCopy: copy, updateRun });
  const waiting = runs.filter(run => run.status !== 'running');
  const going = runs.filter(run => run.status === 'running');
  for (const run of [...waiting, ...going]) await cancel(run, { confirm: false });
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
    enabled: ctx => !ctx.readOnlyViewer && store.get(activeRunAtom) !== null,
    run: () => stopActiveRun(),
  },
];

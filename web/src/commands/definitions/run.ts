import { apiPost } from '../../api/client';
import i18n from '../../i18n';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import { getSetting } from '../../settings/store';
import { isDesktopApp } from '../../utils/appUpdate';
import { canSubmitRun, hasSteps, hostOnly, type CommandContext } from '../context';
import type { Command } from '../registry';
import { isNodeField, runWorkflowCommittingFields } from './runControl';

/** A run of the whole open workflow: allowed now, and there is something in it to run. */
function canRunWorkflow(ctx: CommandContext): boolean {
  return canSubmitRun(ctx) && hasSteps(ctx);
}

export const RUN_COMMANDS: Command[] = [
  {
    id: 'workflow.run',
    titleKey: 'commandPalette.commands.workflow.run',
    description: (ctx, t) => ctx.services.getActiveWorkflow().name || t('commandPalette.commands.workflow.currentWorkflow'),
    group: COMMAND_GROUPS.Workflow,
    // Ctrl+R reloads a browser tab. The desktop app has no page to reload, so
    // the key it always had keeps running there.
    defaultBinding: 'Mod+Enter',
    get altBindings() {
      return isDesktopApp() ? ['Mod+R'] : undefined;
    },
    allowInInputs: isNodeField,
    // A held key must not submit a run per auto-repeat (cloud runs are billed).
    allowRepeat: false,
    enabled: canRunWorkflow,
    run: runWorkflowCommittingFields,
  },
  {
    // A cloud run always executes the whole workflow, so there is nothing to
    // offer in the cloud editor.
    id: 'workflow.runSelected',
    titleKey: 'commandPalette.commands.workflow.runSelected',
    descriptionKey: 'commandPalette.commands.workflow.runSelectedDescription',
    group: COMMAND_GROUPS.Workflow,
    when: hostOnly,
    allowRepeat: false,
    enabled: ctx => canSubmitRun(ctx) && ctx.hasSelection,
    run: ctx => { ctx.canvas?.executeSelected(); },
  },
  {
    // From an editor that runs on this machine: send the open workflow to
    // BioNodulo Cloud instead. The cloud editor's Run already does that.
    id: 'workflow.runOnCloud',
    titleKey: 'topbar.runOnCloud',
    group: COMMAND_GROUPS.Workflow,
    icon: 'server',
    when: hostOnly,
    allowRepeat: false,
    enabled: canRunWorkflow,
    run: ctx => ctx.services.runOnCloud(),
  },
];

/** Batch, cache and queue commands; listed after the workflow file commands. */
export const RUN_SUPPORT_COMMANDS: Command[] = [
  {
    id: 'workflow.batchSheet',
    titleKey: 'commandPalette.commands.workflow.batchSheet',
    descriptionKey: 'commandPalette.commands.workflow.batchSheetDescription',
    group: COMMAND_GROUPS.Workflow,
    allowRepeat: false,
    enabled: canRunWorkflow,
    run: ctx => ctx.services.openDialog('batchSheet'),
  },
  {
    id: 'cache.toggle',
    titleKey: 'commandPalette.commands.cache.toggle',
    group: COMMAND_GROUPS.Workflow,
    keywords: ['toggle execution cache'],
    when: hostOnly,
    checked: () => getSetting('bionodulo.cacheEnabled'),
    run: ctx => ctx.services.toggleSetting('bionodulo.cacheEnabled'),
  },
  {
    id: 'cache.clear',
    titleKey: 'commandPalette.commands.cache.clear',
    group: COMMAND_GROUPS.Workflow,
    when: hostOnly,
    run: async () => {
      try {
        const data = await apiPost<{ entries_deleted?: number }>('/api/cache/clear');
        toast.success(i18n.t('settings.cache.clearedTitle'), {
          message: i18n.t('settings.cache.entriesDeleted', { count: data.entries_deleted || 0 }),
        });
      } catch (err) {
        logError('app.cache.clear', err);
        toast.error(i18n.t('settings.cache.clearFailed'), { message: err instanceof Error ? err.message : String(err) });
      }
    },
  },
  {
    id: 'queue.clear',
    titleKey: 'commandPalette.commands.queue.clear',
    group: COMMAND_GROUPS.Workflow,
    when: hostOnly,
    run: ctx => ctx.services.clearQueue(),
  },
];

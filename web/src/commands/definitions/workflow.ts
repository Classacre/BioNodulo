import i18n from '../../i18n';
import { COMMAND_GROUPS, openCommandPalette } from '../../state/commandPalette';
import { alertDialog } from '../../state/dialogs';
import { toast } from '../../state/notifications';
import { suggestWorkflowName } from '../../utils/workflowNaming';
import { isDesktop } from '../../desktop/host';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';
import { buildShareUrl } from '../../utils/workflowShare';
import type { Command } from '../registry';
import { SNIPPET_PROVIDER_ID } from '../snippetPaletteProvider';

export const WORKFLOW_COMMANDS: Command[] = [
  {
    id: 'canvas.group',
    titleKey: 'canvas.group.create',
    descriptionKey: 'canvas.group.createDescription',
    group: COMMAND_GROUPS.Workflow,
    defaultBinding: 'Mod+G',
    scope: 'canvas',
    // Holding the key must not wrap the fresh group in another group.
    allowRepeat: false,
    enabled: ctx => ctx.hasSelection,
    run: ctx => { ctx.canvas?.createGroupFromSelection(); },
  },
  {
    // From a frame's context menu: that frame; otherwise every selected frame.
    id: 'canvas.ungroup',
    titleKey: 'canvas.group.ungroup',
    group: COMMAND_GROUPS.Workflow,
    defaultBinding: 'Mod+Shift+G',
    scope: 'canvas',
    allowRepeat: false,
    enabled: ctx => (ctx.canvas?.getSelectedFrameIds().length ?? 0) > 0,
    run: (ctx, args) => {
      const nodeId = (args as { nodeId?: unknown } | undefined)?.nodeId;
      if (typeof nodeId === 'string') ctx.canvas?.actions.ungroup(nodeId);
      else ctx.canvas?.ungroupSelection();
    },
  },
  {
    // As Ungroup: the frame a menu was opened on, otherwise every selected frame.
    id: 'canvas.fitFrame',
    titleKey: 'canvas.group.fit',
    group: COMMAND_GROUPS.Workflow,
    icon: 'maximize',
    scope: 'canvas',
    enabled: ctx => !ctx.readOnlyViewer && (ctx.canvas?.getSelectedFrameIds().length ?? 0) > 0,
    run: (ctx, args) => {
      const nodeId = (args as { nodeId?: unknown } | undefined)?.nodeId;
      ctx.canvas?.actions.fitFrames(typeof nodeId === 'string' ? [nodeId] : ctx.canvas.getSelectedFrameIds());
    },
  },
  {
    id: 'workflow.saveSnippet',
    titleKey: 'snippets.savePromptTitle',
    descriptionKey: 'snippets.saveCommandDescription',
    group: COMMAND_GROUPS.Workflow,
    // A snippet is made of the selection, as Run selected runs it.
    enabled: ctx => ctx.hasSelection,
    run: ctx => ctx.services.saveSnippet(),
  },
  {
    // The palette, listing the saved snippets to search and choose from.
    id: 'workflow.insertSnippet',
    titleKey: 'snippets.insertCommandLabel',
    descriptionKey: 'snippets.insertCommandDescription',
    group: COMMAND_GROUPS.Workflow,
    run: ctx => {
      if (!ctx.services.listSnippets().length) {
        toast.info(i18n.t('snippets.emptyLibrary'));
        return;
      }
      openCommandPalette(SNIPPET_PROVIDER_ID);
    },
  },
  {
    id: 'workflow.doctor',
    titleKey: 'commandPalette.commands.workflow.doctor',
    descriptionKey: 'commandPalette.commands.workflow.doctorDescription',
    group: COMMAND_GROUPS.Workflow,
    run: ctx => ctx.services.openDialog('doctor'),
  },
  {
    id: 'workflow.copyShareUrl',
    titleKey: 'commandPalette.commands.share.copyUrl',
    descriptionKey: 'commandPalette.commands.share.copyUrlDescription',
    group: COMMAND_GROUPS.Workflow,
    run: async ctx => {
      const built = await buildShareUrl(ctx.services.getActiveWorkflow(), ctx.services.nodeCatalog()).catch(error => {
        notifyCodeLoadFailure(error);
        return null;
      });
      if (!built) {
        toast.error(i18n.t('workflowShare.copyUrlBuildError'));
        return;
      }
      const { url, leftOut } = built;
      if (url.length > 32_000) {
        toast.warning(i18n.t('workflowShare.copyUrlTooLarge'), { message: i18n.t('workflowShare.copyUrlTooLargeMessage') });
      }
      try {
        await navigator.clipboard.writeText(url);
        const size = new Intl.NumberFormat(i18n.language, {
          minimumFractionDigits: 1,
          maximumFractionDigits: 1,
        }).format(url.length / 1024);
        toast.success(i18n.t('workflowShare.copyUrlCopied'), {
          message: i18n.t(leftOut ? 'workflowShare.copyUrlWithoutPasswords' : 'workflowShare.copyUrlSizeKB', { size }),
        });
      } catch {
        // Some browsers block clipboard writes that do not come from a user
        // gesture; show the URL so it can still be copied by hand.
        await alertDialog({ title: i18n.t('workflowShare.copyUrlDialogTitle'), message: url });
      }
    },
  },
  {
    id: 'workflow.autoName',
    titleKey: 'commandPalette.commands.workflow.autoName',
    descriptionKey: 'commandPalette.commands.workflow.autoNameDescription',
    group: COMMAND_GROUPS.Workflow,
    // What it does is rename the tab; the palette should find it by that word.
    keywords: ['rename'],
    run: ctx => {
      const suggestion = suggestWorkflowName(ctx.services.getActiveWorkflow());
      if (!suggestion) {
        toast.info(i18n.t('workflowNaming.toast.needsNodes'));
        return;
      }
      ctx.services.renameActiveWorkflow(suggestion);
      toast.success(i18n.t('workflowNaming.toast.renamed'), { message: suggestion });
    },
  },
  {
    id: 'workflow.export',
    titleKey: 'commandPalette.commands.workflow.export',
    group: COMMAND_GROUPS.Workflow,
    defaultBinding: 'Mod+E',
    run: ctx => ctx.services.openDialog('export'),
  },
  {
    // The tab bar's "+" makes a blank workflow, so this is the only way to
    // reach the picker for an existing one. The picker lists the account's
    // cloud workflows, so only the cloud editor offers it.
    id: 'workflow.open',
    titleKey: 'topbar.openWorkflow',
    group: COMMAND_GROUPS.Workflow,
    when: ctx => ctx.editorMode,
    run: ctx => ctx.services.openDialog('openWorkflow'),
  },
  {
    // The start card calls it "Open a workflow file", and a person who looks for that finds it by these words.
    id: 'workflow.import',
    titleKey: 'commandPalette.commands.workflow.import',
    descriptionKey: 'emptyCanvas.openFile',
    group: COMMAND_GROUPS.Workflow,
    keywords: ['open', 'open workflow', 'open file', 'open a file', 'load workflow'],
    defaultBinding: 'Mod+I',
    run: ctx => ctx.services.openDialog('import'),
  },
  {
    id: 'workflow.new',
    titleKey: 'commandPalette.commands.workflow.newTab',
    group: COMMAND_GROUPS.Workflow,
    run: ctx => ctx.services.newWorkflow(),
  },
  {
    // Browsers keep Ctrl+W for closing their own tab, so only the desktop app has the key.
    id: 'workflow.closeTab',
    titleKey: 'commandPalette.commands.workflow.closeTab',
    group: COMMAND_GROUPS.Workflow,
    get defaultBinding() {
      return isDesktop() ? 'Mod+W' : undefined;
    },
    allowRepeat: false,
    run: ctx => ctx.services.closeActiveWorkflow(),
  },
  {
    id: 'workflow.duplicateTab',
    titleKey: 'workflowTabs.duplicateCurrent',
    group: COMMAND_GROUPS.Workflow,
    run: ctx => ctx.services.duplicateActiveWorkflow(),
  },
];

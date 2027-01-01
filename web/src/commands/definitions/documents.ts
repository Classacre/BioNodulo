// Commands about the open workflows as documents: save a copy (Ctrl+S),
// reopen what was closed and list it, and the two ways out of a save that
// someone else overtook (a newer cloud revision, or a newer version another
// window of the local editor stored). The tab strip and the File menu name
// them by id.

import i18n from '../../i18n';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import { isDesktop } from '../../desktop/host';
import { getMcpRuntime } from '../../mcp/runtime';
import { getCommandContext, type CommandContext } from '../context';
import type { PaletteProvider, PaletteRow } from '../paletteProviders';
import type { Command } from '../registry';
import { commitFocusedField, isInspectorField, isNodeField } from './runControl';

/** The tab a command was opened for (a tab's menu passes `{ id }`), else the open one. */
function targetId(ctx: CommandContext, args: unknown): string | null {
  const id = (args as { id?: unknown } | undefined)?.id;
  return typeof id === 'string' ? id : ctx.activeWorkflowId;
}

export const DOCUMENT_COMMANDS: Command[] = [
  {
    // The local editor keeps every tab in this browser as it is edited, so
    // what a person asks for with Ctrl+S is a file: the same JSON as the
    // export. The cloud editor saves to the workflow's row, now.
    id: 'workflow.saveCopy',
    get titleKey() {
      return getCommandContext()?.editorMode
        ? 'commandPalette.commands.workflow.saveNow' : 'commandPalette.commands.workflow.saveCopy';
    },
    descriptionKey: 'commandPalette.commands.workflow.saveCopyDescription',
    group: COMMAND_GROUPS.Workflow,
    keywords: ['save', 'download', 'json'],
    defaultBinding: 'Mod+S',
    // Also from a field: what is still being typed in a node's or the
    // Inspector's field is committed first, so the file holds what is on screen.
    allowInInputs: true,
    allowRepeat: false,
    run: (ctx, args) => {
      const id = targetId(ctx, args);
      if (!id) return;
      const committing = commitFocusedField(field => isNodeField(field) || isInspectorField(field));
      if (!committing) return ctx.services.saveCopy(id);
      return committing.then(() => (getCommandContext() ?? ctx).services.saveCopy(id));
    },
  },
  {
    // Browsers keep Ctrl+Shift+T for their own tabs, so only the desktop app
    // has the key; elsewhere it is in the File menu and the palette.
    id: 'tabs.reopenClosed',
    titleKey: 'commandPalette.commands.tabs.reopenClosed',
    descriptionKey: 'commandPalette.commands.tabs.reopenClosedDescription',
    group: COMMAND_GROUPS.Workflow,
    get defaultBinding() {
      return isDesktop() ? 'Mod+Shift+T' : undefined;
    },
    allowRepeat: false,
    enabled: ctx => ctx.services.closedTabs().length > 0,
    run: ctx => ctx.services.reopenClosedTab(),
  },
  {
    // Every closed workflow, how many there are, Reopen and Remove each.
    id: 'tabs.recentlyClosed',
    titleKey: 'commandPalette.commands.tabs.recentlyClosed',
    descriptionKey: 'commandPalette.commands.tabs.recentlyClosedDescription',
    group: COMMAND_GROUPS.Workflow,
    keywords: ['closed', 'reopen', 'remove'],
    enabled: ctx => ctx.services.closedTabs().length > 0,
    run: ctx => ctx.services.openDialog('recentlyClosed'),
  },
  {
    // The states the open workflow had before. An MCP host reaches none.
    id: 'workflow.versions',
    titleKey: 'versions.title',
    descriptionKey: 'versions.description',
    group: COMMAND_GROUPS.Workflow,
    icon: 'clock',
    keywords: ['history', 'restore', 'go back', 'snapshot'],
    when: () => !getMcpRuntime(),
    run: ctx => ctx.services.openDialog('versions'),
  },
  {
    // Who changed what in the open workflow, and what an AI did; also inside a chat.
    id: 'workflow.audit',
    titleKey: 'auditLog.title',
    descriptionKey: 'auditLog.description',
    group: COMMAND_GROUPS.Workflow,
    icon: 'activity',
    keywords: ['audit', 'history', 'changes', 'who', 'AI'],
    run: ctx => ctx.services.openDialog('audit'),
  },
  {
    id: 'workflow.loadLatest',
    get titleKey() {
      return getCommandContext()?.editorMode === false ? 'workflowTabs.loadOtherWindow' : 'cloudSave.loadLatest';
    },
    group: COMMAND_GROUPS.Workflow,
    palette: false,
    bindable: false,
    run: (ctx, args) => {
      const id = targetId(ctx, args);
      if (id) return ctx.services.loadLatest(id);
    },
  },
  {
    id: 'workflow.saveMineAsCopy',
    get titleKey() {
      return getCommandContext()?.editorMode === false ? 'workflowTabs.keepMineAsCopy' : 'cloudSave.saveAsCopy';
    },
    group: COMMAND_GROUPS.Workflow,
    palette: false,
    bindable: false,
    run: (ctx, args) => {
      const id = targetId(ctx, args);
      if (id) return ctx.services.saveMineAsCopy(id);
    },
  },
];

const MAX_PALETTE_ROWS = 20;

/** "Reopen" rows, one per remembered closed tab, newest first; they list with the workflows. */
export const RECENTLY_CLOSED_PROVIDER: PaletteProvider = {
  id: 'recentlyClosed',
  groupKey: 'commandPalette.groups.recentlyClosed',
  search(query, ctx, t) {
    const needle = query.trim().toLowerCase();
    const rows: PaletteRow[] = [];
    for (const entry of ctx.services.closedTabs().slice(0, MAX_PALETTE_ROWS)) {
      const label = t('commandPalette.reopenClosedWorkflow', { name: entry.name });
      const description = t('commandPalette.closedAt', {
        time: new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium', timeStyle: 'short' }).format(entry.closedAt),
      });
      if (needle && !`${label} ${entry.name} ${t('commandPalette.groups.recentlyClosed')}`.toLowerCase().includes(needle)) continue;
      rows.push({ id: `closed.${entry.key}`, label, description, run: () => ctx.services.reopenClosedTab(entry.key) });
    }
    return rows;
  },
};

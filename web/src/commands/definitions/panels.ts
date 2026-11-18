import { COMMAND_GROUPS } from '../../state/commandPalette';
import { openDocs } from '../../utils/links';
import { PANELS, railOrder, type PanelDescriptor } from '../../features/panels/panelRegistry';
import type { Command } from '../registry';

/** The command that toggles each panel, from its descriptor. */
export function panelToggleCommands(panels: readonly PanelDescriptor[]): Command[] {
  return panels.map(panel => ({
    id: panel.commandId,
    titleKey: panel.commandTitleKey,
    group: COMMAND_GROUPS.Panels,
    defaultBinding: panel.defaultBinding,
    when: panel.when,
    run: ctx => ctx.services.togglePanel(panel.id),
  }));
}

const RAIL_PANELS = railOrder(PANELS);

// Listed in rail order: the panels above the help and console buttons, those
// buttons, then the account panels below them.
export const PANEL_COMMANDS: Command[] = [
  {
    id: 'nodes.search',
    titleKey: 'commandPalette.commands.nodes.search',
    descriptionKey: 'commandPalette.commands.nodes.searchDescription',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+F',
    run: ctx => ctx.services.openNodeSearch(),
  },
  ...panelToggleCommands(RAIL_PANELS.filter(panel => panel.group !== 'account')),
  {
    // Help is the documentation site, not an in-app panel.
    id: 'rail.help',
    titleKey: 'commandPalette.commands.rail.help',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+6',
    run: () => openDocs(),
  },
  {
    id: 'rail.console',
    titleKey: 'commandPalette.commands.rail.console',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+7',
    run: ctx => ctx.services.toggleConsole(),
  },
  {
    id: 'console.toggle',
    titleKey: 'commandPalette.commands.console.toggle',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+`',
    run: ctx => ctx.services.toggleConsole(),
  },
  {
    id: 'runs.toggle',
    titleKey: 'commandPalette.commands.runs.toggle',
    group: COMMAND_GROUPS.Panels,
    // Beside the console's key; Ctrl+1 to 7 belong to the browser's tabs.
    defaultBinding: 'Mod+Shift+`',
    run: ctx => ctx.services.toggleRunsDrawer(),
  },
  ...panelToggleCommands(RAIL_PANELS.filter(panel => panel.group === 'account')),
];

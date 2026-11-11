import { COMMAND_GROUPS, toggleCommandPalette } from '../../state/commandPalette';
import type { Command } from '../registry';

export const TOOL_COMMANDS: Command[] = [
  {
    // Bindable only: the palette does not list the command that opens it.
    id: 'commandPalette.open',
    titleKey: 'commandPalette.commands.commandPalette.open',
    group: COMMAND_GROUPS.Tools,
    defaultBinding: 'Mod+K',
    palette: false,
    run: () => toggleCommandPalette(),
  },
  {
    id: 'ai.open',
    titleKey: 'commandPalette.commands.ai.open',
    group: COMMAND_GROUPS.Tools,
    defaultBinding: 'Mod+Shift+A',
    run: ctx => ctx.services.openAI(),
  },
  {
    id: 'shortcuts.open',
    titleKey: 'commandPalette.commands.shortcuts.open',
    group: COMMAND_GROUPS.Tools,
    defaultBinding: 'Mod+Shift+/',
    run: ctx => ctx.services.openDialog('shortcuts'),
  },
  {
    id: 'logs.clear',
    titleKey: 'commandPalette.commands.logs.clear',
    group: COMMAND_GROUPS.Tools,
    run: ctx => ctx.services.clearLogs(),
  },
  {
    id: 'help.gettingStarted',
    titleKey: 'commandPalette.commands.help.gettingStarted',
    group: COMMAND_GROUPS.Tools,
    run: ctx => ctx.services.openDialog('gettingStarted'),
  },
  {
    id: 'help.shortcuts',
    titleKey: 'commandPalette.commands.help.shortcutsAlias',
    group: COMMAND_GROUPS.Tools,
    run: ctx => ctx.services.openDialog('shortcuts'),
  },
];

import { COMMAND_GROUPS, toggleCommandPalette } from '../../state/commandPalette';
import { getMcpRuntime } from '../../mcp/runtime';
import { notHostGuest } from '../context';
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
    keywords: ['toggle AI assistant'],
    defaultBinding: 'Mod+Shift+A',
    // In ChatGPT or Claude the conversation around the editor is the assistant.
    when: ctx => notHostGuest(ctx) && !getMcpRuntime(),
    run: ctx => ctx.services.toggleAI(),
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
];

import { startKeybindingService } from '../keybindingService';
import { registerPaletteProvider } from '../paletteProviders';
import { registerCommands, type Command } from '../registry';
import { SNIPPET_PROVIDER } from '../snippetPaletteProvider';
import { registerAppearanceCommands } from './appearance';
import { CANVAS_COMMANDS } from './canvas';
import { DOCUMENT_COMMANDS, RECENTLY_CLOSED_PROVIDER } from './documents';
import { EDIT_COMMANDS } from './edit';
import { HELP_COMMANDS } from './help';
import { INSPECTOR_COMMANDS } from './inspector';
import { ISSUE_COMMANDS } from './issues';
import { PANEL_COMMANDS } from './panels';
import { ADD_NODE_PROVIDER, RECENT_WORKFLOWS_PROVIDER } from './providers';
import { QUICK_ADD_COMMANDS } from './quickAdd';
import { RUN_COMMANDS, RUN_SUPPORT_COMMANDS } from './run';
import { RUN_CONTROL_COMMANDS } from './runControl';
import { RUNS_COMMANDS } from './runs';
import { SELECTION_COMMANDS } from './selection';
import { TOOL_COMMANDS } from './tools';
import { VIEW_COMMANDS } from './view';
import { WORKFLOW_COMMANDS } from './workflow';

/**
 * Every built-in command except the per-palette appearance commands. The order
 * is the order the palette and the shortcuts editor list them within a group.
 */
export const APP_COMMANDS: readonly Command[] = [
  ...RUN_COMMANDS,
  ...RUN_CONTROL_COMMANDS,
  ...WORKFLOW_COMMANDS,
  ...DOCUMENT_COMMANDS,
  ...RUN_SUPPORT_COMMANDS,
  ...RUNS_COMMANDS,
  ...EDIT_COMMANDS,
  ...SELECTION_COMMANDS,
  ...QUICK_ADD_COMMANDS,
  ...VIEW_COMMANDS,
  ...INSPECTOR_COMMANDS,
  ...PANEL_COMMANDS,
  ...ISSUE_COMMANDS,
  ...TOOL_COMMANDS,
  ...CANVAS_COMMANDS,
  ...HELP_COMMANDS,
];

/**
 * Register the built-in commands and palette providers and start dispatching
 * key presses. The shell calls this once when it mounts; the returned function
 * undoes all of it.
 */
export function installAppCommands(): () => void {
  const disposers = [
    registerCommands(APP_COMMANDS),
    registerAppearanceCommands(),
    registerPaletteProvider(ADD_NODE_PROVIDER),
    registerPaletteProvider(RECENT_WORKFLOWS_PROVIDER),
    registerPaletteProvider(RECENTLY_CLOSED_PROVIDER),
    registerPaletteProvider(SNIPPET_PROVIDER),
    startKeybindingService(),
  ];
  return () => disposers.reverse().forEach(dispose => dispose());
}

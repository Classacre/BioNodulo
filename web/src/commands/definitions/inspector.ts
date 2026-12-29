import { inspectorShown, openInspector, toggleInspector, type InspectorTab } from '../../features/inspector/inspectorState';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import { getKeybindingsSnapshot } from '../../state/keybindings';
import type { Command } from '../registry';

// The inspector on the right of the canvas: every parameter of the selected
// node with its description, what the node is, and what its last run did.
// F4 shows or hides it; the tab commands open it on one tab, for the node a
// menu was opened on or else for the selection.

function nodeIdOf(args: unknown): string | undefined {
  if (typeof args !== 'object' || args === null) return undefined;
  const { nodeId } = args as { nodeId?: unknown };
  return typeof nodeId === 'string' ? nodeId : undefined;
}

/**
 * Whether the key bound to `inspector.toggle` types nothing: a function key, or
 * one with Ctrl or Cmd. A letter somebody chose is still typed in a search box,
 * and so is one with Ctrl+Alt, which is what AltGr sends on Windows ('@' on a
 * Spanish keyboard).
 */
function toggleKeyTypesNothing(): boolean {
  const parts = getKeybindingsSnapshot().find(record => record.id === 'inspector.toggle')?.binding.split('+') ?? [];
  if (/^F([1-9]|1[0-2])$/.test(parts[parts.length - 1])) return true;
  return (parts.includes('Ctrl') || parts.includes('Meta')) && !parts.includes('Alt');
}

function showTab(id: string, titleKey: string, tab: InspectorTab, keywords: string[]): Command {
  return {
    id,
    titleKey,
    group: COMMAND_GROUPS.View,
    keywords,
    run: (_ctx, args) => openInspector(tab, nodeIdOf(args)),
  };
}

export const INSPECTOR_COMMANDS: Command[] = [
  {
    id: 'inspector.toggle',
    titleKey: 'commandPalette.commands.inspector.toggle',
    descriptionKey: 'commandPalette.commands.inspector.toggleDescription',
    group: COMMAND_GROUPS.View,
    keywords: ['properties', 'parameters', 'details', 'outline', 'toggle inspector'],
    defaultBinding: 'F4',
    // Opened by its key, the inspector has the caret in its search box: the same key closes it there.
    allowInInputs: field => field.matches('[data-inspector-focus]') && toggleKeyTypesNothing(),
    // Held down, the key would open and close it in turn.
    allowRepeat: false,
    checked: () => inspectorShown(),
    run: () => toggleInspector(),
  },
  showTab('inspector.showParameters', 'commandPalette.commands.inspector.showParameters', 'parameters', ['properties', 'settings', 'options']),
  showTab('inspector.showInfo', 'commandPalette.commands.inspector.showInfo', 'info', ['about', 'documentation', 'citation', 'inputs', 'outputs']),
  showTab('inspector.showRun', 'commandPalette.commands.inspector.showRun', 'run', ['result', 'error', 'log', 'outputs']),
];

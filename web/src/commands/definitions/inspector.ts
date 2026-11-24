import { inspectorShown, openInspector, toggleInspector, type InspectorTab } from '../../features/inspector/inspectorState';
import { COMMAND_GROUPS } from '../../state/commandPalette';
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
    checked: () => inspectorShown(),
    run: () => toggleInspector(),
  },
  showTab('inspector.showParameters', 'commandPalette.commands.inspector.showParameters', 'parameters', ['properties', 'settings', 'options']),
  showTab('inspector.showInfo', 'commandPalette.commands.inspector.showInfo', 'info', ['about', 'documentation', 'citation', 'inputs', 'outputs']),
  showTab('inspector.showRun', 'commandPalette.commands.inspector.showRun', 'run', ['result', 'error', 'log', 'outputs']),
];

import { COMMAND_GROUPS } from '../../state/commandPalette';
import { locateNode } from '../../features/issues/locateNode';
import { showRunLog } from '../../features/runs/runDetail';
import type { Command } from '../registry';

interface RunNodeTarget {
  runId?: string;
  nodeId?: string;
}

function target(args: unknown): RunNodeTarget {
  return args && typeof args === 'object' ? args as RunNodeTarget : {};
}

// The run detail's actions on one node of one run. Only the detail can name
// that node, so they are neither in the palette nor bindable.
export const RUNS_COMMANDS: Command[] = [
  {
    id: 'runs.showNode',
    titleKey: 'commandPalette.commands.runs.showNode',
    group: COMMAND_GROUPS.View,
    palette: false,
    bindable: false,
    // A run names nodes of the top level; the canvas may be inside a subgraph.
    run: async (_ctx, args) => {
      const { nodeId } = target(args);
      if (nodeId) await locateNode({ nodeId });
    },
  },
  {
    id: 'runs.viewLog',
    titleKey: 'commandPalette.commands.runs.viewLog',
    group: COMMAND_GROUPS.View,
    palette: false,
    bindable: false,
    run: (_ctx, args) => {
      const { runId, nodeId } = target(args);
      if (runId) showRunLog(runId, nodeId);
    },
  },
];

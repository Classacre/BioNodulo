// What the Issues panel and its rows do. The panel's own toggle (issues.toggle)
// comes from its descriptor in the panel registry, like every rail panel's.

import { getDefaultStore } from 'jotai';
import { installHostTool, installWorkflowEnvironment } from '../../hooks/workflow/useDependencyInstall';
import { locateNode, type NodeLocation } from '../../features/issues/locateNode';
import { issueViewId, issuesAtom, recheckTools, refreshHostStatus } from '../../features/issues/issuesStore';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import { hostOnly, type CommandContext } from '../context';
import type { Command } from '../registry';

const store = getDefaultStore();

/** The issue the last "next issue" went to, so the next press goes on from there. */
let lastLocated: string | null = null;

function location(args: unknown): NodeLocation | null {
  if (!args || typeof args !== 'object') return null;
  const { nodeId, path } = args as { nodeId?: unknown; path?: unknown };
  if (typeof nodeId !== 'string' || !nodeId) return null;
  return { nodeId, path: Array.isArray(path) ? path.filter((id): id is string => typeof id === 'string') : [] };
}

/** Goes to the node of the issue after the one it went to last, round the list. */
async function locateNextIssue(): Promise<void> {
  const located = store.get(issuesAtom).filter(issue => issueViewId(issue) !== null);
  if (located.length === 0) return;
  const after = located.findIndex(issue => issue.id === lastLocated);
  const next = located[(after + 1) % located.length];
  lastLocated = next.id;
  await locateNode({ nodeId: next.nodeId as string, path: next.path });
}

export const ISSUE_COMMANDS: Command[] = [
  {
    id: 'issues.next',
    titleKey: 'commandPalette.commands.issues.next',
    group: COMMAND_GROUPS.View,
    keywords: ['problem', 'error', 'locate', 'problema'],
    defaultBinding: 'F8',
    when: (ctx: CommandContext) => Boolean(ctx.hasIssues),
    run: () => locateNextIssue(),
  },
  {
    id: 'issues.locate',
    titleKey: 'commandPalette.commands.issues.locate',
    group: COMMAND_GROUPS.View,
    palette: false,
    bindable: false,
    run: async (_ctx, args) => {
      const target = location(args);
      if (target) await locateNode(target);
    },
  },
  {
    // The Fix of a missing tool: installs the open workflow's environment, then checks again.
    id: 'issues.installEnvironment',
    titleKey: 'commandPalette.commands.issues.installEnvironment',
    group: COMMAND_GROUPS.Workflow,
    palette: false,
    bindable: false,
    when: hostOnly,
    run: async ctx => {
      await installWorkflowEnvironment(ctx.services.getActiveWorkflow());
      await recheckTools();
    },
  },
  {
    // The Fix of a program this computer lacks that the app can install itself.
    id: 'issues.installHostTool',
    titleKey: 'commandPalette.commands.issues.installHostTool',
    group: COMMAND_GROUPS.Workflow,
    palette: false,
    bindable: false,
    when: hostOnly,
    run: async (_ctx, args) => {
      const tool = args && typeof args === 'object' ? (args as { tool?: unknown }).tool : undefined;
      if (typeof tool === 'string' && await installHostTool(tool)) await refreshHostStatus({ refresh: true });
    },
  },
];

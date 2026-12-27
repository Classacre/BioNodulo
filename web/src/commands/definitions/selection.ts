import { ALIGN_EDGES, DISTRIBUTE_AXES, MIN_DISTRIBUTE, type AlignEdge, type DistributeAxis } from '../../components/canvas/alignment';
import type { CanvasActions, FlowPoint } from '../../components/canvas/canvasModel';
import { readClipboard, writeClipboard } from '../../components/canvas/clipboard';
import { levelOnScreen } from '../../features/canvasInput/createNode';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import { viewPrefix } from '../../utils/subgraphView';
import type { CommandContext } from '../context';
import type { Command } from '../registry';

// The editing commands of the canvas. Each acts on the selection, or, from a
// context menu, on the node the menu was opened on (with the rest of the
// selection when that node is part of it). They answer on the canvas only, never
// in a text field, where the same keys edit text.

interface SelectionArgs {
  nodeId?: string;
  /** A point in flow coordinates, where a paste from the canvas menu goes. */
  at?: FlowPoint;
  /** The clipboard event a copy, cut or paste key fired; see Command.clipboardEvent. */
  clipboardEvent?: ClipboardEvent;
}

function argsOf(args: unknown): SelectionArgs {
  return typeof args === 'object' && args !== null ? args as SelectionArgs : {};
}

/** The nodes a command acts on. */
export function selectionTargets(ctx: CommandContext, args?: unknown): string[] {
  const selected = ctx.canvas?.getSelectedNodeIds() ?? [];
  const { nodeId } = argsOf(args);
  if (!nodeId) return selected;
  return selected.includes(nodeId) ? selected : [nodeId];
}

const hasSelection = (ctx: CommandContext) => ctx.hasSelection;
/** The selected steps that are subgraphs, as the canvas names them. */
function selectedSubgraphs(ctx: CommandContext): string[] {
  const { path, nodes } = levelOnScreen(ctx.services.getActiveWorkflow());
  const subgraphs = new Set(nodes.filter(node => node.type === 'subgraph').map(node => `${viewPrefix(path)}${node.id}`));
  return (ctx.canvas?.getSelectedNodeIds() ?? []).filter(id => subgraphs.has(id));
}
const hasOne = (ctx: CommandContext) => (ctx.canvas?.getSelectedNodeIds().length ?? 0) === 1;

// Text the user selected on the page (in a log, say) is theirs to copy.
const copiesPageText = () => {
  const selection = typeof window === 'undefined' ? null : window.getSelection();
  return Boolean(selection && !selection.isCollapsed && selection.toString().trim());
};

function selectionCommand(
  command: Omit<Command, 'group' | 'scope' | 'run'> & { group?: Command['group'] },
  act: (actions: CanvasActions, ids: string[], args: SelectionArgs) => void,
): Command {
  return {
    group: COMMAND_GROUPS.Edit,
    scope: 'canvas',
    enabled: hasSelection,
    ...command,
    run: (ctx, args) => {
      const actions = ctx.canvas?.actions;
      const ids = selectionTargets(ctx, args);
      if (actions && ids.length) act(actions, ids, argsOf(args));
    },
  };
}

async function paste(ctx: CommandContext, args: unknown, withIncoming: boolean): Promise<void> {
  const actions = ctx.canvas?.actions;
  if (!actions) return;
  const { at, clipboardEvent } = argsOf(args);
  // readClipboard reads a paste event before it first waits: the event can
  // only be read while it is dispatched.
  const { payload, hasFiles } = await readClipboard(clipboardEvent);
  // Files are for the media paste, which turns them into input nodes.
  if (hasFiles || !payload) return;
  actions.paste(payload, { at, withIncoming });
}

const ALIGN_TITLES: Record<AlignEdge, string> = {
  left: 'canvas.align.left',
  right: 'canvas.align.right',
  top: 'canvas.align.top',
  bottom: 'canvas.align.bottom',
  centerH: 'canvas.align.centerH',
  centerV: 'canvas.align.centerV',
};
const DISTRIBUTE_TITLES: Record<DistributeAxis, string> = {
  h: 'canvas.align.distributeH',
  v: 'canvas.align.distributeV',
};

export const SELECTION_COMMANDS: Command[] = [
  {
    id: 'canvas.selectAll',
    titleKey: 'canvas.menu.selectAll',
    group: COMMAND_GROUPS.Edit,
    defaultBinding: 'Mod+A',
    scope: 'canvas',
    run: ctx => { ctx.canvas?.actions.selectAll(); },
  },
  selectionCommand({
    id: 'canvas.copy',
    titleKey: 'canvas.menu.copy',
    defaultBinding: 'Mod+C',
    clipboardEvent: 'copy',
  }, (actions, ids, { clipboardEvent }) => {
    if (clipboardEvent && copiesPageText()) return;
    const payload = actions.copy(ids);
    if (payload) writeClipboard(payload, clipboardEvent);
  }),
  selectionCommand({
    id: 'canvas.cut',
    titleKey: 'canvas.menu.cut',
    defaultBinding: 'Mod+X',
    clipboardEvent: 'cut',
  }, (actions, ids, { clipboardEvent }) => {
    if (clipboardEvent && copiesPageText()) return;
    const payload = actions.cut(ids);
    if (payload) writeClipboard(payload, clipboardEvent);
  }),
  {
    id: 'canvas.paste',
    titleKey: 'canvas.menu.paste',
    group: COMMAND_GROUPS.Edit,
    defaultBinding: 'Mod+V',
    scope: 'canvas',
    clipboardEvent: 'paste',
    allowRepeat: false,
    run: (ctx, args) => paste(ctx, args, false),
  },
  {
    id: 'canvas.pasteWithLinks',
    titleKey: 'canvas.menu.pasteWithLinks',
    descriptionKey: 'canvas.menu.pasteWithLinksDescription',
    group: COMMAND_GROUPS.Edit,
    defaultBinding: 'Mod+Shift+V',
    scope: 'canvas',
    clipboardEvent: 'paste',
    allowRepeat: false,
    run: (ctx, args) => paste(ctx, args, true),
  },
  selectionCommand({
    id: 'canvas.duplicate',
    titleKey: 'canvas.menu.duplicate',
    defaultBinding: 'Mod+D',
    allowRepeat: false,
  }, (actions, ids) => actions.duplicate(ids)),
  selectionCommand({
    id: 'canvas.rename',
    titleKey: 'canvas.menu.rename',
    defaultBinding: 'F2',
    allowRepeat: false,
    enabled: hasOne,
  }, (actions, ids) => { if (ids.length === 1) actions.rename(ids[0]); }),
  selectionCommand({
    id: 'canvas.convertToSubgraph',
    titleKey: 'canvas.subgraphConvertSelection',
    allowRepeat: false,
    enabled: ctx => (ctx.canvas?.getSelectedNodeIds().length ?? 0) >= 2,
  }, actions => actions.convertSelectionToSubgraph()),
  {
    // The subgraph a menu was opened on, else the selected one (the first, of several).
    id: 'canvas.unpackSubgraph',
    titleKey: 'canvas.subgraphUnpack',
    group: COMMAND_GROUPS.Edit,
    scope: 'canvas',
    allowRepeat: false,
    enabled: ctx => selectedSubgraphs(ctx).length > 0,
    run: (ctx, args) => {
      const id = argsOf(args).nodeId ?? selectedSubgraphs(ctx)[0];
      if (id) ctx.canvas?.actions.unpackSubgraph(id);
    },
  },
  selectionCommand({
    id: 'canvas.bypass',
    titleKey: 'canvas.menu.bypassNode',
    descriptionKey: 'canvas.menu.bypassDescription',
    defaultBinding: 'Mod+B',
    allowRepeat: false,
  }, (actions, ids) => actions.toggleFlag(ids, 'bypassed')),
  selectionCommand({
    id: 'canvas.mute',
    titleKey: 'canvas.menu.muteNode',
    descriptionKey: 'canvas.menu.muteDescription',
    defaultBinding: 'Mod+M',
    allowRepeat: false,
  }, (actions, ids) => actions.toggleFlag(ids, 'muted')),
  selectionCommand({
    id: 'canvas.pin',
    titleKey: 'canvas.menu.pinNode',
  }, (actions, ids) => actions.toggleFlag(ids, 'pinned')),
  selectionCommand({
    id: 'canvas.collapse',
    titleKey: 'canvas.menu.collapseToggle',
    group: COMMAND_GROUPS.View,
    defaultBinding: 'Alt+C',
    allowRepeat: false,
  }, (actions, ids) => actions.toggleCollapse(ids)),
  selectionCommand({
    id: 'canvas.fitWidth',
    titleKey: 'canvas.menu.fitWidth',
    group: COMMAND_GROUPS.View,
  }, (actions, ids) => actions.fitWidth(ids)),
  {
    // The key (and the palette) deletes the selected links as well, so a
    // selected link is enough; from a node's menu or the toolbar, which name
    // the node, it deletes nodes and their own links only.
    id: 'canvas.delete',
    titleKey: 'canvas.menu.delete',
    group: COMMAND_GROUPS.Edit,
    defaultBinding: 'Delete',
    altBindings: ['Backspace'],
    scope: 'canvas',
    allowRepeat: false,
    enabled: ctx => ctx.hasSelection || (ctx.canvas?.getSelectedLinkIds().length ?? 0) > 0,
    run: (ctx, args) => {
      ctx.canvas?.actions.remove(selectionTargets(ctx, args), { withSelectedLinks: !argsOf(args).nodeId });
    },
  },
  ...ALIGN_EDGES.map(edge => selectionCommand({
    id: `canvas.align.${edge}`,
    titleKey: ALIGN_TITLES[edge],
    enabled: ctx => (ctx.canvas?.getSelectedNodeIds().length ?? 0) >= 2,
  }, (actions, ids) => actions.align(ids, edge))),
  ...DISTRIBUTE_AXES.map(axis => selectionCommand({
    id: `canvas.distribute.${axis}`,
    titleKey: DISTRIBUTE_TITLES[axis],
    enabled: ctx => (ctx.canvas?.getSelectedNodeIds().length ?? 0) >= MIN_DISTRIBUTE,
  }, (actions, ids) => actions.distribute(ids, axis))),
];

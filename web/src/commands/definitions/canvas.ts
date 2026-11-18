import type { CanvasActions, FlowPoint } from '../../components/canvas/canvasModel';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import type { Command } from '../registry';

/** What a canvas menu passes to the command of an item: what the menu was opened on. */
export interface CanvasTarget {
  nodeId?: string;
  edgeId?: string;
  /** The pointer, in flow coordinates. */
  at?: FlowPoint;
  /** A parameter of the node. */
  key?: string;
  keys?: string[];
}

type Group = Command['group'];

function targetOf(args: unknown): CanvasTarget {
  return typeof args === 'object' && args !== null ? args as CanvasTarget : {};
}

// The canvas context menu actions. They act on what the menu was opened on,
// which a key press or a palette row cannot name, so they are left out of
// both; a menu runs them with the target as argument.
function menuCommand(id: string, titleKey: string, group: Group, act: (actions: CanvasActions, target: CanvasTarget) => void): Command {
  return {
    id,
    titleKey,
    group,
    palette: false,
    bindable: false,
    run: (ctx, args) => {
      const actions = ctx.canvas?.actions;
      if (actions) act(actions, targetOf(args));
    },
  };
}

function nodeCommand(id: string, titleKey: string, group: Group, act: (actions: CanvasActions, nodeId: string) => void): Command {
  return menuCommand(id, titleKey, group, (actions, { nodeId }) => {
    if (nodeId) act(actions, nodeId);
  });
}

const { Edit, View } = COMMAND_GROUPS;

export const CANVAS_COMMANDS: Command[] = [
  nodeCommand('canvas.properties', 'canvas.menu.nodeInfo', View, (actions, id) => actions.openProperties(id)),
  nodeCommand('canvas.viewLogs', 'canvas.menu.viewLogs', View, (actions, id) => actions.openLogs(id)),
  nodeCommand('canvas.addComment', 'canvas.menu.addComment', Edit, (actions, id) => actions.openComments(id)),
  nodeCommand('canvas.enterSubgraph', 'canvas.subgraphEnter', View, (actions, id) => actions.enterSubgraph(id)),
  nodeCommand('canvas.unpackSubgraph', 'canvas.subgraphUnpack', Edit, (actions, id) => actions.unpackSubgraph(id)),
  menuCommand('canvas.convertToSubgraph', 'canvas.subgraphConvertSelection', Edit, actions => actions.convertSelectionToSubgraph()),
  menuCommand('canvas.toggleParamInput', 'canvas.menu.addInput', Edit, (actions, { nodeId, key }) => {
    if (nodeId && key) actions.togglePromotedInput(nodeId, key);
  }),
  menuCommand('canvas.setParamInputs', 'canvas.menu.addInputAll', Edit, (actions, { nodeId, keys }) => {
    if (nodeId && keys) actions.setPromotedInputs(nodeId, keys);
  }),
  nodeCommand('canvas.mute', 'canvas.menu.muteNode', Edit, (actions, id) => actions.toggleFlag(id, 'muted')),
  nodeCommand('canvas.bypass', 'canvas.menu.bypassNode', Edit, (actions, id) => actions.toggleFlag(id, 'bypassed')),
  nodeCommand('canvas.pin', 'canvas.menu.pinNode', Edit, (actions, id) => actions.toggleFlag(id, 'pinned')),
  nodeCommand('canvas.setOutput', 'canvas.menu.setOutput', Edit, (actions, id) => actions.toggleFlag(id, 'output')),
  nodeCommand('canvas.collapse', 'canvas.menu.collapse', View, (actions, id) => actions.toggleCollapse(id)),
  nodeCommand('canvas.delete', 'canvas.menu.delete', Edit, (actions, id) => actions.remove(id)),
  menuCommand('canvas.insertReroute', 'canvas.menu.insertReroute', Edit, (actions, { edgeId, at }) => {
    if (edgeId && at) actions.insertReroute(edgeId, at);
  }),
  menuCommand('canvas.deleteEdge', 'canvas.menu.deleteConnection', Edit, (actions, { edgeId }) => {
    if (edgeId) actions.removeEdge(edgeId);
  }),
  menuCommand('canvas.addReroute', 'canvas.menu.addReroute', Edit, (actions, { at }) => {
    if (at) actions.addReroute(at);
  }),
  menuCommand('canvas.selectAll', 'canvas.menu.selectAll', Edit, actions => actions.selectAll()),
  menuCommand('canvas.exportThumbnail', 'canvas.menu.exportThumbnail', View, actions => actions.exportThumbnail()),
];

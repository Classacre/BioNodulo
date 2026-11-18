// The canvas context menus as data: one function from what was right-clicked
// to the items of its menu. Every action item names a command (most are in
// commands/definitions/canvas.ts) and passes it the node, link or point the
// menu was opened on, so a menu row and any other control bound to the same
// command share one title, one rule and one action.
import type { MenuItem } from '../ui/Menu';
import type { ObjectInfo, WorkflowNode } from '../../types';
import { getPromotableParamKeys } from '../../utils/nodeLayout';
import { isIOPanelNode } from '../../utils/subgraphView';
import type { FlowPoint } from './canvasModel';
import { nodeMeta } from './model/toGraphNode';

/** What a menu was opened on; `at` is the pointer in flow coordinates. */
export type MenuTarget =
  | { kind: 'node'; nodeId: string; at: FlowPoint }
  | { kind: 'group'; nodeId: string; at: FlowPoint }
  | { kind: 'edge'; edgeId: string; at: FlowPoint }
  | { kind: 'pane'; at: FlowPoint };

export interface MenuContext {
  /** The workflow node of a node or group target; without it that menu is empty. */
  node: WorkflowNode | undefined;
  objectInfo: ObjectInfo;
  /** Every parameter shows an input dot (a setting), so the per-parameter toggles are locked on. */
  allParamInputs: boolean;
  selectionSize: number;
  /** Comments can be written in this editor. */
  canComment: boolean;
  t: (key: string) => string;
}

const SEPARATOR = 'separator' as const;

export function buildMenuItems(target: MenuTarget, ctx: MenuContext): MenuItem[] {
  switch (target.kind) {
    case 'edge':
      return [
        { key: 'reroute', commandId: 'canvas.insertReroute', args: { edgeId: target.edgeId, at: target.at }, icon: 'reroute' },
        { key: 'sep1', kind: SEPARATOR },
        { key: 'delete', commandId: 'canvas.deleteEdge', args: { edgeId: target.edgeId }, icon: 'trash', danger: true },
      ];
    case 'pane':
      return [
        { key: 'add', commandId: 'canvas.quickAdd', args: { at: target.at }, label: ctx.t('canvas.menu.addNode'), icon: 'plus' },
        { key: 'reroute', commandId: 'canvas.addReroute', args: { at: target.at }, icon: 'reroute' },
        { key: 'sep1', kind: SEPARATOR },
        { key: 'fit', commandId: 'view.fitAll', label: ctx.t('canvas.menu.fitView'), icon: 'fit' },
        { key: 'selectAll', commandId: 'canvas.selectAll', icon: 'grid' },
        { key: 'arrange', commandId: 'edit.autoLayout', label: ctx.t('canvas.menu.arrangeNodes'), icon: 'layout' },
        { key: 'sep2', kind: SEPARATOR },
        { key: 'thumb', commandId: 'canvas.exportThumbnail', icon: 'image' },
      ];
    // A group frame offers the node items until it gets items of its own.
    case 'group':
    case 'node':
      return ctx.node ? nodeItems(ctx.node, ctx) : [];
  }
}

function nodeItems(wn: WorkflowNode, ctx: MenuContext): MenuItem[] {
  const args = { nodeId: wn.id };
  const ui = wn.ui ?? {};
  const collapsed = Boolean(ui.collapsed);
  const items: MenuItem[] = [
    { key: 'info', commandId: 'canvas.properties', args, icon: 'info' },
    { key: 'logs', commandId: 'canvas.viewLogs', args, icon: 'console' },
  ];
  if (ctx.canComment) items.push({ key: 'comment', commandId: 'canvas.addComment', args, icon: 'comment' });

  // Subgraph actions: drill into / dissolve a subgraph node, or wrap the
  // current multi-selection in one.
  if (wn.type === 'subgraph') {
    items.push(
      { key: 'enterSubgraph', commandId: 'canvas.enterSubgraph', args, icon: 'target' },
      { key: 'unpackSubgraph', commandId: 'canvas.unpackSubgraph', args, icon: 'layout' },
    );
  }
  if (ctx.selectionSize >= 2 && !isIOPanelNode(wn)) {
    items.push({ key: 'convertToSubgraph', commandId: 'canvas.convertToSubgraph', icon: 'grid' });
  }

  // "Add input": give a widget parameter a connectable input dot (or remove
  // it). The widget stays; the submenu lists each eligible parameter, checked
  // when its input dot is showing.
  const meta = nodeMeta(wn, ctx.objectInfo);
  const promotable = getPromotableParamKeys(meta, wn.params || {});
  if (promotable.length > 0) {
    const promoted = new Set(ui.promotedInputs ?? []);
    const storedAll = promotable.every(key => promoted.has(key));
    items.push({
      key: 'addInput', label: ctx.t('canvas.menu.addInput'), icon: 'link',
      children: [
        {
          // "All": toggle every parameter's input dot at once.
          key: 'promote:__all__',
          kind: 'checkbox',
          commandId: 'canvas.setParamInputs',
          args: { nodeId: wn.id, keys: storedAll ? [] : promotable },
          checked: ctx.allParamInputs || storedAll,
          disabled: ctx.allParamInputs,
        },
        { key: 'promote:__sep__', kind: SEPARATOR },
        ...promotable.map(key => {
          const spec = meta?.input_types?.required?.[key] || meta?.input_types?.optional?.[key];
          return {
            key: `promote:${key}`,
            kind: 'checkbox' as const,
            commandId: 'canvas.toggleParamInput',
            args: { nodeId: wn.id, key },
            label: spec?.label || key,
            checked: ctx.allParamInputs || promoted.has(key),
            disabled: ctx.allParamInputs,
          };
        }),
      ],
    });
  }
  items.push(
    { key: 'sep1', kind: SEPARATOR },
    { key: 'mute', kind: 'checkbox', commandId: 'canvas.mute', args, icon: 'mute', checked: Boolean(ui.muted) },
    { key: 'bypass', kind: 'checkbox', commandId: 'canvas.bypass', args, icon: 'bypass', checked: Boolean(ui.bypassed) },
    { key: 'pin', kind: 'checkbox', commandId: 'canvas.pin', args, icon: 'lock', checked: Boolean(ui.pinned) },
    { key: 'output', kind: 'checkbox', commandId: 'canvas.setOutput', args, icon: 'target', checked: Boolean(ui.output) },
    {
      key: 'collapse', commandId: 'canvas.collapse', args,
      label: ctx.t(collapsed ? 'canvas.menu.expand' : 'canvas.menu.collapse'),
      icon: collapsed ? 'chevronDown' : 'chevronUp',
    },
    { key: 'sep2', kind: SEPARATOR },
    { key: 'delete', commandId: 'canvas.delete', args, icon: 'trash', danger: true, disabled: Boolean(ui.pinned) },
  );
  return items;
}

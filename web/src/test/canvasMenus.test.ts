import { createElement } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getCommand } from '../commands/registry';
import { CANVAS_COMMANDS } from '../commands/definitions/canvas';
import type { CanvasActions, WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { ALIGN_MENU_ITEMS, buildMenuItems, type MenuContext, type MenuTarget } from '../components/canvas/canvasMenus';
import ContextMenu from '../components/ui/ContextMenu';
import type { MenuItem } from '../components/ui/Menu';
import { getKeybindingsSnapshot } from '../state/keybindings';
import type { NodeMetadata, ObjectInfo, WorkflowNode } from '../types';
import { IO_INPUTS_TYPE } from '../utils/subgraphView';
import { installTestCommands, type TestCommands } from './helpers/commands';

const trim: NodeMetadata = {
  id: 'trim', display_name: 'Trim', category: 'trimming',
  input_types: {
    required: { reads: { type: 'FASTQ' }, quality: { type: 'INT', default: 20, label: 'Quality' } },
    optional: { adapter: { type: 'STRING' } },
  },
  return_names: ['trimmed'], return_types: ['FASTQ'],
};
const objectInfo: ObjectInfo = { trim };
const at = { x: 120, y: 80 };

function context(node: WorkflowNode | undefined, extra: Partial<MenuContext> = {}): MenuContext {
  return { node, objectInfo, allParamInputs: false, selectionSize: 0, canComment: false, t: key => key, ...extra };
}

function trimNode(ui: WorkflowNode['ui'] = {}): WorkflowNode {
  return { id: 'n1', type: 'trim', position: [0, 0], params: {}, ui };
}

const keys = (items: MenuItem[]) => items.map(item => item.key);
const item = (items: MenuItem[], key: string) => items.find(candidate => candidate.key === key)!;

describe('canvas menu items', () => {
  it('offers a link a reroute at the pointer and its removal', () => {
    const target: MenuTarget = { kind: 'edge', edgeId: 'e1', at };

    expect(buildMenuItems(target, context(undefined))).toEqual([
      { key: 'reroute', commandId: 'canvas.insertReroute', args: { edgeId: 'e1', at }, icon: 'reroute' },
      { key: 'sep1', kind: 'separator' },
      { key: 'delete', commandId: 'canvas.deleteEdge', args: { edgeId: 'e1' }, icon: 'trash', danger: true },
    ]);
  });

  it('offers the empty canvas its actions, a new node, a paste and a reroute going to the pointer', () => {
    const items = buildMenuItems({ kind: 'pane', at }, context(undefined));

    expect(items.map(({ key, commandId, label }) => [key, commandId, label])).toEqual([
      ['add', 'canvas.quickAdd', 'canvas.menu.addNode'],
      ['paste', 'canvas.paste', undefined],
      ['reroute', 'canvas.addReroute', undefined],
      ['sep1', undefined, undefined],
      ['fit', 'view.fitAll', 'canvas.menu.fitView'],
      ['selectAll', 'canvas.selectAll', undefined],
      ['arrange', 'edit.autoLayout', undefined],
      ['sep2', undefined, undefined],
      ['thumb', 'canvas.exportThumbnail', undefined],
    ]);
    for (const key of ['add', 'paste', 'reroute']) expect(item(items, key).args).toEqual({ at });
  });

  it('offers a node the toolbar commands and its actions, each with the node as argument and its flags as checks', () => {
    const node = trimNode({ muted: true, output: true });
    const items = buildMenuItems({ kind: 'node', nodeId: 'n1', at }, context(node, { canComment: true }));

    expect(keys(items)).toEqual([
      'run', 'rename', 'duplicate', 'copy', 'sep0', 'info', 'logs', 'comment', 'addInput',
      'sep1', 'mute', 'bypass', 'pin', 'output', 'collapse', 'sep2', 'delete',
    ]);
    expect(item(items, 'run')).toMatchObject({ commandId: 'workflow.runSelected', label: 'canvas.menu.run' });
    for (const row of items.filter(candidate => candidate.commandId && candidate.key !== 'run')) expect(row.args).toEqual({ nodeId: 'n1' });
    expect(items.filter(row => row.kind === 'checkbox').map(row => [row.commandId, row.checked])).toEqual([
      ['canvas.mute', true], ['canvas.bypass', false], ['canvas.pin', false], ['canvas.setOutput', true],
    ]);
    expect(item(items, 'collapse').label).toBe('canvas.menu.collapse');
    expect(item(items, 'delete')).toMatchObject({ commandId: 'canvas.delete', danger: true, disabled: false });
  });

  it('checks mute and bypass that a template set in the node meta', () => {
    const node = { ...trimNode(), meta: { bypassed: true } } as WorkflowNode;
    const items = buildMenuItems({ kind: 'node', nodeId: 'n1', at }, context(node));

    expect(item(items, 'bypass').checked).toBe(true);
    expect(item(items, 'mute').checked).toBe(false);
  });

  it('leaves out comments where they cannot be written, says Expand on a collapsed node and protects a pinned one', () => {
    const items = buildMenuItems({ kind: 'node', nodeId: 'n1', at }, context(trimNode({ collapsed: true, pinned: true })));

    expect(keys(items)).not.toContain('comment');
    expect(item(items, 'collapse')).toMatchObject({ label: 'canvas.menu.expand', icon: 'chevronDown' });
    expect(item(items, 'pin').checked).toBe(true);
    expect(item(items, 'delete').disabled).toBe(true);
  });

  it('lists every widget parameter under Add input, with All switching every input dot on, or off when all are on', () => {
    const items = buildMenuItems({ kind: 'node', nodeId: 'n1', at }, context(trimNode({ promotedInputs: ['quality'] })));
    const children = item(items, 'addInput').children!;

    expect(children.map(({ key, commandId, args, label, checked }) => ({ key, commandId, args, label, checked }))).toEqual([
      { key: 'promote:__all__', commandId: 'canvas.setParamInputs', args: { nodeId: 'n1', keys: ['quality', 'adapter'] }, label: undefined, checked: false },
      { key: 'promote:__sep__', commandId: undefined, args: undefined, label: undefined, checked: undefined },
      { key: 'promote:quality', commandId: 'canvas.toggleParamInput', args: { nodeId: 'n1', key: 'quality' }, label: 'Quality', checked: true },
      { key: 'promote:adapter', commandId: 'canvas.toggleParamInput', args: { nodeId: 'n1', key: 'adapter' }, label: 'adapter', checked: false },
    ]);

    const allOn = buildMenuItems({ kind: 'node', nodeId: 'n1', at }, context(trimNode({ promotedInputs: ['quality', 'adapter'] })));
    expect(item(item(allOn, 'addInput').children!, 'promote:__all__')).toMatchObject({ args: { nodeId: 'n1', keys: [] }, checked: true });

    const locked = buildMenuItems({ kind: 'node', nodeId: 'n1', at }, context(trimNode(), { allParamInputs: true }));
    expect(item(locked, 'addInput').children!.filter(row => row.kind === 'checkbox').every(row => row.checked && row.disabled)).toBe(true);
  });

  it('offers a subgraph node entering and unpacking, and a multi-selection grouping, conversion and alignment except on a boundary panel', () => {
    const subgraph: WorkflowNode = { id: 's1', type: 'subgraph', position: [0, 0], params: {} };
    const items = buildMenuItems({ kind: 'node', nodeId: 's1', at }, context(subgraph, { selectionSize: 2 }));

    expect(keys(items).slice(5, 12)).toEqual(['info', 'logs', 'enterSubgraph', 'unpackSubgraph', 'group', 'convertToSubgraph', 'align']);
    expect(item(items, 'enterSubgraph').args).toEqual({ nodeId: 's1' });
    expect(item(items, 'convertToSubgraph').args).toBeUndefined();
    expect(item(items, 'align').children).toBe(ALIGN_MENU_ITEMS);
    // Several nodes run as "Run selected nodes", the command's own title.
    expect(item(items, 'run').label).toBeUndefined();

    const panel: WorkflowNode = { id: `s1.${IO_INPUTS_TYPE}`, type: IO_INPUTS_TYPE, position: [0, 0], params: { ports: [] } };
    const panelKeys = keys(buildMenuItems({ kind: 'node', nodeId: panel.id, at }, context(panel, { selectionSize: 2 })));
    for (const key of ['group', 'convertToSubgraph', 'align']) expect(panelKeys).not.toContain(key);
  });

  it('gives a group frame its own items, and a node or group that is gone no menu', () => {
    const group: WorkflowNode = { id: 'g1', type: 'group', position: [0, 0], params: {}, ui: { title: 'Reads' } };
    const items = buildMenuItems({ kind: 'group', nodeId: 'g1', at }, context(group));

    expect(items.map(({ key, commandId }) => [key, commandId])).toEqual([
      ['rename', 'canvas.rename'],
      ['ungroup', 'canvas.ungroup'],
      ['selectContents', 'canvas.selectGroupContents'],
      ['sep1', undefined],
      ['deleteFrame', 'canvas.deleteFrame'],
      ['deleteAll', 'canvas.deleteFrameAndContents'],
    ]);
    for (const row of items.filter(candidate => candidate.commandId)) expect(row.args).toEqual({ nodeId: 'g1' });
    expect(buildMenuItems({ kind: 'group', nodeId: 'g1', at }, context(undefined))).toEqual([]);
    expect(buildMenuItems({ kind: 'node', nodeId: 'n1', at }, context(undefined))).toEqual([]);
  });
});

describe('canvas menu commands', () => {
  let commands: TestCommands | undefined;
  afterEach(() => {
    commands?.dispose();
    commands = undefined;
  });

  function installWith(actions: Partial<CanvasActions>, selected: string[] = []) {
    const canvas = { actions, getSelectedNodeIds: () => selected } as unknown as WorkflowCanvasRef;
    commands = installTestCommands({ canvas, hasSelection: selected.length > 0 });
  }

  function commandIds(items: MenuItem[]): string[] {
    return items.flatMap(row => [...(row.commandId ? [row.commandId] : []), ...commandIds(row.children ?? [])]);
  }

  it('are all registered; the ones that need a target stay out of the palette and the key table, the rest are in both', () => {
    installWith({});
    const node = trimNode();
    const subgraph: WorkflowNode = { id: 's1', type: 'subgraph', position: [0, 0], params: {} };
    const group: WorkflowNode = { id: 'g1', type: 'group', position: [0, 0], params: {} };
    const used = new Set([
      ...commandIds(buildMenuItems({ kind: 'pane', at }, context(undefined))),
      ...commandIds(buildMenuItems({ kind: 'edge', edgeId: 'e1', at }, context(undefined))),
      ...commandIds(buildMenuItems({ kind: 'node', nodeId: 'n1', at }, context(node, { canComment: true, selectionSize: 2 }))),
      ...commandIds(buildMenuItems({ kind: 'node', nodeId: 's1', at }, context(subgraph))),
      ...commandIds(buildMenuItems({ kind: 'group', nodeId: 'g1', at }, context(group))),
    ]);

    for (const id of used) expect(getCommand(id), id).toBeDefined();
    const menuOnly = new Set(CANVAS_COMMANDS.map(command => command.id));
    expect([...menuOnly].filter(id => !used.has(id))).toEqual([]);
    const bound = new Set(getKeybindingsSnapshot().map(record => record.id));
    for (const id of used) {
      const command = getCommand(id)!;
      if (menuOnly.has(id)) {
        expect(command.palette, id).toBe(false);
        expect(bound.has(id), id).toBe(false);
      } else {
        expect(command.palette, id).not.toBe(false);
        expect(bound.has(id), id).toBe(true);
      }
    }
  });

  it('run on the canvas with the node, link or point the menu was opened on', () => {
    const actions = { toggleFlag: vi.fn(), removeEdge: vi.fn(), addReroute: vi.fn(), deleteFrame: vi.fn() };
    installWith(actions, ['n1']);
    const node = trimNode();
    const group: WorkflowNode = { id: 'g1', type: 'group', position: [0, 0], params: {} };
    const open = (target: MenuTarget, menuNode?: WorkflowNode) => render(createElement(ContextMenu, {
      x: 10, y: 10, onClose: vi.fn(), items: buildMenuItems(target, context(menuNode)),
    }));

    open({ kind: 'node', nodeId: 'n1', at }, node);
    fireEvent.click(screen.getByRole('menuitemcheckbox', { name: /^Mute/ }));
    expect(actions.toggleFlag).toHaveBeenCalledWith(['n1'], 'muted');

    open({ kind: 'edge', edgeId: 'e1', at });
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete connection' }));
    expect(actions.removeEdge).toHaveBeenCalledWith('e1');

    open({ kind: 'pane', at });
    fireEvent.click(screen.getByRole('menuitem', { name: 'Add reroute' }));
    expect(actions.addReroute).toHaveBeenCalledWith(at);

    open({ kind: 'group', nodeId: 'g1', at }, group);
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete frame' }));
    expect(actions.deleteFrame).toHaveBeenCalledWith('g1');
  });

  it('show the shortcut of a selection command beside its row', () => {
    installWith({}, ['n1']);
    render(createElement(ContextMenu, {
      x: 10, y: 10, onClose: vi.fn(), items: buildMenuItems({ kind: 'node', nodeId: 'n1', at }, context(trimNode())),
    }));

    expect(screen.getByRole('menuitem', { name: /^Duplicate/ })).toHaveTextContent('Ctrl+D');
    expect(screen.getByRole('menuitemcheckbox', { name: /^Bypass/ })).toHaveTextContent('Ctrl+B');
    expect(screen.getByRole('menuitem', { name: /^Rename/ })).toHaveTextContent('F2');
  });
});

import { createElement } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getCommand } from '../commands/registry';
import { CANVAS_COMMANDS } from '../commands/definitions/canvas';
import type { CanvasActions, WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { buildMenuItems, type MenuContext, type MenuTarget } from '../components/canvas/canvasMenus';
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

  it('offers the empty canvas its actions with the menu labels, a new node and a reroute going to the pointer', () => {
    const items = buildMenuItems({ kind: 'pane', at }, context(undefined));

    expect(items.map(({ key, commandId, label }) => [key, commandId, label])).toEqual([
      ['add', 'canvas.quickAdd', 'canvas.menu.addNode'],
      ['reroute', 'canvas.addReroute', undefined],
      ['sep1', undefined, undefined],
      ['fit', 'view.fitAll', 'canvas.menu.fitView'],
      ['selectAll', 'canvas.selectAll', undefined],
      ['arrange', 'edit.autoLayout', 'canvas.menu.arrangeNodes'],
      ['sep2', undefined, undefined],
      ['thumb', 'canvas.exportThumbnail', undefined],
    ]);
    expect(item(items, 'reroute').args).toEqual({ at });
    expect(item(items, 'add').args).toEqual({ at });
  });

  it('offers a node its actions, each with the node as argument and its flags as checks', () => {
    const node = trimNode({ muted: true, output: true });
    const items = buildMenuItems({ kind: 'node', nodeId: 'n1', at }, context(node, { canComment: true }));

    expect(keys(items)).toEqual([
      'info', 'logs', 'comment', 'addInput', 'sep1', 'mute', 'bypass', 'pin', 'output', 'collapse', 'sep2', 'delete',
    ]);
    for (const row of items.filter(candidate => candidate.commandId)) expect(row.args).toEqual({ nodeId: 'n1' });
    expect(items.filter(row => row.kind === 'checkbox').map(row => [row.commandId, row.checked])).toEqual([
      ['canvas.mute', true], ['canvas.bypass', false], ['canvas.pin', false], ['canvas.setOutput', true],
    ]);
    expect(item(items, 'collapse').label).toBe('canvas.menu.collapse');
    expect(item(items, 'delete')).toMatchObject({ commandId: 'canvas.delete', danger: true, disabled: false });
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

  it('offers a subgraph node entering and unpacking, and a multi-selection its conversion except on a boundary panel', () => {
    const subgraph: WorkflowNode = { id: 's1', type: 'subgraph', position: [0, 0], params: {} };
    const items = buildMenuItems({ kind: 'node', nodeId: 's1', at }, context(subgraph, { selectionSize: 2 }));

    expect(keys(items).slice(0, 5)).toEqual(['info', 'logs', 'enterSubgraph', 'unpackSubgraph', 'convertToSubgraph']);
    expect(item(items, 'enterSubgraph').args).toEqual({ nodeId: 's1' });
    expect(item(items, 'convertToSubgraph').args).toBeUndefined();

    const panel: WorkflowNode = { id: `s1.${IO_INPUTS_TYPE}`, type: IO_INPUTS_TYPE, position: [0, 0], params: { ports: [] } };
    expect(keys(buildMenuItems({ kind: 'node', nodeId: panel.id, at }, context(panel, { selectionSize: 2 })))).not.toContain('convertToSubgraph');
  });

  it('gives a group frame the node items, and a node or group that is gone no menu', () => {
    const group: WorkflowNode = { id: 'g1', type: 'group', position: [0, 0], params: {}, ui: { title: 'Reads' } };

    expect(buildMenuItems({ kind: 'group', nodeId: 'g1', at }, context(group)))
      .toEqual(buildMenuItems({ kind: 'node', nodeId: 'g1', at }, context(group)));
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

  function installWith(actions: Partial<CanvasActions>) {
    commands = installTestCommands({ canvas: { actions } as unknown as WorkflowCanvasRef });
  }

  function commandIds(items: MenuItem[]): string[] {
    return items.flatMap(row => [...(row.commandId ? [row.commandId] : []), ...commandIds(row.children ?? [])]);
  }

  it('are all registered, and the ones that need a target stay out of the palette and the key table', () => {
    installWith({});
    const node = trimNode();
    const subgraph: WorkflowNode = { id: 's1', type: 'subgraph', position: [0, 0], params: {} };
    const used = new Set([
      ...commandIds(buildMenuItems({ kind: 'pane', at }, context(undefined))),
      ...commandIds(buildMenuItems({ kind: 'edge', edgeId: 'e1', at }, context(undefined))),
      ...commandIds(buildMenuItems({ kind: 'node', nodeId: 'n1', at }, context(node, { canComment: true, selectionSize: 2 }))),
      ...commandIds(buildMenuItems({ kind: 'node', nodeId: 's1', at }, context(subgraph))),
    ]);

    for (const id of used) expect(getCommand(id), id).toBeDefined();
    expect(new Set(CANVAS_COMMANDS.map(command => command.id))).toEqual(
      new Set([...used].filter(id => !['canvas.quickAdd', 'view.fitAll', 'edit.autoLayout'].includes(id))),
    );
    const bound = new Set(getKeybindingsSnapshot().map(record => record.id));
    for (const command of CANVAS_COMMANDS) {
      expect(command.palette, command.id).toBe(false);
      expect(bound.has(command.id), command.id).toBe(false);
    }
  });

  it('run on the canvas with the node, link or point the menu was opened on', () => {
    const actions = { toggleFlag: vi.fn(), removeEdge: vi.fn(), addReroute: vi.fn() };
    installWith(actions);
    const node = trimNode();
    const open = (target: MenuTarget) => render(createElement(ContextMenu, {
      x: 10, y: 10, onClose: vi.fn(), items: buildMenuItems(target, context(target.kind === 'node' ? node : undefined)),
    }));

    open({ kind: 'node', nodeId: 'n1', at });
    fireEvent.click(screen.getByRole('menuitemcheckbox', { name: 'Mute node' }));
    expect(actions.toggleFlag).toHaveBeenCalledWith('n1', 'muted');

    open({ kind: 'edge', edgeId: 'e1', at });
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete connection' }));
    expect(actions.removeEdge).toHaveBeenCalledWith('e1');

    open({ kind: 'pane', at });
    fireEvent.click(screen.getByRole('menuitem', { name: 'Add reroute' }));
    expect(actions.addReroute).toHaveBeenCalledWith(at);
  });
});

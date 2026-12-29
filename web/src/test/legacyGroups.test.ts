// The groups an older build listed beside a workflow's nodes become frame
// nodes when the workflow is read: titled, coloured and sized as the group
// was, holding the nodes the canvas would put in them, and the list goes.
import { describe, expect, it } from 'vitest';
import { rowToWorkflow, workflowDefinition } from '../api/website';
import { settleFrames } from '../components/canvas/model/groups';
import { linkedInputs, newNodeSize } from '../features/canvasInput/placement';
import { remapTemplateWorkflow } from '../features/templates/templateIds';
import { framesFromLegacyGroups } from '../features/workflow/legacyGroups';
import { normalizeWorkflow } from '../features/workflow/openWorkflow';
import type { Workflow, WorkflowNode } from '../types';
import { GROUP_DEFAULT_SIZE } from '../utils/nodeColor';

function node(id: string, position: [number, number], extra: Partial<WorkflowNode> = {}): WorkflowNode {
  return { id, type: 'string_primitive', position, params: {}, ...extra };
}

/** A workflow as an older build saved it: frames in a list of groups. */
function older(nodes: WorkflowNode[], groups: unknown, extra: Record<string, unknown> = {}): Workflow {
  return {
    id: 'wf', version: '2.0', app: 'bionodulo', name: 'Older', description: '',
    nodes, edges: [], outputs: {}, groups, ...extra,
  } as Workflow;
}

const group = (id: string, x: number, y: number, width: number, height: number, extra: Record<string, unknown> = {}) => ({
  id, name: id.toUpperCase(), position: [x, y], width, height, color: '#f59e0b', collapsed: false, ...extra,
});

const frames = (workflow: Workflow) => workflow.nodes.filter(item => item.type === 'group');
const parentOf = (workflow: Workflow, id: string) => workflow.nodes.find(item => item.id === id)?.parentId;

describe('framesFromLegacyGroups', () => {
  it('turns each group into a frame node holding the nodes that lie in it, and drops the list', () => {
    const read = framesFromLegacyGroups(older(
      [node('reads', [40, 60]), node('trim', [40, 260]), node('far', [900, 60])],
      [group('qc', 0, 0, 400, 500, { color: '#22c55e' })],
    ));
    expect('groups' in read).toBe(false);
    expect(frames(read)).toEqual([{
      id: 'qc', type: 'group', position: [0, 0], params: {},
      ui: { title: 'QC', color: '#22c55e', width: 400, height: 500 },
    }]);
    expect(parentOf(read, 'reads')).toBe('qc');
    expect(parentOf(read, 'trim')).toBe('qc');
    expect(parentOf(read, 'far')).toBeUndefined();
    // A frame comes before the nodes in it.
    expect(read.nodes[0].id).toBe('qc');
  });

  it('gives its nodes the frames the canvas would give them on a drop there', () => {
    // One node half inside, one mostly outside, one in a frame inside another.
    const nodes = [node('half', [280, 40]), node('out', [1200, 600]), node('inner', [520, 60]), node('outer', [460, 260])];
    const groups = [group('big', 440, 0, 500, 500), group('small', 500, 20, 300, 200), group('left', 0, 0, 400, 400)];
    const read = framesFromLegacyGroups(older(nodes, groups));
    // The canvas's own rule, applied to the same frames and nodes.
    const sizeOf = (item: WorkflowNode) => newNodeSize(item, item.node_info, linkedInputs([], item.id));
    const expected = settleFrames([...frames(read).map(frame => ({ ...frame, parentId: undefined })), ...nodes],
      new Set(nodes.map(item => item.id)), sizeOf);
    for (const id of ['half', 'out', 'inner', 'outer']) {
      expect(parentOf(read, id), id).toBe(expected.find(item => item.id === id)?.parentId);
    }
    expect(parentOf(read, 'inner')).toBe('small');
    expect(parentOf(read, 'outer')).toBe('big');
    expect(parentOf(read, 'half')).toBe('left');
    // A frame grows to hold the node it takes in, as on a drop.
    const left = read.nodes.find(item => item.id === 'left')!;
    expect(left.ui!.width).toBeGreaterThan(400);
  });

  it('keeps a frame that holds no node, and opens a collapsed group as an open frame', () => {
    const read = framesFromLegacyGroups(older([node('a', [1000, 1000])], [
      group('empty', 0, 0, 300, 200),
      group('shut', 0, 400, 300, 200, { collapsed: true }),
    ]));
    expect(frames(read).map(frame => frame.id)).toEqual(['empty', 'shut']);
    expect(frames(read).every(frame => !('collapsed' in frame.ui!))).toBe(true);
    expect(parentOf(read, 'a')).toBeUndefined();
  });

  it('gives a group whose id a node holds another id, and makes no frame twice', () => {
    const nodes = [node('qc', [2000, 0]), node('Shared', [3000, 0])];
    const read = framesFromLegacyGroups(older(nodes, [group('qc', 0, 0, 300, 200), group('shared', 0, 400, 300, 200)]));
    // Ids are told apart regardless of case, as the engine tells them apart.
    expect(frames(read).map(frame => frame.id)).toEqual(['qc_frame', 'shared_frame']);
    expect(read.nodes.filter(item => item.id === 'qc')).toHaveLength(1);

    // Read again with the list still there (an older editor wrote it back): nothing new.
    const again = framesFromLegacyGroups({ ...read, groups: [group('qc', 0, 0, 300, 200), group('shared', 0, 400, 300, 200)] } as Workflow);
    expect(again.nodes).toEqual(read.nodes);
  });

  it('makes the same frames from the same content, so two editors agree', () => {
    const content = () => older([node('a', [20, 60])], [group('g', 0, 0, 300, 200), { name: 'No id', position: [0, 400] }]);
    expect(framesFromLegacyGroups(content())).toEqual(framesFromLegacyGroups(content()));
    expect(frames(framesFromLegacyGroups(content())).map(frame => frame.id)).toEqual(['g', 'group_2']);
  });

  it('returns a workflow without the list, at any level, as the same object', () => {
    const inner = { version: '2.0', app: 'bionodulo', name: 'Inner', description: '', nodes: [node('x', [0, 0])], edges: [] };
    const plain: Workflow = {
      id: 'wf', version: '2.0', app: 'bionodulo', name: 'Plain', description: '', outputs: {}, parameters: [],
      nodes: [node('a', [0, 0]), node('sub', [300, 0], { type: 'subgraph', params: { workflow: inner } })], edges: [],
    };
    expect(framesFromLegacyGroups(plain)).toBe(plain);
    expect(normalizeWorkflow(plain)).toBe(plain);
  });

  it('takes away an empty list, and the lists of subgraphs, frames included', () => {
    const inner = {
      version: '2.0', app: 'bionodulo', name: 'Inner', description: '', edges: [],
      nodes: [node('x', [20, 60])], groups: [group('inside', 0, 0, 300, 200)],
    };
    const read = framesFromLegacyGroups(older([node('sub', [300, 0], { type: 'subgraph', params: { workflow: inner } })], []));
    expect('groups' in read).toBe(false);
    const level = read.nodes[0].params.workflow as Workflow;
    expect('groups' in level).toBe(false);
    expect(frames(level).map(frame => frame.ui?.title)).toEqual(['INSIDE']);
    expect(parentOf(level, 'x')).toBe('inside');
    // The subgraph node keeps everything else it had.
    expect(read.nodes[0]).toMatchObject({ id: 'sub', type: 'subgraph', position: [300, 0] });
  });

  it('frames the nodes an assistant named, whole, with the room a frame around a selection leaves', () => {
    // Sized from where the nodes start, as the assistant of an older engine did.
    const nodes = [node('a', [100, 100]), node('b', [400, 100]), node('c', [1200, 100])];
    const read = framesFromLegacyGroups(older(nodes, [
      { id: 'group_ai', name: 'QC', position: [40, 40], width: 420, height: 120, node_ids: ['a', 'b'], color: '#6366f1', collapsed: false },
    ]));
    expect(parentOf(read, 'a')).toBe('group_ai');
    expect(parentOf(read, 'b')).toBe('group_ai');
    expect(parentOf(read, 'c')).toBeUndefined();
    const frame = frames(read)[0];
    const sizeB = newNodeSize(nodes[1], undefined);
    expect(frame.position[0] + frame.ui!.width).toBeGreaterThanOrEqual(400 + sizeB.width);
  });

  it('makes a plain node id of any group id, and reads what a room snapshot keys by id', () => {
    const read = framesFromLegacyGroups(older([], {
      'a/b': { id: 'a/b', name: 'Slashed', position: [0, 0], width: 100, height: 100 },
      ' .dots. ': { id: ' .dots. ', position: [0, 200] },
      con: { id: 'con', position: [0, 400] },
      junk: 'not a group',
    }));
    expect(frames(read).map(frame => frame.id)).toEqual(['a_b', 'dots', 'group_3']);
    // Without a size of its own a frame is as large as a new one.
    expect(frames(read)[1].ui).toEqual({ width: GROUP_DEFAULT_SIZE.width, height: GROUP_DEFAULT_SIZE.height });
  });

  it('is part of reading a tab, a cloud row and a template, and nothing writes the list', () => {
    const content = older([node('a', [20, 60])], [group('g', 0, 0, 300, 200)]);
    const tab = normalizeWorkflow(content);
    expect('groups' in tab).toBe(false);
    expect(parentOf(tab, 'a')).toBe('g');

    const { id: _id, name: _name, description: _description, ...definition } = content;
    const row = rowToWorkflow({ id: 'row', name: 'Row', description: null, definition });
    expect('groups' in row).toBe(false);
    expect(parentOf(row, 'a')).toBe('g');
    expect(workflowDefinition(row)).not.toHaveProperty('groups');

    // A template's frames get fresh ids like its nodes, and the nodes follow them.
    const opened = remapTemplateWorkflow(content);
    const [frame] = frames(opened);
    expect(frame.id).toMatch(/^group_[0-9a-f]{8}$/);
    expect(opened.nodes.find(item => item.type !== 'group')?.parentId).toBe(frame.id);
  });
});

describe('the definition the website stores', () => {
  it('never carries the list, whatever object it is made from', () => {
    const definition = workflowDefinition(older([node('reads', [40, 60])], [group('qc', 0, 0, 400, 500)]));
    expect('groups' in definition).toBe(false);
    expect(definition.nodes.map(item => item.id)).toEqual(['reads']);
  });
});

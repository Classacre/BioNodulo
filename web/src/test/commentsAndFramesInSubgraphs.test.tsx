// What stands on or around a step goes with it into a subgraph and out again,
// on the real canvas: the marks of its comments and the frame it lies in.
import { act, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef, useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Comment } from '../collab/types';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
// Both load on first use.
import '../components/canvas/NodeComments';
import '../components/canvas/hooks/regroup';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import { setLanguage } from '../i18n';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { WorkflowEdge, WorkflowNode } from '../types';
import { convertSelectionToSubgraph, unpackSubgraph } from '../utils/subgraph';
import { getInnerWorkflow } from '../utils/subgraphView';
import { CanvasHarness, link, measureCanvasInTests, trimInfo, trimNode, type HarnessHandle } from './helpers/canvasHarness';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

measureCanvasInTests();
beforeEach(async () => {
  localStorage.clear();
  await setLanguage('en');
});
afterEach(() => getDefaultStore().set(resetSubgraphNavAtom));

const settled = async (action: () => void = () => {}) => {
  await act(async () => {
    action();
    await import('../components/canvas/hooks/regroup');
    await import('../components/canvas/NodeComments');
  });
  await act(async () => {});
};

describe('the comments on a step', () => {
  const said = (id: string, node_id: string, patch: Partial<Comment> = {}): Comment => ({
    id, workflow_id: 'w', node_id, parent_id: null, user_id: 'colleague', user_name: 'Bea', user_color: '#123456', content: `about ${node_id}`,
    resolved: false, created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z', replies: [], ...patch,
  });
  let nodes: WorkflowNode[] = [];
  const added = vi.fn();
  const canvas = createRef<WorkflowCanvasRef>();

  function Host({ comments: first }: { comments: Comment[] }) {
    const [held, setNodes] = useState<WorkflowNode[]>([trimNode('a', 0, 0), trimNode('b', 300, 0)]);
    const [edges, setEdges] = useState<WorkflowEdge[]>([link('a', 'b')]);
    nodes = held;
    return (
      <WorkflowCanvas
        ref={canvas} nodes={held} edges={edges} objectInfo={trimInfo} workflowId="w" workflowName="W" onNodesChange={setNodes} onEdgesChange={setEdges}
        onPushHistory={() => {}} snapToGrid={false} showMinimap={false} nodeComments={first} currentUserId="me" currentUserName="Ada" currentUserColor="#fff"
        onAddComment={added} onResolveComment={() => {}} onDeleteComment={() => {}}
      />
    );
  }
  const marks = () => [...document.querySelectorAll('.collab-comment-pin')].map(pin => pin.getAttribute('title'));
  const host = () => nodes.find(node => node.type === 'subgraph')!;

  it('are marked on it, on the subgraph around it while they are open, and on it again inside and after unpacking', async () => {
    render(<Host comments={[said('c1', 'a'), said('c2', 'b', { resolved: true })]} />);
    await settled();
    expect(marks()).toEqual(['1 comment, unread', '1 comment, unread']);

    await settled(() => canvas.current!.actions.selectAll());
    await settled(() => canvas.current!.actions.convertSelectionToSubgraph());
    expect(nodes.map(node => node.type)).toEqual(['subgraph']);
    expect(marks()).toEqual(['1 open comment on a step inside. Click to enter the subgraph']);

    await settled(() => fireEvent.click(document.querySelector('.collab-comment-pin')!));
    expect(document.querySelector(`.react-flow__node[data-id="${host().id}.a"]`)).not.toBeNull();
    expect(marks()).toEqual(['1 comment, unread', '1 comment, unread']);

    await settled(() => canvas.current!.exitSubgraph());
    await settled(() => canvas.current!.actions.unpackSubgraph(host().id));
    expect(marks()).toEqual(['1 comment, unread', '1 comment, unread']);
  });

  it('are found when they were written inside, stay read, and a new one names the place of the step', async () => {
    const view = render(<Host comments={[said('c1', 'a')]} />);
    await settled();
    await settled(() => canvas.current!.actions.selectAll());
    await settled(() => canvas.current!.actions.convertSelectionToSubgraph());
    const place = `${host().id}.a`;
    await settled(() => view.rerender(<Host comments={[said('c1', place)]} />));
    await settled(() => canvas.current!.actions.enterSubgraph(host().id));
    await settled(() => fireEvent.click(document.querySelector('.collab-comment-pin')!));
    expect(screen.getByText(`about ${place}`)).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText('Add a comment…'), { target: { value: 'Agreed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(added).toHaveBeenLastCalledWith('Agreed', place, null);

    await settled(() => canvas.current!.exitSubgraph());
    await settled(() => canvas.current!.actions.unpackSubgraph(host().id));
    expect(nodes.map(node => node.id)).toEqual(['a', 'b']);
    expect(marks()).toEqual(['1 comment']);
  });
});

describe('a frame', () => {
  const frame: WorkflowNode = { id: 'g', type: 'group', position: [280, -60], params: {}, ui: { title: 'QC', width: 700, height: 300 } };
  const framed = [frame, trimNode('a', 300, 0, { parentId: 'g' }), trimNode('b', 600, 0, { parentId: 'g' })];

  async function show(nodes: WorkflowNode[], edges: WorkflowEdge[]) {
    const harness = createRef<HarnessHandle>();
    render(<CanvasHarness ref={harness} nodes={nodes} edges={edges} />);
    await settled();
    return harness.current!;
  }
  const inside = (handle: HarnessHandle) => getInnerWorkflow(handle.nodes().find(node => node.type === 'subgraph')!)!.nodes;

  it('that goes into a subgraph with its steps still holds them there: they are copied and deleted with it', async () => {
    const made = convertSelectionToSubgraph(framed, [link('a', 'b')], ['g', 'a', 'b'], 'Group')!;
    const handle = await show(made.nodes, made.edges);
    await settled(() => handle.canvas!.actions.enterSubgraph(made.subgraphId));
    const drawn = `${made.subgraphId}.g`;
    expect(handle.canvas!.actions.copy([drawn])?.nodes.map(node => [node.id, node.parentId])).toEqual([['g', undefined], ['a', 'g'], ['b', 'g']]);
    await settled(() => handle.canvas!.actions.deleteGroup(drawn));
    expect(inside(handle)).toEqual([]);
  });

  it('made inside a subgraph holds its steps after unpacking, also in a file that stored them with the path of the level', async () => {
    const made = convertSelectionToSubgraph([trimNode('a', 300, 0), trimNode('b', 600, 0)], [link('a', 'b')], ['a', 'b'], 'Group')!;
    const handle = await show(made.nodes, made.edges);
    await settled(() => handle.canvas!.actions.enterSubgraph(made.subgraphId));
    await settled(() => handle.canvas!.actions.selectAll());
    await settled(() => handle.canvas!.createGroupFromSelection());
    const [own, ...members] = inside(handle);
    expect(members.map(node => [node.id, node.parentId])).toEqual([['a', own.id], ['b', own.id]]);
    const now = handle.nodes();
    expect(unpackSubgraph(now, handle.edges(), made.subgraphId)!.nodes.map(node => [node.id, node.parentId]))
      .toEqual([[own.id, undefined], ['a', own.id], ['b', own.id]]);

    // As it was stored before.
    const stored = now.map(node => ({
      ...node, params: { ...node.params, workflow: { nodes: [own, ...members.map(member => ({ ...member, parentId: `${made.subgraphId}.${own.id}` }))], edges: [] } },
    }));
    expect(unpackSubgraph(stored, [], made.subgraphId)!.nodes.map(node => node.parentId)).toEqual([undefined, own.id, own.id]);
  });

  it('around steps that go into a subgraph without it holds the subgraph, and the steps again after unpacking', () => {
    const made = convertSelectionToSubgraph(framed, [link('a', 'b')], ['a', 'b'], 'Group')!;
    expect(made.nodes.map(node => [node.type, node.parentId])).toEqual([['group', undefined], ['subgraph', 'g']]);
    const unpacked = (nodes: WorkflowNode[]) => unpackSubgraph(nodes, made.edges, made.subgraphId)!.nodes
      .filter(node => node.type !== 'group').map(node => [node.id, node.parentId]);
    expect(unpacked(made.nodes)).toEqual([['a', 'g'], ['b', 'g']]);

    // Dragged out of it, or into another one, the subgraph takes its steps along.
    const other: WorkflowNode = { ...frame, id: 'h', position: [280, 900] };
    const dragged = (parentId?: string) => [other, ...made.nodes.map(node => (
      node.type === 'subgraph' ? { ...node, position: [450, 1000] as [number, number], parentId } : node
    ))];
    expect(unpacked(dragged())).toEqual([['a', undefined], ['b', undefined]]);
    expect(unpacked(dragged('h'))).toEqual([['a', 'h'], ['b', 'h']]);
  });
});

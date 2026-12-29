import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { collabRoom, type CollabRoomSync } from '../../state/collabSession';
import type { Workflow } from '../../types';
import { useWorkflowComments, type WorkflowComment, type WorkflowCommentsInput } from './useWorkflowComments';

const located = vi.hoisted(() => ({ locateNode: vi.fn(async () => true) }));
vi.mock('../issues/locateNode', () => located);

const comment = (id: string, patch: Partial<WorkflowComment> = {}): WorkflowComment => ({
  id, workflow_id: 'wf', node_id: null, parent_id: null, user_id: 'u', user_name: 'U', user_color: '#123456',
  content: id, resolved: false, created_at: '2026-12-01T00:00:00.000Z', updated_at: '2026-12-01T00:00:00.000Z', replies: [], ...patch,
});
const flow = (comments: WorkflowComment[]): Workflow => ({
  id: 'wf', version: '1', app: 'bionodulo', name: 'Flow', description: '',
  nodes: [{ id: 'align', type: 'bwa', position: [0, 0], params: {}, ui: { title: 'Align reads' } }], edges: [], comments,
});
const me = { id: 'me', name: 'Ada', color: '#abcdef' };

function mount(workflow: Workflow) {
  const edit = vi.fn<WorkflowCommentsInput['edit']>();
  const view = renderHook((props: WorkflowCommentsInput) => useWorkflowComments(props), {
    initialProps: { workflow, currentUser: me, objectInfo: {}, edit },
  });
  return { ...view, edit };
}

afterEach(() => { collabRoom.current = null; });

describe('the open workflow\'s comments', () => {
  it('adds, resolves and deletes through an edit of the open tab, and hands each list to the room', () => {
    const onCommentsChanged = vi.fn();
    collabRoom.current = { onCommentsChanged } as unknown as CollabRoomSync;
    const { result, edit } = mount(flow([comment('c1'), comment('r1', { parent_id: 'c1' }), comment('c2')]));

    act(() => result.current.onAddComment('Looks good', 'align', null));
    const added = edit.mock.calls[0][0].comments!;
    expect(added).toHaveLength(4);
    expect(added[3]).toMatchObject({ workflow_id: 'wf', node_id: 'align', parent_id: null, user_id: 'me', user_name: 'Ada', content: 'Looks good' });
    expect(onCommentsChanged).toHaveBeenLastCalledWith(added);

    act(() => result.current.onResolveComment('c2'));
    expect(edit.mock.calls[1][0].comments!.find(item => item.id === 'c2')?.resolved).toBe(true);

    // A deleted comment takes its replies with it.
    act(() => result.current.onDeleteComment('c1'));
    expect(edit.mock.calls[2][0].comments!.map(item => item.id)).toEqual(['c2']);
  });

  it('keeps its handlers while the workflow is edited, and acts on the comments as they are then', () => {
    const { result, rerender, edit } = mount(flow([comment('c1')]));
    const first = result.current;
    rerender({ workflow: flow([comment('c1'), comment('c2')]), currentUser: me, objectInfo: {}, edit });
    expect(result.current.onDeleteComment).toBe(first.onDeleteComment);
    act(() => result.current.onDeleteComment('c1'));
    expect(edit.mock.calls[0][0].comments!.map(item => item.id)).toEqual(['c2']);
  });

  it('shows a comment on its node wherever that is now, and leaves what is stored as it was', () => {
    const align = flow([]).nodes[0];
    const sub = (nodes: Workflow['nodes'], id = 'sub') => ({ id, type: 'subgraph', position: [0, 0] as [number, number], params: { workflow: { nodes, edges: [] } } });
    const comments = [comment('c1', { node_id: 'align' }), comment('c2', { node_id: 'sub.align' }), comment('c3'), comment('c4', { node_id: 'gone' })];
    const places = (nodes: Workflow['nodes']) => {
      const { result, unmount } = mount({ ...flow(comments), nodes });
      const now = result.current.comments.map(item => item.node_id);
      const names = now.map(id => (id ? result.current.nodeName(id) : null));
      act(() => result.current.focusNode(now[0]!));
      unmount();
      return { now, names };
    };

    expect(places([align]).now).toEqual(['align', 'align', null, 'gone']);
    expect(located.locateNode).toHaveBeenLastCalledWith({ nodeId: 'align', path: [] });
    const deeper = places([sub([sub([align], 'inner')])]);
    expect(deeper).toEqual({ now: ['sub.inner.align', 'sub.inner.align', null, 'gone'], names: ['Align reads', 'Align reads', null, null] });
    expect(located.locateNode).toHaveBeenLastCalledWith({ nodeId: 'align', path: ['sub', 'inner'] });

    const { result, edit } = mount({ ...flow(comments), nodes: [sub([align])] });
    act(() => result.current.onResolveComment('c3'));
    expect(edit.mock.calls[0][0].comments!.map(item => item.node_id)).toEqual(['align', 'sub.align', null, 'gone']);
  });

  it('names a node of the open workflow by its title, and none that is not there', () => {
    const { result } = mount(flow([]));
    expect(result.current.nodeName('align')).toBe('Align reads');
    expect(result.current.nodeName('gone')).toBeNull();
  });
});

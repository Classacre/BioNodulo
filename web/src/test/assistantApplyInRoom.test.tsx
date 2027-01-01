// Applying the assistant's proposal in a live room: what the others did since
// the message was sent stays, in the tab and in the room; where they changed
// what the proposal changes, the person is asked.

import { act, renderHook, waitFor } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RoomContent } from '../collab/yjsDoc';
import type { Comment } from '../collab/types';
import { saveMarks } from '../features/auditLog/saveMarks';
import { foreignContent } from '../features/runs/foreignContent';
import { useTemplateActions, type TemplateActions } from '../features/templates/useTemplateActions';
import { workflowDocuments } from '../features/workflow/documents';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { LOCAL_BROWSER_STORAGE_SCOPE } from '../utils/browserStorageScope';
import { endSession, openLiveRoom, startSession, stored, type LiveRoom } from './helpers/liveRoom';
import { node, syncTo, workflow } from './helpers/roomHost';
import '../i18n';

vi.mock('../collab/config', () => ({ COLLAB_TRANSPORT: 'local', CLOUD_COLLAB_HOST: 'rooms.example', ROOM_PROTOCOL: 2 }));
vi.mock('../collab/useCollab', async () => ({ useCollab: (await import('./helpers/roomConnection')).useRoomConnection }));
vi.mock('../hooks/collab/useCollabPolling', () => ({ useCollabPolling: () => undefined }));
vi.mock('../hooks/collab/useAuth', () => ({
  useAuth: () => ({
    authUser: { id: 'user-1', name: 'Ada', color: '#123456' }, authReady: true, showAuthDialog: false,
    setShowAuthDialog: () => undefined, handleAuthLogin: () => undefined, handleAuthClose: () => undefined,
  }),
}));
vi.mock('../api/client', () => ({
  ApiError: class extends Error {},
  apiPost: vi.fn(async () => ({})),
  apiGet: vi.fn(async (path: string) => (path === '/api/collab/presence' ? { users: [] } : {})),
  apiDelete: vi.fn(async () => ({})),
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../settings/store', () => ({ useSettingsReady: () => true, getSetting: () => false, setSetting: () => undefined }));

const link = (from: string, to: string): WorkflowEdge => (
  { id: `${from}-${to}`, from: { node: from, output: 'out' }, to: { node: to, input: 'in' } }
);
const owner = {};
const t = ((key: string) => key) as unknown as TFunction;

let room: LiveRoom;
/** App's applyWorkflow for the room's tab. */
let actions: { result: { current: TemplateActions }; unmount: () => void };
const expectBoth = (nodes: Array<[string, unknown]>) => expect(room.nodes()).toEqual({ tab: nodes, room: nodes });

async function openRoomWith(start: Workflow): Promise<void> {
  room = await openLiveRoom(start);
  const { api } = room;
  actions = renderHook(() => useTemplateActions({
    editorMode: false, linkReady: false, objectInfo: {},
    workflowsRef: { get current() { return api.current.workflows; } },
    activeWorkflowRef: { get current() { return api.current.activeWorkflow; } },
    dirtyIdsRef: { get current() { return api.current.dirtyIds; } },
    activeIndex: 0, activeWorkflowId: start.id!, collabSessionActive: true,
    storageScope: LOCAL_BROWSER_STORAGE_SCOPE, storageOwner: owner, storageOwnerRef: { current: owner },
    setWorkflow: (index, updater) => api.current.setWorkflow(index, updater),
    addWorkflow: (added, options) => api.current.addWorkflow(added, options),
    setActiveIndex: index => api.current.setActiveIndex(index),
    canvasRef: { current: null }, t,
  }));
}

/** What the message was sent with, as the chat keeps it. */
const asSent = (): RoomContent => {
  const { name, nodes, edges, parameters, comments } = room.tab();
  return { name, nodes, edges, parameters, comments };
};
/**
 * The proposal as the chat holds it: the backend edits a copy of the workflow
 * the message carried and returns all of it, and the chat keeps neither its
 * parameters nor its comments.
 */
const draftOf = (change: (nodes: WorkflowNode[]) => WorkflowNode[], more: Partial<Workflow> = {}): Workflow => {
  const { id, version, app, name, description, nodes, edges, outputs } = JSON.parse(JSON.stringify(room.tab())) as Workflow;
  return { id, version, app, name, description, nodes: change(nodes), edges, outputs, environment: undefined, dependencies: undefined, ...more } as Workflow;
};
const setParams = (id: string, params: Record<string, unknown>) => (nodes: WorkflowNode[]) => (
  nodes.map(item => (item.id === id ? { ...item, params } : item))
);
async function apply(draft: Workflow, madeFrom?: RoomContent): Promise<{ answer: () => boolean | undefined }> {
  let answer: boolean | undefined;
  await act(async () => {
    void actions.result.current.applyWorkflow(draft, madeFrom).then(value => { answer = value; });
    await import('../features/templates/applyInRoom');
  });
  return { answer: () => answer };
}
const question = () => waitFor(() => {
  expect(getDialogSnapshot()).toHaveLength(1);
  return getDialogSnapshot()[0];
});
async function choose(label: string | null): Promise<void> {
  const dialog = await question();
  const value = label === null ? null : dialog.choices!.find(choice => choice.label === label)!.value;
  await act(async () => resolveDialog(dialog.id, value));
}

beforeEach(() => {
  startSession();
  foreignContent.reload();
});
afterEach(() => {
  actions.unmount();
  room.unmount();
  endSession();
});

describe('the assistant\'s proposal, applied in a live room', () => {
  const start = () => workflow('wf', 'Shared', [node('a', { x: 1 }), node('b', { y: 1 })]);
  const meanwhile = () => room.collaborator(server => {
    server.getMap('nodes').set('theirs', stored('theirs'));
    server.getMap('nodes').set('b', stored('b', { y: 2 }));
  });

  it('keeps the node a collaborator added and the value one changed while the model worked, without a question', async () => {
    await openRoomWith(start());
    const madeFrom = asSent();
    const draft = draftOf(setParams('a', { x: 9 }));
    meanwhile();
    // What was done before is a save of its own, without the assistant's mark.
    const apart = vi.fn((id: string) => { expect(saveMarks.of(id).assistant).toBeUndefined(); });
    const stop = workflowDocuments.onSetApart(apart);

    const applied = await apply(draft, madeFrom);
    stop();
    expect(apart).toHaveBeenCalledExactlyOnceWith('wf');
    expect(saveMarks.of('wf').assistant).toBeDefined();
    expect(getDialogSnapshot()).toEqual([]);
    expect(applied.answer()).toBe(true);
    expectBoth([['a', { x: 9 }], ['b', { y: 2 }], ['theirs', {}]]);
    // The assistant made part of it: "On change" does not run it by itself.
    expect(foreignContent.has('wf')).toBe(true);
  });

  it('is one undo step that takes back only what the proposal changed', async () => {
    await openRoomWith(start());
    const madeFrom = asSent();
    const draft = draftOf(nodes => [...setParams('a', { x: 9 })(nodes), node('drafted')], { edges: [link('a', 'drafted')] });
    meanwhile();
    await apply(draft, madeFrom);
    expectBoth([['a', { x: 9 }], ['b', { y: 2 }], ['drafted', {}], ['theirs', {}]]);
    room.collaborator(server => server.getMap('nodes').set('later', stored('later')));

    await room.undo();
    expectBoth([['a', { x: 1 }], ['b', { y: 2 }], ['later', {}], ['theirs', {}]]);
    expect(room.tab().edges).toEqual([]);
    expect(room.api.current.history.canUndo()).toBe(false);
    await room.redo();
    expectBoth([['a', { x: 9 }], ['b', { y: 2 }], ['drafted', {}], ['later', {}], ['theirs', {}]]);
    expect(room.tab().edges.map(edge => edge.id)).toEqual(['a-drafted']);
  });

  it.each([
    ['Keep the newer changes', { x: 5 }],
    ['Use the assistant\'s version', { x: 9 }],
  ])('asks when both changed the same node: "%s"', async (label, params) => {
    await openRoomWith(start());
    const madeFrom = asSent();
    const draft = draftOf(setParams('a', { x: 9 }));
    meanwhile();
    room.collaborator(server => server.getMap('nodes').set('a', stored('a', { x: 5 })));

    const applied = await apply(draft, madeFrom);
    const asked = await question();
    expect(asked.title).toBe('Changed since you asked');
    expect(asked.choices!.find(choice => choice.primary)!.label).toBe('Keep the newer changes');
    expect(applied.answer()).toBeUndefined();
    // The others go on while the question is open.
    room.collaborator(server => server.getMap('nodes').set('b', stored('b', { y: 3 })));
    await choose(label);
    expect(applied.answer()).toBe(true);
    expect(getDialogSnapshot()).toEqual([]);
    expectBoth([['a', params], ['b', { y: 3 }], ['theirs', {}]]);
  });

  it('changes nothing when that question is closed', async () => {
    await openRoomWith(start());
    const madeFrom = asSent();
    const draft = draftOf(setParams('a', { x: 9 }));
    room.collaborator(server => server.getMap('nodes').set('a', stored('a', { x: 5 })));

    const applied = await apply(draft, madeFrom);
    await choose(null);
    expect(applied.answer()).toBe(false);
    expectBoth([['a', { x: 5 }], ['b', { y: 1 }]]);
    expect(room.api.current.history.canUndo()).toBe(false);
  });

  it('changes nothing when another tab came on screen while the question was open', async () => {
    await openRoomWith(start());
    const madeFrom = asSent();
    const draft = draftOf(setParams('a', { x: 9 }));
    room.collaborator(server => server.getMap('nodes').set('a', stored('a', { x: 5 })));

    const applied = await apply(draft, madeFrom);
    await question();
    act(() => room.api.current.addTab());
    await choose('Use the assistant\'s version');
    expect(applied.answer()).toBe(false);
    expectBoth([['a', { x: 5 }], ['b', { y: 1 }]]);
  });

  it('does not take a node opened further since the message was sent for a change of it, and leaves it opened', async () => {
    await openRoomWith(start());
    const madeFrom = asSent();
    const draft = draftOf(setParams('a', { x: 9 }));
    room.edit(tab => ({ nodes: tab.nodes.map(item => ({ ...item, ui: { paramsExpanded: 'more' as const } })) }));

    const applied = await apply(draft, madeFrom);
    expect(applied.answer()).toBe(true);
    expectBoth([['a', { x: 9 }], ['b', { y: 1 }]]);
    expect(room.tab().nodes.map(item => item.ui?.paramsExpanded)).toEqual(['more', 'more']);
  });

  it('keeps the workflow\'s comments and parameters, which a proposal does not carry', async () => {
    const note: Comment = {
      id: 'c1', workflow_id: 'wf', node_id: null, parent_id: null, user_id: 'u', user_name: 'U', user_color: '#123456',
      content: 'Mind the adapters', resolved: false, created_at: '2026-11-28T09:00:00.000Z', updated_at: '2026-11-28T09:00:00.000Z', replies: [],
    };
    const threads = [{ name: 'threads', type: 'INT', value: 4 }];
    await openRoomWith({ ...start(), comments: [note], parameters: threads });
    const madeFrom = asSent();
    const applied = await apply(draftOf(setParams('a', { x: 9 })), madeFrom);
    expect(applied.answer()).toBe(true);
    expectBoth([['a', { x: 9 }], ['b', { y: 1 }]]);
    expect(room.tab().parameters).toEqual(threads);
    expect(room.tab().comments?.map(item => item.content)).toEqual(['Mind the adapters']);
    expect(room.server.getMap('meta').get('parameters')).toEqual(threads);
    expect(room.server.getMap('comments').size).toBe(1);
  });

  it('takes the name and the description the proposal gives', async () => {
    await openRoomWith(start());
    const madeFrom = asSent();
    const applied = await apply(draftOf(nodes => nodes, { name: 'QC of the reads', description: 'Trims and checks' }), madeFrom);
    expect(applied.answer()).toBe(true);
    expect(room.tab()).toMatchObject({ name: 'QC of the reads', description: 'Trims and checks' });
    syncTo(room.doc, room.server);
    expect(room.server.getMap('meta').get('name')).toBe('QC of the reads');
  });

  it('deletes nothing that has reached the room and is not drawn in the tab yet, and its undo does not either', async () => {
    await openRoomWith(start());
    const madeFrom = asSent();
    const draft = draftOf(setParams('a', { x: 9 }));
    // The code is there, so that Apply goes on before the tab is drawn again.
    await import('../features/templates/applyInRoom');
    let applied: Promise<boolean> | undefined;
    await act(async () => {
      room.collaborator(server => server.getMap('nodes').set('theirs', stored('theirs')), { drawn: false });
      expect(room.tab().nodes.map(item => item.id)).toEqual(['a', 'b']);
      applied = actions.result.current.applyWorkflow(draft, madeFrom);
      await applied;
    });
    expect(await applied).toBe(true);
    expectBoth([['a', { x: 9 }], ['b', { y: 1 }], ['theirs', {}]]);

    await room.undo();
    expectBoth([['a', { x: 1 }], ['b', { y: 1 }], ['theirs', {}]]);
  });

  describe('that does not say what it was made from', () => {
    it.each([
      ['Cancel', false, [['a', { x: 1 }], ['b', { y: 2 }], ['theirs', {}]]],
      ['Replace for everyone', true, [['a', { x: 9 }], ['b', { y: 1 }]]],
    ] as Array<[string, boolean, Array<[string, unknown]>]>)('asks before it replaces the workflow of everyone: "%s"', async (label, answer, nodes) => {
      await openRoomWith(start());
      const draft = draftOf(setParams('a', { x: 9 }));
      meanwhile();
      room.someoneElse();

      const applied = await apply(draft);
      const asked = await question();
      expect(asked.title).toBe('Replace the shared workflow?');
      expect(asked.choices!.find(choice => choice.primary)!.label).toBe('Cancel');
      await choose(label);
      expect(applied.answer()).toBe(answer);
      expectBoth(nodes);
    });

    it('replaces it without a question while nobody else is in the room, as one undo step', async () => {
      await openRoomWith(start());
      const draft = draftOf(setParams('a', { x: 9 }));
      const applied = await apply(draft);
      expect(getDialogSnapshot()).toEqual([]);
      expect(applied.answer()).toBe(true);
      expectBoth([['a', { x: 9 }], ['b', { y: 1 }]]);
      await room.undo();
      expectBoth([['a', { x: 1 }], ['b', { y: 1 }]]);
    });
  });
});

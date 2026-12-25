import { act, render, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { useSyncExternalStore } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Awareness, applyAwarenessUpdate, encodeAwarenessUpdate, removeAwarenessStates } from 'y-protocols/awareness';
import * as Y from 'yjs';
import { cloudInviteSessionAtom } from '../auth/inviteSession';
import { attachAwareness } from '../collab/awarenessStore';
import CollabLayer, { type CollabLayerProps } from '../collab/CollabLayer';
import type { RoomDocs } from '../collab/roomDocs';
import { EMPTY_ROOM_WAIT_MS } from '../collab/roomSync';
import type { CollabRoomState } from '../collab/useCollab';
import { roomContentId, workflowToDoc, writeRoomStamp } from '../collab/yjsDoc';
import { workflowDocuments } from '../features/workflow/documents';
import { workflowSaveKey } from '../features/workflow/openWorkflow';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import {
  collabConnectionAtom, collabRequestsAtom, collabRoom, collabRoomIdAtom, collabSessionAtom, collabUnansweredAtom, dismissCollab,
  IDLE_COLLAB_SESSION, requestCollab,
} from '../state/collabSession';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import type { Workflow, WorkflowNode } from '../types';
import { roomCarried } from './helpers/roomHost';
import '../i18n';

// The room's connection, driven by the test: what useCollab reports.
const connection = vi.hoisted(() => {
  const closed = {
    room: null, localSessionId: 'session-me', connected: false, connecting: false, synced: false,
    offline: false, error: null, reconnectAttempt: 0,
  };
  const listeners = new Set<() => void>();
  return {
    closed,
    state: closed as unknown,
    listeners,
    asked: [] as Array<string | null>,
    docs: null as unknown,
  };
});
function report(next: Partial<CollabRoomState>) {
  connection.state = { ...(connection.state as CollabRoomState), ...next };
  connection.listeners.forEach(listener => listener());
}

vi.mock('../collab/useCollab', () => ({
  useCollab: (workflowId: string | null, _user: unknown, docs: unknown) => {
    connection.asked.push(workflowId);
    connection.docs = docs;
    return useSyncExternalStore(
      listener => { connection.listeners.add(listener); return () => { connection.listeners.delete(listener); }; },
      () => connection.state,
    );
  },
}));
vi.mock('../hooks/collab/useCollabPolling', () => ({ useCollabPolling: () => undefined }));
// The hosted editor's rooms: who is in one is known from the room itself.
const transport = vi.hoisted(() => ({ COLLAB_TRANSPORT: 'cloud' as 'local' | 'cloud', CLOUD_COLLAB_HOST: 'rooms.example', ROOM_PROTOCOL: 2 }));
vi.mock('../collab/config', () => transport);
vi.mock('../api/client', () => ({
  ApiError: class extends Error {},
  apiPost: vi.fn(async () => ({})), apiGet: vi.fn(async () => ({})), apiDelete: vi.fn(async () => ({})),
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
// The share link the page was opened with, and what the website answers to it and to a link asked for.
const page = vi.hoisted(() => ({ link: null as { workflowId: string; inviteToken: string } | null }));
vi.mock('../state/collabSession', async importOriginal => {
  const actual = await importOriginal<typeof import('../state/collabSession')>();
  return { ...actual, get initialCollabLink() { return page.link; } };
});
const invitations = vi.hoisted(() => ({ joinCloudInvite: vi.fn(), createCloudInvite: vi.fn() }));
vi.mock('../collab/cloudInvite', async importOriginal => ({
  ...(await importOriginal<typeof import('../collab/cloudInvite')>()), ...invitations,
}));
vi.mock('../auth/inviteSession', async importOriginal => ({
  ...(await importOriginal<typeof import('../auth/inviteSession')>()), storedGuestName: () => 'Ada',
}));
vi.mock('../settings/store', () => ({
  useSettingsReady: () => true,
  getSetting: () => false,
  setSetting: () => undefined,
}));

const store = getDefaultStore();
const signedIn = { id: 'user-1', name: 'Ada', color: '#123456' };
const cloudEditor = { editorMode: true, user: { id: 'user-1' } } as unknown as CloudConfig;

function node(id: string): WorkflowNode {
  return { id, type: 'fastqc', position: [0, 0], params: {} };
}

/** The shell around the unit: one open tab, the save queue's switch, the canvas. */
function shell(nodes: WorkflowNode[] = [node('a')]) {
  const tab: { current: Workflow } = {
    current: { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Shared', description: '', nodes, edges: [], outputs: {} },
  };
  const props: CollabLayerProps = {
    workflowId: 'wf',
    workflowName: 'Shared',
    openWorkflowIds: 'wf',
    getTabs: () => ({ workflows: [tab.current], activeIndex: 0, unsaved: new Set<string>() }),
    updateTab: vi.fn(),
    applyRemoteTab: vi.fn((_id: string, change: (tab: Workflow) => Partial<Workflow>) => { tab.current = { ...tab.current, ...change(tab.current) }; }),
    addTab: vi.fn(),
    showTab: vi.fn(),
    openCloudWorkflow: vi.fn(async () => true),
    setSharedWorkflow: vi.fn(),
    frameWorkflow: vi.fn(),
  };
  return { tab, props };
}

/** Another participant's presence, delivered as the server relays it. */
function peer(local: Awareness) {
  const remote = new Awareness(new Y.Doc());
  remote.setLocalState({ user: { id: 'user-2', name: 'Grace', color: '#abcdef', sessionId: 'session-2' }, cursor: null, selection: { nodeIds: [] } });
  applyAwarenessUpdate(local, encodeAwarenessUpdate(remote, [remote.clientID]), 'remote');
  return { leave: () => removeAwarenessStates(local, [remote.clientID], 'remote') };
}

let detachAwareness: (() => void) | null = null;

beforeEach(() => {
  connection.state = connection.closed;
  connection.asked = [];
  store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
  store.set(collabRequestsAtom, []);
  store.set(authUserAtom, signedIn);
  store.set(showAuthDialogAtom, false);
  store.set(requestedWorkflowIdAtom, null);
  store.set(cloudConfigAtom, cloudEditor);
});

afterEach(() => {
  detachAwareness?.();
  detachAwareness = null;
  act(() => dismissCollab());
});

describe('the room of the open tab', () => {
  it('stays bound through a reconnect: an edit made meanwhile is in the room when the connection is back', () => {
    const { tab, props } = shell();
    const doc = new Y.Doc();
    render(<CollabLayer {...props} />);
    expect(connection.asked.at(-1)).toBe('wf');
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    // The empty room took the tab's workflow.
    expect([...doc.getMap('nodes').keys()]).toEqual(['a']);
    expect(store.get(collabRoomIdAtom)).toBe('wf');
    expect(store.get(collabConnectionAtom)).toMatchObject({ connected: true, synced: true, sessionId: 'session-me' });

    // The connection drops and the provider retries.
    act(() => report({ connected: false, connecting: true, reconnectAttempt: 1 }));
    expect(store.get(collabConnectionAtom)).toMatchObject({ connected: false, connecting: true, reconnectAttempt: 1 });
    // The edit is handed over as the shell hands it: made from the tab as drawn, which shows it afterwards.
    const edited = [node('a'), node('b')];
    act(() => collabRoom.current?.onNodesChanged(edited));
    tab.current = { ...tab.current, nodes: edited };
    expect([...doc.getMap('nodes').keys()].sort()).toEqual(['a', 'b']);

    act(() => report({ connected: true, connecting: false, reconnectAttempt: 0 }));
    // Nothing put the room's older content back into the tab.
    expect(props.applyRemoteTab).not.toHaveBeenCalled();
    expect(tab.current.nodes.map(item => item.id)).toEqual(['a', 'b']);
    expect([...doc.getMap('nodes').keys()].sort()).toEqual(['a', 'b']);
  });

  it('takes edits only while a room is open, and none after the session is left', () => {
    const { props } = shell();
    const doc = new Y.Doc();
    render(<CollabLayer {...props} />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    expect(collabRoom.current).not.toBeNull();

    act(() => store.set(collabSessionAtom, IDLE_COLLAB_SESSION));
    expect(connection.asked.at(-1)).toBeNull();
    expect(collabRoom.current).toBeNull();
    expect(store.get(collabRoomIdAtom)).toBeNull();
  });

  it('counts an edit written into a room whose tab comes back on screen as unsent until the room has carried it', () => {
    const { tab, props } = shell();
    const other: Workflow = { ...tab.current, id: 'other', name: 'Other', nodes: [node('o')] };
    const tabs = () => ({ workflows: [tab.current, other], activeIndex: 0, unsaved: new Set<string>() });
    const bothIds = ['wf', 'other'].join('\n');
    const doc = new Y.Doc();
    const view = render(<CollabLayer {...props} getTabs={tabs} openWorkflowIds={bothIds} />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    const docs = connection.docs as RoomDocs;
    expect(docs.get('wf')?.sync?.bound).toBe(true);
    // A cloud room confirms nothing; the most it says is that its content
    // arrived after the last thing written here and it has spoken since.
    roomCarried(docs, 'wf');
    act(() => docs.rememberAll());
    expect(docs.matchedContent('wf')).toBeDefined();

    // Another tab on screen: its room connects, and the first tab is renamed from the tab strip meanwhile.
    view.rerender(<CollabLayer {...props} getTabs={tabs} openWorkflowIds={bothIds} workflowId="other" workflowName="Other" />);
    act(() => report({ room: { doc: new Y.Doc(), workflowId: 'other' }, connected: true, synced: true }));
    tab.current = { ...tab.current, name: 'Renamed away' };

    // Back on the first tab: the connection the editor reports is still the
    // other room's; the rename goes into the document, not yet to the room.
    view.rerender(<CollabLayer {...props} getTabs={tabs} openWorkflowIds={bothIds} workflowName="Renamed away" />);
    expect(doc.getMap('meta').get('name')).toBe('Renamed away');
    act(() => docs.rememberAll());
    expect(docs.matchedContent('wf')).toBeUndefined();

    // Its own connection is back. That alone says nothing about the rename; the room's next word does.
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    act(() => docs.rememberAll());
    expect(docs.matchedContent('wf')).toBeUndefined();
    roomCarried(docs, 'wf');
    act(() => docs.rememberAll());
    expect(docs.matchedContent('wf')).toBeDefined();
  });

  it("ends this person's session when the host ends it, and leaves the tab as it is", () => {
    const { tab, props } = shell();
    const doc = new Y.Doc();
    render(<CollabLayer {...props} />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    const before = tab.current;
    act(() => report({ connected: false, endedByHost: true }));
    expect(store.get(collabSessionAtom)).toEqual({ ...IDLE_COLLAB_SESSION, endedByHost: true });
    expect(collabRoom.current).toBeNull();
    expect(tab.current).toBe(before);
  });

  it('waits for a join that is still bringing its workflow on screen', () => {
    const { props } = shell();
    store.set(requestedWorkflowIdAtom, 'wf-other');
    render(<CollabLayer {...props} />);
    expect(connection.asked.at(-1)).toBeNull();
    act(() => store.set(requestedWorkflowIdAtom, 'wf'));
    expect(connection.asked.at(-1)).toBe('wf');
  });
});

describe('an empty room with someone in it that goes out of sight', () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => {
    for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null);
    vi.useRealTimers();
    workflowDocuments.reset();
  });
  const pass = (milliseconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); });

  /** A team member's tab with a saved workflow, beside another tab, and its empty room with a colleague in it. */
  function joins() {
    const { tab, props } = shell();
    workflowDocuments.markSaved('wf', workflowSaveKey(tab.current), '2026-11-27T09:00:00.000Z');
    const other: Workflow = { ...tab.current, id: 'other', name: 'Other', nodes: [] };
    const tabs = { getTabs: () => ({ workflows: [tab.current, other], activeIndex: 0, unsaved: new Set<string>() }), openWorkflowIds: 'wf\nother' };
    const doc = new Y.Doc();
    /** The room's connection opens: who is there comes before its content. */
    const connects = () => {
      const awareness = new Awareness(doc);
      detachAwareness = attachAwareness(awareness, { ...signedIn, sessionId: 'session-me' });
      act(() => { peer(awareness); });
      act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, connecting: false }));
      act(() => report({ synced: true }));
    };
    const view = render(<CollabLayer {...props} {...tabs} />);
    connects();
    return {
      doc, connects,
      /** The connection closes, and with it goes what was known of the people. */
      goesAway: () => {
        act(() => report({ connected: false, connecting: true, synced: false }));
        act(() => { detachAwareness?.(); detachAwareness = null; });
      },
      show: (id: 'wf' | 'other') => {
        // A room is reported for the workflow on screen only, and none in the render in which that changes.
        connection.state = { ...(connection.state as CollabRoomState), room: null };
        view.rerender(<CollabLayer {...props} {...tabs} workflowId={id} workflowName={id === 'wf' ? 'Shared' : 'Other'} />);
      },
    };
  }

  it('is not filled by a tab whose question was put off when that tab comes back on screen: the room is met anew', async () => {
    const { doc, connects, goesAway, show } = joins();
    await pass(EMPTY_ROOM_WAIT_MS);
    expect(getDialogSnapshot()).toHaveLength(1);
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, null); });
    show('other');
    goesAway();
    show('wf');
    await pass(EMPTY_ROOM_WAIT_MS);
    expect([...doc.getMap('nodes').keys()]).toEqual([]);
    expect(getDialogSnapshot()).toEqual([]);

    connects();
    await pass(EMPTY_ROOM_WAIT_MS);
    expect(getDialogSnapshot()).toHaveLength(1);
    expect([...doc.getMap('nodes').keys()]).toEqual([]);
  });

  it('is not decided about while its connection is down, however long that takes', async () => {
    const { doc, connects, goesAway } = joins();
    await pass(1000);
    goesAway();
    await pass(3 * EMPTY_ROOM_WAIT_MS);
    expect([...doc.getMap('nodes').keys()]).toEqual([]);
    expect(getDialogSnapshot()).toEqual([]);
    connects();
    await pass(EMPTY_ROOM_WAIT_MS);
    expect(getDialogSnapshot()).toHaveLength(1);
  });
});

describe('the name of a shared cloud workflow', () => {
  afterEach(() => workflowDocuments.reset());

  // Another participant renamed the workflow and has not saved yet; this one
  // joins with the tab of the row as it was saved before the rename.
  function joinAfterAnUnsavedRename(synced: boolean) {
    const { tab, props } = shell();
    tab.current = { ...tab.current, name: 'Old name' };
    workflowDocuments.markSaved('wf', workflowSaveKey(tab.current), '2026-11-27T09:00:00.000Z');
    const doc = new Y.Doc();
    workflowToDoc({ ...tab.current, name: 'New name' }, doc);
    writeRoomStamp(doc, { revision: '2026-11-27T09:00:00.000Z', content: roomContentId(tab.current) });
    const awareness = new Awareness(doc);
    detachAwareness = attachAwareness(awareness, { ...signedIn, sessionId: 'session-me' });
    act(() => { peer(awareness); });
    // Every name this editor writes into the room.
    const written: unknown[] = [];
    doc.getMap('meta').observe(event => {
      if (event.transaction.origin === 'local' && event.changes.keys.has('name')) written.push(doc.getMap('meta').get('name'));
    });
    const view = render(<CollabLayer {...props} workflowName="Old name" />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced }));
    if (!synced) act(() => report({ synced: true }));
    // The shell draws the name the tab took.
    view.rerender(<CollabLayer {...props} workflowName={tab.current.name} />);
    return { tab, doc, written };
  }

  it('takes a rename made here to the room', () => {
    const { props } = shell();
    const doc = new Y.Doc();
    const view = render(<CollabLayer {...props} />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    expect(doc.getMap('meta').get('name')).toBe('Shared');
    view.rerender(<CollabLayer {...props} workflowName="Renamed here" />);
    expect(doc.getMap('meta').get('name')).toBe('Renamed here');
  });

  it.each([['already there when the room opens', true], ['arriving after the room opens', false]])(
    'is not set back by a joiner whose tab was loaded before another participant renamed it (content %s)',
    (_case, synced) => {
      const { tab, doc, written } = joinAfterAnUnsavedRename(synced as boolean);
      expect(doc.getMap('meta').get('name')).toBe('New name');
      expect(tab.current.name).toBe('New name');
      expect(written).toEqual([]);
    },
  );
});

describe('whether this person may only view the session', () => {
  const invitedAs = (invited: { member: boolean; role: 'viewer' | 'editor' }) => ({
    ...invited, workflowId: 'wf', identity: { name: 'Ada', kind: 'guest' as const }, room: null, roomToken: null, roomHost: null,
    roomExpiresAt: null, renewalToken: null, rowRevision: null, name: 'Ada',
  });
  /** The open room's answers with the shared tab on screen and with a tab of the person's own. */
  function answers() {
    const { tab, props } = shell();
    const own: Workflow = { ...tab.current, id: 'own', name: 'Own' };
    const tabs = () => ({ workflows: [tab.current, own], activeIndex: 0, unsaved: new Set<string>() });
    const both = { ...props, getTabs: tabs, openWorkflowIds: 'wf\nown' };
    const now = () => ({ canWrite: collabRoom.current?.canWrite(), viewer: collabRoom.current?.viewerOfSession() });
    const view = render(<CollabLayer {...both} />);
    const shared = now();
    view.rerender(<CollabLayer {...both} workflowId="own" workflowName="Own" />);
    const beside = now();
    view.unmount();
    return { shared, beside };
  }
  afterEach(() => {
    transport.COLLAB_TRANSPORT = 'cloud';
    page.link = null;
    store.set(cloudInviteSessionAtom, null);
  });

  it.each([
    ['a viewer', { workflowId: 'wf', role: 'viewer' }, true],
    ['somebody whose role is not known', { workflowId: 'wf', role: '' }, true],
    ['an editor', { workflowId: 'wf', role: 'editor' }, false],
    ['the host', null, false],
  ])('on the app\'s backend, %s: the same on the shared tab and on their own', (_who, joined, viewer) => {
    transport.COLLAB_TRANSPORT = 'local';
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', joined });
    expect(answers()).toEqual({ shared: { canWrite: !viewer, viewer }, beside: { canWrite: true, viewer } });
  });

  it('on the app\'s backend, a guest viewer who made a link for a workflow of their own is no viewer there, and still one in the room they joined', () => {
    transport.COLLAB_TRANSPORT = 'local';
    const joined = { workflowId: 'wf', role: 'viewer' };
    store.set(collabSessionAtom, {
      ...IDLE_COLLAB_SESSION, status: 'active', joined, invite: { workflowId: 'own', inviteToken: 'inv' }, shared: ['own'],
    });
    expect(answers()).toEqual({ shared: { canWrite: false, viewer: true }, beside: { canWrite: true, viewer: false } });
    // The invitation they came with says nothing of the kind about the room it is for.
    store.set(collabSessionAtom, {
      ...IDLE_COLLAB_SESSION, status: 'active', joined, invite: { workflowId: 'wf', inviteToken: 'inv' }, shared: [],
    });
    expect(answers()).toEqual({ shared: { canWrite: false, viewer: true }, beside: { canWrite: true, viewer: true } });
  });

  it('on the app\'s backend, a guest viewer who made links for two workflows of their own may write in the first of them', () => {
    transport.COLLAB_TRANSPORT = 'local';
    // The last link was for another workflow; the one on screen was the first.
    store.set(collabSessionAtom, {
      ...IDLE_COLLAB_SESSION, status: 'active', joined: { workflowId: 'wf', role: 'viewer' },
      invite: { workflowId: 'later', inviteToken: 'inv-later' }, shared: ['own', 'later'],
    });

    expect(answers()).toEqual({ shared: { canWrite: false, viewer: true }, beside: { canWrite: true, viewer: false } });
  });

  it.each([
    ['a guest viewer', { member: false, role: 'viewer' as const }, true],
    ['a guest editor', { member: false, role: 'editor' as const }, false],
    ['a team member whose link says viewer', { member: true, role: 'viewer' as const }, false],
    ['nobody\'s guest', null, false],
  ])('in a cloud room, %s', (_who, invited, viewer) => {
    store.set(cloudInviteSessionAtom, invited && invitedAs(invited));
    // Redeeming a guest's link says so in the session as well.
    const joined = invited && !invited.member ? { workflowId: 'wf', role: invited.role } : null;
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', joined });
    expect(answers()).toEqual({ shared: { canWrite: !viewer, viewer }, beside: { canWrite: true, viewer } });
  });

  it('a guest viewer who shares a workflow of their own without leaving is no viewer there, and still one of the workflow they were invited to', async () => {
    store.set(cloudInviteSessionAtom, invitedAs({ member: false, role: 'viewer' }));
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', joined: { workflowId: 'wf', role: 'viewer' } });
    invitations.createCloudInvite.mockResolvedValue({ link: 'https://cloud.example/s/own' });
    const { tab, props } = shell();
    const own: Workflow = { ...tab.current, id: 'own', name: 'Own' };
    const both = {
      ...props, getTabs: () => ({ workflows: [tab.current, own], activeIndex: 1, unsaved: new Set<string>() }), openWorkflowIds: 'wf\nown',
    };
    const now = () => ({ canWrite: collabRoom.current?.canWrite(), viewer: collabRoom.current?.viewerOfSession() });
    const view = render(<CollabLayer {...both} workflowId="own" workflowName="Own" />);
    expect(now()).toEqual({ canWrite: true, viewer: true });
    act(() => requestCollab({ type: 'create' }));
    await waitFor(() => expect(store.get(collabSessionAtom).cloudLink?.workflowId).toBe('own'));
    expect(now()).toEqual({ canWrite: true, viewer: false });
    view.rerender(<CollabLayer {...both} />);
    expect(now()).toEqual({ canWrite: false, viewer: true });
    view.unmount();
  });

  it('a guest viewer who left and shares a workflow of their own is no viewer there, and still one of the workflow they were invited to', async () => {
    store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
    page.link = { workflowId: 'wf', inviteToken: 'tok' };
    const { tab, props } = shell();
    const own: Workflow = { ...tab.current, id: 'own', name: 'Own' };
    const both = {
      ...props, getTabs: () => ({ workflows: [tab.current, own], activeIndex: 0, unsaved: new Set<string>() }), openWorkflowIds: 'wf\nown',
    };
    invitations.joinCloudInvite.mockResolvedValue({
      session: invitedAs({ member: false, role: 'viewer' }), workflow: { id: 'wf', name: 'Shared', definition: tab.current },
    });
    invitations.createCloudInvite.mockResolvedValue({ link: 'https://cloud.example/s/own' });
    const now = () => ({ canWrite: collabRoom.current?.canWrite(), viewer: collabRoom.current?.viewerOfSession() });
    const view = render(<CollabLayer {...both} />);
    await waitFor(() => expect(store.get(collabSessionAtom).status).toBe('active'));
    expect(now()).toEqual({ canWrite: false, viewer: true });
    expect(store.get(collabSessionAtom).joined).toEqual({ workflowId: 'wf', role: 'viewer' });

    act(() => requestCollab({ type: 'leave' }));
    await waitFor(() => expect(store.get(collabSessionAtom).status).toBe('idle'));
    view.rerender(<CollabLayer {...both} workflowId="own" workflowName="Own" />);
    act(() => requestCollab({ type: 'create' }));
    await waitFor(() => expect(store.get(collabSessionAtom).cloudLink?.workflowId).toBe('own'));
    expect(now()).toEqual({ canWrite: true, viewer: false });
    // The room they were invited to refuses their writes in this session too.
    view.rerender(<CollabLayer {...both} />);
    expect(now()).toEqual({ canWrite: false, viewer: true });
    view.unmount();
  });
});

describe('what the room of a bound tab says about its saves', () => {
  const SAVED = '2026-12-24T08:00:00.000Z';
  const taken = vi.fn();
  let stop = () => undefined as void;
  beforeEach(() => {
    workflowDocuments.reset();
    taken.mockReset();
    stop = workflowDocuments.onRoomTaken(taken);
  });
  afterEach(() => stop());

  /** A team member's tab is bound to its room; a colleague's bound tab then stamps the room with a save. */
  function stampedByAColleague() {
    const { props } = shell();
    const doc = new Y.Doc();
    render(<CollabLayer {...props} />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    expect((connection.docs as RoomDocs).get('wf')?.sync?.bound).toBe(true);
    expect(workflowDocuments.roomStamp('wf')).toBeNull();
    act(() => doc.transact(() => doc.getMap('meta').set('saved', { revision: SAVED, content: 'what they saved' }), 'remote'));
    return doc;
  }

  it('hands on a stamp another client writes while the tab is bound', () => {
    const doc = stampedByAColleague();
    expect(workflowDocuments.roomStamp('wf')).toEqual({ revision: SAVED });
    expect(taken.mock.calls).toEqual([['wf', SAVED]]);
    // Another key of the same map is no news about a save.
    act(() => doc.transact(() => doc.getMap('meta').set('name', 'Renamed'), 'remote'));
    expect(taken).toHaveBeenCalledTimes(1);
  });

  it('says it once more when the connection of a bound tab closed and the room\'s content has arrived again', () => {
    stampedByAColleague();
    taken.mockClear();
    act(() => report({ connected: false, synced: false }));
    expect(taken).not.toHaveBeenCalled();
    act(() => report({ connected: true, synced: true }));
    expect(taken.mock.calls).toEqual([['wf', SAVED]]);
    expect(workflowDocuments.roomStamp('wf')).toEqual({ revision: SAVED });
  });
});

describe('what the save queue is told about a live cloud room', () => {
  function liveRoom() {
    const { props } = shell();
    const doc = new Y.Doc();
    const awareness = new Awareness(doc);
    detachAwareness = attachAwareness(awareness, { ...signedIn, sessionId: 'session-me' });
    const view = render(<CollabLayer {...props} />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    return { props, awareness, view };
  }
  const told = (props: CollabLayerProps) => vi.mocked(props.setSharedWorkflow).mock.calls.at(-1)?.[0];

  it('names the workflow while someone else is in the connected room, and nothing while alone', () => {
    const { props, awareness } = liveRoom();
    expect(told(props)).toBeNull();
    expect(collabRoom.current?.othersPresent()).toBe(false);
    let other!: ReturnType<typeof peer>;
    act(() => { other = peer(awareness); });
    expect(told(props)).toBe('wf');
    expect(collabRoom.current?.othersPresent()).toBe(true);
    act(() => other.leave());
    expect(told(props)).toBeNull();
    expect(collabRoom.current?.othersPresent()).toBe(false);
  });

  it('names nothing while the room is disconnected, and again the workflow when it is back', () => {
    const { props, awareness } = liveRoom();
    act(() => { peer(awareness); });
    expect(told(props)).toBe('wf');
    act(() => report({ connected: false, connecting: true }));
    expect(told(props)).toBeNull();
    act(() => report({ connected: true, connecting: false }));
    expect(told(props)).toBe('wf');
  });

  it('names nothing once the session ends or the unit goes away', () => {
    const { props, awareness, view } = liveRoom();
    act(() => { peer(awareness); });
    expect(told(props)).toBe('wf');
    act(() => store.set(collabSessionAtom, IDLE_COLLAB_SESSION));
    expect(told(props)).toBeNull();

    // The next session opens the room with a document of its own, and names it once the tab is bound to that.
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' }));
    expect(told(props)).toBeNull();
    const next = workflowToDoc(props.getTabs().workflows[0], new Y.Doc());
    act(() => report({ room: { doc: next, workflowId: 'wf' } }));
    expect(told(props)).toBe('wf');
    view.unmount();
    expect(told(props)).toBeNull();
  });

  it('does not name a workflow that comes back on screen before its own room is connected', () => {
    const { props } = shell();
    const both = ['wf', 'other'].join('\n');
    const doc = workflowToDoc(props.getTabs().workflows[0], new Y.Doc());
    const awareness = new Awareness(doc);
    detachAwareness = attachAwareness(awareness, { ...signedIn, sessionId: 'session-me' });
    act(() => { peer(awareness); });
    const view = render(<CollabLayer {...props} openWorkflowIds={both} />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    expect(told(props)).toBe('wf');
    // Another tab comes on screen.
    const room = (connection.state as CollabRoomState).room;
    connection.state = { ...(connection.state as CollabRoomState), room: null };
    view.rerender(<CollabLayer {...props} openWorkflowIds={both} workflowId="other" workflowName="Other" />);
    expect(told(props)).toBeNull();

    // Back again: useCollab still reports the connection of the room before, with no room of this workflow's yet.
    vi.mocked(props.setSharedWorkflow).mockClear();
    view.rerender(<CollabLayer {...props} openWorkflowIds={both} />);
    expect((connection.docs as RoomDocs).get('wf')?.sync?.bound).toBe(true);
    expect(vi.mocked(props.setSharedWorkflow).mock.calls.every(([id]) => id === null)).toBe(true);
    act(() => report({ room }));
    expect(told(props)).toBe('wf');
  });

  it('names nothing before the tab is bound to the room, however long the room\'s content takes', () => {
    const { props } = shell();
    const doc = new Y.Doc();
    const awareness = new Awareness(doc);
    detachAwareness = attachAwareness(awareness, { ...signedIn, sessionId: 'session-me' });
    act(() => { peer(awareness); });
    render(<CollabLayer {...props} />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true }));
    expect(collabRoom.current?.othersPresent()).toBe(true);
    expect(told(props)).toBeNull();

    // The room holds what the tab holds.
    workflowToDoc(props.getTabs().workflows[0], doc);
    act(() => report({ synced: true }));
    expect(told(props)).toBe('wf');
  });

  it('names nothing while the tab\'s first sync waits for an answer, also once the person put the question off, and the workflow once it is answered', async () => {
    const { tab, props } = shell();
    workflowDocuments.markSaved('wf', workflowSaveKey(tab.current), '2026-11-27T09:00:00.000Z');
    // A room without a stamp that holds something else, and someone in it: the person is asked.
    const doc = new Y.Doc();
    workflowToDoc({ ...tab.current, nodes: [node('older')] }, doc);
    const awareness = new Awareness(doc);
    detachAwareness = attachAwareness(awareness, { ...signedIn, sessionId: 'session-me' });
    act(() => { peer(awareness); });
    render(<CollabLayer {...props} />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    // Until the answer the tab is beside the room: it never was in it, so
    // what is saved from the room is not the tab's, before the question or after.
    expect(store.get(collabUnansweredAtom)).toEqual(['wf']);
    expect(vi.mocked(props.setSharedWorkflow).mock.calls.map(([id]) => id)).not.toContain('wf');

    // Closed without an answer: the tab goes on beside the room.
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, null); });
    expect(store.get(collabUnansweredAtom)).toEqual(['wf']);
    expect(told(props)).toBeNull();
    expect([...doc.getMap('nodes').keys()]).toEqual(['older']);

    act(() => collabRoom.current?.askAgain());
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, 'mine'); });
    expect(store.get(collabUnansweredAtom)).toEqual([]);
    expect(told(props)).toBe('wf');
    expect([...doc.getMap('nodes').keys()]).toEqual(['a']);
    workflowDocuments.reset();
  });

  it('never names a room of the app\'s own backend, whose tabs are not cloud rows', () => {
    store.set(cloudConfigAtom, { editorMode: false, user: null } as unknown as CloudConfig);
    const { props, awareness } = liveRoom();
    act(() => { peer(awareness); });
    expect(vi.mocked(props.setSharedWorkflow).mock.calls.every(([id]) => id === null)).toBe(true);
  });
});

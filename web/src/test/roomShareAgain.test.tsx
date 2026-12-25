// A host shares a workflow again on the app's own backend while nobody is in
// its room: what guests did there since the host left is never replaced
// without a question, however the session before ended. And no question is
// asked when the room is as the host's tab left it.

import { act, render, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { RoomDocs } from '../collab/roomDocs';
import { RoomSync } from '../collab/roomSync';
import type { RoomQuestion } from '../collab/firstSync';
import { workflowDocuments } from '../features/workflow/documents';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import { collabRequestsAtom, collabRoom, collabSessionAtom, dismissCollab, IDLE_COLLAB_SESSION } from '../state/collabSession';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import type { Workflow } from '../types';
import { EditorWithRoom, type Editor } from './helpers/editorWithRoom';
import { reportConnection, resetConnection, sessionDocs } from './helpers/roomConnection';
import {
  arrived, node, roomAnswers, roomHost, roomNodes, roomOf, syncFrom, syncTo, tabNodes, workflow, type TabRef,
} from './helpers/roomHost';
import '../i18n';

vi.mock('../collab/config', () => ({ COLLAB_TRANSPORT: 'local', CLOUD_COLLAB_HOST: 'rooms.example', ROOM_PROTOCOL: 2 }));
vi.mock('../collab/useCollab', async () => ({ useCollab: (await import('./helpers/roomConnection')).useRoomConnection }));
vi.mock('../hooks/collab/useCollabPolling', () => ({ useCollabPolling: () => undefined }));
// The backend says that nobody is in any of its rooms: the host is alone.
vi.mock('../api/client', () => ({
  ApiError: class extends Error {},
  apiPost: vi.fn(async () => ({})), apiGet: vi.fn(async () => ({ users: [] })), apiDelete: vi.fn(async () => ({})),
}));
vi.mock('../hooks/collab/useAuth', () => ({
  useAuth: () => ({
    authUser: { id: 'user-1', name: 'Ada', color: '#123456' }, authReady: true, showAuthDialog: false,
    setShowAuthDialog: () => undefined, handleAuthLogin: () => undefined, handleAuthClose: () => undefined,
  }),
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../settings/store', () => ({ useSettingsReady: () => true, getSetting: () => false, setSetting: () => undefined }));

const store = getDefaultStore();
const sharing = () => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
const QUESTION = 'Two versions of this workflow';

beforeEach(() => {
  localStorage.clear();
  workflowDocuments.reset();
  resetConnection();
  sharing();
  store.set(collabRequestsAtom, []);
  store.set(authUserAtom, { id: 'user-1', name: 'Ada', color: '#123456' });
  store.set(cloudConfigAtom, { editorMode: false, user: null } as unknown as CloudConfig);
  store.set(showAuthDialogAtom, false);
  store.set(requestedWorkflowIdAtom, null);
});
afterEach(() => {
  act(() => dismissCollab());
  store.set(cloudConfigAtom, null);
  for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null);
});

/** A guest in the room puts a node into it. */
function guestAdds(server: Y.Doc, id = 'guest') {
  const guest = arrived(server);
  guest.getMap('nodes').set(id, { id, type: 'fastqc', position: [0, 0], params: {} });
  syncTo(guest, server);
}

const ids = (nodes: Array<[string, unknown]>) => nodes.map(([id]) => id);

describe('a host who shares a workflow again, alone in its room', () => {
  const shared = () => workflow('wf', 'Shared', [node('a')]);

  /** The editor as it starts from what this browser stored. */
  function startEditor() {
    const api: { current: Editor | null } = { current: null };
    const view = render(<EditorWithRoom api={api} />);
    return { api: api as { current: Editor }, view };
  }
  /** The connection to the room of the workflow on screen opens and brings its content. */
  function openRoom(server: Y.Doc): Y.Doc {
    const { doc } = sessionDocs().entry('wf', () => new Y.Doc());
    act(() => reportConnection({ room: { doc, workflowId: 'wf' }, connected: true }));
    syncFrom(server, doc);
    act(() => reportConnection({ synced: true }));
    return doc;
  }
  const bound = () => waitFor(() => expect(sessionDocs().get('wf')?.sync?.bound).toBe(true));

  /** The host's two tabs, the first one in its room, which holds the same. */
  async function firstSession(server: Y.Doc) {
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify({
      workflows: [shared(), workflow('other', 'Other', [node('o')])], activeIndex: 0,
    }));
    const editor = startEditor();
    const doc = openRoom(server);
    await bound();
    return { ...editor, doc };
  }
  /** An edit on the canvas: into the tab and, while it is bound, into the room's document. */
  function addNode(api: { current: Editor }, id: string) {
    const nodes = [...api.current.workflows[0].nodes, node(id)];
    act(() => {
      collabRoom.current?.onNodesChanged(nodes);
      api.current.editWorkflow(0, { nodes });
    });
  }
  /** Another tab comes on screen, and the session ends there. */
  function endOnTheOtherTab(api: { current: Editor }) {
    act(() => {
      reportConnection({ room: null, connected: false, synced: false });
      api.current.setActiveIndex(1);
    });
    act(() => { store.set(collabSessionAtom, IDLE_COLLAB_SESSION); });
  }
  function shareAgain(api: { current: Editor }, server: Y.Doc): Y.Doc {
    act(() => api.current.setActiveIndex(0));
    act(() => { sharing(); });
    return openRoom(server);
  }
  /** What the person was asked, once there has been time to ask; the tab's and the room's nodes. */
  async function outcome(api: { current: Editor }, doc: Y.Doc, server: Y.Doc) {
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 50)); });
    syncTo(doc, server);
    return {
      asked: getDialogSnapshot().map(dialog => dialog.title),
      tab: ids(tabNodes(api.current.workflows[0])),
      room: ids(roomNodes(server)),
      bound: sessionDocs().get('wf')!.sync!.bound,
    };
  }

  it('is asked when a guest added something after a tab switch that left the last edit unconfirmed', async () => {
    const server = roomOf(shared());
    const { api, view, doc } = await firstSession(server);
    addNode(api, 'mine');
    // The room has the edit; its answer had no time to come.
    syncTo(doc, server);
    endOnTheOtherTab(api);
    guestAdds(server);

    const again = shareAgain(api, server);
    expect(await outcome(api, again, server)).toEqual({ asked: [QUESTION], tab: ['a', 'mine'], room: ['a', 'guest', 'mine'], bound: false });
    view.unmount();
  });

  it('is asked in the same case after the page was closed', async () => {
    const server = roomOf(shared());
    const { api, view, doc } = await firstSession(server);
    addNode(api, 'mine');
    syncTo(doc, server);
    await waitFor(() => expect(localStorage.getItem('bionodulo.local.workflows')).toContain('"mine"'), { timeout: 5000 });
    act(() => { window.dispatchEvent(new Event('pagehide')); });
    view.unmount();
    act(() => dismissCollab());
    workflowDocuments.reset();
    resetConnection();
    guestAdds(server);

    act(() => { sharing(); });
    const next = startEditor();
    const again = openRoom(server);
    expect(await outcome(next.api, again, server)).toEqual({ asked: [QUESTION], tab: ['a', 'mine'], room: ['a', 'guest', 'mine'], bound: false });
    next.view.unmount();
  }, 20000);

  it('is not asked when nobody changed the room since, and it takes what the host did meanwhile', async () => {
    const server = roomOf(shared());
    const { api, view, doc } = await firstSession(server);
    addNode(api, 'mine');
    syncTo(doc, server);
    endOnTheOtherTab(api);
    act(() => api.current.setActiveIndex(0));
    addNode(api, 'later');

    const again = shareAgain(api, server);
    expect(await outcome(api, again, server)).toEqual({ asked: [], tab: ['a', 'later', 'mine'], room: ['a', 'later', 'mine'], bound: true });
    view.unmount();
  });

  it('is not asked when the room did get the last edit and nobody added anything', async () => {
    const server = roomOf(shared());
    const { api, view, doc } = await firstSession(server);
    addNode(api, 'mine');
    syncTo(doc, server);
    endOnTheOtherTab(api);

    const again = shareAgain(api, server);
    expect(await outcome(api, again, server)).toEqual({ asked: [], tab: ['a', 'mine'], room: ['a', 'mine'], bound: true });
    view.unmount();
  });

  it('gets both changes combined when the room is seen to hold the unconfirmed edit and the tab is edited while it opens', async () => {
    const server = roomOf(shared());
    const { api, view, doc } = await firstSession(server);
    addNode(api, 'mine');
    syncTo(doc, server);
    endOnTheOtherTab(api);

    act(() => api.current.setActiveIndex(0));
    act(() => { sharing(); });
    const { doc: again } = sessionDocs().entry('wf', () => new Y.Doc());
    act(() => reportConnection({ room: { doc: again, workflowId: 'wf' }, connected: true }));
    addNode(api, 'typed');
    syncFrom(server, again);
    act(() => reportConnection({ synced: true }));
    expect(await outcome(api, again, server)).toEqual({ asked: [], tab: ['a', 'mine', 'typed'], room: ['a', 'mine', 'typed'], bound: true });
    view.unmount();
  });

  it.each([
    ['is asked when a guest added something since a confirmed end and the host edited the tab outside the session', true],
    ['is not asked after a confirmed end when only the host went on: the room takes the tab', false],
  ])('%s', async (_case, guestWasThere) => {
    const server = roomOf(shared());
    const { api, view, doc } = await firstSession(server);
    addNode(api, 'mine');
    syncTo(doc, server);
    roomAnswers(sessionDocs(), 'wf');
    endOnTheOtherTab(api);
    if (guestWasThere) guestAdds(server);
    act(() => api.current.setActiveIndex(0));
    addNode(api, 'offline');

    const again = shareAgain(api, server);
    expect(await outcome(api, again, server)).toEqual(guestWasThere
      ? { asked: [QUESTION], tab: ['a', 'mine', 'offline'], room: ['a', 'guest', 'mine'], bound: false }
      : { asked: [], tab: ['a', 'mine', 'offline'], room: ['a', 'mine', 'offline'], bound: true });
    view.unmount();
  });

  it('who takes the session\'s version is told nothing more: they chose it themselves', async () => {
    dismissAllNotifications();
    const server = roomOf(shared());
    const { api, view, doc } = await firstSession(server);
    addNode(api, 'mine');
    syncTo(doc, server);
    endOnTheOtherTab(api);
    guestAdds(server);
    const again = shareAgain(api, server);
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    act(() => api.current.updateWorkflow(0, { name: 'Shared, renamed' }));
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, 'theirs'); });

    expect(await outcome(api, again, server)).toEqual({ asked: [], tab: ['a', 'guest', 'mine'], room: ['a', 'guest', 'mine'], bound: true });
    expect(api.current.workflows.map(tab => tab.name)).toEqual(['Shared', 'Other', 'Shared, renamed (my copy)']);
    expect(getNotificationsSnapshot()).toEqual([]);
    view.unmount();
  });

  it('puts a workflow this browser never shared into an old room nobody is in, as before', async () => {
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ workflows: [shared()], activeIndex: 0 }));
    const { api, view } = startEditor();
    const server = roomOf(workflow('wf', 'Shared', [node('old')]));
    const doc = openRoom(server);
    expect(await outcome(api, doc, server)).toEqual({ asked: [], tab: ['a'], room: ['a'], bound: true });
    view.unmount();
  });
});

describe('what this browser remembers of a room', () => {
  const holding = (...nodes: string[]): Workflow => workflow('wf', 'Shared', nodes.map(id => node(id)));

  /** The documents of one window of this person, made from what the browser stores now. */
  function openWindow(owner = 'ada'): RoomDocs {
    const docs = new RoomDocs(true);
    docs.setOwner(owner);
    return docs;
  }
  /** The host's tab meets the room, alone. */
  async function join(docs: RoomDocs, server: Y.Doc, tab: TabRef, meanwhile?: { others: number; edit: () => void }) {
    const asked: RoomQuestion[] = [];
    const entry = docs.entry('wf', () => arrived(server));
    entry.sync = new RoomSync(entry.doc, 'wf', roomHost(tab, {
      matched: () => docs.matchedContent('wf'),
      leftUnconfirmed: () => docs.leftUnconfirmed('wf'),
      noteMatched: (content, confirmed) => docs.noteMatched('wf', content, confirmed),
      delivered: () => entry.delivery.settled,
      countOthers: () => meanwhile?.others ?? 0,
      ask: async question => { asked.push(question); return null; },
    }));
    // What is done while the room is on its way.
    entry.sync.start(false);
    meanwhile?.edit();
    entry.sync.markSynced();
    await Promise.resolve();
    syncTo(entry.doc, server);
    return { asked, room: ids(roomNodes(server)) };
  }

  it('is there also after the page was killed: what a guest added since is not replaced without a question', async () => {
    const server = roomOf(holding('a'));
    const tab: TabRef = { current: holding('a') };
    // No pagehide, no clean-up: this window is simply gone after the two were bound.
    expect(await join(openWindow(), server, tab)).toEqual({ asked: [], room: ['a'] });
    guestAdds(server);
    tab.current = holding('a', 'mine');

    expect(await join(openWindow(), server, tab)).toEqual({ asked: [{ kind: 'session', workflowName: 'Shared' }], room: ['a', 'guest'] });
  });

  it('counts as shared once the room is seen to hold what was left unconfirmed: a later edit is applied onto it, with others there too', async () => {
    const server = roomOf(holding('a', 'mine'));
    const docs = openWindow();
    const tab: TabRef = { current: holding('a', 'mine') };
    await join(docs, server, tab);
    docs.dropAll();
    docs.noteMatched('wf', docs.matchedContent('wf')!, false);

    const edit = () => { tab.current = holding('a', 'mine', 'typed'); };
    expect(await join(openWindow(), server, tab, { others: 1, edit })).toEqual({ asked: [], room: ['a', 'mine', 'typed'] });
  });

  it('is kept by a second window that was open all the time', async () => {
    const server = roomOf(holding('a'));
    const tab: TabRef = { current: holding('a') };
    const first = openWindow();
    const second = openWindow();
    await join(first, server, tab);
    first.dropAll();
    const content = first.matchedContent('wf');
    expect(content).toBeDefined();
    second.noteMatched('another', 'its content');

    expect(second.matchedContent('wf')).toBe(content);
    const third = openWindow();
    expect([third.matchedContent('wf'), third.matchedContent('another')]).toEqual([content, 'its content']);
    guestAdds(server);
    tab.current = holding('a', 'mine');
    expect(await join(third, server, tab)).toEqual({ asked: [{ kind: 'session', workflowName: 'Shared' }], room: ['a', 'guest'] });
  });

  it('is one of the two, what was agreed or what was left unconfirmed, for every window', () => {
    const one = openWindow();
    const two = openWindow();
    one.noteMatched('wf', 'agreed');
    two.noteMatched('wf', 'left', false);
    expect([one.matchedContent('wf'), one.leftUnconfirmed('wf')]).toEqual([undefined, 'left']);
    one.noteMatched('wf', 'agreed');
    expect([two.matchedContent('wf'), two.leftUnconfirmed('wf')]).toEqual(['agreed', undefined]);
  });

  it('is not shared with another person, whose window keeps what it noted itself', () => {
    const ada = openWindow('ada');
    ada.noteMatched('wf', 'content');
    const grace = openWindow('grace');
    grace.noteMatched('hers', 'left', false);
    expect(grace.matchedContent('wf')).toBeUndefined();
    expect(ada.matchedContent('wf')).toBe('content');
    expect(ada.leftUnconfirmed('hers')).toBeUndefined();
  });

  it('reads what an editor stored that knew no unconfirmed list, and keeps the newest 200 of each', () => {
    const key = 'bionodulo.collab.roomMatch.v1';
    localStorage.setItem(key, JSON.stringify({ owner: 'ada', matched: [['wf', 'content']] }));
    const docs = openWindow();
    expect([docs.matchedContent('wf'), docs.leftUnconfirmed('wf')]).toEqual(['content', undefined]);

    for (let count = 0; count < 201; count += 1) docs.noteMatched(`left-${count}`, 'content', false);
    const stored = JSON.parse(localStorage.getItem(key)!) as { matched: unknown[]; unconfirmed: Array<[string, string]> };
    expect(stored.matched).toEqual([['wf', 'content']]);
    expect(stored.unconfirmed).toHaveLength(200);
    expect(stored.unconfirmed[0][0]).toBe('left-1');
  });

  it('goes on in memory when the browser refuses to store it', () => {
    const docs = openWindow();
    // What is stored already is older than what this page knows from then on.
    docs.noteMatched('wf', 'agreed');
    const refuse = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('full'); });
    docs.noteMatched('wf', 'left', false);
    refuse.mockRestore();
    expect([docs.matchedContent('wf'), docs.leftUnconfirmed('wf')]).toEqual([undefined, 'left']);
  });
});

// What a tab and its collaboration room do with each other at the room's
// first sync, and that it happens once: a room never replaces newer work, a
// tab is never written into a room unseen, and where nothing says which side
// is newer the person is asked.

import { act, render, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { useSyncExternalStore } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { WorkflowYjsBridge } from '../collab/bridge';
import {
  decideFirstSync, mergeRoomContent, type FirstSyncFacts, type FirstSyncOutcome, type RoomAnswer, type RoomQuestion,
} from '../collab/firstSync';
import { RoomDocs } from '../collab/roomDocs';
import { RoomSync, rowBase } from '../collab/roomSync';
import type { CollabRoomState } from '../collab/useCollab';
import { docContentId, readRoomStamp, roomContentId, workflowToDoc } from '../collab/yjsDoc';
import { workflowDocuments } from '../features/workflow/documents';
import { normalizeWorkflow, workflowSaveKey } from '../features/workflow/openWorkflow';
import { foreignContent } from '../features/runs/foreignContent';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import {
  collabRequestsAtom, collabRoom, collabSessionAtom, dismissCollab, IDLE_COLLAB_SESSION,
} from '../state/collabSession';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { writeOpenWorkflows } from '../state/openWorkflows';
import type { Workflow, WorkflowNode } from '../types';
import { EditorWithRoom, type Editor } from './helpers/editorWithRoom';
import {
  arrived, node, roomAnswers, roomHost, roomNodes, roomOf, syncFrom, syncTo, tabNodes, workflow, type TabRef,
} from './helpers/roomHost';
import '../i18n';

const transport = vi.hoisted(() => ({ COLLAB_TRANSPORT: 'cloud' as 'local' | 'cloud', CLOUD_COLLAB_HOST: 'rooms.example', ROOM_PROTOCOL: 2 }));
vi.mock('../collab/config', () => transport);

// The room's connection, driven by the test: what useCollab reports. Like the
// real one it hands out the document the session keeps for a workflow.
const connection = vi.hoisted(() => {
  const closed = {
    room: null, localSessionId: 'session-me', connected: false, connecting: false, synced: false,
    offline: false, error: null, reconnectAttempt: 0,
  };
  return {
    closed, state: closed as unknown, listeners: new Set<() => void>(), asked: [] as Array<string | null>,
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
const backend = vi.hoisted(() => ({ presence: [] as Array<{ workflow_id: string; session_id: string }> }));
vi.mock('../api/client', () => ({
  ApiError: class extends Error {},
  apiPost: vi.fn(async () => ({})),
  apiGet: vi.fn(async (path: string) => (path === '/api/collab/presence' ? { users: backend.presence } : {})),
  apiDelete: vi.fn(async () => ({})),
}));
vi.mock('../hooks/collab/useAuth', () => ({
  useAuth: () => ({
    authUser: { id: 'user-1', name: 'Ada', color: '#123456' }, authReady: true, showAuthDialog: false,
    setShowAuthDialog: () => undefined, handleAuthLogin: () => undefined, handleAuthClose: () => undefined,
  }),
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../settings/store', () => ({ useSettingsReady: () => true, getSetting: () => false, setSetting: () => undefined }));

const website = vi.hoisted(() => ({
  createCloudWorkflow: vi.fn(), getCloudWorkflow: vi.fn(), listCloudWorkflows: vi.fn(), saveCloudWorkflow: vi.fn(),
}));
vi.mock('../api/website', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/website')>()), ...website,
}));

const R1 = '2026-11-23T09:00:00.000Z';
const R2 = '2026-11-24T09:00:00.000Z';
const R3 = '2026-11-25T09:00:00.000Z';

const facts = (over: Partial<FirstSyncFacts>): FirstSyncFacts => ({
  role: 'cloudMember', canWrite: true, others: 0, roomEmpty: false, waited: false, roomContent: 'room', tabContent: 'tab', roomChanged: false,
  tabBlank: false, tabChanged: false, hasBase: true, stamp: null, tabRevision: R2, ...over,
});

describe('the decision at first sync, one case per row', () => {
  const rows: Array<[string, Partial<FirstSyncFacts>, FirstSyncOutcome]> = [
    ['an empty room takes the tab', { roomEmpty: true }, 'push'],
    ['an empty room and an empty tab have nothing to exchange', { roomEmpty: true, tabBlank: true }, 'bind'],
    ['a viewer writes nothing into an empty room', { roomEmpty: true, canWrite: false }, 'bind'],
    ['equal content binds', { roomContent: 'same', tabContent: 'same' }, 'bind'],
    ['a viewer takes the room', { canWrite: false, tabChanged: true }, 'adopt'],
    ['a guest viewer of a cloud room takes it too', { role: 'cloudGuest', canWrite: false, tabChanged: true }, 'adopt'],
    ['a viewer on the app\'s backend whose tab holds changes of their own takes the room and keeps those as a copy',
      { role: 'localGuest', canWrite: false, tabChanged: true, hasBase: false }, 'adoptKeepMine'],
    ['such a viewer without changes of their own has nothing to keep', { role: 'localGuest', canWrite: false }, 'adopt'],
    ['such a viewer with an empty tab neither', { role: 'localGuest', canWrite: false, tabBlank: true, tabChanged: true }, 'adopt'],

    ['member: a room that is a saved revision older than the row takes the tab',
      { stamp: { revision: R1, content: 'room' } }, 'push'],
    ['member: the same with unsaved edits in the tab',
      { stamp: { revision: R1, content: 'room' }, tabChanged: true }, 'push'],
    ['member: a room at the row or newer is taken by a tab without work of its own',
      { stamp: { revision: R2, content: 'room' } }, 'adopt'],
    ['member: a room newer than the row is taken as well', { stamp: { revision: R3, content: 'other' } }, 'adopt'],
    ['member: a room at the row or newer and a tab with unsaved edits are merged',
      { stamp: { revision: R3, content: 'room' }, tabChanged: true }, 'merge'],
    ['member: unsaved room edits on an older revision, with others in the room: the person is asked',
      { stamp: { revision: R1, content: 'other' }, others: 2 }, 'askSession'],
    ['member: the same with unsaved edits in the tab: asked as well, not merged',
      { stamp: { revision: R1, content: 'other' }, others: 1, tabChanged: true }, 'askSession'],
    ['member: unsaved room edits on an older revision and nobody in the room: the person is asked',
      { stamp: { revision: R1, content: 'other' } }, 'askSaved'],
    ['member: a room without a stamp with others in it is not known to be newer: the person is asked', { others: 1 }, 'askSession'],
    ['member: a room without a stamp, others in it and a tab with unsaved edits: asked as well, not merged',
      { others: 1, tabChanged: true }, 'askSession'],
    ['member: a room without a stamp and nobody in it is abandoned, the row wins', {}, 'push'],
    ['member: an empty tab never replaces an abandoned room', { tabBlank: true }, 'adopt'],
    ['member: an emptied and saved workflow against an older saved room: the person is asked',
      { tabBlank: true, stamp: { revision: R1, content: 'room' } }, 'askSaved'],
    ['member: revisions are compared as instants, whatever their notation',
      { stamp: { revision: '2026-11-24T10:00:00+01:00', content: 'other' }, tabRevision: '2026-11-24T09:00:00Z' }, 'adopt'],

    ['guest of a cloud room: a live room is taken', { role: 'cloudGuest', others: 1 }, 'adopt'],
    ['guest of a cloud room: a room that is an older saved revision, with nobody in it, takes what the invitation handed over',
      { role: 'cloudGuest', stamp: { revision: R1, content: 'room' } }, 'push'],
    ['guest of a cloud room: a room with unsaved edits is taken, also with nobody in it',
      { role: 'cloudGuest', stamp: { revision: R1, content: 'other' } }, 'adopt'],
    ['guest of a cloud room: a room without a stamp is taken', { role: 'cloudGuest' }, 'adopt'],
    ['guest of a cloud room: edits typed before the room arrived are applied onto it',
      { role: 'cloudGuest', others: 1, tabChanged: true }, 'merge'],
    ['guest of a cloud room: a room saved at the revision the invitation named is the newer side',
      { role: 'cloudGuest', stamp: { revision: R2, content: 'other' } }, 'adopt'],
    ['guest of a cloud room: a room saved after it is too, and unsaved edits of the guest are applied onto it',
      { role: 'cloudGuest', stamp: { revision: R3, content: 'other' }, tabChanged: true }, 'merge'],
    ['guest of a cloud room: without a revision nothing shows the room to be older, so it is taken',
      { role: 'cloudGuest', tabRevision: undefined, stamp: { revision: R1, content: 'room' } }, 'adopt'],
    ['guest of a cloud room: an emptied room that was saved as it is, with a newer revision in hand, takes the tab',
      { role: 'cloudGuest', roomEmpty: true, roomContent: 'empty', stamp: { revision: R1, content: 'empty' } }, 'push'],
    ['guest of a cloud room: the same emptied room without a revision in hand is taken',
      { role: 'cloudGuest', roomEmpty: true, roomContent: 'empty', tabRevision: undefined, stamp: { revision: R1, content: 'empty' } },
      'adopt'],
    ['guest of a cloud room: an empty room nobody can name a save of is filled by the tab',
      { role: 'cloudGuest', roomEmpty: true, roomContent: 'empty', tabRevision: undefined, stamp: { revision: R1, content: 'unsaved' } },
      'push'],

    ['host: a tab changed outside the session replaces a room nobody is in',
      { role: 'localHost', tabChanged: true, hasBase: false }, 'push'],
    ['host: the same when the room holds something else than this tab left in it: the person is asked',
      { role: 'localHost', tabChanged: true, hasBase: false, roomChanged: true }, 'askSession'],
    ['host: a tab changed outside the session against a room with others in it: the person is asked',
      { role: 'localHost', tabChanged: true, hasBase: false, others: 1 }, 'askSession'],
    ['host: a tab that still holds what it last shared takes the room', { role: 'localHost', others: 1 }, 'adopt'],
    ['host: an empty tab takes the room', { role: 'localHost', tabBlank: true, tabChanged: true, hasBase: false }, 'adopt'],
    ['host: edits made since the room was opened are applied onto it', { role: 'localHost', tabChanged: true }, 'merge'],
    ['guest: a blank tab takes the room', { role: 'localGuest', tabBlank: true, others: 1 }, 'adopt'],
    ['guest: edits typed before the room arrived are applied onto it', { role: 'localGuest', tabChanged: true, others: 1 }, 'merge'],
    ['guest: a tab with work of unknown origin never replaces the room without a question',
      { role: 'localGuest', tabChanged: true, hasBase: false }, 'askSession'],
  ];
  it.each(rows)('%s', (_name, over, outcome) => {
    expect(decideFirstSync(facts(over))).toBe(outcome);
  });
});

describe('a room that outlived its last session (a team member)', () => {
  // Monday: a session left the room holding a(x=1) and z, saved as revision R1.
  const monday = workflow('wf', 'Shared', [node('a', { x: 1 }), node('z')]);
  // Tuesday, without a session: a changed, z deleted, b and c added; saved as R2.
  const tuesday = workflow('wf', 'Shared', [node('a', { x: 2 }), node('b'), node('c')]);
  const member = (tab: TabRef, over: Parameters<typeof roomHost>[1] = {}) => roomHost(tab, {
    role: () => 'cloudMember',
    savedBase: () => ({ content: tuesday, revision: R2, dirty: false }),
    ...over,
  });

  it('does not replace the newer tab: the room takes the tab, entry by entry', () => {
    const server = roomOf(monday, { revision: R1 });
    const tab: TabRef = { current: tuesday };
    const doc = arrived(server);
    const applyRemote = vi.fn();
    const sync = new RoomSync(doc, 'wf', member(tab, { applyRemote }));
    sync.start(true);

    expect(applyRemote).not.toHaveBeenCalled();
    expect(tabNodes(tab.current)).toEqual([['a', { x: 2 }], ['b', {}], ['c', {}]]);
    expect(roomNodes(doc)).toEqual([['a', { x: 2 }], ['b', {}], ['c', {}]]);
    expect(sync.bound).toBe(true);
    sync.stop();
  });

  it('does the same for a room without a stamp that nobody is in (written by an editor that sets none)', () => {
    const tab: TabRef = { current: tuesday };
    const doc = arrived(roomOf(monday));
    const sync = new RoomSync(doc, 'wf', member(tab));
    sync.start(true);

    expect(tabNodes(tab.current)).toEqual([['a', { x: 2 }], ['b', {}], ['c', {}]]);
    expect(roomNodes(doc)).toEqual([['a', { x: 2 }], ['b', {}], ['c', {}]]);
    sync.stop();
  });

  it('takes a room stamped at the tab\'s revision while others are in it, and that is no undo step', () => {
    const tab: TabRef = { current: tuesday };
    const doc = arrived(roomOf(monday, { revision: R2 }));
    const beforeReplace = vi.fn();
    const sync = new RoomSync(doc, 'wf', member(tab, { countOthers: () => 1, beforeReplace }));
    sync.start(true);

    expect(beforeReplace).not.toHaveBeenCalled();
    expect(tabNodes(tab.current)).toEqual([['a', { x: 1 }], ['z', {}]]);
    expect(roomNodes(doc)).toEqual([['a', { x: 1 }], ['z', {}]]);
    sync.stop();
  });

  it('writes only the entries that differ, so an entry both hold is not written again', () => {
    const server = roomOf(workflow('wf', 'Shared', [node('a', { x: 1 }), node('same')]), { revision: R1 });
    const tab: TabRef = { current: workflow('wf', 'Shared', [node('a', { x: 2 }), node('same')]) };
    const doc = arrived(server);
    const written: string[] = [];
    doc.getMap('nodes').observe(event => event.changes.keys.forEach((_change, key) => written.push(key)));
    const sync = new RoomSync(doc, 'wf', member(tab));
    sync.start(true);

    expect(written).toEqual(['a']);
    sync.stop();
  });
});

// A guest has no row, so nothing else ever stamps the room they filled, and no
// stamp at all means something else: a room without one that nobody is in
// counts as abandoned, and the next member's saved row replaces it unasked.
describe('what a guest\'s own content leaves in the room', () => {
  const handed = workflow('wf', 'Shared', [node('a')]);
  const typed = workflow('wf', 'Shared', [node('a'), node('typed')]);
  const guest = (tab: TabRef, over: Parameters<typeof roomHost>[1] = {}) => roomHost(tab, {
    role: () => 'cloudGuest',
    openedWith: () => handed,
    handedRevision: () => R2,
    ...over,
  });

  it('names the revision the invitation did, of the content it handed over', () => {
    const tab: TabRef = { current: typed };
    const doc = new Y.Doc();
    const sync = new RoomSync(doc, 'wf', guest(tab));
    sync.start(true);

    expect(sync.bound).toBe(true);
    expect(roomNodes(doc)).toEqual([['a', {}], ['typed', {}]]);
    // That revision plus what the guest typed since, which the content says.
    expect(readRoomStamp(doc)).toEqual({ revision: R2, content: roomContentId(handed) });
    sync.stop();
  });

  it('names no revision at all when the website named none', () => {
    const tab: TabRef = { current: handed };
    const doc = new Y.Doc();
    const sync = new RoomSync(doc, 'wf', guest(tab, { handedRevision: () => undefined }));
    sync.start(true);

    const stamp = readRoomStamp(doc);
    expect(stamp?.content).toBe('unsaved');
    expect(Date.parse(stamp!.revision)).toBe(0);
    sync.stop();
  });

  it('names no revision when a guest who came back keeps their own version', async () => {
    const tab: TabRef = { current: typed };
    const doc = arrived(roomOf(workflow('wf', 'Shared', [node('a'), node('theirs')]), { revision: R1 }));
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      role: () => 'cloudGuest',
      countOthers: () => 1,
      ask: async () => 'mine',
    }));
    sync.start(true);
    await act(async () => { await Promise.resolve(); });

    expect(sync.bound).toBe(true);
    expect(roomNodes(doc)).toEqual([['a', {}], ['typed', {}]]);
    expect(readRoomStamp(doc)?.content).toBe('unsaved');
    sync.stop();
  });
});

describe('a tab that waits for its room', () => {
  // The room: a was changed to x=2, d was deleted and the workflow renamed
  // after the row was last saved. The joiner's tab is the row: the older state.
  function staleJoiner(joinerClient: number) {
    const row = workflow('wf', 'Row name', [node('a', { x: 1 }), node('d')]);
    const server = roomOf(row, { revision: R1 });
    server.clientID = 1000;
    server.getMap('nodes').set('a', { ...(server.getMap('nodes').get('a') as object), params: { x: 2 } });
    server.getMap('nodes').delete('d');
    server.getMap('meta').set('name', 'Renamed in the room');
    const tab: TabRef = { current: row };
    const doc = new Y.Doc();
    doc.clientID = joinerClient;
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      role: () => 'cloudMember',
      countOthers: () => 1,
      savedBase: () => ({ content: row, revision: R1, dirty: tab.current !== row }),
    }));
    return { server, tab, doc, sync };
  }

  it.each([2000, 5])('writes nothing into the document however long the room takes (client id %i)', joinerClient => {
    vi.useFakeTimers();
    const { server, tab, doc, sync } = staleJoiner(joinerClient);
    sync.start(false);
    vi.advanceTimersByTime(60_000);
    // Nothing was written: there is nothing that could meet the room's content as a concurrent write.
    expect(Y.encodeStateAsUpdate(doc).byteLength).toBe(Y.encodeStateAsUpdate(new Y.Doc()).byteLength);
    expect(sync.bridge).toBeNull();

    // The socket is up at last: both directions, then the first sync.
    syncFrom(server, doc);
    syncTo(doc, server);
    sync.markSynced();
    syncTo(doc, server);

    expect(roomNodes(server)).toEqual([['a', { x: 2 }]]);
    expect(server.getMap('meta').get('name')).toBe('Renamed in the room');
    expect(tabNodes(tab.current)).toEqual([['a', { x: 2 }]]);
    expect(tab.current?.name).toBe('Renamed in the room');
    sync.stop();
    vi.useRealTimers();
  });

  it('keeps what the person did to the tab meanwhile and applies it onto the room', () => {
    const { server, tab, doc, sync } = staleJoiner(2000);
    sync.start(false);
    // Typed while the room was on its way: c added. Not saved yet.
    tab.current = { ...tab.current!, nodes: [...tab.current!.nodes, node('c')] };
    syncFrom(server, doc);
    sync.markSynced();

    // The room's changes and the person's own: a(x=2) and the deletion of d from the room, c from the tab.
    expect(tabNodes(tab.current)).toEqual([['a', { x: 2 }], ['c', {}]]);
    expect(roomNodes(doc)).toEqual([['a', { x: 2 }], ['c', {}]]);
    sync.stop();
  });

  it('is not asked again once it is bound: a later sync is a merge of edits', () => {
    const { server, tab, doc, sync } = staleJoiner(2000);
    const applied = vi.fn();
    sync.start(false);
    syncFrom(server, doc);
    sync.markSynced();
    const bridge = sync.bridge;
    tab.current = { ...tab.current!, nodes: [...tab.current!.nodes, node('mine')] };
    bridge!.onNodesChanged(tab.current.nodes);
    // The connection dropped and is back: the room's content arrives again.
    doc.getMap('nodes').observe(applied);
    syncFrom(server, doc);
    sync.markSynced();

    expect(sync.bridge).toBe(bridge);
    expect(tabNodes(tab.current)).toEqual([['a', { x: 2 }], ['mine', {}]]);
    expect(applied).not.toHaveBeenCalled();
    sync.stop();
  });
});

describe('the questions', () => {
  const saved = workflow('wf', 'Shared', [node('a', { x: 2 }), node('b')]);
  /** The room holds edits that were never saved, on top of a revision older than the row's. Nobody is in it. */
  function abandonedEdits(answer: RoomAnswer) {
    const older = workflow('wf', 'Shared', [node('a', { x: 1 })]);
    const server = roomOf(older, { revision: R1 });
    server.getMap('nodes').set('unsaved', { id: 'unsaved', type: 'fastqc', position: [0, 0], params: {} });
    const tab: TabRef = { current: saved };
    const doc = arrived(server);
    const asked: RoomQuestion[] = [];
    const copies: Array<{ of: string; nodes: string[] }> = [];
    const beforeReplace = vi.fn();
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      role: () => 'cloudMember',
      savedBase: () => ({ content: saved, revision: R2, dirty: false }),
      ask: async question => { asked.push(question); return answer; },
      keepCopy: (copy, of) => copies.push({ of, nodes: copy.nodes.map(item => item.id).sort() }),
      beforeReplace,
    }));
    sync.start(true);
    return { tab, doc, sync, asked, copies, beforeReplace };
  }

  it('asks which version to go on with, and until the answer changes neither side', async () => {
    const { tab, doc, sync, asked } = abandonedEdits(null);
    await waitFor(() => expect(asked).toEqual([{ kind: 'saved', workflowName: 'Shared' }]));
    expect(tabNodes(tab.current)).toEqual([['a', { x: 2 }], ['b', {}]]);
    expect(roomNodes(doc)).toEqual([['a', { x: 1 }], ['unsaved', {}]]);
    expect(sync.bound).toBe(false);
    expect(sync.bridge).toBeNull();
    sync.stop();
  });

  it('"Keep the saved version" puts the tab into the room', async () => {
    const { tab, doc, sync, copies } = abandonedEdits('mine');
    await waitFor(() => expect(sync.bound).toBe(true));
    expect(roomNodes(doc)).toEqual([['a', { x: 2 }], ['b', {}]]);
    expect(tabNodes(tab.current)).toEqual([['a', { x: 2 }], ['b', {}]]);
    expect(copies).toEqual([]);
    sync.stop();
  });

  it('"Use the session\'s version" puts the room into the tab, and that is no undo step', async () => {
    const { tab, doc, sync, copies, beforeReplace } = abandonedEdits('theirs');
    await waitFor(() => expect(sync.bound).toBe(true));
    expect(tabNodes(tab.current)).toEqual([['a', { x: 1 }], ['unsaved', {}]]);
    expect(roomNodes(doc)).toEqual([['a', { x: 1 }], ['unsaved', {}]]);
    expect(beforeReplace).not.toHaveBeenCalled();
    expect(copies).toEqual([]);
    sync.stop();
  });

  it('"Keep both" opens the session\'s version as a workflow of its own and keeps the saved one in the room', async () => {
    const { tab, doc, sync, copies } = abandonedEdits('both');
    await waitFor(() => expect(sync.bound).toBe(true));
    expect(copies).toEqual([{ of: 'session', nodes: ['a', 'unsaved'] }]);
    expect(tabNodes(tab.current)).toEqual([['a', { x: 2 }], ['b', {}]]);
    expect(roomNodes(doc)).toEqual([['a', { x: 2 }], ['b', {}]]);
    sync.stop();
  });

  it('asks again when the tab is back on screen after the question was closed', async () => {
    const { sync, asked } = abandonedEdits(null);
    await waitFor(() => expect(asked).toHaveLength(1));
    await act(async () => { sync.resume(); });
    await waitFor(() => expect(asked).toHaveLength(2));
    expect(sync.bound).toBe(false);
    sync.stop();
  });

  /** A host whose tab was changed outside the session, against a room other people are in. */
  function changedOutside(answer: RoomAnswer) {
    const server = roomOf(workflow('wf', 'Shared', [node('theirs')]));
    const tab: TabRef = { current: workflow('wf', 'Shared', [node('mine')]) };
    const doc = arrived(server);
    const copies: Array<{ of: string; nodes: string[] }> = [];
    const asked: RoomQuestion[] = [];
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      countOthers: () => 1,
      ask: async question => { asked.push(question); return answer; },
      keepCopy: (copy, of) => copies.push({ of, nodes: copy.nodes.map(item => item.id) }),
    }));
    sync.start(true);
    return { tab, doc, sync, copies, asked };
  }

  it('a host who takes the session\'s version keeps their own as a copy', async () => {
    const { tab, doc, sync, copies, asked } = changedOutside('theirs');
    await waitFor(() => expect(sync.bound).toBe(true));
    expect(asked).toEqual([{ kind: 'session', workflowName: 'Shared' }]);
    expect(copies).toEqual([{ of: 'mine', nodes: ['mine'] }]);
    expect(tabNodes(tab.current)).toEqual([['theirs', {}]]);
    expect(roomNodes(doc)).toEqual([['theirs', {}]]);
    sync.stop();
  });

  it('a host who puts their version into the session replaces the room', async () => {
    const { tab, doc, sync, copies } = changedOutside('mine');
    await waitFor(() => expect(sync.bound).toBe(true));
    expect(copies).toEqual([]);
    expect(tabNodes(tab.current)).toEqual([['mine', {}]]);
    expect(roomNodes(doc)).toEqual([['mine', {}]]);
    sync.stop();
  });

  /** A member with unsaved edits; the room changed the same node since the saved revision. */
  function sameNodeChanged(answer: RoomAnswer) {
    const base = workflow('wf', 'Shared', [node('a', { x: 1 }), node('b')]);
    const server = roomOf(workflow('wf', 'Shared', [node('a', { x: 'theirs' }), node('b'), node('added-there')]), { revision: R2 });
    const tab: TabRef = { current: workflow('wf', 'Shared', [node('a', { x: 'mine' }), node('b'), node('added-here')]) };
    const doc = arrived(server);
    const asked: RoomQuestion[] = [];
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      role: () => 'cloudMember',
      countOthers: () => 1,
      savedBase: () => ({ content: base, revision: R2, dirty: true }),
      ask: async question => { asked.push(question); return answer; },
    }));
    sync.start(true);
    return { tab, doc, sync, asked };
  }

  it('asks only about entries both sides changed, and "Keep mine" keeps the tab\'s', async () => {
    const { tab, doc, sync, asked } = sameNodeChanged('mine');
    await waitFor(() => expect(sync.bound).toBe(true));
    expect(asked).toEqual([{ kind: 'overlap', workflowName: 'Shared' }]);
    const merged = [['a', { x: 'mine' }], ['added-here', {}], ['added-there', {}], ['b', {}]];
    expect(tabNodes(tab.current)).toEqual(merged);
    expect(roomNodes(doc)).toEqual(merged);
    sync.stop();
  });

  it('"Keep theirs" takes the room\'s value for those entries and still keeps the rest of the tab\'s edits', async () => {
    const { tab, doc, sync } = sameNodeChanged('theirs');
    await waitFor(() => expect(sync.bound).toBe(true));
    const merged = [['a', { x: 'theirs' }], ['added-here', {}], ['added-there', {}], ['b', {}]];
    expect(tabNodes(tab.current)).toEqual(merged);
    expect(roomNodes(doc)).toEqual(merged);
    sync.stop();
  });

  it('merges without a question when the two sides changed different entries', () => {
    const base = workflow('wf', 'Shared', [node('a', { x: 1 }), node('b'), node('gone-here'), node('gone-there')]);
    const theirs = workflow('wf', 'Renamed there', [node('a', { x: 1 }), node('b', { y: 1 }), node('gone-here')]);
    const mine = workflow('wf', 'Shared', [node('a', { x: 2 }), node('b'), node('gone-there'), node('new')]);
    const result = mergeRoomContent(base, mine, theirs);
    expect(result.overlaps).toBe(0);
    expect(result.merged.name).toBe('Renamed there');
    expect(tabNodes({ ...mine, ...result.merged })).toEqual([['a', { x: 2 }], ['b', { y: 1 }], ['new', {}]]);
  });

  it('drops a link whose node the other side deleted', () => {
    const edge = { id: 'e', from: { node: 'a', output: 'out' }, to: { node: 'b', input: 'in' } };
    const base = workflow('wf', 'Shared', [node('a'), node('b')]);
    const mine = { ...base, edges: [edge] };
    const theirs = workflow('wf', 'Shared', [node('a')]);
    expect(mergeRoomContent(base, mine, theirs).merged.edges).toEqual([]);
  });
});

describe('parameters and comments', () => {
  const parameters = [{ name: 'threads', type: 'INT', value: 8 }];
  const comment = {
    id: 'c-1', workflow_id: 'wf', node_id: null, user_id: 'u', user_name: 'Ada', user_color: '#123456',
    content: 'check adapter content before the run', parent_id: null, resolved: false,
    created_at: R1, updated_at: R1, replies: [],
  };

  it('a host keeps both through Create link when the backend stored a snapshot without them, and the room gets them', async () => {
    transport.COLLAB_TRANSPORT = 'local';
    const hostTab = normalizeWorkflow(workflow('wf', 'Trim', [node('trim', { threads: '${threads}' })], { parameters, comments: [comment] }));
    // What a backend without the fix leaves in the room for the host's snapshot:
    // nodes and edges, no parameters, and the comments of an earlier session.
    const server = new Y.Doc();
    workflowToDoc({ ...hostTab, comments: [{ ...comment, id: 'c-old', content: 'day 1 comment' }] }, server);
    server.getMap('meta').delete('parameters');
    const tab: TabRef = { current: hostTab };
    const doc = arrived(server);
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      applyRemote: change => { tab.current = normalizeWorkflow({ ...tab.current!, ...change(tab.current!) }); },
      countOthers: async () => 0,
    }));
    sync.start(true);
    await waitFor(() => expect(sync.bound).toBe(true));

    expect(tab.current?.parameters).toEqual(parameters);
    expect(tab.current?.comments?.map(item => item.content)).toEqual(['check adapter content before the run']);
    expect(doc.getMap('meta').get('parameters')).toEqual(parameters);
    expect([...doc.getMap('comments').keys()]).toEqual(['c-1']);
    sync.stop();
  });

  it('a room that never held parameters does not empty the tab that takes it', () => {
    const server = roomOf(workflow('wf', 'Shared', [node('theirs')]));
    server.getMap('meta').delete('parameters');
    const tab: TabRef = { current: workflow('wf', 'Shared', [node('mine')], { parameters }) };
    const doc = arrived(server);
    const sync = new RoomSync(doc, 'wf', roomHost(tab, { role: () => 'localGuest', matched: () => roomContentId(tab.current!) }));
    sync.start(true);

    expect(tabNodes(tab.current)).toEqual([['theirs', {}]]);
    expect(tab.current?.parameters).toEqual(parameters);
    // And the room is told, so the next participant gets them.
    expect(doc.getMap('meta').get('parameters')).toEqual(parameters);
    sync.stop();
  });

  it('travel in both directions through the bridge once bound', () => {
    const start = workflow('wf', 'Shared', [node('a')], { parameters });
    const host: TabRef = { current: start };
    const guest: TabRef = { current: workflow('wf', 'Untitled', []) };
    const hostDoc = new Y.Doc();
    const hostSync = new RoomSync(hostDoc, 'wf', roomHost(host));
    hostSync.start(true);
    const guestDoc = arrived(hostDoc);
    const guestSync = new RoomSync(guestDoc, 'wf', roomHost(guest, { role: () => 'localGuest' }));
    guestSync.start(true);
    expect(guest.current?.parameters).toEqual(parameters);

    // The guest adds a parameter: it reaches the host's tab.
    const added = [...parameters, { name: 'genome', type: 'STRING', value: 'hg38' }];
    guestSync.bridge!.onParametersChanged(added);
    guest.current = { ...guest.current!, parameters: added };
    syncFrom(guestDoc, hostDoc);
    expect(host.current?.parameters?.map(item => item.name)).toEqual(['threads', 'genome']);

    // The host changes one: it reaches the guest's.
    const changed = added.map(item => (item.name === 'threads' ? { ...item, value: 16 } : item));
    hostSync.bridge!.onParametersChanged(changed);
    host.current = { ...host.current!, parameters: changed };
    syncFrom(hostDoc, guestDoc);
    expect(guest.current?.parameters?.find(item => item.name === 'threads')?.value).toBe(16);
    hostSync.stop();
    guestSync.stop();
  });

  it('a parameters key removed from the room (a snapshot from an editor that never sent them) changes no tab', () => {
    const tab: TabRef = { current: workflow('wf', 'Shared', [node('a')], { parameters }) };
    const doc = new Y.Doc();
    const onParametersChange = vi.fn();
    const bridge = new WorkflowYjsBridge(doc, {
      onNodesChange: () => undefined, onEdgesChange: () => undefined,
      onCommentsChange: () => undefined, onParametersChange,
      getNodes: () => tab.current!.nodes, getEdges: () => [], getComments: () => [],
    });
    bridge.bind();
    bridge.onParametersChanged(parameters);
    const other = arrived(doc);
    other.getMap('meta').delete('parameters');
    syncFrom(other, doc);

    expect(onParametersChange).not.toHaveBeenCalled();
    // The next write of this participant puts them back.
    bridge.onParametersChanged(parameters);
    expect(doc.getMap('meta').get('parameters')).toEqual(parameters);
    bridge.unbind();
  });

  it('are part of what a room holds: two workflows that differ only there have different content ids', () => {
    const plain = workflow('wf', 'Shared', [node('a')]);
    expect(roomContentId({ ...plain, parameters })).not.toBe(roomContentId(plain));
    expect(roomContentId({ ...plain, comments: [comment] })).not.toBe(roomContentId(plain));
    // The same workflow read back from a room is the same content, whatever the order of its entries.
    const doc = roomOf({ ...plain, nodes: [node('b'), node('a')], parameters, comments: [comment] });
    expect(docContentId(doc, plain)).toBe(roomContentId({ ...plain, nodes: [node('a'), node('b')], parameters, comments: [comment] }));
  });
});

describe('a room with a subgraph an older editor wrote', () => {
  const group = { id: 'g', name: 'QC', position: [0, 0], width: 300, height: 200, color: '#f59e0b', collapsed: false };
  /** A subgraph as an older editor made it: its workflow still lists groups, none (every subgraph it made) or one. */
  const olderSubgraph = (groups: unknown[]) => ({
    id: 'sub', type: 'subgraph', position: [0, 0],
    params: { workflow: { nodes: [{ id: 'inner', type: 'fastqc', position: [20, 60], params: {} }], edges: [], groups, outputs: {} } },
  });

  it.each([
    ['an empty list of groups', []],
    ['a group', [group]],
  ])('holds the same content as a tab opened from it, where the subgraph lists %s: a local host with a guest present binds without a question', async (_case, groups) => {
    const older = olderSubgraph(groups);
    // The room as the older editor wrote it: the node as it was, no top-level groups.
    const server = new Y.Doc();
    server.transact(() => {
      server.getMap('meta').set('name', 'Shared');
      server.getMap('nodes').set('sub', JSON.parse(JSON.stringify(older)));
    });
    const tab: TabRef = { current: normalizeWorkflow(workflow('wf', 'Shared', [JSON.parse(JSON.stringify(older))])) };
    // The tab holds the subgraph without the list.
    expect(Object.keys(tab.current!.nodes[0].params.workflow as object)).not.toContain('groups');
    const doc = arrived(server);
    expect(docContentId(doc, tab.current!)).toBe(roomContentId(tab.current!));

    const asked: RoomQuestion[] = [];
    const beforeReplace = vi.fn();
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      countOthers: () => 1,
      ask: async question => { asked.push(question); return null; },
      beforeReplace,
    }));
    sync.start(true);
    await waitFor(() => expect(sync.bound).toBe(true));
    expect(asked).toEqual([]);
    expect(beforeReplace).not.toHaveBeenCalled();
    // Bound as it is: the room's node is not written over.
    expect(doc.getMap('nodes').get('sub')).toEqual(older);
    sync.stop();
  });
});

// ---------------------------------------------------------------------------
// The collaboration unit around a real editor: the hosted editor's tabs with
// their save queue, and the unit that binds the open tab to its room.

const store = getDefaultStore();
const cloudEditor = {
  editorMode: true, user: { id: 'user-a', name: 'A', email: 'a@example.test' },
  team: { id: 'team-a', name: 'A' }, accountUrl: null, clerkPublishableKey: null, oauth: null,
} as unknown as CloudConfig;
const localEditor = { editorMode: false, user: null } as unknown as CloudConfig;

/**
 * The hosted editor with one team workflow open, and the website's row of it:
 * a save that names a revision the row is no longer at is refused.
 */
async function openCloudEditor(row: Workflow, revision: string) {
  const real = await vi.importActual<typeof import('../api/website')>('../api/website');
  let clock = Date.parse(revision);
  let stored = {
    id: row.id!, name: row.name, description: null as string | null,
    definition: JSON.parse(JSON.stringify(real.workflowDefinition(row))) as Record<string, unknown>, updatedAt: revision,
  };
  const puts: Array<{ status: number; nodes: string[] }> = [];
  website.listCloudWorkflows.mockImplementation(async () => [{ id: stored.id, name: stored.name, description: null }]);
  website.getCloudWorkflow.mockImplementation(async () => real.rowToWorkflow(structuredClone(stored)));
  website.createCloudWorkflow.mockImplementation(async (name: string, options: { workflow: Workflow }) => real.rowToWorkflow({
    id: 'copy-1', name, description: null, updatedAt: new Date(clock += 1000).toISOString(),
    definition: JSON.parse(JSON.stringify(real.workflowDefinition(options.workflow))) as Record<string, unknown>,
  }));

  website.saveCloudWorkflow.mockImplementation(async (wf: Workflow, context?: { expectedUpdatedAt?: string }) => {
    const nodes = wf.nodes.map(item => item.id).sort();
    if (context?.expectedUpdatedAt !== undefined && Date.parse(context.expectedUpdatedAt) !== Date.parse(stored.updatedAt)) {
      puts.push({ status: 409, nodes });
      throw new real.WebsiteApiError('Workflow changed since it was opened.', 409);
    }
    clock += 1000;
    stored = {
      ...stored, name: wf.name, definition: JSON.parse(JSON.stringify(real.workflowDefinition(wf))) as Record<string, unknown>,
      updatedAt: new Date(clock).toISOString(),
    };
    puts.push({ status: 200, nodes });
    return structuredClone(stored);
  });
  writeOpenWorkflows([row.id!], 'user-a.team-a', row.id!);
  store.set(cloudConfigAtom, cloudEditor);
  const api: { current: Editor | null } = { current: null };
  const view = render(<EditorWithRoom api={api} />);
  await waitFor(() => expect(api.current?.cloudRestored).toBe(true));
  await waitFor(() => expect(api.current?.activeWorkflow.id).toBe(row.id));
  return { api: api as { current: Editor }, view, puts, row: () => stored };
}

/** The room of the workflow on screen opens with this content, as the Worker kept it. */
function openRoom(id: string, server: Y.Doc): Y.Doc {
  const docs = connection.docs as RoomDocs;
  const doc = docs.entry(id, () => new Y.Doc()).doc;
  act(() => report({ room: { doc, workflowId: id }, connected: true }));
  syncFrom(server, doc);
  act(() => report({ synced: true }));
  return doc;
}

async function settle(milliseconds = 3000) {
  await act(async () => { await new Promise(resolve => setTimeout(resolve, milliseconds)); });
}

describe('a room with a node without a usable position', () => {
  const at = (id: string, position: unknown) => ({ ...node(id), position }) as unknown as WorkflowNode;
  const bare = (id: string) => { const { position: _position, ...rest } = node(id); return rest as WorkflowNode; };

  it.each([
    ['a short list', at('a', [5])], ['no number', at('a', [NaN, 0])], ['x and y', at('a', { x: 5, y: 6 })],
    ['none inside a subgraph', { ...node('a', { workflow: { nodes: [bare('i'), bare('j')], edges: [] } }), type: 'subgraph' }],
  ])('is taken by a tab without a question and without a write: %s', (_what, stored) => {
    const server = roomOf(workflow('wf', 'Shared', []));
    server.getMap('nodes').set('a', stored);
    const doc = arrived(server);
    const tab: TabRef = { current: normalizeWorkflow(workflow('wf', 'Shared', [])) };
    const ask = vi.fn(async (): Promise<RoomAnswer> => null);
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      role: () => 'localGuest', ask, applyRemote: change => { tab.current = normalizeWorkflow({ ...tab.current!, ...change(tab.current!) }); },
    }));
    let writes = 0;
    doc.on('update', () => { writes += 1; });
    sync.start(true);
    expect(sync.bound).toBe(true);
    expect(tab.current!.nodes[0].position.every(Number.isFinite)).toBe(true);
    expect(roomContentId(tab.current!)).toBe(docContentId(doc, tab.current!));
    // Back on the tab later: nothing in it differs from the room.
    sync.resume();
    expect(writes).toBe(0);
    expect(ask).not.toHaveBeenCalled();
    sync.stop();

    // A tab that holds it already meets the room the same way.
    const again = new RoomSync(arrived(server), 'wf', roomHost(tab, { ask, matched: () => undefined }));
    again.start(true);
    expect(again.bound).toBe(true);
    expect(ask).not.toHaveBeenCalled();
    again.stop();
  });
});

describe('a team member whose saved workflow is newer than its room', () => {
  beforeEach(() => {
    transport.COLLAB_TRANSPORT = 'cloud';
    vi.clearAllMocks();
    localStorage.clear();
    workflowDocuments.reset();
    connection.state = connection.closed;
    connection.asked = [];
    backend.presence = [];
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
    store.set(collabRequestsAtom, []);
    store.set(authUserAtom, { id: 'user-a', name: 'A', color: '#123456' });
    store.set(showAuthDialogAtom, false);
    store.set(requestedWorkflowIdAtom, null);
  });
  afterEach(() => {
    act(() => dismissCollab());
    store.set(cloudConfigAtom, null);
    for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null);
  });

  const monday = workflow('saved-a', 'Team workflow', [node('a', { x: 1 }), node('z')]);
  const tuesday = workflow('saved-a', 'Team workflow', [node('a', { x: 2 }), node('b'), node('c')]);

  it('keeps the tab and the row: nothing older is saved, the room takes the tab and is stamped with the row\'s revision', async () => {
    const { api, view, puts, row } = await openCloudEditor(tuesday, R2);
    const doc = openRoom('saved-a', roomOf(monday, { revision: R1 }));
    await settle();

    expect(tabNodes(api.current.activeWorkflow)).toEqual([['a', { x: 2 }], ['b', {}], ['c', {}]]);
    expect(roomNodes(doc)).toEqual([['a', { x: 2 }], ['b', {}], ['c', {}]]);
    expect(puts).toEqual([]);
    expect(row().updatedAt).toBe(R2);
    expect(api.current.saveStateOf('saved-a')).toBe('saved');
    expect(readRoomStamp(doc)).toEqual({ revision: R2, content: roomContentId(api.current.activeWorkflow) });
    view.unmount();
  }, 20000);

  it('takes a live room without an undo step: Undo right after it leaves the tab and the room as they are', async () => {
    const { api, view } = await openCloudEditor(tuesday, R2);
    // Others are in the room, and its stamp says it is at the tab's revision: the room is the newer side.
    const docs = connection.docs as RoomDocs;
    const doc = docs.entry('saved-a', () => new Y.Doc()).doc;
    const { Awareness, applyAwarenessUpdate, encodeAwarenessUpdate } = await import('y-protocols/awareness');
    const { attachAwareness } = await import('../collab/awarenessStore');
    const awareness = new Awareness(doc);
    const detach = attachAwareness(awareness, { id: 'user-a', name: 'A', color: '#123456', sessionId: 'session-me' });
    const remote = new Awareness(new Y.Doc());
    remote.setLocalState({ user: { id: 'user-b', name: 'B', color: '#abcdef', sessionId: 'session-b' }, cursor: null, selection: { nodeIds: [] } });
    applyAwarenessUpdate(awareness, encodeAwarenessUpdate(remote, [remote.clientID]), 'remote');
    act(() => report({ room: { doc, workflowId: 'saved-a' }, connected: true }));
    syncFrom(roomOf(monday, { revision: R2 }), doc);
    act(() => report({ synced: true }));

    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual([['a', { x: 1 }], ['z', {}]]));
    // What a room hands a tab is not this person's, so no queue mode runs it.
    expect(foreignContent.has('saved-a')).toBe(true);
    expect(api.current.history.canUndo()).toBe(false);
    act(() => api.current.history.undo());
    await settle();
    expect(tabNodes(api.current.activeWorkflow)).toEqual([['a', { x: 1 }], ['z', {}]]);
    expect(roomNodes(doc)).toEqual([['a', { x: 1 }], ['z', {}]]);
    detach();
    view.unmount();
  }, 20000);

  it('stamps the room with every confirmed save, and an edit of someone else alone does not move the stamp', async () => {
    const { api, view, row } = await openCloudEditor(tuesday, R2);
    const doc = openRoom('saved-a', new Y.Doc());
    expect(readRoomStamp(doc)).toEqual({ revision: R2, content: roomContentId(tuesday) });

    // An edit is saved: the room holds it, so the stamp follows the row.
    const edited = [...api.current.activeWorkflow.nodes, node('d')];
    act(() => {
      collabRoom.current?.onNodesChanged(edited);
      api.current.updateWorkflow(api.current.activeIndex, { nodes: edited });
    });
    await settle();
    expect(row().updatedAt).not.toBe(R2);
    expect(readRoomStamp(doc)).toEqual({ revision: row().updatedAt, content: roomContentId(api.current.activeWorkflow) });

    // An edit of someone else reaches the room and is not saved by this tab yet:
    // the room no longer holds the stamped content, and the stamp does not move.
    const before = readRoomStamp(doc);
    act(() => {
      doc.transact(() => doc.getMap('nodes').set('theirs', { id: 'theirs', type: 'fastqc', position: [0, 0], params: {} }), 'test');
    });
    expect(readRoomStamp(doc)).toEqual(before);
    expect(before?.content).not.toBe(docContentId(doc, api.current.activeWorkflow));

    // This tab saves what the room handed it: the stamp follows that save.
    await settle();
    expect(row().updatedAt).not.toBe(before?.revision);
    expect(readRoomStamp(doc)).toEqual({ revision: row().updatedAt, content: docContentId(doc, api.current.activeWorkflow) });
    view.unmount();
  }, 20000);

  it('asks when the room holds unsaved edits of a session nobody is in any more, and shows the saved version meanwhile', async () => {
    const { api, view, puts } = await openCloudEditor(tuesday, R2);
    const server = roomOf(monday, { revision: R1 });
    server.getMap('nodes').set('unsaved', { id: 'unsaved', type: 'fastqc', position: [0, 0], params: {} });
    const doc = openRoom('saved-a', server);

    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    const dialog = getDialogSnapshot()[0];
    expect(dialog.title).toBe('Two versions of this workflow');
    expect(dialog.choices?.map(choice => choice.label)).toEqual(['Use the session\'s version', 'Keep mine', 'Keep both']);
    expect(tabNodes(api.current.activeWorkflow)).toEqual([['a', { x: 2 }], ['b', {}], ['c', {}]]);
    expect(roomNodes(doc)).toEqual([['a', { x: 1 }], ['unsaved', {}], ['z', {}]]);

    act(() => resolveDialog(dialog.id, 'both'));
    await waitFor(() => expect(api.current.workflows).toHaveLength(2));
    expect(api.current.workflows[1].name).toBe('Team workflow (session version)');
    expect(tabNodes(api.current.workflows[1])).toEqual([['a', { x: 1 }], ['unsaved', {}], ['z', {}]]);
    // The saved version stays on screen and is what the room holds now.
    expect(api.current.activeWorkflow.id).toBe('saved-a');
    expect(roomNodes(doc)).toEqual([['a', { x: 2 }], ['b', {}], ['c', {}]]);
    expect(puts.filter(put => put.nodes.includes('z') && put.nodes.length === 3)).toEqual([]);
    view.unmount();
  }, 20000);

  it('hands the revision Load latest takes to the room: its entries are set, the ones it lacks are deleted', async () => {
    const { api, view, row } = await openCloudEditor(tuesday, R2);
    const doc = openRoom('saved-a', new Y.Doc());
    await waitFor(() => expect(roomNodes(doc)).toEqual([['a', { x: 2 }], ['b', {}], ['c', {}]]));

    // Someone saves the row from elsewhere; this person, alone in the room, loads that revision.
    const wednesday = workflow('saved-a', 'Team workflow', [node('a', { x: 3 }), node('d')]);
    await website.saveCloudWorkflow(wednesday);
    expect(row().updatedAt).not.toBe(R2);
    await act(async () => { await api.current.loadLatest('saved-a'); });

    expect(tabNodes(api.current.activeWorkflow)).toEqual([['a', { x: 3 }], ['d', {}]]);
    expect(roomNodes(doc)).toEqual(tabNodes(api.current.activeWorkflow));
    view.unmount();
  }, 20000);
});

describe('the room document of a tab', () => {
  beforeEach(() => {
    transport.COLLAB_TRANSPORT = 'local';
    vi.clearAllMocks();
    localStorage.clear();
    workflowDocuments.reset();
    connection.state = connection.closed;
    connection.asked = [];
    backend.presence = [];
    store.set(cloudConfigAtom, localEditor);
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
    store.set(collabRequestsAtom, []);
    store.set(authUserAtom, { id: 'user-1', name: 'Ada', color: '#123456' });
    store.set(showAuthDialogAtom, false);
    store.set(requestedWorkflowIdAtom, null);
  });
  afterEach(() => {
    act(() => dismissCollab());
    store.set(cloudConfigAtom, null);
  });

  function localEditorWith(tabs: Workflow[]) {
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ workflows: tabs, activeIndex: 0 }));
    const api: { current: Editor | null } = { current: null };
    const view = render(<EditorWithRoom api={api} />);
    return { api: api as { current: Editor }, view, docs: () => connection.docs as RoomDocs };
  }

  it('is kept while its tab is open, and dropped when the tab closes, the session ends or the person changes', async () => {
    const { api, view, docs } = localEditorWith([workflow('wf', 'Shared', [node('a')]), workflow('other', 'Other', [node('o')])]);
    const doc = openRoom('wf', new Y.Doc());
    await waitFor(() => expect(roomNodes(doc)).toEqual([['a', {}]]));
    expect(docs().ids()).toEqual(['wf']);

    // Another tab on screen: the document stays, bound.
    act(() => { connection.state = connection.closed; api.current.setActiveIndex(1); });
    expect(connection.asked.at(-1)).toBe('other');
    expect(docs().get('wf')?.sync?.bound).toBe(true);

    // Its tab closes: nothing is kept for a workflow that is no longer open.
    act(() => api.current.closeTabs(['wf']));
    await waitFor(() => expect(docs().ids()).toEqual([]));

    const again = openRoom('other', new Y.Doc());
    await waitFor(() => expect(docs().get('other')?.sync?.bound).toBe(true));
    act(() => store.set(collabSessionAtom, IDLE_COLLAB_SESSION));
    expect(docs().ids()).toEqual([]);
    expect(again.isDestroyed).toBe(true);
    view.unmount();
  });

  // The room as the server holds it: a(x=1) and b. While the connection is
  // down the person changes a, deletes b and adds c, then looks at another tab.
  async function offlineEditsThenAnotherTab() {
    const server = roomOf(workflow('wf', 'Shared', [node('a', { x: 1 }), node('b')]));
    const editor = localEditorWith([workflow('wf', 'Shared', [node('a', { x: 1 }), node('b')]), workflow('other', 'Other', [node('o')])]);
    const doc = openRoom('wf', server);
    await waitFor(() => expect(editor.docs().get('wf')?.sync?.bound).toBe(true));
    act(() => report({ connected: false, connecting: true, reconnectAttempt: 1 }));
    const edited = [node('a', { x: 2 }), node('c')];
    act(() => {
      collabRoom.current?.onNodesChanged(edited);
      editor.api.current.updateWorkflow(0, { nodes: edited });
    });
    expect(roomNodes(server)).toEqual([['a', { x: 1 }], ['b', {}]]);
    act(() => { connection.state = connection.closed; editor.api.current.setActiveIndex(1); });
    expect(connection.asked.at(-1)).toBe('other');
    return { ...editor, server, doc };
  }

  /** Back on the tab: the connection is attached to the document the session kept, and both sides exchange what the other is missing. */
  function reconnect(server: Y.Doc, kept: Y.Doc, docs: RoomDocs) {
    const doc = docs.entry('wf', () => new Y.Doc()).doc;
    expect(doc).toBe(kept);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, connecting: false, reconnectAttempt: 0 }));
    syncFrom(server, doc);
    syncTo(doc, server);
    act(() => report({ synced: true }));
  }

  it('keeps edits made while the connection was down through a look at another tab: the tab has them and the room gets them', async () => {
    const { api, view, docs, server, doc } = await offlineEditsThenAnotherTab();
    act(() => api.current.setActiveIndex(0));
    expect(connection.asked.at(-1)).toBe('wf');
    reconnect(server, doc, docs());

    expect(tabNodes(api.current.activeWorkflow)).toEqual([['a', { x: 2 }], ['c', {}]]);
    expect(roomNodes(server)).toEqual([['a', { x: 2 }], ['c', {}]]);
    view.unmount();
  });

  it('keeps them as well when the connection stays down long after the person is back on the tab', async () => {
    const { api, view, docs, server, doc } = await offlineEditsThenAnotherTab();
    act(() => api.current.setActiveIndex(0));
    // Still offline: the person goes on editing the tab, bound to the kept document.
    const more = [...api.current.activeWorkflow.nodes, node('d')];
    act(() => {
      collabRoom.current?.onNodesChanged(more);
      api.current.updateWorkflow(0, { nodes: more });
    });
    await settle(50);
    // Meanwhile someone else changed the room.
    server.getMap('nodes').set('theirs', { id: 'theirs', type: 'fastqc', position: [0, 0], params: {} });
    reconnect(server, doc, docs());

    // b stays deleted, a keeps the person's value, and the other person's node arrives.
    const merged = [['a', { x: 2 }], ['c', {}], ['d', {}], ['theirs', {}]];
    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual(merged));
    expect(roomNodes(server)).toEqual(merged);
    view.unmount();
  });

  it('never goes on under another person: a change of owner drops every document', () => {
    const docs = new RoomDocs();
    docs.setOwner('ada');
    const doc = docs.entry('wf', () => new Y.Doc()).doc;
    docs.noteMatched('wf', 'content');
    docs.setOwner('ada');
    expect(docs.get('wf')?.doc).toBe(doc);
    docs.setOwner('grace');
    expect(docs.get('wf')).toBeUndefined();
    expect(docs.matchedContent('wf')).toBeUndefined();
    expect(doc.isDestroyed).toBe(true);
  });

  it("remembers in this browser what a tab last shared with a room of the app's backend, for the same person only", () => {
    const before = new RoomDocs(true);
    before.setOwner('ada');
    before.noteMatched('wf', 'content');
    before.noteMatched('gone', 'other');
    before.noteMatched('gone', 'other and an edit', false);

    const reloaded = new RoomDocs(true);
    reloaded.setOwner('ada');
    expect(reloaded.matchedContent('wf')).toBe('content');
    expect(reloaded.matchedContent('gone')).toBeUndefined();
    expect(reloaded.leftUnconfirmed('gone')).toBe('other and an edit');
    const someoneElse = new RoomDocs(true);
    someoneElse.setOwner('grace');
    expect(someoneElse.matchedContent('wf')).toBeUndefined();

    // Cloud rooms carry their own stamp: nothing of them is kept in the browser.
    localStorage.clear();
    const cloud = new RoomDocs();
    cloud.setOwner('ada');
    cloud.noteMatched('wf', 'content');
    expect(localStorage.length).toBe(0);
  });

  it('takes what was done to its tab while the tab was away, like an edit made offline', async () => {
    const { api, view, docs } = localEditorWith([workflow('wf', 'Shared', [node('a')]), workflow('other', 'Other', [node('o')])]);
    const doc = openRoom('wf', new Y.Doc());
    await waitFor(() => expect(docs().get('wf')?.sync?.bound).toBe(true));
    act(() => { connection.state = connection.closed; api.current.setActiveIndex(1); });
    // Renamed from the tab strip while another tab is on screen.
    act(() => api.current.updateWorkflow(0, { name: 'Renamed away' }));
    act(() => api.current.setActiveIndex(0));

    expect(doc.getMap('meta').get('name')).toBe('Renamed away');
    view.unmount();
  });

  it('remembers what a tab and its room last agreed on, for the next session to tell whether the tab changed since', async () => {
    const { api, view, docs } = localEditorWith([workflow('wf', 'Shared', [node('a')])]);
    openRoom('wf', new Y.Doc());
    await waitFor(() => expect(docs().get('wf')?.sync?.bound).toBe(true));
    // The tab filled the room, and the room has confirmed that it holds it.
    roomAnswers(docs(), 'wf');
    act(() => store.set(collabSessionAtom, IDLE_COLLAB_SESSION));
    expect(docs().matchedContent('wf')).toBe(roomContentId(api.current.activeWorkflow));

    // The next session: guests went on without the host. The host's tab is as it was, so it takes the room.
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' }));
    backend.presence = [{ workflow_id: 'wf', session_id: 'session-guest' }];
    openRoom('wf', roomOf(workflow('wf', 'Shared', [node('a'), node('guest-added')])));
    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual([['a', {}], ['guest-added', {}]]));
    expect(getDialogSnapshot()).toEqual([]);
    view.unmount();
  });

  it('does not count edits the room may never have got as agreed: the next session asks instead of replacing them', async () => {
    const { api, view, docs } = localEditorWith([workflow('wf', 'Shared', [node('a')])]);
    openRoom('wf', new Y.Doc());
    await waitFor(() => expect(docs().get('wf')?.sync?.bound).toBe(true));
    roomAnswers(docs(), 'wf');
    act(() => docs().rememberAll());
    expect(docs().matchedContent('wf')).toBeDefined();
    // The connection drops; an edit goes into the document only; the session ends.
    act(() => report({ connected: false, connecting: true }));
    const edited = [node('a'), node('offline')];
    act(() => {
      collabRoom.current?.onNodesChanged(edited);
      api.current.updateWorkflow(0, { nodes: edited });
    });
    act(() => store.set(collabSessionAtom, IDLE_COLLAB_SESSION));
    expect(docs().matchedContent('wf')).toBeUndefined();

    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' }));
    backend.presence = [{ workflow_id: 'wf', session_id: 'session-guest' }];
    connection.state = connection.closed;
    openRoom('wf', roomOf(workflow('wf', 'Shared', [node('a'), node('guest-added')])));
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    expect(tabNodes(api.current.activeWorkflow)).toEqual([['a', {}], ['offline', {}]]);
    act(() => resolveDialog(getDialogSnapshot()[0].id, null));
    view.unmount();
  });
});

describe('rowBase', () => {
  it('reads a tab\'s saved row from the documents: its content, its revision and whether the tab holds more', () => {
    workflowDocuments.reset();
    const saved = normalizeWorkflow(workflow('wf', 'Shared', [node('a')]));
    expect(rowBase(workflowDocuments, 'wf', saved)).toBeNull();
    workflowDocuments.markSaved('wf', workflowSaveKey(saved), R2);
    const base = rowBase(workflowDocuments, 'wf', saved);
    expect(base?.revision).toBe(R2);
    expect(base?.dirty).toBe(false);
    expect(roomContentId(base!.content)).toBe(roomContentId(saved));
    expect(rowBase(workflowDocuments, 'wf', { ...saved, nodes: [...saved.nodes, node('b')] })?.dirty).toBe(true);
    workflowDocuments.reset();
  });
});
